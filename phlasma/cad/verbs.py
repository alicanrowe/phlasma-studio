"""phlasma cad verbs. Signature fn(job, out, log, **opts) -> {"outputs", "checks", "metrics"} (core/jobs.py)."""
import json, math, os, time
import numpy as np

from phlasma.core.jobs import BadJob
try:
    from . import model as M, checks as C, export as X, preview as P
except ImportError as _e:  # core install (no build123d): evidence / judge / drive verbs still work, the geometry verbs say what is missing
    class _Missing:
        def __getattr__(self, name):
            raise ImportError(f"this verb needs the CAD extra: pip install 'phlasma-studio[cad]' ({_e})")
    M = C = X = P = _Missing()

from .generator_contract import only_keys as _keys  # noqa: E402

MODEL_KEYS = set("name units kind parts model params sheet ring_size_us ring_axis checks allow_overlap cnc export check kerf requirements".split())
SKETCH_KEYS = set("name params points lines circles arcs splines constraints profile part allow_free requirements table".split())
DEFAULT_EXPORTS = ["step", "stl", "glb", "dxf", "cnc", "cutlist", "preview"]


def _load(job, opts, log):
    t = time.time()
    try:
        m = M.load(job, opts)
    except M.ModelError as e:
        raise BadJob(str(e))
    except (ValueError, KeyError, TypeError) as e:       # a part that cannot be made (zero height, two parts of one name, a missing key)
        raise BadJob(f"{type(e).__name__}: {e}")
    log("model_built", parts=len(m.parts), units=m.units, seconds=round(time.time() - t, 2))
    return m


def _checks(m, log):
    t = time.time()
    res = C.run_all(m, {})
    for k, v in res.items():
        log("check", "info" if v.get("pass", True) else "warn", name=k, ok=v.get("pass", True))
    log("checks_done", seconds=round(time.time() - t, 2))
    return res


def _stated(job, step, out, outputs, checks):
    """job["requirements"] (the drawing's dimensions, see part_check.py) measured on the STEP as written; each one lands in checks"""
    if "requirements" not in job:
        return
    from .part_check import check_file
    if not step:
        raise BadJob("requirements are measured on the STEP, and this job writes none")
    rows, outputs["part_check"], _ = check_file(step, job["requirements"], out)
    checks.update({(k if k not in checks else f"part_check.{k}"): v for k, v in rows.items()})


def build(job, out, log, **opts):
    """build a model, run every check, write the exports and a preview. "requirements": stated dimensions measured on the written STEP (see part_check)"""
    _keys("build", job, MODEL_KEYS)
    m = _load(job, opts, log)
    exports = job.get("export", DEFAULT_EXPORTS)
    res = _checks(m, log) if job.get("check", True) else {}
    unseen = C.not_run(m, res) if res else [{"check": "all", "why": "the job says check: false, so nothing was checked"}]
    outs = {}
    name = X.safe(m.name)
    if "step" in exports:
        f = X.step(m, os.path.join(out, f"{name}.step"))
        if f:
            outs["step"] = f
            res["step"] = X.step_readback(m, f)
        else:
            unseen.append({"check": "step", "why": "no STEP was written: every part is a mesh"})
    if "stl" in exports:
        outs["stl"] = X.stl(m, os.path.join(out, "stl"))
    if "glb" in exports:
        outs["glb"] = X.glb(m, os.path.join(out, f"{name}.glb"))
    nest_rep = {}
    if "dxf" in exports and m.sheet:
        files, nest_rep = X.laser_sheets(m, os.path.join(out, "cut"), kerf=job.get("kerf", m.sheet.get("kerf", 0.0)))
        outs["cut"] = files
        if nest_rep.get("too_big"):
            res.setdefault("laser", {"pass": True})
            res["laser"]["pass"] = False
            res["laser"]["too_big"] = nest_rep["too_big"]
    cnc = job.get("cnc") or (m.sheet or {}).get("cnc")
    if "cnc" in exports and m.sheet and cnc:
        files, _ = X.laser_sheets(m, os.path.join(out, "cut_cnc"), kerf=0.0, dogbone_d=cnc["tool_d"], suffix="_cnc")
        outs["cnc"] = files
    if "cutlist" in exports and m.kind == "furniture":
        outs["cutlist"], rows = X.cutlist(m, os.path.join(out, "build"))
    _stated(job, outs.get("step"), out, outs, res)
    info = X.parts_json(m, os.path.join(out, "parts.json"), {"checks": res, "nest": nest_rep})
    outs["parts"] = os.path.join(out, "parts.json")
    if "preview" in exports:
        outs["preview"] = P.render(m, os.path.join(out, "preview.png"))
    log("exported", files=sum(len(v) if isinstance(v, list) else 1 for v in outs.values()))
    metrics = {"parts": len(m.parts), "units": m.units, "total_mass_g": info["total_mass_g"],
               "params": m.meta.get("params"), "nest": nest_rep or None}
    return {"outputs": outs, "checks": res, "metrics": metrics, "not_checked": unseen}


def check(job, out, log, **opts):
    """checks only (fast loop while designing): same job as build, no exports"""
    _keys("check", job, MODEL_KEYS)
    m = _load(job, opts, log)
    res = _checks(m, log)
    info = X.parts_json(m, os.path.join(out, "parts.json"), {"checks": res})
    outs = {"parts": os.path.join(out, "parts.json")}
    if job.get("requirements"):          # measured on a STEP, as build does; they used to be dropped without a word
        _stated(job, X.step(m, os.path.join(out, f"{X.safe(m.name)}.step")), out, outs, res)
    return {"outputs": outs, "checks": res, "not_checked": C.not_run(m, res),
            "metrics": {"parts": len(m.parts), "total_mass_g": info["total_mass_g"]}}


def check_mesh(job, out, log, **opts):
    """check existing files: {"files": ["a.stl", "b.glb"], "units": "mm", "kind": "jewelry", "checks": {...}, "material"}
    Without "units" a GLB is read in metres (its specification) and anything else in mm, which is then listed under not_checked."""
    import trimesh
    from .part import Model
    _keys("check_mesh", job, {"name", "files", "units", "kind", "checks", "material"})
    m = Model(job.get("name", "imported"), job.get("units", "mm"), job.get("kind", "object"),
              checks=job.get("checks", {}))
    guessed = []
    try:
        if M.nan_in(job):
            raise M.ModelError(f"{M.nan_in(job)} is NaN or infinite")
        for f in job["files"]:
            f = M.resolve(f, job)
            sc = trimesh.load(f, force="scene")
            gltf = f.lower().endswith((".glb", ".gltf"))
            if "units" not in job and not gltf:
                guessed.append(os.path.basename(f))
            seen = {}
            for node in sc.graph.nodes_geometry:                # placed instances, not the raw geometry: the node says where a part is
                T, nm = sc.graph[node]
                g = sc.geometry[nm].copy()
                g.apply_transform(T)
                if gltf and "units" not in job:
                    g.apply_scale(1000.0)
                seen[nm] = seen.get(nm, 0) + 1
                m.mesh(f"{os.path.splitext(os.path.basename(f))[0]}:{nm}" + (f"#{seen[nm]}" if seen[nm] > 1 else ""), g, job.get("material", ""))
    except (M.ModelError, ValueError, KeyError) as e:
        raise BadJob(f"check_mesh: {e}")
    res = _checks(m, log)
    unseen = C.not_run(m, res)
    V = [p.mesh().bounds for p in m.parts if len(p.mesh().vertices)]
    size = ((np.max([b[1] for b in V], 0) - np.min([b[0] for b in V], 0)) * m.mm).round(3).tolist() if V else None
    if guessed:
        unseen.append({"check": "units", "why": f"no units given and {guessed[:4]} does not carry any: read as mm, overall size {size} mm"})
    return {"outputs": {}, "checks": res, "metrics": {"parts": len(m.parts), "size_mm": size}, "not_checked": unseen}


def _lost_surface(src, mesh, tol, n=4000):
    """(share of the source's surface farther than tol outside the result, one such point). Surface buried inside the result is not lost."""
    from scipy.spatial import cKDTree
    pts = np.asarray(src.sample(n, seed=0))
    d = cKDTree(np.vstack([mesh.vertices, mesh.triangles_center])).query(pts)[0]
    far = pts[d > tol]
    if len(far):
        far = far[~C.inside(mesh, far)]
    return len(far) / n, far[0].round(2).tolist() if len(far) else None


def remesh(job, out, log, **opts):
    """clean any mesh (scan, AI model, old export) into one watertight solid at true size, then check it.
    job: {"file": "x.glb", "units": "mm", "scale": 1 | "fit": {"axis": "longest" | "x", "size": 14.0}, "pitch": 0.1,
          "offset": 0.0 (grow + / shrink -), "smooth": 0.0 (blur radius), "material": "brass", "kind": "jewelry",
          "up": "z" | "y" (y-up files are turned z-up)}"""
    import trimesh
    from scipy.ndimage import gaussian_filter
    from .part import Model
    from .sdf import mesh_to_sdf, Scene, weld
    try:
        f = M.resolve(job["file"], job)
    except (KeyError, M.ModelError) as e:
        raise BadJob(str(e))
    src = weld(trimesh.load(f, force="mesh"))
    if job.get("up", "z") == "y":
        src.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    sc = float(job.get("scale", 1.0))
    if job.get("fit"):
        a = job["fit"].get("axis", "longest")
        ax = int(np.argmax(src.extents)) if a == "longest" else "xyz".index(a)
        sc = job["fit"]["size"] / float(src.extents[ax])
    src.apply_scale(sc)
    src.apply_translation(-src.bounds[0] * [1, 1, 1] + [0, 0, 0])
    log("loaded", faces=len(src.faces), watertight=bool(src.is_watertight), extents=src.extents.round(3).tolist())
    pitch = float(job.get("pitch", max(max(src.extents) / 300, 0.05)))
    D, lo, p = mesh_to_sdf(src, pitch)
    if job.get("smooth"):
        D = gaussian_filter(D, job["smooth"] / pitch)
    D = D - float(job.get("offset", 0.0))
    s = Scene()
    s.grid_sdf(np.pad(D, 2, constant_values=D.max()), lo - 2 * p, p)
    mesh = s.mesh(voxel=p, keep="largest")
    m = Model(job.get("name", os.path.splitext(os.path.basename(f))[0]), job.get("units", "mm"), job.get("kind", "jewelry"),
              checks=job.get("checks", {}))
    m.mesh("body", mesh, job.get("material", "brass"))
    res = _checks(m, log)
    # the remesh must keep the form: a seam-split or leaky source can fill wrong and leave a scrap
    ratio = float(mesh.area / max(src.area, 1e-9))
    res["survived"] = {"area_ratio": round(ratio, 3), "floor": 0.6,
                       "pass": bool(ratio >= 0.6 or job.get("offset") or job.get("smooth"))}
    lost, at = _lost_surface(src, mesh, 2 * p + abs(float(job.get("offset", 0.0))) + float(job.get("smooth", 0.0)))
    if lost > 0.01:
        res["survived"]["lost_fraction"] = round(lost, 3)
        res["survived"]["not_checked"] = f"{lost:.0%} of the source's surface is nowhere near the result (a loose body dropped, or a thin part eaten), e.g. at {at}"
    outs = {"stl": X.stl(m, os.path.join(out, "stl")), "glb": X.glb(m, os.path.join(out, f"{m.name}.glb")),
            "preview": P.render(m, os.path.join(out, "preview.png"))}
    info = X.parts_json(m, os.path.join(out, "parts.json"), {"checks": res})
    unseen = C.not_run(m, res)
    if "units" not in job and not job.get("fit") and "scale" not in job:
        unseen.append({"check": "units", "why": f"no units, scale or fit given: read as mm, overall size {(mesh.extents * m.mm).round(3).tolist()} mm"})
    return {"outputs": outs, "checks": res, "not_checked": unseen,
            "metrics": {"source_faces": len(src.faces), "source_watertight": bool(src.is_watertight), "faces": len(mesh.faces),
                        "scale": sc, "pitch": p, "mass_g": info["total_mass_g"], "extents_mm": (mesh.extents * m.mm).round(3).tolist()}}


