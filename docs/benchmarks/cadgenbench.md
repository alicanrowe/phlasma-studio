# PHLASMA on CADGenBench: an honest local run (simulation only, nothing built)

**This is not the official CAD Score.** The benchmark's ground truth is held privately and nothing was submitted to its leaderboard. Below: what could be
scored locally, on a fixed seeded sample, with the benchmark's own validity gate and a written list of dimensions checked independently of PHLASMA.

| | |
|---|---|
| Benchmark | CADGenBench 0.1.0, commit `33304cf` (github.com/huggingface/cadgenbench), Apache-2.0 |
| Inputs | HF dataset `HuggingAI4Engineering/cadgenbench-data`, revision `f76f9655`, ODC-BY. Downloaded by the script, not kept in this repo |
| Sample | seed 20270101: 8 of 49 drawings, 8 of 32 edits (65 of 81 tasks not run) |
| Who read the drawings | a Claude agent, which wrote each PHLASMA job by hand in `tools/bench_cadgenbench.py`. So this measures agent plus PHLASMA; the script replays the jobs |
| Kernel | build123d 0.12.0 / OCP 7.9.3.1 (the benchmark breaks on OCP 8.0) |
| Attempts | jobs were revised against PHLASMA's checks, the gate and the dimension list, several times for some ids. No ground truth was seen. It is not a one-shot score |

Run it: `python tools/bench_cadgenbench.py --data DIR --cgb CADGENBENCH_CLONE --out OUT [--part gen edit fixtures planted] [--only 132]`, with PHLASMA and the clone's `src` on the path.
The `planted` part also needs libEGL, for open3d.

## Result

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
- The volume of a large casting is good to about 1e-6. `step_edit` allows 3e-6 of the part's volume, which is 0.9 mm3 on 243 but 99 mm3 on 248 (0.15 % of that edit).

## Limits

- No official score, no one-shot score, and no estimate of either. Eight tasks of each kind is a small sample.
- `part_check` does not read drawings. It checks the list it is given, so a dimension left off the list is caught only if it leaves an unstated feature or face.
- Not measured: threads, GD&T, tolerances, surface finish. A STEP holds the drilled hole, so a wrong thread depth shows only as a wrong hole depth.
- `unchanged_elsewhere` samples points. Changes under 0.01 mm, or between the points of a sampled face, are not seen.
- Large files are slow: 248 (12 MB) takes minutes, nearly all of it in checks.
