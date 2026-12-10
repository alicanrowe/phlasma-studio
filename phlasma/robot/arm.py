"""Arm family: a three-joint pick-and-place arm (base yaw, shoulder, elbow) on a table, built from cut plates, rectangular tube and
integrated joint actuators. Same method as the gantry and the rover: the spec fixes the job, the engine enumerates every actuator and tube
the parts set holds for each joint, keeps the cheapest set that passes every closed-form check, builds the CAD around it, runs one
whole pick-and-place cycle in MuJoCo with computed-torque control and torque limits, and the judge reads the numbers. No model chooses anything.

Methods and references
  statics        worst pose is the arm stretched out horizontal: torque at a joint = sum of weight x lever arm of everything beyond it
  dynamics       rest-to-rest move of angle D in time t with a 1/3-1/3-1/3 trapezoid: w_pk = 1.5 D / t, a = 4.5 D / t^2 (Craig, Introduction to Robotics, ch. 7);
                 inertia of the stretched arm about each joint = sum m r^2 (links as uniform bars), added to the static torque
  motor sizing   peak torque needs margin 1.3 over static + dynamic; continuous (rated) torque must cover the RMS torque of the cycle; copper loss (T / kt)^2 R
  deflection     links are cantilevers (Roark, case 1 and 3): end load, end moment and own weight; the joint reducers add T / k (torsional stiffness)
  backlash       tip error from each joint's backlash x its distance to the tip, three independent sources combined as root-sum-square
  stress         bending stress at each link root with a dynamic factor of 2.0 against yield / 3 (Gere and Goodno)
  base           overturning moment resisted by four table bolts (tension on the two bolts on the far side)
  cycle          MuJoCo three-joint model, computed-torque control (inverse dynamics + PD), joint torques clipped to the actuator peak
Units: SI inside, mm in CAD."""
import math

import numpy as np

from . import gantry as Gt, parts as P

G = 9.80665
TIP = 0.05                 # payload centre beyond the end of link 2
DLF = 2.0
BASE_BOLT_N = 5000.0       # M6 class 8.8 in tension, with margin for a table top that is not steel
YAW_SWING = math.pi / 2
PLATES_KG = 0.35           # plates and bolts at each joint
GRIP_BASE_KG, GRIP_PER_PAYLOAD = 0.3, 0.15


def derive(spec, knobs=None):
    R = spec["reach_m"]
    pay = spec["payload_kg"]
    cyc = spec["cycle_s"] * (knobs or {}).get("cycle_scale", 1.0)
    L1 = 0.55 * (R - TIP)
    L2 = R - TIP - L1
    h_sh = 0.20                                         # shoulder height above the table
    r_pick, z_pick = 0.90 * R, -h_sh + 0.02
    r_place, z_place = 0.70 * R, -h_sh + 0.02
    t_move, dwell = 0.4 * cyc, 0.1 * cyc
    d = dict(R=R, payload=pay, gripper=GRIP_BASE_KG + GRIP_PER_PAYLOAD * pay, L1=L1, L2=L2, L2e=L2 + TIP, h_sh=h_sh, cycle_s=cyc, t_move=t_move, dwell=dwell,
             positioning_mm=spec["positioning_mm"], swing=YAW_SWING, duty_h=spec["duty_hours_per_day"],
             pick=(r_pick, 0.0, z_pick), place=(r_place, YAW_SWING, z_place))
    qa, qb = ik(d, *d["pick"]), ik(d, *d["place"])
    d["qa"], d["qb"] = qa, qb
    d["dq"] = [abs(qb[i] - qa[i]) for i in range(3)]
    d["m_pl"] = pay + d["gripper"]
    return d


def ik(d, r, yaw, z):
    """tip point (radius from the yaw axis, yaw, height above the shoulder) -> (yaw, shoulder elevation, elbow relative angle), elbow up."""
    L1, L2 = d["L1"], d["L2e"]
    c = (r * r + z * z - L1 * L1 - L2 * L2) / (2 * L1 * L2)
    c = max(-1.0, min(1.0, c))
    a = math.acos(c)
    q3 = -a
    phi1 = math.atan2(z, r) + math.atan2(L2 * math.sin(a), L1 + L2 * c)
    return (yaw, phi1, q3)


def fk(d, q):
    yaw, phi1, q3 = q
    r = d["L1"] * math.cos(phi1) + d["L2e"] * math.cos(phi1 + q3)
    z = d["L1"] * math.sin(phi1) + d["L2e"] * math.sin(phi1 + q3)
    return (r * math.cos(yaw), r * math.sin(yaw), z + d["h_sh"])


def _cant(E, I, L, F, M, w):
    """cantilever end deflection and end slope under end force F, end moment M and uniform load w (N/m)."""
    dfl = F * L ** 3 / (3 * E * I) + M * L ** 2 / (2 * E * I) + w * L ** 4 / (8 * E * I)
    th = F * L ** 2 / (2 * E * I) + M * L / (E * I) + w * L ** 3 / (6 * E * I)
    return dfl, th


