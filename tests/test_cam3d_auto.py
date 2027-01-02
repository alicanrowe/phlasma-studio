"""cam3d_auto: directions, reach, cover, tools, repair and the claim "impossible", each with an input that has to go wrong. Small invented parts, simulation only."""
import json
import math
import os
import sys

os.environ.setdefault("NUMBA_NUM_THREADS", "1")
import numpy as np
import pytest
import trimesh
from shapely.geometry import Point, box

from phlasma.cad import cam3d_auto as A
from phlasma.cad.cam3d_core import Tool3

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
SAWN = {"margin_mm": 0.0, "top_mm": 0.5, "bottom_mm": 0.0}


def prism(*shapes):
    """stack of (polygon, z0, z1)"""
    m = []
    for s, a, b in shapes:
        e = trimesh.creation.extrude_polygon(s, b - a)
        e.apply_translation([0, 0, a])
        m.append(e)
    return trimesh.boolean.union(m, engine="manifold")


def pocket(r, depth=2.0):
    """12 x 10 x 5 block with a pocket 7 x 6 whose corners have radius r (0 = sharp)"""
    p = box(-3.5, -3, 3.5, 3)
    p = p.buffer(-r).buffer(r, quad_segs=24) if r else p
    f = box(-6, -5, 6, 5)
    return prism((f, -5, -depth), (f.difference(p), -depth, 0))


def turned(m, deg, ax):
    m = m.copy()
    m.apply_transform(trimesh.transformations.rotation_matrix(math.radians(deg), ax))
    return m


def save(m, tmp, name="p.stl"):
    m.export(tmp / name)
    return str(tmp / name)


def test_euler_gives_the_rotation_back():
    g = np.random.default_rng(0)
    for _ in range(50):
        R = trimesh.transformations.random_rotation_matrix(g.random(3))[:3, :3]
        T = np.eye(3)
        for ax, d in A.euler_xyz(R):
            T = trimesh.transformations.rotation_matrix(math.radians(d), {"x": [1, 0, 0], "y": [0, 1, 0], "z": [0, 0, 1]}[ax])[:3, :3] @ T
        assert np.abs(T - R).max() < 1e-9


def test_own_frame_squares_a_turned_block():
    m = turned(turned(pocket(1.5), 31, [0, 1, 0]), 17, [1, 0, 0])
    T = np.eye(4)
    T[:3, :3] = A.own_frame(m)
    assert sorted(m.extents.round(2)) != [5, 10, 12]
    m.apply_transform(T)
    assert np.allclose(sorted(m.extents), [5, 10, 12], atol=1e-3)


def test_own_frame_keeps_the_top_on_top():
    """the bigger flat face is underneath: its normal is the heaviest, and the part must not be turned over for that"""
    assert np.allclose(A.own_frame(pocket(1.5)), np.eye(3))
    assert np.allclose(A.own_frame(turned(pocket(1.5), 20, [1, 0, 0]))[2] @ turned(pocket(1.5), 20, [1, 0, 0]).face_normals.T, pocket(1.5).face_normals[:, 2], atol=1e-3)


def test_order_opens_the_second_side_last():
    """+z and -z together cut the part loose from its blank: whatever the cover picked first, the side setup goes in between or before"""
    views = [A.View(pocket(1.5), u) for u in ([0, 0, 1], [0, 0, -1], [1, 0, 0])]
    C = {"views": views, "pick": [0, 1, 2], "reach": np.array([[1] * 9, [1] * 5 + [0] * 4, [1] + [0] * 8], bool)}
    st = {"margin_mm": 1.0, "top_mm": 0.5, "bottom_mm": 0.5}
    used = set()
    for _ in range(4):
        k = A.order(pocket(1.5), C, st, used)[0]
        assert {k[0], k[1]} != {0, 1}, k
        used.add(tuple(k))
    for _ in range(2):
        k = A.order(pocket(1.5), C, st, used)[0]
        assert {k[0], k[1]} == {0, 1}
        used.add(tuple(k))
    assert A.order(pocket(1.5), C, st, used) is None


