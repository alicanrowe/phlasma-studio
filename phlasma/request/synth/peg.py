"""A plate with something standing out of it: a peg or a post square to the plate, or a narrow arm whose working face is square to the plate (a hook when something just hangs on it)."""
import re

from ..matdb import MATERIALS
from ._build import arm_end, AX, CLR, MILL_R, K, MAX, MIN, N, No, Part, S, THICK, family, faces, process_ok, stated_feature, thick, UP

LIP = {"lip_height", "hook_depth", "lip", "hook_height"}
OPENING = {"hook_opening", "opening", "gap", "throat"}
ARM_W, ARM_H = {"arm_width", "width"}, {"arm_height", "arm_thickness", "arm_depth"}


def _split(p, spec):
    F = faces(p, spec, ("bolt_pattern", "slot", "pad", "boss", "window"))
    if len(F) < len(spec["interfaces"]):
        raise No("a plate with a peg or an arm holds flat faces, holes and pegs, not bores or cavities")
    first = next((f for f in F if f.role == "fixed"), None)
    if first is None:
        raise No("no face is fixed, so there is no plate")
    base = [f for f in F if (f.k, f.s) == (first.k, first.s) and f.kind != "boss" and f.f in (None, first.f)]
    load = [f for f in F if f not in base]
    for f in base:
        f.f = first.f
        for a in f.uv:
            if f.coord(a) is None:
                f.set(a, first.coord(a) or 0.0, "position not stated; centred on the plate")
    if not load:
        raise No("nothing stands out of the plate")
    return first, base, load
BRACKET = 1.25        # a request for a bracket is answered with a plain L unless an arm with a lip saves a fifth of its weight: it is cut out of a block, and it is not what the word means. OUR CHOICE


def _variants(spec):
    p = Part(spec, "peg")
    process_ok(spec)
    first, base, load = _split(p, spec)
    if len({(f.k, f.s) for f in load}) > 1:
        raise No("the faces away from the plate point different ways")
    f = load[0]
    rib = any(x["kind"] == "rib" for x in spec.get("features") or [])
    if f.k == first.k:
        if f.s == first.s:
            raise No(f"{f.id} looks the same way as the plate's own face")
        if len(load) > 1:
            raise No("more than one face stands off the plate")
        off = f.f is not None and abs(f.f - first.f) > 0
        if not off and f.kind != "boss":
            raise No(f"how far {f.id} stands off the plate is not stated")
        plain = [] if rib else [("peg_round", "a plate with a round peg, the simplest to turn or mill", lambda p: _post(p, spec, 0))]
        return plain + ([("peg_ribbed", "a plate and a round post with four ribs at its root", lambda p: _post(p, spec, 1))] if off else [])
    if rib:
        raise No("the arm itself is the rib; it has no separate one")
    return [("peg_hook" if _hangs(spec, load) else "peg_arm", "a plate with one narrow tapered arm, the least metal for a load on a short reach", lambda p: _arm(p, spec))]


def _hangs(spec, load):
    """a bare load patch that is only pressed on: what hangs there needs a lip to stay on"""
    f = load[0]
    push = [w["force_n"][f.k] * f.s for w in spec.get("loads") or [] if w["on"] == f.id and w.get("force_n")]
    return len(load) == 1 and f.kind == "pad" and f.role == "load" and not (f.i.get("w_mm") or f.i.get("h_mm") or f.i.get("d_mm")) and bool(push) and max(push) < 0


def _plate(p, spec, first, base, reach, grow):
    """the mounting plate, wide enough for its own faces and for `grow` {axis: [(lo, hi)]}"""
    ids = [f.id for f in base]
    low = max([p.tmin] + [f.tneed for f in base])
    hi = thick(spec, reach, max(f.span(a)[1] - f.span(a)[0] for f in base for a in f.uv), p.tmin)
    t = p.var("t_plate", low, max(hi, 1.5 * low), THICK | {"backplate_thickness"}, ids, wall=True)
    lo, hi_ = [], []
    for j, a in enumerate(first.uv):
        e = p.var(f"e_plate_{AX[a]}", 0.0, max(6.0, 0.3 * reach))
        lo.append(S(MIN(*[S(f.coord(a), f.span(a)[0]) for f in base], *[g[0] for g in grow.get(a, [])]), N(e)))
        hi_.append(S(MAX(*[S(f.coord(a), f.span(a)[1]) for f in base], *[g[1] for g in grow.get(a, [])]), e))
    p.plate("plate", first, t, lo, hi_)
    p.stretch = {a: ("both", ("plate",)) for a in first.uv}
    return t


