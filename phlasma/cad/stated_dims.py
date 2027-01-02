"""One printed dimension measured on a finished part: the `dimension` requirement of part_check.

  {"type": "dimension", "value": "35.51", "of": [F, F]}            value as printed, as a string: it is met within half its last printed digit (35.51 within 0.005, 8.3 within 0.05), never looser than
                                                                   0.05 mm or 0.1 degree. So 40 is held to 0.05, not to 0.5. "tol_mm" (degrees for an angle) replaces that when the sheet gives a tolerance
  kind     length (default), diameter, radius, angle
  of       two features, or one for a diameter or radius
  every    [[F, F], ...] instead of `of`: the same dimension in several places ("4X", "TYP", both faces). The worst one counts
  along    [x, y, z] or "x": measure along this direction (a dimension drawn level between two points), instead of the shortest way
  reads    the id of the reading in read_sheet's list, see `sheet` in part_check.py
A feature F is named by a point within 2 mm of it, in the STEP's coordinates:
  {"plane": [x, y, z]}    the flat face there; add "normal": "+z" where two meet
  {"axis": [x, y, z]}     the axis of the cylinder, cone or torus whose face is nearest (a point ON THE WALL of the hole, or on its axis: anywhere inside the bore works when its wall is the nearest round face)
  {"round": [x, y, z]}    the round face there, for a diameter or radius: cylinder, sphere, torus (its tube radius)
  {"corner": [x, y, z]}   a corner (vertex) of the part
  {"meet": [[p], [p]]}    the sharp corner that two flat faces or cylinders would make if they ran on, as printed for rounded corners. It is a line: give `along`, or a plane as the other end
  {"touch": [[p], [p]]}   the line along which a flat face and a cylinder, or two cylinders, run into each other smoothly: the end of a straight piece between rounds
  {"side": [x, y, z], "to": "+x"}   the outermost point of the face there in that direction (the top of a round boss)
A feature that is not within reach of its point is an unmet dimension, never one taken from the next face."""
import math

import numpy as np

from phlasma.core.jobs import BadJob
from ._occ import occ

REACH = 2.0
KINDS = ("length", "diameter", "radius", "angle")
NAMES = {"plane": {"plane", "normal"}, "axis": {"axis"}, "round": {"round"}, "corner": {"corner"}, "meet": {"meet"}, "touch": {"touch"}, "side": {"side", "to"}}


class Gone(Exception):
    """the part has nothing where the dimension starts"""


def printed(q):
    """(value, tolerance)"""
    what = f"requirement {q.get('id')}"
    s = str(q["value"]).strip().replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        raise BadJob(f"{what}: value {q['value']!r} is not a number; leave R, the diameter sign and units out")
    if not math.isfinite(v) or v < 0:
        raise BadJob(f"{what}: value {q['value']!r} must not be negative")
    d = len(s.split(".")[1]) if "." in s and "e" not in s.lower() else 0
    return v, float(q["tol_mm"]) if "tol_mm" in q else min(0.5 * 10 ** -d, 0.1 if q.get("kind") == "angle" else 0.05)


class Part:
    """faces and corners of a shape, found by a point near them"""
    def __init__(self, shape):
        self.faces = shape.faces()
        self.corners = np.array([tuple(v) for v in shape.vertices()]).reshape(-1, 3)
        self.box = [(np.array(tuple(b.min)), np.array(tuple(b.max))) for b in (f.bounding_box() for f in self.faces)]
        self.what = {}

    def info(self, i):
        if i in self.what:
            return self.what[i]
        G, R = occ("GeomAbs").GeomAbs_SurfaceType, occ("TopAbs").TopAbs_Orientation.TopAbs_REVERSED
        f = self.faces[i].wrapped
        s = occ("BRepAdaptor").BRepAdaptor_Surface(f)
        v = lambda p: np.array([p.X(), p.Y(), p.Z()], float)
        t, out = s.GetType(), {"kind": "other"}
        if t == G.GeomAbs_Plane:
            p = s.Plane()
            n = v(p.Axis().Direction()) * (1 if p.Position().Direct() else -1) * (-1 if f.Orientation() == R else 1)
            out = {"kind": "plane", "n": n, "p": v(p.Location())}
        elif t in (G.GeomAbs_Cylinder, G.GeomAbs_Cone, G.GeomAbs_Torus):
            q = {G.GeomAbs_Cylinder: s.Cylinder, G.GeomAbs_Cone: s.Cone, G.GeomAbs_Torus: s.Torus}[t]()
            out = {"kind": "round" if t != G.GeomAbs_Cone else "cone", "d": v(q.Axis().Direction()), "p": v(q.Axis().Location())}
            if t != G.GeomAbs_Cone:
                out["r"] = float(q.Radius() if t == G.GeomAbs_Cylinder else q.MinorRadius())
        elif t == G.GeomAbs_Sphere:
            out = {"kind": "round", "p": v(s.Sphere().Location()), "r": float(s.Sphere().Radius())}
        self.what[i] = out
        return out

    def near(self, p, good, what, reach=REACH):
        """the nearest face that `good` accepts"""
        p = np.array(p, float)
        vert = occ("BRepBuilderAPI").BRepBuilderAPI_MakeVertex(occ("gp").gp_Pnt(*map(float, p))).Vertex()
        best = (reach, None)
        for lo, i in sorted((float(np.linalg.norm(np.maximum(0, np.maximum(a - p, p - b)))), i) for i, (a, b) in enumerate(self.box)):
            if lo > best[0]:
                break
            if not good(self.info(i)):
                continue
            d = occ("BRepExtrema").BRepExtrema_DistShapeShape(vert, self.faces[i].wrapped).Value()
            if d < best[0]:
                best = (d, i)
        if best[1] is None:
            raise Gone(f"no {what} within {reach:g} mm of {[round(float(c), 3) for c in p]}")
        return best[1]


