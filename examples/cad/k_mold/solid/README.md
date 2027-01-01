# K mold: panel stiffness, buckling and seam contact on the real STL pieces

Simulation only, nothing built. This is not a verdict on the mold.

    PHLASMA_KMOLD=/path/to/assembled-stl.zip PYTHONPATH=. python examples/cad/k_mold/solid/run.py --out /tmp/k_mold_solid

`PHLASMA_KMOLD` (or `--mold`) is the folder or zip with the pieces in their assembled position; `PHLASMA_KMOLD_JOB` (or `--job`) the mold job. The STLs are not in this
repo and must not be: it is public. Point the variable at corrected files and run again. Seam checks carry bolt places in `k_mold_solid.json`; change them there if a bolt moves.
About 60 minutes with one process.

* **Load**: 2283 kg/m3 filled to z 489 (the job), pressed on every face that looks at the 19 mm wall gap, found as `mold_fea` finds it. The resultant agrees with `reports/mold_fea.json` within 1 %.
* **Held**: shell pieces under the washers of their bolts; core pieces where they are pressed into a neighbour. Same rules as `mold_fea`.
* **Material**: E 1500 MPa (`mold.py`, `mold_fea.py`) and 2000 (`moldcheck.py` print_E_mpa); panel limits 10 MPa and 1.9 mm (`mold.py` panel_fix); printed strength 50 MPa (`moldcheck.py` print_flex_mpa), used as "yield" in the buckling rows only.
* **Seams**: "bolts stiff, no preload" holds the washer faces still (snug bolts); "450 N preload" presses with exactly 450 N (`moldcheck.py` thread_pullout_n) and lets the washers move. The value is the widest place where no part of the flange width is closed.
  0.1 mm is MY CHOICE. Pressure inside an opened gap, clay and print warp are not in it.

## Why not a plain verify manifest
A manifest cannot say "the wet face" of an STL (an STL has no face numbers, and no box holds a curved 6 mm skin). `run.py` hands the faces over as functions.

## Netgen and these STLs
Five of the seven pieces tried as exported crash the mesher (abort or segfault). `run.py` first removes edges shorter than 0.03 to 0.3 mm, trying six values (volume changes by under 0.04 % at 0.1 mm).
At 0.1 mm, 22 of 53 pieces still crash at 12 or 8 mm; A1, BASE, C7, D1, KA1, KA6, KB4, KC1, KC2, KC5 and KD5 crash with every value tried. So the two shoulder keys KC2 and KC5 are NOT checked here.

## Buckling rows that fail on the mesh, not on the part
KB3, KC4 and C8 have thin slivers left by the exporter. The lowest "buckling" shape is a wrinkle of one sliver and keeps falling as the mesh gets finer, so the mesh rows fail and the verdict is "not settled".
