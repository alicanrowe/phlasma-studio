"""Text -> tokens: numbers with units (mm, N, N mm, MPa, g, deg after conversion), metric screws, material and standard names, lemmatised words.
Shared by the parser and by schema.ground(), so both read the same numbers out of a sentence.

A token is a dict {"k": kind, "v": value, "raw", "a", "b", "u": unit as written or None}. Kinds are one capital letter (numbers and names) or "w" (word) or "p" (punctuation):
L length mm, C bare number, F force N, K mass g, T moment N mm, P pressure MPa, A angle deg, R spring rate N/mm, V speed mm/s, Q acceleration mm/s2, W rpm, O hours, Y power kW,
X cycles, E percent, Z temperature, I tolerance mm, J ratio, S metric screw "M5", U inch screw, N NEMA frame, M material words, H fit, B bearing number."""
import re

from .matdb_more import RECORDS

G0 = 9.80665                 # m/s2, standard gravity (CGPM 1901)
LB = 0.45359237              # kg, international pound (1959 agreement); 1 inch = 25.4 mm by the same agreement
LBF = LB * G0
UNITS = {                    # written form -> (kind, factor)
    "L": {"mm": 1, "millimeter": 1, "millimetre": 1, "mil": 0.0254, "thou": 0.0254, "cm": 10, "centimeter": 10, "centimetre": 10, "m": 1000, "meter": 1000, "metre": 1000,
          "um": 1e-3, "µm": 1e-3, "micron": 1e-3, "in": 25.4, "inch": 25.4, "inche": 25.4, '"': 25.4, "''": 25.4, "”": 25.4, "″": 25.4, "ft": 304.8, "foot": 304.8, "feet": 304.8},
    "F": {"n": 1, "newton": 1, "kn": 1000, "kilonewton": 1000, "lbf": LBF, "kgf": G0, "pound-force": LBF, "pounds-force": LBF},
    "K": {"kg": 1000, "kilo": 1000, "kilogram": 1000, "kilogramme": 1000, "g": 1, "gram": 1, "gramme": 1, "lb": LB * 1000, "pound": LB * 1000, "oz": LB * 1000 / 16, "ounce": LB * 1000 / 16, "tonne": 1e6},
    "P": {"mpa": 1, "pa": 1e-6, "kpa": 1e-3, "gpa": 1e3, "bar": 0.1, "psi": LBF / 25.4 ** 2, "atm": 0.101325, "n/mm2": 1, "n/mm^2": 1},
    "A": {"deg": 1, "degree": 1, "°": 1}, "R": {"n/mm": 1, "n/m": 1e-3, "n/cm": 0.1, "lbf/in": LBF / 25.4, "lb/in": LBF / 25.4},
    "V": {"mm/s": 1, "mm/sec": 1, "m/s": 1000, "cm/s": 10, "mm/min": 1 / 60, "m/min": 1000 / 60, "in/s": 25.4}, "Q": {"mm/s2": 1, "mm/s^2": 1, "mm/s²": 1, "m/s2": 1000, "m/s^2": 1000, "m/s²": 1000},
    "W": {"rpm": 1, "rev/min": 1, "r/min": 1}, "O": {"h": 1, "hr": 1, "hour": 1}, "Y": {"kw": 1, "w": 1e-3, "watt": 1e-3, "kilowatt": 1, "hp": 0.745699872},
    "X": {"cycle": 1}, "E": {"%": 1, "percent": 1}, "Z": {"°c": 1, "°f": 1, "celsius": 1, "fahrenheit": 1, "degc": 1},
}
MOMENT = {"nm": 1000, "n.m": 1000, "n·m": 1000, "n*m": 1000, "n-m": 1000, "nmm": 1, "n-mm": 1, "n·mm": 1, "n.mm": 1, "knm": 1e6, "kn-m": 1e6, "ncm": 10, "n-cm": 10,
          "in-lb": LBF * 25.4, "in-lbf": LBF * 25.4, "lb-in": LBF * 25.4, "lbf-in": LBF * 25.4, "in-lbs": LBF * 25.4, "inch-pound": LBF * 25.4, "ft-lb": LBF * 304.8, "ft-lbs": LBF * 304.8,
          "ft-lbf": LBF * 304.8, "lb-ft": LBF * 304.8, "lbf-ft": LBF * 304.8, "foot-pound": LBF * 304.8}
