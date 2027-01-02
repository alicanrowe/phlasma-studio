"""Blind held-out cases, round 3: non-garment verbs a mechanical designer uses. Written from the public docs, examples and error messages only.
Truth is by construction, by a closed form written in `why`, or by the published source named on the case. Simulation only, nothing built.
Verdict: "pass" = run.json status ok; "refused" = bad_job, or ok with a not_checked entry that names the defect; "fail" = check_failed; status error = crash."""
import contextlib
import copy
import io
import json
import math
import os
import re
import runpy
import shutil
import sys
import tempfile

import ezdxf
import numpy as np
import trimesh
from build123d import Box, Compound, Cylinder, Pos, Rot, Solid, export_step

from tests.breakit.harness import Case

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CASES = []
PI = math.pi


def call(verb, job, files=None, names=None):
    """Run a public verb in a fresh folder. names: regex for a not_checked entry that would count as naming the defect."""
    d, cwd, av = tempfile.mkdtemp(prefix="b3_"), os.getcwd(), sys.argv
    try:
        os.chdir(d)
        if files:
            files()
        with open("job.json", "w") as f:
            json.dump(job, f)
        sys.argv = ["phlasma", "--out", "o", "cad", verb, "job.json"]
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            try:
                runpy.run_module("phlasma", run_name="__main__")
            except SystemExit:
                pass
        if not os.path.exists("o/run.json"):
            raise RuntimeError("no run.json: " + (o.getvalue() + e.getvalue())[-150:])
        with open("o/run.json") as f:
            r = json.load(f)
    finally:
        os.chdir(cwd)
        sys.argv = av
        shutil.rmtree(d, ignore_errors=True)
    s, nc = r["status"], r.get("not_checked") or []
    if s == "bad_job":
        return "refused", r.get("error", "")
    if s == "check_failed":
        return "fail", str(r.get("failed_checks"))
    if s != "ok":
        raise RuntimeError(f"status {s}: {r.get('error')}")
    if nc and names and re.search(names, json.dumps(nc), re.I):
        return "refused", "named in not_checked: " + json.dumps(nc)[:150]
    return "pass", ("not_checked: " + json.dumps(nc)[:170]) if nc else ""


def add(truth, name, area, why, job, files=None, names=None, source=""):
    CASES.append(Case(id="blind3/" + name, area=area, truth=truth, why=why, split="heldout", source=source,
                      run=lambda: call(area, job() if callable(job) else job, files, names)))


def bad(*a, **k):
    add("bad", *a, **k)


def good(*a, **k):
    add("good", *a, **k)


# ------------------------------------------------------------------ feature_tree
L4 = ["ab", "bc", "cd", "da"]


def rect(w, h, x=0, y=0, z=0, sid="s"):
    P = {"a": [x, y], "b": [x + w, y], "c": [x + w, y + h], "d": [x, y + h]}
    return {"id": sid, "type": "sketch", "plane": "XY", "offset": z, "points": P,
            "lines": {"ab": ["a", "b"], "bc": ["b", "c"], "cd": ["c", "d"], "da": ["d", "a"]},
            "constraints": [{"type": "fix", "p": k, "x": v[0], "y": v[1]} for k, v in P.items()]}


def circ(sid, x, y, r, z=0):
    return {"id": sid, "type": "sketch", "plane": "XY", "offset": z, "points": {"c": [x, y]}, "circles": {"k": ["c", r]},
            "constraints": [{"type": "fix", "p": "c", "x": x, "y": y}, {"type": "radius", "circle": "k", "r": r}]}


def hole(hid, x, y, r, z=0, depth=None):
    return [circ("s" + hid, x, y, r, z), {"id": hid, "type": "hole", "sketch": "s" + hid, "circle": "k", **({"through": True} if depth is None else {"depth": depth})}]


def ft(feats, reqs=None, w=80, h=50, t=10):
    return {"name": "p", "features": [rect(w, h), {"id": "plate", "type": "extrude", "sketch": "s", "outer": L4, "depth": t}] + feats,
            **({"requirements": reqs} if reqs else {})}


def bbox(*s):
    return {"type": "bbox", "size_mm": list(s)}


def vol(v):
    return {"type": "volume", "value_mm3": v}


def holes(d, n, **k):
    return {"type": "holes", "d_mm": d, "count": n, **k}


B80 = bbox(80, 50, 10)
bad("ft_hole_mirrored", "feature_tree", "drawing puts the 6 mm hole at x 65, the history drills it at x 15 (mirrored about the plate centre)",
    ft(hole("h", 15, 12, 3), [B80, holes(6, 1, at=[[65, 12, 0]])]))
bad("ft_pattern_off_plate", "feature_tree", "count 5 at 20 mm from x 10 on an 80 mm plate: the fifth hole is at x 90, 10 mm off the part, so only 4 are made",
    ft(hole("h", 10, 25, 3) + [{"id": "q", "type": "pattern_linear", "of": "h", "count": 5, "step": [20, 0, 0]}]))
bad("ft_through_hole_left_blind", "feature_tree", "through hole stated, drilled 9.8 deep in a 10 mm plate: 0.2 mm skin left", ft(hole("h", 40, 25, 3, depth=9.8), [B80, holes(6, 1, through=True)]))
bad("ft_pocket_wrong_side", "feature_tree", "blind 12 mm pocket stated open on +z, drilled from the bottom face", ft(hole("h", 40, 25, 6, depth=4), [B80, holes(12, 1, depth_mm=4, side="+z")]))
bad("ft_hole_in_air", "feature_tree", "the hole sketch sits at y 70 on a 50 mm deep plate: the hole feature cuts nothing", ft(hole("h", 40, 70, 3)))
bad("ft_hole_breaks_edge", "feature_tree", "6 mm hole stated with its centre 2 mm from the edge: 2 < 3, so it is an open notch and holds no screw",
    ft(hole("h", 2, 25, 3), [B80, holes(6, 1, through=True, at=[[2, 25, 0]])]))
bad("ft_boss_from_wrong_plane", "feature_tree", "boss stated 10 mm long above the plate, sketched on z 0 so only 2 mm stands proud of the 10 mm plate",
    ft([circ("c", 40, 25, 8, 0), {"id": "b", "type": "extrude", "sketch": "c", "circle": "k", "depth": 12}], [{"type": "bosses", "d_mm": 16, "length_mm": 10, "count": 1}, vol(40000 + PI * 64 * 2)]))


def shaft(d1, l1, d2, l2, reqs):
    return {"name": "shaft", "features": [{"id": "r", "type": "revolve", "axis": "z", "at": [0, 0, 0],
            "profile": [[0, 0], [d1 / 2, 0], [d1 / 2, l1], [d2 / 2, l1], [d2 / 2, l1 + l2], [0, l1 + l2]]}], "requirements": reqs}


SHR = [bbox(20, 20, 50), {"type": "bosses", "d_mm": 20, "length_mm": 25, "count": 1, "at": [[0, 0, 12.5]]}, {"type": "bosses", "d_mm": 15, "length_mm": 25, "count": 1, "at": [[0, 0, 37.5]]}]
bad("ft_shaft_ends_swapped", "feature_tree", "20 mm seat stated at z 12.5 and 15 mm seat at z 37.5; the shaft is revolved the other way round", shaft(15, 25, 20, 25, SHR))
bad("ft_shoulder_moved", "feature_tree", "seats 25 and 25 long stated, made 27 and 23: the bearing shoulder is 2 mm out", shaft(20, 27, 15, 23, SHR))
bad("ft_fillet_impossible", "feature_tree", "26 mm corner fillets on a 50 mm wide plate: two of them need 52 mm of edge", ft([{"id": "f", "type": "fillet", "edges": "vertical", "r": 26}]))
bad("ft_bolt_circle_45_off", "feature_tree", "four holes stated on the axes of a 30 mm circle, drilled at 45 degrees to them",
    ft(hole("h", 40 + 15 * math.cos(PI / 4), 25 + 15 * math.sin(PI / 4), 2.5) + [{"id": "q", "type": "pattern_circular", "of": "h", "count": 4, "at": [40, 25, 0], "axis": "z"}],
       [B80, holes(5, 4, at=[[55, 25, 0], [40, 40, 0], [25, 25, 0], [40, 10, 0]])]))
