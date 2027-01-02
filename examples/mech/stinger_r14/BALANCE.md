# STINGER r15: balance of the pitching assembly and the two drives that carry it (1 Jan 2027)
Simulation only, nothing weighed. Masses are read from the joined r15 CAD by `tools/cad_masses.py`; `stinger_r14_balance.py` runs the same drive check as `phlasma verify` on `reports/stinger_r14_balance_inputs.json`. Required margin 1.5x.

What changed since r14b: the centre cap had been counted as 1.71 kg of steel but is a printed PETG part of 0.12 kg, 142 mm ahead of the trunnion, so the real assembly is tail-heavy. The six chisels, left out of the 27 Dec mass, are in. The gas spring is gone. The Y motor runs at 1.7 A, because its winding would pass 130 C at 1.8 A. The Z check now carries the yoke, reducer, motor and carriage at their CAD mass (6.37 kg) instead of proxy boxes.

| Case | Pitching mass | Centre of mass y, z | Pitch margin | Z margin |
|---|---|---|---|---|
| r14b, 27 Dec plates (chisels left out, steel cap) | 16.16 kg | -154.36, 335.35 | 2.81x | 2.00x |
| **r15, six chisels, printed PETG cap (the design)** | **16.07 kg** | **-161.85, 339.17** | **2.34x** | **2.01x** |
| r15, no chisels in the drum, hone force kept | 14.95 kg | -167.12, 342.39 | 2.14x | 2.11x |
| r15, stainless cap (not chosen) | 17.63 kg | -149.63, 332.92 | 3.25x | 1.88x |

All rows use the motors and currents of 1 Jan 2027: pitch 23HS30-2804S at 2.1 A, Z 17HS24-2104S at 1.85 A, and 6.37 kg on the Z nut besides the pitching mass. Before that day's upgrade the design row was 1.67x and 1.53x. Radius of gyration about the trunnion 104.1 mm; gravity moment at the hone pose 1.29 N m, tail down. Pitch 2.34x is for the worm's starting efficiency 0.35; at its running efficiency 0.60 it is 4.01x. Z 2.01x is for nut friction 0.16; at 0.10 it is 2.65x and with a dry nut 1.57x.

What this means:
- **Z has room now.** 15 % more mass on the nut leaves 1.76x. Reducer and NEMA 23 are assumed at 1.2 kg each: weigh them anyway.
- **Pitch holds 1.5x even with a poor worm and an empty drum** (1.53x).
- `reports/tolerance_sweep.md` and `reports/monte_carlo.md` show what each guess does.

Still assumed: worm efficiency, nut friction, 45 % printed-part factor, densities, motor and reducer masses, radius of gyration from part centroids. The studies `stinger_r14_pitch_options.py`, `*.optimize.json` and `reports/stinger_r14_balance_independent.md` are r14/r14b work and were not rerun.

---
## r14b record (12 and 27 Dec 2026, superseded numbers)
Why: `phlasma verify` made pitch the tightest drive (1.61x at the worm's starting efficiency). Gravity put 1.8 N m of the pitch load on the worm because the pitching assembly's centre of mass sat 11.6 mm behind the trunnion axis (the heavy DMT flattening plate and carrier hang 167 mm behind it).

What the constraint-core option study proposed (`stinger_r14_pitch_options.py`): lighten to 12 kg and add 2.5 kg "100 mm behind the trunnion". That point is on the far side of the trunnion from the centre of mass, which in the CAD is inside the drum body, 36 mm below the drum axis and 93 mm ahead of the trunnion along the chisel axis, so it cannot be a separate block. Lightening to 12 kg also turned out to be out of reach: the heavy parts are the drum laminations, the bought DMT plate (1.9 kg) and the Geneva motor.

What is in the CAD (`stinger.py`, `CORE_R = 34`):
1. **Steel counterweight core**: a 68 mm OD, 127.6 mm long 303 stainless core (3.18 kg) through the laminated body, between the rear plate and the front flange (`drum core`, `cnc/drum_core.step`). The laminations have a 68 mm centre bore instead of the 20.4 mm one; the axle and the six tie rods pass through the core. It starts after the rear plate because the Geneva drive screws thread into the rear plate at radius 15. It sits 46 mm ahead of the trunnion along the axis, which is where the study's counterweight acts.
2. **Lightening**: six 17 mm holes between the chambers in every lamination and the rear plate (0.4 kg), two large windows in each cradle plate (front 0.90 to 0.65 kg, rear 0.83 to 0.54 kg), five windows in the flattening carrier. The centre cap stays solid: hollowing it removes mass 143 mm ahead of the axis, which is exactly the wrong end.
3. Cut files: `scs/drum_lamination_0.250in.dxf` (6, closed ring), **`scs/drum_lamination_open_0.250in.dxf` (14, sight windows)**: the earlier file set only had the closed ring, so the 14 window discs were never in the order; `scs/cradle_front_plate`, `cradle_rear_plate`, `flattening_carrier` re-cut (and corrected 27 Dec).

Numbers, from the CAD solids (density by material, printed parts at 45 % of solid, Geneva motor 0.46 kg listing):
| | r14 | r14b |
|---|---|---|
| Pitching assembly mass | 15.27 kg | 15.97 kg |
| Centre of mass vs trunnion axis (hone pose) | 11.6 mm behind, 12.0 above | 0.4 mm behind, 5.4 above (local: 1.8 behind, 5.3 above) |
| Gravity load on the pitch joint | 1.8 N m | about 0.1 N m |
| Radius of gyration about the trunnion | 80 assumed | 108.6 from CAD centroids |
| Pitch drive margin (`phlasma.cad.drives`, 23HS30 at 1.5 A, worm 0.60 running / 0.35 starting) | 1.61x | **2.13x** |
| Z carriage margin (17HS19) | 1.73x | 1.66x at 1.4 A (superseded 13 Dec: no push-up credit, Z motor at 1.8 A gives 1.75x; requirement 1.5x) |

**27 Dec update.** The 12 Dec windows cut into the screw joints of both cradle plates and the carrier (`OPEN_ITEMS.md` item 23). With the smaller windows (front plate 0.71 kg, rear 0.60, carrier 0.54) the assembly is 16.16 kg, centre of mass 0.7 mm behind and 6.2 above the trunnion axis, radius of gyration 108.9 mm. Pitch margin 2.05x, Z 1.75x, requirement 1.5x. Mass and centre are the r14b figures plus the difference of the three plates' CAD solids. The verify manifests and the holding job carry these numbers; `stinger_r14_dynamics_cad.job.json` still has 15.91 kg.

So the balance buys +0.52x (now +0.44x) on pitch for -0.07x on Z. It does not reach the study's 2.29x because the study assumed 12 kg; at 16 kg the weight stays on the Z screw. The remaining pitch load is the 30 N hone force at the tip (5.3 N m), which only the process (lower force on narrow chisels, already scaled by width) or a stronger drive changes. `stinger_r14_balance.py` reruns the two drive checks from `reports/stinger_r14_balance_inputs.json`; `stinger_r14.verify.json` and `stinger_r14_holding_cad.job.json` now carry the r14b mass and centre of mass.

Still assumed: stainless core density 8.0, worm efficiencies, 45 % printed-part factor, rg from centroids (own inertia of parts ignored). The torque in `HOLDING_TORQUE.md` was for r14 and is superseded by the table above.
