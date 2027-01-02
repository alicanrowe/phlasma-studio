"""Blocks that hold a rod, pipe, pin or bearing on a flat face: a solid block, a pillow (a ring on a foot), a saddle strap open toward the face, and a hub standing square on a flange."""
from ._build import AX, CLR, MILL_R, K, MAX, MIN, N, No, Part, S, THICK, UP, family, faces, process_ok, stated_feature, thick, through

RING = {"ring_thickness", "wall_around_bore", "wall_thickness", "wall", "hub_wall"}
LENGTH = {"block_length", "length_along_bore", "hub_length", "bearing_length", "width_along_bore"}


def _split(p, spec):
    F = faces(p, spec)
    bores = [f for f in F if f.kind == "bore"]
    base = [f for f in F if f.kind in ("bolt_pattern", "pad", "slot")]
    if len(F) < len(spec["interfaces"]) or len(bores) + len(base) < len(F):
        raise No("a block holds bores over one flat mounting face, nothing else")
    if not bores:
        raise No("there is no bore")
    if not base:
        raise No("there is no flat mounting face")
    first = next((f for f in base if f.role == "fixed"), base[0])
    for f in base:
        if (f.k, f.s) != (first.k, first.s) or f.f not in (None, first.f):
            raise No(f"{f.id} is not in the mounting plane of {first.id}")
        f.f = first.f
    if len({f.k for f in bores}) > 1:
        raise No("the bores run along different axes")
    return first, base, bores


def _open(first, bores):
    """does the bore break through the mounting face, so only a saddle over the pipe can hold it?"""
    b = bores[0]
    h = b.coord(first.k)
    return bool(b.i.get("open")) or len(bores) == 1 and h is not None and abs(h - first.f) < b.d / 2 + 0.5


def _variants(spec):
    p = Part(spec, "block")
    process_ok(spec)
    first, base, bores = _split(p, spec)
    if bores[0].k == first.k:
        if not any(f.i.get("min_length_mm") for f in bores):
            raise No("the bore runs square to the mounting face and no bore length is stated, so a flat plate does it")
        if len(bores) > 1:
            raise No("several bores run square to the mounting face")
        return [("block_hub", "a hub standing on a flange, with ribs between the screws when they help", lambda p: _hub(p, spec))]
    if any(f["kind"] == "rib" for f in spec.get("features") or []):
        raise No("it has no rib")
    if _open(first, bores):
        return [("block_saddle", "a strap over the pipe with a foot on each side; the pipe sits against the mounting face", lambda p: _saddle(p, spec))]
    for f in bores:
        h = f.coord(first.k)
        if h is not None and -first.s * (h - first.f) < f.d / 2 + p.tmin:
            raise No(f"the axis of {f.id} is {abs(h - first.f):g} mm from the mounting face, which leaves no wall under a {f.d:g} mm bore")
        # a block stands over its own face; a bore further out wants an arm. MY CHOICE of how far: one bore diameter past the face sideways, four diameters or the face's own width up
        c, m = f.k, 3 - f.k - first.k
        for a in (c, m):
            lo, hi = min((g.coord(a) or 0) + g.span(a)[0] for g in base), max((g.coord(a) or 0) + g.span(a)[1] for g in base)
            if f.coord(a) is not None and not lo - f.d <= f.coord(a) <= hi + f.d:
                raise No(f"{f.id} does not stand over the mounting face")
        wide = max(g.span(a)[1] - g.span(a)[0] for g in base for a in (c, m))
        if h is not None and abs(h - first.f) > max(4 * f.d, wide):
            raise No(f"{f.id} is {abs(h - first.f):g} mm from the mounting face, too far for a block")
    return [("block_pillow", "a ring around each bore carried by a web on a foot, the lightest form", lambda p: _par(p, spec, False)),
            ("block_solid", "one solid block, the stiffest form and the least machining", lambda p: _par(p, spec, True))]


def _common(p, spec):
    first, base, bores = _split(p, spec)
    k, c = first.k, bores[0].k
    return first, base, bores, k, c, 3 - k - c, first.f, -first.s


def _place(first, bores, axes):
    for f in bores:
        for a in axes:
            if f.coord(a) is None:
                f.set(a, first.coord(a) or 0.0, "position not stated; centred on the mounting face")


def _bore(p, f):
    p.register(f.i, f.at(), **f.fill)
    through(p, f)


