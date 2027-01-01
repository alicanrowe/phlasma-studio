"""The fallback: any set of axis-aligned faces, bores, pegs and pockets that no other family takes.

Every interface gets a pad (a plate behind a flat face, a ring around a bore, a box around a pocket). The pads are joined along a minimum spanning tree in one of these ways, each its own
candidate for the optimizer:
  web     one upright web per pair, the convex hull of the two pads seen along the axis square to load and span, standing between the screw heads
  webs    the same web twice, outside the screw heads on both sides
  arm     a bar routed square to the axes around everything in the way (Dijkstra over the grid of obstacle faces, a turn costs 10 mm), braced in its corners
  block   one prism over the hull of all pads with the screw heads, drivers, mating parts and keep-outs milled away
What may not be entered: keep-outs, screw-head and driver space, shafts, pocket insides and the parts the faces touch (`_build.Face`)."""
import heapq
import importlib
import itertools
import math
import pkgutil

from ._build import AX, CLR, FAR, K, MAX, MIN, N, No, S, THICK, UV, _as_box, _reach_of, faces, family, overlap, process_ok, solid2d, stated_feature, thick, through

TURN = 10.0          # mm of extra length a bend counts for. MY CHOICE: enough to prefer one bend over two
WEB = THICK | {"web_thickness", "rib_thickness", "gusset_thickness"}


class Pad:
    """an interface with its solid: lo, hi = the solid's box as expressions"""

    def __init__(self, id, lo, hi, face=None, kind="plate", d=None):
        self.id, self.lo, self.hi, self.face, self.kind, self.d = id, lo, hi, face, kind, d

    def box(self, P, ev):
        return [ev(x, P) for x in self.lo], [ev(x, P) for x in self.hi]


def _others(spec):
    here = __name__.rsplit(".", 1)
    for m in sorted(pkgutil.iter_modules(importlib.import_module(here[0]).__path__), key=lambda m: m.name):
        if not m.name.startswith("_") and m.name != here[1]:
            f = importlib.import_module(f"{here[0]}.{m.name}")
            if f.match(spec) is None:
                return m.name
    return None


def _variants(spec):
    process_ok(spec)
    if len(spec["interfaces"]) < 2:
        raise No("there is only one interface, so there is nothing to join")
    bad = [i["id"] for i in spec["interfaces"] if i["kind"] not in ("bolt_pattern", "slot", "pad", "boss", "bore", "cavity")]
    if bad:
        raise No(f"it cannot make {bad[0]}")
    n1, n2 = _axes(spec)[:2]
    a = {0: "x", 1: "y", 2: "z"}
    return [("general_web", f"a pad at each interface, joined by one web square to {a[n1]}, in the plane of load and span", lambda p: _webs(p, spec, n1, 1)),
            ("general_webs", "the same with two webs outside the screw heads, for loads that also push sideways", lambda p: _webs(p, spec, n1, 2)),
            ("general_web_flat", f"one web square to {a[n2]}, the other way round", lambda p: _webs(p, spec, n2, 1)),
            ("general_arm", "a pad at each interface, joined by a bar routed square to the axes around what is in the way", lambda p: _arms(p, spec, n1)),
            ("general_block", "one solid over all the pads with the clearances milled out, the strong and heavy form", lambda p: _block(p, spec, n1))]


def _axes(spec):
    """web normals, best first: the axis that the loads and the way between the interfaces have least of"""
    at = [[c or 0.0 for c in i["at"]] for i in spec["interfaces"]]
    span = [max(p[a] for p in at) - min(p[a] for p in at) for a in range(3)]
    F = [sum(abs(w["force_n"][a]) for w in spec.get("loads") or [] if w.get("force_n")) for a in range(3)]
    L, M = math.hypot(*span) or 1.0, math.hypot(*F) or 1.0
    return sorted(range(3), key=lambda a: (round(span[a] / L + F[a] / M, 6), -a))


