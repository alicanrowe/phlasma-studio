"""What the window says: distances from a limit, refusals, versions, files, follow-up requests, chart labels. The engine's own refusals are made for real, so a
changed message that leaves the window with the raw one shows here."""
import json
import math
import os
import re

import pytest

from phlasma.app import catalog, charts, fixes, parse, runs, server, units, view, words as W
from phlasma.core.jobs import BadJob

CLAMP = {"opening_mm": 80, "throat_mm": 60, "force_n": 2000, "hand_torque_nm": 5}


def check(value, limit, op=">=", unit="x", status=None, name="Something holds", **kw):
    ok = value >= limit if op == ">=" else value <= limit
    return {"id": "R1", "name": name, "question": "Does it?", "status": status or ("pass" if ok else "fail"), "value": value, "limit": limit, "op": op, "unit": unit, "margin": None, "yes_no": False, "inputs": [], **kw}


def defaults(verb, **kw):
    return {**{i["key"]: i["default"] for i in catalog.CATALOG[verb]["inputs"] if i["required"]}, **kw}


@pytest.mark.parametrize("c, said", [
    (check(2.0983, 2), "1.05\u00d7 what's needed"), (check(0.8127, 2), "0.41\u00d7 what's needed"), (check(2.0, 2), "1\u00d7 what's needed"), (check(8.5, 1.5), "5.7\u00d7 what's needed"), (check(46, 1.5), "over 10\u00d7 what's needed"), (check(0, 1, "<="), "over 10\u00d7 what's needed"),
    (check(107, 130, "<=", "\u00b0C"), "1.21\u00d7 what's needed"), (check(169, 130, "<=", "\u00b0C"), "0.77\u00d7 what's needed"), (check(1300, 130, "<=", "MPa"), "0.1\u00d7 what's needed"), (check(1, 1, yes_no=True), "Yes"), (check(1, 1, status="open"), "not settled"), (check(1.999, 2), "0.999\u00d7 what's needed")])
def test_every_distance_is_said_in_one_unit(c, said):
    assert W.short(c) == said


def test_two_numbers_side_by_side_look_different_when_they_are():
    for a, b in ((0.99943, 0.995), (2.0004, 2), (1.0001, 1.0), (4166.7, 4166), (49912.5, 49912)):
        x, y = W.pair(a, b)
        assert x != y and math.copysign(1, float(x.replace(",", "")) - float(y.replace(",", ""))) == math.copysign(1, a - b)
    assert W.pair(2, 2) == ("2", "2")


def test_a_ratio_to_perfect_is_shown_as_how_far_off_and_the_record_keeps_its_number():
    c = check(0.99943, 0.995, name="Teeth are the right thickness")
    W.restate(c)
    assert c["value"] == pytest.approx(0.057) and c["limit"] == pytest.approx(0.5) and c["op"] == "<=" and c["recorded"] == {"value": 0.99943, "limit": 0.995, "op": ">=", "unit": "x"}
    again = dict(c)
    W.restate(c)
    assert c == again
    c["kind"] = "match"
    near = W.closest([{**c, "short": W.short(c)}, {**check(1.05, 1, name="Gears are wide enough"), "short": "1.05\u00d7 what's needed"}])
    assert near["text"] == "Closest to its limit: gears are wide enough, 1.05\u00d7 what's needed."


REFUSED = [("clamp", {"force_n": 5000}), ("clamp", {"hand_torque_nm": 20, "force_n": 12000}), ("stage", {"payload_kg": 30, "max_speed_mm_s": 300, "accel_mm_s2": 5000, "process_force_n": 300}), ("stage", {"payload_kg": 3, "max_speed_mm_s": 400, "accel_mm_s2": 5000}), ("spring", {"force_n": 1000, "max_od_mm": 5}), ("shaft_bearing", {"radial_load_n": 10000}),
           ("shaft_bearing", {"span_mm": 600, "radial_load_n": 600, "required_life_h": 100}), ("screw_jack", {"load_n": 10000, "stroke_mm": 1500}), ("screw_jack", {"load_n": 3000, "speed_mm_s": 50}), ("spur_gear", {"torque_nm": 500, "design_factor": 6, "pinion_rpm": 10000, "material": "304_annealed"}), ("pressure_vessel", {"pressure_mpa": 30, "inner_diameter_mm": 300, "yield_factor": 6}),
           ("shaft_key", {"torque_nm": 2000})]


@pytest.mark.parametrize("verb, kw", REFUSED)
def test_refusals_name_the_inputs_that_clash_in_a_makers_words(verb, kw, tmp_path):
    pytest.importorskip("build123d")
    from phlasma.core.cli import verbs
    job = defaults(verb, **kw)
    with pytest.raises(BadJob) as e:
        with fixes.Quick(verb) as q:
            q.fn({**job, "_dir": str(tmp_path)}, str(tmp_path), lambda *a, **k: None)
    assert verbs
    r = W.refusal(verb, job, str(e.value), catalog.inputs_for(verb, job, [k for k in job if k not in ("hand_torque_nm", "accel_mm_s2")]))
    assert r, str(e.value)
    assert not re.search(r"_|\bproof\b|factor|[CK] \d|\.0\b|von Mises|Tr\d", r["reason"]) and r["reason"].endswith("."), r["reason"]
    keys = [c["key"] for c in r["clash"]]
    assert keys and set(keys) & set(kw) and all(c["value_text"] and "_" not in c["value_text"] for c in r["clash"])


