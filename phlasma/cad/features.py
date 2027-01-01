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
Needs build123d (OpenCascade)."""
import math

from . import constraints as K


class FeatureError(Exception):
    pass


_PLANES = {"XY", "XZ", "YZ"}
_KEYS = {"sketch": {"plane", "offset", "points", "lines", "circles", "constraints"},
         "extrude": {"sketch", "outer", "circle", "circles", "depth", "through", "symmetric", "mode", "holes_in_profile", "one_sided"},
         "hole": {"sketch", "circle", "circles", "depth", "through", "symmetric", "one_sided"},
         "fillet": {"edges", "r"}, "pattern_linear": {"of", "count", "step", "uneven"}}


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
    if name not in _PLANES:
        raise FeatureError(f"sketch {f['id']}: plane must be one of {sorted(_PLANES)}")
    off = _num(f.get("offset", 0.0), params, f"sketch {f['id']} offset")
    p = getattr(Plane, name)
    return p.offset(off) if off else p


def _need(d, key, fid):
    if key not in d:
        raise FeatureError(f"feature {fid}: missing {key!r}")
    return d[key]


def build(job, params=None):
    """run the history. Returns {"solid", "history": [...], "params", "ok", "error"}. history rows: id, type, volume_mm3, delta_mm3, bbox_mm, checks."""
    from build123d import Pos, Cylinder, Polygon as BPoly, extrude, fillet, Axis, Location
    from shapely.geometry import Polygon as SPoly
    P = {**job.get("params", {}), **(params or {})}
    sketches, solid, hist, made = {}, None, [], {}
    ok, err = True, None
    uneven = []                 # pattern copies that did not do what the patterned feature did
    volume, valid = 0.0, False          # of the solid so far

    def rec(f, new, extra=None):
        nonlocal solid, volume, valid
        old = volume
        solid_new = new
        vol = volume = solid_new.volume
        size, valid = solid_new.bounding_box().size, bool(solid_new.is_valid)
        row = {"id": f["id"], "type": f["type"], "volume_mm3": round(vol, 3), "delta_mm3": round(vol - old, 3),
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
                sk = {k: f[k] for k in ("points", "lines", "circles", "constraints") if k in f}
                s = K.from_job(sk, P)
                rep = s.solve()
                if rep["status"] != "fully_constrained":
                    raise FeatureError(f"sketch {fid} is {rep['status']} (dof {rep.get('dof')}, culprit {rep.get('culprit')}, free {rep.get('free')})")
                sketches[fid] = (s, _plane(f, P))
                hist.append({"id": fid, "type": "sketch", "status": rep["status"], "dof": rep.get("dof"), "plane": f.get("plane", "XY")})
                continue
            if t in ("extrude", "hole"):
                sid = _need(f, "sketch", fid)
                if sid not in sketches:
                    raise FeatureError(f"feature {fid}: no sketch named {sid!r} before it")
                s, pl = sketches[sid]
                cut = t == "hole" or f.get("mode", "add") == "cut"
                depth = 1e4 if f.get("through") else _num(_need(f, "depth", fid), P, f"feature {fid} depth")
                if depth <= 0:
                    raise FeatureError(f"feature {fid}: depth must be positive, got {depth}")
                z0 = -depth / 2 if f.get("symmetric") else 0.0
                tool, area = None, 0.0
                if t == "extrude" and "outer" in f:
                    for ln in f["outer"]:
                        if ln not in s.lines:
                            raise FeatureError(f"feature {fid}: sketch {sid} has no line {ln!r}")
                    pts = s.loop(f["outer"])
                    tool = extrude(BPoly(*pts, align=None), amount=depth)
                    area = SPoly(pts).area
                    tool = Pos(0, 0, z0) * tool
                for c in (f.get("circles") or ([f["circle"]] if "circle" in f else [])):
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
                    row["check_removes_material"] = row["delta_mm3"] < -1e-6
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
                    row["check_adds_material"] = row["delta_mm3"] > 1e-6
                    if not row["check_adds_material"]:
                        raise FeatureError(f"feature {fid}: the extrude added no material")
                    want = area * depth      # closed form; an add that overlaps the body adds less, never more
                    row["expected_mm3"] = round(want, 3)
                    row["check_closed_form"] = row["delta_mm3"] <= want * (1 + 1e-3)
                    if not row["check_closed_form"]:
                        raise FeatureError(f"feature {fid}: added {row['delta_mm3']} mm3, more than area x depth {want:.3f}")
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
                src = [h for h in hist if h["id"] == of][0]
                cutting = src["delta_mm3"] < 0
                new = solid
                per, was = src["delta_mm3"], solid.volume
                for i in range(1, n):
                    tool = Pos(*[v * i for v in step]) * made[of]
                    new = new - tool if cutting else new + tool
                    did, was = new.volume - was, new.volume
                    if abs(did) < 1e-6 or (not f.get("uneven") and abs(did - per) > 1e-3 * abs(per)):
                        uneven.append(f"feature {fid}: copy {i + 1} of {n} changed the volume by {did:.3f} mm3 where {of!r} changed it by {per:.3f}: it misses or runs off the body, or overlaps "
                                      "another copy (uneven: true allows copies that differ, never one that does nothing)")
                row = rec(f, new, {"copies": n})
                if (cutting and row["delta_mm3"] > 1e-6) or (not cutting and row["delta_mm3"] < -1e-6):
                    raise FeatureError(f"feature {fid}: the pattern moved material the wrong way")
                continue
            raise FeatureError(f"feature {fid}: unknown type {t!r}")
        except (FeatureError, K.SketchError) as e:
            ok, err = False, f"{type(e).__name__}: {e}"
            hist.append({"id": fid, "type": t, "error": str(e)})
            break
    if ok and (solid is None or not valid):
        ok, err = False, "the history ends without a valid solid"
    if ok and len(solid.solids()) != 1:
        ok, err = False, f"the history ends with {len(solid.solids())} separate bodies"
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