# ---------------------------------------------------------------- pads
def _pads(p, spec, n, side=None):
    """a pad per interface (faces that share a plane and overlap share one). side = web thickness that must fit outside the screw heads along n"""
    F = faces(p, spec)
    first = next((f for f in F if f.role == "fixed"), F[0] if F else None)
    if first is None:
        raise No("every interface is a pocket, so there is nothing to hold the part by")
    for a in range(3):
        if first.coord(a) is None:
            first.set(a, 0.0, "position not stated; taken as the origin")
    for f in F:
        for a in f.uv:
            if f.coord(a) is None and a == first.k and f.k != first.k and first.kind != "bore":
                f.set(a, S(first.f, -first.s * (max(abs(x) for x in f.span(a)) + f.head / 2 + 10.0)), f"distance from {first.id} not stated; MY CHOICE: 10 mm of clear space between them")
            elif f.coord(a) is None:
                f.set(a, first.coord(a), f"position not stated; in line with {first.id}")
        if f.f is None:
            if f.kind == "bore":
                f.set(f.k, first.coord(f.k), f"position along its axis not stated; level with {first.id}")
            else:          # out past the first pad, clear of its screws and a driver
                clear = (max(abs(x) for x in first.span(f.k)) + first.head / 2 + 10.0) if f.k != first.k else 20.0
                f.set(f.k, S(first.coord(f.k), f.s * clear), f"how far out this face lies is not stated; MY CHOICE {clear:.0f} mm past {first.id}")
    for f in F:
        if f.kind != "bore" and f.k == first.k and f.s == first.s and f is not first and first.kind != "bore" and -first.s * (f.f - first.f) < -1e-6 and _under(f, first):
            raise No(f"{f.id} sits inside the part that {first.id} touches")
    groups = []
    for f in (f for f in F if f.kind != "bore"):
        g = next((g for g in groups if (g[0].k, g[0].s) == (f.k, f.s) and abs(g[0].f - f.f) < 1e-6 and any(_near(f, o) for o in g)), None)
        groups.append([f]) if g is None else g.append(f)
    reach = max([math.dist(a.at(), b.at()) for a in F for b in F] + [20.0])
    wid = max(f.span(a)[1] - f.span(a)[0] for f in F for a in f.uv)
    hi = min(thick(spec, reach, max(wid, 20.0), p.tmin), 30.0)
    e = p.var("e_pad", 0.0, max(6.0, 0.15 * reach))
    out = []
    for j, g in enumerate(groups):
        ids = [f.id for f in g]
        low = max([p.tmin] + [f.tneed for f in g])
        role = "fixed" if any(f.role == "fixed" for f in g) else "load"
        t = p.var(f"t_{role}_{j + 1}" if len(groups) > 2 else f"t_{role}" if j == 0 or role != ("fixed" if groups[0][0].role == "fixed" else "load") else f"t_{role}_2", low, max(hi, 1.5 * low), THICK, ids, wall=True)
        lo, hi_ = [], []
        for a in g[0].uv:
            l, h = [], []
            for f in g:
                s = f.span(a)
                q = [x[f.uv.index(a)] for x in f.pts]
                own = side is not None and a == n
                l.append(S(f.coord(a), MIN(s[0], S(min(q) - f.head / 2 - CLR, N(side))) if own and f.head else s[0]))
                h.append(S(f.coord(a), MAX(s[1], S(max(q) + f.head / 2 + CLR, side)) if own and f.head else s[1]))
            lo.append(S(MIN(*l), N(e)))
            hi_.append(S(MAX(*h), e))
        pr = p.plate(f"pad_{j + 1}", g[0], t, lo, hi_)
        r = [_reach_of(pr, a) for a in range(3)]
        pad = Pad(pr["id"], [x[0] for x in r], [x[1] for x in r], g[0])
        pad.t, pad.faces = t, g
        out.append(pad)
    for f in (f for f in F if f.kind == "bore"):
        need = f.i.get("min_length_mm") or 0.0
        ring = p.var(f"ring_{f.id}" if sum(x.kind == "bore" for x in F) > 1 else "ring", max(p.tmin, 0.12 * f.d), max(0.8 * f.d, 4 * p.tmin), {"ring_thickness", "wall_around_bore", "hub_wall"} | THICK, [f.id], wall=True)
        L = p.var(f"length_{f.id}" if sum(x.kind == "bore" for x in F) > 1 else "length", max(need, 2 * p.tmin), max(1.5 * need, 1.5 * f.d, 12.0), {"hub_length", "bearing_length"}, [f.id])
        D = S(f.d, K(2, ring))
        w = (S(f.f, K(-0.5, L)), S(f.f, K(0.5, L)))
        pr = p.cyl(f"hub_{f.id}", f.k, f.at(), D, w)
        r = [_reach_of(pr, a) for a in range(3)]
        pad = Pad(pr["id"], [x[0] for x in r], [x[1] for x in r], f, "hub", D)
        pad.faces = [f]
        out.append(pad)
        p.register(f.i, f.at(), **f.fill)
        through(p, f)
        if f.role != "free":          # the shaft goes on past both ends
            for s in (0, 1):
                p.keep_clear(f"the shaft in {f.id}", {"kind": "cyl", "ax": f.k, "pts": [[*f.c, f.d]], "w": [w[1], S(w[1], FAR)] if s else [S(w[0], -FAR), w[0]]})
    for i in (i for i in spec["interfaces"] if i["kind"] == "cavity"):
        out.append(_pocket(p, i, first))
    F_ = [f for q in out if q.kind == "plate" for f in q.faces]
    for q in out:
        if q.kind == "plate":
            for f in q.faces:
                f.make(q.t, others=F)
    p.pads, p.faces_ = out, F_
    if len(out) < 2 and not (len(out) == 1 and len(F) > 1):
        raise No("there is only one pad, so there is nothing to join")
    return out


