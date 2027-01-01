"""Feature history: a part is an ordered list of features built from named sketches and named parameters, and it regenerates.

    {"params": {"w": 80, "t": 6},
     "features": [
        {"id": "s1", "type": "sketch", "plane": "XY", "points": {...}, "lines": {...}, "circles": {...}, "constraints": [...]},
        {"id": "base", "type": "extrude", "sketch": "s1", "outer": ["ab","bc","cd","da"], "depth": "$t"},
        {"id": "s2", "type": "sketch", "plane": "XY", "offset": "$t", ...},
        {"id": "holes", "type": "hole", "sketch": "s2", "circles": ["m1","m2"], "through": true},
        {"id": "rim", "type": "fillet", "edges": "vertical", "r": 2},
        {"id": "row", "type": "pattern_linear", "of": "holes", "count": 3, "step": [20, 0, 0]}]}

Every reference is by feature, sketch or entity NAME, never by a face or edge index, so editing a dimension upstream cannot silently
re-point a later feature (the topological-naming failure of index-based histories): a missing name stops the rebuild at that feature
and says which. Each sketch is solved by the constraint solver and must be fully constrained. After every feature the solid's volume
and bounding box are recorded, and checked: an add must add material, a cut must remove it, an extrude's added volume is area x depth
in closed form. Parameters are "$name" strings anywhere a number is expected, and rebuild(table) regenerates the whole history for
each parameter row, so a dimension set that makes the history fail is found before anyone cuts metal.
Arc outlines, tilted sketch planes, draft, revolve, loft, and fillets or chamfers on named edges: features_ext.py, which has their formats.
Needs build123d (OpenCascade)."""
import math

from . import constraints as K
from . import features_ext as X


class FeatureError(Exception):
    pass


_PLANES = {"XY", "XZ", "YZ"}
_KEYS = {"sketch": {"plane", "offset", "points", "lines", "circles", "arcs", "constraints"},
         "extrude": {"sketch", "outer", "circle", "circles", "depth", "through", "symmetric", "mode", "holes_in_profile", "one_sided", "draft_deg"},
         "hole": {"sketch", "circle", "circles", "depth", "through", "symmetric", "one_sided"},
         "fillet": {"edges", "r"}, "chamfer": {"edges", "d"}, "revolve": {"sketch", "outer", "axis", "angle_deg", "mode"}, "loft": {"sections", "mode"},
         "pattern_linear": {"of", "count", "step", "uneven"}}


def _known(f):
    """a key nothing reads is a request nobody carried out (a counterbore, a misspelt depth): refuse it, never drop it"""
    odd = sorted(k for k in set(f) - _KEYS.get(f.get("type"), set(f)) - {"id", "type", "note"} if not k.startswith("_"))
    if odd:
        raise FeatureError(f"feature {f['id']}: {f['type']} does not know {odd}; it knows {sorted(_KEYS[f['type']])}")
    if f.get("mode", "add") not in ("add", "cut"):
        raise FeatureError(f"feature {f['id']}: mode must be 'add' or 'cut', got {f['mode']!r}")


def _num(v, params, what):
    if isinstance(v, str):
        neg = v.startswith("-")
        n = v[1:] if neg else v
        if not n.startswith("$") or n[1:] not in params:
            raise FeatureError(f"{what}: unknown parameter {v!r}")
        return -float(params[n[1:]]) if neg else float(params[n[1:]])
    return float(v)


def _plane(f, params):
    from build123d import Plane
    name = f.get("plane", "XY")
    if isinstance(name, dict):
        if "offset" in f:
            raise FeatureError(f"sketch {f['id']}: a tilted plane is placed by its origin, not by offset")
        return X.sketch_plane(name, lambda v: _num(v, params, f"sketch {f['id']} plane"))
    if name not in _PLANES:
        raise FeatureError(f"sketch {f['id']}: plane must be one of {sorted(_PLANES)}")
    off = _num(f.get("offset", 0.0), params, f"sketch {f['id']} offset")
    p = getattr(Plane, name)
    return p.offset(off) if off else p


def _round(v):
    return round(v, 3) if abs(v) >= 1 else float(f"{v:.6g}")


def _need(d, key, fid):
    if key not in d:
        raise FeatureError(f"feature {fid}: missing {key!r}")
    return d[key]


