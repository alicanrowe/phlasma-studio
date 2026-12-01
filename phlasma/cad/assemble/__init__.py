"""phlasma cad assemble: assembly / disassembly animation of a multi-part model, with checked collisions.

Job: {"mold": "folder of STL or one GLB", "units": "mm", "up": "z",
      "parts": {regex: {"role","material","pull"}}, "build": [stages], "demold": [stages], "pour": {...},
      "tol": 1.0, "video": {"clips": ["demold", "build"], "views": ["shaded", "wire"], "fps": 20, "size": [960, 540]},
      "glb": true}
Stage: {"label", "parts": regex, "move": "pull" | "drop" | "vector" | "plan" | "reverse", "dist", "first", "avoid", ...}
See anim.py for the planner and collision check, video.py for the MP4 export. Motion provenance is written to
run.json under metrics.motion: each stage is `manual` (the order is the job's), each part's direction is `named`
(from the part name or the job's `pull`) or `derived` (found by the path planner).
"""
import json, os, re, types

from phlasma.core.jobs import BadJob


def assemble(job, out, log, **opts):
    """build the assembly/disassembly clips from real geometry, verify every clip for collisions, export GLB + MP4"""
    from . import anim, video
    from . import _voxel as vx
    path = job.get("mold")
    if not path:
        raise BadJob("job needs 'mold': a folder of STL files or one GLB")
    if not os.path.isabs(path):
        path = os.path.join(job.get("_dir", "."), path)
    if not os.path.exists(path):
        raise BadJob(f"mold not found: {path}")
    spec = {k: v for k, v in job.items() if not k.startswith("_") and k not in ("mold", "video", "glb", "tol")}
    cast = job.get("cast")
    if cast and not os.path.isabs(cast):
        cast = os.path.join(job.get("_dir", "."), cast)
    a = types.SimpleNamespace(mold=path, cast=cast, out=os.path.join(out, "assembly.glb"), report=None,
                              plan_res=float(job.get("plan_res", 8.0)), tol=float(job.get("tol", 1.0)),
                              faces=int(job.get("faces", 7000)), slices=int(job.get("slices", 48)),
                              no_verify=False, cache=os.path.join(out, "cache"))
    log("assemble_start", mold=path)
    rep = anim.run(a, spec)
    clips, parts = rep.pop("_timelines"), rep.pop("_parts")
    outs = {}
    if job.get("glb", True):
        outs["glb"] = a.out
    vcfg = job.get("video", {})
    vids = {}
    for clip in vcfg.get("clips", ["demold", "build"]):
        if clip not in clips:
            continue
        for mode in vcfg.get("views", ["shaded"]):
            f = os.path.join(out, f"{clip}_{mode}.mp4")
            r = video.render_clip(clips[clip], parts, f, mode=mode, size=tuple(vcfg.get("size", (960, 540))),
                                  fps=int(vcfg.get("fps", 20)), log=lambda m: log("render", msg=m))
            vids[f"{clip}_{mode}"] = r
            log("video", clip=clip, mode=mode, seconds=r["seconds"])
    outs["videos"] = {k: v["path"] for k, v in vids.items()}
    outs["report"] = os.path.join(out, "assembly_report.json")
    # provenance: which inputs were typed by a person, which were read from names, which were derived
    sp = spec.get("parts", {})
    planned = {c for st in spec.get("demold", []) if st.get("move") == "plan" for c in anim_codes(parts, st["parts"])}
    motion = {"stage_order": "manual (from the job)", "parts": {}}
    for c, p in parts.items():
        if c == "CAST":
            continue
        if c in planned:
            motion["parts"][c] = "derived (path planner)"
        elif any(re.search(pat, p.name) and "pull" in cfg for pat, cfg in sp.items()):
            motion["parts"][c] = "manual (job pull)"
        elif p.pull is not None:
            motion["parts"][c] = "named (from the part name)"
        else:
            motion["parts"][c] = "none"
    rep["motion"] = motion
    json.dump(rep, open(outs["report"], "w"), indent=1, default=float)
    ncoll = {k: len(v.get("collisions", [])) for k, v in rep["clips"].items()}
    nowayout = [w for w in rep["warnings"] if "no way out" in w]
    checks = {"collisions": {"pass": sum(ncoll.values()) == 0, "per_clip": ncoll,
                             "tol_mm": a.tol, "max_depth_mm": {k: round(v.get("max_depth", 0), 2) for k, v in rep["clips"].items()}},
              "way_out": {"pass": not nowayout, "problems": nowayout}}
    return {"outputs": outs, "checks": checks,
            "metrics": {"parts": len([c for c in parts if c != "CAST"]), "durations_s": {k: v.get("duration_s") for k, v in rep["clips"].items()},
                        "samples": {k: v.get("samples") for k, v in rep["clips"].items()}, "motion": motion,
                        "demold_order": rep.get("demold_order"), "warnings": rep["warnings"], "seconds": rep.get("total_s")}}


def anim_codes(parts, rx):
    return [c for c in parts if re.search(rx, c) or re.search(rx, parts[c].name)]
