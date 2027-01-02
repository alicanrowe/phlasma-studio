# PHLASMA on CADGenBench: an honest local run (simulation only, nothing built)

**This is not the official CAD Score.** The benchmark's ground truth is held privately and nothing was submitted to its leaderboard. Below: what could be
scored locally, on a fixed seeded sample, with the benchmark's own validity gate and a written list of dimensions checked independently of PHLASMA.

| | |
|---|---|
| Benchmark | CADGenBench 0.1.0, commit `33304cf` (github.com/huggingface/cadgenbench), Apache-2.0 |
| Inputs | HF dataset `HuggingAI4Engineering/cadgenbench-data`, revision `f76f9655`, ODC-BY. Downloaded by the script, not kept in this repo |
| Samples | seed 20270101: 8 of 49 drawings, 8 of 32 edits. Seed 20270103: 8 and 8 more. Seed 20270105: 8 more drawings. 41 of 81 tasks not run |
| Who read the drawings | a Claude agent, which wrote each PHLASMA job by hand in `tools/bench_cadgenbench.py`. So this measures agent plus PHLASMA; the script replays the jobs |
| Kernel | first run: build123d 0.12.0 / OCP 7.9.3.1. Second sample and repeat: build123d 0.14.0 / OCP 8.0.1.2, with the benchmark's gate run under OCP 7.9 (it breaks on 8.0) |
| Why drawings were missed | [drawing_reading.md](drawing_reading.md): causes of the 13 misses, and a practice round |
| Attempts | first sample: jobs were revised against PHLASMA's checks, the gate and the dimension list, several times for some ids. No ground truth was seen. It is not a one-shot score. Second sample: first attempts reported on their own. Third sample: one shot |

Run it: `python tools/bench_cadgenbench.py --data DIR --cgb CADGENBENCH_CLONE --out OUT [--sample first/fresh/model3] [--attempt 1/2/3] [--gate-python PY] [--part gen edit fixtures planted] [--only 132]`, with PHLASMA and the clone's `src` on the path.
`--gate-python` is the Python of an environment with OCP 7.9. Attempt 3 is the set written after the capabilities were built.
The `planted` part also needs libEGL, for open3d.

## First sample, first run

| Task | N | Every stated dimension met and gate valid | Part made, not complete | PHLASMA cannot express it |
|---|---|---|---|---|
| Drawing to part | 8 | **2** (132, 135) | 1 (101) | 5 (115, 116, 123, 142, 143) |
| Edit a STEP | 8 | **7** | 1 (250) | 0 |

"Dimension met" means points placed from the drawing's numbers, just inside and just outside the expected surface, fall on the right side of the written STEP
according to OpenCascade's solid classifier. No PHLASMA code takes part. The list is the agent's own reading, so a misread drawing would pass it.

On the 11 parts made, PHLASMA's own verdict (`part_check` or the `step_edit` checks) agreed with gate plus dimensions every time: 9 ok, 2 failed.
The same agent wrote both lists, so that is a consistency check, not proof. The planted parts below are the stronger test.

### Drawings

| id | Dimensions met | Gate | PHLASMA | Missing, or not stated on the drawing |
|---|---|---|---|---|
| 101 | 27 / 28 | valid | check_failed | R2.5 where the four corner bosses meet the rim: `brep.py` cannot fillet chosen edges. Boss diameter unstated, scaled as 28 |
| 132 | 17 / 17 | valid | ok | bore under the dia 70 recess unstated, scaled as dia 62; small edge breaks are drawn but not dimensioned |
| 135 | 19 / 19 | valid | ok | height of the ear slots unstated, scaled as 9.5 |
| 115 | not built | | | formed sheet metal: louvres, rolled bead, formed cut-out, closed hems |
| 116 | not built | | | arc outlines in `feature_tree`, 5 degree pocket draft, fillets on chosen edges |
| 123 | not built | | | arc outlines, different radii on chosen edges of a ribbed casting |
| 142 | not built | | | arc outline, free-form bulge (a loft) |
| 143 | not built | | | arc outlines, sketches on tilted planes |

