# solid_contact accuracy report (simulation only, nothing built)

`phlasma.cad.solid_contact`: each body its own Netgen mesh of 10-node tetrahedra, joined by segment-to-segment mortar contact with a
continuous piecewise-linear pressure on the slave face, solved by a primal-dual active set. No penalty stiffness. Small displacement,
small sliding, frictionless or Coulomb. Numbers come from `tests/test_solid_contact.py` unless marked (not in the test); 1 Jan 2027,
Python 3.13; the test file (49 tests), split in three parallel parts, took 80 s on a 4-core machine.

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

## 6b. Bodies that start clear of their support

A body held only by contact is first held by a soft spring, to find which nodes touch. Until 1 Jan 2027 that spring had one stiffness: a 10 mm aluminium cube under 10 N
moved 0.015 mm on it, so a floor 0.02 mm away was never reached and a sound part was refused as "lifts off". The spring is now made ten times softer at a time until the contacts that
close hold the load by themselves, or a body has gone further than `search_mm`. The answer is then solved with no spring at all. `kkt.artificial_hold_rel`, the net force left on the free
motions, recomputed from the pressures, is part of the first row (limit 1e-6).

With friction the gaps are closed without friction first, and slip is counted from where the parts meet: moving through a gap is not sliding. The NAFEMS roller with friction moved by 1e-9 or less.

| case (10 mm cube, 10 N, gaps 0 / 0.02 / 0.3 mm) | result | force left on free motions |
|---|---|---|
| floor below, with and without friction; stack of two with two gaps; floor tilted 0.02 mm over the cube | pass | below 1e-13 |
| friction 0.3, side load 1 N | pass | below 1e-13 |
| friction 0.3, side load 4 N (slides) | fail | 0.6 |
| pushed away from the floor | fail | 0.3-1 |
| ledge under 4 of 10 mm (tips) / 5 of 10 mm (balanced on the edge) | fail / fail | 0.9 |
| ledge under 7 of 10 mm | fail: closed area not settled (6.6 %, limit 5 %) | below 1e-13 |
| ledge under 8 of 10 mm | pass | below 1e-13 |
| gap wider than `search_mm` | refused as bad input | |

**Slip tolerance.** The friction loop stops when no traction changes by more than 1e-8 of the peak pressure (it was 1e-10), so it scales with the load. 1e-10 was below round-off for a small load after a
0.3 mm gap, and such a part never converged. Against 1e-10 the pressures of the NAFEMS roller, the friction block and a cube near sliding change by at most 7e-11 relative, at 0-7 fewer iterations of about 80.

## 7. Rigid cylinder

Hertz line contact, p0 = sqrt(E* F / (pi R)) [5], local size 0.25 mm.

| case | peak against Hertz | half-width against Hertz |
|---|---|---|
| rigid r 50 on an elastic block, 17.5 kN/mm | -0.7 % | +0.8 % |
| same, 35 kN/mm (not in the test) | -1.1 % | +1.4 % |
| same, 4.4 kN/mm, size 0.125 (not in the test) | -0.4 % | +0.3 % |
| elastic r 50 roller in a rigid r 100 bore, 35 kN/mm | +0.5 % | -0.8 % |

The first three do not improve with refinement (sizes 0.25, 0.125, 0.06 tried); they shrink with a/R instead. A rigid cylinder pushes along its own tilted
normal, which puts an outward shear on the block. Hertz ignores that shear, so I read this as a difference in the problem, not a mesh error.

## 8. Against the 17 Dec 2026 version

The older frictionless solver (same mortar idea, written independently) and this one were run on the same jobs, so on identical meshes (not in the test).
Dofs 4 k to 20 k.

| model | quantity | old | new | difference |
|---|---|---|---|---|
| NAFEMS roller, size 0.5 | peak pressure (MPa) | 3615.900 | 3615.913 | 3.6e-6 |
| NAFEMS roller, size 0.25 | peak pressure (MPa) | 3594.116 | 3594.123 | 2.1e-6 |
| same | largest nodal pressure difference, of the peak | | | 2.1e-6 |
| same | closed nodes | 36 | 36 | same set size |
| same | contact force (N) | 17533.878 | 17533.878 | below 1e-9 |
| same | largest overlap (mm) | 3.018e-3 | 3.018e-3 | none at 4 digits |
| same | peak von Mises, roller / block (MPa) | 2017.1705 / 2110.6169 | 2017.1705 / 2110.6169 | none at 8 digits |
| patch test, pair found automatically | pressure error | 3.5e-9 | below 1e-9 | |
| blocks pulled apart | largest gap (mm) | 3.761847e-4 | 3.761847e-4 | none at 7 digits |
| blocks pushed together | peak pressure (MPa) | 3.881325 | 3.881325 | 1.6e-14 |

