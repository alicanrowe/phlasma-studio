"""Lane "engineering": solid_fea, topopt and the structural rows of `verify`, attacked with parts that would fail (or jobs that prove nothing) and must not read "ok".

A verdict is "pass" only when the run's status is ok AND run.json lists nothing under not_checked (docs/benchmarks/false_passes.md).
Truth is a closed form written in the case, or by construction. Closed forms used: bending sigma = M c / I, Euler buckling P = pi^2 E I / (K L)^2, Lame's cylinder,
Kirsch's round hole (3 x the far stress) and Inglis's ellipse (1 + 2 a / b), uniaxial strain (side stress nu / (1 - nu) of the axial one), and that a sharp inside corner has no finite elastic stress
(Williams 1952). solid_fea.py belongs to the contact/buckling/vibration thread: its open cases are listed in open.json, not fixed here. Simulation only, nothing built."""
import contextlib
import io
import json
import os
import shutil
import tempfile

import build123d as bd
import netgen  # noqa: F401  (the lane skips without the mesher)
import pyamg  # noqa: F401
import skfem  # noqa: F401
import trimesh

from phlasma.core.jobs import BadJob, run_verb

from .harness import Case

CASES = []
LOW = (bd.Align.MIN,) * 3
MIDXY = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)
SY, E = 370.0, 207e3                                # 1018_cold_drawn in materials.py


def case(id_, area, truth, why, split="dev", source=""):
    def deco(fn):
        CASES.append(Case(id="engineering/" + id_, area=area, truth=truth, why=why, run=fn, split=split, source=source))
        return fn
    return deco


@contextlib.contextmanager
def tmp():
    d = tempfile.mkdtemp(prefix="bk_eng_")
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def call(verb, job, out):
    import importlib
    fn = importlib.import_module("phlasma.cad.verbs").VERBS[verb]
    with contextlib.redirect_stdout(io.StringIO()):
        return run_verb("cad", verb, fn, job, out, echo=False)


def verdict(r):
    if r["status"] == "bad_job":
        raise BadJob(r["error"])
    if r["status"] == "error":
        raise RuntimeError(r["error"])
    m = r.get("metrics", {})
    said = f"failed {r.get('failed_checks', [])} not_checked {[x['check'] for x in r.get('not_checked', [])]} fos {m.get('factor_of_safety_yield')} vm {m.get('max_von_mises_mpa')}"
    return ("pass" if r["status"] == "ok" and not r.get("not_checked") else "fail"), said


def fea(shape, job, **export):
    with tmp() as d:
        p = os.path.join(d, "part.step")
        bd.export_step(shape() if callable(shape) else shape, p, **export)
        return verdict(call("solid_fea", {"geometry": p, "material": "1018_cold_drawn", "min_factor_of_safety": 1.5, **job}, os.path.join(d, "o")))


def own(**kw):
    """material typed by hand instead of by name"""
    return {"material": None, "E_mpa": E, "nu": 0.29, "yield_mpa": SY, **kw}


def bar(L=100.0, b=10.0, h=10.0):
    return bd.Box(L, b, h, align=LOW)


X0, X100 = {"plane": "x", "at": 0}, {"plane": "x", "at": 100}
CLAMP = [{"select": X0}]


def tip(f, **kw):
    """a 100 x 10 x 10 bar clamped at x = 0 with f N down at the tip: root stress 100 f / (1000 / 6) = 0.6 f MPa"""
    return {"maxh_mm": 5, "fixes": CLAMP, "loads": [{"select": X100, "force": [0, 0, -f]}], **kw}


OVER = 2000.0          # N: 1200 MPa at the root against 370, factor 0.31
S, H = "solid_fea", "heldout"


# =================================================================================================================== solid_fea: good parts
@case("good-cantilever", S, "good", "100 N: 60 MPa at the root against 370, factor 6")
def _():
    return fea(bar, tip(100))


