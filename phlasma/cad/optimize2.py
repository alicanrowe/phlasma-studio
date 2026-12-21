"""`phlasma cad optimize2 study.json`: sample-efficient, constrained, mixed-integer, multi-objective search over a design's parameters, with pluggable backends.

One problem interface for every backend:
  variables   continuous ("float", optional log scale or step), integer ("int") and categorical ("cat", a list of choices). Every backend works in the unit cube;
              an integer or categorical coordinate is decoded by equal-width bins, so a point is always a legal design.
  objectives  one or more, all minimised (mass, cost, the negative of the worst margin ratio ...).
  constraints inequalities g <= 0, by name. From verify rows a row with margin m and need n becomes g = (n - m) / n (feasible when the margin meets its need), see `rows_to_constraints`.
Every evaluation is cached by its decoded parameters (an integer coordinate that rounds to a point already judged costs nothing), the budget counts distinct designs judged,
batches run on a process pool (`n_jobs`), and every backend is seeded so a rerun gives the same trace.

Backends (`method`), all built in on numpy and scipy unless marked:
  de       scipy differential evolution with the static penalty of `optimize_free` (f + 1e3 x violation): the baseline, as the existing verb does it.
  cmaes    (mu/mu_w, lambda)-CMA-ES (Hansen, arXiv:1604.00772, 2016/2023) with IPOP restarts, Deb's feasibility ranking for constraints, and a lower bound on the
           standard deviation of integer coordinates (the idea of CMA-ES with margin, Hamano et al. GECCO 2022, simplified).
  bo       Gaussian-process Bayesian optimisation: Matern-5/2 ARD kernel with the dimension-scaled log-normal lengthscale prior of Hvarfner et al. (ICML 2024),
           Yeo-Johnson output warping (as HEBO, Cowen-Rivers et al. JAIR 2022), log expected improvement (Ament et al. NeurIPS 2023) plus the log probability of feasibility from one
           GP per constraint (Gardner et al. 2014, the same sum Optuna's GPSampler uses), ParEGO random Chebyshev scalarisation for several objectives (Knowles 2006),
           and Kriging-believer batches when `n_jobs` > 1.
  nsga2    NSGA-II (Deb et al. 2002) with constrained domination, SBX crossover and polynomial mutation.
  random   scrambled Sobol points (the floor every method must beat).
  tpe, optuna_gp, optuna_cmaes, optuna_nsga2   Optuna samplers (MIT; optional, `pip install optuna`).
  pycma    pycma (BSD; optional, `pip install cma`) with its augmented-Lagrangian constraint handling.
  auto     bo for one objective at budgets up to 300 and up to 20 variables, else cmaes; for several objectives bo (ParEGO) up to 300 evaluations, else nsga2.
Outputs: optimize2.json (best, Pareto front, trace), trace.csv, pareto.csv, optimize2.md. See docs/benchmarks/optimize2.md for the measured comparison.
"""
import copy
import csv
import json
import math
import os
import time

import numpy as np

from ..core.jobs import BadJob

BUILTIN = ("de", "cmaes", "bo", "nsga2", "random")
OPTIONAL = {"tpe": "optuna", "optuna_gp": "optuna", "optuna_cmaes": "optuna", "optuna_nsga2": "optuna", "pycma": "cma"}
SINGLE_OBJECTIVE = ("de", "cmaes", "pycma", "optuna_cmaes")


# ----------------------------------------------------------------------------------------------------------------- search space

class Space:
    """variables -> unit cube and back. specs: [{name, type: float|int|cat, low, high, log, step, choices}]"""

    def __init__(self, specs):
        self.specs = [self._norm(s) for s in specs]
        if not self.specs:
            raise BadJob("optimize2: no variables")
        self.names = [s["name"] for s in self.specs]
        self.n = len(self.specs)
        self.bins = np.array([s.get("_bins", 0) for s in self.specs], int)       # 0 = continuous
        self.discrete = self.bins > 0
        self.spacing = np.where(self.discrete, 1.0 / np.maximum(self.bins, 1), 0.0)

    @staticmethod
    def _norm(s):
        s = dict(s)
        t = s.get("type") or ("cat" if "choices" in s else "int" if s.get("int") else "float")
        s["type"] = t
        if t == "cat":
            if not s.get("choices"):
                raise BadJob(f"optimize2: categorical {s.get('name')} needs choices")
            s["_bins"] = len(s["choices"])
        elif t == "int":
            s["low"], s["high"] = int(s["low"]), int(s["high"])
            s["_bins"] = s["high"] - s["low"] + 1
        else:
            s["low"], s["high"] = float(s["low"]), float(s["high"])
            if s.get("step"):
                s["_bins"] = int(math.floor((s["high"] - s["low"]) / float(s["step"]) + 1e-9)) + 1
            if s.get("log") and s["low"] <= 0:
                raise BadJob(f"optimize2: log-scale variable {s['name']} needs low > 0")
        if t != "cat" and not s["high"] >= s["low"]:
            raise BadJob(f"optimize2: variable {s.get('name')} has high < low")
        return s

    @classmethod
    def from_free(cls, free):
        """optimize_free's {"a": [lo, hi]} plus {"n": {"low": 1, "high": 9, "int": true}}, {"wire": {"choices": [...]}}, {"t": {"low", "high", "step"}}"""
        specs = []
        for k, v in free.items():
            if isinstance(v, (list, tuple)):
                specs.append({"name": k, "type": "float", "low": v[0], "high": v[1]})
            else:
                specs.append({"name": k, **v})
        return cls(specs)

    def decode(self, u):
        out = {}
        for s, x in zip(self.specs, np.clip(np.asarray(u, float), 0.0, 1.0)):
            b = s.get("_bins", 0)
            if b:
                i = min(int(math.floor(x * b)), b - 1)
                if s["type"] == "cat":
                    out[s["name"]] = s["choices"][i]
                elif s["type"] == "int":
                    out[s["name"]] = s["low"] + i
                else:
                    out[s["name"]] = round(s["low"] + i * float(s["step"]), 12)
            elif s.get("log"):
                out[s["name"]] = float(math.exp(math.log(s["low"]) + x * (math.log(s["high"]) - math.log(s["low"]))))
            else:
                out[s["name"]] = float(s["low"] + x * (s["high"] - s["low"]))
        return out

    def encode(self, params):
        u = np.zeros(self.n)
        for j, s in enumerate(self.specs):
            v = params[s["name"]]
            b = s.get("_bins", 0)
            if s["type"] == "cat":
                u[j] = (s["choices"].index(v) + 0.5) / b
            elif s["type"] == "int":
                u[j] = (int(v) - s["low"] + 0.5) / b
            elif b:
                u[j] = (round((float(v) - s["low"]) / float(s["step"])) + 0.5) / b
            elif s.get("log"):
                u[j] = (math.log(v) - math.log(s["low"])) / max(math.log(s["high"]) - math.log(s["low"]), 1e-300)
            else:
                u[j] = (float(v) - s["low"]) / max(s["high"] - s["low"], 1e-300)
        return np.clip(u, 0.0, 1.0)

    def snap(self, u):
        """unit-cube point(s) moved to the centre of their integer/categorical/step bins (what the design actually is)"""
        U = np.clip(np.array(u, float), 0.0, 1.0)
        if self.discrete.any():
            d = self.discrete
            b = self.bins[d]
            U[..., d] = (np.minimum(np.floor(U[..., d] * b), b - 1) + 0.5) / b
        return U

    def key(self, params):
        return tuple(float(f"{v:.10g}") if isinstance(v, float) else v for v in (params[k] for k in self.names))