def schema(job, out, log, **opts):
    """describe what the cad module takes, for an agent discovering it"""
    from . import brep, model, sketch, jewelry, sdf
    d = {"verbs": {k: (v.__doc__ or "").strip() for k, v in VERBS.items()},
         "job": model.__doc__, "brep_tree": brep.__doc__, "sketch": sketch.__doc__, "sdf": sdf.__doc__,
         "jewelry": jewelry.__doc__, "checks": C.__doc__, "exports": DEFAULT_EXPORTS,
         "examples": sorted(os.listdir(os.path.join(M.SUITE, "examples", "cad")))}
    f = os.path.join(out, "schema.json")
    with open(f, "w") as fh:
        json.dump(d, fh, indent=1)
    return {"outputs": {"schema": f}, "checks": {}, "metrics": {}}



def _load_mech(job, set_):
    import importlib.util
    if job.get("_mech") is not None:          # a Mech already built (verify on an imported STEP)
        return job["_mech"]
    path = job.get("model")
    if not path:
        raise BadJob("job needs 'model': a Python file with build(p) -> Mech (see examples/mech/stinger_geneva.py)")
    if not os.path.isabs(path):
        path = os.path.join(job.get("_dir", "."), path)
    if not os.path.exists(path):
        raise BadJob(f"model not found: {path}")
    spec = importlib.util.spec_from_file_location("mech_model", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    p = dict(getattr(mod, "PARAMS", {}))
    p.update(job.get("set", {}))
    p.update(set_ or {})
    try:
        m = mod.build(p)
        if hasattr(m, "values"):
            m.values()                      # a joint that follows nothing is found here, by name
    except ValueError as e:
        raise BadJob(f"model {os.path.basename(path)}: {e}")
    return m


def _mech_mate_checks(m, opt):
    """the 3D mate model, the measured mobility and each Geneva's pin geometry as ordinary mech checks, so they land in the report and the
    evidence record next to interference and function. opt: true or {"n": poses per joint (default 5), "tolerance_mm", "tolerance_deg"}"""
    from . import mates as MT, geneva_check as GC
    o = opt if isinstance(opt, dict) else {}
    tol_mm, tol_deg = float(o.get("tolerance_mm", 0.01)), float(o.get("tolerance_deg", 0.01))
    mob = MT.mobility_of_mech(m)
    sw = MT.limit_sweep(m, n=int(o.get("n", 5)))
    bad = {k: v for k, v in sw.items() if v["reachable"] < v["poses"] or v["worst_position_mm"] > tol_mm or v["worst_orientation_deg"] > tol_deg}
    checks = {"mate_mobility": {"pass": bool(mob["ok"]), "measured": mob["measured"], "expected": mob["expected"]},
              "mate_pose_agreement": {"pass": not bad, "joints_swept": len(sw), "bad_joints": sorted(bad), "tolerance_mm": tol_mm, "tolerance_deg": tol_deg,
                                      "worst_position_mm": max((v["worst_position_mm"] for v in sw.values()), default=0.0),
                                      "worst_orientation_deg": max((v["worst_orientation_deg"] for v in sw.values()), default=0.0)}}
    gen = {j.name: GC.check(j.mimic) for j in m.joints.values() if j.mimic is not None and j.mimic.name == "geneva"}
    if gen:
        checks["geneva_pin_geometry"] = {"pass": all(g["ok"] for g in gen.values()), "joints": {k: {"worst_deg": g["worst_deg"], "index_per_turn_deg": g["index_per_turn_deg"]} for k, g in gen.items()}}
    return checks


def mech(job, out, log, **opts):
    """assembly check: parts + named joints, exact interference over every joint's sweep, function, fits, walls, purchasable.
    job: {"model": "x.py" (build(p) -> Mech), "set": {param: value}, "n": 72 (sweep poses), "step": true, "poses": true,
    "mates": true | {"n": 5} (also check the 3D mate model: measured mobility, pose agreement over every joint's range, Geneva pin geometry)}"""
    _keys("mech", job, {"name", "model", "set", "n", "step", "poses", "frames", "mates"})
    m = _load_mech(job, opts.get("set"))
    rep = m.check(out=out, n=int(job.get("n", 72)), log=lambda *a, **k: log(a[0] if a else "mech", **k))
    extra = _mech_mate_checks(m, job.get("mates")) if job.get("mates") else {}
    rep["checks"] = {**rep["checks"], **extra}
    rep["failed"] = sorted(set(rep.get("failed", [])) | {k for k, v in extra.items() if not v["pass"]})
    rep["ready"] = not rep["failed"] if "ready" in rep and isinstance(rep["ready"], bool) else rep.get("ready")
    outs = {"report": os.path.join(out, "mech_report.json")}
    if extra:
        with open(outs["report"], "w") as f:
            json.dump(rep, f, indent=1, default=float)
    if job.get("poses", True):
        outs["poses"] = os.path.join(out, "poses.json")
        m.export_poses(outs["poses"], m.frames(n=int(job.get("frames", 120))))
    if job.get("step", False):
        outs["step"] = os.path.join(out, f"{m.name}.step")
        m.export_step(outs["step"])
    return {"outputs": outs, "checks": {k: v for k, v in rep["checks"].items()}, "not_checked": rep.get("not_checked", []),
            "metrics": {"parts": rep["parts"], "joints": rep["joints"], "ready": rep["ready"], "failed": rep["failed"], "seconds": rep["seconds"]}}


def render_mech(job, out, log, **opts):
    """render a mechanism's motion with PHLASMA's path tracer on black (GPU: tower only).
    job: {"model", "set", "frames": 120, "size": [1280, 720], "spp": 64, "fps": 30, "hide": ["disc*"], "target": [x,y,z], "height": mm,
          "azimuth": 38, "orbit": 40, "elevation": 22, "accent": ["crank"], "still": null}"""
    from . import mech_render
    m = _load_mech(job, opts.get("set"))
    r = mech_render.render(m, out, n=int(job.get("frames", 120)), size=tuple(job.get("size", (1280, 720))), spp=int(job.get("spp", 64)),
                           fps=int(job.get("fps", 30)), hide=tuple(job.get("hide", ())), accent=tuple(job.get("accent", ("crank", "pin"))),
                           azimuth=float(job.get("azimuth", 38)), orbit=float(job.get("orbit", 40)), elevation=float(job.get("elevation", 22)),
                           target=job.get("target"), height=job.get("height"), still=job.get("still"), device=job.get("device"),
                           name=job.get("name", "clip"), log=lambda s: log("render", msg=s))
    return {"outputs": {k: v for k, v in r.items() if k in ("mp4", "dir")}, "checks": {}, "metrics": {"frames": r["frames"]}}


def buildable(job, out, log, **opts):
    """will a shop accept these files and will the parts survive: walls, stock, counterbores, units, vendors.
    job: {"flat": [{"file": "a.dxf", "material": "6061", "stock_in": 0.25, "step": "a.step"}], "machined": [{"file": "b.step", "material": "6061"}],
    "drives": [{"name": "index", "holding_nm": 0.59, "rated_a": 2.0, "run_a": 1.0, "need_nm": 0.55}]}"""
    from . import buildable as B
    rep = B.check(job, base=job.get("_dir", "."))
    path = os.path.join(out, "buildable_report.json")
    with open(path, "w") as f:
        json.dump(rep, f, indent=1)
    return {"outputs": {"report": path}, "checks": {"ready": {"pass": rep["ready"], "failed": rep["failed"]}},
            "metrics": {"flat": len(rep["flat"]), "machined": len(rep["machined"]), "drives": len(rep["drives"])}}


def judge(job, out, log, **opts):
    """physics is the judge: simulated verdicts decide pass/fail, the old rules only warn (see judge.py).
    job: {"drives": [{"name", "holding_nm", "rated_a", "run_a", "need_nm" | "move": {...}}],
          "plates": [{"name", "dxf", "material", "stock_in", "supports": [...], "loads": [...]}], "calibration": "path.json"}"""
    from . import judge as Jg, buildable as B
    cal = Jg.Calibration(os.path.join(job["_dir"], job["calibration"])) if job.get("calibration") else Jg.Calibration()
    base = job.get("_dir", ".")
    from . import benchmarks as Bm
    bench = Bm.run()                      # a solver that misses a textbook answer cannot judge anything
    rep = Jg.judge(job, base, cal)
    rep["benchmarks"] = bench
    legacy = B.check({k: v for k, v in job.items() if k in ("flat", "machined", "drives")}, base=base) if any(k in job for k in ("flat", "machined", "drives")) else None
    rep["legacy_rules"] = None if legacy is None else {"ready": legacy["ready"], "failed": legacy["failed"], "role": "warnings only, not used for the verdict"}
    path = os.path.join(out, "judge_report.json")
    with open(path, "w") as f:
        json.dump(rep, f, indent=1, default=float)
    checks = {"solver_benchmarks": {"pass": all(b["pass"] for b in bench), "cases": {b["name"]: round(b["error"], 4) for b in bench}}}
    checks |= {k: {"pass": v["pass_"], "p_pass": v["p_pass"], "margin_median": v["margin_median"],
                  "assumed_not_measured": v["assumed_not_measured"]} for k, v in rep["verdicts"].items()}
    try:                                  # every verdict is a labelled row for the model that will learn to predict it
        from phlasma.design import runlog
        for k, v in rep["verdicts"].items():
            src = next((x for x in job.get("drives", []) + job.get("plates", []) if x.get("name") == k), {})
            runlog.record(job.get("dataset") or os.path.join(os.path.dirname(os.path.abspath(out)), "design_runs.jsonl"), "physics_judge",
                          {kk: vv for kk, vv in src.items() if kk != "field"}, forward={kk: vv for kk, vv in v.items() if kk != "field"}, passed=v["pass_"],
                          files=dict(run=out), note="solver verdict; real-world result to be attached with runlog.attach_forward")
    except Exception as e:                # logging never changes a verdict
        log("runlog_failed", "warn", msg=repr(e))
    return {"outputs": {"report": path}, "checks": checks, "metrics": {"warnings": rep["warnings"], "legacy_rules": rep["legacy_rules"]}}


def calibrate(job, out, log, **opts):
    """a real-world result disagrees with the simulator: move the parameter, do not add a rule.
    job: {"param": "drive.need_error", "value": 0.4, "sd": 0.1, "note": "what was measured, how", "calibration": "path.json"}"""
    from . import judge as Jg
    cal = Jg.Calibration(os.path.join(job["_dir"], job["calibration"])) if job.get("calibration") else Jg.Calibration()
    before = dict(cal.p(job["param"]))
    q = cal.update(job["param"], job["value"], job["sd"], job["note"])
    return {"outputs": {}, "checks": {}, "metrics": {"param": job["param"], "mean": [before["mean"], q["mean"]], "sd": [before["sd"], q["sd"]]}}


def evidence(job, out, log, **opts):
    """one machine-readable evidence record for a design (requirements -> checks -> verdicts, benchmarks, calibration,
    safety, gaps, traceability); see evidence.py. job: see evidence.py"""
    from . import evidence as Ev, judge as Jg
    cal = Jg.Calibration(os.path.join(job["_dir"], job["calibration"])) if job.get("calibration") else Jg.Calibration()
    base = opts.get("base") or (os.path.join(job["_dir"], job["base"]) if job.get("base") else job.get("_dir", "."))
    rec = Ev.build(job, base, cal)
    path = os.path.join(out, "evidence_record.json")
    with open(path, "w") as f:
        json.dump(rec, f, indent=1, default=float)
    return {"outputs": {"record": path},
            "checks": {"design_verified": {"pass": rec["status"] == "verified", "status": rec["status"], "counts": rec["counts"],
                                           "unverified": [r["id"] for r in rec["requirements"] if r["status"] == "unverified"]},
                       "solver_benchmarks": {"pass": rec["solver_benchmarks"]["pass_"]}},
            "metrics": {"requirements": len(rec["requirements"]), "still_assumed": rec["calibration"]["still_assumed"]}}


def vehicle(job, out, log, **opts):
    """one sentence in, one sealed evidence record out. The model turns the sentence into requirements, sizes and trims the
    design, builds the full assembly, and the mechanism judge checks it; the numbers land in an evidence record that is sealed,
    verified and written up, next to the STEP assembly and its NX hand-off check.
    job: {"model": "tern.py", "sentence": "...", "n": 36 (sweep poses), "revision": "r1", "signer": "name", "data_class": "public-unclassified"}
    The model file provides from_sentence(sentence, log) -> (mech, requirements, params) and
    evidence_requirements(requirements, params, report) -> the record's requirement rows; optionally run_checks(mech, out, n, log)
    -> a report shaped like Mech.check's, for a model with staged motion."""
    import importlib.util
    import time as _t
    from . import evidence as Ev, judge as Jg, nx
    from ..assure import verbs as Av
    from ..core.jobs import run_verb
    path = job.get("model")
    if not path or not job.get("sentence"):
        raise BadJob("job needs 'model' (a vehicle model file) and 'sentence'")
    path = path if os.path.isabs(path) else os.path.join(job.get("_dir", "."), path)
    if not os.path.exists(path):
        raise BadJob(f"model not found: {path}")
    spec = importlib.util.spec_from_file_location("vehicle_model", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "from_sentence") or not hasattr(mod, "evidence_requirements"):
        raise BadJob("model must provide from_sentence(sentence, log) and evidence_requirements(requirements, params, report)")
    work = os.path.join(out, "design")
    os.makedirs(work, exist_ok=True)
    m, req, p = mod.from_sentence(job["sentence"], lambda *a, **k: log("design", msg=" ".join(str(x) for x in a)))
    with open(os.path.join(work, "design.json"), "w") as f:
        json.dump({"sentence": job["sentence"], "requirements": req, "params": p}, f, indent=1, default=float)
    mlog = lambda *a, **k: log(a[0] if a else "mech", **k)
    # a model whose motion is staged (it changes mode in a set order) brings its own run_checks; same report shape
    rep = mod.run_checks(m, work, int(job.get("n", 36)), mlog) if hasattr(mod, "run_checks") else m.check(out=work, n=int(job.get("n", 36)), log=mlog)
    parts, joints, extra = nx.from_mech(m, None)
    step = os.path.join(work, f"{m.name}.step")
    nx.write_assembly(parts, step, m.name, joints, extra)
    chk = nx.check_step(step, parts, joints, extra.get("mates", []))
    with open(os.path.join(work, "nx_check.json"), "w") as f:
        json.dump(chk, f, indent=1, default=str)
    nx_ok = bool(chk.get("pass"))
    rows = mod.evidence_requirements(req, p, rep)
    rows.append({"id": f"R{len(rows) + 1}", "text": "The STEP AP242 assembly re-reads cleanly for hand-off to NX (syntax, units, names, solids, placements, constraints, round trip)",
                 "source": "PHLASMA hand-off rule", "plain": "Does the CAD file open cleanly in other CAD software?",
                 "verify": {"kind": "imported", "value": 1.0 if nx_ok else 0.0, "limit": 1.0, "op": ">=", "unit": "pass", "from": "design/nx_check.json (this run)", "this_run": True,
                            "method": "The STEP file is written, read back and compared part by part: syntax, units, names, solids, placements, constraints",
                            "assumes": "checked with the open CAD kernel, not opened in NX itself"}})
    files = [f for f in ("design.json", "mech_report.json", f"{m.name}.step", f"{m.name}.nx.json", "nx_check.json") if os.path.exists(os.path.join(work, f))]
    ej = {"design": {"name": m.name, "revision": job.get("revision", "r1"), "date": _t.strftime("%Y-%m-%d"),
                     "note": "generated from one sentence; nothing built or bench tested; nothing ordered", "sentence": job["sentence"]},
          "data_class": job.get("data_class", "public-unclassified"), "requirements": rows, "inputs": files}
    with open(os.path.join(work, "evidence.job.json"), "w") as f:
        json.dump(ej, f, indent=1, default=float)
    rec = Ev.build(ej, work, Jg.Calibration())
    rp = os.path.join(work, "evidence_record.json")
    with open(rp, "w") as f:
        json.dump(rec, f, indent=1, default=float)
    s1 = run_verb("assure", "seal", Av.seal, {"record": rp, "signer": job.get("signer", "phlasma"), "_dir": out}, os.path.join(out, "seal"), echo=False)
    sealed = os.path.join(out, "seal", "sealed_record.json")
    v1 = run_verb("assure", "verify", Av.verify, {"record": sealed, "base": work, "rerun": True, "_dir": out}, os.path.join(out, "verify"), echo=False)
    r1 = run_verb("assure", "report", Av.report, {"record": sealed, "base": work, "_dir": out, **({"image": job["image"]} if job.get("image") else {})},
                  os.path.join(out, "report"), echo=False)
    return {"outputs": {"step": step, "sealed_record": sealed, "report": os.path.join(out, "report", "report.html"), "design": os.path.join(work, "design.json")},
            "checks": {"judge": {"pass": not [k for k in rep["failed"] if k != "purchasable"], "failed": rep["failed"],
                                 "note": "purchasable stays open until a person checks each bought part at its vendor"},
                       "nx_handoff": {"pass": nx_ok},
                       "sealed_and_accepted": {"pass": s1["status"] == "ok" and v1["status"] == "ok" and r1["status"] == "ok"},
                       "no_requirement_failed": {"pass": rec["counts"]["failed"] == 0, "counts": rec["counts"]}},
            "metrics": {"parts": rep["parts"], "joints": rep["joints"], "record_status": rec["status"], "requirements": len(rows),
                        "unverified": [r["id"] for r in rec["requirements"] if r["status"] == "unverified"], "judge_seconds": rep["seconds"]}}


try:
    from .assemble import assemble, render_assembly  # noqa: E402
except ImportError:
    assemble = render_assembly = None

def _stops(mech, q, what):
    bad = mech.past_stops(q)
    if bad:
        raise BadJob(f"{what}: {'; '.join(bad)}")


def nx_export(job, out, log, **opts):
    """STEP AP242 assembly for Siemens NX (and any AP242 reader), written and then checked without NX.
    job: {"model": "x.py" (build(p) -> Mech), "set": {...}, "q": {joint: value}}  or  {"cad_model": "x.py"} for an exact-part cad model.
    Writes <name>.step + <name>.nx.json (joints, mates, fits, validation values) + nx_check.json."""
    from . import nx
    if job.get("cad_model"):
        m = _load({**job, "model": job["cad_model"]}, opts, log)
        parts, joints, extra = nx.from_model(m)
        name = m.name
    else:
        mm = _load_mech(job, opts.get("set"))
        _stops(mm, job.get("q"), "nx_export q")
        parts, joints, extra = nx.from_mech(mm, job.get("q"))
        name = mm.name
    f = os.path.join(out, f"{name}.step")
    rep = nx.write_assembly(parts, f, name, joints, extra)
    chk = nx.check_step(f, parts, joints, extra.get("mates", []))
    cf = os.path.join(out, "nx_check.json")
    with open(cf, "w") as fh:
        json.dump(chk, fh, indent=1, default=str)
    for k, v in chk.items():
        if isinstance(v, dict):
            log("nx_check", "info" if v.get("pass", True) else "warn", name=k, ok=v.get("pass", True))
    return {"outputs": {"step": f, "sidecar": rep["sidecar"], "check": cf},
            "checks": {k: v for k, v in chk.items() if isinstance(v, dict)},
            "metrics": {"parts": len(parts), "joints": len(joints), "schema": "AP242", "nx_opened": "not verified (no NX here)"}}


def nx_check(job, out, log, **opts):
    """check any STEP file for NX hand-off without NX: Part 21 syntax and references, AP242, units, names, solids, tolerance, colours.
    job: {"step": "file.step"}"""
    from . import nx
    path = job.get("step")
    if not path:
        raise BadJob("job needs 'step': a STEP file path")
    if not os.path.isabs(path):
        path = os.path.join(job.get("_dir", "."), path)
    if not os.path.exists(path):
        raise BadJob(f"step not found: {path}")
    chk = nx.check_step(path)
    cf = os.path.join(out, "nx_check.json")
    with open(cf, "w") as fh:
        json.dump(chk, fh, indent=1, default=str)
    return {"outputs": {"check": cf}, "checks": {k: v for k, v in chk.items() if isinstance(v, dict)}, "metrics": {}}


def nx_import(job, out, log, **opts):
    """read a STEP assembly from NX (or SolidWorks, Fusion, anything): part tree, names, colours, placements, mass properties.
    Writes the tree to nx_import.json and one GLB for a quick look. job: {"step": "file.step", "glb": true}"""
    from . import nx
    path = job.get("step")
    if not path or not os.path.exists(path if os.path.isabs(path) else os.path.join(job.get("_dir", "."), path)):
        raise BadJob("job needs 'step': an existing STEP file")
    if not os.path.isabs(path):
        path = os.path.join(job.get("_dir", "."), path)
    a = nx.read_assembly(path)
    rows = []
    for p in a["parts"]:
        pr = nx._shape_props(p["shape"].moved(nx._loc_from(p["M"])))
        rows.append({"name": p["name"], "path": p["path"], "color": p["color"], "material": p["material"], "props": p["props"],
                     "solids": len(p["shape"].solids()), "volume_mm3": round(pr["volume_mm3"], 3), "centroid_mm": [round(x, 3) for x in pr["centroid_mm"]],
                     "bbox_mm": [[round(x, 3) for x in b] for b in pr["bbox_mm"]]})
    f = os.path.join(out, "nx_import.json")
    with open(f, "w") as fh:
        json.dump({"unit": a["unit"], "tree": a["tree"], "parts": rows}, fh, indent=1, default=str)
    outs = {"tree": f}
    if job.get("glb", True):
        import trimesh
        sc = trimesh.Scene()
        for p in a["parts"]:
            V, F = p["shape"].moved(nx._loc_from(p["M"])).tessellate(0.05, 0.2)
            if not F:
                continue
            msh = trimesh.Trimesh(np.array([(v.X, v.Y, v.Z) for v in V]) / 1000.0, np.array(F), process=False)
            msh.apply_transform(np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1.0]]))
            sc.add_geometry(msh, node_name=p["name"])
        outs["glb"] = os.path.join(out, "nx_import.glb")
        sc.export(outs["glb"])
    hollow = [r["name"] for r in rows if not r["solids"] or r["volume_mm3"] <= 0]
    chk = {"pass": len(hollow) < len(rows), "parts": len(rows), "no_solid": hollow[:10]}
    if hollow and chk["pass"]:              # construction curves and reference planes travel beside real parts; so would a part that lost its solid
        chk["not_checked"] = f"{len(hollow)} entries hold curves or surfaces only, no solid: {hollow[:6]}"
    return {"outputs": outs, "checks": {"solids": chk},
            "metrics": {"parts": len(rows), "assembly_nodes": len(a["tree"])}}



