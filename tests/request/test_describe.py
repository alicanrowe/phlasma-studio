"""Outside readings: dims, described solids and facts, their validation and grounding, the prompts, and the tool that asks. No model is called."""
import copy
import json
import os
import subprocess
import sys

import pytest

from phlasma.cad import features as FT
from phlasma.core.jobs import BadJob
from phlasma.request import facts as F
from phlasma.request import llm_spec as L
from phlasma.request import schema as S

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
T = 'Bronze spacer block 2 inch long, 30 x 20 mm, two 6.5 mm holes 1-1/4" apart, rounded edges'
SPEC = {"name": "block", "material": "bronze_C932", "interfaces": [], "loads": [],
        "dims": {"L": {"value": 50.8, "quote": "2 inch long"}, "w": {"value": 30, "quote": "30 x 20 mm"}, "h": {"value": 20, "quote": "30 x 20 mm"}, "d": {"value": 6.5, "quote": "two 6.5 mm holes"},
                 "p": {"value": 31.75, "quote": '1-1/4" apart'}, "r": {"value": 2, "why": "radius not given"}},
        "solid": [{"id": "b", "type": "box", "min": [0, 0, 0], "size": ["L", "w", "h"], "quote": "block 2 inch long"}, {"id": "e", "type": "fillet", "r": "r", "edges": "vertical", "quote": "rounded edges"},
                  {"id": "h1", "type": "hole_at", "at": ["L/2 - p/2", "w/2", "h"], "axis": "-z", "d": "d", "through": True, "quote": "two 6.5 mm holes"},
                  {"id": "h2", "type": "pattern_linear", "of": "h1", "count": 2, "step": ["p", 0, 0], "quote": "two 6.5 mm holes"}]}
FACTS = {"facts": [{"fact": "holes", "count": 2, "d_mm": 6.5, "quote": "two 6.5 mm holes"}, {"fact": "size", "mm": 50.8, "quote": "2 inch long"}, {"fact": "material", "name": "bronze", "quote": "Bronze"}]}


def ac(change=None, text=T, spec=SPEC, facts=None):
    s = copy.deepcopy(spec)
    if change:
        change(s)
    return L.accept(s, text, facts)


def test_a_described_solid_is_accepted_and_keeps_its_choices_in_view():
    r = ac(facts=FACTS)
    assert r["refused"] is None and r["feedback"] == r["feedback_facts"] == []
    s = r["job"]["spec"]
    assert {"key": "dims.r", "value": 2, "why": "radius not given"} in s["assumed"] and r["job"]["facts"]["facts"][0]["count"] == 2
    again = S.validate(s)          # validating twice changes nothing
    assert again == s and S.ground(s, T)["unused_numbers"] == []
    assert [(h["d"], h["count"]) for h in S.holes(s)] == [(6.5, 2)]


@pytest.mark.parametrize("change, word", [
    (lambda s: s["dims"]["L"].update(value=2), "its quote '2 inch long' says '2 inch' (50.8 mm)"), (lambda s: s["dims"]["p"].update(value=32), "dims.p is 32"), (lambda s: s["dims"]["d"].update(quote="two 7 mm holes"), "not in the request"),
    (lambda s: s["dims"]["d"].update(value=7, quote="two 7 mm holes"), "neither is the number"), (lambda s: s["dims"].update(x={"free": [5, 2], "why": "w"}), "lowest below highest"),
    (lambda s: s["dims"].update(x={"expr": "y"}, y={"expr": "x"}), "defined by each other"), (lambda s: s["dims"].update(x={"expr": "q + 1"}), "'q', which is not in dims"), (lambda s: s["solid"][0].update(size=["L", "ww", "h"]), "'ww', which is not in dims"),
    (lambda s: s["solid"][0].update(size=["L", "w - 40", "h"]), "more than 0, but w - 40 is -10"), (lambda s: s["solid"][0].update(depth=3), "unknown key 'depth'"), (lambda s: s["solid"][0].update(type="cube"), "must be one of box"),
    (lambda s: s["solid"][2].update(depth=4), "depth or"), (lambda s: s["solid"][2].update(axis="down"), "must be one of +x"), (lambda s: s["solid"][2].update(d=None, thread="M99"), "M99"), (lambda s: s["solid"][3].update(of="h9"), "not an earlier element"),
    (lambda s: s["solid"][1].update(r=3.7), "no reason given: solid.e.r = 3.7"), (lambda s: s["solid"][0].update(mode="cut"), "first element must add"),
    (lambda s: s.pop("material"), "names bronze"), (lambda s: s.update(material="A36"), "names bronze"), (lambda s: (s["dims"].pop("p"), s["solid"].pop(3), s["solid"][2].update(at=["L/2", "w/2", "h"])), '1-1/4"'), (lambda s: s["solid"][3].update(count=3), "solid.h2.count = 3")])
