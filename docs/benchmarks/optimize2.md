# optimize2 benchmarks (17 Dec 2026)

Simulation only, nothing built. Produced by `tools/bench_optimize2.py` (raw rows: `optimize2_results.json`); the deterministic CI subset is `tests/test_optimize2.py` (17 tests, about 55 s).
Seeds 0 to 4, median over seeds. "Gap" is |f - f*| / |f*| of the best *feasible* point; "evals to 1 %" counts distinct designs judged until a feasible point within 1 % of f*
("> budget" when the median run never got there; "inf" as median best means fewer than 3 of 5 runs found any feasible point). Seconds are optimizer wall time on a shared
4-core machine with the test function costing microseconds, so they are the optimizer's own overhead per run; with a real PHLASMA judge (0.3 s to several seconds a design) that
overhead is small next to the evaluations for budgets up to a few hundred.

Backends: `de` = the existing `optimize_free` search (scipy DE, static penalty 1e3 x violation, Sobol start), `cmaes` / `bo` / `nsga2` / `random` = built in (numpy + scipy),
`tpe`, `optuna_cmaes` = Optuna 5.1.0 (MIT), `pycma` = pycma 4.6.0 (BSD-3-Clause, augmented-Lagrangian constraints), `optuna_nsga2` = Optuna. Optuna's GPSampler needs torch and was not run.
Optuna's CmaEsSampler has no constraint support, so on constrained problems it optimises through infeasible space and keeps the first feasible point it saw.

## Published optima

