"""Start a fine drape from a finished coarse one, and stop settling when nothing changes any more (both opt-in, see
drape.py: `warm_start`, `settle_tol`).

The map: every fine vertex is looked up by its flat pattern coordinate inside the SAME piece of the coarse mesh and takes
the 3D position of that point of the coarse triangle (barycentric). The two meshes sample curved outlines at different
points, so some fine boundary vertices lie just outside the coarse mesh: those use the nearest triangle, extrapolated.
"""
import os

import numpy as np


def _closest_triangles(P, A, B, C):
    """(n,) index of the triangle closest to each 2D point (0 distance inside) and that distance; brute force in chunks."""
    idx, dist = np.zeros(len(P), int), np.zeros(len(P))

    def seg(p, a, b):
        ab = b - a
        t = np.clip(((p - a) * ab).sum(-1) / np.maximum((ab * ab).sum(-1), 1e-30), 0.0, 1.0)
        return np.linalg.norm(p - (a + t[..., None] * ab), axis=-1)

    def cr(a, b, p):
        return (b[..., 0] - a[..., 0]) * (p[..., 1] - a[..., 1]) - (b[..., 1] - a[..., 1]) * (p[..., 0] - a[..., 0])
    for s in range(0, len(P), 512):
        p = P[s:s + 512, None, :]
        c = np.stack([cr(A, B, p), cr(B, C, p), cr(C, A, p)])
        inside = (c >= 0).all(0) | (c <= 0).all(0)
        d = np.where(inside, 0.0, np.minimum(np.minimum(seg(p, A, B), seg(p, B, C)), seg(p, C, A)))
        k = d.argmin(1)
        idx[s:s + 512], dist[s:s + 512] = k, d[np.arange(len(k)), k]
    return idx, dist


def barycentric_map(uv_f, uv_c, tris_c, X_c, limit=1.0):
    """3D positions for the fine pattern points uv_f of one piece, from its coarse mesh (uv_c, tris_c, X_c).
    Returns X_f and the distance of each point outside the coarse mesh [m]. Extrapolation is linear in the nearest
    triangle; where a sliver would throw the point far (a weight beyond -limit) the nearest point of it is used."""
    A, B, C = (uv_c[tris_c[:, k]] for k in range(3))
    den = (B[:, 0] - A[:, 0]) * (C[:, 1] - A[:, 1]) - (C[:, 0] - A[:, 0]) * (B[:, 1] - A[:, 1])
    ok = np.abs(den) > 1e-12
    tris_c, A, B, C, den = tris_c[ok], A[ok], B[ok], C[ok], den[ok]
    k, out = _closest_triangles(uv_f, A, B, C)
    v0, v1, v2, den = B[k] - A[k], C[k] - A[k], uv_f - A[k], den[k]
    b1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
    b2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
    w = np.c_[1 - b1 - b2, b1, b2]
    far = w.min(1) < -limit
    if far.any():
        w[far] = np.clip(w[far], 0.0, None)
        w[far] /= w[far].sum(1, keepdims=True)
    return (X_c[tris_c[k]] * w[..., None]).sum(1), out


