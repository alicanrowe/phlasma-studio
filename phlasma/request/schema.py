"""The request spec: defaults, validation and grounding (CONTRACT.md section 1). Pure data, no geometry.

    validate(spec) -> spec     a new dict with every default filled; BadJob with one plain sentence naming the key
    ground(spec, text) -> {"unused_numbers", "leaves", "used"}      BadJob for a number that came from nowhere; numbers of the text that no key uses are listed and the caller refuses
    refusal(spec) -> str | None     why this spec may not be built (missing, unsupported)

Additions to the contract, all optional: `derived` [{"key", "value", "expr", "why"}] (arithmetic on numbers of the text, checked here), `op` "eq"|"max"|"min" on a stated_dim (default "eq"),
`d_mm` on a cavity (a round blind pocket, w_mm and l_mm then null), and the interface kind `window`: a rectangular through opening, `w_mm` along u and `h_mm` along v."""
import ast
import copy
import math
import operator
import re

from ..core.jobs import BadJob
from .units import G0, LB, SCREWS, quantities

SCHEMA = "phlasma.request/1"
PROCESSES = ("cnc", "laser", "sheet", "fdm")
ROLES = ("fixed", "load", "mate", "free")
NORMALS = ("+x", "-x", "+y", "-y", "+z", "-z")
KINDS = {          # kind -> its extra keys with defaults
    "bolt_pattern": {"screw": None, "hole": "clearance", "d_mm": None, "count": 1, "layout": None, "dx": None, "dy": None, "bcd_mm": None, "points": None, "countersunk": False, "counterbored": False},
    "bore": {"d_mm": None, "fit": "plain", "min_length_mm": None},
    "boss": {"d_mm": None, "length_mm": None},
    "pad": {"w_mm": None, "h_mm": None, "d_mm": None},
    "slot": {"w_mm": None, "l_mm": None, "along": "u"},
    "window": {"w_mm": None, "h_mm": None},
    "cavity": {"w_mm": None, "l_mm": None, "depth_mm": None, "d_mm": None},
}
HOLES, LAYOUTS, FITS = ("clearance", "tapped", "plain"), ("single", "line", "rect", "circle", "points"), ("H7", "clearance", "press", "plain")
FEATURES = ("fillet", "chamfer", "rib", "cutout", "corner_radius")
LIMITS = ("max_deflection_mm", "min_safety_factor", "max_mass_g", "min_wall_mm")
TOP = ("schema", "name", "text", "material", "process", "interfaces", "loads", "size_mm", "features", "limits", "stated_dims", "keepouts", "assumed", "missing", "unsupported", "derived")
AXES = {"x": ("y", "z"), "y": ("x", "z"), "z": ("x", "y")}          # face axes (u, v) by normal axis


def _num(v, key, lo=None, null=False, whole=False):
    if v is None and null:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise BadJob(f"{key} must be a {'whole ' if whole else ''}number{' or null' if null else ''}, got {v!r}")
    if lo is not None and not v > lo:
        raise BadJob(f"{key} must be more than {lo:g}, got {v:g}")
    if whole and v != int(v):
        raise BadJob(f"{key} must be a whole number, got {v:g}")
    return int(v) if whole else v


def _pick(v, allowed, key, null=False):
    if not (v is None and null) and (not isinstance(v, (str, type(None))) or v not in allowed):
        raise BadJob(f"{key} must be one of {', '.join(allowed)}{' or null' if null else ''}, got {v!r}")
    return v


def _keys(d, allowed, key):
    if not isinstance(d, dict):
        raise BadJob(f"{key} must be an object, got {d!r}")
    extra = [k for k in d if k not in allowed]
    if extra:
        raise BadJob(f"{key} has an unknown key {extra[0]!r}; it takes {', '.join(allowed)}")


def _list(spec, key):
    v = spec.get(key)
    if v is None:
        return []
    if not isinstance(v, list):
        raise BadJob(f"{key} must be a list, got {v!r}")
    return v


def _vec(v, key, null=False):
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        raise BadJob(f"{key} must be three numbers, got {v!r}")
    return [_num(c, f"{key}[{i}]", null=null) for i, c in enumerate(v)]


