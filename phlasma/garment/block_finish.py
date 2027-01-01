"""How the draped sheet is finished for the picture: folded edges, seams, zip with tapes, teeth, slider and pull. Drawn on the simulated surface; nothing
here feeds a check. Metres. Sizes of the zip are those of a common 5 mm metal zip by eye (ours): tape 13 mm a side, chain 5 mm, pull 28 mm."""
import numpy as np

from . import draft

SETBACK = 0.0035  # each zip edge is folded back this far from the meeting line, so the teeth show. The sewing order says so


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def inward(P):
    """unit normals to the inside (left of travel) of a pattern edge"""
    t = _unit(np.gradient(P, axis=0))
    return np.c_[-t[:, 1], t[:, 0]]


def at_depth(skin, P, N, piece, Q, n, d):
    """surface points a distance d inside a pattern edge Q (metres); where the pattern has no cloth there (a corner) the sheet is carried on straight"""
    w0, w1 = skin.at(piece, Q + n * 1e-5), skin.at(piece, Q + n * 0.003)
    ok = (w0[0] >= 0) & (w1[0] >= 0)
    X0, X1 = skin.put(P, w0), skin.put(P, w1)
    M, inn = _unit(skin.put(N, w0)), _unit(X1 - X0)
    w = skin.at(piece, Q + n * d)
    X = np.where((w[0] >= 0)[:, None] & (d > 0), skin.put(P, w), X0 + inn * d)
    return X, _unit(np.where((w[0] >= 0)[:, None], skin.put(N, w), M)), inn, ok


def turned(skin, P, N, piece, Q, width, base=0.0, step=0.003):
    """a raw edge folded to the inside and stitched down: a round fold, then a flap `width` wide under the sheet -> (V, VN, F, uv) or None.
    Q = the pattern edge in metres (cloth on its left), base = how far inside it the fold runs"""
    Q = draft.resample(np.asarray(Q, float), step)
    n, t = inward(Q), skin.t
    X0, M, inn, ok = at_depth(skin, P, N, piece, Q, n, base)
    Xf, Mf, _, _ = at_depth(skin, P, N, piece, Q, n, base + width)
    if ok.sum() < 3:
        return None
    X0, M, inn, Xf, Mf, Q, n = (a[ok] for a in (X0, M, inn, Xf, Mf, Q, n))
    a = np.linspace(0, np.pi, 7)
    ring = [(X0 - M * t / 2 + (np.cos(k) * M - np.sin(k) * inn) * t, np.cos(k) * M - np.sin(k) * inn, 0.0) for k in a]   # round the outside of the fold: two thicknesses
    low = [(X0 - M * 1.5 * t, -M, 0.0), (Xf - Mf * 1.5 * t, -Mf, width), (Xf - Mf * 1.5 * t, _unit(Xf - X0), width), (Xf - Mf * 0.55 * t, _unit(Xf - X0), width)]
    R = ring + low
    k, m = len(R), len(Q)
    V, VN = np.stack([r[0] for r in R], 1), np.stack([r[1] for r in R], 1)
    uv = np.stack([Q + n * (base + r[2]) for r in R], 1)
    f = []
    for j in range(k - 1):
        if j == k - 3:  # the two rows at the flap's corner share a place
            continue
        i = np.arange(m - 1) * k + j
        f += [np.c_[i, i + 1, i + k], np.c_[i + 1, i + k + 1, i + k]]
    F = np.vstack(f)
    V, VN, uv = V.reshape(-1, 3), VN.reshape(-1, 3), uv.reshape(-1, 2)
    flip = (np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]) * VN[F[:, 0]]).sum(1) < 0
    F[flip] = F[flip][:, ::-1]
    return V, VN, F, uv


def smooth(A, sigma):
    from scipy.ndimage import gaussian_filter1d
    return gaussian_filter1d(A, sigma, axis=0, mode="nearest")


