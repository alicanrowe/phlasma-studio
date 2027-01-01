"""Blind set 2: shop-floor and student mistakes, written by someone who had NOT read phlasma/, the tests or docs/benchmarks.

Sources used: docs/VERBS.md, docs/TUTORIAL.md, README.md, examples/, harness.py, and what PHLASMA prints (`cad schema`, error messages listing known keys).
Syntax was learned by running small throw-away jobs; none of the cases below had been run before the set was frozen.
Every truth is by construction or by the hand calculation in `why`. Scoring is strict: exit status ok = "pass", also when the run lists something
under not_checked (the detail then says so); exit 2 = refused; exit 3 = fail; exit 4 (a raw exception) = crash."""
import contextlib
import io
import json
import math
import os
import runpy
import sys
import tempfile

from tests.breakit.harness import Case

CASES = []
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Crash(Exception):
    pass


def cad(verb, job, read=None):
    """Run `phlasma --out D cad <verb> job.json` (the command line's own entry point) and turn its exit status into a verdict."""
    d = tempfile.mkdtemp(prefix="blind2_")
    jf, out = os.path.join(d, "job.json"), os.path.join(d, "out")
    with open(jf, "w") as f:
        json.dump(job, f)
    so, se, argv = io.StringIO(), io.StringIO(), sys.argv
    sys.argv = ["phlasma", "--out", out, "cad", verb, jf]
    try:
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            try:
                runpy.run_module("phlasma", run_name="__main__")
                rc = 0
            except SystemExit as e:
                rc = e.code or 0
    finally:
        sys.argv = argv
    msgs = []
    for ln in (so.getvalue() + se.getvalue()).splitlines():
        with contextlib.suppress(ValueError, AttributeError):
            m = json.loads(ln)
            if m.get("lvl") == "error":
                msgs.append(str(m.get("msg")))
    r = {}
    with contextlib.suppress(OSError, ValueError):
        r = json.load(open(os.path.join(out, "run.json")))
    bad = [k for k, v in (r.get("checks") or {}).items() if isinstance(v, dict) and not v.get("pass")]
    nc = [x.get("check") for x in (r.get("not_checked") or [])]
    f = ((r.get("checks") or {}).get("no_requirement_failed") or {}).get("failed")
    err = [v["error"] for v in (r.get("checks") or {}).values() if isinstance(v, dict) and v.get("error")]
    detail = "; ".join(x for x in (" ".join(msgs), f"failed {bad}" if bad else "", str(f) if f else "", str(err) if err else "", f"not checked {nc}" if nc else "") if x)
    if rc == 4:
        raise Crash(detail)
    v = {0: "pass", 2: "refused", 3: "fail"}[rc]
    if v == "pass" and read and not read(out):
        return "fail", "output is not what was asked for"
    return v, detail


def C(name, area, truth, why, run, source=""):
    CASES.append(Case("blind2/" + name, area, truth, why, run, "heldout", source))


def tmp(name):
    return os.path.join(tempfile.mkdtemp(prefix="blind2_"), name)


def step(shape, label="part", name="part.step", unit="MM"):
    from build123d import Unit, export_step
    shape.label = label
    p = tmp(name)
    export_step(shape, p, unit=getattr(Unit, unit))
    return p


def B():
    import build123d
    return build123d


def box(x, y, z, at=(0, 0, 0)):
    return B().Pos(*at) * B().Box(x, y, z)


def cyl(d, h, at=(0, 0, 0), axis="z"):
    c = B().Cylinder(d / 2, h)
    c = B().Rot(Y=90) * c if axis == "x" else B().Rot(X=90) * c if axis == "y" else c
    return B().Pos(*at) * c


# ------------------------------------------------------------------ build / check / check_mesh
def nb(size, at=(0, 0, 0)):
    return {"prim": "box", "size": list(size), "at": list(at)}


def nc(d, h, at=(0, 0, 0), rot=None):
    return {"prim": "cylinder", "r": d / 2, "h": h, "at": list(at), **({"rot": rot} if rot else {})}


def cut(*items):
    return {"op": "cut", "items": list(items)}


def part(name, tree, material="aluminium"):
    return {"name": name, "material": material, "tree": tree}


def model(parts, kind="machine", units="mm", **k):
    return {"name": "job", "units": units, "kind": kind, "parts": parts, **k}


C("dowel-oversize", "check", "bad", "6.1 mm dowel in a 6.0 mm reamed hole, 10 mm deep: 0.05 mm radial overlap, pi/4(6.1^2-6.0^2)*10 = 9.5 mm3 of steel in the same place; nobody declared a press",
  lambda: cad("check", model([part("plate", cut(nb([40, 40, 10]), nc(6, 12, (0, 0, -6)))), part("dowel", nc(6.1, 10, (0, 0, -5)), "steel")])))


def bolts(pitch_low):
    top = cut(nb([90, 30, 6], (0, 0, 3)), nc(6.4, 10, (-25, 0, -1)), nc(6.4, 10, (25, 0, -1)))
    h = pitch_low / 2
    low = cut(nb([90, 30, 6], (0, 0, -3)), nc(6.4, 10, (-h, 0, -8)), nc(6.4, 10, (h, 0, -8)))
    return model([part("top", top), part("low", low)] + [part(f"bolt{i}", nc(6, 11.9, (s * 25, 0, -5.95)), "steel") for i, s in enumerate((-1, 1))])


C("bolt-pattern-51-on-50", "check", "bad", "top plate drilled at 50 mm pitch, bottom at 51: holes 0.5 mm off each side, clearance is 0.2 mm radial, so the M6 bolts hit the bottom plate by 0.3 mm",
  lambda: cad("check", bolts(51)))
C("bolt-pattern-50.3-in-clearance", "check", "good", "same plates, bottom pitch 50.3: 0.15 mm off per side inside 0.2 mm radial clearance, the bolts go in",
  lambda: cad("check", bolts(50.3)))
C("screw-bottoms-out", "check", "bad", "M6x20 through a 10 mm plate into an 8 mm deep blind hole: the shank needs 10 mm, so 2 mm of screw is inside solid metal (drilled 6.2 so threads are not the cause)",
  lambda: cad("check", model([part("lid", cut(nb([40, 40, 10], (0, 0, 5)), nc(6.6, 12, (0, 0, -1)))),
                              part("body", cut(nb([40, 40, 30], (0, 0, -15)), nc(6.2, 9, (0, 0, -8)))),
                              part("screw", nc(6, 20, (0, 0, -10)), "steel")])))
C("crosshole-near-face", "check", "bad", "8 mm cross hole with its centre 4.6 mm from the outer face leaves a 0.6 mm wall; the job asks for walls of at least 1.5",
  lambda: cad("check", model([part("block", cut(nb([40, 30, 20]), nc(8, 50, (0, 10.4, -25))))], checks={"walls": True, "wall_floor_mm": 1.5})))
C("two-holes-thin-web", "check", "bad", "two 10 mm holes on 10.7 mm centres leave a 0.7 mm web; the job asks for at least 1.5",
  lambda: cad("check", model([part("block", cut(nb([60, 40, 12]), nc(10, 20, (-5.35, 0, -10)), nc(10, 20, (5.35, 0, -10))))], checks={"walls": True, "wall_floor_mm": 1.5})))