def test_exact_reach_finds_what_the_pattern_search_cannot():
    """a slot 1.000 wide takes a 0.998 cutter and no 1.01 one (a radius 1 um over is still open to it, hence yes); asked with a normal that points the wrong way the quick search has no start, the exact one needs none"""
    f = box(-6, -5, 6, 5)
    slot = turned(prism((f, -5, -2), (f.difference(box(-3, -0.5, 3, 0.5)), -2, 0)), 33, [0, 0, 1])
    v, q = A.View(slot, [0, 0, 1]), np.array([0.3, 0.2, -1.9])
    assert A._exact(v, q, Tool3(0, 0.998, 2, "flat"), False) and not A._exact(v, q, Tool3(0, 1.01, 2, "flat"), False)
    assert A._fit(v, q, np.array([1.0, 0, 0]), [{"name": "a", "kind": "flat", "d": 0.998, "flute_len": 5, "holder": []}]) == 0


def test_axis_of_a_slanted_hole_is_found():
    u = np.array([math.sin(0.5), 0, math.cos(0.5)])
    c = trimesh.creation.cylinder(radius=2, height=30, sections=64)
    c.apply_transform(trimesh.transformations.rotation_matrix(0.5, [0, 1, 0]))
    m = trimesh.boolean.difference([trimesh.creation.box((20, 16, 8)), c], engine="manifold")
    assert abs(A.round_axes(m)[0][0] @ u) > 1 - 1e-6
    assert max(A.directions(m) @ u) > 1 - 1e-6
    assert not A.round_axes(trimesh.creation.box((20, 16, 8)))      # no round wall, no axis


def test_reach_of_a_corner_is_the_closed_form():
    """a flat of radius r leaves a point `L` off both walls of a right angle when (r - L) sqrt 2 > r"""
    m, L = pocket(0), 0.05
    v = A.View(m, [0, 0, 1])
    rmax = L * math.sqrt(2) / (math.sqrt(2) - 1)
    q, n = np.array([[3.5 - L, 3 - L, -2 + L]]), np.array([[-1, -1, 1]]) / math.sqrt(3)
    for r, want in ((0.9 * rmax, True), (1.1 * rmax, False)):
        assert (v.over(q, n, Tool3(0, 2 * r, 2, "flat"), bodies=False)[0] <= 1e-3) == want
    assert abs(A._largest(v, q[0], n[0], "flat", 4.0) - 2 * rmax) < 0.05 * rmax


def test_shank_and_holder_count():
    v = A.View(pocket(1.5, depth=4.0), [0, 0, 1])
    q, n = np.array([[3.45, 0, -3.9]]), np.array([[-1.0, 0, 0]])
    assert v.over(q, n, Tool3(0, 2, 2, "flat", flute_len=5))[0] <= 1e-3
    assert v.over(q, n, Tool3(0, 2, 2, "flat", flute_len=2), gap=A.GAP)[0] > 0.5                        # shank as wide as the cutter rubs on the wall
    assert v.over(q, n, Tool3(0, 2, 2, "flat", flute_len=5, holder=[[3.0, 20, 12]]))[0] > 0.5


def test_cover_takes_one_side_two_sides_and_gives_up_on_a_cavity():
    def setups(m, stock):
        S = A.samples(m, 0.05)
        return A.cover(m, A.default_crib(), S, A.free_samples(m, S, 0.05, *[stock[k] for k in ("margin_mm", "top_mm", "bottom_mm")]), sawn=not stock["margin_mm"])
    C = setups(pocket(1.5), SAWN)
    assert [C["views"][k].up.tolist() for k in C["pick"]] == [[0, 0, 1]] and not C["hidden"].any()
    C = setups(pocket(1.5), {"margin_mm": 1.0, "top_mm": 0.5, "bottom_mm": 0.5})
    assert sorted(C["views"][k].up[2] for k in C["pick"]) == [-1, 1]
    hollow = trimesh.boolean.difference([trimesh.creation.box((12, 12, 12)), trimesh.creation.box((4, 4, 4))], engine="manifold")
    assert setups(hollow, SAWN)["hidden"].sum() > 20


