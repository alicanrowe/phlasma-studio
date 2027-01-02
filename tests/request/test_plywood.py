"""A plywood bracket is sawn from a sheet that is sold, or from two or three glued together: what it starts from, and its list of work"""
import json

import pytest

from phlasma.request import timber

pytest.importorskip("build123d")


def spec(**kw):
    from phlasma.app import parse
    r = parse.parse(kw.pop("text", "A birch plywood shelf bracket 200 mm deep that holds 15 kg"))
    assert not r["refused"], r["refused"]
    return r["job"]["spec"]


def test_the_sheets_are_the_mills_and_glued_ones_are_whole_sheets():
    """Riga Ply data sheet 10/2025, standard thicknesses 4, 6.5, 9, 12, 15, 18, 21, 24, 27, 30, 35, 40, 45, 50 mm"""
    assert set(timber.PLY) <= {4, 6.5, 9, 12, 15, 18, 21, 24, 27, 30, 35, 40, 45, 50}
    assert all(t == s * n and s in timber.PLY and n <= 3 for t, (s, n) in timber.GLUED.items())
    assert timber.sheets(36) == (18.0, 2) and timber.sheets(18) == (18.0, 1) and timber.sheets(33) is None


def test_a_bracket_is_as_wide_as_a_sheet_that_is_sold():
    s = spec()
    assert s["size_mm"]["y"]["eq"] in timber.GLUED and not s.get("grain") and s["interfaces"][0]["wood_screw"]
    from phlasma.request import synth
    got = synth.candidates(s)
    ids = [c["id"] for c in (got[0] if isinstance(got, tuple) else got)]
    assert "angle_plain" in ids and not [i for i in ids if i in ("angle_rib", "angle_gussets")]


def test_a_stated_thickness_is_the_sheets():
    s = spec(text="A birch plywood shelf bracket 200 mm deep, 18 mm thick, that holds 5 kg")
    assert s["size_mm"]["y"]["eq"] == 18


def test_oak_to_plywood_and_to_metal_lets_go_of_the_board():
    s = spec(text="An oak shelf bracket 200 mm deep that holds 15 kg")
    assert s["grain"] and s["size_mm"]["y"]["eq"] in timber.HARD
    s["material"] = "birch_ply"
    timber.settle(s)
    assert not s.get("grain") and s["size_mm"]["y"]["eq"] in timber.GLUED
    s["material"] = "6061_T6"
    timber.settle(s)
    assert "y" not in s["size_mm"] and not s["interfaces"][0].get("wood_screw")


@pytest.mark.parametrize("wood, t", [("plywood", 21), ("oak", 20.6)])
def test_a_wooden_hook_is_sawn_in_one_thickness(wood, t):
    from phlasma.request import synth
    s = spec(text=f"A {wood} wall hook that holds 5 kg")
    assert s["size_mm"]["y"]["eq"] == t
    got = synth.candidates(s)
    c = next(c for c in (got[0] if isinstance(got, tuple) else got) if c["id"] == "peg_hook")
    assert "w_arm" not in json.dumps(c.get("free", {})) and "e_plate_y" not in json.dumps(c.get("free", {}))


def test_a_metal_hook_keeps_its_own_width():
    assert "y" not in spec(text="An aluminium wall hook that holds 5 kg")["size_mm"]
