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
