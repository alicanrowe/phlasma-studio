"""`phlasma cad stage requirements.json`: a two-axis screw-driven stage from plain requirements, with each axis's motor and screw chosen against the vendor's speed-torque chart.

requirements: {"name", "x_travel_mm", "y_travel_mm", "payload_kg", "max_speed_mm_s", "accel_mm_s2", "process_force_n", "resolution_mm", "required_margin": 1.5,
               "motors": ["17HS19-2004S1", "23HS30-2804S"], "run_current_fraction": 0.7, "screw_nut": ["steel", "bronze", "dry"], "rolling_mu": 0.004}
Steps:
  1. a feature-tree design: base plate, Y carriage, X carriage (aluminium plates sized from the travels), two prismatic joints with limits at plus and minus half the travel;
  2. for each axis, every (motor, lead screw) candidate is run through drives.check_drive on the built mechanism (inertia from the CAD masses plus the payload, the process force,
     rolling friction, power-screw torque for both nut friction values, and the motor's pull-out torque at the speed the move needs, from vendor.py's chart, scaled to the run current).
     Motors are tried smallest first; among the screws that pass, the one with the best margin is chosen. A candidate past the end of the chart fails;
     The chosen motor's current is then turned down to what the move needs with its margin (`trim_current`), because its heat goes with the current squared. A `run_current_fraction` in the job is kept as given;
  3. verify on the chosen design: clash over both travels, the chosen drives, motor winding heat, and the step resolution;
  4. named brackets, screw supports, collars, couplings and every screw (stage_parts.py, each hole pattern from its maker's drawing), all of it checked for touching anything through both
     travels and every screw for a hole to go in;
  5. STEP files and drawings of the plates and the small parts to make, cut files (DXF) of the plates' outlines, a shopping list, what is left to do, and a table of every candidate's margins.
Simulation only: nothing is built; nut friction and rolling friction are the stated assumptions (the same as the Stinger drive checks), torque scales linearly with current, and no
coupling or frame stiffness is modelled. Friction in the plastic screw supports and at the collars isn't in the motor torque. The motor margin in the candidate table moves the plates and the
payload; the chosen motors are then checked again with the rest of the hardware on board."""
import copy
import json
import math
import os

from ..core.jobs import BadJob
from . import deliver as DL, generator_contract as GC, stage_parts as SP

SPARE_TORQUE, LEAST_CURRENT = 1.1, 0.3      # once the motor is chosen its current is turned down to 1.1 times what the margin needs, and never under 0.3 of its rating, where a stepper starts to feel soft (both are our choice)
LEADS = [(2.0, 2.0), (4.0, 2.0), (8.0, 2.0)]      # (lead mm, thread pitch mm): T8x2, T8x4 (P2), T8x8 (P2); pitch diameter from vendor.trapezoidal_pitch_diameter_mm


def _rect(sid, w, d, hw, hd):
    pts = {"a": [-20, -10], "b": [20, -10], "c": [20, 10], "d": [-20, 10]}
    return {"id": sid, "type": "sketch", "plane": "XY", "points": pts, "lines": {"ab": ["a", "b"], "bc": ["b", "c"], "cd": ["c", "d"], "da": ["d", "a"]},
            "constraints": [{"type": "fix", "p": "a", "x": f"-${hw}", "y": f"-${hd}"}, {"type": "horizontal", "a": "ab"}, {"type": "vertical", "a": "bc"}, {"type": "horizontal", "a": "cd"}, {"type": "vertical", "a": "da"},
                            {"type": "length", "line": "ab", "d": f"${w}"}, {"type": "length", "line": "bc", "d": f"${d}"}]}


def _plate(prefix):
    return {"params": {}, "features": [_rect("s1", prefix + "w", prefix + "d", prefix + "hw", prefix + "hd"), {"id": "plate", "type": "extrude", "sketch": "s1", "outer": ["ab", "bc", "cd", "da"], "depth": f"${prefix}t"}]}


