"""Relax a photo-true coat surface until flat leather can make it, and say where the curvature sits.

relax(coat)          moves the 3D surface as little as possible until each shell panel is an isometric bend of a flat piece.
                     3D positions X (one vertex per seam point, so seams cannot open) and every panel's 2D pattern u are
                     solved TOGETHER by damped Gauss-Newton. Alternating flatten / drape minimises the same energy but
                     creeps, because removing Gaussian curvature needs long-range moves in both at once.
                       W   * area * |metric(X) - metric(u)|^2     leather does not stretch; both sides of a seam share the
                                                                  3D edge, so 2D seam lengths come out equal as well
                       1   * area * |X - target|^2                stay on the photo (outline vertices weighted up in x, z)
                       L0^4* area * |second derivative of (X - target)|^2   the MOVE is smooth, so no ripples; zero across
                                                                  creases and armholes, weak across other seams
                       contact                                    layers that lie over each other keep their side
curvature_map(coat)  integrated Gaussian curvature (angle defect) per panel and where it concentrates.
suggest()            tries edits of body.py constants one at a time and ranks them by the curvature they remove.
Simulation only, nothing built or toiled.
"""
import copy
import time
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla
from scipy.sparse.csgraph import connected_components
from scipy.interpolate import PchipInterpolator as Pchip
from scipy.spatial import cKDTree

SHARP = np.radians(35)            # a hinge already folded this far in the target counts as a crease


# ---- small mesh helpers ----------------------------------------------------------------------------------------------
def _frames(V, F):
    """each triangle laid in its own plane: (b - a), (c - a) as 2D rows (m, 2, 2); areas; unit normals"""
    e1, e2 = V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]
    n = np.cross(e1, e2); a2 = np.linalg.norm(n, axis=1); l = np.linalg.norm(e1, axis=1)
    D = np.zeros((len(F), 2, 2))
    D[:, 0, 0] = l; D[:, 1, 0] = (e1 * e2).sum(1) / l; D[:, 1, 1] = a2 / l
    return D, a2 / 2, n / a2[:, None]


def strain(V, F, uv):
    """largest |principal stretch - 1| of the flat piece -> 3D surface, per triangle; flipped triangles read inf"""
    D, _, _ = _frames(V, F)
    E = np.stack([uv[F[:, 1]] - uv[F[:, 0]], uv[F[:, 2]] - uv[F[:, 0]]], 1)
    d = np.linalg.det(E)
    s = np.linalg.svd(np.linalg.solve(np.where(d[:, None, None] == 0, np.eye(2), E), D), compute_uv=False)
    return np.where(d > 0, np.abs(s - 1).max(1), np.inf)


def _edges(F):
    """unique edges (k, 2), and for two-sided ones the opposite vertices and triangles"""
    H = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]); o = np.r_[F[:, 2], F[:, 0], F[:, 1]]
    t = np.tile(np.arange(len(F)), 3); S = np.sort(H, 1)
    k = np.lexsort((S[:, 1], S[:, 0])); S, o, t = S[k], o[k], t[k]
    new = np.r_[True, (S[1:] != S[:-1]).any(1)]; st = np.flatnonzero(new); c = np.diff(np.r_[st, len(S)])
    two = st[c == 2]
    return S[st[c == 1]], S[two], np.c_[o[two], o[two + 1]], np.c_[t[two], t[two + 1]]


def _hinges(V, F):
    """quadratic bending rows on interior edges: coefficient of the 4 vertices; row . X = 0 on a flat sheet"""
    _, e, o, t = _edges(F)
    q = np.c_[e, o]; a, b, c, d = (V[q[:, i]] for i in range(4))
    cot = lambda p, x, y: ((x - p) * (y - p)).sum(1) / np.maximum(np.linalg.norm(np.cross(x - p, y - p), axis=1), 1e-9)
    c1, c2, c3, c4 = cot(a, b, c), cot(a, b, d), cot(b, a, c), cot(b, a, d)
    _, A, n = _frames(V, F); ar = A[t].sum(1)
    K = np.c_[c3 + c4, c1 + c2, -(c1 + c3), -(c2 + c4)] * np.sqrt(3 / ar)[:, None]
    ang = np.arccos(np.clip((n[t[:, 0]] * n[t[:, 1]]).sum(1), -1, 1))
    return q, K, ang, t


