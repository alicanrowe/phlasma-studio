"""Requirements in, a screened spur gear pair out (Lewis bending, optional Hertz contact). Simulation only, nothing built.
Requirements (JSON): torque_nm at the pinion (or power_kw with pinion_rpm), pinion_rpm, ratio (gear teeth / pinion teeth), material (default 1018_cold_drawn) or yield_mpa, profile ("milled" default; "cast", "hobbed", "ground"),
design_factor (default 3, Shigley's "moderate applications" example), ratio_tolerance (default 0.03), name.
Method (Shigley ch. 14 as reproduced in a lecture set, 20 degree full-depth teeth): tangential load Wt = 2 T / d; bending stress sigma = Kv Wt / (F m Y) (Lewis with the Barth velocity factor, metric form of eq. 14-8),
Kv = (A + V) / A with A = 3.05 cast, 6.1 cut or milled, 3.56 hobbed or shaped, 5.56 shaved or ground (V pitch-line speed in m/s); Y from Table 14-2 (12 teeth 0.245 up to a rack 0.485, linear in between and between the tabulated counts);
the smallest module in a preferred series, then the fewest pinion teeth (17 or more, the 20 degree undercut limit), then the narrowest face width of 3, 4 or 5 circular pitches for which BOTH gears keep sigma <= Sy / design_factor.
Surface strength from hardness: give hardness_hb (Brinell, 180 to 400, the softer gear) and steel_grade (1 default, or 2) for a through-hardened steel pair and Sc = 2.22 HB + 200 MPa (grade 1) or 2.41 HB + 237 MPa (grade 2), the AGMA contact fatigue strength at 1e7 cycles and 99 % reliability (Shigley fig. 14-5, equations as printed in a lecture set; a recalled US-unit form 322 HB + 29100 psi agrees); no life or reliability factor is applied, so use it for 1e7 cycles or more only.
Optional contact (pitting) check: give allowable_contact_mpa (the surface strength Sc of the weaker gear, from hardness; this tool does not estimate it) and optionally elastic_modulus_gpa and poissons_ratio (both gears, default steel 207 GPa and 0.292,
Shigley table A-5). The Hertz stress at the pitch point is sigma_c = Cp sqrt(Kv Wt / (F cos(phi)) (1/r1 + 1/r2)), r = d sin(phi) / 2 (Shigley eq. 14-11 to 14-14, Cp from eq. 14-13); it needs (Sc / sigma_c)^2 >= design_factor, a load-based factor as in Shigley example 14-3.
Limits: no fatigue life or reliability factors in either check, no AGMA geometry factors, contact ratio minimum 1.2 is my choice, no dynamic factor beyond Barth, no load sharing or overload factor, tooth outlines are standard involute polygons (gear_profile.py, DXF and STEP of each gear) with no root fillet and no tip relief, so the root stress concentration is not represented, no lubrication or temperature.
Sources disagree: Hamrock, Jacobson and Schmid's Table 14.4 lists lower Y for 13 to 17 teeth than Shigley (for example 17 teeth 0.264 against 0.303); Shigley's table is used and its values for 12, 18 and 20 teeth agree with other texts."""
import json
import math
import os

from ..core.jobs import BadJob
from . import gear_profile as GP, generator_contract as GC

# Shigley Table 14-2: number of teeth -> Y, 20 degree full depth, read from a lecture set reproducing the table (13 Dec 2026); the last entry is the rack
Y_TABLE = [(12, 0.245), (13, 0.261), (14, 0.277), (15, 0.290), (16, 0.296), (17, 0.303), (18, 0.309), (19, 0.314), (20, 0.322), (21, 0.328), (22, 0.331), (24, 0.337), (26, 0.346),
           (28, 0.353), (30, 0.359), (34, 0.371), (38, 0.384), (43, 0.397), (50, 0.409), (60, 0.422), (75, 0.435), (100, 0.447), (150, 0.460), (300, 0.472), (400, 0.480), (10 ** 9, 0.485)]