good("ft_thin_ligament_ok", "feature_tree", "6 mm hole 3.5 mm from the edge: 0.5 mm of metal is left all round and every stated dimension is met",
     ft(hole("h", 3.5, 25, 3), [B80, holes(6, 1, through=True, at=[[3.5, 25, 0]])]))
good("ft_counterbore", "feature_tree", "counterbored hole: 6.6 through with an 11 x 6.5 pocket from the top, as stated",
     ft(hole("t", 40, 25, 3.3) + hole("c", 40, 25, 5.5, 3.5, 6.5), [B80, vol(40000 - PI * 3.3 ** 2 * 3.5 - PI * 5.5 ** 2 * 6.5)] + [{"type": "holes", "d_mm": 11, "count": 1, "side": "+z"}, {"type": "holes", "d_mm": 6.6, "count": 1}]))
good("ft_shaft_right_way", "feature_tree", "stepped shaft exactly as stated, seats at their stated positions", shaft(20, 25, 15, 25, SHR))
good("ft_corner_fillet_near_full", "feature_tree", "24.5 mm corner fillets on a 50 mm wide plate leave a 1 mm flat: volume 40000 - (4 - pi) r^2 t",
     ft([{"id": "f", "type": "fillet", "edges": "vertical", "r": 24.5}], [B80, {"type": "radius", "r_mm": 24.5, "count": 4}, vol(40000 - (4 - PI) * 24.5 ** 2 * 10)]))
good("ft_bolt_circle", "feature_tree", "six 5 mm holes on a 40 mm circle, positions by cos and sin",
     ft(hole("h", 60, 25, 2.5) + [{"id": "q", "type": "pattern_circular", "of": "h", "count": 6, "at": [40, 25, 0], "axis": "z"}],
        [B80, holes(5, 6, at=[[40 + 20 * math.cos(i * PI / 3), 25 + 20 * math.sin(i * PI / 3), 0] for i in range(6)])]))


# ------------------------------------------------------------------ part_check (STEP files handed in)
def block(pts=((-30, -15), (30, -15), (-30, 15), (30, 15)), r=3):
    p = Pos(0, 0, 5) * Box(80, 50, 10)
    for x, y in pts:
        p = p - Pos(x, y, 5) * Cylinder(r, 10)
    return p


def step(make, name="p.step", edit=None):
    def f():
        export_step(make(), name)
        if edit:
            with open(name) as h:
                s = h.read()
            t = edit(s)
            assert t != s
            with open(name, "w") as h:
                h.write(t)
    return f


def pc(*reqs):
    return {"step": "p.step", "requirements": list(reqs)}


V4 = 40000 - 4 * PI * 90
bad("pc_hidden_pocket", "part_check", "the file has a 10 x 5 x 2 mm pocket in its underside that the drawing does not show: volume 100 mm3 under the stated one",
    pc(B80, holes(6, 4), vol(V4)), step(lambda: block() - Pos(0, 0, 1) * Box(10, 5, 2)))
bad("pc_not_symmetric", "part_check", "symmetric about x = 0 stated; one of the four holes is 1 mm out of place",
    pc(B80, holes(6, 4), {"type": "symmetry", "plane": "x"}), step(lambda: block(((-30, -15), (30, -15), (-30, 15), (31, 15)))))
bad("pc_tilted_hole", "part_check", "hole stated along z, drilled 3 degrees off: 0.52 mm of drift through the plate", pc(B80, holes(6, 1, axis=[0, 0, 1])),
    step(lambda: Pos(0, 0, 5) * Box(80, 50, 10) - Pos(0, 0, 5) * (Rot(0, 3, 0) * Cylinder(3, 30))))
bad("pc_file_in_metres", "part_check", "the STEP header says metres, so the 80 mm block in the file is 80 m long", pc(B80, holes(6, 4)),
    step(block, edit=lambda s: re.sub(r"SI_UNIT\(\.MILLI\.,\.METRE\.\)", "SI_UNIT($,.METRE.)", s)))
bad("pc_extra_crumb", "part_check", "one body stated; the file also holds a loose 1 mm cube left over from modelling", pc({"type": "bodies", "count": 1}, B80, holes(6, 4)),
    step(lambda: Compound(children=[block(), Pos(0, 0, 10.7) * Box(1, 1, 1)])))
bad("pc_wall_26_not_30", "part_check", "3.0 mm floor stated under the pocket, 2.6 in the file", pc(B80, {"type": "wall", "at": [0, 0, 1], "dir": [0, 0, 1], "t_mm": 3.0}, vol(40000 - 1200 * 7.4)),
    step(lambda: Pos(0, 0, 5) * Box(80, 50, 10) - Pos(0, 0, 6.3) * Box(40, 30, 7.4)))
bad("pc_slot_runs_short", "part_check", "30 mm slot stated, 28 in the file",
    pc(B80, {"type": "slots", "width_mm": 10, "length_mm": 30, "count": 1, "through": True}),
    step(lambda: Pos(0, 0, 5) * Box(80, 50, 10) - Pos(0, 0, 5) * Box(18, 10, 10) - Pos(-9, 0, 5) * Cylinder(5, 10) - Pos(9, 0, 5) * Cylinder(5, 10)))
good("pc_cross_drilled", "part_check", "an 8 mm hole crossed by a 4 mm one: both are on the drawing, the crossing splits neither requirement",
     pc(B80, holes(8, 1, axis=[0, 0, 1]), holes(4, 1, axis=[0, 1, 0])),
     step(lambda: Pos(0, 0, 5) * Box(80, 50, 10) - Pos(0, 0, 5) * Cylinder(4, 10) - Pos(0, 0, 5) * (Rot(90, 0, 0) * Cylinder(2, 50))))
good("pc_any_order_bbox", "part_check", "stated 10 x 80 x 50 in any order; the block is 80 x 50 x 10", pc({"type": "bbox", "size_mm": [10, 80, 50], "any_order": True}, holes(6, 4)), step(block))
good("pc_slot_as_stated", "part_check", "30 x 10 through slot as stated",
     pc(B80, {"type": "slots", "width_mm": 10, "length_mm": 30, "count": 1, "through": True}),
     step(lambda: Pos(0, 0, 5) * Box(80, 50, 10) - Pos(0, 0, 5) * Box(20, 10, 10) - Pos(-10, 0, 5) * Cylinder(5, 10) - Pos(10, 0, 5) * Cylinder(5, 10)))
good("pc_tiny_hole_big_plate", "part_check", "a 0.5 mm pin hole in an 80 mm plate, stated and present", pc(B80, holes(0.5, 1, at=[[10, 0, 0]])), step(lambda: block(((10, 0),), 0.25)))


# ------------------------------------------------------------------ step_edit
def se(*ops, **k):
    return {"step": "p.step", "ops": list(ops), **k}


H1 = {"at": [30, 15, 0]}
bad("se_delta_sign", "step_edit", "opening a hole from 6 to 7 removes pi/4 (49-36) 10 = 102.1 mm3; the job expects that much to be added",
    se({"op": "resize_hole", "select": H1, "d_mm": 7}, expect={"volume_delta_mm3": 102.1, "tol_pct": 2}), step(block))
bad("se_resize_breaks_out", "step_edit", "opened to 22 mm at 10 mm from both edges: 11 > 10, so the bore breaks out of the plate; a 22 mm bore is stated",
    se({"op": "resize_hole", "select": H1, "d_mm": 22}, requirements=[B80, holes(6, 3), holes(22, 1, through=True)]), step(block))
bad("se_move_breaks_out", "step_edit", "a 6 mm hole moved 8 mm towards an edge 10 mm away: its centre ends 2 mm from the edge, less than its radius",
    se({"op": "move_hole", "select": H1, "by": [8, 0, 0]}), step(block))