def _interface(raw, n):
    key = f"interfaces[{n}]"
    if not isinstance(raw, dict):
        raise BadJob(f"{key} must be an object, got {raw!r}")
    kind = _pick(raw.get("kind"), tuple(KINDS), key + ".kind")
    _keys(raw, ("id", "role", "kind", "normal", "at", *KINDS[kind]), key)
    f = {"id": raw.get("id") or f"i{n}", "role": _pick(raw.get("role", "free"), ROLES, key + ".role"), "kind": kind, "normal": _pick(raw.get("normal"), NORMALS, key + ".normal"),
         "at": _vec(raw.get("at") or [None] * 3, key + ".at", null=True)}
    if not isinstance(f["id"], str):
        raise BadJob(f"{key}.id must be text, got {f['id']!r}")
    f.update({k: copy.deepcopy(raw.get(k, d)) for k, d in KINDS[kind].items()})
    for k in f:
        if k.endswith("_mm") or k in ("dx", "dy"):
            _num(f[k], f"{key}.{k}", lo=0, null=True)
    if kind == "bolt_pattern":
        _pick(f["hole"], HOLES, key + ".hole")
        f["count"] = _num(f["count"], key + ".count", lo=0, whole=True)
        n_, pts = f["count"], f["points"]
        if f["layout"] is None:
            f["layout"] = "points" if pts else "circle" if f["bcd_mm"] else "single" if n_ == 1 else "rect" if f["dx"] and f["dy"] else "line"
        _pick(f["layout"], LAYOUTS, key + ".layout")
        if f["screw"] is not None:
            m = re.fullmatch(r"M(\d+(?:\.\d+)?)", str(f["screw"]))
            if not m or float(m[1]) not in SCREWS:
                raise BadJob(f"{key}.screw must be an ISO metric size such as \"M5\", got {f['screw']!r}")
        if f["hole"] == "plain" and not f["d_mm"]:
            raise BadJob(f"{key}: a plain hole needs d_mm")
        if f["hole"] != "plain" and (f["d_mm"] or not f["screw"]):
            raise BadJob(f"{key}: a {f['hole']} hole needs a screw size and no d_mm (give d_mm only with hole \"plain\")")
        if f["layout"] == "single" and n_ != 1:
            raise BadJob(f"{key}: layout single has count 1, got {n_}")
        if f["layout"] == "line" and (n_ < 2 or bool(f["dx"]) == bool(f["dy"])):
            raise BadJob(f"{key}: a line of holes needs count 2 or more and exactly one of dx, dy (the spacing between neighbours)")
        if f["layout"] == "rect" and (not f["dx"] or not f["dy"] or n_ != 4):
            raise BadJob(f"{key}: a rectangular pattern needs dx, dy and count 4, got dx {f['dx']}, dy {f['dy']}, count {n_}")
        if f["layout"] == "circle" and (not f["bcd_mm"] or n_ < 2):
            raise BadJob(f"{key}: a bolt circle needs bcd_mm and count 2 or more")
        if f["layout"] == "points":
            if not isinstance(pts, list) or len(pts) != n_ or not all(isinstance(p, (list, tuple)) and len(p) == 2 for p in pts):
                raise BadJob(f"{key}.points must be {n_} pairs [u, v]")
            f["points"] = [[_num(c, f"{key}.points[{i}]") for c in p] for i, p in enumerate(pts)]
        if f["countersunk"] and f["counterbored"]:
            raise BadJob(f"{key} cannot be both countersunk and counterbored")
        if f["counterbored"] and not f["screw"]:
            raise BadJob(f"{key}: a counterbored hole needs a screw size")
    elif kind == "bore":
        _pick(f["fit"], FITS, key + ".fit")
    elif kind == "slot":
        _pick(f["along"], ("u", "v"), key + ".along")
    if kind in ("bore", "boss") and f["d_mm"] is None:
        raise BadJob(f"{key}.d_mm is needed for a {kind}")
    if kind == "boss" and f["length_mm"] is None:
        raise BadJob(f"{key}.length_mm is needed for a boss")
    if kind == "slot" and f["w_mm"] is None:
        raise BadJob(f"{key}.w_mm is needed for a slot")
    if kind == "slot" and f["l_mm"] is not None and f["l_mm"] < f["w_mm"]:
        raise BadJob(f"{key}: a slot {f['l_mm']:g} mm long cannot be {f['w_mm']:g} mm wide")
    if kind == "window" and not (f["w_mm"] and f["h_mm"]):
        raise BadJob(f"{key}: a window needs w_mm and h_mm")
    if kind == "cavity" and f["depth_mm"] is None:
        raise BadJob(f"{key}.depth_mm is needed for a cavity")
    if kind == "cavity" and bool(f["d_mm"]) == bool(f["w_mm"] and f["l_mm"]):
        raise BadJob(f"{key}: a cavity needs w_mm and l_mm, or d_mm when it is round")
    if kind == "pad" and f["d_mm"] and (f["w_mm"] or f["h_mm"]):
        raise BadJob(f"{key}: a pad is round (d_mm) or rectangular (w_mm, h_mm), not both")
    return f


