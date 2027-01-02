"""Edit an imported STEP by operations on features named by their geometry, never by a face number.

job: {"step": "in.step", "ops": [ ... ], "expect": {"volume_delta_mm3": v, "tol_pct": 0.5}, "requirements": [ ...part_check rows... ], "name": "out"}. Lengths in mm.
A hole `select` is {"d_mm", "at": [x, y, z] (a point anywhere on its axis), "axis"}; each key is optional, but the selection must match exactly one hole.
  {"op": "resize_hole", "select", "d_mm"}                          open up or close down; its mouth and floor must be flat
  {"op": "move_hole", "select", "by": [dx, dy, dz]}                same hole, axis moved
  {"op": "remove_hole", "select"}                                  filled, with its chamfer and drill point
  {"op": "add_hole", "at": mouth, "axis": "-z" (into the part), "d_mm", "depth_mm" | "through": true}   a counterbore may sit over an existing hole
  {"op": "add" | "cut", "tree": {...}}                             a brep.py tree (box, cylinder, cone, extrude, revolve ...) fused on or cut away
  {"op": "move_face", "select": {"normal", "offset_mm", "at"}, "by_mm"}   a flat face moved along its normal (+ adds, - removes); every face it matches must be wanted: "count".
      Only that face moves. Where a neighbour does not run straight on (a fillet, chamfer or drafted wall) a step is left, and the check fails unless "allow_step": true says it is wanted
  {"op": "remove_faces", "select": {...} | [{...}, ...]}           delete a fillet, chamfer, groove or boss and heal: the neighbours are extended to meet
  {"op": "fillet" | "chamfer", "select": {"d_mm", "at": centre, "axis"}, "r_mm"}   full circular edges, or the outline of a face: "select": {"face": {...}, "loop": "outer" | "inner" | "all"}
A face `select` is {"kind": "plane"|"cylinder"|"cone"|"torus", "r_mm" (cylinder or torus tube), "R_mm" (torus), "axis"/"normal", "offset_mm", "at" (on the axis, or for a plane
on the face), "within": [[min], [max]] (the whole face lies in this box), "count"}. count defaults to 1; any other number of matches is refused with the candidates listed.
Checks on the re-read file: each operation left the feature it says (`op_1` ...), valid solid, same number of bodies, volume accounted for, and everything outside the operations'
own boxes unchanged (`unchanged_elsewhere`: a face clear of the boxes must have its twin; one that reaches into a box, or has no twin, is sampled outside the boxes)."""
import json
import os

import numpy as np

from phlasma.core.jobs import BadJob
from ._occ import occ
from . import edges_ext as X
from . import part_check as PC
from .volume import volume, volume_change

KEYS = {"resize_hole": {"select", "d_mm"}, "move_hole": {"select", "by"}, "remove_hole": {"select"}, "add_hole": {"at", "axis", "d_mm", "depth_mm", "through"}, "add": {"tree"}, "cut": {"tree"},
        "move_face": {"select", "by_mm"}, "remove_faces": {"select"}, "fillet": {"select", "r_mm"}, "chamfer": {"select", "r_mm"}}
SEL = {"hole": {"d_mm", "at", "axis"}, "face": {"kind", "r_mm", "R_mm", "axis", "normal", "offset_mm", "at", "within", "count"}, "edge": {"d_mm", "at", "axis", "count", "face", "loop"}}
PAD = 0.01
NOISE = 3e-6        # OpenCascade's volume integral of a whole part is good to about 1e-6 of it (0.26 mm3 seen on a 297162 mm3 casting), which a small edit has to be read through


def _sel(op, kind, tag):
    s = op["select"]
    odd = sorted(set(s) - SEL[kind]) if isinstance(s, dict) else ["not an object"]
    if odd or not s:
        raise BadJob(f"{tag}: select has unknown keys {odd}; a {kind} is selected by {sorted(SEL[kind])}")
    for k in ("at", "axis", "normal"):
        v = s.get(k)
        if v is not None and not isinstance(v, str) and (not isinstance(v, (list, tuple)) or len(v) != 3 or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in v)):
            raise BadJob(f"{tag}: select {k} needs three numbers [x, y, z], got {v!r}")
    if isinstance(s.get("at"), str):
        raise BadJob(f"{tag}: select at needs three numbers [x, y, z], got {s['at']!r}")
    return s


