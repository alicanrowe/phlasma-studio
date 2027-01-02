

from phlasma.request import factcheck as F  # noqa: E402


def _seen(part, *facts, text=""):
    return [r["ok"] for r in F.fact_rows(part, {"facts": list(facts)}, {"text": text})]


def test_centred_is_measured():
    from build123d import Box, Cylinder, Pos
    b, hole = Box(120, 60, 40), lambda x, y, d=10: Pos(x, y, 0) * Cylinder(d / 2, 40)
    C = lambda what, on="one", quote="centred": {"fact": "centred", "what": what, "on": on, "quote": quote}
    assert _seen(b - hole(0, 0), C("hole d=10", "both")) == [True] and _seen(b - hole(20, 0), C("hole d=10", "both")) == [False]
    assert _seen(b - hole(20, 0), C("hole d=10")) == [True] and _seen(b - hole(20, 7), C("hole d=10")) == [False]
    assert _seen(b - hole(-30, 4, 5) - hole(30, 4, 5), C("holes d=5", quote="two holes down the middle")) == [False]
    assert _seen(b - hole(-30, 0, 5) - hole(10, 0, 5), C("holes d=5", quote="two holes down the middle")) == [True]
    assert _seen(b - Pos(50, 0, 0) * Box(40, 6, 50), C("slot")) == [True] and _seen(b - Pos(50, 5, 0) * Box(40, 6, 50), C("slot")) == [False]
    assert _seen(b - Pos(9, 0, 0) * Box(40, 6, 50), C("slot", "both")) == [False]


def test_open_round_grooves_and_pegs_side_by_side():
    from build123d import Box, Cylinder, Pos, Rot
    g = Box(120, 60, 40)
    for x in (-35, 35):
        g -= Pos(x, 0, 20) * Rot(90, 0, 0) * Cylinder(4, 60)
    slot = {"fact": "slot", "count": 2, "w_mm": 8, "quote": "two 8 mm half round grooves"}
    assert _seen(g, slot, {"fact": "pocket", "depth_mm": 4, "quote": "4 deep"}) == [True, True]
    assert _seen(g, {**slot, "count": 3}) == [False] and _seen(g, {**slot, "w_mm": 10}) == [False] and _seen(g, {"fact": "pocket", "depth_mm": 6, "quote": "6 deep"}) == [False]
    rack = Box(120, 60, 10)
    for x in (-20, 20):
        rack += Pos(x, 0, 30) * Cylinder(10, 50)
    gap = {"fact": "slot", "count": 1, "w_mm": 20, "quote": "20 mm of space between them"}
    assert _seen(rack, gap) == [True] and _seen(rack, {**gap, "w_mm": 24}) == [False]


def test_a_load_that_goes_both_ways_is_found_both_ways():
    """two numpy truths add up to one, so the first load of the right size was taken whatever its direction"""
    from build123d import Box
    spec = {"text": "300 N up and down", "interfaces": [{"id": "m", "role": "fixed", "kind": "pad", "normal": "-z", "at": [0, 0, 0], "w_mm": 40, "h_mm": 40}, {"id": "l", "role": "load", "kind": "pad", "normal": "+z", "at": [0, 0, 40], "w_mm": 10, "h_mm": 10}],
            "loads": [{"on": "l", "force_n": [0, 0, 300], "case": "up"}, {"on": "l", "force_n": [0, 0, -300], "case": "down"}]}
    L = lambda way: {"fact": "load", "force_n": 300, "direction": way, "quote": "300 N up and down"}
    for loads, want in ((spec["loads"], True), (spec["loads"][:1], False)):
        r = [x for x in F.fact_rows(Box(40, 40, 80), {"facts": [L("down")]}, {**spec, "loads": loads}) if "direction" in x["name"]]
        assert r and r[0]["ok"] is want


def test_grooves_for_a_tube_are_found_spaced_and_centred():
    from build123d import Box, Cylinder, Pos, Rot
    def jig(shift=0.0, pitch=25):
        g = Box(150, 40, 18)
        for k in range(-2, 2):
            g -= Pos((k + 0.5) * pitch + shift, 0, 9) * Rot(90, 0, 0) * Cylinder(4.1, 40)
        return g
    q = "four half round grooves across the top for 8 mm tubes"
    facts = ({"fact": "slot", "count": 4, "w_mm": 8, "quote": q}, {"fact": "spacing", "mm": 25, "pattern": "row", "quote": "25 mm pitch"}, {"fact": "centred", "what": "slot", "on": "one", "quote": q + ", centred"})
    assert _seen(jig(), *facts) == [True, True, True]
    assert _seen(jig(shift=3), *facts) == [True, True, False]
    assert _seen(jig(pitch=24), *facts) == [True, False, True]