(Peaks are over both faces of the slab; the test reads the z = 0 face, where the 0.25 case gives 3591.3 MPa, +0.17 % on Hertz, as the old report had.)
The contact matrices of the two codes agree to 3e-15. The 2e-6 that remains is solver round-off: the old code leaves 6.6e-9 mm of mean gap on
closed nodes of the 0.25 roller, this one 3e-15 mm. The two share the same formulation, so this checks the code, not the method. This roller
model (faceted gap, 100 x 100 block) is not the one in section 2.

All old test cases and limits are kept in `tests/test_solid_contact.py`. Two behaviours changed. The old verb solved one mesh; this one solves two and judges the
change, so a job with a fixed `mesh` is refused. The old verb limited overlap to 0.1 % of the displacement, which its own roller case would have failed.

## What the check refuses

Solved on two meshes. A limit is judged on the finer value moved to the unsafe side by the change between the meshes; the row gives both numbers.
Comparisons with published numbers above use the raw value. The check fails on:

| what | limit | whose number |
|---|---|---|
| no convergence, a body that slides or lifts off, force or complementarity error | 1e-6 relative | mine |
| too few nodes carrying pressure on a partly closed face | 10 | mine, from the Hertz runs |
| overlap between the surfaces | see below | mine |
| loaded faces that slide past each other | 5 % of the patch length along the slide | mine |
| closed fraction, where one is asked for | of the WHOLE face `select_a`; area with no partner within `search_mm` counts as open | |
| gap change larger than `search_mm` | `search_mm` | |
| bodies that end up inside each other away from a declared contact | 1e-5 of the body size, or the pair's overlap limit | mine |
| strain / rotation | 0.05 / 0.1 rad | mine |
| change between the two meshes | 5 % (a spec may set up to 30 %, and the row says so); sharp peaks: see below | lane brief |
| factor against yield, whenever a yield strength is given | 1, or `min_factor_of_safety` if that is asked | coordinator |
| second mesh not really finer | 1.3x the unknowns in every body, contact facets 1.05x smaller | reviewer / mine |

It refuses to run (BadJob) on an unknown or misspelt key at any level, no requirement at all, the same contact listed twice, `refine_factor` below 1.5,
friction above 1.5, E or yield in the wrong unit, a safety factor below 1, and a file with several solids that is not marked `"bonded": true`.

The node count matters: with 2-3 mm elements on a 0.5 mm Hertz patch BOTH meshes missed the contact and agreed on zero pressure, and an earlier
version passed that part. An independent reviewer then got more bad parts through (1 Jan 2027): a block slid 12 mm off a 10 mm support, a cantilever
tip pushed 2 mm into a ledge outside the search distance, a pad hanging half off its support and called closed, a misspelt limit that was never
checked, and `refine_factor` 1.0001. A second one found 1200 MPa on a 250 MPa yield passing because only `must_stay_closed` was asked. Each now fails or is refused, and each has a test.

**Peaks at sharp edges.** The elastic stress at a sharp edge grows without end as the mesh is refined, so a 5 % limit on it refused every ordinary part. A peak
pressure or peak von Mises stress is now excused when its value, moved by twice the change between the meshes, still clears its limit (ten times if
the change is above 30 %), or when the closed form for a contact edge clears it (see "Edges of a contact"). The row names each excused peak and its change. Force, closed area and displacement are never excused. At default settings (not in
the test, except the first):

| part | elements (mm) | judged factor / asked | mesh change of the peaks | verdict |
|---|---|---|---|---|
| pad on a wider jaw, 10 MPa, edge drawn sharp | 6 to 3 | none / 2 | | refused: no radius given |
| same, `edge_radius_mm` 1 | 6 to 3 | 1.04 to 1.21 / 2 | | refused: NOT PROVEN |
| block on a block, both end together | 6 to 3 | 12.0 to 9.7 / 2 | | pass |
| lug on a 10 mm pin, 1 kN | 3.5 / 2.1 | 4.2 / 1.5 | 20 %, then settled | pass, after two extra meshes |
| same lug | 5 / 3 | 3.5 / 1.5 before the error band | 60 % | fail: 8 nodes in contact, peak unsettled |

