"""Finite-element runs of the airframe's key load paths, as judge checks that write real numbers into the evidence record.

Each member is rebuilt in OpenCascade (build123d) with the same section the hand calculation in structures.py assumes, then
meshed with gmsh and solved with scikit-fem (phlasma/cad/fea.py). The loads are the hand calculation's loads, so a margin here
and the margin in structures.py differ only in the mechanics: the FEA sees the real section, the local stress at the wall
and the shear in the web, and the hand calculation sees beam theory. Both numbers go in the record.

  tube_member(...)      a hollow elliptical member clamped at one end: fan fork prong, gear leaf, strut, leg link
  wing_spar_root(...)   the wing root spar as an I-section (carbon caps, carbon-fabric web) over the inboard 400 mm, with the
                        pull-up lift, the fan inertia and the outboard wing applied as statically equivalent end loads
Not covered, and the record says so: buckling of the thin skins, joints and bolt bearing, fatigue, torsion of the wing from
the lift sitting behind the spar, the mass of the wing skin helping relieve the root. The solve is linear elastic."""
import math

import numpy as np

from phlasma.cad import fea, structures

G = 9.80665
_CACHE = {}
DEFER = False        # the sizing loops run the judge many times; they set this so the finite-element runs happen once, on the final design


def _h_for(wall):
    return float(min(3.0, max(2.0, 1.6 * wall + 0.4)))


def tube_member(force_n, length_mm, half_width_mm, half_height_mm, wall_mm, material="aluminium_printed", load_factor=1.5, label=""):
    """the finite-element twin of structures.cantilever_tube: same section, same load (times the 1.5 ultimate factor)"""
    key = ("tube", round(force_n, 2), round(length_mm, 1), round(half_width_mm, 2), round(half_height_mm, 2), wall_mm, material, load_factor)
    if key in _CACHE:
        return dict(_CACHE[key], label=label)
    hand = structures.cantilever_tube(force_n, length_mm, half_width_mm, half_height_mm, wall_mm, material, load_factor)
    solid = fea.hollow_ellipse_beam(length_mm, half_width_mm, half_height_mm, wall_mm)
    f_ult = force_n * load_factor * structures.ULTIMATE
    r = fea.solve(solid, material, end_force=(0.0, 0.0, f_ult), h_max=_h_for(wall_mm), section_h=2 * half_height_mm)
    defl_limit = r["max_deflection_mm"] / structures.ULTIMATE        # linear: the limit-load deflection
    out = {"method": "finite element, quadratic tetrahedra", "label": label, "ultimate_force_n": round(f_ult, 1), "arm_mm": round(length_mm, 1),
           "peak_vm_mpa": r["peak_vm_mpa"], "allow_mpa": r["allow_mpa"], "margin": r["margin"],
           "tip_deflection_mm": round(defl_limit, 2), "hand_calc_margin": hand["margin"], "hand_calc_stress_mpa": hand["stress_mpa"],
           "hand_calc_tip_deflection_mm": hand["tip_deflection_mm"], "section_mm": hand["section_mm"], "material": material,
           "mesh": r["mesh"], "clamp_zone_mm": r["clamp_zone_mm"]}
    _CACHE[key] = out
    return out


def _worst(d):
    return min(d.values(), key=lambda r: r["margin"])


# ------------------------------------------------------------------------------------------------ wing spar
def _i_beam(x0, x1, h0, h1, cap_w, cap_t, web_t):
    """tapered I-section along +X from x0 (height h0) to x1 (height h1); caps in Y, web at y = 0. Outer height is h."""
    from build123d import Solid, Wire, Vector

    def prof(x, h):
        hw, ht = cap_w / 2.0, web_t / 2.0
        z = h / 2.0
        pts = [(-hw, -z), (hw, -z), (hw, -z + cap_t), (ht, -z + cap_t), (ht, z - cap_t), (hw, z - cap_t), (hw, z), (-hw, z), (-hw, z - cap_t),
               (-ht, z - cap_t), (-ht, -z + cap_t), (-hw, -z + cap_t)]
        return Wire.make_polygon([Vector(x, py, pz) for py, pz in pts], close=True)
    return Solid.make_loft([prof(x0, h0), prof(x1, h1)], ruled=True)


