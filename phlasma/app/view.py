"""A finished run folder -> view.json, the one thing the window draws. Shape: see CONTRACT.md. Nothing here judges: every number and
verdict is copied from the run's own files."""
import json
import os
import re

from . import anchors, assembly, catalog, charts, checks as CK, handover, nearest, sims
from .hardware import volume
from .looks import MORE
from .runs import _read, _write

MATERIAL = {  # what each material looks like (real metals, linear base colour) and what to call it
    "6061_T6": ("6061-T6 aluminium", [0.78, 0.79, 0.80], 1.0, 0.34), "aluminium": ("aluminium", [0.78, 0.79, 0.80], 1.0, 0.34),
    "1018_cold_drawn": ("1018 steel", [0.56, 0.57, 0.58], 1.0, 0.30), "304L_annealed": ("304L stainless", [0.62, 0.61, 0.59], 1.0, 0.24), "316L_annealed": ("316L stainless", [0.62, 0.61, 0.59], 1.0, 0.24), "304_annealed": ("304 stainless", [0.62, 0.61, 0.59], 1.0, 0.24),
    "8.8_steel": ("class 8.8 steel", [0.20, 0.20, 0.21], 1.0, 0.42), "music_wire": ("music wire", [0.50, 0.50, 0.51], 1.0, 0.22),
    "bearing_steel": ("bearing steel", [0.66, 0.66, 0.67], 1.0, 0.14),
    "steel_zinc": ("zinc-plated steel", [0.60, 0.61, 0.62], 1.0, 0.30), "rail_steel": ("hardened steel", [0.60, 0.60, 0.61], 1.0, 0.18), "cast_aluminium": ("cast aluminium", [0.52, 0.52, 0.53], 1.0, 0.45),
    "black_plastic": ("black plastic", [0.022, 0.022, 0.023], 0.0, 0.48), "rubber": ("rubber", [0.018, 0.018, 0.018], 0.0, 0.70),
    "5052_H32": ("5052 aluminium", [0.76, 0.77, 0.78], 1.0, 0.38), "7075_T6": ("7075-T6 aluminium", [0.77, 0.78, 0.79], 1.0, 0.33), "6082_T6": ("6082-T6 aluminium", [0.78, 0.79, 0.80], 1.0, 0.34), "6063_T6": ("6063-T6 aluminium", [0.79, 0.80, 0.81], 1.0, 0.33), "316_annealed": ("316 stainless", [0.62, 0.61, 0.59], 1.0, 0.26),
    "A36": ("A36 steel", [0.50, 0.51, 0.52], 1.0, 0.36), "A1008_CS": ("cold-rolled sheet steel", [0.55, 0.56, 0.57], 1.0, 0.32), "4140_annealed": ("4140 steel", [0.52, 0.53, 0.54], 1.0, 0.30), "S235": ("S235 steel", [0.50, 0.51, 0.52], 1.0, 0.36), "S355": ("S355 steel", [0.50, 0.51, 0.52], 1.0, 0.36),
    "C45": ("C45 steel", [0.53, 0.54, 0.55], 1.0, 0.31), "galvanised_CS": ("galvanised sheet steel", [0.60, 0.61, 0.62], 1.0, 0.44), "brass_C360": ("C360 brass", [0.74, 0.55, 0.24], 1.0, 0.26), "bronze_C932": ("C932 bronze", [0.62, 0.40, 0.20], 1.0, 0.32), "Ti_6Al_4V": ("Ti-6Al-4V titanium", [0.50, 0.48, 0.46], 1.0, 0.36),
    "cfrp_plate": ("carbon fibre plate", [0.022, 0.022, 0.024], 0.1, 0.36), "POM_C": ("POM-C acetal", [0.60, 0.60, 0.58], 0.0, 0.42), "delrin": ("acetal plastic", [0.60, 0.60, 0.58], 0.0, 0.42), "acrylic_cast": ("cast acrylic", [0.66, 0.68, 0.68], 0.0, 0.10), "PLA": ("PLA", [0.36, 0.36, 0.36], 0.0, 0.58), "PETG": ("PETG", [0.10, 0.10, 0.105], 0.0, 0.38),
    "ABS": ("ABS", [0.18, 0.18, 0.18], 0.0, 0.55), "ASA": ("ASA", [0.20, 0.20, 0.20], 0.0, 0.60), "nylon_PA6": ("PA6 nylon", [0.55, 0.54, 0.51], 0.0, 0.62), "birch_ply": ("birch plywood", [0.60, 0.44, 0.27], 0.0, 0.62), "white_oak": ("white oak", [0.46, 0.31, 0.17], 0.0, 0.58),
    "red_oak": ("red oak", [0.47, 0.29, 0.18], 0.0, 0.58), "ash": ("ash", [0.58, 0.44, 0.28], 0.0, 0.58), "walnut": ("walnut", [0.145, 0.075, 0.042], 0.0, 0.58), "hard_maple": ("hard maple", [0.62, 0.48, 0.32], 0.0, 0.58), "cherry": ("cherry", [0.38, 0.19, 0.09], 0.0, 0.58), "beech": ("beech", [0.53, 0.36, 0.22], 0.0, 0.58), "yellow_pine": ("southern yellow pine", [0.6, 0.4, 0.19], 0.0, 0.58), "white_pine": ("white pine", [0.64, 0.49, 0.3], 0.0, 0.58),
    "bronze": ("bronze", [0.62, 0.40, 0.20], 1.0, 0.30), "motor": ("stepper motor", [0.03, 0.03, 0.03], 0.6, 0.45)}
