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
        F.limits(25, "P7")


def test_thread_geometry_against_tabulated_values():
    t = F.thread(6.0, 1.0)
    assert t["A_t_mm2"] == pytest.approx(20.1, abs=0.05)                  # ISO 898-1 / Shigley Table 8-1: M6 tensile area 20.1 mm2
    assert t["D1"] == pytest.approx(4.917, abs=0.001)                      # ISO 724: M6x1 minor diameter of the internal thread 4.917
    assert t["major_max_mm"] == pytest.approx(5.974, abs=0.001)            # 6g: es -26 um
    assert F.thread(10.0, 1.5)["A_t_mm2"] == pytest.approx(58.0, abs=0.1)
    assert F.thread(8.0, 1.25)["A_t_mm2"] == pytest.approx(36.6, abs=0.1)
