"""shapes and words the fact checks once refused although the part was right, each beside the wrong part it must still refuse"""
import pytest

pytest.importorskip("build123d")
from build123d import Box, Cylinder, Pos, Rot  # noqa: E402

from phlasma.request import facts as F, judge as J, llm_spec as L  # noqa: E402
from phlasma.request.factcheck import _Checker as C  # noqa: E402

TURN = Pos(7, -40, 3) * Rot(31, 47, 12)


def keyhole(d=12, w=5, slot=True):
    p = Box(80, 30, 2) - Pos(-10, 0, 0) * Cylinder(d / 2, 9)
    return p - Pos(0, 0, 0) * Box(20, w, 9) - Pos(10, 0, 0) * Cylinder(w / 2, 9) if slot else p - Pos(20, 0, 0) * Box(20, w, 9)


def shaft(n=2, w=3.0, all_round=True):
    p = Cylinder(15, 60)
    for z in (-20, 0, 20)[:n]:
        p -= Pos(0, 0, z) * ((Cylinder(20, w) - Cylinder(12, w)) if all_round else Pos(14, 0, 0) * Cylinder(3, w))
    return p


def sleeve(w=1.5):
    return Cylinder(15, 30) - Cylinder(8, 40) - Pos(0, 0, 9) * Cylinder(9.5, w)


def double_d(d=20, flats=13.0, off=60):
    return Box(160, 40, 6) - (Cylinder(d / 2, 20) & Box(40, flats, 20)) - Pos(off, 0, 0) * Cylinder(4.5, 20)


def tapped(off=80.0):
    return Box(200, 20, 6) - Pos(-60, 0, 0) * (Cylinder(5, 20) & Pos(-1, 0, 0) * Box(10, 10, 20)) - Pos(-60 + off, 0, 0) * Cylinder(2.5, 20)          # a D-shaped bore and a hole drilled for an M6 tap


def knob(deep=6.0, through=8.4):
    from build123d import RegularPolygon, extrude
    hexagon = Pos(0, 0, 10 - deep) * extrude(RegularPolygon(13.2 / 2, 6, major_radius=False), 20)
    return Cylinder(20, 20) - hexagon - Cylinder(through / 2, 40)


def tray(lip=20.0, t=2.0):
    return Box(60, 30, t) + Pos(30 - t / 2, 0, lip / 2 - t / 2) * Box(t, 30, lip)


def adapter(a=200.0, b=75.0):
    p = Box(240, 140, 3)
    for x, y in ((a, 100), (b, 75)):
        for i, j in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            p -= Pos(i * x / 2, j * y / 2, 0) * Cylinder(2.25, 9)
    return p


def spanner(reach=300.0):
    from build123d import RegularPolygon, extrude
    body = Cylinder(28, 12) + Pos((reach - 15) / 2, 0, 0) * Box(reach - 15, 30, 12) + Pos(reach - 15, 0, 0) * Cylinder(15, 12)
    return body - Pos(0, 0, -20) * extrude(RegularPolygon(28.8 / 2, 6, major_radius=False), 40)


def cradle(h=100.0):
    return Box(120, 8, h + 40) - Pos(0, 0, h / 2 + 20 - 10) * Box(14, 20, 20.0) - Pos(40, 0, h / 2 - h) * Rot(90, 0, 0) * Cylinder(5.5, 20) - Pos(-40, 0, h / 2 - h) * Rot(90, 0, 0) * Cylinder(5.5, 20)


def manifold(deep=15.0):
    return Box(50, 30, 30) - Pos(-7.5, 0, 0) * Rot(0, 90, 0) * Cylinder(5, 35) - Pos(0, 0, 15 - deep / 2) * Cylinder(3, deep)


def rows(p, *fs):
    r = J.fact_rows(p.solid(), {"schema": "phlasma.facts/1", "facts": list(fs)})
    return [x["name"] for x in r if not x["ok"]]


