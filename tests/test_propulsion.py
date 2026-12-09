"""ducted-fan momentum theory: known limits and scaling"""
import math

from phlasma.cad import propulsion as P


def test_open_rotor_limit_matches_the_textbook():
    T, A = 100.0, 0.2
    assert abs(P.hover_power_w(T, A, sigma=0.5, fm=1.0, eta=1.0) - T ** 1.5 / math.sqrt(2 * P.RHO * A)) < 1e-9


def test_thrust_and_power_are_inverses_and_scale_as_two_thirds():
    A = P.disc_area_m2(105, 30)
    t = P.static_thrust_n(6000, A)
    assert abs(P.hover_power_w(t, A) - 6000) < 1e-6
    assert abs(P.static_thrust_n(12000, A) / t - 2 ** (2 / 3)) < 1e-9


def test_an_undersized_motor_fails_the_check():
    ok, r = P.fan_check(10.0, 6000, 105, 30, 110, 19.3, 4, 4.0)
    bad, r2 = P.fan_check(10.0, 2500, 105, 30, 110, 19.3, 4, 4.0)
    assert ok and not bad and r["nominal"]["thrust_kgf"] > r["conservative"]["thrust_kgf"]


def test_pack_is_sized_backwards_from_the_hover_time():
    kg = P.battery_for_hover(6.0, 11.3, 4, 101, 30)
    ok, r = P.fan_check(5.6, 5000, 101, 30, 101, 11.3 + kg, 4, kg)
    assert 6.0 <= r["conservative"]["hover_minutes"] < 6.6, (kg, r)
    assert P.battery_for_hover(600.0, 11.3, 4, 101, 30) is None


def test_cruise_drag_build_up_is_sane_and_induced_drag_falls_with_speed():
    wing = [(1.45, 0.3, 0.13)]
    a = P.cruise(18.6, 22.0, 0.714, 2.0, wing, [(0.9, 1.4, 0.2)])
    b = P.cruise(18.6, 30.0, 0.714, 2.0, wing, [(0.9, 1.4, 0.2)])
    assert 0.01 < a["cd0"] < 0.05 and 8 < a["lift_to_drag"] < 25, a
    assert b["cd_induced"] < a["cd_induced"] and abs(a["cl"] - 18.6 * P.G / (0.5 * P.RHO * 22 ** 2 * 0.714)) < 1e-3


def test_mission_energy_adds_up():
    r = P.mission(4.0, 6000.0, 20.0, 600.0, 4.0)
    assert r["need_wh"] == 600 and r["usable_wh"] == 640 and r["cruise_minutes_available"] == 24.0


def test_the_model_never_asks_for_less_power_than_published_fans_need():
    r = P.published_fans()
    assert r["conservative_power_over_published_min"] > r["nominal_power_over_published_min"] > 1.0, r
    for row in r["fans"]:        # momentum theory reproduces the efficiency the data sheet states, within 3 points
        assert abs(row["implied_overall_efficiency"] - row["stated_overall_efficiency"]) < 0.03, row


def test_a_pack_is_whole_cells_and_holds_the_energy():
    r = P.pack_from_cells(630.0)
    assert r["cells"] == r["series"] * r["parallel"] and r["energy_wh"] >= 630.0
    assert r["cells"] == 40 and r["series"] == 10                      # 39 cells would do; the nearest whole pack is 10 in a string, 4 strings
    assert abs(r["mass_kg"] - 40 * 0.070 / 0.88) < 0.01
    assert P.pack_from_cells(r["energy_wh"] + 1.0)["cells"] > r["cells"]
    assert r["wh_per_kg"] > 200.0                                      # the 200 Wh/kg the energy checks count on is on the safe side of this cell

