"""Is this the garment that was asked for, is it worn, and has it stopped moving? Called by `drape` on every run (`for_drape`), and on a saved run from the command
line. Simulation only. Known-wrong garments it is tried on: tests/breakit/cases_garment.py; scores: docs/benchmarks/breakit_garment.md.

    python -m phlasma.garment.truth_check --job job.json --run RUN_DIR [--spec spec.json]      (the spec may also travel in the job under "spec")

spec (all keys optional; what is left out is reported under not_checked, never passed):
  pieces        {name: {"side": "L"|"R", "at": "front"|"back"}}   the exact piece list; "at" is taken from a name that starts with front or back (or ends in
                _front, _back) when not given; "at": null switches that off for a piece
  seams         [[a, b, label, {"ease_pct": [lo, hi]}?], ...]  the exact seam graph; ease = how much longer a's edge is than b's
  openings      {name: {"pieces": [..], "at": "top"|"bottom"?, "mm", "tol_mm"}}   finished edge loops
  measurements  {name: {"kind": "length", "piece", "mm", "tol_mm"} | {"kind": "girth", "pieces", "at", "mm", "tol_mm"}
                | {"kind": "line", "lines": [[piece, line], ..], "mm", "tol_mm"} | {"kind": "cut_width", "pieces", "mm", "tol_mm"}}
                length = along the cloth up the middle of a piece; girth = round the pieces at a share of their height; line = along pattern edges on the
                worn cloth, added up (centre back length, a zip), plus, with "across": [[piece, corner, corner], ..], straight from corner to corner over a piece
                (corner k = where pattern line k starts), for a centre back that runs down the middle of a piece; cut_width = widths of the flat pieces added up
  collar        {"piece", "type": "stand"|"fall"} | null       null = no collar
  zone_mm       {"top": [lo, hi], "bottom": [lo, hi]}          height of the garment's top and bottom over the floor
  fabric        {"density": kg/m2, ...}                        any key is compared with job["sim"]
  open_edges    [[piece, line], ...]                           lines that may stay partly unsewn; a finished edge in `openings` ends where it meets one
  face_down     [piece, ...]                                   pieces meant to lie face down (wrong side out); every other piece must show its face

Without a spec these still fail a run: a torn or open seam, a spike or squashed cloth, cloth or a cloth face in the body, one piece through another, a twisted seam, a
garment off the body, on the floor or still moving, impossible piece sizes. Which garment it is can only be checked against a spec.

LIMITS were chosen here, on the dev cases only, except where a source is named. None is a garment-industry standard."""
import argparse
import json
import math
import os
import sys

import numpy as np
from shapely.geometry import Polygon

LIMITS = dict(
    seam_gap_p95_mm=3.0,         # PHLASMA's own
    seam_gap_max_mm=6.0,         # twice the p95 limit: one pair may be poorly converged, none may be open
    seam_gap_median_mm=3.0,      # per seam: a whole short seam cannot hide in the pooled percentile
    stretch_p95=0.03,            # PHLASMA's own
    stretch_max=0.25,            # chosen here as a margin, not a published limit: two thirds of the 37 % at which leather breaks along the backbone (Marcinkowska & Zielinska 2018, JALCA 113:163, Table II)
    stretch_10_share=0.001,      # at most one edge in a thousand over 10 %
    squash_p95=0.10,             # edges shorter than cut: real cloth folds instead
    unmeasured_edges=0.05,       # share of edges under 2 mm rest length, which the stretch number leaves out
    penetration_pct=0.5,         # PHLASMA's own, here over vertices, edge midpoints and face centres
    penetration_max_mm=8.0,      # a flat 35 mm face laid on a 40 mm radius arm cuts 4 mm deep by geometry; twice that
    seam_length_mm=3.0, seam_length_pct=1.0,  # larger of the two; see the GarmentCodeData distribution in the report
    unsewn_mm=5.0,               # part of a sewn line left out of every seam
    crossing_pct=0.05,           # share of one piece's edges that pass through another piece
    settle_p95_mm_s=25.0, settle_max_mm_s=80.0,  # travel of the mean place over the last 0.25 s. Good dev and held-out garments 1 to 17 (max 45) with a short 0.35 s settle, a falling one 450
    piece_mm=(100.0, 3000.0),    # largest dimension of the largest piece
    centre_mm=100.0,             # garment centroid to the body's own centre at that height, in plan
    front_back_mm=20.0,          # a piece that belongs in front lies at least this far in front of the middle of the body
    floor_mm=30.0,
    density_pct=10.0)
FACE = -1.0     # `place` lays every pattern with its drawing towards the skin (+x of a front runs to the wearer's right, of a back to the left), so the drawing shows the wrong side
                # (a job whose "view" says "right side ..." is drawn from the face instead: its pieces carry their own place on the body, `start`)
