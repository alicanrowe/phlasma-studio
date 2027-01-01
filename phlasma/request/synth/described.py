"""A part described by its shape: the spec's `dims` become the parameters, its `solid` the feature tree (CONTRACT.md section 6). Nothing is designed here. The family builds the tree over the free ranges,
says by name which element cannot be made, finds out whether the part is a flat profile (so that it gets a DXF and may be cut from sheet), and places the interfaces the request left open on the holes
they name."""
import functools
import json
import math
import re

from ...cad import features as FT
from ..units import SCREWS

AX = "xyz"
LASER_T = 25.0          # mm, the thickest sheet judge.py lets a laser cut. MY CHOICE there
THIN = re.compile(r"(t|thk|th|wall|floor|web|rib|plate|flange)(_?\w*)?", re.I)
TRIES = (0.5, 0.25, 0.75, 0.1, 0.9, 0.0, 1.0)          # fractions of the free ranges, all together, where a buildable start is looked for
_PLACED = {"bolt_pattern", "bore"}


class No(Exception):
    pass


def _params(dims, at=0.5):
    P = {}
    for n, d in dims.items():
        if "free" in d:
            lo, hi = d["free"]
            v = lo + at * (hi - lo)
            P[n] = int(round(v)) if d.get("int") else round(v, 6)
        else:
            P[n] = d.get("value", d.get("expr"))
    return P


def _features(solid):
    return [{k: v for k, v in f.items() if k not in ("quote", "why", "note")} for f in solid]


# ---------------------------------------------------------------- flat profile
def flat_axis(solid, any_t=False):
    """(axis letter, thickness) when every face is one of two parallel faces or a wall square to them (a countersink's cone is allowed: a second step), the thinnest way round; else None.
    Without any_t a thickness over LASER_T, or one that is not the part's smallest size, is a bar or a block, not a sheet"""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    fs = []
    for f in solid.faces():
        s, k = BRepAdaptor_Surface(f.wrapped), f.geom_type.name
        u0, u1, v0, v1 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()
        ns = [FT._normal(s, u0 + a * (u1 - u0), v0 + b * (v1 - v0)) for a, b in ((0.5, 0.5), (0.13, 0.2), (0.81, 0.3), (0.31, 0.9))] if k != "PLANE" else [FT._normal(s, 0.0, 0.0)]
        fs.append((k, ns, tuple(f.center()), s))
    bb = solid.bounding_box()
    lo, hi, best = tuple(bb.min), tuple(bb.max), None
    for i in range(3):
        for k, ns, c, s in fs:
            across = [abs(n[i]) for n in ns]
            if k == "PLANE" and across[0] > 1 - 1e-9 and min(abs(c[i] - lo[i]), abs(c[i] - hi[i])) < 1e-4:
                continue
            if max(across) < 1e-6:
                continue
            d = s.Cone().Axis().Direction() if k == "CONE" else None
            if d is not None and abs((d.X(), d.Y(), d.Z())[i]) > 1 - 1e-9:
                continue
            break
        else:
            T = hi[i] - lo[i]
            if (any_t or T <= LASER_T and T <= min(hi[j] - lo[j] for j in range(3) if j != i) - 1e-6) and (best is None or T < best[1]):
                best = (AX[i], T)
    return best


def _span(f, i):
    """(start, length) of an adding element along axis i as written (numbers or expressions), or None when it is not simply a thickness there"""
    t = f["type"]
    if t == "box":
        return f["min"][i], f["size"][i]
    if t in ("prism", "hull_prism"):
        return (f["from"], f["depth"]) if f["normal"] == AX[i] else None
    at, L = {"cylinder": ("base", "length"), "regular_prism": ("at", "length"), "gear": ("at", "face")}.get(t, (None, None))
    if at and f.get("axis", "")[-1:] == AX[i]:
        return (f[at][i] if f["axis"][0] != "-" else f"({f[at][i]}) - ({f[L]})"), f[L]
    return None


def _flat(solids, feats, P, dims):
    """-> {"normal", "thickness": parameter name}; a thickness that is an expression or a bare number becomes the parameter plate_t"""
    got = [flat_axis(s) for s in solids]
    if not all(got) or len({g[0] for g in got}) != 1:
        return None
    n = got[0][0]
    for f in feats:
        sp = _span(f, AX.index(n)) if f.get("mode", "add") == "add" else None
        if sp and abs(FT._num(sp[1], FT.resolve({"params": P}), "thickness") - got[0][1]) < 1e-6:
            if sp[1] in P:
                return {"normal": n, "thickness": sp[1]}
            P["plate_t"] = sp[1]
            return {"normal": n, "thickness": "plate_t"}
    return None


