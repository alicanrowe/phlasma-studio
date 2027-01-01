# phlasma/request: contract between the stages

`phlasma cad make job.json` with `{"text": "..."}` or `{"spec": {...}}`:

    text -> parse -> spec -> validate -> candidates (feature trees) -> judge -> optimize -> final judge -> files + sealed record

Only the parse step may ever involve an LLM, and never from library code: an outside LLM may hand in a `spec`, which goes through the
same validator and the same grounding check as the built-in parser's output. Everything after the spec is deterministic.
A request that cannot be met ends as `refused` or `failed` with the reason. It never returns a part that misses a row, never silently
drops a stated requirement, and never invents a number: anything not in the request is listed in `assumed`.
Everything is labelled "simulation only, nothing built".

Units: mm, N, N mm, MPa, g, degrees. Axes: Z up, gravity -Z. Right-handed.

## 1. Spec (`schema.py`)

    {"schema": "phlasma.request/1",
     "name": "shelf-bracket", "text": "<the request verbatim>",
     "material": "6061_T6" | null,             key of the material table
     "process": "cnc" | "laser" | "sheet" | "fdm" | null,
     "interfaces": [Interface, ...],
     "loads": [{"on": "<interface id>", "force_n": [Fx,Fy,Fz]} |
               {"on": id, "moment_nmm": [Mx,My,Mz]} |
               {"on": id, "pressure_mpa": p}],  each load may carry "case": "<name>" (default "main"); loads in one case act together
     "size_mm": {"x": {"eq": 100} | {"max": 120} | {"min": 80} , "y":..., "z":...},   overall bounding box, all optional
     "features": [Feature, ...],               stated shape details that are not interfaces
     "limits": {"max_deflection_mm", "min_safety_factor", "max_mass_g", "min_wall_mm"},   all optional
     "stated_dims": [{"what": "wall_thickness"|"fillet_r"|"plate_thickness"|"arm_length"|..., "value": 6, "of": id|null}],
     "keepouts": [{"min":[x,y,z], "max":[x,y,z], "why": ""}],
     "assumed": [{"key", "value", "why"}],
     "missing": [{"key", "question"}],          non-empty => the run is refused with the questions
     "unsupported": ["phrase we understood but cannot do", ...]}    non-empty => refused, naming the phrase

Interface: `{"id", "role": "fixed"|"load"|"mate"|"free", "kind", "normal": "+x|-x|+y|-y|+z|-z", "at": [x|null, y|null, z|null], ...}`
`normal` points OUT of the part toward what it touches. `at` is the centre of the interface on its contact face; a null component
means the request does not say, and the generator may choose it (and must record it in `assumed`).
Put the first fixed interface at [0,0,0].

