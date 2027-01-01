#!/usr/bin/env python3
"""STINGER job runner (Raspberry Pi 4). Sequences one set: for each chamber, hone, micro, back, burr, rinse, camera check, oil, index. Talks to Klipper
through Moonraker, reads the AS5600 on the Pi's I2C, takes the picture from the camera node on the bridge.

  python3 stinger_run.py --chambers 0-5          # sharpen the whole set
  python3 stinger_run.py --chambers 2 --dry      # the same program against sim_machine.py (simulated load cell); prints every command
  python3 stinger_run.py --touch-stones          # stone heights with the 1 in chisel (chamber 0), after new stones
  python3 stinger_run.py --calibrate             # back tilt and projection of each chisel
  python3 stinger_run.py --flatten               # dish map of all three stones, flatten the ones over 0.05 mm
  python3 stinger_run.py --home                  # safe start only: home, pitch sync, drum home
  python3 stinger_run.py --check-directions      # first motion ever: proves each axis and end stop, one at a time, before anything is homed
  python3 stinger_run.py --encoder               # prints the pitch encoder's angle. No motion, works with the 24 V off

Positions come from poses.json (tools/make_poses.py, measured from the CAD). Rules the code keeps:
- every way into and out of a pose is in enter() and leave(); tools/firmware_sweep.py clash-tests them against the CAD
- a press moves one step, waits until the motion has stopped and the cell's half-second window is fresh, then reads; missing, frozen or wrong-sign
  readings and travel past the limit stop the job and back the tool off
- nothing moves before the pitch zero is set, and no chisel is used before the hall sensor has found chamber 0. Only --check-directions moves before that
- G28 itself refuses until the directions are proven for the pins in the config (macros.cfg)
- the Z motor gets its job current only after homing, and only for the job; starts, jogs and homing run at the low one (printer.cfg)
Simulation only: no board, motor or load cell has been run with this.
"""
import argparse, json, math, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MOON = "http://127.0.0.1:7125"
POSES = json.load(open(HERE / "poses.json"))      # {mode: [pitch, trunnion z, drop, rise, table y, (table x)], ...}
PLAN = [  # (stone, mode, strokes, force N, x scrub mm)
    (0, "hone", 40, 30, 20), (1, "hone", 30, 30, 20), (2, "micro", 12, 15, 15), ("back", "back", 10, 20, 50), (2, "micro", 4, 10, 15)]
REHONE = PLAN[1:]                                # once more without the coarse stone when the camera still sees glint
WIDTH_IN = [1.0, 0.75, 0.625, 0.5, 0.375, 0.25]   # chamber k -> chisel width in inches (chamber 0 holds the 1 in chisel; stinger.py chambers())
MIN_FORCE = {"back": 10.0}                       # N. The back plate's springs are preloaded to 8 N: below that the plate is a rigid stop and no lower force can be set
MIN_FORCE_ELSE = 5.0                             # N, the stone bed's preload and about ten times the load cell's noise
DISH_LIMIT = 0.05                        # mm: flatten above this
EDGE_LIMIT = 0.14                        # part of the edge length that may glint before a re-hone. UNMEASURED: set it in the camera calibration
GLINT_LEVEL = 50                         # grey levels (of 255) over the dark background that count as glint. UNMEASURED, as above

# X axis: 2 mm lead screw, 17HS19-2004S1 speed chart ends at 1,200 rpm = 40 mm/s, so every move that changes X is fed at F1800 (30 mm/s).
X_FEED, Y_FEED, Z_FEED = 1800, 3000, 600
# Table X allowed per pose. Back: the felt is right of the plate, so the scrub stays within +/-65. Oil: the felt itself.
POSE_X_LIMITS = {"back": (-65.0, 65.0), "oil": (POSES["oil"][5] - 3.0, POSES["oil"][5] + 3.0)}
Z_BACK, Z_BACK_DEG = 421.0, 3.65         # mm, mm/deg: carriage height for getting under and out from under the bridge near pitch 0: 1.2 mm over the tongue, 1.3 mm under the felt.
#                                          The head turns about the trunnion, so the window moves with the pitch; at a fixed 421 chambers 1 and 5 meet the tongue from +0.3 deg on
WEAR_MAX = 9.0                           # mm: a stone worn more than this is finished. Below it the diamond plate meets the stone stops (10 mm), and the stops stand almost as high as the stone
SWING_Z, SWING_Y = POSES["swing"]["z"], POSES["swing"]["y"]


class MachineFault(RuntimeError):
    """something is wrong with the machine: the job stops."""


class SensorFault(MachineFault):
    """load cell missing, frozen, or the wrong sign."""


class TravelFault(MachineFault):
    """moved as far as the pose allows without reaching the force."""


class Stopped(MachineFault):
    """Klipper is down (e-stop, M112, lost board). No further command is sent."""


class PauseRequested(Exception):
    """water low, sump full or PAUSE_JOB."""


def wrap(deg):
    return (deg + 180.0) % 360.0 - 180.0


# ---------------------------------------------------------------- the real machine (sim_machine.SimMachine has the same five methods)
class RealMachine:
    dry = False

    def _get(self, path):
        import requests
        try:
            r = requests.get(f"{MOON}{path}", timeout=5); r.raise_for_status()
            return r.json()["result"]
        except Exception as e:
            raise Stopped(f"no answer from Klipper: {e}") from e

    def gcode(self, cmd):
        """returns when Klipper has run the script; raises Stopped when it refuses or is down."""
        import requests
        try:
            r = requests.post(f"{MOON}/printer/gcode/script", json={"script": cmd}, timeout=600)
        except Exception as e:
            raise Stopped(f"{cmd!r}: {e}") from e
        if r.status_code != 200:
            raise Stopped(f"{cmd!r}: {r.text[:300]}")

    def status(self):
        s = self._get("/printer/objects/query?load_cell&webhooks&toolhead&query_endstops&save_variables&configfile=settings&gcode_button%20water_low&gcode_button%20sump_full&gcode_macro%20_STINGER")["status"]
        if s.get("webhooks", {}).get("state") != "ready":
            raise Stopped(f"Klipper is {s.get('webhooks', {}).get('state')}: {s.get('webhooks', {}).get('state_message', '')[:200]}")
        return s

    def encoder_deg(self, bus=1, addr=0x36, samples=16):
        """raw trunnion angle 0..360, averaged (one count is 0.088 deg). A missing chip or magnet stops the job."""
        from smbus2 import SMBus
        raw = []
        try:
            with SMBus(bus) as b:
                if not b.read_byte_data(addr, 0x0B) & 0x20:                 # STATUS, bit MD: magnet detected
                    raise MachineFault("AS5600 sees no magnet")
                for _ in range(samples):
                    hi, lo = b.read_i2c_block_data(addr, 0x0E, 2)           # ANGLE register
                    raw.append(((hi & 0x0F) << 8 | lo) * 360.0 / 4096.0)
        except OSError as e:
            raise MachineFault(f"AS5600 does not answer: {e}") from e
        return (raw[0] + sum(wrap(r - raw[0]) for r in raw) / len(raw)) % 360.0

    def sleep(self, s):
        time.sleep(s)

    def picture(self, width_mm):
        """one grey frame from the camera node (Pi Zero 2 W on the bridge, camera_node.py): ring on and cover open only for the picture."""
        import io, os, urllib.request
        import numpy as np
        from PIL import Image
        base = os.environ.get("CAMERA_URL", "http://stinger-cam.local:8080")
        call = lambda p: urllib.request.urlopen(f"{base}{p}", timeout=10).read()
        try:
            call("/ring?on=1"); call("/cover?state=open")
            return np.asarray(Image.open(io.BytesIO(call("/still.jpg"))).convert("L"), float)
        finally:
            call("/cover?state=closed"); call("/ring?on=0")                 # never leave the window open to the next spray


