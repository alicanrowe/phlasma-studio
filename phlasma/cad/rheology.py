"""phlasma cad pour_flow: fresh-concrete rheology from slump-cone site tests, thin-section filling, thixotropic form pressure. Simulation only, nothing poured.
A CHECK of a mix against a mold, not a generator. Every formula below names where it comes from; anything not from a source is marked MY CHOICE.

Rheology (Bingham: tau = tau0 + mu gamma_dot):
  yield stress from slump-flow spread   tau0 = 225 rho g V^2 / (128 pi^2 R^5), R the final spread RADIUS, V the cone volume. Roussel & Coussot 2005
                 (J. Rheol. 49(3) 705, doi 10.1122/1.1879041), formula as printed in Tan, Bernal & Provis 2017 (Mater. Struct. 50:235, open
                 access, read 17 Dec 2026). Valid in the spreading regime only: final layer much thinner than R, layer at least 5x the largest
                 particle, surface tension and inertia negligible (conditions as listed by Tan et al.). The same result falls out of the
                 stopped shallow-layer balance h dh/dr = -tau0/(rho g) integrated over the pat (shown in tests).
  yield stress from cone slump          slumping regime: the Pashias et al. 1996 force balance (J. Rheol. 40(6) 1179; read 17 Dec 2026, MIT copy),
                 written here for ANY axisymmetric mould: a layer yields where the weight above it over its area exceeds c tau0; yielded layers
                 spread until it equals c tau0. Closed form: final height = z0 + (c tau0/(rho g)) ln(V/V(z0)). For a cylinder it is exactly Pashias
                 Eq. 11 (tested). c = 2 (Tresca, Pashias) or sqrt(3) (von Mises, as used by Roussel & Coussot and White & Lees 2025). Pashias report
                 ~10 % agreement with vane data for tau0/(rho g H) < 0.15 and deviation above. Not for SCC (use the spread).
                 Also: tau0 = rho g h0 / sqrt(3) from the measured unyielded top height h0 (White & Lees 2025, Constr. Build. Mater.,
                 doi 10.1016/j.conbuildmat.2024.139839, Eq. 1; ~15 % against a vane rheometer).
  plastic viscosity   from the time to final spread T_f: mu/tau0 = 0.00641 T_f - 0.00194 (Tregger et al. 2008 as quoted by White & Lees 2025 Eq. 3;
                 fitted on mini-slump flow, so treat as indicative). From T500 or V-funnel time: NO trustworthy universal correlation was found
                 (both times depend on tau0 and mu together; Cai et al. 2025 data give mu/T500 of 11.5 to 13.3 Pa s/s for one mix family only).
                 The code fits mu = k t only from calibration pairs the user supplies for the same mix family, and otherwise says so.
Filling (Bingham statics, derived here; the same plug-friction balance as the LCPC-box / channel stop formula quoted by Yan et al. 2017):
  a plug of length L in a gap of cross-section A and wetted perimeter P stops when the driving head pressure rho g dH < tau0 L P / A.
  Plane slot of width w: P/A = 2/w. So a gap fills when rho g dH >= 2 tau0 L / w; thinnest gap that fills: w_min = 2 tau0 L / (rho g dH); the free
  surface along a gap stands tilted by dh = 2 tau0 L / (rho g w) (the mix does not self-level). k = tau0/(rho g) is the yield length.
Form pressure (thixotropic, Ovarlez & Roussel 2006, Mater. Struct. 39:269; as restated in the open review Gamil et al. 2021, Materials 14:4767, Eq. 16):
  sigma(z) = K z (rho g - z A_thix / (e R)) for a wall of thickness e cast at rise rate R, A_thix the structuration rate (Roussel 2006). The same
  formula follows from vertical equilibrium of the layer with wall shear = A_thix x (age of the layer) (tested). Reported as a MARGIN only: the
  design pressure stays the full head rho g H (ACI 347R-14 / DIN 18218:2010 practice for SCC, as described in the Gamil review).
Simulation: an axisymmetric thin-film Bingham spread (lubrication flux q = rho g S Y^2 (3h - Y) / (6 mu), Y = h - tau0/(rho g S), the exact Bingham
  plug law, so no Papanastasiou regularisation is needed in this reduced model) run to stoppage and compared with the closed-form spread.
job: {"name", "density_kg_m3", "slump_flow_mm" | "tau0_pa", "t_final_s"?, "t500_s"?, "calibration_t500": [[t, mu], ..]?, "rest_spread": {"minutes", "slump_flow_mm"}?,
      "athix_pa_s"?, "max_particle_mm"?, "band"? (sourced ranges + plan search, see band_sweep), "fill_height_mm", "rise_rate_m_h" | ("cavity_volume_l", "pour_rate_l_min"), "wall_thickness_mm",
      "gaps": [{"name", "width_mm", "breadth_mm"?, "path_mm", "head_mm"}], "level_tolerance_mm" (3, MY CHOICE), "simulate": bool}"""
