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
from build123d import Box, Cylinder, Align, Pos, Rot, Sphere, Solid

from phlasma.cad import laminate, propulsion, surface as S
from phlasma.cad.mech import Mech, T
from phlasma.cad.finish import (add, band, seg, BODY, UNDER, RADOME, GLASS, SIGNAL, LINE, ALU, ANOD, STRUT, TYRE, CARBON, BLADE)

C = (Align.CENTER, Align.CENTER, Align.CENTER)
DENS = {"aluminium": 2700.0, "steel": 7850.0, "printed": 1250.0, "composite": 1600.0, "rubber": 1100.0}
SKIN = 1.6e-6 * 1.4                # kg per mm^3 of skin: 1.6 g/cc carbon laminate, +40 % for ribs, spars and bonding
G = 9.81


def bom(mpn, vendor, price, **kw):
    return {"mpn": mpn, "vendor": vendor, "price_usd": price, "verified": False, **kw}


# ------------------------------------------------------------------------------------------------ requirements and sizing
def pack_bom(p):
    """the pack as a bought part: its cell count and layout when the design was sized from whole cells"""
    pk = p.get("pack")
    if not pk:
        return bom("Li-ion pack, 21700 cells", "Molicel P45B build class", 1150.0, mass_kg=p["batt_kg"])
    return bom(f"{pk['series']}S{pk['parallel']}P pack, {pk['cells']} x {pk['cell']}", "Molicel cells, pack built to order", pk["cells_usd"], mass_kg=p["batt_kg"],
               note="price is the cells alone at a reseller's single-unit price; pack assembly is extra", source=pk["source"])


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
    r["cruise_min"] = 20.0                                # stated default: a short survey leg, on top of the hover allowance
    m = re.search(r"(\d+(?:\.\d+)?)\s*min", t)
    if m:
        r["cruise_min"] = float(m.group(1))
    return r


def size(req):
    """goal-backwards: from the requirement to the numbers the geometry needs."""
    mtow = req["mtow_kg"]
    fan_kgf = round(mtow * 2.0 / 4 * 1.0, 2)             # hover at 2x thrust-to-weight on four fans
    fan_r = round(min(115.0, max(80.0, R_IN * math.sqrt(fan_kgf / 10.0))), 1)   # same disc loading as the 20 kg aircraft: radius follows thrust
    wing_loading = 31.0                                  # kg/m^2: stall near 19.9 m/s at CL 1.25 and full mass, under the 21 m/s transition speed
    # the sentence gives the slowest cruise it accepts. The aircraft cruises at that speed or at CRUISE_OVER_STALL times its
    # stall speed, whichever is faster, and the mission energy is sized at the speed it flies
    cruise = max(req["min_cruise_ms"], math.ceil(10 * CRUISE_OVER_STALL * math.sqrt(2 * wing_loading * G / (1.225 * 1.25))) / 10)
    area = mtow / wing_loading
    semi = req["case_m"] * 1000 / 2 - 15.0                # the wing takes the whole case width: all four fans sit inboard on forks
    cr = 460.0
    wing_scale = round(max(0.7, area / wing_area_m2(wing_secs({"semi": semi, "wing_scale": 1.0}))), 3)   # chords follow the area the stall speed needs
    return {"fan_kgf": fan_kgf, "fan_r": fan_r, "wing_area_m2": area, "semi": semi, "c_root": cr, "payload_kg": req["payload_kg"], "mtow": mtow,
            "batt_x": -10.0, "wing_dx": 0.0, "batt_kg": round(mtow * 0.2, 2), "skin_mm": 0.9, "wing_scale": wing_scale, "case_m": req["case_m"],
            "cruise_ms": cruise, "cruise_min": req.get("cruise_min", 20.0),
            # the hull section follows the load it encloses: payload, pack and electronics go with the take-off mass, and a
            # section that keeps its length holds a volume that goes with its width times its height
            "body_k": round(min(1.06, max(0.82, math.sqrt(mtow / 20.0))), 3)}


# ------------------------------------------------------------------------------------------------ geometry
# chined hull: (x, half width, height above the chine, depth below it, z of the chine). The chine runs into the wing's leading edge.
FUS = [(760, 3, 3, 3, -14), (715, 30, 20, 16, -15), (600, 82, 50, 36, -17), (400, 124, 80, 50, -16), (120, 140, 94, 56, -12),
       (-180, 126, 86, 52, -6), (-450, 84, 58, 38, 4), (-660, 36, 28, 20, 14), (-760, 4, 4, 4, 20)]
_FX = np.array([f[0] for f in FUS][::-1], float)
_FZ = np.array([f[4] for f in FUS][::-1], float)
R_IN, DUCT_LEN = 105.0, 135.0
CRUISE_OVER_STALL = 1.2                                 # the aircraft cruises at least this many times above its stall speed
FORK_WALL = 1.0                                         # mm, wall of the printed aluminium fork prongs
PACK_KG_PER_L = 2.3                                     # what a built Li-ion pack weighs per litre of bay (cells near 2.9, less packing and case)
BAY = (260.0, 120.0, 86.0)                              # battery bay in the 20 kg hull, mm; its width and height follow the hull section
NP_AFT_MAC = 0.10                                       # the handbook neutral point sits at least this far (in mean chords) ahead of the most
                                                        # forward independent estimate (lattice with hull, ducts as flat panels) at 15, 20
                                                        # and 25 kg, so the design rule moves it aft by that much; aero_cross_check re-judges every design
TAIL_INC = -6.0                                         # deg, the V tail is set leading edge down by this much, so the ruddervators sit near
                                                        # neutral in slow cruise instead of holding the nose up (the lattice trim asks for it)
AERO_SM_MIN = 0.03                                      # the lattice's own static margin (with the hull's effect) must stay at least this positive
AERO_RV_MAX = 15.0                                      # ruddervator deflection to trim in cruise, deg: well inside a 25 deg travel
LANDING_G = 3.0                                         # a hard vertical landing, taken on the two main wheels
GEAR_WALL = 2.0                                         # mm, wall of the main leaf and of the nose strut piston
SPAR_CAP = (25.0, 1.2)                                  # mm, width and thickness of each carbon spar cap at the wing root
MOTOR_W = 6000.0                                        # rated electrical power of each fan motor (the bill of materials names the class)
R_OUT = S.shroud(R_IN, DUCT_LEN)[3]


def motor_w(p):
    """rated electrical power of each fan motor: at a fixed disc loading the power a fan needs goes with its thrust"""
    return MOTOR_W * p["fan_kgf"] / 10.0
GROUND = -305.0

Z0 = -12.0                                              # the hull section scales about this height, the chine at the wing root


def zb(z, k=1.0):
    return Z0 + (z - Z0) * k


def fus_rows(k=1.0):
    return [(x, hw * k, up * k, dn * k, zb(zc, k)) for x, hw, up, dn, zc in FUS]


def fus_fn(shrink=0.0, k=1.0):
    return S.hull(fus_rows(k), shrink)


def chine_z(x, k=1.0):
    return zb(np.interp(x, _FX, _FZ), k)


def planform(secs):
    """wing area (mm^2, both halves), mean aerodynamic chord and the leading edge at that chord"""
    pts = [(s["y"], s["x_le"], s["chord"]) for s in secs]
    A = xm = mac = 0.0
    for (y0, l0, c0), (y1, l1, c1) in zip(pts, pts[1:]):
        dy = y1 - y0
        a = (c0 + c1) / 2 * dy
        lam = c1 / c0
        mac += 2 / 3 * c0 * (1 + lam + lam ** 2) / (1 + lam) * a
        xm += (l0 + (l1 - l0) * (1 + 2 * lam) / (3 * (1 + lam))) * a
        A += a
    return 2 * A, mac / A, xm / A


TAIL = [(-30, -440, 330, 0.13), (45, -480, 268, 0.105), (360, -648, 126, 0.09)]     # V tail panel: (along the panel, x of the leading edge, chord, thickness)
TAIL_X = -522.0                                         # the root quarter chord: a scaled tail keeps it, and so keeps its arm


def wing_secs(p):
    s = p["semi"]
    k = p["wing_scale"]
    return [dict(y=66, x_le=292, chord=630 * k, z=-15, thick=0.115, camber=0.02, twist=2.0),          # strake buried in the hull side
            dict(y=160, x_le=160, chord=480 * k, z=-14, thick=0.150, camber=0.035, twist=3.0),
            dict(y=s * 0.58, x_le=-20, chord=340 * k, z=0, thick=0.125, camber=0.03, twist=1.0),
            dict(y=s - 5, x_le=-215, chord=170 * k, z=22, thick=0.10, camber=0.02, twist=-3.0)]


def wing_area_m2(secs):
    return 2 * sum((a["chord"] + b["chord"]) / 2 * (b["y"] - a["y"]) for a, b in zip(secs, secs[1:])) * 1e-6


def at_span(secs, y, key):
    ys = [s["y"] for s in secs]
    return float(np.interp(abs(y), ys, [s[key] for s in secs]))


def x_le_at(secs, y):
    return at_span(secs, y, "x_le"), at_span(secs, y, "z")


