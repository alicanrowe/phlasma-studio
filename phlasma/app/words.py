"""What the window says about a finished run, in a maker's words: how far each check is from its limit, why something was refused and which two
numbers clash, what a version changed, what each file is for.

`dress(view, root)` adds all of it when a view is read (server.py, agent.py), from the view and the run's own files, so runs made before a wording
changed read the same as new ones. Nothing here judges or changes a verdict. Where a number is shown another way than the record keeps it, the
record's own number stays beside it as `recorded`."""
import math
import os
import re
import statistics

from . import catalog, handover, units, working, wrong
from .runs import _obj, _read

NEW = {  # the record's table of checks (checks.ROWS, which the drawing code also goes by) -> what the window says
    "Teeth hand over smoothly": "Teeth overlap enough", "Frame spine holds the load": "Back of the frame holds the load", "Frame spine holds a hard twist": "Back of the frame survives over-tightening", "Inside corners hold a hard twist": "Inside corners survive over-tightening", "Top arm holds a hard twist": "Top arm survives over-tightening", "Screw survives a hard twist": "Screw survives over-tightening",
    "Fits have the right clearance": "Fits have the right gap", "Gears are not too wide": "Gear width suits the tooth size",
    **{f"{a} {x}": f"{b} {x}" for a, b in (("Pinion", "Small gear"), ("Gear", "Large gear")) for x in ("shaft holds the twist", "key holds", "has enough metal under its teeth", "has enough teeth")},
    **{f"{a} shaft is strong enough": f"{b} shaft holds the twist" for a, b in (("Pinion", "Small gear"), ("Gear", "Large gear"))},          # runs saved before the name said what is checked
    "Pinion teeth are strong enough": "Small gear\u2019s teeth are strong enough", "Gear teeth are strong enough": "Large gear\u2019s teeth are strong enough"}
OLD = {v: k for k, v in NEW.items() if not k.endswith("shaft is strong enough")}
RULES = {"Enough metal beside the screw hole", "Frame wide enough to cut", "Bolts have room", "Gears are wide enough", "Gear width suits the tooth size", "Small gear has enough teeth", "Small gear has enough metal under its teeth", "Large gear has enough metal under its teeth", "Teeth have room to turn", "Teeth are not too loose"}          # rules of thumb about shape: meeting one exactly is what is meant. Everything else with a number is about strength or about doing its job
TIGHT, MORE = 1.03, 1.25          # a pass with less than this is called what it is; a pass with less than this can be given more margin in one click
MARGIN = {"clamp": "n_frame", "stage": "required_margin", "screw_jack": "strength_factor", "spur_gear": "design_factor", "pressure_vessel": "yield_factor", "shaft_key": "safety_factor"}      # the input that is a kind of part's safety margin
HELD = {"a_mm": "Frame width", "t_mm": "Plate thickness"}      # sizes a generator chooses, which a job can hold as [v, v]
MM_IN = {"cm": 10.0, "in": 25.4, "mm": 1.0}


# ---------------------------------------------------------------- numbers
def num(v, digits=3):
    """as a person writes it: 3 figures, whole numbers from 100 up, a comma only from 10,000"""
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        return "" if v is None else str(v)
    a = abs(v)
    if digits == 3 and a < 0.01:          # no part is known to a hundredth of a hair: 0.00437 mm is 0.004 mm
        digits = 1
    if a >= 10000:
        return f"{v:,.0f}" if digits <= 5 else f"{float(f'{v:.{digits}g}'):,}"
    if a >= 10 ** (digits - 1):
        return f"{v:.0f}"
    return f"{float(f'{v:.{digits}g}'):g}" if a >= 1e-4 else ("0" if a == 0 else f"{v:.{digits}g}")


def exact(v):
    """a number someone typed or chose. Six figures: more is what a conversion leaves behind, not what anyone typed"""
    if not isinstance(v, (int, float)):
        return str(v)
    v = round(v) if abs(v) >= 100000 else float(f"{v:.6g}") if abs(v) < 1000 else round(v, 1)
    return f"{v:,.10g}" if abs(v) >= 10000 else f"{v:.10g}"


def with_unit(text, unit):
    unit = units.SAID.get(unit, unit)
    return text + ("" if not unit else "\u00d7" if unit == "x" else " to 1" if unit == ": 1" else unit if unit[0] in "%\u00b0" else f" {unit}")


def pair(a, b):
    """two numbers to be read side by side, with enough figures that they look different when they are (1.004 and 1, not 1 and 1)"""
    for d in range(3, 8):
        x, y = num(a, d), num(b, d)
        if x != y or a == b:
            return x, y
    return num(a, 8), num(b, 8)


def shown(v, unit, as_unit=None):
    """(value, unit) in the unit the person uses. `as_unit`: a length unit, or the run's units.Units"""
    return units.shown(v, unit, units.pick(as_unit, unit))


def length_unit(verb, request):
    """the unit a garment's sizes are said in: the one that was typed, else centimetres. None for everything else (millimetres)"""
    if catalog.CATALOG.get(verb, {}).get("module") != "garment":
        return None
    t = str(request or "").lower()
    found = [(m.start(), u) for u, rx in (("cm", r"\d\s*(?:cm|centimet)"), ("in", r"\d\s*(?:in\b|inch|\")"), ("mm", r"\d\s*(?:mm|millimet)")) for m in [re.search(rx, t)] if m]
    return min(found)[1] if found else "cm"


# ---------------------------------------------------------------- checks
PLAIN = {  # garments name their checks in block.py; id -> what the window calls them
    "no_penetration": ("Cloth stays outside the body", "Does the cloth stay clear of the body everywhere?"), "at_rest": ("Cloth has come to rest", "Has the cloth all but stopped moving?"),
    "stretch": ("Cloth isn't stretched too far", "Is the cloth stretched no more than it can take?"), "seams_closed": ("Seams are closed", "Do the sewn edges meet?"), "length": ("Length is what you asked for", "Is the finished length close enough?"),
    "chest_ease": ("Room round the chest is as asked", "Is the room round the chest close enough to what was asked?"), "waist_ease": ("Room round the waist is as asked", "Is the room round the waist close enough to what was asked?"), "hip_ease": ("There is room round the hips", "Can the hips move inside it?")}
MATCH = {  # about being as asked or as drawn, where "how many times over" says nothing: the words round the number that was reached, and round what is allowed
    "Seams are closed": ("{} apart", "within {}"), "Sewn edges match": ("{} apart", "within {}"), "Cloth stays outside the body": ("{} of it inside", "at most {}"), "Length is what you asked for": ("{}", "within {}"), "Room round the chest is as asked": ("{}", "within {}"), "Room round the waist is as asked": ("{}", "within {}"),
    "Teeth are the right thickness": ("{}", "within {}"), "Teeth mesh without clashing": ("{} overlapping", "at most {}"), "Ratio is what you asked for": ("{}", "within {}"), "Fits the hole": ("{}", "in the hole you gave"), "Key fits in the hub": ("{}", "in the length of the hub"), "Screw reaches the full opening": ("{}", "{}"), "Pushes hard enough with the softest wire": ("{}", "within {}"), "Not too strong with the stiffest wire": ("{}", "within {}")}
NEAR, NEAR_SHARE = {"Seams are closed": "closed", "Sewn edges match": "they match", "Cloth stays outside the body": "none inside", "Teeth are the right thickness": "matches", "Teeth mesh without clashing": "no overlap"}, 0.2          # what a figure this small a share of what is allowed is called
ASKED = {"Length is what you asked for": "length_mm", "Room round the chest is as asked": "ease_mm", "Room round the waist is as asked": "waist_ease_mm"}


def restate(c):
    """a few rows are kept as a ratio to the perfect value (a tooth 0.9994 as thick as drawn, 0.995 allowed), where the distance from the limit says nothing.
    Those are shown as what they are: how far off, and how far off is allowed."""
    if c.get("recorded") or c.get("value") is None or c.get("limit") is None:
        return
    kept = {k: c[k] for k in ("value", "limit", "op", "unit")}
    if c["unit"] == "x" and c["name"] in ("Teeth are the right thickness", "Pushes hard enough with the softest wire"):
        off = max(0.0, 100 * (1 - c["value"])) if "softest" in c["name"] else abs(100 * (1 - c["value"]))
        c.update(value=off, limit=100 * (1 - c["limit"]), op="<=", unit="% weaker" if "softest" in c["name"] else "% off")
    elif c["unit"] == "x" and c["name"] == "Not too strong with the stiffest wire":
        c.update(value=max(0.0, 100 * (c["value"] - 1)), limit=100 * (c["limit"] - 1), op="<=", unit="% stronger")
    elif c["name"].endswith("motor stays cool enough") and (warm := re.search(r" K on (-?[\d.]+) C", (c.get("sealed") or c).get("method") or "")):          # a temperature has no zero to measure from: what the current makes is the rise over the room
        room_ = float(warm[1])
        if c["limit"] <= room_:
            return
        c.update(value=round(c["value"] - room_, 4), limit=c["limit"] - room_, unit="\u00b0C over the room")
    elif c["op"][0] == "<" and not c["unit"] and c["limit"] == 1:          # a share of a rating
        c.update(value=100 * c["value"], limit=100.0, unit="% of their rating")
    else:
        return
    c["limit"], c["recorded"] = round(c["limit"], 6), kept
    c["margin"] = round(c["limit"] / c["value"], 3) if c["value"] else None


