# phlasma cad (form): agent-first CAD for furniture and jewelry

One module of the PHLASMA Studio exe (see ../../ARCHITECTURE.md). Clean-room on open kernels: OpenCascade
(build123d) for exact solids and STEP, shapely for flat plates, manifold3d for exact mesh booleans, and its own
NumPy SDF engine for sculpted castings. No GUI state, no dialogs: JSON job in, run folder out.

```
phlasma cad build  job.json --out run/     # model + every check + STEP/STL/GLB/DXF/SVG + preview.png
phlasma cad check  job.json --out run/     # checks only, the fast loop while designing
phlasma cad check_mesh job.json --out run/ # check existing STL/GLB files
phlasma cad schema x.json --out run/       # what the module takes (for an agent discovering it)
phlasma cad assemble job.json --out run/   # take-apart / assembly animation of real parts, collision-proved, GLB + MP4
phlasma cad nx_export job.json --out run/  # mechanism -> STEP AP242 assembly for Siemens NX, then checked (see NX below)
phlasma cad nx_check  job.json --out run/  # any STEP file: is it ready for NX? (job: {"step": "file.step"})
phlasma cad nx_import job.json --out run/  # STEP assembly from NX/others -> part tree, colours, placements, mass props, GLB
  --set p.Li=12   override a model parameter     exit 0 ok, 2 bad job, 3 check failed, 4 error
```

## Three ways to make a part (mix them in one model)
| Kind | Made from | Best for | Exports |
|---|---|---|---|
| plate | 2D outline (u = grain) x thickness, placed by a frame | laser/CNC sheet parts, flat-pack joinery | STEP, STL, GLB, nested DXF+SVG |
| brep | JSON feature tree (brep.py) or build123d in Python | furniture parts, machined jewelry, bands, bezels, prongs, stones | STEP, STL, GLB |
| mesh | SDF scene (sdf.py) meshed by marching cubes | sculpted cast jewelry, organic forms | STL, GLB |

A model is either a Python file with `PARAMS` and `build(p) -> Model` (examples/cad/finger_box.py, gloss_ring.py) or
pure JSON parts (examples/cad/solitaire.job.json). Jewelry blocks: `jewelry.band/bezel_cup/prong_head/brilliant`,
ring sizes (US -> mm), calibrated stock stones. Flat-pack joinery: `sketch.slot/mortise/tab/fingers/arch/kerf`.

## Checks (run by default, in run.json["checks"]; any fail = exit 3)
bodies (one closed body per part), interference (exact overlap volume, contact fine, layers skip their host),
walls (cast metal: 5th-percentile thickness >= 0.8 mm), laser (fits the xTool bed grain-true, no bar thinner than
the sheet), stones (stock size, held round the girdle, seated), ring_size (measured hole = asked size +-0.1 mm),
stands (furniture rests with its centre of mass inside its contacts). tests/test_cad.py plants one mistake per
check and must catch all of them. nails (fit and shell, for nail parts).

## Examples (examples/cad/)
- finger_box.py: a finger-jointed laser box from 1/4 in sheet; 5 plates, one nested sheet with kerf, blue inner /
  red outer cuts. About 3 s.
- gloss_ring.py: a sculpted cocktail ring (balloon shank, four puffs, thorns, crater-set 6 mm stone, four cold
  enamel fields as layer parts, cast hollow). About 20 s. Its ring_size check is what caught a recipe whose cushion
  seat sat inside the finger hole (about one US size small): cut the finger hole last.
- stool.py: a four-leg stool in solid white oak: legs and aprons as sticks, blind mortise and tenon at every
  corner (joinery.py), top resting on the aprons; cut list with rough blanks (tenons included in the length).
- solitaire.job.json: a bezel solitaire in pure JSON, no Python.
- nail_set.py: a 10-size press-on set on one print plate. nail_sculpt.job.json: a stiletto base with a swept horn,
  two beads and growth bands, all JSON.

## Joinery, CNC and cut lists (v0.2)
- `joinery.stick()` + `joinery.mortise_tenon()`: tenon on the rail, mortise (fit + bottom clearance) in the post,
  recorded and checked: walls >= 1/4 in, webs between mortises >= 1/4 in, blind far face >= 1/8 in, mortise
  >= 1/2 in from a leg end (or say `haunch=True`).
- `"cnc": {"tool_d": 0.125}` on a job: dogbone relief at every inside corner (`sketch.dogbone`), CNC sheets in
  `cut_cnc/`, and a check that no slot, notch or hole is narrower than the bit.
- `build/cutlist.csv|json` for furniture: identical parts grouped, finished L x W x T along the grain, shop
  fractions, rough blanks (+1 in long, +1/4 in wide, 12 in minimum for solid sticks).

## Sculpting: our own image-to-3D, nails, remesh (v0.3)
No paid service, no GPU, no non-commercial models. Everything runs on a CPU in seconds to a minute.
- JSON brush scenes (`"sculpt": {"voxel", "ops"}`, see sculpt.py): blob, ball, stroke (radius per point), ring,
  cone, box, mesh, group with twist/bend/taper warps, relief (noise or growth bands); every op can add, cut or
  intersect, blend with `k`, and mirror.
- Concept image to 3D: `inflate` blows a drawn or photographed silhouette up into a pillow (Poisson height field, so
  no ridge down the middle and no voxel steps); `hull` intersects a front and a side silhouette (true volume to
  within 0.5% on a test shape). Background removal is our own (backdrop colour + saturation, largest blob).
- `cad remesh`: any STL/GLB/OBJ (a scan, an AI model, an old file) becomes one watertight body at true size, with
  optional grow/shrink and smoothing, then the usual checks. A 1.9M-face open AI mesh takes about 20 s.
- Press-on nails (nails.py): `"nail": {size 0..9 | width, shape, ext, thick, c_curve, arch}` is a shell on a real
  fitting surface (C-curve across, arch along, thin at the cuticle). Shapes: square, squoval, round, oval, almond,
  stiletto, coffin, edge. `nails.nail_set()` makes the 10-size set (examples/cad/nail_set.py). Add `"sculpt"` ops to
  the same part to build on the base; anything that reaches below the fitting surface is cut away so the nail still
  sits flush. Check `nails`: cuticle width within 0.6 mm of the size and a 0.4 to 1.2 mm shell; resin walls >= 0.3 mm.
