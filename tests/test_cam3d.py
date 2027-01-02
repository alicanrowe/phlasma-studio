"""cam3d: mesh -> planners -> controller text -> independent replay, and the same chain with damage done to the text (simulation only, nothing run on a machine)."""
import copy
import json
import re

import numpy as np
import pytest

pytest.importorskip("numba")
from phlasma.cad import cam3d as M, cam_posts as P  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402


@pytest.fixture(scope="module")
def planned():
    job = M.demo_job()
    job["sim"]["px_mm"] = 0.2
    return job, M.plan(job)


def _judge(planned, cid, edit=None, tools=None, job_edit=None):
    job, pl = planned
    files = P.post_files(pl["prog"], cid, stock=pl["box"])
    if edit:
        last = list(files)[-1]
        new = edit(files[last])
        assert new != files[last], "the edit changed nothing"
        files[last] = new
    return M.judge_files(files, cid, {**pl, "tools": tools or pl["tools"]}, {**job, **(job_edit or {})})[0]


@pytest.mark.parametrize("cid", ["grbl", "linuxcnc", "haas", "siemens", "heidenhain", "marlin"])
def test_posted_text_cuts_the_part(planned, cid):
    r = _judge(planned, cid)
    assert r["pass"] and not r["controller_rules"] and not r["program_errors"], (cid, r["checks"])
    assert r["removal"]["removed_mm3"] > 15000


def _sub_finish_z(dz):
    def f(t):
        head, tag, body = t.partition("(tag finish")
        assert tag
        return head + tag + re.sub(r"Z(-?\d*\.?\d+)", lambda m: f"Z{float(m.group(1)) + dz:.4f}", body)
    return f


