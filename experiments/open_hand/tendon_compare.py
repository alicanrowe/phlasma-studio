"""Hold margin of the same finger design with a rigid ideal tendon vs a braided tendon (stretch + creep), by the smallest per-finger tension that holds 10 N at 95%.
Same design (own_hand margin055), same objects, same success rule. Sensitivity to the creep constant is shown because C and EA are assumptions."""
import numpy as np, json, sys, multiprocessing as mp
import hand_env as H, tendon_hand as TH
d = json.load(open("own_hand_XM540-W270_margin055.json"))["design"]
KW = dict(r1=d["r1"], r2=d["r2"], L1=d["L1"], L2=d["L2"], W=d["W"], k1=0.03, k2=0.02, mu=1.0); WEIGHT = 10.0 / 9.81; N_EP = 24; CONF = 0.95
_h = {}
def one(a):
    kind, mode, warp, C, F, i = a
    TH.C_CREEP = C
    if kind not in _h: _h[kind] = H.Hand(**KW) if kind == "rigid" else TH.THand(**KW)
    rng = np.random.default_rng(60000 + i)
    if kind == "rigid": r = H.rollout(_h[kind], lambda o: np.ones(3), F, rng, mass=WEIGHT); r["spool_max_mm"] = 0.0
    else: r = TH.rollout(_h[kind], mode, F, rng, mass=WEIGHT, warp=warp)
    return bool(r["ok"]), float(r.get("spool_max_mm", 0.0))
def need(pool, kind, mode, warp, C):
    lo, hi = 20.0, 700.0
    def rate(F):
        res = pool.map(one, [(kind, mode, warp, C, F, i) for i in range(N_EP)]); return np.mean([r[0] for r in res]), max(r[1] for r in res)
    ok_hi, trav = rate(hi)
    if ok_hi < CONF: return None, trav
    for _ in range(8):
        mid = (lo + hi) / 2; p, t = rate(mid)
        if p >= CONF: hi, trav = mid, t
        else: lo = mid
    return hi, trav
if __name__ == "__main__":
    pool = mp.Pool(4); rows = []
    cases = [("rigid", "rigid", 1, 0.0, "rigid ideal tendon")] + [("braid", "servo", 1, 0.0, "stretch only, servo"), ("braid", "servo", 3600, 0.02, "stretch + creep, servo, 1 h hold"), ("braid", "servo", 3600, 0.005, "stretch + creep(C/4), servo, 1 h hold"),
             ("braid", "locked", 1, 0.0, "stretch only, spool locked"), ("braid", "locked", 60, 0.02, "locked, creep C, 1 min hold"), ("braid", "locked", 3600, 0.005, "locked, creep C/4, 1 h hold"), ("braid", "locked", 3600, 0.02, "locked, creep C, 1 h hold")]
    for kind, mode, warp, C, name in cases:
        F, trav = need(pool, kind, mode, warp, C); rows.append(dict(case=name, kind=kind, mode=mode, warp=warp, C_creep=C, need_tension_N=None if F is None else round(F, 1), spool_travel_mm=round(trav, 1))); print(rows[-1], flush=True)
    json.dump(dict(design=d, weight_N=10.0, confidence=CONF, episodes=N_EP, ea_N=TH.EA_N, path_m=TH.LPATH_M, t_break_N=TH.T_BREAK_N, t0_s=TH.T0_S, travel_budget_mm=TH.S_MAX_M * 1000, rows=rows,
                   honesty="simulation only; cable EA, break load, creep constant and brake are assumptions; no vendor figure is used; episodes few (24) so needs are +/- one bisection step and sampling noise"), open("tendon_compare.json", "w"), indent=1)
