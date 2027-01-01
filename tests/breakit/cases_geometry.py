"""Lane `geometry`: wrong solids, meshes, assemblies, motions and STEP files that the CAD checks must not accept.

Every truth here is by construction (the dimensions are written in the case) or from a closed form named in `why`. Each bad case names the checks that
may rightly catch it (`by`): a run that fails only for some other reason still counts as a pass, so a lucky failure is not scored as a catch.
"Stated as not checked" counts as caught for a bad case ("refused") only when run.json's `not_checked` names that very check: PHLASMA then did not
claim the part was good. docs/benchmarks/breakit_geometry.md counts those separately from real failures."""
import contextlib
import os
import tempfile

import numpy as np
import OCP  # noqa: F401  (phlasma.cad needs it for STEP and placed plates; build123d 0.15 no longer brings it, build123d 0.14 does)
import build123d as bd
import manifold3d  # noqa: F401  (the lane skips without the CAD extra)
import trimesh

from phlasma.cad.verbs import VERBS
from phlasma.core.jobs import run_verb
from tests.breakit.harness import Case

CASES = []


def _verdict(r, by=(), good=None):
    """PHLASMA's answer, read from run.json only"""
    st = r["status"]
    if st == "bad_job":
        return "refused", r["error"]
    if st == "error":
        raise RuntimeError(r["error"])
    if st == "check_failed":
        f = r["failed_checks"]
        if by and not set(f) & set(by):
            return "pass", f"failed only for another reason: {f}"
        return "fail", f
    said = [n for n in r.get("not_checked", []) if n["check"] in by]
    if said:
        return "refused", f"stated not checked: {said}"
    if good is not None:
        ok, d = good(r)
        return ("pass" if ok else "fail"), d
    return "pass", ""


def go(verb, job, by=(), good=None, files=None):
    """run a verb in a temp folder. files: {name: writer(path) or text}; job may use those names (they resolve from the folder)"""
    with tempfile.TemporaryDirectory() as d:
        for n, w in (files or {}).items():
            p = os.path.join(d, n)
            if isinstance(w, str):
                open(p, "w").write(w)
            else:
                w(p)
        j = dict(job, _dir=d, _job_dir=d)
        with contextlib.redirect_stdout(open(os.devnull, "w")):
            r = run_verb("cad", verb, VERBS[verb], j, os.path.join(d, "out"), echo=False)
        return _verdict(r, by, good)


def _limited(fn, seconds=15):
    """run fn in a child process and stop it after `seconds`: the geometry kernel can loop for ever on a NaN, and a hang is a crash, not a verdict"""
    import json
    import select
    import signal

    def run():
        rd, wr = os.pipe()
        pid = os.fork()
        if pid == 0:
            try:
                out = list(fn())
            except Exception as e:
                out = ["error", f"{type(e).__name__}: {e}"]
            os.write(wr, json.dumps([out[0], str(out[1])[:500]]).encode())
            os._exit(0)
        os.close(wr)
        ready = select.select([rd], [], [], seconds)[0]
        txt = os.read(rd, 65536) if ready else b""
        os.close(rd)
        if not txt:
            os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        if not txt:
            raise TimeoutError(f"no answer in {seconds} s (hang or hard crash)")
        v, d = json.loads(txt)
        if v == "error":
            raise RuntimeError(d)
        return v, d
    return run


def case(id, area, truth, why, split, fn, source=""):
    CASES.append(Case(f"geometry/{id}", area, truth, why, fn, split, source))


def parts(id, truth, why, split, ps, by=(), kind="object", verb="check", good=None, source="", **job):
    fn = lambda: go(verb, {"name": "t", "kind": kind, "parts": ps, **job}, by, good)
    case(id, f"cad.{verb}", truth, why, split, _limited(fn) if id.startswith("nan-") else fn, source)


def pymodel(id, truth, why, split, src, by=(), verb="check", good=None, **job):
    head = "import numpy as np, trimesh\nfrom build123d import *\nfrom phlasma.cad.part import Model, frame\nfrom phlasma.cad.joinery import stick, mortise_tenon\nPARAMS = {}\ndef build(p):\n"
    txt = head + "".join("    " + ln + "\n" for ln in src.strip().splitlines())
    case(id, f"cad.{verb}", truth, why, split, lambda: go(verb, {"model": "m.py", **job}, by, good, {"m.py": txt}))


def mech(id, truth, why, split, src, by=(), good=None, **job):
    head = "import numpy as np, trimesh\nfrom build123d import *\nfrom phlasma.cad.mech import Mech, Mimic, T, gear, geneva\nPARAMS = {}\ndef build(p):\n    m = Mech('t')\n"
    txt = head + "".join("    " + ln + "\n" for ln in src.strip().splitlines()) + "    return m\n"
    case(id, "cad.mech", truth, why, split, lambda: go("mech", {"model": "m.py", "poses": False, **job}, by, good, {"m.py": txt}))


def box(size, at=(0, 0, 0), **kw):
    return {"prim": "box", "size": list(size), "at": list(at), **kw}


def P(name, tree, material="steel", **kw):
    return {"name": name, "tree": tree, "material": material, **kw}


def cut(*items):
    return {"op": "cut", "items": list(items)}


# ------------------------------------------------------------------------------------------------ one part
pymodel("empty-model", "bad", "a model with no parts is not a part that passed", "dev", "return Model('t')", by=("bodies",))
parts("two-lumps-one-part", "bad", "one declared part is two boxes 10 mm apart", "dev",
      [P("a", {"op": "union", "items": [box((10, 10, 10)), box((10, 10, 10), (20, 0, 0))]})], by=("bodies",))
parts("bowtie-plate", "bad", "the outline crosses itself, so it bounds two triangles and no single plate", "dev",
      [{"name": "a", "outline": [[0, 0], [20, 20], [20, 0], [0, 20]], "thick": 3}], by=("bodies",))
parts("nan-radius", "bad", "a cylinder whose radius is NaN has no size", "dev", [P("a", {"prim": "cylinder", "r": float("nan"), "h": 10})], by=("bodies",))
parts("plate-frame-scaled", "bad", "the frame's u axis is 2 long: the 3D part is 40 mm wide while its cut file says 20", "dev",
      [{"name": "a", "outline": [[0, 0], [20, 0], [20, 20], [0, 20]], "thick": 3, "frame": {"u": [2, 0, 0], "v": [0, 1, 0], "w": [0, 0, 1], "origin": [0, 0, 0]}}], by=("bodies",))
