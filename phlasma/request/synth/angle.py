"""Two perpendicular faces: an L bracket, plain, with a middle rib or with two side gussets.

Leg A carries the faces of the first normal (the fixed one), leg B those of the other. Both legs span one common width. The corner is where the two contact planes meet; a rib fills the inside
of the L, so it is offered only when that side is free (the mating parts are then on the outside of both legs)."""
from ._build import arm_end, AX, bend, CLR, hole_to_bend, THICK, K, MAX, MIN, N, No, Part, S, family, faces, process_ok, sheet_r, thick


def _legs(p, spec):
    """the interfaces sorted into two perpendicular legs, unknown coordinates filled"""
    F = faces(p, spec)
    if len(F) < len(spec["interfaces"]):
        raise No("an L bracket holds flat faces, holes, slots, bores through a leg and pegs, not a cavity")
    # a bore goes through whichever leg shares its axis; its normal's sign says nothing about the side
    flat = [f for f in F if f.kind != "bore"]
    first = next((f for f in flat if f.role == "fixed"), flat[0] if flat else None)
    if first is None:
        raise No("no flat face to start a leg from")
    A, B = [f for f in F if f.k == first.k], [f for f in F if f.k != first.k]
    if not B:
        raise No("all faces point along one axis; an L bracket needs two perpendicular faces")
    if len({f.k for f in B}) > 1:
        raise No("the faces point along three axes; an L bracket has two")
    return first, A, B


def _leg_plane(p, L, lead):
    """one contact plane for a leg: every face on it must agree in side and plane"""
    flat = [f for f in L if f.kind != "bore"]
    for f in flat:
        if f.s != lead.s:
            raise No(f"{f.id} and {lead.id} face opposite ways, so they are not on one side of a leg")
    known = [f.f for f in flat if f.f is not None] or [f.f for f in L if f.f is not None]
    if known and max(known) - min(known) > 1e-6:
        raise No(f"the faces of {' and '.join(f.id for f in flat)} lie at different heights, not in one leg")
    return known[0] if known else None


def _variants(spec):
    p = Part(spec, "angle")
    process_ok(spec, sheet=True)
    first, A, B = _legs(p, spec)
    _leg_plane(p, A, first)
    _leg_plane(p, B, next((f for f in B if f.kind != "bore"), B[0]))
    rib = any(f["kind"] == "rib" for f in spec.get("features") or [])
    out = [] if rib else [("angle_plain", "two plates meeting in an L, the simplest bracket for two perpendicular faces", lambda p: _make(p, spec, 0))]
    if spec.get("process") == "sheet":
        if rib:
            raise No("a bent sheet bracket has no rib")
        return out
    return out + [("angle_rib", "an L with one rib in the middle of its width, which carries bending at the corner with little metal", lambda p: _make(p, spec, 1)),
                  ("angle_gussets", "an L with a gusset along each side, the stiffest form, with the screws between them", lambda p: _make(p, spec, 2))]


