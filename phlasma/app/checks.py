"""The sealed record's rows -> the window's checks: a short plain name, the number, its limit, the inputs that move it, how it was worked out and where the
rule comes from. Nothing is judged here. A number missing from a row's own fields is read out of its text; a row whose number is a ratio that runs off to
infinity at a perfect result (no overlap at all, the ratio exactly right) is shown by the quantity behind it, from the same run's summary."""
import ast
import math
import os
import re

from .runs import _read

MECH = {"constraints": ("Parts are connected", "Is every part held by a joint?"), "mobility": ("Moves only where it should", "Does it move only in the ways it is meant to?"),
        "solids": ("Every part is a whole solid", "Is every part closed all round, with nothing missing?"), "motion": ("Nothing collides through the travel", "Do the parts stay clear of each other all the way through the travel?"), "limits": ("Reaches both ends of travel", "Can it get to both ends of its travel?"),
        "function": ("Does its job at both ends", "Does it do its job at both ends of its travel?"), "fits": ("Fits have the right clearance", "Is the gap in every fit what it should be?"),
        "walls": ("No wall too thin", "Is every wall thick enough to make?"), "assembly": ("Parts go together", "Can every part that fits into another be slid in, in a straight line?"),
        "purchasable": ("Bought parts are named", "Does every bought part have a part number, a seller and a price?")}
MECH_INPUTS = {"motion": {"clamp": ["opening_mm"], "stage": ["x_travel_mm", "y_travel_mm"]}, "limits": {"clamp": ["opening_mm"], "stage": ["x_travel_mm", "y_travel_mm"]}, "function": {"clamp": ["opening_mm"]}, "fits": {"clamp": ["force_n", "hand_torque_nm"]}}

HOLDS = {"function": "checks", "fits": "fits", "walls": "parts", "purchasable": "parts"}        # where each of these keeps the things it looked at

