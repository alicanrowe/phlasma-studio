"""Static thrust and hover power of a ducted fan from actuator-disc momentum theory. No vendor data is used, so a verdict
from here is a physics estimate with a stated band, never a measurement.

A duct with exit area Ae = sigma * A (A = swept annulus) and no wake contraction needs ideal power
    P_ideal = T^1.5 / sqrt(4 * sigma * rho * A)
(sigma = 0.5 gives the classic open rotor, T^1.5 / sqrt(2 rho A)). Real shaft power is P_ideal / FM, and electrical power
is shaft power / eta (motor and speed controller). FM for small ducted fans sits near 0.60 to 0.75; the conservative
figure uses FM 0.60 and a straight duct (sigma 1.0), the nominal one FM 0.70 and the duct's own exit area, capped at 1.2
because a wider diffuser stalls.
Sources: Pereira, "Hover and wind-tunnel testing of shrouded rotors", Univ. of Maryland, 2008 (momentum theory with
expansion ratio); Leishman, Principles of Helicopter Aerodynamics, ch. 2 and 6."""
import math

G = 9.80665
RHO = 1.225          # kg/m^3, sea level, 15 C
BANDS = {"conservative": dict(fm=0.60, sigma_cap=1.0), "nominal": dict(fm=0.70, sigma_cap=1.2)}


def disc_area_m2(r_tip_mm, r_hub_mm=0.0):
    return math.pi * (r_tip_mm ** 2 - r_hub_mm ** 2) * 1e-6


def static_thrust_n(power_elec_w, area_m2, sigma=1.0, fm=0.70, eta=0.85, rho=RHO):
    """thrust a fan makes standing still at this electrical power"""
    p_ideal = power_elec_w * eta * fm
    return (p_ideal ** 2 * 4.0 * sigma * rho * area_m2) ** (1.0 / 3.0)


def hover_power_w(thrust_n, area_m2, sigma=1.0, fm=0.70, eta=0.85, rho=RHO):
    """electrical power to hold this thrust"""
    return thrust_n ** 1.5 / math.sqrt(4.0 * sigma * rho * area_m2) / (fm * eta)


def fan_check(need_kgf, motor_w, r_tip_mm, r_hub_mm, r_exit_mm, mass_kg, fans, batt_kg, batt_wh_per_kg=200.0, usable=0.8, eta=0.85):
    """does a motor of this rated power give each fan the thrust the design counts on, and how long can the pack hold a hover?
    Pass means the conservative thrust at rated power covers the need."""
    A = disc_area_m2(r_tip_mm, r_hub_mm)
    sig_geo = math.pi * r_exit_mm ** 2 * 1e-6 / A
    out = {"need_kgf": need_kgf, "motor_w": motor_w, "disc_area_m2": round(A, 5), "exit_to_disc_area": round(sig_geo, 3),
           "disc_loading_n_m2": round(need_kgf * G / A, 1)}
    hover_n = mass_kg * G / fans
    for name, b in BANDS.items():
        s = min(sig_geo, b["sigma_cap"])
        t = static_thrust_n(motor_w, A, s, b["fm"], eta) / G
        pw = hover_power_w(hover_n, A, s, b["fm"], eta) * fans
        out[name] = {"thrust_kgf": round(t, 2), "margin": round(t / need_kgf, 3), "hover_power_w": round(pw),
                     "hover_minutes": round(batt_kg * batt_wh_per_kg * usable / pw * 60.0, 1)}
    out["assumed"] = {"figure_of_merit": [BANDS["conservative"]["fm"], BANDS["nominal"]["fm"]], "motor_and_controller_efficiency": eta,
                      "pack_wh_per_kg": batt_wh_per_kg, "usable_fraction": usable, "air_density": RHO}
    return out["conservative"]["margin"] >= 1.0, out


