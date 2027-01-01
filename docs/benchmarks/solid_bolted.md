# solid_bolted_fe accuracy report (simulation only, nothing built)

`phlasma.cad.solid_bolted_fe`: bolted joints with preload between solid parts, on top of `solid_contact` (10-node tetrahedra, mortar contact,
Coulomb friction). Verb `phlasma cad solid_bolted`, verify stage `bolted_fe` (the stage `bolted` stays the hand formula in lifecycle.py).
A bolt is an elastic bar tied to the metal under head and nut or to the thread wall ("beam", default), or a real solid with a pretension cut ("solid").
Tighten to F, lock the length, apply the loads; once at the smallest and once at the largest preload, each on two meshes. Numbers come from
`tests/test_solid_bolted.py` unless marked (not in the test); 1 Jan 2027, Python 3.13; the file (44 tests) took 53 s on a 4-core machine shared with other jobs (load 3-5).

## Summary

| case | published | ours (finest) | error | source |
|---|---|---|---|---|
| Ansys VM-WB-MECH-028, pretension cut: adjustment for 19.635 N | 1.0e-4 mm | 1.00016e-4 | +0.02 % | [1] |
| CERN blind flange (after VDI 2230 example B5), FE: bolt force | 143.7 kN | 143.62 | -0.06 % | [2] |
| same: load factor | 0.062 (FE); 0.0515 (VDI by hand) | 0.0573 | -7.6 %; +11 % | [2] |
| same: bolt moment | 7.5 Nm | 7.81 (8.54, 7.24 on coarser meshes) | +4 % | [2] |
| same: clamp force left at 89 kN | 70.8 kN | 70.66 | -0.2 % | [2] |
| Strathclyde joint: stiffness of bolt / whole joint when tightened | 0.18e6 / 0.150e6 N/mm | 0.177e6 / 0.156e6 | -2 % / +4 % | [3] |
| same: stiffness of the parts alone | 0.90e6 (simple FE), 1.06e6 (detailed FE) N/mm | 1.31e6 | **+45 %, +23 %** | [3] |
| same: bolt force over preload at P = 0.7 F | 1.0205 simple FE, 1.0113 detailed FE, 1.0275 test | 1.0114 | **rise 0.56x, 1.01x, 0.41x** | [3] |
| stiffness of two steel plates, l/d 1, 2, 4 (fit to FE) | 4.906, 3.582, 3.060e6 N/mm | 4.518, 3.044, 2.475e6 | **-8, -15, -19 %** | [4] |

Values from figures (1.0205, 1.0113, 1.0275) were read off a plot, good to about 0.001. The bold rows are explained below.

## 1. Pretension cut

Half round bar d 50 x 1000 mm, both ends held, E 2e5, nu 0. Adjustment 1.00015e-4 mm with 11514 unknowns, 1.00016e-4 with 13803 (not in the test);
stress 0.0200 MPa everywhere, as published.

## 2. CERN blind flange

Cap on a cylinder, 22 MPa inside, one M16 12.9 of fifteen in a 24 degree sector, tapped 30 mm deep. Beam bolt.

| unknowns | bolt force | load factor | moment | clamp at 89 kN | time |
|---|---|---|---|---|---|
| 7005 | 143.62 kN | 0.0577 | 8.54 Nm | 70.68 kN | 2 s |
| 19617 | 143.62 | 0.0573 | 7.24 | 70.66 | 4-6 s |
| 52491 (not in the test) | 143.62 | 0.0573 | 7.81 | 70.66 | 18 s |

Forces settle at once. Bolt bending wanders by 10 % between meshes because it follows the small tilt of the head; it is 3 % of the bolt's stress here.

## 3. Strathclyde joint

Two d 44 x 15 discs, 6.35 mm bolt, 6 kN preload, 4.2 kN pull on the inner wall.

