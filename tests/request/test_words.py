"""The request's own words against the part: what neither reading took up must still be refused or said"""
import json

import pytest

from phlasma.request import matdb, words as W


def kinds(t):
    return [(w["kind"], w["words"]) for w in W.asks(t)]


@pytest.mark.parametrize("text,kind", [
    ("Black anodised.", "finish"), ("Powder coated red", "finish"), ("Ra 0.8 on the bore", "finish"), ("4140 hardened to 40 HRC", "heat treatment"), ("Bore H7", "fit"), ("press fit for the pin", "fit"), ("Flat within 0.05", "tolerance"),
    ("bore +/- 0.05", "tolerance"), ("Square to within a tenth of a mm", "tolerance"), ("M6 left hand thread", "thread"), ("Qty 10", "quantity"), ("Two off.", "quantity"), ("one left and one right", "left and right"), ("engrave A1 on top", "marking"),
    ("food safe", "use"), ("used outdoors in salt water", "use"), ("gets to 120 C in use", "use"), ("it sees a million cycles", "use"), ("weld it on afterwards", "other work"), ("no visible tool marks", "other work"), ("white PLA please", "colour"), ("standoff, PETG, orange.", "colour"), ("other post needs the opposite hand", "left and right"), ("stay under 60 euro", "other work"),
    ("31.5 +0.02/0", "tolerance"), ("plus 0.05 minus nothing", "tolerance"), ("grind it to h6.", "fit"), ("stamp a G on top", "marking"), ("minus 25 here in winter", "use"), ("it must go in by hand but not rattle", "fit")])
def test_each_kind_of_wish_is_heard(text, kind):
    assert kind in [k for k, _ in kinds(text)], kinds(text)


@pytest.mark.parametrize("text", ["60 x 40 x 5 plate with four 6.6 holes on 45 x 25", "fits a painted wall, no need to paint it", "galvanised sheet, 2 mm thick", "M6 clearance holes, 20 in from each end", "two holes 30 apart", "bracket with two legs, 8 mm pin"])
def test_a_plain_shape_has_no_wishes(text):
    assert kinds(text) == []


def test_how_many():
    assert [W.quantity(t) for t in ("Qty 10.", "Two off.", "a dozen please", "I need a pair.", "x6", "one left and one right", "60 x 40 plate")] == [10, 2, 12, 2, 6, 2, None]


@pytest.mark.parametrize("text,key,wrong", [
    ("7075-T73 plate", "7075_T6", True), ("7075-T651 plate", "7075_T6", False), ("7075 plate", "7075_T6", False), ("6061-O sheet", "6061_T6", True), ("annealed aluminium", "6061_T6", True), ("CZ121 brass", "brass_C360", True), ("C360 brass", "brass_C360", False),
    ("glass filled nylon", "nylon_PA6", True), ("nylon", "nylon_PA6", False), ("316L flange", "316_annealed", True), ("316L flange", "316L_annealed", False), ("stainless 303 knob", "304_annealed", True), ("stainless, 303 mm long", "304_annealed", False), ("carbon fibre petg", "PETG", True)])
def test_the_record_is_the_material_the_words_name(text, key, wrong):
    assert bool(W.material(text, key)) is wrong


def test_low_carbon_stainless_is_weaker_and_acetal_is_the_copolymer():
    assert matdb.MATERIALS["316L_annealed"]["sy"] == 170 < matdb.MATERIALS["316_annealed"]["sy"]
    assert matdb.resolve("316L") == "316L_annealed" and matdb.resolve("acetal") == "POM_C" and matdb.resolve("delrin") == "delrin"
    assert set(matdb.family("black acetal")) == {"POM_C", "delrin"}


@pytest.mark.parametrize("text,have,wrong", [
    ("M6x0.75 thread in the end", ["M6"], True), ("M6x0.75 thread in the end", ["M6x0.75"], False), ("M6x1 tapped", ["M6"], False), ("M5 x 20 screws", ["M5"], False), ("tapped M8 fine", ["M8"], True), ("tapped 1/4-28", ["1/4-20"], True), ("tapped 1/4-20", ["1/4-20"], False),
    ("clearance for an M10x1.5 bolt", [], False)])
def test_thread_pitch(text, have, wrong):
    assert bool(W.threads(text, have)) is wrong


def test_an_insert_is_no_tapped_hole():
    t = "M5 heat-set inserts in the corners"
    assert W.threads(t, ["M5"], [{"quote": t, "thread": "M5"}])
    assert not W.threads(t, [], [{"quote": t, "d": 6.4}])


