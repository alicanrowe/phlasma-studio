# Fabric bending calibration (leather): sourced data, the Peirce cantilever, and fitting the XPBD sim

Simulation only. Nothing built. Compiled 17 Dec 2026. Code: `phlasma/garment/fabric_calib.py`, CLI `tools/fabric_calib.py`,
data `phlasma/garment/fabric_data.json`, judge `tests/test_fabric_calib.py` (8 tests, about 30 s on CPU), raw table
`docs/benchmarks/fabric_calib_table.json`.

## 1. What is sourced and what is missing

Sourced (each entry in `fabric_data.json` has its URL, date, table and a note):

| Material | t mm | Property | Value | Source (table) |
|---|---|---|---|---|
| Bovine, veg-tanned (Simmental L1/L2, zebu L3), back/flank/axilla | 1.56-1.86 | Young's modulus (initial slope, ISO 3376, mean of long. + trans.) | 24.1-53.0 MPa (back 39.9-53.0) | Dietrich et al. 2021, Materials 14:1894, Table 1, https://doi.org/10.3390/ma14081894 |
| same | 1.56-1.86 | areal mass | 881-1130 g/m^2 (printed "g/cm2", only consistent as g/m^2) | same, Table 1 |
| Bovine, synthetic (chrome-free) tannage L4 | 1.35-1.42 | Young's modulus | 33.1-34.3 MPa | same, Table 1 |
| Cowhide, chrome-tanned, shoe upper | 1.66 | tensile strength perp / parallel to backbone | 7.8 / 14.8 MPa | Marcinkowska & Zielinska 2018, JALCA 113:163, Table II |
| same | 1.66 | elongation at break perp / parallel | 68 / 37 % | same |
| Bovine chrome-tanned crust, non-milled / milled | 1.2 | Young's modulus | 29.8 / 16.9 MPa | Liu et al. 2007, JALCA 102:191, Table 1 (older than 5 years) |
| Sheep garment, chrome-tanned (15 skins) | 0.7-0.8 | Young's modulus perp (0 deg) / parallel (90 deg) | 11.28 / 22.02 MPa | Ork Efendioglu 2024 preprint, Table 4, https://doi.org/10.21203/rs.3.rs-5287129/v1 |
| Grain bovine, chrome crust (fatliquored) | - | apparent density (ISO 2420:2017) | 600-720 kg/m^3 | Compte et al. 2022, JALCA 117:480, Table IV |
| Sheep garment, chrome / veg | 0.64-0.96 | flexural rigidity (IS 6490 cantilever) | 94-125 "mN/mm" (units ambiguous) | Memon et al. 2021, Materials 14:4553, Table 3 |

Missing (listed under `gaps` in the JSON, never filled in):

* **Bending rigidity or bending length of 1.0-2.0 mm cowhide, veg- or chrome-tanned. Not found in any readable source.**
  The best lead is Roh 2020 (KES-FB2 bending B for natural leathers, doi 10.1177/1558925020968825, CC BY). The
  publisher blocked downloads from this environment, so no numbers were taken from it.
* Cowhide modulus parallel vs across the backbone. Cowhide has strength and elongation by direction only, and the
  modulus ratio (about 2x) is measured on sheep only.
* Poisson's ratio. A lead is Kabeer et al. 2013, J. Mater. Sci., but no numbers were retrieved. In-plane shear and
  compression stiffness: nothing found.

Derived for the sim (not stored as data): a 1.3 mm veg-tan hide at Dietrich's 0.68 g/cm^3 weighs about 0.9 kg/m^2.
Grain chrome at 600-720 kg/m^3 gives 0.78-0.94 kg/m^2. With E = 24-53 MPa, the membrane stiffness E*t is
3.1e4-6.9e4 N/m. **The bending rigidity of the IKIYA leather has to be measured**, because the plate formula
E t^3/12 does not hold for a layered hide (grain over corium) and nothing published covers it.

## 2. Theory checks (exact heavy elastica)

The elastica is solved by shooting, with an RK45 integrator at rtol 1e-10:

* At a 41.5 deg tip chord, c/O comes out as 0.49991. ASTM D1388 option A uses c = O/2, so the difference is
  0.02 % (the test allows 1 %).
* At L = 2c the chord angle is 41.487 deg.
* Peirce's 1930 closed form gives 0.5093 at 41.5 deg, which is 1.9 % from the exact elastica. It is an
  approximation; the test allows 2 %.
* For small deflections the tip drop tends to lambda/8, the Euler-Bernoulli result.

## 3. What `bend_alpha` in sim_xpbd actually is (finding)

`bend_alpha` is the XPBD compliance of a distance constraint between the two vertices opposite each interior edge
(a "cross spring"). Two problems follow:

1. **Its energy is quartic in curvature.** The strain is C = -kappa^2 dx^4 / (24 d0), so the moment goes as
   kappa^3. That cannot match a linear bending rigidity G.
2. **Its gradient has no out-of-plane part at the flat state.** XPBD therefore cannot lift a sagging flat strip.

