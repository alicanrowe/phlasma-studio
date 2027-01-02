"""Hold the layer order a garment starts in: for jobs whose pieces carry a 3D `start` shape (place.from_map).

layer_order.py matches pieces in a shared flat layout and layer_contact.py takes lists of names. A start shape already says
which sheet lies outside which, for every point, also where one piece covers itself (a lapel on its own front, a collar leaf
on its own inner half). So the order is read off the start: every vertex looks along the body's outward normal and back,
up to `reach`, and each other sheet it meets is kept on that side of it, at least min(gap, starting distance) away, by the
same position projection as layer_order.push. Lines are shot at the fine start meshes, not at the coarse cloth, whose
facets can already cut each other where layers lie a few mm apart. The pairs are fixed: for layers that are sewn, tied or
pressed together, not for sheets that travel.

Job key: hold_order = true or {"reach": 0.02, "gap": 0.0013} (m). Pieces without `start` are left out.
"""
import numpy as np

from .layer_order import cover, push
from .place import from_map


def _frames(V, F):
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-15)


def outward(P, V, F, k=12):
    """unit outward normal of the body (V, F) near points P, averaged over the k nearest body vertices"""
    from scipy.spatial import cKDTree
    f = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    vn = np.stack([np.bincount(F.ravel(), f[:, a].repeat(3), len(V)) for a in range(3)], 1)
    vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-15)
    n = vn[cKDTree(V).query(P, k=k)[1]].sum(1)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def _near(P, C, r):
    """index pairs (point, triangle) with centre C within r (scalar or per triangle size class) of P"""
    from scipy.spatial import cKDTree
    L = cKDTree(C).query_ball_point(P, r)
    n = np.fromiter((len(q) for q in L), int, len(L))
    return np.repeat(np.arange(len(P)), n), (np.concatenate([np.asarray(q, int) for q in L if q]) if n.sum() else np.zeros(0, int))


def line_hits(P, N, V, F, reach):
    """every triangle met by the lines P + t N, |t| <= reach: (point, triangle, t, barycentric (m, 3))"""
    A, e1, e2 = V[F[:, 0]], V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]
    C = V[F].mean(1); R = np.linalg.norm(V[F] - C[:, None], axis=2).max(1)
    out = []
    for lo, hi in ((0, np.median(R) * 1.5), (np.median(R) * 1.5, np.inf)):          # small and large triangles apart, or the search balloons
        sel = np.flatnonzero((R > lo) & (R <= hi))
        if not len(sel):
            continue
        i, j = _near(P, C[sel], reach + R[sel].max()); j = sel[j]
        h = np.cross(N[i], e2[j]); det = (e1[j] * h).sum(1)
        ok = np.abs(det) > 1e-15
        i, j, h, det = i[ok], j[ok], h[ok], det[ok]
        s = P[i] - A[j]; u = (s * h).sum(1) / det
        q = np.cross(s, e1[j]); v = (N[i] * q).sum(1) / det; t = (e2[j] * q).sum(1) / det
        m = (u >= 0) & (v >= 0) & (u + v <= 1) & (np.abs(t) <= reach)
        out.append((i[m], j[m], t[m], np.c_[1 - u - v, u, v][m]))
    return tuple(np.concatenate(q) for q in zip(*out)) if out else (np.zeros(0, int), np.zeros(0, int), np.zeros(0), np.zeros((0, 3)))