def _make(p, spec, ribs):
    first, A, B = _legs(p, spec)
    a, b = A[0].k, B[0].k
    w = 3 - a - b
    lead = next((f for f in B if f.kind != "bore"), B[0])
    pa, sa = _leg_plane(p, A, first), first.s
    pb, sb = _leg_plane(p, B, lead), lead.s
    sheet = spec.get("process") == "sheet"
    for f in A + B:
        for c in (w,):
            if f.coord(c) is None:
                f.set(c, first.coord(w) if f is not first and first.coord(w) is not None else 0.0, "position along the bracket's width not stated; centred on the fixed face")
    arm = arm_end(p, B, a, pa)
    reach = max([abs(f.coord(a) - pa) + max(map(abs, f.span(a))) for f in B if f.coord(a) is not None] + [30.0])
    width = max(f.span(w)[1] - f.span(w)[0] for f in A + B)
    hi = thick(spec, reach, width, p.tmin)
    idA, idB = [f.id for f in A], [f.id for f in B]
    lowA, lowB = (max([p.tmin] + [f.tneed for f in L]) for L in (A, B))
    if sheet:
        tA = tB = p.var("t", max(lowA, lowB), max(6.0, lowA, lowB), THICK, idA + idB, wall=True)          # 6 mm: about the thickest plate a job shop bends. MY CHOICE
    else:
        tA = p.var("t_fixed", lowA, max(hi, lowA * 1.5), THICK, idA, wall=True)
        tB = p.var("t_load", lowB, max(hi, lowB * 1.5), THICK, idB, wall=True)
    pinned = []
    if sheet:
        stated = next((f["value_mm"] for f in spec.get("features") or [] if f["kind"] == "fillet" and f.get("value_mm")), None)
        if stated:
            raise No(f"a {stated:g} mm fillet is stated on a bent part; say bend radius instead")
        r = sheet_r(p, tA, idA + idB)
    else:
        r = p.var("r", 1.0, max(3.0, min(12.0, 0.2 * reach)), {"fillet_r", "fillet", "inside_radius"}, idA + idB)
        pinned = [(i, f) for i, f in enumerate(spec.get("features") or []) if f["kind"] == "fillet" and f.get("value_mm") and (f.get("of") is None or f["of"] in idA + idB)]
    if pinned:
        p.used_feats.add(pinned[0][0])
        p.free.pop(r, None)
        p.params[r] = pinned[0][1]["value_mm"]
    inA = [f for f in A if f.coord(b) is not None]          # faces of leg A with a known height
    gap = S(K(2, r), K(2.5, tA), CLR) if sheet else S(r, CLR)          # a bend needs its holes further off
    if pb is None:          # the corner goes just past leg A's screws, on the side that leaves the inside of the L free
        if not inA:
            raise No("neither leg says where the other one is")
        side = MAX(*[S(sb * f.coord(b), max(f.span(b)[1], f.span(b)[0] * -1, max(abs(q[f.uv.index(b)]) for q in f.pts) + f.head / 2)) for f in inA])
        pb = K(sb, S(side, tB, gap))
        for f in B:
            if f.f is None:
                f.set(b, pb, "height of this face not stated; placed just clear of the screws on the fixed leg")
    for f in A:
        if f.f is None:
            f.set(a, pa, "plane not stated; on the fixed face")
        if f.coord(b) is None:
            f.set(b, K(-sb, S(K(-sb, pb), tB, gap, max(_out(g, b) for g in A if g.coord(b) is None))), "height not stated; placed just clear of the other leg")
    outA = max([_out(g, a) for g in B if g.coord(a) is None] or [0])          # faces that share an unknown place keep one centre
    for f in B:
        if f.f is None:
            f.set(b, pb, "plane not stated; on the same face as the rest of its leg")
        if f.coord(a) is None:
            f.set(a, K(-sa, S(K(-sa, pa), tA, gap, outA)), "distance from the fixed face not stated; the nearest place its screws clear the corner")
    now = p.now
    for f in B:          # leg B must lie on the part's side of the fixed face
        if -sa * (now(f.coord(a)) - now(pa)) <= 0:
            if all(-sa * (now(g.coord(a)) - now(pa)) <= 0 for g in B):
                break
            raise No(f"{f.id} lies on the other side of the fixed face from the rest of its leg")
    # side of leg A's faces and of leg B's as seen from the corner
    qa = {1 if now(f.coord(b)) > now(pb) else -1 for f in A}
    qb = {1 if now(f.coord(a)) > now(pa) else -1 for f in B}
    if len(qa) > 1 or len(qb) > 1:
        raise No("the faces sit on both sides of the corner, which is a T or a cross, not an L")
    qa, qb = qa.pop(), qb.pop()
    inside = qa == -sb and qb == -sa
    eA, eB = p.var("e_fixed", 0.0, max(6.0, 0.6 * reach)), p.var("e_load", 0.0, 6.0)
    ew = p.var("e_width", 0.0, max(10.0, 0.5 * width, hi))
    tg = None
    if ribs:
        if not inside:
            raise No("a rib would stand where one of the mating parts sits")
        v = next((f.get("value_mm") for f in spec.get("features") or [] if f["kind"] == "rib"), None)
        tg = p.var("t_rib", p.tmin, max(0.25 * width, 3 * p.tmin), {"rib_thickness", "gusset_thickness"}, idA + idB, wall=True)
        if v:
            p.free.pop(tg, None)
            p.params[tg] = v
        p.used_feats |= {i for i, f in enumerate(spec.get("features") or []) if f["kind"] == "rib"}
    # common width; side gussets need their thickness outside the screw heads
    room = {2: S(tg, CLR) if tg else 0}.get(ribs, 0)
    lo, hiw = [], []
    for f in A + B:
        s0, s1 = f.span(w)
        h = f.head / 2 if f.kind != "pad" else 0
        q = [x[f.uv.index(w)] for x in f.pts]
        keep = f.kind != "boss" and f.head
        lo.append(S(f.coord(w), MIN(s0, S(min(q) - h, N(room)) if keep else s0)))
        hiw.append(S(f.coord(w), MAX(s1, S(max(q) + h, room) if keep else s1)))
    wlo, whi = S(MIN(*lo), N(ew)), S(MAX(*hiw), ew)
    far_a = _far(A, b, qa, eA)
    far_b = _far(B, a, qb, eB)
    if arm:          # the leg ends where the request says: measured from the fixed face
        v, op = arm
        end = S(pa, K(-sa, v))
        if op == "eq":
            p.keep_clear(f"its stated length of {v:g} mm: what sits on the leg needs more", p._spill(a, 1 if qb > 0 else 0, end, far_b))
            far_b = end
        else:
            far_b = (MIN if (op == "max") == (qb > 0) else MAX)(far_b, end)
    backA, backB = S(pa, K(-sa, tA)), S(pb, K(-sb, tB))
    # leg A runs from the far end through leg B's thickness; leg B from the fixed face outward
    la, lb = [0] * 3, [0] * 3
    ha, hb = [0] * 3, [0] * 3
    la[a], ha[a] = (backA, pa) if sa > 0 else (pa, backA)
    end = pb if qa == -sb else backB
    la[b], ha[b] = (far_a, end) if qa < 0 else (end, far_a)
    lb[b], hb[b] = (backB, pb) if sb > 0 else (pb, backB)
    start = pa if qb == -sa else backA
    lb[a], hb[a] = (far_b, start) if qb < 0 else (start, far_b)
    la[w] = lb[w] = wlo
    ha[w] = hb[w] = whi
    p.box("leg_fixed", la, ha)
    p.box("leg_load", lb, hb)
    p.corner_of += [("leg_fixed", a, idA), ("leg_load", b, idB)]
    p.stretch = {w: ("both", ("leg_fixed", "leg_load")), b: ("lo" if qa < 0 else "hi", ("leg_fixed",)), a: ("lo" if qb < 0 else "hi", ("leg_load",))}
    # inside fillet, never under a screw head
    free = [S(K(qa, S(f.coord(b), N(pb))), N(_headroom(f, b)), N(tB) if qa == -sb else 0) for f in A if f.kind != "pad"]
    free += [S(K(qb, S(f.coord(a), N(pa))), N(_headroom(f, a)), N(tA) if qb == -sa else 0) for f in B if f.kind != "pad"]
    rr = r if pinned or not free or r not in p.free else p.let("r_in", MAX(0, MIN(r, *free)))
    if pinned and free:
        p.keep_clear("the stated fillet under a screw head", {"kind": "box", "ax": 2, "pts": [[-1e3, -1e3], [1e3, 1e3]], "w": [-1e3, 1e3], "skip": S(r, N(MIN(*free)), -1e-3)})
    if sheet:
        c0, c1 = [0] * 3, [0] * 3
        c0[a], c1[a], c0[b], c1[b], c0[w], c1[w] = la[a], ha[a], lb[b], hb[b], wlo, whi
        bend(p, "leg_fixed", "leg_load", c0, c1, w, tA, r)
        for f in A:
            hole_to_bend(p, f, b, pb if inside else backB, tA, r)
        for f in B:
            hole_to_bend(p, f, a, pa if inside else backA, tA, r)
    else:
        p.fillet("leg_fixed", "leg_load", rr, optional=not pinned)
    if ribs:
        ga, gb = p.var("g_fixed", 0.35, 0.95), p.var("g_load", 0.35, 0.95)
        midA, midB = S(pa, K(-sa / 2, tA)), S(pb, K(-sb / 2, tB))
        tipA, tipB = S(midB, f"{ga} * {S(far_a, N(midB))}"), S(midA, f"{gb} * {S(far_b, N(midA))}")
        tri = [[midA, midB], [midA, tipA], [tipB, midB]] if a < b else [[midB, midA], [tipA, midA], [midB, tipB]]
        if ribs == 2:
            p.poly("gusset_1", w, tri, (wlo, S(wlo, tg)))
            p.poly("gusset_2", w, tri, (S(whi, N(tg)), whi))
        else:
            c = _gap(p, A + B, w, wlo, whi)
            p.poly("rib", w, tri, (S(c, K(-0.5, tg)), S(c, K(0.5, tg))))
    for f in A:
        f.make(tA, others=A + B)
    for f in B:
        f.make(tB, others=A + B)
    return None


