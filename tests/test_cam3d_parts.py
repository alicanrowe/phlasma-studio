"""cam3d on real parts: STEP in, drilling with the drill's point judged, flat floors and walls, corners a cutter cannot make, a part cut from two sides, and the
deviation picture (simulation only, nothing run on a machine). Every check comes with an input that must fail it."""
import copy
import glob
import json
import math
import os

import numpy as np
import pytest

pytest.importorskip("numba")
pytest.importorskip("trimesh")
b3 = pytest.importorskip("build123d")
from phlasma.cad import cam3d as M, cam3d_parts as Q, cam_finish as F, cam_sim3d as J  # noqa: E402
from phlasma.cad.cam3d_core import Tool3  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
JOBS = os.path.join(HERE, "..", "examples", "cad", "cam3d")
LOG = lambda *a, **k: None  # noqa: E731
CUT = {"flutes": 3, "vc_m_min": 200.0, "fz_mm": 0.03, "max_rpm": 18000}
MILL = {"id": 1, "d": 6.0, "kind": "flat", "flute_len": 16.0, **CUT}
FINE = {"id": 2, "d": 3.0, "kind": "flat", "flute_len": 12.0, **CUT}
DRILL = {"id": 3, "d": 4.0, "kind": "drill", "point_deg": 118.0, "flutes": 2, "vc_m_min": 60.0, "fn_mm": 0.08, "flute_len": 30.0}
POINT = 2.0 / math.tan(math.radians(59))


def _hole(r, z0, z1, x=0.0, y=0.0):
    return b3.Pos(x, y, 0.5 * (z0 + z1)) * b3.Cylinder(r, z1 - z0)


def _save(path, solid):
    b3.export_step(solid, str(path))
    return str(path)


def _run(tmp_path, job):
    r = M.cam3d({"controller": "linuxcnc", **job}, str(tmp_path / "out"), LOG)
    return r, json.load(open(r["outputs"]["report"]))


def _failed(r):
    return sorted(k for k, c in r["checks"].items() if not c["pass"])


# ---------------------------------------------------------------- input and holes

def test_step_facets_keep_the_stated_tolerance(tmp_path):
    p = _save(tmp_path / "c.step", b3.Cylinder(10, 5))
    for tol in (0.05, 0.005):
        m = Q.load_step(p, tol, ang=1.0)
        e = m.triangles[np.abs(m.face_normals[:, 2]) < 0.01][:, [0, 1, 2, 0], :2]
        sag = 10 - np.hypot(*(0.5 * (e[:, 1:] + e[:, :-1])).reshape(-1, 2).T).min()
        assert m.is_watertight and sag <= tol and m.metadata["step_measured_mm"] <= tol
    raw = b3.import_step(p).tessellate(0.05, 1.0)                                     # what the mesher gives when asked for 0.05 directly: 0.2
    v, t = np.array([tuple(q) for q in raw[0]]), np.array(raw[1])
    c = v[t].mean(1)
    k = np.abs(c[:, 2]) < 2.4
    assert Q._off_surface(c[k], b3.import_step(p).faces()) > 0.05


def test_wide_cylinder_is_meshed_finer_by_angle(tmp_path, monkeypatch):
    """radius 81.5: the mesher stays at r (1 - cos(0.025)) = 0.025 mm whatever chord tolerance it is given; only a smaller angle helps"""
    p = _save(tmp_path / "w.step", b3.Cylinder(81.5, 8))
    for tol in (0.02, 0.005):
        m = Q.load_step(p, tol)
        mid = m.triangles_center[np.abs(m.face_normals[:, 2]) < 0.01]
        e = m.triangles[np.abs(m.face_normals[:, 2]) < 0.01][:, [0, 1, 2, 0], :2]
        sag = 81.5 - min(np.hypot(*(0.5 * (e[:, 1:] + e[:, :-1])).reshape(-1, 2).T).min(), np.hypot(mid[:, 0], mid[:, 1]).min())
        assert m.is_watertight and sag <= tol and m.metadata["step_measured_mm"] == pytest.approx(sag, abs=2e-4)
    with pytest.raises(M.BadJob, match="over step_tol_mm"):
        monkeypatch.setattr(Q, "_off_surface", lambda *a: 0.021)                        # never good enough: refused, not taken as it is
        Q.load_step(p, 0.019)