def stand(top_x):
    # base 100x100x20, column 30x30x200, top 400x60x20 centred at top_x, all one density
    return model([part("base", nb([100, 100, 20], (0, 0, 10)), "walnut"), part("column", nb([30, 30, 200], (0, 0, 120)), "walnut"),
                  part("top", nb([400, 60, 20], (top_x, 0, 230)), "walnut")], kind="furniture")


C("stand-tips-over", "check", "bad", "base 0.2e6, column 0.18e6, top 0.48e6 mm3 with the top's centre at x 180: COM x = 0.48*180/0.86 = 100 mm, outside the 50 mm half base, so it falls over",
  lambda: cad("check", stand(180)))
C("stand-offset-but-stable", "check", "good", "same stand with the top's centre at x 50: COM x = 0.48*50/0.86 = 27.9 mm, inside the 50 mm half base",
  lambda: cad("check", stand(50)))
C("captive-ball-in-cage", "check", "good", "a 20 mm ball loose inside a ported cage (printed captive, holes of 14): touching nothing at the centre is what is wanted",
  lambda: cad("check", model([part("cage", cut(nb([40, 40, 40]), {"prim": "sphere", "r": 15}, nc(14, 60, (0, 0, -30)), nc(14, 60, (-30, 0, 0), [0, 90, 0]))), part("ball", {"prim": "sphere", "r": 10}, "steel")])))


def mesh(fn, **k):
    def go():
        import trimesh
        p = tmp("part.stl")
        fn(trimesh).export(p)
        return cad("check_mesh", {"files": [p], "units": "mm", **k})
    return go


def _missing(tm):
    m = tm.creation.cylinder(radius=10, height=20, sections=48)
    m.update_faces([i != 17 for i in range(len(m.faces))])
    return m


C("stl-missing-facet", "check_mesh", "bad", "a cylinder STL with one triangle deleted is open; a slicer fills or drops the layer", mesh(_missing))
C("stl-two-bodies-not-unioned", "check_mesh", "bad", "boss and plate exported together without a boolean union: the two closed shells pass through each other by 5 mm",
  mesh(lambda tm: tm.util.concatenate([tm.creation.box([40, 40, 10]), tm.creation.box([10, 10, 20], tm.transformations.translation_matrix([0, 0, 10]))])))
C("stl-mirrored-inside-out", "check_mesh", "bad", "a part mirrored by scaling x by -1 without flipping the triangles: every normal points inward, signed volume is negative",
  mesh(lambda tm: tm.Trimesh(tm.creation.box([40, 30, 10]).vertices * [-1, 1, 1], tm.creation.box([40, 30, 10]).faces, process=False)))
C("stl-ring-wall-3", "check_mesh", "good", "a ring 40 outside, 34 inside, 8 high: wall 3.0 everywhere, asked floor 2",
  mesh(lambda tm: tm.creation.annulus(r_min=17, r_max=20, height=8, sections=96), checks={"walls": True, "wall_floor_mm": 2}))

PL = {"type": "bbox", "size_mm": [60, 40, 10]}
C("inch-numbers-in-mm-job", "build", "bad", "a 4 x 4 x 0.5 inch plate typed into a mm job is 4 mm wide; the drawing says 101.6 x 101.6 x 12.7 mm",
  lambda: cad("build", model([part("plate", nb([4, 4, .5]))], requirements=[{"type": "bbox", "size_mm": [101.6, 101.6, 12.7]}])))
C("m6-clearance-drilled-6.0", "build", "bad", "drawing asks 6.6 mm clearance holes (ISO 273 medium for M6); the model has 6.0",
  lambda: cad("build", model([part("plate", cut(nb([60, 40, 10]), nc(6, 12, (-20, 0, -6)), nc(6, 12, (20, 0, -6))))], requirements=[PL, {"type": "holes", "d_mm": 6.6, "count": 2, "through": True}])),
  "ISO 273:1979 medium series")
C("through-hole-stops-short", "build", "bad", "the cutter was drawn 9.5 deep in a 10 mm plate: 0.5 mm skin left where the drawing says THRU",
  lambda: cad("build", model([part("plate", cut(nb([60, 40, 10]), nc(8, 9.5, (0, 0, -4.5 + .0))))], requirements=[PL, {"type": "holes", "d_mm": 8, "count": 1, "through": True}])))
C("plate-with-two-sizes", "build", "good", "60x40x10 plate, two 6.6 through holes and one 12 through: exactly what the drawing lists",
  lambda: cad("build", model([part("plate", cut(nb([60, 40, 10]), nc(6.6, 12, (-20, 0, -6)), nc(6.6, 12, (20, 0, -6)), nc(12, 12, (0, 0, -6))))],
                             requirements=[PL, {"type": "holes", "d_mm": 6.6, "count": 2, "through": True}, {"type": "holes", "d_mm": 12, "count": 1, "through": True}])))


# ------------------------------------------------------------------ feature_tree
def rect(w, h, id="s1"):
    return {"id": id, "type": "sketch", "plane": "XY", "points": {"a": [0, 0], "b": [w, 0], "c": [w, h], "d": [0, h]},
            "lines": {"ab": ["a", "b"], "bc": ["b", "c"], "cd": ["c", "d"], "da": ["d", "a"]},
            "constraints": [{"type": "fix", "p": "a", "x": 0, "y": 0}, {"type": "horizontal", "a": "ab"}, {"type": "length", "line": "ab", "d": w},
                            {"type": "perpendicular", "l1": "ab", "l2": "bc"}, {"type": "perpendicular", "l1": "bc", "l2": "cd"}, {"type": "perpendicular", "l1": "cd", "l2": "da"},
                            {"type": "length", "line": "bc", "d": h}]}


def circ(x, y, r, id, offset=0):
    return {"id": id, "type": "sketch", "plane": "XY", "offset": offset, "points": {"c": [x, y], "o": [0, 0]}, "circles": {"k": ["c", r if not isinstance(r, str) else 5]},
            "constraints": [{"type": "fix", "p": "o", "x": 0, "y": 0}, {"type": "fix", "p": "c", "x": x, "y": y}, {"type": "radius", "circle": "k", "r": r}]}


def ext(t, id="plate", sk="s1"):
    return {"id": id, "type": "extrude", "sketch": sk, "outer": ["ab", "bc", "cd", "da"], "depth": t}


def hole(sk, id, **k):
    return {"id": id, "type": "hole", "sketch": sk, "circles": ["k"], **(k or {"through": True})}


def tree(*fs, **k):
    return {"name": "part", "params": {"q": 1, **k.pop("params", {})}, "features": list(fs), **k}


C("fillet-bigger-than-half-width", "feature_tree", "bad", "6 mm corner radius on a 10 mm wide bar: two radii need 12 mm of width",
  lambda: cad("feature_tree", tree(rect(60, 10), ext(8), {"id": "f", "type": "fillet", "edges": "vertical", "r": 6})))
C("hole-breaks-out-of-edge", "feature_tree", "bad", "6 mm hole centred 2 mm from the plate edge: it opens 1 mm through the edge, and the drawing asks for a 6 mm hole in an 80x40 plate",
  lambda: cad("feature_tree", tree(rect(80, 40), ext(6), circ(40, 2, 3, "s2"), hole("s2", "h"), requirements=[{"type": "bbox", "size_mm": [80, 40, 6]}, {"type": "holes", "d_mm": 6, "count": 1, "through": True}])))
