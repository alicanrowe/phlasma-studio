"""Drop the caliper numbers in and rebuild everything that depends on them.

usage:  python3 apply_chisels.py [--validate-only] [--skip-clip]

1. validates chisel_params.json (only values whose `source` contains the word "measured" are used by stinger.py chisel_dims)
2. rebuilds what depends on chisel size: the six guide faces (laser DXF), guide wedges (print STL), moving jaws (CNC STEP), by running
   make_cutfiles.py (STINGER_BLANKS=1) and export_parts.py
3. re-runs the clash check with every chamber at the firing position (6 poses)
4. lists which output files changed (md5 before and after)
What does NOT depend on chisel size, and so is not rebuilt: the drum (chamber bore from chisel_band_spec.json, 36 mm since the band check; the drum cut files need regenerating once for it), cradle, stages, electronics.
If the validation says a handle is too big for the bore (> bore - 1 mm) the drum plates must be redrawn: stop and tell the designer.
"""
import sys, os, json, glob, hashlib, subprocess, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
os.chdir(HERE)
SIZES = [0.25, 0.375, 0.5, 0.625, 0.75, 1.0]
BORE_D = json.load(open(HERE.parent / "chisel_band_spec.json"))["design"]["bore_d_mm"]["value"]     # chamber bore diameter: 36 mm since the band check (was 34, BORE_R 17)
KEYS = ("width_mm", "thickness_shoulder_mm", "overall_length_mm", "handle_length_mm", "handle_max_dia_mm")
LIM = {"width_mm": lambda nom: (nom - 1.5, nom + 1.5), "thickness_shoulder_mm": lambda nom: (2.0, 6.5),
       "overall_length_mm": lambda nom: (200.0, 330.0), "handle_length_mm": lambda nom: (60.0, 130.0), "handle_max_dia_mm": lambda nom: (20.0, BORE_D - 1.0)}


def validate(p):
    rows = json.load(open(p))["chisels"]
    measured, errs, warns = 0, [], []
    for i, r in enumerate(rows):
        nom = SIZES[i] * 25.4
        for k in KEYS:
            v = r[k]
            if "measured" in str(v.get("source", "")) and v.get("value") is not None:
                measured += 1
                lo, hi = LIM[k](nom)
                if not lo <= float(v["value"]) <= hi:
                    (errs if k == "handle_max_dia_mm" else warns).append(f"{SIZES[i]} in {k} = {v['value']} outside {lo:.1f}..{hi:.1f}")
    return measured, 6 * len(KEYS), errs, warns


def sig(f):
    """a geometry signature, not a file hash (STEP and DXF files carry timestamps): volume for solids, bounding box + entity count for DXF"""
    if f.endswith(".dxf"):
        import ezdxf
        m = ezdxf.readfile(f).modelspace()
        xs, ys = [], []
        for e in m:
            if e.dxftype() == "LINE":
                xs += [e.dxf.start.x, e.dxf.end.x]; ys += [e.dxf.start.y, e.dxf.end.y]
            elif e.dxftype() in ("ARC", "CIRCLE"):
                xs += [e.dxf.center.x - e.dxf.radius, e.dxf.center.x + e.dxf.radius]; ys += [e.dxf.center.y - e.dxf.radius, e.dxf.center.y + e.dxf.radius]
        return (len(m), round(min(xs), 2), round(max(xs), 2), round(min(ys), 2), round(max(ys), 2))
    if f.endswith(".stl"):
        import trimesh
        return round(float(trimesh.load(f).volume), 1)
    from build123d import import_step
    return round(float(import_step(f).volume), 1)


def md5s():
    out = {}
    for pat in ("cut/guide_face_*.dxf", "print/guide_wedge_*.stl", "cnc/moving_jaw_*.step"):
        for f in glob.glob(pat):
            out[f] = sig(f)
    return out


def run(cmd, env=None, t=1800):
    e = dict(os.environ, PYTHONPATH="kit:.", **(env or {}))
    r = subprocess.run(cmd, shell=True, env=e, capture_output=True, text=True, timeout=t)
    return r.returncode, (r.stdout + r.stderr)[-600:]


if __name__ == "__main__":
    n, tot, errs, warns = validate("chisel_params.json")
    print(f"measured values: {n} of {tot}")
    for w in warns: print("WARN", w)
    for e in errs: print("ERROR", e)
    if errs:
        print(f"handle too big for the {BORE_D:g} mm chamber bore: redraw the drum plates, do not continue"); sys.exit(2)
    if "--validate-only" in sys.argv:
        sys.exit(0)
    before = md5s()
    steps = [("make_cutfiles", "python3 make_cutfiles.py", {"STINGER_BLANKS": "1"}), ("export_parts", "python3 export_parts.py", {})]
    for nm, cmd, env in steps:
        t = time.time(); rc, tail = run(cmd, env); print(f"{nm}: rc {rc} ({round(time.time() - t)} s)")
        if rc: print(tail); sys.exit(1)
    if "--skip-clip" not in sys.argv:
        bad = 0
        for k in range(6):
            rc, tail = run(f"python3 check_clip.py hone {-60 * k} 0 d 0")
            line = [l for l in tail.splitlines() if "clashes" in l]
            print(f"chamber {k} firing:", line[-1] if line else tail[-200:]); bad += (rc != 0 or any(" 0 clashes" not in l for l in line))
        if bad: print("CLASHES: a chisel does not fit its chamber with these numbers"); sys.exit(3)
    after = md5s()
    ch = sorted(k for k in after if before.get(k) != after[k])
    print(f"{len(ch)} of {len(after)} dependent files changed:", *ch, sep="\n  ")
    print("next: run tools/make_package.py cut <out> to strip sub-thickness holes from the guide-face DXFs (the SendCutSend rule), then upload the changed files")
