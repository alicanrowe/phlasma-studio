"""Metamorphic properties of the checks behind `phlasma verify`, with hypothesis: the truth is not needed, only how the verdict must move.
  more load never turns a fail into a pass; a thinner or smaller part is never stronger; the sign of a load that has no sign does not matter; a consistent change of unit gives the same verdict;
  and a record's rows always agree with the numbers printed in them. Plus one direct test for each refusal added with them. Simulation only, nothing built."""
import copy
import json
import math
import os

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import given, settings, strategies as st  # noqa: E402

from phlasma.cad import gdt as GD, lifecycle as LC, verify as V  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

S = settings(max_examples=150, deadline=None, derandomize=True)
load, more = st.floats(1, 1e5), st.floats(1.0, 20.0)
NOP = lambda *a, **k: None


def fat(area=100.0, d=11.28, lo=-1.0, hi=1.0, **kw):
    return LC.fatigue_check({"name": "r", "sut_mpa": 600, "sy_mpa": 400, "area_mm2": area, "diameter_mm": d, "required_n": 1.5, "loads": [{"max_n": hi, "min_n": lo, "cycles": 1e6}], **kw})


@S
@given(hi=load, ratio=st.floats(-1, 1), k=more, crit=st.sampled_from(["goodman", "gerber", "soderberg"]), loading=st.sampled_from(["axial", "bending", "torsion"]), sign=st.sampled_from([1, -1]))
def test_fatigue_more_load_or_less_section_never_helps(hi, ratio, k, crit, loading, sign):
    lo, hi = sorted((sign * hi, sign * hi * ratio))
    a = fat(lo=lo, hi=hi, criterion=crit, loading=loading)
    b = fat(lo=lo * k, hi=hi * k, criterion=crit, loading=loading)
    c = fat(area=100.0 / k, lo=lo, hi=hi, criterion=crit, loading=loading)
    for x in (b, c):
        assert x["min_safety_factor"] <= a["min_safety_factor"] * (1 + 1e-9) and not (x["pass"] and not a["pass"])


@S
@given(amp=load, mean=st.floats(0, 1e5), shift=st.floats(0, 1e5))
def test_fatigue_mean_stress_never_helps(amp, mean, shift):
    """the same swing about a higher tensile mean is worse, and about a compressive mean it is no better than about zero"""
    a, b, c, z = (fat(lo=m - amp, hi=m + amp)["min_safety_factor"] for m in (mean, mean + shift, -mean, 0.0))
    assert b <= a * (1 + 1e-9) and c <= z * (1 + 1e-9)


@S
@given(F=load, k=more, u=st.sampled_from([1e-3, 1e3]))
def test_fatigue_units(F, k, u):
    """N, mm2, MPa to (say) kN, mm2, GPa: area and force scale alike, so the verdict is the same"""
    a, b = fat(lo=0, hi=F), fat(area=100 * k, lo=0, hi=F * k)
    assert a["min_safety_factor"] == pytest.approx(b["min_safety_factor"]) and a["pass"] == b["pass"]


BOLT = {"name": "b", "d_mm": 10.0, "pitch_mm": 1.5, "grade_sp_mpa": 600.0, "grade_sy_mpa": 640.0, "grip_mm": 20.0, "torque_nm": 30.0}


@S
@given(FA=st.floats(0, 4e4), Q=st.floats(-5e3, 5e3), k=more, sc=st.floats(1.0, 2.5), dsc=st.floats(0, 1))
def test_bolt_more_load_or_more_scatter_never_helps(FA, Q, k, sc, dsc):
    a = LC.bolted_joint({**BOLT, "axial_n": FA, "shear_n": Q, "tightening_scatter": sc})
    for w in ({"axial_n": FA * k, "shear_n": Q, "tightening_scatter": sc}, {"axial_n": FA, "shear_n": Q * k, "tightening_scatter": sc}, {"axial_n": FA, "shear_n": Q, "tightening_scatter": sc + dsc}):
        b = LC.bolted_joint({**BOLT, **w})
        assert all(b["rows"][r]["value"] <= a["rows"][r]["value"] * (1 + 1e-9) for r in a["rows"]) and not (b["pass"] and not a["pass"])
    assert LC.bolted_joint({**BOLT, "axial_n": FA, "shear_n": -Q, "tightening_scatter": sc})["rows"] == a["rows"]


@S
@given(Fr=st.floats(1, 5e4), Fa=st.floats(0, 5e4), k=more, kind=st.sampled_from(["ball", "roller"]), rpm=st.floats(1, 2e4))
def test_bearing_more_load_or_speed_never_helps(Fr, Fa, k, kind, rpm):
    f = lambda r, a, n: LC.bearing_life({"name": "b", "kind": kind, "C_n": 1e4, "C0_n": 5e3, "Fr_n": r, "Fa_n": a, "X": 0.56, "Y": 1.5, "X0": 0.6, "Y0": 0.5, "rpm": n, "required_h": 1000})
    a = f(Fr, Fa, rpm)
    for b in (f(Fr * k, Fa, rpm), f(Fr, Fa * k, rpm), f(Fr, Fa, rpm * k)):
        assert b["L10h"] <= a["L10h"] * (1 + 1e-9) and b["static_factor"] <= a["static_factor"] * (1 + 1e-9) and not (b["pass"] and not a["pass"])


