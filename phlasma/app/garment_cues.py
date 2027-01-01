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
NUM = r"(\d+(?:[.,]\d+)?)\s*(mm|cm|centimet(?:er|re)s?|millimet(?:er|re)s?|in(?:ch(?:es)?)?\b|\")?"


def _mm(v, unit):
    v = float(v.replace(",", "."))
    if unit:
        return v * (25.4 if unit[0] in 'i"' else 10.0 if unit[0] == "c" else 1.0)
    return v * 10.0 if v < 300 else v  # a tailor's bare number is centimetres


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
            job[k] = int(round(v)) if abs(v - round(v)) < 0.05 else round(v, 1)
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
    if verb == "vest" and "waist_mm" not in job:
        drop = 160 if form == "curved" else 120
        assumed.append({"key": "waist_mm", "value": job.get("chest_mm", 1000) - drop, "why": f"chest less {drop // 10} cm, the {'step' if form == 'curved' else 'regular drop'} in EN 13402-3"})
    if verb == "skirt" and "hip_mm" not in job:
        from ..garment.form import hip_for
        assumed.append({"key": "hip_mm", "value": round(hip_for(job.get("waist_mm", 760), "woman" if form == "curved" else "man")), "why": "the hip EN 13402-3 pairs with this waist" if form == "curved" else "waist and 12 cm, as on a straight figure"})
    if "form" not in job and not given:
        assumed.append({"key": "form", "value": form, "why": FORM_WHY.format("chest size" if verb == "vest" else "waist size")})
    assumed += [{"key": k, "value": i["default"], "why": "not in the request; a common starting value"} for k, i in keys.items() if i["required"] and k not in job]
    unread, missing = [n[0].strip() for j, n in enumerate(nums) if j not in used], []
    if not given:          # a size nobody can be: said, and never used
        from .parse import _question
        from .words import length_unit
        for k in [k for k, v in job.items() if keys[k]["type"] == "number" and not keys[k]["min"] <= v <= keys[k]["max"]]:
            missing.append({"key": k, "question": _question(keys[k], job.pop(k), length_unit(verb, text)), "min": keys[k]["min"], "max": keys[k]["max"]})
        gone = {m["key"] for m in missing}
        assumed = [a for a in assumed if a["key"] not in gone and not (a["key"] == "waist_mm" and "chest_mm" in gone) and not (a["key"] == "hip_mm" and "waist_mm" in gone)]
    return {"verb": verb, "module": "garment", "job": job, "assumed": assumed, "missing": missing, "refused": None, "unread": unread}