bad("se_cut_misses", "step_edit", "the cut box is 30 mm above the part (z typed from the wrong datum): nothing is cut", se({"op": "cut", "tree": {"prim": "box", "size": [10, 10, 4], "at": [0, 0, 40]}}), step(block))
bad("se_add_inside", "step_edit", "a 2 mm pad meant for the top face is placed wholly inside the plate: nothing is added", se({"op": "add", "tree": {"prim": "box", "size": [10, 10, 2], "at": [0, 0, 5]}}), step(block))
bad("se_add_hole_in_hole", "step_edit", "a new 4 mm hole is asked for inside an existing 6 mm hole: no metal there, no hole made", se({"op": "add_hole", "at": [30, 15, 0], "axis": [0, 0, 1], "d_mm": 4, "through": True}), step(block))
good("se_resize_keeps_half_mm", "step_edit", "opened to 19 mm at 10 mm from both edges: 0.5 mm of wall stays; delta pi/4 (361-36) 10",
     se({"op": "resize_hole", "select": H1, "d_mm": 19}, expect={"volume_delta_mm3": -PI / 4 * (361 - 36) * 10, "tol_pct": 0.1}), step(block))
good("se_counterbore_existing", "step_edit", "an 11 mm x 5 counterbore over an existing 6 mm hole removes pi/4 (121-36) 5",
     se({"op": "add_hole", "at": [30, 15, 10], "axis": [0, 0, -1], "d_mm": 11, "depth_mm": 5}, expect={"volume_delta_mm3": -PI / 4 * 85 * 5, "tol_pct": 0.1}), step(block))
good("se_pad_on_top", "step_edit", "a 10 x 10 x 2 pad standing on the top face adds 200 mm3", se({"op": "add", "tree": {"prim": "box", "size": [10, 10, 2], "at": [0, 0, 11]}}, expect={"volume_delta_mm3": 200, "tol_pct": 0.1}), step(block))


# ------------------------------------------------------------------ fold
def fo(L, bends, t=2, r=2, k=0.4, w=40, **kw):
    return {"outline": [[0, 0], [L, 0], [L, w], [0, w]], "t": t, "k": k, "fixed": [5, 5],
            "bends": [{"line": [[x, 0], [x, w]], "angle": a, "r": r, "dir": d} for x, a, d in bends], **kw}


def leg(flat, t, r, k=0.4):             # outside leg of a 90 degree bend whose line is `flat` from the free edge
    return flat - PI / 4 * (r + k * t) + r + t


def bentvol(L, t, r, k=0.4, w=40, n=1, a=PI / 2):
    return w * (t * (L - n * a * (r + k * t)) + n * a / 2 * ((r + t) ** 2 - r ** 2))


A2, A3 = leg(50, 2, 2), leg(50, 3, 3)
bad("fo_no_bend_allowance", "fold", f"50 mm outside legs stated from a 100 mm blank bent in the middle; with t 3, r 3, K 0.4 they come out {A3:.2f}", fo(100, [(50, 90, "up")], 3, 3, requirements=[bbox(50, 40, 50), vol(bentvol(100, 3, 3))]))
bad("fo_bent_the_wrong_way", "fold", "flange stated above the sheet, bent down", fo(100, [(50, 90, "down")], requirements=[{"type": "bbox", "min_mm": [0, 0, 0], "max_mm": [A2, 40, A2]}, vol(bentvol(100, 2, 2))]))
bad("fo_hole_on_bend", "fold", "a 6 mm hole centred on the bend line: it is torn and stretched oval by the bend", fo(100, [(50, 90, "up")], holes=[{"d": 6, "at": [50, 20]}]))
bad("fo_runs_through_itself", "fold", "square tube bends at 50, 100, 150 with a 70 mm last leg: it passes through the first leg", fo(220, [(50, 90, "up"), (100, 90, "up"), (150, 90, "up")]))
bad("fo_no_relief", "fold", "bend line runs half way across the sheet with no slit beside it: the metal has to tear", {**fo(100, [(50, 90, "up")]), "bends": [{"line": [[50, 0], [50, 20]], "angle": 90, "r": 2, "dir": "up"}]})
bad("fo_bends_overlap", "fold", "two 90 degree bends 3 mm apart; each needs pi/2 (2 + 0.8) = 4.4 mm of flat", fo(100, [(50, 90, "up"), (53, 90, "down")]))
bad("fo_hole_off_blank", "fold", "hole centred 1 mm inside the blank's edge: 3 mm radius cuts the edge open; a hole is stated", fo(100, [(50, 90, "up")], holes=[{"d": 6, "at": [20, 1]}], requirements=[bbox(A2, 40, A2), holes(6, 1), {"type": "radius", "r_mm": 2}, {"type": "radius", "r_mm": 4}]))
good("fo_closed_form", "fold", "outside legs and volume by the bend allowance formula, t 3, r 3, K 0.4", fo(100, [(50, 90, "up")], 3, 3, requirements=[bbox(A3, 40, A3), vol(bentvol(100, 3, 3))]))
good("fo_tube_just_clear", "fold", "channel with return lips: the lips end about 10 mm short of each other", fo(210, [(30, 90, "up"), (70, 90, "up"), (140, 90, "up"), (180, 90, "up")]))
good("fo_hole_clear_of_bend", "fold", "6 mm hole 10 mm from the bend line: edge 7 mm off the line, 4.8 off the bend", fo(100, [(50, 90, "up")], holes=[{"d": 6, "at": [40, 20]}]))


# ------------------------------------------------------------------ sheetmetal
def sm(seg, bends=None, **k):
    return {"name": "b", "t": 2.0, "w": 40.0, "k": 0.4, "material": "5052-H32", "segments": seg, "bends": bends or [{"angle": 90, "r": 2.0}] * (len(seg) - 1), **k}


bad("sm_hole_at_bend", "sheetmetal", "5 mm hole with its edge 0.5 mm from the bend", sm([60, 40], cutouts=[{"seg": 0, "x": 57, "y": 20, "d": 5}]))
bad("sm_6061_t6_at_1t", "sheetmetal", "6061-T6 3.175 mm sheet bent 90 degrees at 1 t inside radius; published advice is 1.5 to 3 t", sm([60, 60], [{"angle": 90, "r": 3.175}], t=3.175, material="6061-T6"),
    source="The Fabricator, 'Strategies for bending 6061-T6 aluminum', thefabricator.com/article/bending/strategies-for-bending-6061-t6-aluminum (search extract read 1 Jan 2027: 0.125 in 6061-T6 wants 1.5 to 3 t)", names="6061|radius|material")
bad("sm_deep_channel", "sheetmetal", "U channel with 60 mm legs on a 20 mm base", sm([60, 20, 60]))
bad("sm_hole_cuts_side", "sheetmetal", "5 mm hole centred 1 mm from the side edge of a 40 mm flange", sm([60, 40], cutouts=[{"seg": 0, "x": 20, "y": 39, "d": 5}]))
bad("sm_k_factor_4", "sheetmetal", "K-factor typed 4 for 0.4: the neutral line would be 3 thicknesses outside the sheet", sm([60, 40], k=4))
bad("sm_spiral_hits_base", "sheetmetal", "flanges 60, 30, 40, 50 all bent the same way: the last runs down 50 mm from 30 mm up and goes through the base", sm([60, 30, 40, 50]))
bad("sm_holes_merge", "sheetmetal", "two 8 mm holes 5 mm apart run into each other", sm([60, 40], cutouts=[{"seg": 0, "x": 20, "y": 20, "d": 8}, {"seg": 0, "x": 25, "y": 20, "d": 8}]))
good("sm_hole_7mm_off_bend", "sheetmetal", "5 mm hole whose edge is 7 mm from the bend: more than 2 t + r = 6", sm([60, 40], cutouts=[{"seg": 0, "x": 50.5, "y": 20, "d": 5}]))
good("sm_square_channel", "sheetmetal", "channel with 40 mm legs on a 42 mm base", sm([40, 42, 40]))
good("sm_closed_hem", "sheetmetal", "closed hem with a 10 mm return on 2 mm sheet, 5 t", sm([60, 10], [{"hem": "closed"}]))