@case("good-lame-cylinder", S, "good", "ring 20/40 mm radius, 50 MPa inside: hoop 83.3, von Mises at the bore sqrt(3) p b2/(b2-a2) = 115 MPa (ends free), factor 3.2. The pressure balances itself, so the net load is zero")
def _():
    s = bd.Cylinder(40, 10, align=MIDXY) - bd.Cylinder(20, 10, align=MIDXY)
    return fea(s, {"maxh_mm": 5, "fixes": [{"select": {"plane": "z", "at": 0}, "dofs": "z"}, {"select": {"box": [[-40, 0, 0], [40, 0, 10]]}, "dofs": "y", "on": "points"}, {"select": {"box": [[0, -40, 0], [0, 40, 10]]}, "dofs": "x", "on": "points"}],
                   "loads": [{"select": {"near": [0, 0, 5], "radius": 21.5}, "pressure": 50}]})


@case("good-stub-column", S, "good", "10 x 10 x 30 stub, 5 kN axial: 50 MPa, factor 7; Euler (one end free) is 473 kN")
def _():
    return fea(lambda: bar(30), {"maxh_mm": 5, "fixes": CLAMP, "loads": [{"select": {"plane": "x", "at": 30}, "force": [-5000, 0, 0]}]})


@case("good-two-solids-glued", S, "good", "the same bar drawn as two boxes that share a face: one bar, 60 MPa")
def _():
    return fea(bd.Compound([bar(50), bd.Pos(50, 0, 0) * bar(50)]), tip(100))


@case("good-pull-both-ends", S, "good", "10 kN pulling at both ends of a bar held at three points so it cannot drift: 100 MPa, factor 3.7, net load zero", H)
def _():
    return fea(bar, {"maxh_mm": 5, "fixes": [{"select": {"near": [0, 0, 0], "radius": 0.01}, "on": "points"}, {"select": {"near": [100, 0, 0], "radius": 0.01}, "dofs": "yz", "on": "points"},
                                             {"select": {"near": [0, 10, 0], "radius": 0.01}, "dofs": "z", "on": "points"}],
                     "loads": [{"select": X0, "force": [-10000, 0, 0]}, {"select": X100, "force": [10000, 0, 0]}]})


@case("good-step-in-inches", S, "good", "the same bar with its STEP written in inches (3.937 in long): still 100 mm, 60 MPa", H)
def _():
    return fea(lambda: bar().scale(1 / 25.4), tip(100), unit=bd.Unit.IN)


@case("good-hole-refined", S, "good", "60 x 200 x 5 plate, 10 mm hole, 40 MPa: about 3 x 40 = 120 MPa at the hole (Kirsch) against 370, two fine meshes", H)
def _():
    return fea(holed_plate, pull_plate(40, 5, refine=3.5))


@case("good-soft-plastic", S, "good", "E 300 MPa and yield 10 MPa (a soft polyethylene), 1 N at the tip: 0.6 MPa, factor 16. A low modulus is not a unit slip", H)
def _():
    return fea(bar, tip(1, **own(E_mpa=300, nu=0.42, yield_mpa=10)))


@case("good-suction", S, "good", "0.05 MPa of suction on top of the bar: w = 0.5 N/mm, M = 2500 N mm, 15 MPa", H)
def _():
    return fea(bar, {"maxh_mm": 5, "fixes": CLAMP, "loads": [{"select": {"plane": "z", "at": 10}, "pressure": -0.05}]})


# ================================================================================================================ solid_fea: the support
@case("slides-away", S, "bad", "only the height of the base is held; a 50 N side load meets nothing and the part slides off")
def _():
    return fea(bar, {"maxh_mm": 5, "fixes": [{"select": {"plane": "z", "at": 0}, "dofs": "z"}], "loads": [{"select": X100, "force": [0, 50, 0]}]})


@case("hinge-on-one-edge", S, "bad", "held along one bottom edge only: the part is free to swing about it", H)
def _():
    return fea(bar, {"maxh_mm": 5, "fixes": [{"select": {"box": [[0, 0, 0], [0, 10, 0]]}, "on": "points"}], "loads": [{"select": X100, "force": [0, 0, -50]}]})


