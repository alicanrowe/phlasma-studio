#!/usr/bin/env python3
"""STINGER v2 job runner (Raspberry Pi 4 or 5). Sequences one set: for each loaded chamber, touch off, hone, micro,
back, burr, rinse, camera check, oil, index. Talks to Klipper through Moonraker; reads the AS5600 on the Pi's I2C;
shoots the edge with Picamera2.

  python3 stinger_run.py --chambers 0-5          # sharpen the whole set
  python3 stinger_run.py --chambers 2 --dry      # print the G-code only
  python3 stinger_run.py --flatten               # dish map of all three stones, flatten the ones over 0.05 mm

Poses come from the CAD (stinger.py pose()) so the machine and the model agree; copy poses.json from the repo.
"""
import argparse, json, math, time, sys
from pathlib import Path

MOON = "http://127.0.0.1:7125"
POSES = json.load(open(Path(__file__).with_name("poses.json")))      # {mode: [pitch, trunnion z, drop, rise, table y]}
PLAN = [  # (stone, mode, strokes, force N, x scrub mm)
    (0, "hone", 40, 30, 20), (1, "hone", 30, 30, 20), (2, "micro", 12, 15, 15), ("back", "back", 10, 20, 50), (2, "micro", 4, 10, 15)]
WIDTH_IN = [1.0, 0.75, 0.625, 0.5, 0.375, 0.25]   # chamber k -> chisel width in inches (chamber 0 holds the 1 in chisel; stinger.py chambers())
MIN_FORCE = 5.0                                  # N, load cell resolution floor
DISH_LIMIT = 0.05                        # mm: flatten above this
EDGE_LIMIT = 6                           # bright pixels per mm of edge allowed before a re-hone


def gcode(cmd, dry=False):
    if dry:
        print(cmd); return
    import requests
    r = requests.post(f"{MOON}/printer/gcode/script", json={"script": cmd}, timeout=600)
    r.raise_for_status()


def force_n():
    import requests
    r = requests.get(f"{MOON}/printer/objects/query?load_cell", timeout=5).json()
    return r["result"]["status"]["load_cell"].get("force_g", 0.0) * 9.81 / 1000.0


def as5600_deg(bus=1, addr=0x36, zero=0.0, samples=16):
    """trunnion angle in -180..180, averaged (one count is 0.088 deg)."""
    from smbus2 import SMBus
    raw = []
    with SMBus(bus) as b:
        for _ in range(samples):
            hi, lo = b.read_i2c_block_data(addr, 0x0E, 2)    # ANGLE register
            raw.append(((hi & 0x0F) << 8 | lo) * 360.0 / 4096.0)
    first = raw[0]
    mean = first + sum(wrap(r - first) for r in raw) / len(raw)
    return wrap(mean - zero)


def wrap(deg):
    return (deg + 180.0) % 360.0 - 180.0


PITCH_TOL = 0.05                         # deg
PITCH_MAX_CORRECTION = 2.0               # deg: more than this means a wrong zero, reversed sensor or slipped drive


def trim_pitch(target, cal, dry, read=None, move=None):
    """closed loop on the trunnion: nudge the worm until the encoder agrees. The correction accumulates on the
    commanded position, and the loop stops instead of driving far on a bad reading."""
    if dry:
        return
    read = read or (lambda: as5600_deg(zero=cal["as5600_zero"]))
    move = move or (lambda d: gcode(f"MANUAL_STEPPER STEPPER=pitch MOVE={d:.3f} SPEED=2\nM400"))
    commanded = target
    for attempt in range(5):
        err = wrap(target - read())
        if abs(err) < PITCH_TOL:
            return
        if attempt == 4:
            break
        commanded += err
        if abs(commanded - target) > PITCH_MAX_CORRECTION:
            raise RuntimeError(f"pitch {target}: needs {commanded - target:+.2f} deg of correction; check zero, sensor direction and key")
        move(commanded)
    raise RuntimeError(f"pitch won't settle at {target}")


def sync_pitch(cal, dry, read=None, send=None):
    """tell Klipper where the trunnion really is before the first pitch move (no motion)."""
    if dry:
        return
    here = (read or (lambda: as5600_deg(zero=cal["as5600_zero"])))()
    (send or gcode)(f"MANUAL_STEPPER STEPPER=pitch SET_POSITION={here:.3f}")


def press_to(force, dry, step=0.02, z_floor=250):
    """lower Z in small steps until the cell reads `force` newtons; returns the contact height."""
    if dry:
        gcode(f"; press to {force} N", dry); return 0.0
    gcode("LOAD_CELL_TARE")
    import requests
    z = requests.get(f"{MOON}/printer/objects/query?toolhead", timeout=5).json()["result"]["status"]["toolhead"]["position"][2]
    while force_n() < force:
        z -= step
        if z < z_floor:
            raise RuntimeError("no contact: stone missing or worn past retirement")
        gcode(f"G1 Z{z:.3f} F60")
    return z


