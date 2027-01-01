"""Flatten a form-first Coat: every 3D panel -> a flat leather piece in mm, seen from the right (outer) side.

Each panel is solved on its own, from the surface metric only (triangle edge lengths), so a lapel roll or collar fold
that turns the mesh over by 180 degrees is no obstacle: a crease does not change any length.
  1. start     LSCM (Levy et al. 2002), one direct sparse solve; if it flips a triangle, a Tutte embedding instead.
  2. solve     symmetric Dirichlet energy sum A (|J|^2 + |J^-1|^2): SLIM steps (Rabinovich et al. 2017), then projected
               Newton steps (analytic eigensystem, Smith et al. 2019) to converge. The line search never crosses a
               flip, so a flip-free start stays flip-free.
  3. seams     sewn edge segments are pulled to their 3D length by a quadratic term in the same energy, and the targets
               are rescaled until each whole edge has its 3D length, so the two sides of a seam agree.
Nothing is hidden: no dart is added, and report() says where each piece is worst. Sign convention for leather strain,
flat -> worn: + the leather must stretch, - it must shrink (ease in or ripple).
Patterns are net (no seam allowance), simulation only, DO NOT CUT.
"""
import json
import os
import re
import time

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla

from .coat import Coat

STRAIN_LIMIT = 0.03      # p95 leather strain, same limit as garment/drape.py and design/verbs.py
SEAM_LIMIT_MM = 1.5
EASE_KINDS = ("armhole", "ease")   # the two sides of these may differ in 3D on purpose: each keeps its own length


# ---- mesh ------------------------------------------------------------------------------------------------------------
# _area3, _area2 and the local frames are those of design/flatten.py; importing that package pulls in warp (GPU).
def _area3(V, F):
    return 0.5 * np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1)


def _area2(uv, F):
    a, b, c = uv[F[:, 0]], uv[F[:, 1]], uv[F[:, 2]]
    return 0.5 * ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))


def boundary(F):
    """Boundary loops as vertex id arrays, in the direction of the faces (counter-clockwise seen from outside)."""
    E = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]).astype(np.int64)
    n = int(F.max()) + 1
    b = E[~np.isin(E[:, 0] * n + E[:, 1], E[:, 1] * n + E[:, 0])]
    nx = dict(b.tolist())
    if len(nx) != len(b):
        raise ValueError("boundary touches itself at a vertex")
    loops = []
    while nx:
        s, v = next(iter(nx.items()))
        L = [s]; del nx[s]
        while v != s:
            L.append(v); v = nx.pop(v)
        loops.append(np.array(L))
    return loops


def _gradients(V, F):
    """B (t, 3, 2) with J = sum_j uv_j (outer) B_j, and the 3D areas."""
    e, g, A = V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]], _area3(V, F)
    if not (A > 1e-9 * np.median(A)).all():
        raise ValueError(f"{int((~(A > 1e-9 * np.median(A))).sum())} zero-area triangles")
    l = np.linalg.norm(e, axis=1)                                             # triangle in its own plane: (0,0) (l,0) (gx,gy)
    Bi = np.linalg.inv(np.stack([l, (g * e).sum(1) / l, 0 * l, 2 * A / l], 1).reshape(-1, 2, 2))
    return np.concatenate([-Bi.sum(1, keepdims=True), Bi], 1), A


def _jac(B, F, uv):
    return np.einsum("tja,tjb->tab", uv[F], B)


def _svd2(J):
    """signed SVD of 2x2 blocks: J = U diag(s) V^T, U and V rotations, s[:, 1] < 0 on a flip"""
    e, f = (J[:, 0, 0] + J[:, 1, 1]) / 2, (J[:, 0, 0] - J[:, 1, 1]) / 2
    g, h = (J[:, 1, 0] + J[:, 0, 1]) / 2, (J[:, 1, 0] - J[:, 0, 1]) / 2
    q, r = np.hypot(e, h), np.hypot(f, g)
    a1, a2 = np.arctan2(g, f), np.arctan2(h, e)
    th, ph = (a2 - a1) / 2, (a2 + a1) / 2
    rot = lambda a: np.stack([np.cos(a), -np.sin(a), np.sin(a), np.cos(a)], 1).reshape(-1, 2, 2)
    return rot(ph), np.stack([q + r, q - r], 1), np.swapaxes(rot(th), 1, 2)


# ---- starts ----------------------------------------------------------------------------------------------------------
def lscm(V, F):
    """Least-squares conformal map by one direct solve of the normal equations; scaled to the true area."""
    n = len(V)
    B, A = _gradients(V, F)
    w = np.sqrt(A)[:, None]
    t = np.arange(len(F))[:, None].repeat(3, 1)
    gx, gy = sp.csr_matrix(((B[:, :, 0] * w).ravel(), (t.ravel(), F.ravel())), (len(F), n)), \
        sp.csr_matrix(((B[:, :, 1] * w).ravel(), (t.ravel(), F.ravel())), (len(F), n))
    K = sp.vstack([sp.hstack([gx, -gy]), sp.hstack([gy, gx])]).tocsc()      # u_x = v_y, u_y = -v_x
    b = max(boundary(F), key=len)
    i = b[np.argmax(np.linalg.norm(V[b] - V[b].mean(0), axis=1))]
    j = b[np.argmax(np.linalg.norm(V[b] - V[i], axis=1))]
    fix = np.array([i, j, n + i, n + j]); fv = np.array([0.0, np.linalg.norm(V[i] - V[j]), 0.0, 0.0])
    free = np.setdiff1d(np.arange(2 * n), fix)
    Kf = K[:, free]
    z = np.zeros(2 * n); z[fix] = fv
    z[free] = sla.spsolve((Kf.T @ Kf).tocsc(), -(Kf.T @ (K[:, fix] @ fv)))
    uv = np.c_[z[:n], z[n:]]
    return (uv - uv.mean(0)) * np.sqrt(A.sum() / abs(_area2(uv, F).sum()))


