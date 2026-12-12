# What if: Stinger with a 1.5 in chisel instead of the largest (1 in) chamber

Simulation only; nothing built.

## What was changed

- `loads[1].force[2]` set 45.0: hone normal force 30 N for the 1 in chisel, scaled with blade width (STAGE_LOADS.md gives 30 N for 1 in only)
- `stages.statics.loads[1].force[2]` set 45.0: same load in the statics stage
- `stages.drives[3].transmission.extra_force_n` mul 1.5: stone friction force is mu x normal force, so it scales with the same 1.5

## Requirements that moved

- pitch: the motor (23HS30-2804S) delivers at least 1.5 times the torque the move needs, at the commanded speed: verified_imported 2.13 x margin -> failed 1.43 x margin (limit 1.5)
- ystage_stroke: the motor (17HS19-2004S1) delivers at least 1.5 times the torque the move needs, at the commanded speed: verified_imported 1.59 x margin -> failed 1.22 x margin (limit 1.5)
- zcar: the motor (17HS19-2004S1) delivers at least 1.5 times the torque the move needs, at the commanded speed: verified_imported 1.59 x margin -> verified_imported 1.74 x margin (limit 1.5)

## Newly failing

- pitch: the motor (23HS30-2804S) delivers at least 1.5 times the torque the move needs, at the commanded speed
- ystage_stroke: the motor (17HS19-2004S1) delivers at least 1.5 times the torque the move needs, at the commanded speed

## Regenerated parts

**flat_guide** (guide wedge for the new blade): override {"blade_width_mm": 38.1, "blade_thickness_mm": 4.8}
- jaw_volume_mm3: 2114.2 -> 2195.4
- volume_mm3: 170711.7 -> 165696.4
- wall_beside_jaw_mm: 8.54 -> 2.19
- checks: jaw_side_wall_at_least_1p5_mm=pass, wedge_is_one_solid=pass, jaw_is_one_solid=pass, jaw_clears_slot=pass

## Taken as given (the tool cannot know these)

- hone force scales with blade width; stone friction mu 0.2 to 0.5 is itself assumed (no published value)
- blade thickness 4.8 mm is the Harold and Saxon trend (3.6 + 1.0 x size/5) extrapolated one size past 1 in; it is not a measured chisel
- the 34 mm chamber bore and the 28.6 mm handle are NOT re-checked: a 1.5 in chisel's handle size is unknown
- chisel mass, centre of mass and tip position are unchanged, so the pitch drive moves only through the hone force
- the drum sector, cradle, jaw and stage CAD are not regenerated (the flat_guide wedge is the only part rebuilt)
