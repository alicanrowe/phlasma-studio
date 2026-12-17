# Topology optimisation benchmarks (`phlasma cad topopt`)

Simulation only, nothing built. Every number below was measured on 17 Dec 2026 on this repo's worktree (one Python process,
`OMP_NUM_THREADS=1`, shared 4-core Linux box, Python 3.13, numpy 2.5, scipy 1.18, pyamg 5.4) unless a source is named.
Judge: `PYTHONPATH=. python -m pytest tests/test_topopt.py -q` (12 tests, 55 s with other jobs running). Benchmarks: `tools/bench_topopt.py`.

## What the module does (and where each piece comes from)

| Piece | Source (date) | Note |
|---|---|---|
| SIMP, OC, 2D MBB set-up, density and sensitivity filters | Andreassen, Clausen, Schevenels, Lazarov, Sigmund, "Efficient topology optimization in MATLAB using 88 lines of code", SMO 43:1-16 (online Nov 2010, issue 2011), doi:10.1007/s00158-010-0594-7 | reimplemented, not transcribed |
| Volume-preserving Heaviside projection (eta* by Newton), Neumann filter edge, passive regions, continuation, 3D cantilever case | Ferrari & Sigmund, "A new generation 99 line Matlab code for compliance topology optimization and its extension to 3D", SMO 62:2211-2228 (online 24 Aug 2020), doi:10.1007/s00158-020-02629-w, arXiv:2005.05436 | top99neo / top3D125 |
| Projection function | Wang, Lazarov & Sigmund, SMO 43:767-784 (2011), doi:10.1007/s00158-010-0602-y | |
| eta* for volume preservation | Xu, Cai & Cheng, SMO 41:495-505 (2010) | |
| MMA | Svanberg, IJNME 24:359-373 (1987), doi:10.1002/nme.1620240207; Svanberg, "MMA and GCMMA - two methods for nonlinear optimization" (KTH notes, 2007) | own implementation; dual subproblem |
| Geometric multigrid-preconditioned CG for 3D | Amir, Aage & Lazarov, "On multigrid-CG for efficient topology optimization", SMO 49:815-829 (2014), doi:10.1007/s00158-013-1015-5 | Galerkin coarse operators, symmetric Gauss-Seidel smoothing |
| Nested-dissection ordering for the direct solves | George, SIAM J. Numer. Anal. 10:345-363 (1973), doi:10.1137/0710032 | geometric, on the structured grid |
| Grayness measure Mnd = 4 mean(x(1-x)) | Sigmund, SMO 33:401-424 (2007), doi:10.1007/s00158-006-0087-x | |
| Current direction (not implemented here): matrix-free GPU MG-PCG | Träff, Rydahl, Karlsson, Sigmund, "Simple and efficient GPU accelerated topology optimisation: codes and applications", CMAME (2023), doi:10.1016/j.cma.2023.116043 | found by search, abstract only, not read in full |

## Judge results