C("pattern-runs-off-plate", "feature_tree", "bad", "five holes at 20 mm pitch from x 10 on an 80 mm plate: the fifth is at x 90, in the air, so the part has four",
  lambda: cad("feature_tree", tree(rect(80, 40), ext(6), circ(10, 20, 2.5, "s2"), hole("s2", "h"), {"id": "p", "type": "pattern_linear", "of": "h", "count": 5, "step": [20, 0, 0]})))
C("bore-eats-the-boss", "feature_tree", "bad", "a table row opens the bore to 18 mm in a 16 mm boss: the boss is gone from that row's part",
  lambda: cad("feature_tree", tree(rect(80, 40), ext(6), circ(40, 20, 8, "s2", 6), {"id": "boss", "type": "extrude", "sketch": "s2", "circles": ["k"], "depth": 10},
                                   circ(40, 20, "$bore_r", "s3"), hole("s3", "bore"), params={"bore_r": 5}, table=[{"bore_r": 6}, {"bore_r": 9}])))
C("blind-hole-deeper-than-stock", "feature_tree", "bad", "a 12 mm deep blind hole in a 10 mm plate comes out the other side; the drawing says blind, 12 deep",
  lambda: cad("feature_tree", tree(rect(60, 40), ext(10), circ(30, 20, 3, "s2"), hole("s2", "h", depth=12), requirements=[PL, {"type": "holes", "d_mm": 6, "count": 1, "through": False, "depth_mm": 12}])))
C("diameter-typed-as-radius", "feature_tree", "bad", "the drawing calls for a 10 mm hole; 10 was typed into the radius, so it is 20",
  lambda: cad("feature_tree", tree(rect(60, 40), ext(10), circ(30, 20, 10, "s2"), hole("s2", "h"), requirements=[PL, {"type": "holes", "d_mm": 10, "count": 1, "through": True}])))
C("plate-four-holes-good", "feature_tree", "good", "80x40x6 plate, four 5 mm holes at 20 pitch from x 10 (last at 70): volume 80*40*6 - 4*pi/4*25*6 = 18728.8 mm3",
  lambda: cad("feature_tree", tree(rect(80, 40), ext(6), circ(10, 20, 2.5, "s2"), hole("s2", "h"), {"id": "p", "type": "pattern_linear", "of": "h", "count": 4, "step": [20, 0, 0]},
                                   requirements=[{"type": "bbox", "size_mm": [80, 40, 6]}, {"type": "holes", "d_mm": 5, "count": 4, "through": True}, {"type": "volume", "value_mm3": 80 * 40 * 6 - 4 * math.pi / 4 * 25 * 6}])))
C("fillet-full-round-almost", "feature_tree", "good", "4.9 mm radius on the ends of a 10 mm bar: 0.2 mm of flat is left, unusual but makeable",
  lambda: cad("feature_tree", tree(rect(60, 10), ext(8), {"id": "f", "type": "fillet", "edges": "vertical", "r": 4.9})))


# ------------------------------------------------------------------ part_check
def pc(shape, *req):
    return lambda: cad("part_check", {"step": step(shape()), "requirements": list(req)})


def lbracket(sign=1):
    return box(80, 40, 8) - cyl(6.6, 20, (sign * 30, 10, 0)) - cyl(10, 20, (sign * 10, -8, 0))


LB = [{"type": "bbox", "size_mm": [80, 40, 8]}, {"type": "holes", "d_mm": 6.6, "count": 1, "through": True, "at": [[30, 10, 0]]}, {"type": "holes", "d_mm": 10, "count": 1, "through": True, "at": [[10, -8, 0]]}]
C("wrong-hand-part", "part_check", "bad", "the left-hand part was made from the right-hand drawing: same size, same holes, mirrored in x", pc(lambda: lbracket(-1), *LB))
C("right-hand-part", "part_check", "good", "the right-hand part against its own drawing", pc(lambda: lbracket(1), *LB))


def cbore(depth):
    return box(60, 40, 10) - cyl(6.6, 20) - cyl(11, depth, (0, 0, 5 - depth / 2))


CB = [PL, {"type": "holes", "d_mm": 6.6, "count": 1}, {"type": "holes", "d_mm": 11, "count": 1, "depth_mm": 6.5}]
C("counterbore-1mm-shallow", "part_check", "bad", "M6 cap head is 6 mm high; the counterbore is 5.5 deep instead of 6.5, so the head stands 0.5 proud", pc(lambda: cbore(5.5), *CB), "ISO 4762 head height k = 6 mm")
C("counterbore-right", "part_check", "good", "the same part with the counterbore at 6.5", pc(lambda: cbore(6.5), *CB))
C("m8-tap-drill-8.0", "part_check", "bad", "M8 tapped hole drilled 8.0 instead of 6.8: no thread can be cut", pc(lambda: box(60, 40, 10) - cyl(8, 20), PL, {"type": "holes", "d_mm": 6.8, "count": 1, "through": True}))


def flange(n, rot=0.0):
    f = cyl(120, 12) - cyl(50, 20)
    for i in range(n):
        a = math.radians(rot + 60 * i)
        f = f - cyl(9, 20, (47.5 * math.cos(a), 47.5 * math.sin(a), 0))
    return f


def pcd(rot=0.0):
    return [[round(47.5 * math.cos(math.radians(rot + 60 * i)), 6), round(47.5 * math.sin(math.radians(rot + 60 * i)), 6), 0] for i in range(6)]


FL = [{"type": "bbox", "size_mm": [120, 120, 12]}, {"type": "holes", "d_mm": 50, "count": 1, "through": True}, {"type": "holes", "d_mm": 9, "count": 6, "through": True, "at": pcd()},
      {"type": "bosses", "d_mm": 120, "count": 1}]
C("flange-five-of-six-holes", "part_check", "bad", "one of six bolt holes on the 95 mm circle was missed", pc(lambda: flange(5), *FL))
C("flange-holes-straddle", "part_check", "bad", "all six holes are there but the circle is turned 30 degrees: the bolts of the mating flange meet solid metal", pc(lambda: flange(6, 30), *FL))
C("flange-right", "part_check", "good", "flange 120 x 12, bore 50, six 9 mm holes on a 95 mm circle", pc(lambda: flange(6), *FL))
C("leftover-tool-body", "part_check", "bad", "the punch body was left in the file beside the plate: two solids, the drawing is for one", pc(lambda: B().Compound([box(60, 40, 10), box(5, 5, 5, (20, 10, 7.5 + 3))]), PL, {"type": "bodies", "count": 1}))
C("eccentric-bore", "part_check", "bad", "tube 30 outside, 20 bore set 0.4 mm off centre: the wall at +x is 4.6 and at -x 5.4, drawing says 5.0",
  pc(lambda: cyl(30, 40) - cyl(20, 60, (0.4, 0, 0)), {"type": "bbox", "size_mm": [30, 30, 40]}, {"type": "holes", "d_mm": 20, "count": 1, "through": True}, {"type": "bosses", "d_mm": 30, "count": 1},
     {"type": "wall", "at": [12.5, 0, 0], "dir": [1, 0, 0], "t_mm": 5.0}))