def _point(p, what):
    a = np.array(p, float)
    if a.shape != (3,) or not np.isfinite(a).all():
        raise BadJob(f"{what}: a place is [x, y, z] in the STEP's coordinates, got {p!r}")
    return a


def resolve(part, F, what, direction):
    """a feature as {"plane": (n, p)} | {"line": (d, p)} | {"point": p} | {"r": r}, and the faces it stands on"""
    k = next((k for k in NAMES if isinstance(F, dict) and k in F), None)
    if k is None or set(F) - NAMES[k]:
        raise BadJob(f"{what}: a feature is one of {sorted(NAMES)} with a place, got {F!r}")
    if k == "plane":
        n = direction(F["normal"], what) if "normal" in F else None
        i = part.near(_point(F[k], what), lambda q: q["kind"] == "plane" and (n is None or q["n"] @ n > 0.9999), "flat face")
        return {"plane": (part.info(i)["n"], part.info(i)["p"])}, [i]
    if k == "axis":
        p = _point(F[k], what)
        on = [i for i in range(len(part.faces)) for q in [part.info(i)] if "d" in q and np.linalg.norm(np.cross(p - q["p"], q["d"])) < REACH and ((part.box[i][0] - REACH <= p) & (p <= part.box[i][1] + REACH)).all()]
        off = lambda i: float(np.linalg.norm(np.cross(p - part.info(i)["p"], part.info(i)["d"])))
        i = min(on, key=lambda i: (round(off(i), 3), part.info(i).get("r", 1e9))) if on else part.near(p, lambda q: "d" in q, "round face")
        return {"line": (part.info(i)["d"], part.info(i)["p"])}, []          # a place only: its size is still to be stated
    if k == "round":
        i = part.near(_point(F[k], what), lambda q: q["kind"] == "round", "round face")
        return {"r": part.info(i)["r"]}, [i]
    if k == "corner":
        p = _point(F[k], what)
        d = np.linalg.norm(part.corners - p, axis=1) if len(part.corners) else np.array([np.inf])
        if d.min() > REACH:
            raise Gone(f"no corner within {REACH:g} mm of {p.tolist()}")
        return {"point": part.corners[int(d.argmin())]}, []
    if k in ("meet", "touch"):
        if not isinstance(F[k], (list, tuple)) or len(F[k]) != 2:
            raise BadJob(f"{what}: {k} takes two places, one on each face")
        spots = [_point(p, what) for p in F[k]]
        i, j = (part.near(p, lambda q: q["kind"] == "plane" or "r" in q and "d" in q, "flat face or cylinder") for p in spots)
        return {"line": (_meet if k == "meet" else _touch)(part.info(i), part.info(j), *([spots] if k == "meet" else []))}, []
    n = direction(F.get("to", ""), what)
    i = part.near(_point(F[k], what), lambda q: True, "face")
    return {"point": _outermost(part.faces[i], n)}, [i]