def drawing(job, out, log, **opts):
    """dimensioned multi-view drawings (SVG + DXF) from any STEP assembly or a mechanism: one sheet per part and one for the whole
    assembly. Dimensions are nominal from the B-rep; tolerances are marked TBD and the sheet says an engineer must review them.
    job: {"step": "file.step"} or {"model": "x.py"} (build(p) -> Mech), "per_part": true, "max_parts": N (default: every part), "sheet": "A3"|"A4".
    "gdt": {"<part name>": {datums, holes, faces}} adds datum symbols and feature control frames to that part's sheet (see drawing._gdt_annotate); the stated tolerances
    are the design intent in the job, not engineer-reviewed."""
    from . import drawing as DR, nx
    from build123d import Compound
    _keys("drawing", job, {"name", "step", "model", "set", "per_part", "max_parts", "sheet", "gdt"})
    if job.get("step"):
        path = job["step"] if os.path.isabs(job["step"]) else os.path.join(job.get("_dir", "."), job["step"])
        if not os.path.exists(path):
            raise BadJob(f"step not found: {path}")
        a = nx.read_assembly(path)
        items = [(p["name"], p["shape"].moved(nx._loc_from(p["M"]))) for p in a["parts"]]
        title, undrawn = os.path.splitext(os.path.basename(path))[0], []
    else:
        m = _load_mech(job, opts.get("set"))
        W = m.pose()
        items = [(n, p.shape.moved(nx._loc_from(W[n]))) for n, p in m.parts.items() if p.shape is not None]
        undrawn = [n for n, p in m.parts.items() if p.shape is None]
        title = m.name
    if not items:
        raise BadJob("no solid geometry to draw")
    lost = sorted(set(job.get("gdt") or {}) - {n for n, _ in items})
    if lost:
        raise BadJob(f"gdt: no part is called {', '.join(map(repr, lost))}, so those tolerances would be on no sheet (parts: {', '.join(sorted(n for n, _ in items)[:20])})")
    size = job.get("sheet", "A3")
    folder = os.path.join(out, "drawings")
    os.makedirs(folder, exist_ok=True)
    index = {"title": title, "sheets": [], "note": DR.NOTE}
    r = DR.sheet(Compound([s for _, s in items]), f"{title} assembly", os.path.join(folder, "assembly.svg"), os.path.join(folder, "assembly.dxf"),
                 size, info=f"{len(items)} parts", fast=True)
    index["sheets"].append({"name": "assembly", "svg": "drawings/assembly.svg", "dxf": "drawings/assembly.dxf", **r})
    log("drawing", name="assembly", parts=len(items))
    left = []
    if job.get("per_part", True):
        most = int(job["max_parts"]) if job.get("max_parts") is not None else len(items)
        if most < 0:
            raise BadJob("max_parts is the number of parts to draw, 0 or more")
        left, used = [n for n, _ in items[most:]], {"assembly"}
        for n, s in items[:most]:
            fn = nx.part_name(n)
            for k in range(2, len(items) + 3):                # two names can come out as one file name, and the second sheet would replace the first
                if fn.lower() not in used:
                    break
                fn = f"{nx.part_name(n)[:56]}_{k}"
            used.add(fn.lower())
            r = DR.sheet(s, f"{title} / {n}", os.path.join(folder, fn + ".svg"), os.path.join(folder, fn + ".dxf"), size, gdt=(job.get("gdt") or {}).get(n))
            index["sheets"].append({"name": n, "svg": f"drawings/{fn}.svg", "dxf": f"drawings/{fn}.dxf", **r})
        log("drawing", name="parts", count=len(index["sheets"]) - 1)
    f = os.path.join(out, "drawings.json")
    unseen = ([f"{len(undrawn)} parts are meshes with no CAD solid and are on no sheet, the assembly's included: {undrawn}"] if undrawn else []) + (
        [f"max_parts {job['max_parts']} leaves {len(left)} parts without a sheet of their own: {left}"] if left else [])
    index["not_drawn"] = undrawn + left
    with open(f, "w") as fh:
        json.dump(index, fh, indent=1)
    return {"outputs": {"index": f, "folder": folder}, "not_checked": [{"check": "every_part_drawn", "why": "; ".join(unseen)}] if unseen else [], "checks": {"tolerances": {"pass": True, "advisory": True, "note": "TBD on every dimension: engineer review required"}},
            "metrics": {"sheets": len(index["sheets"]), "tolerances": "TBD, needs engineer review"}}