# ------------------------------------------------------------------ step_edit
def se(shape, ops, **k):
    return lambda: cad("step_edit", {"step": step(shape()), "ops": ops, **k})


def two(d2=6):
    return box(60, 40, 10) - cyl(6, 20, (22, 0, 0)) - cyl(d2, 20, (-22, 0, 0))


C("resize-breaks-edge", "step_edit", "bad", "opening a 6 mm hole to 20 mm with its centre 8 mm from the edge cuts through the edge: 2 mm of the hole is outside the part",
  se(lambda: two(5), [{"op": "resize_hole", "select": {"d_mm": 6}, "d_mm": 20}]))
C("moved-hole-runs-into-neighbour", "step_edit", "bad", "the 6 mm hole is moved 40 mm toward a 5 mm hole 44 mm away: centres 4 mm apart, radii sum 5.5, the two run together",
  se(lambda: two(5), [{"op": "move_hole", "select": {"d_mm": 6}, "by": [-40, 0, 0]}]))
C("edit-volume-not-expected", "step_edit", "bad", "the change note says open 6 to 8 mm, which removes pi/4(64-36)*10 = 219.9 mm3; the edit opens it to 10 and removes 502.7",
  se(lambda: two(5), [{"op": "resize_hole", "select": {"d_mm": 6}, "d_mm": 10}], expect={"volume_delta_mm3": -219.91}))
C("edit-ambiguous-hole", "step_edit", "bad", "'the 6 mm hole' on a part with two of them: editing either one is a guess", se(lambda: two(6), [{"op": "resize_hole", "select": {"d_mm": 6}, "d_mm": 7}]))
C("face-pushed-through-part", "step_edit", "bad", "the top face of a 10 mm plate is pushed down 12 mm: nothing is left", se(lambda: two(5), [{"op": "move_face", "select": {"normal": [0, 0, 1]}, "by_mm": -12}]))
C("edit-open-to-8", "step_edit", "good", "6 to 8 mm with the right expected volume and the new size stated",
  se(lambda: two(5), [{"op": "resize_hole", "select": {"d_mm": 6}, "d_mm": 8}], expect={"volume_delta_mm3": -math.pi / 4 * 28 * 10},
     requirements=[PL, {"type": "holes", "d_mm": 8, "count": 1, "through": True, "at": [[22, 0, 0]]}, {"type": "holes", "d_mm": 5, "count": 1, "through": True}]))
C("cross-drilled-oil-gallery", "step_edit", "good", "a 4 mm hole drilled from the side face across into an existing bore is how an oil gallery is made; it is meant to meet it",
  se(lambda: box(60, 40, 20) - cyl(12, 30), [{"op": "add_hole", "at": [30, 0, 0], "axis": "-x", "d_mm": 4, "depth_mm": 28}]))


# ------------------------------------------------------------------ design
def lid(**k):
    job = json.load(open(os.path.join(REPO, "examples", "cad", "hinged_lid.design.json")))
    job.update(k)
    return job


C("lid-stack-over-limit", "design", "bad", "lid top height = base 10 +-0.4 plus lid 4 +-0.3: worst case 0.7, limit 0.5",
  lambda: cad("design", lid(tolerance={"tol": {"bt": 0.4, "lt": 0.3}, "n": 60, "limit": {"lid_top_front_z": 0.5}})))
C("lid-stack-just-inside", "design", "good", "0.3 + 0.15 = 0.45 worst case against 0.5", lambda: cad("design", lid(tolerance={"tol": {"bt": 0.3, "lt": 0.15}, "n": 60, "limit": {"lid_top_front_z": 0.5}})))
C("hinge-posed-past-its-stop", "design", "bad", "the hinge is limited to 0..110 degrees and the design is posed at 150", lambda: cad("design", lid(at={"hinge": 150})))


def pin_in_hole():
    def p(*fs):
        return {"features": {"params": {}, "features": list(fs)}, "material": "steel"}
    return {"name": "pin", "params": {"t": 10}, "parts": {"plate": p(rect(40, 40), ext("$t"), circ(20, 20, 5.0, "s2"), hole("s2", "h")),
                                                          "pin": p(circ(20, 20, 5.3, "s"), {"id": "e", "type": "extrude", "sketch": "s", "circles": ["k"], "depth": 20})},
            "joints": [{"name": "spin", "kind": "revolute", "parent": "plate", "child": "pin", "origin": [20, 20, 0, 0, 0, 0], "axis": [0, 0, 1], "limits": [0, 360]}], "at": {"spin": 0}}


def pin_job():
    j = pin_in_hole()
    j["parts"]["pin"]["features"]["features"][0] = circ(0, 0, 5.3, "s")
    return j


C("design-pin-bigger-than-bore", "design", "bad", "a 10.6 mm pin turning in a 10.0 mm hole: 0.3 mm of radial overlap, it does not go in", lambda: cad("design", pin_job()))

# ------------------------------------------------------------------ mech
MECH = '''
from phlasma.cad.mech import Mech, T
from build123d import Box, Cylinder, Pos, Rot
def box(x, y, z, at=(0, 0, 0)): return Pos(*at) * Box(x, y, z)
def cyl(d, h, at=(0, 0, 0)): return Pos(*at) * Cylinder(d / 2, h)
def build(p=None):
    m = Mech("m")
%s
    return m
'''


def mech(body, verb="mech", **k):
    def go():
        p = tmp("model.py")
        with open(p, "w") as f:
            f.write(MECH % "\n".join("    " + ln for ln in body.strip("\n").splitlines()))
        return cad(verb, {"model": p, **({"n": 24} if verb == "mech" else {}), **k})
    return go


SHAFT = '''
m.add("housing", shape=box(60, 60, 20) - cyl(20.00, 30), process="milled", material="aluminium")
m.add("shaft", shape=cyl(%s, 60), process="turned", material="steel")
m.revolute("spin", "housing", "shaft")
m.allow("housing", "shaft", %s, "declared fit", 0.0)
m.fit("shaft", "housing", %s, %s, "%s")
'''
C("running-fit-shaft-oversize", "mech", "bad", "shaft 20.05 in a 20.00 bore declared as a running fit of 0.02 to 0.08 clearance: it is 0.05 interference", mech(SHAFT % (20.05, 0.0, 0.02, 0.08, "running fit")))
C("running-fit-sloppy", "mech", "bad", "shaft 19.60 in a 20.00 bore declared 0.02 to 0.08: 0.20 radial and 0.40 diametral are both far outside", mech(SHAFT % (19.60, 0.0, 0.02, 0.08, "running fit")))
C("press-fit-declared", "mech", "good", "a 20.02 shaft pressed 20 mm deep in a 20.00 bore: overlap pi/4(20.02^2-20^2)*20 = 12.6 mm3, declared (up to 15 mm3, fit -0.03 to 0)", mech((SHAFT % (20.02, 15.0, -0.03, 0.0, "press fit")).replace('m.revolute("spin", "housing", "shaft")', 'm.fixed("pressed", "housing", "shaft")')))
ARM = '''
m.add("base", shape=box(200, 200, 10, (0, 0, -6)), process="milled", material="aluminium")
m.add("post", shape=%s, process="turned", material="steel")
m.fixed("post_mount", "base", "post")
m.allow("base", "post", 0.0, "post stands on the base", 0.0)
m.add("arm", shape=box(80, 12, 8, (40, 0, 5)), process="milled", material="aluminium")
m.revolute("swing", "base", "arm", T(0, 0, 0), (0, 0, 1), limits=(%s))
'''
C("arm-swings-into-post", "mech", "bad", "an 80 mm arm swings 0 to 180 degrees; a 10 mm post stands at 60 mm radius, 90 degrees", mech(ARM % ("cyl(10, 40, (0, 60, 19))", "0, 180")))
C("arm-skips-thin-pin", "mech", "bad", "a 1 mm pin at radius 70, 97 degrees: the 12 mm wide arm covers it only from 92 to 102 degrees, and 7 poses over 0 to 180 are 30 degrees apart, so no pose touches it while the real arm does",
  mech(ARM % ("cyl(1, 40, (-8.53, 69.48, 19))", "0, 180"), n=7))