| problem | vars | f* | source (read 17 Dec 2026) |
|---|---|---|---|
| G06 | 2 cont., 2 ineq. | -6961.81387558015 | CEC 2006 suite, Liang et al. tech. report 18 Sep 2006; x* and definitions via SACOBRA Gproblems.R (https://rdrr.io/cran/SACOBRA/src/R/Gproblems.R), f* via arXiv:1903.04886 |
| G08 | 2 cont., 2 ineq. | -0.0958250414180359 | same |
| G09 | 7 cont., 4 ineq. | 680.630057374402 | same |
| pressure vessel | 2 int. (x 0.0625 in) + 2 cont., 4 ineq. | 6059.714335048436 (proved global) | Yang, Huyck, Karamanoglu, Khan, IJBIC 5(6) 2013, https://arxiv.org/abs/1403.7793 (30 Mar 2014) |
| welded beam | 4 cont., 7 ineq. | 1.724852 | Coello 2000 formulation, best known as reported by Cagnina, Esquivel, Coello, Informatica 32(3) 2008 (cited in https://arxiv.org/abs/1804.05429, Apr 2018) |
| Branin | 2 cont. | 0.397887 | Surjanovic and Bingham VLSE, https://www.sfu.ca/~ssurjano/branin.html; constants as BoTorch synthetic.py (commit d9b087f) |
| Hartmann6 | 6 cont. | -3.32237 | VLSE https://www.sfu.ca/~ssurjano/hart6.html; A, P, alpha as BoTorch synthetic.py (commit d9b087f) |
| ZDT1 (30 vars) | 2 objectives | HV 120 + 2/3 at ref (11, 11) | Zitzler, Deb, Thiele 2000; ref and HV as BoTorch multi_objective.py (commit d9b087f); checked here by integrating the true front |
| BNH | 2 objectives, 2 ineq. | HV 5285.26 at ref (140, 50) | Binh and Korn 1997; HV computed here from the analytic Pareto set (Deb 2001) |

Every f* is re-derived in `test_published_optima_reproduce` by evaluating the published x* (agreement 5e-6 relative, x* feasible to 1e-5). One trap found: the welded-beam
buckling load in arXiv:2404.04495 app. A uses sqrt(E G) where Coello's form uses E; under that variant the published x* violates the buckling constraint by 37 %. The Coello form is used here.

## 1. Constrained single objective, budget 200 (and 2000 for de / cmaes); 3. sample efficiency (evals to 1 %)

| problem | published f* | method | budget | median best | median gap % | runs within 1 % | median evals to 1 % | median first feasible | median s |
|---|---|---|---|---|---|---|---|---|---|
| g06 | -6961.81 | bo | 200 | -6951.71 | 0.145 | 5/5 | 23 | 10 | 48.6 |
| g06 | -6961.81 | cmaes | 200 | -1800.41 | 74.1 | 0/5 | - | 34 | 0 |
| g06 | -6961.81 | de | 200 | inf | - | 0/5 | - | 142.5 | 0.01 |
| g06 | -6961.81 | optuna_cmaes | 200 | inf | - | 0/5 | - | 122 | 0.12 |
| g06 | -6961.81 | pycma | 200 | inf | - | 0/5 | - | 54.5 | 0.04 |
| g06 | -6961.81 | random | 200 | none feasible | - | 0/5 | - | - | 0 |
| g06 | -6961.81 | tpe | 200 | inf | - | 0/5 | - | 165 | 0.35 |
| g06 | -6961.81 | cmaes | 2000 | -6961.81 | 7.68e-05 | 5/5 | 560 | 125 | 0.04 |
| g06 | -6961.81 | de | 2000 | -6162.26 | 11.5 | 1/5 | > budget | 173 | 0.04 |
| g08 | -0.095825 | bo | 200 | -0.095825 | 6.14e-07 | 5/5 | 20 | 7 | 55.3 |
| g08 | -0.095825 | cmaes | 200 | -0.0958067 | 0.0191 | 5/5 | 159 | 36 | 0 |
| g08 | -0.095825 | de | 200 | -0.0928412 | 3.11 | 2/5 | > budget | 61 | 0 |
| g08 | -0.095825 | optuna_cmaes | 200 | 0.00456309 | 105 | 0/5 | - | 57 | 0.11 |
| g08 | -0.095825 | pycma | 200 | -0.00766924 | 92 | 0/5 | - | 50 | 0.05 |
| g08 | -0.095825 | random | 200 | -0.000691781 | 99.3 | 0/5 | - | 46 | 0 |
| g08 | -0.095825 | tpe | 200 | -0.094288 | 1.6 | 2/5 | > budget | 24 | 0.32 |
| g08 | -0.095825 | cmaes | 2000 | -0.095825 | 6.83e-11 | 5/5 | 159 | 36 | 0.04 |
| g08 | -0.095825 | de | 2000 | -0.095825 | 7.24e-14 | 4/5 | 269 | 61 | 0.03 |
| g09 | 680.63 | bo | 200 | 681.273 | 0.0944 | 4/5 | 119 | 17 | 97.5 |
| g09 | 680.63 | cmaes | 200 | 992.138 | 45.8 | 0/5 | - | 15 | 0.01 |
| g09 | 680.63 | de | 200 | 4049.71 | 495 | 0/5 | - | 110 | 0.01 |
| g09 | 680.63 | optuna_cmaes | 200 | 1183 | 73.8 | 0/5 | - | 1 | 0.12 |
| g09 | 680.63 | pycma | 200 | 1183 | 73.8 | 0/5 | - | 1 | 0.04 |
| g09 | 680.63 | random | 200 | 11089.4 | 1.53e+03 | 0/5 | - | 98.5 | 0 |
| g09 | 680.63 | tpe | 200 | 791.971 | 16.4 | 0/5 | - | 1 | 0.55 |
| g09 | 680.63 | cmaes | 2000 | 681.112 | 0.0709 | 5/5 | 749 | 15 | 0.08 |
| g09 | 680.63 | de | 2000 | 701.433 | 3.06 | 0/5 | - | 110 | 0.05 |
| pressure_vessel | 6059.71 | bo | 200 | 6060.71 | 0.0164 | 5/5 | 55 | 2 | 52.1 |
| pressure_vessel | 6059.71 | cmaes | 200 | 12981.1 | 114 | 0/5 | - | 1 | 0 |
| pressure_vessel | 6059.71 | de | 200 | 13873 | 129 | 0/5 | - | 3 | 0.01 |
| pressure_vessel | 6059.71 | optuna_cmaes | 200 | 22754.6 | 276 | 0/5 | - | 1 | 0.16 |
| pressure_vessel | 6059.71 | pycma | 200 | 106295 | 1.65e+03 | 0/5 | - | 1 | 0.04 |
| pressure_vessel | 6059.71 | random | 200 | 19079.4 | 215 | 0/5 | - | 2 | 0 |
| pressure_vessel | 6059.71 | tpe | 200 | 8422.11 | 39 | 0/5 | - | 1 | 0.66 |
| pressure_vessel | 6059.71 | cmaes | 2000 | 6137.68 | 1.29 | 2/5 | > budget | 1 | 0.05 |
| pressure_vessel | 6059.71 | de | 2000 | 13873 | 129 | 0/5 | - | 3 | 0.03 |
| welded_beam | 1.72485 | bo | 200 | 1.73007 | 0.302 | 5/5 | 45 | 11 | 129 |
| welded_beam | 1.72485 | cmaes | 200 | 3.02254 | 75.2 | 0/5 | - | 32 | 0 |
| welded_beam | 1.72485 | de | 200 | 3.43754 | 99.3 | 0/5 | - | 10 | 0.01 |
| welded_beam | 1.72485 | optuna_cmaes | 200 | 5.08384 | 195 | 0/5 | - | 1 | 0.12 |
| welded_beam | 1.72485 | pycma | 200 | 2.05565 | 19.2 | 0/5 | - | 1 | 0.05 |
| welded_beam | 1.72485 | random | 200 | 3.84057 | 123 | 0/5 | - | 13 | 0 |
| welded_beam | 1.72485 | tpe | 200 | 2.20495 | 27.8 | 0/5 | - | 1 | 0.45 |
| welded_beam | 1.72485 | cmaes | 2000 | 1.72633 | 0.0854 | 4/5 | 1544 | 32 | 0.05 |
| welded_beam | 1.72485 | de | 2000 | 1.75217 | 1.58 | 2/5 | > budget | 10 | 0.05 |
| branin | 0.397887 | bo | 200 | 0.397888 | 0.000157 | 5/5 | 29 | 1 | 10.7 |
| branin | 0.397887 | cmaes | 200 | 0.397892 | 0.00136 | 5/5 | 109 | 1 | 0.01 |
| branin | 0.397887 | de | 200 | 0.418813 | 5.26 | 2/5 | > budget | 1 | 0.01 |
| branin | 0.397887 | optuna_cmaes | 200 | 0.397898 | 0.00268 | 5/5 | 136 | 1 | 0.1 |
| branin | 0.397887 | pycma | 200 | 0.397898 | 0.00277 | 5/5 | 141 | 1 | 0.02 |
| branin | 0.397887 | random | 200 | 0.553262 | 39 | 0/5 | - | 1 | 0 |
| branin | 0.397887 | tpe | 200 | 0.399596 | 0.429 | 4/5 | 183 | 1 | 0.32 |
| branin | 0.397887 | cmaes | 2000 | 0.397887 | 8.99e-05 | 5/5 | 109 | 1 | 0.04 |
| branin | 0.397887 | de | 2000 | 0.397887 | 8.99e-05 | 5/5 | 260 | 1 | 0.04 |
| hartmann6 | -3.32237 | bo | 200 | -3.32235 | 0.000577 | 3/5 | 63 | 1 | 16.4 |
| hartmann6 | -3.32237 | cmaes | 200 | -3.259 | 1.91 | 2/5 | > budget | 1 | 0.01 |
| hartmann6 | -3.32237 | de | 200 | -2.43304 | 26.8 | 0/5 | - | 1 | 0.01 |
| hartmann6 | -3.32237 | optuna_cmaes | 200 | -3.3034 | 0.571 | 3/5 | 184 | 1 | 0.13 |
| hartmann6 | -3.32237 | pycma | 200 | -3.09155 | 6.95 | 0/5 | - | 1 | 0.02 |
| hartmann6 | -3.32237 | random | 200 | -2.01967 | 39.2 | 0/5 | - | 1 | 0.01 |
| hartmann6 | -3.32237 | tpe | 200 | -3.28043 | 1.26 | 1/5 | > budget | 1 | 0.45 |
| hartmann6 | -3.32237 | cmaes | 2000 | -3.32237 | 5.99e-05 | 5/5 | 244 | 1 | 0.06 |
| hartmann6 | -3.32237 | de | 2000 | -3.32156 | 0.0242 | 3/5 | 1036 | 1 | 0.06 |

## 2. Multi-objective: hypervolume against the true front

| problem | method | budget | median hypervolume / true | min | median front size | median s |
|---|---|---|---|---|---|---|
| bnh | bo | 100 | 0.9854 | 0.9812 | 64 | 6.58 |
| bnh | nsga2 | 200 | 0.9832 | 0.9814 | 89 | 0.01 |
| bnh | nsga2 | 2000 | 0.9981 | 0.9979 | 576 | 0.15 |
| bnh | optuna_nsga2 | 200 | 0.9790 | 0.9728 | 62 | 0.05 |
| bnh | random | 200 | 0.9812 | 0.9777 | 55 | 0 |
| zdt1 | bo | 200 | 0.9993 | 0.9985 | 13 | 57.4 |
| zdt1 | nsga2 | 200 | 0.7966 | 0.7712 | 11 | 0.03 |
| zdt1 | nsga2 | 20000 | 1.0000 | 1.0000 | 1259 | 2.83 |
| zdt1 | optuna_nsga2 | 200 | 0.7901 | 0.7736 | 9 | 0.18 |
| zdt1 | random | 200 | 0.7728 | 0.7616 | 11 | 0.01 |


## 4. Integration on real PHLASMA generators (seed 0)

| case | method | designs judged | result | check |
|---|---|---|---|---|
| spring generator, examples/cad/spring/spring.req.json: wire categorical (11 sizes) x index integer (17 steps), wire volume, 6 generator rows as constraints | bo | 40 | wire 1.2 mm, index 8.5, 326.17 mm3 | equals the generator's own exhaustive pick; the generator restricted to that wire and index seals a record with `verified: true` (test_spring_generator_optimum_passes_its_own_verify_record) |
| same | de / nsga2 / random / cmaes | 63 / 80 / 80 / 80 | 326.17 / 326.17 / 326.17 / 358.15 mm3 | cmaes stuck one index step away at 80 |
| clamp study (optimize_free format, feature-tree rebuild + clash in loop), mass | optimize_free (DE) | 170 | a 12.05, t 12.0, 0.0805 kg, 35.8 s | baseline |
| same, `phlasma cad optimize2` | bo | 12 | a 12.00, t 12.0, 0.0801 kg, 3.6 s | every manifest row and the clash pool pass |
| same, objectives mass + min_margin | bo (ParEGO) | 30 | 12-point Pareto front, 0.080 kg at worst margin 1.00 to 0.223 kg at 1.50 | feasible front |

## Reading

* At budgets of 200 or fewer evaluations the built-in `bo` is the only backend that reached 1 % of the published optimum on every constrained problem in most seeds
  (G06 5/5 in a median 23 evaluations, G08 5/5 in 20, G09 4/5 in 119, pressure vessel 5/5 in 55, welded beam 5/5 in 45), where the `de` baseline reached none of them in 200 and
  G06 / G09 / pressure vessel not even in 2000 (pressure vessel stays at 13873, 129 % above, in all 5 seeds: the static penalty and continuous relaxation of the integer thicknesses stall it).
* `cmaes` is the best cheap-overhead backend once the budget is large (2000): G06 / G08 5/5, G09 5/5 at 0.07 %, welded beam 4/5; the mixed-integer pressure vessel is its weak case (2/5).
* Sample efficiency (budget <= 200, evals to 1 %, median): Branin bo 29 / cmaes 109 / de never (2 of 5 runs); Hartmann6 bo 63 (3/5) / cmaes > 200 / de never.
* Multi-objective: NSGA-II matches the true ZDT1 front (HV ratio 1.0000 at 20000 evaluations) and BNH (0.998 at 2000); at 200 evaluations ParEGO `bo` reached 0.999 on ZDT1
  where NSGA-II and Optuna NSGA-II reached 0.80 and 0.79.
* Cost of `bo`: 10 to 130 s of optimizer time per 200-evaluation run (GP refits, one GP per constraint), i.e. 0.05 to 0.65 s per design. That is the right trade for a PHLASMA
  judge that rebuilds a design (0.3 s for the clamp, seconds for FEA), and the wrong one for microsecond functions, where `cmaes` with a larger budget is better.
* A multi-threaded OpenBLAS made the GP 14x slower (27 s against 1.9 s for 40 Branin evaluations) from thread spin between thousands of tiny calls; `bo` now pins BLAS to one thread.

## Recommended default

`method: "auto"`: `bo` for one objective at budgets up to 300 and up to 20 variables, `cmaes` above; `bo` (ParEGO) for several objectives up to 300 evaluations, `nsga2` above.