def tutte(V, F):
    """Boundary on a circle, every inner vertex the mean of its neighbours: never flips on a disk (Tutte 1963)."""
    loops = boundary(F)
    if len(loops) != 1:
        raise ValueError(f"panel has {len(loops)} boundary loops, a flip-free start needs exactly one")
    b, n = loops[0], len(V)
    d = np.linalg.norm(V[np.roll(b, -1)] - V[b], axis=1)
    a = 2 * np.pi * np.r_[0, np.cumsum(d)[:-1]] / d.sum()
    i, j = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]).T
    W = sp.coo_matrix((np.ones(2 * len(i)), (np.r_[i, j], np.r_[j, i])), (n, n)).tocsr(); W.data[:] = 1
    L = (sp.diags(np.asarray(W.sum(1)).ravel()) - W).tocsc()
    uv = np.zeros((n, 2)); uv[b] = np.c_[np.cos(a), np.sin(a)] * np.sqrt(_area3(V, F).sum() / np.pi)
    f = np.setdiff1d(np.arange(n), b)
    if len(f):
        uv[f] = sla.splu(L[f][:, f]).solve(-(L[f][:, b] @ uv[b]))
    return uv


# ---- energy minimisation ---------------------------------------------------------------------------------------------
class _Solver:
    """min  sum A (|J|^2 + |J^-1|^2)  +  sum_e w_e (|e| - T_e)^2"""

    def __init__(self, V, F, E=None, w=None):
        self.F, self.n = F, len(V)
        self.B, self.A = _gradients(V, F)
        self.E = np.zeros((0, 2), int) if E is None else E
        self.w = np.zeros(0) if w is None else w
        n = self.n
        dof = np.stack([F, F + n], 1).reshape(-1, 6)                          # (a, j) -> a*n + vertex
        ed = np.stack([self.E, self.E + n], 1).reshape(-1, 4)
        k = lambda D: (D[:, :, None] * (2 * n) + D[:, None, :]).ravel()
        key, self.inv = np.unique(np.r_[k(dof), k(ed), np.arange(2 * n) * (2 * n + 1)], return_inverse=True)
        self.ind = key % (2 * n)
        self.ptr = np.searchsorted(key // (2 * n), np.arange(2 * n + 1))

    def energy(self, x, T):
        J = _jac(self.B, self.F, x)
        d = J[:, 0, 0] * J[:, 1, 1] - J[:, 0, 1] * J[:, 1, 0]
        if d.min() <= 0:
            return np.inf
        l = np.linalg.norm(x[self.E[:, 1]] - x[self.E[:, 0]], axis=1)
        return float((self.A * (J ** 2).sum((1, 2)) * (1 + 1 / d ** 2)).sum() + (self.w * (l - T) ** 2).sum())

    def step(self, x, T, newton):
        """(direction, gradient . direction)"""
        n, F, B, A = self.n, self.F, self.B, self.A
        U, s, V = _svd2(_jac(B, F, x))
        fp = 2 * s - 2 / s ** 3
        P = np.einsum("tak,tk,tbk->tab", U, fp, V)                             # dE/dJ
        if newton:
            s1, s2 = s.T
            r = np.sqrt(0.5)
            modes = np.array([[[1, 0], [0, 0]], [[0, 0], [0, 1]], [[0, -r], [r, 0]], [[0, r], [r, 0]]])
            lam = np.stack([2 + 6 / s1 ** 4, 2 + 6 / s2 ** 4, np.maximum(fp.sum(1) / (s1 + s2), 0),
                            2 + 2 * (s1 ** 2 + s1 * s2 + s2 ** 2) / (s1 * s2) ** 3], 1)
            Q = np.einsum("tak,mkl,tbl->tmab", U, modes, V)
            QB = np.einsum("tmab,tjb->tmaj", Q, B).reshape(len(F), 4, 6)
            H = np.einsum("tmi,tm,tmj->tij", QB, lam * A[:, None], QB)
        else:                                                                  # SLIM proxy |W (J - R)|^2
            M = np.einsum("tak,tk,tbk->tab", U, (s + 1) * (s ** 2 + 1) / s ** 3, U)
            H = 2 * np.einsum("tac,tjk,t->tajck", M, B @ np.swapaxes(B, 1, 2), A).reshape(-1, 6, 6)
        g = np.zeros((n, 2))
        gt = np.einsum("tab,tjb,t->tja", P, B, A)
        for a in (0, 1):
            g[:, a] = np.bincount(F.ravel(), gt[:, :, a].ravel(), n)
        e = x[self.E[:, 1]] - x[self.E[:, 0]]
        l = np.maximum(np.linalg.norm(e, axis=1), 1e-12); e = e / l[:, None]
        ge = (2 * self.w * (l - T))[:, None] * e
        np.add.at(g, self.E[:, 0], -ge); np.add.at(g, self.E[:, 1], ge)
        M = 2 * self.w[:, None, None] * (e[:, :, None] * e[:, None, :]
                                         + np.maximum(1 - T / l, 0)[:, None, None] * (np.eye(2) - e[:, :, None] * e[:, None, :]))
        He = np.einsum("eac,jk->eajck", M, np.array([[1.0, -1], [-1, 1]]))
        reg = np.full(2 * n, 1e-7 * np.einsum("tii->t", H).mean())             # fixes the free rigid motion
        data = np.bincount(self.inv.ravel(), np.r_[H.ravel(), He.ravel(), reg], len(self.ind))
        K = sp.csc_matrix((data, self.ind, self.ptr), (2 * n, 2 * n))          # symmetric, so csr == csc
        gv = g.T.ravel()
        d = -sla.splu(K, permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options=dict(SymmetricMode=True)).solve(gv)
        return d.reshape(2, n).T, float(gv @ d)

    def max_step(self, x, d):
        """smallest t > 0 at which some triangle reaches zero area (inf if none)"""
        a, b = x[self.F], d[self.F]
        a1, a2, b1, b2 = a[:, 1] - a[:, 0], a[:, 2] - a[:, 0], b[:, 1] - b[:, 0], b[:, 2] - b[:, 0]
        cr = lambda p, q: p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]
        qa, qb, qc = cr(b1, b2), cr(a1, b2) + cr(b1, a2), cr(a1, a2)
        D = qb ** 2 - 4 * qa * qc
        # stable smallest positive root of qa t^2 + qb t + qc (qc > 0), via 1/t
        R = np.sqrt(np.maximum(D, 0))
        inv = (-qb + R) / (2 * qc)
        m = (D >= 0) & (inv > 0)
        return 1 / inv[m].max() if m.any() else np.inf

    def run(self, x, T=None, slim=8, iters=200, tol=1e-10):
        T = np.zeros(0) if T is None else T
        e = self.energy(x, T)
        if not np.isfinite(e):
            raise ValueError("start has flipped triangles")
        for it in range(iters):
            d, gd = self.step(x, T, newton=it >= slim)
            if it >= slim and -gd < tol * e:
                break
            t = min(1.0, 0.9 * self.max_step(x, d))
            while t > 1e-12:
                y = x + t * d; ey = self.energy(y, T)
                if ey <= e + 1e-4 * t * gd:
                    break
                t *= 0.5
            else:
                break
            x, e = y, ey
        else:
            raise RuntimeError(f"flattening did not converge in {iters} steps")
        return x, e, it


