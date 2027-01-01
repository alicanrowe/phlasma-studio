"""Arc outlines, tilted sketches, draft, revolve, loft and named edges in feature histories, each against a closed form worked out here, and each refusing what it cannot make."""
import copy
import math

import pytest

pytest.importorskip("build123d")
from phlasma.cad import features as F
from phlasma.cad import features_ext as X
from tests.breakit.cases_cadtests import BOX, OUT, T30, frustum, loft, obround, rect, sk, tilted

PI = math.pi


def vol(features, **params):
    r = F.build({"features": copy.deepcopy(features), "params": params})
    assert r["ok"], r["error"]
    return r["solid"].volume


def err(features):
    r = F.build({"features": copy.deepcopy(features)})
    assert not r["ok"]
    return r["error"]


def fil(r, *edges, t="fillet"):
    return {"id": "dress", "type": t, "edges": list(edges), ("r" if t == "fillet" else "d"): r}


TOP = {"of": "base", "cap": "end", "lines": ["ab"]}


def test_arc_outline_and_its_moments():
    assert vol(obround()) == pytest.approx((800 + PI * 100) * 8, rel=1e-9)
    from phlasma.cad import constraints as K
    s = K.from_job({k: v for k, v in obround()[0].items() if k in ("points", "lines", "arcs", "constraints")})
    s.solve()
    A, Sx, Sy = X.moments(X.chain(s, ["ab", "r", "cd", "l"]))
    assert (A, Sx / A) == pytest.approx((800 + PI * 100, 20)) and Sy == pytest.approx(0, abs=1e-9)
    f = obround()                            # drawn clockwise it is the same plate
    f[0]["lines"] = {"ba": ["b", "a"], "dc": ["d", "c"]}
    f[1]["outer"] = ["ba", "l", "dc", "r"]
    assert vol(f) == pytest.approx(A * 8, rel=1e-9)


def test_arc_outline_with_a_hole_and_a_parameter():
    f = obround()
    f[0]["circles"] = {"c": ["m", 4]}
    f[0]["constraints"].append({"type": "radius", "circle": "c", "r": "$r"})
    f[1]["circles"] = ["c"]
    assert vol(f, r=4) == pytest.approx((800 + PI * 84) * 8, rel=1e-9)
    assert vol(f, r=5) == pytest.approx((800 + PI * 75) * 8, rel=1e-9)


@pytest.mark.parametrize("deg", [1, 5, 20, -10])
def test_draft_straight_sides(deg):
    assert vol([BOX[0], {**BOX[1], "draft_deg": deg}]) == pytest.approx(frustum(40, 30, 10, deg), rel=1e-9)


def test_draft_round_ends_circle_and_inside_corner():
    t = math.tan(math.radians(5))
    f = obround()
    f[1]["draft_deg"] = 5                     # the offset of an obround is an obround: 40 x 2r + pi r^2 with r = 10 - z t
    h = 8
    want = 80 * (10 * h - t * h * h / 2) + PI * (100 * h - 10 * t * h * h + t * t * h ** 3 / 3)
    assert vol(f) == pytest.approx(want, rel=1e-9)
    c = [sk("s", {"m": (3, 4)}, circles={"c": ["m", 6]}), {"id": "base", "type": "extrude", "sketch": "s", "circle": "c", "depth": 10, "draft_deg": 10}]
    r = 6 - 10 * math.tan(math.radians(10))
    assert vol(c) == pytest.approx(PI * 10 / 3 * (36 + 6 * r + r * r), rel=1e-9)
    # an L: 30 x 30 less a 20 x 20 corner. Offset in by d every side stays, the inside corner included: area 500 - 120 d + 4 d^2
    L = [sk("s", {"a": (0, 0), "b": (30, 0), "c": (30, 10), "d": (10, 10), "e": (10, 30), "f": (0, 30)}, ["ab", "bc", "cd", "de", "ef", "fa"]),
         {"id": "base", "type": "extrude", "sketch": "s", "outer": ["ab", "bc", "cd", "de", "ef", "fa"], "depth": 10, "draft_deg": 5}]
    assert vol(L) == pytest.approx(10 * 500 - 120 * t * 50 + 4 * t * t * 1000 / 3, rel=1e-9)