def _vertex_area(V, F):
    return np.bincount(F.ravel(), np.repeat(_frames(V, F)[1] / 3, 3), len(V))


def _rows(idx, val, n):
    """sparse matrix from per-row column lists"""
    m, k = idx.shape
    return sp.csr_matrix((val.ravel(), idx.ravel(), np.arange(0, m * k + 1, k)), shape=(m, n))


def _factor(H):
    return sla.splu(H.tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options=dict(SymmetricMode=True))


# ---- first flattening ------------------------------------------------------------------------------------------------
def flatten(V, F, iters=30):
    """least-squares conformal map, then as-rigid-as-possible local/global steps. Returns uv (n, 2), centred."""
    n = len(V); D, A, _ = _frames(V, F);
    G = np.linalg.inv(D)                                     # grad u = G @ [u1-u0, u2-u0]
    g = np.stack([-G.sum(2), G[:, :, 0], G[:, :, 1]], 2)     # (m, 2, 3)
    w = np.sqrt(A)[:, None]
    gx, gy = _rows(F, g[:, 0] * w, n), _rows(F, g[:, 1] * w, n)
    i0 = int(np.argmax(np.linalg.norm(V - V.mean(0), axis=1))); i1 = int(np.argmax(np.linalg.norm(V - V[i0], axis=1)))
    J = sp.bmat([[gx, -gy], [gy, gx]]).tocsc()               # Cauchy-Riemann
    fix = np.array([i0, i1, n + i0, n + i1]); val = np.array([0, np.linalg.norm(V[i0] - V[i1]), 0, 0])
    free = np.setdiff1d(np.arange(2 * n), fix); Jf = J[:, free]
    z = np.zeros(2 * n); z[fix] = val
    z[free] = sla.spsolve((Jf.T @ Jf).tocsc(), -Jf.T @ (J[:, fix] @ val))
    u = np.c_[z[:n], z[n:]]
    L = (gx.T @ gx + gy.T @ gy).tocsc(); lu = _factor(L + sp.identity(n) * 1e-9 * L.diagonal().mean())
    gx, gy = _rows(F, g[:, 0] * A[:, None], n), _rows(F, g[:, 1] * A[:, None], n)
    for _ in range(iters):
        M = np.einsum("mik,mkj->mij", g, u[F])               # rows = d/dx, d/dy of (u, v)
        a, b = M[:, 0, 0] + M[:, 1, 1], M[:, 0, 1] - M[:, 1, 0]; r = np.hypot(a, b) + 1e-12
        u = lu.solve(gx.T @ np.c_[a / r, b / r] + gy.T @ np.c_[-b / r, a / r])
    return u - u.mean(0)


# ---- the welded coat -------------------------------------------------------------------------------------------------
class Weld:
    """all shell panels in one vertex list; points sewn together are one vertex"""
    def __init__(self, coat):
        self.names = [p.name for p in coat.panels.values() if p.kind == "shell"]
        P = [coat.panels[n] for n in self.names]
        self.off = np.r_[0, np.cumsum([len(p.V) for p in P])]; at = dict(zip(self.names, self.off))
        V = np.vstack([p.V for p in P]); I, J = [], []
        for a, ea, b, eb, _ in coat.seams:
            if a in at and b in at:
                I.append(at[a] + np.asarray(coat.panels[a].edges[ea])); J.append(at[b] + np.asarray(coat.panels[b].edges[eb]))
        I, J = (np.concatenate(k) if k else np.zeros(0, int) for k in (I, J))
        self.n, self.id = connected_components(sp.coo_matrix((np.ones(len(I)), (I, J)), shape=(len(V),) * 2), directed=False)
        cnt = np.bincount(self.id)
        self.X = np.c_[tuple(np.bincount(self.id, V[:, k]) / cnt for k in range(3))]
        self.Fu = np.vstack([p.F + o for p, o in zip(P, self.off)])      # panel-local (pattern) vertices
        self.F = self.id[self.Fu]                                         # welded (3D) vertices
        self.tri_panel = np.repeat(np.arange(len(P)), [len(p.F) for p in P])
        self.vert_panel = np.repeat(np.arange(len(P)), np.diff(self.off))
        self.armhole = self._pairs(coat, at, [(a, e) for a, e, _, _, k in coat.seams if k == "armhole" and a in at])
        cr = []
        for n, p in zip(self.names, P):
            for c in p.meta.get("creases", []):
                cr.append((n, c))
        mc = coat.meta.get("creases", [])
        for n, c in (mc.items() if isinstance(mc, dict) else mc):
            if n in at:
                cr += [(n, k) for k in (c if isinstance(c, (list, tuple)) and len(c) and not np.isscalar(c[0]) or
                                        isinstance(c, (list, tuple)) and len(c) and isinstance(c[0], str) else [c])]
        self.crease = self._pairs(coat, at, cr)

    def _pairs(self, coat, at, items):
        s = set()
        for n, e in items:
            c = self.id[at[n] + np.asarray(coat.panels[n].edges[e] if isinstance(e, str) else e, int)]
            s |= {(min(a, b), max(a, b)) for a, b in zip(c[:-1].tolist(), c[1:].tolist())}
        return s

    def panel(self, k):
        """(slice of pattern vertices, local faces, welded ids)"""
        sl = slice(self.off[k], self.off[k + 1])
        return sl, self.Fu[self.tri_panel == k] - self.off[k], self.id[sl]


