"""Fold a sheet metal part from its flat pattern: any outline, any holes, any set of bend lines that each cut the sheet in two.

job: {"name", "t": thickness, "k": K-factor, "outline": [corner, ...], "holes": [{"d", "at": [x, y]}], "cutouts": [[corner, ...], ...],
      "bends": [{"id", "line": [[x, y], [x, y]], "angle": degrees, "r": inside radius, "dir": "up" | "down", "line_at": "centre" | "start" | "end"}],
      "fixed": [x, y] (a point of the piece that stays put), "requirements": [...part_check rows, in the folded part's coordinates...]}. Lengths in mm.
A corner is [x, y], or [x, y, {"c": [cx, cy], "ccw": true|false}] when the edge that leaves it is an arc about that centre.

The flat pattern lies in XY with its underside at z = 0, seen from above; "up" turns the far side towards +z. `line` is the drawn bend line, by default the middle of the bend: the bent strip is
(r + k t) x angle wide, and the line sits in the middle of it, or at the edge nearer to (`start`) or further from (`end`) the fixed piece. Each strip is rolled at the neutral line and everything
beyond it is carried round rigidly.

Refused, with the reason: a line that does not cut the sheet in two (it would tear), bends that overlap or cross, two bends joining the same two pieces, and a K-factor or a radius that cannot be.
Holes and cutouts nearer a bend than two thicknesses, or in it, fail; "allow_near_bend": ["hole 1", "cutout 2"] says that one is meant. A relief at the end of a bend and a window square across it are told apart (near_bends).
Checked on the result: one valid body, the volume against areas taken from the flat pattern, no piece passing through another, and the blank found again by unfold.py from the folded solid alone.
A bend may say "hem": "closed" instead of angle and r: the edge is folded flat on itself (180 degrees, no inside radius), two layers that touch and are one body. "formed": [beads, louvres, gussets] are
pressed in afterwards: formed.py has their fields. In feature_tree {"type": "fold", ...the same fields} is a body like any other, so holes, rounds and the rest can follow.
Not here: open and teardrop hems, tapered (conical) bends, springback, and whether a brake can reach the bend. The K-factor is the drawing's or yours, not a maker's."""
import json
import math
import os

import numpy as np

from phlasma.core.jobs import BadJob
from ._occ import occ

KEYS = {"name", "t", "k", "outline", "holes", "cutouts", "bends", "formed", "fixed", "requirements", "units", "note", "allow_near_bend"}
BEND = {"id", "line", "angle", "r", "dir", "line_at", "hem", "note"}


# How near a bend an opening may come. "Keep hole edges about two times the material thickness from the start of the bend radius": The Fabricator, "Design tips for sheet metal: bend relief, small holes, hole distortion
# near bends, and minimum flange widths", https://www.thefabricator.com/article/bending/design-tips-for-sheet-metal-bend-relief-small-holes-hole-distortion-near-bends-and-minimum-flange-widths (search extract read 2 Jan 2027;
# the page itself refused to open). Nearer than that fails. Machine Design asks for more, 2.5 t + r for holes and 4 t + r for slots: Greg Paulsen, "Tips for Making Sheet-Metal Parts", 22 Sep 2017,
# https://machinedesign.com/mechanical/tips-making-sheet-metal-parts (opened 2 Jan 2027); between the two the opening is listed under not_checked. It does not say where the distance starts; here it is the start of the bend.
NEAR_T = 2.0


class FoldError(ValueError):
    pass


def _wire(pts, what):
    from build123d import Edge, Wire
    E = []
    for p, q in zip(pts, pts[1:] + pts[:1]):
        a, b = (float(p[0]), float(p[1])), (float(q[0]), float(q[1]))
        if len(p) == 2:
            if math.dist(a, b) < 1e-9:
                raise FoldError(f"{what}: two corners fall on {list(a)}")
            E.append(Edge.make_line((*a, 0), (*b, 0)))
            continue
        if not isinstance(p[2], dict) or set(p[2]) != {"c", "ccw"}:
            raise FoldError(f"{what}: an arc is written {{'c': [x, y], 'ccw': true or false}}, got {p[2]}")
        c = [float(v) for v in p[2]["c"]]
        r = math.dist(c, a)
        if abs(r - math.dist(c, b)) > 1e-3 or r < 1e-9:
            raise FoldError(f"{what}: the arc from {list(a)} to {list(b)} is {r:.4f} from its centre at one end and {math.dist(c, b):.4f} at the other")
        a0 = math.atan2(a[1] - c[1], a[0] - c[0])
        sw = (math.atan2(b[1] - c[1], b[0] - c[0]) - a0) % (2 * math.pi) - (0 if p[2]["ccw"] else 2 * math.pi)
        r, m = (r + math.dist(c, b)) / 2, a0 + sw / 2
        E.append(Edge.make_three_point_arc((*a, 0), (c[0] + r * math.cos(m), c[1] + r * math.sin(m), 0), (*b, 0)))
    w = Wire(E)
    if not w.is_closed:
        raise FoldError(f"{what} does not close")
    return w


