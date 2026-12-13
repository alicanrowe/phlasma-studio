"""Requirements in, a verified helical compression spring out (music wire, squared and ground ends).
Requirements (JSON): force_n at deflection_mm (the working point), max_od_mm, optional min_id_mm (a rod it must clear), end_support ("flat_flat" alpha 0.5, "pivot_flat" alpha 1,
"free_flat" alpha 2; default "flat_flat"), clash (fraction of the working deflection kept before solid, default 0.15, Shigley's xi), solid_factor (default 1.2: the solid-height shear stress must
leave this factor against the torsional yield; chosen), name.
Steps: for each standard wire diameter and spring index C = D/d from 4 to 12 the active coils follow from the rate (k = G d^4 / (8 D^3 Na), Na rounded to the nearest quarter turn), Nt = Na + 2, solid
length Ls = Nt d, free length L0 = Ls + (1 + clash) y; shear stress at solid with the direct-shear Bergstrasser factor Kb = (4C + 2)/(4C - 3) (Shigley ch. 10: Ks = 1 + 0.5/C at the working point is the
simpler form used here for the solid check, Kb is reported) against 0.45 Sut with Sut = A / d^m (music wire A = 2211 MPa mm^m, m = 0.145, Shigley table 10-4); absolute stability L0 < 2.63 D / alpha
(Shigley eq. 10-13). The candidate with the least wire volume that passes and fits the OD (and ID) limits wins; a verify record is sealed and a STEP of the coil is written.
Cross-check: A / d^m is inside the ASTM A228 tensile band at 1 mm (2150-2400 MPa) and 2 mm (1950-2200 MPa), read from the standard's public preview.
Limits: static only, no fatigue (no Zimmerli, no peening), no set removal, no natural frequency or surge, no relaxation or temperature; G = 81.7 GPa is Shigley's figure but a materials database lists
72 GPa for A228, so the rate is uncertain by up to 12 % (job key g_gpa overrides); the coil pitch is not modelled in STEP (a plain helix sweep); nothing built or tested."""
import json
import math
import os

from ..core.jobs import BadJob

WIRES = [0.5, 0.6, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0]
A_MPA, M_EXP, G_GPA = 2211.0, 0.145, 81.7
ALPHA = {"flat_flat": 0.5, "pivot_flat": 1.0, "free_flat": 2.0}


def sut(d):
    return A_MPA / d ** M_EXP


def design(F, y, d, C, G_mpa, clash):
    D = C * d
    k_req = F / y
    Na = G_mpa * d ** 4 / (8 * D ** 3 * k_req)
    Na = max(round(Na * 4) / 4.0, 1.0)
    k = G_mpa * d ** 4 / (8 * D ** 3 * Na)
    Nt = Na + 2
    Ls = Nt * d
    L0 = Ls + (1 + clash) * y
    Fs = k * (L0 - Ls)
    Ks = 1 + 0.5 / C
    tau_s = Ks * 8 * Fs * D / (math.pi * d ** 3)
    tau_w = Ks * 8 * F * D / (math.pi * d ** 3)
    return {"d": d, "D": D, "C": C, "Na": Na, "Nt": Nt, "k": k, "Ls": Ls, "L0": L0, "Fs": Fs, "tau_solid": tau_s, "tau_work": tau_w,
            "Kb": (4 * C + 2) / (4 * C - 3), "volume": math.pi / 4 * d * d * math.pi * D * Nt}


def spring(job, out, log, **opts):
    from . import verify as VF
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("force_n", "deflection_mm", "max_od_mm"):
        if k not in req:
            raise BadJob(f"spring: requirements need {k!r}")
    os.makedirs(out, exist_ok=True)
    F, y, od = float(req["force_n"]), float(req["deflection_mm"]), float(req["max_od_mm"])
    min_id = float(req.get("min_id_mm", 0))
    clash = float(req.get("clash", 0.15))
    nf = float(req.get("solid_factor", 1.2))
    G = float(req.get("g_gpa", G_GPA)) * 1000.0
    alpha = ALPHA[req.get("end_support", "flat_flat")]
    best = None
    tried = 0
    for d in WIRES:
        for C in [4 + 0.5 * i for i in range(17)]:
            c = design(F, y, d, C, G, clash)
            if c["D"] + d > od or c["D"] - d < min_id:
                continue
            tried += 1
            if 0.45 * sut(d) / c["tau_solid"] < nf:
                continue
            if c["L0"] >= 2.63 * c["D"] / alpha:
                continue
            if best is None or c["volume"] < best["volume"]:
                best = c
    if best is None:
        raise BadJob(f"spring: no music-wire spring (d {WIRES[0]:g} to {WIRES[-1]:g} mm, C 4 to 12) meets {F:g} N at {y:g} mm inside OD {od:g} mm with solid factor {nf:g} and absolute stability ({tried} sized, none passed)")
    b = best
    man = {"name": req.get("name", "spring"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {"formulas": [
               {"name": "shear stress at solid height against torsional yield over the factor", "expr": f"{0.45 * sut(b['d'])} / {b['tau_solid']}", "limit": nf, "op": ">=", "unit": "x",
                "source": f"d {b['d']:g}, D {b['D']:g}, C {b['C']:g}; Sut {sut(b['d']):.0f} MPa = {A_MPA:g}/d^{M_EXP} (Shigley table 10-4 as quoted, checked against ASTM A228 bands), Ssy = 0.45 Sut, Ks = 1 + 0.5/C, force at solid {b['Fs']:.1f} N"},
               {"name": "absolute stability: critical free length over the free length", "expr": f"{2.63 * b['D'] / alpha} / {b['L0']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"L0 < 2.63 D / alpha, alpha {alpha:g} ({req.get('end_support', 'flat_flat')}), Shigley eq. 10-13"},
               {"name": "outside diameter within the limit", "expr": f"{od} / {b['D'] + b['d']}", "limit": 1.0, "op": ">=", "unit": "x", "source": f"OD {b['D'] + b['d']:.2f} mm"},
               {"name": "rate delivers the working force", "expr": f"{b['k'] * y} / {F}", "limit": 0.97, "op": ">=", "unit": "x",
                "source": f"k = G d^4 / (8 D^3 Na) = {b['k']:.3f} N/mm with Na {b['Na']:g} rounded to a quarter turn, G {G / 1000:g} GPa; the rounding costs at most a few percent"}]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    files = {}
    try:
        from build123d import Helix, Circle, Plane, sweep, export_step, Pos
        pitch = (b["L0"] - 2 * b["d"]) / b["Na"]
        path = Helix(pitch, b["Na"] * pitch, b["D"] / 2)
        solid = sweep(Plane(origin=path @ 0, z_dir=path % 0) * Circle(b["d"] / 2), path)
        export_step(solid, os.path.join(out, "spring.step"))
        files = {"spring_step": os.path.join(out, "spring.step")}
    except Exception as e:
        log("step_failed", error=str(e)[:120])
    summary = {"requirements": req, "wire_mm": b["d"], "mean_diameter_mm": b["D"], "index": b["C"], "active_coils": b["Na"], "total_coils": b["Nt"], "rate_n_per_mm": b["k"],
               "free_length_mm": b["L0"], "solid_length_mm": b["Ls"], "force_at_solid_n": b["Fs"], "shear_work_mpa": b["tau_work"], "shear_solid_mpa": b["tau_solid"],
               "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"]}
    json.dump(summary, open(os.path.join(out, "spring.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "spring.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"wire_mm": b["d"], "rate": b["k"], "verified": summary["verified"]}}