def _unfold_step(job, out, log):
    """job {"step": path, "k": 0.4, "thickness": optional}: unfold a sheet metal STEP to a flat DXF (see unfold.py for what it can and cannot do)"""
    from . import unfold as UF
    from build123d import import_step
    path = job["step"]
    if not os.path.exists(path):
        raise BadJob(f"step not found: {path}")
    name = job.get("name") or os.path.splitext(os.path.basename(path))[0]
    shape = import_step(path)
    res = UF.unfold(shape, k=float(job.get("k", 0.4)), thickness=job.get("thickness"))
    log("unfold", "info" if res["ok"] else "warn", name=name, ok=res["ok"], reason=res["reason"])
    if res.get("polygon") is None:
        raise BadJob(f"{name}: {res['reason']}")
    dxf, svg = os.path.join(out, f"{name}_flat.dxf"), os.path.join(out, f"{name}_flat.svg")
    UF.write_flat(res, dxf, svg, name)
    rep = {k: v for k, v in res.items() if k != "polygon"}
    f = os.path.join(out, f"{name}_unfold.json")
    with open(f, "w") as fh:
        json.dump(rep, fh, indent=1)
    return {"outputs": {"report": f, "flat_dxf": dxf, "flat_svg": svg},
            "checks": {"unfold": {"pass": res["ok"], "reason": res["reason"], "volume_ratio": res["volume_check"]["ratio"]},
                       "k_factor": {"pass": True, "advisory": True, "note": "K-factor is an assumed number; the maker's value and radii need an engineer's review"}},
            "metrics": {"thickness_mm": res["thickness"], "bends": len(res["bends"]), "flat_bounds_mm": res["bounds"], "holes": len(res["holes"])}}


