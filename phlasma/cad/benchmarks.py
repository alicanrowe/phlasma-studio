"""Known-answer problems for every solver the judge uses, run on each change (tests/test_judge.py). A solver that
disagrees with a textbook answer cannot be trusted to judge a design. Each case: expected, got, tolerance, source."""
import functools

import numpy as np
from shapely.geometry import Point, Polygon


def cantilever_stress():
    """Tip-loaded rectangular cantilever, no hole: bending stress 6FL/(t h^2) at the clamp (Euler-Bernoulli). The peak
    is read away from the clamp and load patch (P1 stress is an artefact there)."""
    from .judge import _solve_plate
    L, H, t, F = 100.0, 80.0, 6.35, 1500.0
    poly = Polygon([(0, 0), (L, 0), (L, H), (0, H)])
    r = _solve_plate(poly, t, "6061", [{"edge": "x_min"}], [{"at": [L, H / 2], "r": 3, "force": [0, -F]}], 2.0)
    exp = 6 * F * L / (t * H * H)
    return dict(name="cantilever bending stress", expected=exp, got=r["peak"], tol=0.05, source="Euler-Bernoulli 6FL/(t h^2)")


def cantilever_deflection():
    """Tip deflection with shear: F L^3/(3 E I) + 1.2 F L/(G A) (Timoshenko); P1 triangles are stiff, so the tolerance is 5 %."""
    from .judge import _solve_plate, MAT
    L, H, t, F = 200.0, 40.0, 5.0, 200.0
    m = MAT["6061"]; G = m["E"] / (2 * (1 + m["nu"]))
    poly = Polygon([(0, 0), (L, 0), (L, H), (0, H)])
    r = _solve_plate(poly, t, "6061", [{"edge": "x_min"}], [{"at": [L, H / 2], "r": 1.1, "force": [0, -F]}], 1.0)
    I = t * H ** 3 / 12
    exp = F * L ** 3 / (3 * m["E"] * I) + 1.2 * F * L / (G * t * H)
    return dict(name="cantilever tip deflection", expected=exp, got=r["umax"], tol=0.05, source="Timoshenko beam")


def move_torque():
    """Pure inertia, minimum-jerk move: peak torque = J * 5.7735 * theta / T^2."""
    from .judge import _profile
    J, th, T = 3e-4, np.radians(90), 0.2
    _, _, _, a = _profile(th, T, n=2000)
    return dict(name="minimum-jerk peak torque", expected=J * 5.7735 * th / T ** 2, got=J * float(np.abs(a).max()), tol=0.01,
                source="analytic: peak acceleration of 10s^3-15s^4+6s^5 is 5.7735 theta/T^2")


def monte_carlo_probability():
    """P(motor holds) when need ~ N(0.5, 0.1) fixed and holding 0.6: P(need < 0.6) = Phi(1) = 0.8413."""
    from .judge import Calibration, drive_judge
    import copy, tempfile, json, os
    c = Calibration()
    c = copy.deepcopy(c)
    c.d["params"]["drive.need_error"].update(mean=0.0, sd=0.2)
    c.d["params"]["drive.holding_tolerance"].update(mean=1.0, sd=1e-9)
    r = drive_judge({"name": "b", "holding_nm": 0.6, "rated_a": 1, "run_a": 1, "need_nm": 0.5}, c, n=200000)
    return dict(name="monte carlo probability", expected=0.8413, got=r["p_pass"], tol=0.01, source="normal CDF, one sigma")


def thermal_hold():
    """A motor rated 1 N.m held for t = tau ln2 may carry 1/sqrt(1 - 1/2) = 1.4142 N.m (first-order winding heating, copper loss ~ T^2);
    peak far above, tau fixed, need placed 1 % either side: the verdict must flip at the analytic torque."""
    from .judge import Calibration, drive_judge
    import copy
    c = copy.deepcopy(Calibration())
    c.d["params"]["drive.thermal_tau_s"].update(mean=100.0, sd=1e-9)
    c.d["params"]["drive.holding_tolerance"].update(mean=1.0, sd=1e-9)
    c.d["params"]["drive.need_error"].update(mean=0.0, sd=1e-9)
    t = 100.0 * np.log(2)
    lo = drive_judge({"name": "t", "holding_nm": 1.0, "rated_a": 1, "run_a": 1, "peak_nm": 5.0, "hold_s": t, "need_nm": 1.4142 * 0.99}, c, n=200)["p_pass"]
    hi = drive_judge({"name": "t", "holding_nm": 1.0, "rated_a": 1, "run_a": 1, "peak_nm": 5.0, "hold_s": t, "need_nm": 1.4142 * 1.01}, c, n=200)["p_pass"]
    return dict(name="thermal hold torque", expected=1.0, got=float(lo == 1.0 and hi == 0.0), tol=0.0, source="analytic: T_rated / sqrt(1 - exp(-t/tau)) at t = tau ln 2")


CASES = [cantilever_stress, cantilever_deflection, move_torque, monte_carlo_probability, thermal_hold]


def run():
    """every case, solved once per process: they take no input, so a second record in the same process gets the same answers"""
    return [dict(r) for r in _run()]


@functools.lru_cache(maxsize=1)
def _run():
    out = []
    for fn in CASES:
        r = fn()
        r["error"] = abs(r["got"] - r["expected"]) / abs(r["expected"])
        r["pass"] = bool(r["error"] <= r["tol"])
        out.append(r)
    return out
