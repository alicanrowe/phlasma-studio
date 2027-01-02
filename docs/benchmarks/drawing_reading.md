# Why drawings were missed, and what `read_sheet` changes

CADGenBench drawings, practice only. Every sheet here had been used before, so nothing below is a blind score. Earlier results: [cadgenbench.md](cadgenbench.md). The procedure: [READING_DRAWINGS.md](../READING_DRAWINGS.md).

## The 13 misses

Each sheet was looked at again in full-resolution crops. "Not finished" is a cause of its own: the sheet could be read, the operations existed or came to exist, and nobody completed the part.

| id | Primary cause | Secondary cause | What was seen |
|---|---|---|---|
| 111 | not finished | called unreadable from too small a picture | pale grey (the palest text has about a fifth of full ink), clear in stretched crops. 50 lengths read |
| 113 | operation missing: fold, pressed gussets | not finished | fold exists now, gussets not in this branch. Flat pattern clear |
| 115 | operation missing: louvres, rolled bead, closed hems | not finished | clear. Everything but these could have been built |
| 116 | not finished | dimension absent: pocket depths | clear. Arcs and draft were missing at the first attempt, not later |
| 120 | operation missing: shell | not finished | palest sheet, clear in stretched crops |
| 123 | not finished | operation missing at the time: arc outlines, fillets on chosen edges | pale, clear in crops. 27 lengths read |
| 127 | operation missing: shell, smooth loft | missed view: the second sheet was never opened | pale, clear in crops |
| 128 | dimension that fits nothing drawn: R68.00 | wrong modelling step: over-constrained sketch, since corrected | 21 of 22 met |
| 129 | operation missing: fold | not finished | clear. Complete now |
| 142 | operation missing: free-form bulge | dimension absent: the bulge has one (6.9) | clear |
| 143 | not finished | operation missing at the time: sketches on tilted planes | about 200 dimensions, small but clear |
| 145 | missed view: the roller seats are on `input2.png`, never opened | not finished | the benchmark script fetched only the first sheet. Fixed |
| 147 | operation missing: fillet where blade meets disc, draft on that outline | not finished | clear |

| Primary cause | Count |
|---|---|
| operation missing | 7 (113, 115, 120, 127, 129, 142, 147) |
| not finished | 4 (111, 116, 123, 143) |
| missed view | 1 (145) |
| dimension that fits nothing drawn | 1 (128) |
| misread or illegible | 0 |

No misread number explains a miss, but that proves little: 12 of the 13 had never been transcribed. No sheet was illegible once cropped and stretched. 116, 120, 127, 142, 147 and 115 were only looked over here, not transcribed;
their missing operations are taken from the earlier report.

## How well the check works on real sheets

Readings were made by an agent from the cards and crops, then compared with the drawing.

