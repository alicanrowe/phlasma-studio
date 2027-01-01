"""Product pictures of a Coat on the CPU, numpy only: black ground, no text, one fixed scale so a render and the photo line up.

  render(coat, az)        (H, W, 3) uint8; az 0 front, 90 wearer's right, 180 back
  compose(photo, img)     the photo beside the render, same scale, same hem line
  overlay(photo, coat)    the coat's outline, seams and lines drawn over the photo
  python3 -m phlasma.garment.formfirst.show coat.npz outdir 0 50 180

How: panels are welded at seams, refined once with curved (PN) midpoints, given 1.6 mm of thickness with a rounded edge, and
rasterised by spans at twice the size. About 40 light directions (a soft key, a fill, two rims, a top strip, a dome) each
have their own shadow map, so soft shadows and ambient occlusion come from the same sum. Seams are drawn as a lapped edge in
the normals. Lines (stitch, zip, snap) are small real meshes that go through the same depth test.
"""
import os
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from . import frame

THICK = 1.6                              # leather, mm
WIN = dict(u=345.0, z0=-39.0, z1=945.0)  # picture window in mm, centred on the coat
LEATHER, LINING, RIM, STITCH, METAL, TAPE = range(6)
#            albedo (linear)        F0    roughness  grain
MAT = {LEATHER: ((.0105, .0120, .0150), .045, .36, 1.0), LINING: ((.0123, .2307, .2086), .030, .45, 0.0),
       RIM: ((.0120, .0132, .0160), .050, .34, 0.3), STITCH: ((.030, .270, .235), .040, .50, 0.0),
       METAL: ((.060, .060, .058), .620, .30, 0.0), TAPE: ((.006, .0065, .0075), .030, .60, 0.0)}
WORKERS = min(4, os.cpu_count() or 1)


# ---- rasteriser ------------------------------------------------------------------------------------------------------------
def raster(X, F, W, H, chunk=3_000_000):
    """Span rasteriser. X (n, 3) = column, row, depth (bigger is nearer); pixel (r, c) is sampled at (c + .5, r + .5).
    Returns (triangle index or -1, depth or -inf), both (H, W). Shared edges neither gap nor overlap."""
    X, F = np.asarray(X, float), np.asarray(F)
    zb, tb = np.full(H * W, -np.inf, np.float32), np.full(H * W, -1, np.int32)
    T = X[F]; x, y, z = T[..., 0], T[..., 1], T[..., 2]
    D = (x[:, 1] - x[:, 0]) * (y[:, 2] - y[:, 0]) - (x[:, 2] - x[:, 0]) * (y[:, 1] - y[:, 0])
    r0 = np.maximum(np.ceil(y.min(1) - .5), 0).astype(np.int64); r1 = np.minimum(np.ceil(y.max(1) - .5), H).astype(np.int64)
    ok = np.nonzero((np.abs(D) > 1e-9) & (r1 > r0) & (x.max(1) > 0) & (x.min(1) < W))[0]
    if not len(ok): return tb.reshape(H, W), zb.reshape(H, W)
    gx = ((z[:, 1] - z[:, 0]) * (y[:, 2] - y[:, 0]) - (z[:, 2] - z[:, 0]) * (y[:, 1] - y[:, 0]))[ok] / D[ok]
    gy = ((z[:, 2] - z[:, 0]) * (x[:, 1] - x[:, 0]) - (z[:, 1] - z[:, 0]) * (x[:, 2] - x[:, 0]))[ok] / D[ok]
    n = (r1 - r0)[ok]; k = np.repeat(np.arange(len(ok)), n)
    row = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n) + r0[ok][k]; yc = row + .5
    lo, hi = np.full(len(k), np.inf), np.full(len(k), -np.inf)
    for a, b in ((0, 1), (1, 2), (2, 0)):
        xa, ya, xb, yb = x[ok, a], y[ok, a], x[ok, b], y[ok, b]
        s = ya > yb; xa, xb, ya, yb = np.where(s, xb, xa), np.where(s, xa, xb), np.where(s, yb, ya), np.where(s, ya, yb)
        with np.errstate(divide="ignore", invalid="ignore"): m = (xb - xa) / (yb - ya)
        hit = (yc > ya[k]) & (yc <= yb[k]); xi = np.where(hit, xa[k] + (yc - ya[k]) * np.where(np.isfinite(m), m, 0)[k], 0)
        lo = np.where(hit & (xi < lo), xi, lo); hi = np.where(hit & (xi > hi), xi, hi)
    good = np.isfinite(lo); lo, hi = np.where(good, lo, 0), np.where(good, hi, 0)
    c0, c1 = np.maximum(np.ceil(lo - .5), 0).astype(np.int64), np.minimum(np.ceil(hi - .5), W).astype(np.int64)
    m = np.maximum(c1 - c0, 0); keep = m > 0; k, row, yc, c0, m = k[keep], row[keep], yc[keep], c0[keep], m[keep]
    t = ok[k]; zs = z[t, 0] + gx[k] * (c0 + .5 - x[t, 0]) + gy[k] * (yc - y[t, 0]); start = row * W + c0
    cs = np.cumsum(m); i = 0
    while i < len(m):
        j = max(i + 1, int(np.searchsorted(cs, (cs[i - 1] if i else 0) + chunk, "right")))
        mm = m[i:j]; o = (np.arange(mm.sum()) - np.repeat(np.cumsum(mm) - mm, mm)).astype(np.int32)
        idx = np.repeat(start[i:j], mm) + o
        zz = np.repeat(zs[i:j].astype(np.float32), mm) + np.repeat(gx[k[i:j]].astype(np.float32), mm) * o.astype(np.float32)   # all float32, or the winner test fails
        np.maximum.at(zb, idx, zz)
        w = zz >= zb[idx]; tb[idx[w]] = np.repeat(t[i:j], mm)[w].astype(np.int32)
        i = j
    return tb.reshape(H, W), zb.reshape(H, W)