def room(c):
    """how many times over the limit is met: 1 is exactly at it, under 1 has failed. inf when what is limited is not there at all; None for a yes or no"""
    v, lim = c.get("value"), c.get("limit")
    if c.get("yes_no") or not isinstance(v, (int, float)) or not isinstance(lim, (int, float)):
        return None
    most = c["op"][0] == "<"
    if most:
        return math.inf if v <= 0 else lim / v
    return math.inf if lim <= 0 else v / lim


def times(r):
    """a multiple, never rounded to the better side of the limit: 0.9996 is 0.999, not 1"""
    if r <= 0:          # there is less than none of it, such as metal beside a hole that breaks out
        return "0\u00d7"
    if r >= 10:
        return f"{r:.0f}\u00d7"
    if 0.995 <= r < 1:
        return f"{math.floor(r * 1000 + 1e-9) / 1000:g}\u00d7" if r < 0.9999 else "just under 1\u00d7"
    if r < 1:
        return f"{float(f'{r:.2f}'):g}\u00d7"
    return f"{f'{r:.2f}' if abs(r - round(r)) >= 0.005 else round(r)}\u00d7" if r < 3 else f"{num(r, 2)}\u00d7"


def short(c):
    """how far a check is from its limit, one unit for every check: "1.05\u00d7 what's needed". A tolerance check says what it came to instead."""
    if c["status"] == "open":
        return "not settled"
    if c.get("actual_text"):
        return c["actual_text"]
    r = room(c)
    if c.get("limit") == 0 and c["op"][0] == "<" and not c.get("yes_no"):          # nothing is allowed, so there is no multiple of it
        return c["value_text"] if c.get("value") else "None"
    if r is None:
        return "No" if c["status"] == "fail" else "Yes"
    return "over 10\u00d7 what's needed" if r > 10 else f"{times(r)} what's needed"


def match(c, job, unit, verb, asked=None):
    """`actual_text` and `asked_text` of a check that is about being as asked or as drawn: "62.5 cm", "asked 62, within 1 cm\""""
    now, most = MATCH[c["name"]]
    if c["name"] in NEAR and 0 <= c["value"] <= NEAR_SHARE * c["limit"]:          # five thousandths of a millimetre is closed to anyone who sews
        c["actual_text"], c["asked_text"] = NEAR[c["name"]], most.format(c["limit_text"].removeprefix("at most "))
        return
    if c["name"] in ("Fits the hole", "Key fits in the hub") and c["unit"] == "x":          # kept as the room over the size, so 1 is exactly full
        over = 100 * ((room(c) or 0) - 1)
        c["actual_text"], c["asked_text"] = "fills it exactly" if 0 <= over < 0.5 else f"{num(over, 2)}% to spare" if over > 0 else f"{num(max(-over, 0.1), 2)}% too big", most
        return
    fig, far = c["value_text"], c["limit_text"].removeprefix("at most ")
    key, raw = ASKED.get(c["name"]), (c.get("sealed") or c).get("method") or ""
    if key and isinstance(job.get(key, 0), (int, float)):
        want = job.get(key) or next((i["default"] for i in catalog.CATALOG[verb]["inputs"] if i["key"] == key), None)
        m = re.search(r"(-?\d+(?:\.\d+)?) mm of room|: (-?\d+(?:\.\d+)?) mm\s*$", raw)
        if want and m:
            (x, u), (y, _) = (shown(float(v), "mm", unit) for v in (m[1] or m[2], want))
            far = with_unit(num(round(shown(c["limit"], "mm", unit)[0], 2)), u)
            n = 2 if u == "in" else 1
            c["actual_text"], c["asked_text"] = with_unit(num(round(x, n), 4), u), f"{'asked' if asked is None or key in asked else 'aimed for'} {num(round(y, n), 4)}, within {far}"
            return
    m = re.search(r"= (\d+(?:\.\d+)?) against (\d+(?:\.\d+)?)", raw) if c["name"].startswith("Ratio") else None
    if m:
        c["actual_text"], c["asked_text"] = f"{num(float(m[1]), 4)} to 1", f"asked {num(float(m[2]), 4)}, within {far}"
        return
    c["actual_text"], c["asked_text"] = now.format(fig), most.format(far)


def held_sizes(job):
    """the sizes a job holds: [{key, label, value, unit}]"""
    return [{"key": k, "label": HELD.get(k) or _held_label(k), "value": v[0], "unit": "mm"} for k, v in (job or {}).items() if (k in HELD or k.startswith("hold_")) and isinstance(v, (list, tuple)) and len(v) == 2 and v[0] == v[1]]


def size(v, unit=None):
    """a length in mm, in the person's unit: "14 mm", "0.55 in\""""
    x, u = shown(v, "mm", unit)
    return with_unit(exact(x) if u == "mm" else (units.inches(x) if u == "in" else None) or num(x), u)


def _held_label(key):
    from .make_spec import hold_label
    return hold_label(key)


def fixed(job, unit=None):
    """the same as words, for a list: "frame width locked at 14 mm\""""
    return joined([f"{h['label'].lower()} locked at {size(h['value'], unit)}" for h in held_sizes(job)])


FULL = ("clamp", "stage", "spring", "shaft_bearing", "screw_jack", "spur_gear", "pressure_vessel", "shaft_key")          # the kinds whose checks are all named in checks.ROWS
FRAME = ("Frame survives repeated use", "Back of the frame holds the load", "Top arm holds the load", "Back of the frame survives over-tightening", "Top arm survives over-tightening", "Frame threads don't strip", "Enough metal beside the screw hole", "Frame wide enough to cut", "Screw reaches the full opening")
THICK = ("Enough metal beside the screw hole",)                 # only the plate's thickness moves it
WIDE = ("Frame threads don't strip", "Screw reaches the full opening")          # only the frame's width does


def speak(c):
    """the sentences a check is told in: `wrong`, what goes wrong when it fails, and `answer`, what a check about being as asked came to"""
    c.pop("wrong", None), c.pop("answer", None)
    if c["status"] == "fail":
        c["wrong"] = wrong.wrong(c["name"])
    if c.get("kind") == "match" and c.get("actual_text"):
        c["answer"] = wrong.answer(c)


def _check(c, job, unit, verb=None, asked=None):
    c["name"] = NEW.get(c["name"], c["name"])
    if c["name"] == "Gear width suits the tooth size":
        c["question"] = "Is the gear no wider than teeth this size can share the load across?"
    if c["id"] in PLAIN:
        c["name"], c["question"] = PLAIN[c["id"]]
    if c["id"] == "at_rest":
        c.setdefault("recorded", {k: c[k] for k in ("value", "limit", "op", "unit")})
        c["yes_no"] = True          # the drape runs on until the cloth moves slower than this, so how near it came says nothing
        speed = c["value"] / 0.025 if c["unit"] == "mm" else c["value"]          # older runs kept the millimetres moved in the last fortieth of a second
    if c["name"] in OLD or c["name"] in RULES or verb in FULL:          # runs made before the list changed are told by today's
        c.pop("rule", None) if c["name"] not in RULES else c.update(rule=True)
    restate(c)
    trust(c)
    if c.get("said") and isinstance(unit, units.Units):
        c["said"] = {k: units.say(t, unit) for k, t in c["said"].items()}
        c["question"] = units.say(c["question"], unit)
    said = c.get("said")          # a made part's rows come with their own words for what was reached and what was asked
    c["kind"] = "match" if said else "match" if c["name"] in MATCH and not c["yes_no"] and c["value"] is not None else "margin"
    c.pop("actual_text", None)
    c["short"] = short(c)
    if c["id"] == "at_rest" and c["status"] == "pass":
        c["short"] = f"{'almost still' if speed <= 10 else 'still settling'}, {max(speed, 1):.0f} mm/s"          # 10 mm/s: block_skin.STILL, which older runs were not held to
    if c["yes_no"] and c["status"] == "pass" and c["name"].startswith("Doesn\u2019t buckle"):          # from 20 on it isn't worked out (judge.SLENDER), and that much is known
        c["short"] = "over 20\u00d7 your load"
    if c["yes_no"] or c["value"] is None:
        c["value_text"], c["limit_text"] = c["short"], ""
    else:
        fine = unit != "in" and max(abs(c["value"]), abs(c["limit"])) < 30          # a tolerance of a few millimetres reads as millimetres, whatever the garment is measured in
        (v, u), (lim, _) = (shown(c[k], c["unit"], None if fine and (not isinstance(unit, units.Units) or c["unit"] == "mm" and max(abs(c["value"]), abs(c["limit"])) < 1) else unit) for k in ("value", "limit"))
        a, b = pair(v, lim) if u != "in" else pair(round(v, 2), round(lim, 2))
        if u[:1] == "%" and v < 10 and num(v, 2) != b:
            a = num(v, 2)
        if u == "x" and v < 1 and num(v, 2) != b:
            a = num(v, 2)
        if u == "in":          # one way to write a size on a page: a fraction wherever it falls on one
            a, b = units.inches(v) or a, units.inches(lim) or b
        if u == "h" and v >= 1000:          # a life worked out to the hour says more than anyone knows
            a = f"about {float(f'{v:.2g}'):,.0f}" if float(f"{v:.2g}") >= lim or v < lim else a
        most = c["op"][0] == "<"
        c["value_text"], c["limit_text"] = with_unit(a, u), f"{'at most' if most else 'at least'} {with_unit(b, u.split(' ')[0] if u.startswith('%') else u)}"
        if c["kind"] == "match" and c["name"] in MATCH:
            match(c, job, unit, verb, asked)
            c["short"] = short(c)
    if said:
        c.update(actual_text=said["actual"], asked_text=said["asked"], short=said["actual"])
    speak(c)
    r = room(c)
    if c["kind"] == "margin" and c["unit"] == "x" and r is not None and isinstance(c["limit"], (int, float)) and c["limit"] != 1 and r != math.inf:          # one scale: the share of what was asked for, and how it comes about
        c["scale_text"] = f"{times(r)} what's needed (a margin of {c['value_text'].removesuffix(chr(0xd7))}, where {num(c['limit'])} is asked for)"
    if c.get("rule") and c["status"] == "pass" and r is not None and r != math.inf:
        c["short"] = f"{c['value_text']}, needs {c['limit_text'].removeprefix('at least ')}".replace(" x t,", "\u00d7 thickness,").replace(" x t", "\u00d7") if r < 1.005 else "over 10\u00d7 the rule" if r > 10 else f"{times(r)} the rule"
    c["tight"] = c["kind"] == "margin" and c["status"] == "pass" and not c.get("rule") and r is not None and r < TIGHT
    if c.get("told"):
        c.setdefault("sealed", {k: c.get(k, "") for k in ("method", "source", "assumes")})
        c.update(c["told"], source="; ".join(q["title"] for q in c["told"]["sources"]) or c["sealed"]["source"])
    elif c.get("method") or c.get("sealed"):
        raw = c.setdefault("sealed", {k: c.get(k, "") for k in ("method", "source", "assumes")})          # the record's own words, for whoever audits it
        c.update(working.say(OLD.get(c["name"], c["name"]), raw["method"], raw["source"], raw["assumes"]))
        c["source"] = "; ".join(q["title"] for q in c["sources"]) or "A rule chosen here, not from a standard"
    held = [h["key"] for h in held_sizes(job)]
    if verb == "clamp" and c["name"] in FRAME:          # a held size is what the search can no longer change, so it comes before everything that was asked for
        c["inputs"] = [k for k in c["inputs"] if k != "n_frame"] if (verb, c["name"]) in LEVERS else c["inputs"]
        mine = [k for k in HELD if not (k == "a_mm" and c["name"] in THICK) and not (k == "t_mm" and c["name"] in WIDE)]
        asked = [k for k in c["inputs"] if k not in HELD] + (["n_frame"] if "n_frame" not in c["inputs"] and (verb, c["name"]) not in LEVERS else [])
        c["inputs"] = [*(k for k in mine if k in held), *asked, *(k for k in mine if k not in held)]          # a size the search chose can be held too, so it is offered last
    ways = LEVERS.get((verb, c["name"]))
    if ways:
        c["levers"] = [{"key": k, "way": w} for k, w in sorted(ways, key=lambda q: q[0] not in held)]
        c["inputs"] = [q["key"] for q in c["levers"]]


