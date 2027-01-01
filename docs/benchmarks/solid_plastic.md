# solid_plastic accuracy report (simulation only, nothing built)

`phlasma.cad.solid_plastic`: Netgen tets -> 10-node quadratic tets (mid-edge nodes on the CAD surface) with a continuous linear pressure -> von Mises
plasticity (radial return, consistent tangent) -> Newton under work control. Numbers come from `python tests/test_solid_plastic.py` (1 Jan 2027,
Python 3.13, 4-core CPU shared with three other jobs; about 2 minutes, the test file itself 56 tests in 40-55 s). All sources read 1 Jan 2027.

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

- Case 2: 2.97 is (2 + pi) / sqrt 3 rounded; errors are against 2.9685.
- **Case 6 moves away from the thin-plate theory as the mesh is refined** and settles about 2.7 % below it. The plate is 1 thick on a radius of 10, and a 3D
  solid has shear flexibility and through-thickness stress that the theory leaves out. That is our reading; it was not proved.
- Case 7, limit: the theory reaches 1.5 only at infinite rotation. At ten times the yield rotation ours is 1.469 / 1.483 / 1.490; the closed form there is 1.4949.
- Case 8 is a CLOSED FORM evaluated here (loading eqs. (2.1)-(2.5) plus elastic Lame unloading), not a printed number. Yield in the other direction on
  unloading is absent at 9.29 and present at 10.35, as it should be: the closed-form threshold is twice the first-yield pressure, 9.70.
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

## What the check judges

- **Values are moved to the unsafe side by the whole change between the last two meshes.** The second mesh is refined where the plastic work and strain energy sit; up to
  four meshes. The table above uses raw values.
- **Collapse**: factor >= `min_collapse_factor`. Default 1.5, MY CHOICE, labelled as a default. The path stops at 1.3 x the limit and the row then says LOWER
  BOUND; `trace_to_collapse` follows it to the end. With hardening, 5 % plastic strain also counts as collapse.
- **Plastic strain** at the service load <= `max_plastic_strain`, and **permanent set** after unloading <= `max_permanent_set_mm`, when given. If the part yields at service and neither
  is given, the collapse row says so.
- **Repeated load** (`repeated`): unloading must not yield the part the other way. This is the elastic-unloading test validated by case 8, not a fatigue or ratcheting check.
- **Buckling screen**: linear buckling combined with the AISC column curve, knocked down for thin curved walls. Strength alone would pass a slim strut.
- **Yield stress** comes from `materials.py` or from `yield_mpa` and every row says which. `materials.py` holds typical values, not guaranteed minimums. Hardening is used only when given, needs an
  ultimate strength and may not exceed it.
- Small strain, small displacement, share of the surface held, load put on a support, unanswered symmetry, mesh change (5 %, at most 30 %) and force balance each fail the check.

## Bad parts tried against the check

| attempt | now |
|---|---|
| slim strut: collapse 47 x, Euler 1.2 x | fails on buckling |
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

| part | time | verdict |
|---|---|---|
| bracket, tie bar, sharp bracket, STL bracket, housing, sheet angle | 1-6 s | pass |
| shaft | 8 s (34 s when much of it yields) | pass |
| repo parts `drum_axle`, `moving_jaw_1`, `tower_top_plate` | 3, 22, 30 s | pass |
| `trunnion_drive_shaft`, arbitrary 200 N side load | 45 s | fails at 0.53 x, not checked by hand |
| 80 mm block with a 30 mm bore, overloaded, 21 756 dofs | 61 s, 1.7 GB | fails at 0.78 x |
| thin shell, about 60 000 dofs | 86 s | fails on buckling |

Loads on the repo parts were made up for timing; these are not statements about the machines.

## Known limits

- Small strain and small displacement: no membrane stiffening, necking or post-buckling. Buckling is only a screen, on the first mesh.
- All loads grow together. A constant load with a growing one, gravity, temperature, strain rate and initial stress are not covered.
- No cracks, tearing, fatigue, ratcheting, softening or contact; one material per part; isotropic metal.
- Plastic strain at a sharp inside corner or the rim of a clamp has no limit as the mesh is refined, so a strain limit there ends as "mesh not settled".
- Rigid clamps stop sideways contraction and can raise a collapse load by up to 15 % over the beam formula (about 10 % seen on a cantilever).
- At most 80 000 elements. The iterative route for very large parts was checked only on a small tube, where it gives the direct route's load curve to 1e-4.