**Thin web away from the contact.** A 0.4 mm web between two r 9.6 holes carries 167 MPa nominal. Straight-sided tets reported 100 MPa. With curved meshes
and a second mesh that follows the strain energy, 18 settings (nine element sizes from 20 to 2 mm, `refine_factor` 1.5 and 2, mesh limit loosened to 30 %) all
reject it at a yield of 130 MPa.

## Known error of the peaks (not in the test, except where said)

Peaks were computed at default settings from several starting sizes on parts with a known answer. "Raw" is the finer of the two meshes, "judged" is that value raised by
the change between the meshes, which is what the check used before. Negative = too low = unsafe. All errors here are mesh error against the answer named.

| von Mises peak | true (MPa) | starting sizes (mm) | raw error | judged error |
|---|---|---|---|---|
| thin web | 162.5, finest meshes (161.4-163.3) | 20, 10, 6, 5, 4, 3.5, 3, 2.5, 2 | -1, -5, -10, -22, -15, -16, -13, -12, -8 % | 0, 0, -3, -6, -7, +163, +3, +2, +7 % |
| same web, as the STEP file of the review | 162.5 | 3 | -14 % | **-13.9 %**: both meshes say 140, change 0 % |
| bar 20 wide, hole d 8 | 107.75, finest | 12, 8, 6, 5, 4, 3, 2 | 0, -1, -5, -6, -8, -4, -4 % | +9, +6, +3, -3, -6, +2, -3 % |
| bar 40 wide, hole d 6 | 91.0, finest | 15, 10, 8, 6, 5, 4, 3 | -3, -1, -5, -6, -5, -1, -4 % | +4, +5, -2, -1, -4, +7, +6 % |
| stepped bar 30 / 20, fillet r 2.5 | 84.5, finest | 12, 8, 6, 5, 4, 3, 2 | -2, -2, -8, -4, -3, -5, -7 % | +9, +9, -3, +4, +11, 0, -3 % |
| shrink-fit hub | 175.0, Lame | 6, 5, 4, 3, 2 | +2, 0, 0, 0, 0 % | +4, +1, +2, +1, 0 % |
| ball on block, below the surface | 1406.9, Hertz | 0.5 a to 0.2 a (six) | +11 to 0 % | +13 to +1 % |
| NAFEMS punch, edge of the contact, CAD wedge | 510, finest (489-538) | 12, 10, 8, 6, 5, 4 | -39 to **-75 %** | -28 to **-73.5 %** |

| contact pressure peak | true (MPa) | raw error | judged error |
|---|---|---|---|
| shrink fit | 75, Lame | +1 to +25 % | +1 to +39 % |
| ball on block | 2269, Hertz | 0 to +30 % | +1 to +45 % |
| roller on block | 3585, Hertz | +1 to +4 % | +1 to +10 % |
| punch, at the edge | 925, finest (873-981) | -41 % at 3 mm, -44 % at 2 mm | -41 %, **-42.6 %** |

Reference differences, kept apart from the mesh error:

- Hole d 8: the handbook gives Kt 2.233 [8], 111.6 MPa. The finest mesh gives a largest principal stress of 110.5 (-1 %) and a von Mises of 107.75, which is lower because
  the bar is thick enough to hold some stress across it. Hole d 6: 92.0 by the handbook against 91.0.
- Fillet: Kt 2.076 [9], 83.0 MPa, against 84.5 from the finest mesh (+2 %).
- Punch, stress on the axis (the published number): our meshes agree within 3 % from 3 mm down. The 7 % to the published value is the reference mesh, see section 3.

**What the check does with it.** Every peak is raised by a band before it meets its limit. A spec can raise a band (`stress_error_band`, `pressure_error_band`), never lower it.

