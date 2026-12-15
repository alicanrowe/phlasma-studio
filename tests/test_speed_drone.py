"""Sanity tests for the speed-quad judge (experiments/speed_drone): physical monotonicity, not a calibration."""
import os
import sys
import warnings

import numpy as np
import pytest

pytest.importorskip("build123d")
pytest.importorskip("scipy")
warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "experiments", "speed_drone"))
import airframe as AF  # noqa: E402
import judge as J  # noqa: E402
from prop import Prop, coeffs  # noqa: E402


def test_prop_curves_are_physical():
    p = Prop(6.0, 4.0)
    Jv = np.linspace(0.1, 0.9, 9)
    ct, cp, _ = coeffs(p, np.full_like(Jv, 15000.0), Jv * 250.0 * 2 * p.R)
    assert np.all(np.diff(ct) < 0)                                   # thrust coefficient falls with advance ratio
    zero = Jv[np.argmax(ct < 0)]
    assert 0.55 < zero < 0.9                                         # zero-thrust advance ratio near pitch/diameter
    eta = np.where(ct > 0, Jv * ct / cp, 0.0)
    assert 0.55 < eta.max() < 0.85                                   # small-prop peak efficiency band
    assert ct[0] > 0.08 and cp[0] > 0.03


def _top(d, **mult):
    dd, parts = AF.build(d)
    br = AF.read_brep(dd, parts)
    m = {**J.nominal(), **mult}
    return J.top_speed(dd, br, m)["v_top"]


def test_more_voltage_is_faster_and_tip_mach_cap_binds():
    base = dict(AF.DEFAULT, pitch_in=11.0, cant=52.0, cap_Ah=2.4)
    v8 = _top(dict(base, S=8))
    v12 = _top(dict(base, S=12))
    assert v12 > v8 * 1.05
    old = J.M_ADV
    try:
        J.M_ADV = 0.8
        slow = _top(dict(base, S=12))
    finally:
        J.M_ADV = old
    assert slow < v12 * 0.95                                         # lowering the allowed tip Mach lowers top speed


def test_more_drag_is_slower():
    d = dict(AF.DEFAULT, pitch_in=11.0, cant=52.0, cap_Ah=2.4)
    assert _top(d, cda_mult=1.6) < _top(d, cda_mult=1.0)


def test_assembly_has_joints_and_every_mate_holds():
    pytest.importorskip("rtree")
    pytest.importorskip("manifold3d")
    import json
    import package
    d = json.load(open(os.path.join(os.path.dirname(__file__), "..", "experiments", "speed_drone", "swift_r1", "final.json")))["design"]
    m = package.mech_for(d)
    kinds = [j.kind for j in m.joints.values()]
    assert kinds.count("continuous") == 4 and "revolute" in kinds and len(kinds) == 14
    assert m.check_mates()["pass"]
    bad = [r for r in m.interference() if r[2] > 1.0 and frozenset(r[:2]) not in m.allowed]
    assert not bad
