"""Benchmarks behind docs/benchmarks/topopt.md. Simulation only, nothing built.
Run: OMP_NUM_THREADS=1 PYTHONPATH=. python tools/bench_topopt.py [speed2d|cantilever3d|neo3d|neo2d|all]
(cantilever3d about 5 min on one core; neo3d 2-3 min per case, 6 cases; neo2d about 8-12 min per case, 2 cases)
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


def neo3d(bc="neumann", listing="dtu", beta=2.0, penal_cnt=(1, 1, 25, 0.25), beta_cnt=(1, 1, 25, 2.0)):
    """Fig. 8b/8c of Ferrari & Sigmund 2020 with the published loop (T.optimize_neo, a reimplementation of top3D125):
    top3D125(48,24,24,0.12,3,sqrt(3),3,ftBC,0.5,beta,0.2,100). nelx..rmin, ft=3 and 100 steps are from the paper (Sec. 5); penal 3, eta 0.5,
    move 0.2 are the DTU download page's example call (which itself uses 24x12x12, ft=1, beta=1); beta 2 is top99neo's example and the frame
    example's value. Published: Neumann c = 3993.7, Dirichlet c = 4074.3. The DTU file has continuation off (maxPar = 1); the arXiv listing has
    penalCnt {1,3,25,0.25}, betaCnt {1,2,25,2}, which are inactive for penal 3 / beta 2."""
    prob = T.problem_from_job({"shape": [48, 24, 24], "preset": "cantilever3d", "volfrac": 0.12, "rmin": 3 ** 0.5, "filter_bc": bc, "penal": 3})
    tp = T.TopOpt(prob)
    t = time.perf_counter()
    r = T.optimize_neo(tp, ft=3, eta=0.5, beta=beta, move=0.2, maxit=100, listing=listing, penal_cnt=penal_cnt, beta_cnt=beta_cnt)
    dt = time.perf_counter() - t
    pub = 3993.7 if bc == "neumann" else 4074.3
    c = r["history"][-1]["c"]
    return {"bench": "neo3d_48x24x24", "bc": bc, "listing": listing, "beta0": beta, "c_it100": round(c, 2), "published": pub,
            "rel_err": round((c - pub) / pub, 5), "volume": round(r["history"][-1]["vol"], 6), "seconds": round(dt, 1), "solver": tp.solver}


def neo2d(ft=3, maxit=2500, listing="arxiv_v1", bc="dirichlet"):
    """Table 5 rows T1 / T2 of Ferrari & Sigmund 2020 (MBB 300x100, f 0.5, rmin 8.75, p 3; T1 ft=1, T2 ft=3 with beta 2; 2500 iterations,
    stop at ||dx||/sqrt(m) < 1e-6). Call = the DTU page's 2D example top99neo(300,100,0.5,3,8.75,3,'N',0.5,2,0.2,500) with ft and maxit set as in
    Table 5; ftBC 'N' and move 0.2 are taken from that example (Table 5 does not restate them). Published: T1 c = 252.7, T2 c = 246.1.
    Solver: geometric MG-CG (rtol 1e-8), 2x faster here than the direct solve and equal to it to 1e-10 relative after 20 iterations (measured)."""
    prob = T.problem_from_job({"shape": [300, 100], "preset": "mbb", "volfrac": 0.5, "rmin": 8.75, "filter_bc": bc, "penal": 3, "solver": "mgcg"})
    tp = T.TopOpt(prob)
    t = time.perf_counter()
    r = T.optimize_neo(tp, ft=ft, eta=0.5, beta=2.0, move=0.2, maxit=maxit, listing=listing)
    dt = time.perf_counter() - t
    h = r["history"]
    pub = {1: 252.7, 3: 246.1}[ft]
    return {"bench": "neo2d_300x100", "ft": ft, "listing": listing, "bc": bc, "iterations": r["iterations"], "c_final": round(h[-1]["c"], 3), "published": pub,
            "rel_err": round((h[-1]["c"] - pub) / pub, 5), "ch_final": h[-1]["change"], "mND_percent": round(100 * h[-1]["gray"], 4),
            "seconds": round(dt, 1)}


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("speed2d", "all"):
        print(json.dumps(speed2d()))
    if what in ("cantilever3d", "all"):
        print(json.dumps(cantilever3d()))
    if what in ("neo3d", "all"):
        for kw in ({}, {"bc": "dirichlet"}, {"listing": "arxiv", "penal_cnt": (1, 3, 25, 0.25), "beta_cnt": (1, 2, 25, 2.0)},
                   {"listing": "arxiv_v1", "penal_cnt": (1, 3, 25, 0.25), "beta_cnt": (1, 2, 25, 2.0)}, {"beta": 1.0},
                   {"listing": "arxiv", "beta": 1.0, "penal_cnt": (1, 3, 25, 0.25), "beta_cnt": (1, 2, 25, 2.0)}):
            print(json.dumps({**neo3d(**kw), "kw": {k: v for k, v in kw.items()}}))
    if what in ("neo2d", "all"):
        for ft in (1, 3):
            print(json.dumps(neo2d(ft)))
