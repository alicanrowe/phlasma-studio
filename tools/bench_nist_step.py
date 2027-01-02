"""PHLASMA on the NIST MBE PMI test cases: real machined parts as STEP files from several CAD systems.

    PYTHONPATH=. python tools/bench_nist_step.py DATA_DIR [--out scores.json]

Downloads NIST-PMI-STEP-Files.zip into DATA_DIR (outside the repo) when it is not there. Source: NIST, "Download Free CAD Models, STEP Files, and
Test Results", https://www.nist.gov/ctl/smart-connected-systems-division/smart-connected-manufacturing-systems-group/mbe-pmi-0 (read 1 Jan 2027:
"The test cases, CAD models, and STEP files can be used without any restrictions"; "The geometry of the STC is the same as the corresponding FTC").
Use of the files is not an endorsement by NIST.

NIST publishes no volumes, so the truth is agreement between independent exports: the AP203 geometry-only file, the AP203 file with PMI, the AP242
file and the STC file of one part number are the same part. Scored per file:
  import     nx_import ends ok and finds a solid
  agree      volume within 0.1 % and box within 0.05 mm of the AP203 geometry-only file of the same part
  check_mesh the part as an STL passes the mesh checks (a sound part must not be refused)
  step       inch-unit model built from the part, exported with cad.build's STEP writer and read back (step_readback) passes
and on the 11 geometry-only parts, damage that must be refused: inside out, one triangle missing, pushed through a copy of itself, and a STEP that no longer matches
its .nx.json (moved 0.5 mm, scaled 1 %)."""
import argparse
import glob
import hashlib
import json
import os
import re
import tempfile
import urllib.request
import zipfile

import numpy as np

URL = "https://www.nist.gov/system/files/documents/noindex/2024/06/19/NIST-PMI-STEP-Files.zip"


def fetch(d):
    os.makedirs(d, exist_ok=True)
    z = os.path.join(d, "NIST-PMI-STEP-Files.zip")
    if not os.path.exists(z):
        req = urllib.request.Request(URL, headers={"User-Agent": "phlasma-bench"})
        with urllib.request.urlopen(req) as r:          # refused? download the zip by hand from the page above into DATA_DIR
            data = r.read()
        open(z, "wb").write(data)
    if not os.path.isdir(os.path.join(d, "NIST-PMI-STEP-Files")):
        with zipfile.ZipFile(z) as f:
            f.extractall(d)
    return hashlib.sha256(open(z, "rb").read()).hexdigest()


