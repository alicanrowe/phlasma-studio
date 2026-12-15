"""Control software written out with the design: machine config (steps per mm from the chosen pulleys and screw), a GRBL-compatible
G-code job for the whole pass, and a stand-alone controller (plain Python, standard library only, no network) that runs the job on a
schedule, gates it on soil moisture, enforces the limits and can dry-run the pass to the second. The same trapezoid motion the
simulation judged is what the dry-run estimates."""
import json
import math
import os

MICROSTEP = 16
STEPS_REV = 200


def config(design, spec, sim):
    d, dr, pk = design["derived"], design["drives"], design["pick"]
    mm_rev_x = pk["belt_x"]["perf"]["pitch_mm"] * dr["X"]["teeth"]
    mm_rev_y = pk["belt_y"]["perf"]["pitch_mm"] * dr["Y"]["teeth"]
    lead = pk["screw"]["perf"]["lead_mm"]
    wat = design.get("water")
    return {
        "name": f"gantry_{spec['task']}",
        "units": "mm",
        "axes": {"X": {"steps_per_mm": STEPS_REV * MICROSTEP / mm_rev_x, "travel_mm": d["Lx"] * 1000, "max_feed_mm_min": d["v_rapid"] * 60000, "accel_mm_s2": d["a_xy"] * 1000, "motors": 2, "home": "min"},
                 "Y": {"steps_per_mm": STEPS_REV * MICROSTEP / mm_rev_y, "travel_mm": d["Ly"] * 1000, "max_feed_mm_min": d["v_rapid"] * 60000, "accel_mm_s2": d["a_xy"] * 1000, "motors": 1, "home": "min"},
                 "Z": {"steps_per_mm": STEPS_REV * MICROSTEP / lead, "travel_mm": d["z_travel_m"] * 1000, "max_feed_mm_min": d["v_z"] * 60000, "accel_mm_s2": d["a_z"] * 1000, "motors": 1, "home": "min"}},
        "driver_current_a": {a: round(0.7 * pk["motors"][a]["perf"]["rated_current_a"], 2) for a in "XYZ"},
        "microstep": MICROSTEP,
        "water": {"flow_lpm": wat["delivered_lpm"] if wat else 0.0, "source": spec["water"]["source"], "switch": "M8 on, M9 off (coolant relay output drives the " + ("pump" if spec["water"]["source"] == "tank" else "valve") + ")"} if wat else None,
        "schedule": {"daily_at": "06:00", "skip_if_soil_moisture_above": 0.45, "max_runtime_min": spec["time_budget_min"] * 1.5},
        "bed": {"length_mm": d["Lx"] * 1000, "width_mm": d["Ly"] * 1000, "row_pitch_mm": d["pitch"] * 1000, "rows": d["n_rows"]},
        "work": {"feed_mm_min": sim["v_work_ms"] * 60000, "z_mm": sim["z_work_m"] * 1000, "task": spec["task"]},
        "note": "steps per mm assume a 1.8 degree motor at 1/16 microstepping; set the driver current to driver_current_a before the first power-up",
    }


def gcode(cfg):
    b, w = cfg["bed"], cfg["work"]
    L = ["; PHLASMA gantry job: one full pass of the bed. GRBL-compatible. Units mm, absolute moves.", "; generated, do not hand edit: change the spec and regenerate", "G21 G90", "$H            ; home all axes first (limit switches)",
         f"G0 Z0", f"G0 X0 Y{b['row_pitch_mm'] / 2:.1f} F{cfg['axes']['X']['max_feed_mm_min']:.0f}", f"G1 Z{w['z_mm']:.1f} F{cfg['axes']['Z']['max_feed_mm_min']:.0f}"]
    wet = bool(cfg["water"])
    for i in range(b["rows"]):
        y = b["row_pitch_mm"] / 2 + i * b["row_pitch_mm"]
        if i:
            L.append(f"G0 Y{y:.1f} F{cfg['axes']['Y']['max_feed_mm_min']:.0f}")
        x = b["length_mm"] if i % 2 == 0 else 0.0
        if wet:
            L.append("M8                       ; water on")
        L.append(f"G1 X{x:.1f} F{w['feed_mm_min']:.1f}   ; row {i + 1}")
        if wet:
            L.append("M9                       ; water off")
    L += ["G0 Z0", "G0 X0 Y0", "M30"]
    return "\n".join(L) + "\n"


