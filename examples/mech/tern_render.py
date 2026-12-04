"""Stills of TERN in three modes (hover, transition, cruise) with PHLASMA's own renderer: black background, no text in pixels.
  python3 examples/mech/tern_render.py <design_dir> <out_dir> [spp] [device]      (PYTHONPATH=. from the repo root)"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import tern
import numpy as np
from phlasma.cad import mech_render
mech_render.TURN = np.eye(3)          # a vehicle is already Z up; the renderer's default turns machines whose axle is Z
from phlasma.cad.mech_render import render

d, out = sys.argv[1], sys.argv[2]
spp = int(sys.argv[3]) if len(sys.argv) > 3 else 48
dev = sys.argv[4] if len(sys.argv) > 4 else None
p = json.load(open(os.path.join(d, "design.json")))["params"]
p["_legs"] = {k: tuple(v) for k, v in p.get("_legs", {}).items()}
m = tern.build(p)
tern.place(m, p)
modes = {
    "hover": {f"tilt{k}": 0.0 for k in ("FR", "FL", "AR", "AL")} | {f"leg{n}_fold": 0.0 for n in ("MR", "ML", "N")},
    "transition": {f"tilt{k}": 48.0 for k in ("FR", "FL", "AR", "AL")} | {f"leg{n}_fold": 60.0 for n in ("MR", "ML", "N")},
    "cruise": {f"tilt{k}": 90.0 for k in ("FR", "FL", "AR", "AL")} | {f"leg{n}_fold": 90.0 for n in ("MR", "ML", "N")},
}
for name, q in modes.items():
    if os.environ.get('TERN_ONLY') and os.environ['TERN_ONLY'] != name:
        continue
    frames = [(q, m.pose(q))]
    for az, tag in ((38.0, "a"), (-130.0, "b"))[: int(os.environ.get("TERN_VIEWS", "2"))]:
        render(m, out, frames=frames, n=1, size=(1600, 900), spp=spp, still=0, azimuth=az, orbit=0.0, elevation=13.0, height=1050, accent=("sensor",),
               device=dev, name=f"{name}_{tag}")
