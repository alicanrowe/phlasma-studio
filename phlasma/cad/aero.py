"""Independent aerodynamic cross-check of a fixed-wing layout: a vortex-lattice solve and a semi-empirical build-up that do not
share a line of code with the hand sizing rules in the vehicle files.

  vortex lattice (AeroSandbox, MIT licence): lift-curve slope, neutral point of wing + tail, induced drag, trim at the cruise speed
  build-up (AeroSandbox AeroBuildup with NeuralFoil section polars, MIT): fuselage effect on the neutral point, CL max, stall speed, total L/D

Everything here is a physics estimate with a stated band, never a measurement. Run `validate()` before trusting a number from
`cross_check()`: it solves published reference cases (Prandtl lifting line, Helmbold, DATCOM swept wing, Abbott and von Doenhoff
section data) and reports how far the solver is from each.

Axes in and out are the vehicle files' (X nose, Y starboard, Z up, mm, deg, kg); AeroSandbox's own axes (X aft, metres) stay
inside this file. AeroSandbox, NeuralFoil and CasADi are optional: `available()` says whether they import, and the vehicle
judge skips the check (never fails it) where they do not. CasADi is LGPL-3.0 and is only imported, never copied or modified.
"""
import math

G = 9.81
RHO = 1.225
MU = 1.81e-5


def available():
    try:
        import aerosandbox  # noqa: F401
        return True
    except Exception:
        return False


def _asb():
    import aerosandbox as asb
    import aerosandbox.numpy as anp
    return asb, anp


def _naca4_airfoil(asb, camber, pos, thick, n=40):
    """closed NACA 4-digit section from its own formulae (the same family the vehicle's skin is lofted from)"""
    import numpy as np
    xs = 0.5 * (1 - np.cos(np.linspace(0, np.pi, n)))
    yt = 5 * thick * (0.2969 * np.sqrt(xs) - 0.1260 * xs - 0.3516 * xs ** 2 + 0.2843 * xs ** 3 - 0.1036 * xs ** 4)
    if camber and pos:
        yc = np.where(xs < pos, camber / pos ** 2 * (2 * pos * xs - xs ** 2), camber / (1 - pos) ** 2 * ((1 - 2 * pos) + 2 * pos * xs - xs ** 2))
        dy = np.where(xs < pos, 2 * camber / pos ** 2 * (pos - xs), 2 * camber / (1 - pos) ** 2 * (pos - xs))
    else:
        yc, dy = np.zeros_like(xs), np.zeros_like(xs)
    th = np.arctan(dy)
    xu, zu = xs - yt * np.sin(th), yc + yt * np.cos(th)
    xl, zl = xs + yt * np.sin(th), yc - yt * np.cos(th)
    coords = np.column_stack([np.concatenate([xu[::-1], xl[1:]]), np.concatenate([zu[::-1], zl[1:]])])
    return asb.Airfoil(name=f"naca4_{camber:.3f}_{thick:.3f}", coordinates=coords)


