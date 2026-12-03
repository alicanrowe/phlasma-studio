"""TRAIL: a four-legged carrier for rough terrain: 3 DOF per leg (abduction, hip, knee), belt-driven knee from a coaxial actuator.
Original design, mm, Z up, +X forward. Role: carry a 6 kg payload (radio, sensors, resupply) where wheels cannot go.

Frames: chassis at its centre. Every leg is drawn once at the front-left corner and mirrored for the other three.
Leg frames: bracket frame origin A = the abduction axis point; thigh frame origin = hip axis; shank frame origin = knee axis.
"""
import math
import numpy as np
from build123d import mirror, Plane
from phlasma.cad.mech import Mech, T
from phlasma.cad import drive
from common import *

AX, AY = 300.0, 70.0                 # abduction axis point on the front-left corner (world, chassis frame)
HX = 53.0                            # hip axis x in the bracket frame
LT, LS = 220.0, 220.0                # thigh and shank length (axis to axis)
ACT = {"abd": dict(r=38.0, L=50.0, peak=40.0, kg=1.1), "hip": dict(r=45.0, L=54.0, peak=70.0, kg=1.9),
       "knee": dict(r=45.0, L=54.0, peak=70.0, kg=1.9)}
HOME = {"abd": 0.0, "hip": 30.0, "knee": -60.0}


def _mir(shape, sx, sy):
    if sx < 0:
        shape = mirror(shape, Plane.YZ)
    if sy < 0:
        shape = mirror(shape, Plane.XZ)
    return shape


def _axis(a, sx, sy):
    R = np.diag([sx, sy, 1.0])
    return tuple(-(R @ np.asarray(a, float)))


def _leg_shapes():
    s = {}
    s["abd_act"] = cylx(ACT["abd"]["r"], ACT["abd"]["L"], 250 + ACT["abd"]["L"] / 2, AY, 0)
    s["bracket"] = box(8, 104, 92, 4, 0, 0) - cylx(14, 12, 4, 0, 0)
    ah = ACT["hip"]
    s["hip_act"] = cyly(ah["r"], ah["L"], HX, ah["L"] / 2, 0) - cyly(15, ah["L"] + 2, HX, ah["L"] / 2, 0)
    ak = ACT["knee"]
    s["knee_act"] = cyly(ak["r"], ak["L"], HX, -ak["L"] / 2, 0)
    s["knee_shaft"] = cyly(10, 134 + ak["L"], HX, (134 - ak["L"]) / 2, 0)          # y from -L to 134
    s["hip_pulley"] = cyly(24, 12, HX, 108 + 6, 0)
    # thigh in its own frame: origin on the hip axis, plate y 54..78, runs down -Z to the knee
    yt0, yt1 = 54.0, 78.0
    th = box(44, yt1 - yt0, LT, 0, (yt0 + yt1) / 2, -LT / 2)
    th = th + cyly(22, yt1 - yt0, 0, (yt0 + yt1) / 2, 0) + cyly(22, yt1 - yt0, 0, (yt0 + yt1) / 2, -LT)
    th = th - cyly(15.5, 60, 0, (yt0 + yt1) / 2, 0) - cyly(9.5, 60, 0, (yt0 + yt1) / 2, -LT)
    s["thigh"] = th
    # belt: a thin stadium ring round the two pulleys (hip pulley centre 0, knee pulley centre -LT), y 108..120
    outer = box(52, 12, LT, 0, 114, -LT / 2) + cyly(26, 12, 0, 114, 0) + cyly(26, 12, 0, 114, -LT)
    inner = box(48, 14, LT, 0, 114, -LT / 2) + cyly(24.8, 14, 0, 114, 0) + cyly(24.8, 14, 0, 114, -LT)
    s["belt"] = outer - inner
    ys0, ys1 = 82.0, 106.0
    sh = box(44, ys1 - ys0, LS, 0, (ys0 + ys1) / 2, -LS / 2)
    sh = sh + cyly(22, ys1 - ys0, 0, (ys0 + ys1) / 2, 0)
    sh = sh - cyly(9.0, 40, 0, (ys0 + ys1) / 2, 0)
    s["shank"] = sh
    s["knee_pin"] = cyly(8, ys1 - yt0 + 2, 0, (yt0 - 2 + ys1) / 2, 0)
    s["knee_pulley"] = cyly(24, 12, 0, 108 + 6, 0)
    s["foot"] = Pos(0, (ys0 + ys1) / 2, -LS - 4) * __import__("build123d").Sphere(30)
    return s


