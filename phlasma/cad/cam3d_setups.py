"""Several setups at any angle for cam3d: poses, the stock a later setup finds, and the judge of the finished part. Simulation only, nothing cut.

A setup looks at the part along its own -Z. With the tool from above, whatever it removes is an up-set: a column that is cut at height H is empty above H. So setup i
alone leaves {z_i <= H_i(x_i, y_i)}, and the finished stock is block AND all of those sets, for any number of angles and any order. H_i comes from the replay of the
posted text (`swept`), +inf where the cutter never was. Order only matters for what a cutter, shank or holder can hit on its way.

Frames: part frame = the mesh as given (mm). Setup frame: X, Y, Z of the machine, Z = "up". `done` = [(Setup, HeightField)], `block` = (x0, y0, z0, x1, y1, z1)
in the part frame, its faces along the part's axes.

Exactness. H_i is known exactly at its pixel centres. Between four centres it is somewhere between their lowest and highest value (cutters are wider than three
pixels; a rim reaches in between by px^2 / 8r, 0.0025 mm for 0.1 mm pixels and a 1 mm cutter). stock_top takes the highest: never too little stock for a collision
test, up to a pixel too wide. judge_all, given the moves (`paths`), asks them at the very point wherever those four do not settle it, and looks along every sharp inside
edge, where a cutter leaves a strip thinner than a pixel. Without the moves it takes the lowest: it never invents stock. What can stay hidden is in its answer under "hidden".

Limits: no error between setups, no deflection, no clamps; material cut loose stays where it is; in a collision test the stock under the top surface counts as solid."""
from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass

import numba as nb
import numpy as np

from . import cam3d_parts as Q, cam_sim3d as J
from .cam3d_core import NOTE, HeightField

FAR = 1e9
FILM = 1e-3                                                          # mm: two cuts that meet within this, or a cut and a face of the block, leave nothing between them (the posts write 1e-4)


# ---------------------------------------------------------------- poses

@dataclass(frozen=True, eq=False)
class Setup:
    """R (3x3): rows are the machine's X, Y, Z in the part frame, tool along -Z; origin: the program zero, in the part frame"""
    R: np.ndarray
    origin: np.ndarray = (0.0, 0.0, 0.0)

    def __post_init__(self):
        R, o = np.array(self.R, float), np.array(self.origin, float)
        if R.shape != (3, 3) or np.abs(R @ R.T - np.eye(3)).max() > 1e-9 or np.linalg.det(R) < 0:
            raise ValueError("Setup: R must be a rotation (3x3, orthonormal, right-handed)")
        object.__setattr__(self, "R", R)
        object.__setattr__(self, "origin", o.reshape(3))

    def to_setup(self, points):
        return (np.asarray(points, float) - self.origin) @ self.R.T

    def to_part(self, points):
        return np.asarray(points, float) @ self.R + self.origin

    @property
    def up(self):
        return self.R[2]

    def at(self, origin):
        return Setup(self.R, origin)

    def about(self):
        return {"up": [round(float(v), 6) for v in self.R[2]], "machine_x": [round(float(v), 6) for v in self.R[0]], "program_zero_in_part": [round(float(v), 4) for v in self.origin],
                "tilt_from_part_z_deg": round(math.degrees(math.acos(min(1.0, max(-1.0, float(self.R[2, 2]))))), 4)}


def orient(axis, spin_deg=0.0, origin=(0.0, 0.0, 0.0)):
    """Setup with the part direction `axis` pointing up. Machine X = the part's X laid into the table plane, the part's Y when up is within 26 deg of X
    (+Z gives no turn, -Z the half turn about X); then turned by spin_deg about up"""
    z = np.array(axis, float)
    n = np.linalg.norm(z)
    if z.shape != (3,) or not n > 1e-9:
        raise ValueError("orient: axis must be a direction [x, y, z]")
    z = z / n
    e = np.array([1.0, 0, 0]) if abs(z[0]) < 0.9 else np.array([0, 1.0, 0])
    x = e - (e @ z) * z
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    a = math.radians(spin_deg)
    return Setup(np.array([math.cos(a) * x + math.sin(a) * y, math.cos(a) * y - math.sin(a) * x, z]), origin)


def on_part(setup, mesh):
    """the same pose with its zero where cam3d puts it: XY middle and highest point of the part, seen in this setup"""
    p = mesh.vertices @ setup.R.T
    lo, hi = p.min(0), p.max(0)
    return setup.at(np.array([0.5 * (lo[0] + hi[0]), 0.5 * (lo[1] + hi[1]), hi[2]]) @ setup.R)


def corners(block):
    x0, y0, z0, x1, y1, z1 = map(float, block)
    return np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)])


def frame(setup, block, px):
    """(x0, y0, nx, ny, lowest z, highest z) of the block in the setup. Pixel edges are multiples of px from the program zero, so a half turn maps centres onto centres"""
    p = setup.to_setup(corners(block))
    lo, hi = p.min(0), p.max(0)
    i0, i1 = np.floor(lo[:2] / px + 1e-6).astype(int), np.ceil(hi[:2] / px - 1e-6).astype(int)
    if np.prod((i1 - i0).astype(float)) > 2.5e7:
        raise ValueError(f"{px} mm pixels give more than 25 million columns in a setup; use bigger ones")
    return i0[0] * px, i0[1] * px, int(i1[0] - i0[0]), int(i1[1] - i0[1]), float(lo[2]), float(hi[2])


# ---------------------------------------------------------------- packed height fields for numba

def _pack(done):
    """(G (n, 17): R row by row, origin, x0, y0, px, nx, ny, offset), all heights in one array"""
    G, Z, at = np.zeros((len(done), 18)), [], 0
    for k, (s, hf) in enumerate(done):
        z = np.asarray(hf.z, float)
        G[k, :9], G[k, 9:12] = s.R.ravel(), s.origin
        G[k, 12:] = hf.x0, hf.y0, hf.px, z.shape[1], z.shape[0], at
        Z.append(z.ravel())
        at += z.size
    return G, np.concatenate(Z) if Z else np.zeros(0)


@nb.njit(cache=True, inline="always")
def _get(g, Z, i, j):
    nx, ny = int(g[15]), int(g[16])
    i, j = i + (i == -1) - (i == nx), j + (j == -1) - (j == ny)        # the outer half pixel has no centre beyond it
    return Z[int(g[17]) + j * nx + i] if 0 <= i < nx and 0 <= j < ny else np.inf          # outside the grid nothing was cut


@nb.njit(cache=True)
def _lohi(g, Z, x, y):
    """lowest and highest height at the pixel centres round (x, y): four, or fewer when it lies on a centre or between two"""
    u, v = (x - g[12]) / g[14] - 0.5, (y - g[13]) / g[14] - 0.5
    i0, j0 = int(math.floor(u + 1e-5)), int(math.floor(v + 1e-5))
    i1, j1 = i0 + (u - i0 > 1e-5), j0 + (v - j0 > 1e-5)
    a, b = np.inf, -np.inf
    for j in range(j0, j1 + 1):
        for i in range(i0, i1 + 1):
            h = _get(g, Z, i, j)
            a, b = min(a, h), max(b, h)
    return a, b


