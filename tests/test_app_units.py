"""What was typed stays as it was typed: units, order, materials that can't be had, and one ranking of the checks."""
import pytest

from phlasma.app import catalog, parse, units, words


def test_units_are_read_and_kept_through_versions():
    said = "A C-clamp that opens 4 in, reaches 3 in and squeezes with 300 lb"
    p = parse.parse(said)
    assert p["units"] == {"opening_mm": "in", "throat_mm": "in", "force_n": "lb", "hand_torque_nm": "lb in"}          # the torque nobody gave is said in the system the rest is in
    first = {"units": units.stored("clamp", None, said)}
    assert first["units"] == p["units"]
    second = {"units": units.stored("clamp", first, "said again in mm", {"throat_mm": "mm"})}
    assert second["units"] == {**p["units"], "throat_mm": "mm", "hand_torque_nm": "lb in", "*mm": "in"}          # a size with no input of its own stays in what the rest is in
    u = units.of_run({"verb": "clamp", "job": p["job"], **first})
    assert units.shown(p["job"]["opening_mm"], "mm", u.of("opening_mm", "mm")) == (4, "in")
    assert units.shown(p["job"]["force_n"], "N", u.common("N")) == (300, "lb")
    assert units.say("Opening from 101.6 mm to 88.9 mm", u) == "Opening from 4 in to 3 1/2 in"


def test_metric_words_store_no_units():
    assert units.stored("clamp", None, "A C-clamp that opens 80 mm, reaches 60 mm in and squeezes with 2000 N") in ({}, {"opening_mm": "mm", "throat_mm": "mm", "force_n": "N"})


def test_two_travels_keep_their_order():
    p = parse.parse("An XY stage with 200 by 150 mm travel carrying 2 kg at 60 mm/s")
    assert (p["job"]["x_travel_mm"], p["job"]["y_travel_mm"]) == (200, 150)


def test_an_assumed_input_is_marked_assumed():
    p = parse.parse("A C-clamp that opens 80 mm, reaches 60 mm in and squeezes with 2000 N")
    got = {i["key"]: i["source"] for i in catalog.inputs_for("clamp", p["job"], [k for k in p["job"] if k not in {a["key"] for a in p["assumed"]}], {a["key"]: a["why"] for a in p["assumed"]})}
    assert got["opening_mm"] == got["throat_mm"] == got["force_n"] == "stated"
    assert all(got[k] in ("assumed", "default") for k in ("hand_torque_nm", "n_frame", "frame_material"))


def test_a_material_that_cannot_be_had_is_said():
    p = parse.parse("A stainless compression spring that pushes 40 N at 15 mm and fits a 20 mm hole")
    assert any("stainless" in s for s in p["unused"])


def test_lighter_does_not_touch_the_margin():
    e = parse.edit("20% lighter", "clamp", {"opening_mm": 80, "throat_mm": 60, "force_n": 2000, "n_frame": 2})
    assert "n_frame" not in (e.get("set") or {}) and e.get("offers")
    assert all("n_frame" not in o.get("set", {}) for o in e["offers"])


@pytest.mark.parametrize("order", [1, -1])
def test_one_ranking_strength_first_then_rules_then_what_was_asked(order):
    def c(name, margin, **kw):
        return {"id": name, "name": name, "status": "pass", "margin": margin, "value": margin, "limit": 1, "op": ">=", "unit": "x", "inputs": [], **kw}
    got = words.rank([c("rule", 1.0, rule=True), c("strong", 1.8), c("tight", 1.1), c("asked", 1.0, kind="match"), c("broken", 0.6, status="fail")][::order])
    assert [x["name"] for x in got] == ["broken", "tight", "strong", "rule", "asked"]
    assert [x["group"] for x in got] == ["limit", "limit", "limit", "rule", "asked"]


def test_a_bracket_asked_for_in_pounds_stays_in_pounds():
    from phlasma.app import units
    a = {"verb": "make", "request": "An L bracket 8 in deep that holds 88 lb, three M5 screws, in steel", "job": {}}
    u = units.of_run(a)
    assert (u.common("mm"), u.common("kg"), units.shown(39.916128, "kg", u.common("kg"))) == ("in", "lb", (88, "lb"))
    assert units.of_run({**a, "request": a["request"].replace("88 lb", "40 kg")}).common("kg") == "lb"          # one system for the whole job