def _slab(w, l, t, r, c=0.25):
    """a rounded, chamfered plate centred on the origin: width x, length y, thickness z"""
    import trimesh
    a = np.linspace(0, np.pi / 2, 5)
    P = []
    for s, z in ((1.0, -t / 2 + c * t), (1.0, t / 2 - c * t), (0.0, -t / 2), (0.0, t / 2)):
        rr = r if s else max(r - c * t, 1e-5)
        for sx, sy in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
            P += [[sx * (w / 2 - r + rr * np.cos(k)), sy * (l / 2 - r + rr * np.sin(k)), z] for k in a]
    return trimesh.Trimesh(np.array(P)).convex_hull


def zip_parts(C, M, t, down, pitch=0.0026):
    """a closed metal zip along C (points on the meeting line, top first) with outward normals M; t = cloth thickness; down = (end of the zip sits at a
    hem: fit a box). -> {"metal": (V, F, VN), "tape": (V, F, VN)}"""
    import trimesh
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(C, axis=0), axis=1))]
    s = np.arange(0.0, d[-1], pitch / 2)
    X = np.stack([np.interp(s, d, C[:, k]) for k in range(3)], 1)
    N = np.stack([np.interp(s, d, M[:, k]) for k in range(3)], 1)
    sig = 0.012 / (pitch / 2)  # the chain is stiffer than the cloth it is sewn to: ripples shorter than about 2 cm do not reach it
    X, N = smooth(X, sig), smooth(N, sig)
    X[:, :] += np.linspace(1, 0, len(X))[:, None] * (C[0] - X[0]) + np.linspace(0, 1, len(X))[:, None] * (C[-1] - X[-1])
    T = _unit(np.gradient(X, axis=0))
    N = _unit(N - T * (N * T).sum(1, keepdims=True))
    B = np.cross(N, T)
    lift = -0.0002  # the chain's middle sits just under the outer face, between the folded edges
    out = []

    def put(m, i, b=0.0, n=0.0, along=0.0, tilt=0.0):
        A = np.eye(4)
        R = np.c_[B[i], T[i], N[i]]
        if tilt:
            c, q = np.cos(tilt), np.sin(tilt)
            R = R @ np.array([[1, 0, 0], [0, c, -q], [0, q, c]])
        A[:3, :3], A[:3, 3] = R, X[i] + B[i] * b + N[i] * (n + lift) + T[i] * along
        m = m.copy()
        m.apply_transform(A)
        out.append(m)
    body, head = _slab(0.0021, 0.00125, 0.0023, 0.0002), _slab(0.0013, 0.00095, 0.0017, 0.0002)
    a0, a1 = int(0.006 / (pitch / 2)), len(X) - (int(0.008 / (pitch / 2)) if down else 1)
    for i in range(a0, a1):
        g = 1 if i % 2 else -1
        put(body, i, b=g * 0.00150), put(head, i, b=g * 0.00005)
    top = min(a0 + 4, len(X) - 1)
    put(_slab(0.0098, 0.0125, 0.0016, 0.0022), top, n=0.0021), put(_slab(0.0098, 0.0110, 0.0012, 0.0022), top, n=-0.0021)
    put(_slab(0.0032, 0.0040, 0.0040, 0.0008), top, n=0.0, along=-0.0038)
    put(_slab(0.0026, 0.0085, 0.0018, 0.0008), top, n=0.0038, along=0.0005)
    hang = min(top + int(0.018 / (pitch / 2)), len(X) - 1)
    ring = trimesh.creation.annulus(r_min=0.0017, r_max=0.0034, height=0.0013, sections=32)
    put(ring, top, n=0.0043, along=0.0052)
    put(_slab(0.0068, 0.0230, 0.0014, 0.0024), hang, n=0.0036, along=0.0012)
    for g in (1, -1):
        put(_slab(0.0024, 0.0042, 0.0028, 0.0005), max(a0 - 3, 0), b=g * 0.0016)
    if down:
        put(_slab(0.0085, 0.0090, 0.0036, 0.0012), len(X) - 5, n=0.0002)
    m = trimesh.util.concatenate(out)
    m.unmerge_vertices()
    metal = np.asarray(m.vertices), np.asarray(m.faces), np.repeat(np.asarray(m.face_normals), 3, 0)
    # the woven tapes: a strip each side, under the folded edges, seen as a thin line beside the teeth
    V, VN, F, k = [], [], [], 0
    j = np.arange(0, len(X), 3)
    for g in (1, -1):
        for z, sgn in ((-0.0002, 1), (-0.0007, -1)):
            rows = [X[j] + B[j] * g * b + N[j] * (z + lift - dz) for b, dz in ((0.0011, 0.0), (SETBACK - 0.0002, 0.0), (SETBACK + 0.0012, 1.6 * t), (0.013, 1.6 * t))]
            A = np.stack(rows, 1)
            i = (np.arange(len(j) - 1)[:, None] * 4 + np.arange(3)[None]).ravel()
            f = np.vstack([np.c_[i, i + 1, i + 4], np.c_[i + 1, i + 5, i + 4]])
            A = A.reshape(-1, 3)
            nn = np.repeat(N[j], 4, 0) * sgn
            bad = (np.cross(A[f[:, 1]] - A[f[:, 0]], A[f[:, 2]] - A[f[:, 0]]) * nn[f[:, 0]]).sum(1) < 0
            f[bad] = f[bad][:, ::-1]
            V.append(A), VN.append(nn), F.append(f + k)
            k += len(A)
    return {"metal": metal, "tape": (np.vstack(V), np.vstack(F), np.vstack(VN))}