def _meet(a, b, spots):
    """(direction, point) of the line where two flat faces, a flat face and a cylinder, or two cylinders would meet, run on; of two such lines the one nearer the places given"""
    if a["kind"] != "plane":
        a, b = b, a
    flat = b["kind"] == "plane"
    d = np.cross(a["n"], b["n"]) if flat else b["d"]
    if np.linalg.norm(d) < 1e-6:
        raise Gone("the two faces are parallel: they meet nowhere")
    d = d / np.linalg.norm(d)
    if flat:
        return d, np.linalg.solve(np.array([a["n"], b["n"], d]), [a["n"] @ a["p"], b["n"] @ b["p"], 0.0])
    if abs(a["n"] @ d) > 1e-4 if a["kind"] == "plane" else np.linalg.norm(np.cross(a["d"], d)) > 1e-4:
        raise Gone("the two faces do not meet in a straight line")
    c = b["p"] - (b["p"] @ d) * d
    if a["kind"] == "plane":
        n, h = a["n"], a["n"] @ (a["p"] - c)                       # the chord h off the middle
    else:
        e = a["p"] - (a["p"] @ d) * d - c
        D = np.linalg.norm(e)
        if D < 1e-6:
            raise Gone("the two cylinders are about one axis: they meet nowhere")
        n, h = e / D, (D * D + b["r"] ** 2 - a["r"] ** 2) / (2 * D)
    if abs(h) > b["r"]:
        raise Gone("run on, the two faces do not meet")
    t = np.cross(d, n) * math.sqrt(b["r"] ** 2 - h * h)
    flat_ = [p - (p @ d) * d for p in spots]
    return d, min((c + h * n + t, c + h * n - t), key=lambda q: sum(np.linalg.norm(q - p) for p in flat_))


def _touch(a, b):
    """(direction, point) of the line where a flat face and a cylinder, or two cylinders, are tangent"""
    if a["kind"] != "plane" and (b["kind"] == "plane" or b["r"] > a["r"]):
        a, b = b, a                                                    # a: the flat face, or the larger cylinder
    if "r" not in b or "d" not in b:
        raise Gone("two flat faces do not run into each other smoothly")
    d, c = b["d"], b["p"]
    if a["kind"] == "plane":
        s = a["n"] @ (c - a["p"])
        off, q, skew = abs(abs(s) - b["r"]), c - s * a["n"], abs(a["n"] @ d)
    else:
        e = c - a["p"]
        e = e - (e @ d) * d
        D = float(np.linalg.norm(e)) or 1e-12
        off, q, skew = min(abs(D - a["r"] - b["r"]), abs(D - a["r"] + b["r"])), c - e + e * a["r"] / D, float(np.linalg.norm(np.cross(a["d"], d)))
    if skew > 1e-4 or off > 1e-3:
        raise Gone(f"the two faces are not tangent (off by {off:.4f} mm)")
    return d, q


def _outermost(face, n):
    """the point of a face furthest along n: on a fine grid, then refined between its neighbours"""
    gp, T = occ("gp"), occ("gp").gp_Trsf()
    z = gp.gp_Ax3(gp.gp_Pnt(0, 0, 0), gp.gp_Dir(*map(float, n)))
    T.SetTransformation(z)
    s = occ("BRepBuilderAPI").BRepBuilderAPI_Transform(face.wrapped, T, True).Shape()
    b = occ("Bnd").Bnd_Box()
    occ("BRepBndLib").BRepBndLib.AddOptimal_s(s, b, False, False)
    return n * float(b.CornerMax().Z() - b.GetGap())


def gap(a, b, along):
    """the distance two resolved features stand apart"""
    if along is not None:
        def at(f):
            if "plane" in f:
                n, p = f["plane"]
                if abs(n @ along) < 0.99999:
                    raise BadJob("`along` must be square to the flat face it is measured from")
                return p @ along
            if "line" in f:
                d, p = f["line"]
                if abs(d @ along) > 1e-4:
                    raise BadJob("`along` must be square to an axis it is measured from")
                return p @ along
            return f["point"] @ along
        return abs(at(b) - at(a))
    if "plane" not in a:
        a, b = b, a
    if "plane" in a:
        n, p = a["plane"]
        if "plane" in b and np.linalg.norm(np.cross(n, b["plane"][0])) > 1e-4 or "line" in b and abs(n @ b["line"][0]) > 1e-4:
            raise Gone(f"the two are not parallel (off by {math.degrees(math.asin(min(1, np.linalg.norm(np.cross(n, b['plane'][0])) if 'plane' in b else abs(n @ b['line'][0])))):.3f} degrees), so they have no one distance")
        q = b["plane"][1] if "plane" in b else b["line"][1] if "line" in b else b["point"]
        return abs(n @ (q - p))
    if "line" not in a:
        a, b = b, a
    if "line" in a:
        d, p = a["line"]
        if "line" in b:
            e, q = b["line"]
            c = np.cross(d, e)
            if np.linalg.norm(c) > 1e-4:
                return abs((q - p) @ c) / np.linalg.norm(c)
        else:
            q = b["point"]
        return float(np.linalg.norm(np.cross(q - p, d)))
    return float(np.linalg.norm(b["point"] - a["point"]))


