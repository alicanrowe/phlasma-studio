"""2D pattern pieces -> seam-aware boundary sampling -> triangle meshes, plus seam vertex pairs.

Job format (same as boots-jackets-v2 clo/jobs/*.json): patterns[i].points = [[x_mm, y_mm, flag], ...] where flag 0
marks a corner (line break); line k runs from corner k to corner k+1 (wrapping). seams[j] = {a, la, a0, a1, b, lb,
b0, b1, kind}: pattern a line la from fraction a0 to a1 is sewn to pattern b line lb from b0 to b1.
ties[j] = {a, la, a0, a1, b, pts}: the same part of an edge sewn to a line drawn INSIDE pattern b (pts in mm, a0 meets the
first point), such as a front edge zipped to a zip set into the other front. The line becomes mesh vertices of b.
patterns[i].inner_lines = [[[x_mm, y_mm], ...], ...] (optional): lines inside the piece that the mesh must follow, such as a
fold: vertices every h along them, so the fold sits on mesh edges instead of zigzagging across triangles.
start_file (optional): an npz with the pieces' start shapes, for a job file that must stay small (with_starts, split_starts).
"""
import os

import numpy as np
from ..cad.mesh2d import mesh_ring


def _arclen(P):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    return d


def _interp(P, d, s):
    return np.c_[np.interp(s, d, P[:, 0]), np.interp(s, d, P[:, 1])]


class Piece:
    def __init__(self, idx, spec):
        self.idx, self.spec = idx, spec
        self.name = spec["name"]
        pts = np.array([[q[0], q[1]] for q in spec["points"]], float) / 1000.0  # metres
        flags = [int(q[2]) for q in spec["points"]]
        self.pts = pts
        corners = [i for i, f in enumerate(flags) if f == 0]
        self.lines = []
        n = len(pts)
        for k, c in enumerate(corners):
            e = corners[(k + 1) % len(corners)]
            ids = list(range(c, (e if e > c else e + n) + 1))
            self.lines.append(pts[[i % n for i in ids]])
        self.area = 0.5 * abs(np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1]))
        self.ccw = np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1]) > 0
        self.breaks = [set([0.0, 1.0]) for _ in self.lines]  # seam endpoints per line (fractions)
        self.seg_n = {}  # (line, f0, f1) -> forced segment count

    def line_len(self, k):
        return _arclen(self.lines[k])[-1]


def with_starts(job, folder="."):
    """The job with its pieces' start shapes read in from the npz named in job["start_file"] (relative to folder). Start shapes are most of
    a fine coat's job file (2.7 of 2.8 MB), and a job queue may limit that file. split_starts writes the pair."""
    if not job.get("start_file"):
        return job
    with np.load(os.path.join(folder, job["start_file"]), allow_pickle=False) as z:
        names = {k.rsplit("/", 1)[0] for k in z.files if "/" in k}   # other arrays, such as a drape to start from, may share the file
        lost = names - {p["name"] for p in job["patterns"]}
        if lost:
            raise ValueError(f"start_file has shapes for pieces the job doesn't have: {sorted(lost)}")
        ps = [{**p, "start": {k: z[f"{p['name']}/{k}"].tolist() for k in ("uv", "xyz", "tris")}} if p["name"] in names else p for p in job["patterns"]]
    return {**{k: v for k, v in job.items() if k != "start_file"}, "patterns": ps}


def split_starts(job, path, name=None):
    """Write the pieces' start shapes to an npz at path and return the job without them, naming that file (or name) as its start_file."""
    d = {f"{p['name']}/{k}": np.asarray(p["start"][k]) for p in job["patterns"] if p.get("start") for k in ("uv", "xyz", "tris")}
    np.savez_compressed(path, **d)
    return {**job, "start_file": name or os.path.basename(path), "patterns": [{k: v for k, v in p.items() if k != "start"} for p in job["patterns"]]}


