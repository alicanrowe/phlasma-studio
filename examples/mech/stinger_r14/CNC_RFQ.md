# Stinger r15: CNC request for quote (16 parts)

**Checked in CAD on 2 Jan 2027, not built. Nothing ordered. Get live quotes and alican's yes before ordering.** This request has not been sent to anyone. Asking for a price is fine.

Send each STEP in `cnc/` with its PDF in `drawings/`. Quantity 1 each. Where the STEP and the drawing differ, **the drawing rules**: it has the threads, fits and depths. Threads are drawn as their drill size in the STEP.

General tolerance +-0.1 mm, hole positions +-0.1 mm. Break sharp edges 0.3 mm. Surface as machined, Ra 3.2 or better; bearing seats and journals Ra 0.8. No anodising, no plating.

| File and drawing | Qty | Material | Process | Threads, fits and what to watch |
|---|---|---|---|---|
| `cnc/drum_axle.step`, `drawings/drum_axle.pdf` | 1 | 20 mm h6 stainless precision shaft (X46Cr13 or 303) | CNC lathe + mill | as supplied; circlip groove DIN 471 20 x 1.2, two flats 0.5 deep at 120 deg |
| `cnc/drum_core.step`, `drawings/drum_core.pdf` | 1 | 303 stainless (water spray: no bare steel) | CNC lathe + mill | 67.7 +0/-0.1 OD x 126.0 +-0.1, blind 20.4 bore 25 deep, 6 x 8.0 through on 55 PCD; pitch counterweight, 3.26 kg |
| `cnc/drum_front_flange.step`, `drawings/drum_front_flange.pdf` | 1 | 6061-T6 | CNC mill | 12 x M4 and 7 x M6 tapped through; 2 x 5 H7 x 5.5 blind on 78 PCD |
| `cnc/drum_rear_plate.step`, `drawings/drum_rear_plate.pdf` | 1 | 6061-T6 | CNC mill | bore 20 H7; 3 x M3 tapped on 30 PCD; 2 x 5 H7 x 5.5 blind on 78 PCD |
| `cnc/geneva_driver_hub.step`, `drawings/geneva_driver_hub.pdf` | 1 | 6061-T6 | CNC lathe + mill | bore 8.04 +0.02/0; 2 x M2.5 and 1 x M3 tapped through |
| `cnc/geneva_hub.step`, `drawings/geneva_hub.pdf` | 1 | 6061-T6 | CNC lathe + mill | bore 20 H7; 3 x 3.4 on 30 PCD; 2 x M5 tapped radially |
| `cnc/moving_jaw_0.step`, `drawings/moving_jaw_0.pdf` | 1 | 303 stainless | 3-axis CNC mill | as machined |
| `cnc/moving_jaw_1.step`, `drawings/moving_jaw_1.pdf` | 1 | 303 stainless | 3-axis CNC mill | as machined |
| `cnc/moving_jaw_2.step`, `drawings/moving_jaw_2.pdf` | 1 | 303 stainless | 3-axis CNC mill | as machined |
| `cnc/moving_jaw_3.step`, `drawings/moving_jaw_3.pdf` | 1 | 303 stainless | 3-axis CNC mill | as machined |
| `cnc/moving_jaw_4.step`, `drawings/moving_jaw_4.pdf` | 1 | 303 stainless | 3-axis CNC mill | as machined |
| `cnc/moving_jaw_5.step`, `drawings/moving_jaw_5.pdf` | 1 | 303 stainless | 3-axis CNC mill | as machined |
| `cnc/reducer_flange_plate.step`, `drawings/reducer_flange_plate.pdf` | 1 | 6061-T6 | CNC mill | 55.1 x 3.0 spigot recess; 4 x M6 clearance on 65 circle c-bored 6.5 from the arm face; 4 x M5 tapped |
| `cnc/tower_top_plate.step`, `drawings/tower_top_plate.pdf` | 1 | 6061-T6 | CNC mill | 608 seat 22.00 +0.02/0 x 7 from the top face; 4 c-bores 6.2 x 2 underneath; 2 x M3 tapped through |
| `cnc/trunnion_drive_shaft.step`, `drawings/trunnion_drive_shaft.pdf` | 1 | 17-4 PH stainless, H1150 or harder (yield 725 MPa or more) | CNC lathe + mill | one piece: 6 h7 pilot, 40 flange with 4 x 5.5 on 28 PCD, 15 h6 seat (6002), 14 h7 journal, keyway 5 P9 x 3.0 x 40 |
| `cnc/trunnion_idle_shaft.step`, `drawings/trunnion_idle_shaft.pdf` | 1 | 416 stainless, annealed or harder | CNC lathe + mill | one piece: 6 h7 pilot, 40 flange with 4 x 5.5 on 28 PCD, 12 h6 seat (6201) |

What to watch:

- **Drum core:** quote now, hold the length. We confirm it after measuring the disc stack (stack minus 1.0 mm). The six 8.0 mm holes may be drilled from both ends.
- **Trunnion drive shaft:** 17-4 PH, **H1150** or harder. One piece. Nothing outboard of the 15 h6 seat may be larger than 15 mm. Keep the fillets of the drawing. Hold it until the 6002 bearing is measured: its inner corner has to clear the R0.25 at the shoulder.
- **Trunnion idle shaft:** 416 stainless, annealed or harder, yield at least 275 MPa. One piece.
- **Drum axle:** start from 20 mm h6 ground shaft and leave the ground surface alone outside the groove and the two flats.
- **Moving jaws:** all six differ. Two slots each, **4.5 wide x 2.0 deep, R0.5 in the floor corner, open at the top edge**, flat floor: do not cut through, no chamfer on their rims. Clamping face flat within 0.02 mm and square to the top within 0.05 mm. Order last.
- **Reducer flange plate:** quote now, hold it until the real reducer is measured (4 x M6 on 65 mm and their depth). The M5 threads in the reducer's own motor flange are **still to be measured** too; they are not part of this plate.
- **Tower top plate:** the bearing seat is 22.00 +0.02/0, 7 mm deep.

`cnc/check/` holds the three laser-cut Geneva parts as STEP, for checking only. They are not in this request.

All prices in the BOM for these parts are estimates. No shop has quoted.