VELOCITY_A = {"cast": 3.05, "milled": 6.1, "hobbed": 3.56, "ground": 5.56}
V_QUALITY = {"cast": 7, "milled": 7, "hobbed": 7, "ground": 12}          # best AGMA quality number of the class: 3 to 7 commercial, 8 to 12 precision (Shigley sec. 14-7)
MODULES = [1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0]
PINION_TEETH = [17, 18, 20, 22, 24, 28]
MIN_CONTACT_RATIO = 1.2          # my choice: Shigley says "somewhat greater than unity, about 1.5" for a quality set; below about 1.2 one tooth pair carries the whole load for too long


def lewis_y(n):
    """linear between tabulated tooth counts; above 400 teeth the 400-tooth value (the rack entry is for an infinite count)"""
    if n < 12:
        raise BadJob("spur_gear: fewer than 12 teeth is outside the Lewis table")
    if n >= 400:
        return 0.480
    for (n0, y0), (n1, y1) in zip(Y_TABLE, Y_TABLE[1:]):
        if n0 <= n <= n1:
            return y0 + (y1 - y0) * (n - n0) / (n1 - n0)


def max_speed_ms(quality):
    """highest recommended pitch-line speed, m/s: [A + (Qv - 3)]^2 / 200, A = 50 + 56 (1 - B), B = 0.25 (12 - Qv)^(2/3) (Shigley eq. 14-28 and 14-29)"""
    A = 50 + 56 * (1 - 0.25 * (12 - quality) ** (2 / 3))
    return (A + quality - 3) ** 2 / 200.0


def bending_stress(Wt, F, m, Y, V, a):
    """sigma = Kv Wt / (F m Y), Kv = (a + V) / a, N, mm, m/s -> MPa"""
    return (a + V) / a * Wt / (F * m * Y)


def surface_strength_from_hardness(hb, grade=1):
    """AGMA contact fatigue strength of through-hardened steel at 1e7 cycles, 99 % reliability, MPa: 2.22 HB + 200 (grade 1) or 2.41 HB + 237 (grade 2); Brinell 180 to 400"""
    if grade not in (1, 2):
        raise BadJob("spur_gear: steel_grade must be 1 or 2")
    if not 180.0 <= hb <= 400.0:
        raise BadJob("spur_gear: hardness_hb must be between 180 and 400 (the range of the through-hardened steel fit)")
    return 2.22 * hb + 200.0 if grade == 1 else 2.41 * hb + 237.0


def elastic_coefficient(E1, nu1, E2, nu2):
    """Cp = [1 / (pi ((1 - nu1^2)/E1 + (1 - nu2^2)/E2))]^0.5, sqrt of the stress unit of E"""
    return math.sqrt(1.0 / (math.pi * ((1 - nu1 ** 2) / E1 + (1 - nu2 ** 2) / E2)))


def contact_stress(Wt, F, d1, d2, Kv, Cp, phi_deg=20.0):
    """Hertz stress at the pitch point (Shigley 14-14): Cp sqrt(Kv Wt / (F cos phi) (1/r1 + 1/r2)), r = d sin(phi) / 2; N, mm -> MPa when Cp is in sqrt(MPa)"""
    ph = math.radians(phi_deg)
    r1, r2 = d1 * math.sin(ph) / 2.0, d2 * math.sin(ph) / 2.0
    return Cp * math.sqrt(Kv * Wt / (F * math.cos(ph)) * (1.0 / r1 + 1.0 / r2))


OVERLAP_LIMIT = 0.01


