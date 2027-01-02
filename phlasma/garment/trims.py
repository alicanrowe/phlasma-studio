"""Garment hardware as geometry: metal zips, snaps, topstitching, welted pocket mouths.

Every part is laid out in the flat pattern and carried onto the hide by
  surf(piece, uv (n,2) pattern metres) -> (P (n,3) on the outer leather face, N (n,3) outward unit normals)
so a line that is straight in the pattern only bends where the hide itself bends (nothing is smoothed here: a fold or
bulge under a zip stays visible in the zip). Soft parts (tape, lips, lanyard, thread) conform point by point; metal
parts are rigid and sit on a frame taken from the mapped pattern tangent. All functions return core/render.py items.

Dimensions. YKK's Fastening Catalogue (JIS S 3015 classes, "Strength Standards",
https://ykkamericas.com/wp-content/uploads/2021/10/FasteningCatalogue_update20220120.pdf) defines chain width as the
width of the engaged elements and lists 8MGM under 8.5-12 mm, 7MG under 7.0-8.5, 5RG under 5.5-7.0. Retail chain is
sold as about 8 mm (No. 8) and 10 mm (No. 10) across the closed teeth (zippershipper.com). None of those pages gives a
tooth pitch; about 3.5 mm between teeth of one row for No. 8 (rows staggered by half of that) and 2.7 mm for No. 5 were
measured on a product photo. Chain thickness, slider and pull sizes are estimates, not catalogue values.
"""
import numpy as np

STEEL, HIDE, TAPE, GREEN = (0.60, 0.57, 0.50), (0.012, 0.013, 0.014), (0.010, 0.010, 0.012), (0.01, 0.10, 0.075)
ZIP = {5: (0.0060, 0.0027), 8: (0.0085, 0.0035), 10: (0.0100, 0.0038)}  # size: (chain width, pitch per row); 10's pitch extrapolated


# ---- pattern-space helpers ----------------------------------------------------------------------------------------
def _unit(a):
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-12)


def _clean(path):
    P = np.asarray(path, float)
    return P[np.r_[True, np.linalg.norm(np.diff(P, axis=0), axis=1) > 1e-7]]


def _at(path, s):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    return np.c_[np.interp(s, d, path[:, 0]), np.interp(s, d, path[:, 1])]


def _length(path):
    return float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum())


def _offset(path, d, closed=False):
    """True parallel of a polyline at signed distance d (left of travel positive), mitred at corners. Segments the
    offset turns backwards (inside of a tight curve) are dropped, so rows never loop or merge."""
    P = _clean(path)
    if closed and np.linalg.norm(P[0] - P[-1]) < 1e-7:
        P = P[:-1]
    A, B = (P, np.roll(P, -1, 0)) if closed else (P[:-1], P[1:])
    T = _unit(B - A)
    n = np.c_[-T[:, 1], T[:, 0]]
    A, B = A + n * d, B + n * d
    while True:
        m, pts = len(T), []
        for i in range(m if closed else m - 1):
            j = (i + 1) % m
            c = T[i, 0] * T[j, 1] - T[i, 1] * T[j, 0]
            w = A[j] - A[i]
            k = (w[0] * T[j, 1] - w[1] * T[j, 0]) / c if abs(c) > 1e-6 else (w @ T[i])
            pts.append(A[i] + T[i] * k)
        pts = np.array(pts).reshape(-1, 2)
        Q = np.vstack([pts[-1:], pts]) if closed else np.vstack([A[:1], pts, B[-1:]])
        bad = ((Q[1:] - Q[:-1]) * T).sum(1) < -1e-9
        if not bad.any() or m <= 3:
            return Q
        keep = np.ones(m, bool)
        keep[np.argmin(((Q[1:] - Q[:-1]) * T).sum(1))] = False
        A, B, T = A[keep], B[keep], T[keep]


def _runs(path, corner=25.0, closed=False):
    """Split at real corners (a sewing machine puts a needle hole there), leaving finely sampled curves whole."""
    P = _clean(path)
    T = _unit(np.diff(P, axis=0))
    cut = np.flatnonzero((T[1:] * T[:-1]).sum(1) < np.cos(np.radians(corner))) + 1
    if closed and len(cut):
        P, cut = np.vstack([P[cut[0]:-1], P[:cut[0] + 1]]), np.r_[cut[1:] - cut[0], len(P) - 1]
        cut = cut[cut < len(P) - 1]
    e = np.r_[0, cut, len(P) - 1].astype(int)
    return [P[a:b + 1] for a, b in zip(e[:-1], e[1:]) if b > a]


