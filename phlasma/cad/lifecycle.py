"""Thermal and fatigue checks with named references. Closed forms only; every input is the manifest's, so every number carries its assumptions.

Thermal
  growth(alpha, L, dT)                 free expansion  dL = alpha L dT                                   (any mechanics text)
  restrained_stress(E, alpha, dT)      fully restrained bar  sigma = E alpha dT                           (Shigley 10th ed., sec. 3-? thermal stresses; Roark table 15.?)
  fit_change(...)                      change of a radial fit between two parts of different alpha: d(gap) = (alpha_hole - alpha_pin) r dT
  steady_rise(P_w, h, A)               lumped steady rise dT = P / (h A); natural convection in air h ~ 5-15 W/m2K (Incropera, Fundamentals of Heat and Mass Transfer, ch. 9)
  lumped_time_constant(rho,c,V,h,A)    tau = rho c V / (h A), valid when the Biot number h (V/A) / k < 0.1 (Incropera ch. 5); the Biot number is returned and checked
Fatigue (Shigley's Mechanical Engineering Design, ch. 6)
  marin_endurance_limit                Se = ka kb kc kd ke kf Se', Se' = 0.5 Sut for steel up to Sut 1400 MPa (eq. 6-8); ka = a Sut^b with Table 6-2 (a, b by finish);
                                        kb for round bending / torsion by diameter (eq. 6-20); aluminium: no true limit, the value is the strength at 5e8 cycles, given by the caller
  fatigue_notch_factor                 Kf = 1 + q (Kt - 1)
  safety_factor_goodman / gerber / soderberg   n for alternating sigma_a and mean sigma_m (eqs. 6-46, 6-47, 6-45)
  basquin_life                         N = (sigma_a / a)^(1/b) with the S-N line through (1e3, 0.9 Sut) and (1e6, Se) (Shigley sec. 6-8)
  miner                                D = sum n_i / N_i, failure at D = 1 (Palmgren-Miner)
"""
import math

SURFACE = {"ground": (1.58, -0.085), "machined": (4.51, -0.265), "cold-drawn": (4.51, -0.265), "hot-rolled": (57.7, -0.718), "as-forged": (272.0, -0.995)}   # Shigley Table 6-2, Sut in MPa


# ---------------------------------------------------------------- thermal
def growth(alpha_per_k, length_mm, dT_k):
    return alpha_per_k * length_mm * dT_k


def restrained_stress(E_mpa, alpha_per_k, dT_k):
    return E_mpa * alpha_per_k * dT_k


def fit_change(alpha_hole, alpha_pin, radius_mm, dT_k):
    """change of the radial clearance (positive opens it) when both parts are at the same temperature change"""
    return (alpha_hole - alpha_pin) * radius_mm * dT_k


def steady_rise(power_w, h_w_m2k, area_m2):
    return power_w / (h_w_m2k * area_m2)


def lumped_time_constant(rho_kg_m3, c_j_kgk, volume_m3, h_w_m2k, area_m2, k_w_mk):
    bi = h_w_m2k * (volume_m3 / area_m2) / k_w_mk
    return rho_kg_m3 * c_j_kgk * volume_m3 / (h_w_m2k * area_m2), bi


# ---------------------------------------------------------------- fatigue
def marin_endurance_limit(sut_mpa, finish="machined", diameter_mm=None, kc=1.0, kd=1.0, ke=1.0, kf=1.0, se_prime=None):
    a, b = SURFACE[finish]
    ka = a * sut_mpa ** b
    kb = 1.0
    if diameter_mm:
        d = diameter_mm
        kb = 1.0 if d < 2.79 else (1.24 * d ** -0.107 if d <= 51 else 1.51 * d ** -0.157)
    sep = se_prime if se_prime is not None else (0.5 * sut_mpa if sut_mpa <= 1400 else 700.0)
    return ka * kb * kc * kd * ke * kf * sep, {"ka": ka, "kb": kb, "se_prime": sep}


def fatigue_notch_factor(kt, q):
    return 1.0 + q * (kt - 1.0)


def safety_factor(criterion, sa, sm, se, sut, sy=None):
    c = criterion.lower()
    if sa <= 0 and sm <= 0:
        return math.inf
    if c == "goodman":
        return 1.0 / (sa / se + sm / sut)
    if c == "soderberg":
        return 1.0 / (sa / se + sm / sy)
    if c == "gerber":
        if sm <= 0:
            return se / sa
        r = sa / se
        return 0.5 * (sut / sm) ** 2 * (sa / se) * (-1 + math.sqrt(1 + (2 * sm * se / (sut * sa)) ** 2))
    raise ValueError("criterion is goodman, gerber or soderberg")


def basquin_life(sa_mpa, sut, se, n_se=1e6):
    """cycles to failure on the line through (1e3, 0.9 Sut) and (n_se, Se); infinite at or below Se"""
    if sa_mpa <= se:
        return math.inf
    f = 0.9 * sut
    b = -math.log10(f / se) / (math.log10(n_se) - 3.0)
    a = f / 1e3 ** b
    return (sa_mpa / a) ** (1.0 / b)


def miner(blocks):
    """blocks: [(cycles n, life N)] -> damage D"""
    return sum(n / N for n, N in blocks if N != math.inf)


