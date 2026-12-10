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

from phlasma.cad import laminate, surface as S
from phlasma.cad.mech import Mech, T

C = (Align.CENTER, Align.CENTER, Align.CENTER)
DENS = {"aluminium": 2700.0, "steel": 7850.0, "printed": 1250.0, "composite": 1600.0, "rubber": 1100.0}
G = 9.81
HIP_X, HIP_Y, THIGH, SHANK, KNEE_OUT, BAR_Y, POD_OUT = 200.0, 175.0, 180.0, 180.0, 50.0, 55.0, 215.0
PIVOT = 35.0                                            # the pod turns about pins this far from the ring centre, on the inlet side
R_IN, R_TIRE_IN, R_TIRE = 105.0, 124.0, 152.0
LANDING_G, LEG_WALL = 3.0, 2.0                          # hard-landing load factor; wall of the printed aluminium leg links, mm
MOTOR_W = 5000.0                                        # rated electrical power of each fan motor
PARAMS = {"mtow": 14.0, "fan_kgf": 5.6, "batt_kg": 2.4, "batt_x": 0.0, "scale": 1.0}
PACK_KG_PER_L = 2.3                                     # what a built Li-ion pack weighs per litre of bay (cells near 2.9, less packing and case)
BAY = (190.0, 150.0, 62.0)                              # battery bay at scale 1, mm


def rescale(m, k):
    """the whole machine at k times its size: every solid, mesh, paint mask, joint position and allowed overlap. Lengths go
    with k, so disc area, skin area and (at the same disc loading and wall) thrust and structure mass go with k squared."""
    if abs(k - 1.0) < 1e-9:
        return m
    wrap = lambda f: (lambda V, N: f(V / k, N))
    for pt in m.parts.values():
        pt.mesh.apply_scale(k)
        pt._man = None
        pt.lo, pt.hi = pt.mesh.bounds[0].copy(), pt.mesh.bounds[1].copy()
        if pt.shape is not None:
            pt.shape = pt.shape.scale(k)
        if pt.meta.get("subs"):
            subs = []
            for sub in pt.meta["subs"]:
                mesh = sub[0].copy()
                mesh.apply_scale(k)
                paint = None if sub[2] is None else [([wrap(f) for f in phis], look) for phis, look in sub[2]]
                subs.append((mesh, sub[1], paint))
            pt.meta["subs"] = subs
    for j in m.joints.values():
        j.origin = np.array(j.origin, float)
        j.origin[:3, 3] *= k
    for a in m.allowed.values():
        a["max_mm3"] *= k ** 3
    return m


def motor_w(p):
    """rated electrical power of each fan motor: at a fixed disc loading it goes with the disc area"""
    return MOTOR_W * p.get("scale", 1.0) ** 2
SKIN = 1.6e-6 * 1.4
# the body shell: a single skin of three 200 g/m^2 carbon plies, with 15 % added for frames, inserts and joints
LAYUP = laminate.layup(plies_per_face=3, fabric_gsm=200.0, core_mm=0.0, faces=1, structure=0.15)
SKIN_AREA = {}


def bom(mpn, vendor, price, **kw):
    return {"mpn": mpn, "vendor": vendor, "price_usd": price, "verified": False, **kw}


def zsec(z, a, b, n=3.2, y0=0.0, pts=20):
    """rounded-rectangle section in the plane Z = z (half sizes a along X, b along Y)"""
    P = []
    for i in range(pts):
        t = 2 * math.pi * i / pts
        c, s = math.cos(t), math.sin(t)
        P.append(Vector(a * math.copysign(abs(c) ** (2 / n), c), y0 + b * math.copysign(abs(s) ** (2 / n), s), z))
    return Wire([Edge.make_spline(P, periodic=True)])


def limb(length, a0, b0, a1, b1):
    """sculpted link hanging from z=0 to z=-length: boxy with soft corners, waisted in the middle"""
    return Solid.make_loft([zsec(0, a0, b0), zsec(-length * 0.5, (a0 + a1) / 2 * 0.86, (b0 + b1) / 2 * 0.94), zsec(-length, a1, b1)], ruled=False)


def ycyl(r, h, x=0.0, y=0.0, z=0.0):
    return Pos(x, y, z) * (Rot(90, 0, 0) * Cylinder(r, h, align=C))


def tire_ring(sy):
    """wheel: a revolved rubber ring around the duct, axis along Y, rounded shoulders, tread grooves"""
    r0, r1 = R_TIRE_IN, R_TIRE
    ring = Solid.revolve(Face(Wire([Edge.make_line(Vector(r0, 0, -24), Vector(r0, 0, 24)),
                                    Edge.make_spline([Vector(r0, 0, 24), Vector(r0 + 9, 0, 25.5), Vector(r1 - 7, 0, 23), Vector(r1 - 1.2, 0, 15), Vector(r1, 0, 0),
                                                      Vector(r1 - 1.2, 0, -15), Vector(r1 - 7, 0, -23), Vector(r0 + 9, 0, -25.5), Vector(r0, 0, -24)])])), 360, Axis.Z)
    for k in range(-2, 3):                                   # tread: shallow rings
        ring = ring - Pos(0, 0, k * 7.5) * (Solid.revolve(Face(Wire.make_polygon([Vector(R_TIRE - 3.2, 0, -1.3), Vector(R_TIRE + 1, 0, -1.3),
                                                                                Vector(R_TIRE + 1, 0, 1.3), Vector(R_TIRE - 3.2, 0, 1.3)], close=True)), 360, Axis.Z))
    return Rot(-90 * sy, 0, 0) * ring


