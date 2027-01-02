"""`fillet_rest` for features.py: "all edges not called out are broken 0.5".

  fillet_rest   {"r": 0.5, "kind": "fillet" | "chamfer", "only": "convex" | "concave", "except": [edge, ...], "allow_left": true}
  an edge to leave out is a sketch name as in `fillet` ({"of", "cap", "lines"}, {"of", "side"}, {"of", "meets"}), {"of": feature} (edges whose two faces that feature made), {"face": face} (every edge of a face, named as in skin_ext) or {"at": [x, y, z]} (edges
  through that point). Edges where the surface already runs on smoothly are no edges.

All are tried at once. When the kernel refuses, the list is halved and the refused ones tried again on the body as it then is, each also by ball_ext, which rolls the ball itself; then those by the ball first
and the rest after, and inside and outside edges one after the other (Rounder). `by_ball` in the history counts the edges done that way, and `why` beside a left edge is what the ball met there. What still
cannot be done is never dropped quietly: the feature fails and lists them, or, with "allow_left", it is made without them and they stand in the history row under `left` with their position and length.
The result is measured, not believed (and a radius larger than a wall beside the edge curves is refused): a ball of radius r in a corner of angle q leaves the old edge r / sin(q / 2) - r outside the new surface, and an excepted edge must still lie on it."""
import math
import time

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


# ------------------------------------------------------------------------------------------------ as many edges as possible
TRIES = 400          # MY CHOICE: kernel calls spent on one feature before what is still refused is reported as left


BALL_FIRST = "refused ones first, by the ball"


