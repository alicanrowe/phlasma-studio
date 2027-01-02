"""The units a person typed, kept on every number of the part they asked for: "opens 4 in, squeezes with 300 lb" stays inches and pounds in the sentence, on the
drawing, in the checks and in every version after it. The job itself is always in the engine's own units (mm, N, N m, MPa, kg, mm/s).

A job is in one system, inches or millimetres: the one its lengths were typed in (Units.system). Everything about it is said in that system, weights and stresses too,
and a number that was typed in the other one is shown in the job's own with what was typed beside it (Units.typed).

A run's units are {input key: unit}, in its app.json. A number with no input of its own (a size the solver chose, a force on a chart) takes the unit that
all the inputs of its kind agree on, else the system's. "*mm" and the like hold that for a kind of number, and "*mm" settles the system."""
import functools
import math
import re

LBF, G0 = 4.4482216152605, 9.80665          # N in a pound-force (exact, by definition); standard gravity (exact), as in parse.py
SCALE = {  # the engine's unit -> what else it can be shown in, and how many of the engine's units one of those is
    "mm": {"mm": 1.0, "cm": 10.0, "in": 25.4, "m": 1000.0, "ft": 304.8},
    "N": {"N": 1.0, "kN": 1000.0, "lb": LBF, "kg": G0},
    "N m": {"N m": 1.0, "N cm": 0.01, "lb in": LBF * 0.0254, "lb ft": LBF * 0.3048},
    "MPa": {"MPa": 1.0, "bar": 0.1, "psi": 0.00689475729, "kPa": 0.001},
    "kg": {"kg": 1.0, "g": 0.001, "lb": LBF / G0, "oz": LBF / G0 / 16},
    "mm/s": {"mm/s": 1.0, "cm/s": 10.0, "m/s": 1000.0, "in/s": 25.4, "mm/min": 1 / 60, "m/min": 1000 / 60, "in/min": 25.4 / 60},
    "mm/s\u00b2": {"mm/s\u00b2": 1.0, "in/s\u00b2": 25.4}}


def named(base, factor):
    """the unit that is `factor` of the engine's `base`, or None"""
    return next((u for u, f in SCALE.get(base, {}).items() if abs(f / factor - 1) < 1e-4), None) if factor else None


US = {"mm": "in", "N": "lb", "N m": "lb in", "MPa": "psi", "kg": "lb", "mm/s": "in/s", "mm/s\u00b2": "in/s\u00b2"}          # what each of the engine's units is said in for a job in inches
SAID = {"lb in": "in-lb", "lb ft": "ft-lb"}          # how a unit is written out: "44 lb in gives" would read as a preposition
OTHER = {"in", "ft", "lb", "oz", "lb in", "lb ft", "psi", "in/s", "in/min", "in/s\u00b2"}


def system(unit):
    """"in" or "mm": which of the two systems a unit belongs to"""
    return "in" if unit in OTHER else "mm"


def system_of(unit):
    """"in" or "mm" of what of_run gives: a Units, a garment's length unit, or None"""
    return unit.system if isinstance(unit, Units) else system(unit)


def _system(keys, common, base_of):
    """the system of a job: what was settled, else the one most of its typed lengths are in (the first when they are even), else the one of anything typed"""
    for k in ("*mm", *(k for k in keys if k[:1] == "*")):
        if keys.get(k):
            return system(keys[k])
    sizes = [system(u) for k, u in keys.items() if base_of.get(k, "mm" if u in SCALE["mm"] else "") == "mm"]
    if not sizes and common.get("mm"):
        sizes = [system(common["mm"])]
    said = sizes or [system(u) for u in [*keys.values(), *common.values()]]
    return max(dict.fromkeys(said), key=said.count) if said else "mm"


