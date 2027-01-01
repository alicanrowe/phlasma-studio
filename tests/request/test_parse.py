"""The request reader: units, spec schema, grounding, the English parser, and the contract for an outside model's answer. Every expected value below was written down from the sentence, not copied from the output."""
import copy
import json
import os
import re
import subprocess
import sys

import pytest

from phlasma.core.jobs import BadJob
from phlasma.request import llm_spec, schema
from phlasma.request.parse import parse
from phlasma.request.units import tokenize

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")


def spec(text):
    r = parse(text)
    assert r["refused"] is None, r["refused"]
    assert r["verb"] == "make"
    return r["job"]["spec"]


def face(s, iid):
    return next(f for f in s["interfaces"] if f["id"] == iid)


def near(a, b):
    return a == b if a is None or isinstance(a, (str, bool, list)) else abs(a - b) < 2e-3 * max(1, abs(b))


def has(f, **k):
    for key, v in k.items():
        assert near(f[key], v), (key, f[key], v)


# ---------------------------------------------------------------- units
@pytest.mark.parametrize("text, kind, value", [
    ('3/8"', "L", 9.525), ("1 1/2 inch", "L", 38.1), ("2.5 cm", "L", 25.0), ("half an inch", "L", 12.7), ("1/4 in", "L", 6.35), ("10 lbf", "F", 44.482216), ("2 kN", "F", 2000.0), ("3 kg", "K", 3000.0), ("40 lbs", "K", 18143.695),
    ("5 Nm", "T", 5000.0), ("5 N m", "T", 5000.0), ("M5", "S", "M5"), ("2 MPa", "P", 2.0), ("608 bearing", "B", "608")])
def test_units(text, kind, value):
    t = [t for t in tokenize(text) if t["k"] == kind]
    assert t and near(t[0]["v"], value)


def test_a_chain_shares_its_unit_and_a_count_is_not_a_fraction():
    assert [t["v"] for t in tokenize("60 x 40 mm") if t["k"] == "L"] == [60.0, 40.0]
    assert [t["v"] for t in tokenize('two 3/8 inch bolts') if t["k"] in "CLU"][0] == 2
    assert has(face(spec('L bracket in 1/8" aluminum, 2" legs, 1" wide, one 1/4" hole per leg'), "mount"), d_mm=6.35, count=1) is None


# ---------------------------------------------------------------- schema and grounding
BASE = {"interfaces": [{"id": "m", "role": "fixed", "kind": "bolt_pattern", "normal": "-x", "at": [0, 0, 0], "screw": "M5", "count": 2, "layout": "line", "dx": 40}]}


def test_defaults():
    s = schema.validate(BASE)
    assert s["loads"] == s["assumed"] == s["unsupported"] == [] and s["material"] is None and s["interfaces"][0]["hole"] == "clearance"
    assert BASE["interfaces"][0].get("hole") is None          # the input is not changed


@pytest.mark.parametrize("change, word", [
    (lambda s: s.update(colour="red"), "colour"), (lambda s: s.update(material="cheese"), "material"), (lambda s: s["interfaces"][0].update(normal="up"), "normal"), (lambda s: s["interfaces"][0].update(screw="M5.7"), "screw"),
    (lambda s: s["interfaces"][0].update(at=[1, 0, 0]), "must sit at"), (lambda s: s.update(loads=[{"on": "x", "force_n": [0, 0, 1]}]), "x"), (lambda s: s["interfaces"][0].update(dx=float("nan")), "dx"),
    (lambda s: s["interfaces"].append({"id": "b", "role": "mate", "kind": "bore", "normal": "+y", "at": [0, 0, 0]}), "d_mm"), (lambda s: s["interfaces"].append(dict(s["interfaces"][0])), "twice"), (lambda s: s.clear(), "nothing to build")])
def test_a_bad_spec_names_the_key(change, word):
    s = copy.deepcopy(BASE)
    change(s)
    with pytest.raises(BadJob, match=word):
        schema.validate(s)