# ------------------------------------------------------------------------------------------------ the airplane
def build_airplane(wing_secs, tail_panels, fus_rows=None, wing_dx=0.0, cg_mm=(0.0, 0.0, 0.0), tail_root=(0.0, 0.0), tail_dihedral_deg=38.0,
                   tail_incidence_deg=0.0, carryover=False, ducts=None, duct_model="panel", name="aircraft"):
    """wing_secs: [dict(y, x_le, chord, z, thick, camber, twist)] root to tip, one half, vehicle axes, mm.
    tail_panels: [(along the panel mm, x of the leading edge mm, chord mm, thickness ratio)] one V-tail half.
    tail_root: (y, z) of the panel's origin. fus_rows: [(x, half width, height above chine, depth below chine, z of chine)].
    carryover: also lift across the hull (a root section at the centreline); off by default, as the judge's wing area leaves it out."""
    asb, _ = _asb()
    s0 = wing_secs[0]
    secs = list(wing_secs)
    if carryover:
        secs = [dict(s0, y=0.0)] + secs
    xs = []
    for s in secs:
        af = _naca4_airfoil(asb, s.get("camber", 0.02), s.get("camber_pos", 0.4), s.get("thick", 0.12))
        xs.append(asb.WingXSec(xyz_le=[-(s["x_le"] + wing_dx) / 1e3, s["y"] / 1e3, s.get("z", 0.0) / 1e3], chord=s["chord"] / 1e3,
                               twist=s.get("twist", 0.0), airfoil=af))
    wing = asb.Wing(name="wing", symmetric=True, xsecs=xs)
    a = math.radians(tail_dihedral_deg)
    ty, tz = tail_root
    txs = []
    for s, xl, ch, th in tail_panels:
        txs.append(asb.WingXSec(xyz_le=[-xl / 1e3, (ty + s * math.sin(a)) / 1e3, (tz + s * math.cos(a)) / 1e3], chord=ch / 1e3,
                                twist=tail_incidence_deg, airfoil=_naca4_airfoil(asb, 0.0, 0.0, th)))
    tail = asb.Wing(name="vtail", symmetric=True, xsecs=txs)
    fus = []
    if fus_rows:
        xs_ = [asb.FuselageXSec(xyz_c=[-x / 1e3, 0.0, zc / 1e3], radius=max(math.sqrt(max(hw, 0.5) * (up + dn + 1.0) / 2.0), 1.0) / 1e3)
               for x, hw, up, dn, zc in sorted(fus_rows, key=lambda r: -r[0])]
        fus = [asb.Fuselage(name="hull", xsecs=xs_)]
    # tilt ducts at cruise (axis along the flow): ducts = [(x, y, z, outer radius, length)] mm. A duct is a short ring wing. "panel": its
    # horizontal projection as a flat panel of span 2 r and chord = length in the lattice (a lower estimate of a ring wing's normal force);
    # "body": a cylinder of that radius and length in the build-up (slender-body normal force, a lower estimate still for a short ring).
    extra_w, extra_f = [], []
    for k_, (dx_, dy_, dz_, r_, l_) in enumerate(ducts or []):
        if duct_model == "panel":
            fl = _naca4_airfoil(asb, 0.0, 0.0, 0.08)
            extra_w.append(asb.Wing(name=f"duct{k_}", symmetric=False, xsecs=[
                asb.WingXSec(xyz_le=[-(dx_ + l_ / 2) / 1e3, (dy_ - r_) / 1e3, dz_ / 1e3], chord=l_ / 1e3, airfoil=fl),
                asb.WingXSec(xyz_le=[-(dx_ + l_ / 2) / 1e3, (dy_ + r_) / 1e3, dz_ / 1e3], chord=l_ / 1e3, airfoil=fl)]))
        else:
            extra_f.append(asb.Fuselage(name=f"duct{k_}", xsecs=[asb.FuselageXSec(xyz_c=[-(dx_ + l_ / 2) / 1e3, dy_ / 1e3, dz_ / 1e3], radius=r_ / 1e3),
                                                                 asb.FuselageXSec(xyz_c=[-(dx_ - l_ / 2) / 1e3, dy_ / 1e3, dz_ / 1e3], radius=r_ / 1e3)]))
    ref = wing.area()
    return asb.Airplane(name=name, wings=[wing, tail] + extra_w, fuselages=fus + extra_f, xyz_ref=[-cg_mm[0] / 1e3, 0.0, cg_mm[2] / 1e3],
                        s_ref=ref, c_ref=wing.mean_aerodynamic_chord(), b_ref=wing.span())


# ------------------------------------------------------------------------------------------------ solvers
def _vlm(ap, op, spanwise=10, chordwise=8):
    asb, _ = _asb()
    return asb.VortexLatticeMethod(airplane=ap, op_point=op, spanwise_resolution=spanwise, chordwise_resolution=chordwise).run()


