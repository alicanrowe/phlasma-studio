# solid_modal accuracy report (simulation only, nothing built)

`phlasma.cad.solid_modal`: Netgen tet mesh -> 10-node tetrahedra with mid-edge nodes on the CAD surface, consistent mass (integrated exactly: order 4 straight, 7 curved) -> K phi = w^2 M phi by
shift-invert Lanczos with a Sturm count, or LOBPCG + pyamg on large models. It replaces the 17 Dec 2026 `solid_fea_eigen` (section 7). Measured 1 Jan 2027, Python 3.13, one thread, on a 4-core
machine shared with other jobs (load 4 to 8). `tests/test_solid_modal.py` (73 tests, 55 s) re-runs the cases, except the rows marked
"not in the test". All sources below were read on 1 Jan 2027. The NAFEMS books themselves were not read; targets are as quoted by the vendors.
Material in every case: E 200 GPa, nu 0.3, 8000 kg/m3. These tables give the raw finite element values, not the lowered ones a check judges (section 8). No tolerance was tuned to a result; errors are (ours / published - 1).

## 1. NAFEMS FV32, cantilevered tapered membrane (modes 1 to 6)

10 m long, 5 m wide tapering to 1 m, 0.05 m thick, root fixed, w = 0. Run as a real solid: half the thickness on a symmetry plane.
Target: https://ceae-server.colorado.edu/v2016/books/bmk/ch04s04anf22.html (Abaqus Benchmarks Guide 4.4.7, row "NAFEMS"); same six values at
https://2021.help.altair.com/2021/hwsolvers/os/topics/solvers/os/cantilevered_tapered_membrane_fv32_r.htm (OS-V: 0440). The current Altair
page (help.altair.com, OptiStruct 2026) prints other numbers under "closed form" (44.61, 131.120, 162.813, 250.666, 392.555, 393.157); not used.

| mode | published (Hz) | maxh 1000, 4 797 dofs | error | maxh 500, 8 043 dofs | error |
|---|---|---|---|---|---|
| 1 | 44.623 | 44.65 | +0.07 % | 44.65 | +0.05 % |
| 2 | 130.03 | 130.24 | +0.16 % | 130.07 | +0.03 % |
| 3 | 162.70 | 162.88 | +0.11 % | 162.82 | +0.07 % |
| 4 | 246.05 | 246.98 | +0.38 % | 246.17 | +0.05 % |
| 5 | 379.90 | 384.00 | +1.08 % | 380.37 | +0.12 % |
| 6 | 391.44 | 391.99 | +0.14 % | 391.74 | +0.08 % |

## 2. NAFEMS FV52, simply supported "solid" square plate (modes 1 to 10)

10 x 10 x 1 m, w = 0 on the four bottom edges only. Modes 1 to 3 are the in-plane rigid-body motions: found as 3, below 1e-6 of mode 4.
**Two reference sets are in print:**
A = https://ansyshelp.ansys.com/public/views/secured/corp/v261/en/ans_vm/Hlp_V_VMC5.html (Ansys VMC5; same numbers, called "closed form", at
https://help.altair.com/hwsolvers/os/topics/solvers/os/simply_supported_soid_square_plate_fv52_r.htm, and at https://help.autodesk.com/cloudhelp/ENU/Fusion-Simulate/files/GUID-1ECFF5CF-9936-4E2F-BFEA-FED0D51E8140.htm, Autodesk Fusion, which cites
Davies, Fenner and Lewis, "Background to Benchmarks", NAFEMS 1992; Altair's 2019-2022 pages give 265.81 Hz for mode 7, which no other source repeats);
B = https://ceae-server.colorado.edu/v2016/books/bmk/ch04s04anf25.html (Abaqus Benchmarks Guide 4.4.10, row "NAFEMS").

