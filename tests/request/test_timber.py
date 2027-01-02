"""What a maker in solid wood takes for granted: the grain along the arm, one board on its side, wood screws as far apart as the back allows, and what is offered when they fail."""
import copy

import pytest

from phlasma.app import make_spec
from phlasma.request import matdb, run, timber
from phlasma.request.parse import parse
from phlasma.request.synth import angle

OAK = "An oak shelf bracket 10 inches deep that holds 20 kg, 1 1/2 inches thick, two #10 wood screws into the wall"


def spec_of(text):
    r = parse(text)
    assert not r["refused"], r["refused"]
    return r["job"]["spec"]


def why(s):
    return {a["key"]: a["why"] for a in s["assumed"]}


def test_a_stated_thickness_is_the_board_and_the_screws_are_wood_screws():
    s = spec_of(OAK)
    i = s["interfaces"][0]
    assert s["grain"] == "x" and s["size_mm"]["y"]["eq"] == pytest.approx(38.1) and not s["stated_dims"]
    assert i["wood_screw"] == "#10" and i["d_mm"] == 5.159 and not i.get("screw")
    assert i["dy"] > 100 and "follow the height" in why(s)["interfaces.mount.dy"]
    c, = angle.make(s)
    assert c["id"] == "angle_corner" and any(f.get("id") == "corner" for f in c["design"]["features"])          # the back bends across the grain, so the corner is filled


@pytest.mark.parametrize("word,key", [("red oak", "red_oak"), ("ash", "ash"), ("walnut", "walnut"), ("hard maple", "hard_maple"), ("cherry", "cherry"), ("beech", "beech"), ("southern yellow pine", "yellow_pine"), ("pine", "white_pine")])
def test_the_usual_woods_are_known(word, key):
    s = spec_of(f"{word} shelf bracket 200 mm deep that holds 8 kg")
    assert s["material"] == key and matdb.MATERIALS[key]["sy"] == matdb.MATERIALS[key]["grain"]["tension_across"] and key in timber.SWELL
    assert s["interfaces"][0]["wood_screw"] and s["size_mm"]["y"]["eq"] in timber.board_list(s)


def test_the_grain_can_be_said_and_changed():
    assert spec_of("walnut shelf bracket 200 mm deep that holds 15 kg, run the grain up the back")["grain"] == "z"
    s = spec_of(OAK)
    job = {"text": OAK, "spec": s}
    a = make_spec.edit("run the grain up the back", job)
    assert a["set"] == {"grain": "z"} and not a["unread"] and make_spec.resolve(a["job"])["spec"]["grain"] == "z"
    assert make_spec.edit("run the grain along the arm", a["job"])["set"] == {"grain": "x"}


def test_grain_is_not_taken_silently_in_a_metal_part():
    r = parse("aluminium bracket 100 mm deep that holds 20 kg, grain along the arm")
    assert "grain" in str(r["refused"]) + str(r["job"])


def test_an_edit_lets_the_rest_follow_and_metal_takes_machine_screws():
    job = {"text": OAK, "spec": spec_of(OAK)}
    now = lambda t: make_spec.resolve(make_spec.edit(t, job)["job"])["spec"]["interfaces"][0]
    assert now("three screws")["dy"] < now("use #12 screws")["dy"] and now("use #12 screws")["d_mm"] == timber.HOLES["#12"]
    i = now("make it from aluminium")
    assert i["screw"] == "M5" and i["wood_screw"] is None


