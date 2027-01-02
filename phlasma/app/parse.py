"""Request text -> a job, with what was assumed and what is missing. No language model: a fixed vocabulary of nouns, units and cue words.

A kind of part the window knows is read by the adapter here. What it does not know goes to phlasma.request.parse, whose answer becomes the kind `make` (make_spec.py). Both give the
same shape: {"verb", "module", "job", "assumed": [{"key", "value", "why"}], "missing": [{"key", "question"}], "refused": null | reason}, plus
"unread": the numbers in the text that no input took. A key can be in both `job` and `assumed`: the job holds the value, `assumed` says how it was read.

How a number finds its input: its unit says what it can be (a length, a force, ...), the cue words beside it say which one. A cue that leads
("opens 80 mm") looks forward, a cue that trails ("80 mm throat") looks back, and a comma, an `and` or another number between them costs extra. The
cheapest assignment over all numbers and inputs of a kind wins, so one number never takes the input that fits its neighbour better."""
import math
import re

from . import units as U
from .catalog import CATALOG

LBF, G0 = 4.4482216152605, 9.80665
IN_LB = LBF * 0.0254
# (pattern after the number, kind, factor). The first match wins, so compound units come before the units they start with.
_S = r"(?:s|sec|secs|second|seconds)\b"
_PER = r"\s*(?:/|per|a)\s*"
UNITS = [(re.compile(rx), kind, f) for rx, kind, f in [
    (r"k\s?n[\s·.*-]*m\b", "torque", 1000.0), (r"n[\s·.*-]*cm\b", "torque", 0.01), (r"n[\s·.*-]*mm\b(?!\s*/)", "torque", 0.001), (r"n[\s·.*-]*m\b|newton[\s-]*met(?:er|re)s?\b", "torque", 1.0),
    (r"(?:in|inch)[\s.·-]*(?:lb|pound)(?:s|f|fs)?\b|(?:lb|pound)(?:s|f)?[\s.·-]*(?:in|inch(?:es)?)\b(?!\s+(?:a|an|the)\b)", "torque", IN_LB),
    (r"(?:ft|foot|feet)[\s.·-]*(?:lb|pound)(?:s|f|fs)?\b|(?:lb|pound)(?:s|f)?[\s.·-]*(?:ft|foot|feet)\b", "torque", LBF * 0.3048), (r"(?:oz|ounce)[\s.·-]*in\b", "torque", IN_LB / 16), (r"kgf?[\s·.*-]*cm\b", "torque", G0 / 100),
    (r"(?:n|newtons?)" + _PER + r"(?:mm|millimet(?:er|re))\b", "rate", 1.0), (r"(?:n|newtons?)" + _PER + r"cm\b", "rate", 0.1), (r"kn" + _PER + r"m\b", "rate", 1.0), (r"(?:n|newtons?)" + _PER + r"m\b", "rate", 0.001), (r"lb(?:s|f)?" + _PER + r"in(?:ch)?\b", "rate", LBF / 25.4),
    (r"(?:mm|millimet(?:er|re)s?)" + _PER + r"(?:s|sec|second)\s*(?:\^?\s*2|²|squared)", "accel", 1.0), (r"m" + _PER + r"(?:s|sec|second)\s*(?:\^?\s*2|²|squared)", "accel", 1000.0), (r"in" + _PER + r"(?:s|sec|second)\s*(?:\^?\s*2|²|squared)", "accel", 25.4),
    (r"(?:mm|millimet(?:er|re)s?)" + _PER + _S, "speed", 1.0), (r"cm" + _PER + _S, "speed", 10.0), (r"m(?:et(?:er|re)s?)?" + _PER + _S, "speed", 1000.0), (r"(?:in|inch(?:es)?)" + _PER + _S + r"|ips\b", "speed", 25.4),
    (r"(?:mm|millimet(?:er|re)s?)" + _PER + r"min(?:ute)?\b", "speed", 1 / 60), (r"cm" + _PER + r"min(?:ute)?\b", "speed", 10 / 60), (r"m(?:et(?:er|re)s?)?" + _PER + r"min(?:ute)?\b", "speed", 1000 / 60), (r"(?:in|inch(?:es)?)" + _PER + r"min(?:ute)?\b|ipm\b", "speed", 25.4 / 60),
    (r"(?:rpm|r/min|rev(?:s|olutions?)?" + _PER + r"min(?:ute)?)\b", "rpm", 1.0), (r"(?:rps|rev(?:s|olutions?)?" + _PER + _S + r")", "rpm", 60.0),
    (r"mpa\b|megapascals?\b", "pressure", 1.0), (r"kpa\b|kilopascals?\b", "pressure", 0.001), (r"bars?\b", "pressure", 0.1), (r"psig?\b", "pressure", 0.00689475729), (r"atm(?:ospheres?)?\b", "pressure", 0.101325), (r"pa\b|pascals?\b", "pressure", 1e-6),
    (r"kw\b|kilowatts?\b", "power", 1000.0), (r"w\b|watts?\b", "power", 1.0), (r"hp\b|horse\s?power\b", "power", 745.699872),
    (r"kn\b|kilo\s?newtons?\b", "force", 1000.0), (r"n\b|newtons?\b", "force", 1.0), (r"lbf\b|pounds?[\s-]force\b", "force", LBF), (r"kgf\b", "kgf", 1.0), (r"lbs?\b|pounds?\b", "pounds", 1.0), (r"kgs?\b|kilos?\b|kilograms?\b", "mass", 1.0),
    (r"tonnes?\b|metric tons?\b", "mass", 1000.0), (r"g\b|grams?\b", "mass", 0.001),
    (r"hours?\b|hrs?\b|h\b", "hours", 1.0), (r"days?\b", "years", 24.0), (r"weeks?\b", "years", 168.0), (r"years?\b|yrs?\b", "years", 8760.0), (_S, "time", 1.0), (r"min(?:ute)?s?\b", "time", 60.0),
    (r"mm\b|millimet(?:er|re)s?\b|mil+i?m\b", "length", 1.0), (r"cm\b|centimet(?:er|re)s?\b", "length", 10.0), (r"(?:µm|μm|um|microns?|micromet(?:er|re)s?)(?!\w)", "length", 0.001), (r"thou\b", "length", 0.0254),
    (r"inch(?:es)?\b|\"|”|in\b(?!\s+(?:a|an|the|my|both|each|x|y)\b)", "length", 25.4), (r"ft\b|foot\b|feet\b", "length", 304.8), (r"m\b|met(?:er|re)s?\b", "length", 1000.0),
    (r"%", "other", 1.0), (r"°|deg(?:rees?)?\b|litres?\b|liters?\b|l\b|hz\b|v\b|volts?\b|amps?\b|a\b(?=\s*[,.;]|\s*$)|teeth\b|tooth\b|dollars?\b", "other", 1.0)]]
# the kinds of number an input with this unit can be read from: kind -> (factor, what to say about it)
WEIGHT = "the text gives a weight in {u}; taken as the force of that weight under gravity"
READS = {"mm": {"length": (1, None)}, "N": {"force": (1, None), "pounds": (LBF, None), "mass": (G0, WEIGHT.format(u="kg")), "kgf": (G0, WEIGHT.format(u="kgf"))}, "N m": {"torque": (1, None)}, "mm/s": {"speed": (1, None)}, "mm/s²": {"accel": (1, None)},
         "kg": {"mass": (1, None), "pounds": (LBF / G0, None), "kgf": (1, None), "force": (1 / G0, "the text gives a force; taken as the mass that weighs that much")}, "MPa": {"pressure": (1, None)}, "rpm": {"rpm": (1, None)},
         "h": {"hours": (1, None), "years": (1, "counted as running without stopping")}, "x": {"bare": (1, None)}, "": {"bare": (1, None)}, ": 1": {"ratio": (1, None), "bare": (1, None)}}

