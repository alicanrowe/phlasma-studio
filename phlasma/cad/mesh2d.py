"""2D triangle mesher for the plate solver, built only on scipy + shapely (BSD) so the judge carries no
non-commercial dependency. (Shewchuk's Triangle, which the `triangle` package wraps, may not be sold in a product
without his permission, so the evidence path does not use it.)

mesh_polygon(poly, h) -> (vertices (n, 2), triangles (m, 3)). Boundary rings are sampled every ~h, the inside is filled
with a hexagonal point lattice that keeps 0.6 h clear of the boundary, the Delaunay triangulation is taken and every
triangle whose centroid is outside the polygon (or that is a sliver) is dropped. The result is checked: the triangle
areas must add up to the polygon area within 0.5 %, otherwise ValueError (a boundary edge was not respected).
"""
import numpy as np
from scipy.spatial import Delaunay
from shapely.geometry import Point
import shapely


def _ring_points(ring, h):
    pts = np.asarray(ring.coords)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    out = []
    for i in range(len(pts) - 1):  # keep every corner exactly, subdivide each side
        L = d[i + 1] - d[i]
        k = max(1, int(round(L / h)))
        for j in range(k):
            out.append(pts[i] + (pts[i + 1] - pts[i]) * (j / k))
    return np.array(out)


def mesh_polygon(poly, h, min_angle_deg=12.0):
    rings = [poly.exterior] + list(poly.interiors)
    B = np.vstack([_ring_points(r, h) for r in rings])
    x0, y0, x1, y1 = poly.bounds
    dy = h * np.sqrt(3) / 2
    xs = np.arange(x0 - h, x1 + h, h)
    ys = np.arange(y0 - h, y1 + h, dy)
    G = np.array([(x + (h / 2 if i % 2 else 0.0), y) for i, y in enumerate(ys) for x in xs])
    inner = poly.buffer(-0.6 * h)
    if not inner.is_empty:
        keep = shapely.contains_xy(inner, G[:, 0], G[:, 1])
        G = G[keep]
    else:
        G = G[:0]
    P = np.vstack([B, G])
    P = np.unique(np.round(P, 9), axis=0)
    T = Delaunay(P).simplices
    c = P[T].mean(axis=1)
    T = T[shapely.contains_xy(poly.buffer(1e-9 * max(1.0, h)), c[:, 0], c[:, 1])]
    a, b, cc = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    ab, bc, ca = b - a, cc - b, a - cc
    area2 = np.abs(ab[:, 0] * (-ca[:, 1]) - ab[:, 1] * (-ca[:, 0]))
    l = np.stack([np.linalg.norm(ab, axis=1), np.linalg.norm(bc, axis=1), np.linalg.norm(ca, axis=1)], axis=1)
    # smallest angle from the law of cosines
    cosm = np.stack([(l[:, 0] ** 2 + l[:, 2] ** 2 - l[:, 1] ** 2) / (2 * l[:, 0] * l[:, 2] + 1e-30),
                     (l[:, 0] ** 2 + l[:, 1] ** 2 - l[:, 2] ** 2) / (2 * l[:, 0] * l[:, 1] + 1e-30),
                     (l[:, 1] ** 2 + l[:, 2] ** 2 - l[:, 0] ** 2) / (2 * l[:, 1] * l[:, 2] + 1e-30)], axis=1)
    ang = np.degrees(np.arccos(np.clip(cosm, -1, 1))).min(axis=1)
    good = (area2 > 1e-12) & (ang >= 1.0)
    T = T[good]
    a, b, cc = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    area = 0.5 * np.abs((b[:, 0] - a[:, 0]) * (cc[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (cc[:, 0] - a[:, 0]))
    if abs(area.sum() - poly.area) > 0.005 * poly.area:
        raise ValueError(f"mesh covers {area.sum():.3f} of {poly.area:.3f} mm2: boundary not respected (h={h} too coarse for this outline)")
    used = np.unique(T)
    remap = -np.ones(len(P), dtype=int)
    remap[used] = np.arange(len(used))
    return P[used], remap[T]


def _with_edges(P, T, want, rounds=200):
    """Force edges into a triangulation by swapping the diagonals that cross them (Sloan 1993, A fast algorithm for generating constrained
    Delaunay triangulations). Delaunay drops a boundary edge when some point comes too close to it; the edge can nearly always be put back."""
    T = np.array(T)
    side = lambda a, b, c: (P[b, 0] - P[a, 0]) * (P[c, 1] - P[a, 1]) - (P[b, 1] - P[a, 1]) * (P[c, 0] - P[a, 0])  # noqa: E731
    crosses = lambda a, b, c, d: len({a, b, c, d}) == 4 and side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0  # noqa: E731
    at = {}
    for k, t in enumerate(T.tolist()):
        for e in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            at.setdefault(frozenset(e), set()).add(k)
    for a, b in want:
        if a == b or frozenset((a, b)) in at:
            continue
        mid, r = (P[a] + P[b]) / 2, np.linalg.norm(P[a] - P[b])
        near = np.flatnonzero((np.abs(P[T] - mid).max(2) < 6 * r).any(1))
        todo = list({frozenset(e) for k in near for t in (T[k].tolist(),) for e in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])) if crosses(a, b, *e)})
        for _ in range(rounds):
            if not todo:
                break
            e = todo.pop(0)
            k = sorted(at.get(e, ()))
            if len(k) != 2:
                continue
            c, d = e
            p, q = (next(v for v in T[i].tolist() if v not in e) for i in k)
            if not crosses(p, q, c, d):                     # the two triangles do not make a convex quad yet: come back to it
                todo.append(e)
                continue
            for i in k:
                t = T[i].tolist()
                for g in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                    at[frozenset(g)].discard(i)
                    if not at[frozenset(g)]:
                        del at[frozenset(g)]
            T[k[0]], T[k[1]] = ((p, c, q), (p, q, d)) if side(p, c, q) > 0 else ((p, q, c), (p, d, q))
            for i in k:
                t = T[i].tolist()
                for g in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                    at.setdefault(frozenset(g), set()).add(i)
            if crosses(a, b, p, q):
                todo.append(frozenset((p, q)))
    return T


