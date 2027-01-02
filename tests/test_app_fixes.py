"""Fixes offered for a failed or refused run: each one really cures it, and one step less does not. Deterministic, CPU only."""
import json
import os

import pytest

pytest.importorskip("build123d")

from phlasma.app import fixes, runs  # noqa: E402

REFUSED = {"opening_mm": 80, "throat_mm": 60, "force_n": 5000, "hand_torque_nm": 5}
HELD = {"opening_mm": 80, "throat_mm": 60, "force_n": 2000, "hand_torque_nm": 5, "t_mm": [8, 8]}


def find(verb, job):
    with fixes.Quick(verb) as q:
        assert not q.works(job)
        return {c["text"]: c for c in fixes.candidates(verb, job, q)}


def test_smallest_move_is_on_the_grid_and_on_the_safe_side():
    assert fixes.smallest_move(lambda v: v >= 12.8, 5, 0.5, 20, 0.5, fixes.BOTH) == [13]
    assert fixes.smallest_move(lambda v: v <= 3124, 8000, 50, 12000, 50, fixes.DOWN) == [3100]
    assert fixes.smallest_move(lambda v: 7.9 < v < 9.1, 5, 0.5, 20, 0.5, fixes.BOTH) == [8]      # a window, not a one-way limit
    assert fixes.smallest_move(lambda v: False, 5, 0.5, 20, 0.5, fixes.BOTH) == []
    assert fixes.smallest_move(lambda v: True, 0.5, 0.5, 20, 0.5, fixes.DOWN) == []              # already at the end of the range


def test_refused_clamp():
    got = find("clamp", REFUSED)
    assert got["Hand torque from 5 to 8 N m"]["set"] == {"hand_torque_nm": 8}                    # M8: 5000 N x 0.2 x 8 mm = 8 N m
    assert got["Clamp force from 5000 to 2800 N"]["set"] == {"force_n": 2800}                       # M8 makes 3125 N from 5 N m; 2800 leaves 1.1 times
    with fixes.Quick("clamp") as q:
        assert not q.works({**REFUSED, "hand_torque_nm": 7.5}) and not q.works({**REFUSED, "force_n": 3150}) and q.works({**REFUSED, "force_n": 2850}) and not q.works({**REFUSED, "force_n": 2850}, room=True)


def test_a_held_size_is_let_go():
    got = find("clamp", HELD)
    c = got["Unlock the plate thickness, now 8 mm"]
    assert c["set"] == {"t_mm": None} and c["change"] == 0 and "t_mm" not in fixes.merged(HELD, c["set"])
    assert got["Plate thickness from 8 to 16 mm"]["set"] == {"t_mm": [16, 16]}                   # the wall beside an M8 hole needs 4 mm each side, and 16 mm is sold
    assert fixes.stock_move(lambda t: t >= 12.5, 8, 50) == [15] and fixes.stock_move(lambda t: t <= 7, 8, 50) == [6]


def test_safety_factors_are_never_offered():
    assert not {k for v in fixes.HELPS.values() for k in v} & {"required_margin", "yield_factor", "design_factor", "safety_factor", "strength_factor", "margin", "n_frame"}
    got = find("pressure_vessel", {"pressure_mpa": 30, "inner_diameter_mm": 200, "length_mm": 150})
    assert got and all("factor" not in t for t in got)


def test_quick_mode_puts_the_engine_back():
    from phlasma.cad import mates, optimize, verify
    before = (verify.verify, optimize.free_search, mates.drive_effort)
    with fixes.Quick("spring") as q:
        q.works({"force_n": 40, "deflection_mm": 15, "max_od_mm": 20})
        assert verify.verify is not before[0]
    assert (verify.verify, optimize.free_search, mates.drive_effort) == before


def _run(tmp_path, monkeypatch, verb, job):
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path))
    rid, root = runs.new_run("cad", verb, job)
    runs.set_state(root, state="done")
    return rid, root


def test_no_fix_is_an_answer(tmp_path, monkeypatch):
    monkeypatch.setitem(fixes.HELPS, "spring", {"min_id_mm": fixes.DOWN})
    _, root = _run(tmp_path, monkeypatch, "spring", {"force_n": 1000, "deflection_mm": 100, "max_od_mm": 4})
    fixes.search(root)
    got = fixes.read(root)
    assert got["state"] == "done" and got["fixes"] == [] and "No single change" in got["note"]


