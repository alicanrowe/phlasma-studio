"""Optimize module. Verbs: search (study.json -> best design), check_spec (resolve a spec and print its gates)."""
import os


def _search(job, out, log, **o):
    from .search import run_study
    rep = run_study({**job, **{k: v for k, v in o.items() if k in ("trials", "seed", "sampler")}}, out,
                    log=lambda m: log("trial", msg=m))
    return {"outputs": {"report": "optimize_report.json"},
            "checks": {"found_passing_design": {"pass": rep["status"] == "found_passing_design", "feasible": rep["feasible"],
                                                "trials": rep["trials"]}},
            "metrics": {"best_score": (rep["best"] or {}).get("score")}}


def _check_spec(job, out, log, **o):
    from . import spec
    R = spec.resolve(job if "family" in job else spec.load(job["spec_file"]))
    return {"outputs": {}, "checks": {"spec_valid": {"pass": True}}, "metrics": {"gates": R["gates"], "overrides": R["overrides"]}}


VERBS = {"search": _search, "check_spec": _check_spec}
