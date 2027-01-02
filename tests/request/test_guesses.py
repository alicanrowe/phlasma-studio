"""A size that the reader guessed may move when the part does not pass with it; a size of the request never does"""
import json
import math
import os

import pytest

from phlasma.request import guesses as G
from phlasma.request import schema as S

pytest.importorskip("build123d")


def test_the_nearest_change_wins_and_stops_at_the_edge():
    new = G.mend(["a", "b"], {"a": 10.0, "b": 5.0}, lambda v: max(0.0, 11.3 - v["a"]))
    assert set(new) == {"a"} and 11.3 <= new["a"] < 11.6


def test_goes_further_than_the_first_ring_of_steps():
    assert 60 <= G.mend(["a"], {"a": 10.0}, lambda v: max(0.0, 60 - v["a"]))["a"] < 66


def test_nothing_helps():
    assert G.mend(["a"], {"a": 10.0}, lambda v: 1.0) is None
    assert G.mend(["a"], {"a": 10.0}, lambda v: math.inf) is None


def test_the_slow_check_may_send_it_further_in():
    new = G.mend(["a"], {"a": 10.0}, lambda v: max(0.0, 11 - v["a"]), sure=lambda v: v["a"] > 11.05)
    assert new["a"] > 11.05


TEXT = "Aluminium plate 70 x 40 mm, 5 mm thick, with a 6 mm hole and rounded corners, outline no more than 70 mm"


def spec(**dims):
    return {"schema": S.SCHEMA, "name": "tab", "text": TEXT, "material": "6061_T6", "process": "cnc", "interfaces": [], "loads": [],
            "dims": {"L": {"value": 70, "quote": "70 x 40 mm"}, "w": {"value": 40, "quote": "70 x 40 mm"}, "t": {"value": 5, "quote": "5 mm thick"}, "d": {"value": 6, "quote": "6 mm hole"}, **dims},
            "solid": [{"id": "body", "type": "box", "min": [0, 0, 0], "size": ["L", "w", "t"], "quote": "plate 70 x 40 mm, 5 mm thick"},
                      {"id": "hole", "type": "hole_at", "at": ["e", "w/2", "t"], "axis": "-z", "d": "d", "through": True, "quote": "6 mm hole"}]}


def test_only_guesses_may_move():
    s = spec(e={"value": 3.4, "why": "how far the hole is from the end is not given"})
    assert G.guesses(s) == ["e"]
    assert G.guesses(spec(e={"value": 3.4, "quote": "6 mm hole", "why": "close to the end"})) == []          # a number of the request is behind it
    s["limits"] = {"max_mass_g": 50}
    s["size_mm"] = {"x": {"max": "L + e"}}
    assert G.guesses(s) == []          # moving it would move the limit


def test_a_guess_that_breaks_a_rule_moves_and_is_told(tmp_path):
    from phlasma.request.run import make
    s = spec(e={"value": 3.4, "why": "how far the hole is from the end is not given"})
    facts = {"schema": "phlasma.facts/1", "facts": [{"fact": "holes", "quote": "6 mm hole", "count": 1, "d_mm": 6}, {"fact": "size", "quote": "70 x 40 mm", "mm": 70}, {"fact": "size", "quote": "70 x 40 mm", "mm": 40}]}
    make({"text": TEXT, "spec": s, "facts": facts}, str(tmp_path), lambda *a, **k: None)
    with open(os.path.join(tmp_path, "make.json")) as f:
        d = json.load(f)
    assert d["status"] == "verified", d["reason"]
    dims = d["spec"]["dims"]
    assert dims["e"]["value"] > 3.4 and [dims[k]["value"] for k in "Lwtd"] == [70, 40, 5, 6]
    told = [a for a in d["assumed"] if a.get("key") == "dims.e"]
    assert len(told) == 1 and "first taken as 3.4" in told[0]["why"]


# ---------------------------------------------------------------- notation
def test_a_name_no_expression_can_use_gets_another():
    s = spec(e={"value": 15, "why": "not given"}, **{"in": {"expr": "e/3"}})
    s["solid"][1]["at"][0] = "in + min(e, 10)"
    v = S.validate(s)
    assert "in_" in v["dims"] and v["solid"][1]["at"][0] == "in_ + min(e, 10)" and v["text"] == TEXT


