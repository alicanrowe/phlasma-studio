"""The request's own words held against the finished part, without any reader in between. Two readings by a language model can miss the same words; nothing here comes from them. Pure text and data, no model, no geometry.

asks(text)              every wish the words hold that a shape cannot show (finish, heat treatment, fit, tolerance, thread details, how many, left and right, marking, where it is used, what is done to it afterwards)
material(text, key)     why the material on record is not the one the words name: another grade, a softer temper, a filled plastic. Stops the run
threads(text, have)     thread details the words name and the part's threads do not have. Stops the run
account(text, doc)      each wish with what became of it: "met" (the model has it), "drawing" (written on the drawing word for word, not in the model and not checked) or "open" (neither done nor checked)

A wish is never silent: run.py puts the whole account into make.json as `asked`, and what is not met into `warnings`. Words that only describe the place ("for a painted wall") may be listed too: one line too many is the
cheaper mistake."""
import re

_COAT = (r"(?:hard |clear |black |red |blue |natural |type (?:ii|iii|2|3) )*anodi[sz]\w*|alodin\w*|chromat\w*|passivat\w*|powder[- ]?coat\w*|e-?coat\w*|cerakote\w*|(?:spray[- ]?)?paint(?:ed|ing|(?= it| them|\b(?= ?(?:black|white|red|finish))))|"
         r"(?:nickel|zinc|chrome|gold|silver|tin|copper|cadmium|electroless)[- ](?:plat\w*|nickel plat\w*|coat\w*)|(?<!hook )(?<!\w)plated|(?:yellow|clear|black|blue) zinc|zinc (?:on it|please)|plating|hot[- ]?dip\w*|galvani[sz]\w*|(?:electro-?)?polish\w*|mirror finish|brushed(?: finish)?|(?:bead|sand|shot|grit|media)[- ]?blast\w*|satin|matte?(?= )|"
         r"gloss\w*|black(?:ened| oxide\w*)|oil(?:ed)? finish|varnish\w*|lacquer\w*|stain(?=ed\b)\w*|wax(?=ed\b)\w*|tumbled|burnish\w*|lapped|honed|surface finish|ra ?\d+(?:\.\d+)?(?: ?(?:um|\u00b5m|\u03bcm|micron\w*))?|rz ?\d+(?:\.\d+)?|primer|primed|rubberi[sz]ed|vapou?r[- ]smooth\w*|dyed")
_COLOUR = r"black|white|red|blue|green|yellow|orange|gr[ae]y|purple|pink|brown|clear|transparent|translucent|ral ?\d{4}"
_PLASTIC = r"pla|petg|abs|asa|nylon|acetal|delrin|pom|acrylic|plastic|perspex|plexiglas{1,2}|filament|print"
_HEAT = (r"(?:case|surface|through|flame|induction)[- ]?harden\w*|pre-?hard\w*|harden\w*|nitrid\w*|carburi[sz]\w*|quench\w*(?: and temper\w*| & temper\w*)?|heat[- ]?treat\w*|tempered|stress[- ]?reliev\w*|normali[sz]ed|annealed|"
         r"(?:to )?\d+(?: ?(?:-|to) ?\d+)? ?(?:hrc|hrb|hv|hb)\b|(?:hrc|rockwell c?) ?\d+(?: ?(?:-|to) ?\d+)?")
_FIT = (r"(?:press|interference|push|slid(?:e|ing)|slip|(?:free )?running|tight|snug|loose|close|transition|force|shrink|light press|friction|medium|normal)[- ]fit\w*|snug(?:ly)?|(?:in |on |out |off )?by hand(?= but| and|[.,;]|$)|(?:not|no|without) (?:rattl\w*|wobbl\w*|play|slop)|rattl\w*|(?<![a-z\d.])(?:h[5-9]|h1[0-3]|g[5-7]|f[6-8]|k[5-7]|m6|n[67]|p[67]|js?[67]|r6|s6)(?:/[a-z]\d{1,2})?(?!\.?[a-z\d])|(?:pressed|driven|hammered) (?:in|into|onto|on)\b")
_TOL = (r"[+-] ?\d*\.?\d+ ?/ ?[+-]? ?\d*\.?\d+(?: ?mm)?|plus \d*\.?\d+,? ?(?:and )?minus (?:\d*\.?\d+|nothing|zero|nil)|\d+ ?(?:microns?|um|\u00b5m|\u03bcm) (?:on|of|over)\b|(?:\+ ?/ ?-|\+-|\u00b1|plus or minus|plus/minus|give or take) ?\d*\.?\d+(?: ?(?:mm|in\b|inch|\"|thou|microns?|um|deg\w*))?|[+-] ?\d*\.?\d+ ?/ ?[+-] ?\d*\.?\d+(?: ?mm)?|toleranc\w*(?: of)?(?: \d*\.?\d+ ?(?:mm|in|thou)?)?|iso ?2768(?:[- ]?[a-z]{1,2})?|"
        r"(?:flat|straight|square|round|parallel|true|concentric|coaxial|perpendicular|level)(?:ness|ity|icity|ism)?(?: \w+){0,3}? (?:with)?in (?:a |\d)[\w.]*(?: (?:tenth|hundredth|thou|of|a|mm|deg\w*|half))*|(?:concentric\w*|coaxial\w*|parallel\w*|perpendicular\w*|flatness|runout|run-out) (?:to|of|with|under|below|less than) (?:\w+ )?\d*\.?\d+ ?(?:mm|in\b|thou|deg\w*)?|"
        r"(?:with)?in (?:\d+ )?(?:thou|microns?|a (?:tenth|hundredth)(?: of an? (?:mm|millimet\w+))?)|precision|runout|run-out|true position")
