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
    assert i["wood_screw"] == "#10" and i["d_mm"] == 4.83 and not i.get("screw")
    assert i["dy"] > 100 and "follow the height" in why(s)["interfaces.mount.dy"]
    c, = angle.make(s)
    assert c["id"] == "angle_plain" and c["free"]["t_fixed"][0] > 2 * c["free"]["t_load"][0]          # the back bends across the grain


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
    assert now("three screws")["dy"] < now("use #12 screws")["dy"] and now("use #12 screws")["d_mm"] == timber.SCREWS["#12"]
    i = now("make it from aluminium")
    assert i["screw"] == "M5" and i["wood_screw"] is None


def test_cures_try_our_own_guesses_first_and_less_load_last():
    s = run.defaults(spec_of(OAK))
    row = {"name": "strength (main)", "value": 2.0, "limit": 3.0, "margin": 0.66, "op": ">=", "ok": False, "unit": "x", "method": "beside the washer"}

    class T:
        seen = {"a": {"rows": [row], "mass_g": 1.0, "params": {}}}
        asked = 1.12
        need = staticmethod(lambda name: 1.12)
    moves, _ = run._moves(s, [T()])
    names = [m[0] for m in moves]
    assert names[0] == "interfaces.0.dy" and names[-1] == "loads.0.force_n" and {"interfaces.0.count", "interfaces.0.wood_screw", "size_mm.y"} <= set(names)
    for name, was, tos, change in moves:          # each leaves a request that can be drawn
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
    assert len(cut) == i["count"] and all(f["cbore"]["d"] >= timber.HEAD * i["d_mm"] for f in cut)
    from phlasma.cad.design import _num
    deep = _num(cut[0]["cbore"]["depth"], {"t_fixed": 92.0})
    assert 92.0 - deep <= left and timber.screw_length(i["wood_screw"], 92.0 - deep) is not None
    assert not timber.settle({**copy.deepcopy(thick), "loads": [{"on": "load", "force_n": [0, 0, -20]}]})["interfaces"][0]["counterbored"]          # a lighter load, a thinner back


def test_the_rough_board_is_one_size_in_whole_millimetres_or_sixteenths():
    s = spec_of(OAK)
    a = timber.rough(s, [254.0, 38.1, 200.0])
    assert a["t"] == 38.1 and a["sawn"] == 45 and a["rough"] == (279, 212)
    b = timber.rough({**s, "grid": "in"}, [254.0, 38.1, 200.0])
    assert b["sawn"] == pytest.approx(44.45) and all(abs(v / 1.5875 - round(v / 1.5875)) < 1e-6 for v in b["rough"])
    assert timber.rough({**s, "material": "white_pine"}, [254.0, 38.1, 200.0])["sawn"] is None          # pine is sold planed