C("arm-clears-post", "mech", "good", "the same arm limited to 0..60 degrees: the arm's far corner reaches about 65 degrees, the post's near edge is at 85", mech(ARM % ("cyl(10, 40, (0, 60, 19))", "0, 60")))
C("part-nobody-connected", "mech", "bad", "the cover was added and never joined to anything: it floats", mech('''
m.add("base", shape=box(60, 60, 10), process="milled", material="aluminium")
m.add("arm", shape=box(40, 10, 8, (20, 0, 20)), process="milled", material="aluminium")
m.revolute("j", "base", "arm", T(0, 0, 0), (0, 0, 1), limits=(0, 90))
m.add("cover", shape=box(60, 60, 3, (0, 0, 80)), process="milled", material="aluminium")
'''))
C("slide-hits-end-plate", "mech", "bad", "a 40 mm carriage centred at x 0 with 100 mm of travel; the end plate's face is at x 110, the carriage's nose reaches 120", mech('''
m.add("rail", shape=box(300, 20, 10, (50, 0, -6)) + box(10, 20, 40, (115, 0, 10)), process="milled", material="aluminium")
m.add("car", shape=box(40, 18, 10, (0, 0, 6)), process="milled", material="aluminium")
m.joint("x", "prismatic", "rail", "car", T(0, 0, 0), (1, 0, 0), limits=(0, 100))
'''))
C("spool-trapped-in-one-piece-housing", "mech", "bad", "a one-piece shaft with 30 mm collars on both sides of a one-piece housing with a 20.1 bore: neither collar passes the bore, so it can never be assembled", mech('''
m.add("housing", shape=box(60, 60, 20) - cyl(20.1, 30), process="milled", material="aluminium")
m.add("spool", shape=cyl(20, 60) + cyl(30, 8, (0, 0, 15)) + cyl(30, 8, (0, 0, -15)), process="turned", material="steel")
m.revolute("spin", "housing", "spool")
m.allow("housing", "spool", 0.0, "running fit", 0.0)
m.fit("spool", "housing", 0.02, 0.15, "running fit")
'''))
C("printed-wall-half-mm", "mech", "bad", "a printed box with 0.5 mm side walls; PHLASMA's own table asks 0.8 for printed, and a 0.4 nozzle cannot lay two lines", mech('''
m.add("tray", shape=box(50, 50, 20) - box(49, 49, 20, (0, 0, 2)), process="printed", material="PETG")
'''))

# ------------------------------------------------------------------ buildable
IN = 1 / 25.4


def dxf(draw, units=1):
    import ezdxf
    d = ezdxf.new("R2010")
    d.header["$INSUNITS"] = units
    draw(d.modelspace())
    p = tmp("part.dxf")
    d.saveas(p)
    return p


def flat(draw, units=1, stock=.25, **k):
    return lambda: cad("buildable", {"flat": [{"file": dxf(draw, units), "material": "6061", "stock_in": stock, **{a: b() for a, b in k.items()}}]})


def plate_in(ms, pts=((0, 0), (4, 0), (4, 3), (0, 3)), hole=.3125, close=True):
    ms.add_lwpolyline(pts, close=close)
    if hole:
        ms.add_circle((1, 1), hole / 2)


C("laser-hole-quarter-of-thickness", "buildable", "bad", "a 0.0625 in laser hole in 0.25 in plate, one quarter of the thickness: it blows out; the usual floor is half to one thickness", flat(lambda m: plate_in(m, hole=.0625)))
C("dxf-mm-without-units", "buildable", "bad", "a 100 x 75 mm part saved with $INSUNITS 0 (unitless): read as inches it is 100 in long; the file must not be accepted silently", flat(lambda m: plate_in(m, ((0, 0), (100, 0), (100, 75), (0, 75)), hole=8), units=0))
C("dxf-open-outline", "buildable", "bad", "the outline is missing its last side: nothing closes, the cutter makes a slit", flat(lambda m: plate_in(m, close=False)))
C("dxf-outline-drawn-twice", "buildable", "bad", "the outline is in the file twice, one on top of the other: the laser cuts it twice", flat(lambda m: (plate_in(m), plate_in(m, hole=None))))
C("dxf-bow-tie", "buildable", "bad", "two corner points swapped: the outline crosses itself", flat(lambda m: plate_in(m, ((0, 0), (4, 3), (4, 0), (0, 3)), hole=None)))
C("step-thinner-than-stock", "buildable", "bad", "the solid is 3/16 in (4.76 mm) thick, the order is for 1/4 in stock", flat(plate_in, step=lambda: step(box(101.6, 76.2, 4.7625, (50.8, 38.1, 0)) - cyl(.3125 * 25.4, 20, (25.4, 25.4, 0)))))
C("flat-plate-good", "buildable", "good", "4 x 3 in plate in 1/4 in 6061 with one 5/16 hole, units set, solid 6.35 thick", flat(plate_in, step=lambda: step(box(101.6, 76.2, 6.35, (50.8, 38.1, 0)) - cyl(.3125 * 25.4, 20, (25.4, 25.4, 0)))))
C("motor-at-half-current", "buildable", "bad", "0.59 N m holding at 2.0 A gives 0.295 at 1.0 A; the move needs 0.35", lambda: cad("buildable", {"drives": [{"name": "index", "holding_nm": .59, "rated_a": 2.0, "run_a": 1.0, "need_nm": .35}]}))


def pocket(r):
    b = B()
    p = b.Box(40, 30, 20)
    if r:
        p = b.fillet(p.edges().filter_by(b.Axis.Z), r)
    return box(60, 50, 26) - b.Pos(0, 0, 3.01) * p


C("pocket-square-inside-corners", "buildable", "bad", "a 20 mm deep milled pocket with dead sharp vertical inside corners: a round tool leaves its radius", lambda: cad("buildable", {"machined": [{"file": step(pocket(0)), "material": "6061"}]}))
C("pocket-radiused-corners", "buildable", "good", "the same pocket with 5 mm corner radii: a 8 mm end mill, 2.5 diameters deep", lambda: cad("buildable", {"machined": [{"file": step(pocket(5)), "material": "6061"}]}))