def check_one(d, sh, el, ya, p1, p2):
    """one candidate set -> (rows, numbers)."""
    L1, L2, L2e, m_pl = d["L1"], d["L2"], d["L2e"], d["m_pl"]
    m1, m2 = p1["perf"]["mass_kg_m"] * L1, p2["perf"]["mass_kg_m"] * L2
    m_el = el["mass_kg"] + 2 * PLATES_KG                       # elbow actuator and its plates, at the elbow
    m_sh_joint = PLATES_KG                                      # shoulder hub plate, at the shoulder axis (no lever)
    # statics, arm horizontal and stretched out
    T_e = G * (m_pl * L2e + m2 * L2 / 2)
    T_s = G * (m_pl * (L1 + L2e) + m2 * (L1 + L2 / 2) + m_el * L1 + m1 * L1 / 2)
    # inertias about each joint (stretched out)
    I_e = m_pl * L2e ** 2 + m2 * L2 ** 2 / 3
    I_s = I_e + m2 * L1 ** 2 + m2 * L1 * L2 + m_pl * (L1 ** 2 + 2 * L1 * L2e) + m_el * L1 ** 2 + m1 * L1 ** 2 / 3
    I_y = I_s + m_sh_joint * 0.0 + 0.5 * (el["mass_kg"] + sh["mass_kg"]) * 0.01
    t = d["t_move"]
    al = [4.5 * dq / t ** 2 for dq in d["dq"]]                  # yaw, shoulder, elbow
    wpk = [1.5 * dq / t for dq in d["dq"]]
    al_y = 4.5 * d["swing"] / t ** 2
    wpk_y = 1.5 * d["swing"] / t
    Td_y = I_y * al_y
    Td_s = I_s * al[1] + I_e * al[2]
    Td_e = I_e * (al[1] + al[2])
    rpm = lambda w: w * 60 / (2 * math.pi)
    rows = []
    num = dict(L1=L1, L2=L2, m1=m1, m2=m2, T_s=T_s, T_e=T_e, Td_s=Td_s, Td_e=Td_e, Td_y=Td_y, I_s=I_s, I_e=I_e, I_y=I_y)
    for name, a, st, dy, w in (("shoulder", sh, T_s, Td_s, wpk[1]), ("elbow", el, T_e, Td_e, wpk[2]), ("yaw", ya, 0.0, Td_y, wpk_y)):
        pf = a["perf"]
        rms = math.sqrt(st ** 2 + 0.5 * dy ** 2) if name != "yaw" else math.sqrt(0.5 * dy ** 2) + 0.0
        rows += [
            Gt._row(f"{name}_peak_torque", 1.3 * (st + dy), pf["peak_torque_nm"], "<=", "N m", "static + dynamic torque with margin 1.3 vs the actuator peak"),
            Gt._row(f"{name}_rms_torque", 1.1 * rms, pf["rated_torque_nm"], "<=", "N m", "RMS torque of the cycle with margin 1.1 vs the actuator rated (continuous) torque"),
            Gt._row(f"{name}_speed", 1.1 * rpm(w), pf["max_speed_rpm"], "<=", "rpm", "peak joint speed of the move vs actuator maximum"),
        ]
        num[f"rms_{name}"] = rms
    # reach: the stretched arm must pass the farthest point with room to spare
    dist_pick = math.hypot(d["pick"][0], d["pick"][2])
    rows.append(Gt._row("reach_margin", L1 + L2e, 1.05 * dist_pick, ">=", "m", "arm length vs distance from the shoulder to the farthest pick point"))
    # deflection
    E1, I1 = p1["perf"]["e_gpa"] * 1e9, p1["perf"]["ix_mm4"] * 1e-12
    E2, I2 = p2["perf"]["e_gpa"] * 1e9, p2["perf"]["ix_mm4"] * 1e-12
    d2, th2 = _cant(E2, I2, L2e, m_pl * G, 0.0, p2["perf"]["mass_kg_m"] * G)
    F1 = (m_pl + m2 + m_el) * G
    M1 = G * (m_pl * L2e + m2 * L2 / 2)
    d1, th1 = _cant(E1, I1, L1, F1, M1, p1["perf"]["mass_kg_m"] * G)
    tip_link = d1 + th1 * L2e + d2
    tip_joint = T_s / sh["perf"]["torsional_stiffness_nm_rad"] * (L1 + L2e) + T_e / el["perf"]["torsional_stiffness_nm_rad"] * L2e
    tip = (tip_link + tip_joint) * 1e3
    rows.append(Gt._row("tip_deflection", tip, 0.5 * d["positioning_mm"], "<=", "mm", "droop at the payload from link bending and reducer stiffness, arm stretched out"))
    rad = lambda a: a["perf"]["backlash_arcmin"] / 60 * math.pi / 180
    bk = 1e3 * math.sqrt((rad(sh) * (L1 + L2e)) ** 2 + (rad(el) * L2e) ** 2 + (rad(ya) * d["R"]) ** 2)
    rows.append(Gt._row("backlash_at_tip", bk, d["positioning_mm"], "<=", "mm", "root-sum-square of the three joints' backlash x distance to the tip"))
    s1 = DLF * T_s * p1["perf"]["h_mm"] / 2 * 1e-3 / I1 * 1e-6
    s2 = DLF * T_e * p2["perf"]["h_mm"] / 2 * 1e-3 / I2 * 1e-6
    rows += [Gt._row("link1_stress", s1, p1["perf"]["yield_mpa"] / 3.0, "<=", "MPa"), Gt._row("link2_stress", s2, p2["perf"]["yield_mpa"] / 3.0, "<=", "MPa")]
    m_tot = m_pl + m1 + m2 + m_el + sh["mass_kg"] + ya["mass_kg"] + 3 * PLATES_KG + 2.5
    M_ot = DLF * T_s
    bolt = M_ot / (2 * 0.24) + 0.25 * m_tot * G / 4
    rows.append(Gt._row("base_bolt_tension", bolt, BASE_BOLT_N, "<=", "N", "four M6 bolts at +-120 mm; the two on the far side carry the overturning moment"))
    # actuators fit their plates: motor diameter must not exceed the tube height by more than the plates can bridge (sanity, not physics)
    rows.append(Gt._row("elbow_actuator_vs_link", el["perf"]["diameter_mm"], 4.0 * p2["perf"]["h_mm"] + 60, "<=", "mm", "the elbow actuator must be carried by a link of a size that can take its mount"))
    num.update(m_total=m_tot, tip_mm=tip, backlash_mm=bk, bolt_n=bolt, m_el=m_el)
    return rows, num


