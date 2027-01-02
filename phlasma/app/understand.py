"""A made part's request as a person wrote it: what can be left out without changing the part, what is unclear, and the one question to ask about it.

phlasma.request.parse takes only what it knows and names the rest; it stays that strict. This stands in front of it and decides, word by word, what the rest is:

    a word that doesn't change the part ("nice", the oak of somebody's shelf)    left out, and said so in one line (`unused`)
    a number, or a word that could change the part ("waterproof", "with a lip")   one question, with the words marked where they stand (`unclear`) and the same request without them (`rest`)
    a size that isn't there ("how thick?")                                        the part is read all the same, with that one value left open (`missing`)

A number is never left out. Nothing here guesses one: a value left open is None in the job, and make_spec.resolve refuses to build until it is filled."""
import re

from .looks import MORE

UNIT = r"(?:mm|cm|m|in|inch(?:es)?|ft|\"|n|kn|kg|lbs?|pounds?|newtons?|kilos?)"
# ---------------------------------------------------------------- words that don't change the part
LOOKS = r"nice|nicer|cute|pretty|beautiful|lovely|elegant|sleek|modern|rustic|classy|fancy|handsome|attractive|cool|awesome|great|perfect|tidy|neat|stylish|minimalist|discreet|unobtrusive|cheap|inexpensive|affordable|funky|little|small|tiny|big|large"
STRONG = r"very strong|really strong|strong|sturdy|heavy[- ]duty|heavy|robust|solid-looking|beefy|tough"
COLOUR = r"black|white|grey|gray|red|blue|green|yellow|orange|purple|pink|brown|silver|matte|matt|glossy|shiny"
WOODS = "oak, ash, walnut, maple, cherry, beech, birch, hickory, mahogany, teak, poplar, pine, fir, spruce, cedar and birch plywood"
WOOD = r"wooden|wood|timber|solid oak|oak|walnut|pine|ash|birch|beech|cherry|maple|mahogany|teak|bamboo|cedar|spruce|poplar|elm|chestnut|plywood|ply|mdf|chipboard|glass|marble|granite|slate|stone|ceramic|porcelain|leather|wicker"
THINGS = r"shel(?:f|ves)|shelving|table|tabletop|desk|bench|workbench|worktop|countertop|door|wall|post|beam|board|cabinet|cupboard|drawer|wardrobe|bookcase|bookshelf|furniture|frame|chair|stool|bed|fence|gate|mirror|picture|floor|panel|panelling|cladding|stud|joist|rail|handrail|pole|rod|dowel|handle|sign|box|unit|sideboard|mantel|mantelpiece|stair|stairs|lid|top"
PLACES = r"garage|workshop|kitchen|bathroom|bedroom|living room|hallway|basement|cellar|attic|loft|studio|office|garden shed|shed|pantry|nursery"
DEVICES = r"raspberry pi|arduino|camera|webcam|i?phone|smartphone|ipad|tablet|laptop|monitor|television|tv|speaker|router|microphone|projector|printer|drill|guitar|bicycle|bike|headphones"
AHEAD = r"\b(?:for|to|on|onto|into|under|against|of|from|hold(?:s|ing)?|carr(?:y|ies|ying)|support(?:s|ing)?|through)\s+(?:(?:an?|the|my|our|his|her|their|some|two|three|several|big|small|old|new|heavy|long|little|large|deep|wide|thick|\d+(?:\.\d+)?\s*(?:mm|cm|m|in|inch(?:es)?|kg|lbs?)?)\s+)*$"
# words that could change the shape, what it is made of or what has to be checked: never left out without asking
COULD = re.compile(r"water|air ?tight|seal|gasket|leak|hinge|curv|bent|bend|twist|taper|hollow|knurl|dovetail|hex|octag|pentag|oval|ellip|triang|trapez|dome|spher|con(?:e|ic)|spiral|helic|wav[ey]|hook|clip|snap|magnet|thread|keyhole|key ?way|spline|groove|notch|relief|engrav|emboss|logo|letter|perforat|mesh|grill|vent|handle|\blegs?\b|feet|foot|"
                   r"stack|adjust|fold|slid|rotat|swivel|flex|spring|insulat|fire|heat|temperature|hot|cold|freez|food|outdoor|outside|marine|salt|rust|corros|chemical|acid|vibrat|shock|impact|dynamic|cyclic|fatigue|earthquake|child|baby|bab(?:y|ies)|safe|lift|crane|climb|person|people|human|stand|overhead|sharp|round|angle|slop|slant|offset|asymm|mirror|left|right|double|triple|twice|half|"
                   r"thin|thick|wide|narrow|tall|short|long|deep|shallow|flush|tolerance|draft|accura|precis|\bnot?\b|without|never|except|only|instead|usual|same|previous|last|lid|cover|rib|gusset|flange|lip|rim|slot|pocket|recess|boss|chamfer|fillet|radius|weld|glue|insert|nut|washer|corner|edge|side|top|bottom|middle|centre|center|end|between|apart|each|every|both|row|grid|circle|pattern|hole|screw|bolt|pin|peg|bore|tube|pipe|channel|cable|wire|"
                   r"grade|alloy|metal|steel|alumin|plastic|resin|rubber|silicone|foam|carbon|titan|wood|light|stiff|rigid|soft|hard|strong|weight|load|force|pressure|torque|other|another|second", re.I)
