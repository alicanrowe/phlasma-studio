"""What the families angle, channel, block, peg and general share: a part as axis-aligned prisms with expression coordinates, the space it must stay out of, and the check that
decides, before any solid is built, how far each free dimension may go.

A family adds prisms (`box`, `hull`, `poly`, `cyl`) and interface cuts to a `Part`, then `finish()` evaluates them exactly in 2D (shapely profile x interval) at the low, middle and high
corner of the free ranges. It looks for material in a keep-out, a screw head's or driver's space or the mating part, for holes that break into each other, for loose bodies and for a missed overall
size. It pulls a range in until both corners pass, and raises `No(reason)` when no value does. So every candidate's ends are legal shapes, and a refusal names what blocked it."""
import functools
import json
import math

from . import _shared as SH
from ..schema import turn
from ..timber import END, HEAD, SCREWS as WOOD, pocket as wood_pocket
from ._shared import No

AX = "xyz"
UV = {0: (1, 2), 1: (0, 2), 2: (0, 1)}          # face axes of CONTRACT.md by normal axis
FAR = 500.0          # mm, "without end" for the space of a mating part
CLR = 0.5          # mm between a screw head or driver and the next wall. MY CHOICE: ISO 2768-m is +-0.2 on a 6-30 mm size, both sides, rounded up
SHALLOW = 3.175          # mm, the least a wood screw's head is sunk where it gets a counterbore: an eighth of an inch. MY CHOICE
DRIVER = lambda d: _f(3.4 * d + 13)          # mm of free space behind a screw's seat: its head plus the short arm of a hex key. MY CHOICE (34 mm for M6)
MILL_R = 2.0          # mm, the smallest root radius offered on a milled part: what a 4 mm cutter leaves, and the judge asks for depth / 12. MY CHOICE
ARC = 32          # segments per quarter circle in the 2D check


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


def UP(x, step=1.0):
    """x rounded up to a whole number of steps, so that what follows from a screw head or a radius is still a size someone would write on a drawing"""
    if isinstance(x, str):
        return f"({_f(step)} * ceil({x} / {_f(step)} - 1e-06))"
    return _f(step * math.ceil(x / step - 1e-6))


EIGHTH = 3.175          # mm, an eighth of an inch: what an open overall size of a part asked for in inches is rounded up to, as others go to the whole millimetre. OUR CHOICE


def ruler(spec):
    """the step an open overall size is rounded up to"""
    return EIGHTH if spec.get("grid") == "in" else 1.0


def NEXT(x, row):
    """the next size of a list (ascending), as a number or a formula; over the last of them, the size itself"""
    if not isinstance(x, str):
        return next((_f(w) for w in row if w >= x - 1e-3), x)
    return MAX(x, S(*[row[0]], *[K(b - a, f"min(1, max(0, ceil(({x} - {_f(a)}) / 1000 - 1e-06)))") for a, b in zip(row, row[1:])]))


@functools.lru_cache(20000)
def _code(e):
    return compile(e, "expr", "eval")


_FN = {"__builtins__": {}, "min": min, "max": max, "abs": abs, "sqrt": math.sqrt, "ceil": math.ceil}


def ev(x, P):
    return float(eval(_code(x), _FN, P)) if isinstance(x, str) else float(x)          # only strings made by S, K, MAX, MIN and the families reach this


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
    if p.get("clip"):          # (profile axis 0|1, side kept +1|-1, where): what lies beyond is cut away
        i, sd, x = p["clip"]
        x, m, M = ev(x, P), [-2e3, -2e3], [2e3, 2e3]
        (m if sd > 0 else M)[i] = x
        g = g.intersection(box(*m, *M))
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


def _reach_of(p, k):
    return Part._reach(None, p, k)


# ---------------------------------------------------------------- the part
THICK = {"wall_thickness", "wall", "plate_thickness", "thickness", "material_thickness", "sheet_thickness", "leg_thickness", "base_thickness", "flange_thickness"}


