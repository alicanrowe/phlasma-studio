# cam3d on real parts

Simulation only. Not run on any machine; nobody has cut a part with this output. Speeds, feeds, holders, drill point angles and pecks in the jobs are assumed.

Each job in `examples/cad/cam3d/` was planned, posted to controller text, read back from disk and replayed by `cam_sim3d`. Run one with
`python -m phlasma --out DIR cad cam3d examples/cad/cam3d/<name>.job.json`. Deviation = 3D distance from the stock at a pixel
centre to the nearest facet, over every pixel, in tolerance or not. Limits: `sim` in each job; stock no cutter can reach fails (`unreachable: fail`).
Times: one thread, 4-core container with other jobs running.

| Job | Part | Setups, tools | Pixel | Worst below | Worst above | Limits below / above | Result | Time |
|---|---|---|---|---|---|---|---|---|
| `flange_plate` | reducer_flange_plate.step, 85 x 85 x 10 mm: recess, bore, 8 through holes, 4 counterbores from behind | 2; flat 8, flat 4, drills 4.2 and 6.6 | 0.10 mm | 0.000 mm | 0.027 mm | 0.02 / 0.05 | pass | 50 s |
| `moving_jaw` | moving_jaw_0.step, 7.7 x 40 x 10.15 mm: chamfers all round, two flat 4.2 mm pockets | 2; flat 6, flat 2 | 0.05 mm | 0.002 mm | 0.014 mm | 0.02 / 0.05 | pass | 20 s |
| `freeform_pebble` | demo surface, 50 x 50 mm, convex and concave | 1; flat 6, ball 6 | 0.10 mm | 0.0003 mm | 0.026 mm | 0.02 / 0.05 | pass | 20 s |
| `tower_plate` | tower_top_plate.step, 148 x 110 x 8 mm: stepped bore, 12 holes, 2 of them with flat bottoms, 4 counterbores from below | 2; flat 10, flat 5, flat 2, drills 2.5, 3.4, 4.5 | 0.15 mm | 0.000 mm | 0.005 mm | 0.02 / 0.05 | pass | 101 s |
| `guide_wedge` | guide_wedge_0.stl, 86 x 64 x 56 mm: 61 deg flanks, concave top, slanted underside, slot, bore, screw holes from the side and from both ends | 5; flat 12, ball 8, flat 6, ball 4, ball 3, drills 4.2 and 4.5 | 0.15 mm | 0.001 mm | 4.12 mm, only at 10 named features | 0.03 / 0.06 | **fails** | 180 to 255 s |

Volume of what is left after both setups against the volume of the mesh (a sum over pixels, not used for pass or fail): flange 57 821.9 / 57 821.5 mm3, jaw
3026.6 / 3025.3 mm3, tower plate 125 856.0 / 125 993.6 mm3 (0.1 %: its edges do not fall on 0.15 mm pixels).

## tower_plate: passes since a 2 mm end mill bores the flat bottoms
The two 2.5 mm holes, 7 mm deep, are drawn with flat bottoms; the 118 deg drill left its cone there (9.1 mm2, 0.465 mm). `bore` now follows the drill: a 2 mm flat end mill, 12 mm
out of the holder (6 diameters, 3.8 used), down a helix of 0.25 mm radius and once round on the floor. Nothing else changed.

## guide_wedge: five setups, and what no straight cutter can make
Order: front end (slot to half depth, two holes), back end (relief bore, rest of the slot), top and flanks, screw holes from +X, underside. No gouge, no collision of cutter, shank or holder, no rapid
through stock, no controller rule broken in any of them. All outside faces, the relief bore, the counterbores, the two 4.5 mm holes and the chamfers on them are within limits. `other_side` is gone.
Raw block left to hold on to, in one piece with the part, after setups 1 to 4: 5338 (back) and 5858 mm2 (bottom), 5757, 5757, 5757 mm2 (bottom); the underside setup cuts it free, and then it has to
sit on finished faces. That is a report, not a clamping calculation.

It still fails, because these are in the part (`features` in the job names them, the report gives place, size and cause):

| Feature | Stock left, deepest | Cause |
|---|---|---|
| flat pocket in the slot's ceiling, 40.1 x 36.2 x 1.7 mm | 1.82 mm, about 2170 mm3 | no direction sees it; closed on all sides inside a 7.9 mm slot |
| plunger bore d 8.0 x 17.4 mm in the slot's floor | 4.12 mm, about 940 mm3 | the slot is its only opening, with 16 mm of wedge over that |
| two insert holes d 5.6 x 5 mm behind a d 4.2 neck | 0.67 mm, 43 mm3 each | undercut from the only open side |
| four long edges of the 36.45 x 7.9 mm slot | 0.83 to 1.68 mm (the upper two run into the pocket), 46 to 82 mm3 each | sharp internal corners: a 6 mm cutter leaves 1.24 mm, any cutter leaves 0.41 of its radius |
| two ends of the 0.5 mm floor chamfer beside the round relief wall | 0.38 mm, under 0.3 mm3 each | needs a radius under about 0.67 mm at 22 mm depth |

