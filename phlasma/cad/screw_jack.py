"""Requirements in, a verified stepper-driven trapezoidal screw jack out.
Requirements (JSON): load_n (axial, held and raised), stroke_mm, speed_mm_s, end_condition ("pinned" K = 1, "fixed_free" K = 2, "fixed_pinned" K = 0.7, default "pinned"),
screw_material (default 1018_cold_drawn), nut ("bronze", default) and lubrication ("oiled" default or "dry"), strength_factor (default 3.0, chosen), margin (motor torque margin, default 1.5), name.
Steps: (1) the smallest single-start trapezoidal screw in SCREWS (ISO 2904 geometry: d2 = d - P/2, d3 = d - P - 2 a_c, a_c = 0.25 mm for P of 2 to 5) that passes the root checks:
combined axial stress 4 F / (pi d3^2) and torsion 16 T / (pi d3^3) by distortion energy against yield over the factor, and Euler column buckling P_cr = pi^2 E I / (K L)^2 on the root diameter with
L = stroke, over the factor (Shigley ch. 4 and 8); (2) the raising torque from the power-screw equation at the worse end of the published nut friction range (friction.py), self-locking at the
better end (a screw that does not lock needs a brake); (3) the smallest motor in the vendor chart table whose pull-out torque at the speed's rpm, at 70 % of rated current, is at least `margin` times that torque;
(4) a verify manifest with the formulas, sealed with explain.md; (5) STEP of the screw as a rod and the nut as a block.
Limits: nut thread bearing pressure and wear are NOT checked (no sourced allowable here), no thrust collar friction, no end bearing design, rod-end fixity is the chosen K, no
acceleration load, nothing built or tested."""
import json
import math
import os

from ..core.jobs import BadJob
from . import generator_contract as GC

# (nominal diameter mm, pitch mm = lead for a single start) trapezoidal threads, ISO 2904 geometry; the formulas are from the standard as quoted, not fetched from it
SCREWS = [(10, 2), (12, 3), (14, 4), (16, 4), (20, 4), (24, 5)]
WHIRL = {"pinned": math.pi, "fixed_free": 1.8751, "fixed_pinned": 3.9266}          # first root of the beam frequency equation for the same ends
K_END = {"pinned": 1.0, "fixed_free": 2.0, "fixed_pinned": 0.7}


def geometry(d, P):
    ac = 0.25 if P <= 5 else 0.5
    return {"d": d, "P": P, "d2": d - 0.5 * P, "d3": d - P - 2 * ac}


def critical_rpm(d3, L, E_gpa, ends):
    """first bending critical speed of the bare screw on its root diameter: (lam / L)^2 sqrt(E I / (rho A)), steel 7850 kg/m^3"""
    return (WHIRL[ends] / (L / 1000.0)) ** 2 * math.sqrt(E_gpa * 1e9 / 7850.0) * d3 / 4000.0 * 60.0 / (2 * math.pi)


