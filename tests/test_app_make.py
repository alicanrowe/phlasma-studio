"""Parts made from a free request, as the window shows them. tests/data/make_bracket.json is the real answer of a run: an L bracket in 6061 that holds 200 N at 80 mm."""
import copy
import json
import os
import re
import sys

import pytest

from phlasma.app import catalog, make_spec, make_view, parse, progress, reader, runs, view
from phlasma.app import words as W
from phlasma.request import run as R

HERE = os.path.dirname(os.path.abspath(__file__))
PLATE = "An aluminium plate 100 by 60 mm, 6 mm thick, with four M5 clearance holes 80 by 40 mm apart"
BRACKET = "An L bracket in 6061 that holds 200 N at 80 mm from the wall, two M6 bolts"


def now(job):
    return {i["key"]: i["value"] for i in make_spec.inputs(job)}


@pytest.fixture(scope="module")
def made():
    with open(os.path.join(HERE, "data", "make_bracket.json"), encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- the sentence and its values
def test_a_plate_is_read_into_values_with_stated_and_assumed_apart():
    r = parse.parse(PLATE)
    by = {i["key"]: i for i in r["inputs"]}
    assert r["verb"] == "make" and r["title"] == "Plate" and {k: by[k]["value"] for k in ("size_x", "size_y", "size_z", "i0_count", "i0_screw", "i0_dx", "i0_dy")} == {"size_x": 100, "size_y": 60, "size_z": 6, "i0_count": 4, "i0_screw": "M5", "i0_dx": 80, "i0_dy": 40}
    assert by["size_x"]["source"] == by["i0_dx"]["source"] == "stated" and by["process"]["source"] == "assumed"
    s = by[r["inputs"][0]["key"]]["sentence"]
    assert all(k in by for k in re.findall(r"{(\w+)}", s["main"] + s["tail"]))


def test_a_known_kind_keeps_the_first_say_and_a_bracket_for_a_motor_is_not_a_clamp():
    assert parse.parse("a C-clamp that opens 80 mm, reaches 60 mm in and squeezes with 2000 N")["verb"] == "clamp"
    assert parse.parse("A NEMA 17 motor mounting plate in aluminium, 5 mm thick")["title"] == "NEMA 17 mounting plate"
    assert parse.parse(BRACKET)["title"] == "L bracket" and catalog.CATALOG["make"]["free"]


@pytest.mark.parametrize("text, word", [("a steel Z bracket that holds 100 N at 50 mm from the wall, two M6 bolts", "Z"), ("A steel U channel 50 mm wide", "how thick are its walls"), ("an aluminium hinge 60 by 40 mm", "more than one"), ("a brass doorknob 50 mm wide", "doorknob")])
def test_a_shape_that_would_not_come_out_is_refused_before_anything_is_made(text, word):
    r = parse.parse(text)
    assert r["verb"] is None and word in r["refused"] and "_" not in r["refused"]


@pytest.mark.parametrize("text, want", [("A steel flange 120 mm outside, 40 mm bore, 10 mm thick, six M8 holes on a 90 mm circle", {"outside_d": 120, "i0_bcd": 90, "i0_count": 6}), ("an aluminium tube 30 mm outside, 20 mm bore, 100 mm long", {"outside_d": 30, "size_z": 100}), ("A PLA holder for a 32 mm tube, two M4 screws", {"i1_d": 32, "i0_screw": "M4"})])
def test_ordinary_wording_is_read(text, want):
    got = now(parse.parse(text)["job"])
    assert {k: got.get(k) for k in want} == want


def test_an_edit_changes_the_spec_and_nothing_else():
    job = parse.parse(PLATE)["job"]
    e = parse.edit("make it 120 mm long and 8 mm thick", "make", job)
    assert e["set"] == {"size_x": 120, "size_z": 8} and not e["unread"]
    s, had = make_spec.resolve(e["job"])["spec"], job["spec"]
    assert s["size_mm"] == {"x": {"eq": 120}, "y": {"eq": 60.0}, "z": {"eq": 8}} and s["interfaces"] == had["interfaces"] and s["material"] == had["material"] and had["size_mm"]["x"] == {"eq": 100.0}
    assert parse.edit("make it gold plated", "make", job)["unread"] and now(e["job"])["i0_dx"] == 80


def test_a_load_edit_keeps_its_direction():
    job = parse.parse(BRACKET)["job"]
    e = parse.edit("holds 300 N", "make", job)
    f, g = (make_spec.resolve(j)["spec"]["loads"][0]["force_n"] for j in (job, e["job"]))
    assert sum(x * x for x in g) ** 0.5 == pytest.approx(300) and [x / 300 for x in g] == pytest.approx([x / 200 for x in f])


# ---------------------------------------------------------------- one part all the way, by the code the window's worker runs
def test_a_plate_is_made_shown_and_handed_over(tmp_path, monkeypatch):
    import numpy as np
    from phlasma.app import worker
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path))
    job = parse.parse(PLATE)["job"]
    _, root = runs.new_run("cad", "make", job, request=PLATE)
    worker.work(root)
    with open(os.path.join(root, "view", "view.json"), encoding="utf-8") as f:
        v = json.load(f)
    by = {i["key"]: i for i in v["inputs"]}
    assert v["status"] == "verified" and v["view_error"] is None and v["sims"] == [] and "strength" in v["caveat"]
    assert v["parts"][0]["volume_mm3"] == pytest.approx(100 * 60 * 6 - 4 * np.pi * 2.75 ** 2 * 6, rel=1e-3)
    for d in v["dims"]:
        a, b, off = (np.array(d[k]) for k in ("a", "b", "off"))
        assert np.linalg.norm(b - a) == pytest.approx(d["value"], abs=2e-3) and abs(off @ (b - a)) < 1e-9 and (d["input"] is None or d["input"] in by)
        if d["input"] and by[d["input"]]["type"] == "number":
            assert d["value"] == pytest.approx(by[d["input"]]["value"], abs=2e-3)
    assert {"size_x", "size_y", "size_z", "i0_dx", "i0_dy", "i0_screw"} <= {d["input"] for d in v["dims"]}
    groups = {f["group"] for f in W.dress(v, root)["files"]}
    assert "send" in groups and all(os.path.isfile(os.path.join(root, f["path"])) for f in v["files"])
    p = make_view.sketch(root, parse.edit("length 130 mm", "make", job)["job"], "preview/1")
    assert p["parts"][0]["bbox"][1][0] - p["parts"][0]["bbox"][0][0] == pytest.approx(130)


