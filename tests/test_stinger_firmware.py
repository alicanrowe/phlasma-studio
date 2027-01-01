"""Stinger firmware against a simulated machine: every press runs against a simulated load cell, faults are planted in it, and every move is compared with the
list of moves that tools/firmware_sweep.py has followed through the CAD. Netlist, printer.cfg and WIRING.md must name the same pins.
Simulation only, no board or motor was run."""
import hashlib, importlib.util, json, os, re, shutil, subprocess, sys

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
@pytest.mark.parametrize("args", [["--home"], ["--chambers", "0-5"], ["--flatten"], ["--calibrate"], ["--touch-stones"], ["--check-directions"]])
def test_dry_run_from_the_command_line(args, tmp_path):
    before = open(os.path.join(FWD, "calibration.json")).read()
    r = subprocess.run([sys.executable, "-B", os.path.join(FWD, "stinger_run.py"), "--dry", *args], cwd=tmp_path, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-800:]
    assert ("FORCE_MOVE" if "directions" in args[0] else "G28") in r.stdout and "dry run finished" in r.stdout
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
    assert isinstance(out, R.MachineFault) and not m.commands            # safety link and hold test not done
    cal["z_hold_tested"] = True
    m, out, _ = go(fw, ["--chambers", "0"], cal=cal, zero=12.0, proven=False)
    assert isinstance(out, R.MachineFault) and "--check-directions" in str(out) and not m.commands


# ---------------------------------------------------------------- first motion: directions, end stops, Z current
def prove(fw, **kw):
    R, S = fw
    m = S.SimMachine(proven=False, **kw); cal = json.loads(json.dumps(S.SIM_CAL))
    return m, R.check_directions(m, cal, ask=m.builder), cal


def test_directions_are_proven_before_homing_and_open_g28(fw):
    R, S = fw
    m = S.SimMachine(proven=False)
    with pytest.raises(R.Stopped, match="not proven"):
        m.gcode("G28")
    m, out, cal = prove(fw)
    assert out["proven"] and not any(c.startswith("G28") for c in m.commands) and not m.homed
    first = next(c for c in m.commands if "DISTANCE" in c or "MOVE=" in c)
    assert first.startswith("FORCE_MOVE STEPPER=stepper_z DISTANCE=2 ")                 # the head goes up first
    told = " ".join(m.asked).lower()
    assert "expect" not in told and "should" not in told                                # the builder is not told the right answer
    m.gcode("G28")
    m.saved_pins = m.settings["stepper_z"]["dir_pin"] = "!PG3"                          # someone edits the config afterwards: locked again
    with pytest.raises(R.Stopped, match="not proven"):
        m.gcode("G28")


@pytest.mark.parametrize("axis,name", [("x", "X"), ("y", "Y"), ("z", "Z"), ("pitch", "pitch"), ("geneva", "drum")])
def test_a_planted_reversed_or_dead_axis_keeps_g28_locked(fw, axis, name):
    R, S = fw
    m, out, cal = prove(fw, wired_backwards=(axis,))
    assert not out["proven"] and out["reversed"] == [name]
    with pytest.raises(R.Stopped, match="not proven"):
        m.gcode("G28")
    sec = f"stepper_{axis}" if axis in "xyz" else f"manual_stepper {axis}"
    m.settings[sec]["dir_pin"] = "!" + m.settings[sec]["dir_pin"]                       # the fix that the program printed
    assert R.check_directions(m, cal, ask=m.builder)["proven"]
    m.gcode("G28")
    m, out, _ = prove(fw, dead=(axis,))
    assert not out["proven"] and name in out["not_proven"] and not m.saved["directions"]


def test_swapped_end_stops_and_a_mirrored_encoder(fw):
    _, out, _ = prove(fw, swapped_switches=True)
    assert not out["proven"] and out["not_proven"] == ["X end stop", "Y end stop"]
    _, out, cal = prove(fw, encoder_sign=-1)
    assert out["proven"] and cal["as5600_sign"] == -1


