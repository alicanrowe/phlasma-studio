"""A finished run folder -> view.json, the one thing the window draws. Shape: see CONTRACT.md. Nothing here judges: every number and
verdict is copied from the run's own files."""
import json
import os
import re

from . import catalog, charts, sims
from .runs import _read, _write

MATERIAL = {  # what each material looks like (real metals, linear base colour) and what to call it
    "6061_T6": ("6061-T6 aluminium", [0.78, 0.79, 0.80], 1.0, 0.34), "aluminium": ("aluminium", [0.78, 0.79, 0.80], 1.0, 0.34),
    "1018_cold_drawn": ("1018 steel", [0.56, 0.57, 0.58], 1.0, 0.30), "304_annealed": ("304 stainless", [0.62, 0.61, 0.59], 1.0, 0.24),
    "8.8_steel": ("class 8.8 steel", [0.20, 0.20, 0.21], 1.0, 0.42), "music_wire": ("music wire", [0.50, 0.50, 0.51], 1.0, 0.22),
    "bearing_steel": ("bearing steel", [0.66, 0.66, 0.67], 1.0, 0.14)}
PART_MATERIAL = {"spring": "music_wire", "screw": "8.8_steel", "bolt": "8.8_steel", "bearing": "bearing_steel"}


def _nice(s):
    s = re.sub(r"[_-]+", " ", str(s)).strip()
    return s[:1].upper() + s[1:]


def glb(shape, path, tol=0.08, ang=0.25):
    """tessellate one CAD solid to a GLB with creased normals (units stay mm, Z up); -> bounding box"""
    import numpy as np
    import trimesh
    v, f = shape.tessellate(tol, ang)
    m = trimesh.Trimesh(np.array([[p.X, p.Y, p.Z] for p in v]), np.array(f), process=True)
    m = trimesh.graph.smooth_shade(m, angle=0.5)
    m.export(path, include_normals=True)
    bb = shape.bounding_box()
    return [[bb.min.X, bb.min.Y, bb.min.Z], [bb.max.X, bb.max.Y, bb.max.Z]]


def _part(name, shape, root, material, pose=None, step=None):
    key, name = name, _nice(name)
    look = MATERIAL.get(material, MATERIAL["aluminium"])
    url = f"view/{key}.glb"
    bb = glb(shape, os.path.join(root, url))
    return {"id": key, "name": name, "glb": url, "material": {"id": material, "label": look[0], "color": look[1], "metalness": look[2], "roughness": look[3]},
            "bbox": bb, "pose": pose or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], "step": step, "volume_mm3": round(float(shape.volume), 2)}


def _design_parts(root, out, summary):
    """parts and joints of a run that wrote a parametric design: poses come from the mate model, not from guesses"""
    from ..cad import design as DS
    f = next((x for x in sorted(os.listdir(out)) if x.endswith(".design.json")), None)
    if not f:
        return None
    job = _read(os.path.join(out, f))
    man = _read(os.path.join(out, f.replace(".design.", ".verify.")), {})
    mech, built = DS.build_design(job, man.get("params"))
    W = mech.pose()
    parts = [_part(n, built[n]["solid"], root, job["parts"][n].get("material", "aluminium"), [float(x) for x in W[n].reshape(-1)], f"{n}.step" if os.path.exists(os.path.join(out, f"{n}.step")) else None) for n in built]
    joints = []
    for j in mech.joints.values() if isinstance(mech.joints, dict) else mech.joints:
        if j.kind == "fixed":
            continue
        M = W[j.parent] @ j.origin
        joints.append({"id": j.name, "name": _nice(j.name), "kind": j.kind, "parent": j.parent, "child": j.child, "origin": [float(x) for x in M[:3, 3]], "axis": [float(x) for x in M[:3, :3] @ j.axis],
                       "min": float(j.limits[0]) if j.limits else -180.0, "max": float(j.limits[1]) if j.limits else 180.0, "value": float(j.home or 0.0)})
    return parts, joints, dict(mech._design_names)


def _step_parts(root, out, run):
    from build123d import import_step
    parts = []
    for k, p in (run.get("outputs") or {}).items():
        if isinstance(p, str) and p.endswith(".step") and os.path.exists(p):
            sh = import_step(p)
            n = os.path.splitext(os.path.basename(p))[0]
            mat = PART_MATERIAL.get(n.split("_")[0]) or (run.get("_job") or {}).get("material") or (run.get("_job") or {}).get("shaft_material") or "1018_cold_drawn"
            parts.append(_part(n, sh, root, mat, step=os.path.relpath(p, out)))
    return parts


