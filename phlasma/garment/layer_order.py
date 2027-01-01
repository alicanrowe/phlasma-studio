"""Keep overlapping pieces in their order: an over front on top of an under front, a pocket on top of the panel it is sewn to.

The cloth's own collision is between vertices only (4 mm reach on an 8-12 mm mesh), so two sheets can pass through each
other while the seams close and then stay swapped. Here the order is stated, not discovered. Each vertex of a lower piece
is matched once, in the closed flat layout, to the triangle of the higher piece that covers it there; in every iteration
the vertex is kept at least `gap` below that triangle (one-sided, mass-weighted position projection, as a contact in
Mueller et al. 2007, Position Based Dynamics). The pairs are fixed, so it only suits sheets that do not slide far over each other.

Layout: pattern x runs round the body from centre back, so left and right pieces share one strip of length 2 * 0.57 m;
a piece with a `fold` is mirrored across its roll line first, as place.py does.
"""
import numpy as np
import warp as wp

GIRTH = 1.14   # m, twice the half girth place.py wraps a body piece over


@wp.func
def _gap(x: wp.array(dtype=wp.vec3), i: int, f: wp.vec3i, c: wp.vec3, sgn: float):
    """(outward normal, how far vertex i lies below the triangle) packed as a vec4."""
    p0, p1, p2 = x[f[0]], x[f[1]], x[f[2]]
    n = wp.normalize(wp.cross(p1 - p0, p2 - p0)) * sgn
    return wp.vec4(n[0], n[1], n[2], wp.dot(p0 * c[0] + p1 * c[1] + p2 * c[2] - x[i], n))


@wp.kernel
def k_count(x: wp.array(dtype=wp.vec3), v: wp.array(dtype=int), t: wp.array(dtype=wp.vec3i), b: wp.array(dtype=wp.vec3),
            sgn: wp.array(dtype=float), gap: float, cnt: wp.array(dtype=float)):
    k = wp.tid()
    if _gap(x, v[k], t[k], b[k], sgn[k])[3] >= gap:
        return
    wp.atomic_add(cnt, v[k], 1.0)
    for j in range(3):
        wp.atomic_add(cnt, t[k][j], 1.0)


@wp.kernel
def k_order(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), v: wp.array(dtype=int), t: wp.array(dtype=wp.vec3i),
            b: wp.array(dtype=wp.vec3), sgn: wp.array(dtype=float), gap: float, cnt: wp.array(dtype=float), dx: wp.array(dtype=wp.vec3)):
    k = wp.tid()
    i, f, c = v[k], t[k], b[k]
    g = _gap(x, i, f, c, sgn[k])
    if g[3] >= gap:
        return
    s = w[i] + w[f[0]] * c[0] * c[0] + w[f[1]] * c[1] * c[1] + w[f[2]] * c[2] * c[2]
    if s <= 0.0:
        return
    m = (gap - g[3]) / (s * wp.max(wp.max(cnt[i], cnt[f[0]]), wp.max(cnt[f[1]], cnt[f[2]])))
    n = wp.vec3(g[0], g[1], g[2])
    wp.atomic_add(dx, i, -n * (m * w[i]))
    for j in range(3):
        wp.atomic_add(dx, f[j], n * (m * w[f[j]] * c[j]))


@wp.kernel
def k_move(x: wp.array(dtype=wp.vec3), dx: wp.array(dtype=wp.vec3), cnt: wp.array(dtype=float)):
    i = wp.tid()
    x[i] = x[i] + dx[i]
    dx[i] = wp.vec3(0.0, 0.0, 0.0)
    cnt[i] = 0.0


def push(c, n, v, t, b, s, gap):
    """One pass over n vertex-triangle pairs. Both sides of a pair take the same share, so a push never moves the garment as a
    whole. (Averaging each vertex over its own count instead, as sim_xpbd.k_apply does, slowly turned a test coat round the body.)"""
    wp.launch(k_count, n, [c.x, v, t, b, s, gap, c.cnt], device=c.dev)
    wp.launch(k_order, n, [c.x, c.w, v, t, b, s, gap, c.cnt, c.dx], device=c.dev)
    wp.launch(k_move, c.n, [c.x, c.dx, c.cnt], device=c.dev)


def layout(M):
    """Flat layout coordinates (m) of a mesh's vertices: folded, and on the shared strip."""
    uv, fold = np.array(M["uv"], float), M["piece"].spec.get("fold")
    if fold:
        p0, p1 = (np.asarray(q, float) / 1000.0 for q in fold)
        u = (p1 - p0) / np.linalg.norm(p1 - p0)
        n = np.array([-u[1], u[0]])
        uv = uv - 2.0 * ((uv - p0) @ n)[:, None] * n
    if M["piece"].spec.get("side") == "R":
        uv[:, 0] += GIRTH
    return uv