def _base_span(base, a, e):
    return S(MIN(*[S(f.coord(a), f.span(a)[0]) for f in base]), N(e)), S(MAX(*[S(f.coord(a), f.span(a)[1]) for f in base]), e)


def _skirt(p, first, front, up, span, r):
    p.skirt("the root fillet", front, up, first.k, [span[a][0] for a in first.uv], [span[a][1] for a in first.uv], r)


def _par(p, spec, solid):
    first, base, bores, k, c, m, pa, up = _common(p, spec)
    _place(first, base + bores, (c, m))
    ids, bids = [f.id for f in base], [f.id for f in bores]
    d = max(f.d for f in bores)
    need = max([f.i.get("min_length_mm") or 0.0 for f in bores])
    ring = p.var("ring", max(p.tmin, 0.12 * d), max(0.8 * d, 4 * p.tmin), RING, bids, wall=True)
    L = p.var("length", max(need, 2 * p.tmin, 0.25 * d), max(1.5 * need, 2.0 * d, 20.0), LENGTH, bids)
    low = max([p.tmin] + [f.tneed for f in base])
    tb = None
    if not solid:
        reach = max([abs(f.coord(k) - pa) for f in bores if f.coord(k) is not None] + [d])
        tb = p.var("t_base", low, max(thick(spec, reach, max(f.span(c)[1] - f.span(c)[0] for f in base), p.tmin), 1.5 * low), THICK - RING, ids, wall=True)
    for f in bores:
        if f.coord(k) is None:          # the lowest bore the ring allows; a tapped hole under it needs its thread depth
            under = max([0.0] + [g.tneed + p.tmin for g in base if g.tap])
            f.set(k, S(pa, K(up, UP(S(MAX(S(ring, 0.5), under), f.d / 2)))), "height of the bore not stated; the lowest place that leaves its wall")
    e1, e2 = p.var("e_along", 0.0, 8.0), p.var("e_across", 0.0, max(8.0, 0.4 * d))
    b0c, b1c = _base_span(base, c, e1)
    b0m, b1m = _base_span(base, m, e2)
    hub = [(S(f.f, K(-0.5, L)), S(f.f, K(0.5, L))) for f in bores]
    c0, c1 = MIN(*[h[0] for h in hub]), MAX(*[h[1] for h in hub])
    circ = [[f.coord(m), f.coord(k), UP(S(f.d, K(2, ring)))] for f in bores]
    swap = (lambda q: q) if m < k else (lambda q: [[y, x, z] for x, y, z in q])
    left, right = MIN(*[S(x[0], K(-0.5, x[2])) for x in circ]), MAX(*[S(x[0], K(0.5, x[2])) for x in circ])
    far = (MAX if up > 0 else MIN)(*[S(x[1], K(up / 2, x[2])) for x in circ])
    if solid:
        top = S(pa, K(up, UP(S(K(up, S(far, N(pa))), p.var("e_top", 0.0, 6.0)))))
        p.exact.add(k)
        a, b = [0] * 3, [0] * 3
        a[c], b[c], a[m], b[m] = MIN(c0, b0c), MAX(c1, b1c), MIN(left, b0m), MAX(right, b1m)
        a[k], b[k] = (pa, top) if up > 0 else (top, pa)
        p.box("block", a, b)
        p.corner_of.append(("block", k, ids))
        p.stretch = {c: ("both", ("block",)), m: ("both", ("block",)), k: ("hi" if up > 0 else "lo", ("block",))}
        H = K(up, S(top, N(pa)))
        seat = p.var("t_seat", low, max(1.5 * low, 12.0), THICK - RING, ids)
        for f in base:
            if f.tap:
                f.make(None, others=base + bores, depth=MIN(f.blind or 2.0 * f.tneed, S(H, -p.tmin)))
            elif f.kind == "pad":
                f.make(seat, others=base + bores)
            else:          # the screw goes in from the top down to a seat, in an open pocket
                f.make(seat, others=base + bores, pocket=H)
    else:
        foot = p.var("web_foot", -0.35 * d, max(d, 10.0))          # how much wider (or narrower) than the ring the web is at the foot, each side
        zb = S(pa, K(up / 2, tb))
        a, b = [0] * 3, [0] * 3
        a[c], b[c], a[m], b[m] = MIN(c0, b0c), MAX(c1, b1c), MIN(b0m, left), MAX(b1m, right)
        a[k], b[k] = (pa, S(pa, tb)) if up > 0 else (S(pa, N(tb)), pa)
        p.box("foot", a, b)
        p.corner_of.append(("foot", k, ids))
        p.stretch = {c: ("both", ("foot",)), m: ("both", ("foot",))}
        mid = K(0.5, S(left, right))
        half = MIN(S(K(0.5, S(right, N(left))), foot), S(mid, N(a[m])), S(b[m], N(mid)))
        p.hull("ring", c, swap(circ + [[S(mid, N(half)), zb, 0], [S(mid, half), zb, 0]]), (c0, c1))
        r = p.var("r", MILL_R if p.proc in ("cnc", None) else 0.5, max(3.0, 0.15 * d), {"fillet_r", "fillet"}, ids + bids)
        fix = stated_feature(p, "fillet", r, ids + bids)
        p.fillet("foot", "ring", r, optional=not fix)
        _skirt(p, first, S(pa, K(up, tb)), up, {m: (S(mid, N(half)), S(mid, half)), c: (c0, c1)}, r)
        for f in base:
            if f.tap:          # the thread may run up into the web, but not into a bore
                f.make(None, others=base + bores, depth=MAX(tb, f.tneed))
            else:
                f.make(tb, others=base + bores)
    for f in bores:
        _bore(p, f)
    return None