LOADS_STAGE = ["payload_kg", "process_force_n"]
SHAFT = ["radial_load_n", "span_mm", "load_position"]
GEAR = ["torque_nm", "ratio", "pinion_rpm", "material", "design_factor"]          # the tooth size is picked for wear of the faces too, so all of these move it
# verb -> [(what the record calls it, the name shown, the question, the inputs that move it)]. The inputs were found by running each generator with one input
# changed at a time and comparing the rows (tests/test_app_view.py repeats it); the input that matters most comes first.
ROWS = {
    "clamp": [(r"inside corners hold the load", "Inside corners hold the load", "Are the rounded corners strong enough at the clamp force?", None), (r"inside corners hold a hard twist", "Inside corners hold a hard twist", "Do the rounded corners spring back when a hand gives all it has?", None),
              (r"full opening with the pad on", "Full opening with the pad on", "Is the whole opening still there with the pad on the screw?", ["opening_mm", "force_n", "hand_torque_nm"]),
              (r"spine at the force the full hand torque", "Frame spine holds a hard twist", "Does the back of the frame spring back when a hand gives all it has?", None),
              (r"top arm at the force the full hand torque", "Top arm holds a hard twist", "Does the top arm spring back when a hand gives all it has?", None),
              (r"spine bending", "Frame spine holds the load", "Is the back of the frame strong enough at the clamp force?", None), (r"top arm bending", "Top arm holds the load", "Is the top arm strong enough at the clamp force?", None),
              (r"hand torque makes", "Hand torque makes the force", "Can a hand put this much force on the screw?", None), (r"screw holds the pull and the twist", "Screw survives a hard twist", "Does the screw hold the pull and the twist together when a hand gives all it has?", None), (r"screw does not bow", "Screw stays straight", "Does the screw stay straight when it is wound right down and a hand gives all it has?", None),
              (r"thread stripping", "Frame threads don't strip", "Do the threads in the frame hold when a hand gives all it has?", None), (r"wall beside the screw hole", "Enough metal beside the screw hole", "Is there enough plate on each side of the screw hole?", None),
              (r"arm wide enough", "Frame wide enough to cut", "Is the frame at least as wide as the plate is thick?", None), (r"screw reaches", "Screw reaches the full opening", "Is the screw long enough?", None),
              (r"frame, 0 to rated force", "Frame survives repeated use", "Does the frame last when it is tightened again and again, without cracking at the inside corners?", None),
              (r"clamp screw, 0 to rated force", "Screw survives repeated use", "Does the screw last when it is tightened again and again?", ["force_n", "hand_torque_nm", "opening_mm"]),
              (r"handle bar length", "Handle is short enough", "Does the handle fit the length allowed?", ["hand_torque_nm"]), (r"handle bar bending", "Handle doesn't bend", "Is the handle strong enough?", ["hand_torque_nm", "force_n"])],
    "stage": [(r"x_axis: the motor", "X motor is strong enough", "Is the X motor strong enough at the speed it has to run?", ["payload_kg", "accel_mm_s2", "max_speed_mm_s", "process_force_n", "x_travel_mm", "required_margin"]),
              (r"y_axis: the motor", "Y motor is strong enough", "Is the Y motor strong enough at the speed it has to run?", ["payload_kg", "accel_mm_s2", "max_speed_mm_s", "process_force_n", "x_travel_mm", "y_travel_mm", "required_margin"]),
              (r"x step resolution", "X steps are fine enough", "Is one motor step in X small enough?", ["resolution_mm", "max_speed_mm_s", "payload_kg"]), (r"y step resolution", "Y steps are fine enough", "Is one motor step in Y small enough?", ["resolution_mm", "max_speed_mm_s", "payload_kg"]),
              (r"x carriage plate sag", "X carriage stays flat", "Does the X carriage stay flat enough under what it carries?", ["payload_kg", "process_force_n", "resolution_mm"]), (r"y carriage plate sag", "Y carriage stays flat", "Does the Y carriage stay flat enough under what it carries?", ["payload_kg", "process_force_n", "x_travel_mm", "resolution_mm"]),
              (r"base plate sag", "Base plate stays flat", "Does the base stay flat enough under everything it carries?", ["payload_kg", "process_force_n", "x_travel_mm", "y_travel_mm", "resolution_mm"]),
              (r"x guide block static util", "X guide blocks carry the load", "Are the X guide blocks strong enough?", LOADS_STAGE), (r"y guide block static util", "Y guide blocks carry the load", "Are the Y guide blocks strong enough?", [*LOADS_STAGE, "x_travel_mm"]),
              (r"x screw support takes", "X screw support holds", "Can the bearing at the end of the X screw take its push?", LOADS_STAGE), (r"y screw support takes", "Y screw support holds", "Can the bearing at the end of the Y screw take its push?", [*LOADS_STAGE, "x_travel_mm"]),
              (r"bought parts and screws clear", "Brackets and screws clear everything", "Do the brackets, guides and screws stay out of each other over both travels?", ["x_travel_mm", "y_travel_mm"]),
              (r"every screw has its hole", "Every screw has its hole", "Is there a hole, and enough thread, for every screw?", ["x_travel_mm", "y_travel_mm"]),
              (r"(x|y) guide block static (pitch|roll)", "{0} guide blocks resist {1}", "Do the {0} guide blocks hold against {1}?", ["process_force_n"]),
              (r"x motor winding", "X motor stays cool enough", "Does the X motor stay under its temperature limit?", ["required_margin", "payload_kg"]), (r"y motor winding", "Y motor stays cool enough", "Does the Y motor stay under its temperature limit?", ["required_margin", "payload_kg"])],
    "spring": [(r"shear stress at solid", "Survives being squeezed shut", "Does the wire hold when the coils touch?", ["force_n", "deflection_mm", "end_support", "max_od_mm"]), (r"absolute stability", "Doesn't buckle", "Does it stay straight when it is squeezed?", ["deflection_mm", "end_support", "force_n", "max_od_mm"]),
               (r"outside diameter", "Fits the hole", "Is it slim enough for the hole?", ["max_od_mm", "force_n", "deflection_mm", "end_support"]), (r"soft end", "Pushes hard enough with the softest wire", "Is the force close enough if the wire is at the soft end of its range?", ["force_n", "deflection_mm", "end_support", "max_od_mm"]),
               (r"stiff end", "Not too strong with the stiffest wire", "Is the force close enough if the wire is at the stiff end of its range?", ["force_n", "deflection_mm", "end_support", "max_od_mm"]),
               (r"natural frequency", "Doesn't ring", "Is its own frequency far enough above the one that shakes it?", ["force_n", "deflection_mm", "max_od_mm"]), (r"gerber fatigue", "Survives repeated squeezing", "Does the wire last when it is squeezed again and again?", ["force_n", "deflection_mm", "max_od_mm"])],
    "shaft_bearing": [(r"^bearing 'bearing.*static factor", "Bearings don't dent under the load", "Can the bearings take the load without the balls marking their tracks?", [*SHAFT, "required_life_h", "rpm", "shaft_material"]),
                      (r"^bearing 'bearing", "Bearings last long enough", "Do the bearings last the hours asked for?", ["required_life_h", "rpm", *SHAFT, "shaft_material"]), (r"static yield", "Shaft is strong enough", "Is the shaft strong enough at the full load?", [*SHAFT, "torque_nm", "shaft_material"]),
                      (r"shaft slope", "Shaft stays straight in the bearings", "Does the shaft stay straight enough inside the bearings?", [*SHAFT, "shaft_material"]), (r"deflection under the load", "Shaft doesn't sag too much", "Does the shaft sag too much under the load?", [*SHAFT, "shaft_material"]),
                      (r"grease limit", "Bearings can run this fast", "Is the speed under the limit for grease?", ["rpm", *SHAFT, "shaft_material"]), (r"load point, rotating", "Shaft survives turning under load", "Does the shaft last through every turn?", [*SHAFT, "torque_nm", "shaft_material"]),
                      (r"shoulder fillet", "Shaft step survives turning", "Does the step at the bearing last through every turn?", [*SHAFT, "torque_nm", "shaft_material"])],
    "screw_jack": [(r"thrust bearing", "Thrust bearing carries the load", "Does the bearing under the screw take the load without its balls marking their tracks?", ["load_n"]), (r"von mises", "Screw is strong enough", "Does the screw hold the load and the twist together?", ["load_n", "lubrication", "strength_factor", "screw_material"]), (r"euler column", "Screw doesn't buckle", "Does the screw stay straight at full stroke?", ["load_n", "stroke_mm", "end_condition", "strength_factor", "screw_material"]),
                   (r"pull-out torque", "Motor is strong enough", "Can the motor raise the load at this speed?", ["load_n", "speed_mm_s", "lubrication", "margin"]), (r"critical \(whip\) speed|critical +speed of the screw", "Screw turns without whipping", "Does the screw stay straight as it spins?", ["speed_mm_s", "stroke_mm", "end_condition", "load_n", "strength_factor", "screw_material"]), (r"self-locks", "Holds the load with the power off", "Does the screw stay put when the motor stops?", ["lubrication", "load_n"])],
    "spur_gear": [*[(rf"^{w} {rx}", f"{w.capitalize()} {name}", q.format({'pinion': 'small gear', 'gear': 'large gear'}[w]), GEAR) for w in ("pinion", "gear") for rx, name, q in (
                      ("shaft is strong", "shaft holds the twist", "Does the {0} shaft carry the twist?"), ("key holds", "key holds", "Does the key between the {0} and its shaft hold?"),
                      ("has enough metal", "has enough metal under its teeth", "Does the hole for the shaft leave enough metal under the {0}'s teeth?"))],
                  (r"^pinion lewis", "Pinion teeth are strong enough", "Do the small gear's teeth hold?", GEAR), (r"^gear lewis", "Gear teeth are strong enough", "Do the large gear's teeth hold?", GEAR),
                  (r"hertz contact", "Tooth faces don't pit", "Do the tooth surfaces last?", GEAR), (r"pitch-line speed", "Teeth aren't too fast", "Is the speed right for teeth cut this way?", GEAR), (r"contact ratio", "Teeth hand over smoothly", "Is the next pair of teeth always in touch before the last one lets go?", GEAR),
                  (r"do not overlap", "Teeth mesh without clashing", "Do the teeth stay out of each other as they turn?", GEAR), (r"is enough to run", "Teeth have room to turn", "Is there enough play between the teeth?", GEAR), (r"no more than usual", "Teeth are not too loose", "Is the play between the teeth no more than it should be?", GEAR),
                  (r"tooth thickness", "Teeth are the right thickness", "Is the drawn tooth as thick as it should be?", GEAR),
                  (r"at least 17 teeth", "Pinion has enough teeth", "Are there enough teeth to keep their roots full?", GEAR), (r"face width at least", "Gears are wide enough", "Is the face wide enough for the tooth size?", GEAR), (r"face width at most", "Gears are not too wide", "Is the face narrow enough to share the load?", GEAR),
                  (r"tooth ratio", "Ratio is what you asked for", "Is the tooth count close enough to the ratio?", ["ratio"])],
    "pressure_vessel": [(r"where the flange bends it", "Wall holds where the flange bends it", "The bolts pull outside the wall and bend it where the flange begins. Does it spring back?", ["pressure_mpa", "inner_diameter_mm", "length_mm", "min_wall_mm", "material", "yield_factor"]),
                        (r"flanges hold the end force", "Flanges hold the end force", "Are the tube's flanges thick enough for the pull of the bolts?", ["pressure_mpa", "inner_diameter_mm", "min_wall_mm", "material", "yield_factor"]), (r"' proof", "Bolts hold the caps", "Do the bolts spring back when they are undone?", ["pressure_mpa", "inner_diameter_mm", "min_wall_mm", "material", "yield_factor"]), (r"' separation", "Caps stay shut", "Do the bolts keep the caps clamped at full pressure?", ["pressure_mpa", "inner_diameter_mm", "min_wall_mm", "material", "yield_factor"]), (r"' slip", "Caps don't slide", "Do the bolts stop the caps sliding?", ["pressure_mpa", "inner_diameter_mm"]),
                        (r"tube von mises", "Tube wall holds the pressure", "Is the wall thick enough?", ["pressure_mpa", "inner_diameter_mm", "min_wall_mm", "material", "yield_factor"]), (r"flat cap bending", "End caps hold the pressure", "Are the caps thick enough?", ["pressure_mpa", "inner_diameter_mm", "min_wall_mm", "material", "yield_factor"]),
                        (r"bolt count fits", "Bolts have room", "Is there room for a tool between the bolts?", ["inner_diameter_mm", "min_wall_mm", "pressure_mpa"])],
    "shaft_key": [(r"shaft torsion", "Shaft holds the twist", "Is the shaft itself strong enough?", ["torque_nm", "shaft_diameter_mm", "safety_factor"]), (r"key shear", "Key doesn't shear", "Is the key strong enough across its width?", ["torque_nm", "shaft_diameter_mm", "safety_factor", "min_key_length_mm"]), (r"crushing", "Key sides don't crush", "Do the sides of the key, shaft and hub hold?", ["torque_nm", "shaft_diameter_mm", "safety_factor", "min_key_length_mm"]),
                  (r"not longer than the hub", "Key fits in the hub", "Is the key no longer than the hub?", ["hub_length_mm", "torque_nm", "shaft_diameter_mm", "safety_factor", "min_key_length_mm"])]}