def design(spec, lib, loads=None, exclude=(), knobs=None):
    lib = {k: v for k, v in lib.items() if k not in exclude}
    d = derive(spec, knobs)
    acts = P.candidates(lib, "actuator", lambda p: p["perf"].get("type") == "joint_actuator" and P.usable(p, ["peak_torque_nm", "rated_torque_nm"]))
    profs = P.candidates(lib, "profile", lambda p: P.usable(p, ["ix_mm4", "mass_kg_m", "h_mm"]) and p["perf"]["geometry"].get("type") == "rect_tube" and 25 <= p["perf"]["h_mm"] <= 100)
    if not (acts and profs):
        return {"feasible": False, "why": ["parts set lacks joint actuators or frame tube"], "derived": d}
    best, near = None, None
    for sh in acts:
        for el in acts:
            if el["perf"]["peak_torque_nm"] > sh["perf"]["peak_torque_nm"]:
                continue                                          # the shoulder carries more than the elbow; never the other way round
            for ya in acts:
                for p1 in profs:
                    for p2 in profs:
                        if p2["price_usd"] > p1["price_usd"] + 1e-9:
                            continue                              # the outer link is never heavier than the inner
                        rows, num = check_one(d, sh, el, ya, p1, p2)
                        nfail = [r for r in rows if not r["pass"]]
                        cost = sh["price_usd"] + el["price_usd"] + ya["price_usd"] + p1["price_usd"] * num["L1"] + p2["price_usd"] * num["L2"] + sum(30 + 5 * x for x in (num["T_s"], num["T_e"], num["T_s"] * 0.1))
                        if not nfail and (best is None or cost < best[0]):
                            best = (cost, sh, el, ya, p1, p2, rows, num)
                        if near is None or len(nfail) < near[0]:
                            near = (len(nfail), nfail)
    if best is None:
        return {"feasible": False, "why": ["no joint actuators and tubes in the parts set pass the checks for this payload, reach, speed and accuracy"] + [f"nearest miss: {r['name']} {r['value']} vs {r['limit']} {r['unit']}" for r in near[1]], "derived": d}
    cost, sh, el, ya, p1, p2, rows, num = best
    brake_nm = {"shoulder": 1.5 * num["T_s"], "elbow": 1.5 * num["T_e"], "yaw": 0.5}
    return {"feasible": True, "derived": d, "structure": {**num, "brake_nm": brake_nm}, "structure_checks": rows, "pick": {"shoulder": sh, "elbow": el, "yaw": ya, "link1": p1, "link2": p2},
            "electronics": {"bus_v": max(a["perf"]["voltage_v"] for a in (sh, el, ya)), "board": None, "psu": None}, "water": None, "drives": {}, "cost_model": cost}


# ------------------------------------------------------------------ sim
def _mjcf(d, st, pk):
    L1, L2, L2e = d["L1"], d["L2"], d["L2e"]
    return f"""<mujoco><option timestep="0.002" gravity="0 0 -9.80665" integrator="implicitfast"/><worldbody>
 <body name="yaw"><joint name="q1" type="hinge" axis="0 0 1" damping="0.05"/>
  <geom type="sphere" size="0.02" mass="{pk['shoulder']['mass_kg'] + 3 * PLATES_KG + 1.0}" pos="0 0 0.08" contype="0" conaffinity="0"/>
  <body name="link1" pos="0 0 {d['h_sh']}"><joint name="q2" type="hinge" axis="0 -1 0" damping="0.05"/>
   <geom type="capsule" fromto="0 0 0 {L1} 0 0" size="0.012" mass="{st['m1']}" contype="0" conaffinity="0"/>
   <geom type="sphere" size="0.02" pos="{L1} 0 0" mass="{st['m_el']}" contype="0" conaffinity="0"/>
   <body name="link2" pos="{L1} 0 0"><joint name="q3" type="hinge" axis="0 -1 0" damping="0.05"/>
    <geom type="capsule" fromto="0 0 0 {L2} 0 0" size="0.012" mass="{st['m2']}" contype="0" conaffinity="0"/>
    <geom type="sphere" size="0.02" pos="{L2e} 0 0" mass="{d['m_pl']}" contype="0" conaffinity="0"/>
    <site name="tip" pos="{L2e} 0 0" size="0.01"/>
   </body></body></body></worldbody></mujoco>"""


def _trap(s):
    """normalised rest-to-rest 1/3-1/3-1/3 trapezoid: position, velocity, acceleration (units of D, D/t, D/t^2) at s in [0, 1]."""
    if s <= 0:
        return 0.0, 0.0, 0.0
    if s >= 1:
        return 1.0, 0.0, 0.0
    a = 4.5
    if s < 1 / 3:
        return 0.5 * a * s * s, a * s, a
    if s < 2 / 3:
        return 0.5 * a / 9 + 1.5 * (s - 1 / 3), 1.5, 0.0
    u = s - 2 / 3
    return 0.5 * a / 9 + 1.5 / 3 + 1.5 * u - 0.5 * a * u * u, 1.5 - a * u, -a