PLACE = re.compile(r"[a-z]{3,}(?:board|wall|room|house|shop|yard|barn|hut|wardrobe|cupboard)s?", re.I)          # pegboard, greenhouse, slatwall: where it goes, whatever word it begins with
LEAD = re.compile(r"\b(?:with|has|have|having|plus|including|and|made (?:of|from|out of)|made in|in|out of)\s+(?:(?:an?|the|some|one|two|three|four|five|six|\d+)\s+)?$", re.I)
MADE_OF = re.compile(r"\b(?:made (?:of|from|out of|in)|in|out of)\s+(?:solid\s+)?$", re.I)
SMALL = "no one two three four five six seven eight nine ten eleven twelve".split()


def _q(w):
    return f"\u201c{w}\u201d"


def _list(ws):
    from .words import joined
    return joined([_q(w) for w in dict.fromkeys(ws)])


def blank(t, a, b):
    """the same text with a stretch of it empty, so every place in it stays where it was"""
    return t[:a] + " " * (b - a) + t[b:]


def trim(text):
    """(the text without the words that don't change the part, [(word, why it could go)]): only words that are sure to be about looks, about the place, or about something else than the part"""
    t, out = text, []

    def take(rx, why, ok=lambda m: True, keep=False):
        nonlocal t
        for m in re.finditer(rf"(?<![\w-])(?:{rx})(?![\w-])", t, re.I):
            if ok(m):
                out.append((m.start(), m[0], why))
                t = t if keep else blank(t, *m.span())
    n = _counted(text)
    if n:
        t = blank(t, *n.span("n"))
    take(DEVICES, "device", lambda m: re.search(AHEAD, t[:m.start()], re.I) or re.match(r"\s+(?:mount(?:ing)?|holder|bracket|plate|box|case|tray)\b", t[m.end():], re.I), keep=True)
    take(WOOD, "other", lambda m: re.search(AHEAD, t[:m.start()], re.I) and re.match(rf"\s+(?:[a-z]+\s+)?(?:{THINGS})s?\b", t[m.end():], re.I))
    take(r"bronzes?|sculptures?|statues?|statuettes?|figurines?|busts?|vases?|trophy|trophies|lamps?|clocks?", "other", lambda m: re.search(r"\b(?:for|to hold|holding|that holds|under|to display|displaying)\s+(?:(?:an?|the|my|our|his|her|their|small|large|little|old|heavy|cast)\s+)+(?:[a-z]+\s+)?$", t[:m.start()], re.I) and not re.match(r"\s+(?:bar|plate|bush(?:ing)?|bearing|shaft|rod|tube|pipe|screw|bolt|sleeve|ring|post|pole|frame|bracket)\b", t[m.end():], re.I))          # "for a bronze" is the thing that stands on it, not what it is made of
    take(LOOKS, "other", lambda m: not re.match(r"\s+(?:end|bore|hole|eye|one|gear|enough|radius|as)\b", t[m.end():], re.I) and not re.search(r"\b(?:as|how|too)\s+$", t[:m.start()], re.I))
    take(COLOUR, "other", lambda m: not re.match(r"\s+(?:pipe|oak|walnut|iron|oxide|anodi|zinc)", t[m.end():], re.I))
    take(PLACES, "other", keep=True)
    if re.search(r"\d\s*(?:kg|kilos?|kilograms?|n|newtons?|kn|lbs?|pounds?|lbf|kgf)\b", t, re.I):          # without a load, how strong is a question
        take(STRONG, "load", lambda m: not re.match(r"\s+(?:enough|as|wall|plate)\b", t[m.end():], re.I))
    if re.search(r"\b(?:box|case|enclosure|tray|housing|tub)\b", t, re.I):
        take(r"(?:(?:and|with|plus)\s+)?(?:an?\s+|its\s+)?(?:matching\s+|separate\s+|removable\s+)?lid", "lid", lambda m: not re.search(r"\b(?:no|without|for)\s+(?:an?\s+)?$", t[:m.start()], re.I) and not re.match(r"\s+(?:screws?|holes?|that|which|of)\b", t[m.end():], re.I))
    return t, out


