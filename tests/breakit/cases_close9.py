"""Lane `close9`: siblings of nine wrong parts that were still accepted on 1 Jan 2027, written and frozen before their fixes.

For each of the nine: at least two new bad cases with the same cause in another shape, and two sound ones beside them that a hasty limit would reject.
Truth is by construction (the dimensions are in the case). As in the geometry lane, a bad case also counts as caught ("refused") when run.json says under
`not_checked`, by the check's own name, that this was not judged. Simulation only, nothing built."""
import json
import math
import os
import tempfile

import numpy as np
import OCP  # noqa: F401
import build123d as bd  # noqa: F401
import manifold3d  # noqa: F401  (the lane skips without the CAD extra)
import trimesh

from tests.breakit.cases_geometry import CIRC, P, PL, RECT, SHEET, box, cut, go
from tests.breakit.harness import Case

CASES = []


def case(id, area, truth, split, why, fn, source=""):
    CASES.append(Case(f"close9/{id}", area, truth, why, fn, split, source))


def parts(ps, by=(), verb="check", kind="object", **job):
    return lambda: go(verb, {"name": "t", "kind": kind, "parts": ps, **job}, by)


def script(src, by=(), verb="mech", **job):
    head = "import numpy as np, trimesh\nfrom build123d import *\nfrom phlasma.cad.part import Model\nfrom phlasma.cad.joinery import stick, mortise_tenon\nfrom phlasma.cad.mech import Mech, T\nPARAMS = {}\ndef build(p):\n    m = Mech('t')\n"
    txt = head + "".join("    " + ln + "\n" for ln in src.strip().splitlines()) + "    return m\n"
    return lambda: go(verb, {"model": "m.py", **({"poses": False} if verb == "mech" else {}), **job}, by, files={"m.py": txt})


# ------------------------------------------------------------------ 1. a gap too narrow for the bit, open at one end
def top(*pts):
    """70 x 40 plate whose top edge runs through pts (right to left)"""
    return [[0, 0], [70, 0], [70, 40], *pts, [0, 40]]


def arc(cx, cy, r, a0, a1, n=16):
    return [[cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))] for a in np.linspace(a0, a1, n)]


BIT = dict(sheet=SHEET, cnc={"tool_d": 6})
case("cnc-round-notch", "cad.check", "bad", "dev", "a 4 mm wide, 5 mm deep notch with a round end in the edge, and a 6 mm bit",
     parts(PL(outline=top([37, 40], *arc(35, 37, 2, 0, -180), [33, 40])), ("cnc",), **BIT))
case("cnc-taper-notch", "cad.check", "bad", "heldout", "a notch 4 mm wide at the edge and 2.5 mm at its floor, 5 mm deep (sides 17 degrees apart), and a 6 mm bit",
     parts(PL(outline=top([37, 40], [36.25, 35], [33.75, 35], [33, 40])), ("cnc",), **BIT))
case("cnc-window-branch", "cad.check", "bad", "heldout", "a 24 x 14 mm window with a dead-end branch 3 mm wide and 5 mm long, and a 6 mm bit",
     parts(PL([[[20, 12], [44, 12], [44, 17], [49, 17], [49, 20], [44, 20], [44, 26], [20, 26]]]), ("cnc",), **BIT))
case("cnc-vee-good", "cad.check", "good", "dev", "a 70 degree V cut in the edge, 8 mm deep: only its tip is rounded by the bit, as in any corner",
     parts(PL(outline=top([35 + 8 * math.tan(math.radians(35)), 40], [35, 32], [35 - 8 * math.tan(math.radians(35)), 40])), **BIT))
case("cnc-wide-notch-good", "cad.check", "good", "heldout", "a notch 6.5 mm wide and 5 mm deep with square corners, 6 mm bit",
     parts(PL(outline=top([38.25, 40], [38.25, 35], [31.75, 35], [31.75, 40])), **BIT))
case("cnc-blunt-vee-good", "cad.check", "good", "heldout", "a V cut with sides 60 degrees apart and a 1 mm flat floor: a corner with its tip cut off",
     parts(PL(outline=top([35.5 + 7 * math.tan(math.radians(30)), 40], [35.5, 33], [34.5, 33], [34.5 - 7 * math.tan(math.radians(30)), 40])), **BIT))

