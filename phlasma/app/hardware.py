"""Bought and standard hardware, as plain meshes made with numpy: threads, hex bolts, rails, motors, bearings. (vertices, faces, normals), mm, no CAD kernel, so a
preview can draw them while a slider moves. Nothing here is checked by a run or written to a file; assembly.py says which parts are which.

Where the sizes come from
  ISO thread: ISO 68-1 basic profile (crest P/8, root P/4, depth 0.5413 P). Trapezoidal thread: ISO 2901 (30 degrees, depth P/2, flats 0.366 P).
  Hex heads ISO 4017, nuts ISO 4032, washers ISO 7089, cap screws ISO 4762.
  Rails and blocks: HIWIN MG catalogue (read from lineairegeleiding.nl, 2023/09/Hiwin_MG.pdf: "Dimensions of the block" and the MGNR rail table), MGN09, 12 and 15.
  Motors: NEMA 17 and 23 mounting faces (pilot 22 and 38.1 mm); frame and body length are the ones the run used (cad/materials.py).
Everything else (a handle's ball ends, a swivel pad, a bearing's balls, a hub) has no size in the run: drawn in proportion to the part it sits on."""
import functools
import math

import numpy as np

# name: H, H1, W, L1, L of the block; WR, HR, D, h, P, E of its rail
RAIL = {"MGN9C": (10, 2.0, 20, 18.9, 28.9, 9, 6.5, 6.0, 3.5, 20, 7.5), "MGN9H": (10, 2.0, 20, 29.9, 39.9, 9, 6.5, 6.0, 3.5, 20, 7.5),
        "MGN12C": (13, 3.0, 27, 21.7, 34.7, 12, 8.0, 6.0, 4.5, 25, 10), "MGN12H": (13, 3.0, 27, 32.4, 45.4, 12, 8.0, 6.0, 4.5, 25, 10),
        "MGN15C": (16, 4.0, 32, 26.7, 42.1, 15, 10.0, 6.0, 4.5, 40, 15), "MGN15H": (16, 4.0, 32, 43.4, 58.8, 15, 10.0, 6.0, 4.5, 40, 15)}
# thread size: across flats, head height, nut height, washer outside, washer thickness
HEX = {5: (8, 3.5, 4.7, 10, 1.0), 6: (10, 4.0, 5.2, 12, 1.6), 8: (13, 5.3, 6.8, 16, 1.6), 10: (16, 6.4, 8.4, 20, 2.0), 12: (18, 7.5, 10.8, 24, 2.5), 16: (24, 10.0, 14.8, 30, 3.0)}


def hexes(d):
    return HEX.get(int(d) if d == int(d) else -1, (1.6 * d, 0.67 * d, 0.87 * d, 2.0 * d, 0.2 * d))


# ---- putting meshes together
def join(*ms):
    k, V, F, N = 0, [], [], []
    for v, f, n in ms:
        V.append(v)
        F.append(f + k)
        N.append(n)
        k += len(v)
    return np.concatenate(V), np.concatenate(F), np.concatenate(N)


def move(m, x=0.0, y=0.0, z=0.0, rot=None):
    v, f, n = m
    if rot is not None:
        R = np.asarray(rot, float).T
        v, n = v @ R, n @ R
    return v + (x, y, z), f, n


def volume(m):
    v, f, _ = m
    t = v[f]
    return float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6)


def _face(v, f, n):
    """triangles wound to agree with their normals, empty ones dropped"""
    a, b, c = (v[f[:, i]] for i in range(3))
    g = np.cross(b - a, c - a)
    keep = np.einsum("ij,ij->i", g, g) > 1e-16
    f, g = f[keep], g[keep]
    back = np.einsum("ij,ij->i", g, n[f].sum(1)) < 0
    f[back] = f[back][:, ::-1]
    return v, f, n


def _grid(nr, nc, k=0):
    i, j = np.meshgrid(np.arange(nr - 1), np.arange(nc - 1), indexing="ij")
    p = (i * nc + j).ravel() + k
    return np.concatenate([np.c_[p, p + 1, p + nc + 1], np.c_[p, p + nc + 1, p + nc]])


