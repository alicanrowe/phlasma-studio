"""3D version (pan + square hole). ES training of a blind insertion policy over a mix of clearances and chamfers (designs NOT observed by the policy)."""
import numpy as np, sys, json, time, multiprocessing as mp, peg3d_env as P
NI, H, NO = 21, 20, 4
SHAPES = [(H, NI), (H,), (NO, H), (NO,)]; NP = sum(int(np.prod(s)) for s in SHAPES)
GRID = [(c, ch) for c in (0.0003, 0.001, 0.002) for ch in (0.0, 0.002)]
def unpack(th):
    out, i = [], 0
    for s in SHAPES: n = int(np.prod(s)); out.append(th[i:i + n].reshape(s)); i += n
    return out
def make_policy(th):
    W1, b1, W2, b2 = unpack(th)
    return lambda o: np.clip((o[8:12] - o[12:16]) / 0.02 + 2.0 * np.tanh(W2 @ np.tanh(W1 @ o + b1) + b2), -1, 1)
_envs = {}
def get(c, ch):
    if (c, ch) not in _envs: _envs[(c, ch)] = P.Peg(c, ch)
    return _envs[(c, ch)]
def score(args):
    th, seeds = args; pol = make_policy(th); tot = 0.0
    for s in seeds:
        rng = np.random.default_rng(s); c, ch = GRID[rng.integers(len(GRID))]; r = P.rollout(get(c, ch), pol, rng)
        tot += 0.0 if r is None else 0.5 * r["ok"] + 0.5 * float(np.clip(r["final_depth"] / P.DEPTH, 0, 1)) - min(r["dist"] / 0.05, 1.0) * 0.3
    return tot / len(seeds)
if __name__ == "__main__":
    gens = int(sys.argv[1]); rng = np.random.default_rng(11); th = rng.normal(0, 0.05, NP); sigma, lr, pairs, nenv = 0.1, 0.08, 24, 8
    log = []; t0 = time.time(); pool = mp.Pool(4)
    for g in range(gens):
        eps = rng.normal(0, 1, (pairs, NP)); seeds = list(rng.integers(0, 2**31, nenv))
        cands = [th + sigma * e for e in eps] + [th - sigma * e for e in eps] + [th]
        sc = np.array(pool.map(score, [(c, seeds) for c in cands])); adv = sc[:pairs] - sc[pairs:2 * pairs]
        th = th + lr / (pairs * sigma) * (adv[:, None] * eps).sum(0) / (adv.std() + 1e-8) * 0.5; log.append(float(sc[-1]))
        if g % 10 == 0: print(f"gen {g} score {sc[-1]:.3f} best {sc.max():.3f} t={time.time()-t0:.0f}s", flush=True)
    np.save("policy_peg3d.npy", th); json.dump(log, open("trainlog_peg3d.json", "w"))
