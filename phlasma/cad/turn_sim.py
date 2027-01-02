"""Replay of a 2-axis lathe program against the finished part. Simulation only: nothing here has been turned.

Everything happens in the half plane through the spindle axis: z along it (the finished front face is z = 0, the chuck lies at -z), r the radius. Stock, part, jaws and tools are polygons there, and stock is taken away by the
exact sweep of the cutter's outline along each move. Lengths are mm.

The part's outline comes from the mesh of the STEP file, cut by half planes at several angles (`outline`); the planner in turn.py takes its own from the exact faces. The moves come from the program text, read back by turn_post.read.
What is checked, each one a number against a limit (`judge`): nothing cut too deep, nothing left over, no shank, holder or rapid in the stock, no tool in the jaws, nothing cut loose before the end, width of cut, feed and surface
speed inside the tool's limits, and for threads the lead, the depth, the flanks and a common start of all passes.
"""
from __future__ import annotations

import math

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box

GOUGE, LEFT = 0.02, 0.05                                            # mm: the limits cam_sim3d uses for milling
CHORD = 5e-4                                                        # an arc is swept in chords this near to it
STEP = 0.5                                                          # a body is looked at every STEP mm of a cut
TOUCH = 0.003                                                       # two outlines that overlap by less only touch


def polys(g):
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > 0]


def hull(P, a, b):
    """what a convex outline P (n, 2) sweeps from a to b"""
    return shapely.convex_hull(shapely.multipoints(np.vstack([P + a, P + b])))


def chords(a, b, c, ccw, tol=CHORD):
    """points of an arc from a to b about c, the ends included"""
    a, b, c = (np.asarray(v, float) for v in (a, b, c))
    r = math.dist(a, c)
    s, e = math.atan2(*(a - c)[::-1]), math.atan2(*(b - c)[::-1])
    w = (e - s) % (2 * math.pi) if ccw else -((s - e) % (2 * math.pi))
    n = max(1, math.ceil(abs(w) / (2 * math.acos(max(-1.0, 1 - min(tol / max(r, 1e-9), 1.0))) or 1)))
    t = s + w * np.linspace(0, 1, n + 1)[1:-1]
    return np.vstack([a, np.column_stack([c[0] + r * np.cos(t), c[1] + r * np.sin(t)]), b])


def folded(g):
    """a turning part meets what reaches past the centre from the other side: the r < 0 half is mirrored up"""
    if g.is_empty or g.bounds[1] >= 0:
        return g
    x0, _, x1, y1 = g.bounds
    far = max(abs(g.bounds[1]), y1) + 1
    up = shapely.intersection(g, box(x0 - 1, 0, x1 + 1, far))
    return shapely.union(up, affinity.scale(shapely.intersection(g, box(x0 - 1, -far, x1 + 1, 0)), 1, -1, origin=(0, 0)))


# ---------------------------------------------------------------- the part, from its mesh

def outline(tri, origin, axis, angle=0.0):
    """section of a closed mesh by the half plane at `angle` about the axis -> polygon(s) in (z along the axis from origin, r)"""
    w = np.asarray(axis, float) / np.linalg.norm(axis)
    u = np.cross(w, [1.0, 0, 0] if abs(w[0]) < 0.9 else [0, 1.0, 0])
    u /= np.linalg.norm(u)
    v = np.cross(w, u)
    u, v = math.cos(angle) * u + math.sin(angle) * v, math.cos(angle) * v - math.sin(angle) * u
    q = np.asarray(tri, float).reshape(-1, 3) - np.asarray(origin, float)
    L = np.column_stack([q @ w, q @ u, q @ v]).reshape(-1, 3, 3)     # z, r, distance from the plane
    L[:, :, 2] = np.where(np.abs(L[:, :, 2]) < 1e-9, 1e-9, L[:, :, 2])                                     # a corner in the plane is put to one side of it
    on = L[:, :, 2] > 0
    L, on = L[on.any(1) & ~on.all(1)], on[on.any(1) & ~on.all(1)]
    P = []
    for i in range(3):
        j = (i + 1) % 3
        k = on[:, i] != on[:, j]
        a, b = L[:, i], L[:, j]
        flip = on[:, j]                                             # the same end first for both facets of an edge: the same rounding
        a, b = np.where(flip[:, None], b, a), np.where(flip[:, None], a, b)
        d = np.where(k, a[:, 2] - b[:, 2], 1.0)
        P.append(np.where(k[:, None], a[:, :2] + (b[:, :2] - a[:, :2]) * (a[:, 2] / d)[:, None], np.nan))
    P = np.stack(P, 1)
    S = P[~np.isnan(P[:, :, 0])].reshape(-1, 2, 2).round(6)
    S = S[(np.abs(S[:, 0] - S[:, 1]).max(1) > 0)]
    lines = shapely.linestrings(S)
    z0, z1, r1 = S[:, :, 0].min() - 1, S[:, :, 0].max() + 1, np.abs(S[:, :, 1]).max() + 1
    net = shapely.unary_union([*lines, LineString([(z0, 0), (z1, 0)])])
    inside = []
    for f in shapely.polygonize(shapely.get_parts(net)).geoms:
        p = f.representative_point()
        if p.y <= 0:
            continue
        ray = LineString([(p.x, p.y), (p.x + 1e-5, 2 * r1)])
        if int(shapely.intersects(lines, ray).sum()) % 2:
            inside.append(f)
    return shapely.unary_union(inside).buffer(0)


