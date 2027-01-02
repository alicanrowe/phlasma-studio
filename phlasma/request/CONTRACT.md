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
     "grain": "x"|"y"|"z",                     solid wood only: the axis its grain runs along. timber.py fills it in when it is not said
     "assumed": [{"key", "value", "why"}],
     "missing": [{"key", "question"}],          non-empty => the run is refused with the questions
     "unsupported": ["phrase we understood but cannot do", ...]}    non-empty => refused, naming the phrase

Interface: `{"id", "role": "fixed"|"load"|"mate"|"free", "kind", "normal": "+x|-x|+y|-y|+z|-z", "at": [x|null, y|null, z|null], ...}`
`normal` points OUT of the part toward what it touches. `at` is the centre of the interface on its contact face; a null component
means the request does not say, and the generator may choose it (and must record it in `assumed`).
Put the first fixed interface at [0,0,0].

| kind | extra keys |
|---|---|
| bolt_pattern | `screw`: "M5" or null, `hole`: "clearance"\|"tapped"\|"plain", `d_mm` (plain only, else null), `count`, `layout`: "single"\|"line"\|"rect"\|"circle"\|"points", `dx`, `dy` (spacing along the face's u and v), `bcd_mm`, `points` [[u,v]...], `countersunk`/`counterbored` bool, `wood_screw`: "#10"\|"5 mm"... (the names in timber.py; `hole` is then "plain", `screw` null and `d_mm` the shank) |
| bore | round through hole that holds or passes a shaft, pipe, pin or bearing: `d_mm`, `fit`: "H7"\|"clearance"\|"press"\|"plain", `min_length_mm`. `normal` is the bore axis |
| boss | male cylinder (peg, spigot): `d_mm`, `length_mm` |
| pad | flat rectangular or round face: `w_mm`, `h_mm` or `d_mm` (null = free) |
| slot | through slot: `w_mm` (width), `l_mm` (overall length), `along`: "u"\|"v", or degrees from u towards v |
| cavity | open-topped pocket/enclosure interior: `w_mm`, `l_mm`, `depth_mm`; `normal` is the open side |

`backed`, on a fixed `bolt_pattern` or `pad`: true (the face lies flat on a wall, floor, bench or machine face), false (it stands on bolts, posts or rails, or spans a gap) or null (the request does not say, the default).
The judge lets the surface behind the face carry load only when it is true. It comes from the words alone: `schema.backed(text)` for the built-in parser; an outside reader's true is set back to null, and listed in `assumed`,
when the words name no surface or speak of standing on something. On other roles and kinds it is ignored.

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

Up to four designs are judged at once, each in a worker process of its own (`$PHLASMA_MAKE_JOBS` sets the number). Designs the search will probably ask for are sent ahead; results are read in the order of the
search, so the number of workers changes the time and not the part. Each topology is searched by a straight-line fit of its margins and mass (`Topology.model`), then a pattern search on the grid. The final judge and
its limits are untouched. `opts["start"]` `[{candidate, params}]` are designs an earlier run found good: they are judged first and like any other, so a change that run offered holds when it is chosen. `opts["show"](log, spec, cand, params, mass_g, passes)` is called with each new best design, for a picture of it. Equations are solved by `chol.py`, with SuperLU behind it.

`make(job, out, log, **opts)`: optimize2 over each candidate's `free` (objective mass), final judge of the best of each, lightest passing one wins, and
writes `make.json`: `{"status": "verified"|"refused"|"failed", "reason", "label", "files": {step, stl, glb, dxf, drawing_svg, drawing_dxf, record, report},
"requirements": [{"key","value","unit","limit","editable","source"}], "rows": [Row], "candidates": [summary of each tried, with why it lost], "assumed", "parse"}`.
"refused" = the request was not accepted (missing, unsupported, contradictory, no family). "failed" = nothing in the search met every row; `reason` names
the blocking row, the best value reached and the limit.

Sizes are searched in whole mm (half where a range is short), so what is judged is what is drawn: nothing is rounded afterwards. A candidate may also have `lean` `{free name: where it stays}` (the other free sizes then move
together, up a ladder, until the design holds) and `effort` (how much dearer than a plain shape it is to machine; designs are compared by mass x effort). With `opts["start"]` the first listed candidate is searched alone,
from its own sizes, and the others only when it does not hold or its mass moves by more than `NEAR`; `candidates` says so. `make.json` also has `process`, `material`, `flat` (true when one outline cut through a plate makes the part; `files.dxf` is that outline), `threads` (`[{"thread", "d", "count", "depth"}]`, `d` the drill size the hole is modelled at, `depth` null when through or unknown), `outside: true` on a thread cut on a round, which is plain in the model and named in `warnings`, `howto` (only with `phlasma --set howto=true cad make`: what `phlasma/cad/howto.py` says about making the part; it never changes the status) and `stock` (`{"form": "plate"|"block", "size_mm", "text"}`, null for a printed or bent
part) and, with `opts["watch"]`, `roomier` (`{"params", "set", "mass_g", "room"}` or null): the lightest design of the winning shape with about `ROOM` times what the load needs, by the quick mesh. It is an offer, not a verdict.
**The request's own words** (`words.py`, pure text, no model): both readings can miss the same word, so a third look goes straight from the text to the finished part. It stops a part made of another grade, temper, filling or thread pitch than the words name (rows `the request's own words: material` and `: threads`), and `make.json` gets
`asked`: `[{"kind", "words", "says", "at", "state": "met"|"drawing"|"open", "how"}]`, every wish a shape cannot show (finish, colour, heat treatment, fit, tolerance, thread, quantity, left and right, marking, use, other work). "drawing": written on the drawing in the request's words, neither modelled nor checked. "open": not done. What is not "met" is in `warnings` too;
`clearances`: `[{"screw", "d_mm", "count", "room_mm", "class", "rank", "standard", "say"}]`, the room each plain screw hole has and the class of ISO 273 or ASME B18.2.8 that is; `quantity`: how many the words ask for (one is modelled); `unread`: stretches of the request no quote of either reading covers. Numbers inside a tolerance, a finish, a hardness, a temperature or a quantity need no place in the spec.

`make.json` also has `stock` (`{"form", "text"}`: the first row of `buy.json`, so that one size is said everywhere), `pull` (`{"each_n", "total_n", "screws", "hardest", "arm_mm", "moment_nmm", "by": "leverage" | "simulation", "taller"?}`:
how hard the worst wall screw is pulled; information, no check) and `not_bent: true` when a bent version was ruled out. A request that names no process and comes out as an L of one thickness in a metal a shop bends
is bent from sheet (`run._bent`), at a thickness that is sold; when no such sheet holds the load it is milled as before. `would_pass_with` names changes as paths into the spec (`loads.0.force_n`,
`interfaces.0.screw`, `stated_dims.0.value`, `size_mm.x`, `interfaces.load.at`), with `also` for a second one made together with it; `diagnosis.tried` lists the ones that were looked at.
`opts["proved"]` (`{"candidate", "params"}`): a design an earlier run saw pass with exactly this spec.

## 6. Round 2: two outside readings, and parts described by their shape

The first blind run (60 unseen requests, built-in parser only) made 0 of 45 parts: every one was refused at the parse. No fixed grammar covers how people write, so an
outside LLM does the reading, and the judge holds its reading to account. The LLM still judges nothing. It transcribes; code measures.

Job: `{"text": ..., "spec": {...}, "facts": {...}, "try": n}`. `spec` and `facts` come from two SEPARATE readings (`llm_spec.prompt_spec(text)`, `llm_spec.prompt_facts(text)`), and the
facts reading never sees the spec. A part is verified only if it meets its spec AND every fact; a disagreement between the readings is a failure that names both.
With only `text`, the built-in parser is used as before. `llm_spec.accept(spec, text, facts)` is the one door for outside readings:
`{"job", "facts", "refused", "feedback", "feedback_facts", "doubts"}`. `feedback` and `feedback_facts` are plain sentences for each reader's next try (the second never mentions the spec); both are
empty when the readings are accepted, and when `refused` is a reading's own verdict on the request, which is final. `doubts` stop nothing and are kept in `assumed` under `context.doubts`.

Asking a real model is done outside this package, in `phlasma/router/part_reader.py`: `read(text, backend)` holds both conversations, `again(text, backend, last, make_json)` sends a failed part's feedback
to the reader it concerns, and together they never use more than three tries.

**Described solids.** A spec may carry, besides or instead of interfaces:

    "dims": {"od": {"value": 30, "quote": "30mm OD"},                     stated: the quote stands in the text and says this number (after conversion to mm)
             "h":  {"value": 5.5, "quote": "M5 holes", "why": "M5 clearance, ISO 273"},     what a standard name, or a fit for a stated part, comes to
             "r":  {"value": 2, "why": "inside corner radius not given"},  assumed: goes to `assumed`
             "t":  {"free": [3, 12], "why": "thickness not given"},        the optimizer chooses it ("int": true for a count); "free" with a quote is a stated bound
             "x1": {"expr": "od/2 - t"}},                                  derived, from any other dims; validate() puts them in order
    "solid": [{"id": "body", "type": <feature tree type>, ..., "quote": "words of the request this element comes from" | "why": "needed because ..."}, ...]

`solid` uses the feature tree types of cad/features.py (without sketch, extrude, hole) with fields that are numbers or expressions over `dims`; `schema.SOLID` lists them.
Interface `at` and sizes, `size_mm`, `limits` and `stated_dims` may use the same expressions. After `validate()` an expression no free dim touches is a number, and `exprs` remembers it
(`{"interfaces.end.at.0": "L - 5"}`); one that depends on a free dim stays a string, which only the family `synth/described.py` can use. With a `solid`, interfaces are in the solid's own coordinates
(the first fixed one need not be at the origin). Loads are plain numbers.
`schema.env(spec, pick)` gives the dims as numbers, `schema.numbers(spec)` every field of the solid, `schema.holes(spec)` the round holes with their counts, all without geometry.

    "notes": [{"quote": "300 rpm", "why": "no force is given"}]           words with a number the part does not need. A force, torque or mass may not stand here
    "material_name": "copper"                                             the request's material when the table has none like it: the run is refused by name
    "read_by": "language model"                                           set by accept()

Grounding of an outside reading catches three things: a number that was dropped, converted wrongly, or invented. Errors are: a length, angle, load or limit of the text that no quote covers and nothing uses;
a value that is its quote's number without the unit ("2 inch" given as 2), or that neither its quote, the text nor simple arithmetic on the quote gives; a load or limit that is not the request's own number;
an element whose quote has a length it does not use while it uses one the request does not have; a load or mass set aside in a note and used nowhere (a note may say that it is in limits). Everything else passes and is a doubt: a number that stands in the quote
of an element which does not show it ("45 degree bevel"), a quote that is not word for word (punctuation and left-out words never matter), a bound kept with a margin, play round a stated bolt or pole,
number words, a missing reason (the value is then listed in `assumed` with "the reader gave no reason"), an unknown factor in `derived` outside loads and limits. Unit factors (lbf, kgf, psi, inch, foot), halves and small whole
numbers need no source. All problems come in one go, each one sentence, also those of the facts, and also what does not build: `accept()` builds the described solid once at the middle of its free ranges
and names every element that fails (a doubt when only the middle fails). `BadSpec.problems` has them all.

**Interface kind `region`**: `{"kind": "region", "min": [x,y,z], "max": [x,y,z], "restraint": "clamped"|"supported"}`: the surface inside that box, for supports and loads on described solids.
"supported" holds only the direction of `normal` (plus the minimum needed to stop rigid motion). `restraint` is null unless the role is fixed (then "clamped" by default); a missing `at` becomes the box's centre.

**Facts** (`facts.py`; `{"schema": "phlasma.facts/1", "facts": [Fact], "contradictions": [..], "vague": [..], "not_one_part": null|str, "unmeasured": [{"quote", "why"}], "notes": [quotes no fact uses]}`), all orientation-free, each with
its `quote`, and with a `why` when the number comes from a standard the quote only names:

| fact | keys |
|---|---|
| size | `mm` (an overall extent of the part along some axis) or `mm_min`/`mm_max`; `which`: "length"\|"width"\|"height"\|"thickness"\|"diameter"\|"any" |
| thickness | `mm` or range (wall or plate thickness) |
| holes | `count` or `count_min`, `d_mm` or `d_min`/`d_max` or `screw` or `thread`; `through`: bool\|null; `depth_mm`; `countersunk`, `counterbored` |
| spacing | `mm`, `d_mm` or `screw` of the holes, `pattern`: "pair"\|"row"\|"rect"\|"circle", `dx`,`dy`,`bcd_mm` |
| bore | `d_mm` or range, `depth_mm`\|null |
| outer_d | `d_mm` or range, `length_mm`\|null |
| slot | `count` or `count_min`, `w_mm`, `l_mm`\|null; `screw` "M6" instead of `w_mm` when only the bolt is named: the width is its clearance |
| pocket | `w_mm`,`l_mm` or `d_mm`, `depth_mm`; `depth_mm` alone: a blind opening, flat-walled or round, that deep |
| edge | `mm` or range: short side of a narrow flat end face (thin end of a wedge, a lip) |
| centred | `what` (as `from` of a distance), `on` = one or both: halfway between the two ends of the whole part, one way or both ways square to the thing's axis |
| across_flats | `mm`, `n` = number of sides (6 for a hex) |
| angle | `deg` between two faces, or a hole axis and a face |
| distance | `mm` or range, `from`, `to` (each "hole d=8"\|"edge"\|"face"\|"bore d=12"\|...). "pattern M3" is the centre of a group of holes that a `spacing` fact describes; "hole edge" twice is the metal between two holes |
| load | `force_n` or `mass_kg` or `torque_nmm`, `arm_mm`\|null, `direction`: "down"\|"along"\|"across"\|"pull"\|"any" |
| limit | `deflection_mm` \| `mass_g` \| `safety_factor` |
| material, process | `name` |

A fact may leave out what the text leaves out, as long as one key that can be measured is left. A count that is not in its quote is a doubt ("each leg", the gaps between prongs): the solid is counted
anyway. What the vocabulary cannot say goes to `unmeasured`, by the reader, or by `validate()` when a distance names something unknown or `facts.form(f)` names a form that is not in `factcheck.FORMS`
("edge", "slot.screw", "slot.open", "pocket.depth", "distance.pattern"; the last one also needs a `spacing` fact). Nothing unmeasured fails the part; the report lists it under `context.unmeasured`. Loads, masses and limits may not stand there.

`facts.cross(spec, facts)` compares the readings before anything is built: material, process, limits and loads present. Fewer holes than the facts count is a doubt here; the judge counts them on the solid.
Contradictory, vague or more-than-one-part readings refuse the run with the reading's own reason. When a run fails, `make.json` has `feedback`: a list of plain sentences meant for the reader's next try.
Retries: a reader may be given `feedback` (`llm_spec.prompt_retry`) and try again at most twice; the number of tries is recorded.

**Sizes the reader guessed.** A dim with a `why` and no number of the request behind its quote is a guess (`guesses.py`). When the described part fails, or cannot be built, the guesses may move, by as little as will do; a stated number never moves, nor does a guess that a limit, a load's size or place, or an overall size is made from. The part must pass every row again, at the final level too, and keep as many holes. What moved is in `assumed` with its first value. Screws whose spacing the request leaves open get six diameters, listed in `assumed` as well.