class Rounder:
    """rounds (or chamfers) a list of edges of a solid, each given as (edge, side, side) by features._edge_sides, and says which it could not do.

    Every kernel call runs in a process of its own (kernel_ext.guarded): one that dies or hangs is a refusal. A result counts only if it is a sound solid (every face meshes), the new surface lies where a
    ball of radius r puts it, and no edge that was to stay sharp is gone. First all at once; then halves, until the chains that refuse stand alone; then those again, one by one, on the body as it is now:
    an edge that ends where a neighbour's round begins often goes in once the neighbour is done. If some are still left, the inside edges are done before the outside ones, then the other way round,
    and the order that leaves the least length wins."""

    def __init__(self, solid, r, kind, spared=()):
        self.solid, self.r, self.kind, self.spared, self.n, self.calls, self.died, self.tight, self.by_ball, self.why, self.rolls, self.longest, self.hung = solid, r, kind, list(spared), len(solid.solids()), 0, [], [], [], {}, 0, 0.0, False

    def cut(self, body, xs, before=()):
        """body with these edges (of that very body) rounded, or None; before: edges rounded earlier, which must keep their round"""
        from build123d import chamfer, fillet
        from . import features as F
        from . import kernel_ext as KX
        from .skin_ext import gap
        if self.calls >= TRIES:
            return None
        self.calls += 1
        r, kind, sign = self.r, self.kind, {t > 0 for x in xs for _, _, t in [next(F._samples(x, (.5,)))]}

        def work():
            es = [x[0] for x in xs]
            new = F._body(fillet(es, r) if kind == "fillet" else chamfer(es, r))
            d = new.volume - body.volume
            if len(new.solids()) != self.n or abs(d) < 1e-12 * body.volume or len(sign) == 1 and (d > 0) != (True in sign):
                return None, "no change, or more than one body"
            if _missed(new, [*xs, *before], self.spared, kind, r, gap):
                return None, "the round is not where it should be"
            bad = KX.faults(new)
            if bad:
                return None, bad[0]
            return (new, "") if self.ill else KX.settled(new)          # a body whose file was broken before any round is no reason to refuse the round: the finished part is judged, and names the feature
        t = time.monotonic()
        state, new, why = KX.guarded(work, max(20, 10 * self.longest)) if self.hung else KX.guarded(work)          # once it has hung, it is given ten times what it took when it did come back
        self.hung = self.hung or state == "slow"
        if state == "ok":
            self.longest = max(self.longest, time.monotonic() - t)
        if state in ("died", "slow"):
            self.died += [{"how": "the kernel crashed" if state == "died" else "the kernel did not come back", "at": [_mid(x[0]) for x in xs[:6]], "edges": len(xs)}]
        return new if state == "ok" else None

    def rolled(self, body, xs, before=()):
        """the same for one chain the kernel refuses, by ball_ext: the ball's path solved and the faces put together from it. Judged as the kernel's own results are, and by the volume its path asks for"""
        from . import ball_ext as BE
        from . import features as F
        from . import kernel_ext as KX
        from .skin_ext import gap
        if self.kind != "fillet" or self.rolls >= TRIES:
            return None
        self.rolls += 1

        def work():
            new, ys, size = body, list(xs), 0.0
            for g in _chains(ys):          # a neighbour's round may have cut the chain in pieces; faces change with each, so the later pieces are looked up again
                es = [ys[i] for i in g]
                es = es if new is body else _still_there(new, es)
                v0 = new.volume
                try:
                    new, info = BE.roll(new, [x[0] for x in es], self.r)
                except BE.NoRoll:          # the kernel carries a round on along edges that go on smoothly, asked or not: then so does the ball
                    more = _run_on(new, es)
                    if len(more) == len(es):
                        raise
                    new, info = BE.roll(new, [x[0] for x in more], self.r)
                size += info["volume"]
                if abs(new.volume - v0 - info["volume"]) > .1 * abs(info["volume"]) + self.r ** 3 + 3e-6 * v0:
                    return None, f"the volume changed by {new.volume - v0:.4g} and the ball's path asks for {info['volume']:.4g}"
            if len(new.solids()) != self.n or (new.volume > body.volume) != (size > 0):
                return None, "no change, or more than one body"
            if _missed(new, [*xs, *before], self.spared, self.kind, self.r, gap):
                return None, "the round is not where it should be"
            bad = KX.faults(new)
            if bad:
                return None, bad[0]
            return (F._body(new), "") if self.ill else KX.settled(new)
        state, new, why = KX.guarded(work)
        if state == "ok" and new is not None:
            self.by_ball += [_mid(x[0]) for x in xs]
        else:
            self.why[_name(xs)] = str(why)
        return new if state == "ok" else None

    def together(self, body, groups, before=()):
        """(body, done, left): the largest set that goes in at once, by halving, and then each refused one again beside it"""
        if not groups:
            return body, [], []
        flat = lambda gs: [x for g in gs for x in g]

        def split(gs, have, now):
            new = self.cut(body, flat(have + gs), before)
            if new is not None:
                return have + gs, [], new
            if len(gs) == 1:
                return have, gs, now
            h = len(gs) // 2
            have, no1, now = split(gs[:h], have, now)
            have, no2, now = split(gs[h:], have, now)
            return have, no1 + no2, now
        did, left, now = split(groups, [], None)
        again = bool(left and did)
        while again:
            again = False
            for g in list(left):
                new = self.cut(body, flat(did + [g]), before)
                if new is not None:
                    did, now, again = did + [g], new, True
                    left.remove(g)
        return body if now is None else now, did, left

    def after(self, body, done, left):
        """what is left, chain by chain, on the body the others already changed: (body, still left)"""
        again = True
        while again and left:
            again = False
            for g in sorted(left, key=lambda g: -sum(x[0].length for x in g)):
                xs = _still_there(body, g)
                if not xs:          # a neighbour's round has taken all of it: judged by where the surface is, like every other
                    continue
                new = self.cut(body, xs, done)
                new = self.rolled(body, xs, done) if new is None else new
                if new is not None:
                    body, again, done = new, True, done + g
                    left = [q for q in left if q is not g]
        return body, left

    def rows(self, left):
        """listed(left), each with what the ball met there when it was tried"""
        why = {k: v for k, v in self.why.items()}
        mine = {}
        for g in _chains(left):
            for i in g:
                mine[i] = why.get(_name([left[j] for j in g]))
        return [{**q, **({"why": mine[i]} if mine.get(i) else {})} for i, q in enumerate(listed(left))]

    def run(self, xs):
        """(body or None, [edge triples done], [edge triples left], order used)"""
        from . import features as F
        turn = lambda g: next(F._samples(g[0], (.5,)))[2] > 0
        from . import kernel_ext as KX
        self.ill = bool(KX.sound_file(self.solid))
        groups = [[xs[i] for i in g] for g in _chains(xs)]
        tight = [g for g in groups if self.kind == "fillet" and any(too_tight(x, self.r) for x in g)]
        groups = [g for g in groups if all(g is not q for q in tight)]
        self.tight = [{**q, "why": f"a wall beside it curves more tightly than R{self.r:g}"} for q in listed([x for g in tight for x in g if too_tight(x, self.r)])]
        if not groups:
            return None, [], [x for g in tight for x in g], "none"
        best, hard = None, []
        for order in ("all at once", *[BALL_FIRST] * 2, "inside edges first", "outside edges first"):
            self.by_ball = []
            if order == "all at once":
                body, did, left = self.together(self.solid, groups)
                body, left = self.after(body, [x for g in did for x in g], left)
            elif order == BALL_FIRST:          # what was refused beside the others' rounds goes on the body as it was; those rounds then end on it
                more = [g for g in left if all(g is not q for q in hard)]
                if self.kind != "fillet" or not more or self.rolls >= TRIES:
                    continue
                hard += more
                body, done, left = self.solid, [], []
                for g in sorted(hard, key=lambda g: -sum(x[0].length for x in g)):
                    ys = _still_there(body, g) if done else g
                    new = self.rolled(body, ys, done) if ys else None
                    body, done, left = (body, done, left + [g]) if new is None else (new, done + g, left)
                if not done:
                    continue
                second = [(g, _still_there(body, g)) for g in groups if all(g is not q for q in hard)]
                back = {id(q[0]): g for g, q in second if q}
                body, did2, left2 = self.together(body, [q for _, q in second if q], done)
                done = done + [x for q in did2 for x in back[id(q[0])]]
                left = left + [g for g, q in second if not q] + [back[id(q[0])] for q in left2]
                body, left = self.after(body, done, left)
            else:
                first = [g for g in groups if turn(g) == (order == "inside edges first")]
                if not first or len(first) == len(groups) or self.calls >= TRIES:
                    continue
                body, did, left = self.together(self.solid, first)
                done = [x for g in did for x in g]
                second = [(g, _still_there(body, g)) for g in groups if all(g is not q for q in first)]
                back = {id(q[0]): g for g, q in second if q}
                b2, did2, left2 = self.together(body, [q for _, q in second if q], done)
                body, done = b2, done + [x for q in did2 for x in back[id(q[0])]]
                left = left + [g for g, q in second if not q] + [back[id(q[0])] for q in left2]
                body, left = self.after(body, done, left)
            size = sum(x[0].length for g in left for x in g)
            if best is None or size < best[0] - 1e-9:
                best = (size, body, left, order, self.by_ball)
            if not left:
                break
        _, body, left, order, self.by_ball = best
        gone = [x for g in [*tight, *left] for x in g]
        done = [x for x in xs if all(x is not y for y in gone)]
        return (body if done else None), done, gone, order


