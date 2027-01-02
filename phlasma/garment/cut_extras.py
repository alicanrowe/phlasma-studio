"""What `cut_pieces` adds beyond flat pieces with allowances: turn of cloth, stitch holes, where applied pieces sit, and a lining. Simulation only.

turn_of_cloth   Two layers of thickness t folded together by an angle A (radians): the outer one's middle surface lies t further from the axis, so it needs A * t
                more length across the fold (arc length = radius * angle; both layers keep their length at their own middle surface). A collar or lapel turned
                down is A = pi. Along its finished edge it gets another t, to cover the edge of the layer below. For scale: sewing sources give a flat 3 mm for
                coat-weight cloth (The Last Stitch, 21 Jan 2016); none found gives a figure for leather. Real leather compresses inside a fold, so this is an upper bound.
stitch holes    Both sides of a seam get the same number of holes at the same fractions, so hole k meets hole k. Pitch and size are in STITCH.
placement       An applied piece's outline and holes on the piece below it, carried over through the job's 3D start state.
lining          Shell pieces less facings and turned edges, longer at the hem, with a centre-back pleat and a raised underarm, mirrored.
"""
import fnmatch
import math

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import split

from . import cut_openings as openings
from .parts.core import Part, Seam, at, length

# hole_mm: 1 mm holes in about 2 mm leather, Trotec "Leather business card holder" (page (c) 2026, no posting date), sewn with its 0.5 to 0.8 mm thread.
# pitch_mm: ASSUMED. Machine seams in garment leather are strongest at 5 stitches/cm (Phebe Aaron and Chandrasekaran, J. AATCC Research 1(6), 2014, abstract only), but those
# are needle holes that close again; a 1 mm burnt hole every 2 mm would take away half the leather, every 4 mm a quarter.
# min_gap_mm: ASSUMED, centre to centre where two seams meet at a corner: 2 mm of leather stays between two holes, and the later hole is left out.
# edge_mm: ASSUMED, at least twice the thickness (leatherworkers' rule of thumb is one to two); seams have their whole allowance.
STITCH = {"pitch_mm": 4.0, "hole_mm": 1.0, "edge_mm": 3.0, "min_gap_mm": 3.0}
# lining, all in mm. hem_ease, raise: 1/2 in fold and 1/2 in raised armhole, Classic Cool Sewing part 3 (31 Mar 2025) and Seamwork (31 Aug 2016); pleat: 1 in on each side
# of the centre back, both sources.
LINING = {"hem_ease_mm": 12.7, "raise_mm": 12.7, "pleat_mm": 50.8, "pleat": {}}
ROLL_BEYOND = ("lapel_edge", "outer")            # the finished edge that lies beyond a piece's roll line



# ---- turn of cloth --------------------------------------------------------------------------------------------------------
def rolls(job):
    """{piece: roll line} of the pieces the job folds"""
    return {p["name"]: np.asarray(p["inner_lines"][0], float) for p in job["patterns"] if p.get("folds") and p.get("inner_lines")}


def beyond(poly, roll, E):
    """the part of `poly` on the far side of the roll line, the one that holds the edge E"""
    a, b = roll[0] - roll[1], roll[-1] - roll[-2]
    line = LineString(np.vstack([roll[0] + 40 * a / np.linalg.norm(a), roll, roll[-1] + 40 * b / np.linalg.norm(b)]))
    got = [g for g in split(poly, line).geoms]
    l = LineString(E)
    return max(got, key=lambda g: g.buffer(.05).intersection(l).length)


