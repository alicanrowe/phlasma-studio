# breakit, lane `blind3`: a second adversary who had not seen the checks

Simulation only, nothing built. 167 cases in `tests/breakit/cases_blind3.py` for the non-garment verbs, frozen at commit e1a8e86 before any fix.
Run: `PYTHONPATH=. python -m tests.breakit.harness blind3 close12`.

## Scores

| | Wrong parts accepted | Right parts rejected | Crashes |
|---|---|---|---|
| **Blind first score, as frozen** | **9 of 116** | **4 of 51** | **1** |
| Same code, one wrapper corrected | 8 of 116 | 4 of 51 | 1 |
| After the fixes (no longer blind) | 0 of 116 | 2 of 51 | 0 |
| Siblings (`close12`), frozen before the fixes | 31 of 42 | 3 of 24 | 9 |
| Siblings after the fixes | 0 of 42 | 0 of 24 | 0 |

Quote the first row. The third only says that the seen faults are closed. The siblings say whether a fix reaches past the case that showed it: for each fault, a wrong job of another shape and a right one beside it.
They were written by the author of the fixes, who knew the faults, so they are not blind either. Crashes count wrong parts that ended in a raw error instead of a named refusal.

How blind it was: the author worked from the docs, the examples and the printed messages, and saw four source lines through tracebacks. 39 mostly easy wrong cases were cut before the commit without being scored,
so the rate of false passes may be slightly high. The cases are chosen to be nasty: 9 of 116 is not a failure rate for ordinary jobs.

## Accepted wrong parts, and what closed them

| Case | Cause | Now |
|---|---|---|
| ve_arm_yields | `bend_about` took any word but "u" as the strong way | u, v or the axis name (x, y, z); anything else is refused, and the row says which axis was used |
| ft_shaft_ends_swapped | a boss's place along its own axis was ignored | the stated point must lie in the boss's length; neither middle nor end is listed, and so is a 0 along the axis outside it, which drawings use for "on this axis". For holes any point on the axis is still accepted, and one outside the hole's length is listed |
| fo_hole_on_bend | openings near bends not looked at | under 2 t from the start of a bend fails; `allow_near_bend` names one that is meant |
| dr_negative_zone | tolerances drawn as typed | zones, limits, modifiers, faces checked; zero position only at MMC or LMC |
| ge_spring_youngs_for_shear | `g_gpa` taken as typed | outside the published 72 to 81.7 GPa it needs `g_gpa_source`, and is listed |
| ge_shaft_fillet_over_step | fillet never compared with the step | it must fit the step and start clear of the bearing |
| ge_gear_power_and_torque_disagree | power dropped when torque was given | they must agree within 2 % (my choice) |
| me_rotor_sealed_in | only pairs with a declared `fit` were tried | every pair of parts that reach into each other is drawn apart along 18 or more straight lines. No way out is listed as `insertion`, not failed: a turn or tilt might do it |
| bd_part_floats | wrapper fault, see below | unchanged |

False alarms closed: pc_cross_drilled (a hole drilled through a crossing bore may be counted as one), se_counterbore_existing (a counterbore may sit over an existing hole). Crash closed: dr_no_such_face.

Also closed: a requirement stated to `verify` with no check behind it ends the run `not_fully_checked` and is named; an unknown joint kind; unknown top-level keys in build, check, mech, drawing, check_mesh, laser_p3, linkage,
part_from_sketch and assembly_mates; an unknown material in sheetmetal and laser_p3 (listed under `not_checked`, since both take free text); raw errors from screw_jack, stage, clamp, buildable and verify rows.
`design` now sweeps every joint through its stated limits. That failed `examples/cad/hinged_lid.design.json`, whose lid turned down through the base: its axis is now -y, and the hand sum in `tests/test_tolerance.py` follows the lid up instead of down.

## Hole to bend: which openings are wanted

The Fabricator: hole edges about two thicknesses from the start of the bend (read as a search extract on 2 Jan 2027; the page itself would not open). Machine Design, Greg Paulsen, "Tips for Making Sheet-Metal Parts",
22 Sep 2017, https://machinedesign.com/mechanical/tips-making-sheet-metal-parts (opened 2 Jan 2027): 2.5 t + r for holes, 4 t + r for slots. The lower one fails a part; between the two it is listed.
`sheetmetal` already used 2.5 t + r and is unchanged, so the two verbs differ. Passed: a relief at the end of a bend, and a window whose sides run square across it (listed). Notches in the outline are not looked at.

**This costs one right part.** `cadgen2/good-fold-relief-on-the-bend` has the same shape as fo_hole_on_bend, a 6 mm hole in the middle of a bend, and calls it a wanted relief. Geometry cannot tell the two apart. The job now has to say
`"allow_near_bend": ["hole 1"]`; that case does not, was not edited, and is in `open.json` as a false alarm that the fix introduced.

## Case corrections

- bd_part_floats: the run did name the gap (`attached`, under `not_checked`), and the case had not said that this counts. The wrapper now says so; the frozen row still reads as a false pass.
- me_stops_short and ve_bolt_ok, both right parts, should have stated their margin: 0.05 mm of clearance against the default 0.15, and 1.26 against slip where the default asks 1.3. The defaults stay; both are in `open.json`.

## Limits

- `insertion` tries straight lines only, 24 steps each, one pair at a time; the order of assembly with other parts in the way is listed, not solved. At most 400 pairs.
- `design` and `mech` move one joint at a time; two together are tried only at their end stops. A design joint without limits is listed, not swept.
- Keys inside a job's blocks (`checks`, `sheet`, a part) are still not checked for spelling in those verbs.
