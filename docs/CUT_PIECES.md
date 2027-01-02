# `phlasma garment cut_pieces`

Turns a sewing job (net pieces and seams, the same file `garment drape` takes) into real cut pieces. Simulation only, nothing is cut.

```
python -m phlasma --out DIR garment cut_pieces job.json
python -m phlasma --out DIR cad laser_p3 DIR/laser_job.json     # nest on xTool P3 sheets and measure the written files
```

| Output | What |
|---|---|
| `cut_pieces.dxf` | mm, true scale. `CUT`, `CUT_INNER` (zip windows, welt slots) and `SCORE` are for the laser; `GUIDE_*` (sewing line, grain, clips, names) are not |
| `lining_pieces.dxf` | the lining and the pocket bags, in cloth; never in the leather file |
| `cut_pieces.json` | pieces, seams, notch positions, allowances, checks, what was done about pieces longer than the bed |
| `marks.json` | every hole and notch by seam and side, hole pairs of sewn-on pieces, and where facings and bags lie on their piece, in DXF coordinates, for an independent check |
| `net_job.json` | the net job after any seam move: drape and check this one |
| `laser_job.json` | input for `cad laser_p3`, always `test_only` |

**How it works**

- Allowance by seam type (`ALLOWANCE`); both sides of a seam get the same. An edge with no seam and no finish rule is an error, never a silent zero.
- Seams over 25 mm get V notches at matching distances on both pieces, unevenly spaced so a piece can't go on backwards. A mark near a corner moves on both sides together.
- Seam and piece numbers are scored inside allowances only, because leather is cut right side up.
- Front edge and hem facings, and second layers of collars, flaps and straps, are made as mirrored pieces.
- Turn of cloth: the layer that shows when a collar or lapel is turned down gets pi x thickness more length across the fold (both layers keep their length at their own middle), plus one thickness along its finished edge. Real leather compresses inside a fold, so this is an upper bound.
- Stitch holes: 1 mm holes about 4 mm apart, the same number at the same fractions on both sides of a seam, at least 3 mm from any cut edge and from each other (at a corner the later hole is left out). An applied piece (pocket, welt, tab) gives its holes and its outline to the piece below, carried over through the job's 3D start state.
- Strap ends (`stitch.caught`): the edges of a sewn-on piece that lie along a seam (an epaulette's base on the armhole) get that seam's allowance and are sewn into it. Their holes are the seam's own holes at the seam's own spacing; the rest of the strap stays loose and needs its own fastening. `sewn_on_pieces_are_held` fails when fewer than 4 holes hold a piece.
- Lining (on request): shell less facings, half an inch longer at the hem, underarm raised half an inch, centre-back pleat, mirrored, joined to the facings and the upper collar. Seam lengths are checked after the lift.
- Zips drawn as pieces are bought parts, not cut. Each gets an open window (12 mm wide, rounded corners) in the piece that lies directly under it, with stitch holes all round through leather and zip tape. On a patch pocket the window is in the patch, which is the front of the pocket, and the piece below stays whole. On a shell piece the window gets a two-layer cloth bag, one layer sewn to each side of the tape. Sew patches and welts on before the bags, or their stitching closes the bag.
- Welt pocket (`welts`, on request): a strip sewn on a shell piece gets a 2 mm slot behind it, parallel to its lower stitching, one row of stitch holes above the slot for the bag's upper layer, and an upper edge that stays open for the hand. The bag's lower layer is caught in the strip's lower stitching. The bag hangs straight down to a level bottom and is made shallower until its cut edge is at least 2 mm clear of every facing and of the turned-in seam allowances; the distances are in `cut_pieces.json`. Order: the bag's upper layer, then the strip with the lower layer, then any bag that hangs behind it.
- Turned vent: the hem facing closes the vent's lowest part, the lining is sewn to the folded-in allowance from there up, 10 mm from the fold, and runs out to nothing at the top of the vent, where the centre-back seam of the lining ends at the same point as the shell's. `lining_closes_the_vent` fails if more than 12 mm of a vent edge is left unsewn.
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
| Vent lining: one side extends, one is cut away, both sewn to the turned vent, clipped at the top dot | Sew Create Live, jacket back vent with lining | 10 Mar 2021 |
| Zip: 1 1/8 in tape, 5.8 mm chain | Fabric Wholesale Direct, YKK #5 brass | undated, read 2 Jan 2027 |
| P3 bed, conveyor feeder | xTool support articles 2553, 2603 | 21 Dec 2026, 26 Dec 2025 |

**Assumed, no source found:** 4 mm pitch (a 1 mm burnt hole every 2 mm would take away half the leather), 3 mm edge distance, 10 mm inside a collar edge, 20 mm turned vent, 12 mm zip window, pocket bag depths (150 mm zip, 120 mm welt), 2 mm welt slot, 2 mm of strip past the stitching above it, 2 mm bag clearance, 60 mm taper of the vent lining, notch sizes, facing widths. Leather-specific turn-of-cloth figures: none found, hence the formula.

**Not covered:** extra length of an upper collar round the neck (about 1 %, left to the leather's stretch), width ease in the lining, zips sewn into a seam (they need no window), hide flaws, shrinking at the burnt edge. A moved seam is not draped again automatically.
