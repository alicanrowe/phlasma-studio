"""Features pressed into a folded sheet, for fold.py (`"formed": [...]`): bead, louvre, gusset.

  bead     {"id", "type": "bead", "line": [[x, y], [x, y]], "r": radius inside its crest, "die_r": radius inside its foot, "depth", "dir": "up" | "down"}   round-nosed, both ends half round; a line of no
           length is a dimple. The wall keeps the sheet's thickness, measured square to itself; depth is how far a face of the sheet moves. At most r + die_r + t deep: beyond that it needs straight sides.
  louvre   the same and "side": [x, y]: half a bead, on that side of the line, open along the line. Deeper than the sheet is thick, or the cut edges never part.
  gusset   {"id", "type": "gusset", "bend": id, "at": mm along the bend line from its first point, "depth": from the corner of the two inside faces to the flat ridge, "width"}: a rib across the inside of a
           bend, hollow from outside (width - 2 t wide, the ridge t thick). Its corners are left sharp: round them with fillet_rest in feature_tree.
Coordinates are the flat pattern's. Each is placed on the piece of sheet it belongs to and carried round with it, must lie wholly on that piece (a gusset: on its bend and the two pieces beside it), and
its volume in the finished solid is compared with Pappus and plane trigonometry worked out here from the numbers alone.
Not here: stretching (a real press thins the wall), springback, straight-sided beads, and a louvre's true cut ends: where the raised edge still overlaps the sheet's thickness they stay joined."""
import math

import numpy as np

from . import kernel_ext as KX

FIELDS = {"bead": {"line", "r", "die_r", "depth", "dir"}, "louvre": {"line", "side", "r", "die_r", "depth", "dir"}, "gusset": {"bend", "at", "depth", "width"}}


def checked(rows, bends, fail):
    """the list with ids filled in, or fail(reason)"""
    out, ids = [], {b["id"] for b in bends}
    for i, f in enumerate(rows):
        f = {"id": f"p{i + 1}", **f}
        need = FIELDS.get(f.get("type"))
        if need is None or set(f) - {"id", "type", "note"} != need:
            fail(f"formed {f['id']}: type is bead, louvre or gusset, and each needs exactly its own fields {({k: sorted(v) for k, v in FIELDS.items()} if need is None else sorted(need))}; got {sorted(f)}")
        if f["type"] == "gusset" and f["bend"] not in ids:
            fail(f"formed {f['id']}: there is no bend {f['bend']!r}")
        if f["type"] != "gusset" and f["dir"] not in ("up", "down"):
            fail(f"formed {f['id']}: dir is up or down")
        if f["id"] in ids:
            fail(f"formed {f['id']}: the id is taken")
        ids.add(f["id"])
        out.append(f)
    return out


def _section(r, die, d, t):
    """(half section as a face in (across, up), foot half width, area, integral of x dA). Crest: centre (0, d - r), radii r and r + t. Foot: centre (x1, t + die), radii die + t and die. They touch where the
    wall leans by th, and th sweeps both"""
    from build123d import Edge, Face, Wire
    S = r + die + t
    th = math.acos(1 - d / S)
    x1, s, c = S * math.sin(th), math.sin(th), math.cos(th)
    at = lambda cx, cz, q, a, k: (cx + k * q * math.sin(a), cz + k * q * math.cos(a), 0)          # k 1: above a centre, -1: below it
    arc = lambda cx, cz, q, k: Edge.make_three_point_arc(at(cx, cz, q, 0, k), at(cx, cz, q, th / 2, k), at(cx, cz, q, th, k))
    E = [arc(0, d - r, r, 1), arc(x1, t + die, die + t, -1), Edge.make_line((x1, 0), (x1, t)), *([arc(x1, t + die, die, -1)] if die > 0 else []), arc(0, d - r, r + t, 1), Edge.make_line((0, d + t), (0, d))]
    area = th * t * (r + t / 2) + th * t * (die + t / 2)
    first = (1 - c) * ((r + t) ** 3 - r ** 3) / 3 + x1 * th * t * (die + t / 2) - (1 - c) * ((die + t) ** 3 - die ** 3) / 3
    return Face(Wire(E)), x1, area, first


