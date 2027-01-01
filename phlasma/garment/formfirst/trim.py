"""Lapels, collar, pockets, epaulettes, zips and topstitching for the coat that body.build() makes.

Lapel: grafted into the front Panel. The leather leaves the roll line, turns over a small roll (4 rows of triangles) and lies
back over the front at a smooth height field above the front surface, so its front-view outline is the traced photo outline.
Collar: one Panel, in one (s, v) frame that runs from the right gorge round the back neck to the left gorge: a ruled stand from
the neck seam, a round fold, and a fall that is a shallow parabola from the fold to the traced outer edge. The depths a photo
cannot show (COLLAR_Y) were fitted once so the collar flattens with little stretch while clearing the coat; they are constants.
Trims: outlines in photo pixels, meshed in the torso chart and laid a fixed distance above the surface.
Do not cut from this: the hidden depths are estimates.
"""
import numpy as np
import scipy.sparse as sp
from scipy.interpolate import CubicSpline, LinearNDInterpolator
from scipy.sparse.linalg import splu
from scipy.spatial import cKDTree
from ...cad.mesh2d import mesh_ring
from . import body, frame
from .coat import Panel

ROLL_R = 3.0           # lapel roll radius, mm (the lapel lies 2 R proud at the roll)
ROLL_R_UNDER = 1.5     # right lapel where it passes under the left front (OVERLAP_LIFT = 4.5 mm of room)
FOLD_R = 4.0           # collar fold radius, mm
FOLD_ROWS = 4
THICK = 1.8            # one layer of trim above the surface it is sewn to, mm
Y = np.array([0.0, 1.0, 0.0])

# Lapel outlines, front photo pixels, sharp corner at the tip (rounded afterwards). free: break -> tip, notch: tip -> gorge
LAPEL = dict(
    L=dict(free=[(351, 447), (365, 435.5), (380, 424), (400, 409), (420, 395), (450, 371), (470, 353), (486, 338)],
           notch=[(486, 338), (470, 330), (455, 322), (440, 313.5), (425, 303.5), (411, 293)]),
    R=dict(free=[(392, 447), (376, 440), (360, 427), (345, 415), (320, 393), (295, 369), (271, 343), (264, 334)],
           notch=[(264, 334), (277, 327), (305, 315.5), (330, 303), (344, 293)]))


# ---- curves ----------------------------------------------------------------------------------------------------------
def _arc(P):
    return np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _step(x):
    x = np.clip(x, 0, 1)
    return x * x * x * (10 - 15 * x + 6 * x * x)


def fair(pts, deg=3, n=200):
    """Least-squares polynomial curve through traced points with the two ends exact: no wobble from the tracing."""
    p = np.asarray(pts, float)
    t = _arc(p) / _arc(p)[-1]
    B = lambda u: np.stack([u ** k * (1 - u) for k in range(1, deg)], -1)
    c = np.linalg.lstsq(B(t), p - p[0] - t[:, None] * (p[-1] - p[0]), rcond=None)[0]
    u = np.linspace(0, 1, n)
    return p[0] + u[:, None] * (p[-1] - p[0]) + B(u) @ c


def _cut(C, a, b):
    """dense polyline C without its first a and last b mm"""
    d = _arc(C)
    s = np.linspace(a, d[-1] - b, len(C))
    return np.stack([np.interp(s, d, C[:, k]) for k in range(C.shape[1])], -1)


def _bez(p0, c, p1, n=60):
    u = np.linspace(0, 1, n)[:, None]
    return (1 - u) ** 2 * p0 + 2 * u * (1 - u) * c + u ** 2 * p1


def _even(C, h, turn=0.45):
    """resample a dense curve at step h, closer where it bends so that no step turns more than about `turn` rad"""
    d = _arc(C)
    t = np.unwrap(np.arctan2(*np.diff(C[:, :2], axis=0).T[::-1]))
    k = np.r_[0, np.abs(np.diff(t)) / np.maximum(0.5 * (np.diff(d)[1:] + np.diff(d)[:-1]), 1e-9), 0]
    w = np.maximum(1 / h, k / turn)
    g = np.exp(-np.abs(d[:, None] - d[None]) / (1.2 * h))      # let the step grow gradually away from a bend
    w = np.maximum(1 / h, (w[None] * g).max(1))
    W = np.r_[0, np.cumsum(0.5 * (w[1:] + w[:-1]) * np.diff(d))]
    s = np.interp(np.linspace(0, W[-1], max(2, int(np.ceil(W[-1]))) + 1), W, d)
    return np.stack([np.interp(s, d, C[:, j]) for j in range(C.shape[1])], -1)


def loop(curves, rho, h):
    """Close a list of dense head-to-tail curves into one outline, corner i (start of curve i) rounded from rho[i] mm away."""
    n = len(curves)
    out = []
    for i, c in enumerate(curves):
        a, b = rho[i], rho[(i + 1) % n]
        q = _cut(c, a, b)
        if a:
            p = curves[i - 1]
            d = _arc(p)
            e = np.array([np.interp(d[-1] - a, d, p[:, k]) for k in range(2)])
            out.append(_bez(e, c[0], q[0]))
        out.append(q)
    return np.vstack([_even(c, h)[:-1] for c in out])


# ---- mesh helpers ----------------------------------------------------------------------------------------------------
def _flip_like(F, Fn):
    """orient patch Fn so it continues F across the edges they share"""
    e = {(int(a), int(b)) for t in F for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0]))}
    same = sum((int(a), int(b)) in e for t in Fn for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])))
    opp = sum((int(b), int(a)) in e for t in Fn for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])))
    assert (same == 0) != (opp == 0), (same, opp)
    return Fn[:, ::-1] if same else Fn


def _quads(I):
    """triangles of a grid of vertex ids, collapsed cells dropped"""
    a, b, c, d = I[:-1, :-1].ravel(), I[:-1, 1:].ravel(), I[1:, :-1].ravel(), I[1:, 1:].ravel()
    F = np.vstack([np.c_[a, c, b], np.c_[b, c, d]])
    return F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])]


def vertex_normals(V, F):
    f = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    n = np.zeros_like(V)
    for k in range(3):
        np.add.at(n, F[:, k], f)
    return _unit(n)