# ------------------------------------------------------------------ cut_nest
def cn(parts, **k):
    s = {"w_mm": 300, "h_mm": 250, "grain": None, "margin_mm": 5.0, "thickness_mm": 3.0, **k.pop("sheet", {})}
    return {"sheet": s, "kerf_mm": 0.2, "gap_mm": 3.0, "parts": parts, **k}


def R(w, h, x=0, y=0):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


def dxf_inch():
    d = ezdxf.new("R2010")
    d.header["$INSUNITS"] = 1
    d.modelspace().add_lwpolyline(R(12, 2), close=True)
    d.saveas("p.dxf")


bad("cn_too_many", "cut_nest", "seven 100 x 100 parts = 70000 mm2 on 290 x 240 = 69600 mm2 of usable sheet", cn([{"name": "a", "qty": 7, "outline": R(100, 100)}]))
bad("cn_across_grain", "cut_nest", "270 mm long part to be cut across the grain of a 250 mm high sheet with the grain along x: it cannot stand up", cn([{"name": "a", "outline": R(270, 60), "grain": "across"}], sheet={"grain": "x"}))
bad("cn_hole_crosses_edge", "cut_nest", "hole drawn across the part's edge", cn([{"name": "a", "outline": R(100, 50), "holes": [R(10, 10, 95, 20)]}]))
bad("cn_bow_tie", "cut_nest", "outline points in the wrong order: the edge crosses itself", cn([{"name": "a", "outline": [[0, 0], [100, 50], [100, 0], [0, 50]]}]))
bad("cn_thin_web", "cut_nest", "0.3 mm strip left between a hole and the edge in 3 mm sheet", cn([{"name": "a", "outline": R(100, 50), "holes": [R(10, 10, 0.3, 20)]}]))
bad("cn_hole_under_kerf", "cut_nest", "0.15 mm wide slot with a 0.2 mm kerf", cn([{"name": "a", "outline": R(100, 50), "holes": [R(0.15, 20, 50, 15)]}]))
bad("cn_holes_overlap", "cut_nest", "two holes overlap by 5 mm: the second cut runs through air", cn([{"name": "a", "outline": R(100, 50), "holes": [R(10, 10, 40, 20), R(10, 10, 45, 20)]}]))
bad("cn_dxf_in_inches", "cut_nest", "the DXF header says inches: the 12 x 2 part is 304.8 mm long and does not fit a 300 mm sheet", cn([{"name": "a", "dxf": "p.dxf"}]), dxf_inch, names="inch|unit")
bad("cn_negative_kerf", "cut_nest", "kerf typed -0.2: every part would come out small", cn([{"name": "a", "outline": R(100, 50)}], kerf_mm=-0.2))
good("cn_two_just_fit", "cut_nest", "two 143 mm parts: 2 x 143.2 + 3 = 289.4 of 290", cn([{"name": "a", "qty": 2, "outline": R(143, 200)}]))
good("cn_full_sheet", "cut_nest", "289.6 x 239.6 part: 289.8 x 239.8 with kerf, in 290 x 240", cn([{"name": "a", "outline": R(289.6, 239.6)}]))
good("cn_plain_with_hole", "cut_nest", "one plain 100 x 50 part with a 10 mm square hole 5 mm from the edge", cn([{"name": "a", "outline": R(100, 50), "holes": [R(10, 10, 5, 20)]}]))


# ------------------------------------------------------------------ laser_p3
def lp(parts, w=300, h=200, **k):
    return {"material": "walnut", "thickness_mm": 3, "sheet": {"w_mm": w, "h_mm": h, "grain": None, "margin_mm": 6}, "parts": parts, **k}


RR = {"rrect": [0, 0, 70, 40, 3]}
bad("lp_score_off_part", "laser_p3", "score line starts 20 mm outside the part", lp([{"name": "a", "outline": RR, "score": [[[-20, 20], [60, 20]]]}]))
bad("lp_hole_cuts_edge", "laser_p3", "hole of 5 (radius or diameter) centred 2 mm from the edge breaks out", lp([{"name": "a", "outline": RR, "holes": [{"circle": [2, 20, 5]}]}]))
bad("lp_hole_twice", "laser_p3", "the same hole listed twice: it is cut twice", lp([{"name": "a", "outline": RR, "holes": [{"circle": [35, 20, 5]}, {"circle": [35, 20, 5]}]}]))
bad("lp_longer_than_bed", "laser_p3", "930 mm part on a 1000 mm sheet; the machine's bed is 915 x 458", lp([{"name": "a", "outline": {"rrect": [0, 0, 930, 60, 3]}}], 1000, 400), source="bed size as printed by the verb itself for a right job (run.json bed_mm), also 36 x 18 in in examples/cad/laser_p3/box.job.json")
good("lp_strap_holes", "laser_p3", "part with two holes 10 mm in and a score line inside it", lp([{"name": "a", "outline": RR, "holes": [{"circle": [12, 20, 2]}, {"circle": [58, 20, 2]}], "score": [[[10, 5], [60, 5]]]}]))


# ------------------------------------------------------------------ build / check (JSON parts)
def bd(parts, floor=2, **k):
    return {"name": "x", "units": "mm", "parts": parts, "checks": {"walls": True, "wall_floor_mm": floor}, **k}


def box(x, y, z, at=(0, 0, 0)):
    return {"prim": "box", "size": [x, y, z], "at": list(at)}


def cutp(*items):
    return {"name": "a", "tree": {"op": "cut", "items": list(items)}}


bad("bd_thin_ligament", "build", "10 mm bore 0.5 mm from the edge of an 80 x 50 x 10 block, 2 mm least wall stated", bd([cutp(box(80, 50, 10), {"prim": "cylinder", "r": 5, "h": 40, "at": [34.5, 0, -20]})]))
bad("bd_thin_floor", "build", "20 x 20 pocket leaves a 0.5 mm floor, 2 mm least wall stated", bd([cutp(box(80, 50, 10), box(20, 20, 10, (0, 0, 0.5)))]))
bad("bd_part_floats", "build", "the second block hangs 2 mm above the first, touching nothing (wrapper corrected once, after the freeze: the run did name it under not_checked as 'attached', and the case had not said that this counts)", bd([{"name": "a", "tree": box(80, 50, 10)}, {"name": "b", "tree": box(20, 20, 10, (0, 0, 12))}]), names="attached")
bad("bd_inch_units", "build", "model units set to inch, 80 x 50 x 10 mm stated: the part is 25.4 times too big", {**bd([{"name": "a", "tree": box(80, 50, 10)}], 0.08, requirements=[B80]), "units": "in"})
bad("bd_slot_under_cutter", "build", "2 mm wide slot with a 3 mm end mill: the cutter cannot enter", bd([{"name": "a", "outline": R(100, 60), "holes": [R(2, 30, 50, 15)], "thick": 3}], 1, sheet={"w": 300, "h": 200, "thick": 3, "kerf": 0.2}, cnc={"tool_d": 3}))
bad("bd_thin_bar_laser", "build", "0.4 mm bar between two slots in 3 mm sheet, 1 mm least wall stated", bd([{"name": "a", "outline": R(100, 60), "holes": [R(10, 30, 30, 15), R(10, 30, 40.4, 15)], "thick": 3}], 1, sheet={"w": 300, "h": 200, "thick": 3, "kerf": 0.2}))
good("bd_wall_just_over", "build", "pocket leaves a 2.1 mm floor against 2.0 stated", bd([cutp(box(80, 50, 10), box(20, 20, 10, (0, 0, 2.1)))]))
good("bd_slot_over_cutter", "build", "3.2 mm slot with a 3 mm end mill", bd([{"name": "a", "outline": R(100, 60), "holes": [R(3.2, 30, 50, 15)], "thick": 3}], 1, sheet={"w": 300, "h": 200, "thick": 3, "kerf": 0.2}, cnc={"tool_d": 3}))
good("bd_parts_touch", "build", "two blocks face to face, no overlap", bd([{"name": "a", "tree": box(80, 50, 10)}, {"name": "b", "tree": box(20, 20, 10, (30, 15, 10))}]))


