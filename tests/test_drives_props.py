"""Seeded T2 properties; simulation only, nothing built."""
import math
import random

import pytest

from phlasma.cad import drives, vendor

CASES = 256

# Rises in the vendor's own speed-torque charts (StepperOnline, "Values read
# from the factory chart"; checked 15 Dec 2026 against the JSON on each product
# page: the values in vendor.py match it exactly, so these are the vendor's
# curve and not a transcription error). Mid-band resonance and measurement
# scatter, not physics of the motor model. Any other rise must fail the test.
DOCUMENTED_RISES = {
    "17HS19-2004S1": [(300, 400)],
    "23HS30-2804S": [(450, 500), (500, 550)],
    "17HS15-1684S-PG5": [(18, 42)],
    "17HS24-2104S": [(200, 300)],                       # read 1 Jan 2027, also from the JSON on the product page
    "17HS24-2104S/half-step chart": [(75, 150)],        # read off the chart picture
}


@pytest.mark.parametrize("motor", sorted(vendor.PULLOUT))
def test_pullout_nonincreasing(motor):
    rng = random.Random(2026121401)
    chart = vendor.PULLOUT[motor]
    points = chart["points_rpm_ncm"]
    # Include every adjacent chart interval, then random pairs across the chart.
    pairs = [(a[0], b[0]) for a, b in zip(points, points[1:])]
    pairs += [tuple(sorted(rng.uniform(points[0][0], points[-1][0])
                           for _ in range(2))) for _ in range(CASES)]
    rises = [(a[0], b[0]) for a, b in zip(points, points[1:]) if b[1] > a[1]]
    assert rises == DOCUMENTED_RISES.get(motor, []), (motor, rises)
    failures = []
    for low, high in pairs:
        if any(low < r_hi and high > r_lo for r_lo, r_hi in rises):
            continue  # interval touches a documented rise of the vendor chart
        a = vendor.pullout_nm(motor, low, chart["rated_a"])
        b = vendor.pullout_nm(motor, high, chart["rated_a"])
        if b > a and not math.isclose(a, b, rel_tol=1e-12):
            failures.append((low, high, a, b))
    assert not failures, (motor, chart["source"], failures)


@pytest.mark.parametrize("kind", ["direct", "worm", "screw", "belt"])
def test_margin_scales_inversely_with_load(monkeypatch, kind):
    rng = random.Random(2026121402)
    motor = "17HS19-2004S1"
    transmission = {
        "direct": {"kind": "direct"},
        "worm": {"kind": "worm", "ratio": 4, "efficiency": {"a": 0.6, "b": 0.8}},
        "screw": {"kind": "screw", "lead_mm": 4, "pitch_dia_mm": 8, "mu": [0.08, 0.15]},
        "belt": {"kind": "belt", "travel_per_rev_mm": 40},
    }[kind]
    # Isolate the transmission: no additive rotor inertia, rolling or extra force.
    spec = {"joint": "j", "profile": {"accel": 1}, "motor": {
        "name": motor, "current_a": vendor.PULLOUT[motor]["rated_a"]},
        "transmission": transmission, "rotor_inertia_gcm2": 0}
    for case in range(CASES):
        load = rng.uniform(0.1, 10)
        factor = rng.uniform(1.1, 5)
        speed = rng.uniform(0.1, 10)

        def evaluate(force):
            rows = [{"t": i, "value": i * speed, "tau": force,
                     "inertial": force} for i in range(3)]
            monkeypatch.setattr(drives.MT, "drive_effort",
                                lambda *a, **kw: {"rows": rows, "peak_tau": force})
            return drives.check_drive(None, spec)

        base, scaled = evaluate(load), evaluate(load * factor)
        context = (kind, case, load, factor, speed, base, scaled)
        assert base["within_chart"] and scaled["within_chart"], context
        assert base["margins"].keys() == scaled["margins"].keys(), context
        for key, margin in base["margins"].items():
            # Each reported margin is rounded independently to two decimals.
            assert abs(scaled["margins"][key] * factor - margin) <= (
                0.005 * (1 + factor) + 1e-10), context
            assert scaled["margins"][key] <= margin, context
            # Required torque is rounded to four decimals.
            assert abs(scaled["required_nm_max"][key] -
                       base["required_nm_max"][key] * factor) <= (
                0.00005 * (1 + factor) + 1e-10), context


@pytest.mark.parametrize("motor", sorted(vendor.PULLOUT))
def test_chart_torque_units_round_trip(motor):
    rng = random.Random(2026121403)
    chart = vendor.PULLOUT[motor]
    for case in range(CASES):
        (r0, t0), (r1, t1) = rng.choice(list(zip(
            chart["points_rpm_ncm"], chart["points_rpm_ncm"][1:])))
        fraction = rng.random()
        rpm = r0 + fraction * (r1 - r0)
        expected_ncm = t0 + fraction * (t1 - t0)
        actual_nm = vendor.pullout_nm(motor, rpm, chart["rated_a"])
        assert actual_nm * 100 == pytest.approx(expected_ncm, rel=1e-12), (
            motor, case, rpm, chart["source"])


@pytest.mark.parametrize("kind", ["direct", "worm", "screw", "belt"])
def test_speed_units_round_trip(monkeypatch, kind):
    rng = random.Random(2026121404)
    motor = "17HS19-2004S1"
    for case in range(CASES):
        rpm = rng.uniform(10, 1000)
        ratio = rng.uniform(2, 20)
        travel = rng.uniform(2, 40)
        if kind == "direct":
            speed, tr = rpm * 360 / 60, {"kind": kind}
        elif kind == "worm":
            speed, tr = rpm * 360 / (60 * ratio), {
                "kind": kind, "ratio": ratio, "efficiency": {"a": 0.8}}
        elif kind == "screw":
            speed, tr = rpm * travel / 60, {
                "kind": kind, "lead_mm": travel, "pitch_dia_mm": 40, "mu": [0.1]}
        else:
            speed, tr = rpm * travel / 60, {
                "kind": kind, "travel_per_rev_mm": travel}
        rows = [{"t": i, "value": i * speed, "tau": 1, "inertial": 1}
                for i in range(3)]
        monkeypatch.setattr(drives.MT, "drive_effort",
                            lambda *a, **kw: {"rows": rows, "peak_tau": 1})
        spec = {"joint": "j", "profile": {"accel": 1}, "motor": {
            "name": motor, "current_a": vendor.PULLOUT[motor]["rated_a"]},
            "transmission": tr, "rotor_inertia_gcm2": 0}
        result = drives.check_drive(None, spec)
        # Public report rounds RPM to one decimal.
        assert result["motor_rpm_max"] == pytest.approx(rpm, abs=0.05), (
            kind, case, rpm, speed, tr, result)
