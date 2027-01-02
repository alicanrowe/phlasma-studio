"""Part / Seam / Garment: the shared contract of every garment part generator.

Frame (the same one the drape job uses, mm): y up; x is the distance round the body from centre back (0) to centre front
(`cf`, 570 by default), so a body piece of the wearer's LEFT side has x >= 0. A point past centre front has x > cf.
Generators draw the left side; `Part.mirrored()` gives the right side (x negated, edge order and directions kept, which is
what the drape job expects).

An outline is an ordered list of named edges. Each edge is a polyline (n, 2); it ends where the next one starts, and the
loop is counter-clockwise for a left part. Edge i is line i of the drape job, so seams can name edges and need no indices.
"""
from __future__ import annotations

import copy
import dataclasses
import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

JOIN_TOL = 1e-3      # mm, edge end to next edge start
MITRE_LIMIT = 2.5    # allowance corner length / allowance


# ---------------------------------------------------------------- parameters
def par(default, lo, hi, src, unit="mm"):
    """A tunable dataclass field. `src` says where the number comes from: 'chart', 'photo' or 'assumed', plus a note."""
    if not lo <= default <= hi:
        raise ValueError(f"default {default} outside [{lo}, {hi}]")
    if src.split(":")[0].split()[0] not in ("chart", "photo", "assumed"):
        raise ValueError("src must start with chart, photo or assumed")
    return field(default=default, metadata=dict(lo=lo, hi=hi, src=src, unit=unit))


def bounds(params):
    """{field: (lo, hi)} for the numeric fields declared with par(); what an optimiser may move."""
    return {f.name: (f.metadata["lo"], f.metadata["hi"]) for f in dataclasses.fields(params) if "lo" in f.metadata}


def describe(params):
    """[{name, value, lo, hi, unit, src}] for a report."""
    return [dict(name=f.name, value=getattr(params, f.name), **f.metadata) for f in dataclasses.fields(params) if "lo" in f.metadata]


# ---------------------------------------------------------------- curves
def bezier(p0, p1, p2, p3, n=24):
    t = np.linspace(0.0, 1.0, n)[:, None]
    p0, p1, p2, p3 = (np.asarray(p, float) for p in (p0, p1, p2, p3))
    return (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * p3


def polyline(*pts, step=20.0):
    """Straight runs through pts, resampled so no segment is longer than `step`."""
    out = [np.asarray(pts[0], float)]
    for a, b in zip(pts[:-1], pts[1:]):
        a, b = np.asarray(a, float), np.asarray(b, float)
        n = max(1, math.ceil(np.linalg.norm(b - a) / step))
        out += [a + (b - a) * k / n for k in range(1, n + 1)]
    return np.array(out)


def arclen(P):
    return np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(np.asarray(P, float), axis=0), axis=1))]


def length(P):
    return float(arclen(P)[-1])


def at(P, f):
    """Point at arc-length fraction f."""
    P = np.asarray(P, float)
    d = arclen(P)
    s = np.clip(f, 0.0, 1.0) * d[-1]
    return np.array([np.interp(s, d, P[:, 0]), np.interp(s, d, P[:, 1])])


def sub(P, f0, f1):
    """Part of a polyline between two arc-length fractions, in the direction f0 -> f1."""
    P = np.asarray(P, float)
    lo, hi = min(f0, f1), max(f0, f1)
    f = arclen(P) / length(P)
    Q = np.vstack([at(P, lo), P[(f > lo + 1e-9) & (f < hi - 1e-9)], at(P, hi)])
    return Q if f1 >= f0 else Q[::-1]


# ---------------------------------------------------------------- data
@dataclass
class Notch:
    edge: str
    frac: float           # arc-length fraction along the edge
    label: str = ""


@dataclass
class Line:
    """Something drawn inside a part: kind = stitch | zip | roll | placement | slit."""
    name: str
    kind: str
    pts: np.ndarray
    pull: str = ""        # zip only: 'start' or 'end', where the slider rests
    width: float = 0.0    # zip: visible opening; stitch: distance between the two rows (0 = one row)


@dataclass
class Point:
    """A hardware point (snap, rivet, buckle), centre in part coordinates."""
    name: str
    kind: str
    xy: tuple
    dia: float = 0.0


