"""Openings for `cut_pieces`: zip windows with their stitch holes and pocket bags, and the lining sewn to a turned vent. Simulation only.

zip window   An open window in the leather with the zip behind it, stitched all round. It is cut in the piece that lies directly under the drawn zip: a patch pocket's own
             panel when the zip is on one (the piece below is then the back of the pocket, and stays whole), otherwise the shell piece, which also gets a two-layer cloth bag.
welt slot    A strip sewn on a shell piece becomes a pocket: a narrow slot behind it, the strip's upper long edge left open for the hand, and a two-layer cloth bag. The
             upper layer is sewn to the piece above the slot, under the strip; the lower one is caught in the strip's own lower stitching.
turned vent  The vent's allowance is folded in and the lining is sewn to it. The lining runs into the end of the centre-back seam and moves in to its full distance
             from the fold over `taper` mm, so both linings and both vent edges meet in one point and no step is left open.
"""
import fnmatch

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import substring

from .parts.core import Part, Seam, at, length

# tape: 1 1/8 in closed, chain 5.8 mm: YKK #5 brass separating zip, Fabric Wholesale Direct (shop page, undated, read 2 Jan 2027). MEASURE THE ZIP THAT IS BOUGHT.
# ASSUMED, no source found: window (the 5.8 mm chain and 3 mm of tape on each side), corner radius, tape past the window's ends, where the bag is sewn to the tape, bag depth.
ZIPS = {"window_mm": 12.0, "radius_mm": 3.0, "tape_mm": 28.6, "past_end_mm": 20.0, "bag_seam_mm": 4.0, "bag_depth_mm": 150.0, "bag_min_mm": 80.0, "in": {}, "bag": {}}
# ASSUMED, no source found: all of these. cover_mm: how far the strip reaches past the stitching above the slot; clear_mm is kept between the bag's cut edge and facings, hem and seams.
WELTS = {"pieces": [], "slot_mm": 2.0, "cover_mm": 2.0, "past_end_mm": 10.0, "bag_depth_mm": 120.0, "bag_min_mm": 60.0, "clear_mm": 2.0, "bag": {}}
TAPER = 60.0


# ---- zips -----------------------------------------------------------------------------------------------------------------
def centre_line(P, n=25):
    """n points down the middle of a strip, smoothed"""
    R = np.asarray(P.minimum_rotated_rectangle.exterior.coords)
    i = int(length(R[1:3]) > length(R[:2]))
    u = (R[i + 1] - R[i]) / np.linalg.norm(R[i + 1] - R[i])
    v, X = np.array([-u[1], u[0]]), np.asarray(P.exterior.coords)
    lo, hi, off = (X @ u).min(), (X @ u).max(), X @ v
    t, mid = np.linspace(-1, 1, 41)[5:-5], []
    for a in (lo + hi) / 2 + t * (hi - lo) / 2:
        c = P.intersection(LineString([a * u + (off.min() - 1) * v, a * u + (off.max() + 1) * v]))
        mid.append(np.asarray(c.centroid.coords[0]) @ v)
    k, s = np.polyfit(t, mid, 2), np.linspace(-1, 1, n)
    return ((lo + hi) / 2 + s * (hi - lo) / 2)[:, None] * u + np.polyval(k, s)[:, None] * v


def _longer(C, d):
    a, b = C[0] - C[1], C[-1] - C[-2]
    return np.vstack([C[0] + d * a / np.linalg.norm(a), C, C[-1] + d * b / np.linalg.norm(b)])


def _on(g, n, C, starts, chart, want=None):
    """(piece, smoothed points in it) for the line C of the applied piece n: the nearest piece it lies on"""
    X, best = [chart(n).to3d(x)[0] for x in C], None
    for b, p in g.parts.items():
        if b == n or b not in starts or p.spec["kind"] not in ("shell", "trim") or (want and want != b):
            continue
        hit = [chart(b).to2d(x) for x in X]
        d, Y = np.array([h[1] for h in hit]), np.array([h[0] for h in hit])
        if d.max() < 12 and p.polygon().contains(LineString(Y)) and (best is None or d.mean() < best[0]):
            best = (d.mean(), b, Y)
    if best is None:
        return None, None
    t, Y = np.linspace(-1, 1, len(C)), best[2]
    return best[1], np.c_[np.polyval(np.polyfit(t, Y[:, 0], 3), t), np.polyval(np.polyfit(t, Y[:, 1], 3), t)]        # no mesh jitter in a cut line


def _down(C):
    """unit normals along the line C that point to its lower side"""
    a = C[-1] - C[0]
    v = np.array([a[1], -a[0]])
    n = np.gradient(C, axis=0)
    n = np.c_[n[:, 1], -n[:, 0]] / np.linalg.norm(n, axis=1)[:, None]
    return n * np.sign((n @ v).mean()) * (1 if v[1] < 0 else -1)