| maxh (mm) | dofs | mode 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|
| published A | | 45.897 | 109.44 | 109.44 | 167.89 | 193.59 | 206.19 | 206.19 |
| published B | | 44.092 | 106.66 | 106.66 | 156.23 | 193.58 | 200.13 | 200.13 |
| 2000 | 1 272 | 45.007 | 110.71 | 110.92 | 170.02 | 193.73 | 206.30 | 206.31 |
| error vs A | | -1.94 % | +1.16 % | +1.36 % | +1.27 % | +0.07 % | +0.05 % | +0.06 % |
| error vs B | | +2.07 % | +3.80 % | +4.00 % | +8.83 % | +0.08 % | +3.08 % | +3.09 % |
| 1250 | 2 787 | 44.348 | 107.61 | 107.78 | 163.37 | 193.62 | 204.45 | 205.04 |
| error vs A | | -3.37 % | -1.68 % | -1.52 % | -2.70 % | +0.02 % | -0.84 % | -0.56 % |
| error vs B | | +0.58 % | +0.89 % | +1.05 % | +4.57 % | +0.02 % | +2.16 % | +2.45 % |
| Abaqus' own C3D10 (page B) | | 44.348 | 107.73 | 107.73 | 163.58 | 193.63 | 204.74 | 205.10 |
| 1000 | 4 695 | 44.089 | 106.73 | 106.75 | 161.27 | 193.60 | 201.57 | 202.01 |
| error vs A | | -3.94 % | -2.48 % | -2.46 % | -3.95 % | +0.01 % | -2.24 % | -2.03 % |
| error vs B | | -0.01 % | +0.06 % | +0.08 % | +3.22 % | +0.01 % | +0.72 % | +0.94 % |
| 667 (not in the test) | 10 368 | 43.730 | 105.60 | 105.66 | 158.64 | 193.60 | 198.57 | 199.31 |
| 500 (not in the test) | 18 927 | 43.491 | 104.82 | 104.85 | 156.81 | 193.59 | 196.35 | 197.11 |
| 333 (not in the test) | 75 903 | 43.064 | 103.05 | 103.07 | 153.00 | 190.99 * | 191.97 * | 193.59 * |

`*` sorted by frequency; the plate pair has dropped below the in-plane mode at 193.59 Hz. At 500 mm the errors on mode 4 are -5.2 % (A) and -1.4 % (B).

**This case does not converge, and that is the physics, not the solver.** A support on a line of a 3D solid has a logarithmic singularity:
the finer the mesh, the softer the edge, with no limit. So agreement with A on the 2000 mm mesh and with B on the 1000 mm mesh are partly
accidents of mesh size; the vendors' own results scatter the same way (Abaqus C3D10 +0.6 to +4.7 % on B, C3D20 up to +8.2 %; Ansys Tet10 -3.0 %
on mode 4 of A). The fair like-for-like test is the same element at a similar mesh: our 1250 mm row is within 0.2 % of Abaqus' C3D10 row (read
17 Dec 2026 at https://docs.software.vt.edu/abaqusv2025/English/SIMACAEBMKRefMap/simabmk-c-fv52.htm, and again on page B). Mode 8 (in-plane, does not feel the support) is the clean test: 193.59 Hz at every mesh. Section 4 repeats the plate with
supports on whole faces, which does converge. A check whose fixes use `"on": "points"` says this in its `assumes` text.

## 3. NAFEMS FV42, thick hollow sphere, uniform radial vibration (radial modes 1 and 2)

Radii 1.8 and 6 m, run as a 3D octant with three symmetry planes, 40 modes, the radial ones picked by mode shape (> 98 % radial motion).
Target: https://ceae-server.colorado.edu/v2016/books/bmk/ch04s04anf24.html (Abaqus Benchmarks Guide 4.4.9). That page gives only the 4.2 m
thickness; the radii are confirmed by the closed form (spherical Bessel functions, in the test), which returns 369.94, 838.03, 1451.19, 2116.96, 2795.81
against the published 369.91, 838.03, 1451.2, 2111.7, 2795.8. Published mode 4 is 0.25 % off the closed form, so it looks like an error in print.

| maxh (mm) | mode 1 (369.91) | error | mode 2 (838.03) | error |
|---|---|---|---|---|
| 1400 | 371.73 | +0.49 % | 846.38 | +1.00 % |
| 700 | 370.10 | +0.05 % | 838.31 | +0.03 % |
| 500 (not in the test) | 370.00 | +0.02 % | 838.18 | +0.02 % |

With straight-sided tets (before the curved elements of section 8) mode 1 was +2.12, +0.85 and +0.35 % on the same meshes: the faceted bore. Radial modes 3 to 5 were not run in 3D.

## 4. Free and simply supported square block, published 3D Ritz solution (Narita 1996)