def mesh_check(m, N1, N2, steps=40):
    """overlap of the two drawn outlines over one pinion pitch at the standard centre distance, tooth thickness on the pitch circle, contact ratio"""
    from shapely.geometry import Polygon, LineString
    from shapely import affinity
    g1, g2 = Polygon(GP.tooth_outline(m, N1)), Polygon(GP.tooth_outline(m, N2))
    C = m * (N1 + N2) / 2.0
    worst = 0.0
    for k in range(steps):
        th = 2 * math.pi / N1 * k / steps
        a = affinity.rotate(g1, th, origin=(0, 0), use_radians=True)
        b = affinity.translate(affinity.rotate(g2, math.pi - math.pi / N2 - th * N1 / N2, origin=(0, 0), use_radians=True), C, 0)
        worst = max(worst, a.intersection(b).area)
    r = m * N1 / 2.0
    ring = LineString([(r * math.cos(t / 2000.0 * 2 * math.pi / N1 - math.pi / N1), r * math.sin(t / 2000.0 * 2 * math.pi / N1 - math.pi / N1)) for t in range(2001)])
    arc = ring.intersection(g1).length
    return {"max_overlap_fraction": worst / (g1.area / N1), "thickness_ratio": arc / (math.pi * m / 2.0), "contact_ratio": GP.contact_ratio(m, N1, N2)}


def write_gear_files(out, m, N, face, tag):
    pts = GP.tooth_outline(m, N)
    files = {}
    try:
        import ezdxf
        doc = ezdxf.new("R2010")
        doc.modelspace().add_lwpolyline(pts, close=True)
        path = os.path.join(out, f"{tag}.dxf")
        doc.saveas(path)
        files[f"{tag}_dxf"] = path
    except ImportError:
        files[f"{tag}_dxf_error"] = "ezdxf not installed"
    try:
        from build123d import Polyline, make_face, extrude, export_step
        face_ = make_face(Polyline(*pts, close=True))
        export_step(extrude(face_, amount=face), os.path.join(out, f"{tag}.step"))
        files[f"{tag}_step"] = os.path.join(out, f"{tag}.step")
    except ImportError:
        files[f"{tag}_step_error"] = "build123d not installed"
    return files


