"""TERN: an original quad tilt-duct VTOL survey aircraft, designed from one sentence by PHLASMA's vehicle pipeline.

  requirements -> sizing (goal-backwards) -> surfaced B-rep (phlasma.cad.surface) -> mechanism + physics judge -> auto-trim -> STEP

Body axes: X nose, Y starboard, Z up. mm, deg, kg. Four ducted fans on tilting pods (0 deg = lift, 90 deg = cruise), a lofted
fuselage with a chin sensor ball, a cambered and twisted wing, a V-tail with hinged ruddervators, three retractable legs.
Bought parts carry BOM lines marked unverified until a person checks the maker's drawing.

  python3 examples/mech/tern.py "<sentence>" [out_dir]      (PYTHONPATH=. from the repo root)
"""
import json
import math
import os
import re
import sys
import time

import numpy as np
from build123d import Box, Cylinder, Align, Part, Pos, Rot, Sphere, Solid

from phlasma.cad import surface as S
from phlasma.cad.mech import Mech, T

C = (Align.CENTER, Align.CENTER, Align.CENTER)
DENS = {"aluminium": 2700.0, "steel": 7850.0, "printed": 1250.0, "composite": 1600.0, "rubber": 1100.0}
SKIN = 1.6e-6 * 1.4                # kg per mm^3 of skin: 1.6 g/cc carbon laminate, +40 % for ribs, spars and bonding
G = 9.81


def bom(mpn, vendor, price, **kw):
    return {"mpn": mpn, "vendor": vendor, "price_usd": price, "verified": False, **kw}


# ------------------------------------------------------------------------------------------------ requirements and sizing
def read_sentence(text):
    """one sentence -> numbers. Only what it says; everything else is a stated default, never a silent guess."""
    t = text.lower()
    r = {"payload_kg": 2.0, "mtow_kg": 20.0, "min_cruise_ms": 22.0, "case_m": 2.4, "legs_fold": True, "tilt": True}
    m = re.search(r"(\d+(?:\.\d+)?)\s*kg\s*(?:camera|sensor|payload|ball|gimbal)|carr\w*\s+(?:a\s+)?(\d+(?:\.\d+)?)\s*kg", t)
    if m:
        r["payload_kg"] = float(m.group(1) or m.group(2))
    m = re.search(r"under\s+(\d+(?:\.\d+)?)\s*kg|(\d+(?:\.\d+)?)\s*kg\s*(?:max|limit|mtow)", t)
    if m:
        r["mtow_kg"] = float(m.group(1) or m.group(2))
    m = re.search(r"(\d+(?:\.\d+)?)\s*m\s*(?:/s|s)\b", t)
    if m:
        r["min_cruise_ms"] = float(m.group(1))
    m = re.search(r"fits?\s+(?:in|a)\s+(?:a\s+)?(\d+(?:\.\d+)?)\s*m", t)
    if m:
        r["case_m"] = float(m.group(1))
    return r


def size(req):
    """goal-backwards: from the requirement to the numbers the geometry needs."""
    mtow = req["mtow_kg"]
    fan_kgf = round(mtow * 2.0 / 4 * 1.0, 2)             # hover at 2x thrust-to-weight on four fans
    wing_loading = 28.0                                  # kg/m^2: stall near 19 m/s at CL 1.25, under the 21 m/s transition speed
    area = mtow / wing_loading
    semi = req["case_m"] * 1000 / 2 - 2 * 121.5 - 20.0    # wing plus the tip pods must fit the case (pod outer radius 121.5)
    cr = 460.0
    wing_scale = round(max(1.0, area / (2 * (470 + 340) / 2 * (semi * 0.58 - 70) * 1e-6 + 2 * (340 + 170) / 2 * (semi * 0.42) * 1e-6)), 3)
    return {"fan_kgf": fan_kgf, "wing_area_m2": area, "semi": semi, "c_root": cr, "payload_kg": req["payload_kg"], "mtow": mtow,
            "batt_x": -10.0, "wing_dx": 0.0, "batt_kg": round(mtow * 0.2, 2), "skin_mm": 0.9, "wing_scale": wing_scale, "case_m": req["case_m"]}