def test_cures_try_our_own_guesses_first_and_less_load_last():
    s = run.defaults(spec_of(OAK))
    row = {"name": "strength (main)", "value": 2.0, "limit": 3.0, "margin": 0.66, "op": ">=", "ok": False, "unit": "x", "method": "beside the washer"}

    class T:
        seen = {"a": {"rows": [row], "mass_g": 1.0, "params": {}}}
        asked, corner, floors = 1.12, 1.12, {}
    moves, _ = run._moves(s, [T()])
    names = [m[0] for m in moves]
    first = names.index("material")
    assert set(names[:first]) == {"interfaces.0.dy", "grain"} and names[-1] == "loads.0.force_n" and {"interfaces.0.count", "interfaces.0.wood_screw", "size_mm.y"} <= set(names[first:])
    asked = {n for n, m in zip(names, moves) if m[-1] is run.ASKED}          # what was asked for waits until nothing of our own helps
    assert asked == {"interfaces.0.count", "interfaces.0.wood_screw", "size_mm.y", "loads.0.force_n"}
    for name, was, tos, change, *_ in moves:          # each leaves a request that can be drawn
        s2 = copy.deepcopy(s)
        change(s2, tos[0])
        assert s2 != s and (name.startswith("loads") or angle.make(s2))


def test_an_assumed_board_reads_as_sixteenths_in_an_inch_request():
    from phlasma.app import parse
    job = parse.parse("An ash bracket 9 inches deep that holds 50 lb")["job"]
    assert job["spec"]["size_mm"]["y"]["eq"] == pytest.approx(21 * 1.5875, abs=1e-6)          # 1 5/16 in, table 6-4


def test_wood_screws_come_in_lengths_that_are_sold_and_a_thick_back_sinks_their_heads():
    assert timber.screw_length("#10", 25.4) == 63.5 and timber.screw_length("5 mm", 30) == 70 and timber.screw_length("#14", 90) is None
    thin, thick = spec_of("An oak shelf bracket 5 inches deep that holds 10 lb"), spec_of("An oak shelf bracket 10 inches deep that holds 90 lb")
    assert not thin["interfaces"][0].get("counterbored")
    i = thick["interfaces"][0]
    assert i["counterbored"] and "longest screw" in why(thick)["interfaces.mount.counterbored"]
    c = angle.make(thick)[0]
    cut = [f for f in c["design"]["features"] if f.get("cbore")]
    left = timber.under_head(i["wood_screw"])
    assert len(cut) == i["count"] and all(f["cbore"]["d"] >= timber.HEAD * timber.SCREWS[i["wood_screw"]] for f in cut)
    from phlasma.cad.design import _num
    deep = _num(cut[0]["cbore"]["depth"], {"t_fixed": 22.0, "corner": 70.0, "t_load": 22.0, "r": 3.0, "e_fixed": 0.0})
    assert 92.0 - deep <= left and timber.screw_length(i["wood_screw"], 92.0 - deep) is not None
    low = _num(cut[0]["cbore"]["depth"], {"t_fixed": 19.0, "corner": 41.0, "t_load": 19.0, "r": 3.0, "e_fixed": 0.0})
    assert low > 60.0 - left + 1          # a short slope: as deep as the screw asks would leave the head standing on it, so the seat goes below its thin side
    assert not timber.settle({**copy.deepcopy(thick), "loads": [{"on": "load", "force_n": [0, 0, -20]}]})["interfaces"][0]["counterbored"]          # a lighter load, a thinner back


def test_the_rough_board_is_one_size_in_whole_millimetres_or_sixteenths():
    s = spec_of(OAK)
    a = timber.rough(s, [254.0, 38.1, 200.0])
    assert a["t"] == 38.1 and a["sawn"] == 45 and a["rough"] == (279, 212)
    b = timber.rough({**s, "grid": "in"}, [254.0, 38.1, 200.0])
    assert b["sawn"] == pytest.approx(44.45) and all(abs(v / 1.5875 - round(v / 1.5875)) < 1e-6 for v in b["rough"])
    assert timber.rough({**s, "material": "white_pine"}, [254.0, 38.1, 200.0])["sawn"] is None          # pine is sold planed


STUD = "An oak shelf bracket 10 inches deep that holds 40 lb, three #10 wood screws into a stud"


