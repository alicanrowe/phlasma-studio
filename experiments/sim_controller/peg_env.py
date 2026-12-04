"""Blind peg-in-slot insertion (task 2). Same SO-ARM101 URDF, same servo model, planar (lift/elbow/wrist).
The policy sees ONLY joint angles, velocities and its own commanded targets: no camera, no force sensor (cf. the blind-insertion line of work from sim).
Hole = slot in a plate (two walls + two 45-degree chamfer wedges). Design variables the judge can vary: clearance, chamfer, servo stiffness Kp."""
import numpy as np, mujoco, arm_env as A
from scipy.optimize import least_squares
R_PEG, L_PEG, DEPTH, T_EP, T_DESC = 0.006, 0.05, 0.012, 5.0, 1.4

def build(clear, chamfer):
    spec = A.load_spec(); spec.option.timestep = A.DT
    fr = [b for b in spec.bodies if b.name == "gripper_frame_link"][0]
    g = fr.add_geom(); g.type = mujoco.mjtGeom.mjGEOM_CYLINDER; g.fromto = [0, 0, 0, L_PEG, 0, 0]; g.size = [R_PEG, 0, 0]; g.mass = 0.0005; g.friction = [0.3, 0.005, 0.0001]; g.contype = 1; g.conaffinity = 1
    plate = spec.worldbody.add_body(name="plate", pos=[0.3, 0, 0.0], mocap=True)
    w, t, hh, wy = R_PEG + clear, 0.01, 0.02, 0.05
    for s in (-1, 1):
        def box(half, pos):
            b = plate.add_geom(); b.type = mujoco.mjtGeom.mjGEOM_BOX; b.size = half; b.pos = pos; b.friction = [0.3, 0.005, 0.0001]; b.contype = 1; b.conaffinity = 1; return b
        c = chamfer; H = 0.04
        if c <= 0: box([t, wy, hh], [s * (w + t), 0, -hh])
        else:      # wall with its inner top corner cut: lower block, upper outer block, and a 45-degree ramp block filling the material side of the cut line
            box([t, wy, (H - c) / 2], [s * (w + t), 0, -(H + c) / 2])
            box([(2 * t - c) / 2, wy, c / 2], [s * (w + c + (2 * t - c) / 2), 0, -c / 2])
            r = box([c * 0.7071, wy, 0.003], [s * (w + c / 2 + 0.003 * 0.7071), 0, -c / 2 - 0.003 * 0.7071])
            th = -s * np.pi / 4; r.quat = [np.cos(th / 2), 0, np.sin(th / 2), 0]
    for gg in [g] + list(plate.geoms): gg.solref = [0.004, 1.0]; gg.solimp = [0.95, 0.99, 0.001, 0.5, 2]      # stiff contact so walls are solid for the servo forces here
    m = spec.compile(); m.dof_armature[:] = A.ARMATURE; return m

class Peg:
    def __init__(self, clear, chamfer):
        self.clear, self.chamfer = clear, chamfer; self.m = build(clear, chamfer); self.d = mujoco.MjData(self.m)
        n = lambda t, k: mujoco.mj_name2id(self.m, t, k); O = mujoco.mjtObj
        self.jid = [n(O.mjOBJ_JOINT, j) for j in A.ACT]; self.qa = [self.m.jnt_qposadr[j] for j in self.jid]; self.va = [self.m.jnt_dofadr[j] for j in self.jid]
        self.fixed = [self.m.jnt_dofadr[n(O.mjOBJ_JOINT, j)] for j in ["shoulder_pan", "wrist_roll", "gripper"]]
        self.tcp = n(O.mjOBJ_BODY, "gripper_frame_link"); self.plate = n(O.mjOBJ_BODY, "plate"); self.mocap = self.m.body_mocapid[self.plate]
        self.lo = self.m.jnt_range[self.jid, 0]; self.hi = self.m.jnt_range[self.jid, 1]
    def tip(self):
        R = self.d.xmat[self.tcp].reshape(3, 3); return self.d.xpos[self.tcp] + R[:, 0] * L_PEG
    def ik(self, x, z, q_init=(0.2, -0.2, 0.0)):
        """peg vertical (lift+elbow+wrist = 0), tip at (x, 0, z)."""
        def f(q2):
            q = np.array([q2[0], q2[1], -q2[0] - q2[1]]); self.d.qpos[:] = 0; self.d.qpos[self.qa] = q; mujoco.mj_kinematics(self.m, self.d); t = self.tip(); return [t[0] - x, t[2] - z]
        r = least_squares(f, q_init[:2]); q = np.array([r.x[0], r.x[1], -r.x[0] - r.x[1]]); return q, float(np.linalg.norm(r.fun))

