"""Two perpendicular faces: an L bracket, plain, with a middle rib or with two side gussets.

Leg A carries the faces of the first normal (the fixed one), leg B those of the other. Both legs span one common width. The corner is where the two contact planes meet; a rib fills the inside
of the L, so it is offered only when that side is free (the mating parts are then on the outside of both legs).

Drawn as a maker would: both legs one thickness unless the request says otherwise, the width, both leg lengths, the radius and the rib's legs whole millimetres, a rib in the middle of the width
or a pair at the edges, never one to the side."""
import math

from ..grain import AXES, at_angle
from ..matdb import MATERIALS
from ._build import AX, arm_end, bar, BAR_T, bend, SHEET_T, CLR, FAR, hole_to_bend, THICK, K, MAX, MIN, N, No, Part, S, UP, ruler, NEXT, BAR_W, BAR_W_IN, family, faces, process_ok, sheet_r, thick

LEG_MIN = 3.0          # mm, the thinnest leg or rib of a milled bracket. MY CHOICE: two to four times what shops quote as the least they can cut in aluminium (0.8 mm, hubs.com/knowledge-base/how-design-parts-cnc-machining), so it is clamped and milled without care
WOOD_MIN = 12.0        # mm, the thinnest leg or rib of a wooden bracket: about the thinnest board a joiner would screw through. MY CHOICE
RIB_TALL = 10.0        # a milled rib stands at most this many times its thickness. xometry.com/resources/machining/cnc-machining-thin-walls (search extract, 2 Jan 2027: no larger than 10:1 to keep the cost down); rapiddirect.com/blog/cnc-thin-wall-machining-guide (read) gives 15:1 as the limit for any wall
SLIM = 6.0             # a bracket is at least its reach over this wide, and WIDE mm, so that it does not twist on its screws or look like a strip. MY CHOICE
WIDE = 20.0
WOOD_R = 20.0          # the largest curve sawn into the corner of a wooden bracket unasked: the corner is pressed together, so a larger one only lifts the arm off its screws. MY CHOICE
DRILL = 19.9          # hole diameters, the thickest back a screw hole is drilled through, half way from each side: the judge's rule for the depth of a hole
STOUT = (0.8, 1.8, 150.0)          # solid wood: the range of a leg's thickness, as shares of what bending at the corner asks by hand, and the most, mm. MY CHOICE
FOOT = 19.0          # mm, the back of such a bracket below its slope, and its arm beyond it, at least: a board of an inch as it is sold, planed. MY CHOICE
SLOPE = (0.2, 0.7)          # how far along the arm the slope in its corner may reach, as shares of the reach. MY CHOICE
LIP = {"lip_height", "hook_depth", "lip", "hook_height"}          # the free leg's end turned up, as on a hook (peg.py)
DROP = 1 / 2           # the leg on the wall goes on below its top screws for this share of the reach when nothing is said. It turns about its lower edge, so the pull on the screws is the load's moment over that distance: 11 mm of it under a load 100 mm out pulled each of two screws with six times the load. OUR CHOICE
DROP_LIGHT = 1 / 3     # and this share where the request limits the mass: a camera arm 400 mm long with at most 1.5 kg was found with it (0.8 kg) and not with a half, whose search starts over the limit. MY CHOICE
CUTTER = 10.5          # a milled inside corner is its depth over this in radius: the judge asks for a twelfth (judge.py, "inside corners"), and the round edge runs on a little past the rib's tip
EFFORT = (1.0, 1.25, 1.5)          # milled: what a rib, and a pair with a channel between them, must save in weight to be worth cutting. MY CHOICE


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
    wide = (spec.get("size_mm") or {}).get(AX[3 - first.k - B[0].k]) or {}
    out = [] if rib else [("angle_plain", "two plates meeting in an L, the simplest bracket for two perpendicular faces", lambda p: _make(p, spec, 0))]
    if spec.get("process") == "sheet":
        if rib:
            raise No("a bent sheet bracket has no rib")
        return out
    if out and "eq" in wide and (MATERIALS.get(spec.get("material")) or {}).get("family") == "wood":          # sawn in one piece from the board or the sheet whose thickness this is: no gusset to glue in
        if MATERIALS[spec["material"]].get("grain") and not any(d["what"] in LIP | THICK for d in spec.get("stated_dims") or []) and any(i.get("role") == "fixed" and i.get("wood_screw") and i.get("counterbored") for i in spec["interfaces"]):
            return [("angle_corner", "an L with its corner filled by a slope, sawn from one board: a thin back of solid wood is weak across its grain, and the slope makes it thick where it bends", lambda p: _make(p, spec, 0, fill=True))]
        return out
    return out + [("angle_rib", "an L with one rib in the middle of its width, which carries bending at the corner with little metal", _ways(spec, 1)),
                  ("angle_gussets", "an L with a gusset along each side, the stiffest form, with the screws between them", _ways(spec, 2))]


