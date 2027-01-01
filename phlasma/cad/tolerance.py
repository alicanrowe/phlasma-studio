"""Tolerance stack-up on the solved models.

`stack(fn, nominal, tol)`: fn(params) -> {output name: number}, solved by the constraint or mate model (a sketch, a design, anything). For each
parameter the sensitivity S = d output / d parameter is taken by central difference on that model, so a loop that closes through a mate or a
sketch constraint is followed, not approximated by a straight chain. Then three answers, all reported:
  worst_case   sum |S_i| t_i                      (linearised; every parameter at its limit in the worst direction), or the largest deviation the full model shows at the
               corners (every parameter at +-t; up to 2^10 corners) and in the Monte Carlo draws when that is larger: at a dead centre S is zero but the output still moves
  rss          sqrt(sum (S_i t_i)^2)              (linearised; statistical, treats each +-t as a 3 sigma bound: Chase and Greenwood, "Design Issues
               in Mechanical Tolerance Analysis", Manufacturing Review 1(1), 1988)
  monte_carlo  n random parameter sets through the full non-linear model: mean, sigma, the 0.135 and 99.865 percent points, and the extremes seen
Distribution: "normal" (sigma = t / 3, truncated at +-t) or "uniform" (+-t). Tolerances are +-t on each named parameter.
"""
import itertools
import math

import numpy as np

from ..core.jobs import BadJob


def sensitivities(fn, nominal, tol, rel_step=1e-4):
    base = fn(dict(nominal))
    S = {o: {} for o in base}
    for p, t in tol.items():
        h = max(abs(t) * 0.01, abs(nominal[p]) * rel_step, 1e-6)
        up, dn = fn({**nominal, p: nominal[p] + h}), fn({**nominal, p: nominal[p] - h})
        for o in base:
            S[o][p] = (up[o] - dn[o]) / (2 * h)
    return base, S


def stack(fn, nominal, tol, n=500, dist="normal", seed=1):
    if not tol or not all(math.isfinite(float(t)) and float(t) >= 0 for t in tol.values()):
        raise BadJob(f"stack-up: tolerances must be given, finite and zero or more, got {tol}")
    base, S = sensitivities(fn, nominal, tol)
    rng = np.random.default_rng(seed)
    names = list(tol)
    draws = []
    for _ in range(int(n)):
        d = {}
        for p in names:
            t = float(tol[p])
            x = rng.uniform(-t, t) if dist == "uniform" else float(np.clip(rng.normal(0, t / 3.0), -t, t))
            d[p] = nominal[p] + x
        draws.append(fn({**nominal, **d}))
    corners = [fn({**nominal, **{p: nominal[p] + sg * float(tol[p]) for p, sg in zip(names, sgs)}}) for sgs in itertools.product((-1, 1), repeat=len(names))] if len(names) <= 10 else []
    out = {}
    for o, b in base.items():
        lin = sum(abs(S[o][p]) * tol[p] for p in names)
        seen = max((abs(d[o] - b) for d in corners + draws), default=0.0)
        wc = seen if seen > lin * (1 + 1e-3) else lin          # the linear sum is kept where the model agrees with it
        sig_scale = (1 / math.sqrt(3)) if dist == "uniform" else (1 / 3.0)
        rss = math.sqrt(sum((S[o][p] * tol[p]) ** 2 for p in names))
        v = np.array([d[o] for d in draws])
        out[o] = {"nominal": b, "sensitivity": {p: S[o][p] for p in names}, "worst_case": wc, "rss": rss,
                  "rss_sigma": rss * sig_scale, "monte_carlo": {"n": int(n), "mean": float(v.mean()), "sigma": float(v.std(ddof=1)),
                                                               "p0135": float(np.percentile(v, 0.135)), "p99865": float(np.percentile(v, 99.865)),
                                                               "min": float(v.min()), "max": float(v.max())},
                  "contribution_pct": {p: (100.0 * (S[o][p] * tol[p]) ** 2 / (rss ** 2) if rss > 0 else 0.0) for p in names}}
    return out


def sketch_model(job, outputs):
    """fn for stack(): re-solve a sketch job (named dimensions in job["params"]) and return the listed outputs.
    outputs: {name: {"point": p, "axis": "x"|"y"} or {"distance": [p, q]}}"""
    from . import constraints as K

    def fn(params):
        s = K.from_job(job, params)
        rep = s.solve()
        if rep["status"] == "no_solution":
            raise ValueError("the sketch has no solution at " + repr(params))
        out = {}
        for n, o in outputs.items():
            if "point" in o:
                out[n] = s.get(o["point"])[0 if o.get("axis", "x") == "x" else 1]
            else:
                a, b = (s.get(p) for p in o["distance"])
                out[n] = math.dist(a, b)
        return out
    return fn


def mech_model(mech, base_q, points):
    """fn for stack(): tolerances on joint values (an encoder step, a screw's lead error: parameter name = joint name, added to base_q[joint]),
    output = world position of listed points on the mate-solved mechanism. points: [{"name", "part", "world_point": [x,y,z] at pose "at" (default base_q)}]"""
    import numpy as np
    from . import mates as MT

    locs = []
    for p in points:
        Wp = mech.pose(p.get("at", base_q))[p["part"]]
        locs.append((p["name"], p["part"], np.append((np.linalg.inv(Wp) @ np.array(list(p["world_point"]) + [1.0]))[:3], 1.0)))
    ctx = MT.from_mech(mech)

    def fn(params):
        q = {**base_q, **{k: base_q.get(k, 0.0) + v for k, v in params.items()}}
        a, drivers, gog = ctx
        if MT._drive(a, drivers, mech, q)["status"] == "no_solution":
            raise ValueError("the mate model cannot reach " + repr(q))
        W0 = mech.pose()
        out = {}
        for n, part, pl in locs:
            w = (MT._part_world(a, mech, gog, W0, part) @ pl)[:3]
            for i, ax in enumerate("xyz"):
                out[f"{n}_{ax}"] = float(w[i])
        return out
    return fn