def build(job, h=0.012, log=print):
    """Returns dict with per-piece meshes (uv 2D, tris, boundary) and seam vertex pairs (global indices)."""
    P = [Piece(i, s) for i, s in enumerate(job["patterns"])]
    seams = job.get("seams", [])
    # 1. register seam endpoints as breaks
    for s in seams:
        for p, l, f0, f1 in ((s["a"], s["la"], s["a0"], s["a1"]), (s["b"], s["lb"], s["b0"], s["b1"])):
            if l >= len(P[p].lines):
                raise ValueError(f"seam refers to line {l} of {P[p].name} which has {len(P[p].lines)} lines")
            P[p].breaks[l].update([round(min(max(f0, 0), 1), 6), round(min(max(f1, 0), 1), 6)])
    ties = job.get("ties", [])
    for s in ties:
        P[s["a"]].breaks[s["la"]].update([round(s["a0"], 6), round(s["a1"], 6)])
    # 1b. sharp corners on any outline (a dovetail shoulder, a laser-cut notch) are breaks too, so sampling keeps them
    for p in P:
        for k, line in enumerate(p.lines):
            Q = np.asarray(line, float)
            if len(Q) < 3:
                continue
            d = _arclen(Q)
            if d[-1] <= 0:
                continue
            a, b = Q[1:-1] - Q[:-2], Q[2:] - Q[1:-1]
            na, nb = np.linalg.norm(a, axis=1), np.linalg.norm(b, axis=1)
            ok = (na > 1e-9) & (nb > 1e-9)
            cos = np.where(ok, (a * b).sum(1) / np.maximum(na * nb, 1e-12), 1.0)
            for i in np.nonzero(cos < np.cos(np.radians(25)))[0]:
                p.breaks[k].add(round(float(d[i + 1] / d[-1]), 6))
    # 2. a seam may cover several sub-intervals of a line once other seams add breaks; give each seam one count
    seam_n = []
    report = []
    for s in seams:
        La = abs(s["a1"] - s["a0"]) * P[s["a"]].line_len(s["la"])
        Lb = abs(s["b1"] - s["b0"]) * P[s["b"]].line_len(s["lb"])
        seam_n.append(max(1, int(round(max(La, Lb) / h))))
        report.append(dict(a=P[s["a"]].name, b=P[s["b"]].name, La_mm=round(La * 1000, 1), Lb_mm=round(Lb * 1000, 1),
                           kind=s.get("kind")))
    # 3. sample each line: between consecutive breaks, uniform in arc length. Points at fraction f stored by key.
    samples = []  # per piece: list of (line, frac) for boundary vertices in order
    for p in P:
        seq = []
        for k, line in enumerate(p.lines):
            d = _arclen(line)
            L = d[-1]
            br = sorted(p.breaks[k])
            for i in range(len(br) - 1):
                f0, f1 = br[i], br[i + 1]
                if f1 - f0 < 1e-6:
                    continue
                n = max(1, int(round((f1 - f0) * L / h)))
                # a seam covering this interval sets the density so both sides have the same spacing in parameter
                for j, s in enumerate(seams):
                    for (pp, ll, a0, a1, other) in ((s["a"], s["la"], s["a0"], s["a1"], "b"), (s["b"], s["lb"], s["b0"], s["b1"], "a")):
                        lo, hi = min(a0, a1), max(a0, a1)
                        if pp == p.idx and ll == k and lo - 1e-6 <= f0 and f1 <= hi + 1e-6 and hi - lo > 1e-9:
                            n = max(1, int(round(seam_n[j] * (f1 - f0) / (hi - lo))))
                for t in np.linspace(f0, f1, n + 1)[:-1]:
                    seq.append((k, float(t)))
        samples.append(seq)
    # make the counts symmetric: both sides of a seam must have equal vertex counts over the seam span.
    # (Sub-interval counts are proportional to the parameter span, so they match when both sides share break structure;
    # otherwise we fall back to param-nearest pairing and report the mismatch.)
    inside, tie_ids = {}, []  # piece -> points that must be vertices; per tie (edge vertex ids, first point, count)
    for s in ties:
        pa, line = P[s["a"]], np.asarray(s["pts"], float) / 1000.0
        ids = _span(dict(seq=samples[s["a"]], piece=pa), s["la"], s["a0"], s["a1"])
        f = np.array([samples[s["a"]][i][1] if samples[s["a"]][i][0] == s["la"] else 1.0 for i in ids])
        f = (f - s["a0"]) / (s["a1"] - s["a0"])
        d = _arclen(line)
        Q = inside.setdefault(s["b"], [])
        tie_ids.append((ids, len(Q), len(ids)))
        Q += list(_interp(line, d, f * d[-1]))
    lined = {p.idx: [np.asarray(l, float) / 1000.0 for l in p.spec["inner_lines"]] for p in P if p.spec.get("inner_lines")}
    meshes, offset = [], 0
    for p, seq in zip(P, samples):
        B = []
        for k, t in seq:
            d = _arclen(p.lines[k])
            B.append(_interp(p.lines[k], d, np.array([t * d[-1]]))[0])
        B = np.array(B)
        nb = len(B)
        segs = np.c_[np.arange(nb), (np.arange(nb) + 1) % nb]
        area = (h ** 2) * 0.5
        if p.idx in lined:
            inside.setdefault(p.idx, []).extend(_line_points(lined[p.idx], B, inside.get(p.idx, []), h))
        V, F = mesh_ring(B, h, inside.get(p.idx))
        # orient triangles CCW in uv
        a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
        cr = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        F[cr < 0] = F[cr < 0][:, ::-1]
        meshes.append(dict(name=p.name, piece=p, uv=V, tris=F, nb=nb, seq=seq, offset=offset))
        offset += len(V)
    # 4. seam vertex pairs
    pairs, stats = [], []
    for j, s in enumerate(seams):
        A, Bm = meshes[s["a"]], meshes[s["b"]]
        ia = _span(A, s["la"], s["a0"], s["a1"])
        ib = _span(Bm, s["lb"], s["b0"], s["b1"])
        ta = np.linspace(0, 1, len(ia)) if len(ia) > 1 else np.zeros(1)
        tb = np.linspace(0, 1, len(ib)) if len(ib) > 1 else np.zeros(1)
        if len(ia) == len(ib):
            pr = list(zip(ia, ib))
        else:  # pair each vertex of the denser side to the nearest param on the other
            big, small, tbig, tsmall, flip = (ia, ib, ta, tb, False) if len(ia) >= len(ib) else (ib, ia, tb, ta, True)
            pr = []
            for v, t in zip(big, tbig):
                w = small[int(np.argmin(np.abs(tsmall - t)))]
                pr.append((w, v) if flip else (v, w))
        pairs += [(A["offset"] + x, Bm["offset"] + y) for x, y in pr]
        stats.append(dict(report[j], na=len(ia), nb=len(ib)))
    for s, (ids, k, n) in zip(ties, tie_ids):
        A, Bm = meshes[s["a"]], meshes[s["b"]]
        Q = np.array(inside[s["b"]][k:k + n])
        D = np.linalg.norm(Bm["uv"][None] - Q[:, None], axis=2)
        if D.min(1).max() > 1e-9:
            raise ValueError(f"tie line on {Bm['name']} is not inside the piece")
        pairs += [(A["offset"] + x, Bm["offset"] + int(y)) for x, y in zip(ids, D.argmin(1))]
        line = np.asarray(s["pts"], float)
        stats.append(dict(a=A["name"], b=Bm["name"], La_mm=round(abs(s["a1"] - s["a0"]) * P[s["a"]].line_len(s["la"]) * 1000, 1),
                          Lb_mm=round(float(_arclen(line)[-1]), 1), kind="tie", na=n, nb=n))
    return dict(meshes=meshes, pairs=np.array(pairs, int), seam_report=stats)