def _saddle(p, spec):
    first, base, bores, k, c, m, pa, up = _common(p, spec)
    _place(first, base + bores, (c, m))
    f = bores[0]
    ids = [g.id for g in base]
    if f.coord(k) is None:
        f.set(k, S(pa, up * f.d / 2), "the pipe lies on the mounting face")
    for g in base:
        if g.tap:
            raise No(f"{g.id}: a saddle is held down by screws through its feet, not by threads in them")
    q = f.coord(m)
    sides = {(g.coord(m) + x[g.uv.index(m)]) > q for g in base for x in g.pts}
    if len(sides) < 2:
        raise No("a saddle needs a screw on each side of the pipe")
    need = f.i.get("min_length_mm") or 0.0
    ring = p.var("ring", p.tmin, max(0.25 * f.d, 4 * p.tmin), RING | THICK, [f.id], wall=True)
    low = max([p.tmin] + [g.tneed for g in base])
    tb = p.var("t_foot", low, max(0.25 * f.d, 10.0, 1.5 * low), THICK, ids, wall=True)
    L = p.var("length", max(need, max(g.span(c)[1] - g.span(c)[0] for g in base)), max(1.5 * need, 1.5 * f.d, 30.0), LENGTH | {"width"}, [f.id])
    e = p.var("e_across", 0.0, 8.0)
    lo, hi = S(f.f, K(-0.5, L)), S(f.f, K(0.5, L))
    D = UP(S(f.d, K(2, ring)))
    b0, b1 = _base_span(base, m, e)
    a, b = [0] * 3, [0] * 3
    a[c], b[c], a[m], b[m] = lo, hi, b0, b1
    a[k], b[k] = (pa, S(pa, tb)) if up > 0 else (S(pa, N(tb)), pa)
    p.box("feet", a, b)
    p.corner_of.append(("feet", k, ids))
    swap = (lambda r: r) if m < k else (lambda r: [[y, x, *z] for x, y, *z in r])
    p.hull("arch", c, swap([[q, f.coord(k), D], [S(q, K(-0.5, D)), pa, 0], [S(q, K(0.5, D)), pa, 0]]), (lo, hi))["clip"] = (1 if m < k else 0, up, pa)
    p.stretch = {c: ("both", ("feet", "arch")), m: ("both", ("feet",))}
    if AX[c] in (spec.get("size_mm") or {}):          # the overall size along the pipe is the strap's own length
        v = spec["size_mm"][AX[c]]
        x = v.get("eq") or min(max(p.free[L][1] if L in p.free else 0, v.get("min", 0)), v.get("max", 1e9))
        if L in p.free and x >= p.free[L][0]:
            if v.get("eq"):
                p.free.pop(L)
                p.params[L] = x
            else:
                p.free[L] = [max(p.free[L][0], v.get("min", 0)), x]
        p.stretch.pop(c)
    r = p.var("r", MILL_R if p.proc in ("cnc", None) else 0.5, max(3.0, 0.12 * f.d), {"fillet_r", "fillet"}, ids + [f.id])
    fix = stated_feature(p, "fillet", r, ids + [f.id])
    p.fillet("feet", "arch", r, optional=not fix)
    _skirt(p, first, S(pa, K(up, tb)), up, {m: (S(q, K(-0.5, D)), S(q, K(0.5, D))), c: (lo, hi)}, r)
    for g in base:
        g.make(tb, others=base + bores)
    _bore(p, f)
    s = [0] * 3
    t = [0] * 3
    s[c], t[c], s[m], t[m] = S(lo, -1.0), S(hi, 1.0), S(q, -f.d / 2), S(q, f.d / 2)
    s[k], t[k] = (S(pa, -1.0), f.coord(k)) if up > 0 else (f.coord(k), S(pa, 1.0))
    p.cut({"type": "box", "mode": "cut", "min": s, "size": [S(y, N(x)) for x, y in zip(s, t)]}, None, f.id, web=False)
    p.ifs[f.id]["open"] = ("-" if up > 0 else "+") + AX[k]
    p.assume(f"{f.id}.open", p.ifs[f.id]["open"], "the bore meets the mounting face, so it is a half round open toward that face and the face closes it")
    return None


