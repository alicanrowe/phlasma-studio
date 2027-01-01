# `laser_p3`: cut files for the xTool P3

**Simulation only. Nothing has been cut and no file has been opened in xTool Studio. Cut the coupon on an offcut first.**

`phlasma/cad/laser_p3.py` turns parts into kerf-compensated, ordered, true-scale SVG and DXF sheets, then reads both files back with its own
text readers, sweeps the kerf along the paths and compares the freed pieces with the designed parts. Tests: `tests/test_laser_p3.py`, 57 tests, 8 s
on one core (1 Jan 2027, this VM). Example jobs: `examples/cad/laser_p3/` (`box`, `strap`, `coupon`, `coupon_leather`).

## What the maker says (pages opened 1 Jan 2027)

| Question | Answer | Source |
|---|---|---|
| Cut area | 915 x 458 mm (36.02 x 18.03 in), so the project note holds | P3 FAQ |
| Software | xTool Studio on a PC only; LightBurn and the mobile XCS are not supported | P3 FAQ |
| G-code | No page found that documents sending G-code to a P3, so none is written | P3 FAQ, release notes |
| Imports | SVG and DXF as vectors. SVG text is not read; convert it to paths | Import failures |
| Project files | `.xs` (from 1.7.30) and the older `.xcs`. No format specification found, so neither is written | Import failures, release notes |
| Layers | Made from the **stroke colour**. They don't carry cut, score or engrave: each colour is clicked and set by hand. With "By layer" on they run top to bottom. Nothing found on DXF layer names | Layer list; By layer |
| SVG size | An import DPI setting decides the size on the canvas; the default is not stated, and no page says whether mm units in the file win over it | Import and parse vectors |
| DXF size | Units in the file are used when "Auto-detect units if possible" is on; otherwise the unit chosen in the settings | Import and parse vectors |
| Other scale trap | "Imported image too large for the canvas" can shrink the drawing | Software settings |
| Kerf | No kerf per material. Kerf Offset moves the beam by the value entered, "supposed to be 0.5 x diameter of the laser spot"; test it. M lens (standard) spot 0.2 mm, S 0.18, L 0.23 | Kerf offset; P3 FAQ |
| Speed | Vector 400 mm/s at most. Maximum wood 20 mm, clear acrylic 25 mm | P3 FAQ |
| Conveyor | Material 76.2 to 610 mm wide, 3 to 26 mm thick, up to 1524 mm long, 5 m with rails; about 1 mm of error per metre. Not supported here: sheets longer than the bed are refused | Conveyor FAQ |

### Settings

| Material | Setting for an 80 W P3 | Status |
|---|---|---|
| 3 mm acrylic | 22 mm/s, 70 %, 1 pass | A maker's record, Atomm. Filled in, marked "still test first" |
| 1/4 in hardwood | none found | Test first. Nearest record: 6 mm **MDF** at 14 mm/s, 95 %, 1 pass (Atomm wood page), not used by the code |
| 1.8 to 2.0 mm vegetable-tanned leather | none found | Test first |

Two Atomm records for solid walnut on a P3 (3.3 and 13 mm) give a Kerf Offset of 0.13 mm, which would be a kerf near 0.26 mm. Their speed and power are
hidden behind a login; the page shows placeholder values. They differ from the 0.2 mm assumed here (spot size) and from the 0.008 in (0.203 mm) in the
earlier laser-boxes script, which is another reason to cut the coupon.

The P3 FAQ lists PVC as a material; Atomm says never to put PVC in a CO2 machine because of the chlorine. The code refuses PVC and vinyl.

## Design choices

- **Order survives Studio.** Layers run ENGRAVE, SCORE, then cuts from the deepest nested contour outwards (CUT_D3, D2, D1, D0), one colour each. Nothing in a
  layer ever lies inside another contour of that layer, so the order stays safe even if Studio replans inside a layer.
- **Kerf is in the paths.** Kerf Offset in Studio must stay 0. The cut sheet says so.
- **Arcs.** The offset outline is matched against the source circles and written as real arcs, circles and DXF bulges.
- **Scale.** Width, height and viewBox are in mm. The cut sheet lists the W x H Studio must show, and what it shows after each common DPI mistake.
- **Lead-ins and tabs** are off unless asked for. Studio has its own versions of both; use one or the other.
- **Missing kerf** falls back to 0.2 mm and is flagged in the metrics and on the cut sheet.

## Results (replay of the written files, SVG and DXF)

