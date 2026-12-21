"""phlasma cad pour_flow / rheology.py: published numbers reproduced, limit cases, and the thin-film simulation against the closed form.
Sources (all read 17 Dec 2026):
  Tan, Bernal & Provis 2017, Mater. Struct. 50:235, doi 10.1617/s11527-017-1103-x (open access, eprints.whiterose.ac.uk/135510)
  Wilkes, Kumar & Biscontin 2021, arXiv 2104.11792, Table 1 (tremie concrete, rheometer tau0 vs slump flow)
  Pashias, Boger, Summers & Glenister 1996, J. Rheol. 40(6) 1179, Eq. 11 (MIT course copy)
  Gamil et al. 2021, Materials 14:4767, Eq. 16 (Ovarlez & Roussel 2006 form-pressure model, restated)"""
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from phlasma.cad import rheology as R

ROOT = Path(__file__).resolve().parents[1]


def test_abrams_cone_volume():
    # 300 mm high, 100 mm top, 200 mm base (3:2:1, Tan et al. 2017 Sect. 1): pi h/3 (r1^2 + r1 r2 + r2^2) = 5.498 L
    assert abs(R.ABRAMS_V - 5.4978e-3) < 1e-6


def test_tan_2017_mini_slump_example():
    # Tan et al. 2017: 100 % slag, w/b 0.40, 4 % activator, spread 72.5 mm in a 19/38/57 mm mini cone -> 74.6 Pa (text, Sect. 3.2).
    # The paper computes density from the formulation but does not print it. MY CHOICE: slag SG 2.90, sodium metasilicate SG 2.61 ->
    # (1 + 0.40 + 0.04) kg / (1/2.90 + 0.40 + 0.04/2.61) L = 1894 kg/m3. Tolerance 3 % (the SG choice moves rho by about 1 %).
    V = R.frustum_volume(0.057, 0.0095, 0.019)
    rho = 1.44 / (1 / 2.90 + 0.40 + 0.04 / 2.61) * 1000
    assert abs(R.tau0_from_spread(72.5, rho, V) / 74.6 - 1) < 0.03
    # the density the paper's number implies is physical for this paste (1800 to 1950 kg/m3, MY CHOICE bracket)
    rho_implied = 74.6 / R.tau0_from_spread(72.5, 1.0, V)
    assert 1800 < rho_implied < 1950


@pytest.mark.parametrize("sf,tau_meas", [(590, 54), (550, 61), (500, 130)])
def test_wilkes_2021_tremie_rheometer_vs_spread(sf, tau_meas):
    # Wilkes et al. 2021 Table 1: dynamic yield stress (rheometer) vs slump flow, mixes A to C. Density not printed: MY CHOICE 2300 kg/m3.
    # Published scatter of spread vs rheometer is large (their Fig. 2 fit R2 0.857), so the tolerance is 30 %.
    assert abs(R.tau0_from_spread(sf, 2300) / tau_meas - 1) < 0.30


def test_spread_is_the_stopped_shallow_layer():
    # h dh/dr = -tau0/(rho g) gives h = sqrt(2 k (R - r)); its volume must reproduce the 225/128 closed form
    tau0, rho = 40.0, 2300.0
    Rr = R.spread_from_tau0(tau0, rho) / 2000
    k = tau0 / (rho * R.G)
    n = 200000
    V = sum(2 * math.pi * r * math.sqrt(2 * k * (Rr - r)) * (Rr / n) for r in ((i + 0.5) * Rr / n for i in range(n)))
    assert abs(V / R.ABRAMS_V - 1) < 1e-3


def test_spread_limits():
    assert R.spread_from_tau0(1e-3, 2300) > 5 * R.spread_from_tau0(10, 2300)       # tau0 -> 0: unbounded spread
    assert abs(R.tau0_from_spread(R.spread_from_tau0(33.0, 2260), 2260) - 33.0) < 1e-9
    assert not R.spread_validity(250)["valid"]                                        # a 250 mm pat is not a thin spread


@pytest.mark.parametrize("tp", [0.05, 0.1, 0.2, 0.3, 0.45])
def test_general_mould_slump_is_pashias_eq11_for_a_cylinder(tp):
    H, rho = 0.1, 2000.0
    s = R.slump_from_tau0(tp * rho * R.G * H, rho, H, 0.05, 0.05, c=2.0) / H
    assert abs(s - R.pashias_cylinder_slump(tp)) < 1e-9