def windows(g, zips, job, opts, edge_mm, Chart):
    """zips: {name: Part}. -> [records], [bag parts]; each record has `on`, `window` (closed outline), `ring` (stitch line), `tape` in the coordinates of that piece"""
    given = opts.get("zips", {})
    if given is False:
        return [], []
    o, out, bags = {**ZIPS, **given}, [], []
    starts = {p["name"]: p["start"] for p in job["patterns"] if p.get("start")}
    charts = {}

    def chart(n):
        return charts.setdefault(n, Chart(starts[n])) if n in starts else None
    for n, z in zips.items():
        r = dict(name=n, kind="zip", on=None)
        out.append(r)
        if n not in starts:
            r["problem"] = "no 3D start state, so its place is unknown"
            continue
        b, Y = _on(g, n, centre_line(z.polygon()), starts, chart, o["in"].get(n))
        if b is None:
            r["problem"] = "lies on no single piece"
            continue
        L, e = length(Y), edge_mm + 1                        # the stitching stays inside the drawn zip's ends
        mid = np.asarray(substring(LineString(Y), e, L - e).coords)
        W = LineString(mid).buffer(o["window_mm"] / 2, cap_style="flat", join_style="mitre")
        W = W.buffer(-o["radius_mm"]).buffer(o["radius_mm"], quad_segs=24)
        tape = LineString(_longer(mid, o["past_end_mm"])).buffer(o["tape_mm"] / 2, cap_style="flat", join_style="mitre")
        net = g.parts[b].polygon()
        r.update(on=b, opening_mm=round(length(mid), 1), window_mm=o["window_mm"], tape_mm=o["tape_mm"], tape_length_mm=round(length(mid) + 2 * o["past_end_mm"], 1), leather_to_edge_mm=round(net.exterior.distance(W), 1),
                 window=np.asarray(W.exterior.coords), ring=np.asarray(W.buffer(edge_mm + .05, quad_segs=24).exterior.coords), tape=np.asarray(tape.exterior.coords))
        if not net.contains(W.buffer(2 * edge_mm)):
            r["problem"] = "no room for the window and its stitching"
        if g.parts[b].spec["kind"] == "trim":
            r["bag"] = f"none: {b} is the front of the pocket and the piece below it is the back"
            continue
        C, t = _longer(mid, o["past_end_mm"]), o["tape_mm"] / 2 - o["bag_seam_mm"]
        v = _down(C)
        bags += _bag(r, n, g.parts[b], C - t * v, C + t * v, {"depth": o["bag_depth_mm"], "to": v.mean(0), **o["bag"].get(n, {})}, g.parts[b].polygon().buffer(-12), o["bag_min_mm"])
    return out, bags