def _off_axis(p, o, d):
    w = np.asarray(p, float) - o
    return float(np.linalg.norm(w - (w @ d) * d))


def _only(got, pool, n, tag, say):
    if len(got) != n:
        show = "; ".join(say(f) for f in (got or pool)[:12])
        raise BadJob(f"{tag}: the selection matches {len(got)}, wanted {n}. {'Matches' if got else 'Nothing matches; there are'}: {show}")
    return got


def _hole(shape, op, tag):
    s = _sel(op, "hole", tag)
    pool = PC.measure(shape)["holes"]
    got = [h for h in pool if ("d_mm" not in s or abs(h["d_mm"] - s["d_mm"]) <= PC.TOL_D) and ("at" not in s or _off_axis(s["at"], h["p"], h["axis"]) <= PC.TOL)
           and ("axis" not in s or np.linalg.norm(np.cross(PC._dir(s["axis"], tag), h["axis"])) < 2e-3)]
    return _only(got, pool, 1, tag, PC._say)[0]


def _faces(shape, op, tag):
    s = _sel(op, "face", tag)
    A, G = occ("BRepAdaptor"), occ("GeomAbs").GeomAbs_SurfaceType
    kinds = {"plane": G.GeomAbs_Plane, "cylinder": G.GeomAbs_Cylinder, "cone": G.GeomAbs_Cone, "torus": G.GeomAbs_Torus}
    want = s.get("kind", "plane" if op["op"] == "move_face" else None)
    if want not in kinds:
        raise BadJob(f"{tag}: select needs kind, one of {sorted(kinds)}")
    got, pool = [], []
    for f in shape.faces():
        a = A.BRepAdaptor_Surface(f.wrapped)
        if a.GetType() != kinds[want]:
            continue
        c = np.array(tuple(f.center()))
        row = {"face": f, "c": c, "area": f.area}
        if want == "plane":
            n = np.array(tuple(f.normal_at(f.center())))
            row.update(axis=n, off=float(n @ c))
            ok = ("normal" not in s or n @ PC._dir(s["normal"], tag) > 1 - 1e-6) and ("offset_mm" not in s or abs(row["off"] - s["offset_mm"]) <= PC.TOL)
            ok = ok and ("at" not in s or _dist(f, s["at"]) <= PC.TOL)
        else:
            q = {"cylinder": a.Cylinder, "cone": a.Cone, "torus": a.Torus}[want]()
            o, d = PC._v(q.Axis().Location()), PC._v(q.Axis().Direction())
            r = None if want == "cone" else float(q.Radius() if want == "cylinder" else q.MinorRadius())
            row.update(axis=d, o=o, r=r, R=float(q.MajorRadius()) if want == "torus" else None)
            ok = ("r_mm" not in s or (r is not None and abs(r - s["r_mm"]) <= PC.TOL_D)) and ("R_mm" not in s or (row["R"] is not None and abs(row["R"] - s["R_mm"]) <= PC.TOL_D))
            ok = ok and ("at" not in s or _off_axis(s["at"], o, d) <= PC.TOL) and ("axis" not in s or np.linalg.norm(np.cross(PC._dir(s["axis"], tag), d)) < 2e-3)
        if "within" in s:
            b = f.bounding_box()
            lo, hi = np.array(s["within"], float)
            ok = ok and bool(np.all(np.array(tuple(b.min)) >= lo - PC.TOL) and np.all(np.array(tuple(b.max)) <= hi + PC.TOL))
        pool.append(row)
        if ok:
            got.append(row)

    def say(x):
        return f"{want} centre {x['c'].round(3).tolist()} area {x['area']:.3f}" + (f" offset {x['off']:.3f}" if want == "plane" else f" r {x['r']}" if x["r"] else "")
    return _only(got, pool, int(s.get("count", 1)), tag, say)


