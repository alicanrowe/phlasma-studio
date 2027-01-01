"""One machine-readable evidence record per design: which requirement each check verifies, with what, how far to
trust it, and what is not verified yet. Written for a customer who has to sign off hardware.

Every requirement ends in exactly one status:
  verified_simulated   judged by this module's solvers (judge.py): carries P(pass), the median margin and the 1st-percentile
                       margin, the assumptions behind it, and for plates the mesh-convergence result
  verified_imported    a number from an earlier solver or the mechanism check, with the file it came from; not re-run here
  failed               a judged or imported number misses its limit
  unverified           no check yet (listed so that a gap cannot hide)
The design is 'verified' only when no requirement is failed or unverified. The record also holds: solver benchmark results
(benchmarks.py), the calibration snapshot (which parameters are measured and which are still assumptions), the old rules'
warnings with any recorded override, library and code versions, and SHA-256 of every input file.

job: {"design": {"name", "revision", "date"}, "requirements": [{"id", "text", "source", "verify": {...}}], "inputs": [paths],
      "flat": [...legacy rule items...], "overrides": [...], "not_covered": [sentences added to limits_of_this_record: checks the manifest left open]}
verify kinds: {"kind": "drive", "drive": {...as judge.drive_judge}}                       -> verified_simulated
              {"kind": "plate", "plate": {...as judge.judge plates}}                      -> verified_simulated
              {"kind": "imported", "value": x, "limit": y, "op": "<=" | ">=", "unit": "", "from": "file or solver"}  -> verified_imported / failed
                  optional: "this_run": true (worked out by the judge in the run that made this record), "method", "assumes"
a requirement may also carry "plain": the same thing as an everyday question, used by the report's summary page
              {"kind": "none", "why": "..."}                                              -> unverified
"""
import functools
import hashlib
import importlib.metadata as md
import json
import os
import subprocess
import time

import numpy as np

from ..core.jobs import BadJob

SCHEMA = "phlasma.evidence/1"


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _versions():
    out = {}
    for p in ("numpy", "scipy", "scikit-fem", "pyamg", "shapely", "build123d", "warp-lang"):
        try:
            out[p] = md.version(p)
        except md.PackageNotFoundError:
            out[p] = None
    return out