def test_grounding():
    text = "bracket, two M5 screws 40 mm apart"
    assert schema.ground(BASE, text)["unused_numbers"] == []
    assert schema.ground(BASE, text + ", 90 mm long")["unused_numbers"] == ["90 mm"]
    with pytest.raises(BadJob, match="not in the request"):
        schema.ground(BASE, "bracket, two M5 screws")
    ok = {**BASE, "assumed": [{"key": "interfaces.m.dx", "value": 40, "why": "chosen"}]}
    assert schema.ground(ok, "bracket, two M5 screws")["unused_numbers"] == []
    with pytest.raises(BadJob, match="derived"):          # the sum has to be right
        schema.ground({**BASE, "derived": [{"key": "interfaces.m.dx", "value": 40, "expr": "60 - 2*8", "why": ""}]}, "bracket 60 mm wide, two M5 screws 8 mm from the edges")


# ---------------------------------------------------------------- the parser: what the sentence says
def test_wall_bracket():
    s = spec("Aluminium bracket, fits within 100 x 60 x 80 mm, fixed by two M6 screws to a wall, carries 300 N down at 70 mm from the wall, safety factor at least 2.5, weight below 200 g")
    has(face(s, "mount"), normal="-x", screw="M6", count=2)
    has(face(s, "load"), at=[70.0, 0, None])
    assert [w["force_n"] for w in s["loads"]] == [[0, 0, -300]]
    assert s["limits"]["min_safety_factor"] == 2.5 and s["limits"]["max_mass_g"] == 200
    assert s["size_mm"] == {"x": {"max": 100}, "y": {"max": 60}, "z": {"max": 80}} and s["material"] == "6061_T6"


def test_a_mass_is_a_weight():
    s = spec("Shelf bracket, 250 mm deep, 40 lbs per bracket, three #10 screws")
    assert near(s["loads"][0]["force_n"][2], -40 * 0.45359237 * 9.80665) and face(s, "mount")["count"] == 3 and s["size_mm"]["x"]["eq"] == 250


def test_two_loads_keep_their_own_direction():
    assert [w["force_n"] for w in spec("Wall bracket, load 50 N down and 20 N sideways at 80 mm from the wall, 2x M5")["loads"]] == [[0, 0, -50], [0, 20, 0]]


def test_plate_holes_from_the_edges():
    s = spec("Plate 150 x 100 x 6 mm, 4 M6 clearance holes 10 mm from the edges, 30 mm bore H7 in the centre, 6061-T6, CNC")
    has(face(s, "mount"), dx=130, dy=80, count=4, screw="M6")
    has(face(s, "bore"), d_mm=30, fit="H7")
    assert s["process"] == "cnc" and s["size_mm"]["z"]["eq"] == 6


def test_grid_slot_pocket_and_offset_hole():
    f = face(spec("Plate 200 x 200 x 10 mm with a 3x3 grid of M8 tapped holes, 60 mm pitch"), "mount")
    assert f["count"] == 9 and f["hole"] == "tapped" and sorted(map(tuple, f["points"]))[0] == (-60, -60)
    has(face(spec("6 mm thick plate with a slot 8 x 40 mm and two M5 holes 80 mm apart, 100 x 30"), "slot"), w_mm=8, l_mm=40)
    has(face(spec("Plate 100 x 100 x 10 with a 40 mm diameter pocket 5 mm deep in the middle, 6061"), "bore"), kind="cavity", d_mm=40, depth_mm=5)
    assert face(spec("plate 100x50x5 with a 20 mm hole 30 mm from the left end"), "bore")["at"][:2] == [-20, 0]
    assert face(spec("plate 60x60x4 with a 32 mm hole offset 10 mm up from the center"), "bore")["at"][:2] == [0, 10]


def test_round_parts():
    s = spec("Round flange 100 mm OD, 30 mm bore, 12 mm thick, 6 x 9 mm holes on an 80 mm PCD")
    has(face(s, "mount"), count=6, d_mm=9, bcd_mm=80, layout="circle")
    has(face(s, "bore"), d_mm=30)
    assert s["size_mm"] == {"x": {"eq": 100}, "y": {"eq": 100}, "z": {"eq": 12}}
    s = spec("Round cover plate 120 mm across, 6 mm thick, six M5 holes on a 100 mm bolt circle")
    assert s["size_mm"]["x"]["eq"] == s["size_mm"]["y"]["eq"] == 120
    s = spec('Aluminum tube spacer: OD 3/4", ID 1/2", length 2 1/4"')
    assert near(s["size_mm"]["x"]["eq"], 19.05) and near(s["size_mm"]["z"]["eq"], 57.15) and near(s["interfaces"][0]["d_mm"], 12.7)
    s = spec("Bushing 25 OD 16 ID 30 long")
    assert s["size_mm"]["x"]["eq"] == 25 and s["interfaces"][0]["d_mm"] == 16 and any(a["key"] == "units" for a in s["assumed"])