| Sheet | Readings | Lengths on their view's scale | Median error | Largest | Right readings wrongly named |
|---|---|---|---|---|---|
| 113 | 27 | 26 (one in a view without a scale) | 0.07 px | 0.4 px | 0 |
| 123 | 28 (one angle) | 27 | 0.32 px | 1.7 px | 0 |
| 111 | 50 | 47 (two more only by another view's scale) | 0.09 px | 1.1 px | 1: a 5 mm gap with a third line in its middle |
| 129 | 65 | 65 | 0.11 px | 2.1 px | 0 |
| all | 170 | 165 | 0.11 px | 2.1 px | 1 |

These are the numbers after help: view boxes by hand on 111 and 129, and end points by hand where lines stand 2 to 3 px apart (one each on 113 and 123, five on 129).
Two more small readings on 111 (8.1 and 2.5) are left out: the last change to the tracer no longer finds their arrows, and they were not placed by hand.

**What it catches.** One digit of each accepted reading was changed, one reading at a time:

| Changed | Named |
|---|---|
| first digit | 162 of 169 |
| last digit | 31 of 169 |

A last digit is usually 0.1 mm, a fifth of a pixel. Only a chain that has to add up can show it, and few dimensions sit in one. Read last digits twice.

**What it does not do.** It reads no text. It finds few of the arrowheads on 143 (about 1 px half width). Radii and diameters on leaders were tested on drawn sheets only, not counted here. Spans found are not all dimensions: 2 of 60 on 129 are false.
No readings were checked on 128, 143 or 145.

Planted misreadings (`tests/breakit/cases_read3.py`, sheets drawn by the test itself):

| Split | Bad / good | Wrong reading passed | Right sheet failed, before -> after |
|---|---|---|---|
| dev | 7 / 3 | 0 | 3 -> 0 |
| held out | 6 / 4 | 0 | 4 -> 0 |

Before, the verb did not exist and everything was refused. One dev case was itself wrong (a last digit that rounding allows) and was corrected after the freeze; its text says so.

## Practice parts

Complete means every stated dimension met and the benchmark's gate valid. The list of dimensions is the agent's own reading.

| id | Result | What stopped it |
|---|---|---|
| 129 | **complete**, 55 of 55, gate valid, PHLASMA ok | |
| 128 | 21 of 22, gate valid | R68.00 points at nothing drawn |
| 113 | not built | pressed gussets |
| 111, 123 | not built | not finished: read and checked, not modelled |
| 143, 145 | not built | not finished: not transcribed |

**1 of 7.** Run: `tools/bench_cadgenbench.py --part gen --sample read3`. Building 129 also turned up a fault in `unfold.py`: a lug standing in a notch was unfolded back over its plate, so a good part was called unmakeable. Fixed, with a test.

## After the third sample

The [third sample](cadgenbench.md#third-sample-one-shot) was lost on a few kinds of slip: a number given to the wrong feature, small rounds left off, sizes 0.05 to 0.14 off. Both builders had written an overlay script by hand
and said it found most of their mistakes. Now: `cad overlay_sheet`, the `dimension` requirement in `cad part_check`, and repairs in `read_sheet`. Everything below was measured on the same eight sheets, so it is not blind.

**Does the overlay point at what the examiner listed?** The delivered parts, views placed by their scale:

| Listed | Found | What it said |
|---|---|---|
| 121, missing R1 between rib and boss | yes | side view and A-A: lines up to 2.1 mm beside their edge, at the rib feet |
| 121, rib 15.08 for about 16.5 | **not as a width** | it points at the same rib edges, but the missing round hides the 0.7 mm a side |
| 122, recess end | yes | 0.38 mm beside at (81.8, 93.9), in all three views that show it |
| 124, missing 0.5 rounds | yes | front view: the three pocket and bar edges 0.3 mm beside. Not every missing round is named |
| 126, oval bosses | yes | side view: 2.0 to 2.3 mm beside at the corners of each oval (the examiner measured about 1.3 mm at most; the difference is not explained) |
| 131, window 0.06 to 0.14 off | **no** | at most 0.4 px. Only measuring the STEP shows it |

So 4 of 6. It also named R21 against the 25 drawn on 126, and the chamfer on 149, which the examiner had noted separately.
124's isometric view was not placed (wrong viewing direction tried), and its largest detail was not run.

**How often does it point at nothing?** On the two parts that are right, 2 of 8 views went over the limit: 2 small finds (4.5 mm) in one section of 119, none in its other six views; 10 finds (216 mm of 12,700 mm of edges) in the
isometric view of 103, where sheet thickness is drawn as lines 2 to 3 px apart. Read a find in such a crowded place with doubt.

**Does `dimension` see the small misses?** Spot check, not every dimension. 122's gap (64.1), slot wall (6.0) and the four corner heights (8.2395 twice, 11.338, 4.899), and the 2.4 floor round on 124 fail with the same values the
examiner measured with separate code. 9 sizes that are right on 119, 122, 124 and 131 pass. The oval on 126 could not be measured this way: its walls are drafted and no cylinder.

**`read_sheet`** with the builders' readings:

| | Before | After |
|---|---|---|
| 131 | crashed (`math domain error`) | runs |
| 126: 30 and 270 | neighbour's arrow; given by hand, and two spans ignored | fit without `exact`; the spans between are explained |
| 131: 10.00 | tip on the wrong line; given by hand | found |
| 121: front, side and detail in one box | one view | still one view: a split needs three fitting readings on each scale and a straight line between |
| Last digits | only chains on shared lines | also sums you state across views, and pairs that measure alike but are printed differently |

Planted cases (`tests/breakit/cases_draw4.py`, sheets and parts made by the test, frozen first):

| Split | Bad / good | Wrong passed | Right failed, before -> after |
|---|---|---|---|
| dev | 10 / 8 | 0 | 7 -> 0 |
| held out | 11 / 7 | 0 | 6 -> **1** |

The one left: a 15 mm piece of a centre line between dashed hidden lines is called a drawn line without an edge. Before, two of the three things tested did not exist and everything was refused.

## Why sizes come out 0.05 to 0.16 mm off

Practice, not blind: sheets 121, 122, 124, 126, 131 and 149 were used for finding the causes and for trying the fix. 33 sizes: 21 the examiner marked not met by less than about 0.3 mm, and 12 met but more than 0.02 mm off.

| Cause | Sizes | Where |
|---|---|---|
| Position scaled though a printed number fixes it | 12 | 124: 3, 131: 7, 121: 2 |
| More numbers than unknowns, settled by dropping one | 9 | 122: corner heights worked out from a width and a radius taken as exact |
| A modelling workaround, or the surface a length ends on | 6 | 124: 4 (a 0.08 gap so that a round builds), 122: 2 |
| Rounded numbers in a chain taken as exact | 4 | 122 |
| Not clear which end the sheet or the examiner means | 2 | 149, 126 |
| Misread digit, kernel or mesh, sheet proven to contradict itself | 0 | |

Nobody had put the printed numbers together before modelling. That explains 13 of the 33 directly. The 12 scaled ones are numbers left out of the job, which a solver sees only if they are entered.

**Is there a shape that meets every number?** For the sizes entered: 122 yes (41 numbers, without the recess at 120.3 degrees), 124 yes (28), 131 yes (window and tongues only). 149 yes for 2 of the 25 combinations of end points
tried. 121 only estimated by hand, 126 not computed.

**With `cad reconcile`**, measured with a copy of the examiner's code on rebuilt parts:

| | Near misses not met | All sizes met |
|---|---|---|
| 122 | 10 -> 0 | 109 -> 119 of 120 |
| 124 | 5 -> 0 | 31 -> 35 of 39 (36 with one size measured separately, because two faces merged) |
| 131 | 4 -> 0 | 59 -> 60 of 63 |

- 124 is **not a usable part yet**: a blend takes no mesh, and the benchmark's validity check fails, as it did for the original.
- 131: three thickness rows read 50.38 instead of 50. It is the bounding box of one free-form face; the planes are at 0 and 50. It was built with the older version the builders used, because the current one refuses the 2.71 round, also in
  the original job.

Planted sheets (`tests/breakit/cases_fit5.py`, frozen first; the verb did not exist, so everything was refused):

| Split | Bad / good | Wrong passed | Right failed, before -> after |
|---|---|---|---|
| dev | 5 / 6 | 0 | 6 -> 0 |
| held out | 4 / 4 | 0 | 4 -> 0 |

One generator was corrected after the freeze: it had printed a height as "-0.2", which no sheet does. Besides these, 840 random sheets were all met, and in 280 with one number changed the changed one was always among those named.
Part of the first half had been used to find a fault in the solver; the second half was fresh.

Limits: it searches near the drawn positions. It does not read the picture, so a number you leave out stays scaled.