def test_an_assumed_input_in_a_clash_is_called_assumed():
    r = W.refusal("clamp", {**CLAMP, "force_n": 5000}, "clamp: no M6-M12 screw makes", catalog.inputs_for("clamp", {**CLAMP, "force_n": 5000}, ["force_n"], {"hand_torque_nm": "a guess"}))
    assert [(c["key"], c["assumed"]) for c in r["clash"]] == [("force_n", False), ("hand_torque_nm", True)] and "assumed, not asked for" in r["reason"] and r["chart"] == "hand-force"
    assert f"{charts._hand_force({**CLAMP, 'force_n': 5000})['point']['y']:.0f} N" in r["reason"]          # the sentence and the chart beside it say the same force


def test_versions_are_named_by_what_changed(tmp_path, monkeypatch):
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path))
    ids = []
    for job in (CLAMP, {**CLAMP, "opening_mm": 100}, {**CLAMP, "opening_mm": 100, "frame_material": "304_annealed", "a_mm": [30, 30]}, {**CLAMP, "opening_mm": 100}):
        rid, root = runs.new_run("cad", "clamp", job, parent=ids[-1] if ids else None)
        runs.release(root)
        ids.append(rid)
    v, _ = runs.new_run("garment", "vest", {"chest_mm": 1000, "length_mm": 620}, request="a vest, 100 cm chest, 62 cm long")
    w, _ = runs.new_run("garment", "vest", {"chest_mm": 1040, "length_mm": 620}, parent=v, request="a vest, 100 cm chest, 62 cm long")
    rows = {r["id"]: r for r in runs.listing()}
    assert [rows[i]["label"] for i in ids] == ["First version", "Opening 80 \u2192 100 mm", "Frame material 6061-T6 aluminium \u2192 304 stainless and frame width locked at 30 mm", "Frame material 304 stainless \u2192 6061-T6 aluminium and frame width no longer locked"]
    assert {rows[i]["root"] for i in ids} == {ids[0]} and rows[w]["label"] == "Chest 100 \u2192 104 cm" and rows[w]["root"] == v
    assert rows[ids[0]]["summary"] == "opening 80 mm, throat 60 mm, clamp force 2000 N"


def test_what_changed_reports_values_and_verdicts():
    def v(*cs):
        out = {"checks": list(cs), "results": [{"label": "Weight", "value": 260, "unit": "g"}]}
        for i, c in enumerate(out["checks"]):
            c["id"] = f"R{i}"
            W._check(c, {}, None)
        return out
    a = v(check(105, 80, unit="mm", name="Screw reaches the full opening"), check(2.1, 2, name="Frame spine holds the load"))
    b = v(check(125, 100, unit="mm", name="Screw reaches the full opening"), check(2.1, 2, name="Frame spine holds the load"))
    c = v(check(125, 100, unit="mm", name="Screw reaches the full opening"), check(1.5, 2, name="Frame spine holds the load"))
    r = W.compare(b, a)
    assert r["sentence"] == "Every check still passes. Nearest its limit of those that moved: screw reaches the full opening, 105 mm \u2192 125 mm." and [q["name"] for q in r["checks"]] == ["Screw reaches the full opening"]
    assert W.compare(c, b)["sentence"].startswith("The back of the frame bends for good under the load. This passed before.") and W.compare(b, c)["sentence"].startswith("Every check passes now.")
    assert W.compare(b, b) == {"checks": [], "results": [], "sentence": "Every check still passes."}


def test_what_changed_names_the_biggest_drop_in_margin():
    """a longer opening took the screw from 2.6 to 1.98 times and the line said only that every check still passes"""
    def v(bow, arm):
        out = {"checks": [check(bow, 1, name="Screw stays straight"), check(arm, 2, name="Inside corners hold")], "results": []}
        for i, c in enumerate(out["checks"]):
            c["id"] = f"R{i}"
            W._check(c, {}, None)
        return out
    said = W.compare(v(1.98, 2.2), v(2.6, 2.4))["sentence"]
    assert said.startswith("Every check still passes; the screw\u2019s resistance to bowing fell most, from 2.60\u00d7 to 1.98\u00d7 what\u2019s needed.")
    assert "drop" not in W.compare(v(2.6, 2.4), v(1.98, 2.2))["sentence"]


def test_a_refused_clamps_chart_marks_the_fix_that_is_offered():
    c = charts._hand_force({"force_n": 5000, "hand_torque_nm": 6, "opening_mm": 80}, fix=11)
    assert c["fix"]["x"] == 11 and c["fix"]["y"] == pytest.approx(11000 / (0.2 * 10)) and "11 N m on an M10" in c["fix"]["label"]
    assert c["x"]["values"][-1] > 11 and c["range"]["y"][1] > c["fix"]["y"]
    assert "fix" not in charts._hand_force({"force_n": 5000, "hand_torque_nm": 6, "opening_mm": 80})


