"""causes of misses found on a practice set of requests (2 Jan 2027), each with the wrong part or words that must still fail"""
import math

import pytest

pytest.importorskip("build123d")
from build123d import Box, Cone, Cylinder, Pos, Rot  # noqa: E402

from phlasma.core.jobs import BadJob  # noqa: E402
from phlasma.request import facts as F, judge as J, schema as S  # noqa: E402


def bad(p, *fs, spec=None):
    return [x["name"] for x in J.fact_rows(p.solid(), {"schema": F.SCHEMA, "facts": list(fs)}, spec) if not x["ok"]]


def curved(r=70.0, w=8.5):
    p = Pos(20, 0, 0) * Box(160, 130, 8) - Cylinder(6, 20)
    ring = Cylinder(r + w / 2, 20) - Cylinder(r - w / 2, 20)
    wedge = Pos(75, 0, 0) * Box(60, 48, 30)
    return p - (ring & wedge)


def test_a_curved_slot():
    slot, far = dict(fact="slot", count=1, w_mm=8.5, quote="Curved slot 8.5 wide"), dict(fact="distance", mm=70, **{"from": "hole d=12"}, to="slot", quote="on a 70 mm radius about the pivot")
    assert not bad(curved(), slot, far)
    assert bad(curved(w=7), slot) and bad(curved(r=66), far)


def test_taper_ends():
    f = [dict(fact="outer_d", d_mm=50), dict(fact="outer_d", d_mm=30)]
    assert not bad(Cone(25, 15, 38), *f) and bad(Cone(25, 16, 38), *f)
    assert bad(Cylinder(40, 38) - Cone(25, 15, 38), *f)          # a tapered hole is not an outside diameter


def test_grooves_side_by_side():
    block = lambda c: Box(90, 38, 19) - Pos(c / 2, 0, 9.5) * Rot(90, 0, 0) * Cylinder(13, 60) - Pos(-c / 2, 0, 9.5) * Rot(90, 0, 0) * Cylinder(13, 60)
    f = dict(fact="spacing", mm=44.45, pattern="pair", quote="two half round grooves, 1-3/4 center to center")
    assert not bad(block(44.45), f) and bad(block(42), f)
    assert bad(block(44.45), {**f, "quote": "two holes 1-3/4 apart"})


def test_one_slot_cut_in_two_by_the_bore():
    p = lambda n: Cylinder(8, 15) - Cylinder(4, 20) - Pos(0, 0, 6.5) * Box(30, 2, 2) - (Pos(0, 0, 6.5) * Box(2, 30, 2) if n > 1 else Pos(0, 0, 50) * Box(1, 1, 1))
    f = dict(fact="slot", count=1, w_mm=2, quote="a screwdriver slot straight across, 2mm wide")
    assert not bad(p(1), f) and bad(p(2), f)


def test_lowest_point_of_a_throat():
    def hook(drop):
        return Box(80, 200, 10) - Pos(0, 70, 0) * Cylinder(6.6, 30) - Pos(0, 70 - drop + 12.5, 0) * Cylinder(12.5, 30) - Pos(20, 70 - drop + 12.5 + 10, 0) * Box(65, 20, 30) - Pos(0, 70 - drop + 12.5 + 5, 0) * Box(25, 10, 30)
    f = dict(fact="distance", mm=80, **{"from": "bore"}, to="slot", quote="its lowest point sits 80 mm straight below the centre of the hole")
    assert bad(hook(74), f)


def test_small_shoulders_count_for_a_distance():
    def axle(flat):
        p = Rot(0, 90, 0) * Cylinder(10, 320)
        for s in (1, -1):
            p -= Pos(s * (160 - flat / 2), 0, 12) * Box(flat, 30, 10) + Pos(s * (160 - flat / 2), 0, -12) * Box(flat, 30, 10)
        return p
    f = dict(fact="distance", mm=15, **{"from": "face"}, to="face", quote="Last 15 mm each end milled")
    assert not bad(axle(15), f) and bad(axle(17), f)


def test_thread_depth_and_the_drill_below_it():
    p = lambda d: Box(40, 40, 60) - Pos(0, 0, 30 - d / 2) * Cylinder(3.4, d)
    f = dict(fact="holes", count=1, thread="M8", depth_mm=20, through=False)
    assert not bad(p(20), f) and not bad(p(23), f)
    assert bad(p(18), f) and bad(p(30), f)


def test_play_for_what_goes_in():
    p = lambda d: Box(300, 50, 50) - Cylinder(d / 2, 90)
    f = dict(fact="holes", count=1, d_mm=15.875, quote="5/8 hole for the hitch pin")
    assert not bad(p(16.3), f) and bad(p(17.5), f) and bad(p(15.5), f)
    assert bad(p(16.3), {**f, "quote": "5/8 hole"})


def test_rings_turned_against_each_other():
    def plate(turn):
        p = Cylinder(60, 14) - Cylinder(20, 30)
        for k in range(4):
            p -= Rot(0, 0, 90 * k) * Pos(50, 0, 0) * Cylinder(4.5, 30) + Rot(0, 0, 90 * k + turn) * Pos(37.5, 0, 0) * Cylinder(2.5, 30)
        return p
    f = dict(fact="angle", deg=45, quote="clocked 45 degrees to the first four")
    assert not bad(plate(45), f) and bad(plate(30), f)


def test_a_gap_that_straddles():
    p = Box(120, 40, 36) - Pos(0, 0, -6) * Box(60, 60, 30)
    f = dict(fact="distance", mm_min=50, mm_max=51, why="fit", **{"from": "face"}, to="face", quote="has to straddle a cable duct 50 wide")
    assert not bad(p, f) and bad(p, {**f, "quote": "takes a 50 mm bar"}) and bad(Box(120, 40, 36) - Pos(0, 0, -6) * Box(46, 60, 30), f)