@pytest.mark.parametrize("turn", [False, True])
@pytest.mark.parametrize("right,wrong,fact", [
    (keyhole(), keyhole(d=10), dict(fact="holes", count=1, d_mm=12, through=True)),
    (keyhole(slot=False), keyhole(d=5), dict(fact="holes", count=1, d_mm=12, through=True)),
    (shaft(), shaft(n=3), dict(fact="slot", count=2, w_mm=3)),
    (shaft(), shaft(w=4), dict(fact="slot", count=2, w_mm=3)),
    (sleeve(), sleeve(w=2.5), dict(fact="slot", count=1, w_mm=1.5)),
    (double_d(), double_d(d=24), dict(fact="bore", d_mm=20)),
    (double_d(), double_d(off=50), {"fact": "distance", "mm": 60, "from": "hole d=9", "to": "bore"}),
])
def test_shape(right, wrong, fact, turn):
    T = TURN if turn else Pos(0, 0, 0)
    assert not rows(T * right, fact)
    assert rows(T * wrong, fact)


INTO = dict(fact="holes", count=1, d_mm=6, through=False, quote="6 mm hole from the top face down into it")


@pytest.mark.parametrize("turn", [False, True])
@pytest.mark.parametrize("right,wrong,facts", [
    (spanner(), spanner(reach=290), [{"fact": "distance", "mm": 300, "from": "bore", "to": "edge"}]),
    (cradle(), cradle(h=95), [{"fact": "distance", "mm": 100, "from": "slot", "to": "hole d=11", "quote": "Floor of the slot is 100 mm above the centre line of the holes"}]),
    (manifold(), manifold(deep=30), [INTO]),
])
def test_what_the_fifth_blind_set_refused(right, wrong, facts, turn):
    T = TURN if turn else Pos(0, 0, 0)
    assert not rows(T * right, *facts)
    assert rows(T * wrong, *facts)


def test_a_hole_that_ends_in_another_is_blind_only_where_the_words_say_so():
    assert rows(manifold(), {**INTO, "quote": "a blind 6 mm hole"})


def test_a_tube_keeps_the_square_corners_it_is_sold_with():
    spec = lambda text: {"text": text, "material": "6061_T6", "solid": [], "interfaces": [], "loads": []}
    from phlasma.request import matdb
    from phlasma.request.measure import Measured
    tube = Measured((Box(300, 40, 20) - Box(400, 36, 16)).solid())
    blind = Measured((Box(300, 40, 20) - Pos(50, 0, 0) * Box(300, 36, 16)).solid())          # a cavity that stops inside did not come with the tube
    mat = matdb.get("6061_T6")
    for M in (tube, blind):
        M._mw = M.min_wall()
    corners = lambda M, t: [r["ok"] for r in J._make_rows(M, mat, {**spec(t), "process": "cnc"}, {})[1] if "inside corners" in r["name"]]
    assert corners(tube, "arm from 40 x 20 x 2 box tube") == [True] and corners(tube, "hollow arm") == [False] and corners(blind, "arm from box tube") == [False]


M6 = dict(fact="holes", count=1, screw="M6", thread="M6", quote="an M6 threaded hole")
ARM = {"fact": "distance", "mm": 80, "from": "bore", "to": "hole M6"}
LIP = dict(fact="edge", mm=20, quote="with a 20 mm lip up")
TWO = [dict(fact="holes", count=8, screw="M4"), dict(fact="spacing", screw="M4", pattern="rect", dx=200, dy=100), dict(fact="spacing", screw="M4", pattern="rect", dx=75, dy=75)]


@pytest.mark.parametrize("turn", [False, True])
@pytest.mark.parametrize("right,wrong,facts", [
    (tapped(), tapped(off=79), [M6, ARM]), (tapped(), tapped(off=79), [{**ARM, "to": "threaded hole M6"}]),
    (knob(), knob(deep=5), [dict(fact="pocket", depth_mm=6)]), (knob(), knob(deep=7), [dict(fact="pocket", depth_mm=6)]), (knob(), knob(deep=25), [dict(fact="pocket", depth_mm=6)]),
    (tray(), tray(lip=23), [LIP]), (tray(), tray(lip=17), [LIP]),
    (adapter(), adapter(b=80), TWO), (adapter(), adapter(a=190), TWO),
])
def test_what_the_fourth_blind_set_refused(right, wrong, facts, turn):
    T = TURN if turn else Pos(0, 0, 0)
    assert not rows(T * right, *facts)
    assert rows(T * wrong, *facts)


