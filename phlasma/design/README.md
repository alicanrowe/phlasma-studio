# phlasma.design: design from the goal backwards

Forward loop (old): draw, simulate, read the failed check, tweak, repeat. Backward (this module): start from the goal
shape or load, compute the part that meets it, then let the forward checks confirm.

| Verb | Goal in | Part out | Forward check that still judges |
|---|---|---|---|
| `design garment` | target 3D shell, limits (seam mm, strain) | flat panels (LSCM + ARAP), seams closed by Warp gradient, fewest panels that meet the stretch limit (`target.auto_panels`) | `garment drape` seam gap / stretch |
| `design structure` | load, material, safety factor | tube size, open vs closed section twist, SIMP topology (scikit-fem + PyAMG) with stress re-check | `cad buildable`, physical test |

Every run appends a row to `design_runs.jsonl` (`runlog.py`): inputs, design, forward result, pass. Rows without a forward
result are unlabelled. This is the training set for a local model that predicts pass/fail before simulating.

What it does NOT do: it does not replace the forward check, and the garment surrogate (strain + seam length on the flat
mesh) is not a cloth drape. The built-in target is a synthetic torso; panels from a body mesh plug in through `seamfit.Layout`.