def build(p=None):
    p = {"payload_kg": 6.0, **(p or {})}
    m = Mech("trail-quadruped")
    chassis = box(500, 200, 110, 0, 0, 0) - box(494, 194, 108, 0, 0, 3)
    m.add("chassis", shape=chassis, material="aluminium", process="milled")
    m.add("deck", shape=box(420, 180, 6, 0, 0, 58), material="aluminium", process="milled")
    m.fixed("deck_mount", "chassis", "deck")
    m.add("battery", shape=box(190, 110, 62, -60, 0, -22), material="steel", role="bought",
          bom=bom("6S 22 Ah Li-ion pack with BMS, 22.2 V, 488 Wh", "Molicel P45B / custom pack, to be quoted", 420.0, mass_kg=2.9))
    m.fixed("battery_mount", "chassis", "battery")
    m.add("compute", shape=box(120, 80, 36, 150, 0, -30), material="steel", role="bought",
          bom=bom("Jetson Orin NX 16GB on carrier, with IMU and 4G/mesh radio", "Seeed / Connect Tech class", 900.0, mass_kg=0.8))
    m.fixed("compute_mount", "chassis", "compute")
    m.add("payload", shape=box(300, 150, 100, -20, 0, 111), material="composite", role="bought",
          bom=bom("Mission payload dummy (radio relay or resupply crate), 6 kg", "customer", 0.0, mass_kg=p["payload_kg"]))
    m.fixed("payload_mount", "deck", "payload")
    m.add("sensor_head", shape=cylz(30, 46, 215, 0, 61) + cylz(18, 30, 215, 0, 107), material="steel", role="bought",
          bom=bom("Stereo depth camera + 3D lidar head, Ø60", "Intel RealSense / Livox class", 650.0, mass_kg=0.45))
    m.fixed("sensor_mount", "deck", "sensor_head")
    base = _leg_shapes()
    for sx in (1, -1):
        for sy in (1, -1):
            tag = ("F" if sx > 0 else "H") + ("L" if sy > 0 else "R")
            n = lambda k: f"{tag}_{k}"
            sh = {k: _mir(v, sx, sy) for k, v in base.items()}
            # abd actuator is drawn in chassis coordinates, bracket and children in the bracket frame (origin A)
            m.add(n("abd_act"), shape=sh["abd_act"], material="steel", role="bought",
                  bom=bom("Quasi-direct-drive actuator, Ø76 x 50, 40 Nm peak, 9:1, dual encoder", "to be quoted: T-Motor / Unitree class", 480.0, mass_kg=ACT["abd"]["kg"]))
            m.fixed(n("abd_mount"), "chassis", n("abd_act"))
            m.add(n("bracket"), shape=sh["bracket"], material="aluminium", process="milled")
            O = T(sx * AX, sy * AY, 0)
            m.revolute(n("abd"), n("abd_act"), n("bracket"), origin=O, axis=_axis((1, 0, 0), sx, sy), limits=(-35.0, 35.0), home=HOME["abd"])
            for k, tipo in (("hip_act", "hip"), ("knee_act", "knee")):
                m.add(n(k), shape=sh[k], material="steel", role="bought",
                      bom=bom(f"Quasi-direct-drive actuator, Ø90 x 54, {ACT[tipo]['peak']:.0f} Nm peak, 9:1, dual encoder, hollow shaft",
                              "to be quoted: Unitree / T-Motor class", 750.0, mass_kg=ACT[tipo]["kg"]))
                m.fixed(n(k + "_mount"), n("bracket"), n(k))
            m.add(n("knee_shaft"), shape=sh["knee_shaft"], material="steel", role="bought",
                  bom=bom("20 mm hollow-bore drive shaft, knee actuator to pulley", "Misumi", 22.0, mass_kg=0.12))
            m.fixed(n("knee_shaft_mount"), n("bracket"), n("knee_shaft"))
            m.add(n("hip_pulley"), shape=sh["hip_pulley"], material="aluminium", process="milled")
            m.fixed(n("hip_pulley_mount"), n("knee_shaft"), n("hip_pulley"))
            m.add(n("thigh"), shape=sh["thigh"], material="aluminium", process="milled")
            m.revolute(n("hip"), n("bracket"), n("thigh"), origin=T(sx * HX, 0, 0), axis=_axis((0, 1, 0), sx, sy), limits=(-50.0, 85.0), home=HOME["hip"])
            m.add(n("belt"), shape=sh["belt"], material="rubber", role="bought",
                  bom=bom("Polyurethane timing belt 5M, 12 mm, 1:1, closed loop 560 mm", "Gates / Misumi", 18.0, mass_kg=0.05))
            m.fixed(n("belt_mount"), n("thigh"), n("belt"))
            m.add(n("shank"), shape=sh["shank"], material="aluminium", process="milled")
            m.revolute(n("knee"), n("thigh"), n("shank"), origin=T(0, 0, -LT), axis=_axis((0, 1, 0), sx, sy), limits=(-140.0, -8.0), home=HOME["knee"])
            m.add(n("knee_pin"), shape=sh["knee_pin"], material="steel", role="bought",
                  bom=bom("16 mm ground pin with retaining rings", "Misumi", 8.0, mass_kg=0.09))
            m.fixed(n("knee_pin_mount"), n("shank"), n("knee_pin"))
            m.add(n("knee_pulley"), shape=sh["knee_pulley"], material="aluminium", process="milled")
            m.fixed(n("knee_pulley_mount"), n("shank"), n("knee_pulley"))
            m.add(n("foot"), shape=sh["foot"], material="rubber", role="bought",
                  bom=bom("Ø60 solid rubber foot, Shore A 70, M10 stud", "McMaster", 12.0, mass_kg=0.18))
            m.fixed(n("foot_mount"), n("shank"), n("foot"))
            for a, b in ((n("abd_act"), n("bracket")), (n("bracket"), n("hip_act")), (n("bracket"), n("knee_act")),
                         (n("hip_act"), n("knee_act")), (n("hip_act"), n("thigh")), (n("hip_act"), n("knee_shaft")),
                         (n("knee_act"), n("knee_shaft")), (n("knee_shaft"), n("thigh")), (n("knee_shaft"), n("hip_pulley")),
                         (n("thigh"), n("knee_pin")), (n("thigh"), n("shank")), (n("thigh"), n("belt")), (n("belt"), n("hip_pulley")),
                         (n("belt"), n("knee_pulley")), (n("shank"), n("knee_pin")), (n("shank"), n("knee_pulley")),
                         (n("shank"), n("foot")), (n("bracket"), n("knee_shaft")), (n("knee_pin"), n("knee_pulley")),
                         (n("knee_pin"), n("belt")), (n("chassis"), n("abd_act")), (n("hip_pulley"), n("thigh")),
                         (n("hip_pulley"), n("hip_act")), (n("knee_shaft"), n("hip_pulley"))):
                m.allow(a, b, why="declared contact, fit or bore", max_mm3=6000.0, min_clear=0.0)
    for a, b in (("chassis", "deck"), ("deck", "payload"), ("deck", "sensor_head"), ("chassis", "battery"), ("chassis", "compute"),
                 ("payload", "sensor_head")):
        m.allow(a, b, why="mounted", max_mm3=4000.0, min_clear=0.0)

    # ---------------- functions
    def planar_ik(fx, fz):
        """hip angle and knee angle (deg, our sign: foot backward positive at the hip, knee negative) for a foot at (fx, fz) from the hip axis"""
        d = math.hypot(fx, fz)
        if d > LT + LS - 1.0 or d < 40.0:
            return None
        cosk = (d * d - LT * LT - LS * LS) / (2 * LT * LS)
        k = -math.degrees(math.acos(max(-1.0, min(1.0, cosk))))               # interior bend, knee back means negative
        k = -(180.0 - math.degrees(math.acos((LT * LT + LS * LS - d * d) / (2 * LT * LS))))
        phi = math.degrees(math.atan2(-fx, -fz))                               # direction of the hip-to-foot line, backward positive
        beta = math.degrees(math.acos((LT * LT + d * d - LS * LS) / (2 * LT * d)))
        return phi + beta, k

    def total_mass(mm):
        return mass_props(mm)[0], mass_props(mm)[1]

    def torques(mm):
        M, _ = total_mass(mm)
        F = 1.3 * M * 9.81 / 2.0          # trot: two diagonal feet carry the weight, 1.3 dynamic factor
        worst = {"abd": 0.0, "hip": 0.0, "knee": 0.0}
        bad = []
        lim = {"hip": (-50.0, 85.0), "knee": (-140.0, -8.0)}
        for fx in np.arange(-130.0, 131.0, 10.0):
            for fz in np.arange(-410.0, -279.0, 10.0):
                ik = planar_ik(fx, fz)
                if ik is None:
                    bad.append((fx, fz)); continue
                h, k = ik
                if not (lim["hip"][0] <= h <= lim["hip"][1] and lim["knee"][0] <= k <= lim["knee"][1]):
                    bad.append((fx, fz)); continue
                # torque about hip = vertical force F at the foot x offset (foot x measured from the hip axis); about knee, from the knee
                th = math.radians(h)
                kx, kz = -LT * math.sin(th), -LT * math.cos(th)             # knee position
                tau_hip = abs(F * fx * 1e-3)
                tau_knee = abs(F * (fx - kx) * 1e-3)
                worst["hip"] = max(worst["hip"], tau_hip)
                worst["knee"] = max(worst["knee"], tau_knee)
        # abduction: vertical force x lateral offset of foot from the abd axis (62 mm) + side load 0.3 F at the stance height
        worst["abd"] = F * 0.062 + 0.3 * F * 0.38
        out, ok = {}, True
        for k in ("abd", "hip", "knee"):
            mg = ACT[k]["peak"] / worst[k]
            out[k] = {"need_nm": round(worst[k], 1), "peak_nm": ACT[k]["peak"], "margin": round(mg, 2)}
            ok &= mg >= 2.0
        return ok and not bad, {"robot_kg": round(M, 1), "foot_force_n": round(F, 0), **out, "min_margin": 2.0,
                                "workspace_cells_outside_limits": len(bad),
                                "assumes": "trot, two feet carry the weight x1.3, foot travel +-130 mm, stance height 280 to 410 mm"}
    m.expect("torque_margin_2x", torques)

    def stability(mm):
        M, cm = total_mass(mm)
        W = mm.pose(HOME)
        feet = {k: (W[k] @ np.array([0, 88.0, -LS - 4 - 30, 1.0]))[:3] for k in [f"{t}_foot" for t in ("FL", "FR", "HL", "HR")]}
        fz = min(v[2] for v in feet.values())
        hcm = cm[2] - fz
        xs = [v[0] for v in feet.values()]; ys = [v[1] for v in feet.values()]
        # tipping angle on a slope = atan(distance from the CoM to the nearest tipping edge / CoM height)
        lat = math.degrees(math.atan2(min(max(ys) - cm[1], cm[1] - min(ys)), hcm))
        lon = math.degrees(math.atan2(min(max(xs) - cm[0], cm[0] - min(xs)), hcm))
        return lat >= 20.0 and lon >= 30.0, {"com_height_mm": round(float(hcm), 0), "com_xy_mm": [round(float(cm[0]), 1), round(float(cm[1]), 1)],
                                              "side_slope_tip_deg": round(lat, 1), "fore_aft_slope_tip_deg": round(lon, 1),
                                              "want_side_deg": 20.0, "want_fore_aft_deg": 30.0, "foot_track_mm": round(max(ys) - min(ys), 0),
                                              "wheelbase_mm": round(max(xs) - min(xs), 0)}
    m.expect("stands_on_a_slope", stability)

    def energy(mm):
        M, _ = total_mass(mm)
        # cost of transport 0.8 (dimensionless, typical for electric quadrupeds at walking speed) at 0.8 m/s, plus 35 W for compute and sensors
        p_move = 0.8 * M * 9.81 * 0.8
        p = p_move + 35.0
        hours = 488.0 * 0.85 / p
        return hours >= 1.5, {"average_w": round(p, 0), "battery_wh": 488.0, "usable_fraction": 0.85, "hours": round(hours, 2), "want_hours": 1.5,
                              "assumes": "cost of transport 0.8 at 0.8 m/s plus 35 W for compute and sensors (a planning figure, not measured)"}
    m.expect("endurance", energy)
    return m


if __name__ == "__main__":
    import sys
    r = build().check(out=sys.argv[1] if len(sys.argv) > 1 else "run/trail", n=36)
    print(r["ready"], r["failed"])
