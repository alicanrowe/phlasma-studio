# From a drawing to a checked STEP

For an agent that has never done this. Input: a picture or PDF of an engineering drawing. Output: a STEP file, and a list of what was read, assumed and not checked.
Most failures were not misread numbers. They were a second sheet nobody opened, "I can't read this" said of a small preview, or stopping after the hard part. So follow the order.

## 1. Look at everything you were given

- List the folder. A drawing can be several files (`input.png`, `input2.png`) or several pages. Open all of them.
- Look at each whole sheet once, for orientation only: which views, sections and details there are, and what the notes say (thickness, default radii, units, "typical", "2X").
- Never read a number from the whole-sheet preview, and never call a sheet illegible from it.

## 2. Make crops and read those

```bash
echo '{"image": "/abs/path/input.png"}' > read.json
phlasma --out out/read1 cad read_sheet read.json        # needs scikit-image, and pypdfium2 for PDF: pip install "phlasma[read]"
```

- `overview.png`: the sheet with view boxes (V1, V2...) and the dimension arrows found (s1, s2...; leaders h1...).
- `cards_N.png`: one small picture per dimension found, text upright, with its id. The quickest way to read.
- `crops/V1_1.png` ...: every view in large pieces with sheet pixels on the rulers. Pale grey text comes out dark here.
- `found.json`: pixel positions of spans, leaders, circles and lines.

Read the cards first, then go through **every** crop. The cards miss small arrows, most radius and diameter leaders, and all notes. Work view by view, and write down each dimension as it is printed.

## 3. Hand your readings back and let the drawing check them

```json
{"image": "/abs/path/input.png",
 "dimensions": [
  {"id": "length",  "value": "229.9", "kind": "length",   "span": "s1"},
  {"id": "step",    "value": "36.20", "kind": "length",   "from": [511, 402], "to": [1090, 402]},
  {"id": "bore",    "value": "22",    "kind": "diameter", "at": [1410, 655]},
  {"id": "corner",  "value": "5",     "kind": "radius",   "leader": "h3"},
  {"id": "slope",   "value": "35",    "kind": "angle",    "span": "s18"}],
 "measure": [{"id": "slot height", "from": [700, 510], "to": [700, 560]}],
 "ignore": {"s7": "two hatch lines, not a dimension"}}
```

`from`, `to` and `at` are arrow tips in sheet pixels, from the crop rulers. Write values as strings, so "36.20" keeps its two decimals. Run the same command with a new `--out`.

| It says | Do |
|---|---|
| `36.2 here measures 39.2 at this view's scale: reread` | open the crop and read it again. If the number is right, the ends are wrong: see "crowded" below. **Never change a reading to the measured value without seeing it printed** |
| `half: a radius read as a diameter` | look for the R or the diameter sign |
| `the others between the same lines make ...` | one number of that chain is wrong: reread all those named |
| `second_scale`, or `no one scale fits` | two views were taken for one. Give `"views": {"A": [x0, y0, x1, y1], ...}`, one box for each view that has its own scale |
| `spans_read`: not read | read it, or put it in `ignore` with a reason |
| crowded: two lines a few pixels apart, or the wrong tip taken | give `from` and `to` yourself, with `"exact": true` |

Repeat until what is left is explained. Then read the last digits once more, by eye. **The check catches a wrong first digit nearly always, a wrong last digit about one time in five**: 0.1 mm is less than a pixel on most sheets.
Each reading's `resolution` in `found.json` says how big an error has to be before it shows.

Two things help with last digits:

- **Say which numbers belong together.** `"sums": [{"total": "overall", "parts": ["a", "b", "c"]}, {"equal": ["height front", "height side"]}]`. Lengths of one chain are often spread over two views, and no
  drawn line joins them, so only you know. They then have to add up within rounding, which is far finer than a pixel.
- **Look at `last digits` in `not_checked`.** It lists readings that measure the same and are printed differently, such as 139.2 and 139.3. They may be two features, or one misread.

A piece of a dimension line between the arrows of two of your readings is not asked for again (`between_two_readings`). Two views at different scales in one box are now separated when a straight line runs between them.

Also by eye, because nothing checks it:

- **notes are dimensions.** "All edges 0.5", "R5 TYP", "4X", "unless noted" each state a size for every place they cover. Write one down as a dimension with a count, and check it in every place, or it is the one left off
- thread callouts, counts ("4X"), which side a section looks from
- a dimension that points at nothing. Say so, and don't invent an edge for it
- lengths written on an isometric or pictorial view. Mark them `"nts": true`, and find the plane they are measured in before using them

Sizes the sheet shows but doesn't state go in `measure`. They come back labelled as scaled. Keep that label all the way to your report.

