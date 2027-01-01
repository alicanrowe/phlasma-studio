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

Also by eye, because nothing checks it:

- notes, thread callouts, counts ("4X"), which side a section looks from
- a dimension that points at nothing. Say so, and don't invent an edge for it
- lengths written on an isometric or pictorial view. Mark them `"nts": true`, and find the plane they are measured in before using them

Sizes the sheet shows but doesn't state go in `measure`. They come back labelled as scaled. Keep that label all the way to your report.

## 4. Write the part down before modelling

One line per feature: what it is, which view shows its outline, which view or section shows its depth, which dimensions fix it. Then two questions:

- Is every dimension used by some feature? One left over is a feature you missed.
- Does every feature have position, size and depth? What is missing comes from symmetry, a note, or `measure`, in that order.

## 5. Model

- Solid parts: `cad feature_tree`. Sheet metal given as a flat pattern with bend lines: `cad fold`. Look in `docs/VERBS.md` for anything else, and in the module's docstring for the job format.
- Outline made of tangent arcs: place the arc centres and radii from the dimensions, and compute the tangent points. Don't read tangent points off the picture. `string()` in `tools/cadgenbench_read3.py` does this for a list of circles.
- Start with the body and the biggest cuts, run, look, add a few features at a time. Fillets last, smallest last.
- If an operation doesn't exist, build everything else and say what is missing. Don't drop the part.

## 6. Check the result against the sheet, not against your job

- `cad part_check` with every stated dimension as a requirement, in the numbers printed on the sheet.
- Points just inside and just outside each surface, worked out from the sheet's numbers and not from your model, catch a feature on the wrong side. `tools/cadgenbench_read3.py` has examples.
- Draw the part from the same directions as the sheet (`cad drawing`) and compare view by view: same outline, same holes, same hidden edges. Mirror images pass most dimension checks, so compare one unsymmetrical feature with the pictorial view.

## 7. Report

Dimensions stated, and how many of them the part meets. What was scaled. What was assumed. What is missing. What `not_checked` still lists. A part with one dimension unmet is incomplete, not done.

If you stop because you ran out of time, write "not finished". Don't write that the drawing or the tool made it impossible.