def sheetmetal(job, out, log, **opts):
    """sheet metal part -> folded solid (STEP) + flat pattern (DXF with a BEND layer, SVG) + a dimensioned drawing of the folded part,
    from one description so they cannot disagree. See sheetmetal.py for the job. job: the spec itself, or {"parts": [spec, ...]}.
    K-factor and radii are the job's numbers, not a maker's: the checks are advisory and the sheets say an engineer must review."""
    from . import sheetmetal as SM, drawing as DR
    from build123d import export_step
    if job.get("step"):
        return _unfold_step(job, out, log)
    specs = job.get("parts") or [job]
    outs, checks, rows = {}, {}, []
    for sp in specs:
        name = sp.get("name", "part")
        try:
            folded = SM.folded(sp)
            rep = SM.flat_pattern(sp, os.path.join(out, f"{name}_flat.dxf"), os.path.join(out, f"{name}_flat.svg"))
        except (KeyError, ValueError, TypeError) as e:
            raise BadJob(f"{name}: {e}")
        step = os.path.join(out, f"{name}.step")
        export_step(folded, step)
        DR.sheet(folded, f"{name} (folded)", os.path.join(out, f"{name}_drawing.svg"), None,
                 info=f"sheet metal t {sp['t']} mm, flat length {rep['flat_length_mm']} mm")
        ck = SM.checks(sp)
        for k, v in ck.items():
            checks[f"{name}.{k}"] = v
            log("sheetmetal_check", "info" if v["pass"] else "warn", name=f"{name}.{k}", ok=v["pass"])
        hist = SM.history(sp)
        with open(os.path.join(out, f"{name}_history.json"), "w") as fh:
            json.dump(hist, fh, indent=1)
        rows.append({"name": name, "features": len(hist["features"]), **rep, "volume_mm3": round(folded.volume, 1), "solids": len(folded.solids())})
        outs[name] = {"flat_dxf": f"{name}_flat.dxf", "flat_svg": f"{name}_flat.svg", "step": f"{name}.step", "drawing": f"{name}_drawing.svg", "history": f"{name}_history.json"}
    f = os.path.join(out, "sheetmetal.json")
    with open(f, "w") as fh:
        json.dump({"parts": rows, "files": outs}, fh, indent=1)
    return {"outputs": {"report": f, **{f"{k}_flat_dxf": os.path.join(out, v["flat_dxf"]) for k, v in outs.items()}}, "checks": checks,
            "metrics": {"parts": len(rows), "flat_lengths_mm": {r["name"]: r["flat_length_mm"] for r in rows}}}


def sketch(job, out, log, **opts):
    """solve a 2D constraint sketch (constraints.py): points, lines, circles + constraints in, solved geometry and a dof report out.
    Fails (exit 3) unless the sketch is fully constrained, or job["allow_free"] is true."""
    from . import constraints as K
    try:
        s = K.from_job(job, opts.get("params"))
    except (K.SketchError, KeyError) as e:
        raise BadJob(str(e))
    rep = s.solve()
    log("sketch", status=rep["status"], dof=rep.get("dof"))
    path = os.path.join(out, "solved.json")
    with open(path, "w") as f:
        json.dump({"points": {n: s.get(n) for n in s.pts}, "circles": {n: [s.get(c), s.r(n)] for n, (c, _) in s.circles.items()},
                   "report": rep}, f, indent=1, default=float)
    ok = rep["status"] == "fully_constrained" or (job.get("allow_free") and rep["status"] == "under_constrained")
    outs, checks, metrics = {"solved": path}, {"sketch": {"pass": bool(ok), **{k: rep.get(k) for k in ("status", "dof", "redundant", "culprit", "free")}}}, {"dof": rep.get("dof"), "iterations": rep["iterations"], "residual": rep["residual"]}
    pf = job.get("profile")      # {"outer": [line names], "holes": [circle names], "thickness_mm": t, "min_web_mm": w}: a cut file from the solved sketch
    if pf and rep["status"] != "no_solution":
        import ezdxf
        from ezdxf import units as dxu
        try:
            g = K.profile(s, pf["outer"], pf.get("holes", ()), pf.get("hole_loops", ()))
        except (K.SketchError, KeyError) as e:
            raise BadJob(f"profile: {e}")
        wr = K.web_report(g)
        t = pf.get("thickness_mm")
        wmin = pf.get("min_web_mm", t)     # a web or hole narrower than the sheet is not cuttable reliably (laser and waterjet shop rule of thumb)
        bad = []
        if wmin is not None and wr["min_web_mm"] is not None and wr["min_web_mm"] < wmin:
            bad.append(f"web {wr['min_web_mm']} mm < {wmin}")
        if t is not None and wr["min_hole_dia_mm"] is not None and wr["min_hole_dia_mm"] < t:
            bad.append(f"hole {wr['min_hole_dia_mm']} mm < sheet {t}")
        doc = ezdxf.new("R2010")
        doc.units = dxu.MM
        doc.layers.add("CUT_INNER", color=5), doc.layers.add("CUT_OUTER", color=1)
        msp = doc.modelspace()
        svg = []
        minx, miny, maxx, maxy = g.bounds
        X, Y = (lambda x: x - minx), (lambda y: maxy - y)

        def draw(chain_names, layer):
            """one closed polyline whose bends are true arcs (and an SVG path with A commands): a cutter takes it as one loop, with nothing to join. An outline
            with a free curve in it stays separate LINE, ARC and SPLINE entities"""
            d, loop = [], []
            whole = not any(n in s.splines for n in chain_names)
            for n, rev, a, b in s.chain(chain_names):
                A, B = s.get(a), s.get(b)
                if not d:
                    d.append(f"M{X(A[0]):.3f},{Y(A[1]):.3f}")
                if n in s.arcs:
                    C, r, a0, a1 = s.arc_geom(n)
                    sweep = (a1 - a0) % 360.0
                    loop.append((*A, math.tan(math.radians(sweep) / 4) * (-1 if rev else 1)))
                    if not whole:
                        msp.add_arc(C, r, a0, a1, dxfattribs={"layer": layer})
                    d.append(f"A{r:.3f},{r:.3f} 0 {1 if sweep > 180 else 0} {1 if rev else 0} {X(B[0]):.3f},{Y(B[1]):.3f}")
                elif n in s.splines:
                    c = s.spline_curve(n)
                    msp.add_open_spline(c.c, degree=3, knots=c.t, dxfattribs={"layer": layer})        # the same cubic, as a true SPLINE entity
                    ts = [i / 64 for i in range(1, 65)]
                    pts = [tuple(c(t)) for t in (ts[::-1][1:] + [0.0] if rev else ts)]
                    d += [f"L{X(x):.3f},{Y(y):.3f}" for x, y in pts]
                else:
                    loop.append((*A, 0.0))
                    if not whole:
                        msp.add_line(A, B, dxfattribs={"layer": layer})
                    d.append(f"L{X(B[0]):.3f},{Y(B[1]):.3f}")
            if whole:
                msp.add_lwpolyline(loop, format="xyb", close=True, dxfattribs={"layer": layer})
            svg.append(" ".join(d) + "Z")

        for c in pf.get("holes", ()):
            C, r = s.get(s.circles[c][0]), s.r(c)
            msp.add_circle(C, r, dxfattribs={"layer": "CUT_INNER"})      # an exact circle, not a 96-gon
            svg.append(f"M{X(C[0] - r):.3f},{Y(C[1]):.3f} a{r:.3f},{r:.3f} 0 1 0 {2 * r:.3f},0 a{r:.3f},{r:.3f} 0 1 0 {-2 * r:.3f},0Z")
        for h in pf.get("hole_loops", ()):
            draw(list(h), "CUT_INNER")
        draw(list(pf["outer"]), "CUT_OUTER")
        dxf = os.path.join(out, "profile.dxf")
        doc.saveas(dxf)
        sv = os.path.join(out, "profile.svg")
        with open(sv, "w") as fh:
            fh.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="{maxx - minx:.3f}mm" height="{maxy - miny:.3f}mm" viewBox="0 0 {maxx - minx:.3f} {maxy - miny:.3f}"><path fill="none" stroke="#f00" stroke-width="0.1" d="{" ".join(svg)}"/></svg>\n')
        outs.update(profile_dxf=dxf, profile_svg=sv)
        checks["cuttable"] = {"pass": not bad, "why": bad, **wr}
        metrics.update(area_mm2=round(g.area, 3), perimeter_mm=round(g.length, 3), holes=len(list(g.interiors)))
    return {"outputs": outs, "checks": checks, "metrics": metrics}


from .mold import mold as _mold_verb
def moldcheck(job, out, log, **opts):
    """concrete mold geometry + hold-down + shrinkage-grip check (pour path, leaks, air, draft, undercuts, push-off, bolts, bridge, rods; see moldcheck.py)"""
    from . import moldcheck as M
    return M.run(job, out, log, **opts)


def linkage(job, out, log, **opts):
    """planar linkage kinematics from the constraint solver: sweep the driven angle, solve every pose, report reach, singular poses,
    transmission angle (fails below min_transmission_deg, default 40, Norton) and tracked-point ranges; optional job["fourbar"]=[ground,
    crank, coupler, rocker] adds the Grashof class. job: see linkage.py (points, ground, links, driver, sweep, track, transmission)."""
    from . import linkage as LK
    _keys("linkage", job, {"name", "points", "ground", "links", "rigid", "driver", "sweep", "poses", "track", "transmission", "min_transmission_deg", "full_turn", "fourbar"})
    for k in ("points", "ground", "links", "driver"):
        if k not in job:
            raise BadJob(f"linkage job needs '{k}'")
    res, rows = LK.analyse(job, n=int(job.get("poses", 73)), log=log)
    checks = {"reach": {"pass": res["reachable"] == res["poses"] or not job.get("full_turn", True), "reachable": res["reachable"], "poses": res["poses"],
                        "unreachable_deg": res["unreachable_deg"]},
              "singular": {"pass": not res["singular_deg"], "at_deg": res["singular_deg"]}}
    if "min_transmission_deg" in res:
        lim = float(job.get("min_transmission_deg", 40.0))
        checks["transmission"] = {"pass": res["min_transmission_deg"] >= lim, "min_deg": res["min_transmission_deg"], "limit_deg": lim,
                                  "at_crank_deg": res["min_transmission_at_deg"]}
    if job.get("fourbar"):
        res["grashof"] = LK.classify_fourbar(*job["fourbar"])
    path = os.path.join(out, "linkage.json")
    with open(path, "w") as f:
        json.dump({"summary": res, "poses": rows}, f, default=float)
    return {"outputs": {"linkage": path}, "checks": checks, "metrics": {k: v for k, v in res.items() if k in ("poses", "reachable", "min_transmission_deg")}}


