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

## Rounds and chamfers that were left off (lane round5)

Practice on used sheets, nothing here is blind. The callouts were read by the agent that wrote the check.

**Why they were missing.** Sheets 121, 124, 131, 101 and 149 print 37 radius and chamfer callouts (4, 8, 11, 9, 5; the countersink on 101 not counted).

| | Callouts | Which |
|---|---|---|
| never written down | 0 | |
| written down, placed in some places only, without a refusal | 1 | 131 R2.71: built in one pocket, 2.5 in the other, which the builder scaled |
| tried, and the kernel refused or there was no operation for it | 2 | 124 R0.5 on all exterior edges; 101 4X R2.5 (first attempt) |
| built to the drawn size because the sheet contradicts itself | 2 | 124 R5 on the pocket floors, printed twice, drawn 2.5, built 2.4 (2.5 was refused) |

Four more groups were missing that **no callout asks for**: 121 R1 round the bore and at the rib sides, 131 R0.5 on two edges. They are only drawn, as double lines. All four were tried and refused.
The builders had listed nearly all of this in their notes. So forgetting was not the cause: the kernel was. A check cannot make those parts complete; it stops them from being called done, and says what is left.

**On the delivered parts** (only the edge check, with callouts written by hand):

| Part | Verdict | What it names | Exemptions |
|---|---|---|---|
| 124 | refused | 86 sharp outside edges, 1255 mm (the examiner: 84, 1251 mm); R2.4 and R2.5 on pocket floors where R5 is printed | 0 |
| 121 | refused | the bore edge, its eight pockets, both sides of the eight ribs: 121 edges, 823 mm. Only because the double lines were taken down as `drawn`; its four printed callouts are all met | 2: dia 12.5 and dia 10 holes, drawn sharp |
| 131 | refused | the two edges, named as `drawn` places taken from the examiner's remark. Its printed callouts are all met | 0 |
| 101, first attempt | refused | 4X R2.5: none on the part | 0 |
| 101, later version | passes | | 0 |
| 103 | passes | | 1: R4, the far side of the beads (radius 2 and the sheet of 2), 116 faces |
| 119 | passes | R2.75, R7.4 and R10 told as not called out | 0 |
| 149 | passes | **misses** that the chamfer on four lobes is 1.0 where 0.5 is drawn; shown only as 16 places for 6 arrows | 0 |

122 and 126 were not tried. R59.50 on 131 and R24.5 on 103 belong to drawn lines, no face has them; they are measured on the edge line and the verdict says so.

**The weak part is the reading.** The tracer finds about 9 of the 44 leaders that carry such a callout on six of these sheets (a found arrow within 12 px of a tip read off the crop, so roughly; none of 8 on 124), and 6 to 25 other arrows a sheet then have to be explained. An agent that overlooks
a callout is caught only when its arrow is among those found, when it copied the note into `general_notes`, or when it listed the radius as a dimension.

Planted cases (`tests/breakit/cases_round5.py`, sheets and parts made by the test, frozen first):

| Split | Bad / good | Wrong passed, before -> after | Right failed, before -> after |
|---|---|---|---|
| dev | 8 / 5 | 1 -> 0 | 5 -> 0 |
| held out | 11 / 7 | 0 -> 0 | 7 -> **1** |

Before, the new keys did not exist, so nearly everything was refused. One good dev case measured a thickness through its own hole and was corrected after the freeze. The held-out one left is a mistake in the case: the rounds cut
the stated 80.0 over corners to 79.7.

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

## Small rounds (lane kern5)

Practice on the third sample: the same parts the examiner had already judged, so nothing here is blind. Jobs were the builders' own, rewritten only where the table says so.

| Part | Place | Delivered | Same job, code before this lane | Now |
|---|---|---|---|---|
| 121 | R1, pocket floors into the dia 60 hole, 8 places | 24 edges, 173 mm left | 24 left | 0 left |
| 121 | R1, upright corners between rib and boss, 8 ribs | left off | not tried | 0 left (97 inside edges), with one `fillet_rest` in place of a hand-made cove |
| 124 | R0.5, outside edges | 84 edges, 1251 mm left | no mesh on one face | 12 edges, 32.9 mm left, all where a hand-cut R2.5 stops at (108.3, -6.7) and (108.3, 18.5). Job with exact tangents and the 0.5 at the end |
| 131 | R0.5, top edge of R186.59 | left off | refused in the delivered order | done, before the other top edges |
| 131 | R0.5, step from z 15 to 23 | noted as missing | in the delivered file already | same |
| 131 | R2.71 in the lower pocket | accepted | refused | refused, and rightly: the wall there is R2.0. Rerun with 1.9 in that corner, so one of the two readings is still wrong |
| 149 | 16 slits of 0.5 x 1 where the floor round passes the pocket walls | there | there | gone: floor rim first, then the walls |
| 122 | upper end of the recess | plain run-out | same | **not done**: an S-step of two R2 over 2 mm has no wall between the rounds, so it is a swept profile and not a round on an edge |

