# solid_checks: the modal, buckling and contact stages on three parts

Simulation only, nothing built. A worked example of the three solid stages of `phlasma verify`. The parts are read from
`examples/mech/stinger_r14/cnc/` and not changed. This is not a verdict on that machine: each part is taken alone with simplified supports.

    PYTHONPATH=. python -m phlasma --out out/solid_checks cad verify examples/cad/solid_checks/solid_checks.verify.json

Needs `pip install -e .[cad,fea,sign]`.

## What is asked, and where the numbers come from

| Stage | Part | Question | Numbers from the repo | ASSUMED |
|---|---|---|---|---|
| modal | `tower_top_plate.step`, 6061-T6 | Is the lowest frequency at least 450 Hz, and is none within 10 % of 1500 Hz? | The Z carriage moves at 15 mm/s on a 2 mm lead (`stinger_r14.verify.json`, drive `zcar`), so its motor turns 7.5 times a second. Motor body 42 x 48 mm (`phlasma/cad/materials.py`, 17HS19-2004S1) | 200 full steps a turn, so 1500 full steps/s and 375 electrical cycles/s; 450 Hz is 1.2 x 375; the 10 % margin; motor mass 0.4 kg, its inertia as a solid block, mounted on the top face; the six screw holes perfectly fixed |
| buckling | `drum_axle.step`, 20 mm shaft | Does it carry at least 3 times its load end-on? | 158.475 N, the weight of the 16.16 kg pitching assembly (`stinger_r14.verify.json`, `loads`; `BALANCE.md`) | The whole weight along the axle with the far end free, which is harsher than the machine at any angle; 304 annealed; the factor 3 |
| contact | `moving_jaw_0.step`, 303 stainless (`CNC_RFQ.md`) | Does at least 80 % of the jaw's face stay on the blade edge when its two screws push? | Push screws act on the floors of the two blind pockets (`reports/chisel_band.md`) | 200 N per screw (no clamp force is written down anywhere); 304 in place of 303; the blade as a rigid flat plane touching the whole face; no friction; the 80 % |

Two settings that are not obvious:

- **No limit on the jaw's peak pressure.** The peak sits on the edge of the jaw's chamfer and went up 10 to 19 % with every 1.5x refinement, so it is not a number to judge.
- **`max_penetration_mm` is 1e-5.** The default is 5 % of how far the gap closes, which is nanometres for faces that already touch. 1e-5 mm is 1/2000 of the 0.02 mm flatness in `CNC_RFQ.md`.

## Result of the run on 1 Jan 2027

Run with the solver commits f99c2e9 (modal), ab170ca (buckling) and 49e0e24 (contact), before they were merged; 58 s in all. **The record is `failed`: 13 rows pass, 1 fails.**

| Row | Value | Needed | |
|---|---|---|---|
| Plate, lowest frequency | 748 Hz | at least 450 Hz | pass |
| Plate, distance from 1500 Hz | 7.9 % (mode 3, 1382 Hz) | at least 10 % | **fail** |
| Plate, change on refining | 3.0 % | at most 5 % | pass |
| Axle, elastic buckling factor | 1023 | at least 3 | pass |
| Axle, factor allowing for yield | 337 | at least 3 | pass |
| Jaw, face in contact | 89 % | at least 80 % | pass |

The failing row is left as it came out; the limits were not moved to make it pass. It rests on the assumed motor mass and mounting: with the motor as a point mass
instead of a block, mode 2 comes out at 1514 Hz, still inside the band. Weighing the motor is the first thing to do before acting on it.

Hand check for the axle: Euler's formula for a shaft fixed at one end, pi^2 E I / (4 L^2) with E 193 GPa, d 20 mm, L 151.6 mm, gives 163 kN, or 1027 times the load.

## The same checks on spoiled parts

`tests/test_verify_solid.py` runs the three stages on coarser meshes, then spoils each one: a plate thinned from 8 to 1 mm, 100 kN on the axle, and one of the jaw's two
screws left loose. Every stage must reject its part. The plate there is a plain 148 x 110 mm stand-in without holes, because the real one takes most of a minute.