def test_hole_gets_its_drill_and_a_counterbore_does_not():
    f = box(-8, -7, 8, 7)
    hole, cb = Point(-4, 0).buffer(1.7, 64), Point(4, 0).buffer(3, 64)
    m = prism((f.difference(hole).difference(Point(4, 0).buffer(1.5, 64)), -6, -2), (f.difference(hole).difference(cb), -2, 0))
    v = A.View(m, [0, 0, 1])
    H = A.setup_holes(m, v)
    drills = [t for t in A.default_crib() if t["kind"] == "drill"]
    got = {round(h["d"], 1): (A.match_drill(h, drills, H) or {}).get("d") for h in H}
    assert got == {3.0: 3.0, 3.4: 3.4, 6.0: None}


def test_a_long_bar_is_shared_between_its_ends_and_gets_a_cutter_that_is_long_enough(tmp_path):
    """round bar 20 x 140: either end could be cut nearly all the way down with a 16 mm cutter; 0.45 of the width alone would stop at 8 mm, which is too short for a half"""
    P = A.make_plan(save(trimesh.creation.cylinder(radius=10, height=140, sections=32), tmp_path), crib=[t for t in A.default_crib() if t["kind"] == "flat" and t["d"] >= 6])
    deep = [-s["floor_mm"] for s in P.setups]
    assert [abs(s["up"][2]) for s in P.setups] == [1, 1] and 69.5 < min(deep) and max(deep) < 72, deep
    assert max(P.by_name[n]["holder"][0][0] for n in P.ids) > max(deep)


@pytest.fixture(scope="module")
def sharp(tmp_path_factory):
    t = tmp_path_factory.mktemp("sharp")
    return A.solve(save(pocket(0, 0.7), t), str(t / "out"), crib=[t for t in A.default_crib() if 2 <= t["d"] <= 6], stock=SAWN, rounds=1, trial=True)            # cut all the same, so that the judge has its say


def test_round_pocket_passes(tmp_path):
    r = A.solve(save(pocket(1.5), tmp_path), str(tmp_path / "out"), stock=SAWN)
    assert r["result"] == "pass" and r["report"]["pass"] and len(r["job"]["setups"]) == 1, A.explain(r)
    assert "passes" in A.explain(r)[0]


def test_sharp_pocket_is_impossible_and_says_why(sharp):
    """with the 0.5 mm cutters of the default crib four tilted setups do get such corners to 0.05 mm; from 2 mm up nothing does"""
    assert sharp["result"] == "impossible" and not sharp["report"]["pass"]
    no = [c for c in sharp["causes"] if not c["possible"]]
    assert no and {c["cause"] for c in no} == {"sharp_internal_corner"}
    for c in no:
        assert abs(abs(c["at"][0]) - 3.5) < 0.6 and abs(abs(c["at"][1]) - 3) < 0.6 and c["needs_d_mm"] < 1.0
    assert any("smallest in the crib is 2 mm" in line for line in A.explain(sharp))


def test_a_poor_crib_is_named_and_a_better_one_passes(tmp_path):
    """corner radius 0.8: a crib from 3 mm up cannot, the default crib can"""
    path = save(pocket(0.8, 0.7), tmp_path)
    r = A.solve(path, str(tmp_path / "a"), crib=[t for t in A.default_crib() if t["d"] >= 3], stock=SAWN)
    no = [c for c in r["causes"] if not c["possible"]]
    assert r["result"] == "impossible" and no and all(1.5 < c["needs_d_mm"] < 2.9 and c["smallest_in_crib_mm"] == 3 for c in no), A.explain(r)
    assert A.solve(path, str(tmp_path / "b"), stock=SAWN)["result"] == "pass"


def test_repair_adds_what_was_taken_away(tmp_path):
    """the plan for a 0.8 mm corner with its small cutters thrown out: the loop must bring one back"""
    P = A.make_plan(save(pocket(0.8, 0.7), tmp_path), stock=SAWN)
    big = next(t for t in P.crib if t["name"] == "flat 4")
    P.ids.clear()
    P.setups[0]["ops"] = [{"op": "rough", "tool": P.id(big), "stepdown": 1.0, "stepup": 1.0, "leave": 0.2}, {"op": "finish", "tool": P.id(big), "scallop": 0.02}]
    r = A.solve(P, str(tmp_path / "out"))
    assert r["rounds"][0]["islands"] >= 4 and r["rounds"][0]["fixable"] >= 4
    assert r["result"] == "pass" and len(r["tools"]) > 1, A.explain(r)
    P.ids = {"flat 4": 1}
    P.setups[0]["ops"] = [{"op": "rough", "tool": 1, "stepdown": 1.0, "stepup": 1.0, "leave": 0.2}, {"op": "finish", "tool": 1, "scallop": 0.02}]
    assert A.solve(P, str(tmp_path / "out2"), rounds=0)["result"] == "fail"                            # no repairs allowed: a fail, not "impossible"


