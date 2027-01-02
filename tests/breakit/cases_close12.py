"""Siblings of the defects the third blind round found: for each, a wrong job of another shape and a right one beside it. Written after reading blind3's verdicts and the checks, before any fix,
so they are not blind; they say whether a fix is general. Truth is by construction or by the closed form in `why`. Simulation only, nothing built.
Verdict as in cases_blind3, and a run that ends not_fully_checked and names the gap counts as refused."""
import contextlib
import io
import json
import math
import os
import runpy
import shutil
import sys
import tempfile
import re

from build123d import Box, Cylinder, Pos, Rot

from tests.breakit import cases_blind3 as B
from tests.breakit.harness import Case

CASES = []


def call(verb, job, files=None, names=None):
    d, cwd, av = tempfile.mkdtemp(prefix="c12_"), os.getcwd(), sys.argv
    try:
        os.chdir(d)
        if files:
            files()
        with open("job.json", "w") as f:
            json.dump(job, f)
        sys.argv = ["phlasma", "--out", "o", "cad", verb, "job.json"]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with contextlib.suppress(SystemExit):
                runpy.run_module("phlasma", run_name="__main__")
        with open("o/run.json") as f:
            r = json.load(f)
    finally:
        os.chdir(cwd)
        sys.argv = av
        shutil.rmtree(d, ignore_errors=True)
    s, nc = r["status"], json.dumps(r.get("not_checked") or [])
    if s == "bad_job":
        return "refused", r.get("error", "")
    if s == "check_failed":
        return "fail", str(r.get("failed_checks"))
    if s not in ("ok", "not_fully_checked"):
        raise RuntimeError(f"status {s}: {r.get('error')}")
    if names and re.search(names, nc, re.I):
        return "refused", "named in not_checked: " + nc[:150]
    return ("pass" if s == "ok" else "fail"), "not_checked: " + nc[:170]


def add(truth, name, area, why, job, files=None, names=None, split="dev"):
    CASES.append(Case(id="close12/" + name, area=area, truth=truth, why=why, split=split, run=lambda: call(area, job() if callable(job) else job, files, names)))


def bad(*a, **k):
    add("bad", *a, **k)


def good(*a, **k):
    add("good", *a, **k)


# ------------------------------------------------------------------ ve_arm_yields: which way a section is bent
YARM = B.py("m.add('base',shape=Pos(0,0,-5)*Box(60,60,10),material='aluminium')\nm.add('arm',shape=Pos(0,40,4)*Box(20,100,6),material='aluminium')\nm.revolute('h','base','arm',origin=np.eye(4),axis=(0,0,1),limits=(-90,90))")


def sec(F, axis, about):
    return B.ve("section", [{"name": "s", "part": "arm", "axis": axis, "at": 60, "load_n": F, "arm_mm": 50, "bend_about": about, "material": "6061_T6", "required_n": 1.5}], **B.VM)


bad("section_weak_way_other_arm", "verify", "the arm lies along y and is bent about x, the thin way: 50000 x 3 / 360 = 417 MPa against 276", sec(1000, "y", "x"), YARM)
bad("section_bent_about_nothing", "verify", "bend_about names no axis ('zzz')", sec(300, "x", "zzz"), B.ARM)
bad("section_bent_about_its_normal", "verify", "a section cut across x cannot be bent about x: that is torsion, which this row does not compute", sec(300, "x", "x"), B.ARM)
good("section_strong_way", "verify", "1000 N bent about z, the 20 mm way: 50000 x 10 / 4000 = 125 MPa plus 8.3 axial, factor 2.07", sec(1000, "x", "z"), B.ARM)


