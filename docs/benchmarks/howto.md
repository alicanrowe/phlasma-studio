# howto on parts from three blind request sets

Simulation only. Nothing here was cut, milled, bent or printed.

`howto` takes a finished part and answers how to make it: a cutting file for a laser, a cutting file with bend lines, programs for a 3-axis mill, a mesh for a printer, or a refusal that names the
spot. It does not change the part.

Round parts go to a 2-axis lathe since 2 January 2027, measured on its own parts in [turn](turn.md). The counts below are from before that and have no lathe in them.

## The fair count: 30 of 38
The 38 parts that came out of blind request set 5 ([request](request.md)), on code frozen (commit 016b697) before the first of them was tried. One more part of that set could not be rebuilt from its saved readings and is not
counted. No fix had seen these parts.

| Answer | Parts |
|---|---|
| Laser | 5 |
| Laser, then bend | 2 |
| 3-axis mill | 15 |
| Print | 8 |
| **With a usable file** | **30** |
| Refused | 8 |

In a sheet the laser vendor does not list: 3 (s5_n24, s5_n28, s5_n35).

Refused: s5_n01 (a program was tried and failed its own simulated cut, 1463 s); s5_n08 (a program was tried and failed its own simulated cut, 2635 s); s5_n14 (not finished in the time allowed, 2700 s); s5_n15 (no straight cutter gets at it, 9 s); s5_n18 (not finished in the time allowed, 2700 s); s5_n25 (a program was tried and failed its own simulated cut, 443 s); s5_n26 (a program was tried and failed its own simulated cut, 1895 s); s5_n45 (no straight cutter gets at it, 10 s).

30 of 38 is 79 %, with a 95 % interval of 64 to 89 % (Wilson). Of the 8 refused, 2 have sharp inside corners that no round cutter makes, 4 are programs that were tried and failed their own simulated cut, and 2 were not finished in
45 minutes. The last 6 are limits of this planner, not proof that the parts cannot be milled. The time limit was 45 minutes instead of the verb's default 15; 29 of the 30 were done within 15.

One of the 8 (s5_n01) was run twice: the first run was killed when the test machine ran out of memory. The second, on the same frozen code, is the one counted.

Afterwards the planner got a ball pass beside inside rounds and a cut through raw block that stands past the part's end. With these, s5_n25 and s5_n26 mill too. They are not added to the count.

## The parts it was developed on
All 79 parts that passed their own checks in sets 2 (with its retry) and 4. The first pass, before any fix, gave a usable file for 62. The fixes came from its failures, so the second number is not a blind result.

| Answer | Parts |
|---|---|
| Laser | 17 |
| Laser, then bend | 7 |
| 3-axis mill | 32 |
| Print | 16 |
| **With a usable file** | **72** |
| Refused | 7 |

In a sheet the laser vendor does not list: 18 (s2_g01, s2_g02, s2_g06, s2_g11, s2_g22, s2_g23, s2_g24, s2_g29, s2_g33, s2_g34, s2r_g16, s2r_g36, s4_m07, s4_m20, s4_m24, s4_m28, s4_m35, s4_m43).

Refused: s2_g13 (not finished in the time allowed, 2700 s); s2_g14 (a program was tried and failed its own simulated cut, 1640 s); s2_g26 (a program was tried and failed its own simulated cut, 2621 s); s2_g40 (not finished in the time allowed, 2700 s); s4_m05 (not finished in the time allowed, 2700 s); s4_m13 (not finished in the time allowed, 2700 s); s4_m25 (no straight cutter gets at it, 45 s).

Two of these (s2_g05, s4_m13) were killed once when the test machine ran out of memory, and were run again on the same code. s4_m13 alone took over 7 GB.

## How it is run
The requests were written by agents that had not seen the tool; they say what the part is for and how big it is, and some name a process. Run it with `python tools/howto_exam.py PARTS OUT`, then `--table OUT`. Up to five planners shared
four processor cores, so the times are upper ends.

## What counts as a usable file
- **laser, bend**: every hole, wall and bend passes the vendor's published rules, and the outline is the part's own. Ordering needs the vendor's own review. Where the vendor does not list the sheet thickness, the answer says so and names the
  next one it does; those files count, and are listed above.
- **cnc3**: the posted program, read back from disk and replayed against a block, leaves at most 0.05 mm and cuts at most 0.02 mm too deep on every side, with no collision of cutter, shank or holder. Cutters,
  holder, spindle and speeds are assumed; clamps are not modelled.
- **print**: the mesh is closed. Supports, orientation and the strength between layers are not checked here.