# ---------------------------------------------------------------- load cell
CONTACT = 2.0           # N: the bed starts with about 5 N of spring preload, so a touch reads 5 N within a few hundredths of a mm
WRONG = -1.5            # N: a press that reads this much the other way has a reversed cell or the wrong direction
DRIFT = 3.0             # N: change since the last tare that may be drift; the springs are preloaded to 5 N and 8 N, so a contact always reads more
FREE_AIR = 1.5          # N: more than this right after a tare means the tool was already touching
SETTLE = 0.8            # s: Klipper's force_g is the mean of the last 0.5 s of samples, sent in 0.1 s batches
STALE_READS = 3         # identical (mean, min, max) this many times in a row: the cell has stopped talking (a live HX711 always has noise)
STANDOFF = 1.5          # mm before the expected contact where the search starts
SEARCH = 3.0            # mm past the expected contact before "no contact"
COARSE, FINE = 0.1, ((0.25, 0.02), (0.04, 0.004))       # mm: first search step; then (back off, step) for a height measurement
MIN_STEP = 0.02
STIFF = {"down": 6.24, "up": 4.0}         # N/mm: bed springs 4 x 1.56 (sim/v2_report.json); holder springs ASSUMED. Used only to size steps
COMP_MAX = {"hone": 6.5, "micro": 5.0, "back": 5.0, "flatten": 7.5}   # mm past contact: target force / stiffness + about 2 mm; the bed bottoms at 14
DIRECTION = {"hone": -1, "micro": -1, "flatten": -1, "back": +1}       # Z direction that presses: the back plate is ABOVE the chisel


class Press:
    """force reading with its checks, for one job."""

    def __init__(self, m):
        self.m, self.last, self.same, self.errors = m, None, 0, None

    def read(self, direction):
        """newtons of contact force, positive when pressing (direction -1 = the tool presses down, +1 = it presses up)."""
        self.m.sleep(SETTLE)
        st = self.m.status()
        check_pause(st, self.m.wet)
        lc = st.get("load_cell") or {}
        if not lc.get("is_calibrated") or lc.get("force_g") is None:
            raise SensorFault("load cell gives no force: not calibrated, not tared or not wired")
        if self.errors is not None and lc.get("errors", 0) > self.errors + 3:
            raise SensorFault("HX711 reports read errors: check its cable")
        self.errors = lc.get("errors", 0) if self.errors is None else self.errors
        now = (lc["force_g"], lc.get("min_force_g"), lc.get("max_force_g"))
        self.same = self.same + 1 if now == self.last else 1
        self.last = now
        if self.same >= STALE_READS:
            raise SensorFault(f"load cell reading is frozen at {lc['force_g']} g")
        return -direction * lc["force_g"] * 9.81 / 1000.0       # contact pushes the carriage up (+) when pressing down and down (-) when pressing up


WATER_LOW = "clean-water drawer low"


def check_pause(st, wet=True):
    """wet=False: the job sprays nothing (--home, --touch-stones, --calibrate), so an empty or absent clean-water drawer does not stop it. A full sump always does."""
    for b, why in (("gcode_button water_low", WATER_LOW), ("gcode_button sump_full", "sump drawer full")):
        if why == WATER_LOW and not wet:
            continue
        if (st.get(b) or {}).get("state", "PRESSED") == "PRESSED":          # a missing object counts as the fault
            raise PauseRequested(why)
    p = (st.get("gcode_macro _STINGER") or {}).get("paused")
    if p and (wet or str(p) != WATER_LOW):
        raise PauseRequested(str(p))


def press_to(m, force, mode, expect, touch_only=False, tare=True):
    """press the tool against the stone or plate of `mode` until the cell reads `force`. `expect` is the trunnion height of first contact.
    Returns (touch height, final height). Stops, backs off and raises on a bad reading or too much travel."""
    d = DIRECTION[mode]
    start = expect - d * STANDOFF
    k0 = STIFF["down" if d < 0 else "up"]
    P = m.press
    def go(z):
        m.gcode(f"G1 Z{z:.3f} F{120 if z != start else Z_FEED}\nM400")
    def search(z, step, limit):
        while True:
            z = round(z + d * step, 4)
            if d * (z - limit) > 0:
                raise TravelFault(f"{mode}: no contact within {SEARCH} mm of {expect:.2f}: stone or plate missing, wrong stone wear in calibration.json, or a dead load cell")
            go(z); f = P.read(d)
            if f < WRONG:
                raise SensorFault(f"{mode}: reads {f:.1f} N the wrong way while pressing: load cell sign reversed (sensor_orientation) or wrong direction")
            if f >= CONTACT:
                return z, f
    try:
        go(start)
        f = P.read(d)
        if tare and abs(f) <= DRIFT:
            m.sleep(SETTLE); m.gcode("LOAD_CELL_TARE"); f = P.read(d)
        if abs(f) > FREE_AIR:
            raise SensorFault(f"{mode}: {f:.1f} N before contact: already touching, or something rubs")
        limit = expect + d * SEARCH
        z, f = search(start, COARSE, limit)
        touch = z
        if touch_only:                                # again, slower each time, for the height itself
            for off, step in FINE:
                go(round(z - d * off, 4))
                if P.read(d) > CONTACT:
                    raise SensorFault(f"{mode}: still loaded after backing off: load cell stuck or the tool drags something along")
                z, f = search(round(z - d * off, 4), step, limit)
            return z, z
        k, last = k0, (z, f)
        while f < 0.95 * force:
            step = min(0.5, max(MIN_STEP, 0.7 * (force - f) / k))
            if abs(z + d * step - touch) > COMP_MAX[mode]:
                raise TravelFault(f"{mode}: {abs(z - touch):.1f} mm past contact and only {f:.1f} of {force} N")
            z = round(z + d * step, 4); go(z); f = P.read(d)
            if abs(z - last[0]) >= 0.3:
                if f - last[1] < 0.1 * k0 * abs(z - last[0]):
                    raise SensorFault(f"{mode}: {abs(z - last[0]):.2f} mm further and the force did not rise ({last[1]:.1f} to {f:.1f} N): load cell stuck")
                k, last = max(k0, (f - last[1]) / abs(z - last[0])), (z, f)
        if f > 1.5 * force + 8.0:
            raise TravelFault(f"{mode}: {f:.1f} N is far over the {force} N asked")
        return touch, z
    except (SensorFault, TravelFault):
        go(start)                                      # away from the contact, then stop
        raise