class _Chart:
    """Coordinates along a path: s = pattern metres along it, t = left of travel, h = height off the leather."""

    def __init__(self, surf, piece, path):
        self.surf, self.piece, self.path = surf, int(piece), _clean(path)
        self.L = _length(self.path)
        s = np.linspace(0, self.L, max(3, int(self.L / 0.001) + 1))
        P = self(s, 0 * s, 0 * s)
        self._s, self._l = s, np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
        self.l = float(self._l[-1])  # length on the hide: metal teeth keep their pitch whatever the leather stretched

    def s_of(self, l):
        return np.interp(l, self._l, self._s)

    def tan2(self, s, w=0.002):
        a, b = np.clip(s - w, 0, self.L), np.clip(s + w, 0, self.L)
        return _unit(_at(self.path, b) - _at(self.path, a))

    def uv(self, s, t):
        T = self.tan2(s)
        return _at(self.path, s) + np.c_[-T[:, 1], T[:, 0]] * np.asarray(t, float)[:, None]

    def __call__(self, s, t, h):
        sh = np.shape(s)
        s, t, h = (np.asarray(a, float).ravel() for a in np.broadcast_arrays(s, t, h))
        P, N = self.surf(self.piece, self.uv(s, t))
        return (np.asarray(P) + np.asarray(N) * h[:, None]).reshape(*sh, 3)

    def frames(self, s, w=0.002):
        """(C, R) at s: R columns are (left, along, out); left-handed where the pattern maps mirrored."""
        s = np.atleast_1d(np.asarray(s, float))
        uv, T2 = self.uv(s, 0 * s), self.tan2(s)
        C, N = self.surf(self.piece, uv)
        a, b = np.clip(s - w, 0, self.L), np.clip(s + w, 0, self.L)
        T = self(b, 0 * b, 0 * b) - self(a, 0 * a, 0 * a)
        N = _unit(np.asarray(N, float))
        T = _unit(T - N * (T * N).sum(1)[:, None])
        S = np.cross(T, N)
        Pl, _ = self.surf(self.piece, uv + np.c_[-T2[:, 1], T2[:, 0]] * 0.001)
        S *= np.where(((Pl - C) * S).sum(1) < 0, -1.0, 1.0)[:, None]
        return np.asarray(C, float), np.stack([S, T, N], axis=2)


# ---- mesh helpers: every mesh is (V, F) with triangles -----------------------------------------------------------
def _join(parts):
    V, F, o = [], [], 0
    for v, f in parts:
        V.append(v)
        F.append(np.asarray(f) + o)
        o += len(v)
    return np.vstack(V), np.vstack(F)


def _put(vf, C, R):
    """Copies of a rigid local part at frames (C (k,3), R (k,3,3)), as one mesh."""
    V, F = vf
    W = np.einsum("kij,vj->kvi", R, V) + C[:, None]
    FF = np.repeat(F[None], len(C), 0)
    flip = np.linalg.det(R) < 0
    FF[flip] = FF[flip][..., ::-1]
    return W.reshape(-1, 3), (FF + (np.arange(len(C)) * len(V))[:, None, None]).reshape(-1, 3)


def _grid(n, m, wrap=False):
    i, j = np.meshgrid(np.arange(n - 1), np.arange(m if wrap else m - 1), indexing="ij")
    a, b = i * m + j, i * m + (j + 1) % m
    return np.stack([np.stack([a, b, b + m], -1), np.stack([a, b + m, a + m], -1)], -2).reshape(-1, 3)


def _slab(top, bot):
    """Closed sheet between two (n,m,3) grids: tape, lips, strap."""
    n, m = top.shape[:2]
    loop = np.concatenate([top, bot[:, ::-1]], axis=1)
    V, F = loop.reshape(-1, 3), _grid(n, 2 * m, wrap=True)
    j = np.arange(m - 1)
    cap = np.vstack([np.c_[j, j + 1, 2 * m - 2 - j], np.c_[j, 2 * m - 2 - j, 2 * m - 1 - j]])
    return V, np.vstack([F, cap[:, ::-1], cap + (n - 1) * 2 * m])