def build(p=None):
    from phlasma.cad.finish import add, band, BODY, UNDER, GLASS, SIGNAL, LINE, ALU, ANOD, STRUT, TYRE, BLADE
    p = {**PARAMS, **(p or {})}
    m = Mech("wayfarer-roll-stand-fly")
    sc = p.get("scale", 1.0)                               # everything below is drawn at scale 1 and resized at the end
    k2 = sc * sc
    # ---- body: a flat chined hull, a dorsal cover, shoulder fairings out to the four hips, a visor band and a sensor eye
    st = [(300, 4, 4, 4, 0), (268, 62, 28, 24, -2), (140, 126, 50, 42, -4), (-140, 132, 52, 42, -4), (-268, 66, 30, 24, -2), (-300, 4, 4, 4, 0)]
    fn = lambda s=0.0: S.hull(st, s, chine=0.7)
    hull = fn()
    for x in (150.0, -150.0):                                             # panel breaks cut into the skin
        hull = hull - S.groove(fn, x, width=1.4, depth=0.7)
    hull = hull - Pos(284, 0, 4) * Sphere(27)
    cover = S.pod([(196, 4, 4, 0, 44), (150, 62, 16, 0, 46), (0, 78, 20, 0, 50), (-150, 62, 16, 0, 46), (-196, 4, 4, 0, 44)], n=2.8)
    cover = S.plan_groove(cover, [((0.0, -70.0), (0.0, 70.0))], sides=(1,))  # the cover's split line, cut in
    cover, screws = S.fasteners(cover, [(x, sy * (30 if abs(x) > 160 else 56 if abs(x) > 100 else 62)) for x in (165, 120, 40, -40, -120, -165) for sy in (1, -1)], d=5.0)
    shoulders = [S.pod([(sx * 200 + 78, 3, 3, sy * 112, 0), (sx * 200 + 40, 30, 23, sy * 118, 0), (sx * 200, 33, 30, sy * 119, 0), (sx * 200 - 40, 30, 23, sy * 118, 0),
                        (sx * 200 - 78, 3, 3, sy * 112, 0)]) for sx in (1, -1) for sy in (1, -1)]
    upper = lambda V, N: -4.0 - V[:, 2] + 0.0 * V[:, 0]
    visor = [lambda V, N: 214.0 - V[:, 0], upper, lambda V, N: V[:, 2] - 30.0, lambda V, N: np.abs(V[:, 1]) - 52.0]     # clear of the shoulder fairings
    body_paint = [([upper], BODY), (visor, GLASS), (band(0, 150, 1.6) + [upper], LINE), (band(0, -150, 1.6) + [upper], LINE),
                  (band(0, -236, 16.0) + [upper], SIGNAL)]
    add(m, "body", [(hull, UNDER, body_paint), (cover, BODY, [(band(0, 0, 1.6), LINE), ([lambda V, N: np.abs(V[:, 0] + 60) - 52, lambda V, N: np.abs(V[:, 1]) - 40, lambda V, N: 55 - V[:, 2]], GLASS)])]
        + [(screws, ALU)] + [(sh, BODY) for sh in shoulders],
        material="composite", process="printed", bom={"mass_kg": laminate.skin_mass_kg(hull.area * k2, LAYUP)}, tol=0.04, ang=0.1)
    SKIN_AREA["body"] = hull.area * k2
    eye = Sphere(25.5)
    lens = Pos(14, 0, 0) * (Rot(0, 90, 0) * Cylinder(13, 26, align=C)) + Pos(14, 0, 0) * (Rot(0, 90, 0) * Cylinder(4.5, 28, align=C))
    add(m, "eye", [(eye, ANOD), (lens, GLASS)], material="steel", role="bought",
        bom=bom("Wide-angle depth camera + IMU module", "Intel RealSense / OAK-D class", 350.0, mass_kg=0.12))
    m.revolute("eye_pan", "body", "eye", origin=T(284, 0, 4), axis=(0, 0, 1), limits=(-60.0, 60.0))
    m.add("battery", shape=Pos(p["batt_x"], 0, -4) * Box(*BAY, align=C), material="steel", role="bought",
          bom=(bom(f"{p['pack']['series']}S{p['pack']['parallel']}P pack, {p['pack']['cells']} x {p['pack']['cell']}", "Molicel cells, pack built to order", p["pack"]["cells_usd"],
                   mass_kg=p["batt_kg"], note="price is the cells alone at a reseller's single-unit price; pack assembly is extra", source=p["pack"]["source"])
               if p.get("pack") else bom("Li-ion pack, 21700 cells", "Molicel P45B build class", 640.0, mass_kg=p["batt_kg"])))
    m.fixed("battery_mount", "body", "battery")
    m.add("avionics", shape=Pos(178, 0, 8) * Box(110, 90, 36, align=C), material="aluminium", role="bought",
          bom=bom("Flight and motion controller, ESCs, radio", "Cube Orange+ / ODrive class", 900.0,
                  mass_kg=round(0.275 + 0.275 * k2, 3)))            # half is computer and radio, half the speed controllers, which go with fan power
    m.fixed("avionics_mount", "body", "avionics")
    for a in ("battery", "avionics"):
        m.allow("body", a, why="internal mount", max_mm3=6e6, min_clear=0.0)
    m.allow("body", "eye", why="ball socket", max_mm3=4e4, min_clear=0.0)

    fu = S.fan_unit(R_IN, 130.0, hub_r=30.0, thick=0.105)
    race = Solid.revolve(Face(Wire.make_polygon([Vector(R_IN + 2.5, 0, -14), Vector(R_TIRE_IN - 0.4, 0, -14), Vector(R_TIRE_IN - 0.4, 0, 14),
                                                 Vector(R_IN + 2.5, 0, 14)], close=True)), 360, Axis.Z)
    rot = S.rotor(r=R_IN - 4.0)
    zlip, zexit = fu["zin"], fu["zout"]
    legs = {}
    cap = lambda r, y: ycyl(r, 3.0, 0, y, 0)
    for fb, sx in (("F", 1), ("R", -1)):
        for lr, sy in (("L", 1), ("R", -1)):
            k = fb + lr
            # thigh: sculpted link between two actuator housings (hip and knee), the knee housing carries the offset pin
            link = limb(THIGH, 28, 18, 23, 14.5)
            hip = ycyl(27, 44, 0, 0, 0)
            knee = ycyl(25, 44, 0, sy * KNEE_OUT / 2, -THIGH) + Pos(0, sy * KNEE_OUT / 2, -THIGH) * (Rot(90, 0, 0) * Cylinder(14, KNEE_OUT, align=C))
            add(m, f"thigh{k}", [(link, BODY), (hip, ANOD), (knee, ANOD), (cap(21, sy * 21.0), ALU)], material="aluminium", process="printed", bom={"mass_kg": round(0.12 * k2 + 0.20 * sc ** 3, 3)})   # link shell, plus the knee drive, whose mass goes with its volume
            m.revolute(f"hip{k}", "body", f"thigh{k}", origin=T(sx * HIP_X, sy * HIP_Y, 0), axis=(0, 1, 0), limits=(-100.0, 100.0))
            slink = limb(SHANK, 23, 14, 19, 12)
            shub = ycyl(24, 38, 0, 0, 0)
            sbar = Pos(0, sy * BAR_Y / 2, -SHANK) * (Rot(90, 0, 0) * Cylinder(12, BAR_Y, align=C))
            add(m, f"shank{k}", [(slink, BODY, [(band(2, -SHANK * 0.5, 14.0), SIGNAL)]), (shub, ANOD), (sbar, ANOD), (cap(18, sy * 18.0), ALU)],
                material="aluminium", process="printed", bom={"mass_kg": round(0.26 * k2, 3)})
            m.revolute(f"knee{k}", f"thigh{k}", f"shank{k}", origin=T(0, sy * KNEE_OUT, -THIGH), axis=(0, 1, 0), limits=(-155.0, 155.0))
            # yoke: torque tube, two prongs reaching round the wheel, pins into the duct wall; its wrist keeps the pod level
            L = POD_OUT + PIVOT - BAR_Y
            # (each cylinder is turned about its own axis so its seam stays clear of the joints: a seam on an intersection breaks STEP re-read)
            tube = Rot(0, 90, 0) * (Rot(0, 0, 37) * Cylinder(12, 2 * (R_TIRE + 14) + 20, align=C))
            prongs, pins = [], []
            for sxp in (-1, 1):
                prongs.append(Pos(sxp * (R_TIRE + 14), sy * L / 2, 0) * (Rot(90, 0, 0) * (Rot(0, 0, 37) * Cylinder(10, L + 22, align=C))))
                pins.append(Pos(sxp * (R_TIRE + 14 - 25), sy * L, 0) * (Rot(0, 90, 0) * (Rot(0, 0, 87) * Cylinder(8, 50, align=C))))
            add(m, f"yoke{k}", [(tube, ANOD), (prongs, ANOD), (pins, ALU), (Rot(90, 0, 0) * (Rot(0, 0, 57) * Cylinder(20, 30, align=C)), STRUT)], material="aluminium", process="printed", bom={"mass_kg": round(0.22 * k2, 3)})
            m.revolute(f"wrist{k}", f"shank{k}", f"yoke{k}", origin=T(0, sy * BAR_Y, -SHANK), axis=(0, 1, 0), limits=(-165.0, 165.0))
            place = lambda sh: Rot(-90 * sy, 0, 0) * (Pos(0, 0, -PIVOT) * sh)
            # paint masks are written in the duct's own frame (Z = fan axis) and mapped into the pod's frame
            Rm = np.array([[1, 0, 0], [0, 0, -sy], [0, sy, 0]], float)             # pod frame -> duct frame (inverse of the placement turn)
            dz = lambda V, Rm=Rm: (V @ Rm.T)[:, 2] + PIVOT
            radial = lambda V, N, Rm=Rm: np.einsum("ij,ij->i", (V @ Rm.T)[:, :2], (N @ Rm.T)[:, :2]) / np.maximum(np.linalg.norm((V @ Rm.T)[:, :2], axis=1), 1e-6)
            pod_paint = [([lambda V, N, f=radial, g=dz: f(V, N) + 0.35, lambda V, N, g=dz: g(V) - (zlip - 26)], UNDER), ([lambda V, N, g=dz: (zlip - 8.0) - g(V)], ALU),
                         ([lambda V, N, g=dz: g(V) - (zexit + 20.0)], ("anod", (0.16, 0.15, 0.14)))]
            add(m, f"pod{k}", [(place(fu["shroud"]), BODY, pod_paint), (place(fu["pod"]), ANOD), ([place(v) for v in fu["vanes"]], ANOD), (place(race), ALU)],
                material="aluminium", process="printed", bom={"mass_kg": round(0.55 * k2, 3)}, tol=0.04, ang=0.09)
            m.revolute(f"tilt{k}", f"yoke{k}", f"pod{k}", origin=T(0, sy * L, 0), axis=(sy, 0, 0), limits=(0.0, 90.0))
            m.add(f"motor{k}", shape=Pos(0, -PIVOT * sy, 0) * (Rot(-90 * sy, 0, 0) * (Pos(0, 0, -14) * Cylinder(26, 44, align=C))), material="steel", role="bought",
                  bom=bom(f"Outrunner for {2 * R_IN * sc:.0f} mm EDF, 12S, {motor_w(p) / 1000:.1f} kW", "Schuebeler HST class, fan and motor sold as one unit", 1559.0, mass_kg=round(0.6 * k2, 3), note="price of a production carbon ducted fan sold with its motor in this power class (Schuebeler DS-98-DIA HST with DSM6036-600, 4.7 to 7 kW), reseller price read 8 Dec 2026; this fan is a different diameter and is not a catalogue unit", source="https://www.turbines-rc.com/en/schubeler/1281-schubeler-ds-98-hst-128mm-carbon-edf-ducted-fan-dsm-6036-600kv-motor.html"))
            m.fixed(f"motor{k}_mount", f"pod{k}", f"motor{k}")
            turn = lambda sh: Rot(-90 * sy, 0, 0) * sh
            add(m, f"fan{k}", [(turn(rot["spinner"]), ALU), ([turn(b_) for b_ in rot["blades"]], BLADE)], material="composite", role="bought",
                bom=bom(f"{2 * (R_IN - 4) * sc:.0f} mm 9-blade EDF rotor", "Schuebeler HST class", 0.0, mass_kg=round(0.17 * k2, 3), note="priced with its motor"), tol=0.08, ang=0.2)
            m.revolute(f"spin{k}", f"pod{k}", f"fan{k}", origin=T(0, -PIVOT * sy, 0), axis=(0, 1, 0))
            add(m, f"tire{k}", [(tire_ring(sy), TYRE)], material="rubber", process="printed", bom={"mass_kg": round(0.38 * sc ** 3, 3)}, tol=0.05, ang=0.1)   # solid rubber: its mass goes with volume
            m.revolute(f"roll{k}", f"pod{k}", f"tire{k}", origin=T(0, -PIVOT * sy, 0), axis=(0, 1, 0))
            for a, b, why, vol in ((f"body", f"thigh{k}", "hip actuator seats in the shoulder fairing", 1e5), (f"thigh{k}", f"shank{k}", "knee knuckle", 1.2e5),
                                   (f"yoke{k}", f"pod{k}", "pins in the duct wall", 6e4), (f"shank{k}", f"yoke{k}", "wrist hub", 1.2e5), (f"pod{k}", f"motor{k}", "motor in the hub", 3e5),
                                   (f"fan{k}", f"motor{k}", "rotor on the shaft", 3e5), (f"pod{k}", f"tire{k}", "tire rides on the bearing race", 8e4),
                                   (f"fan{k}", f"pod{k}", "rotor in the duct", 0.0)):
                m.allow(a, b, why=why, max_mm3=vol, min_clear=0.0)
            legs[k] = (sx, sy)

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
    rescale(m, sc)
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

    def heavy(mm):
        tot, _ = mass_cg(mm)
        area = sum(SKIN_AREA.values()) * 1e-6
        extra = area * (LAYUP["heavy"] - LAYUP["nominal"])
        return tot + extra <= p["mtow"], {"total_kg_heavy_layup": round(tot + extra, 2), "limit_kg": p["mtow"], "skin_area_m2": round(area, 3),
                                          "skin_kg_m2": {k: LAYUP[k] for k in ("light", "nominal", "heavy")}, "breakdown_g_m2": LAYUP["breakdown_g_m2"],
                                          "layup": LAYUP["layup"]}
    m.expect("mass_holds_with_heavy_layup", heavy)

    def fly(mm):
        q = MODES["fly"]
        tot, cg = mass_cg(mm, q)
        W = mm.pose(q)
        cen = np.mean([W[f"pod{k}"][:3, 3] for k in legs], axis=0)
        up = [float((W[f"pod{k}"][:3, :3] @ np.array([0, sy, 0]))[2]) for k, (sx, sy) in legs.items()]
        tw = 4 * p["fan_kgf"] / tot
        arm = float(np.linalg.norm(cg[:2] - cen[:2]))
        ok = tw >= 1.6 and arm <= 25.0 * sc and min(up) > 0.99
        return ok, {"thrust_to_weight": round(tw, 2), "need": 1.6, "cg_offset_from_thrust_centroid_mm": round(arm, 1), "limit_mm": round(25.0 * sc, 1),
                    "fan_axes_up_min_cos": round(min(up), 3)}
    m.expect("fly_hover_balance", fly)

    def fans(mm):
        from phlasma.cad import propulsion
        tot, _ = mass_cg(mm, MODES["fly"])
        return propulsion.fan_check(p["fan_kgf"], motor_w(p), (R_IN - 4.0) * sc, 30.0 * sc, (R_IN + 5.0) * sc, tot, 4, p["batt_kg"])
    m.expect("fans_deliver_hover_thrust", fans)

    def landing(mm):
        from phlasma.cad import structures
        tot, _ = mass_cg(mm)
        f = tot * 9.80665 * LANDING_G / 2.0                 # a hard landing taken on two wheels
        # worst case for bending: the leg stretched out level, so the wheel load acts at the full leg length from the hip
        out = {"thigh": structures.cantilever_tube(f, (THIGH + SHANK) * sc, 28.0 * sc, 18.0 * sc, LEG_WALL, load_factor=1.0),
               "shank": structures.cantilever_tube(f, SHANK * sc, 23.0 * sc, 14.0 * sc, LEG_WALL, load_factor=1.0)}
        worst = min(out.values(), key=lambda r: r["margin"])
        return worst["margin"] >= 1.0, {"margin": worst["margin"], "landing_g": LANDING_G, "wheel_force_n": round(f, 1), **out}
    m.expect("legs_carry_hard_landing", landing)

    def fea_legs(mm):
        # finite-element runs of the two leg links (phlasma/cad/fea.py), tapered as the links are built, loaded as the hand calculation loads them:
        # the wheel force at the end of the stretched-out leg, so the thigh also takes the shank's moment at its knee end
        from phlasma.cad import fea
        tot, _ = mass_cg(mm)
        f = tot * 9.80665 * LANDING_G / 2.0
        out = {"thigh": fea.tube_cantilever(f, THIGH * sc, 28.0 * sc, 18.0 * sc, LEG_WALL, a1=23.0 * sc, b1=14.5 * sc, moment_nmm=f * SHANK * sc),
               "shank": fea.tube_cantilever(f, SHANK * sc, 23.0 * sc, 14.0 * sc, LEG_WALL, a1=19.0 * sc, b1=12.0 * sc)}
        worst = min(out.values(), key=lambda r: r["margin"])
        return worst["margin"] >= 1.0 and all(r["converged"] for r in out.values()), {"margin": worst["margin"], "landing_g": LANDING_G, "wheel_force_n": round(f, 1), **out}
    m.expect("fea_legs_hard_landing", fea_legs)

    def endurance(mm):
        r = fans(mm)[1]
        need = p.get("hover_min", 6.0)
        return r["conservative"]["hover_minutes"] >= need, {"hover_minutes": r["conservative"]["hover_minutes"], "nominal_minutes": r["nominal"]["hover_minutes"],
                                                             "need_minutes": need, "pack_kg": p["batt_kg"], "assumed": r["assumed"]}
    m.expect("hover_endurance", endurance)

    def pack_fits(mm):
        litres = BAY[0] * BAY[1] * BAY[2] * sc ** 3 * 1e-6
        room = litres * PACK_KG_PER_L
        return p["batt_kg"] <= room, {"pack_kg": p["batt_kg"], "bay_litres": round(litres, 2), "bay_holds_kg": round(room, 2), "assumed_pack_kg_per_litre": PACK_KG_PER_L}
    m.expect("pack_fits_its_bay", pack_fits)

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
            # the drive is resized with the machine: a motor's torque goes with its rotor volume, so with the scale cubed
            r = drive_judge({"name": f"knee ({mode})", "holding_nm": 9.0 * sc ** 3, "rated_a": 15.0, "run_a": 15.0, "peak_nm": 24.0 * sc ** 3, "hold_s": 30.0,
                             "need_nm": worst})
            out[mode] = r
            ok &= r["pass_"]
        return ok, {"modes": {k: {"need_nm": v["peak_torque_nm"], "p_pass": v["p_pass"], "margin_p1": v["margin_p1"]} for k, v in out.items()},
                    "actuator": f"{9.0 * sc ** 3:.1f} N m rated / {24.0 * sc ** 3:.1f} N m peak quasi-direct drive (assumed class, unverified; torque scaled with drive volume)"}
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