def strain(skin, meshes, X):
    """stretch of the cloth in percent at every drawn point, in the order of live/cloth.glb: the larger principal stretch of each simulated triangle
    against its flat pattern, averaged to the points by area"""
    uv = np.vstack([M["uv"] for M in meshes])
    T = np.vstack([M["tris"] + M["offset"] for M in meshes])
    D = np.stack([uv[T[:, 1]] - uv[T[:, 0]], uv[T[:, 2]] - uv[T[:, 0]]], -1)
    E = np.stack([X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]]], -1)
    A = 0.5 * np.abs(np.linalg.det(D))
    flat = A > 1e-12          # m2. The mesh can hold a triangle whose three corners lie on one straight edge: there is no cloth in it, and its stretch is nought over nought
    D[~flat] = np.eye(2)
    G = E @ np.linalg.inv(D)
    e = np.where(flat, (np.linalg.svd(G, compute_uv=False)[:, 0] - 1.0) * 100.0, 0.0)
    A = np.where(flat, A, 0.0)
    top, bot = np.zeros(len(uv)), np.zeros(len(uv))
    for c in range(3):
        np.add.at(top, T[:, c], e * A), np.add.at(bot, T[:, c], A)
    return skin.S @ (top / np.maximum(bot, 1e-12)), e, A


SPREAD = 0.015  # m: the stretch map is a weighted mean round each point, falling off over this distance. Ours


def even_out(skin, meshes, e, A, reach=SPREAD):
    """the stretch of each triangle (`strain`) as a map fit to look at: the area-weighted mean round every drawn point of its own piece, equal on both
    sides of a closed seam. Single triangles of the mesh stretch and shrink by turns; the leather over a few centimetres does not"""
    from scipy.spatial import cKDTree
    out, o = np.zeros(skin.N), 0
    for i, M in enumerate(meshes):
        C, k = M["uv"][M["tris"]].mean(1), len(M["tris"])
        own = np.flatnonzero(skin.pid == i)
        d, j = cKDTree(C).query(skin.uv[own], k=min(120, k), distance_upper_bound=3 * reach)
        ok = np.isfinite(d)
        j = np.where(ok, j, 0)
        w = np.where(ok, np.exp(-0.5 * np.where(ok, d, 0.0) ** 2 / reach ** 2) * A[o:o + k][j], 0.0)
        out[own] = (w * e[o:o + k][j]).sum(1) / np.maximum(w.sum(1), 1e-30)
        o += k
    s = skin.at_seam
    if len(s):
        g = skin.group[s]
        off = np.zeros(skin.N)
        off[s] = (np.bincount(g, out[s]) / np.maximum(np.bincount(g), 1))[g] - out[s]
        out = out + skin.moves_with @ off
    return out