@nb.njit(cache=True)
def _down(g, Z, a, b, t, tmax):
    """first t' >= t at which the point a + b t (setup frame) is stock for this setup, taking the highest centre of every cell; inf if none up to tmax"""
    flat = max(abs(b[0]), abs(b[1])) < 1e-9
    if flat:
        m = _lohi(g, Z, a[0], a[1])[1]
        z = a[2] + b[2] * t
        if z <= m - FILM:
            return t
        return max(t, (a[2] - m) / -b[2]) if b[2] < -1e-12 and m > -FAR else np.inf
    u0, v0, du, dv = (a[0] - g[12]) / g[14] - 0.5, (a[1] - g[13]) / g[14] - 0.5, b[0] / g[14], b[1] / g[14]
    while t <= tmax:
        m = t + 1e-9                                                # a hair further: the cell ahead
        i, j = int(math.floor(u0 + du * m)), int(math.floor(v0 + dv * m))
        e = np.inf
        if du > 1e-12:
            e = (i + 1 - u0) / du
        elif du < -1e-12:
            e = (i - u0) / du
        if dv > 1e-12:
            e = min(e, (j + 1 - v0) / dv)
        elif dv < -1e-12:
            e = min(e, (j - v0) / dv)
        e = max(e, t + 1e-9)
        h = max(_get(g, Z, i, j), _get(g, Z, i + 1, j), _get(g, Z, i, j + 1), _get(g, Z, i + 1, j + 1))
        if a[2] + b[2] * t <= h - FILM:
            return t
        if b[2] < 0 and h > -FAR:
            c = (a[2] - h) / -b[2]
            if c <= e:
                return max(c, t)
        t = e
    return np.inf


@nb.njit(cache=True)
def _tops(O, d, T0, T1, G, Z, out):
    """first stock point along the rays O + t d (part frame), T0..T1 = inside the block; inf: none"""
    n = G.shape[0]
    A, B = np.zeros((n, 3)), np.zeros((n, 3))
    for k in range(n):
        for c in range(3):
            B[k, c] = G[k, 3 * c] * d[0] + G[k, 3 * c + 1] * d[1] + G[k, 3 * c + 2] * d[2]
    for q in range(O.shape[0]):
        out[q] = np.inf
        if not T0[q] <= T1[q]:
            continue
        for k in range(n):
            x, y, z = O[q, 0] - G[k, 9], O[q, 1] - G[k, 10], O[q, 2] - G[k, 11]
            for c in range(3):
                A[k, c] = G[k, 3 * c] * x + G[k, 3 * c + 1] * y + G[k, 3 * c + 2] * z
        t, still, k = T0[q], 0, 0
        while still < n and t <= T1[q]:                             # the highest point all agree on: each lowers it to its own next stock in turn
            s = _down(G[k], Z, A[k], B[k], t, T1[q])
            still = still + 1 if s <= t + 1e-9 else 1
            t = max(s, t)
            k = (k + 1) % n
        if t <= T1[q]:
            out[q] = t


def stock_top(setup, done, block, px):
    """HeightField of the real stock seen from above in `setup` after the list `done` [(Setup, HeightField)]: upper envelope of the intersection, never too low, up
    to one pixel of the earlier setups too wide. Where there is no stock the height is that of the lowest corner of the block."""
    x0, y0, nx, ny, low, high = frame(setup, block, px)
    hf = HeightField(x0, y0, px, np.full((ny, nx), low))
    X, Y = np.meshgrid(hf.xc, hf.yc)
    O = setup.to_part(np.column_stack([X.ravel(), Y.ravel(), np.full(X.size, high)]))
    d = -setup.R[2]
    b = np.asarray(block, float).reshape(2, 3)
    T0, T1 = np.zeros(len(O)), np.full(len(O), high - low)
    for c in range(3):
        if abs(d[c]) < 1e-12:
            miss = (O[:, c] < b[0, c] - 1e-9) | (O[:, c] > b[1, c] + 1e-9)
            T1[miss] = -1.0
        else:
            s, e = (b[0, c] - O[:, c]) / d[c], (b[1, c] - O[:, c]) / d[c]
            T0, T1 = np.maximum(T0, np.minimum(s, e)), np.minimum(T1, np.maximum(s, e))
    out = np.empty(len(O))
    _tops(np.ascontiguousarray(O), np.ascontiguousarray(d), T0, T1, *_pack(done), out)
    return hf.like(np.where(np.isfinite(out), high - np.where(np.isfinite(out), out, 0.0), low).reshape(X.shape))


def stock_under(setup, done, block, px):
    """height (ny, nx) in `setup`, on the grid of stock_top, under which a column is surely empty: what earlier setups from exactly the other side took, a pixel too little
    rather than too much; -inf where none did. Setups from other directions are left out (their hollows count as solid)"""
    x0, y0, nx, ny, _, high = frame(setup, block, px)
    hf = HeightField(x0, y0, px, np.full((ny, nx), -np.inf))
    X, Y = np.meshgrid(hf.xc, hf.yc)
    O = setup.to_part(np.column_stack([X.ravel(), Y.ravel(), np.full(X.size, high)]))
    out = np.full(len(O), -np.inf)
    for s, h in done:
        if s.up @ setup.up < -1 + 1e-12:
            G, Z = _pack([(s, h)])
            a = s.to_setup(O)
            _under(G[0], Z, np.ascontiguousarray(a), high, out)
    return out.reshape(X.shape)


@nb.njit(cache=True)
def _under(g, Z, A, high, out):
    for q in range(len(A)):
        out[q] = max(out[q], high - (_lohi(g, Z, A[q, 0], A[q, 1])[1] - A[q, 2]))


def swept(moves, tools, points, setup, block, px):
    """HeightField for `done`: lowest height every pixel column was cut to by the moves (posts.program_moves of the posted text), +inf where no cutter came. Not clipped
    to a floor and not dependent on the stock. points: {drill id: point angle}; drills leave their cone."""
    x0, y0, nx, ny, low, high = frame(setup, block, px)
    flat = HeightField(x0, y0, px, np.full((ny, nx), high))
    bare = {k: dataclasses.replace(t, flute_len=1e6, holder=[]) for k, t in tools.items()}
    drills = any(m.get("tool") in points for m in moves)
    sim = J.simulate3([] if drills else list(moves), bare, flat, bottom=-FAR)
    sim = Q.true_points(sim, list(moves), bare, points, flat, px, -FAR)
    return flat.like(np.where(sim.last >= 0, sim.hf.z, np.inf))


# ---------------------------------------------------------------- the cut surface at any point, without pixels

