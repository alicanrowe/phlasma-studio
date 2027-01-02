"""Request text -> a garment job, or None when the text is not about a garment we make. Same answer shape as parse.parse; no language model.

Body sizes are said in many ways ("a 100 cm chest", "chest 40 in", "waist: 76"), so a number belongs to the nearest body word, before or after it."""
import re

from .catalog import CATALOG

NOUN = {"vest": r"vests?|waistcoats?|gilets?", "skirt": r"skirts?"}
OTHER = r"jackets?|coats?|shirts?|dress(?:es)?|trousers|pants|jeans|hoodies?|sweaters?|t-?shirts?|blouses?|shorts"
WORD = {"chest_mm": r"chest|bust", "waist_mm": r"waist(?!band|coat)", "hip_mm": r"hips?|seat", "length_mm": r"long|length", "shoulder_mm": r"shoulders?|shoulder width|across the shoulders?", "ease_mm": r"ease|room", "neck_drop_mm": r"neckline|neck depth|neck drop",
        "flare_mm": r"(?:extra |more )?flare", "allowance_mm": r"seam allowance|allowance", "width_mm": r"hide|fabric|cloth|bolt"}
COLOUR = {"black": "black", "oxblood|burgundy|dark red": "oxblood", "natural|tan|camel": "natural", "brown|chocolate": "brown", "navy|dark blue": "navy", "stone|beige|sand": "stone"}
NEAREST = {"red|wine|maroon": ("oxblood", "oxblood, a dark red, is the nearest colour here"), "blue|indigo": ("navy", "navy is the nearest blue here")}
FORM = {r"curved (?:form|body|figure|shape|dummy)|wom[ae]n(?:['\u2019]?s)?|lad(?:y|ies)(?:['\u2019]?s?)?|female|bust": "curved", r"straight (?:form|body|figure|shape|dummy)|m[ae]n(?:['\u2019]?s)?|male": "straight"}
FORM_WHY = "a {} doesn't say which body it is for; change it if the other form is closer"
LENGTHS = {"mini": 400, "knee[- ]length": 560, "midi": 720}
KNOWN = r"\b(?:" + "|".join([*NOUN.values(), *WORD.values(), *COLOUR, *FORM, *(k for k in NEAREST), *LENGTHS, "leather|suede|hide|twill|cotton|denim|canvas|wool|linen|fabric|cloth", r"(?:round|crew|v)[- ]?neck\w*", "round", "white|cream|gr[ae]y|silver|green|olive|khaki|yellow|gold|orange|pink|purple"]) + r")\b"          # every word read below
NUM = r"(\d+[ -]\d+/\d+|\d+/\d+|\d+(?:[.,]\d+)?)\s*(mm|cm|centimet(?:er|re)s?|millimet(?:er|re)s?|in(?:ch(?:es)?)?\b|\")?"


def _mm(v, unit):
    if "/" in v:          # "37 1/4": only inches are said that way
        whole, top, low = re.fullmatch(r"(?:(\d+)[ -])?(\d+)/(\d+)", v).groups()
        return (float(whole or 0) + float(top) / max(float(low), 1.0)) * 25.4
    v = float(v.replace(",", "."))
    if unit:
        return v * (25.4 if unit[0] in 'i"' else 10.0 if unit[0] == "c" else 1.0)
    return v * 10.0 if v < 300 else v  # a tailor's bare number is centimetres


def _whole(v):
    return int(round(v)) if abs(v - round(v)) < 0.005 else round(v, 3)          # a sixteenth of an inch is 1.5875 mm


STEP_IN = {"allowance_mm": 0.125, "width_mm": 5.0, "length_mm": 0.5, "ease_mm": 0.5, "neck_drop_mm": 0.5, "flare_mm": 1.0}          # inches; 1/4 for the rest. Ours: the nearest size a tape or a shop would say
STEP_MM = {"allowance_mm": 1.0, "width_mm": 10.0, "waist_ease_mm": 5.0}          # 5 mm for the rest


def round_size(key, v, unit, lo=0.0, hi=9e9):
    """a size nobody gave, as someone who measures in this unit would say it: 8 in and not 7.87, 3/8 in and not 0.39"""
    if not v:
        return v
    step = STEP_IN.get(key, 0.25) * 25.4 if unit == "in" else STEP_MM.get(key, 5.0)
    n = round(v / step)
    while n * step > hi:
        n -= 1
    while n * step < lo:
        n += 1
    return _whole(n * step)


COMMON = "not in the request; a common starting value"


def settle(verb, job, unit="cm", why=None, was=None):
    """every size of a garment that nobody gave, worked out before it is made, so that what is read on the screen is what is cut and nothing moves while it runs
    -> {key: (value, why)}. `why` = the sizes of an earlier version that were assumed there, `was` = its job: those follow what has changed since"""
    from ..core.jobs import BadJob
    from ..garment import block
    keys = {i["key"]: i for i in CATALOG[verb]["inputs"] if i["type"] == "number"}
    loose = {k for k in why or {} if k in keys and job.get(k) == (was or {}).get(k)}
    given = {k: v for k, v in job.items() if v is not None and k not in loose}
    out = {}
    for _ in range(3):          # hips follow the waist, and the waist the chest: each is rounded before the next one counts from it
        try:
            m, src, _ = getattr(block, "measure_" + verb)({**given, **{k: v for k, (v, _) in out.items()}})
        except BadJob:
            return out if out and not loose else {}          # it can't be made like this, and the run says why
        todo = [k for k in keys if k not in given and k not in out]
        first = next((k for k in ("waist_mm", *todo) if k in todo), None)
        for k in [first] if first == "waist_mm" else todo:
            v = m.get(k[:-3], keys[k]["default"])
            out[k] = round_size(k, v, unit, keys[k]["min"], keys[k]["max"]), src.get(k) or COMMON
    return out