- Nail extensions (`"nail": {..., "extend": {"reach": 2.6, "profile": [[f, dz], ...], "w", "h", "dx", "twist"}}`):
  one lofted body grows out of the free edge, with reach set as a multiple of the bed (2.5 to 3x reads as designed).
  The root stays inside the shell's crown, so it never reads as a cap with a feature stuck on. `"from": "cuticle"`
  runs the form over the whole nail and on past it (the paid run's strongest fix for "plain cap, then feature").
  Use a tapering bed (almond, stiletto, oval) under an extension: the `nails` check adds joint_step (plan width lost
  over any 1 mm near the shell's end, / nail width, <= 0.3), which fails a square bed block with a hard step.
  Example: nail_horn.job.json. `loft` is also a plain sculpt op (elliptical sections along a path).
- Every imported mesh is welded by position first (`sdf.weld`). AI exports are split along UV seams, and unwelded
  they fill wrong and leave a scrap. `remesh` adds a `survived` check: output area / source area >= 0.6.
- Learned from the paid run (26 Nov): a side-profile silhouette is the spec; one body, never add-ons; chunky forms
  over threads and wires; detail as displacement (relief), not booleans. 30 of 73 paid designs passed taste review:
  coils, tentacles, horns and branching did best; shells, fabric and thin wings or feathers did worst.
- A GPU image-to-mesh model (TripoSG or TRELLIS, both MIT) can feed `remesh` on the tower later. It is not wired in.

## Not in v0 (next)
Sketch constraints, the furniture skill's wood-movement rules (cross-grain glue, panel room), drawings, faceted stone
render, Blender render through core.render, Windows exe build with the rest of the suite.

## Assembly animation (`cad assemble`)
Explains how a multi-part model goes together or comes apart, from the real geometry, and proves the motion.
Ported from the K mold skill's `moldanim.py` (the logic behind the K concrete vessels reel).
- Input: a folder of STL (or one GLB), one watertight solid per part, all in assembled position. Part names carry the
  pull (`A3_..._pull_137_deg`, `..._pull_up`, `..._pull_down`); the job's `parts` regexes can override (`pull`, `role`, `material`).
- Stages (`demold`, `build`): `pull` along the part's own pull, `drop`, `vector`, `reverse` (demold backwards), `plan`
  (a translation search in configuration space for parts that can't leave along their pull; the order is chosen so every
  piece can leave). Optional `pour` clip when a `cast` STL is given.
  A job that pours, or has a core part, must give `cast`: a demold that did not test the casting as an obstacle fails (`no_cast`: reason turns that off).
- Proof: every clip is sampled every 2 mm of motion; each moving part is tested against every other visible part with a
  signed distance field. `checks.collisions` fails (exit 3) if anything goes deeper than `tol` (default 1 mm) into a part
  it didn't already touch at rest.
- Provenance is written to `run.json` `metrics.motion`: the stage order is `manual` (the job), each part's direction is
  `named` (from its name), `manual` (job pull) or `derived` (planner).
- Output: `assembly.glb` (clips build/pour/demold for a web viewer), `<clip>_<view>.mp4` (`shaded` or `wire` hidden-line,
  moving parts in the accent colour, orbit camera, no browser), `assembly_report.json`.
- Example: `examples/cad/assemble/k_mold.job.json` (K, 53 parts; point `mold` at the STL folder). Not yet done:
  automatic sequence search for unnamed parts, connection highlights, camera presets other than the slow orbit.

## Mechanisms: the assembly layer (`cad mech`, v0.4)
Parts joined by named joints, checked as a machine and not as a pile. A mechanism is a Python file with `build(p) -> Mech`
(examples/mech/stinger_geneva.py); parts come from STEP, a build123d shape, or a mesh.
```
phlasma cad mech        job.json --out run/   # every check below, mech_report.json, poses.json, assembled STEP
phlasma cad render_mech job.json --out run/   # motion on black with the PHLASMA path tracer (tower GPU), MP4
job: {"model": "x.py", "set": {param: v}, "n": 72, "step": true}      exit 3 unless report["ready"]
```
```python
m = Mech("arm");  m.add("base", step="base.step");  m.add("link", step="link.step", process="plate_cut")
m.revolute("shoulder", "base", "link", origin=T(0, 0, 40), axis=(0, 1, 0), limits=(-60, 90))   # degrees; prismatic() in mm
m.revolute("wheel", "plate", "wheel", mimic=geneva(6, 63.5, 31.75, crank="motor"))               # or gear("j", -3.0)
m.allow("axle", "hub", why="shaft in bore"); m.fit("axle", "hub", lo=0.05, hi=0.25)            # declared contacts, measured fits
```
Frames: a joint puts the child's frame in the parent's, `T_child = T_parent @ origin @ Rot(axis, q)`. Mimic joints follow a
driver (`gear`, `geneva`, any function); a Geneva with a/C != sin(180/n) fails mobility because the pin would jam.
Checks (a design is `ready` only when all pass): mobility (one root, every part reached, Geneva ratio), motion (exact
manifold overlap volume of every pair that can move, at home and over a sweep of every joint; smallest gap over the sweep;
declared `allow()` pairs may touch), limits (free fraction of every joint's range), function (`expect(name, fn)`; the
Geneva example measures net index per turn, dwell, and the pin's offset from the slot centre line), fits (radial gap
measured by rays round the shaft), walls (plate_cut: thinnest web from inward rays at mid thickness against max(1.5 mm,
half the plate); other processes: ray-sampled 3D wall), purchasable (bought parts need a maker part number, vendor, price;
`verified: True` means a person checked them, so an unchecked bought part keeps the design from `ready`).
45 parts, 72 poses: about 9 s. Learned on the Stinger index drive: the sweep found no clash in the Geneva, and the wall
check found that the v3 front flange's guide-screw holes break into the chamber bores (wall -0.035 mm); v3.1 moves them to Y -40.5.

## buildable: run before any file goes to a shop

`phlasma cad buildable job.json` checks the exported DXF and STEP files: wall thickness against the sheet, stocked sizes, counterbores in laser parts, model thickness against stock, small parts a vendor may read as inches, and materials no known vendor machines. Rules: `buildable_rules.json`. Why each exists: `LESSONS.md`. In assemblies, `Mech.mate(a, b)` fails parts that should be joined and are not.

## NX (Siemens Designcenter NX) hand-off: `nx_export`, `nx_check`, `nx_import`
NX reads STEP AP242 natively, so PHLASMA hands over a STEP file and never needs NX, a licence or its GUI. `nx_export` takes
a mechanism (`build(p) -> Mech`, e.g. examples/mech/stinger_geneva.nx.job.json) and writes `<name>.step` plus `<name>.nx.json`.
- In the STEP: schema AP242, millimetres, a real assembly tree (one product per part in its own frame, one placed
  instance per use), unique ASCII names, surface colours, material name and density, and user properties (role, process,
  bought-part BOM lines) as STEP properties.
- In the sidecar only: joints (kind, axis, limits, parent/child, home, mimic), one mate connector pair per joint (`connectors`: frame on the parent, frame on the child, axis, allowed motion, limits), mates, fits, and per-part volume, centroid and bbox
  to compare with what NX reports after import. OpenCascade cannot write kinematics into STEP. It can write AP242 *semantic* size dimensions, so every full hole or boss (cylinder, up to 24 per part, largest first; `"pmi": false` on a part turns it off) is written as a diameter dimension (`DIMENSIONAL_SIZE`) with the nominal value from the CAD and the note "NOMINAL FROM CAD. TOLERANCE TBD. ENGINEER REVIEW REQUIRED". It reads them back (`read_assembly()["pmi"]`) and `nx_check` item `pmi` fails if the count changed or a note is missing. Each dimension carries the ISO 2768-m general tolerance for its size (e.g. +-0.2 mm for 6 to 30 mm) as a plus/minus, labelled a default and not engineer-set; the sidecar lists `needs_engineer` (datums, GD&T zones, fits, surface finish), none of which is written. No GD&T zones or datums, no presentation (the dimensions have no drawn position); whether NX shows them on import is unverified.
- `nx_import` reads an assembly from NX or any CAD tool back in (units converted to mm, tree, names, colours, placements).
  User properties round-trip only for files PHLASMA wrote.
- `nx_check` is what can be proved without NX: independent ISO 10303-21 parse (framing, no dangling references), AP242 schema
  string, length unit, names, every solid valid and with positive volume, placements rigid, colours present, and (for
  `nx_export`) re-read volume and centroid against the source. Edge tolerance vs NX's sewing tolerance is advisory.
- Not verified: a real NX open. No NX in the build environment, so import into NX, mass-property agreement and the
  assembly tree display are untested. Known limits: OpenCascade's STEP write+read moves lofted B-spline solids by up
  to about 0.3 % in volume (same with plain build123d), and no Parasolid (.x_t) output exists in open tools.
- Findings on the shipped vehicles, all fixed: TERN ducts and WAYFARER pods were invalid solids because the duct profile crossed itself
  (volume a sixth of real), and TERN's V-tail was a zero-volume loft. After the fixes WAYFARER passes every `nx_check` and the judge
  (only `purchasable` stays open on TERN, bought parts unverified by design). TERN's wing still shifts 0.23 % in volume through OpenCascade's STEP.

- Constraints are part of every assembly: `Mech.check` and `nx_check` run a `constraints` check that fails an assembly of more than one
  part with an empty joint list, or with more than one root (a part nothing constrains floats), or a STEP with no `.nx.json` beside it.
  Stinger drive (39 parts, 38 joints), WAYFARER (32, 31) and TERN (27, 26) each have one root and pass.
- TERN's wing moves 0.23 % in volume and 0.6 mm in centroid through OpenCascade's STEP round trip (two end-cap faces re-trim on read;
  writer precision, read modes, sewing and curve rebuilds were tried and change nothing). The round-trip tolerance is 0.5 % and 1 mm, and the measured worst case is reported, not hidden.

## Drawings and sheet metal flats: `drawing`, `sheetmetal`
- `phlasma cad drawing job.json --out run/` (job: `{"step": "x.step"}` or `{"model": "x.py"}`) writes `drawings/assembly.svg|dxf` and one sheet per
  part: front, top, right (third angle) and an isometric, visible edges solid and hidden edges dashed, overall dimensions, a hole and boss
  table (diameter, length, position from the B-rep), a title block and a scale. SVG on black, DXF with VISIBLE/HIDDEN layers.
  Dimensions show the ISO 2768-m general tolerance as a labelled default (`+-0.30`), not an engineer-set one. **Every dimension says TBD and every sheet says tolerances, fits and finish are not set and need an engineer's review.** Nothing is a released drawing.
  Hidden-line removal on large lofted bodies is slow (about 12 s for the WAYFARER body, about 50 s for its whole assembly).
- `phlasma cad sheetmetal job.json --out run/` (examples/cad/sheetmetal_bracket.job.json) builds a sheet metal part from one description: flat
  segments joined by straight bends (angle, inside radius, up/down), one width and thickness, circular and rectangular cutouts. It writes the folded STEP,
  the flat pattern DXF (CUT_OUTER, CUT_INNER and a BEND layer with the bend lines, plus an SVG preview) and a drawing of the folded part. Flat length =
  sum of segments + sum of bend allowances (r + k t) * angle; folded volume matches the maths exactly (tests/test_nx.py). Advisory checks: minimum flange
  (4 t), bend radius >= t, hole to bend (2.5 t + r) and hole to edge (1.5 t). K-factor and radii are the job's numbers, not a maker's, and the sheets say so.
  Also: `"widths": [...]` gives each segment its own width; where neighbours differ the wider one gets a relief notch (depth `relief`, default t + r)
  and the check `bend_reliefs` fails a short one. A bend can be a hem, `{"hem": "closed"}` (180 degrees, radius 0, K 0.5) or `{"hem": "open", "gap": 3}`;
  check `hems` wants a return length of 4 t. One chain of parallel bends only; no lofted flanges, cones or jogs.
- `phlasma cad sheetmetal job.json` with `{"step": "part.step", "k": 0.4}` unfolds an existing sheet metal STEP (phlasma/cad/unfold.py): the biggest planar face is
  the root, each bend (a cylindrical face with its axis in the sheet) is unbent and slid by (r_inner + k t) * angle, faces are unioned in 2D and written as
  DXF (CUT_OUTER, CUT_INNER, BEND) with a report of thickness, bends and holes. It trusts nothing: flat area times thickness must come within 3 % of the
  solid's volume or the check `unfold` fails and says so. Tested on folded L, Z (up and down bends), U and open-hem parts, where the flat length comes back to
  within 0.1 mm of the description. Not supported (reported, not guessed): closed hems, cones, jogs, lances, parts that are not one constant thickness.
  Not verified against a real sheet metal package or a fabricator.
  `sheetmetal` also writes `<name>_history.json`: the part as an ordered feature list (base flange, bend, flange, hem, relief, hole, slot). `SM.replay(SM.history(spec))` rebuilds the same part (tested), so it is a parametric record, not a log. It is PHLASMA's own; NX cannot read it.

## Vehicle finish: `surface.py` production kit, `finish.py`, painted renders
- Shapes: `hull` (chined loft, the chine is a real edge), `pod`, `blade` / `foil_wire` (airfoil sections anywhere in space),
  `revolved`, `shroud` and `fan_unit` (airfoil ring, stators, motor pod, trunnion bosses), `rotor`, `wheel`.
- `finish.add(m, name, [(solid or [solids], finish, paint), ...])` makes one part from several solids, each with its own
  finish. The judge gets one watertight union (exact mesh booleans), the STEP gets the kernel fuse, the renderer gets the
  constituents. A finish is (material, linear RGB); materials: paint, gloss, anod, metal, rubber, matte.
- Paint masks (`band`, `seg`, or any `phi(V, N)`) cut the render mesh cleanly along a line or a side of the skin. Paint
  changes pixels only: it is not in the judged geometry or the STEP. On TERN and WAYFARER the control-surface outlines,
  louvres and most panel breaks are paint; only two hull stations are cut grooves.
- `examples/mech/tern.py` and `wayfarer.py` use the kit. Both pass every judge check except `purchasable` (bought parts
  unverified by design) and pass `nx_check`. Fan thrust and skin mass are still estimates, nothing here has been built.
- Lessons that cost time: mesh coarse for the judge before fine for the render (the kernel keeps its finest mesh); loft
  each mirrored half in place (a mirrored loft drifts through STEP); keep cylinder seams off intersections.

## One sentence to a sealed record

`phlasma cad vehicle job.json --out run/` takes a sentence and returns a judged assembly with a sealed evidence record.

```json
{"model": "tern.py", "sentence": "Design an original quad tilt-duct VTOL survey aircraft that carries a 2 kg camera ball, under 20 kg, cruises faster than 22 m/s, and folds its legs for flight.", "revision": "r2", "signer": "phlasma"}
```

What happens, in order: the model reads the numbers out of the sentence (anything it does not say is a stated default), sizes
and trims the design, builds the assembly, and the mechanism judge checks it. The STEP AP242 assembly is written and re-read
for the NX hand-off check. Each requirement is then tied to the judge number that answers it, and the record is sealed,
verified and written up.

| In the run folder | What |
|---|---|
| `design/design.json` | sentence, requirements, final parameters |
| `design/mech_report.json` | every judge check with its numbers |
| `design/<name>.step`, `<name>.nx.json`, `nx_check.json` | the assembly, its joints, and the hand-off check |
| `seal/sealed_record.json` | the evidence record, hash-sealed over every input file |
| `verify/verification.json` | the seal and inputs re-checked |
| `report/report.html` | the record as one offline page |

The run fails if the judge fails (bought parts not yet confirmed at a vendor do not count), if the hand-off check fails, if
any requirement misses its limit, or if the sealed record is not accepted. A record stays `not_fully_verified` while
anything rests on an estimate: fan thrust, skin mass and bought parts are listed as unverified, never hidden.

A model takes part by providing `from_sentence(sentence, log) -> (mech, requirements, params)` and
`evidence_requirements(requirements, params, report)`. A model with staged motion can add `run_checks(mech, out, n, log)`.
Examples: `examples/mech/tern.vehicle.job.json` (about 14 minutes on a cloud CPU, no GPU) and
`examples/mech/wayfarer.vehicle.job.json` (about 5 minutes; it builds twice, because the pack is sized from the hover time and the design is rebuilt around it).

## Fan thrust from first principles

`phlasma/cad/propulsion.py` works out what a ducted fan can deliver from its motor power and its duct, with actuator-disc
momentum theory. `fan_check` gives a conservative and a nominal thrust at rated power, the hover power, and the hover time
the pack allows. TERN and WAYFARER both carry the check `fans_deliver_hover_thrust`: the conservative thrust at rated motor
power must cover the thrust the hover balance counts on. It is physics with a stated band, not a measurement, so the
records still list "matches the vendor's measured curve" as unverified.
Hover time is a requirement too: `hover_endurance` checks the conservative hover time against the need, and
`propulsion.battery_for_hover` sizes the pack backwards from it (WAYFARER reads "N min" from the sentence, 6 minutes when it
names none).

## Skin mass from the layup

`phlasma/cad/laminate.py` counts a composite skin layer by layer: fibre, the resin it carries, core, bond lines, paint, and
an allowance for ribs, spars and joints. Every layup gives a light, nominal and heavy figure from the fibre weight fraction
(0.60, 0.55, 0.48). TERN and WAYFARER use the nominal figure for their mass and carry the check
`mass_holds_with_heavy_layup`: the design must stay under its mass limit if the skins come out resin-heavy.

## Cruise drag and mission energy

`propulsion.cruise` builds level-flight drag from the parts (skin friction and form factor for each wing, tail, body and
duct ring, plus induced drag) and `propulsion.mission` adds a hover allowance to a cruise leg and compares the energy with
what the pack can give. TERN carries the check `mission_energy`, and its pack is sized backwards from the mission before the
design is re-trimmed: the sentence's cruise speed, 4 minutes of hover, and the cruise time the sentence names (20 minutes
when it names none). The drag is a build-up, not a measurement, so the record lists "matches a wind-tunnel or flight
measurement" as unverified. The TERN run now takes about 27 minutes on a cloud CPU because it re-trims as the pack grows.

TERN's wing came out of that check. With the aft fans on tip pods the wing could only use part of the case width, the
aspect ratio was 4.8 and the lift-to-drag at 22 m/s was 8.2. All four fans now sit inboard on forks (front pair ahead of the
leading edge, aft pair behind the trailing edge, staggered in span), the wing takes the full width, the aspect ratio is 7.9
and the lift-to-drag is 10.7, so the pack the mission needs fell from 4.98 kg to 4.31 kg.

## First structural checks

`phlasma/cad/structures.py` holds the hand calculations a stress engineer does first: a cantilevered tube (the fan fork
prongs, at full thrust with a 1.5 gust factor) and wing-root bending carried by two spar caps (a 3.8 g pull-up), both with
a 1.5 ultimate factor and data-sheet allowables. TERN carries them as `forks_carry_fan_thrust` and `wing_root_bending`, and
the fork mass now follows its wall thickness. WAYFARER carries `legs_carry_hard_landing` (a 3 g landing on two wheels with the leg stretched out level). They catch a member that is plainly too small; the record still lists
"matches a detailed analysis or a static test" as unverified.

### Finite-element runs

`phlasma/cad/fea.py` runs the same members as 3D solids (scikit-fem, 20-node hexahedra, scipy sparse solve; no other solver). TERN carries
`fea_forks`, `fea_wing_spar` (carbon caps and web, Schrenk lift, fan weight hung at the fork station, no skins counted) and `fea_gear`;
WAYFARER carries `fea_legs_hard_landing` (tapered thigh and shank, the thigh also taking the shank's moment). Each result in the sealed record
holds the peak stress, the allowable, the margin, the tip deflection, the beam-theory twin and the ratio between them, and a mesh-refinement
change (the check fails if the finer mesh moves the peak by 10 % or more). Allowables are the structures.py data-sheet figures; the web
(quasi-isotropic carbon, 250 MPa design) is an assumption of this module. The meshes are idealised sections built from the CAD constants, not
the finished B-rep; joints, bolts, fillets, skins, housings and the WAYFARER body shell are not modelled, and nothing has been load tested.

## What a different sentence does today

The sentence moves the numbers the model is built from: mass limit, payload, cruise speed and time, case width. TERN's wing
span, chords, pack and trim follow them, and so do the fans: radius, duct, motor power and mass, rotor and fork reach scale
with the thrust the mass limit needs, at the same disc loading. The body follows too: the hull section (width and depth, at
the same length) goes with the square root of the mass limit, from 0.82 to 1.06 of the 20 kg section, and everything mounted on
it moves with it; the V tail keeps the 20 kg aircraft's tail volume (area times arm over wing area times mean chord); gear
mass goes with the weight and the speed controllers' share of the electronics with fan power.

Three sentences pass every check through the full run (judge, motion sweep, NX hand-off, seal):

| Sentence | Job | Mass | Resin-heavy skins | Pack | L/D | Stall |
|---|---|---|---|---|---|---|
| 1 kg camera, under 15 kg, 25 m/s for 15 min, 2 m case | `tern.small.vehicle.job.json` | 14.14 kg | 14.40 kg | 3.18 kg (40 cells, 10 in a string) | 10.0 | 19.4 m/s |
| 2 kg camera ball, under 20 kg, 22 m/s | `tern.vehicle.job.json` | 19.07 kg | 19.39 kg | 4.45 kg (56 cells, 14 in a string) | 10.9 | 19.5 m/s |
| 3 kg camera, under 25 kg, 24 m/s for 25 min, 2.8 m case | `tern.large.vehicle.job.json` | 24.34 kg | 24.73 kg | 6.36 kg (80 cells, 10 in a string) | 11.6 | 19.7 m/s |

The wing is sized at 31 kg/m^2 (it was 28): stall sits 1.5 m/s under the 21 m/s transition speed instead of 2.3, and the
area that bought is spent on mass margin (about 0.5 kg on each aircraft, of which about 0.15 kg goes back into longer
front forks that centre the hover thrust). The 15 kg sentence was 17.12 kg before the fans
scaled and 15.51 kg before the body did; the 25 kg one missed the resin-heavy case by 0.18 kg at the old wing loading.

Cruise stability is judged from a neutral point built from the wing, the V tail and the fuselage (Helmbold lift slopes,
the tail's plan-view area and arm, downwash 2a/(pi AR), tail in 0.9 of the free-stream pressure, Raymer's fuselage term at
0.02 per degree), so a tail that is too small now fails the check. On these aircraft the tail moves the neutral point
0.09 to 0.11 chords aft and the fuselage 0.11 to 0.13 chords forward. The front fork reach is solved from that neutral
point so hover balance and cruise stability hold together at any size: the thrust centroid ends 13 to 20 mm from the
centre of mass (limit 40) with a static margin of 0.10 to 0.12 by the design rule (limit 0.05). The 25 kg aircraft gets there with a
hull section 6 % larger than the 20 kg one: that costs 0.2 kg and buys the stability margin (it was 0.064) and a bay with
0.76 kg of room for the pack (it had 0.09 kg).

The centre of mass is placed against an independent solve, not the handbook rule alone (`aero_cross_check`, vortex lattice
and build-up from AeroSandbox, see `docs/ALGORITHMS.md`). The lattice put the neutral point 0.19 chords aft of the handbook
one, and with the old centre of mass it needed about 27 degrees of ruddervator to fly level at 24 m/s. Three things changed:
the design rule moves the handbook neutral point aft by 0.10 chords (`NP_AFT_MAC`), so the centre of mass and the front
forks follow (the forks are 55 to 65 mm shorter and the aircraft about 0.2 kg lighter); the V tail is built 6 degrees
leading edge down (`TAIL_INC`); and the check now fails a design that is unstable with the four ducts counted at the least
favourable end of their bracket, or that needs more than 15 degrees of ruddervator in slow cruise.

| Size | Lattice margin with hull | With ducts, least favourable | Ruddervator to trim in cruise |
|---|---|---|---|
| 15 kg | 0.20 | 0.09 | 9.5 deg at 25 m/s |
| 20 kg | 0.17 | 0.11 | 7.4 deg at 24 m/s |
| 25 kg | 0.17 | 0.10 | 3.3 deg at 24 m/s |

The aircraft cruises at the speed its sentence names or at 1.2 times its stall speed, whichever is faster
(`cruise_clear_of_stall`): the 20 kg sentence accepts 22 m/s, which is only 1.13 times the stall, so it flies at 24 m/s
and its pack is sized for that (its 20 minutes of cruise cover 28.8 km instead of 26.4 km, on the same 56 cells). The ratios are 1.29, 1.23 and 1.22, so the cruise lift
coefficient is 0.75 to 0.84 against a maximum of 1.25: still a slow, high-lift cruise. Trim is solved at that speed.

The duct effect is a bracket (flat panels to cylinders), not a solved ring wing, and trim is solved without the hull or
ducts. The wing spar's finite-element mesh now follows the span (the 25 kg wing did not converge on the fixed mesh).

The fan power model is checked against the static data three production ducted fans publish (`propulsion.PUBLISHED`): it
reproduces each data sheet's overall efficiency within 3 points and its conservative band asks for 1.42 to 1.53 times their
power. The method, reference and validation case behind every check are in `docs/ALGORITHMS.md`.

The run's report opens with a page for a reader who is not an engineer: each requirement as a question with yes or no, the
number against its limit, and what the run does not prove. `examples/mech/vehicle_view.py <model> <run_dir>` adds the picture
with the inside parts shown through the skin and a numbered mark for each question.

`pack_fits_its_bay` compares the pack with what its bay holds at 2.3 kg per litre (the bay's width and height follow the
hull section): 3.18 of 4.63 kg at 15 kg, 4.45 of 6.17 kg at 20 kg, 6.36 of 6.93 kg at 25 kg.

The pack is built from whole cells that can be bought (`propulsion.pack_from_cells`, cell data in `propulsion.CELLS`: Molicel
INR-21700-P45B, 16.2 Wh and 70 g a cell from its data sheet). A pack is strings of 10, 12 or 14 cells in parallel, so it
comes in steps of one string; the sizing takes the lightest whole pack that holds the energy the mission needs, adds 12 %
for holders, bus bars and case (an assumption, not a measurement), and the design is judged again with that mass. The
energy checks still count 200 Wh per kg of pack, just under the 204 the cells and overhead give. The bill of materials
prices the pack at the cell price times the cell count, and each fan with its motor at a published unit price for a
production ducted fan of that class.

The gear is judged for strength (`gear_carries_hard_landing`: a 3 g landing on the two main wheels with wheel spin-up drag,
beam theory, 1.5 ultimate; margin 2.8 at 15 kg, 2.15 at 20 kg, 1.71 at 25 kg, the nose strut piston governs), though its mass is still a
ratio of the weight. A mass limit above 20 kg keeps the 20 kg hull and the fan radius stops at 115 mm. A sentence
the layout cannot meet
still ends `check_failed` with a `failed` record, and the mass check then says what limit the layout would meet
(`closes_at_kg`, the mass with resin-heavy skins, given only while the fans still lift 1.8 times that weight).


WAYFARER follows its sentence by scale. The whole machine is drawn once and resized by k = sqrt(mass limit / 14 kg), kept
between 0.7 and 1.3: lengths go with k, so disc area, skin area, thrust at the same disc loading, motor power and
thin-wall structure mass all go with k squared (the solid rubber tyres with k cubed; the camera and half the electronics
do not scale). The pack is then sized from the hover time, and a new check, `pack_fits_its_bay`, compares it with what
the scaled bay holds at 2.3 kg per litre.

| Sentence | Scale | Mass | Pack | Hover | Result |
|---|---|---|---|---|---|
| under 10 kg (`wayfarer.small.vehicle.job.json`) | 0.845 | 9.71 kg | 1.91 kg (24 cells) | 6.4 min | passes the full run, no clash, NX check clean |
| under 14 kg (`wayfarer.vehicle.job.json`) | 0.941 | 12.17 kg | 2.39 kg (30 cells) | 6.4 min | passes the full run; the whole-cell pack at scale 1.0 (36 cells) left too little thrust, so it steps down |
| under 18 kg (`wayfarer.large.vehicle.job.json`) | 1.035 | 14.85 kg | 2.86 kg (36 cells) | 6.2 min | passes the full run, no clash, NX check clean; steps down from 1.1 for the same reason |

The knee drives are resized with the machine: a motor's torque goes with its rotor volume, so rated and peak torque go with
k cubed, and so does the drive's share of the thigh mass. Because drives and tyres grow with k cubed and thrust with k
squared, a large machine can come out too heavy for its own fans. "Under N kg" is a ceiling, so the model then steps the
scale down 3 % at a time until mass and thrust-to-weight hold: the 18 kg sentence first tried 1.134 (18.1 kg, thrust 1.59
times weight) and settled at 1.1 with thrust exactly 1.6 times weight (thin). An 8 minute hover at 18 kg has not been
re-tried since. Wall thicknesses and screw sizes do not scale.

## cad moldcheck (concrete / GFRC mold check)
`phlasma cad moldcheck job.json` takes a folder of closed STL mold parts (named `..._pull_<deg>_deg`) and reports pour path, leaks, air traps,
draft and undercuts, wall thickness, form pressure and push-off per part, mold plate stress/deflection, bolt pull-out, hold-down hardware
(bridge, rods, bearing) and a restrained-shrinkage grip model for the core. Methods and references are in the module docstring; the
printed-thread pull-out, shrinkage restraint and release friction are inputs (`physics`) to calibrate with one pull test each.
Then `mold_gates.py` asks whether it can be put together, held and opened. Each of these fails the run:
- **Hold-down**: no part matches `groups.core` (the uplift is then unknown, not zero; a mold without a core says so in `no_core`), rod past yield, no nut preload or too little
  (`physics.rods.preload_n`), the member under the mold (`physics.bench`) or the cap (`physics.cap`) not given or too weak, a rod shorter than the distance measured between the outer
  plates plus nuts and two threads, a part the rod passes through with no hole.
- **Joints**: at every horizontal joint the lift and the tipping moment of everything above must be carried by the bolts found there (`joint_lift`). Any two pieces touching over 20 cm2
  need a bolt, a clamp or a written reason in `joints` (`unfastened_pair`); a reason carries no force.
- **Bolts**: counted from holes that line up in both pieces. Each needs a straight way in, a flat washer seat, room for nut and tail, and a wrench swing or a slim socket, and no two
  fasteners may overlap (`bolt_room`). The report gives the head side per bolt and the hardware count. `bolt_rules` sets head side, extra washers and which parts are not there yet; `len_mm` gives a pair its own bolt length, `"nut": "pocket"` checks a bare nut in a hex pocket (fits, held over 3 mm, straight way in).
- **Seals**: `"parts": {"^SEAL": {"role": "seal"}}` makes cord, clay or tape solids stop the pour. They are left out of every other check. An open seam without one still leaks and fails.
- **Clearance**: side faces closer than `clearance.side_mm` (0.1 by default) fail; nominal contact does not go together.
- **Release**: shrink grip plus the friction of the closing ring on each core piece's side faces (taper counts) against `pull_features` and the named `puller`, in `demold_order`.
- **Shrink stress** must be under the tensile strength by more than `physics.shrink_margin` (1.25); equality fails.
Sticking of the outer pieces is not modelled and is listed as a warning. Ring force on vertical seams is not checked here.
Example: `examples/cad/moldcheck/k_mold_revb.job.json` and `apply_rev_c.py` (the K vessel mold).

## Constraint core (sketch, linkage, mates) and handing PHLASMA to an LLM
```
phlasma cad sketch          job.json --out run/   # 2D constrained sketch -> solved points, dof, free coordinates; optional "profile" -> profile.dxf/svg + cuttable check
phlasma cad part_from_sketch job.json --out run/  # fully constrained sketch -> extruded solid, exact hole cylinders, STEP + STL, volume vs closed form
phlasma cad sketch_table    job.json --out run/   # design table: one solve per row of named dimensions ("$W"), catches rows that cannot exist
phlasma cad linkage         job.json --out run/   # closed-loop planar mechanism: sweep, Grashof, transmission angle, singular poses
phlasma cad assembly_mates  job.json --out run/   # 3D rigid-body mates (revolute, prismatic, cylindrical, spherical, planar, rigid): measured mobility vs Grubler, driver sweeps, joint-limit violations
phlasma cad mold            job.json --out run/   # concrete mold: structure + physics in one verb (cad moldcheck = the geometry half)
phlasma install                                   # register the MCP server with Claude Desktop, Claude Code, Cursor (--dry-run, --uninstall)
```
All of it rides one Levenberg-Marquardt solver (`constraints.py`; Marquardt 1963), with degrees of freedom read from the Jacobian rank (SVD), redundant
and conflicting constraints named, and a local-solver caveat: a drawing far from the intended shape can land on another branch or report no solution.
Examples: `examples/cad/bracket.sketch.json`, `bracket.part.json`, `bracket.table.json`, `crank_rocker.linkage.json`, `revolute_limits.mates.json`
(the last fails on purpose: 120 deg against a 90 deg limit). Tests: `tests/test_constraints.py`, `test_linkage.py`, `test_mates.py`, `test_mcp_install.py`.
Handing it to an LLM: `phlasma install` then tell the client to call `phlasma_help`; every verb is an MCP tool (`phlasma mcp`) with its job schema where the verb
ships one, and every run returns status, failed checks, metrics, output files and an evidence-record path where there is one. The Windows exe builds on demand
(`.github/workflows/exe.yml`, tested on a CI runner only).

### Feature history (`cad feature_tree`)

A part as an ordered history, rebuilt from named parameters: `sketch` (solved by the constraint solver, must be fully constrained, on XY, XZ or YZ at an offset), `extrude` (add or cut), `hole`, `fillet` (named selections, `vertical` or `all`), `pattern_linear`. Every reference is by feature, sketch or entity name, never by a face or edge index, so editing a dimension upstream cannot silently re-point a later feature; a missing name stops the history at that feature and says which. After each feature the volume and bounding box are recorded; an add must add material, a cut must remove some, an extrude never adds more than area x depth, and the end result must be one valid solid. `job["table"]` rebuilds the whole history for each parameter row and fails on any row that cannot exist. Example: `examples/cad/plate_history.features.json`. Tests: `tests/test_features.py`.

`cad mech` with `"mates": true` (or `{"n": 5}`) adds the 3D mate model to the mechanism report as ordinary checks: `mate_mobility` (measured mobility equals the joint count), `mate_pose_agreement` (every joint swept over its range, every part where `Mech.pose` says) and, for a Geneva joint, `geneva_pin_geometry` (the slot angle recomputed from raw pin geometry). They land in the run record and the evidence record beside interference and function.

### Sketch arcs

A sketch now has `arcs`: `{"name": [centre, start, end]}`, counter-clockwise from start to end. The ends are forced to one radius by a built-in equation. Constraints: `radius`, `equal_radius`, `concentric`, `point_on_circle` and `tangent_line_circle` accept an arc; `tangent_line_arc` (`at` start or end) makes a line meet the arc smoothly (add `coincident` to share the vertex); `arc_angle` fixes the sweep. A closed outline can mix lines and arcs (`"outer": ["bot", "right", "top", "left"]`), and the profile, cut file and solid are built from it. Arcs are written to the DXF/SVG and the solid as 48-chord polylines (area within 0.02 % of the true arc), not as true arc entities. Example: `examples/cad/slot.sketch.json` (a slot plate: two straights and two tangent semicircles, fully constrained). Splines are still missing.

`cad mech_mates` takes `"step_at": [{"joint": value}, ...]` and writes one STEP assembly per pose with every part placed by the mate solver (not by `Mech.pose`), so the file shows where the constraint model puts the parts; a test compares it with `Mech.export_step` part by part (centre within 1e-4 mm, equal volume).
A sketch now has `arcs`: `{"name": [centre, start, end]}`, counter-clockwise from start to end. The ends are forced to one radius by a built-in equation. Constraints: `radius`, `equal_radius`, `concentric`, `point_on_circle` and `tangent_line_circle` accept an arc; `tangent_line_arc` (`at` start or end) makes a line meet the arc smoothly (add `coincident` to share the vertex); `arc_angle` fixes the sweep. A closed outline can mix lines and arcs (`"outer": ["bot", "right", "top", "left"]`), and the profile, cut file and solid are built from it. The cut file (DXF) carries true LINE, ARC, CIRCLE and SPLINE entities and the SVG uses arc commands; only the solid and the area/web checks use chord polylines (48 per arc, area within 0.02 % of the true arc). Example: `examples/cad/slot.sketch.json` (a slot plate: two straights and two tangent semicircles, fully constrained).

**Splines.** `splines`: `{"name": [fit point, fit point, ...]}` (3 or more points): a natural cubic spline through them with a chord-length parameter, so moving a fit point moves the curve and every constraint on those points still applies. `tangent_line_spline` (`at` start or end) makes a line leave the curve along its tangent. In the cut file it is one SPLINE entity (the same B-spline, not a re-fit). Example: `examples/cad/spline_plate.sketch.json`. **Curvature continuity.** Give a spline `{"points": [...], "bc": "not-a-knot"}` (4 or more points) and its end curvature is free, where the natural spline's is fixed at zero. Then `spline_curvature` (`at`, `k` in 1/mm) sets the end curvature, `g2_spline_arc` (`spline`, `arc`, `at`, `arc_at`) joins a spline end to an arc end with the same tangent line and the same curvature vector (1/R toward the centre), and `g2_spline_spline` joins two splines the same way; add `coincident` on the two end points for position. The curvature vector does not change when one curve is traversed the other way, so the join does not depend on drawing direction. Not here yet: splines closed on themselves, and control-point (rather than fit-point) splines.

### Holding torque from the mate model

`mates.driver_loads(mech, q, loads)` returns the torque (N m, revolute) or force (N, prismatic) each driven joint must supply to hold `loads` still at joint values `q`, by virtual work on the solved mate model: tau_j = -sum F_i . dP_i/dq_j (central difference, frictionless, quasi-static). Mimic followers move in lockstep, so a worm, gear pair or Geneva carries its ratio automatically. `torque_sweep` repeats it over a joint's range. In `cad mech_mates`, give `loads` (`part`, `point` in the part frame, `force` in newtons or `gravity_kg`), optionally `load_sweep` and `ratings` per joint, and the `holding_load` check fails where a rating is under `margin` (default 1.5) times the peak. Tests pin it to m g L cos(theta), m g for a slider and a 1:3 gear ratio. It is statics only: no friction, no inertia, no compliance, and the loads are whatever you give it (a cutting force is not computed here).

**Stinger r14 pitch drive, 12 Dec** (`examples/mech/stinger_r14/stinger_r14_holding.job.json`, report `reports/stinger_r14_holding.json`, about 7 minutes): the pitch joint must supply 3.7 N m at 15 degrees, 2.9 N m at the hone pose (25 degrees) and 2.5 N m at 30 degrees, of which 0.9 to 1.0 N m is the weight of the cradle, drum and crank (proxy-shape masses, 10.5 kg) and about 2.0 N m is the 30 N hone force. Against the NMRVS30 listing rating of 17 N m that is 4.6 times margin at the worst pose (the check asks for 1.5). At the motor, with the 40:1 ratio and the 60 % worm efficiency the firmware comment assumes, 0.12 N m is needed at the hone pose against about 1 N m for a 23HS30 at 1.5 A (the 1.9 N m rating is at 2.8 A; scaling by current is an estimate), so the firmware comment's "2 x the needed torque" is conservative by a wide margin. Assumptions that are not measured: the chisel tip lies 66.6 mm in front of the trunnion axis at the hone pose (where the cradle's nose axis meets the stone top), the worm efficiency, and the proxy masses. Statics only: friction, the inertia of an acceleration and the motor's torque curve are not in it.

**Dynamics and friction, 12 Dec.** `mates.generalized_inertia(mech, q, joint)` is the reflected inertia of the whole mechanism at one driven joint, M(q) = sum m_i |dc_i/dq|^2 + w_i . I_i w_i (centre-of-mass and angular velocity per unit joint motion by central difference on the mate model, mass from mesh volume x material density, tensor from the mesh), so a worm or gear follower carries its ratio squared. `mates.drive_effort(mech, joint, profile, loads, friction)` follows a trapezoid (or triangle) move and returns tau = M qdd + 0.5 dM/dq qd^2 + tau_load + Coulomb sign(qd) + viscous qd per sample, with the peak and the phase it falls in. In `cad mech_mates`, give `dynamics` (`joint`, `profile` {from, to, accel, vmax}, `friction`, `at`, `ratio`, `efficiency`) and the `drive_dynamics` check fails where the rating is under `margin` times the peak. Tests pin the inertia to the parallel-axis value of a box on a hinge and the effort to J alpha + m g L cos(theta) with a friction-only cruise. Friction values are inputs, never computed. `"mobility": false` skips the slow measured-mobility check.

**Stinger r14 pitch move with dynamics, 12 Dec** (`stinger_r14_dynamics.job.json`, report `reports/stinger_r14_dynamics.json`): the 15 to 30 degree move at the firmware's own limits (15 deg/s, 30 deg/s^2, 1.5 s) needs a peak of 4.06 N m at the output, in the acceleration phase, against the 17 N m NMRVS30 listing (4.2 times margin; 1.5 required). Reflected inertia is 0.087 kg m^2 (cradle 0.048, drum 0.032, worm 0.0065 after the 40^2 ratio), so the acceleration adds only 0.05 N m; the load is 3.7 N m at 15 degrees; the assumed 0.3 N m of trunnion friction adds 8 %. Motor side, with the firmware comment's 60 % worm efficiency: 0.17 N m. Assumptions: proxy-shape masses and the 66.6 mm tip position of the earlier holding run (the Stinger thread's CAD-solid figures, tip 177.7 mm and 15.9 kg, give higher loads: use its `stinger_r14_holding_cad.job.json` loads in this job's `loads`), the 0.3 N m friction, and the worm efficiency. Building this found a model bug: the worm's shape was in world coordinates while its part frame sat at the joint, so it was 160 mm off the reducer; fixed in `stinger_r14_motion.py`.

**Stinger r14 pitch move with the CAD-solid loads and referenced friction, 12 Dec** (`stinger_r14_dynamics_cad.job.json`, report `reports/stinger_r14_dynamics_cad.json`): with the Stinger thread's loads (15.91 kg at the real centre of mass, 30 N hone force at the real tip 177.7 mm out) the 15 to 30 degree move at the firmware's limits peaks at **7.16 N m** in the acceleration phase (static peak 7.10 at 15 degrees), 2.4 times margin on the 17 N m reducer (1.5 required), and 0.34 N m at the motor against about 1 N m for a 23HS30. The 15.9 kg is entered as one lumped mass (`dynamics.lumped`, radius of gyration 80 mm assumed), so the inertia term is a point-mass estimate. Friction now comes from `phlasma/cad/friction.py` instead of a placeholder: two 6201-2RS trunnion bearings at mu 0.0015 (Koyo's deep-groove range is 0.0010 to 0.0015) give 0.0016 N m, which is negligible; seal drag is not in that formula and could be larger, so it is not a bound. The worm's driving efficiency uses eta = (cos a - mu tan L)/(cos a + mu/tan L) (Shigley; Machinery's Handbook) with a lead angle of 3.5 degrees and mu 0.05, both assumed, giving 0.53 against the firmware comment's 0.6 (it does not self-lock at these values). No catalog lead angle or friction coefficient was found for the NMRVS30, so those two stay open.

**Solver speed, 12 Dec.** Caching each body's transform within a residual and re-evaluating only the constraints that depend on a moved variable (dependence found by probing at a random pose, because at a special pose a rotation about a mate's own axis changes nothing) makes the same solutions 15 times faster: the whole Stinger r14 mate job with mobility, a load sweep and the dynamic move runs in 52 s instead of 7 to 9 minutes.

**Stinger r14 Z carriage drive, 12 Dec** (`friction.power_screw_torque`, Shigley's power-screw formula with the 30 degree trapezoidal-thread form mu/cos(15 deg); collar friction not included). The holding run's Z load is 126 N (156 N of weight less the 30 N hone force; the cfg's 100 N gas strut would leave 26 N). On the Tr8x2 screw (pitch diameter 7 mm assumed) the motor must supply 0.077 to 0.110 N m to lift 126 N at nut friction 0.08 to 0.15 (Shigley's range for steel on bronze), or 0.016 to 0.023 N m with the strut. The 17HS19-2004S1 is rated 0.59 N m holding at 2 A; scaled linearly to the firmware's 1.4 A that is about 0.41 N m, so at least 3.7 times margin without the strut. Not covered: the stepper's pull-out torque at the 15 mm/s Z speed (7.5 rev/s), which needs the motor's torque-speed curve and was not found. At these values the screw self-locks (mu 0.1 and above), so it holds the carriage with the motor off.

**Vendor values and every Stinger r14 drive, 12 Dec** (`phlasma/cad/vendor.py`, `examples/mech/stinger_r14/stinger_r14_drives.py`, report `reports/stinger_r14_drives.json`). Replaced assumptions, each with its source in `vendor.py`: the worm's lead angle is 3 deg 52 min, single start, axial module 1.09 (Motovario catalogue, NMRV 030, i = 40, a stand-in for the StepperOnline NMRVS30 that is sold to the same frame and ratio), which gives a worm pitch diameter of 16.1 mm and a 29.9 mm centre distance (the frame's 30); the catalogue's efficiencies are 0.60 dynamic at 1400 rpm input and 0.35 static, which the textbook worm formula turns into an implied friction coefficient of 0.042 and 0.116. The screw pitch diameter is 7.0 mm from the trapezoidal-thread formula d - P/2 (not read from the screw's drawing). Motor torque at speed is the vendor's own pull-out chart for the 17HS19-2004S1, 23HS30-2804S and the geared 17HS15-1684S-PG5 (measured at 24 V with a DM542T or DM556T driver at the rated current), scaled linearly to the firmware's run current, which is an estimate. Results against the pull-out torque at the speed each move commands: pitch 1.8 to 3.1 times (static to dynamic worm efficiency), Z 1.7 to 2.4 times (nut friction 0.15 to 0.08), Y stroke 2.0 to 3.6 times (stroke friction coefficient 0.5 to 0.2, assumed), Geneva index 63 times (proxy drum, balanced assumed). **X fails to verify:** the macros command the stone shift at F3000 and F3600 (50 and 60 mm/s), which is 1500 and 1800 rpm on the 2 mm lead screw, past the end of the vendor's chart at 1200 rpm, where 17HS19 torque has fallen to 17 N cm at 2.2 A. The move needs only 0.024 N m, so a slower feed rate (about 30 mm/s at 1.2 A) would be inside the chart; this needs a bench check or a lower F in `macros.cfg` and `stinger_run.py`.

**Tolerance stack-up and parametric multi-part designs, 12 Dec.** `cad tolerance`-style analysis lives in `phlasma/cad/tolerance.py`: `stack(fn, nominal, tol)` takes any solved model (a sketch through `sketch_model`, a mate model through a design) and reports per output the sensitivity to each toleranced parameter by central difference on that model, the linearised worst case and RSS, and a Monte Carlo through the full non-linear model (normal with +-t as 3 sigma, or uniform). A loop that closes through a constraint is followed by the solver, not approximated by a straight chain. `cad design` (`phlasma/cad/design.py`, example `examples/cad/hinged_lid.design.json`) builds several parts from feature histories sharing named parameters, places joints with origins written as expressions of the parameters and of each built part's bounding box (`"base.zmax"`), solves the mates, and with `set` rows reports how every measured point moved; the lid example follows a 2 mm base thickness change to the lid's top face. `job.tolerance` adds the stack-up on the design and checks `stack_within_limit` against the worst case. Tests pin the stack to the textbook sums, the four-bar sensitivities to an independent law-of-cosines closed form, and the propagation to hand calculations (`tests/test_tolerance.py`); the table of every algorithm, its reference and what validates it is in `docs/ALGORITHMS.md`. Limits: tolerances are on named parameters only (no geometric tolerance zones or form errors), the linearised worst case under-reports a strongly non-linear loop (the Monte Carlo extremes show it), and a design's parts carry no tolerance of their own beyond the parameters.

**`phlasma verify machine.verify.json`, 12 Dec.** One run for a whole machine: `model` (a mechanism file, only needed for the mechanism stages) and `stages`: `clash` (with an `open` list of checks that stay open by design), `mates`, `statics`, `drives` (a list: `joint`, `profile`, `transmission` direct / worm / screw / belt, `motor` and `current_a` against the vendor pull-out chart), `tolerance` (`links` for a GD&T chain, or `tol`, `points`, `limits` on joint values), `electrical`, and `run` (any other verb, e.g. `cad mold`, whose checks become rows). `recorded` lists results from a run elsewhere (the tower, the Spark) as rows that are marked not run here. The output is one sealed, verified evidence record, an HTML report and `verify_timing.json`. Examples: `examples/mech/stinger_r14/stinger_r14.verify.json` (about a minute), `examples/cad/k_mold/k_mold.verify.json`, `examples/cad/ikiya/ikiya.verify.json`. Needs the `cad` and `sign` extras (scikit-fem and pyamg).

**Explain, STEP import, thermal and fatigue, 12 Dec.** `phlasma verify` now also writes `explain.md` (the same text is available from a sealed or plain record with `phlasma cad explain` and `{"record": ...}`): each requirement as a question and answer with the number against its limit, how it was checked, whether it ran for this record or was recorded earlier, its assumptions, the five weakest margins, and what is failed or unproven. A manifest can name `"step": "file.step"` instead of `"model"`: `step_mates.py` infers the mates from the geometry (a pin in a hole with clearance is a revolute, a press fit or two axes is fixed, a flat contact is assumed bolted), lists them in `inferred_mates.txt`, fails a row if any part has no mate, and then every stage runs on it (`phlasma cad step_mates` alone writes just the mates). Travel limits are not in STEP, so revolutes are continuous until limits are added. New stages `fatigue` (Marin endurance limit, Goodman/Gerber/Soderberg, Basquin, Miner) and `thermal` (growth, differential growth, restrained stress, fit change, steady rise); each row names its assumptions. The Stinger pitch-drive options study is `examples/mech/stinger_r14/stinger_r14_pitch_options.py`.

**Optimize, GD&T drawings, referenced data, STEP validation, 12 Dec.** `phlasma cad optimize study.json` takes a verify manifest, a `watch` list of drives, a `target` margin, and `groups` of mutually exclusive options (patches such as `stages.drives[name=pitch].motor.current_a` set, `loads[0].force[2]` mul, `...lumped` append, each with a `cost` and an optional `assumed: true`), evaluates combinations cheapest first and writes `optimize.md`: the cheapest passing change and the cheapest one that does not rest on an assumption. Side effects are checked (every thermal and fatigue row is re-run). Example: `examples/mech/stinger_r14/stinger_r14.pitch.optimize.json`. `cad drawing` jobs take `"gdt": {"<part>": {datums, holes, faces}}` for datum symbols and feature control frames (example `examples/cad/gdt_plate_drawing.py`). Fatigue specs take `"material": "304_annealed"`, thermal specs `"alpha_a": "6061_T6"` and `kind: motor_winding`, all from `materials.py` with sources. STEP mate inference is validated in `examples/cad/step_validation/VALIDATION.md` (contact precision and recall on public assemblies; joint kinds are not validated and revolutes need a person's check, `mate_overrides`).


**Joint kinds, travel limits, free search, clamp, 12 Dec.** STEP mate inference reads fastener cues (seated head, a thread locked into another part, a pattern of three or more identical pins) before it will call a pin in a clearance hole a hinge; a hinge needs two parts riding on the pin, anything else stays fixed with `candidate_revolute` for `mate_overrides`. `infer_limits: true` in a STEP manifest sweeps each continuous joint both ways to first contact with a pair that may not touch and bisects to 0.1 degree. Verify gains stages `section` (axial plus bending stress on a cut of a part, `axial: false` for shear loads) and `formulas` (named closed-form rows that may use design names and earlier rows' `as`), a `design` manifest key (a feature-tree design, with string parameters as derived dimensions and `pi`), and `clash.allow` for pairs meant to overlap. `phlasma cad optimize_free study.json` searches `free: {param: [lo, hi]}` of a design for least mass with every row passing. `phlasma cad clamp requirements.json` (example `examples/cad/clamp/`) chains it all: screw choice, feature-tree frame, free search, verify, STEP, drawings with GD&T and the DXF cut file. Simulation only; see the docstring for what is not modelled.

**Declared function, clash in the search, honing guide, 12 Dec (afternoon).** The clash stage takes `fits` (measured shaft-in-bore radial gap), `function` rows (`kind: ray_gap`: distance from a part's extreme along an axis to another part at a pose) and `allow`; verify has a `halfplane` stage (keep-out planes against a part's vertices). `optimize_free` runs the clash rows inside the loop (`clash_in_loop`, `clash_n`; Mech's bounding-box broad phase, then exact overlap). Design expressions accept `sind cosd tand asind atan2d sqrt abs min max`. `phlasma cad honing_guide requirements.json` (example `examples/cad/honing_guide/`) fits a roller to a projection table and builds, verifies, draws and cuts the guide's cheek; the E0-ARM held-out joint test is in `examples/cad/step_validation/`.

**Fits and threads, two-axis stage, regression, 12 Dec (evening).** `fits.py`: ISO 286 limits (`limits(25, 'H7')`, `fit(6, 'H7/g6')`) and thread geometry (`thread(6, 1)`); the clamp's tapped hole is drawn at the tap drill size and the allowed screw overlap is the thread engagement ring; the honing guide's axle is a 6 H7/g6 fit. `phlasma cad stage requirements.json` (example `examples/cad/stage/`): a two-axis stage with each axis's motor and lead screw chosen against the vendor chart. `tests/test_regression.py` re-verifies Stinger, clamp, honing guide and stage against `tests/regression/baselines.json`; `.github/workflows/regression.yml` runs it with the verify, fits, mates and constraint tests on every PR (those files were in no workflow before).