# ------------------------------------------------------------------ ft_shaft_ends_swapped: where along its own axis
def collar(z0, at, reqs=()):
    return {"name": "c", "features": [{"id": "r", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[0, 0], [10, 0], [10, z0], [15, z0], [15, z0 + 10], [10, z0 + 10], [10, 100], [0, 100]]}],
            "requirements": [B.bbox(30, 30, 100), B.vol(math.pi * (100 * 90 + 225 * 10)), {"type": "bosses", "d_mm": 30, "length_mm": 10, "count": 1, "at": [at]}, {"type": "bosses", "d_mm": 20}]}


def lugs(which):
    a = Box(40, 20, 50) - Pos(5, 0, 5) * Box(30, 20, 30)            # a C with its spine at -x: lugs z -25..-10 and 20..25
    return lambda: a - Pos(0, 0, -17.5 if which == "low" else 22.5) * Cylinder(4, 15 if which == "low" else 5)


def lug(t):
    return B.pc(B.bbox(40, 20, 50), B.vol(40 * 20 * 50 - 30 * 20 * 30 - math.pi * 16 * t), B.holes(8, 1, at=[[0, 0, 22.5]]))



bad("collar_15_along", "feature_tree", "a 30 mm collar stated with its middle at z 50, turned at z 30 to 40", collar(30, [0, 0, 50]))
bad("hole_in_the_other_lug", "part_check", "8 mm hole stated in the 5 mm lug at z 22.5, drilled in the 15 mm lug below it on the same axis", lug(15), B.step(lugs("low")), names="along")
good("collar_in_place", "feature_tree", "the same collar at z 45 to 55, as stated", collar(45, [0, 0, 50]))
good("collar_stated_at_its_face", "feature_tree", "the same collar, its position stated on its lower face", collar(45, [0, 0, 45]))
good("hole_in_its_lug", "part_check", "8 mm hole in the lug it is stated in", lug(5), B.step(lugs("high")))

# ------------------------------------------------------------------ pc_cross_drilled: one hole drilled through others
W4 = "two 12 mm bores crossed by one 4 mm hole through the whole 80 mm block"
good("one_hole_across_two_bores", "part_check", W4, B.pc(B.B80, B.holes(12, 2, axis=[0, 0, 1]), B.holes(4, 1, axis=[1, 0, 0], through=True)),
     B.step(lambda: Pos(0, 0, 5) * Box(80, 50, 10) - Pos(-20, 0, 5) * Cylinder(6, 10) - Pos(20, 0, 5) * Cylinder(6, 10) - Pos(0, 0, 5) * (Rot(0, 90, 0) * Cylinder(2, 80))))


def tube(both):
    t = Cylinder(10, 60) - Cylinder(6, 60)
    return lambda: t - (Rot(90, 0, 0) * Cylinder(2, 30) if both else Pos(0, 10, 0) * (Rot(90, 0, 0) * Cylinder(2, 20)))


TUBE = B.pc(B.bbox(20, 20, 60), {"type": "bosses", "d_mm": 20, "count": 1}, B.holes(12, 1, axis=[0, 0, 1]), B.holes(4, 1, axis=[0, 1, 0], through=True))
good("pin_hole_through_a_tube", "part_check", "4 mm pin hole through both walls of a 20 x 12 tube, stated as one through hole", TUBE, B.step(tube(True)))
bad("pin_hole_one_wall_only", "part_check", "the pin hole goes through one wall and stops in the bore; a hole through the tube is stated", TUBE, B.step(tube(False)), names="bore|opens into")


# ------------------------------------------------------------------ se_counterbore_existing
good("counterbore_from_below", "step_edit", "a 14 mm x 3 counterbore from the bottom face over a 6 mm hole removes pi/4 (196-36) 3",
     B.se({"op": "add_hole", "at": [-30, -15, 0], "axis": "z", "d_mm": 14, "depth_mm": 3}, expect={"volume_delta_mm3": -math.pi / 4 * 160 * 3, "tol_pct": 0.1}), B.step(B.block))
bad("counterbore_over_the_edge", "step_edit", "a 24 mm counterbore over a hole 10 mm from both edges breaks out of the plate",
    B.se({"op": "add_hole", "at": [30, 15, 10], "axis": "-z", "d_mm": 24, "depth_mm": 3}), B.step(B.block))


