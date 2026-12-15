# Spark job scripts (ready, not yet run on a GPU)

From `experiments/sim_controller/` on the DGX Spark:

```
spark/setup.sh                   # venv + jax[cuda12] + mujoco-mjx; fails loudly if no GPU is visible
nohup spark/run_all.sh > spark/results/all.log 2>&1 &     # pick-and-hold at 7.4 V and 12 V, peg ES, then the summary
python spark/summarize.py        # writes spark/results/SUMMARY.md, claims a win only if held-out beats the baseline
```
Single jobs: `spark/run_pick.sh [envs] [iters] [stall]`, `spark/run_peg.sh [gens] [pop] [episodes]`.

What counts as a result: pick-and-hold held-out score (1024 episodes) above the plain integral law (57% at 7.4 V on CPU) by more than 0.03; peg held-out (512 episodes) above the plain servo (about 10% on the square-bar peg) by more than 0.05. Training reward alone is not a result.

Dry run on CPU (tiny sizes) done for: `mjx_ppo.py --residual`, `mjx_peg.py --es`, `summarize.py`. That dry run caught a bug in the peg runner (fixed) and showed the zero-initialised residual policy scores identically to the plain servo (0.1024 vs 0.1024), as it should. Not run: `setup.sh` (needs the Spark), any GPU job. The aarch64 CUDA wheel for jax is unverified; `setup.sh` falls back to CPU jax and says so.