def turn_of_cloth(q, roll, far, edges, t, angle=math.pi, ramp=10.0):
    """Enlarge the layer q beyond its roll line: angle * t across the fold, and t along `edges` (its finished edges). `far`: the area beyond the roll line."""
    q.edges = {k: np.asarray(LineString(E).segmentize(5.0).coords) for k, E in q.edges.items()}      # a long straight edge bends where it leaves the fold
    R, grow, near = LineString(roll), angle * t, far.buffer(.05)
    sgn, names, old = 1 if q.polygon().exterior.is_ccw else -1, list(q.edges), {k: E.copy() for k, E in q.edges.items()}
    nrm = lambda a, b: sgn * np.array([(b - a)[1], -(b - a)[0]]) / max(np.linalg.norm(b - a), 1e-9)  # noqa: E731

    def move(x, normals):
        p = Point(x)
        d = R.distance(p)
        if d < 1e-6 or not near.contains(p):
            return x
        c, r = np.asarray(R.interpolate(R.project(p)).coords[0]), min(1., d / ramp)
        y = x + (x - c) / d * grow * r
        if normals:
            m = np.mean(normals, axis=0)
            y = y + m / max(m @ m, .5) * t * r               # mitred where two finished edges meet
        return y
    for i, k in enumerate(names):
        E, P, N = old[k], old[names[i - 1]], old[names[(i + 1) % len(names)]]
        new = []
        for j, x in enumerate(E):
            n = []
            if j > 0 and k in edges:
                n.append(nrm(E[j - 1], x))
            if j < len(E) - 1 and k in edges:
                n.append(nrm(x, E[j + 1]))
            if j == 0 and names[i - 1] in edges:
                n.append(nrm(P[-2], P[-1]))
            if j == len(E) - 1 and names[(i + 1) % len(names)] in edges:
                n.append(nrm(N[0], N[1]))
            new.append(move(x, n))
        q.edges[k] = np.array(new)
    return q


def reach(roll, E):
    """distance from the roll line to the edge E, at the middle of the roll line, square to it"""
    m = at(roll, .5)
    u = at(roll, .52) - at(roll, .48)
    o = np.array([-u[1], u[0]]) / np.linalg.norm(u)
    hit = LineString(E).intersection(LineString([m - 400 * o, m + 400 * o]))
    return Point(m).distance(hit) if not hit.is_empty else None


# ---- where an applied piece sits ------------------------------------------------------------------------------------------
class Chart:
    """Flat to 3D and back for one piece, from its start mesh."""

    def __init__(self, start):
        from scipy.spatial import cKDTree
        self.uv, self.xyz, self.t = np.asarray(start["uv"], float), np.asarray(start["xyz"], float), np.asarray(start["tris"], int)
        self.a, self.b = cKDTree(self.uv[self.t].mean(1)), cKDTree(self.xyz[self.t].mean(1))

    @staticmethod
    def _bary(x, T):
        e, f = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
        d = x - T[:, 0]
        ee, ff, ef, de, df = (e * e).sum(1), (f * f).sum(1), (e * f).sum(1), (d * e).sum(1), (d * f).sum(1)
        D = np.maximum(ee * ff - ef * ef, 1e-12)
        v, w = (ff * de - ef * df) / D, (ee * df - ef * de) / D
        return np.c_[1 - v - w, v, w]

    def _map(self, x, tree, src, dst):
        k = tree.query(x, k=min(12, len(self.t)))[1]
        T = src[self.t[np.atleast_1d(k)]]
        w = np.clip(self._bary(x, T), 0, 1)
        w /= w.sum(1, keepdims=True)
        d = np.linalg.norm((w[:, :, None] * T).sum(1) - x, axis=1)
        i = d.argmin()
        return (w[i][:, None] * dst[self.t[np.atleast_1d(k)[i]]]).sum(0), d[i]

    def to3d(self, p):
        return self._map(np.asarray(p, float), self.a, self.uv, self.xyz)

    def to2d(self, p):
        return self._map(np.asarray(p, float), self.b, self.xyz, self.uv)


def place(job, name, P, charts, max_off=12.0):
    """[(base piece, point in it) or None] for points P of the applied piece `name`: the nearest of the pieces it lies on"""
    bases = [b for b in below(job, name) if b in charts]
    out = []
    for x in P:
        y = charts[name].to3d(x)[0]
        hit = [(d, b, uv) for b in bases for uv, d in [charts[b].to2d(y)]]
        d, b, uv = min(hit, key=lambda h: h[0], default=(1e9, None, None))
        out.append((b, uv) if d < max_off else None)
    return out