def test_links_and_levers():
    s = spec("A flat bar link, 6 mm thick, 25 mm wide, two 10 mm holes 120 mm apart, 3 kN in tension, mild steel")
    assert [f["d_mm"] for f in s["interfaces"]] == [10, 10] and s["interfaces"][1]["at"][0] == 120 and s["loads"][0]["force_n"] == [3000, 0, 0]
    s = spec("Steel lever 150 mm, 14 mm bore one end, 8 mm hole other end, 200 N at the end, no more than 300 g")
    assert [f["d_mm"] for f in s["interfaces"]] == [14, 8] and s["interfaces"][1]["at"][0] == 150 and s["limits"]["max_mass_g"] == 300


def test_clevis_channel_holder_hook_peg():
    s = spec("clevis for 1/2 inch pin, 5/8 inch gap, 1000 lbf pull, four 3/8 inch bolts on 3 x 2 inch pattern, A36")
    has(face(s, "pin"), d_mm=12.7, normal="+y")
    assert near(s["loads"][0]["force_n"][2], 4448.22) and near(s["stated_dims"][0]["value"], 15.875) and near(face(s, "mount")["dx"], 76.2)
    s = spec("U-channel bracket 50 mm wide inside, 40 mm tall, 60 mm long, 3 mm steel, two M5 holes in the base")
    assert {"what": "gap", "value": 50.0, "of": None, "op": "eq"} in s["stated_dims"] and "y" not in s["size_mm"]
    s = spec("ceiling bracket holding a 40 mm pipe 120 mm below the ceiling, 15 kg, two M8 anchors")
    has(face(s, "mount"), normal="+z", screw="M8")
    has(face(s, "held"), d_mm=40, at=[0, 0, -120.0])
    s = spec("Peg for a wall, 12 mm diameter, sticks out 60 mm, holds 3 kg, two countersunk M4 screws")
    has(face(s, "peg"), kind="boss", d_mm=12, length_mm=60)
    assert face(s, "mount")["countersunk"]
    assert face(spec("Ceiling hook, 20 kg, single M8 bolt, stainless"), "mount")["normal"] == "+z"


def test_motor_block_box():
    s = spec("Motor bracket for a NEMA 17 stepper, bolts to an aluminium extrusion with two M5 screws")
    has(face(s, "motor"), dx=31, dy=31, screw="M3")
    assert s["material"] is None          # the extrusion is aluminium, the bracket is not said to be
    has(face(spec("Bracket to mount a 608 bearing 30 mm above the base, two M4 screws 40 mm apart"), "held"), d_mm=22, at=[0, 0, 30.0])
    s = spec("Tray 200 x 120 x 30 mm with 2 mm walls in ABS")
    has(s["interfaces"][0], kind="cavity", w_mm=196, l_mm=116, depth_mm=28)


def test_every_default_is_listed():
    s = spec("Wall bracket, load 50 N at 80 mm from the wall, 2x M5")
    keys = {a["key"] for a in s["assumed"]}
    assert {"material", "interfaces.mount.dy", "loads.0.direction"} <= keys