def battery_for_hover(minutes, mass_without_pack_kg, fans, r_tip_mm, r_hub_mm, batt_wh_per_kg=200.0, usable=0.8, eta=0.85, band="conservative", margin=1.03):
    """goal-backwards: the pack mass that holds a hover for this long. A heavier pack also has to be lifted, so the answer
    is found by stepping up until the hover time (with a small margin) is met. Returns None when no pack can do it (each
    added kilogram costs more hover power than the energy it brings)."""
    A, b = disc_area_m2(r_tip_mm, r_hub_mm), BANDS[band]
    kg = 0.1
    while kg < 0.6 * (mass_without_pack_kg + kg) + 50.0:
        pw = hover_power_w((mass_without_pack_kg + kg) * G / fans, A, b["sigma_cap"], b["fm"], eta) * fans
        if kg * batt_wh_per_kg * usable / pw * 60.0 >= minutes * margin:
            return round(kg, 2)
        kg += 0.05
        if kg > 3.0 * mass_without_pack_kg:
            return None
    return None


# ----------------------------------------------------------------------------------------------- cruise
NU = 1.46e-5         # m^2/s, kinematic viscosity of air, sea level


def _cf(v, length_m):
    """turbulent flat-plate skin friction (Prandtl-Schlichting)"""
    re = max(v * length_m / NU, 1e4)
    return 0.455 / math.log10(re) ** 2.58


def cruise(mass_kg, v_ms, wing_area_m2, span_m, surfaces, bodies, rings=(), e=0.8, excrescence=1.15, eta_prop=0.65, eta=0.85, rho=RHO):
    """level-flight drag and electrical power from a component build-up (Raymer, Aircraft Design, ch. 12).
    surfaces: [(wetted m^2, chord m, thickness ratio)] wings and tails; bodies: [(wetted m^2, length m, max diameter m)];
    rings: [(wetted m^2, chord m)] duct shrouds, counted as thick annular wings. excrescence covers gaps, gear doors,
    antennas and interference. eta_prop: propulsive efficiency of the fans in cruise (ducted fans sized for hover are
    poor here; 0.65 nominal), eta: motor and controller."""
    q = 0.5 * rho * v_ms ** 2
    f = 0.0
    for wet, c, tc in surfaces:
        f += _cf(v_ms, c) * (1 + 2.0 * tc + 60.0 * tc ** 4) * wet
    for wet, L, d in bodies:
        fin = L / max(d, 1e-6)
        f += _cf(v_ms, L) * (1 + 60.0 / fin ** 3 + fin / 400.0) * wet
    for wet, c in rings:
        f += _cf(v_ms, c) * 1.5 * wet
    cd0 = f * excrescence / wing_area_m2
    cl = mass_kg * G / (q * wing_area_m2)
    ar = span_m ** 2 / wing_area_m2
    cdi = cl ** 2 / (math.pi * e * ar)
    drag = q * wing_area_m2 * (cd0 + cdi)
    return {"v_ms": v_ms, "cl": round(cl, 3), "cd0": round(cd0, 4), "cd_induced": round(cdi, 4), "lift_to_drag": round(cl / (cd0 + cdi), 1),
            "drag_n": round(drag, 1), "power_w": round(drag * v_ms / (eta_prop * eta)), "aspect_ratio": round(ar, 2),
            "assumed": {"oswald_e": e, "excrescence_factor": excrescence, "cruise_propulsive_efficiency": eta_prop, "motor_and_controller_efficiency": eta}}


def mission(hover_minutes, hover_power_w_, cruise_minutes, cruise_power_w, batt_kg, batt_wh_per_kg=200.0, usable=0.8):
    """energy for a hover allowance plus a cruise leg against what the pack can give"""
    need = hover_power_w_ * hover_minutes / 60.0 + cruise_power_w * cruise_minutes / 60.0
    have = batt_kg * batt_wh_per_kg * usable
    left = have - hover_power_w_ * hover_minutes / 60.0
    return {"need_wh": round(need), "usable_wh": round(have), "margin": round(have / need, 3), "hover_wh": round(hover_power_w_ * hover_minutes / 60.0),
            "cruise_minutes_available": round(max(left, 0.0) / cruise_power_w * 60.0, 1), "pack_kg_needed": round(need / (batt_wh_per_kg * usable), 2)}
