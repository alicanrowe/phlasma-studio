# phlasma robot: a plain problem in, a buildable robot out

```
phlasma robot interview job.json --out run/   {"problem": "water my 8 ft by 4 ft raised bed, no mains power"} -> spec, assumptions, open questions
phlasma robot make      job.json --out run/   problem or spec -> judged design -> everything below
phlasma robot rejudge   job.json --out run/   {"run": "earlier run/", "parts": ["new data"]} -> what the old design is today
phlasma robot parts     job.json --out run/   list the parts set; {"add": file} validate; {"parse": "datasheet text", "kind": "motor"}
```
Software only. Nothing is built or bench tested, and every record says so.

## What `make` writes
| File | What |
|---|---|
| `spec.json` | the numbers the plain words became, with every assumption listed |
| `cad/*.step`, `cad/stl/`, `cad/*.glb` | the whole assembly (exact solids), each part, and a viewer model |
| `cad/dxf/*.dxf`, `cad/dxf/nested/` | one DXF per plate and a nested sheet, ready for waterjet or laser (CUT_INNER then CUT_OUTER) |
| `bom.csv`, `bom.json` | bought parts (quantities read off the CAD), cut and printed parts, totals as a range, how far each line was checked |
| `assembly_guide.html/.md` | step by step, plain words, bolt and measurement per step, first-power checklist, time ranges |
| `control/` | `config.json` (steps per mm etc.), `coverage.gcode` (GRBL), `controller.py` (stdlib only: dry-run, schedule, moisture gate) |
| `design/judge.json` | every check as value, limit, margin; `sim.json` and the trace of the whole pass |
| `seal/`, `report/` | the sealed evidence record and its report (same machinery as the vehicles) |

## How it decides (goal-backwards, physics as judge)
1. `interview.py` turns words into a spec; each default is stated, and the few questions that would change the design are listed.
2. `gantry.py` tries every beam, leg, wheel, motor, belt, pulley, screw, board, supply, pump or valve, battery and panel the parts set allows and keeps the cheapest set passing every closed-form check (beam deflection and stress with a finite-element cross-check, leg sway, wheel load and axle stress, tipping, motor torque against its own speed curve, belt load, screw self-locking and buckling).
3. `cad.py` builds the plates around the chosen parts (motor flange pattern, wheel bore, tube size), so changing a part reshapes the plates.
4. `sim.py` runs the whole watering or weeding pass in MuJoCo with the same controller that is written out.
5. `judge.py` adds manufacturability (hole size, edge distance and web against plate thickness, stock thickness, fits the sheet, printable), exact clash check, electrics, water depth and time. If motion fails, speed and acceleration are lowered and it runs again (up to 3 times).
6. The evidence record lists every check, and keeps two requirements open on purpose: bought parts checked at their vendors, and works in the field.

## No fixed catalog; future proof
A part is data: `{id, kind, mass_kg, price_usd, source, confidence, perf: {...}}` with performance, not a model number the code knows (`parts.py` lists the numbers each kind needs). Motors carry a torque curve, batteries Wh/kg, C-rate, usable fraction, cycles and $/kWh, panels W/m2, tubes exact geometry (section properties are computed). Anything meeting the numbers is a candidate: a vendor part, one parsed from datasheet text (`parts parse`, marked `parsed-unchecked`), a CSV vendor export, or a typed-in future technology (`confidence: hypothetical`). If nothing qualifies a custom part (a sourcing spec) is written and the judge flags it; nothing is dropped.

Add data with `"parts": ["folder or file"]` in a job or `PHLASMA_PARTS`. `rejudge` then answers two things for an old run: do the same parts still pass under the new figures, and what would be picked now (example: `examples/robot/parts/new_battery_demo.json` cuts the battery of the raised-bed example from 1.86 kg to 0.43 kg; the demo numbers are made up).

## Algorithms
Every step is a named, deterministic method with a reference and a benchmark; see [../ALGORITHMS.md](../ALGORITHMS.md). A language model may only read the words in front of `interview`; it never chooses parts or judges.

## Limits, stated
- The seed data (`library/`) is class-typical, not vendor-checked. Prices are estimates; plate cutting is priced from area. Treat the totals as ranges.
- Three families so far: a gantry over a bed, a four-wheel skid-steer rover (carry a load along rows, over slopes, on a day's battery; `examples/robot/harvest_rover.job.json`), and a three-joint pick-and-place arm (`examples/robot/tray_arm.job.json`: payload, reach, cycle time, accuracy; joint actuators and tube are chosen from the parts set). Families register in `FAMILIES` in `verbs.py`.
- Two arm actuators are read from the vendor's own product pages (CubeMars AK80-64 and AK80-8: torque, speed, Kt, phase resistance, backlash, weight, size, price; confidence `datasheet`). Torsional stiffness, bolt pattern and efficiency are NOT on those pages: they are estimates, listed in each part's `perf.unchecked` and repeated in the BOM line. The other joint actuators and every gearmotor are still class-typical; torsional stiffness and backlash drive the accuracy check, so measured vendor figures matter most there.
- The rover judge says no when physics says no (for example 60 kg up a 20 % slope in mud on four wheels), and names the nearest miss; add a stronger part or a different drive to the parts set and it re-runs.
- CAD draws bought parts as envelopes and leaves belts and small hardware out; the guide and BOM carry them.
- The sim has no belt stretch, backlash, step loss (a force past the curve is clipped and shows as tracking error), wind or wheel wear.
- Open-source reuse: build123d (Apache-2.0), MuJoCo (Apache-2.0), shapely (BSD), ezdxf (MIT), trimesh (MIT), scikit-fem (BSD). Reference designs such as FarmBot were studied for the layout idea only; no code or CAD from them is in the product. GPL or NC tools (gmsh, bpy, Triangle) are not used.
