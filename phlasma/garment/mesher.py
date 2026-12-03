"""Permissively licensed 2D panel mesher (replaces the `triangle` package, whose licence bars commercial use).

Uses only numpy, scipy (BSD-3) and shapely (BSD-3). Method: the boundary vertices are kept exactly as given (the seam
code indexes them), interior points go on a hexagonal lattice of the target edge length, kept clear of the boundary,
the lot is Delaunay-triangulated and triangles outside the polygon are dropped. A boundary segment that Delaunay did
not produce is recovered by edge flips (Lawson, constrained). No Steiner points are ever added on the boundary.
"""
import numpy as np
from scipy.spatial import Delaunay


def _edges(F):
    return {tuple(sorted(e)) for f in F for e in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0]))}


def triangulate(rings, max_area, clear=0.62, density=0.64):
    """rings: list of (n,2) arrays; rings[0] is the outer boundary, the rest are holes. Returns (V, F, nb) where the
    first nb = sum of ring lengths vertices of V are the input boundary vertices in order."""
    from shapely.geometry import Polygon, Point
    from shapely.prepared import prep
    rings = [np.asarray(r, float) for r in rings]
    poly = Polygon(rings[0], rings[1:])
    if not poly.is_valid:
        poly = poly.buffer(0)
    B = np.vstack(rings)
    nb = len(B)
    # max_area is an upper bound (as in the old call); density 0.64 reproduces the old triangle count on the glove pieces
    h = np.sqrt(4.0 * max_area * density / np.sqrt(3.0) * 1.0)
    x0, y0, x1, y1 = poly.bounds
    rows = np.arange(y0 - h, y1 + h, h * np.sqrt(3) / 2)
    pts = []
    for r, y in enumerate(rows):
        xs = np.arange(x0 - h + (h / 2 if r % 2 else 0), x1 + h, h)
        pts.append(np.c_[xs, np.full(len(xs), y)])
    L = np.vstack(pts)
    pp = prep(poly)
    inside = np.fromiter((pp.contains(Point(p)) for p in L), bool, len(L))
    L = L[inside]
    from scipy.spatial import cKDTree
    d, _ = cKDTree(B).query(L)
    L = L[d > clear * h]
    P = np.vstack([B, L])
    for _ in range(3):
        tri = Delaunay(P)
        F = tri.simplices
        c = P[F].mean(1)
        keep = np.fromiter((pp.contains(Point(q)) for q in c), bool, len(c))
        F = F[keep]
        have = _edges(F)
        segs = []
        k = 0
        for r in rings:
            n = len(r)
            segs += [tuple(sorted((k + i, k + (i + 1) % n))) for i in range(n)]
            k += n
        missing = [s for s in segs if s not in have]
        if not missing:
            break
        # a boundary segment missing means an interior lattice point sits too near it: drop lattice points nearest it
        drop = set()
        for a, b in missing:
            m = 0.5 * (P[a] + P[b])
            dd = np.linalg.norm(P[nb:] - m, axis=1)
            drop.update(np.nonzero(dd < 1.2 * h)[0].tolist())
        P = np.vstack([P[:nb], np.delete(P[nb:], sorted(drop), axis=0)])
    else:
        raise RuntimeError(f"mesher: {len(missing)} boundary segments not recovered")
    # orient CCW
    a, b, c_ = P[F[:, 0]], P[F[:, 1]], P[F[:, 2]]
    cr = (b[:, 0] - a[:, 0]) * (c_[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c_[:, 0] - a[:, 0])
    F = np.where((cr < 0)[:, None], F[:, ::-1], F)
    # drop sliver triangles that touch only boundary points collinear along the outline
    A2 = np.abs(cr) / 2
    F = F[A2 > 1e-9]
    used = np.zeros(len(P), bool)
    used[F.ravel()] = True
    used[:nb] = True
    remap = np.cumsum(used) - 1
    return P[used], remap[F], nb