def _name(xs):
    return tuple(_mid(max((x[0] for x in xs), key=lambda e: e.length)))


def _run_on(body, xs):
    """these edges and those that go on smoothly from them"""
    from . import features as F
    all_ = F.select_edges(body, {}, {})
    return next((g for g in ([all_[i] for i in c] for c in _chains(all_)) if any(x[0].wrapped.IsSame(y[0].wrapped) for x in g for y in xs)), xs)


def _still_there(body, xs):
    """the edges of body that run along these old ones (shortened at the ends by what was done beside them), where its surface still turns"""
    from . import features as F
    from .skin_ext import gap
    out = []
    for y in F._edge_sides(body):
        P = [tuple(y[0].position_at(t)) for t in (.5, .1, .9, 0, 1)]
        if any(all(gap(p, x[0])[0] < 1e-4 for p in P) for x in xs) and abs(next(F._samples(y, (.5,)))[2]) > 1e-3:
            out.append(y)
    return out


def listed(xs):
    return [{"at": _mid(x[0]), "length_mm": round(x[0].length, 3)} for x in xs]


def _reasons(R):
    return (f"; at {', '.join(str(q['at']) for q in R.tight[:6])} {R.tight[0]['why']}, so no ball that size runs there" if R.tight else "") + ("; the kernel crashed on the way" if R.died else "")


def named(solid, kind, edges, r):
    """`fillet` and `chamfer` on edges somebody named: (body, history fields). All of them or a refusal that says which ones refuse"""
    from . import features as F
    xs = [x for x in F._edge_sides(solid) if any(x[0].wrapped.IsSame(e.wrapped) for e in edges)]
    R = Rounder(solid, r, kind)
    if len(xs) != len(edges):
        raise ExtError(f"{kind} {r:g}: {len(edges) - len(xs)} of these edges do not lie between two faces")
    body, done, left, order = R.run(xs)
    if left:
        raise ExtError(f"{kind} {r:g} failed: {len(left)} of {len(xs)} edges cannot take it, in the middle at " + ", ".join(str(q["at"]) for q in listed(left)[:12]) + (" ..." if len(left) > 12 else "")
                       + _reasons(R))
    return body, {"order": order, **({"by_ball": len(R.by_ball)} if R.by_ball else {}), **({"kernel_died": R.died[:10]} if R.died else {})}


