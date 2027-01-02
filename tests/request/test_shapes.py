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


def search(cands, need, grams, start=(), loads=False):
    calls = []

    def judge(spec, cand, params, level="coarse"):
        calls.append((cand["id"], params["t"], level))
        return {"rows": _rows(params["t"], need[cand["id"]], level), "mass_g": grams[cand["id"]] * params["t"] * (1 + params["e_w"] / 20), "detail": {}}
    say = lambda *a, **k: None
    J = R.Judge(judge, say, isolate=False, mass=lambda s, c, p: grams[c["id"]] * p["t"] * (1 + p["e_w"] / 20))
    tops = R.search_all({"process": "cnc", **({"loads": [{}]} if loads else {})}, cands, J, say, 54, 0, start=start)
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
    won, rec, fin, _, _ = search([_cand("a")], {"a": 10.7}, {"a": 20.0})
    got = R.roomier(won, rec, fin, won.judge)
    final = _rows(got["params"]["t"], 10.7, "final")[0]["margin"]
    assert 1.25 <= final < 1.6 and got["set"] == {"t": got["params"]["t"]} and got["mass_g"] > rec["mass_g"]
    assert R.roomier(won, rec, {"rows": _rows(20.0, 10.7, "final")}, won.judge) is None          # there is room already


def test_sizes_the_program_chooses_keep_something_in_hand():
    for need in (3.4, 7.2, 15.5, 28.1):
        won, rec, fin, calls, _ = search([_cand("a")], {"a": need}, {"a": 20.0}, loads=True)
        share = R._strong(fin["rows"])["strength (main)"]
        before = _rows(rec["params"]["t"] - 1, need, "final")[0]["margin"]
        assert share >= R.CLOSE and before < 1.15 / 0.95, (need, share, before)          # and no more than it takes
        assert sum(c[2] == "coarse" for c in calls) <= 9 and sum(c[2] == "final" for c in calls) <= 2
    less = R.lighter(won, rec, fin)
    assert less is None or less["mass_g"] <= R.LIGHTER * rec["mass_g"] and _rows(less["params"]["t"], need, "final")[0]["margin"] >= 1


def test_what_is_held_leaves_less_in_hand_and_still_passes():
    won, rec, fin, calls, _ = search([_cand("a", hi=11.0)], {"a": 10.0}, {"a": 20.0}, loads=True)          # the thickest allowed has 1.15 by the final judge; what it needs never moves
    assert rec["params"]["t"] == 11 and fin["rows"][0]["ok"]
    won, rec, fin, calls, _ = search([_cand("a", hi=11.0)], {"a": 10.7}, {"a": 20.0}, loads=True)
    assert rec["params"]["t"] == 11 and 1 <= fin["rows"][0]["margin"] < 1.01


def test_a_bracket_hangs_from_screws_with_leg_below_them():
    s, cands = read("A steel angle bracket 100 mm deep that holds 30 kg at its end, two M8 bolts to the wall")
    got = built(next(c for c in cands if c["id"] == "angle_plain"), s, 0.0)
    assert -got["solid"].bounding_box().min.Z >= 49          # the screws are at z = 0: half of the 100 mm reach below them, not 11 mm


def test_the_stock_is_the_one_on_the_shopping_list(tmp_path):
    """one size everywhere: the window once said 124 x 84 x 39 beside a shopping list with 123 x 83 x 38"""
    import json
    put = lambda rows: (tmp_path / "buy.json").write_text(json.dumps(rows))
    put([{"name": "Block, 6061-T6 aluminium", "spec": "at least 123 x 83 x 38 mm"}, {"name": "Screw M6", "spec": "M6"}])
    assert R.stock_of(str(tmp_path)) == {"form": "block", "text": "Block, 6061-T6 aluminium: at least 123 x 83 x 38 mm"}
    put([{"name": "Filament, PLA", "spec": "at least 20 g"}])
    assert R.stock_of(str(tmp_path)) is None and R.stock_of(str(tmp_path / "no")) is None


def _spec(text):
    from phlasma.request.parse import parse
    return parse(text)["job"]["spec"]


def test_an_l_of_one_thickness_is_bent_from_sheet_when_no_process_is_named():
    spec, cands = R._bent(_spec("A steel angle bracket 120 mm deep and 80 mm wide that holds 25 kg, three M6 screws"), R.default_stages(), {})
    assert spec["process"] == "sheet" and {c["id"] for c in cands} == {"angle_plain"} and any(a["key"] == "process" and "one thickness" in a["why"] for a in spec["assumed"])
    vs, fixed, _ = R.variables(cands[0], spec)
    sold = next(v for v in vs if v["name"] == "t")["choices"]
    assert set(sold) <= set(R.stock_mm("A36")[0])          # a sheet someone sells
    for other in ("An oak shelf bracket 200 mm deep that holds 10 kg", "A 6061 aluminium angle bracket 120 mm deep and 80 mm wide that holds 5 kg, three M6 screws", "A steel angle bracket 120 mm deep with a rib that holds 25 kg, three M6 screws"):
        assert R._bent(_spec(other), R.default_stages(), {}) is None, other