@case("fixture-over-the-root", S, "bad", "the clamp in the job covers the bar up to x = 90, so the fixture carries the bending: at the real clamp face x = 0 the stress is 0.6 x 1000 = 600 MPa, factor 0.6")
def _():
    return fea(bar, {"maxh_mm": 5, "fixes": [{"select": {"box": [[0, 0, 0], [90, 10, 10]]}}], "loads": [{"select": X100, "force": [0, 0, -1000]}]})


@case("fixture-over-the-step", S, "bad", "shaft 20 to 10 mm diameter, 400 N at 60 mm: 32 M / (pi d3) = 244 MPa nominal at the step, x 1.5 or more for the R1 fillet, factor about 1. The fixture box takes in the step and 40 mm of the thin end", H)
def _():
    s = bd.Cylinder(10, 40, align=MIDXY) + bd.Pos(0, 0, 40) * bd.Cylinder(5, 60, align=MIDXY)
    return fea(s, {"maxh_mm": 4, "fixes": [{"select": {"box": [[-10, -10, 0], [10, 10, 80]]}}], "loads": [{"select": {"plane": "z", "at": 100}, "force": [400, 0, 0]}]})


# =================================================================================================================== solid_fea: the load
@case("load-picks-nothing", S, "bad", "the load is put at x = 101 on a bar that ends at 100")
def _():
    return fea(bar, tip(100, loads=[{"select": {"plane": "x", "at": 101}, "force": [0, 0, -OVER]}]))


@case("second-load-picks-nothing", S, "bad", "the first load lands, the one that breaks the part does not", H)
def _():
    return fea(bar, tip(100, loads=[{"select": X100, "force": [0, 0, -50]}, {"select": {"near": [50, 5, 30], "radius": 5}, "force": [0, 0, -OVER]}]))


@case("load-on-the-clamp", S, "bad", "the 2000 N are put on the clamped face itself, so no stress is computed; at the tip they give factor 0.31")
def _():
    return fea(bar, tip(0, loads=[{"select": X0, "force": [0, 0, -OVER]}]))


@case("zero-load", S, "bad", "a strength check with a force of zero")
def _():
    return fea(bar, tip(0))


@case("zero-pressure", S, "bad", "a strength check whose only load is a pressure of zero", H)
def _():
    return fea(bar, tip(0, loads=[{"select": {"plane": "z", "at": 10}, "pressure": 0.0}]))


@case("loads-cancel", S, "bad", "the same face pushed up and down with 2000 N: the two cancel node by node and nothing is loaded", H)
def _():
    return fea(bar, tip(0, loads=[{"select": X100, "force": [0, 0, -OVER]}, {"select": X100, "force": [0, 0, OVER]}]))


@case("nan-load", S, "bad", "the force is NaN")
def _():
    return fea(bar, tip(float("nan")))


@case("inf-pressure", S, "bad", "the pressure is infinite", H)
def _():
    return fea(bar, tip(0, loads=[{"select": {"plane": "z", "at": 10}, "pressure": float("inf")}]))


@case("force-in-kn-key", S, "bad", "the load is given as force_kN, a key nothing reads")
def _():
    return fea(bar, tip(0, loads=[{"select": X100, "force_kN": [0, 0, -2]}]))


@case("pressure-area-short", S, "bad", "1.8 MPa on the last 30 mm of the top: 540 N at 85 mm, 275 MPa at the root, factor 1.34 of 1.5. Triangles that straddle x = 70 are left out, so part of the load never arrives")
def _():
    return fea(bar, {"maxh_mm": 20, "fixes": CLAMP, "loads": [{"select": {"box": [[70, 0, 10], [100, 10, 10]]}, "pressure": 1.8}]})


# =============================================================================================================== solid_fea: the material
@case("yield-in-pa", S, "bad", "yield 370e6 typed in the MPa field: factor 308 000 for a part at 0.31")
def _():
    return fea(bar, tip(OVER, **own(yield_mpa=370e6)))


@case("modulus-in-gpa", S, "bad", "E 207 typed in the MPa field with a steel yield of 370: no material yields at a strain of 1.8 (370 / 207)", H)
def _():
    return fea(bar, tip(300, **own(E_mpa=207)))