def rows_to_constraints(rows, floor=1.0):
    """verify rows [{name, margin, required, ok}] -> {name: g}, g = (need - margin) / need <= 0 when the row meets need = required x floor; a row that fails its own
    pass flag while its margin looks fine still counts as violated (g >= 1e-3)"""
    g = {}
    for r in rows:
        need = max(float(r["required"]) * floor, 1e-9)
        m = float(r["margin"])
        v = (need - m) / need if math.isfinite(m) else -1.0
        if not r.get("ok", True):
            v = max(v, 1e-3)
        g[r["name"]] = max(g.get(r["name"], -math.inf), v)
    return g


# ----------------------------------------------------------------------------------------------------------------- evaluation

def _call(fn, params):
    try:
        out = fn(params)
        return {"objectives": out.get("objectives"), "constraints": out.get("constraints", {}), "extra": out.get("extra")}
    except Exception as e:      # a design the judge cannot build is infeasible and says why
        return {"error": f"{type(e).__name__}: {str(e)[:200]}"}


def _start_pool(n):
    """a spawn pool (no fork of a process that may hold OCP or BLAS threads). Spawned workers re-import the parent's __main__ unless told not to, and `python -m phlasma`'s
    __main__ runs the CLI unguarded, so the main module's spec and file are hidden while the workers start (the judge lives in an importable module, never in __main__)."""
    import multiprocessing as mp
    import sys
    from concurrent.futures import ProcessPoolExecutor
    main = sys.modules.get("__main__")
    saved = {k: getattr(main, k) for k in ("__spec__", "__file__") if main is not None and hasattr(main, k)}
    try:
        for k in saved:
            if k == "__spec__":
                main.__spec__ = None
            else:
                delattr(main, k)
        pool = ProcessPoolExecutor(n, mp_context=mp.get_context("spawn"))
        list(pool.map(_noop_arg, range(n)))                            # all workers start now, while the main module is hidden
    finally:
        for k, v in saved.items():
            setattr(main, k, v)
    return pool


def _noop_arg(_):
    return 0


class Evaluator:
    """budgeted, cached, optionally parallel evaluation of fn(params) -> {"objectives": [..] | float, "constraints": [..] | {name: g}}"""

    def __init__(self, fn, space, n_obj, budget, n_jobs=1, constraint_names=None, max_proposals=None, log=None):
        self.fn, self.space, self.n_obj, self.budget = fn, space, int(n_obj), int(budget)
        self.n_jobs = max(1, int(n_jobs))
        self.cache, self.trace = {}, []
        self.cnames = list(constraint_names or [])
        self.proposals = 0
        self.max_proposals = int(max_proposals or max(50 * self.budget, 2000))
        self.log = log or (lambda *a, **k: None)
        self._pool = None

    @property
    def left(self):
        return self.budget - len(self.trace)

    def exhausted(self):
        return self.left <= 0 or self.proposals >= self.max_proposals

    def _pool_map(self, items):
        if self.n_jobs <= 1 or len(items) <= 1:
            return [_call(self.fn, p) for p in items]
        if self._pool is None:
            self._pool = _start_pool(self.n_jobs)
        import functools
        return list(self._pool.map(functools.partial(_call, self.fn), items))

    def close(self):
        if self._pool is not None:
            self._pool.shutdown()
            self._pool = None

    def _record(self, params, raw):
        if "error" in raw:
            objs = [math.inf] * self.n_obj
            cons = {"build": 1.0}
        else:
            o = raw["objectives"]
            objs = [float(x) for x in (o if isinstance(o, (list, tuple, np.ndarray)) else [o])]
            if len(objs) != self.n_obj:
                raise BadJob(f"optimize2: the judge returned {len(objs)} objectives, the problem declares {self.n_obj}")
            c = raw["constraints"]
            cons = {f"c{i}": float(v) for i, v in enumerate(c)} if isinstance(c, (list, tuple, np.ndarray)) else {k: float(v) for k, v in (c or {}).items()}
            if self.cnames and "build" in self.cnames:
                cons.setdefault("build", -1.0)
        for k in cons:
            if k not in self.cnames:
                self.cnames.append(k)
        viol = sum(max(0.0, v) for v in cons.values()) + (10.0 if "error" in raw else 0.0)
        feas = viol <= 1e-9 and all(math.isfinite(x) for x in objs)
        rec = {"i": len(self.trace), "params": params, "objectives": objs, "constraints": cons, "violation": viol, "feasible": feas}
        if "error" in raw:
            rec["error"] = raw["error"]
        if raw.get("extra") is not None:
            rec["extra"] = raw["extra"]
        return rec

    def batch(self, U):
        """judge the unit-cube points U (rows); returns one record per row, None once the budget is spent. Duplicates and cached points are free."""
        U = np.atleast_2d(np.asarray(U, float))
        self.proposals += len(U)
        params = [self.space.decode(u) for u in U]
        keys = [self.space.key(p) for p in params]
        todo, seen = [], set()
        for k, p in zip(keys, params):
            if k not in self.cache and k not in seen and len(todo) < self.left:
                todo.append((k, p))
                seen.add(k)
        if todo:
            raws = self._pool_map([p for _, p in todo])
            for (k, p), raw in zip(todo, raws):
                rec = self._record(p, raw)
                self.cache[k] = rec
                self.trace.append(rec)
        return [self.cache.get(k) for k in keys]

    def best(self):
        """single objective: the best feasible record, else the least violated"""
        if not self.trace:
            return None
        return min(self.trace, key=so_key)

    def cvec(self, rec):
        return np.array([rec["constraints"].get(k, -1.0) for k in self.cnames], float)


def so_key(rec):
    if rec is None:
        return (2, 0.0)
    if rec["feasible"]:
        return (0, rec["objectives"][0])
    return (1, rec["violation"])


# ----------------------------------------------------------------------------------------------------------------- Pareto tools

def nondominated(F):
    """indices of the nondominated rows of F (minimisation)"""
    F = np.asarray(F, float)
    if F.ndim == 2 and F.shape[1] == 2:                          # sort sweep, O(n log n)
        o = np.lexsort((F[:, 1], F[:, 0]))
        keep, best = [], math.inf
        for i in o:
            if F[i, 1] < best:
                keep.append(int(i))
                best = F[i, 1]
        return sorted(keep)
    keep = []
    for i in range(len(F)):
        dom = np.all(F <= F[i], axis=1) & np.any(F < F[i], axis=1)
        if not dom.any():
            keep.append(i)
    return keep