MATERIAL.update(MORE)

def _nice(s):
    s = re.sub(r"[_-]+", " ", str(s)).strip()
    return s[:1].upper() + s[1:]


def glb(shape, path, tol=0.05, ang=0.12):
    """one CAD solid, or ready (vertices, faces, normals), to a GLB with creased normals (units stay mm, Z up); -> bounding box"""
    import numpy as np
    import trimesh
    if isinstance(shape, tuple):
        v, f, n = shape
        trimesh.Trimesh(v, f, vertex_normals=n, process=False).export(path, include_normals=True)
        return [v.min(0).tolist(), v.max(0).tolist()]
    v, f = shape.tessellate(tol, ang)
    m = trimesh.Trimesh(np.array([[p.X, p.Y, p.Z] for p in v]), np.array(f), process=True)
    m = trimesh.graph.smooth_shade(m, angle=0.5)
    m.export(path, include_normals=True)
    bb = shape.bounding_box()
    return [[bb.min.X, bb.min.Y, bb.min.Z], [bb.max.X, bb.max.Y, bb.max.Z]]


def look(material):
    label, color, metalness, roughness = MATERIAL.get(material, MATERIAL["aluminium"])
    return {"id": material, "label": label, "color": color, "metalness": metalness, "roughness": roughness}


def write_parts(specs, joints, root, sub="view"):
    """assembly.py's parts -> the contract's parts, with their meshes in <root>/<sub>/; parts that share a shape share a file"""
    os.makedirs(os.path.join(root, sub), exist_ok=True)
    parts, done = [], {}
    for p in specs:
        key = p.get("glb") or p["id"]
        url = f"{sub}/{key}.glb"
        if key not in done:
            done[key] = glb(p["solid"], os.path.join(root, url), *p.get("mesh", ()))
        vol = p.get("volume_mm3") or (volume(p["solid"]) if isinstance(p["solid"], tuple) else float(p["solid"].volume))
        cut = None
        if p.get("cut"):
            name = p.get("cut_key") or key
            cut = f"{sub}/{name}_cut.glb"
            if cut not in done:
                done[cut] = glb(p["cut"](), os.path.join(root, cut))
        parts.append({"id": p["id"], "name": p["name"], "glb": url, "material": look(p["material"]), "bbox": done[key], "pose": p["pose"], "step": p["step"], "volume_mm3": round(vol, 2), **({"context": True} if p.get("context") else {}),
                      **{k: p[k] for k in ("shown", "finish", "grain", "thread", "copies") if p.get(k)}, **({"section_glb": cut} if cut else {})})
        if p.get("blend") is not None:
            url = f"{sub}/{key}_moved.glb"
            glb(p["blend"], os.path.join(root, url))
            for j in joints:
                if (j.get("blend") or {}).get("part") == p["id"]:
                    j["blend"]["glb"] = url
    return parts, joints


def assemble(verb, job, summary, out):
    """a finished run's parts and joints, and the named sizes of a parametric design"""
    f = next((x for x in sorted(os.listdir(out)) if x.endswith(".design.json")), None)
    man = next((x for x in sorted(os.listdir(out)) if x.endswith(".verify.json")), None)
    man = _read(os.path.join(out, man), {}) if man else {}
    if f:
        return assembly.from_design(_read(os.path.join(out, f)), man.get("params"), out, verb, job, summary)
    if verb in assembly.PLACED:
        return (*assembly.PLACED[verb](job, summary, man, assembly.Files(out)), {})
    parts = []
    for f in sorted(x for x in os.listdir(out) if x.endswith(".step")):
        from build123d import import_step
        n = f[:-5]
        parts.append(assembly.part(n, _nice(n), import_step(os.path.join(out, f)), job.get("material", "1018_cold_drawn"), step=f))
    return parts, [], {}


