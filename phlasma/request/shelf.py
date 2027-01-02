"""The words of a shelf bracket, put so that the grammar (parse.py) reads them as a maker means them. "Three #10 screws into a stud" says what stands behind the wall, and is no second row of holes;
"holds up a shelf" is no upward load; "a shelf bracket, 12 inches" is that deep. Words only: no number is added, left out or changed.

    reword(text) -> (the text for the grammar, {"behind": None or "stud"|"timber"|"plugs", "said": what the request calls it, "deep": True when a bare length was read as the depth})"""
import re

BRACKET = re.compile(r"\b(?:brackets?|hooks?|pegs?|cleats?)\b", re.I)
_BY = r"(?:\d+\s?(?:x|by|\u00d7)\s?\d+|two[- ]by[- ](?:four|six))"          # a 2x4, a 2 by 6: what the timber is called, not its size
_PRE = r"(?:(?:the|an?|my|our|your|each|every|same|wall|drywall|plasterboard|wood(?:en)?|timber|softwood|pine|spruce|fir|framing|house|existing|solid)\s+)*"
# a screw driven into framing timber. "M6 studs" and "a stud 20 mm long" are threaded rods and stay as they are
STUD = re.compile(rf"(?:\b(?:in|into|in to|to|onto|on|against|through to)\s+)?\b{_PRE}(?:{_BY}\s+)?(?:wall[- ])?(?:stud[- ]?work|studs?)\b(?!\s+\d)(?!\s+(?:holes?|bolts?|thread))", re.I)
TIMBER = re.compile(rf"\b(?:in|into|in to|to|onto|on|against)\s+(?:(?:the|an?|my|our)\s+)?(?:(?:(?:wood(?:en)?|timber|softwood|pine|solid|spruce|fir)\s+)+(?:{_BY}\s+)?(?:walls?|posts?|beams?|framing|frame|boards?|backing|battens?|panels?|rails?)|{_BY}(?:\s+(?:post|beam|timber|framing))?|framing|blocking|battens?)\b(?!\s*(?:mm|cm|in\b|inch))", re.I)
POST = re.compile(r"\b(?:in|into|in to|to|onto|on)\s+(?:(?:the|an?|my|our)\s+)?(?:post|beam)s?\b", re.I)
PLUGS = re.compile(r"\b(?:(?:in|into|with|using|and|on|via)\s+)?(?:(?:the|some|two|three|four|2|3|4|suitable|plastic|nylon|drywall|plasterboard|wall|masonry|hollow|toggle|expansion|brick|concrete|self-drilling)\s+)*(?:rawl\s?plugs?|(?:wall|drywall|plasterboard|plastic|nylon|screw)\s?plugs?|(?:drywall|wall|plasterboard|masonry|toggle|hollow[- ]wall|expansion|plastic)\s+anchors?|(?<=into )anchors?|plugs)\b", re.I)
_WOODSCREW = re.compile(r"\bwood\s?screws?\b|\blag\s?(?:screws?|bolts?)\b|\bcoach\s?screws?\b|#\s?\d+", re.I)
_UNIT = r"(?:mm|cm|in(?:ch(?:es)?)?\b|\")"
_NUM = r"\d+(?:[.,]\d+)?(?:[\s-]+\d+/\d+|/\d+)?"
_MASS = r"(?:kg|kilos?|kilograms?|lbs?|pounds?)"
_BARE = re.compile(rf"(\bbracket\b(?:\s*[,:;-])?\s+)({_NUM}[\s-]*{_UNIT})(?=\s*(?:,|;|\.(?!\d)|$|(?:for|that|to|hold|holds|holding|carry|carries|in|from|with)\b(?!\s+the\s+wall)))", re.I)


# screws from under the arm up into the shelf, or holes for them: a second row, in the upper leg. It doesn't carry the load's place with it
_HOLES = rf"(?P<n>(?:(?:one|two|three|four|five|six|an?|another|\d+)\s+(?:x\s+)?)?)(?P<size>(?:#\s?\d+|M\d+(?:\.\d+)?|{_NUM}\s?{_UNIT})?)\s*(?:(?:small|clearance|wood|lag|countersunk|screw)\s+)*(?:screw[- ]?holes?|screws?|holes?)"
WORD = "shelfward"          # stands behind a row of holes that goes up into the shelf; only the grammar sees it
UP = re.compile(rf"\b(?<![#\d/.])(?:{_HOLES})\s+(?:(?:go|goes|going|driven|that go|from below|from underneath)\s+)*(?:(?:up|from below|from underneath|on top|in the top|in the arm|through the arm)\s*,?\s*)*(?:(?:into|to|for|through|under)\s+(?:(?:hold|holding|fix|fixing|fasten|fastening|attach|attaching|screw|screwing|screws for|secure|mount)\s+)?(?:the|a|its|my)\s+shelf|(?:on top|in the top|in the arm|through the arm|in the shelf arm))\b(?:\s+(?:to|on|from below|above|on top|itself|down))*", re.I)


