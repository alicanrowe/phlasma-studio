"""The verb `make` in the window: a request spec (phlasma/request/CONTRACT.md) as the live values of a sentence, and back.

The ten kinds in catalog.py have fixed inputs. A made part has the ones its own request gave it, so they are worked out here from the spec. A job is
{"text", "spec", "facts"?, KEY: value...}: the spec as it was first read never changes, and every later edit is one flat KEY beside it, so an edit is a
number put in a known place, never a sentence read again. `resolve(job)` puts the edits in and returns what `phlasma cad make` takes.

    inputs(job)       the values, each with label, unit, range, where it came from and why; the first carries `sentence`, the words round them
    resolve(job)      {"spec", "facts"?, "edited", "hold"}; BadJob when the numbers can't be put together
    edit(text, job)   a change in words -> the same answer as parse.edit

A second reading's facts speak of the numbers as first asked, so they are dropped from an edited part, and the view says that they were."""
import copy
import math
import re

from ..core.jobs import BadJob
from ..request.matdb import MATERIALS
from ..request import timber
from .looks import COMMON, MORE
from ..request.units import G0, SCREWS

METAL = {"6061_T6": "6061-T6 aluminium", "5052_H32": "5052 aluminium", "7075_T6": "7075-T6 aluminium", "6082_T6": "6082-T6 aluminium", "6063_T6": "6063-T6 aluminium", "304_annealed": "304 stainless", "304L_annealed": "304L stainless", "316L_annealed": "316L stainless", "316_annealed": "316 stainless", "1018_cold_drawn": "1018 steel, cold drawn", "A36": "A36 steel",
         "A1008_CS": "cold-rolled sheet steel", "4140_annealed": "4140 steel, annealed", "brass_C360": "C360 brass", "Ti_6Al_4V": "Ti-6Al-4V titanium", "S235": "S235 steel", "S355": "S355 steel", "C45": "C45 steel", "galvanised_CS": "galvanised sheet steel",
         "bronze_C932": "C932 bronze", "cfrp_plate": "carbon fibre plate", "acrylic_cast": "cast acrylic", "delrin": "Delrin", "POM_C": "POM-C acetal", "birch_ply": "birch plywood", "yellow_pine": "southern yellow pine", "white_pine": "eastern white pine", **{k: v[0] for k, v in MORE.items()}}
PROCESS = {"cnc": "machined", "laser": "laser cut", "sheet": "bent from sheet", "fdm": "3D printed"}
FORM = r"(?:(?:(?:made|cut|bent|folded|saw|cut it|make it|bend it|sawn|milled|machined) )*(?:from|out of|of|use|using|as) (?:a |an |one |some |piece of )*)"          # "cut it from", before the form of metal a part starts from
SAWN = {"cnc": "sawn and sanded", "laser": "laser cut"}          # what the same ways of making it are called in solid wood; a laser is offered there only when it was asked for, because these are boards and not thin sheets (MY CHOICE)
GRAINS = (("arm", "along the arm"), ("back", "up the back"), ("width", "across the width"))
DIRS = {"down": "downward", "up": "upward", "out": "straight out", "in": "straight in", "side": "sideways"}
SIZES = [f"M{d:g}" for d in SCREWS if 2 <= d <= 24]
WHAT = {"wall_thickness": "Wall thickness", "plate_thickness": "Plate thickness", "thickness": "Thickness", "fillet_r": "Inside corner radius", "arm_length": "Arm length", "outer_diameter": "Outside diameter", "floor_thickness": "Floor thickness", "rib_thickness": "Rib thickness"}
LIMIT = {"max_deflection_mm": ("Most it may bend", "mm"), "min_safety_factor": ("Safety margin", "x"), "max_mass_g": ("Most it may weigh", "g"), "min_wall_mm": ("Thinnest wall allowed", "mm")}
PARAM = {"t": "Thickness", "t_fixed": "Thickness at the mounting", "t_load": "Arm thickness", "t_rib": "Rib thickness", "t_base": "Base thickness", "t_seat": "Seat thickness", "wall_u": "Wall thickness", "wall_v": "End wall thickness", "floor": "Floor thickness", "rib": "Rib thickness", "rim": "Rim width",
         "ring": "Ring thickness", "tube": "Tube wall", "web": "Web thickness", "L": "Length", "OD": "Outside diameter", "W": "Length", "H": "Width", "b": "Width", "t_wall": "Back thickness", "t_shelf": "Shelf thickness"}
ALSO = {"e_fixed": "Extra height of the back leg", "e_width": "Extra width", "bend": "Inside radius of the bend", "wide": "Width", "r": "Inside corner radius", "length": "Length", "depth": "Depth"}          # sizes the search chooses that another dimension already shows
HOLD = "hold_"          # a job key for a size the search chose: hold_t = [6, 6] keeps the parameter t at 6
OWN = ("text", "spec", "facts", "try")
LIPS = ("lip_height", "hook_depth", "lip", "hook_height")          # request/synth/peg.py and angle.py
THICKS = ("thickness", "plate_thickness")
TIP = 12.0          # mm from the end of an arm with a lip to the middle of its load when nobody says where it is (request/frames.py); runs saved before 2 Jan 2027 have it without a lip too
THING = re.compile(r"\b(pipe|tube|rod|shaft|bar|pole|bearing|pin|axle|dowel|handle|cable|hose)s?\b", re.I)


def material(key):
    """a material key in words"""
    return METAL.get(key) or str(key or "").replace("_", " ")


def hold_label(key):
    p = key[len(HOLD):] if key.startswith(HOLD) else key
    return PARAM.get(p) or ALSO.get(p) or _nice(p)


def way(f, q, longer):
    """which way a hole spacing (`dx` or `dy`) runs, in words: as the part hangs on a wall, or along and across a flat one"""
    n = str(f.get("normal") or "")
    if n[1:] in ("x", "y"):
        return "side to side" if q == "dx" else "up and down"
    return "along" if longer else "across"


def _nice(s):
    s = re.sub(r"[_-]+", " ", str(s)).strip()
    return s[:1].upper() + s[1:]


def title(spec):
    n = _nice((spec or {}).get("name") or "part")
    if n == "Bracket" and re.search(r"\bT[- ]?(?:shaped? )?bracket\b", str((spec or {}).get("text") or "")):
        n = "T bracket"
    n = re.sub(r"^Mount (?=plate|bracket|block)", "Mounting ", n)
    motor = re.search(r"\bnema[ -]?(\d+)\b", str((spec or {}).get("text") or ""), re.I)
    if motor and "nema" not in n.lower():
        n = f"NEMA {motor[1]} {n[:1].lower()}{n[1:]}"
    return re.sub(r"\bnema\b", "NEMA", re.sub(r"^(L|U|T|Z) ", lambda m: m[1] + " ", n), flags=re.I)


FITS = re.compile(r"slid|clearance|press|h7|exact|loose|fits?\b", re.I)          # nobody said how the thing in a plain hole fits, so nothing is claimed about it; "press fit" can still be asked for


def plain(why):
    """an assumption's reason as a person reads it"""
    w = re.sub(r"\bMY CHOICE( of \w+)?\b", "a choice made here", str(why or "")).strip()
    w = re.sub(r"^NEMA (\d+) face: .*", r"the standard NEMA \1 motor face, NEMA ICS 16", w)
    w = re.sub(r"'pine' is taken as eastern white pine.*", "you said \u201cpine\u201d, and eastern white pine is the weaker of the two there are figures for", w)
    w = re.sub(r"^the request names no process.*", "you didn\u2019t say; a part like this is usually machined, and a plastic one printed", w)
    w = re.sub(r"^(?:no material stated: |the request names no material).*", "you didn\u2019t name one, so it is picked while the part is worked out", w)
    w = re.sub(r"'(\w+)' is taken as (\w+), the commonest grade \(matdb\.py\)", lambda m: f"you said \u201c{m[1]}\u201d, and {material(m[2])} is the commonest grade", w, count=1)
    w = re.sub(r"\((?:\w+\.py|[a-z]+/[\w/]+\.(?:py|json))\)|, (?:cad|request)/[\w/]+\.(?:json|py)\b", "", w)
    w = re.sub("|".join(rf"\b{re.escape(k)}\b(?! steel)" for k in MATERIALS if not k.isdigit()), lambda m: material(m[0]), w)
    w = w.replace("the judge", "the checks").replace("the generator chooses", "chosen here").replace("the generator", "Phlasma").replace("the spec has no key for the lip, so ", "").replace("fdm", "3D printing").replace("cnc", "machining")
    return re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s{2,}", " ", w)).strip()


# ---------------------------------------------------------------- the values
def _hi(v, least):
    """the far end of a range: four times the value asked for, at least `least`, rounded to something a person would pick"""
    x = max(4 * v, least)
    p = 10 ** math.floor(math.log10(x))
    return float(next(k * p for k in (1, 2, 2.5, 5, 10) if k * p >= x - 1e-9))


def _length(key, label, v, hint="", least=20, **kw):
    small = v < 20
    return {"key": key, "label": label, "unit": "mm", "type": "number", "min": 0.5 if small else 1, "max": _hi(v, least), "step": 0.5 if small else 1, "value": v, "hint": hint, **kw}


def _num(key, label, unit, v, lo, hi, step, hint="", **kw):
    return {"key": key, "label": label, "unit": unit, "type": "number", "min": lo, "max": hi, "step": step, "value": v, "hint": hint, **kw}


def _choice(key, label, v, pairs, hint="", **kw):
    rows = [{"value": k, "label": w} for k, w in pairs]
    if v not in [k for k, _ in pairs]:
        rows.insert(0, {"value": v, "label": kw.pop("unsaid", "not said") if v is None else str(v)})
    kw.pop("unsaid", None)
    return {"key": key, "label": label, "unit": "", "type": "choice", "choices": rows, "value": v, "hint": hint, **kw}


def _axes(spec):
    """the overall sizes in words: {axis: label}. A word the request put beside a size wins: "200 mm long" is a length, whichever way the part lies"""
    out, text = _lie(spec), str(spec.get("text") or "").lower()
    for a, q in (spec.get("size_mm") or {}).items():
        v = q.get("eq")
        m = v and re.search(rf"(?<![\d.]){v:g}(?:\.0+)?\s*(?:mm|millimet\w+)?[\s-]*(long|wide|high|tall|thick|deep)\b", text)
        w = m and {"long": "Length", "wide": "Width", "high": "Height", "tall": "Height", "thick": "Thickness", "deep": "Depth"}[m[1]]
        if w and w not in [out[b] for b in out if b != a and b in spec["size_mm"]]:
            out[a] = w
    return out


def _lie(spec):
    fs, eq = spec.get("interfaces") or [], {a: next(iter(v.values())) for a, v in (spec.get("size_mm") or {}).items()}
    normals = {f["normal"][1] for f in fs if f.get("normal")}
    if any(f["kind"] == "cavity" for f in fs):
        return {"x": "Length", "y": "Width", "z": "Height"} if eq.get("x", 1) >= eq.get("y", 0) else {"x": "Width", "y": "Length", "z": "Height"}
    if len(normals) > 1 and any(f.get("role") == "fixed" and f["normal"][1] == "x" for f in fs):
        sawn = any(a.get("key") == "context.board" for a in spec.get("assumed") or [] if isinstance(a, dict))
        return {"x": "Depth, out from the wall", "y": "Board thickness" if sawn else "Width", "z": "Height"}
    thin = next(iter(normals)) if len(normals) == 1 else "z"
    rest = [a for a in "xyz" if a != thin]
    big = max(rest, key=lambda a: eq.get(a, 0))
    round_ = any(d["what"] == "outer_diameter" for d in spec.get("stated_dims") or [])
    rest_known = any(eq.get(a) for a in rest)
    flat = not round_ and rest_known and eq.get(thin, 0) <= 0.5 * max([eq.get(a, 0) for a in rest] + [0]) or round_ and eq.get(thin, 0) <= 0.4 * max([eq.get(a, 0) for a in rest] + [0])
    flat = flat or not rest_known and bool(re.search(r"plate|washer|sheet|disc|gasket|shim", str(spec.get("name")).replace("_", " ")))
    return {thin: "Thickness" if flat else "Length" if round_ else "Height", **{a: "Length" if a == big else "Width" for a in rest}}