def roundness(tri, origin, axis, angles=(0.3, 1.1, 2.2, 3.5, 4.4, 5.6), tol=0.01):
    """-> (outline at the first angle, how much the outlines at other angles differ: area of what is more than tol off)"""
    S = [outline(tri, origin, axis, a) for a in angles]
    off = max((max(shapely.difference(a, S[0].buffer(tol)).area, shapely.difference(S[0], a.buffer(tol)).area) for a in S[1:]), default=0.0)
    return S[0], off


# ---------------------------------------------------------------- replay

def _pts(m, at):
    b = (m["z"], m["r"])
    return chords(at, b, m["c"], m["ccw"]) if m["type"] == "arc" else np.array([at, b], float)


def _deep(g):
    """how far something reaches into something else: half the width of their overlap"""
    if g.is_empty or g.area < 1e-9:
        return 0.0
    lo, hi = 0.0, 50.0
    if g.buffer(-TOUCH / 2).is_empty:
        return 0.0
    for _ in range(18):
        mid = 0.5 * (lo + hi)
        lo, hi = (lo, mid) if g.buffer(-mid).is_empty else (mid, hi)
    return 2 * lo


def _where(g):
    p = max(polys(g), key=lambda p: p.area, default=None)
    p = p.representative_point() if p is not None else None
    return None if p is None else [round(p.x, 3), round(p.y, 3)]