@dataclass
class Part:
    name: str                                     # unique, ends in _L / _R for paired parts
    base: str                                     # placement class of the drape job: front_main, back, sleeve, sleeve_under, collar, collar_fall, lapel, pocket, epaulette
    edges: dict                                   # name -> polyline, in outline order
    side: str = "L"
    allowance: dict = field(default_factory=dict)  # edge -> mm; '*' is the default for edges not listed
    notches: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    points: list = field(default_factory=list)
    grain: tuple = (0.0, 1.0)                     # unit direction of the grain in part coordinates
    layer: int = 0                                # 0 body, 1 patch on the body, 2 patch on a patch
    spec: dict = field(default_factory=dict)      # extra keys copied into the drape job pattern (fold, glue_to, stiff, overlap_ramp_mm ...)
    note: str = ""

    def __post_init__(self):
        self.edges = {k: np.asarray(v, float) for k, v in self.edges.items()}

    # geometry
    def outline(self):
        return np.vstack([e[:-1] for e in self.edges.values()])

    def polygon(self):
        return Polygon(self.outline())

    def length(self, edge):
        return length(self.edges[edge])

    def at(self, edge, f):
        return at(self.edges[edge], f)

    def edge_index(self, edge):
        return list(self.edges).index(edge)

    def sa(self, edge):
        return float(self.allowance.get(edge, self.allowance.get("*", 0.0)))

    def mirrored(self, name=None):
        """The other side: x negated everywhere, edge order and directions kept."""
        q = copy.deepcopy(self)
        m = np.array([-1.0, 1.0])
        q.side = {"L": "R", "R": "L"}.get(self.side, self.side)
        q.name = name or (self.name[:-1] + q.side if self.name.endswith(("_L", "_R")) else self.name + "_" + q.side)
        q.edges = {k: v * m for k, v in self.edges.items()}
        for l in q.lines:
            l.pts = np.asarray(l.pts, float) * m
        for p in q.points:
            p.xy = (-p.xy[0], p.xy[1])
        q.grain = (-self.grain[0], self.grain[1])
        if "fold" in q.spec:
            q.spec["fold"] = [[-a, b] for a, b in q.spec["fold"]]
        if "glue_to" in q.spec:
            q.spec["glue_to"] = [g[:-1] + q.side if g.endswith(("_L", "_R")) else g for g in q.spec["glue_to"]]
        for a in q.spec.get("glue_at", []):
            a["p"] = [-a["p"][0], a["p"][1]]
            a["pull"] = [-a["pull"][0], a["pull"][1]]
        return q

    def _ccw(self):
        return self.polygon().exterior.is_ccw

    def cut_polygon(self):
        """Outline plus the per-edge seam allowance, mitred at the corners (limited)."""
        sgn = 1.0 if self._ccw() else -1.0
        names = list(self.edges)
        geo = [self.polygon()]
        for k in names:
            a = self.sa(k)
            if a > 0:
                E = self.edges[k]
                for p, q in zip(E[:-1], E[1:]):
                    n = sgn * np.array([(q - p)[1], -(q - p)[0]]) / np.linalg.norm(q - p) * a
                    geo.append(Polygon([p, q, q + n, p + n]))
                P = E[1:-1]                                    # fans on the outside of a convex curve
                geo += [Polygon(_fan(E[i], E[i + 1], E[i + 2], a, a, sgn)) for i in range(len(P)) if _convex(E[i], E[i + 1], E[i + 2], sgn)]
        for i, k in enumerate(names):
            k2 = names[(i + 1) % len(names)]
            a, b = self.sa(k), self.sa(k2)
            p, c, q = self.edges[k][-2], self.edges[k][-1], self.edges[k2][1]
            if a > 0 and b > 0 and _convex(p, c, q, sgn):
                geo.append(Polygon(_fan(p, c, q, a, b, sgn)))
        u = unary_union([g for g in geo if g.is_valid and g.area > 1e-9]).buffer(1e-4).buffer(-1e-4)
        return Polygon(u.exterior) if u.geom_type == "Polygon" else u

    # checks
    def problems(self, min_width=0.0):
        """List of reasons this part is not a clean outline; empty when it is."""
        out = []
        names = list(self.edges)
        for i, k in enumerate(names):
            e, nx = self.edges[k], self.edges[names[(i + 1) % len(names)]]
            if not np.isfinite(e).all():
                out.append(f"{k}: not finite")
                continue
            if len(e) < 2 or np.linalg.norm(np.diff(e, axis=0), axis=1).min() < 1e-6:
                out.append(f"{k}: repeated point")
            if np.linalg.norm(e[-1] - nx[0]) > JOIN_TOL:
                out.append(f"{k}: does not end where the next edge starts")
        if out:
            return out
        P = self.polygon()
        if not P.is_valid:
            return ["outline crosses itself"]
        if P.exterior.is_ccw != (self.side != "R"):
            out.append("wrong winding for its side")
        if min_width and P.buffer(-min_width / 2).geom_type != "Polygon":
            out.append(f"narrower than {min_width} mm somewhere")
        if self.cut_polygon().geom_type != "Polygon":
            out.append("cut outline is not one piece")
        for n in self.notches:
            if n.edge not in self.edges or not 0 <= n.frac <= 1:
                out.append(f"notch {n.label} off its edge")
        for k in self.allowance:
            if k != "*" and k not in self.edges:
                out.append(f"allowance names a missing edge {k}")
        big = P.buffer(0.01)
        for l in self.lines:
            if l.kind != "roll" and not all(big.covers(_pt(q)) for q in np.asarray(l.pts, float)):
                out.append(f"line {l.name} leaves the part")
        for p in self.points:
            if not P.buffer(-p.dia / 2).covers(_pt(p.xy)):
                out.append(f"point {p.name} too close to the edge")
        return out

    # drape job
    def to_pattern(self):
        pts = []
        for e in self.edges.values():
            pts += [[round(float(x), 3), round(float(y), 3), 0.0 if i == 0 else 2.0] for i, (x, y) in enumerate(e[:-1])]
        return dict(name=self.name, base=self.base, side=self.side, layer=self.layer, n_lines=len(self.edges), marks=[], points=pts, **self.spec)