parts("hole-crosses-outline", "bad", "a 10 mm hole centred on the plate's edge is not a hole: the part is a different outline from the one described", "heldout",
      [{"name": "a", "outline": [[0, 0], [20, 0], [20, 20], [0, 20]], "holes": [[[15, 5], [25, 5], [25, 15], [15, 15]]], "thick": 3}], by=("bodies",))
parts("zero-thick-plate", "bad", "a plate 0 mm thick is not a solid", "heldout", [{"name": "a", "outline": [[0, 0], [20, 0], [20, 20], [0, 20]], "thick": 0}], by=("bodies",))
parts("nan-position", "bad", "the second box is placed at x = NaN", "heldout", [P("a", box((10, 10, 10))), P("b", box((5, 5, 5), (float("nan"), 0, 0)))], by=("bodies", "interference"))
parts("plate-frame-skewed", "bad", "u and v are 60 degrees apart: the built part is a parallelogram, the cut file a square", "heldout",
      [{"name": "a", "outline": [[0, 0], [20, 0], [20, 20], [0, 20]], "thick": 3, "frame": {"u": [1, 0, 0], "v": [0.5, 0.8660254, 0], "w": [0, 0, 1], "origin": [0, 0, 0]}}], by=("bodies",))
parts("plain-block", "good", "a 20 mm steel cube with a through hole", "dev", [P("a", cut(box((20, 20, 20)), {"prim": "cylinder", "r": 4, "h": 40, "centre": True}))])
parts("plate-tilted", "good", "a square plate in an orthonormal frame tilted 30 degrees", "heldout",
      [{"name": "a", "outline": [[0, 0], [20, 0], [20, 20], [0, 20]], "thick": 3, "frame": {"u": [1, 0, 0], "v": [0, 0.8660254037844386, 0.5], "w": [0, -0.5, 0.8660254037844386], "origin": [5, 0, 0]}}])

# ------------------------------------------------------------------------------------------------ walls
RING = {"macro": {"band": {"size_us": 7, "width": 4, "thick": 1.8}}}
parts("walls-misspelt-metal", "bad", "a jewelry part 0.2 mm thick; its material is spelt 'sterlin', so no wall rule applies", "dev", [P("a", box((20, 20, 0.2)), "sterlin")], by=("walls",), kind="jewelry")
parts("walls-object-thin-tube", "bad", "a steel tube with a 0.05 mm wall in a model of kind object", "dev",
      [P("a", cut({"prim": "cylinder", "r": 10, "h": 30}, {"prim": "cylinder", "r": 9.95, "h": 30}))], by=("walls",))
parts("walls-small-thin-spot", "bad", "a 4 mm sterling slab with a 2 x 2 mm pocket that leaves 0.1 mm: 0.35 % of the surface, under the 5th percentile", "dev",
      [P("a", cut(box((30, 30, 4)), box((2, 2, 4), (3, 4, 0.1))), "sterling")], by=("walls",), kind="jewelry")
parts("walls-stainless", "bad", "a stainless jewelry tube with a 0.1 mm wall", "heldout",
      [P("a", cut({"prim": "cylinder", "r": 9, "h": 5}, {"prim": "cylinder", "r": 8.9, "h": 5}), "stainless")], by=("walls",), kind="jewelry")
parts("walls-deep-drill", "bad", "a blind 1.5 mm hole drilled at an angle of 0 deg stops 0.15 mm short of the far face of a bronze block", "heldout",
      [P("a", cut(box((25, 18, 9)), {"prim": "cylinder", "r": 0.75, "h": 20, "at": [5, 3, -4.35]}), "bronze")], by=("walls",), kind="jewelry")
case("walls-asked-on-mesh", "cad.check_mesh", "bad", "walls asked for on an STL of a 0.2 mm sheet; no material is given", "heldout",
     lambda: go("check_mesh", {"files": ["a.stl"], "units": "mm", "checks": {"walls": True}}, ("walls",), files={"a.stl": lambda p: trimesh.creation.box((20, 20, 0.2)).export(p)}))
parts("walls-band", "good", "a 1.8 mm sterling band, size 7", "dev", [P("a", RING, "sterling")], kind="jewelry", ring_size_us=7)
parts("walls-knife-edge", "good", "a solid steel prism with two 45 degree edges: thin only where faces meet (2.2 % of the surface, closed form), no web", "dev",
      [P("a", {"prim": "extrude", "outline": [[0, 0], [30, 0], [0, 30]], "h": 20})], checks={"walls": True})
parts("walls-thick-box", "good", "a bronze box with 1.2 mm walls all round", "heldout",
      [P("a", cut(box((20, 20, 12)), box((17.6, 17.6, 12), (0, 0, 1.2))), "bronze")], kind="jewelry")
parts("walls-cone-tip", "good", "a solid brass cone, 45 degrees, 80 mm wide: thin only at its tip and rim (about 3 % of the surface), no web", "heldout", [P("a", {"prim": "cone", "r1": 40, "r2": 0, "h": 40}, "brass")], kind="jewelry")
parts("ring-size-zero", "bad", "US size 0 asked (11.63 mm inside), the band is made for size 7 (17.3 mm)", "heldout", [P("a", RING, "sterling")], by=("ring_size",), kind="jewelry", ring_size_us=0)

# ------------------------------------------------------------------------------------------------ parts against parts
parts("tiny-part-swallowed", "bad", "a 0.09 mm cube (0.00073 mm3) lies wholly inside a 10 mm cube", "dev", [P("a", box((10, 10, 10))), P("b", box((0.09, 0.09, 0.09)))], by=("interference",))
parts("host-hides-clash", "bad", "two solid steel parts share 500 mm3; one names the other as host although it is no layer", "dev",
      [P("a", box((10, 10, 10))), P("b", box((10, 10, 10), (5, 0, 0)), host="a")], by=("interference",))
parts("duplicate-name", "bad", "two different parts are both called pin: exports would overwrite one", "dev", [P("pin", box((5, 5, 5))), P("pin", box((5, 5, 5), (20, 0, 0)))], by=("bodies",))
parts("allow-overlap-swallows", "bad", "allow_overlap names a bolt and a plate; the bolt (an M8 x 20 rod) sits in solid metal, no hole was cut", "heldout",
      [P("plate", box((60, 60, 20))), P("bolt", {"prim": "cylinder", "r": 4, "h": 20, "centre": True})], by=("interference",), allow_overlap=[["plate", "bolt"]])
