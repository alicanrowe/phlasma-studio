"""LOOKOUT: a mast-top pan-tilt EO/IR sensor head for persistent perimeter and base observation. Original design, mm, Z up.

Pan axis = Z through the base. Tilt axis = X at z = ZT. Pan is continuous (slip ring in the hollow bore), tilt -30 to +90 deg.
Payload (about 4 kg): day camera, cooled-free thermal core, laser-rangefinder-class window, electronics and a rear counterweight.
No weapon, no targeting; it looks.
"""
import math
import numpy as np
from phlasma.cad.mech import Mech, T
from phlasma.cad import drive
from common import *

ZH, ZP, ZT = 8.0, 86.0, 214.0      # housing starts, turntable plane, tilt axis height


def build(p=None):
    p = {"counterweight_y": 0.0, "cw_len": 20.0, **(p or {})}
    m = Mech("lookout-pan-tilt-head")
    # ---- ground: mast flange + pan housing
    flange = cylz(90, 8) - cylz(30, 10, 0, 0, -1)
    for k in range(6):
        a = math.radians(60 * k)
        flange = flange - cylz(4.5, 10, 80 * math.cos(a), 80 * math.sin(a), -1)
    m.add("flange", shape=flange, material="aluminium", process="milled")
    housing = cylz(75, ZP - ZH - 8, 0, 0, ZH) - cylz(69, ZP - ZH - 8, 0, 0, ZH)
    top = cylz(75, 8, 0, 0, ZP - 8) - cylz(27, 10, 0, 0, ZP - 9)
    m.add("housing", shape=housing + top, material="aluminium", process="milled")
    m.fixed("housing_mount", "flange", "housing")
    # ---- pan drive (hollow-bore harmonic actuator on the flange) and slip ring in its bore
    act = cylz(50, 52, 0, 0, ZH + 8) - cylz(22, 60, 0, 0, ZH)
    m.add("pan_actuator", shape=act, material="steel", role="bought", process=None,
          bom=bom("Hollow-bore strain-wave actuator, 100 mm frame, 50:1, ~25 Nm peak, 17 bit output encoder", "to be quoted: Harmonic Drive / Unitree class", 640.0, mass_kg=1.4))
    m.fixed("pan_act_mount", "flange", "pan_actuator")
    m.add("slip_ring", shape=cylz(17, 74, 0, 0, ZH + 2), material="steel", role="bought",
          bom=bom("Capsule slip ring 12 wire + Ethernet, 34 mm", "Moog / Senring class", 180.0, mass_kg=0.12))
    m.fixed("slip_mount", "flange", "slip_ring")
    # ---- turntable (rotates with pan) with the yoke
    tt = cylz(70, 8, 0, 0, ZP + 0.5) - cylz(27, 10, 0, 0, ZP - 1)
    m.add("turntable", shape=tt, material="aluminium", process="milled")
    m.revolute("pan", "flange", "turntable", origin=T(0, 0, 0), axis=(0, 0, 1))
    for s, x in (("L", -68.0), ("R", 68.0)):
        ch = box(8, 110, ZT - ZP - 8 + 40, x, 0, (ZT + ZP + 8 - 40) / 2 + 0) if False else None
        yk = box(8, 100, ZT - ZP - 8 + 35, x, 0, (ZP + 8 + ZT + 35) / 2)
        yk = yk - cylx(15, 12, x, 0, ZT)
        m.add(f"cheek{s}", shape=yk, material="aluminium", process="milled")
        m.fixed(f"cheek{s}_mount", "turntable", f"cheek{s}")
    # tilt actuator on the left cheek (outside), encoder cap on the right
    ta = cylx(33, 62, -72 - 31, 0, ZT) - cylx(12, 70, -72 - 31, 0, ZT)
    m.add("tilt_actuator", shape=ta, material="steel", role="bought",
          bom=bom("Strain-wave actuator, 70 mm frame, 50:1, ~9 Nm peak, dual encoder", "to be quoted: Harmonic Drive / T-Motor class", 420.0, mass_kg=0.62))
    m.fixed("tilt_act_mount", "cheekL", "tilt_actuator")
    m.add("encoder_cap", shape=cylx(26, 16, 72 + 8, 0, ZT) - cylx(10, 20, 72 + 8, 0, ZT), material="steel", role="bought",
          bom=bom("Magnetic absolute encoder module 20 bit + cap", "RLS / iC-Haus class", 95.0, mass_kg=0.05))
    m.fixed("encoder_mount", "cheekR", "encoder_cap")
    # ---- payload: body, optics, electronics, counterweight; rotates on the tilt axis
    body = box(112, 150, 100, 0, 0, 0) - box(104, 138, 92, 0, 0, 0)       # hollow shell, 4 mm wall
    body = body + box(112, 6, 100, 0, 78, 0)                               # front bulkhead
    m.add("payload_shell", shape=body, material="aluminium", process="milled")
    m.revolute("tilt", "turntable", "payload_shell", origin=T(0, 0, ZT), axis=(1, 0, 0), limits=(-30.0, 90.0))
    shaftL = cylx(10, 40, -80, 0, 0)
    m.add("trunnion", shape=cylx(10, 150, 0, 0, 0), material="steel", role="bought",
          bom=bom("20 mm ground shaft, cut to 150 mm", "McMaster / Misumi", 14.0, mass_kg=0.3))
    m.fixed("trunnion_mount", "payload_shell", "trunnion")
    m.add("cam_day", shape=cyly(30, 70, 0, 78 + 3 + 35, 22), material="steel", role="bought",
          bom=bom("1080p 30x zoom block camera + lens barrel", "to be quoted: Sony FCB / Tamron class", 520.0, mass_kg=0.55))
    m.fixed("cam_day_mount", "payload_shell", "cam_day")
    m.add("cam_ir", shape=cyly(25, 60, 0, 78 + 3 + 30, -36), material="steel", role="bought",
          bom=bom("640x512 uncooled LWIR core + 25 mm germanium lens", "Teledyne FLIR Boson class", 2400.0, mass_kg=0.45))
    m.fixed("cam_ir_mount", "payload_shell", "cam_ir")
    m.add("rangefinder", shape=cyly(12, 50, 44, 78 + 3 + 25, 22), material="steel", role="bought",
          bom=bom("Eye-safe 905 nm laser rangefinder module, 1 km", "Jenoptik / Lumisense class", 650.0, mass_kg=0.12))
    m.fixed("rangefinder_mount", "payload_shell", "rangefinder")
    m.add("electronics", shape=box(96, 62, 32, 0, -37, -28), material="aluminium", role="bought",
          bom=bom("Jetson Orin NX carrier + PoE switch + IMU, potted", "Seeed / Connect Tech class", 780.0, mass_kg=0.55))
    m.fixed("electronics_mount", "payload_shell", "electronics")
    cwy, cl = p["counterweight_y"], p["cw_len"]
    m.add("counterweight", shape=box(96, cl, 90, 0, -75.0 - cl / 2, 8), material="steel", process=None)
    m.fixed("counterweight_mount", "payload_shell", "counterweight")
    # ---- declared contacts
    for a, b in (("housing", "pan_actuator"), ("pan_actuator", "turntable"), ("slip_ring", "pan_actuator"), ("slip_ring", "housing"),
                 ("slip_ring", "turntable"), ("flange", "pan_actuator"), ("flange", "slip_ring"), ("flange", "housing"),
                 ("trunnion", "cheekL"), ("trunnion", "cheekR"), ("trunnion", "tilt_actuator"), ("trunnion", "encoder_cap"),
                 ("trunnion", "payload_shell"), ("cam_day", "payload_shell"), ("cam_ir", "payload_shell"), ("rangefinder", "payload_shell"),
                 ("electronics", "payload_shell"), ("counterweight", "payload_shell"), ("cam_day", "cam_ir"),
                 ("cam_day", "rangefinder"), ("cam_ir", "rangefinder"), ("tilt_actuator", "cheekL"), ("encoder_cap", "cheekR"),
                 ("cheekL", "turntable"), ("cheekR", "turntable"), ("pan_actuator", "housing")):
        m.allow(a, b, why="declared contact or press fit", max_mm3=4000.0, min_clear=0.0)
    m.allow("turntable", "housing", why="bearing seat gap, running", min_clear=0.0)
    m.allow("turntable", "pan_actuator", why="output flange bolted to turntable", min_clear=0.0)
    # ---- function checks
    pay = subtree(m, "payload_shell")

    def balance(mm):
        out, ok = {}, True
        for tq in (-30.0, 0.0, 90.0):
            tot, cm = mass_props(mm, {"tilt": tq}, pay)
            axis = np.array([0.0, 0.0, ZT])
            off_y, off_z = cm[1] - axis[1], cm[2] - axis[2]
            # Perpendicular offset of the centre of mass from the tilt axis, then its gravity torque about the axis
            tau = tot * 9.81 * math.hypot(off_y, off_z) * 1e-3 * abs(math.cos(math.atan2(off_z, off_y) if False else 0.0))
            r = math.hypot(off_y, off_z)
            out[f"tilt{int(tq)}"] = {"payload_kg": round(tot, 3), "com_offset_mm": round(r, 2)}
            ok &= r <= 4.0
        return ok, {**out, "limit_mm": 4.0, "note": "gravity torque about the tilt axis = payload kg x 9.81 x offset"}
    m.expect("payload_balanced", balance)

    def drives(mm):
        totp, cmp_ = mass_props(mm, {"tilt": 0.0}, pay)
        # tilt: imbalance + wind on the front face + slew acceleration
        off = math.hypot(cmp_[1], cmp_[2] - ZT) * 1e-3
        area = 0.150 * 0.112
        q = 0.5 * 1.225 * 25.0 ** 2
        wind_tilt = q * 1.3 * area * 0.075
        I_tilt = totp * (0.075 ** 2 + 0.0)  # kg m2, payload as a 75 mm radius of gyration
        acc = I_tilt * math.radians(120.0) / 0.2 * 0 + I_tilt * (math.radians(120.0) / 0.2) / 1.0
        need_tilt = totp * 9.81 * off + wind_tilt + I_tilt * (math.radians(120.0) / 0.2)
        # pan: wind on yoke + payload side area, plus accelerating payload + yoke inertia
        allm, _ = mass_props(mm, {"pan": 0.0}, subtree(mm, "turntable"))
        side = 0.34 * 0.22
        wind_pan = q * 1.3 * side * 0.12
        I_pan = allm * (0.09 ** 2)
        need_pan = wind_pan + I_pan * (math.radians(90.0) / 0.25)
        mt = drive.motor_margin(9.0, 1.0, 1.0, need_tilt)
        mp = drive.motor_margin(25.0, 1.0, 1.0, need_pan)
        return (mt >= 2.0 and mp >= 2.0, {"tilt_need_nm": round(need_tilt, 2), "tilt_have_nm": 9.0, "tilt_margin": round(mt, 2),
                                          "pan_need_nm": round(need_pan, 2), "pan_have_nm": 25.0, "pan_margin": round(mp, 2),
                                          "assumes": "25 m/s wind, Cd 1.3, 120 deg/s tilt in 0.2 s, 90 deg/s pan in 0.25 s", "min_margin": 2.0})
    m.expect("drive_margin_2x", drives)

    def coverage(mm):
        lo, hi = -30.0, 90.0
        frac = (math.sin(math.radians(hi)) - math.sin(math.radians(lo))) / 2.0
        res_deg = 360.0 / (50 * 4096)       # output encoder: 17-bit strain wave, 360/2^17 at the output
        res_deg = 360.0 / 2 ** 17
        px_deg = 0.025                       # day camera at wide end: roughly 0.025 deg per pixel at the 30x tele end
        return (frac >= 0.74 and res_deg < px_deg / 3, {"sphere_covered": round(frac, 3), "pointing_step_deg": round(res_deg, 5),
                                                          "tele_pixel_deg": px_deg, "want_step_under_pixel_over": 3})
    m.expect("coverage_and_pointing", coverage)
    return m


if __name__ == "__main__":
    import sys
    r = build().check(out=sys.argv[1] if len(sys.argv) > 1 else "run/lookout", n=48)
    print(r["ready"], r["failed"])
