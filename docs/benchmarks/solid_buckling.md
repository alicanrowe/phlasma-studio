# solid_buckling accuracy report (simulation only, nothing built)

`phlasma.cad.solid_buckling`: Netgen tets -> 10-node quadratic tets (mid-edge nodes on the CAD surface) -> linear prestress ->
stress stiffness + follower-pressure stiffness -> (K + Kc + lambda Ks) phi = 0. Numbers come from `tests/test_solid_buckling.py`
(fixed start vectors, 1 Jan 2027, Python 3.13, 4-core CPU shared with three other jobs: 73 tests; about 105 s in one process, 48 s in three parallel parts). All sources read 1 Jan 2027.

## Results

| case | reference | ours coarse | error | ours fine | error |
|---|---|---|---|---|---|
| 1 uniform rod, load multiplier | 60.56 published | 60.63 (1 537 tets) | +0.11 % | 60.63 (3 280) | +0.11 % |
| 2 stepped rod, I2 / I1 = 2 (D 11.892) | 22.50 published | 22.46 (1 178) | -0.17 % | 22.39 (1 608) | -0.47 % |
| 2 same, D 11.982 as the manual prints | 23.09 beam equation | 23.04 (1 185) | -0.22 % | 22.96 (1 613) | -0.55 % |
| 3 square plate, mode 1 (N/mm) | 379.6 published | 391.3 (384) | +3.07 % | 380.2 (1 944) | +0.15 % |
| 3 square plate, 2nd symmetric mode | 1054.44 published | 1124.8 | +6.68 % | 1058.2 | +0.36 % |
| 4 ring, external pressure (psi) | 7.5 published | 7.549 (72) | +0.65 % | 7.502 (288) | +0.02 % |
| 5 lateral buckling of a narrow cantilever | 0.018924 published (implied) | 0.01936 (1 008) | +2.28 % | 0.01916 (2 820) | +1.23 % |
| 6 fixed-pinned column, mode 1 (N) | 165 909 closed form (Engesser) | 170 361 (120) | +2.68 % | 166 371 (1 920) | +0.28 % |
| 6 fixed-pinned column, mode 2 (N) | 478 514 closed form (Engesser) | 500 577 | +4.61 % | 477 381 | -0.24 % |

## Cases and sources

1. **Fixed-free rod**, D 100, L 2000 mm, E 200 GPa, nu 0.3, 10 kN. Target 60.56; LS-DYNA's own solids give 60.39.
   Ansys LS-DYNA Verification Manual 2026 R1, VM-LSDYNA-SOLVE-039, "Results Comparison" table:
   https://ansyshelp.ansys.com/public/Views/Secured/corp/v261/en/lsdyna_vm/vm-lsdyna-solve-039.html
   The Euler value is 60.56, Engesser with Cowper's circle factor 60.49 (closed form). Both meshes now keep
   the rod's volume (see "Meshed volume"), so they agree to 0.01 %.
2. **Stepped rod**, D2 x 200 then D 10 x 100 mm, +1000 N at the free end, -2000 N at the step. Target 22.50 (Roark 7th ed. table
   15.1 case 2a, as quoted there); LS-DYNA 22.56. VM-LSDYNA-SOLVE-040, same manual (`...-040.html`).
   **Corrected 1 Jan 2027.** The manual prints D2 = 11.982 mm, and this test used it and reported +0.27 %. That agreement was luck: the mesh had lost
   1 % of its volume. With the volume kept, D2 = 11.982 converges to 22.98, +2.1 % over 22.50. The beam equation gives 22.51 for I2 / I1 = 2
   (D2 = 11.892 mm) and 23.09 for D2 = 11.982 mm (ratio 2.06), so the published 22.50 belongs to ratio 2, Roark's table entry; 11.982 may be a
   misprint of 11.892 (our reading, the manual does not say). The published bar (0.5 %) is unchanged and now judged at ratio 2: 22.41 on finer
   meshes (4 742 tets), -0.42 %. The printed size is judged against the beam equation. Reversed load: -9.92, no reference found.
