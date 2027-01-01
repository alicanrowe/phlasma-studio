"""What the families angle, channel, block, peg and general share: a part as axis-aligned prisms with expression coordinates, the space it must stay out of, and the check that
decides, before any solid is built, how far each free dimension may go.

A family adds prisms (`box`, `hull`, `poly`, `cyl`) and interface cuts to a `Part`, then `finish()` evaluates them exactly in 2D (shapely profile x interval) at the low, middle and high
corner of the free ranges. It looks for material in a keep-out, a screw head's or driver's space or the mating part, for holes that break into each other, for loose bodies and for a missed overall
size. It pulls a range in until both corners pass, and raises `No(reason)` when no value does. So every candidate's ends are legal shapes, and a refusal names what blocked it."""
import functools
import json
import math

import numpy as np

AX = "xyz"
UV = {0: (1, 2), 1: (0, 2), 2: (0, 1)}          # face axes of CONTRACT.md by normal axis
FAR = 500.0          # mm, "without end" for the space of a mating part
CLR = 0.5          # mm between a screw head or driver and the next wall. MY CHOICE: ISO 2768-m is +-0.2 on a 6-30 mm size, both sides, rounded up
ARC = 32          # segments per quarter circle in the 2D check


class No(Exception):
    """this family or variant cannot do the spec; the message is the reason"""


# ---------------------------------------------------------------- expressions: numbers fold, names stay
def _f(x):
    return round(float(x), 6) + 0.0


def S(*t):
    n, s = sum(x for x in t if not isinstance(x, str)), [x for x in t if isinstance(x, str)]
    if not s:
        return _f(n)
    return "(" + " + ".join(s) + (f" + {_f(n)}" if _f(n) else "") + ")" if len(s) > 1 or _f(n) else s[0]


def K(k, x):
    if k == -1 and isinstance(x, str) and x.startswith("(-1.0 * "):
        return x[8:-1]
    return f"({_f(k)} * {x})" if isinstance(x, str) and k != 1 else x if isinstance(x, str) else _f(k * x)


def N(x):
    return K(-1, x)


def _ext(fn, t):
    n, s = [x for x in t if not isinstance(x, str)], list(dict.fromkeys(x for x in t if isinstance(x, str)))
    a = s + ([_f(fn(n))] if n else [])
    return a[0] if len(a) == 1 else f"{fn.__name__}({', '.join(map(str, a))})"


def MAX(*t):
    return _ext(max, t)


def MIN(*t):
    return _ext(min, t)


@functools.lru_cache(20000)
def _code(e):
    return compile(e, "expr", "eval")


_FN = {"__builtins__": {}, "min": min, "max": max, "abs": abs, "sqrt": math.sqrt}


def ev(x, P):
    return float(eval(_code(x), _FN, P)) if isinstance(x, str) else float(x)          # only strings made by S, K, MAX, MIN and the families reach this


# ---------------------------------------------------------------- hole data
try:
    from ._shared import hole_data          # lane synthA
except ImportError:
    hole_data = None
# clearance hole: ISO 273 medium series; head: ISO 4762 socket cap head dk max (knurled not included); cbore diameter and depth: MY CHOICE head + 1 mm, head height (= d) + 0.5 mm
_CLEAR = {1.6: 1.8, 2: 2.4, 2.5: 2.9, 3: 3.4, 4: 4.5, 5: 5.5, 6: 6.6, 8: 9.0, 10: 11.0, 12: 13.5, 14: 15.5, 16: 17.5, 18: 20, 20: 22.0, 22: 24, 24: 26.0, 27: 30, 30: 33.0}
_PITCH = {1.6: 0.35, 2: 0.4, 2.5: 0.45, 3: 0.5, 4: 0.7, 5: 0.8, 6: 1.0, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2.0, 16: 2.0, 18: 2.5, 20: 2.5, 22: 2.5, 24: 3.0, 27: 3.0, 30: 3.5}          # ISO 261 coarse; tap drill = d - P
_HEAD = {1.6: 3.0, 2: 3.8, 2.5: 4.5, 3: 5.5, 4: 7.0, 5: 8.5, 6: 10.0, 8: 13.0, 10: 16.0, 12: 18.0, 14: 21, 16: 24.0, 18: 27, 20: 30.0, 22: 33, 24: 36.0, 27: 40, 30: 45.0}


# ---------------------------------------------------------------- prisms
def _circ(u, v, d):
    from shapely.geometry import Point
    return Point(u, v).buffer(d / 2, ARC) if d > 1e-9 else Point(u, v)