# a design's named sizes -> the inputs behind them. The search picks a and t again for every new set of loads and sizes.
SOLVED = ["force_n", "throat_mm", "opening_mm", "frame_material", "n_frame"]
SYMBOLS = {"clamp": {"O": ["opening_mm"], "T": ["throat_mm"], "F": ["force_n"], "Th": ["hand_torque_nm"], "Sy_frame": ["frame_material"], "a": SOLVED, "t": SOLVED, "d": ["force_n", "hand_torque_nm"], "At": ["force_n", "hand_torque_nm"], "D1": ["force_n", "hand_torque_nm"], "d3": ["force_n", "hand_torque_nm", "opening_mm"]}}

# what a row's text may name -> how the window says it (None = the words as they stand)
CITES = [(r"NSK Technical Report E728g", None), (r"Shigley solutions manual ch\. \d+, table [\d-]+", None), (r"Wikipedia, Backlash \(engineering\)", None), (r"Shigley(?:'s)?(?: 10th ed\.| 8th ed\.)?(?:,?\s*(?:ch\.|eq\.|[Tt]able|fig\.) ?[\dA-Z][\w-]*)?", None), (r"ISO 898-1", None), (r"ISO 281", None), (r"DIN \d[\d-]*", None), (r"ASTM A\d+", None), (r"VDI 2230", None), (r"Roark", None), (r"Timoshenko", None),
         (r"Lame thick-wall", "Lam\u00e9 thick-wall equations"), (r"P_cr = pi\^2 E I", "Euler column formula"), (r"HIWIN", "HIWIN catalogue G99TE24-2410"), (r"NSK", "NSK bearing data"), (r"catalogue E1102m", "NSK catalogue E1102m, static load factor"), (r"J\. Eng\. Studies[^,;)]*", None), (r"ASME III[^;:)]*", None), (r"StepperOnline|omc-stepperonline\.com", "StepperOnline motor data"),
         (r"Aluminum Association", "Aluminum Association typical values"), (r"vendor's own speed-torque chart", "The motor maker's speed and torque chart"), (r"Palmgren-Miner", None), (r"Zimmerli", None), (r"self-lock|pi mu' d2", "Power-screw equations"), (r"[Dd]istortion[ -]energy|von Mises", "Distortion energy theory"),
         (r"k = G d\^4|soft end of the band|stiff end of the band", "Spring rate formula, with two published values for the wire's stiffness"), (r"Lewis", "Lewis bending"), (r"simply supported beam", "Beam bending formula"), (r"lead / driver pulses", "Screw lead over the driver's steps per turn"), (r"moment-area", "Beam bending formula")]