def grab_gray():
    """one grey frame. CAMERA=http (default): a Pi Zero 2 W on the bridge runs camera_node.py next to the camera, so no ribbon has to
    cross the machine. CAMERA=usb: OpenCV on /dev/video0. CAMERA=csi: camera on the main Pi (ribbon only reaches about 0.5 m)."""
    import os, numpy as np
    mode = os.environ.get("CAMERA", "http")
    if mode == "http":                              # camera node on the bridge (camera_node.py), over the network
        import io, urllib.request
        from PIL import Image
        raw = urllib.request.urlopen(os.environ.get("CAMERA_URL", "http://stinger-cam.local:8080/still.jpg"), timeout=10).read()
        return np.asarray(Image.open(io.BytesIO(raw)).convert("L"), float)
    if mode == "csi":
        from picamera2 import Picamera2
        cam = Picamera2(); cam.configure(cam.create_still_configuration()); cam.start(); time.sleep(0.8)
        img = cam.capture_array()[..., :3].mean(axis=2); cam.stop(); cam.close()
        return img
    import cv2
    cap = cv2.VideoCapture(int(os.environ.get("CAMERA_INDEX", "0")))
    time.sleep(0.8)
    for _ in range(5):
        cap.read()                                  # let exposure settle
    ok, frame = cap.read(); cap.release()
    if not ok:
        raise RuntimeError("no frame from the USB camera")
    return np.asarray(frame, float).mean(axis=2)


def cover(state):
    """SG90 splash cover on the camera node: open only while a picture is taken, closed for every wet move."""
    import os, urllib.request
    if os.environ.get("CAMERA", "http") != "http":
        return
    base = os.environ.get("CAMERA_URL", "http://stinger-cam.local:8080/still.jpg").rsplit("/", 1)[0]
    urllib.request.urlopen(f"{base}/cover?state={state}", timeout=10).read()


def ring(on):
    """ring light: on the camera node (CAMERA=http, powered from its own 5 V buck, 50 % brightness) or the Klipper RING macro otherwise."""
    import os, urllib.request
    if os.environ.get("CAMERA", "http") == "http":
        base = os.environ.get("CAMERA_URL", "http://stinger-cam.local:8080/still.jpg").rsplit("/", 1)[0]
        urllib.request.urlopen(f"{base}/ring?on={int(on)}", timeout=10).read()
    else:
        gcode(f"RING ON={int(on)}")


def edge_check(dry, shift_mm=0.0):
    """ring light on, picture of the edge from 155 mm at 35 deg. A sharp edge returns no light at this angle;
    flats and rounding glint. Returns bright pixels per mm along the edge line."""
    if dry:
        return 0
    import numpy as np
    ring(True)
    cover("open")
    try:
        img = grab_gray()
    finally:
        cover("closed")                              # never leave the window open to the next spray
        ring(False)
    h, w = img.shape
    c = 0.50 + shift_mm / FRAME_H_MM                                          # band follows the projection error measured at touch-off
    band = img[int(h * (c - 0.05)):int(h * (c + 0.05)), int(w * 0.2):int(w * 0.8)]       # edge sits on this band after CALIBRATION step 7
    bright = (band > band.mean() + 4 * band.std()).sum(axis=0)
    return float((bright > 0).sum()) / (w * 0.6) * 4.0                       # ~4 px per mm at 155 mm


# ---- per-chisel calibration (replaces calipers and the angle gauge on each guide; see MEASURE_ME.md, chisel_band_spec.json)
FRAME_H_MM = 41.2                        # camera frame height at the edge: 55 mm field, 4056 x 3040 px
PROJ_TOL = 1.0                           # mm: projection error allowed (wedge clearance and camera band are checked for it)
MAX_TRIM = 0.5                           # deg: back tilt more than this means a badly seated chisel
SWEEP = (0.5, 0.05, 0.01)                # back-tilt sweep: +/- range deg, pitch step deg, Z touch step mm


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


def projection_error(z_touch, z_cad, pitch_deg):
    """projection error (mm, + = blade sticks out further) from the hone-pose touch-off height against the CAD height (poses.json):
    the tip moves along the blade, which runs at pitch_deg to the stone, so a longer blade touches higher by dP sin(pitch)."""
    return round((z_touch - z_cad) / math.sin(math.radians(pitch_deg)), 3)