def solid2d(p, P):
    """a prism at these parameters -> (axis, polygon, lo, hi), or None when it is skipped"""
    from shapely.geometry import MultiPoint, Polygon, box
    from shapely.ops import unary_union
    if p.get("skip") is not None and ev(p["skip"], P) <= 0:
        return None
    lo, hi = ev(p["w"][0], P), ev(p["w"][1], P)
    c = [[ev(x, P) for x in r] for r in p["pts"]]
    if p["kind"] == "box":
        g = box(*c[0], *c[1]) if c[1][0] > c[0][0] and c[1][1] > c[0][1] else MultiPoint(c)
    elif p["kind"] == "poly":
        g = Polygon(c)
    else:
        g = unary_union([_circ(*r) for r in c]).convex_hull
    return p["ax"], g, lo, hi


def _as_box(s):
    ax, g, lo, hi = s
    a, b, c, d = g.bounds
    m, M = [0.0] * 3, [0.0] * 3
    (u, v) = UV[ax]
    m[ax], M[ax], m[u], M[u], m[v], M[v] = lo, hi, a, c, b, d
    return m, M


def _slice(s, ax):
    """the box around s as a prism along another axis"""
    from shapely.geometry import box
    m, M = _as_box(s)
    u, v = UV[ax]
    return ax, box(m[u], m[v], M[u], M[v]), m[ax], M[ax]


def _is_box(s):
    a, b, c, d = s[1].bounds
    return abs(s[1].area - (c - a) * (d - b)) < 1e-6 * s[1].area + 1e-9


def overlap(s, t, eps=1e-3):
    """do two prisms share volume? Exact for the same axis or when one is a box; otherwise the box around t is used, which errs toward yes"""
    m, M = _as_box(s)
    n, O = _as_box(t)
    if any(min(a, b) - max(c, d) <= eps for a, b, c, d in zip(M, O, m, n)):
        return False
    if s[0] != t[0]:
        if _is_box(s):
            s = _slice(s, t[0])
        else:
            t = _slice(t, s[0])
    return min(s[3], t[3]) - max(s[2], t[2]) > eps and s[1].intersection(t[1]).area > eps * eps * 10


# ---------------------------------------------------------------- the part
THICK = {"wall_thickness", "wall", "plate_thickness", "thickness", "material_thickness", "sheet_thickness", "leg_thickness", "base_thickness", "flange_thickness"}