| peak | two meshes | after a mesh that is finer at the peaks |
|---|---|---|
| von Mises | x 1.20 (worst found 1.16) | x 1.05 (worst found 1.01) |
| pressure | x 1.05 (never found low) | same |
| edge of a contact, resolved | same bands; the raw peak was never low (0 to +37 %) | same |
| edge of a contact, not resolved | closed form x 1.05 (never low) | refused if that does not clear |
| rough peak beside a contact where no edge was found | x 8 von Mises, x 5 pressure (earlier bands, kept as a fallback) | same |

**Edges of a contact.** No constant band covers an edge: what is needed grows with facet size over the width of the zone that carries the peak (0.002-0.013 mm for radii 0.1-1 mm on steel at 40 MPa).
A reviewer's punch with a 0.2 mm radius passed at x 4. So every outward edge of a contact face is now found, with its radius from the curved mesh, and:

1. An edge where both parts end, or in a mirror plane, raises nothing. Sliding counts: blocks slid apart by 0.05 mm have an edge. An edge that stands open (no load within half a facet of it) raises
   nothing either. The other part's far side of a hole or slot is not its end (see "Small rings").
2. Otherwise the peak comes from a closed form. Beside an edge the pressure goes as K / sqrt(s), so the force in a strip three facets wide gives K, which a coarse mesh gets right. Peak pressure =
   1.074 (K^2 E* / R)^(1/3) ([10], equation 8), zone width (1.5 pi K R / E*)^(2/3) (equation 5). Von Mises = 0.54 of the peak pressure: my measurement, 0.49-0.54 in 24 plane-strain runs of the reviewer's 2D code.
3. If that clears the limit, the edge passes. If not, and a mesh under 100 k unknowns can do it, up to two more meshes resolve the edge (1.5 facets across the zone, then twice as fine) and the
   mesh is judged. If no mesh can, the check refuses and names the edge, its radius, the element size needed and the radius that would clear.
4. An edge drawn perfectly sharp has no finite peak. Without `edge_radius_mm` on the contact the row says "not judged: edge drawn sharp" and fails, unless even a 0.001 mm radius would clear the limit.
5. Or the contact says `"edge_indentation": "accept"`, see the next section. The refusals name both ways out.

The pressure limit goes the same way. Closed form / true on coarse meshes, 66 runs (E ratio 1/3 to 13, radius 0.1-10 mm, 10-160 MPa, half-plane punch and NAFEMS punch): pressure 1.06-2.17, von Mises 1.07-2.24.

| judged / true, radius (mm) | 0.1 | 0.2 | 0.5 | 1 |
|---|---|---|---|---|
| reviewer's punch, 40 MPa, von Mises (3, 2, 1.5 mm elements) | 1.85-1.94 | 1.65-1.73 | 1.44-1.49 | 1.32-1.34 |
| same, pressure | 1.76-1.85 | 1.60-1.68 | 1.37-1.42 | 1.28-1.31 |

These four cannot be resolved (zone 0.002-0.013 mm) and rest on the closed form. Resolved ones, judged / true in the runs at a true factor of 1.35: NAFEMS punch 1.24-1.30 (12 to 5 mm), half-plane punch
with a 10 mm radius 1.25-1.34 for von Mises and 1.36-2.24 for pressure. The smallest is 1.24, so true / judged was at most 0.81.

Facets against the edge zone, half-plane punch, R 10 mm, raw peak / true:

| load (N/mm) | facet / zone | pressure | von Mises, punch / block |
|---|---|---|---|
| 20000 | 0.97, 0.64, 0.45, 0.33, 0.24, 0.19 | 1.36, 1.24, 1.13, 1.09, 1.04, 1.02 | 1.13, 1.25, 1.20, 1.17, 1.11, 1.07 / 1.00, 1.15, 1.19, 1.18, 1.11, 1.06 |
| 4000 | 0.91, 0.61, 0.51, 0.33 | 1.24, 1.32, 1.37, 1.21 | 1.07, 1.25, 1.22, 1.10 / 1.03, 1.22, 1.17, 1.11 |

**Second edge case: flat punch with rounded edges on a half-plane.** The edge bands were x 4 and x 2 and rested on the NAFEMS punch alone. The pressure under a flat punch (half-width b = 10 mm, edge
radius R) has a closed form [10, equations 11-12, no moment]. I also inverted the half-plane integral numerically: the two agree to 1e-9 in shape, and [10]'s peak formula (equation 8) to 0.2 %. The true von
Mises peak is integrated from that pressure, plane strain. Model: punch E 900 GPa on a 100 mm deep block of 70 GPa, 2 mm thick, half by symmetry, no friction. Check of the model, R 10,
20 kN/mm, elements 0.5 / 0.25 / 0.15 / 0.11 of the edge zone: pressure +28 / +7.0 / +0.5 / +0.6 %, von Mises +16 / +17 / +7 / +6 %.

