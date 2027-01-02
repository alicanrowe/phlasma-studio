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

from ..core.jobs import BadJob

SURFACE = {"ground": (1.58, -0.085), "machined": (4.51, -0.265), "cold-drawn": (4.51, -0.265), "hot-rolled": (57.7, -0.718), "as-forged": (272.0, -0.995)}   # Shigley Table 6-2, Sut in MPa
# The 11th edition lowered the machined / cold-drawn fit to ka = 3.04 Sut^-0.217 (prob. 6-25: 0.76 at 590 MPa, where the older fit gives 0.83), Oakland ch. 6 solutions,
# https://www.secs.oakland.edu/~latcha/ME4300/SM_PDF/CH6.pdf, opened 1 Jan 2027. The lower of the two is used. The other finishes' 11th-edition values were not read, so they keep the older fit alone.
SURFACE_11TH = {"machined": (3.04, -0.217), "cold-drawn": (3.04, -0.217)}


def _pos(spec, *keys, zero_ok=()):
    """the numbers a check divides by or judges against must be real and positive: a sign or unit slip is refused by name, never computed with"""
    who = spec.get("name", "?")
    for k in keys:
        v = spec.get(k)
        if v is None:
            continue
        try:
            x = float(v)
        except (TypeError, ValueError):
            raise BadJob(f"'{who}': {k} must be a number, got {v!r}") from None
        if not math.isfinite(x) or x < 0 or (x == 0 and k not in zero_ok):
            raise BadJob(f"'{who}': {k} = {v} must be {'zero or more' if k in zero_ok else 'above zero'} and finite")


def _factor(spec, key, default):
    """a required safety factor; below 1 it asks for a part that fails"""
    x = float(spec.get(key, default))
    if not (math.isfinite(x) and x >= 1.0):
        raise BadJob(f"'{spec.get('name', '?')}': required factor {key} = {x:g} is below 1, which accepts a part that is overloaded")
    return x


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
    if finish not in SURFACE:
        raise BadJob(f"fatigue: finish {finish!r} is not in the surface-factor table; use one of {sorted(SURFACE)}")
    a, b = SURFACE[finish]
    ka = a * sut_mpa ** b
    if finish in SURFACE_11TH:
        a, b = SURFACE_11TH[finish]
        ka = min(ka, a * sut_mpa ** b)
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
    sm = max(sm, 0.0)          # a compressive mean earns no credit (Shigley sec. 6-12 practice: n = Se / sigma_a for sigma_m <= 0); first-cycle yield is checked apart
    if sa <= 0 and sm <= 0:
        return math.inf
    if c == "goodman":
        return 1.0 / (sa / se + sm / sut)
    if c == "soderberg":
        return 1.0 / (sa / se + sm / sy)
    if c == "gerber":
        if sm <= 0:
            return se / sa
        r, m = sa / se, sm / sut              # n r + (n m)^2 = 1 solved for n, in the form that also holds for a steady load (sa = 0)
        return 2.0 / (r + math.sqrt(r * r + 4.0 * m * m))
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
# load factor kc, Shigley eq. 6-25 (11th ed.; Oakland ch. 6 solutions, prob. 6-25: axial kb = 1, kc = 0.85, Se 190.6 MPa), https://www.secs.oakland.edu/~latcha/ME4300/SM_PDF/CH6.pdf
KC = {"axial": 0.85, "bending": 1.0, "torsion": 0.59}


