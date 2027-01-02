"""Independent re-calculation of what the generators return: every formula here is written from the source named beside it, in a different form from the module's own where one
exists, and shares only the data tables (materials, vendor chart, gear Y table). `check(verb, summary)` -> {row: (independent value, required)}; each value must be at least its requirement.
Used by tests/test_generators_published.py and tools/sweep_generators_independent.py. Simulation only, nothing built."""
import math

import numpy as np

from phlasma.cad import materials as MAT, vendor as V
from phlasma.cad.spur_gear import Y_TABLE


def screw_torque_nm(F, lead, dm, mu, thread_deg=30.0):
    """inclined-plane form T = F dm / 2 tan(lambda + phi'), tan phi' = mu / cos(half angle) (equal to Shigley eq. 8-5, but derived from the wedge)"""
    lam, phi = math.atan(lead / (math.pi * dm)), math.atan(mu / math.cos(math.radians(thread_deg / 2)))
    if lam + phi >= math.pi / 2:
        return math.inf
    return F * dm / 2 * math.tan(lam + phi) / 1000.0


def column_mpa(sy, E, slender):
    """Johnson parabola below the tangent point, Euler above it (Shigley ch. 4; problems 4-127 and 4-128 of the Oakland solutions are both reproduced in the test)"""
    lim = math.sqrt(2 * math.pi ** 2 * E / sy)
    return math.pi ** 2 * E / slender ** 2 if slender > lim else sy - (sy * slender / (2 * math.pi)) ** 2 / E


def frustum_k(E, d, D, t, n=4000):
    """stiffness of a 30 degree cone of thickness t, by adding up its slices: 1/k = integral dx / (E A(x))"""
    x = (np.arange(n) + 0.5) * t / n
    A = math.pi / 4 * ((D + 2 * x * math.tan(math.radians(30))) ** 2 - d * d)
    return 1.0 / float((t / n / (E * A)).sum())


def plate_centre_mpa(p, c, a, t, nu, n=20000):
    """plate simply supported at a, pressure on r < c: the plate equation integrated numerically"""
    h = a / n
    r = (np.arange(n) + 0.5) * h
    Q = np.where(r < c, p * r / 2, p * c * c / (2 * r))
    G = np.cumsum(Q) * h - Q * h / 2
    I = float((r * G).sum() * h)
    g0 = (float(Q.sum() * h) - (1 - nu) * I / a ** 2) / ((1 + nu) / 2)
    return 6 * (1 + nu) / 2 * g0 / t ** 2


def spring(s):
    q = s["requirements"]
    d, D, Na, F, y = s["wire_mm"], s["mean_diameter_mm"], s["active_coils"], float(q["force_n"]), float(q["deflection_mm"])
    lo, hi = ((q["g_gpa"],) * 2 if "g_gpa" in q else (72.0, 81.7))
    k = lambda G: G * 1e3 * d ** 4 / (8 * D ** 3 * Na)                                                # Shigley eq. 10-9
    ssy = 0.45 * 2211 / d ** 0.145                                                                     # tables 10-4, 10-6
    C = D / d
    close = s["free_length_mm"] - (Na + 2) * d
    tau = lambda f: (1 + 0.5 / C) * 8 * f * D / (math.pi * d ** 3)
    tol = float(q.get("rate_tolerance", 0.1))
    al = {"flat_flat": 0.5, "pivot_flat": 1.0, "free_flat": 2.0}[q.get("end_support", "flat_flat")]
    out = {"solid": (ssy / tau(k(hi) * close), float(q.get("solid_factor", 1.2))), "stable": (2.63 * D / al / s["free_length_mm"], 1.0), "od": (float(q["max_od_mm"]) / (D + d), 1.0),
           "soft": (k(lo) * y / F, 1 - tol), "stiff": ((1 + tol) / (k(hi) * y / F), 1.0), "travel": (close / y, 1.0)}
    if float(q.get("cycles", 0)) >= 1e3:
        ssu = 0.67 * 2211 / d ** 0.145
        kb = (4 * C + 2) / (4 * C - 3) * 8 * D / (math.pi * d ** 3) * hi / ((lo + hi) / 2)                # the force at the working deflection if the wire is at the stiff end
        fmin = float(q.get("min_force_n", 0))
        ta, tm = kb * (F - fmin) / 2, kb * (F + fmin) / 2
        sse = 241 / (1 - (379 / ssu) ** 2)
        # Gerber: n ta / Sse + (n tm / Ssu)^2 = 1, solved for n
        out["fatigue"] = (((-ta / sse + math.sqrt((ta / sse) ** 2 + 4 * (tm / ssu) ** 2)) / (2 * (tm / ssu) ** 2)), 1.5)
    return out


