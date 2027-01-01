"""PHLASMA on CADAgentBench design tasks, graded by the benchmark's own unmodified check and verifier. Simulation only, nothing built.

    PYTHONPATH=. python tools/bench_cadagentbench.py --data CLONE --grader-python PY --out OUT [--only crank] [--stage make check grade]

CLONE   git clone of https://huggingface.co/datasets/Leoxx/CADAgentBench (revision 7e0cc7f; tasks CC BY 4.0, by Liu, Ke, Zhang, Zhang, Wang and Wu, arXiv 2612.06015)
PY      a Python 3.12 with docker/constraints-design.txt of github.com/cadagentbench/cadagentbench installed, and CalculiX `ccx` on the path
make    the PHLASMA jobs below (written by a Claude agent that read each spec) -> OUT/<task>/answer.step and a submission.py that hands that STEP over
check   the task's visible check.py;   grade   the task's hidden verifier, tests/, with its held-out loads: run only when the answer is final
The task files are not in this repository. Canary of the benchmark: do not train on its tasks."""
import argparse
import base64
import json
import math
import os
import shutil
import subprocess
import sys
import zlib

SEED = 20270101
SUBMISSION = '''"""The part made by PHLASMA (tools/bench_cadagentbench.py). The harness collects this one file, so the STEP is packed inside it."""
import base64
import os
import tempfile
import zlib

from build123d import import_step

PARAMS_DEFAULT: dict[str, float] = {}
STEP = "%s"


def build(params):
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "answer.step")
        with open(f, "wb") as h:
            h.write(zlib.decompress(base64.b64decode(STEP)))
        return import_step(f).solids()[0]
'''
# random.Random(SEED).sample(sorted(the 100 design-track task ids), 10), sorted; none of the three GPL-3.0 tasks is in it
SAMPLE = ["design-aero-mount", "design-rear-dropout", "design-rig-leg-tiedown-spreader", "design-suspension-rocker", "lightweight-battery-shelf-bracket", "lightweight-crank-arm",
          "lightweight-mate-line-pier-head", "lightweight-payload-module-mount", "lightweight-platform-lift-arm", "lightweight-tow-bar-apex-coupler"]


# ------------------------------------------------------------------------------------------------------- outlines: brep trees take polygons only
def rounded(pts, step=6.0):
    """[(x, y, r), ...] -> a polygon whose corners are arcs of radius r, in chords of at most `step` degrees (the benchmark calls a re-entrant edge sharp above 10)"""
    out, n = [], len(pts)
    for i, (x, y, r) in enumerate(pts):
        ax, ay = pts[i - 1][0] - x, pts[i - 1][1] - y
        bx, by = pts[(i + 1) % n][0] - x, pts[(i + 1) % n][1] - y
        la, lb = math.hypot(ax, ay), math.hypot(bx, by)
        ax, ay, bx, by = ax / la, ay / la, bx / lb, by / lb
        half = math.acos(max(-1, min(1, ax * bx + ay * by))) / 2
        if r <= 0 or half > math.pi / 2 - 1e-3:
            out.append([x, y])
            continue
        t = r / math.tan(half)
        m = math.hypot(ax + bx, ay + by)
        cx, cy = x + (ax + bx) / m * r / math.sin(half), y + (ay + by) / m * r / math.sin(half)
        a0 = math.atan2(y + ay * t - cy, x + ax * t - cx)
        turn = (math.atan2(y + by * t - cy, x + bx * t - cx) - a0 + math.pi) % (2 * math.pi) - math.pi
        k = max(2, math.ceil(abs(math.degrees(turn)) / step))
        out += [[round(cx + r * math.cos(a0 + turn * j / k), 5), round(cy + r * math.sin(a0 + turn * j / k), 5)] for j in range(k + 1)]
    return out


def along_y(outline, y0, y1, **kw):
    """an (x, z) outline extruded from y0 to y1"""
    return {"prim": "extrude", "outline": outline, "h": y1 - y0, "rot": [90, 0, 0], "at": [0, y1, 0], **kw}


def sector(r0, r1, a0, a1, r):
    """an annular sector with rounded corners, angles in degrees"""
    n = max(2, math.ceil((a1 - a0) / 5))
    P = lambda q, a: (q * math.cos(math.radians(a)), q * math.sin(math.radians(a)))
    outer = [P(r1, a1 - (a1 - a0) * i / n) for i in range(n + 1)]
    inner = [P(r0, a0)] + [P(r0 / math.cos(math.radians((a1 - a0) / n / 2)), a0 + (a1 - a0) * (i + .5) / n) for i in range(n)] + [P(r0, a1)]
    return _corner_arcs(inner, outer, r)