def test_a_clearance_hole_is_not_the_threaded_hole_of_a_distance():
    p = Box(200, 20, 6) - Pos(-60, 0, 0) * Cylinder(5, 20) - Pos(20, 0, 0) * Cylinder(3.3, 20)
    assert not rows(p, {**ARM}) and rows(p, {**ARM, "to": "threaded hole M6"}) and len(rows(p, M6, ARM)) == 2


def test_the_round_end_of_a_slot_is_not_a_hole():
    p = Box(80, 30, 2) - Box(20, 6, 9) - Pos(10, 0, 0) * Cylinder(3, 9) - Pos(-10, 0, 0) * Cylinder(3, 9)
    assert rows(p, dict(fact="holes", count=1, d_mm=6))


def test_a_blind_keyhole_does_not_go_through():
    p = Box(80, 30, 6) - Pos(-10, 0, 2) * Cylinder(6, 4) - Pos(0, 0, 2) * Box(20, 5, 4)
    assert rows(p, dict(fact="holes", count=1, d_mm=12, through=True)) and not rows(p, dict(fact="holes", count=1, d_mm=12, through=False))


def test_load_directions():
    import numpy as np
    way = lambda f, r, n, w: C._way({"F": np.array(f, float), "r": np.array(r, float), "n": np.array(n, float)}, w)
    assert way([0, 0, 5], [50, 0, 0], [0, 0, -1], "up") and not way([0, 0, -5], [50, 0, 0], [0, 0, -1], "up")
    assert way([3, 3, 0], [0, 0, 40], [0, 0, -1], "horizontal") and not way([0, 0, 5], [0, 0, 40], [0, 0, -1], "horizontal") and not way([3, 0, 3], [0, 0, 40], [0, 0, -1], "horizontal")
    assert way([0, 0, -5], [0, 0, 0], [0, 0, -1], "across")          # bolted down all round the load
    assert way([0, 0, -5], [0, 0, 40], [0, 0, -1], "across") is False          # along a post: still wrong
    arms = {"F": np.array([0, 0, -5.0]), "r": np.array([0, 0, 4.0]), "n": np.array([0, 0, -1.0])}
    assert C._way({**arms, "around": 80.0}, "across") and not C._way({**arms, "around": 2.0}, "across")          # a star held at its tips, and a stud
    assert set(F.DIRECTIONS) == {"down", "up", "horizontal", "along", "across", "pull", "any"}


@pytest.mark.parametrize("text,sheet", [("a shelf arm whose tip may bend 2 mm at most", False), ("it must not bend", False), ("bracket with a 90 degree bend", True), ("one bend, 2 mm steel", True), ("bent from 2 mm steel", True)])
def test_bend_as_a_process(text, sheet):
    import re
    assert any(re.search(p, text) for p, k in F.PROCESS if k == "sheet") == sheet


def test_components_of_a_slanted_load_need_no_source():
    from phlasma.request import schema as S
    q = S.readings("a plate that takes 4 kN at the corner")
    s = {"loads": [{"force_n": [4000 * 0.866025, 2000, 0]}, {"force_n": [4000 * 0.9, 2000, 0]}, {"force_n": [3464.1, 0, 0]}]}
    assert S._component(s, "loads.0.force_n", q)
    assert not S._component(s, "loads.1.force_n", q)          # its size is 4118 N, which nobody asked for
    assert not S._component(s, "loads.2.force_n", q) and not S._component(s, "limits.max_mass_g", q)


@pytest.mark.parametrize("name,used,ok", [("cut from sheet stock", "laser", True), ("cut out of plate", "cnc", True), ("cut out of plate", "fdm", False), ("laser cut", "cnc", False), ("waterjet cut", "laser", True)])
def test_cut_without_saying_how(name, used, ok):
    from phlasma.request.factcheck import PROCESS_WORDS
    import re
    assert (used in [p for pat, ps in PROCESS_WORDS for p in ps if re.search(pat, name)]) == ok