def _derivs(ap, v, alpha=2.0, d=0.5):
    """central differences of the VLM about alpha; CL, CD, Cm (about xyz_ref) and the slopes per radian"""
    asb, _ = _asb()
    r = {}
    for k, al in (("lo", alpha - d), ("mid", alpha), ("hi", alpha + d)):
        r[k] = _vlm(ap, asb.OperatingPoint(velocity=v, alpha=al, atmosphere=asb.Atmosphere(altitude=0)))
    dr = math.radians(2 * d)
    return {"CL": r["mid"]["CL"], "CD": r["mid"]["CD"], "Cm": r["mid"]["Cm"], "CLa": (r["hi"]["CL"] - r["lo"]["CL"]) / dr,
            "Cma": (r["hi"]["Cm"] - r["lo"]["Cm"]) / dr}


def neutral_point(ap, v=24.0):
    """x of the neutral point (vehicle axes, mm) and the static margin about xyz_ref, in mean chords, from the lattice"""
    d = _derivs(ap, v)
    c, xref = float(ap.c_ref), float(ap.xyz_ref[0])
    # in AeroSandbox axes x runs aft; Cm_alpha / CL_alpha is the (negative) distance of the neutral point aft of the reference, in chords
    h = -d["Cma"] / d["CLa"]                          # fraction of the chord the neutral point sits aft of the reference point
    x_np_asb = xref + h * c
    return {"np_x_mm": -x_np_asb * 1e3, "static_margin": float(h), "CLa_per_rad": float(d["CLa"]), "mac_mm": c * 1e3}


def trim(make, v, mass_kg, flap_chord_fraction=0.34, viscous_factor=0.8):
    """level flight at speed v: solve alpha and the V-tail's incidence for CL = W/qS and Cm = 0 about the reference point (the centre
    of mass). `make(incidence_deg)` returns the airplane. The lattice has no hinged surfaces, so the whole tail is turned and the
    equivalent ruddervator deflection is that incidence over the flap effectiveness (thin-airfoil theory for a flap of
    `flap_chord_fraction` of the chord, times `viscous_factor`, the usual DATCOM-style reduction)."""
    asb, _ = _asb()
    import numpy as np
    atm = asb.Atmosphere(altitude=0)
    q = 0.5 * float(atm.density()) * v ** 2
    ap0 = make(0.0)
    cl_t = mass_kg * G / (q * float(ap0.s_ref))

    def run(alpha, inc):
        return _vlm(make(inc), asb.OperatingPoint(velocity=v, alpha=alpha, atmosphere=atm))
    r0, ra, rd = run(0.0, 0.0), run(1.0, 0.0), run(0.0, 1.0)             # linear in both: three runs give the gradients
    A = np.array([[ra["CL"] - r0["CL"], rd["CL"] - r0["CL"]], [ra["Cm"] - r0["Cm"], rd["Cm"] - r0["Cm"]]])
    b = np.array([cl_t - r0["CL"], 0.0 - r0["Cm"]])
    x0 = np.clip(np.linalg.solve(A, b), [-5.0, -30.0], [14.0, 30.0])

    def resid(x):
        r = run(float(x[0]), float(x[1]))
        return [10.0 * (float(r["CL"]) - cl_t), 10.0 * float(r["Cm"])]
    from scipy.optimize import least_squares
    sol = least_squares(resid, x0, bounds=([-5.0, -30.0], [14.0, 30.0]), xtol=1e-6, ftol=1e-8, diff_step=1e-2, max_nfev=40)
    alpha, inc = sol.x
    rt = run(float(alpha), float(inc))
    # the lattice is close to linear in both unknowns: if the bounded search stopped short, finish with Newton steps on the
    # gradients already in hand
    for _ in range(6):
        e = np.array([float(rt["CL"]) - cl_t, float(rt["Cm"])])
        if abs(e[0]) < 0.002 and abs(e[1]) < 0.002:
            break
        alpha, inc = np.clip(np.array([alpha, inc]) - np.linalg.solve(A, e), [-5.0, -30.0], [14.0, 30.0])
        rt = run(float(alpha), float(inc))
    found = abs(float(rt["CL"]) - cl_t) < 0.005 and abs(float(rt["Cm"])) < 0.005
    th = math.acos(2 * (1 - flap_chord_fraction) - 1)
    tau = viscous_factor * (1 - (th - math.sin(th)) / math.pi)
    return {"found": bool(found), "alpha_deg": float(alpha), "tail_incidence_deg": float(inc), "ruddervator_deg": float(inc) / tau, "flap_effectiveness": tau,
            "CL": float(rt["CL"]), "CL_target": float(cl_t), "CDi": float(rt["CD"]), "Cm": float(rt["Cm"]), "dynamic_pressure_pa": q}