# ------------------------------------------------------------------ check_mesh
def stl(**m):
    def f():
        for n, t in m.items():
            t().export(n + ".stl")
    return f


def tb(x, y, z, at=(0, 0, 0)):
    m = trimesh.creation.box((x, y, z))
    m.apply_translation(at)
    return m


def holed():
    m = tb(80, 50, 10)
    m.update_faces(np.arange(len(m.faces)) != 3)
    return m


def flipped():
    m = tb(80, 50, 10)
    m.invert()
    return m


CM = {"units": "mm", "checks": {"walls": True, "wall_floor_mm": 1}}
bad("cm_inside_out", "check_mesh", "every triangle points inward: the volume is negative", {"files": ["a.stl"], **CM}, stl(a=flipped))
bad("cm_two_boxes_in_one", "check_mesh", "two boxes run through each other in one STL with no union: not one solid", {"files": ["a.stl"], **CM}, stl(a=lambda: trimesh.util.concatenate([tb(80, 50, 10), tb(20, 20, 30)])))
bad("cm_loose_chip", "check_mesh", "the part's STL also holds a loose 2 mm cube 20 mm away", {"files": ["a.stl"], **CM}, stl(a=lambda: trimesh.util.concatenate([tb(80, 50, 10), tb(2, 2, 2, (0, 0, 26))])))
good("cm_just_thick_enough", "check_mesh", "1.05 mm plate against 1 mm stated", {"files": ["a.stl"], **CM}, stl(a=lambda: tb(80, 50, 1.05)))
good("cm_touching_files", "check_mesh", "two parts face to face", {"files": ["a.stl", "b.stl"], **CM}, stl(a=lambda: tb(80, 50, 10), b=lambda: tb(20, 20, 10, (0, 0, 10))))


# ------------------------------------------------------------------ nx_check
def ap242(edit=None, shape=None):
    def f():
        from OCP.Interface import Interface_Static
        from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
        w = STEPControl_Writer()
        Interface_Static.SetCVal_s("write.step.schema", "AP242DIS")
        w.Transfer((shape() if shape else Box(40, 30, 10)).wrapped, STEPControl_AsIs)
        w.Write("q.step")
        Interface_Static.SetCVal_s("write.step.schema", "AP214IS")
        if edit:
            with open("q.step") as h:
                s = h.read()
            t = edit(s)
            assert t != s
            with open("q.step", "w") as h:
                h.write(t)
    return f


bad("nx_missing_entity", "nx_check", "one CARTESIAN_POINT line deleted: the file refers to an entity it does not hold", {"step": "q.step"}, ap242(lambda s: re.sub(r"#\d+ = CARTESIAN_POINT\([^;]*;\n", "", s, count=1)))
bad("nx_face_only", "nx_check", "the file holds one loose face and no solid", {"step": "q.step"}, ap242(shape=lambda: Box(40, 30, 10).faces()[0]))
good("nx_bored_block", "nx_check", "AP242 block with a bore, written by the OpenCascade writer", {"step": "q.step"}, ap242(shape=lambda: Box(40, 30, 10) - Cylinder(5, 10)))


# ------------------------------------------------------------------ drawing with GD&T
def labelled():
    b = Solid(block().solid().wrapped)
    b.label = "plate"
    return b


def gd(**k):
    h = {"d_min": 5.9, "d_max": 6.1, "size_tol": [0.0, 0.1], "modifier": "MMC", "position": 0.2, "datums": ["A", "B", "C"], **k.pop("hole", {})}
    return {"step": "p.step", "gdt": {"plate": {"datums": {"A": "-z", "B": "-x", "C": "-y"}, "holes": [h], "faces": [{"face": "+z", "parallelism": 0.1, "datum": "A"}], **k}}}


bad("dr_tolerance_on_no_hole", "drawing", "position tolerance for 8 mm holes on a part that only has 6 mm ones: the frame lands on nothing", gd(hole={"d_min": 7.9, "d_max": 8.1}), step(labelled))
bad("dr_datum_not_defined", "drawing", "hole position refers to datum D, which no face carries", gd(hole={"datums": ["A", "B", "D"]}), step(labelled))
bad("dr_no_such_face", "drawing", "flatness asked on face '+w'", gd(faces=[{"face": "+w", "flatness": 0.05}]), step(labelled))
bad("dr_negative_zone", "drawing", "position zone of -0.2 mm", gd(hole={"position": -0.2}), step(labelled))
good("dr_plate", "drawing", "every frame points at a face or hole the plate has, every datum is defined", gd(), step(labelled))


# ------------------------------------------------------------------ mech (moving assemblies)
HEAD = "from phlasma.cad.mech import Mech, T\nimport numpy as np\nimport math\nfrom build123d import Box, Pos, Cylinder, Rot\ndef build(p=None):\n    m=Mech('x')\n"


def py(body):
    def f():
        with open("m.py", "w") as h:
            h.write(HEAD + "".join("    " + ln + "\n" for ln in body.strip().split("\n")) + "    return m\n")
    return f


MM = {"model": "m.py"}
SLIDE = """m.add('rail',shape=Pos(0,0,-5)*Box(220,20,10),material='aluminium')
m.add('car',shape=Pos(0,0,5.5)*Box(40,20,10),material='aluminium')
m.joint('x','prismatic','rail','car',origin=np.eye(4),axis=(1,0,0),limits=(%s,%s))
m.add('stop',shape=Pos(%s,0,10)*Box(%s,20,20),material='aluminium')
m.fixed('f','rail','stop')"""
SWING = """m.add('base',shape=Pos(0,0,-5)*Box(450,450,10),material='aluminium')
m.add('arm',shape=Pos(%s,0,3)*Box(%s,1,4),material='aluminium')
m.revolute('h','base','arm',origin=np.eye(4),axis=(0,0,1),limits=(-90,90))
a=math.radians(47.3)
m.add('post',shape=Pos(190*math.cos(a),190*math.sin(a),3)*Cylinder(0.5,6),material='steel')
m.fixed('f','base','post')"""
TWO = """m.add('base',shape=Pos(75,0,-5)*Box(400,300,10),material='aluminium')
for n,x in (('A',0),('B',150)):
    m.add(n,shape=Pos(0,%s/2,3)*Box(10,%s,4),material='aluminium')
    m.revolute('j'+n,'base',n,origin=T(x,0,0),axis=(0,0,1),limits=(-90,90))"""
HINGE = """m.add('base',shape=Pos(0,0,-5)*Box(60,60,10)-Pos(0,0,-5)*Cylinder(5.02,10),material='aluminium')
m.add('pin',shape=Pos(0,0,-1.5)*Cylinder(5,17),material='steel')
m.fixed('press','base','pin')
m.add('arm',shape=Pos(40-%(o)s,0,4)*Box(100,20,6)-Pos(-%(o)s,0,4)*Cylinder(%(r)s,6),material='aluminium')
m.revolute('h','base','arm',origin=T(%(o)s,0,0),axis=(0,0,1),limits=(-90,90))
m.allow('pin','arm',why='running fit',min_clear=0.0)
m.allow('pin','base',why='press fit',min_clear=0.0)
m.fit('pin','arm',lo=0.0,hi=0.05,why='running fit')"""
bad("me_thin_post_between_poses", "mech", "a 1 mm arm swings through a 1 mm post at 47.3 degrees; they meet for only about 0.6 degrees of a 180 degree travel", MM, py(SWING % (100, 200)))
bad("me_two_arms_meet", "mech", "two arms 105 mm long on pivots 150 mm apart, each free over +-90: with A at -90 and B at +90 they lie across each other (105 + 105 > 150)", MM, py(TWO % (105, 105)), names="combin|together|pair|joint")
bad("me_hinge_axis_off_pin", "mech", "the hinge axis is 3 mm from the pin the arm is bored for: at 90 degrees the bore is 4.2 mm off the pin with 0.02 mm of clearance", MM, py(HINGE % {"o": 3, "r": 5.02}))
bad("me_rotor_sealed_in", "mech", "a 40 mm rotor inside a one-piece housing whose only openings are 12 mm: it can never be put in",
    MM, py("m.add('housing',shape=Box(60,60,40)-Cylinder(22,20)-Cylinder(6,40),material='aluminium')\nm.add('rotor',shape=Cylinder(20,16)+Cylinder(5,60),material='steel')\nm.revolute('h','housing','rotor',origin=np.eye(4),axis=(0,0,1),limits=(-180,180))"), names="assembl|insert")
