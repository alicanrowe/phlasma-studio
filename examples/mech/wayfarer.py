"""WAYFARER: an original transforming ground-and-air robot. Four legs, each ending in a ducted fan wrapped in a wheel.

  roll   legs folded low, the wheels drive on the ground
  stand  legs extended, the robot walks or perches on locked wheels
  fly    legs tucked up beside the body, each pod turned a quarter turn so its fan faces up: a quadcopter

PHLASMA judges every mode and every transition between them (clash sweep along the whole path), the drive torques, the
thrust balance and the tip-over margins. Body axes: X forward, Y left, Z up. mm, deg, kg. Shapes are built in the frame of
the joint that carries them (see phlasma.cad.mech).

  PYTHONPATH=. python3 examples/mech/wayfarer.py [out_dir]
"""
import json
import math
import os
import sys
import time

import numpy as np
from build123d import Box, Cylinder, Align, Pos, Rot, Solid, Wire, Plane, Sphere, Face, Axis, Edge, Vector

from phlasma.cad import surface as S
from phlasma.cad.mech import Mech, T

C = (Align.CENTER, Align.CENTER, Align.CENTER)
DENS = {"aluminium": 2700.0, "steel": 7850.0, "printed": 1250.0, "composite": 1600.0, "rubber": 1100.0}
G = 9.81
HIP_X, HIP_Y, THIGH, SHANK, KNEE_OUT, BAR_Y, POD_OUT = 200.0, 175.0, 180.0, 180.0, 50.0, 55.0, 215.0
PIVOT = 35.0                                            # the pod turns about pins this far from the ring centre, on the inlet side
R_IN, R_TIRE_IN, R_TIRE = 105.0, 124.0, 152.0
PARAMS = {"mtow": 14.0, "fan_kgf": 5.6, "batt_kg": 2.4, "batt_x": 0.0}
SKIN = 1.6e-6 * 1.4


def bom(mpn, vendor, price, **kw):
    return {"mpn": mpn, "vendor": vendor, "price_usd": price, "verified": False, **kw}


def limb(length, a0, b0, a1, b1):
    """tapered elliptical link hanging from z=0 to z=-length"""
    return Solid.make_loft([Wire.make_ellipse(a0, b0, Plane.XY), Wire.make_ellipse(a1, b1, Plane.XY.offset(-length))])


def ycyl(r, h, x=0.0, y=0.0, z=0.0):
    return Pos(x, y, z) * (Rot(90, 0, 0) * Cylinder(r, h, align=C))


def tire_ring(sy):
    """wheel: a revolved rubber ring around the duct, axis along Y, with tread grooves"""
    prof = Wire.make_polygon([Vector(R_TIRE_IN, 0, -24), Vector(R_TIRE - 6, 0, -24), Vector(R_TIRE, 0, -16), Vector(R_TIRE, 0, 16),
                              Vector(R_TIRE - 6, 0, 24), Vector(R_TIRE_IN, 0, 24)], close=True)
    ring = Solid.revolve(Face(prof), 360, Axis.Z)
    for k in range(-2, 3):                                   # tread: shallow rings
        ring = ring - Pos(0, 0, k * 9) * (Solid.revolve(Face(Wire.make_polygon([Vector(R_TIRE - 2.4, 0, -1.4), Vector(R_TIRE + 1, 0, -1.4),
                                                                              Vector(R_TIRE + 1, 0, 1.4), Vector(R_TIRE - 2.4, 0, 1.4)], close=True)), 360, Axis.Z))
    return Rot(-90 * sy, 0, 0) * ring