# ---------------------------------------------------------------- the view of a real answer
@pytest.fixture
def seen(made, tmp_path, monkeypatch):
    bd = pytest.importorskip("build123d")
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path))

    def go(**change):
        m = {**copy.deepcopy(made), **change}
        rid, root = runs.new_run("cad", "make", parse.parse(BRACKET)["job"], request=BRACKET)
        out = os.path.join(root, "out")
        if m["status"] == "verified":
            bd.export_step(bd.Box(90.5, 64.94, 24.94, align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.CENTER)), os.path.join(out, os.path.basename(m["files"]["step"])))
        for n, o in (("make.json", m), ("run.json", {"status": "ok"})):
            with open(os.path.join(out, n), "w", encoding="utf-8") as f:
                json.dump(o, f)
        return W.dress(view.write(root), root)
    return go


def test_a_made_bracket_is_shown_with_plain_checks_and_its_tightest(seen, made):
    v = seen()
    assert v["status"] == "verified" and v["view_error"] is None and v["title"] == "L bracket" and len(v["parts"]) == 1 and v["low"] in (True, False)
    names = [c["name"] for c in v["checks"]]
    assert len(names) == len(set(names)) and "Holds the load" in names and "Holes are in the right places" in names and not [n for n in names if re.search(r"[_:]|\(main\)", n)]
    hold = next(c for c in v["checks"] if c["name"] == "Holds the load")
    assert "holds the load" in json.dumps(v["closest"]).lower() and "MPa" in hold["method"] and "load0" in hold["inputs"]
    assert {n["id"] for n in v["notes"]} >= {"assumed"} and [d for d in v["dims"] if d["input"] == "i0_dx"]
    shown = json.dumps([[{k: x for k, x in c.items() if k != "sealed"} for c in v["checks"]], v["notes"], v["failure"]])
    assert "MY CHOICE" not in shown and "matdb" not in shown


