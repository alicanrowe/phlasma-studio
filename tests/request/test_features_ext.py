"""sketch-free feature types against closed forms, on random sizes and all six axes; the named edge selections; and fast=True giving the same part."""
import math
import numpy as np
import pytest
pytest.importorskip("build123d")
from phlasma.cad import features as F

AX = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}
UV = {"x": (1, 2, 0), "y": (0, 2, 1), "z": (0, 1, 2)}      # CONTRACT.md face axes: indices of u, v, normal


def run(feats, fast=False, **params):
    return F.build({"params": params, "features": feats}, fast=fast)


def good(feats, **params):
    """build both ways; they must agree on the part"""
    a, b = run(feats, **params), run(feats, fast=True, **params)
    assert a["ok"], a["error"]
    assert b["ok"], b["error"]
    assert b["solid"].volume == pytest.approx(a["solid"].volume, rel=1e-9)
    assert len(b["solid"].faces()) == len(a["solid"].faces()) and len(b["solid"].edges()) == len(a["solid"].edges())
    return a["solid"], {h["id"]: h for h in a["history"]}


def bad(feats, who, words, **params):
    """both ways must fail at feature `who`, name it and say `words`"""
    for fast in (False, True):
        r = run(feats, fast=fast, **params)
        assert not r["ok"] and words in r["error"] and f"feature {who}" in r["error"], r["error"]
        assert [h["id"] for h in r["history"] if "error" in h] == [who]


def box(id="b", lo=(0, 0, 0), size=(60, 40, 10), **k):
    return {"id": id, "type": "box", "min": list(lo), "size": list(size), **k}


def bb(s):
    b = s.bounding_box()
    return [*b.min, *b.max]


def cyl_faces(s, r):
    return [f for f in s.faces() if f.geom_type.name == "CYLINDER" and abs(f.radius - r) < 1e-6]


# ---- numbers

def test_expressions_params_of_params_and_overrides():
    job = {"params": {"t": 4, "e": "$t / 2", "w": "10*t + 2*e", "lambda": 3}, "features": [box(size=["w", "max(t, 5)", "$lambda"])]}
    assert bb(F.build(job)["solid"])[3:] == pytest.approx([44, 5, 3])
    assert bb(F.build(job, {"t": 6})["solid"])[3:] == pytest.approx([66, 6, 3])
    assert bb(F.build(job, {"t": 6, "e": 1})["solid"])[3:] == pytest.approx([62, 6, 3])       # a derived dimension passed in is taken as given


@pytest.mark.parametrize("v,words", [("q + 1", "unknown parameter"), ("1/0", "cannot evaluate"), ("sqrt(0-1)", "cannot evaluate"), ("t +", "cannot evaluate"),
                                     ("__import__('os')", "cannot evaluate"), (None, "expected a number"), ("1e999", "not finite"), ("(0-1)**0.5", "expected a number")])
def test_a_bad_number_names_the_feature(v, words):
    bad([box(size=[v, 5, 5])], "b", words, t=1)


def test_a_bad_parameter_is_reported():
    r = run([box()], a="b_later", b_later=3)
    assert not r["ok"] and "parameter a" in r["error"] and r["solid"] is None


def test_sketch_numbers_take_expressions():
    sk = {"id": "s", "type": "sketch", "points": {"c": ["w/2", 0]}, "circles": {"k": ["c", "w/4"]},
          "constraints": [{"type": "fix", "p": "c", "x": "w/2", "y": 0}, {"type": "radius", "circle": "k", "r": "w/4"}]}
    s, _ = good([sk, {"id": "e", "type": "extrude", "sketch": "s", "circles": ["k"], "depth": "w - 30"}], w=40)
    assert s.volume == pytest.approx(math.pi * 100 * 10, rel=1e-6)


# ---- solids

@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("n", "xyz")
def test_prism_hull_and_revolve_follow_their_closed_forms(n, seed):
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union
    rng = np.random.default_rng(seed)
    iu, iv, iw = UV[n]
    w0, d = rng.uniform(-20, 20), rng.uniform(2, 15)
    th = np.sort(rng.uniform(0, 2 * math.pi, 7))[:: 1 if seed % 2 else -1]        # a star polygon, either winding
    pts = [[float(r * math.cos(t)), float(r * math.sin(t))] for r, t in zip(rng.uniform(5, 30, 7), th)]
    if Polygon(pts).is_valid:
        s, h = good([{"id": "p", "type": "prism", "normal": n, "points": pts, "from": w0, "depth": d}])
        assert s.volume == pytest.approx(Polygon(pts).area * d, rel=1e-6)
        b, lo, hi = bb(s), np.min(pts, 0), np.max(pts, 0)
        assert [b[iu], b[iv], b[iw], b[iu + 3], b[iv + 3], b[iw + 3]] == pytest.approx([lo[0], lo[1], w0, hi[0], hi[1], w0 + d], abs=1e-5)
    cs = [[float(a), float(b), float(c)] for a, b, c in zip(rng.uniform(-30, 30, 5), rng.uniform(-30, 30, 5), rng.choice([0, 4, 9, 20], 5))]
    s, h = good([{"id": "p", "type": "hull_prism", "normal": n, "circles": cs, "from": w0, "depth": d}])
    hull = unary_union([Point(a, b).buffer(max(c / 2, 1e-9), quad_segs=512) for a, b, c in cs]).convex_hull
    b = bb(s)
    assert s.volume == pytest.approx(hull.area * d, rel=1e-5)
    assert [b[iu], b[iv], b[iu + 3], b[iv + 3]] == pytest.approx(hull.bounds, abs=1e-3) and [b[iw], b[iw + 3]] == pytest.approx([w0, w0 + d], abs=1e-5)
    at, (r0, r1, r2), hh = rng.uniform(-9, 9, 3), np.sort(rng.uniform(2, 20, 3)), rng.uniform(3, 12)
    s, h = good([{"id": "p", "type": "revolve", "axis": n, "at": list(map(float, at)), "profile": [[r0, 0], [r2, 0], [r1, hh], [r0, hh]]}])
    assert s.volume == pytest.approx(math.pi * hh * ((r2 * r2 + r2 * r1 + r1 * r1) / 3 - r0 * r0), rel=1e-6)      # frustum less bore
    assert [bb(s)[iw], bb(s)[iw + 3]] == pytest.approx([at[iw], at[iw] + hh], abs=1e-5)