def assembly_mates(job, out, log, **opts):
    """solve 3D assembly mates (mates.py): bodies with features, joints (revolute, prismatic, cylindrical, spherical, planar, rigid) and
    drivers in; solved poses, measured mobility next to the Grubler count, redundant or conflicting mates out. Fails if a mate conflicts,
    or if mobility differs from job["expect_mobility"] when given.
    job: {bodies:{n:{t,rotvec}}, features:[{body,name,kind:point|axis|plane,p,d|n}], ground, mates:[{type, args..}]}"""
    from . import mates as MT
    _keys("assembly_mates", job, {"name", "bodies", "features", "ground", "mates", "expect_mobility", "sweep"})
    a = MT.Assembly()
    try:
        for n, b in job["bodies"].items():
            a.body(n, b.get("t", (0, 0, 0)), b.get("rotvec", (0, 0, 0)))
        for f in job.get("features", []):
            if f["kind"] == "point":
                a.point(f["body"], f["name"], f["p"])
            elif f["kind"] == "axis":
                a.axis(f["body"], f["name"], f["p"], f["d"])
            else:
                a.plane(f["body"], f["name"], f["p"], f["n"])
        a.fix(job["ground"])
        for m in job.get("mates", []):
            m = dict(m)
            fnm = getattr(a, m.pop("type"))
            fnm(**m)
    except (KeyError, AttributeError, TypeError, ValueError) as e:
        raise BadJob(f"assembly_mates: {e!r}")
    rep = a.solve()
    log("mates", status=rep["status"], mobility=rep.get("mobility"))
    sweep_rows, sw = None, job.get("sweep")
    if sw:   # {driver (an angle_about mate name), values [deg], measures:[{name,kind:angle|slide,b1,a1,b2,a2}], limits:[{measure,lo,hi}]}
        ms = {m["name"]: (a.rel_angle if m["kind"] == "angle" else a.rel_slide)(m["b1"], m["a1"], m["b2"], m["a2"]) for m in sw.get("measures", [])}
        for lm in sw.get("limits", []):
            a.limit(lm["measure"], ms[lm["measure"]], lm["lo"], lm["hi"])
        sweep_rows = a.sweep(sw["driver"], sw["values"], ms)
    path = os.path.join(out, "assembly.json")
    with open(path, "w") as f:
        json.dump({"report": rep, "poses": {b: a.pose(b) for b in a.bodies}, "sweep": sweep_rows}, f, default=float)
    ok = rep["status"] != "no_solution" and ("expect_mobility" not in job or rep.get("mobility") == job["expect_mobility"])
    sweep_ok = sweep_rows is None or all(r["ok"] and not r.get("violations") for r in sweep_rows)
    return {"outputs": {"assembly": path}, "checks": {"sweep": {"pass": sweep_ok, "poses": len(sweep_rows or []), "violations": sorted({v for r in sweep_rows or [] for v in r.get("violations", [])}),
            "unreachable": [r["value"] for r in sweep_rows or [] if not r["ok"]]}, "mates": {"pass": bool(ok), "status": rep["status"], "mobility": rep.get("mobility"), "grubler": rep.get("grubler"),
            "over_constrained_by_geometry": rep.get("over_constrained_by_geometry"), "culprit": rep.get("culprit"), "redundant": rep.get("redundant")}},
            "metrics": {"bodies": rep["bodies"], "mobility": rep.get("mobility")}}


def part_from_sketch(job, out, log, **opts):
    """constrained sketch to a solid: solve the sketch (must be fully constrained), extrude its outer chain, cut the circle holes as exact
    cylinders, optionally fillet the vertical edges, write STEP + STL. Checks: valid solid; volume = outline area x depth - hole area x depth
    (closed form, 0.1 %); fully constrained. job: the sketch job plus {"part": {"outer": [lines], "holes": [circles], "depth": mm,
    "fillet_mm": r (optional), "name": "x"}}"""
    from . import constraints as K
    _keys("part_from_sketch", job, SKETCH_KEYS)
    try:
        s = K.from_job(job, opts.get("params"))
        pt = job["part"]
        outer, holes, depth = pt["outer"], pt.get("holes", []), float(pt["depth"])
    except (K.SketchError, KeyError) as e:
        raise BadJob(f"part_from_sketch: {e!r}")
    rep = s.solve()
    name = pt.get("name", "part")
    checks = {"sketch": {"pass": rep["status"] == "fully_constrained", "status": rep["status"], "dof": rep.get("dof"), "culprit": rep.get("culprit"), "free": rep.get("free")}}
    if rep["status"] == "no_solution":
        return {"outputs": {}, "checks": checks, "metrics": {}}
    from build123d import Plane, Pos, Cylinder, Polygon as BPoly, extrude, fillet, Axis, export_step
    from ._occ import write_stl
    from shapely.geometry import Polygon as SPoly
    pts = s.loop(outer)
    solid = extrude(BPoly(*pts, align=None), amount=depth)
    area = SPoly(pts).area
    for c in holes:
        (cx, cy), r = s.get(s.circles[c][0]), s.r(c)
        solid = solid - Pos(cx, cy, depth / 2) * Cylinder(r, depth * 2 + 2)
        area -= math.pi * r * r
    if pt.get("fillet_mm"):
        solid = fillet(solid.edges().filter_by(Axis.Z), float(pt["fillet_mm"]))
    want = area * depth
    vol = solid.volume
    tol = 1e-3 if not pt.get("fillet_mm") else 0.05     # a fillet removes a little material, so the closed form is only a bound there
    checks["volume"] = {"pass": abs(vol - want) <= tol * want and (vol <= want * (1 + 1e-6)), "volume_mm3": round(vol, 3), "expected_mm3": round(want, 3)}
    checks["valid"] = {"pass": bool(solid.is_valid)}
    step, stl = os.path.join(out, f"{name}.step"), os.path.join(out, f"{name}.stl")
    export_step(solid, step)
    checks["mesh"] = {"pass": bool(write_stl(solid, stl).is_watertight), "rule": "the STL is closed: every edge is shared by two triangles"}
    outputs = {"step": step, "stl": stl}
    _stated(job, step, out, outputs, checks)
    return {"outputs": outputs, "checks": checks, "metrics": {"volume_mm3": round(vol, 3), "bbox_mm": [round(v, 3) for v in (solid.bounding_box().size.X, solid.bounding_box().size.Y, solid.bounding_box().size.Z)]}}


def feature_tree(job, out, log, **opts):
    """parametric feature history (phlasma.cad.features): sketches, extrudes, cuts, fillets, patterns, built in order from named
    parameters, every reference by name. Arc outlines, tilted sketch planes, draft, revolve, loft, fillets and chamfers on named edges: features_ext.py.
    Shell, draft on faces, sweep, smooth loft, fillet_rest (every edge not named), pattern_group and mirror: model_ext.py. Checks: every sketch fully constrained, every add adds material and every cut removes some,
    closed-form volume on extrudes, one valid solid at the end, and the written STEP read back: valid, closed, every face of it meshing (if not, `solid.broken_by` names the feature that broke it). With job["table"] (rows of parameter overrides) the whole history is
    rebuilt per row and every row must succeed. Writes STEP, STL and history.json. With job["requirements"] (the drawing's dimensions, see
    part_check) each one is measured on the written STEP and an unmet one fails the run; without them nothing says the part is the one asked for."""
    from . import features as FT
    if "features" not in job:
        raise BadJob("feature_tree: job needs a 'features' list")
    odd = sorted(k for k in job if not k.startswith("_") and k not in ("name", "params", "features", "table", "requirements", "units", "note", "description"))
    if odd or job.get("units", "mm") != "mm":
        raise BadJob(f"feature_tree: unknown keys {odd}" if odd else f"feature_tree: lengths are mm, and units {job['units']!r} would be ignored: convert the job")
    res = FT.build(job, opts.get("params"))
    hist_path = os.path.join(out, "history.json")
    with open(hist_path, "w") as f:
        json.dump({"params": res["params"], "ok": res["ok"], "error": res["error"], "history": res["history"]}, f, indent=1, default=float)
    outputs = {"history": hist_path}
    checks = {"history": {"pass": res["ok"], "error": res["error"], "features": len(res["history"])}}
    metrics = {}
    if res["ok"]:
        from ._occ import write_stl
        name = job.get("name", "part")
        step, stl = os.path.join(out, f"{name}.step"), os.path.join(out, f"{name}.stl")
        from . import kernel_ext as KX
        back, bad, _ = KX.written(res["solid"], step)          # the file is what others get, so the file is what is judged
        checks["solid"] = {"pass": not bad, "faults": bad[:10], "rule": "the STEP file read back is a valid closed solid, and every face of it is valid by itself and takes a mesh, coarse and fine"}
        if bad:
            checks["solid"]["broken_by"], checks["solid"]["first_fault"] = KX.first_broken(res["states"])
        checks["mesh"] = {"pass": bool(write_stl(back, stl).is_watertight), "rule": "the STL is closed: every edge is shared by two triangles"}
        outputs.update(step=step, stl=stl)
        _stated(job, step, out, outputs, checks)
        bb = res["solid"].bounding_box().size
        metrics = {"volume_mm3": round(res["solid"].volume, 3), "bbox_mm": [round(bb.X, 3), round(bb.Y, 3), round(bb.Z, 3)]}
    if job.get("table"):
        rows = FT.rebuild(job, job["table"])
        tp = os.path.join(out, "table.json")
        with open(tp, "w") as f:
            json.dump(rows, f, indent=1, default=float)
        outputs["table"] = tp
        bad = [i for i, r in enumerate(rows) if not r["ok"]]
        checks["table"] = {"pass": not bad, "bad_rows": bad, "rows": len(rows)}
    return {"outputs": outputs, "checks": checks, "metrics": metrics, "not_checked": res.get("not_checked", [])}


def sketch_table(job, out, log, **opts):
    """design table: solve the same constrained sketch for every row of job["table"] (each row overrides named params) and report, per row,
    whether it solves, its dof, and, from job["profile"], the part area, thinnest web and any geometry error (a hole outside the outline, a self-crossing outline). Fails on any infeasible or under-constrained
    row, so a dimension set that cannot exist is caught before CAD. job: the sketch job plus {"table": [{"w": 80, "h": 40}, ...]}"""
    from . import constraints as K
    rows = []
    try:
        for r in job["table"]:
            s = K.from_job(job, r)
            rep = s.solve()
            row = {"params": r, "status": rep["status"], "dof": rep.get("dof"), "culprit": rep.get("culprit")}
            outer = (job.get("profile") or {}).get("outer")
            if outer and rep["status"] != "no_solution":
                try:     # the dimensions must also make a real part: simple outline, every hole inside it
                    g = K.profile(s, outer, job["profile"].get("holes", ()), job["profile"].get("hole_loops", ()))
                    row["area_mm2"] = round(g.area, 4)
                    wr = K.web_report(g)
                    row["min_web_mm"] = wr["min_web_mm"]
                except K.SketchError as e:
                    row["geometry_error"] = str(e)
            rows.append(row)
    except (K.SketchError, KeyError) as e:
        raise BadJob(f"sketch_table: {e!r}")
    path = os.path.join(out, "table.json")
    with open(path, "w") as f:
        json.dump(rows, f, indent=1, default=float)
    bad = [i for i, r in enumerate(rows) if r["status"] != "fully_constrained" or r.get("geometry_error")]
    return {"outputs": {"table": path}, "checks": {"table": {"pass": not bad, "bad_rows": bad, "rows": len(rows)}}, "metrics": {"rows": len(rows)}}


