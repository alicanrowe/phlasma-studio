"""Render skin of a draped garment: the simulated state turned into clean, thick hides, with no smoothing of the drape.

The drape lives on a ~12 mm mesh. Here every piece is meshed again at ~3 mm on its EXACT pattern outline and carried to 3D by
a C1 interpolant (Clough-Tocher on the sim's own triangles) that passes through every simulated vertex, so a cut edge is as
straight as the drape left it, and a bulge, a fold or an open seam is still there. Each fine point has
  P   the interpolated cloth (the hide's inner face, as in the sim), N the outward normal from the surface derivatives,
  D   a small smooth displacement: patches lifted clear of the hide under them + sewn edges brought together,
  T   the local thickness (doubled along turned edges); the outer face is P + D + N T.

  sk = Skin(G["meshes"], X, tris, pid, G["pairs"], G["seam_report"], 0.0013, body_V)
  P, N = sk.surf(i, uv);  line = sk.edge_uv(i, k, 0.003);  items += sk.items(color, "leather");  sk.report
"""
import numpy as np
import scipy.sparse as sp
import shapely
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu
from scipy.spatial import Delaunay, cKDTree

from .pattern import _arclen, _interp

GAP, FADE = 0.003, 0.001   # sewn edges further apart than GAP stay open; the gap is at its full simulated width by GAP + FADE
TURN, STEP = 0.006, 0.004     # turned edge: full double thickness to TURN, back to single over STEP (8 mm at mid-step)
ARC = np.radians([60.0, 30.0, 0.0])  # edge rounding: 3 segments top and bottom


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


