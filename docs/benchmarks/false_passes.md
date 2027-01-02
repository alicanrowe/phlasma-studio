# False-pass score: known-wrong parts PHLASMA used to accept (1 Jan 2027)

Simulation only, nothing built. `tests/breakit/` holds 1108 cases (761 wrong parts, 347 right ones; the table counts the wrong ones) whose truth is known by construction, closed form or a published number. A **false pass** is a wrong part that PHLASMA's own
checks accept. "Before" is frozen in `tests/breakit/baseline.json`; "open" is what still passes today, each with its reason in `tests/breakit/open.json`. Reproduce: `PYTHONPATH=. python -m tests.breakit.harness`.

| Area | dev: bad cases | false passes before | crashes before | open now | held out: bad cases | false passes before | crashes before | open now |
|---|---|---|---|---|---|---|---|---|
| Parts, assemblies, STEP and mesh files | 42 | 34 | 5 | 0 | 39 | 29 | 4 | 0 |
| Engineering checks and generators | 40 | 32 | 1 | 0 | 41 | 28 | 5 | 0 |
| Laser, sheet metal, drawing and cut files | 41 | 40 | 0 | 0 | 53 | 42 | 2 | 0 |
| Feature history, part checks and edits | 19 | 13 | 2 | 0 | 12 | 2 | 7 | 0 |
| Feature history, second set | 7 | 2 | 3 | 0 | 6 | 2 | 0 | 0 |
| Edits, folded sheet, volumes | 7 | 3 | 0 | 0 | 8 | 4 | 0 | 0 |
| Garment drape | 25 | 18 | 0 | 0 | 18 | 9 | 0 | 0 |
| Stress analysis, topology optimisation, structural rows | 25 | 17 | 3 | 0 | 25 | 15 | 1 | 0 |
| Siblings of the nine closed below | 9 | 9 | 0 | 0 | 17 | 15 | 0 | 0 |
| **Blind round**: author had not seen the checks | 0 | 0 | 0 | 0 | 94 | 17 | 1 | 0 |
| New modelling operations | 8 | 0 | 1 | 0 | 9 | 0 | 0 | 0 |
| Drawing reading | 7 | 0 | 0 | 0 | 6 | 0 | 0 | 0 |
| **Blind round 3**: a new author who had not seen the checks | 0 | 0 | 0 | 0 | 116 | 9 | 1 | 0 |
| Siblings of blind round 3's faults | 42 | 31 | 9 | 0 | 0 | 0 | 0 | 0 |
| Drawing overlay and stated dimensions | 10 | 0 | 0 | 0 | 11 | 0 | 0 | 0 |
| Rounds, sketches, pressed sheet features | 12 | 1 | 0 | 0 | 12 | 2 | 0 | 0 |
| **Total** | **294** | **200** | **24** | **0** | **467** | **174** | **21** | **0** |

How to read it
- **The blind round is the fairest number here.** Its author had read only the manual, the examples and the error messages: 17 of 94 wrong parts passed and 4 of 32 right ones were refused (2 of those 4 came from malformed cases, later corrected). "Open now" in that row is after fixes. See `breakit_blind2.md`.
- **Blind round 3 is the newest blind number**: 9 of 116 wrong parts passed, 4 of 51 right ones were refused, 1 crashed. "Open now" is after fixes. Two right parts stay refused on purpose, and the hole-to-bend rule now also refuses one right part of `cadgen2` until the job names the hole. See `breakit_blind3.md`.
- "Crashes before" counts wrong parts only.
- The cases were written by reading the code to find weak spots, so the "before" share is not a failure rate for ordinary jobs.
- One author wrote each lane's cases and fixes. Held-out cases were not used to design fixes, with these exceptions: 19 fabrication cases (`p2-`) were written after the fixes, one of them led to a further fix, and
  two geometry cases influenced a fix (see `breakit_geometry.md`), and two `cadgen2` volume cases were written after the fault was found. Held out here means untuned, not blind.
- **Nine cases are no longer held out** (released for fixing on 1 Jan 2027, see the next section): their zeros in the held-out columns are not a held-out result. They keep `split="heldout"`
  in the files so the frozen baseline still matches. Before the release the held-out column read 21 open.