def buildup(ap, v, alphas=None):
    """AeroBuildup sweep (lifting surfaces, fuselage slender-body term, NeuralFoil section polars with stall): CL, CD, Cm vs alpha"""
    asb, anp = _asb()
    import numpy as np
    alphas = np.arange(-4, 21, 2.0) if alphas is None else np.asarray(alphas, float)
    atm = asb.Atmosphere(altitude=0)
    out = {"alpha": [], "CL": [], "CD": [], "Cm": []}
    for al in alphas:
        r = asb.AeroBuildup(airplane=ap, op_point=asb.OperatingPoint(velocity=v, alpha=float(al), atmosphere=atm)).run()
        for k in ("CL", "CD", "Cm"):
            out[k].append(float(np.ravel(r[k])[0]))
        out["alpha"].append(float(al))
    return out


# ------------------------------------------------------------------------------------------------ the cross-check
def cross_check(wing_secs, tail_panels, fus_rows, cg_mm, mass_kg, v_ms=24.0, wing_dx=0.0, tail_root=(0.0, 0.0), ref_area_m2=None, hand=None):
    """everything the judge wants from the independent solvers, in the vehicle files' units. `hand` is the hand-rule numbers
    to set beside them: dict(np_x_mm, static_margin, stall_ms, lift_to_drag, cd_induced). The build-up's L/D leaves out the fan ducts, forks, gear and antennas the hand
    drag build-up counts, so it is a ceiling, not a match."""
    asb, _ = _asb()
    import numpy as np
    ap_s = build_airplane(wing_secs, tail_panels, None, wing_dx, cg_mm, tail_root)             # lifting surfaces only: the lattice
    ap_f = build_airplane(wing_secs, tail_panels, fus_rows, wing_dx, cg_mm, tail_root)         # with the hull: the build-up
    npt = neutral_point(ap_s, v_ms)
    wing_only = asb.Airplane(name="w", wings=[ap_s.wings[0]], xyz_ref=ap_s.xyz_ref, s_ref=ap_s.s_ref, c_ref=ap_s.c_ref, b_ref=ap_s.b_ref)
    np_w = neutral_point(wing_only, v_ms)
    tr = trim(lambda inc: build_airplane(wing_secs, tail_panels, None, wing_dx, cg_mm, tail_root, tail_incidence_deg=inc), v_ms, mass_kg)
    s_ref, mac, span = float(ap_s.s_ref), float(ap_s.c_ref), float(ap_s.b_ref)
    # build-up with the hull: neutral point from the pitching-moment slope, CL max from the viscous sweep, drag at the trim lift
    def cma_cla(a_):
        r = [asb.AeroBuildup(airplane=a_, op_point=asb.OperatingPoint(velocity=v_ms, alpha=al_, atmosphere=asb.Atmosphere(altitude=0))).run() for al_ in (1.5, 2.5)]
        dr = math.radians(1.0)
        return float(np.ravel((r[1]["Cm"] - r[0]["Cm"]) / dr)[0]), float(np.ravel((r[1]["CL"] - r[0]["CL"]) / dr)[0])
    cma_f, cla_f = cma_cla(ap_f)
    cma_s, cla_s = cma_cla(ap_s)
    hull_shift_mac = (-cma_f / cla_f) - (-cma_s / cla_s)                  # what the hull does to the margin, in chords (negative = less stable)
    sweep = buildup(ap_f, v_ms)
    # where the centre of mass would sit for a lattice margin of 0.12 mac with the hull counted (vehicle x, mm)
    h_now = npt["static_margin"] + hull_shift_mac
    cg_for_012 = cg_mm[0] - (h_now - 0.12) * mac * 1e3
    al, cl, cd, cm = (np.array(sweep[k]) for k in ("alpha", "CL", "CD", "Cm"))
    i2 = int(np.argmin(abs(al - 2.0)))
    cla = (cl[i2 + 1] - cl[i2 - 1]) / math.radians(al[i2 + 1] - al[i2 - 1])
    cma = (cm[i2 + 1] - cm[i2 - 1]) / math.radians(al[i2 + 1] - al[i2 - 1])
    h_bu = -cma / cla
    # the hull and the wing's own stall: CL max of the whole aircraft with the tail trimmed out is read off the sweep
    k = int(np.argmax(cl))
    clmax = float(cl[k])
    stall_ms = math.sqrt(2 * mass_kg * G / (RHO * s_ref * clmax))
    # level-flight drag from the build-up at the lift the weight needs (interpolated), tail trim drag left in
    cl_need = tr["CL_target"]
    cd_lvl = float(np.interp(cl_need, cl[: k + 1], cd[: k + 1]))
    ld = cl_need / cd_lvl
    out = {
        "solvers": {"lattice": f"AeroSandbox VortexLatticeMethod {asb.__version__}", "buildup": f"AeroSandbox AeroBuildup {asb.__version__} with NeuralFoil section polars"},
        "speed_ms": v_ms, "mass_kg": round(mass_kg, 2), "ref_area_m2": round(s_ref, 3), "mac_mm": round(mac * 1e3, 1), "span_mm": round(span * 1e3, 0),
        "wing_aspect_ratio": round(span ** 2 / s_ref, 2),
        "lattice": {"neutral_point_x_mm": round(npt["np_x_mm"], 1), "static_margin_mac": round(npt["static_margin"], 3),
                    "neutral_point_with_hull_x_mm": round(-(-cg_mm[0] / 1e3 + (npt["static_margin"] + hull_shift_mac) * mac) * 1e3, 1),
                    "static_margin_with_hull_mac": round(npt["static_margin"] + hull_shift_mac, 3), "hull_shift_mac": round(hull_shift_mac, 3),
                    "wing_only_neutral_point_x_mm": round(np_w["np_x_mm"], 1), "lift_curve_slope_per_rad": round(npt["CLa_per_rad"], 3),
                    "wing_only_lift_curve_slope_per_rad": round(np_w["CLa_per_rad"], 3)},
        "buildup": {"static_margin_mac": round(float(h_bu), 3), "neutral_point_x_mm": round(-(-cg_mm[0] / 1e3 + h_bu * mac) * 1e3, 1),
                    "cl_max": round(clmax, 3), "alpha_at_cl_max_deg": float(al[k]), "stall_ms": round(stall_ms, 1)},
        "centre_of_mass_for_margin_0p12_x_mm": round(float(cg_for_012), 1),
        "trim": {"found": tr["found"], "alpha_deg": round(tr["alpha_deg"], 2), "CL_target": round(tr["CL_target"], 3), "tail_incidence_deg": round(tr["tail_incidence_deg"], 2),
                 "ruddervator_deg": round(tr["ruddervator_deg"], 1), "flap_effectiveness_assumed": round(tr["flap_effectiveness"], 2), "CL": round(tr["CL"], 3),
                 "induced_drag_coefficient": round(tr["CDi"], 4), "residual_pitching_moment": round(tr["Cm"], 5),
                 "dynamic_pressure_pa": round(tr["dynamic_pressure_pa"], 1)},
        "cruise": {"lift_to_drag": round(float(ld), 1), "drag_n": round(float(cd_lvl * tr["dynamic_pressure_pa"] * s_ref), 1), "CD": round(cd_lvl, 4)},
    }
    if hand:
        out["against_hand_rules"] = {
            "neutral_point_x_mm": {"hand": hand.get("np_x_mm"), "lattice_with_hull": out["lattice"]["neutral_point_with_hull_x_mm"]},
            "static_margin_mac": {"hand": hand.get("static_margin"), "lattice_with_hull": out["lattice"]["static_margin_with_hull_mac"], "buildup": out["buildup"]["static_margin_mac"]},
            "stall_ms": {"hand": hand.get("stall_ms"), "buildup": out["buildup"]["stall_ms"]},
            "induced_drag_coefficient": {"hand": hand.get("cd_induced"), "lattice_trimmed": out["trim"]["induced_drag_coefficient"]},
            "lift_to_drag": {"hand_with_ducts_and_excrescence": hand.get("lift_to_drag"), "buildup_clean_airframe": out["cruise"]["lift_to_drag"]}}
    return out


