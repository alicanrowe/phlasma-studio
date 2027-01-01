"""Request text -> a job, with what was assumed and what is missing. No language model: a fixed vocabulary of nouns, units and cues.

phlasma.request.parse (the request module) is used when it is installed; the adapter here keeps the same shape:
{"verb", "module", "job", "assumed": [{"key","value","why"}], "missing": [{"key","question"}], "refused": null | reason}."""
import re

from .catalog import CATALOG

NUM = r"(-?\d+(?:[.,]\d+)?)"
UNITS = [  # (regex after the number, quantity, factor to the catalog's unit)
    (r"k?n\s*[·.*-]?\s*m\b|newton[- ]?met(?:er|re)s?", "torque", 1.0), (r"mm\s*/\s*s(?:ec)?\s*(?:\^?2|²)", "accel", 1.0), (r"mm\s*/\s*s(?:ec)?\b|mm per second", "speed", 1.0),
    (r"kn\b|kilonewtons?", "force", 1000.0), (r"n\b|newtons?", "force", 1.0), (r"lbf?\b|pounds?", "force", 4.4482216), (r"kg\b|kilos?|kilograms?", "mass", 1.0),
    (r"mpa\b", "pressure", 1.0), (r"bar\b", "pressure", 0.1), (r"psi\b", "pressure", 0.00689476), (r"rpm\b", "rpm", 1.0), (r"hours?\b|hrs?\b|h\b", "hours", 1.0),
    (r"mm\b|millimet(?:er|re)s?", "length", 1.0), (r"cm\b|centimet(?:er|re)s?", "length", 10.0), (r"in\b|inch(?:es)?|\"", "length", 25.4), (r"m\b|met(?:er|re)s?", "length", 1000.0)]
QUANTITY = {"mm": "length", "N": "force", "N m": "torque", "mm/s": "speed", "mm/s²": "accel", "kg": "mass", "MPa": "pressure", "rpm": "rpm", "h": "hours"}
CUES = {
    "opening_mm": ["open", "opening", "jaw", "capacity"], "throat_mm": ["throat", "reach", "reaches", "deep"], "force_n": ["force", "squeeze", "squeezes", "push", "pushes", "clamp"],
    "hand_torque_nm": ["hand", "torque"], "x_travel_mm": ["x"], "y_travel_mm": ["y"], "payload_kg": ["carry", "carrying", "payload", "load"], "deflection_mm": ["at", "deflection", "compress", "squeezed", "travel"],
    "max_od_mm": ["fits", "fit", "hole", "outside", "od", "diameter"], "min_id_mm": ["rod", "over", "clears"], "span_mm": ["apart", "span", "between"], "stroke_mm": ["stroke", "through", "travel", "high"],
    "inner_diameter_mm": ["inside", "bore", "inner", "diameter"], "length_mm": ["long", "length"], "shaft_diameter_mm": ["shaft", "diameter"], "hub_length_mm": ["hub"], "min_bore_mm": ["bore"]}


def _quantities(t):
    out = []
    for m in re.finditer(NUM, t):
        rest = t[m.end():].lstrip(" -")
        for rx, q, f in UNITS:
            u = re.match(rx, rest)
            if u:
                out.append({"v": float(m[1].replace(",", ".")) * f, "q": q, "at": m.start(), "end": m.end()})
                break
        else:
            pair = re.match(r"\s*(?:x|by|×)\s*" + NUM + r"\s*(mm|cm|in)\b", rest)
            if pair:
                out.append({"v": float(m[1]) * {"mm": 1, "cm": 10, "in": 25.4}[pair[2]], "q": "length", "at": m.start(), "end": m.end()})
    return out


def parse(text):
    from .garment_cues import parse as garment
    g = garment(text)
    if g:
        return g
    try:
        from ..request.parse import parse as real
    except ImportError:
        return _adapter(text)
    r = real(text)
    return r if r.get("verb") in CATALOG or r.get("refused") else r


def _adapter(text):
    t = " " + re.sub(r"(\d),(\d{3})\b", r"\1\2", text.lower().strip()) + " "
    hits = sorted(((t.find(n), -len(n), v) for v, c in CATALOG.items() for n in c["noun"] if re.search(r"\b" + re.escape(n) + r"s?\b", t)), key=lambda h: (h[1], h[0]))
    if not hits:
        return {"verb": None, "module": None, "job": {}, "assumed": [], "missing": [],
                "refused": "I can't build that yet. I can make: " + ", ".join(c["title"].lower() for c in CATALOG.values()) + "."}
    verb = hits[0][2]
    spec, qs, job = CATALOG[verb], _quantities(t), {}
    r = re.search(NUM + r"\s*(?:to|:)\s*1\b", t)
    if r and any(i["key"] == "ratio" for i in spec["inputs"]):
        job["ratio"] = float(r[1])
    cands = []
    for i, inp in enumerate(spec["inputs"]):
        for j, q in enumerate(qs):
            if QUANTITY.get(inp["unit"]) == q["q"]:
                words = [(abs(m.start() - q["at"]) + (0 if m.start() > q["at"] else 2), c) for c in CUES.get(inp["key"], []) for m in re.finditer(r"\b" + c + r"\b", t)]
                near = min(words)[0] if words else 999
                cands.append((near if near < 28 else 500 + 10 * i + j, i, j))
    used_i, used_q = set(), set()
    for near, i, j in sorted(cands):
        inp = spec["inputs"][i]
        if i in used_i or j in used_q or (near >= 500 and not inp["required"]):
            continue
        used_i.add(i)
        used_q.add(j)
        v = round(qs[j]["v"], 4)
        job[inp["key"]] = int(v) if v == int(v) else v
    for inp in spec["inputs"]:
        if inp["type"] == "choice":
            for c in inp["choices"]:
                if re.search(r"\b" + re.escape(c["label"].split(",")[0].split("-")[0].split()[0].lower()) + r"\b", t) and len(c["label"].split()[0]) > 2:
                    job[inp["key"]] = c["value"]
    assumed = [{"key": i["key"], "value": i["default"], "why": "not in the request; a common starting value"} for i in spec["inputs"] if i["required"] and i["key"] not in job]
    return {"verb": verb, "module": spec["module"], "job": job, "assumed": assumed, "missing": [], "refused": None}