It is a printed part. To mill it: split it at the slot, or open the pocket and the plunger bore to the outside and give the slot round corners.

Tools, diameter and stickout (over diameter): flat 12, 60 mm (5.0); ball 8, 56 (7.0); flat 6, 40 (6.7), in 34 mm deep, cutting length 36 assumed; ball 4, 28 (7.0); ball 3, 21 (7.0); drill 4.5, 45 (10.0);
drill 4.2, 34 (8.1). Deflection is not modelled; at 6 to 7 diameters it decides the real accuracy.

## Setups at any angle
`"setups": [{"up": [x, y, z], "ops": [...]}, ...]`, 1 to 6, module `cam3d_setups.py`. In one setup the cutter empties columns from above, so the finished stock is the block cut by one height field per setup.
That is exact for any angles and order, without voxels. The fields come from the posted text read back, not from the plan. Each setup is planned and replayed on the stock the earlier ones left.

Checked against closed forms (`tests/test_cam3d_setups.py`): a sphere from 2 and from 6 setups (and 0.08 mm too big, 0.05 mm too small, one setup missing, caps that do not meet), a hole at 30 deg, a prism from
4 setups, a cut through a wall that ends in a cavity. `flange_plate` written as two `up` setups passes like the two-sided judge: 57 808.7 mm3 by lattice, 57 821.9 there, mesh 57 821.5.
Faults put into a box with two 30 deg holes, planned, posted and replayed: tilt 0.5 deg wrong, zero 0.1 mm wrong, any one of the setups left out: all fail. A short drill used before the step
that makes room for its holder: collision; in the right order none.

What the judge can miss is in every report under `hidden`. At 0.1 mm pixels and limits 0.02 / 0.05: a gouge into a wall up to 0.16 mm, a skin of stock up to 0.19 mm or narrower than about 0.6 mm, a lump
inside a hidden cavity under about 0.5 mm radius.

## What was wrong before
With rough + finish alone the flange (one setup) had 1050 mm2 of stock left, up to 0.93 mm. Two planner bugs, both fixed in `cam_finish.py`:
- a flat cutter's raster stepped up to 1.9 diameters, so strips of floor were never touched (now at most 0.9);
- waterline levels skipped the floors, so a wall kept its last bit above each floor (every floor of at least half the cutter's area now has its own level).

After that, rough with `leave` plus finish with a flat cutter is enough for prismatic parts; no separate floor operation was added. Rough needs a `stepup` of
about 1 mm when a ledge is narrower than the cutter: without it the tower plate had two rapids through up to 0.98 mm of stock, which the replay caught.

## Limits
- **Drills.** Collisions are tested with a flat end at the depth of the tip (removes too much, so gouges are safe); the stock compared with the part has the real cone.
  The cone left in a blind hole is not there for tools that come later. No lips, web, wander or chips.
- **Setups.** No error when the part is set up again, no clamps, no time for it. With `flip` there are two, exactly 180 deg apart, and faces that only a side setup sees fail the job. A film
  under 0.002 mm (`up`: 0.001 mm) counts as cut through. In a collision test the stock under its top surface is solid, also over a cavity; that can only raise a false alarm.
  A drill that enters a slope is not checked for wandering: mill a seat first, as guide_wedge does. Loose offcuts stay where they are and fail the job as leftover.
- **STEP.** Facets are measured against the STEP surface at the 150 longest facets and refined until within `step_tol_mm`; other facets are not measured.
- **Corner list.** `unreachable_corners` gives place, depth and the largest cutter radius that fits from above, to about one pixel. For slanted features that is the
  radius in plan view at that height.
- **Open surfaces** that still slope at the lowest point (the pebble) keep up to 0.026 mm at that edge, because the cutter stops at the underside.
- Between pixel centres nothing is seen: `judge.hidden` in the report says how much can hide.
- **Random small parts.** 125 random parts (`tools/fuzz_cam3d.py plan`, seeds 3-6 and 21, 1 Jan 2027): no gouge, collision, rapid through stock or unusable coordinate.
  62 of them still end with leftover over 0.05 mm that the judge labels reachable, and so fail. The label is conservative: it shrinks each cutter by 0.75 pixel, so a 3.0 mm
  flat counts as fitting a 2.9 mm slot. A section-offset check of a sample of those pixels found room for the cutter on 7 of the 125 parts, 2 of them over 0.055 mm.
- **Engagement.** Roughing with a bull or ball nose can pass the asked engagement: 9 of 101 random parts went over 84 deg at a limit of 80, worst 96 (108 on any seed).