FLAT = {u: (k, f) for k, d in UNITS.items() for u, f in d.items()}
FLAT.update({u: ("T", f) for u, f in MOMENT.items()})
FLAT.update({u + "s": v for u, v in list(FLAT.items()) if len(u) > 2 and u.isalpha() and not u.endswith("s")})
FLAT.update({"kgs": FLAT["kg"], "lbs": FLAT["lb"], "ins": FLAT["in"], "hrs": FLAT["hr"]})

_U = "|".join(sorted((re.escape(u) for u in FLAT), key=len, reverse=True))
_NUM = r"(?:\d+(?:\s+|-)\d+/\d+|\d+/\d+|\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\.\d+|\d+)"
_WORDNUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
            "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_VULGAR = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8"}
SCREWS = (1.6, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 27, 30, 33, 36, 42, 48)          # ISO 262 coarse sizes, M1.6 to M48 (first and second choice)

# what people write -> key of cad/materials.py, for the generator verbs. None: no record there; the request path looks the words up in matdb.py.
# The longer list comes first, by the names of more than one word it is known by ("grade 2 titanium", "douglas fir") and every wood: a bare "pet" or "a2" is left to the patterns below, and "plate" and "sheet" to the part.
_MORE = sorted({n.lower() for r in RECORDS for n in r["names"] if re.search("[a-z]{3}", n.lower()) and (" " in n or r["family"] == "wood") and not re.search(r"\b(?:plate|sheet|bar|rod|printed)\b", n.lower())}, key=len, reverse=True)
MATERIAL_WORDS = [
    (r"(?:" + "|".join(re.escape(n).replace(r"\ ", "[- ]").replace(r"\-", "[- ]") for n in _MORE) + r")(?![-\w]| ply)", None, None),
    (r"6061(?:[- _]?t6(?:51)?)?(?: alumin(?:i)?um(?: alloy)?)?|alumin(?:i)?um 6061(?:[- _]?t6(?:51)?)?", "6061_T6", "6061"),
    (r"(?:aisi |type |sus ?)?304(?: stainless(?: steel)?| ss)?|stainless(?: steel)? 304|304ss", "304_annealed", "304"),
    (r"(?:aisi |sae )?1018(?: (?:cold[- ]drawn|cold[- ]rolled))?(?: (?:carbon |mild )?steel)?", "1018_cold_drawn", "1018"),
    (r"(?:class )?8\.8(?: steel)", "8.8_steel", "8.8 steel"),
    (r"(?:aluminium|aluminum|alu)(?: (?:7075|5052|2024|5083|6082|6063|7050)(?:[- ]?[th]\d+)?)|(?:7075|5052|2024|5083|6082|6063|7050)(?:[- ]?[th]\d+)?(?: (?:aluminium|aluminum))?", None, None),
    (r"stainless(?: steel)? (?:316l?|304l)|(?:316l?|304l)(?: stainless(?: steel)?)?|(?:a36|s235|s355|en8|4130|4140|1045|a2|d2|o1)(?: (?:mild |tool )?steel)?|(?:spring|tool|hardened|galvani[sz]ed) steel", None, None),
    (r"(?:cold[- ](?:drawn|rolled) )(?:mild |carbon )?steel", "1018_cold_drawn", "cold-drawn steel"),
    (r"stainless(?: steel)?", "304_annealed", "stainless"), (r"(?:mild |carbon |low[- ]carbon )?steel", "1018_cold_drawn", "steel"), (r"alumin(?:i)?um(?: alloy)?|alloy aluminium", "6061_T6", "aluminium"),
    (r"(?:mic-?6|peek|pvdf|uhmw(?:pe)?|c?pvc|polypropylene|polysulfone|psu|pps|pei|ultem|noryl|monel|inconel|corten|zamak|micarta|garolite|g10|fr4|phenolic|nylatron|pla|petg|abs|asa|nylon|pa12(?:-cf)?|pa6|tpu|polycarbonate|pom|delrin|acetal|hdpe|ptfe|teflon|acrylic|plexiglass|plastic|resin|brass|bronze|copper|titanium|ti-6al-4v|magnesium|cast iron|"
     r"wood|(?:birch )?ply(?:wood)?|mdf|(?:(?:white|red|northern red) )?oak|(?:white )?ash|(?:black )?walnut|(?:hard |sugar |rock )?maple|(?:black |american )?cherry|(?:american |european )?beech|(?:southern yellow |southern |yellow |eastern white |white )?pine|birch|carbon fib(?:er|re)|rubber|silicone|glass|zinc)(?![-\w])", None, None),
]
_METAL_NAMES = re.compile("|".join(f"(?P<m{i}>{p})" for i, (p, _, _) in enumerate(MATERIAL_WORDS)), re.I)