def _post(p, spec, ribs):
    first, base, load = _split(p, spec)
    f, k, up, pa = load[0], first.k, -first.s, first.f
    for a in f.uv:
        if f.coord(a) is None:
            f.set(a, first.coord(a) or 0.0, "position not stated; centred on the plate")
    off = abs(f.f - pa) if f.f is not None else 0.0
    if f.f is not None and up * (f.f - pa) < 0:
        raise No(f"{f.id} lies behind the plate")
    reach = off + (f.L if f.kind == "boss" else 0.0)
    ids = [f.id]
    size = max(f.span(a)[1] - f.span(a)[0] for a in f.uv)
    shoulder = f.d + 2.0 if f.kind == "boss" else size
    d0 = p.var("d_post", max(3 * p.tmin, 0.3 * size) if f.kind != "boss" else shoulder, max(2.5 * shoulder, 20.0), {"post_diameter", "arm_diameter", "post_d"}, ids) if off else f.d
    grow = {a: [(S(f.coord(a), K(-0.5, MAX(d0, shoulder))), S(f.coord(a), K(0.5, MAX(d0, shoulder))))] for a in f.uv}
    t = _plate(p, spec, first, base, max(reach, 10.0), grow)
    front = S(pa, K(up, t))
    if f.f is None:
        f.set(k, front, "the shoulder of the peg is the front of the plate")
    r = p.var("r", MILL_R if p.proc in ("cnc", None) else 0.5, max(3.0, min(8.0, 0.15 * reach)), {"fillet_r", "fillet"}, ids + [b.id for b in base])
    fix = stated_feature(p, "fillet", r, [x.id for x in base + load])
    c = f.at()
    if off:
        p.never("the plate: the stand-off is too short", S(t, 1.0 - off))
        back = S(pa, K(up / 2, t))
        flat = f.kind != "boss"
        te = p.var("t_end", max(p.tmin, f.tneed), max(0.35 * off, p.tmin, 1.2 * f.tneed), {"end_thickness", "pad_thickness"}, ids, wall=True) if flat else None
        tip = S(f.f, K(-up * 0.5, te)) if flat else f.f
        p.cyl("post", k, c, d0, (back, tip) if up > 0 else (tip, back))
        if flat:
            e = p.var("e_end", 0.0, 6.0)
            lo, hi = zip(*[(S(f.coord(a), f.span(a)[0], N(e)), S(f.coord(a), f.span(a)[1], e)) for a in f.uv])
            p.plate("end_plate", f, te, lo, hi)
            p.never("the plate: the stand-off is too short for the end plate", S(t, te, 1.0 - off))
        p.fillet("plate", "post", r, optional=not fix)
        p.skirt("the fillet at the root of the post", front, up, k, [S(x, K(-0.5, d0)) for x in f.c], [S(x, K(0.5, d0)) for x in f.c], r)
        if ribs:
            tr = p.var("t_rib", p.tmin, max(3 * p.tmin, 0.5 * shoulder), {"rib_thickness", "gusset_thickness"}, ids, wall=True)
            stated_feature(p, "rib", tr, [x.id for x in base + load], keep_if_null=True)
            hr, wr = p.var("h_rib", 0.3, 0.9), p.var("w_rib", 0.5, 0.95)
            pl = p.adds[0]
            for j, a in enumerate(f.uv):
                o = f.uv[1 - j]
                lo, hi = p._reach(pl, a)
                for n, edge in enumerate((lo, hi)):
                    x0 = f.coord(a)
                    x1, z1 = S(x0, f"{wr} * {S(edge, N(x0))}"), S(back, f"{hr} * {S(tip, N(back))}")
                    tri = [[x0, back], [x1, back], [x0, z1]]
                    p.poly(f"rib_{AX[a]}{n + 1}", o, tri if a < k else [[y, x] for x, y in tri], (S(f.coord(o), K(-0.5, tr)), S(f.coord(o), K(0.5, tr))))
    for b in base:
        b.make(t, others=base + load)
    f.make(te if off and f.kind != "boss" else t, others=base + load)
    if fix and not off:
        p.fillet("plate", f"boss_{f.id}", r, optional=False)
        p.assume(f"{f.id}.root", p.params[r], "the stated fillet goes round the root of the peg, so what slides on must have a chamfer that clears it")
    elif not off:
        p.free.pop(r, None)
        p.params.pop(r, None)
    return None