@pytest.mark.parametrize("force,way,ok", [([0, 80, 0], "up", True), ([0, 0, 80], "across", True), ([0, 80, 0], "across", True), ([80, 0, 0], "across", False), ([80, 0, 0], "along", True), ([0, 0, -80], "up", False)])
def test_directions_on_a_plate_drawn_lying_down(force, way, ok):
    spec = {"interfaces": [{"id": "a", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [-50, 0, 0], "d_mm": 5.5, "count": 1, "layout": "single"}, {"id": "b", "role": "load", "kind": "bore", "normal": "+z", "at": [0, 1, 6], "d_mm": 22}],
            "loads": [{"on": "b", "force_n": force}]}
    assert (not bad(Box(150, 50, 6), dict(fact="load", force_n=80, direction=way, quote="pulls 80 N"), spec=spec)) is ok


def test_up_is_still_up_on_a_bracket():
    spec = {"interfaces": [{"id": "a", "role": "fixed", "kind": "pad", "normal": "-x", "at": [-50, 0, 0]}, {"id": "b", "role": "load", "kind": "pad", "normal": "+z", "at": [40, 0, 20]}], "loads": [{"on": "b", "force_n": [0, 80, 0]}]}
    assert bad(Box(100, 50, 40), dict(fact="load", force_n=80, direction="down", quote="carries 80 N"), spec=spec)


@pytest.mark.parametrize("text,quote,v,ok", [
    ("Scraper, 1/4 steel plate 3 wide 7 long", "3 wide", 76.2, True), ("S hook from plate, 6 in between centers", "6 in between centers", 152.4, True), ("arm, 3 wide, carries 40 lb", "3 wide", 76.2, True),
    ("Scraper, 6 mm steel plate 3 wide 7 long", "3 wide", 76.2, False), ("plate 3 wide with an M6 hole, 40 lb", "3 wide", 76.2, False), ("plate 3 wide 7 long", "3 wide", 76.2, False)])
def test_inches_without_the_word(text, quote, v, ok):
    q = S.readings(text)
    assert (S.fair(v, quote, S.spans(quote, text), q)[0] != "error") is ok


def test_inch_screws_on_an_interface():
    i = lambda **k: S._interface({"id": "a", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "count": 1, "layout": "single", **k}, 0)
    a, b = i(screw="1/4-20", hole="tapped"), i(screw="1/4", hole="clearance")
    assert a["hole"] == b["hole"] == "plain" and math.isclose(a["d_mm"], 5.1054) and 6.5 < b["d_mm"] < 7.9
    with pytest.raises(BadJob):
        i(screw="9/31", hole="clearance")


def test_special_inch_threads():
    from phlasma.cad.threads import tap_drill
    t = tap_drill("5/8-27")
    assert math.isclose(t["major_mm"], 15.875) and 14.7 < t["drill_mm"] < 15.2
    for no in ("5/8", "1/4-7", "1/4-90"):
        with pytest.raises(ValueError):
            tap_drill(no)


def test_a_fact_without_its_size_does_not_sink_the_rest():
    text = "Socket for a nut, 8 sided pocket, 80 mm outside"
    f = F.validate({"schema": F.SCHEMA, "facts": [{"fact": "across_flats", "quote": "8 sided pocket", "n": 8}, {"fact": "outer_d", "quote": "80 mm outside", "d_mm": 80}]}, text)
    assert len(f["facts"]) == 1 and f["unmeasured"][0]["quote"] == "8 sided pocket"
    with pytest.raises(BadJob):
        F.validate({"schema": F.SCHEMA, "facts": [{"fact": "load", "quote": "a load", "direction": "up"}]}, "a load")


@pytest.mark.parametrize("text, key, name, ok", [
    ("bracket in aluminium 6082", "6061_T6", None, False), ("bracket in aluminium 6082", "6082_T6", None, True), ("2024 aluminium arm", "6061_T6", None, False), ("2024 aluminium arm", None, "2024-T3", True),
    ("S275 steel plate", "A36", None, False), ("S355JR structural steel", "S355", None, True), ("17-4 stainless lever", "304_annealed", None, False), ("aluminium 2050 mm long", "6061_T6", None, True),
    ("aluminium bracket for an S355 beam", "6061_T6", None, True), ("1000 steel plates", "A36", None, True), ("6061-T6 aluminium", "6061_T6", None, True)])
def test_the_grade_beside_the_metal_decides(text, key, name, ok):
    assert F.same_material({"material": key, "material_name": name}, text.lower()) is ok


def test_a_grade_is_never_swapped_for_another():
    """a 6082 bracket came out in 6061 on the sixth unseen set: a grade has its own record or is refused"""
    from phlasma.request import matdb
    assert matdb.family("aluminium 6082-T6") == ["6082_T6"] and matdb.family("6063") == ["6063_T6"]
    assert {"6061_T6", "6082_T6"} <= set(matdb.family("3 mm aluminium plate")) and "A36" in matdb.family("mild steel")
    assert matdb.family("S275 steel") == ["S275JR"] and matdb.family("aluminium 2024")[0] == "al_2024_t3_sheet" and "6061_T6" not in matdb.family("aluminium 2024")
    for w in ("7050", "aluminium 7050", "6013 aluminium", "S690 steel", "4340 steel", "15-5 stainless", "maraging steel", "hardened steel"):
        with pytest.raises(KeyError):
            matdb.family(w)
    with pytest.raises(KeyError):
        matdb.family("unobtainium")
