"""Plates: every interface lies on one of two parallel faces (mounting, cover and adapter plates, gaskets, discs with off-centre holes, blocks with blind holes).

Topologies: solid (rectangular outline), hull (the outline wraps the interfaces; only when no outline size is stated), pocketed (thin web, rim and ribs, closed),
frame (open windows between rim and bars). The last two are offered only when a load justifies them and the request leaves the thickness or the outline open."""
import math

from . import _shared as S
from ._shared import No

NAME = "plate"
THICK = ("plate_thickness", "thickness", "base_thickness", "height", "material_thickness")
LENGTH, WIDTH = ("length", "plate_length"), ("width", "plate_width", "depth")


def _outline(ask, st):
    """per face axis {"eq"|"min"|"max"}: the overall size, or a stated length (the longer way) and width"""
    F = st.frame
    out = [dict(ask.size(F.u)), dict(ask.size(F.v))]
    L, W = ask.dim(*LENGTH), ask.dim(*WIDTH)
    if L or W:
        e = st.extent() or (0, 0, 0, 0)
        lng = 0 if e[2] - e[0] >= e[3] - e[1] else 1
        for v, j, name in ((L, lng, "length"), (W, 1 - lng, "width")):
            if v is None or any(o.get("eq") == v for o in out):
                continue
            if "eq" in out[j]:
                raise No(f"the stated {name} {v:g} mm differs from the overall size {out[j]['eq']:g} mm")
            if not out[j].get("min", 0) <= v <= out[j].get("max", v):
                raise No(f"the stated {name} {v:g} mm breaks the overall limit {out[j]}")
            out[j]["eq"] = v
            ask.assume(f"outline_{'uv'[j]}", v, f"the {name} is taken along {S.AXES[(F.u, F.v)[j]]}")
    return out