# the airframe skin: one 200 g/m^2 carbon ply each side of a 3 mm foam core, with 25 % added for ribs, spars and joints
LAYUP = laminate.layup(plies_per_face=1, fabric_gsm=200.0, core_mm=3.0, structure=0.25)
SKIN_AREA = {}                     # part -> skin area in mm^2, filled by build (the heavy-layup check needs it)


def skin_kg(shape, name=None):
    if name:
        SKIN_AREA[name] = shape.area
    return laminate.skin_mass_kg(shape.area, LAYUP)


def place(m, p):
    """the two trim handles move parts without rebuilding any geometry: the wing (with its pods and pylons) slides along the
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
    V3 = S.Vector
    ks = p.get("body_k", 1.0)
    gk = p["mtow"] / 20.0                                  # landing loads go with the weight, and the gear mass with them
    fus = lambda shrink=0.0: fus_fn(shrink, ks)
    Zb = lambda z: zb(z, ks)
    # ---- fuselage: chined hull, dorsal fairing, gear blisters, antennas, air-data boom, turret collar, nose-gear bay
    hull = fus()
    for x in (618, 120, -300):                                            # panel breaks are cut into the skin, not only painted
        hull = hull - S.groove(fus, x, width=1.4, depth=0.7)
    hull = hull - Pos(335, 0, Zb(-64)) * Box(330, 46, 92, align=C)             # nose gear bay
    # flush screws: a ring round the forward hatch frame and a row each side of the two panel breaks on the back
    scr = [(505 + (124 if c > 0 else 104) * c, 68 * ks * s_) for c, s_ in ((math.cos(a), math.sin(a)) for a in (math.radians(15 + 30 * i) for i in range(12)))]
    scr += [(xb + dx, sy * yy * ks) for xb in (120, -300) for dx in (-11, 11) for sy in (1, -1) for yy in (66, 92)]
    hull, screws = S.fasteners(hull, scr, d=5.0)
    spine = S.pod([(x_, a_ * ks, b_ * ks, 0, Zb(z_)) for x_, a_, b_, z_ in ((400, 5, 4, 70), (300, 40, 22, 74), (60, 54, 28, 82), (-240, 42, 24, 82), (-500, 6, 5, 56))], n=2.6)
    blister = [S.pod([(x_, a_, b_, sd * y_ * ks, Zb(z_)) for x_, a_, b_, y_, z_ in ((25, 2, 2, 122, -50), (-55, 21, 22, 125, -58), (-145, 31, 30, 128, -64),
                                                                                  (-235, 21, 20, 127, -58), (-315, 2, 2, 125, -50))]) for sd in (1, -1)]
    ant_top = S.blade([dict(origin=(-30, 0, Zb(100)), chord_dir=(-1, 0, 0), thick_dir=(0, 1, 0), chord=52, thick=0.13),
                       dict(origin=(-62, 0, Zb(172)), chord_dir=(-1, 0, 0), thick_dir=(0, 1, 0), chord=28, thick=0.13)])
    ant_bot = S.blade([dict(origin=(170, 0, Zb(-60)), chord_dir=(-1, 0, 0), thick_dir=(0, 1, 0), chord=44, thick=0.14),
                       dict(origin=(150, 0, Zb(-108)), chord_dir=(-1, 0, 0), thick_dir=(0, 1, 0), chord=26, thick=0.14)])
    gnss = Pos(215, 0, Zb(92)) * S.revolved([(0.0, 0.0), (24.0, 0.0), (24.0, 0.0), (23.0, 7.0), (15.0, 11.5), (0.0, 13.0)])
    boom = Pos(752, 0, Zb(-14)) * (Rot(0, 90, 0) * S.revolved([(0.0, -6.0), (3.4, -6.0), (3.4, -6.0), (3.2, 70.0), (1.8, 84.0), (1.8, 84.0), (1.8, 120.0), (0.0, 122.0)]))
    collar = Pos(560, 0, Zb(-57)) * Cylinder(50, 16, align=C)
    upper = lambda V, N: chine_z(V[:, 0], ks) - V[:, 2]                       # negative above the chine line
    hatch = lambda V, N: np.where(V[:, 0] > 505, ((V[:, 0] - 505) / 112) ** 2, ((V[:, 0] - 505) / 92) ** 2) + (V[:, 1] / (58 * ks)) ** 2 - 1.0   # ahead of the dorsal fairing
    top = lambda V, N: Zb(20.0) - V[:, 2]
    fus_paint = [([upper], BODY), ([lambda V, N: 618 - V[:, 0]], RADOME), ([hatch, top], GLASS),
                 (band(0, 618, 2.0), LINE), (band(0, 120, 1.6) + [upper], LINE), (band(0, -300, 1.6) + [upper], LINE), (band(0, -520, 26.0) + [upper], SIGNAL)]
    for xv in (-330, -352, -374, -396):                                   # cooling louvres on the back, aft of the dorsal fairing
        fus_paint.append((band(0, xv, 5.0) + [lambda V, N: np.abs(V[:, 1]) - 78 * ks, lambda V, N: 30 * ks - np.abs(V[:, 1]), lambda V, N: Zb(30.0) - V[:, 2]], LINE))
    add(m, "fuselage", [(hull, UNDER, fus_paint), (screws, ALU), (spine, BODY), (blister[0], UNDER), (blister[1], UNDER),
                        (ant_top, CARBON), (ant_bot, CARBON), (gnss, ("paint", (0.62, 0.63, 0.62))), (boom, ALU), (collar, ANOD)],
        material="composite", process="printed", bom={"mass_kg": skin_kg(hull, "fuselage") + 0.25 * ks})   # frames, hatch and mounts on top of the skin
    # ---- wing halves: blended strake root, flap-track fairings, tip light, control surface lines
    secs = wing_secs(p)
    s_ = p["semi"]
    # the tail keeps the tail volume of the 20 kg aircraft: its area times its arm follows the wing's area times its mean chord
    a_w, mac_w, _ = planform(secs)
    a_0, mac_0, _ = planform(wing_secs(size(read_sentence(""))))
    tk = round(min(1.15, max(0.75, math.sqrt(a_w * mac_w / (a_0 * mac_0)))), 3)
    p["tail_k"] = tk
    st = [(s * tk, TAIL_X + (xl - TAIL_X) * tk, ch * tk, th) for s, xl, ch, th in TAIL]

    def neutral_point(dx):
        """where the aircraft is neutrally stable, with the wing slid dx along the hull: wing, V tail and fuselage"""
        area, mac, le_mac = planform(secs)                                  # mm^2 (both halves), mm, mm
        ar = (2 * p["semi"]) ** 2 / area
        lift = lambda r: 2 * math.pi * r / (2 + math.sqrt(4 + r * r))       # lift-curve slope per radian (Helmbold)
        a_w = lift(ar)
        ac_w = le_mac + dx - 0.25 * mac
        # V tail: the area and span it shows in plan view work as a horizontal tail
        cosd = math.cos(math.radians(38.0))
        pa = sum((c0 + c1) / 2 * (s1 - s0) for (s0, _, c0, _), (s1, _, c1, _) in zip(st, st[1:]))
        xq = sum((c0 + c1) / 2 * (s1 - s0) * ((l0 - 0.25 * c0) + (l1 - 0.25 * c1)) / 2 for (s0, l0, c0, _), (s1, l1, c1, _) in zip(st, st[1:])) / pa
        s_h = 2 * pa * cosd ** 2
        b_h = 2 * (st[-1][0] - st[0][0]) * cosd
        a_t = lift(b_h ** 2 / s_h)
        downwash = min(0.6, 2 * a_w / (math.pi * ar))                       # d(downwash)/d(alpha) behind an elliptically loaded wing
        vol = s_h * (ac_w - xq) / (area * mac)
        d_tail = 0.9 * a_t / a_w * vol * (1 - downwash)                     # aft shift in mean chords; 0.9: tail in slowed air
        # the fuselage pulls the neutral point forward (Raymer's fit to Gilruth: 0.02 per degree for a wing near mid length)
        wf, lf = 2 * max(r[1] for r in fus_rows(ks)), FUS[0][0] - FUS[-1][0]
        d_fus = 0.02 * 57.3 * wf ** 2 * lf / (mac * area) / a_w
        hand = ac_w - (d_tail - d_fus) * mac
        return {"np_x": hand - NP_AFT_MAC * mac, "np_hand_x": hand, "mac": mac, "ac_w": ac_w, "vol": vol, "d_tail": d_tail, "d_fus": d_fus, "downwash": downwash}
    # each half is lofted in place (a mirrored copy of a lofted solid drifts in volume through STEP)
    wings = {sd: S.wing([dict(s, y=sd * s["y"]) for s in secs]) for sd in (1, -1)}
    wR = wings[1]
    canoes = {1: [], -1: []}
    for yy in (0.30 * s_, 0.86 * s_):
        xl, zz, ch = at_span(secs, yy, "x_le"), at_span(secs, yy, "z"), at_span(secs, yy, "chord")
        for sd in (1, -1):
            canoes[sd].append(S.pod([(xl - 0.42 * ch, 2, 2, sd * yy, zz - 8), (xl - 0.55 * ch, 7, 10, sd * yy, zz - 13), (xl - 0.80 * ch, 8.5, 12, sd * yy, zz - 12),
                                     (xl - 0.98 * ch, 6, 7, sd * yy, zz - 5), (xl - 1.08 * ch, 1.5, 1.5, sd * yy, zz - 1)]))
    xt, zt, ct = secs[-1]["x_le"], secs[-1]["z"], secs[-1]["chord"]

    def hinge(y, f):
        return (at_span(secs, y, "x_le") - f * at_span(secs, y, "chord"), y)
    y1, y2 = 0.965 * s_, 190.0
    r_in = p.get("fan_r", R_IN)
    fk = r_in / R_IN                                       # fan scale: duct length, hub, motor and fork reach follow the radius
    duct_len = DUCT_LEN * fk
    r_out = S.shroud(r_in, duct_len)[3]
    ya0, yf1 = 0.56 * s_ + r_out + 34.0, 0.56 * s_ - r_out - 34.0     # aileron starts outboard of the aft fork, flap ends inboard of it
    lines = [seg(hinge(ya0, 0.72), hinge(y1 - 6, 0.72)), seg(hinge(y2, 0.74), hinge(yf1, 0.74))]
    for yy, f in ((ya0, 0.72), (y1 - 6, 0.72), (y2, 0.74), (yf1, 0.74)):
        hx, _ = hinge(yy, f)
        lines.append(seg((hx, yy), (hx - 0.4 * at_span(secs, yy, "chord"), yy)))
    lines.append(seg((at_span(secs, 172, "x_le"), 172), (at_span(secs, 172, "x_le") - at_span(secs, 172, "chord"), 172)))
    # the control-surface outlines are real channels in both skins; the paint line sits in the channel
    cuts = [(hinge(ya0, 0.72), hinge(y1 - 6, 0.72)), (hinge(y2, 0.74), hinge(yf1, 0.74))]
    for yy, f in ((ya0, 0.72), (y1 - 6, 0.72), (y2, 0.74), (yf1, 0.74)):
        hx, _ = hinge(yy, f)
        cuts.append(((hx, yy), (hx - 0.4 * at_span(secs, yy, "chord"), yy)))
    wings = {sd: S.plan_groove(wings[sd], [((a, sd * b), (c, sd * d)) for (a, b), (c, d) in cuts]) for sd in (1, -1)}
    wR = wings[1]
    under = lambda V, N: N[:, 2] + 0.22                                   # negative where the skin faces down
    wing_paint = [([under], UNDER)] + [(ln, LINE) for ln in lines] + [([lambda V, N: (s_ - 62) - V[:, 1]], SIGNAL)]
    lamps = {sd: S.pod([(xt + 4, 1, 1, sd * (s_ - 14), zt), (xt - 6, 5, 3.4, sd * (s_ - 12), zt), (xt - 26, 6, 4, sd * (s_ - 9), zt + 0.5),
                        (xt - 44, 1, 1, sd * (s_ - 7), zt + 1)]) for sd in (1, -1)}
    for n, sd in (("wingR", 1), ("wingL", -1)):
        flip = (lambda f: f) if sd > 0 else (lambda f: (lambda V, N: f(V * np.array([1.0, -1.0, 1.0]), N)))
        wp_ = [([flip(f) for f in phis], lk) for phis, lk in wing_paint]
        subs = [(wings[sd], BODY, wp_)] + [(c, UNDER) for c in canoes[sd]] + [(lamps[sd], ("gloss", (0.02, 0.5, 0.06) if sd > 0 else (0.6, 0.02, 0.02)))]
        w = add(m, n, subs, tol=0.05, ang=0.1, material="composite", process="printed", bom={"mass_kg": skin_kg(wings[sd], n)})
        m.fixed(n + "_mount", "fuselage", n)
    # ---- four tilt fans in forks: inner pair ahead of the leading edge, outer pair behind the trailing edge, staggered in span
    # so the aft fans breathe clean air in cruise and the wing keeps its full span
    pods = {}
    fu = {"in": S.fan_unit(r_in, duct_len, hub_r=30.0 * fk, boss=(1, -1))}
    rot = S.rotor(r=r_in - 4.0)
    out_r = r_out
    zlip = fu["in"]["zin"]
    ys_in, ys_out = 340.0, 0.56 * s_
    xin, zin = x_le_at(secs, ys_in)
    xo, zo = x_le_at(secs, ys_out)
    xte = xo - at_span(secs, ys_out, "chord")              # trailing edge at the aft fans' station
    # the front forks are longer than the aft ones: the thrust centroid has to sit ahead of the wing's quarter chord, where
    # a stable centre of mass can meet it
    # in hover the centre of mass must sit within 40 mm of the thrust centroid, in cruise at least 0.05 of the mean chord
    # ahead of the neutral point. The front fork reach is solved so both hold: the centroid lands 12 mm behind the point
    # 0.07 chords ahead of the neutral point (a longer fork is heavier, so it is no longer than that needs, and never
    # shorter than the duct needs to clear the leading edge)
    reach_a = 150.0 * fk
    n0 = neutral_point(0.0)
    reach_f = round(max(r_out + 60.0, 2.0 * (n0["np_x"] + 0.07 * n0["mac"] - 12.0) - (xte - reach_a) - xin), 1)
    p["fork_reach_f"] = reach_f
    spots = {"FR": (xin + reach_f, ys_in, zin + 10), "FL": (xin + reach_f, -ys_in, zin + 10),
             "AR": (xte - reach_a, ys_out, zo + 10), "AL": (xte - reach_a, -ys_out, zo + 10)}
    bore = lambda V, N: (V[:, 0] * N[:, 0] + V[:, 1] * N[:, 1]) / np.maximum(np.hypot(V[:, 0], V[:, 1]), 1e-6) + 0.35
    zexit = fu["in"]["zout"]
    duct_paint = [([bore, lambda V, N: V[:, 2] - (zlip - 30)], UNDER), ([lambda V, N: (zlip - 9.0) - V[:, 2]], ALU),
                  ([lambda V, N: V[:, 2] - (zexit + 24.0)], ("anod", (0.16, 0.15, 0.14))), (band(2, zexit + 24.0, 1.4), LINE), (band(2, -4.0, 7.0) + [lambda V, N: -bore(V, N)], SIGNAL)]
    for k, (x, y, z) in spots.items():
        side = 1 if y > 0 else -1
        f = fu["in"]
        d = add(m, f"duct{k}", [(f["shroud"], BODY, duct_paint), (f["pod"], ANOD), (f["vanes"], ANOD), (f["boss"], ANOD)], tol=0.04, ang=0.09,
                material="aluminium", process="printed", bom={"mass_kg": f["shroud"].area * 1.2 * SKIN})
        m.revolute(f"tilt{k}", "wingR" if side > 0 else "wingL", f"duct{k}", origin=T(x, y, z), axis=(0, 1, 0), limits=(0.0, 95.0))
        m.add(f"motor{k}", shape=Pos(0, 0, -14 * fk) * Cylinder(27 * fk, 44 * fk, align=C), material="steel", role="bought",
              bom=bom(f"Outrunner for {2 * r_in:.0f} mm EDF, 12S, ~{motor_w(p) / 1000:.1f} kW", "Schuebeler HST class, fan and motor sold as one unit", 1559.0, mass_kg=round(0.62 * motor_w(p) / MOTOR_W, 3), note="price of a production carbon ducted fan sold with its motor in this power class (Schuebeler DS-98-DIA HST with DSM6036-600, 4.7 to 7 kW), reseller price read 8 Dec 2026; this fan is a different diameter and is not a catalogue unit", source="https://www.turbines-rc.com/en/schubeler/1281-schubeler-ds-98-hst-128mm-carbon-edf-ducted-fan-dsm-6036-600kv-motor.html"))
        m.fixed(f"motor{k}_mount", f"duct{k}", f"motor{k}")
        add(m, f"fan{k}", [(rot["spinner"], ALU), (rot["blades"], BLADE)], tol=0.08, ang=0.2, material="composite", role="bought",
            bom=bom(f"{2 * (r_in - 4):.0f} mm 9-blade EDF rotor", "Schuebeler HST class", 0.0, mass_kg=round(0.2 * fk ** 2, 3), note="priced with its motor"))
        m.revolute(f"spin{k}", f"duct{k}", f"fan{k}", origin=T(0, 0, 0), axis=(0, 0, 1))
        pods[k] = (x, y, z)
    for k, (x, y, z) in pods.items():
        side = 1 if y > 0 else -1
        wn = "wingR" if side > 0 else "wingL"
        if k[0] == "F":          # fork: two faired prongs grow out of the leading edge and carry a trunnion each side of the ring
            prongs = []
            for yo in (abs(y) - out_r - 13.0, abs(y) + out_r + 13.0):
                xl, zl = x_le_at(secs, yo)
                prongs.append(S.pod([(x + 30, 2, 2, side * yo, z), (x + 16, 9, 10, side * yo, z), (x - 6, 12.5, 15, side * yo, z), (x - 70, 11.5, 16, side * yo, (z + zl) / 2 + 2),
                                     (xl - 20, 11, 15, side * yo, zl + 1), (xl - 150, 8, 8, side * yo, zl + 1), (xl - 230, 1.5, 1.5, side * yo, zl)]))
            add(m, f"arm{k}", [(prongs[0], BODY), (prongs[1], BODY)], material="aluminium", process="printed",
                bom={"mass_kg": round(sum(pr.area for pr in prongs) * FORK_WALL * 2.7e-6 * 1.25, 3)})   # shell at the fork wall, +25 % for the trunnion bosses and root fittings
        else:                    # aft fork: the same two prongs, growing out of the trailing edge
            prongs = []
            for yo in (abs(y) - out_r - 13.0, abs(y) + out_r + 13.0):
                xl, zl = x_le_at(secs, yo)
                xt_ = xl - at_span(secs, yo, "chord")
                prongs.append(S.pod([(xt_ + 200, 1.5, 1.5, side * yo, zl), (xt_ + 130, 8, 8, side * yo, zl + 1), (xt_ + 20, 11, 14, side * yo, zl + 1),
                                     (x + 70, 11.5, 15, side * yo, (z + zl) / 2 + 2), (x + 6, 12.5, 15, side * yo, z), (x - 16, 9, 10, side * yo, z),
                                     (x - 34, 2, 2, side * yo, z)]))
            add(m, f"arm{k}", [(prongs[0], BODY), (prongs[1], BODY)], material="aluminium", process="printed",
                bom={"mass_kg": round(sum(pr.area for pr in prongs) * FORK_WALL * 2.7e-6 * 1.25, 3)})   # shell at the fork wall, +25 % for the trunnion bosses and root fittings
        m.fixed(f"arm{k}_mount", wn, f"arm{k}")
        m.allow(f"arm{k}", wn, why="pylon root bonded into the wing structure", max_mm3=4e5, min_clear=0.0)
    # ---- V tail: two lofted panels at +/-38 deg with a root fillet section, ruddervator lines, signal tips
    for side, nm in ((1, "R"), (-1, "L")):
        a = math.radians(38.0)
        sd = V3(0, side * math.sin(a), math.cos(a))
        td = V3(0, side * math.cos(a), -math.sin(a))
        base = V3(0, side * 20 * ks, Zb(36))
        ti = math.radians(TAIL_INC)
        cdir = V3(-math.cos(ti), 0, -math.sin(ti))        # leading edge down for a negative incidence, each section turned about its own leading edge
        tdn = V3(math.sin(a) * math.sin(ti), side * math.cos(a) * math.cos(ti), -math.sin(a) * math.cos(ti))   # across the section, square to the chord and the panel
        tdn = tdn * (1.0 / math.sqrt(tdn.X ** 2 + tdn.Y ** 2 + tdn.Z ** 2))
        panel = S.blade([dict(origin=base + sd * s + V3(xl, 0, 0), chord_dir=(cdir.X, cdir.Y, cdir.Z), thick_dir=tdn, chord=ch, thick=th) for s, xl, ch, th in st])
        b0, sdn = np.array([0, side * 20 * ks, Zb(36.0)]), np.array([0, side * math.sin(a), math.cos(a)])
        along = lambda V, N, b0=b0, sdn=sdn: (V - b0) @ sdn
        hl = lambda V, N, b0=b0, sdn=sdn: V[:, 0] - np.interp((V - b0) @ sdn, [st[1][0], st[2][0]], [st[1][1] - 0.66 * st[1][2], st[2][1] - 0.66 * st[2][2]])
        tail_paint = [([lambda V, N, f=along: 300.0 * tk - f(V, N)], SIGNAL),
                      ([lambda V, N, h=hl: h(V, N) - 0.9, lambda V, N, h=hl: -h(V, N) - 0.9, lambda V, N, f=along: 62.0 * tk - f(V, N), lambda V, N, f=along: f(V, N) - 292.0 * tk], LINE)]
        add(m, f"tail{nm}", [(panel, BODY, tail_paint)], tol=0.05, ang=0.1, material="composite", process="printed", bom={"mass_kg": skin_kg(panel, f"tail{nm}")})
        m.fixed(f"tail{nm}_mount", "fuselage", f"tail{nm}")
    # ---- landing gear. Mains: a swept composite leaf from a belly blister to a wheel; nose: oleo strut, torque link, fork.
    #      All three hinge about Y and swing aft; the nose leg stows in its bay, the mains lie in the wake of their blisters.
    feet = []
    rw = 40.0
    Lm = Zb(-84.0) - rw - GROUND                          # the leaf reaches from its blister to the ground whatever the hull depth
    for side, nm in ((1, "legMR"), (-1, "legML")):
        hx, hy, hz = -145.0, side * 128.0 * ks, Zb(-84.0)
        path = [(0, 0, 6), (-2, side * 26, -50), (-4, side * 62, -115), (-2, side * 84, -Lm + 6)]
        leaf = S.blade([dict(origin=V3(px + ch * 0.5, py, pz), chord_dir=(-1, 0, 0), thick_dir=(0, 1, 0.45 * side), chord=ch, thick=th)
                        for (px, py, pz), ch, th in zip(path, (46, 46, 40, 34), (0.40, 0.34, 0.32, 0.36))])
        knuckle = Rot(90, 0, 0) * Cylinder(13, 40, align=C)
        axle = Pos(0, side * 98, -Lm) * (Rot(90, 0, 0) * Cylinder(6.5, 34, align=C))
        wh = S.wheel(rw, 26.0)
        wpos = Pos(0, side * 114, -Lm)
        add(m, nm, [(leaf, BODY), (knuckle, ANOD), (axle, ALU), (wpos * wh["tyre"], TYRE), (wpos * wh["hub"], STRUT)], material="aluminium", process="printed",
            bom={"mass_kg": round(0.34 * gk, 3)})
        m.revolute(nm + "_fold", "fuselage", nm, origin=T(hx, hy, hz), axis=(0, 1, 0), limits=(0.0, 90.0))
        feet.append((hx, hy + side * 114, hz - Lm - rw))
    hxn, hzn, rn = 470.0, Zb(-58.0), 36.0
    Ln = hzn - (GROUND + rn)
    upper_t = Pos(0, 0, -45) * Cylinder(11.5, 100, align=C)
    piston = Pos(0, 0, -(95 + Ln - 30) / 2) * Cylinder(7.0, Ln - 30 - 85, align=C)
    crown = Pos(0, 9, -(Ln - 34)) * Box(20, 34, 16, align=C)
    fork = Pos(-6, 17, -(Ln - 14)) * Box(18, 6, 52, align=C)
    axle = Pos(-6, 6, -Ln) * (Rot(90, 0, 0) * Cylinder(5.0, 30, align=C))
    link = Pos(-22, 0, -92) * (Rot(0, 32, 0) * Box(5, 12, 46, align=C)) + Pos(-22, 0, -(Ln - 62)) * (Rot(0, -32, 0) * Box(5, 12, 46, align=C)) \
        + Pos(-7, 0, -76) * Box(14, 12, 8, align=C) + Pos(-7, 0, -(Ln - 46)) * Box(14, 12, 8, align=C)
    whn = S.wheel(rn, 22.0)
    wposn = Pos(-6, 0, -Ln)
    add(m, "legN", [(upper_t, STRUT), (piston, ("metal", (0.86, 0.87, 0.89))), (crown, STRUT), (fork, STRUT), (axle, ALU), (link, ANOD),
                    (wposn * whn["tyre"], TYRE), (wposn * whn["hub"], STRUT), (Rot(90, 0, 0) * Cylinder(11, 36, align=C), ANOD)],
        material="aluminium", process="printed", bom={"mass_kg": round(0.24 * gk, 3)})
    m.revolute("legN_fold", "fuselage", "legN", origin=T(hxn, 0, hzn), axis=(0, 1, 0), limits=(0.0, 90.0))
    feet.append((hxn - 6, 0.0, GROUND))
    p["_feet"] = feet
    # ---- sensor turret (pans about Z under the nose): yoke, ball, main and spotter optics. Battery and avionics inside.
    yoke = Pos(0, 0, 49) * Cylinder(48, 10, align=C) + Pos(0, 46, 22) * Box(36, 9, 52, align=C) + Pos(0, -46, 22) * Box(36, 9, 52, align=C)
    ball = Sphere(41) + Rot(90, 0, 0) * Cylinder(9, 88, align=C)
    bezel = Pos(28, 0, 4) * (Rot(0, 90, 0) * Cylinder(24, 28, align=C)) + Pos(31, 0, -24) * (Rot(0, 90, 0) * Cylinder(9.5, 22, align=C))
    glass = Pos(30, 0, 4) * (Rot(0, 90, 0) * Cylinder(20.5, 26, align=C)) + Pos(33, 0, -24) * (Rot(0, 90, 0) * Cylinder(7, 20, align=C))
    add(m, "sensor", [(yoke, ANOD), (ball, ("paint", (0.11, 0.115, 0.125))), (bezel, ANOD), (glass, GLASS)], material="steel", role="bought",
        bom=bom("2-axis EO/IR gimbal ball, 110 mm", "Trillium / NextVision class", 7800.0, mass_kg=p["payload_kg"]))
    m.revolute("sensor_pan", "fuselage", "sensor", origin=T(560, 0, Zb(-57) - 62.0), axis=(0, 0, 1))
    m.add("battery", shape=Pos(-10.0, 0, Zb(-4)) * Box(BAY[0], BAY[1] * ks, BAY[2] * ks, align=C), material="steel", role="bought",
          bom=pack_bom(p))
    m.fixed("battery_mount", "fuselage", "battery")
    m.add("avionics", shape=Pos(270, 0, Zb(30)) * Box(110, 80, 44, align=C), material="aluminium", role="bought",
          bom=bom("Flight controller, GNSS, radio, ESCs", "Cube Orange+ / Holybro class", 1100.0,
                  mass_kg=round(0.35 + 0.35 * p["fan_kgf"] / 10.0, 3)))   # half is the flight computer and radios, half the four ESCs, which go with fan power
    m.fixed("avionics_mount", "fuselage", "avionics")
    for a, b in [("fuselage", "wingR"), ("fuselage", "wingL"), ("fuselage", "tailR"), ("fuselage", "tailL"), ("tailR", "tailL"),
                 ("fuselage", "battery"), ("fuselage", "avionics"), ("fuselage", "sensor")]:
        m.allow(a, b, why="bonded joint, internal mount or turret collar", max_mm3=9e6, min_clear=0.0)
    for k in pods:
        side = "wingR" if pods[k][1] > 0 else "wingL"
        m.allow(f"duct{k}", f"arm{k}", why="trunnion boss seats in the pylon", max_mm3=4e5, min_clear=0.0)
        m.allow(f"duct{k}", side, why="tilt corridor", max_mm3=0.0, min_clear=0.0)
        m.allow(f"duct{k}", f"motor{k}", why="motor sits in the pod", max_mm3=2e5, min_clear=0.0)
        m.allow(f"fan{k}", f"motor{k}", why="rotor on the motor shaft", max_mm3=2e5, min_clear=0.0)
        m.allow(f"fan{k}", f"duct{k}", why="rotor in the duct", max_mm3=0.0, min_clear=0.0)
    for nm in ("legMR", "legML", "legN"):
        m.allow("fuselage", nm, why="hinge knuckle in its blister or bay", max_mm3=4e5, min_clear=0.0)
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

    def heavy(mm):
        tot, _ = mass_cg(mm)
        area = sum(SKIN_AREA.values()) * 1e-6
        extra = area * (LAYUP["heavy"] - LAYUP["nominal"])
        # if the limit is missed, say what limit this layout would meet: the heavy-layup mass, as long as the fans still
        # give 1.8 times that weight
        closes = math.ceil((tot + extra) * 10.0) / 10.0
        closes = closes if 4 * p["fan_kgf"] / closes >= 1.8 else None
        return tot + extra <= p["mtow"], {"total_kg_heavy_layup": round(tot + extra, 2), "limit_kg": p["mtow"], "closes_at_kg": closes, "skin_area_m2": round(area, 3),
                                          "skin_kg_m2": {k: LAYUP[k] for k in ("light", "nominal", "heavy")}, "breakdown_g_m2": LAYUP["breakdown_g_m2"],
                                          "layup": LAYUP["layup"]}
    m.expect("mass_holds_with_heavy_layup", heavy)

    def hover(mm):
        tot, cg = mass_cg(mm)
        tw = 4 * p["fan_kgf"] / tot
        xs = np.array([pods[k][0] + p["wing_dx"] for k in pods])
        centroid = float(xs.mean())
        arm = abs(cg[0] - centroid)
        return tw >= 1.8 and arm <= 40.0, {"thrust_to_weight": round(tw, 2), "need": 1.8, "cg_x_mm": round(float(cg[0]), 1),
                                            "thrust_centroid_x_mm": round(centroid, 1), "trim_arm_mm": round(arm, 1), "limit_mm": 40.0}
    m.expect("hover_thrust_and_trim", hover)

    def fans(mm):
        from phlasma.cad import propulsion
        tot, _ = mass_cg(mm)
        return propulsion.fan_check(p["fan_kgf"], motor_w(p), r_in - 4.0, 30.0 * fk, r_in + 5.0 * fk, tot, 4, p["batt_kg"])
    m.expect("fans_deliver_hover_thrust", fans)

    def forks(mm):
        from phlasma.cad import structures
        out = {}
        for nm, arm, hh in (("front", reach_f + 20.0, 15.0), ("aft", reach_a + 20.0, 14.0)):      # fan axis to the wing edge, plus the root fitting
            out[nm] = structures.cantilever_tube(p["fan_kgf"] * G / 2.0, arm, 11.0, hh, FORK_WALL)   # each prong takes half a fan at full thrust
        worst = min(out.values(), key=lambda r: r["margin"])
        return worst["margin"] >= 1.0, {"margin": worst["margin"], **out}
    m.expect("forks_carry_fan_thrust", forks)

    def root(mm):
        from phlasma.cad import structures
        tot, _ = mass_cg(mm)
        hung, _ = mass_cg(mm, names=[n for n in mm.parts if n[-2:] in ("FR", "AR")])       # fans, motors, ducts and forks on one half wing
        r = structures.wing_root(tot, p["semi"], secs[0]["chord"], secs[0]["thick"], SPAR_CAP[0], SPAR_CAP[1], relief_kg=hung)
        return r["margin"] >= 1.0, {**r, "mass_hung_on_half_wing_kg": round(hung, 2)}
    m.expect("wing_root_bending", root)

    def landing(mm):
        from phlasma.cad import structures
        tot, _ = mass_cg(mm)
        fm = tot * G * LANDING_G / 2.0                        # each main wheel
        fn = tot * G * LANDING_G * 0.3                        # nose wheel: its share when the aircraft pitches onto it
        out = {
            # the wheel sits outboard of the hinge, so the wheel load bends the leaf across its thin direction at the root
            "main_leaf_vertical": structures.cantilever_tube(fm, 114.0, 23.0, 0.40 * 46.0 / 2.0, GEAR_WALL, load_factor=1.0),
            # wheel spin-up drag, 0.4 of the vertical load, at the full leg height, across the leaf's chord
            "main_leaf_drag": structures.cantilever_tube(0.4 * fm, Lm + rw, 0.40 * 46.0 / 2.0, 23.0, GEAR_WALL, load_factor=1.0),
            "nose_piston_drag": structures.cantilever_tube(0.4 * fn, Ln, 7.0, 7.0, GEAR_WALL, load_factor=1.0)}
        worst = min(out.values(), key=lambda r: r["margin"])
        return worst["margin"] >= 1.0, {"margin": worst["margin"], "landing_g": LANDING_G, "main_wheel_force_n": round(fm, 1), "nose_wheel_force_n": round(fn, 1), **out}
    m.expect("gear_carries_hard_landing", landing)

    # ---- finite-element runs of the same members (phlasma/cad/fea.py): solid hexahedral meshes of the member's own section and
    #      length with the loads the hand calculations use. They sit beside the hand calculations, so a reader can see both numbers.
    def fea_forks(mm):
        from phlasma.cad import fea
        out = {}
        for nm, arm, hh in (("front", reach_f + 20.0, 15.0), ("aft", reach_a + 20.0, 14.0)):
            out[nm] = fea.tube_cantilever(p["fan_kgf"] * G / 2.0, arm, 11.0, hh, FORK_WALL, load_factor=1.5)
        worst = min(out.values(), key=lambda r: r["margin"])
        return worst["margin"] >= 1.0 and all(r["converged"] for r in out.values()), {"margin": worst["margin"], **out}
    m.expect("fea_forks", fea_forks)

    def fea_spar(mm):
        from phlasma.cad import fea
        tot, _ = mass_cg(mm)
        hung, _ = mass_cg(mm, names=[n for n in mm.parts if n[-2:] in ("FR", "AR")])
        # spanwise elements follow the span (about 32 mm each), so a longer wing is not meshed more coarsely than a short one
        r = fea.wing_spar(secs, p["semi"], tot, hung, 0.56 * p["semi"], SPAR_CAP[0], SPAR_CAP[1], n_y=max(28, math.ceil(p["semi"] / 32.0)))
        return r["margin"] >= 1.0 and r["converged"], {**r, "mass_hung_on_half_wing_kg": round(hung, 2)}
    m.expect("fea_wing_spar", fea_spar)

    def fea_gear(mm):
        from phlasma.cad import fea
        tot, _ = mass_cg(mm)
        fm, fn = tot * G * LANDING_G / 2.0, tot * G * LANDING_G * 0.3
        out = {"main_leaf_vertical": fea.tube_cantilever(fm, 114.0, 23.0, 0.40 * 46.0 / 2.0, GEAR_WALL),
               "main_leaf_drag": fea.tube_cantilever(0.4 * fm, Lm + rw, 0.40 * 46.0 / 2.0, 23.0, GEAR_WALL),
               "nose_piston_drag": fea.tube_cantilever(0.4 * fn, Ln, 7.0, 7.0, GEAR_WALL)}
        worst = min(out.values(), key=lambda r: r["margin"])
        return worst["margin"] >= 1.0 and all(r["converged"] for r in out.values()), {"margin": worst["margin"], "landing_g": LANDING_G, **out}
    m.expect("fea_gear", fea_gear)

    def pack_fits(mm):
        litres = BAY[0] * BAY[1] * BAY[2] * ks * ks * 1e-6
        room = litres * PACK_KG_PER_L
        return p["batt_kg"] <= room, {"pack_kg": p["batt_kg"], "bay_litres": round(litres, 2), "bay_holds_kg": round(room, 2), "assumed_pack_kg_per_litre": PACK_KG_PER_L}
    m.expect("pack_fits_its_bay", pack_fits)

    def endurance(mm):
        r = fans(mm)[1]
        need = 4.0                                        # stated default: vertical take-off, two transitions and a landing with a reserve
        return r["conservative"]["hover_minutes"] >= need, {"hover_minutes": r["conservative"]["hover_minutes"], "nominal_minutes": r["nominal"]["hover_minutes"],
                                                             "need_minutes": need, "pack_kg": p["batt_kg"], "assumed": r["assumed"]}
    m.expect("hover_endurance", endurance)

    hand_cruise = {}

    def mission(mm):
        from phlasma.cad import propulsion
        tot, _ = mass_cg(mm)
        pts = [(s["y"], s["chord"]) for s in secs]
        area = 2 * sum((c0 + c1) / 2 * (y1 - y0) for (y0, c0), (y1, c1) in zip(pts, pts[1:])) * 1e-6
        mac = area / (2 * (pts[-1][0] - pts[0][0]) * 1e-3)
        surf = [(SKIN_AREA[k] * 1e-6, mac if k.startswith("wing") else 0.2, 0.125 if k.startswith("wing") else 0.10) for k in SKIN_AREA if k != "fuselage"]
        fb = mm.parts["fuselage"].mesh.bounds
        body = [(SKIN_AREA["fuselage"] * 1e-6, float(fb[1][0] - fb[0][0]) * 1e-3, float(fb[1][1] - fb[0][1]) * 1e-3)]
        rings = [(float(pt.mesh.area) * 1e-6, duct_len * 1e-3) for n, pt in mm.parts.items() if n.startswith("duct")]
        v = p.get("cruise_ms", 22.0)
        cr = propulsion.cruise(tot, v, area, 2 * p["semi"] * 1e-3, surf, body, rings)
        hand_cruise.update(cr)
        hp = fans(mm)[1]["conservative"]["hover_power_w"]
        ms = propulsion.mission(4.0, hp, p.get("cruise_min", 20.0), cr["power_w"], p["batt_kg"])
        return ms["margin"] >= 1.0, {"cruise": cr, "hover_allowance_min": 4.0, "cruise_minutes_needed": p.get("cruise_min", 20.0), **ms,
                                     "range_km": round(ms["cruise_minutes_available"] * 60.0 * v / 1000.0, 1), "pack_kg": p["batt_kg"]}
    m.expect("mission_energy", mission)

    def stable(mm):
        # neutral point from the wing, the V tail and the fuselage (handbook methods, stated in neutral_point), against the centre of mass
        tot, cg = mass_cg(mm)
        n = neutral_point(p["wing_dx"])
        sm = (cg[0] - n["np_x"]) / n["mac"]
        return 0.05 <= sm <= 0.22, {"cg_x_mm": round(float(cg[0]), 1), "ac_x_mm": round(n["np_x"], 1), "mac_mm": round(n["mac"], 1),
                                    "static_margin": round(float(sm), 3), "want": [0.05, 0.22], "wing_ac_x_mm": round(n["ac_w"], 1),
                                    "handbook_neutral_point_x_mm": round(n["np_hand_x"], 1), "moved_aft_mac": NP_AFT_MAC,
                                    "tail_volume": round(n["vol"], 3), "tail_shift_mac": round(n["d_tail"], 3), "fuselage_shift_mac": round(-n["d_fus"], 3),
                                    "assumed": {"tail_dynamic_pressure_ratio": 0.9, "downwash_gradient": round(n["downwash"], 3), "fuselage_factor_per_deg": 0.02}}
    m.expect("stable_in_cruise", stable)

    def stall(mm):
        tot, cg = mass_cg(mm)
        pts = [(s["y"], s["chord"]) for s in secs]
        area = 2 * sum((c0 + c1) / 2 * (y1 - y0) for (y0, c0), (y1, c1) in zip(pts, pts[1:])) * 1e-6      # m^2, both halves
        cl = 1.25
        v = math.sqrt(2 * tot * G / (1.225 * area * cl))
        return v <= p.get("stall_ms", 21.0), {"stall_ms": round(v, 1), "need_below": p.get("stall_ms", 21.0), "wing_area_m2": round(area, 3)}
    m.expect("stall_below_transition", stall)

    def cruise_margin(mm):
        # the speed it cruises at (never below the one the sentence names) against the stall speed: flying wing-borne closer than 1.2 times the stall leaves
        # no room for a gust or a turn (the margin airworthiness practice keeps above the stall)
        ok, st_ = stall(mm)
        v = p.get("cruise_ms", 22.0)
        ratio = v / st_["stall_ms"]
        return ratio >= CRUISE_OVER_STALL, {"cruise_ms": v, "stall_ms": st_["stall_ms"], "cruise_over_stall": round(ratio, 2), "need_at_least": CRUISE_OVER_STALL,
                                            "cruise_lift_coefficient": round(1.25 / ratio ** 2, 2)}
    m.expect("cruise_clear_of_stall", cruise_margin)

    def aero_cross(mm):
        """the same questions the hand rules answer, put to an independent vortex-lattice solve and a build-up with section polars"""
        from phlasma.cad import aero
        if not aero.available():
            return True, {"skipped": "AeroSandbox is not installed (pip install aerosandbox); the hand rules above stand alone"}
        tot, cg = mass_cg(mm)
        n = neutral_point(p["wing_dx"])
        hand = {"np_x_mm": n["np_x"], "static_margin": (cg[0] - n["np_x"]) / n["mac"], "cd_induced": hand_cruise.get("cd_induced"), "lift_to_drag": hand_cruise.get("lift_to_drag")}
        pts = [(s["y"], s["chord"]) for s in secs]
        area = 2 * sum((c0 + c1) / 2 * (y1 - y0) for (y0, c0), (y1, c1) in zip(pts, pts[1:])) * 1e-6
        hand["stall_ms"] = math.sqrt(2 * tot * G / (1.225 * area * 1.25))
        r = aero.cross_check(secs, st, fus_rows(ks), cg, tot, p.get("cruise_ms", 22.0), p["wing_dx"], (20.0 * ks, Zb(36.0)), hand=hand)
        # the tail is built at TAIL_INC, so the ruddervators only make up the difference to the incidence the lattice trims at
        r["trim"]["tail_set_at_deg"] = TAIL_INC
        r["trim"]["ruddervator_deg"] = (r["trim"]["tail_incidence_deg"] - TAIL_INC) / r["trim"]["flap_effectiveness_assumed"]
        sm, stall_v, rv = r["lattice"]["static_margin_with_hull_mac"], r["buildup"]["stall_ms"], r["trim"]["ruddervator_deg"]
        rules = {"lattice_static_margin_at_least": AERO_SM_MIN, "stall_below_ms": p.get("stall_ms", 21.0), "trim_ruddervator_within_deg": AERO_RV_MAX}
        # the four ducts stand in the cruise flow ahead of and behind the centre of mass. Their normal force is bracketed, not
        # solved (flat panels pull the neutral point furthest forward, cylinders least); the design must stay stable at the
        # forward end of the bracket
        ducts = [(x + p["wing_dx"], y, z, r_out, duct_len) for x, y, z in spots.values()]
        de = aero.duct_effect(secs, st, fus_rows(ks), ducts, cg, p["wing_dx"], (20.0 * ks, Zb(36.0)), p.get("cruise_ms", 22.0))
        sm_ducts = de["with_ducts_panel_model"]["static_margin_mac"]
        r["ducts"] = de
        rules["static_margin_with_ducts_at_least"] = AERO_SM_MIN
        # the lattice's trim counts as found when its lift is within 2 % and its pitching moment is nil to 0.01
        tr = r["trim"]
        solved = abs(tr["CL"] - tr["CL_target"]) <= 0.02 * tr["CL_target"] and abs(tr["residual_pitching_moment"]) <= 0.01
        tr["within_authority"] = bool(solved and abs(rv) <= AERO_RV_MAX)
        # stable (with and without the ducts counted), stalling below transition, and trimmed inside the ruddervator limit
        ok = sm >= AERO_SM_MIN and sm_ducts >= AERO_SM_MIN and stall_v <= rules["stall_below_ms"] and tr["within_authority"]
        return ok, {**r, "rules": rules, "validation": aero.validation_record()}
    m.expect("aero_cross_check", aero_cross)

    def tip(mm):
        # legs down: tip-over angle about the line between feet, from the CG height above the ground
        tot, cg = mass_cg(mm)
        feet = np.array([(v[0], v[1]) for v in p["_feet"]], float)
        zf = min(v[2] for v in p["_feet"])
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
        W = p["semi"] + 15.0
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


def from_sentence(sentence, log=print):
    """the push-button entry: sentence -> requirements -> sized and trimmed design -> the assembly (phlasma cad vehicle)."""
    req = read_sentence(sentence)
    p, m, _ = trim(size(req), log=log)
    # goal-backwards: the pack is sized from the mission (hover allowance plus the cruise leg), then the design is re-trimmed
    for _i in range(3):
        need = m.check_functions()["checks"]["mission_energy"]["pack_kg_needed"] * 1.04
        log("pack for the mission:", round(need, 2), "kg (has", p["batt_kg"], ")")
        # the pack is whole cells: the lightest layout that holds the energy the mission needs at 200 Wh/kg
        pk = propulsion.pack_from_cells(need * 200.0)
        if p.get("pack") and pk["cells"] <= p["pack"]["cells"]:
            break
        p["pack"], p["batt_kg"] = pk, pk["mass_kg"]
        log("pack:", pk["cells"], "cells,", pk["series"], "in a string,", pk["mass_kg"], "kg")
        p, m, _ = trim(p, log=log)
    return m, req, p


# where each question points on the picture: start of the requirement text -> part name
CALLOUTS = {"Hover thrust is at least": "ductFR", "Statically stable": "tailR", "Wing carries": "wingR", "Stands on its legs": "legN", "Legs fold": "legMR",
            "Fans tilt": "armFR", "At rated motor power": "motorFL", "Fork prongs": "armAR", "Wing root": "wingL", "The pack fits": "battery",
            "Landing gear": "legML", "The fan power model": "fanAL", "Pack carries": "avionics"}


def callout_scene(p):
    """the built aircraft standing in hover trim, and how to look at it for the evidence page"""
    m = build(p)
    place(m, p)
    F4, L3 = ("FR", "FL", "AR", "AL"), ("MR", "ML", "N")
    q = {f"tilt{k}": 0.0 for k in F4} | {f"leg{n}_fold": 0.0 for n in L3} | {"sensor_pan": 0.0} | {f"spin{k}": 11.0 * (i + 1) for i, k in enumerate(F4)}
    return m, m.pose(q), {"azimuth": 32.0, "elevation": 14.0, "inside": ("motor*", "battery", "avionics")}


# each requirement as an everyday question, how the judge works it out, and what that leans on: start of the requirement text -> (question, method, assumes)
HOW = {
    'Take-off mass': ('Is it light enough?', "Every part's mass in the 3D model added up: skins counted ply by ply from their area, bought parts at the mass of their class", 'skins at 55 % fibre by weight; an allowance for ribs, spars and joints; bought-part masses are class figures, not weighed'),
    'Hover thrust is at least': ('Can it lift itself?', "The four fans' design thrust divided by the total weight", "each fan's thrust is checked against its motor separately"),
    'In hover the centre': ('Does it hover level?', 'Distance between the centre of mass and the middle of the four fans', 'part masses as in the mass sum'),
    'Statically stable': ('Is it stable in forward flight?', 'Neutral point from the wing, V tail and fuselage (Helmbold and Raymer formulas), moved aft by 0.10 chords to match the independent solver, against the centre of mass', 'tail downwash and tail airspeed loss are textbook values; no wind-tunnel data'),
    'An independent vortex-lattice': ('Does a second, independent method agree it is stable?', 'A vortex-lattice solve of the wing and V tail (AeroSandbox), with the hull effect from a build-up method', 'no ducts, forks or gear in this number; the solver is checked on textbook cases, not on this aircraft'),
    'An independent build-up': ('Does a second method agree the wing can carry it?', 'Stall speed from a build-up with section data for the wing profile', 'clean airframe; no wind-tunnel data'),
    'It stays stable when the four ducts': ('Is it still stable with the fan ducts in the airflow?', 'The same lattice with each duct added as a flat lifting panel, the least favourable way to count them', 'a real duct is a ring, not a panel; no thrust or inflow effects'),
    'It trims in level flight': ('Can it fly level without holding the tail surfaces hard over?', 'The lattice solves the tail angle for level flight; the tail is built near that angle and the surfaces make up the rest', 'the surface effectiveness is a thin-airfoil estimate; trim is solved without the hull or ducts'),
    'Static margin no more': ('Can the tail still steer it?', 'The same neutral-point calculation, checked against the upper limit', 'as above'),
    'It cruises at': ('Does it cruise safely above the speed where the wing stops lifting?', 'The speed it cruises at divided by the stall speed', 'maximum lift coefficient is a typical value for this wing section, not measured'),
    'Wing carries': ('Can the wing carry it before the fans tilt forward?', "Stall speed from wing area, weight and the wing's maximum lift", 'maximum lift coefficient is a typical value for this wing section, not measured'),
    'Stands on its legs': ('Does it stand without tipping over?', 'Angle from the centre of mass to the nearest edge of the wheel triangle', 'rigid gear on level ground'),
    'Fits a': ('Does it fit in its case?', 'Span of the 3D model against the case length', ''),
    'Legs fold': ('Do the legs fold away cleanly?', 'Each joint moved through its whole travel in the 3D model with a collision test at every step', 'rigid parts'),
    'Fans tilt': ('Do the fans tilt without hitting anything?', 'Each joint moved through its whole travel in the 3D model with a collision test at every step', 'rigid parts'),
    'No part passes': ('Are all the parts clear of each other?', 'Collision test of every pair of solids in every checked pose', 'rigid parts'),
    'At rated motor power': ('Are the motors strong enough for the fans?', "Ducted-fan momentum theory at the motor's rated power", 'fan efficiency (figure of merit) 0.60, straight duct, motor and controller 85 %; rated power is a class figure'),
    'Pack holds': ('Is there enough battery to take off and land?', "Hover power from fan momentum theory against the pack's usable energy", '200 Wh per kg pack, 80 % usable'),
    'Pack carries': ('Is there enough battery for the whole flight?', "Hover energy plus cruise energy from a part-by-part drag estimate, against the pack's usable energy", '200 Wh per kg pack, 80 % usable; interference drag factors assumed; nothing has flown'),
    'Fork prongs': ('Are the fan mounts strong enough?', 'Beam-theory hand calculation on the section drawn in the model', 'data-sheet strength for the material; no finite-element run'),
    'Wing root': ('Is the wing strong enough?', 'Beam-theory hand calculation on the section drawn in the model', 'data-sheet strength for the material; no finite-element run'),
    'The pack fits': ('Will the battery fit?', 'The pack is laid out from whole cells (a real cell, strings of 10, 12 or 14, whole strings in parallel); its mass is checked against the bay volume in the model times the weight per litre of a built pack', '2.3 kg per litre; 12 % of pack mass for holders, bus bars, wiring and case'),
    'Landing gear': ('Does it survive a hard landing?', 'Beam-theory hand calculation on the section drawn in the model', 'data-sheet strength for the material; no finite-element run'),
    'The fan power model': ('Is the fan maths cautious next to real fans?', "The model's power for each published thrust point, divided by the power the data sheet gives; the lowest of the three is shown", 'data sheet numbers as copied by a reseller; those fans push far more air per unit area than this one'),
    'Still under the mass': ('Is it still light enough if the build comes out heavy?', 'The mass sum repeated with every skin at 48 % fibre instead of 55 %', 'same allowances as the mass sum'),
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
    """each requirement the sentence set (and each stated default), tied to the judge number that answers it."""
    f = rep["checks"]["function"]["checks"]
    mo, li = rep["checks"]["motion"], rep["checks"]["limits"]
    src = "design/mech_report.json (mechanism judge, this run)"

    def imp(text, source, value, limit, op, unit):
        q, how, assumes = next((v for k, v in HOW.items() if text.startswith(k)), ("", "", ""))
        return {"text": text, "source": source, **({"plain": q} if q else {}),
                "verify": {"kind": "imported", "value": float(value), "limit": float(limit), "op": op, "unit": unit, "from": src, "this_run": True,
                           **({"method": how} if how else {}), **({"assumes": assumes} if assumes else {})}}

    def none(text, why):
        q = next((v for k, v in STILL_OPEN.items() if text.startswith(k)), "")
        return {"text": text, "source": "PHLASMA evidence rule", **({"plain": q} if q else {}), "verify": {"kind": "none", "why": why}}
    folds = min(v["free_fraction"] for k, v in li["joints"].items() if k.startswith("leg"))
    tilts = min(v["free_fraction"] for k, v in li["joints"].items() if k.startswith("tilt"))
    rows = [
        imp(f"Take-off mass stays under {req['mtow_kg']:g} kg with the {req['payload_kg']:g} kg payload aboard", "sentence", f["under_mtow"]["total_kg"], req["mtow_kg"], "<=", "kg"),
        imp("Hover thrust is at least 1.8 times the weight on four fans", "PHLASMA sizing rule for VTOL", f["hover_thrust_and_trim"]["thrust_to_weight"], f["hover_thrust_and_trim"]["need"], ">=", "T/W"),
        imp("In hover the centre of mass sits on the thrust centroid", "PHLASMA sizing rule for VTOL", f["hover_thrust_and_trim"]["trim_arm_mm"], f["hover_thrust_and_trim"]["limit_mm"], "<=", "mm"),
        imp("Statically stable in cruise (static margin at least 0.05 of the mean chord)", "PHLASMA sizing rule for fixed wings", f["stable_in_cruise"]["static_margin"], f["stable_in_cruise"]["want"][0], ">=", "MAC"),
        imp("Static margin no more than 0.22 of the mean chord, so the tail can still trim it", "PHLASMA sizing rule for fixed wings", f["stable_in_cruise"]["static_margin"], f["stable_in_cruise"]["want"][1], "<=", "MAC"),
        imp(f"Wing carries the aircraft below the {req['min_cruise_ms']:g} m/s cruise speed (stall below transition speed)", "sentence", f["stall_below_transition"]["stall_ms"], f["stall_below_transition"]["need_below"], "<=", "m/s"),
        imp(f"It cruises at {f['cruise_clear_of_stall']['cruise_ms']:g} m/s, at least 1.2 times the stall speed", "PHLASMA sizing rule for fixed wings", f["cruise_clear_of_stall"]["cruise_over_stall"], f["cruise_clear_of_stall"]["need_at_least"], ">=", "x stall speed"),
    ]
    ac = f.get("aero_cross_check", {})
    if ac and "skipped" not in ac:
        rows += [
            imp("An independent vortex-lattice solve (AeroSandbox, validated on published cases) also finds it statically stable in cruise, with the hull's effect counted",
                "independent solver, not the hand rules", ac["lattice"]["static_margin_with_hull_mac"], ac["rules"]["lattice_static_margin_at_least"], ">=", "MAC"),
            imp("An independent build-up with section polars puts the stall below the transition speed (CL max from the viscous sweep, not an assumed 1.25)",
                "independent solver, not the hand rules", ac["buildup"]["stall_ms"], ac["rules"]["stall_below_ms"], "<=", "m/s"),
            imp("It stays stable when the four ducts are counted at the most unfavourable end of their bracket (each duct as a flat lifting panel)",
                "independent solver, not the hand rules", ac["ducts"]["with_ducts_panel_model"]["static_margin_mac"], ac["rules"]["static_margin_with_ducts_at_least"], ">=", "MAC"),
            imp(f"It trims in level flight at {ac['speed_ms']:g} m/s with the ruddervators inside {ac['rules']['trim_ruddervator_within_deg']:g} degrees (the tail is set at {ac['trim']['tail_set_at_deg']:g} degrees)",
                "independent solver, not the hand rules", abs(ac["trim"]["ruddervator_deg"]), ac["rules"]["trim_ruddervator_within_deg"], "<=", "deg"),
            none("The solver's lift and drag match a wind-tunnel or flight measurement", "the solver is validated on published textbook and section-data cases (" + str(len(ac["validation"].get("cases", []))) + " cases), not on this aircraft; the ducts, forks and gear are not in its geometry"),
        ]
    rows += [
        imp("Stands on its legs without tipping", "PHLASMA ground rule", f["stands_on_legs"]["tip_over_deg"], f["stands_on_legs"]["need_deg"], ">=", "deg"),
        imp(f"Fits a {req['case_m']:g} m transport case", "sentence, or the stated default of 2.4 m when it names no case", f["fits_transport_case"]["span_mm"], f["fits_transport_case"]["case_mm"], "<=", "mm"),
        imp("Legs fold for flight through their whole travel without hitting anything", "sentence", folds, 1.0, ">=", "free fraction of travel"),
        imp("Fans tilt from hover to cruise through their whole travel without hitting anything", "sentence", tilts, 1.0, ">=", "free fraction of travel"),
        imp(f"No part passes through another in any of {mo['poses']} checked poses", "PHLASMA assembly rule", len(mo["clashes"]), 0.0, "<=", "clashes"),
        imp("At rated motor power each fan makes the thrust the hover counts on (momentum theory, conservative figure of merit 0.60)", "PHLASMA propulsion rule",
            f["fans_deliver_hover_thrust"]["conservative"]["thrust_kgf"], f["fans_deliver_hover_thrust"]["need_kgf"], ">=", "kgf"),
        imp("Pack holds 4 minutes of hover for take-off, transitions and landing (conservative fan efficiency, 80 % of the pack used)", "stated default",
            f["hover_endurance"]["hover_minutes"], f["hover_endurance"]["need_minutes"], ">=", "min"),
        imp(f"Pack carries the hover allowance plus {req['cruise_min']:g} minutes of cruise at {p.get('cruise_ms', req['min_cruise_ms']):g} m/s (drag build-up, 80 % of the pack used)",
            "sentence for the speed; the cruise time is the sentence's, or the stated default of 20 minutes", f["mission_energy"]["usable_wh"], f["mission_energy"]["need_wh"], ">=", "Wh"),
        none("Cruise drag matches a wind-tunnel or flight measurement", "drag is a component build-up with assumed interference and fan efficiency in cruise; nothing has flown"),
        imp("Fork prongs carry a fan at full thrust with a 1.5 gust factor and a 1.5 ultimate factor (beam theory, printed aluminium)", "PHLASMA structure rule",
            f["forks_carry_fan_thrust"]["margin"], 1.0, ">=", "x allowable"),
        imp("Wing root spar caps carry a 3.8 g pull-up with a 1.5 ultimate factor (beam theory, carbon caps)", "PHLASMA structure rule",
            f["wing_root_bending"]["margin"], 1.0, ">=", "x allowable"),
        imp("The pack fits its bay at the weight of a built Li-ion pack per litre", "PHLASMA packaging rule", f["pack_fits_its_bay"]["pack_kg"], f["pack_fits_its_bay"]["bay_holds_kg"], "<=", "kg"),
        imp("Landing gear carries a 3 g landing with wheel spin-up drag and a 1.5 ultimate factor (beam theory, printed aluminium)", "PHLASMA structure rule",
            f["gear_carries_hard_landing"]["margin"], 1.0, ">=", "x allowable"),
        imp("Fork prongs hold at ultimate load in a finite-element run (3D solid, printed aluminium, von Mises against yield)", "PHLASMA structure rule",
            f["fea_forks"]["margin"], 1.0, ">=", "x allowable"),
        imp("Wing spar holds a 3.8 g pull-up at ultimate load in a finite-element run (3D solid, carbon caps and web, Schrenk lift, no skins counted)", "PHLASMA structure rule",
            f["fea_wing_spar"]["margin"], 1.0, ">=", "x allowable"),
        imp("Landing gear holds a 3 g landing at ultimate load in a finite-element run (3D solid, printed aluminium, von Mises against yield)", "PHLASMA structure rule",
            f["fea_gear"]["margin"], 1.0, ">=", "x allowable"),
        none("Structure matches a load test", "fork, spar and gear are finite-element runs of idealised sections with data-sheet allowables; joints, bolts, fillets, skins and fittings are not modelled and nothing has been load tested"),
        imp("The fan power model asks for more power than three production ducted fans publish for the same thrust (vendor static data, 128 to 195 mm)", "PHLASMA propulsion rule",
            f["fans_deliver_hover_thrust"]["published"]["conservative_power_over_published_min"], 1.0, ">=", "x published power"),
        none("Fan static thrust is measured on this fan", "the power model is bounded by published data for three production fans, but they run at "
             f"{f['fans_deliver_hover_thrust']['published']['disc_loading_n_m2_range'][0] / f['fans_deliver_hover_thrust']['disc_loading_n_m2']:.1f} to "
             f"{f['fans_deliver_hover_thrust']['published']['disc_loading_n_m2_range'][1] / f['fans_deliver_hover_thrust']['disc_loading_n_m2']:.1f} times this fan's disc loading; "
             "this fan is not a catalogue unit and has no vendor curve or bench run"),
        imp("Still under the mass limit if the skins come out resin-heavy (fibre at 48 % of laminate weight instead of 55 %)"
            + ("" if f["mass_holds_with_heavy_layup"]["pass"] or not f["mass_holds_with_heavy_layup"].get("closes_at_kg") else
               f". This layout would meet a limit of {f['mass_holds_with_heavy_layup']['closes_at_kg']:g} kg"), "PHLASMA mass rule",
            f["mass_holds_with_heavy_layup"]["total_kg_heavy_layup"], f["mass_holds_with_heavy_layup"]["limit_kg"], "<=", "kg"),
        none("Skin and structure mass matches a weighed build", "skin mass is counted ply by ply from the layup, with an allowance for ribs, spars and joints; nothing has been built or weighed"),
        none("Every bought part is confirmed at its vendor", "part numbers are candidates; a person has not checked size, price and stock: " + ", ".join(rep["checks"]["purchasable"].get("unverified", [])[:6]) + " ..."),
    ]
    for i, r in enumerate(rows):
        r["id"] = f"R{i + 1}"
    return rows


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