import json
import math
import os

from ..core.jobs import BadJob

G = 9.80665
ABRAMS = (0.300, 0.050, 0.100)   # height, top radius, base radius (m): ASTM C143 / EN 12350-2 cone, 300 x 100 x 200 mm (3:2:1, Tan et al. 2017)


def frustum_volume(h, r_top, r_bot):
    return math.pi * h / 3.0 * (r_top ** 2 + r_top * r_bot + r_bot ** 2)


ABRAMS_V = frustum_volume(*ABRAMS)


# ---------------------------------------------------------------- yield stress from spread (spreading regime)
def tau0_from_spread(spread_mm, rho, volume_m3=ABRAMS_V):
    """Roussel & Coussot 2005 spreading regime: tau0 = 225 rho g V^2 / (128 pi^2 R^5), spread_mm is the DIAMETER."""
    R = spread_mm / 2000.0
    return 225.0 * rho * G * volume_m3 ** 2 / (128.0 * math.pi ** 2 * R ** 5)


def spread_from_tau0(tau0, rho, volume_m3=ABRAMS_V):
    R = (225.0 * rho * G * volume_m3 ** 2 / (128.0 * math.pi ** 2 * tau0)) ** 0.2
    return 2000.0 * R


def spread_validity(spread_mm, volume_m3=ABRAMS_V, max_particle_mm=None, cone_height_m=ABRAMS[0]):
    R = spread_mm / 2000.0
    mean_t = volume_m3 / (math.pi * R ** 2) * 1000.0      # mm
    notes = []
    ok = True
    if mean_t * 1e-3 > 0.2 * R:     # MY CHOICE threshold for "much thinner than R"
        ok = False
        notes.append(f"pat {mean_t:.0f} mm thick is not thin against R {R * 1000:.0f} mm: spreading regime not reached, use the slump formulas")
    if max_particle_mm and mean_t < 5.0 * max_particle_mm:
        ok = False
        notes.append(f"pat {mean_t:.1f} mm thick is under 5x the largest particle ({max_particle_mm:g} mm) (Tan et al. 2017 condition)")
    if abs(cone_height_m - ABRAMS[0]) < 1e-9 and spread_mm < 550:
        notes.append("spread under 550 mm: the closed form was found applicable to SCC above about 550 mm (Cepuritis, ACI abstract); treat as indicative")
    return {"valid": ok, "mean_thickness_mm": mean_t, "notes": notes}


# ---------------------------------------------------------------- slump regime, any axisymmetric mould (Pashias force balance)
def _mould_volume_above(z, H, r_top, r_bot):
    r = r_top + (r_bot - r_top) * z / H
    return frustum_volume(z, r_top, r), r


def slump_from_tau0(tau0, rho, H=ABRAMS[0], r_top=ABRAMS[1], r_bot=ABRAMS[2], c=math.sqrt(3.0)):
    """Final slump (m) of a mould of height H, top radius r_top, base radius r_bot. c = 2 (Tresca, Pashias) or sqrt(3) (von Mises)."""
    lim = c * tau0 / (rho * G)                   # stress / (rho g) at which a layer yields
    sig = lambda z: _mould_volume_above(z, H, r_top, r_bot)[0] / (math.pi * _mould_volume_above(z, H, r_top, r_bot)[1] ** 2)
    if sig(H) <= lim:
        return 0.0
    lo, hi = 0.0, H
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if sig(mid) < lim:
            lo = mid
        else:
            hi = mid
    z0 = 0.5 * (lo + hi)
    V = frustum_volume(H, r_top, r_bot)
    V0 = _mould_volume_above(z0, H, r_top, r_bot)[0]
    h_final = z0 + lim * math.log(V / V0) if V0 > 0 else 0.0
    return max(0.0, H - h_final)


