"""What the window says about a finished run, in a maker's words: how far each check is from its limit, why something was refused and which two
numbers clash, what a version changed, what each file is for.

`dress(view, root)` adds all of it when a view is read (server.py, agent.py), from the view and the run's own files, so runs made before a wording
changed read the same as new ones. Nothing here judges or changes a verdict. Where a number is shown another way than the record keeps it, the
record's own number stays beside it as `recorded`."""
import math
import os
import re
import statistics

from . import catalog, working
from .runs import _obj, _read

NEW = {  # the record's table of checks (checks.ROWS, which the drawing code also goes by) -> what the window says
    "Frame spine holds the load": "Back of the frame holds the load", "Frame spine holds a hard twist": "Back of the frame survives over-tightening", "Inside corners hold a hard twist": "Inside corners survive over-tightening", "Top arm holds a hard twist": "Top arm survives over-tightening", "Screw survives a hard twist": "Screw survives over-tightening",
    "Gears are not too wide": "Gear width suits the tooth size"}
OLD = {v: k for k, v in NEW.items()}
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
    if a >= 10000:
        return f"{v:,.0f}" if digits <= 5 else f"{float(f'{v:.{digits}g}'):,}"
    if a >= 10 ** (digits - 1):
        return f"{v:.0f}"
    return f"{float(f'{v:.{digits}g}'):g}" if a >= 1e-4 else ("0" if a == 0 else f"{v:.{digits}g}")


def exact(v):
    """a number someone typed or chose, not rounded"""
    return f"{v:,.10g}" if isinstance(v, (int, float)) and abs(v) >= 10000 else f"{v:.10g}" if isinstance(v, (int, float)) else str(v)


def with_unit(text, unit):
    return text + ("" if not unit else "\u00d7" if unit == "x" else " to 1" if unit == ": 1" else unit if unit[0] in "%\u00b0" else f" {unit}")


def pair(a, b):
    """two numbers to be read side by side, with enough figures that they look different when they are (1.004 and 1, not 1 and 1)"""
    for d in range(3, 8):
        x, y = num(a, d), num(b, d)
        if x != y or a == b:
            return x, y
    return num(a, 8), num(b, 8)


def shown(v, unit, as_unit=None):
    """(value, unit) in the unit the person uses"""
    return (v / MM_IN[as_unit], as_unit) if unit == "mm" and as_unit in MM_IN and isinstance(v, (int, float)) else (v, unit)


def length_unit(verb, request):
    """the unit a garment's sizes are said in: the one that was typed, else centimetres. None for everything else (millimetres)"""
    if catalog.CATALOG.get(verb, {}).get("module") != "garment":
        return None
    t = str(request or "").lower()
    found = [(m.start(), u) for u, rx in (("cm", r"\d\s*(?:cm|centimet)"), ("in", r"\d\s*(?:in\b|inch|\")"), ("mm", r"\d\s*(?:mm|millimet)")) for m in [re.search(rx, t)] if m]
    return min(found)[1] if found else "cm"


# ---------------------------------------------------------------- checks
PLAIN = {  # garments name their checks in block.py; id -> what the window calls them
    "no_penetration": ("Cloth stays outside the body", "Does the cloth stay clear of the body everywhere?"), "at_rest": ("Cloth has come to rest", "Has the cloth stopped moving?"),
    "stretch": ("Cloth isn't stretched too far", "Is the cloth stretched no more than it can take?"), "seams_closed": ("Seams are closed", "Do the sewn edges meet?"), "length": ("Length is what you asked for", "Is the finished length close enough?"),
    "chest_ease": ("Room round the chest is as asked", "Is the room round the chest close enough to what was asked?"), "waist_ease": ("Room round the waist is as asked", "Is the room round the waist close enough to what was asked?"), "hip_ease": ("There is room round the hips", "Can the hips move inside it?")}
