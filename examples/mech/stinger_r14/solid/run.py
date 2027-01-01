#!/usr/bin/env python3
"""Modal, buckling and contact checks on the Stinger r14 order files: simulation only, nothing built.

usage: run.py [--geometry DIR] [--out DIR] [--only TEXT] [-j 2] [--label TEXT]
  --geometry  the build package: a folder with cnc/*.step and scs/*.dxf (default: the folder above this one). Point it at corrected files and run again.
  --out       work folder (default: $TMPDIR/stinger_solid). Nothing is written next to the geometry.
  --only      run only the checks whose name holds this text

What it does: cuts solids from the DXF outlines at the thickness in the file name (one plate, one STEP), makes the two bought screws and the strut rod as plain
cylinders, puts everything in OUT/geometry, and runs each check of stinger_solid.verify.json on its own through `phlasma.cad.verify`. Ends with a table
and OUT/table.json. A check that cannot find the face it names fails loudly: that is how a moved hole or a re-cut shaft shows up."""
import argparse
import concurrent.futures as cf
import glob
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
# plates that are used in machine coordinates; the others stay in the DXF's own (centre of the outline, z = 0 to thickness).
# yoke arm: the DXF's bearing bore (86.5, 58) sits on the trunnion axis y -131.03, z 318.6 and the plate on x 134 to 146.7 (reducer_flange_plate.step starts there)
ARM = {"origin": (134.0, -131.03 - 86.5, 318.59 - 58.0), "x_dir": (0, 1, 0), "z_dir": (1, 0, 0)}
TR8_CORE_D = 5.5     # mm, the Tr8x2 core the package's own fatigue stage uses (stinger_r14.verify.json)


def dxf_solid(path, t):
    """largest closed outline minus the closed outlines inside it, pulled up by t"""
    import ezdxf
    from ezdxf import path as P
    from build123d import Face, Polyline, Wire, extrude, make_face, Circle, Pos, BuildLine
    msp = ezdxf.readfile(path).modelspace()
    circles = [(e.dxf.center.x, e.dxf.center.y, e.dxf.radius) for e in msp if e.dxftype() == "CIRCLE" and e.dxf.layer == "cut"]
    segs = []
    for e in msp:
        if e.dxf.layer == "cut" and e.dxftype() in ("LINE", "ARC", "LWPOLYLINE", "SPLINE", "ELLIPSE"):
            segs.append([(v.x, v.y) for v in P.make_path(e).flattening(0.05)])
    loops = []
    near = lambda a, b: abs(a[0] - b[0]) < 0.02 and abs(a[1] - b[1]) < 0.02  # noqa: E731
    while segs:
        cur = segs.pop()
        while not near(cur[0], cur[-1]):
            k = next((i for i, s in enumerate(segs) if near(s[0], cur[-1]) or near(s[-1], cur[-1])), None)
            if k is None:
                raise SystemExit(f"{path}: outline is open near {cur[-1]}")
            s = segs.pop(k)
            cur += (s if near(s[0], cur[-1]) else s[::-1])[1:]
        loops.append(cur[:-1])
    area = lambda q: abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(q, q[1:] + q[:1]))) / 2  # noqa: E731
    loops.sort(key=area, reverse=True)
    faces = [make_face(Polyline(*q, close=True)) for q in loops]
    solid = extrude(faces[0], t)
    for f in faces[1:]:
        solid -= Pos(0, 0, -1) * extrude(f, t + 2)
    for x, y, r in circles:
        solid -= Pos(x, y, -1) * extrude(Circle(r), t + 2)
    return solid


