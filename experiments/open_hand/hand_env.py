"""Original three-finger tendon-driven underactuated hand (own parameters, topology after the published Model O description: 3 fingers, each 2 phalanges
driven by ONE tendon through a pulley, return spring at the joints). No reference geometry is used; sizes are rounded numbers from the published
overall dims (base 100 to 125 mm, finger ~118 mm long). Task: close on a vertical cylinder resting on a table, lift 4 cm, hold 1 s."""
import numpy as np, mujoco
R_BASE, L1, L2, W = 0.045, 0.058, 0.050, 0.016
DT, SUB = 0.002, 10
def mjcf(r1=0.008, r2=0.006, k1=0.03, k2=0.02, mu=1.0, spread=(0, 120, 240), L1=L1, L2=L2, W=W):
    fingers = ""
    for i, a in enumerate(spread):
        c, s = np.cos(np.radians(a)), np.sin(np.radians(a))
        fingers += f"""
      <body name="f{i}" pos="{R_BASE*c:.5f} {R_BASE*s:.5f} 0" euler="0 0 {a}">
        <joint name="j1_{i}" type="hinge" axis="0 1 0" range="-0.1 1.7" stiffness="{k1}" damping="0.002" armature="0.0004"/>
        <geom type="capsule" fromto="0 0 0 0 0 -{L1}" size="{W/2}" mass="0.025" friction="{mu} 0.01 0.001" condim="3"/>
        <body pos="0 0 -{L1}">
          <joint name="j2_{i}" type="hinge" axis="0 1 0" range="-0.1 1.9" stiffness="{k2}" damping="0.002" armature="0.0003"/>
          <geom type="capsule" fromto="0 0 0 0 0 -{L2}" size="{W/2}" mass="0.02" friction="{mu} 0.01 0.001" condim="3"/>
        </body>
      </body>"""
    tend = "".join(f'<fixed name="t{i}"><joint joint="j1_{i}" coef="{r1}"/><joint joint="j2_{i}" coef="{r2}"/></fixed>' for i in range(3))
    return f"""<mujoco><option timestep="{DT}" gravity="0 0 -9.81" cone="elliptic" impratio="5"/>
  <default><geom solref="0.004 1" solimp="0.95 0.99 0.001"/></default>
  <worldbody>
    <geom name="table" type="plane" pos="0 0 -0.16" size="1 1 0.1" friction="0.8 0.01 0.001"/>
    <body name="hand" pos="0 0 0"><joint name="lift" type="slide" axis="0 0 1" damping="50"/>
      <geom type="cylinder" size="0.06 0.01" pos="0 0 0.01" mass="0.35"/>{fingers}
    </body>
    <body name="obj" pos="0 0 -0.1"><freejoint/><geom name="og" type="cylinder" size="0.03 0.04" mass="0.1" friction="{mu} 0.01 0.001" condim="3"/></body>
  </worldbody>
  <tendon>{tend}</tendon>
  <actuator>{"".join(f'<motor name="m{i}" tendon="t{i}" gear="1" ctrlrange="0 1"/>' for i in range(3))}
    <position name="lift_pos" joint="lift" kp="3000" ctrlrange="-0.2 0.2"/></actuator></mujoco>"""
class Hand:
    def __init__(self, **kw):
        self.kw = kw; self.tip_off = kw.get('L1', L1) + kw.get('L2', L2) - (L1 + L2)       # hand height offset keeps the fingertips at the same depth
        self.m = mujoco.MjModel.from_xml_string(mjcf(**kw)); self.d = mujoco.MjData(self.m)
        n = lambda t, k: mujoco.mj_name2id(self.m, t, k); O = mujoco.mjtObj
        self.obj = n(O.mjOBJ_BODY, "obj"); self.hand = n(O.mjOBJ_BODY, "hand"); self.og = n(O.mjOBJ_GEOM, "og")
        self.lift = n(O.mjOBJ_JOINT, 'lift'); self.lq = self.m.jnt_qposadr[self.lift]
        self.jq = [self.m.jnt_qposadr[n(O.mjOBJ_JOINT, f"j{k}_{i}")] for i in range(3) for k in (1, 2)]
        self.jv = [self.m.jnt_dofadr[n(O.mjOBJ_JOINT, f"j{k}_{i}")] for i in range(3) for k in (1, 2)]
def rollout(h, policy, f_cap, rng, mass=None, nominal=False, T_CLOSE=1.2, T_LIFT=0.8, T_HOLD=1.0):
    """f_cap: peak tendon force N (= motor torque limit / pulley radius). policy(obs)->(3,) in [0,1]."""
    m, d = h.m, h.d; mujoco.mj_resetData(m, d)
    r = 0.03 if nominal else rng.uniform(0.022, 0.036); mass = (rng.uniform(0.05, 0.6) if mass is None else mass); mu = 1.0 if nominal else rng.uniform(0.4, 1.2)
    m.geom_size[h.og] = [r, 0.04, 0]; m.body_mass[h.obj] = mass; m.body_inertia[h.obj] = [mass * (3 * r * r + 0.0064) / 12] * 2 + [mass * r * r / 2]
    m.geom_friction[:, 0] = mu
    off = np.zeros(2) if nominal else rng.normal(0, 0.004, 2)
    d.qpos[m.jnt_qposadr[m.body_jntadr[h.obj]]:][:3] = [off[0], off[1], -0.12 + 0.0]     # resting on table (table at -0.16, half height .04)
    d.qpos[h.lq] = h.tip_off; mujoco.mj_forward(m, d)
    n = int((T_CLOSE + T_LIFT + T_HOLD) / (DT * SUB)); lift_t0 = int(T_CLOSE / (DT * SUB)); u = np.zeros(3); z_hist = []
    for k in range(n):
        q = d.qpos[h.jq] + (0 if nominal else rng.normal(0, 0.01, 6)); obs = np.concatenate([q, d.qvel[h.jv], [k / n]])
        u = np.clip(u + np.clip(policy(obs) - u, -0.1, 0.1), 0, 1)
        d.ctrl[:3] = u                                           # [0,1] x gear (= peak tendon force)
        d.ctrl[3] = h.tip_off + (0.0 if k < lift_t0 else 0.04 * min(1.0, (k - lift_t0) / (T_LIFT / (DT * SUB))))
        m.actuator_gear[:3, 0] = f_cap
        for _ in range(SUB): mujoco.mj_step(m, d)
        if not np.isfinite(d.qpos).all(): return dict(ok=False, drop=1.0, mass=mass, r=r, mu=mu)
        z_hist.append(d.xpos[h.obj][2] - d.xpos[h.hand][2])
    rel = np.array(z_hist); ok = bool(abs(rel[-1] - rel[lift_t0 - 1]) < 0.012 and d.xpos[h.obj][2] > -0.14)
    return dict(ok=ok, drop=float(rel[-1] - rel[lift_t0 - 1]), mass=mass, r=r, mu=mu)