def fatigue_check(spec):
    mat = None
    if spec.get("material"):
        from .materials import MATERIALS
        mat = MATERIALS[spec["material"]]
        spec = {**spec, "sut_mpa": mat["sut"], "sy_mpa": mat["sy"]}
        if not mat["steel"] and "fatigue_5e8_mpa" in mat:
            spec.setdefault("se_prime_mpa", mat["fatigue_5e8_mpa"])
    if not spec.get("loads"):
        raise BadJob(f"fatigue '{spec.get('name', '?')}': no loads given, so there is nothing to check")
    _pos(spec, "sut_mpa", "sy_mpa", "se_prime_mpa", "se_corrected_mpa", "area_mm2", "diameter_mm", "kc", "kd", "ke", "kf")
    if "kt" in spec and not (float(spec["kt"]) >= 1.0 and 0.0 <= float(spec.get("q", -1)) <= 1.0):
        raise BadJob(f"fatigue '{spec.get('name', '?')}': kt must be at least 1 and comes with a notch sensitivity q between 0 and 1")
    sut, sy = float(spec["sut_mpa"]), spec.get("sy_mpa")
    loading = spec.get("loading", "axial")              # the loads are forces over an area, so axial unless the caller says its "force" is a bending stress
    if loading not in KC:
        raise BadJob(f"fatigue '{spec.get('name', '?')}': loading {loading!r} is not one of {sorted(KC)}")
    if spec.get("se_corrected_mpa") is not None:      # a published, already fully corrected endurance strength (for example a threaded fastener's, which includes the thread stress concentration): no Marin factors applied on top
        se, kk = float(spec["se_corrected_mpa"]), {"se_corrected": float(spec["se_corrected_mpa"]), "note": spec.get("se_source", "")}
    else:
        kc = float(spec.get("kc", KC[loading]))
        se, kk = marin_endurance_limit(sut, spec.get("finish", "machined"), None if loading == "axial" else spec.get("diameter_mm"), kc, spec.get("kd", 1.0), spec.get("ke", 1.0), spec.get("kf", 1.0),
                                       spec.get("se_prime_mpa"))
        kk["kc"] = kc
    kf = fatigue_notch_factor(spec["kt"], spec["q"]) if "kt" in spec else 1.0
    area = spec.get("area_mm2") or math.pi / 4 * spec["diameter_mm"] ** 2
    rows = []
    for ld in spec["loads"]:
        fmax, fmin = float(ld["max_n"]), float(ld["min_n"])
        sa, sm = kf * abs(fmax - fmin) / 2 / area, kf * (fmax + fmin) / 2 / area
        n = safety_factor(spec.get("criterion", "goodman"), sa, sm, se, sut, sy)
        if not (math.isfinite(sa) and math.isfinite(sm)) or max(abs(fmax), abs(fmin)) == 0:
            raise BadJob(f"fatigue '{spec.get('name', '?')}': load {ld.get('name', '')!r} is zero or not a number")
        peak = max(abs(fmax), abs(fmin)) / area              # nominal: a ductile part may yield locally at a notch on the first pull, but not across the section
        # equivalent fully reversed stress on the Goodman line, sigma_ar = sigma_a / (1 - sigma_m / Sut): Shigley 11th ed. prob. 6-27 (Oakland solutions, ch. 6): 223.5 MPa
        sar = sa / (1.0 - sm / sut) if 0 < sm < sut else (math.inf if sm >= sut else sa)
        rows.append({"load": ld.get("name", ""), "sigma_a": sa, "sigma_m": sm, "safety_factor": n, "yield_factor": float(sy) / peak if sy else None, "cycles": ld.get("cycles"),
                     "life": basquin_life(sar, sut, se) if math.isfinite(sar) else 0.5})
    given = [r["cycles"] is not None for r in rows]
    if any(given) and not all(given) or any(r["cycles"] is not None and not float(r["cycles"]) > 0 for r in rows):
        raise BadJob(f"fatigue '{spec.get('name', '?')}': give a cycle count above zero for every load, or for none")
    dmg = miner([(r["cycles"], r["life"]) for r in rows]) if all(given) else None
    nmin = min(r["safety_factor"] for r in rows)
    req = _factor(spec, "required_n", 1.5)
    ny = min((r["yield_factor"] for r in rows if r["yield_factor"] is not None), default=None)
    return {"name": spec["name"], "Se_mpa": se, "marin": kk, "Kf": kf, "area_mm2": area, "rows": rows, "miner_damage": dmg, "min_safety_factor": nmin, "required": req, "first_cycle_yield_factor": ny, "loading": loading,
            "pass": bool(nmin >= req and (dmg is None or dmg < 1.0) and (ny is None or ny >= 1.0)), "criterion": spec.get("criterion", "goodman"),
            "material": spec.get("material"), "material_source": mat["source"] if mat else None}