def _dir(f, normal):
    """the direction word of a force, or None when it is at an angle; `normal` is the fixed face's (it points out of the part, into the wall)"""
    k = max(range(3), key=lambda i: abs(f[i]))
    if math.hypot(*(f[i] for i in range(3) if i != k)) > 1e-6 * abs(f[k]):
        return None
    if k == 2 and (not normal or normal[1] != "z"):
        return "down" if f[2] < 0 else "up"
    if not normal:
        return "down" if k == 2 and f[2] < 0 else "up" if k == 2 else "side"
    if "xyz"[k] == normal[1]:
        return "in" if (f[k] > 0) == (normal[0] == "+") else "out"
    return "side"


def _turn(size, word, normal, was):
    """a force of `size` N in the direction a word names"""
    n = normal or "-z"
    k, sg = "xyz".index(n[1]), 1 if n[0] == "+" else -1
    f = [0.0, 0.0, 0.0]
    if word in ("down", "up") and k != 2:
        f[2] = -size if word == "down" else size
    elif word in ("in", "out"):
        f[k] = size * sg * (1 if word == "in" else -1)
    elif word == "side":
        j = next((i for i in (1, 0) if i != k), 0)
        j = max((i for i in range(3) if i not in (k, 2 if k != 2 else k)), key=lambda i: abs(was[i])) if any(abs(was[i]) > 0 for i in range(3) if i not in (k, 2)) else j
        f[j] = math.copysign(size, was[j] or 1)
    else:
        f[2] = -size if word == "down" else size
    return f


def _why(spec):
    return {str(a["key"]): a for a in spec.get("assumed") or [] if isinstance(a, dict)}


def rows_of(spec):
    """{interface: "Wall screws" or "Shelf screws"} of a bracket that is screwed to the wall and up into what lies on it; {} for any other part"""
    rows = [f for f in spec.get("interfaces") or [] if f["kind"] == "bolt_pattern"]
    wall = [f for f in rows if f.get("role") == "fixed" and str(f.get("normal"))[1:] in ("x", "y")]
    shelf = [f for f in rows if f.get("role") != "fixed" and str(f.get("normal"))[1:] == "z"]
    if len(rows) != 2 or len(wall) != 1 or len(shelf) != 1 or not re.search("bracket", str(spec.get("name"))):
        return {}
    return {wall[0]["id"]: "Wall screws", shelf[0]["id"]: "Shelf screws"}


