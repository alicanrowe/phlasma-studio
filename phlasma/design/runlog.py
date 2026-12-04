"""Training record for every design run, in a form a local model can learn from.

One JSON object per line in a dataset file (default design_runs.jsonl beside the run folders):
  schema      1
  id          sha1 of kind + inputs (same inputs give the same id; reruns overwrite nothing, they append)
  kind        "garment_flatten" | "topology" | "sizing" | "drape_forward" | "cad_forward" ...
  inputs      flat dict of numbers/strings: the features (shape descriptors, loads, material, limits, panel count ...)
  design      what the backwards step proposed (small numbers only; big arrays stay in the run folder, see `files`)
  predicted   what the cheap model/formula said the checks would be
  forward     the forward check's measured result (drape seam gap/stretch, FE stress, a person's real-world finding) or null
  pass        true / false / null  (null = forward check not run yet; fill it in later with `attach_forward`)
  files       paths of the run folder
The learner on the DGX Spark reads `inputs` -> `pass` / `forward` pairs. Rows with forward=null are unlabeled and are
never used as labels. Real-world findings (a person measured it, a vendor refused it) are written the same way with
kind "real_world" so they outrank simulated labels.
"""
import hashlib, json, os, time

SCHEMA = 1


def _flat(d, prefix=""):
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(_flat(v, f"{prefix}{k}."))
        elif isinstance(v, (int, float, str, bool)) or v is None:
            out[f"{prefix}{k}"] = v
    return out


def record(path, kind, inputs, design=None, predicted=None, forward=None, passed=None, files=None, **extra):
    inputs = _flat(inputs)
    rid = hashlib.sha1(json.dumps([kind, inputs], sort_keys=True, default=str).encode(), usedforsecurity=False).hexdigest()[:12]
    row = dict(schema=SCHEMA, id=rid, t=time.strftime("%Y-%m-%dT%H:%M:%S%z"), kind=kind, inputs=inputs,
               design=_flat(design or {}), predicted=_flat(predicted or {}), forward=_flat(forward) if forward else None,
               **{"pass": passed}, files=files or {}, **extra)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(row, default=float) + "\n")
    return rid


def attach_forward(path, rid, forward, passed):
    """Fill the forward-check label of an earlier row (appends a new row with the same id; readers keep the last)."""
    rows = [json.loads(l) for l in open(path) if l.strip()]
    base = [r for r in rows if r["id"] == rid][-1]
    base = dict(base, forward=_flat(forward), t=time.strftime("%Y-%m-%dT%H:%M:%S%z"), **{"pass": passed})
    with open(path, "a") as f:
        f.write(json.dumps(base, default=float) + "\n")


def load(path):
    last = {}
    for l in open(path):
        if l.strip():
            r = json.loads(l); last[r["id"]] = r
    return list(last.values())


def labelled(path):
    return [r for r in load(path) if r.get("pass") is not None]
