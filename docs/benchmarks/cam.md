# `cam`: 2.5D milling CAM benchmark

**Simulation only, nothing cut; check on your machine's controller before running.**

`phlasma/cad/cam.py` (verb `cam`) turns a part's 2D regions (shapely polygons, a build123d planar face or a DXF) into G-code, then replays that
G-code with its own parser on a distance-field dexel model of the stock. The judge is `tests/test_cam.py`: deterministic, no LLM, about 30 s CPU
on one core (pytest, 17 Dec 2026, this VM).

## What it does

| Piece | How |
|---|---|
| Profile | offset by the tool radius (shapely/GEOS), climb direction (CW outside, CCW inside), tangent quarter-arc lead in/out on the free side, depth steps, tabs on the longest straight edges |
| Pocket, offset | contour-parallel rings at r + k * stepover, inside out, helical entry, straight links only where they stay inside the centre-feasible region |
| Pocket, adaptive | own algorithm: at each 0.48 mm step the heading is searched from "into the cleared side" to "into the material"; the engagement on the cutter's front half is measured on the dexel model and the heading is set by bisection just below (limit - 5 deg). Material stays on the right (climb with M3). Restarts start in cleared air next to the material left. Helical entry per level. Leaves stock for a finish pass |
| Drilling | G81, or G83 with Q pecks; the parser expands both |
| Feeds, speeds | rpm = 1000 vc / (pi D); feed = rpm * z * fz, fz raised by the radial chip-thinning factor D / (2 sqrt(D ae - ae^2)) below 50 % step-over (capped at 4x) |
| G-code | G21 G17 G90 G94; G0/G1/G2/G3 with I J incremental from the arc start; helical Z on arcs; `(tag ...)` comments name each operation |
| Arcs | the offset polylines are fitted into lines and arcs: every vertex within 0.01 mm of the circle, every chord's sagitta within 0.01 mm, one turning direction, at most 25 deg per vertex |
| Simulator | one signed clearance field per cut level, S(x) = min over tool centres of (abs(x - c) - r), swept as exact capsules; material at (x, z) exists where the stock's signed distance and every field at or below z are positive. Sub-pixel boundaries by bilinear sampling. Per move: engagement (front half, sample intervals split at the zero crossing), Kienzle mean and peak tangential force, rapids into material |
| Cycle time | three numbers: length / feed; trapezoid from rest to rest per move; a planner with corner speed v^2 = a * jd * s / (1 - s), s = sin(theta / 2) (the junction-deviation formula GRBL uses for `$11`), with forward and backward acceleration passes |

## Results (17 Dec 2026)

| # | Target | PHLASMA | Error | Source |
|---|---|---|---|---|
| 1 | Pocket 40 x 20 R4, 4 mm deep (6 mm cutter): no stock left inside, no gouge outside, pixels within 0.2 mm (2 px) of the wall not judged | adaptive + finish: 0 px left, 0 px gouge; offset: 0 / 0; a deliberate 1.5 mm move into the wall is caught (gouge > 0); dropping the finish pass is caught (stock left > 0) | n/a | this repo's simulator, 0.1 mm pixels |
| 2a | Adaptive: max engagement <= 70 deg + 1 deg | 64.91 deg (target 65) over 1699 moves | under by 5.1 deg | own measurement |
| 2b | Offset pocket, 2.4 mm step-over: straight-wall engagement acos(1 - 2 ae / D) = 78.46 deg; corner spike | straight 78.40 deg, corners 168.2 deg, innermost ring 180 deg (a slot) | -0.06 deg | geometry |
| 3a | 12.7 % step-over: 41.8 deg tool engagement, feed per tooth 1.5x chip thickness | 41.75 deg, 1.502x | -0.05 deg, +0.1 % | Harvey Performance Co., *HEM Guidebook*, ch. 4 "How to Combat Chip Thinning", Figs 1-2 (c) 2017, https://www.basstool.com/pdf/promos/HEM_Guidebook.pdf |
| 3b | 1/2 in cutter, 0.100 in width, target 0.0028 in -> 0.0035 in per tooth | 0.00350 in | 0.0 % | Tormach, "Chip Thinning and Why You Should Cut More Aggressively" (B. Warfield), (c) 2024, https://tormach.com/articles/chip-thinning-cut-aggressively |
| 4a | 6061 (hardenable wrought Al): kc1.1 = 800 N/mm^2, mc = 0.25 -> kc at h = 0.05 mm = 1691.79 N/mm^2, one edge at b = 6 mm: Fc = 507.54 N | 1691.79, 507.54 | 0.0 % | ISCAR "Material groups" (DIN/ISO 513, VDI 3323), group 22, PDF created 2021-04-08, https://www.iscar.com/lms/wp-content/uploads/2021/04/Materials-group.pdf |
| 4b | Mean tangential force, 3 flutes, fz 0.05, ap 6, from the simulator's dexel engagement vs the closed-form integral of kc1.1 b (fz cos a)^(1-mc) | slot 526.50 vs 526.52 N; ae 1.5: 140.70 vs 140.71 N; ae 0.6: 62.48 vs 62.49 N | -0.003, -0.005, -0.014 % (gate 1 %) | same constants |
| 5 | Bracket G-code parses back; every arc abs(r_start - r_end) < 1e-3 mm | 1970 lines, 45 arcs, 0 parse errors, max mismatch 4e-15 mm; writer -> parser round trip of every endpoint < 1e-4 mm | n/a | own parser |
| 6 | Cycle time: one 100 mm move at 3000 mm/min, a = 500 mm/s^2: L/v + v/a = 2.100 s; 1 mm: 2 sqrt(L/a) = 0.0894 s; four collinear pieces = one move | 2.100 s, 0.0894 s, equal | < 1e-6 s | kinematics |
| 6b | Bracket: length / feed vs planner vs stop at every move (a 500 mm/s^2, rapid 5000 mm/min, jd 0.01 mm: assumed) | 104.2 s / 122.9 s / 204.4 s | planner +18 % over length / feed | assumed machine |

