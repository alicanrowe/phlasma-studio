"""Requirements in, a verified pressure tube with two bolted flat end caps out.
Requirements (JSON): pressure_mpa (internal gauge pressure), inner_diameter_mm, length_mm (between the caps), material (default 6061_T6; any in materials.py),
yield_factor (default 2.0, a chosen factor on yield, NOT a code factor), bolt_d_mm / bolt_pitch_mm (default M6 x 1.0, class 8.8), min_wall_mm (default 2.0, a manufacturing choice), n_bolts (default: smallest even count >= 4 that passes), name.
Steps: (1) wall from the Lame thick-wall equations for a closed cylinder (inner-wall hoop sigma_t = p (ro^2 + ri^2) / (ro^2 - ri^2), axial sigma_a = p ri^2 / (ro^2 - ri^2), radial -p),
the smallest wall in 0.5 mm steps whose von Mises stress at the bore is within yield / yield_factor; (2) cap thickness from the simply supported flat circular plate under uniform pressure,
loaded inside the bore and held at the bolt circle outside the tube (cap_stress), smallest in 1 mm steps;
(3) bolts: the end force p pi ri^2 shared by n bolts, preload from torque, VDI 2230 simplified rows (the existing bolted stage); (4) a verify manifest with the formulas and bolted stages, sealed with explain.md;
(5) STEP files of tube and cap.
Limits: the flange ring the bolts need is not drawn or sized (tube.step is a plain tube); static pressure only (no fatigue from pressure cycling, no thermal stress), no gasket or seal design, no stress concentration at the cap-to-flange corner or bolt holes, no buckling under external pressure, no code (ASME, PED)
compliance or hydrostatic test: this is a screen from textbook equations, nothing is built or tested, and it must not be used to rate a real pressure vessel."""
import json
import math
import os

from ..core.jobs import BadJob
from . import generator_contract as GC


def lame(p, ri, ro):
    k = ro * ro - ri * ri
    st = p * (ro * ro + ri * ri) / k
    sa = p * ri * ri / k
    sr = -p
    vm = math.sqrt(0.5 * ((st - sa) ** 2 + (sa - sr) ** 2 + (sr - st) ** 2))
    return st, sa, sr, vm


def cap_stress(p, c, a, t, nu):
    """centre bending stress of a flat plate simply supported at radius a, pressure p on r < c only: sigma = 6 M / t^2,
    M = (P / 4 pi) [(1 + nu) ln(a / c) + 1 - (1 - nu) c^2 / (4 a^2)], P = pi c^2 p. Integrated from the plate equation D d/dr[(1/r) d(r phi)/dr] = -Q; a test repeats the integration
    numerically, and c = a gives back the fully loaded plate 3 (3 + nu) p a^2 / (8 t^2)."""
    M = c * c * p / 4.0 * ((1.0 + nu) * math.log(a / c) + 1.0 - (1.0 - nu) * c * c / (4.0 * a * a))
    return 6.0 * M / (t * t)