# ------------------------------------------------------------------------------------------------ geometry
FUS = [(740, 5, 5, -8, 2.0), (690, 38, 30, -10, 2.1), (560, 90, 62, -6, 2.4), (330, 128, 88, 0, 2.7), (60, 138, 94, 6, 2.9),
       (-220, 118, 82, 10, 2.8), (-480, 72, 54, 14, 2.4), (-680, 30, 26, 20, 2.1), (-760, 6, 6, 24, 2.0)]


def fus_fn(shrink=0.0):
    return S.body(FUS, shrink)


def wing_secs(p):
    s = p["semi"]
    k = p["wing_scale"]
    return [dict(y=70, x_le=150, chord=470 * k, z=-14, thick=0.150, camber=0.035, twist=3.0),
            dict(y=s * 0.58, x_le=-20, chord=340 * k, z=0, thick=0.125, camber=0.03, twist=1.0),
            dict(y=s - 5, x_le=-215, chord=170 * k, z=22, thick=0.10, camber=0.02, twist=-3.0)]


def x_le_at(secs, y):
    for a, b in zip(secs, secs[1:]):
        if a["y"] <= y <= b["y"]:
            f = (y - a["y"]) / (b["y"] - a["y"])
            return a["x_le"] + f * (b["x_le"] - a["x_le"]), a["z"] + f * (b["z"] - a["z"])
    return secs[-1]["x_le"], secs[-1]["z"]


def skin_kg(shape, t):
    return shape.area * t * SKIN


def place(m, p):
    """the two trim handles move parts without rebuilding any geometry: the wing (with its pods and arms) slides along the
    fuselage, and the battery slides inside it."""
    m.joints["wingR_mount"].origin = T(p["wing_dx"], 0, 0)
    m.joints["wingL_mount"].origin = T(p["wing_dx"], 0, 0)
    m.joints["battery_mount"].origin = T(p["batt_x"] + 10.0, 0, 0)