def test_a_slip_gets_one_plain_sentence(change, word):
    r = ac(change)
    found = r["feedback"] + r["doubts"]
    assert any(word in f for f in found), found
    assert all("\n" not in f and "Traceback" not in f for f in found)


def test_all_problems_come_at_once():
    r = ac(lambda s: (s["dims"]["L"].update(value=2), s["dims"]["d"].update(value=7), s["solid"][1].update(r=3.7)))
    assert len(r["feedback"]) >= 2 and r["job"] == {} and "3.7" in str(r["doubts"])
    r = ac(lambda s: (s.update(material="A36"), s["dims"].pop("p"), s["dims"].update(q={"free": [5, 2], "why": "w"}, z={"expr": "nope + 1"}), s["solid"][0].update(depth=3), s["solid"][2].update(axis="down")), text=T + ", holds 12 kg")
    for word in ("lowest below highest", "'nope'", "unknown key 'depth'", "must be one of +x", "names bronze", "12 kg"):
        assert sum(word in f for f in r["feedback"]) == 1, (word, r["feedback"])
    assert not any("has 6.5 mm" in f or "first element" in f for f in r["feedback"])          # the number of a broken element is not a dropped one


def test_what_does_not_build_is_said_at_once():
    def change(s):
        s["solid"][1].update(r=25)
        s["solid"].append({"id": "air", "type": "box", "min": [200, 0, 0], "size": ["d", "d", "d"], "mode": "cut", "why": "misses"})
    r = ac(change)
    assert [w in " ".join(r["feedback"]) for w in ("feature e", "feature air")] == [True, True]


HT = "Steel arm for a hex rod 10 mm across flats, one metre long, load of 300 lbf at the end, 45 degree bevel, at least 30 mm wide, 5/16 bolt hole"
HS = {"name": "arm", "material": "A36", "dims": {"L": {"value": 1000, "quote": "one metre long"}, "w": {"value": 36, "quote": "at least 30 mm wide"}, "d": {"value": 8.4, "quote": "5/16 bolt hole"}, "af": {"value": 10, "quote": "hex rod 10 mm across flats"}, "t": 20},
      "solid": [{"id": "b", "type": "box", "min": [0, 0, 0], "size": ["L", "w", "t"], "quote": "arm"}, {"id": "hex", "type": "regular_prism", "n": 6, "across_flats": "af", "length": "t", "at": [20, "w/2", 0], "axis": "+z", "mode": "cut", "quote": "hex rod 10 mm across flats"},
                {"id": "h", "type": "hole_at", "at": [500, "w/2", "t"], "axis": "-z", "d": "d", "through": True, "quote": "5/16 bolt hole"}, {"id": "c", "type": "chamfer", "r": 3, "edges": {"parallel": "z", "of": "b"}, "quote": "45 degree bevel"}],
      "interfaces": [{"id": "end", "role": "fixed", "kind": "region", "normal": "-x", "min": [-0.1, 0, 0], "max": [0.1, "w", "t"]}, {"id": "tip", "role": "load", "kind": "pad", "normal": "+z", "at": ["L - 5", "w/2", "t"]}],
      "loads": [{"on": "tip", "force_n": [0, 0, -1334.4666], "quote": "300 lbf at the end"}], "derived": [{"key": "loads.0.force_n", "value": [0, 0, -1334.4666], "expr": "-300*4.448222"}]}