@nb.njit(cache=True)
def _prims(M, tl, tol, out):
    """moves (rows as in cam_sim3d._run) as primitives of cam_sim3d._hit, each with R, flat radius, corner radius, cone slope behind it. Returns the count; writes if there is room"""
    n = 0
    for q in M:
        k = int(q[1])
        if k < 0:
            continue
        flat = q[0] < 2
        level = not flat and abs(q[7] - q[4]) < 1e-12 and abs(q[13] - q[12]) <= 2e-4
        c = 1 if flat or level else J._chords(q[11], max(q[12], q[13]), tol)
        if len(out):
            out[n:n + c, 13:17] = tl[k]
            if level:
                p = out[n]
                p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7] = 1.0, q[4], q[2], q[3], q[4], q[5], q[6], q[7]
                p[8], p[9], p[10], p[11], p[12] = q[8], q[9], 0.5 * (q[12] + q[13]), q[10], q[11]
            elif flat:
                J._line(out[n], q[2], q[3], q[4], q[5], q[6], q[7])
            else:
                a0, X, Y, Z = math.atan2(q[3] - q[9], q[2] - q[8]), q[2], q[3], q[4]
                for i in range(1, c + 1):
                    t = i / c
                    r, w = q[12] + t * (q[13] - q[12]), a0 + q[10] * q[11] * t
                    X1, Y1, Z1 = q[8] + r * math.cos(w), q[9] + r * math.sin(w), q[4] + t * (q[7] - q[4])
                    if i == c:
                        X1, Y1 = q[5], q[6]
                    J._line(out[n + i - 1], X, Y, Z, X1, Y1, Z1)
                    X, Y, Z = X1, Y1, Z1
        n += c
    return n


@nb.njit(cache=True)
def _tiles(B, x0, y0, s, nx, ny):
    """for every tile of a grid the primitives that come over it, lowest first (B is in that order): offsets, indices"""
    off = np.zeros(nx * ny + 1, np.int64)
    ix = np.zeros(0, np.int64)
    for fill in (False, True):
        at = off[:-1].copy()
        for k in range(len(B)):
            b = B[k, :4]
            for j in range(max(0, int((b[1] - B[k, 4] - y0) / s)), min(ny - 1, int((b[3] + B[k, 4] - y0) / s)) + 1):
                for i in range(max(0, int((b[0] - B[k, 4] - x0) / s)), min(nx - 1, int((b[2] + B[k, 4] - x0) / s)) + 1):
                    if fill:
                        ix[at[j * nx + i]] = k
                        at[j * nx + i] += 1
                    else:
                        off[j * nx + i + 1] += 1
        if not fill:
            off = np.cumsum(off)
            ix = np.zeros(off[-1], np.int64)
    return off, ix


@nb.njit(cache=True)
def _boxes_of(Q):
    B = np.zeros((len(Q), 5))
    for k in range(len(Q)):
        B[k, 0], B[k, 1], B[k, 2], B[k, 3] = J._box(Q[k])
        B[k, 4] = Q[k, 13] + 1e-6
    return B


@nb.njit(cache=True)
def _reached(P, Q, off, ix, x0, y0, s, nx, ny, out):
    """did any primitive take the point (setup frame) away"""
    for e in range(len(P)):
        x, y, z = P[e, 0], P[e, 1], P[e, 2]
        i, j = int(math.floor((x - x0) / s)), int(math.floor((y - y0) / s))
        out[e] = False
        if not (0 <= i < nx and 0 <= j < ny):
            continue
        for c in range(off[j * nx + i], off[j * nx + i + 1]):
            p = Q[ix[c]]
            if p[1] > z + FILM:
                break
            if p[16] > 0:                                           # a drill: straight down only, its flanks rise by p[16] per mm
                h = p[1] + p[16] * math.hypot(x - p[2], y - p[3]) if p[10] < 1e-6 and math.hypot(x - p[2], y - p[3]) <= p[13] else np.inf
            else:
                h = J._hit(p, x, y, p[13], p[14], p[15], np.inf)[0]
            if z > h - FILM:
                out[e] = True
                break


@nb.njit(cache=True)
def _heights(P, Q, off, ix, x0, y0, s, nx, ny, out):
    """lowest height that the primitives cut the column at each point (x, y) to, inf: none came by"""
    for e in range(len(P)):
        x, y = P[e, 0], P[e, 1]
        i, j = int(math.floor((x - x0) / s)), int(math.floor((y - y0) / s))
        out[e] = np.inf
        if 0 <= i < nx and 0 <= j < ny:
            for c in range(off[j * nx + i], off[j * nx + i + 1]):
                p = Q[ix[c]]
                if p[1] >= out[e]:
                    break
                if p[16] > 0:
                    r = math.hypot(x - p[2], y - p[3])
                    h = p[1] + p[16] * r if p[10] < 1e-6 and r <= p[13] else np.inf
                else:
                    h = J._hit(p, x, y, p[13], p[14], p[15], out[e])[0]
                out[e] = min(out[e], h)


@nb.njit(cache=True)
def _part_top(P, tri, off, ix, x0, y0, s, nx, ny, out):
    """highest point of the part over (x, y), -inf beside it"""
    for q in range(P.shape[0]):
        x, y = P[q, 0], P[q, 1]
        i, j = int(math.floor((x - x0) / s)), int(math.floor((y - y0) / s))
        out[q] = -np.inf
        if 0 <= i < nx and 0 <= j < ny:
            for e in range(off[j * nx + i], off[j * nx + i + 1]):
                t = tri[ix[e]]
                D = (t[1, 0] - t[0, 0]) * (t[2, 1] - t[0, 1]) - (t[1, 1] - t[0, 1]) * (t[2, 0] - t[0, 0])
                if abs(D) < 1e-12:
                    continue
                u = ((t[1, 0] - x) * (t[2, 1] - y) - (t[1, 1] - y) * (t[2, 0] - x)) / D
                v = ((t[2, 0] - x) * (t[0, 1] - y) - (t[2, 1] - y) * (t[0, 0] - x)) / D
                if u >= -1e-9 and v >= -1e-9 and u + v <= 1 + 1e-9:
                    out[q] = max(out[q], u * t[0, 2] + v * t[1, 2] + (1 - u - v) * t[2, 2])