def hypervolume(F, ref):
    """exact hypervolume of the points F (minimisation) dominated region bounded by ref: sweep in 2-D, slicing (HSO) above"""
    F = np.asarray([f for f in np.asarray(F, float) if np.all(f < ref)], float)
    if len(F) == 0:
        return 0.0
    ref = np.asarray(ref, float)
    if F.shape[1] == 1:
        return float(ref[0] - F[:, 0].min())
    F = F[nondominated(F)]
    if F.shape[1] == 2:
        F = F[np.argsort(F[:, 0])]
        hv, prev = 0.0, ref[1]
        for f1, f2 in F:
            if f2 < prev:
                hv += (ref[0] - f1) * (prev - f2)
                prev = f2
        return float(hv)
    F = F[np.argsort(F[:, -1])]
    hv = 0.0
    for i in range(len(F)):
        top = F[i + 1, -1] if i + 1 < len(F) else ref[-1]
        if top > F[i, -1]:
            hv += hypervolume(F[: i + 1, :-1], ref[:-1]) * (top - F[i, -1])
    return float(hv)


def pareto_records(trace):
    feas = [r for r in trace if r["feasible"]]
    if not feas:
        return []
    idx = nondominated([r["objectives"] for r in feas])
    return sorted((feas[i] for i in idx), key=lambda r: r["objectives"])


# ----------------------------------------------------------------------------------------------------------------- backends

def _sobol(n, d, rng):
    from scipy.stats import qmc
    m = int(2 ** math.ceil(math.log2(max(n, 2))))
    return qmc.Sobol(d, scramble=True, seed=rng).random(m)[:n]


def run_random(ev, space, rng, opts):
    while not ev.exhausted():
        ev.batch(_sobol(min(max(ev.left, 1), 64), space.n, rng))


def run_de(ev, space, rng, opts):
    """the existing verb's search: scipy DE, static penalty f + penalty x violation, Sobol start, no polish"""
    from scipy.optimize import differential_evolution
    if ev.n_obj > 1:
        raise BadJob("optimize2: method de is single-objective; use nsga2 or bo for several objectives")
    pen = float(opts.get("penalty", 1e3))
    popsize = max(6, int(opts.get("popsize", 8)))

    def val(rec):
        if rec is None:
            return 1e30
        f = rec["objectives"][0]
        return (f if math.isfinite(f) else 1e6) + pen * rec["violation"]

    def workers(func, xs):
        xs = list(xs)
        return [val(r) for r in ev.batch(np.array(xs))]

    maxiter = max(1, ev.budget // (popsize * space.n) + 2)
    differential_evolution(lambda x: val(ev.batch(x)[0]), [(0.0, 1.0)] * space.n, seed=int(rng.integers(2 ** 31)), popsize=popsize, maxiter=maxiter, tol=0.0, atol=0.0,
                           polish=False, init="sobol", updating="deferred", workers=workers, callback=lambda *a, **k: ev.exhausted())


def run_cmaes(ev, space, rng, opts):
    """(mu/mu_w, lambda)-CMA-ES, IPOP restarts, Deb ranking, repaired box bounds, std floor on integer coordinates"""
    if ev.n_obj > 1:
        raise BadJob("optimize2: method cmaes is single-objective; use nsga2 or bo for several objectives")
    n = space.n
    lam = int(opts.get("popsize") or 4 + int(3 * math.log(n)))
    sigma0 = float(opts.get("sigma0", 0.3))
    floor_frac = float(opts.get("int_std_floor", 0.25))
    first = True
    while not ev.exhausted():
        mu = lam // 2
        w = np.log(mu + 0.5) - np.log(np.arange(1, mu + 1))
        w /= w.sum()
        mueff = 1.0 / np.sum(w ** 2)
        cc = (4 + mueff / n) / (n + 4 + 2 * mueff / n)
        cs = (mueff + 2) / (n + mueff + 5)
        c1 = 2 / ((n + 1.3) ** 2 + mueff)
        cmu = min(1 - c1, 2 * (mueff - 2 + 1 / mueff) / ((n + 2) ** 2 + mueff))
        damps = 1 + 2 * max(0.0, math.sqrt((mueff - 1) / (n + 1)) - 1) + cs
        chin = math.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n))
        m = np.full(n, 0.5) if first and "x0" not in opts else (np.asarray(opts["x0"], float) if first else rng.uniform(0.1, 0.9, n))
        first = False
        sigma = sigma0
        C, pc, ps = np.eye(n), np.zeros(n), np.zeros(n)
        B, D = np.eye(n), np.ones(n)
        best, stall, idle, g = (3, 0.0), 0, 0, 0
        stall_max = 10 + int(30 * n / lam)
        while not ev.exhausted():
            g += 1
            Z = rng.standard_normal((lam, n))
            Y = Z @ (B * D).T
            X = np.clip(m + sigma * Y, 0.0, 1.0)
            n0 = len(ev.trace)
            recs = ev.batch(X)
            idle = idle + 1 if len(ev.trace) == n0 else 0
            if all(r is None for r in recs):
                break
            order = sorted(range(lam), key=lambda i: so_key(recs[i]))
            Ysel = (X[order[:mu]] - m) / sigma
            m_old = m
            m = m + sigma * (w @ Ysel)
            Cih = (B / D) @ B.T
            ps = (1 - cs) * ps + math.sqrt(cs * (2 - cs) * mueff) * (Cih @ (m - m_old) / sigma)
            hsig = np.linalg.norm(ps) / math.sqrt(1 - (1 - cs) ** (2 * g)) / chin < 1.4 + 2 / (n + 1)
            pc = (1 - cc) * pc + hsig * math.sqrt(cc * (2 - cc) * mueff) * (m - m_old) / sigma
            C = (1 - c1 - cmu) * C + c1 * (np.outer(pc, pc) + (1 - hsig) * cc * (2 - cc) * C) + cmu * (Ysel.T * w) @ Ysel
            sigma *= math.exp(min(1.0, (cs / damps) * (np.linalg.norm(ps) / chin - 1)))
            C = (C + C.T) / 2
            for j in np.where(space.discrete)[0]:            # margin: keep an integer coordinate able to move to its neighbour bin
                lo = floor_frac * space.spacing[j] / sigma
                if C[j, j] < lo * lo:
                    C[j, j] = lo * lo
            Dsq, B = np.linalg.eigh(C)
            # eigenvector signs are arbitrary and differ between LAPACK builds/CPUs; fix them (largest-magnitude
            # component positive) so a seeded run draws the same samples on every machine
            B = B * np.where(B[np.abs(B).argmax(axis=0), np.arange(B.shape[1])] < 0, -1.0, 1.0)
            D = np.sqrt(np.maximum(Dsq, 1e-20))
            k = so_key(recs[order[0]])
            if k < best:
                best, stall = k, 0
            else:
                stall += 1
            if sigma * D.max() < 1e-7 or stall > stall_max or idle > 5 or D.max() > 1e7 * D.min():
                break
        lam *= 2 if opts.get("ipop", True) else 1


