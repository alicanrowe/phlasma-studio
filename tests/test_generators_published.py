"""The closed forms behind the generators against published worked examples, and accepted designs against independent formulas (generator_truth.py).
Sources, all opened 1 Jan 2027 (numbers below are the printed answers; the tolerance covers their rounding):
  OAK   Shigley's Mechanical Engineering Design, 11th ed., solutions, Oakland University copy: https://www.secs.oakland.edu/~latcha/ME4300/SM_PDF/CH<n>.pdf
  BUD   Budynas, Shigley's ch. 14 (sample chapter): https://highered.mheducation.com/sites/dl/free/9814595284/1054140/Budynas_Chapter_14.pdf
  GCU   Glasgow Caledonian University, Design of Power Screws tutorial: https://edshare.gcu.ac.uk/3249/2/files_w11/EDA2_Power_Screws_Tut.pdf
  KOYO  JTEKT/Koyo bearing knowledge, applied calculation examples: https://koyo.jtekt.co.jp/en/support/bearing-knowledge/5-7000.html
  KEYS  Keys and Coupling (lecture copy of a textbook chapter), examples 13.1 and 13.2: https://www.uomus.edu.iq/img/lectures21/MUCLecture_2024_1115192.pdf
  ETB   Engineering ToolBox, Stress in Thick-Walled Cylinders, example: https://www.engineeringtoolbox.com/stress-thick-walled-tube-d_949.html
No published worked example was found for a whole clamp, stage or honing guide; the honing guide is compared with the maker's projection table in test_verify.py.
Simulation only, nothing built."""
import json
import math
import os

import pytest

for _m in ("build123d", "skfem", "pyamg"):
    pytest.importorskip(_m)

from phlasma.cad import friction as FR, lifecycle as LC, pressure_vessel as PV, shaft_key as SK, spring as SP, spur_gear as SG  # noqa: E402
from phlasma.cad.verbs import VERBS  # noqa: E402
from tests import generator_truth as GT  # noqa: E402

IN, LBF, PSI = 25.4, 4.4482216, 6.894757e-3


# ------------------------------------------------------------------ springs (OAK ch. 10)
def test_spring_problem_10_3():
    d, D, Na = 2.5, 28.5, 13
    c = SP.design(1.314 * 10, 10.0, d, D / d, 81e3, 0.15)          # asks for the published rate and must come back with the published coils
    assert c["Na"] == pytest.approx(Na, abs=0.25) and 81e3 * d ** 4 / (8 * D ** 3 * Na) == pytest.approx(1.314, rel=5e-4)
    assert c["k"] * c["Na"] / Na == pytest.approx(1.314, rel=5e-4)
    assert SP.sut(d) == pytest.approx(1936, rel=5e-4) and 0.45 * SP.sut(d) == pytest.approx(871.2, rel=5e-4)
    assert c["Kb"] == pytest.approx(1.117, rel=5e-4)


@pytest.mark.parametrize("d,D,Na,G,k", [(0.2 * IN, 2 * IN, 10, 11.2e6 * PSI, 28.0 * LBF / IN), (4.0, 40.0, 11.6, 77.2e3, 50 / 15), (0.08 * IN, 0.8 * IN, 7, 11.5e6 * PSI, 16.43 * LBF / IN)], ids=["10-5", "10-6", "10-7"])
def test_spring_rates(d, D, Na, G, k):
    c = SP.design(k * 10, 10.0, d, D / d, G, 0.15)
    assert c["k"] * c["Na"] / Na == pytest.approx(k, rel=5e-3) and c["Na"] == pytest.approx(Na, abs=0.15)


def test_spring_stability_10_7():
    assert 2.63 * 0.8 / SP.ALPHA["flat_flat"] == pytest.approx(4.21, abs=0.005)


# ------------------------------------------------------------------ power screws (OAK ch. 8, GCU)
def test_power_screw_8_4():
    raise_, lower = (FR.power_screw_torque(5000, 5, 22.5, 0.09, 0.0, raising=r) for r in (True, False))
    collar = 5000 * 0.06 * 45 / 2 / 1000
    assert raise_ + collar == pytest.approx(15.85, abs=0.01) and lower + collar == pytest.approx(7.83, abs=0.01)