def _checks(out):
    rec = _read(os.path.join(out, "verify", "seal", "sealed_record.json"))
    if not rec:
        return [], None
    rows = []
    for r in rec["requirements"]:
        res, st = r.get("result") or {}, r["status"]
        src = re.search(r"\((.+)\)\s*$", r.get("method") or "", re.S)
        rows.append({"id": r["id"], "name": _check_name(r), "question": r.get("plain", ""), "status": "pass" if st.startswith("verified") else ("fail" if st == "failed" else "open"),
                     "value": res.get("value"), "limit": res.get("limit"), "op": res.get("op"), "unit": res.get("unit", ""), "margin": (r.get("safety") or {}).get("margin"),
                     "yes_no": res.get("unit") == "pass", "method": r.get("method", ""), "source": src[1] if src else "", "assumes": res.get("assumes", ""), "inputs": []})
    return rows, {"status": rec["status"], "digest": rec["seal"]["digest"], "sealed_at": rec["seal"]["sealed_at"], "limits": rec.get("limits_of_this_record", [])}


def _check_name(r):
    m = re.search(r"'([^']+)' passes", r.get("text", ""))
    return _nice({"constraints": "parts are connected", "mobility": "moves only where it should", "motion": "nothing collides through the travel", "limits": "reaches both ends of travel", "function": "does its job at both ends",
                  "fits": "fits have the right clearance", "walls": "no wall too thin", "purchasable": "parts can be bought or made"}.get(m[1], m[1]) if m else re.sub(r"\s*\(.*$", "", r.get("text", r["id"])))


LABEL = {".step": "STEP solid", ".dxf": "DXF outline", ".svg": "Drawing", ".stl": "STL mesh", ".glb": "GLB model", ".nc": "Toolpath", ".html": "Report"}


def _files(root, out):
    res = []
    for d, _, fs in os.walk(out):
        for f in sorted(fs):
            p, ext = os.path.join(d, f), os.path.splitext(f)[1]
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if ext in LABEL or f == "sealed_record.json":
                if ext == ".svg" and "/cut/" in rel:
                    continue
                res.append({"name": f, "label": "Sealed record" if f == "sealed_record.json" else LABEL[ext], "path": rel, "size": os.path.getsize(p),
                            "group": "make" if ext in (".step", ".dxf", ".stl", ".glb", ".nc") else "drawing" if ext == ".svg" else "proof"})
    return res


def build(root, simulate=False):
    """`simulate`: list the stress simulations the caller is about to run (sims.stress) as running"""
    a = _read(os.path.join(root, "app.json"))
    out = os.path.join(root, "out")
    run = _read(os.path.join(out, "run.json"), {"status": "error", "error": "no run.json"})
    run["_job"] = a["job"]
    os.makedirs(os.path.join(root, "view"), exist_ok=True)
    spec = catalog.CATALOG.get(a["verb"], {})
    summary = _read(os.path.join(out, a["verb"] + ".json"), {})
    checks, record = _checks(out)
    failed = [c for c in checks if c["status"] == "fail"]
    status = {"bad_job": "refused", "error": "error"}.get(run["status"]) or ("failed" if run["status"] == "check_failed" or failed else "verified" if checks else "done")
    parts, joints, names, dims, results = [], [], {}, [], []
    if status not in ("refused", "error"):
        try:
            d = _design_parts(root, out, summary)
            if d:
                parts, joints, names = d
            else:
                parts = _step_parts(root, out, run)
            from . import anchors
            dims, results = anchors.describe(a["verb"], a["job"], summary, names, parts)
        except Exception as e:  # noqa: BLE001 - a part that cannot be drawn must not hide its checks
            run["view_error"] = repr(e)
    v = {"id": a["id"], "title": spec.get("title") or _nice(a["verb"]), "module": a["module"], "verb": a["verb"], "status": status, "seconds": run.get("seconds"), "created": a["created"], "parent": a.get("parent"), "origin": a["origin"],
         "request": a.get("request"), "inputs": catalog.inputs_for(a["verb"], a["job"], a.get("stated", []), a.get("why", {})), "parts": parts, "joints": joints, "dims": dims, "results": results, "checks": checks,
         "failure": _failure(run, failed, status), "sims": charts.build(a["verb"], a["job"], out) + (sims.pending(a["verb"], parts) if simulate and status != "error" else []), "files": _files(root, out), "record": record, "view_error": run.get("view_error"), "note": "Simulation only. Nothing has been built."}
    n = len(checks)
    v["headline"] = {"verified": f"All {n} checks pass", "failed": f"{len(failed)} of {n} checks fail" if failed else "A check failed", "refused": "Can't be built as asked", "error": "Something broke"}.get(status, "Finished")
    return v


def _failure(run, failed, status):
    if status == "refused":
        return {"title": "Can't be built as asked", "reason": re.sub(r"^[a-z_]+: ", "", run.get("error", "")), "checks": [], "fixes": []}
    if status == "error":
        return {"title": "Something broke", "reason": run.get("error", ""), "checks": [], "fixes": []}
    if status == "failed":
        return {"title": f"{len(failed)} check{'s' if len(failed) != 1 else ''} failed", "reason": failed[0]["name"] if failed else ", ".join(_nice(x) for x in run.get("failed_checks", [])), "checks": [c["id"] for c in failed], "fixes": []}
    return None


def write(root, simulate=False):
    v = build(root, simulate)
    _write(os.path.join(root, "view", "view.json"), v)
    return v


if __name__ == "__main__":
    import sys
    print(json.dumps(write(sys.argv[1]), indent=1))