MATCH = {  # about being as asked or as drawn, where "how many times over" says nothing: the words round the number that was reached, and round what is allowed
    "Seams are closed": ("{} apart", "within {}"), "Sewn edges match": ("{} apart", "within {}"), "Cloth stays outside the body": ("{} of it inside", "at most {}"), "Length is what you asked for": ("{}", "within {}"), "Room round the chest is as asked": ("{}", "within {}"), "Room round the waist is as asked": ("{}", "within {}"),
    "Teeth are the right thickness": ("{}", "within {}"), "Teeth mesh without clashing": ("{} overlapping", "at most {}"), "Ratio is what you asked for": ("{}", "within {}"), "Pushes hard enough with the softest wire": ("{}", "within {}"), "Not too strong with the stiffest wire": ("{}", "within {}")}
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
    if r >= 10:
        return f"{r:.0f}\u00d7"
    if 0.995 <= r < 1:
        return f"{math.floor(r * 1000 + 1e-9) / 1000:g}\u00d7" if r < 0.9999 else "just under 1\u00d7"
    return f"{round(r, 2):g}\u00d7" if r < 2 else f"{num(r, 2)}\u00d7"


def short(c):
    """how far a check is from its limit, one unit for every check: "1.05\u00d7 what's needed". A tolerance check says what it came to instead."""
    if c["status"] == "open":
        return "not settled"
    if c.get("actual_text"):
        return c["actual_text"]
    r = room(c)
    if r is None:
        return "No" if c["status"] == "fail" else "Yes"
    return "over 10\u00d7 what's needed" if r > 10 else f"{times(r)} what's needed"


def match(c, job, unit, verb):
    """`actual_text` and `asked_text` of a check that is about being as asked or as drawn: "62.5 cm", "asked 62, within 1 cm\""""
    now, most = MATCH[c["name"]]
    if c["name"] in NEAR and 0 <= c["value"] <= NEAR_SHARE * c["limit"]:          # five thousandths of a millimetre is closed to anyone who sews
        c["actual_text"], c["asked_text"] = NEAR[c["name"]], most.format(c["limit_text"].removeprefix("at most "))
        return
    fig, far = c["value_text"], c["limit_text"].removeprefix("at most ")
    key, raw = ASKED.get(c["name"]), (c.get("sealed") or c).get("method") or ""
    if key and isinstance(job.get(key, 0), (int, float)):
        want = job.get(key) or next((i["default"] for i in catalog.CATALOG[verb]["inputs"] if i["key"] == key), None)
        m = re.search(r"(-?\d+(?:\.\d+)?) mm of room|: (-?\d+(?:\.\d+)?) mm\s*$", raw)
        if want and m:
            (x, u), (y, _) = (shown(float(v), "mm", unit) for v in (m[1] or m[2], want))
            far = with_unit(num(shown(c["limit"], "mm", unit)[0]), u)
            c["actual_text"], c["asked_text"] = with_unit(num(round(x, 1)), u), f"asked {num(round(y, 1), 4)}, within {far}"
            return
    m = re.search(r"= (\d+(?:\.\d+)?) against (\d+(?:\.\d+)?)", raw) if c["name"].startswith("Ratio") else None
    if m:
        c["actual_text"], c["asked_text"] = f"{num(float(m[1]), 4)} to 1", f"asked {num(float(m[2]), 4)}, within {far}"
        return
    c["actual_text"], c["asked_text"] = now.format(fig), most.format(far)


def held_sizes(job):
    """the sizes a job holds: [{key, label, value, unit}]"""
    return [{"key": k, "label": HELD[k], "value": v[0], "unit": "mm"} for k, v in (job or {}).items() if k in HELD and isinstance(v, (list, tuple)) and len(v) == 2 and v[0] == v[1]]


def fixed(job):
    """the same as words, for a list: "frame width fixed at 14 mm\""""
    return joined([f"{h['label'].lower()} fixed at {exact(h['value'])} mm" for h in held_sizes(job)])


FRAME = ("Back of the frame holds the load", "Top arm holds the load", "Back of the frame survives over-tightening", "Top arm survives over-tightening", "Frame threads don't strip", "Enough metal beside the screw hole", "Frame wide enough to cut", "Screw reaches the full opening")
THICK = ("Enough metal beside the screw hole",)                 # only the plate's thickness moves it
WIDE = ("Frame threads don't strip", "Screw reaches the full opening")          # only the frame's width does