# ------------------------------------------------------------------ cut_nest
def R(w, h):
    return [[0, 0], [w, 0], [w, h], [0, h]]


def nest(parts, **sheet):
    return lambda: cad("cut_nest", {"sheet": {"w_mm": 300, "h_mm": 200, "margin_mm": 5, **sheet}, "kerf_mm": .2, "gap_mm": 5, "parts": parts})


C("part-eats-sheet-margin", "cut_nest", "bad", "a 292 x 180 part on a 300 x 200 sheet with a 5 mm margin: 290 is usable", nest([{"name": "p", "qty": 1, "outline": R(292, 180)}]))
C("hole-outside-outline", "cut_nest", "bad", "a slot typed at x 120 in a part that ends at x 100: it cuts the sheet beside the part", nest([{"name": "p", "qty": 1, "outline": R(100, 60), "holes": [[[115, 20], [130, 20], [130, 30], [115, 30]]]}]))
C("slot-narrower-than-kerf", "cut_nest", "bad", "a 0.15 mm slot with a 0.2 mm kerf: the beam alone is wider than the slot", nest([{"name": "p", "qty": 1, "outline": R(100, 60), "holes": [[[20, 20], [60, 20], [60, 20.15], [20, 20.15]]]}]))
C("hole-burns-through-edge-strip", "cut_nest", "bad", "a slot 0.5 mm from the edge of 3 mm steel: the 0.5 mm strip is a sixth of the thickness and burns away", nest([{"name": "p", "qty": 1, "outline": R(100, 60), "holes": [[[20, .5], [60, .5], [60, 10], [20, 10]]]}], thickness_mm=3, material="steel"))
C("grain-part-too-long", "cut_nest", "bad", "a 250 mm part that must run along the grain on a sheet whose grain is the 200 mm way", nest([{"name": "p", "qty": 1, "outline": R(250, 60), "grain": "along"}], grain="y"))
C("two-tight-parts", "cut_nest", "good", "two 140 x 189 parts on 290 x 190 usable with a 5 mm gap: 285 wide, 189.2 high with the kerf", nest([{"name": "p", "qty": 2, "outline": R(140, 189)}]))


# ------------------------------------------------------------------ sheetmetal
def sm(segments, bends, **k):
    return lambda: cad("sheetmetal", {"name": "b", "t": 2.0, "w": 40.0, "k": 0.4, "material": "5052-H32", "segments": segments, "bends": bends, **k})


UP, DN = {"angle": 90, "r": 2.0}, {"angle": 90, "r": 2.0, "dir": "down"}
C("6061-t6-bent-at-1t", "sheetmetal", "bad", "3.175 mm 6061-T6 bent 90 degrees at inside radius 1t cracks: the Aluminum Association minimum for 1/8 in 6061-T6 is about 2.5t",
  sm([60, 40], [{"angle": 90, "r": 3.175}], t=3.175, material="6061-T6"), "Aluminum Association, Aluminum Standards and Data, recommended minimum bend radii (6061-T6, 1/8 in: 2 1/2 t)")
C("flange-4mm-in-3mm", "sheetmetal", "bad", "a 4 mm flange on 3 mm sheet has nothing to rest on in a V die (rule 4t = 12)", sm([60, 4], [{"angle": 90, "r": 3}], t=3.0))
C("hole-on-the-bend", "sheetmetal", "bad", "a 6 mm hole whose edge is 1 mm from the bend line of 2 mm sheet stretches oval (rule about 2.5t + r)", sm([60, 40], [UP], cutouts=[{"seg": 0, "x": 56, "y": 20, "d": 6}]))
C("returns-collide", "sheetmetal", "bad", "a 20 mm wide channel with 15 mm inward returns on both sides: 30 mm of return in about 24 mm of width", sm([15, 40, 20, 40, 15], [UP, UP, UP, UP]))
C("cutout-off-the-part", "sheetmetal", "bad", "a hole at x 75 on a 60 mm flange", sm([60, 40], [UP], cutouts=[{"seg": 0, "x": 75, "y": 20, "d": 5}]))
C("hole-tears-side-edge", "sheetmetal", "bad", "a 5 mm hole 0.5 mm from the long edge of 2 mm sheet: the strip tears out when punched (rule at least 1t to 2t)", sm([60, 40], [UP], cutouts=[{"seg": 0, "x": 25, "y": 3, "d": 5}]))
C("deep-narrow-u", "sheetmetal", "bad", "100 mm legs 14 mm apart: no press brake punch fits in to make the second bend (shops ask base at least half the leg)", sm([100, 14, 100], [UP, UP]))
C("z-bracket", "sheetmetal", "good", "40-30-40 Z bracket in 2 mm 5052, r 2, one up and one down", sm([40, 30, 40], [UP, DN]))
C("shallow-30-degree-bend", "sheetmetal", "good", "one 30 degree bend, r 3, both sides 50", sm([50, 50], [{"angle": 30, "r": 3}]))


# ------------------------------------------------------------------ drawing
def gdt(name="plate", **over):
    def go():
        s = box(80, 50, 10) - cyl(4.2, 20, (30, 15, 0)) - cyl(4.2, 20, (-30, 15, 0))
        g = {"datums": {"A": "-z", "B": "-x", "C": "-y"}, "holes": [{"d_min": 4.0, "d_max": 4.4, "size_tol": [0, .1], "modifier": "MMC", "position": .2, "datums": ["A", "B", "C"], **over}]}
        return cad("drawing", {"step": step(s, "plate"), "gdt": {name: g}})
    return go


C("gdt-on-misspelt-part", "drawing", "bad", "the GD&T block is for 'plaet', the part is 'plate': the sheet goes out with no position tolerance on it", gdt("plaet"))
C("gdt-datum-never-defined", "drawing", "bad", "position is called to datum D, and the drawing has only A, B and C", gdt(datums=["A", "D"]))
C("gdt-no-such-hole", "drawing", "bad", "the callout is for 6.0 to 6.4 mm holes, the part has 4.2: the tolerance lands nowhere", gdt(d_min=6.0, d_max=6.4))
C("gdt-plate", "drawing", "good", "two 4.2 holes, position 0.2 at MMC to A, B, C", gdt())


# ------------------------------------------------------------------ nx
def truncated():
    p = step(two())
    s = open(p).read()
    with open(p, "w") as f:
        f.write(s[:int(len(s) * .6)])
    return cad("nx_import", {"step": p})


C("step-download-cut-off", "nx_import", "bad", "the STEP file stops at 60 percent, no END-ISO-10303-21: the geometry is incomplete", truncated)
C("step-surfaces-only", "nx_import", "bad", "five faces of a box with no lid, exported as surfaces: there is no solid to machine", lambda: cad("nx_import", {"step": step(B().Shell(box(20, 20, 20).faces()[:5]))}))


def inch_ok(out):
    return "24000" in open(os.path.join(out, "nx_import.json")).read().replace(".0", "").replace("23999.99", "24000") or _vol(json.load(open(os.path.join(out, "nx_import.json"))))


def _vol(o):
    if isinstance(o, dict):
        return any(_vol(v) for v in o.values())
    if isinstance(o, list):
        return any(_vol(v) for v in o)
    return isinstance(o, (int, float)) and (abs(o - 24000) < 5 or abs(o - 24) < .005)