def _edges(shape, op, tag):
    s = _sel(op, "edge", tag)
    if "face" in s or "loop" in s:
        if set(s) != {"face", "loop"} or s["loop"] not in ("outer", "inner", "all") or not isinstance(s["face"], dict) or s["face"].get("count", 1) != 1:
            raise BadJob(f"{tag}: an outline is selected by face (one face) and loop ('outer', 'inner' or 'all'), got {s}")
        f = _faces(shape, {"op": "move_face", "select": s["face"]}, tag)[0]["face"]
        got = X.loop_edges(shape, f, s["loop"])
        if not got or any(x["phi"] is None or x["phi"] > np.pi - 1e-3 for x in got):
            raise BadJob(f"{tag}: that face has no such outline, or part of it is not a corner (the face next to it runs on smoothly)")
        return got
    pool = []
    for e in shape.edges():
        if e.geom_type.name == "CIRCLE" and e.is_closed:
            pool.append({"edge": e, "d": 2 * e.radius, "c": np.array(tuple(e.arc_center)), "n": np.array(tuple(e.normal()))})
    got = [x for x in pool if ("d_mm" not in s or abs(x["d"] - s["d_mm"]) <= PC.TOL_D) and ("at" not in s or np.linalg.norm(x["c"] - s["at"]) <= PC.TOL)
           and ("axis" not in s or np.linalg.norm(np.cross(PC._dir(s["axis"], tag), x["n"])) < 2e-3)]
    return _only(got, pool, int(s.get("count", 1)), tag, lambda x: f"circle dia {x['d']:.3f} at {x['c'].round(3).tolist()}")


def _dist(shape, p):
    from build123d import Vertex
    return float(shape.distance_to(Vertex(*[float(x) for x in p])))


def _box(shape, pad=PAD):
    b = shape.bounding_box()
    return np.array(tuple(b.min)) - pad, np.array(tuple(b.max)) + pad


def _cyl(a, d, r, h):
    from build123d import Plane, Solid
    return Solid.make_cylinder(r, h, Plane(origin=tuple(float(x) for x in a), z_dir=tuple(float(x) for x in d)))


def _defeature(shape, faces, tag):
    """OpenCascade defeaturing: drop the faces, extend the neighbours until they meet"""
    b = occ("BRepAlgoAPI").BRepAlgoAPI_Defeaturing()
    b.SetShape(shape.wrapped)
    for f in faces:
        b.AddFaceToRemove(f.wrapped)
    b.Build()
    if not b.IsDone() or (hasattr(b, "HasErrors") and b.HasErrors()):
        raise BadJob(f"{tag}: the faces cannot be removed: their neighbours do not meet when extended")
    from build123d import Compound
    s = b.Shape()
    out = Compound(s) if s.ShapeType().name == "TopAbs_COMPOUND" else type(shape)(s)
    if abs(out.volume - shape.volume) < 1e-9:
        raise BadJob(f"{tag}: removing the faces changed nothing")
    return out


def _flat_ends(h, m, tag):
    """resize needs a flat mouth and floor, so that a plain cylinder is the whole difference"""
    for e in h["t"]:
        if not any(abs(abs(q["n"] @ h["axis"]) - 1) < 1e-6 and abs(float(q["c"] @ h["axis"]) - e) < 1e-3 and q["face"] in h["dress"] for q in m["planes"]):
            raise BadJob(f"{tag}: this hole does not end on flat faces square to it (a chamfer, drill point or curved surface): remove it and add the new one")


def _find(shape, d, at, axis):
    return [h for h in PC.measure(shape)["holes"] if abs(h["d_mm"] - d) <= PC.TOL_D and _off_axis(at, h["p"], h["axis"]) <= PC.TOL and np.linalg.norm(np.cross(axis, h["axis"])) < 2e-3]