# ------------------------------------------------------------------------------------------------ validation on published cases
def validate():
    """solve published reference cases and report the error of the solver against each. Each row: name, source, published, solver, error %, limit %."""
    asb, _ = _asb()
    import numpy as np
    rows = []
    atm = asb.Atmosphere(altitude=0)

    def flat_wing(ar, taper=1.0, sweep_deg=0.0, n=14):
        b = 1.0
        cr = 2 * b / (ar * (1 + taper))
        ys = np.linspace(0, b / 2, n)
        secs = []
        for y in ys:
            c = cr * (1 - (1 - taper) * y / (b / 2))
            xle = y * math.tan(math.radians(sweep_deg)) + 0.25 * cr - 0.25 * c
            secs.append(asb.WingXSec(xyz_le=[xle, y, 0], chord=c, airfoil=asb.Airfoil("naca0001")))
        return asb.Airplane(wings=[asb.Wing(symmetric=True, xsecs=secs)], s_ref=0, c_ref=1, b_ref=b)

    def solve(ap, alpha=3.0):
        w = ap.wings[0]
        ap2 = asb.Airplane(wings=ap.wings, s_ref=w.area(), c_ref=w.mean_aerodynamic_chord(), b_ref=w.span())
        r1 = _vlm(ap2, asb.OperatingPoint(velocity=30, alpha=alpha + 0.5, atmosphere=atm), 14, 10)
        r0 = _vlm(ap2, asb.OperatingPoint(velocity=30, alpha=alpha - 0.5, atmosphere=atm), 14, 10)
        rm = _vlm(ap2, asb.OperatingPoint(velocity=30, alpha=alpha, atmosphere=atm), 14, 10)
        return (r1["CL"] - r0["CL"]) / math.radians(1.0), rm, w

    def add(name, source, published, solver, limit_pct, unit):
        err = 100.0 * (solver - published) / published
        rows.append({"name": name, "source": source, "published": round(published, 4), "solver": round(float(solver), 4), "unit": unit,
                     "error_pct": round(float(err), 2), "limit_pct": limit_pct, "pass": bool(abs(err) <= limit_pct)})

    # 1. elliptic wing: Prandtl's lifting line gives CL_alpha = 2 pi AR / (AR + 2) and CDi = CL^2 / (pi AR) exactly
    ar = 8.0
    b = 1.0
    cr = 4 * b / (math.pi * ar)
    secs = []
    for t in np.linspace(0, 1, 25)[:-1]:
        y = t * b / 2
        c = cr * math.sqrt(1 - t ** 2)
        secs.append(asb.WingXSec(xyz_le=[0.25 * cr - 0.25 * c, y, 0], chord=c, airfoil=asb.Airfoil("naca0001")))
    secs.append(asb.WingXSec(xyz_le=[0.25 * cr - 0.25 * 0.02 * cr, b / 2, 0], chord=0.02 * cr, airfoil=asb.Airfoil("naca0001")))
    ap = asb.Airplane(wings=[asb.Wing(symmetric=True, xsecs=secs)])
    cla, rm, w = solve(ap)
    ar_true = w.span() ** 2 / w.area()
    add("Elliptic wing AR 8: lift-curve slope", "Prandtl lifting-line theory, CLa = 2 pi AR / (AR + 2)", 2 * math.pi * ar_true / (ar_true + 2), cla, 8.0, "per rad")
    ap_b = asb.Airplane(wings=ap.wings, s_ref=w.area(), c_ref=w.mean_aerodynamic_chord(), b_ref=w.span())
    r4 = _vlm(ap_b, asb.OperatingPoint(velocity=30, alpha=3.0, atmosphere=atm), 14, 10)
    add("Elliptic wing AR 8: induced drag", "Prandtl, CDi = CL^2 / (pi AR)", r4["CL"] ** 2 / (math.pi * ar_true), r4["CD"], 5.0, "CDi at the lattice's own CL")
    # 2. rectangular AR 6: Helmbold's formula, the empirical fit the handbooks print for straight wings
    ap = flat_wing(6.0)
    cla, _, w = solve(ap)
    a_ = w.span() ** 2 / w.area()
    add("Rectangular wing AR 6: lift-curve slope", "Helmbold, CLa = 2 pi AR / (2 + sqrt(4 + AR^2)) (Raymer, Aircraft Design)", 2 * math.pi * a_ / (2 + math.sqrt(4 + a_ ** 2)), cla, 8.0, "per rad")
    # 3. swept tapered wing AR 6, taper 0.4, 30 deg quarter-chord sweep: DATCOM / Raymer sweep form of the same slope
    ar_, tp, sw = 6.0, 0.4, 30.0
    cr = 2 * 1.0 / (ar_ * (1 + tp))
    secs = []
    for t in np.linspace(0, 1, 14):
        y = t * 0.5
        c = cr * (1 - (1 - tp) * t)
        xq = y * math.tan(math.radians(sw))
        secs.append(asb.WingXSec(xyz_le=[xq + 0.25 * cr - 0.25 * c, y, 0], chord=c, airfoil=asb.Airfoil("naca0001")))
    ap = asb.Airplane(wings=[asb.Wing(symmetric=True, xsecs=secs)])
    cla, _, w = solve(ap)
    a_ = w.span() ** 2 / w.area()
    pub = 2 * math.pi * a_ / (2 + math.sqrt(4 + a_ ** 2 * (1 + math.tan(math.radians(sw)) ** 2)))
    add("Swept tapered wing AR 6, 30 deg: lift-curve slope", "Raymer Aircraft Design eq. 12.6 (DATCOM), incompressible, half-chord sweep used from the quarter-chord line", pub, cla, 8.0, "per rad")
    # 4. section data: NACA 2412 at Re 3e6, Abbott and von Doenhoff, Theory of Wing Sections, section CL max about 1.67 (smooth)
    af = asb.Airfoil("naca2412")
    import numpy as np_
    al = np_.arange(8, 20.1, 1.0)
    cl = af.get_aero_from_neuralfoil(alpha=al, Re=3e6, mach=0.0)["CL"]
    add("NACA 2412 section CL max, Re 3e6", "Abbott and von Doenhoff, Theory of Wing Sections (1959), smooth section", 1.67, float(np_.max(cl)), 10.0, "")
    return {"solver": f"AeroSandbox {asb.__version__} (MIT)", "cases": rows, "all_pass": all(r["pass"] for r in rows), "worst_error_pct": max(abs(r["error_pct"]) for r in rows)}


