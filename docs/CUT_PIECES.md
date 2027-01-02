# `phlasma garment cut_pieces`

Turns a sewing job (net pieces and seams, the same file `garment drape` takes) into real cut pieces. Simulation only, nothing is cut.

```
python -m phlasma --out DIR garment cut_pieces job.json
python -m phlasma --out DIR cad laser_p3 DIR/laser_job.json     # nest on xTool P3 sheets and measure the written files
```

| Output | What |
|---|---|
| `cut_pieces.dxf` | mm, true scale. `CUT` and `SCORE` are for the laser; `GUIDE_*` (sewing line, grain, clips, names) are not |
| `lining_pieces.dxf` | the lining, in cloth; never in the leather file |
| `cut_pieces.json` | pieces, seams, notch positions, allowances, checks, what was done about pieces longer than the bed |
| `marks.json` | every hole and notch by seam and side, in DXF coordinates, for an independent check |
| `net_job.json` | the net job after any seam move: drape and check this one |
| `laser_job.json` | input for `cad laser_p3`, always `test_only` |

**How it works**

- Allowance by seam type (`ALLOWANCE`); both sides of a seam get the same. An edge with no seam and no finish rule is an error, never a silent zero.
- Seams over 25 mm get V notches at matching distances on both pieces, unevenly spaced so a piece can't go on backwards. A mark near a corner moves on both sides together.
- Seam and piece numbers are scored inside allowances only, because leather is cut right side up.
- Front edge and hem facings, and second layers of collars, flaps and straps, are made as mirrored pieces.
- Turn of cloth: the layer that shows when a collar or lapel is turned down gets pi x thickness more length across the fold (both layers keep their length at their own middle), plus one thickness along its finished edge. Real leather compresses inside a fold, so this is an upper bound.
- Stitch holes: 1 mm holes about 4 mm apart, the same number at the same fractions on both sides of a seam, at least 3 mm from any cut edge and from each other (at a corner the later hole is left out). An applied piece (pocket, welt, tab) gives its holes and its outline to the piece below, carried over through the job's 3D start state.
- Lining (on request): shell less facings, half an inch longer at the hem, underarm raised half an inch, centre-back pleat, mirrored, joined to the facings and the upper collar. Seam lengths are checked after the lift.
- Zips drawn as pieces are listed as bought parts, not cut. Their openings are not cut either.
- A piece longer than the bed: `move_seam` moves a seam that is already there, tapered, by the least that fits. The cut-off strip goes to the neighbour, so total area and seam lengths stay the same. The pass-through alternative (P3 conveyor feeder) is worked out beside it: hide length, wasted ends, length error.
- Refused: a seam whose edges run the same way round both pieces, because one of them is then drawn as its own mirror image.

`read_back` measures the allowances and notches again in the written DXF with separate code. Options are listed at the top of `phlasma/garment/cutready.py`.

**Sources**

| Number | Source | Date |
|---|---|---|
| 1 cm seams, 3 cm hem | Lekala 4973 leather jacket instructions | undated, read 1 Jan 2027 |
| 3/8 in seam at a jacket front | Finished Seams, cropped faux-leather jacket | 4 Feb 2025 |
| 3/8 in (1 cm) seams, grain along the backbone | University of Nebraska EC77-498 | 1977 |
| Lining: 1/2 in hem fold, 1/2 in raised armhole, 3/4 to 1 in pleat each side | Classic Cool Sewing, part 3 | 31 Mar 2025 |
| Lining: 1/2 in raised armhole, 1 in pleat | Seamwork, A lesson in lining | 31 Aug 2016 |
| 1 mm holes in about 2 mm leather | Trotec, leather business card holder | page (c) 2026 |
| Denser stitching means larger perforation in leather | Groz-Beckert, Processing of leather | Jan 2023 |
| Strongest machine seam in garment leather at 5 stitches/cm | Phebe Aaron and Chandrasekaran, abstract only | 2014 |
| P3 bed, conveyor feeder | xTool support articles 2553, 2603 | 21 Dec 2026, 26 Dec 2025 |

**Assumed, no source found:** 4 mm pitch (a 1 mm burnt hole every 2 mm would take away half the leather), 3 mm edge distance, 10 mm inside a collar edge, 20 mm turned vent, notch sizes, facing widths. Leather-specific turn-of-cloth figures: none found, hence the formula.

**Not covered:** extra length of an upper collar round the neck (about 1 %, left to the leather's stretch), width ease in the lining, zip openings, hide flaws, shrinking at the burnt edge. A moved seam is not draped again automatically.