def test_a_fix_is_run_in_full_and_handed_over(tmp_path, monkeypatch):
    """the one slow test here: two springs run, sealed and drawn"""
    pytest.importorskip("skfem")
    job = {"force_n": 400, "deflection_mm": 40, "max_od_mm": 20}
    monkeypatch.setitem(fixes.HELPS, "spring", {"max_od_mm": fixes.UP})
    rid, root = _run(tmp_path, monkeypatch, "spring", job)
    fixes.search(root)
    got = fixes.read(root)
    f = got["fixes"][0]
    assert got["state"] == "done" and f["result"] == "verified" and f["text"] == "Largest outside diameter from 20 to 30.5 mm"
    assert [i["id"] for i in runs.listing()] == [rid]                                            # the search's own runs stay out of the list
    assert fixes.adopt(rid, "spring", {**job, "max_od_mm": 31}, {}) is None
    assert fixes.adopt(rid, "spring", {**job, "max_od_mm": 30.5}, {"stated": ["max_od_mm"]}) == f["run"]
    assert {i["id"] for i in runs.listing()} == {rid, f["run"]} and runs.info(f["run"])["status"] == "verified"
    json.load(open(os.path.join(runs.root_of(f["run"]), "view", "view.json")))


def test_a_fix_stays_near_the_request_and_says_how_sure_it_is(tmp_path):
    job = {"load_n": 500, "stroke_mm": 150, "speed_mm_s": 30}
    with fixes.Quick("screw_jack") as q:
        got = list(fixes.candidates("screw_jack", job, q, ["load_n"]))
        assert got and all(c["far"] for c in got) and "lubrication" in q.none and "screw ends" in fixes._others("screw_jack", q.none, job)
    f = {"text": "x", "set": {"load_n": 400}, "result": "buildable", "run": None, "change": 0.2}
    for rows, title in (([f], "This should fix it"), ([f, f], "These should fix it"), ([{**f, "result": "verified"}] * 2, "Any one of these fixes it"), ([], "No small change fixes it")):
        fixes._write(fixes._path(str(tmp_path)), {"state": "done", "fixes": rows})
        assert fixes.read(str(tmp_path))["title"] == title


def test_one_number_governs_and_notes_stand_beside_the_checks():
    from phlasma.app import checks, sims
    low, high = sims._governs(124.3, 113.0, "why"), sims._governs(100.0, 113.0, "why")
    assert (low["mpa"], low["from"]) == (124.3, "check") and "why" in low["reason"] and (high["mpa"], high["from"]) == (113.0, "picture")          # never the smaller of the two
    job = {"max_od_mm": 100}
    assert "84.0 mm of play" in checks.caveat("spring", job, {"hole_play_mm": 84.0}) and checks.caveat("spring", {"max_od_mm": 16}, {"hole_play_mm": 0.8}) == ""
    assert "13 mm isn't" in checks.caveat("clamp", {}, {"rounded": {"t": 13.0}, "stock_plate": False}) and "13 mm" not in checks.caveat("clamp", {}, {"rounded": {"t": 15.0}, "stock_plate": True})
    assert "isn't checked" in checks.caveat("spur_gear", {"material": "6061_t6"}, {}) and "twist only" in checks.caveat("spur_gear", {}, {"surface_strength_mpa": 413.0})


def test_a_number_nobody_gave_moves_far_enough_to_keep_the_same_spare():
    """the torque of a hand was this program's guess: 8 N m just reaches 5,000 N and 11 N m keeps a tenth, as the smaller force does"""
    class Q:
        none = []

        def works(self, job, room=False):
            return job["hand_torque_nm"] >= (11 if room else 8)
    job = {"opening_mm": 80, "throat_mm": 60, "force_n": 5000, "hand_torque_nm": 5.0}
    got = {f["set"]["hand_torque_nm"]: f for f in fixes.candidates("clamp", job, Q(), ["opening_mm", "throat_mm", "force_n"]) if "hand_torque_nm" in f["set"]}
    assert set(got) == {11} and not got[11]["far"] and "tight" not in got[11]
    got = [f for f in fixes.candidates("clamp", job, Q(), list(job)) if "hand_torque_nm" in f["set"]]          # one that was asked for isn't moved that far; that it has nothing to spare is said
    assert [f["set"]["hand_torque_nm"] for f in got] == [8] and got[0]["tight"]