def test_clearance_classes():
    got = lambda s, d: W.clearances([s], [(d, 2)])[0]["class"]
    assert [got("M6", d) for d in (6.4, 6.5, 6.6, 7.0)] == ["fine", "between fine and medium", "medium", "coarse"]
    assert [got("1/4 in", d) for d in (6.8, 7.2, 7.8)] == ["close", "normal", "loose"]
    assert got("#10", .225 * 25.4) == "normal"
    r = W.clearances(["3/8"], [(10.3, 2)])[0]
    assert r["room_mm"] == 0.775 and "no inch table" in r["say"]
    assert W.clearances(["M6"], [(12.0, 1)]) == []


def test_what_became_of_each_wish():
    a = {w["words"]: w["state"] for w in W.account("H7 bore, black anodised, food safe. Loose fit on the M6 screws", {"material": "6061_T6"}, held=["H7"], rooms=W.clearances(["M6"], [(6.6, 4)]))}
    assert a == {"H7": "met", "black anodised": "drawing", "food safe": "open", "Loose fit": "drawing"}
    assert W.account("galvanised bracket", {"material": "galvanised_CS"})[0]["state"] == "met" if W.asks("galvanised bracket") else True


def test_units_and_unread():
    assert W.units("60 x 40 x 5 plate") and not W.units("60 x 40 x 5 mm plate") and not W.units('3" x 2" plate') and not W.units("plate for M6 screws, 60 x 40")
    assert W.unread("Shelf bracket, 60 wide. My kids hang on it.", ["Shelf bracket, 60 wide"]) == ["My kids hang on it"]


PART = {"schema": "phlasma.request/1", "name": "plate", "material": "6061_T6", "process": "cnc", "dims": {"L": {"value": 60, "quote": "60 x 40 x 8"}, "W": {"value": 40, "quote": "60 x 40 x 8"}, "T": {"value": 8, "quote": "60 x 40 x 8"}, "p": {"value": 40, "quote": "40 apart"}},
        "solid": [{"id": "plate", "type": "box", "min": [0, 0, 0], "size": ["L", "W", "T"], "quote": "60 x 40 x 8"}, {"id": "h1", "type": "hole_at", "at": ["L/2 - p/2", "W/2", "T"], "axis": "-z", "d": 6.6, "through": True, "quote": "two M6 clearance holes 40 apart", "why": "ISO 273 medium"},
                  {"id": "h2", "type": "hole_at", "at": ["L/2 + p/2", "W/2", "T"], "axis": "-z", "d": 6.6, "through": True, "quote": "two M6 clearance holes 40 apart", "why": "ISO 273 medium"}], "interfaces": [], "loads": [], "assumed": []}
FACTS = {"schema": "phlasma.facts/1", "facts": [{"fact": "size", "quote": "60 x 40 x 8", "mm": 60}, {"fact": "size", "quote": "60 x 40 x 8", "mm": 40}, {"fact": "thickness", "quote": "60 x 40 x 8", "mm": 8}, {"fact": "holes", "quote": "two M6 clearance holes", "count": 2, "screw": "M6", "through": True}]}
TEXT = "6061 plate 60 x 40 x 8 mm with two M6 clearance holes 40 apart. Black anodised, qty 4, food safe."


def test_a_finished_part_says_what_was_asked(tmp_path):
    from phlasma.request import llm_spec as L
    from phlasma.request.run import make
    r = L.accept(json.dumps(PART), TEXT, json.dumps(FACTS))
    assert not r["refused"], r["refused"]
    make(r["job"], str(tmp_path), lambda *a, **k: None, isolate=False)
    d = json.loads((tmp_path / "make.json").read_text())
    assert d["status"] == "verified", d["reason"]
    assert d["quantity"] == 4 and {w["words"]: w["state"] for w in d["asked"]} == {"Black anodised": "drawing", "qty 4": "drawing", "food safe": "open"}
    assert [(c["screw"], c["count"], c["class"]) for c in d["clearances"]] == [("M6", 2, "medium")]
    assert any("food safe" in w for w in d["warnings"])
    assert {x["name"] for x in d["rows"] if "own words" in x["name"]} == {"the request's own words: material"}          # 6061 is named, a pitch is not: no row for what was not there to check
    sheet = next(tmp_path.glob("*.drawing.svg")).read_text()
    assert "4 pieces" in sheet and "nodised" in sheet and "medium" in sheet
    assert "not done" in (tmp_path / "report.md").read_text()


def test_a_size_that_nothing_uses_is_sent_back():
    from phlasma.request import llm_spec as L
    s = json.loads(json.dumps(PART).replace("L/2 - p/2", "10").replace("L/2 + p/2", "50"))
    assert "dims.p" in L.accept(json.dumps(s), TEXT, json.dumps(FACTS))["refused"]
    s = json.loads(json.dumps(PART))
    assert "another temper" in L.accept(json.dumps(s), TEXT.replace("6061", "6061-T4"), json.dumps(FACTS))["refused"]


