# Blind test of the structural checks: 60 everyday parts

Simulation only, nothing built. Run on 2 Jan 2027, solver as of commit 9f766b66. Cases: `tests/breakit/cases_blind_solid.py`. Runner: `tools/blind_solid.py`.

The 60 jobs, their true answers and their derivations were committed (bac2f9c7) before any of them was run. The author read only the user documents, the six module docstrings, the
`examples/cad/solid_checks` folder and printed error messages. Before that commit a plain bar was sent with deliberately bad keys to learn the key names; one of those jobs (an unused key that is silently
accepted) did solve. Each case then ran once, as written, 300 s limit, two at a time. Right parts have a true margin of 1.99 to 2.68 over what the job asks.

## Result

| Tool | Right parts | Passed | Refused | Crash | Wrong parts | Stopped | Passed | Timeout |
|---|---|---|---|---|---|---|---|---|
| solid_fea | 12 | 10 | 2 | 0 | 12 | 11 | **1** | 0 |
| solid_plastic | 4 | 4 | 0 | 0 | 4 | 3 | **1** (case malformed) | 0 |
| solid_bolted | 5 | 4 | 1 | 0 | 5 | 5 | 0 | 0 |
| solid_contact | 3 | 0 | 2 | 1 | 3 | 2 | 0 | 1 |
| solid_buckling | 3 | 3 | 0 | 0 | 3 | 3 | 0 | 0 |
| solid_modal | 3 | 3 | 0 | 0 | 3 | 3 | 0 | 0 |
| all | 30 | 24 | 5 | 1 | 30 | 27 | **2** | 1 |

"Stopped" counts a failed check and a refused job (`bad_job`). One of the two wrong passes is a fault of the case, not of the tool.

## Wrong verdicts

**Wrong parts passed**

- `fea_w12_wrong_alloy`: the job names 6061-T6 (yield 276) and also types 503 MPa, the yield of 7075. The bar sees 300 MPa. The tool takes 503 without a word and passes at 1.53. Its `material_source` still says "E, yield from materials.py 6061_T6", which is not true of the yield it used.
- `pla_w04_eye_lug`: **case malformed.** The pull was put on the whole bore, so half of it enters behind the hole and never crosses the net section. As typed, a statics cut allows up to 1.53 x and the tool's 1.34 x is plausible. With the
  pull on the front half of the bore (one extra run, not counted) the tool refuses the lug at 0.69 x. `fea_w03_clevis` has the same mistake; it was refused all the same, on the peak beside the hole.

**Right parts refused**

- `fea_r07_cover_plate` (true factor 3.60): "A support may enclose at most 40 % of the part: it encloses at least 67 %". The plate is held on its four edge faces, which enclose nothing. The four supports seem to be taken as one block. `fea_w09_tank_cover` gets the same false row next to two true ones.
- `fea_r12_box_section_arm` (3.99): the inside corners of a square tube run along the stress and raise it little in bending, yet they are given 617 MPa for an assumed 0.2 mm radius. The message does say how to go on (draw the fillet, or `corner_yielding`).
- `bol_r02_lap_joint` (2.72 against 1.3): every strength, slip and clamp row passes (slip factor 2.86). It fails only because the edge pressure of the joint moved 82 % between the meshes.
- `con_r02_stacked_pads` (uniform 55.6 MPa, factor 4.23 against 2): judged on a 104 MPa peak at the rim of the perfectly clamped bottom face, which grows with refinement. solid_fea treats such a rim separately, solid_contact does not.
- `con_r03_press_fit` (2.34 on yield, 2.03 on pressure): the finer mesh gives 4.6 for the shaft, then divides by 8 for an unresolved contact edge. Shaft and hub have the same length, so there is no pressing edge. It also fails on a 97 % change of the hub's displacement. The hub is free to
  turn on the shaft, which may be the cause (not checked).
- `con_r01_levelling_foot` (1.99): killed by the system for lack of memory (8.5 GB in one process) after 272 s, with no message. Run again alone (not counted) it reached the 300 s limit at 8.4 GB.

