# PHLASMA Studio

Agent-first garment draping, VFX nodes and CAD in one tool (`phlasma`). Built so Claude can drive it: JSON jobs in,
run folders out, no dialogs, many runs at once. Clean-room, open-source stack. Architecture: [ARCHITECTURE.md](ARCHITECTURE.md).

```
pip install -e .[render]          # garment + renderer
phlasma list                      # modules and verbs
phlasma garment drape jobs/05-gore-jacket.json --out out/gore --json
phlasma batch tower/queue_jackets.txt -j 4
phlasma mcp                       # MCP server: tools garment_drape, cad_build, vfx_render ...
```

## Garment (`phlasma.garment`)
Pattern job (the same JSON the CLO pipeline used: pieces as 2D outlines in mm, seams as line spans) ->
1. **pattern.py** samples every outline so both sides of each seam get matching vertices, then meshes each piece
   (Shewchuk's Triangle, quality mesh, ~12 mm edges).
2. **mannequin.py** builds our own faceless 40R mannequin as a smooth implicit body (no third-party avatar), A-pose,
   with linear-blend arm posing so the photo pose (arms 15 degrees from the body) is reached during the sim.
3. **place.py** wraps body pieces round the torso, sleeves round the bent arm axis, collars round the neck.
4. **sim_xpbd.py** XPBD cloth (Macklin et al. 2016, small-steps variant) in NVIDIA Warp: coloured Gauss-Seidel stretch,
   bend and seam constraints, soft compression (leather buckles but barely stretches), mesh-BVH body collision with
   friction, hash-grid self-collision. Same code on the RTX 4090 (CUDA) and on CPU.
5. **drape.py** runs sew (A-pose, seams shrink to zero) -> pose (arms come down) -> settle, then checks and renders.

Every run writes `run.json` with checks: `seams_closed` (seam gap p95), `no_penetration` (cloth inside the body),
`stretch` (edge strain p95), plus timings per stage.

## Gloves and the hand form (`garment glove`)
The mannequin stops at the wrist, so gloves get their own form and verb:
- **hand.py** builds a parametric left or right hand as a smooth implicit solid (hand frame in mm: x across with the
  thumb on -x, y up the fingers from the index/middle web, +z out of the palm). `length` and `circ` scale it (default
  190 / 216 mm), `thumb_radial` / `thumb_palmar` pose the thumb. `measures()` returns the girths, web heights and
  fingertip positions that the fit report uses; `on_mannequin()` places it at the mannequin's wrist.
- **glove.py** takes a normal pattern job whose pieces sit on their stitch lines in the hand frame (palm, back,
  fourchettes, cuffs). It sandwiches the hand between palm and back, bends the fourchettes into the finger gaps, sews
  with the hand shrunk by 8 mm, lets the hand grow back to size, then seats the glove under light gravity. Defaults are
  stiff 1.9 mm veg-tan (`bend_rel` 0.2; raise it for softer leather). Before the gate a separation pass pushes apart any
  two layers that ended closer than one thickness (the tight fold between two fingers). Collision
  is against the sampled distance field, so a full 2 mm run is about 3.5 min on CPU.
- **glove_scene.py** builds what the camera sees: leather with thickness, raised outseams with a dark cut edge, saddle
  stitches through the job's real laser holes, engraving and tags, in the one white studio.

`run.json` adds `fit` (per finger: tip room and girth ease; knuckles; wrist opening against what the hand needs to get
in; strain per piece) and the `clipping` gate (leather inside the form, leather inside leather). Job extras:
`hand`, `holes`, `engrave`, `tag`, `tones`, `sim`. Useful options: `--set from_state=run/glove_state.npz` re-renders a
finished drape, `--set render=false` gives the fit report only, `--set h=0.004 --set hand_res=2` is a 20 s preview.

```
phlasma garment glove examples/garment/glove_L.json --out out/glove --json
```

## Hardware and contents in a job
- `buttons`: parts that sit on the leather (buckles, tags, tabs): a box or disc on the cloth normal, world-up aligned.
- `inserts`: hardware that lives inside the leather (`kind`: magnet | stiffener | weight; `d` and `h` in m; `ring`:
  stitch offset; `pair`: the mating piece). It renders as a soft dome in the hide, conformed to the drape, plus a
  stitched ring round it, never as a visible part on top. Rule: anything sewn between two layers shows only as
  displacement + stitch.
- `held`: a real object in a pocket, sleeve or holster (`obj`: OBJ/GLB, Z up, length on +X; `at`: the pocket mouth on
  the piece; `at_mm`: the point on the object's length that sits at the mouth; `dir`: down | up). The part inside the
  pocket is cut away at the mouth; image textures (wood grain, etched scales, decals) are kept.
- Joints such as dovetails are cut lines between panels (`Garment.cut` with the joint profile), not applied shapes.
  Corners are kept at every stage (cut, sampling, seam smoothing, subdivision creases), so cut joints stay sharp.
- Per-piece `stiff` (e.g. 6 for an interfaced collar) scales bend and compression stiffness; job `stance_deg` spreads
  the mannequin's legs (trousers and culottes).

## Pattern jobs
A job is JSON: `patterns[i].points = [[x_mm, y_mm, flag], ...]` (flag 0 marks a corner; line k runs corner k to
corner k+1) and `seams[j] = {a, la, a0, a1, b, lb, b0, b1, kind}` (pattern a, line la, from fraction a0 to a1, sewn to
pattern b line lb from b0 to b1). Optional `sim` block overrides drape options.

## Licence
Apache-2.0. Uses NVIDIA Warp, Triangle, trimesh, scikit-image and Blender (bpy) under their own licences.

## Status (25 Nov 2026)
Prototype. Drapes 05 GORE and 01 CLINKER from their r2 patterns with arms down. Known gaps: no lap/overlap offsets
yet (lapped seams are joined edge to edge), no zips/topstitch geometry, particle (not triangle) self-collision.
