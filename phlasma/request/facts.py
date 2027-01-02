"""The second reading of a request: what must be true of the finished part, said without any coordinates (CONTRACT.md section 6). Pure data, no geometry, no model.

    validate(facts, text) -> facts     every default filled; schema.BadSpec with one plain sentence per problem. A fact's numbers must stand in its quote, or carry a `why` that names a standard
    refusal(facts) -> str | None       contradictory, vague or more than one part, in the reading's own words
    unused(facts, text) -> [str]       numbers of the request no fact quotes (a doubt for the next try, not an error)
    cross(spec, facts) -> (hard, soft) where the two readings cannot both be right, seen without building anything. For the spec's reader only: the facts reader never sees the spec

Measuring a fact on the solid is the judge's job."""
import math
import re

from ..core.jobs import BadJob
from . import matdb
from . import schema as S
from .units import G0

SCHEMA = "phlasma.facts/1"
WHICH = ("length", "width", "height", "thickness", "diameter", "any")
PATTERNS = ("pair", "row", "rect", "circle")
DIRECTIONS = ("down", "up", "horizontal", "along", "across", "pull", "any")
_RANGE = {"mm": "p", "mm_min": "p", "mm_max": "p"}
_D = {"d_mm": "p", "d_min": "p", "d_max": "p"}
_HOLE = {**_D, "screw": "s", "thread": "s"}
FACTS = {          # fact -> (its keys, [groups of which one key at least is needed])
    "size": ({**_RANGE, "which": WHICH}, [tuple(_RANGE)]), "thickness": (_RANGE, [tuple(_RANGE)]),
    "holes": ({"count": "i", "count_min": "i", **_HOLE, "through": "b", "depth_mm": "p", "countersunk": "b", "counterbored": "b"}, [("count", "count_min", *_HOLE)]),
    "spacing": ({"mm": "p", **_HOLE, "pattern": PATTERNS, "dx": "p", "dy": "p", "bcd_mm": "p"}, [("mm", "dx", "bcd_mm")]),
    "bore": ({**_D, "depth_mm": "p"}, [tuple(_D)]), "outer_d": ({**_D, "length_mm": "p"}, [tuple(_D)]),
    "slot": ({"count": "i", "count_min": "i", "w_mm": "p", "l_mm": "p", "screw": "s"}, [("w_mm", "l_mm", "screw")]), "pocket": ({"w_mm": "p", "l_mm": "p", "d_mm": "p", "depth_mm": "p"}, [("w_mm", "l_mm", "d_mm", "depth_mm")]),
    "across_flats": ({"mm": "p", "n": "i"}, [("mm",)]), "angle": ({"deg": "p"}, [("deg",)]),
    "edge": (_RANGE, [tuple(_RANGE)]),
    "distance": ({**_RANGE, "from": "s", "to": "s"}, [tuple(_RANGE), ("from",), ("to",)]),
    "centred": ({"what": "s", "on": ("one", "both")}, [("what",)]),
    "load": ({"force_n": "p", "mass_kg": "p", "torque_nmm": "p", "arm_mm": "p", "direction": DIRECTIONS}, [("force_n", "mass_kg", "torque_nmm")]),
    "limit": ({"deflection_mm": "p", "mass_g": "p", "safety_factor": "p"}, [("deflection_mm", "mass_g", "safety_factor")]),
    "material": ({"name": "s"}, [("name",)]), "process": ({"name": "s"}, [("name",)]),
}
DEFAULT = {"on": "one", "which": "any", "pattern": None, "direction": "any"}
# What a distance may go from and to. "pattern M3" is the centre of a group of equal holes
ENDS = re.compile(r"(?:the )?(?:(?:threaded|tapped|clearance) )?(holes?|bores?|screw|bolt|dowel|pin|boss|od|outer|round|shaft|peg|edges?|face|wall|side|base|bottom|top|end|floor|back|front|foot|plate|flange|slot|gap|notch|pocket|pattern)\b", re.I)
GROUP = re.compile(r"\b(?:pattern|group|set|block)s?\b", re.I)
_UNIT = {"force_n": "FK", "mass_kg": "K", "torque_nmm": "T", "mass_g": "K"}