def test_damaged_text_fails(planned):
    low = _judge(planned, "linuxcnc", _sub_finish_z(-0.1))
    assert low["checks"]["gouge"] == "FAIL" and 0.07 < low["gouge"]["depth_mm"] < 0.13
    high = _judge(planned, "linuxcnc", _sub_finish_z(0.1))
    assert high["checks"]["leftover_reachable"] == "FAIL"
    cut = _judge(planned, "linuxcnc", lambda t: "\n".join(t.splitlines()[:len(t.splitlines()) * 2 // 3]) + "\n")
    assert not cut["pass"] and (cut["controller_rules"] or cut["checks"]["leftover_reachable"] == "FAIL")


def test_wrong_tool_in_the_spindle_and_short_stickout_fail(planned):
    job, pl = planned
    big = copy.deepcopy(pl["tools"])
    big[2] = M.Tool3(2, 8.0, 2, "ball", flute_len=20.0)
    assert _judge(planned, "linuxcnc", tools=big)["checks"]["gouge"] == "FAIL"
    short = copy.deepcopy(pl["tools"])
    short[1].flute_len, short[1].holder = 1.0, [[1.5, 40.0, 40.0]]
    r = _judge(planned, "linuxcnc", tools=short)
    assert r["checks"]["holder"] == "FAIL"


def test_fixture_and_travel_limits_are_checked(planned):
    _, pl = planned
    x0, y0, z0, x1, y1, z1 = pl["box"]
    r = _judge(planned, "linuxcnc", job_edit={"fixtures": [[x0 - 20, -10, z0, x0 + 3, 10, z1 + 10]], "limits": [x0 - 5, y0 - 5, z0 - 5, x1 - 10, y1 + 5, 50]})
    assert r["checks"]["fixture"] == "FAIL" and r["checks"]["limits"] == "FAIL"


def test_undercut_part_is_refused_unless_another_setup_makes_it(tmp_path):
    import trimesh
    s = trimesh.creation.icosphere(subdivisions=3, radius=5.0)
    s.export(tmp_path / "ball.stl")
    job = {"_dir": str(tmp_path), "mesh": "ball.stl", "controller": "haas", "stock": {"margin_mm": 4.0, "top_mm": 0.5}, "floor_mm": -5.0,
           "tools": [{"id": 1, "d": 4.0, "kind": "flat", "flute_len": 15.0, "vc_m_min": 200, "fz_mm": 0.03}],
           "ops": [{"op": "rough", "tool": 1, "stepdown": 2.0, "stepover": 1.2, "leave": 0.2}], "sim": {"px_mm": 0.2}}
    log = lambda *a, **k: None
    res = M.cam3d(dict(job), str(tmp_path / "a"), log)
    assert not res["checks"]["all_faces_reachable_from_above"]["pass"] and res["checks"]["all_faces_reachable_from_above"]["hidden_mm2"] > 100
    assert not res["checks"]["leftover_reachable"]["pass"]                          # roughed only
    rep = json.load(open(res["outputs"]["report"]))
    assert rep["pass"] is False and "NOT RUN ON ANY MACHINE" in rep["note"]
    text = open(res["outputs"]["code_1"]).read()
    assert "NOT RUN ON ANY MACHINE" in text.upper()


@pytest.mark.parametrize("edit,msg", [({"controller": "abc"}, "unknown controller"), ({"ops": [{"op": "rough", "tool": 9}]}, "not in tools"),
                                      ({"ops": [{"op": "finish", "tool": 2, "scalop": 0.1}]}, "does not take"), ({"demo": "x"}, "give mesh"),
                                      ({"ops": [{"op": "laser", "tool": 1}]}, "unknown op")])
def test_bad_jobs_are_refused(tmp_path, edit, msg):
    with pytest.raises(BadJob, match=msg):
        M.cam3d({**M.demo_job(), **edit}, str(tmp_path), lambda *a, **k: None)


# ---------------------------------------------------------------- finishing: NaN, shank, places that the cutters can still get at

def _fuzz_job(seed, k, path):
    """a part of tools/fuzz_cam3d.py plan, by its seed and number"""
    import pathlib
    import sys
    import numpy as np
    sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "tools"))
    import fuzz_cam3d as Z
    return Z.random_job(np.random.default_rng([seed, k]), str(path / "p.stl"))[0]


def _run(job):
    pl = M.plan(job)
    return pl, M.judge_files(P.post_files(pl["prog"], "linuxcnc", stock=pl["box"]), "linuxcnc", pl, job)[0]


def test_contour_edges_without_length_put_no_nan_into_the_program(tmp_path, monkeypatch):
    import numpy as np
    p = np.array([[0, 0], [0, 0], [1, 0], [1, 1e-9], [1, 1], [1, 1]], float)
    assert np.array_equal(M.F._dedupe(p), [[0, 0], [1, 0], [1, 1]]) and np.array_equal(M.F._dedupe(p[:2]), [[0, 0], [0, 0]])
    job = {**_fuzz_job(4, 24, tmp_path), "cleanup": False}
    ends = lambda: np.array([m["end"] for m in M.plan(job)["prog"].moves if "end" in m], float)
    assert np.isfinite(ends()).all()
    monkeypatch.setattr(M.F, "_dedupe", lambda p: p)
    with np.errstate(all="ignore"):
        assert not np.isfinite(ends()).all()


def test_shank_as_wide_as_the_cutter_stays_off_the_stock(tmp_path, monkeypatch):
    job = _fuzz_job(4, 11, tmp_path)                                  # 2.7 mm deep, 1.6 mm of flutes
    _, r = _run(job)
    assert r["checks"]["shank"] == r["checks"]["holder"] == r["checks"]["leftover_reachable"] == "pass"
    monkeypatch.setattr(M, "_holder_region", lambda *a, **k: (None, 0.0, None))
    assert _run(job)[1]["checks"]["shank"] == "FAIL"


def _boss_job(path, **kw):
    import trimesh
    a, b = trimesh.creation.box((14, 12, 2)), trimesh.creation.cylinder(radius=2.5, height=3.0, sections=90)
    a.apply_translation([0, 0, -1.0])
    b.apply_translation([0, 0, 0.5])
    trimesh.boolean.union([a, b], engine="manifold").export(path / "boss.stl")
    t = lambda i, kind, d: {"id": i, "d": d, "flutes": 2, "kind": kind, "vc_m_min": 150.0, "fz_mm": 0.03, "max_rpm": 18000, "flute_len": 15.0}
    return {"_dir": str(path), "mesh": "boss.stl", "stock": {"margin_mm": 0.0, "top_mm": 0.5}, "floor_mm": -4.0, "tools": [t(1, "flat", 6.0), t(2, "ball", 3.0)],
            "ops": [{"op": "rough", "tool": 1, "stepdown": 2.0, "max_engagement_deg": 90.0, "leave": 0.2}, {"op": "finish", "tool": 2, "scallop": 0.02}],
            "sim": {"px_mm": 0.15}, **kw}


def test_cleanup_takes_the_fillet_of_the_ball_out_with_the_flat_cutter(tmp_path):
    """a ball of radius R leaves (sqrt 2 - 1) R in the corner of wall and floor, 0.2 mm of which roughing had not touched either; the 6 mm flat of the job fits"""
    _, r = _run(_boss_job(tmp_path, cleanup=False))
    assert r["checks"]["leftover_reachable"] == "FAIL" and 0.1 < r["leftover_reachable"]["depth_mm"] < 1.5 * (2 ** 0.5 - 1)
    pl, r = _run(_boss_job(tmp_path))
    c = pl["stats"][-1]
    assert r["pass"], r["checks"]
    n = {q["tool"]: q for q in c["rounds"]}
    assert c["op"] == "cleanup" and len(n) == len(c["rounds"]) and n[1]["stock_mm2"] > 10.0 and sum(q["places"] for q in n.values()) < 100     # 60 before the strip along the edge had points of its own
    assert _run(_boss_job(tmp_path, ops=[{"op": "finish", "tool": 2, "scallop": 0.02, "leave": 0.1}]))[0]["stats"][-1]["op"] == "finish"      # stock kept on purpose stays


def test_cleanup_sinks_a_thin_neck_into_a_slot_deeper_than_its_flutes(tmp_path, monkeypatch):
    """slot 0.58 mm wide, 2.5 deep, full of stock: cutter 0.5 with 0.75 mm of flutes and a 0.47 neck. Walls that stand closer than any shank clearance do not stop
    a neck that is thinner than its cutter; a plunge in one go would bury the flutes, and a neck as wide as the cutter must not get in"""
    import trimesh
    a, b = trimesh.creation.box((6, 5, 4)), trimesh.creation.box((3.0, 0.58, 4))
    a.apply_translation([0, 0, -2.0])
    b.apply_translation([0.02, 0.03, -0.5])
    trimesh.boolean.difference([a, b], engine="manifold").export(tmp_path / "slot.stl")
    t = {"flutes": 2, "kind": "flat", "vc_m_min": 60.0, "fz_mm": 0.01, "max_rpm": 24000}
    thin = {**t, "id": 2, "d": 0.5, "flute_len": 0.75, "shank_d": 0.47, "holder": [[5.0, 30.0, 3.0]]}
    job = {"_dir": str(tmp_path), "mesh": "slot.stl", "stock": {"margin_mm": 0.0, "top_mm": 0.3}, "floor_mm": -4.0, "sim": {"px_mm": 0.05},
           "tools": [{**t, "id": 1, "d": 3.0, "flute_len": 8.0}, thin], "ops": [{"op": "finish", "tool": 1, "scallop": 0.02}]}
    deep = lambda pl: min([m["end"][2] for m in M._with_tools(pl["prog"], 0, None)[0] if m["tool"] == 2] or [0.0])
    pl, r = _run(job)
    assert r["checks"]["flute"] == r["checks"]["shank"] == r["checks"]["gouge"] == "pass", r["checks"]
    assert deep(pl) == pytest.approx(-2.5, abs=0.01)
    assert r["checks"]["leftover_reachable"] == "pass", r["leftover_reachable"]      # (the sharp ends of the slot stay: no round cutter makes them)
    go = M.F.touch_up
    with monkeypatch.context() as m:
        m.setattr(M.F, "touch_up", lambda *a, standing=None, **k: go(*a, **k))       # without the pecks
        assert _run(job)[1]["checks"]["flute"] == "FAIL"
    pl, r = _run({**job, "tools": [job["tools"][0], {**thin, "kind": "ball"}]})
    assert deep(pl) == pytest.approx(-2.5, abs=0.01) and r["checks"]["flute"] == "pass", r["checks"]
    pl, _ = _run({**job, "tools": [job["tools"][0], {**thin, "shank_d": 0.5}]})
    assert deep(pl) > -0.76


@pytest.mark.parametrize("gap,fits", [(3.03, True), (2.98, False)])
def test_reach_knows_a_slot_from_one_that_is_too_narrow(gap, fits):
    """flat 3 mm cutter, slot 2 mm deep, off the nodes: free centres are a strip gap - 3 wide, or none"""
    import numpy as np
    import trimesh
    w = [trimesh.creation.box((10, 5, 3)) for _ in range(2)]
    for m, s in zip(w, (-1, 1)):
        m.apply_translation([0, 0.037 + s * 0.5 * (gap + 5), -0.5])
    f = trimesh.creation.box((10, 12, 1))
    f.apply_translation([0, 0, -2.5])
    tri = np.concatenate([m.triangles for m in (*w, f)])
    t = M.Tool3(1, 3.0, 2, "flat")
    P = np.stack(np.meshgrid(np.arange(-3, 3.1, 0.5), np.arange(-1.2, 1.21, 0.3)), -1).reshape(-1, 2)
    off = lambda k, z: np.abs(z + 2.0)
    C, h = M.F.reach(M.F.Mesh(tri), t, P, np.full(len(P), 1.0), np.full(len(P), -2.0), -2.0, off, 0.05)
    assert (np.abs(h + 2.0) < 1e-6).all() if fits else (h >= 1.0 - 1e-9).all()
    if fits:
        assert len(C) < 30 and (np.abs(C[:, 1] - 0.037) <= 0.5 * (gap - 3) + 1e-6).all()


def test_safe_height_is_one_that_the_posts_can_write(tmp_path):
    """4.1234567 mm stepdown put safe Z at a height with 7 decimals; the writer rounds it down and then refuses the program as starting below safe Z"""
    job = _boss_job(tmp_path, cleanup=False)
    job["ops"][0]["stepdown"] = 4.1234567
    pl = M.plan(job)
    z = pl["prog"].safe_z
    assert z > 5.5 and abs(z - round(z, 3)) < 1e-12
    for cid in P.CONTROLLERS:
        P.post_files(pl["prog"], cid, stock=pl["box"])


@pytest.mark.parametrize("two", [False, True])
def test_strip_in_a_square_pocket_corner_fails_though_no_pixel_shows_it(tmp_path, two):
    """a 1 mm cutter leaves 0.146 mm in a square inside corner, in a strip that 0.2 mm pixels step over; asked at the moves it is there, from one side and from two.
    "unreachable": "report" excuses it, because no cutter of the job gets in"""
    import trimesh
    v = np.array([(4, 4), (4, 8), (0, 8), (0, 0), (10, 0), (10, 4)], float)
    v = np.vstack([np.column_stack([v, np.full(6, z)]) for z in (0.0, 2.0)])
    f = [(6, 6 + i, 7 + i) for i in range(1, 5)] + [(0, 1 + i, i) for i in range(1, 5)]
    trimesh.Trimesh(v, f + [q for i in range(6) for j in [(i + 1) % 6] for q in ((i, j, 6 + j), (i, 6 + j, 6 + i))]).export(tmp_path / "ell.stl")
    ops = [{"op": "rough", "tool": 1, "stepdown": 0.5, "leave": 0.1}, {"op": "finish", "tool": 1, "scallop": 0.02}]
    job = {"mesh": str(tmp_path / "ell.stl"), "stock": {"margin_mm": 0.0, "top_mm": 0.3, "bottom_mm": 0.3 if two else 0.0}, "sim": {"px_mm": 0.2},
           "tools": [{"id": 1, "d": 1.0, "flutes": 2, "kind": "flat", "flute_len": 4, "vc_m_min": 60, "fz_mm": 0.01}]}
    job.update({"setups": [{"ops": ops}, {"flip": "x", "ops": ops}]} if two else {"ops": ops})
    c = M.cam3d(job, str(tmp_path / "a"), lambda *a, **k: None)["checks"]["inside_corners"]
    assert not c["pass"] and 0.12 < c["depth_mm"] < 0.1565, c              # 0.1464 and the 0.01 that a finishing path may stand off a wall
    job["sim"]["unreachable"] = "report"
    c = M.cam3d(job, str(tmp_path / "b"), lambda *a, **k: None)["checks"]["inside_corners"]
    assert c["pass"] and c["excused_points"] > 0, c


@pytest.mark.parametrize("seed", range(4))
def test_holder_field_is_never_under_the_stock_the_holder_meets(seed):
    """two grids out of step: taking the nearest pixel skipped a row now and then, and a ridge one pixel wide (a tilted block's edge) was not there for the holder"""
    import trimesh
    from phlasma.cad import cam_finish as F
    from phlasma.cad.cam3d_core import HeightField, Tool3
    rng = np.random.default_rng(seed)
    bx, px = (-3.3, -5.0, 3.3, 5.4), 0.1
    z = np.full((104, 66), -9.0)
    z[rng.integers(0, 104, 12), rng.integers(0, 66, 12)] = rng.uniform(-2, 0, 12)
    z[48] = -0.004
    left = HeightField(bx[0], bx[1], px, z)
    t = Tool3(2, 1.0, 2, "flat", flute_len=5, holder=[[6.5, 15, 4.0], [15, 55, 28.0]])
    part = F.Mesh(trimesh.creation.box((2, 2, 1), trimesh.transformations.translation_matrix((0, 0, -9.4))).triangles)
    wide = M._holder_region(part, t, left, 0.0, bx, 0.2, -9.9, 0.0, px)[2][1]
    p = rng.uniform((-3.3, -5.0), (3.3, 5.4), (4000, 2))
    assert (M._sample(wide, p[:, 0], p[:, 1], -1e5) >= F.highest(left, p, 2.0) - 6.5 - 1e-9).all()


def test_rim_between_the_last_pixel_and_the_block_is_cleaned(tmp_path):
    """smooth part 1003/9 of tools/fuzz_cam3d.py auto: its sides lie 0.06 mm outside the last pixel centres; the strip there was taken for empty and kept 0.056 mm"""
    job, *_ = _fuzz_auto_part(1003, 9, tmp_path)
    job["setups"] = [{"up": [0, 0, 1], "floor_mm": -5.5554, "ops": [{"op": "rough", "tool": 1, "stepdown": 3.0, "stepup": 1.0, "leave": 0.2}, {"op": "finish", "tool": 2, "scallop": 0.0175}]}]
    r = M.cam3d(job, str(tmp_path / "out"), lambda *a, **k: None)
    with open(r["outputs"]["report"]) as f:
        left = json.load(f)["finished_part"]["leftover"]["islands"]
    assert not [i for i in left if abs(i["at"][0]) > 10.25 or abs(i["at"][1]) > 7.2], left


def _fuzz_auto_part(seed, k, tmp_path):
    import pathlib
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "tools"))
    import fuzz_cam3d as Z
    Z.random_job(np.random.default_rng([seed, k]), str(tmp_path / "p.stl"))
    tools = [{"id": 1, "d": 6.0, "flutes": 3, "kind": "flat", "flute_len": 15.0}, {"id": 2, "d": 6.0, "flutes": 2, "kind": "ball", "flute_len": 15.0}, {"id": 3, "d": 4.0, "flutes": 2, "kind": "ball", "flute_len": 10.0}]
    return ({"mesh": str(tmp_path / "p.stl"), "stock": {"margin_mm": 0.0, "top_mm": 0.5, "bottom_mm": 0.0}, "tools": [{**t, "vc_m_min": 200.0, "fz_mm": 0.05} for t in tools]},)