def _counted(text):
    """the place where several alike are asked for: "two brackets", "3 identical plates" """
    m = re.match(rf"\s*(?:(?:please|i|we|need|want|would like|make|me|us|can you|could you|design|build|give)\s+)*(?P<n>\d+|{'|'.join(SMALL[2:])})\s+(?:(?:identical|equal|matching|of the same|same)\s+)?(?:[a-z]+\s+){{0,3}}?(?:plates|brackets|spacers|washers|boxes|flanges|hooks|holders|blocks|bushings|links|standoffs)\b", text, re.I)
    return m if m and _n(m["n"]) > 1 else None


def _n(w):
    return int(w) if w.isdigit() else SMALL.index(w.lower())


def notes(out, text):
    """what was left out, as sentences to stand beside the part"""
    by = {}
    for _, w, why in sorted(out):
        by.setdefault(why, []).append(re.sub(r"\s+", " ", w))
    say = []
    if by.get("other"):
        one = len(dict.fromkeys(by["other"])) == 1
        say.append(f"I left out {_list(by['other'])}; " + ("it doesn\u2019t" if one else "they don\u2019t") + " change the part.")
    if by.get("load"):
        say.append(f"I left out {_list(by['load'])}; the load you gave sets how strong it is.")
    if by.get("device"):
        from .words import joined
        say.append(f"I don\u2019t know the size of the {joined(list(dict.fromkeys(by['device'])))}, so only the sizes you gave count.")
    if by.get("lid"):
        say.append("I left out the lid; it would be a second part.")
    if by.get("unknown"):
        one = len(dict.fromkeys(by["unknown"])) == 1
        say.append(f"I don\u2019t know {_list(by['unknown'])}, so I left {'it' if one else 'them'} out. If {'it changes' if one else 'they change'} the part, say it another way.")
    n = _counted(text) and _n(_counted(text)["n"])
    if n:
        say.append(f"You asked for {SMALL[n] if n < len(SMALL) else n}. They are all alike, so this is the one to make {'twice' if n == 2 else f'{SMALL[n] if n < len(SMALL) else n} times'}.")
    return say


def loose(spec):
    """what was asked for by name and not by size"""
    what = [w for k, w in (("corner_radius", "how round the corners are"), ("fillet", "how round the inside corners are"), ("chamfer", "how wide the chamfer is"), ("rib", "how thick the rib is")) if any(f.get("kind") == k and f.get("value_mm") is None for f in spec.get("features") or [])]
    return [f"You didn\u2019t say {w}, so that is chosen here." for w in what]


# ---------------------------------------------------------------- what is unclear
def _find(w, text, near=None):
    """where a phrase stands in the text"""
    m = re.search(r"(?<!\w)" + r"[\s-]+".join(re.escape(x) for x in re.split(r"[\s-]+", w.strip()) if x) + r"(?!\w)", text, re.I) if w.strip() else None
    return m.span() if m else None


