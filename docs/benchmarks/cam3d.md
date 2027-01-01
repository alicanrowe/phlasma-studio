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
| `guide_wedge` | guide_wedge_0.stl, 86 x 64 x 56 mm: 61 deg flanks, concave top | 1 (`other_side`); flat 12, ball 8 | 0.20 mm | 0.0004 mm | 3.09 mm | 0.03 / 0.06 | **fails** | 69 s |
| `tower_plate` | tower_top_plate.step, 148 x 110 x 8 mm: stepped bore, 12 holes, 4 counterbores from below | 2; flat 10, flat 5, drills 2.5, 3.4, 4.5 | 0.15 mm | 0.000 mm | 0.465 mm | 0.02 / 0.05 | **fails** | 56 s |

Volume of what is left after both setups against the volume of the mesh (a sum over pixels, not used for pass or fail): flange 57 821.9 / 57 821.5 mm3, jaw
3026.6 / 3025.3 mm3, tower plate 125 860.7 / 125 993.6 mm3 (0.1 %: its edges do not fall on 0.15 mm pixels).

## Why the two fail
- **guide_wedge.** Two screw holes enter the sloped flank at an angle. From above they are slanted pockets that neither cutter fits: 36.4 mm2, up to 3.09 mm of stock,
  at X31.3 Y-0.1 and Y19.9. Nine more pixels (0.36 mm2) are counted as reachable: eight on the rims of those holes, one beside the edge over the
  slanted underside at X41.7 Y24.9, where the nearest surface is the underside 0.70 mm away. 13 807 mm2 of the part (underside, bore, window, parts of the
  holes) cannot be seen from above at all; `other_side: true` only lists them, no job here makes them. Flanks and concave top are within limits.
- **tower_plate.** The two 2.5 mm holes are drawn with flat bottoms. A 118 deg drill leaves its 0.75 mm cone there: 9.1 mm2, 0.465 mm from the surface at most. Everything
  else is within limits. It needs a part drawn with a drilled bottom, or a small end mill.

## What was wrong before
With rough + finish alone the flange (one setup) had 1050 mm2 of stock left, up to 0.93 mm. Two planner bugs, both fixed in `cam_finish.py`:
- a flat cutter's raster stepped up to 1.9 diameters, so strips of floor were never touched (now at most 0.9);
- waterline levels skipped the floors, so a wall kept its last bit above each floor (every floor of at least half the cutter's area now has its own level).

After that, rough with `leave` plus finish with a flat cutter is enough for prismatic parts; no separate floor operation was added. Rough needs a `stepup` of
about 1 mm when a ledge is narrower than the cutter: without it the tower plate had two rapids through up to 0.98 mm of stock, which the replay caught.

## Limits
- **Drills.** Collisions are tested with a flat end at the depth of the tip (removes too much, so gouges are safe); the stock compared with the part has the real cone.
  The cone left in a blind hole is not there for tools that come later. No lips, web, wander or chips.
- **Two setups** are exactly 180 deg about X or Y. No error when the part is turned, no workholding, no time for it. Side setups and other angles are
  refused; faces that only they would see fail the job. A film under 0.002 mm counts as cut through.
- **STEP.** Facets are measured against the STEP surface at the 150 longest facets and refined until within `step_tol_mm`; other facets are not measured.
- **Corner list.** `unreachable_corners` gives place, depth and the largest cutter radius that fits from above, to about one pixel. For slanted features that is the
  radius in plan view at that height.
- **Open surfaces** that still slope at the lowest point (the pebble) keep up to 0.026 mm at that edge, because the cutter stops at the underside.
- Between pixel centres nothing is seen: `judge.hidden` in the report says how much can hide.
- **Random small parts.** 125 random parts (`tools/fuzz_cam3d.py plan`, seeds 3-6 and 21, 1 Jan 2027): no gouge, collision, rapid through stock or unusable coordinate.
  62 of them still end with leftover over 0.05 mm that the judge labels reachable, and so fail. The label is conservative: it shrinks each cutter by 0.75 pixel, so a 3.0 mm
  flat counts as fitting a 2.9 mm slot. A section-offset check of a sample of those pixels found room for the cutter on 7 of the 125 parts, 2 of them over 0.055 mm.
- **Engagement.** Roughing with a bull or ball nose can pass the asked engagement: 9 of 101 random parts went over 84 deg at a limit of 80, worst 96 (108 on any seed).
