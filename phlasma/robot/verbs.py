"""phlasma robot <verb>: interview, make, rejudge, parts. See __init__ for what each does."""
import copy
import csv
import hashlib
import json
import os
import shutil
import time

from ..core.jobs import BadJob
from . import arm as Am, benchmarks as Bm, bom as Bom, cad as Cad, control as Ctl, gantry as Gt, guide as Gd, interview as Iv, judge as Jd, parts as P, rover as Rv, sim as Sim


class Gantry:
    """the gantry family: each step is a function the make pipeline calls; a new family supplies the same set."""
    name = "gantry"
    design = staticmethod(Gt.design)
    cad = staticmethod(Cad.build)
    sim = staticmethod(Sim.run)
    bom = staticmethod(Bom.build)
    judge = staticmethod(Jd.judge)
    energy = staticmethod(Gt.pick_energy)
    control = staticmethod(Ctl.write)
    motion_fail = ("sim_", "motor_margin")

    @staticmethod
    def loads(design, sim, spec, lib):
        return loads_from(design, sim, spec, lib)

    @staticmethod
    def guide(design, spec, info, bom, cfg, sim, out, imgs):
        return Gd.write(design, spec, info, bom, cfg, sim, out, imgs)

    @staticmethod
    def parts_used(design, lib, energy):
        used = {}
        for k, v in design["pick"].items():
            if k == "motors":
                used.update({m["id"]: m for m in v.values()})
            else:
                used[v["id"]] = v
        for k in ("board", "psu"):
            used[design["electronics"][k]["id"]] = design["electronics"][k]
        if design.get("water"):
            used[design["water"]["part"]["id"]] = design["water"]["part"]
        return used

    @staticmethod
    def ids(design):
        pk = design["pick"]
        return {**{k: pk[k]["id"] for k in ("beam", "leg", "wheel", "rail", "belt_x", "belt_y", "screw")}, **{f"motor_{a}": m["id"] for a, m in pk["motors"].items()}}


class Rover:
    name = "rover"
    design = staticmethod(Rv.design)
    cad = staticmethod(Rv.build_cad)
    sim = staticmethod(Rv.run_sim)
    bom = staticmethod(Rv.bom_build)
    judge = staticmethod(Rv.judge_rows)
    energy = staticmethod(Rv.energy_for)
    control = staticmethod(Rv.control_write)
    loads = staticmethod(Rv.loads_from)
    motion_fail = ("sim_",)

    @staticmethod
    def guide(design, spec, info, bom, cfg, sim, out, imgs):
        stats = f"Carries {spec['payload_kg']:g} kg up {spec['slope_pct']:g} % slopes on {spec['soil']} soil at {spec['speed_ms']:g} m/s, estimated parts cost ${bom['total_usd_range'][0]} to ${bom['total_usd_range'][1]}."
        return Gd.write_with(Rv.guide_steps(design, spec, info, bom, cfg, sim), f"{spec['task']} rover, {spec['payload_kg']:g} kg", spec, stats, out, imgs)

    @staticmethod
    def parts_used(design, lib, energy):
        pk = design["pick"]
        used = {v["id"]: v for v in pk.values()}
        used[design["electronics"]["board"]["id"]] = design["electronics"]["board"]
        return used

    @staticmethod
    def ids(design):
        return {k: v["id"] for k, v in design["pick"].items()}


class Arm:
    name = "arm"
    design = staticmethod(Am.design)
    cad = staticmethod(Am.build_cad)
    sim = staticmethod(Am.run_sim)
    bom = staticmethod(Am.bom_build)
    judge = staticmethod(Am.judge_rows)
    energy = staticmethod(Am.energy_for)
    control = staticmethod(Am.control_write)
    loads = staticmethod(Am.loads_from)
    motion_fail = ("sim_", "shoulder_peak", "elbow_peak", "yaw_peak")

    @staticmethod
    def guide(design, spec, info, bom, cfg, sim, out, imgs):
        d = design["derived"]
        stats = f"Picks and places {d['payload']:g} kg within {d['R']:g} m of its base, one cycle in {sim['duration_s']:.1f} s, positioning to {d['positioning_mm']:g} mm, estimated parts cost ${bom['total_usd_range'][0]} to ${bom['total_usd_range'][1]}."
        return Gd.write_with(Am.guide_steps(design, spec, info, bom, cfg, sim), f"pick-and-place arm, {d['payload']:g} kg at {d['R']:g} m", spec, stats, out, imgs)

    @staticmethod
    def parts_used(design, lib, energy):
        used = {v["id"]: v for v in design["pick"].values()}
        if energy.get("psu"):
            used[energy["psu"]["id"]] = energy["psu"]
        return used

    @staticmethod
    def ids(design):
        return {k: v["id"] for k, v in design["pick"].items()}