def hold_check(m, force, mode):
    """after each group of strokes: the force must still be there and not have run away."""
    m.gcode("M400")
    f = m.press.read(DIRECTION[mode])
    if not 0.25 * force <= f <= 2.0 * force + 10.0:
        raise SensorFault(f"{mode}: {f:.1f} N after strokes at {force} N")


# ---------------------------------------------------------------- ways in and out. Every one starts and ends at swing height with the table at Y 120.
def x_ok(mode, x):
    lo, hi = POSE_X_LIMITS.get(mode, (-107.0, 107.0))
    if not lo <= x <= hi:
        raise ValueError(f"X={x} is outside the clash-free range {lo}..{hi} for pose '{mode}'")
    return x


def under(p):
    """carriage height under the bridge at pitch p."""
    return round(Z_BACK + Z_BACK_DEG * p, 2)


def enter(m, mode, x, y=None):
    """swing height -> just clear of the work."""
    tz, ty = POSES[mode][1], POSES[mode][4] if y is None else y
    x = x_ok(mode, x)
    m.at = mode
    if mode in DIRECTION:                       # zero the load cell here, where nothing can touch: press_to compares with it before it tares again close to the work
        m.sleep(SETTLE); m.gcode("LOAD_CELL_TARE")
    if mode in ("back", "oil"):                 # rise first: at Z 410 the neighbouring chisels meet the tongue
        m.gcode(f"G90\nG1 X{x:.2f} F{X_FEED}\nG1 Z{under(m.pitch_cmd)} F{Z_FEED}\nG1 Y{ty:.2f} F{Y_FEED}\nM400")
    elif mode == "inspect":                     # go down first: at Z 375 to 410 the chisels above meet the tongue and the felt
        m.gcode(f"G90\nG1 X{x:.2f} F{X_FEED}\nG1 Z{tz:.2f} F{Z_FEED}\nG1 Y{ty:.2f} F{Y_FEED}\nM400")
    else:
        m.gcode(f"G90\nG1 X{x:.2f} F{X_FEED}\nG1 Y{ty:.2f} F{Y_FEED}\nM400")


def leave(m):
    """back to swing height by the way the pose was entered."""
    mode, m.at = m.at, "swing"
    if mode in ("back", "oil"):
        m.gcode(f"G90\nG1 Z{under(m.pitch_cmd)} F{Z_FEED}\nG1 Y{SWING_Y} F{Y_FEED}\nG1 Z{SWING_Z} F{Z_FEED}\nM400")
    elif mode == "inspect":
        m.gcode(f"G90\nG1 Y{SWING_Y} F{Y_FEED}\nG1 Z{SWING_Z} F{Z_FEED}\nM400")
    else:
        m.gcode(f"G90\nG1 Z{SWING_Z} F{Z_FEED}\nG1 Y{SWING_Y} F{Y_FEED}\nM400")


def wait_resume(m, why):
    """pumps off, wait for the drawer to be right and RESUME_JOB."""
    m.gcode(f'PAUSE_JOB REASON="{why}"')
    print(f"paused: {why}. Fix it, then run RESUME_JOB.")
    while True:
        m.sleep(2.0)
        try:
            check_pause(m.status(), m.wet); return
        except PauseRequested:
            pass


def guarded(m, work):
    """run work(); on a pause, leave the pose safely, wait, and run it again from its start. work() keeps its own progress."""
    while True:
        try:
            check_pause(m.status(), m.wet)
            r = work(); leave(m)
            return r
        except PauseRequested as e:
            leave(m); wait_resume(m, str(e))
        except Stopped:
            raise
        except MachineFault:
            leave(m)                                   # do not stay pressed on the stone
            raise


# ---------------------------------------------------------------- pitch
PITCH_TOL = 0.05                         # deg
PITCH_MAX_CORRECTION = 2.0               # deg: more than this means a wrong zero, reversed sensor or slipped drive


def pitch_now(m, cal):
    return wrap(cal.get("as5600_sign", 1) * (m.encoder_deg() - cal["as5600_zero"]))


def trim_pitch(m, target, cal):
    """closed loop on the trunnion: nudge the worm until the encoder agrees. The correction accumulates on the commanded position, and the loop
    stops instead of driving far on a bad reading."""
    commanded = target
    for attempt in range(5):
        err = wrap(target - pitch_now(m, cal))
        if abs(err) < PITCH_TOL:
            return
        if attempt == 4:
            break
        commanded += err
        if abs(commanded - target) > PITCH_MAX_CORRECTION:
            raise MachineFault(f"pitch {target}: needs {commanded - target:+.2f} deg of correction; check zero, sensor direction and key")
        m.gcode(f"MANUAL_STEPPER STEPPER=pitch MOVE={commanded:.3f} SPEED=2\nM400")
    raise MachineFault(f"pitch won't settle at {target}")


def set_pitch(m, target, cal):
    m.gcode(f"SET_PITCH DEG={target}\nM400"); m.pitch_cmd = target
    trim_pitch(m, target, cal)


def trimmed(pitch, mode, k, cal):
    """commanded pitch = nominal + the measured error of that pose + the measured error of that chamber's guide."""
    return round(pitch + cal.get("pose_trim_deg", {}).get(mode, 0.0) + cal.get("chamber_trim_deg", [0.0] * 6)[k], 3)


