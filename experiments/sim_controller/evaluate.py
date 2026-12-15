"""Held-out evaluation: payload sweep, learned vs naive PD vs the static judge's question. Seeds never used in training (train seeds are random draws; eval seeds are 10_000+)."""
import numpy as np, json, sys, multiprocessing as mp, arm_env as A, train as T
PAY = [round(x, 2) for x in np.arange(0, 0.701, 0.05)]; N = 60
_env = None
def job(args):
    global _env
    design, kind, pay, i = args
    if _env is None: _env = A.Arm()
    stall = A.DESIGNS[design]; rng = np.random.default_rng(10_000 + i)
    if kind == "learned": pol = T.make_policy(np.load(f"policy_{design}.npy"))
    else:                                                                       # naive: command the goal pose directly
        pol = lambda o: np.clip((o[6:9] - o[9:12]) / 0.06, -1, 1)   # target := goal pose (plain servo command)
    r = A.rollout(_env, pol, stall, pay, rng)
    # static judge question on the same goal at this episode's motor strength
    rng2 = np.random.default_rng(10_000 + i); rng2.uniform(0.8, 1.0)
    return dict(design=design, kind=kind, pay=pay, i=i, ok=r["ok"], err=r["err_mean"], sat=r["sat"], cap=r["cap"])
def static_job(args):
    global _env
    design, i = args
    if _env is None: _env = A.Arm()
    rng = np.random.default_rng(10_000 + i); cap = A.DESIGNS[design] * A.DERATE * rng.uniform(0.8, 1.0)
    # replicate rollout's draw order: cap, damping, frictionloss(3), then goal
    rng.uniform(0, 0.05); rng.uniform(0, 0.03, 3); q = _env.sample_goal(rng)
    return dict(design=design, i=i, static_max=A.static_payload_max(_env, q, cap))
if __name__ == "__main__":
    res = []; pool = mp.Pool(4)
    for design in A.DESIGNS:
        for kind in ["naive_pd", "learned"]:
            res += pool.map(job, [(design, kind, p, i) for p in PAY for i in range(N)])
    stat = pool.map(static_job, [(d, i) for d in A.DESIGNS for i in range(N)])
    json.dump(dict(rollouts=res, static=stat), open("eval_raw.json", "w"))
    out = {}
    for design in A.DESIGNS:
        sm = {s["i"]: s["static_max"] for s in stat if s["design"] == design}
        for kind in ["naive_pd", "learned"]:
            rows = [r for r in res if r["design"] == design and r["kind"] == kind]
            curve = {p: float(np.mean([r["ok"] for r in rows if r["pay"] == p])) for p in PAY}
            stat_curve = {p: float(np.mean([sm[i] >= p for i in range(N)])) for p in PAY}
            ceil = max([p for p in PAY if curve[p] >= 0.95] or [0.0])
            out[f"{design}/{kind}"] = dict(success_by_payload=curve, ceiling_95=ceil)
        out[f"{design}/static_feasible_fraction"] = stat_curve
    json.dump(out, open("eval_summary.json", "w"), indent=1)
    for k, v in out.items(): print(k, v.get("ceiling_95"), {p: round(x, 2) for p, x in (v.get("success_by_payload") or v).items()})