def follow(verb, job, why, was, unit="cm"):
    """a changed garment: the sizes that were assumed before, worked out again from the new ones -> (job, why)"""
    got = settle(verb, job, unit, why, was)
    return {**job, **{k: v for k, (v, _) in got.items()}}, {**(why or {}), **{k: w for k, (_, w) in got.items()}}


def parse(text, verb=None):
    """`verb`: read the text as being about this garment, whether or not it names one (a follow-up on an open part)"""
    t = " " + text.lower().strip() + " "
    given, verb = verb, verb or next((v for v, n in NOUN.items() if re.search(rf"\b(?:{n})\b", t)), None)
    if not given and (not verb or re.search(rf"\b(?:{OTHER})\b", re.split(NOUN[verb], t)[0])):
        return None
    spec = CATALOG[verb]
    keys = {i["key"]: i for i in spec["inputs"]}
    words = [(m.start(), m.end(), k) for k, rx in WORD.items() if k in keys for m in re.finditer(rf"\b(?:{rx})\b", t)]
    job, why, pairs = {}, {}, []
    nums = list(re.finditer(r"(?<![\w.])" + NUM, t))
    lead = bool(words and nums and min(words)[0] < nums[0].start())  # "chest 100, waist 88" or "100 chest, 88 waist": people keep to one order
    for j, n in enumerate(nums):
        for a, b, k in words:
            if a >= n.end():
                gap, text_between = a - n.end() + 15 * lead, t[n.end():a]
            elif b <= n.start():
                gap, text_between = n.start() - b + 1 + 15 * (not lead), t[b:n.start()]
            else:
                continue
            pairs.append((gap + 30 * len(re.findall(r"[,;]|\band\b", text_between)) + 30 * len(re.findall(r"\d", text_between)), j, k, _mm(n[1], n[2])))
    used = set()
    for cost, j, k, v in sorted(pairs):
        if cost < 45 and j not in used and k not in job:
            used.add(j)
            job[k] = _whole(v)
    for rx, v in COLOUR.items():
        if re.search(rf"\b(?:{rx})\b", t):
            job["colour"] = v
    for rx, (v, w) in NEAREST.items():
        if "colour" not in job and re.search(rf"\b(?:{rx})\b", t):
            job["colour"], why["colour"] = v, w
    odd = re.search(r"\b(white|cream|gr[ae]y|silver|green|olive|khaki|yellow|gold|orange|pink|purple)\b", t)
    if odd and "colour" not in job and not given:          # on an open part, a colour that isn't here changes nothing
        job["colour"], why["colour"] = "black", f"{odd[1]} is not one of the colours here yet"
    if re.search(r"\b(?:leather|suede|hide)\b", t):
        job["material"] = "leather"
    else:
        c = re.search(r"\b(twill|cotton|denim|canvas|wool|linen|fabric|cloth)\b", t)
        if c:
            job["material"] = "twill"
            if c[1] not in ("twill", "cotton"):
                why["material"] = f"{c[1]} is not one of the cloths here yet; cotton twill stands in for it"
    if not given and job.get("material") == "twill" and "colour" not in job:
        job["colour"], why["colour"] = "navy", "the twill here is navy unless another colour is asked for"
    if verb == "vest" and re.search(r"\b(?:round|crew)[- ]?neck\w*|\bround neckline", t):
        job["neckline"] = "round"
    elif verb == "vest" and re.search(r"\bv[- ]?neck\w*", t):
        job["neckline"] = "v"
    form = next((v for rx, v in FORM.items() if re.search(rf"\b(?:{rx})\b", t)), None)
    if form:
        job["form"] = form
    form = form or keys["form"]["default"]
    for rx, v in LENGTHS.items():
        if verb == "skirt" and "length_mm" not in job and re.search(rf"\b(?:{rx})\b", t):
            job["length_mm"], why["length_mm"] = v, "what that word usually means on a 168 cm figure"
    assumed = [{"key": k, "value": job[k], "why": w} for k, w in why.items()]
    if "form" not in job and not given:
        assumed.append({"key": "form", "value": form, "why": FORM_WHY.format("chest size" if verb == "vest" else "waist size")})
    unread, missing = [n[0].strip() for j, n in enumerate(nums) if j not in used], []
    if not given:          # a size nobody can be: said, and never used
        from .parse import _question
        from .words import length_unit
        for k in [k for k, v in job.items() if keys[k]["type"] == "number" and not keys[k]["min"] <= v <= keys[k]["max"]]:
            missing.append({"key": k, "question": _question(keys[k], job.pop(k), length_unit(verb, text)), "min": keys[k]["min"], "max": keys[k]["max"]})
        gone = {m["key"] for m in missing}
        if not gone:
            got = settle(verb, {**job, "form": form}, length_unit(verb, text))
            assumed += [{"key": k, "value": v, "why": w} for k, (v, w) in got.items()]
        assumed += [{"key": k, "value": round_size(k, i["default"], length_unit(verb, text), i["min"], i["max"]), "why": COMMON} for k, i in keys.items() if i["type"] == "number" and i["required"] and k not in job and k not in gone and k not in {a["key"] for a in assumed}]
    return {"verb": verb, "module": "garment", "job": job, "assumed": assumed, "missing": missing, "refused": None, "unread": unread,
            "unused": [f"{w[:1].upper()}{w[1:]}{', so this is ' + job[k] if k == 'colour' else ''}." for k, w in why.items() if "is not one of the" in w]}          # what was asked for and can't be had is said where it can be seen
