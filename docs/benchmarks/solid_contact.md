# solid_contact accuracy report (simulation only, nothing built)

`phlasma.cad.solid_contact` (verb `solid_contact`): frictionless contact between two or more linear-elastic parts, each meshed
on its own with Netgen 10-node tetrahedra (P2, scikit-fem, as `solid_fea`). Numbers below come from `tests/test_solid_contact.py`
and the same set-up at other mesh sizes (17 Dec 2026, Python 3.13, 4 shared cores; the whole test file runs in 19 s).

## Method and why

Sources read 17 Dec 2026:

| Option | What the source says | Read at |
|---|---|---|
| Mortar + primal-dual active set | Hueber & Wohlmuth, "A primal-dual active set strategy for non-linear multibody contact problems", CMAME 194 (2005) 3147-3166: mortar, dual multipliers, active set = semi-smooth Newton; Hueber, Stadler & Wohlmuth, SIAM J. Sci. Comput. 30 (2008) 572-596 extends it to 3D Coulomb friction with no regularisation or penalty | search records; https://cims.nyu.edu/~stadler/papers/friction3d.pdf |
| Quadratic elements | Popp, Wohlmuth, Gee & Wall, SIAM J. Sci. Comput. 34(4) (2012) B421-B446 (dual quadratic mortar, 6-node triangles need a basis transformation); Wohlmuth, Popp, Gee & Wall, Comput. Mech. 49 (2012) 735-747: a priori estimates hold when the multiplier basis functions have a local positive mean value | abstracts only (full texts not read) |
| IPC barrier | Li et al. 2020; "Convergent Incremental Potential Contact" (arXiv 2307.15908, 2023) notes the original discrete IPC potential does not converge under refinement; barrier keeps a small positive gap d-hat and needs CCD line search | https://arxiv.org/abs/2307.15908v1 |
| Penalty / augmented Lagrangian / Nitsche | the COMSOL roller tutorial compares all three against Hertz | see benchmark 1 |

Chosen: **segment-to-segment mortar** (each slave triangle clipped against the master triangles projected on its plane, gap
integrated exactly with a 6-point degree-4 rule), **P2 displacement with P1 (vertex) pressure multipliers** (hat functions have a
positive mean on every P2 triangle, the condition in the 2012 Comput. Mech. paper; unlike P2 corner functions, which integrate to
zero), and an **exact complementarity solve** (primal-dual active set on the condensed contact matrix; BVLS fallback). No penalty
stiffness to tune, so penetration is a discretisation error, not a parameter. IPC was not chosen: it is built for large
deformation dynamics, it holds a finite gap instead of contact, and its convergence under refinement needs the 2023 continuous
reformulation. Parts held only by contact get weak springs for the first active-set search, then the springs are removed and the
active set is re-solved exactly (the pattern described in the COMSOL tutorial); the test checks the springs carry 0 N.

## 1. Hertz line contact: NAFEMS cylinder roller, frictionless (plane strain)

Steel roller on an aluminium foundation, 35 kN/mm line load, plane strain. Targets **contact half-width 6.21 mm, peak pressure
3585 MPa**, read 17 Dec 2026 in the COMSOL tutorial "Cylinder Roller Contact"
(https://doc.comsol.com/6.4/doc/com.comsol.help.models.sme.cylinder_roller_contact/cylinder_roller_contact.html and the 6.3 PDF),
which bases it on A.W.A. Konter, *Advanced Finite Element Contact Benchmarks*, NAFEMS 2006 (not read). The page does not print the
radius or moduli; **R 50 mm, E 210 / 70 GPa, nu 0.3 are my inference**: with Hertz b = sqrt(4 F R / (pi E*)), p0 = 2 F / (pi b),
1/E* = sum (1 - nu^2)/E (Johnson, *Contact Mechanics*, 1985, as given at https://en.wikipedia.org/wiki/Contact_mechanics, read
17 Dec 2026) they give 6.2146 mm and 3585.4 MPa, matching both printed targets.

Model: half symmetry (x >= 0), quarter disk loaded by a uniform traction on its cut face y = R, foundation 100 x 100 mm (MY CHOICE;
COMSOL's size not printed) fixed in y at the bottom; one-layer extruded slab, z fixed on both faces (plane strain). Contact zone
refined to h. "Edge" = last vertex with pressure > 0 and the next vertex. b fit = least squares of p^2 against x^2 (Hertz shape).

| h (mm) | dofs | peak p (MPa) | error | p0 fit | b fit (mm) | error | edge (mm) | max penetration (mm) | time |
|---|---|---|---|---|---|---|---|---|---|
| 0.5 | 14 292 | 3596.1 | +0.30 % | 3597.5 | 6.182 | -0.52 % | 5.74-6.43 | 0.0024 | 3 s |
| **0.25 (test)** | 20 034 | 3591.3 | **+0.17 %** | 3591.3 | 6.236 | **+0.35 %** | 6.04-6.49 | 0.0030 | 8 s |
| 0.125 (maxh 4) | 36 837 | 3592.0 | +0.18 % | 3583.8 | 6.274 | +0.95 % | 5.83-6.13 | 0.0017 | 7 s |

Test bars: peak and fitted p0 within 1 %, fitted b within 2 %, the Hertz edge between the last active and first inactive vertex,
penetration < 0.005 mm (2 % of h; the Hertz approach scale b^2 / 2R is 0.39 mm), equilibrium < 1e-6 (measured 2.5e-12), springs 0 N.
The pressure shows a small node-to-node wiggle near the contact edge (P1 multipliers on a P2 surface); the fitted b does not
converge monotonically (it depends on which vertices sit near the edge). The roller also feels -925 N of x-force from the curved
contact normals; the symmetry plane reacts it.

## 2. Two-block patch test (non-matching meshes)

Lower block 10 x 10 x 5 mm, E 200 GPa, nu 0.3, maxh 2.5; upper block 10 x 10 x 5 mm, E 70 GPa, nu 0.33, maxh 1.7 (meshes do not
match, materials differ, so the faces slide relative to each other); 10 MPa on top; roller supports. Pair found automatically
(finer side = slave).

| | target | result |
|---|---|---|
| contact pressure at all 50 slave vertices | 10 MPa | 9.99999999 to 10.00000001 (max error 8.5e-10) |
| normal force | 1000 N | 1000.000000000 N |
| max penetration | 0 | 1.2e-13 mm |
| equilibrium (global / each part) | 0 | 1.3e-15 / 1.4e-15 |

Exact because the mortar integrals are exact over the clipped polygons and a uniform pressure lies in the P1 multiplier space.

## 3. Gap opens when loaded apart

Same blocks, upper block fixed on its top face, 500 N traction on its bottom (contact) face pointing away: all multipliers exactly
0, no active vertex, positive weighted gaps. Reversing the load closes the contact with non-negative pressure and penetration
< 1e-6 mm.

## Known limits

Frictionless only (Coulomb friction, bonded contact and initial interference fits not implemented); small sliding and small strain
(contact geometry built once in the undeformed shape, linearised gap along the slave facet normal); straight-sided tets so curved
contact faces are faceted at the mesh size; the condensed solve forms K^-1 B^T for every candidate slave vertex, fine for hundreds
to a few thousand constraints but not for very large contact zones; no sphere (3D Hertz point contact) benchmark yet; pressure is
the multiplier value at the slave vertices and is not smoothed; prescribed non-zero displacements are not supported (force loads
only).
