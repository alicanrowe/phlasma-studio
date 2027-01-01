"""Shape score: same shape scores 10, each planted fault costs its own group, order of badness is kept, pose is not punished."""
import copy
import math

import numpy as np
import pytest

from phlasma.garment import shape_score as S


def reg(*p):
    return {"type": "region", "pts": [list(map(float, q)) for q in p]}


def lin(*p):
    return {"type": "line", "pts": [list(map(float, q)) for q in p]}


def pt(x, y):
    return {"type": "point", "pts": [[float(x), float(y)]]}


def coat():
    """An invented short jacket on a round-number grid. It copies no real garment; only the part names matter."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    P = {}
    P["sleeve_wR"] = reg((-250, -50), (-220, -150), (-230, -300), (-230, -500), (-350, -500), (-320, -300))
    P["sleeve_wL"] = reg(*[(-x, y) for x, y in reversed(P["sleeve_wR"]["pts"])])
    P["body"] = reg((-250, -50), (-80, 0), (80, 0), (250, -50), (230, -300), (260, -670), (220, -690), (70, -700), (-70, -700), (-220, -690), (-260, -670), (-230, -300))
    u = unary_union([Polygon(P[k]["pts"]) for k in ("body", "sleeve_wR", "sleeve_wL")]).buffer(1).buffer(-1)
    P["silhouette"] = reg(*list(u.exterior.coords)[:-1])
    for s, t in ((-1, "_wR"), (1, "_wL")):
        P["collar_leaf" + t] = reg((s * 70, 40), (s * 140, 20), (s * 140, -60), (s * 70, -60))
        P["lapel" + t] = reg((s * 60, -70), (s * 160, -100), (s * 100, -200), (s * 10, -300))
        P["epaulette" + t] = reg((s * 160, -10), (s * 240, -40), (s * 230, -80), (s * 150, -50))
        P["welt" + t] = reg((s * 100, -500), (s * 200, -500), (s * 200, -520), (s * 100, -520))
        P["snap_collar" + t], P["snap_lapel" + t] = pt(s * 130, -50), pt(s * 140, -110)
    P["neck_opening"] = reg((-60, 0), (60, 0), (50, -100), (0, -280), (-50, -100))
    th = np.linspace(math.pi / 2, -math.pi / 2, 30)
    P["d_panel"] = reg((20, -320), *[(120 + 80 * math.cos(a), -400 + 80 * math.sin(a)) for a in th], (20, -480))
    P["pocket"] = reg((80, -350), (180, -350), (180, -450), (80, -450))
    P["pocket_flap"] = reg((80, -350), (180, -350), (180, -380), (80, -380))
    P["snap_flap"] = pt(130, -370)
    P["zip_main_lower"] = lin((0, -310), (0, -650))
    P["zip_main_upper_wL"] = lin((0, -310), (120, -200))
    P["zip_main_upper_wR"] = lin((0, -310), (-60, -250))
    P["zip_chest_diag"] = lin((100, -300), (200, -250))
    P["zip_chest_vert"] = lin((50, -340), (50, -460))
    P["zip_hand_wR"] = lin((-100, -350), (-200, -450))
    for s, t in ((-1, "_wR"), (1, "_wL")):
        P["hem" + t] = lin((s * 260, -670), (s * 220, -690), *[(s * (50 - 50 * math.sin(a)), -650 - 50 * math.cos(a)) for a in np.linspace(0, math.pi / 2, 12)])
    return {"schema": S.SCHEMA, "view": "front", "pose": "flat", "units": "mm", "source": "test", "parts": P}


@pytest.fixture(scope="module")
def ref():
    return coat()


def mapped(d, f, keys=None):
    d = copy.deepcopy(d)
    for k, v in d["parts"].items():
        if keys is None or k in keys:
            v["pts"] = [list(map(float, f(x, y))) for x, y in v["pts"]]
    return d


def test_same_shape_passes_with_full_marks(ref):
    r = S.score(ref, ref)
    assert r["pass"] and r["total"] == 10.0


def test_deterministic(ref):
    c = mapped(ref, lambda x, y: (x * 1.07, y))
    assert S.score(ref, c) == S.score(ref, c)


def test_small_offset_and_tracing_noise_still_pass(ref):
    assert S.score(ref, mapped(ref, lambda x, y: (x + 6, y - 5)))["pass"]


def test_wider_is_worse_and_monotone(ref):
    v = [S.score(ref, mapped(ref, lambda x, y: (x * f, y)))["groups"]["silhouette"] for f in (1.0, 1.06, 1.12, 1.25)]
    assert v[0] == 10 and v[0] > v[1] > v[2] > v[3] and v[3] < 6


@pytest.mark.parametrize("part,group", [("d_panel", "d_panel"), ("collar_leaf_wL", "collar"), ("epaulette_wR", "epaulettes"), ("zip_main_lower", "zips")])
def test_missing_part_fails_its_group(ref, part, group):
    c = copy.deepcopy(ref)
    del c["parts"][part]
    r = S.score(ref, c)
    assert not r["pass"] and part in r["missing"] and r["groups"][group] < 9 and r["groups"]["silhouette"] == 10
    assert r["total"] <= r["groups"][group] + 3


def test_square_hem_is_marked_down(ref):
    c = copy.deepcopy(ref)
    c["parts"]["hem_wL"] = lin((260, -700), (0, -700), (0, -640))
    assert S.score(ref, c)["groups"]["hem"] < S.PASS_GROUP + 1 and S.score(ref, c)["parts"]["hem_wL"]["score"] < 6


def test_ragged_lapel_fails_edges_only(ref):
    c = copy.deepcopy(ref)
    for k in ("lapel_wR", "lapel_wL", "collar_leaf_wR", "collar_leaf_wL"):
        q = S.resample(c["parts"][k]["pts"], True, 2.0)
        n = np.arange(len(q))
        q += np.c_[2.5 * np.sin(n / 2.3), 2.5 * np.cos(n / 3.1)]
        c["parts"][k]["pts"] = q.tolist()
    r = S.score(ref, c)
    assert r["groups"]["edges"] < 5 and r["groups"]["collar"] > 9 and not r["pass"]


def worn(ref, squeeze=1.15, swing=14.0):
    """The same coat on a body: torso narrower in projection below the shoulders, sleeves swung out."""
    from shapely import affinity
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    d = copy.deepcopy(ref)
    for k, v in d["parts"].items():
        if k in ("sleeve_wR", "sleeve_wL", "silhouette"):
            continue
        p = np.array(v["pts"]) if v["type"] == "point" else S.resample(v["pts"], v["type"] == "region", 3.0)
        u = np.clip((-40 - p[:, 1]) / 180, 0, 1)
        v["pts"] = np.c_[p[:, 0] / (1 + (squeeze - 1) * u), p[:, 1]].tolist()
    for k, s in (("sleeve_wR", -1), ("sleeve_wL", 1)):
        p = affinity.rotate(Polygon(ref["parts"][k]["pts"]), s * swing, origin=(s * 250, -50))
        d["parts"][k] = reg(*list(p.exterior.coords)[:-1])
    u = unary_union([Polygon(d["parts"][k]["pts"]).buffer(5.0) for k in ("body", "sleeve_wR", "sleeve_wL")]).buffer(-4.5)
    d["parts"]["silhouette"] = reg(*list(u.exterior.coords)[:-1])
    return d | {"pose": "worn"}


def test_right_coat_worn_with_arms_out_is_not_punished(ref):
    r = S.score(ref, worn(ref))
    assert r["groups"]["silhouette"] >= S.PASS_SIL, S.report(r)
    assert all(v >= S.PASS_GROUP for v in r["groups"].values()), S.report(r)
    assert abs(r["pose"]["width_factor"] - 1.15) < 0.03
    assert S.score(ref, worn(ref) | {"pose": "flat"})["groups"]["silhouette"] < r["groups"]["silhouette"] - 0.5     # a flat pattern that narrow is wrong


def test_hidden_body_width_is_not_guessed_but_the_chart_is_used(ref):
    """Sleeves hide the body sides above the cuffs: a wider chest there costs nothing unless the reference carries the chart width."""
    f = lambda x, y: (x * (1 + 0.25 * max(0.0, 1 - abs(y + 300) / 200)), y)
    dense = copy.deepcopy(ref)
    dense["parts"]["body"]["pts"] = S.resample(ref["parts"]["body"]["pts"], True, 5.0).tolist()
    c = mapped(dense, f, {"body"})
    chart = ref | {"measures": {"chest_flat": 463.0}}
    assert S.score(ref, c)["groups"]["silhouette"] > 9.5
    assert S.score(chart, c)["parts"]["silhouette"]["grades"]["chest"] < 2 and S.score(chart, ref)["total"] == 10.0

def test_hanging_coat_is_narrower_than_its_pattern(ref):
    """The photo shows a tube: the right pattern is wider than its outline and must pass; the same pattern 20 % too wide must not."""
    from shapely.geometry import Polygon
    def pattern(seen, k):                  # inverse of the view: unroll each height of the seen coat to flat cloth
        d = copy.deepcopy(seen)
        B = Polygon(seen["parts"]["body"]["pts"])
        for n, v in d["parts"].items():
            if n not in ("sleeve_wR", "sleeve_wL", "silhouette"):
                p = np.array(v["pts"]) if v["type"] == "point" else S.resample(v["pts"], v["type"] == "region", 3.0)
                v["pts"] = S._rewrap(p, B, k, 1 / k, 1.0).tolist()
        return d
    chart = ref | {"measures": {"chest_flat": 463 * 1.15}}
    r = S.score(chart, pattern(ref, 1.15))
    assert r["pass"] and abs(r["pose"]["width_factor"] - 1 / 1.15) < 0.02, S.report(r)
    assert not S.score(chart, pattern(ref, 1.38))["pass"]


def test_wrong_flare_fails(ref):
    def flare(k):
        return mapped(ref, lambda x, y: (x * (1 + k * max(-y - 300, 0) / 400), y), set(ref["parts"]) - {"sleeve_wR", "sleeve_wL", "silhouette"})
    for c in (flare(0.35), worn(flare(0.35))):
        assert S.score(ref, c)["groups"]["silhouette"] < S.PASS_SIL
    r = S.score_both(ref, ref, worn(ref), hung=False)
    assert r["numbers_pass"] and not r["pass"]          # numbers alone never pass a worn coat
    assert S.score_both(ref, ref, worn(ref), judges=(9, 8, 8), hung=False)["pass"]
    assert not S.score_both(ref, ref, worn(ref), judges=(9, 7, 7.5), hung=False)["pass"]
    assert not S.score_both(ref, ref, worn(ref), judges=(9, 9, 9), through=["sleeve passes through front"], hung=False)["pass"]


def test_frechet_known_value():
    a = np.c_[np.arange(11.0), np.zeros(11)]
    assert S.frechet(a, a + [0, 3]) == pytest.approx(3.0)
    assert S.frechet(a, a[::-1]) == pytest.approx(10.0)


def test_total_turn_of_circle_and_line():
    t = np.linspace(0, 2 * math.pi, 200, endpoint=False)
    assert S.total_turn(np.c_[80 * np.cos(t), 80 * np.sin(t)], True) == pytest.approx(2 * math.pi, rel=0.01)
    assert S.total_turn([(0, 0), (200, 50)], False) == pytest.approx(0, abs=1e-6)


def test_bad_layout_is_refused(ref):
    c = copy.deepcopy(ref)
    del c["parts"]["body"]
    with pytest.raises(ValueError):
        S.score(ref, c)


def test_drop_of_a_worn_coat_is_scaled_by_its_own_pattern_only(ref):
    w = mapped(worn(ref), lambda x, y: (x * 0.97, y * 0.97))
    plain, scaled = S.score(ref, w), S.score_both(ref, ref, w, hung=False)["worn"]
    assert scaled["pose"]["drop_scale"] == pytest.approx(1 / 0.97, abs=0.002)
    assert scaled["total"] > plain["total"] and scaled["parts"]["silhouette"]["length"] < 2
    # a pattern cut 3 % short drapes short: no credit, because the scale comes from its own length and not from the reference
    short = mapped(ref, lambda x, y: (x * 0.97, y * 0.97))
    r = S.score_both(ref, short, w, hung=False)["worn"]
    assert r["pose"]["drop_scale"] == 1.0 and r["parts"]["silhouette"]["length"] > 15
    # cloth that bunches up by 10 % is credited only up to the limit
    assert S.score_both(ref, ref, mapped(worn(ref), lambda x, y: (x * 0.9, y * 0.9)), hung=False)["worn"]["pose"]["drop_scale"] == S.DROP_X[1]


def test_details_hung_too_high_lose_marks_worn_or_flat(ref):
    up = mapped(worn(ref), lambda x, y: (x, y + 30), keys=("zip_main_lower", "pocket", "d_panel"))
    a, b = S.score(ref, worn(ref)), S.score(ref, up)
    assert b["parts"]["zip_main_lower"]["height"] == pytest.approx(30, abs=3)
    assert b["groups"]["zips"] < a["groups"]["zips"] - 0.5 and b["groups"]["d_panel"] < 6


def test_a_squeezed_chest_panel_is_marked_down(ref):
    P = np.array(ref["parts"]["d_panel"]["pts"])
    x0 = P[:, 0].min()
    thin = mapped(worn(ref), lambda x, y: (x0 + (x - x0) * 0.8, y), keys=("d_panel",))
    a, b = S.score(ref, worn(ref)), S.score(ref, thin)
    assert b["groups"]["d_panel"] < S.PASS_GROUP <= a["groups"]["d_panel"]


@pytest.mark.parametrize("half_top", [20, 160])
def test_a_pinched_or_spread_collar_top_is_marked_down_when_worn(ref, half_top):
    """The leaves stay where they were; only the top of the outline changes."""
    good, bad = (dict(copy.deepcopy(ref), pose="worn") for _ in range(2))
    for k in ("body", "silhouette"):
        bad["parts"][k]["pts"] = [[math.copysign(half_top, x), y] if abs(x) == 80 and y > -5 else [x, y] for x, y in bad["parts"][k]["pts"]]
    a, b = S.score(ref, good), S.score(ref, bad)
    assert a["groups"]["collar"] > 9.9
    assert b["groups"]["collar"] < 8.0
    assert b["parts"]["collar_leaf_wR"]["score"] > 8.0


def test_a_hung_coat_must_hang_as_wide_as_the_reference(ref):
    """On a body a narrower outline is the pose; hung beside a hung reference it is the coat."""
    w = worn(ref, squeeze=1.15)
    assert not S.score(ref, w)["faults"]
    assert any("too narrow" in f for f in S.score(ref, w, hung=True)["faults"])
    assert not S.score(ref, worn(ref, squeeze=1.02), hung=True)["faults"]


def _hung(ref):
    return dict(copy.deepcopy(ref), pose="worn")


def _edit(d, k, f):
    d["parts"][k]["pts"] = [list(map(float, f(x, y))) for x, y in d["parts"][k]["pts"]]


def test_a_hung_copy_has_full_marks(ref):
    r = S.score(ref, _hung(ref), hung=True)
    assert min(r["groups"].values()) > 9.5 and not r["faults"]


def test_upright_collar_leaves_cost_collar_marks(ref):
    """Both leaves keep their place and size; only the slant of the outer edge goes."""
    good = copy.deepcopy(ref)
    for k, s in (("collar_leaf_wR", -1), ("collar_leaf_wL", 1)):
        good["parts"][k] = reg((s * 70, 40), (s * 110, 40), (s * 150, -60), (s * 70, -60))
    bad = _hung(good)
    for k, s in (("collar_leaf_wR", -1), ("collar_leaf_wL", 1)):
        bad["parts"][k] = reg((s * 70, 40), (s * 130, 40), (s * 130, -60), (s * 70, -60))
    a, b = S.score(good, _hung(good), hung=True), S.score(good, bad, hung=True)
    assert abs(a["parts"]["slope_wR"]["degrees_off"]) < 0.1 and abs(b["parts"]["slope_wR"]["degrees_off"]) > 15
    assert a["groups"]["collar"] > 9.9 and b["groups"]["collar"] < 7.5


def test_a_wide_neck_costs_collar_marks(ref):
    bad = _hung(ref)
    _edit(bad, "neck_opening", lambda x, y: (x * 1.5, y))
    assert S.score(ref, bad, hung=True)["groups"]["collar"] < 8.0


def test_sleeves_standing_off_a_pinched_waist_cost_outline_marks_when_hung(ref):
    bad = _hung(ref)
    _edit(bad, "body", lambda x, y: (x * 0.9 if -560 < y < -250 else x, y))
    r = S.score(ref, bad, hung=True)
    assert r["parts"]["silhouette"]["sleeve_gap"] > 20 and r["groups"]["silhouette"] < 7.0


def test_zips_that_do_not_meet_cost_zip_marks(ref):
    bad = _hung(ref)
    _edit(bad, "zip_main_upper_wL", lambda x, y: (x + 15, y + 12))
    a, b = S.score(ref, _hung(ref), hung=True), S.score(ref, bad, hung=True)
    assert b["parts"]["zip_join"]["further_apart"] == pytest.approx(math.hypot(15, 12), abs=0.5)
    assert b["groups"]["zips"] < a["groups"]["zips"] - 2


def test_hung_flag_without_a_drape_is_an_error(ref, tmp_path):
    f = tmp_path / "r.json"
    f.write_text(__import__("json").dumps(ref))
    with pytest.raises(SystemExit) as e:
        S.main([str(f), str(f), "--hung"])
    assert e.value.code == 2