def test_only_a_flat_plates_outline_is_called_a_cutting_file():
    def f(path, group="make"):
        return {"name": path.split("/")[-1], "label": "x", "path": "out/" + path, "size": 1, "group": group}
    v = {"verb": "clamp", "title": "C-clamp", "parts": [{"id": "frame", "name": "Frame"}, {"id": "screw", "name": "Screw"}], "files": [f("screw.dxf"), f("frame.dxf"), f("frame.step"), f("cut/profile.dxf"), f("screw.step"), f("verify/seal/sealed_record.json", "proof")]}
    got = W.files(v)
    assert [(q["part"], q["label"]) for q in got if q["group"] != "more"] == [("Frame", "DXF cutting file"), ("Frame", "STEP solid"), ("Screw", "STEP solid")] and [q["group"] for q in got] == ["cut", "send", "send", "more", "more", "more"]
    assert all("Not a cutting file" in q["about"] for q in got if q["name"] in ("screw.dxf", "frame.dxf")) and len({q["save_as"] for q in got}) == len(got)
    assert W.files({**v, "files": got}) == got


def test_garment_sizes_are_said_in_the_unit_that_was_typed():
    assert [W.length_unit("vest", t) for t in ("a vest for a 100 cm chest", "vest, 40 in chest", "a vest 620 mm long", "a vest")] == ["cm", "in", "mm", "cm"] and W.length_unit("clamp", "opens 8 cm") is None
    assert W.value_of({"unit": "mm", "type": "number"}, 1016, "in") == "40 in"


def test_how_long_it_will_take():
    assert W.about([18.9, 19.4, 21, None]) == "about 19 s" and W.about([]) == "" and W.about([200]) == "about 3 min" and W.about([0.3]) == "about 1 s"


@pytest.mark.parametrize("text, put", [
    ("make it stainless and open 90 mm", {"frame_material": "304_annealed", "opening_mm": 90}), ("20 mm deeper", {"throat_mm": 80}), ("twice the force", {"force_n": 4000}), ("10% wider", {"opening_mm": 88}), ("increase the throat by 20 mm", {"throat_mm": 80}), ("open it up by 15 mm", {"opening_mm": 95}),
    ("reduce the force by 500 N", {"force_n": 1500}), ("3000 N", {"force_n": 3000}), ("make the frame 30 mm wide", {"a_mm": [30, 30]}), ("let go of the frame width", {"a_mm": None}), ("make the plate 10 mm thick and squeeze with 2.5 kN", {"t_mm": [10, 10], "force_n": 2500}), ("make the clamp open 90 mm", {"opening_mm": 90}),
    ("deeper by 10 mm", {"throat_mm": 70}), ("make it wider by 12.5 mm and stronger by 500 N", {"opening_mm": 92.5, "force_n": 2500}), ("make the throat shallower by 1 cm", {"throat_mm": 50}), ("wider by 10%", {"opening_mm": 88})])
def test_a_follow_up_changes_the_open_part(text, put):
    job = {**CLAMP, "a_mm": [14, 14]}
    r = parse.edit(text, "clamp", job)
    assert r["set"] == put and r["refused"] is None and r["understood"].endswith(".") and len(r["changes"]) == len(put)
    assert r["job"] == {k: v for k, v in {**job, **put}.items() if v is not None}


def test_a_follow_up_is_not_guessed_and_a_new_part_is_a_new_part():
    for text in ("30 mm", "make it nicer"):
        r = parse.edit(text, "clamp", CLAMP)
        assert r["set"] == {} and r["refused"]
    assert parse.edit("brass", "clamp", CLAMP)["missing"][0]["key"] == "frame_material" and parse.edit("open 400 mm", "clamp", CLAMP)["missing"][0]["key"] == "opening_mm"
    for text in ("a spring that pushes 40 N at 15 mm", "another clamp that opens 50 mm", "a leather vest, 100 cm chest"):
        assert parse.edit(text, "clamp", CLAMP) is None
    vest = {"chest_mm": 1000, "length_mm": 620, "material": "leather"}
    assert parse.edit("5 cm longer", "vest", vest)["set"] == {"length_mm": 670} and parse.edit("looser by 2 cm", "vest", vest)["set"] == {"ease_mm": 100} and parse.edit("navy, round neck", "vest", vest)["set"] == {"colour": "navy", "neckline": "round"}


def test_a_refused_request_says_what_can_be_made():
    r = parse.parse("A brass doorknob 50 mm wide")
    assert r["refused"].startswith("I can\u2019t make a brass doorknob yet.") and r["refused"].count(".") == 1 and {c["verb"] for c in r["can"]} == set(catalog.CATALOG)
    for c in r["can"]:
        assert parse.parse(c["example"])["verb"] == c["verb"]
    assert parse.parse("bevel gears, 3 to 1")["can"][0]["verb"] == "spur_gear"


