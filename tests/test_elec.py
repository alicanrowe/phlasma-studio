"""phlasma.elec: a clean design passes, and every check catches one planted mistake."""
import copy, json, os

import pytest

from phlasma.elec.design import Design
from phlasma.elec import checks as C

DEMO = json.load(open(os.path.join(os.path.dirname(__file__), "..", "examples", "elec", "demo_two_axis.json")))


def run(job, **kw):
    res, ctx = C.run_all(Design(job), **kw)
    return res


def fails(res, name):
    return [f for f in res[name]["findings"] if f["level"] == "fail"]


def test_clean_demo_passes():
    res = run(copy.deepcopy(DEMO))
    assert [k for k, v in res.items() if not v["pass"]] == []


def test_pump_on_heater_output_has_onboard_flyback():
    res = run(copy.deepcopy(DEMO))
    assert any("on-board flyback" in f["msg"] for f in res["flyback"]["findings"])


def test_flyback_missing_on_output_without_diode():
    job = copy.deepcopy(DEMO)
    job["parts"].append({"ref": "U2", "type": "btt_octopus_v1_1"})
    job["nets"]["PUMP_N"] = ["P1.-", "U1.BED-"]     # BED- also has a diode; strip it from the library copy
    from phlasma.elec import design
    saved = copy.deepcopy(design.LIB["parts"]["btt_octopus_v1_1"]["pin_info"]["BED-"])
    design.LIB["parts"]["btt_octopus_v1_1"]["pin_info"]["BED-"]["flyback"] = False
    try:
        res = run(job)
        assert fails(res, "flyback")
        job["parts"].append({"ref": "D1", "type": "diode_schottky"})
        job["nets"]["PUMP_N"] += ["D1.A"]
        job["nets"]["PUMP_V"] += ["D1.K"]
        assert not fails(run(job), "flyback")
    finally:
        design.LIB["parts"]["btt_octopus_v1_1"]["pin_info"]["BED-"].update(saved)


def test_driver_current_over_rating():
    job = copy.deepcopy(DEMO)
    job["drivers"][0]["run_current_a"] = 2.4
    assert fails(run(job), "drivers")


def test_driver_over_motor_rating():
    job = copy.deepcopy(DEMO)
    job["parts"][5]["model"] = "17HS15-1684S-PG5"
    job["drivers"][0]["run_current_a"] = 1.9
    assert any("motor rating" in f["msg"] for f in fails(run(job), "drivers"))


def test_i2c_too_long():
    job = copy.deepcopy(DEMO)
    job["parts"] += [{"ref": "PI", "type": "raspberry_pi_5"}, {"ref": "ENC", "type": "as5600_adafruit_6357"}]
    job["nets"].update({"SDA": ["PI.SDA", "ENC.SDA"], "SCL": ["PI.SCL", "ENC.SCL"], "ENC_V": ["PI.3V3", "ENC.VIN"]})
    job["nets"]["GND"] += ["PI.GND", "ENC.GND"]
    job["nets"]["V5"] = ["PI.5V_IN"]
    job["placements"].update({"PI": [0, 0, 0], "ENC": [0, 0, 0]})
    job["cables"].append({"id": "W_ENC", "nets": ["SDA", "SCL", "ENC_V"], "type": "twisted", "length_m": 1.0, "awg": 26})
    assert not fails(run(job), "buses")
    job["cables"][-1]["length_m"] = 9.0
    assert fails(run(job), "buses")


def test_estop_bypassed():
    job = copy.deepcopy(DEMO)
    job["nets"]["V24"].append("U1.MOTOR_PWR+")      # feed the board straight from the live rail
    job["nets"]["V24_SW"].remove("U1.MOTOR_PWR+")
    assert any("not through the contactor" in f["msg"] for f in fails(run(job), "estop"))


def test_estop_contact_must_be_normally_open_is_rejected():
    job = copy.deepcopy(DEMO)
    job["parts"][2]["contact"] = "NO"
    assert fails(run(job), "estop")


def test_no_contactor_is_firmware_only():
    job = copy.deepcopy(DEMO)
    job["parts"] = [p for p in job["parts"] if p["ref"] != "K1"]
    for n in list(job["nets"]):
        job["nets"][n] = [x for x in job["nets"][n] if not x.startswith("K1.")]
    assert fails(run(job), "estop")