def flat(loops, normal, place):
    """a flat face with holes: loops of 2D points (first the outside), and how a 2D point sits in space"""
    import manifold3d
    L = []
    for i, p in enumerate(loops):
        p = np.asarray(p, float)
        q = np.roll(p, -1, 0)
        ccw = (p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]).sum() > 0
        L.append(p if ccw == (i == 0) else p[::-1])
    f = np.asarray(manifold3d.triangulate(L), int).reshape(-1, 3)
    p = np.concatenate(L)
    v = place(p)
    return _face(v, f, np.tile(np.asarray(normal, float), (len(v), 1)))


# ---- round things
def lathe(prof, n=64, a0=0.0, a1=2 * math.pi, closed=False, crease=0.6):
    """a profile of (r, z), the solid on its left, turned about Z. Less than a full turn gets its two cut faces."""
    P = np.asarray(prof, float)
    if closed:
        P = np.r_[P, P[:1]]
    keep = np.r_[True, np.linalg.norm(np.diff(P, axis=0), axis=1) > 1e-9]
    P = P[keep]
    D = np.diff(P, axis=0)
    N = np.c_[D[:, 1], -D[:, 0]] / np.linalg.norm(D, axis=1)[:, None]
    s, e = N.copy(), N.copy()
    for i in range(len(N)):
        j = i + 1 if i + 1 < len(N) else (0 if closed else None)
        if j is not None and N[i] @ N[j] > math.cos(crease):
            m = (N[i] + N[j]) / np.linalg.norm(N[i] + N[j])
            e[i], s[j] = m, m
    whole = a1 - a0 > 2 * math.pi - 1e-9
    a = np.linspace(a0, a1, (n if whole else max(3, round(n * (a1 - a0) / 2 / math.pi))) + 1)
    c, w = np.cos(a), np.sin(a)
    out = []
    for i in range(len(N)):
        v = np.concatenate([np.c_[r * c, r * w, np.full(len(a), z)] for r, z in (P[i], P[i + 1])])
        q = np.concatenate([np.c_[x * c, x * w, np.full(len(a), y)] for x, y in (s[i], e[i])])
        out.append(_face(v, _grid(2, len(a)), q))
    if not whole:
        loop = P[:-1] if np.allclose(P[0], P[-1]) else P
        for t, sgn in ((a0, 1), (a1, -1)):
            out.append(flat([loop], (sgn * math.sin(t), -sgn * math.cos(t), 0), lambda p, t=t: np.c_[p[:, 0] * math.cos(t), p[:, 0] * math.sin(t), p[:, 1]]))
    return join(*out)


def rod(r, z0, z1, c=0.0, n=64, **kw):
    """a bar with broken edges"""
    return lathe([(0, z0), (r - c, z0), (r, z0 + c), (r, z1 - c), (r - c, z1), (0, z1)], n, **kw)


def pipe(ri, ro, z0, z1, c=0.0, n=64, **kw):
    return lathe([(ri, z0), (ro - c, z0), (ro, z0 + c), (ro, z1 - c), (ro - c, z1), (ri, z1)], n, closed=True, **kw)