def validate(spec):
    from ..cad.materials import MATERIALS
    _keys(spec, TOP, "spec")
    if spec.get("schema", SCHEMA) != SCHEMA:
        raise BadJob(f"schema must be {SCHEMA!r}, got {spec['schema']!r}")
    s = {"schema": SCHEMA, "name": spec.get("name") or "part", "text": spec.get("text") or ""}
    for k in ("name", "text"):
        if not isinstance(s[k], str):
            raise BadJob(f"{k} must be text, got {s[k]!r}")
    if not re.fullmatch(r"[A-Za-z0-9][\w.-]{0,79}", s["name"]):
        raise BadJob(f"name must be letters, digits, '-', '_' or '.' (it names files), got {s['name']!r}")
    s["material"] = _pick(spec.get("material"), tuple(MATERIALS), "material", null=True)
    s["process"] = _pick(spec.get("process"), PROCESSES, "process", null=True)
    s["interfaces"] = [_interface(f, i) for i, f in enumerate(_list(spec, "interfaces"))]
    ids = [f["id"] for f in s["interfaces"]]
    for i in ids:
        if ids.count(i) > 1:
            raise BadJob(f"interfaces: the id {i!r} is used twice")
    first = next((f for f in s["interfaces"] if f["role"] == "fixed"), None)
    if first and first["at"] != [0, 0, 0]:
        raise BadJob(f"interfaces: the first fixed interface ({first['id']}) must sit at [0, 0, 0], got {first['at']}")

    def known(i, key):
        if i not in ids:
            raise BadJob(f"{key} names the interface {i!r}, which is not in interfaces ({', '.join(ids) or 'none'})")
        return i
    s["loads"] = []
    for n, w in enumerate(_list(spec, "loads")):
        key = f"loads[{n}]"
        _keys(w, ("on", "force_n", "moment_nmm", "pressure_mpa", "case"), key)
        what = [k for k in ("force_n", "moment_nmm", "pressure_mpa") if w.get(k) is not None]
        if len(what) != 1:
            raise BadJob(f"{key} needs exactly one of force_n, moment_nmm, pressure_mpa")
        v = _num(w[what[0]], f"{key}.pressure_mpa") if what[0] == "pressure_mpa" else _vec(w[what[0]], f"{key}.{what[0]}")
        if v == 0 or v == [0, 0, 0]:
            raise BadJob(f"{key}.{what[0]} is zero")
        case = w.get("case", "main")
        if not isinstance(case, str) or not case:
            raise BadJob(f"{key}.case must be a name, got {case!r}")
        s["loads"].append({"on": known(w.get("on"), key + ".on"), what[0]: v, "case": case})
    if s["loads"] and not first and not spec.get("missing"):
        raise BadJob("loads are given but no interface has the role fixed, so nothing holds the part")
    size = spec.get("size_mm") or {}
    _keys(size, ("x", "y", "z"), "size_mm")
    s["size_mm"] = {}
    for a, c in size.items():
        _keys(c, ("eq", "max", "min"), f"size_mm.{a}")
        c = {k: _num(v, f"size_mm.{a}.{k}", lo=0) for k, v in c.items() if v is not None}
        if "eq" in c and len(c) > 1 and not c.get("min", 0) <= c["eq"] <= c.get("max", math.inf) or c.get("min", 0) > c.get("max", math.inf):
            raise BadJob(f"size_mm.{a} contradicts itself: {c}")
        if c:
            s["size_mm"][a] = c
    s["features"] = []
    for n, f in enumerate(_list(spec, "features")):
        _keys(f, ("kind", "value_mm", "of"), f"features[{n}]")
        s["features"].append({"kind": _pick(f.get("kind"), FEATURES, f"features[{n}].kind"), "value_mm": _num(f.get("value_mm"), f"features[{n}].value_mm", lo=0, null=True), "of": f.get("of")})
    lim = spec.get("limits") or {}
    _keys(lim, LIMITS, "limits")
    s["limits"] = {k: _num(v, f"limits.{k}", lo=0) for k, v in lim.items() if v is not None}
    s["stated_dims"] = []
    for n, d in enumerate(_list(spec, "stated_dims")):
        _keys(d, ("what", "value", "of", "op"), f"stated_dims[{n}]")
        if not isinstance(d.get("what"), str) or not d["what"]:
            raise BadJob(f"stated_dims[{n}].what must name a dimension")
        s["stated_dims"].append({"what": d["what"], "value": _num(d.get("value"), f"stated_dims[{n}].value", lo=0), "of": d.get("of"), "op": _pick(d.get("op", "eq"), ("eq", "max", "min"), f"stated_dims[{n}].op")})
    s["keepouts"] = []
    for n, k in enumerate(_list(spec, "keepouts")):
        _keys(k, ("min", "max", "why"), f"keepouts[{n}]")
        lo, hi = _vec(k.get("min"), f"keepouts[{n}].min"), _vec(k.get("max"), f"keepouts[{n}].max")
        if not all(a < b for a, b in zip(lo, hi)):
            raise BadJob(f"keepouts[{n}]: min must be below max on every axis")
        s["keepouts"].append({"min": lo, "max": hi, "why": str(k.get("why", ""))})
    for name, need, opt in (("assumed", ("key", "value", "why"), ()), ("missing", ("key", "question"), ()), ("derived", ("key", "value", "expr"), ("why",))):
        s[name] = []
        for n, d in enumerate(_list(spec, name)):
            _keys(d, need + opt, f"{name}[{n}]")
            for k in need:
                if k not in d:
                    raise BadJob(f"{name}[{n}] needs {k!r}")
            s[name].append(dict(d))
    s["unsupported"] = _list(spec, "unsupported")
    if not all(isinstance(u, str) and u for u in s["unsupported"]):
        raise BadJob("unsupported must be a list of phrases")
    if not s["interfaces"] and not s["size_mm"] and not s["missing"] and not s["unsupported"]:
        raise BadJob("the spec has no interfaces and no size, so there is nothing to build")
    return s


