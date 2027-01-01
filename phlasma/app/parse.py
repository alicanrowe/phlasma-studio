"""Request text -> a job, with what was assumed and what is missing. No language model: a fixed vocabulary of nouns, units and cue words.

phlasma.request.parse (the request module) is used when it is installed and names a verb the window has; otherwise the adapter here answers, with the
same shape: {"verb", "module", "job", "assumed": [{"key", "value", "why"}], "missing": [{"key", "question"}], "refused": null | reason}, plus
"unread": the numbers in the text that no input took. A key can be in both `job` and `assumed`: the job holds the value, `assumed` says how it was read.

How a number finds its input: its unit says what it can be (a length, a force, ...), the cue words beside it say which one. A cue that leads
("opens 80 mm") looks forward, a cue that trails ("80 mm throat") looks back, and a comma, an `and` or another number between them costs extra. The
cheapest assignment over all numbers and inputs of a kind wins, so one number never takes the input that fits its neighbour better."""
import math
import re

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
NO_MATERIAL = r"\b(brass|bronze|titanium|plastic|nylon|pla|abs|petg|wood(?:en)?|oak|plywood|cast iron|iron|copper|carbon fib(?:er|re)|acrylic|delrin|acetal|7075|2024|316|4140|magnesium)\b"
CHOICES = {("spring", "end_support"): [(r"free end|end free|one free", "free_flat"), (r"pivot", "pivot_flat"), (r"flat plates|flat ends|both (?:ends )?flat", "flat_flat")],
           ("screw_jack", "end_condition"): [(r"cantilever|fixed[\s,-]+(?:and[\s]+)?free|fixed at one end and free|free (?:end|at the other)", "fixed_free"), (r"fixed[\s,-]+(?:and\s+)?pinned|fixed at one end and pinned", "fixed_pinned"), (r"pinned", "pinned")],
           ("screw_jack", "lubrication"): [(r"\bdry\b|unlubricated|not? (?:oil|grease|lubric)\w*|without (?:oil|grease|lubric)\w*", "dry"), (r"\boiled\b|\bgreased\b|\blubricated\b", "oiled")]}
SMALL = dict(zip("one two three four five six seven eight nine ten eleven twelve".split(), range(1, 13)))
NUM = re.compile(r"(?<![\w.,/])(?P<sign>-\s?)?(?:(?P<whole>\d+)[\s-]+(?P<n>\d+)\s?/\s?(?P<d>\d+)|(?P<n2>\d+)\s?/\s?(?P<d2>\d+)|(?P<x>\d+(?:[.,]\d+)?(?:e[+-]?\d+)?)\s?(?P<k>k(?=\s*(?:hours?|hrs?|h|rpm)\b)|k(?=\s|$))?)")


def parse(text):
    """a garment when one is named; then the request module's answer when it has one the window can use, else the adapter's"""
    from .garment_cues import parse as garment
    g = garment(text)
    if g:
        return g
    try:
        from ..request.parse import parse as real
        r = real(text)
        if isinstance(r, dict) and isinstance(r.get("job"), dict) and (r.get("verb") in CATALOG or (r.get("refused") and not r.get("verb"))):
            return r
    except Exception:  # noqa: BLE001 - not installed, or it failed: the adapter still answers
        pass
    return adapter(text)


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
                q.update(v=v * f, kind=kind, end=u.end(), text=t[m.start():u.end()].strip())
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
                a.update(v=a["v"] * unit, kind=b["kind"], text=a["text"] + " " + b["text"].lstrip("-0123456789./ "))
            if link not in ("x", "by", "*", "or"):                                  # a range: the larger end is the one the part must reach
                b["range"], a["skip"] = True, True
                b["v"] = max(a["v"], abs(b["v"]) if link == "-" else b["v"])
                b["lead"] = a["at"]
    return [q for q in out if not q.get("skip")]


def _noun(t):
    """the thing asked for: the first thing named that is not inside "for a ...", "on a ...", with anything right after "need a" or "make me a" first"""
    hits = []
    for v, c in CATALOG.items():
        for n in c["noun"]:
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


