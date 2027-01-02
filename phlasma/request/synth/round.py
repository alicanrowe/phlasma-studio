"""Turned parts: everything shares one axis (spacers, bushings, standoffs, flanges, washers, stepped shafts, round caps and cups).

Topologies: straight (one outside diameter), flanged (a flange where the bolt holes are and a slimmer hub), tapered (the same with a cone between the two),
waisted (a slimmer middle between two end faces), spool (a flange at each end). The slimmer ones are offered only while the request leaves that diameter open."""
import math

from . import _shared as S
from ._shared import No

NAME = "round"
OD = ("outer_diameter", "od", "outside_diameter", "diameter", "flange_diameter")
LEN = ("length", "height", "thickness", "overall_length", "total_length", "plate_thickness")
HUB_D, FLANGE_T = ("hub_diameter", "hub_od"), ("flange_thickness",)


def plan(spec):
    ask = S.Ask(spec)
    st = S.Stack(ask, "a turned part", LEN)
    if not any(d["what"] in OD or "diameter" in d["what"] for d in ask.dims) and any("eq" in ask.sizes.get(a, {}) for a in (S.AXES[st.frame.u], S.AXES[st.frame.v])):
        raise No("the overall size is stated but no diameter, which describes a rectangular part")
    F, wall = st.frame, ask.wall
    if ask.process in S.FLAT and not st.t_pin:
        ask.assume("thickness", "one sheet", f"process {ask.process}")
    size = [dict(ask.size(F.u)), dict(ask.size(F.v))]
    od = {round(v, 6): n for v, n in ((ask.dim(*OD), "the stated diameter"), (size[0].get("eq"), f"the size along {S.AXES[F.u]}"), (size[1].get("eq"), f"the size along {S.AXES[F.v]}")) if v}
    if len(od) > 1:
        raise No("not round: " + " but ".join(f"{n} is {v:g} mm" for v, n in od.items()))
    od = next(iter(od), None)
    lim = ask.bounds(*OD)
    od_min = max(lim[0], *(s.get("min", 0.0) for s in size))
    od_max = min(lim[1], *(s.get("max", math.inf) for s in size))
    bosses = [it for it in st.items if it["kind"] == "boss"]
    if not st.items and not od:
        raise No("no interfaces and no diameter, so there is nothing to turn")
    # the axis, and everything on it
    central = [it for it in st.items if it["kind"] in ("bore", "boss") or it.get("d") and it["kind"] == "cavity" or it["kind"] == "pad" and it["i"].get("d_mm") or
               it["kind"] == "bolt_pattern" and (len(it["pts"]) == 1 or it["i"].get("layout") == "circle")]
    if st.items and not central and not od:
        raise No("nothing round to turn about: no bore, peg, round face, single hole or bolt circle")
    if not od and any(math.hypot(h["u"] - st.holes[0]["u"], h["v"] - st.holes[0]["v"]) > 1e-3 for h in st.holes) and not any(it["kind"] in ("bore", "boss", "cavity") or it["kind"] == "bolt_pattern" and it["i"].get("layout") == "circle" for it in central):
        raise No("only flat hole patterns and no stated diameter; the plate family makes that")
    c = central[0]["uv"] if central else [0.0, 0.0]
    away = [it for it in st.items if math.hypot(it["uv"][0] - c[0], it["uv"][1] - c[1]) > 1e-3]
    disc = bool(od and st.items and (away or not central) and all(it["kind"] in ("slot", "bore", "bolt_pattern", "cavity") for it in st.items))          # a round plate with openings beside its middle
    if disc:
        c = [0.0, 0.0]
        ask.assume("outline_centre", c, "openings are placed from the middle of the round plate")
    for it in st.items if not disc else ():
        if math.hypot(it["uv"][0] - c[0], it["uv"][1] - c[1]) > 1e-3:
            raise No(f"{it['id']} is {math.hypot(it['uv'][0] - c[0], it['uv'][1] - c[1]):g} mm off the axis of {central[0]['id']}; a turned part has one axis")
        if it["kind"] == "bolt_pattern" and it["i"].get("layout") == "line" and not od:
            raise No(f"{it['id']} is a row of holes and no diameter is stated; the plate family makes that")
    full = od or od_max if (od or od_max < math.inf) else None
    for it in st.items:                                  # open pads are the whole end face of the stated diameter, or as large as the rest needs
        if it["kind"] == "pad" and "pad_null" in it and all(it["pad_null"]):
            del it["pad_null"]
            inner = max([2 * (math.hypot(r["c"][0] - c[0], r["c"][1] - c[1]) + r["r"]) for r in st.regions if "r" in r] or [10.0])
            d = float(full if od else max(inner, od_min))
            it["i"]["d_mm"] = round(d, 4)
            ask.assume(f"{it['id']}.d_mm", round(d, 4), "contact face not stated, the whole stated diameter" if od else "contact face not stated, the smallest face that holds the other features")
            st.regions.append({"id": it["id"], "c": it["uv"], "r": d / 2, "hard": d / 2, "hole": False})
    st.fill_pads(None)
    reach = {}                                           # radius each interface needs, by the key used for its wall
    for r in st.regions:
        h = math.hypot(r["c"][0] - c[0], r["c"][1] - c[1])
        hard, near = (h + r["hard"], h + r["r"]) if "r" in r else [math.hypot(abs(r["c"][0] - c[0]) + r["half"][0], abs(r["c"][1] - c[1]) + r["half"][1])] * 2
        a = reach.setdefault(r["id"], [0.0, 0.0])
        a[0], a[1] = max(a[0], hard), max(a[1], near)
    for it in st.items:                                  # a slot that lies at an angle reaches less far than the box round it
        if it["kind"] == "slot" and it["id"] in reach:
            reach[it["id"]] = [max(math.hypot(u - c[0], v - c[1]) for p in it["pts"] for u, v, _ in S.slot_circles(it["uv"][0] + p[0], it["uv"][1] + p[1], it["w"], it["l"], it["along"])) + it["w"] / 2 + wall] * 2
    need, like = (max((v[j] for v in reach.values()), default=0.0) for j in (0, 1))
    worst = max(reach, key=lambda i: reach[i][0]) if reach else None
    cap = od or od_max
    if 2 * need > cap + S.EPS:
        raise No(f"{worst} needs a diameter of {2 * need:g} mm with a {wall:g} mm wall, but the part is {'' if od else 'at most '}{cap:g} mm")
    wt = ask.dim("wall_thickness", "wall")
    holes = [h for h in st.holes if math.hypot(h["u"] - c[0], h["v"] - c[1]) < 1e-3]
    cups = [it for it in st.items if it["kind"] == "cavity" and "d" in it]
    hub_d, hub_lim, tf = ask.dim(*HUB_D), ask.bounds(*HUB_D), ask.dim(*FLANGE_T)
    if wt:
        din = max([h["d"] for h in holes] + [it["d"] for it in cups] or [0.0])
        if not din:
            raise No("a wall thickness is stated but there is no bore or round cavity for it to go round")
        w_od = din + 2 * wt
        if hub_d and abs(hub_d - w_od) > 1e-3 or od and abs(od - w_od) > 1e-3 and hub_d is None and not [h for h in st.holes if h not in holes]:
            raise No(f"a {wt:g} mm wall round {din:g} mm gives {w_od:g} mm, not the stated {hub_d or od:g} mm")
        if [h for h in st.holes if h not in holes] or od and abs(od - w_od) > 1e-3:
            hub_d = w_od
        else:
            od = w_od
            if od < 2 * need - S.EPS or od > od_max + S.EPS:
                raise No(f"a {wt:g} mm wall gives a diameter of {od:g} mm, outside what the other features allow")
    radius, cham = S.outline_rounding(ask)
    if radius:
        raise No("a corner radius or fillet on a turned part is not something this family places; a chamfer is")
    if ask.feature("rib") or ask.feature("cutout"):
        raise No("a rib or an unplaced cutout is not turned")
    floor = ask.dim("floor_thickness", "end_thickness")
    bore_L = max([st.bore_need(it) for it in st.items] or [0.0])
    L = st.t_pin
    if floor:
        if len(cups) != 1:
            raise No("a floor thickness is stated but there is not exactly one round cavity")
        v = cups[0]["depth"] + floor
        if L and abs(L - v) > 1e-3:
            raise No(f"{cups[0]['depth']:g} mm deep plus a {floor:g} mm floor is {v:g} mm, not the stated {L:g} mm")
        L = v
    lo, hi = st.thin(2 * max(need, (od or 0.0) / 2))
    # cavities from both ends must leave a wall between them
    deep = sum(max([it["depth"] for it in cups if it["same"] is s and it["depth"]] or [0.0]) for s in (True, False))
    lo = max(lo, bore_L, deep + (wall if deep else 0.0))
    hi = min(max(hi, 1.5 * lo, 3 * (od or 2 * need) if not bosses else 0.0), st.t_max)
    if L:
        st.check_pinned(L)
        if bore_L > L + S.EPS:
            raise No(f"a bore needs {bore_L:g} mm of length but the part is {L:g} mm long")
        if deep > L + S.EPS:
            raise No(f"cavities {deep:g} mm deep in total do not fit in {L:g} mm")
        if L > S.MAX_LASER_T and ask.process in S.FLAT:
            raise No(f"{L:g} mm is more than the {S.MAX_LASER_T:g} mm a laser shop cuts")
    elif ask.process in S.FLAT and bore_L:
        raise No(f"process {ask.process} makes a flat part, not a bore length")
    if st.total is not None and st.t_stated and abs(L + st.extra - st.total) > 1e-3:
        raise No(f"a length of {L:g} mm{f' plus pegs {st.extra:g} mm' if st.extra else ''} is not the overall {S.AXES[st.k]} size of {st.total:g} mm")
    if ask.process in S.FLAT and (bosses or any(it.get("depth") and it["depth"] < (L or 1e9) - S.EPS or it.get("head_h") and it["head"]["cbore"] for it in st.items)):
        raise No(f"process {ask.process} makes a flat part, without pegs, blind holes or counterbores")
    if len([b for b in bosses if b["same"]]) > 1 or len([b for b in bosses if not b["same"]]) > 1:
        raise No("more than one peg on the same end")
    ask.done()
    off = {s: [h for h in st.holes if h not in holes and any(x["same"] is s for x in [h["it"]] + h["others"])] for s in (True, False)}
    return dict(ask=ask, st=st, c=c, od=od, od_lo=max(min(float(math.ceil(2 * like - 1e-6)), cap) if 2 * like <= cap else 2 * need, od_min), od_max=od_max, L=L, l=(lo, hi), cham=cham, holes=holes, off=off, cups=cups,
                hub_d=hub_d, hub_lim=hub_lim, tf=tf, reach=reach, need=need, disc=disc)


