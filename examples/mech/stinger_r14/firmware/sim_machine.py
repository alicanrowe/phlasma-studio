"""A simulated STINGER for --dry and for tests/test_stinger_firmware.py: reads the same G-code Klipper gets, refuses what Klipper would refuse (axis limits, moves
before homing, macros outside swing height), and gives a load cell reading from a spring model of the bed and the back-plate holder.
Faults can be switched on to see what the runner does. Contact is worked out from the tool's corner points, not from stinger_run.expected().
It knows nothing about clashes: tools/firmware_sweep.py takes self.moves to the CAD. Spring numbers: bed from sim/v2_report.json (5.1 N net preload,
6.24 N/mm, bottoms at 14 mm); holder ASSUMED 8 N, 4 N/mm; felt ASSUMED 2 N/mm; rigid stop ASSUMED 500 N/mm. Simulation only."""
import ast, json, math, random, shlex
from pathlib import Path

POSES = json.load(open(Path(__file__).with_name("poses.json")))
G_ = POSES["geometry"]
SIM_CAL = {"as5600_zero": 37.0, "as5600_sign": 1, "z_hold_tested": True, "stone_wear_mm": [0.0, 0.0, 0.0],
           "pose_trim_deg": {"hone": 0.0, "micro": 0.0, "back": 0.0}, "chamber_trim_deg": [0.0] * 6, "projection_err_mm": [0.0] * 6}
LIMITS = {"X": (-111.0, 111.0), "Y": (-189.0, 122.0), "Z": (312.0, 436.0)}
_PINS = {"stepper_x": ("PF12", "^PG6"), "stepper_y": ("PG1", "^PG9"), "stepper_z": ("PG3", "^PG10"), "manual_stepper pitch": ("PC1",), "manual_stepper geneva": ("PF10", "^!PG12")}
SETTINGS = {s: dict(zip(("dir_pin", "endstop_pin"), v)) for s, v in _PINS.items()}                    # as printer.cfg; tests/test_stinger_firmware.py compares
PROVEN = "PF12 PG1 PG3 PC1 PF10 ^PG6 ^PG9 ^PG10"
HALL_HALF = 6.0          # deg of drum either side of centre where the hall sensor sees its magnet (8 mm magnet at 39 mm radius, ASSUMED range)


def drum_angle(crank):
    """drum angle (deg, 60 per crank turn) of a 6-slot external Geneva for a crank angle measured from parked."""
    turns, c = divmod(crank + 180.0, 360.0)
    c -= 180.0                                    # -180..180, 0 = parked, pin in the slot beyond +/-120
    if abs(c) <= 120.0:
        return 60.0 * turns
    th = math.radians(c - 180.0 if c > 0 else c + 180.0)
    half = math.degrees(math.atan2(0.5 * math.sin(th), 1 - 0.5 * math.cos(th)))
    return 60.0 * turns + (30.0 + half if c > 0 else -30.0 + half)


def spring(c, f0, k, solid=14.0, stop=500.0):
    return 0.0 if c <= 0 else min(c * stop, f0 + k * min(c, solid) + stop * max(0.0, c - solid))


