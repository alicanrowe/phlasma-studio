"""Requirements in, a verified helical compression spring out (music wire, squared and ground ends).
Requirements (JSON): force_n at deflection_mm (the working point), max_od_mm, optional min_id_mm (a rod it must clear), end_support ("flat_flat" alpha 0.5, "pivot_flat" alpha 1,
"free_flat" alpha 2; default "flat_flat"), clash (fraction of the working deflection kept before solid, default 0.15, Shigley's xi), solid_factor (default 1.2: the solid-height shear stress must
leave this factor against the torsional yield; chosen), name.
Steps: for each standard wire diameter and outside diameter with a spring index C = D/d from 4 to 12 the active coils follow from the rate (k = G d^4 / (8 D^3 Na), Na rounded to the nearest quarter turn and D then set, to 0.01 mm, so that k is the one asked for), Nt = Na + 2, solid
length Ls = Nt d, free length L0 = Ls + (1 + clash) y; shear stress at solid with the direct-shear Bergstrasser factor Kb = (4C + 2)/(4C - 3) (Shigley ch. 10: Ks = 1 + 0.5/C at the working point is the
simpler form used here for the solid check, Kb is reported) against 0.45 Sut with Sut = A / d^m (music wire A = 2211 MPa mm^m, m = 0.145, Shigley table 10-4, read where the 11th edition's solutions manual uses it, secs.oakland.edu/~latcha/ME4300/SM_PDF/CH10.pdf page 2, 2 Jan 2027); absolute stability L0 < 2.63 D / alpha
(Shigley eq. 10-13). The spring is made to fill its hole: outside diameters are tried from the hole less its play downwards, and at the first that any wire passes the one with the least wire
wins. Play is 5 % of the hole, at least 0.3 mm (chosen here; Lee Spring's LCM130F 02 is sold as 10.8 mm for an 11.3 mm hole, 4.4 %). Shut, the coil is wider: with its ends free to turn and the
wire's length unchanged, (pi D')^2 + d^2 = (pi D)^2 + p^2, and it is that width the hole must take. Springs of 3 to 15 active coils (Shigley eq. 10-19) with 1.1 times what each strength row needs (chosen here) are
preferred; what passes stays as it was. A verify record is sealed and a STEP of the coil is written.
Cross-check: A / d^m is inside the ASTM A228 tensile band at 1 mm (2150-2400 MPa) and 2 mm (1950-2200 MPa), read from the standard's public preview.
Shear modulus: two sources disagree for A228 (72 GPa a materials database, 81.7 GPa Shigley). The middle, 76.85, was held against a third on 2 Jan 2027: Autodesk's compression spring materials give 11.2e6 psi (77.2 GPa) for music wire QQ-W-470
(help.autodesk.com/cloudhelp/2026/ENU/Inventor-Help/files/GUID-2504979C-11F3-4886-A9C1-C6E28F2E438D.htm); spring makers' tables often say 11.5e6 psi (79.3 GPa), seen in a search summary only. All lie inside the band. The coils are sized at the middle value and the working force is checked at BOTH ends: it must stay within `rate_tolerance` (default 0.10) of the
request, else the job fails loudly and asks for a measured modulus (job key g_gpa collapses the band; outside 72 to 81.7 it is refused unless g_gpa_source says where it comes from, and is then listed under not_checked). The stress at solid uses the high end. Optional surge: `forcing_hz` with `surge_factor` (default 15, chosen) requires the first natural frequency of the coil, f = 1/2 sqrt(k / m_active) with both ends held, to be that many times the forcing frequency. Optional fatigue: with `cycles` >= 1e3 and optional `min_force_n` (default 0) the force swing is checked by the Gerber
criterion on Zimmerli's unpeened endurance components (Ssa 241, Ssm 379 MPa, Ssu = 0.67 Sut, Sse = Ssa / (1 - (Ssm/Ssu)^2)), Bergstrasser Kb on both parts (conservative), factor 1.5 chosen; fewer cycles are not credited, no peening.
Limits: no set removal, no surge, no relaxation or temperature; the coil pitch is not modelled in STEP (a plain helix sweep); nothing built or tested."""
import json
import math
import os

from ..core.jobs import BadJob
from . import generator_contract as GC

WIRES = [0.5, 0.6, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0]
A_MPA, M_EXP = 2211.0, 0.145
G_BAND = (72.0, 81.7)      # GPa: a materials database (72) and Shigley (81.7) disagree for A228; both are carried, the design uses the middle
SSA, SSM = 241.0, 379.0    # MPa Zimmerli unpeened infinite-life (10^7 cycles) torsional endurance components (amesweb.info fatigue calculator and the Oakland ME 486 equation sheet; Shigley attribution not confirmed)
ALPHA = {"flat_flat": 0.5, "pivot_flat": 1.0, "free_flat": 2.0}