_TOKEN = re.compile(rf"""
    (?P<tol>(?:\+\s*/\s*-|±|\+-)\s*(?P<tv>\d*\.?\d+)\s*(?P<tu>mm|in|inch|"|um|µm|deg|°)?)
  | (?P<usc>(?:\#\s?\d{{1,2}}(?:-\d{{2}})?\b|\d/\d{{1,2}}-\d{{2}}(?:\s*(?:unc|unf))?\b|\d+/\d+"?\s*(?:unc|unf)\b))
  | (?P<screw>m(?P<sd>\d+(?:\.\d+)?)(?:\s*[x×]\s*(?P<sl>\d+(?:\.\d+)?)(?!\d*\s*[x×])(?:\s*mm)?(?![\w/]))?(?![\w/]))
  | (?P<nema>nema[\s-]*(?P<nn>\d+)\b)
  | (?P<three_d>\b[23]-?d\b)
  | (?P<fit>\b(?:h[6-9]|g6|n7|p7|js?7|k7|m7)\b)
  | (?P<bearing>\b(?P<bn>6[0-3]\d{{1,2}})(?=(?:[- ]?(?:2?rs|zz|2z))?\s+(?:ball\s+|deep\s+groove\s+)*bearings?\b)(?:[- ]?(?:2?rs|zz|2z))?)
  | (?P<ratio>\b(?P<r1>\d+(?:\.\d+)?)\s*:\s*(?P<r2>\d+(?:\.\d+)?)\b)
  | (?P<num>(?P<nv>{_NUM})(?P<gap>[\s-]*)(?P<nu>{_U})?(?![a-z0-9]|\.\d))
  | (?P<numx>(?P<xv>{_NUM})(?=\s*x))
  | (?P<op><=|>=|≤|≥|<|>|=)
  | (?P<times>[x×](?=[\s\d"m]))
  | (?P<dia>[øØ⌀])
  | (?P<word>[a-z][a-z']*(?:-[a-z][a-z']*)*)
  | (?P<punct>[.,;:()/&+!?\n-])
  | (?P<other>\S)
""", re.X | re.I)
_IN_PREP = re.compile(r"\s+(?:an?|the|my|our|each|both|total|line|all|this|that|between|one|two|it|its|place|series|parallel|plane|front|order|to|from\s+the\s+(?:top|front)|alumin\w*|steel|stainless|mild|6061|304|1018|pla|petg|abs|plastic|brass|any)\b", re.I)


def number(s):
    """'1,200' '3.5' '1/4' '1 1/2' '1-1/2' -> float"""
    s = s.replace(",", "").strip()
    m = re.fullmatch(r"(?:(\d+)[\s-]+)?(\d+)/(\d+)", s)
    if m:
        return float(m[1] or 0) + float(m[2]) / float(m[3]) if float(m[3]) else float("nan")
    return float(s)


