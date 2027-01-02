# turn on two unseen sets of round parts

Simulation only. Nothing here was turned.

`turn` takes a finished round part (STEP) and writes the programs for a 2-axis lathe: facing, outside and inside profiles, grooves from the side and in the face, drilling on centre, parting off, and single-point threads, in one or
two chuckings. Or it refuses, with the spot and the reason. `howto` sends round parts here.

## The fair count: 23 of 31
40 parts written by a separate agent that had not read the planner, sealed with a hash before the code was frozen (commit 06691e74), and run once. The agent said beforehand which parts a 2-axis lathe should make and why.

| | Parts | Programs that pass | Refused |
|---|---|---|---|
| Meant for a lathe | 31 | **23** | 8 |
| Not meant for a lathe (flats, off-centre holes, closed cavities, 60-diameter stems) | 9 | 0 | 9 |

23 of 31 is 74 %, with a 95 % interval of 57 to 86 % (Wilson). All 23 were checked a second time by a separate test that samples points in the finished metal and the leftover metal: no disagreement.

The 8 refused:

| Part | Reason given | What we think of it |
|---|---|---|
| t08, t26, t38, t39 | the program failed its own replay, so it was withheld | planner's fault |
| t14 | "can't be parted off clean in one chucking" | planner's fault, and the wrong reason: a blade got into a groove and not out |
| t16 | too little plain outside to hold | true for cylindrical jaws; a slow taper could be held in jaws bored to match |
| t18 | no insert gets at one place without its holder hitting | the assumed set's limit: the hub stands in a recess 25 mm deep and the set's deepest blade for faces is 18 mm. A shop with a longer one could do it |
| t36 | a sharp inside corner at the bottom of a hole | right: every insert has a round corner |

t08, t14 and t26 pass since a366d07a. They are not added to the count.

## The set before it: 24 of 38
The first version (83559755) ran on 50 parts by another separate agent: 24 of the 38 meant for a lathe got programs that pass, 12 were refused and 2 stopped with an error. All 12 not meant for a lathe were refused. That set then became
development material: the version above was mended on it. On the final code it gives 33 of 38, and the second set 26 of 31; neither is an unseen count any more. Three of the five left are longer than 5 diameters and need a tailstock.

Both counts are from agents' drawings of everyday round parts, not from a shop's order book.

## How a program is judged
The judge works on the program text after it is written, read back by a separate reader, not on the planner's moves. In the half plane through the axis it sweeps each insert, holder and bar exactly (polygons, no pixels) and removes
the metal from the bar.

| Check | Limit |
|---|---|
| Cut into the finished part | 0.02 mm |
| Metal left over | 0.05 mm |
| Rapid move meets metal or jaws | none |
| Holder, shank or bar meets metal or jaws | none |
| Wider cut than the chart allows | none |
| Thread: pitch, depth, start and run-out | within the tool's range; short run-outs are reported |
| Stick-out | 5 diameters, halved cuts above 3 |

Damaged programs: 256 were made by moving, dropping or changing one thing (seeds 1 to 3). Each that came through as a pass was sampled by the second method, and none of those was harmful.

Random parts with threads from either end (`tools/fuzz_turn.py`) found most of the faults. They are development material.

## What is assumed
- Lathe: 210 mm chuck, 63.5 mm bar, 4000 rpm (the published figures of a Haas ST-20). No tailstock, no steady rest, no live tools.
- Tools: an assumed set of 80, 55 and 35 degree inserts, boring bars from 3 to 25 mm reaching 6 diameters, blades from 0.8 to 3 mm wide (at most 18 mm deep into a face), drills to 8 diameters deep. Change them in `turn_tools.py` or give `tools` in the job.
- Cutting speeds, feeds and thread passes: the low end of the charts listed below.
- At least 1 mm of plain outside, and 15 % of the stick-out, must be left to hold the second chucking. This is our own rule, not a published one.
- Not simulated: clamping force, vibration, bending of thin walls and slender bars, tool wear, chips, heat. Some plans use more tools than a turret of 12 holds, and say so.

Inside threads too small for a threading bar are left to a tap, by hand, and the answer says so. Only 60 degree threads are cut; pipe threads are refused.

## Sources
All read on 2 January 2027.

| For | Source |
|---|---|
| Program words (G7, G33, G96) | LinuxCNC G-code manual |
| FANUC-style words (G50, G32, G99) | Haas SL-10 programming workbook, University of Florida |
| Speeds, feeds, depths, turning | Mitsubishi Materials C010B, 7 degree positive inserts |
| Brass, plastic; bronze; part-off | University of Pennsylvania; University of Florida |
| Overhang of boring bars | Sandvik Coromant: steel 4 diameters for turning and 3 for grooving and threading, carbide 6 and 5 |
| Passes of a thread | Kyocera threading catalogue |
| Roughness from feed and corner (h = f²/8R) | Sumitomo |
| How far a bar may stand out | CADEM, CNC lathe work holding |
| The machine | Haas ST-20 data sheet |

LinuxCNC's centre words for arcs in diameter mode could not be confirmed, so arcs are written with a radius.

Run it: `phlasma cad turn job.json`, job `{"step": "part.step", "material": "6061_T6", "threads": [{"thread": "M20x1.5", "outside": true, "at": [x, y, z], "length_mm": null}]}`.