# ------------------------------------------------------------------ fo_hole_on_bend
def fo3(cut):
    return B.fo(100, [(50, 90, "up")], 3, 3, cutouts=[cut])


bad("slot_beside_the_bend", "fold", "t 3, r 3: the bend takes 46.7 to 53.3 mm; a slot starts at 55, 1.7 mm off it, half a thickness", fo3(B.R(8, 20, 55, 10)))
bad("slot_inside_the_bend", "fold", "a 3 x 20 slot along the bend, wholly inside it: its edges are stretched open", fo3(B.R(3, 20, 48.5, 10)))
good("slot_well_clear", "fold", "the same slot 20 mm further out", fo3(B.R(8, 20, 75, 10)))
U = [[44, 8], [90, 8], [90, 32], [44, 32], [44, 29], [87, 29], [87, 11], [44, 11]]
good("lanced_tab_with_relief", "fold", "a tab cut free on three sides by a 3 mm slot that runs past both ends of the bend: the slot is the bend relief and has to touch the bend",
     {**B.fo(100, [(50, 90, "up")], 2, 2, cutouts=[U]), "bends": [{"line": [[50, 11], [50, 29]], "angle": 90, "r": 2, "dir": "up"}]})
good("window_across_the_bend", "fold", "a 36 x 16 opening across the corner of an angle: its edges along the bend are 15 mm clear of it, the other two run square across it", B.fo(100, [(50, 90, "up")], cutouts=[B.R(36, 16, 32, 12)]))

# ------------------------------------------------------------------ dr_negative_zone, dr_no_such_face
FL = {"face": "+z", "flatness": 0.05}
bad("flatness_below_zero", "drawing", "flatness of -0.05 mm", B.gd(faces=[{"face": "+z", "flatness": -0.05}]), B.step(B.labelled))
bad("position_zero_without_mmc", "drawing", "a zero position zone with no material condition can never be met", B.gd(hole={"position": 0.0, "modifier": "RFS"}), B.step(B.labelled))
bad("size_limits_reversed", "drawing", "size tolerance written [0.1, -0.1]: the lower limit is above the upper", B.gd(hole={"size_tol": [0.1, -0.1]}), B.step(B.labelled))
bad("modifier_misspelt", "drawing", "modifier 'MCC' for 'MMC': the frame is drawn without one", B.gd(hole={"modifier": "MCC"}), B.step(B.labelled))
bad("datum_on_no_face", "drawing", "datum A on face 'bottom'", B.gd(datums={"A": "bottom", "B": "-x", "C": "-y"}), B.step(B.labelled))
good("position_zero_at_mmc", "drawing", "a zero zone at MMC is ordinary practice: the bonus tolerance is all of it", B.gd(hole={"position": 0.0}), B.step(B.labelled))

# ------------------------------------------------------------------ generators
bad("spring_g_ten_times_low", "spring", "g_gpa 7.9 for 79: a wire ten times too soft does not exist in steel", B.SP(g_gpa=7.9))
good("spring_g_measured", "spring", "g_gpa 80, between the two published values 72 and 81.7", B.SP(g_gpa=80))
bad("shaft_fillet_over_smaller_step", "shaft_bearing", "7 mm fillet up to a 30 mm body: from the 17 mm seat the step is 6.5, from the 20 mm one 5", B.SB(body_diameter_mm=30, min_bore_mm=17, fillet_radius_mm=7))
bad("shaft_fillet_under_the_bearing", "shaft_bearing", "a 6004 is 12 wide; the shoulder is 10 mm from its middle and a 6 mm fillet starts 4 mm from it, inside the bearing", B.SB(body_diameter_mm=40, min_bore_mm=20, fillet_radius_mm=6))
good("shaft_small_fillet", "shaft_bearing", "a 1.5 mm fillet on the same step, clear of the bearing", B.SB(body_diameter_mm=25, min_bore_mm=17, fillet_radius_mm=1.5))
bad("gear_power_ten_times_low", "spur_gear", "20 N m at 1200 rpm is 2.51 kW; the job also says 0.25", B.SG(power_kw=0.25))
good("gear_power_and_torque_agree", "spur_gear", "20 N m at 1200 rpm and 2.51 kW: the same load twice", B.SG(power_kw=2.51))
bad("jack_nut_of_cheese", "screw_jack", "no such nut material: there is no friction value for it", B.SJ(nut="cheese"))
bad("jack_lubrication_unknown", "screw_jack", "no such state of lubrication", B.SJ(lubrication="wet"))
bad("stage_nut_of_cheese", "stage", "no such nut material", B.ST(screw_nut=["steel", "cheese", "dry"]))
bad("clamp_one_number_range", "clamp", "a_mm is a range [low, high]; one number is given", B.CL(a_mm=24))