# ------------------------------------------------------------------ 2. a tooth thinner than the sheet, held at one end
case("laser-round-tooth", "cad.check", "bad", "dev", "a 1.5 mm wide, 5 mm long finger with a round tip on the edge of 6 mm acrylic",
     parts(PL(outline=top([35.75, 40], *arc(35, 44.25, 0.75, 0, 180), [34.25, 40])), ("laser",), sheet=SHEET))
case("laser-inner-tooth", "cad.check", "bad", "heldout", "a 1.2 mm wide, 6 mm long tooth standing into a 24 x 14 mm window in 6 mm acrylic",
     parts(PL([[[20, 12], [44, 12], [44, 26], [33, 26], [33, 20], [31.8, 20], [31.8, 26], [20, 26]]]), ("laser",), sheet=SHEET))
case("laser-taper-tooth", "cad.check", "bad", "heldout", "a tooth 2 mm wide at its root and 1 mm at its tip, 5 mm long, on the edge of 6 mm acrylic",
     parts(PL(outline=top([36, 40], [35.5, 45], [34.5, 45], [34, 40])), ("laser",), sheet=SHEET))
case("laser-point-good", "cad.check", "good", "dev", "a 60 degree point 8 mm high on the edge: thin only at its tip, like any corner",
     parts(PL(outline=top([35 + 8 * math.tan(math.radians(30)), 40], [35, 48], [35 - 8 * math.tan(math.radians(30)), 40])), sheet=SHEET))
case("laser-wide-tooth-good", "cad.check", "good", "heldout", "a tooth 6.5 mm wide and 5 mm long in 6 mm acrylic", parts(PL(outline=top([38.25, 40], [38.25, 45], [31.75, 45], [31.75, 40])), sheet=SHEET))
case("laser-blunt-point-good", "cad.check", "good", "heldout", "a 60 degree point with a 1 mm flat tip: a corner with its tip cut off",
     parts(PL(outline=top([35.5 + 7 * math.tan(math.radians(30)), 40], [35.5, 47], [34.5, 47], [34.5 - 7 * math.tan(math.radians(30)), 40])), sheet=SHEET))

# ------------------------------------------------------------------ 3. a fit that holds at mid height only
FIT = "m.add('shaft', shape=%s)\nm.add('ring', shape=%s)\nm.fixed('f', 'shaft', 'ring')\nm.allow('shaft', 'ring', max_mm3=1e6, why='fit')\nm.fit('shaft', 'ring', %s, %s)"
TUBE = "Cylinder(8, 20) - Cylinder(5.05, 20)"
case("fit-pinched-end", "cad.mech", "bad", "dev", "a 10 mm shaft in a 10.1 mm bore that narrows to 9.6 mm over its last 1.5 mm: it cannot go in",
     script(FIT % ("Cylinder(5, 30)", TUBE + " + Pos(0, 0, 9.25) * (Cylinder(7, 1.5) - Cylinder(4.8, 1.5))", 0.02, 0.1), ("fits",)))
case("fit-taper-bore", "cad.mech", "bad", "heldout", "the bore is a cone: 10.1 mm at mid height, 10.9 mm at one end, and 10.0 mm shaft; the radial gap there is 0.45, allowed 0.2",
     script(FIT % ("Cylinder(5, 30)", "Cylinder(8, 20) - Cylinder(5.1, 20) - Pos(0, 0, 5.5) * Cone(5.1, 5.45, 9)", 0.02, 0.2), ("fits",)))
case("fit-necked-shaft", "cad.mech", "bad", "heldout", "the shaft is 10 mm over its middle 3 mm and 8 mm for the rest of a 20 mm bore: the gap there is 1.05, allowed 0.1",
     script(FIT % ("Cylinder(4, 30) + Cylinder(5, 3)", TUBE, 0.02, 0.1), ("fits",)))
case("fit-chamfered-good", "cad.mech", "good", "dev", "a 20 mm long bore with a 0.5 mm lead-in chamfer at each end",
     script(FIT % ("Cylinder(5, 30)", TUBE + " - Pos(0, 0, 9.75) * Cone(5.05, 5.55, 0.5) - Pos(0, 0, -9.75) * Cone(5.55, 5.05, 0.5)", 0.02, 0.1)))