# which inputs move a check's number, the strongest first, and the way that gives more room (+1 larger, -1 smaller, 0 another choice). Found by moving each input a quarter up and a
# fifth down and reading the check again, a clamp's with its frame held (tests/test_app_levers.py repeats it). A check that isn't here is about a size that is chosen again for
# every change, so its number can go either way. A safety margin isn't listed: it moves what is asked, not what the part can take.
_LOAD = {"load": (("a_mm", 1), ("t_mm", 1), ("force_n", -1), ("throat_mm", -1), ("frame_material", 0)), "hand": (("a_mm", 1), ("t_mm", 1), ("hand_torque_nm", -1), ("throat_mm", -1), ("frame_material", 0))}
LEVERS = {
    **{("clamp", f"{w} {v}"): _LOAD[k] for w, vs in (("Back of the frame", ("holds the load", "survives over-tightening")), ("Inside corners", ("hold the load", "survive over-tightening")), ("Top arm", ("holds the load", "survives over-tightening"))) for v, k in zip(vs, ("load", "hand"))},
    ("clamp", "Hand torque makes the force"): (("hand_torque_nm", 1), ("force_n", -1)), ("clamp", "Screw survives over-tightening"): (("hand_torque_nm", -1),), ("clamp", "Screw stays straight"): (("hand_torque_nm", -1), ("opening_mm", -1)),
    ("clamp", "Frame threads don't strip"): (("a_mm", 1), ("hand_torque_nm", -1)), ("clamp", "Enough metal beside the screw hole"): (("t_mm", 1),), ("clamp", "Frame wide enough to cut"): (("a_mm", 1), ("t_mm", -1)),
    ("clamp", "Screw survives repeated use"): (("force_n", -1),), ("clamp", "Screw reaches the full opening"): (("opening_mm", -1),),
    ("shaft_bearing", "Bearings last long enough"): (("radial_load_n", -1), ("rpm", -1), ("required_life_h", -1)), ("shaft_bearing", "Bearings can run this fast"): (("rpm", -1),),
    ("screw_jack", "Thrust bearing carries the load"): (("load_n", -1),), ("screw_jack", "Screw is strong enough"): (("load_n", -1),), ("screw_jack", "Screw doesn't buckle"): (("stroke_mm", -1), ("load_n", -1)), ("screw_jack", "Motor is strong enough"): (("load_n", -1), ("speed_mm_s", -1)),
    ("pressure_vessel", "Tube wall holds the pressure"): (("pressure_mpa", -1), ("inner_diameter_mm", -1), ("min_wall_mm", 1)), ("pressure_vessel", "Wall holds where the flange bends it"): (("pressure_mpa", -1), ("inner_diameter_mm", -1)), ("pressure_vessel", "Flanges hold the end force"): (("pressure_mpa", -1), ("inner_diameter_mm", -1)), ("pressure_vessel", "Caps stay shut"): (("inner_diameter_mm", -1), ("pressure_mpa", -1))}


def more(verb, job, c):
    """one click that gives the closest check more room: a larger safety margin, when it is one that this check follows; else a stouter part or a tenth less asked of it; else None"""
    i = next((i for i in catalog.inputs(verb, job) if i["unit"] == "x" and (i["key"] in c["inputs"] or i["key"] == MARGIN.get(verb) and verb == "clamp" and c["name"] in {n for v, n in LEVERS if v == verb})), None)
    if any(h["key"] in c["inputs"] for h in held_sizes(job)):
        return None
    if not i or not re.search(r"holds?\b|survives?\b|strong enough|shear|crush|suits the tooth", c["name"]):
        return ease(verb, job, c)
    k, now = i["key"], job.get(i["key"], i["default"])
    to = min(i["max"], math.ceil(now * 1.25 * 2 - 1e-9) / 2)
    return {"text": f"Build it with more margin: {low(i['label'])} {num(now)}\u00d7 \u2192 {num(to)}\u00d7", "key": k, "set": {k: _whole(to)}} if to > now else None


EASE = {"shaft_bearing": ("min_bore_mm", "required_life_h")}          # what to move first, where the order in fixes.HELPS isn't the kindest


def ease(verb, job, c):
    """one input moved about a tenth the way that helps this check: {text, key, set}, or None. It is offered as a change to look at, not as a promise"""
    from .fixes import DOWN, HELPS, UP
    if verb == "spring":        # the lightest spring that passes is always near one limit: a wider hole, a softer push or a shorter squeeze each came out at 1.00 to 1.06 times again
        return None
    spec, ways = {i["key"]: i for i in catalog.inputs(verb, job)}, HELPS.get(verb, {})
    for k in [*(k for k in EASE.get(verb, ()) if k in ways or k in c["inputs"]), *(k for k in c["inputs"] if k in ways)]:
        i, now = spec[k], job.get(k, spec[k]["default"])
        up = k in ("min_bore_mm", "max_od_mm") or ways.get(k) == UP
        if not (up or ways.get(k) == DOWN or k in EASE.get(verb, ())) or not isinstance(now, (int, float)) or not now:
            continue
        n = max(1, round(abs(now) * 0.1 / i["step"]))
        to = round(min(i["max"], max(i["min"], now + (n if up else -n) * i["step"])), 6)
        if to != now:
            return {"text": f"{i['label']} {value_of(i, now)} \u2192 {value_of(i, to)}", "key": k, "set": {k: _whole(to)}}
    return None


def _whole(v):
    return int(v) if v == int(v) else v


def figure_error(checks):
    """how far the strength figure itself may be off, as a share: what two runs of the calculation, one finer than the other, differ by. 0 where a part has no such figure"""
    return max((float(c["value"]) / 100 for c in checks if c.get("back") and re.search(r"stress|Strength", c["name"]) and isinstance(c.get("value"), (int, float))), default=0.0)


def closest(checks, verb=None, job=None):
    """the passing check with the least room, as a sentence: {id, text, tight, more}; None when nothing measured is near anything"""
    near = [(room(c), c) for c in checks if c["status"] == "pass" and c.get("kind", "margin") == "margin" and not c.get("rule") and not c.get("back") and room(c) not in (None, math.inf)]
    if not near:
        return None
    r, c = min(near, key=lambda q: q[0])
    if r >= 2:
        if any(q["name"] in ("Key fits in the hub", "Fits the hole") and q["status"] == "pass" for q in checks):          # the fit stands right below, with less to spare
            return {"id": c["id"], "text": "Every check of strength has at least twice what's needed.", "tight": False, "more": None}
        every = "every check of strength and function" if any(q.get("rule") and (room(q) or 9) < 2 for q in checks) else "every measured check"
        return {"id": c["id"], "text": f"Nothing is near its limit: {every} has at least twice what's needed.", "tight": False, "more": None}
    aside = ", rules of thumb aside" if any(q.get("rule") and q["status"] == "pass" and (room(q) or 9) < r for q in checks) else ""          # one of those stands below with less to spare
    err = figure_error(checks) if c["name"].startswith("Holds the load") else 0.0
    if r < 1 + err:
        return {"id": c["id"], "text": f"Too close to call: {about_(c['name'])}, {c['short']}, and that figure is only good to about {max(100 * err, 1):.0f}%.", "tight": True, "unsure": True, "more": more(verb, job or {}, c)}
    return {"id": c["id"], "text": f"{c['name']}, but with almost nothing to spare: {c['short']}." if r < TIGHT else f"Closest to its limit{aside}: {about_(c['name'])}, {c['short']}.", "tight": r < TIGHT, "more": more(verb, job or {}, c) if r < MORE else None}


