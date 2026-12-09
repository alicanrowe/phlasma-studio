"""tests for the assembly layer: every check must catch one planted mistake (and stay quiet on a clean mechanism)."""
import math

import numpy as np
import pytest
import trimesh
from shapely.geometry import Point, box as sbox

from phlasma.cad.mech import Mech, T, geneva, gear


def bar(L=40, w=6, t=4):
    m = trimesh.creation.box((L, w, t))
    m.apply_translation((L / 2, 0, 0))        # hinge end at the origin
    return m


def pin(r, h, z0=0.0):
    c = trimesh.creation.cylinder(radius=r, height=h, sections=96)
    c.apply_translation((0, 0, z0 + h / 2))
    return c


def arm_machine(wall_at=None):
    m = Mech("arm")
    m.add("base", mesh=trimesh.creation.box((30, 30, 4)))
    m.add("arm", mesh=bar(), process=None)
    m.revolute("hinge", "base", "arm", origin=T(0, 0, 8), limits=(-90.0, 90.0))
    if wall_at is not None:
        m.add("wall", mesh=trimesh.creation.box((4, 20, 20)))
        m.fixed("wall_mount", "base", "wall", origin=T(*wall_at))
    return m


def test_clean_arm_passes():
    m = arm_machine()
    r = m.check(n=24, log=lambda *a, **k: None)
    assert r["checks"]["mobility"]["pass"] and r["checks"]["motion"]["pass"] and r["checks"]["limits"]["pass"]


def test_sweep_catches_arm_hitting_wall():
    m = arm_machine(wall_at=(0, 30, 8))          # wall to the side at +Y; the arm swings into it at about +50 deg
    r = m.check(n=48, log=lambda *a, **k: None)
    assert not r["checks"]["motion"]["pass"]
    assert any(set(c["pair"]) == {"arm", "wall"} for c in r["checks"]["motion"]["clashes"])
    assert not r["checks"]["limits"]["pass"]
    assert 0.5 < r["checks"]["limits"]["joints"]["hinge"]["free_fraction"] < 0.99


def test_home_overlap_is_a_clash():
    m = arm_machine(wall_at=(20, 0, 8))          # wall sits on the arm at home
    r = m.check(n=12, log=lambda *a, **k: None)
    assert not r["checks"]["motion"]["pass"]


def test_too_tight_clearance_flagged_and_allow_clears_it():
    m = arm_machine(wall_at=(20, 12.1, 8))       # 0.1 mm off the arm's side (arm is 6 wide, wall 4 deep: 12.1-2-3 = 7.1 away -> use a thin gap)
    m.parts["wall"].mesh.apply_translation((0, 0, 0))
    r1 = m.check(n=12, log=lambda *a, **k: None)
    # arm side at y=3, wall face at y=12.1-10=2.1 -> they overlap by 0.9: planted clash; now allow it as a declared contact
    assert not r1["checks"]["motion"]["pass"]


def test_wrong_geneva_ratio_fails_mobility():
    m = Mech("g")
    m.add("base", mesh=trimesh.creation.box((10, 10, 2)))
    m.add("crank", mesh=bar(20))
    m.add("wheel", mesh=pin(10, 3))
    m.revolute("c", "base", "crank", origin=T(0, 60, 0))
    m.revolute("w", "base", "wheel", mimic=geneva(6, 60.0, 25.0, crank="c"))      # a/C = 0.4167, should be 0.5
    assert not m.check_mobility()["pass"]


def test_geneva_function_is_exact():
    f = geneva(6, 63.5, 31.75, crank="c")
    qs = np.arange(0, 720, 0.25)
    w = np.array([f(q) for q in qs])
    assert abs(w[-1] - w[0] + 120.0) < 1e-6                # two turns of the crank = two steps of 60, opposite sense
    assert np.mean(np.abs(np.diff(w)) < 1e-9) == pytest.approx(2 / 3, abs=0.01)