def test_screws_into_a_stud_are_held_to_the_timber_code():
    s = spec_of(STUD)
    assert timber.behind(s) == ("stud", "a stud") and timber.behind(spec_of(OAK)) == (None, "")
    n, deep = timber.holds("#10", 63.5, 20.0, 12.7)          # NDS 2015 eq. 12.2-2: 2850 x 0.42^2 x 0.190 = 95.5 lb an inch, 0.9 of it for a load that stays
    assert deep == pytest.approx(30.8) and n == pytest.approx(0.9 * 2850 * 0.42 ** 2 * 4.83 / 25.4 * 4.44822 * 30.8 / 25.4)
    i = s["interfaces"][0]
    got = timber.stud_screw(s, i, 25.4, 300.0)
    assert got["length"] in timber.LENGTHS["#10"] and got["holds_n"] >= 300.0
    assert timber.stud_screw(spec_of(OAK), i, 25.4, 300.0) is None          # nothing says what is behind: no claim about it
    lag = timber.holds("1/4", 76.2, 20.0, 12.7)
    assert lag[1] == pytest.approx(43.5 - 3.97) and lag[0] > 0


def test_a_bracket_of_one_board_is_one_outline_with_drilled_holes():
    from phlasma.cad import blank
    from phlasma.request import files
    s = spec_of(STUD)
    c = angle.make(s)[0]
    got = blank.of(files.build(c, {}))
    assert got and got["axis"] == "y" and len(got["holes"]) == 3


def test_a_shelf_keeps_its_depth_and_a_tougher_wood_or_sheet_comes_before_it():
    s = run.defaults(spec_of(STUD))
    row = {"name": "strength (main)", "value": 1.0, "limit": 3.0, "margin": 0.33, "op": ">=", "ok": False, "unit": "x", "method": ""}

    class T:
        seen = {"a": {"rows": [row], "mass_g": 1.0, "params": {}}}
        asked, corner, floors = 1.12, 1.12, {}
    moves, _ = run._moves(s, [T()])
    woods = [m[2] for m in moves if m[0] == "material" and not isinstance(m[-1], tuple)]
    assert woods == [["birch_ply"]] and moves[-1][0] == "loads.0.force_n"          # it is white oak already
    walnut = run._moves({**s, "material": "walnut"}, [T()])[0]
    assert [m[2] for m in walnut if m[0] == "material" and not isinstance(m[-1], tuple)] == [["white_oak"], ["birch_ply"]]
    assert all(v >= 0.75 * m[1] for m in moves if m[0] == "size_mm.x" for v in m[2])


@pytest.mark.parametrize("text, deep, behind", [
    (STUD, 254.0, "stud"), ("A walnut shelf bracket 8 inches deep that holds 30 lb of books, screwed into studs", 203.2, "stud"),
    ("Oak bracket for a shelf on top, 250 mm deep, 15 kg, two 5 mm wood screws into a wooden post", 250.0, "post"),
    ("A steel shelf bracket 10 inches deep that holds 40 lb, two screws into drywall anchors", 254.0, "plugs")])
def test_the_load_of_a_shelf_bracket_sits_at_its_full_depth(text, deep, behind):
    s = spec_of(text)
    on = next(i for i in s["interfaces"] if i["id"] == s["loads"][0]["on"])
    assert on["at"][0] == pytest.approx(deep) and timber.behind(s)[0] in (behind, "timber") and sum(i["kind"] in ("bolt_pattern", "bore") for i in s["interfaces"]) == 1


def test_screws_up_into_the_shelf_are_a_row_of_their_own():
    s = spec_of(STUD + ", two screws up into the shelf")
    wall, shelf = [i for i in s["interfaces"] if i["kind"] == "bolt_pattern"]
    assert wall["role"] == "fixed" and shelf["role"] == "mate" and shelf["count"] == 2 and angle.make(s)
    from phlasma.app import make_spec
    assert make_spec.rows_of(s) == {wall["id"]: "Wall screws", shelf["id"]: "Shelf screws"}