class Tri2:
    """Point location on a planar triangle mesh; a point outside maps to the nearest boundary point plus a remainder."""

    def __init__(self, uv, F):
        self.uv, self.F = np.asarray(uv, float), np.asarray(F, int)
        A, B, C = (self.uv[self.F[:, k]] for k in range(3))
        self.A, e1, e2 = A, B - A, C - A
        det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
        # grad of barycentric b1, b2 (and b0 = 1 - b1 - b2)
        g1 = np.c_[e2[:, 1], -e2[:, 0]] / det[:, None]
        g2 = np.c_[-e1[:, 1], e1[:, 0]] / det[:, None]
        self.G = np.stack([-g1 - g2, g1, g2], 1)
        self.tree = cKDTree((A + B + C) / 3)
        E = np.sort(np.vstack([self.F[:, [0, 1]], self.F[:, [1, 2]], self.F[:, [2, 0]]]), axis=1)
        u, idx, n = np.unique(E, axis=0, return_index=True, return_counts=True)
        self.edges = u
        self.be, self.bt = u[n == 1], idx[n == 1] % len(self.F)

    def bary(self, q, t):
        d = q - self.A[t]
        b1, b2 = (self.G[t, 1] * d).sum(-1), (self.G[t, 2] * d).sum(-1)
        return np.stack([1 - b1 - b2, b1, b2], -1)

    def locate(self, q):
        """-> (tri, barycentric (n,3), remainder (n,2): q minus the point those describe; zero inside)"""
        q = np.atleast_2d(np.asarray(q, float))
        n, k = len(q), min(12, len(self.F))
        j = self.tree.query(q, k=k)[1].reshape(n, k)
        b = self.bary(q[:, None], j)
        m = b.min(-1)
        i = m.argmax(1)
        t, mb = j[np.arange(n), i], m[np.arange(n), i]
        allt = np.arange(len(self.F))
        for c in np.array_split(np.nonzero(mb < -1e-9)[0], max(1, int((mb < -1e-9).sum()) // 500)):
            if len(c):  # not in a nearby triangle: try them all
                m = self.bary(q[c][:, None], allt[None]).min(-1)
                t[c], mb[c] = m.argmax(1), m.max(1)
        rem, qq = np.zeros((n, 2)), q.copy()
        o = np.nonzero(mb < -1e-9)[0]
        a, e = self.uv[self.be[:, 0]], self.uv[self.be[:, 1]] - self.uv[self.be[:, 0]]
        for c in np.array_split(o, max(1, len(o) // 500)):
            if len(c):
                s = np.clip(((q[c][:, None] - a) * e).sum(-1) / (e * e).sum(-1), 0, 1)
                pr = a + s[..., None] * e
                i = ((q[c][:, None] - pr) ** 2).sum(-1).argmin(1)
                t[c], qq[c] = self.bt[i], pr[np.arange(len(c)), i]
        rem[o] = q[o] - qq[o]
        return t, self.bary(qq, t), rem

    def linear(self, f, q):
        t, b, _ = self.locate(q)
        return np.einsum("nk,nk...->n...", b, np.asarray(f)[self.F[t]])

    def fem(self):
        """cotangent stiffness K and lumped mass"""
        g, ar = self.G, 0.5 / np.abs(self.G[:, 1, 0] * self.G[:, 2, 1] - self.G[:, 1, 1] * self.G[:, 2, 0])
        k = np.einsum("tid,tjd,t->tij", g, g, ar)
        n = len(self.uv)
        K = sp.csr_matrix((k.ravel(), (np.repeat(self.F, 3, 1).ravel(), np.tile(self.F, (1, 3)).ravel())), (n, n))
        return K, np.maximum(np.bincount(self.F.ravel(), np.repeat(ar / 3, 3), n), 1e-14)


class CloughTocher(Tri2):
    """C1 cubic interpolant on a GIVEN triangulation (scipy's re-triangulates and links points across notches). Vertex
    gradients minimise the bending energy of the cubic along every mesh edge; the values at the vertices are exact."""

    def __init__(self, uv, F, X):
        super().__init__(uv, F)
        X = np.asarray(X, float)
        n, (i, j) = len(self.uv), self.edges.T
        e = self.uv[j] - self.uv[i]
        w = 1 / np.linalg.norm(e, axis=1) ** 3  # int f''^2 = (4a^2 + 4ab + 4b^2 - 12 d(a+b) + ..)/L^3, a,b = end slopes * L
        r, c, v = [], [], []
        for p, q, s in ((i, i, 4.0), (j, j, 4.0), (i, j, 2.0), (j, i, 2.0)):
            for a in range(2):
                for b in range(2):
                    r.append(2 * p + a), c.append(2 * q + b), v.append(s * w * e[:, a] * e[:, b])
        H = sp.csc_matrix((np.concatenate(v), (np.concatenate(r), np.concatenate(c))), (2 * n, 2 * n))
        rhs = np.zeros((2 * n, 3))
        for a in range(2):
            for p in (i, j):
                np.add.at(rhs, 2 * p + a, (6 * w * e[:, a])[:, None] * (X[j] - X[i]))
        H = H + sp.diags(np.full(2 * n, 1e-10 * H.diagonal().mean()))
        g = splu(H).solve(rhs).reshape(n, 2, 3)
        V, f, g = self.uv[self.F], X[self.F], g[self.F]
        C = V.mean(1)
        cp = np.zeros((len(self.F), 3, 10, 3))  # per micro-triangle k (opposite corner k): Bezier points, order _IJK
        I, S = [None] * 3, [None] * 3
        dd = lambda m, d: np.einsum("td,tdc->tc", d, g[:, m]) / 3
        for m in range(3):
            I[m] = f[:, m] + dd(m, C - V[:, m])
        for k in range(3):
            a, b = (k + 1) % 3, (k + 2) % 3
            ed = V[:, b] - V[:, a]
            nn = np.c_[-ed[:, 1], ed[:, 0]]  # cross-edge derivative linear along the edge: the same rule from both sides
            M = np.stack([ed, C - V[:, a]], -1)
            al = np.linalg.solve(M, nn[..., None])[..., 0]
            be, ga = al[:, :1], al[:, 1:]
            al = -be - ga
            ab, ba = f[:, a] + dd(a, ed), f[:, b] + dd(b, -ed)
            D0, D2 = al * f[:, a] + be * ab + ga * I[a], al * ba + be * f[:, b] + ga * I[b]
            S[k] = ((D0 + D2) / 2 - al * ab - be * ba) / ga
            cp[:, k, 0], cp[:, k, 1], cp[:, k, 3], cp[:, k, 4] = f[:, a], f[:, b], ab, ba
            cp[:, k, 5], cp[:, k, 6], cp[:, k, 9] = I[a], I[b], S[k]
        J = [(I[m] + S[(m + 1) % 3] + S[(m + 2) % 3]) / 3 for m in range(3)]
        for k in range(3):
            cp[:, k, 7], cp[:, k, 8], cp[:, k, 2] = J[(k + 1) % 3], J[(k + 2) % 3], sum(J) / 3
        self.cp = cp

    def __call__(self, q):
        """-> P (n,3), dP/du, dP/dv; linear outside the mesh"""
        t, b, rem = self.locate(q)
        k = b.argmin(1)
        r = np.arange(len(t))
        a_, b_ = (k + 1) % 3, (k + 2) % 3
        mn = b[r, k]
        x, y, z = (b[r, a_] - mn)[:, None], (b[r, b_] - mn)[:, None], 3 * mn[:, None]
        c = self.cp[t, k].transpose(1, 0, 2)
        # cubic Bezier: 300 030 003 210 120 201 021 102 012 111 -> the three partials are quadratics
        dx = c[0] * x * x + 2 * c[3] * x * y + c[4] * y * y + 2 * c[5] * x * z + c[7] * z * z + 2 * c[9] * y * z
        dy = c[3] * x * x + 2 * c[4] * x * y + c[1] * y * y + 2 * c[9] * x * z + c[8] * z * z + 2 * c[6] * y * z
        dz = c[5] * x * x + 2 * c[9] * x * y + c[6] * y * y + 2 * c[7] * x * z + c[2] * z * z + 2 * c[8] * y * z
        P = x * dx + y * dy + z * dz
        g = self.G[t]
        gk, ga, gb = g[r, k], g[r, a_], g[r, b_]
        J = [3 * (dx * (ga - gk)[:, [d]] + dy * (gb - gk)[:, [d]] + dz * 3 * gk[:, [d]]) for d in range(2)]
        return P + J[0] * rem[:, :1] + J[1] * rem[:, 1:], J[0], J[1]


def mesh_fine(R, h, free=None):
    """Triangles over the closed ring R (kept as the first points, in order), hex lattice inside; along `free` lines the
    points run in rows parallel to the edge through the turned-edge step, so the step is a clean line, not lattice noise."""
    poly = shapely.Polygon(R)
    inner = poly.buffer(-0.6 * h)
    x0, y0, x1, y1 = poly.bounds
    xs, ys = np.arange(x0, x1 + h, h), np.arange(y0, y1 + h, h * np.sqrt(3) / 2)
    G = np.stack(np.meshgrid(xs, ys), -1)
    G[1::2, :, 0] += h / 2
    G = G.reshape(-1, 2)
    G = G[shapely.contains_xy(inner, G[:, 0], G[:, 1])]
    if free is not None:
        d = shapely.distance(shapely.points(G), free)
        rows = [TURN + STEP * f for f in (0.0, 0.33, 0.67, 1.0)]
        G = G[(d < rows[0] - 0.5 * h) | (d > rows[-1] + 0.5 * h)]
        E = []
        for w in rows:
            for g in shapely.get_parts(shapely.intersection(free.buffer(w, quad_segs=12).boundary, inner)):
                if g.length > 0.3 * h:
                    E.append(shapely.get_coordinates(shapely.line_interpolate_point(g, np.linspace(0, g.length, 2 + int(g.length / (0.5 * h))))))
        if E:
            E = np.vstack(E)
            drop = {j for i, j in sorted(cKDTree(E).query_pairs(0.2 * h)) }
            G = np.vstack([G, np.delete(E, sorted(drop), 0)])
    P = np.vstack([R, G])
    T = Delaunay(P).simplices
    c = P[T].mean(1)
    T = T[shapely.contains_xy(poly, c[:, 0], c[:, 1])]
    a, b = P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]
    ar = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
    T[ar < 0] = T[ar < 0][:, ::-1]
    T = T[np.abs(ar) > 1e-13]
    n = len(R)
    E = np.sort(np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), 1)
    want = np.sort(np.c_[np.arange(n), (np.arange(n) + 1) % n], 1)
    if not np.isin(want @ [len(P), 1], E @ [len(P), 1]).all() or abs(np.abs(ar).sum() / 2 - poly.area) > 0.003 * poly.area:
        raise ValueError("outline is not covered by the fine mesh")
    return P, T


class _Part:
    pass


class Skin:
    def __init__(self, meshes, X, tris, pid, pairs, seam_report, thick, body_V, h_render=0.003, turned=False, settle=(), gap=GAP, log=None):
        """turned: fold-thick free edges (a piece's spec "turned" overrides). settle: name prefixes of patches ("pocket",) that may
        also drop onto the hide where the sim left them floating; off by default, since it hides that. gap: closing limit, m."""
        self.meshes, self.t, self.h, self.turned, self.settle, self.gap = meshes, float(thick), float(h_render), turned, tuple(settle), float(gap)
        X, tris = np.asarray(X, float), np.asarray(tris, int)
        self.report = {}
        self._rings(np.asarray(pairs, int).reshape(-1, 2), seam_report)
        body, dev, bulge = cKDTree(body_V), 0.0, []
        self.parts = []
        for i, M in enumerate(meshes):
            o, n = M["offset"], len(M["uv"])
            p = self._part(i, M)
            Xi = X[o:o + n]
            p.ct = CloughTocher(M["uv"], M["tris"], Xi)
            Q, du, dv = p.ct(M["uv"])
            dev = max(dev, np.linalg.norm(Q - Xi, axis=1).max())
            out = Xi - body_V[body.query(Xi)[1]]
            p.sgn = 1.0 if np.mean((np.cross(du, dv) * out).sum(1) > 0) >= 0.5 else -1.0  # majority, as drape.normal_field
            p.P, p.N = self._ct(p, p.uv)
            p.D = np.zeros_like(p.P)
            p.T = self._thick(p, p.uv)
            bulge.append(np.linalg.norm(p.P - Tri2(M["uv"], M["tris"]).linear(Xi, p.uv), axis=1))
            self.parts.append(p)
        b = np.concatenate(bulge) * 1000
        self.report["interp"] = {"max_dev_at_sim_verts_mm": float(dev * 1000), "off_flat_facets_p95_mm": round(float(np.percentile(b, 95)), 3),
                                 "off_flat_facets_max_mm": round(float(b.max()), 3)}
        self._layers()
        self._close()
        self._build()
        if log:
            log("skin", **self.report)

    # ---- pattern side -------------------------------------------------------------------------------------------------
    def _uv_at(self, M, s):
        """pattern points at ring coordinates s (sim boundary vertex i at s = i, straight in arc length between)"""
        L, seq, nb = M["piece"].lines, M["seq"], M["nb"]
        s = np.mod(np.asarray(s, float), nb)
        e = np.minimum(np.floor(s + 1e-9).astype(int), nb - 1)
        out = np.zeros((len(s), 2))
        k = np.array([q[0] for q in seq])
        t0 = np.array([q[1] for q in seq])
        t1 = np.where(np.roll(k, -1) == k, np.roll(t0, -1), 1.0)
        t1[t1 <= t0] = 1.0
        t = t0[e] + (t1[e] - t0[e]) * np.clip(s - e, 0, 1)
        for ln in np.unique(k[e]):
            m, d = k[e] == ln, _arclen(L[ln])
            out[m] = _interp(L[ln], d, t[m] * d[-1])
        return out

    def _rings(self, pairs, seam_report):
        """Fine outline of every piece: the sim's boundary vertices stay, each interval gets the same count on both sides of a seam."""
        Ms = self.meshes
        offs = np.array([M["offset"] for M in Ms])
        elen = []
        for M in Ms:
            nb = M["nb"]
            fine = self._uv_at(M, np.arange(nb * 4) / 4)
            elen.append(np.linalg.norm(np.roll(fine, -1, 0) - fine, axis=1).reshape(nb, 4).sum(1))
        self.seams, k = [], 0
        for r in seam_report:
            pr = pairs[k:k + max(r["na"], r["nb"])]
            k += len(pr)
            if r.get("kind") == "tie":  # sewn to a line inside the other piece: no shared outline to match
                continue
            side = []
            for c, n in ((0, r["na"]), (1, r["nb"])):
                if n < 2:
                    break
                i = int(np.searchsorted(offs, pr[0, c], "right") - 1)
                v = pr[:, c] - offs[i]
                v = v[np.r_[True, v[1:] != v[:-1]]]
                nb = Ms[i]["nb"]
                up = (v[1] - v[0]) % nb == 1
                s = v[0] + (1 if up else -1) * np.arange(len(v))
                el = elen[i][(np.minimum(s[1:], s[:-1])) % nb]
                x = np.linspace(0, 1, len(v)) if r["na"] == r["nb"] else np.r_[0, np.cumsum(el)] / el.sum()
                side.append((i, s.astype(float), x))
            if len(side) == 2:
                self.seams.append(dict(a=side[0], b=side[1], rep=r))
        kn = [np.arange(M["nb"], dtype=float) for M in Ms]

        def inside(side):  # knots of a seam side: (x along the seam, interval order)
            i, s, x = side
            lo, hi = min(s[0], s[-1]), max(s[0], s[-1])
            q = np.concatenate([kn[i] + w * Ms[i]["nb"] for w in (-1, 0, 1)])
            q = np.sort(q[(q > lo - 1e-6) & (q < hi + 1e-6)])
            q = q if s[-1] > s[0] else q[::-1]
            xx = np.interp(q, s, x) if s[-1] > s[0] else np.interp(-q, -s, x)
            return q, xx
        for _ in range(6):
            new = False
            for S in self.seams:
                xa, xb = inside(S["a"])[1], inside(S["b"])[1]
                for (i, s, x), mine, oth in ((S["a"], xa, xb), (S["b"], xb, xa)):
                    add = oth[np.abs(oth[:, None] - mine).min(1) > 1e-4]
                    if len(add):
                        kn[i] = np.sort(np.r_[kn[i], np.mod(np.interp(add, x, s), Ms[i]["nb"])])
                        new = True
            if not new:
                break
        cnt = []
        for i, M in enumerate(Ms):
            e = np.minimum(kn[i].astype(int), M["nb"] - 1)
            cnt.append(np.maximum(1, np.ceil(np.diff(np.r_[kn[i], M["nb"]]) * elen[i][e] / self.h - 0.15)).astype(int))
        iv = []
        for S in self.seams:
            r = []
            for side in (S["a"], S["b"]):
                q = inside(side)[0]
                q = np.minimum(q[1:], q[:-1])
                i = side[0]
                r.append(np.searchsorted(kn[i], np.mod(q + 1e-7, Ms[i]["nb"]), "right") - 1)
            iv.append(r)
        for _ in range(6):
            for S, (ia, ib) in zip(self.seams, iv):
                if len(ia) != len(ib):
                    raise ValueError(f"seam {S['rep']['a']}-{S['rep']['b']}: sides can't be matched ({len(ia)}, {len(ib)})")
                m = np.maximum(cnt[S["a"][0]][ia], cnt[S["b"][0]][ib])
                np.maximum.at(cnt[S["a"][0]], ia, m), np.maximum.at(cnt[S["b"][0]], ib, m)
        self.ring = []
        st = []
        for i, M in enumerate(Ms):
            nx = np.r_[kn[i][1:], M["nb"]]
            self.ring.append(np.concatenate([np.linspace(a, b, m, endpoint=False) for a, b, m in zip(kn[i], nx, cnt[i])]))
            st.append(np.r_[0, np.cumsum(cnt[i])[:-1]])
        for S, r in zip(self.seams, iv):  # fine ring vertices along the seam, both sides in the same order
            for key, side, ii in (("ia", S["a"], r[0]), ("ib", S["b"], r[1])):
                i, up = side[0], side[1][-1] > side[1][0]
                n = len(self.ring[i])
                seg = np.concatenate([(st[i][j] + np.arange(cnt[i][j]))[::1 if up else -1] for j in ii])  # edges, in seam order
                S[key] = np.r_[seg, seg[-1] + 1] % n if up else np.r_[seg[0] + 1, seg] % n
                S["e" + key[1]] = seg
                S["up" + key[1]] = up

    def _part(self, i, M):
        p = _Part()
        p.i, p.name, p.spec, p.ccw = i, M["name"], M["piece"].spec, bool(M["piece"].ccw)
        p.layer = int(p.spec.get("layer", 0) or 0)
        B = self._uv_at(M, self.ring[i])
        nb = p.nb = len(B)
        p.poly = shapely.Polygon(B)
        sewn = np.zeros(nb, bool)
        for S in self.seams:
            for c in "ab":
                if S[c][0] == i:
                    sewn[S["e" + c]] = True
        p.sewn = sewn
        seg = np.stack([B, np.roll(B, -1, 0)], 1)[~sewn]
        p.free = shapely.multilinestrings(list(seg)) if len(seg) else None
        p.turned = bool(p.spec.get("turned", self.turned)) and p.free is not None
        d = _unit(np.roll(B, -1, 0) - B)
        nin = np.c_[-d[:, 1], d[:, 0]] * (1 if p.ccw else -1)
        n0 = np.roll(nin, 1, 0)
        m = n0 + nin
        m /= np.maximum(0.5 * (m * m).sum(1, keepdims=True), 0.35)  # mitre, limited at very sharp points
        r = 0.35 * self.t * (2 if p.turned else 1)
        for w in (r + 0.0008, r + 0.0004, 0.6 * r, 0.3 * r):  # a support row just inside the outline holds the edge's shading
            R = B + m * w
            if shapely.Polygon(R).is_valid and p.poly.contains(shapely.Polygon(R)):
                try:
                    V, F = mesh_fine(R, self.h, p.free if p.turned else None)
                    break
                except ValueError:
                    continue
        else:
            raise ValueError(f"{p.name}: can't mesh the outline at {self.h * 1000:.1f} mm")
        p.inset, p.r = w, min(r, 0.8 * w)
        j, q = (np.arange(nb) + 1) % nb, np.arange(nb)
        Q = np.vstack([np.c_[q, j, j + nb], np.c_[q, j + nb, q + nb]])
        p.F = np.vstack([Q if p.ccw else Q[:, ::-1], F + nb])
        p.uv = np.vstack([B, V])
        p.grid = Tri2(p.uv, p.F)
        return p

    def _thick(self, p, uv):
        """hide thickness at pattern points: doubled along turned free edges, with a soft step"""
        T = np.full(len(uv), self.t)
        if p.turned:
            T += self.t * (1 - _smooth((shapely.distance(shapely.points(uv), p.free) - TURN) / STEP))
        return T

    def _ct(self, p, uv):
        P, du, dv = p.ct(uv)
        return P, _unit(np.cross(du, dv)) * p.sgn

    # ---- 3D side -----------------------------------------------------------------------------------------------------
    def _need(self, p, tree, Q, Nq, L):
        """how far each point's inner face must rise along N to sit on the outer face under it; nan where nothing is under"""
        Y = p.P + p.N * L[:, None]
        d, j = tree.query(Y)
        v, c = Q[j] - Y, (p.N * Nq[j]).sum(1)
        ht = (v * Nq[j]).sum(1)
        side = np.linalg.norm(v - ht[:, None] * Nq[j], axis=1)
        ok = (c > 0.4) & (side < 1.2 * self.h) & (np.abs(ht) < 0.015)
        return np.where(ok, ht / np.maximum(c, 0.4), np.nan)

    def _layers(self):
        rep = self.report["layers"] = {}
        for lay in sorted({p.layer for p in self.parts if p.layer >= 1}):
            und = [p for p in self.parts if p.layer < lay]
            for p in [p for p in self.parts if p.layer == lay]:
                gt = p.spec.get("glue_to")  # the cloth it is stitched to (a collar or sleeve lying OVER it doesn't count)
                low = [q for q in und if q.layer or not gt or q.name.startswith(tuple(gt))]
                if not low:
                    continue
                Q = np.vstack([q.P + q.D + q.N * q.T[:, None] for q in low])
                Nq = np.vstack([q.N for q in low])
                tree = cKDTree(Q)
                n, L = len(p.P), np.zeros(len(p.P))
                K, m = p.grid.fem()
                settle = p.name.startswith(self.settle)
                # least-bending, least-stretch field over the need (an obstacle problem, solved by an active set)
                A0 = A = (0.02 ** 2 * K @ sp.diags(1 / m) @ K + K + sp.diags(m / 0.05 ** 2)).tocsc()
                raw = self._need(p, tree, Q, Nq, L)
                f0 = np.zeros(n)
                for _ in range(8):  # the nearest hide changes as the patch moves
                    need = self._need(p, tree, Q, Nq, L) + L
                    act, rho = need > 0, 3e7
                    if settle:  # option: a stitched-down patch also drops onto the hide where the sim left it floating
                        on = np.isfinite(need)
                        A = A0 + sp.diags(on * m / 0.004 ** 2)
                        f0 = on * m / 0.004 ** 2 * np.nan_to_num(need)
                    else:
                        need = np.fmax(need, 0.0)
                    need = np.nan_to_num(need, nan=-1.0)
                    for _ in range(25):
                        L = splu((A + sp.diags(rho * m * act)).tocsc()).solve(rho * m * act * need + f0) if act.any() or settle else np.zeros(n)
                        new = L < need
                        if (new == act).all():
                            break
                        act = new
                    L = L if settle else np.maximum(L, 0)
                    left = self._need(p, tree, Q, Nq, L)
                    if not (np.nanmax(left, initial=-1) > 3e-5):
                        break
                p.D = p.N * L[:, None]
                on = np.isfinite(raw)
                g = np.abs(p.grid.G.transpose(0, 2, 1) @ L[p.F][..., None])[..., 0]
                rep[p.name] = {"move_mean_mm": round(float(L.mean() * 1000), 2), "move_max_mm": round(float(np.abs(L).max() * 1000), 2),
                               "over_cloth_pct": round(float(on.mean() * 100), 1),
                               "sim_sink_max_mm": round(float(np.nanmax(raw) * 1000), 2) if on.any() else None,
                               "sim_gap_max_mm": round(float(-np.nanmin(raw) * 1000), 2) if on.any() else None,
                               "left_under_mm": round(float(max(0, np.nanmax(left)) * 1000), 3) if on.any() else None,
                               "stands_off_p95_mm": round(float(max(0, np.nanpercentile(-left, 95)) * 1000), 2) if on.any() else None,
                               "max_slope": round(float(np.percentile(np.linalg.norm(g, axis=1), 99)), 3)}

    def _close(self):
        """Bring sewn edges together where the sim has them within `gap`. The shift fades into each piece over ~1 cm (screened
        Poisson), so closing a seam never makes a kink."""
        ps = self.parts
        off = np.r_[0, np.cumsum([p.nb for p in ps])]
        rows, rhs, gaps = [], [], []
        for S in self.seams:
            a, b = ps[S["a"][0]], ps[S["b"][0]]
            ia, ib = S["ia"], S["ib"]
            S["gap"] = np.linalg.norm(a.P[ia] - b.P[ib], axis=1)
            S["ok"] = S["gap"] < self.gap
            gaps.append(S["gap"])
            # does the outer face of a run on into the outer face of b, or is b folded over (lapel, collar fall)?
            sg = lambda p, up: p.sgn * (1 if up == p.ccw else -1)
            S["fold"] = sg(a, S["upa"]) == sg(b, S["upb"])
            if S["fold"]:
                if a.layer != b.layer:
                    S["b_over"] = b.layer > a.layer
                else:
                    inb = self._ct(b, self._inset(b, ib, 0.008))[0]
                    S["b_over"] = bool(((inb - a.P[ia]) * a.N[ia]).sum(1).mean() > 0)
                ha, hb = (1.0, 0.0) if S["b_over"] else (0.0, 1.0)  # touching faces: outer of the lower, inner of the upper
            else:
                ha = hb = 0.5
            ra = a.P[ia] + a.D[ia] + a.N[ia] * (ha * a.T[ia])[:, None]
            rb = b.P[ib] + b.D[ib] + b.N[ib] * (hb * b.T[ib])[:, None]
            # where it stays open, the sides keep the gap the SIM left (a lifted patch must not widen it)
            left = (b.P[ib] - a.P[ia]) * _smooth((S["gap"] - self.gap) / FADE)[:, None]
            rows.append(np.c_[off[a.i] + ia, off[b.i] + ib])
            rhs.append(rb - ra - left)
        g = np.concatenate(gaps) * 1000 if gaps else np.zeros(1)
        self.report["seams"] = {"sim_gap_p95_mm": round(float(np.percentile(g, 95)), 2), "sim_gap_max_mm": round(float(g.max()), 2),
                                "open_pct": round(float((g >= self.gap * 1000).mean() * 100), 2)}
        self.hit = [np.zeros(p.nb, bool) for p in ps]
        if not rows or not sum(map(len, rows)):
            return
        R, y = np.vstack(rows), np.vstack(rhs)
        m, n = len(R), off[-1]
        C = sp.csr_matrix((np.r_[np.ones(m), -np.ones(m)], (np.r_[np.arange(m), np.arange(m)], np.r_[R[:, 0], R[:, 1]])), (m, n))
        d = splu((sp.identity(n) + 1e6 * C.T @ C).tocsc()).solve(1e6 * (C.T @ y))  # least movement that makes the sides meet
        mv = {}
        for p in ps:
            hit = self.hit[p.i]
            hit[R[(R >= off[p.i]) & (R < off[p.i + 1])] - off[p.i]] = True
            if not hit.any():
                continue
            b = np.nonzero(hit)[0]
            K, ms = p.grid.fem()
            A = (K + sp.diags(ms / 0.006 ** 2)).tocsr()
            f = np.setdiff1d(np.arange(len(p.P)), b)
            db = d[off[p.i] + b]
            U = np.zeros_like(p.P)
            U[b] = db
            U[f] = splu(A[f][:, f].tocsc()).solve(-(A[f][:, b] @ db))
            p.D = p.D + U
            mv[p.name] = float(np.linalg.norm(db, axis=1).max() * 1000)
        self.report["seams"]["closing_shift_max_mm"] = round(max(mv.values()), 2)
        self.report["seams"]["closing_shift_by_piece_mm"] = {k: round(v, 2) for k, v in mv.items()}

    def _inset(self, p, ids, w):
        """pattern points w inside the outline at ring vertices"""
        return p.uv[ids] + _unit(p.uv[ids + p.nb] - p.uv[ids]) * w

    def _build(self):
        """Closed hides: outer and inner face, rounded walls on free (and open) edges, rolls round folded seams, welds elsewhere."""
        ps, V, UV, F, FU, PID = self.parts, [], [], [], [], []
        n = 0

        def add(P, uv):
            nonlocal n
            V.append(P), UV.append(uv)
            n += len(P)
            return np.arange(n - len(P), n)

        def faces(f, i, flip=False):
            f = f[:, ::-1] if flip else f
            F.append(f), PID.append(np.full(len(f), i))
        shut = [np.zeros(p.nb, bool) for p in ps]  # ring edges joined to another piece
        for S in self.seams:
            k = S["ok"][1:] & S["ok"][:-1]
            shut[S["a"][0]][S["ea"][k]] = True
            shut[S["b"][0]][S["eb"][k]] = True
        for p in ps:
            nb, s = p.nb, shut[p.i]
            sp_, nx, pv = np.roll(s, 1), np.r_[1:nb, 0], np.r_[nb - 1, 0:nb - 1]  # edge before is shut; neighbours
            Y = p.P + p.D
            r = np.minimum(0.35 * p.T[:nb], p.r)
            o = (Y[:nb] - Y[nb:2 * nb]) * (r / p.inset)[:, None]  # outline minus the start of the rounding
            # where a free edge runs into a seam the rounding carries on across it: step back along the seam line
            o = np.where((s & ~sp_)[:, None], _unit(Y[:nb] - Y[nx]) * r[:, None], o)
            o = np.where((sp_ & ~s)[:, None], _unit(Y[:nb] - Y[pv]) * r[:, None], o)
            o[s & sp_] = 0
            bot = Y.copy()
            bot[:nb] -= o
            p.top, p.bot = add(bot + p.N * p.T[:, None], p.uv), add(bot, p.uv)
            N, T = p.N[:nb], p.T[:nb, None]
            r = np.where(s & sp_, 0, r)[:, None]
            up = [bot[:nb] + N * (T - r + r * np.sin(a)) + o * np.cos(a) for a in ARC]
            dn = [bot[:nb] + N * (r - r * np.sin(a)) + o * np.cos(a) for a in ARC[::-1]]
            p.col = np.stack([p.top[:nb]] + [add(q, p.uv[:nb]) for q in up + dn] + [p.bot[:nb]])  # wall profile, top to bottom
            fl = p.sgn < 0
            faces(p.top[p.F], p.i, fl), faces(p.bot[p.F], p.i, not fl)
            e = np.nonzero(~s)[0]
            j = (e + 1) % nb
            for c0, c1 in zip(p.col[:-1], p.col[1:]):
                q = np.vstack([np.c_[c0[e], c1[e], c1[j]], np.c_[c0[e], c1[j], c0[j]]])
                faces(q, p.i, (p.sgn > 0) != p.ccw)
        E = []
        for S in self.seams:
            a, b, k = ps[S["a"][0]], ps[S["b"][0]], S["ok"]
            ia, ib = S["ia"][k], S["ib"][k]
            if not S["fold"]:
                E.append(np.c_[a.col[:, ia].ravel(), b.col[:, ib].ravel()])
                continue
            lo, up = (a, ia), (b, ib)
            if not S["b_over"]:
                lo, up = up, lo
            E.append(np.c_[lo[0].top[lo[1]], up[0].bot[up[1]]])
        X = np.vstack(V)
        E = np.vstack(E) if E else np.zeros((0, 2), int)
        _, lab = connected_components(sp.coo_matrix((np.ones(len(E)), (E[:, 0], E[:, 1])), (n, n)), directed=False)
        X = np.stack([np.bincount(lab, X[:, c]) for c in range(3)], 1) / np.bincount(lab)[:, None]  # welded points at their mean
        X = [X]
        base, UVw = len(X[0]), np.zeros((len(X[0]), 2))
        UVw[lab[::-1]] = np.vstack(UV)[::-1]
        uvc = np.vstack(UV)
        allF = np.vstack(F)
        FU, allF, PID = uvc[allF], lab[allF], np.concatenate(PID)
        xF, xU, xP, xV = [], [], [], [UVw]
        for S in self.seams:  # folded seam: the hide rolls round from the inner face of the lower piece to the outer face above
            if not S["fold"]:
                continue
            a, b = ps[S["a"][0]], ps[S["b"][0]]
            lo, il, up, iu = (a, S["ia"], b, S["ib"]) if S["b_over"] else (b, S["ib"], a, S["ia"])
            p0, p1, c = lab[lo.bot[il]], lab[up.top[iu]], lab[lo.top[il]]
            Z = X[0]
            r0, r1 = Z[p0] - Z[c], Z[p1] - Z[c]
            l0, l1 = np.linalg.norm(r0, axis=1, keepdims=True), np.linalg.norm(r1, axis=1, keepdims=True)
            w = _unit(_unit(lo.P[il] - lo.P[il + lo.nb]) + _unit(up.P[iu] - up.P[iu + up.nb]))
            d0, d1 = _unit(r0), _unit(r1)
            op = np.clip((1 - (d0 * d1).sum(1, keepdims=True)) / 2, 0, 1)  # 1: folded flat, 0: laid open
            K, rows = 8, [p0]
            for f in np.arange(1, K) / K:
                dr = _unit(d0 * np.cos(np.pi * f / 2) ** 2 + d1 * np.sin(np.pi * f / 2) ** 2 + w * op * np.sin(np.pi * f) * 0.5 * np.pi / 2)
                X.append(Z[c] + dr * (l0 + (l1 - l0) * f))
                rows.append(np.arange(base, base + len(c)))
                base += len(c)
                xV.append(up.uv[iu])
            rows.append(p1)
            e = np.nonzero(S["ok"][1:] & S["ok"][:-1])[0]
            Xa, q = np.vstack(X), []
            for u0, u1 in zip(rows[:-1], rows[1:]):
                q.append((np.c_[u0[e], u1[e], u1[e + 1]], np.c_[iu[e], iu[e], iu[e + 1]]))
                q.append((np.c_[u0[e], u1[e + 1], u0[e + 1]], np.c_[iu[e], iu[e + 1], iu[e + 1]]))
            bf, af = np.r_[False, S["ok"][:-1]], np.r_[S["ok"][1:], False]
            caps = [(np.zeros((0, 3), int),) * 2]
            for v in np.nonzero(S["ok"] & (bf != af))[0]:  # close the end of the roll against both cut edges
                lp = np.r_[lab[lo.col[1:, il[v]]], [q_[v] for q_ in rows[1:-1]], lab[up.col[:-1, iu[v]]]].astype(int)
                t3 = np.c_[np.full(len(lp) - 1, c[v]), lp[:-1], lp[1:]]
                nn = np.cross(Xa[t3[:, 1]] - Xa[t3[:, 0]], Xa[t3[:, 2]] - Xa[t3[:, 0]]).sum(0)
                if nn @ (Xa[c[v]] - Xa[c[v + (1 if af[v] else -1)]]) < 0:
                    t3 = t3[:, ::-1]
                caps.append((t3, np.full_like(t3, iu[v])))
            f, g = np.vstack([t[0] for t in q]), np.vstack([t[1] for t in q])
            cen = np.tile((Xa[c[e]] + Xa[c[e + 1]]) / 2, (len(f) // max(len(e), 1), 1))
            nn = np.cross(Xa[f[:, 1]] - Xa[f[:, 0]], Xa[f[:, 2]] - Xa[f[:, 0]])
            bad = (nn * (Xa[f].mean(1) - cen)).sum(1) < 0
            f[bad], g[bad] = f[bad][:, ::-1], g[bad][:, ::-1]
            f, g = np.vstack([f] + [t[0] for t in caps]), np.vstack([g] + [t[1] for t in caps])
            xF.append(f), xU.append(up.uv[g]), xP.append(np.full(len(f), up.i))
        self.V, self.uv = np.vstack(X), np.vstack(xV)
        self.F, self.uvF, self.Fpid = np.vstack([allF] + xF), np.concatenate([FU] + xU), np.concatenate([PID] + xP)
        ok = (self.F[:, 0] != self.F[:, 1]) & (self.F[:, 1] != self.F[:, 2]) & (self.F[:, 0] != self.F[:, 2])
        self.F, self.uvF, self.Fpid = self.F[ok], self.uvF[ok], self.Fpid[ok]
        for p in ps:
            p.top, p.bot = lab[p.top], lab[p.bot]
        self.report["mesh"] = {"verts": int(len(self.V)), "tris": int(len(self.F))}

    # ---- what the rest of the render uses ----------------------------------------------------------------------------
    def surf(self, piece_index, uv):
        """pattern points (n,2) m -> (P on the OUTER face, N outward unit normal)"""
        p, uv = self.parts[piece_index], np.atleast_2d(np.asarray(uv, float))
        P, N = self._ct(p, uv)
        return P + p.grid.linear(p.D, uv) + N * self._thick(p, uv)[:, None], N

    def under(self, piece_index, uv):
        """the same for the inner face, out of the leather on that side: what shows of a lapel cut in one with its front"""
        P, N = self.surf(piece_index, uv)
        return P - N * self._thick(self.parts[piece_index], np.atleast_2d(np.asarray(uv, float)))[:, None], -N

    def edge_uv(self, piece_index, line=None, inset=0.003, step=None):
        """Polyline `inset` m inside pattern edge `line` (its direction kept, corners kept; None: the whole outline, closed).
        It stops `inset` short of neighbouring free edges, so rows meet in the corners, but runs right up to a sewn one."""
        p, L = self.parts[piece_index], self.meshes[piece_index]["piece"].lines
        full = shapely.Polygon(np.vstack([l[:-1] for l in L]))
        if line is None:
            g = max(shapely.get_parts(full.buffer(-inset, join_style="mitre")), key=shapely.area).exterior
            g = shapely.LineString(shapely.get_coordinates(g))
        else:
            ln = shapely.LineString(L[line])
            g = shapely.offset_curve(ln, inset if p.ccw else -inset, join_style="mitre", mitre_limit=3.0)
            reg = full
            k = np.array([q[0] for q in self.meshes[piece_index]["seq"]])[np.floor(self.ring[piece_index] + 1e-9).astype(int)]
            B = p.uv[:p.nb]
            oth = np.stack([B, np.roll(B, -1, 0)], 1)[~p.sewn & (k != line)]
            if len(oth):
                reg = reg.difference(shapely.multilinestrings(list(oth)).buffer(inset * 0.999))
            g = shapely.intersection(g, reg)
            g = shapely.line_merge(g) if g.geom_type == "MultiLineString" else g
            g = max((q for q in shapely.get_parts(g) if q.geom_type == "LineString"), key=shapely.length, default=None)
            if g is None or g.is_empty:  # an edge shorter than the inset
                return np.zeros((0, 2))
            if ln.project(shapely.Point(g.coords[0])) > ln.project(shapely.Point(g.coords[-1])):
                g = g.reverse()
        C = shapely.get_coordinates(g)
        C = C[np.r_[True, np.linalg.norm(np.diff(C, axis=0), axis=1) > 1e-7]]
        n = np.maximum(1, np.ceil(np.linalg.norm(np.diff(C, axis=0), axis=1) / (step or self.h)).astype(int))
        return np.vstack([np.linspace(a, b, m, endpoint=False) for a, b, m in zip(C[:-1], C[1:], n)] + [C[-1:]])

    def items(self, color, mat, tones=None, tmat=None, name="garment"):
        """Render items, one per leather tone (spec "tone"). Solid already: no "thick", no "subsurf". "uv" is the pattern position
        in metres per vertex; "uv_face" (m,3,2) is the same per triangle corner, right on both sides of a welded seam."""
        tone = np.array([p.spec.get("tone", "") or "" for p in self.parts], object)[self.Fpid]
        out = []
        for tn in sorted(set(tone)):
            m = tone == tn
            u, f = np.unique(self.F[m], return_inverse=True)
            out.append({"name": f"{name}_{tn or 'main'}", "V": self.V[u], "F": f.reshape(-1, 3), "uv": self.uv[u], "uv_face": self.uvF[m],
                        "mat": (tmat or {}).get(tn, mat), "color": (tones or {}).get(tn, color), "smooth": True})
        return out


def raggedness(P, win=0.025):
    """RMS distance (m) of the points of an open or closed edge polyline from a local quadratic fit over `win` m of arc:
    corners count on every version alike; a clean curve scores ~0."""
    P = np.asarray(P, float)
    s = _arclen(P)
    res = []
    for i in range(len(P)):
        m = np.abs(s - s[i]) <= win / 2
        if m.sum() < 5 or s[i] < win / 2 or s[i] > s[-1] - win / 2:
            continue
        A = np.vander((s[m] - s[i]) / win, 3)
        c = np.linalg.lstsq(A, P[m], rcond=None)[0]
        res.append(P[i] - c[2])
    return float(np.sqrt((np.asarray(res) ** 2).sum(1).mean())) if res else float("nan")