@pytest.mark.parametrize("ax", AX)
def test_cylinder_grows_along_its_axis(ax):
    s, _ = good([{"id": "c", "type": "cylinder", "base": [1, 2, 3], "axis": ax, "d": 8, "length": 20}])
    i = [abs(v) for v in AX[ax]].index(1)
    a, b = bb(s)[i], bb(s)[i + 3]
    assert [a, b] == pytest.approx([1 + i, 21 + i] if ax[0] == "+" else [1 + i - 20, 1 + i], abs=1e-6)
    assert s.volume == pytest.approx(math.pi * 16 * 20, rel=1e-9)


def test_hull_special_cases():
    assert F.hull_arcs([(0, 0, 5), (0, 0, 5), (1, 0, 2)])[1] == pytest.approx(25 * math.pi)                   # repeated and swallowed circles
    assert F.hull_arcs([(0, 0, 5), (20, 0, 5), (10, 0, 5)])[1] == pytest.approx(25 * math.pi + 200)           # in line: a slot
    assert F.hull_arcs([(0, 0, 0), (10, 0, 0), (10, 4, 0), (0, 4, 0), (5, 2, 1)])[1] == pytest.approx(40)     # sharp corners
    r, w, h = 3, 40, 20
    assert F.hull_arcs([(x, y, r) for x in (r, w - r) for y in (r, h - r)])[1] == pytest.approx(w * h - (4 - math.pi) * r * r)
    bad([{"id": "h", "type": "hull_prism", "normal": "z", "circles": [[0, 0, 0], [5, 5, 0]], "from": 0, "depth": 1}], "h", "no area")


def test_bad_solids_are_refused_by_name():
    bad([box(size=[5, 0, 5])], "b", "must be positive")
    bad([box(mode="sub")], "b", "mode must be")
    bad([box(sizes=3)], "b", "unknown key")
    bad([{"id": "b", "type": "box", "min": [0, 0, 0]}], "b", "missing 'size'")
    bad([box(mode="cut")], "b", "needs a body")
    bad([box(), box()], "b", "two features have this id")
    bad([{"id": "p", "type": "prism", "normal": "z", "points": [[0, 0], [9, 9], [9, 0], [0, 9]], "from": 0, "depth": 2}], "p", "simple closed polygon")
    bad([{"id": "r", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[-1, 0], [3, 0], [3, 3]]}], "r", "negative")
    bad([box(), {"id": "c", "type": "cylinder", "base": [0, 0, 0], "axis": "up", "d": 3, "length": 3}], "c", "axis must be one of")


def test_add_must_add_and_cut_must_remove():
    inner = box("i", (1, 1, 1), (3, 3, 3))
    bad([box(), inner], "i", "added no material")
    good([box(), {**inner, "allow_overlap": True}])
    bad([box(), box("i", (100, 0, 0), (3, 3, 3), mode="cut")], "i", "removed no material")
    bad([box(), box("i", (-1, -1, -1), (99, 99, 99), mode="cut")], "i", "removed the whole body")
    # in fast mode these share one boolean with good neighbours and must still be found
    holes = [{"id": f"h{i}", "type": "hole_at", "at": [10 + 12 * i, 20 if i != 2 else 70, 10], "axis": "-z", "d": 5, "through": True} for i in range(4)]
    bad([box(), *holes], "h2", "removed no material")
    bad([box(), box("o", (60, 0, 0)), inner, box("p", (0, 40, 0))], "i", "added no material")


# ---- holes