**No answer:** `con_w01_roller_on_rail`, 300 s limit. Not passed, but no verdict either. Neither Hertz case asked for a very fine mesh: 0.1 mm elements against a contact radius of 0.41 mm for the foot, 0.12 mm against a half-width of 0.18 mm for the roller.

**Right verdict, wrong reason:** `bol_w04_thread_too_short` is refused because "the engaged length 3 mm is longer than the hole, or the mesh is too coarse". The hole is 4 mm deep. Thread stripping, the real fault, is never mentioned.

## How close the numbers are

Where a closed form exists the unbanded values agree well: buckling within 2 % of the Euler or AISC value (the PLA strip 2 % over Euler, as a wide strip should be), modal within 2 %, hook 105 against 101.6 MPa, tab 65.2 against 63.6-64, strap 126 against 125,
angle bracket 82.6 against 79.7 (2D), slip factors 2.96 against 2.93 and 3.11 against 2.97. Most of the gap between the tool's factor and the truth is its own error band (10 to 50 %).

## Confusing to a newcomer

1. By default the console prints `check_failed` and `"ok": false`, not the reason. The reasons are only in the result JSON.
2. `unknown material 'x'` does not list the known names; solid_modal prints a bare `KeyError('x')`.
3. `solid_plastic` and `solid_bolted` are not in `docs/VERBS.md`. The plastic docstring names none of its requirement keys (`min_collapse_factor`, `max_permanent_set_mm`); the error for an unknown key is the only list. An unused key such as `stage` is accepted in silence.
4. `assumes` of the solid_fea strength row shows unfilled text: "corners and short stubs: {SC.ZONE:g} and {SC.ZONE_FAR:g}".
5. A passing plastic check says "this check adds nothing to an elastic one; ... check the units of the loads", which reads as an accusation. It also stops at 1.95 x and calls that a lower bound, so the margin of a good part is not seen.
6. Pressure loads that balance are reported as "total 9.245e-12 N". An open joint reports a mesh change of "nan %".
7. solid_plastic demands `symmetry` true or false for a slice held along z; solid_fea passes the same slice without asking.
8. `picked no boundary faces` does not say where the part is (its extent along z would have shown the typing error at once).
9. "Transforming over 1000 elements to C_CONTIGUOUS" fills the console of most runs.
10. `deep_support: true` is offered as the way out of the false support row; a newcomer who takes it has switched off a real check.

## All cases

Truth / asked: true factor (Hz for solid_modal) over what the job asks. Value: the tool's number for the row that decides. Times in s on a shared 4-core machine.

