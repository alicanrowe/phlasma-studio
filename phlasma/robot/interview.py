"""Plain language -> spec. A farmer says what they want done; this turns it into numbers the design engine needs, says which
numbers were assumed, and lists the few questions whose answers would change the design. Works offline, with no model:
a rule parser for the words people actually use. A language model in front of this (Claude, a chat window) only has to fill
the same JSON spec; the schema is `SPEC` below and `phlasma robot interview --schema` prints it.

The first supported problem family is a gantry over a bed (watering, weeding, looking at plants). Other families
(wheeled base, arm) plug in the same way: a family registers `parse_hints`, `defaults`, `questions`, `design`."""
import re

FT = 0.3048
SPEC = {
    "family": "gantry",
    "task": "water | weed | water_and_weed | monitor",
    "bed": {"length_m": "long side the gantry travels along", "width_m": "short side", "plant_height_m": "tallest plant the tool must clear"},
    "row_pitch_m": "distance between passes",
    "water": {"l_per_m2_day": "depth of water per day, litres per square metre", "source": "tap | tank"},
    "power": {"source": "mains | solar", "autonomy_days": "days it must run with no sun", "sun_hours": "equivalent full-sun hours per day"},
    "time_budget_min": "minutes allowed for one full pass of the bed",
    "accuracy_mm": "how closely the tool must hit its target",
    "budget_usd": "ceiling for bought parts, or null",
    "outdoor": "true if rain, dust and sun reach it",
    "fab": {"printer_bed_mm": "[x, y, z] of a 3D printer you can use, or null", "processes": "cutting you can get: waterjet, laser, cnc_router, plasma, saw"},
}

_NUM = r"(\d+(?:[.,]\d+)?)"
_DIM = re.compile(_NUM + r"\s*(m|meters?|metres?|cm|mm|ft|feet|foot|'|in|inch|inches|\")?\s*(?:x|by|×|\*)\s*" + _NUM + r"\s*(m|meters?|metres?|cm|mm|ft|feet|foot|'|in|inch|inches|\")?", re.I)
_TO_M = {"m": 1.0, "meter": 1, "meters": 1, "metre": 1, "metres": 1, "cm": 0.01, "mm": 0.001, "ft": FT, "feet": FT, "foot": FT, "'": FT, "in": 0.0254, "inch": 0.0254, "inches": 0.0254, '"': 0.0254}


def _f(x):
    return float(x.replace(",", "."))


def _dims(text):
    m = _DIM.search(text)
    if not m:
        return None
    a, ua, b, ub = _f(m.group(1)), (m.group(2) or "").lower(), _f(m.group(3)), (m.group(4) or "").lower()
    unit = ua or ub
    if not unit:                       # "4x8" with no unit: feet if small numbers (garden beds are quoted in feet in the US), else mm
        unit = "ft" if max(a, b) <= 40 else "mm"
    ka, kb = _TO_M.get(ua or unit, 1.0), _TO_M.get(ub or unit, 1.0)
    return max(a * ka, b * kb), min(a * ka, b * kb), bool(ua or ub)


def parse(text, overrides=None):
    """text -> {"spec", "assumptions", "questions", "understood"}. Every default is listed so nothing is decided silently."""
    t = text.lower()
    spec = {"family": "gantry", "task": None, "bed": {}, "water": {}, "power": {}, "fab": {}}
    say, assume, ask = [], [], []
    d = _dims(t)
    if d:
        spec["bed"]["length_m"], spec["bed"]["width_m"] = round(d[0], 3), round(d[1], 3)
        say.append(f"bed {d[0]:.2f} m by {d[1]:.2f} m" + ("" if d[2] else " (no unit given, read as feet)"))
    w, wd = "water" in t or "irrigat" in t or "sprinkl" in t or "thirst" in t, "weed" in t
    if w and wd:
        spec["task"] = "water_and_weed"
    elif wd:
        spec["task"] = "weed"
    elif w:
        spec["task"] = "water"
    elif any(k in t for k in ("monitor", "photograph", "scout", "camera", "inspect")):
        spec["task"] = "monitor"
    if spec["task"]:
        say.append(f"task: {spec['task']}")
    if any(k in t for k in ("solar", "off-grid", "off grid", "no mains", "no power", "no electric", "battery", "no outlet")):
        spec["power"]["source"] = "solar"
        say.append("no mains power: solar panel and battery")
    elif any(k in t for k in ("mains", "outlet", "plug", "power point")):
        spec["power"]["source"] = "mains"
    if any(k in t for k in ("barrel", "tank", "bucket", "rainwater", "cistern", "trough")):
        spec["water"]["source"] = "tank"
    elif any(k in t for k in ("tap", "hose", "spigot", "faucet", "mains water")):
        spec["water"]["source"] = "tap"
    m = re.search(r"(?:under|below|less than|max(?:imum)?|budget(?: of)?|for)\s*\$?\s*(\d[\d,]*)\s*(?:usd|dollars|\$)?", t)
    if m and ("$" in t or "dollar" in t or "usd" in t or "budget" in t):
        spec["budget_usd"] = float(m.group(1).replace(",", ""))
        say.append(f"budget about ${spec['budget_usd']:.0f}")
    m = re.search(_NUM + r"\s*(?:ft|feet|foot|')\s*(?:tall|high)|(?:up to|as tall as)\s*" + _NUM + r"\s*(?:m|ft|feet)", t)
    if m:
        v = _f(m.group(1) or m.group(2))
        spec["bed"]["plant_height_m"] = round(v * (FT if "f" in m.group(0) or "'" in m.group(0) else 1.0), 3)
    m = re.search(r"(?:printer|print bed)[^0-9]*" + _NUM + r"\s*(?:x|by|×)\s*" + _NUM, t)
    if m:
        spec["fab"]["printer_bed_mm"] = [_f(m.group(1)), _f(m.group(2)), min(_f(m.group(1)), _f(m.group(2)))]
    elif "3d printer" in t or "i have a printer" in t:
        spec["fab"]["printer_bed_mm"] = [220, 220, 250]
        assume.append("fab.printer_bed_mm = 220 x 220 x 250: a common desktop printer, since you said you have one")
    procs = [p for p, k in (("waterjet", "waterjet"), ("laser", "laser"), ("cnc_router", "router"), ("cnc_router", "cnc"), ("plasma", "plasma"), ("saw", "saw")) if k in t]
    if procs:
        spec["fab"]["processes"] = sorted(set(procs))
    if overrides:
        for k, v in overrides.items():
            if isinstance(v, dict) and isinstance(spec.get(k), dict):
                spec[k].update(v)
            else:
                spec[k] = v
    return {"spec": spec, "understood": say, "assumptions": assume, "questions": []}