def test_a_check_that_fails_is_never_shown_as_a_pass(seen, made):
    rows = copy.deepcopy(made["rows"])
    bad = next(r for r in rows if r["name"].startswith("strength"))
    bad.update(ok=False, margin=0.8, value=bad["limit"] * 0.8)
    v = seen(rows=rows)
    assert v["status"] == "failed" and v["failure"]["checks"]


def test_a_refused_request_keeps_its_reason(seen):
    v = seen(status="refused", reason="not supported: nothing that long fits", rows=[], files={}, winner=None, params=None)
    assert v["status"] == "refused" and "long fits" in v["failure"]["reason"] and not v["parts"] and not v["checks"]


def test_a_bore_is_drawn_where_the_search_put_it():
    bd = pytest.importorskip("build123d")
    solid = bd.Box(60, 10, 40) - bd.Pos(12, 0, 3) * bd.Rot(90, 0, 0) * bd.Cylinder(8, 20)
    spec = {"interfaces": [{"id": "held", "kind": "bore", "normal": "+y", "at": [None, 0, 3], "d_mm": 16.0}]}
    assert make_view.settle(spec, solid)["interfaces"][0]["at"] == pytest.approx([12, 0, 3]) and spec["interfaces"][0]["at"][0] is None


def test_screw_holes_are_marked_where_the_search_put_them():
    bd = pytest.importorskip("build123d")
    hole = lambda y: bd.Pos(32, y, 0) * bd.Cylinder(2.75, 20)          # noqa: E731
    solid = bd.Box(120, 60, 10) - hole(-20) - hole(20)
    f = {"id": "leg", "kind": "bolt_pattern", "normal": "+z", "at": [None, 0, None], "screw": "M5", "d_mm": None, "count": 2, "layout": "line", "dy": 40.0}
    assert make_view.settle({"interfaces": [f]}, solid)["interfaces"][0]["at"] == pytest.approx([32, 0, 5])
    assert make_view.settle({"interfaces": [{**f, "dy": 30.0}]}, solid)["interfaces"][0]["at"] == [None, 0, None]          # no such holes: the place stays open


def test_the_ring_round_a_screw_is_as_wide_as_the_judge_leaves_out(tmp_path):
    import numpy as np
    from phlasma.request.judge import washer_d
    fix = {"id": "wall", "role": "fixed", "kind": "bolt_pattern", "normal": "-x", "at": [0, 0, 0], "screw": "M5", "d_mm": 5.5, "count": 2, "layout": "line", "dy": 40.0, "hole": "clearance"}
    spec = {"material": "6061_T6", "interfaces": [fix, {"id": "end", "role": "load", "kind": "bolt_pattern", "normal": "+z", "at": [50, 0, 5], "screw": "M5", "d_mm": 5.5, "count": 1, "layout": "line", "hole": "clearance"}], "loads": [{"on": "end", "force_n": [0, 0, -100], "case": "main"}]}
    p = np.array([[0, 0, 0], [60, 0, 0], [0, 30, 0], [0, 0, 10.0]])
    got = {"case": np.array("main"), "p": p, "tri": np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]), "u": np.zeros((4, 3)), "vm": np.array([40.0, 5, 5, 5]), "at": np.array([0, 0, 0.0]), "peak": np.array(40.0), "disp": np.array(0.1), "tets": np.array(1), "out": np.zeros(4, bool)}
    field = tmp_path / "f.npz"
    (tmp_path / "view").mkdir()
    np.savez(field, **{f"main|{k}": v for k, v in got.items()})
    sim = make_view.pictures(str(tmp_path), str(field), {"rows": []}, spec)[0]
    wide = round(float(washer_d(fix, 5.5)), 1)
    assert [h["ring"] for h in sim["fixed"]] == [wide, wide] and [h["ring"] for h in sim["rings"]] == [wide] and f"{wide:g} mm across" in sim["note"]


def test_more_room_says_what_it_comes_to_and_goes_once_it_is_there(seen):
    v = seen(roomier={"params": {"t": 5.0}, "set": {"t": 5.0}, "mass_g": 96.2, "room": 1.3})
    assert v["closest"]["more"] == {"set": {"hold_t": [5.0, 5.0]}, "text": "Give it more room: thickness 5 mm, about 96 g", "run": True}
    assert not (seen(roomier=None)["closest"]["more"] or {}).get("run") and "wall" in v["caveat"]