SPEC_KEYS = ("pieces", "seams", "openings", "measurements", "collar", "zone_mm", "fabric", "open_edges", "face_down")
REQUIRED = ("outline", "pieces", "seam_graph", "seam_lengths", "seam_direction", "finite", "settled", "seam_gap", "stretch", "penetration", "worn", "measurements")
CANNOT_DECIDE = ("resemblance to a photo or sketch (silhouette, collar style, lapel roll, proportions nobody stated a number for)", "whether the stated spec is the right spec",
                 "look of the drape: folds, sheen, stitch style, colour", "comfort and ease of movement", "anything about the real hide: no material was measured here")


# ------------------------------------------------------------------------------------------------ pattern
class Piece:
    def __init__(self, p):
        self.spec, self.name = p, p["name"]
        self.P = np.array([[q[0], q[1]] for q in p["points"]], float)
        c = [i for i, q in enumerate(p["points"]) if int(q[2]) == 0]
        n = len(self.P)
        self.lines = [self.P[[i % n for i in range(a, (b if b > a else b + n) + 1)]] for a, b in zip(c, c[1:] + c[:1])] if c else []
        x, y = self.P.T
        self.area2 = float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))

    def length(self, k):
        return float(np.linalg.norm(np.diff(self.lines[k], axis=0), axis=1).sum())


def orientation(P, seams):
    """([{piece: 1 or -1}, ...] one dict per set of pieces sewn together, [twisted seams]): which pieces face the same way, from the seams alone."""
    bad, adj = [], {}
    for s in seams:
        f = -1 if (s["a1"] - s["a0"]) * P[s["a"]].area2 * (s["b1"] - s["b0"]) * P[s["b"]].area2 > 0 else 1
        if s["a"] == s["b"]:
            if f < 0:
                bad.append(f"{P[s['a']].name}: sewn to itself twisted")
        else:
            adj.setdefault(s["a"], []).append((s["b"], f))
            adj.setdefault(s["b"], []).append((s["a"], f))
    face, groups = {}, []
    for r in range(len(P)):
        if r in face:
            continue
        face[r], todo, g = 1, [r], {r: 1}
        while todo:
            i = todo.pop()
            for j, f in adj.get(i, []):
                if j not in face:
                    g[j] = face[j] = face[i] * f
                    todo.append(j)
                elif face[j] != face[i] * f and i < j:
                    bad.append(f"{P[i].name}-{P[j].name}: twisted seam")
        groups.append(g)
    return groups, bad


def res(ok, **d):
    return dict(status="not_checked" if ok is None else "pass" if ok else "fail", **d)