def test_z_has_its_job_current_only_during_the_job(fw):
    R, S = fw
    m, out, _ = go(fw, ["--chambers", "0"])
    c = m.commands
    assert c.index("G28") < c.index("Z_JOB_CURRENT") and m.z_currents == [1.85, 1.0] and m.z_current == 1.0
    assert max(i for i, x in enumerate(c) if x.endswith("F120")) < c.index("Z_SAFE_CURRENT")
    m, out, _ = go(fw, ["--chambers", "0"], fault="stuck", fault_at=30)
    assert isinstance(out, R.MachineFault) and m.z_current == 1.0                       # also after a fault
    m, out, _ = go(fw, ["--home"])
    assert "Z_JOB_CURRENT" not in m.commands
    C = cfg(); txt = open(os.path.join(FWD, "macros.cfg")).read()
    assert C["tmc5160 stepper_z"]["run_current"] == "1.0" and "CURRENT=1.0\n" in txt and "CURRENT=1.85\n" in txt
    for s, amps in R.RUN_CURRENT.items():
        drv = next(v for k, v in C.items() if k.startswith("tmc") and k.endswith(s))
        assert float(drv["run_current"]) == amps, s


def test_an_empty_water_drawer_stops_only_the_wet_jobs(fw):
    R, S = fw
    for args, runs in ((["--touch-stones"], True), (["--calibrate", "--chambers", "0"], True), (["--home"], True), (["--chambers", "0"], False)):
        m = S.SimMachine(); m.buttons["water_low"] = "PRESSED"; m.v["paused"] = R.WATER_LOW                 # as printer.cfg leaves it after power-up with no water
        m.sleep = lambda s, m=m: (_ for _ in ()).throw(RuntimeError("waits")) if s == 2.0 else None
        if runs:
            R.job(m, R.build_args(args), json.loads(json.dumps(S.SIM_CAL)))
        else:
            with pytest.raises(RuntimeError, match="waits"):
                R.job(m, R.build_args(args), json.loads(json.dumps(S.SIM_CAL)))
    for st in ({"gcode_button water_low": {"state": "PRESSED"}, "gcode_button sump_full": {"state": "PRESSED"}},):
        with pytest.raises(R.PauseRequested, match="sump"):
            R.check_pause(st, wet=False)


def test_encoder_prints_the_angle_without_moving(fw, capsys):
    R, S = fw
    m = S.SimMachine(pitch=-3.0); cal = {"as5600_zero": None}
    assert R.encoder_report(m, cal)["as5600_deg"] == pytest.approx(34.0, abs=0.02) and not m.commands
    assert '"as5600_zero": 3' in capsys.readouterr().out