Three gaps account for most of it: **arcs in extruded outlines** (4 of 8), **fillets on chosen edges** (3 of 8), **sketches on tilted planes, draft and loft** (3 of 8).

### Edits

| id | Volume change (mm3) | By hand (mm3) | Probes met | Gate | PHLASMA | Reading |
|---|---|---|---|---|---|---|
| 208 | -539.67 | -539.63 | 2 / 2 | valid | ok | request says -X; the only end with both edges chamfered is at -Z in the file |
| 209 | 31014.28 | 31014.32 | 2 / 2 | valid | ok | the plate is thickened; the bent flange keeps its thickness |
| 218 | -514.80 | -514.80 | 1 / 1 | valid | ok | request says +Z; the only boss with a foot fillet faces -Z |
| 224 | 585.64 | none | 2 / 2 | valid | ok | |
| 231 | 4380.23 | none | 2 / 2 | valid | ok | 10 mm in all, 5 per side |
| 243 | 95.21 | none | 2 / 2 | valid | ok | |
| 248 | 64677 | none | 3 / 3 | valid | ok | |
| 250 | 4049.19 | none | 3 / 3 | **invalid** | check_failed | "next nearest mounting hole" read as the dia 13 hole 39 mm away |

208 and 218 name a direction that does not match the file's axes. If the reference follows the words instead, they are wrong.

250: the benchmark's gate rejects the **untouched input** as well (non-manifold mesh). Reading that input and writing it back with no edit already moves one B-spline
face by 0.012 mm, which PHLASMA reports under `unchanged_elsewhere`. The failure is left standing.

## Second sample, answered before any code was touched

Eight more drawings and eight more edits, drawn with seed 20270103 from what the first sample did not use. Jobs and dimension lists were committed (`844d349`) before they were run.
The headline is the first attempt. Nothing below it is blind.

| | N | First attempt | After PHLASMA's own error messages | After new capabilities (not blind) |
|---|---|---|---|---|
| Drawing to part | 8 | **0** | 0 complete; 128 made with 21 of its 22 dimensions met | no change |
| Edit a STEP | 8 | **4** (204, 211, 215, 246) | 4 | 5 (212 added) |

| Drawing | First attempt |
|---|---|
| 128 | no part: the agent wrote an over-constrained sketch and PHLASMA refused it. Corrected, 21 dimensions measure right, PHLASMA ok, gate valid. **Uncertain:** the sheet also says R68.00 where no edge is drawn. It is left out and counted as not met |
| 111, 145 | not built: dimensions that could not be read with certainty (kidney grooves and lugs; roller seats shown only in a pictorial view) |
| 113, 129 | not built: flat patterns with bend lines, and no verb folded one |
| 120, 127 | not built: shell (both), a smooth loft from a box to a round neck (127), fillets where features meet |
| 147 | not built: fillet where blade meets disc; draft on an outline with sharp corners at arcs |

| Edit | Volume change (mm3) | By hand | Probes | Gate | PHLASMA | Reading |
|---|---|---|---|---|---|---|
| 204 | -5.79 at the time, 0.01 with the corrected volume (see below) | 0 | 2 / 2 | valid | ok | **Uncertain:** the request says the holes are 20 apart, the file has 24. Moved to the 30 asked for |
| 211 | 55244.74 | 55231.94 | 2 / 2 | valid | ok | the raised wall meets six small spline faces at a 6 to 8 degree kink. Today's `move_face` fails this until `allow_step` says it is wanted. Took 15 minutes; a rerun on the final code was cut off at 10 |
| 215 | 602.87 | 602.87 | 3 / 3 | valid | ok | thickened outward |
| 246 | -165.93 | -165.95 | 4 / 4 | valid | ok | |
| 201, 249 | | | | | not made | the wall to move ends in fillets, and nothing moves a wall with its fillets |
| 203 | | | | | not made | 7 blades to 5: nothing repeats or re-spaces an existing feature |
| 212 | | | | | not made | fillet round an outline of 40 arcs; only full circles could be filleted |

## Third sample, one shot

Eight drawings nobody had opened, drawn with seed 20270105. **2 of 8 complete, 490 of 524 stated dimensions met.** Complete means every dimension the examiner was sure of is met, no stated feature is missing and the benchmark's gate is valid.

