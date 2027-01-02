"""Plates joined by upright walls: clevises and U brackets (a base with two facing ears), Z and C offset brackets (two parallel faces at different heights) and hat saddles (a raised face
between two feet)."""
import math

from ..matdb import MATERIALS
from .angle import CUTTER
from ._build import AX, bend, CLR, MILL_R, hole_to_bend, K, MAX, MIN, N, No, Part, S, THICK, UV, family, faces, process_ok, sheet_r, stated_feature, thick, through, UP

GAP = {"gap", "ear_gap", "clevis_gap", "fork_gap", "slot_width", "inside_width", "jaw_width", "opening", "inner_width", "ears_gap"}
EAR = {"ear_thickness", "wall_thickness", "wall", "thickness", "arm_thickness", "web_thickness", "plate_thickness", "side_thickness"}


def _split(p, spec):
    F = faces(p, spec)
    if len(F) < len(spec["interfaces"]):
        raise No("a U, Z or hat bracket holds flat faces, holes, pegs and pin bores, not a cavity")
    flat = [f for f in F if f.kind != "bore"]
    first = next((f for f in flat if f.role == "fixed"), None) or (flat[0] if flat else None)
    if first is None:
        raise No("no flat face to build the base on")
    return F, first


def _variants(spec):
    p = Part(spec, "channel")
    process_ok(spec, sheet=True)
    sheet = spec.get("process") == "sheet"
    if sheet and any(f["kind"] in ("rib", "fillet") for f in spec.get("features") or []):
        raise No("a bent sheet part has bends, not ribs or milled fillets")
    F, first = _split(p, spec)
    axes = {f.k for f in F}
    if len(axes) > 2:
        raise No("the faces point along three axes")
    side = [f for f in F if f.k != first.k]
    if side:
        if len(side) == 1 and side[0].kind != "bore":
            raise No("one face square to the base is an L, not a U")
        if sheet and any(f.kind == "bore" for f in side):
            raise No("the ring around a pin bore is not made here in bent sheet; say cnc, or give the ears as flat faces")
        if all(f.kind == "bore" for f in side):
            _ears_of_bores(p, side)
            return [("channel_clevis", "a base with two tapered ears that hold the pin in double shear", lambda p: _u(p, spec))]
        if {f.s for f in side if f.kind != "bore"} != {1, -1} and not _gap_stated(spec):
            raise No("the faces square to the base all look the same way, so there is no second wall")
        return [("channel_u", "a base with a wall for each of the two facing sides", lambda p: _u(p, spec))]
    if _gap_stated(spec) and all(f.s == first.s or f.f is None for f in F if f.kind != "bore"):
        return [("channel_u", "a base with a wall on each side of the stated gap", lambda p: _u(p, spec))]
    planes = {round(f.f, 4) if f.f is not None else None for f in F if f.kind != "bore"}
    if None in planes and len(planes) > 1:
        raise No("the offset between the two parallel faces is not stated")
    if len(planes) != 2:
        raise No("all faces lie in one plane" if len(planes) == 1 else "the parallel faces lie at more than two heights")
    rib = any(f["kind"] == "rib" for f in spec.get("features") or [])
    return ([] if rib else [("channel_offset", "two parallel plates joined by an upright wall", lambda p: _z(p, spec, False))]) + ([] if sheet else [
        ("channel_offset_gussets", "two parallel plates and a wall, stiffened by gussets along both sides", lambda p: _z(p, spec, True))])


def _gap_stated(spec):
    return any(d["what"] in GAP for d in spec.get("stated_dims") or [])


def _ears_of_bores(p, B):
    """-> "one" (a bore through both ears, the gap is stated) or "two" (a bore interface per ear)"""
    gap = _gap_stated(p.spec)
    if len(B) == 1:
        if not gap:
            raise No(f"{B[0].id} is one bore and no gap between two ears is stated")
        return "one"
    if len(B) > 2:
        raise No("more than two bores square to the base")
    a, b = B
    if any(abs((a.coord(x) or 0) - (b.coord(x) or 0)) > 1e-6 for x in a.uv):
        raise No("the two bores square to the base are not in line, so they are not the ears of one pin")
    if not gap and (a.f is None or b.f is None or a.f == b.f):
        raise No("neither the gap between the ears nor where each ear stands is stated")
    return "two"


