"""What a workshop gets with a requested part: a sheet with its material, stock and finish and a size for every face, a shopping list and the steps (phlasma/request/workshop.py)."""
import glob
import json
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
