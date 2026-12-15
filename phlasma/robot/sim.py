"""Physics-in-the-loop judge for the gantry: MuJoCo rigid-body model of the three sliding axes (masses from the CAD, reflected rotor
inertia, rolling friction, tool process forces) driven by the same controller that is written out as control software
(trapezoid references, feed-forward + PD, force limited by each motor's own speed-torque curve). The whole watering or weeding
pass is run; the verdict comes from what the model did, not from a rule.

What the model leaves out (and the evidence record says so): belt stretch, backlash, stepper resonance and lost steps (a force
beyond the pull-out curve is simply clipped, which shows up as tracking error), wind, wheel flat spots."""
import math

import numpy as np

from . import parts as P

G = 9.80665


def mjcf(masses, ranges, damping, loss, armature):
    mx, my, mz = masses
    lx, ly, lz = ranges
    return f"""<mujoco><option timestep="0.002" gravity="0 0 -{G}" integrator="implicitfast"/>
<worldbody>
 <body name="gx"><joint name="jx" type="slide" axis="1 0 0" range="0 {lx}" limited="true" damping="{damping[0]}" frictionloss="{loss[0]}" armature="{armature[0]}"/>
  <geom type="box" size="0.05 0.05 0.05" mass="{mx}" contype="0" conaffinity="0"/>
  <body name="gy"><joint name="jy" type="slide" axis="0 1 0" range="0 {ly}" limited="true" damping="{damping[1]}" frictionloss="{loss[1]}" armature="{armature[1]}"/>
   <geom type="box" size="0.05 0.05 0.05" mass="{my}" contype="0" conaffinity="0"/>
   <body name="gz"><joint name="jz" type="slide" axis="0 0 1" range="0 {lz}" limited="true" damping="{damping[2]}" frictionloss="{loss[2]}" armature="{armature[2]}"/>
    <geom type="box" size="0.05 0.05 0.05" mass="{mz}" contype="0" conaffinity="0"/>
   </body></body></body></worldbody></mujoco>"""


class Trap:
    """1-D trapezoid move list: [(x_end, v_max)] -> position, velocity, acceleration at time t."""
    def __init__(self, x0, legs, a):
        self.segs, t, x = [], 0.0, x0
        for xe, vm in legs:
            dx = xe - x
            s = 1.0 if dx >= 0 else -1.0
            D = abs(dx)
            if D < 1e-9:
                continue
            ta = vm / a
            if D < vm * ta:                       # triangle
                ta = math.sqrt(D / a)
                vp, tc = a * ta, 0.0
            else:
                vp, tc = vm, (D - vm * ta) / vm
            self.segs.append((t, x, s, a, vp, ta, tc))
            t += 2 * ta + tc
            x = xe
        self.T, self.x_end = t, x

    def at(self, t):
        if not self.segs or t >= self.T:
            return (self.x_end, 0.0, 0.0)
        for (t0, x0, s, a, vp, ta, tc) in reversed(self.segs):
            if t >= t0:
                u = t - t0
                if u < ta:
                    return (x0 + s * 0.5 * a * u * u, s * a * u, s * a)
                if u < ta + tc:
                    return (x0 + s * (0.5 * a * ta * ta + vp * (u - ta)), s * vp, 0.0)
                w = u - ta - tc
                xa = x0 + s * (0.5 * a * ta * ta + vp * tc)
                return (xa + s * (vp * w - 0.5 * a * w * w), s * (vp - a * w), -s * a)
        return (self.segs[0][1], 0.0, 0.0)


def plan(design, spec):
    """list of (phase, axis legs). Z goes to its working height first, rows are run along X at the working speed, steps between rows at rapid speed."""
    d = design["derived"]
    task = spec["task"]
    Lx, Ly, pitch, n = d["Lx"], d["Ly"], d["pitch"], d["n_rows"]
    z_work = 0.0 if "weed" in task else d["z_travel_m"] * 0.55
    v_work = 0.15 if "weed" in task else 0.25
    if d["q_need_lpm"]:                       # watering sets the speed when it is slower than the tool's own limit
        wat = design["water"]
        v_work = min(v_work, d["v_rapid"], (wat["delivered_lpm"] / 60.0) / max(1e-9, spec["water"]["l_per_m2_day"] * pitch))
    v_work = max(0.02, v_work)
    ys = [pitch / 2 + i * pitch for i in range(n)]
    xs = [0.0, Lx]
    X, Y, Z = [], [], []
    X.append((0.0, d["v_rapid"])), Y.append((ys[0], d["v_rapid"])), Z.append((z_work, d["v_z"]))
    return {"z_work": z_work, "v_work": v_work, "ys": ys, "Lx": Lx}


