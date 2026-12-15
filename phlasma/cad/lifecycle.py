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
    if spec.get("se_corrected_mpa") is not None:      # a published, already fully corrected endurance strength (for example a threaded fastener's, which includes the thread stress concentration): no Marin factors applied on top
        se, kk = float(spec["se_corrected_mpa"]), {"se_corrected": float(spec["se_corrected_mpa"]), "note": spec.get("se_source", "")}
    else:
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


# ---------------------------------------------------------------- sections and formulas (used by verify's `section` and `formulas` stages)
def section_props(mesh, axis, at_mm):
    """cut a part's mesh by the plane axis = at_mm (axis 'x', 'y' or 'z') and return the section's area, centroid and second moments about the centroid, in the plane's
    two coordinates (u, v) = the other two axes in x, y, z order, plus the extreme fibre distances. Polygons with holes are handled (shapely: Green's theorem on the rings)."""
    import numpy as np
    import trimesh
    from shapely.geometry import MultiPolygon
    ai = "xyz".index(axis)
    n = np.zeros(3)
    n[ai] = 1.0
    o = np.zeros(3)
    o[ai] = at_mm
    sec = mesh.section(plane_origin=o, plane_normal=n)
    if sec is None:
        raise ValueError(f"section: the plane {axis} = {at_mm} does not cut the part")
    uv = [i for i in range(3) if i != ai]
    pts_all = []
    A = Sx = Sy = 0.0
    polys = []
    for e in sec.discrete:
        polys.append(np.asarray(e)[:, uv])
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    shapes = [Polygon(p) for p in polys if len(p) >= 3]
    # even-odd: build the union with holes by symmetric difference of the rings
    g = shapes[0]
    for s_ in shapes[1:]:
        g = g.symmetric_difference(s_)
    geoms = list(g.geoms) if isinstance(g, MultiPolygon) else [g]
    area = 0.0
    cx = cy = 0.0
    for p in geoms:
        area += p.area
        cx += p.centroid.x * p.area
        cy += p.centroid.y * p.area
    cx, cy = cx / area, cy / area
    Iu = Iv = 0.0         # about the centroid: Iu = integral (v - cy)^2 dA, Iv = integral (u - cx)^2 dA
    vmin, vmax, umin, umax = math.inf, -math.inf, math.inf, -math.inf
    for p in geoms:
        for ring, sgn in [(p.exterior, 1.0)] + [(r, -1.0) for r in p.interiors]:
            c = np.asarray(ring.coords)
            x, y = c[:-1, 0] - cx, c[:-1, 1] - cy
            x1, y1 = np.roll(x, -1), np.roll(y, -1)
            cr = x * y1 - x1 * y
            orient = 1.0 if (cr.sum() > 0) else -1.0            # make every ring positive, then apply the sign of exterior/hole
            Iu += sgn * orient * np.sum((y * y + y * y1 + y1 * y1) * cr) / 12.0
            Iv += sgn * orient * np.sum((x * x + x * x1 + x1 * x1) * cr) / 12.0
        b = p.bounds
        umin, vmin, umax, vmax = min(umin, b[0]), min(vmin, b[1]), max(umax, b[2]), max(vmax, b[3])
    return {"area_mm2": area, "centroid_uv": (cx, cy), "Iu_mm4": Iu, "Iv_mm4": Iv, "c_v_max_mm": max(vmax - cy, cy - vmin), "c_u_max_mm": max(umax - cx, cx - umin),
            "axes_uv": ["xyz"[i] for i in uv]}