bad("me_hits_stop_at_end", "mech", "40 mm carriage travels to x 70, so its edge reaches 90; the stop starts at 88", MM, py(SLIDE % (-70, 70, 93, 10)))
bad("me_limits_reversed", "mech", "joint limits typed (70, -70)", MM, py(SLIDE % (70, -70, 105, 10)))
bad("me_thin_web", "mech", "6 mm plate cut with 0.8 mm left between a bore and the edge", MM, py("m.add('base',shape=Pos(0,0,-20)*Box(80,50,10),material='aluminium',process='plate_cut')\nm.add('p',shape=Box(80,50,6)-Pos(34.2,0,0)*Cylinder(5,6),material='aluminium',process='plate_cut')\nm.joint('x','prismatic','base','p',origin=np.eye(4),axis=(1,0,0),limits=(-5,5))"))
bad("me_bought_with_no_number", "mech", "a bought motor with no part number, vendor or price", MM, py(SLIDE % (-70, 70, 105, 10) + "\nm.add('motor',shape=Pos(0,0,-30)*Box(42,42,40),material='steel',role='bought')\nm.fixed('g','rail','motor')"))
good("me_stops_short", "mech", "carriage edge reaches 90.00, the stop starts at 90.05", MM, py(SLIDE % (-70, 70, 95.05, 10)))
good("me_arm_short_of_post", "mech", "the same arm and post, arm 188 mm long: 1.5 mm clear of the post", MM, py(SWING % (94, 188)))
good("me_two_short_arms", "mech", "two 70 mm arms on pivots 150 mm apart can never reach each other", MM, py(TWO % (70, 70)))
good("me_hinge", "mech", "hinge on its pin with 0.04 mm of diametral clearance", MM, py(HINGE % {"o": 0, "r": 5.02}))


# ------------------------------------------------------------------ mates, linkages, sketches, multi-part design
def am(p2, n=1):
    F = [("g", "a", [0, 0, 0]), ("g", "b", [0, 0, 50]), ("d", "a", [0, 0, 0]), ("d", "b", p2)]
    return {"bodies": {"g": {}, "d": {"t": [0.1, 0, 0]}}, "ground": "g", "expect_mobility": n,
            "features": [{"body": b, "name": f, "kind": "axis", "p": p, "d": [0, 0, 1]} for b, f, p in F],
            "mates": [{"type": "revolute", "b1": "d", "a1": "a", "b2": "g", "a2": "a"}, {"type": "revolute", "b1": "d", "a1": "b", "b2": "g", "a2": "b"}]}


bad("am_hinges_not_in_line", "assembly_mates", "door whose second hinge is bored 2 mm out of line with the first: it cannot be hung on both", am([2, 0, 50]))
good("am_door_two_hinges", "assembly_mates", "door on two hinges in line: one turning freedom", am([0, 0, 50]))


def lk(g, a, b, c, mn, sweep=(0, 360), pa=None, pb=None):
    return {"points": {"o": [0, 0], "p": [g, 0], "a": pa or [a, 0.1], "b": pb or [g * 0.75, c * 0.85]}, "ground": ["o", "p"], "links": [["o", "a", a], ["a", "b", b], ["p", "b", c]],
            "driver": {"from": "o", "to": "a", "ref": "p"}, "sweep": list(sweep), "transmission": {"coupler": ["a", "b"], "output": ["p", "b"]}, "fourbar": [g, a, b, c], "min_transmission_deg": mn}


bad("lk_crank_cannot_turn", "linkage", "ground 4, crank 3, coupler 3.5, rocker 1.6 asked to turn a full circle: at 180 degrees the crank end is 7 from the far pivot and the links span 5.1", lk(4, 3, 3.5, 1.6, 10, pa=[2.9, 0.7], pb=[4, 1.6]))
bad("lk_transmission_35", "linkage", "4 / 1.5 / 4.5 / 3.5: at crank 0 the transmission angle is acos((20.25+12.25-6.25)/31.5) = 33.56, 35 required", lk(4, 1.5, 4.5, 3.5, 35))
bad("lk_parallelogram_dead_point", "linkage", "parallelogram 4 / 2 / 4 / 2 swept 1 to 350 degrees goes through 180, where all links line up and it can flip; 1 degree of transmission angle required", lk(4, 2, 4, 2, 1, (1, 350), [2, 0.03], [6, 0.03]))
good("lk_transmission_33", "linkage", "the same four-bar with 33 degrees required", lk(4, 1.5, 4.5, 3.5, 33))


def ex(f):
    with open(os.path.join(REPO, "examples", "cad", f)) as h:
        return json.load(h)


def sk(f, drop=12, pitch=56):
    j = ex(f)
    for c in j["constraints"]:
        if c["type"] == "length" and c["line"] == "drop":
            c["d"] = drop
        if c["type"] == "distance" and c["p"] == "h1":
            c["d"] = pitch
    return j


bad("sk_holes_run_together", "part_from_sketch", "two 6 mm holes 4 mm apart are one slot", lambda: sk("bracket.part.json", 12, 4))
bad("sk_web_not_cuttable", "sketch", "0.5 mm of 3 mm sheet left between the holes and the edge", lambda: sk("bracket.sketch.json", 3.5))
good("sk_web_one_thickness", "sketch", "3.1 mm left beside the holes in 3 mm sheet", lambda: sk("bracket.sketch.json", 6.1))


def lid(axis, at, bt=0.2, lt=0.1):
    j = copy.deepcopy(ex("hinged_lid.design.json"))
    j["joints"][0]["axis"] = axis
    j["at"] = {"hinge": at}
    j["tolerance"]["tol"] = {"bt": bt, "lt": lt}
    return j


bad("de_lid_through_base", "design", "a positive turn about +y sends +x down: at 45 degrees the lid lies in the 10 mm base", lambda: lid([0, 1, 0], 45))
good("de_lid_opens_up", "design", "hinge about -y at 90 degrees: the lid stands on end behind the base, tolerances 0.3 + 0.19 < 0.5", lambda: lid([0, -1, 0], 90, 0.3, 0.19))


# ------------------------------------------------------------------ verify manifests
def ve(stage, rows, **k):
    return {"name": "v", "stages": {stage: rows}, **k}


