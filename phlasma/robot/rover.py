"""Rover family: a four-wheel skid-steer cart that carries a load along rows, over slopes, on a day's battery.
Same method as the gantry: the spec fixes the job, the engine enumerates every wheel, gearmotor and frame tube the parts set holds,
keeps the cheapest set that passes every closed-form check, builds the CAD around it, runs the drive cycle in MuJoCo, and the judge
reads the numbers. No model chooses anything.

Methods and references
  rolling resistance   Crr(soil) scaled by (D / 0.4 m)^-0.4: larger wheels sink less (Wong, Theory of Ground Vehicles, ch. 1; Bekker 1969). Class-typical soil data below.
  traction             mu N >= 1.25 F on the driven wheels (Coulomb, soil mu from Wong table 2.1 class values)
  skid steering        pivot turn needs a turning moment M = mu_t m g L / 4 against the scrub of the contact patches (Wong ch. 7 for uniform contact)
  stability            static tip angles atan(B / 2 h) sideways and atan(L / 2 h) fore-aft against slope with safety 1.5
  frame                two side rails, simply supported at the axles, UDL from the sprung mass with a dynamic factor 2.5 (Gere and Goodno)
  drive cycle          1-DOF MuJoCo model along the route, gravity tilted per slope segment, force clipped to the motor curves and to traction
Units: SI inside, mm in CAD names."""
import math

import numpy as np

from . import gantry as Gt, parts as P

G = 9.80665
SOIL = {   # class-typical, from published ranges for agricultural soils; replace with measured values for a site
    "firm": dict(crr=0.05, mu=0.60, mu_turn=0.50),
    "tilled": dict(crr=0.12, mu=0.45, mu_turn=0.60),
    "soft": dict(crr=0.20, mu=0.30, mu_turn=0.70),
}
TASK = {"haul": dict(extra_kg=0.0), "scout": dict(extra_kg=0.0)}
DLF = 2.5
ETA_FINAL = 0.95
LOOP_M = 200.0


def crr(soil, D_m):
    return SOIL[soil]["crr"] * (0.4 / D_m) ** 0.4


def derive(spec, knobs=None):
    k = knobs or {}
    sl = spec["slope_pct"] / 100.0
    side = spec["side_slope_pct"] / 100.0
    return dict(payload=spec["payload_kg"], slope=sl, theta=math.atan(sl), side_theta=math.atan(side), soil=spec["soil"], v=spec["speed_ms"] * k.get("v_scale", 1.0),
                a=0.3, width_max=spec["row_width_m"] - 0.15, dist_day=spec["distance_per_day_m"], hours=spec["distance_per_day_m"] / max(spec["speed_ms"], 0.05) / 3600.0,
                L=0.80, deck_len=0.95, accuracy_mm=100.0, k=k)


def frame_mass(profile, L, B):
    return profile["perf"]["mass_kg_m"] * (2 * (L + 0.3) + 2 * (B - 0.1)) + 4.0          # rails, cross members, deck plate and brackets


