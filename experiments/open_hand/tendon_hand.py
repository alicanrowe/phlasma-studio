"""Braided-tendon version of PHLASMA's own hand finger drive: cable stretch and creep modelled with MuJoCo spring tendons. ORIGINAL design and model.
Nothing from any vendor is used; vendor claims about braided-tendon hands are unverified marketing and are not inputs here.

Per finger: spool (slide joint, force limited like a current-limited servo) -> unilateral cable (MuJoCo fixed tendon with spring deadband: pulls, never pushes) -> two joints through moment arms r1, r2.
  stretch: cable axial stiffness k = E A / L  (E, A, L below are CLASS ESTIMATES for a 1.2 mm UHMWPE braid, not measured)
  creep:   permanent lengthening  eps_c = C * (T / T_break) * ln(1 + t / t0)  (log-time creep, C and t0 assumed), applied by moving the cable's slack point every control step
  time warp: after the lift the sim holds for a second; `warp` maps sim seconds to real hold seconds for the creep clock (so 'one hour of holding' is run in the same 1 s of physics).
Modes:  rigid  = the original ideal force-controlled tendon (hand_env), the baseline
        servo  = spool pulls with force cap u*F (current-limited); stretch and creep eat spool travel, tension is held by the servo while travel remains
        locked = spool position is frozen after the lift (brake or non-backdrivable drive): creep relaxes the tension"""
import numpy as np, mujoco, json, sys, os, multiprocessing as mp
import hand_env as H
EA_N, LPATH_M, T_BREAK_N, C_CREEP, T0_S, S_MAX_M = 28e3, 0.25, 1150.0, 0.02, 1.0, 0.030
BRAKE_N = 1500.0                           # holding force of the brake or non-backdrivable drive (assumed; well above any tension here)
K_T = EA_N / LPATH_M                       # N/m
def mjcf(**kw):
    x = H.mjcf(**kw); r1, r2 = kw.get("r1", 0.008), kw.get("r2", 0.006)
    spools = "".join(f'<body name="spool{i}" pos="0 0 0.02"><joint name="s{i}" type="slide" axis="0 0 1" range="0 {S_MAX_M}" damping="400" armature="1.0" solreflimit="0.01 1" solimplimit="0.99 0.999 0.001"/><geom type="sphere" size="0.002" mass="0.01" contype="0" conaffinity="0"/></body>' for i in range(3))
    x = x.replace('<geom type="cylinder" size="0.06 0.01" pos="0 0 0.01" mass="0.35"/>', '<geom type="cylinder" size="0.06 0.01" pos="0 0 0.01" mass="0.35"/>' + spools, 1)
    tend = "".join(f'<fixed name="t{i}" stiffness="{K_T}" springlength="0 1e9"><joint joint="j1_{i}" coef="{r1}"/><joint joint="j2_{i}" coef="{r2}"/><joint joint="s{i}" coef="-1"/></fixed>' for i in range(3))
    import re
    x = re.sub(r"<tendon>.*?</tendon>", f"<tendon>{tend}</tendon>", x, flags=re.S)
    act = "".join(f'<position name="sp{i}" joint="s{i}" kp="20000" ctrlrange="0 {S_MAX_M}" forcerange="-100 100"/>' for i in range(3))
    x = re.sub(r'<actuator>.*?<position name="lift_pos"', f'<actuator>{act}<position name="lift_pos"', x, flags=re.S)
    return x
class THand(H.Hand):
    def __init__(self, **kw):
        self.kw = kw; self.tip_off = kw.get('L1', H.L1) + kw.get('L2', H.L2) - (H.L1 + H.L2)
        self.m = mujoco.MjModel.from_xml_string(mjcf(**kw)); self.d = mujoco.MjData(self.m)
        n = lambda t, k: mujoco.mj_name2id(self.m, t, k); O = mujoco.mjtObj
        self.obj = n(O.mjOBJ_BODY, "obj"); self.hand = n(O.mjOBJ_BODY, "hand"); self.og = n(O.mjOBJ_GEOM, "og")
        self.lift = n(O.mjOBJ_JOINT, 'lift'); self.lq = self.m.jnt_qposadr[self.lift]
        self.jq = [self.m.jnt_qposadr[n(O.mjOBJ_JOINT, f"j{k}_{i}")] for i in range(3) for k in (1, 2)]
        self.jv = [self.m.jnt_dofadr[n(O.mjOBJ_JOINT, f"j{k}_{i}")] for i in range(3) for k in (1, 2)]
        for i in range(3):
            da = self.m.jnt_dofadr[n(O.mjOBJ_JOINT, f's{i}')]; self.m.dof_solref[da] = [0.004, 1.0]; self.m.dof_solimp[da] = [0.999, 0.9999, 0.001, 0.5, 2.0]     # stiff brake
        self.sq = [self.m.jnt_qposadr[n(O.mjOBJ_JOINT, f"s{i}")] for i in range(3)]
        self.act_sp = [n(O.mjOBJ_ACTUATOR, f"sp{i}") for i in range(3)]; self.act_lift = n(O.mjOBJ_ACTUATOR, "lift_pos")