class Path:
    """the cutters of one setup along the moves of its posted text: says of any point whether one of them took it away, exact to 0.0005 mm on slanted arcs, else to rounding"""

    def __init__(self, setup, moves, tools, points=None, tile=0.5):
        self.setup, points = setup, points or {}
        own = [q for m in moves for q in (*m.get("before", ()), m, *m.get("after", ()))]
        own = [m for m in own if not (m.get("approach") or m.get("machine")) and m.get("tool") in tools and not (m["type"] == "rapid" and m["tool"] in points)]
        ids = sorted({m["tool"] for m in own})
        tl = np.array([[tools[i].r, tools[i].r - tools[i].corner_r, tools[i].corner_r,
                        1 / math.tan(math.radians(0.5 * points[i])) if points.get(i, 180) < 180 else 0.0] for i in ids]).reshape(-1, 4)
        M = np.zeros((len(own), 14))
        for q, m in zip(M, own):
            q[0], q[1], q[2:5], q[5:8] = ("rapid", "line", "arc").index(m["type"]), ids.index(m["tool"]), m["start"], m["end"]
            if m["type"] == "arc":
                q[8:10] = m["center"]
                q[10], q[11] = J._arc_sweep(m)
                q[12:14] = math.dist(m["start"][:2], m["center"]), math.dist(m["end"][:2], m["center"])
        Q_ = np.zeros((_prims(M, tl, 5e-4, np.zeros((0, 17))) if len(M) else 0, 17))
        if len(Q_):
            _prims(M, tl, 5e-4, Q_)
        Q_ = Q_[np.argsort(Q_[:, 1], kind="stable")]                # lowest first: most points are settled by the first few
        B = _boxes_of(Q_) if len(Q_) else np.zeros((1, 5))
        x0, y0, x1, y1 = (B[:, 0] - B[:, 4]).min(), (B[:, 1] - B[:, 4]).min(), (B[:, 2] + B[:, 4]).max(), (B[:, 3] + B[:, 4]).max()
        s = max(tile, math.sqrt((x1 - x0) * (y1 - y0) / 4e4))
        nx, ny = int((x1 - x0) / s) + 1, int((y1 - y0) / s) + 1
        self.a = (Q_, *_tiles(B if len(Q_) else B[:0], x0, y0, s, nx, ny), x0, y0, s, nx, ny)

    def took(self, P):
        out = np.zeros(len(P), bool)
        if len(P) and len(self.a[0]):
            _reached(np.ascontiguousarray(self.setup.to_setup(P)), *self.a, out)
        return out


    def height(self, xy):
        """lowest height that the columns at xy (n, 2), setup frame, were cut to; inf = never"""
        out = np.full(len(xy), np.inf)
        if len(xy) and len(self.a[0]):
            _heights(np.ascontiguousarray(xy, dtype=float), *self.a, out)
        return out


def inside_edges(mesh, limit, step, sharp=20.0, facets=True, far=(1.0004, 1.03, 1.1, 1.2, 1.35, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0, 6.0)):
    """points beside every sharp inside edge of the part (faces that turn in by more than `sharp` deg), at most `step` apart along it, each as far off both faces as the
    other: far x limit, and over the facets on both sides within 0.5 mm of the edge (two such edges close together hold the most between them). A round cutter leaves the most there"""
    k = np.flatnonzero(~mesh.face_adjacency_convex & (mesh.face_adjacency_angles > math.radians(sharp)) & (mesh.face_adjacency_angles < math.radians(175)))
    out, on = [np.zeros((0, 3))], []
    for e in k:
        a, b = mesh.vertices[mesh.face_adjacency_edges[e]]
        n1, n2 = mesh.face_normals[mesh.face_adjacency[e]]
        o, n = (n1 + n2) / (1 + float(n1 @ n2)), max(1, int(math.ceil(float(np.linalg.norm(b - a)) / step)))
        c = a + (np.arange(n) + 0.5)[:, None] / n * (b - a)
        out.append((c[None] + limit * np.array(far)[:, None, None] * o).reshape(-1, 3))
        on.append(c)
    if on and facets:
        from scipy.spatial import cKDTree
        tree = cKDTree(np.concatenate(on))
        part = mesh.submesh([np.unique(mesh.face_adjacency[k])], append=True, repair=False)
        P, N, _ = surface_points(part, max(0.5 * step, math.sqrt(part.area / 1e6)))
        m = tree.query(P, distance_upper_bound=0.5)[0] < 0.5
        out.append((P[m][None] + limit * np.array(far)[:, None, None] * N[m][None]).reshape(-1, 3))
    return np.concatenate(out)


# ---------------------------------------------------------------- points: in the stock, in the part

@nb.njit(cache=True)
def _stock(P, block, G, Z, skip, sure, out):
    """is each point (part frame) stock. sure 1: lowest of the centres round it, 2: the highest, 0: the nearest centre. skip: a setup not to ask"""
    for q in range(P.shape[0]):
        out[q] = True
        for c in range(3):
            if P[q, c] < block[c] - 1e-9 or P[q, c] > block[3 + c] + 1e-9:
                out[q] = False
        if not out[q]:
            continue
        for k in range(G.shape[0]):
            if k == skip:
                continue
            g = G[k]
            a, b, c = P[q, 0] - g[9], P[q, 1] - g[10], P[q, 2] - g[11]
            x, y, z = g[0] * a + g[1] * b + g[2] * c, g[3] * a + g[4] * b + g[5] * c, g[6] * a + g[7] * b + g[8] * c
            if sure:
                lo, hi = _lohi(g, Z, x, y)
                h = lo if sure == 1 else hi
            else:
                h = _get(g, Z, int(math.floor((x - g[12]) / g[14])), int(math.floor((y - g[13]) / g[14])))
            if z > h - FILM:
                out[q] = False
                break


@nb.njit(cache=True)
def _inside(P, tri, off, ix, x0, y0, s, nx, ny, out):
    """even-odd rule along +Z, the ray moved 1e-6 mm so that it meets no edge"""
    for q in range(P.shape[0]):
        x, y, n = P[q, 0] + 1.37e-6, P[q, 1] + 0.71e-6, 0
        i, j = int(math.floor((x - x0) / s)), int(math.floor((y - y0) / s))
        if 0 <= i < nx and 0 <= j < ny:
            for e in range(off[j * nx + i], off[j * nx + i + 1]):
                t = tri[ix[e]]
                D = (t[1, 0] - t[0, 0]) * (t[2, 1] - t[0, 1]) - (t[1, 1] - t[0, 1]) * (t[2, 0] - t[0, 0])
                if D == 0.0:
                    continue
                u = ((t[1, 0] - x) * (t[2, 1] - y) - (t[1, 1] - y) * (t[2, 0] - x)) / D
                v = ((t[2, 0] - x) * (t[0, 1] - y) - (t[2, 1] - y) * (t[0, 0] - x)) / D
                if u >= 0 and v >= 0 and u + v <= 1 and u * t[0, 2] + v * t[1, 2] + (1 - u - v) * t[2, 2] > P[q, 2]:
                    n += 1
        out[q] = n % 2 == 1