def test_connector_pin_overload():
    job = copy.deepcopy(DEMO)
    job["parts"][5]["model"] = "23HS22-2804S"
    job["drivers"][0]["run_current_a"] = 2.2       # 3.1 A peak on a 3 A JST XH contact
    res = run(job)
    assert any(f["level"] in ("warn", "fail") for f in res["connectors"]["findings"] if "M_A" in f["where"])
    job["drivers"][0]["run_current_a"] = 3.2       # RMS over the TMC2209 limit
    assert fails(run(job), "drivers")


def test_wire_too_thin_and_drop():
    job = copy.deepcopy(DEMO)
    job["cables"][0]["awg"] = 28
    assert fails(run(job), "wires")


def test_harness_length_comes_from_cad_positions():
    d = Design(copy.deepcopy(DEMO))
    res, ctx = C.run_all(d)
    L = ctx["lengths"]["W_MOTOR"]
    assert L[1] == "cad" and 0.3 + 0.1 < L[0] < 0.6    # 300 mm x 1.15 chain + two 80 mm loops


def test_level_mismatch_5v_into_3v3_pin():
    job = copy.deepcopy(DEMO)
    job["parts"] += [{"ref": "PI", "type": "raspberry_pi_5"}, {"ref": "LC", "type": "hx711_sparkfun_13879"}]
    job["nets"]["V5"] = ["PI.5V_IN"]
    job["nets"]["GND"] += ["PI.GND", "LC.GND"]
    job["nets"]["LC_V"] = ["LC.VCC", "U1.5V"]
    job["nets"]["DT"] = ["LC.DT", "PI.SDA"]         # 5 V data line on a Pi GPIO
    assert fails(run(job), "levels")


def test_bom_drift_caught():
    job = copy.deepcopy(DEMO)
    job["parts"][5]["model"] = "23HS30-2804S"
    assert fails(run(job, bom_text="NEMA 23 stepper 23HS22-2804S"), "bom")


def test_pin_on_two_nets_and_unwired_power():
    job = copy.deepcopy(DEMO)
    job["nets"]["X"] = ["U1.GND"]
    assert fails(run(job), "pins")
    job = copy.deepcopy(DEMO)
    job["nets"]["V24_SW"].remove("U1.LOGIC_PWR+")
    assert fails(run(job), "pins")


def test_klipper_pin_not_wired_and_wrong_socket():
    cfg = "[stepper_x]\nstep_pin: PF13\ndir_pin: PF12\nenable_pin: !PF14\nendstop_pin: ^PG6\n[tmc2209 stepper_x]\nuart_pin: PC4\nrun_current: 1.2\n"
    job = copy.deepcopy(DEMO)
    job["drivers"][0]["klipper"] = "stepper_x"
    assert not fails(run(job, klipper_text=cfg), "klipper")
    assert fails(run(job, klipper_text=cfg.replace("PF13", "PF11")), "klipper")
    assert fails(run(job, klipper_text=cfg + "[output_pin p]\npin: PA3\n"), "klipper")


def test_klipper_spi_driver_needs_its_own_section_bus_and_sense_resistor():
    """a TMC5160 run from a [tmc2209] section does not start; with the wrong sense resistor every current is wrong and nothing says so"""
    cfg = ("[stepper_x]\nstep_pin: PF13\ndir_pin: PF12\nenable_pin: !PF14\nendstop_pin: ^PG6\n"
           "[tmc5160 stepper_x]\ncs_pin: PC4\nspi_bus: spi1\nsense_resistor: 0.075\nrun_current: 1.2\n")
    job = copy.deepcopy(DEMO)
    job["drivers"][0].update(klipper="stepper_x", type="tmc5160t_pro_v1_0")
    assert not fails(run(job, klipper_text=cfg), "klipper")
    for a, b in (("sense_resistor: 0.075", "sense_resistor: 0.110"), ("sense_resistor: 0.075\n", ""), ("spi1", "spi3"), ("cs_pin: PC4", "cs_pin: PD11"),
                 ("[tmc5160 stepper_x]\ncs_pin: PC4", "[tmc2209 stepper_x]\nuart_pin: PC4"), ("run_current: 1.2", "run_current: 2.2")):
        assert a in cfg and fails(run(job, klipper_text=cfg.replace(a, b)), "klipper"), (a, b)
    job["drivers"][0]["type"] = "tmc2209_v1_3"                     # and the other way round
    assert fails(run(job, klipper_text=cfg), "klipper")