def _under(f, g):
    return all(abs(f.coord(a) - g.coord(a)) < f.span(a)[1] - f.span(a)[0] + g.span(a)[1] - g.span(a)[0] for a in f.uv)


def _near(f, o):
    """do the two footprints overlap or touch?"""
    return all(min(f.coord(a) + f.span(a)[1], o.coord(a) + o.span(a)[1]) >= max(f.coord(a) + f.span(a)[0], o.coord(a) + o.span(a)[0]) for a in f.uv)


def _pocket(p, i, first):
    k, s = AX.index(i["normal"][1]), 1 if i["normal"][0] == "+" else -1
    at = list(i["at"])
    size = [i["d_mm"]] * 2 if i.get("d_mm") else [i["w_mm"], i["l_mm"]]
    for a in range(3):
        if at[a] is None:
            at[a] = first.coord(a) if a != k else S(first.coord(a), s * (i["depth_mm"] + 20.0))
            p.assume(f"{i['id']}.at.{AX[a]}", at[a], f"position not stated; set from {first.id}")
    tw = p.var(f"t_wall_{i['id']}", p.tmin, max(5 * p.tmin, 8.0), THICK, [i["id"]], wall=True)
    lo, hi = [0] * 3, [0] * 3
    for a, v in zip(UV[k], size):
        lo[a], hi[a] = S(at[a], -v / 2, N(tw)), S(at[a], v / 2, tw)
    deep = S(at[k], K(-s, S(i["depth_mm"], tw)))
    lo[k], hi[k] = (deep, at[k]) if s > 0 else (at[k], deep)
    p.box(f"box_{i['id']}", lo, hi)
    c = [at[a] for a in UV[k]]
    w = sorted((at[k], S(at[k], -s * i["depth_mm"])), key=p.now)
    past = [w[0], S(w[1], FAR)] if s > 0 else [S(w[0], -FAR), w[1]]          # the way in stays open too
    if i.get("d_mm"):
        pr = {"kind": "cyl", "ax": k, "pts": [[*c, i["d_mm"]]], "w": w}
        base = [0, 0, 0]
        base[k], base[UV[k][0]], base[UV[k][1]] = past[0], *c
        f = {"type": "cylinder", "mode": "cut", "base": base, "axis": "+" + AX[k], "d": i["d_mm"], "length": S(past[1], N(past[0]))}
    else:
        pts = [[S(x, -v / 2) for x, v in zip(c, size)], [S(x, v / 2) for x, v in zip(c, size)]]
        pr = {"kind": "box", "ax": k, "pts": pts, "w": w}
        a, b = [0] * 3, [0] * 3
        a[k], b[k] = past
        for x, y, z in zip(UV[k], *pts):
            a[x], b[x] = y, z
        f = {"type": "box", "mode": "cut", "min": a, "size": [S(y, N(x)) for x, y in zip(a, b)]}
    p.cut(f, pr, i["id"])
    p.keep_clear(f"the pocket {i['id']} and its opening", {**pr, "w": past}, but=(f"box_{i['id']}",))
    p.register(i, at)
    pad = Pad(f"box_{i['id']}", lo, hi, None, "box")
    pad.faces, pad.k, pad.s = [], k, s
    return pad