def run_sim(design, spec):
    """one full cycle: dwell, move pick -> place, dwell, move back. Computed-torque control with torques clipped to each actuator's peak."""
    import mujoco
    d, st, pk = design["derived"], design["structure"], design["pick"]
    model = mujoco.MjModel.from_xml_string(_mjcf(d, st, pk))
    data = mujoco.MjData(model)
    dt = model.opt.timestep
    qa, qb = np.array(d["qa"]), np.array(d["qb"])
    data.qpos[:] = qa
    mujoco.mj_forward(model, data)
    tip_id = model.site("tip").id
    start_err = float(np.linalg.norm(data.site_xpos[tip_id] - np.array(fk(d, qa)))) * 1e3
    acts = [pk["yaw"]["perf"], pk["shoulder"]["perf"], pk["elbow"]["perf"]]
    peak = np.array([a["peak_torque_nm"] for a in acts])
    rated = np.array([a["rated_torque_nm"] for a in acts])
    kt = np.array([a["kt_nm_per_a"] for a in acts])
    Rr = np.array([a["phase_resistance_ohm"] for a in acts])
    eta = np.array([a["efficiency"] for a in acts])
    tm, dw = d["t_move"], d["dwell"]
    segs = [("hold", dw, qa, qa), ("move", tm, qa, qb), ("hold", dw, qb, qb), ("move", tm, qb, qa)]
    Kp, Kd = 1600.0, 72.0
    t = 0.0
    sq, E, p_pk = np.zeros(3), 0.0, 0.0
    ratio = np.zeros(3)
    err_max = settle = 0.0
    n = 0
    trace = []
    for kind, dur, q0, q1 in segs:
        steps = int(round(dur / dt))
        for i in range(steps):
            s = (i + 0.5) / steps
            p, v, a = _trap(s) if kind == "move" else (0.0, 0.0, 0.0)
            dq = q1 - q0
            qr, vr, ar = q0 + p * dq, v * dq / dur, a * dq / dur ** 2
            e, ed = qr - data.qpos, vr - data.qvel
            data.qacc[:] = ar + Kp * e + Kd * ed
            mujoco.mj_inverse(model, data)
            tau = np.array(data.qfrc_inverse)
            ratio = np.maximum(ratio, np.abs(tau) / peak)
            tau = np.clip(tau, -peak, peak)
            data.qfrc_applied[:] = tau
            mujoco.mj_step(model, data)
            t += dt
            moving = kind == "move"
            if moving:
                pw = (tau / kt) ** 2 * Rr + np.maximum(tau * data.qvel, 0.0) / eta           # copper loss + mechanical power through the reducer losses
                P_el = float(pw.sum())
                E += P_el * dt
                p_pk = max(p_pk, P_el)
            sq += tau ** 2
            n += 1
            tipx = data.site_xpos[tip_id]
            mujoco.mj_kinematics(model, data)
            ref = np.array(fk(d, qr))
            err_max = max(err_max, float(np.linalg.norm(data.site_xpos[tip_id] - ref)) * 1e3)
            if int(t / 0.1) != int((t - dt) / 0.1):
                trace.append([round(t, 2), *[round(float(x), 3) for x in data.qpos], *[round(float(x), 2) for x in tau]])
        if kind == "hold":
            mujoco.mj_forward(model, data)
            settle = max(settle, float(np.linalg.norm(data.site_xpos[tip_id] - np.array(fk(d, q1)))) * 1e3)
    rms = np.sqrt(sq / n)
    names = ("yaw", "shoulder", "elbow")
    return {"duration_s": t, "work_s": 2 * tm, "cycle_energy_wh": E / 3600.0, "peak_electric_w": p_pk, "start_pose_error_mm": start_err, "tip_error_max_mm": err_max, "settle_error_mm": settle,
            "torque_ratio_max": {n_: float(r) for n_, r in zip(names, ratio)}, "torque_rms": {n_: float(r) for n_, r in zip(names, rms)}, "rated": {n_: float(r) for n_, r in zip(names, rated)},
            "trace": trace, "final_pose_error_mm": float(np.linalg.norm(data.site_xpos[tip_id] - np.array(fk(d, qa)))) * 1e3}


def loads_from(design, sim, spec, lib):
    d = design["derived"]
    cycles = 3600.0 / d["cycle_s"] * d["duty_h"]
    e_run = sim["cycle_energy_wh"] * cycles
    return {"e_run_wh": e_run, "e_day_wh": e_run + 10.0 * d["duty_h"], "p_peak_w": max(1.2 * sim["peak_electric_w"], 50.0), "hours_per_day": d["duty_h"], "board_idle_w": 10.0, "cycles_per_day": cycles}


def energy_for(design, spec, loads, lib):
    """an arm is mains powered: the only energy part is a supply for the bus voltage that covers the peak draw."""
    V = design["electronics"]["bus_v"]
    need = loads["p_peak_w"] * 1.2 + 30.0
    c = P.candidates(lib, "psu", lambda p: p["perf"]["voltage_v"] >= V - 1e-9 and p["perf"]["power_w"] >= need)
    psu = c[0] if c else P.custom("psu", {"voltage_v": V, "power_w": need}, "no supply in the parts set carries this arm")
    return {"source": "mains", "note": "plugged in; no battery", "psu": psu, "bus_v": V, "need_w": need}