def mech_mates(job, out, log, **opts):
    """cross-check a Mech model with the mate solver (mates.py): measured mobility of the mate model equals the number of its non-fixed
    joints, and sweeping every driven joint through its range puts every part where Mech.pose says (position and orientation).
    Catches a joint whose origin or axis is not what the model claims. Does not check mimic couplings (a Geneva, a gear): both models
    take those from the same function. job: {"model": "x.py", "set": {...}, "n": 37, "tolerance_mm": 0.01, "tolerance_deg": 0.01,
    "step_at": [{"joint": value, ...}, ...] (also write a STEP assembly per pose, parts placed by the mate solver),
    "sweep": false (skip the pose sweep: loads only), "mobility": false (skip the slow measured-mobility check),
    "loads": [{"part", "point": [x,y,z in part frame, mm] | "world_point" (+ "at": q), "force": [N] | "gravity_kg" | "self_weight": true}], "at": {joints}, "load_sweep": {"joint", "from", "to", "n", "at"},
    "dynamics": {"joint", "profile": {"from","to","accel","vmax"}, "friction": {"coulomb","viscous"}, "friction_model": {"bearings": [{"load_n","bore_mm","mu"}], "worm": {"lead_deg","mu"}} (phlasma/cad/friction.py, sources named there), "at": {joints}, "ratio": 40, "efficiency": 0.6, "parts": [names whose proxy mass counts; [] none], "lumped": [{"part","mass_kg","world_point","at","rg_mm"}]}: the effort that joint needs to
    follow a trapezoid move with part inertia (mesh x density), the loads and friction (check `drive_dynamics`: peak vs ratings x margin; motor_side_nm = peak / (ratio x efficiency)),
    "ratings": {"joint": N*m or N}, "margin": 1.5 (the holding torque or force each driven joint needs, by virtual work; fails where rating < margin x peak)}"""
    from . import mates as MT
    m = _load_mech(job, opts.get("set"))
    mob = MT.mobility_of_mech(m) if job.get("mobility", True) else {"ok": True, "measured": None, "expected": None, "status": "skipped"}
    sw = MT.limit_sweep(m, n=int(job.get("n", 37))) if job.get("sweep", True) else {}
    tol_mm, tol_deg = float(job.get("tolerance_mm", 0.01)), float(job.get("tolerance_deg", 0.01))
    bad = {k: v for k, v in sw.items() if v["reachable"] < v["poses"] or v["worst_position_mm"] > tol_mm or v["worst_orientation_deg"] > tol_deg}
    path = os.path.join(out, "mech_mates.json")
    load_rows, load_check = [], None
    if job.get("loads"):         # holding torque or force each driven joint must supply for these loads, from virtual work on the mate model
        ls = job.get("load_sweep") or {}
        rate = job.get("ratings", {})          # joint -> N*m (revolute) or N (prismatic) the actuator can hold
        margin = float(job.get("margin", 1.5))
        if ls:
            vals = np.linspace(float(ls["from"]), float(ls["to"]), int(ls.get("n", 13)))
            load_rows = MT.torque_sweep(m, ls["joint"], vals, job["loads"], ls.get("at"))
        else:
            load_rows = [{"value": None, "loads": MT.driver_loads(m, job.get("at"), job["loads"])}]
        peak = {}
        for r in load_rows:
            for jn, val in (r["loads"] or {}).items():
                if val is not None:
                    peak[jn] = max(peak.get(jn, 0.0), abs(val))
        short = {jn: {"peak": round(pk, 4), "rating": rate[jn], "margin": round(rate[jn] / pk, 2) if pk > 0 else None}
                 for jn, pk in peak.items() if jn in rate and pk * margin > rate[jn]}
        unreached = [r["value"] for r in load_rows if r["loads"] is None]
        load_check = {"pass": not short and not unreached, "peak": {k: round(x, 4) for k, x in peak.items()}, "required_margin": margin,
                      "short": short, "unreachable_poses": unreached}
    dyn_rows, dyn_check = None, None
    if job.get("dynamics"):
        dy = job["dynamics"]
        fr, fsrc = dy.get("friction"), []
        if dy.get("friction_model"):
            from .friction import friction_from_model
            fm = friction_from_model(dy["friction_model"], fr)
            fr, fsrc = {"coulomb": fm["coulomb"], "viscous": fm["viscous"]}, fm["sources"]
            if fm["efficiency"]:
                dy = {**dy, "efficiency": fm["efficiency"]}
        dyn_rows = MT.drive_effort(m, dy["joint"], dy["profile"], job.get("loads", []), fr, dy.get("at"), parts=dy.get("parts"), lumped=dy.get("lumped"))
        pk = dyn_rows["peak_tau"]
        rt = job.get("ratings", {}).get(dy["joint"])
        mg = float(job.get("margin", 1.5))
        dyn_check = {"pass": bool(pk is not None and (rt is None or pk * mg <= rt)), "joint": dy["joint"], "peak": round(pk, 4) if pk is not None else None,
                     "peak_phase": dyn_rows["peak_phase"], "rating": rt, "required_margin": mg, "duration_s": round(dyn_rows["duration_s"], 3),
                     "margin": round(rt / pk, 2) if rt and pk else None, "friction_sources": fsrc}
        if pk is not None and dy.get("ratio"):
            dyn_check["motor_side_nm"] = round(pk / (float(dy["ratio"]) * float(dy.get("efficiency", 1.0))), 4)
    steps = []
    if job.get("step_at"):       # STEP assemblies with every part placed by the mate solver at these joint values
        steps = MT.export_step_at(m, job["step_at"], out)
    with open(path, "w") as f:
        json.dump({"mobility": mob, "sweep": sw, "step_at": steps, "loads": load_rows, "dynamics": dyn_rows}, f, indent=1, default=float)
    return {"outputs": {"report": path, **{f"step_{i}": r["path"] for i, r in enumerate(steps) if r["path"]}}, "not_checked": [{"check": k, "why": f"the job says {f}: false"} for k, f in (("mobility", "mobility"), ("pose_agreement", "sweep")) if not job.get(f, True)],
            "checks": {     # a check the job turned off is left out, not reported as passed
            **({"mobility": {"pass": bool(mob["ok"]), **{k: mob[k] for k in ("measured", "expected", "status")}}} if job.get("mobility", True) else {}),
            **({"pose_agreement": {"pass": not bad, "bad_joints": sorted(bad), "tolerance_mm": tol_mm, "tolerance_deg": tol_deg}} if job.get("sweep", True) else {}),
            **({"step_poses": {"pass": all(r["path"] for r in steps), "poses": len(steps)}} if steps else {}),
            **({"holding_load": load_check} if load_check else {}),
            **({"drive_dynamics": dyn_check} if dyn_check else {})},
            "metrics": {"joints_swept": len(sw), "worst_position_mm": max((v["worst_position_mm"] for v in sw.values()), default=0.0),
                        "worst_orientation_deg": max((v["worst_orientation_deg"] for v in sw.values()), default=0.0)}}


sketch.SCHEMA = {"type": "object", "properties": {
    "points": {"type": "object", "description": "name -> [x, y]", "additionalProperties": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}},
    "lines": {"type": "object", "description": "name -> [point, point]"},
    "circles": {"type": "object", "description": "name -> [centre point, radius]"},
    "splines": {"type": "object", "description": "name -> [fit point, ...] (3 or more) or {points, bc: natural|not-a-knot}: cubic through them; its ends are the first and last point; constraints tangent_line_spline, spline_curvature, g2_spline_arc, g2_spline_spline (not-a-knot leaves end curvature free)"},
    "arcs": {"type": "object", "description": "name -> [centre point, start point, end point], counter-clockwise from start to end; constraints radius, equal_radius, concentric, tangent_line_arc (at start|end), arc_angle"},
    "constraints": {"type": "array", "items": {"type": "object", "required": ["type"], "properties": {"type": {"type": "string", "enum": [
        "fix", "coincident", "horizontal", "vertical", "distance", "length", "equal_length", "parallel", "perpendicular", "angle",
        "point_on_line", "midpoint", "radius", "equal_radius", "concentric", "point_on_circle", "tangent_line_circle", "tangent_circles", "symmetric", "tangent_line_arc", "arc_angle", "tangent_line_spline", "spline_curvature", "g2_spline_arc", "g2_spline_spline"]}}}},
    "allow_free": {"type": "boolean", "description": "accept an under-constrained sketch"},
    "profile": {"type": "object", "description": "write profile.dxf/svg from the solved sketch: outer (closed chain of line names), holes (circle names), thickness_mm, min_web_mm"}}}
def design(job, out, log, **opts):
    """multi-part parametric design (phlasma.cad.design): parts from feature histories, joints whose origins are expressions of the parameters
    and of the built parts' bounding boxes, solved by the mate model. job["set"] (rows of parameter overrides) rebuilds everything per row and
    reports how each measured point moved; every joint with "limits" is swept through them and the parts may not meet; a dimension in one part is followed through the mates to the next. job["tolerance"]:
    {"tol": {param: +-t}, "n": 200, "dist": "normal"|"uniform", "limit": {measure name: +-max change}} adds a worst-case / RSS / Monte Carlo
    stack-up (phlasma.cad.tolerance) on the solved design and checks `stack_within_limit` against the worst case."""
    from . import design as DS, tolerance as TL
    if "parts" not in job:
        raise BadJob("design: job needs 'parts'")
    odd = sorted(k for k in job if k not in DS.KEYS and not k.startswith("_"))
    if odd:
        raise BadJob(f"design: unknown keys {odd}; known: {sorted(DS.KEYS)}")
    try:
        nominal = DS.measure(job)
        clash = [{"params": {}, "why": w} for w in DS.clashes(job)]
        hit, unseen = DS.travel(job)
        swept = [{"params": {}, "why": w} for w in hit]
    except DS.DesignError as e:
        return {"outputs": {}, "checks": {"build": {"pass": False, "error": str(e)}}, "metrics": {}}
    rows = []
    for r in job.get("set", []):
        try:
            m = DS.measure(job, r)
            clash += [{"params": r, "why": w} for w in DS.clashes(job, r)]
            hit, more = DS.travel(job, r)
            swept += [{"params": r, "why": w} for w in hit]
            unseen += [w for w in more if w not in unseen]
            rows.append({"params": r, "ok": True, "moved_mm": {k: [round(a - b, 6) for a, b in zip(m[k], nominal[k])] for k in nominal}})
        except DS.DesignError as e:
            rows.append({"params": r, "ok": False, "error": str(e)})
    res = {"nominal": nominal, "rows": rows}
    checks = {"build": {"pass": True}, "rows": {"pass": all(r["ok"] for r in rows), "failed": [r["params"] for r in rows if not r["ok"]]},
              "pose": {"pass": not clash, "problems": clash},
              "travel": {"pass": not swept, "rule": "every joint with limits goes through its whole range, one at a time, and no two parts meet", "problems": swept, **({"not_checked": unseen} if unseen else {})}}
    tl = job.get("tolerance")
    if tl:
        base = {**job.get("params", {})}
        nom = {k: float(base[k]) for k in tl["tol"]}
        outs = job.get("measure", [])

        def fn(p):
            m = DS.measure(job, p)
            return {f"{k}_{ax}": m[k][i] for k in m for i, ax in enumerate("xyz")}
        stack = TL.stack(fn, nom, {k: float(v) for k, v in tl["tol"].items()}, n=int(tl.get("n", 200)), dist=tl.get("dist", "normal"))
        res["tolerance"] = stack
        lim = tl.get("limit", {})
        over = {k: {"worst_case": round(stack[k]["worst_case"], 6), "limit": v} for k, v in lim.items() if stack[k]["worst_case"] > v}
        checks["stack_within_limit"] = {"pass": not over, "over": over, "limits": lim}
    path = os.path.join(out, "design.json")
    with open(path, "w") as f:
        json.dump(res, f, indent=1, default=float)
    return {"outputs": {"report": path}, "checks": checks, "metrics": {"rows": len(rows)}}