def _fact(f, n, text, q):
    key = f"facts[{n}]"
    if not isinstance(f, dict):
        raise BadJob(f"{key} must be an object, got {f!r}")
    kind = S._pick(f.get("fact"), tuple(FACTS), key + ".fact")
    keys, need = FACTS[kind]
    S._keys(f, ("fact", "quote", "why", *keys), key)
    key = f"{key} ({kind})"
    out = {"fact": kind, "quote": S._words(f.get("quote"), key + ".quote")}
    for k, how in keys.items():
        v = f.get(k)
        if v is None:
            out[k] = DEFAULT.get(k)
        elif how in ("p", "i"):
            out[k] = S._num(v, f"{key}.{k}", lo=0, whole=how == "i")
        elif how == "b":
            if not isinstance(v, bool):
                raise BadJob(f"{key}.{k} must be true, false or null, got {v!r}")
            out[k] = v
        elif how == "s":
            out[k] = S._words(v, f"{key}.{k}")
        else:
            out[k] = S._pick(v, how, f"{key}.{k}")
    for group in need:
        if all(out[k] is None for k in group):
            raise BadJob(f"{key} needs {' or '.join(group)}")
    for lo, hi in (("mm_min", "mm_max"), ("d_min", "d_max")):
        if out.get(lo) and out.get(hi) and out[lo] > out[hi]:
            raise BadJob(f"{key}: {lo} {out[lo]:g} is above {hi} {out[hi]:g}")
    at, odd = S.spans(out["quote"], text), []
    nums = {k: v for k, v in out.items() if k in keys and keys[k] in ("p", "i") and v is not None}
    if f.get("why"):
        out["why"] = S._words(f["why"], key + ".why")
    mine = [t for t in q if S._in(t, at)]
    for k, v in nums.items():
        if k == "count" and v == 1 or any(_says(t, k, v) for t in mine) or f.get("why"):
            continue
        says = ", ".join(S._say(t) for t in mine) or "no number"
        if k in _UNIT:          # a load or a limit has to be the request's own number
            how = "error"
        elif kind == "across_flats" and k == "n":          # a hexagon has six
            continue
        elif keys[k] == "i":          # "each leg", three prongs with two gaps: a count often follows from the words, and the solid is counted anyway
            how = "doubt"
        elif k.endswith(("_min", "_max")) and out.get(k[:-3] + "min") and out.get(k[:-3] + "max") and any(
                out[k[:-3] + "min"] - 1e-6 <= x <= out[k[:-3] + "max"] + 1e-6 and out[k[:-3] + "max"] - out[k[:-3] + "min"] <= 1 + 0.05 * x for t in mine if t["k"] not in "FKTP" for x in t["vals"]):
            how, says = "doubt", says + ", and the range is that size with some play"          # a hole for a 10 mm magnet given as 10 to 11. MY CHOICE: a millimetre and a twentieth
        else:
            how, says = S.fair(v, out["quote"], at, q) if at or k != "count" else ("doubt", says)
        if how == "error" or k.endswith(("_min", "_max")) and "a limit that it keeps" in says:          # the fact is the limit itself
            raise BadJob(f"{key}.{k} is {v:g}, but the quote {out['quote']!r} {'says ' + says if at else 'is not in the request and neither is the number'}; correct one of them, or add a why that names the standard it comes from")
        if how:
            odd.append(f"{key}.{k} is {v:g} and its quote {out['quote']!r} says {says}")
    if not at:
        odd.append(f"{key}: the quote {out['quote']!r} is not in the request")
    if odd:
        out["_odd"] = odd
    return out


def form(f):
    """the name of a way to state a fact that the measuring may not know yet (factcheck.FORMS lists those it does); None for the plain ones"""
    k = f["fact"]
    if k == "edge":
        return "edge"
    if k == "slot" and f.get("w_mm") is None:
        return "slot.screw" if f.get("screw") else "slot.open"
    if k == "pocket" and f.get("w_mm") is None and f.get("l_mm") is None and f.get("d_mm") is None:
        return "pocket.depth"
    return "distance.pattern" if k == "distance" and any(f[e].lower().removeprefix("the ").startswith("pattern") for e in ("from", "to")) else None