@pytest.mark.parametrize("ax", AX)
def test_holes_on_every_axis(ax):
    """a plate lying across the axis: through and blind, plain, counterbored and countersunk, each against its closed form and its measured place"""
    i, sg, t = [abs(v) for v in AX[ax]].index(1), sum(AX[ax]), 9.0
    o = [j for j in range(3) if j != i]
    lo, size = [-7.0, 3.0, 5.0], [0.0] * 3
    size[i], size[o[0]], size[o[1]] = t, 90.0, 30.0
    plate = box("b", lo, size)
    top = lo[i] if sg > 0 else lo[i] + t      # the face the drill enters
    R, r, cb, cs = 5.0, 2.5, {"d": 10, "depth": 3}, {"d": 10, "angle_deg": 82}
    hk = (R - r) / math.tan(math.radians(41))
    feats, want = [plate], {}
    for k, (kw, v) in enumerate([({"through": True}, math.pi * r * r * t), ({"depth": 6}, math.pi * r * r * 6),
                                 ({"through": True, "cbore": cb}, math.pi * (r * r * t + (R * R - r * r) * 3)), ({"depth": 7, "cbore": cb}, math.pi * (r * r * 7 + (R * R - r * r) * 3)),
                                 ({"through": True, "csk": cs}, math.pi * (r * r * (t - hk) + hk * (R * R + R * r + r * r) / 3)),
                                 ({"depth": 7, "csk": cs, "cbore": None}, math.pi * (r * r * (7 - hk) + hk * (R * R + R * r + r * r) / 3))]):
        at = [0.0] * 3
        at[i], at[o[0]], at[o[1]] = top, lo[o[0]] + 10 + 14 * k, lo[o[1]] + 12
        feats.append({"id": f"h{k}", "type": "hole_at", "at": at, "axis": ax, "d": 5, **kw})
        want[f"h{k}"] = (v, at)
    s, h = good(feats)
    for k, (v, at) in want.items():
        assert h[k]["delta_mm3"] == pytest.approx(-v, rel=1e-5), k
    walls = cyl_faces(s, r)
    assert len(walls) == 6
    got = sorted([round(tuple(f.axis_of_rotation.position)[j], 5) for j in o] for f in walls)
    assert np.allclose(got, sorted([at[j] for j in o] for _, at in want.values()))
    assert all(abs(abs(tuple(f.axis_of_rotation.direction)[i]) - 1) < 1e-9 for f in walls)


def test_hole_errors():
    H = {"id": "h", "type": "hole_at", "at": [20, 20, 10], "axis": "-z", "d": 5, "through": True}
    bad([box(), {**H, "axis": "+z"}], "h", "away from the body")
    bad([box(), {**H, "at": [20, 20, 5]}], "h", "starts inside the material")
    bad([box(), {**H, "depth": 4}], "h", "either depth or through")
    bad([box(), {k: v for k, v in H.items() if k != "through"}], "h", "either depth or through")
    bad([box(), {**H, "cbore": {"d": 4, "depth": 2}}], "h", "larger than the hole")
    bad([box(), {**H, "cbore": {"d": 9, "depth": 20}}], "h", "deep but the hole only")
    bad([box(), {**H, "cbore": {"d": 9}}], "h", "missing 'depth'")
    bad([box(), {**H, "csk": {"d": 9, "angle_deg": 180}}], "h", "angle_deg")
    bad([H], "h", "needs a body")
    bad([box(), {**H, "cbore": 9}], "h", "TypeError")      # malformed input is a named failure, not a crash


def test_a_hole_may_start_on_the_floor_of_a_pocket_cut_just_before():
    s, h = good([box(), box("pk", (10, 10, 6), (20, 20, 4), mode="cut"), {"id": "h", "type": "hole_at", "at": [20, 20, 6], "axis": "-z", "d": 5, "through": True}])
    assert h["h"]["delta_mm3"] == pytest.approx(-math.pi * 6.25 * 6, rel=1e-5)


# ---- patterns

def test_patterns_follow_the_count_and_land_in_place():
    hole = {"id": "h", "type": "hole_at", "at": [10, 10, 10], "axis": "-z", "d": 5, "through": True}
    s, h = good([box(), hole, {"id": "p", "type": "pattern_rect", "of": "h", "du": ["60 - 20", 0, 0], "dv": [0, 20, 0], "nu": "n", "nv": 2}], n=2)
    assert h["p"]["delta_mm3"] == pytest.approx(-3 * math.pi * 6.25 * 10, rel=1e-5) and h["p"]["copies"] == 4
    assert sorted((round(f.axis_of_rotation.position.X), round(f.axis_of_rotation.position.Y)) for f in cyl_faces(s, 2.5)) == [(10, 10), (10, 30), (50, 10), (50, 30)]
    for n in "xyz":
        iu, iv, iw = UV[n]
        at, hp = [0, 0, 0], [0, 0, 0]
        hp[iu] = 20
        disc = {"id": "d", "type": "cylinder", "base": at, "axis": "+" + n, "d": 60, "length": 5}
        s, h = good([disc, {"id": "h", "type": "hole_at", "at": hp, "axis": "+" + n, "d": 6, "through": True},
                     {"id": "p", "type": "pattern_circular", "of": "h", "axis": n, "at": [0, 0, 0], "count": 5}])
        assert h["p"]["delta_mm3"] == pytest.approx(-4 * math.pi * 9 * 5, rel=1e-5)
        cen = [tuple(f.axis_of_rotation.position) for f in cyl_faces(s, 3)]
        assert all(math.hypot(c[iu], c[iv]) == pytest.approx(20) for c in cen)
        assert sorted(round(math.degrees(math.atan2(c[iv], c[iu])) % 360) % 360 for c in cen) == [0, 72, 144, 216, 288]