| Drawing | Dimensions met | Gate | Complete | What missed |
|---|---|---|---|---|
| 103 sheet metal bracket | 88 / 88 | valid | **yes** | |
| 119 small housing | 68 / 68 | valid | **yes** | |
| 121 octagonal hub | 49 / 52 | valid | no | 15.08 was taken for the rib width; it belongs to a pocket. Small rounds left off |
| 122 two-arm yoke | 109 / 120 | valid | no | recess end at 113 degrees for 120.3; ten sizes about 0.1 off because rounded chains were taken as exact |
| 124 lever | 31 / 39 | **invalid** | no | 0.5 rounds left off; five pocket wall lengths 0.05 to 0.14 off; one face the gate cannot mesh |
| 126 gearbox housing | 57 / 64 | valid | no | oval bosses built as an ellipse, the sheet gives arcs of R68.7 |
| 131 bearing carrier | 59 / 63 | valid | no | one window 0.06 to 0.14 off; 64.45 short by 0.052 |
| 149 flange ring | 29 / 30 | valid | no | 13.7 on a pocket corner; the sheet conflicts with itself there |

**Who did what.** Two builder agents, four drawings each, with PHLASMA and its reading guide and no other help. They delivered once. A third agent examined. It wrote its list of dimensions from the sheets alone and fixed it before it looked at any
answer, measured the STEP files with its own code on the bare kernel, and shared no code with PHLASMA or the builders. It read the builders' notes last, to name causes; no status changed.

**Judgement calls by the examiner.** They could be made differently:

- Tolerance is 0.05 mm, or half the last printed digit where that is coarser. At half the last printed digit throughout, 20 of the 486 lengths, radii and angles it passed would also miss (4 of them on 119, 1 on 103).
- Counted as not met though the sheet contradicts itself: "R5" on pocket floors drawn at about 2.5 (124, twice), 13.7 (149), and the hole counts 21 and 33 where 22 and 32 are drawn (126, marked unsure).
- 15.08 and 35.51 on 121 are "could not measure": their end points are not clear enough on the sheet to fail a part on. They still count in the 52.
- Shape that is drawn but not printed is noted and does not count: missing R1 rounds on 121, the recess corner on 122, a chamfer on 149. So "complete" says nothing about sizes the sheet does not state. Thickness 2.0 on 103 is not printed either.