def tau0_from_slump(slump_mm, rho, H=ABRAMS[0], r_top=ABRAMS[1], r_bot=ABRAMS[2], c=math.sqrt(3.0)):
    s = slump_mm / 1000.0
    if not 0.0 < s < H:
        raise ValueError("slump must lie between 0 and the mould height")
    lo, hi = 1e-6, rho * G * H                    # slump falls as tau0 rises
    for _ in range(200):
        mid = math.sqrt(lo * hi)
        if slump_from_tau0(mid, rho, H, r_top, r_bot, c) > s:
            lo = mid
        else:
            hi = mid
    return math.sqrt(lo * hi)


def pashias_cylinder_slump(tau_dimless):
    """Pashias et al. 1996 Eq. 11: s' = 1 - 2 tau' (1 - ln(2 tau')), tau' = tau0/(rho g H)."""
    t = 2.0 * tau_dimless
    return 1.0 - t * (1.0 - math.log(t)) if t < 1.0 else 0.0


def tau0_from_unyielded_height(h0_mm, rho):
    """White & Lees 2025 Eq. 1: tau0 = rho g h0 / sqrt(3), h0 the height of the unyielded top of the slumped deposit."""
    return rho * G * h0_mm / 1000.0 / math.sqrt(3.0)


# ---------------------------------------------------------------- viscosity
def mu_from_final_spread_time(tau0, t_final_s):
    """Tregger et al. 2008 as quoted by White & Lees 2025 Eq. 3: mu/tau0 = 0.00641 T_f - 0.00194. Indicative (fitted on mini-slump flow)."""
    return tau0 * (0.00641 * t_final_s - 0.00194)


def mu_from_time_calibrated(t_s, pairs):
    """mu = k t, k least squares through the origin from the user's own (time, mu) pairs for the SAME mix family. None without pairs."""
    pts = [(float(a), float(b)) for a, b in (pairs or []) if float(a) > 0]
    if len(pts) < 2:
        return None, None
    k = sum(a * b for a, b in pts) / sum(a * a for a, _ in pts)
    return k * t_s, k


# ---------------------------------------------------------------- filling of gaps (Bingham plug statics)
def gap_fill(tau0, rho, width_mm, path_mm, head_mm, breadth_mm=None):
    """Does a Bingham mix push a plug path_mm along a gap of width_mm (x breadth_mm, plane slot if None) under head_mm of head?"""
    w, L, dH = width_mm / 1000.0, path_mm / 1000.0, head_mm / 1000.0
    p_over_a = 2.0 / w if not breadth_mm else 2.0 * (w + breadth_mm / 1000.0) / (w * breadth_mm / 1000.0)
    resist = tau0 * L * p_over_a                  # Pa needed to move the plug
    drive = rho * G * max(dH, 0.0)
    k = tau0 / (rho * G)
    w_min = (2.0 * tau0 * L / drive * 1000.0) if drive > 0 else float("inf")    # plane-slot minimum width (mm)
    return {"fills": drive >= resist, "margin": (drive / resist) if resist > 0 else float("inf"), "drive_pa": drive, "resist_pa": resist,
            "min_width_mm": w_min, "level_drop_mm": resist / (rho * G) * 1000.0, "yield_length_mm": k * 1000.0}


# ---------------------------------------------------------------- thixotropic form pressure
def form_pressure_thix(z, rho, athix, e, R, K=1.0):
    """Ovarlez & Roussel 2006 rectangular section: sigma = K z (rho g - z A_thix/(e R)), clipped to [0, rho g z]. SI units, Pa."""
    s = K * z * (rho * G - z * athix / (e * R))
    return min(max(s, 0.0), rho * G * z)


def form_pressure_profile(H, rho, athix, e, R, K=1.0, n=200):
    zs = [H * i / n for i in range(n + 1)]
    ps = [form_pressure_thix(z, rho, athix, e, R, K) for z in zs]
    i = max(range(len(ps)), key=lambda j: ps[j])
    return {"max_pa": ps[i], "depth_of_max_m": zs[i], "full_head_pa": rho * G * H, "ratio_to_full": ps[i] / (rho * G * H) if H > 0 else 1.0}


