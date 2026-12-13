"""Requirements in, a verified rotating shaft on two deep groove ball bearings out.
Requirements (JSON): radial_load_n (at the load point), load_position (0..1 of the bearing span from bearing 1, default 0.5), span_mm (centre to centre of the bearings),
rpm, required_life_h, torque_nm (steady, default 0), min_bore_mm (default 10), shaft_material (default 1018_cold_drawn), name.
Steps: (1) reactions of a simply supported shaft, R1 = F (1 - a), R2 = F a; (2) the smallest NSK single-row deep groove bearing in BEARINGS whose bore is at least min_bore and whose
ISO 281 basic life is at least required at the larger reaction (both ends get the same size); (3) the shaft is a plain rod of the bearing bore: bending M = F a (1 - a) L,
sigma = 32 M / (pi d^3), tau = 16 T / (pi d^3), static distortion-energy factor Sy / sqrt(sigma^2 + 3 tau^2) and a fully reversed rotating-bending fatigue factor (Shigley ch. 6
Marin Se, Goodman, with the steady torque as a von Mises mean stress); (4) a verify manifest with a bearing stage, a fatigue stage and the static rows, run, sealed and written with explain.md;
(5) STEP files of the shaft and a housing block with the two bearing bores.
Limits: bearing life is basic life only (no a_ISO), shaft stress has no keyway, shoulder or fillet stress concentration, the shaft is one diameter, bearing fits and preload
are not modelled, axial load is not handled, the housing is a plain block, nothing is built or tested."""
import json
import math
import os

from ..core.jobs import BadJob

# NSK single-row deep groove ball bearings, read from the NSK engineering pages https://www.nsk.com/engineering/<designation>-dgbb-sr.html on 13 Dec 2026.
# d, D, B in mm; Cr, C0r in N; limiting speed with grease in 1/min. SKF lists a different dynamic rating for the same size (6000: 4.75 kN), so ratings are the maker's own, not interchangeable.
BEARINGS = {
    "6000": {"d": 10, "D": 26, "B": 8, "Cr": 5050.0, "C0r": 1970.0, "n_grease": 30000},
    "6001": {"d": 12, "D": 28, "B": 8, "Cr": 5600.0, "C0r": 2370.0, "n_grease": 32000},
    "6002": {"d": 15, "D": 32, "B": 9, "Cr": 6150.0, "C0r": 2840.0, "n_grease": 26000},
    "6003": {"d": 17, "D": 35, "B": 10, "Cr": 6600.0, "C0r": 3250.0, "n_grease": 24000},
    "6004": {"d": 20, "D": 42, "B": 12, "Cr": 10300.0, "C0r": 5000.0, "n_grease": 20000},
}


def pick_bearing(Rmax, rpm, life_h, min_bore, shaft_ok=None):
    """smallest bearing that meets the life and speed AND (if `shaft_ok(d)` is given) whose bore makes a shaft that passes its own static and fatigue rows: the first version took the first bearing that met the life, and 71 of 162 swept cases returned a shaft that failed its record."""
    from . import lifecycle as LC
    life_met = False
    for name, b in BEARINGS.items():
        if b["d"] < min_bore or rpm > b["n_grease"]:
            continue
        r = LC.bearing_life({"name": name, "kind": "ball", "C_n": b["Cr"], "Fr_n": Rmax, "rpm": rpm, "required_h": life_h})
        if not r["pass"]:
            continue
        life_met = True
        if shaft_ok is None or shaft_ok(float(b["d"])):
            return name, r
    if life_met:
        raise BadJob(f"shaft_bearing: a bearing meets {life_h:g} h at {Rmax:.0f} N and {rpm:g} rpm, but no shaft the size of a listed bore (10 to 20 mm) passes static yield and fatigue; a stepped shaft or a larger bearing is needed")
    raise BadJob(f"shaft_bearing: no listed bearing (NSK 6000 to 6004) gives {life_h:g} h at {Rmax:.0f} N and {rpm:g} rpm")


def shaft_stress(F, a, L, T_nm, d):
    M = F * a * (1 - a) * L                       # N mm
    sb = 32 * M / (math.pi * d ** 3)
    tau = 16 * T_nm * 1000.0 / (math.pi * d ** 3)
    return M, sb, tau