def test_power_screw_8_10():
    assert FR.power_screw_torque(1000, 8, 36, 0.14, 0.0) == pytest.approx(3.831, abs=0.001)


@pytest.mark.parametrize("T,F,lead,dm,mu,collar", [(20.22, 6000, 8, 22, 0.073, 0.116 * 11), (1058 * 0.150, 30000, 6, 72, 0.12, 0.0), (2 * 100 * 0.350, 9958.7, 10, 40, 0.12, 0.10 * 30)], ids=["Q1", "Q3", "Q5"])
def test_power_screw_gcu(T, F, lead, dm, mu, collar):
    assert FR.power_screw_torque(F, lead, dm, mu, 0.0) + F * collar / 1000 == pytest.approx(T, rel=2e-3)
    assert GT.screw_torque_nm(F, lead, dm, mu, 0.0) + F * collar / 1000 == pytest.approx(T, rel=2e-3)


def test_columns_4_127_4_128():
    A = 25.0 * 12.0
    assert A * GT.column_mpa(165, 207e3, 142.7) == pytest.approx(29100, rel=2e-3)                 # Johnson
    assert 1.2 * A * GT.column_mpa(165, 207e3, 297.3) == pytest.approx(8321, rel=2e-3)            # Euler, end constant 1.2


# ------------------------------------------------------------------ bolts (OAK ch. 8)
def test_member_stiffness_8_11():
    """two cones from both faces: km = 3116.5 MN/m for M14 through 30 mm of steel. One cone over the whole grip, as it was, gives far more"""
    r = LC.bolted_joint({"name": "M14", "d_mm": 14, "pitch_mm": 2, "grade_sp_mpa": 600, "grade_sy_mpa": 640, "grip_mm": 30, "torque_nm": 100})
    assert r["k_members_n_per_mm"] == pytest.approx(3116.5e3, rel=1e-3)
    assert 2 * r["k_members_n_per_mm"] == pytest.approx(GT.frustum_k(207e3, 14, 21, 15), rel=1e-3)


def test_joint_8_33():
    r = LC.bolted_joint({"name": "M12", "d_mm": 12, "pitch_mm": 1.75, "grade_sp_mpa": 650, "grade_sy_mpa": 720, "grip_mm": 40, "E_plate_gpa": 134.9, "torque_nm": 0.2 * 12e-3 * 41100, "tightening_scatter": 1.0, "axial_n": 4712})
    assert r["k_members_n_per_mm"] == pytest.approx(1456e3, rel=2e-3) and r["A_s_mm2"] == pytest.approx(84.3, rel=2e-3)
    # the code takes the whole shank at the thread's stress area (documented), so C is 0.23 against the published 0.263
    assert r["rows"]["proof"]["value"] == pytest.approx(1.29, rel=0.01) and r["rows"]["separation"]["value"] == pytest.approx(11.8, rel=0.05)


# ------------------------------------------------------------------ bearings (KOYO)
def test_koyo_examples():
    b = {"name": "6308", "kind": "ball", "C_n": 50900.0, "rpm": 800, "required_h": 1}
    assert LC.bearing_life({**b, "Fr_n": 3500, "Fa_n": 1000, "X": 0.56, "Y": 1.82})["L10h"] == pytest.approx(50900, rel=3e-3)
    assert LC.bearing_life({**b, "Fr_n": 3500, "Fa_n": 1000, "X": 0.56, "Y": 1.82})["P_n"] == pytest.approx(3780, rel=1e-3)
    # examples 5 and 6 print the rating a required life needs: 19 730 N and 58 700 N
    assert LC.bearing_life({**b, "C_n": 19730, "Fr_n": 2000, "rpm": 1600})["L10h"] == pytest.approx(10000, rel=2e-3)
    assert LC.bearing_life({**b, "C_n": 58700, "Fr_n": 4000, "Fa_n": 2400, "X": 0.56, "Y": 1.6, "rpm": 1000})["L10h"] == pytest.approx(15000, rel=5e-3)