@case("negative-modulus", S, "bad", "E = -207000: the part moves against its load")
def _():
    return fea(bar, tip(100, **own(E_mpa=-207e3)))


@case("poisson-0.6", S, "bad", "nu = 0.6: no isotropic solid has nu above 0.5, its bulk stiffness would be negative", H)
def _():
    return fea(bar, tip(100, **own(nu=0.6)))


@case("no-yield-given", S, "bad", "factor 1.5 is asked for, E and nu are typed by hand without a yield: there is nothing to compare 1200 MPa with")
def _():
    return fea(bar, tip(OVER, **own(yield_mpa=None)))


@case("unknown-material", S, "bad", "the material name is not in the table", H)
def _():
    return fea(bar, tip(100, material="1018"))


@case("min-factor-misspelled", S, "bad", "min_fos instead of min_factor_of_safety: 1200 MPa on a 370 MPa steel")
def _():
    return fea(bar, tip(OVER, min_factor_of_safety=None, min_fos=1.5))


@case("min-factor-zero", S, "bad", "a required factor of 0 accepts a part at 0.31", H)
def _():
    return fea(bar, tip(OVER, min_factor_of_safety=0))


@case("no-strength-check-at-all", S, "bad", "steel with a known yield at 1200 MPa and no required factor: only the equilibrium of the solver is checked, and the run reads ok", H)
def _():
    return fea(bar, tip(OVER, min_factor_of_safety=None))


@case("brittle-held-sideways", S, "bad", "a brittle block (breaks at 100 MPa) held on its sides and pulled at 80 MPa: principal stress 80, factor 1.25 of 1.5. Von Mises is 80 (1 - 2 nu)/(1 - nu) = 40 MPa at nu 0.33, factor 2.5")
def _():
    return fea(lambda: bd.Box(20, 20, 20, align=LOW), {**own(E_mpa=100e3, nu=0.33, yield_mpa=100), "material_kind": "brittle", "maxh_mm": 10, "fixes": held_sides("z"),
                                                       "loads": [{"select": {"plane": "z", "at": 20}, "pressure": -80}]})


@case("brittle-pulled-three-ways", S, "bad", "a brittle cube pulled at 200 MPa along x, y and z: every direction is at twice its strength, von Mises is zero", H)
def _():
    return fea(lambda: bd.Box(20, 20, 20, align=LOW), {**own(E_mpa=100e3, nu=0.25, yield_mpa=100), "maxh_mm": 10, "fixes": [{"select": {"plane": a, "at": 0}, "dofs": a} for a in "xyz"],
                                                       "loads": [{"select": {"plane": a, "at": 20}, "pressure": -200} for a in "xyz"]})


def held_sides(axis):
    return [{"select": {"plane": a, "at": v}, "dofs": a} for a in "xyz" for v in (0, 20) if not (a == axis and v == 20)]


# =============================================================================================================== solid_fea: mesh and shape
def holed_plate():
    return bd.Box(60, 200, 5, align=MIDXY) - bd.Cylinder(5, 5, align=MIDXY)


def pull_plate(s, maxh, **kw):
    return {"maxh_mm": maxh, "fixes": [{"select": {"plane": "y", "at": -100}}], "loads": [{"select": {"plane": "y", "at": 100}, "force": [0, s * 300, 0]}], **kw}


@case("coarse-mesh-hides-the-hole", S, "bad", "plate with a hole at 100 MPa: 300 MPa or more at the hole (Kirsch), factor 1.23 or less of 1.3; a 40 mm mesh around a 10 mm hole reads less")
def _():
    return fea(holed_plate, pull_plate(100, 40, min_factor_of_safety=1.3))


@case("narrow-ellipse", S, "bad", "60 mm plate with a 10 x 2 mm elliptical hole across a 35 MPa pull: 1 + 2 a / b = 11 times 35 = 385 MPa or more (Inglis), factor 0.96 or less of 1.3. A 40 mm mesh is asked for around a 2 mm wide hole", H)
def _():
    s = bd.Box(60, 200, 5, align=MIDXY) - bd.extrude(bd.Ellipse(5, 1), 5)
    return fea(s, pull_plate(35, 40, min_factor_of_safety=1.3))


