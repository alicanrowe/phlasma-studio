"""Blind peg-in-hole (task 3) in MJX: thousands of episodes in parallel on a GPU, for the Spark. Same arm, servo, hole geometry and episode randomisation as peg3d_env.py,
EXCEPT the peg is a square bar (2 R_PEG on a side, same length and tip point): MJX has no cylinder-box contact. A capsule peg was tried first and is NOT comparable (its rounded tip inserts far more easily: 75% vs 20% for the plain servo at 1 mm clearance, same on the CPU engine).
Episode set-up (hole position, offsets, IK goals) is generated on the CPU with the same random draws as peg3d_env.rollout; the physics runs under jax.vmap.
Check: python mjx_peg.py   compares the plain servo policy here with the CPU numbers in peg3d_eval.json."""
import sys, types, json, numpy as np, jax, jax.numpy as jnp, mujoco
from mujoco import mjx
import arm_env as A
src = open(__file__.replace("mjx_peg.py", "peg3d_env.py")).read().replace("g.type = mujoco.mjtGeom.mjGEOM_CYLINDER; g.fromto = [0, 0, 0, L_PEG, 0, 0]; g.size = [R_PEG, 0, 0]", "g.type = mujoco.mjtGeom.mjGEOM_BOX; g.pos = [L_PEG / 2, 0, 0]; g.size = [L_PEG / 2, R_PEG, R_PEG]")
P = types.ModuleType("peg3d_capsule"); P.__file__ = "peg3d_env.py"; exec(compile(src, "peg3d_env_capsule", "exec"), P.__dict__)

def episodes(env, n, seed0, nominal=False):
    """same draws as peg3d_env.rollout; invalid IK episodes are skipped like the CPU eval skips them."""
    out = []
    for i in range(n):
        rng = np.random.default_rng(seed0 + i)
        r_h = rng.uniform(0.27, 0.36); phi = rng.uniform(-0.5, 0.5); x_h, y_h = r_h * np.cos(phi), r_h * np.sin(phi); z_top = rng.uniform(0.02, 0.06)
        err = np.zeros(2) if nominal else rng.normal(0, 0.003, 2); tilt = 0.0 if nominal else rng.normal(0, 0.015)
        qa_, e1 = env.ik(x_h, y_h, z_top + 0.03); qi_, e2 = env.ik(x_h, y_h, z_top - P.DEPTH - 0.003, qa_[1:3], phi0=qa_[0])
        if max(e1, e2) > 2e-3 or np.any(qi_ < env.lo + .02) or np.any(qi_ > env.hi - .02): continue
        fl = np.zeros(4) if nominal else rng.uniform(0, 0.03, 4); q0 = qa_ + (0 if nominal else rng.normal(0, 0.02, 4))
        out.append(dict(hx=x_h + err[0], hy=y_h + err[1], zt=z_top, qa=qa_, qi=qi_, q0=q0, tilt=tilt, fl=fl))
    return {k: jnp.array(np.stack([e[k] for e in out])) for k in out[0]}

def make_run(env, policy, with_params=False):
    mx = mjx.put_model(env.m); qa, va = jnp.array(env.qa), jnp.array(env.va); fixed = jnp.array(env.fixed); lo, hi = jnp.array(env.lo), jnp.array(env.hi)
    cap = A.DESIGNS["so101_12v"] * A.DERATE; n_ctrl = int(P.T_EP / (A.DT * A.SUB)); d0 = mjx.make_data(mx); tcp, mocap = env.tcp, env.mocap
    def tip(d): R = d.xmat[tcp].reshape(3, 3); return d.xpos[tcp] + R[:, 0] * P.L_PEG
    def run(ep, key, kp, theta=None):
        mxe = mx.replace(dof_frictionloss=mx.dof_frictionloss.at[va].set(ep["fl"]))
        d = d0.replace(qpos=d0.qpos.at[qa].set(ep["q0"]), mocap_pos=d0.mocap_pos.at[mocap].set(jnp.array([ep["hx"], ep["hy"], ep["zt"]])))
        off = jnp.array([0.0, 0.0, 0.0, ep["tilt"]])
        def ctrl_step(c, k):
            d, tgt, prev, key = c; key, k1, k2 = jax.random.split(key, 3); t = k * A.DT * A.SUB; goal = jnp.where(t < P.T_DESC, ep["qa"], ep["qi"])
            q = d.qpos[qa] + 0.005 * jax.random.normal(k1, (4,)); qd = d.qvel[va] + 0.01 * jax.random.normal(k2, (4,))
            obs = jnp.concatenate([q, qd, goal - q, tgt - q, prev, jnp.array([t / P.T_EP])]); a = jnp.clip(policy(obs, theta) if with_params else policy(obs), -1, 1); tgt = jnp.clip(tgt + 0.02 * a, lo, hi)
            def sub(d, _):
                tau = jnp.clip(kp * (tgt + off - d.qpos[qa]) - A.KD * d.qvel[va], -cap, cap)
                f = jnp.zeros(mxe.nv).at[va].set(tau).at[fixed].set(-20.0 * d.qpos[fixed] - 1.0 * d.qvel[fixed]); return mjx.step(mxe, d.replace(qfrc_applied=f)), None
            d, _ = jax.lax.scan(sub, d, None, length=A.SUB); return (d, tgt, a, key), None
        (d, _, _, _), _ = jax.lax.scan(ctrl_step, (d, ep["q0"], jnp.zeros(4), key), jnp.arange(n_ctrl))
        tp = tip(d); depth = ep["zt"] - tp[2]
        return (depth >= P.DEPTH - 0.001) & (jnp.abs(tp[0] - ep["hx"]) < env.clear + 0.0007) & (jnp.abs(tp[1] - ep["hy"]) < env.clear + 0.0007)
    return jax.jit(jax.vmap(lambda e, k, kp: run(e, k, kp), in_axes=(0, 0, None))) if not with_params else jax.jit(jax.vmap(jax.vmap(run, in_axes=(0, 0, None, None)), in_axes=(None, None, None, 0)))