def _question(inp, got=None):
    if inp["type"] == "choice":
        return f"{inp['label']}: I don't have {got}. Should it be " + " or ".join(c["label"] for c in inp["choices"]) + "?"
    return f"{inp['label']} can be {_say(inp['min'], '')} to {_say(inp['max'], inp['unit'])}, and the text says {_say(got, inp['unit'])}. What should it be?"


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
        v = next((v for rx, v in pats if v in opts and re.search(rx, t)), None)
        other = re.search(NO_MATERIAL, t) if pats is MATERIALS else None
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
            missing.append({"key": k, "question": _question(inp, v)})
            notes.pop(k, None)
            continue
        job[k] = int(v) if v == int(v) else v
    chosen, asks = _choose(t, verb)
    job.update(chosen)
    missing += asks
    ask = {m["key"] for m in missing}
    assumed = [{"key": k, "value": job[k], "why": w} for k, w in notes.items() if k in job]
    assumed += [{"key": i["key"], "value": i["default"], "why": "not in the request; a common starting value"} for i in spec["inputs"] if i["required"] and i["key"] not in job and i["key"] not in ask]
    unread = [q["text"] for q in qs if not any(q["at"] == g["at"] for g in got.values())]
    return {"verb": verb, "module": spec["module"], "job": job, "assumed": assumed, "missing": missing, "unread": unread, "refused": None}


# ---------------------------------------------------------------- a change to a part that is already open
GROW = r"more|longer|wider|deeper|taller|higher|larger|bigger|faster|stronger|harder|heavier|thicker|further|greater"
SHRINK = r"less|shorter|narrower|shallower|lower|smaller|slower|weaker|softer|lighter|thinner|closer|fewer"
SAID = {  # a word of comparison -> the input it is about, when no other word says
    "clamp": {"wider|narrower|larger|bigger|smaller|taller|higher": "opening_mm", "deeper|shallower|longer|shorter|further": "throat_mm", "stronger|weaker|harder|softer": "force_n"},
    "stage": {"faster|slower": "max_speed_mm_s", "heavier|lighter": "payload_kg"}, "spring": {"stronger|weaker|harder|softer": "force_n", "wider|narrower": "max_od_mm"}, "shaft_bearing": {"longer|shorter|further|closer": "span_mm", "faster|slower": "rpm"},
    "screw_jack": {"longer|shorter|higher|taller|further": "stroke_mm", "faster|slower": "speed_mm_s", "heavier|stronger|lighter": "load_n"}, "spur_gear": {"faster|slower": "pinion_rpm", "stronger|weaker": "torque_nm"},
    "pressure_vessel": {"longer|shorter": "length_mm", "wider|narrower|larger|bigger|smaller": "inner_diameter_mm", "higher|lower": "pressure_mpa"}, "shaft_key": {"stronger|weaker": "torque_nm", "longer|shorter": "hub_length_mm"},
    "vest": {"longer|shorter": "length_mm", "deeper|shallower": "neck_drop_mm", "looser|roomier|wider": "ease_mm", "tighter|slimmer|narrower": "ease_mm"}, "skirt": {"longer|shorter": "length_mm", "looser|roomier|wider": "ease_mm", "tighter|slimmer|narrower": "ease_mm"}}
TIMES = {"double": 2.0, "twice": 2.0, "triple": 3.0, "halve": 0.5, "half": 0.5}
PARTS = {"clamp": {"a_mm": r"frame(?: width)?|spine|arms?", "t_mm": r"plate(?: thickness)?"}}          # sizes the generator picks, which a person may hold


def _held(t, verb):
    """"make the frame 30 mm wide", "plate 10 mm thick", "let go of the frame width" -> ({key: [v, v] or None}, the text without it)"""
    out = {}
    for k, name in PARTS.get(verb, {}).items():
        m = re.search(rf"\b(?:let go of|release|free|stop holding|unlock)\s+(?:the\s+)?(?:{name})\b(?: width| thickness)?", t)
        if m:
            out[k], t = None, t[:m.start()] + " ; " + t[m.end():]
            continue
        m = re.search(rf"\b(?:{name})\b(?:\s+(?:is|to|be|at|of|width|thickness|held))*\s+(\d+(?:\.\d+)?\s*[a-z\"]*)(?:\s+(?:wide|thick))?|(\d+(?:\.\d+)?\s*[a-z\"]*)\s+(?:wide |thick )?(?:{name})\b", t)
        q = m and next((q for q in _numbers(" " + (m[1] or m[2]) + " ") if q["kind"] in ("length", "bare")), None)
        if q and q["v"] > 0:
            v = round(q["v"] * 2) / 2
            v = int(v) if v == int(v) else v          # held sizes move in half millimetres
            out[k], t = [v, v], t[:m.start()] + " ; " + t[m.end():]
    return out, t