def wing_spar_root(mtow_kg, semi_mm, secs, cap_w, cap_t, web_t, fans, n_limit=3.8, seg_mm=400.0, hole_to_root_mm=None):
    """wing root spar under an n-g pull-up.
      secs     the wing's sections (y, chord, thick) as tern.wing_secs gives them
      fans     [(y_mm, kg)] masses hung on one half wing: they act at n g downward at their span station
    Lift on a half wing is n times half the take-off weight, spread along the span as the mean of the chord and an
    elliptical distribution (a Schrenk estimate). Only the part from the root section out loads the spar; the part
    inboard goes straight into the hull. The model is the inboard seg_mm of the spar; the outboard wing is replaced by its
    statically equivalent shear and moment on the end face. Loads are ultimate (n_limit times 1.5)."""
    y0 = float(secs[0]["y"])
    ys = np.array([s["y"] for s in secs], float)
    ch = np.array([s["chord"] for s in secs], float)
    th = np.array([s["thick"] for s in secs], float)
    chord = lambda y: float(np.interp(y, ys, ch))
    height = lambda y: float(np.interp(y, ys, ch * th))
    key = ("wing", round(mtow_kg, 2), round(semi_mm, 1), tuple((round(s["y"], 1), round(s["chord"], 1), s["thick"]) for s in secs), cap_w, cap_t, web_t,
           tuple((round(a, 1), round(b, 3)) for a, b in fans), n_limit, seg_mm)
    if key in _CACHE:
        return _CACHE[key]
    f_ult = n_limit * structures.ULTIMATE * G
    # lift per mm of span on one half wing, y from 0 (centreline) to semi
    yy = np.linspace(0.0, semi_mm, 2001)
    c_here = np.array([chord(max(y, y0)) for y in yy])
    c_mean = np.trapezoid(c_here, yy) / semi_mm
    c_ell = (4.0 / math.pi) * c_mean * np.sqrt(np.clip(1.0 - (yy / semi_mm) ** 2, 0.0, None))
    q = 0.5 * (c_here + c_ell)
    q = q / np.trapezoid(q, yy) * (mtow_kg / 2.0) * f_ult                 # N per mm, ultimate
    centre = float(np.trapezoid(q * yy, yy) / np.trapezoid(q, yy)) / semi_mm
    y_end = y0 + seg_mm
    L = seg_mm
    out_mask = yy >= y_end
    v_lift_out = float(np.trapezoid(q[out_mask], yy[out_mask]))
    m_lift_out = float(np.trapezoid(q[out_mask] * (yy[out_mask] - y_end), yy[out_mask]))
    v_in = v_lift_out
    m_up = m_lift_out
    inside = []
    for (yf, kg) in fans:
        w = kg * f_ult
        if yf >= y_end:
            v_in -= w
            m_up -= w * (yf - y_end)
        else:
            inside.append((yf, w))
    # the lift between the root section and the end face, as point loads along the web mid-height, and the fans as point loads
    h_mesh = 2.5
    pts = []
    sp = 3.5 * h_mesh
    for xs in np.arange(sp / 2.0, L, sp):
        y = y0 + xs
        m_ = (yy >= y - sp / 2) & (yy < y + sp / 2)
        pts.append((xs, 0.0, 0.0, (0.0, 0.0, float(np.trapezoid(q[m_], yy[m_])) if m_.sum() > 1 else float(q[np.searchsorted(yy, y)] * sp))))
    for (yf, w) in inside:
        pts.append((yf - y0, 0.0, 0.0, (0.0, 0.0, -w)))
    h0, h1 = height(y0), height(y_end)
    solid = _i_beam(0.0, L, h0, h1, cap_w, cap_t, web_t)
    e_cap, e_web = fea.MATERIALS["carbon_ud_cap"]["e_mpa"], fea.MATERIALS["carbon_fabric_web"]["e_mpa"]
    hx = lambda x: h0 + (h1 - h0) * np.clip(x / L, 0.0, 1.0)
    is_cap = lambda x, y, z: (np.abs(z) > hx(x) / 2.0 - cap_t - 1e-6)
    scale = lambda x, y, z: np.where(is_cap(x, y, z), 1.0, e_web / e_cap)
    zones = lambda x, y, z: np.where(is_cap(x, y, z), "cap", "web")
    # the moment gradient to carry the peak from the clamp-side limit back to the root: M(x) is not linear here, so take it from statics
    x_cl = 0.5 * h0

    def moment_at(x):
        y = y0 + x
        m = m_up + v_in * (y_end - y)
        sel = (yy >= y) & (yy < y_end)
        m += float(np.trapezoid(q[sel] * (yy[sel] - y), yy[sel]))
        for (yf, w) in inside:
            if yf > y:
                m -= w * (yf - y)
        return m
    grad = moment_at(0.0) / moment_at(x_cl)
    r = fea.solve(solid, "carbon_ud_cap", end_force=(0.0, 0.0, v_in), end_moment=-m_up, point_loads=pts, h_max=h_mesh, section_h=h0, moment_gradient=float(grad),
                  scale_fn=scale, zones=zones, axis_len=L)
    # a beam-theory integration of the whole span with the same loads and the real section stiffness: the tip deflection at limit load
    xs_all = np.linspace(y0, semi_mm, 400)
    hh = np.array([height(y) for y in xs_all])
    ec, ew = e_cap, e_web
    ei = ec * 2 * cap_w * cap_t * ((hh - cap_t) / 2.0) ** 2 + ew * web_t * (hh - 2 * cap_t) ** 3 / 12.0 + ec * 2 * cap_w * cap_t ** 3 / 12.0
    mm_ = np.array([moment_at_full(y, yy, q, fans, semi_mm) for y in xs_all])
    curv = -mm_ / ei                                            # up-load makes the tip rise: sign flipped to read as deflection up
    slope = np.concatenate([[0.0], np.cumsum(0.5 * (curv[1:] + curv[:-1]) * np.diff(xs_all))])
    defl = np.concatenate([[0.0], np.cumsum(0.5 * (slope[1:] + slope[:-1]) * np.diff(xs_all))])
    tip_limit = abs(float(defl[-1])) / structures.ULTIMATE
    cap_peak = r["zones_peak_vm_mpa"].get("cap")
    web_peak = r["zones_peak_vm_mpa"].get("web")
    cap_allow, web_allow = fea.MATERIALS["carbon_ud_cap"]["allow_mpa"], fea.MATERIALS["carbon_fabric_web"]["allow_mpa"]
    cap_margin = round(cap_allow / cap_peak, 2) if cap_peak else None
    web_margin = round(web_allow / web_peak, 2) if web_peak else None
    hand_hung = sum(k for _, k in fans)
    hand = structures.wing_root(mtow_kg, semi_mm, chord(y0), height(y0) / chord(y0), cap_w, cap_t, relief_kg=hand_hung)
    margins = [m for m in (cap_margin, web_margin) if m]
    out = {"method": "finite element, quadratic tetrahedra, I-section spar root with a statically equivalent outboard wing", "margin": min(margins),
           "cap_peak_vm_mpa": cap_peak, "cap_allow_mpa": cap_allow, "cap_margin": cap_margin, "web_peak_vm_mpa": web_peak, "web_allow_mpa": web_allow,
           "web_margin": web_margin, "tip_deflection_limit_mm": round(tip_limit, 1), "tip_deflection_note": "whole span, beam-theory integration with the section's real stiffness, at 3.8 g limit load",
           "root_segment_end_deflection_fe_mm": round(r["max_deflection_mm"] / structures.ULTIMATE, 2),
           "hand_calc_margin": hand["margin"], "hand_calc_cap_stress_mpa": hand["cap_stress_mpa"],
           "ultimate_root_moment_nm": round(moment_at(0.0) / 1000.0, 1), "lift_centre_of_semi_span": round(centre, 3), "hand_calc_lift_centre": 0.42,
           "section_mm": {"cap_width": cap_w, "cap_thick": cap_t, "web_thick": web_t, "root_height": round(h0, 1), "height_at_segment_end": round(h1, 1)},
           "segment_mm": L, "fans_on_half_wing": [{"y_mm": round(a, 1), "kg": round(b, 2)} for a, b in fans], "factors": {"limit_g": n_limit, "ultimate": structures.ULTIMATE},
           "assumed": ["web 1.0 mm twill carbon-epoxy, 50 GPa; caps constant width over the segment", "lift is a Schrenk-style span distribution, lift acts on the spar mid-height (no torsion)",
                       "wing skin and ribs add no stiffness or relief"], "mesh": r["mesh"], "clamp_zone_mm": r["clamp_zone_mm"]}
    _CACHE[key] = out
    return out


