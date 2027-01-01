"""Root causes behind the breakit `geometry` lane, one level below the verbs (the verbs themselves are covered by tests/breakit/cases_geometry.py)."""
import numpy as np
import pytest

pytest.importorskip("build123d")
pytest.importorskip("OCP")
import trimesh  # noqa: E402
from build123d import Box, Cylinder, Pos, import_step  # noqa: E402

from phlasma.cad import checks as C, export as X  # noqa: E402
from phlasma.cad.mech import Mech, T  # noqa: E402
from phlasma.cad.part import Model  # noqa: E402
from phlasma.core import jobs, mcp  # noqa: E402


def run(fn, tmp_path, job=None):
    return jobs.run_verb("t", "t", fn, job or {}, str(tmp_path), echo=False)


def test_not_checked_is_listed_and_never_changes_the_status(tmp_path):
    r = run(lambda j, o, l: {"checks": {"a": {"pass": True, "skipped": "no sheet"}, "b": {"pass": True}, "c": {"pass": True, "not_checked": {"p": "why"}}},
                             "not_checked": [{"check": "d", "why": "off"}]}, tmp_path)
    assert r["status"] == "ok" and [x["check"] for x in r["not_checked"]] == ["d", "a", "c"]
    assert mcp._summary(r)["not_checked"] == r["not_checked"]
    clean = run(lambda j, o, l: {"checks": {"a": {"pass": True}}}, tmp_path)
    assert "not_checked" not in clean and "not_checked" not in mcp._summary(clean)
    assert run(lambda j, o, l: {"checks": {"a": {"pass": False, "skipped": "x"}}}, tmp_path)["status"] == "check_failed"


def test_inch_assembly_keeps_its_spacing_in_step(tmp_path):
    m = Model("m", "in")
    m.solid("a", Box(1, 1, 1), "steel")
    m.solid("b", Pos(10, 0, 0) * Box(1, 1, 1), "steel")
    f = X.step(m, str(tmp_path / "m.step"))
    assert X.step_readback(m, f)["pass"]
    assert import_step(f).bounding_box().size.X == pytest.approx(11 * 25.4, abs=1e-3)
    wrong = Model("m", "in")
    wrong.solid("a", Box(1, 1, 1), "steel")
    wrong.solid("b", Pos(9, 0, 0) * Box(1, 1, 1), "steel")
    assert not X.step_readback(wrong, f)["pass"]


def test_self_crossing_found_whole_and_at_points_only():
    assert C.solid_problem(trimesh.creation.torus(12, 3), crossings=True) is None
    assert C.solid_problem(trimesh.creation.torus(5, 7), crossings=True)          # meets itself on its axis only
    a = trimesh.creation.box((10, 10, 10))
    assert C.self_crossings(a) == 0
    b = trimesh.creation.box((4, 4, 20))
    b.apply_translation((1.1, 0.7, 3))
    assert C.self_crossings(trimesh.util.concatenate([a, b])) > 0


def test_thinnest_web_sees_a_small_floor_and_not_an_edge():
    slab = Model("m").solid("p", Box(30, 30, 4) - Pos(3, 4, 0.1) * Box(2, 2, 4), "sterling").mesh()
    assert C.thinnest_web(slab, 0.8)[0] == pytest.approx(0.1, abs=1e-3)
    wedge = trimesh.creation.extrude_polygon(__import__("shapely").geometry.Polygon([(0, 0), (30, 0), (0, 30)]), 20)
    assert C.thinnest_web(wedge, 0.8)[0] == float("inf")


def test_sweep_records_only_measured_gaps():
    """a pair 11 mm apart must not be reported as tight because the search between poses looked only 0.1 mm far"""
    m = Mech("m")
    m.add("base", shape=Pos(0, 0, -20) * Box(60, 60, 5))
    m.add("rod", shape=Cylinder(5, 10))
    m.revolute("spin", "base", "rod")
    sw = m.sweep()
    assert all(r["min_gap"] >= 2 for r in sw["pairs"].values()) and "not_checked" not in sw
    assert m.sweep(runs=[("mine", [{"spin": 0.0}, {"spin": 180.0}])])["not_checked"]


def test_fixed_part_touching_a_sibling_is_not_called_loose():
    m = Mech("m")
    m.add("base", shape=Box(50, 50, 10))
    m.add("post", shape=Box(10, 10, 40))
    m.add("cap", shape=Box(20, 20, 5))
    m.fixed("f1", "base", "post", origin=T(0, 0, 25))
    m.fixed("f2", "base", "cap", origin=T(0, 0, 47.5))
    assert m._loose_fixed() == []
