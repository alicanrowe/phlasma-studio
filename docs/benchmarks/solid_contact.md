# solid_contact accuracy report (simulation only, nothing built)

`phlasma.cad.solid_contact`: each body its own Netgen mesh of 10-node tetrahedra, joined by segment-to-segment mortar contact with a
continuous piecewise-linear pressure on the slave face, solved by a primal-dual active set. No penalty stiffness. Small displacement,
small sliding, frictionless or Coulomb. Numbers come from `tests/test_solid_contact.py` unless marked (not in the test); 1 Jan 2027,
Python 3.13; the whole test file took 42 s on a 4-core machine shared with three other jobs (load 3-4).

## Summary

| case | reference | ours (finest) | error | source |
|---|---|---|---|---|
| contact patch test, non-matching meshes | 100 MPa (exact) | 100 MPa | below 1e-12 | exact |
| NAFEMS R0094 no. 1, mu 0: pressure at B | 3513.4 MPa | 3586.1 | +2.1 % | [1] |
| same: DY at B | -1.3080 mm | -1.2736 | -2.6 % | [1] |
| same, against Hertz: peak pressure / half-width | 3585 MPa / 6.21 mm | 3586.1 / 6.23 | +0.03 % / +0.4 % | [2] |
| NAFEMS R0094 no. 1, mu 0.1: pressure / DY at B | 3542.7 MPa / -1.3026 mm | 3645.7 / -1.2700 | +2.9 % / -2.5 % | [1] |
| same two cases, Code_Aster's own small-strain result | 3589.5 / -1.2742; 3643.6 / -1.2703 | as above | -0.10 % / -0.05 %; +0.06 % / -0.02 % | [3] |
| NAFEMS R0094 no. 2 (punch), mu 0: DY at M | -0.13294 mm | -0.13399 | +0.8 % | [4] |
| same: axial stress at M | -94.12 MPa | -87.32 | **-7.2 %** | [4] |
| ball on rigid plane, Hertz: peak pressure / radius | 3602.0 MPa / 0.5149 mm | 3606.4 / 0.5150 (not in the test) | +0.12 % / +0.02 % | [5] closed form |
| ball on elastic block, full 3D tets, Hertz: peak pressure | 2269.1 MPa | 2326.9 | +2.5 % | [5] closed form |
| SSNV104 two hemispheres: stress at the centre | -2798.3 MPa (closed form) | -2980 (not in the test) | **+6.5 %** | [6] |

The NAFEMS book was not read: its values are quoted as Code_Aster prints them ("SOURCE_EXTERNE", from Abaqus and MARC, which it calls
"uncertainty: large, mean of codes").

## 1. Contact patch test

A 10 x 10 x 8 mm block (200 GPa) on a 10 x 10 x 10 block (70 GPa), different meshes, 100 MPa on top. The top block has no fixes at all.
Nodal contact pressure is 100 MPa to 1e-13 relative and every stress component to 1e-11, with either side as slave. This is the test that node-to-surface
contact fails on 6-node faces. Two further exact checks: with a 0.005 mm clearance and 0.02 mm push, p = (d - g) / (L1/E1 + L2/E2) to 1e-9;
with 0.03 mm clearance nothing touches.

## 2. NAFEMS R0094 benchmark 1: cylinder on block

Cylinder d 100 (210 GPa) on a 200 x 200 block (70 GPa), plane strain, 35 kN per mm; half model, one 2 mm layer with z held. Four load
steps with friction. Gap measured to the exact cylinder.

| local size (mm) | mu | DY at B (mm) | against NAFEMS | p at B (MPa) | against NAFEMS | half-width (mm) |
|---|---|---|---|---|---|---|
| 1.0 | 0 | -1.27325 | -2.7 % | 3588.7 | +2.1 % | 6.20 |
| 0.5 (not in the test) | 0 | -1.27387 | -2.6 % | 3589.3 | +2.2 % | 5.94 |
| 0.25 | 0 | -1.27360 | -2.6 % | 3586.1 | +2.1 % | 6.23 |
| 1.0 | 0.1 | -1.26949 | -2.5 % | 3655.4 | +3.2 % | |
| 0.5 (not in the test) | 0.1 | -1.27021 | -2.5 % | 3649.8 | +3.0 % | |
| 0.25 | 0.1 | -1.27003 | -2.5 % | 3645.7 | +2.9 % | |

Why 2.6 %: it does not shrink with the mesh. Code_Aster's current input files run this case with small strain (the default of
COMPORTEMENT=ELAS) and get -1.27423 mm and 3589.5 MPa without friction, -1.27031 mm and 3643.6 MPa with it, and accept 2.6 % and 2.2-2.9 %
against the same NAFEMS values [3]. We match those to 0.1 %. The likely cause is large-strain terms in the reference runs (about 5 % local
strain); that is my inference, not something the sources state. The closed area moves in steps of one node, so the half-width is good to
about one element.

Without the exact-cylinder gap, size 1.0 gives a peak of 3706 MPa instead of 3589 (not in the test): that is what faceting costs.

## 3. NAFEMS R0094 benchmark 2: punch with a rounded edge

Punch r 50 x 100 (210 GPa) with a 10 mm edge radius on a foundation r 100 x 200 (70 GPa), 100 MPa. A 6 degree sector, one element thick.