def match(spec):
    return S.reason(make, spec)


def _pars(P):
    p = S.Pars()
    p.pin("L", P["L"]) if P["L"] else p.range("L", *P["l"])
    p.pin("OD", P["od"]) if P["od"] else p.range("OD", P["od_lo"], max(P["od_lo"], min(P["od_max"], 2.0 * P["od_lo"] + 4.0)))      # MY CHOICE: up to twice the diameter the features need
    return p


def _emit(P, p, cid, why, profile, walls, flat=False, extra=(), layer=None):
    st, ask, F, (u, v) = P["st"], P["ask"], P["st"].frame, P["c"]
    prof = [[S.mul(0.5, d), S.mul(-F.s, q)] for d, q in profile]
    feats = [{"id": "body", "type": "revolve", "axis": F.n, "at": F.xyz(u, v, F.w(0.0)), "profile": prof}]
    if P["cham"]:
        feats.append({"id": "edge_break", "type": "chamfer", "r": P["cham"], "edges": "all"})
    for it in st.items:
        if it["kind"] == "boss":
            f = F.cyl(it["id"], u, v, it["d"], 0.0 if it["same"] else "L", it["length"])
            if it["same"]:
                f["axis"] = ("+" if f["axis"][0] == "-" else "-") + f["axis"][1]
            feats.append(f)
    feats += st.cuts("L", layer=layer)
    flat = flat and not P["cham"] and not any(it.get("depth") and it["depth"] != P["L"] or it.get("head_h") or it["kind"] == "boss" for it in st.items) and not any(h.get("stacked") for h in st.holes)
    for n, kb in enumerate(ask.spec.get("keepouts") or []):        # a turned part cannot be notched, so a keep-out must miss it or the judge fails it
        ask.assume(f"keepout_{n}", "checked by the judge", "the turned outline is not cut around it")
    return S.candidate(cid, NAME, why, p, feats, st.faces("L"), walls, {"normal": F.n, "thickness": "L"} if flat else None, ask, extra)


