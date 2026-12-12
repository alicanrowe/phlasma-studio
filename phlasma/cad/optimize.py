"""`phlasma cad optimize study.json`: given a verify manifest with a failing or thin margin, search a stated set of changes and propose the cheapest that passes.

The search is exhaustive over a small, explicit space, not a heuristic: each *group* is a set of mutually exclusive options (one is "no change"), an option is a list of
patches to the manifest plus a cost, and every combination of at most `max_changes` groups is evaluated cheapest first, so the first one that passes is the cheapest
in the stated costs. Costs are the study's own numbers (dollars, hours, a score); this module only orders by them.
Each candidate re-runs the watched drives and every thermal and fatigue row, so a change that fixes one margin and breaks another (more current heats the motor; a counterweight
loads the lifting axis) shows up as a failed side effect and is rejected.
Patch paths: dotted keys with [n] for an index and [name=x] to pick a list item by its name, e.g. stages.drives[name=pitch].motor.current_a. Operations: set, mul, append.
"""
import copy
import itertools
import json
import math
import os
import re
import time

from ..core.jobs import BadJob


def _walk(obj, path):
    toks = re.findall(r"[^.\[\]]+|\[[^\]]*\]", path)
    cur, parent, key = obj, None, None
    for t in toks:
        parent = cur
        if t.startswith("["):
            t = t[1:-1]
            if "=" in t:
                k, v = t.split("=", 1)
                idx = [i for i, x in enumerate(cur) if str(x.get(k)) == v]
                if not idx:
                    raise BadJob(f"optimize: no item with {k}={v} at {path}")
                key = idx[0]
            else:
                key = int(t)
        else:
            key = t
        cur = parent[key]
    return parent, key


def apply_patch(man, p):
    if p.get("op") == "append":
        tgt = man
        for t in re.findall(r"[^.\[\]]+|\[[^\]]*\]", p["path"]):
            if t.startswith("["):
                t = t[1:-1]
                if "=" in t:
                    k, v = t.split("=", 1)
                    tgt = [x for x in tgt if str(x.get(k)) == v][0]
                else:
                    tgt = tgt[int(t)]
            else:
                tgt = tgt[t]
        tgt.append(copy.deepcopy(p["value"]))
        return
    parent, key = _walk(man, p["path"])
    if p.get("op", "set") == "mul":
        parent[key] = parent[key] * p["value"]
    elif p.get("op", "set") == "set":
        parent[key] = p["value"]
    else:
        raise BadJob(f"optimize: unknown op {p.get('op')}")


def evaluate(man, mech, watch):
    """rows of the watched drives and every thermal and fatigue stage of one manifest variant: [{name, margin, required, ok}]"""
    from . import drives as DR, lifecycle as LC
    rows = []
    shared = man.get("loads", [])
    for spec in man["stages"].get("drives", []):
        if spec["name"] in watch:
            r = DR.check_drive(mech, spec, shared)
            rows.append({"name": f"drive {r['name']}", "margin": float(r["margin"]), "required": float(r.get("required_margin", 1.5)), "ok": bool(r["pass"])})
    for spec in man["stages"].get("thermal", []):
        r = LC.thermal_check(spec)
        v, lim = float(r["value"]), float(r["limit"])
        ge = r.get("op", "<=") == ">="
        rows.append({"name": f"thermal {r['name']}", "margin": (v / lim if ge else lim / v) if v and lim else math.inf, "required": 1.0, "ok": bool(r["pass"])})
    for spec in man["stages"].get("fatigue", []):
        r = LC.fatigue_check(spec)
        rows.append({"name": f"fatigue {r['name']}", "margin": float(r["min_safety_factor"]), "required": float(r["required"]), "ok": bool(r["pass"])})
    return rows


