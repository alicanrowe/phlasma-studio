"""Physics is the judge. A design passes when a simulation of the real situation says it works, with the simulator's
own uncertainty included; the old rules (2 x motor margin, wall >= half the thickness, ...) still run but only as
fast pre-check WARNINGS that never block. When a real part disagrees with the simulator, the simulator's parameters are
calibrated (calibration.json, `calibrate()`), not a new rule added.

  drive_judge   motor vs load: either a dynamic move (inertia, friction, gravity, a smooth profile against the motor
                torque-speed curve) or, when only a hand-calculated need is known, that need with its calibrated error.
                Monte Carlo over the uncertain parameters; passes when P(no stall) >= confidence. The margin a 2 x rule
                would have demanded falls out of the uncertainty; it is reported, not enforced.
  plate_judge   linear-elastic stress of a flat part (scikit-fem, PyAMG) under its supports and loads vs usable yield,
                again with the model-error distribution.
  warnings()    the legacy rules, as non-blocking text (a person's recorded override rides along with the warning).
  Mesh convergence: every plate verdict solves at h and h/2 and fails if they disagree. Extra per-design uncertainty
  (`extra_uncertainty`) covers what is not modelled yet. benchmarks.py runs the solvers on known-answer problems.
Units: mm, N, MPa, N*m for torque, kg*m^2 for inertia.
"""
import json
import os
import time

import numpy as np

from ..core.jobs import BadJob

CALIB = os.path.join(os.path.dirname(__file__), "calibration.json")


# ---------------------------------------------------------------------------------------------------------------- calibration
class Calibration:
    def __init__(self, path=CALIB):
        self.path = path
        with open(path) as f:
            self.d = json.load(f)

    def p(self, name):
        return self.d["params"][name]

    def draw(self, name, n, rng):
        q = self.p(name)
        return rng.normal(q["mean"], q["sd"], n)

    def assumptions(self, names):
        return [n for n in names if self.p(n)["source"] == "assumption"]

    def update(self, name, value, sd, note, when=None, save=True):
        """Gaussian update: the parameter's belief (mean, sd) combined with one measurement (value, sd). The mismatch
        that triggered this lives in the observation list, with its note, so a verdict can be traced to evidence."""
        q = self.p(name)
        w0, w1 = 1 / q["sd"] ** 2, 1 / sd ** 2
        mean = (w0 * q["mean"] + w1 * value) / (w0 + w1)
        q.update(mean=float(mean), sd=float(np.sqrt(1 / (w0 + w1))), source="measured")
        q["observations"].append(dict(value=value, sd=sd, note=note, when=when or time.strftime("%Y-%m-%d")))
        if save:
            with open(self.path, "w") as f:
                json.dump(self.d, f, indent=2)
        return q


# ---------------------------------------------------------------------------------------------------------------- drives
def _profile(theta_rad, t_s, n=400):
    """minimum-jerk move: angle, speed, acceleration."""
    t = np.linspace(0, t_s, n)
    s = t / t_s
    th = theta_rad * (10 * s ** 3 - 15 * s ** 4 + 6 * s ** 5)
    w = theta_rad / t_s * (30 * s ** 2 - 60 * s ** 3 + 30 * s ** 4)
    a = theta_rad / t_s ** 2 * (60 * s - 180 * s ** 2 + 120 * s ** 3)
    return t, th, w, a