# ------------------------------------------------------------------ CAD
def build_cad(design, spec):
    from build123d import Box, Cylinder, Pos, Rot
    from shapely.geometry import Point
    from phlasma.cad.part import Model, frame
    from . import cad as C
    d, st, pk = design["derived"], design["structure"], design["pick"]
    sh, el, ya, p1, p2 = (pk[k] for k in ("shoulder", "elbow", "yaw", "link1", "link2"))
    L1, L2 = d["L1"] * 1000, d["L2"] * 1000
    t = C.T_PLATE
    m = Model("arm_pick_place", "mm", "robot", sheet={"w": 2440.0, "h": 1220.0, "margin": 8.0, "thick": t})
    info = {"custom": [], "lengths_mm": {}, "printed": [], "notes": [], "cuts": {}}
    PL = "waterjet or laser, 6061, 3/16 in"
    sp, ep, yp = sh["perf"], el["perf"], ya["perf"]
    Ds, Ls, De, Le, Dy, Ly = sp["diameter_mm"], sp["length_mm"], ep["diameter_mm"], ep["length_mm"], yp["diameter_mm"], yp["length_mm"]
    tw, th_ = p1["perf"]["w_mm"], p1["perf"]["h_mm"]
    tw2, th2 = p2["perf"]["w_mm"], p2["perf"]["h_mm"]
    tt1, tt2 = p1["perf"]["geometry"]["t"], p2["perf"]["geometry"]["t"]
    HB = C.HOLE_M5

    def circle_holes(poly, cx, cy, a):
        bc = a["perf"]["bolt_circle_mm"]
        pts = [(cx + bc / 2 * math.cos(k * math.pi / 4 + math.pi / 4), cy + bc / 2 * math.sin(k * math.pi / 4 + math.pi / 4)) for k in (0, 2, 4, 6)]
        poly = C._holes(poly, pts, HB)
        return poly.difference(Point(cx, cy).buffer(a["perf"]["pilot_d_mm"] / 2 + 0.5, 48))

    def tube(name, ex, ey, ez, c, prof, tt):
        ln = max(ex, ey, ez)
        inner = Box(ex - 2 * tt if ex != ln else ex + 2, ey - 2 * tt if ey != ln else ey + 2, ez - 2 * tt if ez != ln else ez + 2)
        m.solid(name, Pos(*c) * (Box(ex, ey, ez) - inner), "aluminium", "bought", profile=prof["id"])

    def plate_xz(name, poly, y0):
        m.plate(name, poly, frame((1, 0, 0), (0, 0, 1), (0, 1, 0), (0, y0, 0)), t, material="aluminium", grain="u", process=PL, custom=True)

    # --- base: plate on the table, yaw actuator, turntable plate
    Bw = max(300.0, Dy + 120.0)
    base = C._rect(-Bw / 2, -Bw / 2, Bw / 2, Bw / 2, r=15)
    base = circle_holes(base, 0.0, 0.0, ya)
    base = C._holes(base, [(sx * 120.0, sy * 120.0) for sx in (-1, 1) for sy in (-1, 1)], 6.6)
    m.plate("base_plate", base, frame((1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, 0)), t, material="aluminium", grain="u", process=PL, custom=True)
    m.solid("yaw_actuator", Pos(0, 0, t + Ly / 2) * Cylinder(Dy / 2, Ly), "steel", "bought", part=ya["id"])
    z0 = t + Ly
    bh = Ds / 2 + 25.0
    yh = Ls / 2 + t + 25.0
    turn = C._rect(-max(bh, Dy / 2 + 5), -max(yh, Dy / 2 + 5), max(bh, Dy / 2 + 5), max(yh, Dy / 2 + 5), r=10)
    turn = circle_holes(turn, 0.0, 0.0, ya)
    m.plate("turntable_plate", turn, frame((1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, z0)), t, material="aluminium", grain="u", process=PL, custom=True)
    # --- shoulder: actuator between two bracket plates standing on the turntable
    hw = Ds / 2 + 18.0
    z_sh = z0 + t + hw + 2.0                         # the hub plate (half height hw) must clear the turntable
    m.solid("shoulder_actuator", Pos(0, 0, z_sh) * Rot(90, 0, 0) * Cylinder(Ds / 2, Ls), "steel", "bought", part=sh["id"])
    zt = z_sh + Ds / 2 + 15.0
    for nm, y0 in (("shoulder_bracket_A", -Ls / 2 - t), ("shoulder_bracket_B", Ls / 2)):
        poly = C._rect(-bh, z0 + t, bh, zt, r=8)
        poly = circle_holes(poly, 0.0, z_sh, sh)
        plate_xz(nm, poly, y0)
    # --- link 1: hub plate on the actuator output (+y side), tube bolted to its outer face
    y_h1 = Ls / 2 + t + 1.0
    hub1 = C._rect(-hw, z_sh - hw, hw, z_sh + hw, r=8)
    hub1 = circle_holes(hub1, 0.0, z_sh, sh)
    hub1 = C._holes(hub1, [(hw - 9.0, z_sh - 12.0), (hw - 9.0, z_sh + 12.0)], HB)
    plate_xz("link1_hub", hub1, y_h1)
    y_l1 = y_h1 + t + tw / 2
    tube("link1_tube", L1, tw, th_, (L1 / 2, y_l1, z_sh), p1, tt1)
    # --- elbow: mount plate on the tube's outer face, actuator, hub plate, link 2
    ew = De / 2 + 18.0
    y_m = y_l1 + tw / 2
    mount = C._rect(L1 - ew, z_sh - ew, L1 + ew, z_sh + ew, r=8)
    mount = circle_holes(mount, L1, z_sh, el)
    mount = C._holes(mount, [(L1 - (De / 2 + 9.0), z_sh - 12.0), (L1 - (De / 2 + 9.0), z_sh + 12.0)], HB)
    plate_xz("elbow_mount", mount, y_m)
    y_e0 = y_m + t
    m.solid("elbow_actuator", Pos(L1, y_e0 + Le / 2, z_sh) * Rot(90, 0, 0) * Cylinder(De / 2, Le), "steel", "bought", part=el["id"])
    y_h2 = y_e0 + Le + 1.0
    hub2 = C._rect(L1 - ew, z_sh - ew, L1 + ew, z_sh + ew, r=8)
    hub2 = circle_holes(hub2, L1, z_sh, el)
    hub2 = C._holes(hub2, [(L1 + (De / 2 + 9.0), z_sh - 12.0), (L1 + (De / 2 + 9.0), z_sh + 12.0)], HB)
    plate_xz("link2_hub", hub2, y_h2)
    y_l2 = y_h2 + t + tw2 / 2
    tube("link2_tube", L2, tw2, th2, (L1 + L2 / 2, y_l2, z_sh), p2, tt2)
    # --- gripper mount plate and the payload envelope
    gy, gz = max(tw2 / 2 + 12.0, 24.0), max(th2 / 2 + 12.0, 24.0)
    gp = C._rect(y_l2 - gy, z_sh - gz, y_l2 + gy, z_sh + gz, r=6)
    gp = C._holes(gp, [(y_l2 + sy * 15.0, z_sh + sz * 15.0) for sy in (-1, 1) for sz in (-1, 1)], HB)
    m.plate("gripper_plate", gp, frame((0, 1, 0), (0, 0, 1), (1, 0, 0), (L1 + L2, 0, 0)), t, material="aluminium", grain="u", process=PL, custom=True)
    m.solid("gripper_and_payload", Pos(L1 + L2 + t + 45.0, y_l2, z_sh) * Box(90, 80, 70), "steel", "bought", part="gripper and payload envelope")
    m.solid("controller_box", Pos(-Bw / 2 - 110.0, 0, 60.0) * Box(160, 220, 120), "steel", "bought", part="supply + controller enclosure")
    info["lengths_mm"].update({"link1": L1, "link2": L2})
    info["geometry"] = dict(z_sh=z_sh, y_l1=y_l1, y_l2=y_l2, Bw=Bw)
    info["custom"] = [p.name for p in m.parts if p.meta.get("custom")]
    info["notes"].append("CAD is the arm stretched out along +X (neutral pose); bought parts are envelopes of their real outside dimensions; the vendor drawing wins over the envelope")
    return m, info


