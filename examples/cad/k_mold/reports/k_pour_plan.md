# K pour plan (27 Dec 2026)

Simulation only. Nothing was poured or measured. This replaces the "robust plan" of [k_pour_band.md](k_pour_band.md); the sourced mix band there still stands.

## The plan
1. Mix 21 L (48 kg) so that it is ready at one time. **Finish pouring within 10 min of the end of mixing**: at 3 L/min (ASSUMED) the pour takes 6.3 min, so start within 3.5 min. If it takes two mixers, the first batch may be at most 4 min older than the second.
2. **Pour the first 4 L in one place, over the seam between D2 and D3** (225 degrees). The mix crosses the floor as one front and pushes the air out ahead of it.
3. **Then walk the stream round the mouth**, skipping only the bridge. The mouth is a ring 217 mm across. Go round at least every 10 s and do not stop the stream for longer than that.
4. Stop at **z 489 mm**, 6 mm below the top edge of the D collar. No extra collar, no spouts, no vibration needed.

## Result, worst mix of the sourced band
Slump flow 550 mm with the fastest loss, 2283 kg/m3, A_thix 2.9 Pa/s, on the bolted rev d STLs, 2 mm voxels (`cad pour_fill`, job `k_pour_fill.json`).

| Feed | Pour ends at | Fill margin (1.2 wanted) | Air sealed in | Longest stop |
|---|---|---|---|---|
| **4 L at one spot, then walk** | 7 min | 1.54 | 0.8 cm3 | 18 s |
| | **10 min** | **1.39** | **0.8 cm3** | **14 s** |
| | 14 min | 1.21 | 1.0 cm3 | 9 s |
| Walk from the start | 10 min | 1.39 | **55 cm3, under the middle of the core floor** | 14 s |
| 4 L at one spot, then 6 fixed points | 10 min | 1.31 | 0.9 cm3 | 12 s |

One and two fixed points fail (margin 0.25 and 0.49 at 10 min, 3 mm voxels); four points give 0.90. The air that is left in the chosen plan sits in the K logo strokes, as pockets under 0.3 cm3 each.

On a 3 mm grid the chosen plan gives 1.29 and 0.1 cm3 at 10 min. The 55 cm3 pocket of the even feed does **not** show on that grid, so its size is uncertain; the one-spot start is clear on both grids.

## Why this differs from 21 Dec
That estimate unrolled the pot into one ring 1,960 mm round and asked for 24 feed points. The real mouth ring is about 620 mm round, so the rim is far easier to reach. It also left out two things that the voxel model has: wall friction on the way down, and air closed in on the floor.

## Form pressure at 2283 kg/m3, 489 mm fill
- `cad mold` passes. Only the three known 6 mm window-corner spots are flagged, as before.
- **Bolt holes were missing.** The check counted three bolts per shell piece, but bands A and B had no hole on any vertical seam, B2 and B6 had none at all, and no core piece had one. `seam_bolts.py` drills 70 seam bolts, sized by the force that opens each seam (up to 725 N, safety 2 on 450 N per bolt).
- **Core pieces** press into each other (bearing stress under 0.4 MPa), so they need no bolts. KC2 and KC5 are the exception: their parallel sides let the pressure push them straight in (115 N). Each now has one bolt per side.
- **The flat-plate check** treats each piece as a rectangle the size of its bounding box. With dense sampling it fails C7, KA2, KA5, KC4 and KC6. `cad mold_fea` solves every piece on its real shape, with the same limits: all 46 pass, worst 2.9 MPa of 10. The largest deflection is KB3 at 1.80 mm of 1.9 (1.83 mm on a 2 mm grid), at its free corner on the window edge. Everything else but KB2 (1.65 mm) is under 0.6 mm.

## What is assumed
- Pour rate 3 L/min, and that the stream lands where it is aimed and runs down the walls.
- The slump-flow loss was measured under continued mixing, not at rest (Ghodousian et al. 2024).
- Not modelled: fibres catching in the 19 mm gap, cold joints, trapped air compressing. Vibration is left out: no source I could read gives a number I trust. It would only help the fill.
- 450 N per bolt is the existing check value for a printed joint, not a tested one.
- The demold animation was not rerun. The new STLs only lose material, so no new collision can appear, but the KC2 and KC5 bolts must come out before those keys are pulled.