class Units:
    """`of(key, base)`: the unit one input is said in; `common(base)`: the unit of a number that is no input. None means the engine's own.
    `system`: "in" or "mm". `typed` {key: unit}: what was typed in the other system, to be shown beside"""

    def __init__(self, keys=None, inputs=(), common=None, system_=None):
        keys, common = {k: u for k, u in (keys or {}).items() if isinstance(u, str)}, dict(common or {})
        self.system = system_ or _system(keys, common, {i["key"]: i.get("unit") for i in inputs})
        common.update({k[1:]: u for k, u in keys.items() if k[:1] == "*"})          # "*mm": what every length with no input is said in, kept when one size was typed in another unit
        own = lambda d: {k: u for k, u in d.items() if system(u) == self.system}
        self.typed = {k: u for k, u in keys.items() if k[:1] != "*" and system(u) != self.system}
        self.keys, common, said = own({k: u for k, u in keys.items() if k[:1] != "*"}), own(common), {}
        for i in inputs:
            u = self.keys.get(i["key"])
            if u in SCALE.get(i.get("unit"), {}):
                said.setdefault(i["unit"], set()).add(u)
        self.all = {**(US if self.system == "in" else {}), **{b: next(iter(us)) for b, us in said.items() if len(us) == 1}, **common}
        if self.system == "in" and not common.get("N m") and not said.get("N m") and max((i.get("value", i.get("default")) or 0 for i in inputs if i.get("unit") == "N m" and i.get("type") == "number"), default=0) > 12:
            self.all["N m"] = "lb ft"          # ours: a hand's twist reads well in pound-inches, a shaft's torque in pound-feet
        self.all = {b: u for b, u in self.all.items() if u != b}

    def common(self, base):
        return self.all.get(base)

    def of(self, key, base):
        u = self.keys.get(key)
        return u if u in SCALE.get(base, {}) else self.common(base)

    def about(self, keys, inputs):
        """the same units for something that is about these inputs: their own unit first, so a check of the opening is in the unit the opening was typed in"""
        by, out = {i["key"]: i.get("unit") for i in inputs}, Units(self.keys, system_=self.system)
        mine = {by[k]: self.keys[k] for k in reversed(list(keys)) if k in self.keys and self.keys[k] in SCALE.get(by.get(k), {})}
        out.all = {b: u for b, u in {**self.all, **mine}.items() if u != b}
        return out

    def __bool__(self):
        return bool(self.all or self.typed) or any(self.keys.values())


def pick(unit, base, key=None):
    """`unit` is None, a length unit (garments) or a Units"""
    if isinstance(unit, Units):
        return unit.of(key, base) if key else unit.common(base)
    return unit if base == "mm" else None


def tidy(x):
    """a converted number as a person would write it: a 64th stays exact (3/8 in is 0.375), anything else gets two places"""
    if abs(x * 64 - round(x * 64)) < 2e-3 * max(1.0, abs(x) / 10):
        return round(x * 64) / 64
    return round(x, 2) if abs(x) >= 1 else float(f"{x:.3g}")


def force(x):
    """a load that was converted, as a person would say it: 2,000 N is 450 lb, not 449.62. One that was typed in this unit is exact to two places and stays as typed"""
    return tidy(x) if abs(x) < 10 or abs(x - round(x, 2)) < 1e-7 * abs(x) else float(f"{x:.3g}")


def shown(v, base, as_unit=None):
    """(value, unit) in the unit the person uses"""
    f = SCALE.get(base, {}).get(as_unit)
    if not f or as_unit == base or not isinstance(v, (int, float)):
        return v, base
    return (force if base in ("N", "kg") else tidy)(v / f), as_unit


def read(got, inputs, reads):
    """{key: unit} of the numbers that became inputs. `got` {key: number as parse.py reads it}, `reads` parse.READS"""
    out = {}
    for i in inputs:
        q = got.get(i["key"])
        f = q and q.get("f") and reads.get(i.get("unit"), {}).get(q["kind"], (None,))[0]
        u = f and named(i["unit"], q["f"] * f)
        if u:
            out[i["key"]] = u
    return out


@functools.lru_cache(1024)
def _from_text(verb, text):
    from . import catalog, parse
    if verb not in catalog.CATALOG or not re.search(r"\d\s*(?:in\b|inch|\"|\u201d|ft\b|f(?:oo|ee)t\b|cm\b|centi|m\b|lb|pound|kg|kilo|kn\b|bar\b|psi|kpa|g\b|m/s|mm/min|n\s?cm)", text.lower()):
        return {}, {}
    if verb == "make":          # its values have keys of their own: one unit for each kind of number, when the words use only one
        found = {}
        for q in parse._numbers(parse._clean(text)):
            for base, kinds in (("mm", ("length",)), ("N", ("force", "pounds")), ("kg", ("mass", "pounds"))):
                if q["kind"] in kinds and q.get("f"):
                    found.setdefault(base, set()).add(named(base, q["f"] * parse.READS[base][q["kind"]][0]))
        return {}, {b: next(iter(u)) for b, u in found.items() if len(u) == 1 and None not in u}
    try:
        return parse.adapter(text).get("units") or {}, {}
    except Exception:  # noqa: BLE001 - words this version can't read: the engine's units stand
        return {}, {}