**Openings.** A hole marked THRU, or a window a picture looks through, goes into `"openings": [{"id": "window", "at": [2200, 640], "drawn": "the far wall is seen through it in the lower picture"}]` (or `"text": "THRU"`).
`at` is a point inside the opening where nothing but air is in the way. part_check then looks along that line on the part. A thin skin left over a window shows in no dimension, and not always in the overlay.

**Counts.** "4X Ø5" is a reading with `"count": 4`. part_check then counts the holes of that size on the part. Counts of radii and chamfers go into `edges`, below.

**Views.** If you give your own `views`, give all of them, pictures too. Drawn areas you leave out come back as `views_not_named` and keep the verdict from being ok. A title block or table goes into `ignore` under that name.

### Radii and chamfers: write down how far each one reaches

Do this in the second read_sheet run. Until it is done, `edge callouts` stands under `not_checked`, and part_check refuses the part.

```json
"edges": [
  {"id": "rim",  "kind": "round",   "value": "0.5", "text": "R0.5 (ALL EXTERIOR FILLETS)", "scope": "outside", "at": [1671, 692]},
  {"id": "win",  "kind": "round",   "value": "4",   "text": "R4 (6X)", "count": 6, "leader": "h7"},
  {"id": "hole", "kind": "chamfer", "value": "1",   "text": "1 x 45° TYP", "count": 8, "at": [932, 588]},
  {"id": "bore", "kind": "round",   "value": "1",   "drawn": "double line round the bore in A-A, no callout", "count": 1}],
"general_notes": ["ALL RADII 5 UNLESS NOTED"],
"ignore": {"h1, h2": "section arrows"}
```

1. Go through every crop for R, x 45°, FILLET, CHAMFER, TYP, ALL, UNLESS. Then the margins and the title block: every note goes into `general_notes`, `[]` if there is none. **The program reads no text and finds only about one
   leader in five, so a callout you skip is mostly not noticed.**
2. Give each its extent. One arrow: `count` 1. "4X": 4. TYP: count the places on the sheet. "All", "unmarked", "unless noted": a `scope` (outside, inside, all; `radii` for "all radii are 5", which asks for no new rounds).
3. An edge drawn as a double line with no callout is a round too. Write it as `drawn`. Nothing else will ask for it.
4. In part_check, with `"sheet": "found.json"`, read `edge_callouts_placed`. It measures the whole part and lists each sharp edge with place and length.

| It says | Do |
|---|---|
| `86 outside edges ... are sharp, the longest at ...` | round them. If the kernel refuses, the part is **not finished**: say so, with this list |
| an edge the sheet really draws sharp | `"edge_exempt": [{"hole": 8, "why": "one circle in the front view"}]`, or `at`, or `face`. "The kernel refused" is no reason. It comes back in the verdict |
| `rounds of a size no callout states` | wrong radius, or a size you scaled: add it to `edges` as `drawn` |
| `They are 8 faces that run into each other` | `"edge_places": {"win": {"at": [[x, y, z], ...]}}`, one point on each place |
| `the text limits it to ...` | `"edge_places": {"pk": {"within": [[[x0, y0, z0], [x1, y1, z1]]]}}` |
| `rounds_no_callout_covers`, `more_places_than_asked` | no failure. Look at each once: is it on the sheet? |

Formats: `phlasma/cad/edge_notes.py` and `edge_rounds.py`.

## 4. Write the part down before modelling

One line per feature: what it is, which view shows its outline, which view or section shows its depth, which dimensions fix it. Then two questions:

- Is every dimension used by some feature? One left over is a feature you missed.
- Does every feature have position, size and depth? What is missing comes from symmetry, a note, or `measure`, in that order.

**Chains of rounded numbers.** A sheet printed to 0.1 can say 64.2, 13.7 and 87.5 where 73.8 + 13.7 = 87.5 and 9.7 + 64.2 = 73.9. No number is wrong: each was rounded by itself. If you take some as exact, the
last one comes out 0.1 off and the part misses a stated dimension.

Don't settle this by hand. Give all printed numbers to `cad reconcile` together, before you model:

```json
{"points": {"O": [0, 0], "a": [-9.3, 0], "b": [-9.3, 30]}, "lines": {"wall": ["a", "b"]}, "circles": {"pin": ["O", 12.6]}, "drawn_mm": 0.3,
 "constraints": [{"type": "fix", "p": "O"}, {"type": "vertical", "a": "wall"}],
 "printed": [
  {"id": "x", "value": "9.4", "along": "x", "of": ["O", "wall"]}, {"id": "r", "value": "12.5", "kind": "radius", "of": ["pin"]},
  {"id": "corner", "value": "8.3", "along": "y", "of": ["O", {"meet": ["wall", "pin"], "near": [-9.4, 8.3]}]}]}
```