def test_holes_are_found_and_bosses_slots_and_cross_holes_are_not(tmp_path):
    s = b3.Box(50, 30, 8) - _hole(2, -5, 5, -15) - _hole(3.5, 1, 5, -15) - _hole(2.5, -1, 5, 0) - _hole(3, -5, -2, 15) + _hole(4, 3, 7, 15)
    s = s - b3.Pos(0, 11, 0) * b3.extrude(b3.SlotOverall(12, 4), 10, both=True) - b3.Pos(-22, 0, 0) * b3.Rot(90, 0, 0) * b3.Cylinder(1, 40)
    h = Q.find_holes(Q.load_step(_save(tmp_path / "h.step", s), 0.005))
    got = [(q["d"], q["x"], q["through"], q["open_above"]) for q in h]
    assert got == [(4.0, -15.0, True, True), (5.0, 0.0, False, True), (6.0, 15.0, False, False), (7.0, -15.0, True, True)]
    assert h[1]["z_axis"] == -1.0


# ---------------------------------------------------------------- drilling

@pytest.fixture(scope="module")
def drilled(tmp_path_factory):
    d = tmp_path_factory.mktemp("drill")
    s = b3.Box(20, 12, 6) - _hole(2, -4, 4, -5) - _hole(2, -1, 4, 5)
    cone = b3.Pos(5, 0, -1 - POINT / 2) * b3.Rot(180, 0, 0) * b3.Cone(2, 0, POINT)
    return _save(d / "flat.step", s), _save(d / "cone.step", s - cone)


def _drill_job(mesh, **op):
    return {"mesh": mesh, "stock": {"top_mm": 0.0}, "tools": [DRILL], "ops": [{"op": "drill", "tool": 3, "peck": 2.0, **op}], "sim": {"px_mm": 0.1}}


def test_drill_point_is_in_the_judged_stock(tmp_path, drilled):
    flat, cone = drilled
    r, rep = _run(tmp_path, _drill_job(cone))
    assert r["checks"]["gouge"]["pass"] and _failed(r) == [], _failed(r)
    assert rep["judge"]["deviation"]["worst_above_mm"] < 0.02 and rep["ops"][0]["holes"] == 2
    r, rep = _run(tmp_path, _drill_job(flat))                                         # flat bottom: the cone stays, highest at the rim
    assert _failed(r) == ["inside_corners", "leftover_reachable"]                    # the rim of the floor is a sharp inside edge: both tests see the same metal
    left = rep["judge"]["leftover"]
    assert abs(left["max_height_diff_mm"] - POINT) < 0.1 / math.tan(math.radians(59)) + 0.01
    assert abs(math.hypot(left["at"][0] - 5, left["at"][1]) - 2) < 2 and left["islands"] == 1


@pytest.mark.parametrize("dz,bad", [(0.0, []), (0.5 * POINT, ["leftover_reachable"]), (-0.3, ["gouge"])])
def test_drill_depth_errors_fail(tmp_path, drilled, dz, bad):
    """blind hole with the right cone: tip half a point short leaves stock, tip 0.3 too deep gouges. The through hole: short by half a point leaves a ring that
    a flat drill model would not see"""
    tip = -4 - POINT
    job = _drill_job(drilled[1], holes=[[5, 0]], z=tip + dz)
    job["ops"].append({"op": "drill", "tool": 3, "holes": [[-5, 0]], "z": -6 - POINT - 0.2})
    got = _failed(_run(tmp_path, job)[0])
    assert set(bad) <= set(got) and set(got) - set(bad) <= ({"leftover_unreachable", "inside_corners"} if bad else set())


def test_through_hole_drilled_only_to_the_tip_fails(tmp_path, drilled):
    job = _drill_job(drilled[1], holes=[[5, 0]])
    job["ops"].append({"op": "drill", "tool": 3, "holes": [[-5, 0]], "z": -6.0})
    assert _failed(_run(tmp_path, job)[0]) == ["leftover_reachable"]


