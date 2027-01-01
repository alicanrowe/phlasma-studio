# The app contract

`phlasma app` is a local server (standard library only) plus static files. The window never holds state the CLI or an agent can't reach: every action is a JSON job and a run folder.

## Routes
| Route | What |
|---|---|
| `GET /api/app` | `{app: "phlasma", version, instance, unavailable: [sentence]}`: who is answering, and what this install can't do (no CAD kernel, no stress maps) |
| `GET /api/catalog` | `[{verb, module, title, blurb, example, slow?, inputs: [Input]}]` |
| `POST /api/parse {text, base?: id}` | with `base` (the open run), a text that changes that part answers `{edit: true, verb, module, set, job, changes, understood, assumed, missing, unread, refused}` instead (see Words). Without it, or when the text asks for a part of its own: |
| `POST /api/parse {text}` | `{verb, module, job, assumed: [{key, value, why}], missing: [{key, question}], unread: [text], refused: null or a reason}`. A key can be in both `job` and `assumed`: `job` holds the value, `assumed` says how it was read. `unread` are numbers in the text that no input took |
| `POST /api/parse {verb, key, text, unit?}` | one value typed into its own field: `{value, error}`. Reads units and sums ("4 in", "80 + 15", "3 1/2 in", "2 * 40", "2 kN"); `value` is in the input's own unit. `unit` ("cm", "in", "mm"): what a bare number is in, for an input with `show_unit`. `error` is a sentence, with the range when it is out of range |
| `GET /api/runs/ID/thumb`, `POST /api/runs/ID/thumb {image}` | the run's small picture for lists. POST a base64 png, jpg or webp (a `data:` address is fine, 400 KB at most); it replaces the one before. 404 until there is one; Info `thumb` says so |
| `POST /api/runs {verb, job, request?, stated?: [keys], why?: {key: reason}, parent?: id, again?: true}` | starts a run, 201 with Info. When the same job was already finished by the same code (in the same family, with `parent`), nothing is started: the answer is that run's Info with `reused: true`. `again: true` runs it anyway ("Try again") |
| `GET /api/runs` | `[Info]`, newest first. Agent runs (MCP, CLI) appear here too, `origin: "agent"` |
| `GET /api/runs/ID` | Info: `{id, module, verb, title, request, origin, created, parent, status, seconds, headline, error}`. `error`: a plain reason when a run ended with no View (stopped, worker died), else null |
| `GET /api/runs/ID/view` | View (below). While the run is live, or when it ended without one: Info plus `inputs`. A finished run whose view was never made gets it made now (status goes back to `running` until it is there) |
| `GET /api/runs/ID/events` | server-sent events: `state` (Info), `progress` (below), `frame` `{sim, i, of, url}` (after one `drape_start`, see Live drape), `log` (raw line, not for people), `done` (Info) as soon as the verdict is in, then `sim` (Sim) for each stress simulation as it lands, then `end` `{}`. Leaving at `done` is fine; stay to `end` to get the simulations without a reload. Each `log` has an `id`; a reconnect with `Last-Event-ID` gets the rest and nothing twice. Close the EventSource on `end` |
| `POST /api/runs/ID/cancel {}` | stop it: `{cancelled}`. 409 for a live run an agent started: only the agent can stop it |
| `GET /api/runs/ID/fixes` | `{state: "searching" or "done", fixes: [{text, set: {key: value or null}, result: "verified" or "buildable", run: id or null, change}], tried?, note?}`: single changes that were really run and cure a failed or refused run, smallest `change` first. A number is moved until each strength has 1.1 times what it needs where that can be had, and a plate thickness only to one that is sold. The first call starts the search; ask again every second or so until `done`. Fixes appear as they are found and turn from buildable to verified |
| `POST /api/preview {verb, job, base: id}` | fast rebuild with no checks: `{parts, joints, dims}`, or `{unsupported: true, why}`, or `{superseded: true}` when a newer request for the same run overtook it (ignore it). See Preview |
| `GET /api/runs/ID/files/PATH` | any file named in a View (`glb`, `path`, `url`); add `?download` to save it |
| `GET /api/runs/ID/export.zip`, `/job.json` | everything to make the part; the job that made it |

Errors are `{error: sentence}` with the HTTP status; 507 means the disk is full.