def drive_judge(d, calib=None, confidence=0.99, n=4000, seed=0, extra_uncertainty=0.0):
    """d: name, holding_nm, rated_a, run_a (as buildable.check_drive) and EITHER
         move: {inertia_kgm2, angle_deg, time_s, friction_nm, gravity_nm (optional), viscous_nms (optional),
                corner_rad_s (optional: speed where the motor torque starts to fall as 1/speed)}
       OR need_nm (a hand-calculated peak torque; its error comes from calibration)."""
    c = calib or Calibration()
    who = d.get("name", "?")
    for k in ("holding_nm", "rated_a", "run_a", "derate", "need_nm", "peak_nm", "hold_s"):
        if k in d and not (np.isfinite(float(d[k])) and float(d[k]) != 0 and (k == "need_nm" or float(d[k]) > 0)):
            raise BadJob(f"motor '{who}': {k} = {d[k]} must be a finite number above zero")
    if float(d.get("derate", 1.0)) > 1.0:
        raise BadJob(f"motor '{who}': derate {d['derate']} must be a fraction of the holding torque, at most 1")
    if not 0.0 <= float(extra_uncertainty) < 10:
        raise BadJob(f"motor '{who}': extra_uncertainty {extra_uncertainty} is a fraction, zero or more")
    if "move" in d:
        m = d["move"]
        if not (np.isfinite(float(m["time_s"])) and float(m["time_s"]) > 0 and float(m["inertia_kgm2"]) >= 0 and float(m.get("friction_nm", 0.0)) >= 0 and float(m.get("viscous_nms", 0.0)) >= 0):
            raise BadJob(f"motor '{who}': a move needs a time above zero, and inertia and friction of zero or more")
        if not any(float(m.get(k, 0.0)) for k in ("inertia_kgm2", "friction_nm", "gravity_nm", "viscous_nms")):
            raise BadJob(f"motor '{who}': the move has no inertia, friction or gravity, so there is nothing to check")
    rng = np.random.default_rng(seed)
    base = d["holding_nm"] * min(d["run_a"] / d["rated_a"], 1.0) * d.get("derate", 1.0)
    hold = base * c.draw("drive.holding_tolerance", n, rng)
    used = ["drive.holding_tolerance"]
    if "peak_nm" in d and "hold_s" in d:
        # a load held for a limited time may exceed the rated (continuous) torque: copper heating goes as T^2 and warms with a
        # first-order time constant tau, so the torque that just reaches the rated temperature after t seconds is
        # T_rated / sqrt(1 - exp(-t / tau)), never above the peak the datasheet gives
        tau = np.clip(c.draw("drive.thermal_tau_s", n, rng), 20.0, None)
        boost = np.minimum(1.0 / np.sqrt(1.0 - np.exp(-d["hold_s"] / tau)), d["peak_nm"] / max(base, 1e-12))
        hold = hold * boost
        used.append("drive.thermal_tau_s")
    if "move" in d:
        m = d["move"]
        t, th, w, a = _profile(np.radians(m["angle_deg"]), m["time_s"])
        fr = m.get("friction_nm", 0.0) * np.clip(c.draw("drive.coulomb_friction", n, rng), 0.05, None)
        used.append("drive.coulomb_friction")
        corner = m.get("corner_rad_s")
        avail = base * np.ones_like(w)[None, :] * hold[:, None] / base
        if corner:
            avail = avail * np.where(w > corner, corner / np.maximum(w, 1e-9), 1.0)[None, :]
        req = (m["inertia_kgm2"] * a + m.get("viscous_nms", 0.0) * w + m.get("gravity_nm", 0.0) * np.cos(th))[None, :] \
            + fr[:, None] * np.sign(np.maximum(w, 1e-12))[None, :]
        ok = (avail >= np.abs(req)).all(axis=1)
        marg = (avail / np.maximum(np.abs(req), 1e-12)).min(axis=1)
        nom = (m["inertia_kgm2"] * a + m.get("viscous_nms", 0.0) * w + m.get("gravity_nm", 0.0) * np.cos(th)
               + m.get("friction_nm", 0.0) * np.sign(np.maximum(w, 1e-12)))
        peak = float(np.abs(nom).max())
        mode = "dynamic move"
    else:
        used.append("drive.need_error")
        q = c.p("drive.need_error")
        need = abs(d["need_nm"]) * (1 + rng.normal(q["mean"], np.hypot(q["sd"], extra_uncertainty), n))
        ok = hold >= need
        marg = hold / np.maximum(need, 1e-12)
        peak = abs(float(d["need_nm"]))
        mode = "static need"
    p = float(ok.mean())
    return dict(name=d.get("name"), mode=mode, pass_=bool(p >= confidence), p_pass=round(p, 4), confidence=confidence,
                margin_median=round(float(np.median(marg)), 2), margin_p1=round(float(np.percentile(marg, 1)), 2),
                peak_torque_nm=round(peak, 4), available_nm=round(float(base), 4),
                extra_uncertainty=extra_uncertainty, assumed_not_measured=c.assumptions(used))


# ---------------------------------------------------------------------------------------------------------------- plates
MAT = {"6061": dict(E=68900.0, nu=0.33, yield_=276.0), "5052": dict(E=70300.0, nu=0.33, yield_=193.0),
       "304": dict(E=193000.0, nu=0.29, yield_=215.0), "4130": dict(E=205000.0, nu=0.29, yield_=460.0),
       "A36": dict(E=200000.0, nu=0.26, yield_=250.0)}