| Job | Parts | Cut length | Worst outside dimension error | Checks |
|---|---|---|---|---|
| Finger-jointed box 180 x 110 x 70, 6.35 mm | 5 | 3044.9 mm | < 0.0001 mm | all pass |
| Leather strap 415 x 25 and keeper, 1.9 mm | 2 | 1182.6 mm | 0.002 mm | all pass |
| Coupon, 6.35 mm | 3 | 825.6 mm | < 0.0001 mm | all pass |
| Coupon, leather | 1 | 263.0 mm | < 0.0001 mm | all pass |
| Full sheet: 5 boxes and 12 discs, kerf 0.25 (not committed) | 37 | 15789.9 mm | < 0.0001 mm | all pass, 2.3 s |

These errors describe the geometry of the files, not wood. svgelements and ezdxf read the same size from the files to 0.01 mm.
The finger joints of the box parts mate with no overlap and half the clearance on each finger side on all three kinds of edge.

### Broken files the judge catches (each in SVG and DXF unless noted)

| Check | Broken on purpose |
|---|---|
| `true_scale` | SVG without units; 72/96, 96/72 and mm as 72 dpi; mm as inches; squashed viewBox; pixel file with the right numbers. DXF marked as inches or unitless |
| `size` | kerf 0, 0.1 or 0.3 in the file for a 0.2 beam (found edge errors 0.1, 0.05, 0.05); one hole 0.06 mm too small |
| `no_lost_features` | hole left out; hole and notch of 0.15 mm, narrower than the kerf |
| `no_uncut_connections` | outline left open; slot left open; outline missing |
| `parts_freed` | part hatched away; no cuts at all |
| `no_double_cuts` | outline twice; half an edge twice, drawn backwards |
| `on_the_bed` | sheet shifted so the kerf leaves it |
| `no_overlap`, `parts_intact` | one part moved into another; line through a part; lead-in on the finished side |
| `order` | outlines first; hole last; hole in the outline layer; score last; "holes before outlines" with a part nested in scrap |
| `no_thin_webs` | 1 mm from hole to edge, between notches, tongue, between holes; 0.8 mm of skeleton |
| `tabs_hold` | bridge cut through; bridge 0.3 instead of 0.6 mm; no bridges |
| `arcs_kept`, `marks_in_place`, `layers_known`, `no_stray_pieces` | chords; score moved or relabelled; unknown colour, text; extra square |
| `grain_respected`, `all_parts_placed` | part turned across the grain; part too long for the sheet |

## Limits

- Edge tolerance 0.02 mm, minimum web in a part (half the thickness) and minimum skeleton (1 mm) are project limits the user can set. No source found for them.
- The kerf is a constant slot. Taper, charring, flare-ups, warped stock, wood movement and parts tipping on the slats are not modelled.
- The time estimate has no acceleration, so it is a lower bound. Without a cut speed it only gives lengths and a table.
- The nest is the greedy one from `cut_nest`. Parts go into hole scrap one per hole, centred.
- The source DXF reader takes LINE, ARC, CIRCLE, LWPOLYLINE, SPLINE and ELLIPSE; the last two become chords.

## Sources

- xTool, "xTool P3 FAQ", 21 Dec 2026, https://support.xtool.com/article/2553
- xTool, "Import & Parse Vectors", 27 Feb 2026, https://support.xtool.com/article/2520
- xTool, "What should I do if I experience file import failures in Studio?", 19 Oct 2026, https://support.xtool.com/article/2805
- xTool, "xTool Studio Software Settings", 19 May 2026, https://support.xtool.com/article/3407
- xTool, "xTool Studio Desktop Overview" (DXF auto-close tolerance), https://support.xtool.com/article/2409
- xTool, "Layer and Object List", 20 May 2026, https://support.xtool.com/article/2532
- xTool, "How to Set Processing Order by Layer", 7 Jan 2025, https://support.xtool.com/article/1902
- xTool, "Kerf Offset Function Description", 12 Aug 2026, https://support.xtool.com/article/1425
- xTool, "How to Set Tab Generation", 4 Sep 2025, https://support.xtool.com/article/2431
- xTool, "xTool Studio & Creative Space Release Notes", 22 Dec 2026, https://support.xtool.com/article/1773
- xTool, "xTool P3 Automatic Conveyor Feeder FAQs", 26 Dec 2025, https://support.xtool.com/article/2603
- W3C, CSS Values and Units Level 3 (1 px = 1/96 in), https://www.w3.org/TR/css-values-3/
- Atomm, "Materials for xTool P Series", 10 Sep 2026, https://www.atomm.com/blog/2817-xtool-p-series-materials
- Atomm, laser wood page, https://www.atomm.com/c/laser-wood ; walnut records https://www.atomm.com/materials-lab/community/2713-solid-walnut-wood and .../2708-solid-walnut-wood