def athix_from_rest_spread(tau0_initial, tau0_rest, rest_s):
    """A_thix ~ (tau0 after rest - tau0 at once) / rest time (linear build-up, Roussel 2006; form of Eq. 8 in Wilkes et al. 2021)."""
    return max(0.0, (tau0_rest - tau0_initial) / rest_s)


# ---------------------------------------------------------------- thin-film axisymmetric Bingham spread
def simulate_spread(tau0, rho, volume_m3=ABRAMS_V, r0=ABRAMS[2], mu=1.0, n=113, r_max=None, max_steps=400000):
    """Explicit finite-volume thin-film Bingham spread of a cylinder of volume V and radius r0 to stoppage. Returns final spread diameter (mm).
    mu only sets the time scale (the stopped shape does not depend on it)."""
    import numpy as np
    R_cf = spread_from_tau0(tau0, rho, volume_m3) / 2000.0
    r_max = r_max or 1.5 * R_cf     # MY CHOICE: domain 1.5x the expected radius, grid not aligned with it
    dr = r_max / n
    rc = (np.arange(n) + 0.5) * dr
    rf = np.arange(1, n) * dr                      # interior faces
    h = np.where(rc < r0, volume_m3 / (math.pi * r0 ** 2), 0.0)
    h *= volume_m3 / float(np.sum(2 * math.pi * rc * dr * h))   # exact discrete volume
    k = tau0 / (rho * G)
    a = rho * G / mu
    t = 0.0
    steps = 0
    h_chk = h.copy()
    converged = False
    for steps in range(1, max_steps + 1):
        if steps % 2000 == 0:
            if float(np.abs(h - h_chk).max()) < 1e-5 * float(h.max()):   # MY CHOICE: under 0.001 % of the peak height per 2000 steps
                converged = True
                break
            h_chk = h.copy()
        S = (h[:-1] - h[1:]) / dr                  # outward slope
        hf = 0.5 * (h[:-1] + h[1:])
        aS = np.abs(S)
        Y = np.where(aS > 0, hf - k / np.maximum(aS, 1e-300), 0.0)
        Y = np.clip(Y, 0.0, None)
        q = a * S * Y ** 2 * (3 * hf - Y) / 6.0
        D = a * (hf ** 2 * Y - hf * Y ** 2 + Y ** 3 / 3.0)
        Dm = float(D.max())
        if Dm <= 0.0:
            converged = True
            break
        dt = 0.2 * dr * dr / Dm
        Q = 2 * math.pi * rf * q
        div = np.zeros(n)
        div[:-1] -= Q
        div[1:] += Q
        h = np.maximum(h + dt * div / (2 * math.pi * rc * dr), 0.0)
        t += dt
    wet = np.nonzero(h > 1e-9)[0]
    i = int(wet[-1]) if len(wet) else 0
    vol = float(np.sum(2 * math.pi * rc * dr * h))
    return {"spread_mm": 2000.0 * (i + 1) * dr, "closed_form_mm": 2000.0 * R_cf, "steps": steps, "stopped": converged, "dr_mm": dr * 1000.0,
            "volume_error": abs(vol - volume_m3) / volume_m3, "time_s_at_mu": t}


# ---------------------------------------------------------------- sourced band sweep and robust pour plan (added 21 Dec 2026)
# Static rim criterion for a ring wall fed from n evenly spaced pour points: the farthest point is L = ring/(2n) from a pour point, and the
# free surface may stand tilted by 2 k L / w (k = tau0/(rho g)). The far side reaches the rim when the head above the rim is at least that tilt:
#   margin = head w n / (ring k)  (>= 1 fills).  With tau0 from the spread, k = 225 V^2/(128 pi^2 R^5) does NOT depend on density, so the
# fill margin is the same at every density (derived here). Density still sets the form pressure.
# The plan search checks the rim only: the base sees the full fill head (>= any head above the rim), so it fills whenever the rim does.
def yield_length_from_spread_mm(spread_mm, volume_m3=ABRAMS_V):
    """k = tau0/(rho g) in mm from a slump-flow spread (density cancels)."""
    return tau0_from_spread(spread_mm, 1.0, volume_m3) / G * 1000.0