def test_guard_stops_on_a_jam_a_silent_cell_and_not_on_a_press(fw):
    import stinger_guard as SG
    class Fake:
        NOW = 0.0
        def __init__(self): self.t, self.down, self.cmd, self.out = 0.0, None, {}, False
        def get_printer(self): return self
        def getfloat(self, k, d, **kw): return d
        def get_reactor(self): return self
        def load_object(self, c, n): return self
        def lookup_object(self, n): return self
        def register_event_handler(self, e, f): f()
        def register_command(self, n, f, desc=""): self.cmd[n] = f
        def register_timer(self, f, t): self.timer = f
        def add_client(self, f): self.feed = f
        def monotonic(self): return self.t
        def get_counts_per_gram(self): return None
        def get_sensor(self): return self
        def get_mcu(self): return self
        def is_fileoutput(self): return False
        def invoke_shutdown(self, m): self.down = m
        def get_int(self, k, d): return d
        def error(self, m): return RuntimeError(m)
    def armed():
        f = Fake(); g = SG.StingerGuard(f)
        for i in range(5):
            f.t += 0.1; f.feed({"data": [(f.t, None, 960000 + i)]})
        g.cmd_GUARD_ARM(f); return f, g
    f, g = armed()
    f.feed({"data": [(1, None, 960000 - 44 * 4380)]}); assert f.down is None and abs(g.change + 44) < 0.1
    f.feed({"data": [(1, None, 960000 - 160 * 4380)]}); assert "jam" in f.down
    f, g = armed(); f.feed({"data": [(1, None, 960000 + 160 * 4380)]}); assert "jam" in f.down            # the other way too
    f, g = armed(); f.timer(f.t + 0.5); assert f.down is None
    f.timer(f.t + 1.2); assert "stopped talking" in f.down
    with pytest.raises(RuntimeError, match="no load cell"):
        f = Fake(); SG.StingerGuard(f).cmd_GUARD_ARM(f)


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
    ("output_pin spray_pump", "pin"): "P_MIST.-", ("output_pin rinse_pump", "pin"): "P_RINSE.-", ("output_pin air_pump", "pin"): "P_AIR.-",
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
    res, _ = checks.run_all(d, bom_text=open(os.path.join(EX, "bom_v6.csv")).read(), klipper_text=open(os.path.join(FWD, "printer.cfg")).read())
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
    over = txt.split("[homing_override]\n")[1].split("\n[")[0]
    assert over.startswith("axes: xyz\ngcode:\n") and over.rstrip().endswith("{% endif %}\n  Z_SAFE_CURRENT\n  GUARD_ARM ONLY_IF_OFF=1\n  G28 Y\n  G28 Z\n  G28 Y\n  G28 X")
    assert C["force_move"]["enable_force_move"] == "True"
    assert {s: {k: C[s][k] for k in v} for s, v in S.SETTINGS.items()} == S.SETTINGS
    assert S.PROVEN == " ".join(C[s][k] for s, k in R.PROVEN_PINS)
    assert C["controller_fan driver_fan"]["heater"] == "" and "endstop_pin" not in C["manual_stepper pitch"]
    assert "counts_per_gram" not in C["load_cell"] and C["load_cell"]["sample_rate"] == "10"
    v = C["gcode_macro _STINGER"]
    assert float(v["variable_z_swing"]) == R.SWING_Z and float(v["variable_y_swing"]) == R.SWING_Y


NEEDS_KLIPPER = pytest.mark.skipif(not os.environ.get("KLIPPER_DIR"), reason="set KLIPPER_DIR to a Klipper checkout with out/klipper.dict (STM32F446) to load the config and the dry-run G-code in Klipper itself")


def run_klipper(tmp, gcode, state="", change=None):
    """the config and this G-code in Klipper's own batch mode, with stinger_guard.py in extras/ as on the Pi -> (log, what the host sent to the board)"""
    k = os.environ["KLIPPER_DIR"]; tmp.mkdir(exist_ok=True)
    shutil.copytree(f"{k}/klippy", tmp / "klippy", ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True); shutil.copy(os.path.join(FWD, "stinger_guard.py"), tmp / "klippy" / "extras")
    for f in ("printer.cfg", "macros.cfg"):
        t = open(os.path.join(FWD, f)).read().replace("~/printer_data/config/stinger_state.cfg", str(tmp / "state.cfg"))
        (tmp / f).write_text(change(t) if change else t)
    (tmp / "state.cfg").write_text(f"[Variables]\ndirections = {state!r}\n")
    (tmp / "job.gcode").write_text("\n".join(gcode) + "\nREACHED_THE_END\n")          # no such command: Klipper names it in the log only if it got that far
    r = subprocess.run([sys.executable, "-B", "klippy/klippy.py", "printer.cfg", "-i", "job.gcode", "-o", "out.serial", "-v", "-d", f"{k}/out/klipper.dict"], cwd=tmp, capture_output=True, text=True, timeout=600)
    d = subprocess.run([sys.executable, "-B", "klippy/parsedump.py", f"{k}/out/klipper.dict", "out.serial"], cwd=tmp, capture_output=True, text=True, timeout=600)
    return r.stdout + r.stderr, d.stdout


def clean(log):
    return log.count('Unknown command:"REACHED_THE_END"') == 1 and log.count("Unknown command") == 1 and not re.search(r"Error evaluating|Config error|must home|Move out of range|Internal error|Error on|not proven|Z_JOB_CURRENT:|GUARD_ARM:", log)