def caught_edges(g, job, n, kind, charts, tol=4.0):
    """edges of the applied piece n that lie along a seam of this kind (an epaulette's base on the armhole): they get an allowance and are sewn into that seam"""
    st = {p["name"]: p["start"] for p in job["patterns"] if p.get("start")}
    lines = [(b, LineString(g.parts[b].edges[e])) for s in g.seams if s.kind.split()[0] == kind for b, e in ((s.a, s.ea), (s.b, s.eb)) if b in below(job, n) and b in st]
    if n not in st:
        return []
    for b in {n, *(b for b, _ in lines)}:
        charts.setdefault(b, Chart(st[b]))

    def near(x):
        y = charts[n].to3d(x)[0]
        hit = [(charts[b].to2d(y), l) for b, l in lines]
        return min((l.distance(Point(uv)) for (uv, d), l in hit if d < 12), default=1e9)
    return [e for e, E in g.parts[n].edges.items() if max(near(at(E, f)) for f in (.1, .5, .9)) < tol]


def _caught(g, job, n, E, kind, rec, charts, edge_mm):
    """[(point on the caught edges, edge, piece, its seam hole)]: the seam's own holes, carried to the strip and put at the seam's own spacing"""
    P = g.parts[n]
    N = list(P.edges)
    first = next(e for e in E if N[N.index(e) - 1] not in E)
    run = [N[(N.index(first) + i) % len(N)] for i in range(len(E))]
    line = LineString(np.vstack([P.edges[run[0]], *[P.edges[e][1:] for e in run[1:]]]))
    best, host = [], None
    for b in below(job, n):
        if b not in charts:
            continue
        ring, got = g.parts[b].polygon().exterior, []
        for r in rec:
            s = g.seams[r["seam"] - 1] if "seam" in r else None
            if s and s.kind.split()[0] == kind and b in (s.a, s.b):
                for h in r["at"]:
                    y = h[int(s.b == b)]
                    uv, d = charts[n].to2d(charts[b].to3d(y)[0])
                    t = line.project(Point(uv))
                    if d < 12 and line.distance(Point(uv)) < 4:
                        got.append((ring.project(Point(y)), t, y))
        if len(got) > len(best):
            best, host = sorted(got, key=lambda q: q[0]), b
    if len(best) < 2:
        return []
    step = np.r_[0, np.cumsum([np.linalg.norm(np.subtract(q[2], p[2])) for p, q in zip(best, best[1:])])]
    t = np.array([q[1] for q in best])
    inner = (t > .5) & (t < line.length - .5)                # holes past the strip's ends are all carried to its corners: they say nothing about the spacing
    if inner.sum() < 2:
        return []
    way = 1 if np.polyfit(step[inner], t[inner], 1)[0] > 0 else -1
    t = way * step + np.median(t[inner] - way * step[inner])
    out = []
    for s, q in zip(t, best):
        if edge_mm <= s <= line.length - edge_mm:
            x = np.asarray(line.interpolate(s).coords[0])
            out.append((x, min(run, key=lambda e: LineString(P.edges[e]).distance(Point(x))), host, q[2]))
    return out


# ---- stitch holes ---------------------------------------------------------------------------------------------------------
def inset(poly, d):
    """closed line d mm inside a raw outline"""
    q = poly.buffer(-d, join_style="mitre")
    q = max(getattr(q, "geoms", [q]), key=lambda g: g.area)
    return np.asarray(q.exterior.coords)


