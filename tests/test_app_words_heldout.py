"""Requests and change-box phrases written before the reader was opened (tests/data/words_heldout.json): what the window must make of them."""
import json
import math
import os
import re

import pytest

from phlasma.app import make_spec, parse

DATA = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "words_heldout.json"), encoding="utf-8"))
LENGTH = ("size_", "outside_d", "lip")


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


def wrong_request(c):
    """what an answer gets wrong, or "" """
    r = parse.parse(c["text"])
    got, asked = verdict(r)
    bad = []
    inputs = {i["key"]: i for i in r.get("inputs") or []}
    if c.get("round") and "outside_d" not in inputs:
        bad.append("not round")
    if got != c["expect"]:
        return "; ".join([*bad, f"{got}, not {c['expect']}: {asked}"])
    if got == "ask":
        if not any(re.search(rx, asked, re.I) for rx in c["about"]):
            bad.append(f"asks about something else: {asked}")
        return "; ".join(bad)
    have = numbers({k: v for k, v in r["job"].items() if k not in ("text", "spec")}) + numbers({k: v for k, v in r["job"]["spec"].items() if k not in ("text", "assumed")})
    lost = [n for n in c["holds"] if not any(math.isclose(n, abs(h), rel_tol=2e-3) for h in have)]
    told = " ".join(r.get("unused") or []).lower()
    spec = make_spec.resolve(r["job"])["spec"]
    bad += [f"lost {lost}"] if lost else []
    bad += [f"says nothing of {w}" for w in c["left_out"] if w.lower() not in told]
    bad += [f"unread {r['unread']}"] if r.get("unread") else []
    if c.get("lip") and not any("lip" in k for k in inputs):
        bad.append("no lip")
    for k in ("material", "process"):
        if c.get(k) and not re.search(c[k], str(spec.get(k)), re.I):
            bad.append(f"{k} is {spec.get(k)}")
    if c.get("unit"):
        bad += [f"{k} in {i.get('show_unit') or i['unit']}" for k, i in inputs.items() if k.startswith(LENGTH) and (i.get("show_unit") or i["unit"]) != c["unit"]]
    return "; ".join(bad)




def wrong_change(c):
    job = parse.parse(DATA["bases"][c["base"]])["job"]
    e = parse.edit(c["text"], "make", job)
    if not e or e.get("refused"):
        return f"refused: {e and e['refused']}"
    bad, left = [], dict(e["set"])
    kg = {i["key"] for i in make_spec.inputs(e["job"]) if i["unit"] == "kg"}          # a load asked for in kilograms is held in them
    for key, want in c["want"].items():
        k = next((k for k in left if re.search(key, k)), None)
        if k is None:
            bad.append(f"{key} not set")
            continue
        v = left.pop(k) * (9.80665 if k in kg else 1)
        ok = re.search(want, str(v), re.I) if isinstance(want, str) else isinstance(v, (int, float)) and math.isclose(v, want, rel_tol=2e-3)
        bad += [] if ok else [f"{k} is {v}, not {want}"]
    bad += [f"also set {left}"] if left else []
    unread = " ".join(map(str, e.get("unread") or [])).lower()
    bad += [f"says nothing of {w}" for w in c["unread"] if w not in unread]
    bad += [f"unread {unread}"] if unread and not c["unread"] else []
    if not bad:
        try:
            make_spec.resolve(e["job"])
        except Exception as x:          # the change was taken but can't be started
            bad.append(f"can't start: {x}")
    return "; ".join(bad)


@pytest.mark.parametrize("c", DATA["requests"], ids=[c["text"][:60] for c in DATA["requests"]])
def test_a_request(c):
    assert not wrong_request(c)


@pytest.mark.parametrize("c", DATA["changes"], ids=[c["text"] for c in DATA["changes"]])
def test_a_change(c):
    assert not wrong_change(c)