from .verify import verify as _verify
from .explain import explain as _explain
from .optimize import optimize as _optimize, free_search as _free_search
from .clamp import clamp as _clamp
from .screw_jack import screw_jack as _screw_jack
from .spur_gear import spur_gear as _spur_gear
from .spring import spring as _spring
from .shaft_key import shaft_key as _shaft_key
from .pour_plan import pour_plan as _pour_plan
from .pressure_vessel import pressure_vessel as _pressure_vessel
from .shaft_bearing import shaft_bearing as _shaft_bearing
from .stage import stage as _stage
from .honing_guide import honing_guide as _honing_guide
from .flat_guide import flat_guide as _flat_guide
from .fold import verb as _fold
from .what_if import what_if as _what_if
from .lasercut import cut_nest as _cut_nest
from .step_mates import infer_verb as _infer_verb  # noqa: E402

def _lazy(mod, fn, doc):
    def run(job, out, log, **opts):
        import importlib
        return getattr(importlib.import_module("phlasma.cad." + mod), fn)(job, out, log, **opts)
    run.__doc__ = doc
    run.__name__ = fn
    return run


_topopt = _lazy("topopt", "topopt", "density topology optimisation: min compliance under a volume limit, 2D quads / 3D hexes, filter + Heaviside projection, OC or MMA (phlasma.cad.topopt)")
_optimize2 = _lazy('optimize2', 'optimize2', '`phlasma cad optimize2 study.json`: the study format of optimize_free (manifest with a "design", "free", "margin_floor", "seed", "max_evaluations", "clash_in_loop",\n"clash_n") plus "method" (de | cmaes | bo | nsga2 | random | auto, or tpe / optuna_gp / optuna_cmaes / optuna_nsga2 / pycma when installed), "objectives" (default ["mass"];\n["mass", "min_margin"] gives a Pareto front of mass against the worst margin ratio), "n_jobs" (process pool, default 1) and "options" (backend settings).\n"free" may give an integer ({"low", "high", "int": true}), a stepped value ({"low", "high", "step"}) or a categorical ({"choices": [...]}) as well as optimize_free\'s [lo, hi].')
_cam = _lazy('cam', 'cam', 'verb: {"part": "demo_bracket" | {"polygon", "holes"} | {"dxf"}, "pocket", "holes", "tools", "ops": [drill | adaptive | pocket_offset | profile], "material", "machine"} -> G-code, simulation report, height preview (simulation only)')
_pour_fill = _lazy('pour_fill', 'pour_fill', 'phlasma cad pour_fill: shortest-path (eikonal) Bingham fill of the real mold cavity for each feed plan, with sealed-air and pause checks. Simulation only, nothing poured.')
_mold_fea = _lazy('mold_fea', 'mold_fea', 'phlasma cad mold_fea: voxel FEA of each mold piece on its real shape under the pour (stress, deflection), same limits as `mold`. Simulation only, nothing poured.')
_pour_flow = _lazy('rheology', 'pour_flow', 'phlasma cad pour_flow: rheology from slump-cone tests, thin-gap filling and thixotropic form-pressure margin for a pour. Simulation only, nothing poured.')
_solid_modal = _lazy('solid_modal', 'solid_modal', 'phlasma cad solid_modal: natural frequencies of a STEP/STL part (quadratic tets, two meshes) against the frequencies that excite it. Simulation only, nothing built.')
_solid_bolted = _lazy('solid_bolted_fe', 'solid_bolted', 'phlasma cad solid_bolted: bolted joints with preload between solid parts (mortar contact, two meshes, smallest and largest preload). Simulation only, nothing built.')
_solid_buckling = _lazy('solid_buckling', 'solid_buckling', 'phlasma cad solid_buckling: linear buckling load factor of a STEP/STL part (quadratic tets, two meshes). Simulation only, nothing built.')
_solid_contact = _lazy('solid_contact', 'solid_contact', 'phlasma cad solid_contact: contact between solid parts (quadratic tets, two meshes). Simulation only, nothing built.')
_solid_fatigue = _lazy('solid_fatigue', 'solid_fatigue', 'phlasma cad solid_fatigue: fatigue of a STEP/STL part under repeated load (critical plane, sourced S-N data, rainflow, Miner; quadratic tets, two meshes). Simulation only, nothing built.')
_solid_plastic = _lazy('solid_plastic', 'solid_plastic', 'phlasma cad solid_plastic: collapse load, plastic strain and permanent set of a STEP/STL part (von Mises, quadratic tets, two meshes). Simulation only, nothing built.')

from .solid_fea import solid_fea as _solid_fea  # noqa: E402
_cam3d = _lazy('cam3d', 'cam3d', 'mesh or STEP, stock, tools and ops (rough | finish | raster | waterline | rest | pencil | drill), one or two setups -> machine code for one of 12 controllers, replayed by material removal; fails on gouges, collisions or stock left over the limit (simulation only, nothing run on a machine)')
_cam3d_auto = _lazy('cam3d_auto', 'cam3d_auto', 'mesh or STEP alone -> setups, tools and ops chosen by reach, machine code, and the plan as a cam3d job; replayed, judged and repaired. Result: pass, impossible (each feature that no cutter of the crib gets at, with the size or reach it needs) or fail; only pass is ok (simulation only, nothing run on a machine)')
_howto = _lazy('howto', 'howto', 'a finished part (a `cad make` folder, or a STEP and its material) -> how to make it: laser files for a flat or bent sheet part, a 3-axis program that passed its own replay, a print file, or a refusal that names the spots no cutter reaches (simulation only, nothing made)')
_turn = _lazy('turn', 'turn', 'verb: a round part (STEP, material, threads) -> lathe programs for both ends, judged by replaying their own text against the part, or a refusal that names the place no tool reaches (simulation only, nothing turned)')
_laser_p3 = _lazy('laser_p3', 'laser_p3', 'parts -> true-scale SVG and DXF cut files for an xTool P3 (kerf, score and engrave layers, nesting, cut order, fit coupon), judged by re-reading the written files (simulation only, nothing cut)')

from ..request.run import make as _make  # noqa: E402 - run.py imports the other stages and the CAD kernel only when it runs
from .part_check import part_check as _part_check  # noqa: E402
from .read_sheet import read_sheet as _read_sheet  # noqa: E402
from .overlay_sheet import overlay_sheet as _overlay_sheet  # noqa: E402
from .reconcile import reconcile as _reconcile  # noqa: E402
from .step_edit import step_edit as _step_edit  # noqa: E402

# One verb per line, in alphabetical order, so branches that add verbs merge without conflicts. Put yours in its alphabetical place, not at the end.
VERBS = {
    "assembly_mates": assembly_mates,
    "build": build,
    "buildable": buildable,
    "calibrate": calibrate,
    "cam": _cam,
    "cam3d": _cam3d,
    "cam3d_auto": _cam3d_auto,
    "check": check,
    "check_mesh": check_mesh,
    "clamp": _clamp,
    "cut_nest": _cut_nest,
    "design": design,
    "drawing": drawing,
    "evidence": evidence,
    "explain": _explain,
    "feature_tree": feature_tree,
    "flat_guide": _flat_guide,
    "fold": _fold,
    "honing_guide": _honing_guide,
    "howto": _howto,
    "turn": _turn,
    "judge": judge,
    "laser_p3": _laser_p3,
    "linkage": linkage,
    "make": _make,
    "mech": mech,
    "mech_mates": mech_mates,
    "mold": _mold_verb,
    "mold_fea": _mold_fea,
    "moldcheck": moldcheck,
    "nx_check": nx_check,
    "nx_export": nx_export,
    "nx_import": nx_import,
    "optimize": _optimize,
    "optimize2": _optimize2,
    "optimize_free": _free_search,
    "part_check": _part_check,
    "part_from_sketch": part_from_sketch,
    "pour_fill": _pour_fill,
    "pour_flow": _pour_flow,
    "pour_plan": _pour_plan,
    "pressure_vessel": _pressure_vessel,
    "read_sheet": _read_sheet,
    "reconcile": _reconcile,
    "overlay_sheet": _overlay_sheet,
    "remesh": remesh,
    "render_mech": render_mech,
    "schema": schema,
    "screw_jack": _screw_jack,
    "shaft_bearing": _shaft_bearing,
    "shaft_key": _shaft_key,
    "sheetmetal": sheetmetal,
    "sketch": sketch,
    "sketch_table": sketch_table,
    "solid_bolted": _solid_bolted,
    "solid_buckling": _solid_buckling,
    "solid_contact": _solid_contact,
    "solid_fatigue": _solid_fatigue,
    "solid_fea": _solid_fea,
    "solid_modal": _solid_modal,
    "solid_plastic": _solid_plastic,
    "spring": _spring,
    "spur_gear": _spur_gear,
    "stage": _stage,
    "step_edit": _step_edit,
    "step_mates": _infer_verb,
    "topopt": _topopt,
    "vehicle": vehicle,
    "verify": _verify,
    "what_if": _what_if,
}
if assemble:
    VERBS.update(assemble=assemble, render_assembly=render_assembly)