# ---- panel and coat --------------------------------------------------------------------------------------------------
def _seglen(X, ids):
    return np.linalg.norm(np.diff(X[ids], axis=0), axis=1)


def strain(V, F, uv):
    """Leather strain flat -> worn per triangle: (tension >= 0, compression <= 0, area error 2D/3D - 1, flipped)."""
    B, A = _gradients(np.asarray(V, float), F)
    _, s, _ = _svd2(_jac(B, F, uv))
    bad = s[:, 1] <= 0
    s2 = np.where(bad, np.nan, s[:, 1])
    return np.maximum(1 / s2 - 1, 0), np.minimum(1 / s[:, 0] - 1, 0), s[:, 0] * s[:, 1] - 1, bad


def _grain_up(V, F, uv, grain=(0, 0, 1)):
    """Rotate so the coat's vertical points up. On a folded-over part vertical runs backwards in the flat, so if the two
    nearly cancel (a collar: stand up, fall down) the piece is laid with its long axis level. Panel.meta['grain'] picks another 3D direction."""
    B, A = _gradients(V, F)
    up = np.einsum("tja,tjb->tab", V[F], B)                                    # 3D frame of the local axes (t, 3, 2)
    J = _jac(B, F, uv)
    g = np.einsum("tab,tb,t->ta", J, np.einsum("tkb,k->tb", up, np.asarray(grain, float)), A)
    z = g[:, 0] + 1j * g[:, 1]
    m, tot = z.sum(), np.abs(z).sum()
    if abs(m) < 0.35 * tot:
        c = uv[F].mean(1); c = c - A @ c / A.sum()
        ax = complex(*np.linalg.eigh((c * A[:, None]).T @ c)[1][:, 0])          # across the long axis
        m = ax if (ax * np.conj(m)).real >= 0 else -ax
    elif abs(m) > 0.7 * tot:                                                  # a turned-over lapel must not tilt the piece
        for _ in range(20):
            m = (z * np.clip((z * np.conj(m)).real / np.maximum(np.abs(z) * abs(m), 1e-12), 0, 1) ** 8).sum()
    r = 1j * np.conj(m) / max(abs(m), 1e-12)
    w = (uv[:, 0] + 1j * uv[:, 1]) * r
    uv = np.c_[w.real, w.imag]
    return uv - uv.min(0)