def _words_to_numbers(t):
    """Number words to digits in a text of the same length is not possible, so spans are kept with a map: returns (text, map from new index to old index)."""
    big = r"(?=[- ](?:met(?:er|re)|foot\b|kilo|newton|pound|millimet|centimet|mm\b|cm\b|kg\b|lbs?\b|ounce|oz\b|tonne|ton\b|gram))"
    subs = [(r"\b(?:an? |one )?(?:quarter(?:[- ]of)?(?:[- ]an?)?)(?=[- ](?:kilo|pound|lb\b|ounce|oz\b|kg\b|tonne|ton\b))", "0.25"), (r"\bhalf(?:[- ]an?)?" + big, "0.5"), (r"\b(?:one and a half|one-and-a-half)" + big, "1.5"), (r"\b(?:an? |one )?(met(?:er|re)|foot|kilo|pound) and a half\b", lambda m: "1.5 " + m[1]), (r"\b(?:an? |one )?inch and a quarter\b", "1.25 inch"),
            (r"\b(two|three|four|five|six) and a half\b", lambda m: f"{_WORDNUM[m[1].lower()]}.5"), (r"\b(two|three|four|five|six) and a quarter\b", lambda m: f"{_WORDNUM[m[1].lower()]}.25"),
            (r"\b(" + "|".join(_WORDNUM) + r")(?= \d+/\d)", lambda m: f"{_WORDNUM[m[1].lower()]}\u200b"),          # "one 1/4 inch hole": a spelled number is a count, never 1 1/4
            (r"\b(?:one and a half|one-and-a-half)(?= inch)", "1.5"), (r"\b(?:an? |one )?inch and a half\b", "1.5 inch"), (r"\b(?:three[- ]quarters?)(?: of an)?(?=[- ]inch\b)", "3/4"), (r"\b(?:one[- ])?half(?:[- ](?:of )?an?)?(?=[- ]inch\b|[- ]in\b)", "1/2"),
            (r"\b(?:(an?|one|three|five|seven)[- ])(eighth|sixteenth)s?(?:[- ]of an)?(?=[- ]inch\b|[- ]in\b)", lambda m: f"{_WORDNUM.get(m[1].lower(), 1)}/{8 if m[2].lower() == 'eighth' else 16}"),
            (r"\b(?:an? |one[- ])?half(?:[- ](?:of )?an?)?(?=[- ](?:mm|millimet(?:er|re))\b)", "0.5"), (r"\b(?:an? |one[- ])?quarter(?:[- ]of an?)?(?=[- ](?:mm|millimet(?:er|re))\b)", "0.25"),
            (r"\b(?:an? |one[- ])?quarter(?:[- ]of an)?(?=[- ]inch\b|[- ]in\b)", "1/4"), (r"(?<=\bthe )(?:last|first|top|bottom|outer|inner|final|middle)(?= (?:inch|millimet(?:er|re)|centimet(?:er|re))\b)", "1"), (r"\b(?:an?|one)(?=[ -](?:inch|millimet|centimet|met(?:er|re)\b|foot\b(?! (?:plate|pad|print))|newton|kilo\b|kilonewton|kilogram|pound|tonne))", "1"), (r"\b(?:a )?pair of\b|\ba couple(?: of)?\b", "2"), (r"\bhalf a dozen\b", "6"), (r"\ba dozen\b", "12"),
            (r"\b(?:an?|one) hundred\b", "100"), (r"\b(" + "|".join(_WORDNUM) + r") hundred\b", lambda m: str(100 * _WORDNUM[m[1].lower()])),
            (r"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[- ](one|two|three|four|five|six|seven|eight|nine)\b", lambda m: str(_WORDNUM[m[1].lower()] + _WORDNUM[m[2].lower()])),
            (r"\bone(?= (?:m?\d|hole|bolt|screw|single|clearance|tapped|threaded|counter|through|slot))", "1"), (r"\b(" + "|".join(w for w in _WORDNUM if w != "one") + r")\b", lambda m: str(_WORDNUM[m[1].lower()])),
            ("[" + "".join(_VULGAR) + "]", lambda m: " " + _VULGAR[m[0]])]
    out, idx = t, list(range(len(t) + 1))
    subs.append((r"(?<=\d)(?= \d+/\d+ ?(?:in|inch|\")? ?(?:[a-z]+ ){0,2}(?:bolts|screws|holes|studs)\b)", "\u200b"))          # "2 3/8 inch bolts" is two bolts, not 2 3/8 inch: a zero-width mark keeps the two numbers apart
    for pat, rep in subs:
        new, ni, last = [], [], 0
        for m in re.finditer(pat, out, re.I):
            r = rep(m) if callable(rep) else rep
            new.append(out[last:m.start()]); ni += idx[last:m.start()]
            new.append(r); ni += [idx[m.start()]] * len(r)
            last = m.end()
        out, idx = "".join(new) + out[last:], ni + idx[last:]
    return out, idx