def test_an_insert_named_beside_its_hole():
    hole = {"quote": "4 mm hole 8 deep in each end", "d": 4, "type": "hole_at"}
    assert not W.threads("Standoff 22 long. 4 mm hole 8 deep in each end, for those M3 brass inserts you melt in.", [], [hole])
    assert W.threads("Standoff 22 long with a 4 mm hole 8 deep in each end. M3 brass inserts in the side.", [], [hole])


def _plate(points, d=7):
    from build123d import Box, Cylinder, Pos
    s = Box(300, 150, 10)
    for x, y in points:
        s -= Pos(x, y, 0) * Cylinder(d / 2, 20)
    return s


def _ok(solid, *fs):
    from phlasma.request import facts as F
    from phlasma.request.factcheck import fact_rows
    r = fact_rows(solid, {"schema": F.SCHEMA, "facts": [dict(f) for f in fs]})
    return bool(r) and all(x["ok"] for x in r)


def test_two_equal_rows_hold_the_count_together():
    fs = [{"fact": "holes", "count": 6, "d_mm": 7, "quote": "six holes, three along the top and three along the bottom"}, {"fact": "spacing", "mm": 100, "pattern": "row", "d_mm": 7, "quote": "100 apart"}]
    two = [(x, y) for x in (-100, 0, 100) for y in (-50, 50)]
    assert _ok(_plate(two), *fs)
    assert not _ok(_plate(two[:5] + [(90, 50)]), *fs)
    assert not _ok(_plate(two), {**fs[0], "quote": "six holes in a row"}, fs[1])


def test_four_round_a_middle_one():
    fs = [{"fact": "holes", "count": 5, "d_mm": 7, "quote": "five holes, one dead centre and four around it"}, {"fact": "spacing", "dx": 80, "dy": 40, "pattern": "rect", "d_mm": 7, "quote": "on 80 x 40 centres"}]
    four = [(x, y) for x in (-40, 40) for y in (-20, 20)]
    assert _ok(_plate([*four, (0, 0)]), *fs) and not _ok(_plate([*four, (10, 0)]), *fs)


def test_what_a_reader_only_notes_is_still_said():
    """a wish no rule knows, which the reader put in its notes, is listed as used by nothing"""
    from phlasma.request import llm_spec as L
    t = TEXT + " My uncle wants it to look old."
    r = L.accept(json.dumps({**PART, "notes": [{"quote": "My uncle wants it to look old", "why": "looks"}]}), t, json.dumps({**FACTS, "notes": ["My uncle wants it to look old"]}))
    assert not r["refused"], r["refused"]
    assert ["My uncle wants it to look old"] == next(a["value"] for a in r["assumed"] if a["key"] == "context.unread")


def test_a_bore_nobody_sized_is_asked_for():
    from phlasma.request import llm_spec as L
    t = "6061 plate 60 x 40 x 8 mm with two M6 clearance holes 40 apart and a bore for the shaft in the middle"
    s = json.loads(json.dumps(PART))
    s["dims"]["b"] = {"value": 20, "why": "not given, an ordinary size"}
    s["solid"].append({"id": "bore", "type": "hole_at", "at": ["L/2", "W/2", "T"], "axis": "-z", "d": "b", "through": True, "quote": "a bore for the shaft in the middle"})
    r = L.accept(json.dumps(s), t, json.dumps(FACTS))
    assert "how big is the hole" in r["refused"] and r["missing"]
    s["dims"]["b"] = {"value": 12, "quote": "a 12 mm bore"}
    s["solid"][-1]["quote"] = "a 12 mm bore for the shaft"
    assert not L.accept(json.dumps(s), t.replace("a bore", "a 12 mm bore"), json.dumps(FACTS))["refused"]


def test_two_numbers_behind_the_holes_can_be_read_two_ways():
    t = "Back plate with four M8 clearance holes, 90 high x 60 wide."
    size = {"facts": [{"fact": "size", "quote": "90 high x 60 wide", "mm": 90}]}
    assert "taken as the size of the part" in W.two_ways(t, size)
    assert "taken as the spacing" in W.two_ways(t, {"facts": [{"fact": "spacing", "quote": "90 high x 60 wide"}]})
    assert W.two_ways("Plate 90 x 60 with four M8 holes on 70 x 40", size) is None


def test_run_can_be_the_first_thing_imported():
    import subprocess
    import sys
    subprocess.run([sys.executable, "-c", "import phlasma.request.run"], check=True)