def flatten_panel(V, F, chains=(), weight=10.0, seam_tol=0.05, rounds=12, ease=None):
    """One panel. chains: [(vertex ids, segment target lengths)] of sewn edges; ease: per chain, the fraction it may come
    out longer than its target. Returns (uv, info)."""
    V, F = np.asarray(V, float), np.asarray(F, int)
    if len(np.unique(F)) != len(V):
        raise ValueError("mesh has vertices no triangle uses")
    t0 = time.time()
    uv, start = lscm(V, F), "lscm"
    if (_area2(uv, F) <= 0).any():
        uv, start = tutte(V, F), "tutte"
    free, e0, n0 = _Solver(V, F).run(uv)
    uv = free
    info = dict(start=start, iters=n0, energy_free=e0 / (4 * _area3(V, F).sum()) - 1, uv_free=free)
    if len(chains):
        E = np.vstack([np.c_[c[:-1], c[1:]] for c, _ in chains])
        L = np.concatenate([t for _, t in chains])
        who = np.repeat(np.arange(len(chains)), [len(t) for _, t in chains])
        key, k = np.unique(np.sort(E, 1), axis=0, return_inverse=True)
        k = k.ravel(); cnt = np.bincount(k)
        h = np.median(L)
        S = _Solver(V, F, key, 4 * weight * h / (np.bincount(k, L) / cnt))
        got = np.bincount(who, np.linalg.norm(free[E[:, 1]] - free[E[:, 0]], axis=1))
        # an edge with an ease allowance gets only as much extra length as the free solution asks for
        f = np.clip(got / np.bincount(who, L), 1, 1 + (np.zeros(len(chains)) if ease is None else np.asarray(ease)))
        want = np.bincount(who, L) * f
        for r in range(rounds):
            uv, e, n1 = S.run(uv, np.bincount(k, L * f[who]) / cnt, slim=0)
            info["iters"] += n1
            got = np.bincount(who, np.linalg.norm(uv[E[:, 1]] - uv[E[:, 0]], axis=1))
            if np.abs(got - want).max() < seam_tol:
                break
            f *= want / got
        info.update(rounds=r + 1, seam_err=float(np.abs(got - want).max()))
    info["sec"] = time.time() - t0
    return uv, info


def _targets(coat):
    """per panel: [(ids, segment targets, is the sleeve side of an armhole)]. Plain seams aim at the mean 3D length of both sides; eased ones at their own."""
    out = {n: [] for n in coat.panels}
    for a, ea, b, eb, kind in coat.seams:
        A, B = coat.panels[a], coat.panels[b]
        ia, ib = np.asarray(A.edges[ea]), np.asarray(B.edges[eb])
        la, lb = _seglen(A.V, ia), _seglen(B.V, ib)
        if not any(k in kind for k in EASE_KINDS):
            la = lb = (la + lb) / 2
        for n, i, l in ((a, ia, la), (b, ib, lb)):
            cap = "armhole" in kind and n.startswith("sleeve")
            ok = l > 1e-9                       # a repeated vertex is no segment
            if ok.all():
                out[n].append((i, l, cap))
            elif ok.any():
                keep = np.r_[True, ok]
                out[n].append((i[keep], l[ok], cap))
    return out


def flatten_coat(coat, weight=10.0, seam_tol=0.05, panels=None, cap_ease=0.0):
    """Set panel.uv (mm, right side up, grain up, lower left corner at 0,0) on every panel. weight: pull of the sewn edges
    relative to the surface, as a strip `weight` mesh cells wide.
    cap_ease: how much longer (fraction) the sleeve cap edge may be than the armhole it is eased into; the default 0 keeps
    both sides equal. The ease used is in report()['armhole_ease']. Returns {panel: solver info}."""
    T = _targets(coat)
    out = {}
    for n in panels or coat.panels:
        p = coat.panels[n]
        try:
            uv, info = flatten_panel(p.V, p.F, [t[:2] for t in T[n]], weight, seam_tol,
                                     ease=[cap_ease * t[2] for t in T[n]])
        except (ValueError, RuntimeError) as e:
            raise type(e)(f"{n}: {e}") from e
        g = p.meta.get("grain", (0, 0, 1))
        p.uv = _grain_up(p.V, p.F, uv, g)
        t, c, _, _ = strain(p.V, p.F, info.pop("uv_free"))
        info["strain_p95_free"] = _pct(np.maximum(t, -c), _area3(p.V, p.F), 95)
        out[n] = info
    return out


# ---- report ----------------------------------------------------------------------------------------------------------
def _pct(x, A, q):
    """area-weighted percentile"""
    o = np.argsort(x); c = np.cumsum(A[o])
    return float(x[o][min(np.searchsorted(c, q / 100 * c[-1]), len(x) - 1)])