# ---------------------------------------------------------------- start
def check_wear(cal):
    for s, w in enumerate(cal["stone_wear_mm"]):
        if w > WEAR_MAX:
            raise MachineFault(f"stone {s} is worn {w:.1f} mm (limit {WEAR_MAX}): fit a new one and set its stone_wear_mm to 0")


def check_calibration(cal):
    """refuse before anything moves."""
    check_wear(cal)
    if not isinstance(cal.get("as5600_zero"), (int, float)) or isinstance(cal.get("as5600_zero"), bool):
        raise MachineFault("pitch is not calibrated: set as5600_zero in calibration.json (BUILD.md, section 15, pitch zero; `--encoder` prints the angle)")


PROVEN_PINS = [("stepper_x", "dir_pin"), ("stepper_y", "dir_pin"), ("stepper_z", "dir_pin"), ("manual_stepper pitch", "dir_pin"), ("manual_stepper geneva", "dir_pin"),
               ("stepper_x", "endstop_pin"), ("stepper_y", "endstop_pin"), ("stepper_z", "endstop_pin")]       # the same list, in the same order, as [homing_override] in macros.cfg


def pins_now(st):
    """the config lines a direction proof belongs to. Change one and the proof is void."""
    c = (st.get("configfile") or {}).get("settings") or {}
    try:
        return " ".join(c[s][k] for s, k in PROVEN_PINS)
    except KeyError as e:
        raise MachineFault(f"Klipper's config has no {e}") from e


def check_directions_proven(st):
    if ((st.get("save_variables") or {}).get("variables") or {}).get("directions") != pins_now(st):
        raise MachineFault("directions are not proven for the pins in printer.cfg: run python3 stinger_run.py --check-directions")


# name, run current A for the test, move there, move back, what to watch, {answer: words}, the right answer, config section
DIRECTIONS = [
    ("Z", 1.0, "FORCE_MOVE STEPPER=stepper_z DISTANCE=2 VELOCITY=1 ACCEL=20", "FORCE_MOVE STEPPER=stepper_z DISTANCE=-2 VELOCITY=1 ACCEL=20",
     "the head (2 mm)", {"u": "up", "d": "down"}, "u", "stepper_z"),
    ("Y", 0.8, "FORCE_MOVE STEPPER=stepper_y DISTANCE=5 VELOCITY=5 ACCEL=50", "FORCE_MOVE STEPPER=stepper_y DISTANCE=-5 VELOCITY=5 ACCEL=50",
     "the stone table (5 mm)", {"f": "to the front, away from the tower", "b": "to the back, towards the tower"}, "f", "stepper_y"),
    ("X", 0.6, "FORCE_MOVE STEPPER=stepper_x DISTANCE=5 VELOCITY=5 ACCEL=50", "FORCE_MOVE STEPPER=stepper_x DISTANCE=-5 VELOCITY=5 ACCEL=50",
     "the stones (5 mm sideways)", {"m": "towards the X motor", "a": "away from the X motor"}, "m", "stepper_x"),
    ("pitch", 1.5, "MANUAL_STEPPER STEPPER=pitch SET_POSITION=0\nMANUAL_STEPPER STEPPER=pitch MOVE=5 SPEED=2", "MANUAL_STEPPER STEPPER=pitch MOVE=0 SPEED=2",
     "the front end of the drum, where the chisels' edges will be (5 degrees)", {"d": "down, towards the stones", "u": "up"}, "d", "manual_stepper pitch"),
    ("drum", 1.2, "MANUAL_STEPPER STEPPER=geneva SET_POSITION=0\nMANUAL_STEPPER STEPPER=geneva MOVE=360 SPEED=40", "MANUAL_STEPPER STEPPER=geneva MOVE=0 SPEED=40",
     "the drum, standing in front of the machine and looking at the tower (one step of 60 degrees)", {"c": "clockwise", "a": "anticlockwise"}, "c", "manual_stepper geneva")]
RUN_CURRENT = {"stepper_x": 1.2, "stepper_y": 1.7, "stepper_z": 1.0, "manual_stepper pitch": 2.1, "manual_stepper geneva": 1.2}        # as printer.cfg
SWITCHES = [("x", "X", "on the table, at the side away from the X motor"), ("y", "Y", "on the base, at the front"), ("z", "Z", "at the top of the tower")]