def test_chart_words_sit_clear_of_each_other_and_of_the_limit():
    xs = [i / 4 for i in range(41)]
    c = charts.chart("motor", "Motor", ("Speed", "rpm", xs), [("Gives", [10 - x * 0.6 for x in xs]), ("Needs", [3] * 41)], ("Torque", "N m"), ("Needed with the 1.5x margin", 4.5, "above"), (5, 7, "Here: 2.3x what it needs"))
    spots = [c["point"]["at"], c["limit"]["at"], *(s["at"] for s in c["series"])]
    assert c["short"] == "Motor" and c["limit"]["met"] is True and "1.5\u00d7 margin" in c["limit"]["label"] and all(s["side"] in ("above", "below") and s["align"] in ("start", "middle", "end") for s in spots)
    assert len({(s["x"], s["y"], s["align"], s["side"]) for s in spots}) == 4
    c["point"]["y"] = 2
    assert charts.lay(c)["limit"]["met"] is False


def test_dressing_twice_changes_nothing_and_the_server_dresses(tmp_path, monkeypatch):
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path))
    job = {**CLAMP, "a_mm": [14, 14], "t_mm": [12.5, 12.5]}
    rid, root = runs.new_run("cad", "clamp", job, stated=["force_n"])
    v = {"id": rid, "verb": "clamp", "title": "C-clamp", "status": "failed", "parts": [], "inputs": catalog.inputs_for("clamp", job), "sims": [], "files": [], "results": [], "dims": [], "failure": {"title": "", "reason": "x", "checks": ["R1"], "fixes": []},
         "checks": [check(0.81, 2, name="Frame spine holds the load", inputs=["force_n", "throat_mm"])]}
    os.makedirs(os.path.join(root, "view"))
    runs._write(os.path.join(root, "view", "view.json"), v)
    one = json.dumps(W.dress(json.loads(json.dumps(v)), root), sort_keys=True)
    assert json.dumps(W.dress(json.loads(one), root), sort_keys=True) == one
    d = json.loads(one)
    assert d["checks"][0]["inputs"] == ["a_mm", "t_mm", "force_n", "throat_mm", "frame_material"] and d["failure"]["cause"]["key"] == "a_mm" and d["failure"]["reason"] == "It bends for good the first time it is tightened: 0.41\u00d7 what's needed."
    assert server.words is W


@pytest.mark.parametrize("text, job, put", [("make it red", {}, {"colour": "oxblood"}), ("make it brown", {}, {"colour": "brown"}), ("neckline deeper by 10 mm", {"neck_drop_mm": 200}, {"neck_drop_mm": 210}), ("longer by 3 cm", {}, {"length_mm": 650}),
                                            ("make it denim", {}, {"material": "twill", "colour": "black"}), ("make it leather", {"material": "twill"}, {"material": "leather", "colour": "navy"}), ("make it green", {}, {})])
def test_a_follow_up_changes_an_open_garment(text, job, put):
    r = parse.edit(text, "vest", {"chest_mm": 1000, "length_mm": 620, **job})
    assert r["set"] == put and bool(r["refused"]) == (not put)


def test_a_clamp_too_narrow_to_hold_is_still_shown_with_nothing_to_cut(tmp_path, monkeypatch):
    """held at 14 mm the generator refuses; the person still sees that frame, what fails, why, and where"""
    pytest.importorskip("build123d")
    from phlasma.app import nearest, worker
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path))
    monkeypatch.setattr("phlasma.app.sims.stress", lambda root: None)
    rid, root = runs.new_run("cad", "clamp", {**CLAMP, "a_mm": [14, 14], "t_mm": [12.5, 12.5]})
    worker.work(root)
    runs.release(root)
    v = W.dress(runs._read(os.path.join(root, "view", "view.json")), root)
    assert runs._read(os.path.join(root, "out", "run.json"))["status"] == "bad_job" and v["status"] == runs.info(rid)["status"] == "failed" and v["view_error"] is None
    bad = {c["name"] for c in v["checks"] if c["status"] == "fail"}
    assert bad == {"Frame survives repeated use", "Inside corners hold the load", "Inside corners survive over-tightening", "Back of the frame holds the load", "Back of the frame survives over-tightening", "Top arm holds the load", "Top arm survives over-tightening",
                   "Enough metal beside the screw hole"} and all(c["value_text"] and c["place"] for c in v["checks"] if c["status"] == "fail")
    assert v["failure"]["cause"]["key"] == "a_mm" and "nothing to cut" in v["nearest"] and v["context_note"].startswith(v["nearest"])
    assert {d["pin"]: d["value"] for d in v["dims"] if d.get("pin")} == {"a_mm": 14, "t_mm": 12.5} and [s["id"] for s in v["sims"]] == ["spine", "hand-force", "frame-stress"]
    assert {f["group"] for f in v["files"]} == {"proof", "more"} and not [f for _, _, fs in os.walk(root) for f in fs if f.endswith((".step", ".dxf"))]
    assert nearest.folder(root) == os.path.join(root, "nearest")


