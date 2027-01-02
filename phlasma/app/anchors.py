"""Where each dimension sits on the part: label, value, the two world points it spans, and the input it edits. Also the run's headline results.

A dim: {"id", "label", "value", "unit", "a": [x,y,z], "b": [x,y,z], "off": [x,y,z] (push the line this way, mm), "input": input key or null, "kind"} and, when they apply,
"pin" (a size the solver chose that the generator will hold when the job gives it), "step" (the smallest change the generator keeps) and "at_least" (the
input is a floor: raising it makes the size bigger, lowering it may not make it smaller).
Every function here lays its lines on separate levels, `g` apart, so that no two lines meet (tests/test_app_view.py measures it)."""
import math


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


def _hub(n):
    """where the handle's hub ends on the clamp as it is shown"""
    from ..cad.clamp import trim
    return float(n["a"] + n["O"] + n["floor"] + n.get("start", 0.0) + n["L"]) - trim(float(n["d"]), float(n["Th"]) / 1000)["hub_in"]


def clamp(job, s, n, parts):
    a, t, O, T, H, W, d, L = (n[k] for k in ("a", "t", "O", "T", "H", "W", "d", "L"))
    g, bare = span(W, H), (H + _hub(n)) / 2                     # the screw is measured where it shows, between the frame and the handle
    dims = [dim("opening", "Opening", O, (W, a, t), (W, a + O, t), (g, 0, 0), "opening_mm"), dim("throat", "Throat", T, (a, a, t), (a + T, a, t), (0, 0.9 * g, 0), "throat_mm", keep=True, mouth=True),     # inside the mouth, where the work goes: below the jaw it would take its height from the picture
            dim("arm", "Frame width", a, (0, H, t), (a, H, t), (0, g, 0), pin="a_mm", step=0.5), dim("thickness", "Plate", t, (0, H, 0), (0, H, t), (-g, 0, 0), pin="t_mm", step=0.5), dim("screw", "Screw", d, (a + T - d / 2, bare, t / 2), (a + T + d / 2, bare, t / 2), (0, 0, 0.5 * d + 0.5), kind="diameter")]
    sc = s.get("screw") or {}
    out = [res("Screw", f"{sc['name']}, class 8.8")] if sc else []
    if s.get("frame_mass_kg"):
        out += [res("Frame weight", s["frame_mass_kg"] * 1000, "g"), res("Force at full hand torque", sc["f_hand_n"], "N"), res("Screw proof load", sc["proof_n"], "N")]
    return dims, out


def stage(job, s, n, parts):
    from ..cad.stage_parts import BAR
    bw, bd, bt, yd, yt, xw, xt, tx, ty = (float(n[k]) for k in ("bw", "bd", "bt", "yd", "yt", "xw", "xt", "tx", "ty"))
    g, top = span(bw, bd), bt + yt + xt + float(n.get("rise_x", 0)) + float(n.get("rise_y", 0))
    foot = BAR[1] if any(p["id"] == "base_bars" for p in parts) else 0.0          # the bars under the base
    dims = [dim("x_travel", "X travel", tx, (-tx / 2, -bd / 2, bt), (tx / 2, -bd / 2, bt), (0, -g, 0), "x_travel_mm"), dim("y_travel", "Y travel", ty, (bw / 2, -ty / 2, bt), (bw / 2, ty / 2, bt), (g, 0, 0), "y_travel_mm"),
            dim("width", "Width", bw, (-bw / 2, -bd / 2, 0), (bw / 2, -bd / 2, 0), (0, -2.2 * g, 0)), dim("depth", "Depth", bd, (bw / 2, -bd / 2, 0), (bw / 2, bd / 2, 0), (2.2 * g, 0, 0)),
            dim("height", "Height", top + foot, (-xw / 2, xw / 2, -foot), (-xw / 2, xw / 2, top), (-(bw - xw) / 2 - 0.5 * g, 0, 0)), dim("top", "Top plate", xw, (-xw / 2, xw / 2, top), (xw / 2, xw / 2, top), (0, 0, g))]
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
            dim("inside", "Inside", D - d, (-(D - d) / 2, 0, 0), ((D - d) / 2, 0, 0), (0, 0, -g), kind="diameter"), dim("wire", "Wire", d, (R - d, 0, 0), (R, 0, 0), (0, 0, -2.2 * g), kind="diameter")]
    return dims, [res("Wire", d, "mm"), res("Coils", f"{s['total_coils']:g} in all, {s['active_coils']:g} that move"), res("Length under the load", L0 - y, "mm"), res("Stiffness", s["rate_n_per_mm"], "N/mm"), res("Length when shut", s["solid_length_mm"], "mm"), res("Force when shut", s["force_at_solid_n"], "N")]