def holes(g, cut, job, opts, zips=()):
    """{piece: n x 2 points}, [records], {piece: [(name, outline)]} of applied pieces. Every seam between leather pieces, every applied piece round its raw edge, and the
    same holes in the piece below it wherever that edge is sewn down (opts["stitch"]: "open": [[piece, edges that stay open]], "sewn": [[piece, the only edges sewn down]])."""
    o = {**STITCH, **opts.get("stitch", {})}
    H, rec, put = {n: [] for n in g.parts}, [], {n: [] for n in g.parts}
    far = lambda n, x: all((x[0] - y[0]) ** 2 + (x[1] - y[1]) ** 2 > o["min_gap_mm"] ** 2 for y in H[n])  # noqa: E731
    room = lambda n, x: cut[n].contains(Point(x)) and cut[n].boundary.distance(Point(x)) > o["edge_mm"] - .005  # noqa: E731
    leather = lambda n: g.parts[n].spec["kind"] != "lining"  # noqa: E731

    def pairs(a, A, b, B, r):
        r["holes"], r["skipped"], r["at"] = 0, 0, []
        for x, y in zip(A, B):
            if far(a, x) and far(b, y) and room(a, x) and room(b, y):
                r["at"].append([np.round(x, 3).tolist(), np.round(y, 3).tolist()])
                H[a].append(x)
                H[b].append(y)
                r["holes"] += 1
            else:
                r["skipped"] += 1
        rec.append(r)
    for i, s in enumerate(g.seams, 1):
        pa, pb = g.parts[s.a], g.parts[s.b]
        if not (leather(s.a) and leather(s.b)) or min(pa.sa(s.ea), pb.sa(s.eb)) <= 0:
            continue
        L = abs(s.a1 - s.a0) * pa.length(s.ea)
        f = (np.arange(max(2, round(L / o["pitch_mm"]))) + .5) / max(2, round(L / o["pitch_mm"]))
        pairs(s.a, [pa.at(s.ea, s.a0 + x * (s.a1 - s.a0)) for x in f], s.b, [pb.at(s.eb, s.b0 + x * (s.b1 - s.b0)) for x in f],
              dict(seam=i, a=f"{s.a}.{s.ea}", b=f"{s.b}.{s.eb}", length_mm=round(L, 1), pitch_mm=round(L / len(f), 2)))
    for z in zips:                                           # round each zip window, through the leather and the zip's tape
        if z["on"]:
            L, n = length(z["ring"]), z["on"]
            k = round(L / o["pitch_mm"])
            X = [x for x in (at(z["ring"], (i + .5 * (z["kind"] == "welt")) / k) for i in range(k)) if far(n, x) and room(n, x)]
            H[n] += X
            z["holes"] = X
            put[n] += [(z["name"], [z["tape"].tolist()])] if "tape" in z else []
            rec.append(dict(applied=z["name"], window=True, on=[n], length_mm=round(L, 1), pitch_mm=round(L / k, 2), holes=len(X), skipped=k - len(X)))
    starts = {p["name"]: p["start"] for p in job["patterns"] if p.get("start")}
    charts = {}
    for n, p in list(g.parts.items()):
        if p.spec["kind"] != "trim":
            continue
        P = p.polygon()
        line = inset(P, o["edge_mm"])
        L = length(line)
        k = max(4, round(L / o["pitch_mm"]))
        X = [at(line, i / k) for i in range(k)]
        held, keep = [], []
        if p.spec.get("caught"):                             # one end goes into a seam: its holes are that seam's, and the rest of the strip stays loose
            E = p.spec["caught"]["edges"]
            for b in [n, *below(job, n)]:
                if b in starts:
                    charts.setdefault(b, Chart(starts[b]))
            held = [h for h in _caught(g, job, n, E, p.spec["caught"]["seam"], rec, charts, o["edge_mm"]) if room(n, h[0])]
            H[n] += [h[0] for h in held]
            X = [x for x in X if min(LineString(p.edges[e]).distance(Point(x)) for e in E) > o["edge_mm"] + .5]
        for x in X:
            if far(n, x) and room(n, x):
                keep.append(x)
                H[n].append(x)
        r = dict(applied=n, length_mm=round(L, 1), pitch_mm=round(L / k, 2), holes=len(keep), skipped=len(X) - len(keep))
        if n + "_under" in g.parts:
            H[n + "_under"] += [x * [-1, 1] for x in [*[h[0] for h in held], *keep]]
        free, only = ([x for a, x in o.get(k, []) if fnmatch.fnmatch(n, a)] for k in ("open", "sewn"))
        free += [z["open"] for z in zips if z["name"] == n and z.get("open")]
        free = {e for x in free for e in _edges(p, x)} | ({*p.edges} - {e for x in only for e in _edges(p, x)} if only else set())
        free |= set(p.edges) if held else set()
        edge = lambda x: min(p.edges, key=lambda e: LineString(p.edges[e]).distance(Point(x)))  # noqa: E731
        down = [x for x in keep if edge(x) not in free]
        base = below(job, n)
        r["pairs"] = [[x.tolist(), edge(x), None, None] for x in keep]           # hole in the applied piece, its edge, and the same hole in the piece below
        pair = {tuple(q[0]): q for q in r["pairs"]}
        if n in starts and base:
            for b in [n, *base]:
                if b in starts and b not in charts:
                    charts[b] = Chart(starts[b])
            hit, miss, got = place(job, n, down, charts), 0, []
            for x, h in zip(down, hit):
                if h and h[0] in g.parts and far(*h) and room(*h):
                    H[h[0]].append(h[1])
                    got.append(h)
                    pair[tuple(x.tolist())][2:] = [h[0], list(map(float, h[1]))]
                else:
                    miss += 1
            r.update(on=sorted({b for b, _ in got}), holes_below=len(got), no_room_below=miss)
            gap = [abs(np.linalg.norm(hit[i + 1][1] - hit[i][1]) - np.linalg.norm(down[i + 1] - down[i])) for i in range(len(hit) - 1) if hit[i] and hit[i + 1] and hit[i][0] == hit[i + 1][0]]
            r["worst_spacing_error_mm"] = round(max(gap, default=0.), 2)
            ring = place(job, n, list(np.asarray(P.exterior.coords)), charts)
            for b in {h[0] for h in ring if h}:
                if b in g.parts:
                    put[b].append((n, [[list(h[1]) for h in run] for run in _runs(ring, b)]))
        else:
            r["on"] = []
        for q in r["pairs"]:
            q.append("open" if q[1] in free else "sewn" if q[2] else "no room below")
        r["pairs"] += [[x.tolist(), e, b, list(map(float, y)), "caught in the seam"] for x, e, b, y in held]
        r["caught"] = len(held)
        rec.append(r)
    return {n: np.array(h).reshape(-1, 2) for n, h in H.items()}, rec, put


