"""planted mistakes from Stinger: a weak indexing motor and a screw shorter than the plate."""
from phlasma.cad.buildable import check
from phlasma.cad.drive import motor_margin, motor_ok, screw_engagement, screw_ok


def test_weak_indexing_motor_fails():
    assert not motor_ok(0.59, 2.0, 1.0, need_nm=0.55)
    assert motor_ok(0.59, 2.0, 1.4, need_nm=0.19)
    assert motor_margin(0.59, 2.0, 3.0, need_nm=0.59) == 1.0


def test_screw_shorter_than_plate_fails():
    assert screw_engagement(10, 12.7) < 0
    assert not screw_ok(10, 12.7, 3)
    assert screw_ok(16, 12.7, 3)


def test_buildable_job_fails_a_weak_drive():
    weak = {"name": "index", "holding_nm": 0.59, "rated_a": 2.0, "run_a": 1.0, "need_nm": 0.55}
    strong = dict(weak, name="geared", holding_nm=1.68, rated_a=1.68, run_a=1.2, need_nm=0.45)
    rep = check({"drives": [weak, strong, {"name": "blank"}]})
    assert rep["failed"] == ["index", "blank"] and not rep["ready"]
    assert check({"drives": [strong]})["ready"]