class Part:
    def __init__(self, spec, family):
        self.spec, self.family = spec, family
        self.params, self.free, self.walls, self.assumed, self.ifs = {}, {}, [], [], {}
        self.adds, self.cuts, self.blends, self.space, self.ghosts, self.limits = [], [], [], [], [], []
        self.round = None
        self.used_dims, self.used_feats, self.stretch, self.corner_of = set(), set(), {}, []
        self.exact = set()          # axes whose overall size already follows from a stated number, so they are not rounded
        self.lean, self.effort = {}, 1.0          # see run.py: the free values that stay at one end unless nothing holds there, and how dear the shape is to make beside a plain one
        lim = spec.get("limits") or {}
        self.proc = spec.get("process")
        self.process = self.proc
        self.tmin = self.wall = max(SH.MIN_WALL.get(self.proc, 1.5), lim.get("min_wall_mm") or 0.0)          # `wall` is the name _shared's helpers read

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

    def cut(self, feat, prism=None, of=None, web=True, early=False):
        """a cut as its feature json, with the prism it clears for the check; web=False: may run into other cuts (access pockets, openings)"""
        self.cuts.insert(0 if early else len(self.cuts), {"feat": feat, "prism": prism, "of": of, "web": web})

    def keep_clear(self, name, prism, but=()):
        """space no material may enter; `but` names the solids it does not apply to"""
        self.space.append({"name": name, "prism": prism, "but": set(but)})

    def never(self, name, expr):
        """the sizes may not make expr positive (beyond 0.001 mm); `name` says what goes wrong"""
        self.limits.append((name, expr))

    def fillet(self, a, b, r, optional=True):
        # made right after the solids so far: a rib added later lands on the fillet, and there are fewer edges to search
        self.blends.append({"after": len(self.adds), "type": "fillet", "r": r, "edges": {"between": [a, b]}, **({"optional": True} if optional else {})})

    def skirt(self, name, front, up, k, lo, hi, r):
        """the ring a root fillet of radius r covers on a plate whose free side is at `front` (growing along up): checked against screw heads, never built"""
        u, v = UV[k]
        w = [S(front, K(up, 0.05)), S(front, K(up, 0.3))]
        self.ghosts.append({"id": name, "kind": "box", "ax": k, "pts": [[S(lo[0], N(r)), S(lo[1], N(r))], [S(hi[0], r), S(hi[1], r)]], "w": w if up > 0 else w[::-1]})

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
        for name, x in self.limits:
            if ev(x, P) > 1e-3:
                return f"it runs into {name}"
        A = {}
        for p in self.adds:
            s = solid2d(p, P)
            if s is None:
                continue
            if s[3] - s[2] < 0.2 or s[1].area < 0.04 or not s[1].is_valid:
                return f"{p['id']} has no thickness left"
            A[p["id"]] = s
        G = {g["id"]: solid2d(g, P) for g in self.ghosts}
        R = ev(self.round[1], P) if self.round else 0.0
        if R > 0.01:          # a fillet of this radius round the foot of these struts must stay clear of every screw's seat
            for k in self.round[0]:
                if k in A:
                    x, g, lo, hi = A[k]
                    for o in self.space:
                        if o.get("seat") and overlap((x, g.buffer(R, 8), lo - R, hi + R), solid2d(o["seat"], P)):
                            return f"the fillet round {k} runs into {o['name']}"
        for o in self.space:
            s = solid2d(o["prism"], P)
            for k, a in [*A.items(), *(G.items() if "screw head" in o["name"] else ())]:
                if s and k not in o["but"] and overlap(a, s):
                    return f"{k} runs into {o['name']}"
        C = [(c, solid2d(c["prism"], P)) for c in self.cuts if c["prism"] is not None and c["web"]]
        for i, (c, s) in enumerate(C):
            for d, t in C[:i]:
                if c["of"] == d["of"] and s[1].centroid.distance(t[1].centroid) < 1e-6:          # a screw hole and its own pocket
                    continue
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
            for _ in range(12):          # together: find a smallest set of dimensions that clash and let those give way equally
                if not bad(end):
                    break
                core = [k for k in names if end[k] != base[k]]
                for k in list(core):
                    rest = [j for j in core if j != k]
                    if bad({**base, **{j: end[j] for j in rest}}):
                        core = rest
                x = limit(base, {**base, **{j: end[j] for j in core}})
                end.update({j: x[j] for j in core})
            else:
                end = limit(base, end)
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
        """an exact or minimum overall size moves the edge of the solid the family named in `stretch`. An overall size the request leaves open is rounded up to a whole millimetre the same way"""
        size = self.spec.get("size_mm") or {}
        for a, c in size.items():
            if AX.index(a) in self.stretch and ("eq" in c or "min" in c):
                self._set_size(a, c)
        for k in self.stretch:
            c = size.get(AX[k], {})
            if "eq" in c or k in self.exact:
                continue
            own = [self._reach(p, k) for p in self.adds if p["id"] in self.stretch[k][1]]
            v = UP(S(MAX(*[r[1] for r in own]), N(MIN(*[r[0] for r in own]))), ruler(self.spec))
            self._set_size(AX[k], {"round": MIN(v, c["max"]) if "max" in c else v})

    def _set_size(self, a, c):
        k = AX.index(a)
        v, (mode, ids) = c.get("eq", c.get("min", c.get("round"))), self.stretch[k]
        mine = [p for p in self.adds if p["id"] in ids]
        rest = [self._reach(p, k) for p in self.adds if p["id"] not in ids]
        own = [self._reach(p, k) for p in mine]
        lo, hi = MIN(*[r[0] for r in rest + own]), MAX(*[r[1] for r in rest + own])
        if "round" in c:
            lo, hi = MIN(*[r[0] for r in own]), MAX(*[r[1] for r in own])
        if mode == "both":
            mid = K(0.5, S(MIN(*[r[0] for r in own]), MAX(*[r[1] for r in own])))
            new = S(mid, K(-0.5, v)), S(mid, K(0.5, v))
        else:
            new = (None, S(lo, v)) if mode == "hi" else (S(hi, N(v)), None)
        own_lo, own_hi = MIN(*[r[0] for r in own]), MAX(*[r[1] for r in own])
        for p in mine:
            i = None if k == p["ax"] else UV[p["ax"]].index(k)
            cell = (lambda e: p["w"][e]) if i is None else (lambda e: p["pts"][e][i])
            for e, x in enumerate(new):
                if x is None or p["kind"] != "box":
                    continue
                if "eq" in c:
                    bound = (own_lo, own_hi)[e]
                    self.never(f"its stated size of {v:g} mm along {a}: what sits on it needs more", self._spill(k, e, x, bound))
                    x = x if p["id"] in ids else cell(e)
                else:
                    x = (MIN, MAX)[e](cell(e), x)
                if i is None:
                    p["w"][e] = x
                else:
                    p["pts"][e][i] = x

    @staticmethod
    def _spill(k, e, edge, need):
        """how far `need` lies beyond `edge`: then the stated size cuts into what the face must carry"""
        return S(need, N(edge)) if e else S(edge, N(need))

    def _reach(self, p, k):
        """a prism's extent along axis k as expressions"""
        if k == p["ax"]:
            return p["w"]
        i = UV[p["ax"]].index(k)
        if p["kind"] in ("box", "poly"):
            c = [r[i] for r in p["pts"]]
            return MIN(*c), MAX(*c)
        lo, hi = MIN(*[S(r[i], K(-0.5, r[2])) for r in p["pts"]]), MAX(*[S(r[i], K(0.5, r[2])) for r in p["pts"]])
        if p.get("clip") and p["clip"][0] == i:
            lo, hi = (MAX(lo, p["clip"][2]), hi) if p["clip"][1] > 0 else (lo, MIN(hi, p["clip"][2]))
        return lo, hi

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
                self.blends.append({"after": len(self.adds), "type": "chamfer" if kind == "chamfer" else "fillet", "r": v, "edges": {"parallel": AX[k], "of": id}})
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
        if not self.lean and len([k for k in self.free if not k.startswith("e_")]) > 0:          # how far a part goes past what it carries stays at the least, unless nothing holds there
            self.lean = {k: 0.0 for k in self.free if k.startswith("e_")}
        feats = []
        for n in range(len(self.adds) + 1):
            feats += [{"id": f"blend{i}", **{k: v for k, v in b.items() if k != "after"}} for i, b in enumerate(self.blends) if b["after"] == n]
            for p in self.adds[n:n + 1]:
                feats.append({"id": p["id"], **_json(p), **({"allow_overlap": True} if feats else {}), **({"skip_if": p["skip"]} if p.get("skip") is not None else {})})
                if p.get("clip"):
                    i, sd, x = p["clip"]
                    lo, hi = [-FAR] * 3, [2 * FAR] * 3
                    a = UV[p["ax"]][i]
                    lo[a], hi[a] = (S(x, -FAR), FAR) if sd > 0 else (x, FAR)
                    feats.append({"id": p["id"] + "_clip", "type": "box", "mode": "cut", "min": lo, "size": hi})
        feats += [{"id": f"cut{i}", **c["feat"]} for i, c in enumerate(self.cuts) if c["feat"]]
        if getattr(self, "verify", False):          # material is milled away from a body, which the 2D check does not follow: build it
            from ...cad.features import build
            for e in (0, 0.5, 1):
                P = {k: round(v["low"] + e * (v["high"] - v["low"])) if isinstance(v, dict) else v[0] + e * (v[1] - v[0]) for k, v in self.free.items()}
                got = build({"params": self.params, "features": feats}, P, fast=True)
                if not got["ok"]:
                    raise No(f"what is left after the clearances are cut away is not one sound body ({got['error']})")
        return {"id": id, "family": self.family, "why": why, "design": {"params": self.params, "features": feats}, "free": self.free, "interfaces": self.ifs,
                "walls": [w for w in self.walls if w in self.params], "flat": flat, "assumed": self.assumed,
                **({"lean": {k: e for k, e in self.lean.items() if k in self.free}} if self.lean else {}), **({"effort": self.effort} if self.effort != 1.0 else {})}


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
        self.blind = i.get("depth_mm")
        if k == "bolt_pattern":
            self._holes()
        elif k == "slot":
            self.d = i["w_mm"]
            if i["l_mm"] is None:
                self.fill["l_mm"] = _f(3 * self.d)          # as plate.py
                p.assume(f"{self.id}.l_mm", self.fill["l_mm"], "MY CHOICE: slot length not stated, three widths")
            L = self.fill.get("l_mm") or i["l_mm"]
            if int(i.get("count") or 1) > 1:
                raise No(f"it places one slot per interface, and {self.id} has {i['count']}")
            cs = turn(i["along"])
            self.pts = [tuple(_f(sg * q * (L - self.d) / 2) if q else 0.0 for q in cs) for sg in (-1, 1)] if L > self.d else [(0.0, 0.0)]
            self.need = SH.edge_min(self.d, None, p.tmin)
            self.head = 2 * self.d if self.role != "free" else 0.0          # a washer over a slot is about twice its width. MY CHOICE
        elif k == "bore":
            self.d = SH.hole_dia(i, p)[0]
            if i.get("fit") == "clearance":          # MY CHOICE: 2 % of the diameter, between 0.2 and 1 mm, so a tube or shaft slides in
                self.d = self.fill["bore_mm"] = _f(self.d + min(1.0, max(0.2, 0.02 * self.d)))
                p.assume(f"{self.id}.bore_mm", self.d, f"clearance on the {i['d_mm']:g} mm shaft or pipe; MY CHOICE 2 %, 0.2 to 1 mm")
            self.need = UP(self.d / 2 + max(3.0, 0.15 * self.d), 0.5)          # MY CHOICE ring around a bore in a plate: 15 % of the bore, at least 3 mm
            self.tneed = i.get("min_length_mm") or 0.0
            self.head = self.d if self.role != "free" else 0.0
        elif k == "boss":
            self.d, self.L = i["d_mm"], i["length_mm"]
            self.need = self.d / 2 + 1.0          # a 1 mm shoulder around it. MY CHOICE
        elif k == "pad":
            self._pad()
        elif k == "window":
            self.d, self.half, self.need = None, [i["w_mm"] / 2, i["h_mm"] / 2], max(3.0, 2 * p.tmin)          # MY CHOICE: 3 mm of frame at the least
        else:
            raise No(f"it cannot make the {k} {self.id}")

    def _holes(self):
        i, p = self.i, self.p
        self.d, sc = SH.hole_dia(i, p)
        self.tap = i["hole"] == "tapped"
        self.pts = [tuple(q) for q in SH.points(i, p)]
        self.fill.update(d_mm=self.d, points=[list(q) for q in self.pts], screw=sc or i.get("screw"))
        under = i.get("wood_screw") if i.get("counterbored") else None          # a wood screw in a thick back: its counterbore is as deep as its length asks for, so it follows the thickness (make)
        D, self.under = wood_pocket(p.spec, under) if under else (0.0, None)
        sunk, D, h = ({"cbore": {"d": D, "depth": 0.0}}, D, 0.0) if under else SH.head_of(i, self.d, sc, p)
        self.sunk = {k: v for k, v in sunk.items() if v}
        row = SH.SCREWS.get(sc)
        self.head = 0.0 if self.tap or self.role == "free" else _f(max(row["washer"] if row else 1.8 * self.d, D) + 2 * CLR)
        self.tneed = h + max(p.tmin, 0.3 * self.d) if self.sunk else row["d"] if self.tap and row else 0.0          # tapped: one diameter of thread, MY CHOICE; the judge holds the strength row
        if self.blind:
            self.tneed = self.blind + p.tmin
        self.need = max(SH.edge_min(self.d, sc, p.tmin), self.head / 2, D / 2 + p.tmin if D else 0.0)
        if i.get("wood_screw"):          # a wood screw near the end of a board splits it
            self.head, self.need = _f(HEAD * WOOD[i["wood_screw"]] + 2 * CLR), UP(END * WOOD[i["wood_screw"]], 0.5)
        self.hard = max(self.d, D) / 2 + p.tmin          # the least that leaves a wall: used along an axis whose stated size is too tight for the usual distance (the judge holds the edge rule)

    def _pad(self):
        i, p = self.i, self.p
        self.d, self.need = None, 0.0
        if i.get("d_mm"):
            self.half = [i["d_mm"] / 2] * 2
            return
        for j, (key, a) in enumerate(zip(("w_mm", "h_mm"), self.uv)):
            v = i.get(key)
            self.half[j] = v / 2 if v else 10.0
            if v is None:
                c = (p.spec.get("size_mm") or {}).get(AX[a], {})
                self.patch(a, min([10.0] + [x / 2 for x in (c.get("eq"), c.get("max")) if x]))

    def patch(self, a, half):
        """size a pad the request leaves open along axis a to what fits; under 2 mm it stays open and the load acts on the spot itself"""
        j = self.uv.index(a)
        key = ("w_mm", "h_mm")[j]
        if self.kind != "pad" or self.i.get(key) or self.i.get("d_mm"):
            return
        self.half[j] = half = _f(half) if half >= 2.0 else 0.0
        self.p.assumed = [x for x in self.p.assumed if x["key"] != f"{self.id}.{key}"]
        self.fill.pop(key, None)
        if half:
            self.fill[key] = 2 * half
        self.p.assume(f"{self.id}.{key}", 2 * half or None, "size of the loaded or touching face not stated; MY CHOICE 20 mm, less where the part ends" if half else "the load acts at the very end of the part, so no face is laid out around it")

    def span(self, a, need=True):
        """reach of the interface along global axis a, relative to its centre: (lo, hi), with the edge distance"""
        j = self.uv.index(a)
        n = self.need if need else 0.0
        c = (self.p.spec.get("size_mm") or {}).get(AX[a], {})
        v = c.get("eq") or c.get("max")
        if n and v and hasattr(self, "hard") and max(q[j] for q in self.pts) - min(q[j] for q in self.pts) + 2 * n > v:
            n = self.hard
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

    def make(self, t, mate=True, others=(), head_len=None, depth=None, pocket=None, face=None):
        """cut the interface through its plate of thickness t, and reserve the space of screws, drivers and the mating part. `face(point, r)`: the thickness where the back is a slope, at the thin side of a round of radius r, so that every head gets a flat seat"""
        p, i = self.p, self.i
        p.register(i, self.at(), **self.fill)
        skin = self.blind or (depth if depth is not None else t)
        if self.kind in ("bolt_pattern", "bore"):
            for j, q in enumerate(self.pts):
                c2 = self._on(q, 0)
                pr = {"kind": "cyl", "ax": self.k, "pts": [[c2[self.uv[0]], c2[self.uv[1]], self.d]], "w": self.out(N(skin), 0)}
                if self.tap or self.blind:          # from the contact face
                    f = {"type": "hole_at", "at": self._on(q, self.f), "axis": self._dir(-self.s), "d": self.d, "depth": skin}
                else:          # drilled from the back, where the head sits; 1 mm past the face
                    f = {"type": "hole_at", "at": self._on(q, S(self.f, K(-self.s, t))), "axis": self._dir(self.s), "d": self.d, "depth": S(t, 1.0)}
                    f.update(getattr(self, "sunk", {}))
                    if getattr(self, "under", None):
                        left = S(t, -self.under)
                        if face:          # a head sunk only as deep as the screw's length asks would stand on the slope
                            thin = S(t, N(face(self._on(q, 0), f["cbore"]["d"] / 2)), SHALLOW)
                            left = f"max({left}, {thin})" if isinstance(left, str) or isinstance(thin, str) else max(left, thin)
                        f["cbore"] = {"d": f["cbore"]["d"], "depth": f"max({SHALLOW}, {left})" if isinstance(left, str) else max(SHALLOW, left)}
                p.cut(f, pr, self.id)
                if pocket is not None and self.head and not self.blind:          # the head goes down an open pocket, from the part's far side to its seat
                    f["at"], w = self._on(q, S(self.f, K(-self.s, pocket))), self.out(N(pocket), N(t))
                    f["depth"], f["cbore"] = S(pocket, 1.0), {"d": self.head, "depth": S(pocket, N(t))}
                    if f.pop("csk", None):
                        raise No(f"{self.id} is countersunk, and its seat lies at the bottom of a pocket")
                    p.cut(None, {"kind": "cyl", "ax": self.k, "pts": [[c2[self.uv[0]], c2[self.uv[1]], self.head]], "w": w}, self.id)
                elif self.head and not self.blind:
                    L = head_len or DRIVER(self.d)
                    p.keep_clear(f"the {'screw head and driver' if self.kind == 'bolt_pattern' else 'shaft'} at {self.id}",
                                 {"kind": "cyl", "ax": self.k, "pts": [[c2[self.uv[0]], c2[self.uv[1]], self.head]], "w": self.out(S(N(t), N(L)), N(t))})
                    p.space[-1]["seat"] = {**p.space[-1]["prism"], "w": self.out(S(N(t), -0.3), S(N(t), -0.02))}
        elif self.kind == "slot":
            c = [[S(self.c[0], q[0]), S(self.c[1], q[1]), self.d] for q in self.pts]
            w = self.out(S(N(t), -1.0), 1.0)
            pr = {"kind": "hull", "ax": self.k, "pts": c, "w": w}
            p.cut({**_json(pr), "mode": "cut"}, {**pr, "w": self.out(N(t), 0)}, self.id)
            if self.head:
                p.keep_clear(f"the screw head and driver at {self.id}", {"kind": "hull", "ax": self.k, "pts": [[*c_[:2], self.head] for c_ in c], "w": self.out(S(N(t), N(DRIVER(self.d))), N(t))})
        elif self.kind == "window":
            pts = [[S(c, -h) for c, h in zip(self.c, self.half)], [S(c, h) for c, h in zip(self.c, self.half)]]
            pr = {"kind": "box", "ax": self.k, "pts": pts, "w": self.out(S(N(t), -1.0), 1.0)}
            q = _json(pr)
            p.cut({**q, "mode": "cut"}, {**pr, "w": self.out(N(t), 0)}, self.id)
        elif self.kind == "boss":
            c = self._on((0, 0), 0)
            p.cyl(f"boss_{self.id}", self.k, c, self.d, self.out(K(-0.5, t), self.L))
            # what sits on it is taken as twice its diameter. MY CHOICE
            p.keep_clear(f"the part that sits on {self.id}", {"kind": "cyl", "ax": self.k, "pts": [[c[self.uv[0]], c[self.uv[1]], 2 * self.d]], "w": self.out(0, self.L)}, but=(f"boss_{self.id}",))
            return
        if mate and self.role != "free" and self.kind not in ("bore", "window"):
            self.mate(others)

    def mate(self, others, but=()):
        """the part this face touches: everything beyond the face when all other interfaces lie on the near side, else the column over its footprint"""
        p, P = self.p, self.p.values()
        reach = lambda o: max(self.s * x for x in o.span(self.k, need=False)) if o.k != self.k else 0.0
        far = all(self.s * (ev(o.coord(self.k), P) - ev(self.f, P)) + reach(o) <= 1e-6 for o in others if o is not self)
        if far:
            pts = [[-FAR, -FAR], [FAR, FAR]]
        else:
            a, b = self.span(self.uv[0]), self.span(self.uv[1])
            pts = [[S(self.c[0], a[0]), S(self.c[1], b[0])], [S(self.c[0], a[1]), S(self.c[1], b[1])]]
        p.keep_clear(f"the part that {self.id} touches", {"kind": "box", "ax": self.k, "pts": pts, "w": self.out(0, FAR)},
                     but={*but, *(f"boss_{o.id}" for o in others if o.kind == "boss")})