def _pt(q):
    from shapely.geometry import Point as P
    return P(float(q[0]), float(q[1]))


def _convex(p, c, q, sgn):
    a, b = c - p, q - c
    return sgn * (a[0] * b[1] - a[1] * b[0]) > 1e-9


def _fan(p, c, q, a, b, sgn):
    u, v = (c - p) / np.linalg.norm(c - p), (q - c) / np.linalg.norm(q - c)
    n1, n2 = sgn * np.array([u[1], -u[0]]) * a, sgn * np.array([v[1], -v[0]]) * b
    den = u[0] * v[1] - u[1] * v[0]
    if abs(den) > 1e-9:
        w = n2 - n1
        t = (w[0] * v[1] - w[1] * v[0]) / den
        m = n1 + u * t
        if np.linalg.norm(m) <= MITRE_LIMIT * max(a, b):
            return [c, c + n1, c + m, c + n2]
    return [c, c + n1, c + n2]


@dataclass
class Seam:
    """Edge a (from fraction a0 to a1) is sewn to edge b (b0 to b1). Fractions may run backwards: a0 meets b0.
    `ease` = (lo, hi) allowed (length b / length a - 1). (-tol, tol) for a plain seam; a sleeve cap has b = sleeve, hi > 0."""
    a: str
    ea: str
    b: str
    eb: str
    a0: float = 0.0
    a1: float = 1.0
    b0: float = 1.0
    b1: float = 0.0
    ease: tuple = (-0.005, 0.005)
    kind: str = "closed"                          # the drape job's seam kind: closed | eased
    notches: tuple = (0.5,)                       # fractions along the SEAM that get a matching notch on both edges


@dataclass
class Tie:
    """Part of edge a is fastened to a line inside part b: a0 meets pts[0]. Used for a zip set into the other front."""
    a: str
    ea: str
    a0: float
    a1: float
    b: str
    pts: np.ndarray
    tol: float = 0.01                             # allowed length difference, as a share of the edge


