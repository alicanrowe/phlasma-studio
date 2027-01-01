"""Patches stitched flat on the piece under them, held at the exact point of the pattern they are sewn to.

glue_pairs (drape.py) ties a patch vertex to the nearest cloth VERTEX, which on an 8-12 mm mesh can be half an edge off.
Neighbouring vertices are then pulled sideways by different amounts and the patch buckles. Here, for a piece whose spec has
`glue_exact: true`, each patch vertex is matched in the shared pattern frame to the triangle of the host that covers it and is
held `gap` off that triangle, over the same barycentric point (two-sided position constraint, mass-weighted, Mueller et al. 2007).
"""
import numpy as np
import warp as wp

from .layer_order import cover, k_move


@wp.kernel
def k_patch(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), v: wp.array(dtype=int), t: wp.array(dtype=wp.vec3i),
            b: wp.array(dtype=wp.vec3), gap: wp.array(dtype=float), share: wp.array(dtype=float), dx: wp.array(dtype=wp.vec3)):
    k = wp.tid()
    i, f, c = v[k], t[k], b[k]
    p0, p1, p2 = x[f[0]], x[f[1]], x[f[2]]
    n = wp.normalize(wp.cross(p1 - p0, p2 - p0))
    d = p0 * c[0] + p1 * c[1] + p2 * c[2] + n * gap[k] - x[i]
    s = w[i] + w[f[0]] * c[0] * c[0] + w[f[1]] * c[1] * c[1] + w[f[2]] * c[2] * c[2]
    if s <= 0.0:
        return
    d = d * (share[k] / s)
    wp.atomic_add(dx, i, d * w[i])
    for j in range(3):
        wp.atomic_add(dx, f[j], -d * (w[f[j]] * c[j]))


def exact(M):
    return bool(M["piece"].spec.get("glue_exact"))


class PatchGlue:
    """Hosts are the pieces named by `glue_to`; where several cover a point, the one with the highest layer is used.
    X: placed start positions; they decide which side of the host is out."""

    fixed = False  # the pairs never change, so Cloth.step could record project() in a graph; off until a job with exact patches has matched an unrecorded run on a GPU

    def __init__(self, cl, meshes, X, gap=0.0045, log=print):
        v, t, b, g = [], [], [], []
        lay = lambda M: int(M["piece"].spec.get("layer", 0) or 0)
        for M in filter(exact, meshes):
            hosts = sorted((H for H in meshes if H is not M and any(H["name"].startswith(p) for p in M["piece"].spec.get("glue_to") or [])), key=lay)
            if not hosts:
                raise ValueError(f"{M['name']}: glue_exact needs glue_to to name a piece in the job")
            n = len(M["uv"])
            V, T, B, D = np.full(n, -1), np.zeros((n, 3), int), np.zeros((n, 3)), np.zeros(n)
            for H in hosts:
                k, c = cover(np.asarray(M["uv"], float), np.asarray(H["uv"], float), H["tris"])
                T_h = H["tris"] + H["offset"]
                N = np.cross(X[T_h[:, 1]] - X[T_h[:, 0]], X[T_h[:, 2]] - X[T_h[:, 0]])
                out = 1.0 if (N[:, :2] * X[T_h].mean(1)[:, :2]).sum() > 0 else -1.0     # away from the body's upright axis
                q = np.flatnonzero(k >= 0)
                V[q], T[q], B[q], D[q] = q + M["offset"], T_h[k[q]], c[q], out * gap * (lay(M) - lay(H))
            q = np.flatnonzero(V >= 0)
            if not len(q):
                raise ValueError(f"{M['name']}: no part of it lies over {[H['name'] for H in hosts]} in the pattern")
            if len(q) < 0.9 * n:
                raise ValueError(f"{M['name']}: {100 - 100 * len(q) / n:.0f} % of it hangs over the edge of {[H['name'] for H in hosts]} in the pattern")
            log("patch_glue", piece=M["name"], held=len(q), of=n)
            v += list(V[q]); t += list(T[q]); b += list(B[q]); g += list(D[q])
        self.cl, self.n = cl, len(v)
        self.pairs = np.array([(i, f[c.argmax()]) for i, f, c in zip(v, t, b)], int).reshape(-1, 2)
        if self.n:
            a = lambda q, ty, dt: wp.array(np.array(q, dt), dtype=ty, device=cl.dev)
            # One share per constraint, the same for the patch and the host, so a pull never pushes the garment as a whole:
            # see layer_order.push.
            v, t, b = np.array(v), np.array(t), np.array(b)
            n = np.bincount(np.r_[v, t[b > 1e-9]], minlength=cl.n)
            share = 1.0 / np.maximum(n[v], np.where(b > 1e-9, n[t], 0).max(1))
            self.share = a(share, float, np.float32)
            self.v, self.t, self.b, self.g = a(v, int, np.int32), a(t, wp.vec3i, np.int32), a(b, wp.vec3, np.float32), a(g, float, np.float32)

    def project(self):
        if self.n:
            c = self.cl
            wp.launch(k_patch, self.n, [c.x, c.w, self.v, self.t, self.b, self.g, self.share, c.dx], device=c.dev)
            wp.launch(k_move, c.n, [c.x, c.dx, c.cnt], device=c.dev)