def sut(d):
    return A_MPA / d ** M_EXP


def design(F, y, d, C, G_mpa, clash, aim=False):
    """a spring of this wire and index. `aim`: its width is then set so that it pushes F at y, which whole quarter turns alone would miss by up to a few percent"""
    D = C * d
    k_req = F / y
    Na = G_mpa * d ** 4 / (8 * D ** 3 * k_req)
    Na = max(round(Na * 4) / 4.0, 1.0)
    if aim and Na > 1.0:
        D = round((G_mpa * d ** 4 / (8 * k_req * Na)) ** (1 / 3), 2)
        C = D / d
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


PLAY, ROOM, COILS = 0.05, 1.1, (3.0, 15.0)          # the first two are chosen here, see above


def hole_play(od):
    """how much slimmer than its hole a spring is aimed at"""
    return max(PLAY * od, 0.3)


def shut_od(c, clash_y):
    """outside diameter with the coils touching: one turn of wire keeps its length while its pitch drops from p to d; `clash_y` is the travel from free to solid"""
    p = c["d"] + clash_y / c["Na"]
    return math.sqrt(c["D"] ** 2 + (p * p - c["d"] ** 2) / math.pi ** 2) + c["d"]


def fatigue_n(c, F, fmin, hi=1.0):
    """Gerber factor on Zimmerli's unpeened endurance components for the swing fmin to F at the working point (Kb on both parts, conservative; `hi` scales the force for the stiff end of the modulus band)."""
    from .lifecycle import safety_factor
    d, D = c["d"], c["D"]
    ssu = 0.67 * sut(d)
    fa, fm = (F - fmin) / 2.0, (F + fmin) / 2.0
    k = c["Kb"] * 8 * D / (math.pi * d ** 3)
    sse = SSA / (1 - (SSM / ssu) ** 2)
    return safety_factor("gerber", k * fa * hi, k * fm * hi, sse, ssu)


FATIGUE_FROM = 1e3         # cycles: from here the S-N line of lifecycle.py starts (Shigley sec. 6-8). The only endurance data here is for infinite life, so any cycled spring must meet it; it was skipped below 1e7
RHO_STEEL = 7850.0       # kg/m^3


def surge_hz(c, lo=1.0):
    """fundamental natural frequency of the coil with both ends held, f = (1/2) sqrt(k / m_active), m_active = rho (pi d^2 / 4)(pi D Na) (Shigley ch. 10, surge); `lo` scales the rate to the soft end of the modulus band"""
    m_kg = RHO_STEEL * (math.pi * c["d"] ** 2 / 4) * (math.pi * c["D"] * c["Na"]) * 1e-9
    return 0.5 * math.sqrt(lo * c["k"] * 1000.0 / m_kg)