def _check(c, job, unit, verb=None):
    c["name"] = NEW.get(c["name"], c["name"])
    if c["name"] == "Gear width suits the tooth size":
        c["question"] = "Is the gear no wider than teeth this size can share the load across?"
    if c["id"] in PLAIN:
        c["name"], c["question"] = PLAIN[c["id"]]
    if c["id"] == "at_rest":
        c.setdefault("recorded", {k: c[k] for k in ("value", "limit", "op", "unit")})
        c["yes_no"] = True          # the drape runs on until the cloth moves less than this, so how near it came says nothing
    restate(c)
    c["kind"] = "match" if c["name"] in MATCH and not c["yes_no"] and c["value"] is not None else "margin"
    c.pop("actual_text", None)
    c["short"] = short(c)
    if c["yes_no"] or c["value"] is None:
        c["value_text"], c["limit_text"] = c["short"], ""
    else:
        fine = max(abs(c["value"]), abs(c["limit"])) < 30          # a tolerance of a few millimetres reads as millimetres, whatever the garment is measured in
        (v, u), (lim, _) = (shown(c[k], c["unit"], None if fine else unit) for k in ("value", "limit"))
        a, b = pair(v, lim)
        if u[:1] == "%" and v < 10 and num(v, 2) != b:
            a = num(v, 2)
        if u == "x" and v < 1 and num(v, 2) != b:
            a = num(v, 2)
        most = c["op"][0] == "<"
        c["value_text"], c["limit_text"] = with_unit(a, u), f"{'at most' if most else 'at least'} {with_unit(b, u.split(' ')[0] if u.startswith('%') else u)}"
        if c["kind"] == "match":
            match(c, job, unit, verb)
            c["short"] = short(c)
    r = room(c)
    c["tight"] = c["kind"] == "margin" and c["status"] == "pass" and r is not None and r < TIGHT
    if c.get("method") or c.get("sealed"):
        raw = c.setdefault("sealed", {k: c.get(k, "") for k in ("method", "source", "assumes")})          # the record's own words, for whoever audits it
        c.update(working.say(OLD.get(c["name"], c["name"]), raw["method"], raw["source"], raw["assumes"]))
        c["source"] = "; ".join(q["title"] for q in c["sources"]) or "A rule chosen here, not from a standard"
    held = [h["key"] for h in held_sizes(job)]
    if verb == "clamp" and c["name"] in FRAME:          # a held size is what the search can no longer change, so it comes before everything that was asked for
        mine = [k for k in HELD if not (k == "a_mm" and c["name"] in THICK) and not (k == "t_mm" and c["name"] in WIDE)]
        asked = [k for k in c["inputs"] if k not in HELD] + (["n_frame"] if "n_frame" not in c["inputs"] else [])
        c["inputs"] = [*(k for k in mine if k in held), *asked, *(k for k in mine if k not in held)]          # a size the search chose can be held too, so it is offered last


def more(verb, job, c):
    """one click that gives the closest check more room: a larger safety margin, when it is one that this check follows; else a stouter part or a tenth less asked of it; else None"""
    i = next((i for i in catalog.CATALOG.get(verb, {}).get("inputs", []) if i["unit"] == "x" and i["key"] in c["inputs"]), None)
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
    spec, ways = {i["key"]: i for i in catalog.CATALOG.get(verb, {}).get("inputs", [])}, HELPS.get(verb, {})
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


def closest(checks, verb=None, job=None):
    """the passing check with the least room, as a sentence: {id, text, tight, more}; None when nothing measured is near anything"""
    near = [(room(c), c) for c in checks if c["status"] == "pass" and c.get("kind", "margin") == "margin" and room(c) not in (None, math.inf)]
    if not near:
        return None
    r, c = min(near, key=lambda q: q[0])
    if r >= 2:
        return {"id": c["id"], "text": "Nothing is near its limit: every measured check has at least twice what's needed.", "tight": False, "more": None}
    return {"id": c["id"], "text": f"{c['name']}, but with almost nothing to spare: {c['short']}." if r < TIGHT else f"Closest to its limit: {low(c['name'])}, {c['short']}.", "tight": r < TIGHT, "more": more(verb, job or {}, c) if r < MORE else None}


def low(s):
    return s[:1].lower() + s[1:] if re.match(r"[A-Z][a-z']", s) else s


def joined(words):
    return " and ".join([", ".join(words[:-1]), words[-1]]) if len(words) > 1 else "".join(words)