def _git(repo):
    try:
        return subprocess.check_output(["git", "-C", repo, "rev-parse", "--short", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return None


@functools.lru_cache(maxsize=1)
def _bench(run):
    """the solver benchmarks: fixed inputs and seeded, so once per process is enough"""
    return run()


def build(job, base=".", calib=None):
    from . import benchmarks, judge as J
    c = calib or J.Calibration()
    reqs, t0 = [], time.time()
    for r in job["requirements"]:
        v = r.get("verify", {"kind": "none", "why": "no check linked"})
        rec = dict(id=r["id"], text=r["text"], source=r.get("source"), check=v["kind"])
        if r.get("plain"):
            rec["plain"] = r["plain"]            # the same requirement as an everyday question, for the summary page
        if v["kind"] == "drive":
            j = J.drive_judge(v["drive"], c, extra_uncertainty=v["drive"].get("extra_uncertainty", 0.0))
            rec.update(status="verified_simulated" if j["pass_"] else "failed", method=f"drive_judge ({j['mode']})", result=j,
                       safety=dict(p_pass=j["p_pass"], margin_median=j["margin_median"], margin_p1=j["margin_p1"]))
        elif v["kind"] == "plate":
            from .buildable import dxf_outline
            p = v["plate"]
            poly = dxf_outline(os.path.join(base, p["dxf"]))
            j = J.plate_judge(poly, p["stock_in"] * 25.4, p["material"], p["supports"], p["loads"], c,
                              extra_uncertainty=p.get("extra_uncertainty", 0.0))
            j.pop("field")
            rec.update(status="verified_simulated" if j["pass_"] else "failed", method="plate_judge (linear elastic, P1, h and h/2)", result=j,
                       mesh_convergence=dict(converged=j["converged"], peak_change=j["mesh_change_peak"], displacement_change=j["mesh_change_displacement"]),
                       safety=dict(p_pass=j["p_pass"], margin_median=j["margin_median"]))
        elif v["kind"] == "imported":
            if v["op"] not in ("<=", ">="):
                raise BadJob(f"requirement {r['id']}: op {v['op']!r} is not <= or >=")
            if not all(isinstance(v[k], (int, float)) and np.isfinite(v[k]) for k in ("value", "limit")):
                raise BadJob(f"requirement {r['id']} ({r['text']}): value {v['value']} and limit {v['limit']} must be finite numbers")
            ok = v["value"] <= v["limit"] if v["op"] == "<=" else v["value"] >= v["limit"]
            # a number the mechanism judge worked out in this same run carries its own method and assumptions in plain words
            rec.update(status="verified_imported" if ok else "failed", method=v.get("method") or "imported number, not re-run here",
                       result=dict(value=v["value"], limit=v["limit"], op=v["op"], unit=v.get("unit", ""), **{"from": v["from"]},
                                   **({"this_run": True} if v.get("this_run") else {}), **({"assumes": v["assumes"]} if v.get("assumes") else {})),
                       safety=dict(margin=(round(v["limit"] / v["value"] if v["op"] == "<=" else v["value"] / v["limit"], 3) if v["value"] and v["limit"] else None)))
        else:
            rec.update(status="unverified", method=None, result=dict(why=v.get("why", "no check linked")))
        reqs.append(rec)
    warns = J.warnings({k: v for k, v in job.items() if k in ("flat", "machined", "drives")}, base) if any(k in job for k in ("flat", "machined", "drives")) else []
    ov = job.get("overrides", [])
    bench = _bench(benchmarks.run)
    counts = {s: sum(r["status"] == s for r in reqs) for s in ("verified_simulated", "verified_imported", "failed", "unverified")}
    status = "failed" if counts["failed"] else ("verified" if not counts["unverified"] else "not_fully_verified")
    inputs = {p: _sha(os.path.join(base, p)) for p in job.get("inputs", []) if os.path.exists(os.path.join(base, p))}
    missing = [p for p in job.get("inputs", []) if not os.path.exists(os.path.join(base, p))]
    cal = {k: dict(mean=v["mean"], sd=v["sd"], unit=v["unit"], source=v["source"], observations=len(v["observations"]), what=v["what"]) for k, v in c.d["params"].items()}
    from ..assure import markings
    found, skipped = markings.scan_files(list(inputs) , base)
    dh = dict(declared_class=job.get("data_class", "undeclared"), provenance=job.get("provenance", {}),
              marking_scan=dict(findings=found, not_scanned=skipped + missing,
                                note="tripwire for classification / export-control / CUI markings in text inputs; not a legal review"))
    return dict(schema=SCHEMA, design=job["design"], job={k: v for k, v in job.items() if not k.startswith("_")}, data_handling=dh, generated=time.strftime("%Y-%m-%dT%H:%M:%S%z"), status=status, counts=counts,
                requirements=reqs,
                solver_benchmarks=dict(pass_=all(b["pass"] for b in bench), cases=[{k: b[k] for k in ("name", "expected", "got", "error", "tol", "pass", "source")} for b in bench]),
                calibration=dict(parameters=cal, still_assumed=sorted(k for k, v in cal.items() if v["source"] == "assumption"),
                                 note="a parameter marked assumption has no bench measurement behind it; verdicts that use it say so"),
                rule_warnings=[dict(text=w, override=next((o for o in ov if o["match"] in w), None)) for w in warns],
                traceability=dict(code_commit=_git(os.path.dirname(__file__)), libraries=_versions(), input_sha256=inputs, inputs_missing=missing,
                                  seed=0, monte_carlo_samples=4000, seconds=round(time.time() - t0, 1)),
                limits_of_this_record=["A simulated verdict is only as good as its calibration: parameters marked assumption are not measured.",
                                       "Nothing here replaces a bench test of the built part.",
                                       "Imported numbers come from earlier solver runs whose inputs are not re-run by this record."] + list(job.get("not_covered", [])))
