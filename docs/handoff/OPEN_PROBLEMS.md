# Current open problems (3 Dec 2026)

Each item says what is known, what is not, and how to tell it is fixed. Statuses match `catches.json`.

## P1. Stinger yoke cross beam twists (robotics)
- Found by the stress solver. Thin beam: drum end of the arms moves about 1.06 mm, arms tilt 0.18 and 0.23 degrees; working
  force alone gives 0.14 degrees against a 0.05 degree budget.
- Tested fix (analysis only): full-height beam gives 0.09 mm, 0.01 and 0.02 degrees, working force 0.018 degrees. Adds
  0.8 kg; needs a new quote. **Not in the design yet.**
- Caveat: linear analysis with rigid joints, so real twist is worse. Nothing built or measured.
- Done when: the design file has the beam, the solver (committed to the repo, see P6) passes the 0.05 degree budget with
  joints modelled as screws, the quote is redone, and `catches.json` status moves to "Fixed in the design".

## P2. Structural plates have no screw holes (robotics)
- 34 of the 39 touching plate pairs have nothing holding them together in the model. Fix in progress, **not fixed**.
- Why checks missed it: clash and mate checks look at geometry, not at whether a fastener exists.
- Do: add a `fasteners` check to `cad buildable` that fails any touching structural pair without a drawn screw (and
  the existing `drive.screw_ok` reach check), with a planted-mistake test. Then add holes, nuts or tapped holes, and
  re-run walls (new holes make new thin webs) and the quote.
- Until fixed: **do not order metal.**

## P3. Replace Gmsh (licence)
Gmsh is GPL-2.0-or-later and meshes parts for the stress solver (run as a separate tool). A sale to a commercial or
defense buyer needs a permissive route. Options to test, in order: (a) tetrahedral meshing from `manifold3d`/`trimesh` voxel
or marching-tets plus quality repair; (b) a permissive mesher library if one is confirmed (check the licence file, do
not trust a README); (c) structured hex meshes for plates (they are extruded outlines, so this may be enough for laser parts).
Acceptance: the yoke before/after reproduces within 5 percent of the Gmsh result.

## P4. PR 26 permissive mesher (garment)
- Replaces Triangle (author's terms bar commercial use) with a numpy/scipy/shapely mesher and adds `docs/LICENSES.md`.
- Checked: panel area identical to Triangle's; p1 minimum angle 27 to 38 degrees vs 30 to 31; triangle count matched with a density factor.
- **Not checked:** a full glove solve before and after, which needs the tower. Merge only after that comparison.
- Also in the audit and still open: bpy (GPL host), OpenCascade (LGPL, with exception), ffmpeg binary, Qwen model cards.

## P5. Glove lumps (garment)
- The v7 solve gives hump 2.18 mm against a 2 mm limit, donning margin 0.9 (from the optimizer's reproduction in PR 25).
  Slack, not strain, makes humps: wrist ease of 66 mm did it while strain was fine (`LESSONS_fit.md`).
- If donning width and closed-wrist band conflict, add a closure crossing the joint line rather than widening the wrist.
- Run `hump_score` on the solved surface, not the smoothed render. The optimizer (PR 25) has never been run on the tower.

## P6. Stress solver is not in any repo
`tiltload.py`, its mesh step and the design version folders (`r9`, `r11`) live on the tower. The catch that sells PHLASMA
cannot be reproduced from the public repo. Committing the solver with a test is the highest-value unblock.

## P7. IKIYA jacket detail (garment)
IKIYA is to get the same before/after heat-map treatment as the Stinger. The branch `claude/ikiya-solver-seam-collision` and PR 22
(sewn particle pairs collide as one point) touched seam collision. I could not find a written list of what detail is
missing: ask alican for the target views before starting, and use the real pattern only on private paths.

## P8. Smaller items
- Placeholder clearance: earlier gap numbers read an invisible stand-in part. Re-read gives 2.0 mm honing gap. Make the clearance export drop `ext|` parts by default.
- `heatmaps/export.py`, `motors.py`, `pack.py` are Stinger-specific.
- `build/lib/` is committed in the repo; it should be untracked (generated).
- `pyproject.toml` still depends on `triangle` until PR 26 merges.
- Quote results (`QUOTE_*.md`) and stock lists are one-off prices from 2 Dec; re-check before relying.
- Nothing has been built or measured on a bench. Stinger staged test is estimated at $550 to $900 and nothing is ordered.
