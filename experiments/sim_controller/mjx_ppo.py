"""MJX + PPO version of the pick-and-hold task, ready for a GPU (4090 or DGX Spark). Same physics settings as arm_env.py (servo PD, saturation at 0.8 x stall, domain randomisation),
thousands of environments in parallel with jax.vmap, PPO written out in plain jax (no extra libraries beyond jax and mujoco-mjx).
Smoke-tested on CPU only (a few iterations, to show the loop runs and the reward moves); no GPU run has been done and no result here is a trained policy.
Run:  python mjx_ppo.py --envs 4096 --iters 300 --stall 1.62      (GPU: pip install -U "jax[cuda12]" mujoco-mjx)"""
import argparse, json, time, numpy as np, jax, jax.numpy as jnp, mujoco
from mujoco import mjx
import arm_env as A

def make(stall):
    env = A.Arm(); m = env.m; mx = mjx.put_model(m)
    rng = np.random.default_rng(0); goals = np.array([env.sample_goal(rng) for _ in range(2048)]); goals = goals[np.abs(goals).sum(1) > 0]
    tcp = np.array([env.tcp_of(q) for q in goals])
    return env, mx, jnp.array(goals), jnp.array(tcp)

def build(env, mx, goals, tcp, stall, n_envs):
    qa, va, fixed = jnp.array(env.qa), jnp.array(env.va), jnp.array(env.fixed)
    lo, hi = jnp.array(env.lo), jnp.array(env.hi); pay = env.pay; tcpb = env.tcp
    q0n = jnp.clip(jnp.array([-1.5, 1.5, 0.9]), lo + .02, hi - .02); n_ctrl = int(A.T_EP / (A.DT * A.SUB)); hold_from = int((A.T_EP - A.T_HOLD) / (A.DT * A.SUB))
    d0 = mjx.make_data(mx)
    def reset(key):
        k = jax.random.split(key, 6); gi = jax.random.randint(k[0], (), 0, goals.shape[0]); payload = jax.random.uniform(k[1], (), minval=0.05, maxval=0.40)
        cap = stall * A.DERATE * jax.random.uniform(k[2], (), minval=0.8, maxval=1.0); damp = jax.random.uniform(k[3], (), minval=0.0, maxval=0.05)
        q0 = jnp.clip(q0n + 0.03 * jax.random.normal(k[4], (3,)), lo + .02, hi - .02)
        d = d0.replace(qpos=d0.qpos.at[qa].set(q0)); return dict(d=d, tgt=q0, qg=goals[gi], gt=tcp[gi], mass=payload, cap=cap, damp=damp, prev=jnp.zeros(3), t=jnp.int32(0), key=k[5])
    def obs(s):
        d = s["d"]; q = d.qpos[qa]; qd = d.qvel[va]; return jnp.concatenate([q, qd, s["qg"] - q, s["tgt"] - q, s["prev"]])
    def step(s, a):
        a = jnp.clip(a, -1, 1); tgt = jnp.clip(s["tgt"] + 0.06 * a, lo, hi); mxm = mx.replace(body_mass=mx.body_mass.at[pay].set(s["mass"]), dof_damping=mx.dof_damping + s["damp"])
        def sub(d, _):
            tau = jnp.clip(A.KP * (tgt - d.qpos[qa]) - A.KD * d.qvel[va], -s["cap"], s["cap"])
            f = jnp.zeros(mxm.nv).at[va].set(tau).at[fixed].set(-20.0 * d.qpos[fixed] - 1.0 * d.qvel[fixed])
            return mjx.step(mxm, d.replace(qfrc_applied=f)), None
        d, _ = jax.lax.scan(sub, s["d"], None, length=A.SUB); err = jnp.linalg.norm(d.xpos[tcpb] - s["gt"]); t = s["t"] + 1
        r = -err - 0.01 * jnp.sum(a ** 2); r = r + jnp.where(t > hold_from, 2.0 * (err < 0.02), 0.0)
        ns = dict(s, d=d, tgt=tgt, prev=a, t=t); return ns, r, err
    return reset, obs, step, n_ctrl

def mlp_init(key, sizes):
    ps = []
    for i, (a, b) in enumerate(zip(sizes[:-1], sizes[1:])):
        key, k = jax.random.split(key); ps.append((jax.random.normal(k, (a, b)) * np.sqrt(2.0 / a) * (0.01 if i == len(sizes) - 2 else 1.0), jnp.zeros(b)))
    return ps
def mlp(ps, x):
    for W, b in ps[:-1]: x = jnp.tanh(x @ W + b)
    return x @ ps[-1][0] + ps[-1][1]
def adam(ps, g, st, lr=3e-4, b1=0.9, b2=0.999):
    m, v, t = st; t += 1; m = jax.tree.map(lambda a, b: b1 * a + (1 - b1) * b, m, g); v = jax.tree.map(lambda a, b: b2 * a + (1 - b2) * b * b, v, g)
    ps = jax.tree.map(lambda p, a, b: p - lr * (a / (1 - b1 ** t)) / (jnp.sqrt(b / (1 - b2 ** t)) + 1e-8), ps, m, v); return ps, (m, v, t)