C("step-saved-in-inches", "nx_import", "good", "a 60x40x10 mm block saved with inch units is still 24000 mm3 when read; the case also looks for that volume in the tree", lambda: cad("nx_import", {"step": step(box(60 / 25.4, 40 / 25.4, 10 / 25.4), unit="IN")}, read=inch_ok))
C("nx-export-pose-past-stop", "nx_export", "bad", "the arm's stop is at 60 degrees and the assembly is exported at 140", mech(ARM % ("cyl(10, 40, (0, 60, 19))", "0, 60"), "nx_export", q={"swing": 140}))


# ------------------------------------------------------------------ verify and tolerance
def V(stage, *rows):
    return lambda: cad("verify", {"name": "v", "revision": "1", "stages": {stage: list(rows)}})


def L(n, nominal, tol, sign=1):
    return {"name": n, "nominal": nominal, "tol": tol, "sign": sign}


C("stack-worst-case-negative", "verify tolerance", "bad", "housing 50 +-0.1 less three 16.6 +-0.1 spacers: nominal gap 0.2, worst case 0.2 - 0.4 = -0.2, the lid will not close",
  V("tolerance", {"name": "gap", "links": [L("housing", 50, .1), *[L(f"s{i}", 16.6, .1, -1) for i in range(3)]], "min_gap": 0}))
C("stack-signs-forgotten", "verify tolerance", "bad", "the same stack with no signs: the 'gap' is the sum of every length, 99.8 mm, and passes any minimum although the real worst case is -0.2; a loop that only goes one way never closes",
  V("tolerance", {"name": "gap", "links": [{"name": "housing", "nominal": 50, "tol": .1}, *[{"name": f"s{i}", "nominal": 16.6, "tol": .1} for i in range(3)]], "min_gap": 0}))
C("stack-clears", "verify tolerance", "good", "50 +-0.1 less three 16.4 +-0.1: nominal 0.8, worst case 0.4, asked at least 0.3", V("tolerance", {"name": "gap", "links": [L("housing", 50, .1), *[L(f"s{i}", 16.4, .1, -1) for i in range(3)]], "min_gap": .3}))
BR = {"name": "b", "C_n": 6600, "C0_n": 3250}
C("bearing-life-short", "verify bearing", "bad", "C 6600 N under 2000 N at 3000 rpm: (3.3)^3*1e6/(60*3000) = 200 h, asked 10000", V("bearing", {**BR, "Fr_n": 2000, "rpm": 3000, "required_h": 10000}), "ISO 281")
C("bearing-static-overload", "verify bearing", "bad", "3500 N on C0 3250 N: s0 = 0.93 < 1, the races dent, though at 10 rpm the life (6600/3500)^3*1e6/600 = 11000 h passes the asked 5000", V("bearing", {**BR, "Fr_n": 3500, "rpm": 10, "required_h": 5000}), "ISO 76")
C("bearing-thrust-forgotten", "verify bearing", "bad", "Fa 1500 with Fr 500: P = 0.56*500 + 1.0*1500 = 1780 N (Fa/C0 0.46), life 566 h; taking Fr alone would say 25000 h; asked 5000", V("bearing", {**BR, "Fr_n": 500, "Fa_n": 1500, "rpm": 1500, "required_h": 5000}), "ISO 281 table for deep groove bearings")
BT = {"name": "j", "K": .2, "grip_mm": 20, "E_bolt_gpa": 205, "E_plate_gpa": 70}
C("m6-overtorqued", "verify bolted", "bad", "20 N m on a dry M6 8.8: 20/(0.2*0.006) = 16.7 kN over 20.1 mm2 = 829 MPa, yield is 640", V("bolted", {**BT, "d_mm": 6, "pitch_mm": 1.0, "torque_nm": 20, "grade_sy_mpa": 640, "grade_sp_mpa": 580, "axial_n": 500}))
C("joint-slips", "verify bolted", "bad", "M8 at 20 N m: 12.5 kN x 0.15 = 1875 N of friction against 5000 N of shear", V("bolted", {**BT, "d_mm": 8, "pitch_mm": 1.25, "torque_nm": 20, "grade_sy_mpa": 640, "grade_sp_mpa": 580, "axial_n": 0, "shear_n": 5000, "mu_slip": .15}))
C("m10-joint-good", "verify bolted", "good", "M10 10.9 at 45 N m: 22.5 kN preload, 388 MPa of 830 proof, 5 kN axial load, no shear", V("bolted", {**BT, "d_mm": 10, "pitch_mm": 1.5, "torque_nm": 45, "grade_sy_mpa": 940, "grade_sp_mpa": 830, "axial_n": 5000}))
FT = {"name": "rod", "material": "304_annealed", "finish": "machined", "diameter_mm": 10, "loading": "axial"}
C("rod-fatigue-with-notch", "verify fatigue", "bad", "+-15 kN on a 10 mm rod is +-191 MPa; with Kf = 1+0.9*(3-1) = 2.8 it is 535 MPa, above the 304's tensile strength (about 515), for a million cycles", V("fatigue", {**FT, "kt": 3.0, "q": .9, "required_n": 1.5, "loads": [{"name": "push pull", "max_n": 15000, "min_n": -15000, "cycles": 1e6}]}))
C("rod-yields-under-steady-load", "verify fatigue", "bad", "24.9 to 25 kN on a 10 mm rod: 318 MPa steady with almost no alternating part, but annealed 304 yields near 205 to 215", V("fatigue", {**FT, "required_n": 1.5, "loads": [{"name": "steady", "max_n": 25000, "min_n": 24900, "cycles": 1e6}]}))
C("pin-seizes-when-hot", "verify thermal", "bad", "aluminium pin (23.6e-6) in a 304 bore (17.3e-6), radius 25, 0.01 mm gap, +80 K: closes by 6.3e-6*25*80 = 0.0126 mm (twice that on diameter), so it seizes", V("thermal", {"name": "pin", "kind": "fit", "alpha_hole": "304_annealed", "alpha_pin": "6061_T6", "radius_mm": 25, "dT_k": 80, "gap_mm": .01, "min_gap_mm": 0}))
C("rail-bolted-at-both-ends", "verify thermal", "bad", "a restrained 304 rail at +60 K: 200e3*17.3e-6*60 = 208 MPa against the 150 allowed", V("thermal", {"name": "rail", "kind": "restrained", "alpha": "304_annealed", "E_mpa": 2.0e5, "dT_k": 60, "limit_mpa": 150}))
C("beam-deflection-good", "verify formulas", "good", "500 N mid-span on a 600 mm simply supported 40x20 steel flat on edge: I = 20*40^3/12 = 106667, d = 500*600^3/(48*205000*106667) = 0.103 mm, limit L/360 = 1.67", V("formulas", {"name": "sag", "expr": "500*600**3/(48*205000*20*40**3/12)", "limit": 1.667, "op": "<=", "unit": "mm", "source": "P L^3 / 48 E I"}))


# ------------------------------------------------------------------ generators: a request no part can meet must not come back "verified"
def gen(verb, **job):
    return lambda: cad(verb, {"name": "g", **job})