CHOSEN = r"my choice|\bchosen\b|rule of thumb|stated layout rule|not a standard|used by the sketch verb"
LABELS = {"1018_cold_drawn": "1018 steel, cold drawn", "304_annealed": "304 stainless", "6061_T6": "6061-T6", "8.8_steel": "class 8.8 steel", "flat_flat": "two flat plates", "pivot_flat": "one pivot, one flat", "free_flat": "one free end"}


SINCE = [  # what a record made before 2 Jan 2027 says, where the same number has since been read at its source, or its source is now named for what was really opened
    (r"limit 0\.001 rad = tightest of .*?table not read", "limit 0.001 rad = my choice, inside the range of NSK Technical Report E728g, section 2.9"), (r"Jones and Ryffel, Gear Design Simplified, p\. 20, as quoted by Wikipedia's Backlash page", "Wikipedia, Backlash (engineering)"),
    (r"Shigley table 10-4 as quoted", "Shigley solutions manual ch. 10, table 10-4"), (r"Shigley Table 8-17; the 129 MPa.*?was not opened", "Shigley solutions manual ch. 8, table 8-17")]


def cite(text):
    """the books, standards and makers that a row's own text names, in the order it names them; "" when it names none"""
    for rx, now in SINCE:
        text = re.sub(rx, now, text)
    found = sorted((m.start(), said or m[0].replace("Shigley's", "Shigley").strip(" ,.")) for rx, said in CITES for m in re.finditer(rx, text))
    out = []
    for _, c in found:
        if not any(c in o for o in out):
            out = [o for o in out if o not in c] + [c]
    if re.search(CHOSEN, text):
        out.append("limit chosen here, not from a standard" if out else "A rule chosen here, not from a standard")
    if re.search(r"table not read|as summarised|as quoted|was not opened|not confirmed", text):
        out.append("quoted at second hand")
    return "; ".join(out)