def check_one(d, wheel, motor, prof, lib, m_batt, m_elec=3.0):
    """one candidate set -> (rows, numbers). Mass is closed by the caller (battery depends on energy depends on mass)."""
    ww, D = wheel["perf"]["width_mm"] * 1e-3, wheel["perf"]["diameter_mm"] * 1e-3
    r = D / 2
    B = d["width_max"] - ww
    L = d["L"]
    mm = motor["perf"]
    m_frame = frame_mass(prof, L, B)
    m_total = d["payload"] + m_frame + 4 * wheel["mass_kg"] + 4 * motor["mass_kg"] + m_batt + m_elec
    th, v = d["theta"], d["v"]
    c = crr(d["soil"], D)
    soil = SOIL[d["soil"]]
    F = m_total * G * (math.sin(th) + c * math.cos(th)) + m_total * d["a"]
    T_req = F * r / (4 * ETA_FINAL)
    rpm = v / (2 * math.pi * r) * 60
    T_av = P.torque_at(motor, rpm)
    T_stall = P.torque_at(motor, 0.0)
    F_side = 2 * T_stall * ETA_FINAL / r
    M_turn_avail = F_side * B
    M_turn_req = soil["mu_turn"] * m_total * G * L / 4
    h_cg = r + 0.30
    hold_req = 1.3 * m_total * G * math.sin(th) * r / (4 * ETA_FINAL)
    # frame rails
    sprung = m_total - 4 * wheel["mass_kg"] - 4 * motor["mass_kg"]
    w = sprung * G * DLF / (2 * L)
    E = prof["perf"]["e_gpa"] * 1e9
    I = prof["perf"]["ix_mm4"] * 1e-12
    dfl, M = Gt.beam_mid_load(E, I, L, 0.0, w)
    sigma = M * prof["perf"]["h_mm"] / 2 * 1e-3 / I
    rows = [
        Gt._row("traction", F * 1.25, soil["mu"] * m_total * G * math.cos(th), "<=", "N", "force on the slope with safety 1.25 against what the soil can give"),
        Gt._row("motor_torque_margin", T_av, 1.5 * T_req, ">=", "N m", f"output torque at {rpm:.0f} rpm on the datasheet curve vs needed with margin 1.5"),
        Gt._row("pivot_turn", M_turn_avail, 1.2 * M_turn_req, ">=", "N m", "skid-steer turning moment vs scrub of the contact patches"),
        Gt._row("hold_on_slope", mm.get("holding_torque_nm", 0.0), hold_req, ">=", "N m", "holding torque per wheel (brake or self-locking gearbox)"),
        Gt._row("side_tip", math.atan(B / (2 * h_cg)), 1.5 * d["side_theta"], ">=", "rad", "static lateral tip angle"),
        Gt._row("fore_aft_tip", math.atan(L / 2 / h_cg), 1.5 * th, ">=", "rad", "static tip angle on the steepest grade"),
        Gt._row("wheel_load", 2.0 * m_total * G / 4, wheel["perf"]["load_n"], "<=", "N", "static share x2 for bumps"),
        Gt._row("frame_deflection", dfl * 1e3, L * 1e3 / 500, "<=", "mm"),
        Gt._row("frame_stress", sigma * 1e-6, prof["perf"]["yield_mpa"] / 3.0, "<=", "MPa"),
        Gt._row("motors_fit_in_track", 2 * (mm["length_mm"] + 20) * 1e-3 + 0.10, B, "<=", "m", "two inboard motors on one axle must not meet"),
        Gt._row("vehicle_width", B + ww, d["width_max"] + 1e-9, "<=", "m"),
    ]
    num = dict(m_total=m_total, m_frame=m_frame, B=B, L=L, r=r, F_n=F, T_req=T_req, T_avail=T_av, rpm=rpm, crr=c, h_cg=h_cg, w_nm=w, sprung_kg=sprung)
    return rows, num


def pick_drive_energy(spec, d, lib, wheel, motor, prof):
    """close the mass loop: battery mass depends on the day's energy, which depends on mass."""
    m_batt = 8.0
    for _ in range(6):
        rows, num = check_one(d, wheel, motor, prof, lib, m_batt)
        F_flat = num["m_total"] * G * num["crr"]
        F_up = num["m_total"] * G * (math.sin(d["theta"]) + num["crr"] * math.cos(d["theta"]))
        e_mech = d["dist_day"] * (0.5 * F_flat + 0.25 * F_up)            # half flat, a quarter up, a quarter down with no regeneration credit
        e_wh = e_mech / (motor["perf"].get("efficiency", 0.7) * ETA_FINAL) / 3600.0 + 8.0 * d["hours"]
        p_pk = 4 * motor["perf"]["rated_w"] * 1.0
        energy = Gt.pick_energy(spec, {"e_day_wh": e_wh, "p_peak_w": p_pk}, lib) if spec["power"]["source"] == "solar" else None
        if energy is None or not energy.get("battery"):
            lib_b = P.of_kind(lib, "battery")
            b = min(lib_b, key=lambda x: x["perf"]["price_usd_per_kwh"])
            wh = e_wh * max(1.0, spec["power"]["autonomy_days"]) / (b["perf"]["usable_fraction"] * b["perf"].get("cold_derate", 0.8) * 0.9)
            nb = wh / b["perf"]["specific_energy_wh_kg"]
        else:
            nb = energy["battery"]["mass_kg"]
        if abs(nb - m_batt) < 0.05:
            break
        m_batt = nb
    return m_batt