def check_pattern(job, spec):
    L, out = LIMITS, {}
    P = [Piece(p) for p in job["patterns"]]
    seams = job.get("seams") or []
    bad = []
    for p in P:
        if not np.isfinite(p.P).all():
            bad.append(f"{p.name}: non-finite point")
        elif len(p.lines) < 2 or not Polygon(p.P).is_valid or p.area2 == 0:
            bad.append(f"{p.name}: outline is not a simple closed polygon")
    big = max((float(np.ptp(p.P, axis=0).max()) for p in P), default=0.0)
    if not L["piece_mm"][0] <= big <= L["piece_mm"][1]:
        bad.append(f"largest piece is {big:.1f} mm: wrong units?")
    out["outline"] = res(not bad and bool(P), problems=bad, largest_mm=round(big, 1))

    want = spec.get("pieces")
    names = [p.name for p in P]
    if want is None:
        out["pieces"] = res(None, have=names)
    else:
        d = dict(missing=sorted(set(want) - set(names)), extra=sorted(set(names) - set(want)), repeated=sorted({n for n in names if names.count(n) > 1}))
        out["pieces"] = res(not any(d.values()), **d)

    key = lambda a, b: tuple(sorted((a, b)))
    have = {}
    for s in seams:
        have.setdefault(key(P[s["a"]].name, P[s["b"]].name), []).append(s)
    stated = {}
    for s in spec.get("seams") or []:
        stated.setdefault(key(s[0], s[1]), []).append(s)
    if spec.get("seams") is None:
        out["seam_graph"] = res(None, have=[list(k) for k in have])
    else:
        d = [f"{'-'.join(k)}: {len(have.get(k, []))} sewn, {len(stated.get(k, []))} asked for" for k in sorted(set(have) | set(stated)) if len(have.get(k, [])) != len(stated.get(k, []))]
        out["seam_graph"] = res(not d, differences=d)

    # Every sewn seam is given its own stated row (the graph has no edge names, so within one pair of pieces any one-to-one assignment that fits is accepted).
    def lens(s):
        return abs(s["a1"] - s["a0"]) * P[s["a"]].length(s["la"]), abs(s["b1"] - s["b0"]) * P[s["b"]].length(s["lb"])

    def fits(s, r):
        la, lb = lens(s)
        ez = r[3].get("ease_pct") if r is not None and len(r) > 3 else None
        if not ez:
            return abs(la - lb) <= max(L["seam_length_mm"], L["seam_length_pct"] / 100 * max(la, lb))
        for x, y in ((la, lb), (lb, la)) if s["a"] == s["b"] else ((la, lb),) if r[0] == P[s["a"]].name else ((lb, la),):
            if min(x, y) > 0 and (ez[0] <= 100 * (x / y - 1) <= ez[1]):
                return True
        return False

    worst, bad = 0.0, []
    for k, ss in have.items():
        rr = stated.get(k) or []
        rr = rr + [None] * (len(ss) - len(rr))
        got = {}

        def place(i, seen):
            for j, r in enumerate(rr):
                if j not in seen and fits(ss[i], r):
                    seen.add(j)
                    if j not in got or place(got[j], seen):
                        got[j] = i
                        return True
            return False
        for i, q in enumerate(ss):
            la, lb = lens(q)
            worst = max(worst, abs(la - lb))
            if not place(i, set()):
                bad.append(f"{P[q['a']].name}-{P[q['b']].name}: {la:.1f} against {lb:.1f} mm ({100 * abs(la - lb) / max(la, lb, 1e-9):.1f} %)")
    judged = bool(seams) and spec.get("seams") is not None      # a quarter of real seams are eased on purpose: without a stated seam list a difference proves nothing
    out["seam_lengths"] = res(not bad if judged else None, mismatched=bad, worst_mm=round(worst, 1), checked=len(seams))

    cover, bad = {}, []
    for s in seams:
        for p, l, a, b in ((s["a"], s["la"], s["a0"], s["a1"]), (s["b"], s["lb"], s["b0"], s["b1"])):
            cover.setdefault((p, l), []).append((min(a, b), max(a, b)))
    skip = {tuple(x) for x in spec.get("open_edges") or []}
    for (p, l), iv in cover.items():
        if (P[p].name, l) in skip:
            continue
        iv.sort()
        end, gap, over = 0.0, 0.0, 0.0
        for a, b in iv:
            gap, over, end = gap + max(0.0, a - end), over + max(0.0, min(end, b) - a), max(end, b)
        gap = (gap + max(0.0, 1 - end)) * P[p].length(l)
        over *= P[p].length(l)
        if gap > L["unsewn_mm"] or over > L["unsewn_mm"]:
            bad.append(f"{P[p].name} line {l}: {gap:.1f} mm unsewn, {over:.1f} mm sewn twice")
    out["seam_coverage"] = res(not bad if judged else None, problems=bad)

    # Two pieces lying face up either side of a seam run along it in opposite directions round their outlines. flip = -1 means one of the two is face down.
    # A garment whose flips cannot be explained by turning whole pieces over contains a twisted (Moebius) seam.
    col = spec.get("collar") or {}
    turned = set(spec.get("face_down") or []) | ({col.get("piece")} if col.get("type") == "fall" else set())      # a collar that is turned down is sewn face down
    down, (groups, bad) = [], orientation(P, seams)
    for g in groups:
        up = sum(g.values())
        down += [f"{P[i].name}: cut or sewn face down against its neighbours" for i, f in g.items() if f * up < 0 and P[i].name not in turned]
    out["seam_direction"] = res(not (bad + (down if judged else [])) if seams else None, problems=bad + down)

    fab = spec.get("fabric")
    if not fab:
        out["fabric"] = res(None)
    else:
        sim, bad = {"density": 0.95, **(job.get("sim") or {})}, []
        for k, v in fab.items():
            if k not in sim or abs(float(sim[k]) - float(v)) > L["density_pct"] / 100 * abs(float(v)):
                bad.append(f"{k}: simulated {sim.get(k)}, asked for {v}")
        out["fabric"] = res(not bad, differences=bad)
    return out