def plan(spec):
    ask = S.Ask(spec)
    st = S.Stack(ask, "a flat plate", THICK)
    F, wall = st.frame, ask.wall
    for it in st.items:
        if it["kind"] == "cavity" and "w" in it and it["depth"] and not (st.t_pin and it["depth"] >= st.t_pin - S.EPS):
            raise No(f"{it['id']} is a rectangular pocket with a floor; the box family makes those")
        if it["kind"] == "bolt_pattern" and it["i"].get("hole") == "tapped" and ask.process == "laser":
            ask.assume(f"{it['id']}.thread", "cut after laser cutting", "a laser cuts the tap drill hole, the thread is a second step")
    size = _outline(ask, st)
    eq = [s.get("eq") for s in size]
    if not any(eq) and len(st.items) <= 3 and len(st.holes) in (2, 3) and len(st.holes) == len(st.regions) and all(len(it.get("pts", "xx")) == 1 for it in st.items):
        raise No("two or three single holes and no plate size: the link family joins those")
    if not st.items and None in eq:
        raise No("no interfaces and no outline size, so the plate's outline is unknown")
    e = st.extent("hard")
    ctr = [(e[0] + e[2]) / 2, (e[1] + e[3]) / 2] if e else [0.0, 0.0]
    full = (eq[0], eq[1], ctr) if all(eq) else None
    st.fill_pads(full)
    hard, near = (st.extent("hard"), st.extent("r")) if st.regions else ((0, 0, 0, 0),) * 2
    ctr = [(hard[0] + hard[2]) / 2, (hard[1] + hard[3]) / 2]
    key = "r"
    for j in (0, 1):
        cap = size[j].get("eq", size[j].get("max"))
        need = hard[j + 2] - hard[j]
        if cap is not None and need > cap + S.EPS:
            worst = max((r for r in st.regions), key=lambda r: abs(r["c"][j] - ctr[j]) + (r["half"][j] if "half" in r else r["hard"]))
            raise No(f"the interfaces need {need:g} mm along {S.AXES[(F.u, F.v)[j]]} with a {wall:g} mm wall around each opening, but the outline is {'' if 'eq' in size[j] else 'at most '}{cap:g} mm "
                     f"(outermost: {worst['id']} at {worst['c'][j]:g})")
        if cap is not None and near[j + 2] - near[j] > cap + S.EPS:
            key = "hard"                       # the stated size is tighter than the usual edge distance; the judge checks the edge rule
    if full and st.regions:
        ask.assume("outline_centre", [round(c, 4) for c in ctr], "the stated outline is centred on the interfaces")
    ext = st.extent(key) if st.regions else (0, 0, 0, 0)
    ext = [*ext]
    for j in (0, 1) if st.regions else ():                 # an outline the request leaves open is a whole number of millimetres
        more = math.ceil(ext[j + 2] - ext[j] - 1e-6) - (ext[j + 2] - ext[j])
        if not ("eq" in size[j] or more > size[j].get("max", 1e9) - (ext[j + 2] - ext[j])):
            ext[j], ext[j + 2] = ext[j] - more / 2, ext[j + 2] + more / 2
    ctr = [(ext[0] + ext[2]) / 2, (ext[1] + ext[3]) / 2]
    radius, cham = S.outline_rounding(ask)
    rib = ask.feature("rib")
    rib_t = ask.dim("rib_thickness") or (rib or {}).get("value_mm")
    if ask.feature("cutout"):
        raise No("a cutout is stated without its shape and place; give it as a slot or cavity interface")
    span = max(eq[0] or ext[2] - ext[0], eq[1] or ext[3] - ext[1])
    t_lo, t_hi = st.thin(span)
    if st.t_pin:
        st.check_pinned(st.t_pin)
        if ask.process in S.FLAT and st.t_pin > S.MAX_LASER_T:
            raise No(f"{st.t_pin:g} mm is thicker than the {S.MAX_LASER_T:g} mm sheet a laser shop cuts")
    hubs = {it["id"]: st.bore_need(it) for it in st.items if st.bore_need(it)}
    if hubs and st.t_pin is None and st.total is None and not ask.loads:
        ask.assume("hubs", sorted(hubs), "a raised hub gives each bore its length, the plate itself stays thin")
    flat_only = ask.process in S.FLAT
    if flat_only and (st.extra or any(L > (st.t_pin or t_hi) + S.EPS for L in hubs.values())):
        raise No(f"process {ask.process} makes a flat part, but a boss or a bore length stands proud of the plate")
    if flat_only and any(it.get("depth") and it["depth"] < (st.t_pin or 1e9) - S.EPS or it.get("head_h") and it["head"]["cbore"] for it in st.items):
        raise No(f"process {ask.process} cuts right through and cannot make a blind hole or a counterbore")
    if st.total is not None and hubs and st.t_stated and abs(max(st.t_pin, *hubs.values()) + st.extra - st.total) > 1e-3:
        raise No(f"plate {st.t_pin:g} mm, hubs and bosses do not add up to the overall {S.AXES[st.k]} size of {st.total:g} mm")
    elif st.total is not None and st.t_stated and not hubs and abs(st.t_pin + st.extra - st.total) > 1e-3:
        raise No(f"plate {st.t_pin:g} mm{f' plus bosses {st.extra:g} mm' if st.extra else ''} is not the overall {S.AXES[st.k]} size of {st.total:g} mm")
    if st.total is None and hubs and max(hubs.values()) + st.extra > st.size_k.get("max", 1e9):
        raise No("a bore length is more than the overall size allows")
    wall_d = ask.dim("rim_width")
    pinned_all = all(eq) and (st.t_pin is not None)
    ribs_ok = bool(ask.loads) and not flat_only and not st.t_stated and st.total is None and not pinned_all or bool(rib) or bool(wall_d) and not flat_only       # a stated thickness means a plate that thick
    if rib and flat_only:
        raise No(f"ribs are stated, but process {ask.process} makes a flat part")
    if rib and not any(it["kind"] in ("pad", "boss", "bolt_pattern", "bore") for it in st.items):
        raise No("ribs are stated but there is nothing to tie together")
    if wall_d and not ribs_ok:
        raise No("a rim width is stated, but the plate is solid")
    ask.done()
    return dict(ask=ask, st=st, size=size, eq=eq, ctr=ctr, ext=ext, key=key, radius=radius, cham=cham, rib_t=rib_t, rib=rib, rim=wall_d, t=(t_lo, t_hi), span=span, hubs=hubs,
                ribs_ok=ribs_ok and bool(st.regions), frame_ok=bool(st.regions) and bool(ask.loads) and not pinned_all and not rib and not wall_d and not st.extra and not hubs)


def match(spec):
    return S.reason(make, spec)


def _base(P, name):
    """params of the thickness and outline -> (Pars, W, H)"""
    p, st = S.Pars(), P["st"]
    p.pin("t", st.t_pin) if st.t_pin else p.range("t", *P["t"])
    dims = []
    for j, n in ((0, "W"), (1, "H")):
        s, need = P["size"][j], P["ext"][j + 2] - P["ext"][j]
        if "eq" in s:
            p.pin(n, s["eq"])
        else:
            lo = max(need, s.get("min", 0.0))
            p.range(n, lo, max(lo, min(s.get("max", 1e9), max(lo, 1.3 * need + 10.0))))        # MY CHOICE: an outline up to 30 % + 10 mm larger than the interfaces need
        dims.append(need)
    return p