# ---------------------------------------------------------------- bent sheet
SHEET_T = 6.0          # mm: about the thickest plate a job shop bends. MY CHOICE
BAR_T = {"A36": 12.0}          # mm: flat bar and plate bent cold past that, for a load no sheet holds. The thickest on the A36 list in cad/buildable_rules.json; the AISI bending table that judge.BAR_BEND reads goes on to 3/4 in


# widths flat bar half an inch thick is sold in, mm: themetalstore.co.uk/products/3-metre-lengths-12mm-flat-bar, and for a part in inches A36 flats 1/2 in thick, Alro Metals Guide, page 1-18 (both read 2 Jan 2027)
BAR_W = (25, 30, 40, 50, 60, 65, 70, 75, 80, 90, 100, 130, 150)
BAR_W_IN = tuple(25.4 * x for x in (0.75, 1, 1.25, 1.5, 1.75, 2, 2.25, 2.5, 2.75, 3, 3.25, 3.5, 3.75, 4, 4.5, 5, 5.5, 6))


def bar(spec):
    """True when a bracket in this metal is bent from flat bar: a hand sum says that no sheet a shop bends will do"""
    return spec.get("material") in BAR_T and spec.get("process") == "sheet" and too_thin(spec, spec["material"], SHEET_T)


def too_thin(s, key, t):
    """True when a hand sum says that metal this thick will not do: with one screw above the other the upper one is pulled by the load's moment over their distance, and the metal bends round its washer by
    6 T / t^2 or more (the final check of two such brackets read 6.1 and 8.4 with M5 and M8 washers on 4.75 mm aluminium, 2 Jan 2027). Only chooses what to look for first"""
    from ..matdb import MATERIALS as tab
    i = next((i for i in s.get("interfaces") or [] if i.get("role") == "fixed" and i.get("kind") == "bolt_pattern"), None)
    f = (s.get("loads") or [{}])[0].get("force_n") if len(s.get("loads") or []) == 1 else None
    on = f and next((x for x in s["interfaces"] if x["id"] == s["loads"][0]["on"]), None)
    if not (i and on and i.get("layout") == "line" and i.get("dy") and not i.get("dx") and (i.get("count") or 0) > 1):
        return False
    k = "xyz".index(i["normal"][1])
    at = (on.get("at") or [None] * 3)[k]
    if not isinstance(at, (int, float)):
        return False
    return 6 * math.hypot(*(x for n, x in enumerate(f) if n != k)) * abs(at) / (i["dy"] * (i["count"] - 1)) / t ** 2 > tab[key]["sy"] / ((s.get("limits") or {}).get("min_safety_factor") or tab[key]["sf"])


