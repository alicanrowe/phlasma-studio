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

## 4. What the check judges (1 Jan 2027, revised 2 Jan after an independent review)

Sections 1-3 are single solves with `run()` on straight-sided tets, unchanged. `static_check` and the verb `solid_fea` give the verdict, on meshes that follow the CAD surface:

- **Factor of safety.** Peak of the quadrature points and node averages on the last mesh, moved up by the change since the mesh before, raised by an error band. Default limit 1.5, MY CHOICE, and the row says so. No yield given: fails as not judged.
  Ductile (and every material taken by name): von Mises, or half the largest tension if that is more. Brittle: modified Mohr (Dowling; WPI ME 3320 lecture 10-11): the largest tension against `yield_mpa`, the strength at which it breaks when pulled, and compression against `compressive_mpa`. Not given: 3 x the tensile strength is assumed and said, the low end of "3 to 4" for gray cast iron (Cankaya Univ. MECE 307); for a soft brittle material (E under 47 GPa, plastics) compression above the tensile strength is then not judged and fails. Typed by hand without `material_kind`: the larger of von Mises and largest tension.
- **The error band is earned.** 10 % at places where the elements are fine enough and the peak changed by at most 10 % since the mesh before; 40 % at every other place (20 % and 50 % on the flat facets and the free form of an STL, see below); 300 % where the elements beside a hole or fillet are over 4 x as long
  as the wall there is thick. Fine enough = at most 35 degrees of a hole or fillet per element, and no element that goes right through a wall and is longer than 2 x its thickness. One layer of quadratic elements carries the bending of a flat wall exactly, so two layers are not asked for.
  Where only the large band stands in the way, up to three meshes that are finer at the peak are made (up to about 40000 elements). `stress_error_band` in the job holds everywhere and can only raise the large band.
- **An STL is read back before it is meshed** (`solid_surface.py`, 2 Jan 2027). Its facets are grouped into planes, cylinders, cones, balls and turned faces that pass through all their corners; finely faceted free form is rounded through its corners. New triangles are
  put on those faces and filled with tets, so a finer mesh follows the part and not the flats. A step of over 29 degrees per facet stays a flat: up to 12 sides nothing is rounded, a 24-sided prism is read as round unless the job says `stl_flats_are_real`: true (all MY CHOICES).
  Free form that would move by over 0.2 % of the part size keeps its flats. Slivers under 0.02 % of the part size that belong to no such face are cleaned away. The factor-of-safety row says what was read back or cleaned and by how many mm. Where no surface is found the flat facets are
  judged as before, with the larger bands, and the row says why.
- **Typed numbers against a named material.** E or yield more than 10 % above the named material is refused unless `values_from` says where the number comes from; `material_source` tells typed numbers from table ones.
- **Rims of supports and sharp corners**, where elastic stress is endless: the stress of the section is read away from the edge and led back to it in a straight line. Clamps: from 1 and 2 wall thicknesses, or 2 and 4 if that gives less and the stress is
  level between them, within 20 % (a clamped tube has a ripple beside the clamp). Where it is not level, as in a plate or beam held at both ends, the larger of the straight line and the parabola through 1, 2 and 4 thicknesses:
  0.97 to 1.23 of theory on 15 plates, beams and tubes (before 2 Jan 2027 a beam held at both ends read 0.53 and a clamped plate 0.74 of it, a false pass of blind case b12). Corners and short stubs: from 0.4 and 1, the hot-spot rule for welds. Nothing closer than the first point is judged by itself, except on a hole or fillet beyond 0.4 of its radius. **A crack starter closer to a clamp than that is not seen.** Where it cannot
  be read, and at point supports, elements count with their mean stress and the large band.
- **Growth of bending.** Under compression the stress is that of the part bent further by its own axial load at `min_factor_of_safety` x the load (one linear solve with the stress stiffness). Under 2 % of the buckling load a bound is used, 1 + 1.5 P / Pcr.
- **Loads into a symmetry cut** (all solid tools but modal, which has no loads). A face held only along its normal stands for the other half of the part, which carries the mirrored load. A force along that normal on a face that runs across the cut is refused: its mirror image cancels it. Any other load
  along it is refused when another support holds the part that way too, until the job says `symmetry`: true (a pinch from both sides) or false (a real guide takes it). Where the cut alone holds the part that way (a bar cut across its pull, a quarter tube) nothing is asked.
- **Sharp inside corners.** What opens the corner is raised by the power below; shear along the corner line grows by its own, pi / (pi + turn) - 1 (longitudinal shear of a wedge, 1/3 at 90 degrees); a pull along the line stays as it is. The sum is judged as one state of stress. The row estimates what a corner of `corner_radius_mm` (0.2 mm assumed, MY CHOICE) reaches, see below; the strength follows from the angle. Flat faces of a STEP count from 10 degrees of turn, all other faces and an STL from 25.
  Three ways out: give the real radius, draw the fillet, or `corner_yielding`: "accept" for ductile metal under a load that does not repeat. Then the section beside the corner is judged as above, and the spot that yields at the required load may reach over at most 25 % of the wall (MY CHOICE).
