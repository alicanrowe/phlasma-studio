"""Requirements in, a screened spur gear pair out (Lewis bending only). Simulation only, nothing built.
Requirements (JSON): torque_nm at the pinion (or power_kw with pinion_rpm), pinion_rpm, ratio (gear teeth / pinion teeth), material (default 1018_cold_drawn) or yield_mpa, profile ("milled" default; "cast", "hobbed", "ground"),
design_factor (default 3, Shigley's "moderate applications" example), ratio_tolerance (default 0.03), name.
Method (Shigley ch. 14 as reproduced in a lecture set, 20 degree full-depth teeth): tangential load Wt = 2 T / d; bending stress sigma = Kv Wt / (F m Y) (Lewis with the Barth velocity factor, metric form of eq. 14-8),
Kv = (A + V) / A with A = 3.05 cast, 6.1 cut or milled, 3.56 hobbed or shaped, 5.56 shaved or ground (V pitch-line speed in m/s); Y from Table 14-2 (12 teeth 0.245 up to a rack 0.485, linear in between and between the tabulated counts);
the smallest module in a preferred series, then the fewest pinion teeth (17 or more, the 20 degree undercut limit), then the narrowest face width of 3, 4 or 5 circular pitches for which BOTH gears keep sigma <= Sy / design_factor.
Limits: bending only. No contact (pitting) stress, no fatigue, no dynamic factor beyond Barth, no load sharing or overload factor, no tooth geometry or STEP (a pair is a table of numbers, not a drawn gear), no lubrication or temperature.
Sources disagree: Hamrock, Jacobson and Schmid's Table 14.4 lists lower Y for 13 to 17 teeth than Shigley (for example 17 teeth 0.264 against 0.303); Shigley's table is used and its values for 12, 18 and 20 teeth agree with other texts."""
import json
import math
import os

from ..core.jobs import BadJob

# Shigley Table 14-2: number of teeth -> Y, 20 degree full depth, read from a lecture set reproducing the table (13 Dec 2026); the last entry is the rack
Y_TABLE = [(12, 0.245), (13, 0.261), (14, 0.277), (15, 0.290), (16, 0.296), (17, 0.303), (18, 0.309), (19, 0.314), (20, 0.322), (21, 0.328), (22, 0.331), (24, 0.337), (26, 0.346),
           (28, 0.353), (30, 0.359), (34, 0.371), (38, 0.384), (43, 0.397), (50, 0.409), (60, 0.422), (75, 0.435), (100, 0.447), (150, 0.460), (300, 0.472), (400, 0.480), (10 ** 9, 0.485)]
VELOCITY_A = {"cast": 3.05, "milled": 6.1, "hobbed": 3.56, "ground": 5.56}
MODULES = [1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0]
PINION_TEETH = [17, 18, 20, 22, 24, 28]


def lewis_y(n):
    """linear between tabulated tooth counts; above 400 teeth the 400-tooth value (the rack entry is for an infinite count)"""
    if n < 12:
        raise BadJob("spur_gear: fewer than 12 teeth is outside the Lewis table")
    if n >= 400:
        return 0.480
    for (n0, y0), (n1, y1) in zip(Y_TABLE, Y_TABLE[1:]):
        if n0 <= n <= n1:
            return y0 + (y1 - y0) * (n - n0) / (n1 - n0)


def bending_stress(Wt, F, m, Y, V, a):
    """sigma = Kv Wt / (F m Y), Kv = (a + V) / a, N, mm, m/s -> MPa"""
    return (a + V) / a * Wt / (F * m * Y)