def screw_jack(s):
    from phlasma.cad import friction_data as FD
    q, g = s["requirements"], s["geometry"]
    F, L, v = (float(q[k]) for k in ("load_n", "stroke_mm", "speed_mm_s"))
    m = MAT.MATERIALS[q.get("screw_material", "1018_cold_drawn")]
    mu = FD.mu_range("steel", q.get("nut", "bronze"), q.get("lubrication", "oiled"))
    T = screw_torque_nm(F, g["P"], g["d2"], max(mu))
    s1, t1 = F / (math.pi / 4 * g["d3"] ** 2), 16e3 * T / (math.pi * g["d3"] ** 3)
    K = {"pinned": 1.0, "fixed_free": 2.0, "fixed_pinned": 0.7}[q.get("end_condition", "pinned")]
    nf = float(q.get("strength_factor", 3.0))
    c = V.PULLOUT[s["motor"]]
    pts = np.array(c["points_rpm_ncm"], float)
    rpm = v / g["P"] * 60
    av = float(np.interp(rpm, pts[:, 0], pts[:, 1])) * 0.7 / 100 if rpm <= pts[-1, 0] else 0.0
    col = column_mpa(m["sy"], m["E"] * 1e3, K * L / (g["d3"] / 4))
    return {"yield": (m["sy"] / math.hypot(s1, math.sqrt(3) * t1), nf), "column": (col / s1, nf), "motor": (av / T, float(q.get("margin", 1.5))),
            "bearing": (s["thrust"]["C0a_n"] / F, 2.0),          # NSK table 5.8: at least 2 in ordinary use
            "lock": (math.atan(min(mu) / math.cos(math.radians(15))) / math.atan(g["P"] / (math.pi * g["d2"])), 1.0)}


def shaft_key(s):
    q = s["requirements"]
    sy = [MAT.MATERIALS[q.get(k, "1018_cold_drawn")]["sy"] for k in ("key_material", "shaft_material", "hub_material")]
    P = float(q["torque_nm"]) * 1e3 / (float(q["shaft_diameter_mm"]) / 2)                             # force at the shaft surface
    n = float(q.get("safety_factor", 2))
    return {"shear": (0.577 * sy[0] * s["key_width_mm"] * s["key_length_mm"] / P, n), "crush": (min(sy) * s["key_height_mm"] / 2 * s["key_length_mm"] / P, n),
            "fits hub": (float(q["hub_length_mm"]) / s["key_length_mm"], 1.0)}


def spur_gear(s):
    q = s["requirements"]
    n1 = float(q["pinion_rpm"])
    w = 2 * math.pi * n1 / 60
    T = float(q["torque_nm"]) if "torque_nm" in q else float(q["power_kw"]) * 1e3 / w
    Np, Ng, m, F = s["pinion_teeth"], s["gear_teeth"], s["module_mm"], s["face_width_mm"]
    d1, d2 = m * Np, m * Ng
    Wt, vel = T / (d1 / 2e3), w * d1 / 2e3
    Kv = 1 + vel / {"cast": 3.05, "milled": 6.1, "hobbed": 3.56, "ground": 5.56}[q.get("profile", "milled")]
    n_, y_ = zip(*Y_TABLE[:-1])
    nd = float(q.get("design_factor", 3.0))
    sy = float(q.get("yield_mpa", MAT.MATERIALS[q.get("material", "1018_cold_drawn")]["sy"]))
    out = {f"bend {N}": (sy * F * m * float(np.interp(N, n_, y_)) / (Kv * Wt), nd) for N in (Np, Ng)}
    out["ratio"] = (float(q.get("ratio_tolerance", 0.03)) + 1e-12 - abs(Ng / Np / float(q["ratio"]) - 1), 0.0)
    if s.get("surface_strength_mpa"):
        # Hertz line contact of two cylinders: p0 = sqrt(W' E* / (pi R)), W' = Kv Wt / (F cos phi), 1/R = 1/r1 + 1/r2, 1/E* = 2 (1 - nu^2) / E
        ph = math.radians(20)
        Es = float(q.get("elastic_modulus_gpa", 207)) * 1e3 / (2 * (1 - float(q.get("poissons_ratio", 0.292)) ** 2))
        R = 1 / (2 / (d1 * math.sin(ph)) + 2 / (d2 * math.sin(ph)))
        out["contact"] = ((s["surface_strength_mpa"] / math.sqrt(Kv * Wt / (F * math.cos(ph)) * Es / (math.pi * R))) ** 2, nd if "allowable_contact_mpa" in q else 1.15 ** 2)          # 1.15 on stress for a strength read from the steel's hardness (KHK Gear Guide)
    return out