def _no(r):
    """[(what could not be used, why)] of the request module's answer"""
    out = []
    for w in ((r.get("job") or {}).get("spec") or {}).get("unsupported") or []:
        m = re.match(r"(.*?)\s*(?:\((.*)\))?$", w, re.S)
        out.append((m[1].strip(" ,.;"), m[2] or ""))
    return [x for n, x in enumerate(out) if x[0] and x not in out[:n]]


def harmless(r, t):
    """the unknown words of a refusal that only describe: [(a, b, word)], or None when anything in it could change the part"""
    no = _no(r)
    if not no or len(no) > 3:
        return None
    out = []
    for w, why in no:
        at = _find(w, t)
        if why or not at or not re.fullmatch(r"[A-Za-z][A-Za-z' -]*", w) or len(w.split()) > 2 or COULD.search(w) and not PLACE.fullmatch(w) or re.search(r"ed$", w) or LEAD.search(t[:at[0]]) or re.fullmatch(WOOD, w, re.I):
            return None
        out.append((*at, t[at[0]:at[1]]))
    return out


def _word(n):
    return SMALL[n] if 0 < n < len(SMALL) else f"{n}"


def question(w, why, t):
    """one unclear thing -> the question a person would ask about it"""
    m = re.match(r"material (.+)", w)
    at = _find(m[1] if m else w, t)
    name = m[1] if m else w
    of = sorted({v[0] for v in MORE.values() if re.search(rf"\b{re.escape(name)}\b", v[0], re.I)}) if m else []
    if of:          # a maker's name for a family, such as Inconel: the grade is what is missing
        name = re.search(re.escape(name), of[0], re.I)[0]
        return f"Which {name} should it be? I have figures for {'; '.join(of[:-1]) + ' and ' + of[-1] if len(of) > 1 else of[0]}."
    stuff = re.fullmatch("glass|marble|granite|slate|stone|ceramic|porcelain|leather|wicker", name, re.I)
    if re.fullmatch(WOOD, name, re.I) and not stuff:
        return ("Which wood should it be" if re.fullmatch("wooden|wood|timber", name, re.I) else f"Which material should it be? I have no figures for {_q(name)}. Of the woods") + (f"? I have figures for {WOODS}." if re.fullmatch("wooden|wood|timber", name, re.I) else f" I know {WOODS}.")
    if m or stuff or at and MADE_OF.search(t[:at[0]]) and re.fullmatch(r"[A-Za-z][A-Za-z -]*", w) and not COULD.search(w):
        return f"Which material should it be? I have no figures for {_q(name)}, but I do for aluminium, steel, stainless, brass, oak, birch plywood and the plastics people print with."
    m = re.match(r"(\d+) holes on a ([\d.]+) x ([\d.]+) pattern", w)
    if m:
        return f"How many holes are there, and where? A pattern of {m[2]} by {m[3]} mm has four, one at each corner, and I read {_word(int(m[1]))}."
    m = re.match(r"(\d+) holes in a (\d+) x (\d+) grid", w)
    if m:
        return f"How many holes are there? A grid of {m[2]} by {m[3]} has {int(m[2]) * int(m[3])}, and the text says {_word(int(m[1]))}."
    m = re.match(r"holes ([\d.]+) mm from the edges do not fit on ([\d.]+) x ([\d.]+) mm", w)
    if m:
        return f"How far in from the edges are the holes? {m[1]} mm leaves no room for them on {m[2]} by {m[3]} mm."
    m = re.match(r"two (materials|processes)$", w)
    if m:
        return f"Which {'material' if m[1] == 'materials' else 'way of making it'} should it be: {' or '.join(x.strip() for x in re.split(',| and ', why))}?"
    m = re.match(r"two different sizes along", w)
    if m:
        return f"Which size is right: {' or '.join(re.findall(r'[0-9.]+', why)) or 'the first or the second'} mm? Both are given for the same side."
    if w.startswith("one hole in one corner"):
        return "How far is the hole from each of the two edges at that corner?"
    if w == "walls thicker than the box":
        return "How thick are the walls? These leave no room inside."
    if w.startswith("NEMA"):
        return f"Which motor is it? I know the faces of NEMA 14, 17 and 23, not {w}."
    if re.search(r"\d", w):
        return f"What is {_q(w)} for? I couldn\u2019t tell which part of it has that size." if re.search(r"(?:mm|cm|in|\")$|^[\d.]+$", w, re.I) else f"What does {_q(w)} mean here? I can\u2019t use it as it stands."
    if at and COULD.search(w):
        return f"What should {_q(w)} change about the part? I can\u2019t make or check that yet."
    return f"What is {_q(w)}? I don\u2019t know how to make it."