RUNTIME = r'''#!/usr/bin/env python3
"""Stand-alone controller for the PHLASMA gantry. Standard library only.
  python3 controller.py --dry-run                  estimate the pass: path length, time, water, check every move is inside the limits
  python3 controller.py --port /dev/ttyUSB0        run the pass now on a GRBL-compatible board (needs: pip install pyserial)
  python3 controller.py --port /dev/ttyUSB0 --daily  run it every day at the time in config.json, if the soil is dry enough
The soil sensor is read by read_moisture(): replace it with your sensor's read-out (returns 0..1, or None if no sensor)."""
import argparse, json, math, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))


def load():
    with open(os.path.join(HERE, "config.json")) as f:
        cfg = json.load(f)
    with open(os.path.join(HERE, "coverage.gcode")) as f:
        prog = [l.split(";")[0].strip() for l in f if l.split(";")[0].strip()]
    return cfg, prog


def move_time(dist, feed_mm_s, accel):
    if dist <= 0:
        return 0.0
    ta = feed_mm_s / accel
    if dist < feed_mm_s * ta:
        return 2 * math.sqrt(dist / accel)
    return 2 * ta + (dist - feed_mm_s * ta) / feed_mm_s


def check_and_estimate(cfg, prog):
    """walk the program: refuse moves outside the travel, add up path length, time (trapezoid per move, axis with the longest time rules) and water."""
    pos = {"X": 0.0, "Y": 0.0, "Z": 0.0}
    feed = 600.0
    t = 0.0; path = 0.0; water_l = 0.0; wet = False; errors = []
    for n, line in enumerate(prog, 1):
        if line.startswith("$") or line.startswith("G21") or line.startswith("M30"):
            continue
        if line.startswith("M8"):
            wet = True; continue
        if line.startswith("M9"):
            wet = False; continue
        m = re.match(r"G([01])\b", line)
        if not m:
            continue
        for ax, v in re.findall(r"([XYZ])(-?\d+(?:\.\d+)?)", line):
            if not (-0.01 <= float(v) <= cfg["axes"][ax]["travel_mm"] + 0.01):
                errors.append(f"line {n}: {ax}{v} outside travel 0..{cfg['axes'][ax]['travel_mm']:.0f}")
        f = re.search(r"F(\d+(?:\.\d+)?)", line)
        if f:
            feed = float(f.group(1))
        new = dict(pos)
        for ax, v in re.findall(r"([XYZ])(-?\d+(?:\.\d+)?)", line):
            new[ax] = float(v)
        dt = 0.0
        for ax in "XYZ":
            dist = abs(new[ax] - pos[ax])
            if dist:
                fa = min(feed if m.group(1) == "1" else cfg["axes"][ax]["max_feed_mm_min"], cfg["axes"][ax]["max_feed_mm_min"]) / 60.0
                dt = max(dt, move_time(dist, fa, cfg["axes"][ax]["accel_mm_s2"]))
        path += math.dist([pos[a] for a in "XY"], [new[a] for a in "XY"]) if m.group(1) == "1" else 0.0
        if wet and cfg["water"]:
            water_l += cfg["water"]["flow_lpm"] / 60.0 * dt
        t += dt; pos = new
    return {"time_s": t, "work_path_m": path / 1000.0, "water_l": water_l, "errors": errors}


def read_moisture():
    return None


def run(cfg, prog, port):
    try:
        import serial
    except ImportError:
        sys.exit("pyserial is needed to drive the board: pip install pyserial")
    s = serial.Serial(port, 115200, timeout=2)
    time.sleep(2); s.reset_input_buffer()
    t0 = time.time()
    for line in prog:
        s.write((line + "\n").encode())
        while True:
            r = s.readline().decode().strip()
            if r.startswith("ok"):
                break
            if r.startswith("error") or r.startswith("ALARM"):
                s.write(b"!"); sys.exit(f"board said {r} on '{line}': stopped, water off")
            if time.time() - t0 > cfg["schedule"]["max_runtime_min"] * 60:
                s.write(b"!M9\n"); sys.exit("max runtime exceeded: stopped, water off")
    s.write(b"M9\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--port"); ap.add_argument("--daily", action="store_true")
    a = ap.parse_args()
    cfg, prog = load()
    est = check_and_estimate(cfg, prog)
    print(json.dumps(est, indent=1))
    if est["errors"]:
        sys.exit("refusing to run: a move leaves the travel")
    if a.dry_run or not a.port:
        return
    while True:
        if a.daily:
            hh, mm = map(int, cfg["schedule"]["daily_at"].split(":"))
            now = time.localtime()
            if (now.tm_hour, now.tm_min) != (hh, mm):
                time.sleep(20); continue
        m = read_moisture()
        if m is not None and m > cfg["schedule"]["skip_if_soil_moisture_above"]:
            print(f"soil moisture {m:.2f}: wet enough, skipping today")
        else:
            run(cfg, prog, a.port)
        if not a.daily:
            return
        time.sleep(61)


if __name__ == "__main__":
    main()
'''


def write(design, spec, sim, folder):
    os.makedirs(folder, exist_ok=True)
    cfg = config(design, spec, sim)
    g = gcode(cfg)
    files = {}
    for name, txt in (("config.json", json.dumps(cfg, indent=1)), ("coverage.gcode", g), ("controller.py", RUNTIME)):
        f = os.path.join(folder, name)
        with open(f, "w") as fh:
            fh.write(txt)
        files[name] = f
    return cfg, files