def build_design(req, rails=None, motors=None):
    """`rails`: {"x": block, "y": block} and `motors`: {"x": name, "y": name}, once they are chosen: the plates then stand at the height the guides and screws need, with every hole in them"""
    tx, ty = float(req["x_travel_mm"]), float(req["y_travel_mm"])
    bt = float(req.get("_base_thickness_mm", 15.0))
    lay = layout(req, rails, motors, bt) if rails else None
    xw = xd = SP.XW
    P = {"tx": tx, "ty": ty, "xw": xw, "xd": xd, "xt": float(req.get("_xt_mm", SP.XT)), "yw": "tx + xw + 20", "yd": lay["plates"]["yd"] if lay else 140.0, "yt": float(req.get("_yt_mm", SP.YT)), "bw": "yw + 40", "bd": "ty + yd + 20", "bt": bt,
         "gy": lay["y"]["gap"] if lay else 0.0, "gx": lay["x"]["gap"] if lay else 0.0, "zy": "bt + gy", "zx": "yt + gx"}
    for p, (w, d) in (("x", ("xw", "xd")), ("y", ("yw", "yd")), ("b", ("bw", "bd"))):
        P[p + "hw"], P[p + "hd"] = f"{w} / 2", f"{d} / 2"
    F = {"base": _plate("b"), "ycar": _plate("y"), "xcar": _plate("x")}
    if lay:
        for k, c in SP.cuts(lay).items():
            F[k]["features"] += SP.features(c)
    return {"name": req.get("name", "xy_stage"), "params": P,
            "parts": {k: {"features": F[k], "material": "aluminium", "mesh": [0.05, 0.4]} for k in ("base", "ycar", "xcar")},
            "joints": [{"name": "ymove", "kind": "prismatic", "parent": "base", "child": "ycar", "origin": [0, 0, "zy"], "axis": [0, 1, 0], "limits": [-ty / 2, ty / 2]},
                       {"name": "xmove", "kind": "prismatic", "parent": "ycar", "child": "xcar", "origin": [0, 0, "zx"], "axis": [1, 0, 0], "limits": [-tx / 2, tx / 2]}]}


def layout(req, rails, motors, bt):
    tx, ty = float(req["x_travel_mm"]), float(req["y_travel_mm"])
    return {**SP.layout(tx, ty, motors, rails, float(bt), float(req.get("_yt_mm", SP.YT)), float(req.get("_xt_mm", SP.XT))), "tx": tx, "ty": ty}


def undrilled(req, rails, motors):
    """-> (the same plates without their holes, {plate: cuts}): a preview cuts all of a plate's holes in one go, several times quicker than feature by feature"""
    d = build_design(req, rails, motors)
    keep = lambda job: {**job, "features": job["features"][:2]}
    return {**d, "parts": {k: {**p, "features": keep(p["features"])} for k, p in d["parts"].items()}}, SP.cuts(layout(req, rails, motors, d["params"]["bt"]))


def _spec(req, axis, motor, lead, pitch, moving_parts, loads, mass_moving, cur):
    from . import vendor as V
    from . import friction_data as FD
    tr = {"kind": "screw", "lead_mm": lead, "pitch_dia_mm": V.trapezoidal_pitch_diameter_mm(8.0, pitch),
          "mu": list(req.get("friction_mu", FD.mu_range(*req.get("screw_nut", ["steel", "bronze", "dry"])))),
          "mu_source": "friction_data.py: steel screw on bronze nut, dry (Shigley 8th ed. / Rothbart via amesweb); give friction_mu or screw_nut to change",
          "rolling_mu": float(req.get("rolling_mu", FD.ROLLING_MU)), "moving_mass_kg": mass_moving}
    f = float(req.get("process_force_n", 0.0))
    ax = [f, 0, 0] if axis == "x" else [0, f, 0]
    half = float(req[f"{axis}_travel_mm"]) / 2
    return {"name": f"{axis}_axis", "joint": f"{axis}move", "profile": {"from": -half, "to": half, "accel": float(req["accel_mm_s2"]), "vmax": float(req["max_speed_mm_s"])},
            "parts": moving_parts, "lumped": [{"part": p, "mass_kg": kg, "point": [0, 0, 0], "rg_mm": 60.0} for p, kg in loads],
            "loads": [{"part": "xcar", "world_point": [0, 0, 0], "force": ax}] if f else [], "motor": {"name": motor, "current_a": cur}, "transmission": tr}


def trim_current(amps, rated, margin, need):
    """the run current, A, once the motor is known: torque goes with current (the same scaling vendor.pullout_nm uses), so this much of it still has the margin. In steps of 0.05 A, rounded up"""
    return min(amps, max(math.ceil(20 * amps * need * SPARE_TORQUE / margin - 1e-9) / 20, math.ceil(20 * LEAST_CURRENT * rated - 1e-9) / 20))


def _beam(width, seat, t):
    """the width of a plate that counts as a beam, when a strip `seat` wide is milled down to SP.SEAT: that strip counts only as the thinner plate does"""
    return width - seat * (1 - (SP.SEAT / t) ** 3) if t > SP.SEAT else width


def sag_mm(load_n, span, width, thick, e_mpa):
    """a plate held at two edges with its whole load in the middle: F L^3 / (48 E I)"""
    return load_n * span ** 3 / (48 * e_mpa * (width * thick ** 3 / 12))