def apply(shape, op, tag):
    """-> (new shape, [boxes the operation may change], check(final shape) -> row)"""
    k = op.get("op")
    if k not in KEYS:
        raise BadJob(f"{tag}: unknown operation {k!r}; known: {sorted(KEYS)}")
    odd, need = sorted(set(op) - KEYS[k] - {"op", "note"} - ({"allow_step"} if k == "move_face" else set())), sorted(KEYS[k] - set(op) - {"depth_mm", "through"})
    if odd or need:
        raise BadJob(f"{tag} ({k}): unknown keys {odd}, missing keys {need}")
    v0 = shape.volume
    if k in ("resize_hole", "move_hole", "remove_hole"):
        h = _hole(shape, op, tag)
        d, ax, o, (t0, t1) = h["d_mm"], h["axis"], h["p"], h["t"]
        old = _cyl(o + ax * t0, ax, d / 2, t1 - t0)
        if k == "resize_hole":
            new = float(op["d_mm"])
            if not new > 0 or abs(new - d) < 1e-6:
                raise BadJob(f"{tag}: the new diameter must be positive and not the present {d:.3f}")
            _flat_ends(h, PC.measure(shape), tag)
            tool = _cyl(o + ax * t0, ax, new / 2, t1 - t0)
            out = shape - tool if new > d else shape + (old - tool)

            def done(s):
                f = _find(s, new, h["point"], ax)
                ok = len(f) == 1 and f[0]["through"] == h["through"] and abs(f[0]["depth_mm"] - h["depth_mm"]) <= PC.TOL
                return {"pass": ok and (abs(new - d) <= PC.TOL_D or not _find(s, d, h["point"], ax)), "was": PC._say(h), "now": [PC._say(x) for x in f] or f"no full dia {new} hole: it breaks out of the part"}
            return out, [_box(tool if new > d else old)], done
        all_f = shape.faces()
        m = PC.measure(shape)
        gone = list(h["faces"])
        gone += [n for c in m["cones"] for n in c["faces"] if n in h["dress"] and c["concave"]]
        gone += [q["face"] for q in m["planes"] if q["face"] in h["dress"] and not h["through"] and h["opens"] is not None and q["n"] @ h["opens"] > 0.999
                 and abs(float(q["c"] @ ax) - (t0 if h["opens"] @ ax > 0 else t1)) < 2e-2 and q["area"] <= np.pi * d * d / 4 * 1.001]
        box = [_box(all_f[i]) for i in gone]
        out = _defeature(shape, [all_f[i] for i in gone], tag)
        if k == "remove_hole":
            return out, box, lambda s: {"pass": not _find(s, d, h["point"], ax), "removed": PC._say(h)}
        by = np.array(op["by"], float)
        if by.shape != (3,) or np.linalg.norm(by - (by @ ax) * ax) < 1e-6:
            raise BadJob(f"{tag}: by must be three numbers and must move the axis sideways")
        if len(gone) > len(h["faces"]) + (0 if h["through"] else 1):
            raise BadJob(f"{tag}: this hole has a chamfer or drill point: remove it and add the new one")
        tool = _cyl(o + ax * t0 + by, ax, d / 2, t1 - t0)

        def moved(s):
            f = _find(s, d, h["point"] + by, ax)
            return {"pass": len(f) == 1 and f[0]["through"] == h["through"] and not _find(s, d, h["point"], ax), "was": PC._say(h), "now": [PC._say(x) for x in f]}
        return out - tool, box + [_box(tool)], moved
    if k == "add_hole":
        d, at, ax = float(op["d_mm"]), np.array(op["at"], float), PC._dir(op["axis"], tag)
        if ("depth_mm" in op) == bool(op.get("through")) or not d > 0:
            raise BadJob(f"{tag}: give a positive d_mm and either depth_mm or through: true")
        inside = PC.Inside(shape)
        u, w = PC._ring(ax)
        rim = [at + 0.485 * d * (np.cos(a) * u + np.sin(a) * w) for a in np.arange(12) * np.pi / 6]
        over = all(inside(p + ax * 0.01) and not inside(p - ax * 0.01) for p in rim)            # a counterbore over a hole that is there: nothing on the axis, metal all round the rim
        if inside(at - ax * 0.01) or not (inside(at + ax * 0.01) or over):
            raise BadJob(f"{tag}: {op['at']} is not on the surface with material ahead of it along the axis (at is the mouth, axis points into the part)")
        lo, hi = _box(shape)
        depth = float(op["depth_mm"]) if "depth_mm" in op else float(np.linalg.norm(hi - lo))
        if not depth > 0:
            raise BadJob(f"{tag}: depth_mm must be positive")
        tool = _cyl(at, ax, d / 2, depth)

        def added(s):
            f = _find(s, d, at, ax)
            ok = len(f) >= 1 and (all(x["through"] for x in f) if op.get("through") else any(not x["through"] and abs(x["depth_mm"] - depth) <= PC.TOL for x in f))
            return {"pass": ok, "now": [PC._say(x) for x in f], "wanted": "through" if op.get("through") else f"{depth} deep"}
        return shape - tool, [_box(tool)], added
    if k in ("add", "cut"):
        from . import brep
        try:
            tool = brep.build(op["tree"])
        except (brep.TreeError, KeyError, TypeError) as e:
            raise BadJob(f"{tag}: tree: {e!r}")
        out, want = _boolean(k, shape, tool, v0, tag)
        row = {"pass": True, "delta_mm3": round(out.volume - v0, 4), "tool_minus_overlap_mm3" if k == "add" else "minus_overlap_mm3": round(want, 4)}
        return out, [_box(tool)], lambda s: row
    if k == "move_face":
        fs, by = _faces(shape, op, tag), float(op["by_mm"])
        if abs(by) < 1e-6:
            raise BadJob(f"{tag}: by_mm is zero")
        from build123d import Vector, extrude
        out, boxes, want, hit, ledge = shape, [], 0.0, 0.0, []
        for x in fs:
            ledge += X.walls_beside(shape, x["face"], x["axis"])
            tool = extrude(x["face"], amount=abs(by), dir=Vector(*(x["axis"] * np.sign(by))))
            boxes.append(_box(tool))
            want += x["area"] * by
            both = shape & tool
            over = sum(s.volume for s in both.solids()) if both else 0.0
            hit += over if by > 0 else tool.volume - over
            out = X.join(out, tool, [x["face"]], by > 0)
        dv, err = volume_change(shape, out)
        row = {"pass": (not ledge or bool(op.get("allow_step"))) and hit <= 1e-3 * abs(want) and abs(dv - want) <= 1e-3 * abs(want) + min(err, NOISE * v0), "delta_mm3": round(dv, 4), "area_x_distance_mm3": round(want, 4),
               "ran_into_mm3": round(hit, 4), "faces": len(fs), "step_left_beside": ledge[:12], "steps": len(ledge), "note": "the walls round the face are carried on straight, and the space moved through must be empty (or, moving in, solid)"}
        return out, boxes, lambda s: row
    if k == "remove_faces":
        fs = [x for s in (op["select"] if isinstance(op["select"], list) else [op["select"]]) for x in _faces(shape, {**op, "select": s}, tag)]
        out = _defeature(shape, [x["face"] for x in fs], tag)
        row = {"pass": True, "faces_removed": len(fs), "delta_mm3": round(volume_change(shape, out)[0], 4)}
        return out, [_box(x["face"]) for x in fs], lambda s: row
    es, r = _edges(shape, op, tag), float(op["r_mm"])
    from build123d import chamfer, fillet
    try:
        out = (fillet if k == "fillet" else chamfer)([x["edge"] for x in es], r)
    except Exception as e:
        raise BadJob(f"{tag}: OpenCascade cannot {k} this edge at {r}: {str(e)[:80]}")

    if "p" in es[0]:                # an outline: the new surface must lie where a ball (or a flat) of that size leaves it, seen from the middle of every old edge
        def outline(s):
            d = [(_dist(s, e["p"]), X.blend_gap(k, r, e["phi"])) for e in es]
            bad = [e["p"].round(3).tolist() for e, (a, b) in zip(es, d) if abs(a - b) > 0.02 * b + 1e-3]
            return {"pass": not bad, "edges": len(es), "edge_length_mm": round(sum(e["edge"].length for e in es), 4), "not_as_stated_at": bad[:6]}
        return out, [b for e in es for b in X.boxes_along(e["edge"], r / np.tan(e["phi"] / 2) + PAD, 2 * r)], outline

    def blended(s):
        n = sum(1 for x in PC.measure(s)["radii"] if abs(x["r_mm"] - r) <= PC.TOL_D and any(np.linalg.norm(x["point"] - e["c"]) <= 1.5 * r for e in es)) if k == "fillet" else len(es)
        return {"pass": n >= len(es), "edges": len(es), "blend_faces_found": n}
    return out, [_box(x["edge"], r + PAD) for x in es], blended