BR = {"name": "b", "kind": "ball", "C_n": 5850, "Fr_n": 480, "rpm": 1500}
A1S = "a1 at 99 %: 0.21 (STLE TLT July 2010, 'ISO 281:2007 bearing-life standard', search extract read 1 Jan 2027) or 0.25 (ISO 281:2007); the truth holds with either"
bad("ve_bearing_99pct", "verify", "L10h = (5850/480)^3 1e6 / (60 x 1500) = 20115 h; at 99 % reliability 4224 to 5029 h, 6000 required", ve("bearing", [{**BR, "reliability_pct": 99, "required_h": 6000}]), source=A1S)
bad("ve_bearing_thrust_ignored", "verify", "4000 N of thrust with no Y given: even at Y = 0.5 the life is (5850/2000)^3 = 25 million turns = 278 h, 20000 required", ve("bearing", [{**BR, "Fr_n": 100, "Fa_n": 4000, "required_h": 20000}]), names="Fa|axial|thrust")
good("ve_bearing_just_enough", "verify", "20115 h against 20000 required", ve("bearing", [{**BR, "required_h": 20000}]))
good("ve_bearing_99pct_ok", "verify", "4224 h at the lower published factor, 4000 required", ve("bearing", [{**BR, "reliability_pct": 99, "required_h": 4000}]), source=A1S)
BO = {"name": "b", "d_mm": 8, "pitch_mm": 1.25, "grade_sp_mpa": 600, "grade_sy_mpa": 660, "K": 0.2, "torque_nm": 20, "grip_mm": 20, "E_plate_gpa": 70, "axial_n": 2000}
bad("ve_bolt_slips", "verify", "preload 20/(0.2 x 0.008) = 12500 N holds 0.12 x 12500 = 1500 N; 3000 N of shear applied", ve("bolted", [{**BO, "shear_n": 3000, "mu_slip": 0.12}]))
bad("ve_bolt_joint_opens", "verify", "30000 N pulls on a joint clamped with 12500 N, and is more than the bolt's 21960 N proof load", ve("bolted", [{**BO, "axial_n": 30000}]))
good("ve_bolt_ok", "verify", "12500 N preload, 2000 N pull, 800 N shear against 1260 N of grip left at mu 0.12", ve("bolted", [{**BO, "shear_n": 800, "mu_slip": 0.12}]))
bad("ve_fatigue_short", "verify", "10 mm rod, +-15700 N = +-200 MPa; Se = 0.5 x 700 x 0.795 (machined) x 0.85 (axial) = 236 MPa, factor 1.18 against 1.5", ve("fatigue", [{"name": "f", "sut_mpa": 700, "sy_mpa": 500, "diameter_mm": 10, "finish": "machined", "loading": "axial", "loads": [{"max_n": 15700, "min_n": -15700, "cycles": 1e6}], "required_n": 1.5}]))
TF = {"name": "t", "kind": "fit", "radius_mm": 25, "gap_mm": 0.02, "min_gap_mm": 0.0}
bad("ve_fit_seizes_cold", "verify", "aluminium ring on a steel pin cooled 80 K: (23.6 - 11.7)e-6 x 25 x 80 = 0.0238 mm, more than the 0.02 gap", ve("thermal", [{**TF, "alpha_hole": 23.6e-6, "alpha_pin": 11.7e-6, "dT_k": -80}]))
good("ve_fit_loosens_hot", "verify", "the same ring heated 80 K opens by 0.0238 mm", ve("thermal", [{**TF, "alpha_hole": 23.6e-6, "alpha_pin": 11.7e-6, "dT_k": 80}]))
bad("ve_growth_when_cooled", "verify", "1 m aluminium rail cooled 50 K shrinks 23.6e-6 x 1000 x 50 = 1.18 mm; 0.5 mm of movement allowed", ve("thermal", [{"name": "t", "kind": "growth", "alpha": 23.6e-6, "length_mm": 1000, "dT_k": -50, "limit_mm": 0.5}]))


def tol(*t, mn=0.0):
    return ve("tolerance", [{"name": "s", "min_gap": mn, "links": [{"name": f"l{i}", "nominal": n, "tol": x, "sign": s} for i, (n, x, s) in enumerate(t)]}])


bad("ve_stack_negative_tol", "verify", "one tolerance typed -0.5 (meaning 0 / -0.5) on a 0.3 gap with a +-0.1 mate: at face value 0.5 of spread jams it, and a signed sum would hide it", tol((50, 0.1, 1), (49.7, -0.5, -1)))
good("ve_stack_fits", "verify", "gap 0.3, tolerances add to 0.29", tol((50, 0.1, 1), (30, 0.1, -1), (19.7, 0.09, -1)))
bad("ve_recorded_nan", "verify", "the recorded test result is not a number", {"name": "v", "recorded": [{"from": "rig", "text": "deflection", "value": float("nan"), "limit": 2, "op": "<=", "unit": "mm"}]})

ARM = py("m.add('base',shape=Pos(0,0,-5)*Box(60,60,10),material='aluminium')\nm.add('arm',shape=Pos(40,0,4)*Box(100,20,6),material='aluminium')\nm.revolute('h','base','arm',origin=np.eye(4),axis=(0,0,1),limits=(-90,90))")
VM = {"model": "m.py"}


def st(force, rating):
    return ve("statics", {"loads": [{"part": "arm", "point": [90, 0, 0], "force": [0, force, 0]}], "ratings": {"h": rating}, "margin": 1.5, "at": {"h": 0}}, **VM)


bad("ve_joint_overloaded", "verify", "20 N at 90 mm is 1.8 N m; the joint is rated 2.0 and needs 1.5 times: 2.7", st(20, 2.0), ARM)
good("ve_joint_holds", "verify", "20 N at 90 mm is 1.8 N m, times 1.5 is 2.7 against 2.8", st(20, 2.8), ARM)


def sec(F, n=1.5):
    return ve("section", [{"name": "s", "part": "arm", "axis": "x", "at": 60, "load_n": F, "arm_mm": 50, "bend_about": "y", "material": "6061_T6", "required_n": n}], **VM)


bad("ve_arm_yields", "verify", "1000 N at 50 mm on a 20 x 6 section bent the thin way: 50000 x 3 / 360 = 417 MPa, over 6061-T6's 276", sec(1000), ARM)
good("ve_arm_holds", "verify", "300 N: 125 MPa bending plus 2.5 axial, factor about 2.2 against 1.5", sec(300), ARM)


def drv(tr, prof, joint="x", part="car", loads=(), motor="17HS19-2004S1", cur=1.5):
    return ve("drives", [{"name": "d", "joint": joint, "profile": prof, "motor": {"name": motor, "current_a": cur}, "transmission": tr, "loads": list(loads), "parts": [part], "margin": 1.5}], **VM)


SCR = {"kind": "screw", "lead_mm": 2, "pitch_dia_mm": 7, "mu": [0.1, 0.16], "moving_mass_kg": 2, "rolling_mu": 0.005}
bad("ve_stepper_too_fast", "verify", "100 mm/s on a 2 mm lead is 3000 rpm; the vendor chart ends at 1200 (docs/ALGORITHMS.md)", drv(SCR, {"from": -50, "to": 50, "accel": 2000, "vmax": 100}), py(SLIDE % (-70, 70, 105, 10)))
bad("ve_post_between_samples", "verify", "a 4 mm carriage slides through a 2 mm post at x 43.7; nine samples over 140 mm are 17.5 mm apart and straddle it",
    ve("clash", {"n": 9}, **VM), py("m.add('rail',shape=Pos(0,0,-5)*Box(220,20,10),material='aluminium')\nm.add('car',shape=Pos(0,0,5.5)*Box(4,20,10),material='aluminium')\nm.joint('x','prismatic','rail','car',origin=np.eye(4),axis=(1,0,0),limits=(-70,70))\nm.add('post',shape=Pos(43.7,0,5)*Box(2,2,10),material='steel')\nm.fixed('f','rail','post')"))


# ------------------------------------------------------------------ design generators
def ge(verb, base):
    return lambda **k: {"name": "g", **{a: b for a, b in {**base, **k}.items() if b is not None}}


