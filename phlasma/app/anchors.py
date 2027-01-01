"""Where each dimension sits on the part: label, value, the two world points it spans, and the input it edits. Also the run's headline results.

A dim: {"id", "label", "value", "unit", "a": [x,y,z], "b": [x,y,z], "off": [x,y,z] (push the line this way, mm), "input": input key or null, "kind"} and, when they apply,
"pin" (a size the solver chose that the generator will hold when the job gives it), "step" (the smallest change the generator keeps) and "at_least" (the
input is a floor: raising it makes the size bigger, lowering it may not make it smaller).
Every function here lays its lines on separate levels, `g` apart, so that no two lines meet (tests/test_app_view.py measures it)."""


def dim(id_, label, value, a, b, off, input_=None, unit="mm", kind="linear", **kw):
    return {"id": id_, "label": label, "value": round(float(value), 3), "unit": unit, "a": [float(x) for x in a], "b": [float(x) for x in b], "off": [float(x) for x in off], "input": input_, "kind": kind, **kw}


def res(label, value, unit="", dp=None):
    """a result, rounded to what it means: whole numbers from 100 up, three figures below"""
    if isinstance(value, str):
        return {"label": label, "value": value, "unit": unit}
    v = float(value)
    v = round(v, dp) if dp is not None else (round(v) if abs(v) >= 100 else float(f"{v:.3g}"))
    return {"label": label, "value": int(v) if v == int(v) else v, "unit": unit}


def span(*sizes):
    """how far apart dimension lines sit on a part of this size"""
    return round(max(6.0, 0.09 * max(sizes)), 1)


def clamp(job, s, n, parts):
    a, t, O, T, H, W, d, L = (n[k] for k in ("a", "t", "O", "T", "H", "W", "d", "L"))
    g, top = span(W, H), O + a + L
    dims = [dim("opening", "Opening", O, (W, a, t), (W, a + O, t), (g, 0, 0), "opening_mm"), dim("throat", "Throat", T, (a, a, t), (a + T, a, t), (0, -a - g, 0), "throat_mm"),
            dim("arm", "Frame width", a, (0, H, t), (a, H, t), (0, g, 0), pin="a_mm", step=0.5), dim("thickness", "Plate", t, (0, H, 0), (0, H, t), (-g, 0, 0), pin="t_mm", step=0.5), dim("screw", "Screw", d, (a + T - d / 2, top, t / 2), (a + T + d / 2, top, t / 2), (0, 0.6 * g, 0), kind="diameter")]
    sc = s.get("screw") or {}
    out = [res("Screw", f"{sc['name']}, class 8.8")] if sc else []
    if s.get("frame_mass_kg"):
        out += [res("Frame weight", s["frame_mass_kg"] * 1000, "g"), res("Force at full hand torque", sc["f_hand_n"], "N"), res("Screw proof load", sc["proof_n"], "N")]
    return dims, out


def stage(job, s, n, parts):
    bw, bd, bt, yd, yt, xw, xt, tx, ty = (float(n[k]) for k in ("bw", "bd", "bt", "yd", "yt", "xw", "xt", "tx", "ty"))
    g, top = span(bw, bd), bt + yt + xt
    dims = [dim("x_travel", "X travel", tx, (-tx / 2, -bd / 2, bt), (tx / 2, -bd / 2, bt), (0, -g, 0), "x_travel_mm"), dim("y_travel", "Y travel", ty, (bw / 2, -ty / 2, bt), (bw / 2, ty / 2, bt), (g, 0, 0), "y_travel_mm"),
            dim("width", "Width", bw, (-bw / 2, -bd / 2, 0), (bw / 2, -bd / 2, 0), (0, -2.2 * g, 0)), dim("depth", "Depth", bd, (bw / 2, -bd / 2, 0), (bw / 2, bd / 2, 0), (2.2 * g, 0, 0)),
            dim("height", "Height", top, (-bw / 2, -bd / 2, 0), (-bw / 2, -bd / 2, top), (-g, 0, 0)), dim("top", "Top plate", xw, (-xw / 2, xw / 2, top), (xw / 2, xw / 2, top), (0, 0, g))]
    out = []
    c = s.get("chosen") or {}
    for ax in ("x", "y"):
        if ax in c:
            out += [res(f"{ax.upper()} motor", c[ax]["motor"]), res(f"{ax.upper()} screw lead", c[ax]["lead_mm"], "mm")]
    if s.get("masses_kg"):
        out += [res("Guide blocks", s["rail_blocks"]["x"] if s["rail_blocks"]["x"] == s["rail_blocks"]["y"] else f"{s['rail_blocks']['x']} in X, {s['rail_blocks']['y']} in Y"), res("Moving weight", sum(s["masses_kg"].values()), "kg")]
    return dims, out