def _edges(p, which):
    """Edge names, or "top", "bottom" or a direction [x, y]: the edge over 15 mm that faces that way most. Edge names of traced pieces change from version to version, directions don't."""
    if not isinstance(which, str) and isinstance(which[0], str):
        return list(which)
    d = np.asarray({"top": (0, 1), "bottom": (0, -1)}[which] if isinstance(which, str) else which, float)
    ccw = 1 if p.polygon().exterior.is_ccw else -1

    def facing(e):
        v = p.edges[e][-1] - p.edges[e][0]
        L = np.linalg.norm(v)
        return ccw * (v[1] * d[0] - v[0] * d[1]) / max(L, 1e-9) * min(1., L / 15)
    return [max(p.edges, key=facing)]


def below(job, name):
    """the pieces an applied piece lies on: the job names them, or only their kind ("front" for front_R)"""
    p = next(q for q in job["patterns"] if q["name"] == name)
    have = {q["name"] for q in job["patterns"]}
    return [b if b in have else f"{b}_{p.get('side', 'L')}" for b in p.get("glue_to", []) if b in have or f"{b}_{p.get('side', 'L')}" in have]


def _runs(ring, b):
    out, run = [], []
    for h in [*ring, None]:
        if h and h[0] == b:
            run.append(h)
        else:
            out += [run] if len(run) > 1 else []
            run = []
    return out


# ---- lining ---------------------------------------------------------------------------------------------------------------
def split_corners(p, prefix="inner", deg=35.0):
    """Edges whose name starts with `prefix` are cut at corners, so each piece of them is sewn to one other edge."""
    new = {}
    for k, E in p.edges.items():
        if not k.startswith(prefix):
            new[k] = E
            continue
        u = np.diff(E, axis=0)
        a = np.degrees(np.abs(np.arctan2(u[:-1, 0] * u[1:, 1] - u[:-1, 1] * u[1:, 0], (u[:-1] * u[1:]).sum(1))))
        c = [0, *(np.flatnonzero(a > deg) + 1), len(E) - 1]
        for i, (x, y) in enumerate(zip(c, c[1:])):
            new[k if i == 0 else f"{k}c{i}"] = E[x:y + 1]
            if k in p.spec.get("finish", {}):
                p.spec["finish"][k if i == 0 else f"{k}c{i}"] = p.spec["finish"][k]
    p.edges = new