def pressure_vessel(job, out, log, **opts):
    from . import verify as VF, materials as MAT
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("pressure_mpa", "inner_diameter_mm", "length_mm"):
        if k not in req:
            raise BadJob(f"pressure_vessel: requirements need {k!r}")
    GC.check_requirements("pressure_vessel", req, positive=("pressure_mpa", "inner_diameter_mm", "length_mm", "min_wall_mm", "bolt_d_mm", "bolt_pitch_mm", "bolt_proof_mpa", "bolt_torque_nm"), factors=("yield_factor",), known=("material", "n_bolts", "poisson",))
    os.makedirs(out, exist_ok=True)
    p, ri, L = float(req["pressure_mpa"]), float(req["inner_diameter_mm"]) / 2, float(req["length_mm"])
    mat = req.get("material", "6061_T6")
    m = MAT.MATERIALS[mat]
    nf = float(req.get("yield_factor", 2.0))
    allow = m["sy"] / nf
    nu = float(req.get("poisson", 0.33 if not m["steel"] else 0.29))
    t = float(req.get("min_wall_mm", 2.0))       # a stated manufacturing minimum, not a strength result
    while lame(p, ri, ri + t)[3] > allow:
        t += 0.5
        if t > 2 * ri:
            raise BadJob("pressure_vessel: no wall within twice the bore holds this pressure in this material")
    ro = ri + t
    st, sa, sr, vm = lame(p, ri, ro)
    # cap spans the bolt circle: bolt circle radius = ro + 1.5 d_bolt (bolts in a flange ring outside the tube), cap treated as simply supported at that radius
    d_b = float(req.get("bolt_d_mm", 6.0))
    pitch = float(req.get("bolt_pitch_mm", 1.0))
    rbc = ro + 1.5 * d_b
    tc = 1.0
    while cap_stress(p, ri, rbc, tc, nu) > allow:       # loaded over the bore, held at the bolts: taking the bore as the span left a 2.0 factor at 1.3
        tc += 1.0
    F_end = p * math.pi * ri * ri
    sp = float(req.get("bolt_proof_mpa", MAT.MATERIALS["8.8_steel"]["sp"]))
    sy_b = MAT.MATERIALS["8.8_steel"]["sy"]
    n = int(req.get("n_bolts", 0)) or None
    bolted = []
    for nb in ([n] if n else range(4, 33, 2)):
        if 2 * math.pi * rbc / nb < 3 * d_b:          # the record's own layout row: bolts closer than 3 diameters do not fit
            break
        spec = {"name": f"cap bolt M{d_b:g} x {nb}", "d_mm": d_b, "pitch_mm": pitch, "grade_sp_mpa": sp, "grade_sy_mpa": sy_b, "grip_mm": tc + 8.0, "torque_nm": float(req.get("bolt_torque_nm", 6.0)),
                "axial_n": F_end / nb, "shear_n": 0.0, "E_plate_gpa": m["E"]}
        from . import lifecycle as LC
        r = LC.bolted_joint(spec)
        if r["pass"]:
            bolted = [spec]
            break
    if not bolted:
        raise BadJob("pressure_vessel: no bolt count that fits the bolt circle (3 diameters apart, at most 32) passes the bolted-joint rows; use a larger bolt or torque")
    spec = bolted[0]
    log("picked", wall_mm=t, cap_mm=tc, bolts=int(spec["name"].split("x")[-1]))
    man = {"name": req.get("name", "pressure_vessel"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {
               "bolted": bolted,
               "formulas": [
                   {"name": "tube von Mises stress at the bore against yield over the factor", "expr": f"{allow} / {vm}", "limit": 1.0, "op": ">=", "unit": "x",
                    "source": f"Lame thick-wall closed cylinder (Shigley ch. 3), p {p:g} MPa, ri {ri:g}, ro {ro:g} mm: hoop {st:.2f}, axial {sa:.2f}, radial {sr:.2f} MPa; Sy {m['sy']} MPa ({mat}, materials.py) over the chosen factor {nf:g}"},
                   {"name": "flat cap bending stress against yield over the factor", "expr": f"{allow} / {cap_stress(p, ri, rbc, tc, nu)}", "limit": 1.0, "op": ">=", "unit": "x",
                    "source": f"circular plate simply supported at the bolt circle {rbc:g} mm, pressure inside the bore radius {ri:g} mm: M = c^2 p / 4 [(1 + nu) ln(a / c) + 1 - (1 - nu) c^2 / (4 a^2)], sigma = 6 M / t^2, nu {nu:g}, t {tc:g} mm; no fixity credit, no hole or corner concentration"},
                   {"name": "bolt count fits on the bolt circle", "expr": f"{2 * math.pi * rbc} / {spec['name'].split('x')[-1].strip()}", "limit": 3 * d_b, "op": ">=", "unit": "mm",
                    "source": f"bolt circle radius {rbc:g} mm (ro + 1.5 d); centre spacing against 3 bolt diameters, a stated layout rule"}]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    files = {}
    try:
        from build123d import Cylinder, export_step
        tube = Cylinder(ro, L) - Cylinder(ri, L + 2)
        cap = Cylinder(rbc + 1.5 * d_b, tc)
        for nm, solid in (("tube", tube), ("cap", cap)):
            export_step(solid, os.path.join(out, f"{nm}.step"))
            files[f"{nm}_step"] = os.path.join(out, f"{nm}.step")
    except Exception as e:
        log("step_failed", error=str(e)[:120])
    nb_used = int(spec["name"].split("x")[-1])
    summary = {"requirements": req, "wall_mm": t, "outer_radius_mm": ro, "stresses_mpa": {"hoop": st, "axial": sa, "radial": sr, "von_mises": vm, "allowed": allow},
               "cap_thickness_mm": tc, "cap_stress_mpa": cap_stress(p, ri, rbc, tc, nu), "end_force_n": F_end, "bolts": nb_used, "bolt_circle_radius_mm": rbc,
               "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"],
               "scope": "screen from textbook equations; not a code-compliant design and not tested"}
    json.dump(summary, open(os.path.join(out, "pressure_vessel.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "pressure_vessel.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"wall_mm": t, "cap_mm": tc, "bolts": nb_used, "verified": summary["verified"]}}