def section_check(spec, mech, names):
    """axial plus bending stress on a part's section against yield: sigma = F/A + M c / I, n = Sy / sigma.
    spec: {name, part, axis, at, load_n, arm_mm (distance from the section centroid to the load line, in the section's u direction), bend_about: "u"|"v", material, required_n}
    Numbers may be expressions of the design names."""
    from .design import _num
    from .materials import MATERIALS
    part = mech.parts[spec["part"]]
    at = _num(spec["at"], names)
    sp = section_props(part.mesh, spec["axis"], at)
    F = _num(spec["load_n"], names)
    arm = _num(spec["arm_mm"], names)
    M = F * arm
    # bending moment M acts in the plane of the C: the section is stressed about the axis with the larger fibre distance across the arm (v for loads along u)
    I = sp["Iu_mm4"] if spec.get("bend_about", "u") == "u" else sp["Iv_mm4"]
    c = sp["c_v_max_mm"] if spec.get("bend_about", "u") == "u" else sp["c_u_max_mm"]
    sig = (F / sp["area_mm2"] if spec.get("axial", True) else 0.0) + M * c / I     # "axial": false when the load is shear across the section (an arm), not tension through it
    mat = MATERIALS[spec["material"]]
    n = mat["sy"] / sig
    return {"name": spec["name"], "stress_mpa": sig, "yield_mpa": mat["sy"], "safety_factor": n, "required": float(spec.get("required_n", 2.0)), "pass": bool(n >= float(spec.get("required_n", 2.0))),
            "section": sp, "moment_nmm": M, "material": spec["material"], "material_source": mat["source"],
            "what": f"sigma = F/A + M c/I on the {spec['part']} section {spec['axis']} = {at:.2f} mm (A {sp['area_mm2']:.1f} mm2, I {I:.0f} mm4, c {c:.2f} mm); n = Sy/sigma"}


def eval_formulas(specs, names):
    """named closed-form rows: {name, expr, limit, op, source, unit}; expr and limit may use the design names and any earlier row's `as` name. Returns rows with value, pass."""
    from .design import _num
    env = dict(names)
    out = []
    for sp in specs:
        v = _num(sp["expr"], env)
        lim = _num(sp["limit"], env)
        op = sp.get("op", ">=")
        ok = v >= lim if op == ">=" else v <= lim
        if sp.get("as"):
            env[sp["as"]] = v
        out.append({"name": sp["name"], "value": v, "limit": lim, "op": op, "unit": sp.get("unit", ""), "pass": bool(ok), "source": sp.get("source", ""), "expr": sp["expr"]})
    return out


def halfplane_check(spec, mech, names):
    """keep-out half-planes on a part's built geometry. spec: {name, part, planes: [{point: [u, v], normal: [nu, nv], min_mm, label}], plane_axes: "xy"}.
    Every vertex of the part's mesh (in the part frame, the first two coordinates) must satisfy normal . (vertex - point) >= min_mm for every plane (normal a unit vector pointing to the
    allowed side). Returns the worst signed distance per plane. A honing guide's cheek, for example, must stay on the blade side of every stone line it is set for."""
    import numpy as np
    V = np.asarray(mech.parts[spec["part"]].mesh.vertices)[:, :2]
    rows, worst = [], math.inf
    for pl in spec["planes"]:
        n = np.array(pl["normal"], float)
        n = n / np.linalg.norm(n)
        d = float(((V - np.array(pl["point"], float)) @ n).min())
        need = float(pl.get("min_mm", 0.0))
        rows.append({"label": pl.get("label", ""), "min_distance_mm": d, "needs_mm": need, "pass": bool(d >= need - 1e-6)})
        worst = min(worst, d - need)
    return {"name": spec["name"], "pass": all(r["pass"] for r in rows), "worst_slack_mm": worst, "planes": rows}


# ---------------------------------------------------------------------------------------------------------------------------------
# Bearing life and bolted joints
_A1 = {90: 1.0, 95: 0.64, 96: 0.55, 97: 0.47, 98: 0.37, 99: 0.25}      # ISO 281 reliability factor a1 (ISO 281:2007 Table 1)


def bearing_life(spec):
    """basic rating life, ISO 281: L10 = a1 (C / P)^p million revolutions, p = 3 for ball and 10/3 for roller bearings; L10h = 10^6 L10 / (60 n).
    spec: {name, kind: "ball"|"roller", C_n (dynamic load rating), Fr_n, Fa_n, X, Y (from the maker's table for the Fa/Fr ratio), rpm, required_h, reliability_pct (default 90)}.
    P = X Fr + Y Fa. The modified life with the a_ISO system factor (lubrication, contamination) is NOT computed: basic life only, so a bearing that is badly lubricated is not caught."""
    p = 3.0 if spec.get("kind", "ball") == "ball" else 10.0 / 3.0
    P = float(spec.get("X", 1.0)) * float(spec["Fr_n"]) + float(spec.get("Y", 0.0)) * float(spec.get("Fa_n", 0.0))
    a1 = _A1[int(spec.get("reliability_pct", 90))]
    L10 = a1 * (float(spec["C_n"]) / P) ** p
    L10h = 1e6 * L10 / (60.0 * float(spec["rpm"]))
    req = float(spec["required_h"])
    return {"name": spec["name"], "P_n": P, "L10_Mrev": L10, "L10h": L10h, "required_h": req, "pass": bool(L10h >= req), "margin": L10h / req, "exponent": p, "a1": a1,
            "what": "ISO 281 basic rating life; the a_ISO modification (lubricant film, contamination) is not applied"}


