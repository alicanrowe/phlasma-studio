# Engineering benchmarks: CADAgentBench, MUSE, published stress cases and planted bad parts (1 Jan 2027)

Simulation only, nothing built. None of these is a leaderboard result and nothing was submitted.

## 1. CADAgentBench: a sample of 10 design tasks

**Feasible: 3 of 10 (30 %). Mean reward: 0.43** (1.557 + 1.334 + 1.392 over 10 tasks). Reward is starting mass over final mass when every visible and hidden requirement is met, else 0.

| Task | Mass before -> after, g | Lowest safety factor: visible / hidden loads | Floor | Result |
|---|---|---|---|---|
| lightweight-battery-shelf-bracket | 1504.1 -> 965.8 | 1.304 / 1.186 | 1.012 | feasible, reward 1.557 |
| lightweight-mate-line-pier-head | 9306.6 -> 6976.1 | 1.823 / 1.657 | 1.67 | feasible, reward 1.334; the hidden value is under the floor, inside the benchmark's own 3 % allowance |
| lightweight-payload-module-mount | 94.7 -> 68.0 | 2.694 / 2.430 | 2.32 | feasible, reward 1.392 |
| lightweight-crank-arm | 409.6 -> 306.3 | 2.370 / **1.827** | 2.0 | **fails two hidden load cases** (wider pedal), reward 0 |
| lightweight-tow-bar-apex-coupler | -> 2719.6 (limit 2713.1) | **0.594** / not run | 0.66 | fails the visible check after 5 tries |
| lightweight-platform-lift-arm | 6972 -> 5221.1 (limit 4880.5) | **0.154** / not run | 0.66 | fails the visible check after 1 try |
| design-suspension-rocker, design-rear-dropout | | | | spec read, no answer |
| design-aero-mount, design-rig-leg-tiedown-spreader | | | | not tried |

The hidden verifier was not run on the two parts that already fail the visible check.

