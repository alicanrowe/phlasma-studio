"""Reference law found by the sweep: target integrates the joint error, one gain k. Held-out seeds 10_000+. Compared with the static judge's feasibility on the same episodes."""
import numpy as np, json, multiprocessing as mp, arm_env as A, evaluate as E
KS = [0.01, 0.02, 0.03, 0.05, 0.08]; N = 60; _env = None
def job(a):
    global _env
    design, k, p, i = a
    if _env is None: _env = A.Arm()
    r = A.rollout(_env, lambda o: np.clip(k * o[6:9] / 0.06, -1, 1), A.DESIGNS[design], p, np.random.default_rng(10_000 + i)); return (design, k, p, i, r["ok"])
if __name__ == "__main__":
    pool = mp.Pool(4); jobs = [(d, k, p, i) for d in A.DESIGNS for k in KS for p in E.PAY[:11] for i in range(N)]
    res = pool.map(job, jobs); stat = pool.map(E.static_job, [(d, i) for d in A.DESIGNS for i in range(N)])
    out = {}
    for d in A.DESIGNS:
        sm = {s["i"]: s["static_max"] for s in stat if s["design"] == d}
        out[d] = dict(static_feasible={p: float(np.mean([sm[i] >= p for i in range(N)])) for p in E.PAY[:11]})
        for k in KS: out[d][f"k={k}"] = {p: float(np.mean([r[4] for r in res if r[0] == d and r[1] == k and r[2] == p])) for p in E.PAY[:11]}
    json.dump(out, open("eval_integral.json", "w"), indent=1)
    for d in out:
        print(d)
        for k, v in out[d].items(): print("  ", k, [round(x, 2) for x in v.values()])
