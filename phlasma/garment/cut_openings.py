"""Openings for `cut_pieces`: zip windows with their stitch holes and pocket bags, and the lining sewn to a turned vent. Simulation only.

zip window   An open window in the leather with the zip behind it, stitched all round. It is cut in the piece that lies directly under the drawn zip: a patch pocket's own
             panel when the zip is on one (the piece below is then the back of the pocket, and stays whole), otherwise the shell piece, which also gets a two-layer cloth bag.
turned vent  The vent's allowance is folded in and the lining is sewn to it. The lining runs into the end of the centre-back seam and moves in to its full distance
             from the fold over `taper` mm, so both linings and both vent edges meet in one point and no step is left open.
"""
import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import substring

from .parts.core import Part, Seam, at, length

# tape: 1 1/8 in closed, chain 5.8 mm: YKK #5 brass separating zip, Fabric Wholesale Direct (shop page, undated, read 2 Jan 2027). MEASURE THE ZIP THAT IS BOUGHT.
# ASSUMED, no source found: window (the 5.8 mm chain and 3 mm of tape on each side), corner radius, tape past the window's ends, where the bag is sewn to the tape, bag depth.
ZIPS = {"window_mm": 12.0, "radius_mm": 3.0, "tape_mm": 28.6, "past_end_mm": 20.0, "bag_seam_mm": 4.0, "bag_depth_mm": 150.0, "bag_min_mm": 80.0, "in": {}, "bag": {}}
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
        r = dict(zip=n, on=None)
        out.append(r)
        if n not in starts:
            r["problem"] = "no 3D start state, so its place is unknown"
            continue
        C = centre_line(z.polygon())
        X, best = [chart(n).to3d(x)[0] for x in C], None
        for b, p in g.parts.items():
            if b not in starts or p.spec["kind"] not in ("shell", "trim") or (n in o["in"] and o["in"][n] != b):
                continue
            hit = [chart(b).to2d(x) for x in X]
            d, Y = np.array([h[1] for h in hit]), np.array([h[0] for h in hit])
            if d.max() < 12 and p.polygon().contains(LineString(Y)) and (best is None or d.mean() < best[0]):
                best = (d.mean(), b, Y)
        if best is None:
            r["problem"] = "lies on no single piece"
            continue
        _, b, Y = best
        t = np.linspace(-1, 1, len(Y))
        Y = np.c_[np.polyval(np.polyfit(t, Y[:, 0], 3), t), np.polyval(np.polyfit(t, Y[:, 1], 3), t)]        # no mesh jitter in a cut line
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
        bags += _bag(r, n, g.parts[b], mid, o)
    return out, bags


def _bag(r, n, p, mid, o):
    """Two cloth layers in the coordinates of the shell piece: one sewn to each side of the zip tape, then to each other"""
    q = {"depth": o["bag_depth_mm"], "to": None, **o["bag"].get(n, {})}
    C = _longer(mid, o["past_end_mm"])
    a = (C[-1] - C[0]) / np.linalg.norm(C[-1] - C[0])
    v = np.array([a[1], -a[0]])
    v = v if v[1] < 0 else -v                                # square to the zip, downwards
    d = v if q["to"] is None else np.asarray(q["to"], float) / np.linalg.norm(q["to"])
    t = o["tape_mm"] / 2 - o["bag_seam_mm"]
    nrm = np.gradient(C, axis=0)
    nrm = np.c_[nrm[:, 1], -nrm[:, 0]] / np.linalg.norm(nrm, axis=1)[:, None]
    nrm = nrm * np.sign((nrm @ v).mean())
    low, up = C + t * nrm, C - t * nrm
    room = p.polygon().buffer(-12)
    for depth in np.arange(q["depth"], o["bag_min_mm"] - 1, -5.0):
        loop = _rounded(np.array([low[-1], low[-1] + depth * d, low[0] + depth * d, low[0]]), 25.0)
        if room.contains(Polygon(np.vstack([up, loop]))):
            break
    else:
        r["problem"] = f"no room for a bag {o['bag_min_mm']:g} mm deep"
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


__all__ = ["windows", "sew_bags", "centre_line", "vent_runs", "vent_strip", "sew_vent", "vent_gaps", "ZIPS", "TAPER"]