def build(job, params=None):
    """run the history. Returns {"solid", "history": [...], "params", "ok", "error"}. history rows: id, type, volume_mm3, delta_mm3, bbox_mm, checks."""
    from build123d import Pos, Cylinder, Polygon as BPoly, extrude, fillet, Axis, Location
    from shapely.geometry import Polygon as SPoly
    P = {**job.get("params", {}), **(params or {})}
    sketches, solid, hist, made, raw, names = {}, None, [], {}, {}, {}
    ok, err = True, None
    uneven = []                 # pattern copies that did not do what the patterned feature did
    volume, valid = 0.0, False          # of the solid so far

    def rec(f, new, extra=None):
        nonlocal solid, volume, valid
        old = volume
        solid_new = new
        vol = volume = solid_new.volume
        raw[f["id"]] = vol - old          # checks use this: rounded to 0.001 mm3, a hole in a part 1 mm across is nothing
        size, valid = solid_new.bounding_box().size, bool(solid_new.is_valid)
        row = {"id": f["id"], "type": f["type"], "volume_mm3": _round(vol), "delta_mm3": _round(vol - old),
               "bbox_mm": [round(v, 3) for v in (size.X, size.Y, size.Z)], "valid": valid}
        row.update(extra or {})
        solid = solid_new
        hist.append(row)
        return row

    for f in job["features"]:
        fid = f.get("id") or f"f{len(hist)}"
        f = {**f, "id": fid}
        t = f.get("type")
        try:
            _known(f)
            if t == "sketch":
                sk = {k: f[k] for k in ("points", "lines", "circles", "arcs", "constraints") if k in f}
                s = K.from_job(sk, P)
                rep = s.solve()
                if rep["status"] != "fully_constrained":
                    raise FeatureError(f"sketch {fid} is {rep['status']} (dof {rep.get('dof')}, culprit {rep.get('culprit')}, free {rep.get('free')})")
                sketches[fid] = (s, _plane(f, P))
                hist.append({"id": fid, "type": "sketch", "status": rep["status"], "dof": rep.get("dof"), "plane": f.get("plane", "XY")})
                continue
            def sk(d):
                if _need(d, "sketch", fid) not in sketches:
                    raise FeatureError(f"feature {fid}: no sketch named {d['sketch']!r} before it")
                return sketches[d["sketch"]]
            if t in ("revolve", "loft"):
                cut = f.get("mode", "add") == "cut"
                if t == "revolve":
                    s, pl = sk(f)
                    tool, want = X.revolved(s, _need(f, "outer", fid), _need(f, "axis", fid), _num(f.get("angle_deg", 360), P, f"feature {fid} angle_deg"))
                    tool = pl.location * tool
                else:
                    secs = []
                    for q in _need(f, "sections", fid):
                        s, pl = sk(q)
                        if set(q) not in ({"sketch", "outer"}, {"sketch", "circle"}):
                            raise FeatureError(f"feature {fid}: a loft section is a sketch with outer or circle, got {sorted(q)}")
                        if "circle" in q and q["circle"] not in s.circles:
                            raise FeatureError(f"feature {fid}: sketch {q['sketch']} has no circle {q['circle']!r}")
                        if "outer" in q and any(n not in s.lines for n in q["outer"]):
                            raise FeatureError(f"feature {fid}: a loft outline is made of lines, and {q['outer']} are not all lines of {q['sketch']}")
                        if "outer" in q:
                            X.chain(s, q["outer"])
                        secs.append((pl, (s.get(s.circles[q["circle"]][0]), s.r(q["circle"])) if "circle" in q else s.loop(q["outer"])))
                    tool, want = X.lofted(secs)
                if cut and solid is None:
                    raise FeatureError(f"feature {fid}: a cut needs a body before it")
                row = rec(f, solid - tool if cut else tool if solid is None else solid + tool, {"expected_mm3": _round(-want if cut else want)})
                made[fid] = tool
                d = -raw[fid] if cut else raw[fid]
                row["check_closed_form"] = 1e-9 * want < d <= want * (1 + 1e-3)
                if not row["check_closed_form"]:
                    raise FeatureError(f"feature {fid}: the {t} changed the body by {d:.6g} mm3; alone it is {want:.6g}")
                continue
            if t in ("extrude", "hole"):
                s, pl = sk(f)
                sid = f["sketch"]
                cut = t == "hole" or f.get("mode", "add") == "cut"
                depth = 1e4 if f.get("through") else _num(_need(f, "depth", fid), P, f"feature {fid} depth")
                if depth <= 0:
                    raise FeatureError(f"feature {fid}: depth must be positive, got {depth}")
                z0 = -depth / 2 if f.get("symmetric") else 0.0
                tool, area = None, 0.0
                draft = _num(f["draft_deg"], P, f"feature {fid} draft_deg") if "draft_deg" in f else 0.0
                names[fid] = {"sketch": s, "plane": pl, "z0": z0, "depth": depth, "draft": draft}
                if draft:
                    cs = f.get("circles") or ([f["circle"]] if "circle" in f else [])
                    if f.get("through") or f.get("symmetric") or len(cs) + ("outer" in f) != 1:
                        raise FeatureError(f"feature {fid}: draft_deg works on one outline or one circle with a stated depth on one side of the sketch")
                    if cs and cs[0] not in s.circles:
                        raise FeatureError(f"feature {fid}: sketch {sid} has no circle {cs[0]!r}")
                    tool, v = X.drafted([(s.get(s.circles[cs[0]][0]), s.r(cs[0]))] if cs else X.chain(s, f["outer"]), depth, draft)
                    area = v / depth
                elif t == "extrude" and "outer" in f:
                    for ln in f["outer"]:
                        if ln not in s.lines and ln not in s.arcs:
                            raise FeatureError(f"feature {fid}: sketch {sid} has no line {ln!r}")
                    segs = X.chain(s, f["outer"])
                    if any(g[0] == "arc" for g in segs):
                        tool, area = extrude(X.face(segs), amount=depth, dir=(0, 0, 1)), X.moments(segs)[0]
                        X._same(tool, area * depth, f"feature {fid}")
                    else:
                        pts = s.loop(f["outer"])
                        tool = extrude(BPoly(*pts, align=None), amount=depth, dir=(0, 0, 1))      # a clockwise outline faces down, and would go the other way
                        area = SPoly(pts).area
                    tool = Pos(0, 0, z0) * tool
                for c in [] if draft else (f.get("circles") or ([f["circle"]] if "circle" in f else [])):
                    if c not in s.circles:
                        raise FeatureError(f"feature {fid}: sketch {sid} has no circle {c!r}")
                    (cx, cy), r = s.get(s.circles[c][0]), s.r(c)
                    cyl = Pos(cx, cy, z0 + depth / 2) * Cylinder(r, depth)
                    if t == "extrude" and not cut and "outer" in f and f.get("holes_in_profile", True) and tool is not None:
                        tool = tool - cyl      # a circle listed with an outline is a hole in that profile
                        area -= math.pi * r * r
                    else:
                        tool = cyl if tool is None else tool + cyl
                        area += math.pi * r * r
                if tool is None:
                    raise FeatureError(f"feature {fid}: nothing to extrude (give outer and/or circles)")
                tool = pl.location * tool
                if cut:
                    if solid is None:
                        raise FeatureError(f"feature {fid}: a cut needs a body before it")
                    new = solid - tool
                else:
                    new = tool if solid is None else solid + tool
                row = rec(f, new)
                made[fid] = tool
                if cut:
                    row["check_removes_material"] = raw[fid] < -1e-6
                    if not row["check_removes_material"]:
                        raise FeatureError(f"feature {fid}: the cut removed no material (tool misses the body)")
                    if f.get("through") and not f.get("symmetric") and not f.get("one_sided"):
                        back = new & (pl.location * Pos(0, 0, -depth) * pl.location.inverse() * tool)      # the same tool behind the sketch plane
                        left = sum(s.volume for s in back.solids()) if back else 0.0
                        row["check_goes_through"] = left <= 1e-6
                        if not row["check_goes_through"]:
                            raise FeatureError(f"feature {fid}: marked through, but it is cut on one side of its sketch plane only and {left:.3f} mm3 of the body is still in "
                                               "its way behind the plane: add symmetric: true, move the sketch to the face, or say one_sided: true")
                else:
                    row["check_adds_material"] = raw[fid] > 1e-6
                    if not row["check_adds_material"]:
                        raise FeatureError(f"feature {fid}: the extrude added no material")
                    want = area * depth      # closed form; an add that overlaps the body adds less, never more
                    row["expected_mm3"] = _round(want)
                    row["check_closed_form"] = raw[fid] <= want * (1 + 1e-3)
                    if not row["check_closed_form"]:
                        raise FeatureError(f"feature {fid}: added {row['delta_mm3']} mm3, more than area x depth {want:.3f}")
                continue
            if t == "chamfer" or (t == "fillet" and isinstance(f.get("edges"), list)):
                if solid is None:
                    raise FeatureError(f"feature {fid}: no body to {t}")
                if not isinstance(_need(f, "edges", fid), list):
                    raise FeatureError(f"feature {fid}: a chamfer names its edges in a list")
                k = "r" if t == "fillet" else "d"
                E = X.named_edges(solid, f["edges"], names)
                rec(f, X.dress(solid, t, E, _num(_need(f, k, fid), P, f"feature {fid} {k}")), {"edges": len(E), "edge_length_mm": _round(sum(e.length for e in E))})
                continue
            if t == "fillet":
                if solid is None:
                    raise FeatureError(f"feature {fid}: no body to fillet")
                r = _num(_need(f, "r", fid), P, f"feature {fid} r")
                which = f.get("edges", "vertical")
                edges = {"vertical": lambda: solid.edges().filter_by(Axis.Z), "all": lambda: solid.edges()}.get(which)
                if edges is None:
                    raise FeatureError(f"feature {fid}: edges must be 'vertical' or 'all' (named selections, not indices)")
                try:
                    new = fillet(edges(), r)
                except Exception as e:      # OpenCascade refuses a radius larger than the geometry allows
                    raise FeatureError(f"feature {fid}: fillet r={r} failed ({str(e)[:80]})")
                row = rec(f, new)
                row["check_removes_material"] = row["delta_mm3"] < 0
                continue
            if t == "pattern_linear":
                of = _need(f, "of", fid)
                if of not in made:
                    raise FeatureError(f"feature {fid}: no earlier extrude or hole named {of!r}")
                n = int(_num(_need(f, "count", fid), P, f"feature {fid} count"))
                step = [_num(v, P, f"feature {fid} step") for v in _need(f, "step", fid)]
                cutting = raw[of] < 0
                new = solid
                per, was = raw[of], solid.volume
                for i in range(1, n):
                    tool = Pos(*[v * i for v in step]) * made[of]
                    new = new - tool if cutting else new + tool
                    did, was = new.volume - was, new.volume
                    if abs(did) < 1e-6 or (not f.get("uneven") and abs(did - per) > 1e-3 * abs(per)):
                        uneven.append(f"feature {fid}: copy {i + 1} of {n} changed the volume by {did:.3f} mm3 where {of!r} changed it by {per:.3f}: it misses or runs off the body, or overlaps "
                                      "another copy (uneven: true allows copies that differ, never one that does nothing)")
                rec(f, new, {"copies": n})
                if (cutting and raw[fid] > 1e-6) or (not cutting and raw[fid] < -1e-6):
                    raise FeatureError(f"feature {fid}: the pattern moved material the wrong way")
                continue
            raise FeatureError(f"feature {fid}: unknown type {t!r}")
        except (FeatureError, X.ExtError, K.SketchError) as e:
            ok, err = False, f"{type(e).__name__}: {e}"
            hist.append({"id": fid, "type": t, "error": str(e)})
            break
    if ok and (solid is None or not valid):
        ok, err = False, "the history ends without a valid solid"
    if ok and len(solid.solids()) != 1:
        ok, err = False, f"the history ends with {len(solid.solids())} separate bodies"
    grown = [i for i, h in enumerate(hist) if h["type"] == "extrude" and raw.get(h["id"], 0) > 0]
    if ok and len(grown) > 1:
        for i in grown:
            fid = hist[i]["id"]
            if any(raw.get(h["id"], 0) < 0 for h in hist[i + 1:]):
                left = solid & made[fid]
                if sum(s.volume for s in (left.solids() if left else [])) <= 1e-6 * made[fid].volume:
                    ok, err = False, f"feature {fid}: nothing of it is left in the finished part, a later cut took all of it"
                    break
    if ok and uneven:
        ok, err = False, uneven[0]
    return {"solid": solid, "history": hist, "params": P, "ok": ok, "error": err}


def rebuild(job, table):
    """regenerate the whole history for each parameter row; return one summary row per row"""
    rows = []
    for r in table:
        res = build(job, r)
        s = res["solid"]
        rows.append({"params": r, "ok": res["ok"], "error": res["error"],
                     "volume_mm3": round(s.volume, 3) if (s is not None and res["ok"]) else None,
                     "failed_at": next((h["id"] for h in res["history"] if "error" in h), None)})
    return rows