def _corner_arcs(inner, outer, r):
    """the two inner corners rounded against the straight sides: done on a polygon whose inner side is one chord run, by offsetting in and back out with shapely"""
    from shapely.geometry import Polygon
    g = Polygon(inner + outer).buffer(-r, join_style=2).buffer(r, quad_segs=16)
    return [list(p) for p in g.exterior.coords[:-1]]


# ------------------------------------------------------------------------------------------------------- the jobs
def crank(d, y=(14.75, 13.1), z=(18.8, 13.0), x0=43):
    """scallop the spider between its bolts and beside the arm, turn down the free end of the hub, face the arm down from the outside (bending in the crank's plane wants its full width)"""
    half, top = (lambda x: 20.1541 - 7.1541 * x / 175), (lambda x: 18.2516 - 2.7516 * x / 175)
    thin = [(x0, top(x0) + .4, 0), (x0 + 16, y[0], 30), (142, y[1], 30), (155.5, top(155.5) + .4, 0), (155.5, 30, 0), (x0, 30, 0)]
    side = [(47, max(half(47), z[0]) + .6, 0), (58, z[0], 40), (146, z[1], 40), (157, half(157) + .6, 0), (157, 40, 0), (47, 40, 0)]
    ops = [{"op": "cut", "tree": along_y(sector(21.5, 60, a0, a1, 3), -5, 30)} for a0, a1 in ((70.5, 169.5), (190.5, 289.5))]
    ops.append({"op": "cut", "tree": {"prim": "revolve", "profile": rounded([(21, 18.6, 2), (30, 18.6, 0), (30, 30, 0), (21, 30, 0)]), "rot": [-90, 0, 0]}})
    ops.append({"op": "cut", "tree": {"prim": "box", "size": [20, 60, 60], "at": [197, 9, 0]}})
    ops.append({"op": "cut", "tree": {"prim": "extrude", "outline": rounded(thin), "h": 80, "at": [0, 0, -40]}})
    ops += [{"op": "cut", "tree": along_y([[x, m * q] for x, q in rounded(side)], -5, 40)} for m in (1, -1)]
    return "step_edit", {"step": "start.step", "ops": ops}


def along_x(outline, x0, x1, **kw):
    """a (y, z) outline extruded from x0 to x1"""
    return {"prim": "extrude", "outline": outline, "h": x1 - x0, "rot": [90, 90, 0], "at": [x0, 0, 0], **kw}


def pocket(x, y, z, r):
    """a box-shaped cutter with every edge rounded, so that no corner it leaves is sharp"""
    return {"op": "fillet", "r": r, "edges": "all", "item": {"prim": "box", "size": [x[1] - x[0], y[1] - y[0], z[1] - z[0]]}, "at": [(x[0] + x[1]) / 2, (y[0] + y[1]) / 2, (z[0] + z[1]) / 2]}


def pier(d, wall=48.0, half=43.5, tip=8.0, core=17.0, haunch=13.0):
    """open a pocket at each end of the socket block between two ribs, taper the plate to its outer edges and the block to its foot"""
    ops = [{"op": "cut", "tree": pocket((-half, half), sorted((m * wall, m * 100)), (-110, -29), 4)} for m in (-1, 1)]
    ops += [{"op": "cut", "tree": pocket(sorted((k * core, k * half)), sorted((m * wall, m * 100)), (-60, -18.5), 4)} for m in (-1, 1) for k in (-1, 1)]       # not under the gasket groove
    ops += [{"op": "cut", "tree": along_y([[m * x, z] for x, z in ((70, -18.6), (119, -tip + .1), (119, -19), (70, -19))], -80, 80)} for m in (-1, 1)]
    ops += [{"op": "cut", "tree": along_y([[m * x, z] for x, z in ((54.6, -38), (46.5, -76), (60, -76), (60, -38))], -80, 80)} for m in (-1, 1)]
    arc = [(54.5 + haunch - haunch * math.cos(math.radians(t)), -18.5 - haunch + haunch * math.sin(math.radians(t))) for t in range(0, 91, 5)]
    ops += [{"op": "add", "tree": along_y([[m * x, z] for x, z in [(53, -18.5 - haunch)] + arc + [(54.5 + haunch, -17.5), (53, -17.5)]], -75, 75)} for m in (-1, 1)]
    return "step_edit", {"step": "start.step", "ops": ops}


def window(u, v, r):
    return rounded([(u[0], v[0], r), (u[1], v[0], r), (u[1], v[1], r), (u[0], v[1], r)])


