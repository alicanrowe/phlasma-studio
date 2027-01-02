"""Unfold a sheet metal STEP (any solid made of planar sheet faces joined by cylindrical bends) into a flat pattern.

How: take the biggest planar face as the root, walk across every bend (a cylindrical face with its axis in the sheet plane), unbend the
face on the far side about the cylinder axis, and slide it along the sheet by the bend allowance (r_inner + k t) * angle. The unbent faces
are tessellated, unioned in 2D, and written as a DXF (CUT_OUTER, CUT_INNER, BEND) plus a report.

Every face reached is unrolled as it is (holes and notches inside a bend included), and the part is accepted only if those faces, one sheet
thickness deep, account for the whole solid: a lost flange, a countersink or a pocket leaves a difference and comes back with ok False.

Limits, stated on every report: bends are plain cylinders (no cones, no jogs or lances), the sheet has one thickness, the K-factor is the
caller's number (default 0.4, NOT a manufacturer's), and nothing here knows about reliefs or hems being buildable. A part that does not
fit (no cylindrical bends and not a flat plate, or a face the walk cannot reach) comes back with ok False and the reason, never a guess.
"""
import math

import numpy as np


def _unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def _rot_about(P0, a, phi):
    a = _unit(a)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    R3 = np.eye(3) * math.cos(phi) + math.sin(phi) * K + (1 - math.cos(phi)) * np.outer(a, a)
    M = np.eye(4)
    M[:3, :3] = R3
    M[:3, 3] = np.asarray(P0, float) - R3 @ np.asarray(P0, float)
    return M


def _shift(v):
    M = np.eye(4)
    M[:3, 3] = v
    return M


def _V(p):
    if hasattr(p, "X") and callable(p.X):
        return np.array([p.X(), p.Y(), p.Z()])
    if hasattr(p, "X"):
        return np.array([p.X, p.Y, p.Z])
    return np.asarray(p, float)


def _surf(face):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Cylinder
    s = BRepAdaptor_Surface(face.wrapped)
    t = s.GetType()
    if t == GeomAbs_Plane:
        return "plane", None
    if t == GeomAbs_Cylinder:
        c = s.Cylinder()
        return "cyl", (_V(c.Location()), _unit(_V(c.Axis().Direction())), c.Radius())
    return "other", None


def _adjacency(shape):
    """faces and {face: {neighbour: [shared TopoDS edges]}}"""
    faces = shape.faces()
    buckets = {}
    for i, f in enumerate(faces):
        for e in f.edges():
            buckets.setdefault(hash(e.wrapped), []).append((i, e.wrapped))
    adj = {i: {} for i in range(len(faces))}
    for items in buckets.values():
        for x in range(len(items)):
            for y in range(x + 1, len(items)):
                (i, ei), (j, ej) = items[x], items[y]
                if i != j and ei.IsSame(ej):
                    adj[i].setdefault(j, []).append(ei)
                    adj[j].setdefault(i, []).append(ei)
    return faces, adj


def _edge_mid(edge):
    from build123d import Edge
    return _V(Edge(edge).position_at(0.5))


def _tri_polys(face, flat):
    """the face tessellated and laid flat by flat(points) -> N x 2, as one polygon"""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    verts, tris = face.tessellate(0.01, 0.05)
    Q = flat(np.array([[v.X, v.Y, v.Z] for v in verts]))
    out = []
    for a, b, c in tris:
        p = Polygon([Q[a], Q[b], Q[c]])
        if p.area > 1e-9:
            out.append(p if p.is_valid else p.buffer(0))
    return unary_union(out)