def bend_least(spec):
    """least inside bend radius over thickness, from the judge's table so that both read one number"""
    from ..judge import BAR_BEND, BEND_T
    return max(BEND_T.get(spec.get("material"), (1.0,))[0], BAR_BEND[0] if bar(spec) else 0.0)


def sheet_r(p, t, ids):
    """the inside bend radius of a sheet part of thickness t"""
    low = bend_least(p.spec)
    got = p.dim({"fillet_r", "fillet", "inside_radius", "bend_radius"}, ids)
    if got and got[1] == "eq":
        if t not in p.free and got[0] < low * p.params[t] - 1e-9:
            raise No(f"a {got[0]:g} mm inside bend radius cracks {p.params[t]:g} mm sheet; it takes at least {low:g} times the thickness")
        if t in p.free:
            p.free[t][1] = min(p.free[t][1], got[0] / low)
        p.params["r"] = got[0]
        return "r"
    k = p.var("bend", low, low + 2.0)
    return p.let("r", f"{k} * {t}")


def bend(p, a, b, lo, hi, w, t, r):
    """round the corner where plates a and b meet, r inside and r + t outside. lo, hi = the t x t corner they share"""
    id = f"bend_{a}_{b}"
    p.box(id, lo, hi)
    p.fillet(a, b, r, optional=False)
    p.blends.append({"after": len(p.adds), "type": "fillet", "r": S(r, t), "edges": {"parallel": AX[w], "of": id}})