LABEL = {".step": "STEP solid", ".dxf": "DXF outline", ".svg": "Drawing", ".stl": "STL mesh", ".glb": "GLB model", ".nc": "Toolpath", ".html": "Report", ".pdf": "Drawing"}


def _files(root, out):
    from . import words
    words.shopping(out)
    res = []
    for d, _, fs in os.walk(out):
        for f in sorted(fs):
            p, ext = os.path.join(d, f), os.path.splitext(f)[1]
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if ext in LABEL or f in ("sealed_record.json", "buy.csv"):
                if ext == ".svg" and "/cut/" in rel:
                    continue
                res.append({"name": f, "label": "Sealed record" if f == "sealed_record.json" else "Shopping list" if f == "buy.csv" else LABEL[ext], "path": rel, "size": os.path.getsize(p),
                            "group": "make" if ext in (".step", ".dxf", ".stl", ".glb", ".nc", ".csv") else "drawing" if ext in (".svg", ".pdf") else "proof"})
    return res


def build(root, simulate=False):
    """`simulate`: list the stress simulations the caller is about to run (sims.stress) as running"""
    a = _read(os.path.join(root, "app.json"))
    out = os.path.join(root, "out")
    run = _read(os.path.join(out, "run.json"), {"status": "error", "error": "no run.json"})
    run["_job"] = a["job"]
    os.makedirs(os.path.join(root, "view"), exist_ok=True)
    if a["verb"] in ("vest", "skirt"):
        from . import garment_view
        return garment_view.build(root, a, run)
    if a["verb"] == "make":
        from . import make_view
        return make_view.build(root, a, run)
    spec = catalog.CATALOG.get(a["verb"], {})
    near = nearest.make(root, a["verb"], a["job"], run)          # refused, with a whole design left behind: show that one, failing
    out = nearest.folder(root) if near else out
    summary = _read(os.path.join(out, a["verb"] + ".json"), {})
    checks, record = CK.load(out, a["verb"], summary)
    failed = [c for c in checks if c["status"] == "fail"]
    status = "failed" if near else {"bad_job": "refused", "error": "error"}.get(run["status"]) or ("failed" if run["status"] in ("check_failed", "not_fully_checked") or failed else "verified" if checks else "done")
    parts, joints, dims, results, shown = [], [], [], [], {}
    if status not in ("refused", "error"):
        try:
            specs, joints, names = assemble(a["verb"], a["job"], summary, out)
            parts, joints = write_parts(specs, joints, root)
            try:
                handover.deliver(root, specs, spec.get("title") or _nice(a["verb"]), out, a["verb"])
            except Exception as e:  # noqa: BLE001 - the parts' own files are there without it
                print(f"assembly file: {e!r}", flush=True)
            dims, results = anchors.describe(a["verb"], a["job"], summary, names, parts)
            where = anchors.places(a["verb"], a["job"], summary, names, parts)
            for c in checks:
                if c["name"] in where:
                    c["place"] = where[c["name"]]
            shown = {"context_note": assembly.notes(a["verb"], a["job"], summary), "section": assembly.SECTION.get(a["verb"])}
        except Exception as e:  # noqa: BLE001 - a part that cannot be drawn must not hide its checks
            run["view_error"] = repr(e)
    v = {"id": a["id"], "title": spec.get("title") or _nice(a["verb"]), "module": a["module"], "verb": a["verb"], "status": status, "seconds": run.get("seconds"), "created": a["created"], "parent": a.get("parent"), "origin": a["origin"],
         "request": a.get("request"), "inputs": catalog.inputs_for(a["verb"], a["job"], a.get("stated", []), a.get("why", {})), "parts": parts, "joints": joints, "dims": dims, "results": results, "checks": checks,
         "failure": _failure(run, failed, status), "sims": charts.build(a["verb"], a["job"], out) + (sims.pending(a["verb"], parts) if simulate and status != "error" else []), "files": _files(root, out), "record": record, "view_error": run.get("view_error"), "caveat": CK.caveat(a["verb"], a["job"], summary) if checks else "", "note": "Simulation only. Nothing has been built.", **{k: x for k, x in shown.items() if x}}
    if near:
        v["nearest"] = nearest.say(a["job"], summary["rounded"])
        v["context_note"] = f"{v['nearest']} The handle and swivel pad are drawn for scale and aren't checked."
    n = len(checks)
    from . import words
    v["headline"] = {"verified": f"All {n} checks pass", "failed": words.headline(len(failed), n) if failed else "A check failed", "refused": "Can't be built as asked", "error": "Something broke"}.get(status, "Finished")
    return v