def check_directions(m, cal, ask=input):
    """guided proof that every axis turns the way the config says and every end stop is on its own axis. Works on a machine that has never been homed: FORCE_MOVE
    and MANUAL_STEPPER need no home. The builder says what moved and is not told what was expected. The proof is stored in Klipper only when everything is right."""
    def question(text, keys):
        while True:
            a = ask(f"{text} ").strip().lower()[:1]
            if a in keys:
                return a
            print("  please answer " + ", ".join(keys))
    set_current = lambda sec, a: m.gcode(f"SET_TMC_CURRENT STEPPER={sec.split()[-1]} CURRENT={a}")
    print("""Before you start, motors off: no chisels in the drum. Turn the Z screw by hand until the head hangs at least 30 mm
above everything, then put a wood block under it with 10 mm of air. Push the table to the middle of its travel. Turn the cradle level. One hand on the e-stop.""")
    if question("Ready? y/n", "yn") == "n":
        return {"proven": False}
    wrong, still = [], []
    now = pins_now(m.status())
    m.gcode("SAVE_VARIABLE VARIABLE=directions VALUE=\"''\"\nSET_GCODE_VARIABLE MACRO=_STINGER VARIABLE=drum_homed VALUE=False\nGUARD_ARM")
    def encoder():
        try:
            return m.encoder_deg()
        except MachineFault as e:
            print(f"  (pitch encoder not used: {e})")
    try:
        for name, amps, there, back, what, words, right, sec in DIRECTIONS:
            set_current(sec, amps)
            print(f"\n{name}: watch {what}.")
            e0 = encoder() if name == "pitch" else None
            while True:
                ask("  Press Enter, then it moves once. ")
                m.gcode(there + "\nM400")
                e1 = encoder() if e0 is not None else None
                a = question("  Which way did it go? " + ", ".join(f"{k} = {w}" for k, w in words.items()) + ", n = it did not move, r = show me again", [*words, "n", "r"])
                m.gcode(back + "\nM400")
                if a != "r":
                    break
            set_current(sec, RUN_CURRENT[sec])
            if a == "n":
                still.append(name)
                print("  Not proven. Check the motor plug, the driver and its jumpers, and that the 24 V is on.")
            elif a != right:
                wrong.append(name)
                print(f"  {name} IS REVERSED. In printer.cfg, [{sec}], add a ! in front of the pin at dir_pin, or take it away if there is one.")
            elif e0 is not None and e1 is not None:
                turned = wrap(e1 - e0)
                if abs(abs(turned) - 5.0) > 1.5:
                    still.append("pitch encoder")
                    print(f"  The encoder saw {turned:+.1f} degrees instead of 5: check its magnet and the key of the worm drive.")
                else:
                    cal["as5600_sign"] = 1 if turned > 0 else -1
        print("\nEnd stops. Press each one with a finger and hold it.")
        def pressed():
            m.gcode("M400\nQUERY_ENDSTOPS")
            q = m.status().get("query_endstops", {}).get("last_query", {})
            return sorted(k for k in "xyz" if q.get(k, 1))
        for key, name, where in SWITCHES:
            ask(f"  Hold the {name} switch ({where}), then press Enter. ")
            got = pressed()
            ask("  Let go, then press Enter. ")
            free = pressed()
            if got != [key] or free:
                still.append(f"{name} end stop")
                print(f"  Held, Klipper saw {got or 'nothing'}; let go, {free or 'nothing'}. It should be ['{key}'], then nothing. Check plug, socket and the C and NC contacts.")
    finally:
        try:                                     # FORCE_MOVE goes behind Klipper's back, so nothing may count as homed
            m.gcode("SET_KINEMATIC_POSITION CLEAR_HOMED=XYZ\n" + "\n".join(f"SET_TMC_CURRENT STEPPER={s.split()[-1]} CURRENT={a}" for s, a in RUN_CURRENT.items()))
        except Stopped:
            pass
    if wrong or still:
        print("\nNOT PROVEN: " + ", ".join(wrong + still) + ". G28 stays locked. Put it right, FIRMWARE_RESTART, and run this again from the start.")
        return {"proven": False, "reversed": wrong, "not_proven": still}
    m.gcode(f"SAVE_VARIABLE VARIABLE=directions VALUE=\"'{now}'\"")
    print("\nAll directions and end stops are proven. G28 is unlocked. It locks again if a dir_pin or endstop_pin line changes.")
    return {"proven": True, "as5600_sign": cal["as5600_sign"]}


def encoder_report(m, cal):
    """what the pitch zero step needs: the angle to write down, and the pitch it means once the zero is set."""
    raw = round(m.encoder_deg(), 2)
    out = {"as5600_deg": raw}
    if isinstance(cal.get("as5600_zero"), (int, float)):
        out["pitch_deg"] = round(wrap(cal.get("as5600_sign", 1) * (raw - cal["as5600_zero"])), 2)
    print(f"AS5600 angle: {raw:.2f} degrees" + (f"  (pitch {out['pitch_deg']:+.2f})" if "pitch_deg" in out else f"\nWith the guide face level, write this in calibration.json:  \"as5600_zero\": {raw:.2f}"))
    return out


CRANK_STEP = 10.0                        # deg of crank per look at the hall sensor


def hall(m):
    m.gcode("M400\nQUERY_ENDSTOPS")
    q = m.status().get("query_endstops", {}).get("last_query", {})
    if "manual_stepper geneva" not in q:
        raise MachineFault("Klipper does not report the Geneva hall sensor")
    return bool(q["manual_stepper geneva"])


def home_drum(m):
    """find chamber 0. The hall sensor sees the magnet on the Geneva wheel while chamber 0 is in place, from the last part of the crank turn that brings
    it in to the first part of the turn that takes it out. The middle of that is the crank parked half a turn from the pin: drum locked."""
    step = lambda d: m.gcode(f"MANUAL_STEPPER STEPPER=geneva SET_POSITION=0\nMANUAL_STEPPER STEPPER=geneva MOVE={d:.1f} SPEED=60\nM400")
    def walk(d, want, most):
        n = 0.0
        while hall(m) is not want:
            if n >= most:
                raise MachineFault(f"Geneva hall sensor still {'off' if want else 'on'} after {most:.0f} deg of crank: check magnet, sensor and coupling")
            step(d); n += CRANK_STEP
        return n
    walk(-CRANK_STEP, False, 360.0)                               # off the magnet first, whatever the crank was doing
    m.gcode("MANUAL_STEPPER STEPPER=geneva SET_POSITION=0\nMANUAL_STEPPER STEPPER=geneva MOVE=2520 SPEED=60 STOP_ON_ENDSTOP=home\nM400")    # up to 7 turns
    if not hall(m):
        raise MachineFault("Geneva hall sensor let go again right after it triggered")
    width = walk(CRANK_STEP, False, 400.0)
    if not 200.0 <= width <= 350.0:
        raise MachineFault(f"Geneva hall sensor was on for {width:.0f} deg of crank, expected 240 to 320: magnet or sensor moved")
    step(-width / 2.0)
    if not hall(m):
        raise MachineFault("drum is not at chamber 0 after homing")
    m.gcode("SET_GCODE_VARIABLE MACRO=_STINGER VARIABLE=drum_homed VALUE=True\nMANUAL_STEPPER STEPPER=geneva SET_POSITION=0")
    m.chamber = 0


def start(m, cal):
    """from any place an e-stop or a power cut can leave the machine. The [homing_override] in printer.cfg does Y+ first at the height it finds (that slides the
    table, bridge and stones out from under the head), then Z up, Y, X."""
    check_calibration(cal)
    st = m.status()
    check_directions_proven(st)
    lc = st.get("load_cell") or {}
    if not lc.get("is_calibrated"):
        raise SensorFault("load cell is not calibrated (LOAD_CELL_CALIBRATE)")
    here = pitch_now(m, cal)
    if not -95.0 <= here <= 35.0:
        raise MachineFault(f"trunnion reads {here:.1f} deg, outside -95 to 35: wrong as5600_zero or sensor")
    m.gcode(f"SET_GCODE_VARIABLE MACRO=_STINGER VARIABLE=drum_homed VALUE=False\nMANUAL_STEPPER STEPPER=pitch SET_POSITION={here:.3f}")
    m.gcode("G28")
    m.gcode(f"G90\nG1 Y{SWING_Y} F{Y_FEED}\nG1 Z{SWING_Z} F{Z_FEED}\nM400")
    m.at = "swing"
    set_pitch(m, 0.0, cal)
    home_drum(m)