def closest(P, V, F, k=12):
    """nearest mesh point to each P: (point, normal interpolated from the vertices)"""
    T = V[F]
    N = vertex_normals(V, F)[F]
    J = cKDTree(T.mean(1)).query(P, min(k, len(F)))[1]
    a, b, c = T[J, 0], T[J, 1], T[J, 2]
    p = P[:, None]
    ab, ac, ap = b - a, c - a, p - a
    dot = lambda x, y: (x * y).sum(-1)
    d00, d01, d11, d20, d21 = dot(ab, ab), dot(ab, ac), dot(ac, ac), dot(ap, ab), dot(ap, ac)
    den = np.maximum(d00 * d11 - d01 ** 2, 1e-12)
    v, w = (d11 * d20 - d01 * d21) / den, (d00 * d21 - d01 * d20) / den
    B = [np.stack([1 - v - w, v, w], -1)]
    z = np.zeros_like(v)
    for i, j, e0, e1 in ((0, 1, a, b), (1, 2, b, c), (2, 0, c, a)):
        t = np.clip(dot(p - e0, e1 - e0) / np.maximum(dot(e1 - e0, e1 - e0), 1e-12), 0, 1)
        q = [z, z, z]
        q[i], q[j] = 1 - t, t
        B.append(np.stack(q, -1))
    inside = (B[0] >= -1e-9).all(-1)
    B = np.stack(B, 2)                                                  # (n, k, 4, 3)
    Q = np.einsum("nkbi,nkix->nkbx", B, T[J])
    D = np.linalg.norm(Q - P[:, None, None], axis=-1)
    D[:, :, 0][~inside] = np.inf
    m = D.reshape(len(P), -1).argmin(1)
    i = np.arange(len(P))
    jj, bb = m // 4, m % 4
    return Q[i, jj, bb], _unit(np.einsum("ni,nix->nx", B[i, jj, bb], N[J[i, jj]]))


def inset(panel, edge, d=6.0, side=1, off=0.5, step=3.0, span=None, trim=True):
    """Polyline d mm inside a panel boundary stretch, off mm above it (side=-1: on the turned-over face).
    edge: edge name or list of names run head to tail. Ends stop d mm short of the neighbouring edges."""
    V, F = panel.V, panel.F
    names = [edge] if isinstance(edge, str) else edge
    ids = np.concatenate([panel.edges[names[0]]] + [panel.edges[e][1:] for e in names[1:]])
    P = V[ids]
    P = body.resample(P, max(3, int(_arc(P)[-1] / step) + 1))
    if span:
        P = P[int(span[0] * len(P)):int(np.ceil(span[1] * len(P)))]
    _, n = closest(P, V, F)
    T = _unit(np.gradient(P, axis=0))
    m = _unit(np.cross(n, T))
    probe = closest(P + 0.6 * d * m, V, F)[0] - P                        # which side of the edge is leather
    if np.median((probe * m).sum(1)) < 0.3 * d:
        m = -m
    Q, nq = closest(P + d * m, V, F)
    if trim:
        bd = boundary_points(panel)
        Q_ok = cKDTree(bd).query(Q)[0] > 0.93 * d
        Q, nq = Q[Q_ok], nq[Q_ok]
    return Q + side * off * nq


def boundary_points(panel, step=1.0):
    F = panel.F
    E = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    u, i, c = np.unique(np.sort(E, 1), axis=0, return_index=True, return_counts=True)
    a, b = panel.V[u[c == 1, 0]], panel.V[u[c == 1, 1]]
    k = int(np.ceil(np.linalg.norm(a - b, axis=1).max() / step)) + 1
    t = np.linspace(0, 1, k)[:, None, None]
    return (a * (1 - t) + b * t).reshape(-1, 3)


def develop(G, iters=30):
    """Flatten a strip given as a grid of points (rows, cols, 3): unroll it cell by cell, then as-rigid-as-possible sweeps.
    Returns (uv (rows, cols, 2), F, strain (m, 2) = principal stretches - 1)."""
    nr, nc = G.shape[:2]
    V = G.reshape(-1, 3)
    F = _quads(np.arange(nr * nc).reshape(nr, nc))
    F = F[np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1) > 1e-6]
    X = V[F]
    x1 = np.linalg.norm(X[:, 1] - X[:, 0], axis=1)
    e = (X[:, 1] - X[:, 0]) / x1[:, None]
    c = X[:, 2] - X[:, 0]
    cx = (c * e).sum(1)
    q = np.stack([0 * x1, x1 + 0j, cx + 1j * np.linalg.norm(c - cx[:, None] * e, axis=1)], 1)
    # unroll along the strip with the chords of its first and last row
    A, B = G[0], G[-1]
    d = lambda p, q_: np.linalg.norm(p - q_)
    def third(a, b, ra, rb, sg):
        L = abs(b - a)
        x = (ra * ra - rb * rb + L * L) / (2 * L)
        return a + (b - a) / L * (x + sg * 1j * np.sqrt(max(ra * ra - x * x, 0)))
    za, zb = [0j], [-1j * d(A[0], B[0])]
    for i in range(nc - 1):
        za.append(third(za[i], zb[i], d(A[i], A[i + 1]), d(B[i], A[i + 1]), 1))
        zb.append(third(za[i + 1], zb[i], d(A[i + 1], B[i + 1]), d(B[i], B[i + 1]), 1))
    l = np.r_[np.zeros((1, nc)), np.cumsum(np.linalg.norm(np.diff(G, axis=0), axis=2), 0)]
    l = l / l[-1]
    z = (np.array(za) * (1 - l) + np.array(zb) * l).ravel()
    I, J, W, D = [], [], [], []
    for k in range(3):
        i, j, m = k, (k + 1) % 3, (k + 2) % 3
        a, b = q[:, i] - q[:, m], q[:, j] - q[:, m]
        w = np.maximum(0.5 * (a * b.conj()).real / np.abs((a.conj() * b).imag), 1e-3)
        I.append(F[:, i]); J.append(F[:, j]); W.append(w); D.append(q[:, j] - q[:, i])
    I, J, W, D = np.array(I), np.array(J), np.array(W), np.array(D)
    n = nr * nc
    S = sp.coo_matrix((np.r_[W.ravel(), W.ravel()], (np.r_[I.ravel(), J.ravel()], np.r_[J.ravel(), I.ravel()])), shape=(n, n)).tocsr()
    lu = splu((sp.diags(np.asarray(S.sum(1)).ravel() + 1e-9) - S).tocsc())
    if ((z[F[:, 1]] - z[F[:, 0]]).conj() * (z[F[:, 2]] - z[F[:, 0]])).imag.sum() < 0:
        z = z.conj()
    for _ in range(iters):
        R = (W * D.conj() * (z[J] - z[I])).sum(0)
        t = W * D * (R / np.maximum(np.abs(R), 1e-12))
        b = np.zeros(n, complex)
        np.add.at(b, J, t); np.add.at(b, I, -t)
        z = lu.solve(b.real) + 1j * lu.solve(b.imag)
        z -= z.mean()
    a, b = z[F[:, 1]] - z[F[:, 0]], z[F[:, 2]] - z[F[:, 0]]
    fx = a / q[:, 1].real                                               # the affine map as f(w) = P w + Q conj(w)
    fy = (b - fx * q[:, 2].real) / q[:, 2].imag
    p_, q_ = np.abs(fx - 1j * fy) / 2, np.abs(fx + 1j * fy) / 2
    return np.stack([z.real, z.imag], -1).reshape(nr, nc, 2), F, np.c_[p_ + q_ - 1, p_ - q_ - 1]