def stage(job, out, log, **opts):
    from . import design as DS, drives as DR, mates as MT, verify as VF, verbs as VB, vendor as V
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("x_travel_mm", "y_travel_mm", "payload_kg", "max_speed_mm_s", "accel_mm_s2"):
        if k not in req:
            raise BadJob(f"stage: requirements need {k!r}")
    GC.check_requirements("stage", req, positive=("x_travel_mm", "y_travel_mm", "max_speed_mm_s", "accel_mm_s2", "max_plate_deflection_mm"), zero_ok=("payload_kg", "process_force_n", "process_force_height_mm", "resolution_mm", "rolling_mu"),
                          factors=("required_margin", "rail_static_factor"), fractions=("run_current_fraction",), known=("motors", "friction_mu", "screw_nut",))
    nut, mu = req.get("screw_nut", ["steel", "bronze", "dry"]), req.get("friction_mu", [0.1, 0.1])
    if not isinstance(nut, (list, tuple)) or len(nut) != 3:
        raise BadJob(f"stage: screw_nut is [screw, nut, lubrication], got {nut!r}")
    if not (isinstance(mu, (list, tuple)) and len(mu) == 2 and all(isinstance(x, (int, float)) and x > 0 for x in mu)):
        raise BadJob(f"stage: friction_mu is [low, high], two numbers above zero, got {mu!r}")
    unknown = [k for k in req.get("motors", []) if k not in V.PULLOUT]
    if unknown or not req.get("motors", ["x"]):
        raise BadJob(f"stage: motors must be named in the vendor chart table {sorted(V.PULLOUT)}; unknown: {unknown or 'none given'}")
    os.makedirs(out, exist_ok=True)
    design = build_design(req)
    mech, built = DS.build_design(design)
    payload = float(req["payload_kg"])
    m_x, m_y = MT.part_mass_kg(mech, "xcar"), MT.part_mass_kg(mech, "ycar")
    # the two carriages: the thinnest of the listed plates that stays flat under what it carries. The guides, motor and screw that ride along aren't chosen yet, so they are allowed for (our guess, on
    # the heavy side: 1 kg on the top plate, 3 kg and 3 kg more for each metre of travel on the middle one); the record's rows below use their real weight
    from . import materials as MAT1
    E1, Fp1, res1 = MAT1.MATERIALS["6061_T6"]["E"] * 1000.0, float(req.get("process_force_n", 0.0)), float(req.get("resolution_mm", 0.0))
    dmax1, tx1 = float(req.get("max_plate_deflection_mm", res1 if res1 else 0.01)), float(req["x_travel_mm"])
    ride = 4.0 + 3.0 * tx1 / 1000.0
    load_x = lambda t: (m_x * t / SP.XT + 1.0 + payload) * 9.81 + Fp1
    xt = next((t for t in (SP.XT, 12.0, 15.0, 20.0, 25.0) if sag_mm(load_x(t), SP.XW, SP.XW, t, E1) <= 0.9 * dmax1), None)
    load_y = lambda t: load_x(xt) + (m_y * t / SP.YT + ride) * 9.81
    yt = xt and next((t for t in (SP.YT, 15.0, 20.0, 25.0) if sag_mm(load_y(t), 160.0, _beam(tx1 + SP.XW + 20.0, 67.0, t), t, E1) <= 0.9 * dmax1), None)
    if yt is None:
        raise BadJob(f"stage: even 25 mm carriage plates sag more than {dmax1:g} mm under {payload:g} kg and {Fp1:.0f} N; lower the payload or the process force, or allow more with max_plate_deflection_mm")
    if (xt, yt) != (SP.XT, SP.YT):
        req = {**req, "_xt_mm": xt, "_yt_mm": yt}
        design = build_design(req)
        mech, built = DS.build_design(design)
        m_x, m_y = MT.part_mass_kg(mech, "xcar"), MT.part_mass_kg(mech, "ycar")
    # base plate thickness: smallest of 15, 20, 25, 30 mm whose sag (simply supported on its long edges, see below) is within the limit; a first guess, without the base's own weight; the row below counts it and may pick a thicker one
    from . import materials as MAT0
    E0 = MAT0.MATERIALS["6061_T6"]["E"] * 1000.0
    Fp0 = float(req.get("process_force_n", 0.0))
    res0 = float(req.get("resolution_mm", 0.0))
    dmax0 = float(req.get("max_plate_deflection_mm", res0 if res0 else 0.01))
    bw0, bd0 = 120.0 + float(req["x_travel_mm"]) + 20.0 + 40.0, float(req["y_travel_mm"]) + 140.0 + 20.0
    sp0, wd0 = max(bw0, bd0), min(bw0, bd0)
    W0 = (m_x + m_y + payload) * 9.81 + Fp0
    bt0 = next((t for t in (15.0, 20.0, 25.0, 30.0) if W0 * sp0 ** 3 / (48 * E0 * (wd0 * t ** 3 / 12)) <= dmax0), None)
    if bt0 is None:          # it used to go on with 30 mm and return a design that fails its own record
        raise BadJob(f"stage: even a 30 mm base plate sags more than {dmax0:g} mm between its edges under {W0:.0f} N; shorten the travels, lower the payload or allow more with max_plate_deflection_mm")
    if bt0 != 15.0:
        req = {**req, "_base_thickness_mm": bt0}
        design = build_design(req)
        mech, built = DS.build_design(design)
        m_x, m_y = MT.part_mass_kg(mech, "xcar"), MT.part_mass_kg(mech, "ycar")
    need = {a: float(req.get("required_margin", 1.5)) for a in "xy"}
    motors = req.get("motors", ["17HS19-2004S1", "23HS30-2804S"])
    frac = float(req.get("run_current_fraction", 0.7))
    table, chosen = [], {}
    moved = {"x": (["xcar"], m_x + payload), "y": (["ycar", "xcar"], m_x + m_y + payload)}

    def choose(axis, asked):
        """the smallest motor that has the margin with any screw, on its best screw"""
        parts, mass = moved[axis]
        for motor in motors:
            cur = round(frac * V.PULLOUT[motor]["rated_a"], 2)
            cands = []
            for lead, pitch in LEADS:
                old = next((r for r in table if (r["axis"], r["motor"], r["lead_mm"]) == (axis, motor, lead)), None)
                if old is None:
                    spec = _spec(req, axis, motor, lead, pitch, parts, [("xcar", payload)], mass, cur)
                    try:
                        r = DR.check_drive(mech, spec)
                        old = {"axis": axis, "motor": motor, "lead_mm": lead, "run_current_a": cur, "margin": float(r["margin"]), "within_chart": bool(r.get("within_chart", False)), "rpm_max": r.get("motor_rpm_max"), "spec": spec, "margin_exact": float(r.get("margin_exact", r["margin"]))}
                    except Exception as e:
                        old = {"axis": axis, "motor": motor, "lead_mm": lead, "run_current_a": cur, "margin": 0.0, "within_chart": False, "error": str(e)[:100], "spec": spec}
                    table.append(old)
                    log("drive_tried", axis=axis, motor=motor, lead=lead, margin=old["margin"], passes=bool(old["within_chart"] and old.get("margin_exact", 0.0) >= asked))
                old["pass"] = bool(old["within_chart"] and old.get("margin_exact", 0.0) >= asked)
                cands.append(old)
            ok = [c for c in cands if c["pass"]]
            if ok:
                return max(ok, key=lambda c: c["margin"])
        raise BadJob(f"stage: no listed motor and screw drives the {axis} axis at {req.get('required_margin', 1.5)}x margin; see the candidate table in stage_candidates.json")

    fs, Fp = float(req.get("rail_static_factor", 2.0)), float(req.get("process_force_n", 0.0))

    def blocks(load_x, load_y):
        """the smallest HIWIN MG block for each axis whose static ratings cover a quarter of the load, N, times the chosen factor"""
        M = Fp * float(req.get("process_force_height_mm") or 0.0) / 1000.0
        return {ax: next((k for k in SP.GUIDES if W / 4 * fs <= V.RAIL_BLOCKS[k]["C0_kN"] * 1000.0 and M <= 4 * min(V.RAIL_BLOCKS[k]["MP_nm"], V.RAIL_BLOCKS[k]["MR_nm"]) / fs), "MGN15H") for ax, W in (("x", load_x), ("y", load_y))}

    hx, hy, rails = 0.0, 0.0, None
    for again in range(4):                                   # the brackets, rails and motor ride on the stage too: weigh them, and choose again if that changes anything
        was = {a: c["motor"] for a, c in chosen.items()}, rails
        chosen = {a: choose(a, need[a]) for a in "xy"}
        rails = blocks((m_x + hx + payload) * 9.81 + Fp, (m_x + m_y + hx + hy + payload) * 9.81 + Fp)
        names = {a: c["motor"] for a, c in chosen.items()}
        if (names, rails) != was:
            lay = layout(req, rails, names, bt0)
            hx = SP.weight_kg("x", lay["x"], "carriage")
            hy = SP.weight_kg("x", lay["x"], "plate") + SP.weight_kg("y", lay["y"], "carriage") + m_y * (lay["plates"]["yd"] / 140.0 - 1)
        full, short = {}, False
        for a, loads in (("x", [("xcar", payload + hx)]), ("y", [("xcar", payload + hx), ("ycar", hy)])):
            c = chosen[a]
            full[a] = _spec(req, a, c["motor"], c["lead_mm"], dict(LEADS)[c["lead_mm"]], moved[a][0], loads, moved[a][1] + hx + (hy if a == "y" else 0.0), c["run_current_a"])
            kg = moved[a][1]
            if c["margin_exact"] * kg / (kg + hx + (hy if a == "y" else 0.0)) >= need[a]:          # torque grows no faster than the weight moved, so this much margin settles it
                continue
            r = DR.check_drive(mech, full[a])
            if r["margin_exact"] < need[a]:
                need[a], short = need[a] * 1.02 * c["margin_exact"] / max(r["margin_exact"], 1e-3), True
        if not short and (names, rails) == was:
            break
    if "run_current_fraction" not in req:
        for a in "xy":
            r, c = DR.check_drive(mech, full[a]), chosen[a]
            amps = trim_current(c["run_current_a"], V.PULLOUT[c["motor"]]["rated_a"], r["margin_exact"], float(req.get("required_margin", 1.5)))
            if amps < c["run_current_a"]:
                k = amps / c["run_current_a"]
                chosen[a] = {**c, "run_current_a": amps, "margin_exact": c["margin_exact"] * k, "margin": round(c["margin_exact"] * k, 2)}
                full[a]["motor"] = {**full[a]["motor"], "current_a": amps}
    for axis, best in chosen.items():
        log("axis", axis=axis, motor=best["motor"], lead=best["lead_mm"], margin=round(best["margin"], 2))
    res = float(req.get("resolution_mm", 0.0))
    formulas = []
    for axis, c in chosen.items():
        ppr = V.PULLOUT[c["motor"]]["ppr"]
        formulas.append({"name": f"{axis} step resolution", "expr": f"{c['lead_mm']} / {ppr}", "limit": res if res else 1.0, "op": "<=", "unit": "mm", "source": f"lead / driver pulses per rev ({ppr}, vendor.py); no backlash or lead error included"})
    # frame stiffness: each carriage plate is treated as a simply supported beam between its two guide blocks, centre load (Euler-Bernoulli: d = F L^3 / (48 E I), I = b t^3 / 12).
    # The guide blocks sit at the plate edges (rails are not modelled), so this is an upper bound on the plate's own sag, not the rail or block deflection.
    from . import materials as MAT
    E_mpa = MAT.MATERIALS["6061_T6"]["E"] * 1000.0
    Fp = float(req.get("process_force_n", 0.0))
    dmax = float(req.get("max_plate_deflection_mm", res if res else 0.01))
    P = design["params"]
    xb = SP.BRACKET[lay["x"]["frame"]]
    plates = (("x", float(P["xd"]), float(P["xw"]), float(P["xt"]), (m_x + hx + payload) * 9.81 + Fp, "the top plate, the payload and the process force"),
              ("y", float(lay["plates"]["yd"]), round(_beam(120.0 + float(req["x_travel_mm"]) + 20.0, xb["foot"] - xb["gap"] + 1, float(P["yt"])), 2), float(P["yt"]), (m_x + m_y + hx + hy + payload) * 9.81 + Fp, "both carriages with what is fixed to them, the payload and the process force"))
    for nm, span, width, thick, W_, what_ in plates:
        formulas.append({"name": f"{nm} carriage plate sag under what it carries", "expr": f"{W_} * {span} ** 3 / (48 * {E_mpa} * ({width} * {thick} ** 3 / 12))", "limit": dmax, "op": "<=", "unit": "mm",
                         "source": f"simply supported beam, centre load {W_:.1f} N ({what_}), 6061-T6 E {E_mpa / 1000:g} GPa, span {span:g} mm, width {width:g} mm, thickness {thick:g} mm; plate only, guides and blocks not modelled"})
    # base plate: carries everything that moves, the payload and the process force, simply supported along its two far edges (span = the longer side, the conservative choice). The seat milled
    # for the motor bracket in a plate over 15 mm thins it there: that much of its width counts only as the thinner plate does
    bw, bd = lay["plates"]["bw"], lay["plates"]["bd"]
    span, wide = max(bw, bd), min(bw, bd)
    Wb = (m_x + m_y + hx + hy + payload) * 9.81 + Fp
    b_ = SP.BRACKET[lay["y"]["frame"]]
    seat = b_["foot"] - b_["gap"] + 1 if bw >= bd else b_["wide"] + 2
    width_at = lambda t: _beam(wide, seat, t)
    own = lambda t: bw * bd * t * 1e-9 * MAT.MATERIALS["6061_T6"]["rho"] * 9.81
    mid = lambda t: Wb + 0.625 * own(t)          # a weight W spread evenly over a beam sags it 5 W L^3 / (384 E I), five eighths of what W does in the middle (the two beam formulas in any handbook)
    sag_at = lambda t: mid(t) * span ** 3 / (48 * E_mpa * (width_at(t) * t ** 3 / 12))
    sizes = [t for t in (15.0, 20.0, 25.0, 30.0) if t >= bt0 and sag_at(t) <= dmax]
    bt = next((t for t in sizes if sag_at(t) <= 0.9 * dmax), sizes[-1] if sizes else None)          # a plate's loose corners dip a little further than a beam's middle: keep a tenth in hand where the list allows
    if bt is None:
        raise BadJob(f"stage: even a 30 mm base plate sags more than {dmax:g} mm between its edges under {Wb:.0f} N and its own weight; shorten the travels, lower the payload or allow more with max_plate_deflection_mm")
    req = {**req, "_base_thickness_mm": bt}
    lay = layout(req, rails, names, bt)
    width = round(width_at(bt), 2)
    formulas.append({"name": "base plate sag under carriages, payload and process force", "expr": f"{mid(bt)} * {span} ** 3 / (48 * {E_mpa} * ({width} * {bt} ** 3 / 12))", "limit": dmax, "op": "<=", "unit": "mm",
                     "source": f"simply supported beam, centre load {mid(bt):.1f} N (both carriages with their rails, motor and brackets, the payload and the process force, and 5/8 of the plate's own {own(bt):.1f} N, spread evenly), 6061-T6, span {span:g} mm, width {width:g} mm, thickness {bt:g} mm; the base stands on two bars under its edges"})
    # linear guide blocks: two rails with two blocks each on both axes (the rails are not drawn); smallest HIWIN MG block whose static rating covers the load times the chosen factor.
    # Load per block = (weight carried + process force) / 4, no moment (the force's height above the rail is not known here), so this is a screen, not a guide selection.
    for ax, carried in (("x", (m_x + hx + payload) * 9.81 + Fp), ("y", (m_x + m_y + hx + hy + payload) * 9.81 + Fp)):
        P_blk, pick = carried / 4.0, rails[ax]
        h_mm = req.get("process_force_height_mm")
        if h_mm and Fp:          # with no force there is no moment, and nothing was checked
            # process force acting horizontally at h above the rail tops, along the axis (pitch moment on the blocks) or across it (roll): the pair of blocks on one rail shares the moment as a
            # couple over the block spacing, which is unknown here, so the whole moment is compared with the four blocks' summed static pitch/roll ratings (a loose bound, stated)
            for mk, mname in (("MP_nm", "pitch"), ("MR_nm", "roll")):
                M = Fp * float(h_mm) / 1000.0
                lim = 4 * V.RAIL_BLOCKS[pick][mk] / fs
                formulas.append({"name": f"{ax} guide block static {mname} moment ({pick})", "expr": f"{M} / {lim}", "limit": 1.0, "op": "<=", "unit": "",
                                 "source": f"process force {Fp:g} N at {float(h_mm):g} mm above the rail gives {M:.3f} N m, against the four blocks' summed static {mname} rating {V.RAIL_BLOCKS[pick][mk]} N m each (HIWIN G99TE24-2410) divided by the chosen factor {fs:g}; a loose bound (couple over the block spacing not used)"})
        formulas.append({"name": f"{ax} guide block static utilisation ({pick})", "expr": f"{P_blk} * {fs} / {V.RAIL_BLOCKS[pick]['C0_kN'] * 1000.0}", "limit": 1.0, "op": "<=", "unit": "",
                         "source": f"HIWIN {pick} basic static load rating C0 {V.RAIL_BLOCKS[pick]['C0_kN']} kN (catalogue G99TE24-2410) against {P_blk:.1f} N per block (4 blocks) times a chosen static factor {fs:g}; the factor is not from the catalogue, moments and life are not checked"})
    for ax, kg in (("x", m_x + hx + payload), ("y", m_x + m_y + hx + hy + payload)):
        push = kg * float(req["accel_mm_s2"]) / 1000.0 + Fp + float(req.get("rolling_mu", 0.004)) * kg * 9.81
        formulas.append({"name": f"{ax} screw support takes the thrust", "expr": f"{SP.PILLOW['axial_n']} / {push}", "limit": 2.0, "op": ">=", "unit": "x",
                         "source": f"igus KSTM-08 static axial strength {SP.PILLOW['axial_n']:g} N (igus igubal catalogue) against {push:.1f} N: {kg:.2f} kg at {float(req['accel_mm_s2']):g} mm/s2, the process force and rolling friction; the factor 2 is our choice, and wear of the plastic is not checked"})
    design = build_design(req, rails, names)                 # the same plates, at their real height and with their holes. The plates' weights leave the holes out, which is the heavy side
    mech, built = DS.build_design(design)
    log("fitting")
    fits = SP.fit(lay, {a: c["lead_mm"] for a, c in chosen.items()}, {k: (q.mesh.vertices, q.mesh.faces) for k, q in mech.parts.items()})
    formulas += [{"name": "bought parts and screws clear everything through both travels", "expr": f"{fits['worst'][0]}", "limit": SP.LIMIT, "op": "<=", "unit": "mm3",
                  "source": f"largest shared volume of any two parts, {fits['pairs']} pairs at 5 places along each travel" + (f", between {fits['worst'][1]} and {fits['worst'][2]}" if fits["worst"][0] else "") + f"; brackets, supports, collars, couplings, nuts and screws at their makers' sizes; {SP.LIMIT:g} mm3 allows for round parts drawn with flat sides. Wires are not included"},
                 {"name": "every screw has its hole", "expr": f"{fits['in_their_holes']} / {fits['screws']}", "limit": 1.0, "op": ">=", "unit": "x",
                  "source": f"{fits['screws']} screws: each passes through a clear hole, and where it ends in a made part the tap drill is there and the thread is at least one diameter deep" + (f"; astray: {', '.join(fits['astray'][:6])}" if fits["astray"] else "")}]
    man = {"name": design["name"], "revision": "r1", "design": design["name"] + ".design.json", "requirements": [],
           "stages": {"clash": {"n": 9},
                      "drives": [full[a] for a in ("x", "y")],
                      "thermal": [{"name": f"{a} motor winding at {chosen[a]['run_current_a']} A", "kind": "motor_winding", "motor": chosen[a]["motor"], "current_a": chosen[a]["run_current_a"], "ambient_c": 35} for a in ("x", "y")
                                  if chosen[a]["motor"] in __import__("phlasma.cad.materials", fromlist=["MOTORS"]).MOTORS],
                      "formulas": formulas}}
    json.dump(design, open(os.path.join(out, man["design"]), "w"), indent=1)
    json.dump(man, open(os.path.join(out, design["name"] + ".verify.json"), "w"), indent=1)
    json.dump([{k: v for k, v in r.items() if k != "spec"} for r in table], open(os.path.join(out, "stage_candidates.json"), "w"), indent=1)
    ver = VF.verify({**man, "_dir": out}, os.path.join(out, "verify"), log)
    files = {}
    what, title = _say(lay), {"base": "Base plate", "ycar": "Y carriage", "xcar": "X carriage"}
    for pn in built:
        nm = mech._design_names
        w, d, t_ = (float(nm[pn[0] + k]) for k in "wdt")
        dims = [DL.size("Width", w, (-w / 2, -d / 2, t_), (w / 2, -d / 2, t_), "bottom"), DL.size("Depth", d, (w / 2, -d / 2, t_), (w / 2, d / 2, t_), "right"), DL.size("Thickness", t_, (-w / 2, -d / 2, 0), (-w / 2, -d / 2, t_), "left")]
        if pn != "xcar":
            a, flip = ("y", True) if pn == "base" else ("x", False)
            sd, pts = lay[a]["side"], sorted(SP.place(a, *q) for q in lay[a]["rail"])
            dims.append(DL.size(f"Between {a.upper()} rails", 2 * sd, (-sd, pts[0][1], t_) if flip else (pts[0][0], -sd, t_), (sd, pts[0][1], t_) if flip else (pts[0][0], sd, t_), "top" if flip else "left"))
        f, _ = DL.part(out, pn, built[pn]["solid"], title[pn], dims, info=what[pn] + " Break sharp edges 0.5 mm.", log=log, material="6061_T6", thickness=t_, finish="profile")
        files.update(f)
        pts = _outline(pn, lay)
        ids = [f"p{i}" for i in range(len(pts))]
        ln = {f"l{i}": [ids[i], ids[(i + 1) % len(ids)]] for i in range(len(ids))}
        sk = {"points": dict(zip(ids, map(list, pts))), "lines": ln, "constraints": [{"type": "fix", "p": i, "x": x, "y": y} for i, (x, y) in zip(ids, pts)], "profile": {"outer": list(ln), "thickness_mm": t_, "min_web_mm": 0}}
        os.makedirs(os.path.join(out, "cut", pn), exist_ok=True)
        r = VB.sketch(sk, os.path.join(out, "cut", pn), log)
        files[f"{pn}_cut_dxf"] = r["outputs"].get("profile_dxf")
        if files[f"{pn}_cut_dxf"]:
            files[f"{pn}_holes_dxf"] = os.path.join(out, f"{pn}.holes.dxf")
            DL.hole_marks(files[f"{pn}_cut_dxf"], built[pn]["solid"], files[f"{pn}_holes_dxf"])
    for pn, (name, make, many, info, dims, thick) in SP.made(lay).items():
        f, _ = DL.part(out, pn, make(), name, dims, info=info, log=log, material="6061_T6", quantity=many, **({"thickness": thick} if thick else {}))
        files.update(f)
    files.update(DL.lists(out, SP.buy(lay, chosen), SP.todo(lay)))
    ok = bool(ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"])
    summary = {"requirements": req, "chosen": {a: {k: v for k, v in c.items() if k != "spec"} for a, c in chosen.items()}, "rail_blocks": rails, "masses_kg": {"xcar": round(m_x, 3), "ycar": round(m_y, 3), "payload": payload, "hardware_x": round(hx, 3), "hardware_y": round(hy, 3)}, "base_beam_width_mm": width, "base_own_weight_n": own(bt), "screw_height_mm": {a: lay[a]["axis"] for a in "xy"}, "fit": fits,
               "verified": ok, "files": files, "verify_outputs": ver["outputs"], "candidates": len(table)}
    json.dump(summary, open(os.path.join(out, "stage.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "stage.json"), "candidates": os.path.join(out, "stage_candidates.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": {"stage_verified": {"pass": ok}}, "metrics": {a: f"{c['motor']} lead {c['lead_mm']} margin {c['margin']:.2f}" for a, c in chosen.items()}}


def _outline(pn, lay):
    """a plate's outline for cutting, counter-clockwise, with the notches a NEMA 23 bracket's two ribs need"""
    p = lay["plates"]
    w, d = p[pn[0] + "w"] / 2, p[pn[0] + "d"] / 2
    notch = [b for c in SP.cuts(lay)[pn] if c["id"].endswith("bracket_notches") for b in c["boxes"]]
    pts = [(-w, -d), (w, -d), (w, d)]
    if pn == "base":                                         # cut into the back edge, walked from right to left
        for x0, x1, y0, _ in sorted(notch, reverse=True):
            pts += [(x1, d), (x1, y0), (x0, y0), (x0, d)]
    pts.append((-w, d))
    if pn == "ycar":                                         # and into the left edge, from the back to the front
        for _, x1, y0, y1 in sorted(notch, key=lambda q: -q[2]):
            pts += [(-w, y1), (x1, y1), (x1, y0), (-w, y0)]
    return [(float(x), float(y)) for x, y in pts]


def _say(lay):
    """what to do to each plate, for its drawing"""
    x, y, p = lay["x"], lay["y"], lay["plates"]

    def seat(g, t):
        b = SP.BRACKET[g["frame"]]
        return f" Mill the motor bracket's seat in the underside: {b['wide'] + 2:g} wide on the centre line, {b['foot'] - b['gap'] + 1:g} mm in from the motor's edge, {t - SP.SEAT:g} deep." if t > SP.SEAT else ""
    how = lambda d, plate: (lambda t: f"{t[0]:g} mm of full thread in holes drilled {t[1]:g} deep" if t else "through")(SP.threaded(d, plate))
    low = lambda a, g: f"Tap M3, {how(3, g['t_low'])}: {len(g['rail'])} for the {a} rails. Tap M4, {how(4, g['t_low'])}: 4 for the screw supports. Tap M4, through: 4 for the motor bracket."
    up = lambda a, g: f"For the {a} blocks: 16 holes {SP.CLEAR[3]:g}, counterbored {SP.BORE[3]:g} by {g['sink']:g} deep. For the nut bracket: 2 holes {SP.CLEAR[4]:g}, counterbored {SP.BORE[4]:g} by 4.4 deep."
    base = low("Y", y) + f" For the bars: 6 holes {SP.CLEAR[5]:g}, counterbored {SP.BORE[5]:g} by 5.7 deep." + seat(y, p["bt"])
    return {"base": base, "ycar": low("X", x) + " " + up("Y", y) + seat(x, p["yt"]), "xcar": up("X", x)}