def test_every_size_that_can_be_fixed_has_a_name():
    assert [make_spec.hold_label(f"hold_{k}") for k in ("t", "r", "wide", "t_shelf")] == ["Thickness", "Inside corner radius", "Width", "Shelf thickness"]


def _row(name, value=0.0, limit=0.05, ok=True):
    return {"name": name, "value": value, "limit": limit, "op": "<=", "unit": "mm", "ok": ok, "margin": None, "required": 1.0, "source": "stated", "method": "", "assumes": "", "plain": ""}


def test_a_boxs_sizes_are_one_line_and_its_inside_is_named_as_its_outside():
    spec = parse.parse("A box 100 by 60 by 40 mm, 3 mm walls, printed in PLA")["job"]["spec"]
    N = make_view.Names(spec, make_spec.inputs({"spec": spec}))
    rows = [_row("inside: cavity width error"), _row("inside: cavity length error"), _row("size x error"), _row("size y error")]
    one = make_view.checks({"rows": rows}, N, {})
    assert [c["name"] for c in one] == ["All sizes as asked"] and one[0]["said"]["asked"] == "Length 100 mm, width 60 mm, inside length 94 mm, inside width 54 mm"
    rows[2] = _row("size x error", 0.4, ok=False)
    assert {(c["name"], c["status"]) for c in make_view.checks({"rows": rows}, N, {})} == {("The other sizes are as asked", "pass"), ("Length is as asked", "fail")}


def test_a_design_tried_is_a_dot_of_the_chart():
    p = progress.Progress("make")
    e = p._make("judged", {"candidate": "a", "level": "coarse", "n": 3, "mass_g": 80.2, "failed": ["x"], "share": 0.8})
    assert e["trial"] == {"mass_g": 80.2, "room": 0.8, "passes": False, "final": False, "shape": "a"} and "trial" not in p._make("judged", {"candidate": "a", "n": 4, "mass_g": 80.2, "failed": []})


def test_progress_says_what_is_being_tried():
    p = progress.Progress("make") if hasattr(progress, "Progress") else None
    if p is None:
        p = next(c for c in vars(progress).values() if isinstance(c, type) and hasattr(c, "_make"))("make")
    a = p._make("candidates", {"ids": ["a", "b"]})
    b = p._make("judged", {"candidate": "a", "level": "coarse", "n": 3, "mass_g": 80.2, "failed": []})
    c = p._make("judged", {"candidate": "a", "level": "final", "n": 3, "mass_g": 80.2, "failed": ["strength (main)"]})
    assert a["detail"] == "2 shapes can do this" and "lightest that passed the quick check is 80 g" in b["detail"] and "stouter" in c["detail"]


# ---------------------------------------------------------------- the search and its final judge
def test_a_corner_the_quick_mesh_reads_low_is_rounded_more_and_the_limits_stay():
    """the quick judge says every radius holds; the final one only from 3 mm. The next try has a larger radius, and what is returned passed the final judge"""
    spec, tried = {"name": "x"}, []

    def judge(spec, cand, p, level="coarse"):
        r, final = p["r"], level == "final"
        m = (1 + 0.15 * r) * (1 if not final else 0.95 if r >= 3 else 0.7)
        tried.extend([r] if final else [])
        return {"rows": [{"name": "strength (main)", "ok": m >= 1, "value": m, "limit": 1.0, "op": ">=", "unit": "x", "margin": m, "required": 1.0}], "mass_g": 50.0 + r, "solid": None, "detail": {}}
    judge = R.Judge(judge, lambda *a, **k: None, isolate=False)
    t = R.Topology({"id": "a", "free": {"r": [1.0, 6.0]}, "design": {}}, spec, judge, lambda *a, **k: None)
    for r in (1.0, 2.0, 3.0, 4.0, 6.0):
        t.ev({"r": r})
    won, rec, fin = R.finalists([t], judge, lambda *a, **k: None)
    assert won is t and rec["params"]["r"] >= 3 and fin["rows"][0]["ok"] and tried == sorted(tried)


