"""Flatten a 3D target surface into a 2D pattern piece, and measure how much cloth has to stretch to do it.

Backwards design: the shape the garment must have on the body comes first; the flat piece is derived from it.
  lscm()     least-squares conformal map (Levy et al. 2002), two pinned vertices, one sparse solve.
  arap()     as-rigid-as-possible refinement (Liu et al. 2008): local rotations / global cotangent solve.
  distortion()  per-triangle principal stretches of the 2D->3D map; strain = max(|s1-1|, |s2-1|).
Units are whatever the mesh is in (mm for garments). Pure numpy/scipy, no GPU needed.
"""
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla


def _local_frames(V, F):
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    e1 = b - a
    l1 = np.linalg.norm(e1, axis=1)
    x = e1 / l1[:, None]
    n = np.cross(e1, c - a)
    n /= np.linalg.norm(n, axis=1)[:, None]
    y = np.cross(n, x)
    p = np.zeros((len(F), 3, 2))
    p[:, 1, 0] = l1
    p[:, 2, 0] = ((c - a) * x).sum(1)
    p[:, 2, 1] = ((c - a) * y).sum(1)
    return p  # triangle in its own plane, vertex 0 at origin


def boundary_loops(F):
    from collections import defaultdict
    cnt = defaultdict(int)
    nxt = {}
    for t in F:
        for i in range(3):
            u, v = int(t[i]), int(t[(i + 1) % 3])
            cnt[(min(u, v), max(u, v))] += 1
            nxt[u] = nxt.get(u, []) + [v]
    bedges = [(int(t[i]), int(t[(i + 1) % 3])) for t in F for i in range(3)
              if cnt[(min(int(t[i]), int(t[(i + 1) % 3])), max(int(t[i]), int(t[(i + 1) % 3])))] == 1]
    nx = dict(bedges)
    loops, seen = [], set()
    for s in nx:
        if s in seen:
            continue
        L, v = [], s
        while v not in seen and v in nx:
            seen.add(v); L.append(v); v = nx[v]
        loops.append(L)
    return loops


def lscm(V, F, pins=None):
    """Conformal flattening. pins = (i, j) vertex ids to fix; default: the two farthest-apart boundary vertices."""
    V = np.asarray(V, float); F = np.asarray(F, int)
    n = len(V)
    if pins is None:
        loops = boundary_loops(F)
        B = np.array(max(loops, key=len)) if loops else np.arange(n)
        P = V[B]
        i0 = int(np.argmax(np.linalg.norm(P - P.mean(0), axis=1)))
        i1 = int(np.argmax(np.linalg.norm(P - P[i0], axis=1)))
        pins = (int(B[i0]), int(B[i1]))
    p = _local_frames(V, F)
    rows, cols, vals = [], [], []
    for k, t in enumerate(F):
        x = p[k]
        area2 = x[1, 0] * x[2, 1] - x[2, 0] * x[1, 1]
        s = 1.0 / np.sqrt(abs(area2))
        W = [complex(x[2, 0] - x[1, 0], x[2, 1] - x[1, 1]), complex(x[0, 0] - x[2, 0], x[0, 1] - x[2, 1]),
             complex(x[1, 0] - x[0, 0], x[1, 1] - x[0, 1])]
        for j in range(3):
            w = W[j] * s
            for off, (re, im) in ((0, (w.real, -w.imag)), (1, (w.imag, w.real))):
                pass
            # real row k: Re(W u) ; imag row k: Im(W u), u = (uu, vv); coefficient of u_j = w (complex), v_j = i*w
            rows += [2 * k, 2 * k, 2 * k + 1, 2 * k + 1]
            cols += [j * 0 + t[j], n + t[j], t[j], n + t[j]]
            vals += [w.real, -w.imag, w.imag, w.real]
    A = sp.csr_matrix((vals, (rows, cols)), shape=(2 * len(F), 2 * n))
    fixed = np.array([pins[0], pins[1], n + pins[0], n + pins[1]])
    d = float(np.linalg.norm(V[pins[0]] - V[pins[1]]))
    fv = np.array([0.0, d, 0.0, 0.0])
    free = np.setdiff1d(np.arange(2 * n), fixed)
    rhs = -A[:, fixed] @ fv
    As = A[:, free]
    sol = sla.lsqr(As, rhs, atol=1e-12, btol=1e-12, iter_lim=20000)[0]
    z = np.zeros(2 * n); z[fixed] = fv; z[free] = sol
    uv = np.c_[z[:n], z[n:]]
    # LSCM is conformal, not area-true: rescale so total 2D area equals 3D area
    a3 = _area3(V, F).sum(); a2 = _area2(uv, F).sum()
    c = uv.mean(0)
    return (uv - c) * np.sqrt(a3 / a2)