# ---- lapels ----------------------------------------------------------------------------------------------------------
def front_surface(x, z, t):
    """front surface of side t at a front-view position, with the left front's overlap lift"""
    P = body.on_front(x, z)
    return body.lift_left(P.reshape(-1, 3)).reshape(P.shape) if t == "L" else P


def front_n(x, z, t, e=1.0):
    a = front_surface(x + e, z, t) - front_surface(x - e, z, t)
    b = front_surface(x, z + e, t) - front_surface(x, z - e, t)
    n = np.cross(b, a)
    return _unit(n * np.sign(n[..., 1:2] + 1e-12))


def _roll_radius(s, t):
    """0 at the break point (the fold dies out at the edge), then the full roll; the right one stays thin under the left front"""
    r = ROLL_R * (1 - (1 - np.clip(s / 45, 0, 1)) ** 2.5)
    if t == "R":
        u = ROLL_R_UNDER * (1 - (1 - np.clip(s / 25, 0, 1)) ** 2.5)
        r = u + (ROLL_R - ROLL_R_UNDER) * _step((s - 78) / 60)
    return r


def _roll_frame(P, t):
    """unit vector away from the panel in its surface, and the 'up' vector that keeps front-view offsets exact"""
    n = front_n(P[:, 0], P[:, 2], t)
    T = _unit(np.gradient(P, axis=0))
    o = np.cross(T, n)
    o *= np.sign(o[:, :1] * (-1 if t == "R" else 1))                   # the right front lies at +x: away is -x
    return _unit(o), Y / n[:, 1:2], n


def add_lapel(coat, t, h):
    p = coat.panels[f"front_{t}"]
    ids = np.asarray(p.edges["roll"])
    V = p.V.copy()
    P0 = V[ids]
    s = _arc(P0)
    r = _roll_radius(s, t)
    o, up, _ = _roll_frame(P0, t)
    # draw the front back by the roll radius so the outside of the roll, not its start, is on the photo's line
    back = r * _step((s[-1] - s) / 90)
    bd = np.zeros(len(V), bool)
    for e in p.edges.values():
        bd[e] = True
    w, j = cKDTree(P0).query(V)
    k = np.where(bd, 0, 1 - _step(w / (5 * h)))
    k[ids] = 1
    Q = V - (k * back[j])[:, None] * o[j]
    V[k > 0] = front_surface(Q[k > 0, 0], Q[k > 0, 2], t)
    V[ids[[0, -1]]] = P0[[0, -1]]
    B = V[ids]
    # roll: FOLD_ROWS rows, all closing on the break vertex
    n, K = len(ids), FOLD_ROWS
    ph = np.linspace(0, np.pi, K + 1)[1:, None, None]
    R = r[:, None]
    strip = B + R * np.sin(ph) * o + R * (1 - np.cos(ph)) * up         # (K, n, 3)
    n0 = len(V)
    I = np.empty((K + 1, n), int)
    I[0] = ids
    I[1:, 0] = ids[0]
    I[1:, 1:] = n0 + np.arange(K * (n - 1)).reshape(K, n - 1)
    V = np.vstack([V, strip[:, 1:].reshape(-1, 3)])
    F = np.vstack([p.F, _flip_like(p.F, _quads(I))])
    # lapel: outline in the front view, height = front surface + the roll's rise at the same station
    L = LAPEL[t]
    fr, no = fair(frame.front(L["free"]), 3), fair(frame.front(L["notch"]), 3)
    G = V[I[K]][:, [0, 2]]
    fr = fr + np.linspace(1, 0, len(fr))[:, None] ** 2 * (G[0] - fr[0])
    no = no + np.linspace(0, 1, len(no))[:, None] ** 2 * (G[-1] - no[-1])
    rho = 11.0
    a, b = _cut(fr, 0, rho), _cut(no, rho, 0)
    he = 0.6 * h                                                        # finer along the visible outline
    c1, c2, c3 = _even(a, he), _even(_bez(a[-1], fr[-1], b[0]), he), _even(b, he)
    mid = len(c2) // 2
    ring = np.vstack([G[::-1][:-1], c1[:-1], c2[:-1], c3[:-1]])          # gorge -> break -> tip -> gorge
    U, Fl = mesh_ring(ring, h)
    ax = np.polyfit(s, B[:, [0, 2]], 1)[0]
    ax = ax / np.linalg.norm(ax)
    su = np.clip((U - B[0, [0, 2]]) @ ax, 0, s[-1])
    X = front_surface(U[:, 0], U[:, 1], t)
    X[:, 1] += 2 * _roll_radius(su, t) / front_n(U[:, 0], U[:, 1], t)[:, 1]
    X[:, [0, 2]] = U
    gid = np.empty(len(U), int)
    gid[:n] = I[K][::-1]
    gid[n:] = len(V) + np.arange(len(U) - n)
    V = np.vstack([V, X[n:]])
    F = np.vstack([F, _flip_like(F, gid[Fl])])
    m = len(ring)
    tip = n - 1 + len(c1) - 1 + mid
    p.edges["lapel_edge"] = gid[np.arange(n - 1, tip + 1)]
    p.edges["lapel_notch"] = np.r_[gid[np.arange(tip, m)], I[::-1, -1]]
    del p.edges["roll"]
    p.meta.setdefault("creases", {})["roll"] = [int(i) for i in ids]
    p.meta["roll_radius"] = [round(float(x), 2) for x in r]
    p.meta["lapel_from"] = int(n0)
    p.V, p.F = V, F
    return p


# ---- collar ----------------------------------------------------------------------------------------------------------
# Per side, gorge -> centre back, (x, z) mm from the photos: fold crest and outer edge (sharp tip first).
_fx = lambda px: frame.front(px)
CREST = dict(R=np.vstack([_fx([(343.3, 258), (340, 222), (337.6, 187), (337, 163)]), [(38, 922.0), (0, 923.0)]]),
             L=np.vstack([_fx([(417.5, 258), (425, 222), (431.5, 187), (434.5, 163)]), [(-38, 922.0), (0, 923.0)]]))
OUTER = dict(R=np.vstack([_fx([(232.5, 297), (246, 262), (258, 238), (268.5, 215)]), [(119, 868.1), (94, 879.9), (55, 890.8), (0, 892.0)]]),
             L=np.vstack([_fx([(520.5, 314), (510, 281), (501.5, 252), (493.5, 225)]), [(-113, 868.1), (-92, 879.9), (-55, 890.8), (0, 892.0)]]))