def _unmeasured(facts, text, q):
    """requirements the reader could not say in this vocabulary: [{"quote", "why"}]. A load or a limit can always be said"""
    out, told = [], [s for f in facts.get("facts") or [] if isinstance(f, dict) and f.get("fact") in ("load", "limit") and isinstance(f.get("quote"), str) for s in S.spans(f["quote"], text)]
    for n, u in enumerate(S._list(facts, "unmeasured")):
        u = {"quote": u} if isinstance(u, str) else u
        S._keys(u, ("quote", "why"), f"unmeasured[{n}]")
        u = {"quote": S._words(u.get("quote"), f"unmeasured[{n}].quote"), "why": S._words(u.get("why") or "no kind of fact says this", f"unmeasured[{n}].why")}
        for t in q:
            if t["k"] in "FKT" and not t.get("code") and S._in(t, S.spans(u["quote"], text)) and not S._in(t, told):
                raise BadJob(f"unmeasured[{n}] has {t['raw']!r}, a load or a mass; give it as a load or a limit")
        out.append(u)
    return out


def _says(t, k, v):
    if k in _UNIT:
        return t["k"] in _UNIT[k] and S._close(v, t["v"] * (G0 / 1000 if t["k"] == "K" and k == "force_n" else 1e-3 if k == "mass_kg" else 1))
    return t["k"] not in "FKTP" and any(S._close(v, x) for x in t["vals"])


def validate(facts, text, doubts=None):
    """`doubts`, a list, gets what is odd about a fact and proves nothing"""
    if not isinstance(facts, dict):
        raise BadJob(f"the facts must be one object, got {type(facts).__name__}")
    S._keys(facts, ("schema", "facts", "contradictions", "vague", "not_one_part", "unmeasured", "notes"), "facts")
    if facts.get("schema", SCHEMA) != SCHEMA:
        raise BadJob(f"schema must be {SCHEMA!r}, got {facts['schema']!r}")
    c, q, out = S._Collect(), S.readings(text), {"schema": SCHEMA, "facts": [], "unmeasured": []}
    left = []
    for n, f in enumerate(S._list(facts, "facts")):
        with c:
            if isinstance(f, dict) and f.get("fact") == "slot" and f.get("quote") and all(f.get(k) is None for k in FACTS["slot"][1][0]) \
                    and not any(t["k"] in "LS" and S._in(t, S.spans(str(f["quote"]), text)) for t in q) and S.spans(str(f["quote"]), text):          # "ten straight fins": slots with no size in the quoted words are listed as not checked
                out["unmeasured"].append({"quote": S._words(f["quote"], f"facts[{n}].quote"), "why": "the slots have no stated size to measure"})
                continue
            if isinstance(f, dict) and f.get("fact") in FACTS and f.get("quote") and f.get("count") == 0 and not isinstance(f.get("count"), bool) and S.spans(str(f["quote"]), text):          # "no holes": nothing to find, and no reason to throw the rest away
                out["unmeasured"].append({"quote": S._words(f["quote"], f"facts[{n}].quote"), "why": "says that there are none; no measurement looks for what should be missing"})
                continue
            if isinstance(f, dict) and f.get("fact") in FACTS and f["fact"] not in ("load", "limit") and f.get("quote") and any(all(f.get(k) is None for k in g) for g in FACTS[f["fact"]][1]):          # "8 sided pocket" with the size elsewhere: nothing here to measure, and no reason to throw the rest away
                out["unmeasured"].append({"quote": S._words(f["quote"], f"facts[{n}].quote"), "why": f"a {f['fact'].replace('_', ' ')} without a size to measure"})
                left.append((n, f))
                continue
            g = _fact(f, n, text, q)
            odd = g.pop("_odd", [])
            if doubts is not None:
                doubts += odd
            if g["fact"] == "distance":
                for e in ("from", "to"):
                    if not ENDS.match(g[e]) and GROUP.search(g[e]):          # "centre of one hole pattern"
                        g[e] = "pattern"
                lost = [g[e] for e in ("from", "to") if not ENDS.match(g[e])]
                if lost:
                    out["unmeasured"].append({"quote": g["quote"], "why": f"no measurement for a distance to {' and '.join(repr(x) for x in lost)}"})
                    continue
            if form(g):
                from .factcheck import __dict__ as known          # only here: this module is pure data otherwise
                spaced = any(isinstance(h, dict) and h.get("fact") == "spacing" and h.get("pattern") in ("rect", "pair", None) for h in facts["facts"])          # what makes the group: without it there is no centre
                if form(g) not in known.get("FORMS", ()) or form(g) == "distance.pattern" and not spaced:
                    out["unmeasured"].append({"quote": g["quote"], "why": f"no measurement for this kind of fact ({form(g)})"})
                    continue
            out["facts"].append(g)
    with c:
        out["unmeasured"] += [u for u in _unmeasured(facts, text, q) if u not in out["unmeasured"]]
    for k in ("contradictions", "vague", "notes"):
        with c:
            out[k] = S._list(facts, k)
            if not all(isinstance(x, str) and x.strip() for x in out[k]):
                raise BadJob(f"{k} must be a list of sentences")
    with c:
        v = facts.get("not_one_part")
        out["not_one_part"] = S._words(v, "not_one_part") if v else None
    if left and not out["facts"]:          # nothing else was stated: then it has to say what is missing
        with c:
            _fact(left[0][1], left[0][0], text, q)
    c.done()
    if not out["facts"] and not refusal(out):
        raise BadJob("facts is empty: list what the request states, or say in vague why nothing can be checked")
    return out