def shaft_bearing(job, out, log, **opts):
    from . import verify as VF, materials as MAT
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("radial_load_n", "span_mm", "rpm", "required_life_h"):
        if k not in req:
            raise BadJob(f"shaft_bearing: requirements need {k!r}")
    os.makedirs(out, exist_ok=True)
    F, L, rpm, life = float(req["radial_load_n"]), float(req["span_mm"]), float(req["rpm"]), float(req["required_life_h"])
    a = float(req.get("load_position", 0.5))
    T = float(req.get("torque_nm", 0.0))
    mat = req.get("shaft_material", "1018_cold_drawn")
    R1, R2 = F * (1 - a), F * a
    from . import lifecycle as LC
    m0 = MAT.MATERIALS[mat]

    def shaft_ok(dd):
        _, sb_, tau_ = shaft_stress(F, a, L, T, dd)
        if m0["sy"] / math.sqrt(sb_ ** 2 + 3 * tau_ ** 2) < 1.5:
            return False
        sa_, sm_ = sb_, math.sqrt(3.0) * tau_
        return LC.fatigue_check({"name": "x", "material": mat, "diameter_mm": dd, "area_mm2": 1.0, "required_n": 1.5, "criterion": "goodman",
                                 "loads": [{"name": "rev", "max_n": sa_ + sm_, "min_n": sm_ - sa_, "cycles": rpm * 60.0 * life}]})["pass"]
    name, bl = pick_bearing(max(R1, R2), rpm, life, float(req.get("min_bore_mm", 10)), shaft_ok)
    b = BEARINGS[name]
    d = float(b["d"])
    M, sb, tau = shaft_stress(F, a, L, T, d)
    m = MAT.MATERIALS[mat]
    sa, sm = sb, math.sqrt(3.0) * tau          # fully reversed bending amplitude, steady torque as von Mises mean stress
    man = {"name": req.get("name", "shaft_bearing"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {
               "bearing": [{"name": f"bearing {name}", "kind": "ball", "C_n": b["Cr"], "Fr_n": max(R1, R2), "rpm": rpm, "required_h": life}],
               "fatigue": [{"name": "shaft at the load point, rotating bending", "material": mat, "diameter_mm": d, "area_mm2": 1.0, "required_n": 1.5, "criterion": "goodman",
                            "loads": [{"name": "one revolution", "max_n": sa + sm, "min_n": sm - sa, "cycles": rpm * 60.0 * life}]}],
               "formulas": [
                   {"name": "shaft static yield factor", "expr": f"{m['sy']} / sqrt({sb} ** 2 + 3 * {tau} ** 2)", "limit": 1.5, "op": ">=", "unit": "x",
                    "source": f"distortion energy, Sy {m['sy']} MPa ({mat}, materials.py), plain rod of the bearing bore {d:g} mm, M = F a (1 - a) L = {M:.0f} N mm; factor 1.5 chosen"},
                   {"name": "bearing speed against the grease limit", "expr": f"{b['n_grease']} / {rpm}", "limit": 1.0, "op": ">=", "unit": "x",
                    "source": f"NSK limiting speed with grease, {b['n_grease']} 1/min for {name}"}]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    files = {}
    try:
        from build123d import Cylinder, Box, Pos, export_step, Align
        shaft = Cylinder(d / 2, L + 2 * b["B"] + 10, align=(Align.CENTER, Align.CENTER, Align.CENTER))
        housing = Box(L + 2 * b["B"] + 20, b["D"] + 16, b["D"] + 16)
        for sx in (-L / 2, L / 2):
            housing = housing - Pos(sx, 0, 0) * (Cylinder(b["D"] / 2, b["B"] + 0.0).rotate(__import__("build123d").Axis.Y, 90))
        for nm, solid in (("shaft", shaft), ("housing", housing)):
            export_step(solid, os.path.join(out, f"{nm}.step"))
            files[f"{nm}_step"] = os.path.join(out, f"{nm}.step")
    except Exception as e:      # the record is the deliverable; geometry failure is reported, not hidden
        log("step_failed", error=str(e)[:120])
    summary = {"requirements": req, "bearing": name, "bearing_data": b, "reactions_n": [R1, R2], "L10h": bl["L10h"], "shaft_diameter_mm": d,
               "bending_stress_mpa": sb, "shear_stress_mpa": tau, "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"]}
    json.dump(summary, open(os.path.join(out, "shaft_bearing.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "shaft_bearing.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"bearing": name, "L10h": bl["L10h"], "shaft_diameter_mm": d, "verified": summary["verified"]}}