def read_sentence(text):
    """one sentence -> numbers. Only what it says; the rest are stated defaults."""
    import re
    r = {"mtow_kg": PARAMS["mtow"], "modes": ["roll", "stand", "fly"]}
    mm = re.search(r"under\s+(\d+(?:\.\d+)?)\s*kg", text.lower())
    if mm:
        r["mtow_kg"] = float(mm.group(1))
    r["hover_min"] = 6.0                                  # stated default: long enough to fly over an obstacle and land with a reserve
    mm = re.search(r"(\d+(?:\.\d+)?)\s*min", text.lower())
    if mm:
        r["hover_min"] = float(mm.group(1))
    return r


def from_sentence(sentence, log=print):
    """the push-button entry (phlasma cad vehicle): sentence -> requirements -> the assembly."""
    req = read_sentence(sentence)
    from phlasma.cad import propulsion
    # goal-backwards: the machine is sized so its fans, at the 14 kg machine's disc loading, lift the mass limit
    k = round(min(1.3, max(0.7, math.sqrt(req["mtow_kg"] / PARAMS["mtow"]))), 3)
    for _try in range(5):
        p = {**PARAMS, "mtow": req["mtow_kg"], "hover_min": req["hover_min"], "scale": k, "fan_kgf": round(PARAMS["fan_kgf"] * k * k, 2),
             "batt_kg": round(PARAMS["batt_kg"] * k * k, 2)}
        m = build(p)
        tot = m.check_functions()["checks"]["under_mtow"]["total_kg"]
        # the pack is sized from the hover time, then the design is rebuilt around it
        kg = propulsion.battery_for_hover(req["hover_min"], tot - p["batt_kg"], 4, (R_IN - 4.0) * k, 30.0 * k)
        log("scale", k, "pack for", req["hover_min"], "min hover:", kg, "kg (was", p["batt_kg"], ")")
        for _pk in range(3):                     # the pack is whole cells; a heavier pack needs a little more, so check once more
            if kg is None:
                break
            pk = propulsion.pack_from_cells(kg * 200.0)
            if p.get("pack") and pk["cells"] <= p["pack"]["cells"]:
                break
            p["pack"], p["batt_kg"] = pk, pk["mass_kg"]
            log("pack:", pk["cells"], "cells,", pk["series"], "in a string,", pk["mass_kg"], "kg")
            m = build(p)
            tot = m.check_functions()["checks"]["under_mtow"]["total_kg"]
            kg = propulsion.battery_for_hover(req["hover_min"], tot - p["batt_kg"], 4, (R_IN - 4.0) * k, 30.0 * k)
        f = m.check_functions()["checks"]
        # "under N kg" is a ceiling, not a target. Drives and tyres grow with the scale cubed while thrust grows with it
        # squared, so a large machine can come out too heavy for its own fans: then a smaller one is tried
        if k <= 0.7 or all(f[c]["pass"] for c in ("under_mtow", "mass_holds_with_heavy_layup", "fly_hover_balance")):
            break
        k = round(max(0.7, k * 0.97), 3)
        log("too heavy for its fans at that size, trying scale", k)
    return m, req, p