# ------------------------------------------------------------------ me_rotor_sealed_in
bad("ball_in_a_closed_box", "mech", "a 20 mm ball in a box that is closed all round", B.MM,
    B.py("from build123d import Sphere\nm.add('box',shape=Box(40,40,40)-Box(30,30,30),material='aluminium')\nm.add('ball',shape=Sphere(10),material='steel')\nm.revolute('h','box','ball',origin=np.eye(4),axis=(0,0,1),limits=(-90,90))"), names="assembl|insert")
bad("dumbbell_through_a_plate", "mech", "a bar with a 20 mm head on each side of a 10 mm hole in one plate", B.MM,
    B.py("m.add('plate',shape=Box(60,60,10)-Cylinder(5.3,10),material='aluminium')\nm.add('bar',shape=Cylinder(5,16)+Pos(0,0,10)*Cylinder(10,8)+Pos(0,0,-10)*Cylinder(10,8),material='steel')\nm.revolute('h','plate','bar',origin=np.eye(4),axis=(0,0,1),limits=(-90,90))"), names="assembl|insert")
good("rotor_in_an_open_pot", "mech", "a 40 mm rotor in a pot that is open at the top: it drops in", B.MM,
     B.py("m.add('pot',shape=Box(60,60,40)-Pos(0,0,5)*Cylinder(22,30),material='aluminium')\nm.add('rotor',shape=Pos(0,0,3)*Cylinder(20,20),material='steel')\nm.revolute('h','pot','rotor',origin=np.eye(4),axis=(0,0,1),limits=(-180,180))"))
bad("joint_kind_hinge", "mech", "joint kind 'hinge' is none of fixed, revolute, continuous, prismatic: it was moved as a slide", B.MM,
    B.py("m.add('a',shape=Box(20,20,10),material='steel')\nm.add('b',shape=Pos(0,0,12)*Box(20,20,10),material='steel')\nm.joint('h','hinge','a','b',origin=np.eye(4),axis=(0,0,1),limits=(0,5))"))
good("joint_kind_continuous", "mech", "the same two parts on a joint that turns all the way round", B.MM,
     B.py("m.add('a',shape=Box(20,20,10),material='steel')\nm.add('b',shape=Pos(0,0,12)*Box(20,20,10),material='steel')\nm.joint('h','continuous','a','b',origin=np.eye(4),axis=(0,0,1))"))


# ------------------------------------------------------------------ design: the travel a joint's limits allow
def lid(axis, kind="revolute", limits=(0, 110)):
    j = B.lid(axis, 0)
    j["joints"][0].update(kind=kind, limits=list(limits))
    return j