def ring_margin(spread_mm, width_mm, ring_mm, pour_points, head_mm):
    k = yield_length_from_spread_mm(spread_mm)
    return head_mm * width_mm * pour_points / (ring_mm * k)


def head_needed_mm(spread_mm, width_mm, ring_mm, pour_points):
    return ring_mm * yield_length_from_spread_mm(spread_mm) / (width_mm * pour_points)


def slump_loss_mm(elapsed_min, table):
    """Slump-flow loss (best, typical, worst) in mm after elapsed_min, linear between the tabulated times {"min": [best, typ, worst]}.
    Returns None past the last tabulated time (outside the sourced data: no extrapolation)."""
    pts = sorted((float(t), [float(x) for x in v]) for t, v in table.items())
    if elapsed_min < pts[0][0] or elapsed_min > pts[-1][0] + 1e-9:
        return None
    for (t0, a), (t1, b) in zip(pts, pts[1:]):
        if t0 <= elapsed_min <= t1:
            f = (elapsed_min - t0) / (t1 - t0) if t1 > t0 else 0.0
            return [x + f * (y - x) for x, y in zip(a, b)]
    return list(pts[-1][1])


def band_sweep(band, gaps, cavity_l=None):
    """Run the static gap checks over a sourced band: slump flow at mixing x loss level x elapsed time (x density, which cancels in the fill
    margin; reported for completeness). Then search pour plans (pour points x head above rim x time from mixing to END of pour) that pass
    every case in the band. All inputs come from the job; nothing here is a measured K value."""
    sf_grid = [float(s) for s in band["slump_flow_mm"]["grid"]]
    sf_typ = float(band["slump_flow_mm"]["typical"])
    rhos = [float(r) for r in band["density_kg_m3"]["grid"]]
    loss = band["slump_flow_loss_mm"]
    floor = float(band.get("sf_floor_mm", 500.0))
    levels = ("best", "typical", "worst")
    out = {"gap_cases": [], "plan_search": None}
    for g in gaps:
        rows = []
        for t in band["elapsed_min"]:
            dl = slump_loss_mm(float(t), loss)
            if dl is None:
                continue
            cases = []
            for sf0 in sf_grid:
                for li, lvl in enumerate(levels):
                    sf = sf0 - dl[li]
                    ok_model = sf >= floor and spread_validity(sf)["valid"]
                    m = [gap_fill(tau0_from_spread(sf, rho), rho, g["width_mm"], g["path_mm"], g["head_mm"])["margin"] for rho in rhos]
                    cases.append({"sf0_mm": sf0, "loss_level": lvl, "sf_at_pour_mm": sf, "in_model_range": ok_model, "margin": min(m),
                                  "margin_spread_over_density": max(m) - min(m)})
            typ = [c for c in cases if c["sf0_mm"] == sf_typ and c["loss_level"] == "typical"]
            worst = min(cases, key=lambda c: (c["in_model_range"], c["margin"]))
            best = max(cases, key=lambda c: c["margin"])
            rows.append({"elapsed_min": float(t), "worst": worst, "typical": typ[0] if typ else None, "best": best,
                         "fraction_pass": sum(1 for c in cases if c["in_model_range"] and c["margin"] >= 1.0) / len(cases), "n_cases": len(cases)})
        out["gap_cases"].append({"name": g.get("name", "gap"), "width_mm": g["width_mm"], "path_mm": g["path_mm"], "head_mm": g["head_mm"], "by_elapsed": rows})
    ps = band.get("plan_search")
    if ps:
        ring, w = float(ps["ring_path_mm"]), float(ps["width_mm"])
        q = float(ps.get("pour_rate_l_min", 0) or 0)
        t_pour = (float(cavity_l) / q) if (cavity_l and q > 0) else 0.0
        sf_worst0 = min(sf_grid)
        athix_max = max(float(a) for a in band["athix_pa_s"]["grid"])
        rho_min = min(rhos)
        table, passing = [], []
        for t_end in ps["end_of_pour_min"]:
            dl = slump_loss_mm(float(t_end), loss)
            sf_end = (sf_worst0 - dl[2]) if dl is not None else None
            in_range = sf_end is not None and sf_end >= floor and spread_validity(sf_end)["valid"]
            for n in ps["pour_points"]:
                need = head_needed_mm(sf_end, w, ring, n) if in_range else float("inf")
                row = {"end_of_pour_min": float(t_end), "start_delay_max_min": float(t_end) - t_pour, "pour_points": n, "sf_worst_at_end_mm": sf_end,
                       "in_model_range": in_range, "head_needed_mm": need}
                ok_heads = [h for h in ps["overfill_head_mm"] if float(h) >= need]
                row["smallest_listed_head_mm"] = float(min(ok_heads)) if ok_heads else None
                if row["smallest_listed_head_mm"] is not None:
                    h = row["smallest_listed_head_mm"]
                    # pause budget: a stopped plug rebuilds yield stress at A_thix (static); it restarts only if tau0 + A t <= the head can carry
                    tau_allow = rho_min * G * h / 1000.0 * w / 1000.0 * n / (ring / 1000.0)    # Pa (density-scaled; k form above)
                    tau_now = tau0_from_spread(sf_end, rho_min)
                    row["pause_budget_s_at_max_athix"] = max(0.0, (tau_allow - tau_now) / athix_max)
                    passing.append(row)
                table.append(row)
        out["plan_search"] = {"pour_minutes": t_pour, "worst_sf0_mm": sf_worst0, "athix_max_pa_s": athix_max, "table": table,
                              "passing": passing, "any_pass": bool(passing)}
    return out