| # | Check | Target | PHLASMA | Error | Source / note |
|---|---|---|---|---|---|
| 1a | MBB 60x20, vf 0.5, p 3, rmin 1.5, density filter (top88 ft=2), top88 OC | 218.8032 (127 it) from the top88 algorithm run by an independent minimal implementation in the test | 218.8032 (127 it) | 2.3e-11 rel | Andreassen et al. 2011 print **no** compliance for this case (text and Fig. 3 checked). Tolerance 1e-6 (MY CHOICE). |
| 1b | same, sensitivity filter (top88 ft=1) | 203.1925 (94 it), same reference | 203.2508 (93 it) | 2.9e-4 rel | Tolerance 1e-3 (MY CHOICE): ft=1 is a heuristic and top88's 1e-3 bisection stop amplifies round-off; the module's nested-dissection solve ends one iteration earlier. |
| 1c | cross-check only | 203.1925 / 218.8032 reported by a third-party port (github.com/armpro24-blip/cad-cae-copilot PR 544) | 203.25 / 218.8032 | 2.9e-4 / 0 | not a published source; agrees to 4 decimals for ft=2 |
| 2 | adjoint vs central FD (h = 1e-6), 2D 12x6 and 3D 6x4x3, passive void, 2 load cases, no projection / fixed eta / eta* | < 1e-5 rel | worst 5.5e-7 (compliance), 1.8e-8 (volume) | | the eta* case includes d(eta*)/dx; dropping it (as top99neo's listing does) gives 3.3 % (beta 2) and 4.2 % (beta 8) gradient error, measured |
| 3 | MBB 60x20 MMA + projection (beta 1 -> 32, x2 every 40 it or on change < 0.01) | vol <= 0.5 + 1e-4; Mnd < 0.02 (MY CHOICE) | vol 0.500000, Mnd 0.0001, c 189.68, 215 it | | OC on the same problem: c 191.60, 297 it |
| 3b | 2D outline | polygon area within 3 % of thresholded element area (MY CHOICE) | passes | | contourpy filled contour at 0.5 -> shapely -> DXF + SVG |
| 4 | 3D cantilever 24x12x12 vf 0.15, multigrid-CG, MMA, beta 1 -> 8 | compliance falls within every beta stage after 3 settling iterations; STL closed | 61270 -> 1254.6; all four stages fall; watertight | | marching tetrahedra on the padded field |
| 5a | speed, 2D MBB 300x100 rmin 4, density filter, 20 it | top99neo 0.231 s/it = 4.33 it/s (Matlab R2018b, i7-5500U, Table 3) | MMA 2.92 it/s (0.34 s/it), OC 2.43 it/s | 1.5x slower | solve is 0.29 s of it (SuperLU LU, no Cholesky in scipy) |
| 5b | speed, 3D cantilever 48x24x24 (90 000 DOF), 100 it | top3dmgcg 3.19 s/it, top3D125+MGCG 1.79 s/it (Table 4, same laptop); top3D125 direct 17.4 s/it (1741 s / 100 it) | 2.55 s/it (MGCG, mean 24 CG it, rtol 1e-8) | 1.4x slower than top3D125+MGCG, 1.25x faster than top3dmgcg | different machines and languages: indicative only |

## 3D cantilever compliance vs the published 3993.7

Ferrari & Sigmund 2020, Fig. 8b: 48x24x24, vf 0.12, rmin sqrt(3), ft=3, zero-Neumann filter, 100 redesign steps: **c = 3993.7**.
The paper does not state penal, move, eta, beta or which axis DOF component 3 is, so this row is NOT matched:

| Reading (all: OC, move 0.2, eta* volume-preserving, beta 2 fixed, 100 it) | c after 100 it | vs 3993.7 |
|---|---|---|
| p = 3, load -sin(pi y/24) in z on the free-end edge z = 0 | 7110.6 | +78 % |
| same, load in y | 2597.0 | -35 % |
| same, load in x | 399.3 | -90 % |
| p continuation from 1 (+0.25 every 25 it, top99neo penalCnt; p = 1.75 at it 100), load in z | 2781.5 | -30 % |

Conclusion: the 3D solver, filter and projection are checked by rows 2 and 4; the published 3D number cannot be reproduced without the
call arguments, which the paper does not print. Not claimed as a match.

## Choices (MY CHOICE unless a source is named)

- Default projection schedule beta 1 -> 32, doubling every 40 iterations or when max|dx| < 0.01; eta* volume-preserving.
- Default update MMA, move 0.1; OC move 0.2 (top88).
- Volume limit on the physical (projected) field, passive elements counted.
- 2D and small 3D: sparse direct (SuperLU) with geometric nested-dissection ordering (0.31 s vs 0.53 s for SuperLU's MMD on 300x100).
- 3D >= 30 000 free DOFs: CG + geometric multigrid V-cycle; halve the grid while it has > 15 000 DOFs, then solve directly. Measured on a
  48x24x24 design at iteration 20: 4 levels with Jacobi 89 CG it (4.5 s); 2 levels with Gauss-Seidel 29 CG it (1.8 s).
  pyamg smoothed aggregation with rigid-body modes needed 100-170 CG iterations on the same designs (15 s/it), so it is kept only as
  `solver: "amg"`; reusing a stale hierarchy failed once void elements appeared.
- Surface: marching tetrahedra (Kuhn split) instead of marching cubes, because scikit-image is not installed; the split is conforming,
  so the STL is closed.

## Dependency licences

numpy, scipy (BSD-3), pyamg (MIT), shapely (BSD-3), contourpy (BSD-3), ezdxf (MIT), trimesh (MIT). No MMA package used: `mmapy`
(Deetman's Python port of Svanberg's MMA) is GPL-3.0, so MMA was written from the papers.

## What is missing vs Fusion 360 generative design / NX topology optimisation

Stress and displacement constraints, manufacturing constraints (overhang / additive, milling direction, symmetry, minimum member size by
robust formulation), multiple materials and outcome exploration, B-rep reconstruction from the density field (the outputs are a polygon and
an STL, not a parametric solid), non-uniform meshes / imported design spaces, frequency, buckling, thermal and nonlinear loads, and
GPU or MPI scale (Träff et al. 2023; PETSc TopOpt).