_NUM = r"(?:\d+|two|three|four|five|six|seven|eight|nine|ten|twelve|a dozen|half a dozen|a couple|a few|several|both|twenty|fifty|a hundred)"
_MANY = (rf"(?:qty|quantity)[ :.]*{_NUM}|{_NUM} needed\b|(?:(?<=[.;,:] )|^)x ?\d+$|{_NUM}[- ]off\b|{_NUM} (?:of (?:them|these|those)|copies|pieces|pcs|identical|sets?|pairs?)\b|(?:need|want|make|order|print|give|cut|like)(?: me| us)? {_NUM}(?= (?:of|please|in total|altogether)\b|[.,;]?$)|"
         rf"(?:a |one |set of |\bin )?(?:pairs?)\b(?= of| please|[.,;:]|$)|set of {_NUM}|{_NUM} please\b|batch of \d+|a dozen|half a dozen|(?:i|we) (?:need|want|have) {_NUM} (?:of )?(?:them|these)?(?=[.,;]|$)")
_HAND = r"(?:a )?(?:right|left)[- ](?:side|hand) (?:one|version)|(?:the )?(?:opposite|other) hand(?:ed)?\b|like in a mirror|(?:one |a )?mirror(?:ed)? one|(?:one |a )?left(?:[- ]hand(?:ed)?)?(?: one)?(?:,? (?:and|&|plus) |, )(?:one |a )?right(?:[- ]hand(?:ed)?)?(?: one| version)?|mirror(?:ed)? (?:pair|image|copy|version)|handed pair|(?:the )?other (?:one )?(?:is )?mirrored"
_MARK = r"engrav\w*|scrib\w*|(?:stamp|punch|scratch|laser|cast|write|put|paint) (?:a |an |the |my |our |in )?(?:[\w-]+ ){0,2}?(?:\"?[A-Z0-9-]{1,8}\"?|number|name|arrow|line|mark|date|logo|initials?|letters?|text|sign) (?:on|in|near|at|into|for)\b|emboss\w*|deboss\w*|stamped|logo\w*|letter(?:ing|s)\b|(?<!foot)(?<!\w)etch\w*|part number\w*|serial number\w*|\blabel(?:led|ed|s)?\b|mark(?:ed)? (?:it |them )?(?:with|as)\b|initials|monogram\w*|my name|scale markings?|graduat\w*"
_USE = (r"(?:minus|below|down to -) ?\d+(?= (?:here|in|outside|degrees|deg|c\b)|[.,;]|$)|(?:shak|rattl|vibrat)(?:es?|ing) at \d+ ?hz|\bpoison\w*|\btoxi\w*|non-?toxic|\beats?\b|\beaten\b|lead[- ]free|-?\d+ ?(?:\u00b0 ?|deg(?:rees)? ?)(?:c|f|celsius|fahrenheit)\b|\d+ ?c\b(?= in| use|[.,;]|$)|high temp\w*|heat[- ]?(?:resist\w*|proof)|(?<!\w)hot (?:water|oil|air|engine|exhaust)|oven|dish ?washer\w*|boil\w*|freez\w*|sub-?zero|outdoors?|outside all year|weather\w*|sunlight|(?:in |gets |full )(?:the )?(?:full )?sun\b|coolant|\boily\b|gets? (?:very |really )?hot\b|uv\b(?:[- ]\w+)?|"
        r"(?:salt|sea|chlorinated|pool) ?water|marine|sub-?merged|under ?water|water-?(?:proof|tight)|air-?tight|leak\w*|gas-?tight|sealed|pressure[- ]tight|food[- ]?(?:safe|grade|contact)|drinking water|potable|(?:fire|flame)[- ]?(?:rated|retardant|proof|resist\w*)|ul ?94|v-?0\b|"
        r"chemical\w*|acid\w*|solvent\w*|bleach|corrosi\w*|rust\w*|stainproof|(?:electrically )?(?:insulat|conductiv)\w*|(?:non|anti)[- ]?magnet\w*|(?:anti|esd)[- ]?static\w*|esd\b|\w+ (?:million|thousand|hundred|\d+) cycles|(?:million|thousand|\d+) (?:cycles|times a day|strokes|openings)|cyclic\w*|fatigue|"
        r"vibrat\w*|shock\w*|impact\w*|\bbump(?:s|ed)?\b|(?:take|survive|withstand)s? (?:a |the )?(?:knocks?|drops?|falls?|bumps?|hits?|kicks?)|dropped|knock(?:s|ed) about|child[- ]?(?:safe|proof)|steril\w*|autoclav\w*|bio-?compatib\w*|skin[- ]safe|low[- ]friction|self[- ]lubricat\w*|wear[- ]?resist\w*|scratch[- ]?(?:proof|resist\w*)|non-?slip|creep")