- **Buckling**, whenever anything is under compression: lowest mode on two meshes, moved by their change, x 0.9, AISC E3 column curve, NASA knock-down for thin curved walls. Meshes are added (up to 40000 elements) until it has settled to 10 %; not settled is refused.
  One mesh is enough only when the factor is 10 x away and the elements are not flat. A face held along its normal only counts as a symmetry cut unless `symmetry` is false. `solid_buckling` is the full check.
- **Supports.** More than half of a load on held nodes, or loads that cancel node by node, are refused. A support that encloses over 40 % of the part fails unless `deep_support` is true; each connected support is judged by itself, and one that spans over twice its free depth (the edge of a cover plate) encloses nothing. Less than that is only mentioned: **a clamp drawn a little too deep still hides the root.**
- **Bodies.** Pieces not joined through a face are refused. A file with several solids that touch is refused until the job says `bonded`: true. An STL cannot say how many solids it holds; only shells that share facets are noticed.
- **Mesh change** at most 15 %, MY CHOICE, for peak stress and displacement. A peak that stays safe when moved by twice its change is not counted (the rule of `solid_contact`).
- **Balance** is measured against the sum of the load magnitudes, so internal pressure or two opposite pulls are judged too. For very slender parts the limit is the round-off of the sum, never above 1e-4.
- **Large movement.** Above 0.1 x the part size the part is solved again, elastic, on its bent shape at `min_factor_of_safety` x the load (`solid_plastic.SecondOrder`, coarsest mesh of the check). The factor is lowered by the ratio of the peaks there; a lower peak earns no credit. Not done above yield / E = 0.05.
  A cantilever with a tip load at P L^2 / E I = 0.3, 1 and 3 follows the elastica (Bisshopp and Drucker 1945) within 1 % in movement and 0.03 in root moment; one pressed at 0.4 of its Euler load grows by tan(kL) / kL within 4 % (tests/test_solid_large.py).
- **An open STL** is refused before meshing, with the place and size of the hole.
- Yield / E above 0.2, and E, yield or nu no material has are refused or failed.

**Measured error of the peak**, 2 Jan 2027, outside the test file. Starting sizes 40, 15, 8, 5 and 3.5 mm. True = the same reading on a mesh refined at the peak until it stands still to 0.4 %, or 6 P L / (b h^2) at a clamp; so the STEP rows show how far a mesh is from
convergence, not an independent truth. Yield was put at 1.95 x the true peak, limit 1.5. Negative = too low = unsafe.

| 16 parts, 159 checks | STEP, moved | worst true / judged | settled | passes | STL, moved | worst true / judged | settled | passes |
|---|---|---|---|---|---|---|---|---|
| Brackets, inside fillet r 0.4, 1, 3 | -0.7 to +3.8 % | 0.92 | 15 of 15 | 15 | -30.7 to -6.1 % | 0.96 | 0 of 14 | 11 |
| Step in a flat bar r 1 and r 3, shaft shoulder r 1 and r 2.5 | -4.3 to +4.2 % | 0.95 | 20 of 20 | 20 | -26.7 to -8.8 % | 0.91 | 0 of 20 | 16 |
| Holes d 3 and d 8 in tension, d 8 in bending | 0.0 to +9.5 % | 0.91 | 13 of 15 | 15 | -19.0 to +15.4 % | 0.86 | 3 of 15 | 6 |
| Edge notches r 3 | 0.0 to +3.8 % | 0.91 | 5 of 5 | 5 | -13.5 to -0.9 % | 0.77 | 0 of 5 | 1 |
| Web 1.5 mm between two holes | -8.0 to +7.2 % | 0.92 | 2 of 5 | 5 | -2.6 to -0.4 % | 0.85 | 2 of 5 | 2 |
| Web 0.4 mm between two holes | +0.3 to +141 % | 0.87 | 0 of 5 | 2 | -0.4 to +0.9 % | 0.83 | 1 of 5 | 1 |
| Clamped lugs 12 x 10 x 10 and 20 x 30 x 4, strip 100 x 10 x 2 | -8.4 to -1.0 % | 0.99 | 12 of 15 | 15 | -8.3 to +2.1 % | 0.91 | 11 of 15 | 15 |

Worst true / moved against the band it was given: STEP settled 1.092 of 1.10, STEP other 1.087 of 1.40, STL settled 1.090 of 1.20, STL other 1.442 of 1.50. **No true peak was above the judged one, but two of these are close to their band.** The 1.092 is the 20 x 30 x 4 lug,
read against beam theory. A wide clamped plate cannot narrow at the clamp, which by itself puts von Mises up to 11 % under the beam value (plane strain, nu 0.3), so part of it is probably not mesh error; not separated. The next STEP value is 1.045. Rows that do not pass are sound parts refused.