def payload(d):
    """windows through the wall leg either side of the gusset and round the screws, the free edge of the module leg trimmed"""
    wins = [((-10, 27.2), (-60, -6), 4), ((11.5, 27.2), (-1, 34), 4), ((37, 56), (-18.5, -1.5), 4)]
    ops = [{"op": "cut", "tree": along_x(window(*w), -5, 15)} for w in wins]
    ops.append({"op": "cut", "tree": {"prim": "box", "size": [10, 80, 20], "at": [37.8, 34, 42]}})
    ops += [{"op": "cut", "tree": {"prim": "extrude", "outline": window((10, 20), y, 4), "h": 20, "at": [0, 0, 35]}} for y in ((12, 27), (37, 55))]
    return "step_edit", {"step": "start.step", "ops": ops}


def along_z(outline, z0, z1):
    return {"prim": "extrude", "outline": outline, "h": z1 - z0, "at": [0, 0, z0]}


def towbar(d):
    """cut the plate's back corners to the line from chain eye to tongue bolt, square its back edge, slot the block along its neutral plane, pocket the plate between the tongue bolts"""
    ops = [{"op": "cut", "tree": along_z([[x, m * y] for x, y in ((-41, 83.5), (-138, 42.5), (-170, 42.5), (-170, 120), (-41, 120))], -40, 40)} for m in (-1, 1)]
    back = [(-137.5, 60, 0), (-137.5, 22, 4), (-127, 15, 8), (-127, -15, 8), (-137.5, -22, 4), (-137.5, -60, 0), (-190, -60, 0), (-190, 60, 0)]
    ops.append({"op": "cut", "tree": along_z(rounded(back), -40, 40)})
    ops.append({"op": "cut", "tree": along_z(window((-70, -45), (-9, 9), 8), -60, 60)})
    ops += [{"op": "cut", "tree": pocket((-150, -101), (-11, 11), sorted((m * 3, m * 40)), 4)} for m in (-1, 1)]
    ops += [{"op": "cut", "tree": along_z([[x, m * y] for x, y in rounded([(-40, 23, 0), (-34, 19.5, 12), (30, 19.5, 0), (30, 30, 0), (-40, 30, 0)])], *z)} for m in (-1, 1) for z in ((-40, -15), (15, 40))]
    ops += [{"op": "cut", "tree": {"prim": "box", "size": [10, 60, 30], "at": [-84.5, 0, k * 28.2]}} for k in (-1, 1)]
    return "step_edit", {"step": "start.step", "ops": ops}


def battery(d, t=9.0):
    """thin the shelf at its root, taper it from below to the 6 mm the screws grip, open the flange between its bolts"""
    under = rounded([(12.03, -20, 0), (12.03, -t, 3), (62, -t, 0), (110, -6, 0), (270, -6, 0), (270, -20, 0)])
    ops = [{"op": "cut", "tree": along_y(under, -90, 90)}]
    ops += [{"op": "cut", "tree": along_x(window(sorted((m * 5, m * 50)), (-130, -32), 6), -5, 15.5)} for m in (-1, 1)]
    return "step_edit", {"step": "start.step", "ops": ops}


def liftarm(d):
    """hollow the tip block round its pin boss and the heel block, window the box's side plates, slot its top and bottom plates more towards the tip (the moment there is half that at the knee)"""
    box = lambda x, y, z: {"prim": "box", "size": [x[1] - x[0], y[1] - y[0], z[1] - z[0]], "at": [(x[0] + x[1]) / 2, (y[0] + y[1]) / 2, (z[0] + z[1]) / 2]}
    boss = {"prim": "cylinder", "r": 16, "h": 80, "centre": True, "rot": [90, 0, 0], "at": [400, 0, -70]}
    ops = [{"op": "cut", "tree": {"op": "cut", "items": [box((384, 428), (-21, 21), (-107, -44)), boss]}}]
    ops.append({"op": "cut", "tree": box((-20, 24), (-22, 22), (-70, -38))})
    for x in (100, 184, 236, 288, 340):
        ops.append({"op": "cut", "tree": along_y(window((x - 20, x + 20), (-70, -47), 6), -40, 40)})
    for (x0, x1), w, z in (((110, 225), 14, (-45, -30)), ((235, 366), 26, (-45, -30)), ((175, 225), 14, (-85, -73)), ((235, 366), 26, (-85, -73))):
        ops.append({"op": "cut", "tree": along_z(window((x0, x1), (-w / 2, w / 2), w / 2 - .5), *z)})
    return "step_edit", {"step": "start.step", "ops": ops}


JOBS = {"lightweight-platform-lift-arm": liftarm, "lightweight-battery-shelf-bracket": battery, "lightweight-tow-bar-apex-coupler": towbar, "lightweight-crank-arm": crank, "lightweight-mate-line-pier-head": pier, "lightweight-payload-module-mount": payload}


# ------------------------------------------------------------------------------------------------------- running
def folder(data, task):
    e = os.path.join(data, "tasks", task, "environment")
    return e, next(x for x in sorted(os.listdir(e)) if os.path.isdir(os.path.join(e, x)) and x != "cadbench")