_DO = (r"(?<!spot-)weld(?:ed|ing|s)?(?! nut)\b|braz(?:e|ed|ing)\b|solder\w*|glue\w*|loctite\w*|(?:bed|bedded|set|seal(?:ed)?) (?:it |them |this )?(?:down )?(?:in|with) (?:sealant|silicone|epoxy|mortar|concrete|grout|3m\b)|epox\w*|bond(?:ed|ing)\b|rubber (?:foot|feet|pad|lining|sleeve|grip)s?|felt\b|de-?burr\w*|(?:break|round|ease|soften)\w* (?:all |the |any )*(?:sharp )?edges|no sharp (?:edges|corners)|no (?:visible )?(?:tool|machining|layer|support) (?:marks?|lines?|scars?)|"
       r"without supports?|no supports?|support[- ]free|as cheap\w* as\b|(?:\d+(?:\.\d+)? ?(?:euros?|eur|dollars?|usd|bucks|quid|pounds? each|gbp)\b|[$\u20ac\u00a3] ?\d+(?:\.\d+)?)|(?:by|before|until) (?:the )?\d{1,2}(?:st|nd|rd|th)?(?: of)? (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*|asap\b|urgent\w*|cheap(?:ly|est)?\b|(?:before|by) (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|next week|tomorrow)|balanc(?:e|ed|ing)\b|certif\w*|traceab\w*|ce mark\w*|inspect\w*|first article|knurl\w*|o-?ring\w*")
_THREAD = r"left[- ]?hand(?:ed)?|lh\b|(?:extra )?fine(?:[- ]pitch)?(?= (?:thread|m\d)| ?pitch)|(?<=\d )fine(?= (?:thread|tapped))|fine[- ]pitch|heli-?coil\w*|thread(?:ed)?[- ]?inserts?|heat[- ]?set(?: inserts?)?|(?:brass|knurled|press|melt)(?:-in)? inserts?|inserts?\b|keensert\w*|self[- ]tapping|(?<=m\d )\d[hg]\b|(?<=m\d\d )\d[hg]\b|thread ?lock\w*|rolled threads?"
KINDS = [("thread", _THREAD), ("finish", _COAT), ("colour", rf"(?:(?:bright|smoked|signal|traffic|safety|light|dark|natural|matt?e?) ?-?)(?:{_COLOUR})\b|(?:{_COLOUR})(?= (?:if (?:you|possible)|colou?r)\b)|(?:{_COLOUR})(?= (?:{_PLASTIC})\b)|(?<=\bin )(?:{_COLOUR})(?=[.,;]|$| please)|(?<=[,;.] )(?:{_COLOUR})(?=[.,;]|$| please)|(?<=\b(?:pla|abs|asa) )(?:{_COLOUR})\b|(?<=\bpetg )(?:{_COLOUR})\b"), ("heat treatment", _HEAT), ("fit", _FIT), ("tolerance", _TOL),
         ("left and right", _HAND), ("quantity", _MANY), ("marking", _MARK), ("use", _USE), ("other work", _DO)]
KINDS = [(k, re.compile(rf"(?<![\w-])(?:{p})" if not p.startswith("(?<=") else p, re.I)) for k, p in KINDS]
_NO = re.compile(r"(?:\b(?:no|not|don'?t|do not|doesn'?t|needn'?t|without|never|isn'?t|un|nor|skip the|instead of|rather than)\b)(?: (?:need|have|to|be|get|it|any|a|the|worry|about|bother|require\w*|has))*\s*$", re.I)
_ELSE = re.compile(r"^\s*(?:wall|door|surface|ceiling|brick|floor|wood(?:en)?|timber|beam|pipe|sheet|steel|iron|washer|nut|bolt|screw|rail|post|tank|frame)s?\b", re.I)          # "a painted wall", "galvanised sheet": said of the thing beside the part, or the name of a material


def asks(text):
    """[{"kind", "words", "says" (the clause round it), "at"}] in the order of the text; each stretch of text once"""
    out, taken = [], []
    for kind, rx in KINDS:
        for m in rx.finditer(text):
            a, b = m.span()
            if b <= a or any(a < q and p < b for p, q in taken) or _NO.search(text[max(0, a - 40):a]) and not m[0].lower().startswith("no "):
                continue
            if kind == "finish" and _ELSE.match(text[b:]) or kind == "fit" and re.match(r"\s*(?:x\s*)?\d", text[b:]) and re.fullmatch(r"m6", m[0], re.I) or kind == "fit" and m[0].lower() == "m6":
                continue
            if kind == "thread" and re.match(r"l", m[0], re.I) and (re.search(_HAND, _clause(text, a, b), re.I) or not re.search(r"thread|\btap|\bm ?\d|grub|\bscrew|\bstud\b", _clause(text, a, b), re.I)):
                continue          # a left hand part, or a pair
            taken.append((a, b))
            out.append({"kind": kind, "words": m[0].strip(" ,.;"), "says": _clause(text, a, b), "at": [a, b]})
    out.sort(key=lambda w: w["at"])
    done = []
    for w in out:          # two words of one kind in one clause are one wish
        if done and done[-1]["kind"] == w["kind"] and done[-1]["says"] == w["says"]:
            done[-1]["at"] = [done[-1]["at"][0], w["at"][1]]
            done[-1]["words"] += f", {w['words']}" if w["words"].lower() not in done[-1]["words"].lower() else ""
        else:
            done.append(w)
    return done


