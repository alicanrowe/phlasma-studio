"""Enclosures and trays: one or more rectangular pockets open on the same side, a floor, walls, and whatever is fixed to them: mounting holes through the
floor or on ears outside the walls, standoffs inside, screw posts at the rim, holes and slots through the side walls.

Topologies: shell (even walls), ribbed (thinner walls with upright ribs outside; only under load and with no stated outline).
q = 0 is the outside of the floor, q = height the rim."""
import math

from . import _shared as S
from ._shared import No

NAME = "box"
WALL, FLOOR = ("wall_thickness", "wall", "thickness", "plate_thickness"), ("floor_thickness", "base_thickness", "bottom_thickness")
HEIGHT = ("height", "overall_height")
STAND = ("standoff_height", "post_height")
PAD_D = ("standoff_diameter", "post_diameter")


def _mid(x, p):
    """value of an expression with every free param at its low end"""
    return float(x) if S.isnum(x) else S.evaluate(x, {**p.p, **S.at_range(p, 0.0)})


def plan(spec):
    ask = S.Ask(spec)
    cav = [i for i in ask.ifaces if i["kind"] == "cavity"]
    if not cav:
        raise No("no cavity, so there is nothing to enclose")
    if any(not (i.get("w_mm") and i.get("l_mm")) for i in cav):
        raise No("a round cavity is turned (round family), not boxed")
    nk = {S.parse_normal(i) for i in cav}
    if len(nk) > 1:
        raise No("the cavities open on different sides")
    (k, s), wall = nk.pop(), ask.wall
    if ask.process in S.FLAT:
        raise No(f"process {ask.process} cannot make a pocket with a floor from one flat sheet")
    at = S.Stack._at
    F = S.Frame(k, -s)
    p = S.Pars()
    # --- height: q = 0 at the floor, rim at H
    if len({i["depth_mm"] for i in cav}) > 1:
        raise No("the cavities have different depths; this family makes one floor")
    depth = float(cav[0]["depth_mm"])
    wt, fl = ask.dim(*WALL), ask.dim(*FLOOR)
    wl, fb = ask.bounds(*WALL), ask.bounds(*FLOOR)
    sz = [ask.size(F.u), ask.size(F.v), ask.size(k)]
    h_st = ask.dim(*HEIGHT)
    if h_st and "eq" in sz[2] and abs(h_st - sz[2]["eq"]) > 1e-3:
        raise No(f"the height is stated as {h_st:g} mm and as {sz[2]['eq']:g} mm")
    thru = lambda i: i["kind"] in ("bore", "slot", "window")          # goes through the floor, whichever way its normal points
    bottoms = [i for i in ask.ifaces if S.parse_normal(i) == (k, -s) or S.parse_normal(i)[0] == k and thru(i)]
    rims = [i for i in ask.ifaces if S.parse_normal(i) == (k, s) and i not in cav and i not in bottoms]
    w_bot = next((at(i)[k] for i in bottoms if at(i)[k] is not None and S.parse_normal(i)[1] == -s), None)
    w_rim = next((at(i)[k] for i in cav if at(i)[k] is not None), None)
    for i in bottoms:
        if S.parse_normal(i)[1] == s:
            ask.assume(f"{i['id']}.at.{S.AXES[k]}", "the floor", "a hole along the opening's axis goes through the floor")
    if any(at(i)[k] is not None and abs(at(i)[k] - w_bot) > 1e-6 for i in bottoms if S.parse_normal(i)[1] == -s):
        raise No("the interfaces under the floor are at different heights")
    if any(at(i)[k] is not None and abs(at(i)[k] - w_rim) > 1e-6 for i in cav):
        raise No("the cavities open at different heights")
    H = h_st or sz[2].get("eq")
    bossed = sum(max([float(i.get("length_mm") or 0) for i in ask.ifaces if i["kind"] == "boss" and S.parse_normal(i) == (k, q)] or [0.0]) for q in (s, -s))
    if H and bossed and not h_st:
        H -= bossed
    fixed_both = w_bot is not None and w_rim is not None and not any(i in cav and at(i)[k] == w_bot for i in cav)
    if fixed_both:
        g = s * (w_rim - w_bot)
        if g <= 0 or H and abs(H - g) > 1e-3:
            raise No(f"the rim is {g:g} mm above the floor's outside" + (f", but the height is stated as {H:g} mm" if H and g > 0 else ", so the box is upside down"))
        H = g
    if w_bot is not None and w_rim is not None and not fixed_both:
        ask.assume(f"{cav[0]['id']}.at.{S.AXES[k]}", "the rim", "the cavity is placed at the height of the mounting face, which would leave it no depth; its open face is the rim")
    if H:
        t = H - depth
        if fl and abs(fl - t) > 1e-3:
            raise No(f"{depth:g} mm deep plus a {fl:g} mm floor is not the stated {H:g} mm")
        if t < max(wall, 0) - S.EPS:
            raise No(f"{depth:g} mm deep in {H:g} mm leaves a {t:g} mm floor, under the {wall:g} mm minimum")
        fl = t
    elif fl is None and wt:
        fl = wt
        ask.assume("floor_thickness", wt, "the floor is as thick as the stated wall")
    sunk = 0.0
    for i in bottoms:
        if i["kind"] in ("bolt_pattern", "bore"):
            d, scr = S.hole_dia(i, ask)
            hd = S.head_of(i, d, scr, ask)
            sunk = max(sunk, hd[2] + (wall if hd[0]["cbore"] else S.CSK_LAND if hd[0]["csk"] else 0.0), float(i.get("min_length_mm") or 0.0))
            if i.get("hole") == "tapped" and scr:
                sunk = max(sunk, 0.8 * S.SCREWS[scr]["d"]) if fl is None else sunk
    if fl is not None:
        if sunk > fl + S.EPS:
            raise No(f"the floor is {fl:g} mm but a screw head or bore under it needs {sunk:g} mm")
        p.pin("floor", fl)
    else:
        W = max(max(float(i["w_mm"]), float(i["l_mm"])) for i in cav)
        lo = max(wall, sunk, fb[0], sz[2].get("min", 0.0) - depth - bossed)
        if not ask.loads:
            lo = max(lo, round(min(W / 60, 3.0), 2))
            ask.assume("min_floor", lo, "MY CHOICE: no load stated, so at least 1/60 of the longer side, 3 mm at most, for handling")
        p.range("floor", lo, min(fb[1], sz[2].get("max", math.inf) - depth - bossed, max(lo, 10.0, 3 * lo)))
    H_e = S.add(depth, "floor")
    F.w0 = w_bot if w_bot is not None else S.sub(w_rim, S.mul(s, H_e)) if w_rim is not None else 0.0
    side = next((i for i in ask.ifaces if S.parse_normal(i)[0] != k and at(i)[k] is not None), None)
    if w_bot is None and w_rim is None and side is not None:        # hung by a side wall: that interface is at mid height of the cavity
        F.w0 = S.sub(at(side)[k], S.mul(s, S.add("floor", depth / 2)))
        ask.assume(f"{cav[0]['id']}.at.{S.AXES[k]}", "half the depth above " + side["id"], "height not stated, the cavity is centred on the side interface")
    elif w_bot is None and w_rim is None:
        ask.assume(f"base.{S.AXES[k]}", 0.0, "height not stated, the underside of the floor is at 0")
    # --- plan view: cavities, walls
    c0 = next(([at(i)[F.u] or 0.0, at(i)[F.v] or 0.0] for i in ask.ifaces if i.get("role") == "fixed" and S.parse_normal(i)[0] == k), [0.0, 0.0])
    sides = [i for i in ask.ifaces if S.parse_normal(i)[0] != k]
    boxes = []
    hang = [None, None]                          # a side interface whose face position is stated while the cavity's is not
    for j, ax in ((0, F.u), (1, F.v)):
        if all(at(i)[ax] is None for i in cav):
            hang[j] = next(((at(i)[ax], S.parse_normal(i)[1], i["id"]) for i in sides if S.parse_normal(i)[0] == ax and at(i)[ax] is not None), None)
    for i in cav:
        uv = []
        for j, ax in ((0, F.u), (1, F.v)):
            a = at(i)[ax]
            if a is None:
                a = 0.0 if hang[j] else c0[j]
                if len(cav) > 1:
                    raise No(f"{i['id']}: the place of one of several cavities is not stated")
                ask.assume(f"{i['id']}.at.{S.AXES[ax]}", "inside the wall of " + hang[j][2] if hang[j] else a, "position not stated")
            uv.append(float(a))
        boxes.append({"i": i, "uv": uv, "w": float(i["w_mm"]), "l": float(i["l_mm"])})
    for a in range(len(boxes)):
        for b in range(a):
            g = [abs(boxes[a]["uv"][j] - boxes[b]["uv"][j]) - (boxes[a][n] + boxes[b][n]) / 2 for j, n in ((0, "w"), (1, "l"))]
            if max(g) < wall - S.EPS:
                raise No(f"{boxes[a]['i']['id']} and {boxes[b]['i']['id']} leave {'no wall' if max(g) <= 0 else f'a {max(g):g} mm wall'} between them, under {wall:g} mm")
    in0 = [min(b["uv"][j] - b[n] / 2 for b in boxes) for j, n in ((0, "w"), (1, "l"))]
    in1 = [max(b["uv"][j] + b[n] / 2 for b in boxes) for j, n in ((0, "w"), (1, "l"))]
    IN = [in1[j] - in0[j] for j in (0, 1)]
    mid = [(in0[j] + in1[j]) / 2 for j in (0, 1)]
    posts_out, ears = [], []
    for j, n in ((0, "wall_u"), (1, "wall_v")):
        ax = S.AXES[(F.u, F.v)[j]]
        mine = [(at(i)[(F.u, F.v)[j]], S.parse_normal(i)[1], i["id"]) for i in sides if S.parse_normal(i)[0] == (F.u, F.v)[j] and at(i)[(F.u, F.v)[j]] is not None]
        v = wt
        if "eq" in sz[j]:
            v_s = (sz[j]["eq"] - IN[j]) / 2
            if v_s < wall - S.EPS:
                raise No(f"the cavity is {IN[j]:g} mm along {ax} and the outside {sz[j]['eq']:g} mm, which leaves {v_s:g} mm of wall, under the {wall:g} mm minimum")
            if wt and abs(wt - v_s) > 1e-3:
                raise No(f"the cavity with {wt:g} mm walls is {IN[j] + 2 * wt:g} mm along {ax}, not the stated {sz[j]['eq']:g} mm")
            v = v_s
        if not hang[j]:
            for a, sg, i in mine:
                v_i = sg * (a - mid[j]) - IN[j] / 2
                if v_i < wall - S.EPS or v and abs(v - v_i) > 1e-3:
                    raise No(f"{i} sits {v_i:g} mm outside the cavity along {ax}, but the wall there is {f'{v:g} mm' if v else f'at least {wall:g} mm'}")
                v = v_i
        elif len({(a, sg) for a, sg, _ in mine}) > 1:
            g = abs(mine[0][0] - next(a for a, sg, _ in mine if (a, sg) != mine[0][:2]))
            v_i = (g - IN[j]) / 2
            if v_i < wall - S.EPS or v and abs(v - v_i) > 1e-3:
                raise No(f"the side faces along {ax} are {g:g} mm apart, which does not fit the cavity and its walls")
            v = v_i
        if v is not None:
            if v < wall - S.EPS:
                raise No(f"a {v:g} mm wall is under the {wall:g} mm this process needs")
            p.pin(n, v)
        else:
            lo = max(wall, wl[0], (sz[j].get("min", 0.0) - IN[j]) / 2)
            p.range(n, lo, min(wl[1], (sz[j].get("max", math.inf) - IN[j]) / 2, max(lo, 8.0, 3 * lo)))
    U, V = S.add(IN[0], "2 * wall_u"), S.add(IN[1], "2 * wall_v")
    ctr = []
    for j, full in ((0, U), (1, V)):
        ctr.append(S.sub(hang[j][0], S.mul(0.5 * hang[j][1], full)) if hang[j] else mid[j])
    shift = [S.sub(ctr[j], mid[j]) for j in (0, 1)]
    return dict(ask=ask, F=F, k=k, s=s, p=p, H=H_e, depth=depth, boxes=boxes, ctr=ctr, shift=shift, U=U, V=V, IN=IN, sz=sz, bottoms=bottoms, rims=rims, sides=sides, sunk=sunk, pinned_outline=any("eq" in x or "max" in x for x in sz[:2]))