def run_checks(m, out, n=36, log=print):
    """the judge for a machine that changes mode in a set order: function, the staged motion sweep, and the standing checks."""
    t0 = time.time()
    fn = m.check_functions()
    mo = m.check_motion(m.sweep(runs=transitions(m)))
    checks = {"constraints": m.check_constraints(), "mobility": m.check_mobility(), "motion": {k: mo[k] for k in ("pass", "poses", "clashes", "too_tight", "closest")},
              "function": fn, "fits": m.check_fits(), "walls": m.check_walls(), "purchasable": m.check_purchasable()}
    failed = [k for k, v in checks.items() if not v["pass"]]
    rep = {"name": m.name, "parts": len(m.parts), "joints": len(m.joints), "checks": checks, "ready": not failed, "failed": failed, "seconds": round(time.time() - t0, 1)}
    json.dump(rep, open(os.path.join(out, "mech_report.json"), "w"), indent=1, default=float)
    return rep


# where each question points on the picture: start of the requirement text -> part name
CALLOUTS = {"Flies: hover thrust": "fanFR", "Rolls: stable": "tireFL", "Knee drives hold the weight while rolling": "thighFR",
            "Knee drives hold the weight while standing": "thighRL", "The pack fits": "battery", "Leg links": "shankFL", "At rated motor power": "motorRR",
            "The fan power model": "fanRL", "Holds a hover": "avionics"}