def _out(f, a):
    """half size a face needs toward the corner: its edge or its screw head"""
    return max(-f.span(a)[0], f.span(a)[1], _headroom(f, a))


def _headroom(f, a):
    return max(abs(q[f.uv.index(a)]) for q in f.pts) + (f.head / 2 if f.kind != "pad" else 0) + (f.d / 2 if f.kind == "boss" else 0)


def _far(L, a, q, e):
    """end of a leg along axis a: past every face on it, plus the free margin"""
    if q > 0:
        return S(MAX(*[S(f.coord(a), f.span(a)[1]) for f in L]), e)
    return S(MIN(*[S(f.coord(a), f.span(a)[0]) for f in L]), N(e))


def _gap(p, F, w, wlo, whi):
    """middle of the widest stretch of the width that no screw head uses"""
    blocked = sorted((p.now(f.coord(w)) + q[f.uv.index(w)] - f.head / 2 - CLR, p.now(f.coord(w)) + q[f.uv.index(w)] + f.head / 2 + CLR) for f in F if f.head for q in f.pts)
    lo, hi = p.now(wlo), p.now(whi)
    best, at = (-1.0, (lo + hi) / 2), lo
    mid = (lo + hi) / 2
    for x, y in blocked + [(hi, hi)]:
        if x - at > best[0] + 1e-6 or abs(x - at - best[0]) <= 1e-6 and abs((x + at) / 2 - mid) < abs(best[1] - mid):
            best = (x - at, (x + at) / 2)
        at = max(at, y)
    if best[0] < p.tmin:
        raise No(f"no room for a rib between the screw heads along {AX[w]}")
    return round(best[1], 6)


match, make = family("angle", _variants)
