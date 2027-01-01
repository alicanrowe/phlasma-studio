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
       "nodes": 9 (the effort model is solved at this many values of the joint and interpolated; None = every sample), "margin": required margin, default 1.5,
       "uncertainty": optional, the ranges behind the inputs that were not measured. The margin is then worked out for many samples and the result carries the share of them that
         reaches 1.0x (no stall) and the required margin; a share under "min_probability" is a warning, whatever the nominal margin says. Every range is [low, high], uniform:
         {"mass": x factor on lumped and moving masses and on every downward load (weight), "mu": nut friction, "efficiency": worm (the running one; the starting one follows in the
          spec's own proportion) or belt, "extra_force": x factor on the largest extra_force_n, "motor_torque": x factor on the vendor's chart,
          "samples": 2000, "seed": 1, "min_probability": 0.95},
       "load_cell": optional, when a load cell carries this drive's force: what does the cell see when the axis runs into something and the motor stalls?
         {"safe_overload_n": 588, "name", "mu": lowest nut friction (screw; default the lowest of the spec), "efficiency": highest (worm, belt; default 1.0),
          "arm_mm": needed for a rotating joint, "start_current_a": a lower current used outside the job (reported beside it),
          "backup": "what carries the load past the cell"}. More than the safe overload without a backup fails the drive; with one it is a warning that carries the number.}