def refusal(facts):
    if facts.get("not_one_part"):
        return f"not one part: {facts['not_one_part']}"
    for k, say in (("contradictions", "the request contradicts itself"), ("vague", "the request is too vague")):
        if facts.get(k):
            return f"{say}: {'; '.join(facts[k])}"
    return None


def unused(facts, text):
    at = [s for f in facts["facts"] for s in S.spans(f["quote"], text)] + [s for u in facts.get("unmeasured", []) for s in S.spans(u["quote"], text)] + [s for n in facts.get("notes", []) for s in S.spans(n, text)]
    return [f"{S._near(t, text)} is in the request and no fact quotes it" for t in S.readings(text)
            if not t["code"] and not t["soft"] and not (t["k"] == "C" and t["v"] == 1) and not any(max(t["a"], a) < min(max(t["b"], t["a"] + 1), b) for a, b in at)]


# ---------------------------------------------------------------- two readings against each other
# words that name a material a part may be made of; matdb.family says which records they allow
METALS = re.compile(r"\b(?:(?:stainless|mild|galvani[sz]ed|structural|sheet|spring|tool|carbon) )?steel\b|\bstainless\b|\binox\b|\balumin\w*|\balu\b|\b(?:6061|5052|7075|6082|5083|2024|6063)\b|\b[as]36\b|\bs\d{3}\w*|\bc45\b|\b1018\b|\b41[34]0\b|\b304l?\b|\b316l?\b|"
                    r"\bbrass\b|\bbronze\b|\bcopper\b|\btitanium\b|\bti-?6\w*|\bcast iron\b|\bzinc\b|\bmagnesium\b|\bdelrin\b|\bacetal\b|\bpom\b|\bacrylic\b|\bplexi\w*|\bperspex\b|\bpmma\b|\bpla\b|\bpetg\b|\babs\b|\basa\b|\bnylon(?: 6+)?\b|\bpa ?\d\d?\b|"
                    r"\bhdpe\b|\bptfe\b|\bteflon\b|\bpeek\b|\bpolycarbonate\b|\btpu\b|\bcarbon fib\w*|\bcfrp\b|\b(?:birch )?ply(?:wood)?\b|\bmdf\b|\b(?:(?:white|red) )?oak\b|\bash\b|\bwalnut\b|\bmaple\b|\bcherry\b|\bbeech\b|\b(?:douglas )?fir\b|\b(?:western )?(?:red )?cedar\b|\b(?:yellow |tulip )?poplar\b|\bspruce\b|\bhemlock\b|\bbasswood\b|\bmahogany\b|\bteak\b|\bhickory\b|\bbirch\b|\bpolypropylene\b|\buhmw\w*|\bpvc\b|\blexan\b|\b(?:(?:southern yellow|southern|yellow|white) )?pine\b", re.I)