def replay(moves, tools, stock, jaws, zlim=1e9):
    """moves: [{"type": "tool", "tool"} | {"type": "spindle", "mode": "rpm"|"css", "s", "max"} | {"type": "rapid"|"line"|"arc"|"thread", "z", "r", "f" mm/rev, "c", "ccw", "pitch"}]
    tools: {id: {"kind", "cut": [[z, r]..] convex, "body": [convex outlines], "ap", "f": (lo, hi), "vc", ...}}, all outlines from the tool's programmed point.
    -> {"stock": what is left, "events": [{"check", "move", "at", "value", "limit"}], "threads": [pass], "used": {tool: {...}}}"""
    T = {t: {**v, "cut": np.array(v["cut"], float), "body": [np.array(b, float) for b in v["body"]]} for t, v in tools.items()}
    ev, passes, used, t, at, spin, vees = [], [], {}, None, None, None, None
    attached = lambda s: [p for p in polys(s) if jaws is None or p.bounds[0] <= jaws.bounds[2] + 1e-6]
    shapely.prepare(stock)

    def say(check, value, limit, g=None, at=None):
        ev.append({"check": check, "move": i, "tool": t, "at": _where(g) if g is not None else [round(float(x), 3) for x in at], "value": round(float(value), 4), "limit": limit})

    def away(p):                                                    # all of the tool is in front of the stock, or nothing lies over it: the way to and from the tool change is free
        q = np.vstack([T[t]["cut"], *T[t]["body"]]) + np.array(p)
        if q[:, 0].min() > stock.bounds[2] - 1e-6:
            return True
        up = shapely.union_all([hull(P, np.array(p, float), np.array([p[0], p[1] + 300.0])) for P in (T[t]["cut"], *T[t]["body"])])
        return all(g is None or _deep(shapely.intersection(up, g)) <= TOUCH for g in (stock, jaws))
    for i, m in enumerate([*moves, {"type": "tool", "tool": None}]):
        k = m["type"]
        if k == "tool":
            if at is not None and not away(at):
                say("rapid", 1, 0, at=at)
            if m["tool"] is None:
                break
            t, at, spin = m["tool"], None, None
            used.setdefault(t, {"cut_mm": 0.0, "rapid_mm": 0.0, "widest_mm": 0.0, "deepest_mm": 0.0, "minutes": 0.0})
            continue
        if k == "spindle":
            spin = m
            continue
        if k not in ("rapid", "line", "arc", "thread"):
            continue
        b = (m["z"], m["r"])
        if at is None:                                              # from the tool change position, far outside
            at = b
            if k != "rapid" or not away(b):
                say("rapid", 1, 0, at=b)
            continue
        tool = T[t]
        Q = _pts(m, at)
        n = float(np.hypot(*np.diff(Q, axis=0).T).sum())
        at = b
        if n < 1e-9:
            continue
        whole = [tool["cut"], *tool["body"]]
        if k == "rapid":
            used[t]["rapid_mm"] += n
            a, e = Q                                                # both axes at once: no lathe promises a straight line, so the whole box between the ends must be free
            g = folded(shapely.union_all([shapely.convex_hull(shapely.multipoints(np.vstack([P + c for c in (a, e, (a[0], e[1]), (e[0], a[1]))]))) for P in whole]))
            if (d := _deep(x := shapely.intersection(g, stock if vees is None else shapely.difference(stock, vees)))) > TOUCH:
                say("rapid", d, 0, x)
            if jaws is not None and (d := _deep(x := shapely.intersection(g, jaws))) > TOUCH:
                say("jaws", d, 0, x)
            continue
        f, (lo, hi) = m.get("f"), tool["f"] or (0, 0)
        if spin is None:
            say("spindle", 0, 1, at=b)
        else:
            r = max(float(np.abs(Q[:, 1]).max()), tool.get("d", 0) / 2, 1e-3)
            rpm = min(spin["s"] * 1000 / (2 * math.pi * r), spin["max"]) if spin["mode"] == "css" else spin["s"]
            vc = 2 * math.pi * r * rpm / 1000
            if vc > tool["vc"] * 1.001 + 1e-6:
                say("speed", vc, tool["vc"], at=b)
            if rpm > tool.get("max_rpm", 1e9) + 0.5:
                say("rpm", rpm, tool["max_rpm"], at=b)
            used[t]["minutes"] += n / max((f or m.get("pitch") or 1) * rpm, 1e-9)
        used[t]["cut_mm"] += n
        if k == "thread":
            passes.append({"tool": t, "a": [float(x) for x in Q[0]], "b": [float(x) for x in Q[-1]], "pitch": m["pitch"], "move": i, "mode": spin and spin["mode"]})
            g = folded(shapely.union_all([hull(P, Q[0], Q[1]) for P in tool["body"]] or [Point(1e6, 1e6).buffer(1)]))
            if (d := _deep(x := shapely.intersection(g, stock))) > TOUCH:
                say("body", d, 0, x)
            g = folded(hull(tool["cut"], Q[0], Q[1]))
            passes[-1]["sweep"] = g
            vees = g if vees is None else shapely.union(vees, g)
            if jaws is not None and (d := _deep(x := shapely.intersection(g, jaws))) > TOUCH:
                say("jaws", d, 0, x)
            continue
        if not f or not lo - 1e-9 <= f <= hi + 1e-9:
            say("feed", f or 0, [lo, hi], at=b)
        fine = [Q[0]]                                               # short steps, so that a body is seen where the edge has not been yet
        for a, e in zip(Q[:-1], Q[1:]):
            c = max(1, math.ceil(math.dist(a, e) / STEP))
            fine += [a + (e - a) * s / c for s in range(1, c + 1)]
        run = [0.0, 0.0]
        for a, e in zip(fine[:-1], fine[1:]):
            g = folded(hull(tool["cut"], a, e))
            took = shapely.intersection(stock, g)
            d = math.dist(a, e)
            if took.area > 1e-10:
                stock = shapely.difference(stock, g)
                run = [run[0] + took.area, run[1] + d] if run[1] < STEP / 2 else [took.area, d]
                w = took.area / d if d >= STEP / 2 else run[0] / max(run[1], STEP / 2)
                used[t]["widest_mm"] = max(used[t]["widest_mm"], w)
                if w > tool["ap"] * 1.02 + 0.01:
                    say("width", w, tool["ap"], took)
            if tool["body"]:
                g = folded(shapely.union_all([hull(P, a, e) for P in tool["body"]]))
                if (d := _deep(x := shapely.intersection(g, stock))) > TOUCH:
                    say("body", d, 0, x)
            if jaws is not None:
                g = folded(shapely.union_all([hull(P, a, e) for P in whole]))
                if (d := _deep(x := shapely.intersection(g, jaws))) > TOUCH:
                    say("jaws", d, 0, x)
        if tool["kind"] != "part" and len(ps := polys(stock)) > 1:
            loose = [p for p in ps if p.area > 1e-4 and not any(p is q for q in attached(stock))]
            if loose:
                say("loose", sum(p.area for p in loose), 0, MultiPolygon(loose))
                stock = shapely.union_all(attached(stock))
    return {"stock": stock, "events": ev, "threads": passes, "used": used}