def test_draft_refusals():
    assert "sides meet" in err([BOX[0], {**BOX[1], "draft_deg": 60}])
    assert "one side of the sketch" in err([BOX[0], {**BOX[1], "draft_deg": 5, "symmetric": True}])
    assert "not named yet" in err([BOX[0], {**BOX[1], "draft_deg": 5}, fil(1, TOP)])


def test_tilted_sketch_lands_where_it_says():
    r = F.build({"features": tilted()})
    bb = r["solid"].bounding_box()
    assert (bb.size.Y, bb.size.Z) == pytest.approx((10 * (math.sin(T30) + math.cos(T30)),) * 2)
    assert bb.min.Y == pytest.approx(-5) and bb.min.Z == pytest.approx(0, abs=1e-9)      # the top edge leans back by 10 sin 30
    assert "out of the plane" in err(tilted((0, 1, 0)))
    f = tilted()
    del f[0]["plane"]["x"]
    assert "missing ['x']" in err(f)
    f = tilted()
    f[0]["offset"] = 3
    assert "not by offset" in err(f)


def test_fillet_and_chamfer_named_edges():
    k = 1 - PI / 4
    assert vol(BOX + [fil(3, TOP)]) == pytest.approx(12000 - k * 9 * 40, rel=1e-9)
    assert vol(BOX + [fil(3, {"of": "base", "cap": "start", "lines": ["ab", "cd"]})]) == pytest.approx(12000 - 2 * k * 9 * 40, rel=1e-9)
    assert vol(BOX + [fil(4, {"of": "base", "side": ["a", "c"]})]) == pytest.approx(12000 - 2 * k * 16 * 10, rel=1e-9)
    assert vol(BOX + [fil(2, TOP, t="chamfer")]) == pytest.approx(12000 - 2 * 40, rel=1e-9)
    rim = [{"of": "base", "cap": "end", "lines": ["ab", "cd"], "arcs": ["l", "r"]}]                  # 1 x 45 all round: perimeter x 1/2 less the corner terms: 40 + 20 pi x 1/2 less pi/3
    assert vol(obround() + [fil(1, *rim, t="chamfer")]) == pytest.approx((800 + PI * 100) * 8 - (40 + PI * 10 - PI / 3), rel=1e-9)


def test_a_split_edge_is_still_found_and_a_lost_one_stops_the_rebuild():
    slot = [rect("n", 15, -1, 25, 31, offset=5), {"id": "slot", "type": "extrude", "sketch": "n", "outer": OUT, "depth": 6, "mode": "cut"}]
    r = F.build({"features": BOX + slot + [fil(1, TOP)]})
    assert r["ok"] and r["history"][-1]["edges"] == 2 and r["history"][-1]["edge_length_mm"] == pytest.approx(30)
    assert r["solid"].volume == pytest.approx(12000 - 10 * 30 * 5 - (1 - PI / 4) * 30, rel=1e-9)
    step = [rect("n", -1, -1, 41, 5, offset=5), {"id": "step", "type": "extrude", "sketch": "n", "outer": OUT, "depth": 6, "mode": "cut"}]
    assert "no edge of the body lies there" in err(BOX + step + [fil(1, TOP)])


@pytest.mark.parametrize("edge, say", [({"of": "nope", "cap": "end", "lines": ["ab"]}, "no earlier extrude"), ({"of": "base", "cap": "top", "lines": ["ab"]}, "'start' or 'end'"), ({"of": "base", "lines": ["ab"]}, "cap or side"),
                                       ({"of": "base", "cap": "end"}, "name its lines"), ({"of": "base", "cap": "end", "line": ["ab"]}, "unknown keys"), ({"of": "base", "side": ["z"]}, "no such point")])