def blank(job):
    """the flat pattern as one exact planar face, facing +z"""
    from build123d import Edge, Face, Wire
    o = Face(_wire(job["outline"], "outline"))
    area = o.area
    if not o.is_valid or area < 1e-9:
        raise FoldError("the outline crosses itself or encloses nothing")
    cut = [(f"hole {i + 1}", Wire([Edge.make_circle(float(h["d"]) / 2).translate((float(h["at"][0]), float(h["at"][1]), 0))])) for i, h in enumerate(job.get("holes", []))]
    cut += [(f"cutout {i + 1}", _wire(c, f"cutout {i + 1}")) for i, c in enumerate(job.get("cutouts", []))]
    for name, w in cut:
        h = Face(w)
        was = o.area
        o = o - h
        fs = o.faces()
        if len(fs) != 1:
            raise FoldError(f"{name} cuts the sheet into {len(fs)} pieces")
        o = fs[0]
        if was - o.area < 1e-6 * h.area:
            raise FoldError(f"{name} lies off the sheet or inside another hole")
    return _up(o)


def volume(s):
    """adaptive (Gauss-Kronrod) volume: the kernel's ordinary one is off by up to 4e-4 on a strip with a small arc rolled onto it"""
    g = occ("GProp").GProp_GProps()
    occ("BRepGProp").BRepGProp.VolumePropertiesGK_s(s.wrapped, g, 1e-9, True)
    return abs(float(g.Mass()))


def _up(f):
    return -f if f.normal_at().Z < 0 else f


def _frame(b, t, k):
    """line origin, unit vector along it, unit vector across it, length, strip width"""
    p, q = (np.array(v, float) for v in b["line"])
    L = float(np.linalg.norm(q - p))
    if L < 1e-9:
        raise FoldError(f"bend {b['id']}: its line has no length")
    s = (q - p) / L
    return p, s, np.array([-s[1], s[0]]), L, (float(b["r"]) + k * t) * math.radians(float(b["angle"]))


def _band(p, s, n, lo, hi, span):
    from build123d import Face, Wire
    c = [p + s * a + n * b for a, b in ((-span, lo), (span, lo), (span, hi), (-span, hi))]
    return _up(Face(Wire.make_polygon([(*q, 0) for q in c], close=True)))


def _pieces(shape):
    return [_up(f) for f in shape.faces()] if shape else []


def _shared(f, g):
    """length of edge two planar faces have in common"""
    u = f.intersect(g)
    if u is None:
        return 0.0
    es = u.edges() if hasattr(u, "edges") else [e for x in u for e in x.edges()]
    return sum(e.length for e in es)


