"""beam-theory checks against hand values"""
import math

from phlasma.cad import structures as St


def test_solid_round_bar_matches_the_textbook():
    r = St.cantilever_tube(100.0, 200.0, 10.0, 10.0, 10.0, load_factor=1.0)     # wall = radius: solid bar
    assert abs(r["stress_mpa"] - 100 * 1.5 * 200 * 10 / (math.pi / 4 * 10 ** 4)) < 0.1
    assert abs(r["tip_deflection_mm"] - 100 * 200 ** 3 / (3 * 70000 * math.pi / 4 * 10 ** 4)) < 0.01


def test_thinner_wall_and_longer_arm_cost_margin():
    a = St.cantilever_tube(75.0, 272.0, 11.0, 15.0, 2.0)
    assert St.cantilever_tube(75.0, 272.0, 11.0, 15.0, 1.0)["margin"] < a["margin"] > St.cantilever_tube(75.0, 400.0, 11.0, 15.0, 2.0)["margin"]


def test_wing_root_cap_stress_and_relief():
    r = St.wing_root(20.0, 1000.0, 400.0, 0.12, 20.0, 1.0, relief_kg=0.0)
    m = 10 * 9.80665 * 3.8 * 1.5 * 0.42 * 1000
    assert abs(r["cap_stress_mpa"] - m / (47.0 * 20.0)) < 0.5
    assert St.wing_root(20.0, 1000.0, 400.0, 0.12, 20.0, 1.0, relief_kg=2.0)["margin"] > r["margin"]
