"""Is each driven joint's motor strong enough, at the speed it is commanded, with the load, inertia and friction of the real move?

check_drive(mech, spec) runs mates.drive_effort for the joint, converts the effort at the joint to torque at the motor through the transmission,
and compares it with the vendor's pull-out chart (vendor.py) at the motor speed of each sample. The margin is the smallest available / required over
the move and over the friction variants. A move whose motor speed lies past the end of the vendor's chart is reported as outside the chart
(margin 0): the vendor has not published torque there.

spec: {"name", "joint", "profile": {"from","to","accel","vmax"}, "loads": [...mates loads...], "self_weight": [parts], "parts": [proxy parts that count for inertia],
       "lumped": [...], "at": {joints}, "motor": {"name": vendor.PULLOUT key, "current_a": run current},
       "rotor_inertia_gcm2": optional (added as J alpha at the motor),
       "transmission": one of
         {"kind": "direct"}                                                    motor chart is at the joint (a geared motor): joint speed deg/s -> rpm
         {"kind": "worm", "ratio": 40, "efficiency": {"dynamic": 0.6, "static": 0.35}}      two variants: every sample at each efficiency
         {"kind": "screw", "lead_mm": 2, "pitch_dia_mm": 7, "mu": [0.08, 0.15], "thread_angle_deg": 30, "rolling_mu": 0.01, "moving_parts": [...]}    force at the joint -> torque
         {"kind": "belt", "travel_per_rev_mm": 40, "extra_force_n": [..variants..], "rolling_mu": 0.01, "moving_parts": [...]}  force at the joint -> torque
       "nodes": 9 (the effort model is solved at this many values of the joint and interpolated; None = every sample), "margin": required margin, default 1.5}
"""
import math

from ..core.jobs import BadJob
from . import friction as F, mates as MT, vendor as V


def _speeds(rows, scale):
    out = []
    for i, r in enumerate(rows):
        a, b = rows[max(0, i - 1)], rows[min(len(rows) - 1, i + 1)]
        dt = (b["t"] - a["t"]) or 1e-9
        out.append(abs((b["value"] - a["value"]) / dt) * scale)
    return out


def _profile_speed(rows, prof, scale):
    """speed at each sample from the profile itself (not from differences between samples, which smear the corner of the ramp), and the peak"""
    acc, T = abs(float(prof["accel"])), rows[-1]["t"]
    peak = min(float(prof.get("vmax", math.inf)), math.sqrt(acc * abs(float(prof["to"]) - float(prof["from"]))))
    return [min(peak, acc * r["t"], acc * max(0.0, T - r["t"])) * scale for r in rows], peak * scale


def _available(rows, prof, scale, rpm, motor, cur):
    """(torque available at each sample, top motor speed). A sample on a ramp stands for the whole stretch up to its neighbours: the ramp's torque is needed until full speed, where
    the motor is weakest, and a move with a long cruise has no sample there. So a ramp sample gets the lowest pull-out torque between its neighbours' speeds, chart points included."""
    if not all(k in prof for k in ("accel", "from", "to")) or not all("phase" in r for r in rows):
        return [V.pullout_nm(motor, s, cur) for s in rpm], max(rpm)
    sp, top = _profile_speed(rows, prof, scale)
    chart = [p[0] for p in V.PULLOUT[motor]["points_rpm_ncm"]]
    out = []
    for i, r in enumerate(rows):
        if r["phase"] == "cruise":
            out.append(V.pullout_nm(motor, top, cur))
            continue
        near = [sp[max(0, i - 1)], sp[i], sp[min(len(rows) - 1, i + 1)]]
        if min(i, len(rows) - 1 - i) and rows[i - 1]["phase"] != rows[i + 1]["phase"]:
            near.append(top)                            # the corner of the ramp, or the tip of a triangle, lies between these samples
        elif (i == 0 and rows[1]["phase"] != r["phase"]) or (i == len(rows) - 1 and rows[-2]["phase"] != r["phase"]):
            near.append(top)
        lo, hi = min(near), max(near)
        out.append(min(V.pullout_nm(motor, x, cur) for x in near + [c for c in chart if lo < c < hi]))
    return out, top