def test_an_honest_first_answer_passes():
    """number words, unit factors, a quoted angle the element implies, a margin over "at least", a bare dim, a count that the word gives: none is invented, dropped or misconverted"""
    r = ac(text=HT, spec=HS, facts={"facts": [{"fact": "across_flats", "mm": 10, "n": 6, "quote": "10 mm across flats"}, {"fact": "size", "mm": 1000, "quote": "one metre long"}, {"fact": "load", "force_n": 1334.47, "quote": "300 lbf"}]})
    assert r["feedback"] == r["feedback_facts"] == [] and r["job"]
    assert {"key": "dims.t", "value": 20, "why": S.NO_WHY} in r["job"]["spec"]["assumed"] and "45 degree" in str(r["doubts"])
    for f in (1000, 300):          # the force with a wrong factor is not honest arithmetic
        bad = ac(lambda s: s.update(loads=[{**s["loads"][0], "force_n": [0, 0, -f]}], derived=[]), text=HT, spec=HS)
        assert any("loads.0.force_n" in x for x in bad["feedback"])


def test_words_the_grammar_does_not_know_refuse_nothing():
    """the built-in parser refused 45 of 45 good requests of the first blind set for an unknown word"""
    t = T + ", for the wobbly flibbertigibbet my uncle welded"
    assert ac(text=t)["refused"] is None


def test_numbers_of_the_request_need_a_use_or_a_note():
    t = T + ". It sits under a 90 mm pipe and holds 12 kg"
    r = ac(text=t)
    assert len(r["feedback"]) == 2 and "90 mm" in r["feedback"][0] and "12 kg" in r["feedback"][1]
    r = ac(lambda s: s.update(notes=[{"quote": "under a 90 mm pipe", "why": "where it stands"}, {"quote": "holds 12 kg", "why": "not much"}]), text=t)
    assert len(r["feedback"]) == 1 and "may not be dropped" in r["feedback"][0]


@pytest.mark.parametrize("text, dim", [
    ("pin 3/8 dia, 2 inch long", {"value": 9.525, "quote": "3/8 dia"}), ("plate 1 x 2 x 4 inch", {"value": 50.8, "quote": "1 x 2"}), ("a 40 x 40 foot", {"value": 40, "quote": "40 x 40 foot"}), ("VESA 75 plate", {"value": 75, "quote": "VESA 75", "why": "VESA MIS-D"}),
    ("slots for a 28 mm pole", {"value": 28.6, "quote": "28 mm pole", "why": "0.6 mm of play"}), ("at least 6mm thick", {"free": [6, 15], "quote": "at least 6mm"}), ("a  Lifting   Bar, 5mm", {"value": 5, "quote": "lifting bar ... 5mm"}),
    ("holes on both ends, C45", {"value": 2, "quote": "both ends"})])
def test_fair_readings_of_a_number(text, dim):
    s = {"dims": {"x": dim, "y": {"value": 50.8, "why": "chosen"}}, "solid": [{"id": "b", "type": "box", "min": [0, 0, 0], "size": ["x", "y", "y"], "why": "body"}]}
    g = S.ground(s, text)          # raises when the quote or the value is not accepted
    assert not any("long" not in u and "4" not in u for u in g["unused_numbers"])


