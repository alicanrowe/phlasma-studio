"""Edge callouts, one level below tests/breakit/cases_round5.py: what the two reports say, not only whether they pass. Sheets and parts are made here."""
import json
import math

import pytest

pytest.importorskip("skimage")
from phlasma.cad import edge_notes as N, edge_rounds as R, part_check as PC
from phlasma.cad.read_sheet import read_sheet
from phlasma.core.jobs import BadJob
from tests.breakit import cases_round5 as C

NO = lambda *a, **k: None
E = C.E


def _put(part, edges, notes=(), readings=None, **job):
    """the part-side check alone, with callouts taken down by the sheet-side one; no leader arrows to account for"""
    callouts, open_, wrong = N.stated({"edges": edges, "general_notes": list(notes)}, {"leaders": {}}, [])
    return R.against_edges(part, {"edges": callouts, "edges_open": open_ + wrong, "readings": readings or {}}, PC.measure(part), (), job.get("places"), job.get("exempt"))


def _read(tmp_path, sheet, **job):
    d = [dict(x, id=f"d{i}") for i, x in enumerate(sheet.dims)]
    r = read_sheet({"image": sheet.save(), "dimensions": d, **job}, str(tmp_path), NO)
    return r, json.load(open(tmp_path / "found.json")), [n["why"] for n in r["not_checked"] if n["check"] == "edge callouts"]


def test_sheet_is_not_checked_until_notes_and_arrows_are_accounted_for(tmp_path):
    s = C.sheet(leaders=[((80, 50), "R3")])
    _, f, why = _read(tmp_path, s)
    assert f["edges"] is None and "general_notes" in why[0]
    _, f, why = _read(tmp_path, s, edges=[])
    assert "title block" in why[0] and "leader arrows" in why[0] and len(f["edges_open"]) == 2
    h = list(f["leaders"])[0]
    r, f, why = _read(tmp_path, s, edges=[], general_notes=[], ignore={h: "section arrow"})
    assert not why and r["checks"]["edge_callouts_agree"]["pass"]
    r, f, why = _read(tmp_path, s, edges=[E("c", "3", "R3", count=1, leader=h)], general_notes=[])
    assert not why and f["edges"]["c"]["count"] == 1


def test_a_note_on_edges_needs_an_entry():
    got = N.stated({"edges": [], "general_notes": ["ALL RADII 5 UNLESS NOTED", "MATERIAL: STEEL", {"text": "EDGES PER ISO 13715", "no_edge": "no size on this sheet"}]}, {"leaders": {}}, [])[1]
    assert len(got) == 1 and "ALL RADII 5" in got[0]


def test_a_radius_among_the_dimensions_needs_its_extent():
    row = {"id": "d4", "kind": "radius", "value": 1.0}
    assert "d4" in N.stated({"edges": [], "general_notes": []}, {"leaders": {}}, [row])[1][0]
    assert not N.stated({"edges": [E("a", "1.00", "R1.00", count=1, at=[5, 5])], "general_notes": []}, {"leaders": {}}, [row])[1]


@pytest.mark.parametrize("text, value, extent, says", [
    ("4X R3", "3", {"count": 2}, "4 places"), ("R4.00 (6X)", "4", {"count": 1}, "6 places"), ("R5 TYP", "5", {"count": 1}, "TYP"), ("R0,5 (ALL EXTERIOR FILLETS)", "0.5", {"count": 3}, "scope"),
    ("UNMARKED EDGES R1", "1", {"count": 3}, "scope"), ("ALL INSIDE CORNERS R3", "3", {"scope": "outside"}, "inside"), ("R3", "5", {"count": 1}, "number")])
def test_an_extent_that_contradicts_its_own_text(text, value, extent, says):
    wrong = N.stated({"edges": [E("a", value, text, at=[1, 1], **extent)], "general_notes": []}, {"leaders": {}}, [])[2]
    assert len(wrong) == 1 and says in wrong[0]


@pytest.mark.parametrize("text, extent", [("8X 1.5 x 45° TYP.", {"count": 8}), ("2X 1x45°", {"count": 2}), ("1x45°", {"count": 1}), ("R0,5 (All Exterior fillets)", {"scope": "outside"}), ("R5 ALL AROUND", {"count": 1}),
                                          ("R5 TYP (All interior fillets inside pocket)", {"scope": "inside"}), ("ALL BEADS FORMED, CIRCULAR WITH DEPTH 2 RADIUS 2", {"count": 9})])
def test_texts_that_agree(text, extent):
    v = "1.5" if "1.5" in text else "0.5" if "0,5" in text else "1" if "1x" in text else "2" if "BEADS" in text else "5"
    e = {**E("a", v, text, at=[1, 1], **extent), "kind": "chamfer" if "45" in text else "round"}
    assert N.stated({"edges": [e], "general_notes": []}, {"leaders": {}}, [])[2] == []


def test_the_sharp_edge_is_named_with_place_length_and_side():
    q = _put(C.block(skip=C.low), [C.ALL1])
    x = q["sharp"][0]
    assert not q["pass"] and len(q["sharp"]) == 1 and x["side"] == "outside" and abs(x["turns_deg"] - 90) < .2
    assert x["at"][1:] == [0.0, 0.0] and 77 < x["length_mm"] < 82