# words that point at an input: `lead` words come before their number, `trail` words come after it, `both` may do either
CUES = {
    "clamp": {"opening_mm": ("opens?|opening|up to|between", "thick|thickness|wide|workpiece", "opening|jaws?|capacity|gap"), "throat_mm": ("reach(?:es|ing)?", "in from the edge|deep", "throat|reach|depth"),
              "force_n": ("squeez(?:es?|ing)|push(?:es|ing)?|clamps?|hold(?:s|ing)?|press(?:es|ing)?", "", "force|load"), "hand_torque_nm": ("hand|tighten(?:ed|ing)?", "by hand", "torque")},
    "stage": {"x_travel_mm": ("x", "in x|along x|of x", "x|x[ -]?travel|x[ -]?axis"), "y_travel_mm": ("y", "in y|along y|of y", "y|y[ -]?travel|y[ -]?axis"), "payload_kg": ("carr(?:y|ies|ying)|mov(?:es?|ing)|hold(?:s|ing)?", "", "payload|load|mass"),
              "max_speed_mm_s": ("at", "", "speed|fast"), "accel_mm_s2": ("accelerat(?:es?|ing)", "", "acceleration|accel"), "process_force_n": ("against|push(?:es|ing)?", "", "force|cutting|process"), "resolution_mm": ("resol(?:ves?|ving)|within", "steps?", "resolution|accuracy|precision|step size"),
              "required_margin": ("margin", "margin", "motor margin")},
    "spring": {"force_n": ("push(?:es|ing)?|giv(?:es|ing)|hold(?:s|ing)?|by", "", "force|load"), "deflection_mm": ("at|compress(?:ed|es)?|squeez(?:ed|es)|press(?:ed|es)?|when|by|over", "deflection|of travel", "travel|deflection|compression|stroke"),
               "max_od_mm": ("fits?|inside|in|into|od|outside|within", "hole|bore|tube|od|outside|housing", "hole|bore|tube|od|outside diameter|outer diameter|diameter|max"), "min_id_mm": ("over|around|clears?", "rod|shaft|pin", "rod|id|inside diameter|inner diameter")},
    "shaft_bearing": {"radial_load_n": ("carr(?:y|ies|ying)|support(?:s|ing)?|under", "", "load|force|radial"), "span_mm": ("span|apart", "apart|between|span|long|length|spacing", "span|between bearings|bearing spacing"), "rpm": ("at|runs?|turns?|spins?", "", "speed"),
                      "required_life_h": ("for|last(?:s|ing)?", "", "life"), "torque_nm": ("transmit(?:s|ting)?", "", "torque"), "load_position": ("position", "along", "load position"), "min_bore_mm": ("diameter|bore", "shaft|axle|bore|diameter|dia", "bore|shaft diameter")},
    "screw_jack": {"load_n": ("lifts?|rais(?:es?|ing)|mov(?:es?|ing)|hold(?:s|ing)?|for", "", "load|force"), "stroke_mm": ("through|by|up|over", "up|high|travel|stroke", "stroke|travel|height"), "speed_mm_s": ("at", "", "speed")},
    "spur_gear": {"torque_nm": ("carr(?:y|ies|ying)|for", "", "torque"), "pinion_rpm": ("at|cut|from|pinion", "", "speed|pinion"), "ratio": ("ratio|ratio of|reduction|by", "x|times|reduction", "ratio"), "design_factor": ("design factor|safety factor|factor", "", "factor of safety")},
    "pressure_vessel": {"pressure_mpa": ("holds?|for|at", "", "pressure"), "inner_diameter_mm": ("inside|inner|bore|id", "inside|bore|id|inner|diameter|dia", "inner diameter|inside diameter|diameter|bore"), "length_mm": ("length", "long|length|between", "length|long"),
                        "yield_factor": ("yield factor|safety factor|factor", "", "factor of safety"), "min_wall_mm": ("wall", "wall|thick", "wall thickness|thinnest wall|minimum wall")},
    "shaft_key": {"shaft_diameter_mm": ("shaft|diameter", "shaft|diameter|dia|axle", "shaft diameter"), "torque_nm": ("carr(?:y|ies|ying)|takes?|for", "", "torque"), "hub_length_mm": ("hub|hub length", "hub|long|wide", "hub length|long hub"), "safety_factor": ("safety factor|factor", "", "factor of safety"),
                  "min_key_length_mm": ("at least", "key", "key length|long key")}}
_WORDS = {"lead": 1.0, "both": 1.0, "trail": 1.0}
CUE_RX = {v: {k: [(re.compile(r"(?<![\w-])(?:" + w + r")(?![\w-])"), lead, trail) for w, lead, trail in ((c[0], True, False), (c[1], False, True), (c[2], True, True)) if w] for k, c in d.items()} for v, d in CUES.items()}

OTHERS = [(r"(?:bevel|worm|helical|hypoid|ring|planetary|internal|rack and pinion)[\s-]+gear(?:s|box(?:es)?)?|rack and pinion", "a spur gear pair, not other kinds of gear"),
          (r"(?:torsion|extension|tension|leaf|gas|wave|constant[\s-]force|belleville|disc)[\s-]+springs?", "a compression spring, not other kinds of spring"),
          (r"(?:hose|pipe|band|shaft|toggle|spring|rope|cable)[\s-]+clamps?", "a C-clamp, not other kinds of clamp"), (r"(?:fish|water|fuel|septic|gas)[\s-]+tanks?", "a round pressure tube, not other kinds of tank"), (r"(?:car|bottle|scissor|hydraulic|trolley)[\s-]+jacks?", "a motor-driven screw jack, not other kinds of jack"),
          (r"(?:stage|theatre|theater|concert)\s+(?:lights?|curtain)|(?:theatre|theater|concert)\s+stage", "a two-axis motion stage, not a theatre stage")]
MATERIALS = [(r"stainless(?:\s+steel)?|\b304\b|inox", "304_annealed"), (r"\b6061(?:-?t6)?\b|alumini?um|\balu\b", "6061_T6"), (r"\b1018\b|(?<!stainless )\b(?:mild |carbon |cold[\s-]drawn )?steel\b", "1018_cold_drawn")]
NO_MATERIAL = r"\b(brass|bronze|titanium|plastic|nylon|pla|abs|petg|wood(?:en)?|oak|ash|walnut|maple|cherry|beech|pine|plywood|cast iron|iron|copper|carbon fib(?:er|re)|acrylic|delrin|acetal|7075|2024|316|4140|magnesium)\b"
CHOICES = {("spring", "end_support"): [(r"free end|end free|one free", "free_flat"), (r"pivot", "pivot_flat"), (r"flat plates|flat ends|both (?:ends )?flat", "flat_flat")],
           ("screw_jack", "end_condition"): [(r"cantilever|fixed[\s,-]+(?:and[\s]+)?free|fixed at one end and free|free (?:end|at the other)", "fixed_free"), (r"fixed[\s,-]+(?:and\s+)?pinned|fixed at one end and pinned", "fixed_pinned"), (r"pinned", "pinned")],
           ("screw_jack", "lubrication"): [(r"\bdry\b|unlubricated|not? (?:oil|grease|lubric)\w*|without (?:oil|grease|lubric)\w*", "dry"), (r"\boiled\b|\bgreased\b|\blubricated\b", "oiled")]}
METAL = [("stainless", "304_annealed"), ("aluminium", "6061_T6"), ("plain steel", "1018_cold_drawn")]
ONLY = {"spring": ("music wire", r"(?<!stainless )\bsteel\b|music wire"), "stage": ("6061-T6 aluminium plate", r"alumini?um|\balu\b|\b6061\b")}          # a kind of part with no choice of material -> what it is made of, and the words that mean that


def asked_material(t, verb):
    """the material named for a part that has no choice of one, when it isn't what the part is made of; "" otherwise"""
    if verb not in ONLY:
        return ""
    rest = re.sub(ONLY[verb][1], " ", t)
    m = re.search(r"\bstainless\b|\binox\b|alumini?um|\b6061\b|(?<!stainless )\bsteel\b|" + NO_MATERIAL, rest)
    return m[0].strip() if m else ""


def only_in(t, verb, edit=False):
    """"You asked for stainless. This spring can only be made in music wire.", or "" """
    said, what = asked_material(t, verb), {"spring": "spring", "stage": "stage"}.get(verb)
    if not said:
        return ""
    return f"This {what} can't be made in {said} here. The only material for it is {ONLY[verb][0]}." if edit else f"You asked for {said}. This {what} can only be made in {ONLY[verb][0]}."


SMALL = dict(zip("one two three four five six seven eight nine ten eleven twelve".split(), range(1, 13)))
NUM = re.compile(r"(?<![\w.,/])(?P<sign>-\s?)?(?:(?P<whole>\d+)[\s-]+(?P<n>\d+)\s?/\s?(?P<d>\d+)|(?P<n2>\d+)\s?/\s?(?P<d2>\d+)|(?P<x>\d+(?:[.,]\d+)?(?:e[+-]?\d+)?)\s?(?P<k>k(?=\s*(?:hours?|hrs?|h|rpm)\b)|k(?=\s|$))?)")