FAMILIES = {"gantry": Gantry, "rover": Rover, "arm": Arm}


def _lib(job):
    extra = [p if os.path.isabs(p) else os.path.join(job.get("_dir", "."), p) for p in job.get("parts", [])]
    extra += [p for p in os.environ.get("PHLASMA_PARTS", "").split(os.pathsep) if p]
    return P.library(extra)


def _spec(job):
    if job.get("spec"):
        sp = copy.deepcopy(job["spec"])
        return Iv.complete({"spec": sp, "understood": [], "assumptions": [], "questions": []})
    if job.get("problem"):
        return Iv.interview(job["problem"], job.get("overrides"))
    raise BadJob("job needs 'problem' (plain words) or 'spec' (see `phlasma robot interview --schema`)")


def interview(job, out, log, **opts):
    """plain words -> spec, the assumptions made, and the few questions whose answers would change the design.
    job: {"problem": "..."}  (or no job and --set problem=...)  [--set schema=true prints the spec schema]"""
    if job.get("schema"):
        json.dump(Iv.SPEC, open(os.path.join(out, "spec_schema.json"), "w"), indent=1)
        return {"outputs": {"schema": os.path.join(out, "spec_schema.json")}}
    r = _spec(job)
    f = os.path.join(out, "interview.json")
    json.dump(r, open(f, "w"), indent=1)
    for q in r["questions"]:
        log("question", msg=q)
    return {"outputs": {"interview": f}, "metrics": {"understood": r["understood"], "assumed": len(r["assumptions"]), "questions": r["questions"]}}


def _plain(x):
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items() if not k.startswith("_")}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if hasattr(x, "item"):
        return x.item()
    return x


def loads_from(design, sim, spec, lib):
    pk = design["pick"]
    p_motor = sum(0.5 * m["perf"]["voltage_v"] * m["perf"]["rated_current_a"] * (2 if a == "X" else 1) for a, m in pk["motors"].items())
    pump_w = design["water"]["water_w"] if design.get("water") else 0.0
    board_w = design["electronics"]["board"]["perf"].get("idle_w", 2.0)
    e_run = (p_motor * sim["duration_s"] + pump_w * sim["work_s"]) / 3600.0
    e_day = e_run + board_w * 24.0 + 1.0
    p_peak = design["electronics"]["p_peak_w"]
    return {"e_run_wh": e_run, "e_day_wh": e_day, "p_peak_w": p_peak, "board_idle_w": board_w, "motors_w_energised": p_motor, "pump_w": pump_w}


