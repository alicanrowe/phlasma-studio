# `phlasma garment cut_pieces`

Turns a sewing job (net pieces and seams, the same file `garment drape` takes) into real cut pieces. Simulation only, nothing is cut.

```
python -m phlasma --out DIR garment cut_pieces job.json
python -m phlasma --out DIR cad laser_p3 DIR/laser_job.json     # nest on xTool P3 sheets and measure the written files
```

| Output | What |
|---|---|
| `cut_pieces.dxf` | mm, true scale. `CUT` and `SCORE` are for the laser; `GUIDE_*` (sewing line, grain, clips, names) are not |
| `cut_pieces.json` | pieces, seams, notch positions, allowances, checks, what was done about pieces longer than the bed |
| `net_job.json` | the net job after any seam move: drape and check this one |
| `laser_job.json` | input for `cad laser_p3`, always `test_only` |

**How it works**

- Allowance by seam type (`ALLOWANCE`); both sides of a seam get the same. An edge with no seam and no finish rule is an error, never a silent zero.
- Seams over 25 mm get V notches at matching distances on both pieces, unevenly spaced so a piece can't go on backwards. A mark near a corner moves on both sides together.
- Seam and piece numbers are scored inside allowances only, because leather is cut right side up.
- Front edge and hem facings, and second layers of collars, flaps and straps, are made as mirrored pieces.
- A piece longer than the bed: `move_seam` moves a seam that is already there, tapered, by the least that fits. The cut-off strip goes to the neighbour, so total area and seam lengths stay the same. The pass-through alternative (P3 conveyor feeder) is worked out beside it: hide length, wasted ends, length error.
- Refused: a seam whose edges run the same way round both pieces, because one of them is then drawn as its own mirror image.

`read_back` measures the allowances and notches again in the written DXF with separate code. Options are listed at the top of `phlasma/garment/cutready.py`.

**Sources:** University of Nebraska EC77-498 (1977) for 1 cm seams and grain along the backbone, Lekala 4973 for the 3 cm hem, xTool support articles 2553 (21 Dec 2026) and 2603 (26 Dec 2025) for bed and feeder. Other allowances, notch sizes and facing widths are assumed.

**Not covered:** turn of cloth (the outer layer of a collar or lapel needs to be slightly larger), lining, stitch holes, hide flaws, leather shrinking at the cut edge. A moved seam is not draped again automatically.