def bary(X, F, tid, pix, W):
    """barycentric weights (n, 3) of pixels (flat indices) in their triangles"""
    T = X[F[tid]]; px, py = pix % W + .5, pix // W + .5
    d1, d2 = T[:, 1, :2] - T[:, 0, :2], T[:, 2, :2] - T[:, 0, :2]
    D = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]; qx, qy = px - T[:, 0, 0], py - T[:, 0, 1]
    b = (qx * d2[:, 1] - d2[:, 0] * qy) / D; c = (d1[:, 0] * qy - qx * d1[:, 1]) / D
    return np.stack([1 - b - c, b, c], 1)


# ---- mesh ------------------------------------------------------------------------------------------------------------------
def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _face_normals(V, F):
    return np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])


def corner_normals(V, F, crease=50.0):
    """(m, 3, 3): area weighted normals, averaged only over the faces at a vertex within `crease` degrees of this face"""
    fn = _face_normals(V, F); u = _unit(fn); m = len(F)
    v = F.ravel(); f = np.repeat(np.arange(m), 3); o = np.argsort(v, kind="stable"); v, f = v[o], f[o]
    st = np.r_[0, np.nonzero(np.diff(v))[0] + 1, len(v)]; n = np.diff(st); nn = np.repeat(n, n); s0 = np.repeat(st[:-1], n)
    a = np.repeat(np.arange(len(v)), nn); b = np.arange(nn.sum()) - np.repeat(np.cumsum(nn) - nn, nn) + np.repeat(s0, nn)
    ok = np.einsum("ij,ij->i", u[f[a]], u[f[b]]) > np.cos(np.radians(crease)); a, g = a[ok], fn[f[b[ok]]]
    N = np.stack([np.bincount(a, g[:, k], len(v)) for k in range(3)], 1)
    out = np.empty((3 * m, 3)); out[o] = _unit(N)
    return out.reshape(m, 3, 3)


def weld(P, group=None, tol=0.02):
    q = np.round(P / tol).astype(np.int64)
    if group is not None: q = np.c_[q, group]
    _, i, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    return P[i], inv.ravel()


def refine(V, F, crease=50.0):
    """split every triangle in 4; new points sit on the cubic edge curve given by the end normals (PN triangle edges)"""
    N = corner_normals(V, F, crease); m = len(F); i, j = [0, 1, 2], [1, 2, 0]
    A, B = V[F[:, i]], V[F[:, j]]
    wa = ((B - A) * N[:, i]).sum(-1, keepdims=True); wb = ((A - B) * N[:, j]).sum(-1, keepdims=True)
    mid = ((A + B) / 2 - (wa * N[:, i] + wb * N[:, j]) / 8).reshape(-1, 3)
    e = np.sort(np.stack([F[:, i].ravel(), F[:, j].ravel()], 1), 1)
    _, inv = np.unique(e[:, 0].astype(np.int64) * len(V) + e[:, 1], return_inverse=True); inv = inv.ravel(); c = np.bincount(inv)
    M = np.stack([np.bincount(inv, mid[:, k]) / c for k in range(3)], 1)
    q = inv.reshape(m, 3) + len(V); a, b, d = F.T; ab, bd, da = q.T
    return np.vstack([V, M]), np.vstack([np.c_[a, ab, da], np.c_[ab, b, bd], np.c_[da, bd, d], np.c_[ab, bd, da]])


def _leather_back(p):
    """does the inside of this panel show leather (collar, lapel facing, trims) instead of the lining?"""
    if "inside" in p.meta: return p.meta["inside"] == "leather"
    return p.kind == "trim" or p.name.lower().startswith(("collar", "lapel", "facing", "flap", "belt", "epaul", "tab", "welt", "patch", "d_panel", "stand"))