def shaft_bearing(job, s, n, parts):
    from ..cad.shaft_bearing import design_cr
    b, d, L, a = s["bearing_data"], float(s["shaft_diameter_mm"]), float(job["span_mm"]), float(job.get("load_position", 0.5))
    D, B = float(b["D"]), float(b["B"])
    end, k = (L + 2 * B + 10) / 2, s["housing"]
    h, w, low = float(k["R"]), float(k["base_w"]) / 2, -float(k["axis"])
    g = span(L, D)
    dims = [dim("span", "Between bearings", L, (-L / 2, -w, low), (L / 2, -w, low), (0, -g, 0), "span_mm"), dim("length", "Shaft length", 2 * end, (-end, -d / 2, 0), (end, -d / 2, 0), (0, -2.6 * g - w, low)),
            dim("shaft", "Shaft", d, (-end, -d / 2, 0), (-end, d / 2, 0), (-g, 0, 0), "min_bore_mm", kind="diameter", at_least=True), dim("load", "Bearing to load", a * L, (-L / 2, 0, h), (-L / 2 + a * L, 0, h), (0, 0, g)),
            dim("bearing", "Bearing", D, (L / 2, -D / 2, h), (L / 2, D / 2, h), (0, 0, 2.2 * g), kind="diameter")]
    return dims, [res("Bearings", f"two {s['bearing']}"), res("Bearing life, about", s["L10h"], "h", -3 if s["L10h"] >= 10000 else -2), res("Load rating of each, by NSK" if s["bearing_data"]["Cr"] == design_cr(s['bearing']) else "Load rating of each, by SKF", design_cr(s['bearing']), "N"), res("Sag at the load", s["deflection_mm"], "mm"), res("Most load on a bearing", max(s["reactions_n"]), "N"), res("Peak bending stress", s["bending_stress_mpa"], "MPa")]


def screw_jack(job, s, n, parts):
    d, L = float(s["geometry"]["d"]), float(job["stroke_mm"])
    from ..cad import screw_jack as SJ
    k, f, long = SJ.nut_size(d), SJ.foot(s), SJ.rod_length(s, L)
    w, z, foot, tip = k["flange"] / 2, f["nut"] + k["length"], -f["below"], long - f["below"]               # the nut's top face at the bottom of its travel
    motor = next((p for p in parts if p["id"] == "motor"), None)
    g = span(long)
    dims = [dim("stroke", "Stroke", L, (w, 0, z), (w, 0, z + L), (g, 0, 0), "stroke_mm"), dim("screw", "Screw", d, (-d / 2, 0, tip), (d / 2, 0, tip), (0, 0, g), kind="diameter"), dim("length", "Screw length", long, (-d / 2, 0, foot), (-d / 2, 0, tip), (-g - w, 0, 0)),
            dim("nut", "Nut", 2 * w, (-w, 0, z), (w, 0, z), (0, -g - w, 0), kind="diameter")]
    if motor:
        from ..cad.materials import MOTORS
        m = MOTORS[s["motor"]]
        h, face = m["frame_mm"] / 2, f["motor"]
        lo = face - float(m["body_mm"])
        dims += [dim("motor", "Motor", 2 * h, (-h, -h, lo), (h, -h, lo), (0, -g, 0)), dim("motor_length", "Motor length", face - lo, (h, -h, lo), (h, -h, face), (g, 0, 0))]
    return dims, [res("Screw", s["screw"]), res("Motor", s["motor"]), *([res("Thrust bearing", "NSK " + s["thrust"]["name"])] if s.get("thrust") else []), res("Torque to lift", s["raising_torque_nm"], "N m"), res("Motor gives", s["motor_torque_nm"], "N m"), res("Motor speed", s["rpm"], "rpm")]          # what it buckles at stands in its own check


