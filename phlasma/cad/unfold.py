"""Unfold a sheet metal STEP (any solid made of planar sheet faces joined by cylindrical bends) into a flat pattern.

How: take the biggest planar face as the root, walk across every bend (a cylindrical face with its axis in the sheet plane), unbend the
face on the far side about the cylinder axis, and slide it along the sheet by the bend allowance (r_inner + k t) * angle. The unbent faces
are tessellated, unioned in 2D, and written as a DXF (CUT_OUTER, CUT_INNER, BEND) plus a report.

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


def _edge_ends(edge):
    from build123d import Edge
    e = Edge(edge)
    return _V(e.start_point()), _V(e.end_point())


def _tri_polys(face, T):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    verts, tris = face.tessellate(0.01, 0.05)
    P = np.array([[v.X, v.Y, v.Z] for v in verts])
    Q = (T[:3, :3] @ P.T).T + T[:3, 3]
    out = []
    for a, b, c in tris:
        p = Polygon([Q[a][:2], Q[b][:2], Q[c][:2]])
        if p.area > 1e-9:
            out.append(p if p.is_valid else p.buffer(0))
    return unary_union(out), float(np.abs(Q[:, 2]).max()) if len(Q) else 0.0


def unfold(shape, k=0.4, thickness=None):
    """returns {ok, reason, thickness, k, polygon (shapely), bends, holes, flat_area, volume_check, ...}"""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    faces, adj = _adjacency(shape)
    kind = [_surf(f) for f in faces]
    planes = [i for i, (kd, _) in enumerate(kind) if kd == "plane"]
    cyls = [i for i, (kd, _) in enumerate(kind) if kd == "cyl"]
    if not planes:
        return {"ok": False, "reason": "no planar faces"}
    normal = {i: _unit([*faces[i].normal_at()]) for i in planes}
    area = {i: faces[i].area for i in planes}
    # thickness: from coaxial cylinder pairs, else from volume over the biggest face (plate)
    t = thickness
    if t is None:
        diffs = []
        for a in cyls:
            for b in cyls:
                if a < b:
                    (Pa, da, Ra), (Pb, db, Rb) = kind[a][1], kind[b][1]
                    if abs(abs(da @ db) - 1) < 1e-6 and np.linalg.norm(np.cross(da, Pb - Pa)) < 1e-4 and abs(Ra - Rb) > 1e-4:
                        diffs.append(round(abs(Ra - Rb), 3))
        if diffs:
            t = max(set(diffs), key=diffs.count)
    root = max(planes, key=lambda i: area[i])
    if t is None:
        t = shape.volume / area[root]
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
    quads, bends, order = [], [], [root]
    queue = [root]
    while queue:
        A = queue.pop(0)
        nA = normal[A]
        cA = _V(faces[A].center())
        for C in [c for c in adj[A] if kind[c][0] == "cyl"]:
            P0, a, R = kind[C][1]
            if abs(a @ nA) > 0.2:
                continue                                    # a hole or a corner radius, not a bend
            Bs = [b for b in adj[C] if kind[b][0] == "plane" and b != A and abs(normal[b] @ a) < 0.02 and b not in T]
            if not Bs:
                continue
            B = Bs[0]
            nB = normal[B]
            th = math.atan2(a @ np.cross(nA, nB), nA @ nB)
            best = None
            for sg in (-1, 1):
                M = _rot_about(P0, a, sg * th)
                err = np.linalg.norm(M[:3, :3] @ nB - nA)
                if best is None or err < best[0]:
                    best = (err, M)
            if best[0] > 1e-5:
                return {"ok": False, "reason": f"bend between faces {A} and {B} does not unbend to a plane"}
            Mrot = best[1]
            cc = _V(faces[C].center())
            nC = _unit([*faces[C].normal_at(faces[C].center())])
            rad = cc - P0 - a * ((cc - P0) @ a)
            outer = nC @ rad > 0
            r_in = R - t if outer else R
            if r_in < -1e-6:
                return {"ok": False, "reason": f"bend {C}: inside radius {r_in:.3f} < 0 for thickness {t:.3f}"}
            ba = (max(r_in, 0.0) + k * t) * abs(th)
            d = _unit(np.cross(a, nA))
            # d points from A toward the shared tangent edge
            e0, e1 = _edge_ends(adj[A][C][0])
            mid = (e0 + e1) / 2
            if d @ (mid - cA) < 0:
                d = -d
            T[B] = T[A] @ _shift(d * ba) @ Mrot
            queue.append(B)
            order.append(B)
            for ed in adj[A][C]:
                p0, p1 = _edge_ends(ed)
                f = lambda p: (T[A][:3, :3] @ p + T[A][:3, 3])[:2]
                df = (T[A][:3, :3] @ (d * ba))[:2]
                q = Polygon([f(p0), f(p1), f(p1) + df, f(p0) + df])
                if q.area > 1e-9:
                    quads.append(q.buffer(0))
                    bends.append({"angle_deg": round(math.degrees(abs(th)), 2), "r_inner": round(max(r_in, 0.0), 3), "allowance_mm": round(ba, 3),
                                  "dir": "up" if th > 0 else "down", "line": [[round(float(v), 3) for v in (f(p0) + df / 2)], [round(float(v), 3) for v in (f(p1) + df / 2)]]})
    parts = [_tri_polys(faces[i], T[i])[0] for i in order]
    poly = unary_union([p.buffer(1e-4) for p in parts] + [q.buffer(1e-4) for q in quads]).buffer(-1e-4)
    holes = []
    for ring in (poly.interiors if poly.geom_type == "Polygon" else [r for g in poly.geoms for r in g.interiors]):
        h = Polygon(ring)
        d = 2 * math.sqrt(h.area / math.pi)
        circ = abs(ring.length - math.pi * d) / (math.pi * d) < 0.03
        minx, miny, maxx, maxy = h.bounds
        holes.append({"type": "hole" if circ else "cutout", "d": round(d, 3) if circ else None, "w": round(maxx - minx, 3), "h": round(maxy - miny, 3),
                      "x": round((minx + maxx) / 2, 3), "y": round((miny + maxy) / 2, 3)})
    flat_area = poly.area
    vt = flat_area * t
    ratio = vt / shape.volume
    good = abs(ratio - 1) < 0.03
    res = {"ok": good, "reason": "" if good else f"flat area x thickness is {ratio:.3f} of the solid volume: the part is not one constant-thickness sheet with plain cylindrical bends, or a face was not reached (closed hems, cones, jogs and lances are not supported)",
           "thickness": round(float(t), 4), "k": k, "k_note": "K-factor is the caller's number, not a manufacturer's",
           "faces_unfolded": len(order), "bends": bends, "holes": holes, "polygon": poly, "flat_area": round(flat_area, 3),
           "bounds": [round(v, 3) for v in poly.bounds],
           "volume_check": {"flat_area_x_t": round(vt, 2), "solid": round(shape.volume, 2), "ratio": round(vt / shape.volume, 4)}}
    return res


def write_flat(res, out_dxf, out_svg=None, name="part"):
    import ezdxf
    poly = res["polygon"]
    geoms = [poly] if poly.geom_type == "Polygon" else list(poly.geoms)
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    for nm, col in (("CUT_OUTER", 1), ("CUT_INNER", 5), ("BEND", 3), ("NOTE", 7)):
        doc.layers.add(nm, color=col)
    msp = doc.modelspace()
    svg = []
    for g in geoms:
        pts = list(g.simplify(0.005).exterior.coords)[:-1]
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "CUT_OUTER"})
        svg.append("M" + " L".join(f"{x:.3f} {y:.3f}" for x, y in pts) + "Z")
        for r in g.interiors:
            hp = list(Polygon_simplify(r))
            msp.add_lwpolyline(hp, close=True, dxfattribs={"layer": "CUT_INNER"})
            svg.append("M" + " L".join(f"{x:.3f} {y:.3f}" for x, y in hp) + "Z")
    for b in res["bends"]:
        (x0, y0), (x1, y1) = b["line"]
        msp.add_line((x0, y0), (x1, y1), dxfattribs={"layer": "BEND"})
    note = f"{name}  t {res['thickness']} mm  K {res['k']} (assumed, not the maker's)  UNFOLDED FROM STEP - BEND ALLOWANCE, K-FACTOR AND RADII NEED ENGINEER / MAKER REVIEW"
    minx, miny, maxx, maxy = poly.bounds
    msp.add_text(note, dxfattribs={"layer": "NOTE", "height": 2.5}).set_placement((minx, miny - 12))
    doc.saveas(out_dxf)
    if out_svg:
        pad = 14
        W, H = maxx - minx + 2 * pad, maxy - miny + 2 * pad + 12
        bl = "".join(f'<line x1="{b["line"][0][0]:.2f}" y1="{b["line"][0][1]:.2f}" x2="{b["line"][1][0]:.2f}" y2="{b["line"][1][1]:.2f}" stroke="#6fd0c7" stroke-width=".4" stroke-dasharray="3 1.5"/>' for b in res["bends"])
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