# ---------------------------------------------------------------- refusals
def _hand(job):
    """(force, screw): the most this hand torque gives from any screw it would not overload and that would last at the force asked for, as the hand-force chart
    marks it; and the same without asking that it lasts"""
    from ..cad import clamp as C
    from ..cad.lifecycle import safety_factor
    from ..cad.materials import MATERIALS
    T, F = float(job["hand_torque_nm"]) * 1000, float(job["force_n"])
    got = [(T / (C.K_TORQUE * d), name, safety_factor("goodman", F / 2 / At, F / 2 / At, 129.0, MATERIALS["8.8_steel"]["sut"]) >= 1.5) for name, d, _, At in C.ISO_COARSE if T / (C.K_TORQUE * d) <= C.SP_88 * At / 1.5]
    return max((g[:2] for g in got if g[2]), default=(0.0, None)), max((g[:2] for g in got), default=(0.0, None))


def _clamp(job, m, say):
    F, (lasts, best) = float(job["force_n"]), _hand(job)
    if not best[1]:
        return f"{say('hand_torque_nm')} of hand torque would overload every screw from M6 to M12.", ["hand_torque_nm", "force_n"], "hand-force"
    if not lasts[1] or best[0] >= F:
        return f"The screws that turn {say('hand_torque_nm')} into {say('force_n')} would crack from being tightened again and again.", ["force_n", "hand_torque_nm"], "hand-force"
    return f"{say('hand_torque_nm')} of hand torque can't make {say('force_n')} of squeeze. With an {lasts[1]}, the smallest screw that would last at that force, it gives {num(lasts[0])} N.", ["force_n", "hand_torque_nm"], "hand-force"