def test_verbs_write_outputs(tmp_path):
    from phlasma.elec import VERBS
    out = VERBS["build"](copy.deepcopy(DEMO), str(tmp_path), lambda *a, **k: None)
    assert os.path.exists(out["outputs"]["netlist"]) and "(export" in open(out["outputs"]["netlist"]).read()
    assert not out["metrics"]["failed"]


def test_driver_fan_must_be_wired_and_run_by_config():
    cfg = "[controller_fan f]\npin: PA8\nstepper: stepper_x\n"
    job = copy.deepcopy(DEMO)
    job["drivers"][0].update(run_current_a=1.6, klipper="stepper_x", cooled_by="F1")
    warn = lambda res: [f for f in res["drivers"]["findings"] if f["level"] == "warn"]
    assert warn(run(job, klipper_text=cfg))                       # no fan part at all
    job["parts"].append({"ref": "F1", "type": "fan_24v_40mm", "typ_a": 0.1, "peak_a": 0.2})
    job["nets"]["FAN_V"] = ["U1.FAN0+", "F1.+"]
    job["nets"]["FAN_N"] = ["U1.FAN0-", "F1.-"]
    assert not warn(run(job, klipper_text=cfg))                    # wired and run by controller_fan
    assert warn(run(job, klipper_text=cfg.replace("PA8", "PA9")))  # config runs a different pin
    assert not fails(run(job, klipper_text=cfg), "flyback")


STINGER = json.load(open(os.path.join(os.path.dirname(__file__), "..", "examples", "elec", "stinger_r14.json")))


def test_stinger_r14_netlist_passes():
    res = run(copy.deepcopy(STINGER))
    bad = {k: [f["msg"] for f in v["findings"] if f["level"] == "fail"] for k, v in res.items() if not v["pass"]}
    known = json.load(open(os.path.join(os.path.dirname(__file__), "regression", "known_faults.json"))).get("stinger_r14", {}).get("electrical")
    if known:          # found, not fixed yet: exactly these faults, reported as an expected failure and never as a pass
        assert set(bad) == set(known) and all(len(bad[k]) == len(known[k]) and all(m.startswith(w) for m, w in zip(bad[k], known[k])) for k in known), bad
        pytest.xfail(f"known design fault: {known}")
    assert bad == {}


def test_planted_config_without_a_way_to_try_an_unhomed_axis_is_flagged():
    """S01 of the cold review: no [force_move], so the first motion possible was G28 with unproven directions"""
    fw = os.path.join(os.path.dirname(__file__), "..", "examples", "mech", "stinger_r14", "firmware", "printer.cfg")
    cfg = open(fw).read()
    flagged = lambda t: [f for f in run(copy.deepcopy(STINGER), klipper_text=t)["klipper"]["findings"] if f["where"] == "force_move"]
    assert "enable_force_move: True" in cfg and not flagged(cfg)
    got = flagged(cfg.replace("enable_force_move: True", "enable_force_move: False"))
    assert got and got[0]["level"] == "warn" and "stepper_x, stepper_y, stepper_z" in got[0]["msg"]
    assert flagged(cfg.replace("[force_move]", "[respond]"))


def test_a_start_current_below_the_run_current_is_what_the_config_must_hold():
    fw = os.path.join(os.path.dirname(__file__), "..", "examples", "mech", "stinger_r14", "firmware", "printer.cfg")
    cfg = open(fw).read(); job = copy.deepcopy(STINGER)
    z = next(d for d in job["drivers"] if d["klipper"] == "stepper_z")
    assert z["config_current_a"] < z["run_current_a"] and not fails(run(job, klipper_text=cfg), "klipper")
    assert fails(run(job, klipper_text=cfg.replace("run_current: 1.0 ", "run_current: 1.85 ")), "klipper")
    z["config_current_a"] = 2.0
    assert fails(run(job, klipper_text=cfg.replace("run_current: 1.0 ", "run_current: 2.0 ")), "klipper")          # more than the wires were checked for


def test_stinger_ring_data_needs_level_shifter():
    """The 3.3 V Pi GPIO cannot drive a 5 V WS2812 ring (high level 0.7 x Vdd = 3.5 V): the first draft of the r14 wiring did exactly that."""
    job = copy.deepcopy(STINGER)
    job["nets"]["RING_D"] = ["ZERO.GPIO18", "RING.DIN"]
    del job["nets"]["RING_D5"]
    res = run(job)
    assert fails(res, "levels")