def lining(g, types, made, job, opts, tools):
    """Lining parts for every shell piece without a second layer, sewn to each other like the shell and to the facings. `tools`: inherit, strip and join from cutready."""
    o = {**LINING, **(opts["lining"] if isinstance(opts["lining"], dict) else {})}
    inherit, strip, join = tools
    from .cutready import ALLOWANCE
    of, new, vents = {}, [], {}
    for q in made:
        of.setdefault(q.spec["of"], []).append(q)
    for n, p in list(g.parts.items()):
        if p.spec["kind"] != "shell" or any(q.spec["what"] == "second layer" for q in of.get(n, [])):
            continue
        A = p.polygon()
        for q in of.get(n, []):
            if q.spec["what"] == "front facing":
                A = A.difference(q.polygon().buffer(.01))
        hem = [e for e, t in types[n].items() if t == "faced hem"]
        if hem and any(q.spec["what"] == "hem facing" for q in of[n]):
            A = A.difference(strip(p, hem, float(opts.get("hem_facing_w", 40.0)) - o["hem_ease_mm"]))
        for e, t in types[n].items():
            if t.startswith("turned") and t != "turned vent":    # the turned allowance's raw edge is sewn to the lining, 10 mm in
                A = A.difference(strip(p, [e], tools_allow(opts, t) - 10.0))
        for run in openings.vent_runs(types[n]):
            S, line = openings.vent_strip(p, types[n], run, tools_allow(opts, "turned vent") - 10.0)
            A = A.difference(S)
            vents.setdefault(n + "_lining", []).append((p, run, line))
        q = Part(n + "_lining", p.base, inherit(p, A), side=p.side, grain=p.grain)
        q.spec = {"kind": "lining", "of": n, "what": "lining"}
        flat = lambda t: t if t in ALLOWANCE and not t.startswith(("turned", "faced", "raw")) else "plain"  # noqa: E731
        q.spec["finish"] = {e: "facing inside" if e.startswith("inner") else flat(types[n].get(e, "plain")) for e in [*q.edges, "pleat_a", "pleat_b"]}
        new.append(q)
    for q in new:
        split_corners(q)
    for q in new:
        g.add(q)
        for p, run, line in vents.get(q.name, []):
            openings.sew_vent(g, p, q, run, line)
    join(g, new)
    join(g, [*new, *made], True)
    tol = o["hem_ease_mm"] + 1.5
    for q in new:                                            # to the facings
        for e, E in q.edges.items():
            if not e.startswith("inner"):
                continue
            best = None
            for f in of.get(q.spec["of"], []):
                for k, F in f.edges.items():
                    l = LineString(F)
                    if k.startswith("inner") and max(l.distance(Point(at(E, x))) for x in (.02, .5, .98)) < tol:
                        u, v = (l.project(Point(E[i]), normalized=True) for i in (0, -1))
                        c = (max(l.distance(Point(at(E, x))) for x in (.02, .5, .98)), f.name, k, u, v)
                        best = c if abs(v - u) * l.length > 15 and (best is None or c < best) else best
            if best:
                g.sew(Seam(q.name, e, best[1], best[2], 0., 1., best[3], best[4], kind="lining"))
    info = {"vent_gaps": openings.vent_gaps(g, types, [q.spec["of"] for q in new]), "pieces": len(new), "raised": _raise(g, new, job, o["raise_mm"]), "pleat_mm": 0}
    for n, (a, b) in o["pleat"].items():
        _pleat(g.parts[n + "_lining"], a, b, o["pleat_mm"])
        info["pleat_mm"] = o["pleat_mm"]
    P = [q for q in new if "pleat_b" in q.edges]
    for a in P:
        for b in P:
            x, y = o["pleat"][a.spec["of"]][1], o["pleat"][b.spec["of"]][0]
            if a is not b and any((s.a, s.b) in ((a.name, b.name), (b.name, a.name)) and {(s.a, s.ea), (s.b, s.eb)} in [{(a.name, u), (b.name, v)} for u in _round(a, x) for v in _round(b, y)] for s in g.seams):
                g.sew(Seam(a.name, "pleat_b", b.name, "pleat_a", 0., 1., 1., 0., kind="plain"))
    return new, info


