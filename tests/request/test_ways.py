"""One way of making a part, chosen once (phlasma/request/ways.py), and what a workshop reads of it: the list, the drawing, the steps."""
import json
import re

import pytest

pytest.importorskip("build123d")
from build123d import Align, Box, Cylinder, Pos, Rot  # noqa: E402


def test_no_laser_is_named_for_a_sheet_its_own_list_does_not_have():
    from phlasma.request import ways as W
    assert W.carried("A36", 6.35) == W.VENDOR
    assert W.carried("A36", 12.0) == W.SECOND_SOURCE
    assert W.carried("6061_T6", 20.0) is None          # a 20 mm aluminium outline was once sent to a laser that takes half of that


def test_a_large_hole_says_how_it_is_made():
    from phlasma.request import workshop as WS
    said = [WS.wide(d, True) for d in (20.0, 50.0, 200.0)]
    assert "large drill" in said[0] and "hole saw" in said[1] and "hole saw" not in said[2] and "jigsaw" in said[2]


def test_bar_of_one_size_is_bought_as_one_length(tmp_path):
    from phlasma.cad import deliver as DL
    row = lambda title, d, long, n=1, kg=0.1: {"title": title, "material": "1018_cold_drawn", "quantity": n, "stock": {"shape": "round bar", "say": f"{d} mm across, {long} mm long", "kg": kg, "d": d, "long": long}}
    (tmp_path / "made.json").write_text(json.dumps({"a": row("Swivel pad", 20, 16), "b": row("Handle hub", 20, 28, 2), "c": row("Handle bar", 8, 117)}))
    DL.lists(str(tmp_path), [], [])
    buy = json.loads((tmp_path / "buy.json").read_text())
    assert [(r["qty"], r["spec"]) for r in buy] == [(1, "20 mm across, 72 mm long"), (1, "8 mm across, 117 mm long")] and buy[0]["kg"] == 0.3
    assert "3 pieces" in buy[0]["note"] and "2 x handle hub, 28 mm each" in buy[0]["note"] and "sawn" not in buy[1]["note"]


def _said(path):
    return re.findall(r"<text [^>]*>([^<]*)</text>", open(path, encoding="utf-8").read())


def test_an_inch_sheet_is_us_paper_and_wood_is_in_fractions(tmp_path):
    from phlasma.cad import drawing as DR, sheet_check as SC
    board = Box(139.7, 19.05, 285.75) - Pos(20, 0, 50) * Rot(90, 0, 0) * Cylinder(2.5, 80)
    for how, shown in (("wood", "5 1/2 (5.5) [139.7]"), ("cut", "5.5 [139.7]")):
        path = str(tmp_path / f"{how}.svg")
        r = DR.sheet(board, "Side", path, inch=True, meta={"finish": how, "material": "oak"})
        got = SC.check(board, path)
        assert r["clear"] and r["paper"] == "ANSI B" and shown in _said(path) and not got["missing"] and not got["wrong"]
        assert any("\u00d80.197 [5]" in t for t in _said(path))          # no fraction is near enough to a 5 mm drill
    assert any("11 x 17 in" in t for t in _said(path))
    assert DR.sheet(board, "Side", path)["paper"] in ("A4", "A3")


def test_the_notes_are_numbered_and_large_enough_to_read(tmp_path):
    from phlasma.cad import drawing as DR
    note = "Tap M3, 9 mm of full thread in holes drilled 11 deep: 30 for the rails. Mill the seat in the underside: 43.3 wide on the centre line, 5 deep. Break sharp edges 0.5 mm."
    path = str(tmp_path / "p.svg")
    assert DR.sheet(Box(380, 310, 15) - Cylinder(20, 15, align=(Align.CENTER,) * 3), "Plate", path, meta={"finish": "profile", "note": note})["clear"]
    said = open(path, encoding="utf-8").read()
    assert all(f">{n}.</text>" in said for n in range(1, 7))
    assert float(re.search(r'font-size="([\d.]+)"[^>]*>Simulation only', said)[1]) >= 2.8


def test_letters_of_holes_are_as_large_as_sizes_and_stand_on_a_line(tmp_path):
    from phlasma.cad import sheet as S
    pg = S.Page(200, 100)
    pg.circle("v", 50, 50, 3)
    assert S._named(pg, [(50, 50)], 3, "A")
    (_, x, y, text, h, *_), = [o for o in pg.ops if o[0] == "text"]
    assert text == "A" and h == S.TEXT and len([o for o in pg.ops if o[0] == "line"]) == 1 and 3 < ((x - 50) ** 2 + (y - 50) ** 2) ** 0.5 < 12
