# Garment parts

`phlasma.garment.parts` draws garment pieces from parameters. Every generator returns a `Part`: an ordered set of named
edges in mm, with an allowance per edge, notches, inside lines (stitch, zip, roll) and snap points. `Garment` holds parts
and `Seam`s by name, checks the lengths, places matching notches, and writes the drape job.

```python
from phlasma.garment.parts.coat import CoatParams, placement_problems, rider_coat
g = rider_coat(CoatParams())          # or CoatParams.from_dict({"collar.front_len": 120})
assert not g.problems() and not placement_problems(g)
job = g.to_job()                      # feed to `phlasma garment drape`
```

Or `phlasma garment coat job.json --out DIR` with `{"params": {"collar.front_len": 120}}`.

Two gates, both needed when searching: `g.problems()` (outlines, seam lengths) and `placement_problems(g)` (pockets inside
the front and D panel, zip halves equal). Most random points in the box fail the second, mainly because the flap has only a
few mm of room between the D panel's zip and its curve; treat it as a constraint. `rider_coat(p, pockets_on=False)` drops the patches.

| module | generators | params |
|---|---|---|
| `block` | `back_yoke`, `back_lower`, `front(side)`, `grown_on_front(front, lapel)` | `BlockParams` |
| `collar` | `collar_stand`, `collar_leaf` | `CollarParams` |
| `lapel` | `lapel(params, front)` | `LapelParams` |
| `pockets` | `d_panel`, `patch_pocket`, `pocket_flap`, `hand_welt`, `front_lines`, `bag`, `check_placement` | `PocketParams` |
| `sleeve` | `sleeves(params, armhole lengths)` -> upper, under; `cap_seams` | `SleeveParams` |
| `epaulette` | `epaulette`, `epaulette_placement` | `EpauletteParams` |
| `hem` | `front_hem`, `back_hem` curves | `HemParams` |
| `coat` | `rider_coat` joins all of them; `cut_parts`, `write_dxf` | `CoatParams` |
| `y2` | size chart and photo landmarks | |

Every parameter is declared with `par(default, lo, hi, source)`. `bounds(params)` is the box an optimiser may search;
`describe(params)` lists values with their source (chart, photo or assumed).

Frame: y up, x round the body from centre back (0) to centre front (570); the wearer's left has x >= 0. Generators draw the
left side and `Part.mirrored()` makes the right. Seam lengths are checked on the sewing line, not the cut line.

Known limits: the epaulettes lie on the front beside the shoulder seam, because the drape's flat body frame cannot hold a
piece across it. The main zip is drawn on both fronts but nothing in the drape closes it. Facings, lining and the gorge
join are not drawn. The right front's hidden underlap, armhole depth, bicep and cuff are assumed.

Results are simulation only, nothing built. This is a reconstruction from a photo, not the maker's pattern. Do not cut.
