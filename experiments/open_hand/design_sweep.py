"""Design sensitivity of the sim hold limit (the judge's use of the hand sim): joint moment-arm ratio and return-spring stiffness, 40 % of stall, 8 N weight."""
import numpy as np, json, multiprocessing as mp, hand_env as H
RP, STALL, N = 0.012, 4.1, 40; _h = {}
def job(a):
    r2, k, i = a
    if (r2, k) not in _h: _h[(r2, k)] = H.Hand(r1=0.008, r2=r2, k1=k, k2=k * 0.67)
    r = H.rollout(_h[(r2, k)], lambda o: np.ones(3), 0.4 * STALL / RP, np.random.default_rng(30000 + i), mass=8 / 9.81); return (r2, k, i, r["ok"])
if __name__ == "__main__":
    R2 = [0.003, 0.006, 0.008]; K = [0.01, 0.03, 0.06]
    res = mp.Pool(4).map(job, [(a, b, i) for a in R2 for b in K for i in range(N)]); out = {}
    for a in R2:
        for b in K: out[f"distal arm {a*1000:g} mm | spring {b} N.m/rad"] = round(float(np.mean([r[3] for r in res if r[0] == a and r[1] == b])), 2)
    json.dump(out, open("design_sweep.json", "w"), indent=1); [print(k, v) for k, v in out.items()]