def _plate(out, z0, z1, bevel):
    """Bevelled prism over an outline that its centroid can see all of (counter-clockwise (n,2))."""
    c = out.mean(0)
    ins = _offset(out, bevel, closed=True)[1:]
    ins = ins if len(ins) == len(out) else c + (out - c) * 0.94
    ins = np.roll(ins, np.argmin(np.linalg.norm(ins - out[0], axis=1)) * -1, 0)
    n = len(out)
    V = np.vstack([np.c_[out, np.full(n, z0)], np.c_[out, np.full(n, z1 - bevel)], np.c_[ins, np.full(n, z1)],
                   [[*c, z0]], [[*c, z1]]])
    i, k = np.arange(n), (np.arange(n) + 1) % n
    return V, np.vstack([_grid(3, n, wrap=True), np.c_[k, i, 0 * i + 3 * n], np.c_[i + 2 * n, k + 2 * n, 0 * i + 3 * n + 1]])


def _rrect(w, l, r, n=48):
    """Rounded rectangle sampled by angle, so two of them (plate and its hole) match point for point."""
    a = np.linspace(0, 2 * np.pi, n, endpoint=False) + np.pi / n
    d, r = np.c_[np.cos(a), np.sin(a)], min(r, w / 2, l / 2)
    k = np.minimum(w / 2 / np.maximum(abs(d[:, 0]), 1e-9), l / 2 / np.maximum(abs(d[:, 1]), 1e-9))
    c = np.array([w / 2 - r, l / 2 - r])
    P = d * k[:, None]
    for i in np.flatnonzero((abs(P) > c).all(1)):
        q = abs(d[i]) @ c
        P[i] = d[i] * (q + np.sqrt(max(q * q - c @ c + r * r, 0)))
    return P


def _link(w, l, hw, hl, r, t, b, y=0.0, taper=0.0):
    """Flat metal link with one slot and bevelled edges, long axis y; taper widens it toward +y."""
    rings = [(w, l, r, -t / 2), (w, l, r, t / 2 - b), (w - 2 * b, l - 2 * b, r - b, t / 2),
             (hw + 2 * b, hl + 2 * b, r / 3 + b, t / 2), (hw, hl, r / 3, t / 2 - b), (hw, hl, r / 3, -t / 2)]
    V = [np.c_[_rrect(a, c, max(q, 1e-5)), np.full(48, z)] for a, c, q, z in rings]
    V = np.vstack(V + V[:1])
    V[:, 0] *= 1 + taper * V[:, 1] / l
    V[:, 1] += y
    return V, _grid(len(rings) + 1, 48, wrap=True)


def _bar(P, A, B, w, t):
    """Rectangular bar swept along P; A is its width direction, B its thickness direction."""
    P, A, B = (np.asarray(x, float) for x in (P, A, B))
    w, t = (np.broadcast_to(x, len(P))[:, None, None] for x in (w, t))
    x = np.array([-.5, -.36, .36, .5])[None, :, None]
    top = P[:, None] + A[:, None] * x * w + B[:, None] * t * np.array([.2, .5, .5, .2])[None, :, None]
    return _slab(top, P[:, None] + A[:, None] * x * w - B[:, None] * t * np.array([.2, .5, .5, .2])[None, :, None])


def _item(name, vf, mat, color, smooth):
    return {"name": name, "V": vf[0], "F": vf[1], "mat": mat, "color": color, "smooth": smooth, "frame": False}


# ---- zip ----------------------------------------------------------------------------------------------------------
def _tooth(w, p):
    """One element of the left row: legs clamped over the tape cord outside, interlocking head just past the centre."""
    a, b = 0.28 * p, 0.235 * p  # half lengths along the chain: leg, head (two heads share one pitch)
    x = np.array([-0.10, -0.04, 0.12, 0.20, 0.46, 0.50]) * w
    y = np.array([0.6 * b, b, b, a, a, 0.7 * a])
    return _plate(np.r_[np.c_[x, -y], np.c_[x, y][::-1]], 0.0002, 0.30 * w, 0.055 * w)