def _join(no, t):
    """unclear pieces that stand side by side are one phrase: "7.3 mm" and "gizmo" -> "7.3 mm gizmo" """
    at = sorted({(_find(w.removeprefix("material "), t) or (1e9, 1e9), w, why) for w, why in no})
    out = []
    for p, w, why in at:
        if out and p[0] < 1e9 and out[-1][0][1] <= p[0] and not t[out[-1][0][1]:p[0]].strip() and not why and not out[-1][2]:
            a = out[-1][0][0]
            out[-1] = ((a, p[1]), t[a:p[1]], "")
        elif not (out and p[0] < 1e9 and p[0] >= out[-1][0][0] and p[1] <= out[-1][0][1]):
            out.append((p, w, why))
    return out


def cut(text, spans):
    """the request without some of its words, and without the "with a" that led to them"""
    t = text
    for a, b in sorted(spans, reverse=True):
        lead = re.search(r"(?:\s*,)?\s*(?:\b(?:and|with|plus|has|made (?:of|from|out of)|made in|in|out of)\s+)*(?:(?:an?|the|some|one|two|three)\s+)?$", t[:a], re.I)
        keep = bool(re.match(r"\s+[a-z]", t[b:], re.I)) and not re.match(r"\s+(?:and|with|for|that|on|in|at|,)\b", t[b:], re.I)          # an adjective: its noun still wants the words before it
        t = (t[:a] if keep else t[:lead.start()] if lead else t[:a]) + t[b:]
    t = re.sub(r"\s+([,.;])", r"\1", re.sub(r"\s{2,}", " ", t)).strip(" ,;")
    return re.sub(r"([,.;])(?:\s*[,;])+", r"\1", t)


# ---------------------------------------------------------------- before it is read
def odd(text):
    """a number that can't be a size, or two loads for one: (question, [(a, b)], {"text", "say"}) or None"""
    m = re.search(rf"(?:^\s*|[a-z,(]\s*|[x\u00d7]\s*)(?<!\bmm )(?<!\bcm )(?<!\bin )(?<!\w)(?P<q>[-\u2212]\d+(?:[.,]\d+)?(?:\s?{UNIT}\b)?)", text, re.I)
    if m and not re.search(r"(?:^|\n)\s*$", text[:m.start("q")]) and not re.match(r"\s*(?:\u00b0|deg|c\b|f\b)", text[m.end("q"):], re.I):
        w = m["q"]
        return f"What should {_q(w)} be? A size can\u2019t be less than nothing.", [m.span("q")], {"text": text[:m.start("q")] + w[1:] + text[m.end("q"):], "say": f"Use {w[1:]}"}
    F = r"(?:n|kn|newtons?|kg|kgs|kilos?|kilograms?|lbs?|pounds?|lbf|kgf)"
    m = re.search(rf"(?<![\w.,])(?:between\s+)?(?P<a>\d+(?:\.\d+)?)\s*(?:{F})?\s*(?:to|-|\u2013|or|and(?=\s*\d+(?:\.\d+)?\s*{F}\b))\s*(?P<b>\d+(?:\.\d+)?)\s*(?P<u>{F})\b", text, re.I)
    if m and (re.match(r"between|\d", m[0], re.I)) and not (re.search(r"\band\b", m[0], re.I) and not m[0].lower().startswith("between")) and float(m["a"]) != float(m["b"]) and float(m["a"]) > 0:
        hi = max(m["a"], m["b"], key=float)
        u = m["u"]
        return f"Which load should it hold, {m['a']} or {m['b']} {u}? The larger one is the safe choice.", [m.span()], {"text": text[:m.start()] + f"{hi} {u}" + text[m.end():], "say": f"Use {hi} {u}"}
    return None


