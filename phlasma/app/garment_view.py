"""A finished garment run -> the View (CONTRACT.md). Everything shown is copied from <verb>.json, which block.py measured; nothing is judged here."""
import os

from . import catalog, handover
from .runs import _read, _write

FORM = {"id": "form", "label": "Tailor's form", "color": [0.30, 0.30, 0.30], "metalness": 0, "roughness": 0.62}
ONE = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def _materials(root, m):
    from ..garment.block_skin import grain_map
    name = f"view/{m['grain']}.jpg"
    grain_map(os.path.join(root, name), m["grain"])
    rgb = m["rgb"]
    return {"cloth": {"id": m["id"], "label": f"{m['colour']} {m['label']}", "color": rgb, "metalness": 0, "roughness": m["rough"], "normal_map": name, "tile_mm": m["tile_mm"], "double_sided": True},
            "thread": {"id": "thread", "label": "thread", "color": [min(1.0, 2.6 * c + 0.05) for c in rgb], "metalness": 0, "roughness": 0.7}, "tape": {"id": "thread", "label": "woven zip tape", "color": [0.012, 0.012, 0.013], "metalness": 0, "roughness": 0.9, "double_sided": True}, "metal": {"id": "nickel", "label": "nickel zip", "color": [0.60, 0.60, 0.58], "metalness": 1, "roughness": 0.3}}


def cloth(root, job):
    """view/cloth.json: the material and colour a run is about to hang, for the drape that is watched while it is made (the same look as the finished view's)"""
    from ..garment import block as B
    mat = job.get("material") or "leather"
    col = job.get("colour") or ("black" if mat == "leather" else "navy")          # block.make's own defaults
    if mat in B.MATERIAL and col in B.COLOUR:
        os.makedirs(os.path.join(root, "view"), exist_ok=True)
        _write(os.path.join(root, "view", "cloth.json"), {"material": _materials(root, {"id": mat, **B.MATERIAL[mat], "colour": col, "rgb": B.COLOUR[col]})["cloth"], "colour": col})


def _inputs(a, sm):
    """the catalog's inputs, with the sizes this run really used where nobody gave one"""
    rows = catalog.inputs_for(a["verb"], a["job"], a.get("stated", []), a.get("why", {}))
    for r in rows:
        v = sm["material"]["colour"] if r["key"] == "colour" else sm.get("measurements", {}).get(r["key"][:-3] if r["key"].endswith("_mm") else r["key"])
        if r["source"] == "default" and v is not None:
            r["value"], r["why"] = (round(v, 1) if isinstance(v, float) else v), sm["why"].get(r["key"], "")
    return rows


def _files(root, verb, sm):
    out, o = [], os.path.join(root, "out")
    handover.shopping(o)
    if sm and not os.path.exists(os.path.join(o, "report.html")):
        open(os.path.join(o, "report.html"), "w").close()          # view.write fills it in, once there is a view to read
    for name, label in (("pattern.dxf", "Cut file, full size"), ("pattern.pdf", "Pattern to print, full size"), ("pattern-letter.pdf", "Pattern to print, full size"), ("pattern-a4.pdf", "Pattern to print, full size"), ("pattern-large.pdf", "Pattern to print at a copy shop"), ("buy.csv", "Shopping list"), ("report.html", "Report"), ("pattern.svg", "Pattern drawing, full size"), ("garment.glb", "Draped garment"), (f"{verb}.json", "Measurements and checks")):
        p = os.path.join(o, name)
        if os.path.exists(p):
            out.append({"name": name, "label": label, "path": f"out/{name}", "size": os.path.getsize(p), "group": "make" if name in ("pattern.dxf", "buy.csv") or name.endswith(".pdf") else "proof" if name.endswith((".json", ".html")) else "drawing",
                        **({"sheets": sm["print_sheets"], "paper": sm.get("print_paper", "A4")} if name == "pattern.pdf" and sm.get("print_sheets") else dict(sm["large"]) if name == "pattern-large.pdf" and sm.get("large") else dict(sm["print_other"], name=name) if name == (sm.get("print_other") or {}).get("name") else {})})
    return out