def solid(coat, levels=1, crease=50.0):
    """Triangle soup of the coat with thickness: dict(P (m,3,3), N (m,3,3), mat (m,), V, F) ; V, F = the plain refined sheet."""
    Vs, Fs, grp, pid, k = [], [], [], [], 0
    for i, p in enumerate(coat.panels.values()):
        Vs.append(p.V); Fs.append(np.asarray(p.F) + k); grp.append(np.full(len(p.V), 0 if p.kind == "shell" else i + 1)); pid.append(np.full(len(p.F), i)); k += len(p.V)
    V, inv = weld(np.vstack(Vs).astype(float), np.concatenate(grp)); F = inv[np.vstack(Fs)]; pid = np.concatenate(pid)
    g = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2]); F, pid = F[g], pid[g]
    for _ in range(levels): V, F = refine(V, F, crease); pid = np.tile(pid, 4)
    N = corner_normals(V, F, crease); P = V[F]
    fn = _unit(_face_normals(V, F)); panels = list(coat.panels.values())
    back = np.array([_leather_back(p) for p in panels])[pid]
    front = np.array([p.name.lower().startswith("front") for p in panels])[pid]
    back |= front & (fn[:, 1] < -0.05)                       # a front turned over at the roll line shows its leather facing
    soup = [(P, N, np.full(len(F), LEATHER)), ((P - THICK * N)[:, ::-1], -N[:, ::-1], np.where(back, LEATHER, LINING))]
    # rounded edge along every free boundary
    i, j = [0, 1, 2], [1, 2, 0]; e = np.sort(np.stack([F[:, i].ravel(), F[:, j].ravel()], 1), 1); key = e[:, 0].astype(np.int64) * len(V) + e[:, 1]
    _, inv, c = np.unique(key, return_inverse=True, return_counts=True); free = np.nonzero(c[inv.ravel()] == 1)[0]
    f, s = free // 3, free % 3; a, b = F[f, s], F[f, (s + 1) % 3]; na, nb = N[f, s], N[f, (s + 1) % 3]
    o = _unit(np.cross(V[b] - V[a], fn[f])); O = np.zeros_like(V); np.add.at(O, a, o); np.add.at(O, b, o)
    oa, ob = (_unit(O[q] - (O[q] * n).sum(1, keepdims=True) * n) for q, n in ((a, na), (b, nb)))
    ph = np.linspace(0, np.pi, 6); R = THICK / 2
    ring = lambda q, n, d: [(V[q] - R * n + R * (np.cos(t) * n + .8 * np.sin(t) * d), np.cos(t) * n + np.sin(t) * d) for t in ph]
    A, B = ring(a, na, oa), ring(b, nb, ob)
    for u in range(5):
        (p0, n0), (p1, n1), (q0, m0), (q1, m1) = A[u], A[u + 1], B[u], B[u + 1]
        soup.append((np.stack([p0, p1, q0], 1), np.stack([n0, n1, m0], 1), np.full(len(f), RIM)))
        soup.append((np.stack([q0, p1, q1], 1), np.stack([m0, n1, m1], 1), np.full(len(f), RIM)))
    P, N, mat = (np.concatenate(x) for x in zip(*soup))
    k = 4.5                                                  # band along the free edge that gets a turned-edge roll in the normals
    roll = [(np.stack([V[a], V[b], V[b] - k * ob], 1), np.array([0, 0, k])), (np.stack([V[a], V[b] - k * ob, V[a] - k * oa], 1), np.array([0, k, k]))]
    roll = (np.concatenate([x for x, _ in roll]), np.concatenate([np.tile(u, (len(f), 1)) for _, u in roll]), np.tile(o, (2, 1)), np.tile(_unit(na + nb), (2, 1)))
    roll = tuple(np.concatenate([x, y]) for x, y in zip(roll, (roll[0] - THICK * roll[3][:, None], roll[1], roll[2], -roll[3])))   # and on the inside face
    return dict(P=P, N=N, mat=mat, V=V, F=F, roll=roll)


# ---- lines -----------------------------------------------------------------------------------------------------------------
def _resample(P, step):
    P = np.asarray(P, float); d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    if d[-1] < 1e-6: return P[:1]
    s = np.linspace(0, d[-1], max(2, int(round(d[-1] / step)) + 1))
    return np.stack([np.interp(s, d, P[:, k]) for k in range(3)], 1)


_RANK = [("yoke", 9), ("skirt", 8.5), ("back_center", 8), ("front", 7.5), ("back_side", 7), ("side", 6), ("sleeve_top", 5), ("sleeve_upper", 4)]


def _rank(n):
    return next((r for k, r in _RANK if n.startswith(k)), 3)


def seam_lines(coat, stitch=True, inset=3.2):
    """Lines implied by coat.seams when the coat does not carry its own: a lapped edge on every seam, and (stitch) a topstitch
    row on the upper piece, plus one along the finished free edges (hem, front edge, cuff)."""
    out = []
    vn = {}
    def normal(p):
        if p.name not in vn:
            n = np.zeros_like(p.V, float); f = _face_normals(p.V, p.F); [np.add.at(n, p.F[:, k], f) for k in range(3)]; vn[p.name] = _unit(n)
        return vn[p.name]
    def row(p, ids, name):
        P, n = p.V[ids], normal(p)[ids]; c = _inward(p, ids, n)
        Q = P + inset * c
        if len(Q) > 1: out.append(dict(name=name, kind="stitch", P=Q))
    for a, ea, b, eb, kind in coat.seams:
        if _rank(a) < _rank(b): a, ea, b, eb = b, eb, a, ea
        p = coat.panels[a]; ids = np.asarray(p.edges[ea]); n = normal(p)[ids]
        out.append(dict(name=f"seam:{a}.{ea}", kind="edge", P=p.V[ids], over=_inward(p, ids, n)))
        if stitch and a.rsplit("_", 1)[0] != b.rsplit("_", 1)[0]: row(p, ids, f"stitch:{a}.{ea}")
    if stitch:
        sewn = {(a, e.rstrip("~")) for s in coat.seams for a, e in ((s[0], s[1]), (s[2], s[3]))}
        for p in coat.panels.values():
            for e, ids in p.edges.items():
                if e in ("hem", "edge", "bottom") and (p.name, e) not in sewn: row(p, np.asarray(ids), f"stitch:{p.name}.{e}")
    return out