def test_every_copy_must_do_something():
    hole = {"id": "h", "type": "hole_at", "at": [10, 10, 10], "axis": "-z", "d": 5, "through": True}
    bad([box(), hole, {"id": "p", "type": "pattern_rect", "of": "h", "du": [20, 0, 0], "dv": [0, 0, 0], "nu": 5, "nv": 1}], "p", "copy 4 of 5 removes no material")
    bad([box(), hole, {"id": "p", "type": "pattern_rect", "of": "h", "du": [0, 0, 0], "dv": [0, 0, 0], "nu": 2, "nv": 1}], "p", "removed no material")
    bad([box(), hole, {"id": "p", "type": "pattern_circular", "of": "h", "axis": "z", "at": [0, 0, 0], "count": 2.5}], "p", "whole number")
    bad([box(), hole, {"id": "p", "type": "pattern_circular", "of": "ghost", "axis": "z", "at": [0, 0, 0], "count": 2}], "p", "'ghost'")
    good([box(), hole, {"id": "p", "type": "pattern_rect", "of": "h", "du": [9, 0, 0], "dv": [0, 9, 0], "nu": 1, "nv": 1}])


def test_a_pattern_id_stands_for_the_original_and_its_copies():
    hole = {"id": "h", "type": "hole_at", "at": [10, 10, 10], "axis": "-z", "d": 4, "through": True}
    s, h = good([box(), hole, {"id": "row", "type": "pattern_rect", "of": "h", "du": [12, 0, 0], "dv": [0, 0, 0], "nu": 4, "nv": 1},
                 {"id": "rows", "type": "pattern_rect", "of": "row", "du": [0, 20, 0], "dv": [0, 0, 0], "nu": 2, "nv": 1},
                 {"id": "c", "type": "chamfer", "r": 0.5, "edges": {"between": ["b", "rows"]}}])
    assert len(cyl_faces(s, 2)) == 8 and h["c"]["edges"] == 16


# ---- skip_if

def test_skip_if_takes_its_dependants_with_it():
    feats = [box(), box("rib", (5, 5, 10), (40, 4, 15), skip_if="n"),
             {"id": "ribs", "type": "pattern_rect", "of": "rib", "du": [0, 12, 0], "dv": [0, 0, 0], "nu": "max(n, 1)", "nv": 1},
             {"id": "f", "type": "fillet", "r": 2, "edges": {"between": ["b", "ribs"]}}]
    s, h = good(feats, n=0)
    assert s.volume == pytest.approx(60 * 40 * 10) and all("skipped" in h[k] for k in ("rib", "ribs", "f"))
    s, h = good(feats, n=1)
    assert h["f"]["edges"] == 4
    s, h = good(feats, n=3)
    assert h["f"]["edges"] == 12
    bad([box(skip_if="zz")], "b", "unknown parameter")


# ---- edges

fil = lambda r, L: (1 - math.pi / 4) * r * r * L      # right-angle fillet, per length


@pytest.mark.parametrize("seed", range(4))
def test_fillet_and_chamfer_closed_forms(seed):
    rng = np.random.default_rng(seed)
    w, d, t, h, r = rng.uniform(40, 90), rng.uniform(20, 50), rng.uniform(4, 9), rng.uniform(20, 60), rng.uniform(1, 3.5)
    L = [box("b", (0, 0, 0), (w, d, t)), box("wall", (0, 0, 0), (t, d, h))]      # the wall runs through the plate: flush outer faces merge
    for lo, hh in ((0, h), (t, h - t)):
        f = [L[0], box("wall", (0, 0, lo), (t, d, hh))]
        s, k = good([*f, {"id": "f", "type": "fillet", "r": r, "edges": {"between": ["b", "wall"]}}])
        assert k["f"]["edges"] == (1 if lo == 0 else k["f"]["edges"]) and k["f"]["delta_mm3"] == pytest.approx(fil(r, d), rel=1e-4)
        s, k = good([*f, {"id": "c", "type": "chamfer", "r": r, "edges": {"between": ["wall", "b"]}}])
        assert k["c"]["delta_mm3"] == pytest.approx(r * r * d / 2, rel=1e-4) == k["c"]["expected_mm3"]
    s, k = good([L[0], {"id": "f", "type": "fillet", "r": r, "edges": "vertical"}])
    assert k["f"]["delta_mm3"] == pytest.approx(-4 * fil(r, t), rel=1e-4)
    for n, size in zip("xyz", (w, d, t)):
        s, k = good([L[0], {"id": "f", "type": "fillet", "r": r / 2, "edges": {"parallel": n}}])
        assert k["f"]["edges"] == 4 and k["f"]["delta_mm3"] == pytest.approx(-4 * fil(r / 2, size), rel=1e-4, abs=2e-3)
    q = r / 2      # all edges of a box: a rounded box is its core grown by a ball (Steiner): V + S q + pi q^2 (a+b+c) + 4/3 pi q^3
    a, b, c = w - 2 * q, d - 2 * q, t - 2 * q
    s, k = good([L[0], {"id": "f", "type": "fillet", "r": q, "edges": "all"}])
    assert s.volume == pytest.approx(a * b * c + 2 * q * (a * b + b * c + a * c) + math.pi * q * q * (a + b + c) + 4 / 3 * math.pi * q ** 3, rel=1e-5)


