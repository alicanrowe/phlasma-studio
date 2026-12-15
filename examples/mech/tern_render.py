"""Stills of TERN in three modes (hover, transition, cruise) with PHLASMA's own renderer: black background, no text in pixels.
  python3 examples/mech/tern_render.py <design_dir> <out_dir> [spp] [device]      (PYTHONPATH=. from the repo root)
  env: TERN_ONLY=hover|transition|cruise, TERN_SHOTS=comma list of shot names, TERN_SIZE=WxH"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import tern
import numpy as np
from phlasma.cad import mech_render
mech_render.TURN = np.eye(3)          # a vehicle is already Z up; the renderer's default turns machines whose axle is Z
mech_render.FLOOR = ("clay", (0.02, 0.02, 0.02))         # near-black studio floor: only the contact shadow shows
# studio bank: broad overhead for the highlight down the back, soft key, two rims that cut the outline from the black, low fill
mech_render.RIG = [((-0.2, 0.3, 2.4), 3.2, 1.6, 520, (1.0, 0.98, 0.96)), ((-1.6, 1.3, 0.9), 1.5, 1.3, 950, (1.0, 0.96, 0.92)),
                   ((1.9, -1.2, 0.9), 0.6, 2.2, 1150, (0.86, 0.92, 1.0)), ((-1.9, -1.3, 0.8), 0.6, 2.2, 700, (1.0, 0.95, 0.9)),
                   ((1.6, 1.3, 0.25), 1.8, 0.9, 110, (0.9, 0.94, 1.0))]
from phlasma.cad.mech_render import render

d, out = sys.argv[1], sys.argv[2]
spp = int(sys.argv[3]) if len(sys.argv) > 3 else 48
dev = sys.argv[4] if len(sys.argv) > 4 else None
size = tuple(int(v) for v in os.environ.get("TERN_SIZE", "1920x1080").split("x"))
import pickle
HIDE = ("motor*", "battery", "avionics")
cache = os.path.join(d, "render_cache.pkl")      # painted meshes and poses: lighting and camera changes need no rebuild
p = json.load(open(os.path.join(d, "design.json")))["params"]
F4, L3 = ("FR", "FL", "AR", "AL"), ("MR", "ML", "N")
modes = {
    "hover": {f"tilt{k}": 0.0 for k in F4} | {f"leg{n}_fold": 0.0 for n in L3},
    "transition": {f"tilt{k}": 48.0 for k in F4} | {f"leg{n}_fold": 60.0 for n in L3},
    "cruise": {f"tilt{k}": 90.0 for k in F4} | {f"leg{n}_fold": 90.0 for n in L3},
}
for q in modes.values():
    q["sensor_pan"] = 0.0
    q.update({f"spin{k}": 11.0 * (i + 1) for i, k in enumerate(F4)})
if os.path.exists(cache) and not os.environ.get("TERN_REBUILD"):
    prep, poses = pickle.load(open(cache, "rb"))
else:
    m = tern.build(p)
    tern.place(m, p)
    prep = mech_render._prepare(m, HIDE, ())
    poses = {k: m.pose(q) for k, q in modes.items()}
    pickle.dump((prep, poses), open(cache, "wb"))
# name: (mode, azimuth, elevation, look-at in mm, frame height in mm, lens)
shots = {
    "hover_a": ("hover", 32.0, 12.0, (-40, 0, -60), 1220, 70.0),
    "hover_b": ("hover", -128.0, 16.0, (-60, 0, -60), 1250, 70.0),
    "cruise_a": ("cruise", 36.0, 9.0, (0, 0, 10), 1050, 70.0),
    "cruise_b": ("cruise", -140.0, 20.0, (-60, 0, 0), 1200, 70.0),
    "transition_a": ("transition", 60.0, 10.0, (0, 0, -30), 1150, 70.0),
    "hatch": ("hover", 38.0, 42.0, (430, 0, 40), 420, 85.0),
    "nose": ("hover", 62.0, 6.0, (500, 0, -110), 520, 85.0),
    "fan": ("hover", 24.0, 20.0, (300, 300, -30), 560, 85.0),
    "gear": ("hover", -60.0, 4.0, (-60, -180, -190), 460, 85.0),
}
want = [s for s in os.environ.get("TERN_SHOTS", ",".join(shots)).split(",") if s in shots]
for name in want:
    mode, az, el, tgt, hgt, lens = shots[name]
    if os.environ.get("TERN_ONLY") and os.environ["TERN_ONLY"] != mode:
        continue
    q = modes[mode]
    render(None, out, frames=[(q, poses[mode])], n=1, size=size, spp=spp, still=0, azimuth=az, orbit=0.0, elevation=el, target=tgt, height=hgt, lens=lens,
           prep=prep, device=dev, name=name, floor=(mode == "hover"))