@pytest.mark.parametrize("text,grade,thread", [("An oak shelf bracket 8 inches deep that holds 40 kg, three screws", False, False), ("A steel wall bracket that holds 400 N, 150 mm deep", False, False), ("A bracket in 6061 with two M6 bolts", True, False),
                                               ("A 1/4 inch thick A36 steel plate 6 by 4 inches", True, False), ("A 6061 block with an M6x0.75 tapped hole", True, True), ("304 stainless bracket, 1/4-20 tapped", True, True), ("A screw jack plate for 1018 N", False, False)])
def test_what_the_words_do_not_name_is_not_a_check(text, grade, thread):
    assert W.names_grade(text) is grade and W.names_thread(text) is thread


@pytest.mark.parametrize("text, key, ok", [
    ("C464 naval brass puck", "brass_C360", False), ("C464 naval brass puck", "brass_c464_annealed", True), ("arms in nylon with 30% glass", "pa6_extruded", False), ("arms in nylon with 30% glass", "pa6_gf30", True),
    ("Cu-ETP half hard bar", "copper_c110_annealed", False), ("Cu-ETP half hard bar", "copper_c110_half_hard", True), ("7075-T73 lever", "7075_T6", False), ("7075-T73 lever", "al_7075_t73", True), ("2024-T3 sheet", "6061_T6", False),
    ("petg hook", "printed_petg_cf", False), ("oil filled cast nylon strip", "pa6g_cast", False), ("oil filled cast nylon strip", "pa6g_oil", True), ("a steel clamp for a 6061 tube", "A36", True), ("aluminium clamp, 5083 if you can", "6061_T6", False),
    ("stainless plate 410 x 430, M6 holes", "304_annealed", True), ("430 stainless plate", "304_annealed", False), ("steel rail 1040 mm long", "A36", True), ("D2 tool steel punch", "O1", False), ("held with A2 stainless bolts, steel plate", "A36", True)])
def test_the_less_common_materials_are_told_apart(text, key, ok):
    assert (W.material(text, key) == []) is ok


@pytest.mark.parametrize("name, key", [("Cu-ETP", "copper_c110_annealed"), ("tool steel", "O1"), ("S2 tool steel", "S2"), ("1075 spring steel", "1075"), ("Oil soaked sintered bronze, SAE 841", "bronze_sae841"), ("Glass filled ASA", "printed_asa_gf"), ("PA6 GF30", "pa6_gf30"),
                                       ("42CrMo4", "42CrMo4_QT"), ("half hard copper", "copper_c110_half_hard"), ("7075-T651", "al_7075_t651"), ("17-4 stainless", "17-4PH_H1150"), ("teak", "teak"), ("polycarbonate", "polycarbonate_sheet")])
def test_what_people_call_a_material_finds_its_record(name, key):
    from phlasma.request import matdb
    assert matdb.family(name)[0] == key


def test_no_name_stands_for_two_materials_and_every_record_says_its_state():
    from phlasma.request import matdb, matdb_more
    names = [n for r in matdb_more.RECORDS for n in r["names"]]
    assert len(names) == len(set(names))
    for r in matdb_more.RECORDS:
        assert r["source"] and r["condition"] and (r.get("grain_rows") or W.stands("x", r["key"])[-1].startswith(r["key"]))
    assert not {k for v in matdb.GROUPS.values() for k in v} - set(matdb.MATERIALS)


def test_abs_and_two_more_steels():
    from phlasma.request import matdb
    assert set(matdb.family("ABS")) == {"ABS", "abs_sheet"} and matdb.family("PLA") == ["PLA"]
    assert matdb.family("409 stainless") == ["409"] and matdb.family("steel 51CrV4") == ["51CrV4"]


def test_lettering_and_lags_need_no_second_try():
    from phlasma.request import llm_spec as L
    text = "a hook with her initials M.K. on the side"
    a = L._settled({"solid": [{}], "unsupported": ["her initials M.K. on the side"]}, text)
    assert a["unsupported"] == [] and a["notes"][0]["quote"] == "her initials M.K. on the side"
    assert L._settled({"solid": [{}], "unsupported": ["a ball bearing runner"]}, text)["unsupported"]
    assert L._settled({"solid": [{}], "unsupported": ["her name in gold"]}, text)["unsupported"]          # not the person's words
    lag = {"interfaces": [{"id": "w", "hole": "plain", "d_mm": "h", "wood_screw": "9.525 mm"}]}
    b = L._settled(lag, "four holes for 3/8 lags")
    assert "wood_screw" not in b["interfaces"][0] and b["assumed"][0]["key"] == "interfaces.w.wood_screw"
    assert L._settled(lag, "four holes for 3/8 screws") == lag
