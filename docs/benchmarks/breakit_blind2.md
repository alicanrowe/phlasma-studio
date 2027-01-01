# breakit, lane `blind2`: an adversary who had not read the checks

Simulation only, nothing built. 126 cases in `tests/breakit/cases_blind2.py`, written from the docs, the examples and the printed messages, then frozen (commit 9a6b0f2) before any module source was read.
Run: `PYTHONPATH=. python3 -m tests.breakit.harness blind2`.

## Scores

| | Wrong parts accepted | Right parts rejected | Crashes |
|---|---|---|---|
| **Blind first score, as frozen** | **17 of 94** | **4 of 32** | **1** |
| Same code, three malformed cases corrected | 17 of 94 | 2 of 32 | 1 |
| After the fixes (no longer blind) | 0 of 94 | 1 of 32 | 0 |

The first row is the one to quote. The last only says the seen faults are closed; a new blind set would find others. A case counts as accepted when the run ends ok, even if `not_checked` names the gap.

How blind it was: the author ran throw-away jobs to learn the job format first and read their output, including `cad schema`, which describes the checks, some function signatures and the printed process table. A few behaviours, such as unknown keys being
ignored, were seen that way before the cases were written. The same author wrote the cases and the fixes. The cases are chosen to be nasty, so 17 of 94 is not a failure rate for ordinary jobs.
The reason given for each caught part was read: it matched the planted fault in all but one. `jack-screw-whips` was refused for motor torque, not whip; whip is now checked too.

## Accepted wrong parts, and what closed them

| Case | Cause | Fix |
|---|---|---|
| spring-length-limit-ignored, gear-centre-distance-ignored, tube-hot-6061-ignored | a generator ignored a requirement it did not know | `generator_contract.check_requirements` refuses a requirement the verb never reads, and a material not in the table. Ten generators use it |
| key-fine-shaft-twists-off | key checked, shaft not | `shaft_key`: plain shaft torsion 16T/(pi d^3) against 0.577 Sy/n. The keyway's own stress is not included |
| gear-at-100000-rpm | velocity factor used past its range | `spur_gear.max_speed_ms`: Shigley eq. 14-29, 23.9 m/s at Qv 7, 66 m/s at Qv 12 (ground) |
| bore-eats-the-boss | a later cut could remove a whole extrude | `features.build` fails it |
| pocket-square-inside-corners | inside corner radius not looked at | `buildable.sharp_inside_corners`: a blind square pocket fails, a through opening warns |
| hole-burns-through-edge-strip | thin strips not measured | `lasercut.cut_nest` `webs`, when `sheet.thickness_mm` is given; otherwise listed as skipped |
| 6061-t6-bent-at-1t | radius read from the next thinner column | `sheetmetal.min_radius` interpolates AC 43.13-1B table 4-6: 1/8 in 6061-T6 goes from 1 t to about 1.48 t |
| deep-narrow-u | tool access not looked at | `sheetmetal` `channel_depth`: base at least as long as the shorter leg |
| gdt-on-misspelt-part, gdt-datum-never-defined | tolerances dropped or pointing at nothing | `verbs.drawing` and `drawing._gdt_annotate` refuse both, and unknown gdt keys |
| hinge-posed-past-its-stop, nx-export-pose-past-stop, design-pin-bigger-than-bore | the posed assembly was not checked | `Mech.past_stops`; `design` has a `pose` check for stops and overlap (`allow` names a press fit) |
| spool-trapped-in-one-piece-housing | fit checked, assembly not | `Mech.check_assembly`; `add(..., captive=True)` says it is meant |
| stack-signs-forgotten | lengths summed as a gap | `gdt.chain_stack` refuses a gap limit on several links when none has a sign or a negative nominal |

Crash: `step-download-cut-off`, a raw error on a cut-short STEP, is now a refused job (`nx.read_assembly`).
False alarm closed: `two-tight-parts`, two parts that fit the sheet but were not placed; the nest now tries a second order.

Found while learning the job format, so not in the blind score: a 1/4 in hole in 1/4 in plate was rejected because its faceted outline read 6.34 mm (`buildable.hole_width`), and the `check` verb dropped `requirements` (it now measures them).

## Case corrections, once each

| Case | Before | After |
|---|---|---|
| cross-drilled-oil-gallery | `"axis": "x"` | `"axis": "-x"`: the axis points into the part |
| step-saved-in-inches | `box(60, 40, 10), unit="IN"` | the sizes divided by 25.4: the numbers are read as inches, so the first file really was 60 in long |
| m10-joint-good | `"required": 1.2` | removed: that key does not take one number |

All three are right parts. `baseline.json` keeps their first verdicts.

## Still open

`cross-drilled-oil-gallery`, a right part, is rejected: a blind drilled hole that breaks into the bore can no longer be confirmed as that hole. Breaking into a cavity by accident is scrap, so the verdict stays. The same gallery passes when written as
`{"op": "cut", "tree": {"prim": "cylinder", "r": 2, "h": 28, "rot": [0, 90, 0], "at": [2, 0, 0]}}`.

## Limits

- `channel_depth` is a 1 to 1 rule of thumb for an ordinary punch. SendCutSend's FAQ asks for 2 to 1, so a part between the two passes here and may be refused there; a gooseneck punch may bend one that fails.
- `check_assembly` looks only at pairs declared with `fit()`. The `design` pose check is for the posed position, not the whole motion.
- The gear speed equations were read from a lecture copy of Shigley, not the book.
- Seen, not fixed: `step_edit` crashes on an `at` of two numbers; `cut_nest` features without `center` raise a KeyError; one number for `required` in a bolted joint gives an unclear message.
- Most areas have only one to eleven cases. Moulds, garments, CAM, buckling and contact were not tried.
