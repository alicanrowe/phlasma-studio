"""Is this the garment that was asked for? A standalone prototype (numpy + shapely, no PHLASMA import) that reads a drape job, a spec of what was asked for and the
drape run folder, and answers ok | check_failed | unproven. Simulation only, nothing built or measured. Proposal and scores: docs/benchmarks/breakit_garment.md.

    python tools/garment_truth_check.py --job job.json --spec spec.json --run RUN_DIR [--later RUN_DIR_LATER --later-s 0.25]

spec (all keys optional; every one left out is listed under never_checked and lowers checked_pct):
  pieces        {name: {"side": "L"|"R"}}                     the exact piece list
  seams         [[a, b, label, {"ease_pct": [lo, hi]}?], ...]  the exact seam graph; ease = how much longer a's edge is than b's
  openings      {name: {"pieces": [..], "at": "top"|"bottom"?, "mm", "tol_mm"}}   finished edge loops
  measurements  {name: {"kind": "length", "piece", "mm", "tol_mm"} | {"kind": "girth", "pieces", "at", "mm", "tol_mm"}}
  collar        {"piece", "type": "stand"|"fall"} | null      null = no collar
  zone_mm       {"top": [lo, hi], "bottom": [lo, hi]}         height of the garment's top and bottom over the floor
  fabric        {"density": kg/m2, ...}                        any key is compared with job["sim"]
  open_edges    [[piece, line], ...]                           lines that may stay partly unsewn
A check with no evidence is "not_checked", never "pass"; the verdict is ok only when nothing failed AND nothing in REQUIRED is unchecked.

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
    stretch_max=0.37,            # leather breaks at 37 % along the backbone: Marcinkowska & Zielinska 2018, JALCA 113:163, Table II (in docs/benchmarks/fabric_calib.md)
    squash_p95=0.10,             # edges shorter than cut: real cloth folds instead
    unmeasured_edges=0.05,       # share of edges under 2 mm rest length, which the stretch number leaves out
    penetration_pct=0.5,         # PHLASMA's own, here over vertices, edge midpoints and face centres
    penetration_max_mm=8.0,      # a flat 35 mm face laid on a 40 mm radius arm cuts 4 mm deep by geometry; twice that
    seam_length_mm=3.0, seam_length_pct=1.0,  # larger of the two; see the GarmentCodeData distribution in the report
    unsewn_mm=5.0,               # part of a sewn line left out of every seam
    settle_p95_mm_s=8.0, settle_max_mm_s=40.0,  # movement per second over the extra run
    piece_mm=(100.0, 3000.0),    # largest dimension of the largest piece
    centre_mm=100.0,             # garment centroid to the body's own centre at that height, in plan
    floor_mm=30.0,
    density_pct=10.0)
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
    out["seam_lengths"] = res(not bad if seams else None, mismatched=bad, worst_mm=round(worst, 1), checked=len(seams))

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
    out["seam_coverage"] = res(not bad if seams else None, problems=bad)

    # Two pieces lying face up either side of a seam run along it in opposite directions round their outlines. flip = -1 means one of the two is face down.
    # A garment whose flips cannot be explained by turning whole pieces over contains a twisted (Moebius) seam.
    bad, adj = [], {}
    for s in seams:
        da, db = (s["a1"] - s["a0"]) * P[s["a"]].area2, (s["b1"] - s["b0"]) * P[s["b"]].area2
        f = -1 if da * db > 0 else 1
        if s["a"] == s["b"]:
            if f < 0:
                bad.append(f"{P[s['a']].name}: sewn to itself twisted")
        else:
            adj.setdefault(s["a"], []).append((s["b"], f))
            adj.setdefault(s["b"], []).append((s["a"], f))
    face = {}
    for r in adj:
        if r in face:
            continue
        face[r], todo, comp = 1, [r], [r]
        while todo:
            i = todo.pop()
            for j, f in adj[i]:
                if j not in face:
                    face[j] = face[i] * f
                    todo.append(j)
                    comp.append(j)
                elif face[j] != face[i] * f and i < j:
                    bad.append(f"{P[i].name}-{P[j].name}: twisted seam")
        up = sum(face[i] for i in comp)
        for i in comp:
            if up != 0 and face[i] * up < 0 and P[i].name not in (spec.get("face_down") or []):
                bad.append(f"{P[i].name}: cut or sewn face down against its neighbours")
    out["seam_direction"] = res(not bad if seams else None, problems=bad)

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


def loops(X, T, pid, pairs):
    """Finished edges of the sewn garment: closed chains of edges that belong to one face only once the seams are welded. [(length mm, pieces, mean z mm)]"""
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


def piece_length(X, uv, T):
    """Length along the cloth (mm) of the vertical line through the middle of a piece, from its lowest to its highest edge."""
    u = uv[np.unique(T), 0]
    x = (u.min() + u.max()) / 2 + 1e-7
    segs = 0.0
    for t in T:
        u, p = uv[t], X[t]
        q = []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            a, b = u[i, 0] - x, u[j, 0] - x
            if a * b < 0:
                f = a / (a - b)
                q.append(p[i] + f * (p[j] - p[i]))
        if len(q) == 2:
            segs += float(np.linalg.norm(q[0] - q[1]))
    return segs * 1000


def girth(X, T, at):
    z = X[np.unique(T), 2]
    h = z.min() + at * (z.max() - z.min()) + 1e-7
    s = 0.0
    for t in T:
        p, q = X[t], []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            a, b = p[i, 2] - h, p[j, 2] - h
            if a * b < 0:
                q.append(p[i] + a / (a - b) * (p[j] - p[i]))
        if len(q) == 2:
            s += float(np.linalg.norm(q[0] - q[1]))
    return s * 1000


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


def check_state(job, spec, st, body=None, later=None, later_s=None, steps=None):
    """st: X (m), uv (m), tris, piece, pairs as drape writes them. body: (V, F) posed body. later: X of the same run continued for later_s seconds."""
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
        out["seam_gap"] = res(False, reason="no sewn pairs: nothing holds the pieces together") if (spec.get("seams") is None or spec["seams"]) else res(True, pairs=0)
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
        un = float(1 - m.mean())
        out["stretch"] = res(p95 < L["stretch_p95"] and mx <= L["stretch_max"] and sq <= L["squash_p95"] and un <= L["unmeasured_edges"], p95_pct=round(p95 * 100, 2),
                             max_pct=round(mx * 100, 1), squash_p95_pct=round(sq * 100, 2), unmeasured_pct=round(un * 100, 1))
    else:
        out["stretch"] = res(False, reason="every edge is under 2 mm: nothing was measured")

    z = X[:, 2] * 1000
    if body is None:
        out["penetration"] = out["worn"] = res(None, reason="no body mesh")
    else:
        V, F = np.asarray(body[0], float), np.asarray(body[1], int)
        Q = np.vstack([X, (X[E[:, 0]] + X[E[:, 1]]) / 2, X[T].mean(1)])
        ins = inside(Q, V, F)
        d = np.array([distance(p, V, F) for p in Q[ins]]) * 1000 if ins.any() else np.zeros(0)
        pct, mx = float((d > 0.5).sum() / len(Q) * 100), float(d.max(initial=0.0))
        deep = float((d > 4.5).sum() / len(Q) * 100)
        # coarse faces chord across a round arm: points between vertices count towards the percentage only beyond that chord depth
        pv = float((d[: ins[:len(X)].sum()] > 0.5).sum() / len(X) * 100)
        out["penetration"] = res(max(pv, deep) < L["penetration_pct"] and mx <= L["penetration_max_mm"], vertices_pct=round(pv, 3), points_pct=round(pct, 3), max_mm=round(mx, 2), points=len(Q))
        bad, c = [], X.mean(0)
        sl = V[(np.abs(V[:, 2] - c[2]) < 0.03) & (np.abs(V[:, 0]) < 0.25)]
        off = float(np.linalg.norm(c[:2] - (sl.min(0) + sl.max(0))[:2] / 2) * 1000) if len(sl) else math.inf
        if off > L["centre_mm"]:
            bad.append(f"garment centre is {off:.0f} mm from the body's centre in plan")
        if z.min() < V[:, 2].min() * 1000 + L["floor_mm"]:
            bad.append(f"lowest point {z.min():.0f} mm: on or under the floor")
        for k, v in (("top", z.max()), ("bottom", z.min())):
            r = (spec.get("zone_mm") or {}).get(k)
            if r and not r[0] <= v <= r[1]:
                bad.append(f"{k} at {v:.0f} mm, expected {r[0]:.0f} to {r[1]:.0f}")
        out["worn"] = res(not bad, problems=bad, top_mm=round(float(z.max())), bottom_mm=round(float(z.min())), zone_stated=bool(spec.get("zone_mm")))

    want = spec.get("pieces") or {}
    sided = {n: q["side"] for n, q in want.items() if q.get("side")}
    bad = [f"{n} ({s}) lies on the wearer's {'right' if X[pid == names.index(n), 0].mean() > 0 else 'left'}" for n, s in sided.items()
           if n in names and (X[pid == names.index(n), 0].mean() > 0) != (s == "R")]
    out["sides"] = res(not bad if sided else None, problems=bad)

    lp = loops(X, T, pid, pr)
    if spec.get("openings") is None:
        out["openings"] = res(None, found=[(round(a), [names[i] for i in b]) for a, b, _ in lp])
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
            ids = [names.index(a) for a in ([q["piece"]] if q["kind"] == "length" else q["pieces"]) if a in names]
            if not ids or (q["kind"] == "girth" and len(ids) != len(q["pieces"])):
                bad.append(f"{n}: the piece to measure is missing")
                continue
            Tp = T[np.isin(pid[T[:, 0]], ids)]
            v = piece_length(X, uv, Tp) if q["kind"] == "length" else girth(X, Tp, q["at"])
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
    need = [n for n in never if n in REQUIRED]
    return dict(status="check_failed" if failed else "unproven" if need else "ok", failed=failed, never_checked=never, checked_pct=round(100 * (1 - len(never) / max(1, len(set(c) | set(REQUIRED))))),
                checks=c, cannot_decide=list(CANNOT_DECIDE), label="simulation only, nothing built or measured")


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
    for f in ("--job", "--spec", "--run"):
        a.add_argument(f, required=True)
    a.add_argument("--later")
    a.add_argument("--later-s", type=float)
    o = a.parse_args()
    r = judge_run(json.load(open(o.job)), json.load(open(o.spec)), o.run, o.later, o.later_s)
    print(json.dumps(r, indent=1, default=float))
    sys.exit({"ok": 0, "check_failed": 3, "unproven": 4}[r["status"]])


if __name__ == "__main__":
    main()