| kind | extra keys |
|---|---|
| bolt_pattern | `screw`: "M5" or null, `hole`: "clearance"\|"tapped"\|"plain", `d_mm` (plain only, else null), `count`, `layout`: "single"\|"line"\|"rect"\|"circle"\|"points", `dx`, `dy` (spacing along the face's u and v), `bcd_mm`, `points` [[u,v]...], `countersunk`/`counterbored` bool |
| bore | round through hole that holds or passes a shaft, pipe, pin or bearing: `d_mm`, `fit`: "H7"\|"clearance"\|"press"\|"plain", `min_length_mm`. `normal` is the bore axis |
| boss | male cylinder (peg, spigot): `d_mm`, `length_mm` |
| pad | flat rectangular or round face: `w_mm`, `h_mm` or `d_mm` (null = free) |
| slot | through slot: `w_mm` (width), `l_mm` (overall length), `along`: "u"\|"v" |
| cavity | open-topped pocket/enclosure interior: `w_mm`, `l_mm`, `depth_mm`; `normal` is the open side |

Face axes (u, v) by normal: ±x → (y, z); ±y → (x, z); ±z → (x, y).

Feature: `{"kind": "fillet"|"chamfer"|"rib"|"cutout"|"corner_radius", "value_mm": .., "of": id|null}`

Validation (`schema.validate(spec) -> spec`) raises `BadJob` with one plain sentence naming the key. `schema.ground(spec, text)` checks
that every number in the spec is either in the text (after unit conversion and arithmetic listed in `derived`) or in `assumed`; an
ungrounded number is an error, and a number in the text that no key uses is reported in `unused_numbers` and refuses the run.

## 2. Parse (`parse.py`)

    parse(text) -> {"verb": "make"|<existing generator verb>, "module": "cad", "job": {...}, "assumed": [...], "missing": [...], "refused": null|str}

For "make", `job = {"spec": spec}`. Requests an existing generator covers (GRIDS in cad/generator_contract.py) route to that verb.

## 3. Candidates (`synth/`)

`synth.candidates(spec) -> [Candidate]` (may be empty: then `synth.why_none(spec) -> str`). Each family is a module in `synth/` with
`match(spec) -> str | None` (None = can do it, else the reason it cannot) and `make(spec) -> [Candidate]`. Plain JSON, picklable:

    {"id": "angle_gusset", "family": "angle", "why": "...",
     "design": {"params": {...}, "features": [...]},      job for cad/features.py; a param may be a string expression of earlier params
     "free": {"t": [3, 20], "n_ribs": {"low": 0, "high": 2, "int": true}},   optimize2 "free" format
     "interfaces": {iid: {"normal": "-x", "at": [expr, expr, expr], ...resolved copy of the interface, nulls filled}},
     "walls": ["t", "t2"],                                 names of params that are wall thicknesses
     "flat": {"normal": "z", "thickness": "t"} | null,     set when the part is a flat profile (DXF and laser possible)
     "assumed": [...]}

All placement expressions are evaluated with `cad.design._num` over the params. The built part must realise every interface exactly.

## 4. Judge (`judge.py`)

`judge.judge(spec, cand, params, level="coarse"|"final") -> {"rows": [Row], "mass_g", "solid", "objectives", "detail"}`

Row: `{"name", "value", "limit", "op": "<="|">=", "unit", "ok", "margin", "required": 1.0, "source": "stated"|"assumed"|"rule", "method", "assumes", "plain"}`
`margin` is value/limit for ">=" and limit/value for "<=", so `optimize2.rows_to_constraints` works on the rows.

Rows at least: one valid body; every interface measured back from the solid (hole diameter, position, count, pattern; bore; boss; pad; slot; cavity);
overall size; stated dims; keep-outs; minimum wall and hole edge distance for the process; FEA safety factor and deflection per load case; mass;
make-ability for the process. At `final`, also mesh convergence and measurement from the re-opened STEP file, not from the in-memory solid.

## 5. Run (`run.py`)

`make(job, out, log, **opts)`: optimize2 over each candidate's `free` (objective mass), final judge of the best of each, lightest passing one wins, and
writes `make.json`: `{"status": "verified"|"refused"|"failed", "reason", "label", "files": {step, stl, glb, dxf, drawing_svg, drawing_dxf, record, report},
"requirements": [{"key","value","unit","limit","editable","source"}], "rows": [Row], "candidates": [summary of each tried, with why it lost], "assumed", "parse"}`.
"refused" = the request was not accepted (missing, unsupported, contradictory, no family). "failed" = nothing in the search met every row; `reason` names
the blocking row, the best value reached and the limit.

## 6. Round 2: two outside readings, and parts described by their shape

The first blind run (60 unseen requests, built-in parser only) made 0 of 45 parts: every one was refused at the parse. No fixed grammar covers how people write, so an
outside LLM does the reading, and the judge holds its reading to account. The LLM still judges nothing. It transcribes; code measures.

Job: `{"text": ..., "spec": {...}, "facts": {...}}`. `spec` and `facts` come from two SEPARATE readings (`llm_spec.prompt_spec(text)`, `llm_spec.prompt_facts(text)`), and the
facts reading never sees the spec. A part is verified only if it meets its spec AND every fact; a disagreement between the readings is a failure that names both.
With only `text`, the built-in parser is used as before.

**Described solids.** A spec may carry, besides or instead of interfaces:

    "dims": {"od": {"value": 30, "quote": "30mm OD"},                     stated: must be grounded in the text
             "t":  {"free": [3, 12], "why": "thickness not given"},        the optimizer chooses it
             "r":  {"value": 2, "why": "inside corner radius not given"},  assumed: goes to `assumed`
             "x1": {"expr": "od/2 - t"}},                                  derived
    "solid": [{"id": "body", "type": <feature tree type>, ..., "quote": "words of the request this element comes from" | "why": "needed because ..."}, ...]

`solid` uses the feature tree types of cad/features.py with fields that are numbers or expressions over `dims`. Interface `at` and sizes may use the same expressions.
Additional feature types: `dir` [x,y,z] instead of `axis` on cylinder and hole_at (holes at an angle); {"type":"regular_prism","n","across_flats","at","axis","length","mode"} (hex);
{"type":"gear","at","axis","module","teeth","face","mode"} (involute, from cad/gear_profile.py); {"type":"prism", "round": r} rounds every profile corner; `"thread": "M5"` on hole_at = tapping-drill hole
with a thread callout (modelled plain, called out on the drawing); `thread` may also be an inch or pipe thread with a sourced tapping-drill table.
Family `synth/described.py` turns this into a candidate. Where both a described solid and interface families apply, they compete.

**Interface kind `region`**: `{"kind": "region", "min": [x,y,z], "max": [x,y,z], "restraint": "clamped"|"supported"}`: the surface inside that box, for supports and loads on described solids.
"supported" holds only the direction of `normal` (plus the minimum needed to stop rigid motion).

**Facts** (`{"schema": "phlasma.facts/1", "facts": [Fact], "contradictions": [..], "vague": [..], "not_one_part": null|str}`), all orientation-free, each with its `quote`:

| fact | keys |
|---|---|
| size | `mm` (an overall extent of the part along some axis) or `mm_min`/`mm_max`; `which`: "length"\|"width"\|"height"\|"thickness"\|"diameter"\|"any" |
| thickness | `mm` or range (wall or plate thickness) |
| holes | `count` or `count_min`, `d_mm` or `d_min`/`d_max` or `screw`; `through`: bool\|null; `thread`: str\|null; `depth_mm` |
| spacing | `mm`, `d_mm` or `screw` of the holes, `pattern`: "pair"\|"row"\|"rect"\|"circle", `dx`,`dy`,`bcd_mm` |
| bore | `d_mm`, `depth_mm`\|null |
| outer_d | `d_mm`, `length_mm`\|null |
| slot | `count`, `w_mm`, `l_mm`\|null |
| pocket | `w_mm`,`l_mm` or `d_mm`, `depth_mm` |
| across_flats | `mm`, `n` |
| angle | `deg` between two faces, or a hole axis and a face |
| distance | `mm`, `from`, `to` (each "hole d=8"\|"edge"\|"face"\|"bore d=12"\|...) |
| load | `force_n` or `mass_kg` or `torque_nmm`, `arm_mm`\|null, `direction`: "down"\|"along"\|"across"\|"pull"\|"any" |
| limit | `deflection_mm` \| `mass_g` \| `safety_factor` |
| material, process | `name` |

Contradictory, vague or more-than-one-part readings refuse the run with the reading's own reason. When a run fails, `make.json` has `feedback`: a list of plain sentences meant for the reader's next try.
Retries: a reader may be given `feedback` and try again at most twice; the number of tries is recorded.