def split_method(method):
    """"expression (explanation)" -> (expression, explanation); the explanation may hold brackets of its own"""
    s = (method or "").strip()
    if not s.endswith(")"):
        return s, ""
    depth = 0
    for i in range(len(s) - 1, -1, -1):
        depth += (s[i] == ")") - (s[i] == "(")
        if depth == 0:
            return (s[:i].strip(), s[i + 1:-1].strip()) if i and s[i - 1] == " " else (s, "")
    return s, ""


def _tidy(s):
    for k, v in LABELS.items():
        s = s.replace(k, v)
    s = re.sub(r"\s*\[replayed from the cache[^\]]*\]", "", s)
    s = re.sub(r"\s*\((?:\w+/)*\w+\.(?:py|json)\)|,?\s*\b(?:\w+/)*\w+\.(?:py|json)\b", "", s)      # names of source files mean nothing in the window
    s = re.sub(r"\(\s*[,;]?\s*", "(", s).replace("()", "").replace("my choice", "a choice made here")
    s = re.sub(r"(?<![\w.])(-?\d+\.\d{4,})(?![\w.])", lambda m: f"{float(m[1]):.4g}", s)
    s = re.sub(r"\s+([,;.)])", r"\1", re.sub(r"\s{2,}", " ", s)).strip(" ,;")
    word = re.match(r"[a-z]{4,}\b", s)
    return s[:1].upper() + s[1:] if word and word[0] != "sigma" else s