def test_between_finds_the_edges_it_names_and_no_others():
    boss = {"id": "boss", "type": "cylinder", "base": [30, 20, 10], "axis": "+z", "d": 16, "length": 12}
    bore = {"id": "bore", "type": "hole_at", "at": [30, 20, 22], "axis": "-z", "d": 6, "through": True}
    f = lambda a, b, r=1.0: {"id": "f", "type": "fillet", "r": r, "edges": {"between": [a, b]}}
    V = 2 * math.pi * ((1 - math.pi / 4) * 8 + (5 / 3 - math.pi / 2) / 2)      # Pappus: area (1 - pi/4) r^2, its first moment from the corner (5/6 - pi/4) r^3, r = 1
    s, h = good([box(), boss, bore, f("b", "boss")])
    assert h["f"]["edges"] == 1 and h["f"]["delta_mm3"] == pytest.approx(V, rel=1e-3)
    for pair, n in ((("boss", "bore"), 1), (("b", "bore"), 1)):
        s, h = good([box(), boss, bore, f(*pair)])
        assert h["f"]["edges"] == n and h["f"]["delta_mm3"] < 0
    # a hole that cuts the shared edge in two, drilled before the fillet
    wall = box("w", (0, 0, 10), (8, 40, 30))
    cut = {"id": "n", "type": "cylinder", "base": [8, 20, 5], "axis": "+z", "d": 6, "length": 20, "mode": "cut"}
    s, h = good([box(), wall, cut, f("b", "w", 2)])
    assert h["f"]["edges"] == 2
    # pocket: walls and floor are the pocket's own, the rim is shared
    pk = box("pk", (10, 10, 4), (40, 20, 6), mode="cut")
    s, h = good([box(), pk, {"id": "v", "type": "fillet", "r": 3, "edges": {"parallel": "z", "of": "pk"}}])
    assert h["v"]["edges"] == 4 and h["v"]["delta_mm3"] == pytest.approx(4 * fil(3, 6), rel=1e-4)
    s, h = good([box(), pk, f("b", "pk")])
    assert h["f"]["edges"] == 4
    bad([box(), box("o", (60, 0, 0), (9, 40, 10)), f("b", "o")], "f", "no edge matches")
    bad([box(), f("b", "ghost")], "f", "'ghost'")
    # parallel-of leaves the other features' edges alone
    s, h = good([box(), box("post", (20, 10, 10), (10, 10, 20)), {"id": "v", "type": "fillet", "r": 2, "edges": {"parallel": "z", "of": "post"}}])
    assert h["v"]["edges"] == 4 and h["v"]["delta_mm3"] == pytest.approx(-4 * fil(2, 20), rel=1e-4)


def test_blends_that_cannot_be_made():
    big = {"id": "f", "type": "fillet", "r": 50, "edges": "vertical"}
    bad([box(), big], "f", "failed")
    s, h = good([box(), {**big, "optional": True}])
    assert "optional" in h["f"]["skipped"] and s.volume == pytest.approx(24000)
    s, h = good([box(), {**big, "r": "0*2"}])
    assert h["f"]["skipped"] == "r = 0"
    bad([box(), {**big, "r": -1}], "f", "negative")
    bad([box(), {**big, "optional": True, "edges": {"paralel": "z"}}], "f", "named selections")      # optional excuses geometry, not a typo
    bad([box(), {**big, "edges": 3}], "f", "named selections")


def test_round_edges_and_seams():
    c = {"id": "c", "type": "cylinder", "base": [0, 0, 0], "axis": "+z", "d": 20, "length": 10}
    s, h = good([c, {"id": "f", "type": "chamfer", "r": 1, "edges": "all"}])
    assert h["f"]["edges"] == 2 and h["f"]["delta_mm3"] == pytest.approx(-2 * 2 * math.pi * (10 - 1 / 3) / 2, rel=1e-4)
    bad([c, {"id": "f", "type": "fillet", "r": 1, "edges": "vertical"}], "f", "no edge matches")      # the seam is not an edge


# ---- a whole bracket, rebuilt on random parameters

BRACKET = {"params": {"w": 80, "d": 50, "h": 60, "t": 6, "n": 2, "e": "1.6*6"}, "features": [
    box("base", (0, 0, 0), ("w", "d", "t")), box("wall", (0, 0, 0), ("t", "d", "h")),
    {"id": "h", "type": "hole_at", "at": ["w - e", "e", "t"], "axis": "-z", "d": 5.5, "through": True},
    {"id": "hs", "type": "pattern_rect", "of": "h", "du": ["-w/3", 0, 0], "dv": [0, "d - 2*e", 0], "nu": 2, "nv": 2},
    {"id": "k", "type": "hole_at", "at": ["t", "d/2", "h - 12"], "axis": "-x", "d": 5.5, "through": True, "csk": {"d": 11, "angle_deg": 90}},
    {"id": "rib", "type": "prism", "normal": "y", "points": [["t", "t"], ["t + 20", "t"], ["t", "t + 20"]], "from": 0, "depth": 5, "skip_if": "n"},
    {"id": "ribs", "type": "pattern_rect", "of": "rib", "du": [0, "(d - 5)/max(n - 1, 1)", 0], "dv": [0, 0, 0], "nu": "max(n, 1)", "nv": 1},
    {"id": "f", "type": "fillet", "r": 2, "edges": {"between": ["base", "wall"]}}, {"id": "r", "type": "fillet", "r": 1.5, "edges": {"parallel": "z", "of": "base"}}]}


