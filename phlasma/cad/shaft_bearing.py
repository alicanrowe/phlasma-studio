"""Requirements in, a verified rotating shaft on two deep groove ball bearings out.
Requirements (JSON): radial_load_n (at the load point), load_position (0..1 of the bearing span from bearing 1, default 0.5), span_mm (centre to centre of the bearings),
rpm, required_life_h, torque_nm (steady, default 0), min_bore_mm (default 10), shaft_material (default 1018_cold_drawn), name.
Steps: (1) reactions of a simply supported shaft, R1 = F (1 - a), R2 = F a; (2) the smallest NSK single-row deep groove bearing in BEARINGS whose bore is at least min_bore and whose
ISO 281 basic life is at least required at the larger reaction (both ends get the same size); (3) the shaft is a plain rod of the bearing bore: bending M = F a (1 - a) L,
sigma = 32 M / (pi d^3), tau = 16 T / (pi d^3), static distortion-energy factor Sy / sqrt(sigma^2 + 3 tau^2) and a fully reversed rotating-bending fatigue factor (Shigley ch. 6
Marin Se, Goodman, with the steady torque as a von Mises mean stress); (4) a verify manifest with a bearing stage, a fatigue stage and the static rows, run, sealed and written with explain.md;
(5) STEP files of the shaft and a housing block with the two bearing bores.
Optional stepped shaft: body_diameter_mm (at the load), fillet_radius_mm and shoulder_offset_mm (default 10, from the bearing centre): the seat at the bearing bore is checked at the fillet with the Roark/Pilkey Kt on the bending amplitude (the larger of two handbook sets and, where it applies, the Noda 1997 numerical value) and the torsion Kt on the steady shear (one source) (stress_concentration.py, bending h/r 0.25 to 20 (one source above 2), torsion h/r 0.25 to 4 or inside the Noda table, outside either range the pick skips that bore, q = 1 so no notch-sensitivity credit); outside the fit's range the pick skips that bore.
Limits: bearing life is basic life only (no a_ISO), shaft stress has no keyway, shoulder or fillet stress concentration, the shaft is one diameter, bearing fits and preload
are not modelled, axial load is not handled, the housing is a plain block, nothing is built or tested."""
import json
import math
import os

from ..core.jobs import BadJob
from . import generator_contract as GC

# NSK single-row deep groove ball bearings, read from the NSK engineering pages https://www.nsk.com/engineering/<designation>-dgbb-sr.html on 13 Dec 2026.
# d, D, B in mm; Cr, C0r in N; limiting speed with grease in 1/min. SKF lists a different dynamic rating for the same size (6000: 4.75 kN), so ratings are the maker's own, not interchangeable.
BEARINGS = {
    "6000": {"d": 10, "D": 26, "B": 8, "Cr": 5050.0, "C0r": 1970.0, "n_grease": 30000},
    "6001": {"d": 12, "D": 28, "B": 8, "Cr": 5600.0, "C0r": 2370.0, "n_grease": 32000},
    "6002": {"d": 15, "D": 32, "B": 9, "Cr": 6150.0, "C0r": 2840.0, "n_grease": 26000},
    "6003": {"d": 17, "D": 35, "B": 10, "Cr": 6600.0, "C0r": 3250.0, "n_grease": 24000},
    "6004": {"d": 20, "D": 42, "B": 12, "Cr": 10300.0, "C0r": 5000.0, "n_grease": 20000},
}

# SKF basic dynamic ratings for the same designations, kN -> N, only those read from a source on 13 Dec 2026 (SKF 6002 and 6004 specification sheets, 6000 from a distributor listing of the standard open type; the W 6000 variant lists 3.97 kN). 6001 and 6003 were not found, so they carry the NSK value alone.
SKF_CR = {"6000": 4750.0, "6002": 5850.0, "6004": 9950.0}


def design_cr(name):
    """dynamic rating used for life: the lower of the NSK and (where read) SKF values, so a pick does not depend on which maker's catalogue is believed."""
    b = BEARINGS[name]
    return min(b["Cr"], SKF_CR.get(name, b["Cr"]))