def test_an_exemption_shows_in_the_verdict_and_must_catch_something():
    why = {"at": [40, 0, 0], "why": "drawn as a single line in the front view"}
    q = _put(C.block(skip=C.low), [C.ALL1], exempt=[why])
    assert q["pass"] and 77 < q["exempted"][0]["length_mm"] < 82 and "single line" in q["not_checked"]
    q = _put(C.block(), [C.ALL1], exempt=[why])
    assert not q["pass"] and "catches no" in q["open"][0]


def test_a_rounding_of_another_size_is_named():
    q = _put(C.tray(2.4), [E("i", "3", "ALL INSIDE CORNERS R3", scope="inside", at=[1, 1])])
    assert not q["pass"] and "R2.400 inside" in str(q["open"]) and "R2.400 inside" in str(q["rounds_no_callout_covers"])


def test_rounds_nobody_called_out_are_told_without_failing():
    q = _put(C.corners(), [])
    assert q["pass"] and "R3.000 outside, 4 places" in q["rounds_no_callout_covers"][0]


def test_places_that_run_into_each_other_have_to_be_named():
    e = [E("c", "3", "4X R3", count=4, at=[1, 1])]
    p = C.tray()                                                       # corners and floor, all R3, are one run
    q = _put(p, e)
    assert not q["pass"] and "edge_places" in q["open"][0]
    P = [[x, y, 9] for x in (10, 70) for y in (10, 40)]
    assert _put(p, e, places={"c": {"at": P}})["pass"]
    assert not _put(p, e, places={"c": {"at": P[:3] + [[10, 10, 9.5]]}})["pass"]
    assert not _put(p, e, places={"c": {"at": P[:3] + [[0, 0, 9]]}})["pass"]


def test_the_same_places_called_out_twice_are_not_added():
    a, b = E("a", "3", "4X R3", count=4, at=[1, 1]), E("b", "3", "R3", count=1, at=[2, 2])
    assert not _put(C.corners(), [a, b])["pass"] and _put(C.corners(), [a, {**b, "same_as": "a"}])["pass"]
    with pytest.raises(BadJob):
        _put(C.corners(), [{**a, "same_as": "b"}, b])


def test_a_scope_limited_by_its_text_needs_boxes_and_says_what_they_leave_out():
    e = [E("i", "3", "R3 (ALL INSIDE FILLETS IN THE POCKET)", scope="inside", only="in the pocket", at=[1, 1])]
    p = C.tray() + C.box(5, 2, 11, 9, 48, 15)                          # a rib outside the pocket, its foot sharp
    assert "within" in _put(p, e)["open"][0]
    q = _put(p, e, places={"i": {"within": [[10, 10, 3], [70, 40, 12]]}})
    assert q["pass"] and "lie outside the boxes" in q["not_checked"]
    with pytest.raises(BadJob):
        _put(p, [C.ALL1], places={"all": {"within": [[10, 10, 3], [70, 40, 12]]}})


def test_a_radius_that_belongs_to_a_drawn_line():
    """a wall of R20 with a round of 1 on its rim: the plan view shows, and may state, R19"""
    bd = C.bd
    p = C.box(0, 0, 0, 80, 50, 12)
    p = bd.fillet([e for e in p.edges() if C.on(e, X=0, Y=0)], 20)
    p = bd.fillet([e for e in p.edges() if C.on(e, Z=12)], 1)
    q = _put(p, [E("c", "19", "R19", count=1, at=[1, 1])])
    assert q["pass"] and "edge lines" in q["not_checked"]


def test_blunt_edges_are_edges():
    """60 degree turns; the sheet of the held-out case states 80 over corners, which the rounds cut to 79.7, so its right part misses a length. Here only the callout is judged"""
    assert _put(C.hexagon(), [C.ALL1])["pass"]
    q = _put(C.hexagon(True), [C.ALL1])
    assert len(q["sharp"]) == 6 and all(abs(x["turns_deg"] - 60) < .2 for x in q["sharp"])


def test_chamfer_legs_on_a_corner_that_is_not_square():
    """a 60 degree turn cut by equal legs of 1: legs measured along the faces, by the law of sines"""
    bd = C.bd
    p = bd.extrude(bd.RegularPolygon(40, 6), 12)
    p = bd.chamfer([e for e in p.edges() if abs(e.length - 12) < 1e-6], 1.0)
    S = R.Skin(p)
    assert len(S.chamfers(1.0, 45, .05)) == 6 and not S.chamfers(1.1, 45, .05)
    assert math.isclose(min(x["turn"] for x in S.sharp), 30, abs_tol=.1)


def test_a_found_json_from_before_is_refused(tmp_path):
    f = tmp_path / "found.json"
    json.dump({"readings": {"d0": {"read": 80.0, "kind": "length", "view": "V1"}}, "spans_not_read": {}}, open(f, "w"))
    c = PC.check(C.box(0, 0, 0, 80, 50, 12), [C.rows()[0]], sheet=str(f))["checks"]["edge_callouts_placed"]
    assert not c["pass"] and "read_sheet again" in c["open"][0]
