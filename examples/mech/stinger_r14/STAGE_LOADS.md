# STINGER r14: real masses and loads for the axis margin checks (12 Dec 2026)
Read from the r13/r14 solids in the private CAD repo (density by material; printed parts at 45 % of solid; stones are not in the CAD mass because their material has no density entry, so they are added from size). Replaces the proxy masses.

| Item | Value | Basis |
|---|---|---|
| Drum (laminations, centre cap, flanges, tie rods, axle, Geneva wheel and hub, six real H&S chisels, jaws, guide faces and wedges, plungers) | **8.85 kg** (proxy was 6.7) | CAD, 99 parts; laminations 4.53, centre cap 1.71, wedges 0.59, front flange 0.49, axle 0.37, rear plate 0.32 |
| Drum inertia about its own axis | **0.0227 kg m^2** | tessellated solids, exact per part plus parallel axis; the axis is fixed in the cradle so the pitch angle does not change it |
| Whole pitching assembly (drum + cradle + Geneva motor 0.46 kg) | 15.27 kg, centre of mass 11.6 mm behind the trunnion axis | see `HOLDING_TORQUE.md` |
| X carriage (everything that moves with stage X, CAD) | 7.5 kg, plus three Ohishi stones about 0.7 kg each (205 x 75 x 25 mm at about 1.9 g/cm3, **estimated**) = about 9.6 kg | CAD + estimate |
| Y table (everything that moves with Y, CAD, includes the X carriage) | 9.3 kg, plus the stones = about 11.4 kg | CAD + estimate |
| Y honing stroke force | friction mu x normal force. Normal force 30 N (1 in chisel). **mu for HSS on a wet Ohishi stone is not published; 0.2 to 0.5 assumed**, so 6 to 15 N | assumption, needs one measurement with the load cell during a stroke |
| Y inertia force | 11.4 kg x 800 mm/s2 (printer.cfg max_accel) = 9.1 N | |
| Linear guide friction | MGN12 about 0.005 x weight = 0.6 N | catalog class value |
| Y belt force worst case | about 15 + 9.1 + 0.6 = **25 N** | |
| X feed | every X move at F1800 = 30 mm/s = 900 rpm on the 2 mm screw (the 17HS19 chart ends at 1,200 rpm). Honing strokes are Y moves; their X part is at most about 17 mm/s | `stinger_run.py` `X_FEED`, `macros.cfg` |
| Cycle time | X moves at 30 mm/s add about 84 s per chisel (back pass scrub is 20 moves of 100 mm = 67 s); stroke time is unchanged at 3.8 min for 86 strokes | `tools/cycle_time.py` |
