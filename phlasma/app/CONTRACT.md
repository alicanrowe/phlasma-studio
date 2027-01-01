# The app contract

`phlasma app` is a local server (standard library only) plus static files. The window never holds state the CLI or an agent can't reach: every action is a JSON job and a run folder.

## Routes
| Route | What |
|---|---|
| `GET /api/app` | `{app: "phlasma", version, instance, unavailable: [sentence]}`: who is answering, and what this install can't do (no CAD kernel, no stress maps) |
| `GET /api/catalog` | `[{verb, module, title, blurb, example, slow?, inputs: [Input]}]` |
| `POST /api/parse {text}` | `{verb, module, job, assumed: [{key, value, why}], missing: [{key, question}], unread: [text], refused: null or a reason}`. A key can be in both `job` and `assumed`: `job` holds the value, `assumed` says how it was read. `unread` are numbers in the text that no input took |
| `POST /api/runs {verb, job, request?, stated?: [keys], why?: {key: reason}, parent?: id}` | starts a run, 201 with Info |
| `GET /api/runs` | `[Info]`, newest first. Agent runs (MCP, CLI) appear here too, `origin: "agent"` |
| `GET /api/runs/ID` | Info: `{id, module, verb, title, request, origin, created, parent, status, seconds, headline, error}`. `error`: a plain reason when a run ended with no View (stopped, worker died), else null |
| `GET /api/runs/ID/view` | View (below). While the run is live, or when it ended without one: Info plus `inputs`. A finished run whose view was never made gets it made now (status goes back to `running` until it is there) |
| `GET /api/runs/ID/events` | server-sent events: `state` (Info), `progress` (below), `frame` `{sim, i, of, url}` (after one `drape_start`, see Live drape), `log` (raw line, not for people), `done` (Info) as soon as the verdict is in, then `sim` (Sim) for each stress simulation as it lands, then `end` `{}`. Leaving at `done` is fine; stay to `end` to get the simulations without a reload. Each `log` has an `id`; a reconnect with `Last-Event-ID` gets the rest and nothing twice. Close the EventSource on `end` |
| `POST /api/runs/ID/cancel {}` | stop it: `{cancelled}`. 409 for a live run an agent started: only the agent can stop it |
| `GET /api/runs/ID/fixes` | `{state: "searching" or "done", fixes: [{text, set: {key: value or null}, result: "verified" or "buildable", run: id or null, change}], tried?, note?}`: single changes that were really run and cure a failed or refused run, smallest `change` first. The first call starts the search; ask again every second or so until `done`. Fixes appear as they are found and turn from buildable to verified |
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
 parts:   [{id, name, glb, material: {id, label, color: linear rgb, metalness, roughness}, bbox, pose: row-major 4x4, step, volume_mm3, context?: true}],
 joints:  [{id, name, kind: "prismatic"|"revolute", parent: id or null, child, origin, axis, min, max, value, ratio_of?: {joint, ratio}, blend?: {part, glb}}],   world frame; move the child by (value - home)
 dims:    [{id, label, value, unit, a, b, off, input: input key or null, pin?: job key, step?, at_least?: true, kind: "linear"|"diameter"|"angle"}],
 results: [{label, value, unit}],
 checks:  [{id, name, question, status: "pass"|"fail"|"open", value, limit, op, unit, margin, yes_no, method, source, assumes, inputs: [keys that move it]}],
 failure: null or {title, reason, checks: [ids], fixes: []},
 sims:    [Sim], files: [{name, label, path, size, group: "make"|"drawing"|"proof"}],
 pattern: null or {pieces: [{name, outline: [[x, y]], grain?: [[x, y], [x, y]], seam?: [[x, y]], size?: [w, h]}], unit: "mm"},
 record:  {status, digest, sealed_at, limits: [text], skipped: [name]}, view_error}