@NEEDS_KLIPPER
@pytest.mark.parametrize("args", [["--chambers", "0-5"], ["--flatten"], ["--calibrate", "--chambers", "0-1"]])
def test_klipper_itself_runs_the_config_and_the_whole_job(args, tmp_path, fw):
    m, out, _ = go(fw, args, dish=(0.3,) * 3); assert not isinstance(out, Exception)
    # batch mode has no load cell, so its "calibrated" is given in the config; every other condition of Z_JOB_CURRENT is the real one
    log, _ = run_klipper(tmp_path / "k", m.commands, fw[1].PROVEN, lambda t: t.replace("sensor_orientation: normal", "counts_per_gram: 43\nreference_tare_counts: 0\nsensor_orientation: normal"))
    assert clean(log), log[-1500:]


def first_turns(dump):
    """{step pin: first direction bit the board was told}: what a motor really gets"""
    pin = dict(re.findall(r"config_stepper oid=(\d+) step_pin=(\w+)", dump)); out = {}
    for oid, d in re.findall(r"set_next_step_dir oid=(\d+) dir=(\d)", dump):
        out.setdefault(pin[oid], int(d))
    return out


@NEEDS_KLIPPER
def test_klipper_moves_unhomed_axes_for_the_proof_and_a_planted_reversed_z_stays_locked(tmp_path, fw):
    """the builder's answers come from the direction bits that Klipper itself sends to the board, on a machine whose Z motor is wired backwards"""
    R, S = fw
    STEP = {"z": "PF11", "y": "PG0", "x": "PF13", "pitch": "PG4", "geneva": "PF9"}
    flip = lambda t: t.replace("dir_pin: PG3", "dir_pin: !PG3")
    m, _, _ = prove(fw)                                                                   # the commands themselves do not depend on the wiring
    motion = [c for c in m.commands if not c.startswith("SAVE_VARIABLE")]
    log, dump = run_klipper(tmp_path / "a", motion); assert clean(log), log[-1500:]
    good = first_turns(dump); assert set(good) == set(STEP.values()), good
    log, dump = run_klipper(tmp_path / "b", motion, change=flip); assert clean(log)
    fixed = first_turns(dump)
    assert fixed[STEP["z"]] != good[STEP["z"]] and all(fixed[p] == good[p] for p in STEP.values() if p != STEP["z"])      # the ! turns Z and only Z
    # a machine with Z wired backwards: the head goes up on the OTHER bit
    up = {p: b for p, b in good.items()}; up[STEP["z"]] = 1 - up[STEP["z"]]
    def session(bits, dir_z):
        m = S.SimMachine(proven=False); m.settings["stepper_z"]["dir_pin"] = dir_z
        words = {"z": "ud", "y": "fb", "x": "ma", "pitch": "du", "geneva": "ca"}
        def ask(text):
            if "Which way" not in text:
                return m.builder(text)
            axis = m.seen_to_move[0]
            return words[axis][0 if bits[STEP[axis]] == up[STEP[axis]] else 1]
        return m, R.check_directions(m, {"as5600_zero": 1.0}, ask=ask)
    m, out = session(good, "PG3"); assert out["reversed"] == ["Z"]
    log, _ = run_klipper(tmp_path / "c", ["G28"], m.saved["directions"]); assert "directions not proven for this config" in log
    m, out = session(fixed, "!PG3"); assert out["proven"]
    save = [c for c in m.commands if c.startswith("SAVE_VARIABLE")][-1]
    log, _ = run_klipper(tmp_path / "d", [save, "G28"], "", flip); assert clean(log), log[-1500:]
    assert "!PG3" in (tmp_path / "d" / "state.cfg").read_text()                            # kept on disk
    log, _ = run_klipper(tmp_path / "e", ["G28"], m.saved["directions"], flip); assert clean(log)          # and good after a restart
    log, _ = run_klipper(tmp_path / "f", ["G28"], m.saved["directions"]); assert "directions not proven" in log        # the ! is taken out again: locked
