"""The window's simulations, charts and progress. Simulation only, nothing built. Deterministic, CPU only.

The stress runs are judged against closed forms: F/A + M c/I on the clamp's spine, the Lame thick-wall cylinder, and a simply supported round bar
(the same formulas the generators cite). The tolerances are MY CHOICE, set from a mesh refinement check on 1 Jan 2027."""
import importlib.util
import json
import math
import os
import struct
import threading
import time
import urllib.request

import pytest

pytest.importorskip("build123d")

from phlasma.app import charts, nearest, progress, runs, server, sims  # noqa: E402
from phlasma.cad import verify as VF  # noqa: E402
from phlasma.cad.verbs import VERBS  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

CLAMP = {"opening_mm": 80, "throat_mm": 60, "force_n": 2000, "hand_torque_nm": 5, "a_mm": [14, 14], "t_mm": [12.5, 12.5]}      # a held frame that is too narrow: its spine fails


@pytest.fixture
def make(tmp_path, monkeypatch):
    """run a generator without the sealed record (slow, and not what is tested here), keeping the stage files the charts read"""
    from phlasma.cad import design as DS, lifecycle as LC

    def quick(man, out, log, **k):
        w, st = os.path.join(out, "work"), man["stages"]
        os.makedirs(w, exist_ok=True)
        if st.get("section"):
            mech, _ = DS.build_design(json.load(open(os.path.join(man["_dir"], man["design"]))), man.get("params"))
            json.dump([LC.section_check(s, mech, mech._design_names) for s in st["section"]], open(os.path.join(w, "section.json"), "w"), default=float)
        if st.get("formulas"):
            json.dump(LC.eval_formulas(st["formulas"], DS.build_design(json.load(open(os.path.join(man["_dir"], man["design"]))), man.get("params"))[0]._design_names if man.get("design") else {}), open(os.path.join(w, "formulas.json"), "w"), default=float)
        if st.get("fatigue"):
            json.dump([LC.fatigue_check(s) for s in st["fatigue"]], open(os.path.join(w, "fatigue.json"), "w"), default=float)
        ok = all(r["pass"] for r in (runs._read(os.path.join(w, "section.json")) or []))
        return {"checks": {"no_requirement_failed": {"pass": ok}, "sealed_and_accepted": {"pass": True}}, "metrics": {"record_status": "not sealed in this test"}, "outputs": {}}
    monkeypatch.setattr(VF, "verify", quick)
    monkeypatch.setenv("PHLASMA_APP_STRICT", "1")

    def go(verb, job):
        root, lines = str(tmp_path / verb), []
        out = os.path.join(root, "out")
        os.makedirs(out, exist_ok=True)
        try:
            VERBS[verb]({**job, "_dir": out}, out, lambda ev, lvl="info", **kw: lines.append(json.dumps({"ev": ev, **kw}, default=str)))
        except BadJob as e:          # a clamp that fails is refused, and looked at through the design it leaves (nearest.py)
            assert nearest.make(root, verb, job, {"status": "bad_job", "error": str(e)}), e
        return nearest.folder(root), lines
    return go


def needs_mesher():
    """without importing it: on macOS Netgen can't be loaded beside build123d, and the app never does"""
    if importlib.util.find_spec("netgen") is None:
        pytest.skip("no netgen")


def glb_attributes(path):
    b = open(path, "rb").read()
    j = json.loads(b[20:20 + struct.unpack("<I", b[12:16])[0]])
    return {k: j["accessors"][i] for k, i in j["meshes"][0]["primitives"][0]["attributes"].items()}


def test_clamp_frame_stress_matches_the_beam_formula(make, tmp_path):
    needs_mesher()
    out, _ = make("clamp", CLAMP)
    path = str(tmp_path / "frame.glb")
    s = sims.solve("clamp", "frame-stress", CLAMP, out, path)
    hand = 2000 / (14 * 12.5) + 6 * 2000 * (60 + 7) / (12.5 * 14 ** 2)
    assert s["compare"]["formula"] == pytest.approx(hand)
    assert s["compare"]["ratio"] == pytest.approx(1.0, abs=0.02)
    assert s["max_mpa"] > s["yield_mpa"] and "stays bent" in s["note"]
    K = (1 / math.log(3.5) - 0.4) / (6 * (0.9 - 1 / math.log(3.5)) * 0.4)                     # Winkler, a corner of radius 0.4 a in an arm of depth a
    assert s["corner"]["formula"] == pytest.approx(2000 / (14 * 12.5) + K * 6 * 2000 * 67 / (12.5 * 14 ** 2), rel=1e-4)
    assert 0.75 < s["corner"]["simulated"] / s["corner"]["formula"] < 1.0          # the record's corner row is on the safe side of the simulation
    assert [c["id"] for c in s["cases"]] == ["asked", "hand"] and s["cases"][1]["scale"] == pytest.approx(5000 / (0.2 * 8) / 2000, abs=1e-3)          # an M8 from 5 N m: 3125 N
    assert not s["cases"][1]["holds"] and s["governs"]["mpa"] == pytest.approx(s["corner"]["formula"], abs=0.01) and s["governs"]["from"] == "check"          # the harsher number stands for the corner
    assert s["disp"]["value"] < s["max_disp_mm"]          # how far the jaws open at the screw, not how far the frame's far corner moves
    at = glb_attributes(path)
    assert at["_VON_MISES"]["type"] == "SCALAR" and at["_DISP"]["type"] == "VEC3" and at["_VON_MISES"]["count"] == at["POSITION"]["count"]
    import trimesh
    m = trimesh.load(path, force="mesh", process=True, merge_norm=True)
    assert m.bounds[0] == pytest.approx([0, 0, 0], abs=1e-3) and m.bounds[1] == pytest.approx([88, 118, 12.5], abs=1e-3)      # whole part, own frame, mm
    m.merge_vertices(merge_norm=True, merge_tex=True)
    assert m.volume == pytest.approx(12.5 * (14 * 118 + 2 * 74 * 14 - 4 * (1 - math.pi / 4) * 5.6 ** 2) - math.pi * 3.4 ** 2 * 14, rel=0.005)      # closed and facing outwards, less the 6.8 mm hole for M8 and six outside corners, plus two inside ones