def callout_scene(p):
    """the built robot standing tall, and how to look at it for the evidence page"""
    m = build(p)
    q = {**m._modes["stand"], **{f"spin{leg}": 13.0 * (i + 1) for i, leg in enumerate(("FL", "FR", "RL", "RR"))}}
    return m, m.pose(q), {"azimuth": 35.0, "elevation": 12.0, "inside": ("motor*", "battery", "avionics")}


# each requirement as an everyday question, how the judge works it out, and what that leans on: start of the requirement text -> (question, method, assumes)
HOW = {
    'All-up mass': ('Is it light enough?', "Every part's mass in the 3D model added up: skins counted ply by ply from their area, bought parts at the mass of their class", 'skins at 55 % fibre by weight; an allowance for ribs, spars and joints; bought-part masses are class figures, not weighed'),
    'Flies: hover thrust': ('Can it lift itself?', "The four fans' design thrust divided by the total weight", "each fan's thrust is checked against its motor separately"),
    'Flies: the centre': ('Does it hover level?', 'Distance between the centre of mass and the middle of the four fans', 'part masses as in the mass sum'),
    'Rolls: stable': ('Is it stable on its wheels?', 'Angle from the centre of mass to the nearest edge of the wheel rectangle', 'rigid legs on level ground'),
    'Rolls: the body': ('Does the body clear the ground when rolling?', 'Lowest point of the body in the 3D model in the rolling pose', ''),
    'Stands: stable': ('Is it stable standing tall?', 'Angle from the centre of mass to the nearest edge of the footprint', 'rigid legs on level ground'),
    'Knee drives hold the weight while rolling': ('Can the knees hold it up while rolling?', "Knee torque from the weight in that pose against the drive's holding torque, 4000 random trials; the worst 1 in 100 is shown", 'the drive is an assumed class; friction and tolerance are assumed, not measured'),
    'Knee drives hold the weight while standing': ('Can the knees hold it up while standing?', "Knee torque from the weight in that pose against the drive's holding torque, 4000 random trials; the worst 1 in 100 is shown", 'the drive is an assumed class; friction and tolerance are assumed, not measured'),
    'Changes between': ('Can it change between rolling, standing and flying without parts colliding?', 'Collision test of every pair of solids at every step of each change', 'rigid parts'),
    'Still under the mass': ('Is it still light enough if the build comes out heavy?', 'The mass sum repeated with every skin at 48 % fibre instead of 55 %', 'same allowances as the mass sum'),
    'The pack fits': ('Will the battery fit?', 'The pack is laid out from whole cells (a real cell, strings of 10, 12 or 14, whole strings in parallel); its mass is checked against the bay volume in the model times the weight per litre of a built pack', '2.3 kg per litre; 12 % of pack mass for holders, bus bars, wiring and case'),
    'Leg links': ('Does it survive a hard landing?', 'Beam-theory hand calculation on the section drawn in the model', 'data-sheet strength for the material; no finite-element run'),
    'At rated motor power': ('Are the motors strong enough for the fans?', "Ducted-fan momentum theory at the motor's rated power", 'fan efficiency (figure of merit) 0.60, straight duct, motor and controller 85 %; rated power is a class figure'),
    'Holds a hover': ('Is there enough battery to hover?', "Hover power from fan momentum theory against the pack's usable energy", '200 Wh per kg pack, 80 % usable'),
    'The fan power model': ('Is the fan maths cautious next to real fans?', "The model's power for each published thrust point, divided by the power the data sheet gives; the lowest of the three is shown", 'data sheet numbers as copied by a reseller; those fans push far more air per unit area than this one'),
}
STILL_OPEN = {
    'Cruise drag': 'Is the drag estimate right?',
    'Structure matches': 'Has the structure been analysed in detail or load tested?',
    'Fan static thrust': 'Has this exact fan been measured?',
    'Skin and structure mass': 'Has a built one been weighed?',
    'Every bought part': 'Has every bought part been confirmed at its seller?',
    'Knee actuator': 'Has the knee drive been measured on a bench?',
}


