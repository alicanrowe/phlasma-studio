"""What a workshop gets with a requested part: a sheet with its material, stock and finish and a size for every face, a shopping list and the steps (phlasma/request/workshop.py)."""
import glob
import json
import math
import os
import re

import pytest

pytest.importorskip("build123d")


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """the files of one finished search, made again from its stored design"""
    from phlasma.request import files as F
    d = json.load(open(os.path.join(os.path.dirname(__file__), "data", "l_bracket.json")))
    out = str(tmp_path_factory.mktemp("bracket"))
    _, extra = F.write_all(d["spec"], {**d["design"], "id": d["design"]["candidate"]}, d["design"]["params"], {"mass_g": d["mass_g"], "rows": d["rows"], "detail": None}, out, lambda *a, **k: None)
    return out, extra


def test_the_sheet_says_what_it_is_made_of_and_fixes_every_face(made):
    out, extra = made
    row = next(r for r in extra["rows"] if r["name"].startswith("drawing: faces"))
    assert row["ok"] and row["value"] == 0
    said = " ".join(re.findall(r"<text [^>]*>([^<]*)</text>", open(glob.glob(out + "/*.drawing.svg")[0], encoding="utf-8").read()))
    for what in ("L bracket", "6061-T6 aluminium", "ISO 2768-m", "Break sharp edges 0.5 mm", "no coating", "Stock"):
        assert what in said, what
    assert "l-bracket" not in said and "6061_T6" not in said


def test_the_shopping_list_has_the_stock_and_the_screws(made):
    rows = {r["name"]: r for r in json.load(open(os.path.join(made[0], "buy.json")))}
    block, screw = rows["Block, 6061-T6 aluminium"], rows["Screw M6"]
    assert [float(x) for x in re.findall(r"[\d.]+", block["spec"])][:3] == [93, 67, 34]          # the part's box with 3 mm on each size
    assert screw["qty"] == rows["Washer M6"]["qty"] == 2 and "length depends on the wall" in screw["spec"]          # nobody said what the wall is made of


def test_the_steps_start_at_the_saw_and_end_at_the_wall(made):
    todo = json.load(open(os.path.join(made[0], "todo.json")))
    at = [next(i for i, t in enumerate(todo) if re.search(w, t)) for w in ("^Saw", "^Mill the outside", "^Drill 2 holes 6.6 mm", "sharp edge", "^Hold the part against the wall")]
    assert at == sorted(at)


def test_the_steps_and_the_cutting_file_agree_on_the_holes():
    hole = lambda axis, through=True: {"d": 5.0, "through": through, "axis": axis, "len": 6.0, "sunk": None, "steps": [(5.0, 6.0, True)]}
    q = {"flat": {"normal": "z"}, "stacks": [hole((0, 0, 1)), hole((1, 0, 0)), hole((0, 0, 1), False)]}
    from phlasma.request import workshop as WS
    assert [WS._cuts(q, h) for h in q["stacks"]] == [True, False, False] and WS._in_file(q) == " 1 of the 3 holes is in the file."


