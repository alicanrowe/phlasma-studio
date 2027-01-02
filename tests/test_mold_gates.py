"""phlasma cad mold_gates: every gate catches a planted fault and passes the sound case next to it. Small invented shapes only; simulation only, nothing built."""
import json
import math
import os

import numpy as np
import pytest

trimesh = pytest.importorskip("trimesh")
mf = pytest.importorskip("manifold3d")

from phlasma.cad import VERBS                       # noqa: E402
from phlasma.cad import mold as MO                  # noqa: E402
from phlasma.cad import moldcheck as MC             # noqa: E402
from phlasma.cad import mold_gates as MG            # noqa: E402
from phlasma.cad import pour_fill as PF             # noqa: E402
from phlasma.cad.assemble import _voxel as vx       # noqa: E402
from phlasma.core.jobs import run_verb              # noqa: E402

LONG = {**MG.BOLT, "len_mm": 31.75}


def box(x0, x1, y0, y1, z0, z1, holes=(), d=7.1):
    """a box with vertical through holes at (x, y)"""
    m = mf.Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0])
    for x, y in holes:
        m = m - mf.Manifold.cylinder(z1 - z0 + 20, d / 2, d / 2, 48).translate([x, y, z0 - 10])
    o = m.to_mesh()
    return trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3], np.asarray(o.tri_verts))


class Flags(list):
    def __call__(self, kind, where, msg, **kw):
        self.append((kind, where, msg))

    def kinds(self):
        return {f[0] for f in self}


def gates(parts, job=None, core=(), force=None, moment=None):
    f = Flags()
    rep, cons, bolts = MG.joint_gates({"bolt": LONG, **(job or {})}, parts, list(parts), set(core), force or {}, moment or {}, MC.DEFAULTS, f)
    return f, rep, bolts


# ---------------------------------------------------------------- plate table
def _clamped(r, n):
    """finite differences for D w'''' = q on a 1 x r plate, w = dw/dn = 0, nu 0.3: (beta, alpha) as Roark defines them"""
    import scipy.sparse as s
    from scipy.sparse.linalg import spsolve
    ny, h = int(round(n * r)), 1.0 / n

    def d4(m):
        main = np.full(m - 1, 6.0)
        main[[0, -1]] = 7.0
        return s.diags([1.0, -4.0, main, -4.0, 1.0], [-2, -1, 0, 1, 2], shape=(m - 1, m - 1)) / h ** 4
    d2 = lambda m: s.diags([1.0, -2.0, 1.0], [-1, 0, 1], shape=(m - 1, m - 1)) / h ** 2
    A = s.kron(d4(n), s.identity(ny - 1)) + s.kron(s.identity(n - 1), d4(ny)) + 2 * s.kron(d2(n), d2(ny))
    w = spsolve(A.tocsc(), np.ones((n - 1) * (ny - 1))).reshape(n - 1, ny - 1)
    return np.array([6 * 2 * w[0].max() / h ** 2, w.max() * 12 * (1 - 0.3 ** 2)])


@pytest.mark.parametrize("r", [1.0, 1.2, 1.4, 1.6, 1.8, 2.0])
def test_plate_table_is_the_clamped_plate_solution(r):
    a, b = _clamped(r, 20), _clamped(r, 40)
    ref = b + (b - a) / 3                                                   # Richardson
    assert np.allclose(MO._roark(r), ref, rtol=0.006), (MO._roark(r), ref)


def test_one_plate_table_and_one_modulus():
    p = MC.plate_fixed_uniform(0.01, 200, 100, 5, 2000)                     # the old second table read 0.0226 here, 18 % low
    assert abs(p["deflection_mm"] - 0.0277 * 0.01 * 100 ** 4 / (2000 * 125)) < 1e-9
    assert MC.DEFAULTS["print_E_mpa"] == MO.PETG_E_MPA
    assert MO._roark(3.0) == MO._ROARK_LONG


def test_skin_is_measured_not_volume_over_area():
    skin = box(100, 105, -50, 50, 0, 100).union(box(100, 130, 50, 60, 0, 100))       # 5 mm skin, 30 mm flange
    assert abs(MC.skin_of(skin, [0, 0, 1]) - 5.0) < 0.3 and MC.thickness_of(skin, 100 * 100) > 7.5


# ---------------------------------------------------------------- hold-down
def _P(**k):
    return MC._deep(MC.DEFAULTS, {"rods": {"parts": "^ROD", "count": 1, "preload_n": 3000.0}, "bench": {"b_mm": 38, "h_mm": 140, "overhang_mm": 150, "E_mpa": 9000, "fb_mpa": 9},
                                  "cap": {"area_mm2": 5000, "allow_mpa": 10}, **k})


def _stack(length=235, hole=10.0):
    """a rod along z through a bench plate (z -10 to 0) and a bridge (z 190 to 200): 210 mm between outer faces"""
    c = trimesh.creation.cylinder(4.7625, length, transform=trimesh.transformations.translation_matrix([0, 0, 95]))
    h = [(0, 0)] if hole else []
    return {"ROD1": c, "BENCH": box(-50, 50, -50, 50, -10, 0, h, hole or 1), "BRIDGE": box(-50, 50, -20, 20, 190, 200, h, hole or 1)}