def design(spec, lib, loads=None, exclude=(), knobs=None):
    lib = {k: v for k, v in lib.items() if k not in exclude}
    d = derive(spec, knobs)
    wheels = P.candidates(lib, "wheel", lambda p: p["perf"].get("type") == "rover")
    motors = P.candidates(lib, "motor", lambda p: p["perf"].get("type") == "gearmotor")
    profs = P.candidates(lib, "profile", lambda p: P.usable(p, ["ix_mm4", "mass_kg_m", "h_mm"]))
    if not (wheels and motors and profs):
        return {"feasible": False, "why": ["parts set lacks rover wheels, gearmotors or frame tube"], "derived": d}
    best, near = None, None
    for wheel in wheels:
        for motor in motors:
            for prof in profs:
                m_batt = pick_drive_energy(spec, d, lib, wheel, motor, prof)
                rows, num = check_one(d, wheel, motor, prof, lib, m_batt)
                nfail = [r for r in rows if not r["pass"]]
                cost = 4 * wheel["price_usd"] + 4 * motor["price_usd"] + prof["price_usd"] * (2 * (d["L"] + 0.3) + 2 * (num["B"] - 0.1)) + m_batt * 25.0
                if not nfail and (best is None or cost < best[0]):
                    best = (cost, wheel, motor, prof, rows, num, m_batt)
                if near is None or len(nfail) < near[0]:
                    near = (len(nfail), nfail)
    if best is None:
        return {"feasible": False, "why": ["no wheel, gearmotor and frame tube in the parts set pass the checks"] + [f"nearest miss: {r['name']} {r['value']} vs {r['limit']} {r['unit']}" for r in near[1]], "derived": d}
    cost, wheel, motor, prof, rows, num, m_batt = best
    return {"feasible": True, "derived": d, "structure": {**num, "m_batt": m_batt}, "structure_checks": rows, "pick": {"wheel": wheel, "motor": motor, "profile": prof},
            "electronics": {"bus_v": motor["perf"]["voltage_v"], "p_peak_w": 4 * motor["perf"]["rated_w"] * 1.0, "board": _driver(lib, motor), "psu": None}, "water": None, "drives": {}, "cost_model": cost}


def _driver(lib, motor):
    c = P.candidates(lib, "board", lambda b: b["perf"]["axes"] >= 4 and b["perf"]["voltage_max_v"] >= motor["perf"]["voltage_v"])
    return c[0] if c else P.custom("board", {"axes": 4, "voltage_v": motor["perf"]["voltage_v"]}, "no controller board in the parts set carries these motors")


# ------------------------------------------------------------------ sim
def _mjcf(mass, damp, loss):
    return f"""<mujoco><option timestep="0.002" gravity="0 0 0" integrator="implicitfast"/><worldbody>
 <body name="car"><joint name="jx" type="slide" axis="1 0 0" damping="{damp}" frictionloss="{loss}"/><geom type="box" size="0.4 0.3 0.1" mass="{mass}" contype="0" conaffinity="0"/></body></worldbody></mujoco>"""


def run_sim(design, spec):
    """one 200 m loop at the commanded speed: flat, steepest climb, flat, descent, each a quarter. Returns time, speed error, force use, energy."""
    import mujoco
    d, st, pk = design["derived"], design["structure"], design["pick"]
    th = d["theta"]
    segs = [(0.0, LOOP_M / 4), (th, LOOP_M / 4), (0.0, LOOP_M / 4), (-th, LOOP_M / 4)]
    m = st["m_total"] * 1.05                                                  # rotating parts
    model = mujoco.MjModel.from_xml_string(_mjcf(m, 2.0, 0.0))
    data = mujoco.MjData(model)
    dt = model.opt.timestep
    r, mo = st["r"], pk["motor"]
    soil = SOIL[d["soil"]]
    c = st["crr"]
    eta_m = mo["perf"].get("efficiency", 0.7)

    def f_avail(v):
        return 4 * P.torque_at(mo, abs(v) / (2 * math.pi * r) * 60) * ETA_FINAL / r
    x_ref = 0.0
    v_cmd, a = d["v"], d["a"]
    t, E, e_pk, p_pk, ratio_max, err_max, err_cruise = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    v_int = 0.0
    seg_i, seg_start = 0, 0.0
    v_min_climb = 1e9
    Kp, Ki = 400.0 * m / 100.0, 80.0 * m / 100.0
    trace = []
    while seg_i < len(segs):
        th_s, ln = segs[seg_i]
        x = float(data.qpos[0])
        v = float(data.qvel[0])
        if x - seg_start >= ln - 1e-6:
            seg_i += 1
            seg_start += ln
            continue
        remaining = LOOP_M - x
        v_ref = min(v_cmd, math.sqrt(max(0.0, 2 * a * remaining)), v + a * dt * 50) if remaining < LOOP_M else min(v_cmd, math.sqrt(2 * a * (x + 0.05)) + 0.05)
        v_ref = max(v_ref, 0.0)
        grade_f = m * G * math.sin(th_s) + c * m * G * math.cos(th_s) * (1.0 if v >= 0 else -1.0)
        e = v_ref - v
        v_int = float(np.clip(v_int + e * dt, -2.0, 2.0))
        F_cmd = grade_f + m * (a if v_ref > v + 0.02 else 0.0) * 0.0 + Kp * e + Ki * v_int
        lim = min(f_avail(v), soil["mu"] * st["m_total"] * G * math.cos(th_s))
        ratio_max = max(ratio_max, abs(F_cmd) / max(lim, 1e-9))
        F = float(np.clip(F_cmd, -lim, lim))
        # the vehicle feels the slope as a force along its axis and resists with rolling friction
        data.qfrc_applied[0] = F - m * G * math.sin(th_s) - c * m * G * math.cos(th_s) * (1.0 if v > 0.01 else 0.0)
        mujoco.mj_step(model, data)
        t += dt
        if F > 0 and v > 0:
            p = F * v / (eta_m * ETA_FINAL)
            E += p * dt
            p_pk = max(p_pk, p)
        if v > 0.3 * v_cmd:
            err_cruise = max(err_cruise, abs(v_ref - v))
        if th_s > 0 and v > 0.1:
            v_min_climb = min(v_min_climb, v)
        if int(t / 0.5) != int((t - dt) / 0.5):
            trace.append([round(t, 1), round(float(data.qpos[0]), 2), round(v, 3), round(F, 1)])
        if t > 4 * LOOP_M / max(v_cmd, 0.05) + 60:
            break
    e_loop_wh = E / 3600.0
    return {"duration_s": t, "distance_m": float(data.qpos[0]), "loop_energy_wh": e_loop_wh, "peak_electric_w": p_pk, "force_ratio_max": ratio_max,
            "speed_error_cruise_ms": err_cruise, "climb_speed_ms": v_min_climb if v_min_climb < 1e8 else v_cmd, "trace": trace, "work_s": t,
            "final_speed_ms": float(data.qvel[0])}