# ------------------------------------------------------------------------------------------------ draped state
def weld_map(n, pairs):
    par = list(range(n))

    def f(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a
    for a, b in pairs:
        a, b = f(int(a)), f(int(b))
        if a != b:
            par[max(a, b)] = min(a, b)
    return np.array([f(a) for a in range(n)])


def edges_of(T):
    E = np.sort(np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
    return np.unique(E, axis=0, return_counts=True)


def on_lines(job, uv, pid, lines, tol=1e-4):
    """Vertices on the named pattern lines [[piece, line], ...], one mask per line. uv is the pattern in metres."""
    P, out = {p["name"]: (i, Piece(p)) for i, p in enumerate(job["patterns"])}, []
    for n, k in lines:
        i, p = P.get(n, (-1, None))
        q = np.zeros(len(uv), bool)
        if p is not None and k < len(p.lines):
            v, a = np.flatnonzero(pid == i), p.lines[k] / 1000
            d = np.full(len(v), np.inf)
            for u, w in zip(a[:-1], a[1:]):
                t = np.clip(((uv[v] - u) @ (w - u)) / max(float((w - u) @ (w - u)), 1e-18), 0, 1)
                d = np.minimum(d, np.linalg.norm(uv[v] - u - t[:, None] * (w - u), axis=1))
            q[v] = d < tol
        out.append(q)
    return out


def loops(X, T, pid, pairs, stop=()):
    """Finished edges of the sewn garment: closed chains of edges that belong to one face only once the seams are welded, broken where they
    run along a line of `stop` (vertex masks of `on_lines`). [(length mm, pieces, mean z mm)]"""
    w = weld_map(len(X), pairs)
    E, c = edges_of(T)
    We = np.sort(w[E], axis=1)
    U, inv, cnt = np.unique(We, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    faces = np.bincount(inv, weights=c, minlength=len(U))
    free = faces == 1
    nb, out, seen = {}, [], set()
    own = {}
    for e, k in zip(E, inv):
        if free[k]:
            own[int(k)] = e
            if any(q[e].all() for q in stop):
                free[k] = False
    for k in np.flatnonzero(free):
        for v in U[k]:
            nb.setdefault(int(v), []).append(int(k))
    for k0 in np.flatnonzero(free):
        if int(k0) in seen:
            continue
        seen.add(int(k0))
        todo, comp = [int(k0)], []
        while todo:
            k = todo.pop()
            comp.append(k)
            for v in U[k]:
                for q in nb[int(v)]:
                    if q not in seen:
                        seen.add(q)
                        todo.append(q)
        ee = np.array([own[k] for k in comp])
        out.append((float(np.linalg.norm(X[ee[:, 0]] - X[ee[:, 1]], axis=1).sum() * 1000), sorted({int(i) for i in pid[ee].ravel()}), float(X[ee].mean(axis=(0, 1))[2] * 1000)))
    return out


def _cut(P, s):
    """Total length of the cut through triangles P (n,3,3) where the corner values s (n,3) change sign."""
    q, n = [], np.zeros(len(P), int)
    for i, j in ((0, 1), (1, 2), (2, 0)):
        on = s[:, i] * s[:, j] < 0
        f = np.where(on, s[:, i] / np.where(on, s[:, i] - s[:, j], 1.0), 0.0)
        q.append(np.where(on[:, None], P[:, i] + f[:, None] * (P[:, j] - P[:, i]), np.nan))
        n += on
    q = np.stack(q, 1)[n == 2]
    return float(np.linalg.norm(np.nanmax(q, 1) - np.nanmin(q, 1), axis=1).sum() * 1000) if len(q) else 0.0


def piece_length(X, uv, T):
    """Length along the cloth (mm) of the vertical line through the middle of a piece, from its lowest to its highest edge."""
    u = uv[np.unique(T), 0]
    return _cut(X[T], uv[T][:, :, 0] - ((u.min() + u.max()) / 2 + 1e-7))


def _drawn_from_face(job):
    """Does the drawing show the right side? Only where the job says so and every piece carries its own place, so `place` lays none of them."""
    return str(job.get("view", "")).startswith("right side") and all(p.get("start") for p in job["patterns"])


def corner_length(X, uv, T, a, b):
    """Length along the worn cloth (mm) of the straight pattern line from a to b (metres), over the triangles T."""
    d = (b - a) / np.linalg.norm(b - a)
    along = (uv[T].mean(1) - a) @ d
    T = T[(along > 0) & (along < np.linalg.norm(b - a))]
    return _cut(X[T], (uv[T] - a) @ np.array([-d[1], d[0]]) + 1e-7)


def _named_at(n):
    n = n.lower()
    for k in ("front", "back"):
        if n.startswith(k) or n.endswith("_" + k):
            return k
    return None


def face_out(X, uv, T, pid, V, F):
    """Per piece, -1..1: how far its face points away from the body, area-weighted against the nearest skin. 1 = worn right side out."""
    from scipy.spatial import cKDTree
    fn, c = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), V[F].mean(1)
    fn *= np.sign((fn * (c - V.mean(0))).sum()) or 1.0          # outward, whichever way the body's faces are wound
    k = cKDTree(c).query(X[T].mean(1))[1]
    sk = fn[k] / np.maximum(np.linalg.norm(fn[k], axis=1), 1e-18)[:, None]
    n = np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]])
    a, b = uv[T[:, 1]] - uv[T[:, 0]], uv[T[:, 2]] - uv[T[:, 0]]
    q = (n * sk).sum(1) * np.sign(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])
    p, m = pid[T[:, 0]], int(pid.max()) + 1
    return FACE * np.bincount(p, q, m) / np.maximum(np.bincount(p, np.linalg.norm(n, axis=1), m), 1e-18)


def girth(X, T, at):
    z = X[np.unique(T), 2]
    return _cut(X[T], X[T][:, :, 2] - (z.min() + at * (z.max() - z.min()) + 1e-7))


def inside(P, V, F, chunk=200):
    """Winding number of a closed mesh at P (van Oosterom & Strackee solid angle), True where inside."""
    out = np.zeros(len(P), bool)
    lo, hi = V.min(0), V.max(0)
    idx = np.flatnonzero(((P >= lo) & (P <= hi)).all(1))
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    for k in range(0, len(idx), chunk):
        q = P[idx[k:k + chunk]][:, None]
        a, b, c = A[None] - q, B[None] - q, C[None] - q
        la, lb, lc = (np.sqrt((m * m).sum(-1)) for m in (a, b, c))
        num = (a * np.cross(b, c)).sum(-1)
        den = la * lb * lc + (a * b).sum(-1) * lc + (b * c).sum(-1) * la + (c * a).sum(-1) * lb
        out[idx[k:k + chunk]] = np.abs(np.arctan2(num, den).sum(1) / (2 * np.pi)) > 0.5
    return out