def test_edge_refusals(edge, say):
    assert say in err(BOX + [fil(1, edge)])


def test_revolve():
    ring = [sk("s", {"p": (0, 0), "q": (0, 1), "a": (5, 0), "b": (8, 0), "c": (8, 4), "d": (5, 4)}, ["pq", *OUT]), {"id": "base", "type": "revolve", "sketch": "s", "outer": OUT, "axis": "pq"}]
    assert vol(ring) == pytest.approx(PI * (64 - 25) * 4, rel=1e-9)
    ring[1]["angle_deg"] = 90
    assert vol(ring) == pytest.approx(PI * (64 - 25), rel=1e-9)
    ring[1]["angle_deg"] = 400
    assert "at most 360" in err(ring)
    # a groove turned into a shaft
    shaft = [sk("s", {"m": (0, 0)}, circles={"c": ["m", 8]}), {"id": "rod", "type": "extrude", "sketch": "s", "circle": "c", "depth": 20},
             sk("g", {"p": (0, 0), "q": (0, 1), "a": (6, 8), "b": (9, 8), "c": (9, 11), "d": (6, 11)}, ["pq", *OUT], plane="XZ"), {"id": "groove", "type": "revolve", "sketch": "g", "outer": OUT, "axis": "pq", "mode": "cut"}]
    r = F.build({"features": shaft})
    assert r["ok"], r["error"]
    assert r["solid"].volume == pytest.approx(PI * 64 * 20 - PI * (64 - 36) * 3, rel=1e-9)


def test_loft():
    assert vol(loft("abcd")) == pytest.approx(7000, rel=1e-9)
    c = [sk("s", {"m": (0, 0)}, circles={"c": ["m", 6]}), sk("t", {"m": (5, 0)}, circles={"c": ["m", 3]}, offset=12),
         {"id": "base", "type": "loft", "sections": [{"sketch": "s", "circle": "c"}, {"sketch": "t", "circle": "c"}]}]
    assert vol(c) == pytest.approx(PI * 12 / 3 * (36 + 18 + 9), rel=1e-8)            # leaning over does not change a cone's volume
    assert "matching corners" in err(loft("cdab"))
    assert "opposite ways" in err(loft("dcba"))
    mixed = loft("abcd")
    mixed[1] = c[1]
    mixed[2] = {"id": "base", "type": "loft", "sections": [{"sketch": "s", "outer": OUT}, {"sketch": "t", "circle": "c"}]}
    assert "same kind for both" in err(mixed)


def test_a_clockwise_outline_goes_the_same_way():
    f = copy.deepcopy(BOX)
    f[0]["lines"] = {n: v[::-1] for n, v in f[0]["lines"].items()}
    f[1]["outer"] = OUT[::-1]
    bb = F.build({"features": f})["solid"].bounding_box()
    assert (bb.min.Z, bb.max.Z) == pytest.approx((0, 10), abs=1e-6)


def test_an_outline_that_crosses_itself_is_refused():
    bow = [sk("s", {"a": (0, 0), "b": (10, 10), "c": (10, 0), "d": (0, 10)}, OUT), {"id": "base", "type": "extrude", "sketch": "s", "outer": OUT, "depth": 5}]
    assert "crosses itself" in err(bow)


def test_turns_in_a_build_tree_follow_the_turned_axes():
    """brep "rot": X, then the turned Y, then the twice-turned Z. About fixed axes that is Z first: a 1 x 2 x 3 box turned [90, 0, 90] is 2 x 3 x 1"""
    from phlasma.cad import brep
    s = brep.build({"prim": "box", "size": [1, 2, 3], "rot": [90, 0, 90]}).bounding_box().size
    assert (s.X, s.Y, s.Z) == pytest.approx((2, 3, 1), abs=1e-6)