@pytest.mark.parametrize("op,msg", [({"holes": [[0, 5]]}, "no open vertical hole at"), ({"match_mm": 0.01, "tool": 4}, "no open vertical hole of diameter"),
                                    ({"deep": 1}, "does not take"), ({"tool": 1}, "with tool 1")])
def test_bad_drilling_is_refused(tmp_path, drilled, op, msg):
    job = _drill_job(drilled[0], **op)
    job["tools"] = [DRILL, {**DRILL, "id": 4, "d": 4.2}, MILL]
    with pytest.raises(BadJob, match=msg):
        M.plan(job)
    with pytest.raises(BadJob, match="point_deg"):
        M.plan({**job, "tools": [{k: v for k, v in DRILL.items() if k != "point_deg"}]})


# ---------------------------------------------------------------- floors, walls, corners

def _pocket(path, rc):
    k = b3.Box(20, 16, 6)
    k = b3.fillet(k.edges().filter_by(b3.Axis.Z), rc)
    return _save(path, b3.Box(30, 26, 8) - b3.Pos(0, 0, 3) * k - _hole(4, -5, 5))      # floor at -4, a step down to a hole of 8


def _pocket_job(mesh):
    return {"mesh": mesh, "stock": {"margin_mm": 1.0, "top_mm": 0.3}, "tools": [MILL], "sim": {"px_mm": 0.1},
            "ops": [{"op": "rough", "tool": 1, "stepdown": 3.0, "stepup": 1.0, "leave": 0.2}, {"op": "finish", "tool": 1, "scallop": 0.02}]}


def test_flat_cutter_finishes_floors_and_walls(tmp_path):
    r, rep = _run(tmp_path, _pocket_job(_pocket(tmp_path / "p.step", 3.2)))
    assert _failed(r) == [], (_failed(r), rep["judge"]["leftover"])
    fin = rep["ops"][1]
    assert fin["raster"]["step_max"] <= 0.9 * 6.0 + 1e-6                              # was 1.9 d: strips of floor were never touched
    assert any(abs(z + 4.0) < 1e-3 for z in fin["waterline"]["level_z"])              # was missing: the wall kept its last bit above the floor
    d = rep["judge"]["deviation"]
    assert d["worst_below_mm"] < 0.02 and 0 <= d["worst_above_mm"] < 0.05 and rep["step_tol_mm"] == 0.005


def test_corner_smaller_than_the_cutter_fails_and_is_listed(tmp_path):
    r, rep = _run(tmp_path, _pocket_job(_pocket(tmp_path / "p.step", 1.5)))
    assert "leftover_unreachable" in _failed(r) and r["checks"]["gouge"]["pass"]
    u = rep["judge"]["unreachable_corners"]
    assert u["islands"] == 4
    for c in u["corners"]:
        assert abs(abs(c["at"][0]) - 10) < 1 and abs(abs(c["at"][1]) - 8) < 1 and c["smallest_cutter_in_job_mm"] == 3.0
        assert abs(c["largest_cutter_radius_mm"] - 1.5) <= 0.15 and "narrower" in c["why"] and c["z_part"] == -4.0
        assert abs(c["left_mm"] - (math.sqrt(2) - 1) * 1.5) < 0.12                    # 3 mm cutter in a 1.5 mm corner: (sqrt 2 - 1)(3 - 1.5)


# ---------------------------------------------------------------- judge's target and deviation