def make(spec):
    P = plan(spec)
    st, ask, w = P["st"], P["ask"], P["ask"].wall
    out = []
    inner = max([h["d"] + 2 * w for h in P["holes"]] + [max(h["it"]["head_d"], 0.0) + 2 * w for h in P["holes"] if h["it"]["head_h"]] + [it["d"] + 2 * w for it in P["cups"]] + [max(3 * w, 4.0)])
    ends = {s: max([P["reach"][it["id"]][1] * 2 for it in st.items if it["same"] is s and it["kind"] in ("pad", "boss") and it["id"] in P["reach"]] or [0.0]) for s in (True, False)}
    slots = any(it["kind"] == "slot" or it["kind"] == "cavity" and "w" in it for it in st.items)
    near, far = P["off"][True], P["off"][False]
    stepped = bool(P["hub_d"] or P["tf"] or P["hub_lim"][0] or P["hub_lim"][1] < math.inf)
    walls = ["tube"] if P["holes"] or P["cups"] else []
    bore = max([h["d"] for h in P["holes"]] + [it["d"] for it in P["cups"]] or [0.0])

    def tube(p, d):
        if walls:
            p.pin("tube", S.mul(0.5, S.sub(d, bore)))

    if not stepped:
        p = _pars(P)
        tube(p, "OD")
        out.append(_emit(P, p, "round_straight", "one outside diameter: turned or sawn from bar in one go", [[0.0, 0.0], ["OD", 0.0], ["OD", "L"], [0.0, "L"]], walls, flat=True))
    flat_only = ask.process in S.FLAT
    if P["disc"]:
        if stepped:
            raise No("a hub or flange is stated, but openings beside the axis leave no room for it")
        return out
    if stepped and (flat_only or slots):
        raise No("a hub or flange is stated, but " + (f"process {ask.process} makes a flat part" if flat_only else "a slot or pocket in the end face leaves no room for it"))
    fully = P["od"] and P["L"] and not stepped and not ask.loads
    if not flat_only and not slots and not fully and (near or far or stepped or P["od"] and ask.loads):
        two = bool(near and far)
        side = True if near or not far else False                  # the end the flange is on
        other = ends[not side]
        # room for screw heads on the hub side of the flange
        room = min([2 * math.hypot(h["u"] - P["c"][0], h["v"] - P["c"][1]) - max(S.SCREWS[h["it"]["screw"]]["washer"] if h["it"]["screw"] else 2 * h["d"], h["it"]["head_d"]) for h in near + far] or [(P["od"] or P["od_lo"]) * 0.95])
        d_lo, d_hi = max(inner, 0.0 if two else other, P["hub_lim"][0]), min(room, P["hub_lim"][1])
        why_not = f"the hub needs at least {d_lo:g} mm and the screw heads leave {d_hi:g} mm" if d_lo > d_hi else None
        L_lo = P["L"] or P["l"][0]
        sunk = max([h["it"]["head_h"] for h in near + far] or [0.0])
        f_lo = max(w, 1.5, sunk + (w if sunk else 0.0))          # a wall under the sunk head
        n_f = 2 if two else 1
        if P["tf"]:
            f_lo = P["tf"]
        if L_lo < n_f * f_lo + 3.0 and not P["L"]:
            L_lo = n_f * f_lo + 3.0                                # leave at least 3 mm of hub
        if L_lo < n_f * f_lo + 1.0:
            why_not = why_not or f"{n_f} flange{'s' * (two)} of {f_lo:g} mm leave no hub in {L_lo:g} mm"
        if P["hub_d"] and not d_lo - S.EPS <= P["hub_d"] <= d_hi + S.EPS:
            raise No(f"the stated hub of {P['hub_d']:g} mm does not fit: it has to be between {d_lo:g} and {d_hi:g} mm for the bore wall, the end face and the screw heads")
        if why_not and stepped:
            raise No(why_not)
        if not why_not:
            def base():
                p = _pars(P)
                if not P["L"]:
                    p.range("L", max(P["l"][0], L_lo), max(P["l"][1], L_lo))
                p.pin("hub", P["hub_d"]) if P["hub_d"] else p.range("hub", d_lo, d_hi)
                if P["tf"]:
                    p.pin("flange", P["tf"])
                else:
                    p.range("flange_frac", 0.02, 0.45 if two else 0.7)
                    p.pin("flange", f"min(max({f_lo!r}, flange_frac * L), (L - 1.0) / {n_f})")
                tube(p, "hub")
                return p
            fl = "flange"
            wl = walls + ["flange"]
            note = [{"key": "flange_end", "value": "at the mounting face" if side else "at the far face", "why": "the bolt holes are there"}] if near or far else []
            a = (lambda q: q) if side else (lambda q: S.sub("L", q))
            axis = [id(h) for h in P["holes"]]

            def layer(h, it, two=two, side=side):
                near_end = it["same"] if two else side
                return None if id(h) in axis else (0.0 if near_end else "L - flange", "flange")
            if two:
                out.append(_emit(P, base(), "round_spool", "a flange at each end on a slimmer hub: the material sits where the bolts are",
                                 [[0.0, 0.0], ["OD", 0.0], ["OD", fl], ["hub", fl], ["hub", "L - flange"], ["OD", "L - flange"], ["OD", "L"], [0.0, "L"]], wl, layer=layer))
            else:
                out.append(_emit(P, base(), "round_flanged", "a bolted flange with a slimmer hub: lighter than a full block of the flange's diameter",
                                 [[0.0, a(0.0)], ["OD", a(0.0)], ["OD", a(fl)], ["hub", a(fl)], ["hub", a("L")], [0.0, a("L")]], wl, extra=note, layer=layer))
                if ask.loads and not P["hub_d"] and d_hi - d_lo > 2.0:
                    p = base()
                    p.range("cone_frac", 0.15, 1.0)
                    p.pin("cone_d", f"hub + 0.9 * ({d_hi!r} - hub)")
                    p.pin("cone_q", "flange + cone_frac * (L - flange)")
                    out.append(_emit(P, p, "round_tapered", "the flange runs into the hub through a cone, which spreads the bending at the root",
                                     [[0.0, a(0.0)], ["OD", a(0.0)], ["OD", a(fl)], ["cone_d", a(fl)], ["hub", a("cone_q")], ["hub", a("L")], [0.0, a("L")]], wl, extra=note, layer=layer))
    if not flat_only and not slots and not stepped and not fully and not near and not far and ask.loads and (P["L"] or P["l"][1]) > 12.0 and not P["cups"]:
        p = _pars(P)
        if not P["L"]:
            p.range("L", max(P["l"][0], 12.0), P["l"][1])
        p.range("waist_frac", 0.0, 0.9)
        p.range("end_frac", 0.08, 0.35)
        p.pin("waist", f"{inner!r} + waist_frac * (OD - {inner!r})")
        p.pin("end", "end_frac * L")
        tube(p, "waist")
        if (P["od"] or P["od_lo"]) > inner + 1.0 and not any(h["it"]["head_h"] for h in P["holes"]):
            out.append(_emit(P, p, "round_waisted", "full faces at both ends and a slimmer middle",
                             [[0.0, 0.0], ["OD", 0.0], ["OD", "end"], ["waist", "end"], ["waist", "L - end"], ["OD", "L - end"], ["OD", "L"], [0.0, "L"]], walls + ["end"]))
    return out