```
Geometry is millimetres, Z up, right-handed. A dim with `input` edits that input. A dim with `pin` is a size the solver chose: editing it sends `{[pin]: [v, v]}` in the job, which holds it.

Optional keys:
- Input `zero`: the words to show instead of 0 ("none", "not set"). An input's `default` is what the generator uses when the job leaves it out.
- Part `context: true`: drawn to show where the rest sits, not something this run designed or checked. Draw it see-through. Several parts may share one `glb`, each with its own pose. `step` is null for a part that is bought or only sized.
- Part `shown: "context"`: bought or fitting hardware drawn so the thing can be recognised (a handle, rails, motors' ends, hubs, flanges). Draw it solid, in its real material. It isn't in the sealed record: the View's `context_note` says so in one sentence, and the window prints it once.
- Part `finish`: "plate" (sheet stock, brushed along `grain`), "ground", "turned", "blackoxide", "zinc", "bronze", "cast", "painted", "rubber". `grain` is a direction in the part's own frame. `thread` `{d, pitch, length}`: the thread in the mesh is real geometry; the part's own file is a plain rod.
- View `section: {label, on}` with part `section_glb`: the part with its front half (the side facing -Y) cut away. With the section on, draw it in place of `glb`, solid, also for a `context: true` part. Parts without one stay whole, as shafts and keys do on a section drawing. `on` is how it starts.
- Check `place: {part, at}`: the spot the check is about, world mm at the home pose.
- Joint `parent: null`: it turns or slides against the fixed world. `ratio_of`: no slider of its own; its value is `ratio` times the named joint's (degrees for revolute, mm for prismatic). `blend`: don't move the part, bend it: `blend.glb` is the same mesh (same vertex order) at `max`, and the shape between is linear from `min` to `max`.
- Dim `step`: the smallest change the generator keeps. `at_least: true`: the input is a floor, so a smaller value may not make the part smaller.
- Record `skipped`: checks that ran but had nothing to look at in this part, left out of `checks`. Say so near the seal.

Preview: one helper process keeps the CAD kernel loaded and is started when a finished run is opened. The sizes the solver chose in the base run are held unless the job pins them, so the run that follows may choose others, or refuse. Nothing in a preview has been checked: say so, and never show the base run's verdict beside it. Its meshes are in `<run>/preview/`, the last three are kept.

Sim, one of:
- `{id, kind: "stress", title, part, state: "running"|"done"|"failed", glb, max_mpa, yield_mpa, max_disp_mm, loads: [{at, vec, label, kind?: "pressure"|"torque"}], fixed: [{at, label}], note, compare: {label, unit, simulated, formula, ratio}, peak_mpa?, peak_at?, disp_limit_mm?, allowed_mpa?, held_at_bolts_mpa?, compare_disp?, elements, seconds}`. `running` and `failed` have only id, kind, title, part, state (and a note when failed): view.json is written with `running`, and each is replaced when it lands. The GLB carries per-vertex `_VON_MISES` (MPa) and `_DISP` (mm, vec3), which three's GLTFLoader gives as `_von_mises` and `_disp`. The GLB, `at` and `vec` are in the part's own frame: apply the part's pose. Colour from 0 to `max_mpa` and clamp above it: where a part has perfectly sharp inside corners, `peak_mpa` at `peak_at` is higher but has no true value. `vec` is N, N m for a torque, a bare direction for a pressure. `compare` sets the simulation beside the record's own hand calculation.
- `{id, kind: "chart", title, x: {label, unit, values}, series: [{label, values}], y: {label, unit}, limit: null or {label, value, good: "above"|"below"|"near"}, point: null or {x, y, label}, note}`. A null value is a gap. `good` is the side of the limit that passes. `state` is absent: charts are ready with the verdict.
- `{id, kind: "drape", title, body_glb, glb (topology and final shape), frames: [url of raw little-endian float32 xyz in the GLB's vertex order, mm], dt}`

### Garments (`vest`, `skirt`)
- Live drape: one `drape_start` `{sim: "drape", body, glb, of}` as soon as the pieces stand round the body: `body` is the body's GLB (it never moves), `glb` the cloth's outer surface with its pieces still apart. Then `frame` `{sim, i, of, url}` about 45 to 90 times (a slow hanging cloth runs on until it is still, so `of` can grow; use the latest): raw little-endian float32 xyz, mm, in `glb`'s vertex order. Write it into the position attribute and recompute normals. All urls are under `/api/runs/ID/files/`. `progress` events give the stage in plain words and a percentage.
- A part with `"context": true` is there to be looked past (the body): not listed as something to make, not in the export, drawn quietly.
- `material` may also have `double_sided: true`, and `normal_map` (url) with `tile_mm`: the GLB's UVs are the flat pattern in mm, so set the texture's repeat to `1 / tile_mm`, wrapping both ways.
- A dim may have `kind: "girth"`: `path` is the line the tape takes on the draped cloth (world mm) and `value` the body's measurement. `a` and `b` are its outermost points, for a plain label. Other dims may carry a `path` too, the same length followed along the cloth.
- `pattern.pieces[i]`: `outline` is the cut line, `seam` the stitch line (a dart is part of the stitch line only), `grain` the grain arrow, `size` its width and height.
- A drape sim has `material` (the cloth) so a replay looks like the result. Its `glb` holds the final shape, its `frames` the way there.
- `parent` matters: an edited garment whose pieces have the same cut starts from its parent's drape and is done in about half the time.

## Look (binding)
Black ground (`#000`). Real materials under neutral light, no green or other tint on parts. Fonts served from `/fonts`: Space Grotesk (display), DM Sans (text), IBM Plex Mono (figures). Text is HTML over the canvas, never drawn in the render. No debug readouts: no raw keys, ids, hashes, JSON, fps, axis gizmo clutter or log lines on screen; the sealed record's digest is behind a disclosure. Plain English, sentence case. Everything is vendored: the page works with the network unplugged.

## Runs on disk (binding for anything that makes runs)
`runs.new_run()` makes the folder and holds its `lock` for this process; `runs.release()` (or the process ending) lets go. A run that says `queued` or `running` and is held by nobody has stopped, and every reader shows it so. `Pool` and `agent.run` do this for you. Nothing deletes a run.

## Agents
`phlasma mcp` without `out`, and the CLI without `--out`, make their runs here (`origin: "agent"`) and return `run_id`. Tools for the window: `app_runs {limit, status}`, `app_view {id, full}`, `app_edit {id, set, request}` (the same as a person's edit: a new run with `parent`; `null` puts an input back to its default), `app_open {id, show}`. A run's address in the window is `/#/runs/ID`.

## Icon
`/icon/phlasma.svg` and `.png`, `/favicon.ico`.