def index_to(m, k, cal):
    if k != m.chamber:
        set_pitch(m, 0.0, cal)
        m.gcode(f"INDEX N={(k - m.chamber) % 6}\nM400"); m.chamber = k


# ---------------------------------------------------------------- expected contact heights
SEAT_U = -22.0                            # middle of the guide face (u -40 to -4): a chisel that is tilted in its guide tilts about here


def expected(mode, cal, stone=None, x=0.0, k=None, pitch=None):
    """trunnion height of first contact, from the CAD, the stone wear, the commanded pitch and chamber k's measured tilt and projection."""
    g, c = POSES["geometry"], POSES["contact_z"]
    if mode == "flatten":                     # the 254 mm plate rests on the highest stone under it
        return c[mode] - min(cal["stone_wear_mm"][s] for s in under_plate(x))
    if mode not in ("hone", "micro", "back"):
        return c[mode]
    tilt = 0.0 if k is None else cal["chamber_trim_deg"][k]
    u_tip = g["proj"] + (0.0 if k is None else cal["projection_err_mm"][k])
    pitch = trimmed(POSES[mode][0], mode, k, cal) if pitch is None and k is not None else POSES[mode][0] if pitch is None else pitch
    a = math.radians(-pitch)
    def z(u):                                 # height of the chisel's back at u, relative to the trunnion
        return math.sin(a) * (u - g["u_t"]) + math.cos(a) * ((u - SEAT_U) * math.tan(math.radians(tilt)) - g["v_t"])
    if mode == "back":                        # the plate is above: it meets the back at the tip or at the plate's rear edge, whichever is higher
        plate = POSES["points"]["back_plate"]
        return plate[2] - max(z(u_tip), z(plate[1] + POSES["back"][4] - g["trunnion_y"] + g["u_t"]))
    return g["stone_top"] - cal["stone_wear_mm"][stone] - z(u_tip)


def under_plate(x):
    return [s for s, sx in enumerate(POSES["stone_x"]) if abs(x - sx) < 127.0 + POSES["geometry"]["stone_half"][0]]


# ---------------------------------------------------------------- honing
def spray(m, ms):
    m.gcode(f"SPRAY MS={ms}")


def strokes(m, stone, k0, n, xs):
    """n honing strokes at constant height (the bed springs hold the force), numbers k0 to k0+n-1."""
    y = POSES["hone"][4]; sx = POSES["stone_x"][stone]
    L = []
    for k in range(k0, k0 + n):
        L += [f"G1 X{x_ok('hone', sx + (xs if k % 2 else -xs)):.2f} Y{y - 70:.2f} F3600", f"G1 Y{y + 70:.2f} F3600"]
    m.gcode("\n".join(L))


GROUP = 8                                 # strokes between force, pause and water checks


def work_pass(m, k, step, cal):
    """one plan row. Progress is kept over a pause."""
    stone, mode, n, f, xs = step
    f = round(max(MIN_FORCE.get(mode, MIN_FORCE_ELSE), f * WIDTH_IN[k]), 1)       # PLAN forces are for the 1 in chisel; scale with width so pressure stays level (Preston)
    p = trimmed(POSES[mode][0], mode, k, cal)
    set_pitch(m, p, cal)
    done = [0]
    def back():
        enter(m, "back", POSES["back"][5])
        press_to(m, f, "back", expected("back", cal, k=k))
        while done[0] < n:
            m.gcode(f"G1 X{x_ok(mode, xs)} F{X_FEED}\nG1 X{x_ok(mode, -xs)} F{X_FEED}")
            done[0] += 1
            if done[0] % 5 == 0 or done[0] == n:
                hold_check(m, f, mode)
    def hone():
        enter(m, mode, POSES["stone_x"][stone])
        spray(m, 800)
        press_to(m, f, mode, expected(mode, cal, stone, k=k))
        while done[0] < n:
            g = min(GROUP, n - done[0])
            strokes(m, stone, done[0], g, xs)
            done[0] += g
            hold_check(m, f, mode)
            spray(m, 300)
    guarded(m, back if mode == "back" else hone)
    return dict(stone=stone, mode=mode, n=n, force=f)


# ---------------------------------------------------------------- camera and oil
def edge_score(img, width_mm, shift_mm=0.0, frame_width_mm=None):
    """part of the chisel's edge length (0 to 1) that returns light. A sharp edge is dark at this angle; flats, chips and a wire edge glint.
    The edge lies on the middle row of the frame (the stage puts it on the lens axis); a longer chisel sits lower by the measured projection error.
    Only the columns the chisel covers are judged, so a 1/4 in chisel can fail as easily as a 1 in one. Pure function."""
    import numpy as np
    cam = POSES["camera"]
    h, w = img.shape
    if img.std() < 0.5:
        raise MachineFault("camera picture is blank")
    if not 1.2 < w / h < 1.45:
        raise MachineFault(f"camera picture is {w} x {h}; the scale is for the full 4:3 sensor")
    px = w / (frame_width_mm or cam["frame_mm"][0])
    row = h / 2 + shift_mm * cam["image_shift_per_mm"] * px
    half = 2.0 * px                                                    # +/-2 mm: focus and projection leave the edge inside this
    a = int(w / 2 - 0.45 * width_mm * px); b = int(w / 2 + 0.45 * width_mm * px)
    band = img[max(0, int(row - half)):int(row + half), a:b]
    bg = float(np.median(band))
    if bg > 128:
        raise MachineFault("camera picture is overexposed")
    return float((band > bg + GLINT_LEVEL).any(axis=0).mean())


def inspect(m, k, cal):
    set_pitch(m, trimmed(POSES["inspect"][0], "hone", k, cal), cal)
    def look():
        enter(m, "inspect", POSES["inspect"][5])
        m.gcode("RINSE_DRY\nM400")
        w = WIDTH_IN[k] * 25.4
        return edge_score(m.picture(w), w, cal["projection_err_mm"][k], cal.get("frame_width_mm"))
    return guarded(m, look)


def oil(m, k, cal):
    """camellia: the felt beside the diamond plate, pressed 2 mm onto the chisel's back, wiped 16 mm towards the edge.
    Never the other way: 8 mm behind this table position the guide wedges are in the tongue."""
    set_pitch(m, trimmed(POSES["oil"][0], "back", k, cal), cal)
    z, y = expected("back", cal, k=k), POSES["oil"][4]             # where the back would meet the diamond face: 2 mm into the felt
    def wipe():
        enter(m, "oil", POSES["oil"][5])
        m.gcode(f"G1 Z{z:.2f} F300\n" + "\n".join(f"G1 Y{y + d:.2f} F1200" for d in (16, 0, 16, 0)) + "\nM400")
    guarded(m, wipe)