def optimize(job, out, log, **opts):
    from . import verbs as VB
    base = job.get("_dir", ".")
    mp = job["manifest"] if os.path.isabs(job["manifest"]) else os.path.join(base, job["manifest"])
    man = json.load(open(mp))
    man["_dir"] = os.path.dirname(mp)
    mech = VB._load_mech(man, None)
    watch = set(job.get("watch", []))
    target = {f"drive {k}": float(v) for k, v in job.get("target", {}).items()}
    groups = job["groups"]
    max_changes = int(job.get("max_changes", 2))
    budget = int(job.get("max_evaluations", 24))
    os.makedirs(out, exist_ok=True)

    def run(combo):
        m = copy.deepcopy(man)
        for opt in combo:
            for p in opt["patches"]:
                apply_patch(m, p)
        return evaluate(m, mech, watch)

    def verdict(rows):
        bad = []
        for r in rows:
            need = max(r["required"], target.get(r["name"], 0.0))
            if r["margin"] < need or not r["ok"]:
                bad.append((r["name"], r["margin"], need))
        return bad

    t0 = time.time()
    base_rows = run([])
    cands = []
    for k in range(1, max_changes + 1):
        for gs in itertools.combinations(range(len(groups)), k):
            for opts_ in itertools.product(*[[(gi, o) for o in groups[gi]["options"]] for gi in gs]):
                cands.append(([o for _, o in opts_], sum(float(o.get("cost", 0.0)) for _, o in opts_)))
    cands.sort(key=lambda c: (c[1], len(c[0])))
    results, found, robust, n_eval = [], 0, 0, 0
    for combo, cost in cands:
        if n_eval >= budget or (found >= int(job.get("want", 3)) and robust >= 1):
            break
        rows = run(combo)
        n_eval += 1
        bad = verdict(rows)
        results.append({"changes": [o["name"] for o in combo], "cost": cost, "cost_notes": [o.get("cost_note", "") for o in combo], "passes": not bad, "rests_on_an_assumption": any(o.get("assumed") for o in combo),
                        "failing": [{"row": n, "margin": round(m_, 3), "needs": round(nd, 3)} for n, m_, nd in bad], "rows": [{**r, "margin": round(r["margin"], 3)} for r in rows]})
        found += not bad
        robust += (not bad) and not any(o.get("assumed") for o in combo)
        log("candidate", changes=[o["name"] for o in combo], cost=cost, passes=not bad)
    best = next((r for r in results if r["passes"]), None)
    best_robust = next((r for r in results if r["passes"] and not r["rests_on_an_assumption"]), None)
    doc = {"baseline": [{**r, "margin": round(r["margin"], 3)} for r in base_rows], "baseline_failing": [{"row": n, "margin": round(m_, 3), "needs": round(nd, 3)} for n, m_, nd in verdict(base_rows)],
           "target": target, "evaluated": n_eval, "candidates_in_space": len(cands), "results": results, "cheapest_passing": best, "cheapest_passing_without_assumed_options": best_robust, "seconds": round(time.time() - t0, 1)}
    json.dump(doc, open(os.path.join(out, "optimize.json"), "w"), indent=1)
    L = [f"# Optimization: {job.get('name', man.get('name', ''))}", "", f"Baseline rows below their need: " + ("; ".join(f"{b['row']} {b['margin']} (needs {b['needs']})" for b in doc["baseline_failing"]) or "none"), "",
         f"Searched {n_eval} of {len(cands)} combinations of at most {max_changes} changes, cheapest first.", ""]
    if best:
        L += [f"**Cheapest passing change: {' + '.join(best['changes'])} (cost {best['cost']:g}).**" + (" It rests on an assumption flagged on the option." if best["rests_on_an_assumption"] else ""), ""]
        if best_robust and best_robust is not best:
            L += [f"**Cheapest passing change that does not rest on an assumption: {' + '.join(best_robust['changes'])} (cost {best_robust['cost']:g}).**", ""]
    else:
        L += ["**No combination in the space passes.**", ""]
    L += ["| cost | changes | passes | weakest after | failing |", "|---|---|---|---|---|"]
    for r in results:
        w = min(r["rows"], key=lambda x: x["margin"] / max(x["required"], 1e-9))
        L.append(f"| {r['cost']:g} | {' + '.join(r['changes'])} | {'yes' if r['passes'] else 'no'} | {w['name']}: {w['margin']} | " + ("; ".join(f"{f['row']} {f['margin']} < {f['needs']}" for f in r["failing"]) or "-") + " |")
    L += ["", "Costs are the study's own estimates; the search only orders by them. Nothing was built or tested."]
    open(os.path.join(out, "optimize.md"), "w").write("\n".join(L))
    return {"outputs": {"json": os.path.join(out, "optimize.json"), "report": os.path.join(out, "optimize.md")},
            "checks": {"a_passing_change_exists": {"pass": best is not None, "cheapest": best["changes"] if best else None}},
            "metrics": {"cheapest_robust": best_robust["changes"] if best_robust else None, "evaluated": n_eval, "space": len(cands), "baseline_failing": len(doc["baseline_failing"]), "cheapest_cost": best["cost"] if best else None}}