3. **Simply supported square plate**, 500 x 500 x 5 mm, E 210 GPa, nu 0.3, edge load. Code_Aster V3.03.110 SSLS110, section 3.3, p. 5: 379.600
   and 1054.44 N/mm (thin-plate theory, k = 4.00 and 11.11; mode 2 of the quarter model is mode 3 of the plate):
   https://ericca.uqtr.ca/fr13.6/man_v/v3/v3.03.110.pdf
   How the support is modelled matters in 3D. Mid-plane line held: this table, with the edge tangent also held in the buckling step ("hard"
   support, what plate theory means). Mid-plane line only ("soft"): 377.9, -0.45 % (17 866 dofs). Whole edge face held in z: 376.1, -0.9 %,
   because it blocks Poisson thickening and prestresses the edge.
4. **Thin ring**, mean radius 100 in, 1 x 1 in section, E 30e6 psi, nu 0. Abaqus Benchmarks Guide 1.2.2: exact 7.5 lb/in2 (0.05171 MPa):
   https://ceae-server.colorado.edu/v2016/books/bmk/ch01s02ach15.html
   Second mode / first mode = 5.00 (closed form: (n^2 - 1) = 15 / 3). With `"follower": false` the answer is 9.92, 32 % too high: the same
   page warns that ignoring the follower effect overstates the load.