- In geometry, 11 dev and 7 held-out cases count as caught because the run now lists the check under `not_checked`. A clean result is `status: ok` AND an empty `not_checked`.
- Garments were closed afterwards by `phlasma/garment/truth_check.py`, which runs inside every `drape`. Every garment case carries a full `spec` of what was asked for. Without a spec 9 of the
  40 wrong drapes still pass (wrong size or length, swapped labels, inside out, wrong collar height, wrong density, eased or shifted seam), and the run lists them under `not_checked`.
  Since the second pass on 1 Jan 2027 such a run ends `not_fully_checked`, not ok, and 63 garments by an author who had not seen the checks were added: 47 of 51 wrong ones caught at first, 51 now.
  The held-out garment cases were known before the fix and one limit (settled) was set after seeing them, so they are not blind. No numeric check here can say whether a coat looks like the photo.
- The stress-analysis row's 27 open cases (25 bad parts accepted, two good ones rejected) were closed on 1 Jan 2027 by the new check in `solid_fea`. They were known while fixing, so they are no longer a blind test of it. One good part, two touching solids, is refused again since 2 Jan: the job has to say `bonded`: true.

## The nine closed on 1 Jan 2027

26 new bad parts and 24 sound ones with the same causes (`tests/breakit/cases_close9.py`) were frozen before the fixes: 24 wrong ones passed and 3 sound ones were refused. Now 0 and 0.
Two held-out bad ones were refused before only because `material_class` was an unknown key. One author wrote these cases and the fixes, in that order.

| Case, no longer held out | Cause | Now | Ends as |
|---|---|---|---|
| geometry/cnc-narrow-notch | one-ended gaps were told from corners by length alone | sides that face each other (within 30 degrees) closer than the bit make a notch | fails |
| geometry/laser-thin-tooth | the same rule | the same; a step that stands out less than its own width is listed | fails |
| geometry/pocket-floor-thin | a plate cut part had its 2D web measured only; other processes missed webs under 5 % of the surface | the 3D wall is measured for every process | fails |
| geometry/rail-shoulder-gap | joinery looked at tenon and mortise only, from stock sizes | contact of the shoulder with the post, measured on the real shapes | fails |
| fab/dr-41-parts | 40 sheets, then silence | every part is drawn; `max_parts`, mesh parts and clashing file names no longer lose a part silently | drawn; what is left out is under `not_checked` |
| cadgen/build-cut-misses | `brep.build` never looked at what a cutter removed | every body of every cutter, patterns included, must meet the part | refused |
| verifier/unit-gpa-for-mpa | 207 is a real modulus in MPa and in GPa | at 1000 MPa or less the job must name a material or a `material_class`; a class whose range (Ashby 2021, table A11) excludes the value is refused | **cannot be decided: must be stated** |
| geometry/fit-bell-mouth | the gap was measured at mid height only | measured at every height; too tight anywhere fails; wider than asked over more than 10 % of the bore is listed, since a counterbore may be meant | **cannot be decided: `not_checked`** |
| fab/sh-local-crumple | the 95th percentile cannot see a small patch | a patch that bends both ways tighter than the limit radius is measured and listed; `max_rippled_pct` makes it a pass or fail | **cannot be decided: `not_checked`** |

- The runner of `fab/sh-local-crumple` read only `pass`; it now also reads `not_checked`, as the geometry lane does. The shape check still returns `pass: true` for that panel, so this is stated, not detected.
- Our own choices, from no standard: 30 degrees; a tooth counts from a length of one width; half the floor for a small web (already used by `walls`); a plate's 3D floor is 1.5 mm or half the sheet, whichever is less; shoulder
  within 0.004 in over half its area, listed under 90 %; 90 % of the bore held; 20 % between a named material and a given modulus.
- Limits: with more than 24 changes of section a fit is looked at in 48 slices, so a shorter lip can be missed. A modulus slip inside one stated class is not seen. A dent that bends one way only is not listed.

Published benchmarks: [CADGenBench](cadgenbench.md) (32 of 81 tasks, not the official score; a second sample's first attempts: 0 of 8 drawings, 4 of 8 edits). [CADAgentBench](engineering_benchmarks.md) (10 of 100 design tasks, not the official set-up). MUSE: no score possible without its LLM judge. [CADTestBench](cadtestbench.md) (29 of 40, then 13 of 20 on a fresh sample, first attempts). Details per area: `breakit_geometry.md`, `breakit_verifier.md`, `breakit_fab.md`, `breakit_garment.md`.