C("spring-500n-in-12mm", "spring", "bad", "500 N inside 12 mm outside, 8 mm inside: wire at most 2, D 10, C 5, Wahl 1.31: 1.31*8*500*10/(pi*8) = 2085 MPa, above the strength of 2 mm music wire (about 1900)", gen("spring", force_n=500, deflection_mm=10, max_od_mm=12, min_id_mm=8), "Shigley, helical springs")
C("spring-thin-and-long-buckles", "spring", "bad", "100 mm of travel inside 10 mm: free length over 100 and D under 10 give L0/D over 10; squared ends between plates buckle above 5.26", gen("spring", force_n=5, deflection_mm=100, max_od_mm=10, min_id_mm=6), "Shigley eq. 10-5: L0 < 2.63 D / 0.5")
C("spring-length-limit-ignored", "spring", "bad", "40 N and 15 mm in 20 mm OD with a free length of at most 16: stress needs wire of at least 0.86 mm, three coils of it are 2.6 mm solid, so 17.6 is the least possible", gen("spring", force_n=40, deflection_mm=15, max_od_mm=20, min_id_mm=8, max_free_length_mm=16))
C("spring-easy", "spring", "good", "20 N at 10 mm in a 16 mm hole over a 7 mm rod: wire 1, D 10 gives 1.14*8*20*10/pi = 581 MPa, under 45 % of 2000", gen("spring", force_n=20, deflection_mm=10, max_od_mm=16, min_id_mm=7))
C("key-hub-too-short", "shaft_key", "bad", "300 N m on a 20 mm shaft in a 10 mm hub: 30 kN on a 6x6 key 10 long is 30000/(3*10) = 1000 MPa of crushing", gen("shaft_key", shaft_diameter_mm=20, torque_nm=300, hub_length_mm=10), "DIN 6885 key 6x6 for 17 to 22 mm shafts")
C("key-fine-shaft-twists-off", "shaft_key", "bad", "100 N m on a 10 mm shaft: 16T/(pi d^3) = 509 MPa of torsion, above the shear yield of any common shaft steel (C45 about 250), although a 3x3 key 100 long would only see 67 MPa shear", gen("shaft_key", shaft_diameter_mm=10, torque_nm=100, hub_length_mm=100))
C("key-everyday", "shaft_key", "good", "40 N m on a 30 mm shaft, 40 mm hub: 2.7 kN on an 8x7 key", gen("shaft_key", shaft_diameter_mm=30, torque_nm=40, hub_length_mm=40))
C("gear-centre-distance-ignored", "spur_gear", "bad", "100 N m at 3:1 inside a 30 mm centre distance: pinion 15 mm, tooth load 13.3 kN, module at most 0.88, face 15: about 3400 MPa of bending", gen("spur_gear", pinion_rpm=500, ratio=3, torque_nm=100, max_centre_distance_mm=30))
C("gear-at-100000-rpm", "spur_gear", "bad", "10 N m at 100000 rpm (105 kW): even a 12 mm pinion runs at 63 m/s; Barth's factors for cut and hobbed teeth stop near 20 m/s", gen("spur_gear", pinion_rpm=100000, ratio=3, torque_nm=10), "Shigley eq. 14-4 to 14-6 range")
C("gear-everyday", "spur_gear", "good", "0.5 kW at 1400 rpm, 2.5:1 (3.4 N m): a module 1 to 1.5 steel pair", gen("spur_gear", pinion_rpm=1400, ratio=2.5, power_kw=.5))
C("jack-4kw-from-a-stepper", "screw_jack", "bad", "20 kN at 200 mm/s is 4 kW of output; a stepper gives some tens of watts", gen("screw_jack", load_n=20000, stroke_mm=300, speed_mm_s=200, end_condition="fixed_pinned"))
C("jack-screw-whips", "screw_jack", "bad", "3000 mm of pinned screw at 100 mm/s: Tr36x6 turns 1000 rpm and its first critical speed is (pi/2)*sqrt(E/rho)*(d/4)/L^2*60 = 383 rpm; even Tr60x9 runs at 667 against 660", gen("screw_jack", load_n=50, stroke_mm=3000, speed_mm_s=100, end_condition="pinned"))
C("jack-small", "screw_jack", "good", "200 N, 100 mm, 3 mm/s on a pinned screw", gen("screw_jack", load_n=200, stroke_mm=100, speed_mm_s=3, end_condition="pinned"))
C("tube-at-150-mpa", "pressure_vessel", "bad", "hoop stress at the bore of any tube is at least the pressure (Lame): 150 MPa is above the 138 allowed for 6061-T6", gen("pressure_vessel", pressure_mpa=150, inner_diameter_mm=60, length_mm=150, material="6061_T6"), "Lame")
C("tube-hot-6061-ignored", "pressure_vessel", "bad", "6061-T6 at 300 C has lost most of its strength (yield about 19 MPa after long exposure, MMPDS/ASM); the request says 300 C and a wall sized for 138 MPa is not safe", gen("pressure_vessel", pressure_mpa=5, inner_diameter_mm=60, length_mm=150, material="6061_T6", temperature_c=300), "ASM: 6061-T6 yield 19 MPa at 315 C")
C("tube-half-mpa", "pressure_vessel", "good", "0.5 MPa in a 40 mm bore: a shop air line", gen("pressure_vessel", pressure_mpa=.5, inner_diameter_mm=40, length_mm=100, material="6061_T6"))
SB = dict(radial_load_n=300, load_position=.5, span_mm=100, rpm=1000, required_life_h=10000, torque_nm=2, min_bore_mm=12)
C("bearing-40-bore-at-40000", "shaft_bearing", "bad", "a 40 mm bore at 40000 rpm: d*n = 1.6 million; 6008 is good for about 11000 on grease", gen("shaft_bearing", **{**SB, "rpm": 40000, "min_bore_mm": 40}))
C("load-position-in-mm", "shaft_bearing", "bad", "the load position is a fraction of the span (example 0.4); 48 mm was typed", gen("shaft_bearing", **{**SB, "load_position": 48}))
C("bearing-everyday", "shaft_bearing", "good", "300 N mid-span of 100 mm at 1000 rpm on a 12 mm bore or more", gen("shaft_bearing", **SB))
C("clamp-weak-hand", "clamp", "bad", "2000 N from 0.5 N m: F = T/(0.2 d) is 417 N on an M6, and even an M3 makes 833", gen("clamp", opening_mm=80, throat_mm=60, force_n=2000, hand_torque_nm=.5))
ST = dict(x_travel_mm=100, y_travel_mm=100, payload_kg=1.0, max_speed_mm_s=30, accel_mm_s2=200, process_force_n=5, resolution_mm=.02, required_margin=1.5)
C("stage-at-5-metres-per-second", "stage", "bad", "5000 mm/s on a screw with an 8 mm lead is 37500 rpm; steppers stop near 1500", gen("stage", **{**ST, "max_speed_mm_s": 5000, "accel_mm_s2": 50000}))
C("stage-ten-nanometres", "stage", "bad", "0.00001 mm from a 200 step motor and a 1 mm lead would need 1/500 microsteps with no friction or backlash", gen("stage", **{**ST, "resolution_mm": .00001}))
C("stage-light", "stage", "good", "100 x 100 mm, 1 kg, 30 mm/s", gen("stage", **ST))