def lemma(w):
    w = w.lower().replace("’", "'")
    irregular = {"feet": "foot", "axes": "axis", "radii": "radius", "lies": "lie", "centre": "center", "centres": "center", "centers": "center", "centred": "centered", "metre": "meter", "aluminium": "aluminum", "chamfered": "chamfer",
                 "filleted": "fillet", "rounded": "round", "grey": "gray", "threaded": "tapped", "gusseted": "gusset", "ribbed": "rib", "l-shaped": "l-shape", "u-shaped": "u-shape", "diam": "diameter", "dia": "diameter", "mounted": "mount", "mounting": "mount", "mounts": "mount", "bolted": "bolt", "bolting": "bolt", "screwed": "screw",
                 "screwing": "screw", "bushes": "bushing", "bush": "bushing", "bushings": "bushing", "wallmount": "wall-mount", "carries": "carry", "carrying": "carry", "holding": "hold", "supporting": "support", "supports": "support", "hanging": "hang", "hung": "hang",
                 "attached": "attach", "fixed": "fix", "fastened": "fasten", "spaced": "space", "spacing": "spacing", "ribs": "rib", "taking": "take", "bearing": "bearing", "pipes": "pipe", "thickness": "thickness", "clearance": "clearance"}
    w = w.removesuffix("'s") if w not in ("it's", "that's", "let's", "where's", "here's", "what's") else w
    if w in irregular:
        return irregular[w]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is", "'s")):
        w = w[:-3] + "y" if w.endswith("ies") and len(w) > 4 else w[:-2] if w.endswith(("shes", "ches", "xes", "sses")) else w[:-1]
    return irregular.get(w, w)


def tokenize(text):
    """-> [token]. Chains such as `60 x 40 mm` give the unit to every number in the chain; `4x`, `4 off` stay bare numbers."""
    t = text.replace("’", "'").replace("–", "-").replace("—", " ; ").replace("“", '"') if len(text.replace("—", "-")) == len(text) else text
    t, idx = _words_to_numbers(t)
    if len(idx) <= len(t):
        idx += [len(text)] * (len(t) + 1 - len(idx))
    toks, i = [], 0

    def put(k, v, a, b, u=None):
        toks.append({"k": k, "v": v, "raw": t[a:b].strip(), "a": a, "b": b, "u": u})
    while i < len(t):
        if t[i] in " \t\r\u200b":
            i += 1
            continue
        mm = _METAL_NAMES.match(t, i) if (i == 0 or not (t[i - 1].isalnum() or t[i - 1] in ".#/")) else None
        if mm and mm.end() > i and not (mm.end() < len(t) and (t[mm.end()].isalnum() or re.match(r"\.\d|\s*(?:mm|n|kg|lb|rpm|x|g|cm|hour|h)\b", t[mm.end():], re.I))):
            j = int(mm.lastgroup[1:])
            put("M", MATERIAL_WORDS[j][1], i, mm.end(), MATERIAL_WORDS[j][2])
            i = mm.end()
            continue
        m = _TOKEN.match(t, i)
        if not m:
            i += 1
            continue
        g, a, b = m.groupdict(), i, m.end()
        if g["tol"]:
            put("I", float(g["tv"]), a, b, g["tu"])
        elif g["usc"]:
            put("U", g["usc"], a, b)
        elif g["screw"]:
            d = float(g["sd"])
            put("S", f"M{d:g}", a, b)
            if g["sl"]:
                x = float(g["sl"])
                toks[-1]["pitch" if x <= 0.25 * d else "len"] = x          # coarse pitches are 0.12 to 0.2 d (ISO 262)
        elif g["nema"]:
            put("N", int(g["nn"]), a, b)
        elif g["three_d"]:
            put("w", "3d" if g["three_d"][0] == "3" else "2d", a, b)
        elif g["fit"]:
            put("H", g["fit"].upper(), a, b)
        elif g["bearing"]:
            put("B", g["bn"], a, b)
        elif g["ratio"]:
            put("J", float(g["r1"]) / float(g["r2"]) if float(g["r2"]) else float("nan"), a, b)
            toks[-1]["pair"] = [float(g["r1"]), float(g["r2"])]
        elif g["num"] or g["numx"]:
            s, u = g["nv"] or g["xv"], g["nu"]
            val = number(s)
            if u and u.lower() in ("in", "a", "h", "w", "g", "m", "n") and g["gap"].strip(" ") == "" and g["gap"]:
                after = t[b:]
                if u.lower() == "in" and _IN_PREP.match(after) and "/" not in s:
                    u, b = None, a + len(s)
            if u and u.lower() == "n" and re.match(r"[\s·*-]?m(m?)\b(?!/)", t[b:]):          # "5 N m"
                e = re.match(r"[\s·*-]?m(m?)\b", t[b:])
                u, b = "n-mm" if e[1] else "n-m", b + e.end()
            if u and u.lower() in ("newton", "newtons") and re.match(r"[\s-]met(?:er|re)s?\b", t[b:], re.I):
                u, b = "n-m", b + re.match(r"[\s-]met(?:er|re)s?\b", t[b:], re.I).end()
            if u and u.lower() in ("pound", "pounds", "lb", "lbs") and re.match(r"[\s-](?:of )?force\b", t[b:], re.I):
                u, b = "lbf", b + re.match(r"[\s-](?:of )?force\b", t[b:], re.I).end()
            if u and u.lower() in ("°", "deg", "degree", "degrees") and re.match(r"\s?[cf]\b", t[b:], re.I):
                u, b = "°c", b + re.match(r"\s?[cf]\b", t[b:], re.I).end()
            if u is None and "/" in s and re.match(r" (?:dia\w* |clearance |round |through |tapped )*(?:holes?|bores?)\b", t[b:], re.I):          # "two 3/8 holes": a fraction is inches
                u = "in"
            if u is None:
                put("C", val, a, a + len(s))
                b = a + len(s)
            else:
                k, f = FLAT[u.lower()] if u.lower() in FLAT else FLAT[u.lower().rstrip("s")]
                put(k, val * f, a, b, u.lower())
            toks[-1]["n"] = val
        elif g["times"]:
            put("w", "x", a, b)
        elif g["dia"]:
            put("w", "diameter", a, b)
        elif g["op"]:
            put("w", {"≤": "<=", "≥": ">=", "<": "<=", ">": ">="}.get(g["op"], g["op"]), a, b)
        elif g["word"]:
            put("w", lemma(g["word"]), a, b)
        else:
            put("p", m[0], a, b)
        i = max(b, i + 1)
    _chains(toks)
    for k in toks:
        k["a"], k["b"] = idx[k["a"]], idx[min(k["b"], len(idx) - 1)] if k["b"] < len(idx) else len(text)
    return toks


