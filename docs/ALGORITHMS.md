# Algorithms

Standard (alican, 8 Dec 2026): no vibe-coded agent slop. A language model may only read the person's words. Everything that
turns a problem into a design, chooses parts, sizes them and judges them is deterministic code with a named method, a reference,
a benchmark against an exact or independent solution, and tests that pin the numbers. Same input, same answer, every run.
Each section below belongs to one module; add yours when you add an algorithm.

## phlasma robot (problem in, buildable robot out)
Code: `phlasma/robot/`. Tests: `tests/test_robot.py`. Every `make` re-runs the solver benchmarks and puts each one in the sealed record.

| Step | Method | Reference | Checked against |
|---|---|---|---|
| Words to spec | rule parser (regular expressions, unit table, stated defaults). No model in the loop; a model in front may only fill the same JSON spec | `interview.py` | tests with feet, metres, budgets, power and water words |
| Part choice | exhaustive enumeration of every beam, leg, wheel, motor, belt, pulley, screw, board, supply, pump or valve, battery, panel in the parts set, filtered by performance predicates, ordered by cost: exact optimum under the stated cost, no heuristic and no randomness | `gantry.design`, `parts.candidates` | test pins the chosen set and the numbers; same result twice |
| Beam deflection and stress | Euler-Bernoulli beam, simply supported, midspan point load plus self weight; bending stress sigma = M c / I with a dynamic load factor 1.5 and safety factor 3 on yield | Gere and Goodno, Mechanics of Materials; Roark's Formulas for Stress and Strain | independent finite-element solve (cubic Hermite elements), error 2e-11 on the benchmark beams |
| Column buckling (leadscrew) | Euler, pinned ends, Pcr = pi^2 E I / L^2, safety 3 | Euler; Timoshenko and Gere, Theory of Elastic Stability | finite-element eigenvalue with geometric stiffness, error 1e-8 |
| Leg sway, tool column | cantilever tip deflection F L^3 / 3 E I, with a stated fixity fraction at the wheel plate | Roark | closed form pinned in tests |
| Wheel loads, tipping | static equilibrium with overturning couples from tool drag and axis acceleration | statics | pinned numbers |
| Wheel axle | cantilever bending of the bolt, sigma = M / (pi d^3 / 32), against 8.8 yield with safety 2.5 | Shigley, Mechanical Engineering Design, ch. 3 and 8 | pinned |
| Belt drive | force from m (a + mu g) + process force, torque at the motor with efficiency 0.88 and rotor inertia, motor speed from belt speed and pulley radius; the motor must deliver 1.6 times (2.0 for an assumed curve) the torque on its own datasheet speed-torque curve | motor datasheet curves (interpolated) | pinned |
| Power screw | torque and efficiency from the lead angle and friction angle with the thread half-angle correction; self-locking when tan(lead angle) < mu / cos(alpha) | Shigley eq. 8-5 | independent algebraic form, error 1e-16 |
| Energy and power | stepper power 0.5 V I per energised motor, pump power on the water rows, board idle all day; battery sized by energy (usable fraction, cold derate, converter loss) and by power (C-rate), panel by sun hours and loss factor | `gantry.pick_energy` | pinned; sized-by-power case tested |
| Motion judge | MuJoCo rigid-body model (three slide joints, reflected rotor inertia, Coulomb and viscous friction, process forces) run over the whole job under the same controller that is written out: trapezoid references, feed-forward plus PD, force clipped to the motor curve | MuJoCo (Todorov et al.) | a free mass under constant force matches F t^2 / 2m within 0.1 %; trapezoid distance and time exact; run is bit-identical twice |
| Manufacturing | minimum hole diameter, hole to edge, web between holes against plate thickness for the cutting process; stock thickness; fits the sheet; exact solid clash check (OpenCascade and manifold booleans); printed parts: bed fit and overhang area | `judge.PROCESS`, `phlasma/cad/buildable_rules.json` | tests plant mistakes in `tests/test_cad.py` and `tests/test_buildable.py` |
| Evidence | every check becomes a requirement with value, limit and margin, sealed and re-verified; two requirements stay open on purpose (vendor check, field use) | `phlasma/assure` | `test_end_to_end_small_bed_is_judged_sealed_and_the_controller_agrees` |
| Re-judging | same selection under new figures, and best selection now, over an updated parts set | `verbs.rejudge` | tested with a new battery |

What these benchmarks do and do not show: they show the solvers are right on cases with known answers. They are not measurements of hardware.
The seed parts data is class-typical and not checked at any vendor; a record counts it as such. Nothing has been built.
