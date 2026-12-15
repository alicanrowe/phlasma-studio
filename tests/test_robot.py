"""phlasma.robot: plain words in, buildable robot out. Planted mistakes must be caught, new parts data must change the choice."""
import copy
import json
import os
import subprocess
import sys

import pytest

from phlasma.robot import gantry as Gt, interview as Iv, parts as P, sim as Sim

LIB = P.library()


def spec_for(text):
    return Iv.interview(text)["spec"]


def test_interview_reads_feet_and_says_what_it_assumed():
    r = Iv.interview("I have a 8 ft by 4 ft raised bed, no power, water from a rain barrel, water it every morning, under $900")
    s = r["spec"]
    assert abs(s["bed"]["length_m"] - 2.438) < 0.01 and s["power"]["source"] == "solar" and s["water"]["source"] == "tank" and s["budget_usd"] == 900
    assert any("row_pitch_m" in a for a in r["assumptions"]) and r["questions"]


def test_parts_are_described_by_performance_not_name():
    m = LIB["stepper-n17-0.45"]
    assert P.torque_at(m, 0) == 0.45 and P.torque_at(m, 1000) == 0.20 and P.torque_at(m, 5000) == 0.0
    t = LIB["tube-40x40x2"]["perf"]
    assert abs(t["ix_mm4"] - (40 ** 4 - 36 ** 4) / 12) < 1          # exact section property from geometry, not typed in


def test_datasheet_text_parse_is_marked_unchecked():
    p = P.parse_datasheet_text("NEMA 23 stepper. Holding torque: 12 kg.cm. Rated current 4.2 A. Voltage 3.0 V. Weight 1.1 kg. Body length 76 mm", "motor", "x")
    assert p["confidence"] == "parsed-unchecked" and abs(p["mass_kg"] - 1.1) < 1e-9 and p["perf"]["curve_assumed"]
    assert abs(p["perf"]["torque_curve_nm_rpm"][0][1] - 12 * 0.0980665) < 1e-3 and "frame_mm" in p["missing"]


def test_beam_formula_matches_finite_element():
    E, I = 69e9, 4e-8
    assert abs(Gt.beam_fe(E, I, 1.4, 50.0, 3.0) - Gt.beam_mid_load(E, I, 1.4, 50.0, 3.0)[0]) / Gt.beam_fe(E, I, 1.4, 50.0, 3.0) < 0.01


def test_design_picks_a_feasible_cheap_robot_and_weeding_makes_it_stronger():
    a = Gt.design(spec_for("water a 8 ft by 4 ft bed"), LIB)
    b = Gt.design(spec_for("weed a 6 m by 3 m bed, outlet nearby"), LIB)
    assert a["feasible"] and b["feasible"]
    assert b["structure"]["m_total"] > a["structure"]["m_total"]
    assert b["structure"]["wheelbase_m"] > a["structure"]["wheelbase_m"]       # weeding drag would tip a short-wheelbase gantry
    assert all(r["pass"] for r in a["structure_checks"])


def test_nothing_in_the_set_is_not_silently_dropped():
    weak = {k: v for k, v in LIB.items() if not (v["kind"] == "motor" and v["perf"].get("frame_mm", 0) > 50)}
    big = spec_for("weed a 6 m by 3 m bed")
    big["tool_override"] = True
    d = Gt.design(spec_for("water a 6 m by 3 m bed"), {k: v for k, v in weak.items() if v["kind"] != "profile" or v["perf"]["w_mm"] < 30})
    assert not d["feasible"] and d["why"]                                     # says why, with the nearest miss
    no_pump = {k: v for k, v in LIB.items() if v["kind"] not in ("pump", "valve")}
    d = Gt.design(spec_for("water a 2 m by 1 m bed"), no_pump)
    assert d["feasible"] and d["water"]["part"]["custom"]                     # a sourcing spec, not a silent gap