"""
import math
import random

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


def _mass_kg(mech, tr):
    return float(tr["moving_mass_kg"]) if "moving_mass_kg" in tr else sum(MT.part_mass_kg(mech, p) for p in tr.get("moving_parts", []))


def _need(mech, spec, rows, j_rot, motor, who):
    """({variant: torque needed at the motor, per sample}, motor rpm per unit of joint speed)"""
    tr = spec["transmission"]
    kind, need = tr["kind"], {}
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
        roll = float(tr.get("rolling_mu", 0.0)) * _mass_kg(mech, tr) * 9.80665
        for mu in tr["mu"]:
            need[f"nut_mu_{mu}"] = [F.power_screw_torque(abs(r["tau"]) + roll, lead, d2, mu, tr.get("thread_angle_deg", 30.0)) + j_rot * alpha for r in rows]
    elif kind == "belt":
        pr = float(tr["travel_per_rev_mm"])
        r_m = pr / (2 * math.pi) / 1000.0
        to_rpm = 60.0 / pr
        mass = _mass_kg(mech, tr)
        roll = float(tr.get("rolling_mu", 0.0)) * mass * 9.80665
        alpha = float(spec["profile"]["accel"]) / 1000.0 / r_m
        for extra in tr.get("extra_force_n", [0.0]):
            eta = _eff(tr.get("efficiency", 1.0), who)      # synchronous belt drive efficiency, worst end of the published 96 to 98 %
            need[f"extra_{extra}N"] = [(abs(r["tau"]) + roll + abs(float(extra))) * r_m / eta + j_rot * alpha for r in rows]
    else:
        raise BadJob(f"drive '{who}': unknown transmission {kind!r}; use direct, worm, screw or belt")
    return need, to_rpm


UNCERTAIN = ("mass", "mu", "efficiency", "extra_force", "motor_torque")
_USES = {"worm": {"mass", "efficiency", "motor_torque"}, "screw": {"mass", "mu", "motor_torque"}, "belt": {"mass", "efficiency", "extra_force", "motor_torque"}, "direct": {"mass", "motor_torque"}}


def _heavier(spec, loads, k):
    """the spec and loads with every lumped and moving mass and every downward load (weight) x k; a load that pushes up or sideways is not weight and stays"""
    tr = spec["transmission"]
    if any(x.get("self_weight") for x in loads):
        raise BadJob(f"drive '{spec.get('name')}': a 'mass' range needs the weights given as downward forces, not self_weight")
    sp = {**spec, "lumped": [{**x, "mass_kg": x["mass_kg"] * k} for x in spec.get("lumped") or []] or None,
          "transmission": {**tr, **({"moving_mass_kg": tr["moving_mass_kg"] * k} if "moving_mass_kg" in tr else {})}}
    return sp, [{**x, "force": [*x["force"][:2], x["force"][2] * k]} if x.get("force", [0, 0, 0])[2] < 0 else x for x in loads]


def _probability(mech, spec, loads, effort, rows, avail, j_rot, motor, who, need_m):
    """share of the samples that reach 1.0x and the required margin. The effort is linear in the masses, so it is solved at two masses and not once per sample."""
    u, kind = spec["uncertainty"], spec["transmission"]["kind"]
    for k, v in u.items():
        if k in ("samples", "seed", "min_probability") or k.startswith("_") or k in ("why", "source", "note"):
            continue
        if k not in UNCERTAIN or k not in _USES[kind]:
            raise BadJob(f"drive '{who}': uncertainty {k!r} does not apply to a {kind} drive; it takes {sorted(_USES[kind])}")
        if not (isinstance(v, (list, tuple)) and len(v) == 2 and 0 < float(v[0]) <= float(v[1])):
            raise BadJob(f"drive '{who}': uncertainty {k!r} must be [low, high] above zero, got {v!r}")
    if kind in ("worm", "belt") and "efficiency" in u:
        _eff(u["efficiency"][1], who)
    ranges = {k: [float(x) for x in u[k]] for k in UNCERTAIN if k in u}
    n, seed, want = int(u.get("samples", 2000)), int(u.get("seed", 1)), float(u.get("min_probability", 0.95))
    if not ranges or n < 100 or not 0 < want <= 1:
        raise BadJob(f"drive '{who}': uncertainty needs at least one range, 100 samples or more and min_probability between 0 and 1")
    slope = [0.0] * len(rows)
    if "mass" in ranges:
        sp, ld = _heavier(spec, loads, 1.25)
        slope = [(b["tau"] - a["tau"]) / 0.25 for a, b in zip(rows, effort(sp, ld))]
    rng, tr, got = random.Random(seed), spec["transmission"], []
    for _ in range(n):
        x = {k: rng.uniform(*v) for k, v in ranges.items()}
        k = x.get("mass", 1.0)
        t = {**tr, **({"moving_mass_kg": tr["moving_mass_kg"] * k} if "moving_mass_kg" in tr else {})}
        if "mu" in x:
            t["mu"] = [x["mu"]]
        if "efficiency" in x:
            e = tr.get("efficiency")
            t["efficiency"] = {q: x["efficiency"] * float(v) / max(float(w) for w in e.values()) for q, v in e.items()} if kind == "worm" else x["efficiency"]
        if "extra_force" in x:
            t["extra_force_n"] = [max(abs(float(f)) for f in tr.get("extra_force_n", [0.0])) * x["extra_force"]]
        rr = [{**r, "tau": r["tau"] + (k - 1.0) * d} for r, d in zip(rows, slope)]
        need = _need(mech, {**spec, "transmission": t}, rr, j_rot, motor, who)[0]
        m = x.get("motor_torque", 1.0)
        got.append(float(min(m * a / q if q > 1e-12 else math.inf for v in need.values() for q, a in zip(v, avail))))
    got.sort()
    share = lambda lim: sum(g >= lim for g in got) / n
    return {"samples": n, "seed": seed, "ranges": ranges, "p_no_stall": share(1.0), "p_required": share(need_m), "required_margin": need_m, "min": got[0], "p5": got[int(0.05 * n)], "median": got[n // 2],
            "min_probability": want, "ok": share(need_m) >= want}


def jam_force_n(spec, current_a):
    """the highest force the drive can put on whatever stops it: stall torque at this current through the transmission at its most favourable friction"""
    tr, lc, who = spec["transmission"], spec["load_cell"], spec.get("name", spec["joint"])
    t, kind = V.stall_nm(spec["motor"]["name"], float(current_a)), tr["kind"]
    if kind == "screw":
        return t / F.power_screw_torque(1.0, float(tr["lead_mm"]), float(tr["pitch_dia_mm"]), float(lc.get("mu", min(tr["mu"]))), tr.get("thread_angle_deg", 30.0))
    e = _eff(lc.get("efficiency", 1.0), who)
    if kind == "belt":
        return t * e / (float(tr["travel_per_rev_mm"]) / (2 * math.pi) / 1000.0)
    if not float(lc.get("arm_mm", 0)) > 0:
        raise BadJob(f"drive '{who}': load_cell on a {kind} drive needs arm_mm, the distance from the joint's axis to the cell's force")
    return t * (float(tr["ratio"]) if kind == "worm" else 1.0) * e / (float(lc["arm_mm"]) / 1000.0)


def _overload(spec, current_a):
    lc, who = spec["load_cell"], spec.get("name", spec["joint"])
    safe = float(lc.get("safe_overload_n", 0))
    if not (math.isfinite(safe) and safe > 0):
        raise BadJob(f"drive '{who}': load_cell needs safe_overload_n, the force from the cell's datasheet")
    out = {"cell": lc.get("name", "load cell"), "jam_n": round(jam_force_n(spec, current_a), 1), "current_a": current_a, "safe_overload_n": safe, "backup": lc.get("backup") or None}
    if "start_current_a" in lc:
        out["jam_n_at_start_current"] = round(jam_force_n(spec, lc["start_current_a"]), 1)
    out["ok"] = out["jam_n"] <= safe
    return out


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
    def solve(sp, ld):
        return MT.drive_effort(mech, j, sp["profile"], ld, fr, sp.get("at"), n=int(sp.get("n", n)), parts=sp.get("parts"), lumped=sp.get("lumped"), nodes=sp.get("nodes", 9))
    res = solve(spec, loads)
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
    need, to_rpm = _need(mech, spec, rows, j_rot, motor, who)
    avail, top = _available(rows, spec["profile"], to_rpm, _speeds(rows, to_rpm), motor, cur)
    maint = []
    if kind == "screw" and tr.get("mu_dry"):          # the margin above is for the lubricated pair; what if the nut runs dry?
        dry = float(max(tr["mu_dry"]))
        dry_need = _need(mech, {**spec, "transmission": {**tr, "mu": [dry]}}, rows, j_rot, motor, who)[0][f"nut_mu_{dry}"]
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
    if spec.get("uncertainty"):
        p = out["probability"] = _probability(mech, spec, loads, lambda sp, ld: [r for r in solve(sp, ld)["rows"] if "tau" in r], rows, avail if inside else [0.0] * len(rows), j_rot, motor, who, need_m)
        if out["pass"] and not p["ok"]:
            out["warning"] = (f"{who}: the nominal margin {low:.2f}x passes, but only {p['p_required']:.0%} of {p['samples']} samples over the stated input ranges keep {need_m:g}x "
                              f"(wanted {p['min_probability']:.0%}); {p['p_no_stall']:.1%} never stall, worst {p['min']:.2f}x")
    if spec.get("load_cell"):
        c = out["load_cell"] = _overload(spec, cur)
        if not c["ok"]:
            t = f"{who}: in a jam the motor can put {c['jam_n']:.0f} N on the {c['cell']} at {cur:g} A, over its safe overload of {c['safe_overload_n']:g} N"
            if "jam_n_at_start_current" in c:
                t += f" ({c['jam_n_at_start_current']:.0f} N at the start-up current of {spec['load_cell']['start_current_a']:g} A)"
            if c["backup"]:
                t += f". What holds then: {c['backup']}"
            else:
                out["pass"], out["note"] = False, (out.get("note", "") + " " + t + ", and nothing else is named to carry it").strip()
            out["warning"] = "; ".join(x for x in (out.get("warning"), t) if x)
    return out