def parse(text):
    """a garment when one is named; then a kind of part the adapter knows; then the request module's answer when the window can use it"""
    from .garment_cues import parse as garment
    g = garment(text)
    if g:
        return g
    mine, real = adapter(text), None
    from . import understand
    plain = understand.bar(str(text)) if mine.get("verb") == "shaft_bearing" else None
    if plain:          # a round bar with no load, speed or bearing: nothing about a pair of bearings is made up for it
        return {**_refuse(plain[0]), "can": [], "unclear": [list(p) for p in plain[1]], "rest": plain[2]}
    if mine.get("verb") and not aside(text):
        return mine
    try:
        from ..request.parse import parse as read
        from . import make_spec
        r = understand.request(text, read) if "make" in CATALOG else None
        if r and not r.get("refused"):
            return r
        raw = None if r else read(text)
        real = r or (make_spec.unread(raw, text) if raw.get("verb") == "make" and raw.get("refused") and "make" in CATALOG else None)
    except Exception:  # noqa: BLE001 - it failed: the adapter's answer stands
        pass
    if real and real.get("part") and real.get("refused") and not (mine.get("verb") or OTHER_KIND.search(mine.get("refused") or "")):          # the part is known and one thing about it isn't
        return {**_refuse(real["refused"], "make"), "can": [], "unclear": real.get("unclear") or [], "rest": real.get("rest"), "near": [] if real.get("rest") else make_spec.near(text)}
    out = mine if mine.get("verb") or not real or OTHER_KIND.search(mine.get("refused") or "") and not real["part"] else _refuse(real.get("say") or real.get("refused") or mine["refused"], "make")
    if out.get("refused"):
        from . import make_spec
        round_ = None if out.get("verb") or "make" not in CATALOG else make_spec.turned(text, parse)
        if round_:
            return {**_refuse(round_["say"], "make"), "can": [], "near": [] if round_["rest"] else make_spec.NEAR[-1][1], "rest": round_["rest"], "unclear": []}
        out["near"] = make_spec.near(text)
        out.update(make_spec.furniture(text) or {})
    return out


OTHER_KIND = re.compile(r"not other kinds|not a theatre")
HEAD = r"plates?|brackets?|holders?|mounts?|spacers?|blocks?|collars?|housings?|box|boxes|covers?|hooks?|arms?|supports?|stands?|retainers?|washers?|adapters?|flanges?|hangers?|saddles?|bushings?|rings?|trays?"


def aside(text):
    """a kind the window knows is named only beside the part that is asked for ("a bracket for a 12 mm shaft", "a clamp plate"), so the part itself is something else"""
    t = _clean(text)
    hits = []
    for v, c in CATALOG.items():
        for n in c.get("noun", ()):
            for m in re.finditer(r"(?<![\w-])" + re.escape(n).replace(r"\ ", r"[\s-]+") + r"(?:s|es)?(?![\w-])", t):
                part = re.search(rf"\b(?:{HEAD})\b", t[:m.start()])
                led = bool(part) and re.search(r"\b(?:for|on|to|onto|that holds?|holding|with|under|around|of|carrying|supporting)\b[^,;]*$", t[part.end():m.start()])
                hits.append(bool(led) or bool(re.match(rf"[\s-]+(?:{HEAD})\b", t[m.end():])))
    return bool(hits) and all(hits)


def _clean(text):
    t = " " + str(text).lower().replace("×", " x ").replace("⌀", " diameter ").replace("ø", " diameter ").replace("’", "'").replace("–", "-").replace("−", "-") + " "
    t = re.sub(r"(?<=\d)x(?=\d)", " x ", t)
    t = re.sub(r"(?<=\d)[, ](?=\d{3}(?!\d))", "", t)                                   # 2,000 and 20 000
    t = re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", t)                                    # 12,5
    t = re.sub(r"\bhalf an?(?= (?:inch|metre|meter|tonne|kilo|second|minute))", "0.5", t)
    t = re.sub(r"\ba quarter (?:of an? )?(?=inch)", "0.25 ", t)
    t = re.sub(r"\ban? (?=(?:inch|metre|meter|tonne|year)\b)", "1 ", t)
    t = re.sub(r"\b(" + "|".join(SMALL) + r")\b(?=[\s-]*(?:to[\s-]+one\b|to[\s-]+1\b|times\b|mm\b|cm\b|in(?:ch(?:es)?)?\b|newtons?\b|n\b|kilos?\b|kg\b|pounds?\b|lbs?\b|bar\b|hours?\b|years?\b|days?\b|seconds?\b|met))", lambda m: str(SMALL[m[1]]), t)
    return re.sub(r"(?<=\d)[\s-]+to[\s-]+(?:one|1)\b(?!\s*\d|\.\d)", " to 1 ", t)


def _numbers(t):
    """every number with its unit: {"v" (in the unit's base), "kind", "at", "end", "text"}; a pair "200 by 150 mm" gives the first number the second's unit"""
    out = []
    for m in re.finditer(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:to 1\b|:\s*1\b(?!\.?\d))|(?<![\w.:])1\s*:\s*(\d+(?:\.\d+)?)", t):
        out.append({"v": float(m[1] or m[2]), "kind": "ratio", "at": m.start(), "end": m.end(), "text": m[0].strip(), "flip": bool(m[2])})
    taken = [(q["at"], q["end"]) for q in out]
    bare = []
    for m in NUM.finditer(t):
        if any(a <= m.start() < b for a, b in taken):
            continue
        n, d = (m["n"], m["d"]) if m["n"] else (m["n2"], m["d2"])
        if d is not None and int(d) == 0:
            continue
        v = float(m["x"].replace(",", ".")) if m["x"] else int(m["whole"] or 0) + int(n) / int(d)
        v *= (-1 if m["sign"] else 1) * (1000 if m["k"] else 1)
        if not math.isfinite(v):
            continue
        if m[0].strip() in ("304", "1018", "6061"):             # the name of a material, not a size
            continue
        q = {"v": v, "kind": "bare", "at": m.start(), "end": m.end(), "text": m[0].strip()}
        gap = re.match(r"[\s-]*", t[m.end():]).end()
        for rx, kind, f in UNITS:
            u = rx.match(t, m.end() + gap)
            if u:
                q.update(v=v * f, f=f, kind=kind, end=u.end(), text=t[m.start():u.end()].strip())
                break
        else:
            bare.append(q)
        out.append(q)
    out.sort(key=lambda q: q["at"])
    for i in range(len(out) - 2, -1, -1):                       # "200 by 150 mm", "80-100 mm", "0 to 80 mm": the first number has the second's unit
        a, b = out[i], out[i + 1]
        link = t[a["end"]:b["at"]].strip()
        if link in ("x", "by", "*"):
            a["pair"], b["pair"] = 1, 2
        if link in ("x", "by", "*", "and", "to", "-", "or", "up to") and (a["kind"] == "bare" or a["kind"] == b["kind"]) and b["kind"] not in ("bare", "ratio", "other"):
            if link == "and" and not re.search(r"\bbetween\s*$", t[:a["at"]]):
                continue
            if a["kind"] == "bare":
                unit = next(f for rx, k, f in UNITS if k == b["kind"] and rx.match(b["text"].lstrip("-0123456789./ ")))
                a.update(v=a["v"] * unit, f=unit, kind=b["kind"], text=a["text"] + " " + b["text"].lstrip("-0123456789./ "))
            if link not in ("x", "by", "*", "or"):                                  # a range: the larger end is the one the part must reach
                b["range"], a["skip"] = True, True
                b["v"] = max(a["v"], abs(b["v"]) if link == "-" else b["v"])
                b["lead"] = a["at"]
    return [q for q in out if not q.get("skip")]


def _noun(t):
    """the thing asked for: the first thing named that is not inside "for a ...", "on a ...", with anything right after "need a" or "make me a" first"""
    hits = []
    for v, c in CATALOG.items():
        for n in c.get("noun", ()):
            for m in re.finditer(r"(?<![\w-])" + re.escape(n).replace(r"\ ", r"[\s-]+") + r"(?:s|es)?(?![\w-])", t):
                before = t[:m.start()]
                cost = m.start() - 3 * (m.end() - m.start())
                if re.search(r"\b(?:for|on|in|inside|with|from|into|onto|of|to|under|against|and|have|has)\s+(?:(?:an?|the|my|one|two)\s+)?(?:[\d./]+\s*[a-z\"]*\s+)?(?:\w+\s+){0,1}$", before):
                    cost += 300
                if re.search(r"\b(?:need|want|make|design|build|size|give|create|calculate|find|what|which)\s+(?:me\s+|us\s+|up\s+)?(?:(?:an?|the|some|two)\s+)?(?:[\d./]+\s*[a-z\"]*\s+)?(?:\w+\s+){0,2}$", before):
                    cost -= 600
                hits.append((cost, v, m.span()))
    return min(hits)[1] if hits else None


def _refuse(why, near=None):
    """`can`: everything that can be made, each with a request that works, nearest first"""
    from .words import can
    return {"verb": None, "module": None, "job": {}, "assumed": [], "missing": [], "unread": [], "refused": why, "can": can(near)}


def _asked_for(t):
    """the thing named in a request nobody here can make ("a shelf bracket"), or ""; only said back when it is one or two plain words after an article"""
    m = re.match(r"\s*(?:(?:can|could) you |please |i (?:need|want|would like) |make (?:me )?|design (?:me )?|build (?:me )?|give me )*(an?) ((?:[a-z][a-z-]+ ){1,3}?)(?=(?:for|that|which|with|to|of|in|on|from|at|and|about|holding|\d)\b|[,.;:\d]|\s*$)", t)
    return f"{m[1]} {m[2].strip()}" if m else ""


