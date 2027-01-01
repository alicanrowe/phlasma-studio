"""Stinger firmware against a simulated machine: every press runs against a simulated load cell, faults are planted in it, and every move is compared with the
list of moves that tools/firmware_sweep.py has followed through the CAD. Netlist, printer.cfg and WIRING.md must name the same pins.
Simulation only, no board or motor was run."""
import hashlib, importlib.util, json, os, re, subprocess, sys

import pytest

np = pytest.importorskip("numpy")
ROOT = os.path.join(os.path.dirname(__file__), "..")
EX = os.path.join(ROOT, "examples", "mech", "stinger_r14")
FWD = os.path.join(EX, "firmware")


@pytest.fixture(scope="module")
def fw():
    sys.path.insert(0, FWD)
    import stinger_run, sim_machine
    yield stinger_run, sim_machine
    sys.path.remove(FWD)


def go(fw, args, cal=None, **kw):
    R, S = fw
    m = S.SimMachine(**kw); cal = cal or json.loads(json.dumps(S.SIM_CAL))
    try:
        return m, R.job(m, R.build_args(args), cal), cal
    except R.MachineFault as e:
        return m, e, cal


# ---------------------------------------------------------------- the program runs, and really presses
@pytest.mark.parametrize("args", [["--home"], ["--chambers", "0-5"], ["--flatten"], ["--calibrate"], ["--touch-stones"]])
def test_dry_run_from_the_command_line(args, tmp_path):
    before = open(os.path.join(FWD, "calibration.json")).read()
    r = subprocess.run([sys.executable, "-B", os.path.join(FWD, "stinger_run.py"), "--dry", *args], cwd=tmp_path, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-800:]
    assert "G28" in r.stdout and "dry run finished" in r.stdout
    assert open(os.path.join(FWD, "calibration.json")).read() == before and not list(tmp_path.iterdir())


def test_every_plan_step_reaches_its_force_and_not_much_more(fw):
    R, S = fw
    seen = []
    orig = R.press_to
    def spy(m, force, mode, expect, **k):
        r = orig(m, force, mode, expect, **k); seen.append((mode, force, m.push()[0])); return r
    R.press_to = spy
    try:
        m, out, _ = go(fw, ["--chambers", "0-5"])
    finally:
        R.press_to = orig
    assert isinstance(out, list) and len(out) == 6 and len(seen) == 6 * len(R.PLAN)
    assert {s[0] for s in seen} == {"hone", "micro", "back"}
    for mode, want, got in seen:
        assert 0.85 * want <= got <= 1.25 * want + 1.5, (mode, want, got)
    assert all("failed" not in c for c in out) and not any(m.tared_at)


def test_back_step_presses_up_from_below(fw):
    m, _, _ = go(fw, ["--chambers", "0"])
    back = [q for q in m.moves if q["kind"] == "move" and abs(q["pitch"]) < 1 and q["a"][1] < -60 and q["a"][:2] == q["b"][:2]]
    assert back and min(min(q["a"][2], q["b"][2]) for q in back) >= 418.0
    assert max(max(q["a"][2], q["b"][2]) for q in back) > 424.3


def test_each_press_step_waits_for_the_motion(fw):
    m, _, _ = go(fw, ["--chambers", "0"])
    for a, b in zip(m.commands, m.commands[1:]):
        if a.startswith("G1 Z") and a.endswith("F120"):
            assert b == "M400"


