"""The request spec: defaults, validation and grounding (CONTRACT.md section 1). Pure data, no geometry.

    validate(spec) -> spec     a new dict with every default filled; BadJob with one plain sentence naming the key
    ground(spec, text) -> {"unused_numbers", "leaves", "used"}      BadJob for a number that came from nowhere; numbers of the text that no key uses are listed and the caller refuses
    refusal(spec) -> str | None     why this spec may not be built (missing, unsupported)

    BadSpec.problems is the list of sentences, one per problem, meant for the reader's next try; str() joins them
    nominal(spec), env(spec, pick), holes(spec), doubts(spec)     a described solid's numbers without building it

Additions to the contract, all optional: `derived` [{"key", "value", "expr", "why"}] (arithmetic on numbers of the text, checked here), `op` "eq"|"max"|"min" on a stated_dim (default "eq"),
and `d_mm` on a cavity (a round blind pocket, w_mm and l_mm then null). A rectangular opening is a cavity as deep as the plate is thick."""
import ast
import copy
import itertools
import keyword
import math
import operator
import re

from ..cad import design as D
from ..cad.threads import tap_drill
from ..core.jobs import BadJob
from .timber import HOLES as WOOD_HOLES, SCREWS as WOOD_SCREWS
from .units import G0, LB, SCREWS, quantities

SCHEMA = "phlasma.request/1"
PROCESSES = ("cnc", "laser", "sheet", "fdm")
ROLES = ("fixed", "load", "mate", "free")
NORMALS = ("+x", "-x", "+y", "-y", "+z", "-z")
KINDS = {          # kind -> its extra keys with defaults
    "bolt_pattern": {"screw": None, "hole": "clearance", "d_mm": None, "count": 1, "layout": None, "dx": None, "dy": None, "bcd_mm": None, "points": None, "countersunk": False, "counterbored": False, "backed": None, "wood_screw": None},
    "bore": {"d_mm": None, "fit": "plain", "min_length_mm": None},
    "boss": {"d_mm": None, "length_mm": None},
    "pad": {"w_mm": None, "h_mm": None, "d_mm": None, "backed": None},
    "slot": {"w_mm": None, "l_mm": None, "along": "u"},
    "cavity": {"w_mm": None, "l_mm": None, "depth_mm": None, "d_mm": None},
    "region": {"min": None, "max": None, "restraint": None},
}
RESTRAINTS = ("clamped", "supported")
HOLES, LAYOUTS, FITS = ("clearance", "tapped", "plain"), ("single", "line", "rect", "circle", "points"), ("H7", "clearance", "press", "plain")
FEATURES = ("fillet", "chamfer", "rib", "cutout", "corner_radius")
LIMITS = ("max_deflection_mm", "min_safety_factor", "max_mass_g", "min_wall_mm")
TOP = ("schema", "name", "text", "material", "process", "interfaces", "loads", "size_mm", "features", "limits", "stated_dims", "keepouts", "assumed", "missing", "unsupported", "derived",
       "dims", "solid", "notes", "material_name", "exprs", "read_by", "grid", "grain", "outside_threads")
AXES = {"x": ("y", "z"), "y": ("x", "z"), "z": ("x", "y")}          # face axes (u, v) by normal axis


NO_WHY = "the reader gave no reason"


class BadSpec(BadJob):
    def __init__(self, problems):
        self.problems = list(dict.fromkeys(problems))
        super().__init__("; ".join(self.problems))


class _Collect:
    """`with c:` keeps the sentence of a BadJob and goes on, so one reading gets all its problems at once"""

    def __init__(self):
        self.problems = []

    def __enter__(self):
        return self

    def __exit__(self, kind, e, tb):
        if kind and issubclass(kind, BadJob):
            self.problems += getattr(e, "problems", [str(e)])
            return True

    def done(self):
        if self.problems:
            raise BadSpec(self.problems)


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


# what the words say about the surface behind a held face: on posts, bolts or rails or over a gap; else a surface it lies on
STANDS = re.compile(r"\b(?:(?:sits?|sitting|stands?|standing|rests?|resting|supported|held up|raised|perched) (?:up )?(?:on|by|off|between) (?:\S+ ){0,4}?(?:bolts?|screws?|studs?|posts?|rails?|stand-?offs?|spacers?|feet|legs?|pillars?|columns?|blocks?|beams?|joists?|pins?|tubes?|pipes?)"
                    r"|stand-?offs?|spans?|spanning|bridg(?:e|es|ing)|(?:over|across) (?:a|the) (?:gap|hole|opening|pit|void)|between two|stands? (?:clear )?off|off the (?:wall|floor|bench|deck|ground))\b", re.I)
SURFACE = re.compile(r"\b(?:flat (?:on|against|to)|flush|against|walls?|floors?|bench(?:es|top)?|ceilings?|table(?:top)?|desk|worktop|counter(?:top)?|ground|concrete|masonry|brick\w*|deck|drywall|plasterboard|(?:machine|mounting|motor|gearbox|engine|cast) (?:face|bed|block|base|table)|"
                     r"surface|panel|door|cabinet|cupboard|bulkhead|fence|hull|chassis|slab)\b", re.I)


def backed(text):
    """True, False or None (the words do not say) for a face screwed down, from the words alone. Anything that hints at a gap wins: a wrong True puts ground behind a part that has none"""
    return False if STANDS.search(text) else True if re.search(r"\bflat (?:on|against|to)\b|\bflush (?:on|against|to|with)\b|\b(?:on|to|onto|into|in|against|from|under) (?:(?:a|an|the|my|our|its|solid|brick|concrete|stud|wooden|garage|workshop|shop|machine) ){1,3}(?:walls?|floors?|bench|ceilings?|"
                                                                     r"worktop|desk|table|ground|slab|machine (?:bed|face|table))\b(?! plate)|\b(?:wall|floor|ceiling|bench)[- ]mount\w*", text, re.I) else None


def _inch_hole(screw, tapped):
    """the hole of a screw named in inches: its tapping drill, or the middle of its clearance sizes; None when the name is on no table"""
    from .factcheck import Unmeasurable, screw_range          # only here: this module is pure data otherwise
    try:
        if tapped:
            return tap_drill(screw)["drill_mm"]
        m = re.match(r"\s*(#\s?\d+|\d+/\d+|1)\b", screw)
        lo, hi, _ = screw_range(m[1].replace(" ", "")) if m else (None, None, None)
        return m and round((lo + hi) / 2, 3)
    except (ValueError, Unmeasurable):
        return None


def _interface(raw, n):
    key = f"interfaces[{n}]"
    if not isinstance(raw, dict):
        raise BadJob(f"{key} must be an object, got {raw!r}")
    kind = _pick(raw.get("kind"), tuple(KINDS), key + ".kind")
    _keys(raw, ("id", "role", "kind", "normal", "at", "quote", "why", "backed", *KINDS[kind]), key)
    f = {"id": raw.get("id") or f"i{n}", "role": _pick(raw.get("role", "free"), ROLES, key + ".role"), "kind": kind, "normal": _pick(raw.get("normal"), NORMALS, key + ".normal"),
         "at": _vec(raw.get("at") or [None] * 3, key + ".at", null=True)}
    if not isinstance(f["id"], str):
        raise BadJob(f"{key}.id must be text, got {f['id']!r}")
    f.update({k: copy.deepcopy(raw.get(k, d)) for k, d in KINDS[kind].items()})
    f.update({k: _words(raw[k], f"{key}.{k}") for k in ("quote", "why") if raw.get(k)})
    if kind == "region":
        f["min"], f["max"] = _vec(f["min"], key + ".min"), _vec(f["max"], key + ".max")
        if not all(a <= b for a, b in zip(f["min"], f["max"])) or sum(a == b for a, b in zip(f["min"], f["max"])) > 1:
            raise BadJob(f"{key}: a region is a box that holds a piece of surface, so min must be below max on every axis (equal on one axis at most), got {f['min']} and {f['max']}")
        _pick(f["restraint"], RESTRAINTS, key + ".restraint", null=True)
        if f["restraint"] and f["role"] != "fixed":
            raise BadJob(f"{key}.restraint is only for an interface with role fixed")
        if f["role"] == "fixed" and not f["restraint"]:
            f["restraint"] = "clamped"
    if raw.get("backed") is not None and not isinstance(raw["backed"], bool):
        raise BadJob(f"{key}.backed must be true, false or null, got {raw['backed']!r}")
    if "backed" in f and f["role"] != "fixed":          # only what holds the part can lie behind it
        f["backed"] = None
    if kind == "bolt_pattern":          # a line along u has no spacing along v
        f.update({k: None for k in ("dx", "dy") if f[k] == 0 and not isinstance(f[k], bool)})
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
        if f["screw"] is not None and not str(f["screw"]).upper().startswith("M"):          # an inch screw: a plain hole of the size that screw has
            d = _inch_hole(str(f["screw"]), f["hole"] == "tapped")
            if d:
                f.update(screw=None, hole="plain", d_mm=f["d_mm"] or d)
        if f["screw"] is not None:
            m = re.fullmatch(r"M(\d+(?:\.\d+)?)", str(f["screw"]))
            if not m or float(m[1]) not in SCREWS:
                raise BadJob(f"{key}.screw must be an ISO metric size such as \"M5\", got {f['screw']!r}")
        if f["wood_screw"] is None:
            del f["wood_screw"]
        elif f["wood_screw"] not in WOOD_SCREWS or f["hole"] != "plain":
            raise BadJob(f"{key}.wood_screw is one of {', '.join(WOOD_SCREWS)} in a plain hole, got {f['wood_screw']!r}")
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
        if f["counterbored"] and not f["screw"] and not f.get("wood_screw"):
            raise BadJob(f"{key}: a counterbored hole needs a screw size")
    elif kind == "bore":
        _pick(f["fit"], FITS, key + ".fit")
    elif kind == "slot":
        if isinstance(f["along"], (int, float)) and not isinstance(f["along"], bool) and math.isfinite(f["along"]):          # degrees from u towards v; a square one is a word again, which every family knows
            a = round(float(f["along"]) % 180.0, 6)
            f["along"] = {0.0: "u", 90.0: "v", 180.0: "u"}.get(a, a)
        else:
            _pick(f["along"], ("u", "v"), key + ".along")
    if kind in ("bore", "boss") and f["d_mm"] is None:
        raise BadJob(f"{key}.d_mm is needed for a {kind}")
    if kind == "boss" and f["length_mm"] is None:
        raise BadJob(f"{key}.length_mm is needed for a boss")
    if kind == "slot" and f["w_mm"] is None:
        raise BadJob(f"{key}.w_mm is needed for a slot")
    if kind == "slot" and f["l_mm"] is not None and f["l_mm"] < f["w_mm"]:
        raise BadJob(f"{key}: a slot {f['l_mm']:g} mm long cannot be {f['w_mm']:g} mm wide")
    if kind == "cavity" and f["depth_mm"] is None:
        raise BadJob(f"{key}.depth_mm is needed for a cavity")
    if kind == "cavity" and bool(f["d_mm"]) == bool(f["w_mm"] and f["l_mm"]):
        raise BadJob(f"{key}: a cavity needs w_mm and l_mm, or d_mm when it is round")
    if kind == "pad" and f["d_mm"] and (f["w_mm"] or f["h_mm"]):
        raise BadJob(f"{key}: a pad is round (d_mm) or rectangular (w_mm, h_mm), not both")
    return f