def _clause(text, a, b):
    """the stretch between the marks round a word, so that a wish is quoted with what it belongs to"""
    left = max([m.end() for m in re.finditer(r"[;!?\n]|\.(?!\d)\s*|,(?!\d)", text[:a])], default=0)
    m = re.search(r"[;!?\n]|\.(?!\d)|,(?!\d)", text[b:])
    return text[left:b + m.start() if m else len(text)].strip(" ,.;:")


def quantity(text):
    """how many pieces the words ask for, or None: a number only when it is plain"""
    words = {"two": 2, "a pair": 2, "pair": 2, "one pair": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "a dozen": 12, "half a dozen": 6, "twenty": 20, "fifty": 50, "a hundred": 100, "a couple": 2, "both": 2}
    for w in asks(text):
        if w["kind"] in ("quantity", "left and right"):
            low = w["words"].lower()
            if w["kind"] == "left and right" or re.fullmatch(r"(?:a |one |in )?pairs?", low):
                return 2
            m = re.search(r"\d+", low) or next((x for x in (re.search(rf"\b{k}\b", low) for k in sorted(words, key=len, reverse=True)) if x), None)
            n = int(m[0]) if m and m[0].isdigit() else words.get(m[0]) if m else None
            return n * 2 if n and "pair" in low and not low.startswith(("a pair", "pair")) else n
    return None


# ---------------------------------------------------------------- the material
_FILL = re.compile(r"\b(?:carbon|glass|wood|metal|aramid|kevlar|bronze|steel|graphite|moly\w*|oil)[- ]?(?:fib(?:re|er)s?)?[- ]?(?:filled|reinforced|loaded|impregnated)\b|\b(?:carbon|glass)[- ]?fib(?:re|er)[- ](?=pla|petg|abs|asa|nylon|pa\b|pa\d|pom|peek)|\b\d+ ?% ?(?:gf|cf|glass|carbon)\w*|"
                   r"\b(?:pla|petg|abs|asa|nylon|pa\d*|pom|acetal)[- ]?(?:cf|gf)\d*\b|\b(?:cf|gf)\d*[- ](?=pla|petg|abs|asa|nylon|pa\b|pa\d|pom)", re.I)
_BRASS = re.compile(r"\b(?:cz ?\d{3}|cw ?\d{3}n?|cuzn\d+\w*|naval|cartridge|dzr|c[2-9]\d{2}(?:00)?|c[1-9]\d{4})(?= brass| bronze|\b)", re.I)
_BRASS_OK = {"brass_C360": re.compile(r"c360(?:00)?$", re.I), "bronze_C932": re.compile(r"c932(?:00)?$", re.I)}
# the tempers a record stands for: what the letters behind a grade may be. T651 and T6511 are T6, stretched flat: the same minimum strength in the sheets read for 6061 and 6082
_TEMPER = {"6061_T6": ("6061", r"t6(?:51\d?)?"), "7075_T6": ("7075", r"t6(?:51\d?)?"), "6082_T6": ("6082", r"t6(?:51\d?)?"), "6063_T6": ("6063", r"t6(?:\d)?"), "5052_H32": ("5052", r"h32")}
_SOFT = re.compile(r"\b(?:o[- ]temper|dead soft|annealed|soft (?:alumini?um|temper)|temper o)\b", re.I)
_L = {"304_annealed": r"\b(?:304\s?l|1\.4307|s30403)\b", "316_annealed": r"\b(?:316\s?l|1\.4404|1\.4435|s31603)\b"}
_ODD = {"304_annealed": r"\b304\s?(?:h|ln|cu|n)\b|\b30[135]\b|\b1\.4(?:305|310|541)\b", "316_annealed": r"\b316\s?(?:h|ln|ti|n)\b|\b1\.4571\b|\b317l?\b"}
# a record that stands for a name which is not its own: said beside the result, never in silence
STANDS = [(r"\b(?:aisi |sae )?1045\b", "C45", "1045 was worked out as C45, the European steel of the same carbon content, at the lowest yield of its sheet"),
          (r"\bc45[er]?\s?\+\s?(?:n|qt|c|t|a)\b", "C45", "C45 was worked out as rolled, at the lowest yield of its sheet, whatever condition is asked for"),
          (r"\b(?:acetal|pom)\b(?<!delrin)", "POM_C", "acetal was worked out as the copolymer, the weaker of the two kinds"),
          (r"\b(?:pa ?66|nylon ?6[./]?6)\b", "nylon_PA6", "nylon 66 was worked out as the printed PA6/66 on record, wet, which is weaker than machined nylon 66"),
          (r"\beuropean beech\b", "beech", "European beech was worked out with the figures of American beech"),
          (r"\boak\b(?<!white oak)(?<!red oak)", "white_oak", "oak was worked out as white oak"), (r"\bmaple\b(?<!hard maple)(?<!sugar maple)(?<!rock maple)", "hard_maple", "maple was worked out as hard maple; soft maple is weaker"),
          (r"\bpine\b(?<!white pine)(?<!yellow pine)(?<!southern pine)", "white_pine", "pine was worked out as eastern white pine, the weakest on record")]