a x a x c with a/c = 2, nu 0.3, W = w a^2 sqrt(rho c / D0). Target: Y. Narita, Materials Science Research International 2-2 (1996) 105, Table 2,
"Present" rows (the paper's own reference for the simply supported rows is the exact 3D solution of Srinivas et al. 1970):
https://eprints.lib.hokudai.ac.jp/dspace/bitstream/2115/92327/3/MSRI2-2_105-110.pdf. Completely free: 6 rigid-body modes found, first five elastic modes:

| a / maxh | dofs | W1 (8.780) | W2 (12.52) | W3 (14.96) | W4 (16.07) | W5 (17.03) |
|---|---|---|---|---|---|---|
| 4 | 1 173 | 8.901, +1.38 % | 12.602, +0.66 % | 15.110, +1.01 % | 16.102, +0.20 % | 17.079, +0.29 % |
| 6.7 | 5 574 | 8.795, +0.17 % | 12.525, +0.04 % | 14.981, +0.14 % | 16.077, +0.04 % | 17.037, +0.04 % |
| 10 (not in the test) | 12 960 | 8.784, +0.05 % | 12.518, -0.02 % | 14.968, +0.05 % | 16.074, +0.02 % | 17.033, +0.02 % |

(The fifth is a double mode here; the paper lists it once.) Simply supported on the four side faces (tangential and z held):
W = 12.426 and 18.210 published; ours 12.576 (+1.21 %) and 18.231 (+0.11 %) at a/4, 12.440 (+0.12 %) and 18.213 (+0.02 %) at a/6.7.
These are our modes 1 and 4; modes 2 and 3 are an in-plane shear pair the paper does not list.

## 5. Clamped cantilever, with and without a tip mass (closed form, derived here)

200 x 20 x 10 mm bar. Reference: Timoshenko beam with Cowper's k = 10 (1 + nu) / (12 + 11 nu), solved exactly in the test.

| mode | closed form (Hz) | maxh 10, 2 073 dofs | error | maxh 5, 11 208 dofs | error |
|---|---|---|---|---|---|
| 1st bending, thin way | 201.53 | 203.14 | +0.80 % | 202.66 | +0.56 % |
| 1st bending, wide way | 400.72 | 402.77 | +0.51 % | 402.27 | +0.39 % |
| 2nd bending, thin way | 1248.46 | 1259.81 | +0.91 % | 1256.04 | +0.61 % |
| 2nd bending, wide way | 2403.12 | 2417.04 | +0.58 % | 2412.83 | +0.40 % |
| 3rd bending, thin way | 3433.58 | 3473.36 | +1.16 % | 3458.15 | +0.72 % |
| 0.5 kg spread on the tip face, thin / wide | 74.07 / 147.57 | 74.53 / 148.16 | +0.63 / +0.40 % | 74.39 / 148.02 | +0.44 / +0.30 % |
| 0.5 kg body 30 mm beyond the tip, with inertia | 61.21 / 122.16 | 61.54 / 122.58 | +0.54 / +0.35 % | 61.44 / 122.48 | +0.38 / +0.26 % |

The remainder is the fully clamped root (it also stops Poisson contraction, which beam theory ignores; same +0.56 % as the static case).
Effective mass of mode 1: 61.1 % against 61.3 % for an Euler beam; axial mode 80.8 % against 8/pi^2 = 81.1 %.

## 6. Solvers

The direct route is chosen by the largest separator of a nested dissection of the mesh (at most 2 500 unknowns), not by the total: a thin sheet with
100 000 unknowns is cheap to factor, a cube is not. Thin parts use minimum degree order, bulky ones the dissection itself. Load on the machine: 2 to 3.

| case | unknowns | largest separator | Lanczos + Sturm | LOBPCG + pyamg |
|---|---|---|---|---|
| bulky block, free, 10 elastic modes | 43 200 | 2 175 | 41 s | 35 s |
| the same, finer | 78 339 | 3 114 | 103 s | 49 s (chosen) |
| bent 2 mm sheet with a 1 mm bend radius, 6 modes | 47 148 | 642 | 5 s | stalls, then 115 s in all before this rule |
| the same, second mesh | 105 429 | 1 068 | 37 s | not run |

The whole check of that bent sheet takes 55 s; it took 318 s when the number of unknowns alone made the choice. Both routes give the same frequencies to
all printed digits. Largest residual: 4e-7 (Lanczos), 6e-6 (LOBPCG); limit 1e-4.

## 7. Cross-check against the older solver, same meshes

The 17 Dec 2026 `solid_fea_eigen` was written independently (own assembly of M, default-ordered SuperLU, other shift, no Sturm count). Both were
run on identical meshes on 1 Jan 2027 (scratch script, not in the test). Largest relative difference over the elastic modes compared:

| case | dofs | modes | old vs Lanczos | old vs LOBPCG | largest rigid-body / first elastic, old and new | time old / Lanczos / LOBPCG |
|---|---|---|---|---|---|---|
| cantilever 200 x 10 x 10 mm, maxh 5 | 13 263 | 6 | 1.3e-10 | 9.8e-11 | none | 1.2 / 1.2 / 4.9 s |
| the same bar, free | 13 263 | 6 | 1.8e-12 | 2.5e-12 | 2.4e-6, 2.7e-6 | 1.0 / 1.3 / 4.7 s |
| FV52, maxh 2000 | 1 272 | 7 | 1.2e-13 | 1.1e-13 | 1.8e-7, 2.3e-7 | 0.3 / 0.3 / 0.5 s |
| FV52, maxh 1250 | 2 787 | 7 | 1.4e-13 | 3.1e-13 | 2.7e-7, 2.4e-7 | 0.4 / 0.4 / 1.1 s |
| real part: `examples/mech/stinger_r14/cnc/geneva_hub.step`, 6061, free, maxh 3 | 81 561 | 6 | 9.3e-13 | 9.4e-13 | 1.5e-7, 1.8e-7 | 200 / 77 / 51 s |

The sums of effective mass fraction agree to 4e-9 or better. This shows that assembly and eigensolvers agree; both share the mesh, the element and
the stiffness form, so it is not evidence about the physics. The older report rejected LOBPCG after wrong frequencies on the coarse FV52 plate;
with the rigid motions deflated exactly it is right there (row 3, and in the test).

Its bar cases are kept with their original limits (200 x 10 x 10 mm, 7850 kg/m3, Euler-Bernoulli closed form):

| case | closed form (Hz) | maxh 10 | error | maxh 5 | error |
|---|---|---|---|---|---|
| cantilever, 1st bending pair | 203.85 | 204.98 / 205.19 | +0.56 % | 204.21 / 204.21 | +0.18 % |
| cantilever, 2nd bending pair | 1277.5 | 1271.3 / 1273.3 | -0.48 % | 1265.3 / 1265.3 | -0.95 % |
| free bar, 1st bending pair | 1297.1 | 1286.7 / 1287.3 | -0.80 % | 1285.7 / 1285.7 | -0.88 % |

Mode 2 and the free bar sit below Euler-Bernoulli because that formula leaves out shear and rotary inertia; section 5 uses Timoshenko instead.
Effective mass of mode 1 at maxh 5: 0.6116 against 0.6131 from the Euler-Bernoulli mode shape.

## 8. What a check does against a falsely high frequency

Found by review on 1 Jan 2027: an 80 x 20 x 8 mm steel plate with two R8 holes that leave a 0.4 mm web, root clamped, passed at 167.8 Hz. A straight
tet beside a hole fills part of it and thickens the web, and the second mesh left the web as coarse as the first, so the two agreed.
Reference: 62.5 Hz with a 0.2 mm local mesh at the web (91 389 unknowns; 63.5 Hz at 0.4 mm); 60.2 Hz for a beam-theory hinge. Now:

- elements are curved, and Netgen's curvature rule is tightened with the mesh;
- the second mesh is refined where the first one's modes store their energy, and must be at least 15 % finer there and have 1.5 x the elements;
- while the change is above the limit, up to three more meshes follow (none after one of 60 000 unknowns);
- the judged value is the finest one moved down by its last change.

| maxh -> refine (mm) | meshes' frequency settles to | judged | verdict on the mesh row |
|---|---|---|---|
| 12 -> 8 | 65.1 Hz (7 125 unknowns) | 58.6 Hz | fails, 9.1 % |
| 8 -> 5 (in the test) | 65.1 Hz (8 733 unknowns) | 61.9 Hz | passes, 4.7 % |
| 5 -> 3.3 | 64.6 Hz (26 979 unknowns) | 63.2 Hz | passes, 2.2 % |

In the last row the judged value is still 1.1 % above the reference: the correction is an estimate, not a bound.

## 9. Half models

With `"symmetry": true` every combination of symmetric and antisymmetric supports on the flagged planes is solved and the lowest mode judged.
200 x 10 x 40 mm plate clamped at one end: whole part 206.1 Hz, half cut at mid-thickness 205.8 Hz (antisymmetric); the symmetric half alone gives
794.8 Hz. An eighth of the free block of section 4 returns the 6 rigid-body motions and all five published modes within 0.5 %.

## Known limits

- No preload or stress stiffening, no damping, no contact; supports are perfectly stiff. Bolted joints lower real frequencies.
- On the iterative route "no mode missed" is strong evidence (residuals plus a deflated search), not proof; the check row says which it was.
- Point and edge supports have no mesh limit in 3D (section 2). The 5 % convergence row does not catch that slow drift; fix faces instead.
- Frequencies converge from above; the judged value is corrected by the last mesh change, which can leave 1 % or so (section 8). Leave margin near a limit.
- An STL stays as faceted as it is, and a curved element that would fold is left straight (`straightened_elements` counts them). One isotropic material per part.
- A `box` or `near` selector picks whole boundary triangles, so the held area, and the frequency with it, can shift by a percent or two between meshes.
- A symmetry cut must lie square to an axis (supports act along x, y, z); a turned one is recognised up to 10 degrees and refused. At most 3 planes.
  Attached masses: give the share that sits on the modelled half. A face held only along its two tangents (an antisymmetry cut) is not asked about.
- Several solids in one file are welded where they touch; the spec must say `"bonded": true`.
- Nearly incompressible material (nu 0.4999 and above) fails the residual row: rejected, not misjudged.
- An attached body (`at`) follows the average motion of its face and adds no stiffness: real motors stiffen the face, so this errs low,
  which is safe for `min_hz` but can shift a mode past an `avoid` band.
