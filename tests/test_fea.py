"""finite-element runs against closed-form beam theory on cases with known answers"""
import math
from phlasma.cad import fea, structures as St

SECS = [dict(y=66, chord=630, thick=0.115), dict(y=160, chord=480, thick=0.15), dict(y=580, chord=340, thick=0.125), dict(y=995, chord=170, thick=0.1)]


def test_tube_deflection_and_stress_match_beam_theory():
    r = fea.tube_cantilever(75.0, 272.0, 11.0, 15.0, 2.0)
    b = St.cantilever_tube(75.0, 272.0, 11.0, 15.0, 2.0, load_factor=1.0)
    assert abs(r["tip_deflection_mm"] - b["tip_deflection_mm"]) / b["tip_deflection_mm"] < 0.1
    assert 0.8 < r["stress_mpa"] / b["stress_mpa"] < 1.1 and r["converged"]


def test_moment_at_the_end_raises_stress_and_thinner_wall_costs_margin():
    a = fea.tube_cantilever(75.0, 150.0, 20.0, 14.0, 2.0)
    assert fea.tube_cantilever(75.0, 150.0, 20.0, 14.0, 2.0, moment_nmm=75.0 * 150.0)["stress_mpa"] > a["stress_mpa"]
    assert fea.tube_cantilever(75.0, 150.0, 20.0, 14.0, 1.0)["margin"] < a["margin"]


def test_wing_spar_cap_stress_near_beam_theory_and_relief_helps():
    r = fea.wing_spar(SECS, 1000.0, 20.0, 0.0, 560.0, 25.0, 1.2)
    assert 0.7 < r["fea_over_beam"] < 1.15 and r["converged"]
    assert fea.wing_spar(SECS, 1000.0, 20.0, 3.0, 560.0, 25.0, 1.2)["cap_stress_mpa"] < r["cap_stress_mpa"]


# ---- published benchmark cases with closed-form answers (not the module checking itself) ----
import numpy as np
from skfem import MeshHex

MAT = fea.MATERIALS["aluminium_printed"]


def _bar(b, h, L, nx, ny, nz, traction):
    m = MeshHex.init_tensor(np.linspace(0, b, nx + 1), np.linspace(0, h, ny + 1), np.linspace(0, L, nz + 1))
    basis, U, s = fea.solve(m, [MAT], np.zeros(m.t.shape[1], int), lambda x: x[2] < 1e-9, [(lambda x: x[2] > L - 1e-9, traction)])
    return m, basis, U, s


def test_uniaxial_tension_is_exact():
    """patch test: a bar in tension has stress P/A everywhere and extension PL/EA (Timoshenko and Goodier, Theory of Elasticity)"""
    b = h = 10.0
    L, P = 100.0, 1000.0
    m, basis, U, s = _bar(b, h, L, 2, 2, 6, lambda x: np.array([0 * x[0], 0 * x[0], P / (b * h) + 0 * x[0]]))
    assert abs(s[2, 2].mean() - P / (b * h)) / (P / (b * h)) < 0.02
    assert abs(U[2].max() - P * L / (MAT["E"] * b * h)) / (P * L / (MAT["E"] * b * h)) < 0.02


def test_end_loaded_cantilever_matches_timoshenko_beam():
    """tip deflection of a 10 x 20 x 200 mm bar: Euler-Bernoulli F L^3 / 3EI plus the shear term F L / (k G A), with Cowper's (1966)
    shear coefficient k = 10(1+nu)/(12+11nu); bending stress at each element against F (L - z) y / I at its own centroid"""
    b, h, L, F = 10.0, 20.0, 200.0, 100.0
    m, basis, U, s = _bar(b, h, L, 4, 8, 40, lambda x: np.array([0 * x[0], -F / (b * h) + 0 * x[0], 0 * x[0]]))
    E, nu = MAT["E"], MAT["nu"]
    I, G, k = b * h ** 3 / 12, E / (2 * (1 + nu)), 10 * (1 + nu) / (12 + 11 * nu)
    exact = F * L ** 3 / (3 * E * I) + F * L / (k * G * b * h)
    tip = basis.get_dofs(lambda x: x[2] > L - 1e-9).all()
    assert abs(np.abs(U[1, tip]).max() - exact) / exact < 0.01
    xc = m.p[:, m.t].mean(axis=1)
    band = (xc[2] > 0.3 * L) & (xc[2] < 0.7 * L) & (np.abs(xc[1] - h / 2) > 0.2 * h)
    ratio = s[2, 2][band] / (F * (L - xc[2][band]) * (xc[1][band] - h / 2) / I)
    assert np.all(np.abs(np.abs(ratio) - 1) < 0.04)


def test_thin_circular_tube_deflection_matches_closed_form():
    """the hollow-section mesher on a circular tube (R 20, wall 1.5): deflection F L^3 / 3EI with I = pi (R^4 - r^4) / 4"""
    R, w, L, F = 20.0, 1.5, 300.0, 50.0
    r = fea.tube_cantilever(F, L, R, R, w)
    I = math.pi / 4 * (R ** 4 - (R - w) ** 4)
    exact = F * L ** 3 / (3 * MAT["E"] * I) * (1 + 0.0)
    assert abs(r["tip_deflection_mm"] - exact) / exact < 0.05


def test_pinned_results_for_the_vehicles_wing_spar():
    """regression pin: a fixed spar case must keep giving the same numbers (moves only when the method changes, and then on purpose)"""
    r = fea.wing_spar(SECS, 1000.0, 20.0, 2.0, 560.0, 25.0, 1.2)
    assert abs(r["cap_stress_mpa"] - 65.0) < 4.0 and abs(r["tip_deflection_mm"] - 3.0) < 0.4