def spring(job, s, n, parts):
    d, D, L0, y = float(s["wire_mm"]), float(s["mean_diameter_mm"]), float(s["free_length_mm"]), float(job["deflection_mm"])
    R, hole = (D + d) / 2, float(job["max_od_mm"])
    g = span(L0, hole)
    dims = [dim("free", "Free length", L0, (-R, 0, 0), (-R, 0, L0), (-g, 0, 0)), dim("squeeze", "Squeezed by", y, (R, 0, L0 - y), (R, 0, L0), (g, 0, 0), "deflection_mm"),
            dim("outside", "Outside", D + d, (-R, 0, L0), (R, 0, L0), (0, 0, g), kind="diameter"), dim("hole", "Hole it must fit", hole, (-hole / 2, 0, L0), (hole / 2, 0, L0), (0, 0, 2.2 * g), "max_od_mm", kind="diameter"),
            dim("inside", "Inside", D - d, (-(D - d) / 2, 0, 0), ((D - d) / 2, 0, 0), (0, 0, -g), kind="diameter")]
    return dims, [res("Wire", d, "mm"), res("Coils", s["total_coils"]), res("Stiffness", s["rate_n_per_mm"], "N/mm"), res("Length when shut", s["solid_length_mm"], "mm"), res("Force when shut", s["force_at_solid_n"], "N")]


def shaft_bearing(job, s, n, parts):
    b, d, L, a = s["bearing_data"], float(s["shaft_diameter_mm"]), float(job["span_mm"]), float(job.get("load_position", 0.5))
    D, B = float(b["D"]), float(b["B"])
    h, end = (D + 16) / 2, (L + 2 * B + 10) / 2
    g = span(L, D)
    dims = [dim("span", "Between bearings", L, (-L / 2, -h, -h), (L / 2, -h, -h), (0, -g, 0), "span_mm"), dim("length", "Shaft length", 2 * end, (-end, -h, -h), (end, -h, -h), (0, -2.2 * g, 0)),
            dim("shaft", "Shaft", d, (-end, -d / 2, 0), (-end, d / 2, 0), (-g, 0, 0), "min_bore_mm", kind="diameter", at_least=True), dim("load", "Bearing to load", a * L, (-L / 2, 0, h), (-L / 2 + a * L, 0, h), (0, 0, g)),
            dim("bearing", "Bearing", D, (L / 2, -D / 2, h), (L / 2, D / 2, h), (0, 0, 2.2 * g), kind="diameter")]
    return dims, [res("Bearings", f"two {s['bearing']}"), res("Bearing life", s["L10h"], "h", -2), res("Sag at the load", s["deflection_mm"], "mm"), res("Load on bearing 1", s["reactions_n"][0], "N"), res("Load on bearing 2", s["reactions_n"][1], "N"), res("Peak bending stress", s["bending_stress_mpa"], "MPa")]


def screw_jack(job, s, n, parts):
    d, L = float(s["geometry"]["d"]), float(job["stroke_mm"])
    w, z = 1.25 * d, 20.0
    motor = next((p for p in parts if p["id"] == "motor"), None)
    g = span(L + 40)
    dims = [dim("stroke", "Stroke", L, (w, 0, z), (w, 0, z + L), (g, 0, 0), "stroke_mm"), dim("screw", "Screw", d, (-d / 2, 0, L + 40), (d / 2, 0, L + 40), (0, 0, g), kind="diameter"), dim("length", "Screw length", L + 40, (-d / 2, 0, 0), (-d / 2, 0, L + 40), (-g - w, 0, 0)),
            dim("nut", "Nut", 2 * w, (-w, -w, z - 0.75 * d), (w, -w, z - 0.75 * d), (0, -g, 0))]
    if motor:
        f, lo = motor["bbox"][1][0], 2 * motor["bbox"][0][2]
        dims += [dim("motor", "Motor", 2 * f, (-f, -f, lo), (f, -f, lo), (0, -g, 0)), dim("motor_length", "Motor length", -lo, (f, -f, lo), (f, -f, 0), (g, 0, 0))]
    return dims, [res("Screw", s["screw"]), res("Motor", s["motor"]), res("Torque to lift", s["raising_torque_nm"], "N m"), res("Motor gives", s["motor_torque_nm"], "N m"), res("Motor speed", s["rpm"], "rpm"), res("Buckles at", s["buckling_load_n"], "N", -1)]


def spur_gear(job, s, n, parts):
    (d1, d2), C, F, m = s["pitch_diameters_mm"], float(s["centre_distance_mm"]), float(s["face_width_mm"]), float(s["module_mm"])
    r1, r2 = d1 / 2 + m, d2 / 2 + m
    g = span(C + r1 + r2)
    dims = [dim("centres", "Centre distance", C, (0, 0, F), (C, 0, F), (0, -max(r1, r2) - g, 0)), dim("pinion", "Pinion pitch", d1, (0, -d1 / 2, F), (0, d1 / 2, F), (-r1 - g, 0, 0), kind="diameter"), dim("gear", "Gear pitch", d2, (C, -d2 / 2, F), (C, d2 / 2, F), (r2 + g, 0, 0), kind="diameter"),
            dim("face", "Face width", F, (C, r2, 0), (C, r2, F), (0, g, 0))]
    return dims, [res("Teeth", f"{s['pinion_teeth']} and {s['gear_teeth']}"), res("Module", m, "mm"), res("Ratio", s["ratio"], "to 1"), res("Gear torque, no losses", float(job["torque_nm"]) * s["ratio"], "N m"), res("Gear speed", float(job["pinion_rpm"]) / s["ratio"], "rpm"), res("Force between teeth", s["tangential_load_n"], "N")]