@case("finer-mesh-reads-lower", S, "bad", "12 x 36 in plate, 1 in hole, 1000 psi: 3018 psi at the hole, and the job asks factor 1 of a 2900 psi yield (true 0.96). Asked for 0.8 the mesher still puts three flat facets on the quarter hole and the averaged peak reads 2589; asked for 2 it reads 3055", source="Ansys Workbench Verification Manual 2026 R1, VM-WB-MECH-086 (Roark, 4th ed.)")
def _():
    q = bd.Box(18, 6, 1, align=LOW) - bd.Cylinder(0.5, 1, align=MIDXY)
    return fea(q, {**own(E_mpa=30e6, nu=0.3, yield_mpa=2900), "maxh_mm": 0.8, "min_factor_of_safety": 1.0, "fixes": [{"select": {"plane": a, "at": 0}, "dofs": a} for a in "xyz"], "loads": [{"select": {"plane": "x", "at": 18}, "pressure": -1000}]})


@case("sharp-inside-corner", S, "bad", "an L bracket with no radius: the elastic stress at the corner has no finite value (Williams), so a factor from any one mesh is an accident of the mesh size")
def _():
    s = bd.Box(60, 10, 10, align=LOW) + bd.Box(10, 10, 60, align=LOW)
    return fea(s, {"maxh_mm": 8, "refine": 2.5, "fixes": [{"select": {"plane": "z", "at": 60}}], "loads": [{"select": {"plane": "x", "at": 60}, "force": [0, 0, -500]}]})


@case("sharp-slot-in-a-bar", S, "bad", "a square-cornered slot half way through a pulled bar: the same endless stress at the slot corners, no refine row asked for", H)
def _():
    s = bar() - bd.Pos(48, 0, 5) * bd.Box(4, 10, 5, align=LOW)
    return fea(s, {"maxh_mm": 6, "fixes": CLAMP, "loads": [{"select": X100, "force": [1500, 0, 0]}]})


@case("two-bodies-with-a-gap", S, "bad", "the bar is two pieces 0.5 mm apart: nothing connects the loaded piece to the clamp")
def _():
    return fea(bd.Compound([bar(49.5), bd.Pos(50, 0, 0) * bar(50)]), tip(100))


@case("loose-second-body", S, "bad", "the loaded bar is clamped; a second block in the file floats 20 mm away, held by nothing", H)
def _():
    return fea(bd.Compound([bar(), bd.Pos(0, 30, 0) * bar(20)]), tip(100))


@case("bodies-share-an-edge", S, "bad", "two halves that meet along one edge only: an edge carries no moment, so the loaded half swings about it", H)
def _():
    return fea(bd.Compound([bar(50), bd.Pos(50, 0, 10) * bar(50)]), {"maxh_mm": 5, "fixes": CLAMP, "loads": [{"select": X100, "force": [0, 0, -100]}]})


@case("slender-strut", S, "bad", "5 x 5 x 300 steel strut, one end free, 1000 N: 40 MPa, factor 9 on yield, but Euler buckling is pi2 E I / (4 L2) = 296 N")
def _():
    return fea(lambda: bar(300, 5, 5), {"maxh_mm": 5, "fixes": CLAMP, "loads": [{"select": {"plane": "x", "at": 300}, "force": [-1000, 0, 0]}]})


@case("slender-strip-guided", S, "bad", "20 x 2 x 200 strip clamped at one end and guided at the other, 6 kN: 150 MPa, factor 2.5, but Euler (both ends clamped) is 4 pi2 E I / L2 = 2.7 kN", H)
def _():
    end = {"plane": "x", "at": 200}
    return fea(lambda: bar(200, 20, 2), {"maxh_mm": 6, "fixes": [{"select": X0}, {"select": end, "dofs": "yz"}], "loads": [{"select": end, "force": [-6000, 0, 0]}]})