# ------------------------------------------------------------------ judge
def judge_rows(design, spec, model, info, sim, energy, bom):
    from phlasma.cad import checks as Ck
    from . import judge as Jd
    d = design["derived"]
    rows = [dict(r, group="arm", source="closed form (Craig; Roark; Gere and Goodno)") for r in design["structure_checks"]]
    src = "MuJoCo cycle, computed-torque control"
    for j in ("yaw", "shoulder", "elbow"):
        rows.append(dict(Gt._row(f"sim_{j}_torque_vs_peak", sim["torque_ratio_max"][j], 1.0, "<=", "ratio", "torque the cycle asks of the joint / actuator peak (worst moment)"), group="sim", source=src))
        rows.append(dict(Gt._row(f"sim_{j}_rms_vs_rated", 1.1 * sim["torque_rms"][j], sim["rated"][j], "<=", "N m", "RMS torque over the whole cycle (margin 1.1) vs rated torque"), group="sim", source=src))
    rows += [
        dict(Gt._row("sim_path_error", sim["tip_error_max_mm"], d["positioning_mm"], "<=", "mm", "largest distance between the tip and its planned path"), group="sim", source=src),
        dict(Gt._row("sim_settle_error", sim["settle_error_mm"], 0.2 * d["positioning_mm"], "<=", "mm", "tip error at the end of each pause"), group="sim", source=src),
        dict(Gt._row("sim_kinematics_agree", sim["start_pose_error_mm"], 0.1, "<=", "mm", "forward kinematics used by the controller vs the simulated tip at the start pose"), group="sim", source=src),
        dict(Gt._row("sim_cycle_returns", sim["final_pose_error_mm"], 0.2 * d["positioning_mm"], "<=", "mm", "tip back at the pick point after a full cycle"), group="sim", source=src),
    ]
    ifr = Ck.interference(model)
    rows.append(dict(Gt._row("no_part_clashes", len(ifr["overlaps"]), 0, "<=", "overlaps"), group="geometry", source="exact solid overlap"))
    prow, proc = Jd.plate_checks(model, spec, (1220.0, 2440.0))
    rows += [dict(r, group="manufacturing", source=f"{proc} minimum features") for r in prow]
    rows.append(dict(Gt._row("unresolved_custom_parts", len(bom["custom_unresolved"]), 0, "<=", "parts"), group="parts", source="data set"))
    if spec.get("budget_usd"):
        rows.append(dict(Gt._row("budget", bom["total_usd_range"][1], spec["budget_usd"], "<=", "USD"), group="cost", source="BOM estimate"))
    return rows


