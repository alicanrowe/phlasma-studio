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

## The window (`phlasma/app/static`)

Copied into the repo, so the page works with the network unplugged. Each licence text sits beside what it covers and ships in the wheel.

| What | Version | Licence | Copyright | Text |
|---|---|---|---|---|
| three.js (`vendor/three.*.js` and the examples in `vendor/jsm`), https://github.com/mrdoob/three.js | r188 | MIT | 2010-2026 three.js authors | `vendor/three.LICENSE` |
| Space Grotesk, https://github.com/floriankarsten/space-grotesk | 2.000 | SIL OFL 1.1 | 2020 The Space Grotesk Project Authors | `fonts/SpaceGrotesk.OFL.txt` |
| DM Sans, https://github.com/googlefonts/dm-fonts | 4.004 | SIL OFL 1.1 | 2014 The DM Sans Project Authors | `fonts/DMSans.OFL.txt` |
| IBM Plex Mono, https://github.com/IBM/plex | 2.3 | SIL OFL 1.1, Reserved Font Name "Plex" | 2017 IBM Corp. | `fonts/IBMPlexMono.OFL.txt` |

The fonts are the Latin subsets served by Google Fonts, unmodified by us; the OFL texts are from https://github.com/google/fonts. The app icon (`icon/`, `favicon.ico`) is our own drawing.

What `pip install "phlasma-studio[app]"` adds is audited from the installed packages: `phlasma assure licenses` with `{"extras": ["app"]}`. CI runs it. OpenCascade (`nanocct`, `netgen-occt`) and Netgen are LGPL: separate packages, never vendored.