def _words(v, key):
    if not isinstance(v, str) or not v.strip():
        raise BadJob(f"{key} must be words, got {v!r}")
    return v


# ---------------------------------------------------------------- dims: named numbers, and expressions of them
def _value(v, env, key):
    """a number, or an expression of the dims -> float"""
    if isinstance(v, str):
        try:
            v = D._eval(v.replace("$", "").strip(), {"pi": math.pi, **env})
        except ZeroDivisionError:
            raise BadJob(f"{key}: {v!r} divides by zero") from None
        except (D.DesignError, SyntaxError, ArithmeticError, ValueError, TypeError, RecursionError) as e:
            m = re.match(r"unknown name '(\w+)'", str(e))
            raise BadJob(f"{key}: {v!r} uses {m[1]!r}, which is not in dims" if m else f"{key}: {v!r} is not an expression of dims (+ - * / ** ( ) and {', '.join(D._FUNCS)})") from None
        if isinstance(v, complex):
            raise BadJob(f"{key} has no real value")
    return float(_num(v, key))


def _names(expr):
    try:
        return {n.id for n in ast.walk(ast.parse(str(expr).replace("$", "").strip(), mode="eval")) if isinstance(n, ast.Name)}
    except (SyntaxError, ValueError, RecursionError):
        return set()


def _dims(raw, c=None):
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise BadJob(f"dims must be an object of named numbers, got {raw!r}")
    own, c, out = c is None, c or _Collect(), {}
    for name, d in raw.items():
        key = f"dims.{name}"
        with c:
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,39}", name) or "__" in name or name in D._FUNCS or name == "pi":
                raise BadJob(f"{key}: a dim name is letters, digits and single '_', and not a function name")
            if isinstance(d, (int, float, str)) and not isinstance(d, bool):
                d = {"expr": d} if isinstance(d, str) else {"value": d}
            _keys(d, ("value", "quote", "why", "free", "int", "expr"), key)
            kind = [k for k in ("value", "free", "expr") if d.get(k) is not None]
            if len(kind) != 1:
                raise BadJob(f"{key} needs exactly one of value, free, expr")
            e = {k: _words(d[k], f"{key}.{k}") for k in ("quote", "why") if d.get(k)}
            if kind[0] == "value":
                e = {"value": _num(d["value"], key + ".value"), **e}
            elif kind[0] == "free":
                r = d["free"]
                if not isinstance(r, (list, tuple)) or len(r) != 2:
                    raise BadJob(f"{key}.free must be [lowest, highest], got {r!r}")
                lo, hi = (_num(v, key + ".free") for v in r)
                if not lo < hi:
                    raise BadJob(f"{key}.free must be [lowest, highest] with lowest below highest, got {r}")
                e = {"free": [lo, hi], **({"int": True} if d.get("int") else {}), **e}
            else:
                e = {"expr": str(d["expr"]), **e}
            if kind[0] != "expr" and "quote" not in e and "why" not in e:
                e["why"] = NO_WHY
            out[name] = e
    if own:
        c.done()
    order, left = {}, dict(out)          # a dim may use any other; the parameters of a feature tree only earlier ones
    while left:
        ready = [n for n, d in left.items() if not (_names(d.get("expr", 0)) & set(left))]
        if not ready:
            c.problems.append(f"dims: {', '.join(left)} are defined by each other")
            if own:
                c.done()
            break
        for n in ready:
            order[n] = left.pop(n)
    for n in list(order):          # one wrong expression does not hide the next
        with c:
            _env({k: v for k, v in order.items() if k == n or k in _needs(order, n)}, "mid")
            continue
        order.pop(n)
    if own:
        c.done()
    return order


def _needs(dims, n):
    """every dim that the dim n is made from"""
    out, left = set(), [n]
    while left:
        for k in _names(dims.get(left.pop(), {}).get("expr", 0)) & set(dims) - out:
            out.add(k)
            left.append(k)
    return out


def _env(dims, pick="mid", **fixed):
    """the value of every dim; a free one at the "mid", "lo" or "hi" of its range, or as given in `fixed`"""
    v = {}
    for n, d in dims.items():
        if n in fixed:
            v[n] = float(fixed[n])
        elif "value" in d:
            v[n] = float(d["value"])
        elif "free" in d:
            lo, hi = d["free"]
            v[n] = lo if pick == "lo" else hi if pick == "hi" else (lo + hi) / 2
            if d.get("int"):
                v[n] = float(round(v[n]))
        else:
            v[n] = _value(d["expr"], v, f"dims.{n}")
    return v


def env(spec, pick="mid", **fixed):
    return _env(spec.get("dims") or {}, pick, **fixed)


def _is_free(expr, dims):
    todo, seen = _names(expr), set()
    while todo:
        n = todo.pop()
        if n in seen or n not in dims:
            continue
        seen.add(n)
        if "free" in dims[n]:
            return True
        todo |= _names(dims[n].get("expr", 0))
    return False


_TEXT = {"id", "role", "kind", "normal", "screw", "hole", "layout", "fit", "along", "restraint", "quote", "why", "what", "of", "op", "on", "case", "key", "wood_screw"}


def _plug(v, path, dims, vals, got, key=None):
    """the same structure with every expression replaced by its nominal value; got[path] = (expression, depends on a free dim)"""
    if isinstance(v, str) and key not in _TEXT and dims:
        got[path] = (v, _is_free(v, dims))
        return _value(v, vals, path)
    if isinstance(v, dict):
        return {k: _plug(w, f"{path}.{k}", dims, vals, got, k) for k, w in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plug(w, f"{path}.{i}", dims, vals, got, key) for i, w in enumerate(v)]
    return v


def _unplug(v, path, got):
    """expressions that depend on a free dim go back in: only the search knows their value"""
    if path in got:
        return got[path][0]
    if isinstance(v, dict):
        return {k: _unplug(w, f"{path}.{k}", got) for k, w in v.items()}
    if isinstance(v, list):
        return [_unplug(w, f"{path}.{i}", got) for i, w in enumerate(v)]
    return v


# ---------------------------------------------------------------- solid: the feature tree of cad/features.py with expressions over dims
# field -> how it is checked: v3 three numbers, n number, p more than 0, i whole number of at least 1, uv/uvd/rw list of pairs or triples, ax signed axis, a axis, id an earlier feature, others by name
_M = {"mode": "mode", "allow_overlap": "flag"}
_AIM = {"axis": "ax", "dir": "v3"}
SOLID = {          # type -> (needed, optional)
    "box": ({"min": "v3", "size": "p3"}, _M), "cylinder": ({"base": "v3", "d": "p", "length": "p"}, {**_AIM, **_M}),
    "prism": ({"normal": "a", "points": "uv", "from": "n", "depth": "p"}, {"round": "n", **_M}), "hull_prism": ({"normal": "a", "circles": "uvd", "from": "n", "depth": "p"}, _M),
    "regular_prism": ({"n": "i", "across_flats": "p", "at": "v3", "length": "p"}, {**_AIM, "turn_deg": "n", **_M}), "revolve": ({"axis": "a", "at": "v3", "profile": "rw"}, _M),
    "gear": ({"at": "v3", "module": "p", "teeth": "i", "face": "p"}, {**_AIM, "pressure_deg": "p", **_M}),
    "hole_at": ({"at": "v3"}, {**_AIM, "d": "p", "thread": "thread", "depth": "p", "through": "flag", "cbore": "cbore", "csk": "csk"}),
    "pattern_linear": ({"of": "id", "count": "i", "step": "v3"}, {"uneven": "flag"}), "pattern_rect": ({"of": "id", "du": "v3", "dv": "v3", "nu": "i", "nv": "i"}, {"uneven": "flag"}),
    "pattern_circular": ({"of": "id", "axis": "a", "at": "v3", "count": "i"}, {"uneven": "flag"}),
    "fillet": ({"r": "n", "edges": "edges"}, {"optional": "flag"}), "chamfer": ({"r": "n", "edges": "edges"}, {"optional": "flag"}),
}
_ALSO = ("id", "type", "skip_if", "quote", "why", "note")


def _rows(v, n, key):
    if not isinstance(v, (list, tuple)) or not v or not all(isinstance(r, (list, tuple)) and len(r) == n for r in v):
        raise BadJob(f"{key} must be a list of {'pairs' if n == 2 else 'triples'}, got {v!r}")


