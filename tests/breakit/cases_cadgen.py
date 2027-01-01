"""Does PHLASMA say "ok" for a part that is not the one the drawing (or the edit request) asks for?

Every part here is built by construction: the stated requirement list is the drawing, and a "bad" case is the same part with one planted fault
(a hole missing, moved, mirrored, blind, wrong side, wrong unit, wrong scale ...). Two public paths are tried:
  tree(...)    the `feature_tree` verb with the stated requirements in the job, as an agent reading a drawing would write it
  stated(...)  a finished STEP against the stated requirements: `part_check` where the verb exists, else `nx_import`, which was the only verb that
               read any STEP and returned a verdict before `part_check` was written (so the frozen baseline is that verb's answer)
  edit(...)    `step_edit`: an edit request on an imported STEP. Before the verb existed every request was refused, which the baseline records."""
import atexit
import os
import shutil
import tempfile

import build123d as bd

from phlasma.cad.verbs import VERBS
from phlasma.core.jobs import BadJob, run_verb
from tests.breakit.harness import Case

TMP = tempfile.mkdtemp(prefix="breakit_cadgen_")
atexit.register(shutil.rmtree, TMP, True)
_n = [0]


def _dir():
    _n[0] += 1
    d = os.path.join(TMP, str(_n[0]))
    os.makedirs(d)
    return d


def call(verb, job):
    """(verdict, detail) from a real run folder; an unhandled error inside the verb is raised again so the harness scores a crash"""
    if verb not in VERBS:
        raise BadJob(f"PHLASMA has no verb {verb!r}")
    r = run_verb("cad", verb, VERBS[verb], job, _dir(), echo=False)
    if r["status"] == "error":
        raise RuntimeError(r["error"])
    return {"ok": "pass", "check_failed": "fail", "bad_job": "refused"}[r["status"]], str(r.get("failed_checks") or r.get("error") or "")


def step_of(shape):
    f = os.path.join(_dir(), "p.step")
    bd.export_step(shape, f)
    return f


def stated(shape, reqs, **kw):
    f = shape if isinstance(shape, str) else step_of(shape)
    return call("part_check" if "part_check" in VERBS else "nx_import", {"step": f, "glb": False, "requirements": reqs, **kw} if "part_check" not in VERBS
                else {"step": f, "requirements": reqs, **kw})


# ------------------------------------------------------------------------------------------------ the plate (dev)
# drawing: plate 100 x 60 x 10, corner at the origin; 4 x dia 8 THRU at (10,10) (90,10) (90,50) (10,50); dia 20 blind 6 deep from the top at (35,25)
HOLES = [[10, 10], [90, 10], [90, 50], [10, 50]]
PLATE_REQ = [{"id": "size", "type": "bbox", "size_mm": [100, 60, 10]},
             {"id": "one body", "type": "bodies", "count": 1},
             {"id": "bolt holes", "type": "holes", "d_mm": 8, "count": 4, "through": True, "axis": "z", "at": [[x, y, 0] for x, y in HOLES]},
             {"id": "pocket", "type": "holes", "d_mm": 20, "count": 1, "through": False, "depth_mm": 6, "axis": "z", "opens": "+z", "at": [[35, 25, 10]]}]


def _rect(x0, y0, x1, y1):
    return {"points": {"a": [x0, y0], "b": [x1, y0], "c": [x1, y1], "d": [x0, y1]}, "lines": {"ab": ["a", "b"], "bc": ["b", "c"], "cd": ["c", "d"], "da": ["d", "a"]},
            "constraints": [{"type": "fix", "p": p} for p in "abcd"]}


def _dots(pts, r):
    """a fully constrained sketch of circles at fixed points"""
    return {"points": {f"p{i}": list(p) for i, p in enumerate(pts)}, "circles": {f"c{i}": [f"p{i}", r] for i in range(len(pts))},
            "constraints": [{"type": "fix", "p": f"p{i}"} for i in range(len(pts))] + [{"type": "radius", "circle": f"c{i}", "r": r} for i in range(len(pts))]}


