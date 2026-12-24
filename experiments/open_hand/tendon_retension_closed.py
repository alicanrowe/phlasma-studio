"""Closed-loop retension: instead of a fixed timer, retension when sensed cable tension drops below a fraction of the tension at lift-off.
Compared with the fixed schedules in tendon_retension.json. Same assumptions (creep 0.02, EA 28 kN, tension cap 300 N, 1 hour hold, warp 3600). Simulation only; sensing noise is an assumption."""
import numpy as np, json, multiprocessing as mp
import tendon_hand as TH, tendon_compare as TC
F, WARP, N_EP = 300.0, 3600, 24
_h = {}
def one(a):
    frac, sd, i = a; TH.C_CREEP = 0.02
    if "h" not in _h: _h["h"] = TH.THand(**TC.KW)
    r = TH.rollout(_h["h"], "locked", F, np.random.default_rng(60000 + i), mass=TC.WEIGHT, warp=WARP, trigger_frac=frac, sense_sd=sd)
    return bool(r["ok"]), r.get("retensions", 0), float(r["spool_max_mm"])
if __name__ == "__main__":
    pool = mp.Pool(4); rows = []
    for frac, sd in ((0.95, 0.0), (0.9, 0.0), (0.8, 0.0), (0.9, 0.05), (0.9, 0.15)):
        res = pool.map(one, [(frac, sd, i) for i in range(N_EP)])
        rows.append(dict(trigger_frac=frac, sense_noise=sd, success=round(float(np.mean([r[0] for r in res])), 2), retensions_in_hour=float(np.mean([r[1] for r in res])), spool_travel_mm=round(max(r[2] for r in res), 1))); print(rows[-1], flush=True)
    json.dump(dict(tension_cap_N=F, hold_real_s=WARP, episodes=N_EP, rows=rows, honesty="simulation only; creep, stiffness, retension duration, brake and sensing noise are assumptions; 24 episodes"), open("tendon_retension_closed.json", "w"), indent=1)
