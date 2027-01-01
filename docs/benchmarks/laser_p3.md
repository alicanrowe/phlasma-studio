# `laser_p3`: cut files for the xTool P3

**Simulation only. Nothing has been cut and no file has been opened in xTool Studio. Cut the coupon on an offcut first.**

`phlasma/cad/laser_p3.py` turns parts into kerf-compensated, ordered, true-scale SVG and DXF sheets, then reads both files back with its own
text readers, sweeps the kerf along the paths and compares the freed pieces with the designed parts. Drawings come in through
`laser_import.py`, parts are nested by `laser_nest.py`. Tests: `tests/test_laser_p3.py` (57) and `tests/test_laser_p3_files.py` (81), about 36 s
together on one core (1 Jan 2027, this VM). Example jobs: `examples/cad/laser_p3/` (`box`, `strap`, `coupon`, `coupon_leather`).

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
| `order` | cut colour that isn't the one of its depth; outlines first; hole last; hole in the outline layer; score last; "holes before outlines" with a part nested in scrap |
| `no_thin_webs` | 1 mm from hole to edge, between notches, tongue, between holes; 0.8 mm of skeleton |
| `tabs_hold` | bridge cut through; bridge 0.3 instead of 0.6 mm; no bridges |
| `arcs_kept`, `marks_in_place`, `layers_known`, `no_stray_pieces` | chords; score moved or relabelled; unknown colour, text; extra square |
| `grain_respected`, `all_parts_placed` | part turned across the grain; part too long for the sheet |

## Real drawings in (1 Jan 2027)

Every flat DXF and SVG in `examples/mech/stinger_r14`, plus private project files that are not copied here.

| Files | Result |
|---|---|
| stinger `scs`, 31 DXF | 28 pass all checks at 1 mm stock. `base_plate` (520 x 848 mm) is refused as bigger than the bed. `stone_pan` is refused until its `bend` layer is given a meaning, then passes. `tower_upright` imports and **fails**: next to its 3.5 mm corner arc at (73.0, 249.2) the drawing leaves a sliver of slot narrower than the kerf |
| stinger `jigs` (6 SVG) and `laser` (2 SVG, 10 parts) | pass |
| stinger `drawings`, 15 SVG | refused: no real size in the file (they are drawing sheets in pixels) |
| laser-boxes sheets, 3 DXF in inches and the same 3 as SVG (30, 24 and 84 parts) | pass; the SVGs need their two colours explained, and `kerf_in_file_mm` takes off the kerf they already hold |
| jacket patterns, 8 DXF and 8 SVG | refused. First for unexplained layers; with those given, because outlines cross themselves (7 patterns) or have no area (1). These are faults in the drawings |
| a leather pattern marked DO_NOT_CUT, test input only | refused because of the note; with `test_only` it imports, and every output says it must not be cut |

The importer refuses, with the place in mm: no unit, unit against the job, unexplained layers or colours, hidden layers, text and other things that aren't lines, open outlines (with the size of the gap), branches, crossings,
tilted or 3D entities, missing blocks, clipped SVG objects. It drops and counts exact duplicates and empty lines. It joins ends within 0.01 mm; `join_gap_mm` allows up to 0.5.
Colours are never guessed: blue means "inside cuts" in one project and "stitch marks" in another.

Fixed on the way: entities mirrored by extrusion (0,0,-1) came in on the wrong side; blocks and old-style POLYLINE were skipped; unitless files were taken as mm; a file with several parts gave an unclear error.

## Foreign renderers

Chromium (headless screenshot, 0.066 mm per pixel) drew the five full sheets made from the boxes and the stinger plates. No designed line was further than 0.07 mm from ink and no ink further than 0.10 mm from a
designed line; the stroke is 0.1 mm wide. ezdxf's audit found 0 errors and 0 repairs in each DXF. xTool Studio itself is still untested.

## Nest: before and after

Same parts, 914.4 x 457.2 mm sheets, 6.35 mm margin, 2.54 mm gap, grain fixed.

| Parts | `cut_nest` greedy | `laser_nest` | Time |
|---|---|---|---|
| Tusk box, 30 | 2 sheets, 38.6 % | 1 sheet, 77.2 % | 4 s |
| Lap box, 24 | 2 sheets, 39.2 % | 1 sheet, 78.5 % | 3 s |
| Course box, 84 | 2 sheets, 39.3 % | 1 sheet, 78.6 % | 6 s |
| All three, 138 | 4 sheets, 58.6 % | 3 sheets, 78.1 % | 16 s |

Not an optimum. The work is a fixed amount, never a time limit, so the same job always gives the same sheet. The greedy result stays a candidate, so it is never worse per sheet. Sheets with thousands of holes are slower: 15 leather pieces
with 4051 holes took 135 s in all.

## Small parts, slats and scrap

- xTool gives no slat spacing. The P3 FAQ only says 17 slats come with it and can be moved. Measure it and set `slats.pitch_mm`.
- A part with a side under two pitches may rest on one slat or none. With a pitch given it gets 2 tabs of 1 mm, and `small_parts_held` fails for any that has none. The 1 mm is xTool's figure for thick, heavy material; the 2 is a project choice.
  Without a pitch the cut sheet says the spacing was not checked.
- Strips of scrap between two cuts, and now between a cut and the sheet edge, must be at least `min_skeleton_mm` wide after the kerf.
- A tabbed part lying in another part's hole is held only by that hole's slug, which comes loose itself.

## Fuzzing the written files

Six jobs, 1,628 edited files: each path moved by 0.05, 0.3 and 2 mm, dropped, doubled, opened by 0.3 and 1 mm, resized by 1 %, given every other colour, moved first or last; whole sheets mirrored, rescaled by 72/96 and by 0.1 %, reversed.
What passes is harmless: a symmetric path or part mirrored onto itself, and outlines swapped within their own layer.

Found and fixed: a hole in a cut colour the cut sheet doesn't list; a DXF path whose colour disagrees with its layer; hidden, paper-space or mirrored DXF entities; doubled score lines; SVG `style`, `display` or `class` on a path; a false scale
alarm on sharp tips.

## Limits

- Edge tolerance 0.02 mm, minimum web in a part (half the thickness) and minimum skeleton (1 mm) are project limits the user can set. No source found for them.
- The kerf is a constant slot. Taper, charring, flare-ups, warped stock, wood movement and parts tipping on the slats are not modelled.
- The time estimate has no acceleration, so it is a lower bound. Without a cut speed it only gives lengths and a table.
- The nest turns parts in steps of 90 degrees only. Scrap tongues inside a notch of one part are not checked for width.
- Splines, ellipses and Beziers become chords within 0.002 mm. SVG styles are read from attributes and plain tag, class and id rules only.
- Sharp tips count as thin material, so a pointed part can fail `no_thin_webs` until `min_web_mm` is lowered.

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