def moment_at_full(y, yy, q, fans, semi):
    """bending moment (N mm, positive for lift up) on the section at span station y from everything outboard of it"""
    sel = yy >= y
    m = float(np.trapezoid(q[sel] * (yy[sel] - y), yy[sel]))
    return m - sum(kg_w * (yf - y) for yf, kg_w in _fan_weights(fans) if yf > y)


_FAN_W = {"f": None}


def _fan_weights(fans):
    f_ult = 3.8 * structures.ULTIMATE * G
    return [(yf, kg * f_ult) for yf, kg in fans]


# ------------------------------------------------------------------------------------------------ vehicle-level wrappers
def tern_structure(p, secs, reach_f, reach_a, fan_kgf, fork_wall, gear, spar_cap, web_t, fans, mtow):
    """the three TERN load paths: fork prongs under full fan thrust, wing root spar under a 3.8 g pull-up, landing gear in a 3 g landing.
    gear = dict(fm, fn, Lm, rw, Ln, gear_wall)."""
    out = {}
    forks = {}
    for nm, arm, hh in (("front", reach_f + 20.0, 15.0), ("aft", reach_a + 20.0, 14.0)):
        forks[nm] = tube_member(fan_kgf * G / 2.0, arm, 11.0, hh, fork_wall, label=f"fork prong, {nm}")
    out["forks"] = forks
    out["wing_spar"] = wing_spar_root(mtow, p["semi"], secs, spar_cap[0], spar_cap[1], web_t, fans)
    gw = gear["gear_wall"]
    out["gear"] = {
        "main_leaf_vertical": tube_member(gear["fm"], 114.0, 23.0, 0.40 * 46.0 / 2.0, gw, load_factor=1.0, label="main leaf, wheel load across its thin direction"),
        "main_leaf_drag": tube_member(0.4 * gear["fm"], gear["Lm"] + gear["rw"], 0.40 * 46.0 / 2.0, 23.0, gw, load_factor=1.0, label="main leaf, spin-up drag"),
        "nose_piston_drag": tube_member(0.4 * gear["fn"], gear["Ln"], 7.0, 7.0, gw, load_factor=1.0, label="nose strut piston, drag")}
    margins = {"forks": _worst(forks)["margin"], "wing_spar": out["wing_spar"]["margin"], "gear": _worst(out["gear"])["margin"]}
    worst_key = min(margins, key=margins.get)
    out["margin"] = margins[worst_key]
    out["margins"] = margins
    out["governs"] = worst_key
    return out["margin"] >= 1.0, out


def wayfarer_structure(tot_kg, sc, thigh, shank, landing_g, leg_wall):
    """the WAYFARER leg links in a 3 g landing on two wheels, leg stretched out level"""
    f = tot_kg * G * landing_g / 2.0
    legs = {"thigh": tube_member(f, (thigh + shank) * sc, 28.0 * sc, 18.0 * sc, leg_wall, load_factor=1.0, label="thigh link"),
            "shank": tube_member(f, shank * sc, 23.0 * sc, 14.0 * sc, leg_wall, load_factor=1.0, label="shank link")}
    worst = _worst(legs)
    return worst["margin"] >= 1.0, {"margin": worst["margin"], "landing_g": landing_g, "wheel_force_n": round(f, 1), **legs}