| model | bolt force / preload, x1 mesh | 1.5x finer (not in the test) | pull spread over the whole wall (not in the test) |
|---|---|---|---|
| solid bolt | 1.0114 | 1.0114 | 1.0125 |
| beam bolt (not in the test) | 1.0093 | 1.0092 | 1.0102 |

We match the authors' detailed model, not their simple one, although ours resembles the simple one. To find out which is right I wrote a separate
axisymmetric model (Q2 quadrilaterals, node-by-node contact, no phlasma code; not in the repository): it gives 1.0114 with the pull at the wall's end and 1.0121
over the whole wall, unchanged from 4610 to 71078 unknowns, and a joint stiffness of 1.52e5 N/mm. So this solver solves the joint as I read the paper. The paper
does not give the exact load nodes or the bolt head height. The measured rise is 2.4 times ours, and no model in the paper reaches it either.
An earlier run of mine gave 1.0207, seemingly perfect against the simple model; it was luck: a coarse mesh had picked a lopsided patch of wall for the load.
The stiffness of the parts alone depends on where their shortening is read (we use the mean over the bearing area); the joint total does not.

## 4. Stiffness of the clamped plates

Wileman's formula k = 0.78952 E d exp(0.62914 d/l) as printed in [4] eq. 19. l/d 1, 2, 4: 4.669, 3.133, 2.528e6 on the first mesh, 4.518, 3.044, 2.475e6 on the second
(only l/d 2 on the first mesh is in the test). We are softer, for two reasons, neither an error of the contact: a bar presses evenly and lets the face
dish, where a rigid washer would not; and real faces may open outside the pressure cone. With the two plates fused we are at -4, -12, -18 % (not in the test).
Against the 30 degree cone (Shigley) on the same plates: -16, -17, -12 % (not in the test).
Parts that are too soft put a little too much of the load into the bolt (safe for the bolt) and lose a little too little clamp force (unsafe), both by embedding and under load.

## 5. Against lifecycle.bolted_joint

M12 8.8, 60 Nm, two d 42 x 16 steel pucks, 8 kN pull; the preload range is identical by construction (19.2 to 40 kN).

| | hand formula | FE, pull at the heads | FE, pull near the interface |
|---|---|---|---|
| bolt stiffness (N/mm) | 5.45e5 | 3.49e5 | 3.49e5 |
| parts stiffness (N/mm) | 2.43e6 | 1.76e6 | 1.76e6 |
| load factor | 0.183 | 0.117 | 0.004 |
| bolt force at most (N) | 41460 | 40940 | 40030 |
| clamp left at least (N) | 12695 | 12170 | 11330 |
| closed share of the cone | not judged | 94 % | 48 % |

- Bolt: the formula takes the grip length only. We add parts of head, nut and engaged thread (VDI 2230 lengths), so our bolt is 36 % softer.
- Load factor: the formula assumes the pull acts right under the heads. Real pulls enter lower down, and then almost none reaches the bolt.
- The hand formula is therefore safe for the bolt and **unsafe for the clamp force** (12 % too much left here). It also cannot see the plates opening at the
  rim: it calls this joint good with 2.9 times reserve, and the FE check rejects it because more than half the cone is open.

## 6. Slip

Closed form: past the slip load the faces carry exactly mu N and the bolt the rest. 6 kN sideways against 2.9 kN of friction: friction part right to 0.2 %.

## Defaults that are my choice

`min_closed_fraction` 0.5, `min_clamp_left` 0.1, `max_slip_mm` 0.01, `min_proof_factor` 1.1, `min_bearing_ring` 0.95, and the bearing limits (see `_bearing_limit`).
I first set the closed share to 0.7 and lowered it to 0.5 after two joints I consider sound (an edge-loaded M12 pair, an aluminium arm) came out at 67-71 %. It is a judgement,
not a code value; a joint that must seal or resist fatigue needs more. `min_slip_factor` 1.3 is the hand formula's.
The displacement under load is reported but not held to the mesh limit, because nothing here judges it; every judged number is.