HARDENS = ("O1", "A2", "D2", "S7", "S2", "H13", "1075", "1095", "8620", "51CrV4", "440C", "420", "410")


def stands(text, key):
    """a sentence for each name in the words that the record `key` only stands in for"""
    from . import matdb
    more = (matdb.MATERIALS.get(key) or {}).get("condition")
    return [say for pat, k, say in STANDS if k == key and re.search(pat, text or "", re.I)] + ([f"{key} was worked out in this state: {more}" + (". Hardening makes it stronger and more brittle, and neither was looked at" if key in HARDENS else "")] if more else [])


def material(text, key):
    """one sentence for each way in which the record `key` is not what the words name; [] when it is, or when they name nothing"""
    from . import matdb          # here, not at the top: matdb brings in the cad verbs, and those bring in run.py, which needs this file
    if not text or key not in matdb.MATERIALS:
        return []
    out, fam = [], matdb.MATERIALS[key]["family"]
    m = _FILL.search(text)
    if m and fam in ("printed", "plastic") and key not in (matdb.filled(text) or []):
        out.append(f"the request says {m[0].strip()!r}: a filled plastic is another material than {key}, and none is on record")
    if key in _TEMPER:
        num, good = _TEMPER[key]
        for m in re.finditer(rf"\b{num}[- /]?([toh]\d*\w*)\b", text, re.I):
            if re.fullmatch(r"(?:t\d{1,4}|h\d{1,3}|o|t0|f)", m[1], re.I) and not re.fullmatch(good, m[1], re.I):
                out.append(f"the request says {m[0]!r}; the record is {key}, another temper")
        m = _SOFT.search(text)
        if m:
            out.append(f"the request says {m[0]!r}; the record is {key}, which is stronger")
    if key in matdb.FILLED and matdb.filled(text) is None:
        out.append(f"the record {key} is a filled plastic and the request does not ask for one")
    said = matdb.named(text)
    if said and not any(key in ok for _, ok in said):          # "a steel clamp for a 6061 tube": the clamp is steel, and 6061 is the tube
        from .facts import allowed, materials
        if any(key in allowed(w) for w in materials(text.lower())):
            said = [(w, ok) for w, ok in said if matdb.kin(key) in {matdb.kin(k) for k in ok}]
    if said and not any(key in ok for _, ok in said):
        out.append(f"the request says {' and '.join(repr(w) for w, _ in said)}; the record is {key}, another material: the list has {', '.join(dict.fromkeys(k for _, ok in said for k in ok))}")
    if re.search(r"\bhalf[- ]hard\b", text, re.I) and key.endswith(("_annealed", "_soft")) and matdb.temper([key], "half hard") != [key]:
        out.append(f"the request says 'half hard'; the record is {key}: the list has {matdb.temper([key], 'half hard')[0]}")
    if out:
        pass
    elif key in ("brass_C360", "bronze_C932"):
        for m in _BRASS.finditer(text):
            if not _BRASS_OK[key].match(m[0].replace(" ", "")) and re.search(r"brass|bronze", text, re.I):
                out.append(f"the request says {m[0]!r}; the record is {key}, another alloy")
    if key in _L and re.search(_L[key], text, re.I):
        out.append(f"the request says {re.search(_L[key], text, re.I)[0]!r}, the low carbon grade, which is weaker than {key}: use {key[:3]}L_annealed")
    if key in _ODD and (m := re.search(_ODD[key], text, re.I)) and re.search(r"stainless|steel|\b30\d|\b316", text[max(0, m.start() - 25):m.end() + 25], re.I) and not re.match(r"\s*(?:mm|n\b|x|kg|g\b|long|wide|deep|apart)", text[m.end():]):
        out.append(f"the request says {m[0]!r}; the record is {key}, another grade")
    if key == "1018_cold_drawn" and (m := re.search(r"\bhot[- ]rolled\b", text, re.I)):
        out.append(f"the request says {m[0]!r}; the record is {key}, which is stronger")
    return [x if ": use " in x else x + ". Give material null and material_name with the request's words when the list has no such record" for x in out]


