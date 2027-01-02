"""Runs the blind structural cases of tests/breakit/cases_blind_solid.py through the public command line and prints verdict against truth. Simulation only, nothing built.

  python tools/blind_solid.py --list              expectations and truths, nothing run
  python tools/blind_solid.py --check             builds every shape, checks that each selector's plane holds a face and each @face is unique; nothing solved
  python tools/blind_solid.py [id ...] [-j 2]     runs the named cases (default all), one try each, 300 s limit, out/blind_solid/<id>/
  python tools/blind_solid.py --table             Markdown table of what is in out/blind_solid
A wrong part that comes back ok is a wrong pass; a right part that does not is a wrong refusal; a timeout or a crash is a result too."""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "blind_solid"
LIMIT_S = 300
_s = importlib.util.spec_from_file_location("cases_blind_solid", ROOT / "tests" / "breakit" / "cases_blind_solid.py")
_m = importlib.util.module_from_spec(_s)
_s.loader.exec_module(_m)
CASES = _m.CASES

CYL = lambda r, x=None, z=None: lambda f: (f.geom_type.name == "CYLINDER" and abs(f.radius - r) < 1e-6 and (x is None or abs(f.center().X - x) < 1) and (z is None or z[0] < f.center().Z < z[1]))
FACES = {  # "@name" in a job -> the CAD face meant; the number is its 1-based place in the written STEP
    "fea_w03_clevis": {"bore_lo": CYL(5, z=(-10, -5)), "bore_hi": CYL(5, z=(5, 10))}, "fea_w05_thin_pipe": {"bore": CYL(20)}, "pla_w04_eye_lug": {"bore": CYL(6)},
    "con_r01_levelling_foot": {"crown": lambda f: f.geom_type.name == "SPHERE"}, "con_w01_roller_on_rail": {"tread": CYL(15)},
    "con_r03_press_fit": {"shaft_od": CYL(10), "hub_bore": CYL(10)}, "con_w03_press_fit_too_tight": {"shaft_od": CYL(10), "hub_bore": CYL(10)}}


def write(c, d):
    """Shapes and job.json in folder d. Returns (job path, {file: shape})."""
    import build123d as b
    d.mkdir(parents=True, exist_ok=True)
    shapes = c["build"]()
    for name, s in shapes.items():
        if name.endswith(".stl"):
            b.export_stl(s, str(d / name), tolerance=.01, angular_tolerance=.1)
        else:
            b.export_step(s, str(d / name))
            shapes[name] = b.import_step(str(d / name))
    text = json.dumps(c["job"], indent=1)
    for face, test in FACES.get(c["id"], {}).items():
        names = [n for n in shapes if len(shapes) == 1 or n.split(".")[0] == face.split("_")[0]]
        hit = [i + 1 for i, f in enumerate(shapes[names[0]].faces()) if test(f)]
        assert len(hit) == 1, (c["id"], face, hit)
        text = text.replace(f'"@{face}"', str(hit[0]))
    assert '"@' not in text, c["id"]
    job = json.loads(text)
    for o in [job, *job.get("bodies", {}).values()]:
        if "geometry" in o:
            o["geometry"] = str(d / o["geometry"])
    (d / "job.json").write_text(json.dumps(job, indent=1))
    return d / "job.json", shapes


def check(c):
    _, shapes = write(c, OUT / "_check" / c["id"])
    job = c["job"]
    for o in [job, *job.get("bodies", {}).values()]:
        if "geometry" not in o:
            continue
        s = shapes[o["geometry"]]
        bb = s.bounding_box()
        print(f"{c['id']:30s} {o['geometry']:12s} solids {len(s.solids())} faces {len(s.faces())} volume {s.volume:.0f} box {bb.min.X:g},{bb.min.Y:g},{bb.min.Z:g} .. {bb.max.X:g},{bb.max.Y:g},{bb.max.Z:g}")
        for q in o.get("fixes", []) + o.get("loads", []):
            e = q["select"]
            if "plane" in e:
                a = sum(f.area for f in s.faces() if abs(getattr(f.bounding_box().min, e["plane"].upper()) - e["at"]) < 1e-5 and abs(getattr(f.bounding_box().max, e["plane"].upper()) - e["at"]) < 1e-5)
                print(f"      {e} area {a:.1f}{'   <-- NO FACE' if not a else ''}")


