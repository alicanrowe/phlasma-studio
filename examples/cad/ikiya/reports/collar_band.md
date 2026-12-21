# IKIYA stand collar across the cowhide bending band

Simulation only. Nothing was built, toiled or measured. Compiled 21 Dec 2026.

Numbers: `collar_band.json`, which is regenerated in about 80 s by
`PYTHONPATH=. python -m phlasma.garment.collar_stand`. Method and sources:
`docs/benchmarks/fabric_calib.md`, section "21 Dec 2026".

## Inputs

| Input | Value | Label |
|---|---|---|
| Flexural rigidity G | k E t^3/12. E = 24.1-53.0 MPa (Dietrich 2021, sourced). k = 0.24-0.71 (Phebe 2012 goat nappa, derived). k carried over to cowhide (ASSUMED) | derived band |
| Areal mass | 0.78-1.13 kg/m^2 (Compte 2022 density x 1.3 mm .. Dietrich 2021 L2 back) | sourced band |
| Collar | Neck seam 457 mm. Height 70 mm at CB, 52.5 mm at CF. Neck edge drops 12 mm at the ends | from the reconstruction draft, whose shape is itself assumed |
| Neck | Radius 82 mm (place.py). Tilted forward 15 deg | radius from code; tilt ASSUMED |
| Thickness | IKIYA shell assumed 1.3 mm (ikiya_materials.md). Owner's Soft Condor stock 1.8-2.0 mm (project memory, Feb 2026 order) | inputs |

## Criteria (chosen here)

* The CF free end may rotate at most 10 deg beyond its lean.
* At CB, lambda may be at most Greenhill / 2 (a factor 2 on G).
* In 3D, the top edge may sink at most 5 mm and the ends may spring out at most 10 deg.
* Too stiff: pushing 50 mm of the CF top edge 15 mm out may take at most 2 N.

## Results at G_lo with the heaviest mass, 1.13 kg/m^2

| t mm | G_lo N*m | Strip CF rotation, deg | CB Greenhill margin (need 2) | G_lo / G needed | 3D sink mm / flare deg | Verdict |
|---|---|---|---|---|---|---|
| 1.0 | 4.79e-4 | 14.0 | 0.99 | 0.49 | 0.7 / 2.9 | strip FAILS; the ring holds |
| 1.3 | 1.05e-3 | 4.7 | 2.17 | **1.08** | 0.7 / 3.0 | passes, thin margin |
| 1.5 | 1.62e-3 | 2.8 | 3.33 | 1.67 | - | passes |
| 2.0 | 3.83e-3 | 1.1 | 7.9 | 3.95 | 0.9 / 3.6 | passes |

At G_hi with the lightest mass, the stiff end:

* **Single layer:** the chin force is at most 0.39 N (2.0 mm). In 3D the flare is 3.9, 5.5 and 8.1 deg at 1.0, 1.3
  and 2.0 mm. All pass.
* **Bonded double layer:** 0.39 N and 6.9 deg at 1.0 mm. 0.86 N and 8.2 deg at 1.3 mm (flare margin 1.22).
  **3.1 N at 2.0 mm, which fails the too-stiff criterion.**

## Design call

* **1.3 mm (IKIYA shell):** it stands on its own across the band. The ring holds it easily. The free-end strip, the
  worst case, has G_lo 8 % above need at the heaviest mass, or 30 % with mass taken as density x thickness
  (0.94 kg/m^2). If that margin is too thin, bond a second 1.3 mm layer over the collar (a full glued or fused lining
  of leather, not only edge-stitched). That gives G_lo 8.4e-3 N*m, a strip margin of 8.7 on Greenhill, and in 3D a
  flare of 8.2 deg (limit 10) at G_hi.
* **1.0 mm:** the single layer fails the strip check. Bond a second layer; it passes on both ends.
* **1.8-2.0 mm Soft Condor:** single layer, no stiffener, margin 3.95 at 2.0 mm. Do not laminate.
* An edge-stitched, unbonded second layer adds nothing against self-weight, because G and mass both double.
* The old "30x bend stiffness" collar factor was compensating for the cross-spring artefact (section 3). It is not
  needed with linear bending.

## Limits

The band is derived, not measured: the k transfer is assumed and the band is 6.6x wide. The criteria limits and the
neck tilt are chosen. Not modelled: creep, heat and wear softening, a soft neckline (it is pinned here), the lining
and the seam-allowance stiffening (both help), and the anticlastic softness of the 3D model, which is calibrated on
strips only.
