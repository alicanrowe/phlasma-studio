"""Benchmarks behind docs/benchmarks/topopt.md. Simulation only, nothing built.
Run: OMP_NUM_THREADS=1 PYTHONPATH=. python tools/bench_topopt.py [speed2d|cantilever3d|all]   (cantilever3d takes about 5 min on one core)
Prints one JSON object per benchmark."""
import json
import sys
import time

import numpy as np

from phlasma.cad import topopt as T


def speed2d(n=20):
    """MBB 300x100, rmin 4, density filter, no projection: the top99neo Table 3 configuration (Ferrari & Sigmund 2020)."""
    out = {}
    for upd in ("oc", "mma"):
        tp = T.TopOpt(T.problem_from_job({"shape": [300, 100], "preset": "mbb", "volfrac": 0.5, "rmin": 4.0, "filter_bc": "dirichlet"}))
        t = time.perf_counter()
        T.optimize(tp, update=upd, tol=0, max_iter=n, projection=None)
        dt = time.perf_counter() - t
        out[upd] = {"it_per_s": round(n / dt, 3), "s_per_it": round(dt / n, 4), "solve_s_per_it": round(tp.stats["solve_s"] / n, 4)}
    return {"bench": "speed2d_300x100", **out}


def cantilever3d(load="z", iters=100):
    """top3D125 cantilever (Ferrari & Sigmund 2020 Sec. 4, Fig. 8b): 48x24x24, volfrac 0.12, rmin sqrt(3), volume-preserving Heaviside (ft=3)
    with beta = 2 fixed, zero-Neumann filter edge, 100 redesign steps, OC. Published c = 3993.7. Assumed (not stated in the paper text):
    penal 3, move 0.2, load direction z (vertical) on the free-end edge at z = 0."""
    prob = T.problem_from_job({"shape": [48, 24, 24], "preset": "cantilever3d", "volfrac": 0.12, "rmin": 3 ** 0.5, "filter_bc": "neumann"})
    tp = T.TopOpt(prob)
    t = time.perf_counter()
    r = T.optimize(tp, update="oc", tol=0, max_iter=iters, projection={"beta0": 2, "beta_max": 2, "eta": "vp"})
    dt = time.perf_counter() - t
    h = r["history"]
    return {"bench": "cantilever3d_48x24x24", "c_iter100": h[-1]["c"], "published": 3993.7, "rel_err": abs(h[-1]["c"] - 3993.7) / 3993.7,
            "volume": float(r["xp"].mean()), "Mnd": T.grayness(r["xp"]), "seconds": round(dt, 1), "s_per_it": round(dt / iters, 3),
            "solver": tp.solver, "cg_iters_mean": float(np.mean(tp.stats["cg_iters"])), "mg_setup_s": round(tp.stats["amg_setup_s"], 1)}


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("speed2d", "all"):
        print(json.dumps(speed2d()))
    if what in ("cantilever3d", "all"):
        print(json.dumps(cantilever3d()))