def _fields(spec, like=None):
    """[(input, put(spec, value))] of a spec, in the order of the sentence. `path`s name the assumption an input goes by"""
    out, fs, size = [], spec.get("interfaces") or [], spec.get("size_mm") or {}
    derived = {d["key"] for d in (like or spec).get("derived") or []}          # `like`: the request itself, for an edited part, so that a load asked for in kg stays in kg
    fixed = next((f for f in fs if f.get("role") == "fixed"), None)
    described, text = bool(spec.get("solid")), str(spec.get("text") or "").lower()

    def add(i, put, *paths):
        out.append(({**i, "paths": [p for p in paths if p]}, put))

    def at(*path):
        def put(s, v):
            q = s
            for p in path[:-1]:
                q = q[p]
            q[path[-1]] = v
        return put
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)

    # ---- sizes
    od = next((n for n, d in enumerate(spec.get("stated_dims") or []) if d["what"] == "outer_diameter" and d.get("op", "eq") == "eq" and num(d["value"])), None)
    skip = set()
    if od is not None and not described:
        v0 = spec["stated_dims"][od]["value"]
        skip = {a for a, s in size.items() if s.get("eq") == v0}
        skip = skip & {"x", "y"} if len(skip) == 3 else skip          # as long as it is wide: its length is still its own

        def put_od(s, v, axes=tuple(skip)):
            s["stated_dims"][od]["value"] = v
            for a in axes:
                s["size_mm"][a]["eq"] = v
        add(_length("outside_d", "Outside diameter", v0), put_od, f"stated_dims.{od}")
    if not described:
        for a in sorted(size, key=lambda a: (["Length", "Depth, out from the wall", "Width", "Depth", "Height", "Thickness", "Board thickness"].index(_axes(spec)[a]))):
            for op, v in size[a].items():
                if a not in skip and num(v):
                    add(_length(f"size_{a}" + ("" if op == "eq" else f"_{op}"), _axes(spec)[a] + {"eq": "", "max": ", at most", "min": ", at least"}[op], v), at("size_mm", a, op), f"size_mm.{a}", f"size_mm.{a}.{op}", "size")
        for n, d in enumerate(spec.get("stated_dims") or []):
            if n != od and num(d["value"]):
                more = {"eq": "", "max": ", at most", "min": ", at least"}[d.get("op", "eq")]
                add(_length("lip", "Lip height", d["value"], "How far the end is turned up, from the face the load sits on.") if d["what"] in LIPS else _length("thick" if like and n >= len(like.get("stated_dims") or []) and d["what"] in THICKS else f"dim_{n}", (WHAT.get(d["what"]) or _nice(d["what"])) + more, d["value"], what=d["what"]), at("stated_dims", n, "value"), f"stated_dims.{n}")
    for k, d in (spec.get("dims") or {}).items():
        if "value" in d and num(d["value"]):
            q = f"{d.get('quote') or ''} {d.get('why') or ''}".lower()
            whole = bool(re.match(r"n(_|\d|$)|count|num", k)) and d["value"] == int(d["value"])
            ang = not whole and bool(re.search(r"deg|\u00b0|angle", f"{k} {q}"))
            name = {"od": "Outside diameter", "id": "Inside diameter", "l": "Length", "w": "Width", "h": "Height", "t": "Thickness", "d": "Diameter", "r": "Radius"}.get(k.lower()) or _nice(re.sub(r"_(mm|d|w|l|h|t|r)$", lambda m: {"d": " diameter", "w": " width", "l": " length", "h": " height", "t": " thickness", "r": " radius"}.get(m[1], ""), k))
            if len(name) < 3:          # a letter says nothing: the words it was read from do
                name = {"apart": "Holes apart", "spacing": "Holes apart", "thick": "Thickness", "wide": "Width", "long": "Length", "high": "Height", "tall": "Height", "deep": "Depth"}.get(next(iter(re.findall(r"apart|spacing|thick|wide|long|high|tall|deep", q)), ""), f"Size {name}")
            hint = f"From your words \u201c{d['quote']}\u201d." if d.get("quote") else ""
            i = _num(f"d_{k}", name, "", int(d["value"]), 1, max(12, 4 * int(d["value"])), 1, hint) if whole else _num(f"d_{k}", name, "\u00b0", d["value"], -180 if d["value"] < 0 else 0, 360, 1, hint) if ang else _length(f"d_{k}", name, d["value"], hint) if d["value"] > 0 else None
            if i:
                add(i, at("dims", k, "value"), f"dims.{k}")

    if not described and fixed is not None and fixed["normal"][1] == "x" and re.search("bracket|hook", str(spec.get("name"))):          # sizes nobody gave: they stay open, and can be named later ("height 60 mm")
        ax, far = _lie(spec), max([v for q in size.values() for v in q.values() if num(v)] + [100.0])

        def unsaid(key, label, put, hi, *paths):
            add({**_length(key, label, far, least=hi), "value": None, "open": True}, put, *paths)
        for a in "xyz":
            if a not in size:
                unsaid(f"size_{a}", ax[a], lambda s, v, a=a: s.setdefault("size_mm", {}).__setitem__(a, {"eq": v}), 100, f"size_mm.{a}")
        dims_ = [d["what"] for d in spec.get("stated_dims") or []]
        grow = lambda what: lambda s, v: s.setdefault("stated_dims", []).append({"what": what, "value": v, "of": None, "op": "eq"})
        if not any(w in THICKS for w in dims_) and ax["y"] != "Board thickness":
            unsaid("thick", "Thickness", grow("plate_thickness"), 20, "thick")
        if not any(w in LIPS for w in dims_):
            unsaid("lip", "Lip height", grow("lip_height"), 20, "lip")
    # ---- what it is held by, what it holds
    holes = [f for f in fs if f["kind"] == "bolt_pattern"]
    for n, f in enumerate(fs):
        if described:
            continue          # a described shape has its sizes in dims; its interfaces follow them
        k, who, pre = f["kind"], f"interfaces.{f['id']}", ("" if len(holes) < 2 or f["kind"] != "bolt_pattern" else (rows_of(spec).get(f["id"]) or _nice(f["id"])) + ": ")
        if pre in ("Wall screws: ", "Shelf screws: "):          # which row it is says already that they are screws
            short = {"Wood screw size": "size", "Screw size": "size", "Number of screws": "how many", "Number of holes": "how many", "Screws apart": "distance apart", "Holes apart": "distance apart", "Screw heads": "heads"}
            lab = lambda s, pre=pre, short=short: pre + short.get(s, s[:1].lower() + s[1:])
        else:
            lab = lambda s, pre=pre: pre + (s[:1].lower() + s[1:] if pre and not re.match(r"[A-Z]{2}", s) else s)
        if k == "bolt_pattern":
            if f.get("wood_screw"):
                def put_wood(s, v, n=n):
                    s["interfaces"][n].update(wood_screw=v, d_mm=timber.HOLES[v])
                inch = str(f["wood_screw"]).startswith("#")
                add(_choice(f"i{n}_wscrew", lab("Wood screw size"), f["wood_screw"], [(q, q) for q in timber.SCREWS if q.startswith("#") == inch] + [(q, q) for q in timber.SCREWS if q.startswith("#") != inch]), put_wood, f"{who}.screw", who)
            elif f.get("screw"):
                def put_screw(s, v, n=n, f=f, who=who):
                    g, was = s["interfaces"][n], float(f["screw"][1:])
                    g["screw"] = v
                    for q in ("dx", "dy"):          # a spacing that was only a rule of thumb about the screw follows it
                        a = _why(spec).get(f"{who}.{q}")
                        if a and "screw diameters" in str(a["why"]) and g.get(q) == 8 * was:
                            g[q] = 8 * float(v[1:])
                add(_choice(f"i{n}_screw", lab("Screw size"), f["screw"], [(q, q) for q in SIZES]), put_screw, f"{who}.screw", who)
            elif num(f.get("d_mm")):
                add(_length(f"i{n}_d", lab("Hole diameter"), f["d_mm"]), at("interfaces", n, "d_mm"), f"{who}.d_mm", who)
            if f["layout"] in ("line", "circle") or f["layout"] == "rect":
                def put_count(s, v, n=n):
                    g = s["interfaces"][n]
                    if g["layout"] == "rect" and v == 2:          # two of the four: in a line along the longer spacing
                        g.update(layout="line", count=2, **({"dy": None} if g["dx"] >= g["dy"] else {"dx": None}))
                    elif g["layout"] == "line" and v == 1:
                        g.update(layout="single", count=1, dx=None, dy=None)
                    else:
                        g["count"] = int(v)
                i = _choice(f"i{n}_count", lab("Number of holes"), 4, [(4, "four"), (2, "two")], number=True) if f["layout"] == "rect" else _num(f"i{n}_count", lab("Number of screws" if f.get("wood_screw") else "Number of holes"), "", f["count"], 2 if f["layout"] == "circle" else 1, 36 if f["layout"] == "circle" else 12, 1, count=True)
                add(i, put_count, f"{who}.count", who)
            both = bool(f.get("dx") and f.get("dy"))
            for q, w in (("dx", "length"), ("dy", "width")):
                if num(f.get(q)):
                    def put_gap(s, v, n=n, q=q):
                        if s["interfaces"][n].get(q) is not None:
                            s["interfaces"][n][q] = v
                    w = w if not both or f["dx"] >= f["dy"] else {"length": "width", "width": "length"}[w]
                    add(_length(f"i{n}_{q}", lab(f"Holes apart, {way(f, q, w == 'length')}" if both else "Screws apart" if f.get("wood_screw") else "Holes apart"), f[q], "Measured from the middle of one hole to the middle of the next."), put_gap, f"{who}.{q}", who)
            if num(f.get("bcd_mm")):
                add(_length(f"i{n}_bcd", lab("Bolt circle"), f["bcd_mm"], "The diameter of the circle the holes sit on."), at("interfaces", n, "bcd_mm"), f"{who}.bcd_mm", who)
            if f.get("screw") and f["hole"] in ("clearance", "tapped") or f.get("wood_screw"):
                if f.get("screw"):
                    add(_choice(f"i{n}_hole", lab("Kind of hole"), f["hole"], [("clearance", "pass-through"), ("tapped", "threaded")], "A screw slides through a pass-through hole, and bites into a threaded one.", plain_default=f["hole"] == "clearance" and "clearance" not in text), at("interfaces", n, "hole"), f"{who}.hole")
                if f["hole"] == "clearance" or f.get("wood_screw"):
                    def put_head(s, v, n=n):
                        s["interfaces"][n].update(countersunk=v == "sunk", counterbored=v == "pocket")
                    i = _choice(f"i{n}_head", lab("Screw heads"), "sunk" if f.get("countersunk") else "pocket" if f.get("counterbored") else "flat", [("flat", "on the surface"), ("sunk", "countersunk flush"), ("pocket", "sunk in a counterbore")])
                    add({**i, **({} if f.get("countersunk") or f.get("counterbored") else {"plain_default": True})}, put_head, f"{who}.countersunk", f"{who}.counterbored")
        elif k == "bore":
            m = THING.search(str(spec.get("text") or ""))
            name = f"{m[1].capitalize()} diameter" if m and f["id"] == "held" else "Middle hole diameter" if sum(x["kind"] == "bore" for x in fs) == 1 and any(num(x.get("d_mm")) for x in holes) and [q or 0 for q in f["at"]] == [0, 0, 0] else "Hole diameter" if sum(x["kind"] == "bore" for x in fs) == 1 else f"{_nice(f['id']).replace('Bore', 'Hole ')} diameter".replace("Hole  ", "Hole ")
            add(_length(f"i{n}_d", name, f["d_mm"]), at("interfaces", n, "d_mm"), f"{who}.d_mm")
            add(_choice(f"i{n}_fit", "Fit", f["fit"], [("clearance", "sliding"), ("H7", "close, H7"), ("press", "press"), ("plain", "exactly that size")], "How the thing in the hole fits. Sliding leaves a little room.", plain_default=not FITS.search(text), open=not (m and f["id"] == "held") and not FITS.search(text)), at("interfaces", n, "fit"), f"{who}.fit")
            if num(f.get("min_length_mm")):
                add(_length(f"i{n}_len", "Length of the hole, at least", f["min_length_mm"]), at("interfaces", n, "min_length_mm"), f"{who}.min_length_mm")
        else:
            words = {"d_mm": "diameter", "length_mm": "length", "w_mm": "width", "l_mm": "length", "h_mm": "height", "depth_mm": "depth"}
            name = {"boss": "Peg", "slot": "Slot", "cavity": "Inside", "pad": "Pad"}.get(k, _nice(f["id"]))
            if sum(x["kind"] == k for x in fs) > 1:
                name = _nice(f["id"])
            for q, w in words.items():
                if num(f.get(q)) and f"{who}.{q}" not in derived and f"interfaces.{n}.{q}" not in derived:
                    add(_length(f"i{n}_{q[:-3]}", f"{name} {w}", f[q]), at("interfaces", n, q), f"{who}.{q}", who)
    for n, w in enumerate(spec.get("loads") or []):
        more = f" {n + 1}" if len(spec["loads"]) > 1 else ""
        on = next((f for f in fs if f["id"] == w["on"]), None)
        if w.get("force_n"):
            f, N = w["force_n"], math.hypot(*w["force_n"])
            kg = f"loads.{n}.force_n" in derived
            word = _dir(f, fixed and fixed["normal"])

            def put_force(s, v, n=n, kg=kg):
                f = s["loads"][n]["force_n"]
                r = v * (G0 if kg else 1) / math.hypot(*f)
                s["loads"][n]["force_n"] = [round(x * r, 6) for x in f]
            i = _num(f"load{n}", "Load" + more, "kg" if kg else "N", (round(N / G0, 2) if abs(N / G0 - round(N / G0, 2)) < 1e-4 else round(N / G0, 6)) if kg else N, 0.1 if kg else 1, _hi(N / G0, 5) if kg else _hi(N, 100), 0.5 if kg and N < 200 else 1 if kg or N < 500 else 10, "" if kg else "10 newtons is about the weight of 1 kg.")
            add(i, put_force, f"loads.{n}.force_n", f"loads.{n}")
            if word:
                def put_dir(s, v, n=n):
                    f = s["loads"][n]["force_n"]
                    s["loads"][n]["force_n"] = _turn(math.hypot(*f), v, fixed and fixed["normal"], f)
                flat = fixed and fixed["normal"][1] == "z"
                add(_choice(f"load{n}_dir", f"Load{more} direction", word, [(q, ({"in": "straight up against it", "out": "hanging straight down"} if fixed["normal"][0] == "+" else {"in": "straight down onto it", "out": "straight up off it"}).get(q, t) if flat else t) for q, t in DIRS.items() if not (flat and q in ("down", "up"))], plain_default=kg), put_dir, f"loads.{n}.direction")
        elif num(w.get("pressure_mpa")):
            add(_num(f"load{n}", "Pressure" + more, "MPa", w["pressure_mpa"], 0.001, _hi(w["pressure_mpa"], 1), 0.01), at("loads", n, "pressure_mpa"), f"loads.{n}.pressure_mpa")
        elif w.get("moment_nmm"):
            N = math.hypot(*w["moment_nmm"])

            def put_turn(s, v, n=n):
                f = s["loads"][n]["moment_nmm"]
                r = v * 1000 / math.hypot(*f)
                s["loads"][n]["moment_nmm"] = [round(x * r, 6) for x in f]
            add(_num(f"load{n}", "Torque" + more, "N m", N / 1000, 0.01, _hi(N / 1000, 5), 0.1), put_turn, f"loads.{n}.moment_nmm")
        if on is not None and fixed is not None and not described and on is not fixed:
            k = "xyz".index(fixed["normal"][1])
            v = on["at"][k]
            if num(v) and abs(v) > 0 and not any(i["key"] == f"i{fs.index(on)}_reach" for i, _ in out):
                sg = math.copysign(1, v)

                def put_reach(s, v, j=fs.index(on), k=k, sg=sg):
                    s["interfaces"][j]["at"][k] = sg * v
                add(_length(f"i{fs.index(on)}_reach", "Distance from the " + ("wall" if fixed["normal"][1] == "x" else "top" if fixed["normal"] == "+z" else "base"), abs(v), "From the mounting face to the middle of the load."), put_reach, f"interfaces.{on['id']}.at", f"interfaces.{on['id']}.at.{k}")
    for n, f in enumerate(spec.get("features") or []):
        if num(f.get("value_mm")) and not described:
            add(_length(f"feature_{n}", {"fillet": "Inside corner radius", "chamfer": "Chamfer", "rib": "Rib thickness", "cutout": "Cutout", "corner_radius": "Corner radius"}[f["kind"]], f["value_mm"]), at("features", n, "value_mm"), f"features.{n}")

    # ---- made of, made how, how strong
    mats = [(k, material(k)) for k in MATERIALS if k not in MORE or k in COMMON or k == spec.get("material")]
    add(_choice("material", "Material", spec.get("material"), mats, unsaid="any material"), at("material"), "material", "context.material")
    sawn = timber.solid(spec) and not described
    if sawn:
        ways = [(timber.way(spec, w), t) for w, t in GRAINS] if timber.is_bracket(spec) else [(timber.way(spec, None), "along the length"), (timber.way(spec, "width"), "across the width")]
        ways = list(dict(reversed(ways)).items())[::-1]          # two words for one axis: the first stands
        add(_choice("grain", "Grain", spec.get("grain") or ways[0][0], ways, "Wood is many times stronger along its grain than across it."), at("grain"), "grain")
    add(_choice("process", "Process", spec.get("process"), [(k, w) for k, w in (SAWN if sawn else {**PROCESS, "cnc": SAWN["cnc"]} if timber.plywood(spec) and not described else PROCESS).items() if not sawn or k != "laser" or spec.get("process") == k], "How it will be made. It decides which shapes and thicknesses are allowed.", unsaid="any process"), at("process"), "process")
    lim = spec.get("limits") or {}
    for q, (label, u) in LIMIT.items():
        v = lim.get(q)
        if num(v):
            i = _num(f"limit_{q}", label, u, v, 1, 10, 0.1, _breaks(sawn)) if u == "x" else _num(f"limit_{q}", label, u, v, 0.01 if u == "mm" else 1, _hi(v, 1), 0.01 if u == "mm" and v < 1 else 0.1 if u == "mm" else 1)
            add(i, at("limits", q), f"limits.{q}", q)
        elif q == "min_safety_factor" and spec.get("loads"):
            base = MATERIALS.get(spec.get("material") or ("PLA" if spec.get("process") == "fdm" else "6061_T6"), {}).get("sf", 2.0)
            add(_num(f"limit_{q}", label, u, base, 1, 10, 0.1, _breaks(sawn) + (" " + WOOD_MARGIN if sawn and base == 3 else ""), own=True), at("limits", q), f"limits.{q}")
    return out


# Wood Handbook (FPL-GTR-282), table 5-6: coefficient of variation 16 % in bending, 25 % in tension across the grain. The 3 itself is our choice (matdb.py)
WOOD_MARGIN = "Wood is held to 3 times the load, our choice: strength varies from board to board by about 16% in bending and 25% across the grain (USDA Wood Handbook, table 5-6)."


def _breaks(sawn):
    return "How many times the load it holds before it " + ("breaks." if sawn else "stays bent, or breaks if it is brittle.")


def tape(s, v, up=False):
    """an assumed size on the tape the person reads: to a sixteenth of an inch for a part asked for in inches, else as it is. Screws come closer together, a load goes further out"""
    e = 25.4 / 16
    return v if s.get("grid") != "in" else round((math.ceil(v / e - 1e-9) if up else math.floor(v / e + 1e-9)) * e, 6)


