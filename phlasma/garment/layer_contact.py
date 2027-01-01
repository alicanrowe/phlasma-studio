"""One-sided contact between named pieces, found again as they move: a turned-down collar leaf on top of the fronts.

layer_order.py matches pieces once in the flat layout, which suits sheets that lie still on each other. A collar leaf is
placed round the neck and then swings down onto the fronts, so there is no flat match. Here every vertex of a lower piece
shoots a line along the body's outward normal (Moeller and Trumbore 1997) at the upper pieces; where it meets a
triangle the vertex is kept `gap` below it by the same position projection as layer_order.k_order. The pairs are found
again every `every` projections. A line has both directions, so a leaf that has already sunk in is brought out again.

Job key: cover = [{"over": [names], "under": [names], "gap": 0.003, "reach": 0.06}]
"""
import numpy as np
import warp as wp

from .layer_order import k_order


def shoot(P, N, A, B, C, reach, chunk=256):
    """_shoot, `chunk` lines at a time: every line is tried on every triangle, which for a fine mesh would not fit in memory at once."""
    return tuple(np.concatenate(q) for q in zip(*(_shoot(P[i:i + chunk], N[i:i + chunk], A, B, C, reach) for i in range(0, max(len(P), 1), chunk))))


def _shoot(P, N, A, B, C, reach):
    """For each line P + s N, |s| <= reach: the outermost triangle it meets (-1 if none) and the barycentric weights."""
    e1, e2 = B - A, C - A
    h = np.cross(N[:, None], e2[None])
    det = (e1[None] * h).sum(2)
    ok = np.abs(det) > 1e-12
    inv = 1.0 / np.where(ok, det, 1.0)
    s = P[:, None] - A[None]
    u = (s * h).sum(2) * inv
    q = np.cross(s, e1[None])
    v = (N[:, None] * q).sum(2) * inv
    t = (e2[None] * q).sum(2) * inv
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (np.abs(t) <= reach)
    t = np.where(hit, t, -np.inf)
    k, r = t.argmax(1), np.arange(len(P))
    return np.where(hit[r, k], k, -1), np.c_[1 - u[r, k] - v[r, k], u[r, k], v[r, k]], t[r, k]


class LayerContact:
    def __init__(self, cl, meshes, rules, every=160, inner=None):
        ix = {M["name"]: M for M in meshes}
        miss = [n for r in rules for n in (*r["over"], *r["under"]) if n not in ix]
        if miss:
            raise ValueError(f"cover names pieces that are not in the job: {miss}")
        self.cl, self.every, self.inner, self.calls, self.n = cl, int(every), inner, 0, 0
        self.root = cl.root.numpy()
        self.rules = [(np.concatenate([ix[n]["offset"] + np.arange(len(ix[n]["uv"])) for n in r["under"]]),
                       np.vstack([ix[n]["tris"] + ix[n]["offset"] for n in r["over"]]), float(r.get("gap", 0.003)), float(r.get("reach", 0.06)))
                      for r in rules]
        self.sets = []

    def _normals(self, P):
        """Outward body normal at the nearest body vertex, averaged over its neighbours."""
        from scipy.spatial import cKDTree
        V, F = self.cl.mesh.points.numpy(), self.cl.mesh.indices.numpy().reshape(-1, 3)
        fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        vn = np.zeros_like(V)
        for k in range(3):
            np.add.at(vn, F[:, k], fn)
        near = cKDTree(V).query(P, k=12)[1]
        n = vn[near].sum(1)
        return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)

    def match(self):
        X = self.cl.positions().astype(float)
        self.sets, self.n, self.depth = [], 0, []
        for low, T, gap, reach in self.rules:
            A, B, C = X[T[:, 0]], X[T[:, 1]], X[T[:, 2]]
            lo, hi = X[T].min((0, 1)) - reach, X[T].max((0, 1)) + reach
            v = low[((X[low] > lo) & (X[low] < hi)).all(1)]
            if not len(v):
                continue
            N = self._normals(X[v])
            k, b, t = shoot(X[v], N, A, B, C, reach)
            m = (k >= 0) & ~(self.root[T[k]] == self.root[v][:, None]).any(1)
            v, k, b, N, t = v[m], k[m], b[m], N[m], t[m]
            if not len(v):
                continue
            n = np.cross(B[k] - A[k], C[k] - A[k])
            s = np.where((n * N).sum(1) > 0, 1.0, -1.0)
            d = self.cl.dev
            self.sets.append((len(v), wp.array(v.astype(np.int32), dtype=int, device=d), wp.array(T[k].astype(np.int32), dtype=wp.vec3i, device=d),
                              wp.array(b.astype(np.float32), dtype=wp.vec3, device=d), wp.array(s.astype(np.float32), dtype=float, device=d), gap))
            self.n += len(v)
            self.depth.append(t)

    def project(self):
        from .sim_xpbd import k_apply
        if self.inner is not None:
            self.inner.project()
        if self.calls % self.every == 0:
            self.match()
        self.calls += 1
        c = self.cl
        for n, v, t, b, s, gap in self.sets:
            wp.launch(k_order, n, [c.x, c.w, v, t, b, s, gap, c.dx, c.cnt], device=c.dev)
            wp.launch(k_apply, c.n, [c.x, c.dx, c.cnt, 1.0], device=c.dev)

    def wrong_side(self):
        """Share of covered vertices now above the piece that should lie on them (the larger of this and the inner order's)."""
        self.match()
        t = np.concatenate(self.depth) if self.depth else np.zeros(0)
        w = float((t < 0).mean()) if len(t) else 0.0
        return max(w, self.inner.wrong_side()) if self.inner is not None else w