@pytest.mark.parametrize("seed", range(6))
def test_random_brackets_build_with_the_predicted_volume(seed):
    rng = np.random.default_rng(seed)
    p = {"w": rng.uniform(60, 110), "d": rng.uniform(35, 70), "h": rng.uniform(45, 90), "t": rng.uniform(5.6, 10), "n": int(rng.integers(0, 4))}
    a, b = F.build(BRACKET, p), F.build(BRACKET, p, fast=True)
    assert a["ok"] and b["ok"], (a["error"], b["error"], p)
    assert a["solid"].volume == pytest.approx(b["solid"].volume, rel=1e-9)
    w, d, h, t, n = (p[k] for k in "wdhtn")
    hk = 2.75
    want = (w * t + (h - t) * t) * d - 4 * math.pi * 2.75 ** 2 * t - math.pi * (2.75 ** 2 * (t - hk) + hk * (5.5 ** 2 + 5.5 * 2.75 + 2.75 ** 2) / 3) + n * 200 * 5
    want += fil(2, d - 5 * n)
    got = a["solid"].volume + 2 * fil(1.5, t) + 2 * fil(1.5, h)      # the four rounded uprights, put back
    assert got == pytest.approx(want, abs=3.0)      # where a fillet runs into a rib or an upright it ends a little short or long


# ---- round 2: directions, polygons, gears, arcs, threads, uneven patterns

@pytest.mark.parametrize("deg,kw", [(15, {}), (40, {}), (15, {"csk": {"d": 12, "angle_deg": 90}}), (20, {"cbore": {"d": 13, "depth": 4}})])
def test_a_slanted_hole_opens_its_whole_mouth(deg, kw):
    s, h = good([box(size=(60, 50, 30)), {"id": "h", "type": "hole_at", "at": [20, 25, 30], "dir": ["sind(a)", 0, "-cosd(a)"], "d": 8, "through": True, **kw}], a=deg)
    plain = math.pi * 16 * 30 / math.cos(math.radians(deg))
    assert -h["h"]["delta_mm3"] == pytest.approx(plain, rel=1e-5) if not kw else -h["h"]["delta_mm3"] > plain
    top = [f for f in s.faces() if f.geom_type.name == "PLANE" and f.center().Z > 30 - 1e-6]
    R = (kw.get("csk") or kw.get("cbore") or {"d": 8})["d"] / 2
    assert len(top) == 1 and 60 * 50 - top[0].area >= math.pi * 16 / math.cos(math.radians(deg)) * (1 - 1e-6) and 60 * 50 - top[0].area <= math.pi * R * R * 1.8          # no sliver of the face left over the hole
    assert cyl_faces(s, 4)


def test_directions_are_checked():
    c = {"id": "c", "type": "cylinder", "base": [0, 0, 0], "d": 6, "length": 20}
    s, _ = good([{**c, "dir": [3, 4, 0]}])
    assert s.volume == pytest.approx(math.pi * 9 * 20, rel=1e-9) and tuple(s.center()) == pytest.approx((6, 8, 0), abs=1e-6)
    bad([{**c, "dir": [0, 0, 0]}], "c", "dir must not be zero")
    bad([{**c, "dir": [0, 0, 1], "axis": "+z"}], "c", "not both")


@pytest.mark.parametrize("ax", AX)
def test_regular_prism_has_its_flats_on_u(ax):
    i = [abs(v) for v in AX[ax]].index(1)
    s, _ = good([{"id": "h", "type": "regular_prism", "n": 6, "across_flats": 12, "at": [0, 0, 0], "axis": ax, "length": 7}])
    want = {i: 7, UV["xyz"[i]][0]: 12, UV["xyz"[i]][1]: 24 / math.sqrt(3)}
    b = bb(s)
    assert [b[j + 3] - b[j] for j in range(3)] == pytest.approx([want[j] for j in range(3)], abs=1e-5) and s.volume == pytest.approx(7 * 72 * math.sqrt(3), rel=1e-9)


@pytest.mark.parametrize("m,N", [(2, 24), (1, 12), (1, 60), (3, 17)])
def test_gear_is_the_outline_of_gear_profile(m, N):
    from shapely.geometry import Polygon
    from phlasma.cad.gear_profile import tooth_outline
    s, _ = good([{"id": "g", "type": "gear", "at": [0, 0, 0], "axis": "+z", "module": m, "teeth": N, "face": 5}])
    A = [Polygon(tooth_outline(m, N, n_flank=k)).area for k in (100, 200)]          # its root arcs are 4 chords, so it stays a little smaller than the true circle arcs
    assert A[1] * 5 < s.volume < A[1] * 5 * 1.0006 and bb(s)[3] == pytest.approx(m * (N + 2) / 2, abs=1e-5)
    bad([{"id": "g", "type": "gear", "at": [0, 0, 0], "axis": "+z", "module": 1, "teeth": 4, "face": 5}], "g", "at least 6")