def loads_from(design, sim, spec, lib):
    d = design["derived"]
    e_run = sim["loop_energy_wh"] * d["dist_day"] / LOOP_M
    e_day = e_run + 8.0 * d["hours"] + 1.0
    return {"e_run_wh": e_run, "e_day_wh": e_day, "p_peak_w": max(sim["peak_electric_w"] * 1.2, 50.0), "hours_per_day": d["hours"], "board_idle_w": 8.0}


# ------------------------------------------------------------------ CAD
def build_cad(design, spec):
    from build123d import Box, Cylinder, Pos, Rot
    from phlasma.cad.part import Model, frame
    from . import cad as C
    d, st, pk = design["derived"], design["structure"], design["pick"]
    wheel, motor, prof = pk["wheel"], pk["motor"], pk["profile"]
    D, ww = wheel["perf"]["diameter_mm"], wheel["perf"]["width_mm"]
    B, L = st["B"] * 1000, st["L"] * 1000
    t = C.T_PLATE
    mp = motor["perf"]
    m = Model("rover_haul", "mm", "robot", sheet={"w": 2440.0, "h": 1220.0, "margin": 8.0, "thick": t})
    info = {"custom": [], "lengths_mm": {}, "printed": [], "notes": [], "cuts": {}}
    z_h = D / 2
    tw, th_ = prof["perf"]["w_mm"], prof["perf"]["h_mm"]
    y_wheel = B / 2
    y_pl_out = y_wheel - ww / 2 - 8                      # outer face of the bracket plate
    y_pl_in = y_pl_out - t
    y_rail = y_pl_in - tw / 2 - 1
    z_rail = z_h + mp["diameter_mm"] / 2 + th_ / 2 + 8
    rail_len = L + 300
    info["geometry"] = dict(y_rail=y_rail, z_rail=z_rail, B=B, L=L, z_h=z_h)

    def tube(name, ex, ey, ez, c):
        pt = prof["perf"]["geometry"]["t"]
        ln = max(ex, ey, ez)
        inner = Box(ex - 2 * pt if ex != ln else ex + 2, ey - 2 * pt if ey != ln else ey + 2, ez - 2 * pt if ez != ln else ez + 2)
        m.solid(name, Pos(*c) * (Box(ex, ey, ez) - inner), "aluminium", "bought", profile=prof["id"])
    for side, sy in (("L", -1), ("R", 1)):
        tube(f"rail_{side}", rail_len, tw, th_, (0, sy * y_rail, z_rail))
    cm_len = 2 * (y_rail - tw / 2)
    for i, x in enumerate((-L / 3, L / 3)):
        tube(f"cross_member_{i + 1}", tw, cm_len, th_, (x, 0, z_rail))
    for sx, nx in ((-1, "r"), (1, "f")):
        for side, sy in (("L", -1), ("R", 1)):
            m.solid(f"wheel_{side}{nx}", Pos(sx * L / 2, sy * y_wheel, z_h) * Rot(90, 0, 0) * Cylinder(D / 2, ww), "rubber", "bought", part=wheel["id"])
            # motor: body inboard of the bracket plate, shaft out through it to the wheel hub
            m.solid(f"motor_{side}{nx}", Pos(sx * L / 2, sy * (y_pl_in - mp["length_mm"] / 2), z_h) * Rot(90, 0, 0) * Cylinder(mp["diameter_mm"] / 2, mp["length_mm"]), "steel", "bought", part=motor["id"])
            bc = mp["bolt_circle_mm"]
            from shapely.geometry import Point, box as sbox
            z0, z1 = z_h - mp["diameter_mm"] / 2 - 15, z_rail + th_ / 2 - 4
            poly = C._rect(sx * L / 2 - mp["diameter_mm"] / 2 - 25, z0, sx * L / 2 + mp["diameter_mm"] / 2 + 25, z1)
            pts = [(sx * L / 2 + bc / 2 * math.cos(a), z_h + bc / 2 * math.sin(a)) for a in (math.pi / 4, 3 * math.pi / 4, 5 * math.pi / 4, 7 * math.pi / 4)]
            poly = C._holes(poly, pts, C.HOLE_M5 + 0.5)
            poly = poly.difference(Point(sx * L / 2, z_h).buffer(mp["pilot_d_mm"] / 2 + 0.5, 48))
            poly = C._holes(poly, [(sx * L / 2 - 30, z_rail), (sx * L / 2 + 30, z_rail)], C.HOLE_M5)
            y0 = y_pl_in if sy > 0 else -y_pl_out
            m.plate(f"motor_bracket_{side}{nx}", poly, frame((1, 0, 0), (0, 0, 1), (0, 1, 0), (0, y0, 0)), t, material="aluminium", grain="u", process="waterjet or laser, 6061, 3/16 in", custom=True)
    # deck: on top of the rails, with a hole pattern for tie-downs and bolts into the rails
    deck_w = 2 * (y_rail + tw / 2)
    deck_l = d["deck_len"] * 1000
    from shapely.geometry import box as sbox
    deck = C._rect(-deck_l / 2, -deck_w / 2, deck_l / 2, deck_w / 2, r=10)
    pts = [(x, s * y_rail) for x in np.linspace(-deck_l / 2 + 60, deck_l / 2 - 60, 6) for s in (-1, 1)]
    deck = C._holes(deck, pts, C.HOLE_M5)
    deck = C._holes(deck, [(x, y) for x in (-deck_l / 2 + 40, deck_l / 2 - 40) for y in np.linspace(-deck_w / 2 + 40, deck_w / 2 - 40, 3)], 12.0)
    zd = z_rail + th_ / 2
    m.plate("deck", deck, frame((1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, zd)), t, material="aluminium", grain="u", process="waterjet or laser, 6061, 3/16 in", custom=True)
    # battery and electronics boxes on the deck (envelopes)
    vb = max(0.004, st["m_batt"] / 1.6 * 1e-3)                   # m3 at 1.6 kg per litre
    side = max(0.12, vb ** (1 / 3)) * 1000
    m.solid("battery", Pos(-deck_l / 2 + side / 2 + 60, 0, zd + t + side * 0.35) * Box(side * 1.6, side, side * 0.7), "steel", "bought", part="battery pack")
    m.solid("electronics_box", Pos(deck_l / 2 - 110, 0, zd + t + 50) * Box(160, 220, 100), "steel", "bought", part="driver + controller enclosure")
    info["lengths_mm"].update({"rail": rail_len, "cross_member": cm_len})
    info["custom"] = [p.name for p in m.parts if p.meta.get("custom")]
    info["notes"].append("bought parts are envelopes; belts, cables and small hardware are in the BOM and guide, not in the CAD")
    return m, info