| size at the contact edge (mm) | DY at M (mm) | error | stress at M (MPa) | error |
|---|---|---|---|---|
| 1.0 | -0.13598 | +2.3 % | -89.59 | -4.8 % |
| 0.5 (not in the test) | -0.13420 | +0.9 % | -87.56 | -7.0 % |
| 0.25 | -0.13399 | +0.8 % | -87.32 | -7.2 % |

The stress moves AWAY from the reference as the mesh is refined and then settles. The reference comes from a mesh with 3.5-4 mm elements at the contact
edge. Solving on that same mesh (ssna122b.mmed, each quadrilateral cut in two, swept to a sector; not in the test) we get -94.0 and -91.9 MPa
(punch or foundation as slave), so I put the 7 % down to the reference mesh, not to this solver. On that mesh our DY is 4-5 % too large: on coarse meshes
the closed radius comes out small, because a hat function that straddles the edge also averages in the open gap of the fillet.

Friction 0.1 on this case: a full 3D quarter model (3 mm at the edge; not in the test) gives DY -0.13851 without and -0.13631 with friction, a change of
+0.00220 mm against +0.00215 published (-0.13294 to -0.13079). The absolute values are 4 % off at that mesh. Friction does NOT
converge on the one-layer sector, where both cut faces block hoop motion and the hoop friction is almost undetermined; the solver says so.

## 4. Hertz

Ball R 20, E 200 GPa, nu 0.3, 2 kN. Closed forms from [5]: a^3 = 3FR/4E*, p0 = 3F/(2 pi a^2).

| model | size / a | peak pressure error | contact radius error |
|---|---|---|---|
| rigid plane, 6 degree sector | 0.25 | +3.0 % | -11.6 % |
| | 0.12 | +0.4 % | 0.0 % |
| | 0.06 (not in the test) | +0.12 % | +0.02 % |
| elastic block, 3D quarter model | 0.4 | +23.9 % | +9.4 % |
| | 0.25 | +2.5 % | -3.8 % |

The largest von Mises stress sits 0.50 a below the surface at 0.61-0.62 p0. Use at least 5 elements across the contact radius.

## 5. Code_Aster SSNV104: two hemispheres

R 50, E 20 GPa, 4 mm approach. Closed form quoted there: -2798.3 MPa.

| size (mm) | stress at the centre (MPa) | against the closed form |
|---|---|---|
| 2.0 | -2992 | +6.9 % |
| 1.0 | -2988 | +6.8 % |
| 0.5 (not in the test) | -2980 | +6.5 % |

The closed form does not fit this set-up exactly: the approach is imposed 50 mm from the contact, not far away, and a/R is 0.2. From our computed force, Hertz
gives 2891 MPa and we are 3 % above it. Code_Aster's own 3D elements give -3176.3 MPa (its tolerance is 14 %); SimScale reports -2830 to -2875 [7].
So published results span 2798-3176 and ours lies between: a plausibility check, not proof of accuracy.

## 6. Friction limit

A block under 10 kN with mu 0.1, held only by contact, is solved at 980 N sideways and found unable to hold 1020 N (limit 1000 N).

## What the check refuses

Solved on two meshes, finer one judged. It fails on: no convergence, a body that slides or lifts off, force or complementarity error above 1e-6, pointwise
overlap above 5 % of the gap change, fewer than 10 nodes carrying pressure on a partly closed face, mesh change above 5 %. The node count matters: with 2-3 mm
elements on a 0.5 mm Hertz patch BOTH meshes missed the contact and agreed on zero pressure, and an earlier version passed that part.

## Known limits

- Small displacement and small sliding; the gap and partner facets come from the unloaded shape. No self-contact. Linear elastic.
- Straight-sided tets. Curved contact faces need `surface_a` / `surface_b`, which covers spheres and cylinders only.
- Sharp punch edges have infinite pressure in theory: a pressure limit there fails the mesh-change row, which is the right answer.
- Rigid sliding that no load drives is left at zero; one that a load drives is refused.
- Friction has no published check where a body slips as a whole; only benchmark 1 is checked to better than 1 %.
- The stiffness factorisation dominates: 66 k dofs per body took 33 s and about 1.3 GB. Above 200 k dofs per body it refuses.

## Sources (read 1 Jan 2027)

1. Code_Aster V6.03.154 (SSNP154), pages 2-10: https://ericca.uqtr.ca/fr14.4/man_v/v6/v6.03.154.pdf
2. COMSOL "Cylinder Roller Contact", page 4: https://doc.comsol.com/6.3/doc/com.comsol.help.models.sme.cylinder_roller_contact/models.sme.cylinder_roller_contact.pdf
3. Code_Aster test inputs ssnp154b.comm and ssnp154d.comm (VALE_CALC, PRECISION): https://gitlab.com/codeaster/src/-/tree/main/astest
4. Code_Aster V6.01.122 (SSNA122), pages 2-8: https://ericca.uqtr.ca/fr14.4/man_v/v6/v6.01.122.pdf
5. https://en.wikipedia.org/wiki/Contact_mechanics, "Contact between a sphere and a half-space"
6. Code_Aster V6.04.104 (SSNV104), pages 2-5: https://ericca.uqtr.ca/fr13.6/man_v/v6/v6.04.104.pdf
7. https://www.simscale.com/docs/validation-cases/hertzian-contact-between-two-spheres/ , Table 2
