"""Hybrid peg controller: the trained policy (policy_peg3d_wide.npy) plus the hand-designed spiral offset added on top (spiral radius R mm, 160-step period), no new training.
Question: does the spiral rescue the learned policy under the shifts where it falls (hole offset 5 mm, all together)? Judged with the stress-test episodes (same seeds, 50_000+)."""
import numpy as np, json, sys, multiprocessing as mp
import peg_stress as PS, peg_spiral as S, peg3d_train as T
SEED0 = int(sys.argv[1]) if len(sys.argv) > 1 else 50_000      # 50_000 = tuning episodes (same as the stress test), 90_000 = fresh held-out episodes
RS = tuple(float(x) for x in sys.argv[2].split(',')) if len(sys.argv) > 2 else (0, 0.005, 0.010)
def job(a):
    R, cname, c, ch, i = a; m = PS.mod(); m.STRESS.update(PS.CONDS[cname]); key = (c, ch)
    if key not in PS._m["envs"]: PS._m["envs"][key] = m.Peg(c, ch)
    env = PS._m["envs"][key]; base = T.make_policy(np.load("policy_peg3d_wide.npy"))
    if R == 0: pol = base
    else:
        sp = S.make_policy(env, R, 160); servo = lambda o: np.clip((o[8:12]) / 0.02, -1, 1)
        pol = lambda o: np.clip(base(o) + (sp(o) - servo(o)), -1, 1)      # learned action + the spiral's extra offset (spiral minus plain pull to goal)
    r = m.rollout(env, pol, np.random.default_rng(SEED0 + i)); return (R, cname, None if r is None else bool(r["ok"]))
if __name__ == "__main__":
    pool = mp.Pool(4); Rs = RS; conds = ("baseline", "hole offset 5 mm", "all together")
    res = pool.map(job, [(R, cn, c, ch, i) for R in Rs for cn in conds for c, ch in PS.DESIGNS for i in range(60)]); out = {}
    for R, cn, ok in res:
        if ok is not None: out.setdefault(cn, {}).setdefault(f"R={R*1000:g}mm", []).append(ok)
    summ = {cn: {k: round(float(np.mean(v)), 3) for k, v in d.items()} for cn, d in out.items()}
    json.dump(dict(note="R=0 is the wide-trained policy alone; others add the spiral offset. 1 mm and 0.3 mm clearance, 2 mm chamfer pooled, about 120 episodes per cell (+-5 points)", results=summ), open(f"peg_hybrid_seed{SEED0}.json", "w"), indent=1)
    for cn, d in summ.items(): print(cn, d)