def mlp_policy(theta, sizes=(21, 32, 4)):
    """residual MLP on top of the plain servo law; theta is one flat vector (so a whole ES population is one vmap)."""
    i = 0; W1 = theta[i:i + sizes[0] * sizes[1]].reshape(sizes[0], sizes[1]); i += sizes[0] * sizes[1]; b1 = theta[i:i + sizes[1]]; i += sizes[1]
    W2 = theta[i:i + sizes[1] * sizes[2]].reshape(sizes[1], sizes[2]); b2 = theta[i:i + sizes[2]]; return W1, b1, W2, b2
SIG, LR = 0.02, 0.03
HELD_OUT_N = 512
N_THETA = 21 * 32 + 32 + 32 * 4 + 4
def residual(o, theta):
    W1, b1, W2, b2 = mlp_policy(theta); return jnp.clip((o[8:12] - o[12:16]) / 0.02, -1, 1) + jnp.tanh(jnp.tanh(o @ W1 + b1) @ W2 + b2)
def es_train(clear, chamfer, gens, pop, n_ep, out):
    """evolution strategies on the MJX runner (same method as peg3d_train.py, population x episodes in one vmap); smoke-tested on CPU only."""
    env = P.Peg(clear, chamfer); run = make_run(env, residual, with_params=True); rng = np.random.default_rng(0); theta = np.zeros(N_THETA, dtype=np.float32); log = []
    for g in range(gens):
        ep = episodes(env, n_ep, 100_000 + g * n_ep); n = ep["hx"].shape[0]; eps = rng.normal(size=(pop, N_THETA)).astype(np.float32); cand = np.concatenate([theta + SIG * eps, theta - SIG * eps])
        ok = np.array(run(ep, jax.random.split(jax.random.PRNGKey(g), n), A.KP, jnp.array(cand))).mean(1); f = (ok - ok.mean()) / (ok.std() + 1e-8)
        grad = (f[:pop] - f[pop:]) @ eps / (2 * pop * SIG); theta = theta + LR * grad; log.append(dict(gen=g, mean_success=float(ok.mean()), best=float(ok.max()), episodes=n)); print(log[-1], flush=True)
    ho_ep = episodes(env, HELD_OUT_N, 900_000); nho = ho_ep["hx"].shape[0]; keys = jax.random.split(jax.random.PRNGKey(12345), nho)
    tr = float(np.array(run(ho_ep, keys, A.KP, jnp.array(theta)[None])).mean()); sv = float(jnp.mean(make_run(env, SERVO)(ho_ep, keys, A.KP)))
    held = dict(trained=tr, plain_servo=sv, episodes=int(nho)); print("held-out:", held)
    np.save(out.replace(".json", ".npy"), theta); json.dump(dict(clear=clear, chamfer=chamfer, log=log, held_out=held, note="CPU smoke runs are not Spark results; check device in the mjx_ppo json for GPU runs"), open(out, "w"), indent=1)
SERVO = lambda o: jnp.clip((o[8:12] - o[12:16]) / 0.02, -1, 1)      # the plain servo baseline of peg3d_eval.py
if __name__ == "__main__" and "--es" in sys.argv:
    es_train(0.001, 0.002, gens=int(sys.argv[sys.argv.index("--es") + 1]), pop=int(sys.argv[sys.argv.index("--es") + 2]), n_ep=int(sys.argv[sys.argv.index("--es") + 3]), out="mjx_peg_es_smoke.json")
elif __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 64; cpu = json.load(open("peg3d_eval.json")); res = {}
    for c, ch in ((0.001, 0.0), (0.001, 0.002), (0.002, 0.002)):
        env = P.Peg(c, ch); ep = episodes(env, n, 50_000); run = make_run(env, SERVO)
        ok = run(ep, jax.random.split(jax.random.PRNGKey(0), ep["hx"].shape[0]), A.KP); key = f"servo|clear={c*1000:g}mm|chamfer={ch*1000:g}mm|kp=12"
        res[key] = dict(mjx=round(float(jnp.mean(ok)), 3), cpu=cpu[key]["success"], n=int(ep["hx"].shape[0])); print(key, res[key], flush=True)
    json.dump(res, open("mjx_peg_check.json", "w"), indent=1)