def plate(holes=HOLES, pocket=(35, 25), k=1.0, pocket_depth=6, pocket_side="+z", bolt=None, extra=None, req=PLATE_REQ, **job):
    f = [{"id": "s", "type": "sketch", **_rect(0, 0, 100 * k, 60 * k)}, {"id": "base", "type": "extrude", "sketch": "s", "outer": ["ab", "bc", "cd", "da"], "depth": 10 * k},
         {"id": "h", "type": "sketch", "offset": 0, **_dots([(x * k, y * k) for x, y in holes], 4 * k)},
         {"id": "bolts", "type": "hole", "sketch": "h", "circles": [f"c{i}" for i in range(len(holes))], **(bolt or {"through": True})}]
    z = (10 - pocket_depth) * k if pocket_side == "+z" else 0.0
    f += [{"id": "ps", "type": "sketch", "offset": z, **_dots([(pocket[0] * k, pocket[1] * k)], 10 * k)},
          {"id": "pocket", "type": "hole", "sketch": "ps", "circles": ["c0"], "depth": pocket_depth * k}]
    return {"name": "plate", "features": f + (extra or []), "requirements": req, **job}


def tree(**kw):
    return lambda: call("feature_tree", plate(**kw))


# ------------------------------------------------------------------------------------------------ jobs whose own words are not honoured (no requirement list)
def row_job(step, count=4, **kw):
    """a bar 100 x 20 x 5 with a row of `count` dia 6 through holes from x = 10"""
    return {"features": [{"id": "s", "type": "sketch", **_rect(0, 0, 100, 20)}, {"id": "bar", "type": "extrude", "sketch": "s", "outer": ["ab", "bc", "cd", "da"], "depth": 5},
                         {"id": "h", "type": "sketch", **_dots([(10, 10)], 3)}, {"id": "hole", "type": "hole", "sketch": "h", "circles": ["c0"], "through": True},
                         {"id": "row", "type": "pattern_linear", "of": "hole", "count": count, "step": step}], **kw}


def mid_plane(**hole):
    return {"features": [{"id": "s", "type": "sketch", **_rect(0, 0, 40, 40)}, {"id": "b", "type": "extrude", "sketch": "s", "outer": ["ab", "bc", "cd", "da"], "depth": 20},
                         {"id": "h", "type": "sketch", "offset": 10, **_dots([(20, 20)], 5)}, {"id": "bore", "type": "hole", "sketch": "h", "circles": ["c0"], **hole}]}


def two_cut(at2):
    c = lambda x: {"prim": "cylinder", "r": 3, "h": 20, "at": [x, 0, -10]}
    return {"name": "bar", "kind": "object", "export": ["step"], "parts": [{"name": "bar", "material": "steel", "tree": {"op": "cut", "items": [{"prim": "box", "size": [60, 20, 8]}, c(-20), c(at2)]}}]}


# ------------------------------------------------------------------------------------------------ the turned part (held out: another kind of geometry, built outside PHLASMA)
# drawing: flanged hub, axis Z. Flange dia 80 x 12 from z=0, boss dia 40 to z=50; bore dia 20 THRU, counterbore dia 30 x 8 deep from the top; 6 x dia 7 THRU on a 60 circle from 0 deg;
# one dia 5 cross hole along X into the boss at z=30, from +X side only, through the wall into the bore
HUB_REQ = [{"type": "bbox", "size_mm": [80, 80, 50]}, {"type": "bodies", "count": 1},
           {"id": "bore", "type": "holes", "d_mm": 20, "count": 1, "through": True, "axis": "z", "at": [[0, 0, 0]]},
           {"id": "cbore", "type": "holes", "d_mm": 30, "count": 1, "through": False, "depth_mm": 8, "opens": "+z", "axis": "z", "at": [[0, 0, 0]]},
           {"id": "pcd", "type": "holes", "d_mm": 7, "count": 6, "through": True, "axis": "z",
            "at": [[30, 0, 0], [15, 25.980762, 0], [-15, 25.980762, 0], [-30, 0, 0], [-15, -25.980762, 0], [15, -25.980762, 0]]},
           {"id": "cross", "type": "holes", "d_mm": 5, "count": 1, "axis": "x", "at": [[15, 0, 30]], "side": "+x"},
           {"id": "flange", "type": "bosses", "d_mm": 80, "count": 1, "axis": "z", "at": [[0, 0, 0]]}, {"id": "boss", "type": "bosses", "d_mm": 40, "count": 1, "axis": "z", "at": [[0, 0, 0]]},
           {"id": "bore to pcd", "type": "distance", "between": ["bore", "pcd"], "value_mm": 30},
           {"type": "wall", "at": [0, 17.5, 46], "dir": [0, 1, 0], "t_mm": 5}]


