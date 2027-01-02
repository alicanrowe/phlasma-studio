"""The verdict names the place, and says ok only when the sheet vouches for the part (cases: breakit/cases_verdict6.py)."""
import json

import numpy as np
import pytest
from scipy.spatial import cKDTree

from phlasma.cad import overlay_sheet as O
from tests.breakit import cases_verdict6 as C, cases_verdict6b as D


def _text(r, k):
    return str(r["checks"][k])


def test_right_part_needs_no_volume():
    r = C.full(C.plate(), C.plate_sheet())
    assert r["status"] == "ok" and not any(k == "volume" for k in r["checks"])


def test_skin_over_the_window_is_named_with_its_thickness():
    r = C.full(C.plate(skin=1.0), C.plate_sheet(), read=C.WINDOW)
    assert r["status"] == "check_failed" and "metal" in _text(r, "openings_are_open") and "1.00 mm of metal behind it" in _text(r, "coverage")


def test_a_view_nobody_laid_over_keeps_it_from_ok():
    r = C.full(C.plate(), C.plate_sheet(), views={k: v for k, v in C.VIEWS.items() if k != "iso"})
    assert r["status"] != "ok" and "nobody laid the part over" in _text(r, "views_laid_over")


def test_overlay_of_another_step_is_refused():
    r = C.full(C.plate(), C.plate_sheet(), old=C.plate(floor=6.0))
    assert r["status"] == "check_failed" and "views_laid_over" in r["failed_checks"]


def test_rounds_swapped_are_named_under_their_arrows():
    r = C.full(C.plate(left=3.0, right=6.0), C.plate_sheet())
    assert "under its arrow" in _text(r, "edge_callouts_placed")


@pytest.mark.parametrize("why, ok", [("thread depth: a STEP does not carry it", True), ({"kind": "thread", "why": "M8"}, True), ("held by the other rows", False)])
def test_left_out_reasons(why, ok):
    r = C.full(C.plate(), C.plate_sheet(more=[C.DEEP]), C.ROWS + C.VOL(C.plate()), left_out={"d3": why}, overlay=False)
    assert (r["status"] == "ok") is ok and r["status"] in ("ok", "not_fully_checked")


# ---- right, wrong and undecided said apart (cases: breakit/cases_verdict6b.py)
def _case(i):
    return next(c for c in D.CASES if c.id == f"verdict6b/{i}").run()


@pytest.mark.parametrize("i", ["ink-crowd", "seam-thin", "tone-right", "count-right", "conflict-row", "shape-a-little"])
def test_a_right_part_is_not_called_wrong(i):
    assert _case(i)[0] == "pass"


@pytest.mark.parametrize("i", ["seam-wide", "tone-groove-missing", "count-three", "conflict-part-wrong", "shape-plainly"])
def test_a_wrong_part_is_called_wrong(i):
    v, said = _case(i)
    assert v == "fail" and "check_failed" in said


def test_undecided_things_come_in_a_list_largest_first():
    r = C.full(C.plate(floor=7.15), D.plate_sheet())
    mm = [q["mm"] for q in json.load(open(r["outputs"]["report"]))["undecided"] if q["mm"] is not None]
    assert r["status"] == "not_fully_checked" and mm and mm == sorted(mm, reverse=True)


def test_hidden_lines_on_flat_pieces_are_the_kernels():
    d, x = np.array([1, 1, -1]) / 3 ** .5, np.array([1, -1, 0]) / 2 ** .5
    s = C.bracket().wrapped
    a, b = O.project(s, d, x, 7.0), O.faceted(s, d, x, 7.0)
    A, B = (np.concatenate(e["sharp"] + e["smooth"]) for e in (a, b))
    assert abs(A @ [1, 0]).max() < 200 and np.percentile(cKDTree(B).query(A)[0], 99) < 0.1 and np.percentile(cKDTree(A).query(B)[0], 99) < 0.1