def run(design, spec, max_seconds=None):
    import mujoco
    d, st, dr, pk = design["derived"], design["structure"], design["drives"], design["pick"]
    t_ = d["tool"]
    pl = plan(design, spec)
    # masses of each stage
    m_z = t_["mass"] + 0.35                                    # tool head + tool plate + nut
    m_y = st["m_load"]
    m_x = st["m_total"]
    mu = 0.03
    gx_m, gy_m, gz_m = max(0.05, m_x - m_y), max(0.05, m_y - m_z), m_z
    rx, ry = dr["X"]["pulley_r_mm"] * 1e-3, dr["Y"]["pulley_r_mm"] * 1e-3
    mx = pk["motors"]
    Jx, Jy, Jz = (mx[a]["perf"]["rotor_inertia_kgcm2"] * 1e-7 + 2e-6 for a in "XYZ")
    lead = pk["screw"]["perf"]["lead_mm"] * 1e-3
    arm = (dr["X"]["n_motors"] * Jx / rx ** 2, Jy / ry ** 2, Jz / (lead / (2 * math.pi)) ** 2)
    # horizontal axes: rolling friction as Coulomb loss; vertical: screw friction handled through efficiency (a loss on the way up only)
    loss = (mu * m_x * G, mu * m_y * G, 0.0)
    damp = (1.0, 1.0, 2.0)
    model = mujoco.MjModel.from_xml_string(mjcf((gx_m, gy_m, gz_m), (d["Lx"] + 0.05, d["Ly"] + 0.05, d["z_travel_m"] + 0.02), damp, loss, arm))
    data = mujoco.MjData(model)
    dt = model.opt.timestep

    def f_avail(axis, v):
        mo = mx[axis]
        if axis == "Z":
            rpm = abs(v) / lead * 60
            T = P.torque_at(mo, rpm)
            return T * 2 * math.pi * dr["Z"]["efficiency"] / lead
        r = rx if axis == "X" else ry
        n = dr["X"]["n_motors"] if axis == "X" else 1
        rpm = abs(v) / (2 * math.pi * r) * 60
        return n * P.torque_at(mo, rpm) / r * 0.88
    # build the whole path as per-axis time-aligned trapezoids
    d_ = d
    ys, Lx = pl["ys"], pl["Lx"]
    xs_legs, ys_legs, z_legs, marks = [], [], [], []
    # phase 0: Z to work height and Y to first row (rapid), then rows
    t_cursor = 0.0
    ref = {"x": [], "y": [], "z": []}
    phases = []
    # sequential phases; each phase is a dict axis -> Trap, executed one after another
    pos = [0.0, 0.0, 0.0]
    def phase(name, tx=None, ty=None, tz=None, vx=None, vy=None, vz=None, work=False):
        legs = {}
        T = 0.0
        if tx is not None:
            legs["x"] = Trap(pos[0], [(tx, vx or d_["v_rapid"])], d_["a_xy"]); pos[0] = tx; T = max(T, legs["x"].T)
        if ty is not None:
            legs["y"] = Trap(pos[1], [(ty, vy or d_["v_rapid"])], d_["a_xy"]); pos[1] = ty; T = max(T, legs["y"].T)
        if tz is not None:
            legs["z"] = Trap(pos[2], [(tz, vz or d_["v_z"])], d_["a_z"]); pos[2] = tz; T = max(T, legs["z"].T)
        phases.append({"name": name, "legs": legs, "T": T, "work": work})
    phase("to first row", ty=ys[0], tx=0.0)
    phase("lower", tz=pl["z_work"])
    for i, y in enumerate(ys):
        if i:
            phase(f"step to row {i + 1}", ty=y)
        phase(f"row {i + 1}", tx=(Lx if i % 2 == 0 else 0.0), vx=pl["v_work"], work=True)
    phase("raise", tz=0.0)
    phase("home", tx=0.0, ty=0.0)
    T_total = sum(p["T"] for p in phases) + 1.0
    if max_seconds and T_total > max_seconds:
        return {"error": f"path takes {T_total:.0f} s, beyond max_seconds"}
    Kp = np.array([4000.0, 4000.0, 6000.0]) * np.array([max(1.0, m_x / 5), max(1.0, m_y / 3), 1.0])
    Kd = 2 * np.sqrt(Kp * np.array([m_x, m_y, m_z])) * 0.9
    m_eff = np.array([gx_m + gy_m + gz_m + arm[0], gy_m + gz_m + arm[1], gz_m + arm[2]])
    ax = ["x", "y", "z"]
    sat_max = np.zeros(3)
    err_max = np.zeros(3)
    err_work = np.zeros(3)
    ratio_max = np.zeros(3)
    ratio_track = np.zeros(3)
    energy_mech = 0.0
    t = 0.0
    trace = []
    row_time = 0.0
    work_len = 0.0
    nrows_done = 0
    t_phase0 = 0.0
    qvel_prev = np.zeros(3)
    for ph in phases:
        steps = int(math.ceil(ph["T"] / dt)) + 1
        for k in range(steps):
            tt = min(k * dt, ph["T"])
            r = np.array([ph["legs"][a].at(tt) if a in ph["legs"] else (None, 0.0, 0.0) for a in ax], dtype=object)
            ref_p = np.array([data_p if (data_p := r[i][0]) is not None else None for i in range(3)], dtype=object)
            # axes not in this phase hold their last reference
            for i, a in enumerate(ax):
                if ref_p[i] is None:
                    ref_p[i] = pos_hold[i] if "pos_hold" in locals() else 0.0
            q, qd = data.qpos[:3].copy(), data.qvel[:3].copy()
            rp = np.array([float(x) for x in ref_p])
            rv = np.array([r[i][1] for i in range(3)], dtype=float)
            ra = np.array([r[i][2] for i in range(3)], dtype=float)
            F = m_eff * ra + (np.array([damp[0], damp[1], damp[2]]) * rv) + Kp * (rp - q) + Kd * (rv - qd)
            F[2] += gz_m * G / max(0.15, dr["Z"]["efficiency"]) * 0.0 + m_z * G         # gravity feed-forward on the lift
            if ph["work"]:
                F[0] -= t_["f_drag"] * np.sign(qd[0] if abs(qd[0]) > 1e-4 else rv[0]) if t_["f_drag"] else 0.0 * 0
                F[2] -= 0.0
            lim = np.array([f_avail("X", qd[0]), f_avail("Y", qd[1]), f_avail("Z", qd[2])])
            ratio_cmd = np.abs(F) / np.maximum(lim, 1e-9)
            Fc = np.clip(F, -lim, lim)
            # process forces act on the tool (not through the motors): drag opposes motion, downward push loads the lift
            ext = np.zeros(3)
            if ph["work"]:
                ext[0] = -t_["f_drag"] * (1.0 if rv[0] >= 0 else -1.0) if t_["f_drag"] else 0.0
                ext[2] = -t_["f_down"]
            data.qfrc_applied[:3] = Fc + ext
            mujoco.mj_step(model, data)
            err = np.abs(rp - data.qpos[:3])
            err_max = np.maximum(err_max, err)
            if ph["work"]:
                err_work = np.maximum(err_work, err)
                row_time += dt
            ratio_max = np.maximum(ratio_max, ratio_cmd)
            if np.max(np.abs(Fc[:2])) > 0 or True:
                energy_mech += float(np.sum(np.abs(Fc * data.qvel[:3]))) * dt
            t += dt
            pos_hold = rp.copy()
            if int(t / 0.25) != int((t - dt) / 0.25):
                trace.append([round(t, 2)] + [round(float(x), 4) for x in data.qpos[:3]] + [round(float(x), 3) for x in Fc])
        pos_hold = np.array([pos[0], pos[1], pos[2]]) if False else pos_hold
        if ph["work"]:
            nrows_done += 1
            work_len += abs(pos[0] - (0.0 if True else 0.0)) * 0
    # settle
    final_err = np.abs(pos_hold - data.qpos[:3])
    work_len = nrows_done * Lx
    wat = design["water"]
    water_l = (wat["delivered_lpm"] / 60.0 * row_time) if wat else 0.0
    return {
        "duration_s": t, "work_s": row_time, "rows": nrows_done, "v_work_ms": pl["v_work"], "z_work_m": pl["z_work"],
        "max_tracking_error_mm": [round(float(e) * 1e3, 3) for e in err_max], "work_tracking_error_mm": [round(float(e) * 1e3, 3) for e in err_work],
        "force_ratio_max": [round(float(x), 3) for x in ratio_max], "mech_energy_wh": energy_mech / 3600.0,
        "water_delivered_l": water_l, "depth_l_per_m2": water_l / d["area"] if d["area"] else 0.0,
        "final_error_mm": [round(float(e) * 1e3, 3) for e in final_err], "trace": trace, "phases": [(p["name"], round(p["T"], 2)) for p in phases],
        "masses_kg": {"x_stage": gx_m, "y_stage": gy_m, "z_stage": gz_m},
    }