def test_expressions_in_interfaces():
    s = {"dims": {"a": {"value": 40, "quote": "40 mm"}, "t": {"free": [3, 9], "why": "load"}}, "solid": [{"id": "b", "type": "box", "min": [0, 0, 0], "size": ["a", "a", "t"], "quote": "40 mm square"}],
         "interfaces": [{"id": "end", "role": "fixed", "kind": "region", "normal": "-x", "min": [-0.1, 0, 0], "max": [0.1, "a", "t"]}, {"id": "tip", "role": "load", "kind": "pad", "normal": "+z", "at": ["a - 5", "a/2", "t"]}],
         "loads": [{"on": "tip", "force_n": [0, 0, -50], "quote": "50 N"}]}
    v = S.validate(s)
    end, tip = v["interfaces"]
    assert end["restraint"] == "clamped" and end["at"] == [0, 20, "((0) + (t)) / 2"] and tip["at"] == [35.0, 20.0, "t"]          # numbers where nothing is free, expressions where the search decides
    assert v["exprs"]["interfaces.tip.at.0"] == "a - 5" and S.validate(v) == v
    assert S.ground(v, "40 mm square plate clamped along one edge, 50 N near the other")["unused_numbers"] == []
    with pytest.raises(BadJob, match="min must be below max"):
        S.validate({**s, "interfaces": [{**s["interfaces"][0], "max": [-1, 1, 1]}, s["interfaces"][1]]})


def test_a_spec_at_one_design_is_all_numbers():
    s = S.validate({"dims": {"t": {"free": [2, 9], "why": "w"}}, "solid": [{"id": "b", "type": "box", "min": [0, 0, 0], "size": [20, 20, "t"], "why": "body"}], "interfaces": [{"id": "top", "kind": "pad", "normal": "+z", "at": [10, 10, "t + 0"]}]})
    assert S.at_params(s, {"t": 7})["interfaces"][0]["at"] == [10, 10, 7.0] and s["interfaces"][0]["at"][2] == "t + 0"


def test_the_ends_of_a_free_range_are_looked_at():
    s = {"dims": {"t": {"free": [2, 9], "why": "w"}}, "solid": [{"id": "b", "type": "box", "min": [0, 0, 0], "size": [20, 20, "t - 4"], "why": "body"}]}
    assert any("with t at its lowest value 2" in d for d in S.doubts(S.validate(s)))


def test_a_material_without_a_record_is_refused_by_name():
    r = L.accept({**SPEC, "material": None, "material_name": "copper"}, T.replace("Bronze", "Copper"))
    assert "no material record for 'copper'" in r["refused"] and not r["feedback"]


@pytest.mark.parametrize("word, key, ok", [("S355", "S355", True), ("EN8 steel", "C45", False), ("6082", "6082_T6", True), ("6082", "6061_T6", False), ("stainless steel", "A36", False), ("steel", "304_annealed", False), ("brass or steel", "brass_C360", True), ("POM", "delrin", True), ("carbon fibre", "cfrp_plate", True), ("red", "PLA", None)])
def test_material_words(word, key, ok):
    assert F.same_material({"material": key}, word) is ok


# ---------------------------------------------------------------- loads, limits, materials
LT, LS = L.EXAMPLES[0]


@pytest.mark.parametrize("change, word", [
    (lambda s: s["interfaces"][0].update(dx=55), "its quote says '50 mm'"), (lambda s: s.update(loads=[], derived=[]), "8 kg"), (lambda s: s.update(material="A36"), "aluminium"), (lambda s: s["loads"][0].update(force_n=[0, 0, 78.4532]), "points down"),
    (lambda s: s.update(limits={}), "0.3 mm"), (lambda s: s.update(size_mm={}), "60 mm"), (lambda s: s.update(shape="nice"), "shape"), (lambda s: s["loads"][0].update(quote="carries 9 kg"), "carries 9 kg"),
    (lambda s: (s["loads"].append({"on": "load", "force_n": [0, 500, 0]}), s["assumed"].append({"key": "loads.1.force_n", "value": [0, 500, 0], "why": "to be safe"})), "has to come from the request"),
    (lambda s: s["derived"][0].update(expr="-8*10"), "-8*10 is -80")])
def test_a_wrong_answer_is_refused(change, word):
    r = ac(change, LT, LS)
    assert r["refused"] and any(word in f for f in r["feedback"]), r["feedback"]