def bar(text):
    """a plain round shaft, with no load, speed or bearing said: (refusal, [(a, b)], rest) or None"""
    low = text.lower()
    if not re.search(r"\b(?:shaft|axle|round bar)\b", low) or re.search(r"\bbearings?\b|\brpm\b|\bturn|\bspin|\bload|\bcarr|\bhold|\btorque|\d\s*(?:k?n|kgs?|lbs?|hours?|h)\b|\bkey|\bfor an?\b|\bbracket|\bplate|\bcollar|\bsupport", low):
        return None
    d = re.search(rf"(\d+(?:\.\d+)?)\s*(mm|cm|in)?\s*(?:dia(?:meter)?|od|round|thick)\b|\b(?:dia(?:meter)?|od)\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*(mm|cm|in)?", low)
    n = re.search(r"(\d+(?:\.\d+)?)\s*(mm|cm|in)?\s*long\b|\blength\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*(mm|cm|in)?", low)
    h = re.search(r"(\d+(?:\.\d+)?)\s*(mm|cm|in)?\s+(?:\w+\s+)?(?:hole|bore)\b(?:\s+(?:through|down|in|along)\s+(?:the\s+|its\s+)?(?:middle|cent(?:er|re)|length))?", low)
    if not d or not n:
        return None
    say = lambda m: f"{m[1] or m[3]} {(m[2] if m[1] else m[4]) or 'mm'}"
    if not h:
        return f"That is a plain round bar: cut {say(n)} from {say(d)} stock. If it turns in bearings, say the load on it and how fast it turns.", [], None
    metal = re.search(r"\b(stainless(?: steel)?|steel|alumini?um|brass|bronze)\b", low)
    return "Does the hole run along the shaft, or across it? I can make it along. Across it I can\u2019t yet.", [h.span()], {"text": f"A {metal[1] + ' ' if metal else ''}spacer {say(d)} outside, {h[1]} {h[2] or 'mm'} hole, {say(n)} long", "say": "Along it"}


# ---------------------------------------------------------------- a size that isn't there
GAPS = {  # the request module's question -> [(words that stand in for the answer, [(label of the value they fill, its own question)])], tried in turn
    "thickness": [(", 5 mm thick", [(r"^Thickness", "How thick is it?")])],
    "length": [(", 37 mm long", [(r"^(?:Length|Height|Thickness)$", "How long is it?")])],
    "bore": [(", 8 mm hole", [(r"^(?:Hole diameter|Bore|Hole)$", "How big is the hole?")])],
    "load.reach": [(" at 100 mm from the wall", [(r"^Distance from", "How far out does the load sit?")])],
    "load": [(", holds 100 N", [(r"^Load$", "How much does it have to hold?")]), (", holds 100 N at 100 mm from the wall", [(r"^Load$", "How much does it have to hold, and how far out?"), (r"^Distance from", "How far out does the load sit?")])],
    "size": [(", 100 x 60 mm", [(r"^Length$", "How long and how wide is it?"), (r"^Width$", "How wide is it?")]), (", 100 x 60 x 5 mm", [(r"^Length$", "How long, how wide and how thick is it?"), (r"^Width$", "How wide is it?"), (r"^Thickness", "How thick is it?")]), (", 100 x 60 x 40 mm outside", [(r"^Length$", "How long, wide and high is it?"), (r"^Width$", "How wide is it?"), (r"^Height$", "How high is it?")])],
    "screw": [(None, [(r"Hole diameter$", "How big are the holes?")])]}