def test_trig_in_derived_loads():
    assert S._eval("500*cosd(60)")[0] == pytest.approx(250)
    with pytest.raises(S.BadJob):
        S._eval("open('x')")


def test_a_divisor_is_no_length():
    got = [x for _, x, _ in S._literals({"id": "h", "at": ["run/6", "3.5*run", "run + 6"]})]
    assert got == [3.5, 6.0]


def test_screws_without_a_spacing_get_one_that_is_listed():
    s = {"schema": S.SCHEMA, "name": "stop", "text": "bolts down with two M8", "interfaces": [{"id": "m", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "screw": "M8", "hole": "clearance", "count": 2, "layout": "line"}], "loads": []}
    v = S.validate(s)
    assert v["interfaces"][0]["dx"] == 48 and any(a["key"] == "interfaces.m.dx" for a in v["assumed"])


def test_handles_counts_the_ways_through():
    from phlasma.request.synth import described
    s = S.validate(spec(e={"value": 15, "why": "not given"}))
    c = described.make(s)[0]
    assert G.handles(c, {}) == 1
    s = S.validate(spec(e={"value": 2.9, "why": "not given"}))          # the hole breaks out through the end
    assert G.handles(described.make(s)[0], {}) == 0


@pytest.mark.parametrize("sag,mass,ok", [("25.4/16", "0.5*453.592", True), ("25.4/16", "0.6*377.993", False), ("22.225/14", "0.5*453.592", False)])          # the others use numbers that are neither in the text nor a unit
def test_pounds_and_inch_fractions_in_derived_limits(sag, mass, ok):
    import json
    from phlasma.request import llm_spec as LS
    text = "Steel bar 200 mm long, 30 mm wide, not more than 1/16 in of bow, half a pound max"
    spec = {"schema": "phlasma.request/1", "name": "bar", "material": "A36", "dims": {"L": {"value": 200, "quote": "200 mm long"}, "w": {"value": 30, "quote": "30 mm wide"}, "t": {"value": 4, "why": "not given"}},
            "solid": [{"id": "bar", "type": "box", "min": [0, 0, 0], "size": ["L", "w", "t"], "quote": "Steel bar"}], "limits": {"max_deflection_mm": 1.5875, "max_mass_g": 226.796},
            "derived": [{"key": "limits.max_deflection_mm", "value": 1.5875, "expr": sag, "why": "1/16 in"}, {"key": "limits.max_mass_g", "value": 226.796, "expr": mass, "why": "half a pound"}]}
    said = " ".join(LS.accept(json.dumps(spec), text)["feedback"])
    assert ("which is not in the request" not in said) is ok
    assert "1/16" not in said or not ok


@pytest.mark.parametrize("force,ok", [([4000, 0, 0], True), ([0, 4000, 0], False), ([0, 0, 4000], False)])
def test_a_load_along_the_line_of_holes(force, ok):
    from build123d import Box
    from phlasma.request import judge as J
    spec = {"interfaces": [{"id": "a", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "d_mm": 11, "count": 2, "layout": "line", "dx": 80.0},
                           {"id": "b", "role": "load", "kind": "bolt_pattern", "normal": "+z", "at": [0, 35.0, 12.0], "d_mm": 9, "count": 2, "layout": "line", "dx": 60.0}], "loads": [{"on": "b", "force_n": force}]}
    fact = {"fact": "load", "force_n": 4000, "direction": "along", "quote": "Braking load is 4 kN along the line of the holes"}
    r = J.fact_rows(Box(110, 60, 12).solid(), {"schema": "phlasma.facts/1", "facts": [fact]}, spec)
    assert all(x["ok"] for x in r) is ok