def _corner(P, pads_at_corner):
    """outline corner radius: stated, else concentric with the corner holes as far as no pad reaches the corner"""
    if P["radius"]:
        m = min(s.get("eq", P["ext"][j + 2] - P["ext"][j]) for j, s in enumerate(P["size"]))
        if P["radius"] * 2 > m + S.EPS:
            raise No(f"a corner radius of {P['radius']:g} mm does not fit an outline {m:g} mm wide")
        return P["radius"]
    return 0.0 if pads_at_corner or P["eq"][0] and P["eq"][1] else 3.0


def _pad_corner(P):
    u0, v0, u1, v1 = P["ext"]
    return any("half" in r and not r["hole"] and abs(r["c"][0]) + r["half"][0] > max(abs(u0), abs(u1)) - 3 and abs(r["c"][1]) + r["half"][1] > max(abs(v0), abs(v1)) - 3 for r in P["st"].regions)


def _finish(P, feats, p, cid, why, t="t", flat=True, walls=("t",), box=None, extra=()):
    st, ask, F = P["st"], P["ask"], P["st"].frame
    for it in st.items:                  # bosses stand out of their own face
        if it["kind"] == "boss":
            base = 0.0 if it["same"] else t
            f = F.cyl(it["id"], *it["uv"], it["d"], base, it["length"])
            if it["same"]:
                f["axis"] = ("+" if f["axis"][0] == "-" else "-") + f["axis"][1]
            feats.append(f)
            flat = False
    top = {}
    for it in st.items:
        L = P["hubs"].get(it["id"])
        if L:
            q = S.emax(t, L)
            if not (S.isnum(t) and L <= t) and not (st.t_pin and L <= st.t_pin):
                d_hub = it["d"] + 2 * max(ask.wall, 0.15 * it["d"])      # MY CHOICE: hub wall 0.15 d
                for g in st.items:
                    if g["kind"] == "pad" and not g["same"]:
                        h = [g["i"]["d_mm"] / 2] * 2 if g["i"].get("d_mm") else [g["i"]["w_mm"] / 2, g["i"]["h_mm"] / 2]
                        if all(abs(g["uv"][j] - it["uv"][j]) < h[j] + d_hub / 2 for j in (0, 1)):
                            raise No(f"{it['id']} needs a hub {L:g} mm long that would stand through the face of {g['id']}")
                feats.append(F.cyl(f"{it['id']}_hub", *it["uv"], d_hub, 0.0, q, allow_overlap=True))
                flat, top[it["id"]] = False, q
    at = {id(h): top[x["id"]] for h in st.holes for x in [h["it"]] + h["others"] if x["id"] in top}
    feats += st.cuts(t, lambda h: at.get(id(h), t))
    u0, v0, W, H = box
    feats += S.keepout_cuts(ask, F, u0, v0, S.add(u0, W), S.add(v0, H), t, st.regions)
    if any(it.get("depth") and it["kind"] != "cavity" or it["kind"] == "cavity" and it["depth"] not in (None, st.t_pin) or it.get("head_h") for it in st.items):
        flat = False
    return S.candidate(cid, NAME, why, p, feats, st.faces(t, top), walls, {"normal": F.n, "thickness": "t"} if flat else None, ask, extra)


