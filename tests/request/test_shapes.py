"""What the search draws: whole sizes, a rib in the middle or a pair at the edges, nothing thinner than a shop would mill, and the plain shape when it holds."""
import math

import pytest

from phlasma.cad import features as FT
from phlasma.request import run as R
from phlasma.request import schema
from phlasma.request.synth import angle

SHELF = "A wall bracket for a shelf, 180 mm deep, that carries 300 N, fixed with two M5 screws"
L = "An L bracket in 6061 that holds 200 N at 80 mm from the wall, two M6 bolts"
ASKS = [SHELF, L, "An aluminium plate with four M6 holes 100 by 60 mm apart that carries 500 N", "A pillow block for a 20 mm shaft, two M8 bolts, carries 800 N", "A hook for a wall, two M5 screws, holds 100 N at 40 mm from the wall",
        "A T bracket for a shelf, holds 300 N at 150 mm from the wall, four M6 bolts", "A clevis with a 10 mm pin, 16 mm gap, four M6 bolts, holds 2000 N"]


def read(text):
    st = R.default_stages()
    _, s, *_ = R.read_request({"text": text}, st)
    s = R.defaults(s)
    return s, st["candidates"](s)


def built(c, s, u):
    t = R.Topology(c, s, None, None)
    got = FT.build(c["design"], {**t.fixed, **t.point(u)}, fast=True)
    assert got["ok"], (c["id"], got["error"])
    return got


@pytest.mark.parametrize("text", ASKS)
def test_overall_sizes_are_whole_or_half(text):
    s, cands = read(text)
    assert cands
    for c in cands:
        for u in (0.0, 0.4):
            size = [float(x) for x in built(c, s, u)["solid"].bounding_box().size]
            odd = [x for x in size if abs(4 * x - round(4 * x)) > 0.02]          # a taper of half a step about a middle gives quarters
            assert not odd, (c["id"], u, size)
            if c["family"] in ("angle", "tee", "plate"):
                assert all(abs(x - round(x)) < 0.01 for x in size), (c["id"], size)


def test_a_rib_stands_in_the_middle_clear_of_the_screws_and_can_be_milled():
    s, cands = read(L)
    c = {c["id"]: c for c in cands}
    for u in (0.0, 0.5):
        got = built(c["angle_rib"], s, u)
        P = {**got["params"]}
        rib = next(f for f in c["angle_rib"]["design"]["features"] if f["id"] == "rib")
        from phlasma.cad.design import _num
        lo, t = _num(rib["from"], P), _num(rib["depth"], P)
        box = got["solid"].bounding_box()
        assert lo + t / 2 == pytest.approx((box.min.Y + box.max.Y) / 2, abs=1e-6) and t == P["t_rib"] >= angle.LEG_MIN
        x, z = box.size.X * 0.9, box.size.Z * 0.9
        assert t >= 0.9 * (x - P["t"]) * (z - P["t"]) / math.hypot(x - P["t"], z - P["t"]) / angle.RIB_TALL
        holes = c["angle_rib"]["interfaces"]["mount"]["points"]
        assert min(abs(p[0]) for p in holes) > t / 2 + 6          # half an M6 washer
        pts = {tuple(round(_num(v, P), 6) for v in q) for q in rib["points"]}
        seen = [abs(a - b) for a, b in ((max(p[0] for p in pts), P["t"]), (min(p[1] for p in pts), max(p[1] for p in pts)))]
        assert all(abs(2 * v - round(2 * v)) < 1e-6 for v in seen), seen


def test_screws_one_above_the_other_leave_no_rib_to_one_side():
    s, cands = read(SHELF)
    assert {c["id"] for c in cands if c["family"] == "angle"} == {"angle_plain", "angle_gussets"}
    got = built(next(c for c in cands if c["id"] == "angle_gussets"), s, 0.2)
    c = got["solid"].center()
    assert abs(c.Y) < 1e-6 and got["params"]["t_rib"] >= 3          # the same on both sides


def test_legs_are_one_thickness_unless_one_is_stated():
    s, cands = read(L)
    assert all({"t"} <= set(c["free"]) and not {"t_fixed", "t_load", "t_rib", "r"} & set(c["free"]) for c in cands if c["family"] == "angle")
    spec = schema.validate({**{k: v for k, v in s.items() if k in ("interfaces", "loads", "process", "material")}, "stated_dims": [{"what": "plate_thickness", "value": 6, "of": "mount"}]})
    for c in angle.make(spec):
        assert c["design"]["params"]["t_fixed"] == 6 and "t_load" in c["free"]