def names_grade(text):
    """do the words name a grade, a temper or a filling at all? "Steel" or "oak" does not: then there is nothing to hold the record against, and a check that looked at nothing is none"""
    from . import matdb
    grades = sorted({k.split("_")[0] for k in matdb.MATERIALS if re.fullmatch(r"[A-Z]?\d{2,4}[A-Z]?", k.split("_")[0])} | {k.split("_")[1] for k in matdb.MATERIALS if re.fullmatch(r"[A-Z]\d{2,4}", (k.split("_") + [""])[1])})
    names = "|".join(re.sub(r"^([A-Z])", r"\1[ -]?", g) for g in grades)
    return bool(text) and bool(_FILL.search(text) or _BRASS.search(text) or _SOFT.search(text) or re.search(rf"(?<![\w.])(?:{names})(?!\d|\.\d|\s*(?:mm|n|kg|g|lb|rpm|x)\b)", text, re.I)
                               or any(re.search(x, text, re.I) for x in (*_L.values(), *_ODD.values())))


def names_thread(text):
    """do the words name a pitch or a thread insert, which is what the row about threads reads for?"""
    return bool(text) and bool(_CALL.search(text) or _TPI.search(text) or re.search(r"\bm ?\d+(?:\.\d+)?\b[^.;,\d]{0,12}\bfine\b|\bfine\b|\binserts?\b|heli-?coil|left[- ]?hand", text, re.I))


# ---------------------------------------------------------------- threads
_CALL = re.compile(r"(?<![\w.])m ?(\d+(?:\.\d+)?) ?[x\u00d7] ?(\d(?:\.\d+)?)(?![\d.]| ?mm| ?x|\s?(?:long|deep))", re.I)
_TPI = re.compile(r"(?<![\w/])(#\d+|\d+/\d+|1)(?:\"| in)?[- ](\d\d?)(?: ?(unc|unf|uns|tpi))?(?![\d/.]|\s?(?:mm|in|\"|long|deep|x))", re.I)
_FINE = {3: .35, 4: .5, 5: .5, 6: .75, 8: 1.0, 10: 1.25, 12: 1.25, 14: 1.5, 16: 1.5, 20: 1.5}          # the usual fine pitches, ISO 261/262


def _sentence(text, at):
    a = max([m.end() for m in re.finditer(r"[;!?\n]|\.(?!\d)", text[:at])], default=0)
    m = re.search(r"[;!?\n]|\.(?!\d)", text[at:])
    return a, at + m.start() if m else len(text)


_INSERT = re.compile(r"\b(?:heli-?coil\w*|heat[- ]?set(?: inserts?)?|(?:threaded|brass|knurled|press|melt)(?:-in)? inserts?|inserts?|keensert\w*)\b", re.I)


def threads(text, have, solid=()):
    """one sentence for each thread detail of the words that the part's threads (`have`, callouts like "M6x1" or "1/4-20 UNC") do not show. `solid`: the elements of the reading, whose quotes say which hole takes an insert"""
    from ..cad import threads as T
    from . import schema as S
    from .factcheck import INCH
    out, mine = [], set()
    for h in have:
        try:
            t = T.tap_drill(h)
            mine.add((round(t["major_mm"], 2), round(t["pitch_mm"], 3)))
        except ValueError:
            continue
    want = []
    for m in _CALL.finditer(text):
        d, p = float(m[1]), float(m[2])
        if 0.1 * d < p <= 0.3 * d:          # a pitch; "M5 x 20" is a screw's length
            want.append((m[0], round(d, 2), p))
    for m in re.finditer(r"(?<![\w.])m ?(\d+(?:\.\d+)?)\b[^.;,\d]{0,12}\bfine\b|\bfine\b(?:[- ]pitch)?(?: thread\w*)? m ?(\d+(?:\.\d+)?)\b", text, re.I):
        d = float(m[1] or m[2])
        if d in _FINE:
            want.append((m[0], d, _FINE[d]))
    for m in _TPI.finditer(text):
        D, tpi = INCH.get(m[1], (None, ()))[:2]
        if D and (m[3] or int(m[2]) in tpi and m[0][len(m[1])] == "-"):
            want.append((m[0].strip(), round(D * 25.4, 2), round(25.4 / int(m[2]), 3)))
    for raw, d, p in want:
        mate = _INSERT.search(text[slice(*_sentence(text, text.find(raw)))]) or re.search(r"\b(?:stud|bolt|screw|nut|shaft|spindle|rod)s?\b", text[text.find(raw) + len(raw):][:20], re.I) and not re.search(r"\btap|thread", text[max(0, text.find(raw) - 30):text.find(raw) + len(raw) + 30], re.I)
        if not mate and not any(abs(a - d) < 0.02 and abs(b - p) < 0.01 for a, b in mine):
            out.append(f"the request says {raw!r}, a thread with {p:g} mm pitch; the part has {', '.join(have) or 'no thread'}")
    for m in list(_INSERT.finditer(text))[:1]:
        a, b = _sentence(text, m.start())          # "4 mm hole in each end, for those M3 inserts": the hole and the insert may stand in two quotes of one sentence
        mine = [f for f in solid if f.get("type") not in ("box", "prism") and any(p < b and a < q for p, q in S.spans(str(f.get("quote") or ""), text)) and (f.get("d") or f.get("thread") or f.get("hole") or f.get("d_mm"))]
        if not any(not f.get("thread") and f.get("hole") != "tapped" for f in mine):
            out.append(f"the request says {m[0]!r}: that hole takes an insert and is drilled larger than a tapped one. Give it as a plain hole with d and a why (the insert's own hole size), these words in the quote and no thread")
    return list(dict.fromkeys(out))