def test_drawings_are_in_inches_for_somebody_who_asked_in_inches(monkeypatch):
    import os

    from phlasma.app import worker
    monkeypatch.setenv("PHLASMA_DRAWING_UNITS", "")
    for words, want in (("A steel plate 4 by 3 in, 1/4 in thick", "in"), ("A steel plate 100 by 80 mm, 6 mm thick", "mm")):
        worker.paper({"verb": "make", "request": words, "job": {}})
        assert os.environ["PHLASMA_DRAWING_UNITS"] == want


def test_a_length_is_written_one_way():
    assert [units.length(x, "in") for x in (6.35, 114.3, 27.5)] == ["1/4 in", "4 1/2 in", "1.083 in"]
    assert units.length(9.525) == "9.53 mm" and units.both(9.525, "in") == "3/8 in [9.53 mm]" and units.both(9.525) == "9.53 mm"


def test_limits_are_round_and_inside_the_real_ones():
    i = {"key": "opening_mm", "unit": "mm", "min": 10, "max": 300}
    lo, hi = units.ends(i, "in")
    assert (lo, hi) == (0.5, 11.75) and lo * 25.4 >= 10 and hi * 25.4 <= 300
    assert units.ends({"unit": "mm", "min": 760, "max": 1400}, "cm") == (76, 140)


def test_workshop_words_keep_what_is_sold_in_mm():
    u = units.Units(common={"mm": "in"})
    assert units.work("Drill 2 holes 6.8 mm across", u) == "Drill 2 holes 6.8 mm (0.268 in) across"
    assert units.work("ISO 7089, 12 mm across", u) == "ISO 7089, 12 mm across"
    assert "at least 3/8 in to spare" in units.work("The size includes 10 mm to spare all round.", u)          # 10 mm is a little over 3/8 in


def test_a_job_is_in_one_system_and_what_was_typed_in_the_other_stands_beside_it():
    said = "A C-clamp that opens 4 in, reaches 60 mm in and squeezes with 1500 N"
    p = parse.parse(said)
    u = units.of_run({"verb": "clamp", "job": p["job"], "request": said, "units": units.stored("clamp", None, said)})
    ins = [{**i, "value": p["job"].get(i["key"], i["default"])} for i in catalog.inputs("clamp", p["job"])]
    units.put(ins, u)
    got = {i["key"]: (i.get("show_unit"), i.get("typed")) for i in ins}
    assert u.system == "in" and got["opening_mm"] == ("in", None) and got["throat_mm"][0] == "in" and got["throat_mm"][1].startswith("60") and got["force_n"][0] == "lb" and got["force_n"][1].startswith("1500")
    assert units.weighed(262, u).endswith(" oz") and units.say("It takes 100 MPa and weighs 262 g", u) == f"It takes 14,500 psi and weighs {units.weighed(262, u)}"


def test_reading_a_run_in_the_other_system_changes_no_number_of_the_job():
    a = {"verb": "clamp", "job": {"opening_mm": 80, "throat_mm": 60, "force_n": 2000}, "units": {"opening_mm": "mm", "throat_mm": "mm", "force_n": "N"}}
    b = {**a, **units.switched(a, "in")}
    assert b["job"] == a["job"] and units.of_run(b).system == "in" and units.system_of(units.of_run({**b, **units.switched(b, "mm")})) == "mm"


def test_an_old_value_keeps_the_unit_it_had_on_screen():
    d, = words.changes("clamp", {"force_n": 400}, {"force_n": 60 * units.G0}, units.Units({"force_n": "kg"}), units.Units({}))
    assert d["text"] == "Clamp force 400 N \u2192 60 kg"


def test_a_converted_load_is_round_and_a_typed_one_stays():
    assert units.shown(2000, "N", "lb") == (450, "lb")
    assert units.shown(60, "kg", "lb") == (132, "lb")
    assert units.shown(123.45 * units.LBF, "N", "lb")[0] == 123.45          # typed in pounds, so kept as typed


def test_a_bar_sold_in_mm_keeps_them_beside_the_inches():
    from phlasma.app import howto
    text = "Cut it flat from 12 mm A36 steel flat bar, then bend it."
    assert howto._head(text, units.Units({"depth_mm": "in"})) == "Cut it flat from 0.472 in (12 mm) A36 steel flat bar, then bend it."
    assert howto._head(text, units.Units({"depth_mm": "mm"})) == text
