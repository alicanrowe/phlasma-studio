# SWIFT: a speed quad designed the PHLASMA way

One sentence in, a sealed evidence record out. Simulation only: nothing here has been built, bought or flown. Civilian platform
(a speed-run quad with a gimbal camera); no payload or weapon features.

> Design an original four-motor speed-run quadcopter with a gimbal camera under 2 kg that holds 500 km/h for 20 s, with a stretch
> target of 578 km/h.

The route is the fixed PHLASMA one: requirement, goal-backwards search over one design vector, a physics judge (rules never block),
Monte Carlo over every assumption, sealed record, STEP hand-off.

## Result (run `swift_r1/`)

| | |
|---|---|
| Top speed, nominal | **587 km/h** (163 m/s) |
| Top speed over the assumption ranges (400 draws) | p5 578, median 586, p95 594 km/h |
| P(at least 500 km/h) / P(at least 578 km/h) | 1.00 / 0.93 |
| P(every check passes at once) | 0.92 |
| Mass | 1.80 kg (battery 0.68, shell 0.37, motors 0.29) |
| Powertrain | 11S 2.4 Ah (97 Wh), 4 motors at 654 Kv, 6.6 in 3-blade props at 12.1 in pitch, 9.4 kW electrical |
| Time to 99 % of top speed | about 13 s over about 1.8 km (quasi-steady, see limits) |
| Binding limit | advancing-blade tip Mach (held at 1.0 by the throttle), then motor current |

Files: `swift.step` (STEP AP242 assembly, 15 parts with 14 joints, passes `nx.check_step`), `swift.sealed_record.json` (17 requirements judged,
5 listed unverified, seal verifies), `final.json` (every number), `swift_a.png` and `swift_b.png` (renders, no text in pixels).

## The assembly (parts, joints, mates)

`package.mech_for` builds a `phlasma.cad.mech` assembly, exported with `nx.export_mech`: 15 parts, 14 joints (4 continuous prop spin joints
about each thrust axis, a gimbal pan, 9 fixed joints), 13 declared mates that must touch (all pass, gaps under 0.5 mm; props seat 2 mm off the nacelle nose),
and declared interference allowances for the bonded joints only; interference everywhere else is zero. The body and canopy are real hollow shells
(the judge reads the solid outer skin; the assembly gets the hollow one), and the gimbal sphere sits clear inside them. Building this exposed two defects
in the first version: the rear struts stopped 5 mm short of the tapering body, and the body was a solid loft. Both are fixed.
Not modelled: fasteners, wiring, motor internals, the bonded joint's glue line.

## What the judge is

* `prop.py`: blade-element-momentum solver (Prandtl tip and hub loss, swirl, Prandtl-Glauert lift, wave-drag rise, stall) for a
  constant-pitch prop. Sanity bands only (static Ct about 0.12 to 0.15, peak efficiency 0.73, zero-thrust J near pitch/diameter); **not calibrated to any bench data**.
* `judge.py`: motor + pack equations with sag and current limits, prop tables over (rpm, speed), flat-plate drag buildup read from the
  B-rep areas, crossflow drag when the body is not nose-on, edgewise-flow power rise, wake of the front props on the rear, lumped motor and pack
  thermal, strut and fuselage stress, skin buckling, canopy pressure, centrifugal stress.
* `airframe.py`: the surfaced B-rep (lofted teardrop body, clear canopy over the gimbal sphere, four nacelles on thin struts, 3-blade
  props at the BEMT pitch). Geometry checks on the solids: props clear of everything, gimbal inside the skin, all solids valid.
* `swift.py` searches (differential evolution, one pessimistic scenario, limits held 10 % tighter); `final.py` re-judges on the real B-rep with
  Monte Carlo over nine stated assumptions (`judge.ASSUME`), then finds the thinnest wall and cant that maximise the pass rate.

The first search exploited the judge (it asked for 820 km/h, past the 657.59 km/h
[world record](https://newatlas.com/drones/luke-mike-bell-peregreen-v4-guinness-speed)). That exposed missing physics: no limit on the advancing tip Mach and no edgewise-flow
penalty. Both were added and the search was re-run; the table above is the second result.

## The 578 km/h claim, as numbers only

A published claim gave only: 4 motors at 900 Kv, 12S, 6 in props. Run through this model with this airframe (their build is unknown; the prop pitch and
pack size are the two unknowns, so they are scanned), the best case is 607 km/h at 12 in pitch with a 3 Ah pack; with 1.3 Ah the pack current limit holds
it to about 316 km/h. So the stated powertrain is not ruled out by this model, but it needs a high-pitch prop and a large pack, both of which the claim leaves out.

## What this does not show (read before quoting a number)

* **Top speed here is set by an assumption.** The throttle is held to advancing tip Mach 1.0 because the wave-drag model is generic and unvalidated past it.
  Sweep of that cap, same design: 0.80 gives 470, 0.90 gives 531, 1.00 gives 587, 1.05 gives 615 km/h. The Monte Carlo range above does not include this
  uncertainty. A bench test of the real prop at transonic tip speed is the first thing to do.
* BEMT thrust and power, the drag multiplier, and the 55 MPa printed-material strength are assumptions, not measurements; the record lists them as open items.
* The time run is quasi-steady with no rotor or attitude dynamics, and a controller for a body this canted is not designed.
* The structural checks are beam and shell formulas on the lofted geometry, not FEA; the bonded split joint is not analysed. Strut resonance is reported, not judged.
* No cost or BOM is computed. Nothing is ordered.

Rebuild: `PYTHONPATH=. python3 experiments/speed_drone/swift.py optimise <dir>`, then `final.py <dir> 400`, then `package.py <dir> <out> step|evidence|render`.
Tests: `tests/test_speed_drone.py`.