def test_sound_holddown_has_no_flag():
    f = Flags()
    out, _ = MG.holddown(1000.0, _P(), _stack(235), f)
    assert not f, f
    r = out["rods"][0]
    assert abs(r["between_plates_mm"] - 210) < 0.1 and abs(r["needed_mm"] - (210 + 2 * (8.6 + 2 * 1.5875))) < 0.1


@pytest.mark.parametrize("fault, P, parts, kind", [
    ("rod yields", {"rods": {"area_mm2": 5.0}}, {}, "holddown_rod"),                                       # 400 MPa on 250
    ("rod too short", {}, {"length": 225}, "holddown_rod_length"),
    ("bought rod too short", {"rods": {"length_mm": 228.6}}, {"length": 235}, "holddown_rod_length"),
    ("no rod hole", {}, {"length": 235, "hole": 0}, "holddown_rod_hole"),
    ("rod missing in the model", {"rods": {"parts": "^NOPE"}}, {"length": 235}, "holddown_rod_length"),
    ("no preload", {"rods": {"preload_n": None}}, {"length": 235}, "holddown_preload"),
    ("preload under the load", {"rods": {"preload_n": 500.0}}, {"length": 235}, "holddown_preload"),
    ("thin board bends", {"bench": {"b_mm": 300, "h_mm": 19}}, {"length": 235}, "holddown_bench"),
    ("bench not given", {"bench": None}, {"length": 235}, "holddown_unchecked"),
    ("cap crushed", {"cap": {"area_mm2": 200}}, {"length": 235}, "holddown_cap")])
def test_holddown_faults(fault, P, parts, kind):
    f = Flags()
    p = _P()
    for k, v in P.items():
        p[k] = None if v is None else {**p[k], **v}
    MG.holddown(1000.0, p, _stack(**parts), f)
    assert f.kinds() == {kind}, (fault, f)


def test_bearing_plate_is_a_rectangle():
    assert abs(MG.washer_area({"l_mm": 76, "w_mm": 38, "id_mm": 10}) - (76 * 38 - math.pi * 25)) < 1e-9
    assert MG.washer_area({"od_mm": 76, "id_mm": 10}) > 1.5 * MG.washer_area({"l_mm": 76, "w_mm": 38, "id_mm": 10})


# ---------------------------------------------------------------- a small mold with a core, through the verb
def cored(d, gap=0.2):
    """40 mm core in a 20 mm gap: BASE, two shell halves, one core standing on a 10 mm floor gap (on a post), open top"""
    os.makedirs(d, exist_ok=True)
    box(-70, 70, -70, 70, -10, 0).union(box(-5, 5, -5, 5, -1, 10)).export(f"{d}/BASE_pull_down.stl")
    ring = box(-60, 60, -60, 60, 0, 100).difference(box(-40, 40, -40, 40, -1, 101))
    ring.difference(box(-70, gap / 2, -70, 70, -1, 101)).export(f"{d}/A1_pull_0_deg.stl")
    ring.difference(box(-gap / 2, 70, -70, 70, -1, 101)).export(f"{d}/A2_pull_180_deg.stl")
    box(-20, 20, -20, 20, 10, 130).export(f"{d}/K1_pull_up.stl")


def _cored_job(d, **k):
    return {"mold": d, "wall": 20, "res": 2.0, "pour": [30, 0, 120], "fill_level": 90, "rim": 80, "groups": {"core": "^K"}, "density": 2000, **k}


def test_uplift_is_never_silently_zero(tmp_path):
    d = str(tmp_path / "m")
    cored(d)
    ok = MC.analyse(_cored_job(d))
    want = 2000 * 9.81 * 0.08 * (0.04 * 0.04 - 0.01 * 0.01)                   # head on the underside, less the post
    assert abs(ok["holddown"]["core_uplift_n"] / want - 1) < 0.05
    for g in ({"core": "^CORE"}, {}):                                         # a typo in the pattern, and no pattern at all
        r = MC.analyse(_cored_job(d, groups=g))
        assert r["holddown"]["core_uplift_n"] is None and "K1" in next(f["msg"] for f in r["flags"] if f["kind"] == "holddown_no_core")
    m = trimesh.load(f"{d}/K1_pull_up.stl")
    trimesh.Trimesh(m.vertices, m.faces[1:]).export(f"{d}/K1_pull_up.stl")     # an open core mesh is skipped by the fluid sum: unknown again, not zero
    r = MC.analyse(_cored_job(d))
    assert r["holddown"]["core_uplift_n"] is None and "holddown_no_core" in {f["kind"] for f in r["flags"]}
    cored(d)
    trimesh.load(f"{d}/K1_pull_up.stl").apply_translation([0, 0, 200]).export(f"{d}/K1_pull_up.stl")     # a core that the pour does not touch
    r = MC.analyse(_cored_job(d))
    assert r["holddown"]["core_uplift_n"] is None and "holddown_no_core" in {f["kind"] for f in r["flags"]}
    run = run_verb("cad", "moldcheck", VERBS["moldcheck"], _cored_job(d, groups={}), str(tmp_path / "o"), echo=False)
    assert run["status"] == "check_failed" and any("holddown_no_core" in b for b in run["checks"]["mold_ok"]["blocking"])


def test_shrink_stress_equal_to_strength_fails(tmp_path):
    d = str(tmp_path / "m")
    cored(d)
    kinds = lambda t: {f["kind"] for f in MC.analyse(_cored_job(d, physics={"gfrc_tensile_early_mpa": t}))["flags"]}
    assert "shrink_crack" in kinds(1.5)                                       # 1.5 on 1.5
    assert "shrink_crack" in kinds(1.5 * 1.25)                                # exactly the margin is not over it
    assert "shrink_crack" not in kinds(1.95)