def rollout(env, policy, rng, kp=A.KP, nominal=False):
    m, d = env.m, env.d
    mujoco.mj_resetData(m, d)
    x_h = rng.uniform(0.27, 0.36); z_top = rng.uniform(0.02, 0.06)                         # nominal hole position the policy is told
    err_x = 0.0 if nominal else rng.normal(0, 0.003)                                        # true hole offset it is NOT told (3 mm sd)
    tilt = 0.0 if nominal else rng.normal(0, 0.015)                                         # calibration error in wrist angle (rad), not told
    q_above, e1 = env.ik(x_h, z_top + 0.03); q_ins, e2 = env.ik(x_h, z_top - DEPTH - 0.003, q_above[:2])
    if max(e1, e2) > 2e-3 or np.any(q_ins < env.lo + .02) or np.any(q_ins > env.hi - .02): return None
    d.mocap_pos[env.mocap] = [x_h + err_x, 0, z_top]
    cap = A.DESIGNS["so101_12v"] * A.DERATE; m.dof_damping[:] = 0.0; m.dof_frictionloss[env.va] = 0.0 if nominal else rng.uniform(0, 0.03, 3)
    q0 = q_above + np.array([0.0, 0.0, 0.0]) + (0 if nominal else rng.normal(0, 0.02, 3)); d.qpos[env.qa] = q0; tgt = q0.copy()
    n_ctrl = int(T_EP / (A.DT * A.SUB)); prev_a = np.zeros(3); best_depth = -1.0; min_d = 1.0; sn = 0.0 if nominal else 0.005
    for k in range(n_ctrl):
        ph = (k * A.DT * A.SUB) / T_EP; goal = q_above if k * A.DT * A.SUB < T_DESC else q_ins
        q = d.qpos[env.qa] + rng.normal(0, sn, 3); qd = d.qvel[env.va] + rng.normal(0, 2 * sn, 3)
        obs = np.concatenate([q, qd, goal - q, tgt - q, prev_a, [ph]])
        a = np.clip(policy(obs), -1, 1); tgt = np.clip(tgt + 0.02 * a, env.lo, env.hi); prev_a = a
        for _ in range(A.SUB):
            qq = d.qpos[env.qa]; vv = d.qvel[env.va]
            tau = np.clip(kp * (tgt + np.array([0, 0, tilt]) - qq) - A.KD * vv, -cap, cap)     # wrist encoder offset = calibration error
            d.qfrc_applied[:] = 0; d.qfrc_applied[env.va] = tau
            for f in env.fixed: d.qfrc_applied[f] = -20.0 * d.qpos[f] - 1.0 * d.qvel[f]
            mujoco.mj_step(m, d)
        tp = env.tip(); depth = (z_top - tp[2]) if abs(tp[0] - (x_h + err_x)) < env.clear + R_PEG + 0.003 else -0.05
        best_depth = max(best_depth, depth); min_d = min(min_d, np.hypot(tp[0] - (x_h + err_x), tp[2] - (z_top - DEPTH)))
    tp = env.tip(); final_depth = z_top - tp[2]
    ok = bool(final_depth >= DEPTH - 0.001 and abs(tp[0] - (x_h + err_x)) < env.clear + R_PEG)
    return dict(ok=ok, final_depth=float(final_depth), best_depth=float(best_depth), dist=float(min_d))