# ---------------------------------------------------------------- interfaces the request did not place
def _mid(a, b, k):
    return f"({a}) + ({k}) * ({b})"


def _holes(solid):
    """every round hole of the tree with its patterns: [{"id", "d", "thread", "count", "axis", "at": centre of the pattern on the hole's start, "through"}]"""
    out = {}
    for f in solid:
        t = f["type"]
        if t == "hole_at" and "axis" in f or t == "cylinder" and f.get("mode") == "cut" and "axis" in f:
            out[f["id"]] = {"id": f["id"], "d": f.get("d"), "thread": f.get("thread"), "count": 1, "axis": f["axis"], "at": list(f["at"] if t == "hole_at" else f["base"]), "through": bool(f.get("through"))}
        elif t.startswith("pattern") and f.get("of") in out:
            h = dict(out[f["of"]])
            if t == "pattern_circular":
                k = AX.index(f["axis"])
                h["at"] = [h["at"][i] if i == k else f["at"][i] for i in range(3)] if h["axis"][-1] == f["axis"] else None
                h["count"] = f"({h['count']}) * ({f['count']})"
            else:
                steps = [(f["step"], f["count"])] if t == "pattern_linear" else [(f["du"], f["nu"]), (f["dv"], f["nv"])]
                for step, n in steps:
                    h["count"] = f"({h['count']}) * ({n})"
                    h["at"] = h["at"] and [_mid(a, s, f"(({n}) - 1) / 2") for a, s in zip(h["at"], step)]
            h["id"] = f["id"]
            out.pop(f["of"])
            out[f["id"]] = h
    return list(out.values())


def _fits(itf, h, num):
    if h["at"] is None or h["axis"][-1] != itf["normal"][1]:
        return False
    if itf["kind"] == "bore":
        d = num(itf["d_mm"])
        return h["d"] is not None and round(num(h["count"])) == 1 and -0.01 <= num(h["d"]) - d <= (0.03 * d + 0.3 if itf.get("fit") == "clearance" else 0.01)
    if round(num(h["count"])) != round(num(itf["count"])):
        return False
    if itf["hole"] == "plain":
        return h["d"] is not None and abs(num(h["d"]) - num(itf["d_mm"])) < 0.01
    m = float(itf["screw"][1:])
    if itf["hole"] == "tapped":
        if h["thread"]:
            try:
                return abs(FT.tap_drill(h["thread"])["major_mm"] - m) < 1e-6
            except ValueError:
                return False
        return m in SCREWS and h["d"] is not None and 0.78 * m <= num(h["d"]) < m
    return h["d"] is not None and m < num(h["d"]) <= 1.25 * m + 0.5


def _interfaces(spec, feats, P, solid):
    num = lambda v: FT._num(v, FT.resolve({"params": P}), "interface")
    H, taken, out, notes = _holes(feats), set(), {}, []
    bb = solid.bounding_box()
    for itf in spec.get("interfaces") or []:
        at = list(itf.get("at") or [None] * 3)
        w = {k: v for k, v in itf.items() if k not in ("quote", "why")}
        if None in at:
            open_ = ", ".join(a for a, v in zip(AX, at) if v is None)
            if itf["kind"] not in _PLACED:
                raise No(f"interface {itf['id']} ({itf['kind']}) has no position in {open_}; give `at` in the coordinates of `solid`")
            fit = [h for h in H if h["id"] not in taken and _fits(itf, h, num) and all(v is None or i == AX.index(itf["normal"][1]) or abs(num(v) - num(h["at"][i])) < 0.05 for i, v in enumerate(at))]
            if len(fit) != 1:
                raise No(f"interface {itf['id']} has no position in {open_}, and {'no hole' if not fit else 'more than one hole pattern (' + ', '.join(h['id'] for h in fit) + ')'} of the solid fits it; give `at` in the "
                         "coordinates of `solid`")
            h = fit[0]
            taken.add(h["id"])
            k, pos = AX.index(itf["normal"][1]), list(h["at"])
            if h["axis"][0] == itf["normal"][0]:          # it is drilled from the far side: the interface is on the side the drill comes out
                end = tuple(bb.max if itf["normal"][0] == "+" else bb.min)[k]
                spans = [s for s in (_span(f, k) for f in feats if f.get("mode", "add") == "add") if s]
                pos[k] = next((e for s, L in spans for e in ((f"({s}) + ({L})" if itf["normal"][0] == "+" else s),) if abs(num(e) - end) < 1e-6), None)
                if not h["through"] or pos[k] is None:
                    raise No(f"interface {itf['id']} looks along {itf['normal']}, but the hole {h['id']} that fits it starts on the other side; give `at` in the coordinates of `solid`")
            w["at"] = [p if v is None else v for v, p in zip(at, pos)]
            notes.append({"key": f"interfaces.{itf['id']}.at", "value": [round(num(v), 4) for v in w["at"]], "why": f"not given in the reading; taken from the hole {h['id']} of the described solid"})
        out[itf["id"]] = w
    return out, notes


