# PHLASMA on CADTestBench (simulation only, nothing built)

PHLASMA has no language model inside. An agent (Claude) read each prompt and wrote a PHLASMA job; PHLASMA made the part; the benchmark's unmodified scorer judged it. So this is a score for **agent plus PHLASMA**.

| | |
|---|---|
| Benchmark | CADTestBench (Mallis et al., NeurIPS 2026, arXiv 2605.07807), code commit `a165711`, MIT |
| Data | HF `dimitrismallis/CADTestBench`, tag **v1.2**, MIT. Downloaded by the script, not kept here |
| Scorer | `cadtestbench evaluate --partition detailed`, cadquery 2.8.0, cadquery-ocp 7.9.3.1.1, pyparsing 3.3.3 |
| PHLASMA's kernel | build123d 0.14.0. The two kernels meet only in the STEP file |
| Not run | the other 140 detailed prompts, all 200 abstract prompts |

## Scores

PR = every test passed. RS = mean share of requirements met. IR = programs that did not run.

| Sample | N | Attempt | PR | RS | IR |
|---|---|---|---|---|---|
| A, seed 20270101 | 40 | **first** | **29 / 40 (72.5 %)** | 0.912 | 0 |
| A | 40 | second, after PHLASMA's own complaints only | 29 / 40 | 0.912 | 0 |
| B, seed 20270102, fresh | 20 | **first**, after the new features | **13 / 20 (65 %)** | 0.898 | 0 |
| B | 20 | second, after PHLASMA's own complaints only | 14 / 20 (70 %) | 0.905 | 0 |

**One of the 29 is luck.** In `00672355` a height of 0.7125 is tested against 0.75 within 5 %, which is the limit exactly. A published model with the same shape fails that test. Scaling every part by
one millionth either way flips this sample and no other, so read A as 28 to 29.

**The new features did not raise the score.** B is lower than A, and 20 parts are too few to tell either way. No prompt in A or B was refused for a missing capability: the `build` verb could already make
everything in A, with arcs as unions of cylinders. What the features change is that B could be written as feature histories (19 of 20).

Published models scored on the same samples, for scale: the best of 14 method and model pairs passes 26 / 40 on A and 10 / 20 on B. They used older language models, so the gap says nothing about PHLASMA itself.

## Does PHLASMA say "ok" for a part the benchmark fails?

| First attempts | PHLASMA ok | of those, benchmark fails | PHLASMA not ok | of those, benchmark passes |
|---|---|---|---|---|
| A | 39 | **10** | 1 | 0 |
| B | 19 | **6** | 1 | 0 |

16 of 58. In all 16 the part is the one the job describes: the job misread the prompt, or the prompt and the test disagree. `part_check` tests a part against the dimensions it is given, so it cannot see a misread prompt.

## Failures by cause

All 18 first-attempt failures, sorted after scoring, when the tests and reference programs were read for the first time. The sorting is the agent's own judgement.

| Cause | N | Samples |
|---|---|---|
| The agent misread the prompt | 4 | `00520130` blocks added where grooves were meant; `00682075` profile .5 tall, not .5 deep; `00006578` insets taken to hole centres; `00997229` diameters taken as radii |
| PHLASMA made the wrong part | 1 | `00520638` a clockwise outline was extruded backwards (fixed, below). PHLASMA's `size` and `volume` checks caught it |
| The test needs bodies left unfused | 3 | `00689273`, `00982481` want two separate solids; `00670268` passes only if the first body alone is measured |
| The test follows the reference program, which differs from the prompt or adds what it does not say | 10 | `00034256`, `00672359`, `00675498`, `00984833`, `00996473`, `00998698`, `00998714`, `00857821`, `00980412`, `00998749` |
| PHLASMA cannot express it | 0 | |

Examples of the last-but-one kind: `00672359` gives both legs of a triangle as 0.32592 and the test wants an overall 0.75. `00980412` gives a thickness of 0.015931 and the test wants a smallest size of 0.037173.
In `00034256` and `00998714` the prompt is loose enough that a better guess might have passed.

## part_check on other people's wrong parts

The dataset ships **no mutated programs**, so the intended test could not be run. Instead, the 14 published sets of generated models were used, on the samples where our own part had passed.
Positions, axes and order of sizes were left out of the statement, because a published model may stand anywhere.

| | Benchmark fails | part_check rejects | Benchmark passes | part_check accepts |
|---|---|---|---|---|
| A | 84 | 77 | 306 | 271 |
| B | 63 | 63 | 115 | 106 |
| Both | 147 | **140 (95 %)** | 421 | 377 (90 %) |

- The 7 wrong parts accepted: 5 have split faces or extra edges on the right shape, 1 has holes off centre (positions were left out), 1 is the 5 % case above.
- The 44 right parts rejected: 13 differ in a size the prompt leaves open (`00039681`, `00039012`). Others differ from the prompt where the benchmark has no test: `00521217` passes at 3.750 long where the
  prompt's two lengths add to 4.500. The rest were not all traced.