def test_open_seam_leaks_until_a_seal_part_closes_it(tmp_path):
    d = str(tmp_path / "m")
    cored(d, gap=6.0)
    kinds = lambda **k: {f["kind"] for f in MC.analyse(_cored_job(d, **k))["flags"]}
    assert "leak" in kinds() or "no_pour_path" in kinds()
    for i, y in enumerate((-50, 50)):
        box(-3.2, 3.2, y - 6, y + 6, 0, 100).export(f"{d}/SEAL_cord_{i}.stl")
    r = MC.analyse(_cored_job(d, parts={"^SEAL": {"role": "seal"}}))
    assert not {"leak", "no_pour_path"} & {f["kind"] for f in r["flags"]} and r["seals"]["count"] == 2 and not any(k.startswith("SEAL") for k in r["parts"])
    assert not any("SEAL" in str(f["where"]) for f in r["flags"])
    assert all(not k.startswith("SEAL") for k in MO.load_parts(_cored_job(d, parts={"^SEAL": {"role": "seal"}})))


# ---------------------------------------------------------------- joints
def test_lift_is_shared_and_tipping_goes_to_the_far_bolts():
    X = np.array([[-100, 0], [100, 0]], float)
    C = np.array([[x, y] for x in np.linspace(-120, 120, 13) for y in np.linspace(-30, 30, 7)])
    T, r = MG.spread_load(X, C, 1000.0, 0, 0)
    assert np.allclose(T, 500, atol=1) and r < 1e-3
    T, r = MG.spread_load(X, C, 0.0, 0, -50000.0)                              # lifts the +x side; it pivots near the -x edge
    assert T[1] > 200 and T[0] < 30 and r < 1e-3
    assert MG.spread_load(np.zeros((0, 2)), C, 100.0, 0, 0)[1] > 0.5           # lift with no bolt cannot be balanced
    T, r = MG.spread_load(np.zeros((0, 2)), C, -1000.0, 0, 0)
    assert r < 1e-3                                                            # pressed down: the flange alone carries it


H4 = [(-40, -40), (40, -40), (-40, 40), (40, 40)]


def test_horizontal_joint_balance_catches_missing_bolts():
    up = {"B1": np.array([0, 0, 800.0])}
    low, top = lambda h: box(-60, 60, -60, 60, 0, 8, h), lambda h: box(-60, 60, -60, 60, 8, 16, h)
    f, rep, _ = gates({"A1": low(H4), "B1": top(H4)}, force=up)
    assert not f, f
    assert rep["joints"][0]["bolts"] == 4 and abs(rep["joints"][0]["worst_bolt_n"] - 200) < 2
    f, rep, _ = gates({"A1": low(H4[:2]), "B1": top(H4[:2])}, force=up)        # two bolts on one edge: 800 N lift also tips
    assert "joint_lift" in f.kinds()
    f, _, _ = gates({"A1": low([]), "B1": top([])}, {"joints": [{"a": "A1", "b": "B1", "why": "it will be fine"}]}, force=up)
    assert f.kinds() == {"joint_lift"}                                         # a written reason carries no force
    tip = {"B1": np.array([0, 60e3, 0.0])}                                     # 60 N m, no net lift: 2 bolts of 4 pull about 570 N at most
    f, rep, _ = gates({"A1": low(H4), "B1": top(H4)}, force={"B1": np.zeros(3)}, moment=tip)
    assert rep["joints"][0]["tip_nm"] == 60 and rep["joints"][0]["worst_bolt_n"] > 225 and "joint_lift" in f.kinds()


def test_every_large_pair_needs_a_bolt_clamp_or_reason():
    P = {"A1": box(0, 60, 0, 60, 0, 8), "B1": box(0, 60, 0, 60, 8, 16)}        # 36 cm2
    assert gates(P)[0].kinds() == {"unfastened_pair"}
    assert gates(P, {"joints": [{"a": "B1", "b": "A1", "why": ""}]})[0].kinds() == {"unfastened_pair"}      # an empty reason is none
    f, rep, _ = gates(P, {"joints": [{"a": "B1", "b": "A1", "how": "clamp", "why": "2 in spring clamp"}]})
    assert not f and rep["declared"][0]["pairs_covered"] == 1
    assert not gates({"A1": box(0, 40, 0, 40, 0, 8), "B1": box(0, 40, 0, 40, 8, 16)})[0]                    # 16 cm2


@pytest.mark.parametrize("gap, bad", [(0.0, True), (-0.02, True), (0.05, True), (0.1, False), (0.2, False)])
def test_mating_side_faces_need_clearance(gap, bad):
    P = {"A1": box(0, 20, 0, 20, 0, 90), "A2": box(20 + gap, 40, 0, 20, 0, 90)}                             # 18 cm2
    assert ("no_clearance" in gates(P)[0].kinds()) == bad


# ---------------------------------------------------------------- bolt room
ONE = [(0, 0)]


def plates(*extra, t=7.6):
    P = {"A1": box(-60, 60, -60, 60, 0, t, ONE), "B1": box(-60, 60, -60, 60, t, 2 * t, ONE)}
    for i, e in enumerate(extra):
        P[f"X{i}"] = e
    return P


