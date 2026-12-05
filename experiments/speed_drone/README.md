# DART: a speed platform designed the PHLASMA way

Requirement -> goal-backwards generation -> physics judge -> optimisation -> sealed evidence record -> STEP hand-off.
Simulation only. Nothing here has been built, ordered or flown. Civilian platform: no payload bay, no hard points, no stores.

Run order: `python -m experiments.speed_drone.optimize` (about 8 to 25 min on 4 cores), `.run` (Monte Carlo on the CAD-measured
airframe, about 3 min), `.finalize` (evidence, STEP, renders), `.claim_check`.

| File | What |
|---|---|
| `requirements.json` | R1 to R11, written before any geometry. Top speed >= 450 km/h is the headline. |
| `prop.py` | Blade-element/momentum propeller with tip loss, stall and a transonic drag rise, tabulated over J, tip Mach, pitch/diameter. |
| `flight.py` | Pack -> ESC -> motor -> prop -> drag, lift and trim -> top speed, acceleration run, motor temperature, pylon stress; Monte Carlo judge. |
| `geometry.py` | Parametric airframe: analytic estimate for the optimiser and a real OpenCascade B-rep (lofted carbon shell, hollow cambered pylons, pods, twisted 3-blade props). |
| `optimize.py` | Differential evolution over 10 parameters, penalised on every requirement under its margin target. |
| `run.py`, `finalize.py` | Re-measure mass and wetted area from the B-rep, Monte Carlo, evidence record, seal, STEP AP242, renders. |
| `claim_check.py` | Puts a public claim (4 x 900 KV, 12S, 6 in, 578 km/h) through the same judge. |
| `results/` | optimum, judge output, sealed evidence record, `DART_r1.step` (+ `.nx.json`, `.step.check.json`), black textless renders. |

## Result (model, with its assumptions)
Winner: 14S 2200 mAh, four 726 KV 28 mm-class motors, 5.5 in three-blade props at pitch/diameter 2.18, thrust axes canted 32 degrees,
533 mm monocoque, 1.21 kg. Nominal top speed 580 km/h at 13 kW (Monte Carlo 5th to 95th percentile 566 to 593 km/h), 4 s from 30 m/s to 99 percent of top speed.
Propeller efficiency at top speed is only about 26 percent: that is the cost of high-pitch props.
Evidence record status: `failed`, honestly. R4 (current demand within 10 percent of the 80 A / 120C ratings) passes in 70 percent of draws against 90 required;
the other nine judged requirements pass, and five gaps are listed as unverified (stability and control through the hover-to-cruise pitch-over, vibration and flutter,
shell buckling and bonded joints, real prop performance, real ESC/battery behaviour at that current).

## What is assumed, not measured
Propeller airfoil polar, motor resistance and no-load current trends, pack energy density and resistance, carbon laminate strength, skin-friction and pod drag,
inclined-disc prop derate. See `flight.ASSUMED` and the evidence record. The optimiser also pushes to the edge of the prop table
(pitch/diameter 2.2 is the cap; a first run with cap 3.0 claimed 672 km/h and is kept as `results/optimum_unbounded_pd3.json`, not trusted).
A thrust-stand run and a GPS-logged run are what would calibrate this.