`phlasma --out out/rec cad reconcile sheet.json`. As exact numbers these three put the corner at 8.24. The result meets all three; build from the points, radii and `outlines` in `reconciled.json`, unrounded.

- Points and radii are where the sheet *draws* them, scaled. `drawn_mm` is how far off that can be. Relations the sheet draws (tangent, parallel, symmetric) go in `constraints`; printed numbers never do.
- **Put in every printed number of the view, also those you don't need.** Only numbers in the list are held. A position you scale although a number fixes it is the most common small miss.
- `hold` the hole sizes and datum positions. They stay exactly as printed if the others allow it.
- `printed_numbers_agree` fails: the named numbers contradict each other. Look at those again first. If the sheet really contradicts itself, name one in `set_aside` and say so in the report.
- `near_the_drawing` fails: a shape exists, but far from the drawn one. A number hangs on the wrong feature.
- `scaled_only` lists what no printed number fixes. Look for the number once more, then say in the report that it was scaled.
- A modelling workaround (a gap of 0.08 so that a round builds) moves where lengths end. Put it in the relations and solve again; don't add it afterwards.
- Never scale a radius or arc centre that is printed. Look for it among the numbers first: an oval boss "68.7" and "51.3" is an arc of R68.7 centred 51.3 out, not an ellipse.

## 5. Model

- Solid parts: `cad feature_tree`. Sheet metal given as a flat pattern with bend lines: `cad fold`. Look in `docs/VERBS.md` for anything else, and in the module's docstring for the job format.
- Outline made of tangent arcs: place the arc centres and radii from the dimensions, and compute the tangent points. Don't read tangent points off the picture. `string()` in `tools/cadgenbench_read3.py` does this for a list of circles.
- Start with the body and the biggest cuts, run, look, add a few features at a time. Fillets last, smallest last.
- If an operation doesn't exist, build everything else and say what is missing. Don't drop the part.
- Small rounds: "all edges not named otherwise R0.5" is one last feature, `{"id": "rest", "type": "fillet_rest", "r": 0.5, "only": "convex", "allow_left": true}`, with `except` for edges that stay sharp. Then read `left` in
  `history.json`: every edge it could not do, with its place, length and `why`. An empty list is the goal; if some stay, put them in the report. To redo one, name it by that place: `{"type": "fillet", "r": 0.5, "edges": [{"at": [x, y, z]}]}`.
- Model tangent walls exactly tangent (compute the touch point to 9 decimals) and don't leave a gap or overlap of 0.05 to help the kernel: the round then ends where it should, and the workaround leaves slivers no round fits.
- When a round is refused, change the order before giving up: floor rims before the foot of the walls, large rounds before small ones, all R0.5 in one feature at the end. "Curves more tightly than R" is not the kernel: that ball does
  not fit in that corner, so one of the two radii was read wrong or belongs elsewhere.

## 6. Check the result against the sheet, not against your job

Two runs before every delivery. They catch different things: the first sees what was never written down, the second sees what is too small to see.

**a. Lay the part over the sheet.**

```json
{"step": "part.step", "image": "input.png", "views": {
  "front": {"box": [340, 460, 770, 1040], "direction": [0, 0, -1], "up": [0, 1, 0], "scale": 3.28, "anchor": [[0, 0, 0], [457, 903]]},
  "A-A":   {"box": [390, 1020, 1210, 1215], "direction": [0, -1, 0], "up": [0, 0, 1], "scale": 2.63, "anchor": [[0, 0, 0], [799, 1034]], "cut": [0, 0, 0]}}}
```

Add `"sheet": "out/read2/found.json"`: every printed size is then also measured between the edges its arrows stand at, and part_check can use the result.
`phlasma --out out/over cad overlay_sheet over.json`. Scale is read_sheet's `px_per_unit`; the anchor is any point you can find on both. Do every view, section, detail **and isometric picture**, the largest ones first, because a detail at twice
the scale shows half the error. Then open each `compare_*.png`:

| It says | Do |
|---|---|
| `beside`: the sheet draws this edge 0.7 mm further towards ... | the width or position is wrong. Look for the dimension that gives it |
| `no_edge`: a line here and the part has no edge | a feature you left out. A second line 1 mm inside an edge is a round |
| `not_drawn` | a feature you made up, or an edge that should have been rounded away |
| `scale_holds` fails | the part is the wrong size, or the scale is |
| `not_checked`: in line with a dimension's line | look: an extension line can hide a missing edge |

**A dimension the overlay disagrees with belongs to another feature: find it.** Don't keep the printed number and don't keep the drawn size. If "15.08" read as a rib gives a rib that is drawn 16.5 wide, the 15.08 is not the rib.
Follow its extension lines to where they start.