def spur_gear(job, out, log, **opts):
    from . import verify as VF, materials as MAT
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    os.makedirs(out, exist_ok=True)
    if "pinion_rpm" not in req or "ratio" not in req or not ("torque_nm" in req or "power_kw" in req):
        raise BadJob("spur_gear: requirements need pinion_rpm, ratio and torque_nm (or power_kw)")
    n1, ratio = float(req["pinion_rpm"]), float(req["ratio"])
    T = float(req["torque_nm"]) if "torque_nm" in req else float(req["power_kw"]) * 1000.0 / (2 * math.pi * n1 / 60.0)
    prof = req.get("profile", "milled")
    if prof not in VELOCITY_A:
        raise BadJob(f"spur_gear: profile must be one of {sorted(VELOCITY_A)}")
    a = VELOCITY_A[prof]
    nd = float(req.get("design_factor", 3.0))
    tol = float(req.get("ratio_tolerance", 0.03))
    mat = req.get("material", "1018_cold_drawn")
    sy = float(req["yield_mpa"]) if "yield_mpa" in req else MAT.MATERIALS[mat]["sy"]
    allow = sy / nd
    pick = None
    tried = 0
    for m in MODULES:
        for Np in PINION_TEETH:
            Ng = round(ratio * Np)
            if abs(Ng / Np - ratio) / ratio > tol:
                continue
            d1, d2 = m * Np, m * Ng
            V = math.pi * d1 / 1000.0 * n1 / 60.0
            Wt = 2000.0 * T / d1
            cp = math.pi * m
            for k in (3, 4, 5):
                F = min(math.ceil(k * cp), math.floor(5 * cp))      # whole millimetres, never past 5 circular pitches (a plain ceil gave 24 mm against a 23.56 mm limit)
                if F < 3 * cp:
                    continue
                tried += 1
                s1 = bending_stress(Wt, F, m, lewis_y(Np), V, a)
                s2 = bending_stress(Wt, F, m, lewis_y(Ng), V, a)
                if max(s1, s2) <= allow:
                    pick = dict(m=m, Np=Np, Ng=Ng, F=F, k=k, d1=d1, d2=d2, V=V, Wt=Wt, s1=s1, s2=s2, Y1=lewis_y(Np), Y2=lewis_y(Ng))
                    break
            if pick:
                break
        if pick:
            break
    if pick is None:
        raise BadJob(f"spur_gear: no module up to {MODULES[-1]:g} mm with 17 to {PINION_TEETH[-1]} pinion teeth and a face of 3 to 5 circular pitches keeps both gears under Sy / {nd:g} = {allow:.0f} MPa in bending at {T:.1f} N m and ratio {ratio:g}")
    p = pick
    p_cp = math.pi * p["m"]
    man = {"name": req.get("name", "spur_gear"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {"formulas": [
               {"name": "pinion Lewis bending stress against yield over the factor", "expr": f"{allow} / {p['s1']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"sigma = Kv Wt / (F m Y), Wt {p['Wt']:.0f} N, F {p['F']} mm, m {p['m']:g} mm, Y {p['Y1']:.3f} ({p['Np']} teeth, Shigley table 14-2), V {p['V']:.2f} m/s, Kv {(a + p['V']) / a:.3f} ({prof}); Sy {sy:g} MPa over {nd:g}"},
               {"name": "gear Lewis bending stress against yield over the factor", "expr": f"{allow} / {p['s2']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"same load on {p['Ng']} teeth, Y {p['Y2']:.3f}"},
               {"name": "pinion at least 17 teeth (no undercut at 20 degrees)", "expr": f"{p['Np']} / 17", "limit": 1.0, "op": ">=", "unit": "x", "source": "Shigley: 17 teeth is the 20 degree full-depth undercut limit"},
               {"name": "face width at least 3 circular pitches", "expr": f"{p['F']} / {3 * p_cp}", "limit": 1.0, "op": ">=", "unit": "x", "source": "Shigley: F between 3 p and 5 p as a general rule"},
               {"name": "face width at most 5 circular pitches", "expr": f"{5 * p_cp} / {p['F']}", "limit": 1.0, "op": ">=", "unit": "x", "source": "Shigley: F between 3 p and 5 p as a general rule"},
               {"name": "tooth ratio within tolerance of the requirement", "expr": f"{tol} / {max(abs(p['Ng'] / p['Np'] - ratio) / ratio, 1e-9)}", "limit": 1.0, "op": ">=", "unit": "x", "source": f"{p['Ng']}/{p['Np']} = {p['Ng'] / p['Np']:.4f} against {ratio:g}"}]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    summary = {"requirements": req, "module_mm": p["m"], "pinion_teeth": p["Np"], "gear_teeth": p["Ng"], "face_width_mm": p["F"], "face_in_circular_pitches": p["F"] / (math.pi * p["m"]),
               "pitch_diameters_mm": [p["d1"], p["d2"]], "centre_distance_mm": (p["d1"] + p["d2"]) / 2, "pitch_line_speed_ms": p["V"], "tangential_load_n": p["Wt"],
               "bending_stress_mpa": [p["s1"], p["s2"]], "allowable_mpa": allow, "velocity_factor": (a + p["V"]) / a, "ratio": p["Ng"] / p["Np"],
               "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"]}
    json.dump(summary, open(os.path.join(out, "spur_gear.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "spur_gear.json"), **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"module_mm": p["m"], "teeth": [p["Np"], p["Ng"]], "face_mm": p["F"], "verified": summary["verified"]}}