def validation_record():
    """the stored result of `python3 -m phlasma.cad.aero` (run it again after changing the solver or its version)"""
    import json
    import os
    p = os.path.join(os.path.dirname(__file__), "aero_validation.json")
    return json.load(open(p)) if os.path.exists(p) else {"cases": [], "all_pass": False, "note": "not run: python3 -m phlasma.cad.aero"}


if __name__ == "__main__":
    import json
    import os
    r = validate()
    json.dump(r, open(os.path.join(os.path.dirname(__file__), "aero_validation.json"), "w"), indent=1)
    for c in r["cases"]:
        print(("PASS " if c["pass"] else "FAIL "), c["name"], "published", c["published"], "solver", c["solver"], f"({c['error_pct']:+.1f} %, limit {c['limit_pct']} %)")


def duct_effect(wing_secs, tail_panels, fus_rows, ducts, cg_mm, wing_dx=0.0, tail_root=(0.0, 0.0), v_ms=24.0):
    """neutral point of the aircraft without and with the tilt ducts standing in the cruise flow, as a band: the lattice with each duct
    as a flat panel of its span and length (panel), and the build-up with each duct as a cylinder (body). Hull effect included in all.
    Vehicle axes, mm. Positive margin = neutral point aft of the centre of mass."""
    asb, _ = _asb()
    import numpy as np

    def margin_lattice(ducts_, model):
        ap = build_airplane(wing_secs, tail_panels, None, wing_dx, cg_mm, tail_root, ducts=ducts_, duct_model=model)
        return neutral_point(ap, v_ms)

    def cma_cla(ap):
        r = [asb.AeroBuildup(airplane=ap, op_point=asb.OperatingPoint(velocity=v_ms, alpha=al_, atmosphere=asb.Atmosphere(altitude=0))).run() for al_ in (1.5, 2.5)]
        dr = math.radians(1.0)
        return float(np.ravel((r[1]["Cm"] - r[0]["Cm"]) / dr)[0]), float(np.ravel((r[1]["CL"] - r[0]["CL"]) / dr)[0])
    base = margin_lattice(None, "panel")
    hull_a = build_airplane(wing_secs, tail_panels, fus_rows, wing_dx, cg_mm, tail_root)
    hull_s = build_airplane(wing_secs, tail_panels, None, wing_dx, cg_mm, tail_root)
    mac = base["mac_mm"] / 1e3
    cf, lf = cma_cla(hull_a)
    cs, ls = cma_cla(hull_s)
    hull = (-cf / lf) - (-cs / ls)
    pan = margin_lattice(ducts, "panel")
    body = build_airplane(wing_secs, tail_panels, fus_rows, wing_dx, cg_mm, tail_root, ducts=ducts, duct_model="body")
    cb, lb = cma_cla(body)
    body_shift = (-cb / lb) - (-cf / lf)                                    # what the cylinders add on top of wing, tail and hull
    x_np = lambda h: round(-(-cg_mm[0] / 1e3 + h * mac) * 1e3, 1)
    h0 = base["static_margin"] + hull
    h_pan = pan["static_margin"] + hull
    h_body = h0 + body_shift
    return {"without_ducts": {"static_margin_mac": round(h0, 3), "neutral_point_x_mm": x_np(h0)},
            "with_ducts_panel_model": {"static_margin_mac": round(h_pan, 3), "neutral_point_x_mm": x_np(h_pan)},
            "with_ducts_cylinder_model": {"static_margin_mac": round(h_body, 3), "neutral_point_x_mm": x_np(h_body)},
            "mac_mm": round(mac * 1e3, 1), "assumed": "ring-wing normal force of a short duct is bracketed, not solved; no inflow or thrust effects"}