def _feature(f, n, vals, earlier):
    """one element of `solid` checked at the given dim values -> (normalized copy, {field path: number})"""
    key = f"solid[{n}]"
    if not isinstance(f, dict):
        raise BadJob(f"{key} must be an object, got {f!r}")
    fid = f.get("id") or f"s{n}"
    if not isinstance(fid, str) or fid in earlier:
        raise BadJob(f"{key}.id must be a name used once, got {fid!r}")
    t, key = f.get("type"), f"solid.{fid}"
    if not isinstance(t, str) or t not in SOLID:
        raise BadJob(f"{key}.type must be one of {', '.join(SOLID)}, got {t!r}")
    need, opt = SOLID[t]
    _keys(f, (*_ALSO, *need, *opt), key)
    lost = [k for k in need if f.get(k) is None]
    if lost:
        raise BadJob(f"{key}: a {t} needs {', '.join(lost)}")
    num, c = {}, _Collect()

    def val(v, k, lo=None):
        x = _value(v, vals, f"{key}.{k}")
        if lo is not None and not x > lo:
            raise BadJob(f"{key}.{k} must be more than {lo:g}, but {v if isinstance(v, str) else format(v, 'g')} is {x:g}")
        num[k] = x
        return x
    for k, how in {**need, **opt}.items():
        v = f.get(k)
        if v is None:
            continue
        with c:
            if how in ("n", "p"):
                val(v, k, 0 if how == "p" else None)
            elif how == "i":
                if abs(val(v, k, 0) - round(num[k])) > 1e-6:
                    raise BadJob(f"{key}.{k} must be a whole number, got {num[k]:g}")
            elif how in ("v3", "p3"):
                if not isinstance(v, (list, tuple)) or len(v) != 3:
                    raise BadJob(f"{key}.{k} must be three numbers, got {v!r}")
                x = [val(w, f"{k}.{i}", 0 if how == "p3" else None) for i, w in enumerate(v)]
                if k == "dir" and not any(abs(a) > 1e-9 for a in x):
                    raise BadJob(f"{key}.dir has no direction")
            elif how == "uvd":
                _rows(v, 3, f"{key}.{k}")
                if min([val(w, f"{k}.{i}.{j}") for j, w in enumerate(r)][2] for i, r in enumerate(v)) < 0:
                    raise BadJob(f"{key}.{k} has a negative diameter")
            elif how in ("uv", "rw"):
                x = _outline(v, k, f"{key}.{k}", val)
                if how == "rw" and min(r for r, _ in x) < -1e-9:
                    raise BadJob(f"{key}.{k} has a negative radius (the first number of each pair is the distance from the axis)")
            elif how == "ax":
                _pick(v, ("+x", "-x", "+y", "-y", "+z", "-z"), f"{key}.{k}")
            elif how == "a":
                _pick(v, ("x", "y", "z"), f"{key}.{k}")
            elif how == "mode":
                _pick(v, ("add", "cut"), f"{key}.mode")
            elif how == "flag":
                if not isinstance(v, bool):
                    raise BadJob(f"{key}.{k} must be true or false, got {v!r}")
            elif how == "id":
                if str(v) not in earlier:
                    raise BadJob(f"{key}.of names {v!r}, which is not an earlier element of solid")
                if earlier[v] in ("fillet", "chamfer"):
                    raise BadJob(f"{key}.of names the {earlier[v]} {v!r}; only solids, holes and patterns can be repeated")
            elif how == "thread":
                try:
                    num["drill"] = tap_drill(v)["drill_mm"]
                except ValueError as e:
                    raise BadJob(f"{key}: {e}") from None
            elif how in ("cbore", "csk"):
                two = ("d", "depth") if how == "cbore" else ("d", "angle_deg")
                _keys(v, two, f"{key}.{k}")
                for q in two:
                    val(v.get(q), f"{k}.{q}", 0)
            elif how == "edges":
                _edges(v, key, earlier)
    with c:
        if "dir" in opt and (f.get("axis") is None) == (f.get("dir") is None):
            raise BadJob(f"{key}: give axis or dir, one of them")
        if t == "hole_at":
            if (f.get("d") is None) == (f.get("thread") is None):
                raise BadJob(f"{key}: give d for a plain hole or thread for a tapped one, not both")
            if bool(f.get("through")) == (f.get("depth") is not None):
                raise BadJob(f"{key}: give depth or \"through\": true, one of them")
            if f.get("cbore") and f.get("csk"):
                raise BadJob(f"{key}: give cbore or csk, not both")
            for k in ("cbore", "csk"):
                if f.get(k) and num.get(k + ".d", math.inf) <= num.get("d", 0):
                    raise BadJob(f"{key}.{k}.d must be larger than the hole d")
        if t == "regular_prism" and num.get("n", 3) < 3:
            raise BadJob(f"{key}.n must be at least 3 sides")
        if t in ("fillet", "chamfer") and num.get("r", 0) < 0:
            raise BadJob(f"{key}.r must not be negative")
        if f.get("skip_if") is not None:
            val(f["skip_if"], "skip_if")
        for k in ("quote", "why"):
            if f.get(k) is not None:
                _words(f[k], f"{key}.{k}")
    c.done()
    return {**{k: copy.deepcopy(v) for k, v in f.items() if v is not None}, "id": fid, **({} if f.get("quote") or f.get("why") else {"why": NO_WHY}),
            **({"optional": True} if t in ("fillet", "chamfer") and not f.get("quote") and f.get("optional") is None else {})}, num          # a rounding the reader added on its own may be left off where there is no edge for it; the judge sees the corner as it is


def _edges(v, key, earlier):
    if v in ("vertical", "all"):
        return
    names = []
    if isinstance(v, dict) and set(v) in ({"parallel"}, {"parallel", "of"}) and v["parallel"] in ("x", "y", "z"):
        names = [v["of"]] if "of" in v else []
    elif isinstance(v, dict) and set(v) == {"between"} and isinstance(v["between"], (list, tuple)) and len(v["between"]) == 2:
        names = v["between"]
    else:
        raise BadJob(f"{key}.edges must be \"vertical\", \"all\", {{\"parallel\": \"x\", \"of\": id}} or {{\"between\": [id, id]}}, got {v!r}")
    for i in names:
        if str(i) not in earlier:
            raise BadJob(f"{key}.edges names {i!r}, which is not an earlier element of solid")


def _outline(v, k, key, val):
    """a profile of [u, v], [u, v, corner radius] or {"via": [u, v], "to": [u, v]} (an arc) -> its corners and arc middles"""
    if not isinstance(v, (list, tuple)) or not v:
        raise BadJob(f"{key} must be a list of points, got {v!r}")
    out, arcs = [], 0
    for i, q in enumerate(v):
        rows = [(f"{k}.{i}", q)]
        if isinstance(q, dict):
            if set(q) != {"via", "to"}:
                raise BadJob(f"{key}[{i}]: an arc is {{\"via\": [u, v], \"to\": [u, v]}}, got {q!r}")
            rows, arcs = [(f"{k}.{i}.via", q["via"]), (f"{k}.{i}.to", q["to"])], arcs + 1
        for path, r in rows:
            if not isinstance(r, (list, tuple)) or len(r) not in ((2,) if isinstance(q, dict) else (2, 3)):
                raise BadJob(f"{key}[{i}] must be [u, v], [u, v, corner radius] or an arc, got {q!r}")
            x = [val(w, f"{path}.{j}") for j, w in enumerate(r)]
            if len(x) == 3 and x[2] < 0:
                raise BadJob(f"{key}[{i}] has a negative corner radius")
            out.append(x[:2])
    if len(out) < 3:
        raise BadJob(f"{key} needs at least 3 corners")
    if not arcs:          # through an arc's middle point a sound outline can seem to cross itself; the build looks at the real one
        _simple(out, key)
    return out


def _simple(pts, key):
    """a closed polygon must not cross itself and must enclose something"""
    pts = [p for i, p in enumerate(pts) if math.dist(p, pts[i - 1]) > 1e-9]
    n = len(pts)
    if n < 3 or abs(sum(pts[i - 1][0] * p[1] - p[0] * pts[i - 1][1] for i, p in enumerate(pts))) < 1e-9:
        raise BadJob(f"{key} encloses no area")
    side = lambda a, b, p: (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    for i, j in itertools.combinations(range(n), 2):
        a, b, p, q = pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n]
        if (i + 1) % n != j and (j + 1) % n != i and side(a, b, p) * side(a, b, q) < -1e-9 and side(p, q, a) * side(p, q, b) < -1e-9:
            raise BadJob(f"{key} crosses itself between corners {i + 1} and {j + 1}; list the corners in order round the outline")


def _solid(raw, vals, c=None):
    own, c, out, earlier = c is None, c or _Collect(), [], {}
    for n, f in enumerate(raw):
        with c:
            g, _ = _feature(f, n, vals, earlier)
            out.append(g)
        if isinstance(f, dict):
            earlier[str(f.get("id") or f"s{n}")] = f.get("type")          # also a wrong one, so that later elements are not blamed for it
    if own:
        c.done()
    if out and (own or out[0]["id"] == str((raw[0] if isinstance(raw[0], dict) else {}).get("id") or "s0")) and (out[0]["type"] not in SOLID or "mode" not in SOLID[out[0]["type"]][1] or out[0].get("mode", "add") != "add"):
        raise BadJob(f"solid.{out[0]['id']}: the first element must add material")
    return out


def numbers(spec, pick="mid", **fixed):
    """{element id: {field path: number}} of a validated spec's solid at one choice of the free dims"""
    vals, earlier, out = env(spec, pick, **fixed), {}, {}
    for n, f in enumerate(spec.get("solid") or []):
        out[f["id"]] = _feature(f, n, vals, earlier)[1]
        earlier[f["id"]] = f["type"]
    return out


def nominal(spec):
    return numbers(spec)


