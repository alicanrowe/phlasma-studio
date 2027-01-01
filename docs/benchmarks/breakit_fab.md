# breakit, lane `fab`: the files a shop cuts from

Simulation only, nothing built. Cases: `tests/breakit/cases_fab.py` (127). Each case that judges a file re-reads the WRITTEN file with its own reader (ezdxf + shapely), never the object in memory.
Run: `PYTHONPATH=. python3 -m tests.breakit.harness fab`. Needs build123d 0.13 or 0.14 (see "Environment").

## Scores

| Set | Cases (bad / good) | False passes before, after | False alarms before, after | Crashes before, after |
|---|---|---|---|---|
| dev | 52 (41 / 11) | 40, 2 | 1, 0 | 0, 0 |
| held-out 1, written and frozen before any fix | 56 (43 / 13) | 38, 3 | 4, 0 | 2, 0 |
| held-out 2 (`p2-`), written after the fixes, "before" scored on the unfixed code c39c26e | 19 (10 / 9) | 4, 0 | 1, 0 | 0, 0 |

How much to trust this: the cases were written after reading the modules, by the same author as the fixes, so held-out 1 is not blind. Many bad cases were picked because the code looked wrong, so 78 of 84 is not a failure rate of
ordinary jobs. Held-out 2 was the only set where new failures could surprise: the first run after the fixes had one, a regression made by the fix itself (K = 4 on an
unfolded STEP had been caught by accident by the old 3 % volume check). It was fixed after being seen, so the 0 in that row is not a blind score; the blind score was 1.
Correction: `sm-self-collision` was frozen with flange lengths that do not actually collide. They were changed to ones that do; the unfixed code passes the corrected part too, so the frozen row stands.

Still open (`tests/breakit/open.json`): three `cam.py` cases (owned elsewhere). Closed afterwards and no longer held out: `dr-41-parts` (every part is drawn) and `sh-local-crumple` (listed as not checked, not detected), see [false_passes.md](false_passes.md).

## Nesting against published instances

ESICUP datasets, commit 154a8f0, CC0 1.0, `tools/esicup_nest.py` (downloads nothing into the repo). Best known: Gardeyn and Wauters, arXiv 2509.13329, Table 3.

| Instance | Pieces placed | Overlap, off strip | cut_nest density | Best known |
|---|---|---|---|---|
| shapes1 | 43 of 43 | none | 46.40 % | 76.73 % |
| swim | 48 of 48 | none | 46.58 % | 79.83 % |
| trousers | 64 of 64 | none | 76.16 % | 92.62 % |
| shirts | 99 of 99 | none | 80.60 % | 90.92 % |

The nests are valid and wasteful: candidate positions come from bounding boxes, so curved parts do not interlock. Nothing was tuned for these. Not run: shapes0 (allows no rotation, which cut_nest cannot state) and the other instances in the set.

## What was wrong and is fixed

- `lasercut.py`: nest.dxf declared metres (1000 x too big). The DXF reader ignored inches, polyline bulges, splines and blocks, lost every polyline cutout, kept only the largest of several parts, and cut one flange of PHLASMA's own flat pattern because
  bend lines split it. Holes and notches narrower than the kerf vanished. Misspelt grain, unknown keys, fractional quantities, empty jobs, features off the part: all ran.
- `export.py`: centimetre and metre models were written as if in mm; plates of different thickness or material shared a sheet; holes under the kerf vanished; margin 0 put the path off the sheet; the cut list measured tilted sticks along the room's axes and left out parts with no material.
- `sheetmetal.py`: no self-collision check; misspelt `dir` or `hem`, negative angles and K = 4 ran; hole-to-bend used the first bend's radius for every bend, hole-to-edge the widest flange; no temper-specific radius; the SVG was the mirror image of the DXF; the DXF did not say which way to bend.
- `unfold.py`: a 3 % volume allowance hid lost tabs, holes in bends, countersinks, pockets and overlapping flanges; a flange split by a slot lost half. Bend faces are now unrolled as they are and the faces must account for the solid to 0.005 % + 0.1 mm3 (plus a stated allowance for holes drilled through bends).
- `buildable.py`: no size limits; units ignored; open, doubled and crossing contours, second parts and STEP/DXF mismatches passed; unknown material was a warning; curved slots measured by their bounding box; a file listed twice kept only the last verdict.
- `drawing.py`: DXF declared metres and hid its scale; split-wall and radial holes missing from the hole table; a tolerance for holes that do not exist was dropped; one callout could state one diameter for two.
- `flat_guide.py`, `jewelry.py`, `laminate.py`: a slot narrower than the blade passed; a stone bigger than asked was offered; a laminate without plies had a mass.

Stricter now, by design: a DXF that declares metres is refused (ezdxf writes metres when no unit is set; two test fixtures did this and now say mm), a material without a stock list is not ready, 6061-T6 and similar tempers need the FAA radius.

## Sources

- SendCutSend, "What are your material size limits?", https://sendcutsend.com/faq/what-are-your-material-size-limits/ (read 1 Jan 2027): largest, instant-quote and smallest part, billet limits.
- FAA AC 43.13-1B (9/8/98), Table 4-6, page 4-14: bend radii for aluminum tempers.
- Firgelli bend allowance worked example (54.178318 mm blank) and Fictiv sheet metal specifications (2.5 t + r, K range). URLs are in the case file.
- Could not be opened (403 or reset), so not used: The Fabricator, Xometry, Aircraft Spruce. No radius table for steel or stainless was found in an openable source: those still get r >= t only.

## Environment

`pyproject.toml` does not pin build123d. Version 0.15.0 no longer ships `OCP`, and `unfold`, `drawing`, `nx` and plate solids in `part.py` (`build` of finger_box) then fail with `No module named 'OCP'`. Everything here was run with 0.14.0. On 0.15 this lane skips, so CI will not guard it until the version is pinned (0.13 or 0.14) or the imports are ported.

## Not done

Nest density, `nails.py`, `sdf.py` and `surface.py` beyond their existing tests, `cam.py` travel, clamps and holder, common-line cutting (shared edges are reported as a branching contour), steel bend radii, G-code run on a second simulator.