def pressure_vessel(job, s, n, parts):
    ro, t, tc, L, rb = (float(x) for x in (s["outer_radius_mm"], s["wall_mm"], s["cap_thickness_mm"], job["length_mm"], s["bolt_circle_radius_mm"]))
    rc, top = max(p["bbox"][1][0] for p in parts), L / 2 + tc
    g = span(L, 2 * rc)
    ri = ro - t
    dims = [dim("inside", "Inside", 2 * ri, (-ri, 0, top), (ri, 0, top), (0, 0, g), "inner_diameter_mm", kind="diameter"), dim("circle", "Bolt circle", 2 * rb, (-rb, 0, top), (rb, 0, top), (0, 0, 2.2 * g), kind="diameter"), dim("length", "Inside length", L, (rc, 0, -L / 2), (rc, 0, L / 2), (g, 0, 0), "length_mm"),
            dim("cap", "Cap", tc, (-rc, 0, L / 2), (-rc, 0, top), (-g, 0, 0)), dim("wall", "Wall", t, (-ro, 0, 0), (-ri, 0, 0), (0, -rc - g, 0), "min_wall_mm", at_least=True)]
    st = s["stresses_mpa"]
    return dims, [res("Bolts per cap", f"{s['bolts']} of M{float(job.get('bolt_d_mm', 6)):g}"), res("Push on each cap", s["end_force_n"], "N"), res("Stress in the wall", st["von_mises"], "MPa"), res("Stress in the caps", s["cap_stress_mpa"], "MPa"), res("Stress allowed", st["allowed"], "MPa")]


def shaft_key(job, s, n, parts):
    from .assembly import key_room
    d, ro, stub = key_room(job, s)
    b, h, L, hub = (float(x) for x in (s["key_width_mm"], s["key_height_mm"], s["key_length_mm"], job["hub_length_mm"]))
    g = span(stub, 2 * ro)
    dims = [dim("shaft", "Shaft", d, (-stub / 2, -d / 2, 0), (-stub / 2, d / 2, 0), (-g, 0, 0), "shaft_diameter_mm", kind="diameter"), dim("hub", "Hub length", hub, (-hub / 2, -ro, 0), (hub / 2, -ro, 0), (0, -g, 0), "hub_length_mm"),
            dim("key_length", "Key length", L, (-L / 2, 0, d / 2 + h / 2), (L / 2, 0, d / 2 + h / 2), (0, 0, h + g), "min_key_length_mm", at_least=True), dim("key_width", "Key width", b, (L / 2, -b / 2, d / 2 + h / 2), (L / 2, b / 2, d / 2 + h / 2), (0, 0, h + 2.2 * g)),
            dim("key_height", "Key height", h, (L / 2, 0, d / 2 - h / 2), (L / 2, 0, d / 2 + h / 2), ((stub - L) / 2 + g, 0, 0))]
    return dims, [res("Key", f"{b:g} by {h:g} by {L:g}", "mm"), res("Shear stress", s["shear_mpa"], "MPa"), res("Crushing stress", s["crushing_mpa"], "MPa"), res("Weakest part", s["weakest_part"])]


def boxdims(parts):
    """overall size of everything drawn: the fallback when a verb has no anchors of its own"""
    import numpy as np
    P = []
    for p in parts:
        M = np.array(p["pose"]).reshape(4, 4)
        lo, hi = np.array(p["bbox"])
        c = np.array([[x, y, z, 1] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        P.append((c @ M.T)[:, :3])
    if not P:
        return []
    P = np.vstack(P)
    lo, hi = P.min(0), P.max(0)
    g = 0.12 * float(max(hi - lo))
    return [dim("x", "Width", hi[0] - lo[0], (lo[0], lo[1], lo[2]), (hi[0], lo[1], lo[2]), (0, -g, 0)), dim("y", "Depth", hi[1] - lo[1], (hi[0], lo[1], lo[2]), (hi[0], hi[1], lo[2]), (g, 0, 0)), dim("z", "Height", hi[2] - lo[2], (lo[0], lo[1], lo[2]), (lo[0], lo[1], hi[2]), (-g, 0, 0))]


VERB = {"clamp": clamp, "stage": stage, "spring": spring, "shaft_bearing": shaft_bearing, "screw_jack": screw_jack, "spur_gear": spur_gear, "pressure_vessel": pressure_vessel, "shaft_key": shaft_key}


def describe(verb, job, summary, names, parts):
    if verb in VERB:
        return VERB[verb](job, summary, names, parts)
    return boxdims(parts), []