def _one_sheet(p, drop, names, ids, low):
    """the single thickness of a bent part, in place of the separate ones"""
    for n in drop:
        p.params.pop(n, None)
        p.free.pop(n, None)
        p.walls.remove(n)
    p.used_dims.clear() if drop else None          # read again under the one name
    p.dim(GAP, ids)
    return p.var("t", low, max(6.0, low), names, ids, wall=True)          # 6 mm: about the thickest plate a job shop bends. MY CHOICE


def _u(p, spec):
    F, first = _split(p, spec)
    k = first.k
    base, side = [f for f in F if f.k == k], [f for f in F if f.k != k]
    size = spec.get("size_mm") or {}
    # which way the walls face when no interface says so: across the face axis the request gives no length for, else the second
    c = side[0].k if side else next((a for a in first.uv[::-1] if AX[a] not in size), first.uv[1])
    m = 3 - k - c
    pa, up = first.f, -first.s
    floor = [f for f in base if f.kind != "bore" and f.s != first.s]          # what sits on the inside of the base
    if any(f.f is not None for f in floor):
        raise No(f"{floor[0].id} is at a stated height over the base, which the base's thickness would have to meet")
    base = [f for f in base if f not in floor]
    for f in base:
        if f.kind != "bore" and (f.s != first.s or f.f not in (None, pa)):
            raise No(f"{f.id} is not in the plane of the base, {first.id}")
        f.f = pa
    for f in F:
        for a in (c, m):
            if a != f.k and f.coord(a) is None:
                f.set(a, first.coord(a) or 0.0, "position not stated; centred on the base")
    bores = bool(side) and all(f.kind == "bore" for f in side)
    ids = [f.id for f in base]
    gap = p.dim(GAP, [f.id for f in F])
    reach = max([abs(f.coord(k) - pa) for f in side if f.coord(k) is not None] + [20.0, *([gap[0] / 2] if gap else [])])
    hi = thick(spec, reach, max(f.span(m)[1] - f.span(m)[0] for f in F), p.tmin)
    lowb = max([p.tmin] + [f.tneed for f in base])
    te = p.var("t_ear", p.tmin, max(hi, 0.8 * side[0].d if bores else 0), EAR, [f.id for f in side], wall=True)
    sheet = spec.get("process") == "sheet"
    if sheet:
        tb = _one_sheet(p, [te], THICK | EAR, [f.id for f in F], max([lowb] + [f.tneed for f in side]))
        te, r, fix = tb, sheet_r(p, tb, [f.id for f in F]), False
    else:
        tb = p.var("t_base", lowb, max(hi, 1.5 * lowb), THICK, ids, wall=True)
        r = p.var("r", MILL_R if p.proc in ("cnc", None) else 1.0, max(3.0, min(10.0, 0.2 * reach)), {"fillet_r", "fillet"}, ids)
        fix = stated_feature(p, "fillet", r, [f.id for f in F])
    top = S(pa, K(up, tb))          # inner face of the base
    ears = []          # (id, [lo, hi] along c, faces)
    if bores:
        kind = _ears_of_bores(p, side)
        d = max(f.d for f in side)
        ring = p.var("ring", max(p.tmin, 0.15 * d), max(1.2 * d, 4 * p.tmin), {"ring_thickness", "wall_around_bore"}, [f.id for f in side], wall=True)
        D = UP(S(d, K(2, ring)))
        for f in side:
            if f.coord(k) is None:
                f.set(k, S(pa, K(up, UP(S(tb, r, K(0.5, D), 1.0)))), "pin height not stated; the lowest place that leaves the ring around the bore clear of the base")
        if gap:
            g = gap[0]
            if gap[1] != "eq":
                raise No(f"the gap between the ears is only limited ({gap[1]} {g:g}), not stated")
            known = [f.f for f in side if f.f is not None]
            mid = known[0] if kind == "one" and known else sum(known) / 2 if len(known) == 2 else first.coord(c)
            if kind == "one":
                if side[0].f is None:
                    side[0].set(c, mid, "the middle of the gap between the ears")
                elif abs(side[0].f - (first.coord(c) or 0)) > g / 2 + 1e-6:
                    mid = first.coord(c)
            ivs = [[S(mid, -g / 2, N(te)), S(mid, -g / 2)], [S(mid, g / 2), S(mid, g / 2, te)]]
            if kind == "two":
                side.sort(key=lambda f: (f.f is not None and f.f > mid, f.s))
                for f, iv in zip(side, ivs):
                    want = K(0.5, S(*iv))
                    if f.f is None or not p.now(iv[0]) - 1e-6 <= f.f <= p.now(iv[1]) + 1e-6:
                        f.set(c, want, "middle of its ear")
        else:
            side.sort(key=lambda f: f.f)
            ivs = [[S(f.f, K(-0.5, te)), S(f.f, K(0.5, te))] for f in side]
        for f in side:
            need = f.i.get("min_length_mm")
            if need:
                lo = need / 2 if kind == "one" else need
                if te not in p.free and p.params[te] < lo:
                    raise No(f"{f.id} needs {lo:g} mm of bore per ear but the ear is stated {p.params[te]:g} mm thick")
                if te in p.free:
                    p.free[te] = [max(p.free[te][0], lo), max(p.free[te][1], 1.5 * lo)]
        h, q = side[0].coord(k), side[0].coord(m)
        foot = p.var("ear_foot", 0.0, max(reach, d))          # how much wider the ear gets at the base
        for n, iv in enumerate(ivs):
            lo, hi_ = S(q, K(-0.5, D), N(foot)), S(q, K(0.5, D), foot)
            z = S(pa, K(up / 2, tb))
            pts = [[q, h, D], [lo, z, 0], [hi_, z, 0]]
            p.hull(f"ear_{n + 1}", c, [x if m < k else [x[1], x[0], x[2]] for x in pts], iv)
            ears.append((f"ear_{n + 1}", iv, lo, hi_))
    else:
        e = p.var("e_ear", 0.0, max(6.0, 0.3 * reach))
        if gap and gap[1] != "eq":
            raise No(f"the gap between the walls is only limited ({gap[1]} {gap[0]:g}), not stated")
        cc = first.coord(c)
        for f in floor:
            f.set(k, top, "height not stated; on the inside of the base")
        for s in (-1, 1):
            G = [f for f in side if f.kind != "bore" and f.s == s]
            at = {f.f for f in G if f.f is not None}
            if len(at) > 1:
                raise No(f"the faces looking {'+' if s > 0 else '-'}{AX[c]} are not in one plane")
            if gap:
                x = S(cc, s * gap[0] / 2, K(s, te))
                if at:
                    p.never(f"the stated gap of {gap[0]:g} mm: {G[0].id} sits elsewhere", f"abs({S(x, -at.pop())}) + -0.001")
                for f in G:
                    f.set(c, x, "the outside of its wall, set by the gap and the wall's thickness")
            elif not at:
                raise No(f"where the wall with {G[0].id} stands is not stated" if G else "only one wall has a place")
            else:
                x = at.pop()
                G += [f for f in side if f.kind == "bore" and f.f is not None and abs(f.f - x) < abs(f.f - next(o.f for o in side if o.kind != "bore" and o.s == -s and o.f is not None))]
            if not G:          # a bare wall: as high as the stated size, else half the gap
                hz = size.get(AX[k], {})
                v = hz.get("eq") or hz.get("max") or hz.get("min") or gap[0] / 2
                if not hz:
                    p.assume("wall_height", v, "how high the walls are is not stated; MY CHOICE half the gap")
                far = S(pa, up * v)
                iv = [S(x, N(te)), x] if s > 0 else [x, S(x, te)]
                lo, hi_ = MIN(*[S(f.coord(m), f.span(m)[0]) for f in base]), MAX(*[S(f.coord(m), f.span(m)[1]) for f in base])
                a, b = [0] * 3, [0] * 3
                a[c], b[c], a[m], b[m] = iv[0], iv[1], lo, hi_
                a[k], b[k] = (pa, far) if up > 0 else (far, pa)
                p.box(f"ear_{len(ears) + 1}", a, b)
                ears.append((f"ear_{len(ears) + 1}", iv, lo, hi_))
                continue
            low = max(f.tneed for f in G)
            if p.now(te) < low or te in p.free and p.free[te][0] < low:
                if te not in p.free:
                    raise No(f"{G[0].id} needs a wall of {low:g} mm but it is stated {p.params[te]:g} mm")
                p.free[te] = [low, max(p.free[te][1], 1.5 * low)]
            for f in G:
                f.f = x
                if f.coord(k) is None:
                    f.set(k, S(pa, K(up, UP(S(tb, r, K(1, S(r, K(2.5, tb))) if sheet else CLR, max(-f.span(k)[0], f.head / 2))))), "height not stated; just clear of the base")
            iv = [S(x, N(te)), x] if s > 0 else [x, S(x, te)]
            far = (MAX if up > 0 else MIN)(*[S(f.coord(k), f.span(k)[1 if up > 0 else 0]) for f in G])
            far = S(far, K(up, e))
            lo, hi_ = MIN(*[S(f.coord(m), f.span(m)[0]) for f in G]), MAX(*[S(f.coord(m), f.span(m)[1]) for f in G])
            a, b = [0] * 3, [0] * 3
            a[c], b[c], a[m], b[m] = iv[0], iv[1], lo, hi_
            a[k], b[k] = (pa, far) if up > 0 else (far, pa)
            n = len(ears) + 1
            p.box(f"ear_{n}", a, b)
            p.corner_of.append((f"ear_{n}", c, [f.id for f in G]))
            ears.append((f"ear_{n}", iv, lo, hi_))
    ec, em = p.var("e_base", 0.0, 8.0), p.var("e_base2", 0.0, max(6.0, 0.3 * reach))
    a, b = [0] * 3, [0] * 3
    a[c] = S(MIN(*[S(f.coord(c), f.span(c)[0]) for f in base], *[x[1][0] for x in ears]), N(ec))
    b[c] = S(MAX(*[S(f.coord(c), f.span(c)[1]) for f in base], *[x[1][1] for x in ears]), ec)
    a[m] = S(MIN(*[S(f.coord(m), f.span(m)[0]) for f in base + floor], *[x[2] for x in ears]), N(em))
    b[m] = S(MAX(*[S(f.coord(m), f.span(m)[1]) for f in base + floor], *[x[3] for x in ears]), em)
    a[k], b[k] = (pa, top) if up > 0 else (top, pa)
    if sheet:          # one strip: the base ends at the walls, and all three share one width
        need = a[c], b[c]
        a[c], b[c] = ears[0][1][0], ears[1][1][1]
        for e, x in enumerate((a[c], b[c])):
            p.never("the bend: the base faces reach past the walls", p._spill(c, e, x, S(need[e], ec if e == 0 else N(ec))))
        p.free.pop(ec, None)
        p.params[ec] = 0.0
        for q in p.adds:
            if q["id"].startswith("ear_"):
                i = UV[q["ax"]].index(m) if m != q["ax"] else None
                for e, x in enumerate((a[m], b[m])):
                    if i is None:
                        q["w"][e] = x
                    else:
                        q["pts"][e][i] = x
        ears = [(x[0], x[1], a[m], b[m]) for x in ears]
    p.box("base", a, b)
    p.corner_of.append(("base", k, ids))
    p.stretch = {c: ("both", ("base",)), m: ("both", ("base",) if side else ("base", "ear_1", "ear_2"))}
    if sheet:
        p.stretch.pop(c)
        p.stretch[m] = ("both", ("base", "ear_1", "ear_2"))
    if not bores:
        p.stretch[k] = ("hi" if up > 0 else "lo", ("ear_1", "ear_2"))
    # root fillets stop short of the screw heads
    room = []
    for id, iv, *_ in ears:
        for f in base:
            for q in f.pts if f.head else ():
                y = S(f.coord(c), q[f.uv.index(c)])
                room.append(S(iv[0], N(y), -f.head / 2) if p.now(y) < p.now(iv[0]) else S(y, N(iv[1]), -f.head / 2))
    rr = r if fix or sheet or not room else p.let("r_in", MAX(0, MIN(r, *room)))
    if fix and room:
        p.never("a screw head: the stated fillet needs more room", S(r, N(MIN(*room))))
    for n, (id, iv, *_) in enumerate(ears):
        if sheet:
            c0, c1 = list(a), list(b)
            c0[c], c1[c] = iv
            bend(p, "base", id, c0, c1, m, tb, r)
            for f in base:
                hole_to_bend(p, f, c, iv[n], tb, r)
            for f in side:
                if (f.s > 0) == bool(n):
                    hole_to_bend(p, f, k, pa, tb, r)
        else:
            p.fillet("base", id, rr, optional=not fix)
    for f in base + floor:
        f.make(tb, others=F)
    if bores:          # the pin passes both ears
        for f in side:
            p.register(f.i, f.at(), **f.fill)
        if len({f.d for f in side}) == 1:
            through(p, side[0])
        else:
            for f, iv in zip(side, ivs):          # two bore sizes: each ear its own, drilled from outside
                at, s = [0, 0, 0], iv is ivs[0]
                at[c], at[k], at[m] = iv[0] if s else iv[1], f.coord(k), f.coord(m)
                p.cut({"type": "hole_at", "at": at, "axis": ("+" if s else "-") + AX[c], "d": f.d, "depth": S(te, 0.2)}, {"kind": "cyl", "ax": c, "pts": [[*f.c, f.d]], "w": list(iv)}, f.id)
        # the thing the pin holds: as wide as the gap, as round as the ring
        p.keep_clear("the part held between the ears", {"kind": "cyl", "ax": c, "pts": [[*side[0].c, D]], "w": [ivs[0][1], ivs[1][0]]})
    else:
        for f in side:
            f.make(te, others=F)
    return None