def _line_points(lines, B, taken, h):
    """points every h along lines inside the outline B, clear of the outline and of points already asked for"""
    import shapely
    from scipy.spatial import cKDTree
    out = []
    for L in lines:
        d = _arclen(L)
        out.append(_interp(L, d, np.linspace(0, d[-1], max(1, int(round(d[-1] / h))) + 1)))
    Q = np.vstack(out); poly = shapely.Polygon(B)
    Q = Q[shapely.contains_xy(poly, Q[:, 0], Q[:, 1]) & (shapely.distance(poly.exterior, shapely.points(Q)) > 0.5 * h)]
    if len(taken) and len(Q):
        Q = Q[cKDTree(np.asarray(taken)).query(Q)[0] > 0.5 * h]
    return list(Q)


def _span(M, line, f0, f1):
    """Boundary vertex indices (local) on `line` from fraction f0 to f1, in that direction, endpoints included."""
    seq = M["seq"]
    lo, hi = min(f0, f1), max(f0, f1)
    ids = [i for i, (k, t) in enumerate(seq) if k == line and lo - 1e-6 <= t <= hi + 1e-6]
    # endpoint f=1.0 of this line is the first vertex of the next line
    if hi >= 1 - 1e-6:
        nxt = [i for i, (k, t) in enumerate(seq) if k == (line + 1) % len(M["piece"].lines) and t < 1e-6]
        ids += nxt
    ids.sort(key=lambda i: seq[i][1] if seq[i][0] == line else 1.0)
    if f0 > f1:
        ids = ids[::-1]
    return ids


def adopt(G, state):
    """Give built meshes the inner points a saved drape had (garment_state.npz). A mesher on another machine can place a few
    inner points differently, and then the drape has no home; the outlines must agree, or it is another pattern."""
    uv, tris, piece = np.asarray(state["uv"]), np.asarray(state["tris"]), np.asarray(state["piece"])
    off, new = 0, []
    for i, M in enumerate(G["meshes"]):
        n = int((piece == i).sum())
        q = uv[off:off + n]
        if n < M["nb"] or not (piece[off:off + n] == i).all() or np.abs(q[:M["nb"]] - M["uv"][:M["nb"]]).max() > 1e-5:
            raise ValueError(f"the saved drape was made from another pattern or mesh size: the outline of {M['name']} differs")
        t = tris[piece[tris[:, 0]] == i]
        new.append(dict(uv=q, tris=t - off, offset=off))
        off += n
    if off != len(uv):
        raise ValueError("the saved drape has more pieces than this job")
    for M, d in zip(G["meshes"], new):
        M.update(d)
    G["pairs"] = np.asarray(state["pairs"])
    return G