def angle(a, b, value):
    """degrees between two faces or axes. A drawing shows one of two angles that add up to 180; the one nearer the stated value is meant"""
    def v(f):
        if "plane" in f:
            return f["plane"][0], True
        if "line" in f:
            return f["line"][0], False
        raise BadJob("an angle is between flat faces or axes")
    (p, x), (q, y) = v(a), v(b)
    g = math.degrees(math.atan2(np.linalg.norm(np.cross(p, q)), p @ q))
    if x != y:
        g = abs(90 - g)
    return min((g, 180 - g), key=lambda c: abs(c - value))


def dimension(part, q, direction):
    """(met, stated, measured, faces) for one `dimension` requirement"""
    what, kind = f"requirement {q['id']}", q.get("kind", "length")
    if kind not in KINDS:
        raise BadJob(f"{what}: kind {kind!r} is not one of {KINDS}")
    if ("of" in q) == ("every" in q):
        raise BadJob(f"{what}: give 'of' (the features it runs between) or 'every' (a list of those)")
    v, tol = printed(q)
    places = [q["of"]] if "of" in q else q["every"]
    need = 1 if kind in ("diameter", "radius") else 2
    if not isinstance(places, list) or not places or any(not isinstance(p, list) or len(p) != need for p in places):
        raise BadJob(f"{what}: a {kind} takes {need} feature{'s' if need > 1 else ''} in a list")
    along = direction(q["along"], what) if "along" in q else None
    got, faces, why = [], [], []
    for p in places:
        try:
            fs = [resolve(part, F, what, direction) for F in p]
            faces += [i for _, f in fs for i in f]
            a = [f for f, _ in fs]
            if need == 1:
                if "r" not in a[0]:
                    raise BadJob(f"{what}: a {kind} is measured on {{'round': [x, y, z]}}")
                m = a[0]["r"] * (2 if kind == "diameter" else 1)
            elif any("r" in f for f in a):
                raise BadJob(f"{what}: 'round' is for a diameter or radius; for a distance use axis or side")
            else:
                m = angle(*a, v) if kind == "angle" else gap(*a, along)
            got.append(float(m))
        except Gone as e:
            why.append(str(e))
    worst = max(got, key=lambda m: abs(m - v)) if got else None
    met = not why and abs(worst - v) <= tol + 1e-7
    out = {"worst": None if worst is None else round(worst, 4), "off_by": None if worst is None else round(worst - v, 4), "places": len(places)}
    if len(got) > 1:
        out["all"] = [round(m, 4) for m in got]
    if why:
        out["missing"] = why
    return met, {"value": q["value"], "kind": kind, "within": round(tol, 6)}, out, faces


def against_sheet(path, rows, left_out):
    """is every dimension found and read on the sheet also asked of the part, with the same number? `path`: read_sheet's found.json of the run that checked the readings"""
    import json
    try:
        with open(path) as f:
            s = json.load(f)
        read, unread = s["readings"], s["spans_not_read"]
    except (OSError, ValueError, KeyError):
        raise BadJob(f"sheet: {path} is not a found.json of read_sheet with its spans_not_read list: run read_sheet again with your dimensions")
    if not read:
        raise BadJob("sheet: no readings in that found.json: hand read_sheet your dimensions first")
    if not isinstance(left_out, dict) or any(not str(w).strip() for w in left_out.values()):
        raise BadJob("left_out is {reading id: why it is not asked of the part}")
    asked = {}
    for q in rows:
        for i in ([q["reads"]] if isinstance(q.get("reads"), str) else q.get("reads") or []):
            asked.setdefault(i, []).append(q)
    ghost = sorted((set(asked) | set(left_out)) - set(read))
    forgot = {i: r["read"] for i, r in read.items() if i not in asked and i not in left_out}
    other = {i: f"read as {read[i]['read']:g}, asked of the part as {q['value']}" for i, Q in asked.items() if i in read for q in Q if abs(printed(q)[0] - read[i]["read"]) > 1e-9}
    return {"pass": not forgot and not other and not unread and not ghost, "readings": len(read), "asked": len(set(asked) & set(read)), "left_out": left_out, "never_asked": forgot, "different_number": other,
            "spans_nobody_read": unread, "unknown_ids": ghost}


def from_reconciled(path, left_out):
    """(dimension rows, the check that none was dropped) from the reconciled.json of `cad reconcile`"""
    import json
    try:
        with open(path) as f:
            s = json.load(f)
        rows, none = s["requirements"], {**s["no_requirement"], **{i: f"set aside: {w}" for i, w in s["set_aside"].items()}}
    except (OSError, ValueError, KeyError):
        raise BadJob(f"reconciled: {path} is not a reconciled.json of cad reconcile")
    open_ = {i: w for i, w in none.items() if i not in left_out}
    return rows, {"reconciled_all_measured": {"pass": not open_, "rows": len(rows), "not_on_the_part": open_, **({"left_out": {i: left_out[i] for i in none if i in left_out}} if set(none) & set(left_out) else {})}}