@pytest.mark.parametrize("dx,ok", [(80.0, True), (16.0, False)])          # four bolts round the load carry it across the plate; a tight group at the foot of a post does not
def test_a_load_in_the_middle_of_four_bolts_is_across(dx, ok):
    from build123d import Box
    from phlasma.request import judge as J
    spec = {"interfaces": [{"id": "a", "role": "fixed", "kind": "bolt_pattern", "normal": "+z", "at": [0, 0, 12], "d_mm": 9, "count": 4, "layout": "rect", "dx": dx, "dy": 60.0 if ok else 16.0},
                           {"id": "b", "role": "load", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "d_mm": 10, "count": 1, "layout": "single"}], "loads": [{"on": "b", "force_n": [0, 0, 1500]}]}
    fact = {"fact": "load", "force_n": 1500, "direction": "across", "quote": "pushes up with 1.5 kN"}
    shape = Box(100, 80, 12) if ok else Box(30, 30, 90)          # the post itself: square to a flat plate's face is "across" by the words of the facts prompt, whoever holds it
    assert all(x["ok"] for x in J.fact_rows(shape.solid(), {"schema": "phlasma.facts/1", "facts": [fact]}, spec)) is ok


@pytest.mark.parametrize("text,f,ok", [
    ("block for two 12 mm rods at right angles", {"fact": "angle", "deg": 90, "quote": "rods at right angles"}, True), ("block for two 12 mm rods at an angle", {"fact": "angle", "deg": 90, "quote": "rods at an angle"}, False),
    ("four pockets for 10 x 3 mm magnets", {"fact": "holes", "d_min": 10, "d_max": 11, "quote": "pockets for 10 x 3 mm magnets"}, True), ("four pockets for 10 x 3 mm magnets", {"fact": "holes", "d_min": 11, "d_max": 12, "quote": "pockets for 10 x 3 mm magnets"}, False),
    ("four pockets for 10 x 3 mm magnets", {"fact": "holes", "d_min": 10, "d_max": 14, "quote": "pockets for 10 x 3 mm magnets"}, False)])
def test_numbers_the_words_give(text, f, ok):
    from phlasma.request import facts as FX
    try:
        FX.validate({"schema": "phlasma.facts/1", "facts": [f]}, text)
        got = True
    except S.BadJob:
        got = False
    assert got is ok


STUD = {"schema": "phlasma.request/1", "name": "standoff", "material": "brass_C360", "dims": {"L": {"value": 20, "quote": "20 mm long"}, "s": {"value": 6, "quote": "6 mm of M3 stud"}, "d": {"value": 3, "quote": "M3 stud"}, "D": {"value": 8, "quote": "8 mm round"}},
        "solid": [{"id": "body", "type": "cylinder", "base": [0, 0, 0], "axis": "+z", "d": "D", "length": "L", "quote": "8 mm round"}, {"id": "stud", "type": "cylinder", "base": [0, 0, "L"], "axis": "+z", "d": "d", "length": "s", "quote": "6 mm of M3 stud"}],
        "outside_threads": [{"on": "stud", "thread": "M3", "quote": "6 mm of M3 stud"}]}


def test_an_outside_thread_is_said_and_not_modelled(tmp_path):
    from phlasma.request.run import make
    make({"text": "Brass standoff, 8 mm round, 20 mm long, with 6 mm of M3 stud on one end", "spec": STUD}, str(tmp_path), lambda *a, **k: None)
    d = json.load(open(tmp_path / "make.json"))
    assert d["status"] == "verified" and any(t.get("outside") and t["thread"] == "M3x0.5" for t in d["threads"]) and any("die" in w for w in d["warnings"])
    assert "Cut thread M3x0.5" in open(d["files"]["drawing_svg"], encoding="utf-8").read()


@pytest.mark.parametrize("on,thread", [("body", "M3"), ("stud", "M4"), ("nothing", "M3"), ("stud", "M3.7")])
def test_an_outside_thread_has_to_fit_its_round(on, thread):
    with pytest.raises(S.BadJob):
        S.validate({**STUD, "text": "x", "outside_threads": [{"on": on, "thread": thread, "quote": "stud"}]})


@pytest.mark.parametrize("words", ["An oak shelf bracket 8 inches deep that holds 40 kg, three screws", "An L bracket in 6061 that holds 200 N at the end, 3.7 inches deep, two M6 bolts",
                                   "A steel bracket 101.6 mm deep that holds 20 kg at the tip, two M6 screws"])
def test_a_depth_that_is_no_whole_millimetre_holds_a_load_at_its_very_end(words):
    """the arm was rounded up to a whole millimetre first, and then did not fit in the depth asked for"""
    from phlasma.request import parse, synth
    assert synth.candidates(parse.parse(words)["job"]["spec"])