def test_a_cavity_is_impossible_without_a_trial(tmp_path):
    hollow = trimesh.boolean.difference([trimesh.creation.box((12, 12, 12)), trimesh.creation.box((6, 6, 6))], engine="manifold")
    r = A.solve(save(hollow, tmp_path), str(tmp_path / "out"), stock=SAWN)
    assert r["result"] == "impossible" and r["report"] is None and not any(c["possible"] for c in r["causes"])
    assert all(max(map(abs, np.array(c["at"]) + [0, 0, 6])) < 3 for c in r["causes"]) and "no straight line" in A.explain(r)[1]
    P = A.make_plan(save(pocket(1.5), tmp_path), stock=SAWN)
    assert A.proofs(P) == []
    P.cover["hidden"][:] = True                                      # the cover's word is not enough: every place is tested again, exactly, and here all can be reached
    assert A.proofs(P) == []


def test_second_opinion_can_say_no(sharp):
    import fuzz_cam3d as Z
    m, at = sharp["plan"].mesh, [3.5 - 0.0575, 3 - 0.0575, -0.5]
    assert Z.second_opinion(m, at, 2.0, 2.0)[0] == "confirmed"
    assert Z.second_opinion(m, [0.0, 0.0, -0.6], 2.0, 2.0)[0] == "refuted"                             # open floor: calling this impossible would be caught
    assert Z.second_opinion(m, at, 0.1, 0.1)[0] == "refuted"
    for c in sharp["causes"]:
        if not c["possible"]:
            assert Z.second_opinion(m, c["spot"], 2.0, 2.0)[0] != "refuted"


# ---------------------------------------------------------------- verb

def test_verb_writes_code_plan_and_report_and_an_impossible_part_is_not_ok(tmp_path):
    from phlasma.cad import cam3d as M, verbs
    from phlasma.core.jobs import BadJob
    log = lambda *a, **k: None  # noqa: E731
    run = lambda m, o, **k: verbs.VERBS["cam3d_auto"]({"_dir": str(tmp_path), "mesh": m, "controller": "grbl", "stock": SAWN, **k}, str(tmp_path / o), log)  # noqa: E731
    save(pocket(1.5, 0.7), tmp_path, "good.stl")
    r = run("good.stl", "a")
    assert all(c["pass"] for c in r["checks"].values()) and r["metrics"]["result"] == "pass", r["checks"]
    assert os.path.getsize(r["outputs"]["setup1_code_1"]) > 200
    plan = json.load(open(r["outputs"]["job"]))
    again = M.cam3d({**plan, "_dir": str(tmp_path / "a")}, str(tmp_path / "again"), log)               # the plan is a cam3d job that stands on its own
    assert all(c["pass"] for c in again["checks"].values())
    assert open(again["outputs"]["setup1_code_1"]).read() == open(r["outputs"]["setup1_code_1"]).read()
    save(trimesh.boolean.difference([trimesh.creation.box((12, 12, 12)), trimesh.creation.box((6, 6, 6))], engine="manifold"), tmp_path, "hollow.stl")
    r = run("hollow.stl", "b", crib=[{"d": 3.0, "kind": "flat", "flutes": 2, "vc_m_min": 100.0, "fz_mm": 0.02, "max_rpm": 20000, "flute_len": 9.0}])
    c, rep = r["checks"], json.load(open(r["outputs"]["auto_report"]))
    assert not c["result"]["pass"] and not c["every_feature_has_a_cutter"]["pass"] and rep["result"] == "impossible" and rep["impossible"] and not rep["program_tried"]
    for job in ({"mesh": "good.stl", "ops": []}, {}, {"mesh": "good.stl", "controller": "x"}, {"mesh": "none.stl"}, {"mesh": "good.stl", "crib": [{"d": 1.0, "kind": "ball"}]}):
        with pytest.raises(BadJob):
            verbs.VERBS["cam3d_auto"]({"_dir": str(tmp_path), **job}, str(tmp_path / "c"), log)