def prepare(src, geo):
    from build123d import Axis, Compound, Cylinder, Plane, Pos, export_step, import_step
    os.makedirs(geo, exist_ok=True)
    made = {}
    for f in sorted(glob.glob(os.path.join(src, "cnc", "*.step"))):
        shutil.copy(f, geo)
        made[os.path.basename(f)] = hashlib.sha256(open(f, "rb").read()).hexdigest()[:12]
    for f in sorted(glob.glob(os.path.join(src, "scs", "*.dxf"))):
        name = os.path.basename(f)
        made[name] = hashlib.sha256(open(f, "rb").read()).hexdigest()[:12]
        m = re.match(r"(.+)_([0-9.]+)in\.dxf$", name)
        if not m or m[1] not in PLATES:
            continue
        s = dxf_solid(f, float(m[2]) * 25.4)
        if m[1].startswith("yoke_arm"):
            s = Plane(origin=ARM["origin"], x_dir=ARM["x_dir"], z_dir=ARM["z_dir"]) * s
        export_step(s, os.path.join(geo, m[1] + ".step"))
        if m[1] in ("yoke_arm", "yoke_arm_right"):      # corrected files split the arm in a left and a right one
            plate = import_step(os.path.join(src, "cnc", "reducer_flange_plate.step"))
            export_step(Compound(children=[s, plate]), os.path.join(geo, "gearbox_arm.step"))
        if m[1] == "yoke_arm_left":                     # the encoder arm is checked in the right arm's place: same plate, mirrored
            export_step(s, os.path.join(geo, "yoke_arm.step"))
    rod = lambda d, n: Pos(0, 0, n / 2) * Cylinder(d / 2, n)  # noqa: E731
    export_step(rod(TR8_CORE_D, 294.0), os.path.join(geo, "z_screw_core.step"))        # thrust collar to the bottom end: CAD "Z lead screw", top - 294
    export_step(rod(TR8_CORE_D, 361.0), os.path.join(geo, "x_screw_core.step"))        # end bearing (x -191) to the coupler (x 170)
    export_step(rod(8.0, 428.0), os.path.join(geo, "strut_rod.step"))                  # CAD rod 8 mm; 428 = longest gap it has to fill (recheck parts_table.csv)
    return made


PLATES = {"yoke_arm", "yoke_arm_right", "yoke_arm_left", "tower_upright", "bridge_leg", "cradle_front_plate", "base_plate", "Y_plate", "bed_plate"}


def one(task):
    stage, spec, out = task
    d = os.path.join(out, "runs", re.sub(r"[^A-Za-z0-9]+", "_", f"{stage} {spec['name']}").strip("_"))
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    os.symlink(os.path.join(out, "geometry"), os.path.join(d, "geometry"))
    json.dump({"name": spec["name"], "no_cache": True, "stages": {stage: [spec]}}, open(os.path.join(d, "check.verify.json"), "w"), indent=1)
    t = time.time()
    p = subprocess.run([sys.executable, "-c", "import json,sys; from phlasma.cad.verify import verify; d=sys.argv[1]; j=json.load(open(d+'/check.verify.json'));"
                        "j['_dir']=j['_job_dir']=d; verify(j, d+'/out', print)", d], capture_output=True, text=True,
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
    ap.add_argument("--geometry", default=os.path.dirname(HERE))
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "stinger_solid"))
    ap.add_argument("--only", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("-j", type=int, default=1)
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    made = prepare(os.path.abspath(a.geometry), os.path.join(out, "geometry"))
    man = json.load(open(os.path.join(HERE, "stinger_solid.verify.json")))
    tasks = [(st, sp, out) for st in ("modal", "buckling", "contact") for sp in man["stages"].get(st, []) if a.only in sp["name"]]
    res = []
    with cf.ThreadPoolExecutor(a.j) as ex:
        for r in ex.map(one, tasks):
            res.append(r)
            bad = [q["text"] for q in r["rows"] if not q["pass"]] or ([r["error"]] if r["error"] else [])
            print(f"{'PASS' if r['pass'] else 'FAIL'}  {r['stage']:<9}{r['name']}  ({r['seconds']:.0f} s)", *("      " + b for b in bad), sep="\n", flush=True)
    json.dump({"label": a.label, "geometry": os.path.abspath(a.geometry), "sha256_12": made, "checks": res, "simulation_only": True},
              open(os.path.join(out, "table.json"), "w"), indent=1)
    print(f"{sum(r['pass'] for r in res)} of {len(res)} checks pass; table: {out}/table.json. Simulation only, nothing built.")
    return 0 if all(r["pass"] for r in res) else 1


if __name__ == "__main__":
    sys.exit(main())