def chamber(m, k, cal):
    log = dict(chamber=k, t0=time.time(), steps=[work_pass(m, k, s, cal) for s in PLAN])
    log["edge_score"] = inspect(m, k, cal)
    if log["edge_score"] > EDGE_LIMIT:
        log["rehone"] = True
        log["steps"] += [work_pass(m, k, s, cal) for s in REHONE]
        log["edge_score"] = inspect(m, k, cal)
        if log["edge_score"] > EDGE_LIMIT:
            log["failed"] = True
            print(f"chamber {k}: edge still glints over {log['edge_score']:.0%} of its length after a second pass; look at it by hand")
    oil(m, k, cal)
    return log


# ---------------------------------------------------------------- calibration
PROJ_TOL = 1.0                           # mm: projection error allowed (wedge clearance and camera band are checked for it)
MAX_TRIM = 0.5                           # deg: back tilt more than this means a badly seated chisel
KINK_MIN = 0.3                           # mm/deg, see kink(): half of what the plate's and the edge's distances from the trunnion give
SWEEP = (0.5, 0.05)                      # back-tilt sweep: +/- range deg, pitch step deg


def back_parallel_angle(samples):
    """pitch at which the chisel's back lies flat on the stone, from (pitch_deg, touch_z_mm) pairs of a sweep about the back pose.
    Off parallel the stone touches one end of the exposed back or the other, so touch height vs pitch is two lines meeting at a kink;
    fit z = z0 + a (p - k) for p < k and z0 + b (p - k) for p > k by least squares over a grid of k, refined to 0.001 deg. Pure function."""
    import numpy as np
    p = np.array([s[0] for s in samples], float); z = np.array([s[1] for s in samples], float)
    def fit(k):
        A = np.column_stack([np.ones_like(p), np.minimum(p - k, 0.0), np.maximum(p - k, 0.0)])
        sol, res, *_ = np.linalg.lstsq(A, z, rcond=None)
        return float(((A @ sol - z) ** 2).sum())
    lo, hi = p.min(), p.max()
    ks = np.linspace(lo, hi, 201)
    best = ks[int(np.argmin([fit(k) for k in ks]))]
    fine = np.linspace(best - (hi - lo) / 200, best + (hi - lo) / 200, 41)
    return round(float(fine[int(np.argmin([fit(k) for k in fine]))]), 3)


def kink(samples, at):
    """mm/deg by which the slope of touch height against pitch drops at `at`. About 0.55 when the back came flat there; near 0 when it never did in the sweep,
    and then the fitted angle means nothing."""
    import numpy as np
    low, high = [q for q in samples if q[0] <= at + 0.01], [q for q in samples if q[0] >= at - 0.01]
    if min(len(low), len(high)) < 3:
        return 0.0
    return float(np.polyfit(*zip(*low), 1)[0] - np.polyfit(*zip(*high), 1)[0])


def projection_error(z_touch, z_cad, pitch_deg):
    """projection error (mm, + = blade sticks out further) from the hone-pose touch-off height against the expected contact height:
    the tip moves along the blade, which runs at pitch_deg to the stone, so a longer blade touches higher by dP sin(pitch)."""
    return round((z_touch - z_cad) / math.sin(math.radians(pitch_deg)), 3)


def touch_stones(m, cal):
    """stone heights with the 1 in chisel in chamber 0, which the jig set to 38.10 mm. They become stone_wear_mm; every other chisel is compared with them."""
    index_to(m, 0, cal)
    set_pitch(m, trimmed(POSES["hone"][0], "hone", 0, cal), cal)
    cal["projection_err_mm"][0] = 0.0
    for s, sx in enumerate(POSES["stone_x"]):
        def touch():
            enter(m, "hone", sx)
            return press_to(m, CONTACT, "hone", expected("hone", cal, s, k=0), touch_only=True)[0]
        z = guarded(m, touch)
        cal["stone_wear_mm"][s] = round(cal["stone_wear_mm"][s] + expected("hone", cal, s, k=0) - z, 3)
    check_wear(cal)
    return {"stone_wear_mm": cal["stone_wear_mm"]}


def back_tilt(m, k, cal):
    """back-tilt sweep on the diamond plate -> chamber_trim_deg[k]. Stops on a seating error."""
    index_to(m, k, cal)
    rng, step = SWEEP
    p0 = POSES["back"][0] + cal.get("pose_trim_deg", {}).get("back", 0.0)
    cal["chamber_trim_deg"][k] = 0.0
    set_pitch(m, p0, cal)
    samples = []
    def turn(p):
        m.gcode(f"G1 Z{under(max(p, m.pitch_cmd))} F{Z_FEED}\nMANUAL_STEPPER STEPPER=pitch MOVE={p:.3f} SPEED=2\nM400"); m.pitch_cmd = p
    def sweep():
        samples.clear()
        enter(m, "back", POSES["back"][5])
        try:
            for j in range(int(round(2 * rng / step)) + 1):
                p = round(p0 - rng + j * step, 3)
                turn(p); trim_pitch(m, p, cal)
                samples.append((p - p0, press_to(m, CONTACT, "back", expected("back", cal, pitch=p), touch_only=True)[0]))
        except PauseRequested:
            turn(p0); raise
        turn(p0)
    guarded(m, sweep)
    trim = back_parallel_angle(samples)
    if kink(samples, trim) < KINK_MIN:
        raise MachineFault(f"chamber {k}: the back never came flat within +/-{rng} deg; reseat the chisel (back flat on the face, jaw tight)")
    if abs(trim) > MAX_TRIM - 2 * step + 1e-9:          # nearer the end of the sweep one side of the V has too few points to fit
        raise MachineFault(f"chamber {k}: back is {trim:+.2f} deg off the guide; reseat the chisel (back flat on the face, jaw tight)")
    cal["chamber_trim_deg"][k] = trim
    return trim