# ------------------------------------------------------------------ judge
def judge_rows(design, spec, model, info, sim, energy, bom):
    from phlasma.cad import checks as Ck
    from . import judge as Jd
    d, st = design["derived"], design["structure"]
    rows = [dict(r, group="vehicle", source="closed form (Wong; Gere and Goodno)") for r in design["structure_checks"]]
    rows += [
        dict(Gt._row("sim_force_vs_motor_curve", sim["force_ratio_max"], 0.95, "<=", "ratio", "commanded force / force the motor curves and the soil allow (worst moment of the loop)"), group="sim", source="MuJoCo drive cycle"),
        dict(Gt._row("sim_speed_error", sim["speed_error_cruise_ms"], 0.25 * d["v"], "<=", "m/s", "while cruising"), group="sim", source="MuJoCo drive cycle"),
        dict(Gt._row("sim_climb_speed", sim["climb_speed_ms"], 0.6 * d["v"], ">=", "m/s", "slowest speed on the steepest grade"), group="sim", source="MuJoCo drive cycle"),
        dict(Gt._row("sim_loop_distance", sim["distance_m"], 0.99 * LOOP_M, ">=", "m"), group="sim", source="MuJoCo drive cycle"),
    ]
    ifr = Ck.interference(model)
    rows.append(dict(Gt._row("no_part_clashes", len(ifr["overlaps"]), 0, "<=", "overlaps"), group="geometry", source="exact solid overlap"))
    prow, proc = Jd.plate_checks(model, spec, (1220.0, 2440.0))
    rows += [dict(r, group="manufacturing", source=f"{proc} minimum features") for r in prow]
    if energy.get("source") == "solar" or True:
        b = energy.get("battery")
        if b:
            rows.append(dict(Gt._row("battery_c_rate", b["c_used"], design["_lib"][b["battery"]]["perf"]["c_cont"], "<=", "C"), group="electrics", source="datasheet"))
            rows.append(dict(Gt._row("autonomy_days", energy["autonomy_days_achieved"], spec["power"]["autonomy_days"], ">=", "days"), group="electrics", source="sim energy"))
    rows.append(dict(Gt._row("unresolved_custom_parts", len(bom["custom_unresolved"]), 0, "<=", "parts"), group="parts", source="data set"))
    if spec.get("budget_usd"):
        rows.append(dict(Gt._row("budget", bom["total_usd_range"][1], spec["budget_usd"], "<=", "USD"), group="cost", source="BOM estimate"))
    return rows


