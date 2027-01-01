# The app contract

`phlasma app` is a local server (standard library only) plus static files. The window never holds state the CLI or an agent can't reach: every action is a JSON job and a run folder.

## Routes
| Route | What |
|---|---|
| `GET /api/app` | `{app: "phlasma", version, instance, unavailable: [sentence]}`: who is answering, and what this install can't do (no CAD kernel, no stress maps) |
| `GET /api/catalog` | `[{verb, module, title, blurb, example, slow?, inputs: [Input]}]` |
| `POST /api/parse {text}` | `{verb, module, job, assumed: [{key, value, why}], missing: [{key, question}], refused: null or a reason}` |
| `POST /api/runs {verb, job, request?, stated?: [keys], why?: {key: reason}, parent?: id}` | starts a run, 201 with Info |
| `GET /api/runs` | `[Info]`, newest first. Agent runs (MCP, CLI) appear here too, `origin: "agent"` |
| `GET /api/runs/ID` | Info: `{id, module, verb, title, request, origin, created, parent, status, seconds, headline, error}`. `error`: a plain reason when a run ended with no View (stopped, worker died), else null |
| `GET /api/runs/ID/view` | View (below). While the run is live, or when it ended without one: Info plus `inputs`. A finished run whose view was never made gets it made now (status goes back to `running` until it is there) |
| `GET /api/runs/ID/events` | server-sent events: `state` (Info), `progress` `{stage, pct or null, detail}`, `frame` `{sim, i, of, url}`, `log` (raw line, not for people), `done` (Info). Each `log` has an `id`; a reconnect with `Last-Event-ID` gets the rest and nothing twice. Close the EventSource on `done` |
| `POST /api/runs/ID/cancel {}` | stop it: `{cancelled}`. 409 for a live run an agent started: only the agent can stop it |
| `GET /api/runs/ID/fixes` | `{state: "searching" or "done", fixes: [{text, set: {key: value}, result: "verified" or "buildable", run: id or null}]}`: single changes that were tried and cure a failed or refused run |
| `POST /api/preview {verb, job, base: id}` | fast rebuild with no checks: `{parts, dims}` or `{unsupported: true}` |
| `GET /api/runs/ID/files/PATH` | any file named in a View (`glb`, `path`, `url`); add `?download` to save it |
| `GET /api/runs/ID/export.zip`, `/job.json` | everything to make the part; the job that made it |

Errors are `{error: sentence}` with the HTTP status; 507 means the disk is full.

`status`: `queued running verified failed refused error cancelled done`. `refused` = the generator said no such part exists for these inputs. `failed` = a part was made and a check failed. `done` = finished, but has no checks.

## View
```
{id, title, module, verb, status, seconds, created, parent, origin, request, headline, note,
 inputs:  [{key, label, unit, type: "number"|"choice", default, min, max, step, choices?, required, value, source: "stated"|"assumed"|"set"|"default", why}],
 parts:   [{id, name, glb, material: {id, label, color: linear rgb, metalness, roughness}, bbox, pose: row-major 4x4, step, volume_mm3}],
 joints:  [{id, name, kind: "prismatic"|"revolute", parent, child, origin, axis, min, max, value}],   world frame; move the child by (value - home)
 dims:    [{id, label, value, unit, a, b, off, input: input key or null, pin?: job key, kind: "linear"|"diameter"|"angle"}],
 results: [{label, value, unit}],
 checks:  [{id, name, question, status: "pass"|"fail"|"open", value, limit, op, unit, margin, yes_no, method, source, assumes, inputs: [keys that move it]}],
 failure: null or {title, reason, checks: [ids], fixes: []},
 sims:    [Sim], files: [{name, label, path, size, group: "make"|"drawing"|"proof"}],
 pattern: null or {pieces: [{name, outline: [[x, y]], grain?: [[x, y], [x, y]], seam?: [[x, y]]}], unit: "mm"},
 record:  {status, digest, sealed_at, limits: [text]}, view_error}
```
Geometry is millimetres, Z up, right-handed. A dim with `input` edits that input. A dim with `pin` is a size the solver chose: editing it sends `{[pin]: [v, v]}` in the job, which holds it.

Sim, one of:
- `{id, kind: "stress", title, part, glb, max_mpa, yield_mpa, max_disp_mm, loads: [{at, vec, label}], fixed: [{at, label}], note}`. The GLB carries per-vertex `_VON_MISES` (MPa) and `_DISP` (mm, vec3), which three's GLTFLoader gives as `_von_mises` and `_disp`.
- `{id, kind: "chart", title, x: {label, unit, values}, series: [{label, values}], y: {label, unit}, limit?: {label, value}, point?: {x, y, label}}`
- `{id, kind: "drape", title, body_glb, glb (topology and final shape), frames: [url of raw little-endian float32 xyz in the GLB's vertex order, mm], dt}`

## Look (binding)
Black ground (`#000`). Real materials under neutral light, no green or other tint on parts. Fonts served from `/fonts`: Space Grotesk (display), DM Sans (text), IBM Plex Mono (figures). Text is HTML over the canvas, never drawn in the render. No debug readouts: no raw keys, ids, hashes, JSON, fps, axis gizmo clutter or log lines on screen; the sealed record's digest is behind a disclosure. Plain English, sentence case. Everything is vendored: the page works with the network unplugged.

## Runs on disk (binding for anything that makes runs)
`runs.new_run()` makes the folder and holds its `lock` for this process; `runs.release()` (or the process ending) lets go. A run that says `queued` or `running` and is held by nobody has stopped, and every reader shows it so. `Pool` and `agent.run` do this for you. Nothing deletes a run.

## Agents
`phlasma mcp` without `out`, and the CLI without `--out`, make their runs here (`origin: "agent"`) and return `run_id`. Tools for the window: `app_runs {limit, status}`, `app_view {id, full}`, `app_edit {id, set, request}` (the same as a person's edit: a new run with `parent`; `null` puts an input back to its default), `app_open {id, show}`. A run's address in the window is `/#/runs/ID`.

## Icon
`/icon/phlasma.svg` and `.png`, `/favicon.ico`.
