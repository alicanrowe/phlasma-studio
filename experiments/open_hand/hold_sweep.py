"""Held-out sweep: share of randomized objects (radius 22 to 36 mm, friction 0.4 to 1.2, 4 mm placement error) lifted and held, by weight and tendon force.
Tendon force = motor torque / pulley radius (12 mm, from the part's published 25 mm class pulley, an estimate). XM430-W350 stall 4.1 N.m (datasheet)."""
import numpy as np, json, multiprocessing as mp, hand_env as H
RP = 0.012; STALL = 4.1; W = [1, 2, 4, 6, 8, 10, 12, 14, 18, 24]; FRAC = [0.1, 0.2, 0.4, 0.7, 1.0]; N = 40; _h = None
def job(a):
    global _h
    fr, w, i = a
    if _h is None: _h = H.Hand()
    r = H.rollout(_h, lambda o: np.ones(3), fr * STALL / RP, np.random.default_rng(20000 + i), mass=w / 9.81); return (fr, w, i, r["ok"])
if __name__ == "__main__":
    res = mp.Pool(4).map(job, [(f, w, i) for f in FRAC for w in W for i in range(N)]); out = {}
    for f in FRAC: out[f"{f*STALL:.2f} N.m ({f:.0%} of stall)"] = {f"{w} N": round(float(np.mean([r[3] for r in res if r[0] == f and r[1] == w])), 2) for w in W}
    json.dump(out, open("hold_sweep.json", "w"), indent=1)
    for k, v in out.items(): print(k, v)
