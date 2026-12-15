"""Hand-designed blind search for the 3D peg task: an expanding spiral of the goal in the horizontal plane (no learning, no extra sensing). A strong non-learned comparator for the trained policy
and for whatever the Spark trains. The spiral offset is mapped to joint offsets with a Jacobian taken once at a nominal hole position (finite-difference IK), so it needs no knowledge of the true hole.
Tuning (spiral radius and period) is done on training seeds (100 +), reported on held-out seeds 50_000+, the same episodes as peg3d_eval.json."""
import numpy as np, json, sys, multiprocessing as mp, peg3d_env as P, arm_env as A
_envs = {}
def get(c, ch):
    if (c, ch) not in _envs: _envs[(c, ch)] = P.Peg(c, ch)
    return _envs[(c, ch)]
def jacobian(env, r=0.31, z=0.04, h=1e-3):
    qs = []
    for dx, dy in ((h, 0), (-h, 0), (0, h), (0, -h)):
        q, e = env.ik(r + dx, dy, z - P.DEPTH - 0.003); qs.append(q)
    return np.stack([(qs[0] - qs[1]) / (2 * h), (qs[2] - qs[3]) / (2 * h)], 1)       # 4 x 2 : joint change per metre in x (radial), y (tangential)
_J = {}
def make_policy(env, rmax, period, t_start=0.30, grow=0.6):
    if "J" not in _J: _J["J"] = jacobian(env)
    J = _J["J"]
    def pol(o):
        ph = o[-1]; ts = (ph - t_start) / (1 - t_start)
        if ts <= 0: return np.clip(o[8:12] / 0.02, -1, 1)
        k = ts * (P.T_EP * (1 - t_start)) / (A.DT * A.SUB); R = rmax * min(1.0, ts / grow); th = 2 * np.pi * k / period
        return np.clip((o[8:12] + J @ np.array([R * np.cos(th), R * np.sin(th)])) / 0.02, -1, 1)
    return pol
def job(a):
    c, ch, rmax, period, seed0, i = a; env = get(c, ch)
    r = P.rollout(env, make_policy(env, rmax, period), np.random.default_rng(seed0 + i)); return None if r is None else bool(r["ok"])
GRID = [(c, ch) for c in (0.0003, 0.001, 0.002) for ch in (0.0, 0.002)]
if __name__ == "__main__":
    pool = mp.Pool(4); n_tune, n_eval = 24, 100; res = {}
    cfgs = [(R, T) for R in (0.004, 0.006, 0.008, 0.010) for T in (80, 160, 320)]; tune = {}
    for R, T in cfgs:
        ok = pool.map(job, [(c, ch, R, T, 100, i) for c, ch in GRID for i in range(n_tune)]); ok = [x for x in ok if x is not None]; tune[f"R={R*1000:g}mm,T={T}"] = round(float(np.mean(ok)), 3); print("tune", list(tune.items())[-1], flush=True)
    best = max(tune, key=tune.get); R = float(best.split("R=")[1].split("mm")[0]) / 1000; T = int(best.split("T=")[1])
    ref = json.load(open("peg3d_eval.json")); out = dict(tuning=tune, chosen=best, held_out={})
    for c, ch in GRID + [(c, 0.004) for c in (0.0003, 0.001, 0.002)]:
        ok = pool.map(job, [(c, ch, R, T, 50_000, i) for i in range(n_eval)]); ok = [x for x in ok if x is not None]
        key = f"clear={c*1000:g}mm|chamfer={ch*1000:g}mm|kp=12"; row = dict(spiral=round(float(np.mean(ok)), 3), n=len(ok))
        for kind in ("servo", "learned"): row[kind] = ref[f"{kind}|{key}"]["success"]
        out["held_out"][key] = row; print(key, row, flush=True)
    json.dump(out, open("peg_spiral.json", "w"), indent=1)