def test_walls_tilted_down_by_rounding_are_part_of_the_target():
    """a wall x = 0 (part at x < 0) leaning 1e-4 under itself, stock 0.03 beside it: the distance is 0.03, in closed form, not the way up to the top edge"""
    a = 1e-4
    v = np.array([[-5, -5, 0], [0, -5, 0], [0, 5, 0], [-5, 5, 0], [-a * 4, -5, -4], [-a * 4, 5, -4], [5, -5, -4], [5, 5, -4]], float)
    tri = v[np.array([[0, 1, 2], [0, 2, 3], [1, 4, 5], [1, 5, 2], [4, 6, 7], [4, 7, 5]])]
    grid = J.box_stock((-5, -5, -4, 5, 5, 0), 0.1)
    p = np.array([[0.03, 0.0, -2.0]])
    want = (0.03 + 2 * a) / math.hypot(1, a)
    assert abs(J._Near(Q.target_of(tri, grid, -4.0), grid)(p, [3.0])[0][0] - want) < 1e-9
    assert J._Near(J.as_target(tri, grid, -4.0), grid)(p, [3.0])[0][0] > 1.9          # what cam_sim3d alone says: facets were dropped
    tri[2:4, :, 0] *= 100                                                             # 1e-2: a real undercut is not taken in
    assert len(Q.target_of(tri, grid, -4.0).tri) == len(J.as_target(tri, grid, -4.0).tri)


def _png(path):
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


