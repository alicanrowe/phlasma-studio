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


# ------------------------------------------------------------------ 21 Dec 2026: G band without strips, collar
# Sources: Dietrich et al. 2021, Materials 14:1894, Table 1 (veg-tan bovine E 24.1-53.0 MPa,
# https://doi.org/10.3390/ma14081894); Phebe et al. 2012, JALCA 107:78, Table I (goat nappa G mN*mm and initial
# tensile modulus N/mm on the same strips, t = 0.6 +- 0.1 mm,
# https://journals.uc.edu/index.php/JALCA/article/download/3387/2638/3858). Greenhill's 7.837 is recomputed, not copied.
from phlasma.garment import collar_stand as cs


def test_leather_bending_factor_and_cowhide_band():
    kb = fc.leather_bending_factor()
    # per-row k at the printed 0.6 mm: L2 parallel 12 * (112/11.5e3) / 0.36 = 0.3246, L3 parallel 0.4952
    assert kb["k_rows_lo"] == pytest.approx(12 * 0.112 / 11.5 / 0.36, rel=1e-9)
    assert kb["k_rows_hi"] == pytest.approx(12 * 0.1025 / 6.9 / 0.36, rel=1e-9)
    assert 0.2 < kb["k_lo"] < kb["k_mid"] < kb["k_hi"] < 1.0
    b1, b2 = fc.cowhide_G_band(1.0), fc.cowhide_G_band(2.0)
    assert b1["G_lo"] < b1["G_mid"] < b1["G_hi"] < b1["G_plate_ceiling"]
    assert b2["G_lo"] / b1["G_lo"] == pytest.approx(8.0)  # t^3
    # hand value: 0.2385 * 24.1 MPa * (1.3 mm)^3 / 12 = 1.052e-3 N*m
    assert fc.cowhide_G_band(1.3)["G_lo"] == pytest.approx(0.23851 * 24.1e6 * 1.3e-3 ** 3 / 12, rel=1e-3)


def test_bimodulus_factor_matches_numerical_beam():
    t, r = 1.0, 0.2
    z = np.linspace(0.0, t, 200001)
    from scipy.optimize import brentq
    a = brentq(lambda a: np.trapezoid(np.where(z < a, 1.0, r) * (z - a), z), 1e-6, t - 1e-6)  # zero net force
    k_num = np.trapezoid(np.where(z < a, 1.0, r) * (z - a) ** 2, z) / (t ** 3 / 12)
    assert fc.bimodulus_factor(r) == pytest.approx(k_num, rel=1e-4)
    assert fc.bimodulus_factor(fc.bimodulus_ratio_for(0.4)) == pytest.approx(0.4)


def test_greenhill_and_leaning_strip():
    assert cs.greenhill_lambda() == pytest.approx(7.837, abs=1e-3)
    # small lambda: tip rotation -> lambda sin(lean) / 6 (cantilever under the transverse weight component)
    r = cs.stand_elastica(0.01, 15.0)
    assert r["rot_deg"] == pytest.approx(math.degrees(0.01 * math.sin(math.radians(15)) / 6), rel=0.01)
    # near the buckling load a tiny lean grows: rotation blows up between 0.97 and 1.01 of Greenhill
    assert cs.stand_elastica(7.6, 0.1)["rot_deg"] < 5 < cs.stand_elastica(7.9, 0.1)["rot_deg"]


def test_cloth_step_quadratic_matches_elastica():
    """The main sim (Cloth(bending='quadratic') + Cloth.step) with the one fixed calibration CLOTH_Q_SCALE (fitted at
    lambda 8, c = 5 cm) predicts the exact heavy elastica at lambda 8 and 4.6 within 2.5 %; raw G is soft."""
    m = 0.9
    for c in (0.05, 0.06):
        G = fc.flexural_rigidity(c, m)
        el = fc.tip_drop(G, m, 0.10)
        d = fc.cloth_cantilever(G * fc.CLOTH_Q_SCALE, areal_mass=m, t_end=1.5)["tip_drop"]
        assert abs(d / el - 1) < 0.025, (c, d, el)
    raw = fc.cloth_cantilever(fc.flexural_rigidity(0.06, m), areal_mass=m, t_end=1.5)["tip_drop"]
    assert raw > 1.1 * fc.tip_drop(fc.flexural_rigidity(0.06, m), m, 0.10)
    # and it still drapes: a limp strip hangs nearly straight down
    limp = fc.cloth_cantilever(fc.flexural_rigidity(0.005, m), L=0.10, areal_mass=m, t_end=1.5)
    assert limp["tip_drop"] > 0.08 and np.isfinite(limp["X"]).all()


def test_cloth_default_bending_unchanged():
    from phlasma.garment.sim_xpbd import Cloth
    uv, tris, _, _ = fc.strip_mesh(0.05, 0.02, 0.01)
    X = np.c_[uv, np.zeros(len(uv))]
    bV = np.array([[0.0, 0.0, -50.0], [1.0, 0.0, -50.0], [0.0, 1.0, -50.0]])
    cl = Cloth(X, uv, tris, np.zeros(len(uv), int), np.zeros((0, 2), int), bV, np.array([[0, 1, 2]]),
               log=lambda *a, **k: None, device="cpu")
    assert cl.bending == "cross" and cl.qbend is None
    with pytest.raises(ValueError):
        Cloth(X, uv, tris, np.zeros(len(uv), int), np.zeros((0, 2), int), bV, np.array([[0, 1, 2]]),
              log=lambda *a, **k: None, device="cpu", bending="quadratic")


def test_collar_strip_across_band_and_fix():
    m_hi = 1.13
    ok13 = cs.strip_checks(fc.cowhide_G_band(1.3)["G_lo"], m_hi)
    assert ok13["ok_stand"] and ok13["cf_rot_deg"] < 5.0 and 2.0 <= ok13["cb_buckle_margin"] < 2.3
    bad10 = cs.strip_checks(fc.cowhide_G_band(1.0)["G_lo"], m_hi)
    assert not bad10["ok_stand"] and bad10["cb_buckle_margin"] < 1.0
    lo10 = fc.cowhide_G_band(1.0)["G_lo"]
    fix = cs.strip_checks(cs.laminate_G(lo10, 2, bonded=True), 2 * m_hi)
    assert fix["ok_stand"]
    loose = cs.strip_checks(cs.laminate_G(lo10, 2, bonded=False), 2 * m_hi)
    assert loose["cb_lam"] == pytest.approx(bad10["cb_lam"])  # stitched-only double layer: no gain
    assert not cs.strip_checks(cs.laminate_G(fc.cowhide_G_band(2.0)["G_hi"], 2), 2 * 0.78)["ok_soft"]


def test_collar_3d_stands_at_G_lo():
    r = cs.collar_3d(fc.cowhide_G_band(1.3)["G_lo"], 1.13)
    assert r["top_sink_mm"] < cs.TOP_DROP_LIMIT_MM and r["end_rot_deg"] < cs.FLARE_LIMIT_DEG
    assert r["stretch_max"] < 0.03


def test_fabric_data_derived_rows_are_labelled():
    with open(os.path.join(HERE, "phlasma", "garment", "fabric_data.json")) as fh:
        d = json.load(fh)
    assert any(e["source"].startswith("Phebe") and e["property"] == "flexural_rigidity" for e in d["entries"])
    for r in d["derived"]:
        assert r["label"].startswith("derived") and r["url"].startswith("https://") and r["source"], r