What it does not see: errors under about half a pixel (0.1 to 0.5 mm on most sheets), hidden lines, depth along the view. So:

**b. Measure every stated dimension on the STEP.** In `cad part_check`, one row per reading:

```json
{"step": "part.step", "sheet": "out/read2/found.json", "overlay": ["out/over/overlay_sheet.json"], "left_out": {"d9": "thread depth: a STEP does not carry it"}, "requirements": [
  {"id": "gap", "type": "dimension", "value": "64.2", "of": [{"plane": [9.7, 90, 0]}, {"plane": [73.8, 70, 0]}], "reads": "d3"},
  {"id": "corner y", "type": "dimension", "value": "8.3", "along": "y", "of": [{"meet": [[-9.4, 20, 4], [-2, 12.3, 4]]}, {"axis": [0, 0, 0]}], "reads": "d4"},
  {"id": "floor rounds", "type": "dimension", "kind": "radius", "value": "5", "every": [[{"round": [70, 0, 6]}], [{"round": [99, 5, 6]}]], "reads": "d5"}]}
```

If you used `cad reconcile`, add `"reconciled": "out/rec/reconciled.json"`: its printed numbers become rows with the same bands, so you don't type them again. Numbers it can't place on the part are named and fail until you
give them a `part` or a reason in `left_out`. It needs `place` in the reconcile job (where the view lies on the part).

It holds each number to half its last printed digit, so a miss of 0.06 shows. With `sheet`, a reading nobody turned into a row fails, and so does a dimension arrow nobody read. Give "4X" and "TYP" all their places in `every`.
The features you can name are listed in `phlasma/cad/stated_dims.py`. A radius on a drafted or free-form wall can't be measured there: check it in the overlay and say so.

**c. Read the verdict.** Hand over three things: the readings (`sheet`), the views laid over the final STEP (`overlay`), and the rows. Lay the views over again after every change to the part: an older overlay is refused.
**Don't state a volume the sheet doesn't print.** One taken from your own model proves nothing.

| Status | Means |
|---|---|
| `ok` | every printed size met, every view laid over, every face explained by a number or by a drawn line |
| `check_failed` | a printed size, callout, count or opening is contradicted, or a drawn line is plainly missing or elsewhere. The row names the place |
| `not_fully_checked` | nothing is contradicted, and something is undecided. Go through `undecided` in part_check.json from the top, the largest first, or put it in your report. It is not ok |

| Row | Do |
|---|---|
| `views_laid_over`: nobody laid the part over ... | place that view too. For a picture that is a true isometric, try direction [-1, -1, -1] and its mirror images. Many are not: take the image vectors of x, y or z from corners you can name, and solve. If the outline fits and the inside does not, you look at it from behind. Name each picture in the `views` of read_sheet too |
| `unprinted_shape` | no number states it, and your line stands beside the drawn one by so many mm. It fails above the width of a drawn line. Move the edge to where the sheet draws it |
| `sheet_conflict` | the sheet contradicts itself. Say which number you followed and why, by id. Don't build a notch that satisfies both |
| `counts_met` | a hole is missing, or has another size |
| `coverage`: face at ..., 1.00 mm of metal behind it | go to that place. A thin skin, a pocket too shallow, a boss the sheet doesn't have |
| `coverage`: no view shows | it may be anything. Find the number or the view that fixes it |
| `edge_callouts_placed`: under its arrow stands R2.000 | the right number of rounds, in the wrong places |
| `arrows_followed` | give the exact tip of that arrow in `at`. Places read by eye were up to 20 px off |
| `sizes_put_aside`: left out because ... | write a row for it. Only what a STEP doesn't carry may stay out: `{"kind": "thread", "why": ...}`, or `{"same_as": "d3", "why": ...}` for a size printed twice |
| `edges_let_off` | the sheet asks for a round there and you exempted it. Say so in the report |
| `as_drawn_in_every_place` | a stroke that may be an edge or dimension ink. Look. If it is a dimension line or text: `"explained": [{"view": "front", "at_px": [821, 1701], "is": "extension line"}]` |
| `openings_are_open`: closed by 1.85 mm of metal | cut it through |

Also:

- Points just inside and just outside each surface, worked out from the sheet's numbers and not from your model, catch a feature on the wrong side. `tools/cadgenbench_read3.py` has examples.
- Mirror images pass most dimension checks. Compare one unsymmetrical feature with the pictorial view.

## 7. Report

Dimensions stated, and how many of them the part meets. What was scaled. What was assumed. What is missing. What `not_checked` still lists. Give the verdict's status word as it is: `not_fully_checked` is not ok, and neither is a size
you left out because you couldn't build it. A part with one dimension unmet is incomplete, not done.

If you stop because you ran out of time, write "not finished". Don't write that the drawing or the tool made it impossible.