def _bop(name, a, b, tol):
    """one OpenCascade boolean at a fuzzy tolerance (0: none), as a build123d compound"""
    from build123d import Compound
    op = getattr(occ("BRepAlgoAPI"), f"BRepAlgoAPI_{name}")(a.wrapped, b.wrapped)
    if tol:
        op.SetFuzzyValue(tol)
        op.Build()
    return Compound(op.Shape())


def _boolean(k, shape, tool, v0, tag, bop=_bop):
    """fuse or cut, believed only if the three booleans of the same two shapes agree: V(t) = V(a & t) + V(t - a), and the result's volume changed by V(t - a) (add) or -V(a & t) (cut).
    Where a tool face lies within microns of a part face, OpenCascade can drop the part, drop the tool, return the complement or leave the two unjoined, all without an error (seen on a
    1197-face casting). A set that disagrees is tried again at a fuzzy tolerance of up to 1e-4 mm, and refused if none agrees."""
    vol, vt, seen = lambda x: sum(s.volume for s in x.solids()), tool.volume, []
    near = lambda x, y: abs(x - y) <= 1e-4 * abs(y) + 1e-3 + NOISE * v0
    for tol in (0, 1e-6, 1e-5, 1e-4):
        both, rest = vol(bop("Common", shape, tool, tol)), vol(bop("Cut", tool, shape, tol))
        want = vt - both if k == "add" else -both
        if near(both + rest, vt):
            if abs(want) < 1e-6:
                raise BadJob(f"{tag}: the {k} changes nothing ({'the shape is already there' if k == 'add' else 'the cutter misses the part'})")
            out = shape + tool if k == "add" and not tol else shape - tool if not tol else bop("Fuse" if k == "add" else "Cut", shape, tool, tol)
            if near(vol(out) - v0, want):
                return out, want
            seen.append(f"fuzzy {tol}: volume changed by {vol(out) - v0:.3f}, should be {want:.3f}")
        else:
            seen.append(f"fuzzy {tol}: overlap {both:.3f} + rest {rest:.3f} is not the tool's {vt:.3f}")
    raise BadJob(f"{tag}: OpenCascade's {k} does not add up ({'; '.join(seen)} mm3). "
                 "A tool face that nearly coincides with a face of the part does this: give its position exactly, or overlap it clearly")