def refusal(spec):
    out = []
    if spec.get("unsupported"):
        out.append("not supported: " + "; ".join(spec["unsupported"]))
    if spec.get("missing"):
        out.append("needs an answer: " + " ".join(m["question"] for m in spec["missing"]))
    return ". ".join(out) or None


# ---------------------------------------------------------------- grounding
_KIND_OF = {"force_n": "FK", "moment_nmm": "T", "pressure_mpa": "P", "max_mass_g": "K", "count": "C", "min_safety_factor": "CJ"}          # key -> token kinds a value may come from; every other key is a length
_CONST = {G0, LB, 25.4, 0.5, 1.0, 2.0, 3.0, 4.0, 1000.0, -1.0}          # may appear in a derived expression without being in the text: unit factors, halves and small multiples
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def _leaves(s):
    """-> [(path, key, value)] of every number that shapes the part"""
    out = []

    def walk(v, path, key):
        if isinstance(v, bool) or v is None or isinstance(v, str):
            if key == "screw" and v:
                out.append((path, "screw", v))
        elif isinstance(v, (int, float)):
            out.append((path, key, v))
        elif isinstance(v, dict):
            for k, w in v.items():
                walk(w, f"{path}.{k}", k)
        else:
            for i, w in enumerate(v):
                walk(w, f"{path}.{i}", key)
    for f in s["interfaces"]:
        walk({k: v for k, v in f.items() if k not in ("id", "role", "kind", "normal")}, f"interfaces.{f['id']}", None)
    for part in ("loads", "size_mm", "features", "limits", "stated_dims", "keepouts"):
        walk(s[part], part, None)
    return out


def _close(a, b):
    return abs(abs(a) - abs(b)) <= 1e-3 * max(abs(a), abs(b)) + 1e-6


def _eval(expr):
    """value and the numbers of a + - * / expression"""
    nums = []

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            nums.append(float(n.value))
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        raise ValueError
    try:
        return ev(ast.parse(str(expr), mode="eval")), nums
    except (ValueError, SyntaxError, ZeroDivisionError):
        raise BadJob(f"derived: {expr!r} is not plain arithmetic on numbers") from None


def _from_text(q, kinds, v):
    """does text number q say v, for a key that takes these token kinds?"""
    if q["k"] == "K" and "F" in kinds:
        return _close(v, q["v"] / 1000 * G0)
    if "J" in kinds and q["k"] == "J":
        return _close(v, q["v"])
    return (q["k"] in kinds or q["k"] == "C") and _close(v, q["v"])


