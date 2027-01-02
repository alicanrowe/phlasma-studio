# How to run each pipeline

Common shape (see ARCHITECTURE.md): `phlasma <module> <verb> <job.json> --out <dir> [--set key=value] [--json]`.
Exit codes: 0 ok, 2 bad job, 3 a check failed, 4 runtime error. Every run writes `run.json` and `log.jsonl`
(formats in [DATA_FORMATS.md](DATA_FORMATS.md)). `phlasma list` shows modules and verbs. Re-run only what failed.

Setup: Python 3.11+. `pip install -e .[cad]` (CAD), `pip install -e .[render]` (garment renders, bpy),
`pip install -e .[vfx]`. Tests: `python -m pytest tests -q`. **Never render on the Mac; use the tower.**

Status of each pipeline below is marked: **in main**, **on a branch/PR**, or **tower only** (script not in any repo).

## 1. CAD and mechanisms (in main)
```
phlasma cad build   job.json --out run/     # model, every check, STEP/STL/GLB/DXF/SVG, preview.png
phlasma cad check   job.json --out run/     # checks only, the fast loop
phlasma cad mech    job.json --out run/     # mechanism model: Mech.mate, drives, swept clash test
phlasma cad assemble job.json --out run/    # collision-proved assembly animation (K regression)
phlasma cad schema  x.json --out run/       # what a job takes
```
Examples: `examples/cad/*.job.json`, `examples/mech/stinger_geneva.job.json` (Stinger Geneva drive, parts as `.py` and `.step`).
Built-in checks: bodies, interference, walls, laser fit, stones, ring size, stands (`phlasma/cad/README.md`).
`tests/test_cad.py` plants one mistake per check and must catch all of them: keep that property.

## 2. Buildable and drive checks (in main)
Run on the files that are actually sent to a shop, not on the model they came from.
```
phlasma cad buildable job.json --out run/
```
Job keys: `flat` (DXF + material + stock thickness in inches + optional STEP), `machined` (STEP + material),
`drives` (name, holding_nm, rated_a, run_a, need_nm; fails any motor under 2x margin). Rules are data in
`phlasma/cad/buildable_rules.json` (stock lists per material, wall floor, vendors, seen prices). Vendors change stock:
re-check before trusting a missing size. Each rule exists because a real quote or a person caught a mistake
(`phlasma/cad/LESSONS.md`). Add the rule and a planted-mistake test together.

## 3. Stress solver (tower only; source not in any repo I could reach)
Linear elastic FE on part meshes: Gmsh meshes the part, scikit-fem assembles, PyAMG solves (credits.json lists them).
For the Stinger it runs as `tiltload.py` inside each design version folder (`r9`, `r11`, ...) on the tower and
reports deflection and arm tilt in degrees against a budget (0.05 degrees on the working force).
- Known limits: linear, joints assumed rigid (real twist is worse), screw joints not modelled because the plates have
  no screw holes yet.
- **First job:** commit `tiltload.py` and its mesh helper into `phlasma/cad/stress/` with a test that reproduces the
  yoke catch (thin beam about 1.06 mm, full-height beam about 0.09 mm) from the CAD, so the solver is reviewable.
- Replace Gmsh (GPL) with a permissive mesher before any sale; see OPEN_PROBLEMS.md.

## 4. Heat-map pipeline (branch `cad-heatmaps`)
Before/after colour maps on black that show a layman what failed and what changed. See
`phlasma/cad/heatmaps/README.md` on that branch.
```
# inside a design version folder
python export.py walls|machine|tilt|clear OUT.json      # tilt reads tiltload.py (set TILTLOAD to point elsewhere)
PYTHONPATH=<phlasma-studio> python motors.py > motors.json   # drive margins through cad buildable
python pack.py                                           # writes site/; copy heat.html there as index.html
```
Data files hold geometry and numbers only; `heat.html` does all colour and text. Zero-volume stand-in parts
(`ext|` materials) must be left out of clearance or it reports a false 0 mm. `export.py`, `motors.py`, `pack.py` still
name Stinger parts: generalizing them is backlog item B2. Published set: phlasma.com/results/heat-maps.

## 5. Garment drape (in main)
```
phlasma garment drape jobs/<pattern>.json --out out/x --json
phlasma batch tower/queue_jackets.txt -j 4
```
Stages: sew, pose, settle (XPBD in NVIDIA Warp, CPU or CUDA). Checks: `seams_closed`, `no_penetration`, `stretch`, plus the
clipping gate (0.5 mm). Jobs are pattern JSON (pieces in mm, seams as line spans). Real jacket patterns are private:
do not commit `jobs/`. Tower steps: `tower/RUN_TOWER.md`. Glove jobs: `examples/garment/glove_L.json`.

## 6. Glove (in main)
```
phlasma garment glove examples/garment/glove_L.json --out out/glove --json
  --set render=false          fit report only
  --set h=0.004 --set hand_res=2   20 s preview
  --set from_state=run/glove_state.npz   re-render a finished drape
```
Full 2 mm run is about 3.5 min on CPU. `run.json` carries `fit` (per finger ease, knuckles, wrist) and the clipping gate.
Fit lessons: `dataset/source/LESSONS_fit.md`.

## 6b. Garments from measurements (`vest`, `skirt`)
```
phlasma garment vest examples/garment/vest.json --out out/vest --json
phlasma garment skirt examples/garment/skirt.json --out out/skirt --json
  --set h=0.008        finer cloth (the default on CUDA)
```
Measurements in mm -> a tailor's form of that size (`form.py`) -> drafted pieces (`draft.py`, rules and sources in its docstring) -> the same drape and
the same three limits as section 5 -> fit, length, hide width and rest checks measured on the draped cloth -> `pattern.dxf` (1:1 mm; CUT, STITCH, GRAIN,
NOTCH, TEXT), `pattern.svg`, `garment.glb`. `live/` holds the frames the window plays while it drapes. An edit with the same cut starts from its parent's
`state.npz` (`_parent` in the job; the app fills it in). Only public drafting rules: no house pattern is in or behind these blocks.
Measured on 4 CPU cores at h = 0.012: vests 19 to 30 s, skirts 20 to 52 s (a large flared one takes longest to hang still); a vest at h = 0.008
36 s instead of 22 s. A warm edit of a vest took 15 s and ended within 2.6 mm of a run from scratch.

## 7. Optimizer (PR 25, open)
`phlasma optimize check_spec <spec.json>` and `phlasma optimize search <study.json> --out <dir>`: Optuna search over a
design's parameters against its own gates; never changes a limit; resumes from sqlite. Not yet run on the tower.

## 8. VFX nodes (in main)
`phlasma vfx validate|render|probe|patch|live|ops`. Examples in `examples/vfx/`. Secondary to robotics.

## 9. Tower queue and local model
- Batch: `phlasma batch <queue.txt> -j N`. MCP server: `phlasma mcp`.
- The tower (Ubuntu, RTX 4090) runs the long jobs; the DGX Spark (about 4 Dec) is the next machine. Requested jobs always
  go before background improvement; the background loop runs CAD checks, buildability lessons and regression tests.
- Local model brief and `ask_local.py` (GPU-idle gate) live in the private project files under `tower-llm/`.