def _solve_plate(poly, thickness_mm, material, supports, loads, h):
    """poly: shapely Polygon with holes (mm). supports: [{"edge": "x_min"|"x_max"|"y_min"|"y_max"} | {"at": [x, y], "r": mm}].
    loads: [{"at": [x, y], "r": mm, "force": [fx, fy]}] (N, spread over the nodes inside r).
    Plane stress, P1 triangles. The peak is taken away from the supports and load patches, where P1 stress is a
    numerical artefact; the field is returned so the person can look."""
    import skfem as fem
    import pyamg
    import scipy.sparse as sp
    from .mesh2d import mesh_polygon
    from skfem.models.elasticity import linear_elasticity
    m = MAT[material]
    V, T = mesh_polygon(poly, h)
    mesh = fem.MeshTri(V.T, T.T)
    basis = fem.Basis(mesh, fem.ElementVector(fem.ElementTriP1()))
    lam = m["E"] * m["nu"] / (1 - m["nu"] ** 2); mu = m["E"] / (2 * (1 + m["nu"]))
    K = fem.asm(linear_elasticity(lam, mu), basis) * thickness_mm
    P = mesh.p
    fixed_nodes = set()
    for s in supports:
        if "edge" in s:
            ax = 0 if s["edge"][0] == "x" else 1
            tgt = P[ax].min() if s["edge"].endswith("min") else P[ax].max()
            fixed_nodes |= set(np.nonzero(np.abs(P[ax] - tgt) < 1e-6)[0])
        else:
            fixed_nodes |= set(np.nonzero(np.hypot(P[0] - s["at"][0], P[1] - s["at"][1]) <= s["r"] + 1e-6)[0])
    f = np.zeros(basis.N); loaded = set()
    for ld in loads:
        nn = np.nonzero(np.hypot(P[0] - ld["at"][0], P[1] - ld["at"][1]) <= ld["r"] + 1e-6)[0]
        if not len(nn):
            raise ValueError(f"load at {ld['at']} touches no node")
        loaded |= set(nn)
        for node in nn:
            f[basis.nodal_dofs[0, node]] += ld["force"][0] / len(nn); f[basis.nodal_dofs[1, node]] += ld["force"][1] / len(nn)
    if not fixed_nodes:
        raise ValueError("no supports: the part would float")
    fdofs = basis.nodal_dofs[:, sorted(fixed_nodes)].ravel()
    free = np.setdiff1d(np.arange(basis.N), fdofs)
    Kf = sp.csr_matrix(K[free][:, free])
    u = np.zeros(basis.N)
    u[free] = pyamg.smoothed_aggregation_solver(Kf, max_coarse=50).solve(f[free], tol=1e-10, maxiter=400, accel="cg")
    g = basis.interpolate(u).grad            # (2, 2, nel, nq)
    e = 0.5 * (g + g.transpose(1, 0, 2, 3)).mean(axis=3)
    sxx = lam * (e[0, 0] + e[1, 1]) + 2 * mu * e[0, 0]; syy = lam * (e[0, 0] + e[1, 1]) + 2 * mu * e[1, 1]; sxy = 2 * mu * e[0, 1]
    vm = np.sqrt(sxx ** 2 - sxx * syy + syy ** 2 + 3 * sxy ** 2)
    near = np.isin(mesh.t, list(fixed_nodes | loaded)).any(axis=0)
    peak = float(np.percentile(vm[~near], 99.5)) if (~near).any() else float(vm.max())
    return dict(peak=peak, umax=float(np.abs(u).max()), vm=vm, tri=mesh.t.T, pts=P.T, nel=int(mesh.t.shape[1]))


