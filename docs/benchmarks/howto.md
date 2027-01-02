# howto on parts from two blind request sets

Simulation only. Nothing here was cut, milled, bent or printed.

`howto` takes a finished part and answers how to make it: a cutting file for a laser, a cutting file with bend lines, programs for a 3-axis mill, a mesh for a printer, or a refusal that names the
spot. It does not change the part.

## The parts
All 79 parts that passed their own checks in the blind request sets 2 (with its retry) and 4 ([request](request.md)). The requests were written by agents that had not seen the tool; they say what the
part is for and how big it is, and some name a process. The parts were not made for this test, and no cutting rule was changed for one of them. The work on speed was done on some of these parts, and the time limit
was 45 minutes instead of the verb's default 15, so the times below are not blind.

Run it with `python tools/howto_exam.py PARTS OUT`, then `--table OUT`.

RESULTS

## What counts as a usable file
- **laser, bend**: every hole, wall and bend passes the vendor's published rules, and the outline is the part's own. Ordering needs the vendor's own review.
- **cnc3**: the posted program, read back from disk and replayed against a block, leaves at most 0.05 mm and cuts at most 0.02 mm too deep on every side, with no collision of cutter, shank or holder. Cutters,
  holder, spindle and speeds are assumed; clamps are not modelled.
- **print**: the mesh is closed. Supports, orientation and the strength between layers are not checked here.