def outline(X, F):
    """front-view outline (x, z) of everything; the back view is its mirror image. shapely geometry"""
    import shapely
    T = X[F][:, :, [0, 2]]
    e1, e2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    T = T[np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) > 1e-3]
    return shapely.union_all(shapely.buffer(shapely.polygons(T), 0.05, quad_segs=1, join_style="mitre"))


def _outline_dist(X, g):
    import shapely
    return shapely.distance(shapely.points(X[:, 0], X[:, 2]), g.boundary)


def silhouette_change(g0, g1, step=5.0):
    """distance from the new outline to the old one and back, sampled every 5 mm: mean, p95, max (mm). Gaps under 16 mm
    between sleeve and body are filled first: a slit that opens or shuts would otherwise read as its full height."""
    import shapely
    g0, g1 = (shapely.buffer(shapely.buffer(g, 8), -8) for g in (g0, g1))
    d = []
    for a, b in ((g0, g1), (g1, g0)):
        B = a.boundary; p = shapely.line_interpolate_point(B, np.arange(0, B.length, step)) if B.geom_type == "LineString" else \
            np.concatenate([shapely.line_interpolate_point(l, np.arange(0, l.length, step)) for l in B.geoms])
        d.append(shapely.distance(p, b.boundary))
    d = np.concatenate(d)
    return dict(mean=float(d.mean()), p95=float(np.percentile(d, 95)), max=float(d.max()))


# ---- contact ---------------------------------------------------------------------------------------------------------
def _closest(P, T):
    """closest point of each point to its triangle(s): P (..., 3), T (..., 3, 3) -> barycentric (..., 3)"""
    a, b, c = T[..., 0, :], T[..., 1, :], T[..., 2, :]; dot = lambda u, v: (u * v).sum(-1)
    ab, ac, ap = b - a, c - a, P - a
    d00, d01, d11, d20, d21 = dot(ab, ab), dot(ab, ac), dot(ac, ac), dot(ap, ab), dot(ap, ac)
    den = np.maximum(d00 * d11 - d01 ** 2, 1e-12)
    v, w = (d11 * d20 - d01 * d21) / den, (d00 * d21 - d01 * d20) / den
    best = np.stack([1 - v - w, v, w], -1); inside = (best >= 0).all(-1)
    bd = np.where(inside, 0.0, np.inf)
    for i, j in ((0, 1), (1, 2), (2, 0)):
        p, q = T[..., i, :], T[..., j, :]; e = q - p
        t = np.clip(dot(P - p, e) / np.maximum(dot(e, e), 1e-12), 0, 1)
        d = np.linalg.norm(P - p - t[..., None] * e, axis=-1); B = np.zeros(best.shape); B[..., i] = 1 - t; B[..., j] = t
        m = d < bd; bd = np.where(m, d, bd); best = np.where(m[..., None], B, best)
    return best


