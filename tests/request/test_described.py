"""synth/described.py on parts of the second development set, described by hand the way a reader would, against closed-form volumes; flat parts must be recognised and cut the right outline."""
import math
import pytest
pytest.importorskip("build123d")
from phlasma.cad import features as F
from phlasma.request import schema, synth
from phlasma.request.synth import described as DS

PI = math.pi
W = {"why": "test"}


def dims(free=None, **v):
    return {**{k: {"expr": x} if isinstance(x, str) else {"value": x, **W} for k, x in v.items()}, **{k: {"free": r, **W} for k, r in (free or {}).items()}}


def spec(solid, d=None, **k):
    s = {"material": "6061_T6", "dims": d or {}, "solid": [{**f, **W} for f in solid], **k}
    return schema.validate(s)


def made(solid, d=None, at=None, **k):
    s = spec(solid, d, **k)
    assert DS.match(s) is None, DS.match(s)
    c, = DS.make(s)
    assert c in synth.candidates(s)
    r = F.build(c["design"], at, fast=True)
    assert r["ok"], r["error"]
    return c, r["solid"], r


def size(s):
    return [round(v, 4) for v in s.bounding_box().size]


def dxf_area(c, s, tmp_path):
    from phlasma.cad.buildable import dxf_outline
    from phlasma.request.files import flat_dxf
    a = flat_dxf(s, c["flat"]["normal"], str(tmp_path / "f.dxf"))
    assert dxf_outline(str(tmp_path / "f.dxf")).area == pytest.approx(a, rel=5e-3)
    return a


box = lambda id, lo, sz, **k: {"id": id, "type": "box", "min": lo, "size": sz, **k}
cyl = lambda id, base, ax, d, L, **k: {"id": id, "type": "cylinder", "base": base, "axis": ax, "d": d, "length": L, **k}
hole = lambda id, at, ax="-z", **k: {"id": id, "type": "hole_at", "at": at, "axis": ax, **({} if "depth" in k else {"through": True}), **k}
rect = lambda id, of, du, dv, nu=2, nv=2: {"id": id, "type": "pattern_rect", "of": of, "du": du, "dv": dv, "nu": nu, "nv": nv}
ring = lambda id, of, n, ax="z": {"id": id, "type": "pattern_circular", "of": of, "axis": ax, "at": [0, 0, 0], "count": n}


def test_h01_vesa_plate(tmp_path):
    c, s, _ = made([box("plate", [-60, -60, 0], ["w", "w", "t"]), {"id": "r", "type": "fillet", "r": 10, "edges": {"parallel": "z", "of": "plate"}}, hole("h", [-50, -50, "t"], d=4.5), rect("hs", "h", [100, 0, 0], [0, 100, 0]),
                    hole("cable", [0, 0, "t"], d=35)], dims(w=120, t=4), process="laser")
    area = 120 * 120 - (4 - PI) * 100 - 4 * PI * 2.25 ** 2 - PI * 17.5 ** 2
    assert c["flat"] == {"normal": "z", "thickness": "t"} and c["walls"] == ["t"]
    assert s.volume == pytest.approx(4 * area, rel=1e-6) and dxf_area(c, s, tmp_path) == pytest.approx(area, rel=1e-6)


def test_h04_hex_coupling_nut():
    c, s, r = made([{"id": "hex", "type": "regular_prism", "n": 6, "across_flats": "af", "at": [0, 0, 0], "axis": "+x", "length": 40}, hole("th", [0, 0, 0], "+x", thread="M5")], dims(af=12))
    assert s.volume == pytest.approx(40 * (6 * 36 * math.tan(PI / 6) - PI * 2.1 ** 2), rel=1e-6) and c["flat"] is None
    assert [(t["callout"], t["count"], t["major_mm"]) for t in r["threads"]] == [("M5x0.8", 1, 5.0)]