def _settle(s, base, ch=()):
    """what follows from the values that were changed: a box's inside from its outside and walls, as the request module worked it out"""
    for a in [*(base.get("assumed") or []), *(base.get("derived") or [])]:          # a load nobody placed, or placed "at the end", acts at the end of the arm, so it goes where the end goes
        m = re.fullmatch(r"interfaces\.(\w+)\.at", str(a.get("key")))
        n = next((n for n, f in enumerate(s.get("interfaces") or []) if m and f["id"] == m[1]), None)
        if n is None or f"i{n}_reach" in ch or not str(a.get("why")).startswith(("the load acts at the end of the arm", "load at the end of the arm")):
            continue
        for k, q in enumerate("xyz"):
            x, was, at = (s.get("size_mm") or {}).get(q, {}).get("eq"), (base.get("size_mm") or {}).get(q, {}).get("eq"), base["interfaces"][n]["at"][k]
            in_ = next((f for f in (lambda q: 0.0, lambda q: min(TIP, q / 4)) if was and isinstance(at, (int, float)) and abs(abs(at) - tape(base, round(was - f(was), 6), up=True)) < 1e-6), None)
            if x and in_ and x != was:
                s["interfaces"][n]["at"][k] = math.copysign(tape(s, round(x - in_(x), 6), up=True), at)
                for q in [*(s.get("assumed") or []), *(s.get("derived") or [])]:
                    if q["key"] == a["key"]:
                        q["value"] = abs(s["interfaces"][n]["at"][k])
    for a in base.get("assumed") or []:          # the screws up into the shelf keep their place along the arm
        m = re.fullmatch(r"interfaces\.(\w+)\.at", str(a.get("key")))
        f = next((f for f in s.get("interfaces") or [] if m and f["id"] == m[1]), None)
        x, was = ((q.get("size_mm") or {}).get("x", {}).get("eq") for q in (s, base))
        if f and str(a.get("why")).startswith("where the screws go up into the shelf") and x and was and x != was and isinstance(f["at"][0], (int, float)):
            f["at"][0] = tape(s, round(f["at"][0] * x / was, 3))
            n = s["interfaces"].index(f)
            if f"i{n}_dx" not in ch and f.get("dx"):
                f["dx"] = tape(s, round(f["dx"] * x / was, 3))
    for a in base.get("assumed") or []:          # screws nobody gave a spacing stay where the leg on the wall has room for them
        m = re.fullmatch(r"interfaces\.(\w+)\.dy", str(a.get("key")))
        n = next((n for n, f in enumerate(s.get("interfaces") or []) if m and f["id"] == m[1]), None)
        f = s["interfaces"][n] if n is not None else {}
        if f.get("normal") == "-x" and f.get("screw") and f.get("dy") and f.get("layout") == "line" and f"i{n}_dy" not in ch and "screw diameters" in str(a.get("why")) and ("size_z" in ch or "process" in ch) and re.search("bracket|hook", str(s.get("name"))):
            from ..request.frames import corner, spacing
            up = sum(d["value"] for d in s.get("stated_dims") or [] if d["what"] in LIPS)
            high = (s.get("size_mm") or {}).get("z", {}).get("eq")
            f["dy"] = next(q for q in s["assumed"] if q["key"] == a["key"])["value"] = tape(s, spacing(float(f["screw"][1:]), high and high - up, max(1, f["count"] - 1), corner(s.get("process"), s.get("material"), next((d["value"] for d in s.get("stated_dims") or [] if d["what"] in THICKS), None))))
    wall = next((d["value"] for d in s.get("stated_dims") or [] if d["what"] == "wall_thickness" and d.get("op", "eq") == "eq"), None)
    for d in base.get("derived") or []:
        m = re.fullmatch(r"interfaces\.(\w+)\.(w_mm|l_mm|depth_mm)", d["key"])
        f = m and next((f for f in s["interfaces"] if f["id"] == m[1]), None)
        why, axis = str(d.get("why")), {"w_mm": "x", "l_mm": "y", "depth_mm": "z"}[m[2]] if m else None
        out = (s.get("size_mm") or {}).get(axis, {}).get("eq") if axis else None
        if f and out and wall and why in ("outside less two walls", "outside less the floor"):
            v = out - (2 if "two" in why else 1) * wall
            if v <= 0:
                raise BadJob(f"walls {wall:g} mm thick leave no room inside {out:g} mm")
            f[m[2]] = round(v, 6)
    for a in base.get("assumed") or []:          # the same for walls nobody gave a thickness: the inside follows the outside
        m = re.fullmatch(r"interfaces\.(\w+)\.(w_mm|l_mm|depth_mm)", str(a.get("key")))
        t = m and re.match(r"outside size less the ([\d.]+) mm walls", str(a.get("why")))
        n = next((n for n, f in enumerate(s.get("interfaces") or []) if t and f["id"] == m[1]), None)
        out = n is not None and (s.get("size_mm") or {}).get({"w_mm": "x", "l_mm": "y", "depth_mm": "z"}[m[2]], {}).get("eq")
        if out and f"i{n}_{m[2][:-3]}" not in ch:
            v = out - (1 if m[2] == "depth_mm" else 2) * float(wall or t[1])
            if v <= 0:
                raise BadJob(f"walls {float(wall or t[1]):g} mm thick leave no room inside {out:g} mm")
            s["interfaces"][n][m[2]] = round(v, 6)
    if s.get("dims"):          # every number that was worked out from a dim is worked out again
        for p, e in (base.get("exprs") or {}).items():
            q, keys = s, str(p).split(".")
            for k in keys[:-1]:
                q = q[k] if isinstance(q, dict) else next(w for i, w in enumerate(q) if isinstance(w, dict) and w.get("id") == k or str(i) == k)
            q[int(keys[-1]) if isinstance(q, list) else keys[-1]] = e
    s["derived"] = [d for d in s.get("derived") or [] if s == base]


def edits(job):
    """the flat changes of a job that say something else than its spec"""
    now = {i["key"]: i for i, _ in _fields(job.get("spec") or {})}
    one = lambda k, v: v[0] if now[k].get("open") and isinstance(v, (list, tuple)) and len(v) == 2 and v[0] == v[1] else v          # a size that was open is fixed in the window as [v, v]
    return {k: one(k, v) for k, v in job.items() if k in now and v is not None and one(k, v) != now[k]["value"]}


def held(job):
    """{parameter: size} of the sizes the person holds"""
    return {k[len(HOLD):]: v[0] for k, v in job.items() if k.startswith(HOLD) and isinstance(v, (list, tuple)) and len(v) == 2 and v[0] == v[1]}


def resolve(job):
    """the job `phlasma cad make` runs: the spec with every edit in its place"""
    base = job.get("spec")
    if not isinstance(base, dict):
        raise BadJob("this part has no spec to work from")
    ch = edits(job)
    left = [i["label"] for i, _ in _fields(base) if i["type"] == "number" and not i.get("open") and i["key"] in job and job[i["key"]] is None]
    if left:          # understand.gaps: the request didn't say it, and nothing here makes one up
        raise BadJob(f"{left[0].lower()} isn\u2019t given yet")
    s = copy.deepcopy(base)
    gone = set()
    for i, put in _fields(base):
        if i["key"] in ch:
            put(s, _check(i, ch[i["key"]]))
            gone |= set(i["paths"])
    if ch:
        _settle(s, base, ch)
        s["assumed"] = [a for a in s.get("assumed") or [] if str(a.get("key")) not in gone]
        if "material" in ch:
            s.pop("material_name", None)
        if "material" in ch or timber.sawn(s):
            timber.settle(s)
    out = {"text": job.get("text") or base.get("text") or "", "spec": s, "edited": bool(ch), "hold": held(job)}
    if job.get("facts") is not None and not ch:
        out["facts"] = job["facts"]
    return out


def _check(i, v):
    if i["type"] == "choice":
        if v not in [c["value"] for c in i["choices"]]:
            raise BadJob(f"{i['label'].lower()} can't be {v}")
        return v
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise BadJob(f"{i['label'].lower()} must be a number")
    if not i["min"] <= v <= i["max"]:
        raise BadJob(f"{i['label'].lower()} can be {i['min']:g} to {i['max']:g} {i['unit']}".strip())
    return v


def inputs(job):
    """the values of a made part, as catalog inputs with what each is now and where it came from"""
    base = (job or {}).get("spec")
    if not isinstance(base, dict):
        return []
    try:
        now = resolve(job)["spec"] if edits(job) else base
    except BadJob:
        now = None
    why, ch, out = _why(base), edits(job), []
    live = {i["key"]: i for i, _ in _fields(now, base)} if now else {}
    for i, _ in _fields(base):
        k, first = i["key"], i["value"]
        if i.get("open") and k not in ch:
            continue
        v = ch.get(k, live.get(k, i)["value"])          # a spacing that follows its screw shows what it came to
        a = next((why[p] for p in i["paths"] if p in why), None)
        src = "stated" if k in ch else "assumed" if a or i.get("own") or v is None or v != first else "default" if i.get("plain_default") else "stated"
        if now and k not in live:          # a change took it away: two holes in a row have no second spacing
            continue
        row = {x: y for x, y in i.items() if x not in ("paths", "own", "open", "plain_default", "value", "what")}
        if row["label"] == "Depth, out from the wall":
            row.update(label="Depth", hint=row["hint"] or "How far it stands out from the wall.")
        out.append({**row, "default": first, "required": k.startswith(("size_", "outside_d", "load", "i")) and i["type"] == "number", "value": v, "source": src,
                    "why": "" if src in ("stated", "default") else plain(a["why"]).replace("usually machined, and a plastic one printed", "usually sawn and sanded" if timber.solid(now or base) else "usually machined, and a plastic one printed") if a else "the usual margin for this material" if i.get("own") else "you didn\u2019t say, so it is picked while the part is worked out" if v is None else ""})
    if out:
        out[0]["sentence"] = sentence(now or base, out)
    return out