def make(spec):
    P = plan(spec)
    st, F, ask = P["st"], P["st"].frame, P["ask"]
    cu, cv = P["ctr"]
    r = _corner(P, _pad_corner(P))
    if not P["radius"] and r:
        ask.assume("outline_corner_r", r, "MY CHOICE: outline corners broken with 3 mm")
    out = []
    u0, v0 = S.sub(cu, "W / 2"), S.sub(cv, "H / 2")

    def blank(feats):
        feats.append(F.rrect("plate", cu, cv, "W", "H", r, 0.0, "t"))
        if P["cham"]:
            feats.append({"id": "edge_break", "type": "chamfer", "r": P["cham"], "edges": "all"})
        return feats
    if not P["rib"] and not P["rim"]:
        p = _base(P, "solid")
        out.append(_finish(P, blank([]), p, "plate_solid", "one solid rectangular plate: the simplest part, and the stiffest for its thickness", box=(u0, v0, "W", "H"), flat=not P["cham"]))
    if not any(P["eq"]) and not any("min" in s for s in P["size"]) and not P["rib"] and not P["rim"] and len(st.regions) > 1:
        p = S.Pars()
        p.pin("t", st.t_pin) if st.t_pin else p.range("t", *P["t"])
        room = min((s.get("max", 1e9) - (P["ext"][j + 2] - P["ext"][j])) / 2 for j, s in enumerate(P["size"]))
        p.range("e", 0.0, max(0.0, min(room, 0.15 * P["span"] + 5.0)))
        circ = []
        for g in st.regions:
            if "half" in g:
                circ += [[g["c"][0] + a * g["half"][0], g["c"][1] + b * g["half"][1], S.mul(2, "e")] for a in (-1, 1) for b in (-1, 1)]
            else:
                circ.append([*g["c"], S.add(2 * max(g[P["key"]], P["radius"] or 0.0), S.mul(2, "e"))])
        feats = [F.hull("plate", circ, 0.0, "t")]
        if P["cham"]:
            feats.append({"id": "edge_break", "type": "chamfer", "r": P["cham"], "edges": "all"})
        e = P["ext"]
        box = (S.sub(e[0], "e"), S.sub(e[1], "e"), S.add(e[2] - e[0], "2 * e"), S.add(e[3] - e[1], "2 * e"))
        out.append(_finish(P, feats, p, "plate_hull", "the outline wraps tightly round the interfaces: no idle corners", box=box, flat=not P["cham"]))
    for cid, web in (("plate_pocketed", True), ("plate_frame", False)):
        if not P["ribs_ok" if web else "frame_ok"]:
            continue
        c = _skeleton(P, blank([]), cid, web, (u0, v0))
        if c:
            out.append(c)
        elif web and (P["rib"] or P["rim"]):
            raise No("the outline is too small for a rim, ribs and a pocket")
    return out