def test_a_plate_with_a_thickness_is_that_thick_all_over():
    from phlasma.request import synth
    spec = R.defaults(make_spec.resolve(parse.parse("A NEMA 17 motor mounting plate in aluminium, 5 mm thick")["job"])["spec"])
    assert "round_flanged" not in {c["id"] for c in synth.candidates(spec)}


def test_only_a_shape_that_has_the_held_size_is_tried():
    cands = [{"id": "a", "free": {"t": [1, 5]}}, {"id": "b", "free": {"w": [1, 5]}}]
    assert R._held(cands, {"t": 3}) == [{"id": "a", "free": {"t": [3.0, 3.0]}}]
    with pytest.raises(R.Refused):
        R._held(cands, {"q": 3})


# ---------------------------------------------------------------- an outside reader, which is a script here
TEXT = 'Bronze spacer block 2 inch long, 30 x 20 mm, two 6.5 mm holes 1-1/4" apart, rounded edges'
FAKE = '''import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
p = sys.stdin.read()
facts = "list the facts that must be true" in p
with open(os.path.join(here, "asked.txt"), "a") as f:
    f.write(("facts" if facts else "spec") + (" saw-spec" if facts and "pattern_linear" in p else "") + "\\\\n")
print(open(os.path.join(here, "facts.json" if facts else "spec.json")).read())
'''.replace("\\\\n", "\\n")


def test_an_outside_reader_is_off_until_it_is_named(monkeypatch):
    monkeypatch.delenv(reader.ENV, raising=False)
    assert reader.command() == []
    monkeypatch.setenv(reader.ENV, "some-model -p")
    assert reader.command() == ["some-model", "-p"]


def test_the_routers_own_machine_can_be_the_reader(monkeypatch):
    """only a backend on one's own machines, only when no command is named; its silence is a connection problem, never a verdict on the request"""
    from phlasma.router import config, part_reader
    monkeypatch.delenv(reader.ENV, raising=False)
    B = {"spark": {"kind": "openai", "base_url": "http://127.0.0.1:1/v1", "model": "m", "local": True}, "haiku": {"kind": "anthropic", "model": "h"}}
    monkeypatch.setattr(config.Config, "load", lambda self: {"backends": B})
    assert reader.backend() == "spark" and reader.there()
    monkeypatch.setattr(part_reader, "read", lambda text, bid: (_ for _ in ()).throw(part_reader.NotReady("down")))
    r = reader.read(TEXT)
    assert r["verb"] is None and "connection" in r["refused"]
    B["spark"]["base_url"] = ""
    assert reader.backend() is None and not reader.there()


@pytest.mark.parametrize("text", [x for _, xs in make_spec.NEAR for x in xs])
def test_every_request_offered_as_close_is_read(text):
    r = parse.parse(text)
    assert r["verb"] == "make" and not r["missing"] and not r["refused"]


def test_a_t_bracket_and_a_hole_at_each_end():
    from phlasma.request import synth
    from phlasma.request.run import defaults, named_shape
    r = parse.parse("a steel T bracket that holds 100 N at 50 mm from the wall, two M6 bolts")
    spec = defaults(r["job"]["spec"])
    got, _, what = named_shape(spec, synth.candidates(spec))
    assert r["title"] == "T bracket" and [c["id"] for c in got] == ["tee_plain"] and what == "a T bracket"
    assert "tee_plain" not in {c["id"] for c in synth.candidates({**spec, "text": "a steel L bracket"})}
    v = now(parse.parse("a steel plate 200 by 60 by 6 mm with one hole at each end for M8")["job"])
    assert v["i0_screw"] == "M8" and v["i0_count"] == 2 and v["i0_dx"] == 168


def test_an_outside_reader_is_asked_twice_and_its_facts_never_see_the_spec(tmp_path, monkeypatch):
    from tests.request.test_describe import FACTS, SPEC
    (tmp_path / "fake.py").write_text(FAKE)
    (tmp_path / "spec.json").write_text(json.dumps(SPEC))
    (tmp_path / "facts.json").write_text(json.dumps(FACTS))
    monkeypatch.setenv(reader.ENV, f'"{sys.executable}" "{tmp_path / "fake.py"}"')
    assert parse.parse(TEXT)["verb"] is None
    r = reader.read(TEXT)
    assert r["verb"] == "make" and r["reader"] == reader.SAYS and now(r["job"])["d_L"] == 50.8 and r["job"]["facts"]
    assert (tmp_path / "asked.txt").read_text().split("\n")[:2] == ["spec", "facts"]