# ---------------------------------------------------------------- what became of each wish
def account(text, spec=None, held=(), rooms=()):
    """asks(text) with "state" and "how". `held`: classes of bore the drawing gives a tolerance for ("H7"). `rooms`: clearances() of the part"""
    spec, out = spec or {}, []
    key = spec.get("material")
    for w in asks(text or ""):
        k, low = w["kind"], w["words"].lower()
        state, how = "drawing", "written on the drawing in these words; it is not in the model and nothing here checked it"
        if k in ("use",):
            state, how = "open", "nothing here looks at this: strength was worked out for one steady load at room temperature, and the material's other properties were not looked up"
        elif k == "other work":
            how = "written on the drawing in these words; it is not in the model, and its effect on strength was not looked at" if re.search(r"weld|braz|glue|epox|bond|solder", low) else how
            if re.search(r"cheap|euro|eur\b|dollar|usd|bucks|quid|pounds|gbp|[$\u20ac\u00a3]|asap|urgent|(?:by|before|until) (?:the )?\d|monday|tuesday|wednesday|thursday|friday|week|tomorrow", low):
                state, how = "open", "no price or delivery is looked at"
            elif re.search(r"o-?ring", low):
                state, how = "open", "the shape is made as described; whether the seal works was not looked at"
        elif k == "quantity":
            n = quantity(text)
            how = f"one is modelled and checked; the drawing asks for {n}" if n else "one is modelled and checked; write on the order how many you need"
        elif k == "left and right":
            how = "only one of the two is modelled and checked; the drawing asks for the mirrored one as well"
        elif k == "marking":
            state, how = "open", "not in the model"
            if re.search(r"punch|scratch|laser|cast|write|put|paint|arrow|line|engrav|scrib|emboss|deboss|etch|stamp|logo|letter|label|number|mark|name|initial|monogram|graduat", low):
                state = "drawing"
                how = "written on the drawing in these words; it is not cut into the model"
        elif k == "fit":
            if any(h.lower() in low for h in held):
                state, how = "met", "the bore is measured at its nominal size and the drawing has the tolerance of this fit"
            elif rooms and (c := re.search(r"close|tight|snug|normal|medium|loose|free", low)):
                want = {"close": 0, "tight": 0, "snug": 0, "normal": 1, "medium": 1, "loose": 2, "free": 2}[c[0]]
                state = "met" if all(r["rank"] == want for r in rooms) else "drawing"
                how = "; ".join(r["say"] for r in rooms) + ("" if state == "met" else ". Written on the drawing in these words")
            else:
                how = "written on the drawing in these words; the model has one size, so check the clearance you need"
        elif k == "heat treatment":
            if key == "galvanised_CS" or key and re.search(r"annealed", low) and "annealed" in key:
                state, how = "met", f"the material on record is {key}"
            else:
                how = f"written on the drawing in these words; strength was judged without it, as {key}" if key else how
        elif k == "finish" and re.match(r"galvani", low) and key == "galvanised_CS":
            state, how = "met", "the material on record is galvanised sheet"
        out.append({**{x: w[x] for x in ("kind", "words", "says")}, "state": state, "how": how})
    return out


def clearances(screws, holes):
    """how much room each plain hole for a named screw has, and which class of the tables that is. screws: names ("M6", "3/8 in"); holes: [(diameter in mm, how many)] of the part, tapped ones left out
    -> [{"screw", "d_mm", "count", "room_mm", "class", "rank" (0 fine or close, 1 medium or normal, 2 coarse or loose, None between two), "say"}]"""
    from .factcheck import INCH, INCH_ROOM, screw_range
    from .judge import SCREWS
    out = []
    for w in dict.fromkeys(str(s).strip() for s in screws if s):
        try:
            lo, hi, _ = screw_range(w)
        except Exception:  # noqa: BLE001 - no table for it: the fact's own row says so
            continue
        m = re.match(r"(?:m ?)?(\d+(?:\.\d+)?)(?: ?mm)?(?:x.*)?$", w, re.I)
        k = re.match(r"#\d+|\d+/\d+|1", w if "/" in w or w.startswith("#") or not w.lower().startswith("no") else "#" + w[2:].strip(" ."))
        inch = k[0] if k and k[0] in INCH and not w.lower().startswith("m") and (not m or "/" in w) else None
        D = INCH[inch][0] * 25.4 if inch else float(m[1]) if m else None
        if D is None:
            continue
        name = f"{inch} in" if inch and inch[0] != "#" else inch or f"M{D:g}"
        for d, n in holes:
            if not lo - 0.03 <= d <= hi + 0.03:
                continue
            if inch in INCH_ROOM:
                bands, names, std = [(a * 25.4, b * 25.4) for a, b in INCH_ROOM[inch]], ("close", "normal", "loose"), "ASME B18.2.8"
            elif inch:          # no inch table read above 1/4: the room ISO 273 gives the nearest metric size
                near = min(SCREWS, key=lambda q: abs(q - D))
                bands, names, std = [(D + v - near,) * 2 for v in SCREWS[near][:3]], ("close", "normal", "loose"), f"by the room ISO 273 gives M{near:g}; no inch table for this size was read"
            else:
                bands, names, std = [(v, v) for v in SCREWS[D][:3]], ("fine", "medium", "coarse"), "ISO 273"
            tol = 0.15 if inch and inch not in INCH_ROOM else 0.03          # mm. MY CHOICE
            at = next((i for i, (a, b) in enumerate(bands) if a - tol <= d <= b + tol), None)
            if at is not None:
                cls = names[at]
            elif d < bands[0][0]:
                cls = f"tighter than {names[0]}"
            elif d > bands[2][1]:
                cls = f"wider than {names[2]}"
            else:
                i = 0 if d < bands[1][0] else 1
                cls = f"between {names[i]} and {names[i + 1]}"
            out.append({"screw": name, "d_mm": round(d, 3), "count": n, "room_mm": round(d - D, 3), "class": cls, "rank": at, "standard": std,
                        "say": f"{'one hole' if n == 1 else f'{n} holes'} of {d:.2f} mm".replace(".00 mm", " mm") + f" for {name}: {cls} clearance, {d - D:.2f} mm of room ({std})"})
    return out


