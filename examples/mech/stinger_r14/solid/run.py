#!/usr/bin/env python3
"""Modal, buckling, contact, plastic and bolted-joint checks on the Stinger's own shapes: simulation only, nothing built.

usage: run.py --source DIR [--out DIR] [--only TEXT] [--stage NAME] [-j 1] [--label TEXT] [--keep] [--manifest]
  --source    the folder with stinger.py (render-farm tower-results/stinger_r13/r13); default: $STINGER_SOURCE
  --out       work folder (default: $TMPDIR/stinger_solid). Nothing is written next to the source.
  --only, --stage   run only the checks whose name holds this text, or only this stage
  --keep      use the shapes already in OUT/geometry (for a second run on the same source)
  --manifest  also write the specs to stinger_solid.verify.json next to this file

shapes.py builds the parts from stinger.py and measures them; checks.py turns the sizes into specs; each spec then runs on its own through
`phlasma.cad.verify`. Ends with a table and OUT/table.json. A check that cannot find the face it names fails loudly."""
import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TR8_CORE_D = 5.5     # mm, the Tr8x2 core the package's own fatigue stage uses (stinger_r14.verify.json)


def prepare(src, geo):
    """shapes.py in its own process (stinger.py takes a minute to build and keeps 2 GB), then the two screw cores and the checks"""
    from build123d import Cylinder, Pos, export_step
    import checks
    shutil.rmtree(geo, ignore_errors=True)
    subprocess.run([sys.executable, os.path.join(HERE, "shapes.py"), src, geo], check=True)
    d = json.load(open(os.path.join(geo, "dims.json")))
    man = checks.build(d)
    for name, n in d["cores"].items():
        export_step(Pos(0, 0, n / 2) * Cylinder(TR8_CORE_D / 2, n), os.path.join(geo, name + ".step"))
    sha = {f: hashlib.sha256(open(os.path.join(src, f), "rb").read()).hexdigest()[:12] for f in ("stinger.py", "fasten.py", "bridge_parts.py")}
    return man, sha


def one(task):
    stage, spec, out = task
    d = os.path.join(out, "runs", re.sub(r"[^A-Za-z0-9]+", "_", f"{stage} {spec['name']}").strip("_"))
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    os.symlink(os.path.join(out, "geometry"), os.path.join(d, "geometry"))
    json.dump({"name": spec["name"], "no_cache": True, "stages": {stage: [spec]}}, open(os.path.join(d, "check.verify.json"), "w"), indent=1)
    t = time.time()
    p = subprocess.run([sys.executable, "-c", "import json,sys; from phlasma.cad.verify import verify; d=sys.argv[1]; j=json.load(open(d+'/check.verify.json'));"
                        "j['_dir']=j['_job_dir']=d; verify(j, d+'/out', lambda *a, **k: print(*a, k or ''))", d], capture_output=True, text=True,
                       env={**os.environ, "OPENBLAS_NUM_THREADS": "1"})
    sec = time.time() - t
    open(os.path.join(d, "log.txt"), "w").write(p.stdout + p.stderr)
    short = []
    try:
        rows = json.load(open(os.path.join(d, "out", "work", "evidence_record.json")))["requirements"]
    except (OSError, ValueError, KeyError):
        rows = []
    for r in rows:
        v = r.get("result") or {}
        short.append({"text": r["text"], "value": v.get("value"), "op": v.get("op"), "limit": v.get("limit"), "unit": v.get("unit", ""), "pass": str(r["status"]).startswith("verified")})
    return {"stage": stage, "name": spec["name"], "note": spec.get("note") or spec.get("_note"), "seconds": round(sec, 1), "pass": bool(short) and all(r["pass"] for r in short), "rows": short,
            "error": None if short else (p.stderr or p.stdout)[-600:]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default=os.environ.get("STINGER_SOURCE"))
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "stinger_solid"))
    ap.add_argument("--only", default="")
    ap.add_argument("--stage", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("-j", type=int, default=1)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--manifest", action="store_true")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    geo, spec_file = os.path.join(out, "geometry"), os.path.join(out, "stinger_solid.verify.json")
    if a.keep:
        import checks
        man, sha = checks.build(json.load(open(os.path.join(geo, "dims.json")))), None
    elif not a.source:
        ap.error("--source is needed: the folder with stinger.py")
    else:
        man, sha = prepare(os.path.abspath(a.source), geo)
    for f in [spec_file] + ([os.path.join(HERE, "stinger_solid.verify.json")] if a.manifest else []):
        json.dump(man, open(f, "w"), indent=1)
    tasks = [(st, sp, out) for st, sps in man["stages"].items() for sp in sps if a.only in sp["name"] and a.stage in st]
    res = []
    with cf.ThreadPoolExecutor(a.j) as ex:
        for r in ex.map(one, tasks):
            res.append(r)
            bad = [q["text"] for q in r["rows"] if not q["pass"]] or ([r["error"]] if r["error"] else [])
            print(f"{'PASS' if r['pass'] else 'FAIL'}  {r['stage']:<10}{r['name']}  ({r['seconds']:.0f} s)", *("      " + b for b in bad), sep="\n", flush=True)
    json.dump({"label": a.label, "source_sha256_12": sha, "checks": res, "simulation_only": True}, open(os.path.join(out, "table.json"), "w"), indent=1)
    print(f"{sum(r['pass'] for r in res)} of {len(res)} checks pass; table: {out}/table.json. Simulation only, nothing built.")
    return 0 if all(r["pass"] for r in res) else 1


if __name__ == "__main__":
    sys.exit(main())