# ---------------------------------------------------------------- the family
def _walls(feats, P):
    """parameters that are the thinnest measure of an adding element, or are named like a thickness"""
    R, out = FT.resolve({"params": P}), []
    for f in feats:
        if f.get("mode", "add") != "add" or f["type"] not in ("box", "prism", "hull_prism"):
            continue
        L = f["size"] if f["type"] == "box" else [f["depth"]]
        low = min(FT._num(v, R, "size") for v in L)
        out += [v for v in L if v in P and (abs(R[v] - low) < 1e-9 and (f["type"] == "box" or THIN.fullmatch(v)))]
    out += [v for f in feats if f["type"] == "box" and f.get("mode") == "cut" for v in f["min"] if v in P]          # a pocket set in by this much leaves a wall of it
    out += [n for n in P if THIN.fullmatch(n) and isinstance(R[n], (int, float))]
    return list(dict.fromkeys(out))


@functools.lru_cache(64)
def _run(js):
    spec = json.loads(js)
    try:
        return _design(spec), None
    except No as e:
        return None, str(e)


def _design(spec):
    if not spec.get("solid"):
        raise No("the request does not describe the shape itself")
    dims, feats = spec.get("dims") or {}, _features(spec["solid"])
    free = {n: d for n, d in dims.items() if "free" in d}
    built, first = {}, None
    for at in TRIES if free else TRIES[:1]:
        r = FT.build({"params": _params(dims, at), "features": feats}, fast=True)
        first = first or r
        if r["ok"]:
            built[at] = r["solid"]
        if r["ok"] and len(built) == 3:          # enough to tell whether it stays flat
            break
    if not built:
        raise No(f"the described solid cannot be built: {first['error'].split(': ', 1)[-1]}" + (f" (with {', '.join(f'{n} = {_params(dims)[n]:g}' for n in free)}, and also elsewhere in the free ranges)" if free else ""))
    start = next(iter(built))
    P = _params(dims, start)
    flat = _flat(list(built.values()), feats, P, dims)
    if spec.get("process") == "laser" and not flat:
        got = flat_axis(built[start], any_t=True)
        raise No("laser cutting makes flat parts, and the described solid is not one flat profile" + (f" under {LASER_T:g} mm thick" if got else ""))
    itf, notes = _interfaces(spec, feats, P, built[start])
    notes += [{"key": f"dims.{n}", "value": list(d["free"]), "why": (d.get("why") or d.get("quote") or "not given") + "; the search chooses it in this range"} for n, d in free.items()]
    return {"id": "described", "family": "described", "why": "the shape the request describes, element by element", "design": {"params": P, "features": feats},
            "free": {n: {"low": int(math.ceil(d["free"][0])), "high": int(math.floor(d["free"][1])), "int": True} if d.get("int") else list(d["free"]) for n, d in free.items()},
            "interfaces": itf, "walls": _walls(feats, P), "flat": flat, "process": spec.get("process"), "assumed": notes}


def _key(spec):
    return json.dumps({k: spec.get(k) for k in ("dims", "solid", "interfaces", "process")})          # order kept: a parameter may use only earlier ones


def match(spec):
    return _run(_key(spec))[1]


def make(spec):
    c = _run(_key(spec))[0]
    return [json.loads(json.dumps(c))] if c else []