def hole_to_bend(p, f, a, face, t, r):
    """holes keep 2.5 t + r between their edge and the centre of the bend (the judge's sheet rule); `face` = outer face of the plate the bend turns into, along axis a"""
    for q in f.pts if f.d and f.kind in ("bolt_pattern", "bore", "slot") else ():
        y = S(f.coord(a), q[f.uv.index(a)])
        d = S(y, N(face)) if p.now(y) > p.now(face) else S(face, N(y))
        p.never(f"the bend beside the holes of {f.id}", S(K(3.5, t), K(2, r), f.d / 2, N(d), -1e-3))


# ---------------------------------------------------------------- loads -> how thick is thick
def thick(spec, span, width, tmin):
    """upper end for a plate's thickness: 2.5 times what a cantilever of this span and width needs for the loads at a third of yield and, when a deflection limit is given, for stiffness.
    Only sets how far the optimizer may look; the judge decides. Never below 4 x the thinnest wall or 10 mm, never above 0.6 of the span or 60 mm."""
    from ..matdb import MATERIALS
    m = MATERIALS.get(spec.get("material") or "6061_T6") or MATERIALS["6061_T6"]
    F = sum(math.hypot(*w["force_n"]) for w in spec.get("loads") or [] if w.get("force_n"))
    M = F * span + sum(math.hypot(*w["moment_nmm"]) for w in spec.get("loads") or [] if w.get("moment_nmm"))
    b = max(width, 5.0)
    t = math.sqrt(6 * M / (b * m["sy"] / 3.0)) if M else 0.0
    dl = (spec.get("limits") or {}).get("max_deflection_mm")
    if dl and M:
        t = max(t, (4 * M * span ** 2 / (m["E"] * b * dl)) ** (1 / 3))
    return max(4 * tmin, 10.0, min(2.5 * t, 0.6 * span, 60.0))