class SimMachine:
    dry = True

    def __init__(self, echo=False, seed=1, pos=(0.0, 24.0, 410.0), pitch=0.0, crank=720.0 + 40.0, fault=None, fault_at=0, wear=(0.0, 0.0, 0.0),
                 dish=(0.0, 0.0, 0.0), tilt=(0.0,) * 6, proj=(0.0,) * 6, glint=0.0, zero=37.0, missing_stones=(),
                 proven=True, wired_backwards=(), dead=(), swapped_switches=False, encoder_sign=1):
        """fault: missing | stale | reversed | stuck | estop | water | sump, from the fault_at-th load-cell read (or, for estop, press step) on.
        proven: the directions are on record. wired_backwards, dead: axes (x y z pitch geneva) whose motor turns the other way, or not at all, with the config as shipped."""
        self.echo, self.rng = echo, random.Random(seed)
        self.p = dict(zip("XYZ", pos)); self.pitch_motor = 0.0; self.pitch = pitch; self.crank0 = crank; self.crank_motor = 0.0
        self.fault, self.fault_at, self.reads, self.steps = fault, fault_at, 0, 0
        self.wear, self.dish, self.tilt, self.proj, self.glint, self.zero, self.missing = list(wear), list(dish), tilt, proj, glint, zero, missing_stones
        self.settings = json.loads(json.dumps(SETTINGS)); self.saved = {"directions": PROVEN if proven else ""}
        self.backwards, self.dead, self.swapped, self.encoder_sign = set(wired_backwards), set(dead), swapped_switches, encoder_sign
        self.z_current, self.z_currents, self.armed, self.held, self.seen_to_move, self.asked = 1.0, [], False, None, None, []
        self.tare = 0.0; self.clock = 0.0; self.homed = set(); self.down = False; self.frozen = None; self.last_query = {}
        self.v = {"paused": "", "pitch": None, "drum_homed": False}; self.buttons = {"water_low": "RELEASED", "sump_full": "RELEASED"}
        self.moves, self.commands, self.max_force, self.after_down, self.pumps_on, self.tared_at = [], [], 0.0, 0, False, []

    # ---- physics
    def true_chamber(self):
        return round(drum_angle(self.crank0 + self.crank_motor) / 60.0) % 6

    def _pt(self, u, v):
        """world (y, z) of cradle point (u, v) for the present pitch and height"""
        a = math.radians(-self.pitch); du, dv = u - G_["u_t"], v - G_["v_t"]
        return G_["trunnion_y"] + du * math.cos(a) - dv * math.sin(a), self.p["Z"] + du * math.sin(a) + dv * math.cos(a)

    def _blade(self, u):
        t = math.radians(self.tilt[self.true_chamber()])
        return self._pt(-22.0 + (u + 22.0) * math.cos(t), (u + 22.0) * math.sin(t))

    def push(self):
        """(contact force N, +1 up or -1 down on the cradle)"""
        X, Y = self.p["X"], self.p["Y"]
        sx, sy = G_["stone_half"]
        def stone_top(s, y):
            if s in self.missing:
                return -1e3
            return G_["stone_top"] - self.wear[s] - self.dish[s] * (1 - ((y - Y) / 70.0) ** 2)
        if self.pitch < -80:
            over = [s for s in range(3) if abs(X - POSES["stone_x"][s]) < 127.0 + sx]
            _, z = self._pt(G_["u_flat_plate"], G_["v_t"])
            top = max([G_["stone_top"] - self.wear[s] for s in over if s not in self.missing] or [-1e3])
            return spring(top - z, 5.1, 6.24), 1
        y, z = self._blade(G_["proj"] + self.proj[self.true_chamber()])
        for s in range(3):
            if abs(X - POSES["stone_x"][s]) < sx and abs(y - Y) < sy and z > 100:
                c = stone_top(s, y) - z
                if c > 0:
                    return spring(c, 5.1, 6.24), 1
        b, f = POSES["points"]["back_plate"], POSES["points"]["felt"]
        if abs(self.pitch) < 10:
            best = 0.0
            for rect, f0, k in ((b, 8.0, 4.0), (f, 0.0, 2.0)):
                if rect[0] + X < 0 < rect[3] + X:
                    edge = rect[1] + Y - G_["trunnion_y"] + G_["u_t"]
                    for _ in range(4):                              # the point of the back that is under the plate's rear edge at this pitch and tilt
                        edge += rect[1] + Y - self._blade(edge)[0]
                    for u in (G_["proj"] + self.proj[self.true_chamber()], edge):
                        yy, zz = self._blade(u)
                        if rect[1] + Y - 0.1 <= yy <= rect[4] + Y + 0.1:
                            best = max(best, spring(zz - rect[2], f0, k))
            if best:
                return best, -1
        return 0.0, 1

    def _cell(self):
        f, s = self.push(); self.max_force = max(self.max_force, f)
        return f * s / 9.81 * 1000.0 + 24000.0 + self.rng.gauss(0, 1.0)        # about 24 kg hang on the 50 kg cell (no gas strut); tared away

    # ---- the five methods stinger_run.py uses
    def sleep(self, s):
        self.clock += s

    def encoder_deg(self):
        return (self.encoder_sign * self.pitch + self.zero + self.rng.gauss(0, 0.004)) % 360.0

    def picture(self, width_mm):
        import numpy as np
        cam = POSES["camera"]; w, h = 1014, 760
        img = np.full((h, w), 12.0) + np.random.default_rng(self.rng.randrange(1 << 30)).normal(0, 2, (h, w))
        px = w / cam["frame_mm"][0]; half = int(0.5 * width_mm * px); n = int(2 * half * self.glint)
        row = int(h / 2 + self.proj[self.true_chamber()] * cam["image_shift_per_mm"] * px)
        if n:
            img[row - 2:row + 3, w // 2 - half:w // 2 - half + n] = 230.0
        return img

    def status(self):
        if self.down:
            from stinger_run import Stopped
            raise Stopped("Klipper is shutdown: M112")
        self.reads += 1
        on = self.fault if self.fault and self.reads > self.fault_at else None
        if on in ("water", "sump"):
            self.buttons["water_low" if on == "water" else "sump_full"] = "PRESSED"
            if self.reads > self.fault_at + 5:          # someone fills the drawer
                self.buttons = dict.fromkeys(self.buttons, "RELEASED"); self.fault = None; self.v["paused"] = ""
        g = self._cell() - self.tare
        if on == "reversed":
            g = -g
        if on == "stuck":                              # the electronics live, the bar feels nothing
            g = self.rng.gauss(0, 1.0)
        r = lambda x: round(x, 1)
        lc = {"is_calibrated": True, "errors": 0, "force_g": r(g), "min_force_g": r(g - 2 - self.rng.random()), "max_force_g": r(g + 2 + self.rng.random())}
        if on == "missing":
            lc = {"is_calibrated": True, "errors": 0}
        if on == "stale":
            self.frozen = self.frozen or lc; lc = self.frozen
        return {"webhooks": {"state": "ready"}, "load_cell": lc, "query_endstops": {"last_query": dict(self.last_query)}, "gcode_macro _STINGER": dict(self.v),
                "save_variables": {"variables": dict(self.saved)}, "configfile": {"settings": self.settings},
                **{f"gcode_button {k}": {"state": v} for k, v in self.buttons.items()}}

    def gcode(self, script):
        from stinger_run import Stopped
        for line in script.splitlines():
            if self.down:
                self.after_down += 1
                raise Stopped(f"{line}: Klipper is shutdown")
            if self.echo:
                print(line)
            self.commands.append(line)
            try:
                self._run(line.strip())
            except ValueError as e:
                raise Stopped(f"{line}: {e}") from e

    # ---- a builder who answers stinger_run.check_directions() with what this machine really did
    def forward(self, axis):
        """does a positive command turn this axis the positive way? A ! on dir_pin turns it round"""
        sec = f"stepper_{axis}" if axis in "xyz" else f"manual_stepper {axis}"
        return (axis in self.backwards) == self.settings[sec]["dir_pin"].startswith("!")

    def builder(self, text):
        self.asked.append(text)
        if "Ready?" in text:
            return "y"
        if "Hold the" in text:
            self.held = text.split("Hold the ")[1][0].lower()
        elif "Let go" in text:
            self.held = None
        elif "Which way" in text:
            axis, d = self.seen_to_move
            a = "n" if axis in self.dead else {"z": "ud", "y": "fb", "x": "ma", "pitch": "du", "geneva": "ca"}[axis][0 if d > 0 else 1]
            return a
        return ""

    # ---- interpreter
    def _to(self, kind="move", **t):
        new = {**self.p, **t}
        for a, v in new.items():
            if not LIMITS[a][0] - 1e-6 <= v <= LIMITS[a][1] + 1e-6:
                raise ValueError(f"move out of range: {a}{v}")
        if new != self.p:
            self.moves.append(dict(kind=kind, pitch=round(self.pitch, 3), chamber=self.true_chamber(), a=[round(self.p[k], 3) for k in "XYZ"], b=[round(new[k], 3) for k in "XYZ"]))
        if self.pitch < -80 and new["Y"] != self.p["Y"] and self.push()[0] > 10:       # a loaded stroke on the diamond plate takes some of the dish off
            self.dish = [0.9 * x for x in self.dish]
        self.p = new

    def _run(self, line):
        w = shlex.split(line)
        if not w:
            return
        c, kv = w[0], dict(x.split("=", 1) for x in w[1:] if "=" in x)
        swing = self.p["Z"] >= POSES["swing"]["z"] - 0.5 and self.p["Y"] >= POSES["swing"]["y"] - 0.5
        if c == "G1":
            t = {x[0]: float(x[1:]) for x in w[1:] if x[0] in "XYZ"}
            if self.homed != set("XYZ"):
                raise ValueError("must home axis first")
            if self.fault == "estop" and self.push()[0] > 0 and "Z" in t:
                self.steps += 1
                if self.steps > self.fault_at:
                    self.down = True
                    raise ValueError("Klipper is shutdown")
            self._to(**t)
        elif c == "FORCE_MOVE":
            if self.homed:
                raise ValueError("simulator: FORCE_MOVE on a homed machine")
            axis = kv["STEPPER"][-1]; d = float(kv["DISTANCE"]) * (1 if self.forward(axis) else -1)
            self.seen_to_move = self.seen_to_move if d * float(kv["DISTANCE"]) == 0 or float(kv["DISTANCE"]) < 0 else (axis, d)
            if axis not in self.dead:
                self.p[axis.upper()] += d
        elif c == "G28":
            if self.saved.get("directions") != " ".join([self.settings[s]["dir_pin"] for s in SETTINGS] + [self.settings[f"stepper_{a}"]["endstop_pin"] for a in "xyz"]):
                raise ValueError("G28: directions not proven for this config")      # macros.cfg, [homing_override]
            self.z_current, self.armed = 1.0, True
            for a, v in (("Y", 122.0), ("Z", 436.0), ("Y", 122.0), ("X", -111.0)):      # printer.cfg, [homing_override]
                self._to("home", **{a: v}); self.homed.add(a)
        elif c == "SET_PITCH":
            if not swing:
                raise ValueError("SET_PITCH outside swing height")
            self.v["pitch"] = float(kv["DEG"]); self._turn(float(kv["DEG"]))
        elif c == "INDEX":
            if not (self.v["drum_homed"] and swing and self.v["pitch"] == 0.0 and abs(self.pitch) < 1):
                raise ValueError("INDEX: not homed, or outside swing height and pitch 0")
            n = int(kv["N"]); self.moves.append(dict(kind="index", pitch=round(self.pitch, 3), chamber=self.true_chamber(), n=n, a=[self.p[k] for k in "XYZ"], b=[self.p[k] for k in "XYZ"]))
            self.crank0 += self.crank_motor + 360.0 * n; self.crank_motor = 0.0
        elif c == "MANUAL_STEPPER" and not self.homed:              # only check_directions() does this
            if "MOVE" in kv:
                axis, to = kv["STEPPER"], float(kv["MOVE"]); was = self.pitch_motor if axis == "pitch" else self.crank_motor
                d = (to - was) * (1 if self.forward(axis) else -1)
                if to > was:
                    self.seen_to_move = (axis, d)
                if axis not in self.dead and axis == "pitch":
                    self.pitch += d
            if kv["STEPPER"] == "pitch":
                self.pitch_motor = float(kv.get("MOVE", kv.get("SET_POSITION")))
            else:
                self.crank_motor = float(kv.get("MOVE", kv.get("SET_POSITION")))
        elif c == "MANUAL_STEPPER" and kv["STEPPER"] == "pitch":
            if "SET_POSITION" in kv:
                self.pitch_motor = float(kv["SET_POSITION"])
            if "MOVE" in kv:
                self._turn(float(kv["MOVE"]))
        elif c == "MANUAL_STEPPER":
            if not swing or abs(self.pitch) > 1:
                raise ValueError("crank turned outside swing height and pitch 0")
            if "SET_POSITION" in kv:
                self.crank0 += self.crank_motor - float(kv["SET_POSITION"]); self.crank_motor = float(kv["SET_POSITION"])
            if "MOVE" in kv:
                end = float(kv["MOVE"])
                if kv.get("STOP_ON_ENDSTOP") == "home":
                    c0 = self.crank0 + self.crank_motor
                    hit = next((d for d in range(0, int(end - self.crank_motor) + 1) if self.hall_at(c0 + d)), None)
                    if hit is None:
                        raise ValueError("No trigger on manual_stepper geneva after full movement")
                    self.crank0 = c0 + hit - end
                self.crank_motor = end
        elif c == "QUERY_ENDSTOPS":
            self.last_query = {"manual_stepper geneva": int(self.hall_at(self.crank0 + self.crank_motor)),
                               **{a: int(a == ({"x": "y", "y": "x"}.get(self.held, self.held) if self.swapped else self.held)) for a in "xyz"}}
        elif c == "LOAD_CELL_TARE":
            self.tare = self._cell(); self.tared_at.append(self.push()[0])       # the contact force at each tare: must be 0
        elif c == "SAVE_VARIABLE":
            self.saved[kv["VARIABLE"]] = ast.literal_eval(kv["VALUE"])
        elif c == "GUARD_ARM":
            self.armed = True
        elif c == "SET_KINEMATIC_POSITION":
            self.homed.clear()
        elif c in ("Z_JOB_CURRENT", "Z_SAFE_CURRENT"):
            if c == "Z_JOB_CURRENT" and not (self.armed and self.homed == set("XYZ")):
                raise ValueError("Z_JOB_CURRENT: home first")
            self.z_current = 1.85 if c == "Z_JOB_CURRENT" else 1.0; self.z_currents.append(self.z_current)
        elif c == "SET_TMC_CURRENT":
            pass
        elif c == "SET_GCODE_VARIABLE":
            self.v[kv["VARIABLE"]] = ast.literal_eval(kv["VALUE"])
        elif c == "PAUSE_JOB":
            self.v["paused"] = kv.get("REASON", "user"); self.pumps_on = False
        elif c not in ("G90", "M400", "SPRAY", "RINSE_DRY"):
            raise ValueError(f"unknown command {c}")

    def hall_at(self, crank):
        return self.fault != "nohall" and abs((drum_angle(crank) + 180.0) % 360.0 - 180.0) <= HALL_HALF

    def _turn(self, to):
        if "XYZ" != "".join(sorted(self.homed)):
            raise ValueError("pitch moved before homing")
        new = self.pitch + (to - self.pitch_motor)
        if abs(new - self.pitch) > 1e-9:
            self.moves.append(dict(kind="turn", pitch=round(self.pitch, 3), pitch_to=round(new, 3), chamber=self.true_chamber(), a=[round(self.p[k], 3) for k in "XYZ"], b=[round(self.p[k], 3) for k in "XYZ"]))
        self.pitch_motor, self.pitch = to, new