def test_a_reader_that_answers_nonsense_or_not_at_all_is_a_plain_refusal(monkeypatch):
    r = reader.read(TEXT, call=lambda p: "no idea")
    assert r["verb"] is None and r["refused"].startswith("A language model read this too")
    monkeypatch.setenv(reader.ENV, "/nowhere/at-all")
    assert reader.ENV in reader.read(TEXT)["refused"]


@pytest.mark.parametrize("said, unit, value", [("40 kg", "kg", 40), ("88 lb", "kg", None), ("400 N", "N", 400), ("0.4 kN", "N", 400)])
def test_a_load_keeps_its_number_and_unit_when_something_else_is_changed(said, unit, value):
    """a fix that changed only the material showed 40 kg as 392.266 kg (2 Jan 2027)"""
    from phlasma.app import make_spec, parse
    job = parse.parse(f"An L bracket 200 mm deep that holds {said}, three M5 screws, in steel")["job"]
    load = lambda j: next(i for i in make_spec.inputs(j) if i["key"] == "load0")          # noqa: E731
    was = load(job)
    assert was["unit"] == unit and was["source"] == "stated" and (value is None or was["value"] == value)
    for ch in ({"material": "6061_T6"}, {"size_x": 180}, {"material": "birch_ply", "size_x": 210}):
        now = load({**job, **ch})
        assert (now["value"], now["unit"], now["source"]) == (was["value"], unit, "stated"), ch
    assert load({**job, "load0": was["value"] / 2})["value"] == was["value"] / 2


def test_cures_of_a_wooden_bracket_are_named_by_the_values_of_its_sentence(tmp_path):
    job = parse.parse("An oak shelf bracket 200 mm deep and 20 mm thick that holds 40 kg, three M5 screws")["job"]
    row = {**_row("strength (main)", 1.2, 3.0, ok=False), "margin": 0.4, "method": "FEA, 9 tets: highest von Mises 4.6 MPa outside the support zones at (0, 1.5, 24) against 5.5 MPa (beside the washer of screw 1 of mount, which carries 9 N)"}
    w = [{"change": "interfaces.0.screw", "from": "M5", "to": "M10"}, {"change": "loads.0.force_n", "from": 392.266, "to": 98.0665}, {"change": "size_mm.y", "from": 20.0, "to": 39.0, "also": {"change": "interfaces.0.screw", "from": "M5", "to": "M8"}},
         {"change": "size_mm.x", "from": 200.0, "to": 150.0}]
    m = {"status": "failed", "spec": R.defaults(job["spec"]), "rows": [row], "diagnosis": {"candidate": "angle_gussets", "params": {"t": 20.0}, "would_pass_with": w, "tried": ["interfaces.0.screw", "loads.0.force_n"]}}
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "make.json").write_text(json.dumps(m))
    got, _ = make_view.cures(str(tmp_path), job)
    sets = [f["set"] for f in got]
    reach = now(job)["i1_reach"]
    assert "load0" in sets[-1] and not any("load0" in x for x in sets[:-1])          # less load is the last thing to give way
    assert {"i0_screw": "M10"} in sets and {"load0": 10.0} in sets and {"size_y": 39.0, "i0_screw": "M8"} in sets and {"size_x": 150.0, "i1_reach": reach - 50} in sets
    assert all(f["result"] == "verified" for f in got) and all(make_spec.resolve({**job, **f["set"]})["edited"] for f in got)
    why = make_view._weak(m)
    assert why["text"] == "White oak splits along the grain beside a screw: 4.6 MPa there, and 1.8 MPa is the most this part may take."