def evidence_requirements(req, p, rep):
    f, mo = rep["checks"]["function"]["checks"], rep["checks"]["motion"]
    src = "design/mech_report.json (mechanism judge, this run)"

    def imp(text, source, value, limit, op, unit):
        q, how, assumes = next((v for k, v in HOW.items() if text.startswith(k)), ("", "", ""))
        return {"text": text, "source": source, **({"plain": q} if q else {}),
                "verify": {"kind": "imported", "value": float(value), "limit": float(limit), "op": op, "unit": unit, "from": src, "this_run": True,
                           **({"method": how} if how else {}), **({"assumes": assumes} if assumes else {})}}

    def none(text, why):
        q = next((v for k, v in STILL_OPEN.items() if text.startswith(k)), "")
        return {"text": text, "source": "PHLASMA evidence rule", **({"plain": q} if q else {}), "verify": {"kind": "none", "why": why}}
    hb, kd = f["fly_hover_balance"], f["knee_drives_hold_weight"]
    rows = [
        imp(f"All-up mass stays under {req['mtow_kg']:g} kg", "sentence", f["under_mtow"]["total_kg"], f["under_mtow"]["limit_kg"], "<=", "kg"),
        imp("Flies: hover thrust is at least 1.6 times the weight", "sentence (flies)", hb["thrust_to_weight"], hb["need"], ">=", "T/W"),
        imp("Flies: the centre of mass sits on the thrust centroid", "sentence (flies)", hb["cg_offset_from_thrust_centroid_mm"], hb["limit_mm"], "<=", "mm"),
        imp("Rolls: stable on four wheels", "sentence (rolls)", f["rolls_stable"]["tip_over_deg"], f["rolls_stable"]["need_deg"], ">=", "deg"),
        imp("Rolls: the body clears the ground", "sentence (rolls)", f["rolls_stable"]["body_clearance_mm"], f["rolls_stable"]["need_mm"], ">=", "mm"),
        imp("Stands: stable when standing tall", "sentence (stands)", f["stands_stable"]["tip_over_deg"], f["stands_stable"]["need_deg"], ">=", "deg"),
        imp("Knee drives hold the weight while rolling (1st-percentile torque margin)", "PHLASMA drive rule", kd["modes"]["roll"]["margin_p1"], 1.0, ">=", "x need"),
        imp("Knee drives hold the weight while standing (1st-percentile torque margin)", "PHLASMA drive rule", kd["modes"]["stand"]["margin_p1"], 1.0, ">=", "x need"),
        imp(f"Changes between roll, stand and fly without any part passing through another ({mo['poses']} poses)", "sentence", len(mo["clashes"]), 0.0, "<=", "clashes"),
        imp("Still under the mass limit if the shell comes out resin-heavy (fibre at 48 % of laminate weight instead of 55 %)", "PHLASMA mass rule",
            f["mass_holds_with_heavy_layup"]["total_kg_heavy_layup"], f["mass_holds_with_heavy_layup"]["limit_kg"], "<=", "kg"),
        imp("The pack fits its bay at the weight of a built Li-ion pack per litre", "PHLASMA packaging rule", f["pack_fits_its_bay"]["pack_kg"], f["pack_fits_its_bay"]["bay_holds_kg"], "<=", "kg"),
        imp("Leg links carry a 3 g landing on two wheels with a 1.5 ultimate factor (beam theory, printed aluminium, leg stretched out level)", "PHLASMA structure rule",
            f["legs_carry_hard_landing"]["margin"], 1.0, ">=", "x allowable"),
        imp("Leg links hold a 3 g landing at ultimate load in a finite-element run (3D solid, tapered links, printed aluminium, von Mises against yield)", "PHLASMA structure rule",
            f["fea_legs_hard_landing"]["margin"], 1.0, ">=", "x allowable"),
        none("Structure matches a drop test", "leg links are finite-element runs of idealised tapered tubes with a data-sheet allowable; knee and hip housings, pins, the body shell and its frames are not modelled and nothing has been dropped"),
        none("Knee actuator torque matches a bench measurement", "the actuator is an assumed class (" + str(kd.get("actuator")) + "); no bench hold test is linked"),
        imp("At rated motor power each fan makes the thrust the hover counts on (momentum theory, conservative figure of merit 0.60)", "PHLASMA propulsion rule",
            f["fans_deliver_hover_thrust"]["conservative"]["thrust_kgf"], f["fans_deliver_hover_thrust"]["need_kgf"], ">=", "kgf"),
        imp(f"Holds a hover for at least {req['hover_min']:g} minutes on its pack (conservative fan efficiency, 80 % of the pack used)", "sentence, or the stated default of 6 minutes when it names no time",
            f["hover_endurance"]["hover_minutes"], f["hover_endurance"]["need_minutes"], ">=", "min"),
        imp("The fan power model asks for more power than three production ducted fans publish for the same thrust (vendor static data, 128 to 195 mm)", "PHLASMA propulsion rule",
            f["fans_deliver_hover_thrust"]["published"]["conservative_power_over_published_min"], 1.0, ">=", "x published power"),
        none("Fan static thrust is measured on this fan", "the power model is bounded by published data for three production fans, but they run at "
             f"{f['fans_deliver_hover_thrust']['published']['disc_loading_n_m2_range'][0] / f['fans_deliver_hover_thrust']['disc_loading_n_m2']:.1f} to "
             f"{f['fans_deliver_hover_thrust']['published']['disc_loading_n_m2_range'][1] / f['fans_deliver_hover_thrust']['disc_loading_n_m2']:.1f} times this fan's disc loading; "
             "this fan is not a catalogue unit and has no vendor curve or bench run"),
        none("Every bought part is confirmed at its vendor", "part numbers are candidates; a person has not checked size, price and stock"),
    ]
    for i, r in enumerate(rows):
        r["id"] = f"R{i + 1}"
    return rows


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