def _modulus(spec):
    """fill E_mpa and alpha from a named material, and refuse a modulus that contradicts the stated material or class, or that may be in GPa with neither stated"""
    from .materials import E_ALL_SOLIDS_GPA, E_CLASS_GPA, MATERIALS
    at = f"thermal '{spec.get('name', '?')}'"
    if spec.get("material") is not None:
        if spec["material"] not in MATERIALS:
            raise BadJob(f"{at}: material {spec['material']!r} is not one of {sorted(MATERIALS)}; give E_mpa, alpha and material_class instead")
        m = MATERIALS[spec["material"]]
        spec = {"E_mpa": m["E"] * 1000.0, "alpha": m["alpha"], **spec}
        if abs(float(spec["E_mpa"]) / (m["E"] * 1000.0) - 1) > 0.2:             # 20 %: this check's own choice; room for temperature and supplier, none for a wrong unit
            raise BadJob(f"{at}: E_mpa = {spec['E_mpa']:g} is not {spec['material']}, which has {m['E'] * 1000:g} MPa")
    cls, E = spec.get("material_class"), float(spec["E_mpa"])
    if cls is not None:
        if cls not in E_CLASS_GPA:
            raise BadJob(f"{at}: material_class {cls!r} is not one of {sorted(E_CLASS_GPA)}")
        lo, hi = (1000.0 * x for x in E_CLASS_GPA[cls])
        if not lo <= E <= hi:
            raise BadJob(f"{at}: E_mpa = {E:g} is outside {lo:g} to {hi:g} MPa, the range of class {cls}; E_mpa is in MPa (207 GPa is 207000)")
    elif spec.get("material") is None and E <= E_ALL_SOLIDS_GPA[1]:             # as GPa it would be a real solid too, and no number here says which was meant
        raise BadJob(f"{at}: E_mpa = {E:g} is a soft plastic, rubber, foam or wood in MPa, and a stiff solid if it was meant in GPa: say which with material_class (one of {sorted(E_CLASS_GPA)}) or material")
    return spec


def thermal_check(spec):
    kind = spec.get("kind")
    if kind != "restrained" and (spec.get("material") is not None or spec.get("material_class") is not None):
        raise BadJob(f"thermal '{spec.get('name', '?')}': material and material_class are read by kind 'restrained' only")
    _pos(spec, "length_mm", "E_mpa", "radius_mm", "h_w_m2k", "area_m2", "power_w", "current_a", "phases_energised", "limit_mm", "limit_mpa", zero_ok=("limit_mm",))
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
        spec = _modulus(spec)
        v = abs(restrained_stress(spec["E_mpa"], spec["alpha"], spec["dT_k"]))           # cooling pulls as hard as heating pushes
        return {"name": spec["name"], "value": v, "limit": spec["limit_mpa"], "unit": "MPa", "pass": v <= spec["limit_mpa"], "what": "fully restrained bar sigma = E alpha dT"}
    if kind == "fit":
        d = fit_change(spec["alpha_hole"], spec["alpha_pin"], spec["radius_mm"], spec["dT_k"])
        gap = spec["gap_mm"] + d
        return {"name": spec["name"], "value": gap, "limit": spec.get("min_gap_mm", 0.0), "unit": "mm", "pass": gap >= spec.get("min_gap_mm", 0.0), "op": ">=", "what": "radial clearance after the temperature change"}
    if kind == "steady_rise":
        dT = steady_rise(spec["power_w"], spec["h_w_m2k"], spec["area_m2"])
        t = spec.get("ambient_c", 25.0) + dT
        return {"name": spec["name"], "value": t, "limit": spec["limit_c"], "unit": "C", "pass": t <= spec["limit_c"], "what": f"steady temperature = ambient + P/(hA) = +{dT:.1f} K"}
    raise BadJob(f"thermal '{spec.get('name', '?')}': unknown kind {kind!r}; use motor_winding, growth, differential, restrained, fit or steady_rise")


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
    Iu = Iv = Iuv = 0.0   # about the centroid: Iu = integral (v - cy)^2 dA, Iv = integral (u - cx)^2 dA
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
            Iuv += sgn * orient * np.sum((x * y1 + 2 * x * y + 2 * x1 * y1 + x1 * y) * cr) / 24.0
        b = p.bounds
        umin, vmin, umax, vmax = min(umin, b[0]), min(vmin, b[1]), max(umax, b[2]), max(vmax, b[3])
    return {"area_mm2": area, "centroid_uv": (cx, cy), "Iu_mm4": Iu, "Iv_mm4": Iv, "Iuv_mm4": Iuv, "c_v_max_mm": max(vmax - cy, cy - vmin), "c_u_max_mm": max(umax - cx, cx - umin),
            "axes_uv": ["xyz"[i] for i in uv]}