def rollout(h, mode, F_N, rng, mass=None, warp=1.0, retension_s=None, nominal=False, trigger_frac=None, sense_sd=0.0, T_CLOSE=1.2, T_LIFT=0.8, T_HOLD=1.0):
    """F_N: tension cap per finger (N). Same object, friction, placement randomisation and success rule as hand_env.rollout."""
    m, d = h.m, h.d; mujoco.mj_resetData(m, d); DT, SUB = H.DT, H.SUB
    r = 0.03 if nominal else rng.uniform(0.022, 0.036); mass = (rng.uniform(0.05, 0.6) if mass is None else mass); mu = 1.0 if nominal else rng.uniform(0.4, 1.2)
    m.geom_size[h.og] = [r, 0.04, 0]; m.body_mass[h.obj] = mass; m.body_inertia[h.obj] = [mass * (3 * r * r + 0.0064) / 12] * 2 + [mass * r * r / 2]; m.geom_friction[:, 0] = mu
    off = np.zeros(2) if nominal else rng.normal(0, 0.004, 2)
    d.qpos[m.jnt_qposadr[m.body_jntadr[h.obj]]:][:3] = [off[0], off[1], -0.12]; d.qpos[h.lq] = h.tip_off; mujoco.mj_forward(m, d)
    n = int((T_CLOSE + T_LIFT + T_HOLD) / (DT * SUB)); lift_t0 = int(T_CLOSE / (DT * SUB)); u = 0.0; z = []; creep = np.zeros(3); t_ctrl = DT * SUB; last_ret = lift_t0 * t_ctrl; ret_left = 0; n_ret = 0
    m.dof_frictionloss[[m.jnt_dofadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f's{i}')] for i in range(3)]] = 0.0
    m.tendon_lengthspring[:, 0] = 0.0; m.tendon_lengthspring[:, 1] = 1e9; maxs = 0.0
    for k in range(n):
        u = min(1.0, u + 0.1)                                    # same ramp the hand_env policy gets (all fingers pull, command ramps to 1)
        for i in range(3):
            tl = d.ten_length[i]; T = K_T * max(0.0, m.tendon_lengthspring[i, 0] - tl)
            t_real = k * t_ctrl if k < lift_t0 else lift_t0 * t_ctrl + warp * (k - lift_t0) * t_ctrl     # real time: the close is real time, the hold after the lift is `warp` x faster
            if T > 0:
                new = C_CREEP * (T / T_BREAK_N) * np.log1p(t_real / T0_S) * LPATH_M
                creep[i] = max(creep[i], new); m.tendon_lengthspring[i, 0] = -creep[i]
        for i in range(3):
            a = h.act_sp[i]
            if mode == "locked" and trigger_frac and k >= lift_t0 and i == 0:   # closed loop: retension when the sensed tension (load cell or motor current, noise sense_sd as a fraction) falls below trigger_frac x the tension at lift-off
                Ts = [K_T * max(0.0, m.tendon_lengthspring[j, 0] - d.ten_length[j]) for j in range(3)]
                if k == lift_t0: T_ref = min(Ts)
                if k > lift_t0 and ret_left == 0 and min(Ts) * (1 + sense_sd * rng.normal()) < trigger_frac * T_ref: ret_left = 3; n_ret += 1
            if mode == "locked" and retension_s and k >= lift_t0:
                t_now = lift_t0 * t_ctrl + warp * (k - lift_t0) * t_ctrl
                if i == 0 and ret_left == 0 and t_now - last_ret >= retension_s: ret_left = 3; last_ret = t_now; n_ret += 1
            retensioning = mode == "locked" and ret_left > 0
            if mode == "servo" or (mode == "locked" and k < lift_t0) or retensioning:
                if retensioning: m.dof_frictionloss[m.jnt_dofadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"s{i}")]] = 0.0
                m.actuator_forcerange[a] = [-u * F_N, u * F_N]; d.ctrl[a] = S_MAX_M
            else:                                                 # locked: freeze the spool where it is
                m.actuator_forcerange[a] = [0.0, 0.0]; m.dof_frictionloss[m.jnt_dofadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"s{i}")]] = BRAKE_N   # brake / non-backdrivable drive
        if ret_left > 0: ret_left -= 1
        d.ctrl[h.act_lift] = h.tip_off + (0.0 if k < lift_t0 else 0.04 * min(1.0, (k - lift_t0) / (T_LIFT / (DT * SUB))))
        for _ in range(SUB): mujoco.mj_step(m, d)
        if not np.isfinite(d.qpos).all(): return dict(ok=False, drop=1.0)
        maxs = max(maxs, max(d.qpos[q] for q in h.sq)); z.append(d.xpos[h.obj][2] - d.xpos[h.hand][2])
    rel = np.array(z); ok = bool(abs(rel[-1] - rel[lift_t0 - 1]) < 0.012 and d.xpos[h.obj][2] > -0.14)
    return dict(ok=ok, drop=float(rel[-1] - rel[lift_t0 - 1]), spool_max_mm=maxs * 1000, creep_mm=float(creep.max() * 1000), retensions=n_ret, mass=mass)