def ball(r, x=0.0, y=0.0, z=0.0, n=20):
    t = np.linspace(-math.pi / 2, math.pi / 2, n // 2 + 1)
    return move(lathe(np.c_[np.maximum(0, r * np.cos(t)), r * np.sin(t)], n), x, y, z)


def torus(R, rr, rz, z, n=72, **kw):
    t = np.linspace(0, 2 * math.pi, 17)[:-1]
    return lathe(np.c_[R + rr * np.cos(t), z + rz * np.sin(t)], n, closed=True, crease=1.0, **kw)


# ---- flat-sided things
def polygon(outline, h, hole=None, c=0.0, z=0.0):
    """a convex outline (counter-clockwise, the origin inside it) pulled up by h; `hole` is a radius or another outline with as many sides; `c` breaks the outer edges"""
    P = np.asarray(outline, float)
    E = np.roll(P, -1, 0) - P
    n = np.c_[E[:, 1], -E[:, 0]] / np.linalg.norm(E, axis=1)[:, None]

    def inset(k):
        d = (P * n).sum(1) - k                                     # each side as n.x = d, moved in by k
        m, e = np.roll(n, 1, 0), np.roll(d, 1)
        det = m[:, 0] * n[:, 1] - m[:, 1] * n[:, 0]
        return np.c_[(e * n[:, 1] - m[:, 1] * d) / det, (m[:, 0] * d - e * n[:, 0]) / det]
    rows = [(inset(c), 0.0), (P, c), (P, h - c), (inset(c), h)] if c else [(P, 0.0), (P, h)]
    out = []
    for (A, z0), (B, z1) in zip(rows, rows[1:]):
        k = len(A)
        a, b, a1, b1 = np.c_[A, np.full(k, z + z0)], np.c_[B, np.full(k, z + z1)], np.c_[np.roll(A, -1, 0), np.full(k, z + z0)], np.c_[np.roll(B, -1, 0), np.full(k, z + z1)]
        g = np.cross(a1 - a + (b1 - b), b - a + (b1 - a1))
        g = np.tile(g / np.linalg.norm(g, axis=1)[:, None], (4, 1))
        i = np.arange(k)
        out.append(_face(np.concatenate([a, a1, b, b1]), np.concatenate([np.c_[i, i + k, i + 3 * k], np.c_[i, i + 3 * k, i + 2 * k]]), g))
    inner = []
    if hole is not None:
        if np.isscalar(hole):
            a = np.linspace(0, 2 * math.pi, 33)[:-1]
            H = hole * np.c_[np.cos(a), np.sin(a)]
            out.append(lathe([(hole, z + h), (hole, z)], 32))
        else:
            H = np.asarray(hole, float)
            w = polygon(H, h, z=z)
            k = len(H) * 4                                       # only its sides, turned inside out
            out.append((w[0][:k], w[1][(w[1] < k).all(1)][:, ::-1], -w[2][:k]))
        inner = [H]
    for (A, z0), nz in ((rows[0], -1.0), (rows[-1], 1.0)):
        out.append(flat([A, *inner], (0, 0, nz), lambda p, z0=z0: np.c_[p, np.full(len(p), z + z0)]))
    return join(*out)


def box(x0, x1, y0, y1, z0, z1, c=0.0):
    w, d = (x1 - x0) / 2, (y1 - y0) / 2
    return move(polygon([(-w, -d), (w, -d), (w, d), (-w, d)], z1 - z0, c=c), (x0 + x1) / 2, (y0 + y1) / 2, z0)


def hexagon(flats):
    a = math.pi / 6 + np.arange(6) * math.pi / 3
    return flats / math.sqrt(3) * np.c_[np.cos(a), np.sin(a)]


def bar(section, length, skip=()):
    """a cross-section of (y, z) points, counter-clockwise, running along X from 0; `skip`: sides to leave open"""
    P = np.asarray(section, float)
    Q = np.roll(P, -1, 0)
    out = []
    for i, (p, q) in enumerate(zip(P, Q)):
        if i in skip:
            continue
        n = np.array([0, q[1] - p[1], p[0] - q[0]])
        v = np.array([[0, *p], [0, *q], [length, *p], [length, *q]], float)
        out.append(_face(v, np.array([[0, 1, 3], [0, 3, 2]]), np.tile(n / np.linalg.norm(n), (4, 1))))
    for x, s in ((0.0, -1.0), (length, 1.0)):
        out.append(flat([P], (s, 0, 0), lambda p, x=x: np.c_[np.full(len(p), x), p]))
    return join(*out)


# ---- threads
def thread(d, pitch, length, form="iso", starts=1, n=24):
    """an outside thread from z = 0 to `length`, right-handed, its crest at d, both ends broken to the root"""
    P, R = float(pitch), d / 2.0
    root, flank, crest, deep = (0.25, 0.3125, 0.125, 0.5413 * P) if form == "iso" else (0.366, 0.134, 0.366, 0.5 * P)
    u = np.array([0, root, root + flank, root + flank + crest, 1.0]) * P
    r = np.array([R - deep, R - deep, R, R, R - deep])
    turns = np.arange(-starts, math.ceil(length / P) + 1) * P
    s = np.concatenate([np.stack([u[:-1], u[1:]], 1) + k for k in turns])                       # both ends of every strip
    q = np.tile(np.stack([r[:-1], r[1:]], 1), (len(turns), 1))
    g = np.c_[s[:, 1] - s[:, 0], q[:, 0] - q[:, 1]]
    g /= np.linalg.norm(g, axis=1)[:, None]
    live = (s[:, 1] + starts * P > 0) & (s[:, 0] < length)
    s, q, g = s[live], q[live], g[live]
    a = np.linspace(0, 2 * math.pi, n + 1)
    z = np.clip(s[:, :, None] + starts * P * a / (2 * math.pi), 0, length)                       # strip, end, angle
    rr = np.minimum(q[:, :, None], R - deep + np.minimum(z, length - z))
    V = np.stack([rr * np.cos(a), rr * np.sin(a), z], -1).reshape(-1, 3)
    N = np.broadcast_to(np.stack([g[:, 0, None] * np.cos(a), g[:, 0, None] * np.sin(a), np.broadcast_to(g[:, 1, None], (len(g), n + 1))], -1)[:, None], (len(g), 2, n + 1, 3)).reshape(-1, 3)
    k = np.arange(len(s))[:, None] * 2 * (n + 1)
    F = (_grid(2, n + 1)[None] + k[:, None]).reshape(-1, 3)
    ends = [lathe([(0, 0), (R - deep, 0)], n), lathe([(R - deep, length), (0, length)], n)]
    return join(_face(V, F, N.copy()), *ends)


# ---- fasteners. All stand on z = 0, pointing up
def washer(d, z=0.0):
    _, _, _, od, t = hexes(d)
    return pipe(0.53 * d, od / 2, z, z + t, 0.1 * t, 36)


def head(d, z=0.0):
    """a hex head, its edge turned down the way a real one is"""
    f, k, _, _, _ = hexes(d)
    return join(polygon(hexagon(f), k, c=0.06 * f, z=z))


def nut(d, z=0.0):
    f, _, m, _, _ = hexes(d)
    return polygon(hexagon(f), m, hole=0.5 * d, c=0.05 * f, z=z)


def socket_screw(d, z=0.0):
    """the head of a cap screw seen from above, its hex socket open"""
    a = np.linspace(0, 2 * math.pi, 25)[:-1]
    R, s = 0.9 * d, 0.8 * d
    top = flat([R * np.c_[np.cos(a), np.sin(a)], hexagon(s)], (0, 0, 1), lambda p: np.c_[p, np.full(len(p), z + d)])
    well = polygon(hexagon(s), 0.5 * d, z=z + 0.5 * d)
    return join(lathe([(0, z), (R, z), (R, z + d)], 24), top, (well[0][:24], well[1][(well[1] < 24).all(1)][:, ::-1], -well[2][:24]), lathe([(0.47 * d, z + 0.5 * d), (0, z + 0.5 * d)], 24))


# ---- bought assemblies
@functools.lru_cache(maxsize=8)
def rail(size, length):
    """-> (rail, its screws), lying along X, centred, its foot on z = 0"""
    _, _, _, _, _, w, h, D, deep, P, E = RAIL[size]
    b = w / 2
    sec = [(-b, 0), (b, 0), (b, 0.40 * h), (b - 0.09 * w, 0.50 * h), (b - 0.09 * w, 0.60 * h), (b, 0.72 * h), (b, h - 0.4), (b - 0.4, h), (-b + 0.4, h), (-b, h - 0.4), (-b, 0.72 * h), (-b + 0.09 * w, 0.60 * h), (-b + 0.09 * w, 0.50 * h), (-b, 0.40 * h)]
    n = max(1, int((length - 2 * 0.6 * D) // P) + 1)
    xs = (np.arange(n) - (n - 1) / 2) * P
    a = np.linspace(0, 2 * math.pi, 25)[:-1]
    ring = D / 2 * np.c_[np.cos(a), np.sin(a)]
    y = b - 0.4
    top = flat([[(-length / 2, -y), (length / 2, -y), (length / 2, y), (-length / 2, y)], *[ring + (x, 0) for x in xs]], (0, 0, 1), lambda p: np.c_[p, np.full(len(p), h)])
    well = lathe([(D / 2, h), (D / 2, h - deep), (0, h - deep)], 24)
    screw = socket_screw(3.0, h - deep + 0.02)
    return join(move(bar(sec, length, skip=(7,)), -length / 2), top, *[move(well, x) for x in xs]), join(*[move(screw, x) for x in xs])


@functools.lru_cache(maxsize=8)
def block(size):
    """-> (steel body, end caps), on a rail lying along X, the rail's foot on z = 0"""
    H, H1, W, L1, L, w, h, *_ = RAIL[size]
    gap = 0.35

    def sec(y, lo, hi, c):
        s, t = w / 2 + gap, h + gap
        return [(-y, lo), (-s, lo), (-s, t), (s, t), (s, lo), (y, lo), (y, hi - c), (y - c, hi), (-y + c, hi), (-y, hi - c)]
    steel = move(bar(sec(W / 2, H1, H, 0.5), L1), -L1 / 2)
    e = (L - L1) / 2
    cap = bar(sec(W / 2 - 0.5, H1 + 0.3, H - 0.6, 1.2), e)
    return steel, join(move(cap, -L / 2), move(cap, L1 / 2))


@functools.lru_cache(maxsize=8)
def motor(frame, body, bore):
    """-> (laminations and plug, end bells and pilot), the mounting face on z = 0, the body below it; `bore`: what comes through the pilot"""
    f, big = frame / 2, frame > 50
    k = 0.14 * frame
    o = [(-f + k, -f), (f - k, -f), (f, -f + k), (f, f - k), (f - k, f), (-f + k, f), (-f, f - k), (-f, -f + k)]
    bell, gap = 0.2 * body, 0.25
    core = [(x * 0.985, y * 0.985) for x, y in o]
    pilot, tall = (19.05, 1.6) if big else (11.0, 2.0)
    hole, pcd = (2.6, 23.57) if big else (1.5, 15.5)
    dot = [move(lathe([(hole, 0), (hole, -3), (0, -3)], 16), x * pcd, y * pcd) for x in (-1, 1) for y in (-1, 1)]
    a = np.linspace(0, 2 * math.pi, 17)[:-1]
    face = flat([polygon_inset(o, 0.6), *[hole * np.c_[np.cos(a), np.sin(a)] + (x * pcd, y * pcd) for x in (-1, 1) for y in (-1, 1)]], (0, 0, 1), lambda p: np.c_[p, np.zeros(len(p))])
    front = polygon(o, bell, c=0.6, z=-bell)
    nv = len(front[0]) - len(o)                                     # without its own top face: the one with the screw holes takes its place
    front = front[0][:nv], front[1][(front[1] < nv).all(1)], front[2][:nv]
    plug = box(-8, 8, -f - 5, -f, -body + 1.5, -body + 8, 0.5)
    return (join(polygon(core, body - 2 * bell - 2 * gap, z=-body + bell + gap), plug),
            join(front, face, *dot, polygon(o, bell, c=0.6, z=-body), pipe(bore + 0.3, pilot, 0, tall, 0.3, 48)))


def polygon_inset(P, k):
    P = np.asarray(P, float)
    E = np.roll(P, -1, 0) - P
    n = np.c_[E[:, 1], -E[:, 0]] / np.linalg.norm(E, axis=1)[:, None]
    d = (P * n).sum(1) - k
    m, e = np.roll(n, 1, 0), np.roll(d, 1)
    det = m[:, 0] * n[:, 1] - m[:, 1] * n[:, 0]
    return np.c_[(e * n[:, 1] - m[:, 1] * d) / det, (m[:, 0] * d - e * n[:, 0]) / det]


@functools.lru_cache(maxsize=8)
def bearing(d, D, B):
    """a deep-groove ball bearing about Z, centred: two rings with their grooves, the balls and a pressed cage. Bore, outside and width are the run's; the inside is in the usual proportions."""
    mid, b = (d + D) / 4, 0.15 * (D - d)
    k = 0.48 * b                                                   # from the ball's centre to each ring's shoulder
    t = np.linspace(-1, 1, 11) * math.acos(k / (1.03 * b))
    c, h = 0.03 * (D - d), B / 2
    g = 1.03 * b
    inner = [(d / 2, h - c), (d / 2, -h + c), (d / 2 + c, -h), (mid - k, -h), *[(mid - g * math.cos(a), g * math.sin(a)) for a in t], (mid - k, h), (d / 2 + c, h)]
    outer = [(mid + k, -h), (D / 2 - c, -h), (D / 2, -h + c), (D / 2, h - c), (D / 2 - c, h), (mid + k, h), *[(mid + g * math.cos(a), g * math.sin(a)) for a in t[::-1]]]
    n = max(6, round(0.6 * math.pi * 2 * mid / (2 * b)))
    a = np.arange(n) * 2 * math.pi / n
    return join(lathe(inner, 72, closed=True, crease=0.5), lathe(outer, 72, closed=True, crease=0.5), *[ball(b, mid * math.cos(x), mid * math.sin(x)) for x in a])


@functools.lru_cache(maxsize=8)
def cage(d, D, B):
    """the riveted ribbon that keeps the balls apart, one wave each side"""
    mid, b = (d + D) / 4, 0.15 * (D - d)
    n = max(6, round(0.6 * math.pi * 2 * mid / (2 * b)))
    a = np.linspace(0, 2 * math.pi, 16 * n + 1)
    lift = np.maximum(0.10 * b, np.sqrt(np.maximum(0, (1.12 * b) ** 2 - (2 * mid * np.sin((np.mod(a * n + math.pi, 2 * math.pi) - math.pi) / n / 2)) ** 2)))
    w, out = 0.34 * b, []
    for s in (1, -1):
        for off in (0.0, 0.14 * b):
            v = np.concatenate([np.c_[r * np.cos(a), r * np.sin(a), s * (lift + off)] for r in (mid - w, mid + w)])
            out.append(_face(v, _grid(2, len(a)), np.tile([0.0, 0, s if off else -s], (len(v), 1))))
        for r, q in ((mid - w, -1), (mid + w, 1)):
            v = np.concatenate([np.c_[r * np.cos(a), r * np.sin(a), s * (lift + o)] for o in (0.0, 0.14 * b)])
            out.append(_face(v, _grid(2, len(a)), np.tile(q * np.c_[np.cos(a), np.sin(a), 0 * a], (2, 1))))
    return join(*out)


def handle(d, length):
    """a sliding T-bar with ball ends in a turned head, standing on z = 0: the head's axis along Z, the bar along X"""
    r, h, b = 1.05 * d, 2.4 * d, 0.36 * d
    hub = lathe([(0, 0), (0.72 * d, 0), (r, 0.35 * d), (r, h - 0.2 * d), (r - 0.2 * d, h), (0, h)], 48)
    lie = ((0, 0, 1), (0, 1, 0), (-1, 0, 0))
    z = 0.35 * d + (h - 0.35 * d) / 2
    x = length / 2
    return join(hub, move(rod(b, -x, x, n=32), 0, 0, z, lie), *[ball(1.75 * b, s * x, 0, z, 28) for s in (-1, 1)])


def swivel_pad(d):
    """a pressure pad hanging under a screw's tip at z = 0; -> (mesh, height)"""
    R, h = 1.15 * d, 0.62 * d
    return lathe([(0, -h), (R - 0.06 * d, -h), (R, -h + 0.06 * d), (R, -h + 0.24 * d), (0.62 * d, -0.12 * d), (0.56 * d, 0), (0, 0)], 56, crease=0.3), h
