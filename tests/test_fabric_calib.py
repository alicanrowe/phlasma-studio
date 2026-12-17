"""Judge for phlasma.garment.fabric_calib (deterministic, CPU, simulation only, nothing built).

Sources of the reference numbers:
* ASTM D1388-18 "Standard Test Method for Stiffness of Fabrics", option A: tip chord at 41.5 deg -> bending
  length c = overhang / 2 (https://store.astm.org/d1388-18.html).
* Peirce F.T. 1930, "The handle of cloth as a measurable quantity", J. Textile Inst. 21, T377-T416:
  c = O (cos(theta/2) / (8 tan theta))^(1/3) (closed-form approximation of the same elastica).
"""
import json
import math
import os

import numpy as np
import pytest

from phlasma.garment import fabric_calib as fc

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_elastica_matches_astm_41_5_deg_within_1pct():
    # ASTM D1388 option A: c / O = 0.5 at a 41.5 deg chord
    r = fc.bending_length_ratio(41.5)
    assert abs(r / 0.5 - 1) < 0.01
    # and the forward problem: L = 2c (lambda = 8) gives a 41.5 deg chord
    assert abs(fc.elastica(8.0)["chord_angle_deg"] - 41.5) / 41.5 < 0.01


def test_elastica_small_deflection_and_peirce_closed_form():
    # small deflection: tip drop / L -> lambda / 8 (Euler-Bernoulli cantilever under uniform load)
    assert abs(fc.elastica(0.01)["tip_drop"] / (0.01 / 8) - 1) < 1e-3
    # Peirce's closed form is an approximation; at 41.5 deg it is within 2 % of the exact elastica
    assert abs(fc.peirce_ratio(41.5) / fc.bending_length_ratio(41.5) - 1) < 0.02


def test_flexural_rigidity_units():
    # G = W c^3: 1 kg/m^2, c = 5 cm -> 9.80665 * 1.25e-4 N*m
    assert fc.flexural_rigidity(0.05, 1.0) == pytest.approx(9.80665 * 1.25e-4)
    assert fc.bending_length(fc.flexural_rigidity(0.05, 0.9), 0.9) == pytest.approx(0.05)


def _interior_ratio(h, kappa=10.0):
    """Discrete / continuum bending energy of an exact cylinder, interior only (boundary rows cancel)."""
    def E(L, b):
        uv, tris, _, _ = fc.strip_mesh(L, b, h, clamp_cols=0)
        H = fc.hinges(tris)
        c, kh = fc.quadratic_bending(uv, H)
        s = uv[:, 0]
        X = np.c_[np.sin(kappa * s) / kappa, uv[:, 1], (1 - np.cos(kappa * s)) / kappa]
        return fc.bending_energy(X, H, c, kh, 1.0)
    dE = E(0.2, 0.08) - E(0.1, 0.08) - E(0.2, 0.04) + E(0.1, 0.04)
    return dE / (0.5 * kappa ** 2 * 0.1 * 0.04)


def test_quadratic_bending_energy_is_consistent_and_mesh_independent():
    for h in (0.01, 0.005):
        assert abs(_interior_ratio(h) - 1) < 0.01
    # flat rest state has zero curvature vector on every hinge
    uv, tris, _, _ = fc.strip_mesh(0.1, 0.02, 0.005)
    H = fc.hinges(tris)
    c, _ = fc.quadratic_bending(uv, H, tris)
    assert np.abs(np.einsum("hk,hkd->hd", c, np.c_[uv, np.zeros(len(uv))][H])).max() < 1e-12


def test_mapping_mesh_independent_static_cantilever():
    """Same G, two mesh sizes: equilibrium tip drops agree within 1 % (stated bound)."""
    m = 0.9
    G = fc.flexural_rigidity(0.05, m)
    a = fc.static_cantilever(G, h=0.005, areal_mass=m)["tip_drop"]
    b = fc.static_cantilever(G, h=0.0025, areal_mass=m)["tip_drop"]
    assert abs(a / b - 1) < 0.01
    # and the discrete model sits within 10 % of the exact elastica at the ASTM point (saddle softness, see doc)
    assert abs(a / fc.tip_drop(G, m, 0.10) - 1) < 0.10


def test_calibrated_xpbd_matches_elastica_within_1pct():
    """Fit at the drape defaults (h 12 mm, dt 1/480 s, 4 iterations): calibrated tip drop within 1 %."""
    m = 0.9
    G = fc.flexural_rigidity(0.05, m)
    f = fc.fit_bending_scale(G, m, h=0.012, dt=1 / 480, iters=4)
    assert abs(f["rel_err"]) < 0.01
    assert 1.0 < f["scale"] < 20.0  # XPBD needs a stiffer input than the measured G: never softer


def test_cross_spring_bend_alpha_cannot_hold_a_cantilever():
    """Documents the finding on sim_xpbd as it is: the strip hangs and bend_alpha hardly matters."""
    L = 0.05
    d1 = fc.virtual_cantilever(1e-9, L=L)["tip_drop"]
    d2 = fc.virtual_cantilever(1e-3, L=L)["tip_drop"]
    assert d1 > 0.75 * L and d2 > 0.75 * L
    assert abs(d1 / d2 - 1) < 0.05
    # the elastica for c = L/2 (a stiff leather) would droop only 0.64 L
    assert fc.elastica(8.0)["tip_drop"] < 0.65


def test_fabric_data_schema():
    with open(os.path.join(HERE, "phlasma", "garment", "fabric_data.json")) as fh:
        d = json.load(fh)
    keys = {"material", "thickness_mm", "property", "value", "units", "direction", "test_method", "source", "url",
            "date", "table", "note"}
    assert len(d["entries"]) > 10
    for e in d["entries"]:
        assert keys <= set(e), e
        assert e["url"].startswith("https://"), e
        assert e["date"][:4].isdigit() and 1990 <= int(e["date"][:4]) <= 2026, e
        assert e["source"] and e["units"], e
    assert all(g["status"].startswith("MISSING") for g in d["gaps"])
    assert any("cowhide" in g["material"] and "flexural" in g["property"] for g in d["gaps"])