def test_the_pull_on_the_wall_screws_is_said_and_a_taller_leg_offered(seen):
    pull = {"on": "mount", "case": "main", "each_n": 367.7, "total_n": 1103.0, "screws": 3, "hardest": 3, "arm_mm": 24.0, "moment_nmm": 26478.0, "screw": "M6", "by": "leverage", "taller": {"set": {"e_fixed": 70.0}, "by_mm": 54.0, "each_n": 113.2, "mass_g": 667.0, "params": {}}}
    v = seen(pull=pull)
    assert v["caveat"] == "Wall plugs aren\u2019t checked: each must hold about 370\u202fN (38 kg)." and "54 mm taller it is about 110\u202fN (11 kg)" in v["caveat_more"] and v["taller"]["set"] == {"hold_e_fixed": [70.0, 70.0]}
    assert any("turning moment, 26 N m" in x for n in v["notes"] for x in n["items"])
    assert not seen()["caveat_more"] and "taller" not in seen()
    even = {**pull, "each_n": 2097.3, "moment_nmm": 129447.8, "screws": 2, "hardest": 1, "by": "balance", "each": [0.0, 2097.3], "push_n": 2097.1, "below_mm": 61.7, "checked_n": 4460.7, "side_n": 294.2, "taller": None}
    v = seen(pull=even)
    assert "must hold about 2,100" in v["caveat"] and "turning moment of 130 N m" in v["caveat_more"] and "62 mm below it" in v["caveat_more"]
    assert any("checked for more, 4,500 N" in x for n in v["notes"] for x in n["items"])


def test_a_change_can_name_the_stock_it_starts_from():
    """ "from flat bar, bent" was not understood (2 Jan 2027)"""
    from phlasma.app import parse
    job = parse.parse("A steel wall bracket that holds 400 N, 150 mm from the wall, with two M8 screws")["job"]
    for words, process in (("from flat bar, bent", "sheet"), ("use angle", "sheet"), ("mill it", "cnc"), ("from plate", "cnc")):
        r = parse.edit(words, "make", job, None)
        assert r["job"].get("process") == process or r["set"].get("process") == process, (words, r)


def test_reach_is_the_depth_and_an_assumed_load_goes_with_it():
    """an assumed load stayed 138 mm out when the bracket grew, so the longer bracket was checked for less than its tip (2 Jan 2027)"""
    from phlasma.app import make_spec, parse
    at = lambda j: {i["key"]: i["value"] for i in make_spec.inputs(j)}          # noqa: E731
    job = parse.parse("A shelf bracket that sticks out 150 mm and holds 20 kg")["job"]
    assert (at(job)["size_x"], at(job)["i1_reach"]) == (150, 150)          # at the end is at the full depth
    for words, x in (("reach 180 mm", 180), ("160 mm deep", 160)):
        r = parse.edit(words, "make", job, None)
        assert r["set"] == {"size_x": x} and at(r["job"])["i1_reach"] == x
        assert make_spec.resolve(r["job"])["spec"]["interfaces"][1]["at"][0] == x          # what the judge gets, not only what is shown
    assert parse.edit("load 100 mm from the wall", "make", job, None)["set"] == {"i1_reach": 100}
    said = parse.parse("A shelf bracket 150 mm deep that holds 20 kg at 100 mm from the wall")["job"]
    k = next(k for k in at(said) if k.endswith("_reach"))
    assert at({**said, "size_x": 200})[k] == 100


def test_hole_spacings_are_named_as_the_part_hangs():
    wall, flat = {"normal": "-x"}, {"normal": "-z"}
    assert [make_spec.way(wall, q, True) for q in ("dx", "dy")] == ["side to side", "up and down"]
    assert [make_spec.way(flat, "dx", True), make_spec.way(flat, "dy", False)] == ["along", "across"]


def test_a_rib_between_the_legs_is_found_and_measured():
    rib = {"id": "rib", "type": "prism", "normal": "y", "from": "-t/2", "depth": "t", "points": [[0, 0], ["L", 0], [0, "-L"]]}
    (a, b), = make_view.ribs({"params": {"t": 4, "L": 50}, "features": [rib, {"id": "plate", "type": "box"}]}, {"t": 6})
    assert abs(a[1] - b[1]) == pytest.approx(6) and a[0] == b[0] and a[2] == b[2]
    assert make_view.ribs({"params": {}, "features": [{"id": "plate", "type": "box"}]}, {}) == []