def reword(text):
    t, got = text, {"behind": None, "said": None, "deep": False, "shelf": None}
    if not BRACKET.search(t):
        return t, got

    def behind(rx, kind, t):
        m = rx.search(t)
        if not m:
            return t
        said = re.sub(r"^(?:(?:in|into|in to|to|onto|on|against|through to|with|using|and|via)\s+)+", "", m[0].strip(), flags=re.I)
        if not got["behind"]:
            got.update(behind=kind, said=said)
        lead = m.start() == 0 or not re.match(r"(?:in|into|to|on|onto|against|through)\b", m[0].strip(), re.I)
        wall = (" on the wall" if re.search(r"[,;:]\s*$", t[:m.start()]) or lead else " into the wall")
        rest = t[m.end():]
        again = re.search(r"\b(?:in|into|to|on|onto|against)\s+(?:the|an?|my)?\s*(?:[a-z]+\s+)?wall\b", t[:m.start()] + " . " + rest, re.I)          # named already: once is enough
        return re.sub(r"\s{2,}", " ", t[:m.start()].rstrip() + ("" if again else wall) + rest)
    m = UP.search(t)
    if m:
        kind = "countersunk holes" if re.search("countersunk", m[0], re.I) else "holes"
        size = m["size"].strip()
        one = m["n"].strip().lower() in ("a", "an", "one", "another", "1")
        t = re.sub(r" {2,}", " ", f"{t[:m.start()]} {m['n'].strip() or 'two'} {size} {kind[:-1] if one else kind} {WORD}{t[m.end():]}")
        got.update(shelf=m[0].strip(), counted=bool(m["n"].strip()))
    t = behind(STUD, "stud", t)
    t = behind(TIMBER, "timber", t)
    t = behind(POST, "timber" if _WOODSCREW.search(t) else "post", t)
    if not re.search(r"\bceiling\b", t, re.I):
        t = behind(PLUGS, "plugs", t)
    joist = re.search(r"\b(?:ceiling |floor )?(?:joists?|rafters?)\b", t, re.I)
    if joist and not got["behind"]:          # timber overhead: the grammar knows where it is
        got.update(behind="timber", said=joist[0])
    t = re.sub(rf"({_NUM}\s?(?:mm|cm)) wood(?=\s?screws?\b)", r"\1", t, flags=re.I)          # "5 mm wood" is no board: timber.py reads the kind of screw from the request itself
    t = re.sub(r"\b(hold|holds|holding|held|prop|props|carry|carries)\s+up\b(?!\s+to\b)", r"\1", t, flags=re.I)
    t = re.sub(rf"(\d\s*{_MASS})(?:\s+worth)?\s+of\s+(?!(?:force|load|weight)\b)[a-z]+(?:\s+(?:and|or)\s+[a-z]+(?=\s*(?:[,.;]|$|on\b|with\b)))?", r"\1", t, flags=re.I)          # 40 lb of books
    t = re.sub(rf"(\d\s*{_MASS})\s+on\s+(?:it|top(?:\s+of\s+it)?)\b", r"\1", t, flags=re.I)
    t = re.sub(rf"(\d\s*{_MASS})\s+(?:per|for each|on each|each)\s+bracket\b", r"\1", t, flags=re.I)
    t = re.sub(r"\b(deep|long|wide|tall|high|thick)\s+((?:screwed|bolted|fixed|fastened|mounted|attached)\b)", r"\1, \2", t, flags=re.I)
    if re.search(r"\bshelf\b", t, re.I) and not re.search(r"\b(?:deep|depth|reach(?:es|ing)?|sticks?|stands?|long|length|arm|out|from the wall)\b", t, re.I):
        new = _BARE.sub(lambda m: f"{m[1]}{m[2]} deep", t, count=1)
        got["deep"], t = new != t, new
    return t, got
