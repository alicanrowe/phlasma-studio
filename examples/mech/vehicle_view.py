"""The picture for a vehicle's evidence page: outside dimmed, inside parts shown through it, and a numbered mark for each
question that is about a part. Rewrites the run's report with the picture and marks. Black background, no text in the pixels.
  PYTHONPATH=. python3 examples/mech/vehicle_view.py <model.py> <run_dir> [spp]"""
import importlib.util
import json
import os
import sys

import numpy as np

model, run = sys.argv[1], sys.argv[2]
spp = int(sys.argv[3]) if len(sys.argv) > 3 else 48
sys.path.insert(0, os.path.dirname(os.path.abspath(model)))
spec = importlib.util.spec_from_file_location("vehicle_model", model)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
from phlasma.cad import mech_render
from phlasma.assure import verbs as Av
mech_render.TURN = np.eye(3)          # a vehicle is already Z up
mech_render.RIG = [((-0.2, 0.3, 2.4), 3.2, 1.6, 520, (1.0, 0.98, 0.96)), ((-1.6, 1.3, 0.9), 1.5, 1.3, 950, (1.0, 0.96, 0.92)),
                   ((1.9, -1.2, 0.9), 0.6, 2.2, 1150, (0.86, 0.92, 1.0)), ((-1.9, -1.3, 0.8), 0.6, 2.2, 700, (1.0, 0.95, 0.9)),
                   ((1.6, 1.3, 0.25), 1.8, 0.9, 110, (0.9, 0.94, 1.0))]
p = json.load(open(os.path.join(run, "design", "design.json")))["params"]
m, W, view = mod.callout_scene(p)
out = os.path.join(run, "view")
r = mech_render.callout_view(m, W, out, inside=view["inside"], anchors=mod.CALLOUTS, azimuth=view["azimuth"], elevation=view["elevation"], spp=spp)
rec = json.load(open(os.path.join(run, "seal", "sealed_record.json")))
marks = {q["id"]: r["points"][k] for q in rec["requirements"] for k in r["points"] if q["text"].startswith(k)}
json.dump({"image": r["image"], "callouts": marks}, open(os.path.join(out, "callouts.json"), "w"), indent=1)
os.makedirs(os.path.join(run, "report"), exist_ok=True)
print(Av.report({"record": os.path.join(run, "seal", "sealed_record.json"), "base": os.path.join(run, "design"), "image": r["image"], "callouts": marks, "_dir": "/"},
                os.path.join(run, "report"), lambda *a, **k: None)["outputs"]["html"], len(marks), "marks")