def unfold(shape, k=0.4, thickness=None):
    """returns {ok, reason, thickness, k, polygon (shapely), bends, holes, flat_area, volume_check, ...}"""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    if not 0 < k <= 0.5:
        return {"ok": False, "reason": f"K-factor {k}: the neutral line lies between the inside face and the middle of the sheet, so 0 < K <= 0.5"}
    faces, adj = _adjacency(shape)
    kind = [_surf(f) for f in faces]
    planes = [i for i, (kd, _) in enumerate(kind) if kd == "plane"]
    cyls = [i for i, (kd, _) in enumerate(kind) if kd == "cyl"]
    if not planes:
        return {"ok": False, "reason": "no planar faces"}
    normal = {i: _unit([*faces[i].normal_at()]) for i in planes}
    area = {i: faces[i].area for i in planes}
    root = max(planes, key=lambda i: area[i])
    t = thickness
    if t is None:                        # the sheet's other side: the largest plane facing away from the root
        back = [(area[i], float((_V(faces[root].center()) - _V(faces[i].center())) @ normal[root])) for i in planes if normal[i] @ normal[root] < -1 + 1e-9]
        back = [b for b in back if b[1] > 1e-6]
        # the outside of the other leg of a U faces away too, and is as large: a sheet is never thicker than 6 V / A (a cube is exactly that), and of equal faces the nearer one is its other side
        most = 6.0 * shape.volume / sum(f.area for f in faces) * 1.001
        back = [b for b in back if b[1] <= most] or back
        t = min(b[1] for b in back if b[0] > 0.99 * max(back)[0]) if back else shape.volume / area[root]
    # root frame: map root plane to z = 0 with its normal on +Z
    n0 = normal[root]
    c0 = _V(faces[root].center())
    ref = np.array([1.0, 0, 0]) if abs(n0[0]) < 0.9 else np.array([0, 1.0, 0])
    xa = _unit(np.cross(ref, n0))
    ya = np.cross(n0, xa)
    T0 = np.eye(4)
    T0[:3, :3] = np.vstack([xa, ya, n0])
    T0[:3, 3] = -T0[:3, :3] @ c0
    T = {root: T0}
    flat_plane = lambda M: (lambda P: (P @ M[:3, :3].T + M[:3, 3])[:, :2])
    bends, order, laid, solid_v, slack, done = [], [root], [_tri_polys(faces[root], flat_plane(T0))], area[root] * t, 0.0, set()
    queue = [root]
    while queue:
        A = queue.pop(0)
        nA = normal[A]
        for C in [c for c in adj[A] if kind[c][0] == "cyl" and c not in done]:
            P0, a, R = kind[C][1]
            if abs(a @ nA) > 0.2:
                continue                                    # a hole or a corner radius, not a bend
            foot = _edge_mid(adj[A][C][0])
            r0 = foot - P0 - a * ((foot - P0) @ a)
            if abs(abs(_unit(r0) @ nA) - 1) > 1e-4:
                continue                                    # meets the sheet at a corner, not tangent: the wall of a cutout
            done.add(C)
            cc = _V(faces[C].center())
            outer = _unit([*faces[C].normal_at(faces[C].center())]) @ (cc - P0 - a * ((cc - P0) @ a)) > 0
            r_in = R - t if outer else R
            if r_in < -1e-6:
                return {"ok": False, "reason": f"bend {C}: inside radius {r_in:.3f} < 0 for thickness {t:.3f}"}
            r_in = max(r_in, 0.0)
            d = _unit(np.cross(a, nA))                       # along the sheet, away from A
            if d @ (cc - foot) < 0:                         # away is where the bend lies, not where the middle of A does not: a flange inside a notch has most of A on its own side
                d = -d
            up = bool((P0 - foot) @ nA > 0)                  # the centre of the bend is on the side A faces: toward the reader of the flat
            u0 = _unit(r0)

            def angle(P):
                v = np.atleast_2d(P) - P0
                th_ = np.arctan2(v @ d, v @ u0)
                return np.where(th_ < -1e-6, th_ + 2 * math.pi, th_)
            V = np.array([[p.X, p.Y, p.Z] for p in faces[C].tessellate(0.01, 0.05)[0]])
            th = float(angle(V).max())
            per_rad = r_in + k * t
            TA = T[A]

            def roll(P):
                v = P - P0
                along = np.outer(v @ a, a) + np.outer(angle(P) * per_rad, d) + P0 + r0
                return (along @ TA[:3, :3].T + TA[:3, 3])[:, :2]
            laid.append(_tri_polys(faces[C], roll))
            solid_v += faces[C].area * (r_in + t / 2) / R * t
            width = float(np.ptp((V - P0) @ a))
            slack += 0.25 * t * max(0.0, width * R * th - faces[C].area)           # a hole drilled through a bend is not square to the sheet
            for ed in adj[A][C]:
                from build123d import Edge
                e = Edge(ed)
                q = np.array([_V(e.start_point()), _V(e.end_point())]) + d * per_rad * th / 2
                ln = flat_plane(TA)(q)
                bends.append({"angle_deg": round(math.degrees(th), 2), "r_inner": round(r_in, 3), "allowance_mm": round(per_rad * th, 3),
                              "dir": "up" if up else "down", "line": [[round(float(v), 3) for v in p] for p in ln]})
            for B in [b for b in adj[C] if kind[b][0] == "plane" and b not in T and abs(normal[b] @ a) < 0.02]:
                mB = _edge_mid(adj[C][B][0])
                rB = mB - P0 - a * ((mB - P0) @ a)
                if abs(abs(_unit(rB) @ normal[B]) - 1) > 1e-4:
                    continue                                # the wall of a cutout in the bend
                tb = float(angle(mB)[0])
                M = min((_rot_about(P0, a, sg * tb) for sg in (-1, 1)), key=lambda M: np.linalg.norm(M[:3, :3] @ _unit(rB) - u0))
                if np.linalg.norm(M[:3, :3] @ normal[B] - nA) > 1e-5:
                    return {"ok": False, "reason": f"bend between faces {A} and {B} does not unbend to a plane"}
                T[B] = TA @ _shift(d * tb * per_rad) @ M
                queue.append(B)
                order.append(B)
                laid.append(_tri_polys(faces[B], flat_plane(T[B])))
                solid_v += area[B] * t
    poly = unary_union([p.buffer(1e-4) for p in laid]).buffer(-1e-4)
    holes, drilled = [], sorted({2 * kind[i][1][2] for i in cyls})
    for ring in (poly.interiors if poly.geom_type == "Polygon" else [r for g in poly.geoms for r in g.interiors]):
        h = Polygon(ring)
        d = 2 * math.sqrt(h.area / math.pi)
        circ = abs(ring.length - math.pi * d) / (math.pi * d) < 0.03
        minx, miny, maxx, maxy = h.bounds
        true = next((q for q in drilled if abs(q - d) < 0.05), None) if circ and abs((maxx - minx) - (maxy - miny)) < 0.02 else None          # a round hole of the solid, not one a bend pulled long
        d = true or d
        holes.append({"type": "hole" if circ else "cutout", "round": true is not None, "d": round(d, 3) if circ else None, "w": round(maxx - minx, 3), "h": round(maxy - miny, 3),
                      "x": round((minx + maxx) / 2, 3), "y": round((miny + maxy) / 2, 3)})
    flat_area = poly.area
    ratio = solid_v / shape.volume
    off = abs(solid_v - shape.volume)
    over = sum(p.area for p in laid) - flat_area
    if off > 5e-5 * shape.volume + 0.1 + slack:
        reason = (f"the unfolded faces, one sheet thick, are {ratio:.4f} of the solid ({off:.1f} mm3 apart): the part is not one constant-thickness sheet with plain cylindrical bends "
                  "(countersink, pocket, emboss), or a face was not reached (sharp corners, closed hems, cones, jogs and lances are not supported)")
    elif poly.geom_type != "Polygon":
        reason = "the flat pattern falls into separate pieces"
    elif over > 5e-4 * flat_area + 0.1:
        reason = f"flanges overlap by {over:.1f} mm2 when laid flat: no single blank makes this part"
    else:
        reason = ""
    res = {"ok": not reason, "reason": reason,
           "thickness": round(float(t), 4), "k": k, "k_note": "K-factor is the caller's number, not a manufacturer's",
           "faces_unfolded": len(order), "bends": bends, "holes": holes, "polygon": poly, "flat_area": round(flat_area, 3),
           "bounds": [round(v, 3) for v in poly.bounds],
           "volume_check": {"unfolded": round(solid_v, 2), "solid": round(shape.volume, 2), "ratio": round(ratio, 6)}}
    return res