def _tree(p, pads):
    """pairs to join: a minimum spanning tree over the gap between the pads' boxes"""
    B = []
    for q in pads:
        B.append(([p.now(x) for x in q.lo], [p.now(x) for x in q.hi]))

    def gap(i, j):
        (a, b), (c, d) = B[i], B[j]
        g = math.hypot(*[max(0.0, c[x] - b[x], a[x] - d[x]) for x in range(3)])
        return round(g, 3), round(math.dist([(x + y) / 2 for x, y in zip(a, b)], [(x + y) / 2 for x, y in zip(c, d)]), 3)
    done, out = {0}, []
    while len(done) < len(pads):
        _, i, j = min((gap(i, j), i, j) for i in done for j in range(len(pads)) if j not in done)
        done.add(j)
        out.append((pads[i], pads[j]))
    return out


# ---------------------------------------------------------------- webs
def _outline(p, q, o, n, frac):
    """pad q as circles [u, v, d] in the plane square to n, toward pad o"""
    u, v = UV[n]
    mid = [K(0.5, S(q.lo[a], q.hi[a])) for a in range(3)]
    if q.kind == "plate" and q.face.k != n or q.kind == "box":
        if q.kind == "box":          # its wall on the side of the other pad, so the web stays out of the pocket
            gaps = {(a, s): (p.now(o.lo[a]) - p.now(q.hi[a])) if s > 0 else (p.now(q.lo[a]) - p.now(o.hi[a])) for a in (u, v) for s in (1, -1) if (a, s) != (q.k, q.s)}
            (k, s) = max(gaps, key=lambda g: (round(gaps[g], 3), g))
            t = p.tmin
            f = q.hi[k] if s > 0 else q.lo[k]
        else:
            k, s, t, f = q.face.k, q.face.s, q.t, q.face.f
        other = u if k == v else v
        x = S(f, K(-0.5 * s, t))
        half = f"{frac} * {S(K(0.5, S(q.hi[other], N(q.lo[other]))), K(-0.5, t))}"
        r = []
        for sg in (-1, 1):
            c = {k: x, other: S(mid[other], K(sg, half))}
            r.append([c[u], c[v], K(0.8, t)])
        return r
    if q.kind == "hub" and q.face.k == n:
        return [[mid[u], mid[v], K(0.94, q.d)]]
    if q.kind == "hub":
        return [[S(mid[u], K(0.46 * i, S(q.hi[u], N(q.lo[u])))), S(mid[v], K(0.46 * j, S(q.hi[v], N(q.lo[v])))), 0] for i in (-1, 1) for j in (-1, 1)]
    return [[mid[u], mid[v], K(0.9, MIN(S(q.hi[u], N(q.lo[u])), S(q.hi[v], N(q.lo[v]))))]]          # a plate lying in the web's plane