parts("coincident-copy", "bad", "the same solid twice in the same place", "heldout", [P("a", box((12, 8, 5))), P("b", {"prim": "ref", "part": "a"})], by=("interference",))
LEG = lambda n, x, y, h=300, z=0: P(n, box((40, 40, h), (x, y, z + h / 2)), "white_oak")
TOP = P("top", box((400, 400, 20), (0, 0, 310)), "white_oak")
parts("furniture-floating-leg", "bad", "one table leg ends 5 mm below the top, so nothing holds it", "dev",
      [TOP, LEG("l1", -180, -180), LEG("l2", 180, -180), LEG("l3", -180, 180), LEG("l4", 180, 180, h=295)], by=("attached",), kind="furniture")
parts("object-floating-bolt", "bad", "a bolt hangs 30 mm away from the bracket it belongs to", "heldout",
      [P("bracket", box((60, 60, 6))), P("bolt", {"prim": "cylinder", "r": 4, "h": 20, "at": [0, 0, 33]})], by=("attached",))
parts("furniture-table", "good", "a table: four legs touching the top, centred", "dev", [TOP, LEG("l1", -180, -180), LEG("l2", 180, -180), LEG("l3", -180, 180), LEG("l4", 180, 180)], kind="furniture")
parts("pin-in-hole", "good", "a 9.9 mm pin in a 10 mm hole, resting on the base below", "heldout",
      [P("plate", cut(box((40, 40, 10), (0, 0, 5)), {"prim": "cylinder", "r": 5, "h": 10})), P("base", box((40, 40, 5), (0, 0, -2.5))), P("pin", {"prim": "cylinder", "r": 4.95, "h": 15})])
parts("slash-in-name", "good", "a sound part named 'rail 3/4': the name is legal, the files must still be written", "heldout", [P("rail 3/4", box((30, 10, 5)))], verb="build", export=["stl", "step"])
case("glb-nodes-overlap", "cad.check_mesh", "bad", "the GLB's node transforms put two 10 mm boxes in the same place; only the raw vertex data is apart", "dev",
     lambda: go("check_mesh", {"files": ["a.glb"], "units": "m"}, ("interference",), files={"a.glb": lambda p: _glb(p, raw=(0, 0.03), node=(0, -0.03))}))
case("glb-nodes-apart", "cad.check_mesh", "good", "two boxes 30 mm apart by their node transforms; the raw vertex data coincides", "dev",
     lambda: go("check_mesh", {"files": ["a.glb"], "units": "m"}, files={"a.glb": lambda p: _glb(p, raw=(0, 0), node=(0, 0.03))}))
case("glb-instances-overlap", "cad.check_mesh", "bad", "one geometry placed twice, 4 mm apart, 10 mm wide: the two instances overlap", "heldout",
     lambda: go("check_mesh", {"files": ["a.glb"], "units": "m"}, ("interference",), files={"a.glb": lambda p: _inst(p)}))


def _glb(path, raw, node):
    s = trimesh.Scene()
    for i in (0, 1):
        m = trimesh.creation.box((0.01, 0.01, 0.01))
        m.apply_translation((raw[i], 0, 0))
        s.add_geometry(m, node_name=f"n{i}", geom_name=f"g{i}", transform=trimesh.transformations.translation_matrix((node[i], 0, 0)))
    s.export(path)


def _inst(path):
    s = trimesh.Scene()
    s.add_geometry(trimesh.creation.box((0.01, 0.01, 0.01)), node_name="n0", geom_name="g")
    s.graph.update(frame_to="n1", geometry="g", matrix=trimesh.transformations.translation_matrix((0.004, 0, 0)))
    s.export(path)


# ------------------------------------------------------------------------------------------------ meshes
def _flip(m):
    return trimesh.Trimesh(m.vertices, m.faces[:, ::-1], process=False)


def _half_flipped(path):
    m = trimesh.creation.icosphere(subdivisions=2, radius=6)
    f = m.faces.copy()
    up = m.triangles_center[:, 2] > 0
    f[up] = f[up][:, ::-1]
    trimesh.Trimesh(m.vertices, f, process=False).export(path)


def _tube8(path, n=120, k=16, r=2.0):
    """a closed tube along a figure of eight that crosses itself 1 mm apart in height; the tube is 4 mm thick, so the strands pass through each other"""
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    c = np.c_[15 * np.sin(t), 15 * np.sin(t) * np.cos(t), 0.5 * np.cos(t)]
    d = np.roll(c, -1, 0) - np.roll(c, 1, 0)
    d /= np.linalg.norm(d, axis=1)[:, None]
    s = np.cross(d, [0, 0, 1.0])
    s /= np.linalg.norm(s, axis=1)[:, None]
    u = np.cross(s, d)
    a = np.linspace(0, 2 * np.pi, k, endpoint=False)
    V = (c[:, None] + r * (np.cos(a)[None, :, None] * s[:, None] + np.sin(a)[None, :, None] * u[:, None])).reshape(-1, 3)
    F = []
    for i in range(n):
        for j in range(k):
            p, q = i * k + j, i * k + (j + 1) % k
            p2, q2 = ((i + 1) % n) * k + j, ((i + 1) % n) * k + (j + 1) % k
            F += [[p, q, q2], [p, q2, p2]]
    m = trimesh.Trimesh(V, np.array(F), process=False)
    (m if m.volume > 0 else _flip(m)).export(path)


def _edge_cubes(path):
    a, b = trimesh.creation.box((10, 10, 10)), trimesh.creation.box((10, 10, 10))
    b.apply_translation((10, 10, 0))
    trimesh.util.concatenate([a, b]).export(path)


BOX20 = lambda p: trimesh.creation.box((20, 20, 20)).export(p)
MM = {"units": "mm"}
case("mesh-open", "cad.check_mesh", "bad", "a box with one face missing", "dev", lambda: go("check_mesh", {"files": ["a.stl"], **MM}, ("bodies",), files={
    "a.stl": lambda p: trimesh.Trimesh(trimesh.creation.box((10, 10, 10)).vertices, trimesh.creation.box((10, 10, 10)).faces[2:], process=False).export(p)}))