def plan(job):
    """the flat pattern cut at its bends: {"flats": [face], "bends": [{..., "a", "b": flats either side}], "root"}"""
    t, k = float(job["t"]), float(job["k"])
    f0 = blank(job)
    bb = f0.bounding_box().size
    span = 2 * (bb.X + bb.Y)
    flat, strips = f0, []
    fixed = np.array(job["fixed"], float)
    for b in job["bends"]:
        p, s, n, L, W = _frame(b, t, k)
        at = b.get("line_at", "centre")
        side = -1.0 if (fixed - p) @ n > 0 else 1.0                       # the strip's "start" is the edge nearer the fixed point
        lo = {"centre": -W / 2, "start": 0.0 if side > 0 else -W, "end": -W if side > 0 else 0.0}[at]
        mid = lo + W / 2
        got = []
        for g in _pieces(f0 & _band(p, s, n, lo, lo + W, span)):
            along = [float((np.array([v.X, v.Y]) - p) @ s) for v in g.vertices()]
            if max(along) > 1e-6 and min(along) < L - 1e-6 and g.area > 1e-9:
                if min(along) < -W - 1e-6 or max(along) > L + W + 1e-6:
                    raise FoldError(f"bend {b['id']}: the sheet goes on {max(-min(along), max(along) - L):.2f} mm past the end of the bend line; it would tear there. Run the line across the whole sheet, or cut a relief")
                got.append(g)
        if not got:
            raise FoldError(f"bend {b['id']}: its line is not on the sheet")
        for o in strips:
            if any((x & y) and sum(z.area for z in _pieces(x & y)) > 1e-9 for x in got for y in o["strips"]):
                raise FoldError(f"bends {o['b']['id']} and {b['id']} overlap: the bent strips are {o['W']:.2f} and {W:.2f} wide and run into each other")
        strips.append({"b": b, "p": p + n * mid, "s": s, "s0": s.copy(), "n": n, "W": W, "strips": got})
        for g in got:
            flat = flat - g
    flats = _pieces(flat)
    for q in strips:
        ends = [[], []]
        for i, f in enumerate(flats):
            for j, sg in enumerate((-1, 1)):
                e = q["p"] + q["n"] * sg * q["W"] / 2
                on = [x for x in f.edges() if x.geom_type.name == "LINE" and all(abs((np.array([v.X, v.Y]) - e) @ q["n"]) < 1e-6 for v in x.vertices()) and any(_shared_line(x, g) for g in q["strips"])]
                if on:
                    ends[j].append(i)
        if len(ends[0]) != 1 or len(ends[1]) != 1 or ends[0] == ends[1]:
            raise FoldError(f"bend {q['b']['id']}: it must join exactly two pieces of the sheet, one each side; it has {len(ends[0])} and {len(ends[1])}"
                            + (" and they are the same piece, so the sheet cannot fold there" if ends[0] == ends[1] and ends[0] else ""))
        q["a"], q["c"] = ends[0][0], ends[1][0]
    pairs = [frozenset((q["a"], q["c"])) for q in strips]
    if len(set(pairs)) != len(pairs) or len(flats) != len(strips) + 1:
        raise FoldError(f"{len(strips)} bends must cut the sheet into {len(strips) + 1} pieces; they cut it into {len(flats)}: a closed ring of bends, or a piece held by two, cannot fold")
    root = [i for i, f in enumerate(flats) if _inside(f, fixed)]
    if len(root) != 1:
        raise FoldError(f"fixed point {fixed.tolist()} must lie on a flat piece of the sheet, off every bend and hole")
    return {"flats": flats, "bends": strips, "root": root[0], "t": t, "k": k, "blank": f0}


def _shared_line(x, g):
    """does a straight edge run along part of the boundary of face g?"""
    a, b = (np.array([v.X, v.Y]) for v in x.vertices())
    u = (b - a) / np.linalg.norm(b - a)
    for e in g.edges():
        if e.geom_type.name != "LINE":
            continue
        c, d = (np.array([v.X, v.Y]) for v in e.vertices())
        if max(abs(float(u[0] * (w - a)[1] - u[1] * (w - a)[0])) for w in (c, d)) > 1e-6:
            continue
        lo, hi = sorted((float((c - a) @ u), float((d - a) @ u)))
        if min(hi, np.linalg.norm(b - a)) - max(lo, 0) > 1e-6:
            return True
    return False


def _inside(f, p):
    from build123d import Vertex
    return f.distance_to(Vertex(float(p[0]), float(p[1]), 0)) < 1e-9