def shaft_bearing(s):
    q = s["requirements"]
    F, L, rpm, h = (float(q[k]) for k in ("radial_load_n", "span_mm", "rpm", "required_life_h"))
    a = float(q.get("load_position", 0.5)) * L
    b = L - a
    d, body = s["shaft_diameter_mm"], s["body_diameter_mm"] or s["shaft_diameter_mm"]
    m = MAT.MATERIALS[q.get("shaft_material", "1018_cold_drawn")]
    R = max(F * a / L, F * b / L)
    M = F * a * b / L
    sb, tau = M / (math.pi * body ** 3 / 32), float(q.get("torque_nm", 0)) * 1e3 / (math.pi * body ** 3 / 16)
    ka, kb = 3.04 * m["sut"] ** -0.217, 1.24 * body ** -0.107                                          # Shigley 11th ed. eqs. 6-18 and 6-19 (Oakland ch. 6 solutions)
    Se = ka * kb * 0.5 * m["sut"]
    bd = s["bearing_data"]
    out = {"life": ((bd["Cr"] / R) ** 3 * 1e6 / (60 * rpm), h), "static": (bd["C0r"] / R, 1.0), "yield": (m["sy"] / math.sqrt(sb ** 2 + 3 * tau ** 2), 1.5),
           "fatigue": (1 / (sb / Se + math.sqrt(3) * tau / m["sut"]), 1.5), "speed": (bd["n_grease"] / rpm, 1.0)}
    if not s["body_diameter_mm"]:
        # textbook slopes of a simply supported beam with one load: F a b (L + b) / (6 E I L) and F a b (L + a) / (6 E I L)
        EI = m["E"] * 1e3 * math.pi * d ** 4 / 64
        out["slope"] = (float(q.get("max_slope_rad", 0.001)) / (F * a * b * (L + max(a, b)) / (6 * EI * L)), 0.9999)
    return out


def pressure_vessel(s):
    q = s["requirements"]
    p, ri, ro = float(q["pressure_mpa"]), float(q["inner_diameter_mm"]) / 2, s["outer_radius_mm"]
    m = MAT.MATERIALS[q.get("material", "6061_T6")]
    nf = float(q.get("yield_factor", 2.0))
    d, P = float(q.get("bolt_d_mm", 6)), float(q.get("bolt_pitch_mm", 1))
    nb, tc = s["bolts"], s["cap_thickness_mm"]
    Fb = p * math.pi * ri ** 2 / nb
    As = math.pi / 4 * (d - 0.9382 * P) ** 2
    nom = float(q.get("bolt_torque_nm", 6)) * 1e3 / (0.2 * d)
    grip = tc + s["flange_thickness_mm"]
    kb, km = 207e3 * As / grip, frustum_k(m["E"] * 1e3, d, 1.5 * d, grip / 2) / 2                       # two cones meeting at mid-grip
    C = kb / (kb + km)
    nu = float(q.get("poisson", 0.29 if m["steel"] else 0.33))
    return {"tube": (m["sy"] / (math.sqrt(3) * p * ro ** 2 / (ro ** 2 - ri ** 2)), nf),                # closed cylinder at the bore: von Mises = sqrt(3) p ro^2 / (ro^2 - ri^2)
            "cap": (m["sy"] / plate_centre_mpa(p, ri, s["bolt_circle_radius_mm"], tc, nu), nf * 0.9999),
            "proof": (600 * As / (1.6 * nom + C * Fb), 1.0), "separation": (nom * 2 / 2.6 / ((1 - C) * Fb), 1.0), "spacing": (2 * math.pi * s["bolt_circle_radius_mm"] / nb / d, 3.0)}