| Case | Expect | Truth / asked | Verdict | Value | s | Message (first 260 characters of up to two rows) |
|---|---|---|---|---|---|---|
| `fea_r01_shelf_arm` | pass | 3.68 / 1.5 | ok | 3.38 | 6 | The factor of safety must be at least 1.5: it is 3.38. Peak stress 73.64 MPa at (0, -13.33, 10) on the finer mesh, moved up by the change between the meshes to 74.16, raised by the 10 % error band, against 276 MPa. |
| `fea_r02_drilled_strap` | pass | 2.83 / 1.25 | ok | 2.45 | 12 | The factor of safety must be at least 1.25: it is 2.45. Peak stress 126.3 MPa at (-0.321, 4.99, 3.591) on the finer mesh, moved up by the change between the meshes to 131.9, raised by the 10 % error band, against 355 MPa. |
| `fea_r03_shoulder_shaft` | pass | 3.57 / 1.5 | ok | 3.41 | 48 | The factor of safety must be at least 1.5: it is 3.41. Peak stress 97.9 MPa at (41.38, -0.3164, 10.09) on the finer mesh, moved up by the change between the meshes to 98.69, raised by the 10 % error band, against 370 MPa. |
| `fea_r04_c_hook` | pass | 3.5 / 1.5 | ok | 3.07 | 5 | The factor of safety must be at least 1.5: it is 3.07. Peak stress 105 MPa at (-19.97, -1.1, 6.667) on the finer mesh, moved up by the change between the meshes to 105, raised by the 10 % error band, against 355 MPa. |
| `fea_r05_hydraulic_sleeve` | pass | 3.82 / 1.5 | ok | 3.43 | 9 | The factor of safety must be at least 1.5: it is 3.43. Peak stress 62.32 MPa at (15.16, -13.05, 1.667) on the finer mesh, moved up by the change between the meshes to 62.37, raised by the 10 % error band, against 235 MPa. |
| `fea_r06_standoff` | pass | 4.03 / 1.5 | ok | 3.46 | 15 | The factor of safety must be at least 1.5: it is 3.46. Peak stress 53.87 MPa at (0.5349, 2.442, 4.308) on the finer mesh, moved up by the change between the meshes to 53.94, raised by the 10 % error band, against 205 MPa. |
| `fea_r07_cover_plate` | pass | 3.6 / 1.5 | check_failed **WRONG** | 3.45 | 8 | A support may enclose at most 40 % of the part: it encloses at least 67 %, and whatever breaks in there is not seen. Hold only the faces that are really clamped, or set deep_support: true if it really is held that deep. |
| `fea_r08_bent_tab` | pass | 3.19 / 1.5 | ok | 2.84 | 14 | The factor of safety must be at least 1.5: it is 2.84. Peak stress 65.16 MPa at (3.877, 0.3334, 32.12) on the finer mesh, moved up by the change between the meshes to 65.51, raised by the 10 % error band, against 205 MPa. |
| `fea_r09_petg_strap_stl` | pass | 3.58 / 1.5 | ok | 2.48 | 6 | The factor of safety must be at least 1.5: it is 2.48. Peak stress 11.96 MPa at (-0.3774, -2.953, 3.002) on the finer mesh, moved up by the change between the meshes to 12.11, raised by the 50 % error band, against 45 MPa. |
| `fea_r10_angle_bracket` | pass | 2.95 / 1.25 | ok | 2.55 | 18 | The factor of safety must be at least 1.25: it is 2.55. Peak stress 82.58 MPa at (10.32, -0.05453, 68.35) on the finer mesh, moved up by the change between the meshes to 83.71, raised by the 10 % error band, against 235 MPa. |
| `fea_r11_round_handle_stl` | pass | 3.08 / 1.25 | ok | 2.43 | 8 | The factor of safety must be at least 1.25: it is 2.43. Peak stress 91.55 MPa at (-7.889, -7.327e-15, 0) on the finer mesh, moved up by the change between the meshes to 94.56, raised by the 20 % error band, against 276 MPa. |
| `fea_r12_box_section_arm` | pass | 3.99 / 1.5 | check_failed **WRONG** | 2.48 | 20 | A sharp inside corner must keep a factor of at least 1.5: 0.381, an estimate of 617 MPa at (4.58, 16.77, 19.25) for a corner radius of 0.2 mm (assumed: a sharp corner has no finite stress; give corner_radius_mm, or better draw the real fillet). Or, if this is  |
| `fea_w01_net_section` | fail | 0.94 / 1 | check_failed | 0.278 | 5 | The factor of safety must be at least 1: it is 0.278. Peak stress 603.3 MPa at (-0.5722, -4.967, 2.579) on the first mesh (the verdict is clear, so no finer one was made), raised by the 40 % error band, against 235 MPa. // A part under compression must carry at least 1 x the load before it buckles: it carries 0.853 x at least; no elastic buckling found up to there. solid_buckling gives the full answer. |
| `fea_w02_long_shaft` | fail | 0.761 / 1.5 | check_failed | 0.574 | 12 | The factor of safety must be at least 1.5: it is 0.574. Peak stress 460.2 MPa at (41.61, 0.9195, -9.996) on the first mesh (the verdict is clear, so no finer one was made), raised by the 40 % error band, against 370 MPa. |
| `fea_w03_clevis` | fail | 0.92 / 1.25 | check_failed | 0.432 | 5 | The factor of safety must be at least 1.25: it is 0.432. Peak stress 456.2 MPa at (20.08, -4.999, -7.519) on the first mesh (the verdict is clear, so no finer one was made), raised by the 40 % error band, against 276 MPa. // A part under compression must carry at least 1.25 x the load before it buckles: it carries 1.05 x at least; no elastic buckling found up to there. solid_buckling gives the full answer. |
| `fea_w04_hook_overload` | fail | 0.771 / 1 | check_failed | 0.528 | 4 | The factor of safety must be at least 1: it is 0.528. Peak stress 317.9 MPa at (-19.85, 2.412, 5) on the first mesh (the verdict is clear, so no finer one was made), raised by the 40 % error band, against 235 MPa. // A part under compression must carry at least 1 x the load before it buckles: it carries 0.935 x (elastic buckling at 76.1 x). solid_buckling gives the full answer. |
| `fea_w05_thin_pipe` | fail | 0.832 / 1 | check_failed | 0.557 | 7 | The factor of safety must be at least 1: it is 0.557. Peak stress 353.9 MPa at (16.99, 10.55, 13.75) on the first mesh (the verdict is clear, so no finer one was made), raised by the 40 % error band, against 276 MPa. // A part under compression must carry at least 1 x the load before it buckles: it carries 0.771 x at least; no elastic buckling found up to there. Thin curved wall: lowered for small dents (NASA SP-8007). solid_buckling gives the full answer. |
| `fea_w06_yield_in_pa` | fail | 0.828 / 1.5 | bad_job | - | 2 | solid_fea: yield = 2.76e+08 MPa is not a real material; yield_mpa is in MPa (steel about 250) |
| `fea_w07_load_missed` | fail | 0.836 / 1.5 | bad_job | - | 2 | solid_fea: load selector {'plane': 'z', 'at': 10} picked no boundary faces |
| `fea_w08_deep_clamp` | fail | 0.789 / 1.5 | check_failed | 3.33 | 4 | A support may enclose at most 40 % of the part: it encloses at least 70 %, and whatever breaks in there is not seen. Hold only the faces that are really clamped, or set deep_support: true if it really is held that deep. |
| `fea_w09_tank_cover` | fail | 0.562 / 1 | check_failed | 0.417 | 16 | The factor of safety must be at least 1: it is 0.417. Peak stress 350.8 MPa at (-100, -0.4547, 3) on the first mesh (the verdict is clear, so no finer one was made), raised by the 40 % error band, against 205 MPa. At least 67 % of the part lies inside a suppor // A part under compression must carry at least 1 x the load before it buckles: it carries 0.965 x at least; no elastic buckling found up to there. solid_buckling gives the full answer. |
| `fea_w10_bent_tab_overload` | fail | 0.798 / 1 | check_failed | 0.565 | 6 | The factor of safety must be at least 1: it is 0.565. Peak stress 259.3 MPa at (3.102, -1.75, 30.78) on the first mesh (the verdict is clear, so no finer one was made), raised by the 40 % error band, against 205 MPa. |
| `fea_w11_pla_clip_stl` | fail | 0.625 / 1 | check_failed | 0.405 | 4 | The factor of safety must be at least 1: it is 0.405. Peak stress 82.33 MPa at (0, 2.857, 0) on the first mesh (the verdict is clear, so no finer one was made), raised by the 50 % error band, against 50 MPa. // The part may move by at most 0.1 x its size: it moves 7.937 mm, 0.2 x, so its shape changes too much for this method. |
| `fea_w12_wrong_alloy` | fail | 0.92 / 1.25 | ok **WRONG** | 1.53 | 9 | The factor of safety must be at least 1.25: it is 1.53. Peak stress 295.1 MPa at (0, -13.33, 10) on the finer mesh, moved up by the change between the meshes to 299.6, raised by the 10 % error band, against 503 MPa. |
| `pla_r01_short_arm` | pass | 3.45 / 1.5 | ok | 1.95 | 4 | The part must carry at least 1.5 x the service load (total 400 N) before it gives way: it still carries 1.95 x on the finest mesh, where the run was stopped (a LOWER BOUND, collapse was not reached); 1.945 x after taking off the change between the meshes. Firs |
| `pla_r02_drilled_strap` | pass | 3.52 / 1.5 | ok | 2.13 | 8 | The part must carry at least 1.5 x the service load (total 1e+04 N) before it gives way: it still carries 2.133 x on the finest mesh, where the run was stopped (a LOWER BOUND, collapse was not reached); 2.132 x after taking off the change between the meshes. F |
| `pla_r03_built_in_beam` | pass | 3.62 / 1.5 | ok | 2.01 | 18 | The part must carry at least 1.5 x the service load (total 1300 N) before it gives way: it still carries 2.014 x on the finest mesh, where the run was stopped (a LOWER BOUND, collapse was not reached); 2.007 x after taking off the change between the meshes. Fi |
| `pla_r04_spacer_stl` | pass | 3.48 / 1.5 | ok | 1.95 | 4 | The part must carry at least 1.5 x the service load (total 5000 N) before it gives way: it still carries 1.95 x on the finest mesh, where the run was stopped (a LOWER BOUND, collapse was not reached); 1.949 x after taking off the change between the meshes. Fir |
| `pla_w01_long_arm` | fail | 0.87 / 1.5 | check_failed | 0.972 | 34 | The part must carry at least 1.5 x the service load (total 900 N) before it gives way: it gives way at 0.9775 x on the finest mesh (the load stops rising while the displacement keeps growing); 0.9722 x after taking off the change between the meshes. First yiel // Load factor allowing for buckling and for the shape the part bends into must be at least 1.5: no buckling under this load, so it stays 0.972. |
| `pla_w02_burst_sleeve` | fail | 0.865 / 1.25 | check_failed | 0.787 | 33 | The part must carry at least 1.25 x the service load (total 9.245e-12 N) before it gives way: it gives way at 0.7873 x on the finest mesh (the load stops rising while the displacement keeps growing); 0.7873 x after taking off the change between the meshes. Fir // A flat face is held only along its normal (z = -5): set `symmetry` true (the part is cut there, and loads are those on the modelled part) or false (it really is a two-sided guide). |
| `pla_w03_stays_bent` | fail | 0.087 / 1 | check_failed | 1.23 | 18 | After the service load is taken off, no point may stay displaced by more than 0.01 mm: the most is 0.0642 mm (0.0556 mm on the finest mesh, plus the change between the meshes), with up to 95.8 MPa locked in. |
| `pla_w04_eye_lug` | fail | 0.903 / 1.25 | ok **WRONG** | 1.33 | 30 | The part must carry at least 1.25 x the service load (total 2.2e+04 N) before it gives way: it gives way at 1.344 x on the finest mesh (the load stops rising while the displacement keeps growing); 1.333 x after taking off the change between the meshes. First y |
| `bol_r01_tension_joint` | pass | 2.42 / 1 | ok | 0.5 | 18 | B1: 50 % of the smallest preload is left clamping the parts under load (6930 N on the finer mesh); at least 10 % is required. |
| `bol_r02_lap_joint` | pass | 2.72 / 1.3 | check_failed **WRONG** | 0.822 | 25 | refining the mesh 1.5x changes the judged numbers by at most 82 % (joint/top edge pressure); limit 5 %. Not counted: B1 slip (5.6 %), B2 slip (91 %), top max von Mises (15 %), top section stress (22 %), bottom section stress (21 %): moved by |
| `bol_r03_tapped_cover` | pass | 2.16 / 1 | ok | 0.45 | 50 | B1: 45 % of the smallest preload is left clamping the parts under load (1042 N on the finer mesh); at least 10 % is required. |
| `bol_r04_machine_foot` | pass | 2.93 / 1.3 | ok | 2.96 | 55 | joint: at the smallest preload the joint passes 1700 N sideways and 5.337e-05 Nm of twist over faces pressed with 2.513e+04 N at friction 0.2; friction can hold 2.96 times that (bolt shanks are not counted as help), at least 1.3 times is r |
| `bol_r05_collar_torque` | pass | 2.97 / 1.3 | ok | 3.11 | 13 | joint: at the smallest preload the joint passes 500 N sideways and 0.0001086 Nm of twist over faces pressed with 7775 N at friction 0.2; friction can hold 3.11 times that (bolt shanks are not counted as help), at least 1.3 times is requir |
| `bol_w01_joint_opens` | fail | 0.672 / 1 | check_failed | 0 | 16 | B1: at the smallest preload (1.385e+04 N, less 11 um of embedding) 0 % of the clamped face in the pressure cone round the bolt stays together under load (gap under 0.3 um) (0 % on the finer mesh, 99 % after tightening); at least 60 % is req // B1: 0 % of the smallest preload is left clamping the parts under load (0 N on the finer mesh); at least 10 % is required. |
| `bol_w02_lap_slips` | fail | 0.34 / 1.3 | check_failed | 0.198 | 18 | B1: the clamped faces round the bolt slip 198 um under load at the smallest preload; at most 10 um is allowed. // B1: with bending (284 MPa, 8.88 Nm) and half the tightening torsion (82.4 MPa) the bolt's worst stress is 701 MPa; yield 640 MPa over that is 0.913, at least 1 is required. |
| `bol_w03_overtightened` | fail | 0.71 / 1.1 | check_failed | 0.711 | 12 | B1: at the largest preload (preload 1.333e+04 N from 16 Nm at nut factor 0.2, scatter 1.6 (default, torque wrench): 1.026e+04 to 1.641e+04 N) the bolt carries 1.641e+04 N under load, 815.4 MPa on its stress area; proof stress 580 MPa over // B1: with bending (0.346 MPa, 0.0044 Nm) and half the tightening torsion (171 MPa) the bolt's worst stress is 867.9 MPa; yield 640 MPa over that is 0.737, at least 1 is required. |
| `bol_w04_thread_too_short` | fail | 0.61 / 1 | bad_job | - | 3 | solid_bolted: bolt 'B1': the thread finds only 88 % of its hole wall in 'bottom': the engaged length 3 mm is longer than the hole, or the mesh round the hole is too coarse (give a smaller bolt_mesh_mm) |
| `bol_w05_tall_post` | fail | 0.801 / 1.3 | check_failed | 0 | 99 | B1: at the smallest preload (1.385e+04 N, less 11 um of embedding) 0 % of the clamped face in the pressure cone round the bolt stays together under load (gap under 0.3 um) (0 % on the finer mesh, 99 % after tightening); at least 60 % is requi // B1: 0 % of the smallest preload is left clamping the parts under load (0 N on the finer mesh); at least 10 % is required. |
| `con_r01_levelling_foot` | pass | 1.99 / 1 | crash **WRONG** | - | 272 | no message |
| `con_r02_stacked_pads` | pass | 2.11 / 1 | check_failed **WRONG** | 1.61 | 8 | factor of safety against yield 1.61 in 'lower' (2.26 on the finer mesh, lowered by the mesh change to 1.93 and by the known error band / 1.2; von Mises 103.8 MPa, surface and interior) must be at least 2. // refining the mesh 1.5x changes the judged numbers by at most 21 % (lower max von Mises); limit 5 %. |
| `con_r03_press_fit` | pass | 2.03 / 1 | check_failed **WRONG** | 0.537 | 24 | factor of safety against yield 0.537 in 'shaft' (4.6 on the finer mesh, lowered by the mesh change to 4.3 and by the known error band / 8, for a peak at the edge of a contact that the mesh does not resolve; von Mises 93.38 MPa, surface and i // refining the mesh 1.5x changes the judged numbers by at most 97 % (hub max displacement); limit 5 %. |
| `con_w01_roller_on_rail` | fail | 0.455 / 1 | timeout | - | 300 | no message |
| `con_w02_load_off_centre` | fail | 0.469 / 1 | check_failed | 0.334 | 11 | seat: 33.4 % of the whole selected face of 'block' stays in contact (33.4 % on the finer mesh, lowered by the mesh change); at least 80 % is required. |
| `con_w03_press_fit_too_tight` | fail | 0.413 / 1 | check_failed | 0.336 | 13 | factor of safety against yield 0.336 in 'hub' (0.412 on the finer mesh, lowered by the mesh change to 0.403 and by the known error band / 1.2; von Mises 570.9 MPa, surface and interior) must be at least 1. // refining the mesh 1.5x changes the judged numbers by at most 95 % (hub max displacement); limit 5 %. Not counted: shaft max von Mises (7.6 %). A peak at a sharp edge need not settle, and moved by 2x that change (10x if it is above  |
| `buc_r01_flat_leg` | pass | 6.69 / 3 | ok | 6.71 | 10 | Load factor allowing for yield must be at least 3: it is 6.71 (stress at elastic buckling 70.3 MPa, below yield 235 MPa). |
| `buc_r02_tube_strut` | pass | 4.5 / 2 | ok | 4.37 | 34 | Load factor allowing for yield must be at least 2: it is 4.37 (stress at elastic buckling 383 MPa, ABOVE yield 276 MPa: the elastic factor overstates the strength). |
| `buc_r03_square_post_stl` | pass | 4.68 / 2 | ok | 4.63 | 11 | Load factor allowing for yield must be at least 2: it is 4.63 (stress at elastic buckling 257 MPa, ABOVE yield 205 MPa: the elastic factor overstates the strength). |
| `buc_w01_thin_rod` | fail | 0.665 / 2 | check_failed | 0.58 | 21 | Lowest buckling load factor must be at least 2: it is 0.662 (0.665 on the finer mesh, less the change between the meshes). // Load factor allowing for yield must be at least 2: it is 0.58 (stress at elastic buckling 11.9 MPa, below yield 205 MPa). |
| `buc_w02_printed_leg_stl` | fail | 0.864 / 1.5 | check_failed | 0.772 | 24 | Lowest buckling load factor must be at least 1.5: it is 0.88 (0.881 on the finer mesh, less the change between the meshes). // Load factor allowing for yield must be at least 1.5: it is 0.772 (stress at elastic buckling 0.3 MPa, below yield 50 MPa). |
| `buc_w03_modulus_in_pa` | fail | 0.545 / 1.5 | bad_job | - | 2 | solid_buckling: E = 6.9e+10 MPa is not a real material; E_mpa is in MPa (steel about 200000) |
| `mod_r01_printed_arm_stl` | pass | 195 / 90 | ok | 197 | 6 | The lowest natural frequency must be at least 90 Hz: 197.5 Hz (198 Hz computed, less the 0.54 Hz it moved between the meshes). |
| `mod_r02_camera_mount` | pass | 205 / 100 | ok | 207 | 4 | The lowest natural frequency must be at least 100 Hz: 207.2 Hz (207.5 Hz computed, less the 0.23 Hz it moved between the meshes). |
| `mod_r03_cover_panel` | pass | 1.2e+03 / 500 | ok | 1.19e+03 | 27 | The lowest natural frequency must be at least 500 Hz: 1193 Hz (1195 Hz computed, less the 2.7 Hz it moved between the meshes). |
| `mod_w01_on_motor_speed` | fail | 0.0109 / 0.15 | check_failed | 0.00308 | 4 | No natural frequency may lie within 15 % of 220 Hz (motor at full speed): nearest is mode 1 at 219.3 Hz, 0.308 % away after allowing for the 0.48 Hz it moved between the meshes. |
| `mod_w02_heavy_sensor` | fail | 51.6 / 80 | check_failed | 52 | 4 | The lowest natural frequency must be at least 80 Hz: 52.03 Hz (52.14 Hz computed, less the 0.11 Hz it moved between the meshes). |
| `mod_w03_density_in_g_cm3` | fail | 65.3 / 120 | bad_job | - | 2 | solid_modal: rho_kg_m3 2.7 is outside 10 to 25000: the unit is kg/m3 (steel 7850, not 7.85) |