def test_round_ends_do_not_shift_the_middle_and_pegs_have_air_between():
    from build123d import Cylinder, Pos
    for off, want in ((0, True), (0.4, False)):
        disc = Cylinder(152.4, 6.35)
        for x in (-127, 127):
            disc -= Pos(x, off, 0) * Cylinder(4.7625, 6.35)
        assert _seen(disc, {"fact": "centred", "what": "hole d=9.525", "on": "both", "quote": "two 3/8 pin holes centered on it"}) == [want]
    from build123d import Box
    rack = Box(120, 60, 10) + Pos(-35, 0, 30) * Cylinder(12.7, 50) + Pos(35, 0, 30) * Cylinder(12.7, 50)
    D = lambda mm: {"fact": "distance", "mm": mm, "from": "face", "to": "face", "quote": "of space between them"}
    assert _seen(rack, D(44.6)) == [True] and _seen(rack, D(53)) == [False]


def test_a_square_socket_has_play_for_its_drive():
    from build123d import Box, Cylinder, Pos
    S = lambda w, d=16: Cylinder(13, 40) - Pos(0, 0, 20 - d / 2) * Box(w, w, d)
    f = {"fact": "pocket", "w_mm": 12.7, "l_mm": 12.7, "depth_mm": 16, "quote": "a 1/2 inch square socket in it, 16 mm deep"}
    assert [_seen(S(*a), f)[0] for a in ((12.9,), (12.7,), (12.4,), (13.5,), (12.9, 14))] == [True, True, False, False, False]


def test_right_parts_of_set_8_the_check_could_not_measure():
    import math
    from build123d import Box, BuildPart, Cylinder, Pos, Rot, Sphere
    ball = Sphere(23.8) & Pos(0, 0, 3) * Box(60, 60, 47.6)
    D = lambda d, **k: {"fact": "outer_d", "d_mm": d, "quote": f"{d} diameter", **k}
    assert _seen(ball, D(47.6)) == [True] and _seen(ball, D(45)) == [False]
    bush = Cylinder(11, 12) - (Cylinder(12, 3) - Cylinder(8, 3)) - Cylinder(4.5, 12)
    assert _seen(bush, D(22, length_mm=12), text="22 OD, 12 long, groove round the middle 3 wide") == [True, True]
    assert _seen(bush, D(22, length_mm=12), text="22 OD, 12 long") == [True, False]
    cope = Cylinder(16, 50) - Pos(0, 0, 38 - 25 + 25) * Rot(0, 90, 0) * Cylinder(25, 60)          # the lowest line of the saddle is 38 up from the flat end
    low = lambda mm: {"fact": "distance", "mm": mm, "from": "face", "to": "slot", "quote": "from the flat to the lowest point of the cope"}
    assert _seen(cope, low(38)) == [True] and _seen(cope, low(40)) == [False]
    beam = Box(120, 20, 20) - Box(20, 20, 4)
    for x in (-10, 10):
        beam -= Pos(x, 0, 0) * Rot(90, 0, 0) * Cylinder(7, 20)
    two = lambda mm: {"fact": "spacing", "mm": mm, "d_mm": 14, "pattern": "pair", "quote": "two 14 mm bores, 20 apart"}
    assert _seen(beam, two(20), {"fact": "centred", "what": "holes d=14", "on": "both", "quote": "in the middle"}) == [True, True] and _seen(beam, two(22)) == [False]
    half = (Cylinder(100, 20) - Cylinder(46, 20)) & Pos(0, 100, 0) * Box(200, 200, 20)
    for a, n in ((22.5, 0), (67.5, 1), (112.5, 2), (157.5, 3)):
        half -= Pos(80 * math.cos(math.radians(a)), 80 * math.sin(math.radians(a)), 0) * Cylinder(9, 20)
    ring = [{"fact": "holes", "count": 4, "d_mm": 18, "quote": "four 18 mm holes"}, {"fact": "spacing", "d_mm": 18, "pattern": "circle", "bcd_mm": 160, "quote": "on the 160 pitch circle"}, {"fact": "angle", "deg": 22.5, "quote": "the outer ones 22.5 deg up from the parting face"}]
    assert _seen(half, *ring, text="one half of a split ring") == [True] * 3
    assert _seen(half, *ring[:2], text="a ring") == [True, False]
    plate = Box(50, 50, 10)
    for x in (-15, 15):
        plate -= Pos(x, 0, 0) * Cylinder(6.45, 10)
    pin = lambda q: {"fact": "holes", "count": 2, "d_mm": 12.7, "quote": q}
    assert _seen(plate, pin("two 1/2 in holes for the hitch pin")) == [True]
    assert _seen(plate, pin("two 1/2 in holes")) == _seen(plate, pin("two 1/2 in rope holes")) == [False]          # a size said of the hole is the hole's


def test_ten_thirty_two_is_a_number_ten_screw():
    assert F.screw_range("10-32")[2].startswith("#10") and F.screw_range("10-32")[0] < 5.2 < F.screw_range("10-32")[1]
    assert F.screw_range("1-8", True)[0] > 20


def test_a_process_that_is_only_allowed_is_no_demand():
    from build123d import Box
    f = lambda q: {"fact": "process", "name": "wire EDM", "quote": q}
    assert _seen(Box(10, 10, 2), f("wire EDM is fine")) == [True] and _seen(Box(10, 10, 2), f("wire EDM please")) == [False]


def test_a_play_in_weight_may_be_spelt_out():
    from phlasma.request import schema as S
    assert S.mass_band("Mass 2 kg, one percent either way.") == (1980, 2020)