# ------------------------------------------------------------------------------------------------ rolling one strip
def _rolled(g, q, t, up):
    """a piece of bent strip: its outline is drawn on the two cylinders and joined by faces square to the sheet. Local frame: x across from the start of the bend, y along the line, z up"""
    from build123d import Shell, Solid
    gp, Geom = occ("gp"), occ("Geom")
    th, r, W = math.radians(float(q["b"]["angle"])), float(q["b"]["r"]), q["W"]
    o = q["p"] - q["n"] * q["sg"] * W / 2
    x, y = q["n"] * q["sg"], q["s"]
    zc = t + r if up else -r
    A = np.array([*x, -float(o @ x)]), np.array([*y, -float(o @ y)])
    # cylinder about y through (0, 0, zc), its angle measured from the start of the bend and growing with the turn: (turn, along) are its own two parameters, `along` with the sign of its axis
    vs = -1.0 if up else 1.0
    ax = gp.gp_Ax3(gp.gp_Pnt(0, 0, zc), gp.gp_Dir(0, vs, 0), gp.gp_Dir(0, 0, vs))

    def wire_on(rad, w):
        """the outline on the cylinder of this radius: each flat edge as a curve in (turn, along)"""
        surf = Geom.Geom_CylindricalSurface(ax, rad)
        mk = occ("BRepBuilderAPI").BRepBuilderAPI_MakeWire()
        for e in _ordered(w):
            c2 = _flat_curve(e, A, th / W, vs)
            ed = occ("BRepBuilderAPI").BRepBuilderAPI_MakeEdge(c2, surf).Edge()
            occ("BRepLib").BRepLib.BuildCurves3d_s(ed)
            mk.Add(ed)
        if not mk.IsDone():
            raise FoldError(f"bend {q['b']['id']}: the outline inside the bend could not be rolled")
        return surf, mk.Wire()
    radii = (r, r + t)
    if r < 1e-9:
        raise FoldError(f"bend {q['b']['id']}: an outline or hole inside a bend needs an inside radius above 0")

    def solid(w):
        """the block whose outline is this wire, from the inside radius to the outside one"""
        sew = occ("BRepBuilderAPI").BRepBuilderAPI_Sewing(1e-5)
        rings = [wire_on(rad, w) for rad in radii]
        for surf, ring in rings:
            sew.Add(occ("BRepBuilderAPI").BRepBuilderAPI_MakeFace(surf, ring, True).Face())
        ts = occ("BRepOffsetAPI").BRepOffsetAPI_ThruSections(False, True, 1e-7)
        ts.CheckCompatibility(False)
        for _, ring in rings:
            ts.AddWire(ring)
        ts.Build()
        sew.Add(ts.Shape())
        sew.Perform()
        sh = sew.SewedShape()
        if sh.ShapeType().name != "TopAbs_SHELL":
            raise FoldError(f"bend {q['b']['id']}: the rolled strip did not close")
        s = Solid(occ("BRepBuilderAPI").BRepBuilderAPI_MakeSolid(Shell(sh).wrapped).Solid())
        occ("BRepLib").BRepLib.OrientClosedSolid_s(s.wrapped)
        return s
    s = solid(g.outer_wire())
    for w in g.inner_wires():
        s = s - solid(w)
    got = s.solids()
    if len(got) != 1:
        raise FoldError(f"bend {q['b']['id']}: cutting its holes left {len(got)} pieces")
    return got[0]


def _ordered(w):
    """edges of a wire, head to tail"""
    ex = occ("BRepTools").BRepTools_WireExplorer(w.wrapped)
    from build123d import Edge
    out = []
    while ex.More():
        out.append(Edge(ex.Current()))
        ex.Next()
    return out


def _flat_curve(e, A, rate, vs):
    """a flat edge (line or circular arc) as a 2D curve in (turn, along): an affine map, which carries a B-spline over exactly by its poles"""
    gp = occ("gp")
    ad = occ("BRepAdaptor").BRepAdaptor_Curve(e.wrapped)
    c3 = occ("BRep").BRep_Tool.Curve_s(e.wrapped, 0.0, 1.0)
    c3 = c3[0] if isinstance(c3, tuple) else c3
    bs = occ("GeomConvert").GeomConvert.CurveToBSplineCurve_s(occ("Geom").Geom_TrimmedCurve(c3, ad.FirstParameter(), ad.LastParameter()))
    for i in range(1, bs.NbPoles() + 1):
        p = bs.Pole(i)
        v = np.array([p.X(), p.Y(), 1.0])
        bs.SetPole(i, gp.gp_Pnt(float(A[0] @ v) * rate, float(A[1] @ v) * vs, 0.0))
    return occ("GeomAPI").GeomAPI.To2d_s(bs, gp.gp_Pln(gp.gp_Pnt(0, 0, 0), gp.gp_Dir(0, 0, 1)))


def _square(g, q):
    """(start, end) along the line if the piece is a plain rectangle across the strip, else None"""
    vs = [np.array([v.X, v.Y]) - q["p"] for v in g.vertices()]
    if len(g.edges()) != 4 or len(vs) != 4 or any(e.geom_type.name != "LINE" for e in g.edges()):
        return None
    a = sorted(float(v @ q["s"]) for v in vs)
    ok = a[1] - a[0] < 1e-7 and a[3] - a[2] < 1e-7 and abs(g.area - (a[3] - a[0]) * q["W"]) < 1e-6 * g.area
    return (a[0], a[3]) if ok else None