def build(p=None):
    p = {**PARAMS, **(p or {})}
    m = Mech("wayfarer-roll-stand-fly")
    GUN = ("wood", (0.058, 0.066, 0.082))
    ORANGE = ("metal", (0.90, 0.30, 0.03))
    ALU = ("metal", (0.62, 0.64, 0.68))
    # ---- body: a flat lofted hull with panel grooves and a sensor eye
    st = [(300, 6, 6, 0, 2.0), (262, 70, 38, 0, 2.5), (130, 128, 56, 4, 3.0), (-130, 134, 56, 4, 3.0), (-262, 70, 38, 2, 2.5), (-300, 6, 6, 0, 2.0)]
    fn = lambda s=0.0: S.body(st, s)
    hull = fn()
    for x in (180.0, 0.0, -180.0):
        hull = hull - S.groove(fn, x, width=0.9, depth=0.45)
    hull = hull + S.body([(190, 6, 6, 56, 2), (140, 70, 20, 56, 2.5), (-140, 70, 20, 56, 2.5), (-190, 6, 6, 56, 2)])      # dorsal cover
    hull = hull - Pos(284, 0, 4) * Sphere(26)
    m.add("body", shape=hull, material="composite", process="printed", bom={"mass_kg": hull.area * 0.9 * SKIN}, look=GUN, tol=0.1, ang=0.25)
    m.add("eye", shape=Sphere(26), material="steel", role="bought",
          bom=bom("Wide-angle depth camera + IMU module", "Intel RealSense / OAK-D class", 350.0, mass_kg=0.12), look=("clay", (0.5, 0.02, 0.02)))
    m.revolute("eye_pan", "body", "eye", origin=T(284, 0, 4), axis=(0, 0, 1), limits=(-60.0, 60.0))
    m.add("battery", shape=Pos(p["batt_x"], 0, -4) * Box(190, 150, 62, align=C), material="steel", role="bought",
          bom=bom("12S 10 Ah Li-ion pack", "Molicel P42A build class", 640.0, mass_kg=p["batt_kg"]))
    m.fixed("battery_mount", "body", "battery")
    m.add("avionics", shape=Pos(178, 0, 8) * Box(110, 90, 36, align=C), material="aluminium", role="bought",
          bom=bom("Flight and motion controller, ESCs, radio", "Cube Orange+ / ODrive class", 900.0, mass_kg=0.55))
    m.fixed("avionics_mount", "body", "avionics")
    for a in ("battery", "avionics"):
        m.allow("body", a, why="internal mount", max_mm3=6e6, min_clear=0.0)
    m.allow("body", "eye", why="ball socket", max_mm3=4e4, min_clear=0.0)

    housing, _ = S.duct(r_in=R_IN, length=130.0, lip=15.0, wall=3.0, hub_r=30.0, hub_len=80.0, vanes=5, fan_clear=-16.5)
    race = Solid.revolve(Face(Wire.make_polygon([Vector(R_IN + 2.5, 0, -14), Vector(R_TIRE_IN - 0.4, 0, -14), Vector(R_TIRE_IN - 0.4, 0, 14),
                                                 Vector(R_IN + 2.5, 0, 14)], close=True)), 360, Axis.Z)
    housing = housing + race
    rotor = S.fan_rotor(r=R_IN - 4.0, blades=9, hub_r=26.0, hub_len=30.0)
    legs = {}
    for fb, sx in (("F", 1), ("R", -1)):
        for lr, sy in (("L", 1), ("R", -1)):
            k = fb + lr
            thigh = limb(THIGH, 30, 19, 24, 15) + ycyl(27, 44, 0, 0, 0) + ycyl(25, 44, 0, sy * KNEE_OUT / 2, -THIGH)
            thigh = thigh + Pos(0, sy * KNEE_OUT / 2, -THIGH) * (Rot(90, 0, 0) * Cylinder(14, KNEE_OUT, align=C))
            m.add(f"thigh{k}", shape=thigh, material="aluminium", process="printed", bom={"mass_kg": 0.32}, look=ORANGE)
            m.revolute(f"hip{k}", "body", f"thigh{k}", origin=T(sx * HIP_X, sy * HIP_Y, 0), axis=(0, 1, 0), limits=(-100.0, 100.0))
            shank = limb(SHANK, 24, 15, 20, 13) + ycyl(24, 38, 0, 0, 0)
            shank = shank + Pos(0, sy * BAR_Y / 2, -SHANK) * (Rot(90, 0, 0) * Cylinder(12, BAR_Y, align=C))
            m.add(f"shank{k}", shape=shank, material="aluminium", process="printed", bom={"mass_kg": 0.26}, look=ORANGE)
            m.revolute(f"knee{k}", f"thigh{k}", f"shank{k}", origin=T(0, sy * KNEE_OUT, -THIGH), axis=(0, 1, 0), limits=(-155.0, 155.0))
            # yoke: crossbar, two prongs reaching round the wheel, pins into the duct wall; its wrist keeps the pod level
            L = POD_OUT + PIVOT - BAR_Y
            yoke = Pos(0, 0, 0) * (Rot(0, 90, 0) * Cylinder(12, 2 * (R_TIRE + 14), align=C))
            for sxp in (-1, 1):
                yoke = yoke + Pos(sxp * (R_TIRE + 14), sy * L / 2, 0) * (Rot(90, 0, 0) * Cylinder(10, L, align=C))
                yoke = yoke + Pos(sxp * (R_TIRE + 14 - 25), sy * L, 0) * (Rot(0, 90, 0) * Cylinder(8, 50, align=C))
            yoke = yoke + ycyl(20, 30, 0, 0, 0)
            m.add(f"yoke{k}", shape=yoke, material="aluminium", process="printed", bom={"mass_kg": 0.22}, look=ORANGE)
            m.revolute(f"wrist{k}", f"shank{k}", f"yoke{k}", origin=T(0, sy * BAR_Y, -SHANK), axis=(0, 1, 0), limits=(-165.0, 165.0))
            pod = Rot(-90 * sy, 0, 0) * (Pos(0, 0, -PIVOT) * housing)
            m.add(f"pod{k}", shape=pod, material="aluminium", process="printed", bom={"mass_kg": 0.55}, look=ALU, tol=0.08, ang=0.3)
            m.revolute(f"tilt{k}", f"yoke{k}", f"pod{k}", origin=T(0, sy * L, 0), axis=(sy, 0, 0), limits=(0.0, 90.0))
            m.add(f"motor{k}", shape=Pos(0, -PIVOT * sy, 0) * (Rot(-90 * sy, 0, 0) * (Pos(0, 0, -14) * Cylinder(26, 44, align=C))), material="steel", role="bought",
                  bom=bom("Outrunner for 210 mm EDF, 12S, 5 kW", "T-Motor / HET class", 480.0, mass_kg=0.6))
            m.fixed(f"motor{k}_mount", f"pod{k}", f"motor{k}")
            m.add(f"fan{k}", shape=Rot(-90 * sy, 0, 0) * rotor, material="composite", role="bought",
                  bom=bom("200 mm 9-blade EDF rotor", "Schuebeler class", 190.0, mass_kg=0.17), look=("metal", (0.10, 0.10, 0.11)), tol=0.25, ang=0.5)
            m.revolute(f"spin{k}", f"pod{k}", f"fan{k}", origin=T(0, -PIVOT * sy, 0), axis=(0, 1, 0))
            m.add(f"tire{k}", shape=tire_ring(sy), material="rubber", process="printed", bom={"mass_kg": 0.38}, look=("clay", (0.025, 0.025, 0.03)))
            m.revolute(f"roll{k}", f"pod{k}", f"tire{k}", origin=T(0, -PIVOT * sy, 0), axis=(0, 1, 0))
            for a, b, why, vol in ((f"body", f"thigh{k}", "hip boss in the hull side", 1e5), (f"thigh{k}", f"shank{k}", "knee knuckle", 1.2e5),
                                   (f"yoke{k}", f"pod{k}", "pins in the duct wall", 6e4), (f"shank{k}", f"yoke{k}", "wrist hub", 1.2e5), (f"pod{k}", f"motor{k}", "motor in the hub", 3e5),
                                   (f"fan{k}", f"motor{k}", "rotor on the shaft", 3e5), (f"pod{k}", f"tire{k}", "tire rides on the bearing race", 8e4),
                                   (f"fan{k}", f"pod{k}", "rotor in the duct", 0.0)):
                m.allow(a, b, why=why, max_mm3=vol, min_clear=0.0)
            legs[k] = (sx, sy)
    for a in ("thighFL", "thighFR", "thighRL", "thighRR"):
        pass

    # -------------------------------------------------------------------------------------- modes
    def q_mode(alpha, beta, tilt, spin=0.0):
        q = {}
        for k, (sx, sy) in legs.items():
            q[f"hip{k}"] = -sx * alpha
            q[f"knee{k}"] = sx * beta
            q[f"tilt{k}"] = tilt
            q[f"wrist{k}"] = sx * (alpha - beta)
        return q
    MODES = {"roll": q_mode(70, 140, 0), "stand": q_mode(12, 24, 0), "fly": q_mode(92, 152, 90)}
    for j, v in MODES["roll"].items():
        m.joints[j].home = v
    m._modes = MODES
    m._legs = legs

    # -------------------------------------------------------------------------------------- physics helpers
    def mass_cg(mm, q=None):
        W = mm.pose(q)
        tot, cm = 0.0, np.zeros(3)
        for n, pt in mm.parts.items():
            kg = pt.bom.get("mass_kg")
            if kg is None:
                kg = abs(float(pt.mesh.volume)) * 1e-9 * DENS.get(pt.material, 2700.0)
            c = (W[n] @ np.append(pt.mesh.center_mass if pt.bom.get("mass_kg") is None else pt.mesh.bounds.mean(axis=0), 1.0))[:3]
            tot += kg
            cm += kg * c
        return tot, cm / max(tot, 1e-9)

    def world_pts(mm, name, q):
        W = mm.pose(q)
        V = np.asarray(mm.parts[name].mesh.vertices)
        return V @ W[name][:3, :3].T + W[name][:3, 3]

    def contacts(mm, q):
        """lowest point of every wheel, the ground plane and the contact polygon"""
        pts, zmin = {}, 1e9
        for k in legs:
            V = world_pts(mm, f"tire{k}", q)
            i = int(np.argmin(V[:, 2]))
            pts[k] = V[i]
            zmin = min(zmin, V[i, 2])
        return pts, zmin

    def body_clear(mm, q, ground):
        return float(world_pts(mm, "body", q)[:, 2].min() - ground)

    def tip_over(cg, pts, ground):
        P = np.array([pts[k][:2] for k in ("FL", "RL", "RR", "FR")])      # counter-clockwise seen from above
        h = cg[2] - ground
        best = 1e9
        for i in range(4):
            a, b = P[i], P[(i + 1) % 4]
            e = (b - a) / np.linalg.norm(b - a)
            n = np.array([-e[1], e[0]])
            d = float(np.dot(cg[:2] - a, n))
            best = min(best, math.degrees(math.atan2(d if d > 0 else -d, h)) * (1 if d > 0 else -1))
        return best

    def weight(mm):
        tot, _ = mass_cg(mm)
        return tot <= p["mtow"], {"total_kg": round(tot, 2), "limit_kg": p["mtow"]}
    m.expect("under_mtow", weight)

    def fly(mm):
        q = MODES["fly"]
        tot, cg = mass_cg(mm, q)
        W = mm.pose(q)
        cen = np.mean([W[f"pod{k}"][:3, 3] for k in legs], axis=0)
        up = [float((W[f"pod{k}"][:3, :3] @ np.array([0, sy, 0]))[2]) for k, (sx, sy) in legs.items()]
        tw = 4 * p["fan_kgf"] / tot
        arm = float(np.linalg.norm(cg[:2] - cen[:2]))
        ok = tw >= 1.6 and arm <= 25.0 and min(up) > 0.99
        return ok, {"thrust_to_weight": round(tw, 2), "need": 1.6, "cg_offset_from_thrust_centroid_mm": round(arm, 1), "limit_mm": 25.0,
                    "fan_axes_up_min_cos": round(min(up), 3)}
    m.expect("fly_hover_balance", fly)

    def roll(mm):
        q = MODES["roll"]
        tot, cg = mass_cg(mm, q)
        pts, z0 = contacts(mm, q)
        spread = max(v[2] for v in pts.values()) - z0
        tip = tip_over(cg, pts, z0)
        clr = body_clear(mm, q, z0)
        return spread <= 4.0 and tip >= 25.0 and clr >= 80.0, {"wheel_height_spread_mm": round(spread, 1), "tip_over_deg": round(tip, 1), "need_deg": 25.0,
                                                               "body_clearance_mm": round(clr, 1), "need_mm": 80.0}
    m.expect("rolls_stable", roll)

    def stand(mm):
        q = MODES["stand"]
        tot, cg = mass_cg(mm, q)
        pts, z0 = contacts(mm, q)
        spread = max(v[2] for v in pts.values()) - z0
        tip = tip_over(cg, pts, z0)
        return spread <= 4.0 and tip >= 25.0, {"wheel_height_spread_mm": round(spread, 1), "tip_over_deg": round(tip, 1), "need_deg": 25.0}
    m.expect("stands_stable", stand)

    def drives(mm):
        """knee torque to hold the robot's weight on four legs in each ground mode, judged with the calibrated drive model"""
        from phlasma.cad.judge import drive_judge
        out, ok = {}, True
        for mode in ("roll", "stand"):
            q = MODES[mode]
            tot, cg = mass_cg(mm, q)
            pts, z0 = contacts(mm, q)
            W = mm.pose(q)
            worst = 0.0
            for k, (sx, sy) in legs.items():
                knee = W[f"shank{k}"][:3, 3]
                lever = abs(float(pts[k][0] - knee[0])) * 1e-3              # m, horizontal from knee to contact
                worst = max(worst, tot / 4 * G * lever * 1.25)             # 25 % for a dynamic step
            r = drive_judge({"name": f"knee ({mode})", "holding_nm": 9.0, "rated_a": 15.0, "run_a": 15.0, "peak_nm": 24.0, "hold_s": 30.0,
                             "need_nm": worst})
            out[mode] = r
            ok &= r["pass_"]
        return ok, {"modes": {k: {"need_nm": v["peak_torque_nm"], "p_pass": v["p_pass"], "margin_p1": v["margin_p1"]} for k, v in out.items()},
                    "actuator": "9 N m rated / 24 N m peak quasi-direct drive (assumed class, unverified)"}
    m.expect("knee_drives_hold_weight", drives)

    m._cg = mass_cg
    m._p = p
    return m