**What was built because of it**, tested on these same eight drawings, so no longer blind: [drawing_reading.md](drawing_reading.md#after-the-third-sample).

## Fourth sample, one shot

Plan, committed before any sheet of it was opened: sixteen drawings drawn with seed 20270107 from the 25 never used; nine stay unseen. Four builders, four drawings each, one delivery. Two examiners, eight each, fix their list of dimensions
from the sheets alone before they see an answer. Same rule for "complete" and same tolerance as the third sample. Main number: complete parts of 16, against 2 of 16 for the two
earlier samples of unseen sheets together (0 of 8 and 2 of 8). Fisher's exact test, two-sided: 9 or more is a gain beyond luck (p = 0.02), 8 is borderline (0.05), fewer proves nothing. Second number: the builder's first STEP, saved before any check against the sheet, judged the same way,
which shows what the checks add.

### Result

**8 of 16 complete, 990 of 1,014 items met, every gate valid.** Before: 2 of 16 complete over the two earlier unseen samples, and 490 of 524 items on the third. By the rule above 8 is borderline (Fisher p = 0.054): probably a gain, not proven by this count alone.
Radii and chamfers, one of the two usual misses: 244 of 255 met.

| Drawing | Met | Complete | First STEP, before any check | What missed |
|---|---|---|---|---|
| 104 | 96 / 100 | no | 93, no | two rounds left off, one R1 built as R2, one R1.2 drawn as R2 |
| 105 | 51 / 51 | **yes** | 51, yes | |
| 109 | 54 / 54 | **yes** | 51, no | |
| 110 | 36 / 42 | no | 37, no | R13.8 built as R10; 25.3 and 86.8 about 0.6 off; two sheet conflicts; one unclear |
| 114 | 40 / 40 | **yes** | 40, yes | |
| 125 | 64 / 64 | **yes** | 64, yes | |
| 130 | 80 / 86 | no | 80, no | a window left closed by a 1 mm skin; 60.6 measures 60.50; four unclear |
| 133 | 39 / 40 | **yes** | 39, yes | one unclear, not counted |
| 134 | 106 / 107 | no | 104, no | 281 printed, face at 282: sheet conflict |
| 136 | 104 / 105 | **yes** | 100, no | 36.51 for 36.58, marked unsure beforehand |
| 137 | 42 / 43 | no | 42, no | dia 6 (4X) where four holes are drawn 5: sheet conflict |
| 139 | 41 / 42 | no | 40, no | "all internal corners 1 mm blend" on the outer ribs only |
| 140 | 53 / 55 | no | 54, no | 101 each side and 200 overall: sheet conflict |
| 141 | 92 / 92 | **yes** | 92, yes | |
| 146 | 39 / 39 | **yes** | 39, yes | |
| 148 | 53 / 54 | no | 53, no | 106.3 measures 106.351, 0.001 over the limit |

- **Sheets that contradict themselves.** 134, 137 and 140 miss only there. Setting those aside would make 11 of 16. The earlier samples were not counted that way, so 8 is the number to quote.
- **What the checks add.** The first STEP files, saved before any comparison with the sheet: 6 of 16 complete, 979 items. So the checks brought 2 parts and 11 items; the rest of the gain was there before them.
  140 lost one item between the two: the builder chose the other side of a conflict. 110 lost one too, and there the first was right.
- **PHLASMA's own verdict.** `part_check` said ok on no incomplete part, and ok on 5 of the 8 complete ones. That flatters it: on the others `coverage` failed because the sheets print no volume, right or wrong, so its "no" said little.
  It missed the closed window on 130, the three wrong rounds on 104 (it counts equal radii together and does not look where they sit), and sizes the builders had put in `left_out`.
- **Changed from the third sample besides the code:** builders were told to finish every drawing and had as long as they needed. The gain belongs to the whole procedure, not to one feature.
- Judgement calls are in the same spirit as last time. Threads count as plain tap holes. 109's four outer sizes are taken to the middle of the edge rounds, where all four printed numbers fit. Features without a printed size were compared by overlay and do not count.

40 of the 49 drawings are used now. Nine are still unopened.

## The first sample again (a repeat, not blind)

| | N | First run | Same jobs, build123d 0.14, before this round's changes | With the changes |
|---|---|---|---|---|
| Drawing to part | 8 | 2 (132, 135), 101 at 27 / 28 | the same | **3** (101 at 28 / 28, by a job written after the change) |
| Edit a STEP | 8 | 7 | 6: 243 also failed PHLASMA's own check | **7** (243 back) |

- **101:** R2.5 at the boss feet is now cut and measured on both sides of each boss. PHLASMA itself still says `check_failed`: 28 blend faces are written as splines, and `part_check` cannot tell which stated
  radius they belong to. A false alarm, left standing.
- **243:** the newer kernel merged matching faces over the whole casting after the edit, which moved about 10 mm3 of metal in other places. `move_face` now joins only the walls beside the face:
  95.43 mm3, and 95.43 by area times distance.
- **250** still fails. The gate rejects the untouched input too, and it rejects the result. Before the change to 243 the result got through the gate.
- **248** was repeated before the last changes only (ok, 407 s).
- **115** cannot be expressed. **116, 123, 142, 143** were not finished: arcs, draft, tilted sketches and named edges exist now, but 116 leaves pocket depths undimensioned, 142 has one dimension for a free-form
  bulge, and 123 and 143 were not transcribed. They count as not built.

## Five drawings again with the modelling operations added (seen before, not blind)

Jobs and dimension lists: `tools/cadgenbench_model3.py`. All five drawings had been looked at in earlier rounds, and the jobs were revised against the checks, so this says what can be built, not how
well an unseen sheet is read.

| Drawing | Stated dimensions met | Gate | PHLASMA | Counts as complete | What is left |
|---|---|---|---|---|---|
| 147 impeller | 17 / 17 | valid | ok | yes | blade ends near the rim and the dome's height at the hub are scaled off the sheet |
| 142 lever | 23 / 24 | valid | ok | **no** | the text of one leader is cut off at the edge of a detail view. The bulge's feet look like R5; the kernel could not run that out, so they have 0.5 |
| 116 bracket | 57 / 57 | valid | ok | yes, **with a guess inside** | the sheet marks section A-A and does not show it: depths of the bore, two pockets and four recesses are guesses. Small chamfers and a side recess are left out |
| 120 cover | 71 / 72 | valid | ok | **no** | three R4.0 leaders end in empty space. Wall, grooves and opening outlines are scaled; the slanted walls of shallow recesses are left out |
| 127 housing | | | | no | not tried, for lack of time |

"Met" means the points and sizes on the list. A dimension list written by the same agent that wrote the job shares its misreadings.
For 147, 142, 116 and 120 the volume was also worked out a second way, from the sheet's numbers without the features, and agrees within 0.5 %.

## What was built for it

| Capability | Where | What it opened | What it did not |
|---|---|---|---|
| Fold a flat pattern: any outline with arcs, holes and cut-outs also inside bends, bends up or down at any angle up to 270 degrees | `cad fold`, `phlasma/cad/fold.py` | the operation 113 and 129 lacked | neither was finished. 129 has ten bends, and several of its tangent arcs could not be read with certainty. 113 also has pressed gussets |
| Fillet where two features meet | `meets` in `feature_tree`, `meet` in `brep.py` | 101 | 120, 127 and 147 lack something else too |
| Fillet or chamfer round the outline of a face | `loop` in `step_edit` | 212: -673.15 mm3, by hand -673.15 | |
| Shell, draft on faces and by side (sharp corners at arcs too), sweep along lines and arcs, smooth loft, rounds on every edge not named, patterns and mirrors of feature groups | `feature_tree`: `skin_ext.py`, `sweep_ext.py`, `rounds_ext.py`, `groups_ext.py`, formats via `model_ext.py` | 147, 116; 142 and 120 but for an unreadable callout | a fillet that has to run out to nothing where two surfaces melt together |

`fold` refuses a bend line that would tear the sheet, overlapping or crossing bends and a K-factor that cannot be. On the result it checks one body, no piece through another,
the volume against the flat pattern's areas, and the blank recovered by `unfold.py` from the folded solid alone.

**Still not expressible:** pressed features in sheet metal (gussets, louvres, beads, closed hems), a sweep along a free curve, fillets of changing radius or running
out to nothing, moving a wall together with its fillets, repeating an existing feature in an imported STEP, modelled threads.

## Two false passes this turned up

- **`move_face` said ok for walls it left behind.** Pushing the flat part of a wall that ends in fillets, chamfers or draft leaves a groove, ridge or kink. All five planted cases passed.
  It now fails and lists where, unless the job says `"allow_step": true`. Edit 209 needs that: its step is the documented reading.
- **Volumes of spline parts were wrong.** OpenCascade's quick integral gives 4878 mm3 for the input of edit 204. A mesh of 200,000 triangles and the kernel's Gauss-Kronrod integral both give 4553 to 4554, so it is
  7 % off, without a warning. `part_check` judged stated volumes by it. `phlasma/cad/volume.py` now integrates face by face, and `step_edit` integrates only the faces that differ, with an error estimate.
  Other verbs still report the kernel's quick volume.

`tests/breakit/cases_cadgen2.py`, frozen before the fixes:

| Split | Bad / good | Wrong part passed, before -> after | Right part failed or refused | Crashed |
|---|---|---|---|---|
| dev | 7 / 7 | 3 -> 0 | 5 -> 0 | 0 |
| held out | 8 / 6 | 4 -> 0 | 5 -> 0 | 0 |

Two honesty notes. One held-out case (`good-saddle-foot`) was itself wrong, it left out a feature it should have stated, and was corrected after the freeze. The four volume cases were written after the
fault was found, so their held-out half tests the fix on another shape but is not blind to it.

## Does PHLASMA say "ok" for a wrong part?

Before this work it did: nothing compared a finished part with the stated dimensions. `tests/breakit/cases_cadgen.py` has 43 cases, frozen before any fix.

| Split | Bad / good parts | Wrong part passed, before -> after | Right part failed | Crashed |
|---|---|---|---|---|
| dev | 19 / 7 | 13 -> **0** | 2 -> 0 | 4 -> 0 |
| held out | 12 / 5 | 2 -> **1** | 2 -> 0 | 9 -> 0 |

The crashes are `nx_import` on build123d 0.15, which no longer ships `OCP`. On 0.14, where nothing crashed, the "before" wrong passes were 15 dev and 9 held out.
Closed afterwards, and no longer held out: `brep.py` said nothing when a cutter misses the body (`cadgen/build-cut-misses`); it is now refused, see [false_passes.md](false_passes.md).

New: `part_check` measures a stated list on the written file, and also fails on features nobody stated and on requirements it cannot measure.
`step_edit` makes edits on features named by geometry, refuses ambiguous selections, and checks that the rest did not move.

## The benchmark's own metrics as referee

**Its published fixtures** (4 truths, 15 candidates, the only ground truth it ships). Requirements were written from the dimensions in the fixture generator.
`part_check` passed the 4 correct parts (interface score 1.0) and failed all 11 broken ones (interface 0.00 to 0.67): **15 of 15**.

**Planted faults** on two parts made here, scored by the benchmark's shape and topology metrics after its own alignment:

| Part | Fault | part_check | Shape | Topology |
|---|---|---|---|---|
| plate | none | ok | 1.000 | 1.00 |
| plate | hole missing | failed | 0.958 | 0.64 |
| plate | hole 1 mm off | failed | 0.989 | 1.00 |
| plate | pocket mirrored | failed | 0.931 | 1.00 |
| plate | pocket on the wrong side | failed | 0.907 | 1.00 |
| plate | holes blind by 1 mm | failed | 0.913 | 0.04 |
| plate | half scale | failed | 0.118 | 1.00 |
| plate | extra dia 5 hole | failed | 0.988 | 0.69 |
| hub | none | ok | 1.000 | 1.00 |
| hub | pattern turned 30 degrees | failed | 0.967 | 1.00 |
| hub | counterbore at the other end | failed | 0.904 | 1.00 |
| hub | cross hole from the other side | failed | 0.974 | 1.00 |
| hub | pitch circle 62 for 60 | failed | 0.962 | 1.00 |
| hub | counterbore 2 mm shallow | failed | 0.985 | 1.00 |
| hub | bore dia 19 for 20 | failed | 0.990 | 1.00 |

A wrong part can score 0.99 on shape and 1.0 on topology. Those two metrics alone do not say a part is right; stated dimensions do.
If open3d cannot load, the benchmark scores that half of the shape metric as 0 and carries on. The runner here stops instead.

## OpenCascade faults met on the way

- On 248, with a block face about 5 microns off an existing one, the fuse returned the block alone and lost the whole casting, with no error. On nearby placements it
  lost the block, left two bodies, or returned an empty overlap. `step_edit` now uses a boolean only when overlap, remainder and result agree, else refuses.
- The solid classifier answers "outside" on both sides of some B-spline faces. `unchanged_elsewhere` confirms each miss by distance to the surface.
- The quick volume integral of a large casting is good to about 1e-6 at best. Inside a fuse or cut `step_edit` still allows 3e-6 of the part's volume, 99 mm3 on 248 (0.15 % of that edit).

## Limits

- No official score and no estimate of one. The second sample's first attempts are one-shot, on sixteen tasks: a small sample.
- `part_check` does not read drawings. It checks the list it is given, so a dimension left off the list is caught only if it leaves an unstated feature or face.
- Not measured: threads, GD&T, tolerances, surface finish. A STEP holds the drilled hole, so a wrong thread depth shows only as a wrong hole depth.
- `unchanged_elsewhere` samples points. Changes under 0.01 mm, or between the points of a sampled face, are not seen.
- Large files are slow: 248 (12 MB) takes minutes, nearly all of it in checks.