def _spot(p, val, A):
    """where val is worst, averaged over each vertex's triangles so one sliver does not decide it"""
    n = len(p.V); w = A.repeat(3)
    v = np.bincount(p.F.ravel(), val.repeat(3) * w, n) / np.bincount(p.F.ravel(), w, n)
    i = int(np.argmax(np.abs(v)))
    near = min(((float(np.linalg.norm(p.V[np.asarray(ids)] - p.V[i], axis=1).min()), e) for e, ids in p.edges.items()
                if not e.endswith("~")), default=(None, None))
    return dict(value=float(v[i]), xyz=p.V[i].round(1).tolist(), uv=p.uv[i].round(1).tolist(),
                nearest_edge=near[1], edge_dist_mm=near[0])


def seam_table(coat):
    rows = []
    for a, ea, b, eb, kind in coat.seams:
        A, B = coat.panels[a], coat.panels[b]
        la, lb = _seglen(A.uv, A.edges[ea]), _seglen(B.uv, B.edges[eb])
        a3, b3 = A.edge_length(ea), B.edge_length(eb)
        d = la.sum() - lb.sum()
        rows.append(dict(seam=f"{a}.{ea}|{b}.{eb}", kind=kind, len_a=float(la.sum()), len_b=float(lb.sum()), diff_mm=float(d),
                         diff_pct=float(100 * d / max(lb.sum(), 1e-9)), len_a_3d=a3, len_b_3d=b3, ease_3d_mm=a3 - b3,
                         notch_drift_mm=float(np.abs(np.cumsum(la - lb)).max()),
                         status="match" if abs(d) <= SEAM_LIMIT_MM else "ease" if any(k in kind for k in EASE_KINDS) else "mismatch"))
    return rows


def report(coat):
    """Numbers for a flattened coat. Strains are fractions, percentiles are area-weighted over the triangles."""
    from shapely.geometry import Polygon
    P = {}
    for n, p in coat.panels.items():
        if p.uv is None:
            raise ValueError(f"{n} is not flattened")
        A = _area3(p.V, p.F)
        t, c, ar, bad = strain(p.V, p.F, p.uv)
        m = np.where(bad, np.inf, np.maximum(t, -c)); ok = ~bad
        loops = boundary(p.F)
        P[n] = dict(
            strain_p50=_pct(m, A, 50), strain_p95=_pct(m, A, 95), strain_max=float(m.max()),
            stretch_p50=_pct(t[ok], A[ok], 50), stretch_p95=_pct(t[ok], A[ok], 95), stretch_max=float(t[ok].max()),
            compress_p50=_pct(-c[ok], A[ok], 50), compress_p95=_pct(-c[ok], A[ok], 95), compress_max=float(-c[ok].min()),
            area_mm2=float(A.sum()), area_err_pct=float(100 * (_area2(p.uv, p.F).sum() / A.sum() - 1)),
            area_err_p95_pct=100 * _pct(np.abs(ar), A, 95), flips=int(bad.sum()),
            overlaps_itself=not Polygon(p.uv[max(loops, key=len)]).is_valid,
            worst_stretch=_spot(p, np.where(bad, 0, t), A), worst_compress=_spot(p, np.where(bad, 0, c), A))
        P[n]["ok"] = bool(P[n]["strain_p95"] < STRAIN_LIMIT and not P[n]["flips"] and not P[n]["overlaps_itself"])
    S = seam_table(coat)
    ease = {}                                       # per sleeve: cap length minus armhole length
    for (a, ea, b, eb, kind), s in zip(coat.seams, S):
        if "armhole" in kind and a.startswith("sleeve") != b.startswith("sleeve"):
            cap, hole = (s["len_a"], s["len_b"]) if a.startswith("sleeve") else (s["len_b"], s["len_a"])
            e = ease.setdefault((a if a.startswith("sleeve") else b)[-1], dict(cap_mm=0.0, armhole_mm=0.0))
            e["cap_mm"] += cap; e["armhole_mm"] += hole
    for e in ease.values():
        e["ease_mm"] = e["cap_mm"] - e["armhole_mm"]; e["ease_pct"] = 100 * e["ease_mm"] / e["armhole_mm"]
    return dict(limits=dict(strain_p95=STRAIN_LIMIT, seam_mm=SEAM_LIMIT_MM), panels=P, seams=S,
                flips=sum(q["flips"] for q in P.values()), strain_p95_worst=max(q["strain_p95"] for q in P.values()),
                panels_failing=[n for n, q in P.items() if not q["ok"]],
                seam_diff_max_mm=max((abs(s["diff_mm"]) for s in S if s["status"] != "ease"), default=0.0),
                seams_failing=[s["seam"] for s in S if s["status"] == "mismatch"], armhole_ease=ease, status="DO NOT CUT")