def _problems(parts, job=None):
    f, rep, bolts = gates(parts, {"joints": [{"a": "X", "b": ".", "why": "test block"}], **(job or {})})
    assert len(bolts) == 1
    return " ".join(m for k, w, m in f if k == "bolt_room"), bolts[0]


def test_free_bolt_has_room_and_the_list_is_counted():
    msg, b = _problems(plates())
    assert msg == "" and b["either_way"] and abs(b["grip_mm"] - 15.2) < 0.05
    assert gates(plates())[1]["hardware"] == {"bolts": 1, "nuts": 1, "lock_washers": 1, "flat_washers": 2}


def test_shallow_pocket_on_one_side_forces_the_head_side_and_two_shut_sides_fail():
    lid = lambda z0: box(-60, 60, -60, 60, z0, z0 + 8)
    msg, b = _problems(plates(lid(15.2 + 12)), {"bolt": {**LONG, "wrench_mm": 5.5}})        # 12 mm over the back: no entry, and the 14.9 mm tail bottoms
    assert "straight entry" in msg and "tail hits X0" in msg
    msg, b = _problems(plates(lid(15.2 + 20)))                                              # 20 mm: a nut fits there, a bolt cannot enter
    assert msg == "" and b["head_on"] == "A1" and not b["either_way"]
    msg, _ = _problems(plates(lid(15.2 + 20), box(-60, 60, -60, 60, -28, -20)))
    assert "straight entry" in msg
    rule = {"bolt_rules": [{"pair": "A1/B1", "without": "^X1", "step": "before the board goes on"}]}
    msg, b = _problems(plates(lid(15.2 + 20), box(-60, 60, -60, 60, -28, -20)), rule)
    assert msg == "" and b["step"] == "before the board goes on"


def test_seat_is_the_back_face_also_when_the_seam_leans():
    """a seam leaning 5 degrees can start a ray in the air: the entry face is not the seat, and a real step in the seat still shows"""
    import trimesh
    T = math.tan(math.radians(5))
    v = [[x, y, z] for y in (-20, 20) for z in (-20, 20) for x in (1.3 + T * y, 7.6)]
    m = trimesh.convex.convex_hull(np.array(v, float))
    th, sp = MG._thickness(m, np.zeros(3), np.array([1.0, 0, 0]), 7.95)
    assert abs(th - 7.6) < 0.01 and sp < 0.01
    step = trimesh.boolean.union([m, trimesh.creation.box(bounds=[[7.0, 4, -20], [9.0, 20, 20]])], engine="manifold")
    assert MG._thickness(step, np.zeros(3), np.array([1.0, 0, 0]), 7.95)[1] > 1.0


def test_wrench_needs_swing():
    walls = [box(-12, 12, 9, 60, 15.2, 60), box(-12, 12, -60, -9, 15.2, 60), box(9, 60, -60, 60, 15.2, 60), box(-60, -9, -60, 60, 15.2, 60)]
    msg, _ = _problems(plates(*walls))                                                      # an 18 mm square well: nut and washer fit, no tool... but a slim socket does
    assert msg == ""
    well = [w for w in walls]
    msg, _ = _problems(plates(*well), {"bolt": {**LONG, "socket_od_mm": 19.0}})             # a fat 3/4 in socket does not
    assert "no slim socket" in msg


def test_short_bolt_narrow_seat_and_washer_count():
    assert "shorter than its stack" in _problems(plates(), {"bolt": {**LONG, "len_mm": 25.4}})[0]
    assert "washer" in _problems(plates(box(6, 30, -30, 30, 15.2, 30), box(6, 30, -30, 30, -15, 0)))[0]
    f, rep, _ = gates(plates(), {"bolt_rules": [{"pair": "B1/A1", "head_washers": 2}]})
    assert not f and rep["hardware"]["flat_washers"] == 3


def test_fasteners_are_tested_against_each_other():
    # two fasteners that share the same space: no way round is a fault; a second way round for one of them is taken
    shut = [{"at": np.zeros(3), "a": "A1", "b": "B1", "problems": [], "ways": [("A1", MG._cyl(np.zeros(3), np.array([0, 0, 1.0]), 8, 10), {})]} for _ in range(2)]
    MG._choose_sides(shut)
    assert all("overlaps the bolt" in b["problems"][0] for b in shut)
    shut[0]["problems"], shut[1]["problems"] = [], []
    shut[1]["ways"].append(("B1", MG._cyl(np.array([0, 0, 50.0]), np.array([0, 0, 1.0]), 8, 10), {}))
    MG._choose_sides(shut)
    assert not shut[0]["problems"] and not shut[1]["problems"] and shut[1]["head_on"] == "B1" and not shut[1]["either_way"]


def test_an_unmatched_hole_is_not_a_bolt():
    P = {"A1": box(-60, 60, -60, 60, 0, 7.6, ONE), "B1": box(-60, 60, -60, 60, 7.6, 15.2)}
    assert MC.bolt_holes(P["A1"]) == 1 and gates(P)[1]["hardware"]["bolts"] == 0