SAG = dict(R=1.0, L=5.0)        # the collar's short end edge bows up this much, mm
# depths the photos do not show: y of the crest and outer points above, bow of the fall at s = 0, .25, .5, .75, 1 (half)
COLLAR_Y = dict(
    crest=dict(R=[106.8, 83.1, 37.8, -13.0, -60.2, -71.1], L=[114.4, 88.5, 40.5, -11.0, -55.3, -71.1]),
    outer=dict(R=[89.9, 80.5, 67.0, 43.1, 4.3, -41.2, -77.0, -89.3], L=[99.2, 93.7, 84.1, 65.5, 11.0, -40.6, -76.2, -89.3]),
    bow=dict(R=[8.0, 4.5, 3.8, 2.7, 2.1], L=[11.2, 3.0, 4.3, 3.2, 2.1]))


def _neck(coat):
    """neck seam loop, right gorge -> back -> left gorge: [(panel, edge, ids in that order)]"""
    return [("front_R", "neck", 1), ("yoke", "neck_R", 1), ("yoke", "neck_L", 1), ("front_L", "neck", -1)]


class CollarShape:
    """The collar as a smooth map: stand(s, v), fold(s, u), fall(s, v) with s in [0, 1] from right gorge to left gorge."""
    M = 241

    def __init__(self, coat, par=COLLAR_Y):
        segs = [coat.panels[a].V[coat.panels[a].edges[e]][::d] for a, e, d in _neck(coat)]
        self.segs = segs
        H1, H2 = np.vstack([segs[0], segs[1][1:]]), np.vstack([segs[2], segs[3][1:]])
        d1, d2 = _arc(H1), _arc(H2)
        self.N = np.vstack([H1, H2[1:]])
        self.sN = np.r_[0.5 * d1 / d1[-1], 0.5 + 0.5 * d2[1:] / d2[-1]]
        s = self.s = np.linspace(0, 1, self.M)
        N = np.stack([np.interp(s, self.sN, self.N[:, k]) for k in range(3)], -1)
        r = FOLD_R
        g0 = {}
        for t, P in (("R", segs[0]), ("L", segs[3][::-1])):              # gorge frame = the lapel roll's own frame
            G = P[:1]
            n = front_n(G[:, 0], G[:, 2], t)[0]
            tr = _unit(frame.front(body.CF[t]["roll"][1]) - frame.front(body.CF[t]["roll"][0]))[0]
            e = np.cross(np.array([tr[0], 0, tr[1]]), n)
            e = _unit(e * np.sign(e[0] * (-1 if t == "R" else 1)))
            g0[t] = (G[0], n, e)
        def halves(pts, ys, first=None):
            R = np.c_[pts["R"][:, 0], ys["R"], pts["R"][:, 1]]
            L = np.c_[pts["L"][:, 0], ys["L"], pts["L"][:, 1]]
            L[-1] = R[-1]
            if first:
                R, L = np.vstack([first["R"], R]), np.vstack([first["L"], L])
            A = np.vstack([R, L[::-1][1:]])
            d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(A, axis=0), axis=1) ** 0.75)]
            c = CubicSpline(d, A)
            x = np.linspace(0, d[-1], 1601)
            D = c(x)
            a = _arc(D)
            am = np.interp(d[len(R) - 1], x, a)
            return np.stack([np.interp(np.where(s <= 0.5, 2 * s * am, am + (2 * s - 1) * (a[-1] - am)), a, D[:, k]) for k in range(3)], -1)
        Q = halves(CREST, par["crest"], {t: g0[t][0] + r * g0[t][1] + r * g0[t][2] for t in "RL"})
        E = halves(OUTER, par["outer"])
        T = _unit(np.gradient(Q, axis=0))
        mm = np.minimum(s, 1 - s) * _arc(Q)[-1]
        d = _unit(Q - N)
        e0 = np.where(s[:, None] < 0.5, g0["R"][2], g0["L"][2])
        w = _step(mm / 90)[:, None]
        e = (1 - w) * e0 + w * d
        e = _unit(e - (e * T).sum(1, keepdims=True) * T)
        n = np.cross(T, e)
        n *= np.sign(n[0] @ g0["R"][1])
        C = Q - r * e
        # the ends start exactly at the gorge vertices
        K0 = C - r * n
        fix = np.exp(-(s * _arc(Q)[-1] / 12) ** 2)[:, None] * (g0["R"][0] - K0[0]) + np.exp(-((1 - s) * _arc(Q)[-1] / 12) ** 2)[:, None] * (g0["L"][0] - K0[-1])
        C = C + fix
        hb = np.linspace(0, 1, 5)
        b = CubicSpline(np.r_[hb / 2, 1 - hb[::-1][1:] / 2], np.r_[par["bow"]["R"], par["bow"]["L"][::-1][1:]])(s)
        m = _unit(np.cross(T, E - C))
        m *= np.sign(m[0] @ g0["R"][1])
        sag = SAG["R"] * np.exp(-(mm / 30) ** 2) * (s < 0.5) + SAG["L"] * np.exp(-(mm / 30) ** 2) * (s >= 0.5)
        B = b[:, None] * m + sag[:, None] * np.array([0, 0, 1.0])
        ph = np.full(self.M, np.pi)
        for _ in range(6):
            K1 = C + r * (-np.cos(ph)[:, None] * n + np.sin(ph)[:, None] * e)
            f = (E - K1) + 4 * B
            ph = np.arctan2((f * n).sum(1), (f * e).sum(1)) % (2 * np.pi)
        lift = 3.5 * np.exp(-(mm / 18) ** 2)                               # the collar end sits just above the lapel's roll
        self.K = CubicSpline(s, np.c_[C, e, n, ph, lift])
        self.NN = N
        K1 = self.fold(s, np.ones_like(s))
        self.E3 = CubicSpline(s, np.c_[K1, E, B])
        self.Q = Q
        self.width = np.linalg.norm(self.fold(s, 0 * s) - N, axis=1)

    def n_at(self, s):
        return np.stack([np.interp(s, self.sN, self.N[:, k]) for k in range(3)], -1)

    def fold(self, s, u):
        A = self.K(s)
        ph = A[..., 9] * u
        P = A[..., :3] + FOLD_R * (-np.cos(ph)[..., None] * A[..., 6:9] + np.sin(ph)[..., None] * A[..., 3:6])
        P[..., 2] += A[..., 10] * _step(u)
        return P

    def stand(self, s, v):
        return self.n_at(s) * (1 - v[..., None]) + self.fold(s, 0 * s) * v[..., None]

    def fall(self, s, v):
        A, v = self.E3(s), v[..., None]
        return A[..., :3] * (1 - v) + A[..., 3:6] * v + 4 * v * (1 - v) * A[..., 6:9]

    def grid(self, ns=61, nst=4, nf=4, nv=9):
        s = np.linspace(0, 1, ns)
        rows = [self.stand(s, np.full(ns, v)) for v in np.linspace(0, 1, nst + 1)[:-1]]
        rows += [self.fold(s, np.full(ns, u)) for u in np.linspace(0, 1, nf + 1)[:-1]]
        rows += [self.fall(s, np.full(ns, v)) for v in np.linspace(0, 1, nv)]
        return np.array(rows)