def write_flat(res, out_dxf, out_svg=None, name="part"):
    import ezdxf
    from shapely.geometry import Polygon
    poly = res["polygon"]
    geoms = [poly] if poly.geom_type == "Polygon" else list(poly.geoms)
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    for nm, col in (("CUT_OUTER", 1), ("CUT_INNER", 5), ("BEND", 3), ("NOTE", 7)):
        doc.layers.add(nm, color=col)
    msp = doc.modelspace()
    svg = []
    minx, miny, maxx, maxy = poly.bounds
    Y = lambda y: miny + maxy - y             # SVG counts y downwards: flip it, or the preview is the mirror image of the part
    for g in geoms:
        pts = list(g.simplify(0.005).exterior.coords)[:-1]
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "CUT_OUTER"})
        svg.append("M" + " L".join(f"{x:.3f} {Y(y):.3f}" for x, y in pts) + "Z")
        for r in g.interiors:
            x0, y0, x1, y1 = Polygon(r).bounds
            o = next((h for h in res["holes"] if h["round"] and math.hypot(h["x"] - (x0 + x1) / 2, h["y"] - (y0 + y1) / 2) < 0.01), None)
            if o:
                msp.add_circle((o["x"], o["y"]), o["d"] / 2, dxfattribs={"layer": "CUT_INNER"})
                k = o["d"] / 2
                svg.append(f"M{o['x'] - k:.3f} {Y(o['y']):.3f} a{k:.3f} {k:.3f} 0 1 0 {2 * k:.3f} 0 a{k:.3f} {k:.3f} 0 1 0 {-2 * k:.3f} 0Z")
                continue
            hp = list(Polygon_simplify(r))
            msp.add_lwpolyline(hp, close=True, dxfattribs={"layer": "CUT_INNER"})
            svg.append("M" + " L".join(f"{x:.3f} {Y(y):.3f}" for x, y in hp) + "Z")
    for b in res["bends"]:
        (x0, y0), (x1, y1) = b["line"]
        msp.add_line((x0, y0), (x1, y1), dxfattribs={"layer": "BEND"})
        # a blank looks the same bent either way: the file itself has to say which. UP = toward the reader
        msp.add_text(f"{b['dir'].upper()} {b['angle_deg']:g} R{b['r_inner']:g}", dxfattribs={"layer": "NOTE", "height": 2.5, "rotation": math.degrees(math.atan2(y1 - y0, x1 - x0))}).set_placement((x0, y0))
    note = f"{name}  t {res['thickness']} mm  K {res['k']} (assumed, not the maker's)  UNFOLDED FROM STEP - BEND ALLOWANCE, K-FACTOR AND RADII NEED ENGINEER / MAKER REVIEW"
    msp.add_text(note, dxfattribs={"layer": "NOTE", "height": 2.5}).set_placement((minx, miny - 12))
    doc.saveas(out_dxf)
    if out_svg:
        pad = 14
        W, H = maxx - minx + 2 * pad, maxy - miny + 2 * pad + 12
        bl = "".join(f'<line x1="{b["line"][0][0]:.2f}" y1="{Y(b["line"][0][1]):.2f}" x2="{b["line"][1][0]:.2f}" y2="{Y(b["line"][1][1]):.2f}" stroke="#6fd0c7" stroke-width=".4" stroke-dasharray="3 1.5"/>' for b in res["bends"])
        open(out_svg, "w").write(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{minx - pad:.2f} {miny - pad:.2f} {W:.2f} {H:.2f}" width="{W:.2f}mm" height="{H:.2f}mm">'
            f'<rect x="{minx - pad:.2f}" y="{miny - pad:.2f}" width="{W:.2f}" height="{H:.2f}" fill="#000"/>'
            f'<path d="{" ".join(svg)}" fill="none" stroke="#e8e8e8" stroke-width=".5" fill-rule="evenodd"/>{bl}'
            f'<text x="{minx:.2f}" y="{maxy + 8:.2f}" font-family="monospace" font-size="2.6" fill="#ffb347">{note[:note.index("UNFOLDED")].strip()}</text>'
            f'<text x="{minx:.2f}" y="{maxy + 12:.2f}" font-family="monospace" font-size="2.6" fill="#ffb347">{note[note.index("UNFOLDED"):]}</text></svg>')
    return note


def Polygon_simplify(ring):
    from shapely.geometry import Polygon
    return list(Polygon(ring).simplify(0.005).exterior.coords)[:-1]
