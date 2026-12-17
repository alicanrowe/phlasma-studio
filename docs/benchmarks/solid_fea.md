# solid_fea accuracy report (simulation only, nothing built)

`phlasma.cad.solid_fea`: Netgen tet mesh -> 10-node quadratic tetrahedra (scikit-fem P2) -> linear elasticity. Stress at a point is
the nodal-averaged value. Numbers below are produced by `tests/test_solid_fea.py` (deterministic: identical output on repeated runs,
17 Dec 2026, Python 3.13, 4-core CPU: whole test file 8 s idle, 24 s with the machine at load 10).

## 1. Cantilever tip deflection

200 x 10 x 10 mm bar (MY CHOICE), E 200 GPa, nu 0.3, root face fully fixed, 100 N shear as a uniform traction on the free end.
Reference: Timoshenko beam, d = P L^3 / (3 E I) + P L / (k G A) with Cowper's k = 10 (1 + nu) / (12 + 11 nu) = 1.603 mm
(Euler-Bernoulli alone: 1.600 mm). Measured at the centre of the tip face.

| maxh (mm) | dofs | tip (mm) | error | equilibrium rel. error |
|---|---|---|---|---|
| 10 | 1 155 | 1.5838 | -1.20 % | 5.6e-11 |
| 5 | 13 263 | 1.5940 | -0.56 % | 7.1e-11 |

The remaining stiffening is the fully clamped root (the 3D clamp also stops Poisson contraction, which beam theory ignores).
Peak nodal-averaged von Mises at maxh 5: 125 MPa against the beam-theory root bending stress P L c / I = 120 MPa.

## 2. NAFEMS LE10 thick plate under pressure

Quarter elliptic annulus (inner ellipse 2000 x 1000 mm, outer 3250 x 2750 mm), 600 mm thick, 1 MPa on the top face, E 210 GPa,
nu 0.3. v = 0 on face DCD'C', u = 0 on ABA'B', u = v = 0 on the outer face BCB'C', w = 0 along the mid-plane line of the outer face.
The CAD is split at the mid-plane so that line exists in the mesh (Netgen glues the two solids into one conformal mesh).

Target sigma_yy at D (2000, 0, 600) = **-5.38 MPa**.
Source read 17 Dec 2026: https://www.seamplex.com/fino/cases/012-nafems-le10 (page (c) 2016-2019; geometry, boundary conditions and
target from the original 1990 NAFEMS benchmark). Load, material and the 5.38 MPa magnitude also read at
https://help.altair.com/hwsolvers/os/topics/solvers/os/nafems_test_problem_le10_r.htm (Altair OptiStruct verification OS-V: 0060;
its own Tetra10 results are 5.741 coarse, 5.029 fine). The NAFEMS book itself was not read.

| maxh (mm) | tets | dofs | sigma_yy at D (MPa) | error | equilibrium rel. error |
|---|---|---|---|---|---|
| 300 | 784 | 4 401 | -4.961 | -7.8 % | 1.6e-14 |
| 150 | 3 511 | 18 936 | -5.352 | -0.53 % | 7.2e-15 |
| 100 (not in the test) | | 71 484 | -5.355 | -0.47 % | 3.3e-14 |

Applied load 5.4487e6 N against the exact top area pi/4 (3250 * 2750 - 2000 * 1000) = 5.4488e6 mm^2 (faceted ellipse, -0.003 %).

## 3. Solvers

SuperLU direct below 60 000 dofs, pyamg smoothed aggregation + CG (rigid-body modes as near-null space) above it, with a direct
fallback when AMG stalls. LE10 at 71 k dofs: SuperLU 71 s, pyamg 11 s (37 iterations), same sigma_yy to 1e-12. Slender P2 beams
stall smoothed aggregation (residual 1e-5 after 300 iterations on the 13 k-dof cantilever), hence the fallback.

## Known limits

Straight-sided tets (curved faces are faceted at maxh), linear static only, small strain, isotropic material, no contact, no bolts,
no adaptive refinement, no singularity detection at re-entrant corners or point supports.
