"""TERN sizing rules that need no geometry: the cruise speed stays clear of the stall"""
import math
import pathlib
import sys

import pytest

pytest.importorskip("build123d")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "examples" / "mech"))
import tern  # noqa: E402

BASE = "Design an original quad tilt-duct VTOL survey aircraft that carries a 2 kg camera ball, under 20 kg, cruises faster than {v} m/s, and folds its legs for flight."


def _stall_at_full_mass(p):
    return math.sqrt(2 * p["mtow"] / p["wing_area_m2"] * tern.G / (1.225 * 1.25))


def test_a_slow_cruise_request_is_flown_faster():
    p = tern.size(tern.read_sentence(BASE.format(v=22)))
    assert p["cruise_ms"] > 22.0
    assert p["cruise_ms"] >= tern.CRUISE_OVER_STALL * _stall_at_full_mass(p)


def test_a_fast_cruise_request_is_kept():
    p = tern.size(tern.read_sentence(BASE.format(v=27)))
    assert p["cruise_ms"] == 27.0