def _inward(p, ids, n):
    """unit vectors in the surface, square to the edge, pointing into the panel"""
    t = _unit(np.gradient(p.V[ids], axis=0)) if len(ids) > 1 else np.zeros((1, 3))
    c = _unit(np.cross(n, t)); cen = p.V[p.F].mean(1); _, i = cKDTree(cen).query(p.V[ids])
    s = np.sign(np.median(((cen[i] - p.V[ids]) * c).sum(1))) or 1.0
    return c * s


def _quads(a, b, c, d, n, mat):
    """two triangles per quad a-b-c-d (each (k, 3)); n (k, 3) or a 4-tuple of corner normals"""
    na, nb, nc, nd = n if isinstance(n, tuple) else (n,) * 4
    return [(np.stack([a, b, c], 1), np.stack([na, nb, nc], 1), np.full(len(a), mat)), (np.stack([a, c, d], 1), np.stack([na, nc, nd], 1), np.full(len(a), mat))]


def face_of(P, tree, VN):
    """Which face of the leather a line lies on. Returns (points moved on to that face, normals out of it). A turned lapel or a
    folded collar shows the inside face of its panel, and a line there sits on the other side of the sheet, 1.6 mm down."""
    i = tree.query(P, k=3)[1]; n = _unit(VN[i].mean(1)); off = ((P - tree.data[i[:, 0]]) * n).sum(1)
    if np.median(off) > -.15: return P, n
    return P - np.maximum(THICK + off, 0)[:, None] * n, -n


def line_meshes(lines, tree, VN):
    """stitches, zips and snaps as triangle soup. tree / VN: nearest sheet vertex -> surface normal."""
    S = []
    def strip(a, b, n, t, w, lift, mat):                     # half tube from a to b
        c = np.cross(n, t); up = n * (lift + w * .8); lo = n * lift
        return _quads(a + w * c + lo, b + w * c + lo, b + up, a + up, (c * .8 + n * .6, c * .8 + n * .6, n, n), mat) + \
            _quads(a + up, b + up, b - w * c + lo, a - w * c + lo, (n, n, n * .6 - c * .8, n * .6 - c * .8), mat)
    for l in lines:
        P = np.asarray(l["P"], float)
        P, n0 = face_of(_resample(P, 2.0) if len(P) > 1 else P, tree, VN); near = cKDTree(P)
        nrm = lambda Q: _unit(n0[near.query(Q, k=min(3, len(P)))[1]].reshape(len(Q), -1, 3).mean(1))
        if l["kind"] == "stitch" and len(P) > 1:
            Q = _resample(P, 3.6); t = _unit(np.diff(Q, axis=0)); m = (Q[1:] + Q[:-1]) / 2; n = nrm(m); n = _unit(n - (n * t).sum(1, keepdims=True) * t)
            S += strip(m - 1.3 * t, m + 1.3 * t, n, t, .5, .15, STITCH)
        elif l["kind"] == "zip" and len(P) > 1:
            Q = _resample(P, 1.65); t = _unit(np.diff(Q, axis=0)); m = (Q[1:] + Q[:-1]) / 2; n = nrm(m); n = _unit(ndi.uniform_filter1d(n, 9, axis=0, mode="nearest"))
            n = _unit(n - (n * t).sum(1, keepdims=True) * t); c = np.cross(n, t); a, b = Q[:-1], Q[1:]; w, h = 5.5, n * .25
            S += _quads(a + w * c + h, b + w * c + h, b - w * c + h, a - w * c + h, n, TAPE)
            sg = np.where(np.arange(len(m)) % 2 == 0, 1., -1.)[:, None]; m = m + sg * c * 1.25
            x, y, z0, z1 = c * 1.75, t * .62, n * .25, n * 1.5
            top = [m + x + y + z1, m - x + y + z1, m - x - y + z1, m + x - y + z1]; bot = [q - z1 + z0 for q in top]
            S += _quads(*top, tuple(_unit(n + .35 * q) for q in (x / 1.75 + y / .62, -x / 1.75 + y / .62, -x / 1.75 - y / .62, x / 1.75 - y / .62)), METAL)
            for q, r, d in ((0, 1, t), (1, 2, -c), (2, 3, -t), (3, 0, c)): S += _quads(top[q], top[r], bot[r], bot[q], d, METAL)
        elif l["kind"] == "snap":
            if len(P) >= 8 and np.ptp(P, axis=0).max() < 25: P = P.mean(0, keepdims=True)     # a drawn circle is one snap
            n = nrm(P); t = _unit(np.cross(n, np.where(np.abs(n[:, 2:]) < .9, [[0., 0, 1]], [[1., 0, 0]]))); c = np.cross(n, t)
            prof = np.array([(0, 1.7, 0), (4.6, 1.6, .05), (6.1, 1.3, .28), (7.1, .7, .85), (7.6, 0, 1.4)])   # radius, height, normal lean
            an = np.linspace(0, 2 * np.pi, 29)
            ringp = lambda r, h, k: [(P + r * (np.cos(x) * t + np.sin(x) * c) + h * n, np.cos(k) * n + np.sin(k) * (np.cos(x) * t + np.sin(x) * c)) for x in an]
            R = [ringp(*q) for q in prof]
            for A, B in zip(R[:-1], R[1:]):
                for i in range(28): S += _quads(A[i][0], B[i][0], B[i + 1][0], A[i + 1][0], (A[i][1], B[i][1], B[i + 1][1], A[i + 1][1]), METAL)
    return S