The 6061 force check compares two routes through the same published constants (table + Kienzle law). I found no published worked example
that gives a final milling force for 6061 with its kc1.1 and mc, so there is no third-party force number to match. Tables disagree:
SUHNER's sheet gives 600 N/mm^2 for wrought aluminium below 450 MPa (also mc 0.25), 25 % under ISCAR's 800. Measured forces run higher
than table values as the tool wears.

## Bracket (generic, 80 x 50 x 6 mm, 6061)

R4 outline, 40 x 20 R4 pocket 4 mm deep, four 5.5 mm holes. T2 5.5 mm drill G83 Q1.5 to Z-6.8; T1 6 mm 3-flute: adaptive (limit 70 deg,
0.2 mm stock), finish pass, outside profile in three 2.1 mm steps to Z-6.3 with four 4 mm tabs 1.5 mm high. **The tool data (vc 250 m/min,
fz 0.04 mm, drill vc 80 m/min, fn 0.10 mm) and the machine data are assumed demo inputs, not recommendations: take them from your tool
maker's chart and your machine.** Simulated: 0 gouge, 0 stock left, no rapid into material.

| Pass | Max engagement | Max mean Fc | Max peak Fc (3 edges) |
|---|---|---|---|
| adaptive | 64.9 deg | 122 N | 308 N |
| finish (0.2 mm wall, chip-thinned feed 4433 mm/min) | 49.1 deg (corners) | 115 N | 500 N |
| outside profile (slot, 2.1 mm steps) | 180 deg | 158 N | 535 N |
| helical entry (excluded from the engagement limit) | 180 deg | 14 N | 65 N |

The finish pass shows a trap: its feed is raised 2.67x for a 0.2 mm wall, but in the pocket corners the engagement rises to 49 deg, so the
real chip there is about 2x the target. Fusion and other CAM packages slow down in corners for this; this module only reports it.

Full program: [`cam_bracket_sample.nc`](cam_bracket_sample.nc). Excerpt:

```gcode
(phlasma cam: demo_bracket)
(simulation only, nothing cut; check on your machine's controller before running)
(T2 D=5.5 Z=2 kind=drill)
(T1 D=6 Z=3 kind=endmill)
G21 G17 G90 G94
G40 G49 G80
G0 Z5
T2 M6
S4630 M3
(tag drill)
G98 G83 X-30 Y-15 Z-6.8 R1 Q1.5 F463
X30 Y-15
X-30 Y15
X30 Y15
G80
T1 M6
S13263 M3
...
(tag finish)
G3 X0 Y7 I-3 J0 F4433.1
G1 X-15.9264 F4433.1
G3 X-17 Y5.9264 I-0.0605 J-1.0131 F4433.1
...
(tag profile)
G3 X0 Y-28 I-3 J0 F1591.5
G1 X-13 F1591.5
(tag tab)
Z-4.5 F477.5
X-23 F1591.5
Z-6.3 F477.5
...
M5
M30
```

Run it: `PYTHONPATH=. python -m phlasma --out out cad cam job.json` with `{"demo": true}`, or a job with `part`, `pocket`, `holes`, `tools`
and `ops` (see `demo_job()` in `cam.py`).

## Modern practice behind it (read 17 Dec 2026)

- Engagement-controlled clearing is the idea behind FreeCAD CAM Adaptive (Kresimir Tusek, 2018, LGPL-2.1-or-later, https://wiki.freecad.org/CAM_Adaptive;
  `src/Mod/CAM/libarea/Adaptive.hpp`). Nothing is copied; the search here is written from the description of the goal, on this module's own
  dexel model. The wiki still lists open bugs and an unmerged fix.
- Clipper2 (Angus Johnson, Boost 1.0) is the offsetting library most CAM tools use; the latest release on GitHub that I checked was 1.3.0
  (28 Nov 2023). It is not used: shapely/GEOS (already a core dependency) does the offsets. pyclipper is not installed here.
- OpenCAMLib (LGPL-2.1) is not used, not even as an option.
- Chip thinning: Harvey's guidebook and Tormach's article use the same relation; chip-thinning feed must be capped or corner-aware (see the
  finish pass above).

## Missing compared with Fusion 360 CAM / NX CAM

Rest machining and stock-from-previous-op; corner feed slowdown; smoothing of the adaptive path into arcs (it is 0.48 mm G1 steps);
trochoidal slots; ramps along the contour (profiles plunge at the lead-in at 30 % feed); islands in adaptive tested only by construction;
3D (ball/bull nose, surfaces, rest of 3-axis); tool holder and fixture collision; tool deflection and chatter (stability lobes); per-axis
acceleration and look-ahead from a real controller; post-processors for named controllers; drill points (modelled flat); helix-entry
engagement is reported but not limited.
