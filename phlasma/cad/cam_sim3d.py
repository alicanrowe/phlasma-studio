"""The judge for 3-axis programs: replays parsed G-code (cam.parse_gcode moves) with real cutter shapes on a height map and compares the result with the
target. It shares no geometry with any planner: own sweep, own target rasteriser, own distance to surface, own reachability (core cl_surface is not used).
Simulation only, nothing cut.

Sweep. Every pixel centre gets the exact minimum over the move of tip z + cutter profile(distance to axis). On a line that is a convex problem: closed form
for flat and ball, Newton with a convexity certificate (1e-7 mm) for bull. Level arcs are closed form. Helical arcs (and spirals, start radius != end
radius) are replaced by chords with sagitta <= sweep_tol. Sweep error: `Sim3.sweep_bound` mm, lateral. Between pixel centres nothing is seen: see `hidden` in verdict().

Time order. Each move is tested against the stock as it is at that moment: rapids against material, shank and holder against material and the finished target.
A falling move is cut into 0.5 mm Z slices so that the holder is not tested against material the same move has already removed.

Fair walls. A pixel's error is the 3D distance from its stock point to the target surface (mesh triangles; for a HeightField target the triangulated
pixel centres, whose walls are one pixel wide), not the height difference. `band` is the lateral tolerance on surfaces steeper than 60 deg.

Limits: no undercuts (reported as such), no tool deflection or runout, straight coordinated rapids (some controllers dog-leg), drill points flat, loose
offcuts stay in place, tip positions in the work frame (no tool length or offset registers), stock outside the grid is not there.

Approach and machine-zero moves (flags set by posts.read_back): judged where the work frame gives their height, else counted in a note."""
from __future__ import annotations

import dataclasses
import math
import re
import struct
import zlib
from dataclasses import dataclass, field

import numba as nb
import numpy as np

from .cam import kienzle_kc, parse_gcode
from .cam3d_core import NOTE, HeightField, grid_for

KINDS = ("rapid", "shank", "holder", "centre_plunge", "flute")       # per-move checks done in the replay, in this order
STEEP_NZ = 0.5                                                       # surface normal |nz| below this (steeper than 60 deg) is judged with `band`
_G_OK = {0, 1, 2, 3, 4, 17, 20, 21, 40, 43, 49, 54, 80, 81, 83, 90, 94, 98, 99}    # what parse_gcode plus this replay treat correctly
_BLK = 16
VERT = 1e-7                                                          # horizontal length below this (mm): a straight plunge


# ---------------------------------------------------------------- swept cutter, one pixel

@nb.njit(cache=True, inline="always")
def _prof(rho, rf, rc):
    q = rho - rf
    if q <= 0.0 or rc <= 0.0:
        return 0.0
    q = min(q, rc)
    return rc - math.sqrt(rc * rc - q * q)


@nb.njit(cache=True)
def _slope(w, m, d2, rf, rc):
    """first and second derivative in w of m w + P(sqrt(d2 + w^2)) for a corner radius rc around a flat of radius rf"""
    rho = math.sqrt(d2 + w * w)
    q = min(rho - rf, rc)
    if q <= 0.0:
        return m, 0.0
    c = math.sqrt(max(rc * rc - q * q, 1e-24))
    return m + q / c * w / rho, rc * rc / (c * c * c) * (w / rho) ** 2 + q / c * d2 / rho ** 3


@nb.njit(cache=True)
def _bull_w(m, d2, rf, rc, lo, hi):
    """argmin over lo..hi of that convex function: an end, else Newton kept inside a shrinking bracket until convexity bounds the error by 1e-7 mm"""
    if _slope(lo, m, d2, rf, rc)[0] >= 0:
        return lo
    if _slope(hi, m, d2, rf, rc)[0] <= 0:
        return hi
    w = 0.5 * (lo + hi)
    for _ in range(80):
        f, g = _slope(w, m, d2, rf, rc)
        if f > 0:
            hi = w
        else:
            lo = w
        if abs(f) * (hi - lo) < 1e-7:
            break
        t = w - f / g if g > 0 else lo
        w = t if lo < t < hi else 0.5 * (lo + hi)
    return w


# primitive p: [kind, zmin, ax, ay, az, bx, by, bz, ex, ey, L, slope] (line, kind 0) or [1, z, ax, ay, z, bx, by, z, cx, cy, ra, dir, sweep] (level arc)
@nb.njit(cache=True)
def _hit(p, x, y, R, rf, rc, hh):
    """(lowest cutter height over the pixel, tip z then, nearest axis distance); inf when out of reach or not below hh"""
    none = (np.inf, 0.0, np.inf)
    dx, dy = x - p[2], y - p[3]
    lim = R + 1e-9
    if p[0] == 0.0:
        L = p[10]
        if L < VERT:
            rho = math.sqrt(dx * dx + dy * dy)
            return (p[1] + _prof(rho, rf, rc), p[1], rho) if rho <= lim else none
        d = dx * p[9] - dy * p[8]
        hw2 = lim * lim - d * d
        if hw2 < 0:
            return none
        s, hw, m, d2 = dx * p[8] + dy * p[9], math.sqrt(hw2), p[11], d * d
        lo, hi = max(-s, -hw), min(L - s, hw)
        if lo > hi:
            return none
        w = min(max(0.0, lo), hi)
        near = math.sqrt(d2 + w * w)
        if p[1] + _prof(near, rf, rc) >= hh:
            return none
        if m != 0.0:
            if rc > 0.0 and rf > 0.0:
                w = _bull_w(m, d2, rf, rc, lo, hi)
            else:
                v = hw if rc <= 0.0 else abs(m) * math.sqrt(max(rc * rc - d2, 0.0) / (1.0 + m * m))
                w = min(max(-v if m > 0 else v, lo), hi)
        tip = p[4] + m * (s + w)
        return tip + _prof(math.sqrt(d2 + w * w), rf, rc), tip, near
    cx, cy = p[8], p[9]
    qx, qy = x - cx, y - cy
    rp, ra = math.sqrt(qx * qx + qy * qy), p[10]
    if abs(rp - ra) > lim:
        return none
    if _in_sector(p, qx, qy):
        near = abs(rp - ra)
    else:
        near = math.sqrt(min(dx * dx + dy * dy, (x - p[5]) ** 2 + (y - p[6]) ** 2))
        if near > lim:
            return none
    return p[1] + _prof(near, rf, rc), p[1], near


@nb.njit(cache=True)
def _in_sector(p, qx, qy):
    if p[12] >= 2 * math.pi - 1e-12:
        return True
    ax, ay, bx, by, s = p[2] - p[8], p[3] - p[9], p[5] - p[8], p[6] - p[9], p[11]
    a, b = (ax * qy - ay * qx) * s >= 0, (qx * by - qy * bx) * s >= 0
    return (a and b) if p[12] <= math.pi else (a or b)


@nb.njit(cache=True)
def _box(p):
    x0, x1, y0, y1 = min(p[2], p[5]), max(p[2], p[5]), min(p[3], p[6]), max(p[3], p[6])
    if p[0] == 1.0:
        r = p[10]
        if _in_sector(p, r, 0.0):
            x1 = p[8] + r
        if _in_sector(p, -r, 0.0):
            x0 = p[8] - r
        if _in_sector(p, 0.0, r):
            y1 = p[9] + r
        if _in_sector(p, 0.0, -r):
            y0 = p[9] - r
    return x0, y0, x1, y1


@nb.njit(cache=True)
def _line(p, ax, ay, az, bx, by, bz):
    L = math.hypot(bx - ax, by - ay)
    p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[10] = 0.0, min(az, bz), ax, ay, az, bx, by, bz, L
    if L >= VERT:
        p[8], p[9], p[11] = (bx - ax) / L, (by - ay) / L, (bz - az) / L
    else:
        p[8], p[9], p[11] = 1.0, 0.0, 0.0


# ---------------------------------------------------------------- replay

@nb.njit(cache=True)
def _span(lo, hi, o, px, n):
    return max(0, int(math.ceil((lo - o) / px - 0.5 - 1e-9))), min(n - 1, int(math.floor((hi - o) / px - 0.5 + 1e-9)))


@nb.njit(cache=True)
def _note(ev, k, pen, x, y, z):
    if pen > ev[k, 0]:
        ev[k, 0], ev[k, 1], ev[k, 2], ev[k, 3] = pen, x, y, z