def verb(name, job, out):
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    return run_verb("cad", name, VERBS[name], job, out, echo=False)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("data")
    a.add_argument("--out")
    o = a.parse_args()
    sha = fetch(o.data)
    import trimesh
    from phlasma.cad import export as X, nx
    from phlasma.cad.part import Model
    files = sorted(glob.glob(os.path.join(o.data, "NIST-PMI-STEP-Files", "**", "*.stp"), recursive=True), key=lambda f: ("geometry only" not in f, f))
    ref, rows, bad = {}, [], []
    for f in files:
        key = re.search(r"_(\d\d)_", os.path.basename(f)).group(1)
        row = {"file": os.path.relpath(f, o.data).split(os.sep, 1)[1], "part": key}
        with tempfile.TemporaryDirectory() as t:
            r = verb("nx_import", {"step": f, "glb": False}, os.path.join(t, "i"))
            row["import"] = r["status"] == "ok"
            row["status"] = r["status"] + (": " + str(r.get("error") or r.get("failed_checks")) if r["status"] != "ok" else "")
            if r["status"] in ("bad_job", "error"):
                rows.append(row)
                continue
            ps = nx.read_assembly(f)["parts"]
            sol = [s.moved(nx._loc_from(p["M"])) for p in ps for s in p["shape"].solids()]
            vol = sum(s.volume for s in sol)
            bb = [s.bounding_box() for s in sol]
            size = np.max([[*b.max] for b in bb], 0) - np.min([[*b.min] for b in bb], 0) if sol else np.zeros(3)
            row.update(solids=len(sol), volume_mm3=round(vol, 3), size_mm=size.round(3).tolist())
            if "geometry only" in f:
                ref[key] = (vol, size)
            v0, s0 = ref[key]
            row["agree"] = bool(abs(vol - v0) <= 1e-3 * v0 and np.abs(np.sort(size) - np.sort(s0)).max() <= 0.05)
            if "geometry only" in f and len(sol) == 1:
                m = Model("m", "mm")
                mesh = m.solid("p", sol[0], "steel").mesh()
                stl = os.path.join(t, "p.stl")
                mesh.export(stl)
                r = verb("check_mesh", {"files": [stl], "units": "mm"}, os.path.join(t, "c"))
                row["check_mesh"], row["check_mesh_why"] = r["status"] == "ok", r.get("error") or (r["checks"]["bodies"]["bad"] or None)
                inch = Model("m", "in")
                inch.solid("p", X.scaled(sol[0], 1 / 25.4), "steel")
                sp = X.step(inch, os.path.join(t, "s.step"))
                row["step"] = X.step_readback(inch, sp)
                wreck = {"inside_out": trimesh.Trimesh(mesh.vertices, mesh.faces[:, ::-1], process=False), "triangle_missing": trimesh.Trimesh(mesh.vertices, mesh.faces[1:], process=False)}
                for k, w in wreck.items():
                    w.export(stl)
                    r = verb("check_mesh", {"files": [stl], "units": "mm"}, os.path.join(t, k))
                    bad.append({"part": key, "damage": k, "caught": r["status"] != "ok" and r["status"] != "error", "status": r["status"]})
                two = mesh.copy()
                two.apply_translation(0.05 * mesh.extents)
                mesh.export(stl)
                two.export(os.path.join(t, "q.stl"))
                r = verb("check_mesh", {"files": [stl, os.path.join(t, "q.stl")], "units": "mm"}, os.path.join(t, "o"))
                bad.append({"part": key, "damage": "overlapping_copy", "caught": "interference" in r.get("failed_checks", []), "status": r["status"]})
                P = lambda s, M: [{"name": "p", "shape": s, "M": M, "material": "steel", "meta": {}, "pmi": False}]
                off = np.eye(4)
                off[0, 3] = 0.5
                for k, s, M in (("step_moved_0.5mm", sol[0], off), ("step_scaled_1pct", X.scaled(sol[0], 1.01), np.eye(4))):
                    g = os.path.join(t, "h.step")
                    nx.write_assembly(P(sol[0], np.eye(4)), g, "h")
                    first = nx.check_step(g)
                    nx.write_assembly(P(s, M), os.path.join(t, "alt.step"), "h", sidecar=False)
                    os.replace(os.path.join(t, "alt.step"), g)
                    c = nx.check_step(g)
                    bad.append({"part": key, "damage": k, "caught": first.get("sidecar", {}).get("pass", False) and not c.get("sidecar", {"pass": True})["pass"], "status": "sidecar"})
        rows.append(row)
        print({k: v for k, v in row.items() if k not in ("step",)}, "step_readback", (row.get("step") or {}).get("pass"), (row.get("step") or {}).get("why"), flush=True)
    n = lambda k, rs: f"{sum(bool(r.get(k)['pass'] if isinstance(r.get(k), dict) else r.get(k)) for r in rs)}/{len(rs)}"
    geo = [r for r in rows if "step" in r]
    s = {"zip_sha256": sha, "files": len(rows), "import": n("import", rows), "agree": n("agree", rows), "check_mesh": n("check_mesh", geo), "step": n("step", geo),
         "damage_caught": {k: f"{sum(b['caught'] for b in bad if b['damage'] == k)}/{sum(b['damage'] == k for b in bad)}" for k in sorted({b["damage"] for b in bad})}}
    print(json.dumps(s, indent=1))
    if o.out:
        json.dump({"summary": s, "rows": rows, "damage": bad}, open(o.out, "w"), indent=1)


if __name__ == "__main__":
    main()
