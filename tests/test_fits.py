import pytest
from phlasma.cad import fits as F


def test_iso_286_worked_examples():
    assert F.limits(25, "H7") == pytest.approx((25.000, 25.021))
    assert F.limits(25, "g6") == pytest.approx((24.980, 24.993))          # es -7, ei -20 um
    assert F.limits(50, "p6") == pytest.approx((50.026, 50.042))
    assert F.limits(10, "k6") == pytest.approx((10.001, 10.010))
    assert F.limits(25, "f7") == pytest.approx((24.959, 24.980))
    assert F.limits(40, "h6") == pytest.approx((39.984, 40.000))
    f = F.fit(25, "H7/g6")
    assert f["kind"] == "clearance" and f["clearance_min_mm"] == pytest.approx(0.007) and f["clearance_max_mm"] == pytest.approx(0.041)
    assert F.fit(50, "H7/p6")["kind"] == "interference" and F.fit(10, "H7/k6")["kind"] == "transition"
    g = F.fit(6, "H7/g6")                                                  # the honing guide's axle
    assert g["radial_min_mm"] == pytest.approx(0.002) and g["radial_max_mm"] == pytest.approx(0.012)
    with pytest.raises(ValueError):
        F.limits(200, "H7")
    with pytest.raises(ValueError):
        F.limits(25, "S7")          # P7 is tabulated now; S is not


def test_thread_geometry_against_tabulated_values():
    t = F.thread(6.0, 1.0)
    assert t["A_t_mm2"] == pytest.approx(20.1, abs=0.05)                  # ISO 898-1 / Shigley Table 8-1: M6 tensile area 20.1 mm2
    assert t["D1"] == pytest.approx(4.917, abs=0.001)                      # ISO 724: M6x1 minor diameter of the internal thread 4.917
    assert t["major_max_mm"] == pytest.approx(5.974, abs=0.001)            # 6g: es -26 um
    assert F.thread(10.0, 1.5)["A_t_mm2"] == pytest.approx(58.0, abs=0.1)
    assert F.thread(8.0, 1.25)["A_t_mm2"] == pytest.approx(36.6, abs=0.1)


def test_bearing_life_and_bolted_joint_closed_forms():
    import math
    from phlasma.cad import lifecycle as LC
    b = LC.bearing_life({"name": "b", "kind": "ball", "C_n": 25500.0, "Fr_n": 5000.0, "rpm": 1000.0, "required_h": 2000.0})
    assert b["L10_Mrev"] == pytest.approx((25500 / 5000) ** 3) and b["L10h"] == pytest.approx((5.1 ** 3) * 1e6 / 60000, rel=1e-9) and b["pass"]
    r = LC.bearing_life({"name": "r", "kind": "roller", "C_n": 10000.0, "Fr_n": 4000.0, "Fa_n": 500.0, "X": 1.0, "Y": 0.5, "rpm": 300.0, "required_h": 10.0, "reliability_pct": 95})
    assert r["P_n"] == pytest.approx(4250.0) and r["L10_Mrev"] == pytest.approx(0.64 * (10000 / 4250) ** (10 / 3))
    spec = {"name": "j", "d_mm": 8.0, "pitch_mm": 1.25, "grade_sp_mpa": 600.0, "grade_sy_mpa": 640.0, "grip_mm": 20.0, "torque_nm": 15.0, "axial_n": 5000.0, "shear_n": 2000.0, "interfaces": 1}
    j = LC.bolted_joint(spec)
    Fv = 15.0 * 1000 / (0.2 * 8.0)
    low = Fv * 2 / 2.6                  # the loosest bolt: max / min = 1.6 about the nominal (NASA-STD-5020B eqs. 3 to 5)
    assert j["F_V_min_n"] == pytest.approx(low) and j["F_V_max_n"] == pytest.approx(1.6 * Fv) and 0.0 < j["phi"] < 0.5
    assert j["F_S_n"] == pytest.approx(1.6 * Fv + j["phi"] * 5000.0) and j["F_K_n"] == pytest.approx(low - (1 - j["phi"]) * 5000.0)
    assert j["rows"]["proof"]["value"] == pytest.approx(600.0 * j["A_s_mm2"] / j["F_S_n"])
    # stiff members (a short grip, a wide washer) give a small load factor: nearly all of an axial load goes through the members
    stiff = LC.bolted_joint({**spec, "grip_mm": 8.0, "washer_d_mm": 24.0})
    assert stiff["phi"] < j["phi"]
    # too little torque separates under the working load and slips under the shear
    weak = LC.bolted_joint({**spec, "torque_nm": 3.0, "tightening_scatter": 1.0})
    assert not weak["rows"]["separation"]["pass"] and not weak["rows"]["slip"]["pass"]


def test_fatigue_with_a_published_corrected_endurance_strength():
    from phlasma.cad import lifecycle as LC
    r = LC.fatigue_check({"name": "m6 8.8", "sut_mpa": 800.0, "sy_mpa": 640.0, "area_mm2": 20.1, "se_corrected_mpa": 129.0, "criterion": "goodman",
                          "loads": [{"max_n": 2000.0, "min_n": 0.0, "cycles": 2e4}]})
    sa = sm = 2000.0 / 20.1 / 2
    assert r["Se_mpa"] == 129.0 and r["Kf"] == 1.0                      # no Marin factors or notch factor on top of a corrected value
    assert r["min_safety_factor"] == pytest.approx(1.0 / (sa / 129.0 + sm / 800.0), rel=1e-9)     # Goodman by hand: 2.23

def test_thread_fundamental_deviation_matches_iso965_table():
    from phlasma.cad.fits import thread
    # ISO 965-1:1998 table 1 values (um): P 1.5 g -32, f -45, e -67; P 1 g -26; P 1.25 g -28
    assert thread(10, 1.5, "g")["es_mm"] == pytest.approx(-0.032)
    assert thread(10, 1.5, "f")["es_mm"] == pytest.approx(-0.045)
    assert thread(10, 1.5, "e")["es_mm"] == pytest.approx(-0.067)
    assert thread(8, 1.25, "g")["es_mm"] == pytest.approx(-0.028)
    assert thread(6, 1.0, "h")["es_mm"] == 0.0


def test_clamp_handle_rows_follow_hand_force_and_bar_bending():
    import math
    from phlasma.cad.clamp import _handle_rows
    from phlasma.cad.materials import MATERIALS
    assert _handle_rows({"hand_torque_nm": 5}) == []
    rows = _handle_rows({"hand_force_n": 50.0, "max_handle_mm": 120.0})
    assert [r["name"] for r in rows] == ["handle bar length for the hand force", "handle bar bending at the screw"]
    # 5 N m at 50 N is a 100 mm arm; the row's expression is Th / 50 with Th in N mm
    assert eval(rows[0]["expr"], {"Th": 5000.0}) == pytest.approx(100.0)
    # M6 bar: section modulus pi 6^3 / 32 = 21.2 mm3; yield 1018 cold drawn over the 5 N m bending stress 5000/21.2 = 236 MPa
    sy = MATERIALS["1018_cold_drawn"]["sy"]
    assert eval(rows[1]["expr"], {"pi": math.pi, "d": 6.0, "Th": 5000.0}) == pytest.approx(sy / (5000.0 / (math.pi * 6 ** 3 / 32)), rel=1e-9)