def make(job, out, log, **opts):
    """problem (or spec) -> judged design -> CAD -> bought-parts BOM -> assembly guide -> control software -> sealed evidence record.
    job: {"problem": "plain words" | "spec": {...}, "parts": ["extra parts file or folder", ...], "revision": "r1", "signer": "name", "n_revise": 3}"""
    from phlasma.cad import export, preview
    from phlasma.cad.evidence import build as ev_build
    from phlasma.cad import judge as CJ
    from ..assure import verbs as Av
    from ..core.jobs import run_verb
    t0 = time.time()
    lib = _lib(job)
    iv = _spec(job)
    spec = iv["spec"]
    if spec.get("family", "gantry") not in FAMILIES:
        raise BadJob(f"family {spec.get('family')} not built yet; known: {sorted(FAMILIES)}")
    fam = FAMILIES[spec.get("family", "gantry")]
    work = os.path.join(out, "design")
    os.makedirs(work, exist_ok=True)
    json.dump(iv, open(os.path.join(out, "spec.json"), "w"), indent=1)
    knobs = {"a_xy": 0.8, "v_rapid": 0.4}
    revisions = []
    for attempt in range(int(job.get("n_revise", 3)) + 1):
        design = fam.design(spec, lib) if attempt == 0 else fam.design(spec, lib, knobs=knobs)
        if not design["feasible"]:
            rep = {"feasible": False, "why": design["why"], "revisions": revisions}
            json.dump(rep, open(os.path.join(out, "infeasible.json"), "w"), indent=1)
            log("infeasible", "warn", msg="; ".join(design["why"]))
            return {"outputs": {"report": os.path.join(out, "infeasible.json")},
                    "checks": {"design_exists": {"pass": False, "why": design["why"], "hint": "add a stronger part to the parts set (--parts), relax the spec, or split the bed"}}}
        design["_lib"] = lib
        model, info = fam.cad(design, spec)
        log("sim", msg=f"attempt {attempt + 1}: running the whole pass in MuJoCo")
        sim = fam.sim(design, spec)
        loads = fam.loads(design, sim, spec, lib)
        energy = fam.energy(spec, loads, lib) if fam.name == "gantry" else fam.energy(design, spec, loads, lib)
        if energy.get("battery"):
            b = energy["battery"]
            pb = lib[b["battery"]]["perf"]
            energy["autonomy_days_achieved"] = b["capacity_wh"] * pb["usable_fraction"] * pb.get("cold_derate", 0.8) * 0.9 / loads["e_day_wh"]
        design["energy"] = energy
        bom = fam.bom(design, spec, lib, model, info, energy)
        rows = fam.judge(design, spec, model, info, sim, energy, bom)
        bench = Bm.run()
        rows += [dict(Gt._row(f"benchmark:{b['name']}", b['error'], b['tol'], "<=", "rel error", b['source']), group="solvers", source=b['source']) for b in bench]
        bad = [r for r in rows if not r["pass"]]
        log("judge", msg=f"{len(rows)} checks, {len(bad)} failed", failed=[r["name"] for r in bad])
        motion = [r["name"] for r in bad if r["name"].startswith(fam.motion_fail)]
        if not motion or attempt == int(job.get("n_revise", 3)):
            break
        if fam.name == "arm":
            revisions.append({"attempt": attempt + 1, "failed": [r["name"] for r in bad], "change": "cycle time x1.3"})
            knobs = {"cycle_scale": knobs.get("cycle_scale", 1.0) * 1.3}
            continue
        revisions.append({"attempt": attempt + 1, "failed": [r["name"] for r in bad], "change": "accel x0.7, rapid speed x0.8"})
        knobs = {"a_xy": knobs["a_xy"] * 0.7, "v_rapid": knobs["v_rapid"] * 0.8}
    # ---- write everything
    cadf = os.path.join(out, "cad")
    os.makedirs(cadf, exist_ok=True)
    step = export.step(model, os.path.join(cadf, f"{model.name}.step"))
    stl_files = export.stl(model, os.path.join(cadf, "stl"))
    glb = export.glb(model, os.path.join(cadf, f"{model.name}.glb"))
    dxf_files, nested, nrep = Cad.plate_dxf(model, os.path.join(cadf, "dxf"))
    imgs = []
    try:
        im = os.path.join(out, "views.png")
        preview.render(model, im, bg=0.0, label=False)
        imgs.append("views.png")
    except Exception as e:                                   # a preview failing never loses the design
        log("preview", "warn", msg=repr(e))
    cfg, cfiles = fam.control(design, spec, sim, os.path.join(out, "control"))
    fam.guide(design, spec, info, bom, cfg, sim, out, imgs)
    parts_used = fam.parts_used(design, lib, energy)
    if energy.get("battery"):
        parts_used[energy["battery"]["battery"]] = lib[energy["battery"]["battery"]]
    if energy.get("panel"):
        parts_used[energy["panel"]["panel"]] = lib[energy["panel"]["panel"]]
    summary = {"spec": spec, "derived": _plain(design["derived"]), "structure": _plain(design["structure"]), "drives": _plain(design["drives"]),
               "water": _plain({k: v for k, v in (design.get("water") or {}).items() if k != "part"}), "family": fam.name, "loads": loads, "energy": _plain(energy), "revisions": revisions,
               "parts_used": {k: _plain(v) for k, v in parts_used.items()}, "knobs": knobs,
               "parts_data_sha256": hashlib.sha256(json.dumps(_plain(parts_used), sort_keys=True).encode()).hexdigest()}
    json.dump(summary, open(os.path.join(work, "design.json"), "w"), indent=1, default=float)
    json.dump({"rows": rows, "summary": {"passed": sum(r["pass"] for r in rows), "failed": len(bad), "total": len(rows)}}, open(os.path.join(work, "judge.json"), "w"), indent=1)
    json.dump(bench, open(os.path.join(work, "benchmarks.json"), "w"), indent=1)
    json.dump({k: v for k, v in sim.items() if k != "trace"}, open(os.path.join(work, "sim.json"), "w"), indent=1)
    json.dump(sim["trace"], open(os.path.join(work, "sim_trace.json"), "w"))
    json.dump(bom, open(os.path.join(out, "bom.json"), "w"), indent=1)
    open(os.path.join(out, "bom.csv"), "w").write(Bom.csv_text(bom))
    shutil.copy(os.path.join(out, "spec.json"), os.path.join(work, "spec.json"))
    shutil.copy(os.path.join(out, "bom.json"), os.path.join(work, "bom.json"))
    # evidence record, sealed
    ev_rows = Jd.evidence_rows(rows, spec, bom)
    files = ["design.json", "judge.json", "sim.json", "bom.json", "spec.json"]
    ej = {"design": {"name": model.name, "revision": job.get("revision", "r1"), "date": time.strftime("%Y-%m-%d"),
                     "note": "generated from a plain-language problem; nothing built or bench tested; nothing ordered", "sentence": job.get("problem", "(spec given directly)")},
          "data_class": job.get("data_class", "public-unclassified"), "requirements": ev_rows, "inputs": files}
    json.dump(ej, open(os.path.join(work, "evidence.job.json"), "w"), indent=1, default=float)
    rec = ev_build(ej, work, CJ.Calibration())
    rp = os.path.join(work, "evidence_record.json")
    json.dump(rec, open(rp, "w"), indent=1, default=float)
    s1 = run_verb("assure", "seal", Av.seal, {"record": rp, "signer": job.get("signer", "phlasma"), "_dir": out}, os.path.join(out, "seal"), echo=False)
    sealed = os.path.join(out, "seal", "sealed_record.json")
    v1 = run_verb("assure", "verify", Av.verify, {"record": sealed, "base": work, "rerun": True, "_dir": out}, os.path.join(out, "verify"), echo=False)
    r1 = run_verb("assure", "report", Av.report, {"record": sealed, "base": work, "_dir": out}, os.path.join(out, "report"), echo=False)
    # control dry-run must agree with the sim
    import subprocess
    import sys
    dr = subprocess.run([sys.executable, "-I", cfiles["controller.py"], "--dry-run"], capture_output=True, text=True, cwd=os.path.join(out, "control"))
    est = json.loads(dr.stdout) if dr.returncode == 0 else {"time_s": 0, "errors": [dr.stderr[-200:]]}
    agree = abs(est["time_s"] - sim["duration_s"]) / max(1.0, sim["duration_s"]) < 0.05 and not est["errors"]
    fails = [r for r in rows if not r["pass"]]
    return {"outputs": {"step": step, "glb": glb, "bom": os.path.join(out, "bom.csv"), "guide": os.path.join(out, "assembly_guide.html"), "control": os.path.join(out, "control"),
                        "sealed_record": sealed, "report": os.path.join(out, "report", "report.html"), "dxf_nested": nested, "views": os.path.join(out, "views.png")},
            "checks": {"judge": {"pass": not fails, "failed": [r["name"] for r in fails], "total": len(rows)},
                       "control_matches_sim": {"pass": bool(agree), "dry_run_s": round(est["time_s"], 1), "sim_s": round(sim["duration_s"], 1)},
                       "sealed_and_accepted": {"pass": s1["status"] == "ok" and v1["status"] == "ok" and r1["status"] == "ok"},
                       "no_requirement_failed": {"pass": rec["counts"]["failed"] == 0, "counts": rec["counts"]}},
            "metrics": {"parts_cost_usd_range": bom["total_usd_range"], "mass_kg": round(design["structure"]["m_total"] + (8.0 if fam.name == "gantry" else 0.0), 1), "pass_minutes": round(sim["duration_s"] / 60, 1), "record_status": rec["status"],
                        "unverified": [r["id"] for r in rec["requirements"] if r["status"] == "unverified"], "revisions": len(revisions), "custom_parts": info["custom"], "seconds": round(time.time() - t0, 1),
                        "assumptions": iv["assumptions"], "questions": iv["questions"]}}


