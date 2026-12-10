"""Gantry family: a cross beam on two rails over a bed, carrying a vertical tool axis. Sizing only (numbers and parts);
geometry is in cad.py, motion in sim.py, verdicts in judge.py.

Goal-backwards: the spec fixes the envelope, the tool loads and the time; the engine then tries every combination the
parts data set allows (beam, legs, wheels, motors, transmissions, pump or valve, board, supply, battery, panel) and keeps
the cheapest that passes every closed-form check. Nothing here names a part: each choice is "any part in the data set whose
performance satisfies the need". When none does, a custom part (a sourcing spec) is written instead.

Units inside this file: SI (m, kg, N, s) unless a name ends in _mm."""
import math
from itertools import product

from . import parts as P

G = 9.80665
E_STEEL = 200e9
TOOLS = {   # tool head: mass kg, downward process force N, horizontal drag N (opposite the motion), what it is
    "water": dict(mass=0.25, f_down=0.0, f_drag=0.0, what="fan spray nozzle on a clamp"),
    "weed": dict(mass=0.9, f_down=15.0, f_drag=20.0, what="rotary hoe or cultivator tine on a spring clamp"),
    "monitor": dict(mass=0.35, f_down=0.0, f_drag=0.0, what="camera and moisture probe"),
    "water_and_weed": dict(mass=1.15, f_down=15.0, f_drag=20.0, what="nozzle and cultivator tine on one clamp"),
}
DYN = 1.5            # dynamic load factor on weights (acceleration, bumps)
SF_STRESS = 3.0      # aluminium tube, bolted joints, fatigue: on yield
SF_WHEEL = 1.5
SF_BELT = 2.0
LEG_FIX = 0.5        # fraction of rigid cantilever stiffness the leg gets from its wheel plate (wheels pivot, plate is stiff-ish): conservative


def derive(spec, a_xy=0.8, v_rapid=0.4):
    """envelope, path and loads from the spec."""
    b, task = spec["bed"], spec["task"]
    Lx, Ly, hp = b["length_m"], b["width_m"], b["plant_height_m"]
    pitch = spec["row_pitch_m"]
    n_rows = max(1, round(Ly / pitch))
    tool = dict(TOOLS[task])
    area = Lx * Ly
    vol_day = spec["water"]["l_per_m2_day"] * area if task in ("water", "water_and_weed") else 0.0
    T = spec["time_budget_min"]
    q_need = max(1.0, vol_day / (0.6 * T)) if vol_day else 0.0      # L/min: water is delivered inside 60 % of the time budget
    path = n_rows * Lx + (n_rows - 1) * pitch
    d = dict(
        Lx=Lx, Ly=Ly, hp=hp, pitch=pitch, n_rows=n_rows, area=area, tool=tool, vol_day_l=vol_day, q_need_lpm=q_need, path_m=path,
        gauge_m=Ly + 0.22, beam_len_m=Ly + 0.22 + 0.14, rail_len_m=Lx + 0.36, z_travel_m=hp + 0.15,
        a_xy=a_xy, v_rapid=v_rapid, a_z=0.5, v_z=0.08,
        beam_bottom_mm=1000.0 * (hp + 0.12) + 60.0,            # beam clears the tallest plant plus the nozzle's reach below the carriage
        accuracy_mm=spec["accuracy_mm"],
    )
    return d


def ok_cap(spec):
    return spec.get("budget_usd")


# ------------------------------------------------------------------ closed-form structure
def beam_mid_load(E, I, span, P_n, w_nm):
    """simply supported, point load at midspan + uniform self weight: deflection (m) and bending moment (N m)."""
    return P_n * span ** 3 / (48 * E * I) + 5 * w_nm * span ** 4 / (384 * E * I), P_n * span / 4 + w_nm * span ** 2 / 8