def thread_zone(shape, w):
    """the metal a thread may take: its own cylinder down to the root, and the chamfer it runs out into where the outline falls away. Not the foot of a shoulder, nor the land beyond a groove"""
    s, d = 1 if w["outside"] else -1, w["depth"]
    lo, hi = sorted((w["r"] - s * 1.06 * d, w["r"] + s * 1e-3))
    own = box(w["z1"] - 1e-3, lo, w["z0"] + 1e-3, hi)
    rises = lambda z: shape.covers(Point(z, w["r"] + s * 0.01))
    g = shapely.intersection(shape, box(w["z1"] - (0 if rises(w["z1"] - 0.1) else 2 * d) - 1e-3, lo, w["z0"] + (0 if rises(w["z0"] + 0.1) else 2 * d) + 1e-3, hi))
    return shapely.union_all([p for p in polys(g) if p.intersects(own)] or [Polygon()])


def threads(passes, want, tools, shape):
    """every thread asked for against the passes the program makes. want: [{"name", "outside", "r" (plain cylinder), "pitch", "z0" > "z1" (ends), "depth"}]. shape: the part's outline. -> [{..., "pass", "problems"}]"""
    out, taken = [], set()
    for w in want:
        s = 1 if w["outside"] else -1
        mine = [(i, p) for i, p in enumerate(passes) if (tools[p["tool"]]["kind"] == "thread_od") == w["outside"] and abs(p["a"][1] - p["b"][1]) < 1e-9
                and -0.1 * w["pitch"] < s * (w["r"] - p["a"][1]) < w["depth"] + 0.5 * w["pitch"] and min(p["a"][0], p["b"][0]) < w["z0"] and max(p["a"][0], p["b"][0]) > w["z1"]]
        bad, P = [], w["pitch"]
        taken |= {i for i, _ in mine}
        mine = [p for _, p in mine]
        if not mine:
            out.append({"name": w["name"], "pass": False, "problems": ["no pass cuts it"]})
            continue
        last = max(mine, key=lambda p: s * (w["r"] - p["a"][1]))
        deep = s * (w["r"] - last["a"][1])
        if any(abs(p["pitch"] - P) > 1e-6 for p in mine):
            bad.append(f"lead {sorted({p['pitch'] for p in mine})} is not {P:g}")
        if any(p["mode"] != "rpm" for p in mine):
            bad.append("the spindle speed changes with the radius while threading")
        if abs(deep - w["depth"]) > 0.05 * P:
            bad.append(f"depth {deep:.3f} is not {w['depth']:.3f}")
        way = {p["b"][0] < p["a"][0] for p in mine}
        if len(way) > 1:
            bad.append("passes run both ways")
        for p in mine:                                              # the V of every pass lies inside the V of the last one, whole turns apart: or the thread is cut twice beside itself
            off = (p["a"][0] - last["a"][0]) % P
            off = min(off, P - off)
            room = (s * (p["a"][1] - last["a"][1])) * math.tan(math.radians(30))
            if off > room + 0.005:
                bad.append(f"a pass runs {off - room:.3f} mm beside the groove")
                break
        steps = np.sort([s * (w["r"] - p["a"][1]) for p in mine])
        if steps[0] > tools[last["tool"]]["ap"] + 1e-6 or len(steps) > 1 and np.diff(steps).max() > tools[last["tool"]]["ap"] + 1e-6:
            bad.append("a pass is too deep")
        front = max(last["a"][0], last["b"][0])
        if front < w["z0"] + 2 * P - 1e-6 and not w.get("relief"):
            bad.append(f"starts {front - w['z0']:.2f} mm before the thread, less than two turns")
        end = min(last["a"][0], last["b"][0])
        short = max(0.0, end - w["z1"])
        if short > 2.5 * P + 1e-6:
            bad.append(f"the last {short:.2f} mm stay without thread, more than 2.5 turns")
        hit = shapely.intersection(shapely.union_all([p["sweep"] for p in mine]), shapely.difference(shape, thread_zone(shape, w).buffer(1e-3, join_style="mitre")))
        if (d := _deep(hit)) > GOUGE:
            bad.append(f"the insert cuts {d:.3f} mm into the part beside the thread at {_where(hit)}")
        out.append({"name": w["name"], "pass": not bad, "problems": bad, "passes": len(mine), "depth_mm": round(deep, 4), "short_mm": round(short, 3)})
    if len(passes) > len(taken):
        out.append({"name": "no thread asked for", "pass": False, "problems": [f"{len(passes) - len(taken)} thread passes belong to no thread of the part"]})
    return out