def pick_bearing(Rmax, rpm, life_h, min_bore, shaft_ok=None):
    """smallest bearing that meets the life and speed AND (if `shaft_ok(d)` is given) whose bore makes a shaft that passes its own static and fatigue rows: the first version took the first bearing that met the life, and 71 of 162 swept cases returned a shaft that failed its record."""
    from . import lifecycle as LC
    life_met = False
    for name, b in BEARINGS.items():
        if b["d"] < min_bore or rpm > b["n_grease"]:
            continue
        r = LC.bearing_life({"name": name, "kind": "ball", "C_n": design_cr(name), "C0_n": b["C0r"], "Fr_n": Rmax, "rpm": rpm, "required_h": life_h})
        if not r["pass"]:
            continue
        life_met = True
        if shaft_ok is None or shaft_ok(float(b["d"])):
            return name, r
    if life_met:
        raise BadJob(f"shaft_bearing: a bearing meets {life_h:g} h at {Rmax:.0f} N and {rpm:g} rpm, but no shaft the size of a listed bore (10 to 20 mm) passes static yield, fatigue and the slope limit; a stepped shaft or a larger bearing is needed")
    raise BadJob(f"shaft_bearing: no listed bearing (NSK 6000 to 6004) gives {life_h:g} h at {Rmax:.0f} N and {rpm:g} rpm with that load inside its static rating")


def shaft_stress(F, a, L, T_nm, d):
    M = F * a * (1 - a) * L                       # N mm
    sb = 32 * M / (math.pi * d ** 3)
    tau = 16 * T_nm * 1000.0 / (math.pi * d ** 3)
    return M, sb, tau


SLOPE_LIMIT_RAD = {"deep_groove_ball": (0.001, 0.003), "deep_groove_ball_alt": (0.004, 0.004)}   # two sources disagree (see slope_limit): study-guide table 7-2 summary 0.001-0.003; a lecture set 0.004


def slope_limit():
    """allowed shaft slope at a deep groove ball bearing: Shigley table 7-2 as summarised in a study guide gives 0.001 to 0.003 rad, a Shigley-based lecture set says 0.004 rad. The tightest figure (0.001) is used. Not read from the table itself."""
    return min(v[0] for v in SLOPE_LIMIT_RAD.values())


def beam_deflection(F, a, L, E, sections, n=2000):
    """simply supported beam, point load F at a*L, flexural rigidity EI(x) piecewise: sections = [(x0, x1, d_mm)] covering 0..L. Moment-area double integration:
    curvature M/EI integrated twice, rotated to zero deflection at both supports. Returns (slope at left, slope at right, deflection under the load), mm and rad (magnitudes).
    For one diameter it equals the closed form theta_A = F b (L^2 - b^2) / (6 L E I), y = F a^2 b^2 / (3 E I L)."""
    xs = [L * i / n for i in range(n + 1)]
    R1 = F * (1 - a)
    xl = a * L

    def M(x):
        return R1 * x if x <= xl else R1 * x - F * (x - xl)

    def EI(x):
        for x0, x1, dd in sections:
            if x0 <= x <= x1:
                return E * math.pi * dd ** 4 / 64.0
        return E * math.pi * sections[-1][2] ** 4 / 64.0
    k = [M(x) / EI(x) for x in xs]
    h = L / n
    th = [0.0]                                    # slope up to a constant, trapezoid
    for i in range(1, n + 1):
        th.append(th[-1] + 0.5 * h * (k[i - 1] + k[i]))
    y = [0.0]
    for i in range(1, n + 1):
        y.append(y[-1] + 0.5 * h * (th[i - 1] + th[i]))
    c = -y[-1] / L                                # add c to the slope so the deflection returns to zero at x = L
    slope = [t + c for t in th]
    yy = [y[i] + c * xs[i] for i in range(n + 1)]
    i_load = int(round(a * n))
    return abs(slope[0]), abs(slope[-1]), abs(yy[i_load])