def contacts(W, X, reach=12.0, side=None):
    """Layers lying over each other: vertices of panel a within reach of the face of panel b, away from any seam joining
    the two. Returns arrays v, tri, bary, n, gap (signed, + = on the side it belongs) and the side of every panel pair.
    The side is the one most of the pair's vertices are on in the target, so a target that already crosses shows up."""
    # graph distance from seams: skip vertices within three rings of a vertex the two panels share
    nP = len(W.names); E = np.vstack([W.F[:, [0, 1]], W.F[:, [1, 2]], W.F[:, [2, 0]]])
    Adj = sp.csr_matrix((np.ones(2 * len(E), np.int8), (np.r_[E[:, 0], E[:, 1]], np.r_[E[:, 1], E[:, 0]])), shape=(W.n, W.n)) + sp.identity(W.n, dtype=np.int8)
    M = sp.csr_matrix((np.ones(len(W.id)), (W.id, W.vert_panel)), shape=(W.n, nP)); own = M.toarray() > 0
    near = own.astype(float)
    for _ in range(3):
        near = (Adj @ near > 0).astype(float)
    bary_c = X[W.F].mean(1); nr = _frames(X, W.F)[2]; out = []; side = {} if side is None else side
    bv = np.unique(_edges(W.Fu)[0]); isb = np.zeros(len(W.id), bool); isb[bv] = True
    lo, hi = np.array([X[W.id[W.off[k]:W.off[k + 1]]].min(0) for k in range(nP)]), np.array([X[W.id[W.off[k]:W.off[k + 1]]].max(0) for k in range(nP)])
    for b in range(nP):
        tb = np.flatnonzero(W.tri_panel == b); tree = cKDTree(bary_c[tb])
        for a in range(nP):
            if a == b or (lo[a] > hi[b] + reach).any() or (lo[b] > hi[a] + reach).any():
                continue
            v = np.unique(W.id[W.off[a]:W.off[a + 1]]); v = v[near[v, b] == 0]
            if not len(v):
                continue
            d, k = tree.query(X[v], k=min(8, len(tb)), distance_upper_bound=reach + 15)
            m = np.isfinite(d[:, 0]); v, k = v[m], k[m]
            if not len(v):
                continue
            k = np.where(k >= len(tb), k[:, :1], k); T = X[W.F[tb[k]]]
            B = _closest(X[v][:, None], T); r = X[v][:, None] - np.einsum("vkc,vkci->vki", B, T)
            d = np.linalg.norm(r, axis=2); j = d.argmin(1); i = np.arange(len(v)); B, r, t = B[i, j], r[i, j], tb[k[i, j]]
            g = (r * nr[t]).sum(1)
            # closest point on b's rim: the vertex is beside the panel, not over it
            rim = ((B < 1e-9) | isb[W.Fu[t]]).all(1)
            m = (d[i, j] < reach) & ~rim
            if not m.any():
                continue
            key = (W.names[a], W.names[b])
            s = side.setdefault(key, 1.0 if (g[m] > 0).mean() >= 0.5 else -1.0)
            out.append((v[m], t[m], B[m], nr[t[m]] * s, g[m] * s))
    if not out:
        return None, side
    return [np.concatenate(k) for k in zip(*out)], side


# ---- measures --------------------------------------------------------------------------------------------------------
def _smooth(W, X, hq, mask):
    n = _frames(X, W.F)[2]; a = np.degrees(np.arccos(np.clip((n[hq[:, 0]] * n[hq[:, 1]]).sum(1), -1, 1)))[mask]
    return dict(p95=float(np.percentile(a, 95)), max=float(a.max()))


def _panel_strain(W, X, u):
    out = {}
    for k, n in enumerate(W.names):
        sl, F, ids = W.panel(k); s = strain(X[ids], F, u[sl])
        out[n] = dict(p95=float(np.percentile(s, 95)), max=float(s.max()))
    return out


def _seam2d(W, coat, u):
    """largest difference in flat length (mm) between the two sides of a seam"""
    at = dict(zip(W.names, W.off)); L = lambda p, e: np.linalg.norm(np.diff(u[at[p] + np.asarray(coat.panels[p].edges[e])], axis=0), axis=1).sum()
    d = [(float(abs(L(a, ea) - L(b, eb))), f"{a}.{ea}|{b}.{eb}") for a, ea, b, eb, _ in coat.seams if a in at and b in at]
    return dict(zip(("max_mm", "seam"), max(d))) if d else dict(max_mm=0.0, seam="")