class Part:
    def __init__(self, spec, family):
        self.spec, self.family = spec, family
        self.params, self.free, self.walls, self.assumed, self.ifs = {}, {}, [], [], {}
        self.adds, self.cuts, self.blends, self.space = [], [], [], []
        self.used_dims, self.used_feats, self.stretch, self.corner_of = set(), set(), {}, []
        lim = spec.get("limits") or {}
        self.proc = spec.get("process")
        # thinnest wall offered to the optimizer. MY CHOICE per process (the judge holds the process rule): printed 1.2 = three 0.4 mm lines, sheet 1, milled and unstated 2
        self.tmin = max({"fdm": 1.2, "sheet": 1.0}.get(self.proc, 2.0), lim.get("min_wall_mm") or 0.0)

    # ---- parameters
    def dim(self, names, of=()):
        """the stated dimension for these names -> (value, op) and marks it held"""
        for i, d in enumerate(self.spec.get("stated_dims") or []):
            if d["what"] in names and (d.get("of") is None or d["of"] in of):
                self.used_dims.add(i)
                return d["value"], d.get("op") or "eq"
        return None

    def var(self, name, lo, hi, names=(), of=(), wall=False, whole=False):
        """a free dimension, unless the request states it: then it is pinned to that value (or its range is cut by a stated max or min)"""
        lo, hi = _f(lo), _f(max(lo, hi))
        got = self.dim(names, of) if names else None
        if wall and name not in self.walls:
            self.walls.append(name)
        if got:
            v, op = got
            if op == "eq":
                self.params[name] = v
                return name
            lo, hi = (lo, min(hi, v)) if op == "max" else (max(lo, v), max(hi, 1.5 * v))
            if hi < lo:
                raise No(f"{names and sorted(names)[0]} may be at most {v:g} mm but needs at least {lo:g} mm here")
        if hi - lo < 1e-6:
            self.params[name] = lo
            return name
        self.free[name] = {"low": int(lo), "high": int(hi), "int": True} if whole else [lo, hi]
        self.params[name] = int((lo + hi) // 2) if whole else _f((lo + hi) / 2)
        return name

    def let(self, name, expr):
        self.params[name] = expr
        return name

    def assume(self, key, value, why):
        if not any(a["key"] == key for a in self.assumed):
            self.assumed.append({"key": key, "value": value, "why": why})

    def values(self, over=None):
        P = {}
        for k, v in {**self.params, **(over or {})}.items():
            P[k] = ev(v, P)
        return P

    def now(self, x):
        return ev(x, self.values())

    # ---- solids. w = (lo, hi) along the normal axis
    def _add(self, p):
        if any(a["id"] == p["id"] for a in self.adds):
            raise ValueError(p["id"])
        self.adds.append(p)
        return p

    def box(self, id, lo, hi, skip=None):
        u, v = UV[2]
        return self._add({"id": id, "kind": "box", "ax": 2, "pts": [[lo[u], lo[v]], [hi[u], hi[v]]], "w": [lo[2], hi[2]], "skip": skip})

    def hull(self, id, ax, circles, w, skip=None):
        return self._add({"id": id, "kind": "hull", "ax": ax, "pts": circles, "w": list(w), "skip": skip})

    def poly(self, id, ax, pts, w, skip=None):
        return self._add({"id": id, "kind": "poly", "ax": ax, "pts": pts, "w": list(w), "skip": skip})

    def cyl(self, id, ax, c, d, w, skip=None):
        u, v = UV[ax]
        return self._add({"id": id, "kind": "cyl", "ax": ax, "pts": [[c[u], c[v], d]], "w": list(w), "skip": skip})

    def cut(self, feat, prism=None, of=None, web=True):
        """a cut as its feature json, with the prism it clears for the check; web=False: may run into other cuts (access pockets, openings)"""
        self.cuts.append({"feat": feat, "prism": prism, "of": of, "web": web})

    def keep_clear(self, name, prism, but=()):
        """space no material may enter; `but` names the solids it does not apply to"""
        self.space.append({"name": name, "prism": prism, "but": set(but)})

    def fillet(self, a, b, r, optional=True):
        self.blends.append({"type": "fillet", "r": r, "edges": {"between": [a, b]}, **({"optional": True} if optional else {})})

    # ---- interfaces
    def register(self, i, at, **filled):
        self.ifs[i["id"]] = {**i, **filled, "at": list(at)}

    def plate(self, id, f, t, lo_uv, hi_uv):
        """the plate behind a face: f the Face, t its thickness, lo/hi its rectangle on (u, v)"""
        lo, hi = [0, 0, 0], [0, 0, 0]
        for a, l, h in zip(f.uv, lo_uv, hi_uv):
            lo[a], hi[a] = l, h
        lo[f.k], hi[f.k] = (S(f.f, N(t)), f.f) if f.s > 0 else (f.f, S(f.f, t))
        p = self.box(id, lo, hi)
        self.corner_of.append((id, f.k, f.ids))
        return p

    # ---- checks
    def check(self, over=None):
        """-> None, or what is wrong at these parameters"""
        P = self.values(over)
        A = {}
        for p in self.adds:
            s = solid2d(p, P)
            if s is None:
                continue
            if s[3] - s[2] < 0.2 or s[1].area < 0.04 or not s[1].is_valid:
                return f"{p['id']} has no thickness left"
            A[p["id"]] = s
        for o in self.space:
            s = solid2d(o["prism"], P)
            for k, a in A.items():
                if s and k not in o["but"] and overlap(a, s):
                    return f"{k} runs into {o['name']}"
        C = [(c, solid2d(c["prism"], P)) for c in self.cuts if c["prism"] is not None and c["web"]]
        for i, (c, s) in enumerate(C):
            for d, t in C[:i]:
                if overlap((s[0], s[1].buffer(self.tmin * 0.999, ARC), s[2], s[3]), t):
                    return f"the holes of {c['of']} and {d['of']} leave less than {self.tmin:g} mm between them" if c["of"] != d["of"] else f"the holes of {c['of']} are closer than {self.tmin:g} mm to each other"
        seen, todo = set(), list(A)[:1]
        while todo:
            k = todo.pop()
            if k not in seen:
                seen.add(k)
                todo += [j for j in A if j not in seen and overlap(A[k], A[j], 1e-4)]
        if len(seen) < len(A):
            return f"{sorted(set(A) - seen)[0]} does not reach the rest of the part"
        lo = [min(_as_box(s)[0][a] for s in A.values()) for a in range(3)]
        hi = [max(_as_box(s)[1][a] for s in A.values()) for a in range(3)]
        for a, c in (self.spec.get("size_mm") or {}).items():
            k = AX.index(a)
            got = hi[k] - lo[k]
            for op, v in c.items():
                if op == "eq" and abs(got - v) > 1e-3 or op == "max" and got > v + 1e-3 or op == "min" and got < v - 1e-3:
                    return f"the part comes out {got:.1f} mm along {a}, and the request says {'' if op == 'eq' else 'at most ' if op == 'max' else 'at least '}{v:g}"
        return None

    def _pull_in(self):
        """shrink the free ranges until the low and the high corner both pass"""
        names = [k for k, v in self.free.items() if not isinstance(v, dict)]
        lo, hi = {k: self.free[k][0] for k in names}, {k: self.free[k][1] for k in names}
        whole = {k: v for k, v in self.free.items() if isinstance(v, dict)}
        mix = lambda t, a=lo, b=hi: {k: a[k] + t * (b[k] - a[k]) for k in names}
        ends = [{k: v[e] for k, v in whole.items()} for e in ("low", "high")]
        bad = lambda x: self.check({**x, **ends[0]}) or (self.check({**x, **ends[1]}) if whole else None)
        first = bad(lo)
        base = next((mix(t) for t in (0, 0.06, 0.15, 0.3, 0.5, 0.75, 1.0) if not bad(mix(t))), None)
        if base is None:          # one dimension at a time may still do it
            for k in names:
                base = next((x for t in (0.1, 0.25, 0.5, 1.0) for x in [{**lo, k: lo[k] + t * (hi[k] - lo[k])}] if not bad(x)), base)
        if base is None:
            raise No(first)

        def limit(a, b):
            """the last passing point from a (passes) toward b"""
            if not bad(b):
                return b
            t0, t1 = 0.0, 1.0
            for _ in range(9):
                t = (t0 + t1) / 2
                t0, t1 = (t, t1) if not bad({k: a[k] + t * (b[k] - a[k]) for k in names}) else (t0, t)
            return {k: a[k] + t0 * (b[k] - a[k]) for k in names}
        out = []
        for end in (lo, hi):
            end = {k: limit(base, {**base, k: end[k]})[k] for k in names}          # each dimension alone
            if bad(end):          # together: give way with the one dimension that cures it and loses least, else with all of them
                best = None
                for k in names:
                    if end[k] != base[k] and not bad({**end, k: base[k]}):
                        x = limit({**end, k: base[k]}, end)
                        loss = abs(x[k] - end[k]) / (abs(end[k] - base[k]) + 1e-9)
                        best = min(best or (9, None), (loss, x), key=lambda b: b[0])
                end = best[1] if best else limit(base, end)
            out.append(end)
        for k in names:
            a, b = sorted((out[0][k], out[1][k]))
            a, b = math.ceil(a * 1e3 - 1e-6) / 1e3, math.floor(b * 1e3 + 1e-6) / 1e3
            if b - a < 0.05:
                self.params[k] = _f(base[k])
                del self.free[k]
            else:
                self.free[k], self.params[k] = [a, b], _f((a + b) / 2)

    def _sizes(self):
        """an exact or minimum overall size moves the edge of the solid the family named in `stretch`"""
        for a, c in (self.spec.get("size_mm") or {}).items():
            k = AX.index(a)
            if "max" in c and "eq" not in c and "min" not in c or k not in self.stretch:
                continue
            v, (mode, ids) = c.get("eq", c.get("min")), self.stretch[k]
            mine = [p for p in self.adds if p["id"] in ids]
            rest = [self._reach(p, k) for p in self.adds if p["id"] not in ids]
            own = [self._reach(p, k) for p in mine]
            lo, hi = MIN(*[r[0] for r in rest + own]), MAX(*[r[1] for r in rest + own])
            if mode == "both":
                mid = K(0.5, S(MIN(*[r[0] for r in own]), MAX(*[r[1] for r in own])))
                new = S(mid, -v / 2), S(mid, v / 2)
            else:
                new = (None, S(lo, v)) if mode == "hi" else (S(hi, -v), None)
            self.let(f"need_{a}", S(MAX(*[r[1] for r in own]), N(MIN(*[r[0] for r in own]))))
            own_lo, own_hi = MIN(*[r[0] for r in own]), MAX(*[r[1] for r in own])
            for p in mine:
                i = None if k == p["ax"] else UV[p["ax"]].index(k)
                cell = (lambda e: p["w"][e]) if i is None else (lambda e: p["pts"][e][i])
                for e, x in enumerate(new):
                    if x is None or p["kind"] != "box":
                        continue
                    if "eq" in c:
                        bound = (own_lo, own_hi)[e]
                        self.keep_clear(f"its stated size of {v:g} mm along {a}: what sits on it needs more", self._spill(k, e, x, bound))
                        x = x if p["id"] in ids else cell(e)
                    else:
                        x = (MIN, MAX)[e](cell(e), x)
                    if i is None:
                        p["w"][e] = x
                    else:
                        p["pts"][e][i] = x

    def _spill(self, k, e, edge, need):
        """a probe that only has volume when `need` lies beyond `edge`: then the stated size cuts into what the face must carry"""
        u, v = UV[k]
        over = S(edge, N(need)) if e else S(need, N(edge))          # > 0 when there is room
        return {"kind": "box", "ax": k, "pts": [[-FAR, -FAR], [FAR, FAR]], "w": [-FAR, FAR], "skip": S(N(over), -1e-3)}

    def _reach(self, p, k):
        """a prism's extent along axis k as expressions"""
        if k == p["ax"]:
            return p["w"]
        i = UV[p["ax"]].index(k)
        if p["kind"] in ("box", "poly"):
            c = [r[i] for r in p["pts"]]
            return MIN(*c), MAX(*c)
        return MIN(*[S(r[i], K(-0.5, r[2])) for r in p["pts"]]), MAX(*[S(r[i], K(0.5, r[2])) for r in p["pts"]])

    def _stated_shape(self):
        for i, f in enumerate(self.spec.get("features") or []):
            if i in self.used_feats:
                continue
            kind, v = f["kind"], f.get("value_mm")
            if kind not in ("chamfer", "corner_radius", "fillet"):
                raise No(f"it cannot make the stated {kind}")
            on = [(id, k) for id, k, ids in self.corner_of if f.get("of") is None or f["of"] in ids or f["of"] == id]
            if not on:
                raise No(f"it has no plate corner for the stated {kind}")
            if v is None:
                v = 2.0
                self.assume(f"features.{i}.value_mm", v, f"the request asks for a {kind} without a size; MY CHOICE 2 mm")
            for id, k in on:
                self.blends.append({"type": "chamfer" if kind == "chamfer" else "fillet", "r": v, "edges": {"parallel": AX[k], "of": id}})
            self.used_feats.add(i)

    # ---- result
    def finish(self, id, why, flat=None):
        for k in self.spec.get("keepouts") or []:
            lo, hi = k["min"], k["max"]
            self.keep_clear(f"the keep-out{' (' + k['why'] + ')' if k.get('why') else ''}", {"kind": "box", "ax": 2, "pts": [lo[:2], hi[:2]], "w": [lo[2], hi[2]]})
        self._sizes()
        self._stated_shape()
        left = [d for i, d in enumerate(self.spec.get("stated_dims") or []) if i not in self.used_dims]
        if left:
            raise No(f"it has no dimension called {left[0]['what']}" + (f" on {left[0]['of']}" if left[0].get("of") else "") + f" to hold at {left[0]['value']:g}")
        for i in self.spec["interfaces"]:
            if i["id"] not in self.ifs:
                raise No(f"it cannot make the {i['kind']} {i['id']}")
        self._pull_in()
        feats = []
        for p in self.adds:
            feats.append({"id": p["id"], **_json(p), **({"allow_overlap": True} if feats else {}), **({"skip_if": p["skip"]} if p.get("skip") is not None else {})})
        feats += [{"id": f"blend{i}", **b} for i, b in enumerate(self.blends)]
        feats += [{"id": f"cut{i}", **c["feat"]} for i, c in enumerate(self.cuts)]
        return {"id": id, "family": self.family, "why": why, "design": {"params": self.params, "features": feats}, "free": self.free, "interfaces": self.ifs,
                "walls": [w for w in self.walls if w in self.params], "flat": flat, "assumed": self.assumed}


def _json(p):
    u, v = UV[p["ax"]]
    n, (a, b) = AX[p["ax"]], p["w"]
    d = S(b, N(a))
    if p["kind"] == "box":
        lo, hi = [0, 0, 0], [0, 0, 0]
        lo[p["ax"]], hi[p["ax"]], lo[u], hi[u], lo[v], hi[v] = a, b, p["pts"][0][0], p["pts"][1][0], p["pts"][0][1], p["pts"][1][1]
        return {"type": "box", "min": lo, "size": [S(h, N(l)) for l, h in zip(lo, hi)]}
    if p["kind"] == "cyl":
        c = [0, 0, 0]
        c[p["ax"]], c[u], c[v] = a, p["pts"][0][0], p["pts"][0][1]
        return {"type": "cylinder", "base": c, "axis": "+" + n, "d": p["pts"][0][2], "length": d}
    return {"type": "hull_prism" if p["kind"] == "hull" else "prism", "normal": n, "circles" if p["kind"] == "hull" else "points": p["pts"], "from": a, "depth": d}


# ---------------------------------------------------------------- planar interfaces
def points(i):
    """hole centres [(du, dv)] of a bolt pattern about its centre"""
    n = i["count"]
    L = i.get("layout") or "single"
    if L == "line":
        s = i.get("dx") or i.get("dy")
        r = [_f((j - (n - 1) / 2) * s) for j in range(n)]
        return [(x, 0.0) for x in r] if i.get("dx") else [(0.0, x) for x in r]
    if L == "rect":
        return [(a * i["dx"] / 2, b * i["dy"] / 2) for a in (-1, 1) for b in (-1, 1)]
    if L == "circle":
        return [(_f(i["bcd_mm"] / 2 * math.cos(2 * math.pi * j / n)), _f(i["bcd_mm"] / 2 * math.sin(2 * math.pi * j / n))) for j in range(n)]
    return [tuple(p) for p in i["points"]] if L == "points" else [(0.0, 0.0)]


class Face:
    """a planar interface (bolt_pattern, slot, pad, boss, or a bore through the plate) with its face coordinate `f`, centre `c` on (u, v), and what must fit around it: `need` is the distance from
    each of `pts` to the plate's edge"""

    def __init__(self, p, i):
        self.p, self.i, self.id, self.ids, self.kind, self.role = p, i, i["id"], [i["id"]], i["kind"], i["role"]
        self.k, self.s = AX.index(i["normal"][1]), 1 if i["normal"][0] == "+" else -1
        self.uv = UV[self.k]
        self.f, self.c = i["at"][self.k], [i["at"][a] for a in self.uv]
        self.fill, self.head, self.tap, self.tneed, self.pts, self.half = {}, 0.0, False, 0.0, [(0.0, 0.0)], [0.0, 0.0]
        k = self.kind
        if k == "bolt_pattern":
            self._holes()
        elif k == "slot":
            self.d = i["w_mm"]
            if i["l_mm"] is None:
                self.fill["l_mm"] = _f(2 * self.d)
                p.assume(f"{self.id}.l_mm", self.fill["l_mm"], "slot length not stated; MY CHOICE twice its width")
            L = self.fill.get("l_mm") or i["l_mm"]
            j = 0 if i["along"] == "u" else 1
            self.pts = [tuple(_f(sg * (L - self.d) / 2) if a == j else 0.0 for a in (0, 1)) for sg in (-1, 1)] if L > self.d else [(0.0, 0.0)]
            self.need = self.d / 2 + max(self.d / 2, 2 * p.tmin)          # as a hole of the same width
            self.head = 2 * self.d if self.role != "free" else 0.0
        elif k == "bore":
            self.d = bore_d(p, i)
            self.need = self.d / 2 + max(3.0, 0.15 * self.d)          # MY CHOICE ring around a bore in a plate: 15 % of the bore, at least 3 mm
            self.tneed = i.get("min_length_mm") or 0.0
            self.head = self.d if self.role != "free" else 0.0
        elif k == "boss":
            self.d, self.L = i["d_mm"], i["length_mm"]
            self.need = self.d / 2 + 1.0          # a 1 mm shoulder around it. MY CHOICE
        elif k == "pad":
            self._pad()
        else:
            raise No(f"it cannot make the {k} {self.id}")

    def _holes(self):
        i, p = self.i, self.p
        s = float(i["screw"][1:]) if i.get("screw") else None
        if s is not None and s not in _CLEAR:
            raise No(f"no clearance hole size is on file for {i['screw']}")
        self.tap = i["hole"] == "tapped"
        self.d = i["d_mm"] if i["hole"] == "plain" else _f(s - _PITCH[s]) if self.tap else _CLEAR[s]
        self.fill["d_mm"] = self.d
        self.pts = points(i)
        self.screw = s
        self.head = 0.0 if self.tap or self.role == "free" else (_HEAD[s] if s else 1.8 * self.d) + 2 * CLR
        self.cb = (_HEAD[s] + 1.0, s + 0.5) if i.get("counterbored") else None
        self.cs = (2.0 * s + 0.5, 90.0) if i.get("countersunk") else None          # ISO 10642 head dk theoretical = 2.24 d for M3 to M6, 2 d above; the judge owns the exact seat
        if self.cb:
            self.tneed = self.cb[1] + max(p.tmin, 0.3 * s)
        if self.cs:
            self.tneed = (self.cs[0] - self.d) / 2 + max(p.tmin, 0.2 * s)
        if self.tap:
            self.tneed = s          # thread engagement of one diameter, MY CHOICE; the judge holds the strength row
        # edge distance: 1.5 d from hole centre, the usual least value in aluminium and steel joints (EN 1993-1-8 table 3.3 asks 1.2 d0); never less than the head's seat
        self.need = max(1.5 * self.d, self.head / 2, self.cb[0] / 2 + p.tmin if self.cb else 0, self.cs[0] / 2 + p.tmin if self.cs else 0)

    def _pad(self):
        i, p = self.i, self.p
        self.d, self.need = None, 0.0
        if i.get("d_mm"):
            self.half = [i["d_mm"] / 2] * 2
            return
        for j, key in enumerate(("w_mm", "h_mm")):
            v = i.get(key)
            if v is None:
                v = self.fill[key] = 20.0
                p.assume(f"{self.id}.{key}", v, "size of the loaded or touching face not stated; MY CHOICE 20 mm")
            self.half[j] = v / 2

    def span(self, a, need=True):
        """reach of the interface along global axis a, relative to its centre: (lo, hi), with the edge distance"""
        j = self.uv.index(a)
        n = self.need if need else 0.0
        return min(q[j] for q in self.pts) - self.half[j] - n, max(q[j] for q in self.pts) + self.half[j] + n

    def at(self):
        v = [0, 0, 0]
        v[self.k], v[self.uv[0]], v[self.uv[1]] = self.f, *self.c
        return v

    def set(self, a, x, why):
        """fill an unknown coordinate"""
        if a == self.k:
            self.f = x
        else:
            self.c[self.uv.index(a)] = x
        self.p.assume(f"{self.id}.at.{AX[a]}", x, why)

    def coord(self, a):
        return self.f if a == self.k else self.c[self.uv.index(a)]

    def _dir(self, s):
        return ("+" if s > 0 else "-") + AX[self.k]

    def _on(self, q, f):
        v = [0, 0, 0]
        v[self.k], v[self.uv[0]], v[self.uv[1]] = f, S(self.c[0], q[0]), S(self.c[1], q[1])
        return v

    def out(self, a, b):
        """interval from a to b outward of the face (negative = into the part)"""
        x, y = S(self.f, K(self.s, a)), S(self.f, K(self.s, b))
        return [x, y] if self.s > 0 else [y, x]

    def make(self, t, mate=True, others=(), head_len=None, depth=None):
        """cut the interface through its plate of thickness t, and reserve the space of screws, drivers and the mating part"""
        p, i = self.p, self.i
        p.register(i, self.at(), **self.fill)
        skin = depth if depth is not None else t
        if self.kind in ("bolt_pattern", "bore"):
            for j, q in enumerate(self.pts):
                c2 = self._on(q, 0)
                pr = {"kind": "cyl", "ax": self.k, "pts": [[c2[self.uv[0]], c2[self.uv[1]], self.d]], "w": self.out(N(skin), 0)}
                if self.tap:
                    f = {"type": "hole_at", "at": self._on(q, self.f), "axis": self._dir(-self.s), "d": self.d, "depth": skin}
                else:          # drilled from the back, where the head sits; 1 mm past the face
                    f = {"type": "hole_at", "at": self._on(q, S(self.f, K(-self.s, t))), "axis": self._dir(self.s), "d": self.d, "depth": S(t, 1.0)}
                    if self.kind == "bolt_pattern" and self.cb:
                        f["cbore"] = {"d": self.cb[0], "depth": self.cb[1]}
                    if self.kind == "bolt_pattern" and self.cs:
                        f["csk"] = {"d": self.cs[0], "angle_deg": self.cs[1]}
                p.cut(f, pr, self.id)
                if self.head:
                    # driver space behind the head: 5 hole diameters + 10 mm. MY CHOICE: head (1 d) + the short leg of a hex key and room to turn it
                    L = head_len or 5 * self.d + 10
                    p.keep_clear(f"the {'screw head and driver' if self.kind == 'bolt_pattern' else 'shaft'} at {self.id}",
                                 {"kind": "cyl", "ax": self.k, "pts": [[c2[self.uv[0]], c2[self.uv[1]], self.head]], "w": self.out(S(N(t), N(L)), N(t))})
        elif self.kind == "slot":
            c = [[S(self.c[0], q[0]), S(self.c[1], q[1]), self.d] for q in self.pts]
            w = self.out(S(N(t), -1.0), 1.0)
            pr = {"kind": "hull", "ax": self.k, "pts": c, "w": w}
            p.cut({**_json(pr), "mode": "cut"}, {**pr, "w": self.out(N(t), 0)}, self.id)
            if self.head:
                p.keep_clear(f"the screw head and driver at {self.id}", {"kind": "hull", "ax": self.k, "pts": [[*c_[:2], self.head] for c_ in c], "w": self.out(S(N(t), N(5 * self.d + 10)), N(t))})
        elif self.kind == "boss":
            c = self._on((0, 0), 0)
            p.cyl(f"boss_{self.id}", self.k, c, self.d, self.out(K(-0.5, t), self.L))
            # what sits on it is taken as twice its diameter. MY CHOICE
            p.keep_clear(f"the part that sits on {self.id}", {"kind": "cyl", "ax": self.k, "pts": [[c[self.uv[0]], c[self.uv[1]], 2 * self.d]], "w": self.out(0, self.L)}, but=(f"boss_{self.id}",))
            return
        if mate and self.role != "free" and self.kind != "bore":
            self.mate(others)

    def mate(self, others, but=()):
        """the part this face touches: everything beyond the face when all other interfaces lie on the near side, else the column over its footprint"""
        p, P = self.p, self.p.values()
        far = all(self.s * (ev(o.coord(self.k), P) - ev(self.f, P)) <= 1e-6 for o in others if o is not self)
        if far:
            pts = [[-FAR, -FAR], [FAR, FAR]]
        else:
            a, b = self.span(self.uv[0]), self.span(self.uv[1])
            pts = [[S(self.c[0], a[0]), S(self.c[1], b[0])], [S(self.c[0], a[1]), S(self.c[1], b[1])]]
        p.keep_clear(f"the part that {self.id} touches", {"kind": "box", "ax": self.k, "pts": pts, "w": self.out(0, FAR)},
                     but={*but, *(f"boss_{o.id}" for o in others if o.kind == "boss")})


def bore_d(p, i):
    """finished bore diameter for the stated fit"""
    d = i["d_mm"]
    if i.get("fit") == "clearance":
        # MY CHOICE: 2 % of the diameter, between 0.2 and 1 mm, so a tube or pipe slides in
        v = _f(d + min(1.0, max(0.2, 0.02 * d)))
        p.assume(f"{i['id']}.bore_mm", v, f"clearance on the {d:g} mm shaft or pipe; MY CHOICE 2 %, 0.2 to 1 mm")
        return v
    return d


# ---------------------------------------------------------------- loads -> how thick is thick
def thick(spec, span, width, tmin):
    """upper end for a plate's thickness: 2.5 times what a cantilever of this span and width needs for the loads at a third of yield and, when a deflection limit is given, for stiffness.
    Only sets how far the optimizer may look; the judge decides. Never below 4 x the thinnest wall or 10 mm, never above 0.6 of the span or 60 mm."""
    from ...cad.materials import MATERIALS
    m = MATERIALS.get(spec.get("material") or "6061_T6") or MATERIALS["6061_T6"]
    F = sum(math.hypot(*w["force_n"]) for w in spec.get("loads") or [] if w.get("force_n"))
    M = F * span + sum(math.hypot(*w["moment_nmm"]) for w in spec.get("loads") or [] if w.get("moment_nmm"))
    b = max(width, 5.0)
    t = math.sqrt(6 * M / (b * m["sy"] / 3.0)) if M else 0.0
    dl = (spec.get("limits") or {}).get("max_deflection_mm")
    if dl and M:
        t = max(t, (4 * M * span ** 2 / (m["E"] * 1e3 * b * dl)) ** (1 / 3))
    return max(4 * tmin, 10.0, min(2.5 * t, 0.6 * span, 60.0))


# ---------------------------------------------------------------- family plumbing
def family(name, variants):
    """(match, make) from variants(spec) -> [(id, why, build(Part) -> flat|None)]; it raises No when the interfaces are not this family's"""
    @functools.lru_cache(64)
    def run(js):
        spec = json.loads(js)
        try:
            todo = variants(spec)
        except No as e:
            return [], str(e)
        out, why = [], []
        for id, text, build in todo:
            p = Part(spec, name)
            try:
                flat = build(p)
                out.append(p.finish(id, text, flat))
            except No as e:
                why.append(f"{id}: {e}")
        return out, "; ".join(dict.fromkeys(why))

    def go(spec):
        return run(json.dumps({k: spec.get(k) for k in ("interfaces", "loads", "size_mm", "features", "limits", "stated_dims", "keepouts", "material", "process")}, sort_keys=True))

    def match(spec):
        out, why = go(spec)
        return None if out else why or "nothing to build"

    def make(spec):
        return json.loads(json.dumps(go(spec)[0]))
    return match, make


def process_ok(spec, sheet=False):
    if spec.get("process") == "laser":
        raise No("laser cutting makes flat parts, and these faces do not lie in one flat plate")
    if spec.get("process") == "sheet" and not sheet:
        raise No("sheet metal is one constant thickness with bends, which this shape is not")


def faces(p, spec, kinds=("bolt_pattern", "slot", "pad", "boss", "bore")):
    return [Face(p, i) for i in spec["interfaces"] if i["kind"] in kinds]
