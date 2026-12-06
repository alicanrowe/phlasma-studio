#!/usr/bin/env bash
# One-time setup on the DGX Spark (aarch64 Linux, CUDA). Idempotent. Run from experiments/sim_controller/.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv-spark && source .venv-spark/bin/activate
pip install -q -U pip
# jax with CUDA 12 wheels; on the Spark check `nvidia-smi` first. If the CUDA wheel is unavailable for aarch64, fall back to: pip install -U jax (CPU) and say so in the results.
pip install -q -U "jax[cuda12]" mujoco mujoco-mjx numpy scipy || pip install -q -U jax mujoco mujoco-mjx numpy scipy
python - <<'PY'
import jax, mujoco
print("jax", jax.__version__, "devices", jax.devices(), "mujoco", mujoco.__version__)
assert any(d.platform in ("gpu", "cuda") for d in jax.devices()), "NO GPU VISIBLE: runs will be CPU-slow; fix before the long jobs"
PY
echo "setup ok"