# ------------------------------------------------------------------ BOM
def bom_build(design, spec, lib, model, info, energy):
    from collections import Counter
    from . import bom as Bom
    pk, st, d = design["pick"], design["structure"], design["derived"]
    L = info["lengths_mm"]
    lines = []
    for k, j in (("link1", "link 1"), ("link2", "link 2")):
        lines.append(Bom._line(f"{j} tube {pk[k]['id']}", L[k] / 1000 * 1.05, "m", pk[k], "cut to length, deburr"))
    for k, j in (("shoulder", "shoulder"), ("elbow", "elbow"), ("yaw", "base yaw")):
        un = pk[k]["perf"].get("unchecked")
        lines.append(Bom._line(f"{j} joint actuator {pk[k]['id']}", 1, "pcs", pk[k], "motor, reducer, encoder and driver in one housing" + (f"; NOT on the vendor page, estimated: {', '.join(un)}; confirm before ordering" if un else "")))
    for j, nm in (("shoulder", st["brake_nm"]["shoulder"]), ("elbow", st["brake_nm"]["elbow"]), ("yaw", st["brake_nm"]["yaw"])):
        lines.append(Bom._line(f"{j} holding brake, at least {nm:.0f} N m", 1, "pcs", None, "holds the arm when power is off or the emergency stop is pressed", 30.0 + 5.0 * nm, "hardware"))
    lines.append(Bom._line(f"gripper for {d['payload']:g} kg", 1, "pcs", None, f"about {d['gripper']:.1f} kg including fingers; sized to your object", 120.0 + 40.0 * d["payload"], "hardware"))
    lines.append(Bom._line("motion controller with CAN bus interface", 1, "pcs", None, "runs the control software, talks to the three actuators", 90.0, "hardware"))
    lines.append(Bom._line("emergency stop and contactor", 1, "set", None, "cuts actuator power and drops the brakes", 45.0, "hardware"))
    lines.append(Bom._line("wire, connectors, cable ties", 1, "set", None, price_each=40.0, kind="hardware"))
    psu = energy["psu"]
    lines.append(Bom._line(f"power supply {psu['id']}", 1, "pcs", psu, f"{energy['bus_v']:g} V, covers {energy['need_w']:.0f} W peak with margin"))
    h = Bom.holes_by_diameter(model)
    m5 = sum(n for dia, n in h.items() if 5.0 <= dia <= 7.0 and dia < 6.0)
    lines.append(Bom._line("M5 x 20 bolts, nylon-lock nuts, washers", m5 + 8, "pcs", None, price_each=0.22, kind="hardware"))
    lines.append(Bom._line("M6 x 30 table bolts and nuts", 4, "pcs", None, "four holes at +-120 mm in the base plate", 0.6, "hardware"))
    lines.append(Bom._line("thread locker", 1, "pcs", None, price_each=4.0, kind="hardware"))
    fab = []
    for p in model.parts:
        if p.kind == "plate" and p.meta.get("custom") is True:
            lo, hi = Bom.plate_cost_range(p)
            fab.append({"item": f"{p.name}: 6061 aluminium 4.76 mm, {p.meta.get('process')}", "qty": 1, "unit": "pcs", "kind": "custom", "file": f"cad/dxf/{p.name}.dxf", "price_each_usd": None,
                        "total_usd_range": [round(lo, 2), round(hi, 2)], "note": "estimate from area; get a quote", "confidence": "class-typical", "source": "area-based estimate", "custom": True, "part_id": p.name, "vendor": None})
    bought = [x for x in lines if x["total_usd_range"]]
    lo = sum(x["total_usd_range"][0] for x in bought) + sum(f["total_usd_range"][0] for f in fab)
    hi = sum(x["total_usd_range"][1] for x in bought) + sum(f["total_usd_range"][1] for f in fab)
    return {"bought": lines, "custom": fab, "total_usd_range": [round(lo), round(hi)], "unpriced": [x["item"] for x in lines if not x["total_usd_range"]],
            "confidence_counts": dict(Counter(x["confidence"] for x in lines)), "vendor_checked_lines": sum(1 for x in lines if x["confidence"] == "vendor-checked"), "lines": len(lines),
            "custom_unresolved": [x["item"] for x in lines if x.get("custom")]}


# ------------------------------------------------------------------ control and guide
RUNTIME = r'''#!/usr/bin/env python3
"""Stand-alone controller for the PHLASMA pick-and-place arm. Standard library only.
  python3 controller.py --dry-run     plan route.json: inverse kinematics, joint speeds, cycle time; refuse a point the arm cannot reach
  python3 controller.py --port ...    run: send joint angles to the actuators (replace send_joints() for your CAN interface)
Joint angles: yaw about the vertical axis, shoulder elevation above horizontal, elbow angle relative to link 1 (negative = bent down)."""
import argparse, json, math, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
def load():
    return json.load(open(os.path.join(HERE, "config.json"))), json.load(open(os.path.join(HERE, "route.json")))
def ik(cfg, r, yaw, z):
    L1, L2 = cfg["link1_m"], cfg["link2_m"] + cfg["tip_m"]
    c = (r * r + z * z - L1 * L1 - L2 * L2) / (2 * L1 * L2)
    if abs(c) > 1.0 - 1e-9:
        return None
    a = math.acos(c)
    return (yaw, math.atan2(z, r) + math.atan2(L2 * math.sin(a), L1 + L2 * c), -a)
def plan(cfg, route):
    t = 0.0
    errors, moves = [], []
    prev = None
    for n, p in enumerate(route["points"], 1):
        q = ik(cfg, p["radius_m"], p["yaw_rad"], p["z_m"])
        if q is None:
            errors.append(f"point {n}: out of reach")
            continue
        if prev is not None:
            T = p["move_s"]
            rpm = [1.5 * abs(q[i] - prev[i]) / T * 60 / (2 * math.pi) for i in range(3)]
            for name, v, lim in zip(("yaw", "shoulder", "elbow"), rpm, cfg["max_rpm"]):
                if v > lim + 1e-9:
                    errors.append(f"move {n}: {name} needs {v:.0f} rpm, actuator allows {lim:.0f}")
            t += T
            moves.append({"to": n, "seconds": T, "peak_rpm": [round(x, 1) for x in rpm]})
        t += p.get("dwell_s", 0.0)
        prev = q
    return {"time_s": t, "moves": moves, "errors": errors}
def send_joints(port, q):
    raise SystemExit("send_joints(): connect your CAN interface here")
def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--port")
    a = ap.parse_args()
    cfg, route = load()
    est = plan(cfg, route)
    print(json.dumps(est, indent=1))
    if est["errors"]:
        sys.exit("refusing: the route is outside what the arm was judged for")
    if not a.dry_run and a.port:
        for p in route["points"]:
            send_joints(a.port, ik(cfg, p["radius_m"], p["yaw_rad"], p["z_m"]))
if __name__ == "__main__":
    main()
'''


