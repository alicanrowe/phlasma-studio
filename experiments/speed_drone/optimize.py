"""Goal-backwards generation: differential evolution over the airframe, propulsion and pack, scored by the flight judge.
Objective: highest top speed, with a penalty on every requirement whose nominal margin is under its target. The Monte Carlo
judge (flight.monte_carlo) then decides whether the winner really passes."""
import json
import os
import sys
import time

import numpy as np
from scipy.optimize import differential_evolution

from . import flight as F
from . import geometry as G

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = ["S", "cap", "kv", "mc", "Dp_in", "pd", "beta", "o", "L", "rmax"]
BOUNDS = [(8, 14.49), (900, 2800), (550, 1500), (0.5, 4.49), (4.8, 7.4), (1.3, 2.2), (6, 32), (0, 1), (440, 820), (30, 62)]
TARGET = {"R1": 1.0, "R2": 1.06, "R3": 1.06, "R4": 1.0, "R5": 1.04, "R6": 1.12, "R7": 1.04, "R8": 1.05, "R9": 1.06, "R10": 1.04}


def decode(x):
    P = {k: float(v) for k, v in zip(NAMES, x)}
    P["S"] = int(round(P["S"])); P["mc"] = int(round(P["mc"])); P["cap"] = float(round(P["cap"] / 50) * 50); P["esc_a"] = 80.0
    return P


_REQ = json.load(open(os.path.join(HERE, "requirements.json")))


def objective(x):
    P = decode(x)
    try:
        est = G.estimate(P)
        r = F.evaluate(P, est)
    except Exception:
        return 1e4
    if not r.get("ok"):
        return 1e4
    m = F.checks(r, _REQ)
    pen = sum(max(0.0, TARGET[k] - m[k]) for k in TARGET if k != "R1")
    pen += 0.4 * max(0.0, 1.06 - m["R1"])
    return -r["vtop_kmh"] + 3000.0 * pen


def run(maxiter=32, pop=12, seed=1, workers=4):
    F.NV = 48
    t0 = time.time()
    res = differential_evolution(objective, BOUNDS, maxiter=maxiter, popsize=pop, seed=seed, workers=workers, updating="deferred",
                                 tol=1e-6, polish=False, init="sobol")
    F.NV = 112
    P = decode(res.x)
    return P, res.fun, time.time() - t0


if __name__ == "__main__":
    P, f, dt = run()
    json.dump(dict(params=P, objective=f, seconds=dt), open(os.path.join(HERE, "results", "optimum.json"), "w"), indent=1)
    print(P, f, dt)