def _touches(f, boxes):
    lo, hi = _box(f, 0.0)
    return any(np.all(lo <= b) and np.all(hi >= a) for a, b in boxes)


def _probe(faces, own, other, boxes, n=5, eps=0.01):
    """points of these faces clear of the boxes, stepped eps to both sides: the other solid must have material behind and none in front.
    A point where the faces' own solid fails that test too (a loose edge, a wall thinner than eps) says nothing and is left out.
    A miss is confirmed by distance (the first six are; after that the part has plainly changed). Returns (points tried, misses)"""
    A, T, inside, home = occ("BRepAdaptor"), occ("BRepTopAdaptor"), PC.Inside(other), PC.Inside(own)
    X, V, shells = occ("BRepExtrema"), occ("BRepBuilderAPI"), other.shells()

    def off(q):
        """distance from a point to the other solid's skin: OpenCascade's in/out test answers "out" on both sides of some B-spline faces, so a miss is only a miss when the skin is not there either"""
        v = V.BRepBuilderAPI_MakeVertex(gp.gp_Pnt(*map(float, q))).Vertex()
        return min(X.BRepExtrema_DistShapeShape(v, h.wrapped).Value() for h in shells)
    gp, IN, REV = occ("gp"), occ("TopAbs").TopAbs_State.TopAbs_IN, occ("TopAbs").TopAbs_Orientation.TopAbs_REVERSED
    tried, miss = 0, []
    for f in faces:
        s, cl = A.BRepAdaptor_Surface(f.wrapped), T.BRepTopAdaptor_FClass2d(f.wrapped, 1e-6)
        u0, u1, v0, v1 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()
        for i in range(n):
            for j in range(n):
                u, v = u0 + (u1 - u0) * (i + 0.5) / n, v0 + (v1 - v0) * (j + 0.5) / n
                if cl.Perform(gp.gp_Pnt2d(u, v)) != IN:
                    continue
                p, a, b = gp.gp_Pnt(), gp.gp_Vec(), gp.gp_Vec()
                s.D1(u, v, p, a, b)
                q, nr = PC._v(p), np.cross(PC._v(a), PC._v(b))
                if np.linalg.norm(nr) < 1e-12 or any(np.all(q >= lo - 2 * eps) and np.all(q <= hi + 2 * eps) for lo, hi in boxes):
                    continue
                nr = nr / np.linalg.norm(nr) * (-1 if f.wrapped.Orientation() == REV else 1)
                tried += 1
                if (not inside(q - eps * nr) or inside(q + eps * nr)) and home(q - eps * nr) and not home(q + eps * nr) and (len(miss) >= 6 or off(q) > eps):
                    miss.append(q.round(3).tolist())
                    if len(miss) >= 200:             # plainly another part; the count is then a lower bound
                        return tried, miss
    return tried, miss


