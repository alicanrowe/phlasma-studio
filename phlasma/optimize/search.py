"""Search a design's parameters against its gates. Replaces queueing versions by hand.

Study file (JSON):
  {"name": "glove_v9", "spec": {...spec.py spec...} | "spec_file": "glove.spec.json",
   "params": {"flap_mm": {"low": 40, "high": 60, "step": 1}, "flap_stiff": {"low": 1, "high": 8, "log": true}, ...},
   "cost": {"flap_mm": 0.02},                 # optional soft cost per unit; the gates always dominate
   "evaluator": {"python": "pkg.mod:func"}    # func(params, trial_dir) -> {gate: value}   (runs a solve, reads its run)
             or {"cmd": "phlasma garment glove {job} --out {out} --set flap={flap_mm}", "gates_file": "gates.json"},
   "trials": 40, "sampler": "cmaes"|"tpe", "seed": 7}
Objective = 1000 * (sum of gate shortfalls) + soft cost. A trial with every gate passing scores only its cost, so the
search first finds feasible designs, then the cheapest feasible one. Thresholds are never changed by the search.
Storage is sqlite, so a study resumes across nights.
"""
import json, os, subprocess, sys, time

from . import spec as S


def _py(ref):
    mod, fn = ref.split(":")
    import importlib
    return getattr(importlib.import_module(mod), fn)


def make_evaluator(ev, gates_file="gates.json"):
    if "python" in ev:
        fn = _py(ev["python"])
        return lambda params, d: fn(params, d)
    cmd, gf = ev["cmd"], ev.get("gates_file", gates_file)

    def run(params, d):
        c = cmd.format(out=d, **params)
        p = subprocess.run(c, shell=True, capture_output=True, text=True)
        path = os.path.join(d, gf)
        if not os.path.exists(path):
            raise RuntimeError(f"no {gf} after: {c}\n{p.stderr[-1500:]}")
        return json.load(open(path))
    return run


def _suggest(trial, defs):
    out = {}
    for k, d in defs.items():
        if "choices" in d:
            out[k] = trial.suggest_categorical(k, d["choices"])
        elif d.get("int") or isinstance(d.get("step"), int) and isinstance(d["low"], int):
            out[k] = trial.suggest_int(k, int(d["low"]), int(d["high"]), step=int(d.get("step", 1)), log=bool(d.get("log")))
        else:
            out[k] = trial.suggest_float(k, d["low"], d["high"], step=d.get("step"), log=bool(d.get("log")))
    return out


def run_study(study_def, out, log=print):
    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    sd = study_def
    spec = sd.get("spec") or S.load(os.path.join(sd.get("_dir", "."), sd["spec_file"]))
    R = S.resolve(spec)
    evaluate = make_evaluator(sd["evaluator"])
    os.makedirs(out, exist_ok=True)
    cost_w = sd.get("cost", {})
    kind = sd.get("sampler", "tpe")
    seed = sd.get("seed", 0)
    if kind == "cmaes":
        try:
            sampler = optuna.samplers.CmaEsSampler(seed=seed)
        except ImportError:
            log("cmaes package missing, using TPE"); kind = "tpe"; sampler = optuna.samplers.TPESampler(seed=seed)
    else:
        sampler = optuna.samplers.TPESampler(seed=seed, n_startup_trials=sd.get("startup", 8))
    study = optuna.create_study(study_name=sd["name"], storage=f"sqlite:///{os.path.join(out, 'study.db')}",
                                sampler=sampler, direction="minimize", load_if_exists=True)
    rows = []

    def objective(trial):
        params = _suggest(trial, sd["params"])
        d = os.path.join(out, "trials", f"{trial.number:04d}")
        os.makedirs(d, exist_ok=True)
        t0 = time.time()
        try:
            measured = evaluate(params, d)
        except Exception as e:  # noqa: BLE001 - a crashed solve is a failed trial, never a pass
            json.dump({"params": params, "error": repr(e)}, open(os.path.join(d, "trial.json"), "w"))
            trial.set_user_attr("error", repr(e))
            return 1e6
        ev = S.evaluate(R["gates"], measured)
        short = sum(-r["margin"] for r in ev["rows"] if r["margin"] is not None and r["margin"] < 0)
        short += sum(1.0 for r in ev["rows"] if r["margin"] is None)
        cost = sum(w * float(params.get(k, 0)) for k, w in cost_w.items())
        score = 1000.0 * short + cost
        rec = {"trial": trial.number, "params": params, "measured": measured, "gates": ev, "score": round(score, 5),
               "cost": round(cost, 5), "seconds": round(time.time() - t0, 1)}
        json.dump(rec, open(os.path.join(d, "trial.json"), "w"), indent=1)
        trial.set_user_attr("pass", ev["pass"])
        log(f"trial {trial.number} score {score:.4f} pass={ev['pass']} {params}")
        return score

    study.optimize(objective, n_trials=sd.get("trials", 20), timeout=sd.get("timeout_s"))
    done = [t for t in study.trials if t.value is not None]
    feasible = [t for t in done if t.user_attrs.get("pass")]
    best = min(feasible or done, key=lambda t: t.value) if done else None
    rep = {"name": sd["name"], "sampler": kind, "trials": len(study.trials), "feasible": len(feasible),
           "spec": R, "best": None}
    if best is not None:
        bj = json.load(open(os.path.join(out, "trials", f"{best.number:04d}", "trial.json")))
        rep["best"] = bj
        rep["status"] = "found_passing_design" if feasible else "no_passing_design"
        # the closest miss, so the next step is a design change and not a looser limit
        if not feasible and "error" in bj:
            rep["worst_gates"] = [{"error": bj["error"]}]
        elif not feasible:
            rep["worst_gates"] = sorted((r for r in bj["gates"]["rows"] if not r["pass"]), key=lambda r: r["margin"] if r["margin"] is not None else -9)[:3]
    else:
        rep["status"] = "no_trials"
    json.dump(rep, open(os.path.join(out, "optimize_report.json"), "w"), indent=1)
    return rep
