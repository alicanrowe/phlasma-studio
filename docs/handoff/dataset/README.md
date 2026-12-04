# Fine-tuning dataset (seed)

`train.jsonl` (39) and `eval.jsonl` (7): chat-format examples built by `build_dataset.py` from `source/`.

| kind | count | task |
|---|---|---|
| `diagnose` | 7 | from a reported problem, name what found it, the change, the basis and honest status |
| `write_catch` | 7 | write a `catches.json` entry from facts, without overclaiming |
| `lesson_cad` | 14 | a mistake that passed old checks; name the check that stops it now |
| `lesson_fit` | 8 | the garment-fit rules and their checks |
| `verdict_drive` | 10 | Stinger drive margins before and after; pass or fail against the 2x rule |

Sources (all public): `catches.json`, `credits.json`, `LESSONS_cad.md` (`phlasma/cad/LESSONS.md`), `LESSONS_fit.md`,
`heatmap_motors.json`. Regenerate with `python3 build_dataset.py` after adding a catch or lesson. Licence: Apache-2.0.

## Honest limits
- **46 examples is a seed, not a training set.** On its own it will teach style and rules but not engineering. Use it
  first as an **eval set** (does the model refuse to loosen a limit, say "calculated", flag the 2x rule?) and as few-shot
  or retrieval context; fine-tune only after it grows to a few thousand examples.
- Real runs are not in it yet. `run.json` files from the tower (glove v5 to v9, jackets sweeps, `coat_*`, Stinger
  `r9`/`r11` solves) are private or large. To add them: write a converter that turns `run.json` (`checks`, `metrics`,
  `status`) into a "given these numbers, pass or fail and what next" example, run it on the tower, and commit only
  public-safe rows. No unreleased patterns, no private designs, no keys.
- Train/eval split is by hash, so it is stable as rows are added.
- Nothing here is about changing a model's safety behaviour; out of scope.

## Suggested use on the DGX Spark
1. Evaluate the base model on `eval.jsonl` first; record scores.
2. Add retrieval over `docs/handoff/`, `LESSONS.md` and `catches.json`; re-evaluate.
3. Only then LoRA fine-tune on `train.jsonl` plus new rows; re-run the eval and the repo tests before trusting it.
