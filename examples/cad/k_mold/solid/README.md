# K mold: panel stiffness, buckling, seams and key supports on the real STL pieces

Simulation only, nothing built. This is not a verdict on the mold.

    REV=/path/to/concrete-mold-casting/examples/k-concrete-vessels/rev-e
    PYTHONPATH=. python examples/cad/k_mold/solid/run.py --mold $REV/stl/k-mold-reve-assembled-stl.zip --job $REV/k_mold_reve.job.json --out /tmp/k_mold_solid

`--mold` (or `PHLASMA_KMOLD`) is the folder or zip with the pieces in their ASSEMBLED position; `--job` (or `PHLASMA_KMOLD_JOB`) the mold job. The STLs are not in this repo and must not be: it is public.
Bolt places, grips and the seam planes are read from `bolt_schedule.csv` next to the job (`--bolts`), rows with use "bolt" only: a pull hole holds nothing. Seam gaps are measured on the STLs. So a moved
bolt needs no edit here. About 4 hours with one process, up to 9 GB for the largest core pieces.

* **Load**: 2283 kg/m3 filled to z 489 (the job), pressed on every face that looks at the 19 mm wall gap, found as `mold_fea` finds it. The resultant agrees with `reports/mold_fea.json` within 2 %.
* **Held**: shell pieces under the washers of their bolts; core pieces also where the push presses them on a neighbour less than 0.15 mm away. Side seams are cut 0.1 mm apart and taped, so they count as closed;
  keys are cut 0.2 mm apart and not taped, so they do not. `mold_fea` counts everything within 0.6 mm as glued, also faces that look away from the push.
* **Material**: E 1500 MPa (`mold.py`, `mold_fea.py`); `moldcheck.py` has 2000, which gives 3/4 of the movement and the same stress. Panel limits 10 MPa and 1.9 mm (`mold.py` panel_fix); printed strength 50 MPa
  (`moldcheck.py` print_flex_mpa), used as "yield" in the buckling and bolted rows only.
* **Seams**: "bolts stiff, no preload" holds the washer faces still (snug bolts); "450 N preload" presses with exactly 450 N (`moldcheck.py` thread_pullout_n) and lets the washers move. The value is the widest place
  where no part of the flange width is closed. 0.1 mm is MY CHOICE. Pressure inside an opened gap, clay and print warp are not in it.
* **support**: the clamp that each bolt across the push needs to hold the key's inward push by friction 0.2. 450 N as the limit is MY CHOICE.
* **rests**: a neck key hung on its two bolts as on a hinge, swinging until its bottom lands on the key below.
* **bolted**: PROVISIONAL, `solid_bolted_fe` has open findings.

## KD2
The sides of KD2 are 0.2 mm from their neighbours and look away from the push, so they never stop it. What holds it is two bolts and its bottom, 0.16 mm above KC2. Hung on the bolts it swings until it lands there:
0.30 mm and 1.0 MPa. Clamped at the bolts alone it would bend 1.5 mm, but it lands first. 0.01 mm (`mold_fea`) needs the sides glued.
KD5, its mirror place, has 30 % more material and the same load; its mesh is too large for the contact solver, so it is not checked.

## Meshing these STLs
`run.py` first lets Netgen try, each time in its own process, with edges shorter than 0.03 to 0.3 mm removed. All eleven core pieces used here, D3 and BASE still crash it. Those go to fTetWild (pytetwild, MPL 2.0, optional:
`pip install --no-deps --target DIR pytetwild`, then `PHLASMA_TETWILD=DIR`), which keeps the surface within 0.15 mm.

## Buckling rows that fail on the mesh, not on the part
Where thin slivers from the export are left, the lowest "buckling" shape is a wrinkle of a few elements and the check says so. KC4, C8 and D4 fail that way, the last two with both meshers; the concrete stretches those two, so buckling is not expected.
KB3's finer mesh takes 50 minutes to make and then needs more than 15 GB, so that row does not finish here.

## Why not a plain verify manifest
A manifest cannot say "the wet face" of an STL (an STL has no face numbers, and no box holds a curved 6 mm skin). `run.py` hands the faces over as functions.