def unchanged(old, new, boxes):
    """what differs between two solids outside the boxes"""
    def key(f):
        c = f.center()
        return f.geom_type.name, tuple(round(x, 2) for x in (c.X, c.Y, c.Z)), round(f.area, 2)

    def near(k, pool):
        for q in pool:
            if q[0] == k[0] and abs(q[2] - k[2]) <= 0.02 + 1e-4 * k[2] and max(abs(a - b) for a, b in zip(q[1], k[1])) <= 0.025:
                return q
        return None
    fo, fn = list(old.faces()), list(new.faces())

    def split(mine, theirs):
        """(faces clear of the boxes, faces to sample: those that reach into a box, and clear ones with no twin, which a kernel may only have cut or joined differently)"""
        clear, pool, ask = [f for f in mine if not _touches(f, boxes)], [key(f) for f in theirs], [f for f in mine if _touches(f, boxes)]
        for f in clear:
            q = near(key(f), pool)
            if q is None:
                ask.append(f)
            else:
                pool.remove(q)
        return clear, ask
    co, ao = split(fo, fn)
    _, an = split(fn, fo)
    t1, m1 = _probe(ao, old, new, boxes)
    t2, m2 = _probe(an, new, old, boxes)
    return {"pass": not m1 and not m2, "faces_clear_of_the_edit": len(co), "faces_sampled": len(ao) + len(an), "points_sampled": t1 + t2, "moved_points": (m1 + m2)[:6], "moved": len(m1 + m2)}


