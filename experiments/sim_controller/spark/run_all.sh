#!/usr/bin/env bash
# Everything, in order, detached so a closed laptop does not stop it:  nohup spark/run_all.sh > spark/results/all.log 2>&1 &
set -euo pipefail
cd "$(dirname "$0")/.."; mkdir -p spark/results
spark/setup.sh
spark/run_pick.sh 4096 300 1.62
spark/run_pick.sh 4096 300 2.94
spark/run_peg.sh 100 256 512
python spark/summarize.py
