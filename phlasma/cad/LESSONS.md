# What did not survive real life

Each line is a mistake that passed the checks of its day. The right column is what catches it now.
Add a line (and a check) every time a person or a vendor finds something the checks missed.

| Mistake (Stinger, Nov-Dec 2026) | Caught by |
|---|---|
| Clash-free model, but five drives were not connected to their motors | `Mech.mate(a, b)`: parts that drive each other must touch |
| 0.75 mm wall beside a bore in a 6.35 mm drum plate (a person saw it) | `cad buildable`: wall >= half the sheet thickness, on the exported DXF |
| Counterbores and a bearing seat in a part sent to a laser | `cad buildable`: slices through a flat part must match |
| Plates modelled 0.35 to 0.7 mm off the stock they would be cut from | `cad buildable`: model thickness equals stock |
| Motor screw bought as one part, drawn as another | assembly: draw the coupler, screw, collars and bearing that will be bought |
| Gearbox mounting holes drawn from memory (wrong pattern and size) | read the maker's drawing before drawing any bought part's interface |
| Small parts read as inches by the vendor | `cad buildable` warns; check units after every upload |
| Design needed steel and stainless milling from a shop that only mills aluminium | `cad buildable`: warns when no known vendor machines the material |
| Cost found only after the design was finished | `buildable_rules.json` cost_usd_seen: quote early, prefer laser and print over milled blocks |
| Drew a 304 stainless plate at a thickness (0.063 in) that is only stocked in aluminium (a vendor screen showed it) | `cad buildable`: stock list per material, now with 304; an unlisted material is a warning to read, not to skip |
| Indexing motor never torque-checked: it needed 1.9 times what it had | `cad buildable` job key `drives`: fails any motor under 2 x at its configured current |
| M3 x 10 listed to pass a 12.7 mm plate; the screw was never drawn, so no check saw it | `drive.screw_ok`; draw every screw |
| Closed-loop angle correction forgot itself on a retry, and wrapped a negative angle into a 360 deg move | test every control loop against a fake plant: offset, gain error, reversed sensor, negative targets; cap the correction |
| Error budget kept the old part after the guide changed to printed, and left out the sensor datasheet error | by hand: re-run the budget after any part change; read each sensor accuracy off its datasheet |
| K concrete mold rev b: wooden bridge hole 30 mm from its end and a 1/4 in washer loading SPF at 5.1 MPa (allowable 2.9) at 2x uplift; found only by a hold-down check, not by the geometry check | `cad moldcheck`: holddown_end_distance and holddown_bearing (NDS 7 d end distance, Fc_perp) |

## Rules versus physics (3 Dec 2026)
Every row above started as a rule. Rules had exceptions (a decorative flange with a 0.75 mm wall is fine, a motor at 1.9 x
that never moves is fine) and each exception made the next rule longer. From now on a new mistake is handled by
calibrating the simulator (`phlasma cad calibrate`: friction, model error, yield factor, minimum web) or by modelling the
missing physics in `cad/judge.py`. The rows above remain as warnings (`cad judge` lists them, with any recorded override).