def run(c):
    d = OUT / c["id"]
    job, _ = write(c, d)
    env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "PYTHONPATH": str(ROOT)}
    t = time.time()
    try:
        r = subprocess.run([sys.executable, "-m", "phlasma", "--out", str(d / "run"), "cad", c["tool"], str(job)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=LIMIT_S)
        out, code = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired as e:
        out, code = "".join(x.decode() if isinstance(x, bytes) else x or "" for x in (e.stdout, e.stderr)), "timeout"
    (d / "log.txt").write_text(out)
    ev = [json.loads(x) for x in out.splitlines() if x.startswith("{")]
    status = "timeout" if code == "timeout" else next((e["status"] for e in reversed(ev) if e.get("ev") == "done"), "crash")
    res = {"id": c["id"], "tool": c["tool"], "expect": c["expect"], "status": status, "exit": code, "seconds": round(time.time() - t, 1), "truth": c["truth"], "asked": c["asked"],
           "right": (status == "ok") == (c["expect"] == "pass"), "events": [e for e in ev if e.get("ev") != "done"][-6:]}
    (d / "result.json").write_text(json.dumps(res, indent=1))
    return res


def rows(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from (v if k in ("rows", "checks") and isinstance(v, list) else rows(v))
    elif isinstance(o, list):
        for v in o[:50]:
            yield from rows(v)


def message(c, r):
    """What the tool said: (value of the row that decides, its text). A failing row first, else the row about the margin."""
    if r["status"] in ("timeout", "crash"):
        return "-", "no message"
    if r["status"] == "bad_job":
        return "-", r["events"][-1]["msg"]
    f = next((OUT / c["id"] / "run").glob("solid*.json"))
    rs = [x for x in rows(json.loads(f.read_text())) if x.get("text")]
    key = {"solid_fea": "factor of safety must", "solid_plastic": "The part must carry", "solid_bolted": "friction can hold", "solid_contact": "factor of safety", "solid_buckling": "allowing for yield", "solid_modal": "lowest natural"}[c["tool"]]
    main_ = next((x for x in rs if key in x["text"]), {})
    bad = [x for x in rs if not x["pass"]]
    if c["tool"] in ("solid_bolted", "solid_contact", "solid_modal"):
        main_ = bad[0] if bad else main_ if main_.get("value", 0) < 1e6 else next(x for x in rs if "left clamping" in x["text"])
    v = main_.get("value")
    return (f"{v:.3g}" if isinstance(v, (int, float)) else "-"), " // ".join(x["text"][:260] for x in (bad[:2] or [main_]) if x.get("text"))


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("ids", nargs="*")
    a.add_argument("-j", type=int, default=2)
    for f in ("list", "check", "table"):
        a.add_argument("--" + f, action="store_true")
    o = a.parse_args()
    bad = set(o.ids) - {c["id"] for c in CASES}
    if bad:
        sys.exit(f"no such case: {sorted(bad)}")
    todo = [c for c in CASES if not o.ids or c["id"] in o.ids]
    if o.list:
        for c in todo:
            print(f"{c['id']:30s} {c['expect']:4s} truth {c['truth']:8.3g} asked {c['asked']:5g} margin {c['truth'] / c['asked']:.2f}")
    elif o.check:
        for c in todo:
            check(c)
    elif o.table:
        for c in todo:
            p = OUT / c["id"] / "result.json"
            if not p.exists():
                print(f"| {c['id']} | not run |")
                continue
            r = json.loads(p.read_text())
            v, m = message(c, r)
            print(f"| `{c['id']}` | {c['expect']} | {c['truth']:.3g} / {c['asked']:g} | {r['status']}{'' if r['right'] else ' **WRONG**'} | {v} | {r['seconds']:.0f} | {m.replace('|', '/').replace(c['id'] + ': ', '').replace(c['id'] + '/', '')} |")
    else:
        with ThreadPoolExecutor(min(o.j, 2)) as ex:
            n = 0
            for r in ex.map(run, todo):
                n += not r["right"]
                print(f"{r['id']:30s} expect {r['expect']:4s} got {r['status']:10s} {'' if r['right'] else 'WRONG'} {r['seconds']} s", flush=True)
        sys.exit(1 if n else 0)


if __name__ == "__main__":
    main()