def test_tube_and_cap(make, tmp_path):
    needs_mesher()
    job = {"pressure_mpa": 1, "inner_diameter_mm": 60, "length_mm": 150}
    out, _ = make("pressure_vessel", job)
    assert sims.solve("pressure_vessel", "tube-stress", job, out, str(tmp_path / "t.glb"))["compare"]["ratio"] == pytest.approx(1.0, abs=0.02)
    cap = sims.solve("pressure_vessel", "cap-stress", job, out, str(tmp_path / "c.glb"))
    assert 0.88 < cap["compare"]["ratio"] < 1.0             # the rim outside the bolts stiffens the real cap; the formula leaves it out


def test_shaft_bends_as_a_beam(make, tmp_path):
    needs_mesher()
    job = {"radial_load_n": 800, "span_mm": 120, "rpm": 1500, "required_life_h": 20000, "torque_nm": 4}
    out, _ = make("shaft_bearing", job)
    s = sims.solve("shaft_bearing", "shaft-stress", job, out, str(tmp_path / "s.glb"))
    spread = 800 * 8.5 / 6 / 24000                          # the load covers half a diameter (8.5 mm) instead of a point
    assert s["compare"]["ratio"] == pytest.approx(1 - spread, abs=0.02)
    assert s["compare_disp"]["ratio"] == pytest.approx(1.0, abs=0.05)


@pytest.mark.parametrize("verb,job", [
    ("spring", {"force_n": 40, "deflection_mm": 15, "max_od_mm": 20}), ("pressure_vessel", {"pressure_mpa": 1, "inner_diameter_mm": 60, "length_mm": 150}),
    ("shaft_bearing", {"radial_load_n": 800, "span_mm": 120, "rpm": 1500, "required_life_h": 20000, "torque_nm": 4, "load_position": 0.3}), ("screw_jack", {"load_n": 500, "stroke_mm": 150, "speed_mm_s": 5}),
    ("spur_gear", {"torque_nm": 5, "pinion_rpm": 600, "ratio": 3}), ("shaft_key", {"shaft_diameter_mm": 25, "torque_nm": 60, "hub_length_mm": 40}), ("clamp", CLAMP)])
def test_charts_pass_through_the_recorded_point(make, verb, job):
    out, lines = make(verb, job)
    got = charts.build(verb, job, out)                      # PHLASMA_APP_STRICT: a curve that misses the recorded number raises
    assert 1 <= len(got) <= 2
    for c in got:
        json.dumps(c, allow_nan=False)
        assert c["limit"]["good"] in ("above", "below", "near") and c["point"]["label"]
        assert all(len(s["values"]) == len(c["x"]["values"]) for s in c["series"])
        assert c["x"]["values"][0] <= c["point"]["x"] <= c["x"]["values"][-1]
        r = c["point"]["y"] / c["limit"]["value"]
        assert c["limit"]["good"] == "near" or ("what's needed" in c["point"]["label"] and c["limit"]["met"] is (r >= 0.9999 if c["limit"]["good"] == "above" else r <= 1.0001))      # one scale, here as in the checks
    if verb != "clamp":
        assert all(c["point"]["y"] <= c["limit"]["value"] * (1 + 1e-9) for c in got if c["limit"]["good"] == "below")
    else:
        assert "inside corners" in got[0]["title"] and got[0]["point"]["y"] < got[0]["limit"]["value"]      # the chart shows the check that fails
    assert any(progress.Progress(verb).feed(x) for x in lines)


