"""Finite-element solver against closed-form beam theory. Skipped where gmsh, scikit-fem or build123d are not installed."""
import pytest

pytest.importorskip("gmsh")
pytest.importorskip("skfem")
pytest.importorskip("build123d")

from phlasma.cad import fea, fea_members, structures as St      # noqa: E402


def test_tube_cantilever_matches_beam_theory():
    # a printed-aluminium fork prong: 22 x 30 mm ellipse, 1 mm wall, 200 mm arm, 100 N across its height
    hand = St.cantilever_tube(100.0, 200.0, 11.0, 15.0, 1.0, load_factor=1.0)
    r = fea.solve(fea.hollow_ellipse_beam(200.0, 11.0, 15.0, 1.0), "aluminium_printed", end_force=(0.0, 0.0, -100.0 * St.ULTIMATE), h_max=3.0, section_h=30.0)
    assert r["peak_vm_mpa"] == pytest.approx(hand["stress_mpa"], rel=0.08)
    assert r["max_deflection_mm"] / St.ULTIMATE == pytest.approx(hand["tip_deflection_mm"], rel=0.08)


def test_member_wrapper_returns_numbers_for_the_record():
    r = fea_members.tube_member(100.0, 150.0, 11.0, 15.0, 1.0, load_factor=1.0, label="test prong")
    for k in ("peak_vm_mpa", "allow_mpa", "margin", "tip_deflection_mm", "hand_calc_margin", "mesh"):
        assert k in r
    assert r["margin"] == pytest.approx(r["hand_calc_margin"], rel=0.12)


def test_thinner_wall_is_weaker():
    a = fea_members.tube_member(100.0, 150.0, 11.0, 15.0, 1.0, load_factor=1.0)
    b = fea_members.tube_member(100.0, 150.0, 11.0, 15.0, 1.5, load_factor=1.0)
    assert b["margin"] > a["margin"]