def _slider(k):
    """Slider body in chain coordinates (x left, y toward the open mouth, z out), k = chain width / 8.5 mm: shield-shaped
    wings over and under the chain, side flanges, divider, and the arched bridge the pull hangs on."""
    y = np.array([-7.0, -6.2, -3.0, 0.5, 3.5, 5.6, 6.8]) * k * 1e-3
    x = np.array([4.0, 4.9, 5.0, 5.3, 6.4, 6.5, 5.2]) * k * 1e-3
    out = np.r_[np.c_[x, y], [[0, 5.7e-3 * k]], np.c_[-x, y][::-1]]
    zb, zt = 2.75e-3 * k, 4.0e-3 * k
    parts = [_plate(out, zb, zt, 0.35e-3 * k), _plate(out * 0.97, 0.05e-3, 0.45e-3, 0.1e-3)]
    for s in (1, -1):
        P = np.c_[s * (x[1:-1] - 0.5e-3 * k), y[1:-1], np.full(5, (zb + 0.9e-3) / 2)]
        parts.append(_bar(P, np.tile([1., 0, 0], (5, 1)), np.tile([0, 0, 1.], (5, 1)), 0.9e-3 * k, zb - 0.5e-3))
    parts.append(_plate(_rrect(1.8e-3 * k, 3e-3 * k, 0.8e-3 * k, 16) + [0, 4.6e-3 * k], 0.3e-3, zb + 1e-4, 1e-4))
    a = np.linspace(0, np.pi, 15)
    P = np.c_[0 * a, 4.6e-3 * k * np.cos(a) - 0.3e-3 * k, zt - 0.3e-3 + 3.1e-3 * k * np.sin(a) ** 0.7]
    T = _unit(np.gradient(P, axis=0))
    parts.append(_bar(P, np.tile([1., 0, 0], (15, 1)), np.cross(T, [1., 0, 0]), 3.0e-3 * k, 1.2e-3 * k))
    return _join(parts)


def _lanyard(chart, s0, down, y0, zb, tails, length, width, t=0.0014, over=(0.0, 0.0)):
    """Leather strap looped through the pull's end slot: a pinched loop over the end bar, then one or two tails that
    lie on the coat. `down` = pull direction (3D unit, in the surface), y0 = bar distance from the slider, zb = its height.
    over = (half width, height) of the teeth, which the tails ride over and then drop off."""
    uv0 = chart.uv(np.array([s0]), np.zeros(1))
    Q, N0 = chart.surf(chart.piece, np.vstack([uv0, uv0 + [1e-3, 0], uv0 + [0, 1e-3]]))
    C, n = np.asarray(Q[0]), _unit(np.asarray(N0[0], float))
    J = np.c_[Q[1] - C, Q[2] - C] / 1e-3
    side = np.cross(n, down)
    Ji = np.linalg.pinv(J)

    def lay(y, x, h):  # a point y down and x across from the slider, h off the hide
        D = np.multiply.outer(y, down) + np.multiply.outer(x, side)
        P, N = chart.surf(chart.piece, (uv0 + D.reshape(-1, 3) @ Ji.T))
        P, N, D = np.array(P, float), np.array(N, float), D.reshape(-1, 3)
        r = np.linalg.norm(D, axis=1)
        off = ~np.isfinite(P).all(1) | (np.linalg.norm(P - C - D, axis=1) > 0.35 * r + 1e-3)
        if off.any():  # the strap hangs past the edge of its piece: straight on in the slider's own plane
            P, N = C + D, np.tile(n, (len(D), 1))
        return (P + N * h.ravel()[:, None]).reshape(*y.shape, 3)

    A, AB = chart.path[:-1], np.diff(chart.path, axis=0)

    def teeth(y, x):  # how high the teeth stand under a point of the strap, eased off over 4 mm beside the chain
        q = uv0 + (np.multiply.outer(y, down) + np.multiply.outer(x, side)).reshape(-1, 3) @ Ji.T
        k = np.clip(((q[:, None] - A) * AB).sum(-1) / (AB ** 2).sum(-1), 0, 1)
        e = np.linalg.norm(q[:, None] - A - k[..., None] * AB, axis=-1).min(1)
        e = np.clip((e - over[0]) / 0.004, 0, 1)
        return (over[1] * (1 - e * e * (3 - 2 * e))).reshape(y.shape)

    x = np.array([-.5, -.42, 0, .42, .5]) if not over[1] else np.array([-.5, -.42, -.25, -.1, .1, .25, .42, .5])
    edge = np.where(abs(x) > 0.45, 0.55, 1.0)
    rho, pin, parts = 0.0009 + t / 2, 0.55 * width, []
    a = np.linspace(np.pi / 2, 3 * np.pi / 2, 9)[:, None]
    for_h = lambda r: (y0 + r * np.cos(a) + 0 * x, pin * x + 0 * a, zb + r * np.sin(a) + 0 * x)
    parts.append(_slab(lay(*for_h(rho + t / 2)), lay(*for_h(rho - t / 2))))
    for i in range(tails):
        L, ang = (length, np.radians(13)) if i == 0 else (0.86 * length, np.radians(-9))
        d = np.linspace(0, 1, 26)[:, None]
        e = np.clip(d * L / 0.012, 0, 1)
        w = pin + (width - pin) * e * e * (3 - 2 * e)
        D = d * L * (1 + 0.16 * (2 * x) * (1 if i == 0 else -1) * d ** 3)  # slanted cut
        lo = 0.0003 + (t + 0.0003 if i == 0 and tails > 1 else 0) * (1 - np.clip((d * L - 0.5 * L) / (0.3 * L), 0, 1))
        h0 = (zb + rho if i == 0 else zb - rho) - t / 2
        q = np.clip(d * L / 0.022, 0, 1)
        yy, xx = y0 + D * np.cos(ang), D * np.sin(ang) * q + w * x
        lo = lo + teeth(yy, xx)
        h = h0 + (lo - h0) * q * q * (3 - 2 * q) + 0.0006 * np.sin(5 * d + i) ** 2 * e  # soft strap, not a ruler
        parts.append(_slab(lay(yy, xx, h + t * edge), lay(yy, xx, h + 0 * x)))
    return _join(parts)