def _crowding(F):
    n, M = F.shape
    d = np.zeros(n)
    for k in range(M):
        o = np.argsort(F[:, k])
        d[o[0]] = d[o[-1]] = np.inf
        span = F[o[-1], k] - F[o[0], k]
        if span > 0 and n > 2:
            d[o[1:-1]] += (F[o[2:], k] - F[o[:-2], k]) / span
    return d


def _fronts(recs):
    """constrained-domination fronts (Deb 2002): feasible beats infeasible, less violation beats more, then Pareto dominance"""
    n = len(recs)
    F = np.array([r["objectives"] for r in recs], float)
    F = np.where(np.isfinite(F), F, 1e300)
    V = np.array([r["violation"] for r in recs])
    feas = np.array([r["feasible"] for r in recs])
    dom = np.zeros((n, n), bool)
    for i in range(n):
        pd = np.all(F[i] <= F, axis=1) & np.any(F[i] < F, axis=1)
        dom[i] = np.where(feas[i] & feas, pd, np.where(feas[i] & ~feas, True, np.where(~feas[i] & ~feas, V[i] < V, False)))
    cnt = dom.sum(axis=0)
    fronts, rank = [], np.zeros(n, int)
    cur = list(np.where(cnt == 0)[0])
    r = 0
    while cur:
        fronts.append(cur)
        rank[cur] = r
        nxt = []
        for i in cur:
            for j in np.where(dom[i])[0]:
                cnt[j] -= 1
                if cnt[j] == 0:
                    nxt.append(j)
        cur, r = nxt, r + 1
    return fronts, rank, F


def _sbx(P1, P2, eta, rng, prob=0.9):
    """bounded simulated binary crossover in the unit cube (Deb and Agrawal 1995, as in Deb's NSGA-II reference code): each pair crosses with probability prob,
    each variable with probability 1/2, children kept inside the bounds by the bounded spread factor, and swapped with probability 1/2"""
    C1, C2 = P1.copy(), P2.copy()
    n_pair, n = P1.shape
    for k in range(n_pair):
        if rng.random() > prob:
            continue
        for j in range(n):
            if rng.random() > 0.5 or abs(P1[k, j] - P2[k, j]) < 1e-14:
                continue
            y1, y2 = min(P1[k, j], P2[k, j]), max(P1[k, j], P2[k, j])
            u = rng.random()
            out = []
            for dist in (y1, 1.0 - y2):
                beta = 1.0 + 2.0 * dist / (y2 - y1)
                alpha = 2.0 - beta ** -(eta + 1.0)
                bq = (u * alpha) ** (1.0 / (eta + 1.0)) if u <= 1.0 / alpha else (1.0 / (2.0 - u * alpha)) ** (1.0 / (eta + 1.0))
                out.append(bq)
            c1 = min(max(0.5 * ((y1 + y2) - out[0] * (y2 - y1)), 0.0), 1.0)
            c2 = min(max(0.5 * ((y1 + y2) + out[1] * (y2 - y1)), 0.0), 1.0)
            if rng.random() < 0.5:
                c1, c2 = c2, c1
            C1[k, j], C2[k, j] = c1, c2
    return C1, C2


def _poly_mutation(x, eta, rng, space):
    """bounded polynomial mutation (Deb and Goyal 1996, NSGA-II reference code), each variable with probability 1/n; an integer coordinate moves at least one bin"""
    x = x.copy()
    n = len(x)
    for j in range(n):
        if rng.random() >= 1.0 / n:
            continue
        y = x[j]
        u = rng.random()
        mp = 1.0 / (eta + 1.0)
        if u < 0.5:
            val = 2 * u + (1 - 2 * u) * (1 - y) ** (eta + 1)
            dq = val ** mp - 1
        else:
            val = 2 * (1 - u) + 2 * (u - 0.5) * y ** (eta + 1)
            dq = 1 - val ** mp
        if space.discrete[j] and abs(dq) < space.spacing[j]:
            dq = math.copysign(space.spacing[j], dq if dq != 0 else rng.random() - 0.5)
        x[j] = min(max(y + dq, 0.0), 1.0)
    return x