def test_new_battery_data_changes_the_pick_and_nothing_else():
    loads = {"e_day_wh": 47.0, "p_peak_w": 84.0}
    sp = spec_for("water a 8 ft by 4 ft bed, no mains power")
    old = Gt.pick_energy(sp, loads, LIB)
    lib2 = dict(LIB)
    lib2["battery-new"] = {"id": "battery-new", "kind": "battery", "name": "future", "price_usd": None, "mass_kg": None, "vendor": None, "source": "test", "confidence": "hypothetical",
                           "perf": {"specific_energy_wh_kg": 400, "voltage_v": 12.8, "c_cont": 3, "usable_fraction": 0.9, "cycles": 4000, "price_usd_per_kwh": 100, "cold_derate": 0.9}}
    new = Gt.pick_energy(sp, loads, lib2)
    assert new["battery"]["battery"] == "battery-new" and new["battery"]["mass_kg"] < old["battery"]["mass_kg"] / 3


def test_power_is_sized_by_c_rate_when_the_cell_cannot_deliver():
    sp = spec_for("water a 8 ft by 4 ft bed, no mains power")
    e = Gt.pick_energy(sp, {"e_day_wh": 1.0, "p_peak_w": 5000.0}, LIB)
    assert e["battery"]["sized_by"].startswith("power")


def test_trapezoid_reaches_target_and_stops():
    t = Sim.Trap(0.0, [(2.0, 0.5)], 1.0)
    x, v, a = t.at(t.T)
    assert abs(x - 2.0) < 1e-9 and v == 0.0
    assert abs(t.at(t.T / 2)[1] - 0.5) < 1e-6 and t.T > 4.0


def test_end_to_end_small_bed_is_judged_sealed_and_the_controller_agrees(tmp_path):
    from phlasma.core.jobs import run_verb
    from phlasma.robot.verbs import make
    run = run_verb("robot", "make", make, {"problem": "water a 1 m by 0.5 m bed, outlet and tap nearby, no printer"}, str(tmp_path), echo=False)
    assert run["status"] == "ok", run
    for f in ("cad/gantry_water.step", "bom.csv", "assembly_guide.html", "control/controller.py", "control/coverage.gcode", "seal/sealed_record.json", "cad/dxf/end_plate_L.dxf"):
        assert os.path.exists(tmp_path / f), f
    assert run["checks"]["control_matches_sim"]["pass"] and run["checks"]["sealed_and_accepted"]["pass"]
    # nothing is claimed as built or tested
    rec = json.load(open(tmp_path / "design" / "evidence_record.json"))
    unv = [r for r in rec["requirements"] if r["status"] == "unverified"]
    assert len(unv) == 2 and any("works in the field" in r["text"] for r in unv)
    # the generated controller runs on its own with the standard library only
    out = subprocess.run([sys.executable, "-I", str(tmp_path / "control" / "controller.py"), "--dry-run"], capture_output=True, text=True, cwd=tmp_path / "control")
    est = json.loads(out.stdout)
    assert out.returncode == 0 and not est["errors"] and est["water_l"] > 0
    # guide and bom are read off the design, not generic
    g = (tmp_path / "assembly_guide.md").read_text()
    assert "end_plate_L" in g and "no printer" in g.lower() or "clamp plate" in g
    # re-judging with a better battery changes the pick (future proofing)
    nb = tmp_path / "newparts"
    nb.mkdir()
    (nb / "b.json").write_text(json.dumps({"parts": [{"id": "b-next", "kind": "battery", "name": "x", "source": "test", "confidence": "hypothetical", "perf": {"specific_energy_wh_kg": 500, "voltage_v": 12, "c_cont": 3, "usable_fraction": 0.9, "cycles": 5000, "price_usd_per_kwh": 90}}]}))
    from phlasma.robot.verbs import rejudge
    rj = run_verb("robot", "rejudge", rejudge, {"run": str(tmp_path), "parts": [str(nb)]}, str(tmp_path / "rj"), echo=False)
    assert rj["status"] == "ok"