def cover(P, V, F):
    """For each point: the triangle of (V, F) that holds it (-1 if none) and its barycentric weights."""
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    den = (B[:, 0] - A[:, 0]) * (C[:, 1] - A[:, 1]) - (C[:, 0] - A[:, 0]) * (B[:, 1] - A[:, 1])
    den = np.where(np.abs(den) < 1e-14, np.inf, den)
    d = P[:, None] - A[None]
    u = (d[..., 0] * (C - A)[:, 1] - (C - A)[:, 0] * d[..., 1]) / den
    v = ((B - A)[:, 0] * d[..., 1] - d[..., 0] * (B - A)[:, 1]) / den
    low = np.minimum(np.minimum(u, v), 1 - u - v)
    k = low.argmax(1)
    r = np.arange(len(P))
    return np.where(low[r, k] >= -1e-6, k, -1), np.c_[1 - u[r, k] - v[r, k], u[r, k], v[r, k]]


class LayerOrder:
    """orders: lists of piece names, lowest first. X: placed start positions; they decide which side of a piece is out.
    both: also keep each vertex of the higher piece above the lower one (job sim key `order_both`). Off by default: on a fine coat
    run it bent the zips of the covered front up to 27 mm out of line, against 3 to 7 mm in the runs without it (1 Jan 2027)."""

    fixed = True  # the pairs never change: Cloth.step may record project() in a graph

    def __init__(self, cl, meshes, orders, X, gap=0.002, both=False):
        ix = {M["name"]: M for M in meshes}
        root = cl.root.numpy()
        v, t, b, s = [], [], [], []
        for names in orders:
            miss = [n for n in names if n not in ix]
            if miss:
                raise ValueError(f"order names pieces that are not in the job: {miss}")
            for i, lo in enumerate(names):
                for hi in names[i + 1:]:
                    L, H = ix[lo], ix[hi]
                    T = H["tris"] + H["offset"]
                    k, c = cover(layout(L), layout(H), H["tris"])
                    N = np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]])
                    mid = X[T].mean(1)
                    out = 1.0 if (N[:, :2] * mid[:, :2]).sum() > 0 else -1.0     # away from the body's upright axis
                    for q in np.flatnonzero(k >= 0):
                        p = L["offset"] + q
                        if root[p] not in root[T[k[q]]]:                         # not where the two are sewn together
                            v.append(p), t.append(T[k[q]]), b.append(c[q]), s.append(out)
                    if not both:
                        continue
                    U = L["tris"] + L["offset"]                                  # and the other way: no vertex of the upper piece below the lower one
                    k, c = cover(layout(H), layout(L), L["tris"])
                    N = np.cross(X[U[:, 1]] - X[U[:, 0]], X[U[:, 2]] - X[U[:, 0]])
                    out = 1.0 if (N[:, :2] * X[U].mean(1)[:, :2]).sum() > 0 else -1.0
                    for q in np.flatnonzero(k >= 0):
                        p = H["offset"] + q
                        if root[p] not in root[U[k[q]]]:
                            v.append(p), t.append(U[k[q]]), b.append(c[q]), s.append(-out)
        self.cl, self.n, self.gap = cl, len(v), float(gap)
        if self.n:
            self.v, self.t = wp.array(np.array(v, np.int32), dtype=int, device=cl.dev), wp.array(np.array(t, np.int32), dtype=wp.vec3i, device=cl.dev)
            self.b, self.s = wp.array(np.array(b, np.float32), dtype=wp.vec3, device=cl.dev), wp.array(np.array(s, np.float32), dtype=float, device=cl.dev)

    def project(self):
        if self.n:
            push(self.cl, self.n, self.v, self.t, self.b, self.s, self.gap)

    def wrong_side(self):
        """Share of the matched vertices that now lie above the piece that should cover them."""
        if not self.n:
            return 0.0
        X = self.cl.positions()
        t, b, s = self.t.numpy(), self.b.numpy(), self.s.numpy()
        n = np.cross(X[t[:, 1]] - X[t[:, 0]], X[t[:, 2]] - X[t[:, 0]]) * s[:, None]
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
        return float((((X[t] * b[..., None]).sum(1) - X[self.v.numpy()]) * n).sum(1).__lt__(0).mean())