def test_h05_split_collar():
    R, r, w = 14.2875, 6.35, 10.31875
    c, s, _ = made([cyl("ring", [0, 0, 0], "+z", "od", "w"), hole("bore", [0, 0, "w"], d="id"), box("slit", [0, "-gap/2", -1], [20, "gap", 20], mode="cut"), hole("screw", ["(od + id)/4", 20, "w/2"], "-y", thread="#8-32")],
                   dims({"gap": [1, 3]}, od=2 * R, id=2 * r, w=w))
    assert c["free"] == {"gap": [1, 3]} and c["flat"] is None and size(s)[2] == pytest.approx(w, abs=1e-3)
    half = lambda q: q * math.asin(1 / q) * q + math.sqrt(q * q - 1)          # area of the strip |y| < 1, x > 0 of a circle of radius q
    assert s.volume < w * (PI * (R * R - r * r) - (half(R) - half(r))) and s.volume > 0.9 * w * (PI * (R * R - r * r) - (half(R) - half(r)))


def test_h10_robot_link_and_its_bores_are_placed_from_the_solid():
    L = [{"id": "body", "type": "hull_prism", "normal": "z", "circles": [[0, 0, "D"], ["L", 0, "D"]], "from": 0, "depth": "t"}, hole("seat", [0, 0, "t"], d=32), {"id": "seats", "type": "pattern_linear", "of": "seat", "count": 2, "step": ["L", 0, 0]}]
    c, s, _ = made(L, dims({"D": [38, 46]}, L=150, t=7), interfaces=[{"id": "b", "role": "mate", "kind": "bolt_pattern", "normal": "+z", "hole": "plain", "d_mm": 32, "count": 2, "layout": "line", "dx": 150}])
    assert s.volume == pytest.approx(7 * (PI * 21 ** 2 + 150 * 42 - 2 * PI * 256), rel=1e-6) and c["flat"]["thickness"] == "t"
    P = F.resolve(c["design"])
    assert [F._num(v, P, "") for v in c["interfaces"]["b"]["at"]] == [75, 0, 7]
    assert any(a["key"] == "interfaces.b.at" for a in c["assumed"]) and any(a["key"] == "dims.D" for a in c["assumed"])


def test_h13_lug_plate():
    c, s, _ = made([box("base", [-55, -55, 0], [110, 110, "t"]), {"id": "lug", "type": "hull_prism", "normal": "y", "circles": [[0, "t + 30", 50], [-25, "t", 0], [25, "t", 0]], "from": "-tl/2", "depth": "tl"}, hole("h", [-40, -40, "t"], d=11),
                    rect("hs", "h", [80, 0, 0], [0, 80, 0]), hole("eye", [0, "-tl/2", "t + 30"], "+y", d=25), {"id": "f", "type": "fillet", "r": 4, "edges": {"between": ["base", "lug"]}, "optional": True}],
                   dims({"t": [8, 20], "tl": [10, 25]}), at={"t": 12, "tl": 12})
    weld = 2 * 50 * (1 - PI / 4) * 16          # the two long root fillets; their ends and the two short ones add a little
    bare = 110 * 110 * 12 - 4 * PI * 5.5 ** 2 * 12 + 12 * (50 * 30 + PI * 625 / 2 - PI * 12.5 ** 2)
    assert bare + weld < s.volume < bare + 2 * weld and c["flat"] is None and {"t", "tl"} <= set(c["walls"])


def test_h15_manifold():
    a = 25.4
    c, s, r = made([box("bar", [0, 0, 0], [4 * a, a, a]), hole("gallery", [0, a / 2, a / 2], "+x", d=6.35), hole("port", [0.5 * a, a / 2, a], depth="a/2", thread="1/8 NPT"), {"id": "ports", "type": "pattern_linear", "of": "port", "count": 4, "step": [a, 0, 0]}], dims(a=a))
    assert [(t["callout"], t["count"]) for t in r["threads"]] == [("1/8-27 NPT", 4)]
    dry = 4 * a ** 3 - PI * 3.175 ** 2 * 4 * a
    assert dry - 4 * PI * 4.2164 ** 2 * a / 2 < s.volume < dry - 4 * PI * 4.2164 ** 2 * (a / 2 - 3.175)