def about_(name):
    """a check's name where a thing is meant: "holds the load" says nothing without the part that does it"""
    return f"how well it {low(name)}" if name.startswith("Holds") else f"that it {low(name)}" if name.startswith("Doesn\u2019t") else low(name)


def group(c):
    """where a check stands in every list: "limit" (strength and function, which is what "closest to its limit" is about), "rule" (a rule of thumb about shape), "asked" (being as asked), "yes" (yes or no)"""
    return "yes" if c.get("yes_no") or c.get("back") and c["status"] == "pass" or c["status"] == "open" or room(c) is None else "asked" if c.get("kind") == "match" else "rule" if c.get("rule") else "limit"


# the program's checks of its own work (is the file the part, is the sum fine enough): worth doing, but they say nothing of the part, so they stand apart and aren't counted with the checks that do
SELF = re.compile(r"^(?:Files are the part that was checked|Drawing (?:matches the part|gives every size)|.* figure (?:is good enough to go by|can be trusted)|The (?:material|threads?) (?:is|are) the ones? you named)$")
WORDED = {"material": ("The material is the one you named", "Is it the grade, temper and filling your words name?"), "threads": ("The threads are the ones you named", "Do the threads have the pitch your words name?")}


def worded(v):
    """the rows that hold the part against the request's own words, under a name; out with the ones of older runs whose words named nothing to look for"""
    from ..request.words import names_grade, names_thread
    out = []
    for c in v.get("checks") or []:
        k = next((k for k in WORDED if c["name"].endswith(f"request's own words: {k}") or c["name"].endswith(f"request\u2019s own words: {k}")), None)
        if k and c["status"] == "pass" and not {"material": names_grade, "threads": names_thread}[k](str(v.get("request") or "")):
            continue
        if k:
            c.update(name=WORDED[k][0], question=WORDED[k][1], yes_no=True)
        out.append(c)
    if "checks" in v:
        v["checks"] = out


def counted(checks):
    """the checks a headline counts: those about the part, and any other that does not pass"""
    return [c for c in checks if not SELF.search(c["name"]) or c["status"] != "pass"]


def rank(checks):
    """the one order for the window and the report: what fails, then strength and function with the closest to its limit first, rules of thumb, what was asked for, and the yes or no. Says each one's `group`"""
    for c in checks:
        c["group"] = group(c)
        if SELF.search(c["name"]):
            c["self"] = True
    order = ("limit", "rule", "asked", "yes")
    checks.sort(key=lambda c: (c["status"] != "fail", bool(c.get("self")), order.index(c["group"]), room(c) if c["group"] in ("limit", "rule") else 0))          # the sort keeps the record's own order among equals
    return checks


def low(s):
    return s[:1].lower() + s[1:] if re.match(r"[A-Z][a-z']", s) else s


def joined(words):
    return " and ".join([", ".join(words[:-1]), words[-1]]) if len(words) > 1 else "".join(words)


# ---------------------------------------------------------------- refusals
def _hand(job):
    """(force, screw): the most this hand torque gives from any screw it would not overload and that would last at the force asked for, as the hand-force chart
    marks it; and the same without asking that it lasts"""
    from ..cad import clamp as C
    T, F = float(job["hand_torque_nm"]), float(job["force_n"])
    got = [(f, name, C.lasts(F, At)) for name, d, pitch, At in C.ISO_COARSE for f in [C.winds_to(d, pitch, T, float(job.get("opening_mm") or 0))] if f]
    return max((g[:2] for g in got if g[2]), default=(0.0, None)), max((g[:2] for g in got), default=(0.0, None))


def _clamp(job, m, say):
    F, (lasts, best) = float(job["force_n"]), _hand(job)
    if not best[1]:
        return f"{say('hand_torque_nm')} of hand torque would overload or bow every screw from M6 to M12.", ["hand_torque_nm", "force_n"], "hand-force"
    if not lasts[1] or best[0] >= F:
        return f"The screws that turn {say('hand_torque_nm')} into {say('force_n')} would crack from being tightened again and again.", ["force_n", "hand_torque_nm"], "hand-force"
    return f"{say('hand_torque_nm')} of hand torque can't make {say('force_n')} of squeeze. With an {lasts[1]}, the smallest screw that would last at that force, it gives {num(lasts[0])} N.", ["force_n", "hand_torque_nm"], "hand-force"


def _frame(job, m, say):
    held = [f"{h['label'].lower()} locked at {h['value']:.6g} mm" for h in held_sizes(job)]
    return f"No frame here takes {say('force_n')} with a {say('throat_mm')} throat{' and the ' + joined(held) if held else ''}.", ["force_n", "throat_mm", "hand_torque_nm", "frame_material"], None


def _base(job, m, say):
    """the base plate is checked as a beam across its longer side, so the longer travel is what bends it most"""
    far = sorted(("x_travel_mm", "y_travel_mm"), key=lambda k: -(float(job[k]) + (20 if k == "x_travel_mm" else 0)))          # the plates add 20 mm more along X (stage.build_design)
    allowed = f"the {num(float(m[1]))} mm step asked for" if job.get("resolution_mm") else f"the {num(float(m[1]))} mm allowed"
    return f"Even the thickest base plate here, 30 mm, would bend more than {allowed} with {say('x_travel_mm')} by {say('y_travel_mm')} of travel, {say('payload_kg')} on top and the plates' own weight.", [*far, "payload_kg", "process_force_n", "resolution_mm"], None


def _gear(job, m, say):
    return f"Even the largest teeth here can't carry {say('torque_nm')} at a ratio of {say('ratio')} in this material with the margin asked for.", ["torque_nm", "ratio", "material", "design_factor"], None


def _jack(job, m, say):
    from .charts import jack_best
    b, extra = jack_best(job), ""
    if b:
        least = f"{exact(b['load'])} N" if b["load"] else ""
        extra = f" The strongest motor in the list, {b['motor']}, " + (f"raises {least} at that speed" if least else "raises nothing at that speed") + (f", or {say('load_n')} at up to {exact(b['speed'])} mm/s." if b["speed"] else ". Going slower doesn't help: that load is too much for it at any speed." if least else ".")
    return f"No motor in the list can raise {say('load_n')} at {say('speed_mm_s')} with {say('margin')} the torque it takes.{extra}", ["load_n", "speed_mm_s", "lubrication"], "motor"


REFUSE = {  # verb -> [(words in the engine's own message, (job, match, say) -> (reason, inputs that clash, chart))]
    "clamp": [(r"no M6-M12 screw", _clamp), (r"no frame with arm", _frame)],
    "stage": [(r"base plate sags more than (\S+) mm", _base), (r"drives the (\w)_?\w* axis", lambda j, m, say: (f"No motor and lead screw in the list can move {say('payload_kg')} along {m[1].upper()} at {say('max_speed_mm_s')} with {say('required_margin')} the torque to spare.", ["max_speed_mm_s", "payload_kg", "accel_mm_s2", "process_force_n"], None))],
    "spring": [(r"no music-wire spring", lambda j, m, say: (f"No spring that fits inside {say('max_od_mm')} pushes {say('force_n')} at {say('deflection_mm')} without the wire giving way or the spring bowing sideways.", ["max_od_mm", "force_n", "deflection_mm"], None))],
    "shaft_bearing": [(r"no listed bearing", lambda j, m, say: (f"None of the bearings here, for shafts of 10 to 20 mm, lasts {say('required_life_h')} under {say('radial_load_n')} at {say('rpm')}.", ["required_life_h", "radial_load_n", "rpm"], None)),
                      (r"but no shaft the size", lambda j, m, say: (f"The bearings would last, but a shaft thin enough to fit them bends too much under {say('radial_load_n')} across {say('span_mm')}.", ["radial_load_n", "span_mm"], None))],
    "screw_jack": [(r"would whip", lambda j, m, say: (f"Every screw that is strong enough would spin so fast for {say('speed_mm_s')} that it whips like a skipping rope over {say('stroke_mm')}.", ["speed_mm_s", "stroke_mm"], None)), (r"no listed screw", lambda j, m, say: (f"No screw in the list, 10 to 24 mm across, pushes {say('load_n')} over {say('stroke_mm')} without bowing, and stays put when the power is off.", ["load_n", "stroke_mm"], None)),
                   (r"no listed motor", _jack), (r"no listed thrust bearing", lambda j, m, say: (f"No thrust bearing in the list that fits round the screw carries {say('load_n')} at this speed.", ["load_n", "speed_mm_s"], None))],
    "spur_gear": [(r"even the smallest pinion runs at (\S+) m/s", lambda j, m, say: (f"At {say('pinion_rpm')} even the smallest gear here passes its teeth at {m[1]} m/s, which is too fast for teeth cut this way.", ["pinion_rpm"], None)), (r"no module up to", _gear)],
    "pressure_vessel": [(r"no wall and flange", lambda j, m, say: (f"No wall and flange that fit in {say('length_mm')} hold {say('pressure_mpa')}: the bolts pull beside the wall and bend it too far.", ["pressure_mpa", "length_mm", "inner_diameter_mm"], None)), (r"no wall within", lambda j, m, say: (f"No sensible wall holds {say('pressure_mpa')} in a tube {say('inner_diameter_mm')} inside in this material.", ["pressure_mpa", "inner_diameter_mm", "material"], None)),
                        (r"no bolt count", lambda j, m, say: (f"Even 32 bolts can't hold the caps on at {say('pressure_mpa')} in a tube {say('inner_diameter_mm')} inside.", ["pressure_mpa", "inner_diameter_mm"], None))],
    "shaft_key": [(r"twists a (\S+) mm shaft", lambda j, m, say: (f"{say('torque_nm')} would twist a {say('shaft_diameter_mm')} shaft out of shape before the key gave way.", ["torque_nm", "shaft_diameter_mm", "safety_factor"], None)), (r"no key of (\S+) x (\S+) mm", lambda j, m, say: (f"The key that fits a {say('shaft_diameter_mm')} shaft is {m[1]} by {m[2]} mm, and even as long as the {say('hub_length_mm')} hub it can't carry {say('torque_nm')}.", ["torque_nm", "hub_length_mm", "shaft_diameter_mm"], None)),
                  (r"no key size listed", lambda j, m, say: (f"The key standard has no size for a {say('shaft_diameter_mm')} shaft. It covers shafts over 6 and up to 58 mm.", ["shaft_diameter_mm"], None))],
    "vest": [(r"close at the waist", lambda j, m, say: (None, ["waist_mm", "chest_mm", "ease_mm"], None)), (r"no hip panel", lambda j, m, say: (None, ["hip_mm", "chest_mm"], None)), (r"cm shoulder", lambda j, m, say: (None, ["shoulder_mm", "chest_mm"], None)),
             (r"^too short", lambda j, m, say: (None, ["length_mm"], None)), (r"neckline would run", lambda j, m, say: (None, ["neck_drop_mm", "length_mm"], None))],
    "skirt": [(r"larger than the waist", lambda j, m, say: (None, ["hip_mm", "waist_mm"], None))]}