# ---------------------------------------------------------------- the sentence round them
def sentence(spec, ins):
    """{"main", "tail"}: words with {key} where a value goes. A value no clause has is added at the end by the window, so none is ever hidden"""
    by = {i["key"]: i for i in ins}
    name = title(spec)
    low = name if re.match(r"[A-Z] |NEMA|[A-Z]{2}", name) else name[:1].lower() + name[1:]
    an = "An" if re.match(r"[aeiou]|[lmnsfhrx] ", low, re.I) and not re.match(r"u |uni|one", low, re.I) else "A"
    parts, tail, used, clauses_ = [], [], set(), []

    def has(*ks):
        return all(k in by and k not in used for k in ks)

    def say(where, text):
        used.update(re.findall(r"\{(\w+)\}", text))
        where.append(text)
    lab = {i["label"]: i["key"] for i in ins}
    sizes = [k for k in by if re.fullmatch(r"size_[xyz]", k)]
    if "outside_d" in by:
        say(parts, "{outside_d} across")
    plan = [k for k in sizes if by[k]["label"] in ("Length", "Width")]
    if len(plan) == 2:
        rest = next((k for k in sizes if k not in plan and by[k]["label"] == "Height"), None)
        say(parts, " by ".join(f"{{{k}}}" for k in [*plan, *([rest] if rest else [])]))
    for k in sizes:
        if k not in used:
            say(parts, f"{{{k}}} " + {"Length": "long", "Width": "wide", "Height": "high", "Thickness": "thick", "Board thickness": "thick", "Depth, out from the wall": "deep", "Depth": "deep"}[by[k]["label"]])
    if has("lip") and isinstance(by["lip"]["value"], (int, float)):
        say(clauses_, "its end turned up {lip}")
    for w, t in (("Wall thickness", "with walls {} thick"), ("Plate thickness", "{} thick"), ("Thickness", "{} thick")):
        if lab.get(w) in by and has(lab[w]):
            say(parts, t.format(f"{{{lab[w]}}}"))
    loads = []
    for n, w in enumerate(spec.get("loads") or []):
        if has(f"load{n}"):
            t = "{load%d}" % n + ("{~load%d}" % n if by[f"load{n}"]["unit"] == "N" else "") + (" {load%d_dir}" % n if has(f"load{n}_dir") else "")
            r = next((k for k in by if re.fullmatch(r"i\d+_reach", k) and (spec["interfaces"][int(k[1:-6])]["id"] == w["on"])), None)
            if r and has(r):
                t += f" at {{{r}}} from the " + by[r]["label"].split()[-1]
            used.update(re.findall(r"\{(\w+)\}", t))
            loads.append(t)
    clauses = []
    for n, f in enumerate(spec.get("interfaces") or []):
        p = f"i{n}_"
        if f["kind"] == "bolt_pattern" and not spec.get("solid"):
            what = f"{{{p}screw}}" if p + "screw" in by else f"{{{p}d}}"
            n_ = f"{{{p}count}} " if p + "count" in by else ("one " if f["count"] == 1 else f"{f['count']} ")
            t = n_ + (f"{{{p}wscrew}} wood " + ("screw" if f["count"] == 1 else "screws") if p + "wscrew" in by else what + (" {%shole}" % p if p + "hole" in by else "") + (" hole" if f["count"] == 1 else " holes"))
            t += {"Wall screws": " into the " + ("stud" if timber.behind(spec)[0] == "stud" else "wall"), "Shelf screws": " up into the shelf"}.get(rows_of(spec).get(f["id"]), " into the stud" if p + "wscrew" in by and timber.behind(spec)[0] == "stud" and f.get("role") == "fixed" else "")
            if f.get("dx") and f.get("dy") and has(p + "dx", p + "dy"):
                a, b = ("dx", "dy") if f["dx"] >= f["dy"] else ("dy", "dx")
                t += f", {{{p}{a}}} by {{{p}{b}}} apart"
            elif f.get("dx") or f.get("dy"):
                t += f", {{{p}{'dx' if f.get('dx') else 'dy'}}} apart"
            elif p + "bcd" in by:
                t += f" on a {{{p}bcd}} circle"
            say(clauses, t)
        elif f["kind"] == "bore" and p + "d" in by:
            m = by[p + "d"]["label"]
            say(clauses, f"a {{{p}d}} " + ("hole" if m.startswith("Hole") else "hole in the middle" if m.startswith("Middle") else "hole for the " + m.split()[0].lower()))
    first = f"{an} {low}"
    if parts:
        first += (" " if not parts[0].startswith("with") else " ") + ", ".join(parts)
    if loads:
        first += (" that holds " if not parts else ", holding ") + " and ".join(loads)
    clauses += clauses_
    if clauses:
        first += (", with " if parts or loads else " with ") + " and ".join(clauses)
    say(tail, "In {material}, {process}")
    if has("grain"):
        say(tail, "grain {grain}")
    if has("limit_min_safety_factor"):
        say(tail, "built to hold {limit_min_safety_factor} the load")
    if has("limit_max_deflection_mm"):
        say(tail, "bending at most {limit_max_deflection_mm}")
    if has("limit_max_mass_g"):
        say(tail, "weighing at most {limit_max_mass_g}")
    for k in [k for k in by if k.endswith("_fit") and k not in used]:
        say(tail, f"with a {{{k}}} fit")
    for k in [k for k in by if k.endswith("_head") and k not in used]:
        row = rows_of(spec).get(spec["interfaces"][int(k[1:-5])]["id"]) if re.fullmatch(r"i\d+_head", k) else None
        say(tail, f"{row.lower()[:-1] if row else 'screw'} heads {{{k}}}")
    return {"main": first, "tail": ", ".join(tail)}


def summary(job, unit=None):
    """the part in one line for a list: its first three numbers"""
    from .words import value_of
    got = [i for i in inputs(job) if i["type"] == "number" and i["source"] == "stated" and i["unit"]][:3]
    return ", ".join(f"{i['label'].lower()} {value_of(i, i['value'], unit)}" for i in got)


# ---------------------------------------------------------------- a change said in words
CUE = [  # words -> the label they point at (a pattern over labels)
    (r"thick(?:ness)?|thicker|thinner|gauge|boards?", r"hickness"), (r"walls?", r"Wall thickness"), (r"long|length|longer|shorter", r"^Length|Arm length|length"), (r"wide|width|wider|narrower", r"^Width|width"), (r"high|tall|height|higher|taller|lower", r"^Height|height"),
    (r"apart|spacing|between|centres|centers|pitch", r"[Hh]oles apart|[Ss]crews apart|distance apart"), (r"bolt circle|circle|pcd|bcd", r"Bolt circle"), (r"bore|(?:middle|cent(?:er|re)) hole", r"^Middle hole"), (r"lips?|upstand|turned[ -]up", r"^Lip"), (r"stick(?:s|ing)? out|project(?:s|ing|ion)?", r"^Depth"), (r"(?:wall|back|vertical|upright) leg", r"^Height"), (r"bore|hole diameter|(?:middle|cent(?:er|re)) hole", r"Hole(?: \d)? diameter"), (r"outside|od|outer|across", r"Outside diameter"), (r"inside|inner", r"^Inside|Inside diameter"),
    (r"from the wall|from wall|out from|reach(?:es)?|away|arm|further|farther|closer", r"Distance from"), (r"load|holds?|carr(?:y|ies)|force|weight|stronger for", r"^Load( \d)?$|Torque|Pressure"), (r"safety|margin|factor|stronger|sturdier", r"Safety margin"), (r"bend|deflect\w*|sag", r"bend"), (r"weigh|mass|heavy", r"weigh"),
    (r"depth|deep|deeper", r"[Dd]epth"), (r"pipe|tube|rod|shaft|bar|pole|bearing|pin", r"^(Pipe|Tube|Rod|Shaft|Bar|Pole|Bearing|Pin) diameter"), (r"corner|radius|fillet", r"radius"), (r"holes?|screws?|bolts?", r"[Nn]umber of (?:holes|screws)|how many"), (r"holes?", r"[Hh]ole diameter")]
MORE = r"more|longer|wider|deeper|taller|higher|larger|bigger|stronger|sturdier|thicker|further|farther|heavier"
LESS = r"less|shorter|narrower|shallower|lower|smaller|lighter|thinner|closer|fewer"
COUNT = dict(zip("one two three four five six seven eight nine ten twelve".split(), (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12)))
FILL = set("a an the it its to of by with and make be is at in on for please now change set use but from that this should can i want me them mm cm kg n same keep only just instead into have has part add give put let also need want too end front tip".split())


def _material_in(t):
    """the material a text names, by its own word or grade -> key or None"""
    from ..request.parse import _lookup
    ws = re.findall(r"[a-z0-9][a-z0-9.-]*", t)
    for n in (3, 2, 1):
        for a in range(len(ws) - n + 1):
            w = " ".join(ws[a:a + n])
            k = None if re.fullmatch(r"[\d.]+", w) and len(w) < 3 else _lookup(w)
            if k in MATERIALS:
                return k, w
    return None, None


HOLDS = r"(?:(?:and|please|now|also|it|that|which|should|must|can|to|has|have|make|needs?|will|be|able)\s+)*(?:holds?|holding|carr(?:y|ies|ying)|supports?|supporting|takes?|taking|bears?|bearing|load(?:ed)?)?(?:\s+(?:a|the|of|with|up to|load|weight|force))*"


def _first_load(t, job):
    """a load given to a part that was asked for without one ("holds 200 N"). Where a load acts and how it is held belong to the reading of the whole request, so the
    person's own words are read again with the load in them, and every change made since is put back. -> (the new job or None, the question to ask or None, the text that is left, the load's words), or None when the text gives no load"""
    from . import parse as P
    spec = (job or {}).get("spec") or {}
    if spec.get("loads") or not job.get("text"):
        return None
    for q in P._numbers(t):
        if q["kind"] not in ("force", "pounds", "mass", "kgf"):
            continue
        a = max([0] + [m.end() for m in re.finditer(r"[,;]|\band\b|\bbut\b|\.\s", t[:q["at"]])])
        b = min([len(t)] + [q["end"] + m.start() for m in re.finditer(r"[,;]|\band\b|\bbut\b|\.\s|\.$", t[q["end"]:])])
        before, where = t[a:q["at"]], re.sub(r"\s+", " ", t[q["end"]:b]).strip()
        if re.search(r"weigh|mass|heavy|light|at most|under|stock", before + where) or not re.fullmatch(rf"\s*{HOLDS}\s*", before):
            continue
        rest = t[:a] + " " * (b - a) + t[b:]
        for tail in dict.fromkeys((where, "")):
            said = re.sub(r"(?<=\d )(k?)n\b", lambda m: m[1] + "N", f"holds {q['text']} {tail}".strip())
            r = P.parse(str(job["text"]).rstrip(" .,;") + ", " + said)
            if r.get("verb") == "make" and not r.get("refused") and (r["job"].get("spec") or {}).get("loads"):
                left = rest if tail == where else rest + " ; " + where
                if r.get("missing"):
                    return None, r["missing"][0]["question"] + f" Say it with the load, like \u201c{said} at 60 mm from the wall\u201d.", left, said
                new = r["job"]
                keys = {i["key"] for i, _ in _fields(new["spec"])}
                return {**new, **{k: v for k, v in edits(job).items() if k in keys}, **{k: v for k, v in job.items() if k.startswith(HOLD)}}, None, left, said
        return None, "Where does the load sit? I couldn\u2019t place it on this part. Say the whole part again with its load, as a new one.", rest, q["text"]
    return None