# ---- solver ----------------------------------------------------------------------------------------------------------
def relax(coat, tol=0.01, tol_max=0.02, panel_tol=None, smooth_len=45.0, outline_weight=30.0, seam_bend=0.1, gap=2.0, stiff=3e5, steps=24, verbose=False):
    """-> (new Coat with V moved and uv filled, report dict). The input coat is the photo target and is not changed.
    tol / tol_max: stop once every panel has p95 and max strain under these. stiff: starting leather stiffness (mm^2);
    from there each triangle's stiffness is raised while its neighbourhood strains more than the tolerance and lowered while it
    strains less, so the surface gives up only as much photo shape as the leather asks for, where it asks.
    panel_tol: {name prefix: p95 strain} for panels that may take more, e.g. a sleeve cap eased in by wetting and shrinking.
    smooth_len: bumps in the move shorter than this (mm) are suppressed. gap: layers keep at least this much air."""
    t0 = time.time(); W = Weld(coat); T = W.X; n, m = W.n, len(W.id); N = 3 * n + 2 * m
    u0 = np.zeros((m, 2))
    for k in range(len(W.names)):
        sl, F, ids = W.panel(k); u0[sl] = flatten(T[ids], F)
    D, A, _ = _frames(T, W.F); Ai = np.linalg.inv(D)
    # metric residual: G = Ai [e1.e1 e1.e2; . e2.e2] Ai^T (half of it: Green strain), rows xx, yy, sqrt2 xy
    def metric(E):
        d1 = np.einsum("mab,mbk->mak", Ai, E)            # (m, 2, dim): derivatives along the triangle's own axes
        return d1, 0.5 * np.stack([(d1[:, 0] ** 2).sum(1), (d1[:, 1] ** 2).sum(1), 2 ** .5 * (d1[:, 0] * d1[:, 1]).sum(1)], 1)
    g = np.stack([-Ai.sum(2), Ai[:, :, 0], Ai[:, :, 1]], 2)      # shape gradients (m, 2, 3)
    def jac(d1):
        x, y = d1[:, 0][:, None, :], d1[:, 1][:, None, :]; gx, gy = g[:, 0][:, :, None], g[:, 1][:, :, None]
        return np.stack([gx * x, gy * y, 2 ** -.5 * (gx * y + gy * x)], 1)      # (m, 3, vertex, dim)
    ix = (3 * W.F[:, :, None] + np.arange(3)).reshape(len(A), -1); iu = 3 * n + (2 * W.Fu[:, :, None] + np.arange(2)).reshape(len(A), -1)
    idx = np.repeat(np.c_[ix, iu][:, None], 3, 1).reshape(-1, 15)
    # sewn edges: each side's flat length tied hard to the one 3D edge they share, so both sides come out equal
    be = _edges(W.Fu)[0]; cnt = np.bincount(W.id, minlength=n)[W.id]; be = be[(cnt[be] > 1).all(1)]; bx = W.id[be]
    l0 = np.linalg.norm(T[bx[:, 1]] - T[bx[:, 0]], axis=1); SW = (30 * stiff) ** .5
    ie = np.c_[(3 * bx[:, :, None] + np.arange(3)).reshape(len(be), 6), 3 * n + (2 * be[:, :, None] + np.arange(2)).reshape(len(be), 4)]
    def sewn(X, u):
        a, b = X[bx[:, 1]] - X[bx[:, 0]], u[be[:, 1]] - u[be[:, 0]]
        return a, b, SW * ((a ** 2).sum(1) - (b ** 2).sum(1)) / (2 * l0)
    # constant part: target + smooth move
    av = _vertex_area(T, W.F); wt = np.repeat(av[:, None], 3, 1)
    g0 = outline(T, W.F); sil = _outline_dist(T, g0) < 1.0
    wt[sil] *= [outline_weight, 1, outline_weight]
    q, K, ang, ht = _hinges(T, W.F)
    pair = [(a, b) for a, b in np.sort(q[:, :2], 1).tolist()]
    cross = W.tri_panel[ht[:, 0]] != W.tri_panel[ht[:, 1]]
    free = np.array([p in W.crease or p in W.armhole for p in pair], bool) | (ang > SHARP)
    wh = np.where(free, 0.0, np.where(cross, seam_bend, 1.0)) * smooth_len ** 4
    inner = ~cross & ~free
    Bq = _rows(q, K * np.sqrt(wh)[:, None], n); Hs = (Bq.T @ Bq)
    Hc = sp.kron(Hs, sp.identity(3)) + sp.diags(wt.ravel()); Hc = sp.block_diag([Hc, sp.csr_matrix((2 * m, 2 * m))]).tocsr()
    _, side = contacts(W, T)
    X, u = T.copy(), u0.copy(); tw = np.ones(len(A)); log = []; C = None; S = float(stiff)
    def energy(X, u, S, C):
        e1 = metric(np.stack([X[W.F[:, 1]] - X[W.F[:, 0]], X[W.F[:, 2]] - X[W.F[:, 0]]], 1))[1]
        e2 = metric(np.stack([u[W.Fu[:, 1]] - u[W.Fu[:, 0]], u[W.Fu[:, 2]] - u[W.Fu[:, 0]]], 1))[1]
        d = X - T; c = 0.0
        if C is not None:
            r = np.minimum(_gap(X, C) - C[5], 0); c = (CW * r ** 2).sum()
        return S * (A * tw * ((e1 - e2) ** 2).sum(1)).sum() + (wt * d ** 2).sum() + (d * (Hs @ d)).sum() + (sewn(X, u)[2] ** 2).sum() + c
    _gap = lambda X, C: ((X[C[0]] - np.einsum("vc,vci->vi", C[2], X[W.F[C[1]]])) * C[3]).sum(1)
    CW = 50 * float(np.median(av))
    pt = np.array([next((v for k, v in (panel_tol or {}).items() if nm.startswith(k)), tol) for nm in W.names]); ptol = pt[W.tri_panel]
    def worst():
        """worst panel's p95 and max strain, scaled so panels with their own tolerance count alike"""
        s = _panel_strain(W, X, u); return tuple(float(max(s[q][e] * tol / k for q, k in zip(W.names, pt))) for e in ("p95", "max"))
    done = worst(); done = done[0] < tol * .2 and done[1] < tol_max * .2
    ring = sp.csr_matrix((np.ones(3 * len(A)), (W.Fu.ravel(), np.repeat(np.arange(len(A)), 3))), shape=(m, len(A)))
    ring = ring.T @ sp.diags(1 / np.asarray(ring.sum(1)).ravel()) @ ring / 3        # mean over the triangles round a triangle
    if not done:
        for it in range(steps):
            C, _ = contacts(W, X, side=side)
            if C is not None:
                C = list(C) + [np.full(len(C[0]), gap)]
            dx, e1 = metric(np.stack([X[W.F[:, 1]] - X[W.F[:, 0]], X[W.F[:, 2]] - X[W.F[:, 0]]], 1))
            du, e2 = metric(np.stack([u[W.Fu[:, 1]] - u[W.Fu[:, 0]], u[W.Fu[:, 2]] - u[W.Fu[:, 0]]], 1))
            sw = np.sqrt(S * A * tw)[:, None]
            J = np.concatenate([jac(dx).reshape(len(A), 3, 9), -jac(du).reshape(len(A), 3, 6)], 2) * sw[:, :, None]
            J = _rows(idx, J.reshape(-1, 15), N); r = ((e1 - e2) * sw).ravel()
            H = J.T @ J + Hc; d = X - T; grad = J.T @ r; grad[:3 * n] += (wt * d + Hs @ d).ravel()
            ea, eb, r = sewn(X, u); Js = _rows(ie, np.c_[-ea, ea, eb, -eb] * (SW / l0)[:, None], N)
            H = H + Js.T @ Js; grad += Js.T @ r
            if C is not None:
                act = _gap(X, C) < C[5]
                if act.any():
                    v, t, b, nn = (c[act] for c in C[:4]); rr = (_gap(X, C) - C[5])[act] * CW ** .5
                    I = np.concatenate([v[:, None], W.F[t]], 1); cf = np.concatenate([np.ones((len(v), 1)), -b], 1)
                    Jc = _rows((3 * I[:, :, None] + np.arange(3)).reshape(len(v), -1), (cf[:, :, None] * nn[:, None] * CW ** .5).reshape(len(v), -1), N)
                    H = H + Jc.T @ Jc; grad += Jc.T @ rr
            damp = np.r_[np.full(3 * n, 1e-3 * np.median(av)), np.full(2 * m, 1e-7 * S)]
            s = -_factor(H + sp.diags(damp)).solve(grad)
            sx, su = s[:3 * n].reshape(-1, 3), s[3 * n:].reshape(-1, 2); E0 = energy(X, u, S, C); a = 1.0
            while energy(X + a * sx, u + a * su, S, C) > E0 and a > 1e-3:
                a *= 0.5
            X, u = X + a * sx, u + a * su; w = worst()
            st = strain(X[W.id], W.Fu, u)
            log.append(dict(S=S, step=a, p95=w[0], max=w[1], move=float(np.linalg.norm(X - T, axis=1).max()), t=time.time() - t0))
            if verbose:
                print({k: round(v, 5) for k, v in log[-1].items()}, flush=True)
            st = np.minimum(st, 1.0); lim = np.sqrt(ring @ st ** 2) / (0.7 * ptol)
            lim = np.maximum(lim, st / (0.7 * tol_max * ptol / tol))
            if w[0] < tol and w[1] < tol_max and a * np.abs(sx).max() < 1.0:
                break
            tw = np.clip(tw * np.clip(lim, 0.5, 4.0), 0.03, 3e3)
    out = _write(coat, W, X, u)
    dist = np.linalg.norm(X - T, axis=1); g1 = outline(X, W.F)
    def pen(X):
        C, _ = contacts(W, X, side=dict(side))
        if C is None:
            return dict(max_mm=0.0, n=0, checked=0)
        return dict(max_mm=float(max(0, -C[4].min())), n=int((C[4] < -0.1).sum()), checked=int(len(C[4])))
    gm = max((r["gap_max"] for r in out.seam_report() if all(k.split(".")[0] in W.names for k in r["seam"].split("|"))), default=0.0)
    rep = dict(strain=dict(before=_panel_strain(W, T, u0), after=_panel_strain(W, X, u)),
               move=dict(mean=float(dist.mean()), p95=float(np.percentile(dist, 95)), max=float(dist.max())),
               move_panel={n: float(dist[W.panel(k)[2]].max()) for k, n in enumerate(W.names)},
               silhouette=silhouette_change(g0, g1), dihedral=dict(before=_smooth(W, T, ht, inner), after=_smooth(W, X, ht, inner)),
               seam_gap_mm=gm, seam_2d=dict(before=_seam2d(W, coat, u0), after=_seam2d(W, coat, u)),
               penetration=dict(before=pen(T), after=pen(X)), log=log, seconds=time.time() - t0)
    w = worst(); rep["ok"] = bool(w[0] < tol and w[1] < tol_max and gm == 0)
    return out, rep


