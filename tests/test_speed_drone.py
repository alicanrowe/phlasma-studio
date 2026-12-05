import json
import os

import numpy as np

from experiments.speed_drone import flight as F
from experiments.speed_drone import geometry as G
from experiments.speed_drone import prop as PR

REQ = json.load(open(os.path.join(os.path.dirname(__file__), "..", "experiments", "speed_drone", "requirements.json")))
P = dict(L=533, rmax=30, S=14, cap=2200, kv=726, mc=1, Dp_in=5.5, pd=2.18, beta=32, o=0.7, esc_a=80.0)


def test_prop_static_and_zero_thrust():
    ct, cp = PR.coeffs(0.0, 0.4, 1.0)
    assert 0.09 < ct < 0.18 and 0.04 < cp < 0.09
    js = np.linspace(0, 3, 200)
    cts = np.array([PR.coeffs(j, 0.4, 1.0)[0] for j in js])
    j0 = js[np.argmax(cts < 0)]
    assert 0.7 < j0 < 1.1          # zero thrust near the geometric pitch


def test_tip_mach_costs_thrust():
    lo = PR.coeffs(0.5, 0.5, 1.5)[0]
    hi = PR.coeffs(0.5, 1.0, 1.5)[0]
    assert hi < lo


def test_flight_judge_sane():
    r = F.evaluate(P)
    assert r["ok"] and 300 < r["vtop_kmh"] < 700
    assert r["hover"]["TW"] > 2
    m = F.checks(r, REQ)
    assert all(v > 0 for v in m.values())


def test_more_drag_is_slower():
    est = G.estimate(P)
    a = F.evaluate(P, est)["vtop_kmh"]
    b = F.evaluate(P, est, dict(ksc=1.5))["vtop_kmh"]
    assert b < a