def calibrate_chamber(k, cal, dry):
    """after loading chamber k: (1) back-tilt sweep at the back pose -> chamber_trim_deg[k]; (2) touch-off at the hone pose -> projection error.
    Writes both into cal (save calibration.json after). Stops on a seating or projection error instead of honing a wrong bevel."""
    rng, step, zs = SWEEP
    p0, tz, drop, rise, ty = POSES["back"]
    gcode("SAFE_HEIGHT", dry); gcode(f"G1 X0 Y{ty:.2f} F{X_FEED}", dry)
    samples, n = [], int(round(2 * rng / step))
    for j in range(n + 1):
        p = round(p0 - rng + j * step, 3)
        gcode("SAFE_HEIGHT", dry); gcode(f"SET_PITCH DEG={p}", dry); trim_pitch(p, cal, dry)
        samples.append((p - p0, press_to(2.0, dry, step=zs)))
    trim = 0.0 if dry else back_parallel_angle(samples)
    if abs(trim) > MAX_TRIM:
        raise RuntimeError(f"chamber {k}: back is {trim:+.2f} deg off the guide; reseat the chisel (back flat on the face, jaw tight)")
    cal.setdefault("chamber_trim_deg", [0.0] * 6)[k] = trim
    p, tz, *_ , ty = POSES["hone"]
    gcode("SAFE_HEIGHT", dry); gcode(f"SET_PITCH DEG={trimmed(p, 'hone', k, cal)}", dry); trim_pitch(trimmed(p, "hone", k, cal), cal, dry)
    gcode(f"G1 X0 Y{ty:.2f} F{X_FEED}", dry)
    dP = 0.0 if dry else projection_error(press_to(2.0, dry), tz, p)
    gcode("SAFE_HEIGHT", dry)
    if abs(dP) > PROJ_TOL:
        raise RuntimeError(f"chamber {k}: projection is {dP:+.2f} mm off 38.10; reset it on the jig")
    cal.setdefault("projection_err_mm", [0.0] * 6)[k] = dP
    return {"chamber": k, "trim_deg": trim, "projection_err_mm": dP, "sweep": samples}



def trimmed(pitch, mode, k, cal):
    """commanded pitch = nominal + the measured error of that pose + the measured error of that chamber's guide."""
    return round(pitch + cal.get("pose_trim_deg", {}).get(mode, 0.0) + cal.get("chamber_trim_deg", [0.0] * 6)[k], 3)


# Stage X limits per pose, from the clash sweep (12 Dec): at the back pose the felt on the stage runs into chisel 0 for X below about -70,
# so back moves are held to X >= -65 (the plan scrubs +/-50 about 0, so it never gets near it). Every other pose is clear over the full +/-111.
# X axis: 2 mm lead screw, 17HS19-2004S1 speed chart ends at 1,200 rpm = 40 mm/s. Any move that changes X is fed at F1800 (30 mm/s, 900 rpm) so the
# X component stays inside the chart whatever the Y part of the vector is. Pure Y moves and the honing strokes (Y, belt) keep their own rates.
X_FEED = 1800

POSE_X_LIMITS = {"back": (-65.0, 111.0)}


def x_ok(mode, x):
    lo, hi = POSE_X_LIMITS.get(mode, (-111.0, 111.0))
    if not lo <= x <= hi:
        raise ValueError(f"X={x} is outside the clash-free range {lo}..{hi} for pose '{mode}'")
    return x


def chamber(k, cal, dry):
    log = dict(chamber=k, t0=time.time(), steps=[])
    for stone, mode, n, f, xs in PLAN:
        f = round(max(MIN_FORCE, f * WIDTH_IN[k]), 1)       # PLAN forces are for the 1 in chisel; scale with width so pressure stays level (Preston)
        p, tz, drop, rise, ty = POSES[mode]
        p = trimmed(p, mode, k, cal)
        gcode("SAFE_HEIGHT", dry); gcode(f"SET_PITCH DEG={p}", dry); trim_pitch(p, cal, dry)
        if mode == "back":
            gcode(f"G1 X0 Y{ty:.2f} F{X_FEED}", dry)
            press_to(f, dry)
            for j in range(n):
                gcode(f"G1 X{x_ok(mode, xs)} F{X_FEED}", dry); gcode(f"G1 X{x_ok(mode, -xs)} F{X_FEED}", dry)
        else:
            sx = [86.0, 0.0, -86.0][stone]
            gcode(f"G1 X{sx} Y{ty:.2f} F{X_FEED}", dry)
            press_to(f, dry)
            gcode(f"HONE_STROKES STONE={stone} N={n} FORCE={f} XSCRUB={xs}", dry)
        log["steps"].append(dict(stone=stone, mode=mode, n=n, force=f))
    p, tz, *_ , ty = POSES["inspect"]
    gcode("SAFE_HEIGHT", dry); gcode(f"SET_PITCH DEG={p}", dry); gcode(f"G1 Y{ty:.2f} F3000", dry); gcode(f"G1 Z{tz:.2f} F600", dry)
    gcode("RINSE_DRY", dry)
    score = edge_check(dry, cal.get("projection_err_mm", [0.0] * 6)[k])
    log["edge_score"] = score
    if score > EDGE_LIMIT:                       # one more pass on 3,000 and 10,000, then flag it
        log["rehone"] = True
    # camellia: felt on the bridge front, one pass under it at the back pose height
    p, tz, *_ , ty = POSES["back"]
    gcode("SAFE_HEIGHT", dry); gcode(f"SET_PITCH DEG={p}", dry); gcode(f"G1 X{x_ok('back', 100.0)} Y{ty:.2f} F{X_FEED}", dry)
    gcode(f"G1 Z{tz - 2:.2f} F300", dry); gcode(f"G1 X{x_ok('back', 60.0)} F1200", dry); gcode("SAFE_HEIGHT", dry)
    return log