def screw_jack(job, out, log, **opts):
    from . import verify as VF, materials as MAT, friction as FR, friction_data as FD, vendor as V
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("load_n", "stroke_mm", "speed_mm_s"):
        if k not in req:
            raise BadJob(f"screw_jack: requirements need {k!r}")
    GC.check_requirements("screw_jack", req, positive=("load_n", "stroke_mm", "speed_mm_s"), factors=("strength_factor", "margin"), known=("end_condition", "screw_material", "nut", "lubrication",))
    if req.get("end_condition", "pinned") not in K_END:
        raise BadJob(f"screw_jack: end_condition must be one of {sorted(K_END)}")
    os.makedirs(out, exist_ok=True)
    F, L, v = float(req["load_n"]), float(req["stroke_mm"]), float(req["speed_mm_s"])
    K = K_END[req.get("end_condition", "pinned")]
    mat = req.get("screw_material", "1018_cold_drawn")
    m = MAT.MATERIALS[mat]
    nf = float(req.get("strength_factor", 3.0))
    margin = float(req.get("margin", 1.5))
    mu_lo, mu_hi = FD.mu_range("steel", req.get("nut", "bronze"), req.get("lubrication", "oiled"))
    chosen = motor = None
    strong = 0
    last = whips = None
    for d, P in SCREWS:
        g = geometry(d, P)
        T = FR.power_screw_torque(F, P, g["d2"], mu_hi)               # N m, worse end
        sig = 4 * F / (math.pi * g["d3"] ** 2)
        tau = 16 * T * 1000.0 / (math.pi * g["d3"] ** 3)
        vm = math.sqrt(sig ** 2 + 3 * tau ** 2)
        Icr = math.pi * g["d3"] ** 4 / 64.0
        Pcr = math.pi ** 2 * m["E"] * 1000.0 * Icr / (K * L) ** 2
        if not (m["sy"] / vm >= nf and Pcr / F >= nf):
            continue
        if math.pi * mu_lo / math.cos(math.radians(15)) * g["d2"] < P:
            continue                                                  # would not self-lock at the better friction end: its own record row would fail
        strong += 1
        rpm = v / P * 60.0
        if rpm > 0.8 * critical_rpm(g["d3"], L, m["E"], req.get("end_condition", "pinned")):
            whips = f"Tr{d}x{P} at {rpm:.0f} rpm"
            continue
        last = (f"Tr{d}x{P}", T, rpm)
        for name, mt in V.PULLOUT.items():
            if mt.get("output_is_gearbox"):
                continue
            avail = V.pullout_nm(name, rpm, 0.7 * mt["rated_a"])
            if avail >= margin * T:
                motor = (name, avail)
                break
        if motor:
            chosen = {**g, "T_nm": T, "sigma": sig, "tau": tau, "vm": vm, "Pcr_n": Pcr}
            break
    if chosen is None and strong == 0:
        raise BadJob("screw_jack: no listed screw (Tr10x2 to Tr24x5) passes the strength, buckling and self-lock rows at this load and stroke")
    if chosen is None and last is None:
        raise BadJob(f"screw_jack: every screw strong enough turns faster than 80 % of its first critical speed over {L:g} mm and would whip (last tried {whips}); lower the speed, shorten the stroke or fix the ends")
    if chosen is None:
        raise BadJob(f"screw_jack: no listed motor delivers {margin:g}x of the raising torque on any screw that passes the strength rows (last tried {last[0]}: {last[1]:.3f} N m at {last[2]:.0f} rpm); lower the speed or add a reducer")
    P = chosen["P"]
    log("picked", screw=f"Tr{chosen['d']}x{P}", motor=motor[0])
    rpm = v / P * 60.0
    locks = FR.power_screw_self_locks(P, chosen["d2"], mu_lo)
    man = {"name": req.get("name", "screw_jack"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {"formulas": [
               {"name": "screw root von Mises stress (axial plus torsion) against yield over the factor", "expr": f"{m['sy'] / nf} / {chosen['vm']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"Tr{chosen['d']}x{P}: root d3 {chosen['d3']:g} mm, axial {chosen['sigma']:.1f} MPa, torsion {chosen['tau']:.1f} MPa, Sy {m['sy']} MPa ({mat}, materials.py), factor {nf:g} chosen"},
               {"name": "Euler column buckling load over the load times the factor", "expr": f"{chosen['Pcr_n']} / ({F} * {nf})", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"P_cr = pi^2 E I / (K L)^2, E {m['E']} GPa, I of the root diameter, K {K:g} ({req.get('end_condition', 'pinned')}), L {L:g} mm; slenderness not checked against the Johnson limit (Euler is used throughout)"},
               {"name": "motor pull-out torque at the speed over the raising torque", "expr": f"{motor[1]} / {chosen['T_nm']}", "limit": margin, "op": ">=", "unit": "x",
                "source": f"{motor[0]} chart at {rpm:.0f} rpm and 70 % of rated current (vendor.py, StepperOnline) against the raising torque {chosen['T_nm']:.3f} N m at friction {mu_hi:g} (worse end of the published range for steel on {req.get('nut', 'bronze')}, {req.get('lubrication', 'oiled')}); no collar friction"},
               {"name": "first critical (whip) speed of the screw over its speed", "expr": f"{critical_rpm(chosen['d3'], L, m['E'], req.get('end_condition', 'pinned'))} / {rpm}", "limit": 1.25, "op": ">=", "unit": "x",
                "source": "bare screw on its root diameter over the stroke, steel, same ends as the buckling row; run at most at 80 % of it (Thomson and MISUMI ball screw guides)"},
               {"name": "screw self-locks at the better end of the friction range", "expr": f"{math.pi * mu_lo / math.cos(math.radians(15)) * chosen['d2']} / {P}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"pi mu' d2 >= lead with mu {mu_lo:g}, 30 degree thread (friction.py); a vibrating load can still back-drive a screw that locks statically"}]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    files = {}
    try:
        from build123d import Cylinder, Box, export_step
        export_step(Cylinder(chosen["d"] / 2, L + 40), os.path.join(out, "screw.step"))
        export_step(Box(2.5 * chosen["d"], 2.5 * chosen["d"], 1.5 * chosen["d"]) - Cylinder(chosen["d"] / 2, 1.5 * chosen["d"] + 2), os.path.join(out, "nut.step"))
        files = {"screw_step": os.path.join(out, "screw.step"), "nut_step": os.path.join(out, "nut.step")}
    except Exception as e:
        log("step_failed", error=str(e)[:120])
    summary = {"requirements": req, "screw": f"Tr{chosen['d']}x{P}", "geometry": {k: chosen[k] for k in ("d", "P", "d2", "d3")}, "raising_torque_nm": chosen["T_nm"],
               "buckling_load_n": chosen["Pcr_n"], "von_mises_mpa": chosen["vm"], "motor": motor[0], "motor_torque_nm": motor[1], "rpm": rpm, "self_locks": bool(locks),
               "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"]}
    json.dump(summary, open(os.path.join(out, "screw_jack.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "screw_jack.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"screw": summary["screw"], "motor": motor[0], "verified": summary["verified"]}}