def spur_gear(job, s, n, parts):
    (d1, d2), C, F, m = s["pitch_diameters_mm"], float(s["centre_distance_mm"]), float(s["face_width_mm"]), float(s["module_mm"])
    r1, r2 = d1 / 2 + m, d2 / 2 + m
    g = span(C + r1 + r2)
    dims = [dim("centres", "Centre distance", C, (0, 0, F), (C, 0, F), (0, -max(r1, r2) - g, 0)), dim("pinion", "Small gear, mid-tooth", d1, (0, -d1 / 2, F), (0, d1 / 2, F), (-r1 - g, 0, 0), kind="diameter"), dim("gear", "Large gear, mid-tooth", d2, (C, -d2 / 2, F), (C, d2 / 2, F), (r2 + g, 0, 0), kind="diameter"),
            dim("face", "Face width", F, (C, r2, 0), (C, r2, F), (0, g, 0))]
    return dims, [res("Teeth", f"{s['pinion_teeth']} and {s['gear_teeth']}"), res("Module", m, "mm"), res("Ratio", s["ratio"], "to 1"), res("Large gear torque, no losses", float(job["torque_nm"]) * s["ratio"], "N m"), res("Large gear speed", float(job["pinion_rpm"]) / s["ratio"], "rpm"), res("Force between teeth", s["tangential_load_n"], "N")]


def pressure_vessel(job, s, n, parts):
    ro, t, tc, L, rb = (float(x) for x in (s["outer_radius_mm"], s["wall_mm"], s["cap_thickness_mm"], job["length_mm"], s["bolt_circle_radius_mm"]))
    rc, top = float(s["cap_radius_mm"]), L / 2 + tc
    g = span(L, 2 * rc)
    ri = ro - t
    dims = [dim("inside", "Inside", 2 * ri, (-ri, 0, top), (ri, 0, top), (0, 0, g), "inner_diameter_mm", kind="diameter"), dim("circle", "Bolt circle", 2 * rb, (-rb, 0, top), (rb, 0, top), (0, 0, 2.2 * g), kind="diameter"), dim("length", "Inside length", L, (rc, 0, -L / 2), (rc, 0, L / 2), (g, 0, 0), "length_mm"),
            dim("cap", "Cap", tc, (-rc, 0, L / 2), (-rc, 0, top), (-g, 0, 0)), dim("wall", "Wall", t, (-ro, 0, 0), (-ri, 0, 0), (0, 0, 0.25 * L), "min_wall_mm", at_least=True, section=True)]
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
    return dims, [res("Key", f"{b:g} by {h:g} by {L:g}", "mm"), *([res("Seat in the shaft", f"{b:g} wide, {s['shaft_seat_depth_mm']:g} deep", "mm"), res("Seat in the hub", f"{b:g} wide, {s['hub_seat_depth_mm']:g} deep", "mm")] if s.get("shaft_seat_depth_mm") else []), res("Shear stress", s["shear_mpa"], "MPa"), res("Crushing stress", s["crushing_mpa"], "MPa"), res("Weakest part", s["weakest_part"])]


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


# ---- where on the part each check lives
def _p(part, x, y, z):
    return {"part": part, "at": [round(float(v), 3) for v in (x, y, z)]}


def places(verb, job, s, n, parts):
    """{check name as shown (checks.py): {"part", "at": world mm at the home pose}}: the spot a check is about, on the side that faces the viewer"""
    f = PLACES.get(verb)
    return f(job, s, n, {p["id"]: p for p in parts}) if f else {}