def numbers(text):
    """(value, op, limit, unit) written in a row's text, as in "sag: 0.0073 mm <= 0.01" or "bearing: 49912 h against 20000 h"; None when it has none"""
    n = r"(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?|inf)"
    m = re.search(r":\s*" + n + r"\s*([^\d<>=:]*?)\s*(<=|>=)\s*" + n, text)
    if m:
        return float(m[1]), m[3], float(m[4]), m[2].strip()
    m = re.search(r":\s*(?:L10h\s+)?" + n + r"\s*([^\d<>=:]*?)\s*against\s+" + n, text)
    if m:
        return float(m[1]), ">=", float(m[3]), m[2].strip()
    m = re.search(r"safety factor\s+" + n + r"(?:.*?is at least\s+" + n + ")?", text)
    if m:
        return float(m[1]), ">=", float(m[2]) if m[2] else None, "x"
    return None


def fallback_name(text):
    """a plain name from a row this file has no entry for: its own words without numbers, limits, brackets or quotes"""
    m = re.search(r"'([^']+)'", text)
    s = m[1] if m else text.split(": ")[0]
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"\b(?:at|of)\s+-?\d[\d.]*\s*\w*", "", s)
    s = re.sub(r"[<>]=?|-?\b\d[\d.,]*\b\s*(?:mm|N|x|MPa|%)?", "", s)
    s = re.sub(r"[_\s]+", " ", s).strip(" ,;:-")
    return s[:1].upper() + s[1:]


def _symbols(expr):
    try:
        return {n.id for n in ast.walk(ast.parse(str(expr), mode="eval")) if isinstance(n, ast.Name)} - {"sqrt", "min", "max", "pi"}
    except SyntaxError:
        return set()


def _from_formula(verb, text, man, design):
    """the inputs a design's row depends on, by following the names in its formula through the design's own parameters"""
    known = SYMBOLS.get(verb)
    if not known or not man:
        return None
    low = text.lower()
    rows = [(f["name"], [f.get("expr", ""), f.get("limit", "")]) for f in man["stages"].get("formulas", [])] + [(f["name"], [f.get(k, "") for k in ("at", "load_n", "arm_mm")] + ["a", "t", "Sy_frame"]) for f in man["stages"].get("section", [])]
    exprs = next((e for n, e in rows if n.lower() in low.replace("hand torque force", "hand-torque force")), None)
    if exprs is None:
        return None
    made = {f["as"]: f["expr"] for f in man["stages"].get("formulas", []) if f.get("as")}
    params, out, todo, seen = (design or {}).get("params", {}), [], [n for e in exprs for n in sorted(_symbols(e))], set()
    while todo:
        n = todo.pop(0)
        if n in seen:
            continue
        seen.add(n)
        if n in known:
            out += [k for k in known[n] if k not in out]
        elif n in made:
            todo += sorted(_symbols(made[n]))
        elif isinstance(params.get(n), str):
            todo += sorted(_symbols(params[n]))
    return out


def _restate(verb, text, row, summary):
    """a ratio that is infinite when the part is perfect, as the quantity it is a ratio of; a count of everything over everything, as yes or no"""
    if verb == "spur_gear" and re.search("do not overlap", text) and "mesh_overlap_fraction" in summary:
        from ..cad.spur_gear import OVERLAP_LIMIT
        row.update(value=100 * summary["mesh_overlap_fraction"], limit=100 * OVERLAP_LIMIT, op="<=", unit="% of a tooth")
    elif verb == "spur_gear" and re.search("play between the teeth", text) and "backlash_mm" in summary:
        from ..cad.gear_profile import BACKLASH_LEAST, BACKLASH_MOST
        most = "no more than usual" in text
        row.update(value=summary["backlash_mm"], limit=(BACKLASH_MOST if most else BACKLASH_LEAST) * float(summary["module_mm"]), op="<=" if most else ">=", unit="mm")
        row["margin"] = round(row["limit"] / row["value"] if most else row["value"] / row["limit"], 3)
        return
    elif verb == "spur_gear" and re.search("tooth ratio", text) and "ratio" in summary:
        want = float(summary["requirements"]["ratio"])
        row.update(value=100 * abs(summary["ratio"] - want) / want, limit=100 * float(summary["requirements"].get("ratio_tolerance", 0.03)), op="<=", unit="% off")
    elif verb == "stage" and re.search("every screw has its hole", text):          # screws in their holes over all screws: yes or no, not a strength
        return row.update(unit="", yes_no=True)
    else:
        return
    row["margin"] = round(row["limit"] / row["value"], 3) if row["value"] else None


