# How PHLASMA verifies a garment fits the body (original methods; no commercial garment tool)

## What the commercial tools do (public docs, summarized)
- CLO3D: simulate on an avatar, then read four maps: Strain (stretch %), Stress (kPa), Fit/"Can't wear" (fraction of fabric limit strain) and avatar Pressure. Low strain with high stress = uncomfortable. Fabric must be measured on a Fabric Kit for the maps to mean anything.
- Browzwear VStitcher: Alvanon-form avatars, tension/pressure maps, Fabric Analyzer for material data; "soft avatar" (body deformed by garment) in early access.
- Style3D: fabric scanner + bending tester (warp/weft/bias bending length) feed the solver.
- Marvelous Designer / Optitex 3D Runway / Tukatech TUKA3D: same pattern, drape on an avatar, colour map of tension, size validation. Avatars are scan-based or fit-form based (Alvanon, ASTM D5585 sizes). A published comparison found software choice changes how useful fitters find the result.
- Gloves: sized by EN ISO 21420 (knuckle circumference + hand length), not by garment avatars.

## What they miss, and why gloves still show humps
The maps are only as good as (1) a body that is the right shape, (2) calibrated fabric, (3) a person reading colours. A bump can pass all of them: strain is low because the cloth is slack, not tight. Slack is the failure. Ease (the extra girth) is the number that predicts humps.

## PHLASMA approach: numbers, not colours
Run in this order; a garment is not "ready" until all pass (garment/fitgate.py):
1. Form: measured hand/body, widths checked against the ease bands (EN ISO 21420 size from knuckle girth and length).
2. Ease bands per section: knuckles 8 to 24 mm, finger pip 3 to 12, dip 2 to 12, thumb 3 to 12, closed wrist 10 to 28. Above the band means bunching, below means pinching.
3. Gap field: distance from the leather's inner face to the form at every vertex.
4. Hump score: gap minus its own smoothed envelope. Smooth ease passes, a localized standing-off bulge fails (threshold 2 mm).
5. Strain band: p95 strain per piece against a limit from a pull test of that leather; an uncalibrated leather fails.
6. Seam lengths match within 3% unless ease is declared.
7. Donning: open girth at least knuckle girth plus about 30 mm for the folded thumb. If the closed wrist band and the donning width conflict, the pattern needs a closure (vent, snap or zip), not a wider wrist.
8. Orphan stitch holes: every interior hole has a partner or is a declared tack.
9. Clipping (already in the solver).
Outputs: fit.json numbers, plus colour maps (strain, gap, hump excess) for the human, rendered on black.

## Fabric calibration for PHLASMA
Pull-test strips of each leather (warp/weft/bias) for stretch limit, a cantilever bend-length test for bending, weigh a square for density. Store per leather in the library; solver bend and stretch values come from it.
