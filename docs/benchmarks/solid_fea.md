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

## 4. What the check judges (1 Jan 2027)

Sections 1-3 are single solves with `run()` on straight-sided tets, unchanged. `static_check` and the verb `solid_fea` give the verdict, on meshes that follow the CAD surface:

- **Factor of safety.** Peak of the quadrature points and node averages on the finer mesh, moved up by the change between the meshes, raised by an error band of 40 % (STL 50 %; the one of `solid_buckling`, whose peak reading it
  shares; a job can only raise it). Default limit 1.5, MY CHOICE, and the row says so. No yield given: fails as not judged. One mesh is enough when it fails by more than any finer mesh could win back.
  Ductile (and every material taken by name): von Mises, or half the largest tension if that is more. Brittle: largest principal stress against `yield_mpa`, the strength at which it breaks. Typed by hand without `material_kind`: the larger of von Mises and largest tension.
- **Sharp inside corners** have no finite elastic stress. The row estimates what a corner of `corner_radius_mm` (0.2 mm assumed, MY CHOICE) reaches, see below. Unfilleted corners pass only at low stress, about a tenth of yield; give the real radius, or draw the fillet.
- **Buckling**, whenever anything is under compression: lowest mode on the first mesh x 0.9, AISC E3 column curve, NASA knock-down for thin curved walls. A face held along its normal only counts as a symmetry cut unless `symmetry` is false. `solid_buckling` is the full check.
- **Supports.** More than half of a load on held nodes, or loads that cancel node by node, are refused. A support that encloses over 40 % of the part fails unless `deep_support` is true. Less than that is only mentioned: **a clamp drawn a little too deep still hides the root.**
- **Bodies.** Pieces not joined through a face are refused. Solids that touch are taken as one piece and the row says so (`bonded`: false refuses them).
- **Mesh change** at most 15 %, MY CHOICE, for peak stress and displacement; a third mesh is made when the second has not settled. A peak that stays safe when moved by twice its change is not counted (the rule of `solid_contact`).
- **Balance** is measured against the sum of the load magnitudes, so internal pressure or two opposite pulls are judged too. For very slender parts the limit is the round-off of the sum, never above 1e-4.
- Yield / E above 0.2, a displacement above 0.1 x the part size, and E, yield or nu no material has are refused or failed.

**Measured error of the peak.** True = von Mises on a mesh refined at the peak (size r / 4; hole and web 0.3 mm), or 6 P L / (b h^2) at a clamp. Starting sizes 60, 15 (20), 7 (10) and 4 (5) mm. Negative = too low = unsafe.

| parts | worst raw | worst judged, before the band | true / judged |
|---|---|---|---|
| STEP: angle bracket r 1, flat bar r 1, slot r 1, hole d 8, 0.4 mm web | -9.3 % (web) | -6.2 % | 1.07 |
| STEP, clamped root: bars and strips 100 long, stubs 12 to 30 long | -12.6 % | -11.7 % (20 x 30 x 4 lug) | 1.13 |
| STL: bracket, bar, slot, hole; r 0.4 and r 1 | -27.4 % | -26.3 % | 1.36 |

Before a rule was added for it, a stub meshed with elements as big as itself read its root 33 to 52 % low: elements at the rim of a support count with their mean. The first mesh is now made finer until those hold under 15 % of the volume.
The web was measured before the single-mesh shortcut; the strip and its load are in no test. These are few parts, not a proof for others.

**Sharp corners.** Mean stress of the elements at the corner x 1.8 x (element size / radius)^0.4555 (the exponent of a 90 degree corner, Williams 1952). Without the 1.8 it gave 0.58 to 1.14 of the true peak of the same part with a real r 0.4 or r 1 fillet
(angle bracket, flat bar, slot, shaft; sizes 2 to 12 mm), so the estimate is 1.05 to 2.05 x the true value. Not measured at r 0.2.

## Known limits

Of `run()`: straight-sided unless `curved=True`, no verdict. On curved tets LE10 reads -2.3 % at 150 mm instead of -0.5 % and nears the target slowly (-1.9 % at 80 mm with plain node averages); the straight chords happen to help there.
The factor of safety is for static load only: no fatigue, no preload. Large displacement, plasticity and contact are other tools.

Linear static only, small strain, isotropic material, no contact, no bolts,
no moment, pin or bearing loads.