`status`: `queued running verified failed refused error cancelled done`. `refused` = the generator said no such part exists for these inputs. `failed` = a part was made and a check failed. `done` = finished, but has no checks.

`progress`: `{stage, pct, detail}`, plain English. `stage` is the heading ("Trying frame sizes"), `detail` the line under it ("43 tried, lightest passing 262 g", may be empty), `pct` how far that stage has got (0 to 99) or null when it is not known. During the clamp's size search it also has `tried`, `best` `{set: {a_mm, t_mm}, mass_g}` or null, and `current` (the same plus `passes`) or null, enough to draw the frame converging.

Fixes: `set` goes over the run's own job; null removes the key (it lets go of a held size). `result`: `verified` = run in full and every check passed, and `run` is that run; `buildable` = the generator makes it and its strength and size rows pass, but no full run was made. Starting a run with `parent` = the failed run and exactly that job returns the finished fix run at once. An empty list with a `note` is an answer: nothing single cures it. Safety factors and margins are never offered. Runs made by the search have `origin: "fix"` and stay out of `GET /api/runs` until taken.

## View
```
{id, title, module, verb, status, seconds, created, parent, origin, request, headline, note,
 inputs:  [{key, label, unit, type: "number"|"choice", default, min, max, step, choices?, zero?, required, value, source: "stated"|"assumed"|"set"|"default", why}],
 parts:   [{id, name, glb, material: {id, label, color: linear rgb, metalness, roughness}, bbox, pose: row-major 4x4, step, volume_mm3, context?: true, copies?: n (alike parts drawn together from one file)}],
 joints:  [{id, name, kind: "prismatic"|"revolute", parent: id or null, child, origin, axis, min, max, value, ratio_of?: {joint, ratio}, blend?: {part, glb}}],   world frame; move the child by (value - home)
 dims:    [{id, label, value, unit, a, b, off, input: input key or null, pin?: job key, step?, at_least?: true, kind: "linear"|"diameter"|"angle"}],
 results: [{label, value, unit}],
 checks:  [{id, name, question, status: "pass"|"fail"|"open", value, limit, op, unit, margin, yes_no, method, source, assumes, inputs: [keys that move it], reason?: one line beside the verdict}],
 failure: null or {title, reason, checks: [ids], fixes: []},
 sims:    [Sim], files: [{name, label, path, size, group: "cut"|"send"|"print"|"buy"|"proof"|"more", sheets?}], caveat?: text,
 pattern: null or {pieces: [{name, outline: [[x, y]], grain?: [[x, y], [x, y]], seam?: [[x, y]], size?: [w, h], marks?: [{text, at: [x, y], turn}]}], unit: "mm"},
 record:  {status, digest, sealed_at, limits: [text], skipped: [name]}, view_error}
```
Geometry is millimetres, Z up, right-handed. A dim with `input` edits that input. A dim with `pin` is a size the solver chose: editing it sends `{[pin]: [v, v]}` in the job, which holds it.