def test_a_refusal_that_leaves_no_design_stays_a_refusal(tmp_path):
    from phlasma.app import nearest
    for verb, error in (("clamp", "clamp: no M6-M12 screw makes 5000 N"), ("stage", "stage: even a 30 mm base plate sags more"), ("clamp", "clamp: no frame with arm a [14, 14] mm")):          # the last one left nothing behind
        assert nearest.make(str(tmp_path), verb, CLAMP, {"status": "bad_job", "error": error}) is False and nearest.folder(str(tmp_path)).endswith("out")
    r = W.refusal("clamp", {**CLAMP, "a_mm": [9, 9]}, error, [])
    assert r["reason"] == "No frame here takes 2000 N with a 60 mm throat and the frame width locked at 9 mm."


def test_lighter_never_buys_less_safety():
    r = parse.edit("make it lighter", "clamp", CLAMP)
    assert not r["set"] and "already the lightest" in r["refused"] and "stays at 2 times" in r["refused"]
    assert parse.edit("make it lighter", "clamp", {**CLAMP, "a_mm": [40, 40]})["set"] == {"a_mm": None}          # a size someone fixed is what can keep it heavy
    for verb in W.MARGIN:
        for word in ("lighter", "weaker", "a lot lighter"):
            assert W.MARGIN[verb] not in parse.edit(word, verb, {})["set"]


def test_what_is_as_good_as_perfect_is_said_in_a_word():
    c = {**check(0.9994, 0.995, ">=", "x", name="Teeth are the right thickness"), "method": "", "source": ""}
    W._check(c, {}, None, "spur_gear")
    assert (c["actual_text"], c["asked_text"]) == ("matches", "within 0.5%")


def test_a_bare_pass_says_so_and_offers_more_margin():
    c = {**check(1.0098, 1, name="Frame spine holds a hard twist", inputs=["force_n", "n_frame"]), "method": "", "source": ""}
    W._check(c, CLAMP, None, "clamp")
    got = W.closest([c], "clamp", CLAMP)
    assert c["tight"] and c["short"] == "1.01\u00d7 what's needed" and got["text"] == "Back of the frame survives over-tightening, but with almost nothing to spare: 1.01\u00d7 what's needed." and got["more"]["set"] == {"n_frame": 2.5}
    assert c["inputs"] == ["a_mm", "t_mm", "hand_torque_nm", "throat_mm", "frame_material"] and [q["way"] for q in c["levers"]] == [1, 1, -1, -1, 0]
    assert W.closest([c], "clamp", {**CLAMP, "a_mm": [20, 20]})["more"] is None          # a held frame can't get thicker


def test_a_tolerance_is_what_was_reached_beside_what_was_asked():
    c = {**check(4.84, 10, "<=", "mm", name="x"), "id": "length", "method": "along the cloth at centre back, neckline to hem: 625 mm", "source": ""}
    for _ in range(2):
        W._check(c, {"length_mm": 620}, "cm", "vest")
        assert (c["kind"], c["actual_text"], c["asked_text"], c["short"]) == ("match", "62.5 cm", "asked 62, within 1 cm", "62.5 cm")
    r = {**check(0, 3, "<=", "% off", name="Ratio is what you asked for"), "method": "60/20 = 3 against 3", "source": ""}
    W._check(r, {"ratio": 3}, None, "spur_gear")
    assert r["actual_text"] == "3 to 1" and r["asked_text"] == "asked 3, within 3%" and not r["tight"]


def test_working_is_sentences_with_named_sources():
    from phlasma.app import working
    from phlasma.cad import vendor
    raw = "sigma = F/A + M c/I on the frame section y = 63.50 mm (A 293.7 mm2, I 13519 mm4, c 11.75 mm); n = Sy/sigma; material data: typical (https://x.org/a.pdf), not in that sheet's search excerpt"
    w = working.say("Frame spine holds the load", raw, "Aluminum Association typical values", "inputs are the manifest's")
    assert "294 mm\u00b2" in w["method"] and not re.search("sigma|mm2|http|excerpt", w["method"]) and w["sources"][0]["url"].startswith("https://www.aerospacemetals.com") and w["assumes"] == ""
    assert not re.search("http|excerpt", working.say("A row nobody knows", raw, "", "")["method"])
    for k, url in working.MOTORS.items():
        assert vendor.PULLOUT[k]["source"].startswith(url)


def test_shopping_list_and_what_is_left_to_do(tmp_path):
    os.makedirs(tmp_path / "out")
    runs._write(str(tmp_path / "out" / "buy.json"), [{"name": "M10 rod, class 8.8", "qty": 1, "spec": "M10 x 117", "note": ""}])
    runs._write(str(tmp_path / "out" / "todo.json"), ["Tap the top arm M10."])
    fs = view._files(str(tmp_path), str(tmp_path / "out"))
    got = W.files({"verb": "clamp", "title": "C-clamp", "status": "verified", "parts": [], "files": fs})
    assert [(f["label"], f["save_as"], f["group"]) for f in got] == [("CSV shopping list", "shopping-list.csv", "buy")] and '"M10 rod, class 8.8",1' in (tmp_path / "out" / "buy.csv").read_text()
    assert W.to_do(str(tmp_path))[0] == ["Tap the top arm M10."]