# ---------------------------------------------------------------- the verb
def pour_flow(job, out, log, **opts):
    """phlasma cad pour_flow: rheology from slump-cone tests, thin-gap filling and thixotropic form-pressure margin for a pour. Simulation only, nothing poured."""
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    if "density_kg_m3" not in req:
        raise BadJob("pour_flow: the job needs density_kg_m3 (weigh a known volume of the mix)")
    if "tau0_pa" not in req and "slump_flow_mm" not in req and "slump_mm" not in req:
        raise BadJob("pour_flow: the job needs slump_flow_mm (EN 12350-8 / ASTM C1611), slump_mm, or tau0_pa")
    os.makedirs(out, exist_ok=True)
    rho = float(req["density_kg_m3"])
    notes = []
    if "tau0_pa" in req:
        tau0, how = float(req["tau0_pa"]), "given"
        validity = None
    elif "slump_flow_mm" in req:
        sf = float(req["slump_flow_mm"])
        tau0, how = tau0_from_spread(sf, rho), "slump-flow spread, Roussel & Coussot 2005"
        validity = spread_validity(sf, max_particle_mm=req.get("max_particle_mm"))
        notes += validity["notes"]
    else:
        tau0, how = tau0_from_slump(float(req["slump_mm"]), rho), "cone slump, Pashias force balance (von Mises), slumping regime"
        validity = None
    mu, mu_how = None, "not available: give t_final_s, or calibration_t500 pairs from a rheometer for this mix family"
    if req.get("t_final_s"):
        mu, mu_how = mu_from_final_spread_time(tau0, float(req["t_final_s"])), "time to final spread, Tregger et al. 2008 (indicative)"
    if req.get("t500_s"):
        m2, kk = mu_from_time_calibrated(float(req["t500_s"]), req.get("calibration_t500"))
        if m2 is not None:
            mu, mu_how = m2, f"T500 x {kk:.2f} Pa s/s from the user's calibration pairs"
        elif mu is None:
            notes.append("T500 recorded but not converted: no trustworthy universal T500-to-viscosity correlation (see module docstring)")
    athix, athix_how = req.get("athix_pa_s"), "given in the job (see its source label; PLACEHOLDER unless measured or sourced)"
    rs = req.get("rest_spread")
    if rs and "slump_flow_mm" in req:
        athix = athix_from_rest_spread(tau0, tau0_from_spread(float(rs["slump_flow_mm"]), rho), float(rs["minutes"]) * 60.0)
        athix_how = "spread after rest vs at once (a lifted cone re-shears the mix, so this tends to UNDER-estimate A_thix)"
    H = float(req.get("fill_height_mm", 0.0)) / 1000.0
    gaps = []
    tol = float(req.get("level_tolerance_mm", 3.0))
    for g in req.get("gaps", []):
        r = gap_fill(tau0, rho, float(g["width_mm"]), float(g["path_mm"]), float(g["head_mm"]), g.get("breadth_mm"))
        r.update({"name": g.get("name", "gap"), "width_mm": float(g["width_mm"]), "path_mm": float(g["path_mm"]), "head_mm": float(g["head_mm"]),
                  "levels_within_tolerance": r["level_drop_mm"] <= tol})
        gaps.append(r)
    fp = None
    if H > 0 and req.get("wall_thickness_mm") and athix is not None:
        if "rise_rate_m_h" in req:
            R = float(req["rise_rate_m_h"]) / 3600.0
        elif "cavity_volume_l" in req and "pour_rate_l_min" in req:
            R = H / (float(req["cavity_volume_l"]) / float(req["pour_rate_l_min"]) * 60.0)
        else:
            raise BadJob("pour_flow: form pressure needs rise_rate_m_h, or cavity_volume_l and pour_rate_l_min")
        fp = form_pressure_profile(H, rho, float(athix), float(req["wall_thickness_mm"]) / 1000.0, R, float(req.get("K", 1.0)))
        fp.update({"rise_rate_m_h": R * 3600.0, "athix_pa_s": float(athix), "athix_source": athix_how,
                   "margin_if_thixotropy_counted": 1.0 / fp["ratio_to_full"] if fp["ratio_to_full"] > 0 else float("inf"),
                   "design_pressure_pa": fp["full_head_pa"],
                   "note": "design keeps the full head rho g H; the thixotropic value is a margin only (no vibration, linear build-up, < ~1 h)"})
    sim = simulate_spread(tau0, rho) if req.get("simulate") else None
    checks = {"gaps_fill": {"pass": all(g["fills"] for g in gaps), "failing": [g["name"] for g in gaps if not g["fills"]]},
              "gaps_level": {"pass": all(g["levels_within_tolerance"] for g in gaps), "tolerance_mm": tol},
              "rheology_in_validity_range": {"pass": validity is None or validity["valid"], "notes": notes}}
    if sim:
        checks["sim_matches_closed_form"] = {"pass": abs(sim["spread_mm"] / sim["closed_form_mm"] - 1) < 0.05}
    summary = {"name": req.get("name", "pour_flow"), "requirements": req, "tau0_pa": tau0, "tau0_source": how, "yield_length_mm": tau0 / (rho * G) * 1000.0,
               "plastic_viscosity_pa_s": mu, "viscosity_source": mu_how, "validity": validity, "gaps": gaps, "form_pressure": fp, "simulation": sim,
               "notes": notes, "placeholder": bool(req.get("_placeholder") or job.get("_placeholder"))}
    if req.get("band"):
        bs = band_sweep(req["band"], [{"name": g["name"], "width_mm": g["width_mm"], "path_mm": g["path_mm"], "head_mm": g["head_mm"]} for g in gaps],
                        req.get("cavity_volume_l"))
        rhos = [float(r) for r in req["band"]["density_kg_m3"]["grid"]]
        bs["design_pressure_pa_over_density"] = [min(rhos) * G * H, max(rhos) * G * H] if H > 0 else None
        bs["note"] = "static bound over the sourced band; ignores the running pour and vibration (both help). Simulation only, nothing poured."
        bpath = os.path.join(out, "pour_band.json")
        with open(bpath, "w") as f:
            json.dump(bs, f, indent=1, default=float)
        summary["band"] = {"file": bpath, "plan_found": bs["plan_search"]["any_pass"] if bs["plan_search"] else None}
        if bs["plan_search"]:
            checks["band_robust_plan_found"] = {"pass": bs["plan_search"]["any_pass"]}
    path = os.path.join(out, "pour_flow.json")
    with open(path, "w") as f:
        json.dump(summary, f, indent=1, default=float)
    metrics = {"tau0_pa": round(tau0, 1), "gaps_failing": len(checks["gaps_fill"]["failing"])}
    if fp:
        metrics["thix_pressure_ratio"] = round(fp["ratio_to_full"], 3)
    return {"outputs": {"summary": path}, "checks": checks, "metrics": metrics}