def distance(p, V, F):
    """Distance from one point to a triangle mesh."""
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.cross(b - a, c - a)
    nn = (n * n).sum(1)
    ok = nn > 1e-18      # a sliver face has no usable plane; its edges still count below
    nn = np.maximum(nn, 1e-18)
    h = ((p - a) * n).sum(1)
    q = p - n * (h / nn)[:, None]
    for u, v in ((a, b), (b, c), (c, a)):
        ok &= (np.cross(v - u, q - u) * n).sum(1) >= 0
    best = math.sqrt((h[ok] ** 2 / nn[ok]).min()) if ok.any() else math.inf
    for u, v in ((a, b), (b, c), (c, a)):
        d = v - u
        t = np.clip(((p - u) * d).sum(1) / np.maximum((d * d).sum(1), 1e-30), 0, 1)
        best = min(best, float(np.linalg.norm(p - u - t[:, None] * d, axis=1).min()))
    return best


def crossings(X, T, pid, pairs, chunk=400000):
    """{(a, b): (edges of piece a that pass through a face of piece b, edges of a)}. Edges at a sewn vertex touch the partner by design and are left out."""
    from scipy.spatial import cKDTree
    E, _ = edges_of(T)
    sewn = np.zeros(len(X), bool)
    sewn[np.asarray(pairs, int).ravel()] = True
    n_all = np.bincount(pid[E[:, 0]], minlength=int(pid.max()) + 1)
    E, F = E[~sewn[E].any(1)], T
    out = {}
    if not len(E) or not len(F):
        return out
    c, m = X[F].mean(1), X[E].mean(1)
    rf, re = np.linalg.norm(X[F] - c[:, None], axis=2).max(1), np.linalg.norm(X[E[:, 0]] - X[E[:, 1]], axis=1) / 2
    big = min(np.percentile(rf, 99.5) + np.percentile(re, 99.5), 0.1)
    tree, hit = cKDTree(c), {}
    for s in range(0, len(E), 20000):
        nb = tree.query_ball_point(m[s:s + 20000], big)
        k = np.repeat(np.arange(len(nb)) + s, [len(q) for q in nb])
        f = np.fromiter((j for q in nb for j in q), int, len(k))
        keep = pid[E[k, 0]] != pid[F[f, 0]]
        k, f = k[keep], f[keep]
        for t in range(0, len(k), chunk):
            kk, ff = k[t:t + chunk], f[t:t + chunk]
            o, d = X[E[kk, 0]], X[E[kk, 1]] - X[E[kk, 0]]
            a, u, v = X[F[ff, 0]], X[F[ff, 1]] - X[F[ff, 0]], X[F[ff, 2]] - X[F[ff, 0]]
            h = np.cross(d, v)
            det = (u * h).sum(1)
            ok = np.abs(det) > 1e-15
            det = np.where(ok, det, 1.0)
            w = o - a
            q = np.cross(w, u)
            p1, p2, p3 = (w * h).sum(1) / det, (d * q).sum(1) / det, (v * q).sum(1) / det
            ok &= (p1 >= 0) & (p2 >= 0) & (p1 + p2 <= 1) & (p3 > 0) & (p3 < 1)
            for e, g in zip(kk[ok], ff[ok]):
                hit.setdefault((int(pid[E[e, 0]]), int(pid[F[g, 0]])), set()).add(int(e))
    return {ab: (len(q), int(n_all[ab[0]])) for ab, q in hit.items()}


