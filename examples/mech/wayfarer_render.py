"""Stills of WAYFARER in its three modes (roll, stand, fly) with PHLASMA's own renderer: black background, no text in the pixels.
  PYTHONPATH=. python3 examples/mech/wayfarer_render.py <out_dir> [spp] [device]
  env: WF_SHOTS=comma list of shot names, WF_SIZE=WxH, WF_REBUILD=1 to ignore the cached painted meshes"""
import os
import pickle
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import wayfarer
from phlasma.cad import mech_render
mech_render.TURN = np.eye(3)
mech_render.FLOOR = ("clay", (0.02, 0.02, 0.02))
mech_render.RIG = [((-0.2, 0.3, 2.4), 3.2, 1.6, 520, (1.0, 0.98, 0.96)), ((-1.6, 1.3, 0.9), 1.5, 1.3, 950, (1.0, 0.96, 0.92)),
                   ((1.9, -1.2, 0.9), 0.6, 2.2, 1150, (0.86, 0.92, 1.0)), ((-1.9, -1.3, 0.8), 0.6, 2.2, 700, (1.0, 0.95, 0.9)),
                   ((1.6, 1.3, 0.25), 1.8, 0.9, 110, (0.9, 0.94, 1.0))]
from phlasma.cad.mech_render import render

out = sys.argv[1]
spp = int(sys.argv[2]) if len(sys.argv) > 2 else 48
dev = sys.argv[3] if len(sys.argv) > 3 else None
size = tuple(int(v) for v in os.environ.get("WF_SIZE", "1920x1080").split("x"))
os.makedirs(out, exist_ok=True)
cache = os.path.join(out, "render_cache.pkl")
if os.path.exists(cache) and not os.environ.get("WF_REBUILD"):
    prep, poses = pickle.load(open(cache, "rb"))
else:
    m = wayfarer.build()
    prep = mech_render._prepare(m, ("motor*", "battery", "avionics"), ())
    poses = {k: m.pose({**q, **{f"spin{leg}": 13.0 * (i + 1) for i, leg in enumerate(("FL", "FR", "RL", "RR"))}}) for k, q in m._modes.items()}
    pickle.dump((prep, poses), open(cache, "wb"))
# name: (mode, azimuth, elevation, frame height in mm, lens)
shots = {"roll_a": ("roll", 35.0, 13.0, 640, 70.0), "roll_b": ("roll", -140.0, 16.0, 680, 70.0), "stand_a": ("stand", 35.0, 10.0, 760, 70.0),
         "fly_a": ("fly", 35.0, 16.0, 640, 70.0), "fly_b": ("fly", -140.0, 22.0, 680, 70.0)}
for name in [s for s in os.environ.get("WF_SHOTS", ",".join(shots)).split(",") if s in shots]:
    mode, az, el, hgt, lens = shots[name]
    render(None, out, frames=[({}, poses[mode])], n=1, size=size, spp=spp, still=0, azimuth=az, orbit=0.0, elevation=el, height=hgt, lens=lens,
           prep=prep, device=dev, name=name, floor=(mode != "fly"))