All four rewritten jobs pass the benchmark's own gate (OCP 7.9), 124 for the first time.

What changed: `ball_ext.py` rolls the ball itself when the kernel refuses and puts the faces together from its path; `rounds_ext` does the refused edges first and the rest after. The old refusal on 121 was our own check, which took the
walls for flat. Cost: nothing where the kernel works at once; 0.2 to 2 s for each run of edges the ball does; 124's last feature takes about 6 minutes, 2 of them one kernel call that never comes back.

## The verdict on a finished part (lane verdict6), first round

Superseded in part by the second round below: statuses, conflicts, counts and the time of 109 have changed since.

Question: does `cad part_check` say ok on a right part without an invented volume, and not ok on a wrong one, with the place? Changes: `phlasma/cad/sheet_evidence.py`, and the rows described in `docs/READING_DRAWINGS.md`, section 6c.

**Planted cases** (`tests/breakit/cases_verdict6.py`, parts and sheets made by the test, frozen before the fix):

| | Cases (bad/good) | False passes before → after | False alarms before → after | Crashes |
|---|---|---|---|---|
| dev | 20 (14/6) | 1 → 0 | 5 → 1 | 0 |
| held out | 17 (12/5) | 1 → 0 | 5 → 1 | 0 |

Two things about these numbers. After the freeze one point was moved: the opening in two dev cases had been put where the picture does not look through the window. And held-out `bracket-nose` (a round on an edge drawn sharp) still passed
after the first version and was caught after the next one, so the held-out false pass count is not fully blind. The two false alarms left are in `tests/breakit/open.json`; both come from dimension ink close to the outline.

**The sixteen parts of the fourth sample.** Practice, not blind: sheets, answers and the examiners' verdicts were known while this was built. Inputs are the builders' own readings, views and rows, with their volume row kept but no longer counted.
Rerun with `tools/bench_verdict.py`.

| Examiner says | ok | refused |
|---|---|---|
| complete (8) | **0** | 8: six `check_failed`, two `not_fully_checked` (105, 114) |
| not complete (8) | 0 | 8, all `check_failed` |

**So on real sheets the verdict still does not tell right from wrong by its status word.** It refuses everything. What is better is what it names.

| Wrong part | True miss | Does the verdict name it? |
|---|---|---|
| 104 | R1.2, a missing R1 and R2, an R1 built as R2 | yes, all four by arrow: three as wrong, one as open. One more callout (R10) is called wrong and is not |
| 110 | R13.8, 46.2, dia 35.5, 25.3, 86.8 | the first three as failed rows. 25.3 and 86.8 only as "left out, not measured" |
| 130 | 60.6, R2.2, window closed by a 1 mm skin | 60.6 open, with 60.498 measured; R2.2 as failed. The skin only as a face that no view shows, "1.00 mm of metal behind it". With the two pictures laid over by hand: named as wrong in three rows |
| 139 | 1 mm blend left off at the internal corners | yes, as open: 171 sharp edges, 5588 mm, let off by the job |
| 148 | 106.3, off by 0.051 | listed as left out and not settled, not as wrong |
| 134, 137, 140 | 281, 6.00 (4X), 101 (the sheet contradicts itself) | **no**. They are refused for other reasons. In 137 a right size (10.27) is called wrong |

| Right part | Why it is refused |
|---|---|
| 105 | nothing wrong found. Detail C not laid over, four small differences, hole-mouth chamfers seen in no view |
| 114 | nothing wrong found. The flat pattern can't be laid over a folded part, so 12 of its lengths stay open |
| 146 | one view is called different; some sizes open |
| 109, 125, 133, 136, 141 | the overlay finds differences in shape that no number on the sheet states (125 loft creases, 133 blends and ribs 0.3 to 0.9 mm off, 141 a boss outline about 2 mm off), mixed with false alarms from text and extension lines |

