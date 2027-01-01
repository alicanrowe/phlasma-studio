# The app contract

`phlasma app` is a local server (standard library only) plus static files. The window never holds state the CLI or an agent can't reach: every action is a JSON job and a run folder.

## Routes
| Route | What |
|---|---|
| `GET /api/catalog` | `[{verb, module, title, blurb, example, slow?, inputs: [Input]}]` |
| `POST /api/parse {text}` | `{verb, module, job, assumed: [{key, value, why}], missing: [{key, question}], refused: null or a reason}` |
| `POST /api/runs {verb, job, request?, stated?: [keys], why?: {key: reason}, parent?: id}` | starts a run, 201 with Info |
| `GET /api/runs` | `[Info]`, newest first. Agent runs (MCP, CLI) appear here too, `origin: "agent"` |
| `GET /api/runs/ID` | Info: `{id, module, verb, title, request, origin, created, parent, status, seconds, headline}` |
| `GET /api/runs/ID/view` | View (below). While the run is live: Info plus `inputs` |
| `GET /api/runs/ID/events` | server-sent events: `state` (Info), `progress` `{stage, pct or null, detail}`, `frame` `{sim, i, of, url}` (after one `drape_start`, see Live drape), `log` (raw line, not for people), `done` (Info) |
| `POST /api/runs/ID/cancel {}` | stop it |
| `GET /api/runs/ID/fixes` | `{state: "searching" or "done", fixes: [{text, set: {key: value}, result: "verified" or "buildable", run: id or null}]}`: single changes that were tried and cure a failed or refused run |
| `POST /api/preview {verb, job, base: id}` | fast rebuild with no checks: `{parts, dims}` or `{unsupported: true}` |
| `GET /api/runs/ID/files/PATH` | any file named in a View (`glb`, `path`, `url`); add `?download` to save it |
| `GET /api/runs/ID/export.zip`, `/job.json` | everything to make the part; the job that made it |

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
 pattern: null or {pieces: [{name, outline: [[x, y]], grain?: [[x, y], [x, y]], seam?: [[x, y]], size?: [w, h]}], unit: "mm"},
 record:  {status, digest, sealed_at, limits: [text]}, view_error}
```
Geometry is millimetres, Z up, right-handed. A dim with `input` edits that input. A dim with `pin` is a size the solver chose: editing it sends `{[pin]: [v, v]}` in the job, which holds it.

Sim, one of:
- `{id, kind: "stress", title, part, glb, max_mpa, yield_mpa, max_disp_mm, loads: [{at, vec, label}], fixed: [{at, label}], note}`. The GLB carries per-vertex `_VON_MISES` (MPa) and `_DISP` (mm, vec3), which three's GLTFLoader gives as `_von_mises` and `_disp`.
- `{id, kind: "chart", title, x: {label, unit, values}, series: [{label, values}], y: {label, unit}, limit?: {label, value}, point?: {x, y, label}}`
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
