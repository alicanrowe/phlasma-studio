# How results are judged

**Physics is the judge** (alican, 3 Dec 2026). A design passes when a simulation of the real situation says it works,
with the simulator's own uncertainty included. Fixed rules (2 x motor margin, wall >= half the sheet thickness, ...)
run as fast pre-check *warnings* and never decide pass or fail. When a real part disagrees with the simulator, the
simulator's parameters are calibrated (`cad/calibration.json`, `phlasma cad calibrate`); a new rule is not added.

| Piece | Where |
|---|---|
| Simulated verdicts: motor against load (dynamic move or a hand-calculated need with its calibrated error), flat-part stress (scikit-fem + PyAMG) | `cad/judge.py`, `phlasma cad judge` |
| Mesh convergence on every FE verdict (h and h/2 must agree within 10 %, else it fails) | `plate_judge` |
| Solvers must hit textbook answers (cantilever stress and deflection, minimum-jerk torque, Monte Carlo probability) on every run | `cad/benchmarks.py`, `tests/test_judge.py` |
| Calibration: every parameter has a mean, sd and source; "assumption" until bench-measured; each report lists what is still assumed | `cad/calibration.json` |
| Per-design unknowns: `extra_uncertainty` adds to the model error | job key on a drive or plate |
| Warnings with recorded overrides (who, why, when) | `judge()` `overrides` |
| One evidence record per design: requirement -> check -> verdict, benchmarks, convergence, calibration, safety, gaps, hashes, versions | `phlasma cad evidence`, `cad/evidence.py` |
| Every verdict is logged as a labelled row for the model that will learn to predict it | `design/runlog.py` |

The old limits below are kept as history of what each rule was protecting against; they are now warnings, and the
tables in section 1 describe what the *warnings* check, except where marked "simulated".

A design is not good because a model says so. It is good when every automatic check passes at its limit and the
change shows up in a before/after picture a layman can read.

## 1. Checks (automatic, in `run.json["checks"]`)
| Area | Check | Limit | Where |
|---|---|---|---|
| Drives | motor margin = holding torque (derated to run current) over needed torque | at least 2.0x | `cad buildable` `drives`, `cad/drive.py` |
| Sheet parts | thinnest wall beside a bore | at least half the sheet thickness (floor 1.0 mm) | `cad buildable` |
| Sheet parts | model thickness equals stock; slices match a flat part; units not mistaken for inches | tolerances in `buildable_rules.json` | `cad buildable` |
| Vendors | a known vendor machines the material; stock size exists | warning to read, not skip | `buildable_rules.json` |
| Assembly | parts that drive each other touch (`Mech.mate`); no clash in the swept poses | 0 floating drives; 60+ poses | `cad mech` |
| Clearance | smallest gap on the real geometry, placeholders excluded | Stinger honing gap 2.0 mm today | heat-map `clear` |
| Stiffness | arm tilt under working force | 0.05 degrees budget | stress solver |
| Fasteners | every touching plate pair is held by a screw | none today (34 of 39 not held) | open |
| Cast metal | 5th-percentile wall | at least 0.8 mm | `cad` walls |
| Cloth | `seams_closed`, `no_penetration`, `stretch`, clipping 0.5 mm | per run | `garment` |
| Glove fit | hump score 2 mm; ease bands (knuckle 8-24, pip 3-12, dip 2-12, thumb 3-12, wrist 10-28 mm) | see `LESSONS_fit.md` | `garment glove` |

Limits come from the table above, `buildable_rules.json` and each design's spec. Warnings are not loosened to pass; the simulated verdict is what passes.
An unmeasured gate fails. Leather limits need a pull test of that leather.

## 2. Before/after heat maps
For every mechanism change, produce the same view before and after, on black, same scale: walls, drive margins,
tilt deflection, clearance. Colour and text live in HTML; the data files hold only numbers. Published at
phlasma.com/results/heat-maps. A change that cannot be shown this way is not finished.

## 3. Catches
Every failure a check, a solver, a vendor or a person finds becomes an entry in `catches.json` (what was wrong with
numbers, what changed, basis, status) **and** an automatic check **and** a row in `LESSONS.md`. The catch log is the
record of PHLASMA working. Honest status matters more than a good-looking one: "Fix tested in analysis, not yet in the
design" is a valid status; "fixed" is not, until the design file changed.

## 4. Tests
`python -m pytest tests -q`. Each check has a test that plants the mistake. A new check without one is not done.

## 5. Real-world rule
"Always check for the thing actually working in real life." Calculated is not measured. State which one you have.