@pytest.mark.parametrize("n", "xyz")
def test_rounded_and_arched_profiles(n):
    P = {"id": "p", "type": "prism", "normal": n, "from": 1, "depth": 5}
    R4 = [[0, 0], [40, 0], [40, 20], [0, 20]]
    for pts, kw, area in ((R4, {"round": 4}, 800 - (4 - math.pi) * 16), (R4, {"round": 10}, 400 + 100 * math.pi), (R4[:2] + [[40, 20, 6], [0, 20, 0]], {"round": 3}, 800 - (1 - math.pi / 4) * (36 + 18)),
                          (R4[:2] + [{"via": [50, 10], "to": [40, 20]}, [0, 20]], {}, 800 + 50 * math.pi), (R4[:2] + [{"via": [30, 10], "to": [40, 20]}, [0, 20]], {}, 800 - 50 * math.pi),
                          ([[0, 0], [30, 0], [0, 30]], {"round": 2}, 450 - 4 * (1 - math.pi / 4) - 2 * 4 * (1 / math.tan(math.pi / 8) - 3 * math.pi / 8))):
        for order in (pts, None if any(isinstance(q, dict) for q in pts) else pts[::-1]):
            if order:
                s, _ = good([{**P, "points": order, **kw}])
                assert s.volume == pytest.approx(5 * area, rel=1e-6), (order, kw)
    bad([{**P, "points": R4, "round": 11}], "p", "needs 22.000 mm of an edge 20.000 mm long")
    bad([{**P, "points": R4[:2] + [{"via": [40, 10], "to": [40, 20]}]}], "p", "lie on a line")
    torus = [[15, 0], {"via": [10, 5], "to": [5, 0]}, {"via": [10, -5], "to": [15, 0]}]
    s, _ = good([{"id": "t", "type": "revolve", "axis": n, "at": [0, 0, 0], "profile": torus}])
    assert s.volume == pytest.approx(2 * math.pi ** 2 * 10 * 25, rel=1e-6)


def test_thread_tables_make_sense_and_are_called_out():
    from fractions import Fraction
    from phlasma.cad import threads as T
    for tab in (T.UNC, T.UNF):
        for size, (tpi, d) in tab.items():
            D = 0.06 + 0.013 * int(size[1:]) if size[0] == "#" else float(Fraction(size))
            assert 64 < (D - d) * tpi / 1.299 * 100 < 84, size          # thread depth in per cent of the full 0.6495 P a side: shops aim at 60 to 80
            assert T.tap_drill(f"{size}-{tpi}")["drill_mm"] == pytest.approx(d * 25.4, abs=1e-4)
    for size, (tpi, d, od) in T.NPT.items():
        small = od - (0.05 * od + 1.1) / tpi - 0.8 / tpi          # minor diameter at the small end: pitch diameter E0 = D - (0.05 D + 1.1) P (ASME B1.20.1), less the 0.8 P thread height
        assert abs(d - small) < 0.6 / tpi, size
    assert [T.tap_drill(x)["drill_mm"] for x in ("M5", "M10x1.25", "M6", "1/8 NPT", "1/4-20 UNC", "G 1/4")] == pytest.approx([4.2, 8.75, 5.0, 8.4328, 5.1054, 11.8])
    for x in ("M5x2", "#10", "1/4", "M4.3", "5/3 NPT", "wood screw"):
        with pytest.raises(ValueError):
            T.tap_drill(x)
    hole = {"id": "h", "type": "hole_at", "at": [10, 10, 10], "axis": "-z", "thread": "M6", "depth": 8}
    for fast in (False, True):
        r = run([box(), hole, {"id": "p", "type": "pattern_rect", "of": "h", "du": [40, 0, 0], "dv": [0, 20, 0], "nu": 2, "nv": 2}], fast=fast)
        t, = r["threads"]
        assert (t["callout"], t["count"], t["drill_mm"], t["depth_mm"]) == ("M6x1", 4, 5.0, 8) and np.array(sorted(map(tuple, t["at"]))) == pytest.approx(np.array([(10, 10, 10), (10, 30, 10), (50, 10, 10), (50, 30, 10)]))
    bad([box(), {**hole, "d": 5}], "h", "d or thread, not both")
    bad([box(), {**hole, "thread": "M6x9"}], "h", "not an ISO metric size")


def test_copies_that_differ_need_uneven():
    step = [box(), box("s", (40, 0, 10), (20, 40, 5)), {"id": "h", "type": "hole_at", "at": [10, 20, 15], "axis": "-z", "d": 5, "through": True}]
    for pat in ({"type": "pattern_rect", "du": [20, 0, 0], "dv": [0, 0, 0], "nu": 3, "nv": 1}, {"type": "pattern_linear", "step": [20, 0, 0], "count": 3}):
        for fast in (False, True):
            r = run([*step, {"id": "p", "of": "h", **pat}], fast=fast)
            assert not r["ok"] and "copy 3 of 3" in r["error"] and "uneven" in r["error"]
        s, h = good([*step, {"id": "p", "of": "h", **pat, "uneven": True}])
        assert h["p"]["delta_mm3"] == pytest.approx(-math.pi * 6.25 * 25, rel=1e-5)
        twice = {**pat, "uneven": True, **({"du": [0, 0, 0]} if "du" in pat else {"step": [0, 0, 0]})}
        r = run([*step, {"id": "p", "of": "h", **twice}])
        assert not r["ok"] and "no material" in r["error"]


# ---- both field shapes of revolve, fillet and chamfer in one history (the sketch forms: cad/features_ext.py)