# ------------------------------------------------------------------ fatigue (OAK ch. 6)
@pytest.mark.parametrize("lo,nf,crit", [(-28000, 0.59, "goodman"), (12000, 1.14, "goodman"), (12000, 1.42, "gerber"), (0, 0.89, "goodman")], ids=["6-25", "6-26", "6-26 Gerber", "6-27a"])
def test_fatigue_6_25_to_6_27(lo, nf, crit):
    r = LC.fatigue_check({"name": "bar", "sut_mpa": 590, "sy_mpa": 490, "area_mm2": 190.0, "finish": "cold-drawn", "kt": 2.44, "q": 0.83, "criterion": crit, "required_n": 1.0, "loads": [{"max_n": 28000, "min_n": lo, "cycles": 1e4}]})
    assert r["Se_mpa"] == pytest.approx(190.6, rel=3e-3) and r["min_safety_factor"] == pytest.approx(nf, abs=0.007)
    assert r["first_cycle_yield_factor"] == pytest.approx(3.32, abs=0.01)


# ------------------------------------------------------------------ keys (KEYS)
def test_keys_13_1_and_13_2():
    T1 = math.pi / 16 * 42 * 50 ** 3 / 1000
    assert SK.stresses(T1, 50, 16, 10, 61.31)[0] == pytest.approx(42, rel=3e-3) and SK.stresses(T1, 50, 16, 10, 117.7)[1] == pytest.approx(70, rel=3e-3)
    T2 = math.pi / 16 * 100 * 45 ** 3 / 1000
    assert SK.key_for(45) == (14, 9)
    assert SK.stresses(T2, 45, 14, 9, 67.2)[0] == pytest.approx(85, rel=8e-3) and SK.stresses(T2, 45, 14, 9, 104.6)[1] == pytest.approx(170, rel=8e-3)


# ------------------------------------------------------------------ gears (BUD)
def test_gear_velocity_factor_14_1():
    """only the speed and velocity factor of this example can be compared: its printed load, 1434.5 N, does not follow from its own inputs (44 mm face, Y 0.296 taken for 16 teeth though the gear has 18;
    they give 1591 N). The Lewis stress itself is compared with an independent calculation in generator_truth.py, not with a published answer"""
    V = math.pi * 0.072 * 25
    assert V == pytest.approx(5.65487, rel=1e-5) and SG.bending_stress(1.0, 1.0, 1.0, 1.0, V, SG.VELOCITY_A["milled"]) == pytest.approx(1.92703, rel=1e-5)


def test_gear_contact_14_3():
    cp = SG.elastic_coefficient(207e3, 0.292, 100e3, 0.211)
    assert cp * 1000 == pytest.approx(150927, rel=2e-3)                # sqrt(MPa) -> sqrt(Pa)
    s = SG.contact_stress(1700, 38, 48, 150, 1.5, cp)
    assert s == pytest.approx(511.5, rel=3e-3) and (578 / s) ** 2 == pytest.approx(1.28, abs=0.01)


# ------------------------------------------------------------------ thick tube (ETB, OAK ch. 3) and the cap
def test_lame_published():
    st, sa, sr, vm = PV.lame(100, 100, 200)
    assert (round(st), round(sa, 1), sr) == (167, 33.3, -100)
    assert vm == pytest.approx(math.sqrt(3) * 100 * 200 ** 2 / (200 ** 2 - 100 ** 2))
    # 3-107 (ri 2.75, ro 3 in, limit 10 000 psi: 1597 psi) and 3-109 (ri 3.75, ro 4 in, 500 psi: 4129 psi): largest shear at the bore
    for p, ri, ro, tau in ((1597, 2.75, 3, 10000), (500, 3.75, 4, 4129)):
        a = PV.lame(p, ri, ro)
        assert (a[0] - a[2]) / 2 == pytest.approx(tau, rel=1e-3)