def _bead(f, t, flats, fail):
    """(what to cut out, what to put in, mm3 gained, piece it lies on), in the flat pattern"""
    from build123d import Axis, Box, Cylinder, Plane, Pos, extrude, mirror, revolve
    r, die, d = (float(f[k]) for k in ("r", "die_r", "depth"))
    p, q = (np.array(v, float) for v in f["line"])
    L = float(np.linalg.norm(q - p))
    half = f["type"] == "louvre"
    if r <= 0 or die < 0 or d <= 0 or half and L < 1e-9:
        fail("r and depth must be positive, die_r not negative, and a louvre's line has a length")
    if d > r + die + t:
        fail(f"{d:g} deep is more than r + die_r + t = {r + die + t:g}: the wall would lean back over itself; take larger radii")
    if half and d <= t:
        fail(f"raised {d:g} in a sheet {t:g} thick, the cut edges never part")
    face, x1, area, first = _section(r, die, d, t)
    s = (q - p) / L if L > 1e-9 else np.array([1.0, 0.0])
    n = np.array([-s[1], s[0]])
    P3 = lambda v, z=0.0: (float(v[0]), float(v[1]), z)
    if half:
        n = n if (np.array(f["side"], float) - p) @ n > 0 else -n
    frame = Plane(origin=P3(p), x_dir=P3(n), z_dir=tuple(np.cross(P3(n), (0, 0, 1))))
    ends = [Plane(origin=P3(e), x_dir=P3(n)).location * revolve(Plane.XZ.location * face, axis=Axis.Z) for e in ([p, q] if L > 1e-9 else [p])]
    hole = [Pos(*P3(e, t / 2)) * Cylinder(x1, t) for e in ([p, q] if L > 1e-9 else [p])]
    mid = (p + q) / 2
    turn = Plane(origin=P3(mid), x_dir=P3(s)).location
    if L > 1e-9:
        out = 1.0 if np.cross(P3(n), (0, 0, 1)) @ np.array(P3(s)) > 0 else -1.0          # which way the sketch plane faces along the line
        side = frame.location * extrude(face, amount=L * out, dir=(0, 0, 1))
        body = [side] if half else [side, mirror(side, about=Plane(origin=P3(p), z_dir=P3(n)))]
        # only the outer half of each end: the straight part is between them
        keep = [Plane(origin=P3(e), x_dir=P3(s)).location * Pos(k * 2 * x1, 0, 0) * Box(4 * x1, 8 * x1, 8 * (d + t)) for e, k in ((p, -1), (q, 1))]
        body += [KX.combine(e, [k], "intersect")[0] for e, k in zip(ends, keep)]
        whole = body[0]
        for b in body[1:]:
            whole = KX.combine(whole, [b], "add")[0]
        block = turn * Pos(0, 0, t / 2) * Box(L, 2 * x1, t)
        foot = KX.combine(block, hole, "add")[0]
    else:
        whole, foot = ends[0], hole[0]
    if half:
        o = mid + n * 4 * x1
        room = Plane(origin=P3(o), x_dir=P3(s)).location * Box(2 * (L + 4 * x1), 8 * x1, 8 * (d + t))
        whole, foot = (KX.combine(b, [room], "intersect")[0] for b in (whole, foot))
    if f["dir"] == "down":
        whole = mirror(whole, about=Plane(origin=(0, 0, t / 2)))
    gain = (2 * L * area + 2 * math.pi * first - (2 * L * x1 + math.pi * x1 * x1) * t) * (.5 if half else 1.0)
    want = (2 * L * x1 + math.pi * x1 * x1) * (.5 if half else 1.0)
    under = foot.faces().sort_by()[0]
    for i, g in enumerate(flats):
        u = g & under
        if u and abs(sum(a.area for a in u.faces()) - want) <= 1e-6 * want:
            return foot, whole, gain, i
    fail(f"it does not lie wholly on one flat piece of the sheet: its foot is {2 * x1:.3f} wide, and the room ends at an edge, a hole or a bend")