def _webs(p, spec, n, count):
    tw = p.var("t_web", p.tmin, 10.0, WEB, [i["id"] for i in spec["interfaces"]], wall=True)
    stated_feature(p, "rib", tw, [i["id"] for i in spec["interfaces"]], keep_if_null=True)
    pads = _pads(p, spec, n, tw if count == 2 else None)
    frac = p.var("web_depth", 0.3, 0.95)
    hi = 10.0
    for j, (a, b) in enumerate(_tree(p, pads)):
        for m in [n] + [x for x in range(3) if x != n]:
            lo, up = MAX(a.lo[m], b.lo[m]), MIN(a.hi[m], b.hi[m])
            if p.now(up) - p.now(lo) >= 2 * p.tmin:
                break
        else:
            raise No(f"{_name(a)} and {_name(b)} do not overlap along any axis, so no single web reaches both")
        u, v = UV[m]
        c = _outline(p, a, b, m, frac) + _outline(p, b, a, m, frac)
        if count == 2 and m == n:
            lo, up = _sides(p, (a, b), m, lo, up)
            p.hull(f"web_{j + 1}a", m, c, (lo, S(lo, tw)))
            p.hull(f"web_{j + 1}b", m, c, (S(up, N(tw)), up))
            hi = max(hi, 0.4 * (p.now(up) - p.now(lo)))
            p.never("its twin: two webs fill the whole width", S(K(2, tw), lo, N(up)))
        else:
            mid = _clear(p, (a, b), m, lo, up)
            p.hull(f"web_{j + 1}", m, c, (S(mid, K(-0.5, tw)), S(mid, K(0.5, tw))))
            hi = max(hi, p.now(up) - p.now(lo))
            p.never("the edge of its pad", MAX(S(mid, K(0.5, tw), N(up)), S(lo, K(0.5, tw), N(mid))))
    if tw in p.free:
        p.free[tw][1] = round(min(hi, 40.0), 3)
    _blend(p, spec, pads)
    return None


def _heads(pads, m):
    """stretches along m that the screw heads of these pads use"""
    F = [f for q in pads for f in q.faces if f.k != m and f.head and f.kind != "bore"]
    return sorted((f.coord(m) + q[f.uv.index(m)] - f.head / 2 - CLR, f.coord(m) + q[f.uv.index(m)] + f.head / 2 + CLR) for f in F for q in f.pts)


def _sides(p, pads, m, lo, up):
    """outer faces of a pair of webs: the edges of the narrower pad, or the nearest places inside them that the screw heads leave free"""
    P = p.values({k: v[0] for k, v in p.free.items() if isinstance(v, list)})
    from ._build import ev
    a, b = ev(lo, P), ev(up, P)
    for x, y in _heads(pads, m):
        if x - a < 2 * p.tmin and y > a:
            a, lo = y, y
    for x, y in sorted(_heads(pads, m), key=lambda t: -t[1]):
        if b - y < 2 * p.tmin and x < b:
            b, up = x, x
    if b - a < 4 * p.tmin:
        raise No(f"no room for two webs beside the screw heads along {AX[m]}")
    return lo, up


def _clear(p, pads, m, lo, up):
    """where along m a web stands: the middle, or the middle of the widest stretch no screw head uses"""
    a, b = p.now(lo), p.now(up)
    mid = (a + b) / 2
    blocked = _heads(pads, m)
    if not any(x < mid < y for x, y in blocked):
        return K(0.5, S(lo, up))
    best, at = (-1.0, mid), a
    for x, y in blocked + [(b, b)]:
        if x - at > best[0] + 1e-6:
            best = (x - at, (x + at) / 2)
        at = max(at, y)
    if best[0] < p.tmin:
        raise No(f"no room for a web between the screw heads along {AX[m]}")
    return round(best[1], 6)


