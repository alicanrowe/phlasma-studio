"""overlay_sheet, the `dimension` requirement and read_sheet's newer habits, one level below the cases in tests/breakit/cases_draw4.py. Sheets and parts are made here."""
import json
import math

import numpy as np
import pytest

pytest.importorskip("skimage")
from phlasma.cad import overlay_sheet as O, part_check as PC, sheet_trace as T, stated_dims as S
from phlasma.cad.read_sheet import read_sheet
from phlasma.core.jobs import BadJob
from tests.breakit import cases_draw4 as C

NO = lambda *a, **k: None


def _over(tmp_path, sheet, part, views, **job):
    r = O.overlay_sheet({"step": C.step_of(part), "image": sheet.save(), "views": views, **job}, str(tmp_path), NO)
    return r, json.load(open(tmp_path / "overlay_sheet.json"))["views"]


def test_a_line_in_the_wrong_place_is_named_with_its_offset(tmp_path):
    r, v = _over(tmp_path, C.hub_sheet(), C.hub(rib=15.5), {"front": C.VIEWS["front"]}, limit_mm=1)
    f = [x for x in v["front"]["finds"] if x["what"] in ("beside", "not_drawn")]
    assert not r["checks"]["part_is_as_drawn"]["pass"] and f
    assert abs(f[0]["at_mm"][0] - 59.5) < 0.3 and f[0]["at_mm"][2] is None             # the right side of the rib; the depth is not known from a front view


def test_offset_in_mm_is_right(tmp_path):
    _, v = _over(tmp_path, C.hub_sheet(), C.hub(bore=(25.4, 30)), {"front": C.VIEWS["front"]}, limit_mm=1)
    b = [x for x in v["front"]["finds"] if x["what"] == "beside"]
    assert b and max(x["off_mm"] for x in b) == pytest.approx(0.4, abs=0.08)
    assert all(abs(math.dist(x["at_mm"][:2], (25.4, 30)) - 11) < 0.3 for x in b)


def test_missing_slot_is_a_drawn_line_without_an_edge(tmp_path):
    _, v = _over(tmp_path, C.hub_sheet(), C.hub(slot=False), {"front": C.VIEWS["front"]})
    n = [x for x in v["front"]["finds"] if x["what"] == "no_edge"]
    assert sum(x["length_mm"] for x in n) > 35 and all(69 < x["at_mm"][0] < 79 for x in n if x["length_mm"] > 5)


def test_wrong_scale_or_direction_is_said(tmp_path):
    r, _ = _over(tmp_path, C.hub_sheet(), C.hub(), {"front": {**C.VIEWS["front"], "scale": 5.04}})
    assert not r["checks"]["scale_holds"]["pass"]
    mirrored = {"front": {**C.VIEWS["front"], "direction": [0, 0, 1], "anchor": [[90, 0, 0], [300, 760]]}}
    r, _ = _over(tmp_path, C.hub_sheet(), C.hub(), mirrored)
    assert not r["checks"]["part_is_as_drawn"]["pass"]


@pytest.mark.parametrize("views, word", [({}, "at least one"), ({"a": {"box": [0, 0, 100, 100]}}, "missing"), ({"a": {**C.VIEWS["front"], "up": [0, 0, 1]}}, "parallel"),
                                         ({"a": {**C.VIEWS["front"], "anchor": [[0, 0, 0], [5000, 5000]]}}, "inside the box"), ({"a": {**C.VIEWS["front"], "cut": [0, 0, 99]}}, "nothing"),
                                         ({"a": {k: v for k, v in C.VIEWS["front"].items() if k != "scale"}}, "scale")])
def test_bad_overlay_jobs_are_refused(tmp_path, views, word):
    with pytest.raises(BadJob, match=word):
        _over(tmp_path, C.hub_sheet(dims=False), C.hub(), views)


def _dim(part, **q):
    return S.dimension(S.Part(part), {"id": "x", "type": "dimension", **q}, PC._dir)


def test_tolerance_is_half_the_last_digit_and_never_loose():
    t = lambda v, **k: S.printed({"id": "x", "value": v, **k})[1]
    assert (t("35.51"), t("8.3"), t("40"), t("120.3", kind="angle"), t("30", kind="angle"), t("40", tol_mm=0.2)) == (0.005, 0.05, 0.05, 0.05, 0.1, 0.2)


