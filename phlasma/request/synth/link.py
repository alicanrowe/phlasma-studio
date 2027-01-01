"""Links, levers and cranks: two to six parallel bores, single holes or pins joined by arms in one plane.

Topologies: solid (the arm is as wide as the eyes it joins), waisted (round eyes, a narrower arm), ibeam (waisted with a pocket milled in both faces),
slotted (an open window in the arm, still one flat cut). With three or more eyes the arms follow the shortest tree that joins them."""
import math

from . import _shared as S
from ._shared import No

NAME = "link"
THICK = ("arm_thickness", "thickness", "plate_thickness", "link_thickness", "height", "material_thickness")
DIST = ("arm_length", "centre_distance", "center_distance", "center_to_center", "hole_distance", "length", "reach")
ARM_W, EYE = ("arm_width", "width", "link_width"), ("eye_diameter", "outer_diameter", "od", "boss_diameter", "hub_diameter", "end_diameter")


def _place(ask):
    """a second eye whose place is not stated goes at the stated arm length along u"""
    spec, loose = ask.spec, []
    for i in ask.ifaces:
        k = S.parse_normal(i)[0]
        u, v = S.UV[k]
        a = S.Stack._at(i)
        if a[u] is None and a[v] is None:
            loose.append((i, u, v))
        elif (a[u] is None or a[v] is None) and i is not ask.ifaces[0]:
            other = a[v] if a[u] is None else a[u]
            if abs(other) > S.EPS:
                ask.assume(f"{i['id']}.at", "in line with the first interface", "one in-plane coordinate is not stated")
    d = ask.dim(*DIST)
    first = ask.ifaces[0]
    moved = [x for x in loose if x[0] is not first]
    eyes = [x for x in moved if x[0]["kind"] in ("bore", "bolt_pattern", "boss")]
    if eyes and d is None:
        raise No(f"the distance from {first['id']} to {eyes[0][0]['id']} is not stated")
    if len(eyes) > 1:
        raise No("the places of " + ", ".join(x[0]["id"] for x in eyes) + " are not stated")
    if eyes:
        i, u, v = eyes[0]
        a0 = S.Stack._at(first)
        at = S.Stack._at(i)
        at[u], at[v] = (a0[u] or 0.0) + d, a0[v] or 0.0
        ask.ifaces = [{**x, "at": at} if x is i else x for x in ask.ifaces]
        ask.assume(f"{i['id']}.at", at, f"{d:g} mm from {first['id']}, along {S.AXES[u]} because no direction is stated")
    return d


