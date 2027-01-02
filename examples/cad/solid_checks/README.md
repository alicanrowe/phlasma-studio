# solid_checks: the modal, buckling and contact stages on three parts

Simulation only, nothing built. A worked example of the three solid stages of `phlasma verify`. The parts are read from
`examples/mech/stinger_r14/cnc/` and not changed. This is not a verdict on that machine: each part is taken alone with simplified supports.

    PYTHONPATH=. python -m phlasma --out out/solid_checks cad verify examples/cad/solid_checks/solid_checks.verify.json

Needs `pip install -e .[cad,fea,sign]`.

## What is asked, and where the numbers come from

| Stage | Part | Question | Numbers from the repo | ASSUMED |
|---|---|---|---|---|
| modal | `tower_top_plate.step`, 6061-T6 | Is the lowest frequency at least 450 Hz, and is none within 10 % of 1100 Hz? | The Z carriage moves at 11 mm/s at most on a 2 mm lead (`printer.cfg`, `max_z_velocity`), so its motor turns 5.5 times a second. Motor body 42 x 60 mm, 0.50 kg (`phlasma/cad/materials.py`, 17HS24-2104S) | 200 full steps a turn, so 1100 full steps/s and 275 electrical cycles/s; 450 Hz (1.2 x 375, from the time when Z ran at 15 mm/s) was kept; the 10 % margin; the motor's inertia as a solid block, mounted straight on the top face (the machine has 50 mm spacers between them); the six screw holes perfectly fixed |
| buckling | `drum_axle.step`, 20 mm shaft | Does it carry at least 3 times its load end-on? | 157.593 N, the weight of the 16.07 kg pitching assembly (`stinger_r14.verify.json`, `loads`; `BALANCE.md`) | The whole weight along the axle with the far end free, which is harsher than the machine at any angle; 304 annealed; the factor 3 |
| contact | `moving_jaw_0.step`, 303 stainless (`CNC_RFQ.md`) | Does at least 80 % of the blade's edge stay on the jaw when its two screws push? | Push screws stand on the floors of the two slots; 625 N each, 0.5 N m on an M4 (`BUILD.md` step 15.11, nut factor 0.2) | the blade as a square steel block, 4.8 mm thick (the middle of the published 3.2 to 7.4 mm for a 1 in chisel), held at its far side; each screw's force spread over its slot floor; 304 in place of 303; no friction; the 80 % |

There is no limit on the jaw's peak pressure. The peak sits on the edge of the contact and does not settle when the mesh is refined, so it is not a number to judge.

## Result of the run on 2 Jan 2027, on the r15 files

The STEP files of r15 stand in their own axes, not in the machine's, so every selector was written again. 90 s in all. **The record is `failed`: all rows pass but one.**
The judged values are already lowered by what they moved between the two meshes.

| Row | Value | Needed | |
|---|---|---|---|
| Plate, lowest frequency | 590 Hz | at least 450 Hz | pass |
| Plate, distance from 1100 Hz | 6.8 % (mode 3, 1187 Hz) | at least 10 % | **fail** |
| Plate, change on refining | 2.6 % | at most 5 % | pass |
| Axle, elastic buckling factor | 957 | at least 3 | pass |
| Axle, factor allowing for yield | 329 | at least 3 | pass |
| Axle, load at which the worst spot yields | 325 | at least 3 | pass |
| Jaw, blade edge in contact | 83 % | at least 80 % | pass |

The failing row is left as it came out; no limit was moved. It rests on how the motor is mounted here. With the 0.4 kg, 48 mm motor of before, the same mode was at 1405 Hz, and
the rate to avoid was 1500 Hz. The firmware's job moves run at 10 mm/s, 1000 full steps/s, 16 % below this mode.

The jaw was first judged over its whole face against an endless plane. That is a 7.7 mm thick blade, thicker than any 1 in chisel, and there only 46 % stays shut, because the r15 screws
push near the chisel's back. The blade is now a block of a real thickness. Without friction or a seat under the jaw this is harsher than the machine.

Hand check for the axle: Euler's formula for a shaft fixed at one end, pi^2 E I / (4 L^2) with E 193 GPa, d 20 mm, L 156.5 mm, gives 153 kN, or 969 times the load. The groove for the circlip lowers it to 957.

## The same checks on spoiled parts

`tests/test_verify_solid.py` runs the three stages on coarser meshes, then spoils each one: a plate thinned from 8 to 1.5 mm, 100 kN on the axle, and one of the jaw's two
screws left loose. Every stage must reject its part. The plate there is a plain 148 x 110 mm stand-in without holes, because the real one takes most of a minute.
