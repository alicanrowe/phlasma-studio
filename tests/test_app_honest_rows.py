"""What the checks count and how they say it: a plate's own weight, a key's groove, the force a spring was asked for, buckling, and two kinds of limit beside each other."""
import types

import pytest

from phlasma.app import make_view, words, working, wrong


def test_a_spring_is_made_to_push_what_was_asked():
    from phlasma.cad import spring
    for F, y, d, C in ((40, 15, 1.5, 11.7), (12, 8, 1.0, 9), (300, 25, 4.0, 7)):
        s = spring.design(F, y, d, C, 76850.0, 0.15, aim=True)
        assert abs(s["k"] * y / F - 1) < 0.004 and (s["Na"] * 4) % 1 == 0 and s["C"] == pytest.approx(s["D"] / d)


def test_buckling_has_a_plain_name_and_no_stand_in_figure():
    N = types.SimpleNamespace(spec={"loads": [{"case": "main"}]}, strong=lambda: [], keys=[], holds=[])
    near, far = (make_view.told({"name": "buckling (main)", "value": v, "limit": 2.0, "ok": True, "unit": "x"}, N) for v in (3.1, 1e6))
    assert near["name"] == far["name"] == "Doesn\u2019t buckle" and not near["yes_no"] and far["yes_no"] and "20 times" in far["say"]
    assert wrong.wrong("Doesn\u2019t buckle") == "It buckles"


def test_new_materials_have_names_and_looks():
    from phlasma.app.view import MATERIAL
    from phlasma.request.matdb import MATERIALS
    assert not set(MATERIALS) - set(MATERIAL)
    assert make_view.material("6082_T6") == "6082-T6 aluminium"


def test_a_rule_of_thumb_with_less_to_spare_is_owned_up_to():
    row = lambda id, v, **k: {"id": id, "name": id, "status": "pass", "value": v, "limit": 1, "op": ">=", "unit": "x", "short": f"{v}\u00d7", "yes_no": False, "inputs": [], **k}
    assert ", rules of thumb aside:" in words.closest([row("a", 1.24), row("b", 1.06, rule=True)])["text"]
    assert "rules of thumb" not in words.closest([row("a", 1.24), row("b", 1.5, rule=True)])["text"]


def test_rows_of_old_and_new_runs_both_read():
    old = working.say("Shaft holds the twist", "tau = 16 T / (pi d^3) = 19.6 MPa on the full 25 mm section; the keyway's depth and stress concentration are not in this number", "", "")["method"]
    new = working.say("Shaft holds the twist", "tau = 16 T / (pi d^3) = 19.6 MPa on the full 25 mm section, against 0.577 Sy x 0.75: a quarter off for the key seat", "", "")["method"]
    assert "older run" in old and "a quarter is taken off" in new
    assert "6,600 N" in working.say("Bearings last long enough", "the bearing is rated for 6600 N and carries 400 N, p 3", "", "")["method"].replace("6600", "6,600")