def control_write(design, spec, sim, folder):
    import json
    import os
    d, pk = design["derived"], design["pick"]
    cfg = {"name": "arm_pick_place", "link1_m": d["L1"], "link2_m": d["L2"], "tip_m": TIP, "payload_kg": d["payload"], "max_rpm": [pk[k]["perf"]["max_speed_rpm"] for k in ("yaw", "shoulder", "elbow")],
           "peak_torque_nm": [pk[k]["perf"]["peak_torque_nm"] for k in ("yaw", "shoulder", "elbow")], "voltage_v": design["electronics"]["bus_v"],
           "note": "release the brakes only with the emergency stop circuit closed; first moves at 20 % speed"}
    pa, pb = d["pick"], d["place"]
    route = {"points": [{"radius_m": pa[0], "yaw_rad": pa[1], "z_m": pa[2], "dwell_s": d["dwell"], "move_s": 0.0},
                        {"radius_m": pb[0], "yaw_rad": pb[1], "z_m": pb[2], "dwell_s": d["dwell"], "move_s": d["t_move"]},
                        {"radius_m": pa[0], "yaw_rad": pa[1], "z_m": pa[2], "dwell_s": 0.0, "move_s": d["t_move"]}]}
    os.makedirs(folder, exist_ok=True)
    files = {}
    for name, txt in (("config.json", json.dumps(cfg, indent=1)), ("route.json", json.dumps(route, indent=1)), ("controller.py", RUNTIME)):
        f = os.path.join(folder, name)
        open(f, "w").write(txt)
        files[name] = f
    return cfg, files


def guide_steps(design, spec, info, bom, cfg, sim):
    d, pk = design["derived"], design["pick"]
    L = info["lengths_mm"]
    S = []

    def add(title, hours, do, check, warn=None):
        S.append({"title": title, "hours": hours, "do": do, "check": check, "parts": [], "warn": warn})
    add("Get the parts", (1, 3), [f"Order everything in bom.csv ({len(bom['bought'])} bought lines; check each part at its vendor before paying).", "Send the DXF files in cad/dxf/nested to a waterjet or laser service in 3/16 in (4.76 mm) 6061 aluminium.",
                                   f"Cut the tubes: link 1 {L['link1']:.0f} mm and link 2 {L['link2']:.0f} mm. Deburr."], "Measure every cut: within 1 mm.")
    add("Base and turntable", (1, 2), [f"Bolt the {pk['yaw']['id']} actuator to the base plate (4 bolts on its bolt circle), then the turntable plate to its output.",
                                       "Bolt the base plate to a rigid table with four M6 bolts. A wobbling table lowers accuracy more than any part of the arm."], "Turn the turntable by hand: it moves smoothly and the base does not shift.")
    add("Shoulder", (1, 2), [f"Stand the two shoulder brackets on the turntable, put the {pk['shoulder']['id']} actuator between them and bolt it on both sides.", "Fit the shoulder holding brake."],
        "The actuator housing is fixed to the brackets and only its output turns.", "Support the link before you release any brake: a stretched-out arm drops fast.")
    add("Link 1 and the elbow", (1, 3), ["Bolt link 1 to its hub plate, then the hub plate to the shoulder output. Bolt the elbow mount plate on link 1's far end, the elbow actuator onto it, and fit the elbow brake.",
                                         f"Bolt link 2 to its hub plate and the hub plate to the elbow output. Link 2 is {L['link2']:.0f} mm."], "With the brakes on, push the end of the arm: no play except what the actuators have.")
    add("Gripper and wiring", (2, 4), [f"Bolt a gripper for {d['payload']:g} kg to the gripper plate. Wire: supply to emergency stop and contactor to the three actuators and brakes; CAN controller to the actuators.", "Set each actuator's torque limit to its rated value for the first runs."],
        "Meter every wire to its place before power. The emergency stop must cut actuator power and drop all three brakes.", "Mains voltage and a heavy arm: have someone who wires mains check the supply side.")
    add("Load the control software", (0.5, 1.5), ["Copy control/ to the controller. Run: python3 controller.py --dry-run.", f"It should list 0 errors and about {sim['duration_s']:.1f} s for the full pick-and-place cycle."], "The dry-run time matches the cycle time in this guide within a few percent.")
    add("First moves", (1, 3), ["With no payload and the area clear, move each joint by hand-commanded jogs at 20 % speed. Check each joint turns the way the controller says.", f"Run the route at 20 %, then 50 %, then full speed, empty; then with half the load ({d['payload'] / 2:g} kg); then full load ({d['payload']:g} kg)."],
        f"Anything beyond {d['payload']:g} kg or {d['R']:g} m reach is outside what this design was judged for.", "Keep everyone out of the arm's reach on the first runs.")
    add("Keep it working", (0, 0), ["Monthly: check every bolt, wipe the tubes, look at cables at the joints.", "Log the cycle time; a rise means a joint is running hot or a brake is dragging."], "Actuator temperatures stay within the vendor limit.")
    return S