def _clamp_places(job, s, n, P):
    a, t, O, T, H, L = (float(n[k]) for k in ("a", "t", "O", "T", "H", "L"))
    G, low = float(n["G"]), float(n["a"] + n["O"] + n["floor"] + n.get("start", 0.0))
    x, r, hub = a + T, float(n["r"]), _hub(n)
    screw, hole = _p("screw", x, (H + hub) / 2, t / 2), _p("frame", x, G + 1.5 * a, t)
    grip = _p("handle_hub", x, hub + 8, t / 2) if "handle_hub" in P else screw
    pad = _p("pad", x, low, t / 2) if "pad" in P else screw
    return {"Frame spine holds the load": _p("frame", a, a + O / 2, t), "Top arm holds the load": _p("frame", a + r, G + 1.4 * a, t), "Inside corners hold the load": _p("frame", a + 0.3 * r, a + G - 0.3 * r, t), "Frame survives repeated use": _p("frame", a + 0.3 * r, a + G - 0.3 * r, t), "Inside corners hold a hard twist": _p("frame", a + 0.3 * r, a + 0.3 * r, t), "Full opening with the pad on": pad,
            "Frame spine holds a hard twist": _p("frame", a, a + 0.35 * O, t), "Top arm holds a hard twist": _p("frame", a + r + 0.15 * T, G + 1.4 * a, t), "Hand torque makes the force": grip, "Screw survives a hard twist": screw, "Screw stays straight": _p("screw", x, (low + a + G) / 2, t / 2), "Frame threads don't strip": hole,
            "Enough metal beside the screw hole": _p("frame", x, H, 0.85 * t), "Frame wide enough to cut": _p("frame", a / 2, a + 0.3 * O, t), "Screw reaches the full opening": _p("screw", x, low + 8, t / 2), "Screw survives repeated use": screw,
            "Handle is short enough": grip, "Handle doesn't bend": grip, "Nothing collides through the travel": _p("frame", x, a, t), "Reaches both ends of travel": _p("screw", x, low + 8, t / 2), "Does its job at both ends": _p("frame", x, a, t),
            "Fits have the right clearance": hole, "Parts are connected": hole, "Every part is a whole solid": _p("frame", a / 2, H - a / 2, t), "Moves only where it should": screw}


def _stage_places(job, s, n, P):
    bt, yt, xt = (float(n[k]) for k in ("bt", "yt", "xt"))
    rx, ry = float(n.get("rise_x", 0)), float(n.get("rise_y", 0))
    bw, bd, yw, yd, xw, xd = (float(n[k]) for k in ("bw", "bd", "yw", "yd", "xw", "xd"))
    hx, hy = float(n.get("screw_x", rx / 2)), float(n.get("screw_y", ry / 2))
    top = bt + ry + yt
    motor = lambda a, alt: _p(f"{a}_motor", *alt) if f"{a}_motor" in P else _p("ycar" if a == "x" else "base", *alt)
    X, Y = motor("x", (-yw / 2 - 30, 0, top + hx + 20)), motor("y", (0, bd / 2 + 30, bt + hy + 20))
    bx, by = (_p(f"{a}_blocks", *q) if f"{a}_blocks" in P else _p("xcar", *q) for a, q in (("x", (xw / 2 - 22, -xd / 2 + 3, top + 7)), ("y", (yw / 2 - 8, -yd / 2 + 22, bt + 7))))
    sx, sy = (_p(f"{a}_screw", *q) if f"{a}_screw" in P else _p("base", *q) for a, q in (("x", (-xw / 2 - 8, 0, top + hx + 4)), ("y", (0, -yd / 2 - 5, bt + hy + 4))))
    out = {"X motor is strong enough": X, "Y motor is strong enough": Y, "X motor stays cool enough": X, "Y motor stays cool enough": Y, "X steps are fine enough": sx, "Y steps are fine enough": sy,
           "X carriage stays flat": _p("xcar", 0, 0, top + rx + xt), "Y carriage stays flat": _p("ycar", xw / 2 + 15, -yd / 2, top - yt / 2), "Base plate stays flat": _p("base", 0, -bd / 2, bt / 2), "X guide blocks carry the load": bx, "Y guide blocks carry the load": by,
           "X screw support holds": _p("x_supports", yw / 2 - 25, 0, top + hx + 10) if "x_supports" in P else bx, "Y screw support holds": _p("y_supports", 0, -bd / 2 + 25, bt + hy + 10) if "y_supports" in P else by,
           "Brackets and screws clear everything": X, "Every screw has its hole": _p("xcar", xw / 2 - 13, -xd / 2 + 6, top + rx + xt),
           "Nothing collides through the travel": _p("xcar", xw / 2, -xd / 2, top + rx + xt / 2), "Reaches both ends of travel": _p("ycar", yw / 2, -yd / 2, top - yt / 2), "Parts are connected": bx, "Every part is a whole solid": _p("base", bw / 2, 0, bt / 2), "Moves only where it should": bx}
    for a, q in (("X", bx), ("Y", by)):
        for m in ("pitch", "roll"):
            out[f"{a} guide blocks resist {m}"] = q
    return out