def _isx(t):
    return t["k"] == "w" and t["v"] in ("x", "by")


def _chains(toks):
    """60 x 40 mm, 100x60x6, 60 by 40 mm, `between 3 and 5 mm`, `3 or 4 mm`: numbers without a unit take the unit that follows in the chain."""
    i = 0
    while i < len(toks):
        if toks[i]["k"] not in "CL":
            i += 1
            continue
        j = i
        while j + 2 < len(toks) and _isx(toks[j + 1]) and toks[j + 2]["k"] in "CL":
            j += 2
        if j > i:
            ch = toks[i:j + 1:2]
            last = next((c for c in reversed(ch) if c["u"]), None)
            nxt = toks[j + 1]["v"] if j + 1 < len(toks) else None
            count = (len(ch) == 2 and ch[0]["k"] == "C" and ch[0]["v"] == int(ch[0]["v"]) and ch[0]["v"] <= 24 and nxt in ("hole", "bolt", "screw", "clearance", "diameter", "through", "tapped", "drilled", "pin", "countersunk")
                     and ch[1]["v"] < 40)
            if last and not count:
                for c in ch:
                    if c["k"] == "C":
                        c.update(k="L", v=c["v"] * FLAT[last["u"]][1], u=last["u"], inherit=True)
        i = j + 1
    for i in range(len(toks) - 2):          # "between 3 and 5 mm", "3 to 5 mm", "3 - 5 mm"
        a, m, b = toks[i], toks[i + 1], toks[i + 2]
        if a["k"] == "C" and m["v"] in ("and", "to", "or", "-") and b["u"] and b["k"] != "C" and (m["v"] != "and" or (i and toks[i - 1]["v"] == "between")):
            a.update(k=b["k"], v=a["v"] * FLAT[b["u"]][1], u=b["u"], inherit=True)


NUMERIC = "LCFKTPARVQWOYXEZI"


def quantities(text):
    """the tokens of `text` that are numbers or carry one (screws, NEMA frames, bearings, ratios)"""
    return [t for t in tokenize(text) if t["k"] in NUMERIC + "SUNBJ"]
