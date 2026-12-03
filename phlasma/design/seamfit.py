"""Close the seams by gradient, before any cloth is simulated.

Panels cut from one 3D target share their seam curves, so the flat pieces can only sew without a gap if each seam has
the same length on both sides and no triangle is asked to stretch. flatten.py gives each panel its best isolated
flattening; this module then moves ALL flat vertices together, with NVIDIA Warp supplying exact gradients (wp.Tape) and
L-BFGS (scipy) taking the steps, to minimise
    sum_edges ((|e_2d| - |e_3d|)/|e_3d|)^2   (the cloth stays the shape of the target)
  + w * sum_seam_segments ((|a_2d| - |b_2d|)/|a_3d|)^2   (both sides of every seam are the same length)
The forward drape (garment.drape) stays the final judge. This only decides where to start from.
"""
import numpy as np
import warp as wp
import scipy.optimize as so

wp.config.quiet = True


@wp.kernel
def _k_strain(uv: wp.array(dtype=wp.vec2d), e: wp.array(dtype=wp.vec2i), L: wp.array(dtype=wp.float64),
              wgt: wp.array(dtype=wp.float64), loss: wp.array(dtype=wp.float64)):
    t = wp.tid()
    d = uv[e[t][0]] - uv[e[t][1]]
    r = (wp.length(d) - L[t]) / L[t]
    wp.atomic_add(loss, 0, wgt[t] * r * r)


@wp.kernel
def _k_seam(uv: wp.array(dtype=wp.vec2d), s: wp.array(dtype=wp.vec4i), L: wp.array(dtype=wp.float64),
            w: wp.float64, loss: wp.array(dtype=wp.float64)):
    t = wp.tid()
    da = uv[s[t][0]] - uv[s[t][1]]
    db = uv[s[t][2]] - uv[s[t][3]]
    r = (wp.length(da) - wp.length(db)) / L[t]
    wp.atomic_add(loss, 0, w * r * r)


class Layout:
    """All panels in one vertex array. panels: list of dict(V (n,3), F (m,3), uv (n,2)); seams: list of
    (pa, ia, pb, ib): vertex index arrays along the seam on panels pa, pb, in matching order."""

    def __init__(self, panels, seams):
        self.panels, self.seams = panels, seams
        self.off = np.cumsum([0] + [len(p["V"]) for p in panels])
        self.V = np.concatenate([p["V"] for p in panels]).astype(float)
        self.uv0 = np.concatenate([p["uv"] for p in panels]).astype(float)
        edges = set()
        for k, p in enumerate(panels):
            for t in p["F"]:
                for i in range(3):
                    a, b = int(t[i]) + self.off[k], int(t[(i + 1) % 3]) + self.off[k]
                    edges.add((min(a, b), max(a, b)))
        self.E = np.array(sorted(edges), np.int32)
        self.L3 = np.linalg.norm(self.V[self.E[:, 0]] - self.V[self.E[:, 1]], axis=1)
        S = []
        for pa, ia, pb, ib in seams:
            ia = np.asarray(ia) + self.off[pa]; ib = np.asarray(ib) + self.off[pb]
            for k in range(len(ia) - 1):
                S.append((ia[k], ia[k + 1], ib[k], ib[k + 1]))
        self.S = np.array(S, np.int32).reshape(-1, 4)
        self.LS = np.linalg.norm(self.V[self.S[:, 0]] - self.V[self.S[:, 1]], axis=1) if len(S) else np.zeros(0)

    def seam_mismatch(self, uv):
        """|length_a - length_b| per seam segment, same units as the mesh (mm)."""
        if not len(self.S):
            return np.zeros(0)
        a = np.linalg.norm(uv[self.S[:, 0]] - uv[self.S[:, 1]], axis=1)
        b = np.linalg.norm(uv[self.S[:, 2]] - uv[self.S[:, 3]], axis=1)
        return np.abs(a - b)

    def seam_length_error(self, uv):
        """per-seam total length mismatch, mm: |sum a - sum b| (this is what the sewing machine has to eat)"""
        out, k = [], 0
        for pa, ia, pb, ib in self.seams:
            n = len(ia) - 1
            a = np.linalg.norm(uv[self.S[k:k + n, 0]] - uv[self.S[k:k + n, 1]], axis=1).sum()
            b = np.linalg.norm(uv[self.S[k:k + n, 2]] - uv[self.S[k:k + n, 3]], axis=1).sum()
            out.append(abs(a - b)); k += n
        return np.array(out)

    def optimise(self, w_seam=50.0, iters=300, device=None):
        n = len(self.V)
        dev = device or "cpu"
        E = wp.array(self.E, dtype=wp.vec2i, device=dev)
        L = wp.array(self.L3, dtype=wp.float64, device=dev)
        wgt = wp.array(np.ones(len(self.E)), dtype=wp.float64, device=dev)
        S = wp.array(self.S, dtype=wp.vec4i, device=dev)
        LS = wp.array(np.maximum(self.LS, 1e-9), dtype=wp.float64, device=dev)
        hist = []

        def f(x):
            uv = wp.array(x.reshape(n, 2), dtype=wp.vec2d, device=dev, requires_grad=True)
            loss = wp.zeros(1, dtype=wp.float64, device=dev, requires_grad=True)
            tape = wp.Tape()
            with tape:
                wp.launch(_k_strain, dim=len(self.E), inputs=[uv, E, L, wgt, loss], device=dev)
                if len(self.S):
                    wp.launch(_k_seam, dim=len(self.S), inputs=[uv, S, LS, w_seam, loss], device=dev)
            tape.backward(loss)
            g = uv.grad.numpy().reshape(-1).astype(float)
            hist.append(float(loss.numpy()[0]))
            return float(loss.numpy()[0]), g

        r = so.minimize(f, self.uv0.reshape(-1), jac=True, method="L-BFGS-B", options=dict(maxiter=iters, maxfun=iters * 2))
        self.uv = r.x.reshape(n, 2)
        return dict(loss_first=hist[0], loss_last=hist[-1], evals=len(hist))

    def per_panel(self, uv):
        return [uv[self.off[k]:self.off[k + 1]] for k in range(len(self.panels))]


def align_grain(uv, V, F, grain3d):
    """Rotate a flat panel so the mean image of the 3D grain direction points along +y (fabric/hide grain, 'straight
    grain left to right' conventions are the caller's choice of which axis)."""
    from .flatten import _local_frames
    g = np.asarray(grain3d, float); g /= np.linalg.norm(g)
    p = _local_frames(V, F)
    a, b, c = uv[F[:, 0]], uv[F[:, 1]], uv[F[:, 2]]
    D2 = np.stack([b - a, c - a], axis=2); D3 = np.stack([p[:, 1], p[:, 2]], axis=2)
    J = D2 @ np.linalg.inv(D3)
    x = (V[F[:, 1]] - V[F[:, 0]]); x /= np.linalg.norm(x, axis=1)[:, None]
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]); n /= np.linalg.norm(n, axis=1)[:, None]
    y = np.cross(n, x)
    gl = np.stack([(g * x).sum(1), (g * y).sum(1)], 1)       # grain in each triangle's frame
    gu = np.einsum("tab,tb->ta", J, gl).mean(0)
    ang = np.pi / 2 - np.arctan2(gu[1], gu[0])
    R = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
    return uv @ R.T