def mesh_ring(B, h, extra=None):
    """Mesh the polygon whose boundary is the closed point list B exactly as given. Returns (V, F) with V[:len(B)] == B in the
    same order (no points are added on the boundary), interior points on a hex lattice 0.6 h clear of it. Raises ValueError
    if a boundary edge is not an edge of the triangulation (the outline is too jagged for h).
    `extra`: points strictly inside that must be vertices; the lattice keeps 0.6 h clear of them too."""
    from shapely.geometry import Polygon
    B = np.asarray(B, float)
    nb = len(B)
    poly = Polygon(B)
    if not poly.is_valid:
        poly = poly.buffer(0)
    x0, y0, x1, y1 = poly.bounds
    dy = h * np.sqrt(3) / 2
    xs = np.arange(x0, x1 + h, h)
    ys = np.arange(y0, y1 + dy, dy)
    G = np.array([(x + (h / 2 if i % 2 else 0.0), y) for i, y in enumerate(ys) for x in xs])
    inner = poly.buffer(-0.6 * h)
    G = G[shapely.contains_xy(inner, G[:, 0], G[:, 1])] if not inner.is_empty else G[:0]
    if extra is not None and len(extra):
        from scipy.spatial import cKDTree
        extra = np.asarray(extra, float)
        if len(G):
            G = G[cKDTree(extra).query(G)[0] > 0.6 * h]
        G = np.vstack([extra, G])
    P = np.vstack([B, G])
    T = _with_edges(P, Delaunay(P).simplices, [(i, (i + 1) % nb) for i in range(nb)])
    c = P[T].mean(axis=1)
    T = T[shapely.contains_xy(poly.buffer(1e-9 * max(1.0, h)), c[:, 0], c[:, 1])]
    a, b, cc = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    area = 0.5 * np.abs((b[:, 0] - a[:, 0]) * (cc[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (cc[:, 0] - a[:, 0]))
    T = T[area > 1e-12]
    edges = {tuple(sorted(e)) for t in T for e in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0]))}
    miss = [i for i in range(nb) if tuple(sorted((i, (i + 1) % nb))) not in edges and np.linalg.norm(B[i] - B[(i + 1) % nb]) > 1e-12]
    if miss:
        raise ValueError(f"{len(miss)} boundary edges are not in the mesh (first at vertex {miss[0]}); outline too jagged for h={h}")
    tri_area = 0.5 * np.abs((P[T[:, 1], 0] - P[T[:, 0], 0]) * (P[T[:, 2], 1] - P[T[:, 0], 1]) - (P[T[:, 1], 1] - P[T[:, 0], 1]) * (P[T[:, 2], 0] - P[T[:, 0], 0]))
    if abs(tri_area.sum() - poly.area) > 0.005 * poly.area:
        raise ValueError(f"mesh covers {tri_area.sum():.3f} of {poly.area:.3f}")
    used = np.union1d(np.unique(T), np.arange(nb))
    remap = -np.ones(len(P), dtype=int)
    remap[used] = np.arange(len(used))
    return P[used], remap[T]
