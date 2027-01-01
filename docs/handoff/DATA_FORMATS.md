# Data formats

## run.json (every verb, every module)
```
{ "status": "ok" | "check_failed" | "not_fully_checked" | "error" | "bad_job", "started": ISO time, "seconds": n, "opts": {...},
  "failed_checks": [names],            # present when status is check_failed
  "checks":  { "<name>": {"pass": bool, ...numbers} },
  "metrics": { ... },  "outputs": { "<label>": "relative path" },
  "input_hash": "...", "versions": {...} }
```
`status` is `check_failed` when any `checks[*].pass` is false (`phlasma/core/jobs.py`), and `not_fully_checked` (exit code 5) when nothing failed
but the job leaves out something its verb must be told; `must_state` names it. A garment drape needs its piece list with sides, seams, measurements and collar in `spec`. `log.jsonl` is one JSON event per
line: `{"t":..,"lvl":..,"ev":..,...}`. A verb returns `dict(outputs=, checks=, metrics=)`; a verb may carry a JSON `SCHEMA`.

## Job files
- CAD: `{"parts": [...]}` JSON, or a Python file with `PARAMS` and `build(p) -> Model` (`examples/cad/`).
- Buildable: `{"flat":[{"file","material","stock_in","qty","step"}], "machined":[{"file","material"}],
  "drives":[{"name","holding_nm","rated_a","run_a","need_nm"}]}`. Units: mm in geometry, inches for stock, N m for torque.
- Garment: `patterns[i].points = [[x_mm, y_mm, flag]...]` (flag 0 = corner), `seams[j] = {a, la, a0, a1, b, lb, b0, b1, kind}`,
  optional `sim` overrides, `buttons`, `inserts`, `held`, `holes`, `engrave`, `tag`, `tones`.
- Optimize (PR 25): spec = family defaults plus per-design overrides (each needs a reason); study = parameter ranges + evaluator.
Units: millimetres, Z up, Y forward.

## buildable_report.json
`{"ready": bool, "failed": [...], "flat": [...], "machined": [...], "drives": {name: {"margin": x, ...}}}`

## catches.json (phlasma repo; drawn on phlasma.com/investors/#catches)
```
{ "_help": "...", "entries": [ {                      # newest first
  "id": slug, "date": "YYYY-MM-DD", "date_label"?: text, "project": "Stinger", "mechanism": part,
  "status": plain words ("Fixed in the design", "Open, fix in progress", "Fix tested in analysis, not yet in the design",
            "Found, reading corrected"),
  "found_by": check, solver or person, "wrong": what, with numbers and units, "changed": what changed or is tried,
  "basis": "Calculated" | "Simulated" | "Measured" + caveat,
  "images"?: [{"src","alt","caption"}],   # before/after heat map on black, no text baked in
  "link"?: {"href","label"} } ] }
```
Rules: say calculated or measured; never claim built or tested unless it was; update the entry when a fix result is back.
Validate: `python3 -c "import json;json.load(open('catches.json'))"`. Prose version: `CATCHES.md` in the phlasma repo.

## credits.json (phlasma repo; drawn on /built-on/)
`{"groups":[{"title", "items":[{"name","use","licence","url"}]}], "pending": text}`. List only tools actually used; the
licence must match the project's own licence file. Anything unconfirmed goes in `pending`.

## Heat-map data (`results/heat-maps/*.json` in the phlasma repo)
- `walls.json`: list of `{label, before, after}`, each a thin-wall raster `{w, h, mm_per_px, thin_mm, need_mm, sheet_mm, grid}`.
- `machine_before/after.json`, `tilt.json` (`{before, after}`), `clear.json`: geometry and per-part scalar fields.
- `motors.json`: `{before:{drive:{margin, need_nm}}, after:{...}, com_before:[x,y], com_after:[x,y]}`.
Data files carry no colour or text. `heat.html` maps numbers to colour on black.

## Dataset (this pack)
JSONL, one example per line; see [dataset/README.md](dataset/README.md).