def value_of(i, v, unit=None):
    """an input's value in words: "80 mm", "304 stainless", "not set\""""
    if i.get("type") == "choice":
        return next((c["label"] for c in i["choices"] if c["value"] == v), str(v).replace("_", " "))
    if v == 0 and i.get("zero"):
        return i["zero"]
    if i.get("key") == "load_position":
        return "halfway along" if v == 0.5 else f"{num(v)} of the way along"
    x, u = units.shown(v, i.get("unit", ""), units.pick(unit, i.get("unit", ""), i.get("key")))
    return with_unit((units.inches(x) if u == "in" and i.get("unit") == "mm" else None) or (exact(round(x, 4)) if isinstance(x, float) else exact(x)), u)


def refusal(verb, job, error, inputs, unit=None):
    """{reason, clash: [{key, label, value_text, assumed}], chart} of the engine's own message, or {} when this file has no better words for it.
    The two or three inputs that cannot be had together come first to last by how much they matter; `assumed` marks one that was never asked for."""
    spec = {i["key"]: i for i in catalog.inputs(verb, job)}
    full = {**{k: i["default"] for k, i in spec.items()}, **{k: v for k, v in (job or {}).items() if v is not None}}
    source = {i["key"]: i.get("source") for i in inputs}
    for rx, say in REFUSE.get(verb, []):
        m = re.search(rx, error or "")
        if not m:
            continue
        try:
            reason, keys, chart = say(full, m, lambda k: value_of(spec[k], full[k], unit))
        except Exception:  # noqa: BLE001 - odd inputs: the engine's own words stand
            return {}
        keys = [k for k in keys if k in spec and full.get(k) not in (0, None)]
        clash = [{"key": k, "label": spec[k]["label"], "value_text": value_of(spec[k], full[k], unit), "assumed": source.get(k) in ("assumed", "default")} for k in keys]
        guessed = [q["label"].lower() for q in clash[:2] if q["assumed"] and spec[q["key"]].get("required")]
        if reason and guessed:
            reason += f" The {joined(guessed)} {'was' if len(guessed) == 1 else 'were'} assumed, not asked for."
        reason = units.say(reason, unit)
        return {**({"reason": reason} if reason else {}), "clash": clash, "chart": chart}
    return {}


# ---------------------------------------------------------------- versions
def changes(verb, old, new, unit=None, was=None):
    """what differs between two jobs: [{key, label, from, to, text}], values in words, held sizes included. `was`: the units of the old one, for a number that is now given in another unit"""
    spec = {**{i["key"]: i for i in catalog.inputs(verb, old)}, **{i["key"]: i for i in catalog.inputs(verb, new)}}
    out = []
    live = [{i["key"]: i.get("value") for i in catalog.inputs(verb, j)} for j in (old, new)] if verb == "make" else [{}, {}]          # what follows from a change moves too: screws that come closer together in a shorter back
    close = lambda a, b: a == b or all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (a, b)) and abs(a - b) <= 1e-4 * max(abs(a), abs(b))          # 40 lb is 18.1437 kg to one and 18.143695 to the other
    first = {i["key"]: i["default"] for i in catalog.inputs(verb, old)} if verb == "make" and (old or {}).get("spec") != (new or {}).get("spec") else {}          # a made part whose request was read again, with a load it didn't have: what it had then is its own
    for k, i in spec.items():
        if first and k not in first and k not in old:
            if re.fullmatch(r"load\d+", k):
                out.append({"key": k, "label": i["label"], "from": "", "to": value_of(i, new.get(k, i["default"]), unit), "text": f"{i['label']} {value_of(i, new.get(k, i['default']), unit)}"})
            continue
        a, b = (v[0] if isinstance(v, (list, tuple)) and len(v) == 2 else v for v in (old.get(k, first.get(k, i["default"])), new.get(k, i["default"])))
        if not first and k not in old and k not in new and None not in (live[0].get(k), live[1].get(k)):
            a, b = live[0][k], live[1][k]
        if close(a, b):
            continue
        if a != b and i["type"] == "number" and None in (a, b):          # a size nobody had given, or one that is let go again
            x = value_of(i, b if a is None else a, unit)
            out.append({"key": k, "label": i["label"], "from": "" if a is None else x, "to": "" if b is None else x, **({"gone": "set"} if b is None else {}), "text": f"{i['label']} {x}" if a is None else f"{i['label']} no longer set"})
        elif a != b and (verb == "make" or a is not None and b is not None):
            ua = was if was is not None and i["type"] == "number" and units.pick(was, i["unit"], k) != units.pick(unit, i["unit"], k) and units.system_of(was) == units.system_of(unit) else unit
            x, y = value_of(i, a, ua), value_of(i, b, unit)
            if i["type"] == "number" and a is not None:          # "80 to 100 mm": the unit once
                u = with_unit("", units.shown(1, i["unit"], units.pick(unit, i["unit"], k))[1])
                x = x[:-len(u)] if u and x.endswith(u) and y.endswith(u) else x
            out.append({"key": k, "label": i["label"], "from": value_of(i, a, ua), "to": value_of(i, b, unit), "text": f"{i['label']} {x} \u2192 {y}" if a is not None else f"{i['label']} {y}"})
    was, now = ({h["key"]: h["value"] for h in held_sizes(j)} for j in (old, new))
    names = {h["key"]: h["label"] for j in (old, new) for h in held_sizes(j)}
    mm = lambda v: size(v, unit)
    for k, label in names.items():
        a, b = was.get(k), now.get(k)
        if a != b:
            text = f"{label} locked at {mm(b)}" if a is None else f"{label} no longer locked" if b is None else f"{label} {mm(a)} \u2192 {mm(b)}"
            out.append({"key": k, "label": label, **({"gone": "locked"} if b is None else {}), "from": "" if a is None else mm(a), "to": "" if b is None else mm(b), "text": text})
    return out


def label(diff):
    """a version's name from what changed in it"""
    if not diff:
        return "Same sizes, made again"
    t = texts(diff)
    return joined(t) if len(t) < 3 else f"{t[0]}, {t[1]} and {len(t) - 2} more"


def texts(diff):
    """each change in words, ready to be joined; sizes that were let go together are said together: "Frame width and plate thickness no longer locked\""""
    out = []
    for how in ("", "locked", "set"):
        mine = [d for d in diff if d.get("gone", "") == how]
        names = [d["label"] for d in mine]
        out += [d["text"] for d in mine] if not how or len(mine) < 2 else [f"{joined([names[0], *map(low, names[1:])])} no longer {how}"]
    return [*out[:1], *map(low, out[1:])]


def summary(verb, job, unit=None):
    """a part in one line, by the first three things asked for: "opening 80 mm, throat 60 mm, clamp force 2000 N\""""
    if verb == "make":
        from .make_spec import summary as made
        return made(job, unit)
    spec = [i for i in catalog.inputs(verb, job) if i["required"]][:3]
    return ", ".join(f"{i['label'].lower().split(',')[0]} {value_of(i, job.get(i['key'], i['default']), unit)}" for i in spec)


RESISTS = {"Screw stays straight": "the screw\u2019s resistance to bowing", "Screw doesn't buckle": "the screw\u2019s resistance to buckling", "Doesn't buckle": "the resistance to buckling", "Holds the load": "the strength under the load", "Inside corners hold the load": "the strength of the inside corners", "Back of the frame holds the load": "the strength of the frame\u2019s back", "Top arm holds the load": "the strength of the top arm", "Frame survives repeated use": "the frame\u2019s resistance to cracking",
           "Screw survives repeated use": "the screw\u2019s resistance to cracking", "Shaft is strong enough": "the strength of the shaft", "Screw is strong enough": "the strength of the screw", "Base plate stays flat": "the stiffness of the base plate", "End caps hold the pressure": "the strength of the end caps", "Bolts hold the caps": "the strength of the bolts"}          # what a check measures, where its name can't stand in a sentence about less and more