def plan(spec):
    ask = S.Ask(spec)
    if not ask.ifaces:
        raise No("no bores to join")
    ks = {S.parse_normal(i)[0] for i in ask.ifaces}
    if len(ks) == 1:
        for i in ask.ifaces:
            if i["kind"] in ("slot", "cavity"):
                raise No(f"{i['id']} is a {i['kind']}; a link joins round bores and pins only")
            if i["kind"] == "bolt_pattern" and not 1 <= int(i.get("count") or 1) <= 3:
                raise No(f"{i['id']} has {i['count']} holes; a link's eyes have one hole each")
            if i["kind"] == "pad" and not i.get("d_mm"):
                raise No(f"{i['id']} is a flat face that is not round; a plate or bracket carries that")
        d = _place(ask)
    st = S.Stack(ask, "a link", THICK)
    F, wall = st.frame, ask.wall
    st.fill_pads(None)
    nodes = []
    for h in st.holes:
        n = next((n for n in nodes if math.hypot(n["u"] - h["u"], n["v"] - h["v"]) < 1e-3), None)
        if not n:
            n = {"u": h["u"], "v": h["v"], "d": 0.0, "need": 0.0, "ids": [], "L": 0.0, "screw": False}
            nodes.append(n)
        for it in [h["it"]] + h["others"]:
            n["ids"].append(it["id"])
            n["d"] = max(n["d"], it["d"])
            n["need"] = max(n["need"], it["d"] / 2 + wall, S.edge_min(it["d"], it["screw"], wall) if it["screw"] else 0.0, it["head_d"] / 2 + wall if it["head_d"] else 0.0)
            n["L"] = max(n["L"], float(it["i"].get("min_length_mm") or 0.0))
            n["screw"] |= bool(it["screw"])
    for it in st.items:
        if it["kind"] in ("boss", "pad"):
            r = it["d"] / 2 if it["kind"] == "boss" else it["i"]["d_mm"] / 2
            n = next((n for n in nodes if math.hypot(n["u"] - it["uv"][0], n["v"] - it["uv"][1]) < 1e-3), None)
            if not n:
                if it["kind"] == "pad":
                    raise No(f"{it['id']} is a flat face away from every bore; a plate or bracket carries that")
                n = {"u": it["uv"][0], "v": it["uv"][1], "d": 2 * r, "need": r, "ids": [], "L": 0.0, "screw": False}
                nodes.append(n)
            n["ids"].append(it["id"])
            n["need"] = max(n["need"], r + (1.0 if it["kind"] == "boss" else 0.0))                  # MY CHOICE: 1 mm shoulder round a pin
    if not 2 <= len(nodes) <= 6:
        raise No(f"a link joins two to six separate bores or pins, here there {'is one' if len(nodes) == 1 else f'are {len(nodes)}'}")
    # shortest tree
    todo, joined, arms = set(range(1, len(nodes))), [0], []
    dist = lambda a, b: math.hypot(nodes[a]["u"] - nodes[b]["u"], nodes[a]["v"] - nodes[b]["v"])
    while todo:
        a, b = min(((a, b) for a in joined for b in todo), key=lambda p: (round(dist(*p), 6), p))
        arms.append((a, b))
        joined.append(b)
        todo.discard(b)
    span = max(dist(a, b) for a, b in arms)
    if d is not None and not any(abs(dist(a, b) - d) < 1e-3 for a in range(len(nodes)) for b in range(a)):
        raise No(f"the stated distance of {d:g} mm is not the distance between any two bores ({', '.join(f'{dist(a, b):g}' for a, b in arms)} mm)")
    for a, b in arms:
        if dist(a, b) < nodes[a]["d"] / 2 + nodes[b]["d"] / 2 + wall:
            raise No(f"{nodes[a]['ids'][0]} and {nodes[b]['ids'][0]} are {dist(a, b):g} mm apart, which leaves no wall between them")
    # eye diameters: stated, from the overall size, or free
    for n in nodes:
        v = next((x for x in (ask.dim(*EYE, of=i) for i in n["ids"]) if x), None)
        n["D"] = v
    if any(x.get("of") is None and x["what"] in EYE for x in ask.dims):
        v = ask.dim(*EYE, of=None)
        for n in nodes:
            n["D"] = n["D"] or v
    wt = ask.dim("wall_thickness", "rim_width")
    if wt:
        for n in nodes:
            n["D"] = n["D"] or n["d"] + 2 * wt
    size = [ask.size(F.u), ask.size(F.v)]
    b = ask.dim(*ARM_W)
    b_lim = ask.bounds(*ARM_W)
    if all("eq" in s for s in size) and not any(n["D"] for n in nodes):
        raise No("the overall length and width are stated but no eye diameter, which describes a rectangular bar; the plate family makes that")
    lim = math.inf
    for j, s in enumerate(size):
        c = [n["uv"[j]] for n in nodes]
        ends = [n for n in nodes if abs(n["uv"[j]] - min(c)) < 1e-6], [n for n in nodes if abs(n["uv"[j]] - max(c)) < 1e-6]
        gap = max(c) - min(c)
        for key in ("eq", "max"):
            if key not in s:
                continue
            need = [max(n["D"] / 2 if n["D"] else n["need"] for n in e) for e in ends]
            if gap + sum(need) > s[key] + S.EPS:
                raise No(f"the bores with the eyes already fixed need {gap + sum(need):g} mm along {S.AXES[(F.u, F.v)[j]]}, more than the {s[key]:g} mm allowed")
            if key == "max":
                lim = min(lim, s[key] - gap)
                continue
            free = [n for e in ends for n in e if not n["D"]]
            if gap < S.EPS:                             # across the link: the largest eye fills the size
                if not free and max(n["D"] for n in nodes) < s[key] - 1e-3:
                    raise No(f"the stated eye diameters do not reach the overall {S.AXES[(F.u, F.v)[j]]} size of {s[key]:g} mm")
                for n in free:
                    n["D"] = s[key]
            else:                                       # along it: what is left over goes to the two end eyes alike
                left = s[key] - gap - sum(max(n["D"] for n in e) / 2 if all(n["D"] for n in e) else 0.0 for e in ends)
                open_ = [e for e in ends if not all(n["D"] for n in e)]
                if not open_ and abs(left) > 1e-3:
                    raise No(f"the eyes and their distance give {gap + sum(need):g} mm along {S.AXES[(F.u, F.v)[j]]}, not the stated {s[key]:g} mm")
                if open_:
                    spare = (left - sum(max(n["need"] for n in e) for e in open_)) / len(open_)
                    for e in open_:
                        R = max(n["need"] for n in e) + spare
                        for n in e:
                            n["D"] = n["D"] or round(2 * R, 6)
                    ask.assume("eye_diameters", [n["D"] for n in nodes], "the overall length leaves this much round the end bores, shared alike")
        if "min" in s and gap + 2 * max(n["need"] for n in nodes) < s["min"]:
            raise No(f"a smallest size of {s['min']:g} mm along {S.AXES[(F.u, F.v)[j]]} is more than the bores ask for; this family only sets exact or largest sizes")
    for n in nodes:
        if n["D"] and n["D"] / 2 < n["need"] - S.EPS:
            if n["D"] / 2 < n["d"] / 2 + wall - S.EPS:
                raise No(f"an eye of {n['D']:g} mm leaves less than a {wall:g} mm wall round the {n['d']:g} mm bore {n['ids'][0]}")
    radius, cham = S.outline_rounding(ask)
    if radius:
        raise No("a link's ends are already round; the stated fillet or corner radius has no corner to go on")
    for k in ("rib", "cutout"):
        if ask.feature(k):
            raise No(f"a {k} is stated without a place this family can give it")
    lo, hi = st.thin(span)
    if st.t_pin:
        st.check_pinned(st.t_pin)
    flat_only = ask.process in S.FLAT
    L = max(n["L"] for n in nodes)
    if flat_only and (st.extra or st.t_pin and L > st.t_pin + S.EPS):
        raise No(f"process {ask.process} makes a flat part, but a pin or a bore length stands proud of it")
    if flat_only and any(it.get("head_h") and it["head"]["cbore"] for it in st.items):
        raise No(f"process {ask.process} cannot make a counterbore")
    if flat_only and st.t_pin and st.t_pin > S.MAX_LASER_T:
        raise No(f"{st.t_pin:g} mm is more than the {S.MAX_LASER_T:g} mm a laser shop cuts")
    if flat_only:
        lo = max(lo, L)
    if st.total is not None and st.t_stated and abs(max(st.t_pin, L) + st.extra - st.total) > 1e-3:
        raise No(f"an arm of {st.t_pin:g} mm{f' with hubs of {L:g} mm' if L else ''}{f' and pins of {st.extra:g} mm' if st.extra else ''} is not the overall {S.AXES[st.k]} size of {st.total:g} mm")
    if L + st.extra > st.size_k.get("max", math.inf):
        raise No("a bore length is more than the overall size allows")
    ask.done()
    return dict(ask=ask, st=st, nodes=nodes, arms=arms, span=span, dist=dist, t=(lo, hi), b=b, b_lim=b_lim, lim=lim, cham=cham)