def _blend(p, spec, pads):
    """a stated fillet goes where struts meet pads; otherwise a small optional one does"""
    ids = [i["id"] for i in spec["interfaces"]]
    struts = [a["id"] for a in p.adds if a["id"].startswith(("web_", "arm_"))]
    r = p.var("r", 0.0, 4.0, {"fillet_r", "fillet"}, ids)
    fix = stated_feature(p, "fillet", r, ids) or r not in p.free
    hit = {q.id: q for q in pads if q.kind == "plate"}
    P = p.values()
    A = {a["id"]: solid2d(a, P) for a in p.adds if a.get("skip") is None}
    for s in struts:
        for q in hit:
            if s in A and overlap(A[s], A[q]):
                p.fillet(q, s, r, optional=True)
    p.round = struts, r
    if fix:
        p.assume("fillet", p.params[r], "the stated fillet is put where the struts meet the pads; where the geometry leaves no room for it that corner stays sharp")
    p.stretch = {}
    for a in (spec.get("size_mm") or {}):
        k = AX.index(a)
        lo, hi = min(pads, key=lambda q: p.now(q.lo[k])), max(pads, key=lambda q: p.now(q.hi[k]))
        for q, mode in ((hi, "hi"), (lo, "lo")):          # a plate lying along this axis can grow
            if q.kind == "plate" and q.face.k != k:
                p.stretch[k] = ("both" if q is hi and q is lo else mode, (q.id,))
                break


def _name(q):
    return " and ".join(f.id for f in q.faces) or q.id[4:]


# ---------------------------------------------------------------- routed arms
def _arms(p, spec, n):
    if any(f["kind"] == "rib" for f in spec.get("features") or []):
        raise No("a routed arm has no rib")
    pads = _pads(p, spec, n)
    ids = [i["id"] for i in spec["interfaces"]]
    for k in spec.get("keepouts") or []:
        p.keep_clear("the keep-out", {"kind": "box", "ax": 2, "pts": [k["min"][:2], k["max"][:2]], "w": [k["min"][2], k["max"][2]]})
    reach = max(p.now(q.hi[a]) for q in pads for a in range(3)) - min(p.now(q.lo[a]) for q in pads for a in range(3))
    top = max(12.0, min(40.0, 0.35 * reach))
    w = p.var("arm_w", 2 * p.tmin, top, {"arm_width"}, ids, wall=True)
    h = p.var("arm_h", 2 * p.tmin, top, {"arm_height", "arm_thickness", "arm_depth"} | THICK, ids, wall=True)
    g = p.var("brace", 0.0, 0.25 * reach)
    half = lambda a: K(0.5, w if a == n else h)
    P = p.values({q.t: p.free[q.t][0] for q in pads if q.kind == "plate" and q.t in p.free})
    solid = [(o, _as_box(s)) for o in p.space for s in [solid2d(o["prism"], P)] if s]
    tree = _tree(p, pads)
    for s in (top / 2, 8.0, 5.0, 2 * p.tmin):          # the widest lane that still gets through
        try:
            routes = [_route(p, a, b, [x for _, x in solid], s, P) for a, b in tree]
            break
        except No as e:
            last = e
    else:
        raise last
    for j, ((a, b), path) in enumerate(zip(tree, routes)):
        pts = [list(x) for x in path]
        for q, seq in ((a, range(len(pts))), (b, range(len(pts) - 1, -1, -1))):
            if q.kind != "plate":
                continue
            k, f0 = q.face.k, None          # flush with the pad's face as long as the route stays in its plane
            for i in seq:
                if f0 is None:
                    f0 = path[i][k]
                if abs(path[i][k] - f0) > 1e-6:
                    break
                if not isinstance(pts[i][k], str):
                    pts[i][k] = S(q.face.f, K(-q.face.s, half(k)))
        for i, (c, d) in enumerate(zip(pts, pts[1:])):
            k = max(range(3), key=lambda x: abs(path[i + 1][x] - path[i][x]))
            lo, hi = [S(MIN(c[x], d[x]), N(half(x))) for x in range(3)], [S(MAX(c[x], d[x]), half(x)) for x in range(3)]
            p.box(f"arm_{j + 1}_{i + 1}", lo, hi)
            if i:          # brace the corner before this leg
                k0 = max(range(3), key=lambda x: abs(path[i][x] - path[i - 1][x]))
                m = 3 - k - k0
                s0 = 1 if path[i - 1][k0] > path[i][k0] else -1
                s1 = 1 if path[i + 1][k] > path[i][k] else -1
                l0, l1 = abs(path[i][k0] - path[i - 1][k0]), abs(path[i + 1][k] - path[i][k])
                e0, e1 = list(c), list(c)
                e0[k0], e1[k] = S(c[k0], K(s0, S(half(k0), MIN(g, 0.8 * l0)))), S(c[k], K(s1, S(half(k), MIN(g, 0.8 * l1))))
                u, v = UV[m]
                in0, in1 = list(c), list(c)          # the brace fills the inside of the corner up to the legs' far skins
                p.poly(f"brace_{j + 1}_{i + 1}", m, [[in0[u], in0[v]], [e0[u], e0[v]], [e1[u], e1[v]]], (S(c[m], N(half(m))), S(c[m], half(m))), skip=g)
    _blend(p, spec, pads)
    return None