def _biggest_drop(checks, was, rows):
    """the check that lost the largest share of its margin, of those with less than ten times to spare now: "the screw's resistance to bowing fell most, from 2.6\u00d7 to 1.98\u00d7 what's needed." Under a twentieth is not told"""
    moved, got = {r["id"] for r in rows}, []
    for c in checks:
        r0, r1 = room(was[c["name"]]) if c["id"] in moved else None, room(c)
        if r0 and r1 and r1 < 10 and r1 < 0.95 * r0 and not c.get("back"):
            got.append((r1 / r0, c["name"], r0, r1))
    if not got:
        return ""
    _, name, r0, r1 = min(got)
    before = "over 10\u00d7" if r0 > 10 else times(r0)
    what = RESISTS.get(name.replace("\u2019", "'")) or f"the margin of \u201c{low(name)}\u201d"
    return f"{what} fell most, from {before} to {times(r1)} what\u2019s needed."


def result(r, unit=None):
    """a result with its unit, as the person reads it"""
    if r.get("unit") in ("g", "kg") and isinstance(r.get("value"), (int, float)):
        return units.weighed(r["value"] * (1000 if r["unit"] == "kg" else 1), unit)
    return units.say(with_unit(num(r["value"]), r.get("unit") or ""), unit)


def compare(new, old, unit=None):
    """what the last change did to the answers: every check and result whose number moved, and one sentence. Both views dressed."""
    was = {c["name"]: c for c in old.get("checks", [])}
    rows = []
    for c in new.get("checks", []):
        b = was.get(c["name"])
        if not b:
            continue
        crossed = None if b["status"] == c["status"] else "now passes" if c["status"] == "pass" else "now fails" if c["status"] == "fail" else "not settled now"
        v, w = c["value"], b["value"]
        moved = not c["yes_no"] and isinstance(v, (int, float)) and isinstance(w, (int, float)) and abs(v - w) > 0.005 * max(abs(v), abs(w))
        if crossed or moved:
            r0, r1 = room(b), room(c)
            rows.append({"id": c["id"], "name": c["name"], "was": b["value_text"], "now": c["value_text"], "was_short": b["short"], "short": c["short"], "better": None if r0 is None or r1 is None or r0 == r1 else r1 > r0, "crossed": crossed})
    before = {r["label"]: r for r in old.get("results", [])}
    results = [{"label": r["label"], "was": result(b, unit), "now": result(r, unit)} for r in new.get("results", []) for b in [before.get(r["label"])] if b and b["value"] != r["value"]]
    fails, fixed = [r for r in rows if r["crossed"] == "now fails"], [r for r in rows if r["crossed"] == "now passes"]
    bad = [c for c in new.get("checks", []) if c["status"] == "fail"]
    if not new.get("checks") or not old.get("checks"):
        say = ""
    elif fails:
        say = f"{joined([wrong.wrong(fails[0]['name']), *(low(wrong.wrong(r['name'])) for r in fails[1:])])}. {'This' if len(fails) == 1 else 'These checks'} passed before."
    elif bad:
        say = f"{len(bad)} {'check still fails' if len(bad) == 1 else 'checks still fail'}."
    else:
        say = "Every check passes now." if fixed else "Every check still passes."
    drop = None if fails else _biggest_drop(new["checks"], was, rows)
    if drop:
        say = f"{say[:-1]}; {drop}"
    if not fails and rows:
        tight = {c["id"]: room(c) for c in new["checks"]}
        r = min((r for r in rows if r not in fixed and tight[r["id"]] is not None), key=lambda r: tight[r["id"]], default=None)
        if r:
            say += f" Nearest its limit of those that moved: {low(r['name'])}, {r['was']} \u2192 {r['now']}."
    return {"checks": rows, "results": results, "sentence": say.strip()}


BENDS = ("Inside corners hold the load", "Back of the frame holds the load", "Top arm holds the load")          # a clamp's checks against the stress at which its metal stays bent, at the force that was asked for


def bent(v):
    """a clamp whose metal stays bent at the very first tightening: says so, and takes the figure off the check of its repeated use, which is worked out for metal that springs back. Returns the worst of those checks"""
    if v.get("verb") != "clamp":
        return None
    figure = lambda c: (c.get("recorded") or c).get("value")
    gone = [c for c in v.get("checks") or [] if c["name"] in BENDS and c.get("unit") == "x" and isinstance(figure(c), (int, float)) and figure(c) < 1]
    tired = next((c for c in v.get("checks") or [] if c["name"] == "Frame survives repeated use"), None)
    if not gone:
        return None
    if tired and tired["status"] == "fail":
        tired.setdefault("recorded", {k: tired[k] for k in ("value", "limit", "op", "unit")})
        tired.update(yes_no=True, short="Can\u2019t be said", value_text="Can\u2019t be said", limit_text="", reason="The frame bends for good the first time, so there is no second time to check.")
        tired.pop("scale_text", None)
    return min(gone, key=figure)


def headline(bad, n, left=0):
    """what the checks came to when some fail: "1 check fails, 16 pass\""""
    ok = n - bad - left
    return f"{bad} check{' fails' if bad == 1 else 's fail'}" + (f", {ok} pass{'es' if ok == 1 else ''}" if ok else "") + (f", {left} not worked out yet" if left else "")


MESHED = re.compile(r"(?:The )?stress peak still moves (\d+) ?% between the meshes.*?strength factor is ([\d.]+), and ([\d.]+) is needed", re.I | re.S)


def _meshed(m):
    return f"The strength figure is good to about {m[1]}%; still {times(float(m[2]) / float(m[3]))} what\u2019s needed after allowing for that"


def trust(c):
    """the row about the calculation itself, as what it means for the part: how good the figure is, and what is left once that is allowed for. The two runs stay in the working"""
    v, m = c.get("value"), MESHED.search(c.get("reason") or "")
    if c["name"].endswith("to go by") or not c.get("back") or not c.get("said") or not isinstance(v, (int, float)):
        return
    what = "Strength" if "stress" in c["name"] else "Bending"
    c["name"], c["question"] = f"{what} figure is good enough to go by", "Is the calculation fine enough for this answer?"
    c["said"] = {"actual": f"good to about {max(v, 1):.0f}%", "asked": f"still {times(float(m[2]) / float(m[3]))} what\u2019s needed after allowing for that" if m else f"{num(c['limit'])}% is asked for"}
    if m:
        c.pop("reason")
        extra = f" They differ by {m[1]}%, more than the {num(c['limit'])}% aimed for. If the figure kept rising that way with ever smaller blocks, the margin would still be {num(float(m[2]))}, where {num(float(m[3]))} is needed."
        if c.get("told") and extra not in c["told"]["method"]:
            c["told"]["method"] += extra


WEIGHED = {"clamp": ("Frame weighs", ("frame",)), "spur_gear": ("Both gears together weigh", ("pinion", "gear"))}          # where the weight said is not that of everything on the screen


def weighs(v, unit=None):
    """{say, text}: what the finished part weighs, and which part of it that is; None when it isn't known"""
    say, ids = WEIGHED.get(v.get("verb"), ("Weighs", ()))
    got = next((r for r in v.get("results") or [] if r.get("label") in ("Frame weight", "Weight") and isinstance(r.get("value"), (int, float))), None)
    g = got["value"] * (1000 if got["unit"] == "kg" else 1) if got else None
    if not got and ids:
        from ..cad.materials import MATERIALS
        kinds = {p["id"]: (p.get("volume_mm3"), MATERIALS.get((p.get("material") or {}).get("id"))) for p in v.get("parts") or [] if p["id"] in ids}
        if len(kinds) == len(ids) and all(a and b for a, b in kinds.values()):
            g = sum(a * 1e-6 * b["rho"] for a, b in kinds.values())
    return {"say": say, "text": units.weighed(g, unit)} if g else None


def about(seconds):
    """how long the next one will take, from how long the last ones took: "about 19 s"; "" when there are none"""
    s = [x for x in seconds if isinstance(x, (int, float)) and x > 0][:5]
    if not s:
        return ""
    t = statistics.median(s)
    return f"about {max(1, round(t))} s" if t < 90 else f"about {round(t / 60)} min"


# ---------------------------------------------------------------- files
def shopping(out):
    return handover.shopping(out)


def to_do(root, unit=None):
    """(what is still to be done by hand, what is still to be bought), as the generator wrote them"""
    out = os.path.join(root, "out")
    return [units.work(str(t), unit) for t in _read(os.path.join(out, "todo.json"), []) or [] if t], handover.to_buy(out, unit)


def files(v):
    return handover.files(v)


def asides(a):
    """what was asked for and not used, kept with the whole family of versions: "You asked for stainless. This spring can only be made in music wire.\""""
    from . import parse, runs
    if a.get("verb") == "make":
        from . import understand
        return understand.asides(a)
    if a.get("verb") not in FULL:
        return []
    for _ in range(200):
        up = runs.root_of(a.get("parent"))
        b = _obj(os.path.join(up, "app.json")) if up else {}
        if b.get("verb") != a["verb"]:
            break
        a = b
    return parse.unused(parse._clean(a["request"]), a["verb"]) if a.get("request") else []