Optional keys:
- Input `zero`: the words to show instead of 0 ("none", "not set"). An input's `default` is what the generator uses when the job leaves it out.
- Part `context: true`: drawn to show where the rest sits, not something this run designed or checked. Draw it see-through. Several parts may share one `glb`, each with its own pose. `step` is null for a part that is bought or only sized.
- Part `shown: "context"`: bought or fitting hardware drawn so the thing can be recognised (a handle, rails, motors' ends, hubs, flanges). Draw it solid, in its real material. It isn't in the sealed record: the View's `context_note` says so in one sentence, and the window prints it once.
- Part `finish`: "plate" (sheet stock, brushed along `grain`), "ground", "turned", "blackoxide", "zinc", "bronze", "cast", "painted", "rubber". `grain` is a direction in the part's own frame. `thread` `{d, pitch, length}`: the thread in the mesh is real geometry; the part's own file is a plain rod.
- View `section: {label, on}` with part `section_glb`: the part with its front half (the side facing -Y) cut away. With the section on, draw it in place of `glb`, solid, also for a `context: true` part. Parts without one stay whole, as shafts and keys do on a section drawing. `on` is how it starts.
- Check `reason`: one short line to stand beside the verdict (what its number leaves out or takes in). Check `rule: true`: a layout rule that is meant to be met exactly, so it is never `tight` and never the `closest`.
- View `caveat` (a sentence, or ""): the one important thing about this part that its checks don't cover. Show it beside the verdict, not only in the fold.
- Check `place: {part, at}`: the spot the check is about, world mm at the home pose.
- Joint `parent: null`: it turns or slides against the fixed world. `ratio_of`: no slider of its own; its value is `ratio` times the named joint's (degrees for revolute, mm for prismatic). `blend`: don't move the part, bend it: `blend.glb` is the same mesh (same vertex order) at `max`, and the shape between is linear from `min` to `max`.
- Dim `step`: the smallest change the generator keeps. `at_least: true`: the input is a floor, so a smaller value may not make the part smaller.
- Record `skipped`: checks that ran but had nothing to look at in this part, left out of `checks`. Say so near the seal.

Preview: one helper process keeps the CAD kernel loaded and is started when a finished run is opened. The sizes the solver chose in the base run are held unless the job pins them, so the run that follows may choose others, or refuse. Nothing in a preview has been checked: say so, and never show the base run's verdict beside it. Its meshes are in `<run>/preview/`, the last three are kept.

Sim, one of:
- `{id, kind: "stress", title, part, state: "running"|"done"|"failed", glb, max_mpa, yield_mpa, max_disp_mm, loads: [{at, vec, label, kind?: "pressure"|"torque"}], fixed: [{at, label}], note, compare: {label, unit, simulated, formula, ratio}, peak_mpa?, peak_at?, disp_limit_mm?, compare_disp?, elements, seconds}`. `running` and `failed` have only id, kind, title, part, state (and a note when failed): view.json is written with `running`, and each is replaced when it lands. The GLB carries per-vertex `_VON_MISES` (MPa) and `_DISP` (mm, vec3), which three's GLTFLoader gives as `_von_mises` and `_disp`. The GLB, `at` and `vec` are in the part's own frame: apply the part's pose. Colour from 0 to `max_mpa` and clamp above it: where a part has perfectly sharp inside corners, `peak_mpa` at `peak_at` is higher but has no true value. `vec` is N, N m for a torque, a bare direction for a pressure. `compare` sets the simulation beside the record's own hand calculation.
  Optional `governs` `{mpa, from: "check"|"picture", reason}`: the same place is measured by the record's formula and by the picture, and this is the higher of the two. Print this number (times a case's `scale`), not `max_mpa`, with its one-line `reason`; `max_mpa` stays the top of the colours.
- `{id, kind: "chart", title, x: {label, unit, values}, series: [{label, values}], y: {label, unit}, limit: null or {label, value, good: "above"|"below"|"near"}, point: null or {x, y, label}, note}`. A null value is a gap. `good` is the side of the limit that passes. `state` is absent: charts are ready with the verdict.
- `{id, kind: "drape", title, body_glb, glb (topology and final shape), frames: [url of raw little-endian float32 xyz in the GLB's vertex order, mm], dt}`