def test_h16_gear_is_a_flat_profile(tmp_path):
    c, s, _ = made([{"id": "g", "type": "gear", "at": [0, 0, 0], "axis": "+z", "module": "m", "teeth": "z", "face": "b"}, hole("bore", [0, 0, "b"], d=10)], dims(m=2, z=24, b=12))
    from shapely.geometry import Polygon
    from phlasma.cad.gear_profile import tooth_outline
    area = Polygon(tooth_outline(2, 24, n_flank=300)).area - 25 * PI
    assert s.volume == pytest.approx(12 * area, rel=3e-4) and size(s) == [52, 52, 12] and c["flat"] == {"normal": "z", "thickness": "b"}
    assert dxf_area(c, s, tmp_path) == pytest.approx(area, rel=3e-3)


def test_h17_encoder_disc(tmp_path):
    c, s, _ = made([cyl("disc", [0, 0, 0], "+z", 60, 1.5), hole("bore", [0, 0, 1.5], d=8), {"id": "slot", "type": "hull_prism", "normal": "z", "circles": [[22, 0, 2], [27, 0, 2]], "from": 0, "depth": 1.5, "mode": "cut"}, ring("slots", "slot", 30)], process="laser")
    area = PI * (900 - 16) - 30 * (PI + 10)
    assert s.volume == pytest.approx(1.5 * area, rel=1e-6) and dxf_area(c, s, tmp_path) == pytest.approx(area, rel=1e-5)
    assert c["flat"] == {"normal": "z", "thickness": "plate_t"} and c["design"]["params"]["plate_t"] == 1.5


def test_h18_slanted_guide_hole():
    c, s, _ = made([box("b", [0, 0, 0], [50, 50, 30]), {"id": "h", "type": "hole_at", "at": [20, 25, 30], "dir": ["sind(a)", 0, "-cosd(a)"], "d": 8, "through": True}], dims(a=15))
    assert s.volume == pytest.approx(75000 - PI * 16 * 30 / math.cos(math.radians(15)), rel=1e-6) and c["flat"] is None


def test_h19_open_box():
    c, s, _ = made([box("b", [0, 0, 0], ["100 + 2*w", "60 + 2*w", "40 + w"]), box("in", ["w", "w", "w"], [100, 60, 50], mode="cut")], dims(w=2.5), process="fdm")
    assert s.volume == pytest.approx(105 * 65 * 42.5 - 240000) and c["flat"] is None and c["walls"] == ["w"]


def test_h20_folded_channel():
    c, s, _ = made([{"id": "u", "type": "prism", "normal": "x", "from": 0, "depth": 200, "points": [[0, 0], [50, 0], [50, 30], ["50 - t", 30], ["50 - t", "t"], ["t", "t"], ["t", 30], [0, 30]]}], dims(t=2), process="sheet")
    assert s.volume == pytest.approx(200 * 2 * (50 + 2 * 28)) and c["flat"] is None and c["process"] == "sheet"


def test_h23_handwheel(tmp_path):
    c, s, _ = made([cyl("disc", [0, 0, 0], "+z", 100, "t"), {"id": "gap", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[14, 0], [40, 0], [40, "t"], [14, "t"]], "mode": "cut"}, box("spoke", [13, -4, 0], [28, 8, "t"]), ring("spokes", "spoke", 5),
                    hole("bore", [0, 0, "t"], d=12), box("key", [0, -2, 0], [7.8, 4, "t"], mode="cut")], dims({"t": [8, 20]}), at={"t": 12})
    assert c["flat"] == {"normal": "z", "thickness": "t"} and size(s) == [100, 100, 12]
    strip = lambda R: 4 * math.sqrt(R * R - 16) + R * R * math.asin(4 / R)          # half a strip 8 wide from the centre out to radius R
    area = PI * (2500 - 1600 + 196 - 36) + 5 * (strip(40) - strip(14)) - (4 * 7.8 - 2 * math.sqrt(32) - 36 * math.asin(1 / 3))
    assert s.volume == pytest.approx(12 * area, rel=1e-6) and dxf_area(c, s, tmp_path) == pytest.approx(area, rel=1e-4)


