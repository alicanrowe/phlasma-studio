"""Stills of WAYFARER in its three modes (roll, stand, fly) with PHLASMA's own renderer: black background, no text in the pixels.
  PYTHONPATH=. python3 examples/mech/wayfarer_render.py <out_dir> [spp] [device]"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import wayfarer
from phlasma.cad import mech_render
mech_render.TURN = np.eye(3)
from phlasma.cad.mech_render import render

out = sys.argv[1]
spp = int(sys.argv[2]) if len(sys.argv) > 2 else 48
dev = sys.argv[3] if len(sys.argv) > 3 else None
m = wayfarer.build()
for name, q in m._modes.items():
    if os.environ.get("WF_ONLY") and os.environ["WF_ONLY"] != name:
        continue
    for az, tag in ((35.0, "a"), (-140.0, "b"))[: int(os.environ.get("WF_VIEWS", "2"))]:
        render(m, out, frames=[(q, m.pose(q))], n=1, size=(1600, 900), spp=spp, still=0, azimuth=az, orbit=0.0, elevation=14.0,
               height=1500, accent=("eye",), device=dev, name=f"{name}_{tag}")
