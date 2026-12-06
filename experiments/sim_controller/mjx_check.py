"""Is the MJX environment right? Drive it with the hand-written integral law (no learning) and compare with the CPU env's numbers. If this misses, PPO would be training against a broken env."""
import sys, numpy as np, jax, jax.numpy as jnp
import mjx_ppo as M, arm_env as A
stall = float(sys.argv[1]) if len(sys.argv) > 1 else 1.62; N = 64; MODE = sys.argv[2] if len(sys.argv) > 2 else 'goal'; KI = float(sys.argv[3]) if len(sys.argv) > 3 else 0.02
env, mx, goals, tcp = M.make(stall); reset, obs, step, T = M.build(env, mx, goals, tcp, stall, N)
vreset = jax.jit(jax.vmap(reset)); vstep = jax.jit(jax.vmap(step)); vobs = jax.vmap(obs)
s = vreset(jax.random.split(jax.random.PRNGKey(1), N)); E = []
for t in range(T):
    o = vobs(s); qg_minus_q = o[:, 6:9]; tgt_minus_q = o[:, 9:12]
    a = jnp.clip((qg_minus_q - tgt_minus_q) / 0.06, -1, 1) if MODE == 'goal' else jnp.clip(qg_minus_q * KI / 0.06, -1, 1)   # goal: target := goal (rate-limited); integral: target += KI*(goal-q)
    s, r, e = vstep(s, a); E.append(e)
E = jnp.stack(E); hold = E[int(0.7 * T):]; ok = float(jnp.mean(jnp.all(hold < 0.02, 0)))
print(dict(stall=stall, hold_ok_frac=ok, mean_hold_err_m=float(hold.mean()), median_final_err_m=float(jnp.median(E[-1]))))