def _area3(V, F):
    return 0.5 * np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1)


def _area2(uv, F):
    a, b, c = uv[F[:, 0]], uv[F[:, 1]], uv[F[:, 2]]
    return 0.5 * ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))


def _cotan_laplacian(V, F):
    n = len(V)
    I, J, W = [], [], []
    for k in range(3):
        i, j, l = F[:, k], F[:, (k + 1) % 3], F[:, (k + 2) % 3]
        u, v = V[i] - V[l], V[j] - V[l]
        cot = (u * v).sum(1) / np.maximum(np.linalg.norm(np.cross(u, v), axis=1), 1e-12)
        w = 0.5 * np.maximum(cot, 1e-4)
        I += [i, j]; J += [j, i]; W += [w, w]
    I, J, W = np.concatenate(I), np.concatenate(J), np.concatenate(W)
    Wm = sp.csr_matrix((W, (I, J)), shape=(n, n))
    return Wm


def arap(V, F, uv0, iters=40, pin=None):
    """As-rigid-as-possible refinement of a flattening: minimise sum of cotan-weighted edge differences after the best
    per-triangle rotation. Spreads unavoidable distortion evenly instead of leaving it where LSCM puts it."""
    V = np.asarray(V, float); F = np.asarray(F, int)
    uv = uv0.copy()
    n = len(V)
    Wm = _cotan_laplacian(V, F)
    L = sp.diags(np.asarray(Wm.sum(1)).ravel()) - Wm
    pin = [0, int(np.argmax(np.linalg.norm(uv - uv[0], axis=1)))] if pin is None else list(pin)
    free = np.setdiff1d(np.arange(n), pin)
    lu = sla.splu(L[free][:, free].tocsc())
    p = _local_frames(V, F)
    for _ in range(iters):
        R = np.zeros((len(F), 2, 2))
        rhs = np.zeros((n, 2))
        for k in range(3):
            i, j = F[:, k], F[:, (k + 1) % 3]
            l = F[:, (k + 2) % 3]
            ei = p[np.arange(len(F)), (k + 1) % 3] - p[np.arange(len(F)), k]  # 2D rest edge i->j
            u, v = V[i] - V[l], V[j] - V[l]
            cot = (u * v).sum(1) / np.maximum(np.linalg.norm(np.cross(u, v), axis=1), 1e-12)
            w = 0.5 * np.maximum(cot, 1e-4)
            eu = uv[j] - uv[i]
            R += w[:, None, None] * eu[:, :, None] * ei[:, None, :]
        Uu, _, Vt = np.linalg.svd(R)
        Q = Uu @ Vt
        d = np.linalg.det(Q)
        Uu[:, :, 1] *= np.where(d < 0, -1, 1)[:, None]
        Q = Uu @ Vt
        for k in range(3):
            i, j = F[:, k], F[:, (k + 1) % 3]
            l = F[:, (k + 2) % 3]
            ei = p[np.arange(len(F)), (k + 1) % 3] - p[np.arange(len(F)), k]
            u, v = V[i] - V[l], V[j] - V[l]
            cot = (u * v).sum(1) / np.maximum(np.linalg.norm(np.cross(u, v), axis=1), 1e-12)
            w = 0.5 * np.maximum(cot, 1e-4)
            t = w[:, None] * np.einsum("tab,tb->ta", Q, ei)
            np.add.at(rhs, i, -t); np.add.at(rhs, j, t)
        b = rhs[free] - (L[free][:, pin] @ uv[pin])
        uv[free] = np.c_[lu.solve(b[:, 0]), lu.solve(b[:, 1])]
    return uv


def distortion(V, F, uv):
    """Per-triangle principal stretches s1>=s2 of the map 3D->2D (1 = no stretch). strain = max(|s1-1|,|s2-1|)."""
    V = np.asarray(V, float); F = np.asarray(F, int)
    p = _local_frames(V, F)
    a, b, c = uv[F[:, 0]], uv[F[:, 1]], uv[F[:, 2]]
    D2 = np.stack([b - a, c - a], axis=2)             # (t,2,2) columns
    D3 = np.stack([p[:, 1], p[:, 2]], axis=2)
    J = D2 @ np.linalg.inv(D3)
    s = np.linalg.svd(J, compute_uv=False)
    strain = np.maximum(np.abs(s[:, 0] - 1), np.abs(s[:, 1] - 1))
    flipped = _area2(uv, F) <= 0
    return dict(s1=s[:, 0], s2=s[:, 1], strain=strain, flipped=int(flipped.sum()),
                strain_p95=float(np.percentile(strain, 95)), strain_max=float(strain.max()),
                strain_mean=float(strain.mean()))
