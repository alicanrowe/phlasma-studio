# STINGER r15: masses and loads for the axis margin checks (1 Jan 2027)
Read from the joined r15 solids in the private CAD repo with `tools/cad_masses.py` (density by material; printed parts at 45 % of solid; stones at 1.9 g/cm3, **estimated**). Simulation only, nothing weighed. In brackets: the r14 value it replaces.

| Item | Value | Basis |
|---|---|---|
| Drum (laminations, core, cap, flange, tie rods, axle, Geneva wheel and hub, chisels, jaws, guide faces and wedges, plungers, dock screws) | **9.73 kg** (8.85, before the chisels' ferrules, core and 0.12 kg printed cap were counted this way) | CAD; core 3.26, laminations 2.87, wedges 0.61, front flange 0.49, blades 0.45, axle 0.39, cap 0.12 |
| Drum inertia about its own axis | **0.0251 kg m^2** (0.0227), radius of gyration 50.8 mm | CAD, per part plus parallel axis. The manifest used 108.6 mm until r15, which is the figure about the trunnion: 4x too much inertia |
| Whole pitching assembly (drum + cradle + Geneva motor 0.46 kg) | **16.07 kg** (16.16), centre of mass 8.2 mm behind the trunnion axis | see `BALANCE.md` |
| Everything else on the Z nut | **6.37 kg**, so 22.44 kg and 219 N on the nut; no gas spring | CAD; reducer and NEMA 23 1.2 kg each **ASSUMED** |
| X carriage (everything that moves with stage X) | **11.0 kg** (9.6), of which three Ohishi stones 2.24 | CAD + estimate; bed plate 2.24, back tongue 1.54, bridge beam 1.15, X plate 0.92. Rails are 400 mm since r15 |
| Y table (everything that moves with Y, includes the X carriage) | **13.42 kg** (11.4) | CAD + estimate; X motor 0.39 kg ASSUMED |
| Floating bed (on the four springs) | **9.55 kg** dry, about 10.0 with 0.45 kg of water (8.98 wet when the springs were sized) | the BOM spring (free 32 mm, 1.6 N/mm) in the 16 mm gap then holds the bed up with about 4 N, was 5; a spring 1 mm shorter leaves it hanging. Check on the bench |
| Y honing stroke force | friction mu x normal force. Normal force 30 N (1 in chisel). **mu for HSS on a wet Ohishi stone is not published; 0.2 to 0.5 assumed**, so 6 to 15 N | assumption, needs one measurement with the load cell during a stroke |
| Y inertia force | 13.42 kg x 400 mm/s2 (printer.cfg max_accel) = 5.4 N | |
| Linear guide friction | MGN12 about 0.005 x weight = 0.7 N | catalog class value |
| Y belt force worst case | about 15 + 5.4 + 0.7 = **21 N** | |
| Y motor current | 1.7 A: winding 123 C (limit 130 C, 35 C room); at 1.8 A it is 133 C | `stinger_r14.verify.json`, thermal rows |
| Z motor current | 1.85 A on the 60 mm 17HS24-2104S: winding 124 C | same |
| Pitch motor current | 2.1 A: winding 82 C | same |
| X feed | every X move at F1800 = 30 mm/s = 900 rpm on the 2 mm screw (the 17HS19 chart ends at 1,200 rpm). Honing strokes are Y moves; their X part is at most about 17 mm/s | `stinger_run.py` `X_FEED`, `macros.cfg` |
| Cycle time | X moves at 30 mm/s add about 84 s per chisel (back pass scrub is 20 moves of 100 mm = 67 s); stroke time is unchanged at 3.8 min for 86 strokes | `tools/cycle_time.py` |
