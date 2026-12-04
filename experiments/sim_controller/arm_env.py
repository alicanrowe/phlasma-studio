"""Pick-and-hold task for a servo arm in MuJoCo, built from a published URDF read as DATA at run time.
The URDF is fetched, visual/collision meshes stripped (inertials only), a payload point mass is added at the gripper frame.
Servo model: position target -> PD -> torque saturated at derate x stall (STS3215 overload protection, same numbers the static judge uses)."""
import re, sys, numpy as np, mujoco, urllib.request, os
URDF_URL = "https://raw.githubusercontent.com/TheRobotStudio/SO-ARM100/main/Simulation/SO101/so101_new_calib.urdf"  # Apache-2.0
CACHE = os.path.join(os.path.dirname(__file__), ".so101_noviz.urdf")   # not committed
ACT = ["shoulder_lift", "elbow_flex", "wrist_flex"]           # driven joints; pan/roll/gripper held at 0 (planar task)
DESIGNS = {"so101_7v4": 16.5 * 0.0980665, "so101_12v": 30 * 0.0980665}  # stall N.m from the README
DERATE, KP, KD, DT, SUB, T_EP, T_HOLD = 0.8, 12.0, 0.6, 0.002, 10, 5.0, 1.5
ARMATURE = 0.02   # kg.m2 reflected rotor inertia of a geared servo (STS3215 ~345:1); an assumption, not a vendor number

def load_spec():
    if not os.path.exists(CACHE):
        s = urllib.request.urlopen(URDF_URL).read().decode()
        s = re.sub(r"<visual>.*?</visual>", "", s, flags=re.S); s = re.sub(r"<collision>.*?</collision>", "", s, flags=re.S)
        open(CACHE, "w").write(s)
    spec = mujoco.MjSpec.from_file(CACHE)
    spec.option.timestep = DT; spec.compiler.fusestatic = False   # keep the payload body alive so its mass can be set per episode
    fr = [b for b in spec.bodies if b.name == "gripper_frame_link"][0]
    p = fr.add_body(name="payload", pos=[0, 0, 0]); p.mass = 0.001; p.inertia = [1e-6] * 3; p.explicitinertial = True
    return spec

class Arm:
    def __init__(self):
        self.m = load_spec().compile(); self.d = mujoco.MjData(self.m)
        n = lambda t, k: mujoco.mj_name2id(self.m, t, k)
        self.jid = [n(mujoco.mjtObj.mjOBJ_JOINT, j) for j in ACT]; self.qa = [self.m.jnt_qposadr[j] for j in self.jid]; self.va = [self.m.jnt_dofadr[j] for j in self.jid]
        self.fixed = [self.m.jnt_dofadr[n(mujoco.mjtObj.mjOBJ_JOINT, j)] for j in ["shoulder_pan", "wrist_roll", "gripper"]]
        self.pay = n(mujoco.mjtObj.mjOBJ_BODY, "payload"); assert self.pay > 0, 'payload body missing'; self.tcp = n(mujoco.mjtObj.mjOBJ_BODY, "gripper_frame_link")
        self.lo = self.m.jnt_range[self.jid, 0]; self.hi = self.m.jnt_range[self.jid, 1]
        self.m.dof_armature[:] = ARMATURE; self.base_damp = self.m.dof_damping.copy()
    def tcp_of(self, q):
        self.d.qpos[:] = 0; self.d.qpos[self.qa] = q; mujoco.mj_kinematics(self.m, self.d); return self.d.xpos[self.tcp].copy()
    def sample_goal(self, rng):
        for _ in range(100):
            q = np.array([rng.uniform(-1.2, 0.9), rng.uniform(-1.4, 1.2), rng.uniform(-1.2, 1.2)])
            if not (np.all(q > self.lo + .05) and np.all(q < self.hi - .05)): continue
            self.d.qpos[:] = 0; self.d.qpos[self.qa] = q; self.m.body_mass[self.pay] = 1e-3; mujoco.mj_forward(self.m, self.d)
            if abs(self.d.qfrc_bias[self.va][0]) >= 0.35: return q       # only demanding (stretched-out) holds
        return np.zeros(3)

def rollout(env, policy, stall, payload, rng, noise=True, nominal=False):
    """policy(obs)->action in [-1,1]^3 (change of position target per control step, up to 0.06 rad). Returns dict."""
    m, d = env.m, env.d
    mujoco.mj_resetData(m, d)
    cap = stall * DERATE * (1.0 if nominal else rng.uniform(0.8, 1.0))                   # motor strength / supply sag
    m.dof_damping[:] = env.base_damp + (0.0 if nominal else rng.uniform(0.0, 0.05))     # joint friction/damping
    m.dof_frictionloss[env.va] = 0.0 if nominal else rng.uniform(0.0, 0.03, 3)
    qg = env.sample_goal(rng); goal_tcp = env.tcp_of(qg)
    m.body_mass[env.pay] = max(payload, 1e-3)      # after sample_goal, which resets it
    mujoco.mj_resetData(m, d)
    q0 = np.array([-1.5, 1.5, 0.9]) + (0 if nominal else rng.normal(0, 0.03, 3)); q0 = np.clip(q0, env.lo + .02, env.hi - .02)
    d.qpos[env.qa] = q0; tgt = q0.copy(); sn = 0.0 if (nominal or not noise) else 0.01
    n_ctrl = int(T_EP / (DT * SUB)); hold_from = int((T_EP - T_HOLD) / (DT * SUB)); errs = []; peak = 0.0; prev_a = np.zeros(3)
    for k in range(n_ctrl):
        q = d.qpos[env.qa] + rng.normal(0, sn, 3); qd = d.qvel[env.va] + rng.normal(0, 2 * sn, 3)
        obs = np.concatenate([q, qd, qg - q, tgt - q, prev_a])
        a = np.clip(policy(obs), -1, 1); tgt = np.clip(tgt + 0.06 * a, env.lo, env.hi); prev_a = a
        for _ in range(SUB):
            qq = d.qpos[env.qa]; vv = d.qvel[env.va]
            tau = np.clip(KP * (tgt - qq) - KD * vv, -cap, cap); peak = max(peak, float(np.max(np.abs(tau)) / cap))
            d.qfrc_applied[:] = 0; d.qfrc_applied[env.va] = tau
            for f in env.fixed: d.qfrc_applied[f] = -20.0 * d.qpos[f] - 1.0 * d.qvel[f]   # pan/roll/gripper: dof index == qpos index here (all hinges)
            mujoco.mj_step(m, d)
        if k >= hold_from: errs.append(np.linalg.norm(d.xpos[env.tcp] - goal_tcp))
    errs = np.array(errs); ok = bool(np.all(errs < 0.02)); sat = peak
    return dict(ok=ok, err_mean=float(errs.mean()), err_max=float(errs.max()), sat=sat, cap=cap)

def static_payload_max(env, q, cap):
    """Largest payload (kg) for which every driven joint's gravity torque at pose q stays within cap (the static judge's question)."""
    lo, hi = 0.0, 3.0
    for _ in range(30):
        mid = (lo + hi) / 2; env.m.body_mass[env.pay] = max(mid, 1e-3); env.d.qpos[:] = 0; env.d.qpos[env.qa] = q; mujoco.mj_forward(env.m, env.d)
        if np.max(np.abs(env.d.qfrc_bias[env.va])) <= cap: lo = mid
        else: hi = mid
    return lo
