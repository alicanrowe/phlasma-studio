"""Benchmark optimize2's backends on test problems with published optima. Not run by CI (minutes); its tables are recorded in docs/benchmarks/optimize2.md.

  PYTHONPATH=. python3 tools/bench_optimize2.py --out /tmp/o2bench [--procs 2] [--extra-path DIR] [--quick] [--problems bnh,zdt1]
  PYTHONPATH=. python3 tools/bench_optimize2.py --tables a.json b.json      (markdown tables of saved results; later files replace a problem's rows)

--extra-path is appended to sys.path (after site-packages) to reach optional optimizers (optuna, cma) installed outside the environment.
Single objective: best feasible value found within the budget against the published optimum, evaluations to reach 1 % of it (|f - f*| <= 0.01 |f*|, feasible),
median over seeds 0-4. Multi-objective: hypervolume of the feasible nondominated set over the true front's hypervolume, same reference point. Simulation only, nothing built."""
import argparse
import json
import math
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

SO = ["g06", "g08", "g09", "pressure_vessel", "welded_beam", "branin", "hartmann6"]
SO_METHODS = ["de", "cmaes", "bo", "random", "tpe", "optuna_cmaes", "pycma"]          # optuna_gp needs torch, not installed here
LONG = 2000


def one(args):
    pname, meth, budget, seed, extra = args
    if extra and extra not in sys.path:
        sys.path.append(extra)
    from phlasma.cad import optimize2 as O
    from phlasma.cad.optimize2_problems import PROBLEMS, bnh_true_front
    p = PROBLEMS[pname]
    t = time.time()
    try:
        d = O.minimize_problem(p["fn"], p["vars"], n_obj=p.get("n_obj", 1), method=meth, budget=budget, seed=seed)
    except Exception as e:
        return {"problem": pname, "method": meth, "budget": budget, "seed": seed, "error": f"{type(e).__name__}: {str(e)[:120]}"}
    res = {"problem": pname, "method": meth, "budget": budget, "seed": seed, "evaluations": d["evaluations"], "seconds": round(time.time() - t, 2)}
    if p.get("n_obj", 1) == 1:
        fs = p["f_star"]
        b = d["best"]
        res["best"] = b["objectives"][0] if b and b["feasible"] else None
        res["gap_pct"] = abs(res["best"] - fs) / abs(fs) * 100 if res["best"] is not None else None
        hit = next((i + 1 for i, v in enumerate(d["best_so_far"]) if v is not None and abs(v - fs) <= 0.01 * abs(fs)), None)
        res["evals_to_1pct"] = hit
        res["first_feasible"] = None if d["first_feasible_evaluation"] is None else d["first_feasible_evaluation"] + 1
    else:
        F = [r["objectives"] for r in d["pareto"]]
        hv_star = p.get("hv_star") or O.hypervolume(bnh_true_front(), p["ref"])
        res["hv"] = O.hypervolume(F, p["ref"]) if F else 0.0
        res["hv_ratio"] = res["hv"] / hv_star
        res["front_size"] = len(F)
    return res


def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--procs", type=int, default=2)
    ap.add_argument("--extra-path", default="")
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--problems", default="", help="comma list: run only these problems")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    seeds = range(1 if a.quick else a.seeds)
    jobs = []
    for pn in SO:
        for m in SO_METHODS:
            jobs += [(pn, m, 200, s, a.extra_path) for s in seeds]
        for m in ("de", "cmaes"):
            jobs += [(pn, m, LONG, s, a.extra_path) for s in seeds]
    for pn, m, b in [("bnh", "nsga2", 200), ("bnh", "bo", 100), ("bnh", "nsga2", 2000), ("bnh", "random", 200), ("bnh", "optuna_nsga2", 200),
                     ("zdt1", "nsga2", 200), ("zdt1", "bo", 200), ("zdt1", "random", 200), ("zdt1", "nsga2", 20000), ("zdt1", "optuna_nsga2", 200)]:
        jobs += [(pn, m, b, s, a.extra_path) for s in seeds]
    if a.problems:
        jobs = [j for j in jobs if j[0] in a.problems.split(",")]
    jobs.sort(key=lambda j: j[1] not in ("bo", "optuna_gp"))           # slow ones first
    t0 = time.time()
    if a.procs > 1:
        from multiprocessing import get_context
        with get_context("spawn").Pool(a.procs) as pool:
            rows = []
            for r in pool.imap_unordered(one, jobs):
                rows.append(r)
                print(json.dumps(r), flush=True)
    else:
        rows = [one(j) for j in jobs]
    json.dump({"rows": rows, "seconds": round(time.time() - t0, 1)}, open(os.path.join(a.out, "bench_optimize2.json"), "w"), indent=1)
    print(tables(rows))


def merge(paths):
    """rows of several result files; a later file replaces the earlier rows of the same problem"""
    rows = []
    for p in paths:
        new = json.load(open(p))["rows"]
        probs = {r["problem"] for r in new}
        rows = [r for r in rows if r["problem"] not in probs] + new
    return rows


def tables(rows):
    from phlasma.cad.optimize2_problems import PROBLEMS
    L = []
    groups = {}
    for r in rows:
        groups.setdefault((r["problem"], r["method"], r["budget"]), []).append(r)
    L += ["| problem | published f* | method | budget | median best | median gap % | runs within 1 % | median evals to 1 % | median first feasible | median s |", "|---|---|---|---|---|---|---|---|---|---|"]
    for pn in SO:
        for (p, m, b), rs in sorted(groups.items(), key=lambda kv: (kv[0][2], kv[0][1])):
            if p != pn:
                continue
            if any("error" in r for r in rs):
                L.append(f"| {p} | {PROBLEMS[p]['f_star']:.6g} | {m} | {b} | unavailable: {rs[0].get('error', '')[:60]} | | | | | |")
                continue
            bests = [r["best"] for r in rs]
            mb = med([x if x is not None else math.inf for x in bests]) if any(x is not None for x in bests) else None
            hits = sum(1 for r in rs if r["evals_to_1pct"] is not None)
            e1 = med([r["evals_to_1pct"] if r["evals_to_1pct"] is not None else math.inf for r in rs]) if hits else None
            mg = med([r["gap_pct"] if r["gap_pct"] is not None else math.inf for r in rs])
            ff = med([r["first_feasible"] for r in rs])
            L.append(f"| {p} | {PROBLEMS[p]['f_star']:.6g} | {m} | {b} | " + ("none feasible" if mb is None else ("inf" if mb == math.inf else f"{mb:.6g}")) +
                     f" | {'-' if mg is None or mg == math.inf else f'{mg:.3g}'} | {hits}/{len(rs)} | " + ("-" if e1 is None else ("> budget" if e1 == math.inf else f"{e1:g}")) +
                     f" | {'-' if ff is None else f'{ff:g}'} | {med([r['seconds'] for r in rs]):.3g} |")
    L += ["", "| problem | method | budget | median hypervolume / true | min | median front size | median s |", "|---|---|---|---|---|---|---|"]
    for (p, m, b), rs in sorted(groups.items()):
        if p in SO:
            continue
        if any("error" in r for r in rs):
            L.append(f"| {p} | {m} | {b} | unavailable | | | |")
            continue
        L.append(f"| {p} | {m} | {b} | {med([r['hv_ratio'] for r in rs]):.4f} | {min(r['hv_ratio'] for r in rs):.4f} | {med([r['front_size'] for r in rs]):g} | {med([r['seconds'] for r in rs]):.3g} |")
    return "\n".join(L)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--tables":
        print(tables(merge(sys.argv[2:])))
    else:
        main()
