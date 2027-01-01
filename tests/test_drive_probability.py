"""A drive that passes only at its nominal inputs must say so: the share of samples that keep the margin is written beside it. Simulation only."""
import json
import os

import pytest

from phlasma.cad import drives, vendor
from phlasma.core.jobs import BadJob

ROOT = os.path.join(os.path.dirname(__file__), "..")
TORQUE = vendor.pullout_nm("17HS19-2004S1", 60, 2.2)


def belt(monkeypatch, nominal_margin, unc, tau=0.0):
    """a belt drive whose torque is set to give this nominal margin; effort linear in the lumped mass, as the real one is"""
    r_m = 40.0 / (2 * 3.141592653589793) / 1000.0
    force = TORQUE / nominal_margin / r_m
    share = tau                                     # part of the force that comes from the mass, the rest is friction

    def effort(mech, j, prof, loads, fr, q0, n, parts, lumped, nodes):
        f = force * share * (lumped[0]["mass_kg"] if lumped else 0.0)
        return {"rows": [{"t": i, "value": i * 40.0, "tau": f, "inertial": f} for i in range(3)], "peak_tau": f}
    monkeypatch.setattr(drives.MT, "drive_effort", effort)
    return drives.check_drive(None, {"name": "d", "joint": "j", "profile": {"accel": 1}, "motor": {"name": "17HS19-2004S1", "current_a": 2.2}, "rotor_inertia_gcm2": 0,
                                     "lumped": [{"part": "p", "mass_kg": 1.0}], "transmission": {"kind": "belt", "travel_per_rev_mm": 40, "extra_force_n": [force * (1 - share)]}, "uncertainty": unc})


def test_planted_nominal_only_pass_is_a_warning_with_its_number(monkeypatch):
    """nominal 1.6x passes 1.5x, but the friction may be 0.8 to 1.8 times the guess: 1.6/f >= 1.5 holds for f <= 1.0667, so 26.7 % of the range, and 1.0x for f <= 1.6, 80 %"""
    r = belt(monkeypatch, 1.6, {"extra_force": [0.8, 1.8], "samples": 20000})
    p = r["probability"]
    assert r["pass"] and not p["ok"]
    assert p["p_required"] == pytest.approx(0.2667, abs=0.015) and p["p_no_stall"] == pytest.approx(0.80, abs=0.015)
    assert p["min"] == pytest.approx(1.6 / 1.8, rel=1e-3)
    assert f"{p['p_required']:.0%}" in r["warning"]


def test_a_margin_that_holds_gives_no_warning(monkeypatch):
    r = belt(monkeypatch, 3.0, {"extra_force": [0.8, 1.8]})
    assert r["pass"] and r["probability"]["ok"] and r["probability"]["p_required"] == 1.0 and "warning" not in r


def test_mass_range_scales_only_the_part_that_is_mass(monkeypatch):
    """half the force is mass: at mass x 1.2 the need is 1.1, never 1.2"""
    p = belt(monkeypatch, 2.0, {"mass": [1.2, 1.2]}, tau=0.5)["probability"]
    assert p["min"] == pytest.approx(2.0 / 1.1, rel=1e-6) == p["median"]


def test_motor_torque_range(monkeypatch):
    assert belt(monkeypatch, 2.0, {"motor_torque": [0.9, 0.9]})["probability"]["median"] == pytest.approx(1.8)


@pytest.mark.parametrize("bad", [{"mu": [0.1, 0.2]}, {"mass": [1.2, 0.9]}, {"extra_force": 1.5}, {"samples": 500}, {"efficiency": [0.5, 96]}, {"extra_force": [1, 2], "samples": 5}])
def test_a_range_that_cannot_be_used_is_refused(monkeypatch, bad):
    with pytest.raises(BadJob):
        belt(monkeypatch, 2.0, bad)