def spring(job, out, log, **opts):
    from . import verify as VF
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("force_n", "deflection_mm", "max_od_mm"):
        if k not in req:
            raise BadJob(f"spring: requirements need {k!r}")
    GC.check_requirements("spring", req, positive=("force_n", "deflection_mm", "max_od_mm", "g_gpa", "surge_factor"), zero_ok=("min_id_mm", "clash", "cycles", "forcing_hz", "min_force_n"), factors=("solid_factor",), fractions=("rate_tolerance",), known=("end_support",))
    if req.get("end_support", "flat_flat") not in ALPHA:
        raise BadJob(f"spring: end_support must be one of {sorted(ALPHA)}")
    if float(req.get("min_force_n", 0)) > float(req["force_n"]):
        raise BadJob("spring: min_force_n is above force_n")
    os.makedirs(out, exist_ok=True)
    F, y, od = float(req["force_n"]), float(req["deflection_mm"]), float(req["max_od_mm"])
    min_id = float(req.get("min_id_mm", 0))
    clash = float(req.get("clash", 0.15))
    nf = float(req.get("solid_factor", 1.2))
    own_g = None
    if "g_gpa" in req:
        g_lo = g_hi = float(req["g_gpa"])
        if not G_BAND[0] <= g_lo <= G_BAND[1]:
            if not str(req.get("g_gpa_source") or "").strip():
                raise BadJob(f"spring: g_gpa = {g_lo:g} is outside {G_BAND[0]:g} to {G_BAND[1]:g} GPa, the published shear moduli of music wire (Young's modulus, about 200, is not meant here). If it was measured, say how in g_gpa_source")
            own_g = f"g_gpa {g_lo:g} is outside the published {G_BAND[0]:g} to {G_BAND[1]:g} GPa for music wire and is taken from the job's word: {req['g_gpa_source']}"
    else:
        g_lo, g_hi = G_BAND
    G = 0.5 * (g_lo + g_hi) * 1000.0
    tol = float(req.get("rate_tolerance", 0.10))
    cycles = float(req.get("cycles", 0))
    forcing = float(req.get("forcing_hz", 0.0))
    surge_n = float(req.get("surge_factor", 15.0))
    fmin = float(req.get("min_force_n", 0.0))
    fat_n = 1.5
    alpha = ALPHA[req.get("end_support", "flat_flat")]
    hi, lo = g_hi / (G / 1000.0), g_lo / (G / 1000.0)

    def passes(c, room):
        return (c["D"] - c["d"] >= min_id and shut_od(c, c["L0"] - c["Ls"]) <= od and 1 - tol <= lo * c["k"] * y / F and hi * c["k"] * y / F <= 1 + tol and 0.45 * sut(c["d"]) / (hi * c["tau_solid"]) >= nf * room
                and 2.63 * c["D"] / alpha > c["L0"] * room and not (forcing > 0 and surge_hz(c, lo) < surge_n * forcing * room) and not (cycles >= FATIGUE_FROM and fatigue_n(c, F, fmin, hi) < fat_n * room))
    aim = math.floor((od - hole_play(od)) * 10 + 1e-9) / 10
    sizes = [[design(F, y, d, (D - d) / d, G, clash, aim=True) for d in WIRES if 4 <= (D - d) / d <= 12] for D in (round(aim - 0.1 * i, 1) for i in range(int(aim * 10)))]
    tried = sum(map(len, sizes))
    best = None
    for room, (few, many) in ((ROOM, COILS), (1.0, COILS), (1.0, (1.0, math.inf))):
        best = next((min(ok, key=lambda c: c["volume"]) for row in sizes for ok in [[c for c in row if few <= c["Na"] <= many and passes(c, room)]] if ok), None)
        if best:
            break
    if best is None:
        raise BadJob(f"spring: no music-wire spring (d {WIRES[0]:g} to {WIRES[-1]:g} mm, C 4 to 12) meets {F:g} N at {y:g} mm inside OD {od:g} mm with solid factor {nf:g} and absolute stability ({tried} sized, none passed)")
    b = best
    shut = shut_od(b, b["L0"] - b["Ls"])
    log("picked", sizes_tried=tried, wire_mm=b["d"], outside_mm=b["D"] + b["d"], coils=b["Nt"])
    man = {"name": req.get("name", "spring"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {"formulas": [
               {"name": "shear stress at solid height against torsional yield over the factor", "expr": f"{0.45 * sut(b['d'])} / {b['tau_solid'] * g_hi / (G / 1000.0)}", "limit": nf, "op": ">=", "unit": "x",
                "source": f"d {b['d']:g}, D {b['D']:g}, C {b['C']:g}; Sut {sut(b['d']):.0f} MPa = {A_MPA:g}/d^{M_EXP} (Shigley solutions manual ch. 10, table 10-4, checked against ASTM A228 bands), Ssy = 0.45 Sut, Ks = 1 + 0.5/C, force at solid {b['Fs']:.1f} N at the middle modulus, stress scaled to the stiff end {g_hi:g} GPa"},
               {"name": "absolute stability: critical free length over the free length", "expr": f"{2.63 * b['D'] / alpha} / {b['L0']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"L0 < 2.63 D / alpha, alpha {alpha:g} ({req.get('end_support', 'flat_flat')}), Shigley eq. 10-13"},
               {"name": "outside diameter within the limit", "expr": f"{od} / {shut}", "limit": 1.0, "op": ">=", "unit": "x", "source": f"OD {b['D'] + b['d']:.2f} mm, {shut:.2f} mm with the coils shut: pi^2 (D'^2 - D^2) = p^2 - d^2, the wire's length unchanged and the ends free to turn"},
               {"name": "working force at the soft end of the modulus band over the request", "expr": f"{g_lo / (G / 1000.0) * b['k'] * y} / {F}", "limit": 1 - tol, "op": ">=", "unit": "x",
                "source": f"k = G d^4 / (8 D^3 Na) = {b['k']:.3f} N/mm at G {G / 1000:g} GPa (middle), Na {b['Na']:g} rounded to a quarter turn; G band {g_lo:g} to {g_hi:g} GPa (two sources disagree for A228); tolerance {tol:g}"},
               {"name": "working force at the stiff end of the modulus band over the request", "expr": f"{g_hi / (G / 1000.0) * b['k'] * y} / {F}", "limit": 1 + tol, "op": "<=", "unit": "x",
                "source": "same rate at the stiff end of the band"}]}}

    if forcing > 0:
        man["stages"]["formulas"].append({"name": "natural frequency over the forcing frequency (surge)", "expr": f"{surge_hz(b, g_lo / (G / 1000.0))} / {forcing}", "limit": surge_n, "op": ">=", "unit": "x",
            "source": f"f = (1/2) sqrt(k / m_active), both ends held, steel {RHO_STEEL:g} kg/m^3, rate at the soft end of the modulus band; forcing {forcing:g} Hz; ratio {surge_n:g} chosen (Shigley advises 15 to 20, Wahl's older rule is 13)"})
    if cycles >= FATIGUE_FROM:
        n_f = fatigue_n(b, F, fmin, g_hi / (G / 1000.0))
        man["stages"]["formulas"].append({"name": "Gerber fatigue factor at 1e7 cycles (Zimmerli, unpeened)", "expr": f"{n_f}", "limit": fat_n, "op": ">=", "unit": "x",
            "source": f"force swing {fmin:g} to {F:g} N, Kb {b['Kb']:.3f} on both parts, Ssa {SSA:g}, Ssm {SSM:g} MPa (amesweb.info and Oakland ME 486 sheets; Shigley table attribution not confirmed), Ssu = 0.67 Sut, factor {fat_n:g} chosen; no peening; infinite life, also asked of a shorter life ({cycles:g} cycles) because no finite-life data is used"})
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    files = {}
    try:
        solid = None
        from build123d import Helix, Circle, Plane, sweep, Pos
        pitch = (b["L0"] - 2 * b["d"]) / b["Na"]
        path = Helix(pitch, b["Na"] * pitch, b["D"] / 2)
        solid = sweep(Plane(origin=path @ 0, z_dir=path % 0) * Circle(b["d"] / 2), path)
        from . import deliver as DL
        DL.step(solid, os.path.join(out, "spring.step"), "Spring")
        files = {"spring_step": os.path.join(out, "spring.step")}
    except Exception as e:
        log("step_failed", error=str(e)[:120])
    summary = {"requirements": req, "fatigue_checked": cycles >= FATIGUE_FROM, "wire_mm": b["d"], "mean_diameter_mm": b["D"], "index": b["C"], "active_coils": b["Na"], "total_coils": b["Nt"], "outside_shut_mm": shut, "hole_play_mm": od - b["D"] - b["d"], "rate_n_per_mm": b["k"],
               "free_length_mm": b["L0"], "natural_frequency_hz_soft_end": surge_hz(b, g_lo / (G / 1000.0)), "rate_band_n_per_mm": [g_lo / (G / 1000.0) * b["k"], g_hi / (G / 1000.0) * b["k"]], "solid_length_mm": b["Ls"], "force_at_solid_n": b["Fs"], "shear_work_mpa": b["tau_work"], "shear_solid_mpa": b["tau_solid"],
               "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"]}
    json.dump(summary, open(os.path.join(out, "spring.json"), "w"), indent=1, default=float)
    try:
        from .part_sheets import spring_sheet
        from .sheet import _plain as mm
        spring_sheet(summary, out, solid)
        files["spring_drawing"] = os.path.join(out, "spring.svg")
    except Exception as e:  # noqa: BLE001 - a sheet that fails is reported, the spring stands
        log("drawing_failed", part="spring", error=str(e)[:200])
        from .sheet import _plain as mm
    from . import deliver as DL
    hole = f"Goes in a {mm(od, 2)} mm hole" + (f" and over a {mm(min_id, 2)} mm rod" if min_id else "") + ". "
    files.update(DL.lists(out, [DL.item("Compression spring, music wire", 1, f"wire {mm(b['d'], 2)} mm, outside {mm(b['D'] + b['d'], 2)} mm, {mm(b['L0'], 2)} mm long, {b['Nt']:g} coils in all ({b['Na']:g} that move), ends closed and ground", f"Stiffness {b['k']:.3g} N/mm. {hole}Send a spring maker the drawing, or look for these sizes in a catalogue.")],
                          ["Look for a stock spring with these sizes, or send the drawing to a spring maker.", f"Before you fit it, press it to {mm(b['L0'] - y, 2)} mm on a scale: it should push {mm(F, 1)} N, give or take {100 * tol:g} %.", "Put a flat, square face under each end, as the check counts on." if req.get("end_support", "flat_flat") == "flat_flat" else "Hold its ends the way you asked for: the check that it doesn't bow sideways counts on it."]))
    return {**({"not_checked": [{"check": "shear_modulus", "why": own_g}]} if own_g else {}), "outputs": {"summary": os.path.join(out, "spring.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"wire_mm": b["d"], "rate": b["k"], "verified": summary["verified"]}}
