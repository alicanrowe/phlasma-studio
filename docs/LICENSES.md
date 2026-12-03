# Third-party licences

## Test body: MakeHuman community base mesh and morph targets (CC0)

`garment/body_mesh.py` can use a human body mesh in place of the parametric mannequin. The body used for the IKIYA coat is built by
`body/build_body.py` (in the alicanrowe-site handoff, handoff/ikiya-reconstruction/body/) from the MakeHuman community
base mesh (`makehuman/data/3dobjs/base.obj`) and the compiled macro morph targets (`targets.npz`, from the `makehuman` 1.3.2 package on PyPI).
- Source: https://github.com/makehumancommunity/makehuman, site https://www.makehumancommunity.org
- Licence of the assets used: CC0 1.0 Universal (LICENSE.ASSETS.md in that repository; the targets carry a "CC0 copyright (c) www.makehumancommunity.org 2001-2020" licence file).
- The MakeHuman application code is AGPL-3.0 and is NOT used or copied here; only the CC0 assets are read as data, by our own script.