_EMPTY = set("a an the and or of for to in on at it its is are be with from by as i we my our this that these those please need needs want make me so just like one part piece can you would will should then there here thanks hi hello have has do up if about some any all not no thing put get give us they them let".split())


def unread(text, quotes):
    """stretches of the request that no quote of either reading covers and that say something: at least two words that carry meaning"""
    from . import schema as S
    at = sorted(x for q in quotes for x in S.spans(q, text))
    out, p = [], 0
    for a, b in [*at, (len(text), len(text))]:
        if a > p:
            out += re.split(r"[;!?\n]|\.(?!\d)|,(?!\d)", text[p:a])
        p = max(p, b)
    return [w.strip(" ,.;:-") for w in out if len([x for x in re.findall(r"[^\W_]{2,}", w.lower()) if x not in _EMPTY]) >= 2]


def heard(text):
    """the stretches whose numbers the account answers for, so that no reader has to place them: a tolerance, a finish, a hardness, a temperature, a count of parts"""
    from . import matdb
    return [m.span() for w, _ in matdb.named(text or "") for m in re.finditer(re.escape(w), text)] + [w["at"] for w in asks(text) if w["kind"] in ("tolerance", "finish", "heat treatment", "use") or w["kind"] == "quantity" and not w["words"].lower().startswith("x")]


def says(w):
    """one line of the account"""
    return f"\"{w['says'] if len(w['says']) < 90 else w['words']}\" ({w['kind']}): {w['how']}"


_AFTER = re.compile(r"\bholes?,? \(?(\d[\d./-]*(?: ?(?:mm|cm|in|\"))?(?: (?:high|tall|wide|long|deep))? ?(?:x|by) ?\d[\d./-]*(?: ?(?:mm|cm|in\b|\"))?(?: (?:high|tall|wide|long|deep)\b)?)", re.I)


def two_ways(text, facts=None):
    """"a plate with four M8 holes, 90 x 60": the two numbers may be the plate or the spacing. Says which was taken, or None"""
    m = _AFTER.search(text or "")
    if not m:
        return None
    from . import schema as S
    a, b = m.span(1)
    as_ = {f["fact"] for f in (facts or {}).get("facts") or [] if any(p < b and a < q for p, q in S.spans(str(f.get("quote") or ""), text))}
    how = "the spacing of the holes" if "spacing" in as_ else "the size of the part" if "size" in as_ else None
    return how and f"{m[1]!r} stands right behind the holes in the request and was taken as {how}. If it is {'the size of the part' if how.startswith('the spacing') else 'the spacing of the holes'}, the part is wrong: say which it is"


def units(text, spec=None):
    """a sentence when the words name no unit at all: how its numbers were taken; else None"""
    from . import schema as S
    q = [t for t in S.readings(text or "") if t["k"] in "LC" and isinstance(t["v"], (int, float)) and t["v"] not in (1, 2)]
    named = {"mm" if t["u"] in ("mm", "cm", "m") else "inch" for t in q if t["k"] == "L" and t["u"] and re.search(r"[a-z\"]", t["raw"], re.I)}
    if re.search(r"(?<![\w])\d[\d.]*\s?-?(?:mm|cm|millimet\w*|centimet\w*)\b|(?<![\w])M\d", text or ""):
        named.add("mm")
    if re.search(r"\d\s?(?:\"|-?in(?:ch(?:es)?)?\b|ft\b|feet\b|foot\b)|\d/\d", text or ""):
        named.add("inch")
    if q and not named:
        return "the request names no unit: its numbers were taken as millimetres"
    return None
