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

## 21 Dec 2026: cowhide G band without strips, collar across the band

Simulation only. Nothing was built or measured. Code is in `fabric_calib.cowhide_G_band`, `fabric_calib.cloth_cantilever`,
`sim_xpbd.Cloth(bending="quadratic", G=...)` and `phlasma/garment/collar_stand.py`. The data are in `fabric_data.json`
(12 new sourced entries, plus a new `derived` list). The report is `examples/cad/ikiya/reports/collar_band.md`, and
the tests are in `tests/test_fabric_calib.py` (16 tests, about 90 s).

### The band

Roh 2020 is still unreadable. The sagepub PDF and full text return 403. Europe PMC has no record of it. OpenAlex,
Semantic Scholar and Unpaywall list only the publisher PDF, CORE has no download, and Wayback has no snapshot.

Instead the band is built as **G = k E t^3 / 12**. Each input is labelled:

| Input | Value | Label | Source |
|---|---|---|---|
| E, initial tensile modulus, veg-tan bovine 1.56-1.86 mm | 24.1-53.0 MPa, median 32.1 | sourced | Dietrich 2021 Table 1, https://doi.org/10.3390/ma14081894 |
| G and ITM on the same 25 x 120 mm strips, goat nappa 0.6 +- 0.1 mm | G 96-124 mN*mm; ITM 6.9-11.5 N/mm | sourced | Phebe et al. 2012, JALCA 107:78, Table I, eq. 1 G = W (L/2)^3, https://journals.uc.edu/index.php/JALCA/article/download/3387/2638/3858 |
| k = G / (ITM t^2 / 12) | 0.325-0.495 per row at 0.6 mm; band 0.24 (0.7 mm) / 0.42 (mean) / 0.71 (0.5 mm) | derived | the two rows above |
| k transfers from goat nappa to veg-tan cowhide | - | **ASSUMED** | - |

Theory check on k. A bimodular beam (compression modulus r times tension modulus) has k = 4r / (1 + sqrt r)^2. This
is derived in the code and checked against a numerical integral. k = 0.24-0.71 corresponds to r = 0.10-0.53. That
is what you expect from a fibre network that buckles more easily than it stretches, and it is why the homogeneous
plate E t^3/12 (k = 1) is only a ceiling.

The band in N*m. Bending lengths are at 1.13 / 0.78 kg/m^2.

| t mm | G_lo | G_mid | G_hi | plate ceiling | c at G_lo, cm | c at G_hi, cm |
|---|---|---|---|---|---|---|
| 1.0 | 4.79e-4 | 1.11e-3 | 3.15e-3 | 4.42e-3 | 3.5 / 4.0 | 6.6 / 7.4 |
| 1.3 | 1.05e-3 | 2.45e-3 | 6.92e-3 | 9.70e-3 | 4.6 / 5.2 | 8.6 / 9.7 |
| 1.5 | 1.62e-3 | 3.76e-3 | 1.06e-2 | 1.49e-2 | 5.3 / 6.0 | 9.9 / 11.2 |
| 2.0 | 3.83e-3 | 8.91e-3 | 2.52e-2 | 3.53e-2 | 7.0 / 7.9 | 13.2 / 14.9 |

The band is a factor 6.6 wide. That width is honest: the k spread and the E spread multiply. Memon 2021's sheep values
(94-125, read as mN*mm) fall inside the same formula's band at 0.64 mm. At 0.96 mm they fall below it, and Memon's
values do not rise with thickness, so they are only a weak cross-check.

### Linear bending in the main sim

`Cloth(..., bending="quadratic", G=G)` builds `QuadraticBending` per hinge with G times the smallest `stiff` factor
of the hinge's vertices. `Cloth.step` then projects it after the distance colours on every iteration, and the cross
springs are made inert. The default is `bending="cross"`, which is byte-for-byte the old behaviour. `GloveCloth.step`
is unchanged and cross-only.