def _corner(R, D, th, zc):
    """(face, area) in (across, up) between a corner of turn th rounded R about (0, zc) and the line square to its bisector, D from the sharp corner. None when that line cuts the round"""
    from build123d import Edge, Face, Wire
    b = (math.pi - th) / 2
    leg, tan = D / math.cos(b), R / math.tan(b)
    if leg <= tan + 1e-6 or D <= R * (1 / math.sin(b) - 1) + 1e-6:
        return None, 0.0
    V = (tan, zc - R)
    A, B = (V[0] - leg, V[1]), (V[0] + leg * math.cos(th), V[1] + leg * math.sin(th))
    on = lambda a: (R * math.sin(a), zc - R * math.cos(a), 0)
    E = [Edge.make_line((*A, 0), on(0)), Edge.make_three_point_arc(on(0), on(th / 2), on(th)), Edge.make_line(on(th), (*B, 0)), Edge.make_line((*B, 0), (*A, 0))]
    return Face(Wire(E)), D * D * math.tan(b) - R * R * (1 / math.tan(b) - th / 2)          # the triangle, less what the round takes off its tip


def _gusset(f, q, t, L, fail):
    """(hollow, rib, mm3 gained) in the sheet's frame before the bend's piece is carried round; L takes the bend's own frame there"""
    from build123d import Plane, extrude, mirror
    D, w = float(f["depth"]), float(f["width"])
    th, r = math.radians(float(q["b"]["angle"])), float(q["b"]["r"])
    if th >= math.pi - 1e-6:
        fail("a gusset needs a bend of less than 180 degrees")
    if w <= 2 * t:
        fail(f"{w:g} wide in a sheet {t:g} thick leaves no hollow for the punch: it has to be more than {2 * t:g}")
    b = (math.pi - th) / 2
    (rib, a1), (gap, a2) = _corner(r, D, th, t + r), _corner(r + t, D - t + t / math.sin(b), th, t + r)
    if rib is None or gap is None:
        fail(f"{D:g} from the corner does not clear the bend's own radius")
    p, e = (np.array(v, float) for v in q["b"]["line"])
    u = (e - p) / np.linalg.norm(e - p)
    here = p + u * float(f["at"])
    y = float((np.linalg.inv(L) @ np.array([*here, 0, 1]))[1])
    along = sorted(float((np.linalg.inv(L) @ np.array([v.X, v.Y, 0, 1]))[1]) for g in q["strips"] for v in g.vertices())
    if y - w / 2 < along[0] - 1e-9 or y + w / 2 > along[-1] + 1e-9:
        fail(f"it is {w:g} wide at {float(f['at']):g} along a bend line, and runs off the end of the bend")
    made = []
    for face, wide in ((gap, w - 2 * t), (rib, w)):
        s = Plane(origin=(0, y + wide / 2, 0), x_dir=(1, 0, 0), z_dir=(0, -1, 0)).location * extrude(face, amount=wide, dir=(0, 0, 1))
        made.append(mirror(s, about=Plane(origin=(0, 0, t / 2))) if q["b"]["dir"] == "down" else s)
    return made[0], made[1], w * a1 - (w - 2 * t) * a2


def press(solid, rows, P, M, put, local, volume, Error):
    """(solid with every feature pressed in, mm3 gained by hand, [history rows])"""
    total, out = 0.0, []
    for f in rows:
        def fail(why):
            raise Error(f"{f['type']} {f['id']}: {why}")
        if f["type"] == "gusset":
            q = next(b for b in P["bends"] if b["b"]["id"] == f["bend"])
            i = q["a"] if q["sg"] > 0 else q["c"]
            L = local(q)
            hollow, rib, gain = _gusset(f, q, P["t"], L, fail)
            steps = [("add", put(rib.solids()[0], M[i] @ L)), ("cut", put(hollow.solids()[0], M[i] @ L))]
        else:
            foot, whole, gain, i = _bead(f, P["t"], P["flats"], fail)
            steps = [("cut", put(foot.solids()[0], M[i])), ("add", put(whole.solids()[0], M[i]))]
        was = volume(solid)
        for op, tool in steps:
            solid = KX.combine(solid, [tool], op)[0]
        got = solid.solids()
        if len(got) != 1:
            fail(f"it leaves {len(got)} pieces")
        solid = got[0]
        now = volume(solid)
        if abs(now - was - gain) > 1e-5 * was:
            fail(f"it changes the part by {now - was:.4f} mm3 and by hand it is {gain:.4f}: it runs off the sheet, or into something beside it")
        total += gain
        out.append({"id": f["id"], "type": f["type"], "piece": i + 1, "gained_mm3": round(now - was, 4), "by_hand_mm3": round(gain, 4)})
    return solid, total, out