def build(p=None, hi=True):
    q = {**size(read_sentence("")), **(p or {})}
    if p is not None:            # the caller's dict is the live design state the trim handles move
        p.clear()
        p.update(q)
    else:
        p = q
    m = Mech("tern-quad-tilt-vtol")
    t = p["skin_mm"]
    # ---- fuselage with panel lines, three leg bays and a chin window cut in
    fus = fus_fn()
    spine = S.body([(430, 6, 6, 88, 2.0), (360, 34, 24, 84, 2.4), (120, 46, 32, 96, 2.6), (-200, 38, 28, 98, 2.5), (-430, 8, 8, 90, 2.0)])
    fus = fus + spine
    for x in (480, 200, -300):
        fus = fus - S.groove(fus_fn, x, width=0.9, depth=0.45)
    fus = fus - Pos(470, 0, -75) * Box(300, 34, 60, align=C)             # nose leg bay
    fus = fus - Pos(655, 0, -38) * Sphere(66)                            # chin ball pocket
    m.add("fuselage", shape=fus, material="composite", process="printed", bom={"mass_kg": skin_kg(fus, t)}, look=("wood", (0.058, 0.066, 0.082)))
    # ---- wing halves
    secs = wing_secs(p)
    wR = S.wing(secs)
    wL = S.mirror_y(wR)
    cuts = None
    for xg in (-120.0, -250.0):
        g = S.groove(lambda sh: S.wing(secs, sh), xg, width=0.9, depth=0.5)
        cuts = g if cuts is None else cuts + g
    wR = wR - cuts
    wL = S.mirror_y(wR)
    for n, w in (("wingR", wR), ("wingL", wL)):
        m.add(n, shape=w, material="composite", process="printed", bom={"mass_kg": skin_kg(w, t)}, tol=0.15, ang=0.25, look=("wood", (0.058, 0.066, 0.082)))
        m.fixed(n + "_mount", "fuselage", n)
    # ---- four tilt ducts: inner pair ahead of the wing, outer pair at the tips
    pods = {}
    r_in = 105.0
    housing, disc = S.duct(r_in=r_in, length=130.0, lip=15.0, wall=3.0, hub_r=30.0, hub_len=80.0, vanes=5, fan_clear=-16.5)
    rotor = S.fan_rotor(r=r_in - 4.0, blades=9, hub_r=26.0, hub_len=30.0)
    out_r = r_in + 3.0 + 15.0 * 0.9
    ys_in, ys_out = 340.0, p["semi"] + out_r + 10.0
    xin, zin = x_le_at(secs, ys_in)
    xout, zout = x_le_at(secs, p["semi"] - 5)
    spots = {"FR": (xin + 168.0, ys_in, zin + 10), "FL": (xin + 168.0, -ys_in, zin + 10),
             "AR": (xout - 70.0, ys_out, zout), "AL": (xout - 70.0, -ys_out, zout)}
    for k, (x, y, z) in spots.items():
        side = 1 if y > 0 else -1
        # trunnion pins on the duct ring, local frame at the pivot
        # two stub pins out through the ring wall (the old single bar ran across the duct through the rotor hub: an overlap
        # the invalid housing had been hiding)
        pins = sum([Pos(0, s * (r_in + 10.5), 0) * (Rot(90, 0, 0) * Cylinder(9, 19, align=C)) for s in (1, -1)], Part())
        d = housing + pins
        m.add(f"duct{k}", shape=d, material="aluminium", process="printed", bom={"mass_kg": skin_kg(d, 1.2)}, tol=0.08, ang=0.3, look=("metal", (0.62, 0.64, 0.68)))
        m.revolute(f"tilt{k}", "wingR" if side > 0 else "wingL", f"duct{k}", origin=T(x, y, z), axis=(0, 1, 0), limits=(0.0, 95.0))
        m.add(f"motor{k}", shape=Pos(0, 0, -14) * Cylinder(27, 44, align=C), material="steel", role="bought",
              bom=bom("Outrunner for 210 mm EDF, 12S, ~6 kW", "T-Motor / HET class", 520.0, mass_kg=0.62))
        m.fixed(f"motor{k}_mount", f"duct{k}", f"motor{k}")
        m.add(f"fan{k}", shape=rotor, material="composite", role="bought",
              bom=bom("200 mm 9-blade EDF rotor", "Schuebeler class", 210.0, mass_kg=0.2), tol=0.25, ang=0.5, look=("metal", (0.10, 0.10, 0.11)))
        m.revolute(f"spin{k}", f"duct{k}", f"fan{k}", origin=T(0, 0, 0), axis=(0, 0, 1))
        pods[k] = (x, y, z)
        # tilt arm: a streamlined blade from the wing to the near trunnion
        ytip = p["semi"] - 25 if k[0] == "A" else ys_in - out_r + 4
        # (inner pods hang on the wing LE through a short arm; outer pods sit just outboard of the tip)
    # arms from the wing out to each trunnion
    for k, (x, y, z) in pods.items():
        side = 1 if y > 0 else -1
        y_in = side * (abs(y) - r_in - 20)
        if k[0] == "A":
            y0 = side * (p["semi"] - 40)
            L = abs(y_in - y0)
            arm = Pos(x, (y0 + y_in) / 2, z) * (Rot(90, 0, 0) * Cylinder(10, max(L, 1.0), align=C))
        else:
            x_attach = xin + 2
            arm = Pos(x, y_in - side * 2, z) * (Rot(90, 0, 0) * Cylinder(10, 6.0, align=C))
            arm = arm + Pos((x + x_attach) / 2, y_in, z) * Box(abs(x - x_attach), 8, 14, align=C)
        m.add(f"arm{k}", shape=arm, material="aluminium", process="printed", bom={"mass_kg": 0.09})
        m.fixed(f"arm{k}_mount", "wingR" if side > 0 else "wingL", f"arm{k}")
        m.allow(f"arm{k}", "wingR" if side > 0 else "wingL", why="arm root bonded into the wing tip rib", max_mm3=2e4, min_clear=0.0)
    # ---- V tail: two lofted panels at +/-38 deg, hinged ruddervators on the trailing edge
    tail = {}
    for side, nm in ((1, "R"), (-1, "L")):
        a = math.radians(38 * side)
        sec = []
        for r, x_le, ch, th in ((20, -470, 280, 0.12), (360, -640, 130, 0.09)):
            w = S.airfoil(0, x_le, ch, 0, thick=th, camber=0.0, twist=0)
            sec.append(w)
        panel = Solid.make_loft([Pos(0, 0, 0) * sec[0], Pos(0, 360 * math.sin(a) * 0 + 0, 0) * sec[1]], ruled=False)
        # place the two sections along the dihedral direction: root at the fuselage top-rear, tip up and out
        root = S.airfoil(0, -470, 280, 0, thick=0.12, camber=0.0)
        tip = S.airfoil(0, -640, 130, 0, thick=0.09, camber=0.0)
        from build123d import Location
        root = root.moved(Location((0, 0, 40)))
        tip = tip.moved(Location((0, 360 * side, 40)))       # span along Y, then lean into the V (this used to step along Z: a zero-volume panel)
        panel = Solid.make_loft([root, tip], ruled=False)
        panel = Rot(38 * side, 0, 0) * panel          # lean about the X axis (the roll axis) into a V
        panel = Pos(0, 0, 20) * panel
        m.add(f"tail{nm}", shape=panel, material="composite", process="printed", bom={"mass_kg": skin_kg(panel, t)}, tol=0.15, ang=0.25, look=("wood", (0.058, 0.066, 0.082)))
        m.fixed(f"tail{nm}_mount", "fuselage", f"tail{nm}")
        tail[nm] = panel
    # ---- three retractable legs: hinge in the belly, swing aft and up into their bays
    LEGS = {"legMR": (-100, 205, -80.0, 250, 17), "legML": (-100, -205, -80.0, 250, 17), "legN": (470, 0, -60.0, 260, 14)}
    for nm, (x, y, hz, L, rad) in LEGS.items():
        from build123d import Wire, Plane
        leg = Solid.make_loft([Wire.make_ellipse(rad * 1.35, rad * 2.4, Plane.XY), Wire.make_ellipse(rad * 0.8, rad * 1.1, Plane.XY.offset(-L))])
        pad = Pos(0, 0, -L) * (Rot(90, 0, 0) * Cylinder(rad * 2.1, rad * 1.6, align=C))
        leg = leg + pad + Rot(90, 0, 0) * Cylinder(rad * 1.2, 40, align=C)
        m.add(nm, shape=leg, material="aluminium", process="printed", bom={"mass_kg": 0.34 if nm != "legN" else 0.24}, look=("metal", (0.55, 0.56, 0.58)))
        m.revolute(nm + "_fold", "fuselage", nm, origin=T(x, y, hz), axis=(0, 1, 0), limits=(0.0, 90.0))
    p["_legs"] = LEGS
    # ---- sensor ball, battery, avionics
    m.add("sensor", shape=Pos(0, 0, 0) * Sphere(56), material="steel", role="bought",
          bom=bom("2-axis EO/IR gimbal ball, 110 mm", "Trillium / NextVision class", 7800.0, mass_kg=p["payload_kg"]))
    m.revolute("sensor_pan", "fuselage", "sensor", origin=T(655, 0, -38), axis=(0, 0, 1))
    m.add("battery", shape=Pos(-10.0, 0, -6) * Box(260, 120, 90, align=C), material="steel", role="bought",
          bom=bom("12S 20 Ah Li-ion pack", "Molicel P45B build class", 1150.0, mass_kg=p["batt_kg"]))
    m.fixed("battery_mount", "fuselage", "battery")
    m.add("avionics", shape=Pos(270, 0, 10) * Box(110, 80, 50, align=C), material="aluminium", role="bought",
          bom=bom("Flight controller, GNSS, radio, ESCs", "Cube Orange+ / Holybro class", 1100.0, mass_kg=0.7))
    m.fixed("avionics_mount", "fuselage", "avionics")
    for a, b in [("fuselage", "wingR"), ("fuselage", "wingL"), ("fuselage", "tailR"), ("fuselage", "tailL"), ("tailR", "tailL"),
                 ("fuselage", "battery"), ("fuselage", "avionics"), ("fuselage", "sensor")]:
        m.allow(a, b, why="bonded joint, internal mount or ball socket", max_mm3=6e6, min_clear=0.0)
    for k in pods:
        side = "wingR" if pods[k][1] > 0 else "wingL"
        m.allow(f"duct{k}", f"arm{k}", why="trunnion pin passes through the arm boss", max_mm3=4e5, min_clear=0.0)
        m.allow(f"duct{k}", side, why="tilt corridor", max_mm3=0.0, min_clear=0.0)
        m.allow(f"duct{k}", f"motor{k}", why="motor sits in the hub", max_mm3=2e5, min_clear=0.0)
        m.allow(f"fan{k}", f"motor{k}", why="rotor on the motor shaft", max_mm3=2e5, min_clear=0.0)
        m.allow(f"fan{k}", f"duct{k}", why="rotor in the duct", max_mm3=0.0, min_clear=0.0)
    for nm in ("legMR", "legML", "legN"):
        m.allow("fuselage", nm, why="hinge boss and bay", max_mm3=4e5, min_clear=0.0)
    # ---- the judge's functional checks, all from simulation or physics, no rules about geometry
    def mass_cg(mm, q=None, names=None):
        W = mm.pose(q)
        tot, cm = 0.0, np.zeros(3)
        for n, pt in mm.parts.items():
            if names is not None and n not in names:
                continue
            kg = pt.bom.get("mass_kg")
            if kg is None:
                kg = abs(float(pt.mesh.volume)) * 1e-9 * DENS.get(pt.material, 2700.0)
            c = (W[n] @ np.append(pt.mesh.center_mass if pt.bom.get("mass_kg") is None else pt.mesh.bounds.mean(axis=0), 1.0))[:3]
            tot += kg
            cm += kg * c
        return tot, cm / max(tot, 1e-9)

    def weight(mm):
        tot, cg = mass_cg(mm)
        return tot <= p["mtow"], {"total_kg": round(tot, 2), "limit_kg": p["mtow"]}
    m.expect("under_mtow", weight)

    def hover(mm):
        tot, cg = mass_cg(mm)
        tw = 4 * p["fan_kgf"] / tot
        xs = np.array([pods[k][0] + p["wing_dx"] for k in pods])
        centroid = float(xs.mean())
        arm = abs(cg[0] - centroid)
        return tw >= 1.8 and arm <= 40.0, {"thrust_to_weight": round(tw, 2), "need": 1.8, "cg_x_mm": round(float(cg[0]), 1),
                                            "thrust_centroid_x_mm": round(centroid, 1), "trim_arm_mm": round(arm, 1), "limit_mm": 40.0}
    m.expect("hover_thrust_and_trim", hover)

    def stable(mm):
        # wing planform: mean aerodynamic chord and a.c. at 25 % (fuselage and tail effects nudged in as +4 % chord aft)
        tot, cg = mass_cg(mm)
        pts = [(s["y"], s["x_le"], s["chord"]) for s in secs]
        A = 0.0
        xm = 0.0
        mac = 0.0
        for (y0, l0, c0), (y1, l1, c1) in zip(pts, pts[1:]):
            dy = y1 - y0
            a = (c0 + c1) / 2 * dy
            lam = c1 / c0
            mc = 2 / 3 * c0 * (1 + lam + lam ** 2) / (1 + lam)
            yb = dy / 3 * (1 + 2 * lam) / (1 + lam)
            le = l0 + (l1 - l0) * yb / dy
            A += a
            mac += mc * a
            xm += le * a
        mac, le_mac = mac / A, xm / A
        ac = le_mac + p["wing_dx"] - 0.25 * mac - 0.04 * mac
        sm = (cg[0] - ac) / mac
        return 0.05 <= sm <= 0.22, {"cg_x_mm": round(float(cg[0]), 1), "ac_x_mm": round(ac, 1), "mac_mm": round(mac, 1),
                                    "static_margin": round(sm, 3), "want": [0.05, 0.22]}
    m.expect("stable_in_cruise", stable)

    def stall(mm):
        tot, cg = mass_cg(mm)
        pts = [(s["y"], s["chord"]) for s in secs]
        area = 2 * sum((c0 + c1) / 2 * (y1 - y0) for (y0, c0), (y1, c1) in zip(pts, pts[1:])) * 1e-6      # m^2, both halves
        cl = 1.25
        v = math.sqrt(2 * tot * G / (1.225 * area * cl))
        return v <= p.get("stall_ms", 21.0), {"stall_ms": round(v, 1), "need_below": p.get("stall_ms", 21.0), "wing_area_m2": round(area, 3)}
    m.expect("stall_below_transition", stall)

    def tip(mm):
        # legs down: tip-over angle about the line between feet, from the CG height above the ground
        tot, cg = mass_cg(mm)
        L = p["_legs"]
        feet = np.array([(v[0], v[1]) for v in L.values()], float)
        zf = min(v[2] - v[3] - 2.1 * v[4] for v in L.values())
        h = cg[2] - zf
        best = 1e9
        for i in range(3):
            a, b = feet[i], feet[(i + 1) % 3]
            e = (b - a) / np.linalg.norm(b - a)
            n = np.array([-e[1], e[0]])
            d = abs(float(np.dot(cg[:2] - a, n)))
            best = min(best, math.degrees(math.atan2(d, h)))
        return best >= 20.0, {"cg_height_mm": round(float(h), 1), "tip_over_deg": round(best, 1), "need_deg": 20.0}
    m.expect("stands_on_legs", tip)

    def span(mm):
        W = p["semi"] + 2 * out_r + 20
        return 2 * W <= p["case_m"] * 1000, {"span_mm": round(2 * W, 0), "case_mm": p["case_m"] * 1000}
    m.expect("fits_transport_case", span)
    place(m, p)
    m._cg = mass_cg
    m._p = p
    return m