def _write(coat, W, X, u):
    """copy of the coat with the shell moved; trims and drawn lines ride on the surface under them"""
    out = copy.deepcopy(coat)
    for k, n in enumerate(W.names):
        sl, _, ids = W.panel(k); p = out.panels[n]; p.V, p.uv = X[ids].copy(), u[sl] - u[sl].mean(0)
    rest = [p for p in out.panels.values() if p.name not in W.names]
    if rest or out.lines:
        tree = cKDTree(W.X[W.F].mean(1)); mv = X - W.X
        def ride(P):
            P = np.asarray(P, float); _, k = tree.query(P, k=6); T = W.X[W.F[k]]
            B = _closest(P[:, None], T); d = np.linalg.norm(P[:, None] - np.einsum("vkc,vkci->vki", B, T), axis=2)
            i = np.arange(len(P)); j = d.argmin(1); return P + np.einsum("vc,vci->vi", B[i, j], mv[W.F[k[i, j]]])
        for p in rest:
            p.V = ride(p.V)
        for l in out.lines:
            l["P"] = ride(l["P"])
    return out


# ---- curvature -------------------------------------------------------------------------------------------------------
def curvature(V, F):
    """angle defect (rad) at interior vertices, 0 on the boundary"""
    a = np.zeros(len(V))
    for i in range(3):
        p, x, y = V[F[:, i]], V[F[:, (i + 1) % 3]], V[F[:, (i + 2) % 3]]
        a += np.bincount(F[:, i], np.arctan2(np.linalg.norm(np.cross(x - p, y - p), axis=1), ((x - p) * (y - p)).sum(1)), len(V))
    k = 2 * np.pi - a; k[np.unique(_edges(F)[0])] = 0
    return k