def _rect_sketch(fid, x0, y0, x1, y1, **more):
    return {"id": fid, "type": "sketch", "points": {"a": [x0, y0], "b": [x1, y0], "c": [x1, y1], "d": [x0, y1], "p": [0, 0], "q": [0, 1]},
            "lines": {"ab": ["a", "b"], "bc": ["b", "c"], "cd": ["c", "d"], "da": ["d", "a"], "pq": ["p", "q"]},
            "constraints": [{"type": "fix", "p": n, "x": x, "y": y} for n, x, y in (("a", x0, y0), ("b", x1, y0), ("c", x1, y1), ("d", x0, y1), ("p", 0, 0), ("q", 0, 1))], **more}


_OUT = ["ab", "bc", "cd", "da"]


@pytest.mark.parametrize("fast", [False, True])
def test_both_revolves_and_both_ways_to_name_edges(fast):
    job = {"params": {"c": 1, "on": 1}, "features": [
        {"id": "disc", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[0, 0], [20, 0], [20, 5], [0, 5]]},
        _rect_sketch("s", 5, 4, 8, 15, plane="XZ", skip_if="on"),
        {"id": "collar", "type": "revolve", "sketch": "s", "outer": _OUT, "axis": "pq"},
        _rect_sketch("b", 30, -10, 50, 10),
        {"id": "pad", "type": "extrude", "sketch": "b", "outer": _OUT, "depth": 5},
        {"id": "bridge", "type": "box", "min": [15, -2, 0], "size": [20, 4, 5]},
        {"id": "top", "type": "chamfer", "edges": [{"of": "pad", "cap": "end", "lines": ["bc"]}], "d": "c"},
        {"id": "low", "type": "chamfer", "edges": [{"of": "pad", "cap": "start", "lines": ["bc"]}], "r": "c"},
        {"id": "rim", "type": "fillet", "edges": {"between": ["disc", "collar"]}, "r": 1}]}
    r = F.build(job, fast=fast)
    assert r["ok"], r["error"]
    h = {x["id"]: x for x in r["history"]}
    assert h["top"]["delta_mm3"] == pytest.approx(-10, rel=1e-6) and h["low"]["delta_mm3"] == pytest.approx(-10, rel=1e-6)
    assert h["rim"]["delta_mm3"] > 0
    if not fast:
        assert h["collar"]["delta_mm3"] == pytest.approx(math.pi * (64 - 25) * 10, rel=1e-4)
    r = F.build(job, {"on": 0}, fast=fast)          # without its sketch the collar goes, and with it the fillet at its foot
    assert r["ok"] and [x["id"] for x in r["history"] if "skipped" in x] == ["s", "collar", "rim"]


def test_skip_reaches_through_edge_lists_and_loft_sections():
    job = {"params": {"on": 0}, "features": [
        {"id": "base", "type": "box", "min": [-20, -20, -5], "size": [40, 40, 5]},
        _rect_sketch("s", -5, -5, 5, 5), {**_rect_sketch("t", -3, -3, 3, 3), "offset": 10, "skip_if": "on"},
        {"id": "boss", "type": "loft", "sections": [{"sketch": "s", "outer": _OUT}, {"sketch": "t", "outer": _OUT}]},
        {"id": "post", "type": "extrude", "sketch": "s", "outer": _OUT, "depth": 2, "skip_if": "on"},
        {"id": "edge", "type": "fillet", "edges": [{"of": "post", "side": ["a"]}], "r": 1}]}
    r = F.build(job)
    assert r["ok"] and [x["id"] for x in r["history"] if "skipped" in x] == ["t", "boss", "post", "edge"]


def test_mixed_or_half_forms_are_refused():
    s = _rect_sketch("s", 5, 0, 8, 10)
    err = lambda *f: F.build({"features": [s, *f]})["error"]
    assert "unknown key ['profile']" in err({"id": "r", "type": "revolve", "sketch": "s", "outer": _OUT, "axis": "pq", "profile": [[0, 0], [1, 0], [1, 1]]})
    assert "unknown key ['angle_deg']" in err({"id": "r", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[0, 0], [1, 0], [1, 1]], "angle_deg": 90})
    b = {"id": "b", "type": "extrude", "sketch": "s", "outer": _OUT, "depth": 5}
    e = [{"of": "b", "side": ["a"]}]
    assert "r or d, not both" in err(b, {"id": "c", "type": "chamfer", "edges": e, "r": 1, "d": 1})
    assert "unknown key ['d']" in err(b, {"id": "c", "type": "fillet", "edges": e, "d": 1})
    assert F.build({"features": [s, b, {"id": "c", "type": "fillet", "edges": e, "r": 99, "optional": True}]})["ok"]


@pytest.mark.parametrize("fast", [False, True])
def test_a_tiny_copy_that_misses_is_still_caught(fast):
    """each hole removes 3.1e-6 mm3, far under the slack a large body needs"""
    job = lambda dv: {"features": [{"id": "strip", "type": "box", "min": [0, 0, 0], "size": [.8, .1, .01]},
                                   {"id": "h", "type": "hole_at", "at": [.1, .05, .01], "axis": "-z", "d": .02, "depth": .01},
                                   {"id": "row", "type": "pattern_rect", "of": "h", "du": [.2, 0, 0], "dv": [0, dv, 0], "nu": 4, "nv": 2 if dv else 1}]}
    r = F.build(job(0), fast=fast)
    assert r["ok"] and r["solid"].volume == pytest.approx((.08 - 4 * math.pi * 1e-4) * .01, rel=1e-6)
    assert "misses or runs off" in F.build(job(.5), fast=fast)["error"]