@dataclass
class Garment:
    name: str
    parts: dict = field(default_factory=dict)
    seams: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    ties: list = field(default_factory=list)
    order: list = field(default_factory=list)     # lists of part names that overlap, lowest first
    tags: dict = field(default_factory=dict)      # zip line or snap name -> the "part" key(s) the shape scorer knows it by, one per segment when several
    cover: list = field(default_factory=list)     # dicts over/under: pieces that swing down onto others (layer_contact.py)
    cut_only: dict = field(default_factory=dict)  # pieces that are cut but not draped (pocket bags)

    def add(self, *parts):
        for p in parts:
            if p.name in self.parts:
                raise ValueError(f"two parts are called {p.name}")
            self.parts[p.name] = p
        return self

    def sew(self, *seams):
        for s in seams:
            for q, e in ((s.a, s.ea), (s.b, s.eb)):
                if e not in self.parts[q].edges:
                    raise ValueError(f"{q} has no edge {e}")
            self.seams.append(s)
        return self

    def seam_report(self):
        out = []
        for s in self.seams:
            la = abs(s.a1 - s.a0) * self.parts[s.a].length(s.ea)
            lb = abs(s.b1 - s.b0) * self.parts[s.b].length(s.eb)
            r = lb / la - 1.0
            out.append(dict(a=f"{s.a}.{s.ea}", b=f"{s.b}.{s.eb}", la=la, lb=lb, ease=r, ok=s.ease[0] <= r <= s.ease[1]))
        return out

    def notch(self):
        """Put the matching notches of every seam on both edges (idempotent)."""
        for p in self.parts.values():
            p.notches = [n for n in p.notches if not n.label.startswith("seam")]
        for i, s in enumerate(self.seams):
            for j, t in enumerate(s.notches):
                lab = f"seam{i}.{j}"
                self.parts[s.a].notches.append(Notch(s.ea, s.a0 + t * (s.a1 - s.a0), lab))
                self.parts[s.b].notches.append(Notch(s.eb, s.b0 + t * (s.b1 - s.b0), lab))
        return self

    def problems(self):
        out = [f"{p.name}: {m}" for p in [*self.parts.values(), *self.cut_only.values()] for m in p.problems()]
        out += [f"seam {r['a']} ({r['la']:.1f}) to {r['b']} ({r['lb']:.1f}): ease {100 * r['ease']:.1f}% out of range" for r in self.seam_report() if not r["ok"]]
        for t in self.ties:
            la, lb = abs(t.a1 - t.a0) * self.parts[t.a].length(t.ea), length(t.pts)
            if abs(lb / la - 1) > t.tol:
                out.append(f"tie {t.a}.{t.ea} ({la:.1f}) to a line on {t.b} ({lb:.1f}): lengths differ")
        return out

    def to_job(self, base=None):
        """A drape job (phlasma.garment.drape). `base` supplies the non-pattern keys (sim settings ...)."""
        j = copy.deepcopy(base) if base else {}
        ix = {n: i for i, n in enumerate(self.parts)}
        j.update(name=self.name, kind=j.get("kind", "coat"), patterns=[p.to_pattern() for p in self.parts.values()], meta=dict(self.meta))
        j["seams"] = [dict(a=ix[s.a], la=self.parts[s.a].edge_index(s.ea), a0=s.a0, a1=s.a1, b=ix[s.b], lb=self.parts[s.b].edge_index(s.eb),
                           b0=s.b0, b1=s.b1, kind=s.kind) for s in self.seams]
        if self.order:
            j["order"] = [[n for n in o if n in self.parts] for o in self.order]
        if self.cover:
            j["cover"] = self.cover
        if self.ties:
            j["ties"] = [dict(a=ix[t.a], la=self.parts[t.a].edge_index(t.ea), a0=t.a0, a1=t.a1, b=ix[t.b], pts=np.round(t.pts, 3).tolist()) for t in self.ties]
        hw, ln = [], []
        for p in self.parts.values():
            for l in p.lines:
                q = [[round(abs(float(x)), 2), round(float(y), 2)] for x, y in np.asarray(l.pts, float)]   # the renderer takes |x| + side
                if l.kind == "zip":
                    tag = self.tags.get(l.name)
                    runs = [(q, tag)] if not isinstance(tag, tuple) else [(q[i:i + 2], t) for i, t in enumerate(tag)]
                    hw += [dict(piece=p.base, side=p.side, kind="zip", pts=r, pull=(l.pull or "start") if k == 0 else "none", name=l.name, **({"part": t} if t else {})) for k, (r, t) in enumerate(runs)]
                if l.kind in ("stitch", "zip", "slit"):
                    w = l.width / 2000.0
                    ln.append(dict(piece=p.base, side=p.side, pts=q, rows=[-w, w] if w else [0.0], name=l.name))
            for s in p.points:
                hw.append(dict(piece=p.base, side=p.side, kind=s.kind, pts=[[round(abs(s.xy[0]), 2), round(s.xy[1], 2)]], name=s.name, **({"part": self.tags[s.name]} if s.name in self.tags else {})))
        j["hardware"], j["lines"] = hw, ln
        return j