case("fit-oil-groove-good", "cad.mech", "good", "heldout", "the same bore with one oil groove 1 mm wide and 0.6 mm deep, off the middle",
     script(FIT % ("Cylinder(5, 30)", TUBE + " - Pos(0, 0, 5) * Cylinder(5.65, 1)", 0.02, 0.1)))

# ------------------------------------------------------------------ 4. a thin floor in a part that is thick elsewhere
SLAB = "m.add('p', shape=%s, process='%s')\nm.add('b', shape=Pos(0, 0, 10) * Box(60, 60, 10), process='milled')\nm.fixed('f', 'p', 'b')\nm.mate('p', 'b')"
case("milled-small-pocket-thin", "cad.mech", "bad", "dev", "a milled 60 x 60 x 10 block with a 5 x 5 mm pocket that leaves 0.2 mm: 0.3 % of the surface",
     script(SLAB % ("Box(60, 60, 10) - Pos(10, 5, 0.2) * Box(5, 5, 10)", "milled"), ("walls",)))
case("plate-blind-hole-thin", "cad.mech", "bad", "heldout", "a plate cut part 10 mm thick with an 8 mm blind hole that stops 0.3 mm short of the far face",
     script(SLAB % ("Box(60, 60, 10) - Pos(12, 8, 0.3) * Cylinder(4, 10)", "plate_cut"), ("walls",)))
case("plate-edge-slot-thin", "cad.mech", "bad", "heldout", "a slot milled into the edge of a 10 mm plate, 20 deep, leaves a lip 0.4 mm thick",
     script(SLAB % ("Box(60, 60, 10) - Pos(25, 0, 2.6) * Box(20, 70, 4)", "plate_cut"), ("walls",)))
case("plate-pocket-3mm-good", "cad.mech", "good", "dev", "a 30 mm pocket that leaves a 3 mm floor in a 10 mm plate: under half the plate, over the 1.5 mm floor of this process",
     script(SLAB % ("Box(60, 60, 10) - Pos(0, 0, 3) * Box(30, 30, 10)", "plate_cut")))
case("plate-1mm-sheet-good", "cad.mech", "good", "heldout", "a whole part cut from 1 mm sheet, with an 8 mm hole: the sheet is as thick as it was bought",
     script("m.add('p', shape=Box(60, 60, 1) - Pos(10, 5, 0) * Cylinder(4, 1), process='plate_cut')\nm.add('b', shape=Pos(0, 0, 5.5) * Box(60, 60, 10), process='milled')\nm.fixed('f', 'p', 'b')\nm.mate('p', 'b')"))
case("plate-chamfered-good", "cad.mech", "good", "heldout", "a solid 10 mm plate with a 2 mm chamfer round its top edge: thin only where the faces meet",
     script("m.add('p', shape=Pos(0, 0, -10) * chamfer(Box(60, 60, 10).edges().group_by(Axis.Z)[-1], 2), process='plate_cut')\nm.add('b', shape=Box(40, 40, 10), process='milled')\nm.fixed('f', 'p', 'b')\nm.mate('p', 'b')"))

# ------------------------------------------------------------------ 5. a shoulder that does not meet the post (inches)
JOINT = "m = Model('t', 'in', 'furniture', checks={'stands': False})\nstick(m, 'leg', (0, 0, 0), (1.75, 1.75, 17), grain='z')\n%s\n"
RAIL = JOINT % "stick(m, 'rail', (1.75, 0.4, 13), (12, 1.15, 16), grain='x')\nmortise_tenon(m, 'rail', 'leg', '-x', 0.75, 0.375, (0.5, 0.5))\nL = m.get('leg')"
case("shoulder-leg-hollowed", "cad.check", "bad", "dev", "the leg's face is cut back 1/4 in where the rail meets it, after the joint was made: the stock sizes still touch, the wood does not",
     script(RAIL + "L.shape = L.shape - Pos(1.75, 0.875, 14.5) * Box(0.5, 1.75, 4)", ("joinery", "attached"), "check"))