def spur_gear(job, out, log, **opts):
    from . import verify as VF, materials as MAT
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    os.makedirs(out, exist_ok=True)
    if "pinion_rpm" not in req or "ratio" not in req or not ("torque_nm" in req or "power_kw" in req):
        raise BadJob("spur_gear: requirements need pinion_rpm, ratio and torque_nm (or power_kw)")
    GC.check_requirements("spur_gear", req, positive=("pinion_rpm", "ratio", "torque_nm", "power_kw", "yield_mpa", "allowable_contact_mpa", "elastic_modulus_gpa", "poissons_ratio"), zero_ok=("ratio_tolerance",), factors=("design_factor",), known=("profile", "material", "hardness_hb", "steel_grade",))
    n1, ratio = float(req["pinion_rpm"]), float(req["ratio"])
    T = float(req["torque_nm"]) if "torque_nm" in req else float(req["power_kw"]) * 1000.0 / (2 * math.pi * n1 / 60.0)
    if "torque_nm" in req and "power_kw" in req:
        Tp = float(req["power_kw"]) * 1000.0 / (2 * math.pi * n1 / 60.0)
        if abs(Tp / T - 1) > 0.02:             # 2 %: my choice, room for rounding
            raise BadJob(f"spur_gear: torque_nm {T:g} at {n1:g} rpm is {T * 2 * math.pi * n1 / 60e3:.3g} kW, and the job says power_kw {float(req['power_kw']):g} ({Tp:.3g} N m): give one of them, or make them agree")
        T = max(T, Tp)
    prof = req.get("profile", "milled")
    if prof not in VELOCITY_A:
        raise BadJob(f"spur_gear: profile must be one of {sorted(VELOCITY_A)}")
    a = VELOCITY_A[prof]
    nd = float(req.get("design_factor", 3.0))
    tol = float(req.get("ratio_tolerance", 0.03))
    mat = req.get("material", "1018_cold_drawn")
    sy = float(req["yield_mpa"]) if "yield_mpa" in req else MAT.MATERIALS[mat]["sy"]
    allow = sy / nd
    sc = float(req["allowable_contact_mpa"]) if "allowable_contact_mpa" in req else None
    if sc is None and "hardness_hb" in req:
        sc = surface_strength_from_hardness(float(req["hardness_hb"]), int(req.get("steel_grade", 1)))
    Eg_, nu_ = float(req.get("elastic_modulus_gpa", 207.0)) * 1000.0, float(req.get("poissons_ratio", 0.292))
    Cp = elastic_coefficient(Eg_, nu_, Eg_, nu_)
    pick = None
    tried = 0
    vmax, too_fast = max_speed_ms(V_QUALITY[prof]), None
    for m in MODULES:
        for Np in PINION_TEETH:
            Ng = round(ratio * Np)
            if abs(Ng / Np - ratio) / ratio > tol:
                continue
            if GP.contact_ratio(m, Np, Ng) < MIN_CONTACT_RATIO:
                continue
            d1, d2 = m * Np, m * Ng
            V = math.pi * d1 / 1000.0 * n1 / 60.0
            if V > vmax:
                too_fast = min(V, too_fast or V)
                continue
            Wt = 2000.0 * T / d1
            cp = math.pi * m
            for k in (3, 4, 5):
                F = min(math.ceil(k * cp), math.floor(5 * cp))      # whole millimetres, never past 5 circular pitches (a plain ceil gave 24 mm against a 23.56 mm limit)
                if F < 3 * cp:
                    continue
                tried += 1
                s1 = bending_stress(Wt, F, m, lewis_y(Np), V, a)
                s2 = bending_stress(Wt, F, m, lewis_y(Ng), V, a)
                sigc = contact_stress(Wt, F, d1, d2, (a + V) / a, Cp) if sc is not None else None
                if max(s1, s2) <= allow and (sc is None or (sc / sigc) ** 2 >= nd):
                    pick = dict(sigc=sigc, m=m, Np=Np, Ng=Ng, F=F, k=k, d1=d1, d2=d2, V=V, Wt=Wt, s1=s1, s2=s2, Y1=lewis_y(Np), Y2=lewis_y(Ng))
                    break
            if pick:
                break
        if pick:
            break
    if pick is None:
        if too_fast is not None and not tried:
            raise BadJob(f"spur_gear: even the smallest pinion runs at {too_fast:.0f} m/s at {n1:g} rpm; {prof} teeth are good for {vmax:.0f} m/s (Shigley eq. 14-29 at AGMA quality {V_QUALITY[prof]}), and the velocity factor says nothing beyond that")
        contact_note = f" and a contact load factor of {nd:g} on Sc {sc:g} MPa" if sc is not None else ""
        raise BadJob(f"spur_gear: no module up to {MODULES[-1]:g} mm with 17 to {PINION_TEETH[-1]} pinion teeth and a face of 3 to 5 circular pitches keeps both gears under Sy / {nd:g} = {allow:.0f} MPa in bending{contact_note} at {T:.1f} N m and ratio {ratio:g}")
    p = pick
    log("picked", sizes_tried=tried, module_mm=p["m"], teeth=[p["Np"], p["Ng"]], face_mm=p["F"])
    p_cp = math.pi * p["m"]
    mesh = mesh_check(p["m"], p["Np"], p["Ng"])
    man = {"name": req.get("name", "spur_gear"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {"formulas": [
               {"name": "pinion Lewis bending stress against yield over the factor", "expr": f"{allow} / {p['s1']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"sigma = Kv Wt / (F m Y), Wt {p['Wt']:.0f} N, F {p['F']} mm, m {p['m']:g} mm, Y {p['Y1']:.3f} ({p['Np']} teeth, Shigley table 14-2), V {p['V']:.2f} m/s, Kv {(a + p['V']) / a:.3f} ({prof}); Sy {sy:g} MPa over {nd:g}"},
               {"name": "gear Lewis bending stress against yield over the factor", "expr": f"{allow} / {p['s2']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"same load on {p['Ng']} teeth, Y {p['Y2']:.3f}"},
               *([{"name": "Hertz contact stress at the pitch point: load factor (Sc / sigma_c)^2 over the design factor", "expr": f"({sc} / {p['sigc']}) ** 2 / {nd}", "limit": 1.0, "op": ">=", "unit": "x",
                   "source": f"sigma_c = Cp sqrt(Kv Wt / (F cos phi) (1/r1 + 1/r2)) = {p['sigc']:.0f} MPa, Cp {Cp:.1f} sqrt(MPa) (E {Eg_ / 1000:g} GPa, nu {nu_:g}), Sc {sc:g} MPa given by the user (Shigley eq. 14-11 to 14-14)"}] if sc is not None else []),
               {"name": "pitch-line speed within the range of the tooth quality", "expr": f"{vmax} / {p['V']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"V {p['V']:.2f} m/s against [A + (Qv - 3)]^2 / 200 = {vmax:.1f} m/s at Qv {V_QUALITY[prof]}, the best number of the class ({prof}); Shigley eq. 14-29"},
               {"name": "contact ratio at least the chosen minimum", "expr": f"{mesh['contact_ratio']} / {MIN_CONTACT_RATIO}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": "mc = (sqrt(ra1^2 - rb1^2) + sqrt(ra2^2 - rb2^2) - C sin phi) / (pi m cos phi), Shigley; the minimum 1.2 is my choice"},
               {"name": "meshed outlines do not overlap over one tooth pitch", "expr": f"{OVERLAP_LIMIT} / max({mesh['max_overlap_fraction']}, 1e-12)", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"40 steps of the drawn involute outlines at the standard centre distance, worst overlap area as a fraction of one tooth's area {mesh['max_overlap_fraction']:.2e}, polygon (not exact curve), no backlash, no root fillet drawn"},
               {"name": "pitch-circle tooth thickness against pi m / 2", "expr": f"{mesh['thickness_ratio']}", "limit": 0.995, "op": ">=", "unit": "x",
                "source": "arc length of the pinion tooth outline on its pitch circle over pi m / 2 (should be 1.000 within the polygon's sampling)"},
               {"name": "pinion at least 17 teeth (no undercut at 20 degrees)", "expr": f"{p['Np']} / 17", "limit": 1.0, "op": ">=", "unit": "x", "source": "Shigley: 17 teeth is the 20 degree full-depth undercut limit"},
               {"name": "face width at least 3 circular pitches", "expr": f"{p['F']} / {3 * p_cp}", "limit": 1.0, "op": ">=", "unit": "x", "source": "Shigley: F between 3 p and 5 p as a general rule"},
               {"name": "face width at most 5 circular pitches", "expr": f"{5 * p_cp} / {p['F']}", "limit": 1.0, "op": ">=", "unit": "x", "source": "Shigley: F between 3 p and 5 p as a general rule"},
               {"name": "tooth ratio within tolerance of the requirement", "expr": f"{tol} / {max(abs(p['Ng'] / p['Np'] - ratio) / ratio, 1e-9)}", "limit": 1.0, "op": ">=", "unit": "x", "source": f"{p['Ng']}/{p['Np']} = {p['Ng'] / p['Np']:.4f} against {ratio:g}"}]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    summary = {"requirements": req, "module_mm": p["m"], "pinion_teeth": p["Np"], "gear_teeth": p["Ng"], "face_width_mm": p["F"], "face_in_circular_pitches": p["F"] / (math.pi * p["m"]),
               "pitch_diameters_mm": [p["d1"], p["d2"]], "centre_distance_mm": (p["d1"] + p["d2"]) / 2, "pitch_line_speed_ms": p["V"], "tangential_load_n": p["Wt"],
               "bending_stress_mpa": [p["s1"], p["s2"]], "contact_stress_mpa": p["sigc"], "surface_strength_mpa": sc, "contact_ratio": mesh["contact_ratio"], "mesh_overlap_fraction": mesh["max_overlap_fraction"], "allowable_mpa": allow, "velocity_factor": (a + p["V"]) / a, "ratio": p["Ng"] / p["Np"],
               "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"]}
    json.dump(summary, open(os.path.join(out, "spur_gear.json"), "w"), indent=1, default=float)
    files = {**write_gear_files(out, p["m"], p["Np"], p["F"], "pinion"), **write_gear_files(out, p["m"], p["Ng"], p["F"], "gear")}
    return {"outputs": {"summary": os.path.join(out, "spur_gear.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"module_mm": p["m"], "teeth": [p["Np"], p["Ng"]], "face_mm": p["F"], "verified": summary["verified"]}}