# ---------------------------------------------------------------- offset plates
def _z(p, spec, gussets):
    F, first = _split(p, spec)
    k, pa = first.k, first.f
    A = [f for f in F if f.kind != "bore" and abs(f.f - pa) < 1e-4]
    B = [f for f in F if f.kind != "bore" and f not in A]
    pb = B[0].f
    for f in F:
        if f.kind == "bore":
            if f.f is None or min(abs(f.f - pa), abs(f.f - pb)) > 1e-4:
                raise No(f"which of the two plates the bore {f.id} goes through is not stated")
            (A if abs(f.f - pa) < 1e-4 else B).append(f)
    for L in (A, B):
        if len({f.s for f in L if f.kind != "bore"}) > 1:
            raise No(f"{' and '.join(f.id for f in L)} are in one plane but face opposite ways")
    sa, sb = first.s, next(f.s for f in B if f.kind != "bore")
    for f in F:
        for a in f.uv:
            if f.coord(a) is None:
                if f is not first and a == f.uv[0]:
                    raise No(f"how far {f.id} is from {first.id} along {AX[a]} is not stated")
                f.set(a, first.coord(a) or 0.0, "position not stated; in line with the fixed face")
    up = 1 if pb > pa else -1
    if up == sa:
        raise No(f"{B[0].id} lies behind the face that {first.id} touches")
    # the direction the plates are apart in
    def spans(L, a):
        q = [(f.coord(a) + x[f.uv.index(a)] + e * (max(f.need, f.head / 2) + f.half[f.uv.index(a)])) for f in L for x in f.pts for e in (-1, 1)]
        return min(q), max(q)
    sep = {a: max(spans(B, a)[0] - spans(A, a)[1], spans(A, a)[0] - spans(B, a)[1]) for a in first.uv}
    straddle = {a: _feet(A, a, spans(B, a)) for a in first.uv}
    m = next((a for a in first.uv if straddle[a]), None) if max(sep.values()) < p.tmin else None
    hat = m is not None
    if not hat:
        m = max(first.uv, key=lambda a: sep[a])
    w = 3 - k - m
    feet = straddle[m] if hat else [spans(A, m)]
    b0, b1 = spans(B, m)
    off, width = abs(pb - pa), max(spans(A, w)[1], spans(B, w)[1]) - min(spans(A, w)[0], spans(B, w)[0])
    reach = max(b1, *[f[1] for f in feet]) - min(b0, *[f[0] for f in feet])
    hi = thick(spec, reach, width, p.tmin)
    lA, lB = (max([p.tmin] + [f.tneed for f in L]) for L in (A, B))
    idA, idB = [f.id for f in A], [f.id for f in B]
    sheet = spec.get("process") == "sheet"
    if sheet:
        tA = tB = tw = _one_sheet(p, [], THICK | {"web_thickness"}, idA + idB, max(lA, lB))
        r, fix = sheet_r(p, tA, idA + idB), False
    tA = tA if sheet else p.var("t_fixed", lA, min(max(hi, 1.5 * lA), max(lA, 0.45 * off)), THICK, idA, wall=True)
    tB = tB if sheet else p.var("t_load", lB, min(max(hi, 1.5 * lB), max(lB, 0.45 * off)), THICK, idB, wall=True)
    tw = tw if sheet else p.var("t_web", p.tmin, hi, {"web_thickness", "wall_thickness", "thickness"}, idA + idB, wall=True)
    if not sheet:
        r = p.var("r", MILL_R if p.proc in ("cnc", None) else 1.0, max(3.0, min(8.0, 0.25 * off)), {"fillet_r", "fillet", "inside_radius"}, idA + idB)
        fix = stated_feature(p, "fillet", r, [f.id for f in F])
    rr = r
    ew, ef = p.var("e_width", 0.0, max(8.0, 0.4 * width)), p.var("e_end", 0.0, 8.0)
    tg, side = None, 0.0
    if gussets:
        tg = p.var("t_rib", p.tmin, max(3 * p.tmin, 0.2 * width), {"rib_thickness", "gusset_thickness"}, idA + idB, wall=True)
        stated_feature(p, "rib", tg, [f.id for f in F], keep_if_null=True)
        g = p.var("g", 0.35, 0.95)
        if p.proc in ("cnc", None) and (MATERIALS.get(spec.get("material")) or {}).get("family") != "wood":          # milled between the gussets, so those corners are round: see CUTTER in angle.py
            side = float(max(3, math.ceil(0.95 * off / CUTTER)))
    def wide(e):
        v = []
        for f in F:
            i = f.uv.index(w)
            edge = (f.span(w)[e], (1 if e else -1) * (max(abs(x[i]) for x in f.pts) + f.head / 2))
            v.append(S(f.coord(w), (MAX if e else MIN)(edge[0], S(edge[1], *((tg, side) if e else (N(tg), -side))) if gussets and f.head else edge[0])))
        return S((MAX if e else MIN)(*v), ew if e else N(ew))
    w0, w1 = p.let("w_lo", wide(0)), p.let("w_hi", wide(1))
    inA, inB = S(pa, K(-sa, tA)), S(pb, K(-sb, tB))
    A_, B_ = sorted((pa, inA), key=p.now), sorted((pb, inB), key=p.now)

    def slab(id, m0, m1, iv):
        a, b = [0] * 3, [0] * 3
        a[m], b[m], a[k], b[k], a[w], b[w] = m0, m1, iv[0], iv[1], w0, w1
        p.box(id, a, b)
    webs = []
    for n, (f0, f1) in enumerate(feet):
        q = 1 if (b0 + b1) > (f0 + f1) else -1          # the way from this foot to the raised plate
        near, far = (f1, b0) if q > 0 else (f0, b1)
        room = q * (far - near)
        if room >= p.tmin + 1.0:
            x = p.var(f"web_at_{n + 1}", 0.0, 1.0)
            start = S(near, K(q, f"{x} * max(0, {S(room, N(tw))})"))
            p.never("the screws on either side of it: the plates are too close for this wall", S(tw, -room, -1e-3))
        elif hat:
            raise No("there is no room for a wall between the raised face and its feet")
        else:          # one above the other: the wall goes past both, a C
            q = 1
            start = max(f1, b1)
        end = S(start, K(q, tw))
        lo, hi_ = (start, end) if q > 0 else (end, start)
        out = S(f0, N(ef)) if q > 0 else S(f1, ef)
        slab(f"foot_{n + 1}", *((out, hi_) if q > 0 else (lo, out)), A_)
        ends = [x for x in (A_[0], B_[0])], [x for x in (A_[1], B_[1])]
        slab(f"wall_{n + 1}", lo, hi_, [MIN(*ends[0]), MAX(*ends[1])])
        webs.append((n + 1, lo, hi_, q, out, room < p.tmin + 1.0))
    if hat:
        slab("top", webs[0][1], webs[1][2], B_)
        if webs[0][3] < 0:
            raise No("the raised face is not between its feet")
    else:
        _, lo, hi_, q, _, c_form = webs[0]
        tip = S(b0, N(ef)) if c_form or q < 0 else S(b1, ef)
        slab("top", *((tip, hi_) if c_form or q < 0 else (lo, tip)), B_)
    p.corner_of += [(f"foot_{x[0]}", k, idA) for x in webs] + [("top", k, idB)]
    names = tuple(a["id"] for a in p.adds)
    p.stretch = {w: ("both", names)}
    if hat:
        p.stretch[m] = ("hi", ("foot_2",))
    else:
        p.stretch[m] = ("lo" if webs[0][3] > 0 else "hi", ("foot_1",))
    # the fillets stop short of every screw head and of the other plate
    room = [S(off, N(tA), N(tB), -0.5)]
    for L in (A, B):
        for f in L:
            for q in f.pts if f.head else ():
                y = S(f.coord(m), q[f.uv.index(m)])
                room += [S(lo, N(y), -f.head / 2) if p.now(y) < p.now(lo) else S(y, N(hi_), -f.head / 2) for _, lo, hi_, *_x in webs]
    if fix and not sheet:
        p.never("a screw head or the other plate: the stated fillet needs more room", S(r, N(MIN(*room))))
    elif not sheet:
        rr = p.let("r_in", MAX(0, MIN(r, *room)))
    for x in webs if sheet else ():
        for plate, iv, L, out in ((f"foot_{x[0]}", A_, A, pa), ("top", B_, B, pb)):
            c0, c1 = [0] * 3, [0] * 3
            c0[m], c1[m], c0[k], c1[k], c0[w], c1[w] = x[1], x[2], iv[0], iv[1], w0, w1
            bend(p, plate, f"wall_{x[0]}", c0, c1, w, tA, r)
            for f in L:          # the web's outer face at this bend is the one away from the plate
                y = p.now(f.coord(m))
                hole_to_bend(p, f, m, x[2] if y < p.now(x[1]) else x[1], tA, r)
    for x in () if sheet else webs:
        p.fillet(f"foot_{x[0]}", f"wall_{x[0]}", rr, optional=not fix)
        p.fillet("top", f"wall_{x[0]}", rr, optional=not fix)
    if gussets:
        midA, midB = S(pa, K(-sa / 2, tA)), S(pb, K(-sb / 2, tB))
        for n, lo, hi_, q, out, c_form in webs:
            mid = K(0.5, S(lo, hi_))
            tris = [[[mid, midA], [S(mid, f"{g} * {S(out, N(mid))}"), midA], [mid, S(midA, f"{g} * {S(midB, N(midA))}")]]]
            if sb == -sa:
                tip = (S(b0, N(ef)) if c_form or q < 0 else S(b1, ef)) if not hat else K(0.5, S(b0, b1))
                tris.append([[mid, midB], [S(mid, f"{g} * {S(tip, N(mid))}"), midB], [mid, S(midB, f"{g} * {S(midA, N(midB))}")]])
            for j, t in enumerate(tris):
                t = t if m < k else [[y, x] for x, y in t]
                p.poly(f"gusset_{n}{'ab'[j]}1", w, t, (w0, S(w0, tg)))
                p.poly(f"gusset_{n}{'ab'[j]}2", w, t, (S(w1, N(tg)), w1))
                for i in (1, 2) if side else ():
                    p.fillet(f"gusset_{n}{'ab'[j]}{i}", ("foot_%d" % n, "top")[j], side)
                    p.fillet(f"gusset_{n}{'ab'[j]}{i}", f"wall_{n}", side)
    for f in A:
        f.make(tA, others=F)
    for f in B:
        f.make(tB, others=F)
    return None


def _feet(A, a, b):
    """the fixed holes on either side of the interval b along axis a -> [(lo, hi), (lo, hi)] or None"""
    L, R = [], []
    for f in A:
        for q in f.pts:
            x, n = f.coord(a) + q[f.uv.index(a)], max(f.need, f.head / 2) + f.half[f.uv.index(a)]
            (L if x < (b[0] + b[1]) / 2 else R).append((x - n, x + n))
    if not L or not R:
        return None
    L, R = (min(x[0] for x in L), max(x[1] for x in L)), (min(x[0] for x in R), max(x[1] for x in R))
    return [L, R] if L[1] < b[0] and R[0] > b[1] else None


match, make = family("channel", _variants)