In the virtual cantilever (sim_xpbd.Cloth unchanged, L = 5 cm, h = 5 mm, dt = 1/480 s, 4 iterations), the tip
drop is 48.11 mm (96 % of L) at every bend_alpha from 1e-9 to 1e-3, and 48.62 mm at 1e-1. A leather with
c = L/2 should droop 32 mm. **bend_alpha cannot be calibrated to a measured G.** Today's collar stiffness comes
from other effects (contact, seams, dt), not from the leather.

## 4. The fix offered here: `QuadraticBending` (works next to sim_xpbd, which is not edited)

This is an XPBD constraint for the hinge-based quadratic bending energy of Bergou, Wardetzky, Harmon, Zorin and
Grinspun (2006), which uses the cotangent hinge operator also found in Grinspun et al. 2003, Discrete Shells.
Per hinge:

* K = sum c_i x_i (a vector constraint);
* compliance (A0 + A1) / G;
* the measured G [N*m] goes in directly;
* the 1/A factor makes the energy mesh-independent.

`step_with_bending` runs sim_xpbd's own predict, stretch and velocity kernels with this constraint, and turns the
cross springs off.

* On an exactly bent cylinder, discrete energy divided by continuum energy is 1.000 in the interior (h = 10 mm and
  5 mm, within 0.5 %). Free-edge rows add O(h/b).
* Mesh independence of the equilibrium (`static_cantilever`, Newton in float64, c = 5 cm, L = 10 cm, b = 25 mm):
  tip drop 69.52 mm at h = 5 mm and 69.54 mm at h = 2.5 mm, a 0.02 % difference (the test allows 1 %).
* Known model error: the energy penalises mean curvature only, so saddle shapes are held back only by stretching.
  The discrete strip comes out 8.5 % softer than the elastica at L = 2c (69.5 vs 64.1 mm), 9.6 % softer at
  c = 3 cm, and about 21 % softer at tiny deflections. The calibration below absorbs this.

## 5. Calibration curve (XPBD time stepping, areal mass 0.9 kg/m^2, b = 25 mm, L = 2c)

The fit returns a factor s. Passing G_in = s * G makes the XPBD tip drop equal the elastica drop for the measured G.
Drops are in mm.

| c (cm) | G (N*m) | elastica drop | model at equilibrium | h mm | dt | iters | XPBD drop, uncalibrated | s | calibrated drop | error |
|---|---|---|---|---|---|---|---|---|---|---|
| 3 | 2.38e-4 | 38.4 | 42.1 | 12 | 1/480 | 4 | 47.1 | 1.66 | 38.3 | -0.4 % |
| 3 | 2.38e-4 | 38.4 | 42.1 | 6 | 1/480 | 4 | 49.8 | unreachable (floor 43.5) | - | - |
| 3 | 2.38e-4 | 38.4 | 42.1 | 10 | 1/1440 | 4 | 45.9 | 1.56 | 38.3 | -0.4 % |
| 5 | 1.10e-3 | 64.1 | 69.5 | 12 | 1/480 | 4 | 88.4 | 4.48 | 64.4 | +0.5 % |
| 5 | 1.10e-3 | 64.1 | 69.5 | 6 | 1/480 | 4 | 92.2 | unreachable (floor 91.4) | - | - |
| 5 | 1.10e-3 | 64.1 | 69.5 | 10 | 1/1440 | 4 | 73.4 | 1.40 | 64.2 | +0.3 % |
| 7 | 3.03e-3 | 89.7 | 96.6 | 12 | 1/480 | 4 | 117.0 | unreachable (floor 104.8) | - | - |
| 7 | 3.03e-3 | 89.7 | 96.6 | 10 | 1/1440 | 4 | 102.8 | 1.57 | 89.3 | -0.4 % |

The judge fits c = 5 cm at the drape defaults (h = 12 mm, dt = 1/480 s, 4 iterations) and requires the result to
be within 1 % of the elastica.

How to read the table:

* At dt = 1/1440 s, s is 1.4-1.6 across bending lengths, so the calibration is nearly material-independent. That
  factor is mostly the saddle softness plus a little XPBD lag.
* At dt = 1/480 s, XPBD with 4 Gauss-Seidel iterations has a sag floor: even an infinitely stiff G sags. Stiff
  leathers (c = 7 cm) and finer meshes (h = 6 mm) cannot reach the target. The floor gets worse as the mesh gets
  finer, because more hinges have to pass the moment along with the same number of iterations.
* **To get a stiff collar, simulate it at dt of about 1/1440 s, or use more iterations, with QuadraticBending
  instead of bend_alpha.**

## 6. Reproduce

    PYTHONPATH=. python -m pytest tests/test_fabric_calib.py -q
    PYTHONPATH=. python tools/fabric_calib.py astm --overhang 0.10 --mass 0.9   # c = 4.999 cm, G = 110 mN*cm
    PYTHONPATH=. python tools/fabric_calib.py table --out docs/benchmarks/fabric_calib_table.json   # ~200 s

References: Peirce 1930 J. Textile Inst. 21 T377; ASTM D1388-18; Macklin, Mueller and Chentanez 2016 (XPBD, MIG);
Grinspun, Hirani, Desbrun and Schroeder 2003 (Discrete Shells, SCA); Bergou, Wardetzky, Harmon, Zorin and Grinspun
2006 (quadratic bending, SGP). Data sources are listed in section 1.