def curvature_map(coat, cell=60.0):
    """per shell panel, degrees: net (sum), plus / minus (sums by sign after averaging over cell mm, so mesh noise cancels), and
    spots: the three cells holding most, as centre xyz (mm) and degrees. Zero net and zero plus/minus = cuts from flat leather
    with no stretch. Each vertex's own value is in 'K' (rad)."""
    out = {}
    for p in coat.panels.values():
        if p.kind != "shell":
            continue
        k = curvature(p.V, p.F); _, c = np.unique(np.floor(p.V / cell).astype(int), axis=0, return_inverse=True); c = c.ravel()
        s = np.degrees(np.bincount(c, k)); cnt = np.bincount(c); P = np.c_[tuple(np.bincount(c, p.V[:, i]) / cnt for i in range(3))]
        o = np.argsort(-np.abs(s))[:3]
        out[p.name] = dict(net=float(s.sum()), plus=float(s[s > 0].sum()), minus=float(s[s < 0].sum()),
                           spots=[dict(at=P[i].round(0).tolist(), deg=round(float(s[i]), 2)) for i in o], K=k)
    return out


EDITS = {   # name -> (module constant, how to change it): one-at-a-time trials for suggest()
    "shoulder line straight, neck to tip (_ridge)": ("_ridge", lambda b: Pchip([0, 80, 212, 240], [905, 873, 816, 804])),
    "shoulder arch squarer (M 2.3 -> 2.8)": ("M", lambda b: 2.8),
    "shoulder arch rounder (M 2.3 -> 2.0)": ("M", lambda b: 2.0),
    "section rounder (N 2.2 -> 2.0)": ("N", lambda b: 2.0),
    "side seam 10 mm further back (SIDE_F |x| - 10 up to the waist)": ("SIDE_F", lambda b: [(x - 10 * (z > 300), z) for x, z in b.SIDE_F]),
    "princess seam 8 mm outward at waist (PRINCESS)": ("PRINCESS", lambda b: [(x + 8 * np.exp(-((z - 420) / 130) ** 2), z) for x, z in b.PRINCESS]),
    "waist shaping halved front to back (_BF, _BB)": (("bf_of", "bb_of"), lambda b: (Pchip(b._Z, 0.5 * np.array(b._BF) + 62), Pchip(b._Z, 0.5 * np.array(b._BB) + 57))),
    "yoke 20 mm lower at the armhole (YOKE)": ("YOKE", lambda b: [(x, z - 20 * (x > 60)) for x, z in b.YOKE]),
}