def test_sharp_corners_of_rounded_faces():
    """a wall x = 0 and a cylinder R10 about (6, 0): they meet at y = 8, though the corner is rounded off"""
    p = C.box(-20, -20, 0, 0, 20, 5) + C.cyl(6, 0, 0, 5, 10)
    ok, _, got, _ = _dim(p, value="8.0", along="y", of=[{"meet": [[0, 12, 2], [6, 10, 2]]}, {"axis": [6, 0, 2]}])
    assert ok and got["worst"] == pytest.approx(8, abs=1e-6)


def test_dimension_features():
    b = C.block()
    assert _dim(b, value="12.4", of=[{"plane": [0, 20, 6]}, {"axis": [12.4, 15, 6]}])[0]
    assert _dim(b, value="16.9", of=[{"side": [12.4, 15, 6], "to": "x"}, {"plane": [0, 20, 6]}], along="x")[2]["missing"]             # the bore's wall is 4.5 away: not taken
    assert _dim(b, value="16.9", of=[{"side": [16.9, 15, 6], "to": "x"}, {"plane": [0, 20, 6]}], along="x")[0]
    ok, _, got, _ = _dim(b, value="12.3", of=[{"plane": [0, 20, 6]}, {"axis": [12.4, 15, 6]}])
    assert not ok and got["off_by"] == pytest.approx(0.1)
    with pytest.raises(BadJob, match="one of"):
        _dim(b, value="1", of=[{"edge": [0, 0, 0]}, {"axis": [1, 1, 1]}])
    with pytest.raises(BadJob, match="features? in a list"):
        _dim(b, value="1", of=[{"axis": [1, 1, 1]}])


def test_a_bore_used_only_as_a_place_is_still_unstated():
    r = PC.check(C.block(), [{"type": "dimension", "id": "x", "value": "12.4", "of": [{"plane": [0, 20, 6]}, {"axis": [12.4, 15, 6]}]}])
    assert r["checks"]["x"]["pass"] and not r["checks"]["unstated_features"]["pass"]


def test_nearly_straight_arc_does_not_crash():
    """an 11 px piece of a circle of radius 3157 px: inverting the fit's matrix gave a negative variance (seen on a pale sheet as 'math domain error')"""
    for r, m, t0 in ((3156.818258696661, 11, 2.351096851644586), (605.8940524414118, 11, 3.9155625260772284), (3731.984826655728, 56, 3.139345709958423)):
        t = t0 + np.arange(m) / r
        c = np.array([60 - r * math.cos(t0), 60 - r * math.sin(t0)])
        p = np.round(c + r * np.c_[np.cos(t), np.sin(t)])
        ink = np.zeros((130, 130))
        ink[p[:, 1].astype(int), p[:, 0].astype(int)] = 1
        T.pool_arcs([("arc", (c, r), p)], ink, [p])


def _read(tmp_path, sheet, **job):
    d = [dict(x, id=f"d{i}") for i, x in enumerate(sheet.dims)]
    return read_sheet({"image": sheet.save(), "dimensions": d, **job}, str(tmp_path), NO)


def test_two_scales_in_one_box_become_two_views(tmp_path):
    r = _read(tmp_path, C.close_views())
    k = sorted(v["scale"]["px_per_unit"] for v in r["metrics"]["views"].values() if v.get("split"))
    assert k == pytest.approx([5, 8], rel=5e-3)


def test_piece_between_two_readings_is_not_a_third(tmp_path):
    """82 from edge to edge, and on the same line a 26 whose second arrow stands outside it: the arrows 26 and 82 look like a dimension of 56"""
    s = C.nested()
    s.d.rectangle([(528 - 2) * 4, 430 * 4, (550) * 4, 450 * 4], fill=255)             # the inward arrow of the 26 taken off, and one from the other side put on
    s.d.rectangle([(505) * 4, 430 * 4, (530) * 4, 450 * 4], fill=255)
    s.line((500, 440), (560, 440)), s.line((530, 434), (530, 496)), s.tip((530, 440), (-1, 0))
    c = _read(tmp_path, s)["checks"]["spans_read"]
    assert c["pass"] and ["d0", "d1"] in c["between_two_readings"].values(), c


def test_same_size_printed_twice(tmp_path):
    s = C.close_views()                                   # the height 70.0 stands in both views, at two scales
    s.dims[5]["value"] = "70.1"
    r = _read(tmp_path, s)
    assert any("70.1" in n["why"] for n in r["not_checked"] if n["check"] == "last digits") and r["checks"]["sums_close"]["pass"]
    assert not _read(tmp_path, s, sums=[{"equal": ["d2", "d5"]}])["checks"]["sums_close"]["pass"]
    with pytest.raises(BadJob, match="sums"):
        _read(tmp_path, s, sums=[{"total": "d4", "parts": ["nobody"]}])