def pack(d):
    data = open(os.path.join(d, "answer.step"), "rb").read()
    open(os.path.join(d, "submission.py"), "w").write(SUBMISSION % base64.b64encode(zlib.compress(data, 9)).decode())


def make(data, task, py, out):
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    env, _ = folder(data, task)
    d = os.path.join(out, task)
    os.makedirs(d, exist_ok=True)
    for f in ("answer.step", "submission.py"):           # a failed job must not leave the last answer standing
        if os.path.exists(os.path.join(d, f)):
            os.remove(os.path.join(d, f))
    if task.startswith("lightweight-") and not os.path.exists(os.path.join(d, "start.step")):
        code = "import sys; sys.path[:0] = [sys.argv[1]]; import submission as s; from cadbench.geometry.io import to_occ_shape, write_step; write_step(to_occ_shape(s.build(dict(s.PARAMS_DEFAULT))), sys.argv[2])"
        subprocess.run([py, "-c", code, env, os.path.join(d, "start.step")], check=True, stdout=subprocess.DEVNULL)
    verb, job = JOBS[task](d)
    json.dump(job, open(os.path.join(d, "job.json"), "w"), indent=1)
    r = run_verb("cad", verb, VERBS[verb], {**job, "_dir": d}, os.path.join(d, "phlasma"), echo=False)
    print(task, "PHLASMA", verb, r["status"], r.get("failed_checks", ""), r.get("error", ""), r.get("metrics", ""), flush=True)
    if r.get("outputs", {}).get("step"):
        shutil.copy(r["outputs"]["step"], os.path.join(d, "answer.step"))
        pack(d)
    return r["status"]


def check(data, task, py, out):
    """check.py has /app/<folder> and /opt/cadbench written into it: link both to the task's files first (see docs/benchmarks/engineering_benchmarks.md)"""
    log = os.path.join(out, task, "check.txt")
    with open(log, "w") as f:
        subprocess.run([py, f"/app/{folder(data, task)[1]}/check.py", os.path.join(out, task, "submission.py")], stdout=f, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONPATH": "/opt/cadbench"})
    print(open(log).read()[-6000:])


def grade(data, task, py, out, harness=""):
    """the command of the task's own tests/test.sh, without its container; then feasible and reward from the harness's guardrail.py, called as its score.py calls it"""
    t, d = os.path.abspath(os.path.join(data, "tasks", task, "tests")), os.path.join(out, task)
    v = os.path.join(d, "verifier")
    shutil.rmtree(v, ignore_errors=True)
    os.makedirs(v)
    with open(os.path.join(v, "verify.stdout.txt"), "w") as so, open(os.path.join(v, "verify.stderr.txt"), "w") as se:
        subprocess.run([py, "-m", "cadbench.cli", "verify-physics", "--submission", os.path.join(d, "submission.py"), "--requirements", os.path.join(t, "requirements.json"), "--reference", os.path.join(t, "reference.json"),
                        "--out", os.path.join(v, "reward.json"), "--report-dir", v, "--timeout-s", "900", "--memory-mb", "8192"], cwd=v, stdout=so, stderr=se, env={**os.environ, "PYTHONPATH": t})
    code = ("import json, sys; from cadagentbench.guardrail import task_guardrail_score as g; r = json.load(open(sys.argv[1])); "
            "print(json.dumps({**g(r, sys.argv[3], requirements=json.load(open(sys.argv[2]))), 'mass_g': r.get('mass_g'), 'safety_factor_min_visible': r.get('safety_factor_min_visible'), 'safety_factor_min_held_out': r.get('safety_factor_min_held_out')}, default=str))")
    r = subprocess.run([py, "-c", code, os.path.join(v, "reward.json"), os.path.join(t, "requirements.json"), "revision" if task.startswith("lightweight-") else "design"], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": harness})
    open(os.path.join(v, "score.json"), "w").write(r.stdout)
    print(task, (r.stdout or r.stderr)[-3000:], flush=True)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--data", required=True)
    a.add_argument("--grader-python", default=sys.executable)
    a.add_argument("--out", required=True)
    a.add_argument("--only", nargs="*", default=[])
    a.add_argument("--stage", nargs="*", default=["make", "check"])
    a.add_argument("--harness", default="", help="clone of github.com/cadagentbench/cadagentbench, for the grade stage")
    o = a.parse_args()
    for t in SAMPLE:
        if o.only and not any(w in t for w in o.only):
            continue
        if t not in JOBS:
            print(t, "no answer")
            continue
        for st in o.stage:
            args = (o.data, t, o.grader_python, os.path.abspath(o.out))
            r = grade(*args, o.harness) if st == "grade" else {"make": make, "check": check}[st](*args)
            if st == "make" and r not in ("ok", "check_failed"):
                break


if __name__ == "__main__":
    main()