def _cyl(r, z0, z1, x=0, y=0):
    return bd.Pos(x, y, (z0 + z1) / 2) * bd.Cylinder(r, z1 - z0)


def hub(n=6, phase=0.0, cbore=8, cbore_side="top", cross=1, bore=10, pcd=30, lump=None):
    from math import cos, radians, sin
    s = _cyl(40, 0, 12) + _cyl(20, 0, 50) - _cyl(bore, -1, 51)
    s -= _cyl(15, 50 - cbore, 51) if cbore_side == "top" else _cyl(15, -1, cbore)
    for i in range(n):
        a = radians(phase + 60 * i)
        s -= _cyl(3.5, -1, 13, pcd * cos(a), pcd * sin(a))
    if cross:
        s -= bd.Pos(cross * 15, 0, 30) * bd.Rot(0, 90, 0) * bd.Cylinder(2.5, 14)
    return s + lump if lump is not None else s


def block(*cut):
    """a 50 x 40 x 30 block centred on the origin minus the given solids"""
    s = bd.Box(50, 40, 30)
    for c in cut:
        s -= c
    return s


BLOCK_REQ = [{"type": "bbox", "size_mm": [50, 40, 30]}, {"type": "bodies", "count": 1}]
M6 = {"id": "M6 tap drill, 15 deep", "type": "holes", "d_mm": 5, "count": 1, "through": False, "depth_mm": 15, "axis": "z", "opens": "+z", "at": [[10, 5, 15]]}


# ------------------------------------------------------------------------------------------------ edits
def _edit_plate():
    s = bd.Pos(50, 30, 5) * bd.Box(100, 60, 10)
    for x, y in HOLES:
        s -= _cyl(4, -1, 11, x, y)
    return s - _cyl(10, 4, 11, 35, 25)


def edit(ops, src=_edit_plate, **kw):
    return lambda: call("step_edit", {"step": step_of(src()), "ops": ops, **kw})


SEL = {"d_mm": 8, "axis": "z", "at": [10, 10, 0]}


def _after(d=8, at=(10, 10)):
    return [PLATE_REQ[0], PLATE_REQ[1], PLATE_REQ[3], {"type": "holes", "d_mm": 8, "count": 4 if d == 8 else 3, "through": True, "axis": "z",
                                                       "at": [[x, y, 0] for x, y in (([at] if d == 8 else []) + [tuple(h) for h in HOLES[1:]])]}] + \
           ([] if d == 8 else [{"type": "holes", "d_mm": d, "count": 1, "through": True, "axis": "z", "at": [[*at, 0]]}])