def holes(spec):
    """[{"id", "d" (of a tapped hole: its drill), "thread", "through", "count"}] of every round hole the spec names, interfaces and solid, counted through the patterns"""
    num, out, mult = numbers(spec), [], {}
    for f in spec.get("solid") or []:
        v, t = num[f["id"]], f["type"]
        if t.startswith("pattern"):
            k = round(v["nu"] * v["nv"]) if t == "pattern_rect" else round(v["count"])
            src = mult.get(f["of"])
            if src:
                src["count"] += src["each"].get(f["of"], src["count"]) * (k - 1)
                src["each"][f["id"]], mult[f["id"]] = src["each"].get(f["of"], 1) * k, src
        elif t == "hole_at" or t == "cylinder" and f.get("mode") == "cut":
            h = {"id": f["id"], "d": v.get("d", v.get("drill")), "thread": f.get("thread"), "through": bool(f.get("through")) if t == "hole_at" else None, "count": 1, "each": {f["id"]: 1}}
            out.append(h)
            mult[f["id"]] = h
    for h in out:
        del h["each"]
    vals = env(spec)
    for f in spec.get("interfaces") or []:
        if f["kind"] == "bolt_pattern":
            m = f["screw"] and float(f["screw"][1:])
            if any(h["count"] == f["count"] and ((h["thread"] or "").upper().split("X")[0] == f["screw"] if f["hole"] == "tapped" else h["d"] and (_close(h["d"], _value(f["d_mm"], vals, "d_mm")) if f["d_mm"] else m <= h["d"] <= 1.25 * m + 0.5)) for h in out):
                continue          # the interface names holes the solid already has
            out.append({"id": f["id"], "d": _value(f["d_mm"], vals, "d_mm") if f["d_mm"] else None, "thread": f["screw"] if f["hole"] == "tapped" else None, "screw": f["screw"], "through": None, "count": f["count"]})
        elif f["kind"] == "bore" and not any(h["d"] and _close(h["d"], _value(f["d_mm"], vals, "d_mm")) for h in out):
            out.append({"id": f["id"], "d": _value(f["d_mm"], vals, "d_mm"), "thread": None, "through": True, "count": 1})
    return out


def at_params(spec, params=None):
    """the spec with every expression worked out at one design's params: for a judge or a checker that needs numbers"""
    v = env(spec, **{k: x for k, x in (params or {}).items() if k in (spec.get("dims") or {}) and "free" in spec["dims"][k]})
    return {**spec, **{k: _plug(spec[k], k, spec["dims"], v, {}) for k in ("interfaces", "size_mm", "limits", "stated_dims") if k in spec and spec.get("dims")}}


def doubts(spec):
    """sentences about the ends of the free ranges: the search copes with a design that cannot be built, but it is usually a slip in the bounds"""
    out, dims = [], spec.get("dims") or {}
    for name in [n for n, d in dims.items() if "free" in d]:
        for end, v in zip(("lowest", "highest"), dims[name]["free"]):
            try:
                numbers(spec, **{name: v})
            except BadJob as e:
                out.append(f"with {name} at its {end} value {v:g}: {e}; tighten dims.{name}.free or change the expression")
    return out


def turn(along):
    """(cos, sin) of the way a slot runs on its face, from u towards v: "u", "v" or degrees"""
    a = {"u": 0.0, "v": 90.0}.get(along, along)
    return (1.0, 0.0) if a == 0 else (0.0, 1.0) if a == 90 else (math.cos(math.radians(a)), math.sin(math.radians(a)))


def _named(spec):
    """a dim under a name that no expression can use ("in", "min") gets one that it can: "in_". Only the name changes"""
    dims = spec.get("dims")
    bad = [n for n in dims if isinstance(n, str) and (keyword.iskeyword(n) or n in D._FUNCS or n == "pi")] if isinstance(dims, dict) else []
    if not bad or any(n + "_" in dims for n in bad):
        return spec
    pat = re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, bad)) + r")(?![\w(])(?!\s*\()")

    def walk(v, key=None):
        if isinstance(v, str):
            return pat.sub(r"\1_", v) if key not in _TEXT | {"type", "axis", "mode", "edges", "thread", "note", "normal", "schema", "name", "text"} else v
        if isinstance(v, dict):
            return {k: walk(x, k) for k, x in v.items()}
        return [walk(x, key) for x in v] if isinstance(v, (list, tuple)) else v
    out = {k: walk(spec[k], k) for k in ("solid", "interfaces", "size_mm", "limits", "stated_dims", "loads") if k in spec}
    return {**spec, **out, "dims": {(n + "_" if n in bad else n): walk(d, None) for n, d in dims.items()}}


def _spaced(spec):
    """screws in a line, a square or a circle whose spacing the request leaves open: six screw diameters, and three between neighbours on a circle. It is listed in `assumed`. MY CHOICE"""
    if spec.get("solid") or not isinstance(spec.get("interfaces"), list):
        return spec
    out, told = [], []
    for n, f in enumerate(spec["interfaces"]):
        m = re.fullmatch(r"M(\d+(?:\.\d+)?)", str(f.get("screw") or "")) if isinstance(f, dict) and f.get("kind") == "bolt_pattern" else None
        d = float(m[1]) if m else f.get("d_mm") if isinstance(f, dict) and f.get("kind") == "bolt_pattern" else None
        lay, k = (f.get("layout"), f.get("count")) if isinstance(f, dict) else (None, None)
        if isinstance(d, (int, float)) and d > 0 and isinstance(k, int) and k > 1 and all(f.get(x) is None for x in ("dx", "dy", "bcd_mm", "points")):
            new = {"line": {"dx": 6 * d}, "rect": {"dx": 6 * d, "dy": 6 * d} if k == 4 else {}, "circle": {"bcd_mm": max(6 * d, math.ceil(3 * d / math.sin(math.pi / k)))}}.get(lay) or {}
            f = {**f, **new}
            told += [{"key": f"interfaces.{f.get('id') or 'i%d' % n}.{x}", "value": v, "why": "the request does not say how far apart the screws are; MY CHOICE: six screw diameters"} for x, v in new.items()]
        out.append(f)
    return {**spec, "interfaces": out, "assumed": [*(spec.get("assumed") or []), *told]} if told and isinstance(spec.get("assumed") or [], list) else spec


