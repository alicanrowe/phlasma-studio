"""SO-ARM102 follower: PHLASMA holding torques against published figures (roboninecom/SO-ARM102, CERN-OHL-P-2.0; docs/specifications.md).
Published inputs used: link lengths axis to axis (119, 139, 62 + 132 mm), horizontal reach 483 mm, rated payload 300 g, joints 2 and 3 are STS3250 servos.
Servo figure: STS3250 12 V peak stall 50 kgf.cm = 4.90 N.m, rated 16 kgf.cm = 1.57 N.m (openelab.io listing of the Feetech STS3250-C001; a retailer's copy of the maker's sheet).
Link masses are NOT published: PHLASMA takes the plastic volumes from the STEP and prints a range for fill 25 % to 100 % of PET-CF density 1.3 g/cm3; servo masses are an assumption (70 g).
The joint axes are STATED (the serial chain below is built by hand from the published lengths), not inferred from the STEP: the STEP's instance poses are not a consistent assembly.
Run: PYTHONPATH=<repo> python so_arm102_static.py"""
import json
import math

import trimesh

from phlasma.cad import mates as MT
from phlasma.cad.mech import Mech, T

L2, L3, L4 = 119.0, 139.0, 62.0 + 132.0            # shoulder to elbow, elbow to wrist flex, wrist flex to tip (published, axis to axis)
PUBLISHED_REACH_H, PAYLOAD_KG = 483.0, 0.300
STALL_PEAK, STALL_RATED = 4.90, 1.57                # STS3250, N m
VOL_CM3 = {"upper_arm": 47.0 + 46.6, "forearm": 26.3 * 2, "wrist": 25.2, "gripper": 28.0 + 10.6 * 2 + 18.0 + 5.8}      # from the STEP (see so_parts)
SERVO_KG = 0.070                                    # assumed


def build():
    m = Mech("so102")
    box = lambda: trimesh.creation.box(extents=(2, 2, 2))
    for n in ("base", "turret", "upper", "fore", "wrist", "grip"):
        m.add(n, mesh=box())
    m.revolute("j1", "base", "turret", origin=T(0, 0, 0), axis=(0, 0, 1))
    m.revolute("j2", "turret", "upper", origin=T(0, 0, 85.0), axis=(0, 1, 0))
    m.revolute("j3", "upper", "fore", origin=T(L2, 0, 0), axis=(0, 1, 0))
    m.revolute("j4", "fore", "wrist", origin=T(L3, 0, 0), axis=(0, 1, 0))
    m.fixed("tip", "wrist", "grip", origin=T(L4, 0, 0))
    return m


def torques(fill):
    m = build()
    rho = 1.3 * fill / 1000.0                       # kg per cm3
    mass = {k: v * rho for k, v in VOL_CM3.items()}
    loads = [{"part": "upper", "point": [L2 / 2, 0, 0], "gravity_kg": mass["upper_arm"]},
             {"part": "fore", "point": [L3 / 2, 0, 0], "gravity_kg": mass["forearm"] + SERVO_KG},         # elbow servo rides on the forearm side
             {"part": "wrist", "point": [L4 * 0.3, 0, 0], "gravity_kg": mass["wrist"] + SERVO_KG},
             {"part": "grip", "point": [0, 0, 0], "gravity_kg": mass["gripper"] + SERVO_KG},
             {"part": "grip", "point": [0, 0, 0], "gravity_kg": PAYLOAD_KG},
             {"part": "upper", "point": [0, 0, 0], "gravity_kg": SERVO_KG}]
    out = {}
    for tag, q in (("horizontal", {"j2": 0.0, "j3": 0.0, "j4": 0.0}),):
        t = MT.driver_loads(m, q, loads)
        out[tag] = {k: round(abs(t[k]), 3) for k in ("j2", "j3", "j4")}
    return out, {k: round(v, 3) for k, v in mass.items()}


if __name__ == "__main__":
    res = {}
    for fill in (0.25, 1.0):
        t, ms = torques(fill)
        res[str(fill)] = {"torques_nm": t, "link_masses_kg": ms}
    reach = L2 + L3 + L4
    res["reach_straight_mm"] = reach
    res["published_horizontal_radius_mm"] = PUBLISHED_REACH_H
    res["reach_difference_pct"] = round(100 * (reach - PUBLISHED_REACH_H) / PUBLISHED_REACH_H, 1)
    for fill in ("0.25", "1.0"):
        s = res[fill]["torques_nm"]["horizontal"]
        res[fill]["margin_vs_peak_stall"] = {k: round(STALL_PEAK / s[k], 2) for k in ("j2", "j3")}
        res[fill]["margin_vs_rated"] = {k: round(STALL_RATED / s[k], 2) for k in ("j2", "j3")}
    print(json.dumps(res, indent=1))
