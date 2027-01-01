# Third-party licences

## Test body: MakeHuman community base mesh and morph targets (CC0)

`garment/body_mesh.py` can use a human body mesh in place of the parametric mannequin. The body used for the IKIYA coat is built by
`body/build_body.py` (in the site handoff, handoff/ikiya-reconstruction/body/) from the MakeHuman community
base mesh (`makehuman/data/3dobjs/base.obj`) and the compiled macro morph targets (`targets.npz`, from the `makehuman` 1.3.2 package on PyPI).
- Source: https://github.com/makehumancommunity/makehuman, site https://www.makehumancommunity.org
- Licence of the assets used: CC0 1.0 Universal (LICENSE.ASSETS.md in that repository; the targets carry a "CC0 copyright (c) www.makehumancommunity.org 2001-2020" licence file).
- The MakeHuman application code is AGPL-3.0 and is NOT used or copied here; only the CC0 assets are read as data, by our own script.

## Electronics module (`phlasma/elec`)

- Reference data (pin names, output-stage circuit, rail ratings) was read by hand from the BIGTREETECH Octopus V1.1 schematic and manual, https://github.com/bigtreetech/BIGTREETECH-OCTOPUS-V1.0 . That repository carries no licence file, so no file from it is copied or redistributed here; only facts about the board (which pin is which, that an SS54 diode clamps each heater output to V_FUSED) are used, each cited in `library.json`.
- Part ratings come from manufacturer datasheets (Trinamic TMC2209, ams AS5600, Avia HX711, Allegro A1104, Mean Well LRS-150-24, JST XH, Molex Micro-Fit); numbers only.
- `printer.cfg` (Klipper, GPL-3.0) is read as a text file format by our own parser; no Klipper code is used.
- The netlist is written in the KiCad `.net` S-expression format by our own writer (KiCad is GPL-3.0; none of its code is used). SKiDL (MIT) can read these netlists but is not a dependency.

## Garment blocks (`phlasma/garment/draft.py`, `form.py`)

- Drafting steps, default options and body proportions follow FreeSewing's Brian, Wahid and `models` packages (https://github.com/freesewing/freesewing), rewritten in Python. MIT License, Copyright (c) 2022 Joost De Cock. Permission is granted, free of charge, to deal in the software without restriction provided this notice is kept; it is provided "as is", without warranty of any kind. Each rule taken is named beside the code that uses it.