def test_versions_are_numbered(tmp_path, monkeypatch):
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path))
    def new(parent=None, **kw):
        rid, root = runs.new_run("cad", "clamp", {**CLAMP, **kw}, parent=parent)
        runs.release(root)
        return rid
    a = new()
    b, c = new(a, force_n=2500), new(a, force_n=3000)
    other = new()
    assert [(runs.info(i)["version"], runs.info(i)["from_version"]) for i in (a, b, c, other)] == [(1, None), (2, 1), (3, 1), (1, None)]
    runs.set_state(runs.root_of(b), origin="fix")
    runs._count.cache_clear()
    assert runs.version(b) is None and runs.version(c) == 2


@pytest.mark.parametrize("text, put, unread", [("a bit stronger", {"n_frame": 2.5}, []), ("much stronger", {"n_frame": 4}, []), ("lighter", {}, []), ("weaker", {}, []), ("safety margin 1.5", {"n_frame": 1.5}, []), ("20 mm deeper and red", {"throat_mm": 80}, ["red"]), ("a wider opening", {"opening_mm": 100}, []),
                                               ("faster", {}, ["faster"]), ("open 90 mm and add a swivel base", {"opening_mm": 90}, ["swivel base"]), ("stronger by 500 N", {"force_n": 2500}, [])])
def test_nothing_in_a_change_is_dropped_in_silence(text, put, unread):
    r = parse.edit(text, "clamp", CLAMP)
    assert r["set"] == put and r["unread"] == unread and bool(r["unread_say"]) == bool(unread)


def test_stronger_alone_asks_how_much_and_never_guesses():
    r = parse.edit("make it stronger", "clamp", CLAMP)
    assert r["set"] == {} and [o["set"] for o in r["offers"]] == [{"n_frame": 2.5}, {"n_frame": 3}, {"n_frame": 4}] and r["refused"].startswith("How much stronger?")
    assert parse.edit("20 mm deeper and stronger", "clamp", CLAMP)["set"] == {"throat_mm": 80, "n_frame": 3}          # with another change it is staged beside it, and said to be a guess


@pytest.mark.parametrize("key, text, want", [("opening_mm", "4 in", 101.6), ("opening_mm", "80+15", 95), ("opening_mm", "3 1/2 in", 88.9), ("opening_mm", "(80+15)/2", 47.5), ("force_n", "2 kN", 2000), ("opening_mm", "9000", None), ("opening_mm", "2 kN", None), ("opening_mm", "80 +", None), ("opening_mm", "__import__", None), ("opening_mm", "(" * 5000, None)])
def test_a_value_may_be_a_sum_with_units(key, text, want):
    r = parse.value("clamp", key, text)
    assert r["value"] == want and bool(r["error"]) == (want is None)
    if text == "9000":
        assert r["error"] == "Opening can be 10 to 300 mm."


def test_a_garment_size_out_of_range_is_said_in_its_own_unit():
    r = parse.parse("a leather vest for a 300 cm chest")
    assert "chest_mm" not in r["job"] and r["missing"][0]["question"].startswith("Chest can be 76 to 140 cm") and parse.value("vest", "chest_mm", "100", "cm")["value"] == 1000


def test_a_jack_no_motor_can_drive_says_what_the_best_one_manages():
    job = {"load_n": 1200, "stroke_mm": 150, "speed_mm_s": 5}
    b = charts.jack_best(job)
    with fixes.Quick("screw_jack") as q:
        assert q.works({**job, "load_n": b["load"]}) and not q.works({**job, "load_n": b["load"] + 10})          # the generator agrees
        r = W.refusal("screw_jack", job, q.why_not(job), [])
    c = charts.build("screw_jack", job, "/nowhere")[0]
    assert f"raises {b['load']} N at that speed" in r["reason"] and r["chart"] == c["id"] == "motor" and c["limit"]["met"] is False


def test_a_failure_is_said_in_plain_words():
    assert W.headline(1, 17) == "1 check fails, 16 pass" and W.headline(3, 4) == "3 checks fail, 1 passes" and W.headline(1, 1) == "1 check fails"


def test_sizes_let_go_together_are_said_together():
    d = W.changes("clamp", {**CLAMP, "a_mm": [14, 14], "t_mm": [12, 12]}, {**CLAMP, "force_n": 1000})
    assert W.label(d).endswith("rame width and plate thickness no longer locked")


def test_how_good_the_figure_is_says_what_is_left_after_allowing_for_it():
    c = {"id": "R9", "name": "The stress figure can be trusted", "question": "", "status": "pass", "value": 15.0, "limit": 10.0, "op": "<=", "unit": "%", "margin": 1, "yes_no": False, "back": True, "method": "x", "source": "", "assumes": "", "inputs": [],
         "said": {"actual": "15% change", "asked": "at most 10%"}, "told": {"method": "Done twice.", "sources": [], "assumes": ""},
         "reason": "The stress peak still moves 15 % between the meshes; raised by all that could still come (Richardson, first order) the strength factor is 7.60, and 2 is needed"}
    W._check(c, {}, None, "make")
    W._check(c, {}, None, "make")
    assert c["actual_text"] == "good to about 15%" and c["asked_text"].startswith("still 3.8\u00d7") and "reason" not in c
    assert "Richardson" not in json.dumps({k: v for k, v in c.items() if k != "sealed"}) and "7.6" in c["method"] and "15%" in c["method"]