CAVEAT = {  # the one thing about a kind of part that its checks leave out and that matters before anyone uses it: (a check that would cover it, the sentence), said beside the verdict
    "pressure_vessel": (r"$^", "This isn't a pressure vessel code calculation. Test it with water, never air, before anyone stands near it."),
    "spur_gear": (r"pit|wear", "Wear of the tooth faces isn't checked. Gears that run for hours can need to be larger than this."),
    "screw_jack": (r"bearing", "The motor's own bearings aren't checked for this load. Put a thrust bearing under the screw.")}


def caveat(v):
    """what the proof does not cover, when it is important: the generator's own words first"""
    rx, say = CAVEAT.get(v.get("verb"), ("", ""))
    if v.get("verb") == "screw_jack" and v.get("status") == "verified":
        return "The nut must be kept from turning. The plate and posts that carry it all aren\u2019t designed here." + ("" if any(re.search(rx, c["name"], re.I) for c in v.get("checks") or []) else " " + say)
    return v.get("caveat") or ("" if not say or v.get("status") != "verified" or any(re.search(rx, c["name"], re.I) for c in v.get("checks") or []) else say)


MORE_SAID = {"screw_jack": "The screw turns and the nut climbs it. Nothing in this design stops the nut from turning along with the screw, so what it lifts has to run in a guide. The plate, the posts and the coupling are drawn so that you can see how it goes together. Their sizes are a suggestion, and nobody has worked out whether they hold the load."}


def caveat_more(v):
    """the rest of what the caveat says, for behind a link"""
    return v.get("caveat_more") or (MORE_SAID.get(v.get("verb"), "") if v.get("status") == "verified" and v.get("caveat") else "")


PULL = re.compile(r"(pulled out with (?:up to )?about |taller it is (?:at most )?about |must hold about |pulls on it with about |the pull is nearer |Pull on the wall screws: up to )([\d.,]+) N\b")


def plugs(text, unit, inputs=()):
    """how hard a screw is pulled, in the unit plugs are chosen by as well: a packet says kilograms, or pounds where the request did"""
    typed = next((i.get("show_unit") or i.get("unit") for i in inputs if re.match(r"load\d*$", i.get("key") or "")), None)
    u = typed if typed in ("kg", "lb") else units.pick(unit, "N") if isinstance(unit, units.Units) else None
    u = u if u in ("kg", "lb") else "lb" if isinstance(unit, units.Units) and units.pick(unit, "mm") in ("in", "ft") else "kg"

    def one(m):
        n = float(m[2].replace(",", "")) / units.SCALE["N"][u]
        own, n = f"{m[2]}\u202fN", f"{float(f'{n:.2g}'):,.10g} {u}"          # the thin space keeps units.say from turning the newtons over as well
        return m[1] + (f"{n} ({own})" if u in (typed, units.pick(unit, "N") if isinstance(unit, units.Units) else None) else f"{own} ({n})")
    return PULL.sub(one, text) if isinstance(text, str) else text


def by(text):
    """8 x 7 and Tr10x2 with a real multiplication sign"""
    return re.sub(r"(?<=\d)( ?)x( ?)(?=\d)", "\\1\u00d7\\2", text) if isinstance(text, str) else text


def thread_sizes(v):
    """a screw is called by its thread, M6 or Tr10x2, not by a diameter: `text` on its size"""
    name = next((str(r["value"]).split(",")[0] for r in v.get("results") or [] if r.get("label") == "Screw"), "")
    for d in v.get("dims") or []:
        if d.get("label") == "Screw" and d.get("kind") == "diameter" and re.match(rf"(?:M|Tr){num(d['value'])}(?!\d)", name):
            d["text"] = by(name)


def once(note, compare):
    """a simulation's note without the sentence that only says the comparison beside it again"""
    if note:          # runs made before the notes said where a number comes from
        note = re.sub(r"((?:hand calculation|formula)) in the record", r"\1", note).replace(" MPa in the record", " MPa by the hand calculation")
    if not note or not compare or compare.get("simulated") is None:
        return note
    return re.sub(r"^[^.]*(?:\.\d[^.]*)*?(?:hand calculation|formula)(?: gives|:)(?:[^.]|\.\d)*\.(?:\s+|$)", "", note, count=1)


def as_asked(s, v):
    """a load of a requested part, said on its arrow in the unit it was asked in and in newtons or kilograms too: 20 kg (196 N). Changes `s`"""
    if v.get("verb") == "pressure_vessel":          # the force is the whole cap's, and the arrow stands at one bolt
        n = next((m[1] for r in v.get("results") or [] if r.get("label") == "Bolts per cap" and (m := re.match(r"(\d+) of ", str(r.get("value"))))), None)
        for q in s.get("loads") or []:
            if n and str(q.get("label")).startswith("Bolts pull, "):
                q["label"] = f"{n} bolts pull, {q['label'].removeprefix('Bolts pull, ')} in all"
    for i in v.get("inputs") or []:
        u = i.get("show_unit") or i.get("unit")
        if v.get("verb") == "make" and re.match(r"load\d*$", i.get("key") or "") and u in ("kg", "lb", "N") and isinstance(i.get("value"), (int, float)):
            n = i["value"] * {"kg": units.G0, "N": 1.0}.get(i["unit"], 0.0)
            for q in s.get("loads") or []:
                if q.get("kind") is None and n and abs(math.hypot(*q["vec"]) - n) < 0.005 * n:
                    newtons = f"{n:,.0f}\u202fN"          # the thin space keeps units.say from turning the newtons over as well
                    q["label"] = f"{num(n, 4)} N ({num(n / units.G0, 2 if n < 981 else 3)}\u202fkg)" if u == "N" else f"{num(n / (units.G0 if u == 'kg' else units.LBF), 3)} {u} ({newtons})"


def stress(s, unit):
    """a simulation's own words in the person's units, with curly apostrophes. Changes `s`, which was just read from disk"""
    def say(x):
        return re.sub(r"(?<=\w)'(?=\w|\s|$)", "\u2019", units.say(x, unit)) if isinstance(x, str) else x
    for q, keys in [(s, ("title", "note")), (s.get("governs"), ("reason",)), *((c, ("label",)) for c in s.get("cases") or [])]:
        for k in keys:
            if isinstance(q, dict) and q.get(k):
                q[k] = say(q[k])
    said = re.search(r"^[\d.,]+ (?:lb|kg|kN)(?= \(|$)", (s.get("loads") or [{}])[0].get("label") or "")          # the load as it was typed: the case's own label was rounded before it was converted
    for c in s.get("cases") or []:
        if said and c.get("id") == "asked" and isinstance(unit, units.Units):
            c["label"] = f"Your {said[0]}"
    for q in (s.get("disp"), s.get("shift")):
        if isinstance(q, dict) and q.get("unit") == "mm" and isinstance(unit, units.Units):
            q["value"], q["unit"] = units.shown(q.get("value"), "mm", unit.common("mm"))


# ---------------------------------------------------------------- what can be made
def can(first=None):
    """everything that can be made, each with a request that works; `first` = the verb nearest to what was asked"""
    return sorted(({"verb": v, "title": c["title"], "example": c["example"]} for v, c in catalog.CATALOG.items()), key=lambda c: c["verb"] != first)


# ---------------------------------------------------------------- all of it, on one view
def _say_checks(v, job, unit):
    for c in v.get("checks") or []:
        _check(c, job, unit.about(c.get("inputs") or [], v.get("inputs") or []) if isinstance(unit, units.Units) else unit, v.get("verb"), {i["key"] for i in v.get("inputs") or [] if i.get("source") in ("stated", "set")} if v.get("inputs") else None)
    now = {x["key"]: x for x in catalog.inputs(v.get("verb"), job)} if v.get("verb") != "make" else {}          # a made part's inputs were written with its own words
    for i in v.get("inputs") or []:          # plain labels, units and hints reach runs saved before they changed
        i.update({k: x for k, x in now.get(i["key"], {}).items() if k in ("label", "hint", "zero", "min", "max", "step", "choices")})
    have = {i["key"] for i in v.get("inputs") or []}
    if have and now:          # and so does an input that was added since: at what the generator used
        v["inputs"] = [next((i for i in v["inputs"] if i["key"] == k), None) or {**x, "value": job.get(k, x["default"]), "source": "default", "why": ""} for k, x in now.items()] + [i for i in v["inputs"] if i["key"] not in now]
    units.put([*(v.get("inputs") or []), *(v.get("dims") or [])], unit)


def _cause(v, job, fixes, unit=None):
    """the held size behind a failure, when there is one: the one whose release really cured it, else the one that matters most to the failed check"""
    held = {h["key"]: h for h in held_sizes(job)}
    freed = [k for f in fixes for k, x in f["set"].items() if k in held]
    first = next((c for c in v["checks"] if c["status"] == "fail"), None)
    k = next(iter(freed), None) or next((k for k in (first or {}).get("inputs", []) if k in held), None)
    both = [k, *(q for q in held if q != k and (q in freed if freed else q in (first or {}).get("inputs", [])))] if k else []
    return {**held[k], "held": True, "keys": both, "text": f"You locked {joined(['the ' + held[q]['label'].lower() + ' at ' + size(held[q]['value'], unit) for q in both])}."} if k and first else None