def plain(msg, verb=None):
    """a generator's refusal without its own name in front, with inputs and materials called what the window calls them"""
    msg = re.sub(r"^[a-z_]+: ", "", msg)
    for i in catalog.CATALOG.get(verb, {}).get("inputs", []):
        msg = re.sub(rf"'?\b{i['key']}\b'?", i["label"].lower(), msg)
    for k, v in CK.LABELS.items():
        msg = msg.replace(k, v)
    msg = re.sub(r"; see [^;]*\.json", "", msg.replace("requirements need ", "This needs a value for "))
    return msg[:1].upper() + msg[1:] + ("" if msg.endswith((".", "?")) else ".") if msg else ""


def _failure(run, failed, status):
    if status == "refused":
        return {"title": "Can't be built as asked", "reason": plain(run.get("error", ""), run.get("verb")), "checks": [], "fixes": []}
    if status == "error":
        return {"title": "Something broke", "reason": run.get("error", ""), "checks": [], "fixes": []}
    if status == "failed":
        return {"title": f"{len(failed)} check{'s' if len(failed) != 1 else ''} failed", "reason": failed[0]["name"] if failed else ", ".join(_nice(x) for x in run.get("failed_checks", [])), "checks": [c["id"] for c in failed], "fixes": []}
    return None


SAID = {  # the checks added since working.py was written, as a maker would say how they are worked out: (pattern in the check's name, sentence)
    r"^Inside corners": "At each rounded corner the frame is worked out as a curved beam, which is stressed harder on its inside than a straight one. The figure is the stress at which the metal stays bent, over the stress there.",
    r"^Frame survives repeated use": "Each tightening swings the stress at the inside corners from nothing to full. Cracks start there long before the metal bends, so that swing is compared with what the metal is published to take for that many times.",
    r"^Full opening with the pad on": "The gap in the frame, less the pad and the little room the screw needs at the top.",
    r"guide blocks resist": "The load's weight and its push, times how far they sit from the guides, against what the maker rates the blocks for.",
    r"^Doesn't ring": "How fast the spring would shake by itself, worked out from its wire, turns and weight, over how fast it is worked.",
    r"^Survives repeated squeezing": "The stress in the wire swings each time it is squeezed. That swing is compared with what this wire is published to take.",
    r"^Shaft doesn't sag": "The bend of the shaft is added up along its length, which gives how far it drops under the load.",
    r"^Shaft step survives": "The stress at the step is raised by its sharp corner. The swing of it, once a turn, is compared with what the metal can take for ever.",
    r"(?:[Pp]inion|[Gg]ear) shaft (?:holds the twist|is strong enough)$": "The shaft is worked out as a round bar, twisted by the torque and not bent. The figure is the stress the margin allows, over the stress at its surface.",
    r"key holds$": "The torque tries to slice the key and to crush its sides. The figure is for whichever comes first, with the margin taken off.",
    r"metal under its teeth$": "The metal between the key's groove and the bottom of the teeth, over the height of a tooth. With too little, the rim bends along with the teeth.",
    r"^End caps hold": "The cap is worked out as a flat disc held only at its circle of bolts, with the pressure pushing on everything inside the seal. The bolt holes aren't counted. The figure is the stress the margin allows, over the stress at the middle.",
    r"^Flanges hold": "The bolts pull at the flange's outer part, and it bends where it meets the tube. The figure is the stress the margin allows, over the stress there."}


def _torn(v, c, root):
    """the cloth's stretch check also fails on its worst place, or on too many places stretched hard; the number shown is then the one that failed, not the one that was fine"""
    from . import words
    from ..garment.truth_check import LIMITS as L
    got = {}
    try:
        with open(os.path.join(root, "out", "log.jsonl"), encoding="utf-8") as f:
            for line in f:
                if '"over_10_pct"' in line:
                    got = (json.loads(line).get("stretch") or got)
    except (OSError, ValueError):
        pass
    for k, lim, what, q in (("max_pct", 100 * L["stretch_max"], "", "Is the worst place stretched no more than leather can take?"), ("over_10_pct", 100 * L["stretch_10_share"], " of the cloth", "Is almost none of it stretched by more than a tenth?")):
        x = got.get(k)
        if isinstance(x, (int, float)) and x > lim:
            a, b = words.pair(x, lim)
            c.update(value=x, limit=lim, unit="%", margin=round(lim / x, 3), value_text=f"{a}%{what}", limit_text=f"at most {b}%", question=q, method="How much longer each edge of the simulated cloth is than on its flat pattern. " + ("This is the longest." if k == "max_pct" else "This is the share of them that are more than 10% longer."))
            c["short"] = words.short(c)
            return
    c.update(yes_no=True, short="No", value_text="No", limit_text="")