def test_h24_wedge():
    c, s, _ = made([{"id": "w", "type": "prism", "normal": "y", "from": 0, "depth": 100, "points": [[0, 0], [150, 0], [150, "5 + 150*tand(15)"], [0, 5]]}])
    assert s.volume == pytest.approx(100 * (750 + 150 * 150 * math.tan(math.radians(15)) / 2), rel=1e-6)


def test_h25_french_cleat():
    c, s, _ = made([{"id": "bar", "type": "prism", "normal": "x", "from": 0, "depth": 304.8, "points": [[0, 0], ["t", 0], ["t", "h"], [0, "h - t"]]}, hole("h", [25.4, 0, "h/2 - t/2"], "+y", d=4.5, csk={"d": 8.5, "angle_deg": 82}),
                    {"id": "hs", "type": "pattern_linear", "of": "h", "count": 5, "step": [63.5, 0, 0]}], dims({"h": [35, 60]}, t=6.35), at={"h": 40})
    hk = 2 / math.tan(math.radians(41))
    one = PI * (2.25 ** 2 * (6.35 - hk) + hk * (4.25 ** 2 + 4.25 * 2.25 + 2.25 ** 2) / 3)
    assert s.volume == pytest.approx(304.8 * 6.35 * (40 - 6.35 / 2) - 5 * one, rel=1e-6) and c["flat"] is None          # the slanted lip: not one flat profile


def test_h26_grommet_h37_bushing():
    c, s, _ = made([{"id": "g", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[25, 0], [29.75, 0], [29.75, 17], [35, 17], [35, 20], [25, 20]]}])
    assert s.volume == pytest.approx(PI * (17 * (29.75 ** 2 - 625) + 3 * (35 ** 2 - 625)), rel=1e-6) and c["flat"] is None
    c, s, _ = made([cyl("body", [0, 0, 0], "+z", 16, 20), cyl("flange", [0, 0, 0], "+z", 22, 3), hole("bore", [0, 0, 20], d=12)])
    assert s.volume == pytest.approx(PI * (64 * 17 + 121 * 3 - 36 * 20), rel=1e-6)


def test_h29_comb(tmp_path):
    c, s, _ = made([box("bar", [0, 0, 0], ["5*40 + 14 + 2*e", "h", "t"]), {"id": "u", "type": "hull_prism", "normal": "z", "circles": [["e + 7", "h - 23", 14], ["e + 7", "h + 20", 14]], "from": 0, "depth": "t", "mode": "cut"},
                    {"id": "us", "type": "pattern_linear", "of": "u", "count": 6, "step": [40, 0, 0]}], dims({"h": [45, 80], "e": [10, 25]}, t=8), at={"h": 60, "e": 15}, process="laser")
    area = 244 * 60 - 6 * (14 * 23 + PI * 49 / 2)
    assert s.volume == pytest.approx(8 * area, rel=1e-6) and dxf_area(c, s, tmp_path) == pytest.approx(area, rel=1e-5) and c["flat"]["thickness"] == "t"


def test_h32_sheave_with_a_round_groove():
    f = [{"id": "s", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[6, 0], [40, 0], [40, 3.25], {"via": [35.75, 7.5], "to": [40, 11.75]}, [40, 15], [6, 15]]}]
    r = F.build({"features": f})
    a, c = PI * 4.25 ** 2 / 2, 40 - 4 * 4.25 / (3 * PI)          # the half-round groove: its area and the radius of its centroid
    assert r["ok"] and r["solid"].volume == pytest.approx(PI * (1600 - 36) * 15 - 2 * PI * c * a, rel=1e-6)


def test_h39_spanner(tmp_path):
    c, s, _ = made([cyl("head", [0, 0, 0], "+z", "D", "t"), box("handle", [0, "-b/2", 0], ["180 - D/2 - b/2", "b", "t"]), cyl("end", ["180 - D/2 - b/2", 0, 0], "+z", "b", "t"), box("jaw", [-60, -18.2, 0], [70, 36.4, "t"], mode="cut")],
                   dims({"D": [64, 84], "b": [20, 34]}, t=5), at={"D": 76, "b": 26}, process="laser")
    assert size(s)[2] == 5 and size(s)[0] == pytest.approx(180 - (38 - math.sqrt(38 ** 2 - 18.2 ** 2)), abs=1e-3)
    assert c["flat"] == {"normal": "z", "thickness": "t"} and dxf_area(c, s, tmp_path) * 5 == pytest.approx(s.volume, rel=1e-5)


