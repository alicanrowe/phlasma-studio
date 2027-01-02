"""`cad reconcile`: the planted sheets are in tests/breakit/cases_fit5.py; here the edges of the job format and the way back to the STEP."""
import copy
import json
import math
import os

import pytest

from phlasma.cad.verbs import VERBS
from phlasma.core.jobs import run_verb
from tests.breakit.cases_fit5 import bend, wedge, yoke


def go(job, tmp_path, verb="reconcile"):
    r = run_verb("cad", verb, VERBS[verb], copy.deepcopy(job), str(tmp_path), echo=False)
    f = os.path.join(str(tmp_path), "reconciled.json")
    return r, json.load(open(f)) if os.path.exists(f) else None


def corner():
    """9.4, R12.5 and 8.3: taken as exact the corner stands at 8.24"""
    return {"points": {"O": [0, 0], "a": [-9.3, 0], "b": [-9.3, 30]}, "lines": {"w": ["a", "b"]}, "circles": {"c": ["O", 12.6]}, "constraints": [{"type": "fix", "p": "O"}, {"type": "vertical", "a": "w"}],
            "printed": [{"id": "x", "value": "9.4", "along": "x", "of": ["O", "w"]}, {"id": "r", "value": "12.5", "kind": "radius", "of": ["c"]}, {"id": "y", "value": "8.3", "along": "y", "of": ["O", {"meet": ["w", "c"], "near": [-9.4, 8.3]}]}]}


def test_three_numbers_one_corner(tmp_path):
    r, g = go(corner(), tmp_path)
    assert r["status"] == "ok"
    x, c = abs(g["points"]["a"][0]), g["circles"]["c"][1]
    assert abs(x - 9.4) <= .05 and abs(c - 12.5) <= .05 and abs(math.sqrt(c * c - x * x) - 8.3) <= .05
    assert abs(math.sqrt(12.5 ** 2 - 9.4 ** 2) - 8.3) > .05          # the trap


def test_same_answer_twice(tmp_path):
    a, b = (go(wedge(4)[0], tmp_path / k)[1] for k in "ab")
    assert a == b


def test_hold_and_cannot_hold(tmp_path):
    job = corner()
    job["printed"][1]["hold"] = True
    r, g = go(job, tmp_path / "a")
    assert r["status"] == "ok" and abs(g["circles"]["c"][1] - 12.5) < 1e-6
    for q in job["printed"]:
        q["hold"] = True
    r, _ = go(job, tmp_path / "b")
    assert r["failed_checks"] == ["held_exactly"]


def test_number_on_the_wrong_feature_is_seen_in_the_drawing(tmp_path):
    """the height between the tangent points hung on the free end of the wall: a shape exists, 30 mm from where the sheet draws it"""
    job, _ = bend(3)
    job["drawn_mm"] = 0.4
    assert go(job, tmp_path / "a")[0]["status"] == "ok"
    next(q for q in job["printed"] if q["id"] == "start").update(of=["O", "a"])
    r, _ = go(job, tmp_path / "b")
    assert r["failed_checks"] == ["near_the_drawing"]


def test_set_aside_is_kept_in_the_report(tmp_path):
    job, _ = yoke(4)
    q = next(q for q in job["printed"] if q["id"] == "left top")
    q["value"] = f"{float(q['value']) - 1:.1f}"
    r, g = go(job, tmp_path / "a")
    (c,) = r["checks"]["printed_numbers_agree"]["conflicts"]
    lo, hi = c["readings"]["left top"]["the_others_give"]
    assert g is None and lo < float(q["value"]) + 1 < hi and c["smallest"]
    job["set_aside"] = {"left top": "the last but one digit is smudged"}
    r, g = go(job, tmp_path / "b")
    assert r["status"] == "ok" and abs(r["metrics"]["set_aside"]["left top"]["is"] - float(q["value"]) - 1) < .2
    r = run_verb("cad", "part_check", VERBS["part_check"], {"step": os.devnull, "reconciled": str(tmp_path / "none.json")}, str(tmp_path / "c"), echo=False)
    assert r["status"] == "bad_job"


@pytest.mark.parametrize("change, says", [
    (lambda j: j["printed"][0].update(value=9.4), "string"),
    (lambda j: j["printed"][0].update(off=["O", "w"]), "unknown keys"),
    (lambda j: j["printed"][0].update(of=["O", "v"]), "'v'"),
    (lambda j: j["printed"][0].update(along="y"), "square to"),
    (lambda j: j["printed"].append(dict(j["printed"][0])), "twice"),
    (lambda j: j["constraints"].append({"type": "horizontal", "a": "w"}) or j["constraints"].append({"type": "distance", "p": "a", "q": "b", "d": 30.0}), "exact relations"),
    (lambda j: j.update(set_aside={"x": " "}), "set_aside"),
    (lambda j: j.update(point={}), "unknown keys"),
])
def test_bad_jobs_say_what_is_wrong(change, says, tmp_path):
    job = corner()
    change(job)
    r, _ = go(job, tmp_path)
    assert r["status"] == "bad_job" and says in r["error"]


def test_touch_is_refused_where_faces_cross(tmp_path):
    import build123d as bd

    from phlasma.cad.stated_dims import Gone, Part, resolve
    from phlasma.cad.part_check import _dir
    s = bd.Box(40, 20, 10) + bd.Pos(20, 0, 0) * bd.Cylinder(10, 10)
    good, bad = {"touch": [[0, 10, 0], [30, 0, 0]]}, {"touch": [[0, 8, 0], [30, 0, 0]]}
    d, p = resolve(Part(s), good, "t", _dir)[0]["line"]
    assert abs(d[2]) > .999 and abs(p[0] - 20) < 1e-6 and abs(p[1] - 10) < 1e-6
    s = bd.Box(40, 16, 10) + bd.Pos(20, 0, 0) * bd.Cylinder(10, 10)
    with pytest.raises(Gone):
        resolve(Part(s), bad, "t", _dir)