def test_one_flat_size_on_the_list_the_drawing_and_the_cutting_file(tmp_path):
    """a bracket bent from sheet once had three sheet sizes, and holes of straight lines in its cutting file"""
    ezdxf = pytest.importorskip("ezdxf")
    from build123d import Axis, Box, Cylinder, Pos, Rot, fillet

    from phlasma.cad import drawing as DW, sheet_check as SC, unfold as U
    from phlasma.request import workshop as WS
    s = (Pos(50, 0, 2.5) * Box(100, 80, 5)) + (Pos(2.5, 0, 30) * Box(5, 80, 60))
    s = fillet([e for e in s.edges().filter_by(Axis.Y) if abs(e.center().X - 5) < 0.01 and abs(e.center().Z - 5) < 0.01], 5)
    s = fillet([e for e in s.edges().filter_by(Axis.Y) if abs(e.center().X) < 0.01 and abs(e.center().Z) < 0.01], 10)
    for y in (-28, 0, 28):
        s = s - Pos(0, y, 40) * Rot(0, 90, 0) * Cylinder(3.3, 40)
    s = s.solids()[0]
    spec = {"material": "A36", "process": "sheet", "name": "angle-bracket", "loads": [{"on": "x"}]}
    q = WS.look(s, spec, {"design": {"params": {"t": 5.0}, "features": []}}, s.volume * 7.85e-3, [])
    got = WS.stock(s, spec, q)
    f = q["blank"]
    assert f["long"] == pytest.approx(100 + 60 - 20 + math.pi / 2 * (5 + 0.4 * 5), abs=0.02) and f["wide"] == pytest.approx(80, abs=0.01)
    assert got["say"] == "5 mm thick, 151 x 80 mm before bending" and got["sheet"] == "5 mm sheet, 151 x 80 mm flat" and got["kg"] == pytest.approx(151 * 80 * 5 * 7.85e-6, rel=1e-3)
    todo = " ".join(WS.steps(spec, {"design": {"features": []}}, q, got, []))
    assert "151 x 80 mm, from 5 mm sheet" in todo and "90\u00b0" in todo and "holes are in the file" in todo
    U.write_flat(f, str(tmp_path / "a.dxf"))
    round_ = [e for e in ezdxf.readfile(tmp_path / "a.dxf").modelspace().query("CIRCLE") if e.dxf.layer == "CUT_INNER"]
    assert len(round_) == 3 and {round(2 * e.dxf.radius, 3) for e in round_} == {6.6}
    DW.sheet(s, "Bracket", str(tmp_path / "a.svg"), meta={"flat": f, "thickness": got["sheet"], "finish": WS.finish(spec, q)})
    read = SC.check(s, str(tmp_path / "a.svg"))
    said = " ".join(re.findall(r"<text [^>]*>([^<]*)</text>", (tmp_path / "a.svg").read_text(encoding="utf-8")))
    assert not read["missing"] and not read["wrong"] and re.search(r"Bend (up|down) 90\u00b0, R5 inside", said) and "Flat pattern, 1:" in said and "As cut" in said


def test_the_class_of_a_screw_is_on_the_list_only_where_a_load_was_checked():
    from phlasma.request import workshop as WS
    from phlasma.request.synth._shared import SCREWS
    sc = [{"screw": "M6", "wood": False, "d": 6.6, "count": 2, "tapped": False, "grip": 5.0, "head": "flat", "on": "the wall", "wall": True, "tab": SCREWS["M6"]}]
    got = {"shape": "plate", "say": "5 mm thick", "kg": 0.1}
    for loads, said in (([{"on": "x"}], True), ([], False)):
        rows = WS.buy({"material": "A36", "loads": loads}, {"mass": 100.0}, got, sc)
        assert ("class 8.8" in rows[1]["spec"]) is said and ("strength check" in rows[2]["note"]) is said


def test_a_sheet_is_bought_in_the_sizes_of_its_own_units():
    from phlasma.request import run as R, workshop as WS
    assert 5.0 in R.stock_mm("A36")[0] and not any(4.5 < t < 5 for t in R.stock_mm("A36")[0])
    assert 4.7625 in R.stock_mm("A36", True)[0] and 4.7625 in R.stock_mm("6061_T6", True)[0]          # 3/16 in, not the 0.188 a list prints
    assert R.stock_mm("5052_H32")[0] == R.stock_mm("5052_H32", True)[0]          # no metric list was found
    assert WS._sold(7.0, {"material": "A36"}) == 8.0 and WS._sold(3.175, {"material": "6061_T6", "grid": "in"}) == 3.175


def test_screws_into_a_stud_are_bought_in_the_length_the_check_counted_on():
    from phlasma.request import workshop as WS
    sc = [{"screw": "#10", "wood": True, "d": 5.159, "count": 3, "tapped": False, "grip": 34.0, "head": "pocket", "on": "the wall", "wall": True, "tab": None, "shelf": False,
           "behind": ("stud", "a stud"), "stud": {"name": "#10", "length": 88.9, "gap": 12.7, "deep": 42.2, "holds_n": 630.0}},
          {"screw": "#8", "wood": True, "d": 4.366, "count": 2, "tapped": False, "grip": 22.0, "head": "flat", "on": "the part that goes on it", "wall": False, "tab": None, "shelf": True, "behind": ("stud", "a stud"), "stud": None}]
    _, wall, shelf = WS.buy({"material": "white_oak", "loads": [{"on": "x"}]}, {"mass": 600.0}, {"shape": "board", "say": "a board"}, sc)
    assert wall["name"] == "Wall screw #10" and "88.9 mm long" in wall["spec"] and "the stud" in wall["note"] and "not checked" not in wall["note"]
    assert shelf["name"] == "Shelf screw #8" and "plug" not in str((wall, shelf))
