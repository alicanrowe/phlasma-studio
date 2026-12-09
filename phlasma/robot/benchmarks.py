"""Solver benchmarks: the numerical methods the judge relies on, run against exact solutions and independent algorithms on every make.
Each case: what, expected, got, relative error, tolerance, source. A failing benchmark stops a record from being 'verified'.
These establish that the solvers are right; they are not measurements of hardware (the record says so)."""
import math

import numpy as np

from . import gantry as Gt, sim as Sim


def _case(name, expected, got, tol, source):
    err = abs(got - expected) / abs(expected) if expected else abs(got)
    return {"name": name, "expected": expected, "got": got, "error": err, "tol": tol, "pass": bool(err <= tol), "source": source}


def buckling_fe(E, I, L, n=60):
    """smallest Euler buckling load of a pinned-pinned column: generalised eigenproblem K v = P Kg v, cubic Hermite beam elements."""
    from scipy.linalg import eigh
    h = L / n
    k = E * I / h ** 3 * np.array([[12, 6 * h, -12, 6 * h], [6 * h, 4 * h * h, -6 * h, 2 * h * h], [-12, -6 * h, 12, -6 * h], [6 * h, 2 * h * h, -6 * h, 4 * h * h]])
    g = 1.0 / (30 * h) * np.array([[36, 3 * h, -36, 3 * h], [3 * h, 4 * h * h, -3 * h, -h * h], [-36, -3 * h, 36, -3 * h], [3 * h, -h * h, -3 * h, 4 * h * h]])
    N = 2 * (n + 1)
    K, Kg = np.zeros((N, N)), np.zeros((N, N))
    for e in range(n):
        s = 2 * e
        K[s:s + 4, s:s + 4] += k
        Kg[s:s + 4, s:s + 4] += g
    free = [i for i in range(N) if i not in (0, 2 * n)]
    w = eigh(K[np.ix_(free, free)], Kg[np.ix_(free, free)], eigvals_only=True)
    return float(w[0])


def screw_torque_shigley(F, dm, lead, mu, alpha_deg=15.0):
    """torque to raise the load, power screw with a thread half-angle alpha: Shigley, Mechanical Engineering Design, eq. 8-5 form (no collar)."""
    sec = 1.0 / math.cos(math.radians(alpha_deg))
    return F * dm / 2 * (lead + math.pi * mu * dm * sec) / (math.pi * dm - mu * lead * sec)


def run():
    E, I, L = 69e9, 4.0e-8, 1.4
    cases = []
    cases.append(_case("beam_point_load_FE_vs_exact", 1000.0 * L ** 3 / (48 * E * I), Gt.beam_fe(E, I, L, 1000.0, 0.0), 1e-3, "exact: delta = P L^3 / 48 E I (Gere and Goodno, Mechanics of Materials, beam tables)"))
    cases.append(_case("beam_udl_FE_vs_exact", 5 * 40.0 * L ** 4 / (384 * E * I), Gt.beam_fe(E, I, L, 0.0, 40.0), 1e-3, "exact: delta = 5 w L^4 / 384 E I (Gere and Goodno)"))
    cases.append(_case("column_buckling_FE_vs_Euler", math.pi ** 2 * 200e9 * 4.9e-10 / 1.0 ** 2, buckling_fe(200e9, 4.9e-10, 1.0), 1e-3, "exact: Pcr = pi^2 E I / L^2 (Euler); FE eigenvalue with geometric stiffness (Cook et al., Concepts and Applications of FEA)"))
    # screw efficiency used by the judge vs the closed form torque (independent algebra)
    ps = {"lead_mm": 4.0, "diameter_mm": 12.0, "friction_mu": 0.2, "pitch_mm": 2.0, "max_axial_n": 1500, "root_d_mm": 9.2}
    mo = {"id": "m", "perf": {"torque_curve_nm_rpm": [[0, 1.0], [1000, 1.0]], "rotor_inertia_kgcm2": 0.1}}
    d = {"a_z": 0.5, "v_z": 0.08, "z_travel_m": 0.5}
    r = Gt.screw_axis(d, 0.0, 100.0, mo, {"id": "s", "perf": ps})
    dm = 12e-3 - 1e-3
    mass_term = 0.0
    F = r["force_n"]
    t_ref = screw_torque_shigley(F, dm, 4e-3, 0.2)
    cases.append(_case("power_screw_torque_vs_Shigley_8-5", t_ref, r["torque_nm"], 2e-3, "Shigley eq. 8-5 (T_R), Acme half-angle 15 deg, collar ignored"))
    # engine: a free mass pulled by a constant force
    xml = Sim.mjcf((2.0, 0.1, 0.1), (100.0, 100.0, 100.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)).replace('gravity="0 0 -9.80665"', 'gravity="0 0 0"')
    import mujoco
    m = mujoco.MjModel.from_xml_string(xml)
    dat = mujoco.MjData(m)
    mass = float(m.body_subtreemass[1])
    for _ in range(int(2.0 / m.opt.timestep)):
        dat.qfrc_applied[0] = 10.0
        mujoco.mj_step(m, dat)
    cases.append(_case("mujoco_constant_force_vs_Newton", 0.5 * 10.0 / mass * 2.0 ** 2, float(dat.qpos[0]), 5e-3, "x = F t^2 / 2m (Newton's second law); MuJoCo semi-implicit integrator"))
    # reference trajectory: trapezoid covers exactly the commanded distance and peaks at the commanded speed
    t = Sim.Trap(0.0, [(3.0, 0.5)], 0.8)
    cases.append(_case("trapezoid_distance", 3.0, t.at(t.T)[0], 1e-9, "closed form: D = v t_c + v^2 / a"))
    cases.append(_case("trapezoid_time", 3.0 / 0.5 + 0.5 / 0.8, t.T, 1e-9, "closed form: T = D/v + v/a"))
    return cases