# "print" says fdm and so on; a process the request names and the spec changes is a requirement lost
PROCESS = ((r"\b3-?d[- ]?print\w*|\bprinted\b|\bfdm\b|\bfff\b|\bprint\b", "fdm"), (r"\blaser[- ]?cut\w*|\blaser\b|\bwater-?jet\w*|\bplasma[- ]cut\w*", "laser"), (r"\bfolded\b|\bbent\b|\bsheet[- ]metal\b|\b(?:a|one|two|single|sharp|angle|deg|degrees?|90) bends?\b|\bbend (?:it|radius|line)\b", "sheet"), (r"\bcnc\b|\bmill(?:ed|it|ing)?\b|\bmachined\b|\bturned\b|\blathe\b", "cnc"))


def allowed(word):
    """the records one material word allows; a grade that is not on record allows none, since another grade is another material"""
    w = word.lower()
    if matdb.GRADE.search(w):
        try:
            return matdb.family(w)
        except KeyError:
            return []
    for name in (w, *(["steel"] if re.match(r"s\d{3}|\w+ steel|10\d\d|41\d0", w) else ["aluminium"] if re.match(r"\d{4}$|alumin|alu", w) else ["delrin"] if w == "pom" else ["acrylic"] if re.match("plexi|perspex|pmma", w) else ["cfrp"] if w.startswith("carbon fib") else [])):
        try:
            return matdb.family(name)
        except KeyError:
            continue
    return []


# a grade written beside its metal is one name: "aluminium 2024" asks for 2024, and the word aluminium may not let 6061 in
_AL, _ST = r"(?:[25-8]0\d[1-9]|[5-8]\d[1-9]\d|7050|1[01]50)(?:[- ]?[th]\d+)?", r"(?:s\d{3}\w*|1[0-5][1-9]\d|4[1-3][1-9]\d|8620|en ?\d+\w?)"
_NOT_SIZE = r"(?! ?(?:mm|cm|m|in|g|kg|n|lbs?|x|pcs|off)\b)"
GRADED = re.compile(rf"\balumin\w* (?:alloy )?{_AL}\b{_NOT_SIZE}|\b{_AL} (?:alloy )?alumin\w*|\b{_ST} (?:\w+ )?steel\b|\bsteel {_ST}\b{_NOT_SIZE}|\b\d\d-\d(?: ?ph)? (?:stainless|steel)\b|\bstainless (?:steel )?\d\d-\d(?: ?ph)?\b", re.I)


def materials(words):
    whole = [(m.start(), m.end(), m[0].lower()) for m in GRADED.finditer(words)]
    parts = [(m.start(), m.end(), m[0].lower()) for m in METALS.finditer(words)]
    return [w for _, _, w in sorted(whole + [p for p in parts if not any(a < p[1] and p[0] < b for a, b, _ in whole)])]


def same_material(spec, words):
    """does the spec's material fit one of the materials the words name? None when they name none"""
    named, key, free = materials(words), spec.get("material"), str(spec.get("material_name") or "").lower()
    if key:
        try:
            if key in matdb.family(words):
                return True
        except KeyError:
            pass
    if not named:
        return None
    return any(key in allowed(w) if key else w in free or w.rstrip("e") in free or (GRADED.fullmatch(w) and any(re.search(r"\d", t) and t in free for t in w.split())) for w in named)


def _match(f, h):
    """may the fact's holes be the spec's hole h?"""
    want = f.get("screw") or f.get("thread")
    if want:
        m = re.match(r"M\s?(\d+(?:\.\d+)?)", want, re.I)
        if h.get("thread") or f.get("thread"):
            a, b = (re.sub(r"\s|UN[CF]|x[\d.]+$", "", str(x or h.get("screw") or ""), flags=re.I).upper() for x in (want, h.get("thread")))
            return a == b or a.split("-")[0] == b.split("-")[0]
        if h.get("screw"):
            return not m or float(m[1]) == float(h["screw"][1:])
        return not m or h["d"] is None or 0.8 * float(m[1]) - 0.5 <= h["d"] <= 1.3 * float(m[1]) + 0.5          # from its tapping drill to a coarse clearance hole
    if h["d"] is None:
        return True
    lo, hi = f.get("d_min") or f.get("d_mm") or 0, f.get("d_max") or f.get("d_mm") or math.inf
    return lo * 0.98 - 0.01 <= h["d"] <= hi * 1.12 + 0.01          # MY CHOICE: "holes for 4 mm screws" may be drilled 4.5