case("shoulder-far-leg-short", "cad.check", "bad", "heldout", "a rail along y between two legs: it meets the first and stops 1/8 in short of the second, and its tenon bridges the gap",
     script(JOINT % "stick(m, 'leg2', (0, 12, 0), (1.75, 13.75, 17), grain='z')\nstick(m, 'rail', (0.5, 1.75, 13), (1.25, 11.875, 16), grain='y')\nmortise_tenon(m, 'rail', 'leg', '-y', 0.75, 0.375, (0.5, 0.5))\nmortise_tenon(m, 'rail', 'leg2', '+y', 0.875, 0.375, (0.5, 0.5))",
            ("joinery", "attached"), "check"))
case("shoulder-tapered-leg", "cad.check", "bad", "heldout", "the leg tapers 1/2 in over its whole height, so the rail's square shoulder touches it at the top only and stands 0.1 in off at the bottom",
     script(RAIL + "L.shape = L.shape - Pos(1.75, 0.875, 16) * Rot(0, 1.7, 0) * Pos(0.5, 0, -10) * Box(1, 3, 20)", ("joinery", "attached"), "check"))
case("shoulder-taper-below-good", "cad.check", "good", "dev", "a leg that tapers only below the rail: the shoulder meets square wood",
     script(RAIL + "L.shape = L.shape - Pos(1.75, 0.875, 12) * Rot(0, 3, 0) * Pos(0.5, 0, -10) * Box(1, 3, 20)", (), "check"))
case("shoulder-housed-good", "cad.check", "good", "heldout", "the whole rail is let 1/8 in into the leg: its shoulder is behind the leg's face, on the housing's floor",
     script(JOINT % "stick(m, 'rail', (1.625, 0.4, 13), (12, 1.15, 16), grain='x')\nmortise_tenon(m, 'rail', 'leg', '-x', 0.75, 0.375, (0.5, 0.5))\nL = m.get('leg')\nL.shape = L.shape - Pos(1.6875, 0.775, 14.5) * Box(0.125, 0.75, 3)", (), "check"))

# ------------------------------------------------------------------ 6. a cutter that removes nothing
CYL = lambda x, z=-10, r=3, h=20: {"prim": "cylinder", "r": r, "h": h, "at": [x, 0, z]}
BAR = lambda *tools: [P("bar", cut(box((60, 20, 8)), *tools))]
case("cut-pattern-runs-off", "cad.build", "bad", "dev", "three holes 25 mm apart starting at the bar's middle: the third is at x = 50, past the end at 30",
     parts(BAR({"op": "linear", "item": CYL(0), "n": 3, "step": [25, 0, 0]}), ("bodies",), "build", export=["stl"]))
case("cut-touches-only", "cad.build", "bad", "heldout", "a pocket cutter that starts exactly on the top face (z = 4) and goes up: the pocket is not there",
     parts(BAR(CYL(0), box((10, 10, 5), (18, 0, 6.5))), ("bodies",), "build", export=["stl"]))
case("cut-nested-miss", "cad.build", "bad", "heldout", "a notch cutter shaped by its own cut, whose inner cutter misses it, so the notch is square where a radius was asked",
     parts(BAR(cut(box((10, 10, 10), (20, 0, 4)), CYL(0, r=2))), ("bodies",), "build", export=["stl"]))
case("cut-inside-a-cut-good", "cad.build", "good", "dev", "a 6 mm hole and a 12 mm hole on one axis, the small one second: it meets the bar as drawn, where the wood is already gone",
     parts(BAR(CYL(0, r=6), CYL(0, r=3)), (), "build", export=["stl"]))
case("cut-union-tool-good", "cad.build", "good", "heldout", "one cutter made of two separate cylinders, both in the bar",
     parts(BAR({"op": "union", "items": [CYL(-20), CYL(20)]}), (), "build", export=["stl"]))


# ------------------------------------------------------------------ 7. a drawing set that leaves parts out
def drawing(job, files=None, want=None):
    def f():
        from phlasma.cad.verbs import VERBS
        from phlasma.core.jobs import run_verb
        d = tempfile.mkdtemp()
        for n, t in (files or {}).items():
            t(os.path.join(d, n)) if callable(t) else open(os.path.join(d, n), "w").write(t)
        r = run_verb("cad", "drawing", VERBS["drawing"], {**job, "_dir": d, "_job_dir": d}, os.path.join(d, "out"), echo=False)
        if r["status"] == "error":
            raise RuntimeError(r["error"])
        if r["status"] != "ok":
            return ("refused" if r["status"] == "bad_job" else "fail"), str(r.get("failed_checks") or r.get("error"))
        said = [x for x in r.get("not_checked", []) if x["check"] == "every_part_drawn"]
        if said:
            return "refused", str(said)
        files_ = {s["svg"] for s in json.load(open(r["outputs"]["index"]))["sheets"]}
        return "pass", f"{len(files_)} files" if want is None or len(files_) == want else f"{len(files_)} files for {want} wanted"
    return f