def rejudge(job, out, log, **opts):
    """new parts data arrived: say what an older design would be today. Two answers: (1) the SAME parts under the new data (did a figure change, does it still pass?),
    (2) the best design now (which parts would be picked, cost and mass change). job: {"run": "dir of an earlier make", "parts": ["new file or folder"]}"""
    run = job.get("run")
    if not run:
        raise BadJob("job needs 'run': the output folder of an earlier `robot make`")
    run = run if os.path.isabs(run) else os.path.join(job.get("_dir", "."), run)
    dj = os.path.join(run, "design", "design.json")
    if not os.path.exists(dj):
        raise BadJob(f"no design/design.json in {run}")
    old = json.load(open(dj))
    spec = old["spec"]
    fam = FAMILIES[spec.get("family", "gantry")]
    lib = _lib(job)
    used = old["parts_used"]
    changed = []
    for pid, op in used.items():
        np_ = lib.get(pid)
        if np_ is None:
            changed.append({"id": pid, "what": "no longer in the data set"})
        elif _plain(np_["perf"]) != op["perf"] or np_.get("price_usd") != op.get("price_usd") or np_.get("mass_kg") != op.get("mass_kg"):
            diff = {k: [op["perf"].get(k), np_["perf"].get(k)] for k in set(op["perf"]) | set(np_["perf"]) if op["perf"].get(k) != np_["perf"].get(k)}
            changed.append({"id": pid, "what": "figures changed", "perf": diff, "price": [op.get("price_usd"), np_.get("price_usd")]})
    same = fam.design(spec, {k: v for k, v in lib.items() if k in used and not v.get("custom")} if used else lib)
    best = fam.design(spec, lib)
    loads = old["loads"]
    e_old, e_new = old["energy"], Gt.pick_energy(dict(spec, power=dict(spec["power"], source="solar")), loads, lib)
    ids = fam.ids
    rep = {"previous_run": run, "changed_parts": changed, "same_parts_still_pass": bool(same["feasible"]),
           "same_parts_why": same.get("why"), "best_now": ids(best) if best["feasible"] else None, "previous": {k: v["id"] if "id" in v else None for k, v in old["parts_used"].items()} and sorted(old["parts_used"]),
           "energy_before": {k: e_old.get(k) for k in ("battery", "panel") if e_old.get(k)}, "energy_now": {k: e_new.get(k) for k in ("battery", "panel") if e_new.get(k)}}
    if e_old.get("battery") and e_new.get("battery"):
        rep["battery_mass_kg"] = [round(e_old["battery"]["mass_kg"], 2), round(e_new["battery"]["mass_kg"], 2)]
        rep["battery_cost_usd"] = [round(e_old["battery"]["price_usd"]), round(e_new["battery"]["price_usd"])]
        rep["battery_change"] = [e_old["battery"]["battery"], e_new["battery"]["battery"]]
    if best["feasible"] and old.get("structure"):
        rep["robot_mass_kg"] = [round(old["structure"]["m_total"], 2), round(best["structure"]["m_total"], 2)]
    rep["verdict"] = ("new data changes this design: re-run `robot make` to produce a new sealed record" if changed or (best["feasible"] and ids(best) != {k: v for k, v in ids(best).items() if v in used}) or (rep.get("battery_change") and rep["battery_change"][0] != rep["battery_change"][1]) else "no change: the same parts are still the best choice")
    f = os.path.join(out, "rejudge.json")
    json.dump(_plain(rep), open(f, "w"), indent=1, default=float)
    return {"outputs": {"rejudge": f}, "checks": {"same_parts_still_pass": {"pass": bool(same["feasible"])}}, "metrics": {"verdict": rep["verdict"], "changed_parts": [c["id"] for c in changed]}}