def _arm(p, spec):
    if spec.get("process") in ("cnc", None) and re.search(r"\bbrackets?\b", str(spec.get("text") or ""), re.I) and not re.search(r"\b(?:hooks?|pegs?|arms?|hang\w*)\b", str(spec.get("text") or ""), re.I):
        p.effort = BRACKET
    first, base, load = _split(p, spec)
    lead = load[0]
    a, b = first.k, lead.k          # along the arm; square to its working face
    w = 3 - a - b
    pa, sa, sb = first.f, first.s, lead.s
    hook = _hangs(spec, load)
    mouth = p.dim(OPENING, [f.id for f in load]) if hook else None
    if hook:          # a strap or a coat loop needs less than the 20 mm patch: 16 mm, MY CHOICE, or what the stated opening leaves past the load
        for x in lead.uv:
            room = mouth[0] + p.tmin - abs(lead.coord(a) - pa) if mouth and x == a and lead.coord(a) is not None else 8.0
            lead.patch(x, min(8.0, room, lead.half[lead.uv.index(x)]))
    arm = arm_end(p, load, a, pa)
    fs = {f.f for f in load if f.f is not None}
    if len(fs) > 1:
        raise No("the faces on the arm lie at different heights")
    for f in load:
        if f.coord(w) is None:
            f.set(w, first.coord(w) or 0.0, "position across the arm not stated; centred on the plate")
    ids = [f.id for f in load]
    reach = max([abs(f.coord(a) - pa) + f.span(a)[1] for f in load if f.coord(a) is not None] + [25.0])
    wl, wh = min(f.coord(w) + f.span(w)[0] for f in load), max(f.coord(w) + f.span(w)[1] for f in load)
    board = ((spec.get("size_mm") or {}).get(AX[w]) or {}).get("eq") if (MATERIALS.get(spec.get("material")) or {}).get("family") == "wood" else None
    if board and not any(d["what"] in ARM_W for d in spec.get("stated_dims") or []):          # sawn in one piece from the board or the sheet whose thickness this is: the arm is as wide as the plate
        wa = p.let("w_arm", float(board))
    else:
        wa = p.var("w_arm", max(wh - wl, 2 * p.tmin), max(2.0 * (wh - wl), 0.4 * reach), ARM_W, ids)
    mid = (wl + wh) / 2
    top = max([2 * p.tmin] + [f.tneed for f in load])
    big = thick(spec, reach, wh - wl, p.tmin)
    h1 = p.var("h_tip", top, max(1.5 * top, 0.6 * big), THICK | ARM_H, ids, wall=True)
    h0 = p.let("h_root", S(h1, p.var("taper", 0.0, max(big, 0.3 * reach))))
    r = p.var("r", MILL_R if p.proc in ("cnc", None) else 0.5, max(3.0, min(10.0, 0.15 * reach)), {"fillet_r", "fillet"}, ids + [f.id for f in base])
    fix = stated_feature(p, "fillet", r, [f.id for f in base + load])
    pb = next(iter(fs)) if fs else None
    if pb is None:          # level with the screws when the arm passes between them, else clear of them on the free side
        W = p.now(wa) / 2
        clash = any(f.head and abs(f.coord(w) + q[f.uv.index(w)] - mid) < f.head / 2 + W + CLR for f in base for q in f.pts)
        if not clash:
            pb = S(first.coord(b) or 0.0, K(sb * 0.5, h0))
        else:
            side = max(sb * (f.coord(b) + q[f.uv.index(b)]) + f.head / 2 for f in base for q in f.pts)
            pb = K(sb, UP(S(side, h0, r, CLR)))
        for f in load:
            f.set(b, pb, "height of this face not stated; placed so the arm clears the screw heads")
    for f in load:
        if f.f is None:
            f.f = pb
    t0 = p.tmin
    for f in load:
        if f.coord(a) is None:

            raise No(f"how far {f.id} is from the plate is not stated")
        if -sa * (f.coord(a) - pa) - max(abs(x) for x in f.span(a)) < t0:
            raise No(f"{f.id} overlaps the plate itself")

    root = sorted((pb, S(pb, K(-sb, h0))), key=p.now)
    grow = {b: [tuple(root)], w: [(S(mid, K(-0.5, wa)), S(mid, K(0.5, wa)))]}
    t = _plate(p, spec, first, base, reach, grow)
    e = p.var("e_tip", 0.0, 5.0)
    out = -sa
    end = (max if out > 0 else min)([f.coord(a) + f.span(a)[1 if out > 0 else 0] for f in load])
    end = S(pa, K(out, S(UP(K(out, S(end, N(pa)))), e)))
    tl = None
    if hook:
        lip = p.var("lip", 8.0, 8.0, LIP, ids)          # MY CHOICE: high enough to stop a strap from sliding off
        if not any(d["what"] in LIP for d in spec.get("stated_dims") or []):
            p.assume(f"{lead.id}.lip_mm", 8.0, "a load that only hangs here needs a raised tip to stay on; MY CHOICE 8 mm")
        tl = p.var("t_lip", max(2 * p.tmin, 3.0), max(10.0, 4 * p.tmin), {"lip_thickness"}, ids, wall=True)
        if mouth:          # the clear way between plate and tip
            v = S(pa, K(out, S(t, mouth[0])))
            p.never(f"the stated opening of {mouth[0]:g} mm: the load sits further out", p._spill(a, 1 if out > 0 else 0, v, end))
            end = v
            p.free.pop(e, None)
            p.params[e] = 0.0
        end = S(end, K(out, tl))
        full = (spec.get("size_mm") or {}).get(AX[a], {}).get("eq")
        if full and not mouth and any(d["what"] in LIP for d in spec.get("stated_dims") or []):          # a lip that was asked for: its outside is the stated depth, and what the load needs lies inside it. A shelf bracket gets none of its own accord
            v = S(pa, K(out, full))
            p.never(f"its stated size of {full:g} mm along {AX[a]}: what hangs on it needs more", p._spill(a, 1 if out > 0 else 0, v, end))
            end = v
            p.free.pop(e, None)
            p.params[e] = 0.0
    if arm:
        v = S(pa, K(out, arm[0]))
        if arm[1] == "eq" and not hook:
            p.never(f"its stated length of {arm[0]:g} mm: what sits on the arm needs more", p._spill(a, 1 if out > 0 else 0, v, end))
            end = v
        elif arm[1] == "eq":
            raise No(f"the arm is stated {arm[0]:g} mm long but the load sits elsewhere on the hook")
        else:
            end = (MIN if (arm[1] == "max") == (out > 0) else MAX)(end, v)
    start = S(pa, K(out / 2, t))
    prof = [[start, pb], [end, pb], [end, S(pb, K(-sb, h1))], [start, S(pb, K(-sb, h0))]]
    p.poly("arm", w, prof if a < b else [[y, x] for x, y in prof], (S(mid, K(-0.5, wa)), S(mid, K(0.5, wa))))
    p.fillet("plate", "arm", r, optional=not fix)
    lo, hi = [0, 0, 0], [0, 0, 0]
    lo[w], hi[w], lo[b], hi[b] = S(mid, K(-0.5, wa)), S(mid, K(0.5, wa)), *root
    p.skirt("the fillet at the root of the arm", S(pa, K(out, t)), out, a, [lo[x] for x in first.uv], [hi[x] for x in first.uv], r)
    if hook:
        x0, x1 = (S(end, N(tl)), end) if out > 0 else (end, S(end, tl))
        y0, y1 = sorted((S(pb, K(-sb / 2, h1)), S(pb, K(sb, lip))), key=p.now)
        q0, q1 = [0] * 3, [0] * 3
        q0[a], q1[a], q0[b], q1[b], q0[w], q1[w] = x0, x1, y0, y1, S(mid, K(-0.5, wa)), S(mid, K(0.5, wa))
        p.box("lip", q0, q1)
    for f in base:
        f.make(t, others=base + load)
    for f in load:
        f.make(h1, others=base + load, mate=not hook)
    if hook:
        f = lead
        s = [f.span(x) for x in f.uv]
        p.keep_clear("what hangs on the hook", {"kind": "box", "ax": b, "pts": [[S(f.c[0], s[0][0]), S(f.c[1], s[1][0])], [S(f.c[0], s[0][1]), S(f.c[1], s[1][1])]], "w": f.out(0, lip)})
    return None


match, make = family("peg", _variants)
