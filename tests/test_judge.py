"""physics is the judge: a simulated verdict decides, old rules only warn, a real-world mismatch moves a parameter."""
import json, shutil
import ezdxf
import pytest
from shapely.geometry import Point, Polygon

from phlasma.cad import buildable as B, judge as J

INDEX = {"name": "index", "holding_nm": 0.59, "rated_a": 2.0, "run_a": 1.0, "need_nm": 0.55}
GEARED = {"name": "geared", "holding_nm": 1.68, "rated_a": 1.68, "run_a": 1.2, "need_nm": 0.45}


@pytest.fixture
def cal(tmp_path):
    p = tmp_path / "cal.json"
    shutil.copy(J.CALIB, p)
    return J.Calibration(str(p))


def test_stinger_drives_same_verdicts_as_the_rules(cal):
    """reproducible: the weak indexing motor fails and the geared one passes, by simulation and by the old rule"""
    assert not J.drive_judge(INDEX, cal)["pass_"] and not B.check_drive(INDEX)["pass"]
    assert J.drive_judge(GEARED, cal)["pass_"] and B.check_drive(GEARED)["pass"]


def test_margin_comes_from_uncertainty_not_from_a_rule(cal):
    d = dict(GEARED, need_nm=0.62)          # margin 1.94: the 2 x rule fails it; the simulator says it is fine
    assert not B.check_drive(d)["pass"] and J.drive_judge(d, cal)["pass_"]
    cal.d["params"]["drive.need_error"]["sd"] = 0.8   # same drive, but we no longer trust the hand calculation
    assert not J.drive_judge(d, cal)["pass_"]


def test_dynamic_move_stalls_when_too_fast(cal):
    mv = {"inertia_kgm2": 2e-4, "angle_deg": 60, "time_s": 0.25, "friction_nm": 0.15, "gravity_nm": 0.1}
    d = {"name": "m", "holding_nm": 1.68, "rated_a": 1.68, "run_a": 1.68, "move": mv}
    assert J.drive_judge(d, cal)["pass_"]
    assert not J.drive_judge(dict(d, move=dict(mv, time_s=0.01)), cal)["pass_"]      # same motor, 25x quicker move: inertia stalls it


def test_calibration_changes_the_verdict_without_a_new_rule(cal):
    d = {"name": "m", "holding_nm": 1.2, "rated_a": 1.2, "run_a": 1.2,
         "move": {"inertia_kgm2": 1e-4, "angle_deg": 45, "time_s": 0.3, "friction_nm": 0.2}}
    assert J.drive_judge(d, cal)["pass_"]
    for _ in range(3):   # three bench measurements: the real friction is about 8x the figure we were given
        cal.update("drive.coulomb_friction", 8.0, 0.3, "bench: stalled with a held 1.0 N*m brake load", save=False)
    r = J.drive_judge(d, cal)
    assert not r["pass_"] and r["assumed_not_measured"] == ["drive.holding_tolerance"]   # friction is now measured


def test_plate_stress_decides(cal):
    poly = Polygon([(0, 0), (100, 0), (100, 80), (0, 80)]).difference(Point(30, 40).buffer(10))
    args = ([{"edge": "x_min"}], [{"at": [100, 40], "r": 3, "force": [0, -1500]}])
    thick = J.plate_judge(poly, 6.35, "6061", *args, cal)
    thin = J.plate_judge(poly, 0.5, "6061", *args, cal)
    assert thick["pass_"] and not thin["pass_"]
    assert thin["peak_vm_MPa"] > 10 * thick["peak_vm_MPa"] * 0.9    # stress ~ 1 / thickness
    beam = 6 * 1500 * 100 / (6.35 * 80 ** 2)                        # closed-form cantilever, no hole
    assert beam < thick["peak_vm_MPa"] < 1.6 * beam


def test_rules_only_warn(tmp_path, cal):
    d = ezdxf.new(units=4); m = d.modelspace()          # 4 = mm; the default is metres, which buildable rejects
    m.add_lwpolyline([(0, 0), (100, 0), (100, 80), (0, 80)], close=True); m.add_circle((10.75, 40), 10); d.saveas(tmp_path / "p.dxf")
    job = {"flat": [{"file": "p.dxf", "material": "6061", "stock_in": 0.25}],
           "plates": [{"name": "p", "dxf": "p.dxf", "material": "6061", "stock_in": 0.25, "supports": [{"edge": "x_min"}],
                       "loads": [{"at": [100, 40], "r": 3, "force": [0, -200]}]}]}
    assert not B.check({"flat": job["flat"]}, base=str(tmp_path))["ready"]      # the old rule blocks (0.75 mm wall)
    r = J.judge(job, str(tmp_path), cal)
    assert r["pass"] and any("thinnest wall" in w["text"] for w in r["warnings"])        # now a warning; the simulation decides