def plainly(v, root):
    """what is a fit and not a strength says what it came to and not "1\u00d7 what's needed", and isn't called the closest to its limit"""
    from . import words
    moved = False
    for c in v.get("checks") or []:
        raw = (c.get("sealed") or {}).get("method") or ""
        said = next((s for rx, s in SAID.items() if re.search(rx, c["name"])), None)
        if said and not (c["name"] in ("Shaft is strong enough",)):
            c["method"] = said
        elif re.match(r"[\w(][^ ]* ?[*/(]", c.get("method") or "") and c["method"][:12] == raw[:12]:
            c["method"] = ""          # a bare formula: it is set below the sentence, so it isn't said twice
        if c["name"] == "Full opening with the pad on" and c.get("value") is not None and c["kind"] != "match":
            c.update(kind="match", actual_text=c["value_text"], asked_text="asked " + c["limit_text"].removeprefix("at least "), short=c["value_text"], tight=False)
            words.speak(c)
            if c.get("was"):
                c["was"].update(kind="match", actual_text=c["was"]["value_text"], short=c["was"]["value_text"])
            moved = True
        if c.get("id") == "stretch" and c["status"] == "fail" and (words.room(c) or 0) > 1:
            _torn(v, c, root)
            if (v.get("failure") or {}).get("checks") == ["stretch"]:
                v["failure"]["reason"] = f"{c['name']}? No."
        if v.get("verb") == "clamp" and re.search(r"(Inside corners|Top arm|Back of the frame) (holds?|survives?)", c["name"]):          # which of the stress picture's loads it is about
            c["load"] = {"id": "hand" if "over-tightening" in c["name"] else "asked"}
        if v.get("verb") == "clamp" and c["name"].startswith("Inside corners"):          # the frame's own sizes move this one too; a held one is named first
            held = [h["key"] for h in v.get("held") or []]
            c["inputs"] = [q["key"] for q in c["levers"]] if c.get("levers") else [*held, *(k for k in c["inputs"] if k not in held), *(k for k in words.HELD if k not in held)]
    if moved:
        v["closest"] = words.closest(v["checks"], v.get("verb"), v.get("job") or {})
    words.rank(v.get("checks") or [])
    return v


def working(v, root):
    """each measured check's formula, set as a textbook sets it and with the run's own numbers in it: `working` = [{kind: formula | numbers, html}]. The HTML is typeset.py's: escaped, and only span, i, sub, sup"""
    from ..assure import typeset as T
    if v.get("verb") == "make":          # its rows are measurements and a simulation, told in words (make_view.py)
        return v
    plainly(v, root)
    cs = [c for c in v.get("checks") or [] if (c.get("sealed") or {}).get("method") and not c.get("yes_no")]
    rec = _read(os.path.join(root, "out", "verify", "seal", "sealed_record.json"), {}) if cs else {}
    reqs = {r["id"]: r for r in rec.get("requirements") or []}
    names = T.run_names(os.path.join(root, "out")) if reqs else {}
    for c in cs:
        r = reqs.get(c["id"]) or {}
        res, m = r.get("result") or {}, re.search(r"'([^']+)'", r.get("text", ""))
        try:
            got = T.working(r.get("method") or "", names.get(m[1] if m else "", names.get("")), res.get("value"), res.get("unit") or "")
        except (ValueError, KeyError, TypeError, ArithmeticError):          # a formula that can't be set is left out; the sentence still says how it was worked out
            continue
        c["working"] = [{"kind": p["kind"], "html": p["html"]} for p in got["pieces"] if p["kind"] in ("formula", "numbers")] if c.get("value") or not isinstance(c.get("value"), (int, float)) else []          # nothing to show for a load of nothing
    return v


def write(root, simulate=False):
    v = build(root, simulate)
    _write(os.path.join(root, "view", "view.json"), v)
    page = handover.report(root) if any(f["name"] == "report.html" for f in v.get("files") or []) else None
    if page:          # the copy on disk; the server makes it again when it is asked for, with the picture the window takes later
        with open(os.path.join(root, *next(f["path"] for f in v["files"] if f["name"] == "report.html").split("/")), "w", encoding="utf-8") as f:
            f.write(page)
        next(f for f in v["files"] if f["name"] == "report.html")["size"] = len(page.encode())
        _write(os.path.join(root, "view", "view.json"), v)
    return v


if __name__ == "__main__":
    import sys
    print(json.dumps(write(sys.argv[1]), indent=1))
