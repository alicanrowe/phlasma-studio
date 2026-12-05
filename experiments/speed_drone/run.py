"""Whole pipeline for the DART speed platform: optimum -> B-rep -> measured estimate -> Monte Carlo judge -> evidence record
(sealed) -> STEP AP242 hand-off for NX -> textless renders -> data for the HTML sheet.
    python -m experiments.speed_drone.run            (after optimize.py has written results/optimum.json)
"""
import copy
import json
import math
import os
import sys
import time

import numpy as np

from . import flight as F
from . import geometry as G

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "results")


def cad_estimate(P, parts):
    """re-measure mass and wetted area from the real B-rep and overwrite the analytic estimate"""
    est = G.estimate(P)
    fus = parts["fuselage"]
    outer_area = sum(f.area for f in fus.faces()) / 2.0            # shell has two skins: use half of the total face area
    pyl = [v for k, v in parts.items() if k.startswith("pylon")]
    pod = [v for k, v in parts.items() if k.startswith("pod")]
    m_f = fus.volume * G.RHO_CF * 1.08 + 18.0
    m_p = sum(v.volume for v in pyl) * G.RHO_CF * 1.25
    wet_p = sum(sum(f.area for f in v.faces()) / 2.0 for v in pyl)
    wet_pod = sum(sum(f.area for f in v.faces()) for v in pod)
    e = dict(est)
    e.update(m_fus=m_f, m_pyl=m_p, m_struct=m_f + m_p, S_wet_fus=outer_area * 1e-6, S_wet=(outer_area + wet_p + wet_pod) * 1e-6)
    return est, e


def main():
    os.makedirs(OUT, exist_ok=True)
    req = json.load(open(os.path.join(HERE, "requirements.json")))
    P = json.load(open(os.path.join(OUT, "optimum.json")))["params"]
    t0 = time.time()
    parts = G.build(P)
    est0, est = cad_estimate(P, parts)
    nom0 = F.evaluate(P, est0)
    nom = F.evaluate(P, est)
    mc = F.monte_carlo(P, req, n=300)
    # re-run the MC on the CAD-measured estimate
    rng = np.random.default_rng(0)
    res = []
    for i in range(300):
        sc = dict(ksc=rng.normal(1, 0.15), kct=rng.normal(1, 0.07), kcp=rng.normal(1, 0.07), Rb=max(rng.normal(1, 0.2), 0.5),
                  kcl=rng.normal(1, 0.08), m=rng.normal(1, 0.04), sigma=max(rng.normal(380e6, 60e6), 100e6))
        res.append(F.checks(F.evaluate(P, est, sc), req))
    mc = {k: dict(p_pass=float(np.mean([x[k] >= 1 for x in res])), margin_median=float(np.median([x[k] for x in res])),
                  margin_p1=float(np.percentile([x[k] for x in res], 1))) for k in res[0]}
    vt = []
    for i in range(300):
        sc = dict(ksc=rng.normal(1, 0.15), kct=rng.normal(1, 0.07), kcp=rng.normal(1, 0.07), Rb=max(rng.normal(1, 0.2), 0.5),
                  kcl=rng.normal(1, 0.08), m=rng.normal(1, 0.04))
        vt.append(F.evaluate(P, est, sc)["vtop_kmh"])
    out = dict(params=P, nominal_estimate=nom0, nominal_cad_measured=nom, monte_carlo=mc,
               vtop_kmh=dict(p5=float(np.percentile(vt, 5)), p50=float(np.percentile(vt, 50)), p95=float(np.percentile(vt, 95))),
               geometry={k: v for k, v in est.items() if k not in ("hubs",)}, seconds=time.time() - t0)
    json.dump(out, open(os.path.join(OUT, "judge.json"), "w"), indent=1, default=float)
    print(json.dumps({k: v for k, v in out.items() if k in ("vtop_kmh", "seconds")}, indent=1))
    print(json.dumps({k: (round(v["p_pass"], 2), round(v["margin_median"], 2)) for k, v in mc.items()}))
    return parts, P, out


if __name__ == "__main__":
    main()