class Solid:
    """the part: inside test and 3D distance to its surface for points anywhere in the block"""

    def __init__(self, mesh, block):
        t = np.ascontiguousarray(mesh.triangles, dtype=np.float64)
        self.tri = t[np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) > 1e-12]
        lo = np.minimum(self.tri.min((0, 1)), block[:3])[:2] - 0.01
        w = np.maximum(self.tri.max((0, 1)), block[3:])[:2] + 0.01 - lo
        s = max(float(np.sqrt(w[0] * w[1] / 4e4)), 0.2)
        grid = HeightField(float(lo[0]), float(lo[1]), s / 4, np.zeros([int(math.ceil(v / s)) * 4 for v in w[::-1]]))
        self.near = J._Near(J.Target(None, self.tri, False), grid)
        t, _nz, off, ix, _z, x0, y0, s, nx, ny = self.near.a
        self.a = (t, off, ix, x0, y0, s, nx, ny)
        self.tree, self.exact = None, 0.0

    def sampled(self, P, step, limit):
        """surface samples of surface_points(mesh, step). A point whose nearest sample is so far that the surface must be over `limit` away (no surface point is more than 1.5
        steps from a sample) then gets that distance: too big by less than 1.5 steps, by 1.1 step^2 / d at a distance d of several steps. All others stay exact"""
        from scipy.spatial import cKDTree
        self.tree = cKDTree(P, balanced_tree=False, compact_nodes=False)
        self.exact = math.hypot(1.5 * step, 1.05 * limit)

    def inside(self, P):
        out = np.zeros(len(P), bool)
        _inside(np.ascontiguousarray(P), *self.a, out)
        return out

    def top(self, xy):
        """highest point of the part over each xy, -inf beside it"""
        out = np.zeros(len(xy))
        _part_top(np.ascontiguousarray(xy, dtype=float), *self.a, out)
        return out

    def dist(self, P, cap=None):
        """3D distance, exact; with cap: no more than that; without, points surely over the limit from the samples (see sampled)"""
        P = np.ascontiguousarray(P)
        if cap is not None or self.tree is None or not len(P):
            return self.near(P, np.full(len(P), FAR if cap is None else float(cap)))[0]
        d = self.tree.query(P)[0]
        k = np.flatnonzero(d <= self.exact)
        d[k] = self.near(P[k], d[k] + 1e-6)[0]
        return d


def stock_has(P, block, done, sure=True, skip=-1, paths=None):
    """bool per point (part frame): still stock after `done`. paths: [Path] of the same setups; they settle every point that the pixels round it do not"""
    def ask(P, sure):
        out = np.zeros(len(P), bool)
        _stock(np.ascontiguousarray(P, dtype=float), np.asarray(block, float), *_pack(done), skip, sure, out)
        return out
    out = ask(P, int(sure))
    if paths is None:
        return out
    k = np.flatnonzero(ask(P, 2) & ~ask(P, 1))
    out[k] = True
    for i, p in enumerate(paths):
        if i != skip:
            k = k[out[k]]
            out[k] = ~p.took(P[k])
    return out


@nb.njit(cache=True)
def _columns(tri, h, P, A, F):
    """count, or with room in P write, samples: the longest edge cut into equal columns, each column into equal heights. Long thin facets get one row and no more"""
    n = 0
    for f in range(tri.shape[0]):
        best, e = -1.0, 0
        for k in range(3):
            d = tri[f, (k + 1) % 3] - tri[f, k]
            L = math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
            if L > best:
                best, e = L, k
        a, u = tri[f, e], (tri[f, (e + 1) % 3] - tri[f, e]) / best
        w = tri[f, (e + 2) % 3] - a
        foot = w[0] * u[0] + w[1] * u[1] + w[2] * u[2]
        v = w - foot * u
        H = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
        v = v / H
        m = max(1, int(math.ceil(best / h)))
        n0, tot = n, 0.0
        for k in range(m):
            x = (k + 0.5) * best / m
            y = H * min(x / max(foot, 1e-12), (best - x) / max(best - foot, 1e-12), 1.0)
            j = max(1, int(math.ceil(y / h)))
            tot += y
            if len(P):
                for i in range(j):
                    P[n + i], A[n + i], F[n + i] = a + x * u + (i + 0.5) / j * y * v, y / j, f
            n += j
        if len(P):
            A[n0:n] *= 0.5 * best * H / tot
    return n


def surface_points(mesh, h):
    """(points, outward normals, area each stands for): every point of the surface has one on its facet within 1.5 h
    (usually 0.71 h; the worst is the tip of an equilateral facet)"""
    ok = mesh.area_faces > 1e-12
    t = np.ascontiguousarray(mesh.triangles[ok], dtype=float)
    n = _columns(t, h, np.zeros((0, 3)), np.zeros(0), np.zeros(0, np.int64))
    P, A, F = np.zeros((n, 3)), np.zeros(n), np.zeros(n, np.int64)
    _columns(t, h, P, A, F)
    return P, mesh.face_normals[ok][F], A


# ---------------------------------------------------------------- judge

def _gouges(solid, mesh, setup, hf, tol):
    """pixel columns in which this setup took part material farther than tol inside the surface. -> (points, depth, column index)"""
    T = np.full(hf.z.shape, -np.inf)
    J._top(np.ascontiguousarray(setup.to_setup(mesh.triangles)), hf.x0, hf.y0, hf.px, T)
    on = np.argwhere(hf.z < T - tol)                                # a shorter piece of column cannot hold a point deeper than tol
    if not len(on):
        return np.zeros((0, 3)), np.zeros(0)
    h, t = hf.z[on[:, 0], on[:, 1]], T[on[:, 0], on[:, 1]]
    h = np.maximum(h, float(setup.to_setup(mesh.vertices)[:, 2].min()))
    xy = np.column_stack([hf.xc[on[:, 1]], hf.yc[on[:, 0]]])
    n = np.clip(np.ceil((t - h) / max(hf.px, tol)).astype(int), 2, 400) + 1
    best, at = np.zeros(len(on)), np.zeros((len(on), 3))
    for a in range(0, len(on), 20000):                              # the cut end, and points up to the top: a cut may end in a cavity below a wall it went through
        k = np.repeat(np.arange(a, min(len(on), a + 20000)), n[a:a + 20000])
        i = np.concatenate([np.arange(m) for m in n[a:a + 20000]])
        P = setup.to_part(np.column_stack([xy[k], h[k] + (t - h)[k] * i / (n[k] - 1)]))
        d = np.where(solid.inside(P), solid.dist(P, 20 * max(tol, hf.px)), 0.0)
        o = np.lexsort((d, k))
        last = o[np.r_[k[o][1:] != k[o][:-1], True]]
        best[k[last]], at[k[last]] = d[last], P[last]
    bad = best > tol + 1e-7
    return at[bad], best[bad]


def _islands(P, size):
    """number of the island of every point: squares of `size`, touching ones together"""
    from scipy.ndimage import label
    k = np.floor((P - P.min(0)) / size).astype(int)
    V = np.zeros(k.max(0) + 1, bool)
    V[tuple(k.T)] = True
    lab, n = label(V, np.ones((3, 3, 3)))
    return lab[tuple(k.T)] - 1, n