def run_nsga2(ev, space, rng, opts):
    N = int(opts.get("popsize", 40))
    N += N % 2
    n = space.n
    eta_c, eta_m = float(opts.get("eta_c", 15)), float(opts.get("eta_m", 20))
    X = _sobol(N, n, rng)
    R = ev.batch(X)
    pop = [(x, r) for x, r in zip(X, R) if r is not None]
    while not ev.exhausted() and pop:
        fronts, rank, F = _fronts([r for _, r in pop])
        crowd = np.zeros(len(pop))
        for fr in fronts:
            crowd[fr] = _crowding(F[fr])

        def pick():
            a, b = rng.integers(len(pop), size=2)
            if rank[a] != rank[b]:
                return a if rank[a] < rank[b] else b
            return a if crowd[a] >= crowd[b] else b
        P1 = np.array([pop[pick()][0] for _ in range(N // 2)])
        P2 = np.array([pop[pick()][0] for _ in range(N // 2)])
        C1, C2 = _sbx(P1, P2, eta_c, rng)
        kids = [_poly_mutation(c, eta_m, rng, space) for c in np.vstack([C1, C2])]
        Q = np.array(kids[:N])
        RQ = ev.batch(Q)
        allp = pop + [(x, r) for x, r in zip(Q, RQ) if r is not None]
        seen, uniq = set(), []                                       # a decoded duplicate takes no second seat
        for x, r in allp:
            k = space.key(r["params"])
            if k not in seen:
                seen.add(k)
                uniq.append((x, r))
        fronts, rank, F = _fronts([r for _, r in uniq])
        new = []
        for fr in fronts:
            if len(new) + len(fr) <= N:
                new += fr
            else:
                cd = _crowding(F[fr])
                new += [fr[i] for i in np.argsort(-cd)[: N - len(new)]]
                break
        pop = [uniq[i] for i in new]


# -------- Gaussian process for bo

SQ5 = math.sqrt(5.0)


def _matern(X1, X2, ls, sf2):
    D = (X1[:, None, :] - X2[None, :, :]) / ls
    r2 = np.sum(D * D, axis=-1)
    r = np.sqrt(np.maximum(r2, 0.0))
    return sf2 * (1 + SQ5 * r + 5.0 / 3.0 * r2) * np.exp(-SQ5 * r), D, r


class GP:
    """zero-mean GP, Matern 5/2 ARD, MAP hyperparameters (log-normal lengthscale prior mu = sqrt2 + ln(d)/2, sigma = sqrt3: Hvarfner et al. 2024)"""

    def __init__(self, X, y, theta=None, fit=True, warp=True):
        from scipy import stats
        self.X = np.asarray(X, float)
        y = np.asarray(y, float)
        self.d = self.X.shape[1]
        self.lam = None
        if warp and len(y) >= 4 and np.ptp(y) > 0:
            z = (y - y.mean()) / y.std()
            try:
                yt, self.lam = stats.yeojohnson(z)
            except Exception:
                yt, self.lam = z, None
            self._wmu, self._wsd = y.mean(), y.std()
            y = yt
        else:
            self._wmu, self._wsd = 0.0, 1.0
        self.mu, self.sd = y.mean(), (y.std() if y.std() > 0 else 1.0)
        self.y = (y - self.mu) / self.sd
        self.pmu, self.psd = math.sqrt(2) + 0.5 * math.log(self.d), math.sqrt(3)
        if theta is None:
            theta = np.r_[np.full(self.d, self.pmu - self.psd ** 2 * 0.5), 0.0, math.log(1e-4)]
        self.theta = np.asarray(theta, float)
        if fit:
            self.fit()
        self._factor()

    def transform(self, v):
        """an objective value in the model's units (for incumbents / thresholds)"""
        from scipy import stats
        v = np.asarray(v, float)
        if self.lam is not None:
            z = (v - self._wmu) / self._wsd
            v = stats.yeojohnson(z, lmbda=self.lam)
        return (v - self.mu) / self.sd

    def _nll(self, th):
        d = self.d
        ls, sf2, sn2 = np.exp(th[:d]), math.exp(th[d]), math.exp(th[d + 1]) + 1e-8
        K, D, r = _matern(self.X, self.X, ls, sf2)
        n = len(self.y)
        Kn = K + sn2 * np.eye(n)
        try:
            L = np.linalg.cholesky(Kn)
        except np.linalg.LinAlgError:
            return 1e10, np.zeros_like(th)
        a = np.linalg.solve(L.T, np.linalg.solve(L, self.y))
        nll = 0.5 * self.y @ a + np.log(np.diag(L)).sum() + 0.5 * n * math.log(2 * math.pi)
        Li = np.linalg.solve(L, np.eye(n))
        W = Li.T @ Li - np.outer(a, a)
        g = np.zeros_like(th)
        base = 5.0 / 3.0 * sf2 * (1 + SQ5 * r) * np.exp(-SQ5 * r)
        for k in range(d):
            g[k] = 0.5 * np.sum(W * (base * D[:, :, k] ** 2))
        g[d] = 0.5 * np.sum(W * K)
        g[d + 1] = 0.5 * np.trace(W) * (sn2 - 1e-8)
        lp = th[:d] - self.pmu
        nll += 0.5 * np.sum(lp ** 2) / self.psd ** 2 + 0.5 * (th[d] / 2.0) ** 2
        g[:d] += lp / self.psd ** 2
        g[d] += th[d] / 4.0
        return nll, g

    def fit(self):
        from scipy.optimize import minimize
        d = self.d
        bounds = [(math.log(1e-3), math.log(1e2))] * d + [(math.log(1e-2), math.log(1e2)), (math.log(1e-8), math.log(1e-1))]
        starts = [self.theta, np.r_[np.full(d, self.pmu - self.psd ** 2 * 0.5), 0.0, math.log(1e-4)]]
        best = None
        for s in starts:
            try:
                r = minimize(self._nll, np.clip(s, [b[0] for b in bounds], [b[1] for b in bounds]), jac=True, method="L-BFGS-B", bounds=bounds, options={"maxiter": 60})
                if best is None or r.fun < best.fun:
                    best = r
            except Exception:
                pass
        if best is not None:
            self.theta = best.x

    def _factor(self):
        d = self.d
        self.ls, self.sf2, self.sn2 = np.exp(self.theta[:d]), math.exp(self.theta[d]), math.exp(self.theta[d + 1]) + 1e-8
        K, _, _ = _matern(self.X, self.X, self.ls, self.sf2)
        jit = 0.0
        while True:
            try:
                self.L = np.linalg.cholesky(K + (self.sn2 + jit) * np.eye(len(self.y)))
                break
            except np.linalg.LinAlgError:
                jit = max(jit * 10, 1e-8)
        from scipy.linalg import solve_triangular
        self.Li = solve_triangular(self.L, np.eye(len(self.y)), lower=True)
        self.a = self.Li.T @ (self.Li @ self.y)

    def predict(self, Xs):
        Ks, _, _ = _matern(np.asarray(Xs, float), self.X, self.ls, self.sf2)
        mu = Ks @ self.a
        v = self.Li @ Ks.T
        var = np.maximum(self.sf2 - np.sum(v * v, axis=0), 1e-12)
        return mu, np.sqrt(var)

    def believe(self, x, value_model_units):
        """Kriging believer: the same hyperparameters, one fantasised observation more"""
        g = copy.copy(self)
        g.X = np.vstack([self.X, x])
        g.y = np.r_[self.y, value_model_units]
        g._factor()
        return g


def log_ei(mu, s, best):
    """log expected improvement for minimisation, stable far into the tail (Ament et al. 2023)"""
    from scipy.special import erfcx, ndtr
    z = (best - mu) / s
    out = np.empty_like(z)
    hi = z > -1.0
    zh = z[hi]
    out[hi] = np.log(np.maximum(np.exp(-0.5 * zh * zh) / math.sqrt(2 * math.pi) + zh * ndtr(zh), 1e-300))
    zl = z[~hi]
    t = np.maximum(1 - np.sqrt(np.pi / 2) * (-zl) * erfcx(-zl / math.sqrt(2)), 1e-300)
    lt = np.where(zl > -1e3, np.log(t), -2 * np.log(-zl))
    out[~hi] = -0.5 * zl * zl - 0.5 * math.log(2 * math.pi) + lt
    return out + np.log(s)


class blas_threads:
    """BLAS on one thread while the GP works: its matrices are small (n <= a few hundred), and a multi-threaded OpenBLAS spinning between thousands of tiny calls was measured
    14x slower here (Branin, 40 evaluations: 27 s against 1.9 s). Uses threadpoolctl when installed, else OpenBLAS's own setter through ctypes; does nothing when neither is found."""

    def __init__(self, n=1):
        self.n, self._restore = n, []

    def __enter__(self):
        try:
            from threadpoolctl import threadpool_limits
            self._tp = threadpool_limits(self.n)
            return self
        except ImportError:
            self._tp = None
        try:
            import ctypes
            paths = sorted({ln.split()[-1] for ln in open("/proc/self/maps") if "openblas" in ln.lower() and ".so" in ln})
            for pth in paths:
                lib = ctypes.CDLL(pth)
                for get, put in (("scipy_openblas_get_num_threads64_", "scipy_openblas_set_num_threads64_"), ("openblas_get_num_threads64_", "openblas_set_num_threads64_"),
                                 ("scipy_openblas_get_num_threads", "scipy_openblas_set_num_threads"), ("openblas_get_num_threads", "openblas_set_num_threads")):
                    if hasattr(lib, get) and hasattr(lib, put):
                        old = getattr(lib, get)()
                        getattr(lib, put)(self.n)
                        self._restore.append((getattr(lib, put), old))
                        break
        except Exception:
            pass
        return self

    def __exit__(self, *a):
        if self._tp is not None:
            self._tp.restore_original_limits()
        for put, old in self._restore:
            try:
                put(old)
            except Exception:
                pass
        return False


def run_bo(ev, space, rng, opts):
    with blas_threads(1):
        _run_bo(ev, space, rng, opts)


def _run_bo(ev, space, rng, opts):
    from scipy.optimize import minimize
    from scipy.special import log_ndtr
    n = space.n
    n_init = int(opts.get("n_init") or min(max(2 * n + 2, 6), max(ev.budget // 3, 2)))
    q = int(opts.get("batch", ev.n_jobs))
    n_cand = int(opts.get("n_candidates", 1024))
    refit_every = int(opts.get("refit_every", 3))
    ev.batch(space.snap(_sobol(n_init, n, rng)))
    thetas, it = {}, 0
    while not ev.exhausted():
        it += 1
        recs = list(ev.trace)
        X = np.array([space.encode(r["params"]) for r in recs])
        Fo = np.array([r["objectives"] for r in recs], float)
        if ev.n_obj > 1:                                             # ParEGO: a random augmented Chebyshev weighting each iteration
            ok = np.all(np.isfinite(Fo), axis=1)
            lo, hi = Fo[ok].min(axis=0), Fo[ok].max(axis=0)
            Fn = (np.where(np.isfinite(Fo), Fo, hi) - lo) / np.maximum(hi - lo, 1e-12)
            lamb = rng.dirichlet(np.ones(ev.n_obj))
            y = np.max(Fn * lamb, axis=1) + 0.05 * Fn @ lamb
        else:
            y = Fo[:, 0].copy()
        fin = np.isfinite(y)
        y[~fin] = y[fin].max() if fin.any() else 0.0
        feas = np.array([r["feasible"] for r in recs])
        refit = (it % refit_every == 0) or len(recs) < 30
        gp = GP(X, y, theta=thetas.get("f"), fit=refit or "f" not in thetas)
        thetas["f"] = gp.theta
        cgps = []
        if ev.cnames:
            G = np.array([ev.cvec(r) for r in recs])
            for j, name in enumerate(ev.cnames):
                gj = G[:, j]
                if np.ptp(gj) <= 0:
                    if gj[0] > 0:
                        cgps.append(("const_bad", None))
                    continue
                cg = GP(X, gj, theta=thetas.get(name), fit=refit or name not in thetas, warp=False)
                thetas[name] = cg.theta
                cgps.append((name, cg))
        best_f = gp.transform(np.min(y[feas])) if feas.any() else None

        def acq(U, models=None):
            g_, cg_ = models or (gp, cgps)
            a = np.zeros(len(U))
            if best_f is not None:
                mu, s = g_.predict(U)
                a += log_ei(mu, s, best_f)
            for name, c in cg_:
                if c is None:
                    a += -50.0
                    continue
                mu, s = c.predict(U)
                thr = (0.0 - c.mu) / c.sd
                a += log_ndtr((thr - mu) / s)
            return a
        chosen = []
        models = (gp, cgps)
        for _ in range(max(1, min(q, ev.left))):
            C = [_sobol(n_cand, n, rng)]
            top = sorted(range(len(recs)), key=lambda i: so_key(recs[i]))[:5]
            for i in top:
                for sc in (0.02, 0.08, 0.2):
                    C.append(np.clip(X[i] + sc * rng.standard_normal((n_cand // 16, n)), 0, 1))
            C = space.snap(np.vstack(C))
            keys = set(ev.cache) | {space.key(space.decode(c)) for c in chosen}
            av = acq(C, models)
            fresh = []
            for i in np.argsort(-av):                                # the best candidates that are not already judged
                if space.key(space.decode(C[i])) not in keys:
                    fresh.append(i)
                    if len(fresh) == 3:
                        break
            if not fresh:
                break
            cont = ~space.discrete
            best_x, best_a = C[fresh[0]], av[fresh[0]]
            if cont.any():
                for i in fresh:
                    x0 = C[i].copy()

                    def nf(xc, x0=x0):                               # value and forward-difference gradient in one batched call
                        h = 1e-6
                        Xb = np.repeat(x0[None, :], 1 + len(xc), axis=0)
                        Xb[:, cont] = xc
                        Xb[np.arange(1, 1 + len(xc)), np.where(cont)[0]] += h
                        a = -acq(Xb, models)
                        return a[0], (a[1:] - a[0]) / h
                    try:
                        r = minimize(nf, x0[cont], jac=True, method="L-BFGS-B", bounds=[(0, 1 - 1e-6)] * int(cont.sum()), options={"maxiter": 30})
                        x = x0.copy()
                        x[cont] = r.x
                        x = space.snap(x)
                        if -r.fun > best_a and space.key(space.decode(x)) not in keys:
                            best_x, best_a = x, -r.fun
                    except Exception:
                        pass
            chosen.append(best_x)
            if q > 1:                                                # Kriging believer for the next point of the batch
                g_, cg_ = models
                mu, _ = g_.predict(best_x[None, :])
                models = (g_.believe(best_x[None, :], mu), [(nm, c.believe(best_x[None, :], c.predict(best_x[None, :])[0]) if c is not None else None) for nm, c in cg_])
        if not chosen:
            break
        ev.batch(np.array(chosen))


def run_optuna(ev, space, rng, opts, method):
    try:
        import optuna
    except ImportError:
        raise BadJob(f"optimize2: method {method} needs optuna (MIT licence): pip install optuna. Built-in alternatives: " + ", ".join(BUILTIN))
    import warnings
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    warnings.filterwarnings("ignore", category=getattr(optuna.exceptions, "ExperimentalWarning", Warning))
    seed = int(rng.integers(2 ** 31))
    cn = list(opts.get("_constraint_names") or [])
    cf = (lambda t: t.user_attrs["c"]) if cn else None
    if method == "tpe":
        s = optuna.samplers.TPESampler(seed=seed, constraints_func=cf, multivariate=True, n_startup_trials=int(opts.get("n_init", 10)))
    elif method == "optuna_gp":
        s = optuna.samplers.GPSampler(seed=seed, constraints_func=cf, n_startup_trials=int(opts.get("n_init", 10)))
    elif method == "optuna_cmaes":
        s = optuna.samplers.CmaEsSampler(seed=seed, with_margin=bool(space.discrete.any()))
    else:
        s = optuna.samplers.NSGAIISampler(seed=seed, constraints_func=cf, population_size=int(opts.get("popsize", 40)))
    st = optuna.create_study(sampler=s, directions=["minimize"] * ev.n_obj)
    dists = {}
    for sp in space.specs:
        if sp["type"] == "cat":
            dists[sp["name"]] = optuna.distributions.CategoricalDistribution(sp["choices"])
        elif sp["type"] == "int":
            dists[sp["name"]] = optuna.distributions.IntDistribution(sp["low"], sp["high"])
        else:
            dists[sp["name"]] = optuna.distributions.FloatDistribution(sp["low"], sp["high"], log=bool(sp.get("log")), step=sp.get("step"))
    q = max(1, ev.n_jobs)
    while not ev.exhausted():
        trials = [st.ask(dists) for _ in range(q)]
        recs = ev.batch(np.array([space.encode(t.params) for t in trials]))
        for t, r in zip(trials, recs):
            if r is None:
                st.tell(t, state=optuna.trial.TrialState.FAIL)
                continue
            if cn:
                t.set_user_attr("c", [r["constraints"].get(k, -1.0) + (10.0 if "error" in r else 0.0) for k in cn])
            vals = [v if math.isfinite(v) else 1e300 for v in r["objectives"]]
            st.tell(t, vals if ev.n_obj > 1 else vals[0])


def run_pycma(ev, space, rng, opts):
    try:
        import cma
    except ImportError:
        raise BadJob("optimize2: method pycma needs pycma (BSD licence): pip install cma. Built-in alternative: cmaes")
    if ev.n_obj > 1:
        raise BadJob("optimize2: method pycma is single-objective")
    cn = list(opts.get("_constraint_names") or [])

    def rec_of(x):
        return ev.batch(np.asarray(x)[None, :])[0]
    f = (lambda x: (lambda r: 1e300 if r is None else (r["objectives"][0] if math.isfinite(r["objectives"][0]) else 1e300))(rec_of(x)))
    o = {"bounds": [0, 1], "seed": int(rng.integers(1, 2 ** 31)), "verbose": -9, "verb_log": 0, "verb_disp": 0, "maxfevals": ev.max_proposals}
    if space.discrete.any():
        o["integer_variables"] = [int(j) for j in np.where(space.discrete)[0]]
    while not ev.exhausted():
        x0 = rng.uniform(0.2, 0.8, space.n) if ev.trace else np.full(space.n, 0.5)
        es = cma.CMAEvolutionStrategy(list(x0), float(opts.get("sigma0", 0.3)), o)
        if cn:
            cfun = cma.ConstrainedFitnessAL(f, lambda x: [(rec_of(x) or {"constraints": {}})["constraints"].get(k, -1.0) for k in cn])
        while not es.stop() and not ev.exhausted():
            Xs = es.ask()
            ev.batch(np.clip(np.array(Xs), 0, 1))
            if cn:
                es.tell(Xs, [cfun(np.clip(x, 0, 1)) for x in Xs])
                cfun.update(es)
            else:
                es.tell(Xs, [f(np.clip(x, 0, 1)) for x in Xs])


# ----------------------------------------------------------------------------------------------------------------- driver

def choose(method, n_obj, n_var, budget):
    if method != "auto":
        return method
    if n_obj > 1:
        return "bo" if budget <= 300 else "nsga2"
    return "bo" if budget <= 300 and n_var <= 20 else "cmaes"


def minimize_problem(fn, variables, n_obj=1, method="auto", budget=100, seed=0, n_jobs=1, constraint_names=None, options=None, log=None):
    """run one search. fn(params) -> {"objectives", "constraints"}; variables: Space or spec list. Returns the result document (see write_outputs)."""
    space = variables if isinstance(variables, Space) else Space(variables)
    opts = dict(options or {})
    meth = choose(method, n_obj, space.n, budget)
    if meth not in BUILTIN and meth not in OPTIONAL:
        raise BadJob(f"optimize2: unknown method {meth!r}; built in: {', '.join(BUILTIN)}; optional: {', '.join(OPTIONAL)}")
    if n_obj > 1 and meth in SINGLE_OBJECTIVE:
        raise BadJob(f"optimize2: method {meth} is single-objective; use nsga2, bo or optuna_nsga2 for {n_obj} objectives")
    rng = np.random.default_rng(int(seed))
    ev = Evaluator(fn, space, n_obj, budget, n_jobs=n_jobs, constraint_names=constraint_names, max_proposals=opts.get("max_proposals"), log=log)
    t0 = time.time()
    try:
        if meth in ("tpe", "optuna_gp", "optuna_cmaes", "optuna_nsga2") or meth == "pycma":
            if constraint_names is None and ev.cnames == []:          # the constraint names are needed up front: judge the centre point first
                ev.batch(np.full((1, space.n), 0.5))
            opts["_constraint_names"] = list(ev.cnames)
            run_pycma(ev, space, rng, opts) if meth == "pycma" else run_optuna(ev, space, rng, opts, meth)
        else:
            {"de": run_de, "cmaes": run_cmaes, "bo": run_bo, "nsga2": run_nsga2, "random": run_random}[meth](ev, space, rng, opts)
    finally:
        ev.close()
    return result_doc(ev, space, meth, method, seed, budget, n_obj, time.time() - t0)


def result_doc(ev, space, meth, asked, seed, budget, n_obj, seconds):
    best_so, best_trace, first_feas = None, [], None
    for r in ev.trace:
        if r["feasible"] and first_feas is None:
            first_feas = r["i"]
        if r["feasible"] and (best_so is None or r["objectives"][0] < best_so):
            best_so = r["objectives"][0]
        best_trace.append(best_so)
    best = ev.best()
    front = pareto_records(ev.trace)
    return {"method": meth, "method_asked": asked, "seed": int(seed), "budget": int(budget), "evaluations": len(ev.trace), "proposals": ev.proposals, "seconds": round(seconds, 3),
            "variables": [{k: v for k, v in s.items() if not k.startswith("_")} for s in space.specs], "n_objectives": n_obj, "constraint_names": list(ev.cnames),
            "feasible_found": first_feas is not None, "first_feasible_evaluation": first_feas, "best": best if n_obj == 1 else None,
            "pareto": front, "best_so_far": best_trace, "trace": ev.trace}


def write_outputs(doc, out, stem="optimize2"):
    os.makedirs(out, exist_ok=True)
    jp = os.path.join(out, stem + ".json")
    json.dump(doc, open(jp, "w"), indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o))
    names = [v["name"] for v in doc["variables"]]
    cn = doc["constraint_names"]
    hdr = ["i"] + names + [f"objective_{k}" for k in range(doc["n_objectives"])] + [f"g[{c}]" for c in cn] + ["violation", "feasible", "best_so_far", "error"]

    def row(r, bsf):
        return [r["i"]] + [r["params"][k] for k in names] + list(r["objectives"]) + [r["constraints"].get(c, "") for c in cn] + [r["violation"], int(r["feasible"]), "" if bsf is None else bsf, r.get("error", "")]
    tp = os.path.join(out, "trace.csv")
    with open(tp, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(hdr)
        for r, b in zip(doc["trace"], doc["best_so_far"]):
            w.writerow(row(r, b))
    pp = os.path.join(out, "pareto.csv")
    with open(pp, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(hdr)
        for r in doc["pareto"]:
            w.writerow(row(r, None))
    return {"json": jp, "trace_csv": tp, "pareto_csv": pp}


# ----------------------------------------------------------------------------------------------------------------- the verb

class DesignJudge:
    """the judge of `optimize_free`, as a picklable callable for the process pool: rebuild the feature-tree design, re-evaluate the manifest's rows (and the clash stage),
    return the objectives and one constraint per row. Clash rows are pooled into one constraint (the worst pair), because which pairs appear depends on the candidate."""

    def __init__(self, man_path, objectives, floor=1.0, clash_in_loop=True, clash_n=5):
        self.man_path, self.objectives, self.floor = man_path, list(objectives), float(floor)
        self.clash_in_loop, self.clash_n = bool(clash_in_loop), int(clash_n)
        self._loaded = None

    def __getstate__(self):
        d = dict(self.__dict__)
        d["_loaded"] = None
        return d

    def _load(self):
        if self._loaded is None:
            man = json.load(open(self.man_path))
            mdir = os.path.dirname(self.man_path)
            dj = json.load(open(man["design"] if os.path.isabs(man["design"]) else os.path.join(mdir, man["design"])))
            self._loaded = (man, mdir, dj)
        return self._loaded

    def __call__(self, params):
        from . import design as DS
        from .optimize import evaluate, clash_rows, part_mass_kg
        man, mdir, dj = self._load()
        mech, _ = DS.build_design(dj, {**man.get("params", {}), **params})
        rows = evaluate({**man, "_dir": mdir}, mech, set())
        crow = []
        if man["stages"].get("clash") and self.clash_in_loop:
            crow = clash_rows(mech, man["stages"]["clash"], self.clash_n)
        g = rows_to_constraints(rows, self.floor)
        cl = [r for r in crow if r["name"].startswith("clash ")]
        other = rows_to_constraints([r for r in crow if not r["name"].startswith("clash ")], self.floor)
        g.update(other)
        g["clash (worst moving pair)"] = max(rows_to_constraints(cl, 1.0).values()) if cl else -1.0
        g["build"] = -1.0
        graded = [r for r in rows if not r["name"].startswith("halfplane ")]          # pass/fail rows (fits, function, clash, halfplane) carry no graded margin
        worst = min((r["margin"] / max(r["required"] * self.floor, 1e-9) for r in graded if math.isfinite(r["margin"])), default=math.inf)
        vals = []
        for o in self.objectives:
            if o == "mass":
                vals.append(part_mass_kg(mech, None))
            elif o in ("margin", "min_margin"):
                vals.append(-min(worst, 1e3))
            else:
                raise BadJob(f"optimize2: unknown objective {o!r} (mass, min_margin)")
        return {"objectives": vals, "constraints": g, "extra": {"worst_margin_ratio": worst}}


def optimize2(job, out, log, **opts):
    """`phlasma cad optimize2 study.json`: the study format of optimize_free (manifest with a "design", "free", "margin_floor", "seed", "max_evaluations", "clash_in_loop",
    "clash_n") plus "method" (de | cmaes | bo | nsga2 | random | auto, or tpe / optuna_gp / optuna_cmaes / optuna_nsga2 / pycma when installed), "objectives" (default ["mass"];
    ["mass", "min_margin"] gives a Pareto front of mass against the worst margin ratio), "n_jobs" (process pool, default 1) and "options" (backend settings).
    "free" may give an integer ({"low", "high", "int": true}), a stepped value ({"low", "high", "step"}) or a categorical ({"choices": [...]}) as well as optimize_free's [lo, hi]."""
    base = job.get("_dir", ".")
    mp = job["manifest"] if os.path.isabs(job["manifest"]) else os.path.join(base, job["manifest"])
    if not os.path.exists(mp):
        raise BadJob(f"optimize2: no manifest at {mp}")
    man = json.load(open(mp))
    if "design" not in man:
        raise BadJob("optimize2: the manifest needs a feature-tree \"design\" (as optimize_free)")
    space = Space.from_free(job["free"])
    objectives = list(job.get("objectives", ["mass"]))
    judge = DesignJudge(mp, objectives, job.get("margin_floor", 1.0), job.get("clash_in_loop", True), job.get("clash_n", 5))
    doc = minimize_problem(judge, space, n_obj=len(objectives), method=job.get("method", "auto"), budget=int(job.get("max_evaluations", 200)), seed=int(job.get("seed", 0)),
                           n_jobs=int(job.get("n_jobs", 1)), options=job.get("options"), log=log)
    doc["objectives"] = objectives
    doc["manifest"] = mp
    files = write_outputs(doc, out)
    b = doc["best"]
    L = [f"# optimize2: {job.get('name', man.get('name', ''))}", "",
         f"Method {doc['method']} (asked: {doc['method_asked']}), seed {doc['seed']}: {doc['evaluations']} designs built and judged in {doc['seconds']} s. " +
         ("Feasible design found." if doc["feasible_found"] else "NO FEASIBLE DESIGN in the bounds and budget."), ""]
    if b is not None and b["feasible"]:
        L += ["Best: " + ", ".join(f"{k} = {v}" for k, v in b["params"].items()) + "; " + ", ".join(f"{o} {v:.6g}" for o, v in zip(objectives, b["objectives"])) + ".", ""]
    if len(objectives) > 1:
        heads = ["mass kg" if o == "mass" else "worst margin ratio" for o in objectives]
        L += [f"Pareto front ({len(doc['pareto'])} feasible nondominated designs; the worst margin ratio is maximised, stored negated in the JSON):", "",
              "| " + " | ".join(space.names + heads) + " |", "|" + "---|" * (space.n + len(objectives))]
        L += ["| " + " | ".join([f"{r['params'][k]:.4g}" if isinstance(r["params"][k], float) else str(r["params"][k]) for k in space.names] +
                                [f"{(-v if o != 'mass' else v):.4g}" for o, v in zip(objectives, r["objectives"])]) + " |" for r in doc["pareto"]]
    if b is not None:
        L += ["", "| constraint | g (<= 0 passes) |", "|---|---|"] + [f"| {k} | {v:.4g} |" for k, v in b["constraints"].items()]
    L += ["", "Every row is the manifest's own judge; the search never moved a requirement. Nothing was built or tested."]
    open(os.path.join(out, "optimize2.md"), "w").write("\n".join(L))
    files["report"] = os.path.join(out, "optimize2.md")
    return {"outputs": files, "checks": {"feasible_optimum": {"pass": bool(doc["feasible_found"])}},
            "metrics": {"method": doc["method"], "evaluations": doc["evaluations"], "best": b["params"] if b is not None and b["feasible"] else None,
                        "objectives": b["objectives"] if b is not None and b["feasible"] else None, "pareto_size": len(doc["pareto"])}}