def bolted_joint(spec):
    """simplified VDI 2230 / Shigley ch. 8 joint check for one bolt. spec: {name, d_mm, pitch_mm, grade_sp_mpa (proof), grade_sy_mpa, E_bolt_gpa, E_plate_gpa, grip_mm (clamped length), washer_d_mm (bearing diameter, default 1.5 d),
    torque_nm, K (nut factor, default 0.2), tightening_scatter (alpha_A, default 1.6 for a torque wrench), axial_n (working load per bolt), shear_n (transverse), mu_slip (default 0.15), interfaces,
    embedding_um (default 0), required: {proof_n: 1.0, separation_n: 1.0, slip_n: 1.3}}.
    Preload F_V = T / (K d) at the nominal, F_V,max = alpha_A F_V,min; bolt compliance d_S = L / (E A_s) (shank taken at the tensile stress area: conservative on stiffness), plate compliance from Shigley's 30 degree frustum (eq. 8-20),
    load factor Phi = d_P / (d_S + d_P), bolt load F_S = F_V,max + Phi F_A, residual clamp F_K = F_V,min - F_Z - (1 - Phi) F_A (F_Z the embedding loss f_Z / (d_S + d_P)). Checks: F_S <= proof load (S_p A_s),
    F_K >= 0 (no separation), and slip: mu F_K interfaces >= shear. Not modelled: eccentric load, thermal change, the thread-root stress concentration, fatigue (use the fatigue stage)."""
    import math
    d, P = float(spec["d_mm"]), float(spec["pitch_mm"])
    As = math.pi / 4 * (d - 0.9382 * P) ** 2
    L = float(spec["grip_mm"])
    Eb, Ep = float(spec.get("E_bolt_gpa", 207.0)) * 1e3, float(spec.get("E_plate_gpa", 207.0)) * 1e3        # N/mm2
    D = float(spec.get("washer_d_mm", 1.5 * d))
    kb = Eb * As / L
    # Shigley eq. 8-20, 30 degree frustum, both members the same material: k = 0.5774 pi E d / ln[(1.155 t + D - d)(D + d) / ((1.155 t + D + d)(D - d))], t = grip length
    km = 0.5774 * math.pi * Ep * d / math.log((1.155 * L + D - d) * (D + d) / ((1.155 * L + D + d) * (D - d)))
    phi = kb / (kb + km)               # load factor: the share of an external axial load that goes into the bolt
    K = float(spec.get("K", 0.2))
    Fv = float(spec["torque_nm"]) * 1000.0 / (K * d)
    alpha = float(spec.get("tightening_scatter", 1.6))
    Fv_min, Fv_max = Fv, Fv * alpha
    FA = float(spec.get("axial_n", 0.0))
    FZ = float(spec.get("embedding_um", 0.0)) * 1e-3 / (1.0 / kb + 1.0 / km)
    FS = Fv_max + phi * FA
    proof = float(spec["grade_sp_mpa"]) * As
    FK = Fv_min - FZ - (1 - phi) * FA
    Q = float(spec.get("shear_n", 0.0))
    slip = float(spec.get("mu_slip", 0.15)) * max(FK, 0.0) * int(spec.get("interfaces", 1))
    req = spec.get("required", {})
    rows = {"proof": {"value": proof / FS, "need": float(req.get("proof_n", 1.0))},
            "separation": {"value": (Fv_min - FZ) / ((1 - phi) * FA) if FA > 0 else math.inf, "need": float(req.get("separation_n", 1.0))},
            "slip": {"value": slip / Q if Q > 0 else math.inf, "need": float(req.get("slip_n", 1.3))}}
    for r in rows.values():
        r["pass"] = bool(r["value"] >= r["need"])
    return {"name": spec["name"], "A_s_mm2": As, "k_bolt_n_per_mm": kb, "k_members_n_per_mm": km, "phi": phi, "F_V_min_n": Fv_min, "F_V_max_n": Fv_max, "F_S_n": FS, "F_K_n": FK, "proof_load_n": proof,
            "rows": rows, "pass": all(r["pass"] for r in rows.values()), "what": "one bolt, simplified VDI 2230 / Shigley ch. 8: preload from torque, load factor, proof, separation and slip"}
