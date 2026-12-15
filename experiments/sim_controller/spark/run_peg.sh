#!/usr/bin/env bash
# Blind peg-in-hole ES on the GPU (square-bar peg, harder than the round-peg task). Usage: spark/run_peg.sh [gens] [pop] [episodes]
set -euo pipefail
cd "$(dirname "$0")/.."; source .venv-spark/bin/activate
GENS=${1:-100}; POP=${2:-256}; EPS=${3:-512}; OUT=spark/results; mkdir -p "$OUT"
python mjx_peg.py --es "$GENS" "$POP" "$EPS" 2>&1 | tee "$OUT/peg_es.log"; mv -f mjx_peg_es_smoke.json "$OUT/peg_es.json"; mv -f mjx_peg_es_smoke.npy "$OUT/peg_es.npy"