def section_check(spec, mech, names):
    """axial plus bending stress on a part's section against yield: sigma = F/A + M c / I, n = Sy / sigma.
    spec: {name, part, axis, at, load_n, arm_mm (distance from the section centroid to the load line, in the section's u direction), bend_about: "u"|"v", or the name of that axis: on a section across x, u is y and v is z; default u, material, required_n}
    A negative load_n is compression: the part is then also a column, as long as it is along `axis`, and the lower of the yield factor and the Euler factor pi^2 E I / (K L)^2 / |F| counts.
    K is "column_k", 2 (one end free) unless given. Numbers may be expressions of the design names."""
    from .design import _num
    from .materials import MATERIALS
    part = mech.parts[spec["part"]]
    at = _num(spec["at"], names)
    sp = section_props(part.mesh, spec["axis"], at)
    F = _num(spec["load_n"], names)
    arm = _num(spec["arm_mm"], names)
    M = F * arm
    # bending moment M acts in the plane of the C: the section is stressed about the axis with the larger fibre distance across the arm (v for loads along u)
    u, v = (x for x in "xyz" if x != spec["axis"])
    about = {"u": "u", "v": "v", u: "u", v: "v"}.get(spec.get("bend_about", "u"))
    if about is None:             # any other word used to be read as v, the strong way of a flat bar lying down
        raise BadJob(f"section '{spec.get('name', '?')}': bend_about {spec['bend_about']!r}: a section cut across {spec['axis']} bends about {u} (also called u) or {v} (also called v)")
    I, c = (sp["Iu_mm4"], sp["c_v_max_mm"]) if about == "u" else (sp["Iv_mm4"], sp["c_u_max_mm"])
    if not (math.isfinite(F) and math.isfinite(arm)) or F == 0:
        raise BadJob(f"section '{spec.get('name', '?')}': load_n is {F}, so there is nothing to check")
    sig = (abs(F) / sp["area_mm2"] if spec.get("axial", True) else 0.0) + abs(M) * c / I            # the fibre where the two add up: there always is one, whatever the signs
    if sig == 0:
        raise BadJob(f"section '{spec.get('name', '?')}': \"axial\": false with a zero arm leaves no stress to check")
    # "axial": false when the load is shear across the section (an arm), not tension through it
    mat = MATERIALS[spec["material"]]
    n = mat["sy"] / sig
    column = ""
    if F < 0 and spec.get("axial", True):
        ax, K = "xyz".index(spec["axis"]), float(spec.get("column_k", 2.0))
        if not 0.5 <= K < math.inf:                       # 0.5 is both ends clamped; nothing holds a column better
            raise BadJob(f"section '{spec.get('name', '?')}': column_k is {K:g}; it runs from 0.5 (both ends clamped) through 1 (pinned) to 2 (one end free)")
        L = float(part.mesh.bounds[1][ax] - part.mesh.bounds[0][ax])
        I2, Iuv = (sp["Iu_mm4"] + sp["Iv_mm4"]) / 2, sp["Iuv_mm4"]
        Imin = I2 - math.hypot((sp["Iu_mm4"] - sp["Iv_mm4"]) / 2, Iuv)          # the weak principal axis: an angle section buckles about neither u nor v
        ne = math.pi ** 2 * mat["E"] * 1000.0 * Imin / (K * L) ** 2 / abs(F)
        column = f"; in compression over {L:.0f} mm: Euler factor pi^2 E I / (K L)^2 / F = {ne:.3g} with K {K:g}{'' if 'column_k' in spec else ' (one end free, taken by default)'}, n is the lower of the two"
        n = min(n, ne)
    return {"name": spec["name"], "stress_mpa": sig, "yield_mpa": mat["sy"], "safety_factor": n, "required": _factor(spec, "required_n", 2.0), "pass": bool(n >= _factor(spec, "required_n", 2.0)),
            "section": sp, "moment_nmm": M, "material": spec["material"], "material_source": mat["source"],
            "what": f"sigma = F/A + M c/I on the {spec['part']} section {spec['axis']} = {at:.2f} mm (A {sp['area_mm2']:.1f} mm2, bent about {u if about == 'u' else v}, I {I:.0f} mm4, c {c:.2f} mm); n = Sy/sigma" + column}