def test_the_motors_are_charted_by_what_limits_them(tmp_path, monkeypatch):
    """heat at 1.32x what its check asks (95 degrees over the room, where it warms up 72) and torque at 29x: the chart is the heat, through the recorded temperature; with torque closer, or two unlike motors, it is not one shared heat chart"""
    from phlasma.cad.lifecycle import thermal_check
    monkeypatch.setenv("PHLASMA_APP_STRICT", "1")
    work = tmp_path / "verify" / "work"
    work.mkdir(parents=True)
    amps, motor = 1.54, "17HS19-2004S1"
    hot = [thermal_check({"name": f"{a} motor winding at {amps} A", "kind": "motor_winding", "motor": motor, "current_a": amps, "ambient_c": 35}) for a in "xy"]

    def drives(margin):
        return [{"name": f"{a}_axis", "motor": motor, "run_current_a": amps, "motor_rpm_max": 450.0, "required_nm_max": {"nut": 0.0065}, "margin": m, "required_margin": 1.5} for a, m in zip("xy", margin)]
    (tmp_path / "stage.json").write_text("{\"ok\": true}")
    (work / "thermal.json").write_text(json.dumps(hot))
    (work / "drives.json").write_text(json.dumps(drives((44.0, 29.0))))
    c, = charts.build("stage", {}, str(tmp_path))
    assert c["id"] == "heat" and c["limit"]["value"] == 130 and c["limit"]["met"] is True and c["point"]["y"] == pytest.approx(hot[0]["value"], rel=1e-4) and "1.32" in c["point"]["label"] and "19\u00d7" in c["note"]
    (work / "drives.json").write_text(json.dumps(drives((1.6, 29.0))))
    assert [c["id"] for c in charts.build("stage", {}, str(tmp_path))] == ["motor-x", "heat-y"]


def test_a_refused_clamp_still_has_the_chart_that_says_why():
    c, = charts.build("clamp", {"opening_mm": 80, "throat_mm": 60, "force_n": 5000, "hand_torque_nm": 5}, "/nonexistent")
    assert c["point"]["y"] < c["limit"]["value"] == 5000 and [s["label"] for s in c["series"]] == ["M8 screw", "M10 screw", "M12 screw"]


def test_progress_reads_as_plain_english():
    p = progress.Progress("clamp")
    e = p.feed(json.dumps({"ev": "search", "tried": 43, "calls": 40, "planned": 160, "params": {"a": 20.0, "t": 13.0}, "mass_kg": 0.25, "passes": False, "best": {"a": 23.0, "t": 12.5}, "best_mass_kg": 0.262}))
    assert (e["stage"], e["pct"], e["detail"]) == ("Trying frame sizes", 25, "43 tried, lightest passing 262 g")
    assert e["best"] == {"set": {"a_mm": 23.0, "t_mm": 12.5}, "mass_g": 262.0} and e["current"]["passes"] is False
    assert p.feed(json.dumps({"ev": "verify_stage", "stage": "clash"}))["stage"] == "Checking collisions through the travel"
    assert p.feed(json.dumps({"ev": "verify_stage", "stage": "seal", "rows": 17}))["stage"] == "Writing up the checks"
    assert p.feed("not json") is None and p.feed('{"ev": "sketch"}') is None


def _finished(tmp_path, monkeypatch):
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path))
    rid, root = runs.new_run("cad", "clamp", CLAMP)
    os.makedirs(os.path.join(root, "view"))
    runs._write(os.path.join(root, "view", "view.json"), {"id": rid, "verb": "clamp", "status": "verified", "headline": "", "sims": sims.pending("clamp", [{"id": "frame"}])})
    runs.set_state(root, state="done")
    return rid, root


def test_done_does_not_wait_for_the_simulation(tmp_path, monkeypatch):
    rid, root = _finished(tmp_path, monkeypatch)
    s = server.Server(("127.0.0.1", 0), workers=1)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        r = urllib.request.urlopen(f"http://127.0.0.1:{s.server_address[1]}/api/runs/{rid}/events", timeout=20)
        seen = []
        for line in r:
            if line.startswith(b"event:"):
                seen.append(line.split()[1].decode())
                if seen[-1] == "done":                      # only now does the simulation land
                    sims._put(root, {"id": "frame-stress", "kind": "stress", "title": "", "part": "frame", "state": "done"})
        assert seen == ["state", "done", "sim", "end"]
    finally:
        s.close()


def test_a_lost_simulation_is_not_running_for_ever(tmp_path, monkeypatch):
    _, root = _finished(tmp_path, monkeypatch)
    v = runs._read(os.path.join(root, "view", "view.json"))
    assert sims.live(sims.settle(v))
    v["sims"][0]["started"] = time.time() - sims.STALE_S - 1
    assert not sims.live(sims.settle(v)) and v["sims"][0]["state"] == "failed" and v["status"] == "verified"


def test_a_simulation_that_breaks_never_touches_the_verdict(tmp_path, monkeypatch):
    _, root = _finished(tmp_path, monkeypatch)
    v = runs._read(os.path.join(root, "view", "view.json"))
    runs._write(os.path.join(root, "view", "view.json"), {**v, "parts": [{"id": "frame"}]})
    sims.stress(root)                                       # there is no run folder to read
    v = runs._read(os.path.join(root, "view", "view.json"))
    assert v["status"] == "verified" and v["sims"][0]["state"] == "failed" and math.isclose(len(v["sims"]), 1)
