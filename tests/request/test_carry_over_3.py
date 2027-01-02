"""Causes behind the misses of the sixth unseen set: each is a right part our own checks refused, or words they misread"""
import numpy as np
import pytest

pytest.importorskip("build123d")
from build123d import Align, Box, Cylinder, Pos, Rot  # noqa: E402

from phlasma.cad import features as FT  # noqa: E402
from phlasma.request import facts as F, schema as S  # noqa: E402
from phlasma.request.factcheck import fact_rows  # noqa: E402
from phlasma.request.measure import Measured  # noqa: E402

LOW = (Align.MIN, Align.CENTER, Align.MIN)


def rows(solid, *fs):
    return fact_rows(solid, {"schema": F.SCHEMA, "facts": [dict(f) for f in fs]})


def ok(solid, f):
    r = rows(solid, f)
    return bool(r) and all(x["ok"] for x in r)


@pytest.mark.parametrize("text, band", [
    ("Lump of steel for my belt, 2 kg give or take 50 g. no bigger than 5 x 4 in", (1950, 2050)), ("a bracket that holds 2 kg give or take 50 g", None), ("a stand for a load of 20 kg, give or take 1 kg", None)])
def test_a_mass_with_a_play(text, band):
    assert S.mass_band(text) == band


def test_words_for_one_inch_and_in_as_a_word():
    assert any(abs(t["v"] - 25.4) < 1e-6 for t in S.readings("a wedge 8 in wide, the last inch at the top is flat") if t["k"] == "L" and "inch" in t["raw"] or t["raw"] == "last inch")
    t = next(t for t in S.readings("four 5.5 mm holes, 80 mm across the width and 60 in depth") if t["raw"].startswith("60"))
    assert 60 in t["vals"]
    t = next(t for t in S.readings("a 4 mm plate, 60 in long") if t["raw"].startswith("60"))
    assert 60 not in t["vals"]


def test_none_of_a_thing_is_listed_as_not_checked():
    f = F.validate({"schema": F.SCHEMA, "facts": [{"fact": "holes", "quote": "no holes", "count": 0}, {"fact": "size", "quote": "6 mm high", "mm": 6}]}, "a pan 6 mm high, no holes")
    assert len(f["facts"]) == 1 and f["unmeasured"][0]["quote"] == "no holes"


def test_a_slot_that_starts_somewhere():
    bar = Box(300, 20, 20, align=LOW) - Pos(76, 0, 10) * Box(12, 30, 20, align=LOW)
    f = {"fact": "distance", "mm": 76, "from": "slot", "to": "edge"}
    assert ok(bar, {**f, "quote": "a slot starting 76 from one end"}) and not ok(bar, {**f, "quote": "a slot 76 from one end"})
    assert ok(bar, {**f, "mm": 82, "quote": "a slot 82 from one end"}) and not ok(bar, {**f, "mm": 70, "quote": "a slot starting 70 from one end"})


def test_a_numbered_screw_in_a_distance():
    plate = Box(254, 25.4, 6, align=LOW) - Pos(25.4, 0, 3) * Cylinder(2.25, 20) - Pos(228.6, 0, 3) * Cylinder(2.25, 20)
    f = {"fact": "distance", "quote": "two holes for #8 screws, 1 in from each end", "from": "hole #8", "to": "edge"}
    assert ok(plate, {**f, "mm": 25.4}) and not ok(plate, {**f, "mm": 30})


def test_a_pocket_with_a_finger_notch():
    from build123d import fillet
    from build123d import Axis
    hole = Pos(0, 0, 12) * Box(206, 80, 30, align=(Align.CENTER, Align.CENTER, Align.MIN))
    hole = fillet(hole.edges().filter_by(Axis.Z), 3)
    block = Box(240, 100, 25, align=(Align.CENTER, Align.CENTER, Align.MIN)) - hole - Pos(0, -45, 12) * Box(25, 30, 30, align=(Align.CENTER, Align.CENTER, Align.MIN))
    f = {"fact": "pocket", "quote": "pocket 206 x 80 and 13 deep", "w_mm": 80, "l_mm": 206, "depth_mm": 13}
    assert ok(block, f) and not ok(block, {**f, "l_mm": 200}) and not ok(block, {**f, "w_mm": 77})


def test_the_legs_of_a_wide_angle():
    a = FT.build({"params": {}, "features": [{"id": "s", "type": "prism", "normal": "y", "from": 0, "depth": 50, "points": [
        [0, 0, 6], [60, 0], [60, 3], ["3/tand(67.5)", 3, 3], ["60*cosd(135)+3*sind(135)", "60*sind(135)-3*cosd(135)"], ["60*cosd(135)", "60*sind(135)"]]}]})["solid"]
    f = {"fact": "distance", "quote": "each leg 60 long", "from": "edge", "to": "edge"}
    assert ok(a, {**f, "mm": 60}) and not ok(a, {**f, "mm": 65})