# ---------------------------------------------------------------- planted faults
@pytest.mark.parametrize("args", [["--chambers", "0"], ["--flatten"], ["--calibrate", "--chambers", "0"]])
@pytest.mark.parametrize("fault", ["missing", "stale", "reversed", "stuck"])
def test_bad_load_cell_stops_the_press(fw, fault, args):
    R, S = fw
    stopped = 0
    # a healthy press ends within 10 % of its force; a calibration touch on a dead cell ends at the 3 mm travel limit: 5.1 N + 3 x 6.24 N/mm = 23.8 N on a stone (20 N on the back plate), less than honing
    top = 44.0 if "--flatten" in args else 23.8 if "--calibrate" in args else 33.0
    good, _, _ = go(fw, args, dish=(0.3, 0.3, 0.3) if "--flatten" in args else (0.0,) * 3)
    for at in range(25, good.reads, max(7, good.reads // 25)):
        m, out, _ = go(fw, args, fault=fault, fault_at=at, dish=(0.3, 0.3, 0.3) if "--flatten" in args else (0.0,) * 3)
        assert m.max_force <= top, (at, m.max_force)
        if isinstance(out, Exception):
            stopped += 1
            assert isinstance(out, (R.SensorFault, R.TravelFault)), (at, out)
            assert m.push()[0] == 0.0, "left pressed on the work"
    assert stopped >= 15


def test_stone_missing_or_worn_wrong_is_found_within_3_mm(fw):
    R, S = fw
    m, out, _ = go(fw, ["--chambers", "0"], missing_stones=(0,))
    assert isinstance(out, R.TravelFault)
    assert min(q["b"][2] for q in m.moves if q["kind"] == "move") >= R.POSES["contact_z"]["hone"] - R.SEARCH - 0.01
    m, out, _ = go(fw, ["--chambers", "0"], wear=(5.0, 5.0, 5.0))
    assert isinstance(out, R.TravelFault)
    m, out, _ = go(fw, ["--chambers", "0"], wear=(-4.0, -4.0, -4.0))        # a stone much higher than the file says: touching before the tare
    assert isinstance(out, R.SensorFault) and m.max_force < 25.0 and m.push()[0] == 0.0


@pytest.mark.parametrize("args", [["--chambers", "0"], ["--flatten"]])
def test_estop_mid_press_then_safe_start(fw, args):
    R, S = fw
    hit = 0
    for n in range(0, 60, 3):
        m, out, _ = go(fw, args, fault="estop", fault_at=n, dish=(0.3,) * 3)
        if not isinstance(out, R.Stopped):
            continue
        hit += 1
        assert m.down and m.after_down == 0, "a command was sent after the stop"
        m2, out2, _ = go(fw, ["--home"], pos=tuple(m.p[a] for a in "XYZ"), pitch=m.pitch, crank=m.crank0 + m.crank_motor, dish=(0.3,) * 3)
        assert out2 == {"chamber": 0}
        first = next(q for q in m2.moves if q["a"] != q["b"])
        assert first["b"][1] == 122.0 and first["a"][0] == first["b"][0] and first["a"][2] == first["b"][2], "the first move is not the table to the front"
    assert hit >= 10


@pytest.mark.parametrize("fault", ["water", "sump"])
def test_drawer_faults_pause_and_go_on(fw, fault):
    R, S = fw
    good, _, _ = go(fw, ["--chambers", "0"])
    want = sum(1 for c in good.commands if c.endswith("F3600") and " X" not in c)
    paused = 0
    for at in range(10, good.reads, 9):
        m, out, _ = go(fw, ["--chambers", "0"], fault=fault, fault_at=at)
        assert isinstance(out, list) and m.fault is None
        i = [j for j, c in enumerate(m.commands) if c.startswith("PAUSE_JOB")]
        if i:
            paused += 1
            assert sum(1 for c in m.commands if c.endswith("F3600") and " X" not in c) == want, "strokes lost or repeated"
            before = [c for c in m.commands[:i[0]] if c.startswith("G1")][-2:]
            assert before in (["G1 Z410.0 F600", "G1 Y120.0 F3000"], ["G1 Y120.0 F3000", "G1 Z410.0 F600"])
    assert paused >= 8


# ---------------------------------------------------------------- start conditions
def test_shipped_calibration_refuses_before_any_command(fw):
    R, S = fw
    cal = json.load(open(os.path.join(FWD, "calibration.json")))
    assert cal["as5600_zero"] is None
    m, out, _ = go(fw, ["--chambers", "0"], cal=cal)
    assert isinstance(out, R.MachineFault) and not m.commands
    cal["as5600_zero"] = 12.0
    m, out, _ = go(fw, ["--chambers", "0"], cal=cal)
    assert isinstance(out, R.MachineFault) and not m.commands            # directions not checked


def test_a_finished_stone_is_refused(fw):
    R, S = fw
    cal = json.loads(json.dumps(S.SIM_CAL)); cal["stone_wear_mm"] = [0.0, R.WEAR_MAX + 0.1, 0.0]
    m, out, _ = go(fw, ["--chambers", "0"], cal=cal)
    assert isinstance(out, R.MachineFault) and not m.commands
    m, out, _ = go(fw, ["--touch-stones"], wear=(R.WEAR_MAX + 1.0,) * 3)        # measured instead of typed in: the touch itself ends at the travel limit
    assert isinstance(out, R.TravelFault)


def test_drum_is_homed_from_any_crank_angle(fw):
    R, S = fw
    for c in range(0, 2160, 47):
        m, out, _ = go(fw, ["--home"], crank=float(c), seed=c)
        assert out == {"chamber": 0} and m.true_chamber() == 0, c
        parked = (m.crank0 + m.crank_motor + 180.0) % 360.0 - 180.0
        assert abs(parked) < 30.0, (c, parked)                           # the pin leaves the slot at 120
    m, out, _ = go(fw, ["--chambers", "0"], fault="nohall")
    assert isinstance(out, R.MachineFault) and not any(q["kind"] == "move" and q["b"][2] < 400 for q in m.moves)
    with pytest.raises(R.Stopped):
        m = S.SimMachine(); m.gcode("G28\nSET_PITCH DEG=0\nINDEX N=1")


def test_drum_geometry_of_the_simulator(fw):
    _, S = fw
    assert S.drum_angle(0) == 0 and abs(S.drum_angle(180) - 30) < 1e-9 and S.drum_angle(360) == 60 and S.drum_angle(-360) == -60
    a = [S.drum_angle(c) for c in range(-720, 721)]
    assert all(y >= x - 1e-9 for x, y in zip(a, a[1:])) and max(y - x for x, y in zip(a, a[1:])) < 1.1


def test_right_chisel_gets_the_right_force(fw):
    R, S = fw
    m, out, _ = go(fw, ["--chambers", "2-3"], crank=1000.0)
    assert [c["steps"][0]["force"] for c in out] == [round(30 * 0.625, 1), 15.0]
    assert {q["chamber"] for q in m.moves if q["kind"] == "move" and q["b"][2] < 360} == {2, 3}


# ---------------------------------------------------------------- calibration and camera
def test_calibration_finds_planted_tilt_and_projection(fw):
    tilt, proj = (0.2, -0.3, 0.1, 0.05, -0.1, 0.35), (0.0, 0.5, -0.4, 0.3, 0.2, -0.6)
    m, out, cal = go(fw, ["--calibrate"], wear=(1.0, 0.6, 0.2), tilt=tilt, proj=proj)
    assert isinstance(out, list), out
    assert all(abs(a - b) < 0.02 for a, b in zip(cal["chamber_trim_deg"], tilt))
    assert all(abs(a - b) < 0.05 for a, b in zip(cal["projection_err_mm"], proj))
    assert all(abs(a - b) < 0.05 for a, b in zip(cal["stone_wear_mm"], (1.0, 0.6, 0.2)))
    assert m.max_force < 12.0


def test_calibration_passes_a_perfect_chisel_and_stops_a_bad_one(fw):
    R, _ = fw
    _, out, cal = go(fw, ["--calibrate", "--chambers", "0-1"])
    assert isinstance(out, list) and abs(cal["projection_err_mm"][1]) < 0.05
    for kw in ({"tilt": (0.0, 0.48, 0, 0, 0, 0)}, {"tilt": (0.6, 0, 0, 0, 0, 0)}, {"tilt": (-0.9, 0, 0, 0, 0, 0)}, {"proj": (0.0, 1.3, 0, 0, 0, 0)}):
        assert isinstance(go(fw, ["--calibrate", "--chambers", "0-1"], **kw)[1], R.MachineFault)


def test_flatten_lifts_clear_and_takes_the_dish_off(fw):
    R, _ = fw
    m, out, _ = go(fw, ["--flatten"], dish=(0.3, 0.0, 0.0))
    assert out[0]["dish_mm"] > 0.25 and out[0]["dish_after_mm"] < 0.05 and "dish_after_mm" not in out[1]
    assert m.max_force < 42.0
    grind = [q for q in m.moves if q["pitch"] < -80 and q["kind"] == "move" and q["a"][1] != q["b"][1] and q["a"][2] < 380]
    down = [q for q in grind if q["b"][1] < q["a"][1]]; back = [q for q in grind if q["b"][1] > q["a"][1]]
    assert len(down) == 30 and min(q["a"][2] for q in back) - max(q["a"][2] for q in down) >= 11.5
    i = m.commands.index("SET_PITCH DEG=-90.0"); grinding = m.commands[i:][:m.commands[i:].index("SET_PITCH DEG=25.0")]
    first = next(j for j, c in enumerate(grinding) if c.endswith("F1800") and " Y" in c and " X" not in c)
    assert "LOAD_CELL_TARE" in grinding[:first] and "LOAD_CELL_TARE" not in grinding[first:]
    assert len(m.tared_at) > 20 and not any(m.tared_at), "tared while touching"


def test_edge_score_can_fail_for_every_width(fw):
    R, S = fw
    for k, w in enumerate(R.WIDTH_IN):
        for glint, bad in ((0.0, False), (0.05, False), (0.4, True), (1.0, True)):
            m = S.SimMachine(glint=glint); mm = w * 25.4
            s = R.edge_score(m.picture(mm), mm)
            assert (s > R.EDGE_LIMIT) is bad, (w, glint, s)
    m, out, _ = go(fw, ["--chambers", "4"], glint=0.5)
    assert out[0]["rehone"] and out[0]["failed"] and len(out[0]["steps"]) == len(R.PLAN) + len(R.REHONE)
    for img in (np.zeros((760, 1014)), np.random.default_rng(0).normal(20, 3, (576, 1024)), np.random.default_rng(0).normal(200, 5, (760, 1014))):
        with pytest.raises(R.MachineFault):
            R.edge_score(img, 25.4)


def test_camera_oil_and_back_positions_come_from_the_measured_points(fw):
    R, _ = fw
    P, pt = R.POSES, R.POSES["points"]
    x, y = P["inspect"][5], P["inspect"][4]
    a = np.radians(-P["inspect"][0]); g = P["geometry"]
    edge = np.array([0.0, g["trunnion_y"] + (g["proj"] - g["u_t"]) * np.cos(a) + g["v_t"] * np.sin(a), P["inspect"][1] + (g["proj"] - g["u_t"]) * np.sin(a) - g["v_t"] * np.cos(a)])
    v = edge - (np.array(pt["lens_front"]) + [x, y, 0.0]); n = np.array(pt["lens_axis"])
    assert np.linalg.norm(v - (v @ n) * n) < 0.05, "the edge is off the lens axis"
    assert pt["felt"][0] + P["oil"][5] < -12.7 and pt["felt"][3] + P["oil"][5] > 12.7, "the felt does not cover a 1 in chisel"
    m, _, _ = go(fw, ["--chambers", "0"])
    i = m.commands.index("RINSE_DRY"); xy = [c for c in m.commands[:i] if c.startswith("G1")][-3:]
    assert xy[0].startswith(f"G1 X{x:.2f}") and xy[2].startswith(f"G1 Y{y:.2f}")


# ---------------------------------------------------------------- moves against the CAD
@pytest.fixture(scope="module")
def env():
    return json.load(open(os.path.join(FWD, "safe_envelopes.json")))


@pytest.fixture(scope="module")
def sweep():
    spec = importlib.util.spec_from_file_location("firmware_sweep", os.path.join(EX, "tools", "firmware_sweep.py")); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def test_every_firmware_move_was_followed_through_the_cad(fw, env, sweep):
    """a failure here means the firmware or poses.json changed: run tools/firmware_sweep.py with the CAD again"""
    assert env["poses_sha256"] == hashlib.sha256(open(os.path.join(FWD, "poses.json"), "rb").read()).hexdigest()[:16]
    for i, wear in enumerate(env["wear_mm"]):
        moves, _ = sweep.firmware_moves(wear)
        moves = [m for m in moves if i == 0 or m["chamber"] == 0]
        loose = [m for m in moves if not sweep.covered(m, env["moves"])]
        assert len(moves) > 100 and not loose, loose[:5]


def test_moves_the_audit_found_clashing_are_not_in_the_list(env, sweep):
    mv = lambda p, a, b: dict(kind="move", pitch=p, pitch_to=None, n=None, chamber=0, a=a, b=b)
    for m in (mv(0.0, [0, 120, 410], [0, -127.58, 410]),            # into the back pose at swing height
              mv(25.0, [-86, 120, 410], [-86, -121, 410]),          # camera at swing height
              mv(0.0, [-111, 122, 470], [-111, -190, 470]),         # old Y homing
              mv(0.0, [-101, -127.58, 424.3], [-101, -135.58, 424.3]),          # oil wipe away from the edge: guide wedges into the tongue
              mv(0.5, [0, 122, 421], [0, -127.58, 421]),            # fixed height under the bridge with the pitch trimmed up
              mv(0.0, [0, 120, 410], [0, 120, 470])):               # old Z homing, past the switch at 436
        assert not sweep.covered(m, env["moves"])


# ---------------------------------------------------------------- pins and config
def cfg():
    out, sec = {}, None
    for f in ("printer.cfg", "macros.cfg"):
        for line in open(os.path.join(FWD, f)):
            line = line.split("#")[0].rstrip()
            if re.match(r"\[.+\]$", line):
                sec = out.setdefault(line[1:-1], {})
            elif sec is not None and re.match(r"\w[\w ]*:", line):
                k, v = line.split(":", 1); sec[k] = v.strip()
    return out


WANT = {  # firmware entry -> netlist part pin at the other end of the wire
    ("stepper_x", "endstop_pin"): "SW_X.1", ("stepper_y", "endstop_pin"): "SW_Y.1", ("stepper_z", "endstop_pin"): "SW_Z.1", ("manual_stepper geneva", "endstop_pin"): "HALL.OUT",
    ("load_cell", "sclk_pin"): "LC.SCK", ("load_cell", "dout_pin"): "LC.DT", ("gcode_button water_low", "pin"): "FL1.1", ("gcode_button sump_full", "pin"): "FL2.1",
    ("gcode_button estop_loop", "pin"): "ES1.3", ("output_pin spray_pump", "pin"): "P_MIST.-", ("output_pin rinse_pump", "pin"): "P_RINSE.-", ("output_pin air_pump", "pin"): "P_AIR.-",
    ("controller_fan driver_fan", "pin"): "FAN1.-"}


def test_netlist_config_and_wiring_table_name_the_same_pins():
    from phlasma.elec.design import Design
    from phlasma.elec import checks
    job = json.load(open(os.path.join(ROOT, "examples", "elec", "stinger_r14.json"))); d = Design(job); C = cfg()
    md = open(os.path.join(EX, "WIRING.md")).read()
    used = {}
    for s, kv in C.items():
        for k, v in kv.items():
            if k == "pin" or k.endswith("_pin"):
                pin = v.lstrip("^!~"); assert pin not in used, (pin, used.get(pin), s); used[pin] = (s, k)
                assert pin in md, f"{pin} ({s}) is not in WIRING.md"
    by_mcu = {d.pin_info(a, b).get("mcu"): net for (a, b), net in d.pin_net.items() if a == "U1"}
    for (s, k), far in WANT.items():
        pin = C[s][k].lstrip("^!~"); a, b = far.split(".")
        assert by_mcu.get(pin) and by_mcu[pin] == d.net_of(a, b), f"{s}.{k} is {pin}, but the netlist wires {far} to {d.net_of(a, b)}"
    board = d.parts["U1"].lib["motor_pins"]
    motors = {v for dr in job["drivers"] for v in board[dr["socket"]].values()}
    assert set(used) - motors == {C[s][k].lstrip("^!~") for s, k in WANT}, "a pin in the config has no row in WANT"
    for k in ("SW_X", "SW_Y", "SW_Z", "FL1", "FL2"):
        assert d.parts[k].lib["contact"] == "NC" and d.net_of(k, "2") == "GND"
    for s, k in WANT:
        if k == "endstop_pin" or "button" in s:
            assert C[s][k].startswith("^!" if "geneva" in s else "^P")
    res, _ = checks.run_all(d, bom_text=open(os.path.join(EX, "bom_v5.csv")).read(), klipper_text=open(os.path.join(FWD, "printer.cfg")).read())
    assert [k for k, v in res.items() if not v["pass"]] == []
    assert not [f for f in res["klipper"]["findings"] if f["level"] != "info"]


def test_config_limits_and_homing(fw):
    R, S = fw; C = cfg()
    z, y, x = C["stepper_z"], C["stepper_y"], C["stepper_x"]
    assert float(z["position_endstop"]) == float(z["position_max"]) == R.POSES["home"]["z"] == 436.0 and z["homing_positive_dir"] == "true"
    assert float(y["position_endstop"]) == float(y["position_max"]) == R.POSES["home"]["y"] == 122.0 and y["homing_positive_dir"] == "true"
    assert float(x["position_endstop"]) == float(x["position_min"]) == R.POSES["home"]["x"]
    assert S.LIMITS == {a: (float(s["position_min"]), float(s["position_max"])) for a, s in zip("XYZ", (x, y, z))}
    txt = open(os.path.join(FWD, "macros.cfg")).read()
    assert re.search(r"\[homing_override\]\naxes: xyz\ngcode:\n  G28 Y\n  G28 Z\n  G28 Y\n  G28 X\n", txt)
    assert C["controller_fan driver_fan"]["heater"] == "" and "endstop_pin" not in C["manual_stepper pitch"]
    assert "counts_per_gram" not in C["load_cell"] and C["load_cell"]["sample_rate"] == "10"
    v = C["gcode_macro _STINGER"]
    assert float(v["variable_z_swing"]) == R.SWING_Z and float(v["variable_y_swing"]) == R.SWING_Y


@pytest.mark.skipif(not os.environ.get("KLIPPER_DIR"), reason="set KLIPPER_DIR to a Klipper checkout with out/klipper.dict (STM32F446) to load the config and the dry-run G-code in Klipper itself")
@pytest.mark.parametrize("args", [["--chambers", "0-5"], ["--flatten"], ["--calibrate", "--chambers", "0-1"]])
def test_klipper_itself_runs_the_config_and_the_whole_job(args, tmp_path, fw):
    k = os.environ["KLIPPER_DIR"]
    for f in ("printer.cfg", "macros.cfg"):
        (tmp_path / f).write_text(open(os.path.join(FWD, f)).read())
    m, out, _ = go(fw, args, dish=(0.3,) * 3); assert not isinstance(out, Exception)
    (tmp_path / "job.gcode").write_text("\n".join(m.commands) + "\nREACHED_THE_END\n")          # no such command: Klipper names it in the log only if it got that far
    r = subprocess.run([sys.executable, "-B", f"{k}/klippy/klippy.py", "printer.cfg", "-i", "job.gcode", "-o", "out.serial", "-v", "-d", f"{k}/out/klipper.dict"], cwd=tmp_path, capture_output=True, text=True, timeout=600)
    log = r.stdout + r.stderr
    assert log.count('Unknown command:"REACHED_THE_END"') == 1 and log.count("Unknown command") == 1, log[-1500:]
    assert not re.search(r"Error evaluating|Config error|must home|Move out of range|Internal error", log), log[-1500:]