- **What was run.** Dataset [Leoxx/CADAgentBench](https://huggingface.co/datasets/Leoxx/CADAgentBench) revision `7e0cc7f` (tasks CC BY 4.0, arXiv 2612.06015), harness [cadagentbench](https://github.com/cadagentbench/cadagentbench) (Apache-2.0).
  The 10 tasks were drawn with seed 20270101 from the 100 design-track tasks before any was opened. None of the three GPL tasks was drawn. The 2D-to-3D reconstruction track was not run.
- **Who designed the parts.** A Claude agent read each spec and wrote one PHLASMA `step_edit` job per task (`tools/bench_cadagentbench.py`). So the score is for the agent and PHLASMA together. Parts were improved over several rounds against
  the visible `check.py`, which the benchmark allows.
- **Hidden loads.** `tests/` was checked out only after the six answers were final (commit `458f8a9`). No answer was changed afterwards. The crank arm shows why this matters: it passed every visible check and failed two held-out loads.
- **Not the official set-up.** No container; CalculiX 2.21 from apt instead of the benchmark's patched 2.23. The crank arm's starting part gave the published numbers of its spec exactly (409.6 g, safety factors 4.097 / 3.669 / 3.476 / 3.330, 272.6 Hz).
  Feasible and Reward come from the harness's unmodified `guardrail.py`.
- **Order.** Tasks were tried shortest spec first, so the four untouched ones are not a random subset. They count as failed.

What PHLASMA lacked on these tasks
- `step_edit` said `ok` for parts the benchmark rejects: a tow bar with a film of zero thickness at the end of a slot, and parts with sharp inside corners. It reports the volume removed and sets `result_stated: false`, but has no wall or inside-corner check.
- Brep trees take polygons only: arcs had to be written as chords, and a fillet cannot be put on chosen inside edges.
- `solid_fea` has no moment load, bolt, pin or bearing support, so the benchmark's load cases could not be set up in PHLASMA. All strength numbers in the table are the benchmark's.

## 2. MUSE: no score can be given

[MUSE](https://huggingface.co/datasets/dongxiaoyu/MUSE) revision `f8a1dc4` (106 cases, CC BY 4.0), scorer [dong7313/muse](https://github.com/dong7313/muse) `dcb1638` (MIT). Its three stages:

| Stage | Could it run? |
|---|---|
| 1. Code runs | No: it executes CadQuery source, and PHLASMA writes STEP |
| 2. Geometry valid | No: it imports a `validator` package that is not published |
| 2b. Parts do not run into each other | Yes: `evaluate_interpenetration` reads a STEP file |
| 3. Design intent, by rubric | No: a paid LLM judge (Gemini) |

Stage 2b on 10 cases (seed 20270101, drawn from 105; `bookshelf` was left out because its rubric had been read): **7 of 10 free of interpenetration, 3 not made**. Only 4 of the 7 have more than one part (coat rack 23, shoe rack 38, stool 9,
workbench 39); for a single part the check passes by definition. This is a weak check and not a MUSE score.

- All 7 have the planned number of parts. Six have the stated size; the hexagonal stool is 368 x 319 x 454 mm where the prompt says about 368 x 368 x 454 (a regular hexagon cannot be both).
- The three wave vases were not made: no PHLASMA verb lofts a wall through wavy sections.
- PHLASMA rejected one of its own 7 (toothbrush holder): the exact solid is valid, its triangle mesh is open at every mesh size tried, so the STL would be bad.
- Two prompts contradict themselves. The card holder's slot is as deep as the part is high, so it was stopped 5 mm above the desk. The workbench's shelf slats at the stated gap are wider than the space between the legs, so the gap is 4 mm instead of 5.

## 3. Linear static stress against published values

`tools/bench_linear_static.py`, `solid_fea` at two mesh sizes. Error = PHLASMA against the published value. Pages read 1 Jan 2027. "Before" = straight-sided tets, as first published here; "now" = tets on the CAD surface, which
the check uses (Cook's membrane has flat faces only and is unchanged). These are plain readings, before the check adds the mesh change and the error band.

| Case | Published | Coarse before | now | Fine before | now | Source |
|---|---|---|---|---|---|---|
| NAFEMS LE1, elliptic membrane, stress at D | 92.7 MPa | +4.85 % | +1.85 % | -1.99 % | -1.38 % | Abaqus Benchmarks Guide, LE1; geometry from Autodesk Fusion "Static stress 01" |
| Thick cylinder, radial stress at 4.4 in | -9984 psi | -4.29 % | +1.06 % | +1.55 % | +1.24 % | Ansys Mechanical APDL Verification Manual, VM38 |
| Thick cylinder, hoop stress at 4.4 in | 18645 psi | -3.83 % | -0.24 % | +0.94 % | +0.64 % | same |
| Thick cylinder, radial stress at 7.6 in | -468 psi | -12.25 % | +1.98 % | +6.75 % | +2.67 % | same |
| Thick cylinder, hoop stress at 7.6 in | 9128 psi | -1.05 % | -0.37 % | +0.08 % | +0.14 % | same |
| Plate with a hole, peak stress | 3018 psi | +1.23 % | -0.14 % | -14.20 % | -8.19 % | Ansys Workbench Verification Manual, VM-WB-MECH-086 (Roark) |
| Cook's membrane, tip deflection | 23.9 | +0.07 % | +0.07 % | +0.25 % | +0.25 % | ENERCALC verification C-04 (Bergan and Felippa 1985) |
| Cook's membrane, S1 at A | 0.236 | -1.58 % | -1.58 % | +0.03 % | +0.03 % | same |
| Cook's membrane, S2 at B | -0.201 | -0.20 % | -0.20 % | +1.01 % | +1.01 % | same |
| Stepped shaft in bending, fillet stress | 110.96 MPa (Kt 1.743) | -9.84 % | +1.24 % | -8.77 % | +0.61 % | Pilkey's fit, amesweb.info |

**A nodal peak at a coarse hole can still read 8 % low** (0.8 in: three elements to a quarter of the hole). The check covers that with its second mesh and its band: docs/benchmarks/solid_fea.md.

## 4. Planted bad parts: when did PHLASMA say "pass"?

64 cases in `tests/breakit/cases_engineering.py`. Truth comes from hand calculation, published values or construction.

| | Cases (bad / good) | False passes before | now | False alarms before | now | Crashes before | now |
|---|---|---|---|---|---|---|---|
| dev | 32 (25 / 7) | 17 | 0 | 1 | 1, on purpose, see `good-two-solids-glued` | 3 | 0 |
| held out | 32 (25 / 7) | 15 | 0 | 1 | 0 | 1 | 0 |

Fixed here
- `topopt` accepted zero loads, non-finite loads, negative weights, wrong weight counts, volume fractions outside 0 to 1 and supports that let the part move. It refuses them now, and checks that solid material joins load to support.
- The section check read a pushing load as strength to spare and never looked at buckling. It now uses the lower of yield and Euler, about the weakest axis, with a column factor you can set.
- `verify` dropped what a check had listed as not checked, and accepted an FEA run with no safety factor. The record now carries the first and refuses the second.

`good-two-solids-glued` is open again since 2 Jan 2027, on purpose: a file with several solids is refused until the job says `bonded`: true, and the case does not. All 27 cases left open in `solid_fea` had been closed on 1 Jan 2027 by its new check (what it judges: docs/benchmarks/solid_fea.md). They were fixed with all 64 cases in view, **so the held-out half is no longer a blind test of `solid_fea`.**
`finer-mesh-reads-lower` is now refused because its job has psi in MPa fields (E 30e6), not for its stress; the same plate in MPa is judged and fails in `tests/test_solid_fea.py`.

Limits of this table: one author wrote the cases and the fixes. The held-out case `topopt-negative-weight` had no dev twin, and knowing it existed shaped the weights check. The dev case `finer-mesh-reads-lower` was added after the other fixes, from the plate
result above. Modal, buckling and contact benchmarks belong to another lane.