def _spring_places(job, s, n, P):
    d, D, L0, hole = float(s["wire_mm"]), float(s["mean_diameter_mm"]), float(s["free_length_mm"]), float(job["max_od_mm"])
    R = (D + d) / 2
    mid, end = _p("spring", 0, -R, L0 / 2), _p("spring", 0, -R, L0 - d / 2)
    return {"Survives being squeezed shut": mid, "Doesn't buckle": mid, "Fits the hole": _p("spring", R, 0, 0.75 * L0), "Pushes hard enough with the softest wire": end, "Not too strong with the stiffest wire": end, "Doesn't ring": mid, "Survives repeated squeezing": mid}


def _shaft_bearing_places(job, s, n, P):
    L, a, d, D = float(job["span_mm"]), float(job.get("load_position", 0.5)), float(s["shaft_diameter_mm"]), float(s["bearing_data"]["D"])
    load, one = _p("shaft", (a - 0.5) * L, -d / 2, 0), _p("bearing_1" if s["reactions_n"][0] >= s["reactions_n"][1] else "bearing_2", (-L if s["reactions_n"][0] >= s["reactions_n"][1] else L) / 2, -D / 2, 0)
    return {"Bearings last long enough": one, "Bearings don't dent under the load": one, "Bearings can run this fast": one, "Shaft is strong enough": load, "Shaft doesn't sag too much": load, "Shaft survives turning under load": load,
            "Shaft stays straight in the bearings": _p("shaft", (-L / 2) + 0.12 * L, -d / 2, 0), "Shaft step survives turning": _p("shaft", -L / 2, -d / 2, 0)}


def _screw_jack_places(job, s, n, P):
    from ..cad.materials import MOTORS
    d, L = float(s["geometry"]["d"]), float(job["stroke_mm"])
    from ..cad import screw_jack as SJ
    k, f = SJ.nut_size(d), SJ.foot(s)
    low = f["nut"] + k["length"]
    m = MOTORS.get(s["motor"])
    motor = _p("motor", 0, -m["frame_mm"] / 2, f["motor"] - m["body_mm"] / 2) if m and "motor" in P else _p("screw", 0, 0, 0)
    return {"Screw is strong enough": _p("screw", 0, -d / 2, low + 0.15 * L), "Screw doesn't buckle": _p("screw", 0, -d / 2, low + 0.55 * L), "Screw turns without whipping": _p("screw", 0, -d / 2, low + 0.55 * L), "Motor is strong enough": motor, "Thrust bearing carries the load": _p("thrust_bearing", 0, -f["bearing"]["outside"] / 2, f["bearing"]["height"] / 2), "Holds the load with the power off": _p("nut", 0, -k["body"] / 2, low - 0.6 * k["length"])}


