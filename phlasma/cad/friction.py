"""Friction terms with named sources, for mates.drive_effort and the `dynamics` option of `cad mech_mates`.

Nothing here is measured on the machine. Each function takes its coefficient as an argument, the defaults are the published values named
in the docstring, and the result says which coefficient it used.

bearing_torque     M = mu F d / 2, the constant-coefficient estimate for a rolling bearing (mu 0.0010 to 0.0015 for a deep-groove ball bearing:
                   Koyo bearing knowledge, https://koyo.jtekt.co.jp/en/support/bearing-knowledge/8-4000.html). It leaves out seal drag, which
                   for a 2RS bearing can be larger than the rolling term; the manufacturer's own moment model (SKF) is needed for that.
worm_efficiency    driving efficiency of a worm pair, eta = (cos(alpha_n) - mu tan(lambda)) / (cos(alpha_n) + mu / tan(lambda)) (Shigley's
                   Mechanical Engineering Design, worm gearing; Machinery's Handbook, worm gearing). mu is the sliding coefficient of the
                   bronze-on-steel contact: lubricated values of about 0.02 to 0.08 are typical, falling with sliding speed, so it is a range, not a number.
worm_self_locks    a worm drive cannot be back-driven when mu / cos(alpha_n) >= tan(lambda).
"""
import math

from ..core.jobs import BadJob


def bearing_torque(load_n, bore_mm, mu=0.0015):
    """friction torque (N m) of a rolling bearing under radial load load_n (N) on a bore of bore_mm: mu F d / 2"""
    return float(mu) * float(load_n) * float(bore_mm) / 1000.0 / 2.0


def worm_efficiency(lead_deg, mu, pressure_angle_deg=20.0):
    lam, a = math.radians(lead_deg), math.radians(pressure_angle_deg)
    return (math.cos(a) - mu * math.tan(lam)) / (math.cos(a) + mu / math.tan(lam))


def worm_self_locks(lead_deg, mu, pressure_angle_deg=20.0):
    return mu / math.cos(math.radians(pressure_angle_deg)) >= math.tan(math.radians(lead_deg))


def friction_from_model(model, base=None):
    """{"bearings": [{"load_n", "bore_mm", "mu"}], "worm": {"lead_deg", "mu", "pressure_angle_deg"}} ->
    {"coulomb": N m at the output from the bearings, "efficiency": worm driving efficiency or None, "sources": [...]}; `base` adds to the Coulomb term."""
    c, eff, src = float((base or {}).get("coulomb", 0.0)), None, []
    for b in model.get("bearings", []):
        t = bearing_torque(b["load_n"], b["bore_mm"], b.get("mu", 0.0015))
        c += t
        src.append(f"bearing {b['bore_mm']} mm bore, {b['load_n']} N, mu {b.get('mu', 0.0015)}: {t:.4f} N m")
    w = model.get("worm")
    if w:
        eff = worm_efficiency(w["lead_deg"], w["mu"], w.get("pressure_angle_deg", 20.0))
        src.append(f"worm lead {w['lead_deg']} deg, mu {w['mu']}: efficiency {eff:.3f}, self-locking {worm_self_locks(w['lead_deg'], w['mu'], w.get('pressure_angle_deg', 20.0))}")
    return {"coulomb": c, "viscous": float((base or {}).get("viscous", 0.0)), "efficiency": eff, "sources": src}


def power_screw_torque(force_n, lead_mm, pitch_dia_mm, mu, thread_angle_deg=30.0, raising=True):
    """input torque (N m) to move axial load force_n along a power screw (Shigley's Mechanical Engineering Design, power screws; the thread-angle
    form with mu / cos(alpha) for a trapezoidal thread, collar friction not included): raising T = F dm/2 (l + pi mu' dm)/(pi dm - mu' l), lowering
    T = F dm/2 (pi mu' dm - l)/(pi dm + mu' l) (negative: the load drives it). mu is nut on screw (steel on bronze 0.08 to 0.15 lubricated, in Shigley's table)."""
    mu_t = float(mu) / math.cos(math.radians(thread_angle_deg / 2.0))
    l, dm, F = float(lead_mm), float(pitch_dia_mm), float(force_n)
    if not (l > 0 and dm > 0 and mu_t >= 0 and math.isfinite(F)):
        raise BadJob(f"power screw: lead {lead_mm}, pitch diameter {pitch_dia_mm} and friction {mu} must be positive numbers")
    if raising and math.pi * dm <= mu_t * l:
        raise BadJob(f"power screw: lead {l:g} mm at pitch diameter {dm:g} mm and friction {mu} jams: no torque raises the load (pi d <= mu' lead)")
    if raising:
        t = F * dm / 2.0 * (l + math.pi * mu_t * dm) / (math.pi * dm - mu_t * l)
    else:
        t = F * dm / 2.0 * (math.pi * mu_t * dm - l) / (math.pi * dm + mu_t * l)
    return t / 1000.0


def power_screw_self_locks(lead_mm, pitch_dia_mm, mu, thread_angle_deg=30.0):
    return math.pi * float(mu) / math.cos(math.radians(thread_angle_deg / 2.0)) * float(pitch_dia_mm) >= float(lead_mm)
