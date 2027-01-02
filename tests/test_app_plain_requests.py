"""What ordinary people type (tests/data/plain_requests.json, written before the reader was opened) against what the window answers."""
import json
import math
import os
import re

import pytest

from phlasma.app.make_spec import furniture
from phlasma.app.parse import parse

CASES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "plain_requests.json"), encoding="utf-8"))["requests"]


def numbers(x):
    """every number in an answer, those inside worked-out sums as well ("120 - 2*12")"""
    if isinstance(x, dict):
        return [n for v in x.values() for n in numbers(v)]
    if isinstance(x, (list, tuple)):
        return [n for v in x for n in numbers(v)]
    if isinstance(x, str):
        return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", x)]
    return [float(x)] if isinstance(x, (int, float)) and not isinstance(x, bool) else []


def verdict(r):
    asked = " ".join([*(m["question"] for m in r.get("missing") or []), r.get("refused") or ""])
    if r.get("verb") and not r.get("refused") and not r.get("missing"):
        return "made", asked
    return ("ask" if "?" in asked else "no"), asked


def wrong(c):
    """what an answer gets wrong, or "" """
    r = parse(c["text"])
    got, asked = verdict(r)
    if got != c["expect"]:
        return f"{got}, not {c['expect']}: {asked}"
    if got == "no":
        return f"offers {r['near']}" if r.get("near") and not furniture(c["text"]) else ""          # furniture is answered with what can be made for it
    if got == "ask":
        return "" if any(re.search(rx, asked, re.I) for rx in c["about"]) else f"asks about something else: {asked}"
    job = {k: v for k, v in r["job"].items() if k != "text"}
    have = numbers({k: {a: b for a, b in v.items() if a not in ("text", "assumed")} if k == "spec" else v for k, v in job.items()})
    lost = [n for n in c["holds"] if not any(math.isclose(n, abs(h), rel_tol=2e-3) for h in have)]
    told = " ".join(r.get("unused") or [])
    quiet = [w for w in c["left_out"] if w.lower() not in told.lower()]
    return "; ".join([*([f"lost {lost}"] if lost else []), *([f"says nothing of {quiet}"] if quiet else []), *([f"unread {r['unread']}"] if r.get("unread") else [])])


# read wrongly today, and why. Take a line out when it is fixed; never add one to make a change pass
KNOWN = {
    "6082 plate": "6082 has no record of its own, so its name is asked about, though another grade would do",
    "phone stand": "a stand is not a part the window makes, and it says so instead of asking",
    "hook for a coat": "the screw and the reach are assumed, where a person would be asked",
}


def known(c):
    return next((why for k, why in KNOWN.items() if all(w in c["text"].lower() for w in k.split())), None)


@pytest.mark.parametrize("c", CASES, ids=[c["text"][:50] for c in CASES])
def test_a_plain_request_is_read_or_asked_about(c):
    bad = wrong(c)
    if bad and known(c):
        pytest.xfail(known(c))
    assert not bad


def test_there_are_enough_requests_and_few_known_misses():
    assert len(CASES) >= 40 and sum(known(c) is not None for c in CASES) == len(KNOWN)


def value(r, label):
    return [i["value"] for i in r["inputs"] if i["label"] == label]


@pytest.mark.parametrize("text, size", [
    ("plate 140 x 90 x 6 mm with four 7 mm holes on a 116 x 66 mm pattern", 7),
    ("an aluminium plate 120 x 80 x 6 mm with a 6.5 mm hole in each corner, 12 mm from the edges", 6.5),
])
def test_plain_hole_sizes_are_kept(text, size):
    r = parse(text)
    assert r["verb"] == "make" and not r["refused"] and size in value(r, "Hole diameter")


@pytest.mark.parametrize("text, marked, rest", [
    ("waterproof box 120 x 80 x 50 mm with 3 mm walls in ABS", ["waterproof"], "box 120 x 80 x 50 mm with 3 mm walls in ABS"),
    ("plate 140 x 90 x 6 mm with a 7 mm hole on a 116 x 66 mm pattern", ["a 7 mm hole", "116 x 66 mm pattern"], "plate 140 x 90 x 6 mm with four 7 mm holes on a 116 x 66 mm pattern"),
    ("a steel and aluminium plate 100 x 60 x 5 mm", ["steel", "aluminium"], None),
])
def test_an_unclear_word_is_marked_in_the_persons_own_sentence(text, marked, rest):
    r = parse(text)
    assert [text[a:b] for a, b in r["unclear"]] == marked and r["refused"].count("?") == 1
    assert (r["rest"] or {}).get("text") == rest
    if rest:
        assert parse(rest)["verb"] == "make"


def test_a_missing_size_is_asked_for_and_never_guessed():
    from phlasma.app import make_spec
    r = parse("plate 140 x 90 mm with four 5 mm holes 116 by 66 mm apart")
    assert value(r, "Thickness") == [None] and [m["question"] for m in r["missing"]] == ["How thick is it?"]
    with pytest.raises(make_spec.BadJob):
        make_spec.resolve(r["job"])


def test_a_word_that_only_describes_is_left_out_and_said():
    r = parse("A wall bracket for a wooden shelf, 180 mm deep, that carries 300 N, fixed with two M5 screws")
    assert r["verb"] == "make" and not r["refused"] and any("wooden" in n for n in r["unused"])