def zip_items(surf, piece, uv_path, color=STEEL, tape_color=TAPE, pull="start", tape_w=None, exposed=True, size=8,
              rows="both", bottom=None, lanyard=None, lanyard_color=HIDE, down=(0.0, 0.0, -1.0), lift=0.0, name="zip"):
    """Metal zip along a pattern path. size 5 | 8 | 10. pull: the end where the slider sits ("none": no slider, no stops
    there). exposed=False draws only slider, pull and lanyard (teeth closed in under leather, as the hand pockets).
    rows "left" | "right" (of travel): one open side, tape and teeth of that stringer only, for a zip run above its slider.
    tape_w: full tape width showing. bottom: "box" (separating) | "bar" | "none". lanyard: number of strap tails."""
    ch = _Chart(surf, piece, uv_path)
    w, p = ZIP[size]
    k = w / 0.0085
    tape_w = tape_w or 1.9 * w
    bottom = bottom or ("box" if size >= 8 and rows == "both" else "bar")
    lanyard = (2 if size >= 8 else 1) if lanyard is None else lanyard
    sides = {"both": (1, -1), "left": (1,), "right": (-1,)}[rows]
    rev = pull == "end"  # work in hide length from the slider's end
    at = lambda l: ch.s_of(ch.l - l if rev else l)
    l0 = 0.0035 * k if pull != "none" else 0.0005
    l1 = ch.l - {"box": 0.0155 * k, "bar": 0.0035 * k, "none": 0.0005}[bottom]
    items, metal = [], []
    if exposed:
        ns, parts = max(4, int(ch.L / 0.0006)), []
        for sg in sides:  # woven tape, cord beaded along the toothed edge, plain weave as 0.1 mm relief
            t = np.linspace(0.0002 if rows == "both" else -0.0002, tape_w / 2, max(8, int(tape_w / 2 / 0.0006)))
            s, t = np.meshgrid(np.linspace(0, ch.L, ns), t, indexing="ij")
            i, j = np.indices(s.shape)
            h = 0.0007 + lift + 0.0001 * ((i + j) % 2) + 0.0006 * np.exp(-((t - 0.40 * w) / (0.07 * w)) ** 2)
            h[:, -1] = 0.0003 + lift
            parts.append(_slab(ch(s, sg * t, h), ch(s, sg * t, 0 * h - 0.0002)))
        items.append(_item(f"{name}_tape", _join(parts), "clay", tape_color, True))
        M, at3, tooth = [], [], _tooth(w, p)
        for sg in sides:
            l = np.arange(l0 + (p / 2 if sg < 0 else 0), l1, p)
            C, R = ch.frames(at(l))
            R = R * np.array([sg, 1.0, 1.0])
            C = C + R[:, :, 2] * (0.0004 + lift)
            M.append(_put(tooth, C, R))
            at3.append(C)
        it = _item(f"{name}_teeth", _join(M), "metal", color, False)
        it["rows"] = at3  # tooth seats per row, for checks; the renderer ignores it
        items.append(it)
        bk = lambda x0, x1, l, a: _plate(_rrect(x1 - x0, l, 0.12 * (x1 - x0), 48) + [(x0 + x1) / 2, 0], 0.0002, a, 0.0004 * k)

        def add(part, l):
            C, R = ch.frames(at(np.array([l])))
            metal.append(_put(part, C + R[:, :, 2] * (0.0004 + lift), R))
        if pull != "none":
            for sg in sides:
                add(bk(*sorted((sg * 0.08 * w, sg * 0.5 * w)), 0.0028 * k, 0.34 * w), 0.0016 * k)
        if bottom == "box":  # insert pin and retaining pin running down into the box
            for x0, x1 in ((0.10 * w, 0.44 * w), (-0.44 * w, -0.10 * w)):
                add(bk(x0, x1, 0.0085 * k, 0.28 * w), ch.l - 0.0110 * k)
            add(bk(-0.60 * w, 0.60 * w, 0.0085 * k, 0.42 * w), ch.l - 0.0044 * k)
        elif bottom == "bar":
            add(bk(-0.5 * w if rows != "left" else 0, 0.5 * w if rows != "right" else 0, 0.0028 * k, 0.36 * w), ch.l - 0.0016 * k)
    if pull != "none":
        ls = min((0.0035 + 0.0070) * k, ch.l / 2)
        s0 = float(at(ls))
        C, R = ch.frames([s0], w=0.005)
        R0 = R[0] * np.array([1.0, 1.0 if rev else -1.0, 1.0])  # mouth points off the closed chain
        C0 = C[0] + R0[:, 2] * lift
        metal.append(_put(_slider(k), C0[None], R0[None]))
        n = R0[:, 2]
        dn = np.asarray(down, float) - n * (np.asarray(down, float) @ n)
        dn = _unit(dn) if np.linalg.norm(dn) > 0.05 else -R0[:, 1]
        # the pull rides on the bridge crown and leans down onto the coat
        z0, yb, zb = 6.3e-3 * k, 17.5e-3 * k, 2.6e-3 + (0.30 * w + 0.0003 if exposed else 0)
        hang = C0 + R0[:, 1] * (-3.2e-3 * k if R0[:, 1] @ dn < 0.5 else 2.6e-3 * k)
        ax = _unit(dn * yb - n * (z0 - zb))
        Rp = np.c_[_unit(np.cross(ax, n)), ax, _unit(n - ax * (n @ ax))]
        up = _link(6.6e-3 * k, 12.5e-3 * k, 3.5e-3 * k, 8.2e-3 * k, 2.2e-3 * k, 1.5e-3 * k, 0.3e-3 * k, y=4.2e-3 * k, taper=0.18)
        lo = _link(8.4e-3 * k, 7.0e-3 * k, 5.0e-3 * k, 3.4e-3 * k, 1.6e-3 * k, 1.5e-3 * k, 0.3e-3 * k, y=12.6e-3 * k)
        metal.append(_put(_join([up, lo]), (hang + n * z0)[None], Rp[None]))
        if lanyard:
            y0 = float((hang - C0) @ dn) + 15.2e-3 * k
            zl = z0 - (z0 - zb) * 15.2e-3 * k / yb + lift
            items.append(_item(f"{name}_lanyard", _lanyard(ch, s0, dn, y0, zl, lanyard, 0.046 * max(k, 0.85), 0.0078 * max(k, 0.85),
                                                               over=(w / 2, 0.30 * w + 0.0006) if exposed else (0.0, 0.0)),
                               "leather", lanyard_color, True))
    if metal:
        items.append(_item(f"{name}_slider", _join(metal), "metal", color, False))
    return items