def made(text, inputs):
    """{key: unit} of a made part: the unit each of its values was typed in. A value the words don't hold (an assumed one) takes the unit all typed values of its kind share"""
    from . import parse
    qs, out, seen = [q for q in parse._numbers(parse._clean(text)) if q.get("f")], {}, {}
    ins = [i for i in inputs if i.get("unit") in SCALE and i.get("type") == "number"]
    for i in ins:
        base = i["unit"]
        for q in qs:
            f = parse.READS[base].get(q["kind"], (None,))[0]
            u = f and named(base, q["f"] * f)
            if not u:
                continue
            seen.setdefault(base, []).append(u)
            if isinstance(i.get("value"), (int, float)) and abs(q["v"] * f - i["value"]) <= 1e-3 * max(1.0, abs(i["value"])):
                out.setdefault(i["key"], u)
    for i in ins:
        us = set(seen.get(i["unit"], []))
        if i["key"] not in out and len(us) == 1:
            out[i["key"]] = us.pop()
    return out          # the engine's own units too: they settle which system the job is in


def put(ins, unit):
    """each input with the unit it is shown in, and, when it was typed in the other system, what was typed: {"show_unit": "mm", "typed": "4 in"}. Changes and returns `ins`"""
    for i in ins:
        u = pick(unit, i.get("unit"), i.get("input") or i.get("key")) if unit else None
        if u:
            i["show_unit"] = u
        else:
            i.pop("show_unit", None)
        if isinstance(unit, Units) and unit.system == "in" and re.search(r"\b(?:newtons?|MPa|kg|N m)\b", i.get("hint") or ""):          # what a newton feels like says nothing to someone who works in pounds
            i["hint"] = " ".join(x for x in re.split(r"(?<=[.!?]) ", i["hint"]) if not re.search(r"\b(?:newtons?|MPa|kg|N m)\b", x))
        t = unit.typed.get(i.get("key")) if isinstance(unit, Units) else None
        if t in SCALE.get(i.get("unit"), {}) and i.get("source") not in ("assumed", "default") and isinstance(i.get("value"), (int, float)):
            i["typed"] = told(i["value"], i["unit"], Units(system_=system(t), common={i["unit"]: t}))
    return ins


def of_run(a):
    """the units of a run, from its app.json: what was stored, else what its words say"""
    from . import catalog, words
    verb = a.get("verb")
    if catalog.CATALOG.get(verb, {}).get("module") == "garment":
        return (a.get("units") or {}).get("*mm") or words.length_unit(verb, a.get("request"))
    keys, common = _from_text(verb, str(a.get("request") or ""))
    if isinstance(a.get("units"), dict):
        keys = a["units"]
    ins = [{**i, "value": (a.get("job") or {}).get(i["key"], i.get("value", i.get("default")))} for i in catalog.inputs(verb, a.get("job") or {})] if keys or verb == "make" else ()
    if verb == "make":
        keys = {**({} if a.get("units_was") else made(str(a.get("request") or ""), ins)), **keys}
        common = {} if a.get("units_was") else common
    got = Units(keys, ins, common)
    return got or None


FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?")
ALSO = {  # what sentences are written in beside the engine's units -> the same for a job in inches, and how many of it one is
    "mm\u00b2": ("in\u00b2", 1 / 645.16), "N/mm": ("lb/in", 25.4 / LBF), "N mm": ("lb in", 0.001 / (LBF * 0.0254)), "kN": ("lb", 1000 / LBF), "GPa": ("million psi", 0.000145037738 * 1000), "m/s": ("ft/min", 60 / 0.3048), "cm": ("in", 1 / 2.54), "g": ("lb", 0.001 * G0 / LBF)}
BESIDE = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)[ \u00a0](mm\u00b2|N/mm|N mm|kN|GPa|m/s|cm|g)(?![\w/\u00b7\u00b2])")
NUMBER = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?(?:(?: ?[\u00d7x] ?| to | by )\d[\d,]*(?:\.\d+)?)*)[ \u00a0](N m|N|MPa|mm/s|mm|kg)(?![\w/\u00b7])")


def inches(v):
    """inches as a tape reads them when they fall on a sixteenth, "4 3/4"; None for what does not"""
    n = round(v * 16)
    if not n or abs(v * 16 - n) > 0.02:
        return None
    w, r = divmod(n, 16)
    g = math.gcd(r, 16)
    return " ".join(x for x in (str(w) if w or not r else "", f"{r // g}/{16 // g}" if r else "") if x)