def plate_judge(poly, thickness_mm, material, supports, loads, calib=None, confidence=0.99, h=2.0, n=4000, seed=0,
                extra_uncertainty=0.0, converge_tol=0.10):
    """Solve at element size h and h/2. The verdict uses the finer solution and only counts if the two agree within
    converge_tol (peak stress and largest displacement): a result that moves when the mesh is refined is not a
    measurement, so it fails with converged=False. extra_uncertainty (fraction) is this design's own allowance for what
    is still unknown (an unmodelled joint, a load not yet measured); it adds to the model error in quadrature."""
    c = calib or Calibration()
    if material not in MAT:
        raise BadJob(f"plate: material {material!r} is not one of {sorted(MAT)}")
    m = MAT[material]
    if not loads or not any(any(float(x) for x in ld["force"]) for ld in loads):
        raise BadJob("plate: no load given, so its strength is not checked by anything")
    if not all(np.isfinite(float(x)) for ld in loads for x in ld["force"]):
        raise BadJob("plate: load forces must be finite numbers")
    x0, y0, x1, y1 = poly.bounds
    if not 0 < thickness_mm <= min(x1 - x0, y1 - y0):           # plane stress describes a sheet; a block this thick is a unit slip (stock_in is in inches)
        raise BadJob(f"plate: {thickness_mm:g} mm thick against an outline of {x1 - x0:g} x {y1 - y0:g} mm is not a flat plate; stock_in is in INCHES")
    coarse = _solve_plate(poly, thickness_mm, material, supports, loads, h)
    fine = _solve_plate(poly, thickness_mm, material, supports, loads, h / 2)
    d_peak = abs(fine["peak"] - coarse["peak"]) / max(fine["peak"], 1e-9)
    d_u = abs(fine["umax"] - coarse["umax"]) / max(fine["umax"], 1e-12)
    converged = bool(d_peak <= converge_tol and d_u <= converge_tol)
    rng = np.random.default_rng(seed)
    sd = np.hypot(c.p("struct.model_error")["sd"], extra_uncertainty)
    sigma = fine["peak"] * (1 + rng.normal(c.p("struct.model_error")["mean"], sd, n))
    yld = m["yield_"] * np.clip(c.draw("struct.yield_factor", n, rng), 0.1, 1.2)
    p = float((sigma < yld).mean())
    return dict(pass_=bool(p >= confidence and converged), p_pass=round(p, 4), confidence=confidence,
                converged=converged, mesh_change_peak=round(float(d_peak), 3), mesh_change_displacement=round(float(d_u), 3),
                elements=fine["nel"], peak_vm_MPa=round(fine["peak"], 2), yield_MPa=m["yield_"],
                max_displacement_mm=round(fine["umax"], 5), margin_median=round(float(np.median(yld / np.maximum(sigma, 1e-9))), 2),
                extra_uncertainty=extra_uncertainty, assumed_not_measured=c.assumptions(["struct.model_error", "struct.yield_factor"]),
                field=dict(vm=fine["vm"], tri=fine["tri"], pts=fine["pts"]))


# ---------------------------------------------------------------------------------------------------------------- the old rules, as warnings
def warnings(job, base=".", rules=None):
    """The legacy buildable rules, run unchanged, returned as text. They never decide pass or fail here."""
    from . import buildable as B
    rep = B.check(job, rules, base)
    out = []
    for kind in ("flat", "machined", "drives"):
        for name, v in rep[kind].items():
            out += [f"{name}: {x}" for x in v.get("problems", []) + v.get("warnings", [])]
    return out


def judge(job, base=".", calib=None):
    """job: {"drives": [...as drive_judge], "plates": [{"name", "dxf", "material", "stock_in", "supports", "loads"}]}
    -> {"pass": bool, "verdicts": {...}, "warnings": [...]}. Pass = every simulated verdict passes."""
    c = calib or Calibration()
    verdicts = {}
    for d in job.get("drives", []):
        verdicts[d["name"]] = drive_judge(d, c, extra_uncertainty=d.get("extra_uncertainty", 0.0))
    for p in job.get("plates", []):
        from .buildable import dxf_outline
        poly = dxf_outline(os.path.join(base, p["dxf"]))
        r = plate_judge(poly, p["stock_in"] * 25.4, p["material"], p["supports"], p["loads"], c, extra_uncertainty=p.get("extra_uncertainty", 0.0))
        r.pop("field")
        verdicts[p["name"]] = r
    leg = {k: v for k, v in job.items() if k in ("flat", "machined", "drives")}
    warn = warnings(leg, base) if leg else []
    ov = job.get("overrides", [])       # a person's recorded "I know, go ahead": kept with the warning, never needed to pass
    marked = [dict(text=w, override=next((o for o in ov if o["match"] in w), None)) for w in warn]
    return dict(**{"pass": bool(verdicts) and all(v["pass_"] for v in verdicts.values())}, verdicts=verdicts,
                warnings=marked)