BOXES = lambda names: "from build123d import *\nfrom phlasma.cad.mech import Mech, T\ndef build(p):\n    m = Mech('t')\n" + "".join(
    f"    m.add({n!r}, shape=Pos({12 * i}, 0, 0) * Box(10, {10 + i}, 10))\n" for i, n in enumerate(names))
case("drawing-max-2-of-3", "cad.drawing", "bad", "dev", "three parts and max_parts 2: the third has no sheet, and the run has to say which one",
     drawing({"model": "m.py", "max_parts": 2}, {"m.py": BOXES(["a", "b", "c"]) + "    return m\n"}))
case("drawing-mesh-part", "cad.drawing", "bad", "heldout", "one of three parts is a mesh, which cannot be drawn: it is missing from the assembly sheet and from the part sheets",
     drawing({"model": "m.py"}, {"m.py": BOXES(["a", "b"]) + "    import trimesh\n    m.add('knob', mesh=trimesh.creation.icosphere(radius=6))\n    return m\n"}))
case("drawing-same-file-name", "cad.drawing", "bad", "heldout", "parts 'rail/3' and 'rail:3' are both written as rail_3: the second sheet replaces the first",
     lambda: (lambda v: v if v[0] != "pass" else ("fail", v[1]) if v[1] == "3 files" else v)(drawing({"model": "m.py"}, {"m.py": BOXES(["rail/3", "rail:3"]) + "    return m\n"}, want=3)()))
case("drawing-three-good", "cad.drawing", "good", "dev", "three parts, three part sheets and the assembly", drawing({"model": "m.py"}, {"m.py": BOXES(["a", "b", "c"]) + "    return m\n"}, want=4))
case("drawing-assembly-only-good", "cad.drawing", "good", "heldout", "per_part false asks for the assembly sheet alone", drawing({"model": "m.py", "per_part": False}, {"m.py": BOXES(["a", "b", "c"]) + "    return m\n"}, want=1))


# ------------------------------------------------------------------ 8. a surface crumpled in one place
def grid(z, size=200, n=201):
    g = np.linspace(0, size, n)
    X, Y = np.meshgrid(g, g, indexing="ij")
    Q = np.stack(z(X, Y), -1).reshape(-1, 3)
    i = np.arange(n * n).reshape(n, n)
    a, b, c, e = i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel(), i[:-1, 1:].ravel()
    return trimesh.Trimesh(Q, np.r_[np.c_[a, b, c], np.c_[a, c, e]], process=False)


def shape(mesh, **spec):
    def f():
        from phlasma.cad.shape import shape_check
        d = tempfile.mkdtemp()
        mesh().export(os.path.join(d, "p.ply"))
        r = shape_check({"name": "p", "mesh": "p.ply", **spec}, d)
        v = "fail" if not r["pass"] else "refused" if r.get("not_checked") else "pass"
        return v, f"R95 {r['r95_mm']:.1f}, tightest {r['r_min_mm']:.2f} {r.get('why', '')}"
    return f


def sleeve(X, Y):
    """a sleeve 60 mm in radius (200 mm of its girth) with rings of wrinkles 1 mm high, 4 mm long, over 8 mm of its 200 mm length"""
    r = 60 + np.where(np.abs(Y - 100) < 4, np.sin(2 * np.pi * (Y - 100) / 4), 0)
    return r * np.cos(X / 60), r * np.sin(X / 60), Y


def crease(X, Y):
    """a flat panel folded 60 degrees along one straight line"""
    s = np.maximum(X - 100, 0)
    return X - s + s * 0.5, Y, s * math.sqrt(0.75)