**STL since its surface is read back**, 2 Jan 2027: the same 16 parts, each as STEP and as STL exported at 0.1 mm / 0.5 rad (coarse), 0.03 / 0.25 (medium) and 0.005 / 0.1 (fine), starting size 15 mm, true values as above, limit 1.5 at the true margin of 2.0 and 1.0 at 0.95.

| The same parts as | raw error of the peak | worst true / judged | pass at 2.0 | pass at 0.95 |
|---|---|---|---|---|
| STEP | -9.3 to +0.4 % | 0.98 | 16 of 16 | 0 of 13 |
| STL coarse | -14.8 to +2.0 % | 0.99 | 16 of 16 | 0 of 13 |
| STL medium | -14.8 to +2.5 % | 0.99 | 16 of 16 | 0 of 13 |
| STL fine | -14.8 to +1.8 % | 0.99 | 16 of 16 | 0 of 13 |

Starting sizes 40 and 5 mm, nine of the smaller parts, STL only: 54 of 54 pass at 2.0. At 0.95, 13 of the 16 parts were run. Worst true / moved of all STL runs: 1.090 where settled (band 1.10, again the 20 x 30 x 4 lug), 1.133 elsewhere (band 1.40: the strip, whose two
meshes of 60 and 116 elements differ by 4 %). The STL part of the table before this one is the state before. The bands of an STL on its read-back surface are therefore those of a STEP file. The bands on flat facets and free form (20 and 50 %) were not measured again and stay.

These are few parts, not a proof for others.

**Independent reference.** Plate 120 x 40 x 6, hole d 10: 136.2 MPa at 10 kN against 134.3 from Peterson's Kt 2.42. Cantilever with P = 0.3 and 0.7 Pcr and a side load: within 5 % of P / A + H tan(kL) / (k W). Panel 400 x 100 x 1 pressed along its length: factor 2.50 against 2.47 from
4 pi^2 E / (12 (1 - nu^2)) (t / b)^2, from starting sizes of 30 and 100 mm.

**The reviewer's ordinary parts** (15 here; the 16th is a bolted joint and not this tool's). "True margin" is the reviewer's: yield over the peak of one finer mesh, leaving out 1 mm round supports (and 0.5 x the wall round square corners).

| True margin | Limit | Pass as specified | Pass with `corner_yielding` accepted where a corner is square |
|---|---|---|---|
| 2.5 | 1.5 | 12 of 15 | 15 of 15 |
| 2.0 | 1.5 | 10 of 15 | 13 of 15 |
| 0.95 | 1.0 | 0 of 15 | 0 of 15 |

Since then, 2 Jan 2027: part 9 passes at 2.0 as well (1.54, STL surface read back), and so does part 11 (1.83, moves by 10.4 % of its size, solved on its bent shape). Before this round 0 of 7 passed at 2.0. The three that need the acceptance have sharp inside corners. The two that stay refused at 2.0 are STL files: one at 1.447 on the 20 % band, one because it moves by 10.4 % of its size. Worst true / judged 1.00: a part whose highest stress sits 1.2 mm from a clamped bore, factor 0.953 for a true 0.95. All
others 0.88 or less at 2.0 and 2.5.

**Sharp corners.** Mean stress of the elements at the corner x (element size / radius)^p x 1.8 (2.4 where elements are over half the wall), p from Williams (1952): 0.14 at a turn of 15 degrees, 0.33 at 45, 0.42 at 74, 0.46 at 90, 0.49 at 120. Against the same bar (10 mm thick, bent) with a
real r 0.4 or r 1 fillet, turns of 15, 30, 45, 74, 90 and 120 degrees, the estimate without the raise was 0.59 to 0.91 x the true peak with elements under half the wall and 0.42 to 0.91 with bigger ones; on the four parts measured the day before (bracket, flat bar, slot, shaft) 0.58 to 1.14.
The raise turns that into 1.0 to 2.05. Both radii gave the same ratio within 0.04, so the law holds; r 0.2 was not measured here. 

Shear along a corner: angle bar 15 x 15 x 3 twisted, r 0.4 and r 1 drawn against the sharp estimate at three element sizes: 0.59 to 0.90 x the true peak without the raise, 1.42 to 1.95 with it. The box section 40 x 40 x 3 in bending (blind case fea_r12) went from a corner factor of 1.45 to 2.5.

The reviewer's plane-strain value for 74 degrees and r 0.2, 445 MPa, gets an estimate that fails as it should.

## Known limits

Of `run()`: straight-sided unless `curved=True`, no verdict. On curved tets LE10 reads -2.3 % at 150 mm instead of -0.5 % and nears the target slowly (-1.9 % at 80 mm with plain node averages); the straight chords happen to help there.
An STL with coarse free form, or one that falls into over 2000 faces (K mold piece D4), is still judged on its flats or refused.
The factor of safety is for static load only: no fatigue, no preload. Large displacement, plasticity and contact are other tools.

Linear static only, small strain, isotropic material, no contact, no bolts,
no moment, pin or bearing loads.