CHECKS = ("gouge", "leftover", "rapid", "body", "jaws", "loose", "width", "feed", "speed", "rpm", "spindle", "threads")


def left_over(stock, part, lim=LEFT):
    """pieces of stock farther than lim from the part: [{"at": [z, r], "depth_mm", "area_mm2", "box"}], deepest first"""
    out = []
    for p in polys(shapely.difference(stock, part.buffer(lim, quad_segs=32))):
        if p.area < 1e-7:
            continue
        q = shapely.points(shapely.get_coordinates(p))
        d = shapely.distance(q, part)
        k = int(np.argmax(d))
        out.append({"at": [round(float(q[k].x), 3), round(float(q[k].y), 3)], "depth_mm": round(float(d[k]), 4), "area_mm2": round(p.area, 4), "box": [round(v, 3) for v in p.bounds]})
    return sorted(out, key=lambda o: -o["depth_mm"])


def gouges(stock, part, lim=GOUGE):
    """places where more than lim of the part is gone"""
    out = []
    for p in polys(shapely.difference(part.buffer(-lim, quad_segs=32), stock)):
        if p.area < 1e-7:
            continue
        q = shapely.points(shapely.get_coordinates(p))
        d = shapely.distance(q, shapely.boundary(part)) if p.area else np.zeros(1)
        k = int(np.argmax(d))
        out.append({"at": [round(float(q[k].x), 3), round(float(q[k].y), 3)], "depth_mm": round(float(d[k]), 4), "area_mm2": round(p.area, 4)})
    return sorted(out, key=lambda o: -o["depth_mm"])


def turned_over(g, length):
    """the same outline with the other end in front"""
    return affinity.affine_transform(g, [-1, 0, 0, 1, -length, 0])


def _box(b):
    return Polygon([(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3])])


def judge(setups, tools, part, want=()):
    """setups: [{"moves", "jaws": outline or None, "stock": outline (first only), "saw": z where the piece is sawn off afterwards, or None}] in order; the second one sees the part turned over. part: outline with the first
    setup's front face at z = 0. want: threads, each with "setup". -> report with one entry per check"""
    L = -part.bounds[0]
    stock, E, reps, th = setups[0]["stock"], [], [], []
    for k, s in enumerate(setups):
        here = part if k == 0 else turned_over(part, L)
        if k:
            stock = turned_over(stock, L)
        r = replay(s["moves"], tools, stock, s["jaws"])
        E += [{**e, "setup": k + 1} for e in r["events"]]
        th += [{**t, "setup": k + 1} for t in threads(r["threads"], [w for w in want if w["setup"] == k + 1], tools, here)]
        stock = r["stock"]
        if s.get("saw") is not None:
            stock = shapely.intersection(stock, box(s["saw"], -1, 1e4, 1e4))
        if k + 1 < len(setups) or len(polys(stock)) > 1:            # what the parting tool let go is the part; the bar stays in the chuck
            stock = max(polys(stock), key=lambda p: p.bounds[2], default=Polygon())
        g = gouges(stock, here)
        reps.append({"used": {t: {a: round(b, 3) for a, b in u.items()} for t, u in r["used"].items()}, "gouge": g[:20]})
    here = part if len(setups) % 2 else turned_over(part, L)
    left, gone = left_over(stock, here), [{**g, "setup": k + 1} for k, r in enumerate(reps) for g in r["gouge"]]
    C = {c: {"pass": not (x := [e for e in E if e["check"] == c]), "count": len(x), "events": x[:20]} for c in CHECKS[2:-1]}
    C = {"gouge": {"pass": not gone, "limit_mm": GOUGE, "deepest_mm": max((g["depth_mm"] for g in gone), default=0.0), "places": gone[:20]},
         "leftover": {"pass": not left and not stock.is_empty, "limit_mm": LEFT, "deepest_mm": left[0]["depth_mm"] if left else 0.0, "places": left[:40]}, **C,
         "threads": {"pass": all(t["pass"] for t in th) and len([t for t in th if t["name"] != "no thread asked for"]) == len(want), "threads": th}}
    return {"pass": all(c["pass"] for c in C.values()), "checks": C, "setups": reps, "note": "simulation only: nothing has been turned", "stock": stock}