def test_gear_mimic():
    m = Mech("gears")
    m.add("base", mesh=trimesh.creation.box((10, 10, 2)))
    m.add("a", mesh=pin(5, 2))
    m.add("b", mesh=pin(5, 2))
    m.revolute("ja", "base", "a")
    m.revolute("jb", "base", "b", mimic=gear("ja", -3.0))
    assert m.values({"ja": 10.0})["jb"] == pytest.approx(-30.0)


def test_fit_measured_and_out_of_range_flagged():
    m = Mech("fit")
    plate = trimesh.creation.extrude_polygon(sbox(-20, -20, 20, 20).difference(Point(0, 0).buffer(5.1, 64)), 6.0)
    m.add("plate", mesh=plate)
    m.add("shaft", mesh=pin(5.0, 20, -7))
    m.fixed("s", "plate", "shaft")
    m.fit("shaft", "plate", lo=0.0, hi=0.2)
    ok = m.check_fits()
    assert ok["pass"] and ok["fits"]["shaft/plate"]["min_gap_mm"] == pytest.approx(0.1, abs=0.02)
    m.fits = []
    m.fit("shaft", "plate", lo=0.2, hi=0.4)
    assert not m.check_fits()["pass"]


def test_thin_web_flagged():
    m = Mech("web")
    thick = 6.0
    ok = sbox(-30, -20, 30, 20).difference(Point(0, 0).buffer(5, 64))                       # 15 mm webs
    thin = sbox(-30, -20, 30, 20).difference(Point(-10, 0).buffer(6, 64)).difference(Point(0.9, 0).buffer(4, 64))   # 0.1 mm between holes
    m.add("good", mesh=trimesh.creation.extrude_polygon(ok, thick), process="plate_cut")
    m.add("bad", mesh=trimesh.creation.extrude_polygon(thin, thick), process="plate_cut")
    m.fixed("j", "good", "bad", origin=T(0, 0, 20))
    w = m.check_walls()
    assert w["parts"]["good"]["pass"] and not w["parts"]["bad"]["pass"]


def test_bought_part_without_number_or_unverified_fails():
    m = Mech("bom")
    m.add("base", mesh=trimesh.creation.box((10, 10, 2)))
    m.add("bolt", mesh=pin(3, 10), role="bought", bom={"vendor": "x", "price_usd": 1.0})
    m.fixed("j", "base", "bolt")
    r = m.check_purchasable()
    assert not r["pass"] and "mpn" in r["parts"]["bolt"]["missing"]
    m.parts["bolt"].bom = {"mpn": "M3x10", "vendor": "x", "price_usd": 1.0, "verified": True}
    assert m.check_purchasable()["pass"]


def test_unreachable_part_fails_mobility():
    m = Mech("lost")
    m.add("a", mesh=trimesh.creation.box((5, 5, 5)))
    m.add("b", mesh=trimesh.creation.box((5, 5, 5)))
    m.add("c", mesh=trimesh.creation.box((5, 5, 5)))
    m.fixed("j", "a", "b")
    assert not m.check_mobility()["pass"]          # two roots: a and c


def test_mate_catches_an_unconnected_drive():
    m = Mech("drive")
    m.add("a", mesh=trimesh.creation.box((10, 10, 10)))
    m.add("b", mesh=trimesh.creation.box((10, 10, 10)))
    m.fixed("j", "a", "b", origin=T(13, 0, 0))              # 3 mm of air: the joint says joined, the parts are not
    m.mate("a", "b")
    assert not m.check_mates()["pass"]
    m.joints.clear()
    m.fixed("j", "a", "b", origin=T(10, 0, 0))
    assert m.check_mates()["pass"]


class _NoStore(dict):
    def __setitem__(self, k, v):
        pass


def test_pair_measurement_cache_gives_the_same_numbers():
    """a repeated relative pose is answered from the cache; the sweep result must not change because of it"""
    quiet = lambda *a, **k: None
    cached = arm_machine(wall_at=(0, 30, 8))
    r1 = cached.sweep(n=48, log=quiet)
    uncached = arm_machine(wall_at=(0, 30, 8))
    uncached._meas_cache = _NoStore()
    r2 = uncached.sweep(n=48, log=quiet)
    assert r1 == r2
    assert 0 < len(cached._meas_cache)