def _gap(t, a, b):
    """how far apart a cue and its number are: words between them, with a comma, an `and` or another number counting for more"""
    s = t[a:b]
    words = re.findall(r"[a-z]+", s)
    light = ("a", "an", "the", "of", "is", "to", "by", "with", "up", "at", "mm", "about", "around", "max", "maximum", "min", "minimum", "depth", "travel", "for", "diameter", "length")
    return sum(0.4 if w in light else 1.0 for w in words) + 4 * len(re.findall(r"[,;.](?!\d)", s)) + 3 * words.count("and") + 2 * words.count("with") + 5 * len(re.findall(r"\d+", s))


def _cost(t, verb, key, q):
    """how well a number fits an input: 0 is a cue right beside it, None means no cue near"""
    best = None
    for rx, lead, trail in CUE_RX[verb].get(key, []):
        for m in rx.finditer(t):
            size = 0.02 * (m.end() - m.start())                 # "shaft diameter" says more than "shaft"
            if lead and m.end() <= q.get("lead", q["at"]):
                g = _gap(t, m.end(), q.get("lead", q["at"])) - size + 0.1
            elif trail and m.start() >= q["end"]:
                g = _gap(t, q["end"], m.start()) - size
            else:
                continue
            if g <= 5 and (best is None or g < best):
                best = g
    return best


def _assign(t, verb, qs):
    """the cheapest way to give numbers to inputs -> {key: number}. A number without a cue takes a required input at a cost, in the order the catalog lists them."""
    ins = [i for i in CATALOG[verb]["inputs"] if i["type"] == "number"]
    rows = []
    for j, q in enumerate(qs):
        opts = []
        for i, inp in enumerate(ins):
            plain = q["kind"] == "bare" and inp["unit"] not in ("", "x", ": 1")        # "opens 80": no unit, so only a cue right beside it will do
            if q["kind"] not in READS.get(inp["unit"], {}) and not plain:
                continue
            c = _cost(t, verb, inp["key"], q)
            if plain and not q.get("pair") and (c is None or c > 1.5):
                continue
            if c is None:
                if not inp["required"] or (q["kind"] == "bare" and not (q.get("pair") and inp["unit"] == "mm")):
                    continue
                c = 7 + 0.5 * i
                if sum(READS.get(o["unit"]) is READS.get(inp["unit"]) and o["required"] for o in ins) > 1:
                    q.setdefault("guess", set()).add(inp["key"])
            elif not inp["required"]:
                c += 0.3
            if q.get("pair") and verb == "stage" and inp["key"] in ("x_travel_mm", "y_travel_mm"):
                c = 0 if (q["pair"] == 1) == (inp["key"][0] == "x") else 9
                q.pop("guess", None)
            opts.append((c, inp["key"]))
        rows.append((j, opts))
    best = [1e9, {}]

    def walk(k, used, total, got):
        if total >= best[0]:
            return
        if k == len(rows):
            best[0], best[1] = total, dict(got)
            return
        j, opts = rows[k]
        for c, key in sorted(opts):
            if key not in used:
                walk(k + 1, used | {key}, total + c, {**got, key: qs[j]})
        walk(k + 1, used, total + 12, got)
    walk(0, frozenset(), 0.0, {})
    return best[1]


def _say(v, unit):
    return f"{v:,.6g}".replace(",", "") + (f" {unit}" if unit and unit not in (": 1", "x") else (" to 1" if unit == ": 1" else ""))


def _question(inp, got=None, unit=None):
    """`unit`: the unit a garment's sizes are said in (words.length_unit), or the run's units.Units"""
    if inp["type"] == "choice":
        return f"{inp['label']}: I don't have {got}. Should it be " + " or ".join(c["label"] for c in inp["choices"]) + "?"
    return f"{inp['label']} can be {U.span(inp, unit)}, and the text says {U.told(got, inp['unit'], unit, inp.get('key'))}. What should it be?"


def _derive(t, verb, qs, got, notes):
    """numbers that give an input only together with another: a power, a spring rate, a time, a place along a shaft"""
    def first(kind):
        return next((q for q in qs if q["kind"] == kind and not any(q is g for g in got.values())), None)

    def val(k):
        return got[k]["v"] if k in got else None
    if verb == "spur_gear" and "torque_nm" not in got and first("power") and val("pinion_rpm"):
        q = first("power")
        got["torque_nm"] = {**q, "v": q["v"] / (2 * math.pi * val("pinion_rpm") / 60), "kind": "torque"}
        notes["torque_nm"] = "worked out from the power at the pinion speed"
    on = re.search(r"\b(?:on|at|from) the (?:large|larger|big|bigger|output|driven|slow) (?:gear|shaft|wheel)\b", t) if verb == "spur_gear" and "torque_nm" in got and val("ratio") else None
    if on and not any(q is not got["torque_nm"] and got["torque_nm"]["end"] < q["end"] <= on.start() for q in qs):          # the generator's torque is the small gear's
        q = got["torque_nm"]
        got["torque_nm"] = {**q, "v": q["v"] / val("ratio")}
        notes["torque_nm"] = f"{q['v']:g} N m on the large gear is {q['v'] / val('ratio'):.3g} N m on the small one"
    if verb == "spring" and first("rate"):
        q = first("rate")
        if "force_n" not in got and val("deflection_mm"):
            got["force_n"] = {**q, "v": q["v"] * val("deflection_mm"), "kind": "force"}
            notes["force_n"] = "worked out from the spring rate times the deflection"
        elif "deflection_mm" not in got and val("force_n") and q["v"] > 0:
            got["deflection_mm"] = {**q, "v": val("force_n") / q["v"], "kind": "length"}
            notes["deflection_mm"] = "worked out from the force over the spring rate"
    if verb == "screw_jack" and "speed_mm_s" not in got and first("time") and val("stroke_mm") and first("time")["v"] > 0:
        q = first("time")
        got["speed_mm_s"] = {**q, "v": val("stroke_mm") / q["v"], "kind": "speed"}
        notes["speed_mm_s"] = "worked out from the stroke over the time, without the time to get up to speed"


def _place(t, qs):
    """a load "25 mm from the first bearing": that number is a place along the span, not the span"""
    for q in qs:
        m = re.match(r"\s*from (?:the |one )?(?:(?P<far>second|right|other|far)|first|left|one|near)?\s*(?:bearing|end|side)\b", t[q["end"]:])
        if q["kind"] == "length" and m:
            return q, bool(m["far"])
    return None, False


def _choose(t, verb):
    """the materials, end types and the like that the text names -> ({key: value}, questions about ones that don't exist here)"""
    job, missing = {}, []
    for inp in CATALOG[verb]["inputs"]:
        if inp["type"] != "choice":
            continue
        opts = {c["value"] for c in inp["choices"]}
        pats = CHOICES.get((verb, inp["key"])) or (MATERIALS if "1018_cold_drawn" in opts else [])
        v = next((v for rx, v in pats if re.search(rx, t)), None)
        other = re.search(NO_MATERIAL, t) if pats is MATERIALS else None
        if pats is MATERIALS and v and v not in opts:          # a metal this part isn't worked out in: ask, never swap it quietly
            other, v = [None, next(said for said, q in METAL if q == v)], None
        if other:
            missing.append({"key": inp["key"], "question": _question(inp, other[1])})
        elif v:
            job[inp["key"]] = v
    return job, missing