# ---- snaps ----------------------------------------------------------------------------------------------------------
def snap_items(surf, piece, uv_points, r=0.0062, color=STEEL, name="snap"):
    """Domed snap caps with a rolled rim. Each sits on the plane of the hide under its own rim, skirt sunk to the lowest
    point there, so no daylight shows on a curved chest."""
    Q = np.atleast_2d(np.asarray(uv_points, float))
    a = np.linspace(0, 2 * np.pi, 40, endpoint=False)
    e = np.linspace(-0.5 * np.pi, np.pi, 9)
    parts = []
    for q in Q:
        ring, _ = surf(int(piece), q + r * np.c_[np.cos(a), np.sin(a)])
        c, N = surf(int(piece), q[None])
        n = _unit(np.asarray(N[0], float))
        z = (ring - c[0]) @ n
        d = np.linspace(0, 1, 9)[1:]
        prof = np.r_[np.c_[0.80 * r * d, 0.0011 + 0.17 * r * (1 - d ** 2)], [[0.835 * r, 0.0007]],
                     np.c_[0.92 * r + 0.08 * r * np.cos(e), 0.0008 + 0.08 * r * np.sin(e)][::-1],
                     [[0.95 * r, min(0.0, z.min() - z.mean()) - 0.0004]]]
        x = _unit(np.cross(n, [1.0, 0, 0] if abs(n[0]) < 0.8 else [0, 1.0, 0]))
        y = np.cross(n, x)
        V = prof[:, :1, None] * (np.cos(a)[:, None] * x + np.sin(a)[:, None] * y) + prof[:, 1, None, None] * n
        V = np.vstack([V.reshape(-1, 3), n * (0.0011 + 0.17 * r)]) + c[0] + n * z.mean()
        i = np.arange(40)
        parts.append((V, np.vstack([_grid(len(prof), 40, wrap=True)[:, ::-1], np.c_[i, (i + 1) % 40, 0 * i + len(V) - 1]])))
    return [_item(name, _join(parts), "metal", color, True)]