def fillet_rest(solid, f, r, made, names, num):
    """(body, history fields)"""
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
    R = Rounder(solid, r, kind, spared)
    new, done, left, order = R.run(keep)
    rows, died = R.rows(left), ({"kernel_died": R.died[:10]} if R.died else {})
    say = "in the middle at " + ", ".join(str(q["at"]) for q in rows[:12]) + (" ..." if len(rows) > 12 else "") + _reasons(R)
    if new is None:
        raise ExtError(f"fillet_rest {r:g}: no edge of {len(keep)} can take it, {say}")
    if rows and not f.get("allow_left"):
        raise ExtError(f"fillet_rest {r:g}: {len(rows)} of {len(keep)} edges cannot take it, {say} (leave them out by name, or say allow_left: true and they are listed in the history)")
    return new, {"edges": len(done), "excepted": len(spared), "order": order, **({"by_ball": len(R.by_ball)} if R.by_ball else {}), **died, **({"left": rows} if rows else {})}


def too_tight(x, r):
    """does a wall beside this edge curve round the ball more tightly than the ball itself? Then no ball of radius r runs along it: R5.5 in a pocket whose corners are R5 comes out of the kernel as a
    valid solid, and no cutter makes it. The wall's curvature along the edge is how fast its normal turns towards the way of travel"""
    from . import features as F
    from ._occ import occ
    c = occ("BRepAdaptor").BRepAdaptor_Curve(x[0].wrapped)
    a, b = c.FirstParameter(), c.LastParameter()
    inside = next(F._samples(x, (.5,)))[2] > 0

    def at(t):
        gp = occ("gp")
        p, v = gp.gp_Pnt(), gp.gp_Vec()
        c.D1(t, p, v)
        return np.array([p.X(), p.Y(), p.Z()]), F._unit((v.X(), v.Y(), v.Z()))
    for t in TS:
        t0, t1 = (a + (b - a) * (t + k) for k in (-.01, .01))
        (p0, v0), (p1, v1) = at(t0), at(t1)
        d = p1 - p0
        L = float(d @ d)
        if L < 1e-16:
            continue
        for s in x[1:]:
            k = float((np.array(s.at(t1, v1)[0]) - np.array(s.at(t0, v0)[0])) @ d) / L          # + where the wall bulges out, - where it is hollow
            if (-k if inside else k) * r > 1.005:
                return True
    return False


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
            near = gap(a, skin)[0]
            if near > 1e-6 and phi < math.pi - 1e-3:          # the nearest surface may be another one: a round of R18 on a 6 mm wall has the back of the wall behind it. Then look where the round itself should be
                w = np.array(n1, float) + np.array(n2, float)          # towards the ball's middle: out of an inside corner, into an outside one
                q = np.array(a) + w / np.linalg.norm(w) * want * (1 if turn > 0 else -1)
                off = gap(q, skin)[0]
                tol = min(.1, .5 * math.sin(phi / 2)) * want          # with the edge still sharp this point is want * sin(phi / 2) from both walls
                near = want if off <= tol + 1e-4 else 0.0
            if near and abs(near - want) <= .1 * want + 1e-4 or kind == "fillet" and _by_ball(x, r, t, skin, gap):
                ok = True
                break
        if not ok:
            out.append(x[0])
    return out + [e for e in spared if all(gap(tuple(e.position_at(t)), skin)[0] > 1e-4 for t in TS)]


def _by_ball(x, r, t, skin, gap):
    """is the round where the ball in this corner leaves it? Needed where a wall is about as round as the ball: there the plain formula for two flat walls is off by more than a tenth"""
    from . import ball_ext as BE
    try:
        c, q = BE.ball_at(x, r, t)
    except BE.NoRoll:
        return False
    return gap(q, skin)[0] < 1e-3 * r + 1e-5 and gap(c, skin)[0] > r * (1 - 1e-3) - 1e-5


def _param_at(edge, t):
    """the point at a share of the edge's own parameter, as features._samples counts it"""
    from ._occ import occ
    c = occ("BRepAdaptor").BRepAdaptor_Curve(edge.wrapped)
    p = c.Value(c.FirstParameter() + (c.LastParameter() - c.FirstParameter()) * t)
    return p.X(), p.Y(), p.Z()