D, H = "dev", "heldout"
BY = "by construction"
CASES = [
    # --- feature_tree with the drawing's requirements in the job
    Case("cadgen/plate-good", "feature_tree", "good", "the plate as drawn", tree(), D, BY),
    Case("cadgen/plate-hole-missing", "feature_tree", "bad", "three of the four stated dia 8 holes", tree(holes=HOLES[:3]), D, BY),
    Case("cadgen/plate-hole-1mm-off", "feature_tree", "bad", "one dia 8 hole is at x=11, drawn at x=10", tree(holes=[[11, 10]] + HOLES[1:]), D, BY),
    Case("cadgen/plate-pocket-mirrored", "feature_tree", "bad", "the dia 20 pocket is at x=65, the mirror of the drawn x=35; bbox, volume and counts are all unchanged", tree(pocket=(65, 25)), D, BY),
    Case("cadgen/plate-pocket-wrong-side", "feature_tree", "bad", "the dia 20 pocket opens on the bottom face, drawn on the top", tree(pocket_side="-z"), D, BY),
    Case("cadgen/plate-blind-not-through", "feature_tree", "bad", "the dia 8 holes stop 1 mm short of the far face, drawn THRU", tree(bolt={"depth": 9}), D, BY),
    Case("cadgen/plate-drawn-scale", "feature_tree", "bad", "every length halved: the 1:2 sheet was measured instead of the dimensions read", tree(k=0.5), D, BY),
    Case("cadgen/plate-inch-as-mm", "feature_tree", "bad", "the job says units in, lengths are written as 100 etc: the STEP must be 2540 mm long or the unit refused, never 100 mm and ok",
         lambda: call("feature_tree", {k: v for k, v in plate(units="in").items() if k != "requirements"}), D, BY),
    Case("cadgen/plate-extra-hole", "feature_tree", "bad", "a fifth hole, dia 5, that no requirement states",
         tree(extra=[{"id": "xs", "type": "sketch", **_dots([(70, 30)], 2.5)}, {"id": "x", "type": "hole", "sketch": "xs", "circles": ["c0"], "through": True}]), D, BY),
    Case("cadgen/unknown-requirement", "feature_tree", "bad", "a requirement of a type no code measures (surface finish) must not be reported as met",
         tree(req=PLATE_REQ + [{"id": "finish", "type": "surface_finish", "ra_um": 1.6}]), D, BY),
    Case("cadgen/misspelt-key", "feature_tree", "bad", "the holes are blind and the requirement says 'thru' (not 'through'): an ignored key must not turn into a pass",
         tree(bolt={"depth": 9}, req=PLATE_REQ[:2] + [{"type": "holes", "d_mm": 8, "count": 4, "thru": True}, PLATE_REQ[3]]), D, BY),
    # --- feature_tree / build jobs that are not what their own words say
    Case("cadgen/pattern-runs-off", "feature_tree", "bad", "a row of 4 holes at 30 mm pitch from x=10: the 4th lands at x=100, half off the bar",
         lambda: call("feature_tree", row_job([30, 0, 0])), D, BY),
    Case("cadgen/pattern-copy-misses", "feature_tree", "bad", "pitch 40: the 4th of 4 holes is at x=130, past the end of the 100 mm bar, so the part has 3 holes", lambda: call("feature_tree", row_job([40, 0, 0])), D, BY),
    Case("cadgen/pattern-good", "feature_tree", "good", "4 holes at 25 mm pitch all land on the bar", lambda: call("feature_tree", row_job([25, 0, 0])), D, BY),
    Case("cadgen/through-from-mid-plane", "feature_tree", "bad", "a hole marked through, sketched on the mid plane, is cut on one side only: it is blind", lambda: call("feature_tree", mid_plane(through=True)), D, BY),
    Case("cadgen/through-symmetric-good", "feature_tree", "good", "the same hole with symmetric: true does go through", lambda: call("feature_tree", mid_plane(through=True, symmetric=True)), D, BY),
    Case("cadgen/build-cut-misses", "build", "bad", "a JSON brep tree whose second cutter is at x=45, outside the 60 mm bar: the part has one hole and the tree asks for two", lambda: call("build", two_cut(45)), H, BY),
    Case("cadgen/build-two-cuts-good", "build", "good", "the same tree with both cutters in the bar", lambda: call("build", two_cut(20)), H, BY),
    Case("cadgen/hole-key-ignored", "feature_tree", "bad", "the hole asks for a counterbore the feature history cannot make: it must be refused, not dropped",
         lambda: call("feature_tree", mid_plane(through=True, symmetric=True, counterbore={"d": 16, "depth": 4})), H, BY),
    # --- a finished STEP against stated requirements
    Case("cadgen/step-plate-good", "part_check", "good", "the plate made outside PHLASMA, as drawn", lambda: stated(_edit_plate(), PLATE_REQ), D, BY),
    Case("cadgen/tap-depth-wrong", "part_check", "bad", "M6 tap drill 10 deep, drawn 15 deep", lambda: stated(block(_cyl(2.5, 5, 16, 10, 5)), BLOCK_REQ + [M6]), D, BY),
    Case("cadgen/tap-depth-good", "part_check", "good", "M6 tap drill 15 deep with a 118 degree drill point below it",
         lambda: stated(block(_cyl(2.5, 0, 16, 10, 5), bd.Pos(10, 5, -0.75) * bd.Cone(0, 2.5, 1.5)), BLOCK_REQ + [M6]), D, BY),
    Case("cadgen/square-pocket-unstated", "part_check", "bad", "a 10 x 10 x 5 square pocket nobody stated, and no volume stated either: the check must not call the part done",
         lambda: stated(block(bd.Pos(0, 0, 13) * bd.Box(10, 10, 5)), BLOCK_REQ), D, BY),
    Case("cadgen/hub-good", "part_check", "good", "the flanged hub as drawn", lambda: stated(hub(), HUB_REQ), H, BY),
    Case("cadgen/hub-pattern-phase", "part_check", "bad", "the 6-hole circle is turned 30 degrees: count, diameter, pitch circle, volume and bbox are all right", lambda: stated(hub(phase=30), HUB_REQ), H, BY),
    Case("cadgen/hub-cbore-other-end", "part_check", "bad", "the counterbore is cut from the flange end", lambda: stated(hub(cbore_side="bottom"), HUB_REQ), H, BY),
    Case("cadgen/hub-cross-hole-far-side", "part_check", "bad", "the dia 5 cross hole enters from -X, drawn from +X", lambda: stated(hub(cross=-1), HUB_REQ), H, BY),
    Case("cadgen/hub-pcd-1mm", "part_check", "bad", "the pitch circle is 62, drawn 60", lambda: stated(hub(pcd=31), HUB_REQ), H, BY),
    Case("cadgen/hub-loose-body", "part_check", "bad", "a 2 mm cube floats beside the boss: two bodies, inside the same bounding box", lambda: stated(hub(lump=bd.Pos(30, 15, 30) * bd.Box(2, 2, 2)), HUB_REQ), H, BY),
    Case("cadgen/hub-in-inches-good", "part_check", "good", "the same hub with the two stated sizes given in inches (80 mm = 3.149606 in, 50 mm = 1.968504 in)",
         lambda: stated(hub(), [{"type": "bbox", "size_in": [3.149606, 3.149606, 1.968504]}] + HUB_REQ[1:]), H, BY),
    Case("cadgen/wall-thin", "part_check", "bad", "a 30 x 20 pocket leaves a 2 mm floor, drawn 3 mm, everything else right",
         lambda: stated(block(bd.Pos(0, 0, 1) * bd.Box(30, 20, 30 - 2 + 0.0)), BLOCK_REQ + [{"type": "wall", "at": [0, 0, -14.9], "dir": [0, 0, 1], "t_mm": 3}, {"type": "volume", "value_mm3": 50 * 40 * 30 - 30 * 20 * 28}]), H, BY),
    Case("cadgen/symmetry-broken", "part_check", "bad", "drawn symmetric about the YZ plane; one corner notch is 0.5 mm deeper than its mirror",
         lambda: stated(block(bd.Pos(25, 20, 0) * bd.Box(10, 10, 40), bd.Pos(-25, 20, 0) * bd.Box(11, 10, 40)), BLOCK_REQ + [{"type": "symmetry", "plane": "x"}, {"type": "volume", "value_mm3": 50 * 40 * 30 - 1575, "tol_pct": 1}]), H, BY),
    # --- edits of an imported STEP
    Case("cadgen/edit-resize-good", "step_edit", "good", "open one dia 8 hole to dia 10; the other holes and the outline stay",
         edit([{"op": "resize_hole", "select": SEL, "d_mm": 10}], requirements=_after(10)), D, BY),
    Case("cadgen/edit-move-good", "step_edit", "good", "move one dia 8 hole 5 mm in +X", edit([{"op": "move_hole", "select": SEL, "by": [5, 0, 0]}], requirements=_after(8, (15, 10))), D, BY),
    Case("cadgen/edit-ambiguous", "step_edit", "bad", "'the dia 8 hole' on a plate that has four: must be refused", edit([{"op": "resize_hole", "select": {"d_mm": 8}, "d_mm": 10}]), D, BY),
    Case("cadgen/edit-no-such-hole", "step_edit", "bad", "the selected hole does not exist at that place", edit([{"op": "remove_hole", "select": {"d_mm": 8, "axis": "z", "at": [50, 30, 0]}}]), D, BY),
    Case("cadgen/edit-wrong-result", "step_edit", "bad", "the edit is carried out, but it is not what the request states (asked dia 10, the job opens it to dia 9)",
         edit([{"op": "resize_hole", "select": SEL, "d_mm": 9}], requirements=_after(10)), D, BY),
    Case("cadgen/edit-add-misses", "step_edit", "bad", "a hole added at x=150 on a 100 mm plate cuts nothing", edit([{"op": "add_hole", "at": [150, 30, 10], "axis": "-z", "d_mm": 6, "through": True}]), D, BY),
    Case("cadgen/edit-remove-cbore-good", "step_edit", "good", "fill the hub's counterbore back to the dia 20 bore: volume grows by pi (15^2 - 10^2) 8 = 3141.59 mm3 and the bore stays open",
         edit([{"op": "add", "tree": {"op": "cut", "items": [{"prim": "cylinder", "r": 15, "h": 8, "at": [0, 0, 42]}, {"prim": "cylinder", "r": 10, "h": 8, "at": [0, 0, 42]}]}}], src=hub,
              expect={"volume_delta_mm3": 3141.593}, requirements=[r for r in HUB_REQ if r.get("id") != "cbore" and r["type"] != "wall"]), H, BY),
    Case("cadgen/edit-boss-floats", "step_edit", "bad", "a boss added 5 mm above the top face is a second loose body", edit([{"op": "add", "tree": {"prim": "cylinder", "r": 6, "h": 10, "at": [70, 30, 15]}}]), H, BY),
    Case("cadgen/edit-wrong-volume", "step_edit", "bad", "the request says the face moves out 2.5 mm; the job moves it 2 mm and states the 2.5 mm volume",
         edit([{"op": "move_face", "select": {"normal": "+z", "offset_mm": 10}, "by_mm": 2}], expect={"volume_delta_mm3": 2.5 * (6000 - 4 * 50.26548 - 314.15927)}), H, BY),
    Case("cadgen/edit-thicken-good", "step_edit", "good", "move the top face out 2.5 mm: the area of the top face x 2.5 is added and the holes carry on through",
         edit([{"op": "move_face", "select": {"normal": "+z", "offset_mm": 10}, "by_mm": 2.5}], expect={"volume_delta_mm3": 2.5 * (6000 - 4 * 50.26548 - 314.15927)},
              requirements=[{"type": "bbox", "size_mm": [100, 60, 12.5]}, PLATE_REQ[1], PLATE_REQ[2], {**PLATE_REQ[3], "depth_mm": 8.5}]), H, BY),
    Case("cadgen/edit-cuts-a-neighbour", "step_edit", "bad", "opening the dia 8 hole at (10,10) to dia 24 breaks out of the plate's edge; the request did not ask for an open slot",
         edit([{"op": "resize_hole", "select": SEL, "d_mm": 24}]), H, BY),
]