## What was fixed or added

Breakit cases: `tests/breakit/cases_cadtests.py`, scored and frozen before each fix.

| Split | Cases (bad / good) | False passes | False alarms | Crashes |
|---|---|---|---|---|
| dev | 7 / 7 | 2 -> 0 | 4 -> 0 | 5 -> 0 |
| held out | 6 / 7 | 2 -> 0 | 5 -> 0 | 2 -> 0 |

- **`feature_tree` extruded a clockwise outline the wrong way**, and its own history checks said ok. Only a stated size or volume caught it. Found by sample B.
- **`part_check` passed parts about 1 mm across that were badly wrong**: with no `tol_mm` given, 0.05 mm was allowed even on a 0.004 mm plate. The default is now also capped at 1 % of the stated size.
- **`feature_tree` refused small cuts**: volumes were rounded to 0.001 mm3 before being checked, so a hole in a 1 mm part counted as nothing.
- **`brep.py` described two-axis turns wrongly.** `rot` is X, then the turned Y, then the twice-turned Z. The text now says so; the behaviour is unchanged.
- **New in `feature_tree`** (`phlasma/cad/features_ext.py`): arc outlines, tilted sketches, draft, revolve, ruled loft, fillets and chamfers on edges named by their sketch. Except for fillets and chamfers, each solid is
  compared with a volume worked out without the kernel, and refused if it differs.

Five good cases first left their own hole out of the statement, which `part_check` rightly refuses. They were corrected after the freeze (three are held out). Their frozen verdicts would be the same: each job was stopped earlier, by a missing feature or by the rounding.

## BenchCAD

HF `BenchCAD/BenchCAD`, revision `5919f578`, CC BY 4.0. `code_gen` gives small normalised renders with no dimensions, and `QA` has no geometry to make, so neither suits PHLASMA. `edit-bench` does: an instruction, an input STEP and a reference STEP.
Ten of its 748 edits (seed 20270103), one attempt each with `step_edit`. The dataset ships no scorer, so overlap with the reference (IoU, in place) was computed here.

| | |
|---|---|
| IoU at least 0.999 | **5 / 10** |
| Mean IoU, a part not made counting 0 | 0.667 (0.620 if nothing is done) |
| PHLASMA ok but IoU lower | 2: `hex_key_organizer_box_y_f130_compute` and `t2medplus_pipe_flange_thick_one_tenth_length`, where the agent guessed a pocket depth and which side is the length |
| Cannot be expressed | 2: `step_edit` cannot turn a whole part |
| Refused | 1: `topup_rot_i_beam_rotate_X90_compute`. OpenCascade returns an unchanged part for a second cut that does meet it. PHLASMA stops, but its message blames the cutter |

## Protocol

1. `prompts` prints id and prompt and reads no other column. Samples are `random.Random(seed).sample` over the sorted ids; B is drawn from the 160 left after A.
2. The bridge was tested first on 12 reference programs outside both samples, as they are and scaled by 1.1 (so that some tests fail), through three ways of writing the STEP. All 1014 test answers matched the direct ones.
   `00672355` shows it is still not neutral when a value sits exactly on a limit.
3. All jobs of a sample were committed before any was run: A in `4abd433`, B in the commit titled "the 20 first-attempt jobs of the second sample".
4. `model.py` is two lines: import cadquery, import the STEP. A sample with no part gets a program that raises, so it counts as a failure.
5. Each job states the prompt's dimensions and a volume worked out by hand. One prompt unit is 1 mm.

## Limits

- Nothing but the agent's own discipline kept the tests closed while jobs were written. Its training data may include the source models (CADPrompt, DeepCAD).
- Before writing, the agent had read the dataset card's example (`00001490`) and the changelog's six corrected samples. None is in A or B.
- B is fresh but less naive than A: by then the agent had read A's failed tests and their reference programs.
- B's second attempt is the same jobs with PHLASMA repaired. Running `--set B` today gives that number; the first attempt needs the earlier commit.
- The agent knew PHLASMA's source, and chose `build` for A partly because `feature_tree` lost small cuts.
- Where a prompt gives no size (`00039681`, `00039012`, `00980412`, `00997229`), one was chosen. `reading` in `tools/cadtestbench_jobs.py` records each such choice.
- The bridge test ran 12 CADPrompt programs outside the scorer. CADPrompt has no licence file, so none of it is copied here.

## Run it

`python tools/bench_cadtestbench.py run --set A --data DIR --py VENV/bin/python --out OUT`. The other commands are in the file's header. Every id and score: `cadtestbench_results.json`.

Attribution: CADTestBench, Dimitrios Mallis et al., MIT. BenchCAD, CC BY 4.0. CADPrompt (github.com/Kamel773/CAD_Code_Generation), read only.