def match(spec):
    return S.reason(make, spec)


def _pars(P):
    """thickness and eye diameters. An eye grows to at most its bore diameter of wall, and two joined eyes never fill more than 70 % of the distance"""
    st, nodes = P["st"], P["nodes"]
    p = S.Pars()
    p.pin("t", st.t_pin) if st.t_pin else p.range("t", *P["t"])
    for n, x in enumerate(nodes):
        if x["D"]:
            p.pin(f"D{n}", x["D"])
            continue
        near = min(P["dist"](a, b) for a, b in P["arms"] if n in (a, b))
        lo = 2 * max(x["need"], x["d"] / 2 + (0.15 * x["d"] if not x["screw"] and x["d"] else 0.0))              # MY CHOICE: an eye wall of at least 0.15 d
        lo = min(lo, max(P["lim"], 2 * x["need"]))
        p.range(f"D{n}", lo, max(lo, min(3.0 * x["d"] + 4.0, 0.7 * near, P["lim"])))
    return p


def make(spec):
    P = plan(spec)
    st, ask, F, nodes, arms = P["st"], P["ask"], P["st"].frame, P["nodes"], P["arms"]
    wall, flat_only = ask.wall, ask.process in S.FLAT
    eye_hi = [x["D"] or _pars(P).free.get(f"D{n}", [0, 2 * x["need"]])[1] for n, x in enumerate(nodes)]
    biggest = max(eye_hi)
    out = []

    def build(cid, why, p, arm, flat, walls):
        feats = [F.cyl(f"eye_{n}", x["u"], x["v"], f"D{n}", 0.0, "t") for n, x in enumerate(nodes)] if arm == "strap" else []
        for m, (a, b) in enumerate(arms):
            A, B = nodes[a], nodes[b]
            da, db = (f"D{a}", f"D{b}") if arm == "hull" else (f"min(b, D{a})", f"min(b, D{b})")          # never wider than the eye it runs into
            feats.append(F.hull(f"arm_{m}", [[A["u"], A["v"], da], [B["u"], B["v"], db]], 0.0, "t"))
        # eyes are separate bodies until the arm joins them, so the arm comes first
        feats.sort(key=lambda f: f["id"].startswith("eye"))
        for f in feats:
            f["allow_overlap"] = True
        if arm == "hull":
            for m in range(len(arms)):          # the crotch between two arms, rounded so that a cutter reaches it; left out where the arms do not meet at an edge
                for o in range(m):
                    feats.append({"id": f"crotch_{o}{m}", "type": "fillet", "r": f"max({S.TOOL_R!r}, t / 11.5)", "edges": {"between": [f"arm_{o}", f"arm_{m}"]}, "optional": True})
        if P["cham"]:
            feats.append({"id": "edge_break", "type": "chamfer", "r": P["cham"], "edges": "all"})
        if "pw" in p.p:
            for m, (a, b) in enumerate(arms):
                A, B, L = nodes[a], nodes[b], P["dist"](a, b)
                cu, cv = (B["u"] - A["u"]) / L, (B["v"] - A["v"]) / L
                sa, sb = f"D{a} / 2 + gap + pw / 2", f"D{b} / 2 + gap + pw / 2"
                ends = [[S.add(A["u"], S.mul(cu, sa)), S.add(A["v"], S.mul(cv, sa)), "pw"], [S.sub(B["u"], S.mul(cu, sb)), S.sub(B["v"], S.mul(cv, sb)), "pw"]]
                if "web" in p.p:
                    feats.append(F.hull(f"pocket_{m}a", ends, 0.0, "(t - web) / 2", "cut"))
                    feats.append(F.hull(f"pocket_{m}b", ends, "(t + web) / 2", "(t - web) / 2", "cut"))
                else:
                    feats.append(F.hull(f"window_{m}", ends, 0.0, "t", "cut"))
        for it in st.items:
            if it["kind"] == "boss":
                f = F.cyl(it["id"], *it["uv"], it["d"], 0.0 if it["same"] else "t", it["length"])
                if it["same"]:
                    f["axis"] = ("+" if f["axis"][0] == "-" else "-") + f["axis"][1]
                feats.append(f)
                flat = False
        hubs = {}
        for n, x in enumerate(nodes):
            if x["L"] and not (st.t_pin and x["L"] <= st.t_pin) and not (x["L"] <= (P["t"][0] if not st.t_pin else 0)):
                feats.append(F.cyl(f"hub_{n}", x["u"], x["v"], f"D{n}", "t", S.sub(x["L"], "t"), skip_if=S.sub(x["L"], "t")))      # stands on the eye, so no two faces coincide
                hubs.update({i: S.emax("t", x["L"]) for i in x["ids"]})
                flat = False
        bad = [h for h in st.holes if h["it"]["id"] in hubs and h["it"]["head_h"]]
        if bad:
            raise No(f"{bad[0]['it']['id']}: a sunk screw head in a raised hub")
        feats += st.cuts("t", lambda h: hubs.get(h["it"]["id"], "t"))
        r = 0.5 * biggest
        u = [x["u"] for x in nodes]
        v = [x["v"] for x in nodes]
        feats += S.keepout_cuts(ask, F, min(u) - r, min(v) - r, max(u) + r, max(v) + r, "t", st.regions)
        if any(it.get("head_h") for it in st.items) or P["cham"]:
            flat = False
        return S.candidate(cid, NAME, why, p, feats, st.faces("t", hubs), walls, {"normal": F.n, "thickness": "t"} if flat else None, ask)

    def eye_walls(p):
        names = []
        for n, x in enumerate(nodes):
            if any(h["u"] == x["u"] and h["v"] == x["v"] for h in st.holes):
                names.append(p.pin(f"eye_wall{n}", f"(D{n} - {x['d']!r}) / 2"))
        return names

    small = min(x["D"] or 2 * x["need"] for x in nodes)
    plain = P["b"] is None and P["b_lim"] == (0.0, math.inf)
    if plain or P["b"] and all(x["D"] and abs(x["D"] - P["b"]) < 1e-3 for x in nodes):
        p = _pars(P)
        out.append(build("link_solid", "the arm is as wide as the eyes: one plain profile, stiffest sideways", p, "hull", True, ["t"] + eye_walls(p)))

    def strap(lo):
        p = _pars(P)
        if P["b"]:
            if P["b"] < lo - S.EPS:
                raise No(f"an arm {P['b']:g} mm wide is too narrow for this")
            p.pin("b", P["b"])
        else:
            lo = max(lo, P["b_lim"][0])
            cap = min(P["b_lim"][1], P["lim"])
            p.range("b", lo, min(cap, max(lo, 0.9 * small, min(0.35 * P["span"], 1.1 * biggest))))
        return p
    if out and st.t_pin and all("eq" in ask.size(a) for a in (F.u, F.v)):
        return out                                   # every outside dimension is stated, so nothing is left to slim down
    b_min = max(2 * wall, 4.0)
    if P["b"] and P["b"] > biggest + S.EPS and len(nodes) > 1 and P["lim"] < P["b"]:
        raise No(f"an arm {P['b']:g} mm wide does not fit the overall size")
    p = strap(min(b_min, P["b"] or b_min))
    out.append(build("link_waisted", "round eyes and a narrower arm: less weight where the stress is low", p, "strap", True, ["t", "b"] + eye_walls(p)))
    # pockets and windows need a clear length of arm between the eyes at their largest, and something to be lighter for
    rt = S.TOOL_R if ask.process in ("cnc", None) else 1.0
    clear = min(P["dist"](a, b) - (eye_hi[a] + eye_hi[b]) / 2 for a, b in arms)
    w_lo = 2 * rt + 2 * max(wall, 1.5)
    if ask.loads and (P["b"] or 1e9) >= w_lo and min(eye_hi) >= w_lo and min(P["b_lim"][1], P["lim"]) >= w_lo:
        for cid, web, why in (("link_ibeam", True, "pockets in both faces leave an I-section: nearly the bending stiffness of a solid arm for much less mass"),
                              ("link_slotted", False, "an open window along the arm: two straps carry the bending, still one flat cut")):
            if web and (flat_only or st.t_stated or st.total is not None or (st.t_pin or P["t"][1]) < 3 * wall):
                continue
            p = strap(w_lo)
            b_hi = P["b"] or p.free.get("b", [0, p.p["b"]])[1]
            gap = max(wall, 2.0)
            pw_hi = min(b_hi - 2 * wall, 0.6 * (clear - 2 * gap))                     # the window stays longer than it is wide
            if pw_hi < 2 * rt:
                continue
            if web and not st.t_pin:
                p.range("t", max(P["t"][0], 3 * wall), P["t"][1])
            p.pin("gap", gap)
            p.range("open_frac", 0.0, 0.85)
            p.pin("neck", "min(b, " + ", ".join(f"D{n}" for n in range(len(nodes))) + ")")
            p.pin("pw", f"min({2 * rt!r} + open_frac * max(neck - {w_lo!r}, 0), {pw_hi!r}, neck - {2 * wall!r})")
            p.pin("flange", "(neck - pw) / 2")
            if web:
                p.range("web_frac", 0.1, 0.6)
                p.pin("web", f"max({wall!r}, web_frac * t)")
            c = build(cid, why, p, "strap", not web, ["flange"] + (["web"] if web else ["t"]) + eye_walls(p))
            c["assumed"].append({"key": f"{cid}.opening", "value": "pockets in both faces" if web else "a window in each arm", "why": "the arm is opened to save mass; the request does not forbid it"})
            out.append(c)
    return out