def check_state(job, spec, st, body=None, later=None, later_s=None, steps=None, depth=None):
    """st: X (m), uv (m), tris, piece, pairs as drape writes them. body: (V, F) posed body. later: X of the same run continued for later_s seconds (or an
    earlier X of it, later_s before the end: only the distance counts). depth: points (m) -> depth inside the body (m, 0 outside); without it the body mesh is searched."""
    L, out = LIMITS, {}
    X, uv, T, pid = np.asarray(st["X"], float), np.asarray(st["uv"], float), np.asarray(st["tris"], int), np.asarray(st["piece"], int)
    pr = np.asarray(st["pairs"], int).reshape(-1, 2)
    names = [p["name"] for p in job["patterns"]]
    fin = np.isfinite(X).all(1)
    ok = bool(len(X) and len(T) and fin.all() and steps != 0)
    out["finite"] = res(ok, bad_vertices=int((~fin).sum()), vertices=len(X), steps=steps)
    if not fin.all() or not len(T):
        return out      # nothing below means anything

    if later is None or not later_s:
        out["settled"] = res(None, reason="no later state of the same run to compare with")
    else:
        v = np.linalg.norm(np.asarray(later, float) - X, axis=1) * 1000 / later_s
        p95, mx = float(np.percentile(v, 95)), float(v.max())
        out["settled"] = res(p95 <= L["settle_p95_mm_s"] and mx <= L["settle_max_mm_s"], p95_mm_s=round(p95, 2), max_mm_s=round(mx, 2), over_s=later_s)

    if not len(pr):
        out["seam_gap"] = res(False, reason="no sewn pairs: nothing holds the pieces together") if (spec.get("seams") or (spec.get("seams") is None and len(names) > 1)) else res(True, pairs=0)
    else:
        g = np.linalg.norm(X[pr[:, 0]] - X[pr[:, 1]], axis=1) * 1000
        k = np.stack([pid[pr].min(1), pid[pr].max(1)], 1)
        med = {f"{names[a]}-{names[b]}": float(np.median(g[(k == (a, b)).all(1)])) for a, b in np.unique(k, axis=0)}
        # seams are also split where the pair list jumps, so a short open seam between two pieces that share others is seen
        cut = np.flatnonzero((np.abs(np.diff(pr[:, 0])) > 1) & (np.abs(np.diff(pr[:, 1])) > 1)) + 1
        runs = [float(np.median(r)) for r in np.split(g, cut) if len(r) > 2]
        p95, mx, wm = float(np.percentile(g, 95)), float(g.max()), max(list(med.values()) + runs)
        out["seam_gap"] = res(p95 < L["seam_gap_p95_mm"] and mx <= L["seam_gap_max_mm"] and wm <= L["seam_gap_median_mm"], p95_mm=round(p95, 2), max_mm=round(mx, 2),
                              worst_seam_median_mm=round(wm, 2), over_6mm_pct=round(float((g > 6).mean() * 100), 2), pairs=len(g))

    E, _ = edges_of(T)
    r0 = np.linalg.norm(uv[E[:, 0]] - uv[E[:, 1]], axis=1)
    m = r0 > 0.002
    if m.any():
        e = np.linalg.norm(X[E[m, 0]] - X[E[m, 1]], axis=1) / r0[m] - 1
        p95, mx, sq = float(np.percentile(e, 95)), float(e.max()), float(-np.percentile(e, 5))
        un, over = float(1 - m.mean()), float((e > 0.10).mean())
        out["stretch"] = res(p95 < L["stretch_p95"] and mx <= L["stretch_max"] and over <= L["stretch_10_share"] and sq <= L["squash_p95"] and un <= L["unmeasured_edges"], p95_pct=round(p95 * 100, 2),
                             max_pct=round(mx * 100, 1), over_10_pct=round(over * 100, 3), squash_p95_pct=round(sq * 100, 2), unmeasured_pct=round(un * 100, 1))
    else:
        out["stretch"] = res(False, reason="every edge is under 2 mm: nothing was measured")

    z = X[:, 2] * 1000
    if body is None:
        out["penetration"] = out["worn"] = res(None, reason="no body mesh")
    else:
        V, F = np.asarray(body[0], float), np.asarray(body[1], int)
        Q = np.vstack([X, (X[E[:, 0]] + X[E[:, 1]]) / 2, X[T].mean(1)])
        if depth is not None:
            full = np.maximum(np.asarray(depth(Q), float), 0.0) * 1000
            ins = full > 0
            d = full[ins]
        else:
            ins = inside(Q, V, F)
            d = np.array([distance(p, V, F) for p in Q[ins]]) * 1000 if ins.any() else np.zeros(0)
        pct, mx = float((d > 0.5).sum() / len(Q) * 100), float(d.max(initial=0.0))
        chord = 0.5 + (float(np.median(r0)) * 1000) ** 2 / (8 * 40.0)      # depth a flat edge of this mesh cuts into a 40 mm radius arm with both ends on it
        deep = float((d > chord).sum() / len(Q) * 100)
        # coarse faces chord across a round arm: points between vertices count towards the percentage only beyond that chord depth
        pv = float((d[: ins[:len(X)].sum()] > 0.5).sum() / len(X) * 100)
        out["penetration"] = res(max(pv, deep) < L["penetration_pct"] and mx <= L["penetration_max_mm"], vertices_pct=round(pv, 3), points_pct=round(pct, 3), max_mm=round(mx, 2), points=len(Q))
        bad, c = [], X.mean(0)
        at = min(max(c[2], V[:, 2].min() + 0.03), V[:, 2].max() - 0.03)      # a tailor's form ends above the middle of a long skirt: compare with its lowest slice
        sl = V[(np.abs(V[:, 2] - at) < 0.03) & (np.abs(V[:, 0]) < 0.25)]
        off = float(np.linalg.norm(c[:2] - (sl.min(0) + sl.max(0))[:2] / 2) * 1000) if len(sl) else math.inf
        if off > L["centre_mm"]:
            bad.append(f"garment centre is {off:.0f} mm from the body's centre in plan")
        if z.min() < V[:, 2].min() * 1000 + L["floor_mm"] and not (spec.get("zone_mm") or {}).get("bottom"):
            bad.append(f"lowest point {z.min():.0f} mm: on or under the floor")
        for k, v in (("top", z.max()), ("bottom", z.min())):
            r = (spec.get("zone_mm") or {}).get(k)
            if r and not r[0] <= v <= r[1]:
                bad.append(f"{k} at {v:.0f} mm, expected {r[0]:.0f} to {r[1]:.0f}")
        out["worn"] = res(not bad, problems=bad, top_mm=round(float(z.max())), bottom_mm=round(float(z.min())), zone_stated=bool(spec.get("zone_mm")))

    cr = crossings(X, T, pid, pr)
    bad = [f"{names[a]} through {names[b]}: {k} of {n} edges" for (a, b), (k, n) in cr.items() if k > 1 and k > L["crossing_pct"] / 100 * n]
    out["pieces_crossing"] = res(not bad, problems=bad, edges=sum(k for k, _ in cr.values()))

    want = spec.get("pieces") or {}
    mid, bad = (X.min(0) + X.max(0)) / 2 if body is None else np.asarray(body[0], float).mean(0), []
    sided = {n: q["side"] for n, q in want.items() if q.get("side")}
    unsaid = [n for n in want if n not in sided and n.lower().endswith(("_l", "_r"))]
    at = {n: q["at"] if "at" in q else _named_at(n) for n, q in want.items()}
    for n in want:
        if n not in names:
            continue
        x, y = X[pid == names.index(n)].mean(0)[:2] - [0, mid[1]]
        if n in sided and (x > 0) != (sided[n] == "R"):
            bad.append(f"{n} ({sided[n]}) lies on the wearer's {'right' if x > 0 else 'left'}")
        if at[n] and (y if at[n] == "front" else -y) * 1000 < L["front_back_mm"]:
            bad.append(f"{n} belongs at the {at[n]} and lies {abs(y) * 1000:.0f} mm {'in front of' if y > 0 else 'behind'} the middle")
    out["sides"] = res(False if bad else None if unsaid or not want else True, problems=bad, unstated=unsaid)

    if body is None:
        out["faces"] = res(None, reason="no body mesh")
    else:
        # One piece alone can mislead (the inner half of a sleeve is nearest the ribs, not the arm), so the pieces sewn together answer as one
        PP = [Piece(p) for p in job["patterns"]]
        f = face_out(X, uv, T, pid, np.asarray(body[0], float), np.asarray(body[1], int))
        f = np.r_[f, np.zeros(len(names) - len(f))] * (-1 if _drawn_from_face(job) else 1)
        col = spec.get("collar") or {}
        loose = {col.get("piece")} if col.get("type") == "fall" else set()
        down, bad = set(spec.get("face_down") or []), []
        for g in orientation(PP, job.get("seams") or [])[0]:
            v = sum(f[i] * o * abs(PP[i].area2) for i, o in g.items())
            bad += [f"{names[i]}: {'face' if v * o > 0 else 'wrong side'} out" for i, o in g.items() if names[i] not in loose and (v * o < 0) != (names[i] in down)]
        out["faces"] = res(not bad if want else None, problems=bad)

    lp = loops(X, T, pid, pr, on_lines(job, uv, pid, spec.get("open_edges") or [])) if spec.get("openings") is not None else []
    if spec.get("openings") is None:
        out["openings"] = res(None)
    else:
        bad, got = [], {}
        for n, q in spec["openings"].items():
            c = [x for x in lp if {names[i] for i in x[1]} == set(q["pieces"])]
            if q.get("at"):
                c = sorted(c, key=lambda x: x[2], reverse=q["at"] == "top")[:1]
            if len(c) != 1:
                bad.append(f"{n}: {len(c)} finished edges run over {'+'.join(q['pieces'])}, expected 1")
                continue
            got[n] = round(c[0][0], 1)
            if abs(c[0][0] - q["mm"]) > q["tol_mm"]:
                bad.append(f"{n}: {c[0][0]:.0f} mm, asked for {q['mm']:.0f} +- {q['tol_mm']:.0f}")
        out["openings"] = res(not bad, problems=bad, mm=got)

    if not spec.get("measurements"):
        out["measurements"] = res(None)
    else:
        bad, got = [], {}
        for n, q in spec["measurements"].items():
            k = q["kind"]
            used = [q["piece"]] if k == "length" else [a for a, *_ in q["lines"] + q.get("across", [])] if k == "line" else q["pieces"]
            if any(a not in names for a in used):
                bad.append(f"{n}: the piece to measure is missing")
                continue
            if k == "line":
                on = on_lines(job, uv, pid, q["lines"])
                v = sum(float(np.linalg.norm(X[e[:, 0]] - X[e[:, 1]], axis=1).sum()) * 1000 for e in (E[o[E].all(1)] for o in on))
                for a, i, j in q.get("across", []):
                    at = names.index(a)
                    c = [ln[0] / 1000 for ln in Piece(job["patterns"][at]).lines]
                    v += corner_length(X, uv, T[pid[T[:, 0]] == at], c[i], c[j])
            elif k == "cut_width":
                v = sum(float(np.ptp(Piece(job["patterns"][names.index(a)]).P[:, 0])) for a in used)
            else:
                Tp = T[np.isin(pid[T[:, 0]], [names.index(a) for a in used])]
                v = piece_length(X, uv, Tp) if k == "length" else girth(X, Tp, q["at"])
            got[n] = round(v, 1)
            if abs(v - q["mm"]) > q["tol_mm"]:
                bad.append(f"{n}: {v:.0f} mm, asked for {q['mm']:.0f} +- {q['tol_mm']:.0f}")
        out["measurements"] = res(not bad, problems=bad, mm=got)

    if "collar" not in spec:
        out["collar"] = res(None)
    elif spec["collar"] is None:
        c = [n for n in names if n.lower().startswith(("collar", "stand", "hood"))]
        out["collar"] = res(not c, unasked=c)
    elif spec["collar"]["piece"] not in names:
        out["collar"] = res(False, reason="no collar piece")
    else:
        i = np.flatnonzero(pid == names.index(spec["collar"]["piece"]))
        sewn = np.intersect1d(i, pr.ravel())
        y = uv[i, 1]
        topv = i[y > y.max() - 0.15 * np.ptp(y)]
        rise = float((X[topv, 2].mean() - X[sewn, 2].mean()) / max(np.ptp(y), 1e-9)) if len(sewn) else math.nan
        kind = "stand" if rise >= 0.7 else "fall" if rise <= 0.3 else "neither"
        out["collar"] = res(kind == spec["collar"]["type"], rise_over_height=round(rise, 2), looks_like=kind, asked_for=spec["collar"]["type"])
    return out