def energy_for(design, spec, loads, lib):
    """rovers always carry a battery; mains-only has no meaning for a vehicle, so a solar top-up is optional and the pack is sized for the work."""
    sp = dict(spec)
    sp["power"] = dict(spec["power"], source="solar")
    e = Gt.pick_energy(sp, loads, lib)
    if spec["power"]["source"] != "solar":
        e["panel"] = None
        e["source"] = "battery"
        e["note"] = "charged from the mains between shifts"
    return e


# ------------------------------------------------------------------ BOM
def bom_build(design, spec, lib, model, info, energy):
    from . import bom as Bom
    pk, st, d = design["pick"], design["structure"], design["derived"]
    lines = []
    L = info["lengths_mm"]
    lines.append(Bom._line(f"frame tube {pk['profile']['id']}", (2 * L["rail"] + 2 * L["cross_member"]) / 1000 * 1.05, "m", pk["profile"], "2 side rails + 2 cross members"))
    lines.append(Bom._line(f"wheel {pk['wheel']['id']}", 4, "pcs", pk["wheel"], "pneumatic, with hub adapter to the motor shaft"))
    lines.append(Bom._line(f"gearmotor {pk['motor']['id']}", 4, "pcs", pk["motor"], "one per wheel; holding torque from brake or worm gear"))
    amps = 4 * pk["motor"]["perf"]["rated_current_a"]
    lines.append(Bom._line(f"motor drivers, {pk['motor']['perf']['voltage_v']:g} V, each at least {1.25 * pk['motor']['perf']['rated_current_a']:.0f} A continuous", 2, "pcs", None, "dual-channel; sized from the motor rated current", 25.0 + 2.0 * pk["motor"]["perf"]["rated_current_a"], "hardware"))
    lines.append(Bom._line(f"controller board {st and design['electronics']['board']['id']}", 1, "pcs", design["electronics"]["board"]))
    lines.append(Bom._line("emergency stop, key switch and contactor", 1, "set", None, "cuts motor power; wired in series with the brake release", 35.0, "hardware"))
    lines.append(Bom._line("main fuse and holder", 1, "pcs", None, f"rated about {1.25 * amps:.0f} A", 8.0, "hardware"))
    lines.append(Bom._line("wire, connectors, cable ties", 1, "set", None, price_each=40.0, kind="hardware"))
    lines.append(Bom._line("IMU board (tilt cut-out)", 1, "pcs", None, "stops driving above the slope the design was judged for", 12.0, "sensor"))
    lines.append(Bom._line("tie-down straps and crate corner stops", 1, "set", None, price_each=20.0, kind="hardware"))
    h = Bom.holes_by_diameter(model)
    m5 = sum(n for dia, n in h.items() if 5.0 <= dia <= 7.0)
    lines.append(Bom._line("M5 x 25 bolts, nylon-lock nuts, washers", m5 + 16, "pcs", None, price_each=0.22, kind="hardware"))
    lines.append(Bom._line("thread locker", 1, "pcs", None, price_each=4.0, kind="hardware"))
    fab = []
    for p in model.parts:
        if p.kind == "plate" and p.meta.get("custom") is True:
            lo, hi = Bom.plate_cost_range(p)
            fab.append({"item": f"{p.name}: 6061 aluminium 4.76 mm, {p.meta.get('process')}", "qty": 1, "unit": "pcs", "kind": "custom", "file": f"cad/dxf/{p.name}.dxf", "price_each_usd": None,
                        "total_usd_range": [round(lo, 2), round(hi, 2)], "note": "estimate from area; get a quote", "confidence": "class-typical", "source": "area-based estimate", "custom": True, "part_id": p.name, "vendor": None})
    b = energy["battery"]
    lines.append({"item": f"battery pack ({b['battery']}), {b['capacity_wh']:.0f} Wh, {b['mass_kg']:.1f} kg", "qty": 1, "unit": "pcs", "kind": "battery", "part_id": b["battery"], "price_each_usd": b["price_usd"],
                  "total_usd_range": [round(b["price_usd"] * 0.9, 2), round(b["price_usd"] * 1.25, 2)], "note": f"sized by {b['sized_by']}; configure cells to the motor voltage", "confidence": lib[b["battery"]]["confidence"],
                  "source": lib[b["battery"]]["source"], "vendor": None, "custom": False})
    lines.append(Bom._line("battery charger", 1, "pcs", None, price_each=60.0, kind="hardware"))
    if energy.get("panel"):
        pv = energy["panel"]
        lines.append({"item": f"solar top-up panel ({pv['panel']}), {pv['watts']:.0f} W", "qty": 1, "unit": "pcs", "kind": "solar", "part_id": pv["panel"], "price_each_usd": pv["price_usd"], "total_usd_range": [round(pv["price_usd"] * 0.9, 2), round(pv["price_usd"] * 1.25, 2)],
                      "note": "", "confidence": lib[pv["panel"]]["confidence"], "source": lib[pv["panel"]]["source"], "vendor": None, "custom": False})
    bought = [l for l in lines if l["total_usd_range"]]
    lo = sum(l["total_usd_range"][0] for l in bought) + sum(f["total_usd_range"][0] for f in fab)
    hi = sum(l["total_usd_range"][1] for l in bought) + sum(f["total_usd_range"][1] for f in fab)
    from collections import Counter
    return {"bought": lines, "custom": fab, "total_usd_range": [round(lo), round(hi)], "unpriced": [l["item"] for l in lines if not l["total_usd_range"]],
            "confidence_counts": dict(Counter(l["confidence"] for l in lines)), "vendor_checked_lines": sum(1 for l in lines if l["confidence"] == "vendor-checked"), "lines": len(lines),
            "custom_unresolved": [l["item"] for l in lines if l.get("custom")]}