def _spur_gear_places(job, s, n, P):
    (d1, d2), C, F, m = s["pitch_diameters_mm"], float(s["centre_distance_mm"]), float(s["face_width_mm"]), float(s["module_mm"])
    mesh, small, big = _p("pinion", d1 / 2, 0, F), _p("pinion", 0, -d1 / 2, F), _p("gear", C, -d2 / 2, F)
    face = _p("gear", C, -d2 / 2 - m, F / 2)

    def seat(k, c, out, past):                                  # on the shaft's end, or on the key beside it
        w = (s.get("wheels") or {}).get(k) or {}
        if f"{k}_key" not in P:
            return small if k == "pinion" else big
        r, turn = w["shaft_mm"] / 2, 0.0 if k == "pinion" else math.pi - math.pi / int(s["gear_teeth"])
        return _p(f"{k}_key" if out else f"{k}_shaft", c - out * r * math.sin(turn), out * r * math.cos(turn), F + w["hub_l"] + past * r)
    return {"Pinion teeth are strong enough": small, "Gear teeth are strong enough": big, "Tooth faces don't pit": mesh, "Teeth aren't too fast": mesh, "Teeth hand over smoothly": mesh, "Teeth mesh without clashing": mesh, "Teeth are the right thickness": small, "Teeth have room to turn": mesh, "Teeth are not too loose": mesh, "Pinion has enough teeth": small,
            **{f"{k.capitalize()} {q}": p for k, c, w in (("pinion", 0.0, small), ("gear", C, big)) for q, p in (("shaft holds the twist", seat(k, c, 0, 0.9)), ("key holds", seat(k, c, 1, 0)), ("has enough metal under its teeth", w))},
            "Gears are wide enough": face, "Gears are not too wide": face, "Ratio is what you asked for": big}


def _pressure_vessel_places(job, s, n, P):
    ro, tc, L, rb = (float(x) for x in (s["outer_radius_mm"], s["cap_thickness_mm"], job["length_mm"], s["bolt_circle_radius_mm"]))
    a = math.radians(-90)                                          # the bolt nearest the viewer
    k = round(a / (2 * math.pi / int(s["bolts"]))) * 2 * math.pi / int(s["bolts"])
    top = L / 2 + tc
    bolt = _p("bolts_1", rb * math.cos(k), rb * math.sin(k), top + 5)
    return {"Bolts hold the caps": bolt, "Bolts have room": bolt, "Caps stay shut": _p("cap_1", 0, -rb - 9, L / 2), "Caps don't slide": _p("cap_1", 0, -rb - 9, L / 2), "Flanges hold the end force": _p("tube", 0, -ro - 3, L / 2 - float(s["flange_thickness_mm"])), "Tube wall holds the pressure": _p("tube", 0, -ro, 0), "Wall holds where the flange bends it": _p("tube", 0, -ro, L / 2 - float(s["flange_thickness_mm"]) - float(s.get("flange_root_mm", 2.0))), "End caps hold the pressure": _p("cap_1", 0, 0, top)}


def _shaft_key_places(job, s, n, P):
    d, b, h, L = float(job["shaft_diameter_mm"]), float(s["key_width_mm"]), float(s["key_height_mm"]), float(s["key_length_mm"])
    return {"Key doesn't shear": _p("key", 0, -b / 2, d / 2), "Key sides don't crush": _p("key", L / 4, -b / 2, d / 2 + h / 4), "Key fits in the hub": _p("key", L / 2, 0, d / 2 + h / 4), "Shaft holds the twist": _p("shaft" if "shaft" in P else "key", -L / 2, -d / 2, 0) if "shaft" in P else _p("key", -L / 2, 0, d / 2)}


PLACES = {"clamp": _clamp_places, "stage": _stage_places, "spring": _spring_places, "shaft_bearing": _shaft_bearing_places, "screw_jack": _screw_jack_places, "spur_gear": _spur_gear_places, "pressure_vessel": _pressure_vessel_places, "shaft_key": _shaft_key_places}