@nb.njit(cache=True)
def _carve(h, und, last, x0, y0, px, p, R, rf, rc, floor, tol, idx, rapid, flute, ev):
    """lower the stock to the swept cutter; returns the removed height sum and the deepest axial engagement; notes rapid and flute-length events. und: see _step"""
    ny, nx = h.shape
    bx0, by0, bx1, by1 = _box(p)
    i0, i1 = _span(bx0 - R, bx1 + R, x0, px, nx)
    j0, j1 = _span(by0 - R, by1 + R, y0, px, ny)
    tot, ap = 0.0, 0.0
    for j in range(j0, j1 + 1):
        y = y0 + (j + 0.5) * px
        for i in range(i0, i1 + 1):
            hh = h[j, i]
            if hh <= p[1] or hh <= floor:
                continue
            x = x0 + (i + 0.5) * px
            z, tip, near = _hit(p, x, y, R, rf, rc, hh)
            z = max(z, floor)
            if z >= hh:
                continue
            h[j, i] = z
            last[j, i] = idx
            tot += hh - z
            if hh - z > tol and near <= R - tol:
                ap = max(ap, hh - tip)
                if rapid:
                    _note(ev, 0, hh - z, x, y, z)
                elif hh - tip > flute + tol:
                    w = hh - tip
                    if und.size:
                        w = min(w, hh - und[j, i])
                    if w > flute + tol:
                        _note(ev, 4, w - flute, x, y, tip)
    return tot, ap


@nb.njit(cache=True)
def _core(h, x0, y0, px, p, rcore, rf, rc, floor, tol, ev):
    """material under the non-cutting centre of a steeply falling move"""
    ny, nx = h.shape
    bx0, by0, bx1, by1 = _box(p)
    i0, i1 = _span(bx0 - rcore, bx1 + rcore, x0, px, nx)
    j0, j1 = _span(by0 - rcore, by1 + rcore, y0, px, ny)
    for j in range(j0, j1 + 1):
        for i in range(i0, i1 + 1):
            x, y = x0 + (i + 0.5) * px, y0 + (j + 0.5) * px
            z = max(_hit(p, x, y, rcore, rf, rc, np.inf)[0], floor)
            if h[j, i] - z > tol:
                _note(ev, 3, h[j, i] - z, x, y, z)