def eval_formulas(specs, names):
    """named closed-form rows: {name, expr, limit, op, source, unit}; expr and limit may use the design names and any earlier row's `as` name. Returns rows with value, pass."""
    from .design import _num
    env = dict(names)
    out = []
    for sp in specs:
        v = _num(sp["expr"], env)
        lim = _num(sp["limit"], env)
        op = sp.get("op", ">=")
        if op not in ("<=", ">="):
            raise BadJob(f"formula '{sp.get('name', '?')}': op {op!r} is not <= or >=")
        if not (math.isfinite(float(v)) and math.isfinite(float(lim))):
            raise BadJob(f"formula '{sp.get('name', '?')}': value {v} or limit {lim} is not a finite number")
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
    if not spec.get("planes"):
        raise BadJob(f"halfplane '{spec.get('name', '?')}': no planes given, so nothing is kept out")
    if spec.get("plane_axes", "xy") != "xy":
        raise BadJob(f"halfplane '{spec.get('name', '?')}': only plane_axes 'xy' (the part frame's first two coordinates) is checked")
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
    _pos(spec, "C_n", "C0_n", "Fr_n", "Fa_n", "X", "Y", "X0", "Y0", "rpm", "required_h", zero_ok=("Fr_n", "Fa_n", "Y", "Y0"))
    if spec.get("kind", "ball") not in ("ball", "roller"):
        raise BadJob(f"bearing '{spec.get('name', '?')}': kind is ball or roller, got {spec['kind']!r}")
    Fr, Fa = float(spec["Fr_n"]), float(spec.get("Fa_n", 0.0))
    if Fa > 0 and not ("X" in spec and "Y" in spec):
        raise BadJob(f"bearing '{spec.get('name', '?')}': an axial load of {Fa:g} N is given without X and Y (the maker's table for this Fa/Fr), so it would be ignored")
    if Fr + Fa <= 0:
        raise BadJob(f"bearing '{spec.get('name', '?')}': no load given")
    p = 3.0 if spec.get("kind", "ball") == "ball" else 10.0 / 3.0
    P = max(float(spec.get("X", 1.0)) * Fr + float(spec.get("Y", 0.0)) * Fa, Fr)            # never below the radial load: X < 1 belongs to the Fa/Fr > e branch, where X Fr + Y Fa >= Fr
    # static rating: fs = C0 / P0 >= 1 for a ball bearing in normal rotation (1.5 for roller), P0 = the greater of Fr and X0 Fr + Y0 Fa
    # (JTEKT/Koyo bearing knowledge, static equivalent load and table 5-10, https://koyo.jtekt.co.jp/en/support/bearing-knowledge/5-5000.html, opened 1 Jan 2027). X0, Y0 are the maker's
    fs, fs_need = None, 1.0 if p == 3.0 else 1.5
    if spec.get("C0_n") is not None:
        if Fa > 0 and not ("X0" in spec and "Y0" in spec):
            raise BadJob(f"bearing '{spec.get('name', '?')}': the static check of an axial load needs X0 and Y0 from the maker's table")
        fs = float(spec["C0_n"]) / max(Fr, float(spec.get("X0", 1.0)) * Fr + float(spec.get("Y0", 0.0)) * Fa)
    a1 = _A1[int(spec.get("reliability_pct", 90))]
    L10 = a1 * (float(spec["C_n"]) / P) ** p
    L10h = 1e6 * L10 / (60.0 * float(spec["rpm"]))
    req = float(spec["required_h"])
    return {"name": spec["name"], "P_n": P, "L10_Mrev": L10, "L10h": L10h, "required_h": req, "static_factor": fs, "static_factor_required": fs_need, "pass": bool(L10h >= req and (fs is None or fs >= fs_need)), "margin": L10h / req, "exponent": p, "a1": a1,
            "what": "ISO 281 basic rating life; the a_ISO modification (lubricant film, contamination) is not applied"}