def gaps(r, t, text, read):
    """the same part with its missing sizes left open, or None when more than sizes is missing"""
    from . import make_spec
    miss = [m["key"] for m in r.get("missing") or []]
    keys = ["screw" if re.fullmatch(r"interfaces\.\w+\.screw", k) else k for k in miss]
    if not keys or any(k not in GAPS for k in keys) or _no(r):
        return None
    tries = [(t, [])]
    for k in dict.fromkeys(keys):
        more = []
        for s, asks in tries:
            for words, want in GAPS[k]:
                s2 = s.rstrip(" .,;") + words if words else re.sub(r"(?<!\w)((?:drill(?:ed)?|mounting|fixing|screw|bolt)\s+)?holes?\b", lambda m: "6 mm " + m[0], s, count=1)
                more.append((s2, asks + want))
        tries = more
    for s, asks in tries:
        try:
            q = read(s)
        except Exception:  # noqa: BLE001 - a filled-in sentence that makes no sense: the plain question stands
            continue
        if q.get("verb") != "make" or q.get("refused"):
            continue
        a = make_spec.reading(_as(q, text), text)
        if a.get("refused"):
            continue
        a["missing"] = []
        for rx, ask in asks:
            i = next((i for i in a["inputs"] if re.search(rx, i["label"]) and i["type"] == "number" and i["key"] not in [m["key"] for m in a["missing"]]), None)
            if i is None:
                break
            _open(a, i, "How thick is it?" if ask == "How long is it?" and i["label"] == "Thickness" else ask)
        else:
            for i in a["inputs"]:          # a box's inside follows from the outside that isn't there yet
                if i["label"].startswith("Inside ") and i["source"] == "assumed" and any(m["key"].startswith("size_") for m in a["missing"]):
                    i["value"] = None
            return a
    return None


def _open(a, i, ask):
    """one value of a reading left for the person to fill"""
    i.update(value=None, source="assumed", why=ask)
    a["job"][i["key"]] = None
    a["missing"].append({"key": i["key"], "question": ask})
    a["assumed"] = [x for x in a["assumed"] if x["key"] != i["key"]]


def _as(r, text):
    """the reading of a tidied text, kept under the person's own words"""
    spec = (r.get("job") or {}).get("spec")
    if isinstance(spec, dict) and "text" in spec:
        r = {**r, "job": {**r["job"], "spec": {**spec, "text": text}}}
    return r


def too_big(a):
    """a hole that is wider than its plate, or a pattern that hangs over the edge, is asked about before anything is made"""
    spec = a["job"]["spec"]
    if spec.get("solid"):
        return
    size = {k: v.get("eq") for k, v in (spec.get("size_mm") or {}).items()}
    by = {i["key"]: i for i in a["inputs"]}
    for n, f in enumerate(spec.get("interfaces") or []):
        x, y, d = size.get("x"), size.get("y"), f.get("d_mm") or (float(f["screw"][1:]) if f.get("screw") else 0)
        if str(f.get("normal"))[1:] != "z" or not x or not y or f.get("kind") not in ("bore", "bolt_pattern"):
            continue
        if f["kind"] == "bore" and d and d >= min(x, y) and f"i{n}_d" in by:
            _open(a, by[f"i{n}_d"], f"How big is the hole? {d:g} mm doesn\u2019t fit in a part {min(x, y):g} mm wide.")
        for q, w in (("dx", x), ("dy", y)):
            v = f.get(q)
            if f["kind"] == "bolt_pattern" and v and f"i{n}_{q}" in by and v * ((f["count"] - 1) if f.get("layout") == "line" else 1) + d >= w:
                _open(a, by[f"i{n}_{q}"], f"How far apart are the holes? {v:g} mm runs over the edge of a part {w:g} mm across.")
        if f["kind"] == "bolt_pattern" and f.get("bcd_mm") and f["bcd_mm"] + d >= min(x, y) and f"i{n}_bcd" in by:
            _open(a, by[f"i{n}_bcd"], f"How big is the circle the holes sit on? {f['bcd_mm']:g} mm runs over the edge of a part {min(x, y):g} mm across.")


# ---------------------------------------------------------------- all of it
def _ask(say, spans, rest, part=True):
    return {"verb": None, "module": None, "job": {}, "assumed": [], "missing": [], "unread": [], "refused": say, "part": part, "unclear": [list(p) for p in spans if p[0] < 1e9], "rest": rest}