def test_calibrate_verb_moves_the_parameter(tmp_path):
    from phlasma.cad.verbs import calibrate
    shutil.copy(J.CALIB, tmp_path / "c.json")
    out = calibrate({"_dir": str(tmp_path), "calibration": "c.json", "param": "drive.need_error", "value": 0.5, "sd": 0.1, "note": "test"}, str(tmp_path), lambda *a, **k: None)
    m = out["metrics"]
    assert m["mean"][1] > m["mean"][0] and m["sd"][1] < m["sd"][0]
    assert json.load(open(tmp_path / "c.json"))["params"]["drive.need_error"]["source"] == "measured"


def test_solvers_match_known_answers():
    from phlasma.cad import benchmarks
    bad = [r for r in benchmarks.run() if not r["pass"]]
    assert not bad, bad


def test_unconverged_mesh_fails_and_extra_uncertainty_can_fail(cal):
    poly = Polygon([(0, 0), (100, 0), (100, 80), (0, 80)]).difference(Point(30, 40).buffer(10))
    args = ([{"edge": "x_min"}], [{"at": [100, 40], "r": 3, "force": [0, -1500]}])
    ok = J.plate_judge(poly, 6.35, "6061", *args, cal)
    assert ok["converged"] and ok["pass_"]
    assert not J.plate_judge(poly, 6.35, "6061", *args, cal, converge_tol=1e-4)["pass_"]     # refuses to trust a moving answer
    assert not J.plate_judge(poly, 6.35, "6061", *args, cal, extra_uncertainty=5.0)["pass_"]  # a design that is mostly unknown


def test_override_is_recorded_not_needed(tmp_path, cal):
    d = ezdxf.new(units=4); m = d.modelspace()          # 4 = mm; the default is metres, which buildable rejects
    m.add_lwpolyline([(0, 0), (100, 0), (100, 80), (0, 80)], close=True); m.add_circle((10.75, 40), 10); d.saveas(tmp_path / "p.dxf")
    job = {"flat": [{"file": "p.dxf", "material": "6061", "stock_in": 0.25}],
           "overrides": [{"match": "thinnest wall", "by": "alican", "reason": "decorative flange, carries no load", "when": "2026-12-03"}],
           "plates": [{"name": "p", "dxf": "p.dxf", "material": "6061", "stock_in": 0.25, "supports": [{"edge": "x_min"}],
                       "loads": [{"at": [100, 40], "r": 3, "force": [0, -200]}]}]}
    r = J.judge(job, str(tmp_path), cal)
    assert r["pass"] and r["warnings"][0]["override"]["by"] == "alican"


def test_evidence_record_marks_gaps_and_failures(tmp_path, cal):
    from phlasma.cad import evidence as Ev
    job = {"design": {"name": "t", "revision": "r1"}, "requirements": [
        {"id": "A", "text": "motor", "verify": {"kind": "drive", "drive": GEARED}},
        {"id": "B", "text": "tilt", "verify": {"kind": "imported", "value": 0.02, "limit": 0.05, "op": "<=", "from": "stress model"}},
        {"id": "C", "text": "cradle", "verify": {"kind": "none", "why": "not analysed"}}]}
    r = Ev.build(job, str(tmp_path), cal)
    assert [q["status"] for q in r["requirements"]] == ["verified_simulated", "verified_imported", "unverified"]
    assert r["status"] == "not_fully_verified" and r["solver_benchmarks"]["pass_"]
    assert r["calibration"]["still_assumed"] and r["traceability"]["libraries"]["numpy"]
    job["requirements"][2]["verify"] = {"kind": "imported", "value": 0.2, "limit": 0.05, "op": "<=", "from": "x"}
    assert Ev.build(job, str(tmp_path), cal)["status"] == "failed"                  # a missed limit is failed, never hidden
    job["requirements"][2]["verify"] = {"kind": "imported", "value": 0.01, "limit": 0.05, "op": "<=", "from": "x"}
    assert Ev.build(job, str(tmp_path), cal)["status"] == "verified"