@S
@given(dT=st.floats(-500, 500), k=more)
def test_restrained_stress_has_no_sign_and_grows(dT, k):
    f = lambda t: LC.thermal_check({"name": "t", "kind": "restrained", "E_mpa": 2e5, "alpha": 1.2e-5, "dT_k": t, "limit_mpa": 200})
    assert f(dT)["value"] == f(-dT)["value"] and f(dT * k)["value"] >= f(dT)["value"] * (1 - 1e-12)


@S
@given(tols=st.lists(st.floats(0, 1), min_size=1, max_size=6), noms=st.lists(st.floats(-5, 5), min_size=6, max_size=6), extra=st.floats(0, 1), u=st.sampled_from([1 / 25.4, 10.0]))
def test_chain_looser_tolerance_never_helps_and_units_do_not_matter(tols, noms, extra, u):
    def f(ts, s=1.0):
        return GD.chain_stack({"name": "c", "limit": 1.0 * s, "min_gap": -2.0 * s, "max_gap": 3.0 * s, "links": [{"name": str(i), "nominal": n * s, "tol": t * s, "sign": 1} for i, (t, n) in enumerate(zip(ts, noms))]})
    a, b, c = f(tols), f([tols[0] + extra] + tols[1:]), f(tols, u)
    assert b["worst_case"] >= a["worst_case"] and not (b["pass"] and not a["pass"]) and a["rss"] <= a["worst_case"] + 1e-12
    edge = min(abs(a["worst_case"] - 1), abs(a["gap_range_worst"][0] + 2), abs(a["gap_range_worst"][1] - 3))
    assert edge < 1e-9 or a["pass"] == c["pass"]


# ------------------------------------------------------------------ the record
def _verify(man, tmp):
    return V.verify({"name": "t", "no_cache": True, "_dir": str(tmp), **man}, os.path.join(tmp, "o"), NOP)


def test_record_rows_agree_with_their_numbers_and_name_their_defaults(tmp_path):
    for m in ("skfem", "pyamg"):
        pytest.importorskip(m)
    man = {"stages": {"fatigue": [{"name": "low", "sut_mpa": 600, "area_mm2": 100, "loads": [{"max_n": 1000, "min_n": -1000}]},
                                  {"name": "yields", "material": "304_annealed", "area_mm2": 100, "loads": [{"max_n": 25500, "min_n": 24500}]}],
                      "bearing": [{"name": "b", "C_n": 9950.0, "Fr_n": 100, "rpm": 10, "required_h": 10}],
                      "tolerance": [{"name": "gap", "limit": 1.0, "min_gap": 0.25, "links": [{"name": "a", "nominal": 0.3, "tol": 0.2}]}]}}
    r = _verify(man, tmp_path)
    rec = json.load(open(os.path.join(tmp_path, "o", "work", "evidence_record.json")))
    for q in rec["requirements"]:
        v = q["result"]
        assert ((v["value"] <= v["limit"]) if v["op"] == "<=" else (v["value"] >= v["limit"])) == (q["status"] == "verified_imported"), q
    failed = [q["text"] for q in rec["requirements"] if q["status"] == "failed"]
    assert len(failed) == 2 and any("another limit" in t for t in failed) and any("smallest gap 0.100" in t for t in failed)
    txt = open(r["outputs"]["explain"]).read()
    for word in ("finish = machined", "first-cycle yield not checked", "static rating (denting at low speed) not checked"):
        assert word in txt, word


@pytest.mark.parametrize("man,word", [
    ({"stages": {"clash": {"n": 3}, "statics": {"rating": {"j": 1}}}}, "ratings"), ({"stages": {"drives": [{"name": "x", "motor": {"name": "m", "current": 1}}]}}, "current_a"),
    ({"stages": {"thermal": "yes"}}, "not a list"), ({"stages": {"fatigue": ["rod"]}}, "must be an object"), ({"stages": {"bolted": [{**BOLT, "torque_nm": float("nan")}]}}, "nan"),
    ({"stages": {"fatigue": [{"name": "r", "sut_mpa": 600, "area_mm2": 1, "kt": 2.0, "loads": [{"max_n": 1, "min_n": 0}]}]}}, "q between 0 and 1"),
    ({"stages": {"fatigue": [{"name": "r", "sut_mpa": 600, "area_mm2": 1, "loads": [{"max_n": 1, "min_n": 0, "cycles": 5}, {"max_n": 1, "min_n": 0}]}]}}, "cycle count"),
    ({"stages": {"run": [{"module": "cad", "verb": "nope", "job": "x.json"}]}}, "no verb"), ({"stages": {"tolerance": {"name": "t", "tol": {"j": 1}, "points": []}}}, "links")])