def test_a_groove_with_rounded_corners_is_a_groove():
    ring = FT.build({"params": {}, "features": [{"id": "r", "type": "cylinder", "base": [0, 0, 0], "axis": "+z", "d": 65, "length": 14}, {"id": "b", "type": "hole_at", "at": [0, 0, 14], "axis": "-z", "d": 50, "through": True},
        {"id": "g", "type": "revolve", "mode": "cut", "axis": "z", "at": [0, 0, 0], "profile": [[30, 4, 0.5], [34, 4], [34, 10], [30, 10, 0.5]]}]})["solid"]
    f = {"fact": "slot", "quote": "a groove 6 wide", "count": 1}
    assert ok(ring, {**f, "w_mm": 6}) and not ok(ring, {**f, "w_mm": 5}) and not ok(ring, {**f, "w_mm": 6, "count": 2})


def test_radial_holes_a_third_of_a_turn_apart():
    spec = {"params": {}, "features": [{"id": "r", "type": "cylinder", "base": [0, 0, 0], "axis": "+z", "d": 114, "length": 10}, {"id": "b", "type": "hole_at", "at": [0, 0, 10], "axis": "-z", "d": 95, "through": True},
        {"id": "h", "type": "hole_at", "at": [57, 0, 5], "axis": "-x", "d": 2.5, "depth": 10.5}, {"id": "hs", "type": "pattern_circular", "of": "h", "axis": "z", "at": [0, 0, 0], "count": 3}]}
    ring = FT.build(spec)["solid"]          # the kernel's volume of one of the three differs by 2 %
    assert len(Measured(ring).holes()) == 4
    f = {"fact": "angle", "quote": "three holes 120 degrees apart"}
    assert ok(ring, {**f, "deg": 120}) and not ok(ring, {**f, "deg": 100})
    spec["features"][3]["at"] = [0, 0.4, 0]          # copies a little shallower or deeper in the ring than the first, by more than a thousandth and less than 3 %: still said
    assert not FT.build(spec)["ok"]
    spec["features"][3]["at"] = [0, 25, 0]          # a ring of holes off the centre: copies that run off
    assert not FT.build(spec)["ok"]


def test_holes_in_line_in_the_two_cheeks_of_a_fork():
    fork = Box(60, 50, 20, align=LOW) - Pos(-1, 0, -1) * Box(45, 32, 30, align=LOW) - Pos(20, 0, 10) * Rot(90, 0, 0) * Cylinder(3.3, 80)
    M = Measured(fork)
    hs = [h for h in M.holes()]
    assert len(hs) == 2
    for n in (np.array([0, 1.0, 0]), np.array([0, -1.0, 0])):
        assert sorted(round(M.mouth(h, n), 3) for h in hs) == [-16, 25]
    stepped = Box(40, 40, 20, align=LOW) - Pos(20, 0, 10) * Cylinder(3, 40) - Pos(20, 0, 15) * Cylinder(6, 5, align=(Align.CENTER, Align.CENTER, Align.MIN))
    M = Measured(stepped)
    assert [round(M.mouth(h, np.array([0, 0, 1.0])), 3) for h in M.holes()] == [20, 20]


def test_a_thin_round_rim_is_as_thick_as_it_is():
    """the facets of an 80 mm rim made 0.8 mm read 0.72"""
    pan = FT.build({"params": {}, "features": [{"id": "p", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[0, 0], [40, 0], [40, 6], [39.2, 6], [39.2, 0.8, 0.5], [0, 0.8]]}]})["solid"]
    assert Measured(pan).min_wall()[0] == pytest.approx(0.8, abs=2e-3)


@pytest.mark.parametrize("rise", [20, 60])
def test_a_throat_and_its_mouth_are_one_opening(rise):
    """a hook whose throat is no deeper than it is wide: both ends of the throat lie near the mouth"""
    hull = lambda i, cs, **k: {"id": i, "type": "hull_prism", "normal": "y", "circles": cs, "from": -1 if k else 0, "depth": 12 if k else 10, **k}
    hook = FT.build({"params": {}, "features": [hull("p", [[0, 0, 40], [0, rise - 67, 85], [0, -67, 85]]), hull("t", [[0, -67, 25], [0, rise - 67, 25]], mode="cut"), hull("m", [[0, rise - 67, 25], [80, rise - 67, 25]], mode="cut")]})["solid"]
    f = {"fact": "slot", "quote": "opening 25 mm wide", "w_mm": 25}
    assert ok(hook, {**f, "count": 1}) and not ok(hook, {**f, "count": 3})
    cross = Box(100, 100, 5) - Box(60, 10, 9) - Box(10, 60, 9)
    assert not ok(cross, {**f, "w_mm": 10, "count": 1})