def build(root, a, run):
    from .view import _failure
    verb, spec = a["verb"], catalog.CATALOG.get(a["verb"], {})
    sm = _read(os.path.join(root, "out", f"{verb}.json"), {})
    status = {"bad_job": "refused", "error": "error"}.get(run["status"]) or ("failed" if run["status"] in ("check_failed", "not_fully_checked") else "verified")
    if status == "verified" and not sm:
        status = "done"
    checks = []
    for k, c in sm.get("checks", {}).items():
        checks.append({"id": k, "name": c["name"], "question": c["question"], "status": "pass" if c["pass"] else "fail", "value": c["value"], "limit": c["limit"], "op": c["op"], "unit": c["unit"], "margin": None, "yes_no": False,
                       "method": c["method"], "source": c["source"], "assumes": "; ".join(sm["assumptions"]) if k in ("stretch", "at_rest") else "", "inputs": c["inputs"]})
    parts, sims, pattern = [], [], None
    if sm:
        mat = _materials(root, sm["material"])
        import numpy as np
        b = _glb_box(os.path.join(root, "out", "live", "body.glb"))
        parts = [{"id": "body", "name": "Body", "glb": "out/live/body.glb", "context": True, "material": FORM, "bbox": b, "pose": ONE, "step": None, "volume_mm3": None}]
        parts += [{"id": p["id"], "name": p["name"], "glb": "out/" + p["glb"], "material": mat[p["kind"]], "bbox": p["bbox"], "pose": ONE, "step": None, "volume_mm3": None, **({"rides": "out/" + p["rides"]} if p.get("rides") else {})} for p in sm["parts"]]
        sims = [{"id": "drape", "kind": "drape", "title": "Sewn and hung", "body_glb": "out/live/body.glb", "glb": "out/live/cloth.glb", "frames": sm["frames"], "dt": sm["frame_dt"], "material": mat["cloth"], "strain": _strain(sm.get("strain"))}]
        pattern = {"unit": "mm", "pieces": [{"name": p["name"][:1].upper() + p["name"][1:], "outline": p["cut"], "seam": [*p["outline"], p["outline"][0]], "grain": p["grain"], "count": p.get("count", 1), "notches": p.get("notches", []), "marks": p.get("marks", []), "size": [float(x) for x in np.ptp(np.array(p["cut"]), axis=0).round(1)]} for p in sm["pieces"]]}
    from . import words
    failed = [c for c in checks if c["status"] == "fail"]
    n = len(checks)
    return {"id": a["id"], "title": spec.get("title") or verb, "module": a["module"], "verb": verb, "status": status, "seconds": run.get("seconds"), "created": a["created"], "parent": a.get("parent"), "origin": a["origin"], "request": a.get("request"),
            "inputs": _inputs(a, sm) if sm else catalog.inputs_for(verb, a["job"], a.get("stated", []), a.get("why", {})), "parts": parts, "joints": [], "dims": sm.get("dims", []), "results": sm.get("results", []), "checks": checks, "failure": _failure(run, failed, status), "sims": sims,
            "files": _files(root, verb, sm), "pattern": pattern, "record": None, "view_error": None, "note": "Simulation only. Nothing has been sewn. The body is a tailor's form made to these girths, not a scan.",
            "headline": {"verified": f"All {n} checks pass", "failed": words.headline(len(failed), n), "refused": "Can't be made as asked", "error": "Something broke"}.get(status, "Finished")}


def _strain(s):
    """the stretch map with its two figures in words: the one the check is held to, with its limit, and the most anywhere"""
    if s and s.get("limit"):
        n = lambda v: f"{v:.1f}".removesuffix(".0")  # noqa: E731
        s = {**s, "say": f"The most is {n(s['max'])}%, averaged over about {200 * s['smoothed_mm'] / 1000:.0f} cm. 95% of the cloth is under {n(s['typical'])}%; the limit for that is {n(s['limit'])}%."}
    return s


def _glb_box(path):
    """bounds of a GLB from its own header"""
    import json
    import struct
    with open(path, "rb") as f:
        f.seek(12)
        n = struct.unpack("<I4s", f.read(8))[0]
        a = json.loads(f.read(n))["accessors"]
    p = next(x for x in a if "min" in x)
    return [p["min"], p["max"]]