def suggest(h=16.0, edits=None):
    """Rebuild body.py's coat with one edit at a time and rank them. score = area-weighted rms flattening strain (%) of each
    panel group, sleeves excluded; lower is easier to cut flat. Returns [(change in torso score, name, scores)] best first."""
    from . import body
    def score():
        c = body.torso(h)[0]; out, tot = {}, [0, 0]
        for p in c.panels.values():
            s = np.minimum(strain(p.V, p.F, flatten(p.V, p.F, 15)), 1); A = _frames(p.V, p.F)[1]
            k = p.name.replace("_R", "").replace("_L", ""); out[k] = round(100 * float(np.sqrt((A * s ** 2).sum() / A.sum())), 3)
            tot[0] += (A * s ** 2).sum(); tot[1] += A.sum()
        return 100 * float(np.sqrt(tot[0] / tot[1])), out
    base, by = score(); res = [(0.0, "as built", by)]
    for name, (k, f) in (edits or EDITS).items():
        ks = k if isinstance(k, tuple) else (k,); old = [getattr(body, q) for q in ks]; new = f(body)
        try:
            for q, v in zip(ks, new if isinstance(k, tuple) else (new,)):
                setattr(body, q, v)
            t, b = score(); res.append((t / base - 1, name, b))
        except Exception as e:                      # an edit that breaks the build is reported, not hidden
            res.append((np.inf, f"{name}: build failed ({type(e).__name__})", {}))
        finally:
            for q, v in zip(ks, old):
                setattr(body, q, v)
    return sorted(res, key=lambda r: r[0])