# ---- grain -------------------------------------------------------------------------------------------------------------------
_tile = None


def grain_tile(n=512, mm=96.0, seed=3):
    """periodic (n, n, 2) slope map: small irregular pebbles over a faint long wave"""
    global _tile
    if _tile is None:
        r = np.random.default_rng(seed); k = int(mm / 1.9); g = (np.mgrid[:k, :k].reshape(2, -1).T + r.random((k * k, 2)) * .95) / k
        pts = np.vstack([g + [i, j] for i in (-1, 0, 1) for j in (-1, 0, 1)]); pts = pts[np.all((pts > -.1) & (pts < 1.1), 1)]
        q = (np.mgrid[:n, :n].reshape(2, -1).T + .5) / n; d = cKDTree(pts).query(q, k=2)[0] * mm
        h = np.minimum((d[:, 1] - d[:, 0]) / .6, 1.0).reshape(n, n); h = ndi.gaussian_filter(h, 1.3, mode="wrap") * .11
        for s, a in ((9, .012),):
            w = ndi.gaussian_filter(r.standard_normal((n, n)), s, mode="wrap"); h += a * w / w.std()
        px = mm / n
        _tile = np.stack([(np.roll(h, -1, 1) - np.roll(h, 1, 1)) / (2 * px), (np.roll(h, -1, 0) - np.roll(h, 1, 0)) / (2 * px)], -1).astype(np.float32)
    return _tile, mm


def _grain(P, N, k):
    T, mm = grain_tile(); n = T.shape[0]; W = np.abs(N) ** 4; W /= W.sum(1, keepdims=True); G = np.zeros_like(N)
    for a, (i, j) in enumerate(((1, 2), (0, 2), (0, 1))):
        u, v = ((P[:, q] * (n / mm) + 7 * n).astype(np.int32) % n for q in (i, j)); s = T[v, u] * W[:, a:a + 1]
        G[:, i] -= s[:, 0]; G[:, j] -= s[:, 1]
    return _unit(N + k[:, None] * (G - (G * N).sum(1, keepdims=True) * N))


# ---- light -----------------------------------------------------------------------------------------------------------------
def light_rig():
    """[(direction in camera axes (right, up, to viewer), diffuse weight, specular weight)]"""
    L = []
    def patch(az, el, daz, delev, na, ne, d, s):             # az from the camera axis towards the right, el up
        for i in np.linspace(-1, 1, na) * (na > 1):
            for j in np.linspace(-1, 1, ne) * (ne > 1):
                a, e = np.radians(az + i * daz), np.radians(el + j * delev)
                L.append((np.array([np.sin(a) * np.cos(e), np.sin(e), np.cos(a) * np.cos(e)]), d / (na * ne), s / (na * ne)))
    patch(-38, 42, 20, 16, 3, 3, 2.4, 2.9)                    # key, high left
    patch(48, 18, 16, 22, 2, 3, .75, .75)                     # fill, right
    patch(-112, 12, 9, 38, 2, 4, 1.1, 2.3)                    # rim left
    patch(112, 12, 9, 38, 2, 4, 1.1, 2.3)                     # rim right
    patch(180, 68, 40, 0, 3, 1, .8, 1.2)                      # top strip
    for i in range(12):                                       # dome
        e = np.arcsin(-.35 + 1.3 * (i + .5) / 12); a = i * 2.39996
        L.append((np.array([np.sin(a) * np.cos(e), np.sin(e), np.cos(a) * np.cos(e)]), .05, .05))
    return L