def dress(v, root):
    """a view as the window should say it. Changes and returns `v`; safe to call twice."""
    from . import charts, runs
    a = _obj(os.path.join(root, "app.json"))
    verb, job = v.get("verb"), a.get("job") or {}
    unit = units.of_run({**a, "verb": verb, "request": v.get("request") or a.get("request")})
    worded(v)
    _say_checks(v, job, unit)
    for r in v.get("results") or []:          # a saved run's weight, rounded as in its files
        if r.get("label") in ("Weight", "Frame weight") and r.get("unit") == "g" and isinstance(r.get("value"), float) and r["value"] >= 9.95:
            r["value"] = round(r["value"])
    arm = next((p["bbox"] for p in v.get("parts") or [] if p.get("id") == "handle_balls" and p.get("bbox")), None) if verb == "clamp" else None
    for i in v.get("inputs") or []:          # how hard a hand pushes follows from the handle this clamp has: from the screw to the middle of a ball
        if arm and i["key"] == "hand_torque_nm":
            i["arm_mm"] = round((arm[1][0] - arm[0][0]) / 2 - (arm[1][2] - arm[0][2]) / 2, 1)
    v["held"] = held_sizes(job)
    for h in v["held"]:
        h["show_unit"] = units.pick(unit, "mm") or "mm"
    v["asides"] = asides(a)
    at = v.get("places") or {}
    for c in v.get("checks") or []:
        here = at.get(c["id"]) or at.get(c["name"]) or at.get(OLD.get(c["name"]))
        if "place" not in c and here:
            c["place"] = here
    yielded = bent(v)
    v["closest"] = closest(v.get("checks") or [], verb, job)
    if v.get("roomier") and any(c["id"] == (v["closest"] or {}).get("id") and (room(c) or MORE) < MORE for c in v.get("checks") or []):          # a made part's run has already looked for the design with room to spare
        v["closest"]["more"] = v["roomier"]
    v["caveat"] = plugs(caveat(v), unit, v.get("inputs") or [])
    v["caveat_more"] = plugs(caveat_more(v), unit, v.get("inputs") or [])
    if (v.get("taller") or {}).get("text"):
        v["taller"]["text"] = plugs(v["taller"]["text"], unit, v.get("inputs") or [])
    v["weighs"] = weighs(v, unit)
    if v["weighs"] and isinstance(v.get("sag_mm"), (int, float)) and v["sag_mm"] > 0:
        x, u = shown(v["sag_mm"], "mm", unit)
        v["weighs"]["sag"] = f"It gives by about {with_unit(num(x, 2 if x >= 1 else 1), u)} under the load." if x >= (0.001 if u == "in" else 0.02) else "It hardly moves under the load."
    if verb == "spur_gear":          # the sentence says which gear the torque is on; dashed when nobody did
        for i in v.get("inputs") or []:
            if i["key"] == "torque_nm":
                i["placed"] = bool(re.search(r"\b(?:small(?:er)?|large[r]?|big(?:ger)?|driv(?:ing|en)|input|output) (?:gear|shaft|wheel)|\bpinion\b", str(v.get("request") or a.get("request") or ""), re.I))
    bad, n = sum(c["status"] == "fail" for c in v.get("checks") or []), len(counted(v.get("checks") or []))
    if v.get("status") == "verified" and n and not bad and all(c["status"] == "pass" for c in v["checks"]):
        v["headline"] = ("The one check passes" if n == 1 else f"All {n} checks pass") + (f", {v['unchecked']} not checked" if v.get("unchecked") else "")
    if bad and v["status"] == "failed":          # runs saved before the wording changed say it the new way too
        v["headline"] = headline(bad, n, sum(c["status"] == "open" for c in v["checks"]))
    for q in v.get("notes") or []:
        q["items"] = [units.work(x, unit, up=True) if q.get("id") == "stock" else units.say(plugs(MESHED.sub(_meshed, x), unit, v.get("inputs") or []), unit) for x in q["items"]]
    thread_sizes(v)
    if v.get("checks"):
        r = v.get("record") or {}
        kept = r.setdefault("sealed", {k: r.get(k) or [] for k in ("limits", "skipped")}) if r else {}
        v["uncovered"] = working.uncovered(verb, kept.get("skipped", []), verb == "make" and handover.wooden(v))
        if r:
            r.update(limits=v["uncovered"], skipped=[])
    if v["status"] not in ("failed", "refused", "error"):
        v["todo"], v["shopping"] = to_do(root, unit)
    if any(s.get("kind") == "chart" and s.get("drawn") != charts.DRAWN for s in v.get("sims") or []):          # saved before charts were drawn against what's needed
        new = charts.build(verb, job, os.path.join(root, "nearest" if v.get("nearest") else "out"))
        if new:          # what is drawn now, in the charts' old place: a run may have other charts than it was saved with
            at = next(i for i, s in enumerate(v["sims"]) if s.get("kind") == "chart")
            v["sims"] = [*v["sims"][:at], *new, *(s for s in v["sims"][at:] if s.get("kind") != "chart")]
    ways = (v.get("failure") or {}).get("fixes") or []
    for r in v.get("results") or []:
        u = units.pick(unit, r.get("unit")) if isinstance(unit, units.Units) and isinstance(r.get("value"), (int, float)) else None
        if u:
            r["show_unit"] = u
    for s in v.get("sims") or []:
        harder = next((f["set"]["hand_torque_nm"] for f in ways if f.get("set", {}).get("hand_torque_nm")), None)
        if s.get("id") == "hand-force" and v["status"] == "refused" and harder:          # the chart marks the very fix that is offered beside it
            s.update(charts._hand_force(job, fix=harder))
        if s.get("kind") == "chart":
            charts.lay(units.chart(s, unit))
        elif s.get("note"):
            s["note"] = once(s["note"], s.get("compare"))
    if v.get("files"):
        v["files"] = files(v)
        if a.get("units_was"):          # read in other units than it was drawn in
            for q in v["files"]:
                if "drawing" in q["label"]:
                    q["about"] += f" Its sizes are in {'millimetres' if units.system_of(unit) == 'in' else 'inches'}, as it was asked for."
        v["files_say"] = "Get the files" if any(q["group"] in ("cut", "send", "print") for q in v["files"]) and v["status"] != "failed" else "Get the report"
    f = v.get("failure")
    if f and verb == "make" and "mesh convergence" in str(f.get("reason")):          # a run saved before this was said plainly
        from .make_view import _plainly
        f["reason"] = _plainly(f["reason"])
    if f and v["status"] == "failed":
        f["nothing_to_cut"] = v.get("nearest") or ("It fails, so there is nothing to cut." if verb in catalog.CATALOG else "")
        bad = [c for c in rank(v["checks"]) if c["status"] == "fail"]
        f["cause"] = _cause(v, job, f.get("fixes") or [], unit) or f.get("weak")
        if yielded and bad:
            f["bends"] = f"It bends for good the first time it is tightened: {yielded['short']}."
        if bad:
            f["reason"] = f["bends"] if yielded else f"{bad[0]['wrong']}: only {bad[0]['scale_text']}." if bad[0].get("scale_text") else f"{bad[0]['wrong']}. {bad[0]['answer']}" if bad[0].get("answer") else f"{bad[0]['wrong']}: it gets to {bad[0]['value_text']} and needs {bad[0]['limit_text']}." if not bad[0]["yes_no"] else f"{bad[0]['question']} No."
    elif f and v["status"] == "refused":
        err = _read(os.path.join(root, "out", "run.json"), {}).get("error", "") or f["reason"]
        said = refusal(verb, job, err, v.get("inputs") or [], unit)
        if said:
            f.setdefault("detail", f["reason"])          # the engine's own words, for whoever wants them
            f.update(said)
            have = {s["id"] for s in v.get("sims") or []}
            f["chart"] = f["chart"] if f["chart"] in have else None
    if isinstance(unit, units.Units):
        for o, k in [(v, "nearest"), (v, "caveat"), (v, "caveat_more"), (v.get("taller") or {}, "text"), (v.get("roomier") or {}, "text"), (v.get("lighter") or {}, "text"), (v, "context_note"), *((i, k) for i in v.get("inputs") or [] for k in ("why", "hint")), *((c, k) for c in v.get("checks") or [] for k in ("method", "assumes") if "=" not in str(c.get(k))), *((c, "reason") for c in v.get("checks") or [])]:
            if o.get(k):
                o[k] = units.say(o[k], unit)
        for d in v.get("dims") or []:
            if d.get("text"):
                n, by, size = d["text"].rpartition(" \u00d7 ") if d.get("kind") == "diameter" else ("", "", d["text"])          # "4 \u00d7 6.35 mm" is four holes, not a size by a size
                d["text"] = n + by + units.say(size, unit)
        for q in v.get("sims") or []:
            for l in q.get("loads") or []:
                l["label"] = units.say(l.get("label"), unit)
    for q in v.get("sims") or []:
        as_asked(q, v)
        stress(q, unit)
    rank(v.get("checks") or [])
    i = runs.info(v["id"]) if v.get("id") else None
    if i:
        v.update({k: i[k] for k in ("root", "label", "changes", "version", "from_version", "system") if k in i})
    p = runs.root_of(v.get("parent"))
    old = _obj(os.path.join(p, "view", "view.json")) if p else {}
    if old.get("verb") == verb and old.get("checks") and v.get("checks"):
        _say_checks(old, _obj(os.path.join(p, "app.json")).get("job") or {}, unit)
        v["changed"] = {"from": v["parent"], "title": f"Compared with version {i['from_version']}" if i and i.get("from_version") else "Compared with the one before", **compare(v, old, unit)}
        was = {c["name"]: c for c in old["checks"]}
        for c in v["checks"]:          # what it was, said in the units this version is said in
            b = was.get(c["name"])
            if b:
                c["was"] = {k: b.get(k) for k in ("short", "actual_text", "value_text", "kind", "yes_no", "status")}
    return v