# ---------------------------------------------------------------- family plumbing
SLIVER = 0.15          # mm. MY CHOICE: no feature here has an edge this short on purpose, and one of 0.01 mm has kept the mesher busy for minutes


def _no_slivers(c):
    """the ranges end where something just touches something else, which can leave an edge of a few microns there: move such an end (and, for the middle, the upper end) 4 % further in, up to
    four times. When that does not get rid of it the range stays as it was"""
    from ...cad.features import build
    free, D = c["free"], c["design"]
    at = lambda e: {k: v[0] + e * (v[1] - v[0]) if isinstance(v, list) else round(v["low"] + e * (v["high"] - v["low"])) for k, v in free.items()}
    for e in (0, 1, 0.5):
        was, last = dict(free), 0.0
        for _ in range(5):
            got = build(D, at(e), fast=True)
            short = min(x.length for x in got["solid"].edges()) if got["ok"] else SLIVER
            if short >= SLIVER:
                break
            if short < 1.3 * last:          # moving in does not open it up
                free.update(was)
                break
            last = short
            for k, v in free.items():
                if isinstance(v, list):
                    d = 0.04 * (v[1] - v[0])
                    free[k] = [_f(v[0] + d), v[1]] if e == 0 else [v[0], _f(v[1] - d)]
        else:
            free.update(was)
    for k, v in free.items():
        if isinstance(v, list):
            D["params"][k] = min(max(D["params"][k], v[0]), v[1])
    return c