def test_deviation_inside_tolerance_is_measured_and_visible(tmp_path):
    g = np.array([[-4, -4, 0], [4, -4, 0], [4, 4, 0], [-4, 4, 0]], float)
    tri = g[np.array([[0, 1, 2], [0, 2, 3]])]
    stock = J.box_stock((-4, -4, -2, 4, 4, 0), 0.1)
    t = Tool3(1, 2.0, 2, "flat", flute_len=10)
    mv = [{"type": "line", "start": (-9, 0, 5), "end": (-9, 1, 5), "feed": 100.0, "tool": 1}]
    sim = J.simulate3(mv, {1: t}, stock, bottom=-2, target=Q.target_of(tri, stock, -2.0))
    pics = []
    for lo, hi in ((0, 0), (-0.011, 0.03)):
        sim.hf.z[:, :40], sim.hf.z[:, 40:] = lo, hi
        v = J.verdict(sim)
        d = Q.add_deviation(sim, v)
        assert v["checks"]["gouge"] and v["checks"]["leftover_reachable"]
        assert abs(d["worst_below_mm"] + lo) < 1e-9 and abs(d["worst_above_mm"] - hi) < 1e-9
        pics.append(_png(J.deviation_png(v, str(tmp_path / "a.png"))))
    w = pics[1].shape[1]
    left, right = pics[1][:, : w // 2 - 8], pics[1][:, w // 2 + 8:]
    assert pics[0].max() == 0
    assert (left[..., 2] > left[..., 1]).all() and (right[..., 1] > right[..., 2]).all() and left.max() > 60 and right.max() > 60      # violet | green
    sc = J.deviation_scale(v)
    assert sc["below_in_tolerance"]["full_at_mm"] == 0.02 and sc["above_in_tolerance"]["full_at_mm"] == 0.05


# ---------------------------------------------------------------- two sides

def _plate(path, side_hole=False):
    s = b3.Box(20, 16, 6) - _hole(2, -4, 4, -5, 2) - _hole(3.5, -4, -1, -5, 2) - b3.Pos(5, 0, 2.5) * _hole(3, -1.5, 1.5)
    return _save(path, s - b3.Pos(0, -4, 0.5) * b3.Rot(0, 90, 0) * b3.Cylinder(0.8, 40) if side_hole else s)


def _plate_job(mesh):
    rough = {"op": "rough", "tool": 1, "stepdown": 3.0, "stepup": 1.0, "leave": 0.2}
    fin = {"op": "finish", "tool": 2, "scallop": 0.02}
    return {"mesh": mesh, "stock": {"margin_mm": 1.0, "top_mm": 0.3, "bottom_mm": 0.3}, "tools": [MILL, FINE, DRILL], "sim": {"px_mm": 0.1},
            "setups": [{"ops": [rough, {"op": "drill", "tool": 3, "peck": 2.0}, fin]}, {"flip": "y", "floor_mm": -2.0, "ops": [rough, fin]}]}


def test_two_sides_make_the_part(tmp_path):
    job = _plate_job(_plate(tmp_path / "p.step"))
    r, rep = _run(tmp_path, job)
    assert _failed(r) == [], (_failed(r), [s["judge"]["leftover"] for s in rep["setups"]])
    v = rep["volume"]                                                                 # an independent sum: what is left is the part
    exact = 20 * 16 * 6 - math.pi * (4 * 4 + 3.5 ** 2 * 2 + 9 * 2)
    assert abs(v["part_mm3"] - exact) < 0.002 * exact and abs(v["finished_mm3"] / v["part_mm3"] - 1) < 0.005
    assert {"setup1_code_1", "setup2_code_1", "deviation_1_png", "deviation_2_png"} <= set(r["outputs"])

    less = copy.deepcopy(job)                                                         # the side below is faced, its counterbore is not cut
    less["setups"][1]["floor_mm"] = -0.0
    assert "all_faces_reachable_from_two_sides" in _failed(_run(tmp_path, less)[0])
    less["setups"][1] = {"flip": "y", "floor_mm": -2.0, "ops": job["setups"][1]["ops"][:1]}      # roughed only
    assert "setup2_leftover_reachable" in _failed(_run(tmp_path, less)[0])


def test_waste_left_round_the_part_fails(tmp_path):
    job = _plate_job(_plate(tmp_path / "p.step"))
    job["setups"][0].update(floor_mm=-3.5, ops=job["setups"][0]["ops"][:1])           # 3.5 from above and 2 from below do not meet in 6
    r, _ = _run(tmp_path, job)
    c = r["checks"]["cut_free_all_round"]
    assert not c["pass"] and c["farthest_from_part_mm"] > 0.9 and c["area_mm2"] > 50


def test_side_hole_and_other_angles_are_not_accepted(tmp_path):
    job = _plate_job(_plate(tmp_path / "p.step", side_hole=True))
    for s in job["setups"]:
        s["ops"] = s["ops"][:1]
    c = _run(tmp_path, job)[0]["checks"]["all_faces_reachable_from_two_sides"]
    assert not c["pass"] and c["hidden_mm2"] > 20
    for bad in ([job["setups"][0]], [job["setups"][0], {**job["setups"][1], "flip": "z"}], job["setups"] + [job["setups"][1]]):
        with pytest.raises(BadJob, match="two, the second turned 180"):
            _run(tmp_path, {**job, "setups": bad})


def test_turning_maps_the_stock_onto_itself():
    """a block with one corner cut: after the flip the cut is where the turned part has it, seen from below"""
    stock = J.box_stock((-3, -2, -5, 3, 2, 1), 0.5)
    sim = J.simulate3([{"type": "line", "start": (9, 9, 9), "end": (9, 9, 8), "feed": 1.0, "tool": 1}], {1: Tool3(1, 1.0, 2, "flat")}, stock, bottom=-5)
    sim.hf.z[0, 0], sim.hf.z[0, 1] = -1.0, -5.0                                       # at x -2.75, y -1.75; its neighbour is cut through
    for flip, at in (("x", (-1, 0)), ("y", (0, -1))):
        top, b = Q.turned_stock(sim, -4.0, 1.0, flip)                                 # part from -4 to 0, 1 mm of stock under it
        near = (-1, 1) if flip == "x" else (0, -2)
        assert b[at] == -3.0 and top.z[at] == 1.0 and top.z[near] == -5.0 and (b < -3.0).sum() == b.size - 2
        p = Q.flip_points(np.array([[-2.75, -1.75, -1.0]]), flip) + [0, 0, -4.0]
        j, i = at
        assert np.allclose(p[0, :2], [top.xc[i], top.yc[j]]) and p[0, 2] == b[at]


# ---------------------------------------------------------------- examples

def test_example_jobs_are_complete():
    fs = sorted(glob.glob(os.path.join(JOBS, "*.job.json")))
    assert len(fs) >= 5
    for f in fs:
        job = json.load(open(f))
        tools, points = M._tools(job)
        ops = [o for s in job.get("setups", [job]) for o in s["ops"]]
        assert {o["tool"] for o in ops} == set(tools) and job["sim"].get("unreachable", "fail") == "fail"
        assert job["sim"]["leftover_limit_mm"] <= 0.06 and "assumed" in job["assumed_inputs"]
        assert "demo" in job or os.path.exists(os.path.join(JOBS, job["mesh"]))