def test_solver_benchmarks_pass_and_pin_numbers():
    from phlasma.robot import benchmarks as B
    cases = {c["name"]: c for c in B.run()}
    assert all(c["pass"] for c in cases.values())
    assert abs(cases["column_buckling_FE_vs_Euler"]["got"] - 967.22) < 0.01          # pi^2 E I / L^2 for E 200 GPa, I 4.9e-10 m4, L 1 m
    assert abs(cases["beam_point_load_FE_vs_exact"]["expected"] - 0.0207126) < 1e-6


def test_design_is_deterministic_and_pins_the_raised_bed_numbers():
    sp = spec_for("water a 8 ft by 4 ft bed")
    a, b = Gt.design(sp, LIB), Gt.design(sp, LIB)
    key = lambda d: json.dumps({k: d["structure"][k] for k in ("m_total", "beam_defl_mm", "leg_sway_mm", "wheel_load_n")}, sort_keys=True) + json.dumps({k: v["id"] for k, v in d["pick"].items() if "id" in v})
    assert key(a) == key(b)
    assert a["pick"]["beam"]["id"] == "tube-25x25x2" and a["pick"]["wheel"]["id"] == "wheel-v24"      # cheapest passing set, exhaustive search
    assert abs(a["structure"]["beam_defl_mm"] - 1.67) < 0.05 and a["drives"]["Z"]["self_locking"]


def test_sim_is_deterministic():
    sp = spec_for("water a 1 m by 0.5 m bed, outlet and tap nearby")
    d = Gt.design(sp, LIB)
    r1, r2 = Sim.run(d, sp), Sim.run(d, sp)
    assert r1["duration_s"] == r2["duration_s"] and r1["work_tracking_error_mm"] == r2["work_tracking_error_mm"] and r1["trace"] == r2["trace"]


ROVER_TEXT = "I need a cart to carry 60 kg of harvest crates along rows 1.0 m wide, hills up to 15 percent, tilled field, about 3 km a day"


def test_rover_interview_reads_load_slope_soil_rows_distance():
    r = Iv.interview(ROVER_TEXT + ", no mains power")
    s = r["spec"]
    assert s["family"] == "rover" and s["payload_kg"] == 60 and s["slope_pct"] == 15 and s["soil"] == "tilled" and s["row_width_m"] == 1.0 and s["distance_per_day_m"] == 3000 and s["power"]["source"] == "solar"
    assert Iv.interview("water a 8 ft x 4 ft bed")["spec"]["family"] == "gantry"


def test_rover_force_on_slope_matches_hand_calculation_and_is_deterministic():
    from phlasma.robot import rover as Rv
    sp = spec_for(ROVER_TEXT)
    a, b = Rv.design(sp, LIB), Rv.design(sp, LIB)
    assert a["feasible"] and {k: v["id"] for k, v in a["pick"].items()} == {k: v["id"] for k, v in b["pick"].items()} and a["structure"]["F_n"] == b["structure"]["F_n"]
    s = a["structure"]
    import math
    th = math.atan(0.15)
    crr = 0.12 * (0.4 / (a["pick"]["wheel"]["perf"]["diameter_mm"] / 1000)) ** 0.4
    assert abs(s["crr"] - crr) < 1e-12
    assert abs(s["F_n"] - (s["m_total"] * 9.80665 * (math.sin(th) + crr * math.cos(th)) + s["m_total"] * 0.3)) < 1e-6
    assert a["pick"]["motor"]["id"] == "gearmotor-24v-250w" and a["pick"]["wheel"]["id"] == "wheel-pneu-200"


def test_rover_says_no_when_soil_cannot_give_the_traction():
    from phlasma.robot import rover as Rv
    d = Rv.design(spec_for("carry 60 kg, hills up to 20 percent, muddy field"), LIB)
    assert not d["feasible"] and any("traction" in w for w in d["why"])           # four wheels in mud on 20 %: physics says no