def transitions(m, steps=14):
    """the staged path a controller would follow, in small steps, for the clash sweep: legs move with the pods facing outward
    (roll <-> stand <-> fly legs), and the quarter-turn of the pods happens with the legs already in the fly stance, or alone"""
    M = m._modes

    def lerp(a, b, f, keep_tilt=None):
        q = {j: (1 - f) * M[a][j] + f * M[b][j] for j in M[a]}
        if keep_tilt is not None:
            for j in q:
                if j.startswith("tilt"):
                    q[j] = keep_tilt
        return q
    runs = [("roll->stand", [lerp("roll", "stand", i / steps, 0.0) for i in range(steps + 1)]),
            ("stand->fly legs", [lerp("stand", "fly", i / steps, 0.0) for i in range(steps + 1)])]
    for mode in ("roll", "stand", "fly"):
        qs = []
        for i in range(steps + 1):
            q = dict(M[mode])
            for j in q:
                if j.startswith("tilt"):
                    q[j] = 90.0 * i / steps
            qs.append(q)
        runs.append((f"tilt@{mode}", qs))
    return runs


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "wayfarer_out"
    os.makedirs(out, exist_ok=True)
    t0 = time.time()
    m = build()
    print("built", len(m.parts), "parts", round(time.time() - t0, 1), "s")
    fn = m.check_functions()
    for k, v in fn["checks"].items():
        print(" ", k, v)
    sw = m.sweep(runs=transitions(m))
    mo = m.check_motion(sw)
    print("motion", mo["pass"], [(c["pair"], c["volume_mm3"]) for c in mo["clashes"]][:12], mo["too_tight"][:5])
    rep = {"name": m.name, "function": fn, "motion": {k: mo[k] for k in ("pass", "poses", "clashes", "too_tight", "closest")},
           "mobility": m.check_mobility(), "fits": m.check_fits(), "walls": m.check_walls(), "purchasable": m.check_purchasable()}
    json.dump(rep, open(os.path.join(out, "wayfarer_report.json"), "w"), indent=1, default=float)
    m.export_step(os.path.join(out, "wayfarer_roll.step"), m._modes["roll"])
    m.export_step(os.path.join(out, "wayfarer_fly.step"), m._modes["fly"])
    print("done", round(time.time() - t0, 1), "s")
