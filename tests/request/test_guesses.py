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