def _rows(t, need, lvl):
    k = (t / need) ** 2 * (0.95 if lvl == "final" else 1.0)
    return [{"name": "strength (main)", "value": 2 * k, "limit": 2, "op": ">=", "unit": "x", "margin": k, "ok": k >= 1, "required": 1.0, "source": "rule"}]


def _cand(cid, effort=1.0, lo=3.0, hi=33.0):
    return {"id": cid, "family": "x", "design": {"params": {"t": lo}, "features": []}, "free": {"t": [lo, hi], "e_w": [0.0, 20.0]}, "lean": {"e_w": 0.0}, "effort": effort, "interfaces": {}, "walls": [], "flat": None, "assumed": []}


def search(cands, need, grams, start=()):
    calls = []

    def judge(spec, cand, params, level="coarse"):
        calls.append((cand["id"], params["t"], level))
        return {"rows": _rows(params["t"], need[cand["id"]], level), "mass_g": grams[cand["id"]] * params["t"] * (1 + params["e_w"] / 20), "detail": {}}
    say = lambda *a, **k: None
    J = R.Judge(judge, say, isolate=False, mass=lambda s, c, p: grams[c["id"]] * p["t"] * (1 + p["e_w"] / 20))
    tops = R.search_all({"process": "cnc"}, cands, J, say, 54, 0, start=start)
    return (*R.finalists(tops, J, say), calls, tops)


def test_the_thinnest_that_holds_is_found_in_few_designs():
    for need in (3.4, 7.2, 15.5, 28.1):
        won, rec, fin, calls, _ = search([_cand("a")], {"a": need}, {"a": 20.0})
        best = next(t for t in range(3, 34) if all(r["ok"] for r in _rows(t, need, "final")))
        assert rec["params"] == {"t": best, "e_w": 0.0} and fin["rows"][0]["ok"]
        assert sum(c[2] == "coarse" for c in calls) <= 9


def test_a_carved_shape_wins_only_when_it_saves_enough():
    a, b = _cand("plain"), _cand("ribbed", 1.25)
    assert search([a, b], {"plain": 10, "ribbed": 9}, {"plain": 30.0, "ribbed": 30.0})[0].cand["id"] == "plain"          # 10 % lighter
    assert search([a, b], {"plain": 10, "ribbed": 4}, {"plain": 30.0, "ribbed": 30.0})[0].cand["id"] == "ribbed"
    won, *_, tops = search([a, b], {"plain": 10, "ribbed": 4}, {"plain": 5.0, "ribbed": 5.0})          # 50 g against 20 g: not worth a set-up
    assert won.cand["id"] == "plain" and "isn't worth" in next(t for t in tops if t.cand["id"] == "ribbed").why


def test_a_small_change_asks_the_same_shape_again_and_a_large_one_asks_them_all():
    a, b, was = _cand("plain"), _cand("other"), [{"candidate": "plain", "params": {"t": 10.0, "e_w": 0.0}}]
    grams = {"plain": 20.0, "other": 20.0}
    won, rec, fin, calls, tops = search([a, b], {"plain": 11.3, "other": 11.5}, grams, was)
    assert rec["params"]["t"] == 12 and fin["rows"][0]["ok"] and {c[0] for c in calls} == {"plain"} and len(calls) <= 7
    assert next(t for t in tops if t.cand["id"] == "other").why.startswith("not tried again")
    won, *_, calls, _ = search([a, b], {"plain": 25, "other": 12}, grams, was)
    assert won.cand["id"] == "other"


def test_more_room_is_a_design_that_was_judged_and_holds_a_quarter_more():
    won, rec, fin, _, _ = search([_cand("a")], {"a": 10.0}, {"a": 20.0})
    got = R.roomier(won, rec, fin, won.judge)
    final = _rows(got["params"]["t"], 10.0, "final")[0]["margin"]
    assert 1.25 <= final < 1.6 and got["set"] == {"t": got["params"]["t"]} and got["mass_g"] > rec["mass_g"]
    assert R.roomier(won, rec, {"rows": _rows(20.0, 10.0, "final")}, won.judge) is None          # there is room already


def test_the_stock_it_starts_from():
    d = {"detail": {"process": "cnc", "geometry": {"bbox_mm": [[0, -15, -27], [180, 15, 34]]}}}
    assert R.stock_of({"flat": None}, d)["size_mm"] == [184, 65, 34]
    assert R.stock_of({"flat": {"normal": "x"}}, {"detail": {"process": "laser", "geometry": {"bbox_mm": [[0, 0, 0], [4.826, 80, 120]]}}})["text"] == "plate 4.826 mm thick, 120 \u00d7 80 mm or larger"
    assert R.stock_of({}, {"detail": {"process": "fdm", "geometry": {"bbox_mm": [[0, 0, 0], [1, 1, 1]]}}}) is None