@pytest.mark.parametrize("c,a,nu", [(30, 30, 0.33), (30, 41, 0.33), (10, 80, 0.29)])
def test_cap_formula_against_the_plate_equation(c, a, nu):
    assert PV.cap_stress(2.0, c, a, 7.0, nu) == pytest.approx(GT.plate_centre_mpa(2.0, c, a, 7.0, nu), rel=1e-3)
    assert PV.cap_stress(2.0, a, a, 7.0, nu) == pytest.approx(3 * (3 + nu) * 2.0 * a * a / (8 * 49))


# ------------------------------------------------------------------ whole generators
REQS = [("spring", {"force_n": 40, "deflection_mm": 15, "max_od_mm": 25}), ("spring", {"force_n": 10, "deflection_mm": 5, "max_od_mm": 20, "cycles": 1e5}),
        ("screw_jack", {"load_n": 200, "stroke_mm": 300, "speed_mm_s": 5, "end_condition": "fixed_free"}), ("shaft_key", {"shaft_diameter_mm": 45, "torque_nm": 300, "hub_length_mm": 80}),
        ("spur_gear", {"ratio": 3, "pinion_rpm": 600, "torque_nm": 40, "hardness_hb": 300}), ("shaft_bearing", {"radial_load_n": 800, "span_mm": 100, "rpm": 900, "required_life_h": 8000, "load_position": 0.3, "torque_nm": 4}),
        ("shaft_bearing", {"radial_load_n": 200, "span_mm": 120, "rpm": 500, "required_life_h": 2000, "body_diameter_mm": 18, "fillet_radius_mm": 1.5, "min_bore_mm": 12}),
        ("pressure_vessel", {"pressure_mpa": 2, "inner_diameter_mm": 60, "length_mm": 150}),
        ("stage", {"x_travel_mm": 150, "y_travel_mm": 120, "payload_kg": 3, "max_speed_mm_s": 50, "accel_mm_s2": 3000, "process_force_n": 15, "required_margin": 2.5})]


@pytest.mark.parametrize("verb,req", REQS, ids=[f"{v}{i}" for i, (v, _) in enumerate(REQS)])
def test_accepted_designs_pass_an_independent_calculation(verb, req, tmp_path):
    VERBS[verb]({"name": "g", **req, "_dir": str(tmp_path)}, str(tmp_path), lambda *a, **k: None)
    s = json.load(open(os.path.join(tmp_path, verb + ".json")))
    assert s["verified"]
    got = GT.check(verb, s)
    low = {k: v for k, v in got.items() if v[0] < v[1] * (1 - 1e-6)}
    assert not low, low


@pytest.mark.parametrize("verb,req,key", [(v, r, k) for v, r in {v: r for v, r in REQS}.items() for k in r if k in ("force_n", "load_n", "torque_nm", "radial_load_n", "pressure_mpa")])
@pytest.mark.parametrize("bad", [-1.0, 0.0, float("nan"), float("inf"), "ten"])
def test_generators_refuse_a_load_that_is_not_a_positive_number(verb, req, key, bad, tmp_path):
    from phlasma.core.jobs import BadJob
    if key == "torque_nm" and verb == "shaft_bearing" and bad == 0.0:
        pytest.skip("a shaft may carry no torque")
    with pytest.raises(BadJob):
        VERBS[verb]({"name": "g", **req, key: bad, "_dir": str(tmp_path)}, str(tmp_path), lambda *a, **k: None)


def test_stepped_shaft_and_housing_are_drawn_as_checked(tmp_path):
    from build123d import import_step
    verb, req = REQS[6]
    r = VERBS[verb]({"name": "g", **req, "_dir": str(tmp_path)}, str(tmp_path), lambda *a, **k: None)
    sh, ho = (import_step(r["outputs"][k]) for k in ("shaft_step", "housing_step"))
    assert sorted((sh.bounding_box().size.X, sh.bounding_box().size.Y))[0] == pytest.approx(18, abs=0.01)
    from build123d import Axis
    assert sh.rotate(Axis.Y, 90).intersect(ho) is None or sum(s.volume for s in (sh.rotate(Axis.Y, 90) & ho).solids()) < 1.0