def _hub(p, spec):
    first, base, bores = _split(p, spec)
    f, k, pa, up = bores[0], first.k, first.f, -first.s
    _place(first, base + bores, first.uv)
    if f.f is None:
        f.set(k, pa, "the bore starts at the mounting face")
    ids = [g.id for g in base]
    low = max([p.tmin] + [g.tneed for g in base])
    need = f.i["min_length_mm"]
    hi = thick(spec, need, max(g.span(a)[1] - g.span(a)[0] for g in base for a in g.uv), p.tmin)
    tb = p.var("t_base", low, max(hi, 1.5 * low), THICK, ids, wall=True)
    ring = p.var("ring", max(p.tmin, 0.1 * f.d), max(0.8 * f.d, 4 * p.tmin), RING, [f.id], wall=True)
    L = p.var("length", need, 1.25 * need, LENGTH, [f.id])
    e = p.var("e_base", 0.0, 10.0)
    u, v = first.uv
    D = UP(S(f.d, K(2, ring)))
    lo = [MIN(_base_span(base, a, e)[0], S(x, K(-0.5, D))) for a, x in zip((u, v), f.c)]
    hi_ = [MAX(_base_span(base, a, e)[1], S(x, K(0.5, D))) for a, x in zip((u, v), f.c)]
    p.plate("foot", first, tb, lo, hi_)
    p.stretch = {u: ("both", ("foot",)), v: ("both", ("foot",))}
    top = S(pa, K(up, L))
    w = (S(pa, K(up / 2, tb)), top) if up > 0 else (top, S(pa, K(up / 2, tb)))
    c = f.at()
    p.cyl("hub", k, c, D, w)
    r = p.var("r", MILL_R if p.proc in ("cnc", None) else 0.5, max(3.0, 0.1 * f.d), {"fillet_r", "fillet"}, ids + [f.id])
    fix = stated_feature(p, "fillet", r, ids + [f.id])
    p.fillet("foot", "hub", r, optional=not fix)
    _skirt(p, first, S(pa, K(up, tb)), up, {a: (S(x, K(-0.5, D)), S(x, K(0.5, D))) for a, x in zip((u, v), f.c)}, r)
    rib = any(x["kind"] == "rib" for x in spec.get("features") or [])
    on = p.var("ribs", 1 if rib else 0, 1, whole=True)
    tr = p.var("t_rib", p.tmin, max(3 * p.tmin, 0.3 * f.d), {"rib_thickness", "gusset_thickness"}, ids + [f.id], wall=True)
    stated_feature(p, "rib", tr, ids + [f.id], keep_if_null=True)
    zb, zt = S(pa, K(up / 2, tb)), S(pa, K(up * 0.85, L))
    for j, a in enumerate((u, v)):
        o = (u, v)[1 - j]
        for n, (edge, s) in enumerate(((lo[j], -1), (hi_[j], 1))):
            x0, x1 = S(f.c[j], K(s * 0.5, S(f.d, ring))), S(edge, -s * 1.0)
            tri = [[x0, zb], [x1, zb], [x0, zt]]
            p.poly(f"rib_{AX[a]}{n + 1}", o, tri if a < k else [[y, x] for x, y in tri], (S(f.c[1 - j], K(-0.5, tr)), S(f.c[1 - j], K(0.5, tr))), skip=on)
    for g in base:
        g.make(tb, others=base + bores)
    _bore(p, f)
    return None


match, make = family("block", _variants)