def _rolled_square(ends, q, t, up):
    """the plain case: a rectangle turned about the bend axis"""
    from build123d import Axis, Face, Solid, Wire
    zc = t + float(q["b"]["r"]) if up else -float(q["b"]["r"])
    y0, y1 = ends
    f = Face(Wire.make_polygon([(0, y0, 0), (0, y1, 0), (0, y1, t), (0, y0, t)], close=True))
    return Solid.revolve(f, float(q["b"]["angle"]), Axis((0, 0, zc), (0, -1, 0) if up else (0, 1, 0)))


def _turn(q, t, up):
    """rigid motion (4 x 4, in the strip's local frame) of everything past the bend: rolled back by the strip width, then turned"""
    th, zc = math.radians(float(q["b"]["angle"])), (t + float(q["b"]["r"]) if up else -float(q["b"]["r"]))
    c, s = math.cos(th), math.sin(th) * (1 if up else -1)
    M = np.array([[c, 0, -s, 0], [0, 1, 0, 0], [s, 0, c, 0], [0, 0, 0, 1.0]])
    M[:3, 3] = np.array([0, 0, zc]) - M[:3, :3] @ np.array([q["W"], 0, zc])
    return M


def _local(q):
    """strip frame -> sheet frame. A left-handed pair is avoided by taking y = z cross x"""
    x = q["n"] * q["sg"]
    o = q["p"] - x * q["W"] / 2
    M = np.eye(4)
    M[:3, 0], M[:3, 1], M[:3, 2], M[:2, 3] = [*x, 0], [-x[1], x[0], 0], [0, 0, 1], o
    return M


def _put(s, M):
    gp = occ("gp")
    T = gp.gp_Trsf()
    T.SetValues(*[float(v) for v in M[:3, :].ravel()])
    from build123d import Solid
    return Solid(occ("BRepBuilderAPI").BRepBuilderAPI_Transform(s.wrapped, T, True).Shape())


def fold(job):
    """{"solid", "volume_by_hand", "bends": [rows], "plan"}; FoldError says why a pattern cannot be folded"""
    from build123d import Vector, extrude
    P = plan(job)
    t, want = P["t"], 0.0
    M, todo, parts, rows = {P["root"]: np.eye(4)}, [P["root"]], [], []
    while todo:
        i = todo.pop(0)
        parts.append((f"piece {i + 1}", _put(extrude(P["flats"][i], amount=t, dir=Vector(0, 0, 1)).solids()[0], M[i])))
        want += P["flats"][i].area * t
        for q in P["bends"]:
            j = q["c"] if q["a"] == i else q["a"] if q["c"] == i else None
            if j is None or j in M:
                continue
            q["sg"] = 1.0 if q["a"] == i else -1.0                    # which way across the strip leads on
            L, up = _local(q), q["b"]["dir"] == "up"
            q["s"] = L[:2, 1].copy()                                  # along the line, right handed with the way across
            th, r = math.radians(float(q["b"]["angle"])), float(q["b"]["r"])
            for g in q["strips"]:
                ends = _square(g, q)
                by_hand = g.area * th / q["W"] * (r + t / 2) * t
                s = _rolled_square(ends, q, t, up) if ends else _rolled(g, q, t, up)
                v = volume(s)
                if not s.is_valid or abs(v - by_hand) > 1e-5 * by_hand:
                    raise FoldError(f"bend {q['b']['id']}: the kernel rolled {v:.6g} mm3, by hand it is {by_hand:.6g}")
                parts.append((f"bend {q['b']['id']}", _put(s, M[i] @ L)))
                want += by_hand
            M[j] = M[i] @ L @ _turn(q, t, up) @ np.linalg.inv(L)
            todo.append(j)
            rows.append({"id": q["b"]["id"], "strip_mm": round(q["W"], 4), "length_mm": round(sum(g.area for g in q["strips"]) / q["W"], 4), "from": i + 1, "to": j + 1})
    hit = []
    for a in range(len(parts)):
        for b in range(a + 1, len(parts)):
            A, B = parts[a][1].bounding_box(), parts[b][1].bounding_box()
            if any(getattr(A.min, c) > getattr(B.max, c) - 1e-7 or getattr(B.min, c) > getattr(A.max, c) - 1e-7 for c in "XYZ"):
                continue
            both = parts[a][1] & parts[b][1]
            v = sum(s.volume for s in both.solids()) if both else 0.0
            if v > 1e-6 * want:
                hit.append(f"{parts[a][0]} runs {v:.3g} mm3 into {parts[b][0]}")
    s = parts[0][1]
    if len(parts) > 1 and not hit:
        s = s.fuse(*[p for _, p in parts[1:]], glue=False)
        s = s.clean()
    plain, pressed = s, []
    if job.get("formed") and not hit:
        from .formed import press
        s, gain, pressed = press(s.solids()[0], job["formed"], P, M, _put, _local, volume, FoldError)
        want += gain
    return {"solid": s, "volume_by_hand": want, "bends": rows, "formed": pressed, "collisions": hit, "plan": P, "plain": plain, "hems": [] if hit else _hems(s, P, M)}