5. **Cantilever** 100 x 5 x 0.2, E 1e4, nu 0, tip load (NAFEMS 3DNLG-4). Ansys VMR029-T4 lists results and ratios, not the target itself:
   BEAM189 0.01893 at ratio 1.0003 implies 0.018924; its SOLID185 gives 0.02002 (+5.8 %), SOLSH190 0.01950 (+3.1 %):
   https://ansyshelp.ansys.com/public/Views/Secured/corp/v252/en/ans_vm/vmr029t4.html . The NAFEMS report itself was not read.
   Against the closed form 4.013 sqrt(E Iy G J) / L^2 (eq. (1) in https://par.nsf.gov/servlets/purl/10410704) with the exact-section J we are
   2.3 % high; finer meshes stay at 0.01910-0.01911. At twice the length the gap halves (1.3 %), which fits the clamped root stopping
   warping, an effect the formula leaves out.
6. **Fixed-pinned column** 200 x 20 x 10 mm, E 200 GPa, nu 0.3. CLOSED FORM, derived here from the column equation, not a published number:
   Euler tan(kL) = kL (168 256 and 497 329 N); with Engesser shear, k^2 = P / (EI (1 - P/S)), tan(kL) = (1 - P/S) kL, S = Cowper k G A.
   Against plain Euler the fine mesh is -1.1 % and -4.0 %, i.e. shear. Haringx was not evaluated.

## Meshed volume

Mid-edge nodes go onto the CAD surface. Where that folds an element, only the edge that folds it is pulled back, and only as far as needed; until
1 Jan 2027 all edges of the element went back on their chords. If the mesh still misses the CAD volume by more than 0.5 % it is made again finer
(at most five times), then the check fails.

| part | mesh asked for | volume before | volume now | factor / Euler before | now |
|---|---|---|---|---|---|
| rod D 10 x 600 mm | 8 mm, curvature 1.5 | -7.8 % | -0.9 %, so remeshed: -0.01 % | 0.851 | 1.0007 |
| strip 120 x 20 x 3, 0.4 mm web between two R 9.6 holes | 20 mm | +1.4 % | +0.6 %, so remeshed: +0.4 % | | |

## Cross-check against the older solver

PR 217 (17 Dec 2026) had an independent buckling solver, now replaced. Both were run on identical straight-sided meshes, no follower loads, 1 Jan 2027.
Its test cases and bars (Euler column 3 %, third mode 5 %, convergence, tension, job keys) are kept in `tests/test_solid_buckling.py`.

| case | dofs | old factor 1 | new factor 1 | relative difference | largest over the shared modes |
|---|---|---|---|---|---|
| fixed-free column 200 x 10 x 10, 1 N, maxh 10 | 1 155 | 10 339.650 | 10 339.650 | 9e-11 | 9e-11 (3 modes) |
| same, maxh 5 | 13 263 | 10 298.302 | 10 298.302 | -2e-10 | 2e-10 (3 modes) |
| same bar in tension, maxh 10 (reversed factor) | 1 155 | -10 339.650 | -10 339.650 | 9e-11 | one factor compared |
| same, maxh 5 | 13 263 | -10 298.302 | -10 298.302 | -2e-10 | one factor compared |
| `trunnion_idle_shaft.step` (stinger_r14/cnc), 1 kN along x, E 70 GPa, nu 0.33, maxh 6 | 23 295 | 52.8258 | 52.8258 | 3e-13 | 5e-13 (2 modes) |

(1 155, 13 263 and 23 295 count all dofs, fixed ones included.) Differences by design: on the shaft the old solver also lists factors 217.2 and 217.7;
the new one drops them because they need a typical stress above 0.1 E. The old one returns several reversed factors, the new one only the lowest.
The identical meshes are straight-sided; the new default follows the CAD surface, and on this shaft at a coarser mesh (6 096 free dofs) that gives 54.1
against 44.7 straight-sided, where the finer straight mesh gives 52.8.

## What the check judges

- A spec without a yield stress is bad input; the stand-alone verb still runs such a job and writes its modes, but the yield check fails.
- **Judged values are moved down by the whole change between the two meshes** (buckling factors usually converge from above); each row gives both numbers.
  The tables above use the raw finer-mesh value.
- **Elastic row**: lowest positive factor x `knockdown` >= `min_load_factor` (default 3, MY CHOICE, labelled as a default in the row).
- **Yield row**: the AISC 360 E3 column curve in load factors (0.658^(Fy/Fe) Fy, or 0.877 Fe when Fy/Fe > 2.25), read in Purdue CE 470 notes ch. 4,
  eqs. (4.3)-(4.4): https://engineering.purdue.edu/~ahvarma/CE%20470/S17-CE470-AISC/Chapter-4/CE470-Ch-4-Compression-Design-K=1.pdf .
  Always at or below the elastic row. A column rule used for every shape: conservative for flat plates, NOT enough for curved shells.
  The stress in it is the larger of the von Mises level exceeded in 1 % of the volume and the level exceeded in 10 % of the strain energy of the
  buckling mode, so a slim strut on a big block is judged on its own stress.
- **Peak-yield row**: the worst spot must stay below yield at the limit (`min_peak_yield_factor`, default = `min_load_factor`), all loads together. The peak is the
  larger of the quadrature-point values and the averaged values at all 10 nodes, and is raised by an error band of 10 % (STL 20 %) where it has settled and 40 % (STL 50 %) elsewhere, see "Known error of the peak
  stress"; it includes the bending that compression adds at that load. Only the rim of a support, a point support and a sharp inside corner, where elastic stress has no limit, count with the volume-mean stress of the elements there.
  Holes and fillets count in full, which is strict: lower the key if local yield is acceptable there.
- **Constant-load row**, when there is a constant load: that load alone must be the same factor away from buckling.
- **Small-strain row**, only when it fails: typical stress / E at the required load above 5 % (rubber) is outside what this method means.
- **Symmetry row**, only when it fails: a flat face (within 10 degrees of square to x, y or z) held only along its normal needs `symmetry`. true = a cut through a symmetric part:
  every combination of the planes is also solved antisymmetric and the lowest mode is judged. A rigid motion this frees is pinned at single nodes (with
  a warning), which can only stiffen. false = a real two-sided guide, and the elastic row then says that the spec claims it. `buckling_fixes` answers the question only
  when it lets go of that normal; the supports as modelled are then solved too. A turned cut face cannot be solved antisymmetric (supports hold only x, y, z;
  at 1 degree the factor came out 15 % too high), so `symmetry`: true is refused there: turn the part.
- **Pressure on a face with a free rim** is not conservative. When the dropped part exceeds 5 %, the dead-load answer is solved too and the lower is judged;
  flutter cannot be found by an eigenvalue solve of this kind.
- Several solids in one file need `bonded`: true. Unknown or mistyped keys at any level are refused.
- **Mesh row**: two meshes, the second with at least 1.5 x the elements (curvature can otherwise fix the mesh whatever maxh is); default 5 %, at most 30 %, and the row
  says so when the spec loosens it. `min_load_factor` and `min_peak_yield_factor` below 1 are bad input; so are E outside 0.001 to 1.5e6 MPa and yield above 1e4 MPa.
- **Solver row**: bound on the relative eigenvalue error <= 1e-4.
- **No positive factor** (pure tension): the elastic row reports a finite LOWER BOUND, 10 x the limit (or the end of the search, if lower). It is proved by a Cholesky factorisation of K + lambda Ks: all pivots positive there, and positive definite at
  lambda = 0, so positive definite in between (the lowest eigenvalue is concave in lambda). The test confirms it with a dense eigenvalue solve. The
  same test just below a factor that was found proves no lower mode was missed. On the iterative route (very large parts) there is no
  factorisation, so the bound rests on the converged eigensolve, and the row says so. Yield is judged as usual.
- **Shell row**, only when it fails: a thin curved wall and no `knockdown` in the spec. 1.0 is accepted when given on purpose.
- **Slivers.** When half the strain energy of the lowest mode sits in fewer than 10 elements and under 0.1 % of the volume, or under one millionth of the volume, the
  check fails with "cannot be judged": it gives the place, and for an STL the number of sliver facets and the thinnest one. No factor is reported. The same for elements without volume or area.
- Solver failure, NaN or an unsettled mesh = fail.

**Knock-down.** Linear buckling assumes a perfect part. NASA/SP-8007-2019 (REV), p. 16 eqs. (9)-(10), gives for axially compressed isotropic
cylinders gamma = 1 - 0.901 (1 - exp(-sqrt(R/t)/16)), R/t < 1500: 0.58 at R/t 100, 0.45 at 200, 0.18 near 1500. Read in the preliminary copy at
https://shellbuckling.com/papers/prelimNASA_SP-8007-2018-mwh-2019.07.24.pdf (the NTRS copy of Rev 2 would not download). 

**Shell detector.** Curvature is the turn of the surface normal inside one boundary facet (0 on a flat CAD face), thickness the distance straight
through to a roughly parallel far side. A wall counts when R/t > 10 and the patch is larger than 3 R t, about one shell buckle (MY CHOICES; gamma is 0.84 at
R/t 10). Checked: tubes, sphere, cone and curved panel trip it; flat plates with holes and rounded corners, a bent angle, rods, washers and an
R/t 4.5 tube do not; of the 16 stinger_r14/cnc parts only `drum_core` trips it (walls on 2 % of its surface). R/t is read from a coarse mesh: 13.3 for
a true 12.8. It errs to the safe side: it also trips on thin curved parts where imperfections matter little (a ring, a shallow arch). STL has no exact
curvature, so neighbours meeting at 0.5-50 degrees count as curved; an STL tube with fewer than 8 flats is taken as flat walls.

## False passes found by an independent reviewer, now regression tests (1 Jan 2027)

| finding | hand value | before | now judged |
|---|---|---|---|
| 8 mm pin at 600 MPa on a big block, yield 250 | 0.42 (load / area) | 5.16, pass | 0.35 with yield, under 0.27 at the worst spot, fail |
| pressure on the free end of a cantilever | 3.66 (Euler) | 14.0, pass | 3.65, fail at 5 |
| rubber stub, E 5 MPa | 1.2 (Engesser) | "no elastic buckling" | 1.19, fail |
| constant load at 98 % of buckling, scaled load pulls | 1.02 | pass | constant-load row 1.02, fail |
| half model of a 20 x 10 x 300 strut | 1.50 (full strut) | 5.99, pass | fails without `symmetry`; 1.505 with it |
| `"constant": "false"` | | read as true | bad input |
| two loose blocks in one file | | welded, pass | bad input without `bonded` |
| half model turned 1 degree, or `buckling_fixes` the same as `fixes` | 1.52 | 23.3, pass | fails without `symmetry` |
| E or yield typed in Pa; `min_load_factor` 0.1 | | pass | bad input |
| any JSON job file through the stand-alone verb | | refused | runs |

## Known error of the peak stress

**STL, 2 Jan 2027.** An STL is now meshed on the smooth surface behind its facets (docs/benchmarks/solid_fea.md section 4) and then has the bands of a STEP file; the STL figures here hold where no surface is found. No element side is longer than 10 wall thicknesses there, so that a thin strip can show its wrinkle.
**Revised 2 Jan 2027.** The band below (40 %, STL 50 %) now holds only where the peak is not shown to have settled; where it is, 10 % (STL 20 %). Up to three extra meshes, finer at the peak, try to show that. The peak also includes the bending that compression adds at the required load, stress at
support rims and sharp corners is led back from a distance, and flat faces count as a corner from 10 degrees of turn (STL: 25), no longer 75. Rules and measurements: section 4 of docs/benchmarks/solid_fea.md. What follows is the measurement of 1 Jan behind the large band.

Found on real parts, 1 Jan 2027: the corner test took the coarse facets of a fillet (turning more than 40 degrees) for a sharp corner and gave their elements the mean stress. The peak came out
21-26 % low with no allowance, and only the change between the meshes, which can be next to nothing, stood between that and a pass.

Now an inside edge is a corner only if the two facets lie on different CAD faces whose normals, taken from the CAD points and not from the flat facets, turn by more than 25 degrees. Where both faces are flat (a
part redrawn from facets, also a 45 degree chamfer root) it takes 75 degrees, and in an STL the file itself must have such an edge there. All else is counted as a fillet, the strict side.

Each part was solved at 8 starting sizes from 60 mm (larger than any cross-section, so curvature alone sets the mesh: the coarsest Netgen makes at default settings) to 3 mm, 14 for the web,
and each again on the second mesh of the check. "Judged" = the finer value raised by the change between the meshes, before the band. Negative = too low = unsafe. True = von Mises on meshes refined
at the peak to 0.07 of the radius (good to about 1.5 %). Measured outside the test file, except where the tests repeat a case.

| part | true (MPa) | STEP: worst raw | STEP: worst judged | STL: worst raw | STL: worst judged |
|---|---|---|---|---|---|
| bar 20 wide, hole d 8 | 188.6 | -13.6 % | -5.7 % | -30.0 % | **-28.9 %** |
| bar 40 wide, hole d 6 | 93.6 | -8.9 % | -6.3 % | -25.4 % | -22.5 % |
| flat bar 30 / 20, fillet r 2.5 | 85.9 | -11.7 % | -10.2 % | -22.2 % | -19.9 % |
| flat bar 30 / 20, fillet r 1 | 113.6 | -5.7 % | -2.6 % | -22.1 % | -17.9 % |
| shaft 30 / 20, r 2, bending | 125.8 | -9.1 % | -8.4 % | -26.8 % | -25.6 % |
| shaft 24 / 20, r 1, bending | 148.0 | -8.4 % | -2.1 % | -25.6 % | -25.4 % |
| bracket, fillet r 3 | 107.0 | -11.7 % | -11.1 % | -24.7 % | -23.6 % |
| bracket, fillet r 1 | 206.4 | -6.4 % | -5.8 % | -28.0 % | -25.7 % |
| round bar d 20, groove r 2 | 100.4 | -3 % | none low | -18.4 % | -6.4 % |
| flat bar 40, two edge notches r 5 | 91.9 | -5.1 % | -2.1 % | -21.5 % | -17.2 % |
| strip, 0.4 mm web between two r 9.6 holes | 163.1 | -40.6 % | **-25.3 %** | not run | not run |

(A scan at eleven more sizes on three of the parts went to -11.0 % judged; 3.5 mm on the r 3 bracket to -11.7 %.) The worst unsafe error is 1.34 x for STEP and 1.41 x for STL; the band is 1.40 and 1.50, the
rest is allowance. It rests on these parts and is not a proof for others. A spec can raise it (`stress_error_band`), never lower it. A margin inside the band is refused and the row says so.

Against handbook factors (largest principal stress, finest meshes): hole d 8, Kt 2.233, 186.1 MPa against 187-193; shaft r 2, Kt 1.863 from `stress_concentration.py`, 137.6 MPa, and r 1, Kt 2.118,
159.1 MPa against 161.6. The flat bar's Kt of 2.076 gives 83.0 against 85-87 von Mises (handbook 2-5 % lower).

| flat bar 30 / 20, r 2.5 | raw error before | raw error now | judged factor at 1.3 x yield (true 0.77) before | now |
|---|---|---|---|---|
| 12 mm | -23.9 % | -10.9 % | 0.79 | 0.61 |
| 7 mm | -24.3 % | -11.0 % | 0.83 | 0.61 |
| 3 mm | -23.1 % | -9.2 % | 0.95 | 0.60 |

So on this bar the old check passed up to 1.23 x yield (3 mm), at a limit of 1. With the change between the meshes out of the way its error alone allowed 1.3 x.
The price: a sound part needs a true margin of about 1.4 (STL 1.5) over `min_peak_yield_factor`, more when the two meshes disagree.

**Slivers on real parts.** Three pieces of the K mold (STL, not in this repo). Before: KC4 and C8 reported factors 30-46 and 93-123 of one sliver and "mesh not settled", KB3 a strength factor of 0. Now all three: "cannot be judged", with
the place (KC4: 1 element, 6e-10 of the volume; C8: 3 elements, 1.5e-8; KB3: 9 elements, 7e-5, seen on the second mesh only). KA3, a clean piece, passes as before (48.9 raw, mode spread over 1 052 elements).
KB3 is close to the limit of 10 elements, so another mesh of it may be judged as a real thin edge. A real d 2 to d 8 pin on a 100 mm block (mode in 12 elements or more) is still judged.

## Solvers

Own multifrontal Cholesky (numpy + LAPACK) with geometric nested dissection; on pieces over 1 000 nodes nine cut directions are tried and the smallest
separator kept, because a cut across the longest side can run along the inside of a bent sheet. Same answers as SuperLU, used until 1 Jan 2027, to all
printed digits. Check of a 40 x 40 x 150 x 2 mm bent angle (91 788 dofs on the finer mesh): 184 s before, 35 s now. Above 3 500 dofs in the largest separator:
LOBPCG with a pyamg cycle as preconditioner. Same factor as the direct route (test: 1e-6; 551.34 both on a 39 690-dof block); a 183 750-dof
block took 187 s. Slender parts stay on the direct route. If neither works: BucklingError, and the check fails.

## Known limits

Linear: no imperfections, plasticity, contact or shape change before buckling. Symmetric models find symmetric modes only (use `buckling_fixes` for
the others). Modes are searched up to a typical stress of 0.1 E or 4 x yield. "Buckling stress" is the von
Mises level described above (MY CHOICES: 1 % and 10 %); a peak at a sharp inside corner is averaged over its element, so nothing here judges a sharp corner: model its real radius. Forces keep their direction. STL parts are faceted. No thin-shell benchmark was run.