Validation: a clamped strip through `Cloth.step` (`cloth_cantilever`: h 10 mm, dt 1/960 s, 20 iterations,
damp 0.95). One factor, `CLOTH_Q_SCALE = 1.367`, was fitted once at lambda 8. It then predicts the exact elastica
without refitting:

| c cm (L = 10 cm) | lambda | elastica mm | raw G | G x 1.367 |
|---|---|---|---|---|
| 3.5 | 23.3 | 84.85 | +6.5 % | +2.5 % |
| 4 | 15.6 | 79.31 | +8.1 % | +1.8 % |
| 5 | 8.0 | 64.06 | (fit) | +0.4 % |
| 6 | 4.6 | 47.13 | +21 % | -0.8 % |
| 8 | 2.0 | 23.34 | +30 % | -0.0 % |

The raw model is soft because of its per-hinge (dihedral-like) energy. It acts like a plate with an effective
Poisson ratio of about 1/3 and lets a free strip go anticlastic. The static Newton model shows this too: the factor
needed at lambda 8 is 1.30 with membrane Et 4e4 N/m but only 1.06 with Et 4e6 N/m. A limp strip still hangs (drape test).

### Collar across the band

The collar geometry comes from the IKIYA reconstruction draft (alicanrowe-site `handoff/ikiya-reconstruction`). Its
neck seam is 457 mm (derived), its height is 70 mm at centre back falling to 52.5 mm at centre front, and the
draft calls the shape "assumed". The neck radius is 82 mm (place.py). The forward tilt of 15 deg is **ASSUMED**.

Criteria (chosen, not from a standard):

* CF free end: the top rotates at most 10 deg beyond its lean.
* CB: lambda at most Greenhill / 2. The code recomputes Greenhill as 7.8373.
* 3D: the top edge sinks at most 5 mm, and the ends spring out at most 10 deg.
* Too stiff: pushing 50 mm of the CF top edge 15 mm takes at most 2 N.

* **Strip model** (exact elastica, no ring support, conservative), at G_lo and 1.13 kg/m^2:

  | t mm | Result | CF rotation | Greenhill margin |
  |---|---|---|---|
  | 1.0 | fails | 14.0 deg | 0.99, buckles |
  | 1.3 | passes | 4.7 deg | 2.17 |
  | 1.5 | passes | 2.8 deg | 3.33 |
  | 2.0 | passes | 1.1 deg | 7.9 |

  The governing need is G >= 9.70e-4 N*m, so G_lo / need is 0.49, 1.08, 1.67 and 3.95.
* **3D ring** (`collar_3d`, Cloth.step, G x 1.367): the collar stands everywhere in the band, at every thickness.
  The top sinks 0.7-2.2 mm and the ends spring out 2.9-8.2 deg. The deformation is almost entirely spring-back from
  wrapping a flat-cut band round the neck; with g = 0 it differs by 0.1 deg. Gravity barely matters while the ring is
  closed.
* **Fix where the strip fails (1.0 mm, or to widen the 1.3 mm margin):** bond a second layer over the whole collar
  (glued or fused, no slip). That gives 8 G at 2x the mass, so lambda falls to 1/4. At 1.0 mm this gives a CF
  rotation of 2.3 deg and a Greenhill margin of 3.95, and a chin force of 0.39 N at G_hi. At 1.3 mm the bonded
  collar gives a CF rotation of 1.0 deg, a Greenhill margin of 8.7 and a chin force of 0.86 N, and in 3D the ends
  flare 8.2 deg (limit 10). A second layer stitched only at the edges gives **no** gain, because lambda is unchanged.
  Do not laminate 2.0 mm: its chin force is 3.1 N, over the 2 N limit.

What this does not cover: leather creep and body heat, wear and softening, the neckline itself being soft (it is
pinned here), the lining and the seam-allowance band at the foot (both would stiffen the collar), and the
assumption that k transfers. A measured strip would replace the whole k x E band with one number.