def test_a_fit_is_not_called_the_closest_to_its_limit():
    fit = {**check(20.1, 20, name="Key fits in the hub"), "unit": "mm"}
    for c in (strong := [fit, check(2.4, 2, name="Key doesn't shear")]):
        W._check(c, {}, None, "shaft_key")
    assert fit["kind"] == "match" and "shear" in W.closest(strong)["text"] and "fits" not in W.closest(strong)["text"]


def test_sentences_about_a_part_read_in_inches():
    u = units.Units({"size_x": "in"}, [{"key": "size_x", "unit": "mm"}])
    assert units.say("asked 203.2 mm, within 0.1 mm", u) == "asked 8 in, within 0.004 in"
    assert units.say("at least 120.65 \u00d7 76.2 mm", u) == "at least 4 3/4 \u00d7 3 in"


# ---- what a check compares (round ten)
def _bare_check(name, value, limit, op=">=", unit="x", **kw):
    return {"id": name, "name": name, "question": "", "status": "pass" if (value >= limit if op == ">=" else value <= limit) else "fail", "value": value, "limit": limit, "op": op, "unit": unit, "margin": None, "yes_no": False, "method": "", "source": "", "assumes": "", "inputs": [], **kw}


def test_a_motor_is_judged_by_how_much_warmer_than_the_room_it_gets():
    c = _bare_check("X motor stays cool enough", 107.0, 130.0, "<=", "\u00b0C", method="copper loss 9.10 W (2 phases x I^2 x R, R +10 %) over the motor's outer area at h = 10 W/m2K: +72 K on 35 C; limit is the winding's insulation class (x)")
    W.restate(c)
    assert (c["value"], c["limit"]) == (72.0, 95.0) and c["recorded"]["value"] == 107.0
    assert abs(W.room(c) - 95 / 72) < 1e-9          # by hand: (130 - 35) / (107 - 35) = 1.32, not 130 / 107 = 1.21
    W.restate(c)          # a view is dressed again each time it is read
    assert c["value"] == 72.0


def test_a_clamp_that_stays_bent_has_no_figure_for_repeated_use():
    v = {"verb": "clamp", "checks": [_bare_check("Inside corners hold the load", 0.5, 2.0), _bare_check("Frame survives repeated use", 0.04, 1.0)]}
    for c in v["checks"]:
        c["short"] = W.short(c)
    worst = W.bent(v)
    tired = v["checks"][1]
    assert worst["short"] == "0.25\u00d7 what's needed" and tired["yes_no"] and tired["status"] == "fail" and "first time" in tired["reason"]
    assert [c["name"] for c in W.rank(v["checks"])][0] == "Inside corners hold the load"
    v = {"verb": "clamp", "checks": [_bare_check("Inside corners hold the load", 1.4, 2.0), _bare_check("Frame survives repeated use", 0.7, 1.0)]}          # too weak for the margin, but it springs back: its wear does mean something
    assert W.bent(v) is None and not v["checks"][1]["yes_no"]


def test_a_margin_inside_the_figures_own_error_is_too_close_to_call():
    c, back = _bare_check("Holds the load", 2.06, 2.0), _bare_check("Strength figure is good enough to go by", 7.8, 10.0, "<=", "%", back=True)
    for q in (c, back):
        q["short"] = W.short(q)
    got = W.closest([c, back])
    assert got["unsure"] and got["text"] == "Too close to call: how well it holds the load, 1.03\u00d7 what's needed, and that figure is only good to about 8%."
    c.update(value=2.3)
    c["short"] = W.short(c)
    assert not W.closest([c, back]).get("unsure")


def test_the_clamps_screw_says_how_its_ends_are_held():
    from phlasma.app import working
    from phlasma.cad import clamp
    from phlasma.cad.materials import MATERIALS
    m = MATERIALS["8.8_steel"]
    _, man, *_ = clamp.build_jobs({"opening_mm": 80, "throat_mm": 60, "force_n": 2000, "hand_torque_nm": 5}, clamp.screw_for({"opening_mm": 80, "force_n": 2000, "hand_torque_nm": 5}))
    row = next(f for f in man["stages"]["formulas"] if f["name"].startswith("screw does not bow"))
    s = working.say("Screw stays straight", row["source"], "", "")["method"]
    # by hand: M8, d3 = 8 - 1.2269 x 1.25 = 6.466 mm, 87 mm long, pi^3 E d3^4 / (64 L^2) / 4 = 5793 N over the hand's 5000 / (0.2 x 8) = 3125 N
    d3 = 8 - 1.2269 * 1.25
    loose = 3.141592653589793 ** 3 * m["E"] * 1000 * d3 ** 4 / (64 * 87 ** 2) / 4 / 3125
    assert abs(loose - 1.85) < 0.01 and "held from moving sideways" in s and "1.85" in s
    assert "87 mm" in working.say("Screw stays straight", row["source"].replace("free to slide sideways", "x"), "", "")["method"]          # a run saved before


