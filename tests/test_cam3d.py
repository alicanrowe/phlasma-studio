"""cam3d: mesh -> planners -> controller text -> independent replay, and the same chain with damage done to the text (simulation only, nothing run on a machine)."""
import copy
import json
import re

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