def match(spec):
    return S.reason(make, spec)


def _corner_r(ask, i):
    if ask.process == "fdm":
        return 0.0
    r = S.milled_r((i["w_mm"], i["h_mm"]), 10.0, ask.process)          # 10 mm: more wall than this family searches
    ask.assume(f"{i['id']}.corner_r", r, "inside corners of a milled opening")
    return r


def _place(i, P, axes_c):
    """in-plane centre of an interface; a missing coordinate takes the one in axes_c ({axis: expr})"""
    a, ask, out = S.Stack._at(i), P["ask"], {}
    for ax, c in axes_c.items():
        if a[ax] is None:
            ask.assume(f"{i['id']}.at.{S.AXES[ax]}", "the middle" if not S.isnum(c) else c, "position not stated, centred on the box")
        out[ax] = c if a[ax] is None else float(a[ax])
    return out


def make(spec):
    P = plan(spec)
    ask, F, p, wall, H = P["ask"], P["F"], P["p"], P["ask"].wall, P["H"]
    cu, cv = P["ctr"]
    val = lambda x: _mid(x, p)
    body, posts, cuts, faces, obst = [], [], [], {}, []
    radius, cham = S.outline_rounding(ask)
    ri = S.milled_r([x for b in P["boxes"] for x in (b["w"], b["l"])], P["depth"], ask.process)
    if radius and 2 * radius > min(val(P["U"]), val(P["V"])):
        raise No(f"a corner radius of {radius:g} mm does not fit the box")
    ro = radius or 0.0
    if ro > ri:          # the wall keeps its thickness round the corner only if the pocket corner is rounded too; say what was done
        ri = max(ri, min(ro - wall, 0.2 * min(min(b["w"], b["l"]) for b in P["boxes"])))
    if ri:
        ask.assume("pocket_corner_r", round(ri, 3), "inside corners need a cutter radius, the pocket is that much less than square")
    body.append(F.rrect("block", cu, cv, P["U"], P["V"], ro, 0.0, H))
    if cham:
        body.append({"id": "edge_break", "type": "chamfer", "r": cham, "edges": "all"})
    for b in P["boxes"]:
        c = [S.add(b["uv"][j], P["shift"][j]) for j in (0, 1)]
        b["c"] = c
        b["seats"] = {}
        faces[b["i"]["id"]] = {**b["i"], "at": F.xyz(*c, F.w(H))}
    inside = lambda u, v, r: any(abs(u - val(b["c"][0])) <= b["w"] / 2 - r + S.EPS and abs(v - val(b["c"][1])) <= b["l"] / 2 - r + S.EPS for b in P["boxes"])
    hu, hv, c0u, c0v = val(P["U"]) / 2, val(P["V"]) / 2, val(cu), val(cv)
    outside = lambda u, v, r: abs(u - c0u) >= hu + r - S.EPS or abs(v - c0v) >= hv + r - S.EPS
    ears, holes = [], []

    def stays(u, v, r, what):
        for j, (c, h) in enumerate(((u - c0u, hu), (v - c0v, hv))):
            lim = P["sz"][j].get("eq", P["sz"][j].get("max"))
            if lim is not None and abs(c) + r > lim / 2 + S.EPS:
                raise No(f"{what} needs material out to {abs(c) + r:g} mm from the middle along {S.AXES[(F.u, F.v)[j]]}, but the outside is {lim:g} mm in all")
    posts_h, post_d = ask.dim(*STAND), ask.dim(*PAD_D)
    wants = {"h": False, "d": False}

    def opening(i, q_side):
        """holes, slots and pads in the floor (q_side "floor") or on the rim side"""
        kind, iid, r = i["kind"], i["id"], dict(i)
        xy = _place(i, P, {F.u: cu, F.v: cv})
        u, v = xy[F.u], xy[F.v]
        q_face = ("floor" if S.parse_normal(i)[1] == P["s"] else 0.0) if q_side == "floor" else H
        if kind in ("bolt_pattern", "bore"):
            d, scr = S.hole_dia(i, ask)
            head, D, hd = S.head_of(i, d, scr, ask)
            reach = [max(P["IN"][j] / 2 - S.edge_min(d, scr, wall), d) for j in (0, 1)]
            pts = S.points(i, ask, reach) if kind == "bolt_pattern" else [[0.0, 0.0]]
            r.update(d_mm=d, points=pts, screw=scr or i.get("screw"))
            tapped = i.get("hole") == "tapped"
            R = max(S.edge_min(d, scr, wall, seat=not tapped), D / 2 + wall if D else 0.0)
            where = []
            for n, q in enumerate(pts):
                pu, pv = S.add(u, q[0]), S.add(v, q[1])
                nu, nv = val(pu), val(pv)
                zone = "in" if inside(nu, nv, d / 2) else "out" if outside(nu, nv, d / 2) else "wall"
                where.append(zone)
                top = {**p.p, **S.at_range(p, 1.0)}
                if any(P["shift"]) and (zone != "in" or not any(all(abs(S.evaluate(x, top) - S.evaluate(b["c"][m], top)) <= b[wl] / 2 - d / 2 for m, x, wl in ((0, pu, "w"), (1, pv, "l"))) for b in P["boxes"])):
                    raise No(f"{iid} at ({nu:g}, {nv:g}) is not safely inside a cavity whose place depends on the wall thickness")
                hid = f"{iid}_{n}"
                if q_side == "floor":
                    if zone == "in":
                        if not inside(nu, nv, max(D, d) / 2 if D else S.SCREWS[scr]["head"] / 2 if scr and not tapped else d / 2):
                            raise No(f"{iid}: the screw head at ({nu:g}, {nv:g}) runs into the wall")
                        holes.append(F.hole(hid, pu, pv, d, "floor", -1, "floor", head))
                        obst.append((iid, nu, nv, max(D, S.SCREWS[scr]["washer"] if scr and not tapped else d) / 2))
                    elif zone == "out":
                        stays(nu, nv, R, iid)
                        seat = max(D, S.SCREWS[scr]["washer"] if scr and not tapped else d) / 2
                        room = [abs(x - c) - seat - P["IN"][j] / 2 for j, (x, c) in enumerate(((nu, c0u), (nv, c0v)))]     # wall that keeps clear of the screw head
                        j = 0 if room[0] >= room[1] else 1
                        wn = ("wall_u", "wall_v")[j]
                        if room[j] < (p.free[wn][0] if wn in p.free else p.p[wn]) - S.EPS:
                            raise No(f"{iid}: the screw head at ({nu:g}, {nv:g}) is too close to the wall; move the hole {(p.free[wn][0] if wn in p.free else p.p[wn]) - room[j]:.3g} mm further out")
                        if wn in p.free and p.free[wn][1] > room[j]:
                            p.range(wn, p.free.pop(wn)[0], room[j])
                        if S.parse_normal(i)[1] == P["s"]:
                            q_face = "ear"
                        ears.append((pu, pv, R))
                        holes.append(F.hole(hid, pu, pv, d, "ear", -1, "ear", head))
                    else:
                        raise No(f"{iid}: the hole at ({nu:g}, {nv:g}) is under a wall, where a screw cannot be put in; move it inside or outside the wall")
                else:
                    if D:
                        raise No(f"{iid}: a sunk head would sit under the floor; countersink the lid instead")
                    Rp = max((post_d or 0.0) / 2, d / 2 + max(wall, 0.5 * d))                       # MY CHOICE: half a diameter of material round a screw in a post
                    if post_d:
                        wants["d"] = True
                        if post_d / 2 < d / 2 + wall - S.EPS:
                            raise No(f"a {post_d:g} mm post leaves less than {wall:g} mm round the {d:g} mm hole {iid}")
                    w_i = S.Stack._at(i)[F.k]
                    q_i = None if w_i is None else -F.s * (w_i - F.w0)
                    low = q_i is not None and q_i < val(H) - 1e-3 if q_i is not None else inside(nu, nv, Rp + 1.0)
                    if low and zone == "in":                                                        # a standoff that rises from the floor
                        if q_i is not None:
                            top = q_i
                            if top <= val("floor") + S.EPS and abs(top - val("floor")) > 1e-3:
                                raise No(f"{iid} sits {top:g} mm above the outside, inside the {val('floor'):g} mm floor")
                            tall = S.sub(top, "floor")
                        else:
                            hs = posts_h or 5.0
                            if posts_h:
                                wants["h"] = True
                            else:
                                ask.assume(f"{iid}.standoff_height", 5.0, "MY CHOICE: standoff height not stated")
                            top, tall = S.add("floor", hs), hs
                        if val(tall) > P["depth"] - 1:
                            raise No(f"{iid}: a standoff {val(tall):g} mm tall does not fit a cavity {P['depth']:g} mm deep")
                        posts.append(F.cyl(f"{iid}_post{n}", pu, pv, 2 * Rp, 0.0, top, allow_overlap=True))
                        dq = S.emin(2.5 * d, S.sub(top, max(wall / 2, 0.8)))                         # MY CHOICE: 2.5 d deep, with a skin left under it
                        holes.append(F.hole(hid, pu, pv, d, top, -1, None if not tapped and i.get("hole") != "plain" else dq))
                        obst.append((iid, nu, nv, Rp))
                        qf = top
                    else:                                                                            # a screw post that reaches the rim
                        if q_i is not None and abs(q_i - val(H)) > 1e-3:
                            raise No(f"{iid} sits {q_i:g} mm up, which is neither the rim ({val(H):g} mm) nor a place inside the cavity")
                        if zone == "out" and outside(nu, nv, Rp - 1.0):
                            raise No(f"{iid}: the hole at ({nu:g}, {nv:g}) is too far outside the walls for a post on them")
                        stays(nu, nv, Rp, iid)
                        posts.append(F.cyl(f"{iid}_post{n}", pu, pv, 2 * Rp, 0.0, H, allow_overlap=True))
                        holes.append(F.hole(hid, pu, pv, d, H, -1, None if i.get("hole") == "clearance" else S.emin(2.5 * d, S.sub(H, max(wall / 2, 0.8)))))
                        if inside(nu, nv, -Rp) and not outside(nu, nv, -Rp):
                            ask.assume(f"{iid}.posts", 2 * Rp, "screw posts stand in the corners of the cavity and take that much of its clear space")
                        obst.append((iid, nu, nv, Rp))
                        for b in P["boxes"]:             # a post in a corner of the pocket is left standing by the pocket's own outline, so a cutter can reach all of it
                            du, dv = S.sub(pu, b["c"][0]), S.sub(pv, b["c"][1])
                            a_b = (int(val(du) > 0), int(val(dv) > 0))
                            if b["w"] / 2 - abs(val(du)) < Rp + 2 * ri and b["l"] / 2 - abs(val(dv)) < Rp + 2 * ri and ri and a_b not in b["seats"]:
                                b["seats"][a_b] = (pu, pv, S.reach(Rp, ri))
                        qf = H
                    q_face = qf
            if "in" in where and "out" in where and q_side == "floor":
                raise No(f"{iid}: some holes are inside the walls and some outside")
        elif kind == "slot":
            if q_side != "floor":
                raise No(f"{iid}: a slot in the open side cuts nothing")
            w, l, al = i.get("w_mm"), i.get("l_mm") or 3 * i["w_mm"], i.get("along") or "u"
            if not i.get("l_mm"):
                ask.assume(f"{iid}.l_mm", l, "MY CHOICE: slot length not stated, three widths")
            r.update(l_mm=l)
            half = (l / 2, w / 2) if al == "u" else (w / 2, l / 2)
            if not inside(val(u), val(v), max(half)) and not (inside(val(u) - half[0], val(v) - half[1], 0) and inside(val(u) + half[0], val(v) + half[1], 0)):
                raise No(f"{iid}: the slot runs under a wall")
            h = (l - w) / 2
            circ = [[S.add(u, -h), v, w], [S.add(u, h), v, w]] if al == "u" else [[u, S.add(v, -h), w], [u, S.add(v, h), w]]
            holes.append(F.hull(iid, circ, 0.0, "floor", "cut"))
            obst.append((iid, val(u), val(v), max(half)))
        elif kind == "window":
            half = (i["w_mm"] / 2, i["h_mm"] / 2)
            if not (inside(val(u) - half[0], val(v) - half[1], 0) and inside(val(u) + half[0], val(v) + half[1], 0)):
                raise No(f"{iid}: the window runs under a wall")
            holes.append(F.rrect(iid, u, v, i["w_mm"], i["h_mm"], _corner_r(ask, i), 0.0, "floor", "cut"))
            obst.append((iid, val(u), val(v), max(half)))
        elif kind == "pad":
            if q_side != "floor":
                raise No(f"{iid}: a flat face on the open side is only the rim of the walls; give it as the lid's screw holes instead")
            for key, full in (("w_mm", P["IN"][0]), ("h_mm", P["IN"][1])):
                if not i.get("d_mm") and not i.get(key):
                    r[key] = round(full, 4)
                    ask.assume(f"{iid}.{key}", r[key], "contact size not stated, the floor under the cavity")
            half = [i["d_mm"] / 2] * 2 if i.get("d_mm") else [r["w_mm"] / 2, r["h_mm"] / 2]
            if abs(val(u) - c0u) + half[0] > hu + S.EPS or abs(val(v) - c0v) + half[1] > hv + S.EPS:
                raise No(f"{iid} is larger than the underside of the box")
        elif kind == "boss":
            if q_side != "floor":
                raise No(f"{iid}: a peg on the open side has nothing to stand on")
            f = F.cyl(iid, u, v, i["d_mm"], 0.0, i["length_mm"])
            f["axis"] = ("+" if f["axis"][0] == "-" else "-") + f["axis"][1]
            posts.append(f)
            if outside(val(u), val(v), -i["d_mm"]):
                raise No(f"{iid}: the peg stands past the edge of the floor")
        faces[iid] = {**r, "at": F.xyz(u, v, F.w(q_face))}

    for i in P["rims"]:                          # a stated height of something on the rim fixes a free floor
        w_i = S.Stack._at(i)[F.k]
        if w_i is None:
            continue
        if not S.isnum(F.w0):
            raise No(f"{i['id']} has a stated height, but the height of the floor follows from the side interface")
        f_i = -F.s * (w_i - F.w0) - P["depth"]
        if "floor" in p.free and f_i > 0:
            lo, hi = p.free["floor"]
            if not lo - S.EPS <= f_i <= hi + S.EPS:
                raise No(f"{i['id']} on the rim at {w_i:g} needs a {f_i:g} mm floor; it can be {lo:g} to {hi:g} mm")
            del p.free["floor"]
            p.pin("floor", f_i)
    for i in P["bottoms"]:
        opening(i, "floor")
    for i in P["rims"]:
        opening(i, "rim")
    # --- ears: one flange under the box that reaches every outside hole
    if ears:
        need = P["sunk"]
        p.range("ear", max(wall, need), max(wall, need, 3 * wall, 10.0)) if not P["p"].p.get("ear") else None
        pts = [(val(a), val(b)) for a, b, _ in ears]
        body.insert(1, F.hull("ears", [[a, b, 2 * r] for a, b, r in ears] + ([[f(cu, S.mul(0.5, P["U"])), g(cv, S.mul(0.5, P["V"])), 0.0] for f in (S.sub, S.add) for g in (S.sub, S.add)] if len(pts) < 3 else []), 0.0, "ear", allow_overlap=True))
        ask.assume("mounting_flange", "a flange at floor level", "the mounting holes lie outside the walls")
    for i in P["sides"]:
        _side(i, P, p, val, holes, posts, faces, obst)
    for b in P["boxes"]:
        (x, y), w, l = b["c"], b["w"] / 2, b["l"] / 2
        cuts.append(F.hull(b["i"]["id"], S.cell((S.sub(x, w), S.sub(y, l)), (S.add(x, w), S.add(y, l)), ri, b["seats"]), "floor", P["depth"], "cut"))
    if posts_h and not wants["h"]:
        raise No("a standoff height is stated, but there are no standoff holes inside the cavity without a height of their own")
    if post_d and not wants["d"]:
        raise No("a post diameter is stated, but there are no posts")
    for a in range(len(obst)):
        for b in range(a):
            x, y = obst[a], obst[b]
            if math.hypot(x[1] - y[1], x[2] - y[2]) < min(x[3] + y[3], 1e9) - 1e-6 and x[0] != y[0] and math.hypot(x[1] - y[1], x[2] - y[2]) > 1e-3:
                raise No(f"{x[0]} and {y[0]} run into each other near ({x[1]:g}, {x[2]:g})")
    rib = ask.feature("rib")
    rib_t = ask.dim("rib_thickness") or (rib or {}).get("value_mm")
    if ask.feature("cutout"):
        raise No("a cutout is stated without its shape and place; give it as a slot or bore interface in the wall it goes through")
    ask.done()
    regs = [{"id": b["i"]["id"], "c": [val(b["c"][0]), val(b["c"][1])], "half": [b["w"] / 2, b["l"] / 2]} for b in P["boxes"]]
    keep = []
    if ask.spec.get("keepouts"):
        if not S.isnum(F.w0):
            raise No("keep-outs with a box whose floor height depends on its thickness")
        keep = S.keepout_cuts(ask, F, S.sub(cu, S.mul(0.5, P["U"])), S.sub(cv, S.mul(0.5, P["V"])), S.add(cu, S.mul(0.5, P["U"])), S.add(cv, S.mul(0.5, P["V"])), H, regs)
    walls = ["wall_u", "wall_v", "floor"] + (["ear"] if ears else [])
    out = []
    if not rib:
        out.append(S.candidate("box_shell", NAME, "even walls and floor round the cavity: the least material that encloses it", p.copy(), body + cuts + posts + holes + keep, faces, walls, None, ask))
    # --- upright ribs outside, where nothing else is in the way
    free_out = not P["pinned_outline"] and not P["sides"] and not ears and not any(f["id"].split("_post")[0] in {i["id"] for i in P["rims"]} and outside(val(f["base"][F.u]), val(f["base"][F.v]), -f["d"] / 2) for f in posts if f["type"] == "cylinder" and "_post" in f["id"])
    if rib and not free_out:
        raise No("ribs are stated, but the outside of the walls is taken by a stated size, by side interfaces or by ears")
    if free_out and (ask.loads or rib):
        q = p.copy()
        q.pin("rib", rib_t) if rib_t else q.range("rib", max(wall, 1.5), max(wall, 1.5) + 4.0)
        q.range("proud", 2.0, 12.0)
        ribs = []
        for j, (half, along) in enumerate(((S.mul(0.5, P["V"]), P["IN"][0]), (S.mul(0.5, P["U"]), P["IN"][1]))):
            n = max(1, min(4, round(along / 50)))                # MY CHOICE: a rib every 50 mm or so, four a side at most
            for m in range(n):
                x = (m + 0.5) / n * along - along / 2
                for sg in (-1, 1):
                    c = (cu, cv)[j]
                    lo = S.sub(S.add(c, x), "rib / 2")
                    edge = S.add((cv, cu)[j], half) if sg > 0 else S.sub(S.sub((cv, cu)[j], half), "proud")
                    # 0.5 mm into the wall so that rib and wall are one body, not two that touch
                    a = S.sub(edge, 0.5) if sg > 0 else edge
                    args = (lo, a, "rib", "proud + 0.5") if j == 0 else (a, lo, "proud + 0.5", "rib")
                    ribs.append(F.box(f"rib_{'uv'[j]}{m}{'n' if sg < 0 else 'p'}", *args, 0.0, H, allow_overlap=True))
        out.append(S.candidate("box_ribbed", NAME, "thin walls with upright ribs outside: stiffer walls for less mass than thickening them", q, body + ribs + cuts + posts + holes + keep, faces, walls + ["rib"], None, ask))
    return out