def _hexpocket(turns=True, low=7.6, rim=5.6, lid=None):
    """two flanges, the upper one 13.2 mm deep with an 11.5 mm hex pocket cut down to `low` - 2.6 mm over the seam"""
    P = plates()
    b = mf.Manifold.cube([120, 120, 5.0 + rim]).translate([-60, -60, 7.6]) - mf.Manifold.cylinder(60, 3.55, 3.55, 48).translate([0, 0, 0])
    b = b - (MG._hex(np.array([0, 0, 12.6]), np.array([0, 0, 1.0]), 11.5, 30, 0) if turns else mf.Manifold.cylinder(30, 6.9, 6.9, 48).translate([0, 0, 12.6]))
    o = b.to_mesh()
    P["B1"] = trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3], np.asarray(o.tri_verts))
    if lid is not None:
        P["X0"] = box(-60, 60, -60, 60, lid, lid + 8)
    return P


def test_captive_nut_is_measured_not_believed():
    rule = {"bolt_rules": [{"pair": "^A1/B1$", "head_on": "^A1", "head_washers": 2, "nut": "pocket"}]}
    msg, b = _problems(_hexpocket(), rule)
    assert msg == "" and b["nut"] == "pocket" and abs(b["nut_seat_mm"] - 5.0) < 0.05
    assert gates(_hexpocket(), rule)[1]["hardware"]["flat_washers"] == 2                  # none under the nut
    assert "turning" in _problems(_hexpocket(turns=False), rule)[0]                       # a round hole holds no nut
    assert "turning" in _problems(_hexpocket(rim=2.4), rule)[0]                           # 2.4 mm of hex is not enough
    assert "way into its pocket" in _problems(_hexpocket(lid=7.6 + 10.6 + 3), rule)[0]    # 3 mm over the rim: a 5.8 mm nut cannot get in
    far = [{**rule["bolt_rules"][0], "head_on": "^B1"}]
    assert _problems(_hexpocket(), {"bolt_rules": far})[0]                                # head on the pocket side: the nut would need a pocket in the other piece


def test_a_rule_may_give_its_own_bolt_length():
    rule = lambda n: {"bolt_rules": [{"pair": "^A1/B1$", "len_mm": n}]}
    assert "shorter than its stack" in _problems(plates(t=9.5), rule(31.75))[0] and _problems(plates(t=9.5), rule(38.1))[0] == ""


def test_hole_axis_comes_from_the_hole_when_the_seam_leans():
    P = plates(t=10)
    for k, sg in (("A1", 1), ("B1", -1)):                                     # the seam faces lean 5 degrees, the bolt stays upright
        m = mf.Manifold.cube([300, 300, 100]).translate([-150, -150, 0 if sg > 0 else -100]).rotate([5, 0, 0]).translate([0, 0, 10])
        b = mf.Manifold.cube([120, 120, 20]).translate([-60, -60, 0]) - mf.Manifold.cylinder(60, 3.55, 3.55, 48).translate([0, 0, -10]) - m
        o = b.to_mesh()
        P[k] = trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3], np.asarray(o.tri_verts))
    _, _, bolts = gates(P)
    assert len(bolts) == 1 and abs(bolts[0]["axis"][2]) > 0.9999


def test_bridge_section_is_measured_on_the_part():
    b, h, t = 50.8, 76.2, 3.05
    tube = box(-200, 200, -b / 2, b / 2, 10, 10 + h).difference(box(-201, 201, -b / 2 + t, b / 2 - t, 10 + t, 10 + h - t))
    I = (b * h ** 3 - (b - 2 * t) * (h - 2 * t) ** 3) / 12
    s = MG.beam_section(tube)
    assert abs(s["I_mm4"] / I - 1) < 1e-6 and abs(s["S_mm3"] / (I / (h / 2)) - 1) < 1e-6
    assert MG.beam_section(tube, at=500.0) is None


# ---------------------------------------------------------------- release
def _key(taper_deg):
    """a 40 wide, 100 high key between two blocks, pulled along -y towards the axis; taper widens it in the pull direction"""
    s = math.tan(math.radians(taper_deg)) * 20
    q = lambda P: trimesh.convex.convex_hull(np.array([[x, y, z] for x, y in P for z in (0, 100)], float))
    key = q([(-20 - s, 80), (20 + s, 80), (20, 100), (-20, 100)])
    return {"K2_key": key, "K1": q([(20 + s, 80), (70, 80), (70, 100), (20, 100)]), "K3": q([(-70, 80), (-20 - s, 80), (-20, 100), (-70, 100)])}


def _release(taper, job, ring=True, holes=2):
    P = _key(taper)
    f = Flags()
    z = np.arange(1, 100, 2.0) if ring else np.zeros(0)
    job = {"demold_order": ["K2", "K1", "K3"], **job}
    rows = MG.release_gate(set(P), MG.contacts(P), {n: np.array([0, -1.0, 0]) for n in P}, {"K2_key": 100.0, "K1": 0.0, "K3": 0.0}, z, 2.0, 20.0, 0.35, 1.5, job,
                           {n: holes for n in P}, 2.0, f)
    return rows, f


FEAT = {"^K": {"count": 2, "rated_n": 3000, "basis": "test pull", "through_holes": 2}}
TOOL = {"capacity_n": 9000, "basis": "screw"}