def slots(g, made, job, opts, edge_mm, Chart):
    """-> [records], [bag parts] for opts["welts"]; like `windows`, with `ring` the open stitch row above the slot and `open` the strip's direction that stays unsewn"""
    o, out, bags, charts = {**WELTS, **opts.get("welts", {})}, [], [], {}
    starts = {p["name"]: p["start"] for p in job["patterns"] if p.get("start")}

    def chart(n):
        return charts.setdefault(n, Chart(starts[n])) if n in starts else None
    for n in [n for n in g.parts if any(fnmatch.fnmatch(n, w) for w in o["pieces"])]:
        r = dict(name=n, kind="welt", on=None)
        out.append(r)
        C = centre_line(g.parts[n].polygon())
        b, Y = _on(g, n, C, starts, chart) if n in starts else (None, None)
        if b is None or g.parts[b].spec["kind"] != "shell":
            r["problem"] = "does not lie on one shell piece"
            continue
        v, mid = _down(Y), LineString(Y)
        at_ = np.array([mid.project(Point(y)) for y in Y])

        def reach_of(ring, sign):
            """how far the strip's edge or stitching really lies from the middle line, at every point of it: a straight taper that is never more than measured"""
            q = np.array([chart(b).to2d(chart(n).to3d(x)[0])[0] for x in ring.segmentize(2.0).coords])
            t = np.array([mid.project(Point(x)) for x in q])
            h = np.array([sign * (x - np.asarray(mid.interpolate(a).coords[0])) @ v.mean(0) for x, a in zip(q, t)])
            ok = (h > 0) & (t > 6 * edge_mm) & (t < mid.length - 6 * edge_mm)
            k = np.polyfit(t[ok], h[ok], 1)
            return np.polyval(k, at_) - max(0, (np.polyval(k, t[ok]) - h[ok]).max())
        P = g.parts[n].polygon()
        sewn, edge = reach_of(P.buffer(-edge_mm, join_style="mitre").exterior, 1), reach_of(P.exterior, -1)
        side = np.array([-(C[-1] - C[0])[1], (C[-1] - C[0])[0]]) / length(C[[0, -1]])
        m = C[len(C) // 2]
        up = [chart(b).to2d(chart(n).to3d(m + k * side)[0])[0] for k in (5., -5.)]
        r["open"] = (side if (up[0] - up[1]) @ v.mean(0) < 0 else -side).tolist()
        top = sewn - edge_mm - .3 - o["slot_mm"]             # the slot's upper edge; its lower edge is 3 mm and a bit from the strip's lower stitching
        row = top - edge_mm - .05
        r["strip_covers_stitching_mm"] = round(float((edge + row).min()), 1)
        if r["strip_covers_stitching_mm"] < o["cover_mm"]:
            r["problem"] = f"the strip is {(edge + sewn).min() + edge_mm:.1f} mm wide, too narrow to hide the slot and its stitching"
            continue
        cut = lambda E: np.asarray(substring(LineString(E), (e := 2 * edge_mm + 1), LineString(E).length - e).coords)  # noqa: E731
        W = LineString(cut(Y + (top + o["slot_mm"] / 2)[:, None] * v)).buffer(o["slot_mm"] / 2, cap_style="flat", join_style="mitre")
        W = W.buffer(-.49 * o["slot_mm"]).buffer(.49 * o["slot_mm"], quad_segs=24)
        ring = cut(Y + row[:, None] * v)
        net = g.parts[b].polygon()
        behind = {q.name: q.polygon() for q in made if q.spec["of"] == b and q.spec["kind"] == "facing"}
        r.update(on=b, opening_mm=round(length(ring), 1), slot_mm=o["slot_mm"], window=np.asarray(W.exterior.coords), ring=ring, leather_to_edge_mm=round(net.exterior.distance(W), 1),
                 slot_clear_mm={k: round(P.distance(W), 1) for k, P in behind.items()})
        if not net.contains(W.buffer(2 * edge_mm)) or min(r["slot_clear_mm"].values(), default=99) < edge_mm:
            r["problem"] = "no room for the slot and its stitching"
        past = o["past_end_mm"] - 2 * edge_mm - 1
        room = net.buffer(-10 - o["clear_mm"])               # clear of the turned-in allowances, and of every facing
        for P in behind.values():
            room = room.difference(P.buffer(o["clear_mm"]))
        new = _bag(r, n, g.parts[b], _longer(Y + row[:, None] * v, past), _longer(Y + sewn[:, None] * v, past), {"depth": o["bag_depth_mm"], "to": (0, -1), "level": True, **o["bag"].get(n, {})}, room.buffer(-10), o["bag_min_mm"])
        if new:
            B = new[0].polygon().buffer(10, join_style="mitre")
            r["bag"]["clear_mm"] = {**{k: round(P.distance(B), 1) for k, P in behind.items()}, **{e: round(LineString(E).distance(B), 1) for e, E in g.parts[b].edges.items()}}
        bags += new
    return out, bags


def _bag(r, n, p, up, low, q, room, least):
    """Two cloth layers in the coordinates of the shell piece, hanging from the lines `up` and `low`, then sewn to each other. level: a bottom square to the
    direction the bag hangs in, `depth` below the lower end; otherwise every point of the opening gets the same depth."""
    d = np.asarray(q["to"], float) / np.linalg.norm(q["to"])
    for depth in np.arange(q["depth"], least - 1, -5.0):
        a, b = low[0] @ d, low[-1] @ d
        da, db = (max(a, b) + depth - a, max(a, b) + depth - b) if q.get("level") else (depth, depth)
        loop = _rounded(np.array([low[-1], low[-1] + db * d, low[0] + da * d, low[0]]), 25.0)
        if room.contains(Polygon(np.vstack([up, loop]))):
            break
    else:
        r["problem"] = f"no room for a bag {least:g} mm deep"
        return []
    r["bag"] = dict(depth_mm=float(depth), asked_mm=float(q["depth"]), pieces=[f"{n}_bag_back", f"{n}_bag_front"])
    out = []
    for k, E in (("back", dict(top=up, end_b=np.array([up[-1], low[-1]]), bag=loop, end_a=np.array([low[0], up[0]]))), ("front", dict(top=low, bag=loop))):
        b = Part(f"{n}_bag_{k}", p.base, {e: x.copy() for e, x in E.items()}, side=p.side)
        b.spec = {"kind": "lining", "of": p.name, "what": f"pocket bag, {k}", "finish": {e: "plain" for e in E}}
        out.append(b)
    return out


def _rounded(P, r):
    """the open line P with its inner corners rounded"""
    out = [P[0]]
    for a, b, c in zip(P, P[1:], P[2:]):
        u, v = (a - b) / np.linalg.norm(a - b), (c - b) / np.linalg.norm(c - b)
        s = np.linspace(0, 1, 13)[:, None]
        out += list((1 - s) ** 2 * (b + r * u) + 2 * s * (1 - s) * b + s ** 2 * (b + r * v))
    return np.array([*out, P[-1]])


def sew_bags(g, bags):
    for b in bags:
        g.add(b)
    for b, f in zip(bags[::2], bags[1::2]):
        g.sew(Seam(b.name, "bag", f.name, "bag", 0., 1., 0., 1., kind="plain"))


# ---- vents ----------------------------------------------------------------------------------------------------------------
def vent_runs(types):
    """runs of neighbouring edges that are turned vents: [(edge before, [edges], edge after)]"""
    N = list(types)
    on = [types[e] == "turned vent" for e in N]
    out = []
    for i in range(len(N)):
        if on[i] and not on[i - 1]:
            k = i
            run = []
            while on[k % len(N)] and len(run) < len(N):
                run.append(N[k % len(N)])
                k += 1
            out.append((N[i - 1], run, N[k % len(N)]))
    return out


def vent_strip(p, types, run, d):
    """(area the lining leaves free along a run of turned vent edges, its inner line). 0 wide where the run meets a sewn seam, d wide from TAPER on and at the hem."""
    before, E, after = run
    X = np.vstack([p.edges[E[0]], *[p.edges[e][1:] for e in E[1:]]])
    X = np.asarray(LineString(X).simplify(.05).coords)
    hem = [types[e] == "faced hem" for e in (before, after)]
    Y = _longer(X, 40.0)
    X = np.vstack([Y[:1] if hem[0] else Y[:0], X, Y[-1:] if hem[1] else Y[:0]])
    l = LineString(X)
    taper = min(TAPER, .5 * l.length)
    s = sorted({*(l.project(Point(x)) for x in X[1:-1]), 0., l.length, *([taper] if not hem[0] else []), *([l.length - taper] if not hem[1] else [])})
    X = np.array([l.interpolate(x).coords[0] for x in s])
    w = np.array([d * min(1., 1. if hem[0] else x / taper, 1. if hem[1] else (l.length - x) / taper) for x in s])
    u = np.diff(X, axis=0)
    u /= np.linalg.norm(u, axis=1)[:, None]
    n = np.c_[-u[:, 1], u[:, 0]] * (1 if p.polygon().exterior.is_ccw else -1)        # inwards
    a, b = np.vstack([n[:1], n]), np.vstack([n, n[-1:]])
    I = X + w[:, None] * (a + b) / np.maximum(1 + (a * b).sum(1), .2)[:, None]
    return Polygon(np.vstack([X, I[::-1]])).buffer(.005), I


def sew_vent(g, p, q, run, line):
    """Name the lining's edges along `line` in_<vent edge> and sew them to the turned allowance, from above the hem facing up to the seam"""
    l, ren = LineString(line), {}
    for k, E in q.edges.items():
        if k.startswith("inner") and max(l.distance(Point(at(E, x))) for x in (0, .25, .5, .75, 1)) < .1:
            e = min(run[1], key=lambda e: LineString(p.edges[e]).distance(Point(at(E, .5))))
            ren[k] = f"in_{e}" if f"in_{e}" not in ren.values() else k
    q.edges = {ren.get(k, k): E for k, E in q.edges.items()}
    q.spec["finish"] = {**{ren.get(k, k): t for k, t in q.spec["finish"].items()}, **{k: "plain" for k in ren.values()}}
    for k in ren.values():
        if not k.startswith("in_"):
            continue
        e, E = k[3:], q.edges[k]
        F = LineString(p.edges[e])
        a, b = (F.project(Point(x), normalized=True) for x in (E[0], E[-1]))
        for s in g.seams:                                    # the lowest part is closed by the hem facing
            if (s.a, s.ea) == (p.name, e) and s.kind == "facing":
                lo, hi = sorted((s.a0, s.a1))
                a, b = ([max(x, hi) for x in (a, b)] if lo < .01 else [min(x, lo) for x in (a, b)])
        y = [LineString(E).project(F.interpolate(x, normalized=True), normalized=True) for x in (a, b)]
        g.sew(Seam(p.name, e, q.name, k, a, b, *y, kind="turned lining"))


def vent_gaps(g, types, lined):
    """[(piece.edge, mm of a turned vent edge that no facing and no lining closes)]"""
    out = []
    for n in lined:
        for e, t in types[n].items():
            if t == "turned vent":
                c = sum(abs(s.a1 - s.a0) for s in g.seams if (s.a, s.ea) == (n, e) and s.kind in ("facing", "turned lining"))
                out.append((f"{n}.{e}", round((1 - c) * g.parts[n].length(e), 1)))
    return out


__all__ = ["windows", "slots", "WELTS", "sew_bags", "centre_line", "vent_runs", "vent_strip", "sew_vent", "vent_gaps", "ZIPS", "TAPER"]