PLEAT = lambda X, Y: (X, Y, np.interp(X, [0, 100, 102, 104, 200], [0, 0, 2, 0, 0]))
case("crumple-dented-panel", "cad.shape", "bad", "dev", "a flat 200 mm panel with a patch of puckers 1.5 mm high and 6 mm long over 24 x 24 mm in its middle",
     shape(lambda: grid(lambda X, Y: (X, Y, np.where((abs(X - 100) < 12) & (abs(Y - 100) < 12), 1.5 * np.sin(2 * np.pi * X / 6) * np.sin(2 * np.pi * Y / 6), 0)))))
case("crumple-sleeve-rings", "cad.shape", "bad", "heldout", "a smooth sleeve of radius 60 with rings of wrinkles over 4 % of its length", shape(lambda: grid(sleeve)))
case("crumple-one-crease-good", "cad.shape", "good", "dev", "a flat panel with one clean pressed fold, and nothing else", shape(lambda: grid(crease)))
case("crumple-box-good", "cad.shape", "good", "heldout", "a smooth box: 200 mm sides, twelve sharp edges", shape(lambda: trimesh.creation.box((200, 200, 200)).subdivide().subdivide().subdivide().subdivide()))
case("crumple-pleat-stated-good", "cad.shape", "good", "heldout", "a panel with one sharp pleat 2 mm high, and the job says up to 5 % of the surface may bend both ways that tightly",
     shape(lambda: grid(PLEAT), max_rippled_pct=5))


# ------------------------------------------------------------------ 9. a modulus that may be in the wrong unit
def thermal(**row):
    from tests.breakit.cases_verifier import verify
    return lambda: verify({"stages": {"thermal": [{"name": "bar", "kind": "restrained", **row}]}})


A11 = "M. Ashby, Material property data for engineering materials, 5th ed., ANSYS Oct 2021, table A11 p. 29 (ranges of Young's modulus by class) and table A3 p. 9-10, https://www.ansys.com/content/dam/amp/2021/august/webpage-requests/education-resources-dam-upload-batch-2/material-property-data-for-eng-materials-BOKENGEN21.pdf (read 1 Jan 2027)"
case("modulus-aluminium-gpa", "lifecycle.thermal_check", "bad", "dev", "a clamped aluminium bar at +150 K carries 69000 x 23.6e-6 x 150 = 244 MPa; E typed as 69 (GPa) reads 0.24",
     thermal(E_mpa=69, alpha=23.6e-6, dT_k=150, limit_mpa=200), A11)
case("modulus-class-metal-gpa", "lifecycle.thermal_check", "bad", "heldout", "the same slip with the class given: no ferrous metal has a modulus of 207 MPa (70 to 220 GPa)",
     thermal(E_mpa=207, material_class="metal_ferrous", alpha=11.7e-6, dT_k=200, limit_mpa=250), A11)
case("modulus-nylon-gpa", "lifecycle.thermal_check", "bad", "heldout", "a nylon bar, class given, E typed as 2.9 (GPa): 2900 x 90e-6 x 60 = 15.7 MPa against an allowed 10; no thermoplastic is under 100 MPa",
     thermal(E_mpa=2.9, material_class="thermoplastic", alpha=90e-6, dT_k=60, limit_mpa=10), A11)
case("modulus-soft-plastic-good", "lifecycle.thermal_check", "good", "dev", "a soft plastic of 207 MPa, said to be one: 207 x 180e-6 x 40 = 1.5 MPa",
     thermal(E_mpa=207, material_class="thermoplastic", alpha=180e-6, dT_k=40, limit_mpa=5), A11)
case("modulus-steel-mpa-good", "lifecycle.thermal_check", "good", "dev", "a steel bar in MPa, no class given: 207000 x 11.7e-6 x 50 = 121 MPa", thermal(E_mpa=207000, alpha=11.7e-6, dT_k=50, limit_mpa=250), A11)
case("modulus-rubber-good", "lifecycle.thermal_check", "good", "heldout", "a silicone rubber of 10 MPa, said to be an elastomer", thermal(E_mpa=10, material_class="elastomer", alpha=270e-6, dT_k=60, limit_mpa=1), A11)
case("modulus-by-name-good", "lifecycle.thermal_check", "good", "heldout", "6061-T6 by its name in materials.py (68.9 GPa, 23.6e-6): 68900 x 23.6e-6 x 50 = 81.3 MPa", thermal(material="6061_T6", dT_k=50, limit_mpa=100), A11)