def _skeleton(P, feats, cid, web, corner):
    """rim + ribs through every interior interface, over a thin web (pocketed) or over nothing (frame). The material between them is taken out cell by
    cell; each cell is convex, rounded to the cutter, and cut across where the seat of a hole, peg or contact face stands in its corner."""
    st, ask, F = P["st"], P["ask"], P["st"].frame
    c0 = P["ctr"]
    need = [P["size"][j].get("eq", max(P["ext"][j + 2] - P["ext"][j], P["size"][j].get("min", 0.0))) for j in (0, 1)]
    rt = max(S.TOOL_R, (st.t_pin or 12.0) / 11.5) if ask.process in ("cnc", None) else 1.0
    b_lo, b_hi = max(ask.wall, 2.0), 0.3 * min(need)
    if P["rim"]:
        b_lo = b_hi = P["rim"]
    if min(need) - 2 * b_hi < 2 * rt + 2 or b_hi < b_lo - S.EPS:
        return None
    # the pocket opens on the face with less on it; what stands on that face keeps its footing
    far = sum(not it["same"] and it["kind"] in ("pad", "boss") for it in st.items)
    near = sum(it["same"] and it["kind"] in ("pad", "boss") for it in st.items)
    opens_far = far <= near
    kind = {it["id"]: it for it in st.items}
    seats, lines, rimmed = [], [set(), set()], [{-1: set(), 1: set()}, {-1: set(), 1: set()}]      # ribs; and the seats that hang on the rim instead
    for g in st.regions:
        it = kind[g["id"]]
        covered = web and it["kind"] == "pad" and it["same"] == opens_far          # the web itself carries a face on the closed side
        seats.append((g["c"], None if covered else g["half"] if "half" in g else g[P["key"]]))
        for j in (0, 1):
            x = round(g["c"][j], 4)
            if abs(x - c0[j]) < need[j] / 2 - b_lo - 2 * rt - 4.0:
                lines[j].add(x)
            else:                                                                  # no room for a pocket between it and the rim
                rimmed[j][1 if x > c0[j] else -1].add(x)
    for j in (0, 1):
        if not any(abs(x - c0[j]) < need[j] / 2 - b_hi - rt for x in lines[j]):
            lines[j].add(round(c0[j], 4))                                          # nothing inside: one bar through the middle
    if len(lines[0]) + len(lines[1]) > 10:                                         # more ribs than pocket
        return None
    L = [sorted(x) for x in lines]
    for c, s in seats:                                                             # a seat that reaches over the next rib would be cut by the cell behind it
        if s is None:
            continue
        h = s if isinstance(s, (list, tuple)) else [s, s]
        for j in (0, 1):
            if any(1e-3 < abs(x - c[j]) < h[j] - 1.0 for x in L[j]):
                return None
    p = _base(P, cid)
    for j, n in ((0, "W"), (1, "H")):           # the corner seats have to stay on the rim, so the outline stays at what the interfaces need
        p.free.pop(n, None)
        p.pin(n, need[j])
    p.range("rim", b_lo, b_hi)
    if web:
        t_hi = st.t_pin or P["t"][1]
        floor = ask.wall
        if t_hi < 2 * floor:
            return None
        if not st.t_pin:
            p.range("t", max(P["t"][0], 2 * floor), t_hi)
        p.range("web_frac", 0.1, 0.6)
        p.pin("web", f"max({floor!r}, web_frac * t)")
    if P["rib_t"]:
        p.pin("rib", P["rib_t"])
    else:
        p.range("rib", max(ask.wall, 1.5), max(ask.wall, 1.5, 0.12 * min(need)) + 2.0)
    r = p.pin("cut_r", rt if st.t_pin or rt < S.TOOL_R else f"max({rt!r}, t / 11.5)")
    q0, dep = ("web" if opens_far else 0.0, "t - web") if web else (0.0, "t")
    edges = []                                                                     # [(seat lines at the near side, near side, seat lines at the far side, far side)] of the gaps between ribs
    for j in (0, 1):
        lo, hi = c0[j] - need[j] / 2, c0[j] + need[j] / 2
        e = [(rimmed[j][-1], S.add(lo, "rim"))] + [x for v in L[j] for x in (({v}, S.sub(v, "rib / 2")), ({v}, S.add(v, "rib / 2")))] + [(rimmed[j][1], S.sub(hi, "rim"))]
        gaps = []
        for n in range(0, len(e), 2):
            (la, a), (lb, b) = e[n], e[n + 1]
            # a rib that lies partly in the rim: the gap starts where the further of the two ends
            gaps.append((la, S.emax(a, S.add(lo, "rim")), lb, S.emin(b, S.sub(hi, "rim"))))
        edges.append(gaps)
    n = 0
    for ua, u0, ub, u1 in edges[0]:
        for va, v0, vb, v1 in edges[1]:
            at, clip = {}, {}
            for (c, s) in seats:
                if s is None:
                    continue
                for a, lu in ((0, ua), (1, ub)):
                    for b, lv in ((0, va), (1, vb)):
                        if round(c[0], 4) in lu and round(c[1], 4) in lv:
                            k = S.reach(s, r)
                            if (a, b) in at:                                       # two seats in one corner: the cut clears both
                                o = at[(a, b)]
                                k, c = S.emax(o[2], S.add(k, (1, -1)[a] * (c[0] - o[0]) + (1, -1)[b] * (c[1] - o[1]))), o[:2]
                            at[(a, b)] = (c[0], c[1], k)
            # left out when it is too small for the cutter, or when the cuts across its corners meet
            size = [S.sub(u1, u0), S.sub(v1, v0)]
            room = [S.sub(x, f"2 * {r} + 1.0") for x in size]
            for (a, b), (su, sv, k) in at.items():
                hu = S.sub(S.add(u0, r), su) if a == 0 else S.sub(su, S.sub(u1, r))
                hv = S.sub(S.add(v0, r), sv) if b == 0 else S.sub(sv, S.sub(v1, r))
                clip[(a, b)] = (S.emax(0.0, S.sub(S.sub(k, hv), hu)),) * 2                     # a 45 degree cut takes the same off both sides
            for s1, s2, j in (((0, 0), (1, 0), 0), ((0, 1), (1, 1), 0), ((0, 0), (0, 1), 1), ((1, 0), (1, 1), 1)):
                room.append(S.sub(S.sub(room[j], clip.get(s1, (0.0,))[0]), clip.get(s2, (0.0,))[0]))
            feats.append(F.hull(f"cell_{n}", S.cell((u0, v0), (u1, v1), r, at), q0, dep, "cut", skip_if=S.emin(*room)))
            n += 1
    note = [{"key": f"{cid}.pocket", "value": "opens on the face away from the mounting" if opens_far else "opens on the mounting face", "why": "the part is hollowed to save mass; the request does not forbid it"}] if web else \
        [{"key": f"{cid}.windows", "value": "open windows through the plate", "why": "offered because the request does not say that the plate has to cover anything"}]
    why = "thin web stiffened by a rim and ribs through each interface: most bending stiffness per gram when the load is square to the plate" if web else \
        "rim and bars with open windows, one thickness: light and still a flat cut"
    return _finish(P, feats, p, cid, why, flat=not web and not P["cham"], walls=("rim", "rib") + (("web",) if web else ("t",)), box=(*corner, "W", "H"), extra=note)
