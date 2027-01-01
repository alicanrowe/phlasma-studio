"""`fillet_rest` for features.py: "all edges not called out are broken 0.5".

  fillet_rest   {"r": 0.5, "kind": "fillet" | "chamfer", "only": "convex" | "concave", "except": [edge, ...], "allow_left": true}
  an edge to leave out is a sketch name as in `fillet` ({"of", "cap", "lines"}, {"of", "side"}, {"of", "meets"}), {"of": feature} (edges whose two faces that feature made), {"face": face} (every edge of a face, named as in skin_ext) or {"at": [x, y, z]} (edges
  through that point). Edges where the surface already runs on smoothly are no edges.

All are tried at once. When the kernel refuses, the list is halved again and again until the edges that cannot take it stand alone. Those are never dropped quietly: the feature fails and lists them,
or, with "allow_left", it is made without them and they stand in the history row under `left` with their position and length.
The result is measured, not believed: a ball of radius r in a corner of angle q leaves the old edge r / sin(q / 2) - r outside the new surface, and an excepted edge must still lie on it."""
import math

import numpy as np

from .edges_ext import blend_gap
from .features_ext import ExtError

TS = (.5, .3, .7, .15, .85)


def _mid(e):
    return [round(float(x), 3) for x in e.position_at(.5)]


def _chains(xs):
    """edges that run on into each other smoothly are one cut: the kernel carries a fillet along them whether asked or not"""
    ends = {}
    for i, x in enumerate(xs):
        for t in (0, 1):
            p = x[0].position_at(t)
            ends.setdefault(tuple(round(float(v), 4) for v in p), []).append((i, np.array(tuple(x[0].tangent_at(t))) * (1 if t else -1)))
    up = list(range(len(xs)))

    def root(i):
        while up[i] != i:
            i = up[i]
        return i
    for q in ends.values():
        for a in range(len(q)):
            for b in range(a):
                if q[a][1] @ q[b][1] < -1 + 1e-6:
                    up[root(q[a][0])] = root(q[b][0])
    out = {}
    for i in range(len(xs)):
        out.setdefault(root(i), []).append(i)
    return list(out.values())


def fillet_rest(solid, f, r, made, names, num):
    """(body, history fields)"""
    from build123d import chamfer, fillet
    from . import features as F
    from .features_ext import named_edges
    from .skin_ext import gap, named_faces
    kind, only = f.get("kind", "fillet"), f.get("only")
    if kind not in ("fillet", "chamfer") or only not in (None, "convex", "concave") or r <= 0:
        raise ExtError("fillet_rest: kind is fillet or chamfer, only is convex or concave, and r is positive")
    xs = F.select_edges(solid, {}, made)
    turn = [next(F._samples(x, (.5,)))[2] for x in xs]
    keep = [x for x, t in zip(xs, turn) if only is None or (t < 0) == (only == "convex")]
    spared = []
    for q in f.get("except", []):
        if isinstance(q, dict) and set(q) == {"at"}:
            hit = [x[0] for x in xs if gap([num(v) for v in q["at"]], x[0])[0] < 1e-3]
        elif isinstance(q, dict) and set(q) == {"face"}:
            hit = [e for x in named_faces(solid, q["face"], made, names) for e in x.edges() if any(e.wrapped.IsSame(y[0].wrapped) for y in xs)]
        elif isinstance(q, dict) and set(q) == {"of"}:
            if q["of"] not in made:
                raise ExtError(f"fillet_rest: no earlier solid feature named {q['of']!r}")
            hit = [x[0] for x in F.select_edges(solid, q, made)]
        else:
            hit = named_edges(solid, [q], names)
        if not hit:
            raise ExtError(f"fillet_rest: nothing to leave out fits {q}")
        spared += hit
    keep = [x for x in keep if not any(x[0].wrapped.IsSame(s.wrapped) for s in spared)]
    if not keep:
        raise ExtError("fillet_rest: no edge is left to round")
    groups, n, sign = _chains(keep), len(solid.solids()), 0

    def tried(ids):
        es = [keep[i][0] for g in ids for i in g]
        try:
            new = F._body(fillet(es, r) if kind == "fillet" else chamfer(es, r))
            if not new.is_valid or len(new.solids()) != n or abs(new.volume - solid.volume) < 1e-12 * solid.volume:
                return None
        except Exception:          # OpenCascade refuses what has no room
            return None
        bad = _missed(new, [keep[i] for g in ids for i in g], spared, kind, r, gap)
        return None if bad else new

    def split(ids, have, body):
        """the largest set that can be added to `have` by halving, and what could not"""
        new = tried(have + ids)
        if new is not None:
            return have + ids, [], new
        if len(ids) == 1:
            return have, ids, body
        h = len(ids) // 2
        have, no1, body = split(ids[:h], have, body)
        have, no2, body = split(ids[h:], have, body)
        return have, no1 + no2, body
    did, left, new = split(groups, [], None)
    again = bool(left)
    while again:          # an edge refused while its neighbours were not yet in may fit now (the third edge of a corner)
        again = False
        for g in list(left):
            if (b := tried(did + [g])) is not None:
                did, new, again = did + [g], b, True
                left.remove(g)
    rows = [{"at": _mid(keep[i][0]), "length_mm": round(keep[i][0].length, 3)} for g in left for i in g]
    if new is None:
        raise ExtError(f"fillet_rest {r:g}: no edge of {len(keep)} can take it")
    if rows and not f.get("allow_left"):
        raise ExtError(f"fillet_rest {r:g}: {len(rows)} of {len(keep)} edges cannot take it, in the middle at " + ", ".join(str(q["at"]) for q in rows[:12]) +
                       (" ..." if len(rows) > 12 else "") + " (leave them out by name, or say allow_left: true and they are listed in the history)")
    return new, {"edges": sum(len(g) for g in did), "excepted": len(spared), **({"left": rows} if rows else {})}


def _missed(new, xs, spared, kind, r, gap):
    """the edges whose cut is not there, or is somewhere it was not asked for"""
    from build123d import Compound
    from . import features as F
    skin, out = Compound(list(new.faces())), []
    for x in xs:
        ok = False
        for t, ((_, n1), (_, n2), turn) in zip(TS, F._samples(x, TS)):
            phi = math.pi - math.acos(max(-1.0, min(1.0, sum(a * b for a, b in zip(n1, n2)))))
            want = blend_gap(kind, r, phi)
            a = _param_at(x[0], t)
            if abs(gap(a, skin)[0] - want) <= .1 * want + 1e-4:
                ok = True
                break
        if not ok:
            out.append(x[0])
    return out + [e for e in spared if all(gap(tuple(e.position_at(t)), skin)[0] > 1e-4 for t in TS)]


def _param_at(edge, t):
    """the point at a share of the edge's own parameter, as features._samples counts it"""
    from ._occ import occ
    c = occ("BRepAdaptor").BRepAdaptor_Curve(edge.wrapped)
    p = c.Value(c.FirstParameter() + (c.LastParameter() - c.FirstParameter()) * t)
    return p.X(), p.Y(), p.Z()