def map_state(src, meshes, log=print, near=0.005):
    """Positions of the fine garment (pattern.build meshes) from a coarse drape's garment_state.npz (or its run folder).
    Raises ValueError when the coarse drape is not the same pattern: a piece whose extent differs by more than `near` [m]."""
    path = os.path.join(src, "garment_state.npz") if os.path.isdir(src) else src
    with np.load(path) as z:
        Xc, uvc, Tc, pc = z["X"], z["uv"], z["tris"], z["piece"]
    if len(np.unique(pc)) != len(meshes):
        raise ValueError(f"warm_start: {path} has {len(np.unique(pc))} pieces, this job has {len(meshes)}")
    if not np.isfinite(Xc).all():
        raise ValueError(f"warm_start: {path} holds non-finite positions")
    X, outs = [], []
    for i, M in enumerate(meshes):
        own = np.flatnonzero(pc == i)
        u = uvc[own]
        off = max(np.abs(u.min(0) - M["uv"].min(0)).max(), np.abs(u.max(0) - M["uv"].max(0)).max())
        if off > near:  # corners are sampled exactly at any h; only a curve's extreme moves, by its sagitta
            raise ValueError(f"warm_start: piece {i} ({M['name']}) is {off * 1000:.1f} mm different in {path}: not the same pattern")
        loc = np.full(len(pc), -1)
        loc[own] = np.arange(len(own))
        T = loc[Tc[pc[Tc[:, 0]] == i]]
        x, d = barycentric_map(M["uv"], u, T, Xc[own])
        X.append(x)
        outs.append(d)
    d = np.concatenate(outs)
    log("warm_start", path=path, coarse=int(len(Xc)), fine=int(len(d)), outside=int((d > 1e-6).sum()),
        outside_max_mm=round(float(d.max() * 1000), 2))
    return np.vstack(X)


class SettleRule:
    """Stop settling once motion AND the three checks have stopped changing.

    Every `window` seconds the cloth is compared with the previous window: motion is the 95th percentile displacement of
    the piece that moves most, in mm per 0.1 s (per piece, so a collar still turning over is not averaged away by a quiet
    back). A window is calm when motion <= tol and seam p95, stretch p95 and penetration each changed by no more than
    `check_tol`. It stops after `calm` calm windows in a row, never before `min_s`. It judges change only: a drape
    that has settled outside the limits still stops, and its checks still fail."""
    CHECK_TOL = dict(seam_gap_p95_mm=0.05, stretch_p95=0.0005, penetrating_pct=0.05)  # mm, strain, % of vertices

    def __init__(self, tol, dt, piece, window=0.1, calm=2, min_s=0.2, check_tol=None):
        if not tol > 0:
            raise ValueError("settle_tol must be > 0 [mm per 0.1 s]")
        self.tol, self.dt = float(tol), dt
        self.every = max(1, int(round(window / dt)))
        self.calm, self.min_s = int(calm), float(min_s)
        self.check_tol = {**self.CHECK_TOL, **(check_tol or {})}
        self.groups = [np.flatnonzero(piece == i) for i in np.unique(piece)]
        self.prev, self.n_calm, self.last = None, 0, {}

    def due(self, steps):
        return steps % self.every == 0

    def update(self, steps, X, m):
        """steps done so far, positions [m], Cloth.metrics(). Returns True to stop; the reading is in self.last."""
        cur = np.array([m[k] for k in self.CHECK_TOL])
        if self.prev is None:
            self.prev = (X.copy(), cur, steps)
            return False
        d = np.linalg.norm(X - self.prev[0], axis=1)
        per = [float(np.percentile(d[g], 95)) for g in self.groups]
        motion = max(per) * 1000 * 0.1 / ((steps - self.prev[2]) * self.dt)
        change = np.abs(cur - self.prev[1])
        quiet = bool(np.isfinite(motion) and motion <= self.tol and
                     all(c <= self.check_tol[k] for c, k in zip(change, self.CHECK_TOL)))
        self.n_calm = self.n_calm + 1 if quiet else 0
        self.prev = (X.copy(), cur, steps)
        self.last = dict(motion_mm=round(motion, 3), piece=int(np.argmax(per)), calm=self.n_calm,
                         **{k: round(float(v), 5) for k, v in zip(self.CHECK_TOL, cur)})
        return self.n_calm >= self.calm and steps * self.dt >= self.min_s - 1e-9

    def state(self):
        """arrays for the drape checkpoint, so a resumed run stops at the same step as an uninterrupted one"""
        return {} if self.prev is None else dict(rule_X=self.prev[0], rule_m=self.prev[1], rule_i=self.prev[2], rule_calm=self.n_calm)

    def load(self, z):
        if "rule_X" in z:
            self.prev, self.n_calm = (z["rule_X"], z["rule_m"], int(z["rule_i"])), int(z["rule_calm"])