def _eff(v, who):
    """an efficiency is a fraction: 60 typed for 60 % would make the drive 60 times stronger than it is"""
    e = float(v)
    if not 0.0 < e <= 1.0:
        raise BadJob(f"drive '{who}': efficiency {v} must be a fraction above 0 and at most 1 (0.6, not 60)")
    return e


def check_drive(mech, spec, shared_loads=None, n=6):
    j = spec["joint"]
    who = spec.get("name", j)
    if mech is not None and j not in mech.joints:
        raise BadJob(f"drive '{who}': the mechanism has no joint {j!r}; it has {sorted(mech.joints)}")
    if spec["motor"].get("name") not in V.PULLOUT:
        raise BadJob(f"drive '{who}': no vendor chart for motor {spec['motor'].get('name')!r}; listed: {sorted(V.PULLOUT)}")
    if not float(spec.get("margin", 1.5)) >= 1.0:
        raise BadJob(f"drive '{who}': required margin {spec['margin']} is below 1, which accepts a motor that stalls")
    for k in ("accel", "vmax"):
        if k in spec["profile"] and not (math.isfinite(float(spec["profile"][k])) and float(spec["profile"][k]) > 0):
            raise BadJob(f"drive '{who}': profile {k} must be above zero")
    if "from" in spec["profile"] and float(spec["profile"]["from"]) == float(spec["profile"]["to"]):
        raise BadJob(f"drive '{who}': the move starts and ends at the same place")
    loads = list(spec.get("loads", shared_loads or [])) + [{"part": p, "self_weight": True} for p in spec.get("self_weight", [])]
    fr = {}
    if spec.get("bearings"):
        fr = F.friction_from_model({"bearings": spec["bearings"]})
    res = MT.drive_effort(mech, j, spec["profile"], loads, fr, spec.get("at"), n=int(spec.get("n", n)), parts=spec.get("parts"), lumped=spec.get("lumped"), nodes=spec.get("nodes", 9))
    rows = [r for r in res["rows"] if "tau" in r]
    lost = len(res["rows"]) - len(rows)
    if lost:              # a pose nobody could solve has no torque; the rest of the move does not speak for it
        return {"name": who, "pass": False, "error": f"the mate model could not follow the move ({lost} of {len(res['rows'])} samples)", "margin": 0.0, "margin_exact": 0.0,
                "motor": spec["motor"]["name"], "required_margin": float(spec.get("margin", 1.5))}
    tr = spec["transmission"]
    kind = tr["kind"]
    motor = spec["motor"]["name"]
    cur = float(spec["motor"]["current_a"])
    if not 0 < cur <= V.PULLOUT[motor]["rated_a"]:
        raise BadJob(f"drive '{who}': run current {cur:g} A is outside 0 to {V.PULLOUT[motor]['rated_a']} A, the current of the vendor's chart for {motor}: it gives no more torque and overheats the winding")
    j_rot = float(spec.get("rotor_inertia_gcm2", V.PULLOUT[motor].get("rotor_inertia_gcm2", 0.0))) * 1e-7
    need = {}
    if kind == "direct":
        to_rpm = 1.0 / 6.0
        # a geared motor's rotor turns faster than its output by an amount this kind does not know, so the rotor is only counted on a plain motor
        ja = 0.0 if V.PULLOUT[motor]["output_is_gearbox"] else j_rot * math.radians(float(spec["profile"]["accel"]))
        need["direct"] = [abs(r["tau"]) + (ja if r.get("phase") != "cruise" else 0.0) for r in rows]
    elif kind == "worm":
        to_rpm = tr["ratio"] / 6.0
        ja = j_rot * math.radians(float(spec["profile"]["accel"])) * float(tr["ratio"])          # the rotor turns `ratio` times as fast as the joint
        for k, e in tr["efficiency"].items():
            need[f"efficiency_{k}_{e}"] = [abs(r["tau"]) / (tr["ratio"] * _eff(e, who)) + (ja if r.get("phase") != "cruise" else 0.0) for r in rows]
    elif kind == "screw":
        lead, d2 = float(tr["lead_mm"]), float(tr["pitch_dia_mm"])
        to_rpm = 60.0 / lead
        alpha = float(spec["profile"]["accel"]) * 2 * math.pi / lead
        roll = float(tr.get("rolling_mu", 0.0)) * (float(tr["moving_mass_kg"]) if "moving_mass_kg" in tr else sum(MT.part_mass_kg(mech, p) for p in tr.get("moving_parts", []))) * 9.80665
        for mu in tr["mu"]:
            need[f"nut_mu_{mu}"] = [F.power_screw_torque(abs(r["tau"]) + roll, lead, d2, mu, tr.get("thread_angle_deg", 30.0)) + j_rot * alpha for r in rows]
    elif kind == "belt":
        pr = float(tr["travel_per_rev_mm"])
        r_m = pr / (2 * math.pi) / 1000.0
        to_rpm = 60.0 / pr
        mass = float(tr["moving_mass_kg"]) if "moving_mass_kg" in tr else sum(MT.part_mass_kg(mech, p) for p in tr.get("moving_parts", []))
        roll = float(tr.get("rolling_mu", 0.0)) * mass * 9.80665
        alpha = float(spec["profile"]["accel"]) / 1000.0 / r_m
        for extra in tr.get("extra_force_n", [0.0]):
            eta = _eff(tr.get("efficiency", 1.0), who)      # synchronous belt drive efficiency, worst end of the published 96 to 98 %
            need[f"extra_{extra}N"] = [(abs(r["tau"]) + roll + abs(float(extra))) * r_m / eta + j_rot * alpha for r in rows]
    else:
        raise BadJob(f"drive '{who}': unknown transmission {kind!r}; use direct, worm, screw or belt")
    avail, top = _available(rows, spec["profile"], to_rpm, _speeds(rows, to_rpm), motor, cur)
    maint = []
    if kind == "screw" and tr.get("mu_dry"):          # the margin above is for the lubricated pair; what if the nut runs dry?
        dry = float(max(tr["mu_dry"]))
        dry_need = [F.power_screw_torque(abs(r["tau"]) + roll, lead, d2, dry, tr.get("thread_angle_deg", 30.0)) + j_rot * alpha for r in rows]
        chart_end0 = V.PULLOUT[motor]["points_rpm_ncm"][-1][0]
        dm = round(min((a / r if r > 1e-12 else float("inf")) for r, a in zip(dry_need, avail)), 2) if top <= chart_end0 else 0.0
        if dm < float(spec.get("margin", 1.5)):
            maint.append({"item": f"{spec.get('name', j)}: keep the screw and nut lubricated ({tr.get('lubricant', 'machine oil')})",
                          "why": f"the margin above assumes a lubricated pair (mu {min(tr['mu']):.2f} to {max(tr['mu']):.2f}); with a dry nut (mu up to {dry:.2f}) it falls to {dm}x, below the required {spec.get('margin', 1.5)}x",
                          "interval": tr.get("lube_interval", "not set: pick one from the screw and nut maker's data and put it in the manifest"), "margin_if_neglected": dm})
    for x in spec.get("maintenance", []):
        maint.append(x)
    chart_end = V.PULLOUT[motor]["points_rpm_ncm"][-1][0]
    inside = top <= chart_end
    margins, exact = {}, {}
    for k, req in need.items():
        m = [(a / r if r > 1e-12 else float("inf")) for r, a in zip(req, avail)]
        exact[k] = min(m) if inside else 0.0
        margins[k] = round(exact[k], 2)
    if not exact:
        raise BadJob(f"drive '{who}': no friction or efficiency variant given, so nothing was compared")
    worst = min(margins.values())
    low = min(exact.values())            # the verdict is on this number: 1.4953 is not 1.50
    if math.isinf(low):
        raise BadJob(f"drive '{who}': no load, inertia or friction reaches the motor, so there is nothing to check (give loads, parts, lumped masses or friction)")
    need_m = float(spec.get("margin", 1.5))
    out = {"name": spec.get("name", j), "joint": j, "motor": motor, "run_current_a": cur, "motor_rpm_max": round(top, 1), "chart_ends_at_rpm": chart_end,
           "within_chart": inside, "joint_peak": res["peak_tau"], "required_nm_max": {k: round(max(v), 4) for k, v in need.items()},
           "margins": margins, "margin": worst, "margin_exact": low, "required_margin": need_m, "pass": bool(inside and low >= need_m), "maintenance": maint}
    if not inside:
        out["note"] = (f"commanded motor speed {top:.0f} rpm is past the end of the vendor's chart ({chart_end} rpm): the vendor has not published torque there, "
                       f"so this does not verify")
    return out