def beam_fe(E, I, span, P_n, w_nm, n=40):
    """independent Euler-Bernoulli finite-element solve of the same beam (cross-check of the formula above)."""
    import numpy as np
    h = span / n
    K = np.zeros((2 * (n + 1), 2 * (n + 1)))
    F = np.zeros(2 * (n + 1))
    k = E * I / h ** 3 * np.array([[12, 6 * h, -12, 6 * h], [6 * h, 4 * h * h, -6 * h, 2 * h * h], [-12, -6 * h, 12, -6 * h], [6 * h, 2 * h * h, -6 * h, 4 * h * h]])
    f = w_nm * h / 2 * np.array([1, h / 6, 1, -h / 6])
    for e in range(n):
        s = 2 * e
        K[s:s + 4, s:s + 4] += k
        F[s:s + 4] += f
    F[2 * (n // 2)] += P_n
    free = [i for i in range(2 * (n + 1)) if i not in (0, 2 * n)]
    u = np.zeros_like(F)
    u[free] = np.linalg.solve(K[np.ix_(free, free)], F[free])
    return float(u[2 * (n // 2)])


WB = (0.14, 0.2, 0.3, 0.4, 0.55, 0.7)     # wheelbase of each end plate (m): the smallest that keeps the gantry upright


def structure(d, beam, leg, wheel, rail, wb=None):
    """beam, legs, wheels, rail for given parts. Returns dict of numbers and check rows."""
    pb, pl, pw = beam["perf"], leg["perf"], wheel["perf"]
    S = d["gauge_m"]
    m_beam = pb["mass_kg_m"] * d["beam_len_m"]
    leg_h = (d["beam_bottom_mm"] + pb["h_mm"] + 40.0) / 1000.0
    m_leg = pl["mass_kg_m"] * leg_h
    t = d["tool"]
    m_z_col = pb["mass_kg_m"] * 0.0 + leg["perf"]["mass_kg_m"] * (d["z_travel_m"] + 0.25)          # Z column is cut from the same family of tube as the legs
    m_carriage = 0.45 + 4 * wheel["mass_kg"]
    m_load = m_carriage + m_z_col + 0.55 + t["mass"]          # carriage + column + Z motor/screw/tool plate + tool
    P = DYN * m_load * G + t["f_down"]
    E = pb["e_gpa"] * 1e9
    Ix, Iy = pb["ix_mm4"] * 1e-12, pb["iy_mm4"] * 1e-12
    w = pb["mass_kg_m"] * G
    dv, M = beam_mid_load(E, Ix, S, P, w)
    # sideways (along X) load on the beam at the carriage: inertia of the carriage + the tool's drag, beam bends about its weak axis
    Fh = m_load * d["a_xy"] + t["f_drag"]
    dh, Mh = beam_mid_load(E, Iy, S, Fh, 0.0)
    c_v, c_h = pb["h_mm"] / 2 * 1e-3, pb["w_mm"] / 2 * 1e-3
    sigma = M * c_v / Ix + Mh * c_h / Iy
    dfe = beam_fe(E, Ix, S, P, w)
    # legs: sway across the bed (Y) from carriage inertia along Y; two legs share, wheel plate gives partial fixity
    Fy = m_load * d["a_xy"]
    El, Il = pl["e_gpa"] * 1e9, pl["iy_mm4"] * 1e-12            # weak-axis: the leg's narrow side faces the bed
    Il = min(pl["ix_mm4"], pl["iy_mm4"]) * 1e-12
    Hl = leg_h
    d_sway = (Fy / 2) * Hl ** 3 / (3 * El * Il * LEG_FIX)
    # wheels: 2 under each end plate (flanged on the inboard side, so the rails also guide the gantry); worst wheel carries its share of weight plus the overturning from process drag at the tool height
    W = DYN * (m_load + m_beam + 2 * m_leg + 2 * 0.9) * G + t["f_down"]
    h_tool = (d["beam_bottom_mm"] + 150.0) / 1000.0
    wb = wb or max(0.14, 2.0 * pw["diameter_mm"] * 1e-3 + 0.04)
    f_wheel = W / 4 + t["f_drag"] * h_tool / (2 * wb) + Fy * h_tool / (2 * d["gauge_m"])
    # wheel axle: cantilever overhang from the plate to the wheel centre; bolt of the wheel's bore, 8.8 yield 640 MPa
    ov = (rail["perf"]["w_mm"] / 2 + 12.0 + 6.0) * 1e-3
    dbolt = pw["bore_mm"] * 1e-3
    sig_axle = f_wheel * ov / (math.pi * (0.82 * dbolt) ** 3 / 32)
    # rail between fixings 0.6 m (fixed-fixed, wheel load at midspan), carried on the bed wall
    Er, Ir = rail["perf"]["e_gpa"] * 1e9, rail["perf"]["ix_mm4"] * 1e-12
    d_rail = f_wheel * 0.6 ** 3 / (192 * Er * Ir)
    # tipping across the rails under the tool's drag + downward force through the tool height (stability of the whole gantry)
    m_tot = m_load + m_beam + 2 * m_leg + 2 * 0.9
    tip_ratio = (m_tot * G * wb / 2 + 0) / max(1e-9, t["f_drag"] * h_tool + 1e-9) if t["f_drag"] else 1e9
    # Z column cantilever: process drag + inertia at the tool, length from the carriage plate to the tool tip
    Lz = d["z_travel_m"] + 0.2
    Fz_h = t["mass"] * d["a_xy"] + t["f_drag"]
    Iz = min(pl["ix_mm4"], pl["iy_mm4"]) * 1e-12
    d_col = Fz_h * Lz ** 3 / (3 * El * Iz)
    sig_col = Fz_h * Lz * (pl["h_mm"] / 2 * 1e-3) / (Iz)
    return {"m_beam": m_beam, "m_leg": m_leg, "leg_h_m": leg_h, "m_z_col": m_z_col, "m_carriage": m_carriage, "m_load": m_load, "m_total": m_tot,
            "beam_defl_mm": dv * 1e3, "beam_defl_fe_mm": dfe * 1e3, "beam_side_defl_mm": dh * 1e3, "beam_sigma_mpa": sigma * 1e-6,
            "leg_sway_mm": d_sway * 1e3, "wheel_load_n": f_wheel, "axle_sigma_mpa": sig_axle * 1e-6, "rail_defl_mm": d_rail * 1e3,
            "tip_ratio": tip_ratio, "col_defl_mm": d_col * 1e3, "col_sigma_mpa": sig_col * 1e-6, "wheelbase_m": wb}


def structure_ok(d, s, beam, leg, wheel, rail):
    a = d["accuracy_mm"]
    S = d["gauge_m"]
    rows = [
        ("beam_deflection", s["beam_defl_mm"], min(S * 1e3 / 750.0, a / 2), "<=", "mm"),
        ("beam_sideways_deflection", s["beam_side_defl_mm"], a / 3, "<=", "mm"),
        ("beam_stress", s["beam_sigma_mpa"], beam["perf"]["yield_mpa"] / SF_STRESS, "<=", "MPa"),
        ("leg_sway", s["leg_sway_mm"], a / 3, "<=", "mm"),
        ("wheel_load", s["wheel_load_n"], wheel["perf"]["load_n"] / SF_WHEEL, "<=", "N"),
        ("wheel_axle_stress", s["axle_sigma_mpa"], 640.0 / 2.5, "<=", "MPa"),
        ("rail_deflection", s["rail_defl_mm"], a / 6, "<=", "mm"),
        ("tool_column_deflection", s["col_defl_mm"], a / 3, "<=", "mm"),
        ("tool_column_stress", s["col_sigma_mpa"], leg["perf"]["yield_mpa"] / SF_STRESS, "<=", "MPa"),
        ("not_tipping", s["tip_ratio"], 2.0, ">=", "ratio"),
        ("fe_matches_formula", abs(s["beam_defl_fe_mm"] - s["beam_defl_mm"]) / max(1e-9, s["beam_defl_mm"]), 0.02, "<=", "fraction"),
    ]
    return [_row(*r) for r in rows]


def _row(name, value, limit, op, unit, note=""):
    ok = value <= limit if op == "<=" else value >= limit
    margin = (limit / value if value else 1e9) if op == "<=" else (value / limit if limit else 1e9)
    return {"name": name, "value": round(float(value), 5), "limit": round(float(limit), 5), "op": op, "unit": unit, "margin": round(float(margin), 3), "pass": bool(ok), "note": note}


# ------------------------------------------------------------------ drives
def price_len(p, metres):
    return (p["price_usd"] or 0.0) * metres


def belt_axis(d, axis, m_move, f_proc, motor, belt, teeth, n_motors, lib):
    """one belt-driven axis: peak force, motor speed and torque at the motor, margin against the motor's own curve."""
    pitch = belt["perf"]["pitch_mm"] * 1e-3
    r = pitch * teeth / (2 * math.pi)
    a, v = d["a_xy"], d["v_rapid"]
    mu = 0.03 + 0.01
    eta = 0.88
    J = motor["perf"]["rotor_inertia_kgcm2"] * 1e-4 * 1e-3 + 2e-6                    # rotor + pulley (kg m^2)
    F = (m_move * (a + mu * G) + f_proc) / n_motors
    T_accel_rotor = J * (a / r)
    T = (F * r / eta) + T_accel_rotor
    rpm = v / r * 60 / (2 * math.pi) * (2 * math.pi) / 1.0
    rpm = v / (2 * math.pi * r) * 60
    avail = P.torque_at(motor, rpm)
    sf = 2.0 if motor["perf"].get("curve_assumed") else 1.6
    return {"axis": axis, "motor": motor["id"], "teeth": teeth, "pulley_r_mm": r * 1e3, "force_n": F, "belt_tension_n": F, "torque_nm": T, "rpm": rpm,
            "available_nm": avail, "margin": avail / T if T else 1e9, "required_margin": sf, "pass_motor": avail >= sf * T,
            "pass_belt": F * SF_BELT <= belt["perf"]["working_load_n"], "belt": belt["id"], "n_motors": n_motors}


def screw_axis(d, m_move, f_down, motor, screw):
    ps = screw["perf"]
    lead, dia, mu = ps["lead_mm"] * 1e-3, ps["diameter_mm"] * 1e-3, ps["friction_mu"]
    dm = dia - 0.5 * ps.get("pitch_mm", ps["lead_mm"]) * 1e-3                 # mean thread diameter d - p/2 (Shigley eq. 8-1 context); lead = pitch x starts
    tan_lam = lead / (math.pi * dm)
    tan_rho = mu / math.cos(math.radians(15.0))
    eta = tan_lam / math.tan(math.atan(tan_lam) + math.atan(tan_rho))
    F = m_move * (G + d["a_z"]) + f_down
    T = F * lead / (2 * math.pi * eta)
    rpm = d["v_z"] / lead * 60
    avail = P.torque_at(motor, rpm)
    sf = 2.0 if motor["perf"].get("curve_assumed") else 1.6
    L = d["z_travel_m"] + 0.2
    Ir = math.pi * (ps.get("root_d_mm", dia * 1e3 * 0.8) * 1e-3) ** 4 / 64
    Pcr = math.pi ** 2 * E_STEEL * Ir / (1.0 * L) ** 2
    return {"axis": "Z", "motor": motor["id"], "screw": screw["id"], "force_n": F, "torque_nm": T, "rpm": rpm, "available_nm": avail, "margin": avail / T, "required_margin": sf,
            "efficiency": eta, "self_locking": tan_lam < tan_rho, "pass_motor": avail >= sf * T, "pass_axial": F * 2.0 <= ps["max_axial_n"],
            "buckling_load_n": Pcr, "pass_buckling": Pcr >= 3.0 * F, "length_m": L}


def pick_drives(d, st, lib, rail_pick):
    """cheapest motor + transmission per axis that passes; rails picked jointly with the X motor frame. Returns dict or None + reasons."""
    motors = P.candidates(lib, "motor", lambda p: P.usable(p, ["torque_curve_nm_rpm", "frame_mm", "rotor_inertia_kgcm2", "rated_current_a"]) or False)
    belts = P.candidates(lib, "belt")
    screws = P.candidates(lib, "leadscrew")
    t = d["tool"]
    m_x = st["m_total"]
    m_y = st["m_load"]
    why = []
    best = {}
    for axis, m_move, f_proc, n_m in (("X", m_x, t["f_drag"], 2), ("Y", m_y, t["f_drag"] * 0.0 + 0.0, 1)):
        found = None
        for motor, belt in product(motors, belts):
            for teeth in (16, 20, 24, 30, 36, 40, 48):
                if axis == "X" and not rail_pick(motor["perf"]["frame_mm"]):
                    continue
                r = belt_axis(d, axis, m_move, f_proc, motor, belt, teeth, n_m, lib)
                if r["pass_motor"] and r["pass_belt"]:
                    cost = motor["price_usd"] * n_m + belt["price_usd"] * (2 * (d["rail_len_m"] if axis == "X" else d["beam_len_m"]) * (2 if axis == "X" else 1))
                    if found is None or cost < found[0]:
                        found = (cost, r)
        if not found:
            why.append(f"no motor + belt + pulley in the parts set drives the {axis} axis ({m_move:.1f} kg at {d['a_xy']} m/s2)")
        best[axis] = found[1] if found else None
    foundz = None
    for motor, screw in product(motors, screws):
        r = screw_axis(d, st["m_load"] - st["m_carriage"] - st["m_z_col"] + t["mass"] * 0, t["f_down"], motor, screw)
        if r["pass_motor"] and r["pass_axial"] and r["pass_buckling"] and r["self_locking"]:
            cost = motor["price_usd"] + screw["price_usd"] * (d["z_travel_m"] + 0.2)
            if foundz is None or cost < foundz[0]:
                foundz = (cost, r)
    if not foundz:
        why.append("no motor + leadscrew in the parts set lifts the tool head self-locking (it would drop when unpowered, or buckle)")
    best["Z"] = foundz[1] if foundz else None
    return best, why


# ------------------------------------------------------------------ board, supply, water, power
def pick_electronics(d, drives, lib):
    motors = {a: next(m for m in lib.values() if m["id"] == drives[a]["motor"]) for a in "XYZ"}
    need_i = max(m["perf"]["rated_current_a"] for m in motors.values())
    vmot = max(m["perf"]["voltage_v"] for m in motors.values())
    boards = P.candidates(lib, "board", lambda b: b["perf"]["axes"] >= 4 and b["perf"]["current_a_per_axis"] >= need_i * 0.9 and b["perf"]["voltage_min_v"] <= vmot <= b["perf"]["voltage_max_v"])
    # supply: must carry all motors energised at 0.5 V I (chopper drive), plus pump/valve and board, with 30 % headroom
    ptot = sum(0.5 * m["perf"]["voltage_v"] * m["perf"]["rated_current_a"] for m in motors.values()) + d.get("_water_w", 0.0) + 5.0
    psus = P.candidates(lib, "psu", lambda p: p["perf"]["voltage_v"] >= vmot * 0.99 and p["perf"]["power_w"] >= 1.3 * ptot)
    return {"motors": {a: m["id"] for a, m in motors.items()}, "board": boards[0] if boards else P.custom("board", {"axes": 4, "current_a_per_axis": need_i, "voltage_v": vmot}, "no controller board in the parts set carries these motors"),
            "psu": psus[0] if psus else P.custom("psu", {"power_w": 1.3 * ptot, "voltage_v": vmot}, "no supply in the parts set carries this load"), "bus_v": vmot, "p_peak_w": ptot}


def pick_water(d, spec, lib):
    q = d["q_need_lpm"]
    if not q:
        return None
    src = spec["water"]["source"]
    if src == "tank":
        c = P.candidates(lib, "pump", lambda p: p["perf"]["flow_lpm"] >= q and p["perf"]["pressure_kpa"] >= 150)
        part = c[0] if c else P.custom("pump", {"flow_lpm": q, "pressure_kpa": 150}, "no pump in the parts set")
    else:
        c = P.candidates(lib, "valve", lambda p: p["perf"]["flow_lpm"] >= q)
        part = c[0] if c else P.custom("valve", {"flow_lpm": q}, "no valve in the parts set")
    flow = min(part["perf"].get("flow_lpm", q), 2.0 * q)
    return {"source": src, "part": part, "q_lpm": q, "delivered_lpm": flow, "water_w": part["perf"].get("power_w", 0.0)}


def pick_energy(spec, loads, lib):
    """solar + battery from the energy the sim says a day costs. Battery and panel are chosen by what they DO (Wh/kg, C-rate, W/m2, $/kWh):
    a better cell added to the data set changes this choice and nothing else."""
    if spec["power"]["source"] != "solar":
        return {"source": "mains", "note": "plugged in: the supply is the only power part"}
    e_day = loads["e_day_wh"]
    p_pk = loads["p_peak_w"]
    days, sun = spec["power"]["autonomy_days"], spec["power"]["sun_hours"]
    best = None
    for b in P.of_kind(lib, "battery"):
        pb = b["perf"]
        eff = 0.9                                                        # DC-DC and wiring
        wh_usable_needed = e_day * days / eff
        wh_energy = wh_usable_needed / (pb["usable_fraction"] * pb.get("cold_derate", 0.8))
        wh_power = p_pk / eff / pb["c_cont"]
        wh = max(wh_energy, wh_power)
        mass = wh / pb["specific_energy_wh_kg"]
        cost = wh / 1000.0 * pb["price_usd_per_kwh"]
        life_years = pb["cycles"] / 365.0 / min(1.0, 1.0 / max(days, 1.0) * 0.5 + 0.5)          # one partial cycle a day
        row = {"battery": b["id"], "capacity_wh": wh, "mass_kg": mass, "price_usd": cost, "sized_by": "energy" if wh_energy >= wh_power else "power (C-rate)", "life_years": life_years, "c_used": p_pk / eff / wh}
        score = cost / max(1.0, min(life_years, 8.0)) * 8.0              # price per 8 years of service, so a pack that dies in a season does not look cheap
        if best is None or score < best[0]:
            best = (score, row)
    pv = None
    for s in P.of_kind(lib, "solar"):
        w_needed = e_day / eff_pv(sun)
        area = w_needed / s["perf"]["power_density_w_m2"]
        row = {"panel": s["id"], "watts": w_needed, "area_m2": area, "mass_kg": area * s["perf"]["mass_kg_m2"], "price_usd": w_needed * s["perf"]["price_usd_per_w"]}
        if pv is None or row["price_usd"] < pv["price_usd"]:
            pv = row
    return {"source": "solar", "battery": best[1] if best else None, "panel": pv, "e_day_wh": e_day, "sun_hours": sun, "autonomy_days": days}


def eff_pv(sun_hours):
    return sun_hours * 0.75        # array to battery to load: charge controller, wiring, dust, temperature


# ------------------------------------------------------------------ the whole sizing
def design(spec, lib, loads=None, exclude=(), knobs=None):
    """spec -> design dict (parts, numbers, checks) or an infeasible report. exclude: part ids not to use (for the auto-revise loop)."""
    d = derive(spec, **(knobs or {}))
    lib = {k: v for k, v in lib.items() if k not in exclude}
    wat = pick_water(d, spec, lib)
    d["_water_w"] = wat["water_w"] if wat else 0.0
    profs = P.candidates(lib, "profile", lambda p: P.usable(p, ["ix_mm4", "iy_mm4", "mass_kg_m", "w_mm", "h_mm"]), key=lambda p: (p["price_usd"] or 0, p["perf"]["mass_kg_m"]))
    wheels = P.candidates(lib, "wheel", lambda p: P.usable(p, ["load_n", "bore_mm", "diameter_mm"]) and p["perf"].get("type") != "rover")
    if not profs or not wheels:
        return {"feasible": False, "why": ["parts set has no structural profile or no wheel"], "derived": d}
    combos = []
    for beam, leg, wheel in product(profs, profs, wheels):
        rail = beam                                                   # structure check uses a tube-sized rail; the real rail is re-picked below with the motor frame
        for wb in WB:
            s = structure(d, beam, leg, wheel, rail, wb)
            rows = structure_ok(d, s, beam, leg, wheel, rail)
            if all(r["pass"] for r in rows if r["name"] != "rail_deflection"):
                cost = beam["price_usd"] * d["beam_len_m"] + 2 * leg["price_usd"] * (s["leg_h_m"] + d["z_travel_m"]) + 8 * wheel["price_usd"] + 60 * wb
                combos.append((cost, beam, leg, wheel, s, rows, wb))
                break
    if not combos:
        near = None
        for beam, leg, wheel in product(profs, profs, wheels):
            s = structure(d, beam, leg, wheel, beam, WB[-1])
            rows = structure_ok(d, s, beam, leg, wheel, beam)
            n = sum(not r["pass"] for r in rows)
            if near is None or n < near[0]:
                near = (n, [r for r in rows if not r["pass"]])
        return {"feasible": False, "why": ["no beam, leg and wheel in the parts set pass the structural checks"] + [f"nearest miss: {r['name']} {r['value']} vs {r['limit']} {r['unit']}" for r in near[1]], "derived": d}
    combos.sort(key=lambda c: c[0])
    last_why = []
    for cost, beam, leg, wheel, s, rows, wb in combos[:12]:
        def rail_pick(frame_mm, _beam=beam, _wheel=wheel, _s=s, _wb=wb):
            for r in profs:
                if r["perf"]["h_mm"] >= frame_mm / 2 + 12 and r["perf"]["w_mm"] >= _wheel["perf"]["width_mm"] + 8:
                    rs = structure(d, beam, leg, wheel, r, _wb)
                    if rs["rail_defl_mm"] <= d["accuracy_mm"] / 6 and rs["axle_sigma_mpa"] <= 640 / 2.5:
                        return r
            return None
        # rail depends on the X motor frame: pick drives with a rail that exists for that frame
        drives, why = pick_drives(d, s, lib, lambda fr: rail_pick(fr) is not None)
        if why or not all(drives.values()):
            last_why = why
            continue
        fx = next(m for m in lib.values() if m["id"] == drives["X"]["motor"])["perf"]["frame_mm"]
        rail = rail_pick(fx)
        s = structure(d, beam, leg, wheel, rail, wb)
        rows = structure_ok(d, s, beam, leg, wheel, rail)
        if not all(r["pass"] for r in rows):
            continue
        elec = pick_electronics(d, drives, lib)
        wheels_n = 8                                                   # 2 per end plate + 4 on the carriage
        out = {"feasible": True, "derived": d, "structure": s, "structure_checks": rows, "drives": drives, "electronics": elec, "water": wat,
               "pick": {"beam": beam, "leg": leg, "wheel": wheel, "rail": rail, "belt_x": next(b for b in lib.values() if b["id"] == drives["X"]["belt"]),
                        "belt_y": next(b for b in lib.values() if b["id"] == drives["Y"]["belt"]),
                        "screw": next(b for b in lib.values() if b["id"] == drives["Z"]["screw"]), "motors": {a: next(m for m in lib.values() if m["id"] == drives[a]["motor"]) for a in "XYZ"}},
               "wheels_n": wheels_n}
        return out
    return {"feasible": False, "why": last_why or ["no drive combination passes"], "derived": d}