Added by hand to the builders' inputs: nothing for the tables above. For 130, two isometric views (box, direction, up, scale, anchor each, found with a pose search) and one opening. For 105, one picture, which did not help: the overlay
called six places in it wrong, so the right part went from `not_fully_checked` to `check_failed`. The other fourteen were not completed by hand.

Limits. A sheet that contradicts itself is not noticed. The count in "(4X)" on a diameter is not compared with the holes. Arrow places read by eye (up to 20 px off) give open items, not verdicts. 109, a part with a modelled thread, takes 20 to 30 minutes.

## The verdict on a finished part, second round (lane verdict6b)

Since this round `check_failed` means: something printed is contradicted, or a drawn outline is absent or plainly elsewhere by more than a line's width, over more than the view's limit (1.5 % of its edges, at least 3 mm; both numbers stand in
the verdict). Everything undecided is `not_fully_checked`, with one list, `undecided`, largest first. The line width is measured per view and was chosen as the limit before the sixteen parts were looked at.

**Planted cases** (`tests/breakit/cases_verdict6b.py`). Scored by status: a wrong part must be `check_failed`, a right one must not be.

| | Cases (bad/good) | False passes first → now | False alarms first → now | Crashes |
|---|---|---|---|---|
| dev | 17 (7/10) | 1 → 0 | 5 → 0 | 0 |
| held out | 15 (7/8) | 1 → 0 | 6 → 0 | 0 |

"First" is the frozen score of each case before its fix; the last eight cases (line weight, shaded pictures) were planted later, each before its own fix. One dev conflict was changed after the freeze: 80.0 and 80.1 can both be rounded from
80.05, so that sheet did not contradict itself; it prints 80.3 now. The held-out column is not fully blind: two held-out cases went wrong during the work and showed a fault in the new code, which was then repaired by general rules.
The cases of the first round now give 0 false passes and 2 false alarms (one of them a true "not fully checked"), in 68 s instead of 240.

**The sixteen parts again.** Same inputs, nothing added by hand. Practice, not blind.

| Examiner says | ok | not_fully_checked | check_failed |
|---|---|---|---|
| complete (8) | 0 | 4: 105, 109, 114, 146 | 4: 125, 133, 136, 141 |
| not complete (8) | **0** | 2: 134, 137 (only the sheet's own contradiction is at fault) | 6: 104, 110, 130, 139, 140, 148 |

The aim was no right part with `check_failed`. It is not met. The four are refused for shape that no number states and that lies further from the drawn line than its width:

| Part | Views over the limit, mm (limit) |
|---|---|
| 125 | A-A 58.5 (36.0): a crease of the lofted body 2 to 4 mm from the drawn one |
| 133 | front 46.7 (17.3), side 23.2 (15.8), B-B 33.2 (15.7): blends and ribs 0.5 to 3.2 mm off |
| 136 | six views; in B-B 862 mm of edge 4.9 mm off, where a line is 2.3 mm wide |
| 141 | plan 179 (143), side 50.7 (49.5), AAl 19.6 (18.1): just over; the largest piece stands 2.0 mm off with a line of 1.6 |

Nothing was tuned to let them pass. 141 would have passed under the version before the last fixes.

| Wrong part | True miss named? |
|---|---|
| 104, 110, 130 | as in the first round; 35.5 on 110 is now listed as a conflict of the sheet |
| 134 | yes: 281 against 334 and 308, as `sheet_conflict` |
| 137 | only when the printed "4X" is given as `count`, which the builder had not done: `sheet_conflict` on that id |
| 140 | no. It is refused for other lines. The builder's rows measure 101 at one corner and 200 between other faces, so both are true of the part |
| 139, 148 | as in the first round: open, not named as wrong |

On 136 two more "off centre" conflicts are listed (1.4 mm); nobody has confirmed them.

**Views added by hand.** None of the three reaches ok.

| Part | Added | What it settled | What is left |
|---|---|---|---|
| 105 | detail C and both pictures, named in `views` too | all arrows, all ten chamfers, every view | 33 mm of small strokes in the plan, section and pictures, each view far below its limit, and thin lines nobody has explained |
| 114 | the two pictures named in `views` | both pictures vouched for | the flat pattern can't be laid over a folded part: ten edge callouts and 12 lengths |
| 146 | both pictures (100 % and 99.8 % of the edges found) | every view | 14 faces not shown anywhere, three sizes the builder left out, small differences |

**109.** Of its 20 minutes 17 were one kernel call: exact hidden-line removal looking along the cut thread. Parts with more than 150 free-form faces now have their hidden lines found on flat pieces a tenth of a pixel fine; 109 takes under 2 minutes in all.