def _side(i, P, p, val, holes, posts, faces, obst):
    """a bore, slot, hole pattern or flat face on the outside of a side wall"""
    ask, F, H = P["ask"], P["F"], P["H"]
    k, s = S.parse_normal(i)
    j = 0 if k == F.u else 1
    name, full, c = ("wall_u", "wall_v")[j], (P["U"], P["V"])[j], P["ctr"][j]
    face = S.add(c, S.mul(0.5 * s, full))
    G = S.Frame(k, s, face)                       # q grows into the wall
    other = F.v if j == 0 else F.u
    mid_q = S.add("floor", P["depth"] / 2)
    at = _place(i, P, {other: P["ctr"][1 - j], F.k: F.w(mid_q)})
    r, iid = dict(i), i["id"]
    u, v = at[G.u], at[G.v]

    def clear(du, dv, ru, rv, what):
        """the opening has to come out in the cavity, clear of floor and rim"""
        off = {G.u: (S.add(u, du), ru), G.v: (S.add(v, dv), rv)}
        x, rx = off[other]
        w, rw = off[F.k]
        q = -F.s * (val(w) - val(F.w0))
        if q - rw < val("floor") - S.EPS or q + rw > val(H) + S.EPS:
            raise No(f"{iid}: {what} at {q:g} mm above the outside of the floor does not lie between the floor ({val('floor'):g} mm) and the rim ({val(H):g} mm)")
        b = [b for b in P["boxes"] if abs(val(x) - val(b["c"][1 - j])) + rx <= (b["l"] if j == 0 else b["w"]) / 2 + S.EPS]
        if not b:
            raise No(f"{iid}: {what} at {val(x):g} along {S.AXES[other]} runs into the end of the wall")
    if i["kind"] in ("bore", "bolt_pattern"):
        d, scr = S.hole_dia(i, ask)
        head, D, hd = S.head_of(i, d, scr, ask)
        need = max(hd + (ask.wall if head["cbore"] else S.CSK_LAND if D else 0.0), float(i.get("min_length_mm") or 0.0))
        if need > val(name) + S.EPS:
            if name not in p.free or p.free[name][1] < need:
                raise No(f"{iid} needs {need:g} mm of wall, more than there can be")
            p.range(name, need, p.free.pop(name)[1])
        pts = S.points(i, ask, None) if i["kind"] == "bolt_pattern" else [[0.0, 0.0]]
        r.update(d_mm=d, points=pts, screw=scr or i.get("screw"))
        for n, q in enumerate(pts):
            clear(q[0], q[1], max(d, D) / 2, max(d, D) / 2, "the hole")
            holes.append(G.hole(f"{iid}_{n}", S.add(u, q[0]), S.add(v, q[1]), d, name, -1, name, head))
    elif i["kind"] == "slot":
        w, l, al = i["w_mm"], i.get("l_mm") or 3 * i["w_mm"], i.get("along") or "u"
        if not i.get("l_mm"):
            ask.assume(f"{iid}.l_mm", l, "MY CHOICE: slot length not stated, three widths")
        r.update(l_mm=l)
        h = (l - w) / 2
        clear(0, 0, l / 2 if al == "u" else w / 2, w / 2 if al == "u" else l / 2, "the slot")
        circ = [[S.add(u, -h), v, w], [S.add(u, h), v, w]] if al == "u" else [[u, S.add(v, -h), w], [u, S.add(v, h), w]]
        holes.append(G.hull(iid, circ, 0.0, name, "cut"))
    elif i["kind"] == "window":
        clear(0, 0, i["w_mm"] / 2, i["h_mm"] / 2, "the window")
        holes.append(G.rrect(iid, u, v, i["w_mm"], i["h_mm"], _corner_r(ask, i), 0.0, name, "cut"))
    elif i["kind"] == "pad":
        room = {other: (P["IN"][1 - j], ("wall_v", "wall_u")[j]), F.k: (P["depth"], "floor")}
        for key, ax in (("w_mm", G.u), ("h_mm", G.v)):
            if not i.get("d_mm") and not i.get(key):
                r[key] = round(room[ax][0], 4)
                ask.assume(f"{iid}.{key}", r[key], "contact size not stated, the wall beside the cavity")
        h = [i["d_mm"] / 2] * 2 if i.get("d_mm") else [r["w_mm"] / 2, r["h_mm"] / 2]
        hw, hz = (h[0], h[1]) if G.u == other else (h[1], h[0])
        if abs(val(at[other]) - val(P["ctr"][1 - j])) + hw > val((P["V"], P["U"])[j]) / 2 + S.EPS:
            raise No(f"{iid} is wider than the side of the box")
        q = -F.s * (val(at[F.k]) - val(F.w0))
        if q - hz < -S.EPS or q + hz > val(H) + S.EPS:
            raise No(f"{iid} reaches past the height of the box")
    elif i["kind"] == "boss":
        f = G.cyl(iid, u, v, i["d_mm"], 0.0, i["length_mm"])
        f["axis"] = ("+" if s > 0 else "-") + S.AXES[k]
        posts.append(f)
        if "eq" in P["sz"][j] or "max" in P["sz"][j]:
            raise No(f"{iid} stands out of a side whose overall size is stated")
        clear(0, 0, i["d_mm"] / 2, i["d_mm"] / 2, "the peg")
    else:
        raise No(f"{iid}: a {i['kind']} on the side of a box")
    faces[iid] = {**r, "at": G.xyz(u, v, face)}