def test_the_load_arrow_says_the_unit_that_was_asked_for():
    def said(unit, show, value, newtons):
        s = {"loads": [{"vec": [0, 0, -newtons], "label": f"{newtons:.0f} N"}]}
        W.as_asked(s, {"verb": "make", "inputs": [{"key": "load", "unit": unit, "show_unit": show, "value": value}]})
        return s["loads"][0]["label"]
    assert said("N", "kg", 196.133, 196.133) == "20 kg (196\u202fN)" and said("kg", None, 20, 196.133) == "20 kg (196\u202fN)"
    assert said("N", None, 300, 300) == "300 N (31\u202fkg)" and said("N", "kg", 100, 196.133) == "196 N"        # another load keeps its own words


def test_a_check_with_nothing_to_look_at_is_left_out_and_an_open_hole_gets_no_fit():
    from phlasma.app import make_view
    row = lambda said: {"name": "make (inside corners)", "value": 10.0, "limit": 1.0, "op": ">=", "unit": "x need", "ok": True, "margin": 10.0, "method": said, "source": "rule"}
    assert make_view._free(row("cnc: 0 corners only an upright cutter can reach")) and make_view._free(row("0 corners")) and not make_view._free(row("cnc: 4 corners only an upright cutter can reach")) and not make_view._free(row("cnc: 10 corners"))
    from phlasma.request.parse import parse
    hole = lambda t: next(i for i in parse(t)["job"]["spec"]["interfaces"] if i["kind"] == "bore")
    plate = "A flat aluminium plate 120 by 80 mm, 6 mm thick, with four M5 holes 10 mm in from the corners and a 30 mm hole in the middle"
    assert hole(plate)["fit"] == "plain"


def test_a_row_that_was_never_reached_is_not_called_a_failure(seen, made):
    """when the shape itself does not fit, the strength of it was not worked out: that is open, neither a pass nor a fail"""
    from phlasma.app import words
    from phlasma.request.judge import _skipped
    m = {"rows": [_skipped("buckling (main)", "x", 1.0, ">=", 0.0, "the shape does not fit", "assumed")]}
    assert m["rows"][0]["ok"] is False
    assert [c["status"] for c in make_view.checks(m, make_view.Names({"interfaces": [], "loads": []}, []), {})] == ["open"]
    assert words.headline(2, 10, 3) == "2 checks fail, 5 pass, 3 not worked out yet" and words.headline(1, 2) == "1 check fails, 1 passes"


def test_a_spacer_may_be_told_across_and_long():
    job = parse.parse("An aluminium spacer 30 mm across, 40 mm long, with an M8 clearance hole")["job"]
    assert job["spec"]["size_mm"] == {k: {"eq": v} for k, v in (("x", 30.0), ("y", 30.0), ("z", 40.0))}


def test_a_turned_part_has_no_laser_file_and_its_drawing_comes_first():
    from build123d import Box, Cylinder
    from phlasma.app import handover
    from phlasma.request import files as F
    assert F._turned(Cylinder(4, 20) - Cylinder(1.6, 20), {"process": "cnc", "material": "brass_C360"})
    assert not F._turned(Box(40, 30, 6), {"process": "cnc", "material": "aluminium_6061_T6"})
    names = ("part.step", "part.dxf", "part.drawing.pdf")
    v = {"verb": "make", "title": "Spacer", "status": "verified", "way": "turn", "inputs": [], "parts": [], "files": [{"name": n, "path": f"runs/1/{n}"} for n in names]}
    assert [f["name"] for f in handover.files(v)] == ["part.drawing.pdf", "part.step"]
    assert "part.dxf" in [f["name"] for f in handover.files({**v, "way": "mill"})]


def test_a_load_under_a_bench_hangs_from_it():
    """a part screwed to the underside of something carries its load below it: the words and the arrow both say down"""
    r = parse.parse("a steel bracket for the underside of a workbench, 100 mm deep, holds 60 kg, two M8 bolts")
    by = {i["key"]: i for i in r["inputs"]}
    d = by["load0_dir"]
    assert dict(d["options"] if isinstance(d["options"][0], (list, tuple)) else [(o["value"], o["label"]) for o in d["options"]])[d["value"]] == "hanging straight down"
    assert by["i1_reach"]["label"] == "Distance from the top"