# ---------------------------------------------------------------- one way to write a length, for the page, the report, the files and the drawings
def parts(v, deepest=64):
    """inches as a fraction down to a 64th, "17/64", or None: what drills and plates are sold in"""
    d = 16
    while d <= deepest:
        n = round(v * d)
        if n and abs(v * d - n) <= 0.02:
            g = math.gcd(n, d)
            w, r = divmod(n // g, d // g)
            return " ".join(x for x in (str(w) if w or not r else "", f"{r}/{d // g}" if r else "") if x)
        d *= 2
    return None


def length(mm, unit="mm", places=3, up=False, bare=False):
    """a length in mm as it is written for someone who works in `unit`: "9.53 mm", "3/8 in", "1.083 in". `up`: to the next sixteenth of an inch or whole mm, for stock
    that has to be large enough. `bare`: without the unit"""
    if unit == "in":
        v = math.ceil(mm / 25.4 * 16 - 0.02) / 16 if up else mm / 25.4
        t = parts(v) or f"{v:.{places}f}".rstrip("0").rstrip(".")
    else:
        unit = unit if unit in SCALE["mm"] else "mm"
        v = mm / SCALE["mm"][unit]
        t = f"{math.ceil(v - 1e-6) if up and unit == 'mm' else math.floor(v * 100 + 0.5 + 1e-7) / 100:.2f}".rstrip("0").rstrip(".")          # a half goes up, so 9.525 is 9.53 wherever it stands
    return t if bare else f"{t} {unit}"


def both(mm, unit="mm"):
    """a length for a drawing: in the person's inches with the millimetres in brackets, else in millimetres alone. 3/8 in [9.53 mm]"""
    return f"{length(mm, 'in')} [{length(mm)}]" if unit == "in" else length(mm)


def length_of(unit):
    """the one unit a run's lengths are written in: "mm", "in", "cm", from what of_run gives"""
    return pick(unit, "mm") or "mm"


SOLD = re.compile(r" (?:(?:[A-Z\d][\w-]* )?(?:steel|aluminium|stainless|brass|bronze) )?(?:thick|plate|sheet|round bar|flat bar|bar|across)\b")

DRILL = re.compile(r"\b(?:drill|drilled|ream|tap)\b[^,.;]*$", re.I)


def work(text, unit, up=False):
    """a sentence for the workshop in the person's units: like `say`, but to a thousandth of an inch, and a size that is sold in millimetres (a drill, a plate) keeps them beside it.
    What a standard names (ISO, DIN) stays as it is sold. `up`: sizes of stock go to the next sixteenth"""
    if length_of(unit) != "in":
        return say(text, unit)
    if not text or re.search(r"\b(?:ISO|DIN|NSK)\b", text):
        return text

    def one(m):
        got = [float(x.replace(",", "")) for x in FIGURE.findall(m[1])]
        if m[2] != "mm":
            return say(m[0], unit)
        if len(got) == 1 and not parts(got[0] / 25.4) and DRILL.search(text, 0, m.start()):
            return f"{m[0]} ({length(got[0], 'in')})"
        if len(got) == 1 and SOLD.match(text, m.end()) and not parts(got[0] / 25.4):
            return f"{length(got[0], 'in')} ({m[0]})"
        return re.sub(r" ?[\u00d7x] ?", " \u00d7 ", FIGURE.sub(lambda x: length(float(x[0].replace(",", "")), "in", up=up and len(got) > 1, bare=True), m[1])) + " in"
    if isinstance(unit, Units):
        text = re.sub(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)[ \u00a0]g(?![\w/])", lambda m: weighed(float(m[1].replace(",", "")), unit), text)
    text = re.sub(r"(\d[\d.]*) mm to spare", lambda m: f"at least {length(math.floor(float(m[1]) / 25.4 * 16) / 16 * 25.4, 'in')} to spare", text)          # a size of stock goes up to the next sixteenth, so the room round it is never less
    return NUMBER.sub(one, text)


def ends(i, as_unit=None):
    """(least, most) of an input's range as someone would say it in the unit they use, rounded inwards: 10 to 300 mm is "1/2 to 11 3/4 in\", not 0.394 to 11.8"""
    lo, hi = i.get("min"), i.get("max")
    f = SCALE.get(i.get("unit"), {}).get(as_unit)
    if not f or as_unit == i.get("unit") or not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
        return lo, hi

    def near(v, up):
        x = v / f
        if not x:
            return 0
        if as_unit in ("mm", "cm", "m", "kN", "N cm"):          # a power of ten away: 760 mm is 76 cm, and already round
            return float(f"{x:.10g}")
        a = abs(x)
        step = (1 / 16 if a < 0.25 else 1 / 8 if a < 2 else 1 / 4 if a < 12 else 1 if a < 100 else 5) if as_unit == "in" else 10 ** math.floor(math.log10(a)) * (0.1 if a / 10 ** math.floor(math.log10(a)) < 5 else 0.5)
        n = math.ceil(x / step - 1e-6) if up else math.floor(x / step + 1e-6)
        return float(f"{n * step:.10g}") or x
    return near(lo, True), near(hi, False)


def told(v, base, unit=None, key=None):
    """a value of the engine's with its unit, as the person says it: "4 1/2 in", "300 lb\" """
    from .words import exact, num, with_unit
    x, u = shown(v, base, pick(unit, base, key))
    return with_unit((inches(x) if u == "in" else None) or (exact(x) if u == base else num(x, 4)), u)


def span(i, unit=None):
    """an input's range in words, "1/2 to 11 3/4 in\" """
    from .words import exact, with_unit
    u = pick(unit, i.get("unit"), i.get("key")) or i.get("unit")
    lo, hi = ends(i, u)
    fig = lambda v: (inches(v) if u == "in" else None) or exact(v)
    return f"{fig(lo)} to {with_unit(fig(hi), u)}"


def weight(g, unit=None):
    """{value, unit} of a weight in grams: grams or kilos, and ounces or pounds for a job in inches"""
    if system_of(unit) == "in":
        oz = g / 1000 * G0 / LBF * 16
        return {"value": oz / 16, "unit": "lb"} if oz >= 16 else {"value": oz, "unit": "oz"}
    return {"value": g / 1000, "unit": "kg"} if g >= 1000 else {"value": g, "unit": "g"}


def weighed(g, unit=None):
    """the same in words: "1.26 kg", "262 g", "2.78 lb", "9.2 oz\" """
    from .words import num
    w = weight(g, unit)
    if w["unit"] in ("g", "kg"):
        from ..cad import deliver
        return deliver.weight(g / 1000)
    return f"{num(w['value'])} {w['unit']}"


def say(text, unit):
    """a sentence with its numbers in the person's units. Only for sentences about the part: a thread, a stock size or a catalogue figure keeps its own"""
    if not text or not isinstance(unit, Units):
        return text
    from .words import num
    if unit.system == "in":
        def other(m):
            v, (u, f) = float(m[1].replace(",", "")), ALSO[m[2]]
            return weighed(v, unit) if m[2] == "g" else f"{num(v * f, 2 if u == 'ft/min' else 3)} {u}"
        text = BESIDE.sub(other, text)

    def one(m):
        u = shown(1.0, m[2], unit.common(m[2]))[1]
        if u == "lb" and m[2] == "kg" and FIGURE.fullmatch(m[1]):          # a small weight is ounces
            return weighed(float(m[1].replace(",", "")) * 1000, unit)

        def fig(x):
            v, _ = shown(float(x[0].replace(",", "")), m[2], u)
            if u in ("psi", "lb"):          # a figure that was worked out isn't known to four places; a whole number may have been typed
                return num(round(v)) if abs(v - round(v)) < 0.02 else num(float(f"{v:.3g}"))
            return (inches(v) if u == "in" else None) or (num(v, 4) if v >= 100 else num(v, (1 if v < 0.01 else 2 if v < 0.1 else 3) if u == "in" else 3))
        return m[0] if u == m[2] else re.sub(r" ?[\u00d7x] ?", " \u00d7 ", FIGURE.sub(fig, m[1])) + f" {SAID.get(u, u)}"
    return NUMBER.sub(one, text)


def chart(s, unit):
    """a chart in the person's units: its axes, lines, limit, marked point and words. Changes `s`, which was just read from disk"""
    if not isinstance(unit, Units):
        return s
    for ax in ("x", "y"):
        u = unit.common(s[ax].get("unit"))
        if not u:
            continue
        base, to = s[ax]["unit"], lambda v, f=SCALE[s[ax]["unit"]][u]: v if v is None else float(f"{v / f:.5g}")          # not to the nearest 64th: that puts kinks in a line
        if ax == "x":
            s["x"]["values"] = [to(v) for v in s["x"]["values"]]
        else:
            for q in s["series"]:
                q["values"] = [to(v) for v in q["values"]]
            if s.get("limit"):
                s["limit"]["value"] = to(s["limit"]["value"])
        for q in (s.get("point"), s.get("fix")):
            if q:
                q[ax] = to(q[ax])
        s[ax]["unit"] = u if base != u else base
    for q in [*s["series"], s.get("limit"), s.get("point"), s.get("fix")]:
        if q and q.get("label"):
            q["label"] = say(q["label"], unit)
    s["note"] = say(s.get("note"), unit)
    return s


def round_to(v, i, as_unit=None, down=False):
    """a value near `v` that a person would pick: one or two figures in the unit they use ("90 mm", "3.5 in", "1,800 N"), inside the input's range; in the engine's unit"""
    f = SCALE.get(i.get("unit"), {}).get(as_unit, 1.0)
    x = v / f
    if x <= 0:
        return v
    p = 10 ** math.floor(math.log10(x))
    step = next(s * p for s in (0.1, 0.25, 0.5) if s * p / x >= 0.02) if as_unit not in (None, i.get("unit")) else (0.5 if x / p >= 2.5 else 0.1) * p
    if as_unit in (None, i.get("unit")):
        step = max(step, i.get("step") or 0)
    n = math.floor(x / step + 1e-9) if down else round(x / step)
    got = round(min(i.get("max", math.inf), max(i.get("min", 0), n * step * f)), 4)
    return int(got) if got == int(got) else got


def _kept(verb, parent, typed):
    """the units a part had before one of its sizes was typed in another: every size that had none of its own is given the one it was shown in, so that 4 1/2 in
    typed on a part in millimetres moves that size alone"""
    from . import catalog
    if not parent:
        return {}
    was, keys = of_run({**parent, "verb": verb}) or Units(), dict(parent.get("units") or {})
    ins = catalog.inputs(verb, parent.get("job") or {})
    for b in {i["unit"] for i in ins if i["key"] in (typed or {}) and i.get("unit") in SCALE and (typed[i["key"]] != (was.of(i["key"], i["unit"]) or i["unit"]))}:
        keys[f"*{b}"] = was.common(b) or b
        keys.update({i["key"]: was.of(i["key"], b) or b for i in ins if i.get("unit") == b})
    return keys


def stored(verb, parent, request, typed=None):
    """what a new run keeps: its parent's units (or what its own words say), with the ones typed since. {} when everything is in the engine's units"""
    from . import catalog
    if catalog.CATALOG.get(verb, {}).get("module") == "garment":
        return None
    if verb == "make":          # its inputs are its own: what was typed since the request, and what the version before kept
        names = {u for us in SCALE.values() for u in us}
        return {k: u for k, u in {**_kept(verb, parent, typed), **(typed or {})}.items() if u in names} or None
    if parent and typed:
        keep = _kept(verb, parent, typed)
        known = {i["key"]: i["unit"] for i in catalog.inputs(verb, {})}
        return {k: u for k, u in {**keep, **typed}.items() if u in SCALE.get(known.get(k) or k[1:], {})}
    keys = (parent.get("units") if isinstance(parent.get("units"), dict) else _from_text(verb, str(parent.get("request") or ""))[0]) if parent else _from_text(verb, str(request or ""))[0]
    known = {i["key"]: i["unit"] for i in catalog.inputs(verb, {})}
    return {k: u for k, u in {**keys, **(typed or {})}.items() if u in SCALE.get(known.get(k) or k[1:], {})}


def switched(a, to):
    """what app.json keeps when a run is to be read in the other system: {"units", "units_was"}. Nothing is worked out again. What was typed in `to` stays as it was typed,
    and going back brings the units it had before"""
    from . import catalog
    now, back = a.get("units") or {}, a.get("units_was")
    if isinstance(back, dict) and back.get("system") == to:
        return {"units": back.get("units"), "units_was": None}
    if catalog.CATALOG.get(a.get("verb"), {}).get("module") == "garment":
        return {"units": {"*mm": "in" if to == "in" else "cm"}, "units_was": {"system": "mm" if to == "in" else "in", "units": a.get("units")}}
    own = (of_run(a) or Units())
    typed = {**own.keys, **own.typed, **{k: u for k, u in now.items() if k[:1] != "*"}}
    return {"units": {**{k: u for k, u in typed.items() if system(u) == to}, **{f"*{b}": US[b] if to == "in" else b for b in US if to != "in" or b != "N m"}}, "units_was": {"system": own.system, "units": a.get("units")}}