### Garments (`vest`, `skirt`)
- Live drape: one `drape_start` `{sim: "drape", body, glb, of, material, colour}` (`material` is the cloth, the same as the finished view's) as soon as the pieces stand round the body: `body` is the body's GLB (it never moves), `glb` the cloth's outer surface with its pieces still apart. Then `frame` `{sim, i, of, url}` about 45 to 90 times (a slow hanging cloth runs on until it is still, so `of` can grow; use the latest): raw little-endian float32 xyz, mm, in `glb`'s vertex order. Write it into the position attribute and recompute normals. All urls are under `/api/runs/ID/files/`. `progress` events give the stage in plain words and a percentage.
- A part with `"context": true` is there to be looked past (the body): not listed as something to make, not in the export, drawn quietly.
- `material` may also have `double_sided: true`, and `normal_map` (url) with `tile_mm`: the GLB's UVs are the flat pattern in mm, so set the texture's repeat to `1 / tile_mm`, wrapping both ways.
- A dim may have `kind: "girth"`: `path` is the line the tape takes on the draped cloth (world mm) and `value` the body's measurement. `a` and `b` are its outermost points, for a plain label. Other dims may carry a `path` too, the same length followed along the cloth.
- `pattern.pieces[i]`: `outline` is the cut line, `seam` the stitch line (a dart is part of the stitch line only), `grain` the grain arrow, `size` its width and height. `count` is how many to cut, `notches` ticks across the allowance `[[x, y], [x, y]]`, `marks` what is written along each sewn edge (centre of the words, degrees): two edges with the same letter are sewn together.
- A drape sim's `strain` (or null): `{url, unit: "%", min, max, p95}`; `url` is one little-endian float32 per point of the sim's `glb`, the stretch of the cloth against its flat pattern. The map is an average over about 3 cm round each point (`smoothed_mm`, said in `what`); `max_one` is the highest before averaging, and the stretch check uses the unaveraged cloth.
- The drawn cloth (`glb`, `frames`, parts) is the simulated one without the ripple of its mesh; measurements are taken before that.
- Input `form` ("straight" or "curved"): the shape of the tailor's form. A chest or waist size doesn't say which, so it is `assumed` unless the request names it.
- A drape sim has `material` (the cloth) so a replay looks like the result. Its `glb` holds the final shape, its `frames` the way there.
- `parent` matters: an edited garment whose pieces have the same cut starts from its parent's drape and is done in about half the time.

### Words (words.py)
Added when a view is read, so older runs have them too. The window prints these and works out none of them.
- Check: `kind`: "margin" (draw a bar) or "match" (about being as asked or as drawn: no bar). `short`: one unit for every margin, "1.05× what's needed", "0.41× what's needed", "over 10× what's needed"; "Yes" or "No"; for a match, what it came to. A match also has `actual_text` ("62.5 cm") and `asked_text` ("asked 62, within 1 cm"). `tight`: it passes with less than 3% to spare, so don't give it a calm tick. `value_text`, `limit_text` ("2.1×", "at least 2×"): always with enough figures to look different when they are. `recorded` `{value, limit, op, unit}`: the record's own number, when it is shown another way. `inputs`: on a clamp they include the frame's own sizes (`a_mm`, `t_mm`: not an input; hold one by sending `[v, v]`), first when held, last when the search chose them. `place` `{part, at}`, when known.
- Check working (working.py): `method` and `assumes` are plain sentences, `sources` `[{title, url or null}]` the same sources as `source`, to be linked. `sealed` `{method, source, assumes}` is the record's own text, for an audit, not for the window.
- View: `uncovered` [sentence]: what the proof doesn't cover (also in `record.limits`; `record.skipped` is empty because it is said there). `todo` [sentence]: what is still to be done by hand, from the generator's out/todo.json. `shopping` `[{name, qty, spec, note, kg?}]` from out/buy.json, which is also the file "CSV shopping list". `files_say`: the words for the button that opens the files ("Get the report" when there is nothing to make).
- View: `closest` `{id, text, tight, more}` or null; `more` `{text, key, set}` or null is one click for more margin: run `set` over the job. Null for a spring: no single input gives its tightest check more room. `held` `[{key, label, value, unit}]`: sizes the person holds; null for that key in a job lets go. `changed` `{from, title ("Compared with version 2"), sentence, checks: [{id, name, was, now, was_short, short, better, crossed: null or "now passes" or "now fails"}], results: [{label, was, now}]}` against the parent: only what moved. `root`, `label`, `changes` as in Info.
- `nearest` (a sentence): only on a clamp whose sizes the generator refused because no frame passes. The view is then `failed`, not `refused`: it is the nearest frame (the held one, when both sizes are held), run through the same checks in `<run>/nearest/`, with its parts, charts, stress map, cause and fixes. `context_note` starts with the same sentence. No solid, drawing or cutting file is made for it.
- A view that failed lists no file to make (`group` "cut", "send" or "buy"); its drawings stay, under "more", and `failure.nothing_to_cut` says so.
- `failure`: `reason` is a sentence. When a check failed: `cause` `{key, label, value, unit, text}` or null, the held size behind it. When refused: `clash` `[{key, label, value_text, assumed}]`, most important first (the first two are the ones to point at), `chart` (id of the chart that shows it, or null), `detail` (the engine's own words). A fix has `key`, the input it moves, and `says`, how far it was checked. `GET .../fixes` also has `title` ("These should fix it" until every one was run in full), and `others`, the inputs that were tried and don't help. A number that would have to more than halve or double is not offered; `note` says what it would have taken.
- Info: `version` (1 for the first of a family, null for a run of the fix search), `from_version` (its parent's), `thumb`, `weight` `{value, unit}` or null, `fixed` ("frame width fixed at 14 mm", or ""; tells two parts asked for in the same words apart). A run that repeats another of its family exactly is folded into it and not counted as a version. `root` (first run of the family), `label` ("Opening 80 → 100 mm", "First version"), `changes` `[{key, label, from, to, text}]`, `summary` ("opening 80 mm, throat 60 mm, clamp force 2000 N"). `about` ("about 19 s", or "") comes with the answer to `POST /api/runs` and with the view of a live run.
- Garments: `show_unit` ("cm", "in" or "mm") on inputs and dims whose `unit` is mm: what the person typed, else cm. Values stay mm.
- File: `part` ("Frame", "Proof"), `label` ("DXF cutting file", "STEP solid", "SVG drawing": the format first), `about` (one sentence), `save_as`. Already in the order to show, grouped by `group`, then part (`handover.py`). `group` is what the file is for: `cut` (goes to a laser, waterjet or knife), `send` (STEP solids, out/assembly.step with every made part named and in place, drawing PDFs), `print` (a pattern; `sheets` counts its A4 pages), `buy` (the shopping list), `proof` (the check report), `more` (the same again in other formats). export.zip has one folder for each. The check report (`report.html`) is written anew each time it is asked for, from the checks as the window words them; garments have one too.
- View `caveat` (a sentence, or absent): the one thing the checks leave out that matters most, shown right under the verdict. The generator's own wins over the one in words.py. A dim may have `text` ("M6", "Tr10×2"), shown in place of its number.
- Chart: `short` (one or two words, for a picker), `range` `{x, y}`, `limit.met` (true, false or null: red only when false), and `at` `{x, y, align, side}` on the point, the limit and every series: where its label sits clear of lines and of the other labels, for a plot of about 700 by 360 drawn to `range`. A series also has `end` `{x, y, label_y}`: where its line stops, and the height for its name in a right-hand margin, a line of type apart from the others. Use that where there is room for a margin; it never leaves a name floating. A jack refused for want of a motor has the chart `motor`.
- Units: every input, dim, held size, check text, chart and load is in the unit the person typed, with `show_unit` beside the value; values stay in the engine's `unit`. app.json keeps `units` `{key: unit}`, given to `POST /api/runs` and inherited from the parent. A number with no input takes the unit all inputs of its kind agree on (units.py). Parse answers with `units` too.
- Checks come in one order, the report's as well (`words.rank`): failures, then `group` "limit" (strength and function, closest to its limit first), "rule" (a rule of thumb: show it under its own name; its `short` is "met exactly" or "1.72× the rule"), "asked", "yes". `closest` is only ever the first "limit".
- Check `levers` `[{key, way: 1|-1|0}]`: the inputs that move its number, strongest first; `way` is the direction that gives more room, 0 is another choice. `inputs` is in the same order. Measured, not guessed: tests/test_app_levers.py.
- Check `scale_text`: the one sum behind a bar, "2.23 of the 2 asked for = 1.11×". Failure `cause.keys`: every size held that is behind it.
- View `asides` and parse `unused` [sentence]: what was asked for and not used (a material this part can't have, a colour). Say them beside the verdict.
- An edit may answer with `offers` `[{text, set}]` instead of guessing ("20% lighter"). None of them lowers a safety margin.
- Info `plan` `[{name, share}]`: how far along each step is, for the progress bar.
- Parse: when `refused`, `can` `[{verb, title, example}]`, nearest first. In an edit, `set` is the change (null lets go of a held size), `job` the whole new job to start with `parent`, `understood` a sentence, `unread` every number and word nothing here read, `unread_say` that as a sentence (say it), `missing[i].min` and `.max` when a number was out of range. A comparison without a number ("a bit stronger", "wider") moves its input by a stated amount and is listed in `assumed`. "Stronger" moves the safety margin of a part that has one. "Lighter" never lowers it: it lets go of sizes the person fixed, or is `refused` with what would make the part lighter. `refused` is also the reason when nothing in the text changes the part.

### Made parts (`make`)
Verb `make` (`phlasma cad make`, out/make.json) is any part out of one piece that is none of the ten kinds: make_spec.py is its words and values, make_view.py its View. parse.py gives the ten kinds the first say and asks phlasma/request about the rest.
- Job: `{text, spec, facts?, <key>: value, hold_<size>?: [v, v]}`. `spec` is what the words were read into and is never read again: every edit is a key beside it, put into the spec by `make_spec.resolve`. Catalog `free: true` and no `inputs`; the live ones come with the parse answer (`inputs`) and with every View and Info.
- `inputs[0].sentence` `{main, tail}`: the request in words, `{key}` where a value goes. The window adds a value that no clause has. `POST /api/parse {verb: "make", key, text, input}` needs the `input` itself, because there is no fixed list.
- `hold_<size>`: a size the search chose, held by the person (a dim's `pin`).
- `notes` `[{id: "assumed"|"unmeasured"|"warnings", title, items}]`: what was taken for granted, what nothing measured and what to look out for. `low: true`: look from below first, because the part hides its own screws from above.
- Files of several formats are one check. A round part has one check for its diameter. `sims` has one stress picture when the part carries a load: the field of the final judge itself (request/run.py keeps it when `PHLASMA_STRESS_DIR` is set), so `compare` is null.
- A failed run shows the closest design, with no files to make it from, and `fixes` are the single changes its own search saw pass. A smaller safety margin is never offered.
- The run gives the search 1.5 times the command's clock (`patience`) because a person can watch and stop it. No limit changes.
- Outside reader (reader.py, off): `PHLASMA_READER` names a local command. Parse then says `can_read: true` beside a refusal, and `POST /api/parse {text, reader: true}` asks it, once for the spec and once for the facts, which never see the spec. `reader` (a sentence) stands in the answer and in the View when it was used.

Input: `hint` (one sentence on a shop word, when it needs one) and `zero_say` (what to write instead of 0 inside a sentence: "no opposing force").

### The picture (js/view3d, stage.js)
- The part is framed in the free part of the window (`viewer.cover()` says what the words take) from every side: turning, zooming, a new size or a resize never moves it under text, and nothing is drawn there. Sliding stops before the part is lost. Sizes step back while it turns and are set out afresh when it stands still; a size seen end on, or behind the cloth, is left out.
- `fit(points, view, glide, {keep: true})` reframes from the side it is looked at now. `trying()` lets several framings be measured before one is shown.
- Stress is painted on the solved values, laid onto the part's own smooth mesh. One scale on every part, up to the limit: steel, pale, then warm near it, red past it. Nothing switches to a part's own range by itself. The point named `max_mpa` is marked: `peak_at` when the run gives it.
- A chart whose marked point is over 8 times its limit is drawn as plain bars ("46× what it needs").
- `stage.wait()` shows a faint shape of the same kind until the first real one, and says so. A part's small picture is saved when it finishes.

## Look (binding)
Black ground (`#000`). Real materials under neutral light, no green or other tint on parts. Fonts served from `/fonts`: Space Grotesk (display), DM Sans (text), IBM Plex Mono (figures). Text is HTML over the canvas, never drawn in the render. No debug readouts: no raw keys, ids, hashes, JSON, fps, axis gizmo clutter or log lines on screen; the sealed record's digest is behind a disclosure. Plain English, sentence case. Everything is vendored: the page works with the network unplugged.

## Runs on disk (binding for anything that makes runs)
`runs.new_run()` makes the folder and holds its `lock` for this process; `runs.release()` (or the process ending) lets go. A run that says `queued` or `running` and is held by nobody has stopped, and every reader shows it so. `Pool` and `agent.run` do this for you. Nothing deletes a run.

## Agents
`phlasma mcp` without `out`, and the CLI without `--out`, make their runs here (`origin: "agent"`) and return `run_id`. Tools for the window: `app_runs {limit, status}`, `app_view {id, full}`, `app_edit {id, set, request}` (the same as a person's edit: a new run with `parent`; `null` puts an input back to its default), `app_open {id, show}`. A run's address in the window is `/#/runs/ID`.

## Icon
`/icon/phlasma.svg` and `.png`, `/favicon.ico`.