DEFAULTS = {
    "task": ("water", "you did not say what it should do, so: water the bed"),
    "bed": {"length_m": (2.4, "bed length not given: 2.4 m (8 ft), the common raised-bed size"),
            "width_m": (1.2, "bed width not given: 1.2 m (4 ft)"),
            "plant_height_m": (0.4, "tallest plant not given: 0.4 m")},
    "row_pitch_m": (0.3, "pass spacing not given: 0.3 m (a row of plants every 30 cm)"),
    "water": {"l_per_m2_day": (4.0, "water need not given: 4 L per square metre per day (4 mm), a warm-weather vegetable bed"),
              "source": ("tap", "water source not given: a hose tap at the bed")},
    "power": {"source": ("mains", "power not given: a mains outlet near the bed"),
              "autonomy_days": (2.0, "if solar: runs 2 days with no sun"), "sun_hours": (4.0, "if solar: 4 equivalent full-sun hours a day (a cloudy-climate low)")},
    "time_budget_min": (20.0, "time for one pass of the bed not given: 20 minutes"),
    "accuracy_mm": (15.0, "aim accuracy not given: 15 mm (water lands on the plant, not on the path)"),
    "budget_usd": (None, "no budget given: the cheapest design that passes is chosen"),
    "outdoor": (True, "assumed outdoors: rain, dust and sun"),
}


def complete(parsed):
    """fill every gap with a stated default; return the finished spec plus what was assumed and the questions worth asking."""
    spec, assume = parsed["spec"], list(parsed["assumptions"])
    ask = []

    def fill(d, defs, path=""):
        for k, v in defs.items():
            if isinstance(v, dict):
                fill(d.setdefault(k, {}), v, path + k + ".")
            elif d.get(k) is None:
                d[k] = v[0]
                assume.append(f"{path}{k} = {v[0]}: {v[1]}")
    fill(spec, DEFAULTS)
    spec["fab"].setdefault("processes", ["waterjet", "laser", "saw"])
    spec["fab"].setdefault("printer_bed_mm", None)
    if not any("bed" in s for s in parsed["understood"]):
        ask.append("How big is the bed (length and width)? The default is 2.4 m by 1.2 m.")
    if not any("no mains" in s for s in parsed["understood"]) and "power.source = mains" in " ".join(assume):
        ask.append("Is there an electric outlet near the bed? If not, say 'no mains power' and a solar panel and battery are added.")
    if "water.source = tap" in " ".join(assume):
        ask.append("Does the water come from a hose tap or from a tank or barrel? A tank adds a pump.")
    if not spec.get("budget_usd"):
        ask.append("Is there a ceiling on what you will spend on parts?")
    if spec["fab"]["printer_bed_mm"] is None:
        ask.append("Do you have a 3D printer? Without one, every custom part is cut from sheet or bought.")
    if "task = water" in " ".join(assume):
        ask.append("What should it do: water, weed, or look at the plants?")
    return {**parsed, "spec": spec, "assumptions": assume, "questions": ask}


def interview(text, overrides=None):
    return complete(parse(text, overrides))