# ------------------------------------------------------------------ control and guide
RUNTIME = r'''#!/usr/bin/env python3
"""Stand-alone controller for the PHLASMA rover. Standard library only.
  python3 controller.py --dry-run     estimate a route (route.json): time, distance, energy, and refuse a slope above the design limit
  python3 controller.py --port ...    drive: send wheel speeds to the motor controller (replace send_wheels() for your board)
Skid steering: wheel speeds from a forward speed v and a turn rate w."""
import argparse, json, math, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
def load():
    return json.load(open(os.path.join(HERE, "config.json"))), json.load(open(os.path.join(HERE, "route.json")))
def wheel_rpm(cfg, v, w):
    r, B = cfg["wheel_radius_m"], cfg["track_m"]
    left, right = v - w * B / 2, v + w * B / 2
    return left / (2 * math.pi * r) * 60, right / (2 * math.pi * r) * 60
def estimate(cfg, route):
    t = dist = e = 0.0
    errors = []
    a, v = cfg["accel_ms2"], cfg["cruise_ms"]
    for n, seg in enumerate(route["segments"], 1):
        if abs(seg["slope_pct"]) > cfg["max_slope_pct"] + 1e-9:
            errors.append(f"segment {n}: slope {seg['slope_pct']} % above the design limit {cfg['max_slope_pct']} %")
        L = seg["length_m"]
        th = math.atan(seg["slope_pct"] / 100.0)
        F = cfg["mass_kg"] * 9.80665 * (math.sin(th) + cfg["crr"] * math.cos(th))
        t += L / v
        dist += L
        if F > 0:
            e += F * L / (cfg["drive_efficiency"]) / 3600.0
    t += v / a                      # one start and one stop over the whole route
    return {"time_s": t, "distance_m": dist, "energy_wh": e + cfg["idle_w"] * t / 3600.0, "errors": errors,
            "wheel_rpm_at_cruise": wheel_rpm(cfg, v, 0.0)[0]}
def send_wheels(port, left_rpm, right_rpm):
    raise SystemExit("send_wheels(): connect your motor controller here")
def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--port")
    a = ap.parse_args()
    cfg, route = load()
    est = estimate(cfg, route)
    print(json.dumps(est, indent=1))
    if est["errors"]:
        sys.exit("refusing: a segment is steeper than the rover was judged for")
    if not a.dry_run and a.port:
        send_wheels(a.port, *wheel_rpm(cfg, cfg["cruise_ms"], 0.0))
if __name__ == "__main__":
    main()
'''