def test_h43_finger_with_v_notch():
    c, s, _ = made([box("f", [0, 0, 0], [80, "h", "t"]), {"id": "v", "type": "prism", "normal": "z", "from": 0, "depth": "t", "points": [[62, "h"], [70, "h - 8"], [78, "h"]], "mode": "cut"}, hole("m", [6, "h/2", "t"], d=3.4), {"id": "ms", "type": "pattern_linear", "of": "m", "count": 2, "step": [10, 0, 0]}],
                   dims({"h": [12, 25], "t": [6, 15]}), at={"h": 20, "t": 10})
    assert s.volume == pytest.approx(10 * (1600 - 64 - 2 * PI * 1.7 ** 2), rel=1e-6)


def test_h45_shaft_with_keyway_and_end_thread():
    c, s, r = made([cyl("shaft", [0, 0, 0], "+x", 20, 200), {"id": "key", "type": "hull_prism", "normal": "z", "circles": [[5, 0, 6], [39, 0, 6]], "from": 6.5, "depth": 10, "mode": "cut"}, hole("end", [200, 0, 0], "-x", thread="M6", depth=15)])
    assert r["threads"][0]["depth_mm"] == 15 and c["flat"] is None          # a rod is not sheet, although its ends are two flat faces
    ys = [3 * (i + .5) / 4000 for i in range(4000)]
    key = 2 * sum((34 + 2 * math.sqrt(9 - y * y)) * (math.sqrt(100 - y * y) - 6.5) for y in ys) * 3 / 4000          # round-ended keyway under the shaft's curve, strip by strip
    assert s.volume == pytest.approx(PI * 100 * 200 - PI * 2.5 ** 2 * 15 - key, rel=1e-6)


# ---- refusals and placing

def test_reasons_are_given_by_name():
    assert "does not describe" in DS.match(schema.validate({"interfaces": [{"id": "a", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "screw": "M5", "count": 1}]}))
    far = [box("b", [0, 0, 0], [20, 20, 5]), hole("h", [50, 50, 5], d=5)]
    assert "feature h" in DS.match(spec(far))
    assert "laser cutting" in DS.match(spec([box("b", [0, 0, 0], [20, 20, 5]), cyl("p", [10, 10, 5], "+z", 6, 9)], process="laser"))
    plate = [box("b", [0, 0, 0], [60, 40, 5]), hole("h", [10, 20, 5], d=5.5), rect("hs", "h", [40, 0, 0], [0, 0, 0], 2, 1)]
    screws = {"id": "s", "role": "fixed", "kind": "bolt_pattern", "screw": "M5", "count": 2, "dx": 40, "layout": "line"}
    at = lambda s: [F._num(v, F.resolve(DS.make(s)[0]["design"]), "") for v in DS.make(s)[0]["interfaces"]["s"]["at"]]
    assert at(spec(plate, interfaces=[{**screws, "normal": "+z"}])) == [30, 20, 5]
    assert at(spec(plate, interfaces=[{**screws, "normal": "-z"}])) == [30, 20, 0]          # the drill comes out there
    assert "no hole" in DS.match(spec(plate, interfaces=[{**screws, "normal": "+z", "screw": "M8"}]))
    assert "no position in x, y, z" in DS.match(spec(plate, interfaces=[{"id": "p", "role": "load", "kind": "pad", "normal": "+z"}]))


def test_a_range_that_only_partly_builds_starts_where_it_does():
    s = spec([box("b", [0, 0, 0], [30, 30, 5]), box("arm", ["x", 10, 0], [20, 10, 5])], dims({"x": [20, 90]}))
    c, = DS.make(s)
    assert c["design"]["params"]["x"] < 30 and F.build(c["design"])["ok"]