def flatten(cal, dry):
    """dish map: touch each stone at 5 points along its length with the 1 in chisel at the hone pose; flatten the
    dished ones on the cradle-back diamond plate at pitch -90, pressing on the pull stroke only (one-way worm load)."""
    p, tz, drop, rise, ty = POSES["hone"]
    report = {}
    for stone, sx in enumerate([86.0, 0.0, -86.0]):
        gcode("SAFE_HEIGHT", dry); gcode(f"SET_PITCH DEG={p}", dry); trim_pitch(p, cal, dry)
        zs = []
        for dy in (-70, -35, 0, 35, 70):
            gcode(f"G1 X{sx} Y{ty + dy:.2f} F{X_FEED}", dry)
            zs.append(press_to(2.0, dry)); gcode("G91\nG1 Z3 F300\nG90", dry)
        dish = (zs[0] + zs[-1]) / 2 - min(zs[1:4]) if not dry else 0.0
        report[stone] = dict(touch_z=zs, dish_mm=round(dish, 3))
        if dish > DISH_LIMIT or dry:
            fp, ftz, _, _, fy = POSES["flatten"]
            gcode("SAFE_HEIGHT", dry); gcode(f"SET_PITCH DEG={fp}", dry); trim_pitch(fp, cal, dry)
            gcode(f"G1 X{sx} Y{fy + 35:.2f} F{X_FEED}", dry)
            for j in range(30):
                press_to(40.0, dry)                  # 40 N keeps 2 x spare torque on the stroke motor
                gcode(f"G1 Y{fy - 35:.2f} F1800", dry)            # loaded pull stroke
                gcode(f"G91\nG1 Z1 F600\nG90\nG1 Y{fy + 35:.2f} F3600", dry)   # lift 1 mm, return unloaded
    gcode("SAFE_HEIGHT", dry)
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chambers", default="0-5"); ap.add_argument("--dry", action="store_true"); ap.add_argument("--flatten", action="store_true")
    ap.add_argument("--calibrate", action="store_true", help="per-chisel back-tilt sweep and projection touch-off for the chambers, saved to calibration.json")
    a = ap.parse_args()
    cal = json.load(open(Path(__file__).with_name("calibration.json"))) if not a.dry else {"as5600_zero": 0}
    lo, _, hi = a.chambers.partition("-")
    ks = list(range(int(lo), int(hi or lo) + 1))
    gcode("G28 Z", a.dry); gcode("G28 X Y", a.dry)
    sync_pitch(cal, a.dry)
    gcode("SAFE_HEIGHT", a.dry)
    if a.flatten:
        print(json.dumps(flatten(cal, a.dry), indent=1)); return
    logs = []
    at = 0
    if a.calibrate:
        for k in ks:
            if k != at:
                gcode(f"INDEX N={(k - at) % 6}", a.dry); at = k
            logs.append(calibrate_chamber(k, cal, a.dry))
        if not a.dry:
            json.dump(cal, open(Path(__file__).with_name("calibration.json"), "w"))
        print(json.dumps([{x: v for x, v in r.items() if x != "sweep"} for r in logs]))
        gcode("SAFE_HEIGHT", a.dry)
        return
    for k in ks:
        if k != at:
            gcode(f"INDEX N={(k - at) % 6}", a.dry); at = k
        logs.append(chamber(k, cal, a.dry))
    gcode("SAFE_HEIGHT", a.dry)
    Path("runs").mkdir(exist_ok=True)
    json.dump(logs, open(f"runs/{time.strftime('%Y%m%d-%H%M')}.json", "w"), indent=1)


if __name__ == "__main__":
    main()