def cross(spec, facts):
    hard, soft = [], []
    say = lambda f: f"the other reading of {f['quote']!r}"
    hs = S.holes(spec)
    loads = [(k, math.hypot(*w[k])) for w in spec["loads"] for k in ("force_n", "moment_nmm") if w.get(k)]
    given = [v for v in S.env(spec).values()] + [v for d in S.nominal(spec).values() for v in d.values()] + [v for _, k, v in S._leaves(spec) if isinstance(v, (int, float))]
    for f in facts["facts"]:
        k = f["fact"]
        if k == "material" and same_material(spec, f["name"]) is False:
            hard.append(f"{say(f)} makes the material {f['name']}; the spec has {spec.get('material') or spec.get('material_name') or 'none'}")
        elif k == "process":
            p = next((v for pat, v in PROCESS if re.search(pat, f["name"], re.I)), None)
            if p and spec["process"] and spec["process"] != p and {p, spec["process"]} != {"laser", "sheet"}:
                hard.append(f"{say(f)} makes the process {f['name']}; the spec has {spec['process']}")
        elif k == "limit":
            for a, b in (("deflection_mm", "max_deflection_mm"), ("mass_g", "max_mass_g"), ("safety_factor", "min_safety_factor")):
                if a == "mass_g" and f[a] and (band := S.mass_band(spec.get("text") or "")) and band[0] - 1e-6 <= f[a] <= band[1] + 1e-6 and band[0] - 1e-6 <= (spec["limits"].get(b) or 0) <= band[1] * (1 + 1e-6):
                    continue                                     # "150 g, give or take 5": either number of it is the same wish
                if f[a] is not None and (not isinstance(spec["limits"].get(b), (int, float)) or not S._close(spec["limits"][b], f[a])):
                    hard.append(f"{say(f)} sets {a} {f[a]:g}; the spec's limits.{b} is {spec['limits'].get(b)}")
        elif k == "load":
            n = f["force_n"] or (f["mass_kg"] and f["mass_kg"] * G0)
            if n:
                mine = [v for w, v in loads if w == "force_n"]
                total = math.hypot(*[sum(w["force_n"][i] for w in spec["loads"] if w.get("force_n")) for i in range(3)])
                if not loads and not any(w.get("pressure_mpa") for w in spec["loads"]):
                    hard.append(f"{say(f)} is a load of {n:.4g} N; the spec has no load")
                elif mine and not any(abs(v - n) <= 0.01 * n for v in [*mine, total]):
                    soft.append(f"{say(f)} is a load of {n:.4g} N; the spec's forces are {', '.join(format(v, '.4g') for v in mine)} N")
            elif f["torque_nmm"] and not loads:
                hard.append(f"{say(f)} is a torque of {f['torque_nmm']:g} N mm; the spec has no load")
            elif f["torque_nmm"] and not any(w == "moment_nmm" and abs(v - f["torque_nmm"]) <= 0.01 * v for w, v in loads):
                soft.append(f"{say(f)} is a torque of {f['torque_nmm']:g} N mm; no moment in the spec has that size (a force with an arm gives it too)")
        elif k == "holes" and (spec.get("solid") or hs):
            n, d = f["count"] or f["count_min"] or 1, f.get("screw") or f.get("thread") or "diameter " + "-".join(format(f[x], "g") for x in ("d_mm", "d_min", "d_max") if f.get(x))
            got = sum(h["count"] for h in hs if _match(f, h))
            if got < n:
                soft.append(f"{say(f)} has {n} holes of {d}; the spec has {got}")          # the judge counts them on the solid
        elif k in ("bore", "outer_d", "across_flats", "thickness", "size") and spec.get("solid"):
            v = f.get("d_mm") or f.get("mm")
            if v and not any(S._close(v, x) or k in ("bore", "outer_d") and S._close(v / 2, x) for x in given):
                soft.append(f"{say(f)} is a {k.replace('_', ' ')} of {v:g} mm; no number in the spec is that")
    return list(dict.fromkeys(hard)), list(dict.fromkeys(soft))