def shaft_bearing(job, out, log, **opts):
    from . import verify as VF, materials as MAT
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("radial_load_n", "span_mm", "rpm", "required_life_h"):
        if k not in req:
            raise BadJob(f"shaft_bearing: requirements need {k!r}")
    GC.check_requirements("shaft_bearing", req, positive=("radial_load_n", "span_mm", "rpm", "required_life_h", "min_bore_mm", "body_diameter_mm", "shoulder_offset_mm", "max_slope_rad", "max_deflection_mm"), zero_ok=("torque_nm", "fillet_radius_mm"), known=("load_position", "shaft_material",))
    if not 0.0 < float(req.get("load_position", 0.5)) < 1.0:
        raise BadJob("shaft_bearing: load_position must lie between the bearings (above 0, below 1); an overhung load is not handled")
    os.makedirs(out, exist_ok=True)
    F, L, rpm, life = float(req["radial_load_n"]), float(req["span_mm"]), float(req["rpm"]), float(req["required_life_h"])
    a = float(req.get("load_position", 0.5))
    T = float(req.get("torque_nm", 0.0))
    mat = req.get("shaft_material", "1018_cold_drawn")
    R1, R2 = F * (1 - a), F * a
    from . import lifecycle as LC
    m0 = MAT.MATERIALS[mat]

    Db = float(req["body_diameter_mm"]) if "body_diameter_mm" in req else None       # a stepped shaft: body Db at the load, the bearing bore d at the seats
    rf = float(req.get("fillet_radius_mm", 0.0))
    xs = float(req.get("shoulder_offset_mm", 10.0))                                  # shoulder distance from the bearing centre
    if Db is not None and rf <= 0:
        raise BadJob("shaft_bearing: a stepped shaft (body_diameter_mm) needs fillet_radius_mm")
    if Db is not None and not xs < min(a, 1 - a) * L:
        raise BadJob(f"shaft_bearing: the shoulder, {xs:g} mm from the bearing centre, is past the load; the load must sit on the body")
    def room(dd):
        """why a fillet of this radius cannot be turned at the shoulder of a shaft of bore dd, or None"""
        B_ = next(b_["B"] for b_ in BEARINGS.values() if b_["d"] == dd)
        if rf > (Db - dd) / 2 + 1e-9:
            return f"{dd:g} mm seat: the step to the body is {(Db - dd) / 2:g} mm"
        return f"{dd:g} mm seat: the fillet starts {xs - rf:g} mm from the bearing's middle and the bearing reaches {B_ / 2:g} mm" if xs - rf < B_ / 2 - 1e-9 else None
    if Db is not None:
        why = [room(b_["d"]) for b_ in BEARINGS.values() if float(req.get("min_bore_mm", 10)) <= b_["d"] < Db]
        if why and all(why):
            raise BadJob(f"shaft_bearing: a {rf:g} mm fillet does not fit this shoulder on any listed bore ({'; '.join(why)})")
    Rmax_ = max(R1, R2)
    cycles = rpm * 60.0 * life

    def fatigue_specs(dd):
        """the fatigue specs the shaft needs for bore dd (load-point section, plus the fillet at the seat when stepped); None if the step does not fit the fit's range"""
        body = Db if Db is not None else dd
        _, sb_, tau_ = shaft_stress(F, a, L, T, body)
        sa_, sm_ = sb_, math.sqrt(3.0) * tau_
        specs = [{"name": "shaft at the load point, rotating bending", "material": mat, "diameter_mm": body, "area_mm2": 1.0, "loading": "bending", "required_n": 1.5, "criterion": "goodman",
                  "loads": [{"name": "one revolution", "max_n": sa_ + sm_, "min_n": sm_ - sa_, "cycles": cycles}]}]
        if Db is not None:
            from .stress_concentration import kt_shoulder_bending, kt_shoulder_torsion
            ktb = kt_shoulder_bending(Db, dd, rf)
            ktt = kt_shoulder_torsion(Db, dd, rf)
            Mf = Rmax_ * xs                                                          # N mm at the shoulder
            saf, tauf = ktb * 32 * Mf / (math.pi * dd ** 3), ktt * 16 * T * 1000.0 / (math.pi * dd ** 3)
            smf = math.sqrt(3.0) * tauf
            specs.append({"name": f"shaft seat at the shoulder fillet, Kt bending {ktb:.2f}, torsion {ktt:.2f}", "material": mat, "diameter_mm": dd, "area_mm2": 1.0, "loading": "bending", "required_n": 1.5, "criterion": "goodman",
                          "loads": [{"name": "one revolution", "max_n": saf + smf, "min_n": smf - saf, "cycles": cycles}]})
        return specs

    Emod = m0["E"] * 1000.0                                                          # MPa
    max_slope = float(req["max_slope_rad"]) if "max_slope_rad" in req else slope_limit()
    max_defl = float(req["max_deflection_mm"]) if "max_deflection_mm" in req else None

    def deflection(dd):
        secs = [(0.0, L, dd)] if Db is None else [(0.0, min(xs, L / 2), dd), (min(xs, L / 2), L - min(xs, L / 2), Db), (L - min(xs, L / 2), L, dd)]
        return beam_deflection(F, a, L, Emod, secs)

    def shaft_ok(dd):
        if Db is not None and (not Db > dd or room(dd)):
            return False
        s1, s2, y = deflection(dd)
        if max(s1, s2) > max_slope or (max_defl is not None and y > max_defl):
            return False
        body = Db if Db is not None else dd
        _, sb_, tau_ = shaft_stress(F, a, L, T, body)
        if m0["sy"] / math.sqrt(sb_ ** 2 + 3 * tau_ ** 2) < 1.5:
            return False
        try:
            specs = fatigue_specs(dd)
        except ValueError:
            return False
        return all(LC.fatigue_check(sp)["pass"] for sp in specs)
    name, bl = pick_bearing(max(R1, R2), rpm, life, float(req.get("min_bore_mm", 10)), shaft_ok)
    b = BEARINGS[name]
    d = float(b["d"])
    log("picked", bearing=name, bore_mm=d)
    M, sb, tau = shaft_stress(F, a, L, T, Db if Db is not None else d)
    m = MAT.MATERIALS[mat]
    sl1, sl2, defl = deflection(d)
    sa, sm = sb, math.sqrt(3.0) * tau          # fully reversed bending amplitude, steady torque as von Mises mean stress
    shaft_desc = f"stepped shaft, body {Db:g} mm" if Db is not None else f"plain rod of the bearing bore {d:g} mm"
    man = {"name": req.get("name", "shaft_bearing"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {
               "bearing": [{"name": f"bearing {name}", "kind": "ball", "C_n": design_cr(name), "C0_n": b["C0r"], "Fr_n": max(R1, R2), "rpm": rpm, "required_h": life}],
               "fatigue": fatigue_specs(d),
               "formulas": [
                   {"name": "shaft static yield factor", "expr": f"{m['sy']} / sqrt({sb} ** 2 + 3 * {tau} ** 2)", "limit": 1.5, "op": ">=", "unit": "x",
                    "source": f"distortion energy, Sy {m['sy']} MPa ({mat}, materials.py), {shaft_desc}, M = F a (1 - a) L = {M:.0f} N mm; factor 1.5 chosen"},
                   {"name": "shaft slope at the bearings against the limit", "expr": f"{max_slope} / {max(sl1, sl2)}", "limit": 1.0, "op": ">=", "unit": "x",
                    "source": f"numerical moment-area integration of M/EI (equals the closed form for one diameter; test), E {m['E']} GPa; limit {max_slope:g} rad = " + ("user input" if "max_slope_rad" in req else "tightest of 0.001 to 0.003 (Shigley table 7-2 as summarised in a study guide) and 0.004 (a lecture set), table not read")}]
               + ([{"name": "shaft deflection under the load against the limit", "expr": f"{max_defl} / {defl}", "limit": 1.0, "op": ">=", "unit": "x", "source": "same integration; limit is user input"}] if max_defl is not None else []) + [
                   {"name": "bearing speed against the grease limit", "expr": f"{b['n_grease']} / {rpm}", "limit": 1.0, "op": ">=", "unit": "x",
                    "source": f"NSK limiting speed with grease, {b['n_grease']} 1/min for {name}"}]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    files = {}
    try:
        from build123d import Cylinder, Box, Pos, export_step, Align
        shaft = Cylinder(d / 2, L + 2 * b["B"] + 10, align=(Align.CENTER, Align.CENTER, Align.CENTER))
        if Db is not None:                       # the body between the two shoulders (the fillets are not drawn)
            shaft = shaft + Cylinder(Db / 2, L - 2 * xs, align=(Align.CENTER, Align.CENTER, Align.CENTER))
        housing = Box(L + 2 * b["B"] + 20, b["D"] + 16, b["D"] + 16)
        for sx in (-L / 2, L / 2):
            housing = housing - Pos(sx, 0, 0) * (Cylinder(b["D"] / 2, b["B"] + 0.0).rotate(__import__("build123d").Axis.Y, 90))
        housing = housing - Cylinder((Db or d) / 2 + 1.0, L + 2 * b["B"] + 30).rotate(__import__("build123d").Axis.Y, 90)          # 1 mm of air round the shaft; without it the shaft ran through solid metal
        for nm, solid in (("shaft", shaft), ("housing", housing)):
            export_step(solid, os.path.join(out, f"{nm}.step"))
            files[f"{nm}_step"] = os.path.join(out, f"{nm}.step")
    except Exception as e:      # the record is the deliverable; geometry failure is reported, not hidden
        log("step_failed", error=str(e)[:120])
    summary = {"requirements": req, "bearing": name, "bearing_data": b, "reactions_n": [R1, R2], "L10h": bl["L10h"], "shaft_diameter_mm": d, "body_diameter_mm": Db,
               "slope_rad": [sl1, sl2], "deflection_mm": defl, "bending_stress_mpa": sb, "shear_stress_mpa": tau, "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"]}
    json.dump(summary, open(os.path.join(out, "shaft_bearing.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "shaft_bearing.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"bearing": name, "L10h": bl["L10h"], "shaft_diameter_mm": d, "verified": summary["verified"]}}