def _route(p, a, b, boxes, s, P):
    """shortest square path from pad a to pad b for a bar s wide -> [[x, y, z], ...]"""
    from ._build import ev
    import numpy as np
    hs = s / 2
    ends = []
    for q in (a, b):
        lo, hi = q.box(P, ev)
        if q.kind == "plate":
            k = q.face.k
            f = ev(q.face.f, P) - q.face.s * hs
            c = {x: sorted({(lo[x] + hi[x]) / 2, *([lo[x] + hs, hi[x] - hs] if hi[x] - lo[x] > s else []), *([lo[x] + s, hi[x] - s] if hi[x] - lo[x] > 2 * s else [])}) for x in range(3) if x != k}
            c[k] = [f]
        elif q.kind == "hub":
            c = {x: [(lo[x] + hi[x]) / 2] for x in range(3)}
        else:          # in a wall or the floor of the box
            t = p.tmin / 2
            c = {x: sorted({(lo[x] + hi[x]) / 2, lo[x] + t, hi[x] - t}) for x in range(3)}
        ends.append([tuple(c[x][i[x]] for x in range(3)) for i in itertools.product(*[range(len(c[x])) for x in range(3)])])
    own = [q.face for q in (a, b) if q.kind == "hub"]
    G = []
    for x in range(3):
        v = {e[x] for L in ends for e in L}
        for m, M in boxes:
            v |= {y for y in (m[x] - hs - 0.01, M[x] + hs + 0.01) if abs(y) < FAR / 2}
        lim = [min(v), max(v)]
        v |= {(y + z) / 2 for y, z in [lim]}
        G.append(np.array(sorted({round(y, 4) for y in v})))
    ends = [[tuple(round(y, 4) for y in e) for e in L] for L in ends]
    lo = np.array([m for m, _ in boxes]).reshape(-1, 3) - hs + 1e-3
    hi = np.array([M for _, M in boxes]).reshape(-1, 3) + hs - 1e-3
    shape = tuple(map(len, G))
    inside = [np.array([(G[x] > l[x]) & (G[x] < h[x]) for l, h in zip(lo, hi)]).reshape(-1, shape[x]) for x in range(3)]
    span = [np.array([(G[x][1:] > l[x]) & (G[x][:-1] < h[x]) for l, h in zip(lo, hi)]).reshape(-1, shape[x] - 1) for x in range(3)]
    node = np.einsum("bi,bj,bk->ijk", *[i.astype(np.int32) for i in inside]) == 0
    edge = [np.einsum("bi,bj,bk->ijk", *[(span if x == y else inside)[y].astype(np.int32) for y in range(3)]) == 0 for x in range(3)]
    idx = [{v: i for i, v in enumerate(g)} for g in G]
    src = {tuple(idx[x][e[x]] for x in range(3)) for e in ends[0]}
    dst = {tuple(idx[x][e[x]] for x in range(3)) for e in ends[1]}
    src, dst = {c for c in src if node[c]}, {c for c in dst if node[c]}
    if not src or not dst:
        raise No(f"no free spot for an arm to start on {_name(a) if not src else _name(b)}")
    best, back, heap = {}, {}, []
    for c in sorted(src):
        best[c, -1] = 0.0
        heapq.heappush(heap, (0.0, c, -1))
    while heap:
        d, c, k0 = heapq.heappop(heap)
        if d > best.get((c, k0), math.inf):
            continue
        if c in dst:
            path, at = [c], (c, k0)
            while at in back:
                at = back[at]
                path.append(at[0])
            pts = [tuple(float(G[x][i[x]]) for x in range(3)) for i in path[::-1]]
            if len(pts) == 1:
                raise No(f"{_name(a)} and {_name(b)} already touch")
            keep = [pts[0]] + [q for o, q, r in zip(pts, pts[1:], pts[2:]) if [x for x in range(3) if o[x] != q[x]] != [x for x in range(3) if q[x] != r[x]]] + [pts[-1]]
            return keep
        for k in range(3):
            for step in (-1, 1):
                i = c[k] + step
                if not 0 <= i < shape[k]:
                    continue
                e = tuple(min(c[k], i) if x == k else c[x] for x in range(3))
                if not edge[k][e]:
                    continue
                m = tuple(i if x == k else c[x] for x in range(3))
                nd = d + abs(float(G[k][i] - G[k][c[k]])) + (TURN if k0 not in (-1, k) else 0.0)
                if nd < best.get((m, k), math.inf) - 1e-9:
                    best[m, k] = nd
                    back[m, k] = (c, k0)
                    heapq.heappush(heap, (nd, m, k))
    raise No(f"no way through for an arm from {_name(a)} to {_name(b)}: keep-outs, screws or mating parts close it off")