def _hems(s, P, M):
    """each closed hem measured: a line square through the middle of its flap passes 2 t of metal and no gap"""
    from build123d import Edge
    out, t = [], P["t"]
    for q in P["bends"]:
        if "hem" in q["b"]:
            j = q["c"] if q["sg"] > 0 else q["a"]
            c = P["flats"][j].center()
            a, b = ((M[j] @ np.array([c.X, c.Y, z, 1.0]))[:3] for z in (-1.5 * t, 2.5 * t))
            hit = Edge.make_line(tuple(a), tuple(b)) & s
            L = [e.length for e in hit.edges()] if hit else []
            out.append({"id": q["b"]["id"], "metal_mm": round(sum(L), 5), "want_mm": 2 * t, "pass": len(L) >= 1 and abs(sum(L) - 2 * t) < 1e-4})
    return out


def _openings(job):
    """{name: polygon} of every hole and cutout in the flat pattern"""
    from shapely.geometry import Point, Polygon
    out = {f"hole {i + 1}": Point(*map(float, h["at"])).buffer(float(h["d"]) / 2, quad_segs=32) for i, h in enumerate(job.get("holes", []))}
    for i, c in enumerate(job.get("cutouts", [])):
        es = _ordered(_wire(c, f"cutout {i + 1}"))
        out[f"cutout {i + 1}"] = Polygon([(p.X, p.Y) for e, n in zip(es, es[1:] + es[:1]) for p in _run(e, n)]).buffer(0)
    return out


def _run(e, n):
    """points along edge e, from the end it does not share with the next edge n, without the last"""
    k = 1 if e.geom_type.name == "LINE" else 24
    p = [e @ (i / k) for i in range(k + 1)]
    far = lambda q: min((q - n @ 0).length, (q - n @ 1).length)
    return (p if far(p[0]) >= far(p[-1]) else p[::-1])[:-1]


def near_bends(job, P):
    """(problems, notes): holes and cutouts that a bend would pull out of shape. An opening in the middle of a bend, or nearer its start than NEAR_T thicknesses, is one, with two that are wanted left out:
    a relief (it lies at the end of the bent strip, with no bent metal beyond it) and a window (straight sides square across the bend, its other edges clear of it on both sides; listed, since the strips beside it bend
    more easily and its corners spread). job["allow_near_bend"]: ["hole 1", "cutout 2"] says that one is meant; it is then listed instead of failed."""
    from shapely import affinity
    from shapely.geometry import box
    ok, bad, notes = job.get("allow_near_bend", []), [], []
    O, t = _openings(job), P["t"]
    if not isinstance(ok, list) or set(ok) - set(O):
        raise BadJob(f"fold: allow_near_bend is a list of openings by name ({', '.join(O) or 'this sheet has none'}), got {ok!r}")
    for q in P["bends"]:
        s, n, o, W, r = q["s0"], q["n"], q["p"], q["W"], float(q["b"]["r"])
        loc = lambda g: affinity.affine_transform(g, [s[0], s[1], n[0], n[1], -float(o @ s), -float(o @ n)])          # x along the bend, y across it, from its middle
        runs = [[float((np.array([v.X, v.Y]) - o) @ s) for v in g.vertices()] for g in q["strips"]]
        lo, hi = min(map(min, runs)), max(map(max, runs))
        for name, g in O.items():
            g = loc(g)
            slot = name.startswith("cutout")
            zone = lambda d: box(lo, -W / 2 - d, hi, W / 2 + d)
            inside = g.intersection(zone(NEAR_T * t))
            wide = g.intersection(zone((4 if slot else 2.5) * t + r))
            where = f"{name} at bend {q['b']['id']}"
            if inside.area < 1e-9:
                if wide.area > 1e-9:
                    gap = box(lo, -W / 2, hi, W / 2).distance(g)
                    notes.append(f"{where}: {gap:.2f} mm from the start of the bend, more than {NEAR_T:g} t but less than the {'4 t + r for a slot' if slot else '2.5 t + r'} that Machine Design asks for")
                continue
            strip = g.intersection(box(lo, -W / 2, hi, W / 2))
            if strip.area > 1e-9:
                a0, a1 = strip.bounds[0], strip.bounds[2]
                if not (lo < a0 - 1e-6 and hi > a1 + 1e-6):
                    continue                                                  # a relief at the end of the bend
                if slot and abs(inside.area - (inside.bounds[2] - inside.bounds[0]) * (W + 2 * NEAR_T * t)) < 1e-3 * inside.area:
                    notes.append(f"{where}: a window across the bend; its sides run square to it, and how far its corners spread was not worked out")
                    continue
                how = "lies in the bend and would be stretched open"
            else:
                how = f"is {box(lo, -W / 2, hi, W / 2).distance(g):.2f} mm from the start of the bend, needs {NEAR_T * t:.2f} ({NEAR_T:g} t)"
            (notes if name in ok else bad).append(f"{where} {how}" + ("; allowed by the job" if name in ok else ""))
    return bad, notes