def calibrate_chamber(m, k, cal):
    """after loading chamber k: (1) back tilt; (2) touch the 3,000 stone -> projection error against chamber 0 (chamber 0 itself sets the stone heights).
    Stops on a seating or projection error instead of honing a wrong bevel."""
    trim = back_tilt(m, k, cal)
    if k == 0:
        return {"chamber": 0, "trim_deg": trim, **touch_stones(m, cal)}
    set_pitch(m, trimmed(POSES["hone"][0], "hone", k, cal), cal)
    cal["projection_err_mm"][k] = 0.0
    z_cad = expected("hone", cal, 1, k=k)
    def touch():
        enter(m, "hone", POSES["stone_x"][1])
        return press_to(m, CONTACT, "hone", z_cad, touch_only=True)[0]
    dP = projection_error(guarded(m, touch), z_cad, POSES["hone"][0])
    if abs(dP) > PROJ_TOL:
        raise MachineFault(f"chamber {k}: projection is {dP:+.2f} mm off chamber 0's 38.10; reset it on the jig")
    cal["projection_err_mm"][k] = dP
    return {"chamber": k, "trim_deg": trim, "projection_err_mm": dP}


# ---------------------------------------------------------------- flattening
def flatten(m, cal, n=30):
    """dish map: touch each stone at 5 points along its length with the 1 in chisel; flatten the dished ones on the cradle-back diamond plate at pitch -90,
    pressing on the pull stroke only (one-way worm load). The plate is wider than one stone, so it always works the highest stones under it first."""
    index_to(m, 0, cal)
    y0 = POSES["hone"][4]
    report = {}
    def dish_map(stone, sx):
        set_pitch(m, trimmed(POSES["hone"][0], "hone", 0, cal), cal)
        zs = []
        def touch():
            zs.clear()
            enter(m, "hone", sx, y0 - 70)
            e = expected("hone", cal, stone, k=0)
            for dy in (-70, -35, 0, 35, 70):
                m.gcode(f"G1 Z{e + 3:.3f} F{Z_FEED}\nG1 Y{y0 + dy:.2f} F{Y_FEED}\nM400")
                zs.append(press_to(m, CONTACT, "hone", e, touch_only=True)[0])
        guarded(m, touch)
        cal["stone_wear_mm"][stone] = round(cal["stone_wear_mm"][stone] + expected("hone", cal, stone, k=0) - sum(zs) / 5, 3)
        check_wear(cal)
        return list(zs), round((zs[0] + zs[-1]) / 2 - min(zs[1:4]), 3)
    for stone, sx in enumerate(POSES["stone_x"]):
        zs, dish = dish_map(stone, sx)
        report[stone] = dict(touch_z=zs, dish_mm=dish)
        if dish <= DISH_LIMIT:
            continue
        set_pitch(m, POSES["flatten"][0], cal)
        fy, done = POSES["flatten"][4], [0]
        def grind():
            enter(m, "flatten", sx, fy + 35)
            e, tare = expected("flatten", cal, x=sx), True
            while done[0] < n:
                if done[0] % GROUP == 0:
                    spray(m, 300)
                e, z = press_to(m, 40.0, "flatten", e, tare=tare); tare = False         # tare once, in free air; 40 N keeps 2 x spare torque on the stroke motor
                m.gcode(f"G1 Y{fy - 35:.2f} F1800")                                      # loaded pull stroke
                hold_check(m, 40.0, "flatten")
                m.gcode(f"G1 Z{e + 7:.3f} F{Z_FEED}\nG1 Y{fy + 35:.2f} F3600\nM400")      # lift 12 mm or more from the pressed height: clear of the stone
                done[0] += 1
        guarded(m, grind)
        report[stone]["dish_after_mm"] = dish_map(stone, sx)[1]
    return report


# ---------------------------------------------------------------- command line
def build_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--chambers", default="0-5"); ap.add_argument("--dry", action="store_true"); ap.add_argument("--flatten", action="store_true")
    ap.add_argument("--home", action="store_true"); ap.add_argument("--touch-stones", action="store_true")
    ap.add_argument("--calibrate", action="store_true", help="per-chisel back-tilt sweep and projection touch-off for the chambers, saved to calibration.json")
    ap.add_argument("--check-directions", action="store_true", help="guided: proves the direction of every axis and every end stop before the first G28")
    ap.add_argument("--encoder", action="store_true", help="print the AS5600 angle of the pitch axis; moves nothing")
    return ap.parse_args(argv)


def job(m, a, cal):
    """the whole program on machine m; returns the log."""
    m.press = Press(m)
    m.wet = not (a.home or a.touch_stones or a.calibrate)
    if not a.home and cal.get("z_hold_tested") is not True:
        raise MachineFault("first fit the safety link and do the e-stop hold test (BUILD.md, section 15), then set z_hold_tested to true in calibration.json")
    lo, _, hi = a.chambers.partition("-")
    ks = list(range(int(lo), int(hi or lo) + 1))
    start(m, cal)
    if a.home:
        return {"chamber": m.chamber}
    m.gcode("Z_JOB_CURRENT")
    try:
        out = _work(m, a, cal, ks)
    except Stopped:
        raise                                    # the board is down; it starts again at the low current
    except BaseException:
        m.gcode("M400\nZ_SAFE_CURRENT")
        raise
    m.gcode("M400\nZ_SAFE_CURRENT")
    return out


def _work(m, a, cal, ks):
    if a.touch_stones:
        out = touch_stones(m, cal)
    elif a.flatten:
        out = flatten(m, cal)
    elif a.calibrate:
        out = [calibrate_chamber(m, k, cal) for k in ks]
    else:
        out = []
        for k in ks:
            index_to(m, k, cal)
            out.append(chamber(m, k, cal))
    set_pitch(m, 0.0, cal)
    index_to(m, 0, cal)
    return out


def main(argv=None):
    a = build_args(argv)
    if a.dry:
        from sim_machine import SimMachine, SIM_CAL
        m, cal = SimMachine(echo=True), json.loads(json.dumps(SIM_CAL))
    else:
        m, cal = RealMachine(), json.load(open(HERE / "calibration.json"))
    if a.encoder:
        encoder_report(m, cal)
        return
    if a.check_directions:
        out = check_directions(m, cal, ask=m.builder if a.dry else input)
    else:
        out = job(m, a, cal)
    if a.dry:
        print("; dry run finished:", json.dumps(out)[:400])
        return
    if a.flatten or a.calibrate or a.touch_stones or (a.check_directions and out['proven']):
        tmp = HERE / "calibration.json.new"; tmp.write_text(json.dumps(cal)); tmp.replace(HERE / "calibration.json")
    print(json.dumps(out, indent=1))
    Path("runs").mkdir(exist_ok=True)
    json.dump(out, open(f"runs/{time.strftime('%Y%m%d-%H%M')}.json", "w"), indent=1)


if __name__ == "__main__":
    main()