# ---- pattern job -----------------------------------------------------------------------------------------------------
def _folds(p):
    """(m, 2) inner mesh edges that are creases: turned by more than 60 degrees, or named roll / fold / crease"""
    F, n = p.F.astype(np.int64), len(p.V)
    N = np.cross(p.V[F[:, 1]] - p.V[F[:, 0]], p.V[F[:, 2]] - p.V[F[:, 0]])
    N /= np.linalg.norm(N, axis=1)[:, None]
    E = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]); f = np.tile(np.arange(len(F)), 3)
    k = E.min(1) * n + E.max(1); o = np.argsort(k, kind="stable"); k, f = k[o], f[o]
    i = np.flatnonzero(k[1:] == k[:-1])
    inner = k[i]
    hit = [inner[(N[f[i]] * N[f[i + 1]]).sum(1) < 0.5]]
    for e, ids in p.edges.items():
        if re.search("roll|fold|crease", e):
            q = np.sort(np.c_[ids[:-1], ids[1:]], 1)
            hit.append(np.intersect1d(q[:, 0].astype(np.int64) * n + q[:, 1], inner))
    k = np.unique(np.concatenate(hit))
    return np.c_[k // n, k % n].astype(int)


def _sewn(A, ids, kind):
    """part of a seam that is really sewn: 'vent below z=200' is open below that height"""
    m = re.search(r"vent below z=\s*([\d.]+)", kind)
    keep = np.ones(len(ids), bool) if not m else A.V[np.asarray(ids), 2] >= float(m.group(1)) - 1e-6
    k = np.flatnonzero(keep)
    return (int(k[0]), int(k[-1])) if len(k) > 1 else None


def to_job(coat, name="form-first coat", corner_deg=30.0):
    """PHLASMA garment job (garment/pattern.py): outlines in mm with corner flags, seams as line fractions. Seams whose edge
    is not on the outline (a collar stitched along its own fold, a trim on top of a shell) go to 'skipped_seams'."""
    names = list(coat.panels)
    ring, pos, corner, chains = {}, {}, {}, []
    for n, p in coat.panels.items():
        r = ring[n] = max(boundary(p.F), key=len)
        pos[n] = dict(zip(r.tolist(), range(len(r))))
        d = np.roll(p.uv[r], -1, 0) - p.uv[r]
        a = np.arctan2(d[:, 1], d[:, 0])
        turn = np.degrees(np.abs((a - np.roll(a, 1) + np.pi) % (2 * np.pi) - np.pi))
        corner[n] = set(np.flatnonzero(turn > corner_deg).tolist())
        for ids in p.edges.values():
            corner[n] |= {pos[n][int(v)] for v in (ids[0], ids[-1]) if int(v) in pos[n]}
    skipped = []
    for a, ea, b, eb, kind in coat.seams:
        A, B = coat.panels[a], coat.panels[b]
        ia, ib = np.asarray(A.edges[ea]), np.asarray(B.edges[eb])
        sp_ = _sewn(A, ia, kind)
        side = []
        for n, ids in ((a, ia), (b, ib)):
            q = np.array([pos[n].get(int(v), -1) for v in ids])
            d = np.diff(q) % len(ring[n])
            dr = 1 if (d == 1).all() else -1 if (d == len(ring[n]) - 1).all() else 0
            side.append((n, q, dr if (q >= 0).all() else 0))
        if sp_ is None or not side[0][2] or not side[1][2]:
            skipped.append(f"{a}.{ea}|{b}.{eb}"); continue
        for n, q, _ in side:
            corner[n] |= {int(q[sp_[0]]), int(q[sp_[1]])}
        chains.append((side, sp_, kind, f"{a}.{ea}|{b}.{eb}"))
    pats, info = [], {}
    for n, p in coat.panels.items():
        r = ring[n]; c = np.array(sorted(corner[n])); m = len(r)
        r = np.roll(r, -c[0]); c0, c = c[0], c - c[0]                          # first point is a corner
        X = p.uv[r]
        seg = np.linalg.norm(np.roll(X, -1, 0) - X, axis=1); S = np.r_[0, np.cumsum(seg)]
        info[n] = dict(c=np.r_[c, m], S=S, m=m, c0=c0)
        iscorner = np.isin(np.arange(m), c)
        edges = [""] * len(c)
        for e, ids in p.edges.items():
            if e.endswith("~"):
                continue
            q = {(pos[n].get(int(v), -10 ** 9) - c0) % m for v in ids if int(v) in pos[n]}
            for k in range(len(c)):
                if len(q) == len(ids) and all(i % m in q for i in range(c[k], info[n]["c"][k + 1] + 1)):
                    edges[k] += ("/" if edges[k] else "") + e
        pats.append(dict(
            name=n, base=n[:-2] if n[-2:] in ("_L", "_R") else n, side=n[-1] if n[-2:] in ("_L", "_R") else "",
            leather="shell", kind=p.kind, points=[[round(float(x), 3), round(float(y), 3), 0 if k else 1] for (x, y), k in zip(X, iscorner)],
            line_names=edges, folds=p.uv[_folds(p)].round(2).tolist(),
            holes=[p.uv[l].round(3).tolist() for l in boundary(p.F) if set(l.tolist()) != set(r.tolist())]))

    def locate(n, q, d, i, j):
        """(line, f0, f1) of chain vertices i..j, which lie inside one line"""
        I = info[n]
        lo, hi = ((q[i], q[j]) if d > 0 else (q[j], q[i]))
        lo = (lo - I["c0"]) % I["m"]; hi = lo + (j - i)
        k = int(np.searchsorted(I["c"], lo, "right") - 1)
        s0, s1 = I["S"][I["c"][k]], I["S"][I["c"][k + 1]]
        f = [float((I["S"][v] - s0) / (s1 - s0)) for v in (lo, hi)]
        return (k, *(f if d > 0 else f[::-1]))

    seams = []
    for side, (i0, i1), kind, label in chains:
        cut = sorted({i0, i1} | {i for n, q, _ in side for i in range(i0, i1 + 1) if int(q[i]) in corner[n]})
        for i, j in zip(cut[:-1], cut[1:]):
            (la, a0, a1), (lb, b0, b1) = (locate(n, q, d, i, j) for n, q, d in side)
            seams.append(dict(a=names.index(side[0][0]), la=la, a0=a0, a1=a1, b=names.index(side[1][0]), lb=lb, b0=b0, b1=b1,
                              kind=kind, name=label))
    return dict(name=name, units="mm", status="DO NOT CUT", allowance_mm=0.0, view="right side of the leather, coat vertical up",
                source=dict(generator="phlasma/garment/formfirst/flat.py"), patterns=pats, seams=seams, skipped_seams=skipped)


def place_on_form(meshes, coat):
    """3D start for the meshes of garment.pattern.build(job): each flat vertex goes back to its spot on the coat surface.
    Metres in, metres out. Use in place of place.place() to drape the pattern from the shape it came from."""
    from scipy.spatial import cKDTree
    out = []
    for M in meshes:
        p = coat.panels[M["name"]]
        q = np.asarray(M["uv"]) * 1000.0
        T = p.uv[p.F]; near = cKDTree(T.mean(1)).query(q, k=min(24, len(T)))[1]
        D = np.stack([T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]], 2)
        bc = np.einsum("nkab,nkb->nka", np.linalg.inv(D)[near], q[:, None] - T[near, 0])
        bc = np.concatenate([1 - bc.sum(2, keepdims=True), bc], 2)
        k = np.argmax(bc.min(2), 1); i = np.arange(len(q))
        w = np.clip(bc[i, k], 0, None); w /= w.sum(1, keepdims=True)
        out.append(np.einsum("nj,njc->nc", w, p.V[p.F[near[i, k]]]) / 1000.0)
    return out