def test_ring_thrust_is_in_the_release_force_and_taper_removes_it():
    rows, f = _release(0, {"pull_features": FEAT, "puller": TOOL})
    k = rows["K2_key"]
    assert abs(k["side_friction_n"] / (2 * 0.35 * 1.5 * 20 * 100) - 1) < 0.03 and not f      # 2 mu sigma t h = 2100 N
    assert rows["K1"]["side_friction_n"] == 0                                                 # the ring is open once the key is out
    assert abs(_release(5, {"pull_features": FEAT, "puller": TOOL})[0]["K2_key"]["side_friction_n"] / (2 * 3000 * (0.35 * math.cos(math.radians(5)) - math.sin(math.radians(5)))) - 1) < 0.03
    assert _release(25, {"pull_features": FEAT, "puller": TOOL})[0]["K2_key"]["side_friction_n"] == 0       # past the friction angle it lets go
    assert _release(-5, {"pull_features": FEAT, "puller": TOOL})[0]["K2_key"]["side_friction_n"] > 2100      # the wrong way round it wedges
    assert _release(0, {"pull_features": FEAT, "puller": TOOL}, ring=False)[0]["K2_key"]["side_friction_n"] == 0


def test_release_gate_faults():
    kinds = lambda **j: {k: w for k, w, _ in _release(0, {"pull_features": FEAT, "puller": TOOL, **j})[1]}
    assert kinds() == {}
    assert "pull_feature" in kinds(pull_features={})
    assert kinds(pull_features={"^K": {**FEAT["^K"], "rated_n": 2000}}) == {"pull_feature": "K2"}          # 4000 N under 2 x 2200
    assert "pull_feature" in kinds(pull_features={"^K": {**FEAT["^K"], "basis": ""}})
    assert "pull_feature" in kinds(pull_features={"^K": {**FEAT["^K"], "through_holes": 3}})               # holes that are not in the STL
    assert kinds(puller=None) == {"puller": "core"}
    assert kinds(puller={"capacity_n": 4000, "basis": "screw"}) == {"puller": "core"}
    assert kinds(demold_order=["K2", "K1"]) == {"demold_order": "core"}


# ---------------------------------------------------------------- a demold without the casting
def test_demold_without_the_casting_fails(tmp_path):
    d = str(tmp_path / "m")
    cored(d)
    job = {"mold": d, "name": "t", "video": {"clips": [], "views": []}, "glb": True, "plan_res": 8.0,
           "parts": {"^BASE": {"role": "base"}, "^A": {"role": "shell"}, "^K": {"role": "core"}},
           "demold": [{"label": "sides", "parts": "^A", "move": "pull", "dist": 150}, {"label": "core", "parts": "^K", "move": "pull", "dist": 200}, {"label": "base", "parts": "^BASE", "move": "pull", "dist": 100}],
           "build": [{"label": "base", "parts": "^BASE", "move": "drop", "dist": 100}, {"label": "core", "parts": "^K", "move": "pull", "dist": 200}, {"label": "sides", "parts": "^A", "move": "pull", "dist": 150}]}
    run = lambda j, o: run_verb("cad", "assemble", VERBS["assemble"], j, str(tmp_path / o), echo=False)
    r = run(job, "a")
    assert r["status"] == "check_failed" and r["checks"]["collisions"]["pass"] and not r["checks"]["cast_is_an_obstacle"]["pass"]
    cast = box(-39.9, 39.9, -39.9, 39.9, 0.1, 90).difference(box(-20.1, 20.1, -20.1, 20.1, 10, 101)).difference(box(-5.1, 5.1, -5.1, 5.1, -1, 11))
    cast.export(str(tmp_path / "cast.stl"))
    r = run({**job, "cast": str(tmp_path / "cast.stl")}, "b")
    assert r["status"] == "ok" and r["checks"]["cast_is_an_obstacle"]["tests"] > 50, r["checks"]
    bad = {**job, "cast": str(tmp_path / "cast.stl"), "parts": {**job["parts"], "^K": {"role": "core", "pull": 0}}, "demold": job["demold"][:1] + [job["demold"][2], job["demold"][1]]}
    r = run(bad, "c")                                                          # the core dragged sideways through the pot wall: only the cast can catch it
    assert r["status"] == "check_failed" and any(c["hits"] == "CAST" for c in json.load(open(r["outputs"]["report"]))["clips"]["demold"]["collisions"])
    assert run({**job, "no_cast": "dry fit only, nothing is poured"}, "e")["status"] == "ok"


# ---------------------------------------------------------------- pour_fill
def test_planned_vent_must_be_a_hole_in_the_mold():
    solid = np.ones((20, 20, 20), bool)
    solid[5:20, 8:12, 8:12] = False                                            # cavity open at the top
    solid[6, 10, 0:9] = False                                                  # a vent channel out through the side at z 6
    cast = np.zeros_like(solid)
    cast[5:18, 8:12, 8:12] = True
    g = vx.Grid([0, 0, 0], [20, 20, 20], 1.0, pad=0)
    assert PF.vent_open([7.5, 10.5, 6.5], cast, solid, g)
    assert not PF.vent_open([12.5, 10.5, 10.5], cast, solid, g)                # on the far wall: solid
    assert not PF.vent_open([99, 0, 0], cast, solid, g)


# ---------------------------------------------------------------- load path of the preload, and posts on air
def _mold_on_bench(plug=False, leg=True):
    """a cap on a core on three 18 mm posts; the posts stand on a 6.35 mm plate that touches the board only on a 20 mm rim, unless plugged"""
    base = box(-100, 100, -100, 100, 9.5, 15.85)
    for x0, x1, y0, y1 in ((-100, 100, -100, -80), (-100, 100, 80, 100), (-100, -80, -80, 80), (80, 100, -80, 80)):
        base = base.union(box(x0, x1, y0, y1, 0, 9.6))
    for x, y in ((-40, 20), (40, 20), (0, -40)):
        base = base.union(box(x - 9, x + 9, y - 9, y + 9, 15.8, 35))
        if plug:
            base = base.union(box(x - 15, x + 15, y - 15, y + 15, 0, 9.6))
    return {"CAP_cap": box(-50, 50, -50, 50, 95, 110), "K1_core": box(-60, 60, -60, 60, 35, 95), "BASE_base": base, "HD4_board": box(-150, 150, -150, 150, -19, 0),
            "HD7_back": box(-150, 150, -19, 19, -160, -19)}