def _checked(job):
    odd = sorted(k for k in job if not k.startswith("_") and k not in KEYS)
    gone = sorted({"t", "k", "outline", "bends", "fixed"} - set(job))
    if odd or gone or job.get("units", "mm") != "mm":
        raise BadJob(f"fold: unknown keys {odd}, missing keys {gone}; lengths are mm")
    if not float(job["t"]) > 0 or not 0 < float(job["k"]) <= 0.5:
        raise BadJob(f"fold: thickness must be positive and the K-factor over 0 and at most 0.5, got {job['t']} and {job['k']}")
    if not isinstance(job["bends"], list) or not job["bends"] or len(job["outline"]) < 3 and not any(len(p) > 2 for p in job["outline"]):
        raise BadJob("fold: an outline and at least one bend")
    ids = set()
    bends = []
    for i, b in enumerate(job["bends"]):
        b = {"id": f"b{i + 1}", **b}
        if "hem" in b:
            if b["hem"] != "closed" or {"angle", "r"} & set(b):
                raise BadJob(f"fold: bend {b['id']}: a hem is 'closed', and has no angle and no r of its own")
            b.update(angle=180, r=0)
        if set(b) - BEND or {"line", "angle", "r", "dir"} - set(b) or b["dir"] not in ("up", "down") or b.get("line_at", "centre") not in ("centre", "start", "end"):
            raise BadJob(f"fold: bend {b['id']}: needs line, angle, r, dir (up or down) and optionally line_at (centre, start, end); got {sorted(b)}")
        if not 0 < float(b["angle"]) <= 270 or float(b["r"]) < 0 or b["id"] in ids:
            raise BadJob(f"fold: bend {b['id']}: angle over 0 and up to 270 degrees, radius not negative, ids not repeated")
        ids.add(b["id"])
        bends.append(b)
    from .formed import checked

    def fail(why):
        raise BadJob(f"fold: {why}")
    return {**job, "bends": bends, **({"formed": checked(job["formed"], bends, fail)} if job.get("formed") else {})}


def body(job, notes=None):
    """(solid, volume by hand) for feature_tree, every check of `fold` that needs no file already made. What was not worked out is added to the list `notes`"""
    j = _checked(job)
    r = fold(j)
    near, seen = near_bends(j, r["plan"])
    if near:
        raise FoldError("; ".join(near[:5]) + '. If that is meant, say so: "allow_near_bend": [its name]')
    if notes is not None:
        notes += seen
    s = r["solid"]
    if r["collisions"]:
        raise FoldError("; ".join(r["collisions"][:5]))
    v = sum(volume(x) for x in s.solids())
    thin = [h for h in r["hems"] if not h["pass"]]
    if len(s.solids()) != 1 or not s.is_valid or abs(v - r["volume_by_hand"]) > 1e-5 * v or thin:
        raise FoldError(f"fold: {len(s.solids())} bodies, {v:.6g} mm3 where the flat pattern gives {r['volume_by_hand']:.6g}" + (f"; hems that do not lie flat: {thin}" if thin else ""))
    return s.solids()[0], r["volume_by_hand"]