def test_a_process_the_words_name():
    t = "Plate 40 x 30 mm, 3 mm thick, laser cut steel"
    s = {"material": "A36", "dims": {"a": {"value": 40, "quote": "40 x 30"}, "b": {"value": 30, "quote": "40 x 30"}, "t": {"value": 3, "quote": "3 mm thick"}}, "solid": [{"id": "p", "type": "box", "min": [0, 0, 0], "size": ["a", "b", "t"], "quote": "Plate 40 x 30 mm"}]}
    a = L.accept(s, t)          # left out, it is filled in
    assert a["refused"] is None and not a["feedback"] and a["job"]["spec"]["process"] == "laser"
    assert "laser" in L.accept({**s, "process": "fdm"}, t)["feedback"][0] and L.accept({**s, "process": "laser"}, t)["refused"] is None


# ---------------------------------------------------------------- facts
@pytest.mark.parametrize("fact, word", [
    ({"fact": "holes", "count": 2, "d_mm": 7, "quote": "two 6.5 mm holes"}, "d_mm is 7"), ({"fact": "size", "mm": 2, "quote": "2 inch long"}, "50.8 mm"), ({"fact": "slot", "count": 2, "quote": "two 6.5 mm holes"}, "needs w_mm or"),
    ({"fact": "weight", "quote": "x"}, "must be one of size"), ({"fact": "size", "mm": 50.8}, "quote"), ({"fact": "size", "mm": 77, "quote": "two inches"}, "not in the request"), ({"fact": "size", "mm": 50.8, "wich": "any", "quote": "2 inch long"}, "wich")])
def test_a_wrong_fact_gets_one_plain_sentence(fact, word):
    with pytest.raises(S.BadSpec) as e:
        F.validate({"facts": [fact]}, T)
    assert len(e.value.problems) == 1 and word in e.value.problems[0]
    r = ac(facts={"facts": [fact]})
    assert r["feedback_facts"] == e.value.problems and r["feedback"] == [] and r["job"] == {}


@pytest.mark.parametrize("key, value", [("contradictions", ["a bore larger than the outside"]), ("vague", ["no size"]), ("not_one_part", "a gearbox has many parts")])
def test_a_refusing_facts_reading_is_final(key, value):
    r = ac(facts={"facts": [], key: value})
    assert (value if isinstance(value, str) else value[0]) in r["refused"] and r["feedback"] == r["feedback_facts"] == []


def test_the_two_readings_are_held_against_each_other():
    r = ac(facts={"facts": [{"fact": "holes", "count": 2, "d_mm": 6.5, "quote": "two 6.5 mm holes"}]}, change=lambda s: s["solid"].pop(3))
    assert any("has 2 holes" in f and "the spec has 1" in f for f in r["doubts"]) and r["feedback_facts"] == []
    f = F.validate({"facts": [{"fact": "load", "mass_kg": 8, "quote": "carries 8 kg"}, {"fact": "limit", "deflection_mm": 0.3, "quote": "no more than 0.3 mm"}]}, LT)
    s = S.validate({**LS, "text": LT})
    assert F.cross(s, f) == ([], [])
    hard, _ = F.cross({**s, "loads": [], "limits": {}}, f)
    assert len(hard) == 2


# ---------------------------------------------------------------- prompts
def test_the_prompts_are_complete():
    p, f = L.prompt_spec('a plate called "x"'), L.prompt_facts('a plate called "x"')
    for q in (p, f):
        assert q.rstrip().endswith("Answer:") and '"a plate called \\"x\\""' in q and len(q) < 25_000
    for t, (need, opt) in S.SOLID.items():
        assert t in p and all(k in p for k in (*need, *opt)), t
    for k, keys in S.KINDS.items():
        assert k in p and all(x in p for x in keys), k
    for k, (keys, _) in F.FACTS.items():
        assert k in f and all(x in f for x in keys), k
    assert "solid" not in f.replace("one solid part", "") and "spec" not in f.split("EXAMPLES")[0].replace("speci", "")          # the facts reader learns nothing of the other reading
    assert json.dumps(L.json_schema())
    r = L.prompt_retry("a plate", SPEC, ["dims.x is wrong"])
    assert r.startswith(L.prompt_spec("a plate")) and "- dims.x is wrong" in r and '"bronze_C932"' in r
    assert L.prompt_retry("a plate", "{}", ["no"], kind="facts").startswith(L.prompt_facts("a plate"))


