# Topology optimisation benchmarks (`phlasma cad topopt`)

Simulation only, nothing built. Every number below was measured on 17 Dec 2026 on this repo's worktree (one Python process,
`OMP_NUM_THREADS=1`, shared 4-core Linux box, Python 3.13, numpy 2.5, scipy 1.18, pyamg 5.4) unless a source is named.
Judge: `PYTHONPATH=. python -m pytest tests/test_topopt.py -q` (15 tests, 50 s with other jobs running). Benchmarks: `tools/bench_topopt.py`.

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

## Ferrari & Sigmund 2020 numbers reproduced with the published loop (`optimize_neo`)

**Primary sources read on 17 Dec 2026:** the authors' listings in the arXiv source tarballs (https://arxiv.org/e-print/2005.05436v1, dated
13 May 2020, and https://arxiv.org/e-print/2005.05436 = v2, 29 Jul 2020: files `myTop99.txt`, `myTop125.txt`) and the .m files linked from
https://www.topopt.mek.dtu.dk/Apps-and-software/New-99-line-topology-optimization-code-written-in-MATLAB (`top99neo.m`, `top3d125.m`). The SMO
article page was not opened. `optimize_neo` is a reimplementation of that loop (not a transcription; the .m files carry an "all rights reserved"
note). Common to all versions: E0 1, Emin 1e-9, nu 0.3; Ke is the standard trilinear hex / bilinear quad matrix (the listing's 300 + 300
coefficients equal `ke_hex(0.3)` to 6e-17, checked); MBB: load -1 in y at the top-left node, x fixed on the left edge, y fixed at the
bottom-right node; 3D cantilever: all DOFs fixed at x = 0, load -sin(pi j / nely) in z on the free-end nodes at z = 0; OC with move limit,
lambda bisected on [0, mean(ocP)/volfrac] to 1e-4 against mean(x) of the design variables; eta* by Newton to |f| <= 1e-6 with no
d(eta*)/dx term in the gradient; stop at ch <= 1e-6 or maxit.

Version differences that matter (all found by diffing the three sources):

| | arXiv v1 (13 May 2020) | arXiv v2 (29 Jul 2020) | DTU download |
|---|---|---|---|
| filter BC | 2D zero padding only; 3D 'symmetric' only | ftBC argument | ftBC argument |
| 2D filter | xTilde = H(x/Hs), dc = H(dc)/dHs | H(x)/Hs, H(dc/dHs) | as v2 |
| 3D filter | H(x/Hs), H(dc)/dHs | H(x/Hs), H(dc)/dHs | H(x)/Hs, H(dc/dHs) |
| dprj in dHs evaluated at | projected field | filtered field | filtered field |
| penalCnt / betaCnt | {1,3,25,0.25} / {1,2,25,2} | same | {1,1,25,0.25} / {1,1,25,2} (continuation off) |
| example call | none | none | `top99neo(300,100,0.5,3,8.75,3,'N',0.5,2,0.2,500)`, `top3D125(24,12,12,0.12,3,sqrt(3),1,'N',0.5,1,0.2,100)` |

Consequences, measured: with H(dc)/dHs and H(dV)/dHs, dHs cancels in the OC ratio, so in v1 and in the v2 3D listing the projection
derivative has no effect on the update (v1 and v2 3D runs are identical to 1e-12; test `test_neo_arxiv_3d_listing_ignores_projection_derivative`).
H(x/Hs) with zero padding lets xPhys exceed 1 near the edge; `optimize_neo` keeps that (no upper clip), as MATLAB does.

| # | Published (Ferrari & Sigmund 2020) | Call used (source of each setting) | PHLASMA | Error | Time (1 core, shared box) |
|---|---|---|---|---|---|
| 6a | Table 5 T1: MBB 300x100, f 0.5, rmin 8.75, p 3, density filter, 2500 it: **c = 252.7**, residual 1.03e-5 | v1 listing (paper's own, same Table in v1), ft 1, zero-padded filter (v1 has no other), move 0.2 (DTU example call), maxit 2500 | **252.683**, residual 1.000e-5 | **-0.007 %** | 269 s |
| 6b | Table 5 T2: as T1 with eta* projection, beta 2: **c = 246.1** | v1 listing, ft 3, eta 0.5, beta 2, rest as 6a | **246.058** | **-0.017 %** | 293 s |
| 6c | same rows with the DTU file | T1 / T2 with ftBC 'D': 223.36 / 218.60; with 'N': 224.69 / 218.57 | | -11.6 % / -11.2 % | 280-300 s |
| 7a | Fig. 8c: 48x24x24, f 0.12, rmin sqrt(3), ft 3, Dirichlet filter, 100 it: **c = 4074.3** | DTU file, penal 3, eta 0.5, beta 2, move 0.2 (DTU 2D example values; the paper prints no 3D call) | **4071.62** | **-0.07 %** | 153 s |
| 7b | same | v2 listing order, same call | 4088.25 | +0.34 % | 149 s |
| 7c | Fig. 8b: same, Neumann filter: **c = 3993.7** | DTU file, same call | 4066.72 | **+1.83 %, NOT matched** | 151 s |
| 7d | same | v1 / v2 listings (identical here), same call | 4077.31 | +2.09 % | 140-159 s |
| 7e | same | DTU file, beta 1 (the DTU 3D example's value) | 4205.57 | +5.3 % | 169 s |
| 7f | same | v2 listing, beta 1 -> 3 at it 25 (its betaCnt) | 3644.43 | -8.7 % | 177 s |

Reading: the 2D Table 5 values are reproduced to 0.02 % once the v1 code (the code the paper was written with: zero-padded filter, H(x/Hs)
normalisation) is used; the DTU file's normalisation H(x)/Hs gives an 11 % stiffer result on the same call, because with rmin = 8.75 the
filter edge rule changes the optimum a lot. Fig. 8c (Dirichlet) is reproduced to 0.07 % by the DTU file with penal 3 / beta 2 / move 0.2.
Fig. 8b (Neumann) stays 1.8 % above the paper under every reading tried; the solver is not the cause (CG rtol 1e-8 vs 1e-12: same c to 1e-10),
nor the element matrix (identical), nor the edge mirror (H symmetric, Hs uniform as for imfilter 'symmetric'). The paper's call arguments
for Fig. 8 are printed nowhere I could find (paper text, both arXiv versions, DTU page), so penal / beta / move remain the open variables;
not claimed as a match. MG-CG (rtol 1e-8) replaces the authors' Cholesky in every row (2D: equal to the direct solve to 1e-10 after 20 it).
Benchmarks: `tools/bench_topopt.py neo3d` and `neo2d`. The earlier `cantilever3d` reading (this module's own OC with physical-volume bisection,
exact gradient) gave 7110.6 on the same call; that loop differs from the published one in the volume bisection (physical vs design field), the LM bracket and
the d eta*/dx term; which of these accounts for the gap was not separated.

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
