"""A load held for a limited time may exceed the rated torque (first-order winding heating); without peak_nm and hold_s nothing changes."""
import copy
from phlasma.cad import judge as J


def test_short_hold_allows_more_than_rated_but_never_more_than_peak():
    c = copy.deepcopy(J.Calibration())
    c.d["params"]["drive.holding_tolerance"].update(mean=1.0, sd=1e-9); c.d["params"]["drive.need_error"].update(mean=0.0, sd=1e-9); c.d["params"]["drive.thermal_tau_s"].update(mean=300.0, sd=1e-9)
    base = {"name": "m", "holding_nm": 20.0, "rated_a": 1, "run_a": 1}
    assert not J.drive_judge(dict(base, need_nm=30.0), c)["pass_"]                                 # rated only: 30 > 20
    assert J.drive_judge(dict(base, need_nm=30.0, peak_nm=40.0, hold_s=60.0), c)["pass_"]          # held 1 min: heating allows it
    assert not J.drive_judge(dict(base, need_nm=45.0, peak_nm=40.0, hold_s=60.0), c)["pass_"]      # never above the datasheet peak
    assert not J.drive_judge(dict(base, need_nm=30.0, peak_nm=40.0, hold_s=3600.0), c)["pass_"]    # held an hour: back to rated
