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
        parent[key] = [x * p["value"] for x in parent[key]] if isinstance(parent[key], list) else parent[key] * p["value"]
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
    names = getattr(mech, "_design_names", {})
    for spec in man["stages"].get("section", []):
        r = LC.section_check(spec, mech, names)
        rows.append({"name": f"section {r['name']}", "margin": float(r["safety_factor"]), "required": float(r["required"]), "ok": bool(r["pass"])})
    for spec in man["stages"].get("halfplane", []):
        r = LC.halfplane_check(spec, mech, names)
        rows.append({"name": f"halfplane {r['name']}", "margin": 1.0 if r["pass"] else 0.0, "required": 1.0, "ok": bool(r["pass"])})
    for r in LC.eval_formulas(man["stages"].get("formulas", []), names):
        v, lim = float(r["value"]), float(r["limit"])
        rows.append({"name": f"formula {r['name']}", "margin": (v / lim if r["op"] == ">=" else lim / v) if v and lim else math.inf, "required": 1.0, "ok": bool(r["pass"])})
    return rows


def clash_rows(mech, cfg, n=5):
    """the clash stage inside a search loop, cheap: the declared fits and function rows, and the exact overlap volume of every pair that can move relative to the other, at n poses
    per driven joint across its limits. Mech's own broad phase (bounding boxes, `_pairs`) skips every pair whose boxes do not meet, and a pose already measured is reused, so a
    candidate costs a few exact tests, not a sweep. A pair may overlap only up to the `allow` volume declared for it."""
    import numpy as np
    from .verify import _apply_clash_cfg
    _apply_clash_cfg(mech, cfg)
    rows, worst = [], {}
    for j in mech.drivers():
        lo, hi = (0.0, 360.0) if j.limits is None else j.limits
        for v in np.linspace(lo, hi, n, endpoint=j.limits is not None):
            for a, b, vol, gap in mech.interference({j.name: float(v)}, search=0.0, moving_only=True, gaps=False):
                k = tuple(sorted((a, b)))
                worst[k] = max(worst.get(k, 0.0), float(vol))
    for (a, b), vol in sorted(worst.items()):
        allow = mech.allowed.get(frozenset((a, b)), {}).get("max_mm3", 0.0)
        ok = vol <= allow + 1e-6
        rows.append({"name": f"clash {a}/{b}", "margin": 1.0 if ok else (allow + 1e-6) / vol, "required": 1.0, "ok": bool(ok)})
    for kind, rep in (("fits", mech.check_fits()), ("function", mech.check_functions())):
        for nm, c in rep.get("fits", rep.get("checks", {})).items():
            rows.append({"name": f"{kind} {nm}", "margin": 1.0 if c.get("pass") else 0.0, "required": 1.0, "ok": bool(c.get("pass"))})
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


def part_mass_kg(mech, materials, only=None):
    """sum of volume x density over the parts, or over those named in `only` (mesh volume; density from the part's material name in the materials table, else aluminium 2700)"""
    from .materials import MATERIALS
    tot = 0.0
    for n, p in mech.parts.items():
        if only and n not in only:
            continue
        rho = MATERIALS.get(p.material, {}).get("rho", 2700.0)
        tot += abs(float(p.mesh.volume)) * 1e-9 * rho
    return tot


def _grid(A, B, look):
    """least mass over two lists of values, A and B both ascending, when more of either never makes a row worse: for each b the smallest a that passes, found by doubling steps and then
    halving. `look(a, b)` -> (passes, mass). -> (a, b) or None"""
    best, best_mass = None, math.inf
    i0 = (len(A) - 1) // 2
    for b in B:          # each starts from the width the one before it needed
        i, step, lo, hi, mass = i0, 1, -1, None, math.inf          # lo fails or is off the list, hi passes
        while hi is None:
            ok, m = look(A[i], b)
            if ok:
                hi, mass = i, m
            elif i == len(A) - 1 or m >= best_mass:          # wider only gets heavier than what is already found
                break
            else:
                lo, i, step = i, min(len(A) - 1, i + step), step * 2
        step = 1
        while hi is not None and hi - lo > 1:
            mid = max(lo + 1, hi - step) if lo < 0 else (lo + hi) // 2
            ok, m = look(A[mid], b)
            lo, hi, mass, step = (lo, mid, m, step * 2) if ok else (mid, hi, mass, step)
        if hi is not None:
            i0 = hi
            if mass < best_mass:
                best, best_mass = (A[hi], b), mass
    return best