def _lp(names, **k):
    return {"load_path": {"source": "^CAP", "sink": "^HD7", "report": {"bodies": {n: {"sha": "x"} for n in names}, "failing": []}, **k}}


def test_load_path_is_found_from_the_touching_faces():
    P = _mold_on_bench()
    P["A1_shell"] = box(-100, -80, -100, 100, 15.85, 90)                     # stands on the base, carries nothing of the core
    assert MG.load_path(MG.contacts(P), "^CAP", "^HD7") == {"CAP_cap", "K1_core", "BASE_base", "HD4_board", "HD7_back"}


@pytest.mark.parametrize("fault, names, extra, kind", [
    ("sound", ["CAP", "K1", "BASE", "HD4", "HD7"], {}, None),
    ("the base is left out, as in rev e of 1 Jan", ["CAP", "K1", "HD4", "HD7"], {}, "fea_missing_part"),
    ("only the core was solved", ["K1"], {}, "fea_missing_part"),
    ("the stack fails its FEA", ["CAP", "K1", "BASE", "HD4", "HD7"], {"report": {"bodies": {n: {} for n in ["CAP", "K1", "BASE", "HD4", "HD7"]}, "failing": ["BASE tight: 51 of 10 MPa"]}}, "fea_stack"),
    ("no report", [], {"report": "nowhere.json"}, "fea_missing_part")])
def test_a_piece_in_the_load_path_must_be_in_the_fea(fault, names, extra, kind):
    P, f = _mold_on_bench(plug=True), Flags()
    MG.load_path_gate(_lp(names, **extra), P, MG.contacts(P), ["ROD"], f)
    assert f.kinds() == ({kind} if kind else set()), f
    if fault.startswith("the base"):
        assert [x[1] for x in f] == ["BASE"]


def test_fea_of_an_older_stl_does_not_count_and_rods_need_a_load_path():
    P, f = _mold_on_bench(plug=True), Flags()
    MG.load_path_gate(_lp(["CAP", "K1", "BASE", "HD4", "HD7"]), P, MG.contacts(P), ["ROD"], f, {"CAP": "x", "K1": "x", "BASE": "changed", "HD4": "x", "HD7": "x"})
    assert [(x[0], x[1]) for x in f] == [("fea_missing_part", "BASE")]
    f = Flags()
    MG.load_path_gate({}, P, MG.contacts(P), ["ROD"], f)
    assert f.kinds() == {"fea_missing_part"}


def test_posts_on_air_fail_and_the_same_posts_on_blocks_pass():
    all_in = ["CAP", "K1", "BASE", "HD4", "HD7"]
    f = Flags()
    rows = MG.air_gaps(_lp(all_in), *(lambda P: (P, MG.contacts(P)))(_mold_on_bench()), f, in_fea=all_in)
    assert [x[:2] for x in f] == [("air_gap", "BASE")] * 3, f               # three posts, three flags
    assert all(abs(r["air_mm"] - 9.5) < 0.3 for r in rows if r["on"] == "BASE")
    f = Flags()
    MG.air_gaps(_lp(all_in), *(lambda P: (P, MG.contacts(P)))(_mold_on_bench(plug=True)), f, in_fea=all_in)
    assert not f, f


def test_a_declared_span_counts_only_with_its_fea():
    P, say = _mold_on_bench(), {"spans": [{"part": "^BASE", "why": "a plate on a rim, on purpose"}]}
    for fea, bad in ((["CAP", "K1", "HD4", "HD7"], True), (["CAP", "K1", "BASE", "HD4", "HD7"], False)):
        f = Flags()
        rows = MG.air_gaps(_lp([], **say), P, MG.contacts(P), f, in_fea=fea)
        assert (f.kinds() == {"air_gap"}) == bad and len(rows) == 3


def test_a_bolt_over_a_hollow_fails():
    flange = lambda hollow: {"A1": box(0, 60, 0, 60, 0, 8, [(30, 30)]), "B1": (box(0, 60, 0, 60, 8, 16, [(30, 30)]).difference(box(15, 45, 15, 45, 7, 10)) if hollow else box(0, 60, 0, 60, 8, 16, [(30, 30)]))}
    for hollow in (False, True):
        P, f = flange(hollow), Flags()
        cons = MG.contacts(P)
        MG.air_gaps({}, P, cons, f, [{"pair": "A1/B1", "a": "A1", "b": "B1", "at": np.array([30.0, 30.0, 8.0]), "axis": np.array([0, 0, 1.0])}])
        assert f.kinds() == ({"air_gap"} if hollow else set())