def _ways(spec, ribs):
    """the rib runs nearly to the ends of the legs; where a screw is in its way, less far"""
    return tuple(lambda p, g=g: _make(p, spec, ribs, g) for g in ((0.9, 0.9), (0.6, 0.6), (0.4, 0.4)))


def _stout(spec, mat, along, reach, width):
    """mm, what bending at the corner asks of a leg of solid wood that runs along axis `along`: the grain decides, so the two legs differ. A hand estimate that only sets the range that is tried"""
    g = mat["grain"]
    F = sum(math.hypot(*w["force_n"]) for w in spec.get("loads") or [] if w.get("force_n"))
    may = at_angle(min(g["tension"], g["crush"]), g["tension_across"], AXES[spec.get("grain") or "x"], [float(i == along) for i in range(3)]) / ((spec.get("limits") or {}).get("min_safety_factor") or mat["sf"])
    return math.sqrt(6 * F * reach / (width * may))


def _make(p, spec, ribs, g=(0.9, 0.9), fill=False):
    up = lambda x: UP(x, ruler(spec))          # an open size lands on a whole millimetre, or an eighth of an inch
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
    if any(d["what"] in LIP for d in spec.get("stated_dims") or []):          # what hangs there lies against the lip: a strip 8 mm wide, clear of the bend. MY CHOICE
        for f in B:
            if f.kind == "pad" and f.role == "load" and not f.i.get("w_mm") and not f.i.get("h_mm"):
                f.patch(a, 4.0)
    arm = arm_end(p, B, a, pa)
    reach = max([abs(f.coord(a) - pa) + max(map(abs, f.span(a))) for f in B if f.coord(a) is not None] + [30.0])
    width = max(f.span(w)[1] - f.span(w)[0] for f in A + B)
    milled, size = spec.get("process") in ("cnc", None), spec.get("size_mm") or {}
    hi = thick(spec, reach, width, p.tmin)
    idA, idB = [f.id for f in A], [f.id for f in B]
    wood = (MATERIALS.get(spec.get("material")) or {}).get("family") == "wood"
    p.effort = EFFORT[ribs] if milled and not wood else 1.0          # a wooden gusset is sawn and glued in, not cut out of a block
    least = max(p.tmin, WOOD_MIN if wood else LEG_MIN) if milled else p.tmin
    lowA, lowB = (max([least] + [f.tneed for f in L]) for L in (A, B))
    said = [d for d in spec.get("stated_dims") or [] if d["what"] in THICK and (d.get("of") is None or d["of"] in idA + idB)]
    if sheet:
        tA = tB = p.var("t", max(lowA, lowB, 6.5 if bar(spec) else 0.0), max(BAR_T[spec["material"]] if bar(spec) else SHEET_T, lowA, lowB), THICK, idA + idB, wall=True)
    elif (mat := MATERIALS.get(spec.get("material")) or {}).get("grain") and not said and fill:          # the slope carries the corner: the back is as thin as a board that is screwed through, the arm as what bends along its grain asks
        t = _stout(spec, mat, a, reach, (size.get(AX[w]) or {}).get("eq") or width)
        tA = p.var("t_fixed", lo := max(lowA, FOOT), 1.6 * lo, THICK, idA, wall=True)
        tB = p.var("t_load", lo := max(lowB, FOOT, math.ceil(STOUT[0] * t)), max(1.5 * lo, STOUT[1] * t), THICK, idB, wall=True)
    elif mat.get("grain") and not said:
        deep = min([math.floor(DRILL * f.d) for f in A if f.kind == "bolt_pattern"] + [STOUT[2]])
        tA, tB = (p.var(n, lo := max(low, math.ceil(min(STOUT[0] * t, most / 1.5))), max(1.2 * lo, min(STOUT[1] * t, most)), THICK, ids, wall=True) for n, low, ids, t, most in
                  (("t_fixed", lowA, idA, _stout(spec, mat, b, reach, (size.get(AX[w]) or {}).get("eq") or width), deep), ("t_load", lowB, idB, _stout(spec, mat, a, reach, (size.get(AX[w]) or {}).get("eq") or width), STOUT[2])))
    elif not said or all(d.get("of") is None and (d.get("op") or "eq") != "eq" for d in said):
        p.var("t", max(lowA, lowB), max(hi, 1.5 * max(lowA, lowB)), THICK, idA + idB)
        tA, tB = p.let("t_fixed", "t"), p.let("t_load", "t")
        p.walls += [tA, tB]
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
        r = p.var("r", 3.0, 3.0, {"fillet_r", "fillet", "inside_radius"}, idA + idB)          # half the leg's thickness, and room for a 6 mm cutter
        asked = p.params[r] != 3.0 or any(d["what"] in {"fillet_r", "fillet", "inside_radius"} for d in spec.get("stated_dims") or [])
        pinned = [(i, f) for i, f in enumerate(spec.get("features") or []) if f["kind"] == "fillet" and f.get("value_mm") and (f.get("of") is None or f["of"] in idA + idB)]
    if pinned:
        p.used_feats.add(pinned[0][0])
        p.free.pop(r, None)
        p.params[r] = pinned[0][1]["value_mm"]
    soft = not sheet and not pinned and not asked
    if soft:
        p.let(r, MAX(3.0, MIN(WOOD_R if wood else FAR, up(K(0.5, MAX(tA, tB))))))
    inA = [f for f in A if f.coord(b) is not None]          # faces of leg A with a known height
    gap = S(K(2, r), K(2.5, tA), CLR) if sheet else S(r, CLR)          # a bend needs its holes further off
    if pb is None:          # the corner goes just past leg A's screws, on the side that leaves the inside of the L free
        if not inA:
            raise No("neither leg says where the other one is")
        side = MAX(*[S(sb * f.coord(b), max(f.span(b)[1], f.span(b)[0] * -1, max(abs(q[f.uv.index(b)]) for q in f.pts) + f.head / 2)) for f in inA])
        pb = K(sb, up(S(side, tB, gap)))
        for f in B:
            if f.f is None:
                f.set(b, pb, "height of this face not stated; placed just clear of the screws on the fixed leg")
    for f in A:
        if f.f is None:
            f.set(a, pa, "plane not stated; on the fixed face")
        if f.coord(b) is None:
            f.set(b, K(-sb, S(K(-sb, pb), up(S(tB, gap, max(_out(g, b) for g in A if g.coord(b) is None))))), "height not stated; placed just clear of the other leg")
    outA = max([_out(g, a) for g in B if g.coord(a) is None] or [0])          # faces that share an unknown place keep one centre
    for f in B:
        if f.f is None:
            f.set(b, pb, "plane not stated; on the same face as the rest of its leg")
        if f.coord(a) is None:
            f.set(a, K(-sa, S(K(-sa, pa), up(S(tA, gap, outA)))), "distance from the fixed face not stated; the nearest place its screws clear the corner")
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
    stands = abs(now(_far(A, b, qa, 0.0)) - now(pb))
    light = bool((spec.get("limits") or {}).get("max_mass_g"))
    push = sum((w.get("force_n") or [0, 0, 0])[b] for w in spec.get("loads") or []) * qa          # > 0: the free end of the leg is pressed on the wall, so what it has below its screws is a lever that eases them
    row = [abs(now(f.coord(b)) + min((q[f.uv.index(b)] for q in f.pts), key=lambda v: abs(now(f.coord(b)) + v - now(pb))) - now(pb)) for f in A if f.kind == "bolt_pattern"]
    stands -= min(row) if push > 0 and row and not light else 0.0          # the lever, from the screws nearest the corner
    drop = max(0.0, math.ceil((DROP_LIGHT if light else DROP) * reach - stands))
    firm = drop if push > 0 and row and not light and "max" not in size.get(AX[b], {}) else 0.0          # a search for the least weight would take it away again, because nothing here checks the wall
    eA = 0.0 if "eq" in size.get(AX[b], {}) else p.var("e_fixed", firm, max(6.0, 0.6 * reach, firm + 6.0))
    ew = 0.0 if "eq" in size.get(AX[w], {}) else p.var("e_width", 0.0, max(20.0, width, 2 * hi))
    p.lean = {"e_fixed": drop, "e_width": 0.0, **({"bend": p.free["bend"][0]} if sheet and "bend" in p.free else {})}
    tg = None
    if ribs:
        if not inside:
            raise No("a rib would stand where one of the mating parts sits")
        v = next((f.get("value_mm") for f in spec.get("features") or [] if f["kind"] == "rib"), None)
        tg = p.var("t_rib", least, least, {"rib_thickness", "gusset_thickness"}, idA + idB, wall=True)          # as thick as its height asks, see below
        own = not v and p.dim({"rib_thickness", "gusset_thickness"}, idA + idB) is None
        if v:
            p.params[tg] = v
        p.used_feats |= {i for i, f in enumerate(spec.get("features") or []) if f["kind"] == "rib"}
    # common width; side gussets need their thickness outside the screw heads
    cut = ribs == 2 and milled and not wood          # the channel between them is milled, so its corners are round
    room = {2: S(tg, MAX(CLR, p.let("r_rib", 3.0)) if cut else CLR) if tg else 0}.get(ribs, 0)
    lo, hiw = [], []
    if ribs == 1 and any(f.head and abs(now(f.coord(w)) + q[f.uv.index(w)] - mid) < (f.head + least) / 2 for mid in [_middle(now, A + B, w)] for f in A + B for q in f.pts):
        raise No("its screws stand in the middle of the width, where the rib would go")
    for f in A + B:
        s0, s1 = f.span(w)
        h = f.head / 2 if f.kind != "pad" else 0
        q = [x[f.uv.index(w)] for x in f.pts]
        keep = f.kind != "boss" and f.head
        lo.append(S(f.coord(w), MIN(s0, S(min(q) - h, N(room)) if keep else s0)))
        hiw.append(S(f.coord(w), MAX(s1, S(max(q) + h, room) if keep else s1)))
    wlo, whi = MIN(*lo), MAX(*hiw)
    full, c = size.get(AX[w], {}), K(0.5, S(wlo, whi))
    if "eq" in full:
        across = float(full["eq"])
        p.never(f"its stated size of {across:g} mm along {AX[w]}: what sits on it needs more", S(whi, N(wlo), -across))
    else:
        across = MAX(S(up(MAX(S(whi, N(wlo)), min(max(WIDE, up(reach / SLIM)), full.get("max", FAR)))), ew), *([float(full["min"])] if "min" in full else []))
        if sheet and bar(spec):          # flat bar, in a width it is sold in
            across = NEXT(across, BAR_W_IN if spec.get("grid") == "in" else BAR_W)
        if "max" in full:
            across = MIN(across, float(full["max"]))
            p.never(f"its largest size of {full['max']:g} mm along {AX[w]}: what sits on it needs more", S(whi, N(wlo), -float(full["max"])))
    wlo, whi = S(c, K(-0.5, across)), S(c, K(0.5, across))
    even = lambda k: (lambda x: x) if {"eq", "max"} & set(size.get(AX[k], {})) or (arm and k == a) else up          # a leg whose length is stated ends there: rounded up, 8 in would already be too long
    far_a = S(pb, K(qa, S(even(b)(K(qa, S(_far(A, b, qa, 0.0), N(pb)))), eA)))          # both legs are whole from the outside of the corner
    far_b = S(pa, K(qb, even(a)(K(qb, S(_far(B, a, qb, 0.0), N(pa))))))
    if arm:          # the leg ends where the request says: measured from the fixed face
        v, op = arm
        end = S(pa, K(-sa, v))
        if op == "eq":
            p.never(f"its stated length of {v:g} mm: what sits on the leg needs more", p._spill(a, 1 if qb > 0 else 0, end, far_b))
            far_b = end
            p.exact.add(a)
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
    lip = p.dim(LIP, idB)
    if lip:          # stands on the loaded face's side, as thick as the leg, its outside at the leg's end; `lip` is its height above that face
        if qb != -sa or lip[1] != "eq":
            raise No("a lip stands only at the free end of the leg, with one stated height")
        edge = S(pa, K(-sa, float(size[AX[a]]["eq"]))) if "eq" in size.get(AX[a], {}) else far_b
        need = S(tB, r, CLR) if sheet else tB
        lin = S(edge, K(-qb, tB))
        p.never("the lip at the end of the leg: what sits on the leg needs the room", p._spill(a, 1 if qb > 0 else 0, lin, MAX(*[S(f.coord(a), f.span(a)[1]) for f in B]) if qb > 0 else MIN(*[S(f.coord(a), f.span(a)[0]) for f in B])))
        p.never(f"a lip {lip[0]:g} mm high: a bend takes up that much" if sheet else f"a lip {lip[0]:g} mm high", S(need, N(lip[0]), -1e-3) if sheet else 1.0 - lip[0])
        l0, l1 = [0] * 3, [0] * 3
        l0[a], l1[a] = (lin, edge) if qb > 0 else (edge, lin)
        top = S(pb, K(sb, lip[0]))
        l0[b], l1[b] = (backB, top) if sb > 0 else (top, backB)
        l0[w], l1[w] = wlo, whi
        p.box("lip", l0, l1)
        if sheet:
            c0, c1 = list(l0), list(l1)
            c0[b], c1[b] = lb[b], hb[b]
            bend(p, "leg_load", "lip", c0, c1, w, tB, r)
    p.corner_of += [("leg_fixed", a, idA), ("leg_load", b, idB)]
    p.stretch = {w: ("both", ("leg_fixed", "leg_load")), b: ("lo" if qa < 0 else "hi", ("leg_fixed",)), a: ("lo" if qb < 0 else "hi", ("leg_load",))}
    # inside fillet, never under a screw head
    free = [S(K(qa, S(f.coord(b), N(pb))), N(_headroom(f, b)), N(tB) if qa == -sb else 0) for f in A if f.kind != "pad"]
    free += [S(K(qb, S(f.coord(a), N(pa))), N(_headroom(f, a)), N(tA) if qb == -sa else 0) for f in B if f.kind != "pad"]
    rr = r if not free or not soft else p.let("r_in", MAX(0, MIN(r, *free)))
    if ribs == 1 and milled and not wood and soft:          # beside one rib the cutter comes from the side, half the width deep
        rr = p.let("r_in", MAX(0, MIN(MAX(r, up(K(0.5 / CUTTER, S(whi, N(wlo))))), *free)))
    if not sheet and not soft and free:
        p.never("the stated fillet under a screw head", S(r, N(MIN(*free)), -1e-3))
    seat = None
    if fill:
        if not inside:
            raise No("the slope in its corner would stand where one of the mating parts sits")
        deep = min([10.0 * f.sunk["cbore"]["d"] + f.under for f in A if getattr(f, "under", None)] or [FAR])          # as far as a bit still reaches through the slope: the judge's ten diameters (judge.py, "hole depth")
        out_ = p.var("corner", SLOPE[0] * reach, max(1.2 * SLOPE[0] * reach, min(SLOPE[1] * reach, deep - p.params[tA])))
        x0, y0 = S(pa, K(-sa, tA)), S(pb, K(-sb, tB))
        pts = [[S(pa, K(-sa / 2, tA)), far_a], [x0, far_a], [S(x0, K(-sa, out_)), y0], [S(x0, K(-sa, out_)), S(pb, K(-sb / 2, tB))], [S(pa, K(-sa / 2, tA)), S(pb, K(-sb / 2, tB))]]
        p.poly("corner", w, pts if a < b else [[y, x] for x, y in pts], (wlo, whi))
        seat = S(tA, out_)
        slope = lambda q, r: f"({tA} + {out_} * ({far_a} - ({S(q[b], qa * r)})) / ({far_a} - ({y0})))"
    if sheet:
        c0, c1 = [0] * 3, [0] * 3
        c0[a], c1[a], c0[b], c1[b], c0[w], c1[w] = la[a], ha[a], lb[b], hb[b], wlo, whi
        bend(p, "leg_fixed", "leg_load", c0, c1, w, tA, r)
        for f in A:
            hole_to_bend(p, f, b, pb if inside else backB, tA, r)
        for f in B:
            hole_to_bend(p, f, a, pa if inside else backA, tA, r)
    elif not fill:
        p.fillet("leg_fixed", "leg_load", rr, optional=soft)
    if ribs:
        # legs measured from the outside of the corner, so what is seen of them beyond the other leg is whole too
        qx, qy = -sa if inside else qb, -sb if inside else qa
        la_, lb_ = up(K(g[0], K(qa, S(far_a, N(pb))))), up(K(g[1], K(qb, S(far_b, N(pa)))))
        midA, midB, inA_, inB_ = S(pa, K(qx / 2, tA)), S(pb, K(qy / 2, tB)), S(pa, K(qx, tA)), S(pb, K(qy, tB))
        tipA, tipB = S(pb, K(qa, la_)), S(pa, K(qb, lb_))
        pts = [[midA, midB], [midA, tipA], [inA_, tipA], [tipB, inB_], [tipB, midB]]
        tri = pts if a < b else [[y, x] for x, y in pts]
        if wood and own:          # sawn from the same board as the legs
            p.let(tg, MAX(tA, tB))
        elif milled and own:          # the height of the triangle over its long side
            x, y = S(lb_, N(tA)), S(la_, N(tB))
            p.let(tg, MAX(least, up(f"({x} * {y} / sqrt({x} * {x} + {y} * {y}) / {RIB_TALL})")))
        if cut:          # between two gussets the cutter comes from the front or from above, whichever is less deep
            p.let("r_rib", MAX(3.0, up(K(1 / CUTTER, MIN(S(lb_, N(tA)), S(la_, N(tB)))))))
        if ribs == 2:
            p.poly("gusset_1", w, tri, (wlo, S(wlo, tg)))
            p.poly("gusset_2", w, tri, (S(whi, N(tg)), whi))
            for n in (1, 2) if cut else ():
                p.fillet(f"gusset_{n}", "leg_load", "r_rib")
                p.fillet(f"gusset_{n}", "leg_fixed", "r_rib")
        else:
            p.poly("rib", w, tri, (S(c, K(-0.5, tg)), S(c, K(0.5, tg))))
    for f in A:
        f.make(seat or tA, others=A + B, **({"face": slope} if fill else {}))
    for f in B:
        f.make(tB, others=A + B, **({"mate": False} if lip and f.kind == "pad" else {}))
    for f in [f for f in B if lip and f.kind == "pad"]:          # as on a hook: what hangs there is no wider than the lip lets it be
        q = [f.span(x) for x in f.uv]
        p.keep_clear("what sits behind the lip", {"kind": "box", "ax": b, "pts": [[S(f.c[0], q[0][0]), S(f.c[1], q[1][0])], [S(f.c[0], q[0][1]), S(f.c[1], q[1][1])]], "w": f.out(0, lip[0])})
    return None


def _middle(now, F, w):
    return (min(now(f.coord(w)) + f.span(w)[0] for f in F) + max(now(f.coord(w)) + f.span(w)[1] for f in F)) / 2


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


match, make = family("angle", _variants)