class _Shadow:
    """depth map of the sheet from one direction, and how visible points are from there"""
    RES = 1.3

    def __init__(self, V, F, L):
        h = np.array([0., 0, 1]) if abs(L[2]) < .95 else np.array([1., 0, 0]); self.r = _unit(np.cross(h, L)); self.u = np.cross(L, self.r); self.L = L
        q = np.c_[V @ self.r, V @ self.u]; self.o = q.min(0) - 3; self.wh = np.ceil((q.max(0) + 3 - self.o) / self.RES).astype(int) + 2
        z = raster(np.c_[(q - self.o) / self.RES, V @ L], F, *self.wh)[1]
        self.z = np.where(np.isfinite(z), z, -1e6).astype(np.float32); self.near = ndi.maximum_filter(self.z, 15).ravel(); self.z = self.z.ravel()

    def visible(self, P, r1, r2):
        """One jittered tap. The jitter radius grows with the distance to the nearest possible blocker, so a shadow is sharp at
        the contact and soft further out; neighbouring pixels and the other lights average the noise. r1, r2 in 0..1."""
        W, H = self.wh; f = lambda ax, o: P @ ax.astype(np.float32) / self.RES - np.float32(o / self.RES)
        x, y = f(self.r, self.o[0]), f(self.u, self.o[1]); z = P @ self.L.astype(np.float32)
        at = lambda m, x, y: m[np.clip(y.astype(np.int32), 0, H - 1) * W + np.clip(x.astype(np.int32), 0, W - 1)]
        rad = (.6 + .08 * np.clip(at(self.near, x, y) - z, 0, 200)) / self.RES * np.sqrt(r1); a = r2 * np.float32(2 * np.pi)
        return np.clip(1 - (at(self.z, x + rad * np.cos(a), y + rad * np.sin(a)) - z - 1.0 - .25 * rad) / 3.0, 0, 1)


def camera(az, el=0.0):
    """rows: right, up, toward viewer"""
    a, e = np.radians(az), np.radians(el); r = np.array([-np.cos(a), np.sin(a), 0]); h = np.array([np.sin(a), np.cos(a), 0])
    d = h * np.cos(e) + np.array([0, 0, np.sin(e)])
    return np.array([r, np.cross(d, r), d])


def _project(P, cam, s, W):
    Q = P @ cam.T
    return np.stack([Q[..., 0] * s + W / 2, (WIN["z1"] - Q[..., 1]) * s, Q[..., 2]], -1)


def size(height):
    s = height / (WIN["z1"] - WIN["z0"])
    return s, int(round(2 * WIN["u"] * s)), height


class Scene:
    """Everything that does not depend on the camera; keep one to draw several views of the same coat."""
    def __init__(self, coat, levels=1, auto=True):
        self.S = solid(coat, levels); V, F = self.S["V"], self.S["F"]
        n = np.zeros_like(V); f = _face_normals(V, F); [np.add.at(n, F[:, k], f) for k in range(3)]; VN = _unit(n); tree = cKDTree(V)
        own = list(coat.lines); has = any(l["kind"] == "stitch" for l in own)
        self.lines = own + (seam_lines(coat, stitch=not has) if auto else [])
        bad = [l["name"] for l in self.lines if not np.isfinite(l["P"]).all()]
        if bad: raise ValueError(f"lines with non-finite points: {bad}")
        L = line_meshes(self.lines, tree, VN)
        if L: self.LP, self.LN, self.Lm = (np.concatenate(x) for x in zip(*L))
        else: self.LP, self.LN, self.Lm = np.zeros((0, 3, 3)), np.zeros((0, 3, 3)), np.zeros(0, int)
        # lapped-edge ribbons: 4 mm either side of every 'edge' line
        R = []
        for l in self.lines:
            if l["kind"] != "edge" or len(l["P"]) < 2: continue
            Q = _resample(l["P"], 4.0)
            if len(Q) < 2: continue
            Q, n = face_of(Q, tree, VN); t = _unit(np.gradient(Q, axis=0)); c = _unit(np.cross(n, t))
            if "over" in l:
                o = np.asarray(l["over"]); c = c * (np.sign(np.median((o[np.linspace(0, len(o) - 1, len(Q)).astype(int)] * c).sum(1))) or 1)
            a, b = Q - 4 * c, Q + 4 * c; u = np.full(len(Q) - 1, 4.0)
            R.append((np.stack([a[:-1], a[1:], b[1:]], 1), np.stack([-u, -u, u], 1), c[:-1], n[:-1]))
            R.append((np.stack([a[:-1], b[1:], b[:-1]], 1), np.stack([-u, u, u], 1), c[:-1], n[:-1]))
        R.append(self.S["roll"]); self.R = [np.concatenate(x) for x in zip(*R)]
        self.Rroll = np.arange(len(self.R[0])) >= len(self.R[0]) - len(self.S["roll"][0])
        self.shadow = {}

    def shadows(self, dirs):
        key = lambda L: tuple(np.round(L, 5)); need = [L for L in dirs if key(L) not in self.shadow]
        with ThreadPoolExecutor(WORKERS) as ex:
            for L, s in zip(need, ex.map(lambda L: _Shadow(self.S["V"], self.S["F"], L), need)): self.shadow[key(L)] = s
        return [self.shadow[key(L)] for L in dirs]


