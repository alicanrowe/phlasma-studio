import numpy as np, json, multiprocessing as mp, peg3d_env as P, peg3d_train as T, arm_env as A
N = 100; _envs = {}
def get(c, ch):
    if (c, ch) not in _envs: _envs[(c, ch)] = P.Peg(c, ch)
    return _envs[(c, ch)]
def job(a):
    kind, c, ch, kp, i = a; rng = np.random.default_rng(50_000 + i)
    pol = {"servo": lambda o: np.clip((o[8:12] - o[12:16]) / 0.02, -1, 1),
           "integral": lambda o: np.clip(0.3 * o[8:12] / 0.02, -1, 1),
           "learned": T.make_policy(np.load("policy_peg3d.npy"))}[kind]
    r = P.rollout(get(c, ch), pol, rng, kp=kp); return (kind, c, ch, kp, i, None if r is None else r["ok"])
if __name__ == "__main__":
    pool = mp.Pool(4); jobs = [(k, c, ch, A.KP, i) for k in ("servo", "integral", "learned") for c, ch in T.GRID for i in range(N)]
    jobs += [(k, 0.001, ch, kp, i) for k in ("servo", "learned") for ch in (0.0, 0.002) for kp in (4, 8, 24, 48) for i in range(N)]
    jobs += [(k, c, 0.004, A.KP, i) for k in ('servo', 'learned') for c in (0.0003, 0.001, 0.002) for i in range(N)]      # 4 mm chamfer was never seen in training
    res = pool.map(job, jobs); out = {}
    for r in res:
        if r[5] is None: continue
        out.setdefault(f"{r[0]}|clear={r[1]*1000:g}mm|chamfer={r[2]*1000:g}mm|kp={r[3]:g}", []).append(r[5])
    summ = {k: dict(success=round(float(np.mean(v)), 3), n=len(v)) for k, v in out.items()}
    json.dump(summ, open("peg3d_eval.json", "w"), indent=1)
    for k, v in summ.items(): print(k, v)
