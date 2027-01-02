# solid_plastic accuracy report (simulation only, nothing built)

`phlasma.cad.solid_plastic`: Netgen tets -> 10-node quadratic tets (mid-edge nodes on the CAD surface) with a continuous linear pressure -> von Mises
plasticity (radial return, consistent tangent) -> Newton under work control. Numbers come from `python tests/test_solid_plastic.py` (1 Jan 2027,
Python 3.13, 4-core CPU shared with three other jobs; about 2 minutes). Second-order part, strain and default limit: later the same day. All sources read 1 Jan 2027.

## Results

Each triple is coarse / middle / fine. h is the element size in mm, n the number of divisions of the structured mesh.

| case | published | ours | error | source |
|---|---|---|---|---|
| 1 NAFEMS R0049 PL-3, perfectly plastic: 3 stresses and von Mises at the 5 listed steps | end state 2.747 / 0.262 / -3.009 / 5.000 MPa | same | at most 0.0008 MPa (1 and 2 divisions) | [a], [b] |
| 1 same, isotropic hardening E / 5 | end state 1.934 / -0.541 / -1.393 / 2.994 MPa | same | at most 0.0010 MPa (1 and 2 divisions) | [a], [c] |
| 2 deep double-notched bar, plane strain, limit / yield | 2.97 | 3.073 / 3.003 / 2.983 (n 3, 6, 10) | +3.5 / +1.2 / +0.5 % | [d] |
| 3 thick tube 100 / 200, limit pressure (MPa) | 192.09 | 191.94 / 191.90 / 191.88 (h 60, 30, 15) | -0.08 / -0.10 / -0.11 % | [e] |
| 3 same, plastic front at 190 MPa (mm) | 186.67 | 187.41 / 187.82 / 186.82 | +0.40 / +0.61 / +0.08 % | [e] |
| 4 tube 4 / 10, plastic front at p 9.29 | 6.86 | 6.854 / 6.881 / 6.881 (h 3, 1.2, 0.8) | -0.08 / +0.30 / +0.30 % | [f] 8.4 |
| 5 sphere 4 / 10, plastic front at p 15.66 | 7.047 | 6.746 / 6.949 / 6.967 (h 3, 1.5, 1) | -4.3 / -1.4 / -1.1 % | [f] 8.5 |
| 6 circular plate, simply supported, limit pressure | 0.2609 theory (0.2594 in the paper's own run) | 0.2561 / 0.2545 / 0.2539 (h 3, 1.5, 0.8) | -1.9 / -2.4 / -2.7 % | [f] 8.6 |
| 7 beam in bending, M / M_yield at rotation 0.01200 | 1 | 1.0003 / 1.0001 / 1.0000 (n 1, 2, 3) | +0.03 / +0.01 / 0.00 % | [g] |
| 7 same at 0.01469 | 1.1666 | 1.1634 / 1.1651 / 1.1670 | -0.28 / -0.13 / +0.03 % | [g] |
| 7 same at 0.02078 | 1.3333 | 1.3195 / 1.3345 / 1.3323 | -1.04 / +0.09 / -0.08 % | [g] |
| 8 **unloading**: tube 4 / 10 from p 9.29, residual hoop stress at the bore (yield 10) | -10.57 closed form | -10.17 / -10.43 / -10.53 (h 3, 1.2, 0.8) | -3.9 / -1.3 / -0.4 % | [h] |
| 8 same, rms error of the residual stresses through the wall | 0 | 2.7 / 1.2 / 0.4 % of yield | | [h] |
| 9 **second order**, cantilever beam-column, base moment growth at P 100 / 150 / 200 kips | 1.396 / 1.780 / 2.524 | 1.396 / 1.782 / 2.524 (h 30; h 60: 1.395 / 1.780 / 2.519) | +0.01 / +0.10 / +0.01 % | [i] |
| 9 same, tip deflection growth | 1.476 / 1.942 / 2.841 | 1.480 / 1.948 / 2.849 (h 60: 1.480 / 1.946 / 2.843) | +0.29 / +0.27 / +0.26 % | [i] |

- Case 2: 2.97 is (2 + pi) / sqrt 3 rounded; errors are against 2.9685.
- **Case 6 moves away from the thin-plate theory as the mesh is refined** and settles about 2.7 % below it. The plate is 1 thick on a radius of 10, and a 3D
  solid has shear flexibility and through-thickness stress that the theory leaves out. That is our reading; it was not proved.
- Case 7, limit: the theory reaches 1.5 only at infinite rotation. At ten times the yield rotation ours is 1.469 / 1.483 / 1.490; the closed form there is 1.4949.
- Case 8 is a CLOSED FORM evaluated here (loading eqs. (2.1)-(2.5) plus elastic Lame unloading), not a printed number. Yield in the other direction on
  unloading is absent at 9.29 and present at 10.35, as it should be: the closed-form threshold is twice the first-yield pressure, 9.70.
- Case 9 is elastic. AISC's W14x48 is replaced by a 20 x 10 x 300 bar at the same P L^2 / E I, and growth over the value without axial load is compared (AISC asks for 3 % on moment, 5 % on deflection).
- The NAFEMS report itself was not read, only the targets Ansys prints from it.

Sources:
- [a] Ansys VMR049-PL3: https://ansyshelp.ansys.com/public/Views/Secured/corp/v252/en/ans_vm/vmr049pl3.html
- [b], [c] its input listings with the targets: `vmr049pl3a187txt.html` and `vmr049pl3b190txt.html` in the same folder
- [d] Nagtegaal, Parks, Rice, CMAME 4 (1974) 153, eq. (5.2), p. 171: http://esag.harvard.edu/rice/050_NagtegaalParksRice_FE_CMAME74.pdf
- [e] https://arxiv.org/pdf/2405.04970 , footnote 2 (limit, after de Souza Neto) and p. 13 (front)
- [f] L. L. Yaw, https://arxiv.org/pdf/2312.01559
- [g] Ansys VM24 (after Timoshenko): https://ansyshelp.ansys.com/public/Views/Secured/corp/v252/en/ans_vm/Hlp_V_VM24.html
- [h] Trojnacki, Krasinski, J. Theor. Appl. Mech. 52 (2014) 731:
  https://yadda.icm.edu.pl/baztech/element/bwmeta1.element.baztech-01f925fd-bf0a-404b-96d7-3b6308142434/c/DL_trojnacki-krasinski.pdf
- [i] AISC 360-16 commentary, Fig. C-C2.3, benchmark problem Case 2, p. 16.1-291, values without shear: https://enme.umd.edu/~ccfu/ref/a360-16-spec-and-commentary.pdf

Read and **not used**: NAFEMS PL-5 (pressurised cylinder) in the Ansys manual. Its targets are coarse-mesh values that miss the exact elastic solution
(radial + hoop stress 7.10 at P = 10 where Lame gives 6.67), and Ansys' own results are 2-13 % off them. Ansys VM38 compares elastic values only.

## Volumetric locking

Plastic flow keeps its volume, and elements that cannot do that bend the answer to the unsafe side. Three forms were compared:

| form | notched bar, n 3 / 6 / 10 | circular plate, h 3 / 0.8 |
|---|---|---|
| `full`: plain quadratic tets | +12.5 / +4.6 / +2.1 % | |
| `mean`: element-mean volume change (B-bar) | +4.2 / +1.1 % / not run | -20.4 / -19.4 % |
| **`linear`: continuous linear pressure (Taylor-Hood P2/P1), the one used** | +3.5 / +1.2 / +0.5 % | -1.9 / -2.7 % |

`mean` cures the notched bar but makes thin plates far too weak, so it was rejected. 15 integration points are used because 4 overestimated thin-plate bending.

## Collapse

The work of the load pattern is prescribed and the load factor is solved for, so the path runs on past the limit load. Collapse is a plateau: the slope falls
below 0.2 % of the elastic slope over a stretch of at least a quarter of the elastic displacement (MY CHOICES). Every factor reported is one at which
equilibrium was reached. A run that stops converging with no plateau is **UNSOLVED and fails**; it is never read as collapse, nor as a pass.

## Collapse of the bent shape (second order)

**Corrected 1 Jan 2027.** An independent reviewer found a 20 x 10 x 300 cantilever (yield 250, 5 783 N axial, 250 N sideways) that passed at 1.0 x and really collapses at 0.78 x. The
old screen fed a *bending* collapse load into a *column* curve, which leaves out that axial load makes bending grow. Errors of up to +31 % against the beam integration below.

Now, when linear buckling is below 10 x the collapse load, the part is solved again with equilibrium on the deformed shape: Green-Lagrange strain, pressures that turn with the surface, same element
and material. It starts with a stress-free bow in the shape of the lowest buckling mode, 1/500 of the part size (the erection tolerance in AISC 360-16; 1/1000 is its usual member bow). The load goes up through
stable states only (the tangent matrix stays positive definite, no jumps to another shape) until steps of 0.4 % fail. The lowest of this, the column curve and the first-order value is judged.
Further checks of this solver: a ring under outside pressure buckles at 1.02 x 3 E I / R^3 (4 E I / R^3 would mean the pressure did not turn); the Newton matrix matches finite differences to 5e-7; a shallow arch stops
at its snap load instead of jumping to the upside-down shape.

Against the reviewer's separate elastic-plastic beam integration (20 x 10 mm section, E 205 GPa, yield 250 MPa, 15 mm mesh). "Free" root: flat but free to widen, as beam theory assumes. "Clamped": all directions held.
Raw = solver with the bow; judged = what the check compares with its limit. **Plus is unsafe.** a and b: shares of the axial and of the bending strength.

| L | a / b | buckling / collapse | free: raw | free: judged | clamped: raw | clamped: judged |
|---|---|---|---|---|---|---|
| 80 | 0.9 / 0.05 | 2.7 | not needed | -8.3 % | not needed | -7.8 % |
| 80 | 0.7 / 0.2 | 3.2 | -3.7 % | -4.4 % | -2.5 % | -4.5 % |
| 80 | 0.4 / 0.5 | 5.8 | +0.3 % | -1.0 % | +3.4 % | -0.9 % |
| 80 | 0.15 / 0.9 | 22 | first order | +7.0 % | first order | +14.3 % |
| 80 | 0.05 / 1.0 | 73 | first order | +8.0 % | first order | +14.1 % |
| 150 | 0.9 / 0.05 | 0.8 | not needed | -6.0 % | not needed | -5.2 % |
| 150 | 0.7 / 0.2 | 1.0 | -5.7 % | -5.7 % | -4.9 % | -5.7 % |
| 150 | 0.4 / 0.5 | 2.4 | -1.7 % | -2.5 % | +0.3 % | -1.0 % |
| 150 | 0.15 / 0.9 | 10.6 | +2.7 % | +2.7 % | +5.2 % | +2.6 % |
| 150 | 0.05 / 1.0 | 35 | first order | +5.9 % | first order | +7.4 % |
| 300 | 0.9 / 0.05 | 0.2 | not needed | -4.2 % | not needed | -3.7 % |
| 300 | 0.7 / 0.2 | 0.4 | -3.5 % | -3.6 % | -2.9 % | -2.9 % |
| 300 | 0.4 / 0.5 | 1.5 | -0.9 % | -1.3 % | -0.4 % | -1.1 % |
| 300 | 0.15 / 0.9 | 7.1 | +0.3 % | -0.2 % | +1.5 % | +0.4 % |
| 300 | 0.05 / 1.0 | 24 | first order | +2.1 % | first order | +3.3 % |

- "Not needed": the column curve already rejects. Without the bow the raw error is -0.1 to +3.7 % with a free root on the same rows up to ratio 7 (15 mm mesh).
- **Where buckling is within 10 x collapse the judged value is at most 0.4 % above the beam value** (clamped root), otherwise below it.
- **The judged value is NOT below beam theory for short bars in nearly pure bending: up to +8 % with a free root and +14 % clamped.** That is the first-order collapse load, not a second-order effect. Our reading: a hinge needs
  some length, so it forms a little away from the root, and a rigid clamp stops the section narrowing (at most 2 / sqrt 3 = 1.155 in plane strain). Every row's assumptions say that a rigid clamp can add up to 15 %.
- Above 10 x, 1 / (1 / collapse + 1.5 / buckling) is used. The beam integration needs a factor of 1.06 to 1.40 there; plain Merchant-Rankine (factor 1) was 0.5 to 2 % unsafe, and up to 4 % nearer to buckling.
- No published elastic-plastic beam-column result with a rectangular section could be read (Jezek 1936 and Chen and Atsuta were only found as citations), so the plastic second-order case rests on the beam integration.

## The default collapse limit

1.75, MY CHOICE, used and labelled as a default when the spec sets none (it was 1.5 until 1 Jan 2027). What was read:

| source | says | as one factor on a von Mises limit load |
|---|---|---|
| AISC 360-16, sections D2, E1, F1 ([i]) | safety factor 1.67 for yielding, compression and bending (ASD) | 1.67 |
| EN 13445-3 Annex B, as described by Staat et al., https://d-nb.info/1171328273/34 | action factor x resistance factor = 1.5 for mainly mechanical loads | 1.5 |
| background to EN 13445-3, Annex B, clause BF, https://unm.fr/wp-content/uploads/2022/10/EN13445_background_part3.pdf | with von Mises in place of Tresca the strength is multiplied by sqrt 3 / 2; minimum guaranteed yield; strains limited | 1.5 x 2 / sqrt 3 = 1.73 |

Both standards start from a guaranteed minimum yield; `materials.py` holds typical values, so a real margin is smaller. EN 13445-3 and ASME VIII-2 themselves were not read; the 1.5 (limit load) and
2.4 (elastic-plastic, to tensile strength) of ASME VIII-2 5.2.3 and 5.2.4 were only seen in secondary sources.

## What the check judges

- **Values are moved to the unsafe side by the whole change between the last two meshes.** The second mesh is refined where the plastic work and strain energy sit; up to
  four meshes. The table above uses raw values.
- **Collapse**: factor >= `min_collapse_factor`. Default 1.75, see above. The path stops at 1.3 x the limit and the row then says LOWER
  BOUND; `trace_to_collapse` follows it to the end. With hardening, 5 % plastic strain also counts as collapse.
- **Plastic strain** at the service load <= `max_plastic_strain`: the finest mesh's value plus 3 x its change (that is what is left of a first-order error with meshes 1.3-1.5 x finer). **Refused** when it still changes by
  more than 20 % between the last two meshes (unless both values are under 1 % of the limit), and when the part has a sharp inside corner stressed above 20 % of yield: strain there has no limit.
  **Corrected 1 Jan 2027:** this report used to say that such a strain "ends as mesh not settled". It did not: only the collapse load was held to the mesh limit, and a sharp L passed a limit of 0.001 with 0.000148 and
  0.000336 on its two meshes, where finer ones give 0.0088.
- Strain, set and repeated load use the second-order state when it is larger (buckling below 50 x the service load and yield near). **Permanent set** after unloading <= `max_permanent_set_mm`, when given. If the part yields at service and neither
  is given, the collapse row says so.
- **Repeated load** (`repeated`): unloading must not yield the part the other way. This is the elastic-unloading test validated by case 8, not a fatigue or ratcheting check.
- **Buckling and bending of the shape**: see "Collapse of the bent shape". Thin curved walls also get the SP-8007 knock-down. A cut symmetric part whose lowest mode is the antisymmetric one cannot be solved bent
  and is refused when buckling is near: model the whole part.
- **Warnings are in the rows**: loads that give next to no stress (kN typed as N), nothing yielding at the required load, yield above 2 500 MPa with no material named.
- **Peak values**: only the plastic strain row judges one. It gets no stress error band; it is held to the settling rule above. Collapse load, permanent set and buckling are not peak values.
- **Yield stress** comes from `materials.py` or from `yield_mpa` and every row says which. `materials.py` holds typical values, not guaranteed minimums. Hardening is used only when given, needs an
  ultimate strength and may not exceed it.
- Small strain, small displacement, share of the surface held, load put on a support, unanswered symmetry, mesh change (5 %, at most 30 %) and force balance each fail the check.

## Bad parts tried against the check

| attempt | now |
|---|---|
| slim strut: collapse 47 x, Euler 1.2 x | fails on buckling |
| beam-column: 5 783 N axial + 250 N sideways, true 0.78 x; and the same at 1.5 x | fails: 0.76 x on the bent shape |
| plastic strain limit at a sharp inside corner, or with a strain that has not settled | refused |
| load typed in kN | passes, with a warning in the first row |
| thin cylindrical shell in compression | fails on buckling with the knock-down |
| 0.4 mm web the first mesh does not resolve | found by the refined mesh, fails |
| tube at a true 1.45 x on 37 elements, limit 1.5 | fails (1.53 x passes) |
| run forced to stop converging | unsolved, fails |
| nearly the whole surface held; load on a held face | fails or bad input |
| half model with no answer on symmetry; no requirement given | fails |
| strain given in percent, curve above the ultimate strength, yield above the named material's strength, unit slips, limit below 1, mistyped keys, loose solids | bad input |
| mesh limit loosened in the spec | capped at 30 % |
| rubber | fails: outside small strain |

## Run times at default settings

On the shared machine with about twice as many jobs as cores; `min_collapse_factor` 1.5 unless noted.

| part | time | verdict |
|---|---|---|
| bracket, tie bar, sheet angle | 9, 4, 11 s | pass |
| bracket, partly yielded, all limits set | 49 s | pass |
| shaft | 20 s | pass |
| angle leg and tube post in compression, both solved bent | 45, 77 s | pass |
| sharp bracket, sharp housing, each with a strain limit | 13, 10 s | refused (sharp inside corner); both pass on collapse |
| repo parts `drum_axle`, `moving_jaw_1`, `tower_top_plate` | 5, 30, 43 s | pass |
| `trunnion_drive_shaft`, arbitrary 200 N side load | 67 s | fails at 0.53 x, not checked by hand |

Loads on the repo parts were made up for timing; these are not statements about the machines.

## Known limits

- Small strain everywhere. Above 10 x (buckling / collapse) the shape does not change: no membrane stiffening. No necking, no post-buckling strength.
- Second order: one bow shape, in one direction, no residual stress from rolling or welding (the column curve, always applied too, includes them for columns). Needs the direct solver, so very large slim parts are refused.
- All loads grow together. A constant load with a growing one, gravity, temperature, strain rate and initial stress are not covered.
- No cracks, tearing, fatigue, ratcheting, softening or contact; one material per part; isotropic metal.
- Plastic strain at a sharp inside corner or the rim of a clamp has no limit as the mesh is refined. Corners are refused; at a clamp rim the strain is judged only once two meshes agree, and a rim that stays just below
  yield on both meshes counts as no plastic strain.
- Rigid clamps stop sideways contraction and can raise a collapse load by up to 15 % over the beam formula (about 10 % seen on a cantilever).
- At most 80 000 elements. The iterative route for very large parts was checked only on a small tube, where it gives the direct route's load curve to 1e-4.