def edit(text, job, units=None, drawn=None):
    """a change to a made part -> parse.edit's answer. Only what is named is changed; what isn't understood is given back in `unread`. `drawn` {key: mm}: what the
    sizes nobody gave came to on the part that is open, so "20 mm wider" has something to count from"""
    from . import parse as P, units as U, words
    from .understand import WOOD, question
    t, ins = P._clean(text), inputs(job)
    have = {i["key"] for i in ins}
    ins += [{"default": None, **i} for i, _ in _fields((job or {}).get("spec") or {}) if i.get("open") and i["key"] not in have]          # sizes that were left open can be named too
    ins = [{**i, "value": drawn[i["key"]]} if i["value"] is None and i["key"] in (drawn or {}) else i for i in ins]
    by, now = {i["key"]: i for i in ins}, {i["key"]: i["value"] for i in ins}
    own, typed = units if isinstance(units, U.Units) else U.Units(U.made(str((job or {}).get("text") or ""), ins), ins), {}          # a bare number is in the unit that size is shown in
    put, notes, missing, leg = {}, {}, [], False
    new = _first_load(t, job)
    if new:
        return _with_load(new, text, job, units)
    called, t = P.by_label(t, ins, own)
    for k, (v, u) in called.items():
        put[k] = int(round(v)) if by[k].get("number") or by[k]["unit"] == "" and v == round(v) else v
        typed.update({k: u} if u else {})
    blank = lambda a, b: t[:a] + " " * (b - a) + t[b:]
    t = re.sub(rf"\b({MORE}|{LESS})\s+by\s+(\d[^,;]*?)(?=\s*(?:$|[,;]|\.\s|\b(?:and|then|but)\b))", r"\2 \1", t)          # "deeper by 10 mm" is "10 mm deeper"
    if (by.get("size_y") or {}).get("label") in ("Board thickness", "Thickness") and not any("idth" in i["label"] for i in ins):          # seen from the front, a bracket sawn from a board is as wide as the board is thick
        t = re.sub(r"\bwider\b", "thicker", re.sub(r"\bnarrower\b", "thinner", t))
    for m in list(re.finditer(rf"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:%|percent)\s*({MORE}|{LESS})\b(?:\s+(load|weight|force))?|\b(double|twice|triple|halve|half)\s+(?:the\s+|as\s+|its\s+)?([a-z]+)", t)):          # "10% wider", "twice the load"
        word = m[3] or m[2] or m[5]
        lab = next((lab for rx, lab in CUE if re.fullmatch(rx, word)), None)
        hit = next((i for i in ins if lab and i["type"] == "number" and re.search(lab, i["label"]) and i["key"] not in put and isinstance(i["value"], (int, float))), None)
        if hit:
            f = {"double": 2.0, "twice": 2.0, "triple": 3.0}.get(m[4], 0.5) if m[4] else 1 + (-1 if re.fullmatch(LESS, m[2]) else 1) * float(m[1]) / 100
            put[hit["key"]] = int(round(hit["value"] * f)) if hit.get("number") else round(hit["value"] * f, 4)
            t = blank(*m.span())
    far = next((i for i in ins if i["label"].startswith("Distance from") and i["key"] not in put), None)
    if far:          # "the load 6 in out", "load at 8 inches", "the load at the end": where the load sits
        L = r"(?:\d[\d./ ]*\s*(?:mm|cm|m|in(?:ch(?:es)?)?|\"))"
        t = re.sub(rf"\b(load|weight)\b((?:\s+(?:is|sits|acts|to|goes|hangs))?)\s+(?:at\s+|to\s+)?({L})(?:\s+(?:out|away|off|along(?: the arm)?|from (?:it|there)))?(?=\s*(?:$|[,;.]|and\b))", rf"\1\2 \3 from the {far['label'].split()[-1]}", t)
        deep = next((i["value"] for i in ins if i["key"] == "size_x" and i["label"] == "Depth" and isinstance(i["value"], (int, float))), None)
        m = re.search(r"\b(?:load|weight)\b(?:\s+(?:is|sits|acts|right|out|to|hang(?:s|ing)?))*\s+(?:at|on|to|near)\s+(?:the |its )?(?:very |far |front |outer )*(?:end|tip|edge|front)(?:\s+of (?:the |its )?(?:arm|bracket|shelf))?\b", t)
        if m and deep and far["label"].endswith("wall"):
            put[far["key"]] = put.get("size_x", deep)
            t = t[:m.start()] + " " * (m.end() - m.start()) + t[m.end():]
    two, rows = re.search(r"\b(wall|mounting|shelf)\s+(?:screws?|holes?)\b|\bscrews?\s+(?:into|in|to|up into)\s+the\s+(wall|stud|shelf)\b", t), {i["label"].split(":")[0] for i in ins if re.match("(?:Wall|Shelf) screws:", i["label"])}
    if two and rows:          # which of the two rows is meant
        keep = "Shelf" if (two[1] or two[2]) == "shelf" else "Wall"
        ins = [i for i in ins if not re.match("(?:Wall|Shelf) screws:", i["label"]) or i["label"].startswith(keep)]
        by = {i["key"]: i for i in ins} | {k: v for k, v in by.items() if k in put}
        t = re.sub(r"\b(?:wall|mounting|shelf)\s+(?=screws?|holes?)|(?<=screws)\s+(?:up )?(?:into|in|to)\s+the\s+(?:wall|stud|shelf)\b", "", t)
    if re.match(r"\s*(?:another|a new|an?)\s+(?!bit|little|touch|lot)", t) and re.search(r"\b(?:bracket|plate|spacer|holder|box|flange|clamp|spring|gear|washer|hook|block|ring|vest|skirt)\b", t) and len(P._numbers(t)) > 1:
        return None
    # ---- names: a screw, a material, a process, a direction, heads
    grain, rest = timber.asked(t)
    if grain and "grain" in by:
        v = timber.way(resolve(job)["spec"], grain)
        if v in [c["value"] for c in by["grain"]["choices"]]:
            put["grain"], t = v, rest
    for m in list(re.finditer(r"(?:#\s?|\b(?:no\.?|number|gauge)\s?)(\d+)\b(?:\s+(?:gauge\s+)?(?:wood\s?)?screws?)?|\b(\d+)\s?mm\s+(?:wood\s?)?screws?\b", t)):
        ks = [k for k in by if k.endswith("_wscrew")]
        size = f"#{m[1]}" if m[1] else f"{m[2]} mm"
        if ks and size in timber.SCREWS:
            for k in ks:
                put[k] = size
            t = blank(*m.span())
    for m in list(re.finditer(r"\bm\s?(\d+(?:\.\d+)?)\b(?!\s*(?:long|away))", t)):
        ks = [k for k in by if k.endswith("_screw")]
        size = "M" + m[1]
        if ks and size in SIZES:
            for k in ks:
                put[k] = size
            t = blank(*m.span())
    for rx, key, v in ((r"countersunk|countersink|csk|flush heads?", "_head", "sunk"), (r"counterbored?", "_head", "pocket"), (r"tapped|threaded", "_hole", "tapped"), (r"clearance|pass[ -]through", "_hole", "clearance"), (r"press[ -]?fit|press", "_fit", "press"), (r"h7", "_fit", "H7"), (r"sliding(?: fit)?|loose", "_fit", "clearance"),
                       (r"laser[ -]?cut|laser", "process", "laser"), (r"3d[ -]?print(?:ed|ing)?|print(?:ed)?", "process", "fdm"), (r"machined|cnc|milled|mill it|machine it", "process", "cnc"), (rf"{FORM}?flat (?:bar|strip)s?(?:,? (?:bent|folded))?", "process", "sheet"), (rf"{FORM}(?:rolled |steel )?angle(?: iron| bar| section)?|angle iron", "process", "angle"), (rf"{FORM}(?:flat |solid )?plate", "process", "plate"), (r"(?:(?:bent|folded|made|bend it|fold it|make it|cut)\s+(?:up\s+)?(?:from|out of|in|of)\s+(?:(?:a|one|single|thin)\s+)*(?:metal\s+)?sheet(?:\s+metal)?)|(?:from|in|out of) (?:metal )?sheet(?: metal)?|bent|folded|bend it|fold it|sheet metal", "process", "sheet"),
                       (r"downwards?|straight down", "_dir", "down"), (r"upwards?|lifting", "_dir", "up"), (r"sideways", "_dir", "side"), (r"(?:pull(?:ed|ing)?|straight) out(?:wards?)?|outwards?", "_dir", "out")):
        m = re.search(rf"\b(?:{rx})\b", t)
        ks = [k for k in by if k == key or key[0] == "_" and k.endswith(key)]
        if m and v == "angle":
            v, notes["process"] = "sheet", "rolled angle isn\u2019t worked out here, so it is the same L bent from flat metal"
        elif m and v == "plate":          # an L is an outline out of a plate and drilled across; a flat part is cut from it as it is
            v = "cnc" if len({str(i.get("normal"))[-1:] for i in (job.get("spec") or {}).get("interfaces") or []}) > 1 else "laser"
        if m and ks:
            for k in ks:
                if v in [c["value"] for c in by[k]["choices"]]:
                    put[k] = v
            t = blank(*m.span())
    k, w = _material_in(t)
    if k:
        m = re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", t)
        put["material"] = k
        t = blank(*m.span()) if m else t
        if w in ("aluminium", "aluminum", "steel", "stainless", "stainless steel", "plastic", "brass", "bronze", "titanium"):
            notes["material"] = f"the commonest {w}"
    # ---- numbers
    t = re.sub(r"\b(" + "|".join(COUNT) + r")\b(?=\s+(?:\w+\s+)?(?:holes?|screws?|bolts?)\b)", lambda m: str(COUNT[m[1]]), t)
    qs, unread, said = P._numbers(t), [], t
    for a, b in zip(qs, qs[1:]):          # "holes 90 by 50 apart", "120 by 80 mm": the two sizes of one thing, the way round they are given
        if a.get("pair") == 1 and b.get("pair") == 2:
            gap = re.search(r"apart|spacing|holes?|screws?|bolts?|pattern", t[max(0, a["at"] - 20):b["end"] + 20])
            two = [i["key"] for i in ins if re.search(r"Holes apart, (along|across|side to side|up and down)" if gap else r"^(Length|Width)$", i["label"])][:2]
            if len(two) == 2 and {a["kind"], b["kind"]} <= {"length", "bare"}:
                for k, q in zip(two, (a, b)):
                    put[k], q["done"] = round(q["v"], 4), True
                t = blank(a["at"], b["end"] + len(re.match(r"\s*(?:apart)?", t[b["end"]:])[0]))
    for n, q in enumerate(qs):
        if q.get("done"):
            continue
        a = max([0] + [x["end"] for x in qs[:n]] + [m.end() for m in re.finditer(r"[,;]|\band\b|\bbut\b", t[:q["at"]])])
        b = min([len(t)] + [x["at"] for x in qs[n + 1:]] + [q["end"] + m.start() for m in re.finditer(r"[,;]|\band\b|\bbut\b", t[q["end"]:])])
        near = t[a:b]
        fits = [i for i in ins if i["type"] == "number" and (q["kind"] == "bare" or q["kind"] in P.READS.get(i["unit"], {}))] + [i for i in ins if i.get("number") and q["kind"] == "bare"]
        step = re.search(rf"\b(?:{MORE}|{LESS})\b", t[q["end"]:b]) or re.search(r"\b(?:increase|raise|extend|lengthen|widen|reduce|lower|decrease|shorten|cut)\b.*\bby\s*$", t[a:q["at"]])
        got, best = None, 0
        for rx, lab in CUE:
            m = re.search(rf"\b(?:{rx})\b", near)
            hit = m and next((i for i in fits if re.search(lab, i["label"]) and i["key"] not in put), None)
            if hit and (got is None or len(m[0]) > best):
                got, best = hit, len(m[0])
        if got and got["label"].startswith("Distance from") and got["source"] == "assumed" and not re.search(r"\bfrom\b|\bload\b|\bweight\b", near):          # nobody said where the load sits, so "reach 180 mm" is how far the bracket sticks out; the load follows it
            got = next((i for i in fits if i["label"] == "Depth" and i["key"] not in put), got)
        if got is None and q["kind"] != "bare" and re.search(r"\bholes?\s*(?:of|at|to|are|is|,|:)?\s*$", said[:q["at"]]):          # "6 holes of 11 mm"
            got = next((i for i in fits if re.search("[Hh]ole diameter", i["label"]) and i["key"] not in put), None)
        if got is None and re.search(r"\b(?:high|tall|height)\b", near) and not any(i["label"].startswith("Height") for i in ins) and sum(i["label"] in ("Length", "Width") for i in ins) == 2:          # a flat plate has no height: stood up, its shorter side is that
            got = next((i for i in fits if i["label"] == "Width" and i["key"] not in put), None)
            if got:
                notes[got["key"]] = "this part is flat and has no height, so I took it as the width"
        if got is None and q["kind"] != "bare":
            only = [i for i in fits if i["key"] not in put]
            got = only[0] if len(only) == 1 else None
        if got is None:
            unread.append(q["text"])
            continue
        v = q["v"] * (P.READS[got["unit"]][q["kind"]][0] if q["kind"] != "bare" else U.SCALE.get(got["unit"], {}).get(own.of(got["key"], got["unit"]), 1))
        u = q.get("f") and q["kind"] != "bare" and U.named(got["unit"], q["f"] * P.READS[got["unit"]][q["kind"]][0])
        if u:
            typed[got["key"]] = u
        if got["key"] == "size_z" and re.search(r"\bleg\b", near) and not step:          # the leg on the wall, and the lip that stands above it
            leg = True
        if step and not isinstance(now[got["key"]], (int, float)):          # there is nothing to count from
            missing.append({"key": got["key"], "question": f"{got['label']} was left open, so there is nothing to add to. What should it be in all?"})
            t = t[:a] + re.sub(r"[a-z0-9.\"]", " ", near) + t[b:]
            continue
        if step:
            v = (now[got["key"]] or 0) + (-1 if re.search(rf"\b(?:{LESS}|reduce|lower|decrease|shorten|cut)\b", step[0]) else 1) * v
        put[got["key"]] = int(round(v)) if got.get("number") or got["unit"] == "" and v == round(v) else round(v, 4)
        t = t[:a] + re.sub(r"[a-z0-9.\"]", " ", near) + t[b:]
    safe = next((i for i in ins if re.search("Safety margin", i["label"]) and i["type"] == "number" and isinstance(i["value"], (int, float))), None)
    if safe and not put and not unread and re.fullmatch(r"\W*(?:(?:please|make|it|this|build|a|bracket|part|the)\s+)*(?:stronger|sturdier)\W*", t):          # how much stronger is the person's to say
        return P.how_much("make", "cad", job, safe["key"], safe["value"], safe["max"])
    if not put and not unread and re.fullmatch(r"\W*(?:(?:please|make|it|this|build|a|bit|much|little|bracket|part|the|plate)\s+)*lighter\W*", t):          # there is no such dial: it is the lightest that was found, so something that was asked for has to give
        load = next((i for i in ins if re.fullmatch(r"load\d*", i["key"]) and isinstance(i["value"], (int, float))), None)
        ways = ([{"text": f"Load {words.value_of(load, U.round_to(load['value'] * 0.9, load, own.of(load['key'], load['unit']), down=True), own)}", "set": {load["key"]: U.round_to(load["value"] * 0.9, load, own.of(load["key"], load["unit"]), down=True)}}] if load else []) + \
               ([{"text": "6061-T6 aluminium", "set": {"material": "6061_T6"}}] if str(now.get("material")) in ("A36", "S235", "S355", "1018_cold_drawn", "C45") else [])
        return {"edit": True, "verb": "make", "module": "cad", "set": {}, "job": job, "changes": [], "understood": "", "assumed": [], "missing": [], "units": {}, "unread": [], "unread_say": "", "offers": ways,
                "refused": "It\u2019s the lightest that was found for its load. To go lighter, ask it to hold less, or make it smaller or from something lighter." if load else "Nothing says what it has to hold, so its sizes are the ones you gave. To go lighter, make it thinner or smaller, or from something lighter."}
    if not put and not any(re.fullmatch(r"load\d*", i["key"]) for i in ins) and re.search(r"\b(?:stronger|sturdier|loads?)\b", t):
        return {"edit": True, "verb": "make", "module": "cad", "set": {}, "job": job, "changes": [], "understood": "", "assumed": [], "missing": [], "units": {}, "unread": [], "unread_say": "", "refused": "It has no load yet, so how strong it is isn\u2019t worked out. Say what it holds, like \u201cholds 200 N\u201d."}
    # ---- a comparison without a number
    for m in list(re.finditer(rf"\b(?:(?:a )?(bit|little|much|lot)\s+)?({MORE}|{LESS})\b", t)):
        word = m[2]
        lab = next((lab for rx, lab in CUE if re.fullmatch(rx, word)), None) or next((lab for rx, lab in CUE if re.search(rf"\b(?:{rx})\b", t[m.end():m.end() + 20])), None)
        hit = next((i for i in ins if lab and i["type"] == "number" and re.search(lab, i["label"]) and i["key"] not in put and isinstance(i["value"], (int, float))), None)
        if hit:
            f = {"bit": 1.1, "little": 1.1, "much": 1.5, "lot": 1.5}.get(m[1], 1.2)
            v = hit["value"] * (1 / f if re.fullmatch(LESS, word) else f)
            put[hit["key"]] = round(round(v / hit["step"]) * hit["step"], 4)
            notes[hit["key"]] = "no number in the text, so this is a guess to start from"
            t = blank(*m.span())
    m = re.search(r"\b(?:(no|without(?: a| the)?|remove the|drop the|leave out the|take off the) )?(?:(?:a|an|the|small|front|raised|upturned) )*(?:lip|upstand)\b", t)          # "add a lip", "no lip"
    if m and "lip" in by and "lip" not in put:
        if m[1] and by["lip"].get("open", by["lip"]["default"] is None):
            put["lip"], t = None, blank(*m.span())
        elif m[1]:
            unread.append(m[0].strip())
            t = blank(*m.span())
        elif now.get("lip") is None:
            put["lip"] = float(max(10, min(20, round((put.get("size_x") or now.get("size_x") or 40.0) / 5))))
            notes["lip"] = "no height given, so it is a fifth of the depth, between 10 and 20 mm"
            t = blank(*m.span())
    up = put.get("lip", now.get("lip")) if leg and "size_z" in put else None
    if up:
        put["size_z"] += up
        notes["size_z"] = f"the leg you asked for and the {up:g} mm lip above it"
    for k in list(put):
        i, v = by[k], put[k]
        if v is None:
            continue
        if i["type"] == "number" and not i["min"] <= v <= i["max"] or i.get("number") and v not in [c["value"] for c in i["choices"]]:
            lo, hi = (i["min"], i["max"]) if i["type"] == "number" else (None, None)
            missing.append({"key": k, "question": f"{i['label']} can be {U.span(i, U.Units({**own.keys, **typed}, ins))}, and the text says {U.told(v, i['unit'], U.Units({**own.keys, **typed}, ins), k)}. What should it be?" if lo is not None else f"{i['label']} can be {words.joined([c['label'] for c in i['choices']]).replace(' and ', ' or ')} here.", **({"min": lo, "max": hi} if lo is not None else {})})
            del put[k]
    for k, v in put.items():          # "the 40 lb load" names the load it already has
        if all(isinstance(q, (int, float)) and not isinstance(q, bool) for q in (v, now[k])) and v != now[k] and abs(v - now[k]) <= 1e-4 * abs(now[k]):
            put[k] = now[k]
    left = [w for w in re.findall(r"[a-z][a-z'-]+", t) if w not in FILL and not any(re.fullmatch(rx, w) for rx, _ in CUE)]
    if left:
        unread.append(" ".join(left))
    new = {**job, **put}
    if "thick" in put or any(re.fullmatch(r"dim_\d+", k) and re.search("hickness", by[k]["label"]) for k in put):          # the thickness that was fixed on the picture gives way to the one that is said
        for k in [k for k in new if re.fullmatch(HOLD + r"t(?:_fixed|_load)?", k)]:
            new.pop(k)
    for k in put:
        if put[k] == by[k]["default"]:
            new.pop(k, None)
    said, diff = None, words.changes("make", job, new, U.Units({**own.keys, **typed}, ins))
    diff.sort(key=lambda d: d["key"] not in put)          # what was asked for first, then what moves with it
    said = (words.joined([diff[0]["text"], *(words.low(d["text"]) for d in diff[1:])]) + ".") if diff else "That is what it already is." if put else ""
    like = next((i for i in ins if i["type"] == "number" and i["unit"]), None)
    no = None if said or missing else "I don\u2019t see a change to this part in that. Name a size and its new value" + (f", like \u201c{like['label'].split(',')[0].lower()} {words.value_of(like, U.round_to(like['value'] * 1.2, like, own.of(like['key'], like['unit'])), own)}\u201d." if like else ".")
    what = next((w for w in left if re.fullmatch(WOOD, w)), None)
    if no and what:
        no = question(what, "", t)
    elif no and any("lip" in u for u in unread):
        no = "A hook keeps its lip, or what hangs on it slides off. Its height can be changed, like \u201clip 10 mm\u201d."
    return {"edit": True, "verb": "make", "module": "cad", "set": put, "job": new, "changes": diff, "understood": said, "assumed": [{"key": k, "value": put[k], "why": w} for k, w in notes.items() if k in put], "missing": missing, "units": {k: u for k, u in typed.items() if k in put}, "unread": unread, "unread_say": P._unread_say(unread), "refused": no}