# ---- topstitch ------------------------------------------------------------------------------------------------------
def stitch_items(surf, piece, uv_path, rows=(0.003,), pitch=0.0035, color=GREEN, r=0.00032, name="topstitch"):
    """Topstitching, one mesh for all rows. rows: signed distances from the path (left of travel positive), each a true
    parallel in the pattern. pitch is hole to hole; about 3 mm of thread shows and both ends dive into the leather.
    Stitches are fitted whole between corners, so every corner gets a needle hole. A path ending where it began is closed."""
    path = _clean(uv_path)
    closed = len(path) > 3 and np.linalg.norm(path[0] - path[-1]) < 1e-6
    u = np.array([0.03, 0.14, 0.5, 0.86, 0.97])
    h = np.array([-1.3, 0.35, 0.75, 0.35, -1.3]) * r
    rad = np.array([0.7, 1.0, 1.0, 1.0, 0.7]) * r
    b = np.linspace(0, 2 * np.pi, 7)[:-1]
    uv, row = [], []
    for ri, d in enumerate(rows):
        for run in _runs(_offset(path, d, closed), closed=closed):
            L = _length(run)
            n = max(1, int(round(L / pitch)))
            uv.append(_at(run, ((np.arange(n)[:, None] + u) * L / n).ravel()))
            row += [ri] * n
    if not uv:
        return []
    P, N = surf(int(piece), np.vstack(uv))
    P, N = np.reshape(P, (-1, 5, 3)), _unit(np.reshape(N, (-1, 5, 3)))
    T = _unit(np.repeat(P[:, -1:] - P[:, :1], 5, 1))
    S = _unit(np.cross(T, N))
    C = P + N * h[:, None]
    V = C[:, :, None] + rad[:, None, None] * (np.cos(b)[:, None] * S[:, :, None] + np.sin(b)[:, None] * N[:, :, None])
    F = np.vstack([_grid(5, 6, wrap=True), [[0, i + 1, i] for i in range(1, 5)], [[24, 24 + i, 25 + i] for i in range(1, 5)]])
    k = len(P)
    it = _item(name, (V.reshape(-1, 3), (F + np.arange(k)[:, None, None] * 30).reshape(-1, 3)), "clay", color, True)
    it["mid"], it["row"] = C[:, 2], np.array(row)
    return [it]