def verb(job, out, log, **opts):
    """fold a flat pattern (outline with arcs, holes, bend lines with angle, inside radius, up or down, K-factor) into the finished sheet metal solid; refuses a bend that would tear, overlap or cross another.
    Closed hems, and beads, louvres and gussets pressed in (`formed`, see formed.py), each against its own closed form; as a feature of feature_tree the folded body can be worked on.
    job: {"t", "k", "outline", "holes", "cutouts", "bends", "formed", "fixed", "requirements"}; the format is in fold.py. Writes STEP and fold.json."""
    from build123d import export_step
    j = _checked(job)
    try:
        r = fold(j)
    except FoldError as e:
        raise BadJob(f"fold: {e}")
    except (KeyError, TypeError, IndexError) as e:
        raise BadJob(f"fold: a corner, hole or bend is not written as fold.py says: {e!r}")
    s, want = r["solid"], r["volume_by_hand"]
    near, notes = near_bends(j, r["plan"])
    checks = {"clear_of_itself": {"pass": not r["collisions"], "found": r["collisions"][:10]},
              "openings_clear_of_bends": {"pass": not near, "rule": f"hole and cutout edges at least {NEAR_T:g} t from the start of a bend; reliefs at its ends and windows square across it excepted (sources in fold.py)",
                                          "found": near, **({"not_checked": notes} if notes else {})}}
    outputs = {}
    if not r["collisions"]:
        n, v = len(s.solids()), sum(volume(x) for x in s.solids())
        checks["one_body"] = {"pass": n == 1 and bool(s.is_valid), "bodies": n, "valid": bool(s.is_valid)}
        checks["volume"] = {"pass": abs(v - want) <= 1e-5 * want, "measured_mm3": round(v, 4), "from_the_blank_mm3": round(want, 4)}
        outputs["step"] = os.path.join(out, f"{job.get('name', 'folded')}.step")
        export_step(s.solids()[0] if n == 1 else s, outputs["step"])
        if r["hems"]:          # two layers that touch are one wall to unfold.py, so a hem is measured instead
            checks["hems_lie_flat"] = {"pass": all(h["pass"] for h in r["hems"]), "hems": r["hems"]}
        else:
            bare = outputs["step"]
            if r["formed"]:          # nor can it roll out a bead: the same folded sheet before anything was pressed in
                bare = os.path.join(out, "before_pressing.step")
                export_step(r["plain"].solids()[0], bare)
            checks["unfolds_to_the_blank"] = _unfolds(bare, r["plan"], j)
        if r["formed"]:
            checks["formed_by_hand"] = {"pass": True, "rows": r["formed"]}          # each was compared with its closed form on the way; one that differs stops the fold
        from .kernel_ext import gate
        bad = gate(outputs["step"])[1]
        checks["solid"] = {"pass": not bad, "faults": bad[:10]}
        if "requirements" in job:
            from .part_check import check_file
            rows, outputs["part_check"], _ = check_file(outputs["step"], job["requirements"], out)
            checks.update({(k if k not in checks else f"part_check.{k}"): v for k, v in rows.items()})
    outputs["report"] = os.path.join(out, "fold.json")
    with open(outputs["report"], "w") as f:
        json.dump({"bends": r["bends"], "checks": checks}, f, indent=1, default=str)
    log("fold", "info", bends=len(r["bends"]), failed=[k for k, v in checks.items() if not v["pass"]])
    bb = s.bounding_box().size
    return {"outputs": outputs, "checks": checks, "metrics": {"volume_mm3": round(s.volume, 4), "blank_area_mm2": round(r["plan"]["blank"].area, 4), "bbox_mm": [round(v, 4) for v in (bb.X, bb.Y, bb.Z)]}}


def _unfolds(step, P, job):
    """the folded file unrolled again by unfold.py, which knows nothing of this pattern: same area, same number of bends"""
    from build123d import import_step
    from .unfold import unfold
    u = unfold(import_step(step), P["k"], P["t"])
    if not u["ok"]:
        return {"pass": False, "why": u["reason"]}
    return {"pass": abs(u["flat_area"] - P["blank"].area) <= 1e-3 * P["blank"].area and len(u["bends"]) >= len(job["bends"]), "area_mm2": round(u["flat_area"], 3), "blank_mm2": round(P["blank"].area, 3),
            "bends": len(u["bends"])}