EVAL_N = 1024
def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--envs", type=int, default=64); ap.add_argument("--iters", type=int, default=5); ap.add_argument("--stall", type=float, default=1.62); ap.add_argument("--out", default="mjx_smoke.json"); ap.add_argument("--residual", action="store_true", help="policy output is added to the hand-written integral law (k=0.02), so training starts from the known 50% baseline")
    a = ap.parse_args(); env, mx, goals, tcp = make(a.stall); reset, obs, step, n_ctrl = build(env, mx, goals, tcp, a.stall, a.envs); N, T = a.envs, n_ctrl
    base = (lambda o: jnp.clip(0.02 * o[..., 6:9] / 0.06, -1, 1)) if a.residual else (lambda o: 0.0)
    mean = lambda Pp, o: base(o) + mlp(Pp, o)
    key = jax.random.PRNGKey(0); pol = mlp_init(key, [15, 64, 64, 3]); val = mlp_init(key, [15, 64, 64, 1]); logstd = jnp.full(3, -1.0); P = (pol, val, logstd)
    z = lambda t: jax.tree.map(jnp.zeros_like, t); st = (z(P), z(P), 0)
    vreset = jax.jit(jax.vmap(reset)); vobs = jax.vmap(obs); vstep = jax.jit(jax.vmap(step))
    def rollout(P, key):
        s = vreset(jax.random.split(key, N)); O, A_, LP, R, V, E = [], [], [], [], [], []
        for t in range(T):
            o = vobs(s); mu = jax.vmap(lambda x: mean(P[0], x))(o); key, k = jax.random.split(key); act = mu + jnp.exp(P[2]) * jax.random.normal(k, mu.shape)
            lp = jnp.sum(-0.5 * ((act - mu) / jnp.exp(P[2])) ** 2 - P[2] - 0.919, -1); v = jax.vmap(lambda x: mlp(P[1], x))(o)[:, 0]
            s, r, e = vstep(s, act); O.append(o); A_.append(act); LP.append(lp); R.append(r); V.append(v); E.append(e)
        return [jnp.stack(x) for x in (O, A_, LP, R, V, E)]
    def gae(R, V, g=0.99, l=0.95):
        adv = []; last = 0.0; nv = jnp.concatenate([V[1:], V[-1:]], 0)
        for t in reversed(range(T)): d = R[t] + g * nv[t] - V[t]; last = d + g * l * last; adv.append(last)
        adv = jnp.stack(adv[::-1]); return adv, adv + V
    def loss(P, O, A_, LP, adv, ret):
        mu = mean(P[0], O); lp = jnp.sum(-0.5 * ((A_ - mu) / jnp.exp(P[2])) ** 2 - P[2] - 0.919, -1); rt = jnp.exp(lp - LP)
        pl = -jnp.mean(jnp.minimum(rt * adv, jnp.clip(rt, 0.8, 1.2) * adv)); vl = jnp.mean((mlp(P[1], O)[..., 0] - ret) ** 2); return pl + 0.5 * vl
    upd = jax.jit(lambda P, st, O, A_, LP, adv, ret: (lambda g: adam(P, g, st))(jax.grad(loss)(P, O, A_, LP, adv, ret)))
    log = []; t0 = time.time()
    for it in range(a.iters):
        key, k = jax.random.split(key); O, A_, LP, R, V, E = rollout(P, k); adv, ret = gae(R, V); adv = (adv - adv.mean()) / (adv.std() + 1e-8)
        fl = lambda x: x.reshape((-1,) + x.shape[2:])
        for _ in range(4): P, st = upd(P, st, fl(O), fl(A_), fl(LP), fl(adv), fl(ret))
        hold = E[int(0.7 * T):]; row = dict(iter=it, mean_reward=float(R.mean()), hold_ok_frac=float(jnp.mean(jnp.all(hold < 0.02, 0))), mean_hold_err_m=float(hold.mean()), seconds=round(time.time() - t0, 1)); log.append(row); print(row, flush=True)
    # deterministic evaluation on held-out keys: trained policy vs the plain integral law, same episodes
    def evaluate(act_fn, seed, n=EVAL_N):
        s = jax.jit(jax.vmap(reset))(jax.random.split(jax.random.PRNGKey(seed), n)); Es = []
        for t in range(T):
            o = vobs(s); s, r, e = vstep(s, jax.vmap(act_fn)(o)); Es.append(e)
        Es = jnp.stack(Es); return float(jnp.mean(jnp.all(Es[int(0.7 * T):] < 0.02, 0)))
    law = lambda o: jnp.clip(0.02 * o[6:9] / 0.06, -1, 1)
    ev = dict(trained=evaluate(lambda o: jnp.clip(mean(P[0], o), -1, 1), 777), integral_law=evaluate(law, 777)); print("held-out (deterministic):", ev)
    import pickle; pickle.dump(jax.tree.map(np.asarray, P), open(a.out.replace(".json", ".pkl"), "wb"))
    json.dump(dict(device=str(jax.devices()[0]), envs=N, ctrl_steps=T, residual=a.residual, log=log, held_out=ev, note="CPU run; not a Spark result"), open(a.out, "w"), indent=1)
if __name__ == "__main__": main()