def _frame(job, m, say):
    held = [f"{h['label'].lower()} fixed at {exact(h['value'])} mm" for h in held_sizes(job)]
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
    "shaft_bearing": [(r"no listed bearing", lambda j, m, say: (f"None of the bearings here, 10 to 20 mm bore, lasts {say('required_life_h')} under {say('radial_load_n')} at {say('rpm')}.", ["required_life_h", "radial_load_n", "rpm"], None)),
                      (r"but no shaft the size", lambda j, m, say: (f"The bearings would last, but a shaft thin enough to fit them bends too much under {say('radial_load_n')} across {say('span_mm')}.", ["radial_load_n", "span_mm"], None))],
    "screw_jack": [(r"no listed screw", lambda j, m, say: (f"No screw in the list, 10 to 24 mm across, pushes {say('load_n')} over {say('stroke_mm')} without bowing, and stays put when the power is off.", ["load_n", "stroke_mm"], None)),
                   (r"no listed motor", _jack)],
    "spur_gear": [(r"no module up to", _gear)],
    "pressure_vessel": [(r"no wall within", lambda j, m, say: (f"No sensible wall holds {say('pressure_mpa')} in a {say('inner_diameter_mm')} bore in this material.", ["pressure_mpa", "inner_diameter_mm", "material"], None)),
                        (r"no bolt count", lambda j, m, say: (f"Even 32 bolts can't hold the caps on at {say('pressure_mpa')} across a {say('inner_diameter_mm')} bore.", ["pressure_mpa", "inner_diameter_mm"], None))],
    "shaft_key": [(r"no key of (\S+) x (\S+) mm", lambda j, m, say: (f"The key that fits a {say('shaft_diameter_mm')} shaft is {m[1]} by {m[2]} mm, and even as long as the {say('hub_length_mm')} hub it can't carry {say('torque_nm')}.", ["torque_nm", "hub_length_mm", "shaft_diameter_mm"], None)),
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
    x, u = shown(v, i.get("unit", ""), unit)
    return with_unit(exact(round(x, 4)) if isinstance(x, float) else exact(x), u)


def refusal(verb, job, error, inputs, unit=None):
    """{reason, clash: [{key, label, value_text, assumed}], chart} of the engine's own message, or {} when this file has no better words for it.
    The two or three inputs that cannot be had together come first to last by how much they matter; `assumed` marks one that was never asked for."""
    spec = {i["key"]: i for i in catalog.CATALOG.get(verb, {}).get("inputs", [])}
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
        return {**({"reason": reason} if reason else {}), "clash": clash, "chart": chart}
    return {}


# ---------------------------------------------------------------- versions
def changes(verb, old, new, unit=None):
    """what differs between two jobs: [{key, label, from, to, text}], values in words, held sizes included"""
    spec = {i["key"]: i for i in catalog.CATALOG.get(verb, {}).get("inputs", [])}
    out = []
    for k, i in spec.items():
        a, b = old.get(k, i["default"]), new.get(k, i["default"])
        if a != b and a is not None and b is not None:
            x, y = value_of(i, a, unit), value_of(i, b, unit)
            if i["type"] == "number":          # "80 to 100 mm": the unit once
                u = with_unit("", shown(1, i["unit"], unit)[1])
                x = x[:-len(u)] if u and x.endswith(u) and y.endswith(u) else x
            out.append({"key": k, "label": i["label"], "from": value_of(i, a, unit), "to": value_of(i, b, unit), "text": f"{i['label']} {x} \u2192 {y}"})
    was, now = ({h["key"]: h["value"] for h in held_sizes(j)} for j in (old, new))
    for k, label in HELD.items():
        a, b = was.get(k), now.get(k)
        if a != b:
            text = f"{label} fixed at {exact(b)} mm" if a is None else f"{label} no longer fixed" if b is None else f"{label} {exact(a)} \u2192 {exact(b)} mm"
            out.append({"key": k, "label": label, "from": "" if a is None else f"{exact(a)} mm", "to": "" if b is None else f"{exact(b)} mm", "text": text})
    return out


def label(diff):
    """a version's name from what changed in it"""
    if not diff:
        return "Same sizes, made again"
    t = [diff[0]["text"], *(low(d["text"]) for d in diff[1:])]
    return joined(t) if len(t) < 3 else f"{t[0]}, {t[1]} and {len(t) - 2} more"


def summary(verb, job, unit=None):
    """a part in one line, by the first three things asked for: "opening 80 mm, throat 60 mm, clamp force 2000 N\""""
    spec = [i for i in catalog.CATALOG.get(verb, {}).get("inputs", []) if i["required"]][:3]
    return ", ".join(f"{i['label'].lower().split(',')[0]} {value_of(i, job.get(i['key'], i['default']), unit)}" for i in spec)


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
    results = [{"label": r["label"], "was": with_unit(num(b["value"]), b.get("unit") or ""), "now": with_unit(num(r["value"]), r.get("unit") or "")} for r in new.get("results", []) for b in [before.get(r["label"])] if b and b["value"] != r["value"]]
    fails, fixed = [r for r in rows if r["crossed"] == "now fails"], [r for r in rows if r["crossed"] == "now passes"]
    bad = [c for c in new.get("checks", []) if c["status"] == "fail"]
    if not new.get("checks") or not old.get("checks"):
        say = ""
    elif fails:
        say = f"{joined([fails[0]['name'], *(low(r['name']) for r in fails[1:])])}: {'this check' if len(fails) == 1 else 'these checks'} passed before and {'fails' if len(fails) == 1 else 'fail'} now."
    elif bad:
        say = f"{len(bad)} {'check still fails' if len(bad) == 1 else 'checks still fail'}."
    else:
        say = "Every check passes now." if fixed else "Every check still passes."
    if not fails and rows:
        tight = {c["id"]: room(c) for c in new["checks"]}
        r = min((r for r in rows if r not in fixed and tight[r["id"]] is not None), key=lambda r: tight[r["id"]], default=None)
        if r:
            say += f" Nearest its limit of those that moved: {low(r['name'])}, {r['was']} \u2192 {r['now']}."
    return {"checks": rows, "results": results, "sentence": say.strip()}


def about(seconds):
    """how long the next one will take, from how long the last ones took: "about 19 s"; "" when there are none"""
    s = [x for x in seconds if isinstance(x, (int, float)) and x > 0][:5]
    if not s:
        return ""
    t = statistics.median(s)
    return f"about {max(1, round(t))} s" if t < 90 else f"about {round(t / 60)} min"


# ---------------------------------------------------------------- files
NAMES = {"xcar": "X carriage", "ycar": "Y carriage", "base": "Base plate", "nut": "Nut", "screw": "Screw", "frame": "Frame", "housing": "Bearing housing", "cap": "End cap", "tube": "Tube", "key": "Key", "pinion": "Pinion", "gear": "Gear", "shaft": "Shaft", "spring": "Spring"}
GROUPS = ("cut", "send", "print", "buy", "proof", "more")          # where a file stands in the window, in this order: what cuts it, what a shop asks for, what is printed at home, what is bought, the checks, and the same things in other formats
SOLID = "The 3D solid. What a machine shop or another CAD program asks for."
CUT = "The outline at full size, for a laser, waterjet or router."
PROOF = "Every check with its numbers, method and source, to print or read."
EVERY = {"pattern.dxf": ("Pattern pieces", "cut", "DXF cutting file", "Every piece at full size, for a laser or knife cutter."), "pattern.pdf": ("Pattern", "print", "PDF pattern to print at home", "Full size on A4. Print at 100%, tape the sheets together and cut round the line."),
         "pattern.svg": ("Pattern pieces", "more", "SVG pattern", "Every piece at full size, with seams and grain."), "garment.glb": ("Whole garment", "more", "GLB 3D model", "The draped shape, for a viewer or a render.")}


def _sheets(root, path):
    """how many pages a PDF has, from the PDF itself; 0 when it can't be told"""
    try:
        with open(os.path.join(root, *path.split("/")), "rb") as f:
            return len(re.findall(rb"/Type\s*/Page\b", f.read()))
    except (OSError, TypeError):
        return 0


def _nice(s):
    s = re.sub(r"[_-]+", " ", s).strip()
    return s[:1].upper() + s[1:]


def _to_buy(out):
    """the rows of buy.json. A generator marks a figure of its own with "(ours)", which is for whoever reads the source, not for whoever goes shopping"""
    rows = [r for r in _read(os.path.join(out, "buy.json"), []) or [] if isinstance(r, dict) and r.get("name")]
    return [{k: v.replace(" (ours)", "") if isinstance(v, str) else v for k, v in r.items()} for r in rows]


def shopping(out):
    """a generator's buy.json [{name, qty, spec, note}] as buy.csv beside it; -> the rows"""
    import csv
    rows = _to_buy(out)
    path = os.path.join(out, "buy.csv")
    if rows and not os.path.exists(path):
        with open(path + ".part", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(("What", "How many", "Size and type", "Note"))
            w.writerows([r["name"], r.get("qty", 1), r.get("spec", ""), r.get("note", "")] for r in rows)
        os.replace(path + ".part", path)
    return rows


def to_do(root):
    """(what is still to be done by hand, what is still to be bought), as the generator wrote them"""
    out = os.path.join(root, "out")
    return [str(t) for t in _read(os.path.join(out, "todo.json"), []) or [] if t], _to_buy(out)


def files(v, root=None):
    """the files again, with what each is: {part, label, about, save_as} and the group it stands in (GROUPS). A cutting file is only ever the outline of a flat plate;
    a drawing's DXF is the same views as the drawing, to scale. By group, then part, in the order the parts are drawn. A generator that names its own group and label keeps them."""
    out, gear = [], v["verb"] == "spur_gear"
    outlines = {f["path"].split("/cut/")[1].split("/")[0] for f in v.get("files") or [] if "/cut/" in f["path"]}
    for f in v.get("files") or []:
        path, name, own = f["path"], f["name"], f["group"] in GROUPS and f["group"] not in ("proof", "buy") and not f.get("part")
        stem, ext = os.path.splitext(name)
        if (f["group"] in ("make", "cut", "print") or f["group"] == "send" and ext not in (".pdf", ".svg")) and v.get("status") == "failed" and v["verb"] in catalog.CATALOG:
            continue          # a part that fails its checks is there to be looked at, not to be cut
        if name in EVERY:
            part, group, lab, what = EVERY[name]
            n = _sheets(root, path) if name == "pattern.pdf" and root else 0
            lab += f", {n} sheets" if n > 1 else ""
        elif "/cut/" in path and ext == ".dxf":
            inner = path.split("/cut/")[1].split("/")
            part, group, lab, what = NAMES.get(inner[0], _nice(inner[0])) if len(inner) > 1 else "Frame" if v["verb"] == "clamp" else v["title"], "cut", "DXF cutting file", CUT
        elif name == "buy.csv":
            part, group, lab, what = "To buy", "buy", "CSV shopping list", "Everything to buy, with how many and what size. Opens in a spreadsheet."
        elif name == "sealed_record.json":
            part, group, lab, what = "Checks", "more", "JSON check data", "The same record for a computer to read, with a seal that shows if it was altered."
        elif name == v["verb"] + ".json":
            part, group, lab, what = "Checks", "more", "JSON measurements and checks", "Every size measured on the finished garment, for a computer to read."
        elif ext == ".html":
            part, group, lab, what = "Checks", "proof", "HTML check report", PROOF
        else:
            part = NAMES.get(stem, _nice(stem))
            flat = ext == ".dxf" and gear          # a gear's DXF is its true outline, not views
            group, lab, what = {".step": ("send", "STEP solid", SOLID), ".stl": ("print", "STL mesh", "For a 3D printer."), ".nc": ("cut", "G-code toolpath", "For the machine it was made for. Read it through before running it."), ".svg": ("more", "SVG drawing", "Views and sizes, to print."), ".pdf": ("send", "PDF drawing", "Views and sizes, to print or send to a shop."),
                                ".dxf": ("more" if stem in outlines else "cut", "DXF outline", "The tooth outline at full size, for wire cutting or a laser.") if flat else ("more", "DXF drawing", "The same views, to scale, for a CAD program. Not a cutting file."),
                                ".glb": ("more", "GLB 3D model", "For a viewer or a render.")}.get(ext, (f["group"] if f["group"] in GROUPS else "more", f["label"], ""))
        if own:
            group, lab = f["group"], f["label"]
        out.append({**f, "part": part, "group": group, "label": lab, "about": f.get("about") or what, "save_as": re.sub(r"\W+", "-", (f"{part} " if part not in ("Checks", "To buy", "Pattern") else "") + re.sub(r"^(?:DXF|STEP|STL|PDF|SVG|GLB|CSV|JSON|HTML) ", "", lab)).strip("-").lower() + ext})          # the ending says the format
    order = {p: i for i, p in enumerate(dict.fromkeys([*(NAMES.get(p["id"], p["name"]) for p in v.get("parts") or []), *(f["part"] for f in out)]))}
    rank = ["CSV shopping list", "DXF cutting file", "DXF outline", "STEP solid", "STL mesh", "G-code toolpath", "PDF drawing", "SVG drawing", "SVG pattern", "DXF drawing", "GLB 3D model", "HTML check report"]
    return sorted(out, key=lambda f: (GROUPS.index(f["group"]), order[f["part"]], rank.index(f["label"]) if f["label"] in rank else 99))


CAVEAT = {  # the one thing about a kind of part that its checks leave out and that matters before anyone uses it: (a check that would cover it, the sentence), said beside the verdict
    "pressure_vessel": (r"$^", "This isn't a pressure vessel code calculation. Test it with water, never air, before anyone stands near it."),
    "spur_gear": (r"pit|wear", "Wear of the tooth faces isn't checked. Gears that run for hours can need to be larger than this."),
    "screw_jack": (r"bearing", "The motor's own bearings aren't checked for this load. Put a thrust bearing under the screw.")}


def caveat(v):
    """what the proof does not cover, when it is important: the generator's own words first"""
    rx, say = CAVEAT.get(v.get("verb"), ("", ""))
    return v.get("caveat") or ("" if not say or v.get("status") != "verified" or any(re.search(rx, c["name"], re.I) for c in v.get("checks") or []) else say)


def thread_sizes(v):
    """a screw is called by its thread, M6 or Tr10x2, not by a diameter: `text` on its size"""
    name = next((str(r["value"]).split(",")[0] for r in v.get("results") or [] if r.get("label") == "Screw"), "")
    for d in v.get("dims") or []:
        if d.get("label") == "Screw" and d.get("kind") == "diameter" and re.match(rf"(?:M|Tr){num(d['value'])}(?!\d)", name):
            d["text"] = name.replace("x", "\u00d7")


def once(note, compare):
    """a simulation's note without the sentence that only says the comparison beside it again"""
    if not note or not compare or compare.get("simulated") is None:
        return note
    return re.sub(r"^[^.]*(?:\.\d[^.]*)*?(?:hand calculation|formula) in the record(?:[^.]|\.\d)*\.(?:\s+|$)", "", note, count=1)


# ---------------------------------------------------------------- what can be made
def can(first=None):
    """everything that can be made, each with a request that works; `first` = the verb nearest to what was asked"""
    return sorted(({"verb": v, "title": c["title"], "example": c["example"]} for v, c in catalog.CATALOG.items()), key=lambda c: c["verb"] != first)


# ---------------------------------------------------------------- all of it, on one view
def _say_checks(v, job, unit):
    for c in v.get("checks") or []:
        _check(c, job, unit, v.get("verb"))
    now = {x["key"]: x for x in catalog.CATALOG.get(v.get("verb"), {}).get("inputs", [])}
    for i in v.get("inputs") or []:          # plain labels, units and hints reach runs saved before they changed
        i.update({k: x for k, x in now.get(i["key"], {}).items() if k in ("label", "hint", "zero", "min", "max", "step", "choices")})
    have = {i["key"] for i in v.get("inputs") or []}
    if have:          # and so does an input that was added since: at what the generator used
        v["inputs"] = [next((i for i in v["inputs"] if i["key"] == k), None) or {**x, "value": job.get(k, x["default"]), "source": "default", "why": ""} for k, x in now.items()] + [i for i in v["inputs"] if i["key"] not in now]
    for i in [*(v.get("inputs") or []), *(v.get("dims") or [])]:
        if unit and i.get("unit") == "mm":
            i["show_unit"] = unit


def _cause(v, job, fixes):
    """the held size behind a failure, when there is one: the one whose release really cured it, else the one that matters most to the failed check"""
    held = {h["key"]: h for h in held_sizes(job)}
    freed = [k for f in fixes for k, x in f["set"].items() if k in held]
    first = next((c for c in v["checks"] if c["status"] == "fail"), None)
    k = next(iter(freed), None) or next((k for k in (first or {}).get("inputs", []) if k in held), None)
    return {**held[k], "held": True, "text": f"You fixed the {held[k]['label'].lower()} at {exact(held[k]['value'])} mm."} if k and first else None


def dress(v, root):
    """a view as the window should say it. Changes and returns `v`; safe to call twice."""
    from . import charts, runs
    a = _obj(os.path.join(root, "app.json"))
    verb, job = v.get("verb"), a.get("job") or {}
    unit = length_unit(verb, v.get("request") or a.get("request"))
    _say_checks(v, job, unit)
    v["held"] = held_sizes(job)
    at = v.get("places") or {}
    for c in v.get("checks") or []:
        here = at.get(c["id"]) or at.get(c["name"]) or at.get(OLD.get(c["name"]))
        if "place" not in c and here:
            c["place"] = here
    v["closest"] = closest(v.get("checks") or [], verb, job)
    v["caveat"] = caveat(v)
    thread_sizes(v)
    if v.get("checks"):
        r = v.get("record") or {}
        kept = r.setdefault("sealed", {k: r.get(k) or [] for k in ("limits", "skipped")}) if r else {}
        v["uncovered"] = working.uncovered(verb, kept.get("skipped", []))
        if r:
            r.update(limits=v["uncovered"], skipped=[])
    if v["status"] not in ("failed", "refused", "error"):
        v["todo"], v["shopping"] = to_do(root)
    for s in v.get("sims") or []:
        if s.get("kind") == "chart":
            charts.lay(s)
        elif s.get("note"):
            s["note"] = once(s["note"], s.get("compare"))
    if v.get("files"):
        v["files"] = files(v, root)
        v["files_say"] = "Get the files" if any(q["group"] in ("cut", "send", "print") for q in v["files"]) and v["status"] != "failed" else "Get the report"
    f = v.get("failure")
    if f and v["status"] == "failed":
        f["nothing_to_cut"] = v.get("nearest") or ("It fails, so there is nothing to cut." if verb in catalog.CATALOG else "")
        bad = [c for c in v["checks"] if c["status"] == "fail"]
        f["cause"] = _cause(v, job, f.get("fixes") or [])
        if bad:
            f["reason"] = f"{bad[0]['name']}? No: it gets to {bad[0]['value_text']} and needs {bad[0]['limit_text']}." if not bad[0]["yes_no"] else f"{bad[0]['question']} No."
    elif f and v["status"] == "refused":
        err = _read(os.path.join(root, "out", "run.json"), {}).get("error", "") or f["reason"]
        said = refusal(verb, job, err, v.get("inputs") or [], unit)
        if said:
            f.setdefault("detail", f["reason"])          # the engine's own words, for whoever wants them
            f.update(said)
            have = {s["id"] for s in v.get("sims") or []}
            f["chart"] = f["chart"] if f["chart"] in have else None
    i = runs.info(v["id"]) if v.get("id") else None
    if i:
        v.update({k: i[k] for k in ("root", "label", "changes", "version", "from_version") if k in i})
    p = runs.root_of(v.get("parent"))
    old = _obj(os.path.join(p, "view", "view.json")) if p else {}
    if old.get("verb") == verb and old.get("checks") and v.get("checks"):
        _say_checks(old, _obj(os.path.join(p, "app.json")).get("job") or {}, unit)
        v["changed"] = {"from": v["parent"], "title": f"Compared with version {i['from_version']}" if i and i.get("from_version") else "Compared with the one before", **compare(v, old, unit)}
    return v