def test_slump_limits_and_inverse():
    assert R.slump_from_tau0(1e5, 2300) == 0.0                     # stiff: no slump
    assert R.slump_from_tau0(1e-3, 2300) > 0.29                     # tau0 -> 0: slumps the full 300 mm
    assert abs(R.tau0_from_slump(R.slump_from_tau0(1500, 2300) * 1000, 2300) / 1500 - 1) < 1e-6
    assert abs(R.tau0_from_unyielded_height(100, 2400) - 2400 * R.G * 0.1 / math.sqrt(3)) < 1e-9


def test_gap_fill_statics():
    g = R.gap_fill(30.0, 2300.0, 19.0, 980.0, 489.0)
    assert abs(g["resist_pa"] - 30 * 0.98 * 2 / 0.019) < 1e-6
    assert abs(g["drive_pa"] - 2300 * R.G * 0.489) < 1e-6
    assert abs(R.gap_fill(30.0, 2300.0, g["min_width_mm"], 980.0, 489.0)["margin"] - 1) < 1e-9
    z = R.gap_fill(1e-9, 2300.0, 3.0, 1000.0, 5.0)                 # tau0 -> 0: any gap fills, surface levels
    assert z["fills"] and z["level_drop_mm"] < 1e-6


def test_ovarlez_roussel_matches_equilibrium_and_limits():
    rho, A, e, Rr, H = 2300.0, 0.3, 0.019, 4.8 / 3600, 0.489
    # vertical equilibrium of a wall slice, wall shear = A x age = A z / R on both faces: d sigma/dz = rho g - 2 A z/(e R)
    n, s = 100000, 0.0
    for i in range(n):
        z = (i + 0.5) * H / n
        s += (rho * R.G - 2 * A * z / (e * Rr)) * H / n
    assert abs(R.form_pressure_thix(H, rho, A, e, Rr) - s) < 1e-3 * s
    assert abs(R.form_pressure_thix(H, rho, 0.0, e, Rr) - rho * R.G * H) < 1e-9          # A_thix -> 0: full head
    assert R.form_pressure_profile(H, rho, 0.0, e, Rr)["ratio_to_full"] == pytest.approx(1.0)
    assert R.form_pressure_thix(H, rho, 0.3, e, 1e6) == pytest.approx(rho * R.G * H, rel=1e-6)   # very fast pour: full head


@pytest.mark.parametrize("tau0", [20.0, 55.0, 120.0])
def test_thin_film_sim_matches_closed_form_spread(tau0):
    s = R.simulate_spread(tau0, 2300.0)
    assert s["stopped"] and s["volume_error"] < 1e-9
    assert abs(s["spread_mm"] / s["closed_form_mm"] - 1) < 0.02      # within 2 % (grid step is ~0.7 % of the radius)


def test_verb_runs_the_k_example(tmp_path):
    job = json.load(open(ROOT / "examples/cad/k_mold/k_pour_flow.json"))
    job["simulate"] = False
    p = tmp_path / "job.json"
    p.write_text(json.dumps(job))
    subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "pour_flow", str(p)], cwd=str(ROOT), capture_output=True, text=True)
    d = json.load(open(tmp_path / "o" / "pour_flow.json"))
    assert d["placeholder"] is False                     # mix values are a sourced band now (21 Dec 2026); t_final and pour rate stay ASSUMED
    assert d["form_pressure"]["design_pressure_pa"] == pytest.approx(job["density_kg_m3"] * R.G * 0.489)
    assert d["form_pressure"]["ratio_to_full"] < 1.0
    assert d["gaps"][0]["fills"] and not d["gaps"][1]["fills"]
    b = json.load(open(tmp_path / "o" / "pour_band.json"))
    rim1 = b["gap_cases"][1]["by_elapsed"]
    assert all(r["fraction_pass"] == 0.0 for r in rim1)   # one pour point, 31.8 mm head: no case in the band fills the rim
    ps = b["plan_search"]
    assert ps["any_pass"]
    # the existing 31.8 mm head is enough only with many points and an early finish; every passing plan ends by 10 min (worst mix leaves SCC range)
    assert all(r["end_of_pour_min"] <= 10 for r in ps["passing"])
    assert any(r["pour_points"] == 24 and r["smallest_listed_head_mm"] == 31.8 and r["end_of_pour_min"] == 10 for r in ps["passing"])