def family(name, variants):
    """(match, make) from variants(spec) -> [(id, why, build(Part) -> flat|None)]; it raises No when the interfaces are not this family's"""
    @functools.lru_cache(64)
    def run(js):
        spec = json.loads(js)
        try:
            todo = variants(spec)
        except No as e:
            return [], str(e)
        out, why, seen = [], {}, set()
        for id, text, *builds in [(i, t, *(b if isinstance(b, tuple) else (b,))) for i, t, b in todo]:          # several ways to build one shape: the first that can be made
            try:
                for n, build in enumerate(builds, 1):
                    p = Part(spec, name)
                    try:
                        c = p.finish(id, text, build(p))
                        break
                    except No as e:
                        first = e if n == 1 else first
                        if n == len(builds):
                            raise first from None
                key = json.dumps(c["design"], sort_keys=True)
                if key not in seen:          # two variants can come out the same
                    out.append(c)
                seen.add(key)
            except No as e:
                why.setdefault(str(e), []).append(id)
        return out, "; ".join(f"{', '.join(v)}: {k}" for k, v in why.items())

    def go(spec):
        return run(json.dumps({k: spec.get(k) for k in ("interfaces", "loads", "size_mm", "features", "limits", "stated_dims", "keepouts", "material", "process", "grain", "grid")} | {"assumed": [a for a in spec.get("assumed") or [] if isinstance(a, dict) and str(a.get("key")).startswith("context.")]}, sort_keys=True))

    def match(spec):
        out, why = go(spec)
        return None if out else why or "nothing to build"

    @functools.lru_cache(64)
    def tidy(js):
        return json.dumps([_no_slivers(c) for c in json.loads(js)])

    def make(spec):
        return json.loads(tidy(json.dumps(go(spec)[0])))
    return match, make


