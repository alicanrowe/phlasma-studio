# STINGER r15 pitch and Z holding loads from the CAD (1 Jan 2027)
Job `stinger_r14_holding_cad.job.json`, report `reports/stinger_r14_holding_cad.json` (`phlasma cad mech_mates`, virtual work on the mate model). Simulation only.

| Input | r15 value |
|---|---|
| Mass on the pitch axis | 16.07 kg: six chisels, printed PETG cap 0.12 kg, steel core 3.26, laminations 2.87, DMT plate 1.91 |
| Its centre of mass at the hone pose | world y -161.85, z 339.17: 8.2 mm behind and 10.1 mm above the trunnion axis |
| Rest of the load on the Z nut | 6.37 kg: yoke, reducer and NEMA 23 (1.2 kg each, ASSUMED), carriage plate, load cell, nut block. No gas spring |
| Chisel tip at the hone pose | y 24.0, z 182.29, 177.7 mm in front of the trunnion axis; 30 N up |

Pitch joint at the hone pose: **6.6 N m** (5.3 from the hone force, 1.3 from the weight), worst **7.6 N m** at pitch 15 in the 15 to 30 sweep. Against the 17 N m NMRVS30 rating: **2.2x**. With the acceleration of the move 7.66 N m.

Z stage: **189 N** while honing (219 N of weight less 30 N), **219 N** free, 221 N while it accelerates upwards. The recorded r14 value was 120 N, without the yoke and reducer. Power off, the screw holds at nut friction 0.10; at 0.08 about 6 N mm tries to run it down, which the motor's detent should hold (not measured).

Still assumed: worm efficiency (0.60 running, 0.35 starting, from a Motovario table for the same frame), the 45 % printed-part factor, reducer and motor mass.

---
## r14 record (12 Dec 2026, superseded numbers)
Job `stinger_r14_holding_cad.job.json`, report `reports/stinger_r14_holding_cad.json` (mate-model virtual work, same verb as `stinger_r14_holding.job.json` from PR 139). It replaces three assumptions of that first run with values read from the r13/r14 solids in the private CAD repo:

| Input | First run (proxies) | Real CAD |
|---|---|---|
| Mass that rides the pitch axis | 10.4 kg (cradle 3.6, drum 6.7, crank 0.1) | **15.3 kg** (printed parts at 45 % of solid for infill; the first real-CAD pass counted them solid and gave 15.9 kg): 152 parts (drum laminations 4.5 kg, DMT flattening plate 1.9, centre cap 1.7, guide wedges 1.2, cradle cheeks and plates 2.6, six real H&S chisels, jaws, guide faces, Geneva parts) at density by material; the geared Geneva motor is 0.46 kg, the StepperOnline listing's net weight |
| Centre of mass | not placed | world y -165.3, z 341.1 (11.6 mm behind and 11.9 mm above the trunnion axis) |
| Chisel tip in the hone pose | 66.6 mm in front of the trunnion axis (assumed) | **177.7 mm** in front (tip at y 24.0, z 182.29, found from the 1 in H&S blade mesh) |

Result at the hone pose (pitch 25): **7.1 N m** on the pitch joint (5.3 from the 30 N hone force, 1.8 from the weight), worst **8.0 N m** at pitch 15 across the 15 to 30 sweep. Against the 17 N m NMRVS30 rating: margin **2.1 x** at worst (was 4.6 x with the assumed values). Motor side at 40:1 and an assumed 60 % efficiency: about 0.33 N m, against about 1 N m available from the 23HS30. The Z stage carries 120 N (weight 150 N less the 30 N hone force).

Still assumed: worm efficiency (60 %; not found in a Motovario table; retailer listings give only 24 N m max output for NMRV030 40:1), the 45 % printed-part factor (slicer settings not fixed), chisel 0 only (the 1 in is the widest, so the highest force; narrower chisels run lower force and sit at nearly the same tip offset). The stroke friction is along X, the pitch axis, so it adds no pitch torque. The 30 N is the plan force for the 1 in chisel and `MIN_FORCE` scaling only lowers it for narrower ones.