def validate(spec, problems=None):
    from .matdb import MATERIALS
    _keys(spec, TOP, "spec")
    if spec.get("schema", SCHEMA) != SCHEMA:
        raise BadJob(f"schema must be {SCHEMA!r}, got {spec['schema']!r}")
    c = _Collect()
    spec = _spaced(_named(spec))
    s = {"schema": SCHEMA, "name": spec.get("name") or "part", "text": spec.get("text") or ""}
    with c:
        for k in ("name", "text"):
            if not isinstance(s[k], str):
                raise BadJob(f"{k} must be text, got {s[k]!r}")
        if not re.fullmatch(r"[A-Za-z0-9][\w.-]{0,79}", s["name"]):
            raise BadJob(f"name must be letters, digits, '-', '_' or '.' (it names files), got {s['name']!r}")
    with c:
        s["material"] = _pick(spec.get("material"), tuple(MATERIALS), "material", null=True)
    with c:
        s["process"] = _pick(spec.get("process"), PROCESSES, "process", null=True)
    if spec.get("grain"):          # solid wood only: the axis its grain runs along (timber.py)
        with c:
            s["grain"] = _pick(spec["grain"], ("x", "y", "z"), "grain")
    if spec.get("material_name"):
        with c:
            s["material_name"] = _words(spec["material_name"], "material_name")
    # described solid. Everything below may use expressions of dims; those that no free dim touches become numbers here and are remembered in `exprs`
    dims, vals, solid = {}, {}, []
    with c:
        dims = _dims(spec.get("dims"), c)
        vals = _env(dims)
    with c:
        solid = _solid(_list(spec, "solid"), vals, c)
    if dims or solid:
        s["dims"], s["solid"] = dims, solid
    got, lists, bad_ids = {}, {}, set()
    for part in ("interfaces", "stated_dims"):
        lists[part] = []
        for i, f in enumerate(_list(spec, part)):
            path = f"{part}.{f.get('id') or 'i%d' % i}" if part == "interfaces" and isinstance(f, dict) else f"{part}.{i}"
            try:
                lists[part].append(_plug(f, path, dims, vals, got))
            except BadJob as e:
                c.problems.append(str(e))
                bad_ids.add(str(f.get("id")) if isinstance(f, dict) else "")
    s["interfaces"] = []
    for i, f in enumerate(lists["interfaces"]):
        n = len(c.problems)
        with c:
            s["interfaces"].append(_interface(f, i))
        if len(c.problems) > n and isinstance(f, dict):
            bad_ids.add(str(f.get("id")))
    ids = [f["id"] for f in s["interfaces"]]
    for i in dict.fromkeys(i for i in ids if ids.count(i) > 1):
        c.problems.append(f"interfaces: the id {i!r} is used twice")
    first = next((f for f in s["interfaces"] if f["role"] == "fixed"), None)
    if first and not solid and not spec.get("solid") and first["at"] != [0, 0, 0]:          # a described solid has its own coordinates
        c.problems.append(f"interfaces: the first fixed interface ({first['id']}) must sit at [0, 0, 0], got {first['at']}")

    def known(i, key):
        if i not in ids and str(i) not in bad_ids:
            raise BadJob(f"{key} names the interface {i!r}, which is not in interfaces ({', '.join(ids) or 'none'})")
        return i
    s["loads"] = []
    for n, w in enumerate(_list(spec, "loads")):
        with c:
            key = f"loads[{n}]"
            _keys(w, ("on", "force_n", "moment_nmm", "pressure_mpa", "case", "quote"), key)
            what = [k for k in ("force_n", "moment_nmm", "pressure_mpa") if w.get(k) is not None]
            if len(what) != 1:
                raise BadJob(f"{key} needs exactly one of force_n, moment_nmm, pressure_mpa")
            v = _num(w[what[0]], f"{key}.pressure_mpa") if what[0] == "pressure_mpa" else _vec(w[what[0]], f"{key}.{what[0]}")
            if v == 0 or v == [0, 0, 0]:
                raise BadJob(f"{key}.{what[0]} is zero")
            case = w.get("case", "main")
            if not isinstance(case, str) or not case:
                raise BadJob(f"{key}.case must be a name, got {case!r}")
            s["loads"].append({"on": known(w.get("on"), key + ".on"), what[0]: v, "case": case, **({"quote": _words(w["quote"], key + ".quote")} if w.get("quote") else {})})
    if s["loads"] and not first and not spec.get("missing") and not bad_ids:
        c.problems.append("loads are given but no interface has the role fixed, so nothing holds the part")
    s["size_mm"] = {}
    with c:
        size = _plug(spec.get("size_mm") or {}, "size_mm", dims, vals, got)
        _keys(size, ("x", "y", "z"), "size_mm")
        for a, k in size.items():
            _keys(k, ("eq", "max", "min"), f"size_mm.{a}")
            k = {q: _num(v, f"size_mm.{a}.{q}", lo=0) for q, v in k.items() if v is not None}
            if "eq" in k and len(k) > 1 and not k.get("min", 0) <= k["eq"] <= k.get("max", math.inf) or k.get("min", 0) > k.get("max", math.inf):
                raise BadJob(f"size_mm.{a} contradicts itself: {k}")
            if k:
                s["size_mm"][a] = k
    s["features"] = []
    for n, f in enumerate(_list(spec, "features")):
        with c:
            _keys(f, ("kind", "value_mm", "of"), f"features[{n}]")
            s["features"].append({"kind": _pick(f.get("kind"), FEATURES, f"features[{n}].kind"), "value_mm": _num(f.get("value_mm"), f"features[{n}].value_mm", lo=0, null=True), "of": f.get("of")})
    s["limits"] = {}
    with c:
        lim = _plug(spec.get("limits") or {}, "limits", dims, vals, got)
        _keys(lim, LIMITS, "limits")
        s["limits"] = {k: _num(v, f"limits.{k}", lo=0) for k, v in lim.items() if v is not None}
    s["stated_dims"] = []
    for n, d in enumerate(lists["stated_dims"]):
        with c:
            _keys(d, ("what", "value", "of", "op"), f"stated_dims[{n}]")
            if not isinstance(d.get("what"), str) or not d["what"]:
                raise BadJob(f"stated_dims[{n}].what must name a dimension")
            s["stated_dims"].append({"what": d["what"], "value": _num(d.get("value"), f"stated_dims[{n}].value", lo=0), "of": d.get("of"), "op": _pick(d.get("op", "eq"), ("eq", "max", "min"), f"stated_dims[{n}].op")})
    s["keepouts"] = []
    for n, k in enumerate(_list(spec, "keepouts")):
        with c:
            _keys(k, ("min", "max", "why"), f"keepouts[{n}]")
            lo, hi = _vec(k.get("min"), f"keepouts[{n}].min"), _vec(k.get("max"), f"keepouts[{n}].max")
            if not all(a < b for a, b in zip(lo, hi)):
                raise BadJob(f"keepouts[{n}]: min must be below max on every axis")
            s["keepouts"].append({"min": lo, "max": hi, "why": str(k.get("why", ""))})
    for name, need, opt in (("assumed", ("key", "value", "why"), ()), ("missing", ("key", "question"), ()), ("derived", ("key", "value", "expr"), ("why",)), ("notes", ("quote", "why"), ())):
        rows = []
        for n, d in enumerate(_list(spec, name)):
            with c:
                _keys(d, need + opt, f"{name}[{n}]")
                for k in need:
                    if k not in d:
                        raise BadJob(f"{name}[{n}] needs {k!r}")
                for k in ("quote", "why", "question", "key"):
                    if k in need:
                        _words(d[k], f"{name}[{n}].{k}")
                rows.append(dict(d))
        if rows or name != "notes":
            s[name] = rows
    for n, d in enumerate(_list(spec, "outside_threads")):
        with c:
            _keys(d, ("on", "thread", "quote", "major_mm"), f"outside_threads[{n}]")
            f = next((f for f in solid if f["id"] == d.get("on")), None)
            if f is None or f["type"] != "cylinder" or f.get("mode", "add") != "add":
                raise BadJob(f"outside_threads[{n}].on must be the id of a cylinder of the solid that adds material, got {d.get('on')!r}")
            try:
                t = tap_drill(d.get("thread"))
            except ValueError as e:
                raise BadJob(f"outside_threads[{n}]: {e}") from None
            have = _value(f["d"], vals, f"solid.{f['id']}.d") if f.get("d") is not None else None
            if not isinstance(have, (int, float)) or abs(have - t["major_mm"]) > 0.02:
                raise BadJob(f"outside_threads[{n}]: {f['id']} has to be as thick as the {t['callout']} thread on it, {t['major_mm']:g} mm, not {have}")
            s.setdefault("outside_threads", []).append({"on": f["id"], "thread": t["callout"], "major_mm": t["major_mm"], "quote": _words(d.get("quote") or "", f"outside_threads[{n}].quote")})
    with c:
        s["unsupported"] = _list(spec, "unsupported")
        if not all(isinstance(u, str) and u for u in s["unsupported"]):
            raise BadJob("unsupported must be a list of phrases")
    if c.problems:
        lost = {str(n) for n in (spec["dims"] if isinstance(spec.get("dims"), dict) else ()) if n not in dims}          # what is wrong with a dim is said once, not again by everything that uses it
        c.problems = [x for x in c.problems if not any(f"{n!r}, which is not in dims" in x for n in lost)] or c.problems
    if problems is None:
        c.done()
    elif c.problems:
        problems += dict.fromkeys(c.problems)
        kept, types = [], {}
        for n, f in enumerate(solid):          # only what stands without the broken elements
            try:
                _feature(f, n, vals, types)
            except BadJob:
                continue
            kept.append(f)
            types[f["id"]] = f["type"]
        solid = s["solid"] = kept
        for k, v in (("material", None), ("process", None), ("unsupported", [])):
            s.setdefault(k, v)
    if not problems and not s["interfaces"] and not s["size_mm"] and not solid and not s["missing"] and not s["unsupported"]:
        raise BadJob("the spec has no interfaces, no solid and no size, so there is nothing to build")
    if not problems and dims and not solid and not s["interfaces"] and not s["missing"] and not s["unsupported"]:
        raise BadJob("the spec has dims but no solid and no interfaces that use them")
    # every choice the reader made is listed
    have = {a["key"] for a in s["assumed"]}
    for key, value, why in [(f"dims.{n}", d["value"], d["why"]) for n, d in dims.items() if "value" in d and "why" in d] + [(f"solid.{f['id']}", f["type"], f["why"]) for f in solid if f.get("why")] \
            + [(f"context.note{i}", n["quote"], n["why"]) for i, n in enumerate(s.get("notes", []))]:
        if key not in have:
            s["assumed"].append({"key": key, "value": value, "why": why})
    free = {p: e for p, e in got.items() if e[1]}
    for part in ("size_mm", "limits", "stated_dims"):
        s[part] = _unplug(s[part], part, free)
    s["interfaces"] = [_unplug(f, f"interfaces.{f['id']}", free) for f in s["interfaces"]]
    for f in s["interfaces"]:
        if f["kind"] == "region" and f["at"] == [None] * 3:          # its centre
            f["at"] = [(a + b) / 2 if not isinstance(a, str) and not isinstance(b, str) else f"(({a}) + ({b})) / 2" for a, b in zip(f["min"], f["max"])]
    ex = {p: e for p, (e, fr) in got.items() if not fr}
    for p, e in (spec.get("exprs") or {}).items():          # a spec that was validated before
        v = s
        for k in str(p).split("."):
            v = v.get(k) if isinstance(v, dict) else next((w for i, w in enumerate(v) if isinstance(w, dict) and w.get("id") == k or str(i) == k), None) if isinstance(v, list) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and _close(v, _value(e, vals, p)):
            ex[p] = e
    if ex:
        s["exprs"] = ex
    if spec.get("grid") is not None:          # the tape the searched sizes are read on: "in" for sixteenths of an inch, else whole millimetres (run.variables)
        if spec["grid"] != "in":
            raise BadJob('grid is "in" or left out')
        s["grid"] = "in"
    if spec.get("read_by"):
        s["read_by"] = str(spec["read_by"])
    return s


def refusal(spec):
    out = []
    if spec.get("unsupported"):
        out.append("not supported: " + "; ".join(spec["unsupported"]))
    if spec.get("missing"):
        out.append("needs an answer: " + " ".join(m["question"] for m in spec["missing"]))
    if spec.get("material_name") and not spec.get("material"):
        out.append(f"no material record for {spec['material_name']!r}, so nothing about it can be checked")
    return ". ".join(out) or None


# ---------------------------------------------------------------- grounding
_KIND_OF = {"force_n": "FK", "moment_nmm": "T", "pressure_mpa": "P", "max_mass_g": "K", "count": "C", "min_safety_factor": "CJ"}          # key -> token kinds a value may come from; every other key is a length
_CONST = (G0, LB, LB * G0, 25.4, 304.8, 0.0254, 0.3048, LB * G0 / 25.4 ** 2, LB * 1000, LB * 1000 / 16, math.pi, 60.0, 90.0, 180.0, 360.0, *(float(10 ** k) for k in range(1, 7)), *(float(k) for k in range(13)), 0.5, 0.25, 0.75, 1.5, 0.1, 0.01, 0.001)
# may appear in a derived expression without being in the text: unit factors (kgf, lb, lbf, inch, foot, psi, lb and oz in g), halves and small whole numbers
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
        walk({k: v for k, v in f.items() if k not in ("id", "role", "kind", "normal") and not (f["kind"] == "region" and k in ("at", "min", "max"))}, f"interfaces.{f['id']}", None)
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
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in D._FUNCS and not n.keywords:          # the parts of a slanted load: 500*cosd(30)
            return float(D._FUNCS[n.func.id](*[ev(a) for a in n.args]))
        raise ValueError
    try:
        return ev(ast.parse(str(expr), mode="eval")), nums
    except (ValueError, TypeError, SyntaxError, ArithmeticError):
        raise BadJob(f"derived: {expr!r} is not plain arithmetic on numbers (+ - * / ( ) and {', '.join(D._FUNCS)}, angles in degrees)") from None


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


# ---------------------------------------------------------------- where the words are
_SAME = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "″": '"', "–": "-", "—": "-", "−": "-", "×": "x", "\u00a0": " ", "Ø": "ø", "⌀": "ø"})


def _plain(t):
    t = t.translate(_SAME)
    return "".join(ch.lower() if len(ch.lower()) == 1 else ch for ch in t)