class StartOrder:
    def __init__(self, cl, meshes, X, bV, bF, reach=0.02, gap=0.0013, inner=None):
        import warp as wp
        self.cl, self.inner = cl, inner
        root = cl.root.numpy()
        use = [M for M in meshes if M["piece"].spec.get("start")]
        V, F, uvf, pf, k = [], [], [], [], 0
        for a, M in enumerate(use):
            s = M["piece"].spec["start"]
            V.append(np.asarray(s["xyz"], float) / 1000); F.append(np.asarray(s["tris"], int) + k); uvf.append(np.asarray(s["uv"], float) / 1000)
            pf.append(np.full(len(F[-1]), a)); k += len(V[-1])
        V, F, uvf, pf = np.vstack(V), np.vstack(F), np.vstack(uvf), np.concatenate(pf)
        vid = np.concatenate([M["offset"] + np.arange(len(M["uv"])) for M in use]); pv = np.concatenate([np.full(len(M["uv"]), a) for a, M in enumerate(use)])
        uv = np.vstack([M["uv"] for M in use]); P = np.vstack([from_map(M["uv"], M["piece"].spec["start"]) for M in use])
        N = outward(P, bV, bF)
        i, j, t, b = line_hits(P, N, V, F, reach)
        q = (uvf[F[j]] * b[..., None]).sum(1)                                     # where the line meets the other sheet, in its flat layout
        h = np.median(np.concatenate([np.linalg.norm(M["uv"][M["tris"][:, 0]] - M["uv"][M["tris"][:, 1]], axis=1) for M in use]))
        flat_on = np.abs((_frames(V, F)[j] * N[i]).sum(1)) > 0.4
        m = flat_on & (np.abs(t) > 1e-4) & ~((pv[i] == pf[j]) & (np.linalg.norm(q - uv[i], axis=1) < 1.5 * h))   # not itself, not the bend of a fold
        i, j, t, q = i[m], j[m], t[m], q[m]
        v, T, B, S, D = [], [], [], [], []
        for a, M in enumerate(use):
            g = np.flatnonzero(pf[j] == a)
            if not len(g):
                continue
            k, c = cover(q[g], M["uv"], M["tris"]); ok = k >= 0; g, k, c = g[ok], k[ok], c[ok]
            tr = M["tris"][k] + M["offset"]; w = vid[i[g]]
            n = np.cross(X[tr[:, 1]] - X[tr[:, 0]], X[tr[:, 2]] - X[tr[:, 0]]); n /= np.linalg.norm(n, axis=1)[:, None]
            c_ = (n * N[i[g]]).sum(1)
            ok = (np.abs(c_) > 0.3) & ~(root[tr] == root[w][:, None]).any(1)
            v.append(w[ok]); T.append(tr[ok]); B.append(c[ok]); S.append((np.sign(c_) * np.sign(t[g]))[ok]); D.append(np.abs(t[g])[ok])
        v, T, B, S, D = (np.concatenate(z) if z else np.zeros(0) for z in (v, T, B, S, D))
        self.n, self.pairs, self.sets = len(v), (v, T, B, S), []
        step = gap / 4
        lev = np.clip(np.floor(D / step), 0, 4).astype(int) if self.n else np.zeros(0, int)
        for l in range(5):                                                        # one gap per launch: the largest quarter step the start allows
            k = np.flatnonzero(lev == l)
            if len(k):
                d = cl.dev
                self.sets.append((len(k), wp.array(v[k].astype(np.int32), dtype=int, device=d), wp.array(T[k].astype(np.int32), dtype=wp.vec3i, device=d),
                                  wp.array(B[k].astype(np.float32), dtype=wp.vec3, device=d), wp.array(S[k].astype(np.float32), dtype=float, device=d), float(l * step)))

    def project(self):
        if self.inner is not None:
            self.inner.project()
        for n, v, t, b, s, gap in self.sets:
            push(self.cl, n, v, t, b, s, gap)

    def wrong_side(self):
        """share of the held pairs that have changed sides"""
        w = 0.0
        if self.n:
            X = self.cl.positions(); v, t, b, s = self.pairs
            n = np.cross(X[t[:, 1]] - X[t[:, 0]], X[t[:, 2]] - X[t[:, 0]]) * s[:, None]
            n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
            w = float((((X[t] * b[..., None]).sum(1) - X[v]) * n).sum(1).__lt__(-1e-5).mean())
        return max(w, self.inner.wrong_side()) if self.inner is not None else w
