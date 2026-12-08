"""finite-element runs against closed-form beam theory on cases with known answers"""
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