def _round(q, e):
    """the two edges that met at the end of e, before the pleat went in between"""
    n = [k for k in q.edges if k not in ("pleat_a", "pleat_b")]
    return e, n[(n.index(e) + 1) % len(n)]


def tools_allow(opts, t):
    from .cutready import ALLOWANCE
    return float({**ALLOWANCE, **opts.get("allowance", {})}[t])


def _raise(g, new, job, d):
    """Lift the lining's armhole by d at the underarm, fading out halfway up. Heights come from the job's 3D start state, so both sides of every seam get the same lift."""
    st = {p["name"]: p["start"] for p in job["patterns"] if p.get("start")}
    arm = {}
    for s in g.seams:
        if s.kind.split()[0] == "armhole" and g.parts[s.a].spec["kind"] == g.parts[s.b].spec["kind"] == "lining":
            arm.setdefault(s.a, set()).add(s.ea)
            arm.setdefault(s.b, set()).add(s.eb)
    if not arm or not d or any(g.parts[n].spec["of"] not in st for n in arm):
        return False
    Z, lo, hi = {}, {}, {}
    for n in arm:
        Z[n] = lambda x, m=Chart(st[g.parts[n].spec["of"]]): m.to3d(x)[0]
        for e in arm[n]:
            for x in g.parts[n].edges[e]:
                z = Z[n](x)
                k = z[0] > 0
                lo[k], hi[k] = min(lo.get(k, 1e9), z[2]), max(hi.get(k, -1e9), z[2])
    for n, E in arm.items():
        q = g.parts[n]
        ends = {}
        for e in E:
            z = [Z[n](x) for x in q.edges[e]]
            w = np.array([np.clip(1 - 2 * (c[2] - lo[c[0] > 0]) / (hi[c[0] > 0] - lo[c[0] > 0]), 0, 1) for c in z])
            w = w * w * (3 - 2 * w)
            old = q.edges[e]
            q.edges[e] = old + np.c_[0 * w, d * w]
            ends[tuple(old[0].round(6))], ends[tuple(old[-1].round(6))] = q.edges[e][0], q.edges[e][-1]
        for e, X in q.edges.items():
            if e not in E:
                for i in (0, -1):
                    X[i] = ends.get(tuple(X[i].round(6)), X[i])
    return True


def _pleat(q, a, b, w):
    """Widen q by w along the line from the end of edge a to the end of edge b, with new edges pleat_a and pleat_b there"""
    names = list(q.edges)
    i, j = names.index(a), names.index(b)
    A, B = q.edges[a][-1].copy(), q.edges[b][-1].copy()
    u = (B - A) / np.linalg.norm(B - A)
    n = np.array([-u[1], u[0]]) * w / 2
    one = [names[(i + 1 + k) % len(names)] for k in range((j - i) % len(names))]         # the edges from A round to B
    c = np.vstack([q.edges[k] for k in one]).mean(0)
    n = n if (c - A) @ n > 0 else -n
    new = {}
    for k in names:
        new[k] = q.edges[k] + (n if k in one else -n)
        if k == a:
            new["pleat_a"] = np.array([A - n, A + n])
        if k == b:
            new["pleat_b"] = np.array([B + n, B - n])
    q.edges = new


__all__ = ["rolls", "beyond", "turn_of_cloth", "reach", "Chart", "place", "holes", "inset", "split_corners", "lining", "STITCH", "LINING", "ROLL_BEYOND"]