def test_a_held_bend_is_looked_for_in_the_bent_shape_too(tmp_path, monkeypatch):
    """the lighter design that is offered holds sizes of the bent shape; the request names no process, and the milled shape has no bend"""
    tried = []
    monkeypatch.setattr(R, "_hunt", lambda spec, cands, *a: tried.append((a[-1], cands)) or (spec, [], None, None, None, None))
    go = lambda hold: R._make(_spec("A steel angle bracket 120 mm deep that holds 25 kg, three M6 screws"), {}, str(tmp_path), lambda *a, **k: None, R.default_stages(), type("J", (), {})(), {"hold": hold})
    with pytest.raises(R.Refused, match="held: bend"):          # and when the bent one fails, that is said
        go({"bend": 1.0, "e_width": 0.0})
    assert [w for w, _ in tried] == ["sheet"] and all(c["free"]["bend"] == [1.0, 1.0] and c["free"]["e_width"] == [0.0, 0.0] for c in tried[0][1])
    with pytest.raises(R.Refused, match="held: nothing_like_it"):
        go({"nothing_like_it": 1.0})
    assert len(tried) == 1


def test_a_load_no_bendable_sheet_holds_is_not_searched_in_sheet():
    opts = {}
    assert R._bent(_spec("An aluminium shelf bracket 150 mm deep that holds 15 kg"), R.default_stages(), opts) is None and opts["not_bent"]


def test_wood_gets_a_screw_whose_washer_spreads_the_pull():
    a, b = (next(i for i in _spec(t)["interfaces"] if i["role"] == "fixed") for t in ("An oak shelf bracket 8 inches deep that holds 40 kg", "An oak shelf bracket 8 inches deep that holds 40 kg, three M5 screws"))
    assert a["wood_screw"] and a["d_mm"] > 5 and a["screw"] is None and b["screw"] == "M5"          # wood screws unless machine screws were asked for


def test_cures_keep_the_material_and_say_how_far():
    spec = R.defaults(_spec("An oak shelf bracket 200 mm deep and 20 mm thick that holds 40 kg, three M5 screws"))
    c = next(c for c in R.default_stages()["candidates"](spec) if c["id"] == "angle_plain")          # sawn from the one board that was asked for, so no gussets
    t = R.Topology(c, spec, None, lambda *a, **k: None)
    row = {"name": "strength (main)", "value": 1.5, "limit": 3.0, "op": ">=", "ok": False, "margin": 0.5, "method": "beside the washer of screw 1 of mount"}
    t.seen["x"] = {"rows": [row], "mass_g": 1000.0, "params": {}}
    moves, (share, *_) = R._moves(spec, [t])
    by = {m[0]: m for m in moves}
    assert share == 0.5 and moves[-1][0] == "loads.0.force_n" and {"interfaces.0.dy", "interfaces.0.count", "interfaces.0.screw", "size_mm.y"} <= set(by)
    _, was, tos, change, *_ = by["loads.0.force_n"]
    assert all(v <= was * share / R.SPARE + 1e-6 for v in tos)
    s2 = __import__("copy").deepcopy(spec)
    change(s2, tos[0])
    assert abs(s2["loads"][0]["force_n"][2] + tos[0]) < 1e-3 and s2["material"] == "white_oak"


def test_a_hook_is_not_bent_into_a_bracket(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "_bent", lambda *a: pytest.fail("a hook has a turned-up end"))
    monkeypatch.setattr(R, "_hunt", lambda spec, cands, *a, **k: (_ for _ in ()).throw(R.Refused(",".join(sorted({c["family"] for c in cands})))))
    with pytest.raises(R.Refused, match="peg"):
        R._make(_spec("A wall hook that holds 10 kg at 40 mm from the wall, two M5 screws"), {}, str(tmp_path), lambda *a, **k: None, R.default_stages(), type("J", (), {})(), {})


def test_a_milled_pair_of_gussets_leaves_corners_a_cutter_can_make():
    from phlasma.request import measure
    s, cands = read(SHELF)
    got = measure.Measured(built(next(c for c in cands if c["id"] == "angle_gussets"), s, 0.0)["solid"]).pocket_corners()
    assert len(got) == 2 and all(c["r"] >= c["depth"] / 12 for c in got), got