# ---- sourced band sweep (added 21 Dec 2026). Band values: EN 206-9 slump-flow classes (HK DevB workshop slides, 4 Mar 2010);
# Ghodousian et al. 2024, J. Build. Pathol. Rehabil. 9:22, Table 4 (slump-flow loss with time, fibre SCC); see examples/cad/k_mold/k_pour_flow.json.

@pytest.mark.parametrize("rho", [2030.0, 2190.0, 2283.0])
def test_fill_margin_does_not_depend_on_density(rho):
    # tau0 from the spread is proportional to rho, and so is the driving head: the margin is rho-free (derived)
    m = R.gap_fill(R.tau0_from_spread(600, rho), rho, 19, 980, 31.8)["margin"]
    assert m == pytest.approx(R.ring_margin(600, 19, 1960, 1, 31.8), rel=1e-12)


def test_head_needed_is_margin_one_and_scales_with_points():
    h = R.head_needed_mm(550, 19, 1960, 4)
    assert R.ring_margin(550, 19, 1960, 4, h) == pytest.approx(1.0, rel=1e-12)
    assert R.head_needed_mm(550, 19, 1960, 8) == pytest.approx(h / 2, rel=1e-12)
    assert R.head_needed_mm(850, 19, 1960, 4) < h                 # a more fluid mix needs less head
    assert R.head_needed_mm(1e5, 19, 1960, 1) < 1e-6               # limit: yield stress -> 0, any head levels


def test_slump_loss_interpolates_and_does_not_extrapolate():
    t = {"0": [0, 0, 0], "20": [30, 40, 70], "40": [60, 90, 230]}   # Ghodousian 2024 Table 4, fibre mixes: min / median / max loss (mm)
    assert R.slump_loss_mm(0, t) == [0, 0, 0]
    assert R.slump_loss_mm(10, t) == pytest.approx([15, 20, 35])
    assert R.slump_loss_mm(30, t) == pytest.approx([45, 65, 150])
    assert R.slump_loss_mm(41, t) is None


def test_band_sweep_plan_search_and_pause_budget():
    band = {"slump_flow_mm": {"typical": 700, "grid": [550, 700, 850]}, "density_kg_m3": {"grid": [2030, 2283]},
            "athix_pa_s": {"grid": [0.1, 2.9]}, "slump_flow_loss_mm": {"0": [0, 0, 0], "20": [30, 40, 70], "40": [60, 90, 230]},
            "sf_floor_mm": 500, "elapsed_min": [0, 20],
            "plan_search": {"ring_path_mm": 1960, "width_mm": 19, "pour_points": [1, 4], "overfill_head_mm": [31.8, 100, 300],
                            "pour_rate_l_min": 3.0, "end_of_pour_min": [7, 40]}}
    gaps = [{"name": "rim", "width_mm": 19, "path_mm": 980, "head_mm": 31.8}]
    a = R.band_sweep(band, gaps, 18.24)
    assert a == R.band_sweep(band, gaps, 18.24)                    # deterministic
    rows = a["gap_cases"][0]["by_elapsed"]
    assert rows[0]["worst"]["sf_at_pour_mm"] == 550 and rows[0]["best"]["sf_at_pour_mm"] == 850
    assert rows[0]["worst"]["margin"] == pytest.approx(R.ring_margin(550, 19, 1960, 1, 31.8))
    assert rows[1]["worst"]["in_model_range"] is False             # 550 - 70 = 480 mm: below the 500 mm SCC floor
    ps = a["plan_search"]
    assert ps["pour_minutes"] == pytest.approx(18.24 / 3.0)
    by = {(r["end_of_pour_min"], r["pour_points"]): r for r in ps["table"]}
    assert by[(7.0, 4)]["smallest_listed_head_mm"] == 300 and by[(7.0, 1)]["smallest_listed_head_mm"] is None
    assert by[(40.0, 4)]["in_model_range"] is False and by[(40.0, 4)]["smallest_listed_head_mm"] is None
    # pause budget: (tau the head can carry - tau0 now) / A_thix max, at the lowest density
    r = by[(7.0, 4)]
    sf = r["sf_worst_at_end_mm"]
    tau_allow = 2030 * R.G * 0.3 * 0.019 * 4 / 1.96
    assert r["pause_budget_s_at_max_athix"] == pytest.approx((tau_allow - R.tau0_from_spread(sf, 2030)) / 2.9)