def test_gear_torque_is_on_the_small_gear_unless_the_large_one_is_named():
    from phlasma.app import parse
    at = lambda t: parse.parse(t)
    assert at("A 3 to 1 gear pair for 5 N m at 600 rpm")["job"]["torque_nm"] == 5
    got = at("A 3 to 1 gear pair for 15 N m on the large gear at 600 rpm")
    assert got["job"]["torque_nm"] == 5 and "on the large gear" in next(a["why"] for a in got["assumed"] if a["key"] == "torque_nm")


def test_a_pull_is_said_in_what_plugs_are_sold_by():
    said = "Each screw is pulled out with about 370 N, so choose plugs for that."
    kg, lb = (units.Units({"load0": u}, [{"key": "load0", "unit": "N"}]) for u in ("kg", "lb"))
    assert "370\u202fN (38 kg)" in W.plugs(said, None)
    assert "about 38 kg (370\u202fN)" in W.plugs(said, units.Units({}, []), [{"key": "load0", "unit": "kg"}])
    assert "38 kg (370\u202fN)" in units.say(W.plugs(said, kg), kg) and "83 lb (370\u202fN)" in units.say(W.plugs(said, lb), lb)


def test_no_number_is_finer_than_the_part():
    assert W.num(0.00437) == "0.004" and W.num(0.437) == "0.437" and W.pair(0.0043, 0.004) == ("0.0043", "0.004")


def test_every_check_can_say_what_goes_wrong():
    from phlasma.app import checks, wrong
    names = {row[1] for rows in checks.ROWS.values() for row in rows} - set(W.OLD.values())          # a run saved under an old name is renamed before it is read
    for n in {n.format('X', 'tipping') for n in names} | set(W.FRAME):
        assert wrong.wrong(n) != n.replace("'", "\u2019") and "{" not in wrong.wrong(n), n


def test_a_stress_that_has_not_settled_is_said_plainly():
    from phlasma.app.make_view import _plainly
    for raw in ("mesh convergence (stress): reached 0.2648, needs <= 0.1. Round it.", "mesh convergence (stress): reached 0.2648 , needs <= 0.1 (angle_plain). Round it."):
        said = _plainly(raw)
        assert "still changes by 26%, and 10% is the most" in said and "mesh convergence" not in said and "<=" not in said


def test_less_than_nothing_is_said_as_none():
    assert W.times(-0.09) == "0\u00d7" and W.times(0.41) == "0.41\u00d7" and W.times(1.1) == "1.10\u00d7"


def test_figures_say_what_they_are_of():
    """a cap's whole force stood at one bolt, a hand's push was said for a handle the clamp hasn't got, a rule met exactly hid its numbers, and cloth at 30 mm/s was called at rest"""
    s = {"loads": [{"vec": [0, 0, 3986], "label": "Bolts pull, 3986 N"}]}
    for _ in range(2):
        W.as_asked(s, {"verb": "pressure_vessel", "results": [{"label": "Bolts per cap", "value": "4 of M6"}]})
        assert s["loads"][0]["label"] == "4 bolts pull, 3986 N in all"
    c = check(4, 4, unit="mm", name="Enough metal beside the screw hole")
    W._check(c, {}, None, "clamp")
    assert c["short"] == "4 mm, needs 4 mm"

    def rest(value, limit, unit):
        c = {**check(value, limit, op="<", unit=unit, name="Hanging still"), "id": "at_rest"}
        W._check(c, {}, None, "skirt")
        return c["short"]
    assert rest(0.76, 1.0, "mm") == "still settling, 30 mm/s" and rest(8.4, 10.0, "mm/s") == "almost still, 8 mm/s"
    far = {**check(20, 2, name="Doesn\u2019t buckle"), "yes_no": True}
    W._check(far, {}, None, "make")
    assert far["short"] == "over 20\u00d7 your load"


def test_a_weight_is_written_one_way():
    from phlasma.app import units
    from phlasma.cad import deliver
    from phlasma.request import files
    for g, text in ((4.26, "4.3 g"), (67.9, "68 g"), (3597, "3.60 kg")):
        assert units.weighed(g) == deliver.weight(g / 1000) == files._grams(g) == text


def test_the_leather_asked_for_covers_the_layout():
    from phlasma.garment import block_pattern as BP
    row = BP.shopping("vest", [], 10, 1500, 652, True, "x", "black", 0.598, 600, 9000, 0.8)[0]
    assert "at least 1.0 m\u00b2" in row["spec"] and "150.0 x 65.2 cm" in row["note"]


def test_an_old_gear_run_reads_with_todays_name_and_keeps_its_working():
    from phlasma.app import words, working, wrong
    new = words.NEW["Teeth hand over smoothly"]
    assert new == "Teeth overlap enough" and words.OLD[new] in working.SAY
    assert wrong.SAYS[new] == wrong.SAYS[words.OLD[new]]