def control_write(design, spec, sim, folder):
    import json
    import os
    d, st, pk = design["derived"], design["structure"], design["pick"]
    cfg = {"name": "rover_haul", "wheel_radius_m": st["r"], "track_m": st["B"], "mass_kg": st["m_total"], "crr": st["crr"], "cruise_ms": d["v"], "accel_ms2": d["a"], "max_slope_pct": spec["slope_pct"],
           "drive_efficiency": pk["motor"]["perf"].get("efficiency", 0.7) * ETA_FINAL, "idle_w": 8.0, "motor_voltage_v": pk["motor"]["perf"]["voltage_v"], "rated_current_a": pk["motor"]["perf"]["rated_current_a"],
           "max_wheel_rpm": pk["motor"]["torque_curve_nm_rpm"][-1][0] if "torque_curve_nm_rpm" in pk["motor"] else None,
           "note": "check wheel direction with the wheels off the ground before the first drive"}
    th = d["theta"]
    sl = d["slope"] * 100
    route = {"segments": [{"length_m": LOOP_M / 4, "slope_pct": 0.0}, {"length_m": LOOP_M / 4, "slope_pct": sl}, {"length_m": LOOP_M / 4, "slope_pct": 0.0}, {"length_m": LOOP_M / 4, "slope_pct": -sl}]}
    os.makedirs(folder, exist_ok=True)
    files = {}
    for name, txt in (("config.json", json.dumps(cfg, indent=1)), ("route.json", json.dumps(route, indent=1)), ("controller.py", RUNTIME)):
        f = os.path.join(folder, name)
        open(f, "w").write(txt)
        files[name] = f
    return cfg, files


def guide_steps(design, spec, info, bom, cfg, sim):
    d, st, pk = design["derived"], design["structure"], design["pick"]
    L = info["lengths_mm"]
    S = []

    def add(title, hours, do, check, warn=None):
        S.append({"title": title, "hours": hours, "do": do, "check": check, "parts": [], "warn": warn})
    add("Get the parts", (1, 3), [f"Order everything in bom.csv ({len(bom['bought'])} bought lines; check each part at its vendor before paying).", "Send the DXF files in cad/dxf/nested to a waterjet or laser service in 3/16 in (4.76 mm) 6061 aluminium.",
        f"Cut the tubes: 2 rails {L['rail']:.0f} mm and 2 cross members {L['cross_member']:.0f} mm. Deburr."], "Measure every cut: within 1 mm.")
    add("Build the frame", (1, 3), ["Bolt the cross members between the two rails with the corner holes of the motor brackets as your square: the two rails parallel, the diagonals equal.", "Bolt the deck on top (the holes over the rails)."],
        f"Diagonals within 2 mm. The rail centres are {2 * info['geometry']['y_rail']:.0f} mm apart.")
    add("Motors and wheels", (1, 3), [f"Bolt each {pk['motor']['id']} to its bracket plate (4 bolts on the {pk['motor']['perf']['bolt_circle_mm']:g} mm circle), put the bracket on the outside of the rail (2 bolts), fit the {pk['wheel']['id']} wheel on the shaft with its key and retaining bolt.", "Inflate the tyres to the maker's pressure."],
        "All four wheels in line; the rover rolls straight when pushed (with motors free).", "A wheel that comes off at speed can hurt someone: use thread locker and a retaining washer on every shaft.")
    add("Battery and wiring", (2, 4), [f"Mount the {design['energy']['battery']['battery']} pack ({design['energy']['battery']['capacity_wh']:.0f} Wh) at the rear of the deck, the electronics box at the front.", "Wire: battery to fuse to emergency stop and contactor to the two motor drivers; each driver to its pair of motors; controller board to the drivers; IMU to the controller.",
        f"Set the driver current limit to the motor rated {pk['motor']['perf']['rated_current_a']:g} A."], "Meter every wire to its place before power. The emergency stop must cut all motor power.", "Battery packs can start fires. Fuse close to the battery and never charge unattended the first times.")
    add("Load the control software", (0.5, 1.5), ["Copy control/ to the controller. Run: python3 controller.py --dry-run.", f"It should list 0 errors, about {sim['duration_s']:.0f} s for the 200 m test loop and a few Wh."], "The dry-run time matches the loop time in this guide within a few percent.")
    add("First drive", (1, 3), ["Wheels off the ground: command forward and check each wheel turns forward and the emergency stop kills it.", "On flat ground, empty, drive 20 m at half speed, then pivot-turn both ways.",
        f"Load half the payload ({d['payload'] / 2:.0f} kg) and drive the steepest slope you meant it for ({spec['slope_pct']:g} %), up and down, then stop and let go: it must hold.", "Then full load."],
        f"Anything above {spec['slope_pct']:g} % slope is outside what this design was judged for; do not use it there.", "Keep people downhill of the rover on the first slope tests.")
    add("Keep it working", (0, 0), ["Weekly: tyre pressure, wheel bolts, wiring rubbing points.", "Battery: store at the maker's storage charge; do not discharge below the limit."], "Log the energy used per loop; a rise means friction or a failing motor.")
    return S