def free_search(job, out, log, **opts):
    """`phlasma cad optimize_free study.json`: search the free parameters of a feature-tree design with verify's own rows as the judge.
    study: {"manifest": verify manifest with "design", "free": {param: [lo, hi]}, "objective": "mass", "margin_floor": 1.0, "seed": 0, "max_evaluations": 200}.
    Each candidate rebuilds the design from the parameters, re-evaluates the drive, thermal, fatigue, section and formula rows, and is feasible only if every row meets its
    requirement times `margin_floor`. The objective (the mass of all parts, or of those named in "mass_of") is minimised by differential evolution (Storn and Price 1997) with a death penalty for infeasible
    points, then the best feasible point is polished with a few shrinking coordinate steps. The search is seeded, so a rerun gives the same answer. The result lists the
    optimum, the rows at the optimum and the nearest infeasible neighbour in each free parameter (what breaks when it shrinks).
    "grid": {param: [values]} for two parameters whose rows only get better as either grows: the exact least mass on those values, by bisection instead. "room": {"factor": 1.1, "rows": regex}: those rows are given that much over their need if any design in the space has it; if none has, a plain pass is taken."""
    import numpy as np
    from scipy.optimize import differential_evolution
    from . import design as DS
    base = job.get("_dir", ".")
    mp = job["manifest"] if os.path.isabs(job["manifest"]) else os.path.join(base, job["manifest"])
    man = json.load(open(mp))
    mdir = os.path.dirname(mp)
    dj = json.load(open(man["design"] if os.path.isabs(man["design"]) else os.path.join(mdir, man["design"])))
    free = job["free"]
    keys = list(free)
    floor = float(job.get("margin_floor", 1.0))
    budget = int(job.get("max_evaluations", 200))
    room, ask = job.get("room") or {}, [1.0]          # ask: how much over its need each of the `room` rows is asked for just now
    cache, nev, seen = {}, [0], {"calls": 0, "planned": None, "best": None}          # `seen` only feeds the log

    def build(x):
        params = {**man.get("params", {}), **{k: float(v) for k, v in zip(keys, x)}}
        mech, _ = DS.build_design(dj, params)
        return mech, params

    def short(rows):
        return [(r["name"], r["margin"], need) for r in rows for need in [r["required"] * max(floor, ask[0] if room and re.search(room["rows"], r["name"]) else 1.0)] if r["margin"] < need or not r["ok"]]

    def judge(x):
        key = tuple(round(float(v), 4) for v in x)
        if key in cache:
            if cache[key]["rows"]:
                cache[key]["bad"] = short(cache[key]["rows"])
            return cache[key]
        nev[0] += 1
        try:
            mech, params = build(x)
            rows = evaluate({**man, "_dir": mdir}, mech, set())
            if man["stages"].get("clash") and job.get("clash_in_loop", True) and not (job.get("grid") and short(rows)):          # on a grid only whether it passes is asked, so a frame too weak is not swept as well
                rows += clash_rows(mech, man["stages"]["clash"], int(job.get("clash_n", 5)))
            mass = part_mass_kg(mech, None, job.get("mass_of"))
            bad = short(rows)
            viol = sum(max(0.0, (nd - m_) / max(nd, 1e-9)) for _, m_, nd in bad)
            res = {"mass_kg": mass, "rows": rows, "bad": bad, "violation": viol, "params": dict(zip(keys, key)), "ok": True}
        except Exception as e:          # a parameter set the feature tree cannot build is infeasible, and says why
            res = {"mass_kg": math.inf, "rows": [], "bad": [("build", 0.0, 1.0)], "violation": 10.0, "params": dict(zip(keys, key)), "ok": False, "error": str(e)[:160]}
        cache[key] = res
        if res["ok"] and not res["bad"] and (seen["best"] is None or res["mass_kg"] < seen["best"]["mass_kg"]):
            seen["best"] = res
        b = seen["best"]
        log("search", tried=nev[0], calls=seen["calls"], planned=seen["planned"], params=res["params"], mass_kg=round(res["mass_kg"], 5) if res["ok"] else None, passes=bool(res["ok"] and not res["bad"]),
            best=b["params"] if b else None, best_mass_kg=round(b["mass_kg"], 5) if b else None)
        return res

    def f(x):
        seen["calls"] += 1
        r = judge(x)
        return r["mass_kg"] + 1e3 * r["violation"] if r["ok"] and r["mass_kg"] != math.inf else 1e6 + 1e3 * r["violation"]
    t0 = time.time()
    seed = int(job.get("seed", 0))
    step = {}
    if job.get("grid"):
        A, B = (sorted(job["grid"][k]) for k in keys)
        got = None
        for ask[0] in ([float(room["factor"])] if room else []) + [1.0]:
            got = _grid(A, B, lambda a, b: (lambda r: (r["ok"] and not r["bad"], r["mass_kg"]))(judge((a, b))))
            if got:
                break
        if got is None:          # nothing passes: the one that misses by least
            for b in B:
                judge((A[-1], b))
            got = min((k for k in cache if cache[k]["ok"]), key=lambda k: (sum(max(0.0, (n - m) / n) for _, m, n in short(cache[k]["rows"])), cache[k]["mass_kg"]), default=(A[-1], B[-1]))
        x = np.array(got, float)
    else:
        popsize = max(6, int(job.get("popsize", 8)))
        maxiter = max(1, budget // (popsize * len(keys)) - 1)
        seen["planned"] = (maxiter + 1) * 2 ** math.ceil(math.log2(max(5, popsize * len(keys))))          # scipy rounds a Sobol start up to a power of two
        de = differential_evolution(f, [tuple(free[k]) for k in keys], seed=seed, popsize=popsize, maxiter=maxiter, tol=1e-6, polish=False, init="sobol")
        seen["planned"] = None
        best = judge(de.x)
        x = np.array(de.x, float)
        step = {k: (free[k][1] - free[k][0]) * 0.05 for k in keys}
        for _ in range(int(job.get("polish_rounds", 4))):          # shrinking coordinate steps from the best point, feasible only
            for i, k in enumerate(keys):
                for sgn in (-1.0, 1.0):
                    y = x.copy()
                    y[i] = min(max(y[i] + sgn * step[k], free[k][0]), free[k][1])
                    r = judge(y)
                    if r["ok"] and not r["bad"] and r["mass_kg"] < judge(x)["mass_kg"] - 1e-9:
                        x = y
            step = {k: v / 2 for k, v in step.items()}
    best = judge(x)
    edges = {}
    for i, k in enumerate(keys):                                  # what breaks just below the optimum in each parameter
        y = x.copy()
        below = [v for v in job["grid"][k] if v < y[i] - 1e-9] if job.get("grid") else None
        y[i] = (max(below) if below else y[i]) if job.get("grid") else max(free[k][0], y[i] - max(step[k] * 8, 0.02 * (free[k][1] - free[k][0])))
        r = judge(y)
        edges[k] = {"value": float(y[i]), "feasible": not r["bad"], "breaks": [{"row": n, "margin": round(m_, 3), "needs": round(nd, 3)} for n, m_, nd in r["bad"]][:3]}
    doc = {"free": free, "objective": "mass_kg", "evaluations": nev[0], "seconds": round(time.time() - t0, 1), "feasible": not best["bad"], "optimum": best["params"], "mass_kg": round(best["mass_kg"], 4),
           "rows": [{**r, "margin": round(r["margin"], 3)} for r in best["rows"]], "edges": edges, "seed": seed, "room": ask[0] if not best["bad"] else None}
    os.makedirs(out, exist_ok=True)
    json.dump(doc, open(os.path.join(out, "optimize_free.json"), "w"), indent=1)
    L = [f"# Free-parameter search: {job.get('name', man.get('name', ''))}", "", f"{nev[0]} designs built and judged in {doc['seconds']} s (seed {seed}). " + ("Feasible optimum found." if doc["feasible"] else "NO FEASIBLE POINT in the bounds."), "",
         "Optimum: " + ", ".join(f"{k} = {v}" for k, v in doc["optimum"].items()) + f"; mass {doc['mass_kg']} kg.", "", "| row | margin | needs |", "|---|---|---|"]
    L += [f"| {r['name']} | {r['margin']} | {r['required']} |" for r in doc["rows"]]
    L += ["", "Just below the optimum:"] + [f"- {k} = {e['value']:.3g}: " + ("still feasible (the bound or the step stopped the search)" if e["feasible"] else "breaks " + "; ".join(f"{b['row']} {b['margin']} < {b['needs']}" for b in e["breaks"])) for k, e in edges.items()]
    open(os.path.join(out, "optimize_free.md"), "w").write("\n".join(L))
    return {"outputs": {"json": os.path.join(out, "optimize_free.json"), "report": os.path.join(out, "optimize_free.md")}, "checks": {"feasible_optimum": {"pass": doc["feasible"]}},
            "metrics": {"evaluations": nev[0], "mass_kg": doc["mass_kg"], "optimum": doc["optimum"], "room": doc["room"]}}
