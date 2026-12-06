"""Retension schedule for a locked-spool braided drive: how often must the spool re-pull the cable so a 1 hour hold of 10 N still works?
Same model and assumptions as tendon_hand.py (creep constant 0.02, EA 28 kN; estimates). Per finger tension cap 300 N (about 1.25 x the 238 N rigid need).
A retension = brake released and spool pulls at the cap for about 0.2 s (3 control steps), then the brake is set again. Real time is simulated with the creep clock warp = 3600."""
import numpy as np, json, multiprocessing as mp
import tendon_hand as TH, tendon_compare as TC
F, WARP, N_EP = 300.0, 3600, 24
_h = {}
def one(a):
    ret, i = a; TH.C_CREEP = 0.02
    if "h" not in _h: _h["h"] = TH.THand(**TC.KW)
    r = TH.rollout(_h["h"], "locked" if ret != "servo" else "servo", F, np.random.default_rng(60000 + i), mass=TC.WEIGHT, warp=WARP, retension_s=None if ret in ("servo", None) else ret)
    return bool(r["ok"]), r.get("retensions", 0), float(r["spool_max_mm"])
if __name__ == "__main__":
    pool = mp.Pool(4); rows = []
    for ret in ("servo", None, 3600, 1800, 900, 300, 60):
        res = pool.map(one, [(ret, i) for i in range(N_EP)])
        rows.append(dict(retension_every_s=ret if isinstance(ret, int) else ret, success=round(float(np.mean([r[0] for r in res])), 2), retensions_in_hour=float(np.mean([r[1] for r in res])), spool_travel_mm=round(max(r[2] for r in res), 1))); print(rows[-1], flush=True)
    json.dump(dict(tension_cap_N=F, hold_real_s=WARP, episodes=N_EP, rows=rows, honesty="simulation only; creep constant, stiffness, retension duration and brake are assumptions; 24 episodes"), open("tendon_retension.json", "w"), indent=1)
