"""Robustness of the 3D peg controllers to conditions they were not tuned or trained for (hole offset 5 mm instead of 3, wrist calibration 0.03 rad instead of 0.015, sensor noise x3, motor torque x0.6, all together).
Same episodes for every controller. Spiral and plain servo need no training; the learned policy is policy_peg3d.npy (trained at the baseline conditions)."""
import types, numpy as np, json, multiprocessing as mp
import arm_env as A, peg_spiral as S, peg3d_train as T
src = open("peg3d_env.py").read().replace("rng.normal(0, 0.003, 2)", "rng.normal(0, STRESS['err'], 2)").replace("rng.normal(0, 0.015)", "rng.normal(0, STRESS['tilt'])").replace("sn = 0.0 if nominal else 0.005", "sn = 0.0 if nominal else 0.005 * STRESS['noise']").replace('cap = A.DESIGNS["so101_12v"] * A.DERATE', 'cap = A.DESIGNS["so101_12v"] * A.DERATE * STRESS["cap"]')
CONDS = {"baseline": dict(err=0.003, tilt=0.015, noise=1.0, cap=1.0), "hole offset 5 mm": dict(err=0.005, tilt=0.015, noise=1.0, cap=1.0), "wrist calibration 0.03 rad": dict(err=0.003, tilt=0.03, noise=1.0, cap=1.0),
         "sensor noise x3": dict(err=0.003, tilt=0.015, noise=3.0, cap=1.0), "motor torque x0.6": dict(err=0.003, tilt=0.015, noise=1.0, cap=0.6), "all together": dict(err=0.005, tilt=0.03, noise=3.0, cap=0.6)}
DESIGNS = [(0.001, 0.002), (0.0003, 0.002)]; _m = {}
import os, sys
KINDS = ("servo", "spiral", "learned", "wide") if os.path.exists("policy_peg3d_wide.npy") and "--wide" in sys.argv else ("servo", "spiral", "learned")
OUT = "peg_stress_wide.json" if "--wide" in sys.argv else "peg_stress.json"
def mod():
    if "m" not in _m: m = types.ModuleType("peg_stress_env"); m.__dict__["__file__"] = "peg3d_env.py"; exec(compile(src, "peg_stress_env", "exec"), m.__dict__); m.STRESS = {}; _m["m"] = m; _m["envs"] = {}
    return _m["m"]
def job(a):
    kind, cname, c, ch, i = a; m = mod(); m.STRESS.update(CONDS[cname]); key = (c, ch)
    if key not in _m["envs"]: _m["envs"][key] = m.Peg(c, ch)
    env = _m["envs"][key]
    if kind == "servo": pol = lambda o: np.clip((o[8:12] - o[12:16]) / 0.02, -1, 1)
    elif kind == "learned": pol = T.make_policy(np.load("policy_peg3d.npy"))
    elif kind == "wide": pol = T.make_policy(np.load("policy_peg3d_wide.npy"))
    else: pol = S.make_policy(env, 0.006, 160)
    r = m.rollout(env, pol, np.random.default_rng(50_000 + i)); return (kind, cname, c, ch, None if r is None else bool(r["ok"]))
if __name__ == "__main__":
    pool = mp.Pool(4); jobs = [(k, cn, c, ch, i) for k in KINDS for cn in CONDS for c, ch in DESIGNS for i in range(60)]
    res = pool.map(job, jobs); out = {}
    for k, cn, c, ch, ok in res:
        if ok is not None: out.setdefault(cn, {}).setdefault(k, []).append(ok)
    summ = {cn: {k: round(float(np.mean(v)), 3) for k, v in d.items()} for cn, d in out.items()}
    json.dump(dict(designs="1 mm and 0.3 mm clearance, 2 mm chamfer, pooled", episodes_per_cell="about 120", results=summ), open(OUT, "w"), indent=1)
    for cn, d in summ.items(): print(cn, d)
