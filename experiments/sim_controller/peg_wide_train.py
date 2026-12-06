"""Warm-start ES training of the 3D blind peg policy with WIDER randomisation (hole offset sd 3 to 6 mm, wrist calibration sd 0.015 to 0.035 rad, sensor noise x1 to x3, motor torque x0.6 to x1), so it does not fall apart under the shifts that the stress test found.
Starts from policy_peg3d.npy; same ES as peg3d_train.py. Judge it with peg_stress.py (set POLICY=policy_peg3d_wide.npy)."""
import types, sys, json, time, numpy as np, multiprocessing as mp
import peg3d_train as T
from peg_stress import src
_m = {}
def mod():
    if "m" not in _m: m = types.ModuleType("peg_wide_env"); m.__dict__["__file__"] = "peg3d_env.py"; exec(compile(src, "peg_wide_env", "exec"), m.__dict__); m.STRESS = {}; _m["m"] = m; _m["envs"] = {}
    return _m["m"]
def score(args):
    th, seeds = args; pol = T.make_policy(th); m = mod(); tot = 0.0
    for s in seeds:
        rng = np.random.default_rng(s); c, ch = T.GRID[rng.integers(len(T.GRID))]; r0 = np.random.default_rng(s + 7)
        m.STRESS.update(err=r0.uniform(0.003, 0.006), tilt=r0.uniform(0.015, 0.035), noise=r0.uniform(1, 3), cap=r0.uniform(0.6, 1.0))
        if (c, ch) not in _m["envs"]: _m["envs"][(c, ch)] = m.Peg(c, ch)
        r = m.rollout(_m["envs"][(c, ch)], pol, rng)
        tot += 0.0 if r is None else 0.5 * r["ok"] + 0.5 * float(np.clip(r["final_depth"] / m.P.DEPTH if hasattr(m, "P") else r["final_depth"] / m.DEPTH, 0, 1)) - min(r["dist"] / 0.05, 1.0) * 0.3
    return tot / len(seeds)
if __name__ == "__main__":
    gens = int(sys.argv[1]); rng = np.random.default_rng(23); th = np.load("policy_peg3d.npy"); sigma, lr, pairs, nenv = 0.03, 0.03, 24, 24; VAL = list(range(777000, 777000 + 48)); best_val = None; log = []; t0 = time.time(); pool = mp.Pool(4); v0 = float(np.mean(pool.map(score, [(th, [s_]) for s_ in VAL])))
    for g in range(gens):
        eps = rng.normal(0, 1, (pairs, T.NP)); seeds = list(rng.integers(0, 2**31, nenv)); cands = [th + sigma * e for e in eps] + [th - sigma * e for e in eps] + [th]
        sc = np.array(pool.map(score, [(c, seeds) for c in cands])); adv = sc[:pairs] - sc[pairs:2 * pairs]
        th = th + lr / (pairs * sigma) * (adv[:, None] * eps).sum(0) / (adv.std() + 1e-8) * 0.5; log.append(float(sc[-1]))
        if g % 10 == 9 or g == gens - 1:
            v = float(np.mean(pool.map(score, [(th, [s_]) for s_ in VAL])))
            if best_val is None or v > best_val: best_val = v; np.save("policy_peg3d_wide.npy", th)
            print(f"  validation {v:.3f} (best {best_val:.3f}) start-policy validation {v0:.3f}", flush=True)
        print(f"gen {g} score {sc[-1]:.3f} best {sc.max():.3f} t={time.time()-t0:.0f}s", flush=True)
    json.dump(log, open("trainlog_peg3d_wide.json", "w"))