@pytest.mark.parametrize("text", ["a birch plywood plate 100 x 60 x 12 mm", "a plate 100 x 60 x 12 mm, birch ply", "a white oak plate 100 x 60 x 12 mm"])
def test_the_woods_with_figures_are_read(text):
    assert parse(text)["verb"] == "make"


def test_wood_alone_is_asked_about_with_a_way_on():
    r = parse("a wooden box 200 x 120 x 60 mm with walls 6 mm thick")
    assert "Which wood" in r["refused"] and parse(r["rest"]["text"])["verb"] == "make"


@pytest.mark.parametrize("text", ["a hinge for a cabinet door"])
def test_nothing_near_is_offered_when_nothing_is(text):
    assert not parse(text).get("near")


@pytest.mark.parametrize("text, wood", [("A walnut stool 18 inches tall that holds 100 kg", "walnut"), ("a table leg for an oak table, 720 mm high", "oak"), ("a birch plywood chair leg", "birch plywood")])
def test_furniture_gets_one_sentence_and_things_to_make_from_its_wood(text, wood):
    r = parse(text)
    assert r["refused"].count(".") == 1 and len(r["near"]) >= 2
    for t in r["near"]:
        q = parse(t)
        assert wood in t.lower() and q["verb"] == "make" and not q["refused"] and not q["missing"]


def test_what_was_assumed_is_said_plainly():
    from phlasma.app.taken import say
    line = say({"key": "material", "value": "6061_T6", "why": "the request names no material"})
    assert line.startswith("Material: 6061") and line.endswith("because you didn\u2019t name one.")


def hints():
    from phlasma.app import catalog
    from phlasma.app.make_spec import NEAR
    return list(dict.fromkeys([c["example"] for c in catalog.CATALOG.values() if c.get("example") and c.get("module") != "garment"] + [t for _, l in NEAR for t in l]))


@pytest.mark.parametrize("text", hints())
def test_what_the_window_suggests_is_understood(text):
    """under a part it says: Say a change, like "depth 75 mm". Every label it can name there has to work when it is typed back"""
    from phlasma.app import catalog, units as U
    from phlasma.app.parse import edit
    r = parse(text)
    assert r["verb"] and not r["refused"]
    made = r["verb"] == "make"
    job = r["job"] if made else {**r["job"], **{a["key"]: a["value"] for a in r["assumed"]}}
    ins = r.get("inputs") or [{**i, "value": job.get(i["key"], i["default"])} for i in catalog.CATALOG[r["verb"]]["inputs"]]
    unit, seen = U.Units(r.get("units") or {}, ins), set()
    for i in ins:
        name = i["label"].split(",")[0].lower()
        if i["type"] != "number" or not i["value"] or name in seen:          # two sizes of one name: the words mean the first
            continue
        seen.add(name)
        new = min(i["max"], max(i["min"], round(i["value"] * 1.25 / i["step"]) * i["step"]))
        if new == i["value"]:
            continue
        v, u = U.shown(new, i["unit"], unit.of(i["key"], i["unit"]))
        e = edit(f"{name} {v:g} {u}", r["verb"], job, unit)
        assert set(e["set"]) == {i["key"]} and not e["unread"], f"{name} {v:g} {u}"


def test_a_part_with_no_load_is_given_one_and_says_where_it_took_it():
    from phlasma.app.parse import edit
    job = parse("A steel plate 120 by 80 mm, 6 mm thick, with four M6 holes")["job"]
    e = edit("holds 200 N", "make", job, None)
    assert e["start"]["request"] and e["job"]["spec"]["loads"] and "didn\u2019t say where" in e["start"]["say"]
    both = edit("10 mm thick, holds 200 N and paint it blue", "make", job, None)
    assert both["job"]["spec"]["loads"] and "Thickness" in both["understood"] and any("paint" in u for u in both["unread"])


def test_wood_screws_can_be_countersunk():
    from phlasma.app.parse import edit
    job = parse("An oak shelf bracket, 200 mm deep, that holds 20 kg, two screws")["job"]
    e = edit("countersink the screws", "make", job, None)
    assert e["set"] == {"i0_head": "sunk"} and not e["unread"]


@pytest.mark.parametrize("say, want", [("20 mm wider", {"size_y": 60.0}), ("10% wider", {"size_y": 44.0}), ("make it deeper by 20 mm", {"size_x": 120.0}), ("twice the load", {"load0": 400.0}), ("half the load", {"load0": 100.0})])
def test_a_change_counts_from_what_is_drawn(say, want):
    """a size the solver chose has no number in the request: "20 mm wider" used to make the bracket 20 mm wide"""
    from phlasma.app.parse import edit
    job = parse("An L bracket in 6061 that holds 200 N at 80 mm from the wall, two M6 bolts")["job"]
    assert edit(say, "make", job, None, {"size_x": 100.0, "size_y": 40.0, "size_z": 60.0})["set"] == want
    blind = edit("20 mm wider", "make", job, None)
    assert not blind["set"] and blind["missing"][0]["key"] == "size_y"


def test_a_board_is_made_wider_and_an_unloaded_part_asks_for_a_load():
    from phlasma.app.parse import edit
    job = parse("An oak shelf bracket, 200 mm deep, 30 mm thick, that holds 20 kg, two screws")["job"]
    assert edit("10 mm wider", "make", job, None)["set"] == {"size_y": 40.0}
    flat = parse("A steel plate 120 by 80 mm, 6 mm thick, with four M6 holes")["job"]
    assert "holds 200 N" in edit("a bit stronger", "make", flat, None)["refused"]