def _groups(solid, P, D, size, most, **weights):
    """islands, worst first: place, depth, size of the bounding box and sums of the weights"""
    if not len(P):
        return []
    g, n = _islands(P, size)
    top = np.zeros(n)
    np.maximum.at(top, g, D)
    out = []
    for k in np.argsort(-top)[:most]:
        m = np.flatnonzero(g == k)
        w = m[int(np.argmax(D[m]))]
        lo, hi = P[m].min(0), P[m].max(0)
        out.append({"at": [round(float(v), 3) for v in P[w]], "depth_mm": round(float(solid.dist(P[w:w + 1], FAR)[0]), 4), "box": [round(float(v), 2) for v in (*lo, *hi)],
                    **{q: round(float(v[m].sum()), 3) for q, v in weights.items()}, "_P": np.vstack([P[w], P[m[np.argsort(D[m])[:12]]], P[m[:: max(1, len(m) // 30)]]])})
    return out


def grid_points(block, most=1.2e7, least=0.1):
    """(spacing, axes) of a cubic lattice in the block, points in the middle of their cells"""
    b = np.asarray(block, float).reshape(2, 3)
    w = b[1] - b[0]
    s = max(least, float(np.prod(w) / most) ** (1 / 3))
    return s, [b[0, c] + (np.arange(max(1, int(w[c] / s))) + 0.5) * (w[c] / max(1, int(w[c] / s))) for c in range(3)]


def _lattice(ax, fn, moved=None):
    """fn(points) -> bool, slab by slab over the lattice. moved: array that takes the points, each then moved within its own cell, evenly spread (multiples of 1/g, 1/g^2, 1/g^3 with g^4 = g + 1): a face along the
    lattice would else count half a cell too much or too little in the volume"""
    out = np.zeros([len(a) for a in ax], bool)
    w = [a[1] - a[0] if len(a) > 1 else 0.0 for a in ax]
    Y, Z = np.meshgrid(ax[1], ax[2], indexing="ij")
    P = np.column_stack([np.zeros(Y.size), Y.ravel(), Z.ravel()])
    for i, x in enumerate(ax[0]):
        P[:, 0] = x
        if moved is not None:
            q = (np.outer(i * len(Y.ravel()) + np.arange(Y.size) + 1.0, [0.8191725134, 0.6710436067, 0.5497004779]) % 1.0 - 0.5) * w
            moved[i] = (P + q).reshape(*Y.shape, 3)
            out[i] = fn(moved[i].reshape(-1, 3)).reshape(Y.shape)
            continue
        out[i] = fn(P).reshape(Y.shape)
    return out


def judge_all(mesh, block, done, px, gouge_tol=0.02, leftover_limit=0.05, most=40, lattice=1.2e7, names=(), cutters=(), paths=None):
    """The finished part, all setups together. -> dict(pass, gouge, leftover, hidden, volume_mm3, ...), places in the part frame.

    gouge: every pixel column of every setup is exact where it was cut; the part material it took is probed from the cut up to the part's top there; the depth is the
    3D distance of the deepest removed point from the part's surface. leftover: points that are stock for certain (module text) and outside the part, farther than
    leftover_limit from it: (a) the part's surface sampled at most `surface_step_mm` apart and pushed out by the limit, then on along the normal to see how deep it goes;
    (b) every cut pixel of every setup, and the faces of the block at px; (c) a lattice through the whole block, which also gives the volumes. px: of the samples
    on the block's faces and, at least, of the surface samples. An island lists its depth, its bounding box, area_mm2 (part surface covered by it) and volume_mm3.
    Whether a point is over the limit is exact; the deepest point of an island is picked by sampled distances, its depth_mm is exact again. volume_mm3: a sum over the lattice,
    each wall to half a pixel. names: [{"name", "box": [x0, y0, z0, x1, y1, z1]}] puts all leftover in a box under that name. cutters: radii in the job, for the cause at the worst point.
    paths: the Path of every setup, see stock_has; with them also (d): along every sharp inside edge, off both faces by the limit and more.
    worst_below / worst_above: largest 3D distance, in tolerance or not, of any cut point of the finished surface from the part."""
    block = np.asarray(block, float)
    b = block.reshape(2, 3)
    if (mesh.bounds[0] < b[0] - 1e-6).any() or (mesh.bounds[1] > b[1] + 1e-6).any():
        raise ValueError("judge_all: the part sticks out of the block")
    solid = Solid(mesh, block)
    size = 3 * max(px, 0.1)
    gP, gD, gS, gA = [], [], [], []
    for k, (s, hf) in enumerate(done):
        P, D = _gouges(solid, mesh, s, hf, gouge_tol)
        gP.append(P), gD.append(D), gS.append(np.full(len(P), k)), gA.append(np.full(len(P), hf.px ** 2))
    gP, gD, gS, gA = (np.concatenate(v) if v else np.zeros((0, 3)[:2 - (i > 0)]) for i, v in enumerate((gP, gD, gS, gA)))
    gouge = {"depth_mm": round(float(gD.max(initial=0.0)), 4), "area_mm2": round(float(gA.sum()), 3), "islands": _groups(solid, gP, gD, size, most, seen_mm2=gA)}
    for q in gouge["islands"]:
        q.pop("_P")
        q["setup"] = int(gS[int(np.argmin(((gP - q["at"]) ** 2).sum(1)))]) + 1
    # (a) offset surface
    L = leftover_limit
    step = max(px, math.sqrt(mesh.area / 1.5e6))
    P, N, A = surface_points(mesh, step)
    solid.sampled(P, step, L)
    q = P + N * (L + 1e-6)
    on = np.flatnonzero(stock_has(q, block, done, paths=paths))
    on = on[~solid.inside(q[on])]
    on = on[solid.dist(q[on], 2 * L + 0.01) > L - 1e-9]
    lP, lD = q[on].copy(), np.full(len(on), L)
    live, t = np.arange(len(on)), L
    while len(live) and t < 1e3:
        t = max(1.25 * t, t + 0.5 * px)
        p = P[on[live]] + N[on[live]] * t
        ok = stock_has(p, block, done, paths=paths)
        live, p = live[ok], p[ok]
        d = solid.dist(p)
        ok = (d > 0.6 * t) & ~solid.inside(p)                       # past the middle of a gap the other side is nearer
        live, p, d = live[ok], p[ok], d[ok]
        up = d > lD[live]
        lP[live[up]], lD[live[up]] = p[up], d[up]
    a_s = [A[on]]
    Ps, Ds, Vs = [lP], [lD], [np.zeros(len(on))]
    # (b) cut surfaces and block faces
    below, above = [0.0, None], [0.0, None]

    def add(p, skip=-1):
        p = p[stock_has(p, block, done, skip=skip, paths=paths)]
        if skip >= 0:                                               # less than FILM of the block left under the cut: cut through
            q = p - FILM * done[skip][0].up
            p = p[((q >= b[0]) & (q <= b[1])).all(1)]
        into, d = solid.inside(p), solid.dist(p)
        for w, m in ((below, into), (above, ~into)):
            if skip >= 0 and m.any() and d[m].max() > w[0]:
                at = p[m][int(np.argmax(d[m]))]
                w[:] = float(solid.dist(at[None], FAR)[0]), at
        ok = ~into & (d > L + 1e-7)
        Ps.append(p[ok]), Ds.append(d[ok]), a_s.append(np.zeros(int(ok.sum()))), Vs.append(np.zeros(int(ok.sum())))
    for k, (s, hf) in enumerate(done):
        j, i = np.nonzero(np.isfinite(hf.z) & (hf.z > -FAR / 2))
        add(s.to_part(np.column_stack([hf.xc[i], hf.yc[j], hf.z[j, i]])), k)
    for c in range(3):
        u, v = [w for w in range(3) if w != c]
        m = np.meshgrid(*[b[0, w] + (np.arange(max(1, math.ceil((b[1, w] - b[0, w]) / px - 1e-9))) + 0.5) * (b[1, w] - b[0, w]) / max(1, math.ceil((b[1, w] - b[0, w]) / px - 1e-9))
                          for w in (u, v)])
        for e in (0, 1):
            p = np.zeros((m[0].size, 3))
            p[:, u], p[:, v], p[:, c] = m[0].ravel(), m[1].ravel(), b[e, c]
            add(p)
    # (c) lattice
    s, ax = grid_points(block, lattice, max(px, 0.1))
    cell = float(np.prod([x[1] - x[0] if len(x) > 1 else w for x, w in zip(ax, b[1] - b[0])]))
    p = np.empty([len(a) for a in ax] + [3])
    left = _lattice(ax, lambda p: stock_has(p, block, done, sure=False), p)
    vol = float(left.sum()) * cell
    p = p[left]
    far = np.zeros(len(p), bool)
    for a in range(0, len(p), 2000000):
        far[a:a + 2000000] = ~solid.inside(p[a:a + 2000000])
    p = p[far]
    p = p[stock_has(p, block, done, paths=paths)]
    d = solid.dist(p)
    ok = d > L + 1e-7
    Ps.append(p[ok]), Ds.append(d[ok]), a_s.append(np.zeros(int(ok.sum()))), Vs.append(np.full(int(ok.sum()), cell))
    # (d) inside edges
    if paths is not None:
        p = inside_edges(mesh, L, max(px, 0.1))
        p = p[stock_has(p, block, done, paths=paths)]
        p = p[~solid.inside(p)]
        d = solid.dist(p, FAR)
        ok = d > L + 1e-7
        Ps.append(p[ok]), Ds.append(d[ok]), a_s.append(np.zeros(int(ok.sum()))), Vs.append(np.zeros(int(ok.sum())))
    Ps, Ds, a_s, Vs = map(np.concatenate, (Ps, Ds, a_s, Vs))
    size = max(size, 1.05 * s)
    free, groups = np.ones(len(Ps), bool), []
    for q in names:
        u = np.array(q["box"], float).reshape(2, 3)
        m = free & (Ps >= u[0] - 1e-9).all(1) & (Ps <= u[1] + 1e-9).all(1)
        free &= ~m
        groups += [{"name": q["name"], **g} for g in _groups(solid, Ps[m], Ds[m], FAR, 1, area_mm2=a_s[m], volume_mm3=Vs[m])]
    groups += _groups(solid, Ps[free], Ds[free], size, most, area_mm2=a_s[free], volume_mm3=Vs[free])
    _causes(groups, mesh, done, list(cutters))
    leftover = {"depth_mm": max([q["depth_mm"] for q in groups], default=0.0), "area_mm2": round(float(a_s.sum()), 3), "volume_mm3": round(float(Vs.sum()), 3),
                "islands": groups, "count": len(groups) + max(0, (int(_islands(Ps[free], size)[1]) if free.any() else 0) - most)}
    w = max([hf.px for _, hf in done] + [0.0])
    r2 = math.sqrt(2.0)
    wl = 0.0 if paths is not None else w
    return {"note": NOTE, "pass": not len(gD) and not len(Ds), "gouge": gouge, "leftover": leftover, "gouge_tol_mm": gouge_tol, "leftover_limit_mm": L,
            "volume_mm3": round(vol, 2), "part_mm3": round(float(mesh.volume), 2), "setups": len(done),
            **{n: {"mm": round(w[0], 5), "at": None if w[1] is None else [round(float(v), 3) for v in w[1]]} for n, w in (("worst_below", below), ("worst_above", above))},
            "hidden": {"gouge_mm": round(gouge_tol + r2 * w, 4), "skin_mm": round(L + r2 * wl, 4), "skin_width_mm": round(3 * step + 2 * r2 * wl, 4), "lump_radius_mm": round(1.74 * s + r2 * wl, 4),
                       "px_mm": w, "surface_step_mm": round(step, 4), "lattice_mm": round(s, 4),
                       "text": "a gouge up to gouge_mm deep can pass (beside a wall; into a floor only up to the tolerance). Stock on a face passes unseen only if thinner than skin_mm "
                               "or narrower than skin_width_mm; stock away from the surface only if no ball of lump_radius_mm fits in it"}}


def _causes(groups, mesh, done, radii):
    """for every island, from up to 43 of its points (the deepest, the 12 nearest to the part, a spread): the setups that look at more than a tenth of them, and the radius that a
    cutter may have to get at all those seen without touching anything higher (the best setup for each point; to about a pixel). wall_hidden: no setup looks at most of it.
    sharp_internal_corner: that radius is no more than two pixels. tool_too_big: smaller than every cutter given. rest_missing: a cutter would fit in plan view, so reach, nose
    radius or the plan is to blame"""
    tops = []
    for s, hf in done if groups else ():
        T = np.full(hf.z.shape, -np.inf)
        J._top(np.ascontiguousarray(s.to_setup(mesh.triangles)), hf.x0, hf.y0, hf.px, T)
        tops.append(T)
    big = max([1.0, *radii])
    for g in groups:
        P = g.pop("_P")
        best, seen = np.full(len(P), -1.0), []
        for k, ((s, hf), T) in enumerate(zip(done, tops)):
            q, n = s.to_setup(P), 0
            for e, (x, y, z) in enumerate(q):
                i, j = int((x - hf.x0) / hf.px), int((y - hf.y0) / hf.px)
                if 0 <= i < T.shape[1] and 0 <= j < T.shape[0] and T[j, i] <= z + 1e-3:
                    n += 1
                    m = int(1.5 * big / hf.px) * 2 + 4               # only what can matter
                    a, b = max(0, j - m), max(0, i - m)
                    best[e] = max(best[e], Q.corner_radius(np.where(T[a:j + m + 1, b:i + m + 1] > z + 1e-3, 1.0, 0.0), hf.px, j - a, i - b, 1.5 * big))
            if n > 0.1 * len(P):
                seen.append(k + 1)
        r, w = float(best[best >= 0].min()) if seen else None, max(hf.px for _, hf in done) if done else 0.0
        g.update(seen_in_setups=seen, largest_cutter_radius_mm=None if r is None else round(r, 2),
                 cause="wall_hidden" if r is None or (best < 0).mean() > 0.5 else "sharp_internal_corner" if r <= 2 * w else "tool_too_big" if radii and r < min(radii) - 0.75 * w else "rest_missing")


def picture(setup, mesh, block, done, px, path, gouge_tol, leftover_limit):
    """cam_sim3d.deviation_png of the finished part as seen in `setup`: signed 3D distance of its top surface from the part, walls in grey. What lies under other material is not
    in it, and a rim up to a pixel wide where the earlier setups' pixels leave the edge open stays black"""
    hf = stock_top(setup, done, block, px)
    X, Y = np.meshgrid(hf.xc, hf.yc)
    low, D = float(hf.z.min()), np.zeros(hf.z.shape)
    on = hf.z > low + FILM
    P = setup.to_part(np.column_stack([X[on], Y[on], hf.z[on] - 2 * FILM]))
    sure = stock_has(P, block, done)
    P = setup.to_part(np.column_stack([X[on], Y[on], hf.z[on]]))[sure]
    solid = Solid(mesh, block)
    w = np.zeros(int(on.sum()))
    w[sure] = np.where(solid.inside(P), -1.0, 1.0) * solid.dist(P, 20 * max(px, leftover_limit))
    D[on] = w
    E = np.zeros(D.shape, bool)
    E[:, 1:] |= np.abs(np.diff(hf.z, axis=1)) > 3 * px
    E[1:] |= np.abs(np.diff(hf.z, axis=0)) > 3 * px
    return J.deviation_png({"gouge_tol_mm": gouge_tol, "leftover_limit_mm": leftover_limit, "_maps": {
        "signed": D, "dist": D, "edges": E, "gouge": D < -gouge_tol, "left": D > leftover_limit, "stuck": np.zeros(D.shape, bool)}}, path)


# ---------------------------------------------------------------- where a setup may cut

def region(spec, mesh, setup, holes=()):
    """Polygon in the setup's XY from a job's "region", or None. spec: any of "holes": "auto" (every round hole along the setup's axis) or [[x, y, z] in the part
    frame or [x, y] in the setup, ...]; "facets": [[x, y, z], ...] part-frame points, each takes the smooth patch of facets it lies on; "normal": [x, y, z] with
    "within_deg" (10): all facets that face that way; "box": [x0, y0, x1, y1] in the setup; and "grow_mm" round all of it. mesh: part frame. holes: cam3d_parts.find_holes
    of the posed mesh."""
    import shapely
    import trimesh
    if spec is None:
        return None
    bad = set(spec) - {"holes", "facets", "normal", "within_deg", "box", "grow_mm"}
    if bad or not set(spec) & {"holes", "facets", "normal", "box"}:
        raise ValueError(f"region takes holes, facets, normal (within_deg), box, grow_mm; not {sorted(bad)}")
    G, on = [], np.zeros(len(mesh.faces), bool)
    if "box" in spec:
        G.append(shapely.box(*map(float, spec["box"])))
    if "holes" in spec:
        want = [(h["x"], h["y"]) for h in holes] if spec["holes"] == "auto" else [in_setup(p, setup) for p in spec["holes"]]
        for x, y in want:
            r = [0.5 * h["d"] for h in holes if math.dist((h["x"], h["y"]), (x, y)) < 0.05]
            if not r:
                raise ValueError(f"region: no round hole along this setup's axis at {round(x, 3)}, {round(y, 3)}")
            G.append(shapely.Point(x, y).buffer(max(r), quad_segs=32))
    if "normal" in spec:
        n = np.array(spec["normal"], float)
        on |= mesh.face_normals @ (n / np.linalg.norm(n)) > math.cos(math.radians(float(spec.get("within_deg", 10.0))))
    if "facets" in spec:
        adj = mesh.face_adjacency[mesh.face_adjacency_angles < math.radians(12.0)]
        lab = trimesh.graph.connected_component_labels(adj, node_count=len(mesh.faces))
        q = np.array(spec["facets"], float).reshape(-1, 3)
        _, d, f = trimesh.proximity.closest_point_naive(mesh, q)
        if d.max() > 0.5:
            raise ValueError(f"region: point {q[int(np.argmax(d))].tolist()} is {d.max():.2f} mm off the part")
        on |= np.isin(lab, lab[f])
    t = setup.to_setup(mesh.triangles[on])[:, :, :2]
    u, v = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    a = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    G += [g.buffer(1e-4) for g in shapely.polygons(t[np.abs(a) > 1e-6])]
    g = shapely.union_all(G).buffer(float(spec.get("grow_mm", 0.0)), quad_segs=32)
    if g.is_empty:
        raise ValueError("region: nothing of it is seen in this setup")
    return g


def in_setup(p, setup):
    """(x, y) in the setup of a hole given as [x, y] there or as [x, y, z] in the part frame"""
    return tuple(map(float, p)) if len(p) == 2 else tuple(setup.to_setup(p)[:2].tolist())


# ---------------------------------------------------------------- what still holds the part

def holding(mesh, block, done, min_mm=0.5, lattice=2e6):
    """What is left of the block's raw faces in one piece with the part after `done`, on a lattice: -> {"raw_faces_mm2": {"-x": ...}, "through_mm": ...,
    "lattice_mm", "loose_pieces"}. through_mm: thickness, to about a lattice step, that material between the part and the raw faces still has everywhere on some way
    (0: cut free). A report, not a strength check; clamps are not modelled."""
    from scipy.ndimage import distance_transform_edt, label
    block = np.asarray(block, float)
    s, ax = grid_points(block, lattice, 0.2)
    solid = Solid(mesh, block)
    V = _lattice(ax, lambda p: stock_has(p, block, done, sure=False))
    P = _lattice(ax, solid.inside) & V
    six = np.array([[[0, 0, 0], [0, 1, 0], [0, 0, 0]], [[0, 1, 0], [1, 1, 1], [0, 1, 0]], [[0, 0, 0], [0, 1, 0], [0, 0, 0]]])
    step = [float(x[1] - x[0]) if len(x) > 1 else s for x in ax]

    def raw(W):
        """lattice planes at the raw faces that hang together with the part in W"""
        lab, n = label(W, six)
        mine = np.unique(lab[P & W])
        mine = np.isin(lab, mine[mine > 0])
        f = {}
        for c, name in enumerate("xyz"):
            for e, sign in ((0, "-"), (-1, "+")):
                f[sign + name] = float(np.take(mine, e, axis=c).sum()) * step[c - 2] * step[c - 1]
        return f, n
    faces, n = raw(V)
    D = distance_transform_edt(np.pad(V, 1, mode="edge"), sampling=step)[1:-1, 1:-1, 1:-1] - 0.5 * s           # a raw face does not count as a free side
    thick = s if sum(faces.values()) > 0 else 0.0
    for t in (0.5, 1.0, 2.0, 3.0, 5.0, 8.0):
        if thick and 0.5 * t >= 0.5 * s and sum(raw(D >= 0.5 * t)[0].values()) > 0:
            thick = t
    return {"raw_faces_mm2": {k: round(v, 1) for k, v in faces.items()}, "through_mm": round(thick, 2), "pass": thick >= min_mm, "least_mm": min_mm, "lattice_mm": round(s, 3), "loose_pieces": n - 1}