def _under(path, key):
    key = re.sub(r"\[(\d+)\]", r".\1", str(key))
    return path == key or path.startswith(key + ".")


def _holds(value, v):
    if isinstance(value, (list, tuple)):
        return any(_holds(x, v) for x in value)
    if isinstance(value, dict):
        return any(_holds(x, v) for x in value.values())
    return value == v if isinstance(v, str) or isinstance(value, (str, type(None), bool)) else _close(value, v)


def ground(spec, text=None):
    s = validate(spec)
    text = s["text"] if text is None else text
    q = quantities(text)
    hits = {i: set() for i in range(len(q))}          # text number -> places that use it
    loose = []
    for path, key, v in _leaves(s):
        top = path.split(".")[0]
        if v == 0 and (key in ("at", "force_n", "moment_nmm", "points", "min", "max") or top == "keepouts"):
            continue
        der = [d for d in s["derived"] if _under(path, d["key"]) and _holds(d["value"], v)]
        if any(_under(path, a["key"]) and _holds(a["value"], v) for a in s["assumed"]):
            continue
        found = False
        for d in der:
            val, nums = _eval(d["expr"])
            if not _holds(d["value"], val):
                raise BadJob(f"derived: {d['key']} says {d['value']}, but {d['expr']} is {val:g}")
            for n in nums:
                mine = [i for i, t in enumerate(q) if isinstance(t["v"], (int, float)) and (_close(n, t["v"]) or t["k"] == "K" and _close(n, t["v"] / 1000) or _close(n, t.get("n", t["v"])))
                        or t["k"] == "S" and _close(n, float(t["v"][1:]))]
                mine = [i for i in mine if q[i]["k"] != "K" or "force_n" in path or "mass" in path or "moment" in path]
                if not mine and not any(_close(n, c) for c in _CONST) and not any(_holds(a["value"], n) for a in s["assumed"] if not isinstance(a["value"], str)):
                    raise BadJob(f"derived: {d['key']} uses {n:g}, which is not in the request")
                for i in mine:
                    hits[i].add(path)
            found = True
        if found:
            continue
        if key == "screw":
            mine = [i for i, t in enumerate(q) if t["k"] == "S" and t["v"] == v]
        else:
            kinds = _KIND_OF.get(key, "L")
            mine = [i for i, t in enumerate(q) if isinstance(t["v"], (int, float)) and _from_text(t, kinds, v)]
            if key == "count" and v == 1 and not mine:          # "a hole"
                continue
        if not mine:
            loose.append(f"{path} = {v if isinstance(v, str) else format(v, 'g')}")
        for i in mine:
            hits[i].add(path)
    if loose:
        raise BadJob(f"not in the request and not listed in assumed or derived: {', '.join(loose)}")
    spoken = " ".join(s["unsupported"] + [m["question"] for m in s["missing"]]).lower()          # a refusal that quotes the number has not dropped it
    notes = [a for a in s["assumed"] if str(a["key"]).split(".")[0] in ("quantity", "context", "names")]
    kinds = [f["kind"] for f in s["interfaces"]]
    free = []
    for i, t in enumerate(q):
        if t["k"] == "C" and (t["v"] == 1 or any(kinds.count(k) == t["v"] for k in kinds)):          # "one hole"; "5 slots" given as five interfaces
            continue
        if hits[i] or t["raw"].lower() in spoken:
            continue
        if any(_holds(a["value"], t["v"]) or t["raw"].lower() in str(a["value"]).lower() for a in notes) or t["k"] in "NB" and any(t["raw"].lower() in str(a["why"]).lower() for a in s["assumed"]):
            continue
        free.append(i)
    # the same length written n times must be used in n places, unless one of the n is a restatement the spec lists under context
    for i, t in enumerate(q):
        if t["k"] not in "LFKTP" or i in free or not hits[i]:
            continue
        same = [j for j, o in enumerate(q) if o["k"] == t["k"] and _close(o["v"], t["v"])]
        told = sum(1 for a in notes if _holds(a["value"], t["v"]))
        if same.index(i) >= len(hits[i]) + told:
            free.append(i)
    return {"unused_numbers": [q[i]["raw"] for i in sorted(free)], "leaves": len(_leaves(s)), "used": {q[i]["raw"]: sorted(h) for i, h in hits.items() if h}}