# ---------------------------------------------------------------- one block
def _block(p, spec, n):
    if any(f["kind"] == "rib" for f in spec.get("features") or []):
        raise No("a solid block has no rib")
    pads = _pads(p, spec, n)
    for k in spec.get("keepouts") or []:
        p.keep_clear("the keep-out", {"kind": "box", "ax": 2, "pts": [k["min"][:2], k["max"][:2]], "w": [k["min"][2], k["max"][2]]})
    u, v = UV[n]
    lo, hi = MIN(*[q.lo[n] for q in pads]), MAX(*[q.hi[n] for q in pads])
    wide = p.var("fill", 0.35, 1.0)
    mid, hf = K(0.5, S(lo, hi)), f"{wide} * {K(0.5, S(hi, N(lo)))}"
    def ends(q, a):          # 0.5 mm inside a round hub: a face that only touches the cylinder leaves a seam line on the solid
        d = 0.5 if q.kind == "hub" and a != q.face.k else 0
        return S(q.lo[a], d), S(q.hi[a], -d)
    c = [[x, y, 0] for q in pads for x in ends(q, u) for y in ends(q, v)]
    p.hull("body", n, c, (S(mid, N(hf)), S(mid, hf)))
    _blend(p, spec, pads)
    body = p.adds[-1]

    def met():
        """[(space, does the block run into it at the low, high and middle sizes)]"""
        ends = [p.values({k: (v if isinstance(v, list) else [v["low"], v["high"]])[e] for k, v in p.free.items()}) for e in (0, 1)] + [p.values()]
        return [(o, [s is not None and overlap(solid2d(body, P), s) for P in ends for s in [solid2d(o["prism"], P)]]) for o in p.space]
    for low in (0.35, 0.5, 0.65, 0.8, 1.0) if wide in p.free else (1.0,):          # every clearance is a cut, and a cut must always remove something
        if wide in p.free:
            p.free[wide], p.params[wide] = [low, 1.0], (low + 1.0) / 2
        if not any(any(h) and not all(h) for _, h in met()):
            break
    if low == 1.0 and wide in p.free:
        p.free.pop(wide)
    for o, hit in met():
        if not any(hit):
            continue
        if not all(hit):
            raise No(f"the block only sometimes runs into {o['name']}")
        if o["name"].startswith("the pocket"):          # its own cut does it
            o["but"].add("body")
            continue
        o["but"].add("body")
        pr = o["prism"]
        from ._build import _json
        p.cut({**_json({"clip": None, **pr}), "mode": "cut"}, None, "body", web=False, early=True)          # before the holes, which start at the bottom of these pockets
    p.verify = True
    return None


_match, make = family("general", _variants)


def match(spec):
    other = _others(spec)
    return f"the {other} family takes these interfaces" if other else _match(spec)