def render(coat, az=0.0, height=1200, ss=2, el=0.0, exposure=1.0, levels=1):
    """Picture of a Coat (or a prepared Scene) from azimuth az degrees."""
    sc = coat if isinstance(coat, Scene) else Scene(coat, levels)
    s, W, H = size(height * ss); cam = camera(az, el); S = sc.S
    P, N, mat = np.concatenate([S["P"], sc.LP]), np.concatenate([S["N"], sc.LN]), np.concatenate([S["mat"], sc.Lm])
    X = _project(P, cam, s, W)
    e1, e2 = X[:, 1, :2] - X[:, 0, :2], X[:, 2, :2] - X[:, 0, :2]
    face = np.nonzero((e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0] < 0) | (mat >= STITCH))[0]     # towards the viewer (rows run down)
    Xf = X[face].copy(); Xf[mat[face] >= STITCH, :, 2] += .8                                    # lines win against their own surface
    Xf = Xf.reshape(-1, 3); Ff = np.arange(len(Xf)).reshape(-1, 3)
    tid, zb = raster(Xf, Ff, W, H); pix = np.nonzero(tid.ravel() >= 0)[0]; t = tid.ravel()[pix]
    w = bary(Xf, Ff, t, pix, W)[..., None]; g = face[t]
    p = (P[g] * w).sum(1).astype(np.float32); n = _unit((N[g] * w).sum(1)).astype(np.float32); m = mat[g]; occ = np.ones(len(pix), np.float32)
    d = cam[2].astype(np.float32); flip = (n @ d < 0) & (m >= STITCH); n[flip] *= -1
    if len(sc.R[0]):                                                                          # seams as lapped edges, free edges as turned ones
        RP, RU, RC, RN = sc.R; keep = np.nonzero(RN @ cam[2] > .05)[0]
        if len(keep):
            XR = _project(RP[keep], cam, s, W).reshape(-1, 3); FR = np.arange(len(XR)).reshape(-1, 3); tr, zr = raster(XR, FR, W, H)
            q = np.nonzero((tr.ravel()[pix] >= 0) & (np.abs(zr.ravel()[pix] - zb.ravel()[pix]) < 4) & (m <= RIM) & (m != LINING))[0]
            r = tr.ravel()[pix[q]]; u = (RU[keep[r]] * bary(XR, FR, r, pix[q], W)).sum(1); c = RC[keep[r]]
            lap = np.exp(-((u - .9) / .8) ** 2) * .9 - np.exp(-((u + 1.5) / 1.1) ** 2) * .25         # u > 0 is the upper piece
            gap = .85 * np.exp(-((u + .15) / .55) ** 2)
            e = sc.Rroll[keep[r]]                                                               # free edge: rolls off outward, dips at the stitch row
            lap = np.where(e, -.75 * np.exp(-(u / 1.3) ** 2) + .28 * np.exp(-((u - 2.5) / .8) ** 2) - .2 * np.exp(-((u - 3.9) / .7) ** 2), lap); gap = np.where(e, 0, gap)
            n[q] = _unit(n[q] - c * lap[:, None]); occ[q] *= 1 - gap
    M = {k: np.array([MAT[i][k] for i in range(6)], np.float32) for k in range(4)}
    alb, f0, a2, gr = M[0][m], M[1][m], M[2][m] ** 4, M[3][m]
    base = p + n * 2.0; n = _grain(p, n, gr * .9).astype(np.float32)
    nv = np.clip(n @ d, .05, 1); rig = light_rig(); dirs = [(l @ cam) for l, _, _ in rig]; maps = sc.shadows(dirs)
    r1, r2 = np.random.default_rng(1).random((2, len(pix)), np.float32)
    def one(i):
        out = np.zeros((len(pix), 2), np.float32); L = dirs[i].astype(np.float32); kd, ks = rig[i][1:]
        nl = n @ L; q = np.nonzero(nl > 0)[0]; nl = nl[q]; v = maps[i].visible(base[q], (r1[q] + np.float32(i * .618034)) % 1, (r2[q] + np.float32(i * .754878)) % 1) * nl
        h = _unit(L + d).astype(np.float32); nh = np.clip(n[q] @ h, 0, 1); lh = float(max(L @ h, .08)); A = a2[q]
        D = A / (np.pi * (nh * nh * (A - 1) + 1) ** 2); ra = np.sqrt(np.sqrt(A)); k = ra * ra / 2
        G = .25 / ((nl * (1 - k) + k) * (nv[q] * (1 - k) + k)); Fr = f0[q] + (1 - f0[q]) * (1 - lh) ** 5 * (1 - ra) 
        out[q, 0] = v * kd / np.pi; out[q, 1] = np.minimum(D * G, 12) * Fr * v * ks
        return out
    acc = np.zeros((len(pix), 2), np.float32)
    with ThreadPoolExecutor(WORKERS) as ex:
        for o in ex.map(one, range(len(rig))): acc += o
    acc[:, 0] += np.where(m == LINING, .25, .0)                                                  # light bouncing about inside the coat
    tint = np.array([[.93, 1.0, 1.05]] * 4 + [[1.02, .98, .90], [1, 1, 1]], np.float32)[m]
    col = (alb * acc[:, :1] + acc[:, 1:] * tint) * occ[:, None] * np.float32(1.15 * exposure)
    img = np.zeros((H * W, 3), np.float32); img[pix] = tone(col)
    img = img.reshape(H, W, 3).reshape(H // ss, ss, W // ss, ss, 3).mean((1, 3)) if W % ss == 0 else _shrink(img.reshape(H, W, 3), ss)
    return to_srgb(img)


def _shrink(a, ss):
    return a[:a.shape[0] // ss * ss, :a.shape[1] // ss * ss].reshape(a.shape[0] // ss, ss, a.shape[1] // ss, ss, 3).mean((1, 3))


def tone(c):
    return c * (1 + c / 1.6) / (1 + c)                      # straight in the darks, rolls off in the highlights


def to_srgb(c):
    c = np.clip(c, 0, 1); return (255 * np.where(c <= .0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - .055) + .5).astype(np.uint8)


# ---- next to the photo -----------------------------------------------------------------------------------------------------
def photo_window(photo, view="front", height=1200):
    """the photo resampled to exactly the render's window and scale"""
    from . import photo as ph
    a = ph.load(photo) if isinstance(photo, str) else np.asarray(photo)
    s, W, H = size(height); u = (np.arange(W) + .5 - W / 2) / s; z = WIN["z1"] - (np.arange(H) + .5) / s
    q = ph.uz_to_px(u, np.zeros(W), view)[:, 0]; r = ph.uz_to_px(np.zeros(H), z, view)[:, 1]
    R, C = np.meshgrid(r, q, indexing="ij"); a = a[..., :3].astype(float)
    return np.stack([np.clip(ndi.map_coordinates(a[..., k], [R, C], order=3, mode="nearest"), 0, 255) for k in range(3)], -1).astype(np.uint8)


def compose(photo, img, view=None, gap=0):
    """photo | render at one scale. photo: 'front', 'back', a path or an array (then give view)."""
    v = view or (photo if photo in ("front", "back") else "front") if isinstance(photo, str) else view or "front"
    a = photo_window(photo, v, img.shape[0])
    return np.hstack([a, np.zeros((len(a), gap, 3), np.uint8), img])


def overlay(photo, coat, view=None, height=1200):
    """the photo, lightened, with the coat's outline (red), seams (blue), stitches (green), zips and snaps (orange); hidden parts left out"""
    from . import photo as ph
    v = view or (photo if isinstance(photo, str) and photo in ("front", "back") else "front")
    img = photo_window(photo, v, height).astype(float) / 255; img = img ** .6; s, W, H = size(height)
    cam = camera(0 if v == "front" else 180); Vs, Fs, k = [], [], 0
    for p in coat.panels.values(): Vs.append(p.V); Fs.append(np.asarray(p.F) + k); k += len(p.V)
    zb = raster(_project(np.vstack(Vs), cam, s, W), np.vstack(Fs), W, H)[1]; zs = ndi.maximum_filter(np.where(np.isfinite(zb), zb, -1e6), 1)
    cov = np.zeros((H, W)); 
    def draw(X, rgb, wd):
        o = np.zeros((H, W)); i, j = np.floor(X[:, 1]).astype(int), np.floor(X[:, 0]).astype(int); q = (i >= 0) & (i < H) & (j >= 0) & (j < W); o[i[q], j[q]] = 1
        o = np.clip(ndi.gaussian_filter(o, wd) * wd * 3.2, 0, 1)[..., None]; img[:] = img * (1 - o) + np.array(rgb) * o
    has = any(l["kind"] == "stitch" for l in coat.lines)
    for l in seam_lines(coat, stitch=False) + list(coat.lines):
        X = _project(_resample(l["P"], .4), cam, s, W) if len(l["P"]) > 1 else _project(np.asarray(l["P"], float), cam, s, W)
        i, j = np.clip(X[:, 1].astype(int), 0, H - 1), np.clip(X[:, 0].astype(int), 0, W - 1); X = X[X[:, 2] > zs[i, j] - 3]
        if len(X): draw(X, dict(edge=(.1, .45, 1), stitch=(0, .8, .5), zip=(1, .6, .1), snap=(1, .6, .1))[l["kind"]], .7 if l["kind"] != "snap" else 2)
    m = np.isfinite(zb)
    for c in ph.contours(ndi.gaussian_filter(np.where(m, 0., 1.), .7), .5):
        if len(c) > 30: draw(np.c_[c[:, 1] + .5, c[:, 0] + .5, np.zeros(len(c))], (1, .05, .15), .9)
    return (255 * np.clip(img, 0, 1)).astype(np.uint8)


def save(path, img):
    from PIL import Image
    Image.fromarray(img).save(path)


if __name__ == "__main__":
    import sys
    from .coat import Coat
    c = Coat.load(sys.argv[1]); os.makedirs(sys.argv[2], exist_ok=True); sc = Scene(c)
    for a in map(float, sys.argv[3:] or ["0", "50", "180"]): save(os.path.join(sys.argv[2], f"az{a:.0f}.png"), render(sc, a))