def test_a_square_pocket_is_refused_before_any_program_is_tried(tmp_path):
    """a sharp upright inside corner settles it in seconds; a pocket with room for a cutter, and a step a flat end mill makes, do not"""
    import trimesh
    from phlasma.cad import cam3d_auto as A
    b = trimesh.creation.box
    at = lambda m, *v: m.apply_translation(v)  # noqa: E731
    square = trimesh.boolean.difference([b((40, 30, 12)), at(b((20, 12, 8)), 0, 0, 6)], engine="manifold")
    step = trimesh.boolean.difference([b((40, 30, 12)), at(b((20, 40, 8)), 15, 0, 6)], engine="manifold")
    for m, n in ((square, 4), (step, 0)):
        f = str(tmp_path / "p.stl")
        m.export(f)
        c = A.corner_proofs(A.make_plan(f))
        assert len(c) == n and all(x["cause"] == "sharp_internal_corner" and abs(abs(x["at"][0]) - 10) < 0.1 and abs(abs(x["at"][1]) - 6) < 0.1 for x in c)
    square.export(f)
    r = A.solve(f, str(tmp_path / "o"))
    assert r["result"] == "impossible" and r["report"] is None


def test_flat_cutters_go_round_the_walls_where_a_ball_left_strips(tmp_path):
    """a thin plate with a window and a countersink: the ball that the countersink asks for left strips on every wall, and four repairs did not get them all"""
    from build123d import Box, BuildPart, CounterSinkHole, Locations, Mode, export_step, fillet, Axis
    with BuildPart() as b:
        Box(30, 24, 1.6)
        with Locations((5, 0, 0)):
            Box(12, 12, 4, mode=Mode.SUBTRACT)
        fillet(b.edges().filter_by(Axis.Z).filter_by(lambda e: abs(e.center().Y) < 7), 1.6)
        with Locations((-8, 0, 0.8)):
            CounterSinkHole(2.25, 4.0, counter_sink_angle=82)
    export_step(b.part, str(tmp_path / "p.step"))
    from phlasma.cad.howto import crib_for
    r = A.solve(str(tmp_path / "p.step"), str(tmp_path), crib=crib_for("brass")[0] if crib_for("brass") else None)
    assert r["result"] == "pass" and len(r["rounds"]) <= 3
    print(r["rounds"], [[(o["op"], o["tool"]) for o in s["ops"]] for s in r["job"]["setups"]])


@pytest.mark.parametrize("inside_round", [0, 2])
def test_raw_block_past_the_end_is_cut_off_last(tmp_path, inside_round):
    """a little handle: holes into its feet ask for the side, its rounded far corners for the top. What stood below the part outside its outline was nobody's.
    With a round where the wall runs into the floor, flat cutters left a 0.09 mm ridge beside it, however often they came back: a ball has to go there"""
    from build123d import Axis, Box, BuildPart, Cylinder, Locations, Mode, export_step, fillet
    with BuildPart() as b:
        Box(14, 30, 7)
        with Locations((-3, 0, 0)):
            Box(9, 20, 7, mode=Mode.SUBTRACT)
        up = b.edges().filter_by(Axis.Z)
        fillet(up.filter_by(lambda e: e.center().X > 6.9), 3)
        if inside_round:
            fillet(up.filter_by(lambda e: 1 < e.center().X < 2), inside_round)
        with Locations(*[(-5, y, 0) for y in (-12.5, 12.5)]):
            Cylinder(1.0, 4.1, rotation=(0, 90, 0), mode=Mode.SUBTRACT)
    export_step(b.part, str(tmp_path / "p.step"))
    r = A.solve(str(tmp_path / "p.step"), str(tmp_path))
    print(r["rounds"], [(s["up"], s["floor_mm"]) for s in r["job"]["setups"]])
    assert r["result"] == "pass", A.explain(r)


def test_repairs_of_an_upright_wall_take_a_flat_cutter_a_few_levels():
    assert A._deep({"d": 6.0, "flute_len": 20.0}) == 6.0 and A._deep({"d": 2.0, "flute_len": 1.5}) == 1.2