ARM = {"arm_length", "leg_length", "reach", "projection", "overhang"}


def arm_end(p, load, a, pa):
    """the stated arm length, measured from the mounting face at pa along axis a -> the length the arm's end must be at, or None when nothing is stated or a load point already sits there"""
    got = p.dim(ARM, [f.id for f in load])
    c = (p.spec.get("size_mm") or {}).get(AX[a], {})
    at = [abs(f.coord(a) - pa) for f in load if f.coord(a) is not None]
    lim = [x for x in (c.get("eq"), c.get("max")) if x]
    if got and got[1] != "min":
        if any(abs(x - got[0]) < 1e-6 for x in at) and not lim and got[1] == "eq":
            return None          # the load is that far out: that is the arm length
        lim.append(got[0])
    for f in load:
        if lim and f.coord(a) is not None:
            f.patch(a, min(f.half[f.uv.index(a)], min(lim) - abs(f.coord(a) - pa)))
    return got


def process_ok(spec, sheet=False):
    if spec.get("process") == "laser":
        raise No("laser cutting makes flat parts, and these faces do not lie in one flat plate")
    if spec.get("process") == "sheet" and not sheet:
        raise No("sheet metal is one constant thickness with bends, which this shape is not")


def faces(p, spec, kinds=("bolt_pattern", "slot", "pad", "boss", "bore", "window")):
    return [Face(p, i) for i in spec["interfaces"] if i["kind"] in kinds]


def stated_feature(p, kind, name, ids, keep_if_null=False):
    """pin the parameter `name` to a stated feature of this kind; True when the request states a size for it"""
    got = False
    for n, f in enumerate(p.spec.get("features") or []):
        if f["kind"] != kind or not (f.get("of") is None or f["of"] in ids):
            continue
        if f.get("value_mm"):
            p.free.pop(name, None)
            p.params[name] = f["value_mm"]
            got = True
        elif kind != "fillet" and not keep_if_null:
            continue
        p.used_feats.add(n)
    return got or name in p.params and name not in p.free


def through(p, f):
    """a bore as one cut along its whole axis: whatever it holds passes the entire part"""
    at = [0, 0, 0]
    at[f.k], at[f.uv[0]], at[f.uv[1]] = S(f.f, -FAR), *f.c
    p.cut({"type": "cylinder", "mode": "cut", "base": at, "axis": "+" + AX[f.k], "d": f.d, "length": 2 * FAR}, {"kind": "cyl", "ax": f.k, "pts": [[*f.c, f.d]], "w": [S(f.f, -FAR), S(f.f, FAR)]}, f.id)
