"""the independent aero cross-check: stored validation on published cases, and a small lattice trim that must close"""
import pytest

from phlasma.cad import aero

pytestmark = pytest.mark.skipif(not aero.available(), reason="AeroSandbox not installed")


def test_stored_validation_passes():
    r = aero.validation_record()
    assert r["cases"], "run python3 -m phlasma.cad.aero to store the validation"
    assert r["all_pass"], [c for c in r["cases"] if not c["pass"]]


def test_small_aircraft_trims_and_is_stable():
    wing = [dict(y=0.0, x_le=100.0, chord=300.0, z=0.0, thick=0.12, camber=0.02), dict(y=900.0, x_le=100.0, chord=250.0, z=0.0, thick=0.10, camber=0.02)]
    tail = [(0.0, -400.0, 160.0, 0.09), (300.0, -420.0, 120.0, 0.09)]
    cg = (60.0, 0.0, 0.0)
    r = aero.cross_check(wing, tail, None, cg, 8.0, 24.0, 0.0, (0.0, 0.0))
    assert r["lattice"]["static_margin_mac"] > 0.0
    assert abs(r["trim"]["CL"] - r["trim"]["CL_target"]) < 1e-3
    assert abs(r["trim"]["residual_pitching_moment"]) < 1e-3