def _with_load(new, text, job, units):
    """the answer to a change that gives a part its first load. The part is read again, so the answer carries the whole new `job`, and `start`, the request to start it with: the window runs it at once"""
    from . import parse as P, units as U, words
    made, ask, left, said = new
    out = {"edit": True, "verb": "make", "module": "cad", "set": {}, "job": job, "changes": [], "understood": "", "assumed": [], "missing": [], "units": {}, "unread": [], "unread_say": "", "refused": None}
    if ask:
        return {**out, "missing": [{"key": "load0", "question": ask}]}
    more = edit(left, made, units) if re.search(r"[a-z]{2,}|\d", left) else None
    if more and not more["set"] and not more["missing"]:          # nothing else was asked for, or nothing that is understood
        gone = [w for w in more["unread"] if w]
        more = {**out, "unread": gone, "unread_say": P._unread_say(gone)}
    job2 = more["job"] if more and more["set"] else made
    ins = inputs(job2)
    typed = {**U.made(str(job2.get("text") or ""), ins), **((more or {}).get("units") or {})}
    unit = U.Units(typed, ins)
    diff = words.changes("make", job, job2, unit)
    guess = {i["key"]: words.value_of(i, i["value"], unit) for i in ins if i["source"] == "assumed" and i["value"] is not None and re.fullmatch(r"load\d+_dir|i\d+_reach", i["key"])}
    at, way_ = next((v for k, v in guess.items() if k.endswith("reach")), None), next((v for k, v in guess.items() if k.endswith("dir")), None)
    flat = not at and not any(i["key"].endswith("_reach") for i in ins) and not re.search(r"middle|cent(?:er|re)|\bend|edge|corner", said)
    spot = [f"{at} out" if at else "in the middle" if flat else "", way_ or ""]
    where = f" You didn\u2019t say {'where' if spot[0] else 'which way it pushes'}, so I took it as {', '.join(x for x in spot if x)}." if any(spot) else ""
    return {**out, "job": job2, "set": {}, "changes": diff, "understood": words.joined(words.texts(diff)) + "." + where, "units": typed, "missing": (more or out)["missing"], "unread": (more or out)["unread"], "unread_say": (more or out)["unread_say"],
            "start": {"request": job2["text"], "say": f"Now it {said}.{where}"}}