@pytest.mark.parametrize("n", range(len(L.EXAMPLES)))
def test_the_spec_examples_hold_and_build(n):
    t, s = L.EXAMPLES[n]
    r = L.accept(json.dumps(s), t)
    if s.get("unsupported"):
        assert r["refused"] and not r["feedback"]
        return
    assert r["refused"] is None, r["feedback"]
    spec = r["job"]["spec"]
    if spec.get("solid"):
        for pick in ("lo", "hi"):
            b = FT.build({"params": S.env(spec, pick), "features": spec["solid"]}, fast=True)
            assert b["ok"], b["error"]


def test_the_facts_examples_hold():
    for t, f in L.FACT_EXAMPLES:
        v = F.validate(f, t)
        assert bool(F.refusal(v)) == bool(f.get("vague") or f.get("contradictions")) and (F.refusal(v) or not F.unused(v, t))
    r = L.accept(L.EXAMPLES[2][1], L.EXAMPLES[2][0], L.FACT_EXAMPLES[0][1])
    assert r["refused"] is None


def test_the_examples_are_not_development_requests():
    for f in ("dev.json", "dev2.json"):
        texts = {r["text"] for r in json.load(open(os.path.join(ROOT, "tests", "request", "data", f), encoding="utf-8"))}
        assert not texts & {t for t, _ in [*L.EXAMPLES, *L.FACT_EXAMPLES]}


@pytest.mark.parametrize("answer", ["", "no", "[1]", "{", '{"schema": NaN}', None, 3, "{" * 5000, "x" * 300_000, {"dims": 3}, {"dims": {"a": None}}, {"solid": [None]}, {"solid": [{"type": ["box"]}]}, {"interfaces": [{"kind": {}}]}, {"interfaces": {"a": 1}}, {"loads": [3]}, {"size_mm": []},
                                    {"dims": {"a": {"expr": "9**9**9**9"}}, "solid": []}, {"dims": {"a": {"value": 1, "why": "w"}}, "solid": [{"type": "box", "min": "abc", "size": [1, 2, 3], "why": "x"}]}])
def test_an_answer_that_is_not_a_spec(answer):
    r = L.accept(answer, "a plate")
    assert r["refused"] and r["job"] == {}
    r = L.accept(SPEC, T, answer if answer is not None else "")
    assert r["refused"] and r["feedback_facts"]