# ---- layout and drawings ---------------------------------------------------------------------------------------------
def layout(coat, width=1500.0, gap=25.0):
    """{panel: (dx, dy)}: shelves, tallest pieces first, grain up, nothing rotated. Bounding boxes never overlap."""
    size = {n: np.ptp(p.uv, 0) for n, p in coat.panels.items()}
    width = max(width, max(s[0] for s in size.values()) + 2 * gap)
    x = y = gap; row = 0.0; out = {}
    for n in sorted(size, key=lambda n: -size[n][1]):
        w, h = size[n]
        if x + w + gap > width:
            x, y, row = gap, y + row + gap, 0.0
        out[n] = np.array([x, y]) - coat.panels[n].uv.min(0)
        x += w + gap; row = max(row, h)
    return out, (width, y + row + gap)


def _grain_line(p):
    """a vertical line through the middle of the piece"""
    from shapely.geometry import LineString, Polygon
    g = Polygon(p.uv[max(boundary(p.F), key=len)]).buffer(0)
    x = g.centroid.x
    q = g.intersection(LineString([(x, g.bounds[1] - 1), (x, g.bounds[3] + 1)]))
    c = np.array(max(getattr(q, "geoms", [q]), key=lambda l: l.length).coords)[[0, -1]]
    c = c[np.argsort(c[:, 1])]; m = c.mean(0)
    return m + (c - m) * 0.6


def write_dxf(coat, path):
    """Layered DXF, mm. Layers: SEWLINE (net outline), NOTCH (ends of every sewn edge), FOLD, GRAIN, TITLE, DO_NOT_CUT."""
    import ezdxf
    doc = ezdxf.new("R2010"); doc.units = ezdxf.units.MM
    for l, c in (("SEWLINE", 7), ("NOTCH", 3), ("FOLD", 5), ("GRAIN", 4), ("TITLE", 2), ("DO_NOT_CUT", 1)):
        doc.layers.add(l, color=c)
    doc.header["$INSUNITS"] = 4
    ms = doc.modelspace(); off, (W, H) = layout(coat)
    ends = {n: set() for n in coat.panels}
    for a, ea, b, eb, _ in coat.seams:
        for n, e in ((a, ea), (b, eb)):
            ids = coat.panels[n].edges[e]; ends[n] |= {int(ids[0]), int(ids[-1])}
    for n, p in coat.panels.items():
        X = p.uv + off[n]
        for l in boundary(p.F):
            ms.add_lwpolyline(X[l].tolist(), close=True, dxfattribs={"layer": "SEWLINE"})
            d = np.roll(X[l], -1, 0) - np.roll(X[l], 1, 0)
            nrm = np.c_[-d[:, 1], d[:, 0]] / np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]   # inwards
            for i in np.flatnonzero(np.isin(l, list(ends[n]))):
                ms.add_line(X[l[i]].tolist(), (X[l[i]] + 4 * nrm[i]).tolist(), dxfattribs={"layer": "NOTCH"})
        for i, j in _folds(p):
            ms.add_line(X[i].tolist(), X[j].tolist(), dxfattribs={"layer": "FOLD"})
        g = _grain_line(p) + off[n]
        ms.add_line(g[0].tolist(), g[1].tolist(), dxfattribs={"layer": "GRAIN"})
        for s in (-1, 1):
            ms.add_line(g[1].tolist(), (g[1] + [4 * s, -8]).tolist(), dxfattribs={"layer": "GRAIN"})
        ms.add_text(n, height=7, dxfattribs={"layer": "TITLE"}).set_placement((g.mean(0) + [5, 0]).tolist())
        ms.add_text("DO NOT CUT", height=7, dxfattribs={"layer": "DO_NOT_CUT"}).set_placement((g.mean(0) + [5, -11]).tolist())
    ms.add_text("DO NOT CUT - simulation pattern, net sew lines, no seam allowance, no toile made", height=22,
                dxfattribs={"layer": "DO_NOT_CUT"}).set_placement((25, H + 10))
    doc.saveas(path)
    return path


