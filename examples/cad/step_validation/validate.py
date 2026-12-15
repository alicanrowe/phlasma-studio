"""Contact-level validation of step_mates.infer on public STEP assemblies: for every part pair, OCC exact distance <= 0.05 mm is the reference contact; compare with the inferred mates (precision, recall).
Usage: PYTHONPATH=<repo> python3 validate.py a.step b.step ... ; writes validation.json. The STEP files are not in this repo (their own licences apply); see VALIDATION.md for sources."""
import sys, json, time, itertools
import numpy as np
from phlasma.cad import step_mates as SM
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
out = {}
for f in sys.argv[1:]:
    parts = SM.load_parts(f)
    names = []
    seen = {}
    for p in parts:
        n = p["name"]; seen[n] = seen.get(n, 0) + 1
        if seen[n] > 1: p["name"] = f"{n}_{seen[n]}"
    t = time.time()
    inf = SM.infer(parts)
    dt = time.time() - t
    bb = {p["name"]: p["shape"].bounding_box() for p in parts}
    touch = set()
    for a, b in itertools.combinations([p["name"] for p in parts], 2):
        A, B = bb[a], bb[b]
        if A.max.X < B.min.X - .1 or B.max.X < A.min.X - .1 or A.max.Y < B.min.Y - .1 or B.max.Y < A.min.Y - .1 or A.max.Z < B.min.Z - .1 or B.max.Z < A.min.Z - .1:
            continue
        sa = [p for p in parts if p["name"] == a][0]["shape"]; sb = [p for p in parts if p["name"] == b][0]["shape"]
        d = BRepExtrema_DistShapeShape(sa.wrapped, sb.wrapped); d.Perform()
        if d.IsDone() and d.Value() <= 0.05:
            touch.add(frozenset((a, b)))
    mated = {frozenset((m["a"], m["b"])) for m in inf["mates"]}
    tp = len(touch & mated); fp = len(mated - touch); fn = len(touch - mated)
    kinds = {}
    for m in inf["mates"]: kinds[m["kind"]] = kinds.get(m["kind"], 0) + 1
    r = {"parts": len(parts), "touching_pairs": len(touch), "inferred": len(mated), "true_pos": tp, "false_pos": fp, "missed": fn,
         "precision": round(tp / len(mated), 3) if mated else None, "recall": round(tp / len(touch), 3) if touch else None, "kinds": kinds,
         "unmated": len(inf["unmated"]), "loops": len(inf["loops"]), "seconds": round(dt, 2)}
    print(f, json.dumps(r))
    out[f] = r
json.dump(out, open("validation.json", "w"), indent=1)