case("mesh-inverted-clash", "cad.check_mesh", "bad", "a sphere written inside out (negative volume) sits half inside a block", "dev",
     lambda: go("check_mesh", {"files": ["a.stl", "b.stl"], **MM}, ("bodies", "interference"), files={"a.stl": BOX20, "b.stl": lambda p: _flip(trimesh.creation.icosphere(radius=12)).export(p)}))
case("mesh-spindle-torus", "cad.check_mesh", "bad", "a torus with a 7 mm tube on a 5 mm ring passes through itself (r > R)", "dev",
     lambda: go("check_mesh", {"files": ["a.stl"], **MM}, ("bodies",), files={"a.stl": lambda p: trimesh.creation.torus(5, 7).export(p)}))
case("mesh-half-flipped-clash", "cad.check_mesh", "bad", "half of a sphere's triangles are wound the other way, and it sits inside a block", "heldout",
     lambda: go("check_mesh", {"files": ["a.stl", "b.stl"], **MM}, ("bodies", "interference"), files={"a.stl": BOX20, "b.stl": _half_flipped}))
case("mesh-tube-through-itself", "cad.check_mesh", "bad", "a figure-of-eight tube whose strands cross 1 mm apart while the tube is 4 mm thick", "heldout",
     lambda: go("check_mesh", {"files": ["a.stl"], **MM}, ("bodies",), files={"a.stl": _tube8}))
case("mesh-cubes-on-an-edge", "cad.check_mesh", "bad", "two cubes joined only along one edge: a non-manifold edge with no strength", "heldout",
     lambda: go("check_mesh", {"files": ["a.stl"], **MM}, ("bodies",), files={"a.stl": _edge_cubes}))
case("mesh-no-files", "cad.check_mesh", "bad", "an empty file list: nothing was checked", "heldout", lambda: go("check_mesh", {"files": [], **MM}, ("bodies",)))
case("mesh-inch-read-as-mm", "cad.check_mesh", "bad", "an STL drawn in inches (a 2 in block) given without units is taken as a 2 mm block", "dev",
     lambda: go("check_mesh", {"files": ["a.stl"]}, ("units",), files={"a.stl": lambda p: trimesh.creation.box((2, 2, 2)).export(p)}))
case("mesh-torus", "cad.check_mesh", "good", "an ordinary torus, 3 mm tube on a 12 mm ring", "dev", lambda: go("check_mesh", {"files": ["a.stl"], **MM}, files={"a.stl": lambda p: trimesh.creation.torus(12, 3).export(p)}))
case("mesh-glb-in-metres", "cad.check_mesh", "good", "a 20 mm GLB ring blank with 2 mm walls; glTF lengths are metres by its specification, no units given", "heldout",
     lambda: go("check_mesh", {"files": ["a.glb"], "kind": "jewelry", "material": "brass"}, files={"a.glb": lambda p: trimesh.creation.annulus(0.008, 0.010, 0.005).export(p)}),
     "glTF 2.0 specification section 3.4 'Coordinate System and Units': the units for all linear distances are meters")


def _two_bodies(p):
    a, b = trimesh.creation.icosphere(radius=5), trimesh.creation.box((4, 4, 4))
    b.apply_translation((20, 0, 0))
    trimesh.util.concatenate([a, b]).export(p)


case("remesh-drops-a-body", "cad.remesh", "bad", "the source holds a sphere and a box 20 mm away; the cleaned mesh keeps only the sphere", "dev",
     lambda: go("remesh", {"file": "a.stl", "pitch": 0.4, "kind": "object", **MM}, ("survived",), files={"a.stl": _two_bodies}))
case("remesh-smoothed-away", "cad.remesh", "bad", "a shrink of 0.8 mm eats the two 1 mm thick wings of a part and leaves only its hub", "heldout",
     lambda: go("remesh", {"file": "a.stl", "pitch": 0.4, "offset": -0.8, "kind": "object", **MM}, ("survived",), files={"a.stl": lambda p: bd.export_stl(
         bd.Box(8, 8, 8) + bd.Box(50, 30, 1), p)}))
case("remesh-clean", "cad.remesh", "good", "one sphere, 10 mm", "heldout", lambda: go("remesh", {"file": "a.stl", "pitch": 0.4, "kind": "object", **MM}, files={
    "a.stl": lambda p: trimesh.creation.icosphere(radius=5).export(p)}))