def reading(r, text):
    """the request module's answer as the window takes it: the job with its spec, the live values, and what was assumed in plain words"""
    spec = r["job"].get("spec") or {}
    no = _unlike(spec, text)
    if no:
        return {"verb": None, "module": None, "title": None, "job": {}, "inputs": [], "assumed": [], "missing": [], "unread": [], "refused": no}
    job = {"text": text, "spec": spec, **({"facts": r["job"]["facts"]} if r["job"].get("facts") else {})}
    from . import units as U
    ins = inputs(job)
    typed = U.made(text, ins)
    if {U.pick(U.Units(typed, ins), "mm")} == {"in"}:
        spec["grid"] = "in"          # the sizes the search picks fall on sixteenths too, and so do the two that were assumed here
        thick = [a for a in spec.get("assumed") or [] if spec.get("grain") and a.get("key") in ("size_mm.y", "context.board")]
        if any(a["key"] == "size_mm.y" for a in thick):          # an assumed board: planed to a whole number of sixteenths
            for a in thick:
                a["value"] = spec["size_mm"]["y"]["eq"] = round(a["value"] / 1.5875) * 1.5875
        for a in spec.get("assumed") or []:
            m = re.fullmatch(r"interfaces\.(\w+)\.(dy|at)", str(a.get("key")))
            f = next((f for f in spec["interfaces"] if m and f["id"] == m[1]), None)
            if not f or not isinstance(a.get("value"), (int, float)):
                continue
            if m[2] == "dy" and f.get("dy") == a["value"]:
                f["dy"] = a["value"] = timber.spread(spec, f)[0] if f.get("wood_screw") and timber.sawn(spec) and a.get("why") in timber.WHY.values() else tape(spec, f["dy"])
            elif m[2] == "at":
                k = next((k for k, v in enumerate(f["at"]) if isinstance(v, (int, float)) and v and abs(abs(v) - a["value"]) < 1e-6), None)
                if k is not None and not (spec.get("exprs") or {}):
                    a["value"] = tape(spec, a["value"], up=True)
                    f["at"][k] = math.copysign(a["value"], f["at"][k])
        job["spec"] = spec
        ins = inputs(job)
    U.put(ins, U.of_run({"verb": "make", "request": text, "job": job, "units": typed}))
    return {"verb": "make", "module": "cad", "title": title(spec), "job": job, "inputs": ins, "units": typed, "assumed": [{"key": i["key"], "value": i["value"], "why": i["why"]} for i in ins if i["source"] == "assumed"], "missing": [], "unread": [], "refused": None}


def _unlike(spec, text):
    """a shape that was named but would not come out: said before anything is made, so that a plain block is never handed over under its name"""
    m = re.search(r"\b([TZ])[- ]?(?:shaped? |section )?(bracket|plate|profile|beam|section|bar)\b", text or "")
    if m and m[1] == "T":
        from ..request.synth import tee
        no = tee.match({**spec, "text": text}) if m[2] in ("bracket", "plate") else "only T brackets are made here"
        if no or not tee.make(spec):
            return "I can make a T bracket that screws to a wall, with its shelf between the screws. Say what it holds and how far from the wall, like \u201ca T bracket that holds 200 N at 60 mm from the wall, two M6 screws\u201d."
    elif m:
        return f"I can\u2019t make a {m[1]} {m[2]} yet. I can make an L bracket, a T bracket, a flat plate or a U channel."
    if "channel" in str(spec.get("name") or "").lower() and not spec.get("loads") and any(a not in (spec.get("size_mm") or {}) for a in "xyz"):
        return "How high and how long is the channel, and how thick are its walls? For example \u201c50 mm wide, 30 mm high, 3 mm wall, 100 mm long\u201d."
    return None


NEAR = [(r"hook|hang", ["A wall hook that holds 10 kg at 40 mm from the wall, two M5 screws", "An L bracket in 6061 that holds 100 N at 40 mm from the wall, two M5 screws"]),
        (r"\b[TZ][- ]?(?:shaped? )?(?:bracket|plate)|shel(?:f|ves)|bracket|brace|angle", ["An L bracket in 6061 that holds 200 N at 80 mm from the wall, two M6 bolts", "A steel T bracket that holds 200 N at 60 mm from the wall, two M6 screws"]),
        (r"pipe|tube|rod|rail|pole|bar\b|cable|broom", ["A wall bracket for a 25 mm pipe, two M6 screws, holds 150 N", "A PLA holder for a 32 mm tube, two M4 screws"]),
        (r"box|case|tray|enclosure|bin|planter|pot\b", ["A PLA box 100 by 60 by 40 mm with 2 mm walls"]),
        (r"plate|strip|cover|lid|panel|sign|washer|strap", ["A steel plate 200 by 60 mm, 6 mm thick, with one M8 hole at each end", "A steel plate 120 by 80 mm, 8 mm thick, with four M6 holes 100 by 60 mm apart"]),
        (r"motor|stepper|nema", ["A NEMA 17 motor mounting plate in aluminium, 5 mm thick"]), (r"spacer|standoff|bush|sleeve|ring|collar", ["An aluminium spacer 20 mm outside, 8 mm hole, 30 mm long"])]


FURNITURE = r"(?:bar |kitchen |step |milking |dining |coffee |side |bedside |foot)?(?:stools?|chairs?|tables?|desks?|bench(?:es)?|beds?|cabinets?|cupboards?|drawers?|wardrobes?|bookcases?|book ?shel(?:f|ves)|shelving|sideboards?|nightstands?|crates?|ladders?|sofas?)"
LEG = rf"(?:{FURNITURE} |furniture |tapered |turned |square |round )*legs?"


def furniture(text):
    """what to say, and what to offer, when a whole piece of furniture or a leg of one is asked for: one sentence, and single parts of the same material that are really made here; None for anything else"""
    t = " " + re.sub(r"\s+", " ", str(text or "").lower()) + " "
    head = re.split(r"\b(?:for|to|that|which|with|from|in|on|of|holding|carrying)\b|[,.;:\d]", t, maxsplit=1)[0]
    leg, whole = re.search(rf"\b({LEG})\s*$", head), re.search(rf"\b({FURNITURE})\s*$", head)
    if not leg and not whole:
        return None
    k, _ = _material_in(t)
    wood = k is None or timber.solid({"material": k}) or k == "birch_ply"
    what = {"white_oak": "oak", "red_oak": "red oak", "hard_maple": "maple", "yellow_pine": "pine", "white_pine": "pine", "birch_ply": "birch plywood"}.get(k, str(k or "oak").replace("_", " ")) if wood else "steel" if k in ("A36", "S235", "S355", "1018_cold_drawn", "A1008_CS") else "aluminium" if k == "6061_T6" else "oak"
    a, name = ("An" if what[0] in "aeiou" else "A"), (leg or whole)[1]
    say = f"I can\u2019t shape {'legs' if name.endswith('s') else 'a ' + name} yet" + (", but I can make the plate that holds one." if leg else ".") if leg else f"I can\u2019t make {'' if name.endswith('s') else 'an ' if name[0] in 'aeiou' else 'a '}{name} yet, because it is several parts joined together."
    plate = f"{a} {what} plate 120 by 120 mm, {18 if what == 'birch plywood' else 20 if wood else 5} mm thick, with four {'5 mm' if wood else 'M6'} holes 90 by 90 mm apart"
    bracket = f"{a} {what} shelf bracket, 200 mm deep, that holds 20 kg, two screws" if wood else f"{a} {what} L bracket that holds 200 N at 80 mm from the wall, two M6 bolts"
    return {"refused": say, "near": [plate, bracket] if leg else [bracket, plate]}


def near(text):
    """up to three requests that do work and are close to this one, for the window to offer as links; [] when nothing is close. Only the part itself counts, never what it is for: a hinge for a cabinet is not near a box"""
    t = str(text or "")
    head = re.split(r"\b(?:for|to|that|which|with|from|in|on|of|holding|carrying)\b|[,.;:\d]", t, maxsplit=1)[0]
    if re.fullmatch(r"(?:\s*(?:i|we|need|want|a|an|some|make|me|something|anything|thing|part|piece|metal|plastic|steel)\b)*\s*", head, re.I):          # "something for a 25 mm pipe": what it is for is all there is
        head = t
    return list(dict.fromkeys(x for pat, xs in NEAR if re.search(rf"\b(?:{pat})", head, re.I) for x in xs))[:3]


TURNED = r"(?:door |drawer |cabinet |cupboard |control |ball |pull )?(?:knobs?|handles?|finials?|pommels?|pulls?|balls?|bobbins?|spools?|cones?|feet|foot|buttons?|pulleys?)"


def turned(text, read):
    """what to say, and what to offer, when a round part with a curved outline is asked for: a spacer, or a standoff when a thread is named, of the same material and sizes. Offered only when `read` says it can be made; None for anything else"""
    t = re.sub(r"\s+", " ", str(text or "")).strip(" .")
    head = re.split(r"\b(?:for|to|that|which|with|from|in|on|of|holding)\b|[,.;:\d]", t, maxsplit=1)[0]
    m = re.search(rf"\b({TURNED})\s*$", head, re.I)
    if not m or not re.search(r"\bturned\b|\bround\b|\bdia(?:meter|\.)?\b|\bknobs?\b|\u00d8|\blathe\b", t, re.I):
        return None
    k, _ = _material_in(t.lower())
    if timber.solid({"material": k}) or re.search(r"\bwood(?:en)?\b", t, re.I):
        return None
    say = f"I can\u2019t make {'an' if m[1][0].lower() in 'aeiou' else 'a'} {m[1].lower()} yet: I don\u2019t draw curved outlines. The round parts I can make on a lathe are spacers, threaded standoffs, bushings, rings and round plates."
    new = "standoff" if re.search(r"\bM\d|\bthread|\btapped|\bUN[CF]\b|\d-\d\d\b", t) else "spacer"
    bare = re.sub(r",?\s*(?:\b(?:and|with)\s+)?(?:\ban?\s+)?\d+/\d+\s?-\s?\d+\b(?:\s+(?:UNC|UNF|threaded|tapped|threads?|holes?)\b)*", "", t[m.end(1):], flags=re.I)          # inch threads aren't made here yet
    for noun, tail, note in ((new, t[m.end(1):], ""), ("spacer", bare, ", without the thread")):
        front = re.sub(r"\bturned\s+", "", t[:m.start(1)], flags=re.I)
        front = re.sub(r"\b(an?)(?=\s+(\w))", lambda a: ("an" if a[2].lower() in "aeiou" else "a") if a[1].islower() else ("An" if a[2].lower() in "aeiou" else "A"), front, flags=re.I)
        said = front + noun + tail
        got = read(said)
        if got.get("verb") == "make" and not got.get("refused"):
            what = "".join(front.split(" ", 1)[1:]) if re.match(r"an?\s", front, re.I) else front
            what = re.sub(r"^(?:.*\b(?:an?|me|make|need|want)\s)?", "", what, flags=re.I).strip()
            full = f"{what} {noun}".strip()
            return {"say": say, "rest": {"text": said, "say": f"Make {'an' if full[0].lower() in 'aeiou' else 'a'} {full} " + ("with the same sizes" + note if re.search(r"\d", said) else "instead")}}
    return {"say": say, "rest": None}


def unread(r, text):
    """why a request can't be made as it is written: {"part": was the part itself understood, "say"}. The request module lists the words nothing took and the questions it has"""
    from .parse import _asked_for, _clean
    m = re.match(r"(?:not supported: (?P<no>.*?))?(?:(?:^|\. )needs an answer: (?P<ask>.*))?$", str(r.get("refused") or ""), re.S)
    no = [w.strip() for w in re.split(r";\s*(?![^(]*\))", (m and m["no"]) or "") if w.strip()]
    why = next((re.search(r"\((.*)\)", w)[1] for w in no if "(" in w and "no record" not in w), "")
    no = [re.sub(r"\s*\(.*", "", w) for w in no]
    part = not any(q.get("key") == "part" for q in r.get("missing") or [])
    ask = [q["question"] for q in r.get("missing") or [] if q.get("key") != "part"]
    named = _asked_for(_clean(text))
    if not part:
        if named and (no or not re.search(r"\b(?:part|thing|piece|design|object|component|model)$", named)):
            return {"part": False, "say": f"I can\u2019t make {named} yet" + (f": it is {why}." if "more than one" in why else ".")}
        return {"part": False, "say": "Name the part, its main sizes and what it has to hold."}
    say = f"I don\u2019t know what to do with {_said(no)}{': ' + plain(why) if why else ''}. Say it another way, or leave it out." if no else ""
    return {"part": True, "say": " ".join([*([say] if say else []), *ask[:2]])}


def _said(ws):
    from .words import joined
    return joined([f"\u201c{w}\u201d" for w in dict.fromkeys(ws[:4])])