def bolted_words(row, r, spec):
    """one row of bolted_joint with its numbers, for the working of a check"""
    lo, hi, fa = r["F_V_min_n"], r["F_V_max_n"], float(spec.get("axial_n", 0.0))
    return {"proof": f"tightening leaves up to {hi:.0f} N in the bolt and the load adds {r['F_S_n'] - hi:.0f} N, against {r['proof_load_n']:.0f} N it springs back from",
            "separation": f"at least {lo:.0f} N of clamping when new, and the load takes {(1 - r['phi']) * fa:.0f} N of it away",
            "slip": f"{max(r['F_K_n'], 0.0):.0f} N of clamping left, friction {float(spec.get('mu_slip', 0.15)):g}, against {abs(float(spec.get('shear_n', 0.0))):.0f} N sideways"}[row]


def fatigue_words(r):
    """the worst load of fatigue_check with its numbers, for the working of a check"""
    w = min(r["rows"], key=lambda q: q["safety_factor"])
    return f"; the stress swings {w['sigma_a']:.1f} MPa either way about a mean of {w['sigma_m']:.1f} MPa, against an endurance limit of {r['Se_mpa']:.1f} MPa" + (f"; counted for {w['cycles']:.3g} turns or pulls" if w["cycles"] else "")


def bolted_joint(spec):
    """simplified VDI 2230 / Shigley ch. 8 joint check for one bolt. spec: {name, d_mm, pitch_mm, grade_sp_mpa (proof), grade_sy_mpa, E_bolt_gpa, E_plate_gpa, grip_mm (clamped length), washer_d_mm (bearing diameter, default 1.5 d),
    torque_nm, K (nut factor, default 0.2), tightening_scatter (alpha_A, default 1.6 for a torque wrench), axial_n (working load per bolt), shear_n (transverse), mu_slip (default 0.15), interfaces,
    embedding_um (default 0), required: {proof_n: 1.0, separation_n: 1.0, slip_n: 1.3}}.
    Preload F_V = T / (K d) at the nominal, F_V,min = 2 / (1 + alpha_A) of it, F_V,max = alpha_A times it; bolt compliance d_S = L / (E A_s) (shank taken at the tensile stress area: conservative on stiffness), plate compliance from Shigley's 30 degree frusta (eq. 8-20, one from each face to mid-grip),
    load factor Phi = d_P / (d_S + d_P), bolt load F_S = F_V,max + Phi F_A, residual clamp F_K = F_V,min - F_Z - (1 - Phi) F_A (F_Z the embedding loss f_Z / (d_S + d_P)). Checks: F_S <= proof load (S_p A_s),
    F_K >= 0 (no separation), and slip: mu F_K interfaces >= shear. Not modelled: plate bearing and thread stripping, eccentric load, thermal change, the thread-root stress concentration, fatigue (use the fatigue stage)."""
    import math
    _pos(spec, "d_mm", "pitch_mm", "grip_mm", "grade_sp_mpa", "grade_sy_mpa", "E_bolt_gpa", "E_plate_gpa", "washer_d_mm", "torque_nm", "K", "tightening_scatter", "interfaces", "embedding_um", "mu_slip", zero_ok=("embedding_um", "mu_slip"))
    d, P = float(spec["d_mm"]), float(spec["pitch_mm"])
    As = math.pi / 4 * (d - 0.9382 * P) ** 2
    L = float(spec["grip_mm"])
    Eb, Ep = float(spec.get("E_bolt_gpa", 207.0)) * 1e3, float(spec.get("E_plate_gpa", 207.0)) * 1e3        # N/mm2
    D = float(spec.get("washer_d_mm", 1.5 * d))
    kb = Eb * As / L
    # Shigley eq. 8-20, 30 degree frustum of thickness t: k = 0.5774 pi E d / ln[(1.155 t + D - d)(D + d) / ((1.155 t + D + d)(D - d))]. The pressure cone widens from BOTH faces to the
    # middle of the grip, so the members are two frusta of t = L / 2 in series (11th ed. prob. 8-33, Oakland ch. 8 solutions: halves 4470 and 2159 MN/m in series give 1456, C = 0.263); one frustum over the whole grip
    # overstated the stiffness by more than half and so understated the bolt's share of the load
    t = L / 2.0
    km = 0.5774 * math.pi * Ep * d / math.log((1.155 * t + D - d) * (D + d) / ((1.155 * t + D + d) * (D - d))) / 2.0
    phi = kb / (kb + km)               # load factor: the share of an external axial load that goes into the bolt
    K = float(spec.get("K", 0.2))
    Fv = float(spec["torque_nm"]) * 1000.0 / (K * d)
    alpha = float(spec.get("tightening_scatter", 1.6))
    if alpha < 1.0 or D <= d:
        raise BadJob(f"bolted joint '{spec.get('name', '?')}': tightening_scatter is max / min preload (at least 1) and the washer is wider than the bolt")
    # alpha is max / min about the nominal, so the loosest bolt has 2 / (1 + alpha) of it (NASA-STD-5020B eqs. 3 to 5: minimum preload = (1 - scatter) nominal). The maximum is kept at alpha x nominal (conservative).
    Fv_min, Fv_max = Fv * 2.0 / (1.0 + alpha), Fv * alpha
    FA = float(spec.get("axial_n", 0.0))
    if not math.isfinite(FA):
        raise BadJob(f"bolted joint '{spec.get('name', '?')}': axial_n is not a finite number")
    FZ = float(spec.get("embedding_um", 0.0)) * 1e-3 / (1.0 / kb + 1.0 / km)
    FS = Fv_max + phi * FA
    proof = float(spec["grade_sp_mpa"]) * As
    FK = Fv_min - FZ - (1 - phi) * FA
    Q = abs(float(spec.get("shear_n", 0.0)))               # friction holds the same whichever way the load points
    slip = float(spec.get("mu_slip", 0.15)) * max(FK, 0.0) * int(spec.get("interfaces", 1))
    req = spec.get("required", {})
    for k in req:
        if k not in ("proof_n", "separation_n", "slip_n"):
            raise BadJob(f"bolted joint '{spec.get('name', '?')}': required key {k!r} is not proof_n, separation_n or slip_n")
        _factor({**req, "name": spec.get("name", "?")}, k, 1.0)
    rows = {"proof": {"value": proof / FS, "need": float(req.get("proof_n", 1.0))},
            "separation": {"value": (Fv_min - FZ) / ((1 - phi) * FA) if FA > 0 else math.inf, "need": float(req.get("separation_n", 1.0))},
            "slip": {"value": slip / Q if Q > 0 else math.inf, "need": float(req.get("slip_n", 1.3))}}
    for r in rows.values():
        r["pass"] = bool(r["value"] >= r["need"])
    return {"name": spec["name"], "A_s_mm2": As, "k_bolt_n_per_mm": kb, "k_members_n_per_mm": km, "phi": phi, "F_V_min_n": Fv_min, "F_V_max_n": Fv_max, "F_S_n": FS, "F_K_n": FK, "proof_load_n": proof,
            "rows": rows, "pass": all(r["pass"] for r in rows.values()), "what": "one bolt, simplified VDI 2230 / Shigley ch. 8: preload from torque, load factor, proof, separation and slip"}