def parts(job, out, log, **opts):
    """the open parts data set. job: {} lists it; {"add": "file.json|csv", "colmap": {...}} validates and lists the new parts;
    {"parse": "pasted datasheet text", "kind": "motor|battery", "id": "name"} writes a parsed part (marked parsed-unchecked) to out/."""
    lib = _lib(job)
    if job.get("parse"):
        p = P.parse_datasheet_text(job["parse"], job.get("kind", "motor"), job.get("id"))
        f = os.path.join(out, "parsed_part.json")
        json.dump({"parts": [{k: v for k, v in p.items() if not k.startswith("_")}]}, open(f, "w"), indent=1)
        return {"outputs": {"part": f}, "metrics": {"found": p["_parsed_from"], "missing_for_use": p["missing"]}}
    if job.get("add"):
        path = job["add"] if os.path.isabs(job["add"]) else os.path.join(job.get("_dir", "."), job["add"])
        new = P.load_file(path, job.get("colmap"))
        return {"outputs": {}, "metrics": {"added": [p["id"] for p in new], "usage": "pass the file in a job's \"parts\": [...] or set PHLASMA_PARTS"}}
    by = {}
    for p in lib.values():
        by.setdefault(p["kind"], []).append(p["id"])
    f = os.path.join(out, "parts.json")
    json.dump(by, open(f, "w"), indent=1)
    return {"outputs": {"parts": f}, "metrics": {k: len(v) for k, v in by.items()}}


VERBS = {"interview": interview, "make": make, "rejudge": rejudge, "parts": parts}
