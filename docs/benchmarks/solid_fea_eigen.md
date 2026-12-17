# solid_fea_eigen accuracy report: modal and linear buckling (simulation only, nothing built)

`phlasma.cad.solid_fea_eigen` (verbs `solid_modal`, `solid_buckling`): the solid_fea mesh, selectors and materials, 10-node
quadratic tetrahedra (scikit-fem P2), consistent mass, geometric stiffness from the static prestress. Eigenproblems are solved
with ARPACK shift-invert Lanczos (scipy `eigsh`) on a SuperLU factorisation; above 60 000 dofs the inner solves go to pyamg
smoothed aggregation + CG with a direct fallback. Numbers below come from `tests/test_solid_fea_eigen.py` (deterministic;
17 Dec 2026, Python 3.13, scipy 1.18.1, scikit-fem 12.0.2, 4-core CPU shared with two other jobs: whole test file 12 s).

## 1. Cantilever bar, natural frequencies

200 x 10 x 10 mm (MY CHOICE, L/h = 20), E 200 GPa, nu 0.3, rho 7850 kg/m^3, root face fully fixed. Reference: Euler-Bernoulli,
f_n = (beta_n L)^2 / (2 pi L^2) sqrt(E I / (rho A)), beta_n L from cos cosh = -1 solved in the test (1.8751, 4.6941).
Square section, so each bending mode is a degenerate pair (both shown).

| maxh (mm) | dofs | mode 1 (Hz) | EB 1 | error | mode 2 (Hz) | EB 2 | error | eigen time |
|---|---|---|---|---|---|---|---|---|
| 10 | 1 155 | 204.98 / 205.19 | 203.85 | +0.56 % | 1271.3 / 1273.3 | 1277.5 | -0.48 % | 0.1 s |
| 5 | 13 263 | 204.21 / 204.21 | 203.85 | +0.18 % | 1265.3 / 1265.3 | 1277.5 | -0.95 % | 2.3 s |

Mode 2 sits below Euler-Bernoulli, as expected: shear and rotary inertia (Timoshenko effects) grow with mode number at L/h = 20; the
3D solid includes them, the beam formula does not. First-mode effective mass fraction: 0.6116 against 0.6131 from the
Euler-Bernoulli mode shape (integrated in the test), -0.25 %.

## 2. Free-free bar

Same bar, nothing fixed. Six rigid-body modes come out below 0.004 Hz (< 3e-6 of the first elastic frequency); first elastic
pair 1285.7 Hz at maxh 5 against Euler-Bernoulli free-free (beta L = 4.7300 from cos cosh = 1) 1297.1 Hz: -0.88 %
(maxh 10: -0.80 %).

## 3. Euler buckling, fixed-free column

Same bar, root clamped, 1 N axial compression as a uniform traction on the free end, so the load factor is the critical load
in N. Reference P_cr = pi^2 E I / (2 L)^2 = 10 280.8 N.

| maxh (mm) | dofs | factor 1 / 2 (N) | error | factor 3 (N) | 9 P_cr | error |
|---|---|---|---|---|---|---|
| 10 | 1 155 | 10 339.7 / 10 353.1 | +0.57 % | 91 778 | 92 528 | -0.81 % |
| 5 | 13 263 | 10 298.3 / 10 298.4 | +0.17 % | 91 207 | 92 528 | -1.43 % |

The same bar in tension returns only negative factors (buckling with the load reversed), with the same magnitude.

## 4. NAFEMS FV52, simply supported thick square plate

10 x 10 x 1 m, E 200 GPa, nu 0.3, rho 8000 kg/m^3, uz = 0 on the four bottom edges (point constraints on every P2 node of those
lines), nothing else, so modes 1-3 are in-plane rigid motions. Targets for modes 4-10 read 17 Dec 2026 at
https://help.autodesk.com/cloudhelp/ENU/Fusion-Simulate/files/GUID-1ECFF5CF-9936-4E2F-BFEA-FED0D51E8140.htm (Autodesk Fusion
verification citing NAFEMS FV52, Davies, Fenner and Lewis, "Background to Benchmarks", 1992) and
https://2022.help.altair.com/2022.1/hwsolvers/os/topics/solvers/os/simply_supported_soid_square_plate_fv52_r.htm (OptiStruct
OS-V: 0455, citing NAFEMS R0015, closed-form). The NAFEMS publication itself was not read.

| mode | target (Hz) | maxh 2000: 1 272 dofs | error | maxh 1250: 2 787 dofs | error |
|---|---|---|---|---|---|
| 1-3 | rigid | 0.000 | | 0.000 | |
| 4 | 45.897 | 45.007 | -1.94 % | 44.348 | -3.37 % |
| 5 | 109.44 | 110.71 | +1.16 % | 107.61 | -1.68 % |
| 6 | 109.44 | 110.92 | +1.36 % | 107.78 | -1.52 % |
| 7 | 167.89 | 170.02 | +1.27 % | 163.37 | -2.70 % |
| 8 | 193.59 | 193.73 | +0.07 % | 193.62 | +0.02 % |
| 9 | 206.19 | 206.30 | +0.05 % | 204.45 | -0.84 % |
| 10 | 206.19 | 206.31 | +0.06 % | 205.04 | -0.56 % |

Refining further keeps lowering the support-dependent modes (not in the test): mode 4 is 44.089 Hz at maxh 1000, 43.900 at 700,
43.491 at 500 (19 k dofs), while mode 8 stays at 193.59-193.60. A line constraint on a 3D solid is a singularity (the local
displacement under a line reaction is unbounded as the mesh refines), so this benchmark has no mesh-converged 3D answer and is
meant for coarse meshes. Sources disagree on the reference too: the Abaqus benchmark page
(https://docs.software.vt.edu/abaqusv2025/English/SIMACAEBMKRefMap/simabmk-c-fv52.htm, read 17 Dec 2026) lists NAFEMS values
44.092, 106.66, 106.66, 156.23, 193.58, 200.13, 200.13 and its own C3D10 results 44.348, 107.73, 107.73, 163.58, 193.63, 204.74,
205.10; our maxh 1250 numbers are within 0.3 % of that C3D10 row. Altair's 2019-2021 pages give 265.81 Hz for mode 7, which no
other source repeats. The test holds mode 8 to 0.5 % and the rest to 4 % at maxh 1250.

## 5. Solvers

Shift-invert with sigma = -1e-6 x the median of diag(K)/diag(M): K - sigma M is positive definite even for a free part, so the
same path gives the six rigid modes. The AMG inner-solve path (tolerance 1e-10) matches SuperLU to 1e-7 on FV52 at maxh 2000
(53 inner solves, at most 3 CG iterations each). LOBPCG preconditioned with pyamg was tried and rejected (ill-conditioned Gram
matrix on FV52, wrong frequencies after 45 s; correct but 13 s on the 1 k-dof cantilever where shift-invert takes 0.1 s).
Buckling solves -Kg x = mu K x for the largest |mu| (Lanczos in the K inner product, K inverse by SuperLU), lambda = 1/mu;
"largest algebraic" failed to converge when nothing is in compression, hence |mu|.

## Known limits

Linear eigen buckling only: no imperfections, plasticity, follower loads or post-buckling; real parts buckle below it.
No prestressed modal analysis (stress stiffening), no damping, no lumped masses, no harmonic or random response. Buckling and
the default modal path use a direct factorisation, so memory limits the model size (about 60 k dofs is a few seconds; the AMG
path only covers modal). Straight-sided tets: curved faces are faceted at maxh.