def step_edit(job, out, log, **opts):
    """edit an imported STEP by geometry-named operations (resize / move / add / remove hole, add, cut, move_face, remove_faces, fillet, chamfer): refuses an ambiguous selection, reports the volume change and checks that nothing else moved.
    job: {"step", "ops": [...], "expect": {"volume_delta_mm3"}, "requirements": [...]}; the operations are in step_edit.py."""
    odd = sorted(k for k in job if not k.startswith("_") and k not in ("step", "ops", "expect", "requirements", "name", "note"))
    if odd or not isinstance(job.get("ops"), list) or not job["ops"]:
        raise BadJob(f"step_edit: unknown keys {odd}; a job has step, ops (at least one), expect, requirements, name")
    ex = job.get("expect") or {}
    if set(ex) - {"volume_delta_mm3", "tol_pct"} or ("expect" in job and "volume_delta_mm3" not in ex):
        raise BadJob("step_edit: expect takes volume_delta_mm3 and tol_pct")
    src = PC.read_step(PC.step_path(job, "step_edit"))
    if not src.solids():
        raise BadJob("step_edit: the STEP holds no solid")
    from build123d import Compound, export_step
    start = src.solids()[0] if len(src.solids()) == 1 else Compound(list(src.solids()))
    cur, boxes, after = start, [], []
    for i, op in enumerate(job["ops"]):
        cur, b, chk = apply(cur, op if isinstance(op, dict) else {}, f"op {i + 1}")
        if not cur or not cur.solids():
            raise BadJob(f"op {i + 1}: nothing is left of the part")
        boxes += b
        after.append((op["op"], chk, b, cur))
        log("op", "info", n=i + 1, op=op["op"], volume_mm3=round(cur.volume, 3))
    sol = cur.solids()
    cur = sol[0] if len(sol) == 1 else Compound(list(sol))
    path = os.path.join(out, f"{job.get('name', 'edited')}.step")
    export_step(cur, path)
    new = PC.read_step(path)                          # everything below is measured on the file, not on the shape in memory
    export_step(start, path + ".in")                  # the input written and read the same way: a STEP round trip alone moves some B-spline parts by a few 1e-5 of their volume
    was = PC.read_step(path + ".in")
    os.remove(path + ".in")
    dv, dv_err = volume_change(was, new)          # only the faces that differ are integrated, and to a known error: `.volume` of the whole is off by up to 7 % on B-spline parts
    base = volume(was)[0]
    checks = {}
    for i, (n, chk, b, then) in enumerate(after):       # an operation that a later one works over again is judged as it left the part; the rest on the re-read file
        over = any(np.all(a0 <= b1) and np.all(a1 >= b0) for a0, a1 in b for x in after[i + 1:] for b0, b1 in x[2])
        checks[f"op_{i + 1}"] = {**chk(then if over else new), "op": n}
    n0, n1 = len(start.solids()), len(new.solids())
    checks["valid_solid"] = {"pass": bool(new.is_valid) and new.volume > 0, "input_was_valid": bool(start.is_valid)}
    checks["bodies"] = {"pass": n0 == n1, "before": n0, "after": n1}
    checks["unchanged_elsewhere"] = unchanged(start, new, boxes)
    if ex:
        w = float(ex["volume_delta_mm3"])
        checks["volume_delta"] = {"pass": abs(dv - w) <= float(ex.get("tol_pct", 0.5)) / 100 * abs(w), "measured_mm3": round(dv, 4), "stated_mm3": w}
    if "requirements" in job:
        r = PC.check(new, job["requirements"], known=PC.measure(start))
        checks.update({(k if k not in checks else f"part_check.{k}"): v for k, v in r["checks"].items()})
    rep = os.path.join(out, "step_edit.json")
    with open(rep, "w") as f:
        json.dump({"ops": job["ops"], "checks": checks, "may_change_inside_mm": [[a.round(3).tolist(), b.round(3).tolist()] for a, b in boxes]}, f, indent=1, default=str)
    return {"outputs": {"step": path, "report": rep}, "checks": checks, "metrics": {"volume_before_mm3": round(base, 4), "volume_after_mm3": round(base + dv, 4), "volume_delta_mm3": round(dv, 4), "volume_delta_error_mm3": round(dv_err, 6),
                                                                                  "result_stated": bool(ex or "requirements" in job)}}
