"""part_check: stated dimensions measured on a finished STEP. Parts are built here by construction, so every truth is closed form."""
import math

import pytest

bd = pytest.importorskip("build123d")
from phlasma.cad import part_check as PC
from phlasma.cad.verbs import VERBS
from phlasma.core.jobs import run_verb


def cyl(r, z0, z1, x=0, y=0):
    return bd.Pos(x, y, (z0 + z1) / 2) * bd.Cylinder(r, z1 - z0)


def run(tmp_path, shape, reqs):
    bd.export_step(shape, str(tmp_path / "p.step"))
    return run_verb("cad", "part_check", VERBS["part_check"], {"step": str(tmp_path / "p.step"), "requirements": reqs}, str(tmp_path / "run"), echo=False)


def block():
    return bd.Pos(20, 15, 5) * bd.Box(40, 30, 10) - cyl(3, -1, 11, 10, 15) - cyl(4, 6, 11, 30, 15)


REQ = [{"type": "bbox", "size_mm": [40, 30, 10]}, {"id": "thru", "type": "holes", "d_mm": 6, "count": 1, "through": True, "axis": "z", "at": [[10, 15, 0]]},
       {"id": "blind", "type": "holes", "d_mm": 8, "count": 1, "through": False, "depth_mm": 4, "opens": "+z"}]


def test_the_stated_part_passes(tmp_path):
    r = run(tmp_path, block(), REQ)
    assert r["status"] == "ok", r.get("failed_checks")


def test_a_feature_nobody_stated_fails_the_run(tmp_path):
    r = run(tmp_path, block(), REQ[:2])
    assert r["status"] == "check_failed" and "unstated_features" in r["failed_checks"]


def test_a_requirement_it_cannot_measure_is_not_checked_and_fails(tmp_path):
    for i, odd in enumerate(({"id": "odd", "type": "thread", "pitch_mm": 1}, {"id": "odd", "type": "holes", "d_mm": 6, "dept_mm": 4})):
        d = tmp_path / str(i)
        d.mkdir()
        r = run(d, block(), REQ + [odd])
        assert r["status"] == "check_failed" and "odd" in r["failed_checks"] and "not_checked" in str(r["checks"]["odd"])


def test_inches_are_converted(tmp_path):
    s = bd.Box(50.8, 25.4, 12.7)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert run(tmp_path / "a", s, [{"type": "bbox", "size_in": [2, 1, 0.5]}])["status"] == "ok"
    assert run(tmp_path / "b", s, [{"type": "bbox", "size_mm": [2, 1, 0.5]}])["status"] == "check_failed"


def test_a_recess_in_a_thin_tube_is_not_through():
    """tube OD 70.8, recess dia 70 x 10 deep over a dia 62 bore: the recess floor is a narrow ring, which was once read as an open end"""
    s = cyl(40, 0, 30) - cyl(31, -1, 31) - cyl(35, 20, 31)
    h = {round(x["d_mm"]): x for x in PC.measure(s)["holes"]}
    assert not h[70]["through"] and h[70]["depth_mm"] == pytest.approx(10, abs=1e-3)
    s = cyl(35.4, 0, 30) - cyl(31, -1, 31) - cyl(35, 20, 31)
    h = {round(x["d_mm"]): x for x in PC.measure(s)["holes"]}
    assert not h[70]["through"] and h[70]["depth_mm"] == pytest.approx(10, abs=1e-3)


def test_a_drill_point_is_not_counted_in_the_depth():
    s = bd.Box(30, 30, 30) - cyl(3, 0, 16) - bd.Pos(0, 0, -3 / math.tan(math.radians(59)) / 2) * bd.Cone(1e-3, 3, 3 / math.tan(math.radians(59)))
    h, = PC.measure(s)["holes"]
    assert not h["through"] and h["depth_mm"] == pytest.approx(15, abs=1e-2)