def adapter(text):
    t = _clean(text)
    if not t.strip():
        return _refuse("Say what you want to make and the numbers you know.")
    verb = _noun(t)
    for rx, what in OTHERS:
        m = re.search(r"(?<![\w-])(?:" + rx + r")(?![\w-])", t)
        if m and (verb is None or _noun(t[:m.start()] + " " * (m.end() - m.start()) + t[m.end():]) is None):
            near = {"a spur": "spur_gear", "a comp": "spring", "a C-cl": "clamp", "a roun": "pressure_vessel", "a moto": "screw_jack", "a two-": "stage"}.get(what[:6])
            return _refuse(f"I can make {what}.", near)
    qs = _numbers(t)
    if verb == "shaft_key" and re.search(r"\bthe key (?:thing|point|idea|part|question|is)\b|\bkey (?:thing|point|idea|question|requirement)s?\b", t):
        verb = None
    if verb is None and re.search(r"\b(?:tube|pipe|cylinder|vessel|chamber|container)\b", t) and any(q["kind"] == "pressure" for q in qs):
        verb = "pressure_vessel"
    if verb is None:
        return _refuse(f"I can't make {_asked_for(t) or 'that'} yet.")
    spec, notes, missing, job = CATALOG[verb], {}, [], {}
    ins = {i["key"]: i for i in spec["inputs"]}
    place, far = _place(t, qs) if verb == "shaft_bearing" else (None, False)
    pool = [q for q in qs if q is not place]
    got = _assign(t, verb, pool)
    _derive(t, verb, pool, got, notes)
    if place and "span_mm" in got and got["span_mm"]["v"] > 0:
        x = place["v"] / got["span_mm"]["v"]
        got["load_position"] = {**place, "v": 1 - x if far else x, "kind": "bare"}
        notes["load_position"] = "the distance from the bearing as a share of the span"
    if verb == "stage" and "x_travel_mm" in got and "y_travel_mm" not in got and re.search(r"\b(?:both|each|square|either)\b", t):
        got["y_travel_mm"] = got["x_travel_mm"]
    for k, q in got.items():
        inp = ins[k]
        f, why = READS[inp["unit"]].get(q["kind"], (1, None))
        v = round(q["v"] * f, 4)
        if q.get("range") and k not in notes:
            why = "the text gives a range; this is its larger end"
        if k in q.get("guess", ()):
            why = f"the text does not say which size this is; read as the {inp['label'].lower()}"
        if q["kind"] == "bare" and inp["unit"] not in ("", "x", ": 1"):
            why = f"no unit in the text; read as {inp['unit']}"
        if q.get("flip"):
            why = "read as a reduction: the gear turns slower than the pinion"
        if k not in notes and why:
            notes[k] = why
        if not inp["min"] <= v <= inp["max"] or (v <= 0 and inp["required"]):
            missing.append({"key": k, "question": _question(inp, v, U.Units(U.read({k: q}, spec["inputs"], READS), spec["inputs"]))})
            notes.pop(k, None)
            continue
        job[k] = int(v) if v == int(v) else v
    chosen, asks = _choose(t, verb)
    job.update(chosen)
    missing += asks
    ask = {m["key"] for m in missing}
    assumed = [{"key": k, "value": job[k], "why": w} for k, w in notes.items() if k in job]
    assumed += [{"key": i["key"], "value": i["default"], "why": "not in the request; a common starting value"} for i in spec["inputs"] if i["required"] and i["key"] not in job and i["key"] not in ask]
    if verb == "shaft_key" and job.get("hub_length_mm") and "min_key_length_mm" not in job:          # a key runs most of its hub: the longest stock length with a little of the hub left over (our choice; the strength alone would take a stub)
        from ..cad.shaft_key import LENGTHS
        room = [x for x in LENGTHS if x <= 0.95 * job["hub_length_mm"]]
        if room:
            assumed.append({"key": "min_key_length_mm", "value": room[-1], "why": "not in the request; most of the hub's length"})
    unread = [q["text"] for q in qs if not any(q["at"] == g["at"] for g in got.values())]
    units = U.read({k: q for k, q in got.items() if k in job}, spec["inputs"], READS)
    shared = U.Units(units, spec["inputs"])
    units = {**{i["key"]: u for i in spec["inputs"] for u in [shared.common(i["unit"])] if u}, **units}
    return {"verb": verb, "module": spec["module"], "job": job, "assumed": assumed, "missing": missing, "unread": unread, "refused": None, "units": units, "unused": unused(t, verb)}


PURPOSE = r"\b(?:for|in|on|at|from|by) (?:my|our|the|a|an|his|her|their)\b[^,;.\d]*?(?=\s(?:that|which|with|to|and|for)\b|[,;.\d]|\s*$)"          # "for my garage door": what it is for, not what it must be


def unused(t, verb):
    """what the request says that this kind of part has no use for, as sentences to stand beside the verdict: a material it can't be made in, and words nothing here read"""
    out = [only_in(t, verb)]
    left = re.sub(r"(?<![\w.])-?\d[\d./]*\s*(?:" + "|".join({f"(?:{rx.pattern})" for rx, _, _ in UNITS}) + ")?", lambda m: " ; " if m[0].strip() else m[0], re.sub(PURPOSE, " ; ", t))
    for rx in (r"\b" + re.escape(asked_material(t, verb)) + r"\b" if asked_material(t, verb) else r"$^", NO_MATERIAL, "|".join(rx for rx, _ in MATERIALS), FILLER):
        left = re.sub(rx, lambda m: " " * len(m[0]), left)
    words = [w for w in dict.fromkeys(re.sub(r"\s+", " ", w) for w in _leftover(left, verb, {i["key"]: i for i in CATALOG[verb]["inputs"]})) if len(w) > 2][:4]
    from .words import joined
    return [x for x in (*out, f"Nothing here depends on {joined([chr(0x201c) + w + chr(0x201d) for w in words])}, so {'that was' if len(words) == 1 else 'those were'} left out." if words else "") if x]


FILLER = r"\bc[\s-]+clamps?\b|\bspur\b|\b(?:please|hello|hi|thanks|made|make|makes|design|designs|build|builds|create|something|able|must|needs?|needed|its|it's|i'm|am|they|them|where|what|how|who|inside|outside|long|wide|deep|tall|high|thick|big|large|small|size|sized|sizes|full|fully|flat|plates?|ends?|load|loads|loaded|force|weight|carry|carries|carrying|carried|supports?|holds?|lasts?|least|most|under|over|above|below|each|other|apart|away|center|centre|middle|between|along|across|direction|axis|axes|running|runs?|run|turns?|turning|turned|spins?|spinning|hand|hands|handle|body|form|power|powered|driven|drives?|motor|screw|screws|machine|mechanical|metric|standard|simple|single|double|pair|pairs|set|two|three|one|hours?|minutes?|seconds?|continuous|continuously|day|year|use|uses|used|using|work|works|working|max|maximum|min|minimum|up|down|speed|fast|length|width|height|depth|diameter|dia|radius|inner|outer|internal|external|gauge|margin|safety|factor|times|ratio|reduction|teeth|tooth|steps?|resolution|moves?|moving|moved|lifts?|lifting|lifted|raises?|raising|push(?:es|ing)?|pulls?|pulling|squeez(?:e|es|ing)|clamps?|clamping|opens?|opening|reach(?:es|ing)?|fits?|fitting|fitted|acts?|acting|applied|radial|axial|transmits?|transmitting|oiled|greased|dry|lubricated|round|hole|rod|tube|pipe|vessel|pressure|water|air|gas|oil|cap|caps|bolted|bolts?|shaft|hub|key|keyway|bearings?|gears?|gear|pinion|wheel|spring|compression|coil|compress(?:ed|es)?|deflection|travel|stroke|stage|table|jack|torque|tightened|tighten|tightening|position|positioning)\b"


# ---------------------------------------------------------------- a change to a part that is already open
GROW = r"more|longer|wider|deeper|taller|higher|larger|bigger|faster|stronger|sturdier|tougher|harder|heavier|thicker|further|greater"
SHRINK = r"less|shorter|narrower|shallower|lower|smaller|slower|weaker|softer|lighter|thinner|closer|fewer"
SAID = {  # a word of comparison -> the input it is about, when no other word says
    "clamp": {"wider|narrower|larger|bigger|smaller|taller|higher": "opening_mm", "deeper|shallower|longer|shorter|further": "throat_mm", "strong|stronger|sturdier|tougher|weaker|lighter": "n_frame", "harder|softer": "force_n"},
    "stage": {"faster|slower": "max_speed_mm_s", "heavier|lighter": "payload_kg", "strong|stronger|weaker": "required_margin"}, "spring": {"stronger|weaker|harder|softer": "force_n", "wider|narrower": "max_od_mm"}, "shaft_bearing": {"longer|shorter|further|closer": "span_mm", "faster|slower": "rpm"},
    "screw_jack": {"longer|shorter|higher|taller|further": "stroke_mm", "faster|slower": "speed_mm_s", "heavier|lighter": "load_n", "strong|stronger|sturdier|tougher|weaker": "strength_factor"}, "spur_gear": {"faster|slower": "pinion_rpm", "strong|stronger|sturdier|tougher|weaker|lighter": "design_factor"},
    "pressure_vessel": {"longer|shorter": "length_mm", "wider|narrower|larger|bigger|smaller": "inner_diameter_mm", "higher|lower": "pressure_mpa", "strong|stronger|sturdier|tougher|weaker|lighter": "yield_factor"}, "shaft_key": {"strong|stronger|sturdier|tougher|weaker|lighter": "safety_factor", "longer|shorter": "hub_length_mm"},
    "vest": {"longer|shorter": "length_mm", "deeper|shallower": "neck_drop_mm", "looser|roomier|wider": "ease_mm", "tighter|slimmer|narrower": "ease_mm"}, "skirt": {"longer|shorter": "length_mm", "looser|roomier|wider": "ease_mm", "tighter|slimmer|narrower": "ease_mm"}}
HOW = {"a (?:little )?bit|a little|slightly|somewhat|a touch|a tad": 0, "much|far|a lot|way|a great deal|considerably": 2}          # how much, when no number says
BY = ((1.1, 1.25, 1.5), (1.25, 1.5, 2.0))          # a size or a load; a safety margin
PLAIN = set("""a an the it its it's this that these those to of in by for with and or but then also make made making be is are was should can could would will you please i i'd i'll we want need like me my our us have has give gives set change let get put use using go up down out so if at from on off as into than now just same only instead rather
    about around maybe perhaps bit little much lot far way slightly somewhat very too touch tad great deal considerably part piece thing one some all any new value number size sizes there here when while which what ok okay yes no not do does don't keep leave stay still again next try bring take turn turned add build built design called each both per
    increase raise extend lengthen widen deepen open reduce lower decrease shorten cut drop more less hold held holding fix fixed unfix mm cm inch inches lock locked unlock let's made from material version another different""".split())