def clamp(s):
    """straight-beam statics of the C: the spine carries F and F (throat + a / 2), the arm F times its own length; thread shear over half the cylinder; screw by T = 0.2 F d, as a twisted and pulled bar and as a pinned column"""
    q, w = s["requirements"], s["screw"]
    a, t, T, F = s["rounded"]["a"], s["rounded"]["t"], float(q["throat_mm"]), float(q["force_n"])
    sy = MAT.MATERIALS[q.get("frame_material", "6061_T6")]["sy"]
    Fh = float(q["hand_torque_nm"]) * 1e3 / (0.2 * w["d"])
    spine = lambda f: sy / (f / (a * t) * (1 + 6 * (T + a / 2) / a))
    arm = lambda f: sy / (6 * f * T / (t * a * a))
    n = float(q.get("n_frame", 2.0))
    r3 = (w["d"] - 1.2269 * w["pitch"]) / 2                                                            # the thread's root: area, polar moment A r^2 / 2, radius of gyration r / 2
    A3, free = math.pi * r3 ** 2, s["jaw_gap_mm"] - s["trim"]["floor"]                                # wound down to the lower jaw: the gap less the floor of the pad
    return {"spine": (spine(F), n), "arm": (arm(F), n), "spine_hand": (spine(Fh), 1.0), "arm_hand": (arm(Fh), 1.0), "force": (Fh, F), "twist": (640 / math.sqrt((Fh / A3) ** 2 + 3 * (Fh * 0.2 * w["d"] * r3 / (A3 * r3 ** 2 / 2)) ** 2), 1.5),
            "bow": (A3 * column_mpa(640, 207e3, 2 * free / r3) / Fh, 2.0),
            "strip": (sy / math.sqrt(3) * math.pi * w["d"] * a / 2 / Fh, 1.5)}


def stage(s):
    """each axis: (mass x accel + process force + 0.004 x weight) through the dry-nut screw plus the rotor's inertia, against the lowest pull-out torque from rest to full speed"""
    q, m = s["requirements"], s["masses_kg"]
    out = {}
    for ax, mass in (("x", m["xcar"] + m["payload"]), ("y", m["xcar"] + m["ycar"] + m["payload"])):
        c, acc = s["chosen"][ax], float(q["accel_mm_s2"])
        lead, pitch = c["lead_mm"], {2.0: 2.0, 4.0: 2.0, 8.0: 2.0}[c["lead_mm"]]
        v = min(float(q["max_speed_mm_s"]), math.sqrt(acc * float(q[f"{ax}_travel_mm"])))
        F = mass * acc / 1e3 + float(q.get("process_force_n", 0)) + 0.004 * mass * 9.80665
        T = screw_torque_nm(F, lead, 8.0 - pitch / 2, 0.23) + V.PULLOUT[c["motor"]].get("rotor_inertia_gcm2", 0.0) * 1e-7 * acc * 2 * math.pi / lead
        rpm = np.linspace(0, v * 60 / lead, 400)
        have = min(V.pullout_nm(c["motor"], r, c["run_current_a"]) for r in rpm)
        out[ax] = (have / T, float(q.get("required_margin", 1.5)))
        out[ax + "_reported"] = (have / T / c["margin_exact"], 0.995)             # the margin the record states is not above the independent one
    return out


def honing_guide(s):
    """the angle at which the roller touches the stone, by bisection on the distance from the roller's centre to the stone line through the edge, for every row of the table"""
    q, c = s["requirements"], s["roller_centre_mm"]
    R, tol = float(q["roller_radius_mm"]), float(q.get("angle_tol_deg", 0.7))
    out = {}
    for deg, P in q["projection_table_mm"].items():
        gap = lambda t: (float(P) - c["ou"]) * math.sin(t) + c["ov"] * math.cos(t) - R
        lo, hi = math.radians(1), math.radians(89)
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if gap(mid) < 0 else (lo, mid)
        out[deg] = (tol - abs(math.degrees(lo) - float(deg)) + 1e-3, 0.0)
    return out


CHECKS = {f.__name__: f for f in (spring, screw_jack, shaft_key, spur_gear, shaft_bearing, pressure_vessel, clamp, stage, honing_guide)}


def check(verb, summary):
    return CHECKS[verb](summary)
