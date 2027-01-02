"""The simulated mid-surface made drawable: each piece subdivided once (Loop), given its thickness, stitched and zipped. Everything is a fixed
linear map from the simulated points, so the same mesh is drawn for every frame of the drape and for the result. Nothing here feeds a check."""
import json
import os

import numpy as np
from scipy import sparse


def _edges(F):
    E = np.sort(np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    U, inv, n = np.unique(E, axis=0, return_inverse=True, return_counts=True)
    return U, inv.reshape(3, -1).T, n


def loop(F, n, fixed):
    """one Loop step: (new faces, sparse map old points -> new points, edges, their new point numbers). Boundary curves use the cubic rule, so two
    edges sewn point to point stay together; `fixed` points (corners, seam ends) do not move. Loop 1987; boundary rule Hoppe et al. 1994."""
    U, fe, cnt = _edges(F)
    opp = np.zeros((len(U), 2), int)
    seen = np.zeros(len(U), int)
    for c, o in ((0, 2), (1, 0), (2, 1)):
        for k in (0, 1):  # first and second triangle on each edge
            m = np.flatnonzero(seen[fe[:, c]] == k)
            e, first = np.unique(fe[m, c], return_index=True)
            opp[e, k] = F[m[first], o]
            seen[e] += 1
    nb = cnt == 1
    r, c, v = [], [], []

    def put(rows, cols, w):
        r.append(rows), c.append(cols), v.append(np.broadcast_to(w, np.shape(rows)).astype(float))
    en = n + np.arange(len(U))
    i = np.flatnonzero(~nb)
    for q in (0, 1):
        put(en[i], U[i, q], 0.375), put(en[i], opp[i, q], 0.125)
    b = np.flatnonzero(nb)
    for q in (0, 1):
        put(en[b], U[b, q], 0.5)
    onb = np.zeros(n, bool)
    onb[U[b].ravel()] = True
    still = np.zeros(n, bool)
    still[np.asarray(fixed, int)] = True
    deg = np.bincount(U.ravel(), minlength=n)
    bdeg = np.bincount(U[b].ravel(), minlength=n)
    still |= onb & (bdeg != 2) | (deg == 0)
    put(np.flatnonzero(still), np.flatnonzero(still), 1.0)
    w = ~still & ~onb
    beta = np.where(deg == 3, 3 / 16, 3 / (8 * np.maximum(deg, 1)))
    put(np.flatnonzero(w), np.flatnonzero(w), 1 - deg[w] * beta[w])
    s = ~still & onb
    put(np.flatnonzero(s), np.flatnonzero(s), 0.75)
    for a, d in ((0, 1), (1, 0)):
        k = w[U[:, a]]
        put(U[k, a], U[k, d], beta[U[k, a]])
        k = b[s[U[b, a]]]
        put(U[k, a], U[k, d], 0.125)
    S = sparse.csr_matrix((np.concatenate(v), (np.concatenate(r), np.concatenate(c))), shape=(n + len(U), n))
    e = n + fe
    G = np.vstack([np.c_[F[:, 0], e[:, 0], e[:, 2]], np.c_[F[:, 1], e[:, 1], e[:, 0]], np.c_[F[:, 2], e[:, 2], e[:, 1]], e])
    return G, S, U, en


SMOOTH = 0.013  # m: reach of the fit that draws the cloth. Waves shorter than about three times this are the mesh's, not the leather's. Ours


def _fit(meshes, uv, pid, ends, reach):
    """three sparse maps, simulated points -> drawn points and their two slopes along the pattern: at every drawn point a quadratic surface fitted to the
    simulated points round it (weights falling off over `reach`, distance taken through the cloth, so the two legs of a dart are not neighbours).
    A plane, a cylinder or a cone comes out as it went in, up to an edge, which plain averaging would curl."""
    from scipy.sparse.csgraph import dijkstra
    rows, cols, vals = [], [], [[], [], []]
    for i, M in enumerate(meshes):
        U, o, own = M["uv"], M["offset"], np.flatnonzero(pid == i)
        E = _edges(M["tris"])[0]
        L = np.linalg.norm(U[E[:, 0]] - U[E[:, 1]], axis=1)
        D = dijkstra(sparse.coo_matrix((L, (E[:, 0], E[:, 1])), shape=(len(U),) * 2).tocsr(), directed=False, limit=3.2 * reach)
        for s in range(0, len(own), 2000):
            q = own[s:s + 2000]
            d = np.minimum(*(D[ends[q, c] - o] + np.linalg.norm(uv[q] - U[ends[q, c] - o], axis=1)[:, None] for c in (0, 1)))
            k = min(40, len(U))
            near = np.argpartition(d, k - 1, axis=1)[:, :k]
            d = np.take_along_axis(d, near, 1)
            r = (U[near] - uv[q][:, None]) / reach
            w = np.where(np.isfinite(d), np.exp(-0.5 * np.minimum(d, 1.0) ** 2 / reach ** 2), 0.0)
            x, y = r[..., 0], r[..., 1]
            B = np.stack([np.ones_like(x), x, y, x * x, x * y, y * y], -1)
            A = np.einsum("nk,nki,nkj->nij", w, B, B) + np.diag([1e-9, 1e-6, 1e-6, 2e-2, 2e-2, 2e-2])
            C = np.linalg.solve(A, np.swapaxes(B * w[..., None], 1, 2))  # coefficient x neighbour
            rows.append(np.repeat(q, k)), cols.append((near + o).ravel())
            for c in range(3):
                vals[c].append(C[:, c].ravel())
    shape = (len(uv), sum(len(M["uv"]) for M in meshes))
    return [sparse.csr_matrix((np.concatenate(v), (np.concatenate(rows), np.concatenate(cols))), shape=shape) for v in vals]


def _spread(uv, pid, sewn, reach):
    """sparse map: what is moved at the sewn points -> what moves with it round them, dying away over `reach`; a sewn point moves by its own amount"""
    from scipy.spatial import cKDTree
    n, r, c, v = len(uv), [sewn], [sewn], [np.ones(len(sewn))]
    for i in np.unique(pid):
        a, b = sewn[pid[sewn] == i], np.setdiff1d(np.flatnonzero(pid == i), sewn)
        if not len(a) or not len(b):
            continue
        d, j = cKDTree(uv[a]).query(uv[b], k=min(6, len(a)))
        d, j = d.reshape(len(b), -1), j.reshape(len(b), -1)
        g = np.exp(-0.5 * (d / reach) ** 2)
        g *= g[:, :1] / np.maximum(g.sum(1, keepdims=True), 1e-30)
        r.append(np.repeat(b, d.shape[1])), c.append(a[j].ravel()), v.append(g.ravel())
    return sparse.csr_matrix((np.concatenate(v), (np.concatenate(r), np.concatenate(c))), shape=(n, n))


class Skin:
    def __init__(self, meshes, pairs, seams, thickness, h, fine=0.008):
        """meshes: pattern.build's; pairs: sewn point pairs; seams: the job's; thickness and h in metres. Meshes already finer than `fine` are not split."""
        uv = np.vstack([M["uv"] for M in meshes])
        F = np.vstack([M["tris"] + M["offset"] for M in meshes])
        n = len(uv)
        pid = np.concatenate([np.full(len(M["uv"]), i) for i, M in enumerate(meshes)])
        fixed = []
        for M in meshes:
            br = [set(round(b, 6) for b in s) for s in M["piece"].breaks]
            fixed += [M["offset"] + j for j, (k, t) in enumerate(M["seq"]) if t < 1e-6 or round(t, 6) in br[k]]
        pairs = np.asarray(pairs, int).reshape(-1, 2)
        ends = np.repeat(np.arange(n)[:, None], 2, 1)
        if h > fine:
            F, self.S, U, en = loop(F, n, fixed)
            look = {(int(a), int(b)): int(e) for (a, b), e in zip(U, en)}
            mid = [(look[tuple(sorted((a, c)))], look[tuple(sorted((b, d)))]) for (a, b), (c, d) in zip(pairs[:-1].tolist(), pairs[1:].tolist())
                   if a != c and b != d and tuple(sorted((a, c))) in look and tuple(sorted((b, d))) in look]
            pairs = np.vstack([pairs, np.array(mid, int).reshape(-1, 2)])
            pid = np.r_[pid, pid[U[:, 0]]]
            ends = np.vstack([ends, U])
        else:
            self.S = sparse.identity(n, format="csr")
        self.F, self.N, self.pid, self.uv = F, len(pid), pid, self.S @ uv
        self.meshes, self.t = meshes, thickness
        self.pairs = pairs[pairs[:, 0] != pairs[:, 1]]
        E, _, cnt = _edges(F)
        self.sewn = np.zeros(self.N, bool)
        self.sewn[self.pairs.ravel()] = True
        d = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
        rank = {tuple(e): c for e, c in zip(E.tolist(), cnt.tolist())}
        self.rim = np.array([e for e in d.tolist() if rank[tuple(sorted(e))] == 1], int)  # directed, cloth on the left
        self.sign = 1.0
        # the drawn surface
        self.fit = _fit(meshes, self.uv, pid, ends, max(SMOOTH, h))
        at = np.unique(self.pairs)
        self.group = sparse.csgraph.connected_components(sparse.coo_matrix((np.ones(len(self.pairs)), self.pairs.T), shape=(self.N,) * 2), directed=False)[1]
        self.at_seam, self.moves_with, self.turns_with = at, _spread(self.uv, pid, at, 0.010), _spread(self.uv, pid, at, 0.005)
        a, b, c = self.uv[F[:, 0]], self.uv[F[:, 1]], self.uv[F[:, 2]]
        wind = np.sign((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
        self.wind = np.sign(np.bincount(pid[F[:, 0]], wind, minlength=len(meshes)))[pid]

    def near_seam(self, piece=None, uv=None, reach=0.012):
        """how near each point (pattern metres, every drawn point when uv is None) is to a seam of its own piece: 1 on the stitched edge, 0 from `reach` inwards. An edge that is
        sewn lies pressed into its seam and an edge that is turned stands free, so the picture lights the two differently"""
        from scipy.spatial import cKDTree
        out = np.zeros(self.N if uv is None else len(uv))
        R = self.rim[self.sewn[self.rim].all(1)]
        for i in range(len(self.meshes)) if piece is None else [piece]:
            own = np.flatnonzero(self.pid == i) if uv is None else np.arange(len(uv))
            r = R[self.pid[R[:, 0]] == i]
            if len(r) and len(own):
                a, b = self.uv[r[:, 0]], self.uv[r[:, 1]]
                line = np.vstack([a + (b - a) * k for k in np.linspace(0, 1, 9)])
                out[own] = np.clip(1.0 - cKDTree(line).query((self.uv if uv is None else uv)[own])[0] / reach, 0.0, 1.0)
        return out

    def orient(self, X, centre_y=-0.005):
        P, N = self.S @ X, None
        N = self._normals(P)
        self.sign = 1.0 if (N[:, 0] * P[:, 0] + N[:, 1] * (P[:, 1] - centre_y)).mean() > 0 else -1.0

    def _normals(self, P, weld=False):
        fn = np.cross(P[self.F[:, 1]] - P[self.F[:, 0]], P[self.F[:, 2]] - P[self.F[:, 0]])
        N = np.zeros_like(P)
        for k in range(3):
            np.add.at(N, self.F[:, k], fn)
        if weld and len(self.pairs):
            a, b = self.pairs.T
            near = np.linalg.norm(P[a] - P[b], axis=1) < 0.004
            s = N[a[near]] + N[b[near]]
            N[a[near]], N[b[near]] = s, s
        return self.sign * N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)

    def surface(self, X, weld=True):
        """-> (points, outward normals) of the mid-surface, metres; edges that have met are drawn at one place"""
        P = self.S @ np.asarray(X, float)
        if weld and len(self.pairs):
            a, b = self.pairs.T
            near = np.linalg.norm(P[a] - P[b], axis=1) < 0.003
            m = 0.5 * (P[a[near]] + P[b[near]])
            P[a[near]], P[b[near]] = m, m
        return P, self._normals(P, weld)

    def drawn(self, X):
        """-> (points, outward normals) for the picture, metres: the simulated surface without the ripple of its own mesh (_fit), edges that have met
        joined and pressed flat. For looking at only: every measurement is taken on `surface`"""
        X = np.asarray(X, float)
        P, a, b = (S @ X for S in self.fit)
        N = np.cross(a, b) * (self.sign * self.wind)[:, None]
        N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
        k, g = self.at_seam, self.group[self.at_seam]
        if len(k):
            n = np.maximum(np.bincount(g, minlength=g.max() + 1), 1)[:, None]

            def mean(A):
                return np.stack([np.bincount(g, A[k, c], minlength=len(n)) for c in range(3)], 1) / n
            off = mean(P)[g] - P[k]
            far = np.zeros(len(n))
            np.maximum.at(far, g, np.linalg.norm(off, axis=1))
            met = np.clip((0.008 - far[g]) / 0.004, 0.0, 1.0)[:, None]          # a seam that is closing draws together by degrees: all or nothing would leave its edge in steps
            move, turn = np.zeros_like(P), np.zeros_like(P)
            move[k], turn[k] = off * met, (mean(N)[g] - N[k]) * met
            P, N = P + self.moves_with @ move, N + self.turns_with @ turn
            N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
        return P, N

    def faces(self):
        return self.F if self.sign > 0 else self.F[:, ::-1]

    def solid(self, P, N, piece=None, flat=None, lift=0.0, uv=None):
        """-> (V, VN, F, uv): outer face, inner face and cut edge of one piece (or all), metres. A seam is pressed into a groove, except at the points in
        the mask `flat`; `lift` = how far a piece that lies on top of the others is raised"""
        keep = np.ones(self.N, bool) if piece is None else self.pid == piece
        idx = np.cumsum(keep) - 1
        T = self.t / 2
        out = np.where(self.sewn if flat is None else self.sewn & ~flat, 0.1, 1.0)[:, None] * T + lift
        F = idx[self.faces()[keep[self.F[:, 0]]]]
        R = self.rim[keep[self.rim[:, 0]]]
        R = R if self.sign > 0 else R[:, ::-1]
        O, I = P + N * out, P - N * T
        k, m = int(keep.sum()), len(R)
        A = np.stack([O[R[:, 0]], O[R[:, 1]], I[R[:, 0]], I[R[:, 1]]])
        rn = np.cross(P[R[:, 1]] - P[R[:, 0]], N[R[:, 0]])
        rn /= np.maximum(np.linalg.norm(rn, axis=1, keepdims=True), 1e-12)
        q = 2 * k + np.arange(m)
        rf = np.vstack([np.c_[q, q + 2 * m, q + m], np.c_[q + m, q + 2 * m, q + 3 * m]])
        V = np.vstack([O[keep], I[keep], A.reshape(-1, 3)])
        VN = np.vstack([N[keep], -N[keep], np.tile(rn, (4, 1))])
        uv = self.uv if uv is None else uv
        u = uv[keep]
        return V, VN, np.vstack([F, F[:, ::-1] + k, rf]), np.vstack([u, u, np.vstack([uv[R[:, 0]], uv[R[:, 1]]] * 2)])

    def at(self, piece, Q):
        """(triangle, weights) of pattern points Q (metres) in a piece; points outside get triangle -1"""
        from scipy.spatial import cKDTree
        own = np.flatnonzero(self.pid[self.F[:, 0]] == piece)
        T = self.uv[self.F[own]]
        _, near = cKDTree(T.mean(1)).query(Q, k=min(12, len(own)))
        best, W = np.full(len(Q), -1), np.zeros((len(Q), 3))
        for c in range(near.shape[1]):
            A, B, C = T[near[:, c], 0], T[near[:, c], 1], T[near[:, c], 2]
            v0, v1, v2 = B - A, C - A, Q - A
            den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
            b1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
            b2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
            w = np.c_[1 - b1 - b2, b1, b2]
            ok = (best < 0) & (w.min(1) > -0.02)
            best[ok], W[ok] = own[near[ok, c]], w[ok]
        return best, W

    def rides(self, piece, Q):
        """for points of a pattern (metres) in the piece of each: the drawn point nearest to it on that piece, and the one that is sewn to the nearest point of that piece's seams when
        it runs within 8 mm of one, else the same again. The two are apart while the seam is open"""
        from scipy.spatial import cKDTree
        own, other = np.zeros(len(Q), int), np.zeros(len(Q), int)
        to = np.full(self.N, -1)
        to[self.pairs[:, 0]], to[self.pairs[:, 1]] = self.pairs[:, 1], self.pairs[:, 0]
        for i in np.unique(piece):
            me, mine = piece == i, np.flatnonzero(self.pid == i)
            own[me] = other[me] = mine[cKDTree(self.uv[mine]).query(Q[me])[1]]
            seam = mine[to[mine] >= 0]
            if len(seam):
                d, j = cKDTree(self.uv[seam]).query(Q[me])
                near = d < 0.008
                k = np.flatnonzero(me)[near]
                own[k], other[k] = seam[j[near]], to[seam[j[near]]]
        return own, other

    def put(self, P, where):
        """points of the draped surface for `at`'s answer"""
        t, W = where
        return (P[self.F[t]] * W[..., None]).sum(1)


def girth(skin, P, lines):
    """length (mm) along the draped cloth of a pattern line; lines = [(piece number, pattern points in metres)] walked round the garment"""
    L = 0.0
    for i, Q in lines:
        w = skin.at(i, np.asarray(Q, float))
        ok = w[0] >= 0
        X = skin.put(P, (w[0][ok], w[1][ok]))
        L += float(np.linalg.norm(np.diff(X, axis=0), axis=1).sum())
    return L * 1000.0


def stitches(skin, P, N, rows, pitch=0.0042, on=0.0029, r=0.00048):
    """thread: dashes along rows (piece number, pattern polyline in metres) lying on the outer face -> (V, VN, F, the piece of each point, the middle of its stitch on the pattern)"""
    Vs, Ns, Fs, Ps, Qs, n = [], [], [], [], [], 0
    a = np.linspace(0, 2 * np.pi, 5)[:-1]
    for i, Q in rows:
        d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]
        k = int((d[-1] - on) // pitch)
        if k < 1:
            continue
        s = (np.arange(k)[:, None] * pitch + 0.5 * (d[-1] - k * pitch) + np.linspace(0, on, 4)[None]).ravel()
        q = np.c_[np.interp(s, d, Q[:, 0]), np.interp(s, d, Q[:, 1])]
        w = skin.at(i, q)
        good = (w[0].reshape(-1, 4) >= 0).all(1)
        X, M = skin.put(P, w), skin.put(N, w)
        M /= np.maximum(np.linalg.norm(M, axis=1, keepdims=True), 1e-9)
        X = X + M * (skin.t / 2) + M * (np.tile([-0.0002, 0.00035, 0.00035, -0.0002], k)[:, None])
        X, M = X.reshape(-1, 4, 3)[good], M.reshape(-1, 4, 3)[good]
        t = X[:, 3] - X[:, 0]
        t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
        side = np.cross(t[:, None], M)
        ring = np.cos(a)[None, None, :, None] * side[:, :, None] + np.sin(a)[None, None, :, None] * M[:, :, None]
        V = X[:, :, None] + ring * r * np.array([0.5, 1, 1, 0.5])[None, :, None, None]
        m = len(V)
        b = np.array([[g * 4 + j, g * 4 + (j + 1) % 4, g * 4 + 4 + (j + 1) % 4, g * 4 + 4 + j] for g in range(3) for j in range(4)])
        f = np.vstack([b[:, [0, 2, 1]], b[:, [0, 3, 2]]])
        Fs.append((f[None] + 16 * np.arange(m)[:, None, None]).reshape(-1, 3) + n)
        Vs.append(V.reshape(-1, 3)), Ns.append(ring.reshape(-1, 3))
        Ps.append(np.full(16 * m, i)), Qs.append(np.repeat(q.reshape(-1, 4, 2)[good].mean(1), 16, axis=0))
        n += 16 * m
    return (np.vstack(Vs), np.vstack(Ns), np.vstack(Fs), np.concatenate(Ps), np.vstack(Qs)) if Vs else None


def write_glb(path, V, F, VN=None, uv=None, seam=None):
    """a bare GLB, points in mm, in the order given (trimesh may reorder; the live frames must not). seam: one number a point (Skin.near_seam)"""
    V, F = np.asarray(V, np.float32), np.asarray(F, np.uint32)
    blobs = [(F.ravel().tobytes(), {"componentType": 5125, "count": int(F.size), "type": "SCALAR"}, 34963), (V.tobytes(), {"componentType": 5126, "count": len(V), "type": "VEC3", "min": V.min(0).tolist(), "max": V.max(0).tolist()}, 34962)]
    at = {"POSITION": 1}
    for name, a in (("NORMAL", VN), ("TEXCOORD_0", uv), ("_SEAM", seam)):
        if a is not None:
            at[name] = len(blobs)
            blobs.append((np.asarray(a, np.float32).tobytes(), {"componentType": 5126, "count": len(V), "type": {"NORMAL": "VEC3", "_SEAM": "SCALAR"}.get(name, "VEC2")}, 34962))
    off, views, acc = 0, [], []
    for i, (b, a, target) in enumerate(blobs):
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(b), "target": target})
        acc.append({"bufferView": i, **a})
        off += len(b)
    js = json.dumps({"asset": {"version": "2.0", "generator": "phlasma"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": at, "indices": 0}]}],
                     "buffers": [{"byteLength": off}], "bufferViews": views, "accessors": acc}, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    body = b"".join(b for b, _, _ in blobs)
    with open(path, "wb") as f:
        f.write(b"glTF" + np.array([2, 12 + 8 + len(js) + 8 + len(body), len(js)], "<u4").tobytes() + b"JSON" + js + np.array([len(body)], "<u4").tobytes() + b"BIN\0" + body)


def grain_map(path, kind="leather", n=1024, seed=3):
    """a small tiling normal map, made here: pebbled grain (borders between scattered cells) or a 2/1 twill"""
    from PIL import Image
    y, x = np.mgrid[0:n, 0:n] / n
    if kind == "leather":
        from scipy.ndimage import gaussian_filter
        from scipy.spatial import cKDTree
        rng = np.random.default_rng(seed)
        m = 52  # cells across the tile
        g = (np.stack(np.meshgrid(np.arange(m), np.arange(m)), -1).reshape(-1, 2) + 0.5 + rng.uniform(-0.55, 0.55, (m * m, 2))) / m % 1.0
        d = cKDTree(g, boxsize=1.0).query(np.c_[x.ravel(), y.ravel()], k=2)[0].reshape(n, n, 2)
        z = np.clip((d[..., 1] - d[..., 0]) * m / 0.55, 0, 1)
        z = gaussian_filter(z * z * (3 - 2 * z), 2.0, mode="wrap") + 0.25 * gaussian_filter(rng.standard_normal((n, n)), 3.0, mode="wrap") / 0.09 * 0.25
        k = 5.0
    else:
        u = 40
        z = 0.5 + 0.5 * np.sin(2 * np.pi * (x * u + y * u)) * (0.75 + 0.25 * np.sin(2 * np.pi * y * u * 3))
        k = 3.0
    gx, gy = (np.roll(z, -1, 1) - np.roll(z, 1, 1)) * k, (np.roll(z, -1, 0) - np.roll(z, 1, 0)) * k
    N = np.stack([-gx, gy, np.ones_like(z)], -1)
    N /= np.linalg.norm(N, axis=-1, keepdims=True)
    Image.fromarray(np.uint8(N * 127.5 + 127.5)).save(path, quality=90)


FRAME_S = 0.025  # seconds between two frames
STILL = 10.0  # mm a second the fastest point of the cloth may still move, and twice what 95 % of its points may. Ours: left to run on, a vest and a skirt creep at 1 to 4 mm a second in the end (measured 2 Jan 2027), so this is about as still as the solver gets in a reasonable time


class Live:
    """drape's `watch`: writes the topology, then the cloth's outer surface every `every` steps, and says so in the run log"""

    def __init__(self, root, log, skin, body_glb, every=12, rel="out/live"):
        self.root, self.log, self.skin, self.body_glb, self.every, self.rel = root, log, skin, body_glb, every, rel
        self.frames, self.moves, self.most, self.last = [], [], [], None
        os.makedirs(root, exist_ok=True)

    def still(self):
        return not self.moves or self.speed() < STILL and self.most[-1] / FRAME_S < STILL / 2

    def speed(self):
        """mm a second, the fastest point over the last frame"""
        return self.moves[-1] / FRAME_S if self.moves else 0.0

    def start(self, X, total, **_):
        self.skin.orient(X)
        P, N = self.skin.drawn(X)
        write_glb(os.path.join(self.root, "cloth.glb"), P * 1000.0, self.skin.faces(), N, self.skin.uv * 1000.0, self.skin.near_seam())
        self.total, self.of, self.done = total, total // self.every + 2, 0
        self.log("drape_start", sim="drape", body=self.body_glb, glb=f"{self.rel}/cloth.glb", of=self.of)

    def frame(self, phase, i, n, X):
        P, N = self.skin.drawn(X)
        name = f"{len(self.frames):04d}.f32"
        with open(os.path.join(self.root, name), "wb") as f:
            f.write(((P + N * self.skin.t / 2) * 1000.0).astype("<f4").tobytes())
        self.frames.append(f"{self.rel}/{name}")
        if self.last is not None:
            m = np.linalg.norm(X - self.last, axis=1) * 1000.0
            self.moves.append(float(m.max())), self.most.append(float(np.percentile(m, 95)))
        self.last = X
        self.of = max(self.of, len(self.frames))  # settling may run on until the cloth hangs still
        self.log("frame", sim="drape", i=len(self.frames) - 1, of=self.of, url=self.frames[-1])
        self.log("progress", stage="Sewing the pieces together" if phase == "sew" else "Letting it hang", pct=round(100.0 * min(1.0, len(self.frames) / self.of)), detail="")