TIMES = {"double": 2.0, "twice": 2.0, "triple": 3.0, "halve": 0.5, "half": 0.5}
PARTS = {"clamp": {"a_mm": r"frame(?: width)?|spine|arms?", "t_mm": r"plate(?: thickness)?"}}          # sizes the generator picks, which a person may hold


def held_now(job):
    from .words import held_sizes
    return [h["key"] for h in held_sizes(job)]


def _held(t, verb):
    """"make the frame 30 mm wide", "plate 10 mm thick", "let go of the frame width" -> ({key: [v, v] or None}, the text without it)"""
    out = {}
    for k, name in PARTS.get(verb, {}).items():
        m = re.search(rf"\b(?:let go of|release|free|stop holding|unlock|unfix)\s+(?:the\s+)?(?:{name})\b(?: width| thickness)?", t)
        if m:
            out[k], t = None, t[:m.start()] + " ; " + t[m.end():]
            continue
        m = re.search(rf"\b(?:{name})\b(?:\s+(?:is|to|be|at|of|width|thickness|held|fixed|locked))*\s+(\d+(?:\.\d+)?\s*[a-z\"]*)(?:\s+(?:wide|thick))?|(\d+(?:\.\d+)?\s*[a-z\"]*)\s+(?:wide |thick )?(?:{name})\b", t)
        q = m and next((q for q in _numbers(" " + (m[1] or m[2]) + " ") if q["kind"] in ("length", "bare")), None)
        if q and q["v"] > 0:
            v = round(q["v"] * 2) / 2
            v = int(v) if v == int(v) else v          # held sizes move in half millimetres
            out[k], t = [v, v], t[:m.start()] + " ; " + t[m.end():]
    return out, t


def by_label(t, ins, units=None):
    """a value called by the very name the window gives it: "motor margin 1.9x", "extra width at the hem 22 cm". Those words are the window's own, so they are always understood.
    -> ({key: (value in the input's unit, the unit it was typed in or None)}, the text without them)"""
    out, names = {}, []
    for i in ins:
        if i["type"] == "number" or i.get("number"):
            whole = re.sub(r"\s+", " ", i["label"].lower().replace("\u2019", "'"))
            names += [(whole, i), (whole.split(",")[0], i)]
    for name, i in sorted(names, key=lambda q: -len(q[0])):          # the longest first, so that "wall thickness" is not read as the thickness
        if i["key"] in out:
            continue
        m = re.search(rf"(?<![\w-])(?:the\s+|its\s+)?{re.escape(name)}(?:\s*(?:=|:|\b(?:is|to|of|at|be|should be|must be)\b))*\s+(?=\d|\.\d)", t)
        q = m and next((q for q in _numbers(t[m.end():] + " ") if q["at"] == 0), None)
        if not q or q.get("pair") or re.match(rf"\s*(?:{GROW}|{SHRINK}|%|percent|to\s*\d|x\s*\d|by\s*\d)", t[m.end() + q["end"]:]):
            continue
        reads = READS.get(i["unit"], {})
        if q["kind"] != "bare" and q["kind"] not in reads:
            continue
        own = U.pick(units, i["unit"], i["key"]) if units is not None else None
        v = q["v"] * (reads[q["kind"]][0] if q["kind"] != "bare" else U.SCALE.get(i["unit"], {}).get(own, 1))
        typed = U.named(i["unit"], q["f"] * reads[q["kind"]][0]) if q.get("f") and q["kind"] != "bare" else None
        end = m.end() + q["end"]
        end += re.match(r"(?:\s*(?:x|times)\b)?", t[end:]).end() if i["unit"] == "x" else 0
        out[i["key"]], t = (round(v, 4), typed), t[:m.start()] + " ; " + t[end:]
    return out, t


def _new_request(t, verb):
    """True when the text asks for a part of its own ("a clamp that opens 90 mm"), not a change to the open one ("make the clamp open 90 mm")"""
    from .garment_cues import NOUN
    other = next((v for v, n in NOUN.items() if re.search(rf"\b(?:{n})\b", t)), None) or _noun(t)
    if other and other != verb:
        return not re.search(r"^\s*(?:make|set|change|use|try|increase|reduce|lower|raise|put)\b.*\b(?:it|this|its|the)\b", t)
    names = NOUN.get(verb) or "|".join(re.escape(n).replace(r"\ ", r"[\s-]+") for n in CATALOG[verb]["noun"])
    return bool(other) and bool(re.search(rf"\b(?:an?|another|new)\s+(?:[\w-]+\s+){{0,3}}?(?:{names})\b|^\s*(?:{names})\b", t))


