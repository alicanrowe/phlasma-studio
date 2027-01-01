# PHLASMA vs pro CAD: gap map (17 Dec 2026)

Simulation only, nothing built. Each row: what CLO3D / SolidWorks / Fusion 360 / Siemens NX do, what PHLASMA has, and the open
source or paper used (or proposed) to close the gap. Every lane is judged by deterministic tests against published numbers;
details and sources are in `docs/benchmarks/<lane>.md`. Licences: GPL/AGPL code is never vendored, only optional at run time.

| Capability | Pro tools | PHLASMA before 17 Dec | Closed 17 Dec (judge result) | Still missing / next source |
|---|---|---|---|---|
| B-rep modelling, fillets, shells, STEP | all four | build123d/OpenCascade, feature tree, sketch solver, STEP AP242 + PMI (`nx_*`) | n/a | variable-radius fillets and shell failure repair not tested against a benchmark |
| Assemblies, mates, kinematics | SolidWorks, NX | mates, joints, clash, statics, drives, step_mates inference | n/a | automatic prismatic/turntable inference |
| Solid FEA (linear static) | SolidWorks Simulation, Fusion, NX Nastran | tubes and spars only (`fea.py`, hex) | `solid_fea`: Netgen P2 tets + scikit-fem + pyamg; NAFEMS LE10 -5.352 vs -5.38 MPa (-0.5 %), cantilever -0.56 % | 17 Dec round 2: `solid_modal`, `solid_buckling` (Euler +0.17 %, NAFEMS FV52 mode 8 +0.02 %), `solid_contact` frictionless mortar (NAFEMS roller +0.17 %). Still: friction, bolts, nonlinear, adaptive refinement |
| Topology optimisation | Fusion generative design, NX | none | `topopt`: 2D/3D SIMP, filter, Heaviside projection, OC + own MMA, multigrid CG; top88 MBB reproduced to 2e-11; adjoint vs FD 5.5e-7 | stress limits, overhang/milling constraints, min member size, editable solid output; top99neo Table 5 reproduced to 0.02 % and 3D Fig. 8c to 0.07 % (17 Dec); Fig. 8b still +1.8 % (call settings unpublished) |
| Design optimisation | NX HEEDS, Fusion | patch enumeration, differential evolution | `optimize2`: GP Bayesian (log EI, feasibility), CMA-ES, NSGA-II, DE, optional Optuna; within 1 % of 5 constrained engineering optima in <= 200 evals where DE reached none | trust-region BO for > 20 variables, multi-fidelity |
| CAM (2.5D milling) | Fusion CAM, NX CAM | DXF with kerf and dogbones | `cam`: profile, offset pocket, own adaptive clearing (max engagement 64.9 of 65 deg), drilling, chip thinning (Harvey HEM example), Kienzle force, G-code + dexel replay (0 gouge) | 3D surfacing, 4/5-axis, post library, holder collision |
| Garment drape with measured fabric | CLO3D Fabric Kit | XPBD with `bend_alpha` (found to have no effect on a cantilever) | `fabric_calib`: 74 sourced leather values, Peirce/ASTM D1388 elastica (0.02 %), quadratic bending (Bergou 2006) beside sim_xpbd, mesh-independent to 0.03 % | no published bending rigidity for 1-2 mm cowhide: measure the hide (ASTM D1388, ruler + 41.5 deg wedge); garment thread to wire the new bending into `Cloth.step` |
| Concrete pour | (none of the four; FLOW-3D, RILEM sims) | panel stress under full head, pour plan timing | `pour_flow`: yield stress from slump flow (Roussel-Coussot) and cone slump (Pashias), thin-gap stoppage, thixotropic pressure margin, thin-film Bingham spread sim; `pour_fill`: shortest-path fill and sealed air on the real mold; `mold_fea`: each mold piece on its real shape | flow with inertia and fibres |
| GD&T, tolerance stacks | NX, SolidWorks TolAnalyst | ISO 286 fits, PMI diameters, worst-case/RSS stacks | n/a | datum frames and zones stay "needs engineer" |
| CFD | Fusion CFD, NX Flow | panel/VLM aero only | n/a | candidate: OpenFOAM (GPL, run as a separate program) or a lattice-Boltzmann solver for vents/fans |
| Sheet metal | all four | bends, flats, reliefs, hems, STEP unfold | n/a | bend allowance into `cut_nest` |