def spans(quote, text):
    """[(start, end)] of every place `quote` stands in `text`, whatever the case and the spaces; "..." in a quote skips words. [] when it is not there"""
    t, word = _plain(text), r"\d+(?:\.\d+)?|[^\W\d_]+|\S"
    parts = [[w for w in re.findall(word, p) if w.isalnum() or "." in w and len(w) > 1 or w in '#"/%°ø'] for p in re.split(r"\.\.\.|…", _plain(quote).strip(" .,;:'\""))]
    parts = [p for p in parts if p]
    if not parts:
        return []

    def pat(ws):          # punctuation and spaces between the words do not matter, but a number is matched whole
        a, b = (r"(?<![\d.])(?<!\d/)" if ws[0][0].isdigit() else r"(?<![^\W\d_])" if ws[0].isalpha() else ""), (r"(?!\d|\.\d|/\d)" if ws[-1][-1].isdigit() else r"(?![^\W\d_])" if ws[-1].isalpha() else "")
        return a + r"[^\w/#\"%°]*".join(re.escape(w) for w in ws) + b
    got = []
    for m in re.finditer(pat(parts[0]), t):
        run, at = [(m.start(), m.end())], m.end()
        for ws in parts[1:]:
            n = re.compile(pat(ws)).search(t, at)
            if not n:
                break
            run.append((n.start(), n.end()))
            at = n.end()
        else:
            got += run
    words = [w for p in parts for w in p]
    if not got and len(words) > 2 and len(parts) == 1:          # words left out without the dots: all of them, in order, not too far apart
        for m in re.finditer(pat(words[:1]), t):
            run = [(m.start(), m.end())]
            for w in words[1:]:
                n = re.compile(pat([w])).search(t, run[-1][1])
                if not n or n.start() - run[-1][1] > 40:
                    break
                run.append((n.start(), n.end()))
            else:
                return run
    return got


_COUNT = {1: r"\b(?:a|an|one|single|once|1)\b", 2: r"\b(?:two|pair|both|double|twin|twice|each (?:end|side)|either (?:end|side))\b", 3: r"\b(?:three|triple|triangle|triangular)\b", 4: r"\b(?:four|quad|each corner|(?:the |all )?corners)\b"}
_LENGTHS = (25.4, 10.0, 1000.0, 304.8)
_METRIC = ("mm", "cm", "m", "millimeter", "millimetre", "millimeters", "millimetres", "centimeter", "centimetre", "centimeters", "centimetres", "meter", "metre", "meters", "metres")
_POUNDS = ("lb", "lbs", "pound", "pounds", "lbf", "psi", "oz", "ounce", "ounces", "ft-lb", "in-lb", "ft-lbs", "in-lbs")
_NOUN = r"(?:\W+[\w./-]+){0,3}?\W+(?:hole|bolt|screw|slot|pin|rib|leg|port|magnet|tooth|teeth|spoke|arm|notch|finger|prong|hook|stud|groove|fin|lug|boss|peg|pocket|compartment|foot|feet)"


def readings(text):
    """the numbers of a text with what an outside reader may fairly make of each: {"k", "raw", "a", "b", "vals": {...}, "code": part of a name such as C45, "soft": a number word that need not be a count}"""
    out = quantities(text)
    units = {u for u in _LENGTHS if any(t["k"] == "L" and t.get("n") and _close(t["v"], t["n"] * u) for t in out)}
    if not any(t["k"] == "L" and t["u"] in _METRIC or t["k"] == "S" for t in out) and any(t["k"] == "U" or t["k"] == "C" and "/" in t["raw"] or t["u"] in _POUNDS or t["k"] == "L" and t["u"] in ("foot", "feet", "ft") for t in out) or any(
            t["k"] == "C" and re.match(r"\s+in\b", text[t["b"]:]) for t in out):          # "1/4 plate 3 wide 7 long": nobody writes a fraction of a millimetre. "6 in between centers": the unit, or the word
        units.add(25.4)
    for t in out:
        a, b = t["a"], max(t["b"], t["a"] + 1)
        m = re.match(r"[A-Za-z]+|\d+(?:\.\d+)?(?:[- ]\d+)?(?:/\d+)?", text[a:])
        t["raw"] = text[a:b] if t["b"] > a else m[0] if m else t["raw"]
        v, n = t["v"], t.get("n", t["v"])
        t["vals"] = {v} if isinstance(v, (int, float)) else set()
        frac = "/" in t["raw"]
        if t["k"] == "C":
            t["vals"] = {v * u for u in units} | ({v} if not frac or 25.4 not in units else set())
            if frac:
                t["vals"].add(v * 25.4)
        elif t["k"] == "L" and t["u"] in ("foot", "feet", "in") and isinstance(n, (int, float)):          # "a 40 x 40 foot": the noun, not the unit
            t["vals"] |= {n} if t["u"] != "in" or re.match(r"\s+(?:from|between|towards?|depth|width|height|length|diameter|total|all|each|every|line)\b", text[b:]) and any(x["k"] == "L" and x["u"] == "mm" for x in out) else set()          # "13 in from the tip" in a request in mm
        elif t["k"] == "J":
            t["vals"] |= {float(x) for x in re.findall(r"\d+(?:\.\d+)?", t["raw"])}
        elif t["k"] == "E":
            t["vals"] |= {v / 100}
        elif t["k"] in "SU":
            t["vals"] = {float(t["v"][1:])} if t["k"] == "S" else set()
            if t.get("len"):
                t["vals"].add(float(t["len"]))
        m = re.match(r"(?:\s*(?:x|by|×|\*)\s*\d+(?:\.\d+)?)*?\s*(?:x|by|×|\*)\s*\d+(?:\.\d+)?\s*(mm|cm|m)\b", text[b:], re.I) if t["k"] == "L" and isinstance(n, (int, float)) and re.fullmatch(r"[\d.]+", t["raw"]) else None
        if m:          # "40 x 30 mm x 1/8 inch": the nearest unit, not the last one
            t["vals"].add(n * {"mm": 1.0, "cm": 10.0, "m": 1000.0}[m[1].lower()])
        m = re.match(r"(?:'|\s?f(?:oo|ee)?t)[\s-]*(\d+(?:\.\d+)?)\s*(?:\"|in)", text[b:]) if t["k"] in "CL" and isinstance(n, (int, float)) else None
        if m:          # 5'6"
            t["vals"] |= {304.8 * n, 304.8 * n + 25.4 * float(m[1])}
        if t["k"] == "C" and re.match(r"(?:[- ]?(?:2?rs|zz|2z))?\s+(?:ball\s+|thin\s+|deep\s+groove\s+)*bearings?\b", text[b:], re.I) and re.fullmatch(r"[1-7]\d{2,4}", t["raw"]):
            t["k"], t["vals"] = "B", set()          # a bearing number the table does not hold
        left, right = text[max(0, a - 2):a], text[b:b + 2]
        t["code"] = t["raw"][:1].isdigit() and (t["k"] == "O" and left[-1:].isalpha() or t["k"] == "C" and (
            re.search(r"[A-Za-z]-?$", left) is not None and not re.search(r"(?:^|[\d\s])[xX]$", left) or right[:1].isalpha() and not re.match(r"[xX](?:\W|\d|$)", right)))
        t["soft"] = t["k"] == "C" and t["raw"].isalpha() and not re.match(_NOUN, text[a + len(t["raw"]):], re.I)
    return out


_BAND = re.compile(r"(?:give or take|plus or minus|plus/minus|\+\s?/?\s?-|\u00b1|within)\s*(\d+(?:\.\d+)?)\s*(%|percent|per cent|kg|g\b|grams?|lbs?\b|pounds?|oz\b)?|(\d+(?:\.\d+)?)\s*(%|percent|per cent)\s+(?:either way|up or down|more or less)", re.I)
_SPELT = {"half a": "0.5", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "ten": "10"}


def mass_band(text):
    """(least, most) grams when the request wants a part to weigh so much with a play either way ("weigh 150 g, give or take 5", "1 kg (3 percent either way is fine)"), or None"""
    for t in quantities(text):
        if t["k"] == "K" and isinstance(t["v"], (int, float)) and (re.search(r"\bweigh(?:s|ing|t)?\b|\bmass\b", near := _BAND.sub(" ", text[max(0, t["a"] - 60):t["a"] + 60]), re.I)
                                                                       or not re.search(r"\b(?:loads?|hold|holds|holding|carr(?:y|ies)|supports?|hang\w*|lift\w*|push\w*|pull\w*|force|bears?|rated|tak(?:e|es)|on (?:it|top))\b", near, re.I)):
            m = _BAND.search(re.sub(r"\b(half a|one|two|three|four|five|ten)(?= (?:percent|per cent))", lambda w: _SPELT[w[0].lower()], text[t["b"]:t["b"] + 45], flags=re.I))          # "one percent either way"
            if m:
                n, u = float(m[1] or m[3]), (m[2] or m[4] or "").lower()
                per = {"%": None, "percent": None, "per cent": None, "kg": 1000.0, "lb": 453.59237, "lbs": 453.59237, "pound": 453.59237, "pounds": 453.59237, "oz": 28.349523125, "": t["v"] / t["n"] if t.get("n") else 1.0}.get(u, 1.0)
                d = t["v"] * n / 100 if per is None else n * per
                if 0 < d < 0.5 * t["v"]:
                    return t["v"] - d, t["v"] + d
    return None


def _say(t):
    return f"{t['raw']!r}" + (f" ({t['v']:g} mm)" if t["k"] == "L" and t["u"] not in ("mm", None) else "")


def _literals(f):
    """bare numbers and the numbers inside expressions of one solid element -> [(path, value, inside an expression)]"""
    out = []

    def walk(v, path):
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            out.append((path, float(v), False))
        elif isinstance(v, str):
            if path.split(".")[0] not in ("id", "type", "axis", "normal", "mode", "of", "edges", "thread", "quote", "why", "note"):
                try:
                    tree = ast.parse(v.replace("$", "").strip(), mode="eval")
                    share = {id(n.right) for n in ast.walk(tree) if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div) and isinstance(n.right, ast.Constant) and isinstance(n.right.value, int) and n.right.value <= 24}
                    out.extend((path, float(n.value), True) for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and id(n) not in share)          # hold/6 shares a length out: no length
                except SyntaxError:
                    pass
        elif isinstance(v, dict):
            for k, w in v.items():
                walk(w, f"{path}.{k}" if path else k)
        else:
            for i, w in enumerate(v):
                walk(w, f"{path}.{i}")
    walk(f, "")
    return out


