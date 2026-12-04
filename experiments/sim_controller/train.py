"""Evolution-strategy training of a small MLP controller across randomized rollouts (CPU). Same loop scales to MJX/PPO on a GPU."""
import numpy as np, sys, json, time, multiprocessing as mp, arm_env as A
H = 16; NI, NO = 15, 3
SHAPES = [(H, NI), (H,), (NO, H), (NO,)]; NP = sum(int(np.prod(s)) for s in SHAPES)
def unpack(th):
    out, i = [], 0
    for s in SHAPES: n = int(np.prod(s)); out.append(th[i:i + n].reshape(s)); i += n
    return out
def make_policy(th):
    W1, b1, W2, b2 = unpack(th)
    # residual on the plain servo command (target := goal): the net only has to learn what the plain command misses (sag, overshoot)
    return lambda o: np.clip((o[6:9] - o[9:12]) / 0.06 + 2.0 * np.tanh(W2 @ np.tanh(W1 @ o + b1) + b2), -1, 1)
_env = None
def score(args):
    global _env
    th, stall, seeds, pmax = args
    if _env is None: _env = A.Arm()
    pol = make_policy(th); tot = 0.0
    for s in seeds:
        rng = np.random.default_rng(s); r = A.rollout(_env, pol, stall, rng.uniform(0, pmax), rng)
        tot += -min(r["err_mean"], 0.3) + (0.3 if r["ok"] else 0.0)
    return tot / len(seeds)
if __name__ == "__main__":
    design, gens, pmax = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]); stall = A.DESIGNS[design]
    rng = np.random.default_rng(7); th = rng.normal(0, 0.05, NP); sigma, lr, pairs, nenv = 0.1, 0.08, 24, 6
    log = []; t0 = time.time(); pool = mp.Pool(4)
    for g in range(gens):
        eps = rng.normal(0, 1, (pairs, NP)); seeds = list(rng.integers(0, 2**31, nenv))     # same episodes for every candidate in a generation
        cands = [th + sigma * e for e in eps] + [th - sigma * e for e in eps] + [th]
        sc = np.array(pool.map(score, [(c, stall, seeds, pmax) for c in cands]))
        sp, sm = sc[:pairs], sc[pairs:2 * pairs]; adv = (sp - sm)
        th = th + lr / (pairs * sigma) * (adv[:, None] * eps).sum(0) / (adv.std() + 1e-8) * 0.5
        log.append(float(sc[-1]));
        if g % 10 == 0: print(f"gen {g} score {sc[-1]:.3f} best {sc.max():.3f} t={time.time()-t0:.0f}s", flush=True)
    np.save(f"policy_{design}.npy", th); json.dump(log, open(f"trainlog_{design}.json", "w"))