# ---------------------------------------------------------------- the cap bolted to the shell
def _tied(tie_bolts=H4, seam_bolts=H4, up=800.0, down=-1000.0):
    """a core that is lifted, a cap on it, two shell rings below each other"""
    ring = lambda z0, z1, h: box(-60, 60, -60, 60, z0, z1, h)
    P = {"K1_core": box(-20, 20, -20, 20, -40, -0.1), "A1_low": ring(0, 8, seam_bolts), "D1_top": ring(8, 16, list(seam_bolts) + [(x * 0.6, y * 0.6) for x, y in tie_bolts]),
         "CAP_lid": box(-30, 30, -30, 30, 16, 24, [(x * 0.6, y * 0.6) for x, y in tie_bolts])}
    F = {"K1_core": np.array([0, 0, up]), "A1_low": np.array([0, 0, down])}
    return P, F, {k: np.zeros(3) for k in F}


def _tie_run(P, F, M):
    f = Flags()
    phys = {**MC.DEFAULTS, "tie": {"a": "^CAP", "b": "^D"}}
    rep, cons, bolts = MG.joint_gates({"bolt": LONG}, P, list(P), {"K1_core"}, F, M, phys, f)
    return f, rep, MG.tie_gate(F["K1_core"][2], phys, P, bolts, F, M, f)


def test_the_lift_of_the_core_goes_through_every_joint_below_the_cap():
    f, rep, t = _tie_run(*_tied())
    assert not f.kinds() & {"holddown_tie", "holddown_float", "joint_lift"}, f
    assert t["tie_bolts"] == 4 and t["net_down_n"] == 200
    worst = {r["z"]: r["worst_bolt_n"] for r in rep["joints"] if r["case"] == "all on the cap"}
    assert abs(worst[8.0] - 200) < 3 and abs(worst[16.0] - 200) < 3                  # 800 N of lift on four bolts at both levels
    assert "joint_lift" in _tie_run(*_tied(seam_bolts=H4[:2]))[0].kinds()           # a joint far from the cap that lacks bolts
    assert "holddown_tie" in _tie_run(*_tied(tie_bolts=[]))[0].kinds()              # a cap that only lies there
    assert "holddown_tie" in _tie_run(*_tied(up=990.0))[0].kinds()                  # 2 x 990 / 4 = 495 N a bolt, 450 allowed
    assert "holddown_float" in _tie_run(*_tied(down=-700.0))[0].kinds()             # more lift than weight: the whole mold goes up


def test_torque_holds_on_a_dry_thread_and_does_not_crush_on_a_slick_one():
    rows, bolts = [{"worst_bolt_n": 225.0}], [{"nut": "pocket"}]
    run = lambda nm: (lambda f: (MG.torque_gate({"bolt_torque": {"nm": nm, "k": [0.15, 0.25], "allow_mpa": 10.0}}, rows, bolts, MG.BOLT, f), f))(Flags())
    r, f = run(0.6)
    assert not f and r["clamp_n"] == [378, 630] and 9 < r["seat_mpa"]["bare nut"] < 10
    assert "crush" not in str(run(1.0)[1]) and run(1.0)[1].kinds() == {"bolt_torque"}   # 1,050 N on a bare nut
    assert run(0.3)[1].kinds() == {"bolt_torque"}                                       # 189 N on a dry thread: less than the pour pulls


def _shimmed(shim):
    P = {"KA_low": box(-40, 40, -30, 30, 0, 8, [(0, 0)]), "KB_top": box(-40, 40, -30, 30, 10, 18, [(0, 0)]), "SH-KA-KB_shim": shim}
    f = Flags()
    rep, cons, bolts = MG.joint_gates({"bolt": LONG, "shims": "^SH"}, P, ["KA_low", "KB_top"], set(), {}, {}, MC.DEFAULTS, f)
    return f, rep, bolts, MG.air_gaps({}, P, MG.contacts(P), f, bolts)


def test_a_bolt_through_an_open_seam_counts_when_a_shim_lies_in_it():
    slot = mf.Manifold.cube([40, 40, 2]).translate([-20, -20, 8]) - mf.Manifold.cylinder(20, 3.8, 3.8, 48).translate([0, 0, 0]) - mf.Manifold.cube([7.6, 40, 9]).translate([-3.8, 0, 5])
    o = slot.to_mesh()
    f, rep, bolts, air = _shimmed(trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3], np.asarray(o.tri_verts)))
    assert not f, f
    assert [b["pair"] for b in bolts] == ["KA/KB"] and rep["pairs"][0]["shims"] == ["SH-KA-KB"] and not air
    assert abs(bolts[0]["ways"][0][2]["grip_mm"] - 18.0) < 0.2


def test_a_shim_beside_its_bolt_or_outside_its_seam_is_flagged():
    f, _, bolts, _ = _shimmed(box(15, 38, -20, 20, 8, 10))
    assert bolts and "air_gap" in f.kinds()                                     # the flanges bend together at the bolt
    f, _, bolts, _ = _shimmed(box(45, 70, -20, 20, 8, 10))
    assert not bolts and "unfastened_pair" in f.kinds()                         # on the floor beside the mold


def test_a_bent_seam_that_splits_into_two_planes_gives_one_bolt_per_hole():
    """two faces 2.3 mm apart in height, one hole: the same bolt seen twice"""
    P = {"KA_low": box(-40, 40, -30, 30, 0, 8, [(0, 0)]), "KB_top": box(-40, 40, -30, 30, 10, 18, [(0, 0)])}
    c = [{**c, "shims": ["x"]} for c in MG.contacts(P, 4.0)]
    k = len(c[0]["P"]) // 2
    c[0]["P"][:k, 2] += 1.5
    assert len(MG.find_bolts(P, c, {**MG.BOLT, **LONG})) == 1