# numbers an expression may contain without a source: halves, small multiples, clearances of a cut, whole angles. MY CHOICE
_FREE_IN_EXPR = {0.0, 0.01, 0.1, 0.2, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 8.0, 10.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0, 270.0, 360.0}
_FREE_ALONE = {0.0, 1.0, 2.0}


def _raw(v, q):
    """v is a length of the text with its unit forgotten ("2 inch" given as 2)"""
    return any(t["k"] == "L" and t["u"] not in ("mm", None) and isinstance(t.get("n"), (int, float)) and not _close(t["n"], t["v"]) and _close(v, t["n"]) and not any(_close(v, x) for x in t["vals"]) for t in q) and not any(_close(v, x) for t in q for x in t["vals"])


def fair(v, quote, at, q):
    """what a number given with a quote is worth: (None | "doubt" | "error", the words for it)"""
    mine, low = [t for t in q if _in(t, at)], _plain(quote)
    says = ", ".join(_say(t) for t in mine if t["vals"]) or "no number"
    near = [x for t in mine if t["k"] not in "FKTP" for x in t["vals"]]
    if any(_close(v, x) for t in mine for x in t["vals"]) or any(_close(v, k) and re.search(p, low) for k, p in _COUNT.items()):
        return None, says
    if _close(v, 90) and re.search(r"\bright[- ]angles?\b|\bperpendicular\b|\bsquare to\b|\bsquarely\b|\bquarter[- ]turn\b", low):
        return None, says
    if _raw(v, mine or q):
        return "error", says
    if any(_close(v, x) for t in q for x in t["vals"]):
        return "doubt", says + ", though the request has the number elsewhere"
    if re.search(r"\b(?:at least|min(?:imum)?|or more|more than|over|above|no less)\b", low) and any(x <= v <= 2 * x for x in near) or re.search(r"\b(?:at most|max(?:imum)?|or less|less than|under|below|no more|up to|within)\b", low) and any(x / 2 <= v <= x for x in near):
        return "doubt", says + ", a limit that it keeps"
    if re.search(r"\b(?:bolts?|screws?|studs?)\b", low) and any(x < v <= x + 1 for x in near) or re.search(r"\b(?:nuts?|pins?|rods?|poles?|pipes?|tubes?|shafts?|dowels?|axles?|rope|cable|magnets?|bearings?|coins?|clearance|fits?|slip|sliding)\b", low) and any(x < v <= x + 0.3 + 0.02 * x for x in near):          # MY CHOICE: the play round a thing of that size; ISO 273 medium for bolts is up to 1 mm
        return "doubt", says + ", so this is that size with some play"
    if any(t["k"] == "L" and 0 < abs(v - x) <= 0.12 * x for t in mine for x in t["vals"]):          # a length of the quote, not quite: a slip, whatever standard the quote names as well. MY CHOICE
        return "error", says
    if any(t["k"] in "UNB" or t["k"] == "S" and 0.7 * float(t["v"][1:]) <= v <= 2.5 * float(t["v"][1:]) for t in mine):          # from a tapping drill to a head or washer. MY CHOICE
        return "doubt", f"{', '.join(t['raw'] for t in mine if t['k'] in 'SUNB')}: taken as what that standard size means"
    if re.search(r"#\s?\d|\b(?:ga|gauge|no\.?|number|schedule|dn|nps|iso|din|ansi|type|size|lumber|timber|extrusion|profile)\b", low) or any(t.get("code") for t in mine):
        return "doubt", says + ", a name whose size a standard gives"
    few = [x for t in mine if t["k"] in "LC" for x in t["vals"]][:8]
    if any(_close(v, y) for x in few for y in (x / 2, 2 * x)) or any(_close(v, y) for a, b in itertools.permutations(few, 2) for y in (a + b, a - b, a * b, a / b if b else 0) if y > 0):
        return "doubt", says + ", from which it follows by arithmetic"
    return "error", says


def _items(s, text, q):
    """everything in the spec that quotes the request -> ([item], [errors], [doubts], [numbers chosen without a reason]); an item covers a number of the text when its quote does"""
    items, bad, odd, chosen = [], [], [], []
    vals, num = env(s), numbers(s)
    full = max(60, 0.6 * len(text))          # a quote of nearly the whole request points at nothing. MY CHOICE

    def add(key, quote, values, why=False, **k):
        at = spans(quote, text)
        if not at:
            odd.append(f"{key}: the quote {quote!r} is not in the request")
        items.append({"key": key, "at": at, "vals": values, "why": why, "short": len(quote) <= full, **k})
        return at
    for n, d in s.get("dims", {}).items():
        key, v = f"dims.{n}", d.get("value")
        if not d.get("quote"):
            if v is not None and d.get("why") == NO_WHY and _raw(v, q):
                bad.append(f"{key} is {v:g}, a number of the request without its unit; convert it to mm")
            continue
        at = add(key, d["quote"], [vals[n]], bool(d.get("why")), range=d.get("free"))
        if v is not None and not d.get("why"):
            how, says = fair(v, d["quote"], at, q)
            if how == "error":
                bad.append(f"{key} is {v:g}, but its quote {d['quote']!r} {'says ' + says if at else 'is not in the request and neither is the number'}; give the number as stated (in mm), use expr for arithmetic, or add a why")
            elif how:
                odd.append(f"{key} is {v:g} and its quote {d['quote']!r} says {says}")
        elif at and d.get("free") and not d.get("why"):
            lo, hi = d["free"]
            ls = [(t, x) for t in q if _in(t, at) and t["k"] in "LCA" for x in t["vals"]]
            if ls and not any(lo - 1e-6 <= x <= hi + 1e-6 for _, x in ls):
                (bad if _raw(lo, [t for t, _ in ls]) or _raw(hi, [t for t, _ in ls]) else odd).append(f"{key}.free is {lo:g} to {hi:g}, but its quote {d['quote']!r} says {', '.join(dict.fromkeys(_say(t) for t, _ in ls))}")
    each = {}
    for f in s.get("solid", []):
        key, v = f"solid.{f['id']}", list(num[f["id"]].values())
        if not f["type"].startswith("pattern"):
            each.setdefault(_plain(f.get("quote", "")), []).append(f["id"])
        if f["type"] == "pattern_rect":
            v.append(num[f["id"]]["nu"] * num[f["id"]]["nv"])
        v += [abs(x) for x in v] + [2 * abs(x) for k, x in num[f["id"]].items() if k.startswith(("r", "profile"))]
        v += [vals[k] for k in set().union(*(_names(e) for e in _strings(f))) if k in vals]
        for path, x, in_expr in _literals(f):
            if any(_close(x, y) for t in q for y in t["vals"]) or abs(x) in (_FREE_IN_EXPR if in_expr or "deg" in path else _FREE_ALONE) or path in ("csk.angle_deg", "n"):
                continue
            if _raw(x, q):
                bad.append(f"{key}.{path} uses {x:g}, a number of the request without its unit; convert it to mm")
            elif f.get("why") in (None, NO_WHY):
                chosen.append({"key": f"{key}.{path}", "value": x, "why": "not in the request; the reader gave no reason"})
        if f.get("quote"):
            add(key, f["quote"], v, bool(f.get("why")), text=str(f.get("thread", "")), shared=_plain(f["quote"]))
    for it in items:
        if "shared" in it:          # "four holes" given as four elements with one quote
            it["vals"] = [*it["vals"], len(each.get(it["shared"], []))]
    for f in s["interfaces"]:
        if f.get("quote"):
            add(f"interfaces.{f['id']}", f["quote"], [x for _, _, x in _leaves({**s, "interfaces": [f], "loads": [], "size_mm": {}, "features": [], "limits": {}, "stated_dims": [], "keepouts": []}) if isinstance(x, (int, float))], bool(f.get("why")))
    for i, w in enumerate(s["loads"]):
        if w.get("quote"):
            add(f"loads.{i}", w["quote"], [])
            if not items[-1]["at"]:
                bad.append(f"loads[{i}]: the quote {w['quote']!r} is not in the request; copy the words exactly")
                odd.pop()
    for i, n in enumerate(s.get("notes", [])):
        add(f"notes.{i}", n["quote"], [], all=True)
    return items, bad, odd, chosen


def _strings(f):
    out = []

    def walk(v, k):
        if isinstance(v, str) and k not in ("id", "type", "axis", "normal", "mode", "of", "edges", "thread", "quote", "why", "note"):
            out.append(v)
        elif isinstance(v, dict) and k != "edges":
            for a, b in v.items():
                walk(b, a)
        elif isinstance(v, (list, tuple)):
            for b in v:
                walk(b, k)
    walk(f, None)
    return out


def _component(s, path, q):
    """is this number of a load one component of a slanted load whose whole size is in the request? Then its sine or cosine needs no source of its own"""
    m = re.match(r"loads\.(\d+)\.(force_n|moment_nmm)\b", path)
    if not m:
        return False
    v = s["loads"][int(m[1])].get(m[2])
    return bool(v) and sum(x != 0 for x in v) > 1 and any(isinstance(t["v"], (int, float)) and _from_text(t, _KIND_OF.get(m[2], "L"), math.hypot(*v)) for t in q)


def _in(t, at):
    return any(max(t["a"], a) < min(max(t["b"], t["a"] + 1), b) for a, b in at)


def _covers(it, t):
    """"yes", "quoted" (the words are quoted, the number is not among the values) or None"""
    if not _in(t, it["at"]):
        return None
    if it.get("all") or t["k"] not in "LCAJFKTP" or it.get("text") and t["raw"].strip('"') in it["text"]:          # a note; a standard's name, a speed, a temperature
        return "yes"
    if it.get("range") and any(it["range"][0] - 1e-6 <= x <= it["range"][1] + 1e-6 for x in t["vals"]) or any(_close(x, v) for x in t["vals"] for v in it["vals"]):
        return "yes"
    if it["why"] and (t["k"] == "C" or any(0.7 * x <= v * k <= 1.4 * x for x in t["vals"] for v in it["vals"] for k in (1, 2))):          # "VESA 100"; "at least 30" made 36; a 28 mm pole in a 28.6 hole. The why says so
        return "yes"
    return "quoted" if it["short"] else None


