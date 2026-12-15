#!/usr/bin/env bash
# Pick-and-hold PPO on the GPU, residual on the integral law. Beat 57% (the plain law) at stall 1.62 (7.4 V). Usage: spark/run_pick.sh [envs] [iters] [stall]
set -euo pipefail
cd "$(dirname "$0")/.."; source .venv-spark/bin/activate
ENVS=${1:-4096}; ITERS=${2:-300}; STALL=${3:-1.62}; OUT=spark/results; mkdir -p "$OUT"
python mjx_ppo.py --envs "$ENVS" --iters "$ITERS" --stall "$STALL" --residual --out "$OUT/pick_stall${STALL}.json" 2>&1 | tee "$OUT/pick_stall${STALL}.log"
