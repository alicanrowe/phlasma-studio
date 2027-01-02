"""The verdict names the place, and says ok only when the sheet vouches for the part (cases: breakit/cases_verdict6.py)."""
import pytest

from tests.breakit import cases_verdict6 as C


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
