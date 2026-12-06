# phlasma optimize

Searches a design's parameters against its own gates, so versions are no longer queued by hand.

- `spec.py`: per-design gate specs. PHLASMA defaults per family (glove, jacket, boot, shaft); a design tightens freely and
  loosens only with a written reason, and every override is recorded in the report. Unmeasured gates fail.
- `search.py`: Optuna study (TPE, or CMA-ES with `pip install .[optimize]`), sqlite storage so a study resumes across nights.
  Objective = 1000 x gate shortfall + soft cost, so it finds feasible designs first, then the cheapest feasible one.
  The search never changes a limit. A crashed solve is a failed trial.
- `glove.py`: reads closed- and open-pose glove solves (run.json + fit.json) as gate values.

```
phlasma optimize check_spec examples/optimize/glove.spec.json
phlasma optimize search examples/optimize/glove_v9.study.json --out /path/to/tower-results/glove_v9
```
The glove study calls `tower/optimize_glove_eval.sh`, which needs the tower's glove_v5 work folder. Not yet run on the tower.
Next: jackets (seam/stretch parameters), robot shaft sizing from loads, passing parts saved to a component library.
