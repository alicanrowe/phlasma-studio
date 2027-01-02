# `verify` and the generators: attacks on the sealed record

**Simulation only, nothing built.** Cases: `tests/breakit/cases_verifier.py`. Independent formulas: `tests/generator_truth.py`. Run on 1 Jan 2027, this VM,
base commit eed5dcd. No LLM in the judging. Cases, fixes and held-out split were all written in one lane by one author, so the held-out score
shows that the fixes were not tuned case by case; it is not an outside test.

## Score

| 104 cases (81 bad, 23 good) | False passes | False alarms | Crashes |
|---|---|---|---|
| dev before (40 bad, 13 good) | 32 | 0 | 1 |
| dev after | 0 | 0 | 0 |
| held-out before (41 bad, 10 good) | 28 | 1 | 5 |
| held-out after | 1 | 0 | 0 |

Passing at the time, closed afterwards and no longer held out (the job must now state a material or class, see [false_passes.md](false_passes.md)): E = 207 typed in an MPa field for a 207 GPa steel. 207 MPa is also a real soft plastic, and the job holds nothing that tells them apart.

## Published examples (`tests/test_generators_published.py`)

Error is against the printed answer. All pages opened 1 Jan 2027.

| Generator or check | Examples | Largest error allowed by the test | Source |
|---|---|---|---|
| spring | 10-3 (rate, Sut, Ssy, Kb), rates of 10-5, 10-6, 10-7, stability 10-7 | 0.5 % on rate, 0.05 % on 10-3 | A |
| screw jack | 8-4, 8-10; GCU Q1, Q3, Q5; columns 4-127, 4-128 | 0.2 % | A, B |
| bolts | 8-11 member stiffness; 8-33 | 0.1 %; 8-33: proof 1 %, separation 5 % (the whole shank is taken at the thread's stress area: C 0.23, printed 0.263) | A |
| bearing life | Koyo examples 2, 5, 6 | 0.5 % | C |
| fatigue | 6-25, 6-26 (Goodman and Gerber), 6-27a | 0.007 on the factor | A |
| key | 13.1, 13.2 | 0.8 % | D |
| spur gear | 14-3 contact stress and factor; 14-1 velocity factor only | 0.3 %; 0.01 | E |
| tube | Engineering ToolBox example; 3-107, 3-109 | 0.1 % | A, F |

Gear 14-1: its printed load, 1434.5 N, does not follow from its own inputs (they give 1591 N), so only the speed and the velocity factor are compared.
**Lewis bending stress therefore has an independent calculation here but no published answer.**

- A: Shigley 11th ed. solutions, Oakland University copy, `https://www.secs.oakland.edu/~latcha/ME4300/SM_PDF/CH<n>.pdf` (chapters 3, 4, 6, 8, 10)
- B: GCU, Design of Power Screws tutorial, https://edshare.gcu.ac.uk/3249/2/files_w11/EDA2_Power_Screws_Tut.pdf
- C: https://koyo.jtekt.co.jp/en/support/bearing-knowledge/5-7000.html (static factors: 5-5000.html, table 5-10)
- D: https://www.uomus.edu.iq/img/lectures21/MUCLecture_2024_1115192.pdf
- E: Budynas, ch. 14 sample, https://highered.mheducation.com/sites/dl/free/9814595284/1054140/Budynas_Chapter_14.pdf
- F: https://www.engineeringtoolbox.com/stress-thick-walled-tube-d_949.html
- Preload scatter and separation: NASA-STD-5020B, equations 3 to 5

No published worked example was found for a whole **clamp, stage or honing guide**. No openable source was found for the plate loaded on part of its area (the vessel's cap):
that formula is our own integration of the plate equation, checked by a separate numerical integration.

## Accepted designs against independent formulas

`tools/sweep_generators_independent.py`: random requirements, wider than `generator_contract.GRIDS`. "Wrong" = failed its own record, failed the independent check, or crashed.

| Generator | Cases | Verified | Refused | Wrong after | Wrong before the fixes |
|---|---|---|---|---|---|
| pressure vessel | 60 | 46 | 14 | 0 | 29 (26 caps too thin, worst: true factor 0.56 where 1.0 was promised) |
| spring | 60 | 29 | 31 | 0 | 10 (fatigue below 1e7 cycles was not checked) |
| shaft and bearing | 60 | 49 | 11 | 0 | 0 |
| screw jack | 60 | 31 | 29 | 0 | not run |
| shaft key | 60 | 37 | 23 | 0 | not run |
| spur gear | 60 | 59 | 1 | 0 | not run |
| stage | 30 | 28 | 2 | 0 | 1 of the first 12 (refused now) |
| clamp | 9 | 6 | 3 | 0 | 1 of the first 8 (refused now) |
| honing guide | 1 (the example, 7 angles) | 1 | 0 | 0 | angles agree with a bisection to 0.01 deg |

The screw jack, key, gear and vessel sweeps ran before the last edits (surface factor, motor ramp), which those generators do not use. Shaft and spring were run again after them, 30 each: 0 wrong.
The independent formulas share the repo's data tables (materials, motor chart, gear Y), so an error in a table is not caught here.

## What was wrong (all fixed, each with a case or a test)

| Where | What passed |
|---|---|
| `verify.py` `_validate` | misspelled or unknown keys, empty stages, NaN, infinity and text as numbers, values no material has: the check was skipped or meaningless and the record said verified |
| `verify.py` `_assumed`, `_open` | defaults and checks left open left no trace in the record; now written in the row and in `limits_of_this_record` |
| `verify.py` `_StageCache` | a changed model file, library or data file could replay an old result; the key is now content, not time |
| `verify.py` statics, winding | a loaded joint without a rating passed; the winding was checked at a lower current than the drives use |
| `assure/verify.py`, `rust/phlasma-verify/src/verify.rs` | a record whose number contradicts its own verdict was accepted |
| `drives.py` `_available` | **the torque of the ramp was compared with the motor's torque at a standstill** when the cruise is long, or between samples: stages read 2 to 5 % high, up to 2.4x possible on the 17HS19 chart at 1200 rpm |
| `drives.py` `check_drive` | margin 1.4953 was rounded to 1.50; efficiency 60 for 60 %; current above the chart's; belt without its load |
| `lifecycle.py` | compressive mean stress credited, no first-cycle yield, axial load without its factor, static bearing rating ignored, axial bearing load without X and Y, one cone for the bolted members, preload without scatter; surface factor is now the lower of the 10th and 11th edition fits |
| `judge.py`, `gdt.py`, `tolerance.py`, `friction.py` | wrong-sign or zero loads, negative tolerances, a stack with no limit, a screw that jams |
| `elec/checks.py` | axes starting together above the supply's maximum; loads with no supply |
| `generator_contract.py` `check_requirements` | negative loads and factors below 1 picked the smallest part |
| `pressure_vessel.py` `cap_stress` | cap supported at the bore instead of the bolt circle |
| `spring.py`, `shaft_bearing.py`, `clamp.py`, `stage.py` | see the table above; also a shoulder that was checked but not drawn, and a clamp frame not checked at the full hand torque |

## Flagships (owners: not this lane; baselines not edited)

`import OCP` fails on this VM, so `tests/test_regression.py` skips under pytest. Its `run_*` functions were called directly.

- clamp, honing guide, XY stage: verified, within the baselines. Stage x margin 5.5 -> 5.4 from the ramp check.
- **stinger_r14: red.** (1) Five axes starting together draw about 6.63 A from a 6.5 A supply: state `settings.axes_moving_together` or fit a larger supply. `tests/test_elec.py::test_stinger_r14_netlist_passes` fails for the same reason.
  (2) The 17HS19 runs at 1.8 A in the Y and Z drives but its winding is checked at 1.4 A; at 1.8 A it reaches 133.4 C against 130 C.
  (3) Margins move with the ramp check: X stage 5.22 -> 4.94 (outside the 3 % band of the baseline), pitch 2.05 -> 2.01; all still above 1.5.
  Its `purchasable` check is left open by the manifest and fails; the record now says so.
  Closed in the design on 1 Jan 2027 (r15): 1.7 A on Y and Z, a 7.8 A supply, and a baseline from the r15 masses.
- K mold: not run, its STL set is not on this VM.

## Not covered

- `judge.plate` leaves out the elements touching a support. On four cantilevers it read 9 to 13 % below the beam's root stress, with the same sign at every load. Not changed; its probability margin is meant to cover it, and that was not proven.
- Surface finishes other than machined and cold-drawn (ground, hot-rolled, as-forged) keep the older fit without a second source.
- Vessel flange, bolt bearing and thread strip in the tube are not sized (stated in the record). Clamp: straight-beam stress only, no stress rise at the sharp inner corners.
- The stage cache does not see environment variables, the clock, or files read by compiled code outside the job folder (stated in the code).