def add_collar(coat, h, par=COLLAR_Y):
    C = CollarShape(coat, par)
    nN = len(C.N)
    L = _arc(C.Q)[-1]
    nc = int(round(L / h)) + 1
    sc = np.linspace(0, 1, nc)
    # stand: lens between the neck seam and the foot of the fold, both closing on the gorge vertices
    W = lambda s: np.interp(s, C.s, C.width)
    low = np.c_[C.sN * L, 0 * C.sN]
    top = np.c_[sc * L, W(sc)]
    U, Fs = mesh_ring(np.vstack([low, top[::-1][1:-1]]), h)
    su = np.clip(U[:, 0] / L, 0, 1)
    V = C.stand(su, np.clip(U[:, 1] / np.maximum(W(su), 1e-9), 0, 1))
    V[:nN] = C.N
    top_ids = np.r_[0, np.arange(nN, nN + nc - 2)[::-1], nN - 1]
    V[top_ids[1:-1]] = C.fold(sc[1:-1], 0 * sc[1:-1])
    nrm = vertex_normals(V, Fs)
    mid = nN // 2
    if nrm[mid] @ C.K(0.5)[6:9] < 0:
        Fs = Fs[:, ::-1]
    # fold rows
    K = FOLD_ROWS
    I = np.empty((K + 1, nc), int)
    I[0] = top_ids
    I[1:] = len(V) + np.arange(K * nc).reshape(K, nc)
    V = np.vstack([V] + [C.fold(sc, np.full(nc, k / K)) for k in range(1, K + 1)])
    F = np.vstack([Fs, _flip_like(Fs, _quads(I))])
    # fall: outline and mesh in its own flat development, then mapped back through (s, v)
    ns, nv = 161, 21
    gs, gv = np.meshgrid(np.linspace(0, 1, ns), np.linspace(0, 1, nv))
    G = C.fall(gs, gv).reshape(-1, 3)
    fg = develop(G.reshape(nv, ns, 3))[0]
    flat = fg.reshape(-1, 2)
    inv = LinearNDInterpolator(flat, np.c_[gs.ravel(), gv.ravel()])
    near = cKDTree(flat)
    row = np.stack([np.interp(sc, gs[0], fg[0, :, k]) for k in range(2)], -1)
    endL, out, endR = fg[:, -1], fg[-1, ::-1], fg[::-1, 0]
    rho = 13.0
    a, b, c = _cut(endL, 0, rho), _cut(out, rho, rho), _cut(endR, rho, 0)
    he = 0.6 * h
    parts = [_even(q, he) for q in (a, _bez(a[-1], out[0], b[0]), b, _bez(b[-1], out[-1], c[0]), c)]
    ring = np.vstack([row[:-1]] + [q[:-1] for q in parts])
    U, Ff = mesh_ring(ring, h)
    sv = inv(U)
    bad = np.isnan(sv[:, 0])
    sv[bad] = np.c_[gs.ravel(), gv.ravel()][near.query(U[bad])[1]] if bad.any() else 0
    # boundary stretches that lie on a side of the (s, v) square get their exact parameter back
    def along(P, side, par_):
        d = _arc(side)
        return np.interp([d[j] + (p - side[j]) @ _unit(side[min(j + 1, len(d) - 1)] - side[max(j - 1, 0)]) for p, j in zip(P, cKDTree(side).query(P)[1])], d, par_)
    k = nc - 1
    for i, (q, side) in enumerate(zip(parts, (endL, None, out, None, endR))):
        m = len(q) - 1
        if i == 0:
            sv[k:k + m] = np.c_[np.ones(m), along(q[:-1], endL, gv[:, 0])]
        elif i == 2:
            sv[k:k + m] = np.c_[along(q[:-1], out, gs[0, ::-1]), np.ones(m)]
        elif i == 4:
            sv[k:k + m] = np.c_[np.zeros(m), along(q[:-1], endR, gv[::-1, 0])]
        k += m
    X = C.fall(sv[:, 0], sv[:, 1])
    gid = np.r_[I[K], len(V) + np.arange(len(U) - nc)]
    V = np.vstack([V, X[nc:]])
    F = np.vstack([F, _flip_like(F, gid[Ff])])
    cnt = np.cumsum([nc - 1] + [len(q) - 1 for q in parts])
    tL, tR = cnt[1] + len(parts[1]) // 2, cnt[3] + len(parts[3]) // 2
    wrap = np.r_[np.arange(len(ring)), 0]
    ed = {}
    k = 0
    for (pn, en, d), nm, seg in zip(_neck(coat), ("neck_fR", "neck_bR", "neck_bL", "neck_fL"), C.segs):
        i = np.arange(k, k + len(seg))
        ed[nm] = i[::d]
        k += len(seg) - 1
    ed["end_L"] = np.r_[I[:-1, -1], gid[np.arange(nc - 1, tL + 1)]]
    ed["outer"] = gid[np.arange(tL, tR + 1)]
    ed["end_R"] = np.r_[gid[wrap[tR:]], I[:-1, 0][::-1]]
    p = coat.add(Panel("collar", V, F, ed, meta=dict(creases=dict(fold=[int(i) for i in I[K // 2]]), fold_radius=FOLD_R,
                                                     fold_rows=[int(I[1, 0]), int(I[K, -1])])))
    for (pn, en, d), nm in zip(_neck(coat), ("neck_fR", "neck_bR", "neck_bL", "neck_fL")):
        coat.sew(pn, en, "collar", nm, "collar")
    return p


# ---- trims on the torso ----------------------------------------------------------------------------------------------
# Outlines in photo pixels. Each entry of a path is a traced run; runs meet at corners, rounded by rho mm.
D_PANEL = [[(376, 447), (400, 443.5), (427, 445.5), (460, 455), (493, 473), (527, 498), (551, 528), (565, 560), (570, 588), (567, 614),
            (556, 639), (537, 659), (510, 674), (477, 682), (443, 677.5), (401, 668)], [(401, 668), (377, 627)], [(377, 627), (376, 447)]]
PATCH = [[(430, 530), (522, 530)], [(522, 530), (521, 645)], [(521, 645), (429, 642)], [(429, 642), (430, 530)]]
FLAP = [[(425.5, 518), (523, 514.5)], [(523, 514.5), (526.5, 556)], [(526.5, 556), (512, 561), (499, 566.5), (487, 571.5), (475, 573.5)],
        [(475, 573.5), (463, 571.5), (451, 566), (439, 562), (425.5, 561)], [(425.5, 561), (425.5, 518)]]
WELT_L = [(490, 716), (504.5, 709.5), (560, 831), (545.5, 840)]           # four corners: top inner, top outer, bottom outer, bottom inner
WELT_R = [(266, 711), (251.5, 702), (202, 823), (211, 832)]
ZIP_R = [(286, 504), (270, 499), (217, 650), (235, 660)]                  # zipped hand pocket window, wearer's right
ZIP_CHEST = [(424, 409), (522, 380), (526, 393), (429, 424)]              # zipped chest pocket window, wearer's left
ZIP_D = [(394, 455), (412, 455), (415, 629), (393, 629)]                  # zip window in the D panel
TAB_L = [(260, 547), (267, 549), (274.5, 601), (265, 601)]                # dart tabs, back photo
TAB_R = [(504.5, 553), (497.5, 551), (494, 602), (502.5, 602)]
ZIP_MAIN_R = [(299, 293), (306, 330), (318, 385), (327, 425), (337, 462), (343.5, 500), (347, 560), (349, 640), (349.5, 720), (349.5, 820)]


def poly4(c):
    return [[c[i], c[(i + 1) % len(c)]] for i in range(len(c))]


def _dense(run, side):
    """traced run -> dense smooth (x, z) polyline (parametric least squares for long runs, straight for two points)"""
    p = (frame.front if side == "f" else frame.back)(run)
    if len(p) == 2:
        return p[0] + np.linspace(0, 1, 60)[:, None] * (p[1] - p[0])
    return fair(p, 3 if len(p) < 9 else 7, 400)


def inside_panel(xz, t, margin=9.0):
    """Squeeze front-view points sideways so they stay `margin` mm inside the side seam. The photo coat lies flat and shows more
    of its side than this rounded body does, so the D panel's outer bulge cannot be at its photo position."""
    sd = body.smooth(body.SIDE_F, 300)
    x, z = np.abs(xz[:, 0]), xz[:, 1]
    lim = np.interp(z, sd[::-1, 1], sd[::-1, 0]) - margin
    lim = np.where(z > 600, 1e3, lim)
    knee = lim - 50
    over = np.maximum(x - knee, 0)
    return np.c_[np.sign(xz[:, 0]) * np.where(over > 0, knee + 50 * np.tanh(over / 50), x), z]


def _on(th, q, t, off):
    """torso point at chart position, lifted off mm along the normal (t: L adds the overlap lift, None: back)"""
    def S(a, b):
        P = body.surf(a, b)
        return body.lift_left(P) if t == "L" else P
    P = S(th, q)
    n = _unit(np.cross(S(th + 1e-3, q) - S(th - 1e-3, q), S(th, q + .2) - S(th, q - .2)))
    n *= np.sign((n * (P - np.array([0, 0, 1.0]) * P[:, 2:])).sum(1, keepdims=True))
    return P + off * n


def lay(xz, t, off, side="f"):
    """front (or back) view points -> surface points off mm proud"""
    C = body.chart(xz[:, 0], xz[:, 1], side)
    return _on(C[:, 0], C[:, 1], t, off)


def patch(coat, name, runs, t, layer, h, rho=0.0, side="f", squeeze=False, on=None):
    """trim panel from traced runs; layer = number of leather thicknesses above the shell. Edges e0..en follow the runs."""
    D = [_dense(r, side) for r in runs]
    if squeeze:
        D = [inside_panel(d, t) for d in D]
    R = body.R_CHART
    Ch = [body.chart(d[:, 0], d[:, 1], side) * [-R, 1] for d in D]
    rho = [rho] * len(D) if np.isscalar(rho) else rho
    n = len(Ch)
    B, e, k = [], {}, 0
    hh = min(h, 9.0, 0.45 * np.sqrt(abs(_area(np.vstack(Ch)))))
    for i, c in enumerate(Ch):
        a, b = rho[i], rho[(i + 1) % n]
        q = _cut(c, a, b)
        if a:
            p, d = Ch[i - 1], _arc(Ch[i - 1])
            z = _even(_bez(np.array([np.interp(d[-1] - a, d, p[:, j]) for j in range(2)]), c[0], q[0]), hh)
            B.append(z[:-1]); k += len(z) - 1
        q = _even(q, hh)
        e[f"e{i}"] = np.arange(k, k + len(q)); k += len(q) - 1
        B.append(q[:-1])
    B = np.vstack(B)
    U, F = mesh_ring(B, hh)
    for i in e:
        e[i] = e[i] % len(B)
    V = _on(-U[:, 0] / R, U[:, 1], t, layer * THICK)
    nr = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    out = V[F].mean(1) * [1, 1, 0]
    F = np.where(((nr * out).sum(1) < 0)[:, None], F[:, ::-1], F)
    return coat.add(Panel(name, V, F, e | {"outline": np.r_[np.arange(len(B)), 0]}, kind="trim",
                          meta=dict(on=on or (f"front_{t}" if side == "f" else "back"), layer=layer)))


def _area(B):
    return 0.5 * np.sum(B[:, 0] * np.roll(B[:, 1], -1) - np.roll(B[:, 0], -1) * B[:, 1])


def line(coat, name, kind, P):
    if len(P) > 1:
        coat.lines.append(dict(name=name, kind=kind, P=np.asarray(P, float)))


def _stitch_outline(coat, name, d=(4.0,), closed=True):
    p = coat.panels[name]
    for i, dd in enumerate(d):
        Q = inset(p, "outline", dd, off=0.5, step=2.0)
        line(coat, f"{name}_stitch{i}", "stitch", np.vstack([Q, Q[:1]]) if closed else Q)
    line(coat, f"{name}_edge", "edge", p.V[p.edges["outline"]] + 0.3 * vertex_normals(p.V, p.F)[p.edges["outline"]])


def _snap(coat, name, p, n, r=7.0):
    a = _unit(np.cross(n, [0.3, 0.2, 1.0]))
    b = np.cross(n, a)
    u = np.linspace(0, 2 * np.pi, 25)[:, None]
    line(coat, name, "snap", p + 1.2 * n + r * (np.cos(u) * a + np.sin(u) * b))


def _window(coat, name, c, t, layer, h, side="f"):
    """zip pocket: a narrow facing panel, the zip down its middle and a stitch frame"""
    patch(coat, name, poly4(c), t, layer, h, rho=1.5, side=side)
    a = frame.front(c)
    long0 = np.linalg.norm(a[1] - a[0]) > np.linalg.norm(a[2] - a[1])
    m0, m1 = ((a[0] + a[3]) / 2, (a[1] + a[2]) / 2) if long0 else ((a[0] + a[1]) / 2, (a[2] + a[3]) / 2)
    L = np.linalg.norm(m1 - m0)
    u = np.linspace(7 / L, 1 - 7 / L, 60)[:, None]
    line(coat, name + "_zip", "zip", lay(m0 + u * (m1 - m0), t, layer * THICK + 1.0))
    _stitch_outline(coat, name, (2.5,))


def front_trims(coat, h):
    patch(coat, "d_panel", D_PANEL, "L", 1, h, rho=[6, 5, 4], squeeze=True)
    _stitch_outline(coat, "d_panel", (3.5, 8.0))
    patch(coat, "pocket", PATCH, "L", 2, h, rho=[2, 2, 9, 9], on="d_panel")
    _stitch_outline(coat, "pocket", (3.0, 7.0))
    patch(coat, "flap", FLAP, "L", 3, h, rho=[3, 6, 0, 6, 3], on="pocket")
    _stitch_outline(coat, "flap", (4.0,))
    q = frame.front([(474, 555)])
    _snap(coat, "flap_snap", lay(q, "L", 3 * THICK)[0], front_n(q[:, 0], q[:, 1], "L")[0])
    _window(coat, "zip_d", ZIP_D, "L", 2, h)
    _window(coat, "zip_chest", ZIP_CHEST, "L", 1, h)
    _window(coat, "zip_hand_R", ZIP_R, "R", 1, h)
    for t, c in (("L", WELT_L), ("R", WELT_R)):
        patch(coat, f"welt_{t}", poly4(c), t, 1, h, rho=1.5)
        _stitch_outline(coat, f"welt_{t}", (2.5,))
    # main zip: right half on the right front, left half just outside the lapel's free edge and the left front edge
    z = fair(frame.front(ZIP_MAIN_R), 6)
    line(coat, "main_zip_R", "zip", lay(z, "R", 1.0))
    for d, nm in ((-8.0, "a"), (9.0, "b")):                             # tape stitching either side
        T = _unit(np.gradient(z, axis=0))
        q = z + d * np.c_[-T[:, 1], T[:, 0]]
        P = lay(q, "R", 0.5)
        line(coat, f"main_zip_stitch_{nm}", "stitch", P)


def lapel_lines(coat):
    for t in "RL":
        p = coat.panels[f"front_{t}"]
        N = vertex_normals(p.V, p.F)
        le = ["lapel_edge", "lapel_notch"]
        line(coat, f"lapel_stitch_{t}", "stitch", inset(p, le, 5.0, side=-1))
        ids = np.r_[p.edges["lapel_edge"], p.edges["lapel_notch"][1:]]
        line(coat, f"lapel_edge_{t}", "edge", p.V[ids] - 0.3 * N[ids])
        tip = p.V[p.edges["lapel_notch"][0]]
        gorge, brk = p.V[p.edges["lapel_notch"][-1]], p.V[p.edges["lapel_edge"][0]]
        q = tip + 13 * _unit(_unit(gorge - tip) + _unit(brk - tip))
        c, n = closest(q[None], p.V[p.meta["lapel_from"]:], p.F[(p.F >= p.meta["lapel_from"]).all(1)] - p.meta["lapel_from"])
        _snap(coat, f"lapel_snap_{t}", c[0], -n[0])
    p = coat.panels["front_L"]
    E = body.resample(p.V[p.edges["lapel_edge"]], 160)
    N = -closest(E, p.V, p.F)[1]
    T = _unit(np.gradient(E, axis=0))
    o = np.cross(T, N)
    o *= np.sign((o @ np.array([-.3, 0, -1]))[:, None])                 # away from the lapel = down and out
    s = _arc(E)
    k = (s > 4) & (s < s[-1] - 14)
    line(coat, "main_zip_L", "zip", (E + 4.5 * o + 0.8 * N)[k])


def collar_lines(coat):
    p = coat.panels["collar"]
    N = vertex_normals(p.V, p.F)
    line(coat, "collar_stitch", "stitch", inset(p, ["end_L", "outer", "end_R"], 6.0, side=-1))
    ids = np.r_[p.edges["end_L"], p.edges["outer"][1:], p.edges["end_R"][1:]]
    line(coat, "collar_edge", "edge", p.V[ids] - 0.3 * N[ids])
    for t, i, a, b in (("L", p.edges["outer"][0], p.edges["end_L"][-5], p.edges["outer"][4]), ("R", p.edges["outer"][-1], p.edges["end_R"][4], p.edges["outer"][-5])):
        q = p.V[i] + 13 * _unit(_unit(p.V[a] - p.V[i]) + _unit(p.V[b] - p.V[i]))
        c, n = closest(q[None], p.V, p.F)
        _snap(coat, f"collar_snap_{t}", c[0], -n[0])


def shell_lines(coat, h):
    """topstitching along edges and seams (on the side of the seam where the photo shows it)"""
    P = coat.panels
    def st(panel, edge, d=6.0, **k):
        nm = edge if isinstance(edge, str) else edge[0]
        line(coat, f"{panel}_{nm}_stitch", "stitch", inset(P[panel], edge, d, **k))
    def ed(panel, edge, side=1):
        p = P[panel]
        i = p.edges[edge]
        line(coat, f"{panel}_{edge}_edge", "edge", p.V[i] + 0.3 * vertex_normals(p.V, p.F)[i])
    for t in "RL":
        st(f"front_{t}", ["hem", "edge"]); ed(f"front_{t}", "hem"); ed(f"front_{t}", "edge")
        st(f"side_{t}", "hem"); ed(f"side_{t}", "hem")
        st(f"skirt_{t}", "hem"); ed(f"skirt_{t}", "hem")
        st(f"front_{t}", "side", 4)
        st(f"back_side_{t}", "princess_u", 3); st(f"skirt_{t}", "princess_l", 3); ed(f"back_side_{t}", "princess_u"); ed(f"skirt_{t}", "princess_l")
        st("back_center", f"dart_{t}", 3); ed("back_center", f"dart_{t}")
        st(f"back_side_{t}", "armhole", 3); ed(f"back_side_{t}", "armhole"); ed(f"front_{t}", "armhole")
        top, up, lo = (P[f"sleeve_{k}_{t}"] for k in ("top", "upper", "lower"))
        st(top.name, "first", 3); ed(top.name, "first")
        st(up.name, "bottom", 4); ed(up.name, "bottom")
        st(top.name, "bottom"); st(lo.name, "bottom"); ed(top.name, "bottom"); ed(lo.name, "bottom")
        # cuff zip on the outer back seam, 122 mm up from the cuff (back photo py 645 -> 765), and its tape stitching
        i = top.edges["first"]
        Q = body.resample(top.V[i][::-1], 400)
        Q = Q[_arc(Q) < 122]
        line(coat, f"cuff_zip_{t}", "zip", Q + 1.0 * closest(Q, top.V, top.F)[1])
        for q, e, r in ((top, "first", 1), (lo, "last", 1)):
            L = inset(q, e, 7.0)
            line(coat, f"cuff_zip_stitch_{q.name}", "stitch", L[L[:, 2] < 182 + 126])
    st("yoke", ["yoke_oL", "yoke_iL"], 4); st("yoke", ["yoke_iR", "yoke_oR"], 4)
    for e in ("yoke_oL", "yoke_iL", "yoke_iR", "yoke_oR", "neck_R", "neck_L"):
        ed("yoke", e)
    st("yoke", ["neck_R", "neck_L"], 4)
    for t in "RL":
        st(f"skirt_{t}", ["waist_o", "waist_i"], 4); ed(f"skirt_{t}", "waist_o"); ed(f"skirt_{t}", "waist_i")
    # centre back: closed seam down to the vent, open below it; slanted bar tack at the vent top
    cb = P["skirt_R"]
    Q = body.resample(cb.V[cb.edges["cb"]], 300)
    n = closest(Q, cb.V, cb.F)[1]
    zv = frame.back([(388, 774)])[0, 1]
    line(coat, "cb_seam", "edge", (Q + 0.3 * n)[Q[:, 2] >= zv])
    line(coat, "vent", "edge", (Q + 0.6 * n)[Q[:, 2] <= zv])
    coat.meta["vent_top_z"] = round(float(zv), 1)
    for k, d in enumerate((0.0, 5.0)):
        a = np.linspace(0, 1, 20)[:, None] * np.array([[-30.0, -15.0]]) + [0, zv - d]
        line(coat, f"vent_tack{k}", "stitch" if k else "edge", lay(a, None, 0.6, "b"))
    for t, c in (("L", TAB_L), ("R", TAB_R)):
        # slide the tab on to this body's dart seam: same height, lower end at the seam's foot
        c = np.asarray(c, float)
        bc = P["back_center"]
        D = bc.V[bc.edges[f"dart_{t}"]]
        D = D[np.argsort(D[:, 2])]
        px = frame.back(c)
        sg = 1 if t == "R" else -1
        xs = np.interp(px[:, 1], D[:, 2], np.abs(D[:, 0]))
        w = np.array([1.0, 9.0, 10.5, 1.0])
        px = np.c_[sg * (xs - w), np.maximum(px[:, 1], 421.0)]
        patch(coat, f"dart_tab_{t}", poly4(frame.to_back_px(px[:, 0], px[:, 1])), None, 1, h, rho=1.0, side="b", on="back_center")
        _stitch_outline(coat, f"dart_tab_{t}", (2.5,))


def epaulette(coat, t, h, half=23.0, tip=17.0, fwd=11.0):
    """Strap along the shoulder ridge from the sleeve head to under the collar fall, pointed at the neck end. Its middle sits
    fwd mm in front of the ridge, as in the photo."""
    s = 1 if t == "R" else -1
    hh = min(h, 9.0)
    x1, x0 = 208.0, 88.0
    # flat outline: a along the ridge (0 at the sleeve), b across (+ = front)
    th = lambda x: np.arcsin(np.clip(x / body.A_TOP, 0, 1))
    X = np.linspace(x1, x0, 200)
    rd = body.surf(s * th(X), body.q_ridge(th(X)))
    a = _arc(rd)
    L = a[-1]
    rn = lambda p: np.array(p, float)
    C = [rn([(0, -half), (L - tip, -half * .86)]), rn([(L - tip, -half * .86), (L, 0)]), rn([(L, 0), (L - tip, half * .86)]),
         rn([(L - tip, half * .86), (0, half)]), rn([(0, half), (0, -half)])]
    C = [p[0] + np.linspace(0, 1, 80)[:, None] * (p[1] - p[0]) for p in C]
    U, F = mesh_ring(loop(C, [1.5, 6, 8, 6, 1.5], hh), hh)
    U[:, 1] += fwd
    # the sleeve end follows the armhole seam, 3 mm inside it
    zz = np.interp(np.abs(U[:, 1]), [0, 12, 24, 36], [816, 814, 809, 801])
    arm = np.where(U[:, 1] > 0, np.interp(-zz, [-816, -772], [212, 197]), np.interp(-zz, [-816, -770], [212, 202])) - 3.0
    U[:, 0] += np.maximum(x1 - arm, 0) * np.clip(1 - U[:, 0] / L, 0, 1)
    # across the ridge: walk down the front and back section curves by arc length
    Th = s * th(np.interp(U[:, 0], a, X))
    m = np.linspace(0, 1, 60) ** 2
    qr = body.q_ridge(Th)
    w = 90.0
    P = np.where((U[:, 1] >= 0)[:, None, None], body.surf(Th[:, None], qr[:, None] - w * m), body.surf(np.pi - Th[:, None], qr[:, None] - w * m))
    d = np.concatenate([np.zeros((len(U), 1)), np.cumsum(np.linalg.norm(np.diff(P, axis=1), axis=2), 1)], 1)
    i = np.array([np.searchsorted(r, v) for r, v in zip(d, np.abs(U[:, 1]))]).clip(1, 59)
    j = np.arange(len(U))
    f = (np.abs(U[:, 1]) - d[j, i - 1]) / (d[j, i] - d[j, i - 1])
    V = P[j, i - 1] * (1 - f)[:, None] + P[j, i] * f[:, None]
    if t == "L":
        V = np.where((U[:, 1] > 0)[:, None], body.lift_left(V), V)
    nr = vertex_normals(V, F)
    if (nr[:, 2]).sum() < 0:
        F, nr = F[:, ::-1], -nr
    u = np.clip(U[:, 0] / L, 0, 1)                                     # held at both ends, one shallow arch between
    V = V + (THICK + 3.5 * 4 * u * (1 - u))[:, None] * nr
    nb = len(boundary_ids(F))
    p = coat.add(Panel(f"epaulette_{t}", V, F, dict(outline=np.r_[np.arange(nb), 0]), kind="trim", meta=dict(on="shoulder", layer=1)))
    _stitch_outline(coat, p.name, (4.0,))
    return p


def boundary_ids(F):
    E = np.sort(np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1)
    u, c = np.unique(E, axis=0, return_counts=True)
    return np.unique(u[c == 1])


def add_trims(coat, h=12.0):
    """Adds lapels, collar, trim panels and surface lines to the coat from body.build(h). Changes coat in place, returns it."""
    for t in "RL":
        add_lapel(coat, t, h)
    add_collar(coat, h)
    front_trims(coat, h)
    for t in "RL":
        epaulette(coat, t, h)
    lapel_lines(coat)
    collar_lines(coat)
    shell_lines(coat, h)
    return coat