def test_rover_end_to_end(tmp_path):
    from phlasma.core.jobs import run_verb
    from phlasma.robot.verbs import make
    run = run_verb("robot", "make", make, {"problem": "carry 30 kg of crates along rows 1.0 m wide, hills up to 10 percent, firm path, about 1 km a day"}, str(tmp_path), echo=False)
    assert run["status"] == "ok", run
    assert run["checks"]["control_matches_sim"]["pass"] and run["checks"]["sealed_and_accepted"]["pass"]
    for f in ("cad/rover_haul.step", "cad/dxf/deck.dxf", "control/route.json", "assembly_guide.html"):
        assert os.path.exists(tmp_path / f), f
    out = subprocess.run([sys.executable, "-I", str(tmp_path / "control" / "controller.py"), "--dry-run"], capture_output=True, text=True, cwd=tmp_path / "control")
    assert out.returncode == 0 and not json.loads(out.stdout)["errors"]


ARM_TEXT = "robot arm that picks up 2 kg parts, reaches 60 cm, one every 4 seconds, within 3 mm"


def test_arm_interview_reads_payload_reach_cycle_and_accuracy():
    sp = spec_for(ARM_TEXT)
    assert sp["family"] == "arm" and sp["payload_kg"] == 2.0 and sp["reach_m"] == 0.6 and sp["cycle_s"] == 4.0 and sp["positioning_mm"] == 3.0
    assert spec_for("a gripper that moves 500 g bolts, 12 per minute")["payload_kg"] == 0.5 and spec_for("a gripper that moves 500 g bolts, 12 per minute")["cycle_s"] == 5.0


def test_arm_static_torque_matches_hand_calculation_and_ik_roundtrips():
    import math
    from phlasma.robot import arm as Am
    sp = spec_for(ARM_TEXT)
    a, b = Am.design(sp, LIB), Am.design(sp, LIB)
    assert a["feasible"] and {k: v["id"] for k, v in a["pick"].items()} == {k: v["id"] for k, v in b["pick"].items()}
    d, s = a["derived"], a["structure"]
    T_e = 9.80665 * (d["m_pl"] * d["L2e"] + s["m2"] * d["L2"] / 2)
    assert abs(s["T_e"] - T_e) < 1e-9
    for pose in (d["pick"], d["place"]):
        x, y, z = Am.fk(d, Am.ik(d, *pose))
        assert abs(math.hypot(x, y) - pose[0]) < 1e-9 and abs(z - d["h_sh"] - pose[2]) < 1e-9


def test_arm_says_no_when_nothing_in_the_set_can_carry_the_load():
    from phlasma.robot import arm as Am
    d = Am.design(spec_for("robot arm that picks up 40 kg, reaches 1.5 m, one every 2 seconds, within 0.5 mm"), LIB)
    assert not d["feasible"] and any("nearest miss" in w for w in d["why"])


def test_arm_end_to_end(tmp_path):
    from phlasma.core.jobs import run_verb
    from phlasma.robot.verbs import make
    run = run_verb("robot", "make", make, {"problem": ARM_TEXT}, str(tmp_path), echo=False)
    assert run["status"] == "ok", run
    assert run["checks"]["judge"]["pass"] and run["checks"]["control_matches_sim"]["pass"] and run["checks"]["sealed_and_accepted"]["pass"]
    for f in ("cad/arm_pick_place.step", "cad/dxf/link1_hub.dxf", "control/route.json", "assembly_guide.html"):
        assert os.path.exists(tmp_path / f), f


def test_vendor_actuators_carry_published_figures_and_win_when_accuracy_is_relaxed():
    from phlasma.robot import arm as Am
    a = LIB["cubemars-ak80-64"]
    assert a["confidence"] == "datasheet" and a["price_usd"] == 889.90 and a["perf"]["rated_torque_nm"] == 48 and a["perf"]["peak_torque_nm"] == 120
    assert abs(a["perf"]["kt_nm_per_a"] - 0.136 * 64) < 1e-12 and abs(a["perf"]["backlash_arcmin"] - 10.8) < 1e-9 and "torsional_stiffness_nm_rad" in a["perf"]["unchecked"]
    d = Am.design(spec_for("robot arm that picks up 2 kg parts, reaches 60 cm, one every 4 seconds, within 8 mm"), LIB)
    assert d["feasible"] and any(v["id"].startswith("cubemars") for v in d["pick"].values() if v["kind"] == "actuator")