# ---- rolled and bound edges -------------------------------------------------------------------------------------------
def bead_items(surf, piece, outline, run, width=0.0045, height=0.0008, bound=False, thick=0.0013, color=HIDE, name="bead"):
    """A finished leather edge along `run` (pattern points on the piece's closed `outline`, m): the hide turned over a cord, or
    with bound=True a strip wrapped round to the inside. `width` across the face, standing `height` proud of it."""
    import shapely
    run = _clean(run)
    L = _length(run)
    if L < 3 * width:
        return []
    c = _runs(run)  # corners stay vertices, 2 mm between the rest
    E = np.vstack([_at(r, np.linspace(0, _length(r), max(2, int(_length(r) / 0.002) + 1)))[(k > 0):] for k, r in enumerate(c)])
    poly = shapely.Polygon(outline).buffer(0)

    def inset(t):  # nearest point of the inset outline, so the strip closes up into a corner and never crosses itself
        q = poly.buffer(-t, join_style="mitre")
        q = max(q.geoms, key=lambda g: g.area) if q.geom_type == "MultiPolygon" else q
        pt = shapely.points(E)
        return shapely.get_coordinates(shapely.line_interpolate_point(q.exterior, shapely.line_locate_point(q.exterior, pt)))
    over = 0.35 * height  # how far the roll stands out past the cut edge
    x = np.r_[1.0, 0.94, 0.84, 0.68, 0.5, 0.33, 0.18]  # across the face, as a share of width
    top = height * (1 - np.abs(2 * x - 1) ** 2 * np.where(x > 0.5, 1, 0.45))  # a round back, so it catches the light in a line
    rows = []
    for a, h in zip(x, top):
        P, N = surf(int(piece), inset(max(a * width, 2e-4)))
        rows.append(P + N * (h - 1e-4 * (a == 1.0)))
    Pe, Ne = surf(int(piece), inset(2e-4))
    Pi, _ = surf(int(piece), inset(0.002))
    o = Pe - Pi
    o = _unit(o - (o * Ne).sum(1, keepdims=True) * Ne)
    low = -thick - (height if bound else -1e-4)  # a bound edge is as proud inside; a turned one sits on the hide below
    hi = top[-1]
    mid, half = (hi + low) / 2, (hi - low) / 2
    for f in np.linspace(np.pi / 2, -np.pi / 2, 9):
        rows.append(Pe + o * (over + 2e-4) * np.cos(f) + Ne * (mid + half * np.sin(f)))
    if bound:
        for a in (0.5, 0.9, 1.0):
            P, N = surf(int(piece), inset(a * width))
            rows.append(P + N * (low if a < 1 else -thick))
    V = np.stack(rows, 1)
    n, m = V.shape[:2]
    F = _grid(n, m)
    f = V.reshape(-1, 3)[F]
    nn = np.cross(f[:, 1] - f[:, 0], f[:, 2] - f[:, 0])
    face = (np.arange(n * m) % m)[F].max(1) < len(x)  # the strip on the face decides which way is out
    if (nn[face] * np.repeat(Ne, m, 0)[F[face][:, 0]]).sum() < 0:
        F = F[:, ::-1]
    it = _item(name, (V.reshape(-1, 3), F), "leather", color, True)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(E, axis=0), axis=1))]
    w = np.r_[0, np.cumsum(np.linalg.norm(np.diff(V[n // 2], axis=0), axis=1))]
    it["uv"] = np.stack(np.broadcast_arrays(s[:, None], w[None]), -1).reshape(-1, 2) * 0.5  # grain follows the strip, pulled half flat over the roll
    return [it]


# ---- welted pocket mouth --------------------------------------------------------------------------------------------
def welt_items(surf, piece, uv_path, width=0.012, gap=0.0014, color=HIDE, stitch=GREEN, zip_pull=None, metal=STEEL, size=5,
               name="welt", **zip_kw):
    """Hand-pocket opening: two rolled leather lips meeting over a dark slot, closed at both ends, sewn round in one
    rectangle 2 mm outside. zip_pull "start" | "end" adds the slider, pull and strap of the zip hidden between the lips."""
    ch = _Chart(surf, piece, uv_path)
    s1 = np.r_[np.linspace(0, 0.003, 6), np.linspace(0.003, ch.L - 0.003, max(4, int(ch.L / 0.002)))[1:-1],
               np.linspace(ch.L - 0.003, ch.L, 6)]
    x = np.linspace(0, 1, 11)
    s, x = np.meshgrid(s1, x, indexing="ij")
    end = np.clip(np.minimum(s, ch.L - s) / 0.003, 0, 1)
    g = gap / 2 * np.sqrt(end)  # lips close at the tacks
    lipw = width / 2 - g
    h = 0.0019 * np.clip(1 - (2 * np.abs(x - 0.38) / 1.24) ** 2.6, 0, 1) * np.sqrt(0.25 + 0.75 * end)  # roll, feathered outside
    h[:, 0] = 0.0002
    h[:, -1] = 0.0
    lips = _join([_slab(ch(s, sg * (g + lipw * x), h), ch(s, sg * (g + lipw * x), 0 * h - 0.0004)) for sg in (1, -1)])
    items = [_item(f"{name}_lips", lips, "leather", color, True)]
    sl, t = np.meshgrid(s1, np.linspace(-gap, gap, 3), indexing="ij")
    items.append(_item(f"{name}_slot", _slab(ch(sl, t, 0 * t + 0.00015), ch(sl, t, 0 * t - 0.0003)), "clay", (0.001,) * 3, True))
    if stitch is not None:
        m = width / 2 + 0.002
        A, B = ch.uv(np.array([0.0]), np.zeros(1))[0], ch.uv(np.array([ch.L]), np.zeros(1))[0]
        ta, tb = ch.tan2(np.array([0.0]))[0], ch.tan2(np.array([ch.L]))[0]
        P = np.vstack([A - ta * 0.002, ch.path, B + tb * 0.002])
        box = np.vstack([_offset(P, m), _offset(P, -m)[::-1]])
        items += stitch_items(surf, piece, np.vstack([box, box[:1]]), rows=(0.0,), color=stitch, name=f"{name}_topstitch")
    if zip_pull:
        items += zip_items(surf, piece, uv_path, metal, pull=zip_pull, exposed=False, size=size, name=f"{name}_zip", **zip_kw)
    return items