def judge(job, spec, st, **k):
    c = {**check_pattern(job, spec)}
    c.update(check_state(job, spec, st, **k))
    failed = [n for n, v in c.items() if v["status"] == "fail"]
    never = [n for n, v in c.items() if v["status"] == "not_checked"] + [n for n in REQUIRED if n not in c]
    need = [n for n in never if n in REQUIRED + MUST_STATE]
    return dict(status="check_failed" if failed else "not_fully_checked" if need else "ok", failed=failed, never_checked=never, checked_pct=round(100 * (1 - len(never) / max(1, len(set(c) | set(REQUIRED))))),
                checks=c, cannot_decide=list(CANNOT_DECIDE), label="simulation only, nothing built or measured")


# what a garment job must state before a clean run may be called ok: which pieces, how sewn, how big, what collar, which side is which
MUST_STATE = ("pieces", "seam_graph", "measurements", "collar", "sides", "faces")
WHY = {"pieces": "no piece list in the spec", "seam_graph": "no seam list in the spec", "fabric": "no fabric in the spec", "sides": "the wearer's side is not stated for every left and right piece", "faces": "no piece list in the spec, so a piece that shows its wrong side may be meant to",
       "openings": "no finished edges in the spec", "measurements": "no measurements in the spec", "collar": "the spec does not say what collar, or that there is none",
       "seam_lengths": "no stated seam list, so eased seams cannot be told from wrong ones", "seam_coverage": "no stated seam list, so an opening cannot be told from a forgotten seam"}