def request(text, read):
    """the request as the window takes it: a reading, or a question with `unclear` and `rest`; None when `read` has nothing to say about it. `part`: was the part itself understood"""
    from . import make_spec
    bare = re.sub(r"(?<=\d)((?:\s*mm)?)\s*[x\u00d7]\s*0(?:\.0+)?\s*(mm|cm|in)\b", lambda m: f"{m[1]} {m[2]}" if not m[1] else m[1], text)          # "100 x 50 x 0 mm": no thickness at all, so it is asked for
    t, out = trim(bare)
    asked = odd(text)
    if asked:
        ok = read(trim(asked[2]["text"])[0])
        if ok.get("verb") == "make" and any(q.get("key") != "part" for q in ok.get("missing") or [{}]):
            return _ask(*asked)
    for _ in range(3):
        r = read(t)
        if r.get("verb") != "make" or not isinstance(r.get("job"), dict):
            return None
        more = harmless(r, t) if r.get("refused") and not any(q.get("key") == "part" for q in r.get("missing") or []) else None
        if not more:
            break
        for a, b, w in more:
            t = blank(t, a, b)
            out.append((a, w, "unknown"))
    if not r.get("refused"):
        a = make_spec.reading(_as(r, text), text)
        if a.get("refused"):
            return {**a, "part": True}
        if not a["job"]["spec"].get("loads") and re.search(r"\b(?:shel(?:f|ves)|wall bracket|hold|support|hook)", t, re.I) and re.search("bracket|hook", str(a["job"]["spec"].get("name"))) and not any(re.search("hickness", i["label"]) for i in a["inputs"]):          # made to carry something, and how much isn't said
            a = gaps({"missing": [{"key": "load"}]}, t, text, read) or a
        too_big(a)
    else:
        if any(q.get("key") == "part" for q in r.get("missing") or []):
            return None
        a = gaps(r, t, text, read)
    if a:
        a["unused"] = notes(out, text) + loose(a["job"]["spec"])
        return a
    no = _join(_no(r), t)
    if not no:
        return _ask(r["missing"][0]["question"], [], None) if r.get("missing") else None
    spans = [p for p, _, _ in no if p[0] < 1e9]
    rest = None
    if spans and len(spans) == len(no):
        s = cut(text, spans)
        again = request(s, read) if s != text and len(s) < len(text) else None
        if len(spans) == 1 and re.fullmatch(WOOD, text[slice(*spans[0])], re.I):          # a wood there are figures for, in its place
            a, b = spans[0]
            s2 = text[:a] + "birch plywood" + text[b:]
            q = request(s2, read)
            if q and q.get("verb"):
                return _ask(question(no[0][1], no[0][2], t), spans, {"text": s2, "say": "Use birch plywood"})
        if again and again.get("verb"):
            rest = {"text": s, "say": f"Go on without {_list([text[a:b] for a, b in spans])}"}
    first = no[0]
    two = re.match(r"two (?:materials|processes)$", first[1])
    if two and not spans:          # both words, in the person's own sentence
        spans = [q for q in (_find(x, text) for x in re.split(", | and ", first[2])) if q]
    m = re.match(r"1 holes on a ([\d.]+) x ([\d.]+) pattern", first[1])
    if m:          # the one hole and the four places it was given
        one, pat = re.search(r"\b(?:an?|one|1)\s+((?:\w+\s+|[\d.]+\s*)*?)hole\b", text, re.I), re.search(rf"(?<![\d.]){re.escape(m[1])}\s*(?:mm|cm|in)?\s*(?:x|by|\u00d7)\s*{re.escape(m[2])}[^,.;]*", text, re.I)
        if one and pat:
            return _ask(question(first[1], first[2], t), [one.span(), (pat.start(), pat.end() - len(pat[0]) + len(pat[0].rstrip()))], {"text": text[:one.start()] + f"four {one[1]}holes" + text[one.end():], "say": "Make it four holes"})
    return _ask(question(first[1], first[2], t), spans, rest)


def asides(a):
    """what was left out of a made part's own request, for the page of a finished run"""
    job = a.get("job") or {}
    text = (job.get("text") if isinstance(job, dict) else None) or ""
    return notes(trim(text)[1], text) if text else []