## Ways to get a bad joint past the check, tried

| attempt | result |
|---|---|
| no hole; hole beside the axis; hole smaller than the bolt | refused |
| hole at an edge, a slot under the head, hole too large for the head | refused below 95 % of the bearing ring; just inside it the bearing pressure fails |
| no room for head or nut; `at` off the face; tilted axis | refused |
| tapped hole missing, too large, too shallow, too short, near an edge | refused |
| two bolts in one place; no contact; no load; nothing fixed | refused |
| contact declared on a scrap of the faces | the share is of all metal facing metal in the cone, not of the declared area: 5 %, fails |
| a third plate whose contact is not declared | not converged, fails |
| a fix that carries the load before it reaches the joint | row with the share that passes; under 5 % fails. Above that only the text tells |
| no friction or too much shear | slip and friction rows fail |
| overtightened, undertightened, torque in Nmm | fails (proof, clamp force, strain) |
| bolt modulus in GPa, yield in Pa, proof 5800 MPa | refused (the last was accepted before) |
| wide thin washer | the washer widens the bearing area only by its 30 degree cone |
| scatter 1, embedding 0, friction 0.9, nut factor 0.06, loosened limits | accepted, and the row says whose claim it is |
| mesh limit 5, refine factor 1, strings, NaN, true as a number, misspelt keys | refused |
| solver stopped early | NOT CONVERGED, fails |

## Not covered

- Fatigue, loosening, thermal preload change, creep, plastic bolts or parts, gaskets. One load set per spec: run the opposite load as a second spec.
- All bolts are at the smallest preload together, then all at the largest; tightening order and one loose bolt among tight ones are not tried.
- A beam bolt's head cannot slide or lift off the part; lifting is detected from the bending and fails. Shank against hole wall is not modelled: slip is rejected instead.
- Washers as parts (solid model), solid bolts in tapped holes, half bolts on a symmetry plane (refused by the bearing ring), countersunk heads, wrench access.
- Bolt moments are good to 10-15 %. The closed share moves in steps of a node: joints near the limit fail on the mesh row; use a finer `bolt_mesh_mm` and `maxh_mm`.
- A three-plate stack with 4 kN at one edge fails that way at 8 and 12 mm meshes.
- Hole size is checked on the mesh's own corners, so STL and CAD both work; roundness, position tolerance and thread quality are not.
- False inputs inside plausible bounds (a wrong class, an optimistic friction) cannot be caught.
- No T-stub benchmark: I found no source whose numbers I could read. VDI 2230 itself was not read, only as quoted in [2].

## Run times (two meshes, two preloads each)

M12 pair 8 s, two-bolt shear lap 14-24 s, aluminium arm with two M8 in a steel block 59-83 s, M12 pair with a solid bolt 26 s.

## Sources (read 1 Jan 2027)

1. Ansys Verification Manual VM-WB-MECH-028: https://ansyshelp.ansys.com/public/Views/Secured/corp/v252/en/wb_vm/wbvt_VM-WB-MECH-028.html
2. J. Apeland, CERN-THESIS-2018-006, appendix C (PDF pages 119-130): https://repository.cern/records/ksvg1-h0856
3. Williams, Anley, Nash, Gray, figures 4-7 and table 4: https://strathprints.strath.ac.uk/6209/6/strathprints006209.pdf
4. Sandia SAND2008-0371, eqs. 19 and 40: https://www.osti.gov/servlets/purl/929124
5. Tables: ISO 4014 https://www.westfieldfasteners.co.uk/Standards/ScrewBolt-HexHd4014-M-THRpart.pdf ; ISO 4762 / DIN 912 https://torqbolt.com/din-912-socket-cap-screws-with-serration-dimensions-standards-specifications ;
   ISO 898-1 https://trfastenings.com/knowledge-base/metric-screws/screws-and-bolts-mechanical-properties