"Needed" is true / judged in the block, over starting sizes 8, 5, 3, 2 mm (two meshes) and 8, 5, 3 mm (after one or two local meshes). Facets are 1.3-2.4 mm on the punch.

| R (mm), load (N/mm) | edge zone (mm) | von Mises needed, two meshes | after local meshes | pressure needed, two meshes | after local meshes |
|---|---|---|---|---|---|
| 10, 20000 | 0.94 | 0.9-1.2 | | 0.4-0.8 | |
| 10, 4000 | 0.33 | 1.5-2.1 | 1.0-1.6 | 0.7-1.1 | 0.8-1.3 |
| 3, 4000 | 0.15 | 2.8-3.8 | 1.4-2.2 | 1.1-2.1 | 0.6-1.7 |
| 1, 6000 | 0.092 | 3.5-4.1 | | 0.2-1.5 | |
| 1, 2000 | 0.045 | 5.1-6.7 | 2.0-5.7 | 0.3-2.2 | 0.3-**4.5** |
| 0.3, 2000 | 0.020 | 4.1-**7.7** | 4.2-**7.6** | 2.0-**3.3** | 0-3.4 |

The last table is from the earlier version, without the closed form. It is why a constant band was given up.

What it costs: a pad on a wider jaw at 10 MPa is refused against 150 MPa and a factor of 2, even with a 3 mm edge radius (judged 284 MPa, factor 1.63), unless the dent is accepted. That is elastic edge stress the mesh alone never showed
(it gave 23-31 MPa). The closed form is up to 2.2 times too high when the pressed parts are equally stiff or the punch is the softer one, so some sound parts are refused.

If only a band or an unsettled peak stands in the way, up to two more meshes are made with three times smaller elements at the peaks alone. On the web, holes and fillet that cut the raw
error to at most 2.7 %. If that is not enough, the row says the result is INSIDE the known error band and what would clear it.

Does it work? With the limit set so that the true factor is 0.99, all 89 runs were refused: web 9, holes 14, fillet 7, hub 5, ball 6, NAFEMS punch 6, reviewer's punch 24, half-plane punch 18.
With a true factor of 1.35, 49 of 89 passed:

| part | passed | refused because |
|---|---|---|
| holes, fillet, hub | 26 of 26 | |
| web | 3 of 9 | starting sizes of 3.5 mm and above: displacement not settled |
| ball | 5 of 6 | coarsest: 8 nodes in contact |
| NAFEMS punch | 5 of 6 | 4 mm: overlap, and no room for a finer mesh |
| reviewer's punch, radius 1 mm | 6 of 6 | |
| reviewer's punch, radius 0.1-0.5 mm | 0 of 18 | closed form 1.37-1.94 x true |
| half-plane punch, R 10, von Mises | 4 of 5 | one unsettled at 3 mm |
| half-plane punch, R 10, pressure | 0 of 5 | computed peak falls with each mesh, so it is raised by a large change |
| half-plane punch, R 3 | 0 of 8 | overlap or too few nodes, and no mesh fine enough |

Before this, the coarse NAFEMS punch was refused at a true factor of 3.

**Cost.** Resolving an edge took 15 s to 5 minutes (machine busy). The other extra meshes took 2-15 s on the small parts, 40-80 s on the ball and about 4 minutes on the lug at 3.5 / 2.1 mm (95 k unknowns, machine busy with other jobs).

**Small rings: a false pass, found by the bolted lane and closed on 2 Jan 2027.** Where a ring sits over a hole of its own size, the plate begins again on the far side of the hole. On coarse facets that
place lay within the strip looked at, and the ring's outer rim was taken for hanging free. Of 64 runs of a square washer with a sharp rim (half-widths 1-3 to 8-12 mm, 8 and 20 MPa, two thicknesses, two mesh
sizes) 7 passed; now none. Such a rim is now pressed unless the plate really begins only inward of it. On 12 rings (8 square, 4 round) and three meshes each, every outer rim edge is found. The largest K
of the square ones agrees within 3 % between meshes; the round 3.2-6 mm ring on a 3.2 mm hole gives 30, 17, 17, because on the coarse mesh the chords of the two holes do not match. That is on the safe side.