bad("lid_travel_through_base", "design", "drawn closed, but its limits 0 to 110 about +y turn the lid down into the base", lambda: lid([0, 1, 0]), names="limit|sweep|swept|travel")
bad("lift_goes_below_the_base", "design", "a lift-off lid whose limits let it go 5 mm down into the base", lambda: lid([0, 0, 1], "prismatic", (-5, 30)), names="limit|sweep|swept|travel")
good("lid_travel_opens_up", "design", "the same hinge about -y: 0 to 110 opens up and back", lambda: lid([0, -1, 0]))
good("lift_goes_up", "design", "the lift-off lid goes 0 to 30 mm up", lambda: lid([0, 0, 1], "prismatic", (0, 30)))

# ------------------------------------------------------------------ verify: a requirement nothing measures; rows with a key missing
BRG = {"bearing": [{**B.BR, "required_h": 20000}]}
bad("requirement_with_no_check", "verify", "the manifest states a mass limit and no stage weighs anything", {"name": "v", "stages": BRG, "requirements": [{"text": "weighs under 12 kg"}]}, names="12 kg")
good("bearing_alone", "verify", "the same bearing with nothing else stated", {"name": "v", "stages": BRG})
REC = {"from": "rig", "text": "deflection", "value": 1.0, "limit": 2, "op": "<=", "unit": "mm"}
for k in ("from", "text", "value"):
    bad("recorded_without_" + k, "verify", f"a recorded result with no '{k}'", {"name": "v", "recorded": [{a: b for a, b in REC.items() if a != k}]})
good("recorded_whole", "verify", "1.0 mm recorded against 2 allowed", {"name": "v", "recorded": [REC]})
bad("buildable_row_without_file", "buildable", "a row that names no file", {"flat": [{"material": "6061", "stock_in": 0.25}]})

# ------------------------------------------------------------------ keys and materials nothing reads
TWO = B.bd([{"name": "a", "tree": B.box(80, 50, 10)}])
SKP = lambda **k: {**B.sk("bracket.part.json"), **k}
MSG = "a misspelt key: what it asks for is not done and nothing says so"
bad("key_build", "build", MSG, {**TWO, "requirments": [B.bbox(1, 1, 1)]})
bad("key_check_mesh", "check_mesh", MSG, {"files": ["a.stl"], **B.CM, "matrial": "steel"}, B.stl(a=lambda: B.tb(80, 50, 10)))
bad("key_part_from_sketch", "part_from_sketch", MSG, lambda: SKP(requirments=[B.bbox(1, 1, 1)]))
bad("key_linkage", "linkage", MSG, {**B.lk(4, 1.5, 4.5, 3.5, 33), "min_transmision_deg": 60})
bad("key_mech", "mech", MSG, {**B.MM, "mate": True}, B.ARM)
bad("key_drawing", "drawing", MSG, {"step": "p.step", "gdandt": B.gd()["gdt"]}, B.step(B.labelled))
bad("key_assembly_mates", "assembly_mates", MSG, {**{k: v for k, v in B.am([0, 0, 50]).items() if k != "expect_mobility"}, "expected_mobility": 3})
bad("key_laser_p3", "laser_p3", MSG, B.lp([{"name": "a", "outline": B.RR}], kerf=0.5))
good("comment_key_build", "build", "a key that starts with '_' is a comment", {**TWO, "_why": "trial"})
good("comment_key_linkage", "linkage", "a key that starts with '_' is a comment", {**B.lk(4, 1.5, 4.5, 3.5, 33), "_why": "trial"})
bad("material_sheetmetal", "sheetmetal", "no such metal: no bend radius is known for it", B.sm([60, 40], material="unobtainium"), names="unobtainium")
bad("material_laser", "laser_p3", "no such material: nothing says it may be cut at all", {**B.lp([{"name": "a", "outline": B.RR}]), "material": "unobtainium"}, names="unobtainium")
good("material_sheetmetal_steel", "sheetmetal", "1 mm mild steel bent at 1 mm", B.sm([60, 40], [{"angle": 90, "r": 1.0}], t=1.0, material="mild steel"))
good("material_laser_ply", "laser_p3", "birch plywood", {**B.lp([{"name": "a", "outline": B.RR}]), "material": "3 mm birch plywood"})