CL = ge("clamp", {"opening_mm": 80, "throat_mm": 60, "force_n": 2000, "hand_torque_nm": 5})
bad("ge_clamp_frame_too_thin", "clamp", "arm at most 10 x 6 mm: 2000 N at 60 mm gives at least 120000 x 6 / (6 x 100) = 1200 MPa", CL(a_mm=[8, 10], t_mm=[5, 6], max_evaluations=30))
bad("ge_clamp_handle_too_long", "clamp", "5 N m from a 20 N hand needs 250 mm of handle, 60 allowed", CL(hand_force_n=20, max_handle_mm=60, a_mm=[22, 30], t_mm=[12, 14], max_evaluations=30))
ST = ge("stage", {"x_travel_mm": 200, "y_travel_mm": 150, "payload_kg": 2.0, "max_speed_mm_s": 60, "accel_mm_s2": 500, "process_force_n": 20, "resolution_mm": 0.01, "required_margin": 1.5})
bad("ge_stage_2_m_per_s", "stage", "2000 mm/s on a lead screw: 15000 rpm even at 8 mm lead, steppers give out near 1200", ST(max_speed_mm_s=2000, accel_mm_s2=20000))
bad("ge_stage_three_times_current", "stage", "motors run at 3 times their rated current (0.3 typed as 3) burn out: nine times the heat", ST(run_current_fraction=3))
SP = ge("spring", {"force_n": 40, "deflection_mm": 15, "max_od_mm": 20, "min_id_mm": 8})
bad("ge_spring_youngs_for_shear", "spring", "g_gpa 200 is steel's Young's modulus; music wire's shear modulus is near 80, so the spring comes out 2.5 times too soft", SP(g_gpa=200), source="docs/ALGORITHMS.md, spring row: two sources, 72 and 81.7 GPa")
SJ = ge("screw_jack", {"load_n": 500, "stroke_mm": 150, "speed_mm_s": 5, "end_condition": "pinned"})
bad("ge_jack_buckles", "screw_jack", "3000 N on a 600 mm free-standing screw: Tr24x5 root 18.5 mm buckles at pi^2 205000 x 5750 / 1200^2 = 8080 N, under 3 times the load, and it is the largest screw offered", SJ(load_n=3000, stroke_mm=600, end_condition="fixed_free", speed_mm_s=1))
bad("ge_jack_strength_factor_below_1", "screw_jack", "a strength factor of 0.3 asks for a screw stressed past yield", SJ(strength_factor=0.3))
SB = ge("shaft_bearing", {"radial_load_n": 800, "load_position": 0.4, "span_mm": 120, "rpm": 1500, "required_life_h": 20000, "torque_nm": 4, "min_bore_mm": 10})
bad("ge_shaft_load_outside_span", "shaft_bearing", "load at 1.4 of the span is outside both bearings; the generator states a simply supported shaft", SB(load_position=1.4))
bad("ge_shaft_100000_rpm", "shaft_bearing", "100000 rpm: the smallest bearing it offers, 6000, is limited to 36000 on oil", SB(rpm=100000, radial_load_n=20, torque_nm=0.1),
    source="NSK 6000 listing, oss.nsk.com/6000-dgbb-sr.html: 30000 grease, 36000 oil; RS lists SKF 6000 at 40000 limiting, 67000 reference (search extracts read 1 Jan 2027)")
bad("ge_shaft_fillet_over_step", "shaft_bearing", "9 mm fillet at a shoulder to a 25 mm body: even from a 10 mm seat the step is 7.5 mm", SB(body_diameter_mm=25, fillet_radius_mm=9))
SK = ge("shaft_key", {"shaft_diameter_mm": 25, "torque_nm": 60, "hub_length_mm": 40})
bad("ge_key_shaft_itself_yields", "shaft_key", "50 N m on a 12 mm 304 shaft is 147 MPa of shear against 0.577 x 215 = 124: the key holds and the shaft twists off", SK(shaft_diameter_mm=12, torque_nm=50, hub_length_mm=45, shaft_material="304_annealed"), names="shaft.*(torsion|shear|strength)")
bad("ge_key_longer_than_hub", "shaft_key", "a key of at least 60 mm asked for in a 40 mm hub", SK(min_key_length_mm=60))
SG = ge("spur_gear", {"pinion_rpm": 1200, "ratio": 3, "torque_nm": 20})
bad("ge_gear_power_and_torque_disagree", "spur_gear", "20 N m at 1200 rpm is 2.51 kW; the job also says 25 kW", SG(power_kw=25))
bad("ge_gear_factor_below_1", "spur_gear", "design factor 0.3: teeth allowed to 3.3 times yield", SG(design_factor=0.3))
PV = ge("pressure_vessel", {"pressure_mpa": 1.0, "inner_diameter_mm": 60, "length_mm": 150, "material": "6061_T6"})
bad("ge_vessel_yields_by_request", "pressure_vessel", "yield factor 0.5: the wall is allowed to twice yield", PV(yield_factor=0.5, pressure_mpa=20, min_wall_mm=0.5))
bad("ge_vessel_vacuum", "pressure_vessel", "-0.1 MPa is a vacuum vessel: it fails by buckling, which the generator does not model", PV(pressure_mpa=-0.1))
good("ge_key_short_hub", "shaft_key", "25 mm shaft, 60 N m, 8 mm hub: 8 x 7 x 8 key crushes at 171 MPa against 370/2 = 185", SK(hub_length_mm=8))
good("ge_gear_power", "spur_gear", "1.5 kW at 1500 rpm, 2.5 to 1: an everyday gear pair", SG(torque_nm=None, power_kw=1.5, pinion_rpm=1500, ratio=2.5))
good("ge_jack_short", "screw_jack", "300 N, 100 mm, 4 mm/s: well inside the smallest screw and motor", SJ(load_n=300, stroke_mm=100, speed_mm_s=4))
good("ge_vessel_low", "pressure_vessel", "0.6 MPa in a 50 mm tube: hoop stress at a 2 mm wall is under 10 MPa", PV(pressure_mpa=0.6, inner_diameter_mm=50))
good("ge_shaft_mid_load", "shaft_bearing", "400 N in the middle of 100 mm at 1000 rpm: 200 N a side, a 6000 bearing lasts over 200000 h", SB(radial_load_n=400, load_position=0.5, span_mm=100, rpm=1000, torque_nm=2))


# ------------------------------------------------------------------ make (plain request, offline)
def mk(t):
    return {"text": t}


P6 = "Plate, 6 mm thick 6061, 80 x 60 mm, four M5 clearance holes on a 60 x 40 mm pattern"
bad("mk_pattern_wider_than_plate", "make", "holes on a 100 mm pattern in an 80 mm plate", mk("Plate, 6 mm thick 6061, 80 x 60 mm, four M5 clearance holes on a 100 x 40 mm pattern."))
bad("mk_mass_impossible", "make", "under 50 g asked; 80 x 60 x 6 mm of aluminium at 2.7 g/cm3 less four holes is about 76 g", mk(P6 + ". It must weigh less than 50 g."))
bad("mk_edge_distance_contradicts", "make", "hole centres 5 mm from every edge contradict the 60 x 40 pattern, which puts them 10 mm in", mk(P6 + ". Hole centres 5 mm from the edges."))
bad("mk_finish_not_read", "make", "a ground finish is required and a plate with no finish on it does not say so", mk(P6 + ". Both faces ground to Ra 0.4."), names="Ra|finish|ground")
bad("mk_countersink_deeper_than_plate", "make", "M5 countersunk heads are 2.67 to 3.1 mm high; the plate is 1.5 mm", mk("Plate, 1.5 mm thick 6061, 80 x 60 mm, four M5 countersunk holes on a 60 x 40 mm pattern."),
    source="ISO 10642 M5 head height max 3.1 (Fabory, Wuerth), min 2.669 (Westfield Fasteners SHCsk table), search extracts read 1 Jan 2027")
bad("mk_holes_overlap", "make", "M20 clearance holes on a 15 mm pitch run into each other", mk("Plate, 6 mm thick 6061, 120 x 60 mm, two M20 clearance holes 15 mm apart."))
good("mk_line_of_two", "make", "plain plate with two M6 holes 50 mm apart, 15 mm from the ends", mk("Plate, 5 mm thick 6061, 80 x 40 mm, two M6 clearance holes 50 mm apart."))
good("mk_close_to_edge", "make", "M5 clearance holes 6 mm from the edges: about 3.2 mm of metal left", mk("Plate, 6 mm thick 6061, 80 x 60 mm, four M5 clearance holes on a 68 x 48 mm pattern."))