def trim(p, iters=8, log=print):
    """automatic optimization to margin, no rebuild: slide the wing and the battery to put the CG on the hover thrust centroid
    and the static margin at 0.12 (two linear equations, solved), then size the fans for the hover thrust-to-weight."""
    m = build(p)
    for i in range(iters):
        tot, cg = m._cg(m)
        rep = m.check_functions()["checks"]
        log("trim", i, {k: v["pass"] for k, v in rep.items()}, "mass", round(tot, 2), "cg_x", round(float(cg[0]), 1),
            "wing_dx", p["wing_dx"], "batt_x", p["batt_x"])
        if all(v["pass"] for v in rep.values()):
            break
        hv, st = rep["hover_thrust_and_trim"], rep["stable_in_cruise"]
        if hv["thrust_to_weight"] < 1.8:
            p["fan_kgf"] = round(p["fan_kgf"] * 1.1, 2)
        if hv.get("trim_arm_mm", 0) > 40.0 or not st["pass"]:
            mb, mw = p["batt_kg"], tot * 0.44             # battery mass and the mass that rides with the wing (wings, pods, fans)
            ac, mac, centroid = st["ac_x_mm"], st["mac_mm"], hv["thrust_centroid_x_mm"]
            cgx = float(cg[0])
            # unknowns: db (battery move) and dw (wing group move). cg' = cg + (mb*db + mw*dw)/tot ; centroid' = centroid + dw ; ac' = ac + dw
            # want cg' = centroid' (hover balance) and cg' = ac' + 0.12*mac (cruise margin)
            # => cg + (mb*db + mw*dw)/tot = centroid + dw  and  centroid + dw = ac + dw + 0.12*mac - (ac - centroid) ... solve numerically
            A = np.array([[mb / tot, mw / tot - 1.0], [mb / tot, mw / tot - 1.0]])
            best = None
            for db in np.linspace(-330 - p["batt_x"], 150 - p["batt_x"], 49):
                for dw in np.linspace(-220 - p["wing_dx"], 220 - p["wing_dx"], 45):
                    c2 = cgx + (mb * db + mw * dw) / tot
                    arm = abs(c2 - (centroid + dw))
                    sm = (c2 - (ac + dw)) / mac
                    cost = arm / 20.0 + max(0.0, 0.09 - sm, sm - 0.19) / 0.03 + abs(dw) / 3000.0 + abs(db) / 6000.0
                    if best is None or cost < best[0]:
                        best = (cost, db, dw)
            _, db, dw = best
            nb = p["batt_x"] + db
            p["batt_x"], p["wing_dx"] = round(float(nb), 1), round(float(p["wing_dx"] + dw), 1)
            place(m, p)
    return p, m, m.check_functions()["checks"]


if __name__ == "__main__":
    sentence = sys.argv[1] if len(sys.argv) > 1 else ("Design an original quad tilt-duct VTOL survey aircraft that carries a 2 kg camera ball, "
                                                     "under 20 kg, cruises faster than 22 m/s, and folds its legs for flight.")
    out = sys.argv[2] if len(sys.argv) > 2 else "tern_out"
    os.makedirs(out, exist_ok=True)
    t0 = time.time()
    req = read_sentence(sentence)
    print("requirements", req)
    p = size(req)
    p, m, rep = trim(p)
    print("trimmed", p, round(time.time() - t0, 1), "s")
    json.dump({"sentence": sentence, "requirements": req, "params": p}, open(os.path.join(out, "design.json"), "w"), indent=1)
    m.export_step(os.path.join(out, "tern.step"))
    print("step written", round(time.time() - t0, 1), "s")
    if "--full" in sys.argv:
        rep = m.check(out=out, n=int(os.environ.get("TERN_POSES", "36")))
        print("READY" if rep["ready"] else "NOT READY", "failed:", rep["failed"], rep["seconds"], "s")