def ground(spec, text=None, collect=False):
    """every number of the spec has a source and every number of the text has a use. BadSpec for the first (with `collect` its sentences are in `problems` instead); `unused_numbers` (the caller refuses) for the second.
    An outside reading is refused only for a number that was dropped, converted wrongly, or invented where nothing may be (a load, a limit). The rest passes: `doubts` says what is odd, `chosen` lists numbers the reader chose without saying so, in the form of `assumed`"""
    s = spec if collect else validate(spec)          # with collect: one that came from validate
    text = s["text"] if text is None else text
    outside = bool(s.get("solid") or s.get("dims") or s.get("read_by") or s.get("notes") or any(w.get("quote") for w in s["interfaces"] + s["loads"]))
    q = readings(text) if outside else quantities(text)
    hits = {i: set() for i in range(len(q))}          # text number -> places that use it
    band = mass_band(text) if outside else None
    loose, bad, items, inter, odd, chosen = [], [], [], s.get("exprs", {}), [], []
    if outside:
        items, bad, odd, chosen = _items(s, text, q)
        for i, t in enumerate(q):
            how = {it["key"]: _covers(it, t) for it in items}
            hits[i] |= {k for k, h in how.items() if h == "yes"}
            t["quoted"] = [k for k, h in how.items() if h == "quoted"]
    known = list(env(s).values())
    norms = [[x for w in s["loads"] for k in ("force_n", "moment_nmm") if w.get(k) for x in [math.hypot(*w[k])]]] if outside else [[]]
    for path, key, v in _leaves(s):
        top = path.split(".")[0]
        if v == 0 and (key in ("at", "force_n", "moment_nmm", "points", "min", "max") or top == "keepouts"):
            continue
        if path in inter:
            continue
        if key == "d_mm" and any(path == f"interfaces.{i['id']}.d_mm" and i.get("wood_screw") and (_holds(WOOD_HOLES[i["wood_screw"]], v) or _holds(WOOD_SCREWS[i["wood_screw"]], v)) for i in s["interfaces"]):          # the hole for the wood screw that was asked for or assumed, or in an older request its shank
            continue
        der = [d for d in s["derived"] if _under(path, d["key"]) and _holds(d["value"], v)]
        if any(_under(path, a["key"]) and _holds(a["value"], v) for a in s["assumed"]):
            continue
        found = False
        for d in der:
            try:
                val, nums = _eval(d["expr"])
            except BadJob as e:
                bad.append(str(e))
                found = True
                continue
            if not _holds(d["value"], val) and not (outside and isinstance(d["value"], (int, float)) and abs(d["value"] - val) <= 5e-3 * abs(val)):
                bad.append(f"derived: {d['key']} says {d['value']}, but {d['expr']} is {val:g}")
            for i, t in enumerate(q):                              # "1/16 in" worked out as 25.4/16: the value is the text's own number
                if isinstance(t["v"], (int, float)) and isinstance(d["value"], (int, float)) and _from_text(t, _KIND_OF.get(key, "L"), d["value"]):
                    hits[i].add(path)
            for n in nums if not (band and key == "max_mass_g" and _close(val, band[1])) else ():
                if any(_close(n, float(x)) for w in re.findall(r"(\d+)\s*/\s*(\d+)", text) for x in w):          # the two halves of a fraction in the text
                    continue
                mine = [i for i, t in enumerate(q) if isinstance(t["v"], (int, float)) and (_close(n, t["v"]) or t["k"] == "K" and _close(n, t["v"] / 1000) or _close(n, t.get("n", t["v"])))
                        or t["k"] == "S" and _close(n, float(t["v"][1:]))]
                mine = [i for i in mine if q[i]["k"] != "K" or "force_n" in path or "mass" in path or "moment" in path]
                if not mine and not any(abs(abs(n) - c) <= 2e-3 * c + 1e-9 for c in _CONST) and not any(_holds(a["value"], n) for a in s["assumed"] if not isinstance(a["value"], str)) \
                        and not (outside and any(_close(n, c) for c in known)) and not (abs(n) <= 1 and _component(s, path, q)):
                    (bad if not outside or top in ("loads", "limits") else odd).append(f"derived: {d['key']} uses {n:g}, which is not in the request")
                for i in mine:
                    hits[i].add(path)
            found = True
        if found:
            continue
        if key == "max_mass_g" and band and _close(v, band[1]):          # the top of the play the request allows
            for i, t in enumerate(q):
                if t["k"] == "K" and _close(t["v"], sum(band) / 2):
                    hits[i].add(path)
            continue
        if key == "screw":
            mine = [i for i, t in enumerate(q) if t["k"] == "S" and t["v"] == v]
        else:
            kinds = _KIND_OF.get(key, "L")
            mine = [i for i, t in enumerate(q) if isinstance(t["v"], (int, float)) and (_from_text(t, kinds, v) or outside and kinds in "LC" and t["k"] in "LC" and any(_close(v, x) for x in t["vals"]))]
            if outside and not mine and key in ("force_n", "moment_nmm"):          # a slanted load: its size is in the text, its components are not
                mine = [i for i, t in enumerate(q) if isinstance(t["v"], (int, float)) and any(_from_text(t, kinds, n) for n in norms[0] if abs(v) <= n * (1 + 1e-6))]
            if key == "count" and not mine and outside and v == 4 and any(path == f"interfaces.{i.get('id')}.count" and i.get("layout") == "rect" for i in s.get("interfaces") or []):          # "holes for 5/16 bolts at 3 x 3": one at each corner
                continue
            if key == "count" and not mine and (v == 1 or outside and v in _COUNT and re.search(_COUNT[v], _plain(text))):          # "a hole"
                continue
        if not mine and outside and (key == "at" and s.get("solid") or top not in ("loads", "limits") and any(_close(v, x) for x in known)):          # where it sits on the described solid; or a dim written out
            continue
        if not mine and outside and top not in ("loads", "limits") and not _raw(v, q):
            chosen.append({"key": path, "value": v, "why": "not in the request; the reader gave no reason"})
            continue
        if not mine:
            loose.append(f"{path} = {v if isinstance(v, str) else format(v, 'g')}")
        for i in mine:
            hits[i].add(path)
    for it in items:          # the quote has a number the item does not, and the item has a number the request does not: the one was written for the other
        own = [x for x in chosen if _under(x["key"], it["key"])]
        for t in q if own and it["short"] and not it["why"] else ():
            mine = [x for x in own if ("deg" in x["key"]) == (t["k"] == "A") and not x["key"].endswith("count")]
            if mine and it["key"] in t["quoted"] and t["k"] in "LA" and not hits[q.index(t)]:
                bad.append(f"{it['key']} has {', '.join(format(x['value'], 'g') if not isinstance(x['value'], str) else x['value'] for x in mine)}, which is not in the request, and its quote says {_say(t)}; correct it, or add a why")
                break
    for n, it in [(it["key"], it) for it in items if it.get("all")]:          # a note may say where a number went, but it is no use by itself for a load or a mass limit
        for i, t in enumerate(q):
            if t["k"] in "FKTP" and _in(t, it["at"]) and not t.get("code") and not any(h.startswith(("loads", "limits")) for h in hits[i]):
                bad.append(f"notes[{n.split('.')[1]}] sets {t['raw']!r} aside, but a load or a mass limit may not be dropped; give it in loads or limits, or in unsupported")
    if loose:
        bad.append(f"not in the request and not listed in assumed or derived: {', '.join(loose)}" + ("; make each a dim with a why and use the dim's name, or correct it" if outside else ""))
    if bad and not collect:
        raise BadSpec(bad)
    spoken = " ".join(s["unsupported"] + [m["question"] for m in s["missing"]]).lower()          # a refusal that quotes the number has not dropped it
    notes = [a for a in s["assumed"] if str(a["key"]).split(".")[0] in ("quantity", "context", "names")]
    kinds = [f["kind"] for f in s["interfaces"]]
    free, soft = [], []
    for i, t in enumerate(q):
        if t["k"] == "C" and (t["v"] == 1 or any(kinds.count(k) == t["v"] for k in kinds)) or t.get("code"):          # "one hole"; "5 slots" given as five interfaces; the 45 of C45
            continue
        if hits[i] or t["raw"].lower() in spoken:
            continue
        if any(_holds(a["value"], t["v"]) or t["raw"].lower() in str(a["value"]).lower() for a in notes) or t["k"] in "NB" and any(t["raw"].lower() in str(a["why"]).lower() for a in s["assumed"]):
            continue
        if outside and (t["soft"] or t["quoted"] or t["k"] not in "LCAJFKTP" or any(hits[j] and o["k"] == t["k"] and o["v"] == t["v"] for j, o in enumerate(q))):          # a number word, or a length the spec uses where the text says it elsewhere
            soft.append(i)
        else:
            free.append(i)
    # the same length written n times must be used in n places, unless one of the n is a restatement the spec lists under context
    for i, t in enumerate(q):
        if outside or t["k"] not in "LFKTP" or i in free or not hits[i]:
            continue
        same = [j for j, o in enumerate(q) if o["k"] == t["k"] and _close(o["v"], t["v"])]
        told = sum(1 for a in notes if _holds(a["value"], t["v"]))
        if same.index(i) >= len(hits[i]) + told:
            free.append(i)
    return {"unused_numbers": [_near(q[i], text) if outside else q[i]["raw"] for i in sorted(free)], "leaves": len(_leaves(s)), "used": {q[i]["raw"]: sorted(h) for i, h in hits.items() if h},
            "doubts": [f"{_near(q[i], text)} " + ("is quoted for " + ", ".join(q[i]["quoted"]) + ", but is not one of its numbers" if outside and q[i]["quoted"] else "is in the request and no quote covers it") for i in soft] + odd + doubts(s), "chosen": chosen, "problems": bad}


def _near(t, text):
    """the number with a few words round it, so that a reader finds it"""
    a, b = max(0, t["a"] - 14), min(len(text), max(t["b"], t["a"] + len(t["raw"])) + 14)
    a, b = a if a == 0 else text.find(" ", a) + 1, b if b == len(text) else max(text.rfind(" ", 0, b), t["a"] + len(t["raw"]))
    return f"{t['raw']} (in {' '.join(text[min(a, t['a']):b].split())!r})"