def test_bad_manifests_are_refused_by_name(man, word, tmp_path):
    for m in ("skfem", "pyamg"):
        pytest.importorskip(m)
    json.dump({}, open(tmp_path / "x.json", "w"))
    if set(man["stages"]) & {"clash", "drives"}:
        (tmp_path / "m.py").write_text("raise SystemExit('the model must not be built for a manifest that is refused')")
        man = {**man, "model": "m.py"}
    with pytest.raises(BadJob, match=word):
        _verify(man, tmp_path)


def test_a_corrupt_cache_entry_leaves_nothing_behind(tmp_path):
    rows, files, summ = [], [], {}
    work = tmp_path / "o" / "work"
    os.makedirs(work)
    ck = V._StageCache({"cache_dir": str(tmp_path / "c")}, str(tmp_path), str(work), rows, files, summ)
    path = ck._path("clash", {})[1]
    os.makedirs(tmp_path / "c", exist_ok=True)
    json.dump({"rows": [{"id": "R1", "text": "x", "verify": {}}], "files": {}}, open(path, "w"))           # no file_names: cut short
    assert ck.load("clash", {}) is False and rows == [] and files == [] and summ == {}


def test_winding_is_checked_at_the_current_the_drive_uses():
    """17HS19 at 1.4 A reaches 94.5 C, at 1.8 A 133.4 C (class B is 130 C): checking 1.4 A while the drive takes its torque at 1.8 A hid that"""
    f = lambda i: LC.thermal_check({"name": "w", "kind": "motor_winding", "motor": "17HS19-2004S1", "current_a": i, "ambient_c": 35})
    assert f(1.4)["pass"] and not f(1.8)["pass"] and (f(1.8)["value"] - 35) == pytest.approx((f(1.4)["value"] - 35) * (1.8 / 1.4) ** 2)


def test_assure_finds_a_number_that_contradicts_its_status_in_both_verifiers(tmp_path):
    import subprocess
    from phlasma.assure import verify as AV
    path = os.path.join(os.path.dirname(__file__), "..", "examples", "mech", "stinger_r13.sealed_record.json")
    rec = json.load(open(path))
    text = "every imported number agrees with its own verdict"
    row = next(r for r in rec["requirements"] if r["status"] == "verified_imported")
    t = copy.deepcopy(rec)
    q = next(r for r in t["requirements"] if r["id"] == row["id"])["result"]
    q["value"] = q["limit"] * 2 + 1 if q["op"] == "<=" else q["limit"] / 2 - 1
    for r, want in ((rec, True), (t, False)):
        assert [f["ok"] for f in AV.verify(r, None) if f["text"] == text] == [want]
        b = os.environ.get("PHLASMA_VERIFY_BIN")
        if b:
            p = tmp_path / "r.json"
            p.write_text(json.dumps(r))
            out = json.loads(subprocess.run([b, "verify", str(p), "--json", "--no-base"], capture_output=True, text=True).stdout)
            assert [f["ok"] for f in out if f["text"] == text] == [want]
    assert math.isfinite(q["value"])


def test_ramp_torque_is_checked_at_full_speed(monkeypatch):
    """a long move has no sample between rest and full speed, so the ramp's torque used to be compared with the motor's torque at a standstill only"""
    from phlasma.cad import drives as DR, mates as MT, vendor as V
    acc, vmax, dist, T = 2000.0, 40.0, 400.0, 400 / 40 + 40 / 2000
    rows = []
    for i in range(19):
        t = T * i / 18
        ph = "accel" if t < 0.02 else "decel" if t > T - 0.02 else "cruise"
        rows.append({"t": t, "phase": ph, "value": min(vmax * max(t - 0.01, 0), dist), "tau": 60.0 if ph == "accel" else 1.0})
    monkeypatch.setattr(MT, "drive_effort", lambda *a, **k: {"rows": rows, "peak_tau": 60.0, "peak_phase": "accel", "duration_s": T})
    r = DR.check_drive(None, {"joint": "x", "profile": {"from": 0, "to": dist, "accel": acc, "vmax": vmax}, "motor": {"name": "17HS19-2004S1", "current_a": 2.2},
                              "transmission": {"kind": "screw", "lead_mm": 2.0, "pitch_dia_mm": 7.0, "mu": [0.15], "moving_mass_kg": 1.0}})
    need = r["required_nm_max"]["nut_mu_0.15"]
    assert r["motor_rpm_max"] == 1200 and r["margin_exact"] == pytest.approx(V.pullout_nm("17HS19-2004S1", 1200, 2.2) / need, rel=2e-3)