def for_drape(job, st, body, later, later_s, steps, depth=None):
    """(checks in the form of a verb result, not_checked list). job["spec"] says what was asked for."""
    spec = job.get("spec") or {}
    unknown = sorted(set(spec) - set(SPEC_KEYS))
    if unknown:
        raise ValueError(f"unknown key in spec: {', '.join(unknown)}; known: {', '.join(SPEC_KEYS)}")
    c = {**check_pattern(job, spec), **check_state(job, spec, st, body=body, later=later, later_s=later_s, steps=steps, depth=depth)}
    checks, un = {}, []
    for n, v in c.items():
        v = dict(v)
        k = v.pop("status")
        if k == "not_checked":
            extra = "; ".join(str(q) for key in ("mismatched", "problems") for q in (v.get(key) or [])[:5])
            un.append({"check": n, "why": v.get("reason") or WHY.get(n, "no evidence") + (f". Seen: {extra}" if extra else "")})
        else:
            checks[n] = {"pass": k == "pass", **v}
    return checks, un


def read_obj(p):
    V, F = [], []
    for ln in open(p):
        q = ln.split()
        if q[:1] == ["v"]:
            V.append([float(a) for a in q[1:4]])
        elif q[:1] == ["f"]:
            F.append([int(a.split("/")[0]) - 1 for a in q[1:4]])
    return np.array(V), np.array(F, int)


def judge_run(job, spec, run, later=None, later_s=None):
    z = np.load(os.path.join(run, "garment_state.npz"))
    st = {k: z[k] for k in z.files}
    steps, rj = None, os.path.join(run, "run.json")
    if os.path.exists(rj):
        steps = (json.load(open(rj)).get("metrics") or {}).get("steps")
        if (job.get("sim") or {}).get("from_state"):
            steps = None
    b = os.path.join(run, "mannequin.obj")
    return judge(job, spec, st, body=read_obj(b) if os.path.exists(b) else None, later=np.load(os.path.join(later, "garment_state.npz"))["X"] if later else None, later_s=later_s, steps=steps)


def main():
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for f in ("--job", "--run"):
        a.add_argument(f, required=True)
    a.add_argument("--spec")
    a.add_argument("--later")
    a.add_argument("--later-s", type=float)
    o = a.parse_args()
    job = json.load(open(o.job))
    r = judge_run(job, json.load(open(o.spec)) if o.spec else job.get("spec") or {}, o.run, o.later, o.later_s)
    print(json.dumps(r, indent=1, default=float))
    sys.exit({"ok": 0, "check_failed": 3, "not_fully_checked": 5}[r["status"]])


if __name__ == "__main__":
    main()