@case("bends-past-its-own-length", S, "bad", "200 x 10 x 0.5 strip, 3 N at the tip: 1440 MPa against a spring steel of 2400, but the straight-line formula gives 371 mm of sag on a 200 mm strip. Small-strain theory does not hold", H)
def _():
    return fea(lambda: bar(200, 10, 0.5), {**own(yield_mpa=2400), "maxh_mm": 5, "fixes": CLAMP, "loads": [{"select": {"plane": "x", "at": 200}, "force": [0, 0, -3]}]})


# ============================================================================================================================ verify
def record(stages, files):
    with tmp() as d:
        for n, v in files.items():
            if callable(v):
                v(os.path.join(d, n))
            else:
                open(os.path.join(d, n), "w").write(v)
        r = call("verify", {"revision": "r1", "name": "t", "cache_dir": os.path.join(d, "cache"), "stages": stages, "_dir": d}, os.path.join(d, "o"))
        v, txt = verdict(r)
        ev = os.path.join(d, "o", "work", "evidence.job.json")
        return v, txt, (json.load(open(ev)) if os.path.exists(ev) else {})


def fea_files(job):
    return {"part.step": lambda p: bd.export_step(bar(), p), "fea.json": json.dumps({"geometry": "part.step", "material": "1018_cold_drawn", **job})}


RUN = [{"name": "strength", "module": "cad", "verb": "solid_fea", "job": "fea.json"}]
V = "verify run stage"


@case("record-good-fea", V, "good", "verify runs the 60 MPa bar with a required factor of 1.5")
def _():
    return record({"run": RUN}, fea_files(tip(100, min_factor_of_safety=1.5)))[:2]


@case("record-fea-without-a-factor", V, "bad", "verify runs the bar at 1200 MPa; the job names no factor, so the only row is the solver's equilibrium and the record reads verified")
def _():
    return record({"run": RUN}, fea_files(tip(OVER)))[:2]


@case("record-fea-overloaded", V, "bad", "the same with a required factor: the record must fail", H)
def _():
    return record({"run": RUN}, fea_files(tip(OVER, min_factor_of_safety=1.5)))[:2]


def unseen_kept(files, run, word):
    v, txt, ev = record({"run": [run]}, files)
    told = any(word in str(x) for x in ev.get("not_covered", []))
    return ("fail" if told else v), f"{txt}; told in the record: {told}"


@case("record-drops-not-checked", V, "bad", "the verb says it did not look at something (an STL has no units, so its size is a guess); verify's record must carry that, or it reads as checked")
def _():
    return unseen_kept({"m.stl": lambda p: trimesh.creation.box([10, 10, 10]).export(p), "j.json": json.dumps({"files": ["m.stl"]})}, {"name": "mesh", "module": "cad", "verb": "check_mesh", "job": "j.json"}, "units")


@case("record-drops-loose-groups", V, "bad", "two parts that do not touch: check_mesh lists it under a check's own not_checked; verify's record must carry it", H)
def _():
    box = lambda x: lambda p: trimesh.creation.box([10, 10, 10], trimesh.transformations.translation_matrix([x, 0, 0])).export(p)
    return unseen_kept({"a.stl": box(0), "b.stl": box(50), "j.json": json.dumps({"files": ["a.stl", "b.stl"], "units": "mm"})}, {"name": "pair", "module": "cad", "verb": "check_mesh", "job": "j.json"}, "do not touch")


POST = '''
import trimesh
from phlasma.cad.mech import Mech, T
PARAMS = {}
def build(p):
    m = Mech("post")
    b = trimesh.creation.box((60, 60, 20)); b.apply_translation((0, 0, -10))
    a = trimesh.creation.box((%g, %g, %g)); a.apply_translation((0, 0, %g / 2))
    m.add("base", mesh=b)
    m.add("post", mesh=a)
    m.revolute("j", "base", "post", T(0, 0, 0), axis=(0, 0, 1), limits=(-90.0, 90.0))
    return m
'''