@nb.njit(cache=True)
def _bodies(h, T, bmax, x0, y0, px, p, bod, nbod, floor, tol, ev):
    """shank and holder cylinders against max(stock, target). bmax holds block maxima from some earlier moment: stock only falls, so they stay upper
    bounds, and a block is refreshed only when its old maximum reaches the body."""
    ny, nx = h.shape
    bx0, by0, bx1, by1 = _box(p)
    for k in range(nbod):
        zl, R = bod[k, 0], bod[k, 1]
        zlow = p[1] + zl
        i0, i1 = _span(bx0 - R, bx1 + R, x0, px, nx)
        j0, j1 = _span(by0 - R, by1 + R, y0, px, ny)
        for bj in range(j0 // _BLK, j1 // _BLK + 1 if j1 >= j0 else 0):
            for bi in range(i0 // _BLK, i1 // _BLK + 1 if i1 >= i0 else 0):
                if bmax[bj, bi] <= zlow + tol:
                    continue
                ja, jb, ia, ib = bj * _BLK, min(ny, bj * _BLK + _BLK), bi * _BLK, min(nx, bi * _BLK + _BLK)
                mx = -np.inf
                for j in range(ja, jb):
                    for i in range(ia, ib):
                        mx = max(mx, h[j, i], T[j, i])
                bmax[bj, bi] = mx
                kind = int(bod[k, 2])
                if mx <= zlow + max(tol, ev[kind, 0]):                 # cannot be worse than what this move already has
                    continue
                for j in range(max(ja, j0), min(jb, j1 + 1)):
                    y = y0 + (j + 0.5) * px
                    for i in range(max(ia, i0), min(ib, i1 + 1)):
                        mm = max(h[j, i], T[j, i])
                        if mm <= zlow + max(tol, ev[kind, 0]) or mm <= floor:
                            continue
                        x = x0 + (i + 0.5) * px
                        z = _hit(p, x, y, R, R, 0.0, np.inf)[0] + zl
                        if mm - z > tol:
                            _note(ev, kind, mm - z, x, y, z)


@nb.njit(cache=True)
def _step(h, und, last, T, bmax, x0, y0, px, p, tl, bod, nbod, floor, tol, idx, rapid, ev, res):
    """und: height under which a column is empty, or an array without pixels. Only a move straight down may count on it: there the flutes have passed through a thin skin
    before the neck gets to it, and no more than the skin is ever in them. A move sideways or down a ramp brings the neck against the skin: the full depth counts"""
    R, rf, rc, flute, core, tanp = tl[0], tl[1], tl[2], tl[3], tl[4], tl[5]
    vertical = p[0] == 0.0 and p[10] < VERT
    if core > 0 and p[0] == 0.0 and not rapid and p[7] < p[4] and (vertical or -p[11] >= tanp):
        _core(h, x0, y0, px, p, core, rf, rc, floor, tol, ev)
    if not vertical:                                                # the shank arrives with the flutes, the holder ahead of them: test the uncut stock
        _bodies(h, T, bmax, x0, y0, px, p, bod, nbod, floor, tol, ev)
    v, ap = _carve(h, und if vertical else und[:0], last, x0, y0, px, p, R, rf, rc, floor, tol, idx, rapid, flute, ev)
    if vertical:                                                    # straight down: the flutes open the hole before the shank enters it
        _bodies(h, T, bmax, x0, y0, px, p, bod, nbod, floor, tol, ev)
    res[0] += v
    res[1] = max(res[1], ap)


@nb.njit(cache=True)
def _chords(sw, r, tol):
    return max(1, int(math.ceil(sw / (2 * math.acos(max(1.0 - tol / max(r, 1e-9), 0.0))))) if r > tol else 8)


@nb.njit(cache=True)
def _run(M, tl, bod, nbod, h, und, last, T, x0, y0, px, floor, tol, sweep_tol, ev, res):
    """M rows: type (0 rapid, 1 line, 2 arc), tool row (-1 = skip), start xyz, end xyz, cx, cy, dir (+1 ccw), sweep, r_start, r_end"""
    ny, nx = h.shape
    bmax = np.full((ny // _BLK + 1, nx // _BLK + 1), np.inf)
    p = np.zeros(13)
    for n in range(M.shape[0]):
        q, k = M[n], int(M[n, 1])
        if k < 0:
            continue
        a = (h, und, last, T, bmax, x0, y0, px, p, tl[k], bod[k], nbod[k], floor, tol, n, q[0] == 0.0, ev[n], res[n])
        if q[0] < 2:
            c = 1
            if q[7] < q[4] and math.hypot(q[5] - q[2], q[6] - q[3]) >= VERT:
                c = max(1, int(math.ceil((q[4] - q[7]) / 0.5)))
            for i in range(c):
                u, v = i / c, (i + 1) / c
                _line(p, q[2] + u * (q[5] - q[2]), q[3] + u * (q[6] - q[3]), q[4] + u * (q[7] - q[4]),
                      q[2] + v * (q[5] - q[2]), q[3] + v * (q[6] - q[3]), q[4] + v * (q[7] - q[4]))
                _step(*a)
        elif abs(q[7] - q[4]) < 1e-12 and abs(q[13] - q[12]) <= 2e-4:
            p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7] = 1.0, q[4], q[2], q[3], q[4], q[5], q[6], q[7]
            p[8], p[9], p[10], p[11], p[12] = q[8], q[9], 0.5 * (q[12] + q[13]), q[10], q[11]
            _step(*a)
        else:
            c = _chords(q[11], max(q[12], q[13]), sweep_tol)
            a0 = math.atan2(q[3] - q[9], q[2] - q[8])
            X, Y, Z = q[2], q[3], q[4]
            for i in range(1, c + 1):
                t = i / c
                r, w = q[12] + t * (q[13] - q[12]), a0 + q[10] * q[11] * t
                X1, Y1, Z1 = q[8] + r * math.cos(w), q[9] + r * math.sin(w), q[4] + t * (q[7] - q[4])
                if i == c:
                    X1, Y1 = q[5], q[6]
                _line(p, X, Y, Z, X1, Y1, Z1)
                _step(*a)
                X, Y, Z = X1, Y1, Z1


@nb.njit(cache=True)
def _rdist(x, y, b):
    return math.hypot(max(b[0] - x, x - b[3], 0.0), max(b[1] - y, y - b[4], 0.0))


@nb.njit(cache=True)
def _seg_fixture(a, e, R, zl, b):
    """depth of a cylinder (radius R, bottom tip + zl) below the top of box b along a segment, and the parameter: distance to a rectangle is convex in t"""
    def at(t):
        return _rdist(a[0] + t * (e[0] - a[0]), a[1] + t * (e[1] - a[1]), b)
    lo, hi = 0.0, 1.0
    for _ in range(60):
        u, v = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        if at(u) <= at(v):
            hi = v
        else:
            lo = u
    tm = 0.5 * (lo + hi)
    for t in (0.0, 1.0):
        if at(t) < at(tm):
            tm = t
    if at(tm) >= R:
        return 0.0, 0.0
    t = 0.0 if a[2] <= e[2] else 1.0                                # the low end, pulled back to where the cylinder still overlaps the box
    if at(t) >= R:
        g = tm
        for _ in range(50):
            m = 0.5 * (g + t)
            if at(m) < R:
                g = m
            else:
                t = m
        t = g
    return b[5] - (a[2] + t * (e[2] - a[2]) + zl), t


@nb.njit(cache=True)
def _fixtures(M, tl, bod0, nbod, boxes, tol, sweep_tol, out):
    a, e = np.zeros(3), np.zeros(3)
    for n in range(M.shape[0]):
        q, k = M[n], int(M[n, 1])
        if k < 0:
            continue
        rmax = tl[k, 0]
        for c in range(nbod[k]):
            rmax = max(rmax, bod0[k, c, 1])
        for f in range(boxes.shape[0]):
            b, g = boxes[f], rmax
            if min(q[4], q[7]) >= b[5]:
                continue
            if q[0] == 2:
                if _rdist(q[8], q[9], b) > max(q[12], q[13]) + g:
                    continue
            elif min(q[2], q[5]) > b[3] + g or max(q[2], q[5]) < b[0] - g or min(q[3], q[6]) > b[4] + g or max(q[3], q[6]) < b[1] - g:
                continue
            c = _chords(q[11], max(q[12], q[13]), sweep_tol) if q[0] == 2 else 1
            a0 = math.atan2(q[3] - q[9], q[2] - q[8])
            a[:] = q[2:5]
            for i in range(1, c + 1):
                if i == c:
                    e[:] = q[5:8]
                else:
                    t = i / c
                    r, w = q[12] + t * (q[13] - q[12]), a0 + q[10] * q[11] * t
                    e[0], e[1], e[2] = q[8] + r * math.cos(w), q[9] + r * math.sin(w), q[4] + t * (q[7] - q[4])
                for s in range(-1, nbod[k]):
                    R, zl = (tl[k, 0], 0.0) if s < 0 else (bod0[k, s, 1], bod0[k, s, 0])
                    d, t = _seg_fixture(a, e, R, zl, b)
                    if d > tol and d > out[n, 0]:
                        out[n, 0], out[n, 1], out[n, 2], out[n, 3] = d, a[0] + t * (e[0] - a[0]), a[1] + t * (e[1] - a[1]), a[2] + t * (e[2] - a[2])
                        out[n, 4], out[n, 5] = f, s
                a[:] = e


@dataclass
class Sim3:
    hf: HeightField                  # stock after the program
    stock: HeightField               # stock before
    floor: float                     # underside of the stock (-inf = unknown)
    moves: list
    tools: dict
    target: object                   # Target or None
    last: np.ndarray                 # index of the move that last cut each pixel (-1 = never)
    vol: np.ndarray                  # mm^3 per move
    ap: np.ndarray                   # deepest axial engagement per move, mm
    time_s: np.ndarray               # length / feed per cutting move, nan for rapids
    events: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    sweep_bound: float = 0.0
    contact_tol: float = 0.0


def box_stock(box, px):
    """(x0, y0, z0, x1, y1, z1) -> height field; pixels whose centre is outside the box are empty (z0)"""
    x0, y0, z0, x1, y1, z1 = map(float, box)
    gx, gy, nx, ny = grid_for((x0, y0, x1, y1), px)
    hf = HeightField(gx, gy, px, np.full((ny, nx), z1))
    hf.z[:, hf.xc > x1] = z0
    hf.z[hf.yc > y1] = z0
    return hf


def _arc_sweep(m):
    c, s, e = m["center"], m["start"], m["end"]
    d = -1.0 if m["cw"] else 1.0
    sw = (d * (math.atan2(e[1] - c[1], e[0] - c[0]) - math.atan2(s[1] - c[1], s[0] - c[0]))) % (2 * math.pi)
    full = math.dist(s[:2], e[:2]) < 1e-9 or sw < 1e-12
    return d, 2 * math.pi if full else sw


def _approach(i, m, q, high, errors, event, prev, top, limits):
    """A move whose start is not fully known in work coordinates, or a retract to machine zero. Judged as far as the known part goes: coming in sideways from
    anywhere is allowed only above everything (`high`), straight down or up is replayed (row q). Returns 1 if it runs at, or ends at, a height nobody can
    know here."""
    s, e, (kx, ky, kz) = m["start"], m["end"], m.get("known", (True, True, True))
    if prev is not None and m.get("tool") != prev and s[2] < top - 1e-9:
        event(i, "toolchange", top - s[2], s)
    side = math.dist(s[:2], e[:2]) > 1e-9 or not (kx and ky)
    if m.get("machine") and kx and ky and kz:
        return 1                                                    # straight up from a known place: replayed, but where it ends is the machine's affair
    if m.get("machine") or (m.get("high") and not kz and e[2] == s[2]):
        q[1] = -1
        return 1
    if not kz and e[2] == s[2]:
        errors.append(f"line {m.get('line')}: travel in XY before the height is known")
        q[1] = -1
    elif side:
        q[1] = -1
        if e[2] < high - 1e-9:
            errors.append(f"line {m.get('line')}: arrives at Z{e[2]:g} from an unknown place, below Z{high:g}, the highest stock or fixture")
    else:
        q[4] = max(q[4], high + 1.0)                                # straight down from the top
    if limits is not None:
        over = [limits[0] - e[0], limits[1] - e[1], limits[2] - e[2], e[0] - limits[3], e[1] - limits[4], e[2] - limits[5]]
        known = (kx or e[0] != s[0], ky or e[1] != s[1], True) * 2     # an axis that has no known place yet is not held against its limit
        over = [v if k else -1.0 for v, k in zip(over, known)]
        if max(over) > 1e-6:
            event(i, "limits", max(over), e)
    return 0


def simulate3(moves, tools, stock, *, px=None, bottom=None, target=None, limits=None, table_z=None, fixtures=(), non_center_cutting=(), plunge_deg=45.0,
              contact_tol=0.005, clearance=0.0, sweep_tol=5e-4, arc_tol=0.01, under=None):
    """Replay. moves: output of cam.parse_gcode (or its move list); tools: {id: Tool3}; stock: HeightField, or box (x0, y0, z0, x1, y1, z1) with px.
    bottom: underside of a HeightField stock (cuts below it are air); leave it out and everything below counts. target: mesh / triangles / HeightField the
    shank and holder must also miss. limits: (xmin, ymin, zmin, xmax, ymax, zmax) for the tip. fixtures: boxes, tested with the cutter as a full cylinder.
    non_center_cutting: tool ids (or Tool attribute center_cutting=False; attribute core_r, default 0.3 r, this module's own choice) that must not
    fall steeper than plunge_deg onto material under their centre. contact_tol: overlap (radial and axial) below this is not contact.
    clearance: extra radius on shank and holder. A shank as wide as the cutter counts as rubbing when material above the flutes is within one pixel.
    under: array like stock.z, the height under which a column holds no stock at all (an earlier setup came from below). It counts in the flute check of moves
    straight down only, which otherwise takes the stock for solid down to the tip."""
    errors, notes = [], []
    if isinstance(moves, dict):
        errors += [str(e) for e in moves.get("errors", [])]
        for tid, h in moves.get("tools", {}).items():
            t = tools.get(tid)
            kind = {"endmill": "flat"}
            if t is not None and (abs(t.d - h["d"]) > 1e-3 or kind.get(t.kind, t.kind) != kind.get(h["kind"], h["kind"])):
                errors.append(f"T{tid}: program header says D={h['d']} {h['kind']}, tool table says D={t.d} {t.kind}")
        moves = moves["moves"]
    given, own, moves = moves, [], list(moves)
    if any("before" in m or "after" in m for m in moves):           # approach and machine-zero moves, see posts.read.program_moves: replayed in their place,
        moves = []                                                  # booked on the move they hang on, so that indices stay those of the list that came in
        for i, m in enumerate(given):
            q = [*m.get("before", ()), m, *m.get("after", ())]
            moves += q
            own += [i] * len(q)
    if not isinstance(stock, HeightField):
        if px is None:
            raise ValueError("a box stock needs px")
        bottom = float(stock[2]) if bottom is None else bottom
        stock = box_stock(stock, px)
    px, floor = stock.px, -np.inf if bottom is None else float(bottom)
    tg = None if target is None else as_target(target, stock, floor)
    ids = sorted(tools)
    nb_ = np.array([len(tools[i].body()) for i in ids], np.int64).reshape(-1)
    tl = np.zeros((max(1, len(ids)), 6))
    bod = np.zeros((len(tl), int(nb_.max(initial=0)) + 1, 3))
    bod0 = bod.copy()
    for k, i in enumerate(ids):
        t = tools[i]
        if t.kind not in ("flat", "endmill", "bull", "ball", "drill"):
            raise ValueError(f"tool {i}: no profile for kind {t.kind}")
        if t.r < 3 * px:
            notes.append(f"T{i}: radius {t.r} is under 3 pixels ({px} mm): use a finer grid")
        if t.kind == "drill":
            notes.append(f"T{i}: drill point modelled flat")
        core = 0.0
        if i in non_center_cutting or not getattr(t, "center_cutting", True):
            core = max(float(0.3 * t.r if getattr(t, "core_r", None) is None else t.core_r), 0.75 * px)
        tl[k] = t.r, t.r - t.corner_r, t.corner_r, t.flute_len, core, math.tan(math.radians(plunge_deg))
        for b, (zl, r, name) in enumerate(t.body()):
            rub = name == "shank" and r >= t.r - contact_tol
            bod[k, b] = zl, r + clearance + (px if rub else -contact_tol), KINDS.index(name)
            bod0[k, b] = zl, r + clearance, KINDS.index(name)
    top = float(stock.z.max())
    n = len(moves)
    M, secs, events, mism, prev = np.zeros((n, 14)), np.full(n, np.nan), [], 0.0, None

    def event(i, kind, pen, pos, **kw):
        m = moves[i]
        events.append(dict({"check": kind, "move": i, "line": m.get("line"), "type": m["type"], "tool": m.get("tool"), "tag": m.get("tag"),
                            "pos": [round(float(v), 4) for v in pos], "depth_mm": round(float(pen), 4)}, **kw))

    row, high, unseen = {t: k for k, t in enumerate(ids)}, max([top] + [float(b[5]) for b in fixtures]), 0
    odd = set()
    for i, m in enumerate(moves):
        s, e, tid = m["start"], m["end"], m.get("tool")
        if m["type"] not in ("rapid", "line", "arc"):
            raise ValueError(f"move {i}: type {m['type']} (give parsed G-code, cycles expanded)")
        k = row.get(tid, -1)
        q = M[i]
        q[0], q[1], q[2:5], q[5:8] = ("rapid", "line", "arc").index(m["type"]), k, s, e
        if i == 0 and m["type"] == "rapid" and tuple(s) == (0.0, 0.0, 0.0) and tuple(e[:2]) == (0.0, 0.0) and e[2] > 0:
            notes.append("first move is a retract from an unknown position: not judged")
            q[1] = -1
            continue
        if m.get("approach") or m.get("machine"):
            unseen += _approach(i, m, q, high, errors, event, prev, top, limits)
            prev = tid if tid is not None else prev
            continue
        if k < 0 and (tid is not None or m["type"] != "rapid" or min(s[2], e[2]) < top):
            errors.append(f"line {m.get('line')}: tool {tid} is not in the tool table")
        if prev is not None and tid != prev and s[2] < top - 1e-9:
            event(i, "toolchange", top - s[2], s)
        prev = tid if tid is not None else prev
        length = math.dist(s, e)
        zlo, xy = min(s[2], e[2]), (min(s[0], e[0]), min(s[1], e[1]), max(s[0], e[0]), max(s[1], e[1]))
        if m["type"] == "arc":
            c = m["center"]
            rs, re_ = math.dist(s[:2], c), math.dist(e[:2], c)
            q[8:10] = c
            q[10], q[11] = _arc_sweep(m)
            q[12:14] = rs, re_
            length = math.hypot(0.5 * (rs + re_) * q[11], e[2] - s[2])
            if abs(rs - re_) > arc_tol:
                errors.append(f"line {m.get('line')}: arc start radius {rs:.4f} and end radius {re_:.4f} differ: a controller may refuse it")
            elif abs(rs - re_) <= 2e-4:
                mism = max(mism, 0.5 * abs(rs - re_))
            p = np.zeros(13)
            p[0], p[2], p[3], p[5], p[6], p[8], p[9], p[10], p[11], p[12] = 1, s[0], s[1], e[0], e[1], c[0], c[1], max(rs, re_), q[10], q[11]
            xy = _box(p)
        if m["type"] != "rapid":
            f = m.get("feed")
            if not f or f <= 0:
                errors.append(f"line {m.get('line')}: cutting move without feed")
            else:
                secs[i] = 60.0 * length / f
            if "rpm" in m and not m["rpm"]:
                errors.append(f"line {m.get('line')}: cutting move with the spindle speed unset")
            elif m.get("rpm") and k >= 0 and tools[tid].vc_m_min > 0 and abs(m["rpm"] / tools[tid].rpm - 1) > 0.01 and (tid, m["rpm"]) not in odd:
                odd.add((tid, m["rpm"]))
                errors.append(f"line {m.get('line')}: T{tid} cuts at S{m['rpm']:g}, its tool table entry gives S{tools[tid].rpm:.0f}")
        if limits is not None:
            over = [limits[0] - xy[0], limits[1] - xy[1], limits[2] - zlo, xy[2] - limits[3], xy[3] - limits[4], max(s[2], e[2]) - limits[5]]
            if max(over) > 1e-6:
                event(i, "limits", max(over), e, axis=("X-", "Y-", "Z-", "X+", "Y+", "Z+")[int(np.argmax(over))])
        if table_z is not None and zlo < table_z - 1e-6:
            event(i, "table", table_z - zlo, s if s[2] < e[2] else e)
    if not any(m["type"] != "rapid" for m in moves):
        errors.append("no cutting moves")
    elif moves[-1]["end"][2] < top - 1e-9:
        errors.append(f"program ends at Z {moves[-1]['end'][2]}, below the stock top {top}: no final retract")
    if unseen:
        notes.append(f"{unseen} moves go to or run at machine zero or tool change height, which is unknown here and not judged: it must clear Z{high:g}, the highest "
                     "stock or fixture, with the longest tool in the spindle")
    h, last = np.array(stock.z, float), np.full(stock.z.shape, -1, np.int64)
    ev, res = np.zeros((n, len(KINDS), 4)), np.zeros((n, 2))
    T = np.full_like(h, -np.inf) if tg is None else tg.T
    _run(M, tl, bod, nb_, h, np.zeros((0, 0)) if under is None else np.ascontiguousarray(under, dtype=float), last, T, stock.x0, stock.y0, px, floor, contact_tol, sweep_tol, ev, res)
    for i, k in np.argwhere(ev[:, :, 0] > 0):
        event(int(i), KINDS[k], ev[i, k, 0], ev[i, k, 1:])
    if len(fixtures):
        out = np.zeros((n, 6))
        _fixtures(M, tl, bod0, nb_, np.array(fixtures, float).reshape(-1, 6), contact_tol, sweep_tol, out)
        for i in np.flatnonzero(out[:, 0] > 0):
            part = "cutter" if out[i, 5] < 0 else KINDS[int(bod0[int(M[i, 1]), int(out[i, 5]), 2])]
            event(int(i), "fixture", out[i, 0], out[i, 1:4], fixture=int(out[i, 4]), part=part)
    events.sort(key=lambda d: d["move"])
    chords = any(m["type"] == "arc" and (abs(m["start"][2] - m["end"][2]) >= 1e-12 or abs(q[12] - q[13]) > 2e-4) for m, q in zip(moves, M))
    vol, ap = res[:, 0] * px * px, res[:, 1]
    if own:
        own = np.array(own)
        main, last = np.array([m is given[i] for m, i in zip(moves, own)]), np.where(last >= 0, own[last], -1)
        vol, secs, deep = np.bincount(own, vol, len(given)), secs[main], np.zeros(len(given))
        np.maximum.at(deep, own, ap)
        ap = deep
        for e in events:
            e["move"] = int(own[e["move"]])
    return Sim3(stock.like(h), stock, floor, given, tools, tg, last, vol, ap, secs, events, errors, notes,
                max(1e-6, mism, sweep_tol if chords else 0.0), contact_tol)


# ---------------------------------------------------------------- target surface: own raster, distance to triangles

@dataclass
class Target:
    T: np.ndarray                    # top of the target at pixel centres, `floor` where there is none
    tri: np.ndarray                  # facets that can be seen from above, and walls
    sampled: bool                    # True: made from a HeightField, walls known to one pixel
    undercut_mm2: float = 0.0


@nb.njit(cache=True)
def _top(tri, x0, y0, px, T):
    """highest triangle point over each pixel centre, edge-function rasteriser (edges inclusive)"""
    ny, nx = T.shape
    for t in range(tri.shape[0]):
        a, b, c = tri[t, 0], tri[t, 1], tri[t, 2]
        area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(area) < 1e-14:
            continue
        i0, i1 = _span(min(a[0], b[0], c[0]), max(a[0], b[0], c[0]), x0, px, nx)
        j0, j1 = _span(min(a[1], b[1], c[1]), max(a[1], b[1], c[1]), y0, px, ny)
        for j in range(j0, j1 + 1):
            y = y0 + (j + 0.5) * px
            for i in range(i0, i1 + 1):
                x = x0 + (i + 0.5) * px
                wa = ((b[0] - x) * (c[1] - y) - (b[1] - y) * (c[0] - x)) / area
                wb = ((c[0] - x) * (a[1] - y) - (c[1] - y) * (a[0] - x)) / area
                wc = 1.0 - wa - wb
                if wa >= -1e-9 and wb >= -1e-9 and wc >= -1e-9:
                    T[j, i] = max(T[j, i], wa * a[2] + wb * b[2] + wc * c[2])


def as_target(target, grid, floor=-np.inf):
    """mesh (.triangles), triangles (n, 3, 3) wound counter-clockwise seen from outside, or a HeightField on the same grid"""
    if isinstance(target, Target):
        return target
    if isinstance(target, HeightField):
        if target.z.shape != grid.z.shape or max(abs(target.x0 - grid.x0), abs(target.y0 - grid.y0), abs(target.px - grid.px)) > 1e-9:
            raise ValueError("target height field is not on the stock grid")
        X, Y = np.meshgrid(target.xc, target.yc)
        P = np.stack([X, Y, target.z], -1)
        a, b, c, d = P[:-1, :-1], P[:-1, 1:], P[1:, 1:], P[1:, :-1]
        return Target(np.array(target.z, float), np.concatenate([np.stack(q, 2).reshape(-1, 3, 3) for q in ((a, b, c), (a, c, d))]), True)
    tri = np.ascontiguousarray(getattr(target, "triangles", target), dtype=np.float64)
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(nrm, axis=1)
    tri, nrm, ln = tri[ln > 1e-14], nrm[ln > 1e-14], ln[ln > 1e-14]
    nz = nrm[:, 2] / ln
    T = np.full(grid.z.shape, -np.inf)
    _top(tri, grid.x0, grid.y0, grid.px, T)
    up, seen = np.full_like(T, -np.inf), tri[nz > -1e-6]
    _top(seen, grid.x0, grid.y0, grid.px, up)
    if (up < T - 1e-6).any():
        raise ValueError("triangles seen from above face down: fix the winding (counter-clockwise from outside)")
    low = tri[:, :, 2].min()
    under = (nz < -1e-3) & (tri[:, :, 2].mean(1) > low + 1e-6)
    base = floor if np.isfinite(floor) else low
    return Target(np.where(np.isfinite(T), T, base), seen, False, float(0.5 * ln[under].sum()))


@nb.njit(cache=True)
def _pt_seg(wx, wy, wz, dx, dy, dz):
    t = min(max((wx * dx + wy * dy + wz * dz) / (dx * dx + dy * dy + dz * dz), 0.0), 1.0)
    return (wx - t * dx) ** 2 + (wy - t * dy) ** 2 + (wz - t * dz) ** 2


@nb.njit(cache=True)
def _pt_tri(px, py, pz, q, far):
    """squared distance from a point to triangle q (3, 3): inside the prism -> plane, else the nearest edge; inf when its bounding box is beyond far"""
    ax, ay, az, bx, by, bz, cx, cy, cz = q[0, 0], q[0, 1], q[0, 2], q[1, 0], q[1, 1], q[1, 2], q[2, 0], q[2, 1], q[2, 2]
    ex = max(min(ax, bx, cx) - px, px - max(ax, bx, cx), 0.0)
    ey = max(min(ay, by, cy) - py, py - max(ay, by, cy), 0.0)
    ez = max(min(az, bz, cz) - pz, pz - max(az, bz, cz), 0.0)
    if ex * ex + ey * ey + ez * ez > far:
        return np.inf
    ux, uy, uz, vx, vy, vz, wx, wy, wz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az, px - ax, py - ay, pz - az
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    n2 = nx * nx + ny * ny + nz * nz
    g = ((uy * wz - uz * wy) * nx + (uz * wx - ux * wz) * ny + (ux * wy - uy * wx) * nz) / n2
    k = ((wy * vz - wz * vy) * nx + (wz * vx - wx * vz) * ny + (wx * vy - wy * vx) * nz) / n2
    if g >= 0 and k >= 0 and g + k <= 1:
        return (wx * nx + wy * ny + wz * nz) ** 2 / n2
    return min(_pt_seg(wx, wy, wz, ux, uy, uz), _pt_seg(wx, wy, wz, vx, vy, vz), _pt_seg(px - bx, py - by, pz - bz, cx - bx, cy - by, cz - bz))


@nb.njit(cache=True)
def _bins(tri, x0, y0, s, nx, ny):
    """triangle indices per square cell (bounding boxes), compressed rows, and the z range of each cell's triangles"""
    Z = np.empty((nx * ny, 2))
    Z[:, 0], Z[:, 1] = np.inf, -np.inf
    B = np.empty((tri.shape[0], 4), np.int64)
    n = np.zeros(nx * ny + 1, np.int64)
    for t in range(tri.shape[0]):
        for c in range(2):
            m, v = (nx, x0) if c == 0 else (ny, y0)
            q = tri[t, :, c]
            B[t, 2 * c] = min(max(int(math.floor((q.min() - v) / s)), 0), m - 1)
            B[t, 2 * c + 1] = min(max(int(math.floor((q.max() - v) / s)), 0), m - 1)
        for j in range(B[t, 2], B[t, 3] + 1):
            for i in range(B[t, 0], B[t, 1] + 1):
                n[j * nx + i + 1] += 1
    off = np.cumsum(n)
    pos, ix = off.copy(), np.zeros(off[-1], np.int64)
    for t in range(tri.shape[0]):
        for j in range(B[t, 2], B[t, 3] + 1):
            for i in range(B[t, 0], B[t, 1] + 1):
                c = j * nx + i
                ix[pos[c]] = t
                pos[c] += 1
                Z[c, 0], Z[c, 1] = min(Z[c, 0], tri[t, :, 2].min()), max(Z[c, 1], tri[t, :, 2].max())
    return off, ix, Z


@nb.njit(cache=True)
def _dist1(p, cap, stop, tri, nzs, off, ix, Z, x0, y0, s, nx, ny):
    """distance to the nearest facet (<= cap) and that facet's |nz|, in growing rings of cells; gives up once the distance is known to be <= stop"""
    best, nz = cap * cap, 1.0
    i, j = int((p[0] - x0) / s), int((p[1] - y0) / s)
    gap = min(p[0] - x0 - i * s, x0 + (i + 1) * s - p[0], p[1] - y0 - j * s, y0 + (j + 1) * s - p[1])
    for r in range(max(nx, ny)):
        if r > 0 and (gap + (r - 1) * s) ** 2 > best or best <= stop * stop:
            break
        for jj in range(max(0, j - r), min(ny - 1, j + r) + 1):
            st = 1 if abs(jj - j) == r or r == 0 else 2 * r
            for ii in range(i - r, i + r + 1, st):
                if ii < 0 or ii >= nx:
                    continue
                c = jj * nx + ii
                ex, ey = max(x0 + ii * s - p[0], p[0] - x0 - (ii + 1) * s, 0.0), max(y0 + jj * s - p[1], p[1] - y0 - (jj + 1) * s, 0.0)
                if 0 < ii < nx - 1 and 0 < jj < ny - 1 and ex * ex + ey * ey + max(Z[c, 0] - p[2], p[2] - Z[c, 1], 0.0) ** 2 > best * (1 + 1e-9):
                    continue
                for k in range(off[c], off[c + 1]):
                    t = ix[k]
                    d = _pt_tri(p[0], p[1], p[2], tri[t], best * (1 + 1e-9))
                    if d < best - 1e-9 * math.sqrt(best) - 1e-18 or (d <= best + 1e-9 * math.sqrt(best) and nzs[t] > nz):
                        best, nz = min(d, best), nzs[t]                # equal distance (an edge): the flatter facet, so a floor is not judged as a wall
    return math.sqrt(best), nz


@nb.njit(cache=True)
def _dist(P, cap, tri, nzs, off, ix, Z, x0, y0, s, nx, ny):
    D, N = np.empty(len(P)), np.empty(len(P))
    for q in range(len(P)):
        D[q], N[q] = _dist1(P[q], cap[q], 0.0, tri, nzs, off, ix, Z, x0, y0, s, nx, ny)
    return D, N


@nb.njit(cache=True)
def _worst(P, dz, first, order, tri, nzs, off, ix, Z, x0, y0, s, nx, ny):
    best, at = 0.0, -1
    for lst in (first, order):
        for k in lst:
            if dz[k] <= best:
                break
            d = _dist1(P[k], dz[k], best, tri, nzs, off, ix, Z, x0, y0, s, nx, ny)[0]
            if d > best:
                best, at = d, k
    return best, at


class _Near:
    def __init__(self, tg, hf):
        t = tg.tri
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        self.nz = np.abs(n[:, 2]) / np.linalg.norm(n, axis=1)
        s = 4 * hf.px
        self.a = (t, self.nz, *_bins(t, hf.x0, hf.y0, s, *[int(math.ceil(k * hf.px / s)) for k in hf.z.shape[::-1]]), hf.x0, hf.y0, s,
                  *[int(math.ceil(k * hf.px / s)) for k in hf.z.shape[::-1]])

    def __call__(self, P, cap):
        return _dist(P, np.asarray(cap, float), *self.a)

    def worst(self, mask, P, dz):
        """largest distance among the points of `mask` and its index. distance <= dz, so go down in dz and drop a point once it is nearer than the best so
        far; the point deepest inside the mask goes first because it is likely to be the answer."""
        from scipy.ndimage import distance_transform_edt
        px = self.a[7] / 4
        guess = np.minimum(dz, distance_transform_edt(np.pad(mask, 1))[1:-1, 1:-1][mask] * px)
        return _worst(P, dz, np.argsort(-guess)[:1], np.argsort(-dz), *self.a)


# ---------------------------------------------------------------- what the tool set can reach: closing by the tool shapes

@nb.njit(cache=True)
def _disc_max(T, n, r):
    """max over a disc of radius r pixels: one sliding maximum per row offset"""
    ny, nx = T.shape
    out, dq = np.full((ny, nx), -np.inf), np.zeros(nx, np.int64)
    for dj in range(-n, n + 1):
        if dj * dj > r * r:
            continue
        w = int(math.floor(math.sqrt(r * r - dj * dj)))
        for j in range(max(0, -dj), min(ny, ny - dj)):
            a, hd, tl, nxt = T[j + dj], 0, 0, 0
            for i in range(nx):
                while nxt < nx and nxt <= i + w:
                    while tl > hd and a[dq[tl - 1]] <= a[nxt]:
                        tl -= 1
                    dq[tl] = nxt
                    tl += 1
                    nxt += 1
                while dq[hd] < i - w:
                    hd += 1
                out[j, i] = max(out[j, i], a[dq[hd]])
    return out


@nb.njit(cache=True)
def _closing(T, over, CL, known, di, dj, dz, out):
    """CL (in: body limits) raised to the lowest clear tip height where needed and not `known` yet, then the lowest swept surface at the `over` pixels"""
    ny, nx = T.shape
    lo, hi = dj.min(), dj.max()
    half = np.zeros(hi - lo + 1, np.int64)                          # the disc row by row
    for k in range(len(di)):
        half[dj[k] - lo] = max(half[dj[k] - lo], di[k])
    edge = np.zeros((ny, nx + 1), np.int64)
    for j, i in zip(*np.nonzero(over)):
        for r in range(len(half)):
            a = j + lo + r
            if 0 <= a < ny:
                edge[a, max(i - half[r], 0)] += 1
                edge[a, min(i + half[r], nx - 1) + 1] -= 1
    need = np.zeros(T.shape, np.bool_)
    for j in range(ny):
        c = 0
        for i in range(nx):
            c += edge[j, i]
            need[j, i] = c > 0 and not known[j, i]
            known[j, i] |= c > 0
    for j, i in zip(*np.nonzero(need)):
        v = CL[j, i]
        for k in range(len(di)):
            a, b = j + dj[k], i + di[k]
            if 0 <= a < ny and 0 <= b < nx:
                v = max(v, T[a, b] - dz[k])
        CL[j, i] = v
    for j, i in zip(*np.nonzero(over)):
        for k in range(len(di)):
            a, b = j + dj[k], i + di[k]
            if 0 <= a < ny and 0 <= b < nx:
                out[j, i] = min(out[j, i], CL[a, b] + dz[k])


def reachable_surface(T, px, tools, over, kept=None):
    """lowest surface any of `tools` (shank and holder included) can leave at the `over` pixels without touching T; inf elsewhere. Radii are reduced by
    0.75 px so that grid rounding calls a doubtful pixel reachable, never the other way round.
    kept: a dict that belongs to this T and px; what was worked out about T stays in it for the next call."""
    kept = {} if kept is None else kept
    best = np.full(T.shape, np.inf)
    for t in tools:
        n = int(math.ceil(t.r / px))
        P, O = np.pad(T, n, constant_values=-np.inf), np.pad(over, n)
        key = (t.r, t.corner_r, *[(z, r) for z, r, _ in t.body()])
        if key not in kept:
            cl = np.full(P.shape, -np.inf)
            for zl, r, _name in t.body():
                if T.max() - zl > T.min():
                    rr = max(r / px - 0.75, 0.5)
                    cl = np.maximum(cl, _disc_max(P, int(math.ceil(rr)), rr) - zl)
            kept[key] = cl, np.zeros(P.shape, bool)
        R = max(t.r - 0.75 * px, 0.5 * px)
        rc = min(t.corner_r, R)
        g = np.arange(-n, n + 1)
        di, dj = np.meshgrid(g, g)
        rho = np.hypot(di, dj) * px
        m = rho <= R
        q = np.clip(rho[m] - (R - rc), 0, rc)
        out = np.full(P.shape, np.inf)
        _closing(P, O, *kept[key], di[m], dj[m], rc - np.sqrt(rc * rc - q * q), out)
        best = np.minimum(best, out[n:-n, n:-n])
    return best


def fits(mesh, tool, P, h, need, z_floor, px=0.0, bodies=True, node=0.1, finest=0.005, most=60000):
    """Exact reach of ONE cutter, true size: may it, anywhere, take the stock h (n,) at the points P (n, 2) down to need (n,) without touching the part?
    Branch and bound over the tool centre. A cutter shrunk by d lies inside every copy of the real one moved by up to d, so its drop-cutter height (closed form
    on triangles, cam_finish) bounds all centres within d of a node from below; the same holds for shank and holder, which are flat cylinders. Nodes whose bound
    helps no point are dropped, the rest split in four. -> (state (n,): 1 = a centre was found, 0 = proved impossible, 2 = open: only centres in a strip under about
    `finest` mm would do, or there were more than `most` nodes; the found centre (n, 3), nan where none). Bodies as the replay has them: a shank as wide as the
    cutter also keeps px off a wall. Only the finished part counts, not stock that is still in the way."""
    from scipy.spatial import cKDTree
    from . import cam_finish as F
    mesh = mesh if isinstance(mesh, F.Mesh) else F.Mesh(mesh)
    P, h, need = np.ascontiguousarray(np.asarray(P, float).reshape(-1, 2)), np.array(h, float), np.ascontiguousarray(np.asarray(need, float))
    R, rc, fl = float(tool.r), float(tool.corner_r), float(z_floor)
    bod = [(z, r + (px if name == "shank" and r >= R - 0.005 else 0.0)) for z, r, name in tool.body() if z < mesh.hi[2] - fl] if bodies else []
    tip = lambda G, r, c: F._tip_many(G, (max(r, 1e-3), max(c, 0.0), 0.0, fl), mesh.ix)[0]
    at, left, s, state = np.full((len(P), 3), np.nan), h > need, float(node), np.zeros(len(P), np.int8)
    state[~left] = 1
    lo, hi = P.min(0) - R - node, P.max(0) + R + node

    def height(G):
        z = tip(G, R, rc)
        for zl, r in bod:
            z = np.maximum(z, tip(G, r, 0.0) - zl)
        return z
    if left.sum() > 200:                                             # most points of a large area are easy: the best node of a coarse grid first
        q = max(node, R / 8)
        X, Y = np.arange(lo[0], hi[0] + q, q), np.arange(lo[1], hi[1] + q, q)
        N, k = np.empty((int(left.sum()), 4, 3)), np.flatnonzero(left)
        F._best_node(np.ascontiguousarray(P[k]), X, Y, height(np.stack(np.meshgrid(X, Y), -1).reshape(-1, 2)).reshape(len(Y), len(X)), R, rc, N)
        b = N[np.arange(len(k)), N[:, :, 0].argmin(1)]
        ok = b[:, 0] <= need[k]
        at[k[ok], :2] = b[ok, 1:]
        at[k[ok], 2] = b[ok, 0] - tool.profile(np.hypot(*(b[ok, 1:] - P[k[ok]]).T))
        h[k[ok]], left[k[ok]] = b[ok, 0], False
    G = np.stack(np.meshgrid(np.arange(lo[0], hi[0] + s, s), np.arange(lo[1], hi[1] + s, s)), -1).reshape(-1, 2)
    while left.any():
        d = 0.7072 * s
        G = np.ascontiguousarray(G[np.isfinite(cKDTree(P[left]).query(G, distance_upper_bound=R + d)[0])])
        if not len(G):
            break
        if len(G) > most * (40 if s == node else 1):
            state[left] = 2
            break
        low = np.maximum(tip(G, R - d, rc - d) - min(d, rc), fl)     # the shrunk shape of a nosed cutter starts min(d, rc) above the tip
        for z, r in bod:
            low = np.maximum(low, tip(G, r - d, 0.0) - z)
        keep = np.zeros(len(G), bool)
        F._useful(*F._cells(P[left], need[left]), G, low, d, R, rc, keep)
        G, low = np.ascontiguousarray(G[keep]), low[keep]
        if not len(G):
            break
        z, w = height(G), np.flatnonzero(left)
        hw = h[w]
        for k in F._serve(np.ascontiguousarray(P[w]), need[w], hw, G, z, R, rc):
            q = np.hypot(*(P - G[k]).T)
            hit = (q <= R - F.RIM) & (z[k] + tool.profile(np.minimum(q, R)) <= need + 1e-9) & np.isnan(at[:, 0])
            at[hit] = [*G[k], z[k]]
        h[w] = hw
        left = h > need
        s *= 0.5
        if s < finest:                                               # what is still open now: no proof either way
            for k in np.flatnonzero(left):
                r = np.maximum(np.hypot(*(G - P[k]).T) - d, 0.0)
                state[k] = 2 if ((r <= R - F.RIM) & (low + tool.profile(np.minimum(r, R)) <= need[k])).any() else 0
            break
        G = np.concatenate([G + [a * 0.5 * s, b * 0.5 * s] for a in (-1, 1) for b in (-1, 1)])
    state[~np.isnan(at[:, 0])] = 1
    return state, at


SNUG = 0.015                                                          # mm over tolerance: when only a place good to 5 um would help, that much is not "reachable"


def fits_or_snug(mesh, tool, P, h, need, z_floor, px, depth, limit, bodies=True):
    """fits() -> (fits or not, centres). Open cases are asked again to 0.5 um, in squares of one cutter radius so that the search stays small; what is open even then (a cutter in a slot of exactly its own width) counts as
    fitting. Not asked again: pixels whose depth is within SNUG of the limit, they count as not fitting, every fillet left by a nose has a rim of them"""
    st, at = fits(mesh, tool, P, h, need, z_floor, px, bodies)
    k = np.flatnonzero((st == 2) & (depth > limit + SNUG))
    st[st == 2] = 0
    if len(k):
        sq = np.unique(np.floor(np.asarray(P)[k] / tool.r).astype(int), axis=0, return_inverse=True)[1].reshape(-1)
        for q in range(sq.max() + 1):
            j = k[sq == q]
            st[j], at[j] = fits(mesh, tool, P[j], h[j], need[j], z_floor, px, bodies, finest=5e-4, most=8000)
    return st > 0, at


def _stuck(tg, near, P, h, T, limit, band, px, tools):
    """points where no tool can bring the stock within tolerance, or take more than `limit` off it (a pass is missing there, even if a corner would remain).
    A drill counts as flat, as in the replay, and as 0.75 px smaller, because its hole is as wide as it is and the facets of that hole are not: so the cone it
    leaves is called reachable; cam3d_causes calls it drill_point"""
    from . import cam_finish as F
    mesh, left = F.Mesh(tg.tri), np.ones(len(P), bool)
    need, depth, fl = tolerated(near, P, T, h, limit, band), near(np.column_stack([P, h]), np.minimum(h - T + 1e-9, limit + 2 * SNUG))[0], float(tg.T.min())
    for t in tools:
        k = np.flatnonzero(left)
        if len(k):
            if t.kind == "drill":
                t = dataclasses.replace(t, d=max(t.d - 1.5 * px, 0.5 * t.d), kind="flat")
            left[k] = ~fits_or_snug(mesh, t, P[k], h[k], need[k], fl, px, depth[k], limit)[0]
            k = k[left[k] & (h[k] - limit > need[k])]
            left[k] = fits(mesh, t, P[k], h[k], h[k] - limit, fl, px)[0] != 1 if len(k) else left[k]
    return left


def tolerated(near, P, T, h, limit, band):
    """highest stock over each point P (n, 2) that verdict() still accepts, between the target T and the stock h there (bisection on the distance to the surface)"""
    lo, hi, far = np.array(T, float), np.array(h, float), 1.1 * max(limit, band) + 1e-6    # no need to know a distance beyond that
    for _ in range(14):
        z = 0.5 * (lo + hi)
        d, nz = near(np.column_stack([P, z]), np.minimum(np.maximum(z - T, 0.0) + 1e-9, far))
        ok = d <= np.where(nz < STEEP_NZ, max(limit, band), limit)
        lo, hi = np.where(ok, z, lo), np.where(ok, hi, z)
    return lo


# ---------------------------------------------------------------- verdict

def _where(sim, mask, P, k, signed):
    """area, volume, number of islands and the worst point of a set of pixels"""
    from scipy.ndimage import label
    a = sim.hf.px ** 2
    d = {"area_mm2": round(float(mask.sum()) * a, 4), "volume_mm3": round(float(np.abs(signed[mask]).sum()) * a, 4), "islands": int(label(mask, np.ones((3, 3)))[1])}
    if k is not None:
        j, i = P[k]
        n = int(sim.last[j, i])
        d.update({"at": [round(float(sim.hf.xc[i]), 4), round(float(sim.hf.yc[j]), 4), round(float(sim.hf.z[j, i]), 4)],
                  "height_diff_there_mm": round(float(abs(signed[j, i])), 4), "max_height_diff_mm": round(float(np.abs(signed[mask]).max()), 4),
                  "move": n if n >= 0 else None, "line": sim.moves[n].get("line") if n >= 0 else None})
    return d


def verdict(sim, target=None, *, gouge_tol=0.02, leftover_limit=0.05, unreachable="fail", band=None, region=None, reach_tools=None, reach="exact"):
    """Judge the finished stock against the target. A pixel is a gouge (or leftover) when the stock point lies below (above) the target and farther than
    gouge_tol (leftover_limit) from its surface; on surfaces steeper than 60 deg the tolerance is at least `band` (default: gouge_tol for a mesh, one pixel
    for a HeightField target). Leftover over the limit is split into what reach_tools (default: the tool table) could have cut and what none of them can:
    unreachable = the best of those tools would itself leave more than half the tolerance there, and the stock is at most leftover_limit above what it
    would leave (within 2 pixels sideways). unreachable="report" lets only that kind pass, so it can excuse up to leftover_limit on top of the ideal. That test
    shrinks the cutters by 0.75 px and so calls too much reachable. With unreachable="fail" and a mesh target the two kinds are told apart by fits() instead: true
    cutters, shank and holder on the triangles, to 0.01 mm; reachable = a tool could bring the pixel within tolerance, or more than leftover_limit lower. This changes the label only: everything left over fails either way. reach="pixel": the old label, quicker.
    region: boolean mask, leftover is judged only there (gouges always everywhere)."""
    if reach not in ("exact", "pixel"):
        raise ValueError("reach is 'exact' or 'pixel'")
    if unreachable not in ("fail", "report"):
        raise ValueError("unreachable is 'fail' or 'report'")
    hf, px = sim.hf, sim.hf.px
    tg = sim.target if target is None else as_target(target, sim.stock, sim.floor)
    if tg is None:
        raise ValueError("no target")
    band = (px if tg.sampled else gouge_tol) if band is None else float(band)
    dev = hf.z - tg.T
    near = _Near(tg, hf)
    X, Y = np.meshgrid(hf.xc, hf.yc)
    dist = np.zeros(dev.shape)
    flag = np.zeros(dev.shape, bool)
    zc = np.maximum(hf.z, -1e9)
    for sg, tol in ((-1, gouge_tol), (1, leftover_limit)):
        c = sg * dev > tol                                          # height difference >= distance: everything else is in tolerance already
        if not c.any():
            continue
        cap = np.minimum(np.abs(dev[c]), max(3 * max(tol, band), 3 * px))
        d, nz = near(np.stack([X[c], Y[c], zc[c]], 1), cap)
        dist[c] = sg * d
        flag[c] = d > np.where(nz < STEEP_NZ, max(tol, band), tol) + 1e-7
    gouge, left = flag & (dev < 0), flag & (dev > 0)
    ignored = 0.0
    if region is not None:
        ignored = float((left & ~region).sum()) * px * px
        left = left & region
    stuck, exact = np.zeros_like(left), False
    if left.any():
        best = reachable_surface(tg.T, px, list((reach_tools if reach_tools is not None else sim.tools.values())), left, tg.__dict__.setdefault("_kept", {}))
        P = np.stack([X[left], Y[left], np.minimum(best[left], 1e9)], 1)
        dz = P[:, 2] - tg.T[left]
        d, nz = near(P, np.minimum(np.maximum(dz, 0), max(3 * leftover_limit, 3 * band, 3 * px)))
        from scipy.ndimage import maximum_filter
        lim = np.where(nz < STEEP_NZ, max(leftover_limit, band), leftover_limit)
        cut = maximum_filter(np.where(np.isfinite(best), best, -np.inf), size=5)[left]      # the ideal surface within 2 pixels
        stuck[left] = (d > 0.5 * lim) & (hf.z[left] <= cut + leftover_limit)
        if unreachable == "fail" and not tg.sampled and reach != "pixel":        # both kinds fail here, so the exact answer moves the label and never the verdict
            exact = True
            stuck[left] = _stuck(tg, near, np.column_stack([X[left], Y[left]]), hf.z[left], tg.T[left], leftover_limit, band, px,
                                 list(reach_tools if reach_tools is not None else sim.tools.values()))
    out = {}
    for name, mask in (("gouge", gouge), ("leftover", left), ("leftover_reachable", left & ~stuck), ("leftover_unreachable", stuck)):
        P = np.argwhere(mask)
        k, w = None, 0.0
        if len(P):
            w, k = near.worst(mask, np.stack([X[mask], Y[mask], zc[mask]], 1), np.abs(np.maximum(dev[mask], -1e9)))
        out[name] = dict({"depth_mm": round(w, 4)}, **_where(sim, mask, P, k, dev))
    out["leftover"]["outside_region_mm2"] = round(ignored, 4)
    half = px / math.sqrt(2)
    sharp = [t.corner_r - math.sqrt(max(t.corner_r ** 2 - half ** 2, 0)) for t in sim.tools.values() if t.r - t.corner_r < half and t.corner_r > 0]
    out["hidden"] = {"lateral_band_mm": round(band, 4), "sweep_bound_mm": round(sim.sweep_bound, 6), "px_mm": px,
                     "lateral_gouge_mm": round(max(band, gouge_tol) + (2 if tg.sampled else 1) * px + sim.sweep_bound, 4),
                     "depth_gouge_mm": round(gouge_tol + max(sharp, default=0.0) + sim.sweep_bound, 4),
                     "text": "a gouge into a wall up to lateral_gouge_mm deep, or into a floor up to depth_gouge_mm, can pass unseen; use a smaller px to see less"}
    ev = {}
    for e in sim.events:
        ev.setdefault(e["check"], []).append(e)
    names = ("rapid", "shank", "holder", "centre_plunge", "flute", "toolchange", "limits", "table", "fixture")
    ok = {"program": not sim.errors}
    ok.update({n: n not in ev for n in names})
    ok["gouge"] = not gouge.any()
    ok["leftover_reachable"] = not (left & ~stuck).any()
    ok["leftover_unreachable"] = not stuck.any() or unreachable == "report"
    ok["undercut"] = tg.undercut_mm2 <= 1e-6 or unreachable == "report"
    out.update({"pass": all(ok.values()), "checks": ok, "undercut_mm2": round(tg.undercut_mm2, 4), "unreachable_policy": unreachable, "reach_test": "exact" if exact else "pixel",
                "gouge_tol_mm": gouge_tol, "leftover_limit_mm": leftover_limit, "_maps": {"dist": dist, "gouge": gouge, "left": left, "stuck": stuck}})
    return out


def removal(sim, kc11=None, mc=None, window_mm=None):
    """removed volume per time. One short move covers few pixels, so the maximum is taken over runs of moves at least window_mm long (default 4 px or 1 mm).
    With kc11 and mc: mean tangential force kc Q / vc at chip thickness h = feed per tooth; too low for thin chips (kc rises as h falls)."""
    w = max(1.0, 4 * sim.hf.px) if window_mm is None else window_mm
    cut = np.array([m["type"] != "rapid" for m in sim.moves], bool)
    with np.errstate(divide="ignore", invalid="ignore"):
        q = np.where(sim.time_s > 0, sim.vol / sim.time_s * 60.0, 0.0)
    best, at, j, v, t, ln = 0.0, None, 0, 0.0, 0.0, 0.0
    L = np.array([(m.get("feed") or 0.0) for m in sim.moves], float) * np.nan_to_num(sim.time_s) / 60.0
    for i in range(len(L)):
        if not cut[i] or not sim.time_s[i] > 0:
            j, v, t, ln = i + 1, 0.0, 0.0, 0.0
            continue
        v, t, ln = v + sim.vol[i], t + sim.time_s[i], ln + L[i]
        while j < i and ln - L[j] >= w:
            v, t, ln, j = v - sim.vol[j], t - sim.time_s[j], ln - L[j], j + 1
        r = v / max(t, 60.0 * w / (sim.moves[i]["feed"])) * 60.0
        if r > best:
            best, at = r, i
    out = {"removed_mm3": float(sim.vol.sum()), "cut_time_s": float(np.nansum(sim.time_s)), "max_mm3_min": best, "max_move": at, "window_mm": w,
           "max_line": None if at is None else sim.moves[at].get("line"), "max_axial_mm": float(sim.ap.max(initial=0.0)), "per_move_mm3_min": q}
    if kc11 is not None and at is not None and sim.moves[at].get("rpm"):
        m = sim.moves[at]
        tool = sim.tools[m["tool"]]
        fz, vc = m["feed"] / (m["rpm"] * tool.flutes), math.pi * tool.d * m["rpm"]
        out["mean_tangential_N"] = kienzle_kc(fz, kc11, mc) * best / vc
    return out


# ---------------------------------------------------------------- report

def _png(path, rgb):
    """8-bit RGB PNG, no dependencies"""
    h, w, _ = rgb.shape
    raw = b"".join(b"\0" + rgb[j].tobytes() for j in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def deviation_png(v, path, min_px=480):
    """Signed distance to the target, black = zero. Inside tolerance: violet = below the surface, green = above, brighter towards the limit. Outside: red = gouge,
    amber = leftover a tool could reach, blue = leftover no tool can reach. No text in the picture: deviation_scale(v) says what the colours mean. Y up.
    Deviations inside tolerance are drawn only if v["_maps"] holds "signed" (all pixels measured); otherwise they stay black.
    Dark grey lines, if v["_maps"] holds "edges", are walls of the target for orientation."""
    m = v["_maps"]
    d, sc = m.get("signed", m["dist"]), deviation_scale(v)
    img = np.zeros(d.shape + (3,))
    if "edges" in m:
        img[m["edges"] & (np.abs(d) <= sc["black_below_mm"])] = sc["step_of_the_part"]["rgb"]
    for sg, q in ((-1, sc["below_in_tolerance"]), (1, sc["above_in_tolerance"])):
        t = np.sqrt(np.clip(sg * d / max(q["full_at_mm"], 1e-9), 0, 1))
        img += (q["brightness_at_zero"] + (q["brightness_at_full"] - q["brightness_at_zero"]) * t)[..., None] * np.array(q["rgb"]) * (sg * d > sc["black_below_mm"])[..., None]
    for mask, key in ((m["gouge"], "gouge"), (m["left"] & ~m["stuck"], "leftover_reachable"), (m["stuck"], "leftover_unreachable")):
        q = sc[key]
        img[mask] = np.array(q["rgb"]) * np.clip(0.45 + 0.2 * np.abs(m["dist"][mask]) / max(q["tolerance_mm"], 1e-6), 0.45, 1)[:, None]
    k = max(1, math.ceil(min_px / max(img.shape[:2])))
    _png(path, np.ascontiguousarray(np.repeat(np.repeat(img[::-1], k, 0), k, 1).astype(np.uint8)))
    return path


def deviation_scale(v):
    """what deviation_png paints, as data"""
    g, lo = v["gouge_tol_mm"], v["leftover_limit_mm"]
    ramp = {"brightness_at_zero": 0.12, "brightness_at_full": 0.6, "between": "square root of |deviation| / full_at_mm"}
    out = {"below_in_tolerance": {"rgb": [200, 90, 255], "full_at_mm": g, **ramp}, "above_in_tolerance": {"rgb": [70, 230, 150], "full_at_mm": lo, **ramp},
           "black_below_mm": 0.0005, "step_of_the_part": {"rgb": [70, 70, 70], "meaning": "no deviation here; outline of walls in the target, for orientation"}}
    out.update({k: {"rgb": c, "tolerance_mm": t, "brightness": "0.45 + 0.2 |deviation| / tolerance, at most 1"} for k, c, t in (
        ("gouge", [255, 48, 48], g), ("leftover_reachable", [255, 176, 32], lo), ("leftover_unreachable", [64, 140, 255], lo))})
    return out


def report(sim, v, png=None, max_events=50, **force):
    """JSON-able dict: pass/fail per check with the worst case of each, settings, what the method can hide, removal; png: path for the deviation map"""
    r = removal(sim, **force)
    r.pop("per_move_mm3_min")
    ev = {}
    for e in sim.events:
        ev.setdefault(e["check"], []).append(e)
    out = {"note": NOTE, "pass": bool(v["pass"]), "checks": {k: "pass" if ok else "FAIL" for k, ok in v["checks"].items()}}
    out.update({k: w for k, w in v.items() if k not in ("pass", "checks", "_maps")})
    out.update({"events": {k: {"count": len(e), "worst": max(e, key=lambda d: d["depth_mm"]), "first": e[:max_events]} for k, e in ev.items()},
                "program_errors": sim.errors[:max_events], "program_error_count": len(sim.errors), "notes": list(sim.notes),
                "contact_tol_mm": sim.contact_tol, "moves": len(sim.moves),
                "removal": {k: round(x, 4) if isinstance(x, float) else x for k, x in r.items()}})
    if png:
        out["png"] = deviation_png(v, png)
    return out


def judge(gcode, tools, stock, target, *, png=None, verdict_opts=None, **sim_opts):
    """text -> (report, Sim3, verdict). Also refuses what parse_gcode would skip in silence: unknown G codes, no M2/M30 at the end."""
    parsed = parse_gcode(gcode)
    code = [re.sub(r"\([^)]*\)", "", ln).split(";")[0].upper() for ln in gcode.splitlines()]
    for n, ln in enumerate(code, 1):
        for g in re.findall(r"G\s*(\d+\.?\d*)", ln):
            if float(g) not in _G_OK:
                parsed["errors"].append(f"line {n}: G{g} is not simulated")
    if not re.search(r"M0*(2|30)(?!\d)", " ".join(code)):
        parsed["errors"].append("no M2 or M30: the program is cut short")
    sim = simulate3(parsed, tools, stock, target=target, **sim_opts)
    v = verdict(sim, **(verdict_opts or {}))
    return report(sim, v, png), sim, v