def edit(text, verb, job, units=None, drawn=None):
    """a follow-up on an open part -> {"edit": True, "verb", "module", "set": {key: value, or null to let go of a held size}, "job": the whole new job, "changes" (words.changes),
    "understood": a sentence, "assumed", "missing", "unread", "refused"}; None when the text asks for another part. Words of comparison count from what the
    part is now: "20 mm deeper", "twice the force", "10% faster". A number that could be two different sizes is left unread, not guessed. `units`: the run's own
    (units.of_run); `units` in the answer are those of the numbers in this text. `offers`: ways on when it is refused, [{"text", "set"}]."""
    from . import words
    t = _clean(text)
    if verb == "make":
        from . import make_spec
        return make_spec.edit(text, job, units, drawn)
    if not t.strip() or verb not in CATALOG:
        return None
    called, t = by_label(t, CATALOG[verb]["inputs"], units if units or CATALOG[verb]["module"] != "garment" else words.length_unit(verb, text))
    if (not called or re.search(r"[a-z]{3,}", t)) and _new_request(t, verb):
        return None
    spec = {i["key"]: i for i in CATALOG[verb]["inputs"]}
    now = {k: job.get(k, i["default"]) for k, i in spec.items()}
    put, missing, notes, unread, typed, lower = {}, [], {}, [], {k: u for k, (_, u) in called.items() if u}, ""
    held, t = _held(t, verb)
    put.update(held)
    put.update({k: v for k, (v, _) in called.items()})
    m = (words.MARGIN.get(verb) in spec) and re.search(r"\b(?:safety|margin|factor)(?:\s+(?:margin|factor|of|safety|to|at|is))*\s+(\d+(?:\.\d+)?)(?:\s*(?:x|times))?(?![\w.]*\d)|(?<![\w.])(\d+(?:\.\d+)?)\s*(?:x|times)?\s+(?:safety(?:\s+(?:margin|factor))?|margin|factor of safety)\b", t)
    if m:          # the number of times over, said by its name
        put[words.MARGIN[verb]], t = float(m[1] or m[2]), t[:m.start()] + " ; " + t[m.end():]

    t = re.sub(rf"\b({GROW}|{SHRINK}|looser|roomier|tighter|slimmer)\s+by\s+(\d[^,;]*?)(?=\s*(?:$|[,;]|\.\s|\b(?:and|then|but)\b))", r"\2 \1", t)          # "deeper by 10 mm" is "10 mm deeper"

    def key_near(at, end, kinds=None):
        """the input named closest to a place in the text"""
        q, best = {"at": at, "end": end}, None
        for k in CUE_RX.get(verb, {}):
            c = _cost(t, verb, k, q) if kinds is None or kinds & set(READS.get(spec[k]["unit"], {})) else None
            if c is not None and (best is None or c < best[0]):
                best = c, k
        return best[1] if best else None

    def compared(near):
        return next((k for rx, k in SAID.get(verb, {}).items() if re.search(rf"\b(?:{rx})\b", near)), None)
    for m in list(re.finditer(r"\b(double|twice|triple|halve|half)\b|(?<![\w.])(\d+(?:\.\d+)?)\s*(?:%|percent)\s*(" + GROW + "|" + SHRINK + r"|looser|tighter)", t)):
        k = compared(m[0]) or (compared(re.match(r"(?:\s+\w+){0,2}", t[m.end():])[0]) if m[1] else None) or key_near(m.start(), m.end()) or compared(t[m.end():m.end() + 20])
        if not k and m[3] == "lighter" or k and re.fullmatch("lighter|weaker", m[3] or ""):          # a share off the weight: there is no such dial, and it never comes off the margin
            k = words.MARGIN.get(verb) if words.MARGIN.get(verb) in spec else k
        if k and isinstance(now.get(k), (int, float)):
            f = TIMES[m[1]] if m[1] else 1 + float(m[2]) / 100 * (-1 if re.fullmatch(SHRINK + "|tighter", m[3]) else 1)
            t = t[:m.start()] + " " * (m.end() - m.start()) + t[m.end():]
            if spec[k]["unit"] == "x" and f < 1:          # never less safety by the way: that has to be asked for by its number
                lower = m[3] or "lower"
                continue
            put[k] = now[k] * f
    if CATALOG[verb]["module"] == "garment":
        from .garment_cues import parse as garment
        step = re.search(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(mm|cm|in(?:ch(?:es)?)?|\")?\s*(longer|shorter|looser|roomier|wider|tighter|slimmer|narrower|deeper|shallower)", t)
        k = compared(step[3]) if step else None
        if k:
            put[k] = now[k] + (-1 if re.fullmatch("shorter|tighter|slimmer|narrower|shallower", step[3]) else 1) * float(step[1]) * {"m": 1.0, "i": 25.4, '"': 25.4}.get((step[2] or "cm")[0], 10.0)
            t = t[:step.start()] + " ; " + t[step.end():]
        g = garment(t, verb)
        put.update(g["job"])
        if "material" in put and not put.get("colour") and not job.get("colour"):          # another cloth, the same colour: left alone, each cloth has a default of its own
            put["colour"] = "navy" if job.get("material") == "twill" else "black"
        notes, unread = {a["key"]: a["why"] for a in g["assumed"] if a["key"] in g["job"]}, g["unread"]
    else:
        qs = _numbers(t)
        steps = []
        for q in list(qs):          # "20 mm deeper", "increase the throat by 20 mm"
            after = re.match(rf"\s*({GROW}|{SHRINK})\b", t[q["end"]:])
            by = re.search(rf"\b(increase|raise|extend|lengthen|widen|deepen|open(?:\s+it)?\s+up|reduce|lower|decrease|shorten|cut|drop)\b[^,;]*\bby\s*$", t[:q["at"]])
            if after or by:
                sign = -1 if (re.fullmatch(SHRINK, after[1]) if after else by[1] in ("reduce", "lower", "decrease", "shorten", "cut", "drop")) else 1
                near = key_near(q["at"], q["end"], {q["kind"]} if q["kind"] != "bare" else None) if not after or re.fullmatch("more|less|fewer|greater|higher|lower|larger|smaller", after[1]) else None
                k = near or (compared(after[1]) if after else None)
                if k and q["kind"] != "bare" and q["kind"] not in READS.get(spec[k]["unit"], {}):          # "stronger by 500 N": a force, whatever "stronger" usually moves
                    k = None
                k = k or next((k for k, i in spec.items() if q["kind"] in READS.get(i["unit"], {})), None)
                if k and (q["kind"] in READS.get(spec[k]["unit"], {}) or q["kind"] == "bare"):
                    steps.append((k, sign * q["v"] * READS[spec[k]["unit"]].get(q["kind"], (1, None))[0]))
                    qs.remove(q)
        got = _assign(t, verb, qs)
        kinds = {k: sum(READS.get(i["unit"]) is READS.get(spec[k]["unit"]) for i in CATALOG[verb]["inputs"] if i["type"] == "number") for k in got}
        got = {k: q for k, q in got.items() if k not in q.get("guess", ()) or kinds[k] == 1}
        _derive(t, verb, qs, got, notes)
        for k, q in got.items():
            put[k] = round(q["v"] * READS[spec[k]["unit"]].get(q["kind"], (1, None))[0], 4)
        for k, by in steps:
            put[k] = now[k] + by
        typed.update(U.read(got, CATALOG[verb]["inputs"], READS))
        unread = [q["text"] for q in qs if not any(q["at"] == g["at"] for g in got.values())]
        chosen, missing = _choose(t, verb)
        put.update(chosen)
    left = t if CATALOG[verb]["module"] == "garment" else re.sub(r"(?<![\w.])-?\d[\d./]*\s*(?:" + "|".join({f"(?:{rx.pattern})" for rx, _, _ in UNITS}) + ")?", lambda m: " ; " if m[0].strip() else m[0], t)
    used = set(put)
    left, sized = _bare(left, verb, spec, now, used, key_near, compared, re.search(r"\d", t))
    kept = sized.pop("refused", "") or (_no_less(lower, verb, spec[words.MARGIN[verb]], now) if lower and verb in words.MARGIN else "")
    ask = sized.pop("ask", None)
    if ask and not put and len(sized) == 1 and not kept and not unread:
        return how_much(verb, CATALOG[verb]["module"], job, ask, now[ask], spec[ask]["max"])
    metal = only_in(_clean(text), verb, True)
    if kept and held_now(job) and not put:          # a size someone fixed is the one thing that can keep it heavier than it needs to be
        put.update(dict.fromkeys(held_now(job)))
        kept = ""
    for k, (v, why) in sized.items():
        put[k], notes[k] = v, why
    unread += _leftover(left, verb, spec)
    unit = words.length_unit(verb, text) if CATALOG[verb]["module"] == "garment" else U.Units({**(units.keys if units else {}), **typed}, CATALOG[verb]["inputs"]) if units or typed else None
    for k in list(put):
        i, v = spec.get(k), put[k]
        if i and i["type"] == "number":
            v = round(v, 4)
            if not i["min"] <= v <= i["max"]:
                missing.append({"key": k, "question": _question(i, round(v, 4), unit), "min": i["min"], "max": i["max"]})
                del put[k]
            else:
                put[k] = int(v) if v == int(v) else v
    new = {k: v for k, v in {**job, **put}.items() if v is not None}
    diff = words.changes(verb, job, new, unit)
    same = [words.low(spec[k]["label"]) for k in put if k in spec and now[k] == put[k]]
    said = words.joined(words.texts(diff)) + "." if diff else f"The {words.joined(same)} {'is' if len(same) == 1 else 'are'} already that." if same else ""
    if metal:
        unread = [u for u in unread if u not in metal]
    why = metal if metal and not said and not missing else kept if kept and not said and not missing else None if said or missing else "I don't see a change to this part in that. Name a size and its new value, like " + _like(verb, now, unit) + "."
    return {"edit": True, "verb": verb, "module": CATALOG[verb]["module"], "set": put, "job": new, "changes": diff, "understood": said, "assumed": [{"key": k, "value": put[k], "why": w} for k, w in notes.items() if k in put], "missing": missing, "unread": unread, "unread_say": " ".join(x for x in (metal if said else "", kept[kept.rfind("The ") :] if said and kept else "", _unread_say(unread)) if x), "refused": why,
            "units": typed, "offers": offers(verb, job, units) if why and why == kept else []}


def _no_less(word, verb, i, now):
    """what "lighter" and "weaker" get instead of a smaller safety margin"""
    from .words import joined, low
    names = {q["key"]: low(q["label"]).split(",")[0] for q in CATALOG[verb]["inputs"]}
    ask = [names[k] for k in LESS.get(verb, ()) if k in names]
    metal = next((k for k in ("frame_material", "material") if k in names), None)
    other = " or make it from aluminium" if metal and now.get(metal) != "6061_T6" else ""
    keep = f"The {low(i['label'])} stays at {now[i['key']]:g} times."
    if word in ("weaker", "lower"):
        return f"{keep} To change it, say the number you want."
    return f"It's already the lightest that holds what you asked for. To go lighter, ask for a smaller {joined(ask)}{other}. {keep}".replace(" and ", " or ", 1)


def how_much(verb, module, job, k, was, most):
    """the answer to "stronger" alone: three margins to pick from, none of them guessed: 2.5, 3 and 4 where it is 2"""
    from .words import num
    steps = sorted({min(most, math.ceil(was * f * 2 - 1e-9) / 2) for f in BY[True]})
    steps = [int(v) if v == int(v) else v for v in steps if v > was]
    return {"edit": True, "verb": verb, "module": module, "set": {}, "job": {q: v for q, v in job.items() if v is not None}, "changes": [], "understood": "", "assumed": [], "missing": [], "unread": [], "unread_say": "", "units": {},
            "refused": f"How much stronger? It's built to hold {num(was)} times its load now." if steps else f"It's already built to hold {num(was)} times its load, the most there is here.", "offers": [{"text": f"{num(v)} times", "set": {k: v}} for v in steps]}


def offers(verb, job, units=None):
    """what would make a part lighter, each about a tenth off something that was asked for, or a lighter metal: [{"text", "set"}], for a person to pick from"""
    from . import words
    out, spec = [], {i["key"]: i for i in CATALOG[verb]["inputs"]}
    metal = next((k for k in ("frame_material", "material") if k in spec), None)
    if metal and job.get(metal, spec[metal]["default"]) != "6061_T6" and any(c["value"] == "6061_T6" for c in spec[metal]["choices"]):
        out.append({metal: "6061_T6"})
    for k in LESS.get(verb, ()):
        i, v = spec[k], job.get(k, spec[k]["default"])
        out.append({k: U.round_to(v * 0.9, i, U.pick(units, i["unit"], k), down=True)})
    return [{"text": words.label(words.changes(verb, job, {**job, **s}, units)), "set": s} for s in out if all(s[k] != job.get(k) for k in s)][:3]


LESS = {"clamp": ("throat_mm", "opening_mm", "force_n"), "spur_gear": ("torque_nm",), "pressure_vessel": ("inner_diameter_mm", "pressure_mpa"), "shaft_key": ("torque_nm",), "screw_jack": ("load_n",), "stage": ("payload_kg",)}


def _bare(left, verb, spec, now, used, key_near, compared, numbers):
    """"a bit stronger", "much longer", "a wider opening": a comparison without a number moves its input by a stated amount; -> (the text that is left, {key: (value, why)})"""
    out = {}
    for m in list(re.finditer(rf"\b(?:({'|'.join(HOW)})\s+)?({GROW}|{SHRINK}|looser|roomier|tighter|slimmer)\b", left)):
        word, here = m[2], re.split(r"[,;.]|\band\b|\bbut\b", left[m.end():])[0][:30]
        vague = re.fullmatch("more|less|fewer|greater|higher|lower|larger|smaller|bigger", word)
        near = key_near(m.start(), m.end()) if vague or re.match(r"\s+[a-z]", here) else None
        k = (near or compared(word)) if vague else (compared(word) or near)
        blank = left[:m.start()] + " " * (m.end() - m.start()) + left[m.end():]
        if re.search(r";\s*$", left[:m.start()]):          # right after a number that has been read: "stronger by 500 N"
            left = blank
            continue
        if not k or not isinstance(now.get(k), (int, float)) or spec[k]["type"] != "number":
            continue
        if k in used:          # its number has been read already ("20 mm deeper")
            left = blank
            continue
        i, was, margin = spec[k], now[k], spec[k]["unit"] == "x"
        f = BY[margin][next((n for rx, n in HOW.items() if m[1] and re.fullmatch(rx, m[1])), 1)]
        down = bool(re.fullmatch(SHRINK + "|tighter|slimmer", word))
        if margin and down:          # a looser word never buys less safety: that has to be asked for by its number
            left = blank
            out["refused"] = _no_less(word, verb, i, now)
            continue
        floor = i["min"]
        step = 0.5 if margin else i["step"]
        to = min(i["max"], max(floor, round(was * (1 / f if down else f) / step) * step))
        to = round(to, 4)
        if to == was:
            continue
        left = blank
        used.add(k)
        out[k] = to, "no number in the text, so this is a guess to start from"
        if margin and not m[1]:          # how much stronger is the person's to say
            out["ask"] = k
    return left, out


def _leftover(left, verb, spec):
    """the words of a change that nothing here read, joined where they stood together: ["nicer", "in red"] says more than silence"""
    from .garment_cues import KNOWN
    garment = CATALOG[verb]["module"] == "garment"
    known = [rx.pattern for rows in CUE_RX.get(verb, {}).values() for rx, _, _ in rows] + ([KNOWN] if garment else [rx for rx, _ in MATERIALS] + [NO_MATERIAL] * ("material" in " ".join(spec)))
    known += [rx for (v, _), rows in CHOICES.items() if v == verb for rx, _ in rows] + [r"\b(?:" + "|".join(re.escape(n) for n in CATALOG[verb]["noun"]) + r")s?\b"] + [rf"\b(?:{n})\b" for n in PARTS.get(verb, {}).values()]
    for rx in known:
        left = re.sub(rx, lambda m: " " * len(m[0]), left)
    left = re.sub(r"\b(?:double|twice|triple|halve|half|times|percent|wide|thick|deep|long|tall|high|strong|amount)\b", lambda m: " " * len(m[0]), left)
    out = []
    for run in re.findall(r"[a-z][a-z'-]*(?: [a-z][a-z'-]*)*", left):
        w = run.split(" ")
        while w and (w[0] in PLAIN or len(w[0]) == 1):
            w.pop(0)
        while w and (w[-1] in PLAIN or len(w[-1]) == 1):
            w.pop()
        if w:
            out.append(" ".join(w))
    return out


def _unread_say(unread):
    """what was not understood, said out loud; "" when everything was"""
    from .words import joined
    said = joined(["\u201c" + u + "\u201d" for u in unread])
    return f"I didn't understand {said}, so {'that' if len(unread) == 1 else 'they'} changed nothing." if unread else ""


# ---------------------------------------------------------------- one field
_OPS = re.compile(r"\s*([-+*/()])")


def value(verb, key, text, unit=None, given=None):
    """what someone typed into one value: a number, a sum, and any unit that fits: "4 in", "80 + 15", "3/4 in", "2 * 40", "2 kN" -> {"value" (in the input's own unit), "error"}.
    `unit`: the length unit a bare number is in, when that is not millimetres (garments). `given`: the input itself, {label, unit, default}, for a made part, whose inputs are its own."""
    i = next((i for i in CATALOG[verb]["inputs"] if i["key"] == key and i["type"] == "number"), None)
    if verb == "make" and given and isinstance(given.get("default"), (int, float)):
        i = {"key": key, "label": str(given.get("label") or "value")[:80], "unit": str(given.get("unit") or "")[:8], "default": given["default"]}
    if not i:
        return {"value": None, "error": "That isn't a number here."}
    from .words import MM_IN, low
    reads, t, base = READS.get(i["unit"], {}), _clean(text).strip(), MM_IN.get(unit, 1.0) if i["unit"] == "mm" else 1.0
    bad = {"value": None, "error": f"I can't read that as {'an' if re.match('[aeiou]', low(i['label'])) else 'a'} {low(i['label'])}. Try {_say(i['default'] / base, unit if i['unit'] == 'mm' and unit else i['unit'])}."}
    toks, at, kinds = [], 0, []
    while at < len(t):
        m = NUM.match(t[at:]) if t[at].isdigit() or t[at] == "." else None
        if m:
            v = float(m["x"].replace(",", ".")) if m["x"] else int(m["whole"] or 0) + int(m["n"] or m["n2"]) / (int(m["d"] or m["d2"]) or math.nan)
            v, at = v * (1000 if m["k"] else 1), at + m.end()
            gap, mine = re.match(r"\s*", t[at:]).end(), False
            for rx, kind, f in UNITS:
                u = rx.match(t, at + gap)
                if u:
                    if kind not in reads:
                        return bad
                    v, at, mine = v * f * reads[kind][0], u.end(), True
                    kinds.append(f * reads[kind][0])
                    break
            toks.append((v, mine))
            continue
        m = _OPS.match(t, at)
        if m:
            toks.append(m[1])
            at = m.end()
        elif t[at] == "x" and toks:
            toks.append("*")
            at += 1
        elif t[at].isspace():
            at += 1
        elif i["unit"] == ": 1" and re.match(r"(?:to|:)\s*1$", t[at:]):
            break
        else:
            return bad
    each = kinds[-1] if kinds else base          # "3 + 1 in": a bare number beside a unit is in that unit

    def fit(a, b):
        return (a[0] if a[1] else a[0] * each), (b[0] if b[1] else b[0] * each)

    def total(n):
        a, n = product(n)
        while n < len(toks) and toks[n] in ("+", "-"):
            b, m2 = product(n + 1)
            x, y = fit(a, b) if a[1] or b[1] else (a[0], b[0])
            a, n = (x + y if toks[n] == "+" else x - y, a[1] or b[1]), m2
        return a, n

    def product(n):
        a, n = atom(n)
        while n < len(toks) and toks[n] in ("*", "/"):
            b, m2 = atom(n + 1)
            if a[1] and b[1] or (toks[n] == "/" and b[1]):
                raise ValueError("two sizes multiplied")
            a, n = (a[0] * b[0] if toks[n] == "*" else a[0] / b[0], a[1] or b[1]), m2
        return a, n

    def atom(n):
        if toks[n] == "(":
            a, n = total(n + 1)
            if toks[n] != ")":
                raise ValueError("a bracket is open")
            return a, n + 1
        if toks[n] == "-":
            a, n = atom(n + 1)
            return (-a[0], a[1]), n
        if isinstance(toks[n], str):
            raise ValueError("an operator without a number")
        return toks[n], n + 1
    try:
        (v, mine), n = total(0)
        if n != len(toks):
            return bad
    except (ValueError, IndexError, ZeroDivisionError, RecursionError):
        return bad
    v = round(v if mine else v * each, 4)
    if not math.isfinite(v):
        return bad
    if not i["min"] <= v <= i["max"]:
        if v == 0 and i.get("zero"):
            return {"value": 0, "error": None}
        return {"value": None, "error": _question(i, v, unit if i["unit"] == "mm" else None).split(", and the text")[0] + "."}
    return {"value": int(v) if v == int(v) else v, "error": None}


def _like(verb, now, unit=None):
    """a change that would be read, in round numbers of the units this part is shown in"""
    i = next(i for i in CATALOG[verb]["inputs"] if i["required"])
    from .words import value_of
    return f"\u201c{i['label'].split(',')[0].lower()} {value_of(i, U.round_to(now[i['key']] * 1.1, i, U.pick(unit, i['unit'], i['key'])), unit)}\u201d"