# ------------------------------------------------------------------------------------------------ flat parts
SHEET = {"w": 300, "h": 300, "thick": 6}
RECT = lambda x, y, w, h: [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
CIRC = lambda x, y, r: [[x + r * np.cos(a), y + r * np.sin(a)] for a in np.linspace(0, 2 * np.pi, 48, endpoint=False)]
PL = lambda holes=(), outline=None: [{"name": "a", "outline": outline or RECT(0, 0, 70, 40), "holes": list(holes), "thick": 6, "material": "acrylic"}]
parts("laser-no-sheet", "bad", "a 1 mm bar in 6 mm acrylic; no sheet was given, so the laser check never looked", "dev", PL([RECT(10, 10, 20, 20), RECT(31, 10, 20, 20)]), by=("laser",))
parts("laser-short-thin-bar", "bad", "a 1 mm wide, 5 mm long bar between two windows in 6 mm acrylic: thinner than the sheet", "dev", PL([RECT(10, 15, 20, 5), RECT(31, 15, 20, 5)]), by=("laser",), sheet=SHEET)
parts("laser-thin-tooth", "bad", "a 1 mm wide, 5 mm long tooth on the edge of 6 mm acrylic", "heldout", PL(outline=[[0, 0], [70, 0], [70, 40], [36, 40], [36, 45], [35, 45], [35, 40], [0, 40]]), by=("laser",), sheet=SHEET)
parts("cnc-narrow-slot", "bad", "a 1 x 10 mm slot and a 6 mm bit", "dev", PL([RECT(20, 15, 10, 1)]), by=("cnc",), sheet=SHEET, cnc={"tool_d": 6})
parts("cnc-small-hole", "bad", "a 2 mm hole and a 6 mm bit", "heldout", PL([CIRC(30, 20, 1)]), by=("cnc",), sheet=SHEET, cnc={"tool_d": 6})
parts("cnc-narrow-notch", "bad", "a notch 3 mm wide and 5 mm deep in the edge, and a 6 mm bit", "heldout", PL(outline=[[0, 0], [70, 0], [70, 40], [38, 40], [38, 35], [35, 35], [35, 40], [0, 40]]), by=("cnc",), sheet=SHEET, cnc={"tool_d": 6})
parts("flat-plate-fine", "good", "a 20 x 14 mm window with square corners and an 8 mm hole, 6 mm bit, webs over 8 mm", "dev", PL([RECT(10, 12, 20, 14), CIRC(50, 20, 4)]), sheet=SHEET, cnc={"tool_d": 6})
parts("flat-plate-tabs", "good", "tabs 8 x 6 mm on the edge, gaps 8 mm wide, 6 mm bit and sheet, one 45 degree corner", "heldout",
      PL(outline=[[0, 0], [70, 0], [70, 30], [60, 40], [44, 40], [44, 46], [36, 46], [36, 40], [28, 40], [28, 46], [20, 46], [20, 40], [0, 40]]), sheet=SHEET, cnc={"tool_d": 6})

# ------------------------------------------------------------------------------------------------ standing
parts("stands-by-volume-not-mass", "bad", "a steel bar overhangs an oak base: centre of mass at x = 169 mm by density (oak 0.75, steel 7.85 g/cm3), the base ends at 100; by volume it is at 42", "dev",
      [P("base", box((200, 200, 20), (0, 0, 10)), "white_oak"), P("bar", box((400, 20, 20), (250, 0, 30)), "steel")], by=("stands",), kind="furniture")
parts("stands-tips", "bad", "an oak shelf cantilevered past its foot: centre of mass 150 mm outside", "dev",
      [P("foot", box((60, 200, 300), (0, 0, 150)), "white_oak"), P("shelf", box((900, 200, 60), (420, 0, 330)), "white_oak")], by=("stands",), kind="furniture")
parts("stands-heavy-base", "good", "a steel base under a wide ply panel: centre of mass at x = 71 mm by density (7.85, 0.68), inside the 100 mm base; by volume it is at 286", "heldout",
      [P("base", box((200, 200, 20), (0, 0, 10)), "steel"), P("panel", box((1000, 200, 10), (400, 0, 25)), "birch_ply")], kind="furniture")
parts("stands-on-a-ball", "bad", "a 100 mm radius ball foot under a 600 mm post: the centre of mass is above the ball's centre, so it falls over from any touch (energy m g (R + (h - R) cos t) has its maximum at t = 0 when h > R)", "heldout",
      [P("foot", {"prim": "sphere", "r": 100, "at": [0, 0, 100]}, "white_oak"), P("post", box((150, 150, 600), (0, 0, 500)), "white_oak")], by=("stands",), kind="furniture", allow_overlap=[["foot", "post"]])

# ------------------------------------------------------------------------------------------------ what was exported
parts("build-with-checks-off", "bad", "two parts share 500 mm3; the job says check: false, the run must not read as clean", "dev",
      [P("a", box((10, 10, 10))), P("b", box((10, 10, 10), (5, 0, 0)))], by=("all",), verb="build", check=False, export=["stl"])
pymodel("step-leaves-out-a-part", "bad", "the STEP of a two-part model holds one part: the sculpted one cannot be written", "dev",
        "m = Model('t')\nm.solid('a', Box(10, 10, 10), 'steel')\nm.mesh('b', trimesh.creation.icosphere(radius=3).apply_translation((0, 0, 8)), 'steel')\nreturn m", by=("step",), verb="build", export=["step"])
pymodel("step-not-written", "bad", "a STEP is asked for, none can be written (the only part is a mesh)", "heldout",
        "m = Model('t')\nm.mesh('b', trimesh.creation.icosphere(radius=3), 'steel')\nreturn m", by=("step",), verb="build", export=["step"])


def _step_ok(vol, cen):
    def f(r):
        s = bd.import_step(r["outputs"]["step"])
        c = s.center(bd.CenterOf.MASS)
        ok = abs(s.volume - vol) < 1e-3 * vol and np.linalg.norm(np.array([c.X, c.Y, c.Z]) - cen) < 1e-2
        return ok, f"volume {s.volume:.1f} want {vol:.1f}, centre {c}"
    return f


def _mesh_ok(kind, size):
    def f(r):
        o = r["outputs"][kind]
        e = trimesh.load(o[0] if isinstance(o, list) else o, force="mesh").extents
        return bool(np.allclose(e, size, rtol=1e-4)), f"{e} want {size}"
    return f


parts("step-inch-model", "good", "a 1 x 2 x 3 in block at x = 4 in reads back from STEP as 98322.4 mm3 centred at 101.6 mm", "dev", [P("a", box((1, 2, 3), (4, 0, 0)))], verb="build", units="in", export=["step"],
      good=_step_ok(6 * 25.4 ** 3, [101.6, 0, 0]))
parts("step-plate-placed", "good", "a 20 x 10 x 3 plate standing in the yz plane at x = 7 reads back at its centre (5.5, 10, 5)", "heldout",
      [{"name": "a", "outline": RECT(0, 0, 20, 10), "thick": 3, "frame": {"u": [0, 1, 0], "v": [0, 0, 1], "w": [-1, 0, 0], "origin": [7, 0, 0]}}], verb="build", export=["step"], good=_step_ok(600, [5.5, 10, 5]))
parts("stl-inch-model", "good", "a 1 x 2 x 3 in block exports as a 25.4 x 50.8 x 76.2 mm STL", "dev", [P("a", box((1, 2, 3)))], verb="build", units="in", export=["stl"], good=_mesh_ok("stl", [25.4, 50.8, 76.2]))
parts("glb-metres-y-up", "good", "a 10 x 20 x 30 mm block exports as a GLB 0.01 x 0.03 x 0.02 m (Y up)", "heldout", [P("a", box((10, 20, 30)))], verb="build", export=["glb"], good=_mesh_ok("glb", [0.01, 0.03, 0.02]))

# ------------------------------------------------------------------------------------------------ joinery (inches)
JT = "m = Model('t', 'in', 'furniture', checks={'stands': False})\nstick(m, 'leg', (0, 0, 0), (1.75, 1.75, 17), grain='z')\nstick(m, 'rail', (%s, 0.4, 13), (12, 1.15, 16), grain='x')\nmortise_tenon(m, 'rail', 'leg', '-x', %s)\nreturn m"
pymodel("mortise-bottom-gap", "bad", "the mortise is 1/2 in deeper than the tenon; the rule in joinery.py allows 1/16", "dev", JT % ("1.75", "0.75, 0.375, (0.5, 0.5), bottom=0.5"), by=("joinery",))
pymodel("rail-shoulder-gap", "bad", "the rail's shoulder stops 0.3 in short of the leg: the joint has no shoulder contact", "heldout", JT % ("2.05", "1.05, 0.375, (0.5, 0.5)"), by=("joinery", "attached"))
pymodel("mortise-tenon-good", "good", "a 3/4 in tenon in a 1 3/4 in leg, 0.69 in walls, 1 in from the end", "dev", JT % ("1.75", "0.75, 0.375, (0.5, 0.5)"))

# ------------------------------------------------------------------------------------------------ mechanisms
BASE = "m.add('base', shape=Pos(0, 0, -8) * Box(400, 400, 5)%s)\n"
ARM = lambda L, t, more="": f"m.add('arm', shape=Pos({L / 2}, 0, 5) * Box({L}, {t}, 10))\nm.revolute('swing', 'base', 'arm'{more})\n"
PIN = lambda r, deg, d: " + Pos(%r, %r, 0) * Cylinder(%r, 20)" % (float(r * np.cos(np.radians(deg))), float(r * np.sin(np.radians(deg))), d / 2)
mech("blade-through-pin", "bad", "a 0.5 mm blade swings through a 1 mm pin at r = 80, 13 deg: it is inside the pin for about 1 degree, between the 5 and the 2 degree samples", "dev", BASE % PIN(80, 13, 1) + ARM(100, 0.5), by=("motion", "limits"))
mech("blade-clears-pin", "good", "the same blade 75 mm long: its tip passes 4.5 mm inside the pin", "dev", BASE % PIN(80, 13, 1) + ARM(75, 0.5))
mech("fin-through-wire", "bad", "a 0.2 mm fin slides 200 mm past a 0.4 mm wire at x = 100.55, between the samples", "heldout",
     BASE % " + Pos(100.55, 0, 0) * Cylinder(0.2, 20)" + "m.add('fin', shape=Pos(0, 0, 5) * Box(0.2, 30, 10))\nm.prismatic('slide', 'base', 'fin', axis=(1, 0, 0), limits=(0, 200))", by=("motion", "limits"))
mech("geared-blade-aliased", "bad", "a follower turns 72 times as fast, so it stands at 0 deg at every one of the 72 sampled poses; it hits a pin at 30 deg", "heldout",
     BASE % PIN(80, 30, 2) + "m.add('wheel', shape=Pos(0, 0, 30) * Cylinder(20, 5))\nm.revolute('crank', 'base', 'wheel')\n" + ARM(100, 2, ", mimic=gear('crank', 72)"), by=("motion", "limits"))
mech("journal-close", "good", "a 10 mm shaft turning in a 10.4 mm bore: 0.2 mm all round, over the 0.15 floor", "heldout",
     "m.add('block', shape=Box(40, 40, 20) - Cylinder(5.2, 20))\nm.add('shaft', shape=Cylinder(5, 40))\nm.revolute('spin', 'block', 'shaft')")
mech("follower-past-its-limit", "bad", "the follower is geared 3:1 to a joint that turns 0 to 90, so it reaches 270 deg; its own limits are -30 to 30", "dev",
     BASE % "" + "m.add('a', shape=Pos(-100, 0, 5) * Box(20, 20, 10))\nm.add('b', shape=Pos(0, 0, 5) * Box(20, 20, 10))\nm.revolute('ja', 'base', 'a', limits=(0, 90))\nm.revolute('jb', 'base', 'b', origin=T(100), limits=(-30, 30), mimic=gear('ja', 3))", by=("limits", "mobility"))
mech("follower-within-limit", "good", "the same pair geared 1:4: the follower reaches 22.5 deg of its 30", "heldout",
     BASE % "" + "m.add('a', shape=Pos(-100, 0, 5) * Box(20, 20, 10))\nm.add('b', shape=Pos(0, 0, 5) * Box(20, 20, 10))\nm.revolute('ja', 'base', 'a', limits=(0, 90))\nm.revolute('jb', 'base', 'b', origin=T(100), limits=(-30, 30), mimic=gear('ja', 0.25))")
mech("home-outside-limits", "bad", "the joint may turn 20 to 90 deg and is drawn at 0", "heldout", BASE % "" + ARM(50, 5, ", limits=(20, 90)"), by=("limits", "mobility"))
mech("limits-reversed", "bad", "limits given as 90 to 20", "heldout", BASE % "" + ARM(50, 5, ", limits=(90, 20), home=45"), by=("limits", "mobility"))
mech("mimic-of-nothing", "bad", "a joint follows 'crnk', which does not exist", "dev", BASE % "" + ARM(50, 5, ", mimic=gear('crnk', 2)"), by=("limits", "mobility"))
mech("mimic-circle", "bad", "two joints each follow the other, so neither has a value", "heldout",
     BASE % "" + "m.add('a', shape=Pos(-100, 0, 5) * Box(20, 20, 10))\nm.add('b', shape=Pos(100, 0, 5) * Box(20, 20, 10))\nm.revolute('ja', 'base', 'a', mimic=gear('jb', 1))\nm.revolute('jb', 'base', 'b', mimic=gear('ja', 1))", by=("limits", "mobility"))
mech("axis-zero", "bad", "a revolute about the axis (0, 0, 0)", "dev", BASE % "" + ARM(50, 5, ", axis=(0, 0, 0)"), by=("limits", "mobility"))
mech("joint-mirrors-part", "bad", "the joint origin is a reflection: the child in the assembly is the mirror image of the part that would be made", "dev",
     BASE % "" + "m.add('hand', shape=Pos(10, 5, 5) * Box(20, 10, 10) + Pos(3, 15, 5) * Box(6, 10, 10))\nm.fixed('f', 'base', 'hand', origin=np.diag([-1.0, 1, 1, 1]))", by=("mobility", "constraints"))
mech("joint-scales-part", "bad", "the joint origin carries a 25.4 scale, so the assembled child is 25 times the part", "heldout",
     BASE % "" + "m.add('k', shape=Pos(0, 0, 5) * Box(2, 2, 2))\nm.fixed('f', 'base', 'k', origin=np.diag([25.4, 25.4, 25.4, 1]))", by=("mobility", "constraints"))
mech("open-mesh-part-clash", "bad", "a block read as an open mesh (two triangles missing) sits 5 mm deep in the base", "dev",
     "m.add('base', shape=Box(50, 50, 20))\nb = trimesh.creation.box((20, 20, 20))\nb.apply_translation((0, 0, 15))\nm.add('block', mesh=trimesh.Trimesh(b.vertices, b.faces[2:], process=False))\nm.fixed('f', 'base', 'block')", by=("motion", "solids"))
mech("inverted-mesh-part-clash", "bad", "a block whose mesh is inside out sits 5 mm deep in the base", "heldout",
     "m.add('base', shape=Box(50, 50, 20))\nb = trimesh.creation.box((20, 20, 20))\nb.apply_translation((0, 0, 15))\nm.add('block', mesh=trimesh.Trimesh(b.vertices, b.faces[:, ::-1], process=False))\nm.fixed('f', 'base', 'block')", by=("motion", "solids"))
mech("tiny-pin-in-solid", "bad", "a 0.6 x 1.4 mm pin (0.40 mm3) is fixed inside a solid plate with no hole", "heldout", "m.add('plate', shape=Box(20, 20, 5))\nm.add('pin', shape=Cylinder(0.3, 1.4))\nm.fixed('f', 'plate', 'pin')", by=("motion",))
mech("fixed-joint-in-the-air", "bad", "a part is 'fixed' to a base it is 50 mm away from; nothing joins them", "dev", "m.add('base', shape=Box(50, 50, 10))\nm.add('lid', shape=Box(50, 50, 10))\nm.fixed('f', 'base', 'lid', origin=T(0, 0, 60))", by=("mates",))
mech("thin-part-no-process", "bad", "a tube with a 0.05 mm wall and no process named, so no wall rule was applied", "dev", "m.add('tube', shape=Cylinder(10, 30) - Cylinder(9.95, 30))\nm.add('b', shape=Pos(0, 0, 20) * Box(30, 30, 10))\nm.fixed('f', 'tube', 'b')\nm.mate('tube', 'b')", by=("walls",))
mech("pocket-floor-thin", "bad", "a plate cut part 10 mm thick has a 30 mm pocket that leaves a 0.2 mm floor", "heldout",
     "m.add('p', shape=Box(60, 60, 10) - Pos(0, 0, 0.2) * Box(30, 30, 10), process='plate_cut')\nm.add('b', shape=Pos(0, 0, 10) * Box(60, 60, 10), process='milled')\nm.fixed('f', 'p', 'b')\nm.mate('p', 'b')", by=("walls",))
mech("two-arms-meet", "bad", "two 60 mm arms 100 mm apart: each can swing alone, both turned inward they overlap by 20 mm", "dev",
     BASE % "" + "m.add('a', shape=Pos(0, 30, 5) * Box(8, 60, 10))\nm.add('b', shape=Pos(0, 30, 5) * Box(8, 60, 10))\nm.revolute('ja', 'base', 'a', origin=T(-50), limits=(-90, 0))\nm.revolute('jb', 'base', 'b', origin=T(50), limits=(0, 90))", by=("combinations", "motion", "limits"))
FIT = "m.add('shaft', shape=Cylinder(%s, 30))\nm.add('ring', shape=%s)\nm.fixed('f', 'shaft', 'ring')\nm.allow('shaft', 'ring', max_mm3=1e6, why='fit')\nm.fit('shaft', 'ring', %s, %s)"
mech("fit-shaft-1mm-too-big", "bad", "a 12 mm shaft in a 10 mm bore is checked as a running fit of 0.02 to 0.5 mm; the ring is thin (12.8 mm outside)", "dev", FIT % ("6", "Cylinder(6.4, 10) - Cylinder(5, 10)", 0.02, 0.5), by=("fits",))
mech("fit-reversed", "bad", "shaft and bore are named the wrong way round", "dev", FIT.replace("m.fit('shaft', 'ring'", "m.fit('ring', 'shaft'") % ("5", "Cylinder(8, 10) - Cylinder(5.1, 10)", 0.02, 0.2), by=("fits",))
mech("fit-bell-mouth", "bad", "the bore is 10.1 mm only in its middle 4 mm and 12 mm at both ends: the radial gap reaches 1.0 mm, the fit allows 0.1", "heldout",
     FIT % ("5", "Cylinder(8, 20) - Cylinder(5.05, 20) - Pos(0, 0, 7) * Cylinder(6, 10) - Pos(0, 0, -7) * Cylinder(6, 10)", 0.02, 0.1), by=("fits",))
mech("fit-right", "good", "a 10 mm shaft in a 10.2 mm bore: 0.1 mm radial, asked 0.02 to 0.2", "dev", FIT % ("5", "Cylinder(8, 10) - Cylinder(5.1, 10)", 0.02, 0.2))
mech("no-parts", "bad", "a mechanism with no parts", "heldout", "pass", by=("constraints", "mobility"))
mech("hinged-arm", "good", "a 60 mm arm on a base, limits 0 to 120, clear all the way", "heldout", BASE % "" + ARM(60, 8, ", limits=(0, 120)"))


def _mates_off(key, by):
    src = "from build123d import *\nfrom phlasma.cad.mech import Mech, T\ndef build(p):\n    m = Mech('t')\n    m.add('a', shape=Box(50, 50, 5))\n    m.add('b', shape=Pos(0, 0, 10) * Box(10, 10, 10))\n    m.revolute('j', 'a', 'b')\n    return m\n"
    return lambda: go("mech_mates", {"model": "m.py", "n": 5, key: False}, (by,), files={"m.py": src})


case("mates-sweep-off", "cad.mech_mates", "bad", "sweep: false, yet pose agreement is reported as checked", "dev", _mates_off("sweep", "pose_agreement"))
case("mates-mobility-off", "cad.mech_mates", "bad", "mobility: false, yet mobility is reported as checked", "heldout", _mates_off("mobility", "mobility"))

# ------------------------------------------------------------------------------------------------ STEP files
EYE = np.eye(4)


def _at(x=0, y=0, z=0):
    M = np.eye(4)
    M[:3, 3] = (x, y, z)
    return M


def _write(path, ps, joints=True):
    from phlasma.cad import nx
    js = [{"name": f"j{i}", "kind": "fixed", "parent": ps[0][0], "child": p[0], "origin": EYE.tolist(), "axis": [0, 0, 1], "limits": None, "home": 0.0} for i, p in enumerate(ps) if i] if joints else []
    nx.write_assembly([{"name": n, "shape": s, "M": M, "material": "steel", "meta": {}} for n, s, M in ps], path, "asm", js)


def _swapped(first, then):
    """write `first` (STEP + its .nx.json), then replace only the STEP by `then`: the hand-off file no longer matches its own record"""
    def w(path):
        _write(path, first)
        alt = path.replace("a.step", "alt.step")
        _write(alt, then)
        os.replace(alt, path)
    return w


PAIR = lambda M=None, s=10: [("plate", bd.Box(40, 40, 5), EYE), ("knob", bd.Box(s, s, 10), _at(0, 0, 7.5) if M is None else M)]
step = lambda id, truth, why, split, w, by=(), verb="nx_check", good=None: case(id, f"cad.{verb}", truth, why, split, lambda: go(verb, {"step": "a.step"}, by, good, {"a.step": w}))
step("step-part-moved", "bad", "the STEP has the knob 25 mm off the place its own .nx.json records", "dev", _swapped(PAIR(), PAIR(_at(25, 0, 7.5))), by=("placements", "roundtrip", "sidecar"))
step("step-part-shrunk", "bad", "the STEP's knob is 8 mm where the .nx.json records 10 mm", "heldout", _swapped(PAIR(), PAIR(s=8)), by=("solids", "roundtrip", "sidecar"))
step("step-part-lost", "bad", "the STEP lacks the knob that its .nx.json lists", "heldout", _swapped(PAIR() + [("cap", bd.Box(5, 5, 5), _at(0, 0, 15))], PAIR()), by=("constraints", "roundtrip", "sidecar"))
OPENBOX = lambda: bd.Shell(bd.Box(20, 20, 20).faces()[:-1])
step("step-open-shell", "bad", "the file holds five faces of a box, no solid", "dev", lambda p: _write(p, [("a", OPENBOX(), EYE)]), by=("solids",))
step("step-import-open-shell", "bad", "importing the same five faces must not read as a clean import of a part", "heldout", lambda p: _write(p, [("a", OPENBOX(), EYE)]), by=("solids",), verb="nx_import")
step("step-written-clean", "good", "a plate and a knob, written and read back untouched", "dev", lambda p: _write(p, PAIR()))
step("step-repeated-part", "good", "one plate with the same knob used four times", "heldout", lambda p: _write(p, PAIR()[:1] + [(f"knob{i}", bd.Box(6, 6, 10), _at(10 * (-1) ** i, 10 * (-1) ** (i // 2), 7.5)) for i in range(4)]))


def _notch(p):
    L = bd.extrude(bd.Polygon((0, 0), (40, 0), (40, 10), (10, 10), (10, 40), (0, 40), align=None), 10)
    _write(p, [("ell", L, EYE), ("block", bd.Pos(30, 30, 15) * bd.Box(10, 10, 10), EYE)])


def _nested_corner(p):
    a = bd.Pos(20, 20, 10) * bd.Box(40, 40, 20) - bd.Pos(30, 30, 10) * bd.Box(40, 40, 20)          # an L with its inner corner at (10, 10)
    a = bd.fillet([e for e in a.edges().filter_by(bd.Axis.Z) if abs(e.center().X - 10) < 1e-6 and abs(e.center().Y - 10) < 1e-6], 5.3)
    b = bd.Pos(20.3, 20.3, 10) * bd.Box(20, 20, 10)
    b = bd.fillet([e for e in b.edges().filter_by(bd.Axis.Z) if abs(e.center().X - 10.3) < 1e-6 and abs(e.center().Y - 10.3) < 1e-6], 5.0)
    _write(p, [("ell", a, EYE), ("block", b, EYE)])


def _pin_short(p):
    _write(p, [("plate", bd.Box(40, 40, 10) - bd.Cylinder(5.1, 10), EYE), ("pin", bd.Cylinder(5, 20), _at(0, 0, 15.5))])


def _hinge(p, split=False):
    def leaf(w, x):
        b = bd.Pos(x, 0, 0) * bd.Box(w, 20, 5) + bd.Cylinder(8, 5)
        if not split:
            return b - bd.Cylinder(5.1, 10)
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut             # cut one half of the hole, then the other: the bore is two 180 degree faces, as several CAD systems write it
        h = bd.Cylinder(5.1, 10) & (bd.Pos(0, 10, 0) * bd.Box(40, 20, 20))
        s = BRepAlgoAPI_Cut(b.solids()[0].wrapped, h.solids()[0].wrapped).Shape()
        s = BRepAlgoAPI_Cut(s, h.rotate(bd.Axis.Z, 180).solids()[0].wrapped).Shape()
        return bd.Shape(s).solids()[0]
    _write(p, [("leaf_a", leaf(80, -35), EYE), ("leaf_b", leaf(40, 20), _at(0, 0, 5)), ("pin", bd.Cylinder(5, 10), _at(0, 0, 2.5))])


ONE_REV = lambda r: (r["metrics"]["revolute"] == 1, r["metrics"])
MATED = ("every_part_mated",)
step("mates-plane-no-contact", "bad", "the block's underside is in the plane of the L's top face but over its empty notch: they do not touch", "dev", _notch, MATED, "step_mates")
step("mates-nested-fillets", "bad", "a block with one rounded corner floats 0.3 mm inside the rounded corner of an L: two fillets are not a pin in a hole", "dev", _nested_corner, MATED, "step_mates")
step("mates-pin-above-hole", "bad", "the pin ends 0.5 mm above its hole", "heldout", _pin_short, MATED, "step_mates")
step("mates-hinge", "good", "two leaves on one 10 mm pin in 10.2 mm holes: one revolute", "dev", _hinge, verb="step_mates", good=ONE_REV)
step("mates-hinge-split-bores", "good", "the same hinge, each bore written as two half cylinders", "heldout", lambda p: _hinge(p, True), verb="step_mates", good=ONE_REV)