# ---------------------------------------------------------------- the tool
def test_the_tool_checks_answers_and_retries(tmp_path):
    (tmp_path / "s.json").write_text("Here you are:\n```json\n" + json.dumps(SPEC) + "\n```")
    (tmp_path / "f.json").write_text(json.dumps(FACTS))
    tool = os.path.join(ROOT, "tools", "request_llm.py")
    r = subprocess.run([sys.executable, tool, T, "--answer", str(tmp_path / "s.json"), "--facts", str(tmp_path / "f.json"), "--out", str(tmp_path / "job.json")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    job = json.loads((tmp_path / "job.json").read_text())
    assert job["spec"]["name"] == "block" and job["facts"]["facts"] and job["text"] == T and job["try"] == 1
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import request_llm
    sent = []

    def call(bid, messages):
        sent.append(messages[0]["content"])
        if "list the facts" in messages[0]["content"]:
            return json.dumps(FACTS)
        return "sorry" if len(sent) == 1 else json.dumps(SPEC)
    r = request_llm.read(T, "any", call=call)
    assert r["refused"] is None and r["job"]["try"] == 2 and len(sent) == 3 and "Your last answer was:\nsorry" in sent[2]
    assert len([1 for s in sent if "list the facts" in s]) == 1          # the facts were fine, so they are not read again
    n = []
    assert request_llm.read(T, "any", call=lambda b, m: n.append(1) or "no")["refused"] and len(n) == 6          # three tries of two readings, then it gives up


def test_wrong_numbers_are_still_caught():
    """the other side of letting honest answers pass: every stated number of the worked examples, changed, is refused"""
    for text, spec in L.EXAMPLES:
        for n, d in spec.get("dims", {}).items():
            if "value" in d and d.get("quote") and not d.get("why"):
                for f in (1.1, 1 / 25.4, 7.3):
                    r = ac(lambda s: s["dims"][n].update(value=d["value"] * f), text, spec)
                    assert any(n in x for x in r["feedback"]), (text, n, f)


# ---------------------------------------------------------------- what fresh readers wrote
def test_a_fact_may_leave_out_what_the_text_leaves_out():
    t = "Plate with M3 holes at 30 x 30, slots for M6 bolts, a 35 mm deep pocket, thin edge 5 mm, block centres 70 mm apart, tapped M4 into each leg, three prongs with 3.2 mm gaps, 5 mm from the logo, 8 kg"
    f = F.validate({"facts": [{"fact": "holes", "screw": "M3", "quote": "M3 holes"}, {"fact": "slot", "screw": "M6", "quote": "slots for M6 bolts"}, {"fact": "pocket", "depth_mm": 35, "quote": "35 mm deep pocket"},
                              {"fact": "edge", "mm": 5, "quote": "thin edge 5 mm"}, {"fact": "distance", "mm": 70, "from": "centre of one hole pattern", "to": "pattern M3", "quote": "block centres 70 mm apart"},
                              {"fact": "holes", "count": 2, "thread": "M4", "quote": "tapped M4 into each leg"}, {"fact": "slot", "count": 2, "w_mm": 3.2, "quote": "three prongs with 3.2 mm gaps"},
                              {"fact": "distance", "mm": 5, "from": "logo", "to": "edge", "quote": "5 mm from the logo"}]}, t)
    from phlasma.request import factcheck
    said = [u["quote"] for u in f["unmeasured"]]
    assert "5 mm from the logo" in said and len(f["facts"]) + len(said) == 8          # nothing is lost: measured, or listed as not measured
    assert all(F.form(g) is None or F.form(g) in getattr(factcheck, "FORMS", ()) for g in f["facts"]) and F.validate(f, t) == f
    assert {3, None} >= {g["count"] for g in f["facts"] if g["fact"] == "holes"} - {2}
    assert "block centres 70 mm apart" in said          # no spacing fact says what makes the group
    with pytest.raises(BadJob, match="give it as a load"):
        F.validate({"facts": f["facts"], "unmeasured": [{"quote": "8 kg", "why": "x"}]}, t)
    with pytest.raises(BadJob, match="needs"):
        F.validate({"facts": [{"fact": "slot", "count": 2, "quote": "slots for M6 bolts"}]}, t)


def test_a_count_that_differs_from_the_quote_is_a_doubt():
    """"each leg" and gaps between prongs give counts the words do not; the judge counts the solid"""
    r = ac(facts={"facts": [{"fact": "holes", "count": 3, "d_mm": 6.5, "quote": "two 6.5 mm holes"}]})
    assert r["refused"] is None and any("count is 3" in d for d in r["doubts"])


def test_what_is_not_measured_is_shown():
    r = ac(facts={**FACTS, "unmeasured": [{"quote": "rounded edges", "why": "no size is given"}]})
    assert r["refused"] is None and any(a["key"] == "context.unmeasured" and "rounded edges" in a["value"] for a in r["job"]["spec"]["assumed"])


def test_a_note_may_say_where_a_limit_went():
    t = T + ", under 900 g"
    note = {"quote": "under 900 g", "why": "is limits.max_mass_g"}
    assert ac(lambda s: s.update(notes=[note], limits={"max_mass_g": 900}), text=t)["feedback"] == []
    assert any("may not be dropped" in x for x in ac(lambda s: s.update(notes=[note]), text=t)["feedback"])


def test_a_line_of_holes_with_a_zero_across():
    v = S.validate({"interfaces": [{"id": "a", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "screw": "M3", "count": 2, "layout": "line", "dx": 10, "dy": 0}]})
    assert v["interfaces"][0]["dx"] == 10 and v["interfaces"][0]["dy"] is None
    with pytest.raises(BadJob, match="exactly one of dx, dy"):
        S.validate({"interfaces": [{"id": "a", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "screw": "M3", "count": 2, "layout": "line", "dx": 0, "dy": 0}]})


# ---------------------------------------------------------------- what is behind a held face
@pytest.mark.parametrize("text, want", [
    ("sits on four M8 bolts at 180 x 180", False), ("bracket screwed to the wall, 5 kg", True), ("plate flat on the bench", True), ("strap bolted at both ends", None), ("four M6 holes, 5 kg", None), ("shelf that spans 600 mm between two walls", False),
    ("plate stands on four posts on the floor", False), ("hook into a brick wall", True), ("mounting plate with standoffs on the wall", False)])
def test_backed_from_the_words(text, want):
    assert S.backed(text) is want


def test_backed_in_a_spec():
    def b(change, text=LT):
        r = ac(change, text, LS)
        return r["refused"], r["job"] and r["job"]["spec"]["interfaces"][0]["backed"], r["job"] and r["job"]["spec"]["interfaces"][1]["backed"]
    assert b(None) == (None, True, None)
    assert b(lambda s: s["interfaces"][0].pop("backed")) == (None, None, None)
    assert b(lambda s: s["interfaces"][0].update(backed=False)) == (None, False, None)
    assert b(None, LT + " It stands on two posts.") == (None, None, None) and b(None, LT.replace("the wall", "it")) == (None, None, None)          # the cautious side
    assert b(lambda s: s["interfaces"][1].update(backed=True)) == (None, True, None)          # a loaded face has nothing behind it
    assert "true, false or null" in b(lambda s: s["interfaces"][0].update(backed="yes"))[0]


@pytest.mark.parametrize("el", [
    {"type": "prism", "normal": "z", "points": [[0, 0], [40, 0, 3], [40, 20], [15, 20], [0, 9]], "from": 0, "depth": 5}, {"type": "prism", "normal": "y", "points": [[0, 0], [40, 0], [40, 20], [0, 20]], "round": 4, "from": -2, "depth": 5},
    {"type": "prism", "normal": "x", "points": [[0, 0], [30, 0], [30, 20], [0, 20]], "from": 0, "depth": 5}, {"type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[5, 0], [20, 0], [20, 8], [5, 12]]},
    {"type": "hull_prism", "normal": "z", "circles": [[0, 0, 10], [40, 0, 20], [20, 30, 0]], "from": 0, "depth": 5}])
def test_the_way_round_of_an_outline_does_not_matter(el):
    k = next(x for x in ("points", "profile", "circles") if x in el)
    one, two = (S.validate({"solid": [{"id": "a", "why": "w", **el, k: p}]})["solid"] for p in (el[k], el[k][::-1]))
    a, b = (FT.build({"params": {}, "features": f})["solid"] for f in (one, two))
    assert a.volume > 100 and a.volume == pytest.approx(b.volume, rel=1e-6) and (a - b).volume < 1e-3 * a.volume
    assert [round(v, 4) for c in (a.bounding_box().min, a.bounding_box().max) for v in (c.X, c.Y, c.Z)] == [round(v, 4) for c in (b.bounding_box().min, b.bounding_box().max) for v in (c.X, c.Y, c.Z)]


def test_a_clockwise_outline_with_an_arc():
    ccw = [[0, 0], [40, 0], {"via": [50, 10], "to": [40, 20]}, [0, 20]]
    cw = [[0, 20], [40, 20], {"via": [50, 10], "to": [40, 0]}, [0, 0]]
    a, b = (FT.build({"params": {}, "features": S.validate({"solid": [{"id": "a", "why": "w", "type": "prism", "normal": "z", "points": p, "from": 0, "depth": 5}]})["solid"]})["solid"] for p in (ccw, cw))
    assert a.volume == pytest.approx(b.volume, rel=1e-6) and (a - b).volume < 1e-3 * a.volume
