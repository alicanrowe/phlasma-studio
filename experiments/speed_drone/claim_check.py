"""Check the public claim (4 x 900 KV motors, 12S, 6 in props, 578 km/h) against the same judge, without copying its airframe.
For the stated powertrain it sweeps what the claim leaves open (prop pitch, motor size, pack capacity, ESC rating) and reports the
best top speed under realistic current limits, then what current it would take to reach 578 km/h.
The body is PHLASMA's own DART fuselage; the claim's body is not modelled. Under this model's assumptions only."""
import json
import os

import numpy as np

from . import flight as F
from . import geometry as G

HERE = os.path.dirname(os.path.abspath(__file__))


def sweep(esc_a, cmax, label):
    best = None
    F.NV = 64
    for mc in (1, 2, 3):
        for pd in (1.6, 1.9, 2.2):
            for cap in (1300, 2000, 3000):
                for beta in (10, 20):
                    P = dict(L=640, rmax=52, S=12, cap=cap, kv=900, mc=mc, Dp_in=6.0, pd=pd, beta=beta, o=0.3, esc_a=esc_a)
                    # pack C limit override through a bigger virtual capacity is not allowed: cmax scales the limit
                    F_lim = cmax
                    r = _eval(P, cmax)
                    if r and (best is None or r["vtop_kmh"] > best["vtop_kmh"]):
                        best = dict(vtop_kmh=r["vtop_kmh"], mc=mc, pd=pd, cap=cap, beta=beta, Mtip=float(r["Mtip_top"]), I_motor=float(r["I_top"]),
                                    Itot=float(r["Itot_peak"]), mass=r["mass"], pel_kw=float(r["Pel_top"]) / 1000)
    F.NV = 112
    return dict(label=label, **best)


def _eval(P, cmax):
    # the judge limits at min(120C, 4 * esc); emulate other C ratings by scaling capacity inside the limit only
    old = F.operate
    def op(P_, V, psi, *a, **k):
        P2 = dict(P_); P2["_cmax"] = cmax
        return old(P2, V, psi, *a, **k)
    F.operate = op
    try:
        r = F.evaluate(P)
    finally:
        F.operate = old
    return r if r.get("ok") else None


if __name__ == "__main__":
    out = dict(claim="4 x 900 KV, 12S, 6 in props, 578 km/h (578 km/h = 160.6 m/s)")
    out["rows"] = [sweep(80, 120, "ESC 80 A per motor, pack 120C (this project's limits)"),
                   sweep(150, 300, "no practical limit: ESC 150 A per motor, pack 300C")]
    json.dump(out, open(os.path.join(HERE, "results", "claim_check.json"), "w"), indent=1, default=float)
    print(json.dumps(out, indent=1, default=float))