# ---------------------------------------------------------------- nothing is dropped
@pytest.mark.parametrize("text, word", [
    ("Box 100 x 60 x 40 mm outside with 2 mm walls and a lid", "lid"), ("Triangular gusset plate 80 x 80 x 4 mm", "Triangular"), ("Wall bracket with slots for M6, holds 10 kg, 100 mm out", "slots"), ("Plate 80x60x3, 2 deg draft", "draft"),
    ("Bracket with 50 N, 40 mm out from wall, tolerance ±0.1 mm", "±0.1"), ("A wall bracket, 150 mm reach, 25 kg, temperature 120°C", "120"), ("Bracket to carry 200 N at 45 degrees, 50 mm out", "45 degrees"), ("Lever with splined bore 10 mm", "splined"),
    ("A bushing with 12 mm bore H7, 18 mm outside diameter and 20 mm length, bronze", "bronze"), ("Make a hinge 50 mm long", "hinge"), ("Simple cable clip for a 6 mm cable", "clip"), ("Plate 100 x 50 x 5 mm in steel and aluminium", "two materials"),
    ("Bushing 25 mm OD 16 mm ID 30 mm long with a flange", "flange"), ("bracket for my motor, the usual one, you know the size", "usual"), ("Shelf bracket for two shelves, 10 kg each, 200 mm deep", "two")])
def test_what_cannot_be_read_is_refused_by_name(text, word):
    assert word in parse(text)["refused"]


@pytest.mark.parametrize("text, word", [("Plate with 4 M5 holes at 30 mm spacing", "thick"), ("I need a bracket, nothing fancy, 3 holes, holds 100 N", "How far"), ("A 5mm thick laser cut steel plate, 200 x 100, with 4 holes", "screw size"),
                                        ("something to hold my stuff in the garage", "What part"), ("Bracket hangs off a wall, clears a 1 inch pipe, holds 30 lbs, 8 inches out", "25.4 mm pipe run"), ("I want a heavy duty wall bracket for my TV", "What does it carry")])
def test_what_is_missing_is_asked(text, word):
    assert word in parse(text)["refused"]


NOISE = ["with a 7.3 mm gizmo", "and 11.7 kg of ballast somewhere", "blorped", "with two frobs", "at 13.3 degrees"]


@pytest.mark.parametrize("noise", NOISE)
@pytest.mark.parametrize("text", ["Plate 100 x 60 x 5 mm with four M5 holes at the corners", "L bracket, two M5 screws 40 mm apart, 60 mm wide, 50 N at 60 mm from the wall", "Spacer 20 mm OD, 8 mm bore, 30 mm long", "Link 8 mm thick, two 10 mm holes 90 mm apart"])
def test_an_extra_phrase_never_vanishes(text, noise):
    """the same request with a phrase it cannot use: refused, or (a load) used"""
    plain = parse(text)
    r = parse(f"{text}, {noise}")
    assert plain["refused"] is None
    assert r["refused"] or len(r["job"]["spec"]["loads"]) > len(plain["job"]["spec"]["loads"])


def test_same_text_same_spec_and_bad_input():
    t = "Plate 100 x 60 x 5 mm with four M5 holes at the corners"
    assert json.dumps(parse(t)) == json.dumps(parse(t))
    for bad in ("", "   ", None, 5):
        with pytest.raises(BadJob):
            parse(bad)
    for junk in ("?", "(((", "1/0 inch plate", "M0", "9" * 400 + " mm plate", "plate " * 300):
        assert parse(junk)["refused"]


# ---------------------------------------------------------------- requests an existing generator covers
@pytest.mark.parametrize("text, verb, want", [
    ("screw jack to lift 500 N through 150 mm at 5 mm/s", "screw_jack", {"load_n": 500, "stroke_mm": 150, "speed_mm_s": 5}),
    ("C-clamp that opens 60 mm, throat 40 mm deep, 1.5 kN clamping force", "clamp", {"opening_mm": 60, "throat_mm": 40, "force_n": 1500})])
def test_routes(text, verb, want):
    r = parse(text)
    assert r["verb"] == verb and r["refused"] is None
    assert {k: r["job"][k] for k in want} == want


# ---------------------------------------------------------------- an outside model's answer
def test_prompt_is_complete_and_its_examples_hold():
    p = llm_spec.prompt('a plate called "x"')
    assert p.rstrip().endswith("Answer:") and '"a plate called \\"x\\""' in p and json.dumps(llm_spec.json_schema()) in p
    (t1, s1), (t2, s2) = llm_spec.EXAMPLES
    assert llm_spec.accept(json.dumps(s1), t1)["refused"] is None
    r = llm_spec.accept(s2, t2)
    assert "handle" in r["refused"] and "pressure" in r["refused"]
    mine, theirs = spec(t1), llm_spec.accept(s1, t1)["job"]["spec"]          # both readers agree on the first example
    assert mine["interfaces"] == theirs["interfaces"] and mine["loads"] == theirs["loads"] and mine["size_mm"] == theirs["size_mm"]


