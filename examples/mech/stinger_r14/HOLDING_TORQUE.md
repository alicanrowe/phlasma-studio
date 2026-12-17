# STINGER r14 pitch drive: holding torque from the real CAD (12 Dec 2026)
Job `stinger_r14_holding_cad.job.json`, report `reports/stinger_r14_holding_cad.json` (mate-model virtual work, same verb as `stinger_r14_holding.job.json` from PR 139). It replaces three assumptions of that first run with values read from the r13/r14 solids in the private CAD repo:

| Input | First run (proxies) | Real CAD |
|---|---|---|
| Mass that rides the pitch axis | 10.4 kg (cradle 3.6, drum 6.7, crank 0.1) | **15.3 kg** (printed parts at 45 % of solid for infill; the first real-CAD pass counted them solid and gave 15.9 kg): 152 parts (drum laminations 4.5 kg, DMT flattening plate 1.9, centre cap 1.7, guide wedges 1.2, cradle cheeks and plates 2.6, six real H&S chisels, jaws, guide faces, Geneva parts) at density by material; the geared Geneva motor is 0.46 kg, the StepperOnline listing's net weight |
| Centre of mass | not placed | world y -165.3, z 341.1 (11.6 mm behind and 11.9 mm above the trunnion axis) |
| Chisel tip in the hone pose | 66.6 mm in front of the trunnion axis (assumed) | **177.7 mm** in front (tip at y 24.0, z 182.29, found from the 1 in H&S blade mesh) |

Result at the hone pose (pitch 25): **7.1 N m** on the pitch joint (5.3 from the 30 N hone force, 1.8 from the weight), worst **8.0 N m** at pitch 15 across the 15 to 30 sweep. Against the 17 N m NMRVS30 rating: margin **2.1 x** at worst (was 4.6 x with the assumed values). Motor side at 40:1 and an assumed 60 % efficiency: about 0.33 N m, against about 1 N m available from the 23HS30. The Z stage carries 120 N (weight 150 N less the 30 N hone force).

Still assumed: worm efficiency (60 %; not found in a Motovario table; retailer listings give only 24 N m max output for NMRV030 40:1), the 45 % printed-part factor (slicer settings not fixed), chisel 0 only (the 1 in is the widest, so the highest force; narrower chisels run lower force and sit at nearly the same tip offset). The stroke friction is along X, the pitch axis, so it adds no pitch torque. The 30 N is the plan force for the 1 in chisel and `MIN_FORCE` scaling only lowers it for narrower ones.
