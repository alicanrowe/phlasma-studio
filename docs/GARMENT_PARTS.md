# Garment parts

`phlasma.garment.parts` draws garment pieces from parameters. Every generator returns a `Part`: an ordered set of named
edges in mm, with an allowance per edge, notches, inside lines (stitch, zip, roll) and snap points. `Garment` holds parts
and `Seam`s by name, checks the lengths, places matching notches, and writes the drape job.

```python
from phlasma.garment.parts.coat import CoatParams, rider_coat
g = rider_coat(CoatParams())          # or CoatParams.from_dict({"collar.point": 120})
assert not g.problems()
job = g.to_job()                      # feed to `phlasma garment drape`
```

| module | generators | params |
|---|---|---|
| `block` | `back_yoke`, `back_lower`, `front(side)`, `grown_on_front(front, lapel)` | `BlockParams` |
| `collar` | `collar_stand`, `collar_leaf` | `CollarParams` |
| `lapel` | `lapel(params, front)` | `LapelParams` |
| `pockets` | `d_panel`, `patch_pocket`, `pocket_flap`, `hand_welt`, `zip_lines` | `PocketParams` |
| `sleeve` | `sleeves(params, armhole lengths)` -> upper, under | `SleeveParams` |
| `epaulette` | `epaulette` | `EpauletteParams` |
| `hem` | `front_hem`, `back_hem` curves | `HemParams` |
| `coat` | `rider_coat` joins all of them | `CoatParams` |
| `y2` | size chart and photo landmarks | |

Every parameter is declared with `par(default, lo, hi, source)`. `bounds(params)` is the box an optimiser may search;
`describe(params)` lists values with their source (chart, photo or assumed).

Frame: y up, x round the body from centre back (0) to centre front (570); the wearer's left has x >= 0. Generators draw the
left side and `Part.mirrored()` makes the right. Seam lengths are checked on the sewing line, not the cut line.

Results are simulation only, nothing built. This is a reconstruction from a photo, not the maker's pattern. Do not cut.