def test_the_record_and_the_report_carry_the_warning_also_from_the_cache(tmp_path):
    """the planted case through `cad verify` itself: the Stinger's Y drive with a stone friction of 2 to 3 times the guess"""
    pytest.importorskip("build123d")
    from phlasma.cad import verify as V
    d = os.path.join(ROOT, "examples", "mech", "stinger_r14")
    m = json.load(open(os.path.join(d, "stinger_r14.verify.json")))
    y = next(x for x in m["stages"]["drives"] if x["name"] == "ystage_stroke")
    y["uncertainty"] = {"extra_force": [2.0, 3.0]}
    bare = {**next(x for x in m["stages"]["drives"] if x["name"] == "geneva_crank"), "n": 2}
    bare.pop("uncertainty", None)
    m.update(_dir=d, stages={"drives": [y, bare]}, cache_dir=str(tmp_path / "cache"))
    for k in range(2):
        out = tmp_path / f"o{k}"
        r = V.verify(json.loads(json.dumps(m)), str(out), lambda *a, **kw: None)
        rows = json.load(open(r["outputs"]["sealed_record"]))["requirements"]
        assert r["checks"]["no_requirement_failed"]["pass"] and len(r["metrics"]["warnings"]) == 1 and "ystage_stroke" in r["metrics"]["warnings"][0]
        assert "WARNING" in rows[0]["plain"] and "WARNING" not in rows[1]["plain"] and "WARNING" not in rows[0]["text"]      # the text names the requirement: what_if compares two runs by it
        assert "may not hold" in (out / "explain.md").read_text()
        assert "NOMINAL ONLY" in json.dumps(rows[1]) and "NOMINAL ONLY" not in json.dumps(rows[0])


# ---------------------------------------------------------------- a load cell in the load path
def z_drive(monkeypatch, motor_a, **cell):
    monkeypatch.setattr(drives.MT, "drive_effort", lambda *a, **k: {"rows": [{"t": i, "value": i * 10.0, "tau": 50.0, "inertial": 0.0} for i in range(3)], "peak_tau": 50.0})
    return drives.check_drive(None, {"name": "lift", "joint": "j", "profile": {"accel": 1}, "motor": {"name": "17HS24-2104S", "current_a": motor_a}, "rotor_inertia_gcm2": 0,
                                     "transmission": {"kind": "screw", "lead_mm": 2, "pitch_dia_mm": 7, "mu": [0.1, 0.16]}, "load_cell": {"safe_overload_n": 588, "mu": 0.08, **cell}})


def test_planted_motor_that_can_break_its_load_cell_fails_with_the_number(monkeypatch):
    """by hand: 0.76 N m x 1.85 / 2.1 = 0.6695 N m; Tr8x2 at mu 0.08 needs 3.5 mm x tan(5.197 + 4.734 deg) = 0.6128 N mm per N, so 1093 N"""
    r = z_drive(monkeypatch, 1.85)
    assert not r["pass"] and r["margin"] > 1.5 and r["load_cell"]["jam_n"] == pytest.approx(1093, abs=3)
    assert "1093 N" in r["warning"] and "588 N" in r["warning"]


def test_a_named_backup_makes_it_a_warning_and_a_weak_motor_is_silent(monkeypatch):
    r = z_drive(monkeypatch, 1.85, backup="strap", start_current_a=1.0)
    assert r["pass"] and "strap" in r["warning"] and r["load_cell"]["jam_n_at_start_current"] == pytest.approx(591, abs=3)
    r = z_drive(monkeypatch, 0.9)
    assert r["pass"] and "warning" not in r and r["load_cell"]["ok"]


def test_a_load_cell_without_its_limit_or_arm_is_refused(monkeypatch):
    with pytest.raises(BadJob, match="safe_overload_n"):
        z_drive(monkeypatch, 1.0, safe_overload_n=0)
    with pytest.raises(BadJob, match="arm_mm"):
        drives.jam_force_n({"joint": "j", "motor": {"name": "23HS30-2804S"}, "transmission": {"kind": "worm", "ratio": 40}, "load_cell": {"safe_overload_n": 1}}, 1.0)