def _new_request(t, verb):
    """True when the text asks for a part of its own ("a clamp that opens 90 mm"), not a change to the open one ("make the clamp open 90 mm")"""
    from .garment_cues import NOUN
    other = next((v for v, n in NOUN.items() if re.search(rf"\b(?:{n})\b", t)), None) or _noun(t)
    if other and other != verb:
        return not re.search(r"^\s*(?:make|set|change|use|try|increase|reduce|lower|raise|put)\b.*\b(?:it|this|its|the)\b", t)
    names = NOUN.get(verb) or "|".join(re.escape(n).replace(r"\ ", r"[\s-]+") for n in CATALOG[verb]["noun"])
    return bool(other) and bool(re.search(rf"\b(?:an?|another|new)\s+(?:[\w-]+\s+){{0,3}}?(?:{names})\b|^\s*(?:{names})\b", t))


def edit(text, verb, job):
    """a follow-up on an open part -> {"edit": True, "verb", "module", "set": {key: value, or null to let go of a held size}, "job": the whole new job, "changes" (words.changes),
    "understood": a sentence, "assumed", "missing", "unread", "refused"}; None when the text asks for another part. Words of comparison count from what the
    part is now: "20 mm deeper", "twice the force", "10% faster". A number that could be two different sizes is left unread, not guessed."""
    from . import words
    t = _clean(text)
    if not t.strip() or verb not in CATALOG or _new_request(t, verb):
        return None
    spec = {i["key"]: i for i in CATALOG[verb]["inputs"]}
    now = {k: job.get(k, i["default"]) for k, i in spec.items()}
    put, missing, notes, unread = {}, [], {}, []
    held, t = _held(t, verb)
    put.update(held)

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
        k = compared(m[0]) or key_near(m.start(), m.end()) or compared(t[m.end():m.end() + 20])
        if k and isinstance(now.get(k), (int, float)):
            f = TIMES[m[1]] if m[1] else 1 + float(m[2]) / 100 * (-1 if re.fullmatch(SHRINK + "|tighter", m[3]) else 1)
            put[k] = now[k] * f
            t = t[:m.start()] + " " * (m.end() - m.start()) + t[m.end():]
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
                k = near or (compared(after[1]) if after else None) or next((k for k, i in spec.items() if q["kind"] in READS.get(i["unit"], {})), None)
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
        unread = [q["text"] for q in qs if not any(q["at"] == g["at"] for g in got.values())]
        chosen, missing = _choose(t, verb)
        put.update(chosen)
    for k in list(put):
        i, v = spec.get(k), put[k]
        if i and i["type"] == "number":
            v = round(v, 4)
            if not i["min"] <= v <= i["max"]:
                missing.append({"key": k, "question": _question(i, round(v, 4))})
                del put[k]
            else:
                put[k] = int(v) if v == int(v) else v
    new = {k: v for k, v in {**job, **put}.items() if v is not None}
    unit = words.length_unit(verb, text) if CATALOG[verb]["module"] == "garment" else None
    diff = words.changes(verb, job, new, unit)
    same = [words.low(spec[k]["label"]) for k in put if k in spec and now[k] == put[k]]
    said = (words.label(diff) + "." if len(diff) < 3 else words.joined([diff[0]["text"], *(words.low(d["text"]) for d in diff[1:])]) + ".") if diff else f"The {words.joined(same)} {'is' if len(same) == 1 else 'are'} already that." if same else ""
    why = None if said or missing else "I don't see a change to this part in that. Name a size and its new value, like " + _like(verb, now) + "."
    return {"edit": True, "verb": verb, "module": CATALOG[verb]["module"], "set": put, "job": new, "changes": diff, "understood": said, "assumed": [{"key": k, "value": put[k], "why": w} for k, w in notes.items() if k in put], "missing": missing, "unread": unread, "refused": why}


def _like(verb, now):
    i = next(i for i in CATALOG[verb]["inputs"] if i["required"])
    from .words import value_of
    return f"\u201c{i['label'].split(',')[0].lower()} {value_of(i, min(i['max'], now[i['key']] + 10 * i['step']), 'cm' if CATALOG[verb]['module'] == 'garment' else None)}\u201d"