Lapped plates touching only in the middle had edge pressure at their open ends, and a sound lap was refused at 12, 6 and 4 mm elements. At 4 mm it now passes. At 6 mm no edge is left, but the displacement
still moves by 7.5 %; at 12 mm the patch has too few nodes and the facets cannot show that the ends are open.

**Accepted edge indentation.** Pressed edges yield in a tiny zone and stop. With `"edge_indentation": "accept"` on a contact its edge peaks are not judged. At the asked safety factor SF, all of these must hold instead:

| row | limit | whose number |
|---|---|---|
| mean pressure over the loaded area | yield of the softer part / SF, or `max_pressure_mpa` if lower | coordinator |
| mean pressure over the outer 10 % of the contact width, at the worst edge | same | width mine |
| reach of the yielded zone at SF x load: 1.66 (K / yield)^2 | 10 % of the smaller of contact width and thinnest section under the edge | mine |
| stress everywhere outside that zone | as before, x 1.20 | |
| a row that names what is not covered: fatigue, fretting, brittle materials, hardened fits, sealing faces | | |

Both parts need a yield strength of at most 1000 MPa (mine). Each must be one of the metals in `materials.py` or say `"ductile": true`; otherwise it is refused. An overlap under 0.0001 mm is allowed (mine).

Checks of the numbers behind it. Elastic zone under a rigid sharp punch, integrated from its closed-form pressure at mean pressures of 10-40 % of yield: 1.00 x the formula 0.83 (K / yield)^2, which is then
doubled for the load that yielding sheds (Irwin's estimate, textbook, source not looked up). Strip pressure under that punch: 2.05 x the mean; the check gives about 2.7, error bands included.

How far from collapse is an accepted part? Limit loads by `solid_plastic`, yield 250 MPa, pressure on the contact footprint:

| case | limit load | largest load accepted at SF 1 | at SF 2 | limit / accepted, SF 1 / SF 2 |
|---|---|---|---|---|
| 10 mm wide punch on a deep block, the punch itself | 288.6 MPa (plane strain: 1.155 x yield = 288.7) | 93 MPa | 46 MPa | 3.1 / 6.2 |
| same, the block | 721 MPa (Prandtl, (2 + pi) x shear yield = 742) | 93 MPa | 46 MPa | 7.7 / 15 |
| pad on a 2 mm flange sticking out 20 mm | 2.71 MPa | 1.2-1.4 MPa | 0.60-0.72 MPa | 1.9 / 3.8 |

Tried to break it (refused = at least one row fails):

| case | verdict |
|---|---|
| reviewer's punch, radius 0, 0.1, 0.2 mm, 40 MPa on a yield of 200, SF 1 | accepted, 1.8 x in hand (mean pressure is 20 % of yield); at radius 0.1 the 3 and 2 mm meshes are refused because the second mesh was not finer |
| same, 90, 120, 180 MPa | refused: strip, and from 120 MPa the dent |
| square punch at 50 and 90 % of yield, SF 1 | refused: strip; at 90 % also dent and stress |
| thin flange, 0.4 / 0.8-3 MPa | accepted / refused on the bending stress; the contact rows alone would pass it |
| eccentric 20 mm pad, 2 kN, 5 mm from its edge / 2 mm from it | accepted / refused: strip, dent, stress |
| same, 6 kN | refused |
| knife edges 0.05, 0.2, 0.5, 1 mm wide | refused |

**Overlap limit (my choice).** The larger of 5 % of the gap change, and the overlap that would push back with 25 % of the peak pressure:
d = 0.25 p_peak 2h / (pi E*), from the half-space result that a surface wave of height d and length L carries a pressure wave pi E* d / L, with L = 2h the
shortest wave the mesh holds. (That formula is textbook; I did not look up a source.) The first rule alone gave nanometres for faces that already touch and
rejected a sound part. Measured overlap, as a fraction of the peak pressure by this formula:

| case | fraction | verdict |
|---|---|---|
| closed clamped faces | 0.01 | accepted |
| NAFEMS roller, 1.0 / 0.25 mm | 0.09 / 0.04 | accepted |
| Hertz balls, size 0.5 a to 0.12 a | 0.10-0.20 | accepted here; the coarse ones fail on node count or mesh change |
| jaw in `examples/cad/solid_checks` | 0.16 | accepted (4.3e-6 mm against 6.9e-6) |
| punch, edge size 1.0 / 0.25 mm | 0.83 / 0.06 | rejected / accepted |
| contact missed by the mesh | no pressure, so no allowance | rejected |

## Everyday contacts (2 Jan 2027)

A blind set by an author who had not seen the code (`docs/benchmarks/blind_solid.md`) passed 0 of 3 sound contacts. Same cases, unchanged, now
(`python tools/blind_solid.py <id>`; one process, one core of a shared 4-core machine):

| blind case | margin by hand | before | now | time | peak memory |
|---|---|---|---|---|---|
| con_r01 levelling foot, crown R 100, 70 N | 1.99 | killed at 8.5 GB after 272 s | passes; peak 200.8 MPa, Hertz 200 | 42 s | 3.4 GB |
| con_r02 two pads, 50 kN | 2.16 | refused on the clamped rim | passes | 5 s | 0.8 GB |
| con_r03 press fit, flush ends | 2.03 | refused (/ 8, and a hub that spins) | passes; hub 184.6 MPa, Lame 184 | 13 s | 1.3 GB |
| con_w01 roller on rail, 4 kN | 0.455 | no verdict in 300 s | refused; peak 1426 MPa, Hertz 1400, allowed 1000 | 46 s | 2.7 GB |
| con_w02, con_w03 | 0.47, 0.41 | refused | refused | 7 s, 12 s | 0.9 GB |

What changed:
- Solver: multifrontal Cholesky (from `solid_buckling`) instead of SuperLU, and the unit-force solves visit only the blocks between the contact nodes and the
  root. The mesh asked for is judged against a coarser one when it has over 35 000 unknowns or its refinement would be too large.
- Hertz: a ball or a parallel roller against a flat, a ball or a roller, no friction, patch under a tenth of the radius, no other face within 4 half-widths
  or 2 facets. Peak pressure and von Mises come from the closed form for the force found; the largest stress of the mesh around that zone is added. It then
  takes facets of about 0.7 half-widths instead of 0.2: a crown on a plate took 7 s instead of 40 s.
- Rim of a clamped face: read from one wall thickness away and led back, as `solid_common` does; nodes nearer to a contact, and holes and fillets, keep their own
  stress. A cantilever pushed through a contact came out at 247.7 MPa at its root (bending formula 246.8).
- The x8 band for a rough peak beside a contact needs a place where the facing area really ends: not where both parts end together, not where the gap opens
  smoothly, not beside a support point.
- A turn or shift of a whole body along which no load and no contact pushes more than 1 % of its force is left out of the mesh-change row, and named there.

Eight sound contacts of our own (margin 2.3 to 2.8) and eight wrong twins (0.52 to 0.75), `python tests/breakit/contact_everyday.py`, margins worked out by hand: **8 of 8
pass, 8 of 8 are refused**. On the first run 1 of the 8 passed; the set was then used to mend the tool, so it is no blind test. One case was changed: the lug first
had a pin longer than the lug, whose bending puts the load on the lug's edges, which the hand margin had left out.

| contact | margin | judged factor | twin | judged factor |
|---|---|---|---|---|
| half pin in a lug | 2.32 | 1.92 | 0.52 | 0.48 |
| machine foot on a plate (dent accepted) | 2.37 | 2.64 | 0.55 | 0.62 |
| three stacked plates, 1.2 asked | 2.61 | 2.09 | 0.75 | 0.60 |
| hub on a longer shaft (dent accepted) | 2.41 | 1.67 | 0.64 | 0.52 |
| roller on a hard rail | 2.57 | 1.47 | 0.64 | 0.37 |
| two clamped plates | 2.61 | 1.92 | 0.71 | 0.53 |
| shaft in a v-block | 2.69 | 1.57 | 0.63 | 0.37 |
| crowned foot on a plate, both elastic | 2.75 | 2.09 | 0.69 | 0.52 |

The foot's margin is on the pressure beside its edge, the judged factor is on von Mises. The Hertz cases lose about a third because the stress around the patch is added to
a closed form that holds part of it: a roller with a true margin under about 1.75 is refused.

Not covered: Hertz with friction, crossed rollers, a ball in a groove, or a ball or roller whose `surface_a` / `surface_b` is not given (the mesh must then resolve the
patch); a square-ended roller on a longer elastic rail (its ends are edges drawn sharp); a pin that bends in its lug; a job over the limits above.

## Known limits

- Small displacement and small sliding; the gap and partner facets come from the unloaded shape. No self-contact. Linear elastic.
- The sliding, strain and rotation rows refuse what this method cannot answer; they do not correct for it. Nothing is searched again after the parts move.
- The undeclared-overlap row tests mesh nodes only, so a feature that passes between nodes can be missed. It sees overlap, not touching.
- CAD meshes are curved (quadratic), and refused if their volume is more than 0.5 % off the CAD volume. An STL or a mesh given in Python stays straight-sided; its
  curved contact faces need `surface_a` / `surface_b`, spheres and cylinders only. The shrink fit gives Lame's 75 MPa within 1 % with and without them.
- A body folding onto itself is not checked; the overlap row says so.
- The closed form for contact edges is plane strain and frictionless. It was not checked at a CORNER where two contact edges meet, where the pressure is higher, nor with friction, which adds shear.
  Nor where a notch or a second edge lies within a strip of the edge. The mesh's own peak is still judged there, with the ordinary bands.
- It is elastic. Local yielding at a pad's edge is often accepted in practice: `edge_indentation` is the switch for that.
- An edge that is recognised as neither sharp nor rounded (a fine chamfer counts as sharp corners) is judged as sharp. `edge_radius_mm` is taken on trust.
- `solid_bolted_fe` uses this contact solver but not these edge rules. It has its own: stress closer than 0.1 bolt diameters to a clamped edge is not judged.
- `edge_indentation` is judged on a closed form without friction. Friction adds shear at the edge, which makes the dent larger by an amount not measured here.
- Rigid sliding that no load drives is left at zero; one that a load drives is refused.
- With contacts "auto", surfaces that face each other twice within `search_mm` are refused; list that pair by hand.
- Friction has no published check where a body slips as a whole; only benchmark 1 is checked to better than 1 %.
- The stiffness factorisation dominates: 56 k dofs in one compact body took 30 s and 1.0 GB. It is counted from the pattern first; above 2.5 GB for all bodies or about 50 s for one (our choice) the job is refused and nothing is solved.

## Sources (read 1 Jan 2027)

1. Code_Aster V6.03.154 (SSNP154), pages 2-10: https://ericca.uqtr.ca/fr14.4/man_v/v6/v6.03.154.pdf
2. COMSOL "Cylinder Roller Contact", page 4: https://doc.comsol.com/6.3/doc/com.comsol.help.models.sme.cylinder_roller_contact/models.sme.cylinder_roller_contact.pdf
3. Code_Aster test inputs ssnp154b.comm and ssnp154d.comm (VALE_CALC, PRECISION): https://gitlab.com/codeaster/src/-/tree/main/astest
4. Code_Aster V6.01.122 (SSNA122), pages 2-8: https://ericca.uqtr.ca/fr14.4/man_v/v6/v6.01.122.pdf
5. https://en.wikipedia.org/wiki/Contact_mechanics, "Contact between a sphere and a half-space"
6. Code_Aster V6.04.104 (SSNV104), pages 2-5: https://ericca.uqtr.ca/fr13.6/man_v/v6/v6.04.104.pdf
7. https://www.simscale.com/docs/validation-cases/hertzian-contact-between-two-spheres/ , Table 2
8. https://amesweb.info/stress-concentration-factor-calculator/central-circular-hole-in-plate.aspx (after Pilkey, Formulas for Stress, Strain, and Structural Matrices, 2nd ed.)
9. https://amesweb.info/stress-concentration-factor-calculator/shoulder-fillets-in-flat-bar.aspx (same book)
10. Truelove, Hills, Blades, "Flat and rounded contacts", J. Strain Analysis 58(2), 2023, equations 8, 11, 12: https://ora.ox.ac.uk/objects/uuid:06d1b069-782e-4104-8f76-354c5dcbdda5/files/rzw12z611p .
    It cites Ciavarella, Hills and Monno 1998 for the punch; that paper itself was not read.
