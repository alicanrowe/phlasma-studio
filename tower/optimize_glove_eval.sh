#!/usr/bin/env bash
# One glove-optimizer trial on the tower: solve the closed and the open (donning) pose with the trial's parameters, run the
# fit gate on each, then merge the numbers into gates.json. Same steps as tower-results/glove_v7/g7.sh; only the numbers vary.
# usage: optimize_glove_eval.sh TRIAL_DIR FLAP_MM UP_MM RELAX_ITERS BEND_REL
# Needs on the tower: ~/work/glove_v5 (studio_job7.py, g5run.py, g5fit.py, inputs7/glove_pattern.py) and venv-coat.
set -euo pipefail
T=$1; FLAP=$2; UP=$3; RELAX=$4; BEND=$5
cd ~/work/glove_v5; V=$HOME/work/venv-coat/bin/python
BASE='"thumb": {"L": 84.0, "w1": 40.0, "top": [0.8, -30.0]}, "wrist": [10.5, 112.5], "sides": [2.0, 121.0]'
for n in closed open; do
  O=$T/$n; mkdir -p "$O"
  if [ $n = closed ]; then echo "{$BASE}" > "$O/fit_changes.json"
  else echo "{$BASE, \"vent\": {\"flap\": $FLAP, \"up\": $UP}}" > "$O/fit_changes.json"; fi
  $V studio_job7.py "$O/job5.json" --fit "$O/fit_changes.json" > "$O/job.log" 2>&1
  LOW_ITERS=150 DIL=8 SMOOTH_ITERS=60 PYTHONPATH=$PWD/ps $V g5run.py garment glove "$O/job5.json" --out "$O" --device cuda \
    --set render=false --set bend_rel="$BEND" --set relax_iters="$RELAX" --set h=0.0015 --json > "$O/drape.log" 2>&1 || true
  sed "s#~/work/tower-results/glove_v5/#$O/#" g5fit.py > "$O/fitrun.py"
  PYTHONPATH=$PWD/ps $V "$O/fitrun.py" > "$O/fitgate.log" 2>&1 || true
done
cd "$OLDPWD" 2>/dev/null || true
PYTHONPATH=${PHLASMA_SRC:-$HOME/phlasma-studio} $V -m phlasma.optimize.glove "$T"
