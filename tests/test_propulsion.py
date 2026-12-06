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