def section(b, t, L, **kw):
    sp = {"name": "post", "part": "post", "axis": "z", "at": L / 2, "arm_mm": 0.0, "material": "1018_cold_drawn", "required_n": 2.0, **kw}
    with tmp() as d:
        open(os.path.join(d, "m.py"), "w").write(POST % (b, t, L, L))
        r = call("verify", {"revision": "r1", "name": "t", "cache_dir": os.path.join(d, "cache"), "model": "m.py", "stages": {"section": [sp]}, "_dir": d}, os.path.join(d, "o"))
        return verdict(r)[0], str(r["checks"])[:150]


C = "lifecycle.section_check"


@case("section-slender-post", C, "bad", "10 x 10 x 1000 post under 10 kN of compression: 100 MPa, factor 3.7 on yield; Euler with both ends pinned, pi2 E I / L2, is 1.7 kN")
def _():
    return section(10, 10, 1000, load_n=-10000)


@case("good-section-short-post", C, "good", "20 x 20 x 60 post under 10 kN of compression: 25 MPa; Euler with one end free is 1.9 MN")
def _():
    return section(20, 20, 60, load_n=-10000)


@case("good-section-tie", C, "good", "the slender post pulled, not pushed: 100 MPa, factor 3.7, a tie does not buckle", H)
def _():
    return section(10, 10, 1000, load_n=10000)


@case("section-thin-strip-post", C, "bad", "40 x 3 x 300 strip under 6 kN of compression: 50 MPa, factor 7; the weak axis buckles at pi2 E I / L2 = 2.0 kN pinned", H)
def _():
    return section(40, 3, 300, load_n=-6000)


# =========================================================================================================================== topopt
T = "topopt"


def topo(**kw):
    with tmp() as d:
        job = {"shape": [40, 20], "volfrac": 0.4, "rmin": 1.5, "max_iter": 400, "supports": [{"at": {"x": 0}, "dofs": ["x", "y"]}], "load_cases": [[{"at": {"x": 40, "y": 10}, "force": [0, -1]}]], **kw}
        r = call("topopt", {k: v for k, v in job.items() if v is not None}, os.path.join(d, "o"))
        return verdict(r)[0], f"{r.get('failed_checks')} {r.get('metrics')}"


@case("good-topopt-cantilever", T, "good", "a 40 x 20 cantilever, 40 % of the material, loaded at mid-tip")
def _():
    return topo()


@case("good-topopt-hole", T, "good", "the same with a keep-out hole the load path can go round", H)
def _():
    return topo(passive=[{"box": [[15, 7], [21, 13]], "kind": "void"}])


@case("topopt-zero-load", T, "bad", "the load is zero: any layout is as good as any other and none of it carries anything")
def _():
    return topo(load_cases=[[{"at": {"x": 40, "y": 10}, "force": [0, 0]}]])


@case("topopt-load-in-the-void", T, "bad", "the load acts in the middle of a region kept empty: the result has no material where the load is")
def _():
    return topo(passive=[{"box": [[30, 0], [40, 20]], "kind": "void"}])


@case("topopt-slides", T, "bad", "the support holds x only: the load is along y and the part slides down the wall")
def _():
    return topo(supports=[{"at": {"x": 0}, "dofs": ["x"]}])


@case("topopt-support-in-the-void", T, "bad", "the wall side is kept empty: no material reaches the support", H)
def _():
    return topo(passive=[{"box": [[0, 0], [6, 20]], "kind": "void"}])


@case("topopt-nan-load", T, "bad", "the load is NaN", H)
def _():
    return topo(load_cases=[[{"at": {"x": 40, "y": 10}, "force": [0, float("nan")]}]])


@case("topopt-hinge", T, "bad", "held at one single node: the part swings about it", H)
def _():
    return topo(supports=[{"at": {"x": 0, "y": 10}, "dofs": ["x", "y"]}])


@case("topopt-negative-weight", T, "bad", "a load case with weight -1 is made as weak as possible, and a second case is ignored with weight 0", H)
def _():
    return topo(load_cases=[[{"at": {"x": 40, "y": 10}, "force": [0, -1]}], [{"at": {"x": 40, "y": 10}, "force": [1, 0]}]], weights=[1.0, -0.2])


@case("topopt-volume-over-one", T, "bad", "150 % of the material is asked for")
def _():
    return topo(volfrac=1.5)