# rows that hold a layout rule, where meeting it exactly is what is meant: never called close to a limit
RULE = {"Enough metal beside the screw hole", "Frame wide enough to cut", "Screw reaches the full opening", "Bolts have room", "Gears are wide enough", "Gears are not too wide", "Pinion has enough teeth", "Key fits in the hub", "Fits the hole",
        "Pinion has enough metal under its teeth", "Gear has enough metal under its teeth"}


def reasons(verb, job, s):
    """{check name: one line to stand beside its verdict}: what its number leaves out, or takes in, that a maker should know there and then"""
    if verb == "clamp":
        return {"Frame survives repeated use": f"For {float(job.get('tighten_cycles', 20000)):,.0f} tightenings to the force you asked for, on smooth edges.", "Screw survives repeated use": "Counts the pull on the screw, not its twist.", "Screw stays straight": "With the jaws almost closed, when most of the screw stands free."}
    if verb == "screw_jack" and s.get("thrust"):
        h = s["thrust"]["L10h"]
        life = "Over 100,000" if h > 1e5 else f"About {float(format(h, '.2g')):,.0f}"
        return {"Thrust bearing carries the load": f"{life} hours of lifting at this speed, for 9 bearings in 10."}
    twist = {f"{w} shaft holds the twist": "Twist only. Bending depends on where your bearings go, and isn't checked." for w in ("Pinion", "Gear")}
    if verb == "spur_gear" and s.get("contact_load_factor"):
        k, nd = float(s["contact_load_factor"]), float(job.get("design_factor", 3.0))
        own = "" if abs(k - nd) < 1e-6 else f" It has its own margin, {math.sqrt(k):.3g} times the pressure, which is {k:.3g} times the torque." if k < nd else ""
        return {**twist, "Tooth faces don't pit": "This is about wear, over 10 million turns or more, kept oiled and clean." + own}
    if verb == "spur_gear":
        return twist
    return {}


def caveat(verb, job, s):
    """the one important thing about this part that its checks don't cover, or "" """
    if verb == "clamp":
        t = (s.get("rounded") or {}).get("t")
        odd = f"{t:g} mm isn't a thickness plate is usually sold in. " if t and s.get("stock_plate") is False else ""
        return odd + "Checked on flat work. If the pad slides or the work slopes, the screw bends, and that isn't checked."
    if verb == "spring" and s.get("hole_play_mm") is not None:
        od, play = float(job["max_od_mm"]), float(s["hole_play_mm"])
        return f"This spring is loose in a {od:g} mm hole: {play:.1f} mm of play. No wider one passes." if play > max(0.12 * od, 1.0) else ""
    if verb == "spur_gear" and s.get("surface_strength_mpa") is None:
        return f"The shafts are checked for twist only, not for bending, and the teeth for one hard push, not for cracks at the root after millions of turns. Wear of the tooth faces isn't checked either: there is no wear figure here for {LABELS.get(job.get('material'), 'this material')}."
    if verb == "spur_gear":
        return "The shafts are checked for twist only. Bending isn't checked, because it depends on where your bearings go: keep them close to the gears. Cracks at the root of the teeth after millions of turns aren't checked either."
    if verb == "pressure_vessel":
        return "" if s.get("wall_bend_mpa") else "Where each flange meets the wall, the wall bends. The checks don't cover that; the stress picture shows it."
    return ""