STRAIN_COLORS = ["#3aa0ff", "#1f5f9e", "#3c3f44", "#a8501f", "#ff8a3a"]   # shrinks ... neutral grey ... stretches


def write_png(coat, path, heat=False, px_per_mm=1.0, full=STRAIN_LIMIT):
    """Laid-out pieces on black, no text. heat: leather strain, blue = must shrink, orange = must stretch, grey = true to
    size, full colour at the 3 % limit (the larger of the two principal strains, signed)."""
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.collections import LineCollection, PolyCollection
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.figure import Figure
    off, (W, H) = layout(coat)
    fig = Figure(figsize=(W * px_per_mm / 100, H * px_per_mm / 100), dpi=100, facecolor="black")
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, W); ax.set_ylim(0, H); ax.axis("off")
    cm = LinearSegmentedColormap.from_list("strain", STRAIN_COLORS)
    for n, p in coat.panels.items():
        X = p.uv + off[n]
        if heat:
            t, c, _, _ = strain(p.V, p.F, p.uv)
            col = cm(np.clip(np.where(t > -c, t, c) / full, -1, 1) / 2 + 0.5)
            ax.add_collection(PolyCollection(X[p.F], facecolors=col, edgecolors=col, linewidths=0.4))
        else:
            ax.add_collection(PolyCollection([X[max(boundary(p.F), key=len)]], facecolors="#34302d"))
            ax.add_collection(LineCollection([_grain_line(p) + off[n]], colors="#8c867f", linewidths=0.8))
        ax.add_collection(PolyCollection([X[l] for l in boundary(p.F)], facecolors="none", edgecolors="#e8e4de", linewidths=1.1))
        f = _folds(p)
        if len(f):
            ax.add_collection(LineCollection(X[f], colors="#6fb7ff", linewidths=1.0))
    fig.savefig(path, facecolor="black")
    return path


def export(coat, out, name="coat"):
    """coat_flat.npz, job JSON, report JSON, DXF and the two PNGs in folder out. Flattens first if needed."""
    os.makedirs(out, exist_ok=True)
    info = flatten_coat(coat) if any(p.uv is None for p in coat.panels.values()) else {}
    f = lambda s: os.path.join(out, f"{name}_{s}")
    rep = report(coat); rep["solver"] = info
    coat.save(f("flat.npz"))
    with open(f("job.json"), "w") as h:
        json.dump(to_job(coat, name), h)
    with open(f("report.json"), "w") as h:
        json.dump(rep, h, indent=1)
    write_dxf(coat, f("DO_NOT_CUT.dxf")); write_png(coat, f("layout.png")); write_png(coat, f("strain.png"), heat=True)
    return rep


def summary(rep):
    L = ["panel              strain p50   p95   max | stretch p95  shrink p95 | area err  flips  worst stretch at xyz"]
    for n, q in rep["panels"].items():
        w = q["worst_stretch"]
        L.append(f"{n:18s} {100*q['strain_p50']:9.2f} {100*q['strain_p95']:6.2f} {100*q['strain_max']:6.2f} | {100*q['stretch_p95']:10.2f} "
                 f"{100*q['compress_p95']:11.2f} | {q['area_err_pct']:7.3f} {q['flips']:5d}   {100*w['value']:5.2f} % {w['xyz']} uv {w['uv']} "
                 f"({w['nearest_edge']} {w['edge_dist_mm'] or 0:.0f} mm){'' if q['ok'] else '  FAIL'}")
    L += [f"{s['seam']:52s} {s['len_a']:8.2f} {s['len_b']:8.2f}  diff {s['diff_mm']:+.3f} mm {s['diff_pct']:+.3f} %  3D ease {s['ease_3d_mm']:+.2f}"
          f"  drift {s['notch_drift_mm']:.2f}{dict(match='', ease='  EASE', mismatch='  FAIL')[s['status']]}" for s in rep["seams"]]
    L += [f"armhole {k}: cap {e['cap_mm']:.1f} mm in {e['armhole_mm']:.1f} mm, ease {e['ease_mm']:+.1f} mm ({e['ease_pct']:+.1f} %)"
          for k, e in rep["armhole_ease"].items()]
    return "\n".join(L)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        sys.exit("python -m phlasma.garment.formfirst.flat <coat.npz | body> <out folder>")
    if sys.argv[1] == "body":
        from . import body
        c_ = body.build()
    else:
        c_ = Coat.load(sys.argv[1])
        for p_ in c_.panels.values():
            p_.uv = None
    print(summary(export(c_, sys.argv[2])))