def test_a_spec_from_the_parser_is_accepted():
    for t in ("Link 8 mm thick, two 10 mm holes 90 mm apart", "Peg for a wall, 12 mm diameter, sticks out 60 mm, holds 3 kg, two countersunk M4 screws"):
        assert llm_spec.accept(spec(t), t)["refused"] is None


@pytest.mark.parametrize("change, word", [
    (lambda s: s["interfaces"][0].update(dx=55), "not in the request"), (lambda s: s.update(loads=[], derived=[]), "8 kg"), (lambda s: s.update(material="A36", assumed=[a for a in s["assumed"] if a["key"] != "material"]), "Aluminium"),
    (lambda s: s["interfaces"][0].update(hole="tapped"), "tapped"), (lambda s: s["loads"][0].update(force_n=[0, 0, 78.4532]), "down"), (lambda s: s.update(limits={}), "0.3 mm"),
    (lambda s: (s["loads"].append({"on": "load", "force_n": [0, 500, 0]}), s["assumed"].append({"key": "loads.1.force_n", "value": [0, 500, 0], "why": "to be safe"})), "has to come from the request"),
    (lambda s: s.update(process="laser", size_mm={}), "60 mm"), (lambda s: s.update(shape="nice"), "shape")])
def test_a_wrong_answer_is_refused(change, word):
    t, s = llm_spec.EXAMPLES[0]
    s = copy.deepcopy(s)
    change(s)
    assert word in llm_spec.accept(s, t)["refused"]


@pytest.mark.parametrize("answer", ["", "no", "[1]", "{", '{"schema": NaN}', None, 3, "{" * 5000, "x" * 300_000])
def test_an_answer_that_is_not_a_spec(answer):
    r = llm_spec.accept(answer, "a plate")
    assert r["refused"] and r["job"] == {}


def test_the_tool_checks_an_answer_and_retries_once(tmp_path):
    t, s = llm_spec.EXAMPLES[0]
    (tmp_path / "a.json").write_text("```json\n" + json.dumps(s) + "\n```")
    tool = os.path.join(ROOT, "tools", "request_llm.py")
    r = subprocess.run([sys.executable, tool, t, "--answer", str(tmp_path / "a.json"), "--out", str(tmp_path / "job.json")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads((tmp_path / "job.json").read_text())["spec"]["name"] == "l-bracket"
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import request_llm
    sent = []

    def call(bid, messages):
        sent.append(len(messages))
        return "sorry" if len(sent) == 1 else json.dumps(s)
    assert request_llm.read(t, "any", call=call)["refused"] is None and sent == [1, 3]


def test_the_library_calls_no_model():
    for f in ("parse", "schema", "llm_spec", "units", "lexicon", "frames"):
        src = open(os.path.join(ROOT, "phlasma", "request", f + ".py"), encoding="utf-8").read()
        assert not re.search(r"^\s*(?:from|import) .*(?:router|urllib|http|subprocess|socket|requests)", src, re.M)


@pytest.mark.skipif(not os.path.exists("/home/user/devset/dev.json"), reason="development requests are not in the repo")
def test_dev_set_verdicts():
    """refuse items are refused; the floor for the parts is what was reached when this was written, so a loss shows"""
    dev = json.load(open("/home/user/devset/dev.json"))
    got = {d["id"]: parse(d["text"])["refused"] is None for d in dev}
    assert not any(got[d["id"]] for d in dev if d["expect"] == "refuse")
    assert sum(got[d["id"]] for d in dev if d["expect"] == "part") >= 14


@pytest.mark.parametrize("text, hole", [("Standoff tapped M5, 20 mm long, 10 mm OD", "tapped"), ("M6 spacer, tapped, 12 mm OD 10 mm long aluminium", "tapped"), ("M3 standoff, 20 mm long, 8 mm OD, threaded", "tapped"), ("M6 spacer 12 mm OD 10 mm long aluminium", "clearance")])
def test_threaded_or_clear(text, hole):
    assert spec(text)["interfaces"][0]["hole"] == hole