def load(out, verb, summary):
    """-> (checks, record) of a finished run"""
    rec = _read(os.path.join(out, "verify", "seal", "sealed_record.json"))
    if not rec:
        return [], None
    names = sorted(os.listdir(out))
    man = next((_read(os.path.join(out, f)) for f in names if f.endswith(".verify.json")), None)
    design = next((_read(os.path.join(out, f)) for f in names if f.endswith(".design.json")), None)
    sections = {r["name"]: r for r in _read(os.path.join(out, "verify", "work", "section.json"), [])}
    fatigue = {r["name"]: r for r in _read(os.path.join(out, "verify", "work", "fatigue.json"), [])}
    mech = (_read(os.path.join(out, "verify", "work", "clash.json"), {}) or {}).get("checks", {})
    rows, skipped = [], []
    why_beside = reasons(verb, (summary or {}).get("requirements") or {}, summary or {})
    for r in rec["requirements"]:
        res, st, text = r.get("result") or {}, r["status"], r.get("text", r["id"])
        m = re.search(r"'([^']+)' passes", text)
        looked = "fits" if m and m[1] == "assembly" else m and m[1]          # the fits are the pairs the assembly check slides together
        if looked in HOLDS and looked in mech and not mech[looked].get(HOLDS[looked]) and st.startswith("verified"):
            skipped.append(MECH[m[1]][0])                    # a pass with nothing to look at (no fit declared, no bought part listed) is not shown as a check
            continue
        expr, why = split_method(r.get("method"))
        symbolic = bool(_symbols(expr)) and why
        row = {"id": r["id"], "name": "", "question": "", "status": "pass" if st.startswith("verified") else ("fail" if st == "failed" else "open"),
               "value": res.get("value"), "limit": res.get("limit"), "op": res.get("op"), "unit": res.get("unit") or "", "margin": (r.get("safety") or {}).get("margin"), "yes_no": res.get("unit") == "pass",
               "method": "", "source": "", "assumes": res.get("assumes", ""), "inputs": []}
        if row["value"] is None or row["limit"] is None:
            n = numbers(text)
            if n:
                for k, v in zip(("value", "op", "limit", "unit"), n):
                    row[k] = v if row[k] in (None, "") else row[k]
        row["unit"] = {"x margin": "x", "x safety factor": "x", "C": "°C", "pass": ""}.get(row["unit"], row["unit"])
        if m and m[1] in MECH:
            row["name"], row["question"] = MECH[m[1]]
            row["inputs"] = list(MECH_INPUTS.get(m[1], {}).get(verb, []))
            row["method"], row["source"] = "Worked out on the solid shapes, moved through their whole travel", "The geometry itself"
        else:
            hit = next(((rx, *e) for rx, *e in ROWS.get(verb, []) if re.search(rx, text, re.I)), None)
            if hit:
                g = [x.upper() if len(x) == 1 else x for x in re.search(hit[0], text, re.I).groups()]
                row["name"], row["question"] = hit[1].format(*g), hit[2].format(*g)
                row["inputs"] = list(hit[3] if hit[3] is not None else _from_formula(verb, text, man, design) or [])
            else:
                row["name"], row["question"] = fallback_name(text), r.get("plain", "")
            q = re.search(r"'([^']+)'", text)
            extra = sections.get(q[1]) if q else None
            tired = fatigue.get(q[1]) if q else None
            note = (tired or {}).get("marin", {}).get("note", "") if tired else ""
            whole = " ".join(x for x in (r.get("method") or "", extra["material_source"] if extra else "", note) if x)
            row["source"] = cite(text + " " + whole) or ("Stress is force over area" if "MPa" in whole else "The geometry itself")
            row["method"] = _tidy(f"{expr}: {why}" if symbolic else (why if why and re.fullmatch(r"[\d\s.+\-*/(),esqrtmax]+", expr) else r.get("method") or ""))
        _restate(verb, text, row, summary or {})
        if row["name"] in RULE:
            row["rule"] = True
        if row["name"] in why_beside:
            row["reason"] = why_beside[row["name"]]
        if isinstance(row["value"], float) and not math.isfinite(row["value"]):
            row["value"] = None
        rows.append(row)
    return rows, {"status": rec["status"], "digest": rec["seal"]["digest"], "sealed_at": rec["seal"]["sealed_at"], "limits": rec.get("limits_of_this_record", []), "skipped": skipped}