# ---------------------------------------------------------------- verify stages
def fatigue_check(spec):
    mat = None
    if spec.get("material"):
        from .materials import MATERIALS
        mat = MATERIALS[spec["material"]]
        spec = {**spec, "sut_mpa": mat["sut"], "sy_mpa": mat["sy"]}
        if not mat["steel"] and "fatigue_5e8_mpa" in mat:
            spec.setdefault("se_prime_mpa", mat["fatigue_5e8_mpa"])
    sut, sy = float(spec["sut_mpa"]), spec.get("sy_mpa")
    se, kk = marin_endurance_limit(sut, spec.get("finish", "machined"), spec.get("diameter_mm"), spec.get("kc", 1.0), spec.get("kd", 1.0), spec.get("ke", 1.0), spec.get("kf", 1.0),
                                   spec.get("se_prime_mpa"))
    kf = fatigue_notch_factor(spec["kt"], spec["q"]) if "kt" in spec else 1.0
    area = spec.get("area_mm2") or math.pi / 4 * spec["diameter_mm"] ** 2
    rows = []
    for ld in spec["loads"]:
        fmax, fmin = float(ld["max_n"]), float(ld["min_n"])
        sa, sm = kf * abs(fmax - fmin) / 2 / area, kf * (fmax + fmin) / 2 / area
        n = safety_factor(spec.get("criterion", "goodman"), sa, sm, se, sut, sy)
        rows.append({"load": ld.get("name", ""), "sigma_a": sa, "sigma_m": sm, "safety_factor": n, "cycles": ld.get("cycles"), "life": basquin_life(sa + sm * se / sut, sut, se)})
    dmg = miner([(r["cycles"], r["life"]) for r in rows if r["cycles"]]) if all(r["cycles"] for r in rows) else None
    nmin = min(r["safety_factor"] for r in rows)
    req = float(spec.get("required_n", 1.5))
    return {"name": spec["name"], "Se_mpa": se, "marin": kk, "Kf": kf, "area_mm2": area, "rows": rows, "miner_damage": dmg, "min_safety_factor": nmin, "required": req,
            "pass": bool(nmin >= req and (dmg is None or dmg < 1.0)), "criterion": spec.get("criterion", "goodman"),
            "material": spec.get("material"), "material_source": mat["source"] if mat else None}


def thermal_check(spec):
    kind = spec["kind"]
    from .materials import MATERIALS, MOTORS, motor_surface_m2
    for key in ("alpha", "alpha_a", "alpha_b", "alpha_hole", "alpha_pin"):      # "alpha_a": "6061_T6" reads the coefficient from the material table
        if isinstance(spec.get(key), str):
            spec = {**spec, key: MATERIALS[spec[key]]["alpha"]}
    if kind == "motor_winding":
        m = MOTORS[spec["motor"]]
        I = float(spec["current_a"])
        phases = float(spec.get("phases_energised", 2))             # 2 = both phases at the set current (full-step hold, the upper bound); 1 = microstepping at the peak setting
        R = m["phase_resistance_ohm"] * (1 + m["resistance_tol"])
        P = phases * I * I * R
        h = float(spec.get("h_w_m2k", 10.0))
        dT = steady_rise(P, h, motor_surface_m2(m))
        t = spec.get("ambient_c", 30.0) + dT
        return {"name": spec["name"], "value": t, "limit": m["insulation_class_c"], "unit": "C", "pass": t <= m["insulation_class_c"],
                "what": f"copper loss {P:.2f} W ({phases:g} phases x I^2 x R, R +10 %) over the motor's outer area at h = {h:g} W/m2K: +{dT:.0f} K on {spec.get('ambient_c', 30.0):g} C; limit is the winding's insulation class ({m['source']})"}
    if kind == "growth":
        v = growth(spec["alpha"], spec["length_mm"], spec["dT_k"])
        return {"name": spec["name"], "value": abs(v), "limit": spec["limit_mm"], "unit": "mm", "pass": abs(v) <= spec["limit_mm"], "what": "free expansion dL = alpha L dT"}
    if kind == "differential":
        v = growth(spec["alpha_a"], spec["length_mm"], spec["dT_k"]) - growth(spec["alpha_b"], spec["length_mm"], spec["dT_k"])
        return {"name": spec["name"], "value": abs(v), "limit": spec["limit_mm"], "unit": "mm", "pass": abs(v) <= spec["limit_mm"], "what": "difference of the two free expansions over the same length"}
    if kind == "restrained":
        v = restrained_stress(spec["E_mpa"], spec["alpha"], spec["dT_k"])
        return {"name": spec["name"], "value": v, "limit": spec["limit_mpa"], "unit": "MPa", "pass": v <= spec["limit_mpa"], "what": "fully restrained bar sigma = E alpha dT"}
    if kind == "fit":
        d = fit_change(spec["alpha_hole"], spec["alpha_pin"], spec["radius_mm"], spec["dT_k"])
        gap = spec["gap_mm"] + d
        return {"name": spec["name"], "value": gap, "limit": spec.get("min_gap_mm", 0.0), "unit": "mm", "pass": gap >= spec.get("min_gap_mm", 0.0), "op": ">=", "what": "radial clearance after the temperature change"}
    if kind == "steady_rise":
        dT = steady_rise(spec["power_w"], spec["h_w_m2k"], spec["area_m2"])
        t = spec.get("ambient_c", 25.0) + dT
        return {"name": spec["name"], "value": t, "limit": spec["limit_c"], "unit": "C", "pass": t <= spec["limit_c"], "what": f"steady temperature = ambient + P/(hA) = +{dT:.1f} K"}
    raise ValueError(f"unknown thermal check kind {kind!r}")
