"""3-axis Z-level roughing of a height field target out of block stock (own algorithm, nothing copied). Simulation only, nothing cut.

Per level z, top down:
1. Tip region = {cl_surface(target, tool, leave) <= z} and no more than one stepdown of stock under the cutter and shank/holder clear of the stock
   that is there now. Marching-squares contour of those fields, shrunk by `guard` (one pixel: a wall can stand anywhere between two samples) so that
   pixel error leaves stock instead of gouging.
2. Engagement-limited clearing: every step is turned from the cleared side towards the material until the engagement, measured on exact distance
   fields of the path so far, reaches the limit less a margin. Climb (material on the right). Starts are positions whose whole disc is in air: outside
   the block where a side is open, or inside what is already cleared. Only a closed region gets a helix, or a ramp along its contour if narrow.
3. A wall pass along the contour takes what (2) left. Runs over the engagement limit (slots no wider than the cutter) are cut in thin ramped
   layers, tagged <tag>_slot, and reported: the limit cannot hold there.
4. Optional step-up levels between two full levels thin the terraces to `stepup`; they are cut after the level below, bottom to top.

Why not cam.adaptive / cam.pocket_offset: both start from a full block at every level, enter by one helix in the largest piece of the region only, and
know no open side, second component, earlier stock or shank.

Limits
- The target is known at its pixel centres, so steep walls keep up to about two pixels more stock than `leave`.
- Nothing outside the target's grid exists for the planner: no vise, clamps or table. Moves run up to about r + 2 mm outside the block.
- Engagement is the in-plane angle on the front half of the cutter, not a force. Flat cutters: exact at the tip level. Bull and ball: held at the heights
  from `cusp` up, RING (0.15 mm) apart or less, so a thin web in between can still exceed the limit for a moment. Limit 80 deg, 101 random parts, most of them
  with rounded cutters, replayed in between (tools/fuzz_cam3d.py engage --n 110 --seed 34 --kinds flat,bull,ball): 9 went over 84 deg, 4 over 90, worst 96;
  with heights 0.6 mm apart it was 29, 21 and 116. (Worst seen in any seed: 108 now, 134 before.) Below `cusp` nothing is held: ridges of that height stay.
- Entry moves (helix, ramp, slot) exceed the limit by nature and carry their own tags. Helix, ramp and slot assume a cutter that may ramp at ramp_deg;
  there is no model of a dead centre, and no straight plunge is ever planned into material: a pocket too small to ramp into is left and reported.
  A sliver thinner than a pixel can still stand under the rim where the cutter comes down: 2 of 318 random parts (seeds 32 to 34), once 0.2 mm high, once 0.004.
- A shank as wide as the cutter keeps body_clear off everything higher than the flutes: walls taller than flute_len are not finished in this operation.
- A wall thinner than a planner pixel can fall between the samples of the target and be cut: choose the pixel under the thinnest wall.
- Wall skins thinner than a pixel can stay from an earlier tool and be cut later over more than one stepdown.
- Shank and holder are judged against the stock at the start of each level, which is on the safe side.
Roughing defaults (ramp 3 deg, slot layers 0.1 d, stepover 0.25 d, margins) are this module's choices, not a maker's recommendation."""
from __future__ import annotations

import math

import numba as nb
import numpy as np

from . import cam3d_core as K
from .cam import engagement_deg, ae_for_engagement, fit_arcs

NOTE = K.NOTE
BIG = 1.0e6
AIR = -1.0e6
RING = 0.15                                                         # mm between the heights at which a rounded cutter's engagement is held
EPS = 3e-3                                                          # mm: thinner than this is not material
NA = 61                                                             # engagement samples on the front half: 3 deg apart, crossings interpolated
_A = np.linspace(-0.5 * math.pi, 0.5 * math.pi, NA)
_CA, _SA = np.cos(_A), np.sin(_A)


# ---------------------------------------------------------------- numba kernels. g = (x0, y0, px); S0[m] signed depth (mm, > 0 = material) into the stock
# this group of levels started from, at the height of ring m; Ds[q] distance to the path of each level of the group so far (the last one is the level being
# cut), Ns[q] the nearest path segment; rr[q, m] the cutter's radius there. Material at ring m = min(S0[m], Ds[q] - rr[q, m]) > EPS

@nb.njit(cache=True)
def _bil(F, x, y, g):
    ny, nx = F.shape
    u, v = (x - g[0]) / g[2] - 0.5, (y - g[1]) / g[2] - 0.5
    if u < 0 or v < 0 or u > nx - 1 or v > ny - 1:
        return -BIG
    i, j = min(int(u), nx - 2), min(int(v), ny - 2)
    u -= i
    v -= j
    return (1 - v) * ((1 - u) * F[j, i] + u * F[j, i + 1]) + v * ((1 - u) * F[j + 1, i] + u * F[j + 1, i + 1])


@nb.njit(cache=True)
def _dist(D, N, x, y, g, rho):
    """distance from (x, y) to this level's path: interpolated, and exact near rho (distance to the segments nearest to the four samples around it;
    interpolation alone rounds off ridges, so that webs thinner than a pixel vanish)"""
    d = _bil(D, x, y, g)
    if d < 100.0 and abs(d - rho) > g[2]:                           # >= 100: a sample next to it was never reached, no interpolation
        return d
    ny, nx = D.shape
    i, j = min(max(int((x - g[0]) / g[2] - 0.5), 0), nx - 2), min(max(int((y - g[1]) / g[2] - 0.5), 0), ny - 2)
    best = BIG
    for b in range(j, j + 2):
        for a in range(i, i + 2):
            if D[b, a] < BIG:
                ax, ay, dx, dy = N[b, a]
                L2 = dx * dx + dy * dy
                t = 0.0 if L2 < 1e-18 else min(1.0, max(0.0, ((x - ax) * dx + (y - ay) * dy) / L2))
                best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


@nb.njit(cache=True)
def _eng(x, y, ch, sh, S0, Ds, Ns, rr, rho, g):
    """engagement (deg) on the front half at (x, y) heading (ch, sh): the larger of the rings"""
    best = 0.0
    for m in range(rho.shape[0]):
        tot, prev = 0.0, 0.0
        for k in range(NA):
            px, py = x + rho[m] * (ch * _CA[k] - sh * _SA[k]), y + rho[m] * (sh * _CA[k] + ch * _SA[k])
            s = _bil(S0[m], px, py, g)
            for q in range(Ds.shape[0]):
                if s <= EPS:
                    break
                if rr[q, m] > 0:
                    s = min(s, _dist(Ds[q], Ns[q], px, py, g, rr[q, m]) - rr[q, m])
            s -= EPS
            if k:
                if prev > 0 and s > 0:
                    tot += 1.0
                elif prev > 0:
                    tot += prev / (prev - s)
                elif s > 0:
                    tot += s / (s - prev)
            prev = s
        best = max(best, tot * 180.0 / (NA - 1))
    return best


@nb.njit(cache=True)
def _cuts(x, y, ch, sh, S0, Ds, Ns, rr, rho, g):
    """_eng(...) > 1 degree, answered as soon as it is known: the sum over a ring only grows"""
    lim = (NA - 1) / 180.0
    for m in range(rho.shape[0]):
        tot, prev = 0.0, 0.0
        for k in range(NA):
            px, py = x + rho[m] * (ch * _CA[k] - sh * _SA[k]), y + rho[m] * (sh * _CA[k] + ch * _SA[k])
            s = _bil(S0[m], px, py, g)
            for q in range(Ds.shape[0]):
                if s <= EPS:
                    break
                if rr[q, m] > 0:
                    s = min(s, _dist(Ds[q], Ns[q], px, py, g, rr[q, m]) - rr[q, m])
            s -= EPS
            if k:
                if prev > 0 and s > 0:
                    tot += 1.0
                elif prev > 0:
                    tot += prev / (prev - s)
                elif s > 0:
                    tot += s / (s - prev)
                if tot > 1.0001 * lim:
                    return True
            prev = s
        if tot * 180.0 / (NA - 1) > 1.0:
            return True
    return False


@nb.njit(cache=True)
def _eng2(x, y, c, s, step, S0, Ds, Ns, rr, rho, g):
    """largest engagement over a step from (x, y): a thin web can peak anywhere between the ends"""
    e = 0.0
    for t in (1.0, 0.1, 0.3, 0.5, 0.7, 0.85):
        e = max(e, _eng(x + t * step * c, y + t * step * s, c, s, S0, Ds, Ns, rr, rho, g))
    return e


@nb.njit(cache=True)
def _carve(ax, ay, bx, by, z, r, rc, D, N, H, Hc, goal, rho0, g):
    """sweep the cutter from a to b at tip height z; returns the number of goal pixels newly cleared"""
    ny, nx = D.shape
    R = r + 2 * g[2]
    i0, i1 = max(0, int((min(ax, bx) - R - g[0]) / g[2])), min(nx, int((max(ax, bx) + R - g[0]) / g[2]) + 1)
    j0, j1 = max(0, int((min(ay, by) - R - g[1]) / g[2])), min(ny, int((max(ay, by) + R - g[1]) / g[2]) + 1)
    dx, dy = bx - ax, by - ay
    L2, n, rf = dx * dx + dy * dy, 0, r - rc
    for j in range(j0, j1):
        y = g[1] + (j + 0.5) * g[2]
        for i in range(i0, i1):
            x = g[0] + (i + 0.5) * g[2]
            t = 0.0 if L2 < 1e-18 else min(1.0, max(0.0, ((x - ax) * dx + (y - ay) * dy) / L2))
            d = math.hypot(x - ax - t * dx, y - ay - t * dy)
            if d < D[j, i]:
                D[j, i] = d
                N[j, i, 0], N[j, i, 1], N[j, i, 2], N[j, i, 3] = ax, ay, dx, dy
            if d <= r:
                q = max(0.0, d - rf)
                h = z + rc - math.sqrt(max(0.0, rc * rc - q * q))
                if h < H[j, i]:
                    H[j, i] = h
                q = d + 0.7072 * g[2]
                if q <= r:                                          # Hc: lowered only where the whole pixel is cut, so that thin fins still count
                    q = max(0.0, q - rf)
                    h = z + rc - math.sqrt(max(0.0, rc * rc - q * q))
                    if h < Hc[j, i]:
                        Hc[j, i] = h
                if d <= rho0 and goal[j, i]:
                    goal[j, i] = 0
                    n += 1
    return n


@nb.njit(cache=True)
def _feasible(x, y, qx, qy, G, g):
    return _bil(G, qx, qy, g) >= 0 and _bil(G, 0.5 * (x + qx), 0.5 * (y + qy), g) >= 0


@nb.njit(cache=True)
def _chain(x, y, hd, near, z, r, rc, S0, Ds, Ns, rr, H, Hc, G, goal, rho, g, step, target, emin, idle_max, out):
    """one engagement-limited path; out gets the points, returns (count, max engagement, goal pixels cleared)"""
    n, idle, emax, got = 1, 0, 0.0, 0
    hx, hy = math.cos(hd - math.pi / 3), math.sin(hd - math.pi / 3)     # approach: 30 deg off the straight way to the material
    out[0, 0], out[0, 1] = x, y
    da, half = math.radians(10.0), 15
    while n < out.shape[0]:
        prev, sel, have, best, th_best = 0.0, 0.0, False, -1.0, 0.0
        hit = False
        c, s = math.cos(hd + 6 * da), math.sin(hd + 6 * da)          # 60 deg left is enough to start from, unless that is blocked already
        easy = _feasible(x, y, x + step * c, y + step * s, G, g) and _eng(x + step * c, y + step * s, c, s, S0, Ds, Ns, rr, rho, g) < target
        for k in range(6 if easy else half, -half - 1, -1):
            th = k * da
            c, s = math.cos(hd + th), math.sin(hd + th)
            ok = _feasible(x, y, x + step * c, y + step * s, G, g)
            if not ok and not have:
                continue                                            # wall on the left: look further right
            e = _eng(x + step * c, y + step * s, c, s, S0, Ds, Ns, rr, rho, g) if ok else BIG
            if e >= target:
                if have:
                    lo, hi = prev, th
                    for _ in range(7):
                        mid = 0.5 * (lo + hi)
                        c, s = math.cos(hd + mid), math.sin(hd + mid)
                        if _feasible(x, y, x + step * c, y + step * s, G, g) and _eng(x + step * c, y + step * s, c, s, S0, Ds, Ns, rr, rho, g) < target:
                            lo = mid
                        else:
                            hi = mid
                    sel, hit = lo, True
                break
            have, prev = True, th
            if e > best:
                best, th_best = e, th
        if not have:
            break                                                   # squeezed: even turning hard left is too much
        if not hit:
            if best < emin:
                if got or n > near or not _feasible(x, y, x + step * hx, y + step * hy, G, g):
                    break
                sel = math.atan2(hy, hx) - hd
            else:
                sel = th_best
        for turn in range(10):                                      # the search looked at the end of the step only: look along it, turn away if needed
            c, s = math.cos(hd + sel), math.sin(hd + sel)
            e = _eng2(x, y, c, s, step, S0, Ds, Ns, rr, rho, g)
            if e < target + 1.0 and _feasible(x, y, x + step * c, y + step * s, G, g):
                break
            sel += math.radians(8.0)
        else:
            break
        qx, qy = x + step * c, y + step * s
        if e < emin and idle > 2 and n > near:
            break
        emax = max(emax, e)
        k = _carve(x, y, qx, qy, z, r, rc, Ds[-1], Ns[-1], H, Hc, goal, rho[0], g)
        got += k
        idle = 0 if k else idle + 1
        x, y, hd = qx, qy, math.atan2(s, c)
        out[n, 0], out[n, 1] = x, y
        n += 1
        if idle >= idle_max:
            break
    return n, emax, got


@nb.njit(cache=True)
def _back(x, y, hd, S0, Ds, Ns, rr, G, rho, g, step, nmax):
    """from a start in air beside the material, follow the material's edge backwards (material on the left, not cutting) to the end of that front, so
    that the climb cut sweeps the whole front in one chain. Returns (x, y, heading of the cut)"""
    x0, y0, hd0, bx, by, bh = x, y, hd, x, y, hd
    hd += math.pi
    da = math.radians(10.0)
    seen = False
    for n in range(nmax):
        hit, found = False, False
        for k in range(12, -13, -1):                                # most left heading that stays out of the material
            c, s = math.cos(hd + k * da), math.sin(hd + k * da)
            qx, qy = x + step * c, y + step * s
            if not _feasible(x, y, qx, qy, G, g):
                continue                                            # a wall on the left ends a front too, but the edge may go on beside it
            if _cuts(qx, qy, c, s, S0, Ds, Ns, rr, rho, g):
                hit = True
                continue
            found = True
            break
        if not found:
            break
        if not hit:
            if seen or n > 12:
                break
            c, s = math.cos(hd + math.pi / 3), math.sin(hd + math.pi / 3)       # not at the edge yet: approach it
            qx, qy = x + step * c, y + step * s
            if not _feasible(x, y, qx, qy, G, g):
                break
            if n:
                c, s = math.cos(hd), math.sin(hd)
                qx, qy = x + step * c, y + step * s
                if not _feasible(x, y, qx, qy, G, g):
                    break
        else:
            seen = True
        x, y, hd = qx, qy, math.atan2(s, c)
        if seen:
            bx, by, bh = x, y, hd + math.pi
        if n > 20 and math.hypot(x - x0, y - y0) < 1.5 * step:
            return x0, y0, hd0                                      # went all the way round an island of material
    return bx, by, bh


@nb.njit(cache=True)
def _walk(P, z, r, rc, S0, Ds, Ns, rr, H, Hc, goal, rho, g, e, carve):
    """engagement at every point of polyline P, before the step that reaches it is cut; with `carve` the steps are cut on the way"""
    for k in range(1, P.shape[0]):
        dx, dy = P[k, 0] - P[k - 1, 0], P[k, 1] - P[k - 1, 1]
        L = math.hypot(dx, dy)
        if L > 1e-12:
            e[k] = _eng(P[k, 0], P[k, 1], dx / L, dy / L, S0, Ds, Ns, rr, rho, g)
            if carve:
                _carve(P[k - 1, 0], P[k - 1, 1], P[k, 0], P[k, 1], z, r, rc, Ds[-1], Ns[-1], H, Hc, goal, rho[0], g)
    if P.shape[0] > 1:
        e[0] = e[1]


@nb.njit(cache=True)
def _ring_free(x, y, S0, Ds, Ns, rr, rho, g):
    """True if the disc of every ring, less 0.02 mm, is out of material, looked at on circles half a pixel apart (webs and crumbs between the samples)"""
    for m in range(rho.shape[0]):
        R = rho[m] - 0.02
        while R > 0:
            n = int(2 * math.pi * R / ((0.1 if R > rho[m] - 0.1 else 0.4) * g[2])) + 4      # the rim closer: slivers left there are the thinnest
            for k in range(n):
                px, py = x + R * math.cos(2 * math.pi * k / n), y + R * math.sin(2 * math.pi * k / n)
                s = _bil(S0[m], px, py, g)
                for q in range(Ds.shape[0]):
                    if s > EPS and rr[q, m] > 0:
                        s = min(s, _dist(Ds[q], Ns[q], px, py, g, rr[q, m]) - rr[q, m])
                if s > EPS:
                    return False
            R -= 0.5 * g[2]
    return True


@nb.njit(cache=True)
def _touch(ax, ay, bx, by, S0, D, rho, g, slack):
    """True if the cutter on segment a-b at this level overlaps material by more than `slack`"""
    R = rho.max()
    ny, nx = D.shape
    i0, i1 = max(0, int((min(ax, bx) - R - g[0]) / g[2])), min(nx, int((max(ax, bx) + R - g[0]) / g[2]) + 1)
    j0, j1 = max(0, int((min(ay, by) - R - g[1]) / g[2])), min(ny, int((max(ay, by) + R - g[1]) / g[2]) + 1)
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    for j in range(j0, j1):
        y = g[1] + (j + 0.5) * g[2]
        for i in range(i0, i1):
            x = g[0] + (i + 0.5) * g[2]
            t = 0.0 if L2 < 1e-18 else min(1.0, max(0.0, ((x - ax) * dx + (y - ay) * dy) / L2))
            d = math.hypot(x - ax - t * dx, y - ay - t * dy)
            for m in range(rho.shape[0]):
                if d < rho[m] - slack and min(S0[m, j, i], D[j, i] - rho[m]) > EPS:
                    return True
    return False


# ---------------------------------------------------------------- geometry helpers

def _rad_at(tool, h):
    """cutter radius at height h above the tip (negative: nothing there)"""
    rc = tool.corner_r
    if h < -1e-9:
        return -BIG
    return tool.r if h >= rc else tool.r - rc + math.sqrt(max(0.0, rc * rc - (rc - h) ** 2))


def _sdf(mask, px):
    """signed distance (mm) to a pixel mask's edge, > 0 inside"""
    from scipy.ndimage import distance_transform_edt as edt
    if mask.all():
        return np.full(mask.shape, BIG)
    if not mask.any():
        return np.full(mask.shape, -BIG)
    return np.where(mask, edt(mask) - 0.5, 0.5 - edt(~mask)) * px


def tip_region(F, x0, y0, px, guard, smooth=0.0):
    """{F <= 0} as shapely polygons: marching squares on the pixel-centre samples, shrunk by guard. F > 0 is forbidden; the grid edge closes it."""
    from contourpy import contour_generator, FillType
    from shapely.geometry import Polygon, MultiPolygon
    from shapely.ops import unary_union
    F = np.pad(np.clip(F, -px, 1e5), 1, constant_values=1e-3)      # low side clipped: on a steep wall the crossing moves to the allowed sample
    xs, ys = x0 + (np.arange(F.shape[1]) - 0.5) * px, y0 + (np.arange(F.shape[0]) - 0.5) * px
    pts, offs = contour_generator(xs, ys, F, fill_type=FillType.OuterOffset).filled(-10.0, 0.0)
    polys = [Polygon(p[o[0]:o[1]], [p[a:b] for a, b in zip(o[1:-1], o[2:]) if b - a > 3]).buffer(0) for p, o in zip(pts, offs) if o[1] - o[0] > 3]
    if not polys:
        return []
    tol = 0.1 * guard
    g = unary_union(polys).buffer(-(guard + tol), quad_segs=8)
    if smooth > 0:                                                  # opening: smooths the pixel staircase of steep walls, only ever inwards
        o = g.buffer(-smooth, quad_segs=16).buffer(smooth - 1e-4, quad_segs=16)
        g = o.union(g.difference(o).buffer(-0.5 * px).buffer(0.5 * px + 1e-3).intersection(g)).buffer(0)       # but keep corners and narrow passages
    g = g.simplify(tol)
    return [p for p in getattr(g if isinstance(g, MultiPolygon) else MultiPolygon([g] if not g.is_empty else []), "geoms") if p.area > 0]


@nb.njit(cache=True)
def _edges_on_grid(E, x0, y0, px, D, inside, reach):
    """E: edges [n, 4]. D: distance to the nearest one for pixels within `reach`, left alone farther off; inside: even-odd rule at the pixel centres"""
    ny, nx = D.shape
    for k in range(E.shape[0]):
        ax, ay, bx, by = E[k, 0] - x0, E[k, 1] - y0, E[k, 2] - x0, E[k, 3] - y0
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        i0, i1 = max(0, int((min(ax, bx) - reach) / px - 0.5)), min(nx, int((max(ax, bx) + reach) / px + 1.5))
        j0, j1 = max(0, int((min(ay, by) - reach) / px - 0.5)), min(ny, int((max(ay, by) + reach) / px + 1.5))
        for j in range(j0, j1):
            y = (j + 0.5) * px - ay
            for i in range(i0, i1):
                x = (i + 0.5) * px - ax
                t = 0.0 if L2 == 0 else min(1.0, max(0.0, (x * dx + y * dy) / L2))
                d = math.hypot(x - t * dx, y - t * dy)
                if d < D[j, i]:
                    D[j, i] = d
        if dy != 0:                                                 # every pixel to the right of the edge changes sides
            lo, hi = min(ay, by), max(ay, by)
            for j in range(max(0, int(lo / px - 0.5)), min(ny, int(hi / px + 1.5))):
                y = (j + 0.5) * px
                if lo <= y < hi:
                    x = ax + (y - ay) * dx / dy
                    i = max(0, int(math.ceil(x / px - 0.5)))
                    if i < nx:
                        inside[j, i] ^= 1
    for j in range(ny):
        for i in range(1, nx):
            inside[j, i] ^= inside[j, i - 1]


def _region_field(poly, X, Y, px):
    """signed distance to the polygon's edge (> 0 inside): exact within 3 pixels of it, pixel accurate beyond"""
    import shapely
    c = [shapely.get_coordinates(q) for q in shapely.get_parts(shapely.boundary(poly))]
    E = np.ascontiguousarray(np.concatenate([np.hstack([q[:-1], q[1:]]) for q in c])) if c else np.zeros((0, 4))
    D, ins = np.full(X.shape, BIG), np.zeros(X.shape, np.uint8)
    _edges_on_grid(E, X[0, 0] - 0.5 * px, Y[0, 0] - 0.5 * px, px, D, ins, 4.5 * px)
    inside = ins.astype(bool)
    if inside.any():
        G = _sdf(inside, px)
        near = np.abs(G) < 3 * px
    else:
        G, near = np.full(X.shape, -BIG), D < 3 * px
    G[near] = np.where(inside[near], D[near], -D[near])
    return np.ascontiguousarray(G)


def _dense(c, step):
    """closed or open coordinates resampled so that no segment is longer than step (vertices kept)"""
    c = np.asarray(c, float)[:, :2]
    out = [c[:1]]
    for a, b in zip(c[:-1], c[1:]):
        n = max(1, int(math.ceil(math.dist(a, b) / step)))
        out.append(a + (b - a) * (np.arange(1, n + 1) / n)[:, None])
    return np.concatenate(out)


def _prims(P, tol):
    """polyline -> arcs and merged straight lines within tol"""
    from shapely.geometry import LineString
    out, buf = [], []

    def flush():
        if buf:
            c = np.asarray(LineString([buf[0]["a"]] + [q["b"] for q in buf]).simplify(tol).coords)
            out.extend({"k": "L", "a": tuple(a), "b": tuple(b)} for a, b in zip(c[:-1], c[1:]))
            buf.clear()
    for q in fit_arcs(P, tol):
        if q["k"] == "L":
            buf.append(q)
        else:
            flush()
            out.append(q)
    flush()
    return out


def plan_levels(cl, stock_top, z_min, stepdown, stepup=None, flat_area=None, px=1.0):
    """[(z, depth, kind)] in cutting order. Full levels split stock_top..z_min so that no gap exceeds stepdown and every flat of the cl surface larger
    than flat_area (mm^2) gets its own level; each is followed by its step-up levels from the bottom up. depth = stock above z left by the level before."""
    stops = {round(stock_top, 4), round(z_min, 4)}
    if flat_area:
        from scipy.ndimage import maximum_filter, minimum_filter
        flat = (maximum_filter(cl, 3) - minimum_filter(cl, 3) < 1e-6) & (cl > z_min - 1e-6) & (cl < stock_top - 1e-6)     # not a row along a wall
        v, n = np.unique(np.round(cl[flat], 3), return_counts=True)
        for h in v[n * px * px >= flat_area][::-1]:
            if min(abs(h - s) for s in stops) > 0.05:
                stops.add(round(float(h) + 1e-4, 4))
    stops = sorted(stops)[::-1]
    out = []
    for a, b in zip(stops[:-1], stops[1:]):
        n = max(1, math.ceil((a - b) / stepdown - 1e-9))
        ap = (a - b) / n
        for k in range(n):
            z = a - ap * (k + 1)
            out.append((z, ap, "level"))
            m = max(1, math.ceil(ap / stepup - 1e-9)) if stepup else 1
            out += [(z + ap * i / m, ap - ap * i / m, "stepup") for i in range(1, m)]
    return out


# ---------------------------------------------------------------- planner

class _Rough:
    def __init__(self, prog, target, H0, stock_top, tool, limit, margin, leave, tag, o):
        self.prog, self.tool, self.limit, self.goal_e, self.leave, self.tag, self.o = prog, tool, limit, limit - margin, leave, tag, o
        px = self.px = target.px
        self.clr = o["clear"]
        n = self.pad = int(math.ceil((tool.r + 2 * self.clr) / px)) + 3
        self.x0, self.y0 = target.x0 - n * px, target.y0 - n * px
        self.g = (self.x0, self.y0, px)
        rim = np.maximum(np.pad(target.z, 1, mode="edge"), np.pad(target.z, 1, mode="reflect", reflect_type="odd"))     # the last half pixel: extrapolated
        self.T = np.pad(np.minimum(rim, max(stock_top, target.z.max())), n - 1, constant_values=AIR)        # beyond: nothing to protect or cut
        self.H = np.pad(H0, n, constant_values=AIR)
        self.Hc = self.H.copy()
        self.hf = K.HeightField(self.x0, self.y0, px, self.T)
        self.cl = K.cl_surface(self.hf, tool, leave).z
        self.X, self.Y = np.meshgrid(self.hf.xc, self.hf.yc)
        self.guard = o["guard"] * px
        self.step = 0.1 * tool.d
        self.stock_top = stock_top
        ae = ae_for_engagement(self.goal_e, tool.d)
        self.feed = o["feed"] or tool.feed(ae)
        if not self.feed > 0:
            raise ValueError("no feed: give the tool vc_m_min and fz_mm, or pass feed=")
        self.plunge = 0.3 * self.feed
        self.eng, self.unreached, self.n = {}, [], {"chains": 0, "helix": 0, "ramps": 0, "layered": 0, "open_entries": 0, "links_down": 0, "links_up": 0}
        t = tool.r - px                                             # shrunk by a pixel: a wall's own edge pixels are not "stock under the cutter"
        k = np.arange(-int(t / px) - 1, int(t / px) + 2)
        di, dj = np.meshgrid(k, k)
        rho = np.hypot(di, dj) * px
        m = rho <= max(t, 0.0) + 1e-9
        self._fields = {}
        self.kern = di[m].astype(np.int64), dj[m].astype(np.int64), tool.profile(rho[m])
        self.p = None

    def note(self, tag, e):
        self.eng[tag] = max(self.eng.get(tag, 0.0), float(e))

    # ---- heights and links
    def top_near(self, a, b, R):
        """highest stock in the box around a-b grown by R (a controller may run G0 as a dog-leg inside that box)"""
        i = [int((v - self.x0) / self.px) for v in (min(a[0], b[0]) - R, max(a[0], b[0]) + R)]
        j = [int((v - self.y0) / self.px) for v in (min(a[1], b[1]) - R, max(a[1], b[1]) + R)]
        w = self.Hc[max(0, j[0]):max(0, j[1] + 1), max(0, i[0]):max(0, i[1] + 1)]
        return float(w.max()) if w.size else AIR

    def clear_tip(self, a, b):
        """lowest tip height with cutter, shank and holder above the stock in the box a-b"""
        h = self.top_near(a, b, self.tool.r + self.clr)
        for zl, R, _ in self.tool.body():
            h = max(h, self.top_near(a, b, R + self.clr) - zl)
        return h

    def go(self, q, z, poly=None, z_to=None, P=None):
        """bring the tip to q at z (or stop at z_to above it): stay down if the way is clear at this level, else up, over, down. Ridges that a rounded
        cutter left (up to cusp) are not plunged into: the last bit is ramped along P, the path that follows, there and back"""
        from shapely.geometry import LineString
        pr = self.prog
        p = pr.pos
        if z_to is None and abs(p[2] - z) < 1e-9 and self.p is not None and poly is not None and math.dist(p[:2], q) < 6 * self.tool.d:
            if math.dist(p[:2], q) < 1e-9:
                return
            if poly.buffer(1e-6).covers(LineString([p[:2], q])) and not _touch(p[0], p[1], q[0], q[1], self.S0, self.D, self.rho, self.g, 0.0):
                pr.line(q[0], q[1], z, self.feed, self.tag + "_link")
                self.n["links_down"] += 1
                return
        up = pr.safe_z if self.p is None else min(pr.safe_z, max(p[2], self.clear_tip(p[:2], q) + pr.clear_z))
        pr.rapid(z=max(up, p[2]))
        pr.rapid(q[0], q[1])
        zt = z if z_to is None else z_to
        lo = max(zt, self.clear_tip(q, q)) + (pr.clear_z if z_to is None else 0.0)
        if lo < pr.pos[2]:
            pr.rapid(z=lo)
        if z_to is None:
            ridge = self.o["cusp"] > 0 and P is not None and self._ridge(q, z, -0.01, 0.5 * self.px)
            pr.line(q[0], q[1], z + (self.o["cusp"] + 0.02 if ridge else 0.0), self.plunge, self.tag + "_plunge")     # through air only: see _start
            if ridge:
                P = np.asarray(P)[:max(2, int(0.5 * self.tool.d / self.step))]
                s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
                drop = self.o["cusp"] + 0.02
                n = 2 * max(1, math.ceil(drop / (2 * s[-1] * math.tan(math.radians(self.o["ramp_deg"])))))
                for k in range(n):
                    for i in (range(1, len(P)) if k % 2 == 0 else range(len(P) - 2, -1, -1)):
                        t = s[i] / s[-1] if k % 2 == 0 else 1 - s[i] / s[-1]
                        pr.line(P[i][0], P[i][1], z + drop * (1 - (k + t) / n), self.plunge, self.tag + "_entry")
        self.p = q
        self.n["links_up"] += 1

    def _free(self, q, z):
        """the cutter can stand at q, z without material under it (ridges up to cusp allowed: see go)"""
        return not self._ridge(q, z + self.o["cusp"], 1e-6, 0.5 * self.px if self.tool.corner_r else 0.0) and \
            not self._crumb(q, z + self.o["cusp"]) and \
            _ring_free(q[0], q[1], self.B0, self.Ds, self.Ns, self.rr, self.rho, self.g)

    def _window(self, q, r):
        """the pixels that can be within r of q, and one more all round"""
        i, j = (q[0] - self.x0) / self.px, (q[1] - self.y0) / self.px
        n = r / self.px + 2
        return slice(max(0, int(j - n)), max(0, int(j + n) + 1)), slice(max(0, int(i - n)), max(0, int(i + n) + 1))

    def _crumb(self, q, z):
        """stock over z on a pixel well inside the cutter at q that was never cut whole (a sliver may stand between the pixel centres), or the corner of
        an untouched pixel under its rim"""
        w = self._window(q, self.tool.r + self.px)
        X, Y = self.X[w], self.Y[w]
        rho = np.hypot(X - q[0], Y - q[1])
        m = rho <= self.tool.r - 0.75 * self.px
        if (self.Hc[w][m] > z + self.tool.profile(rho[m]) + 1e-6).any():
            return True
        h = 0.5 * self.px                                           # a pixel this level has not touched is solid to its corners
        rho = np.hypot(np.maximum(np.abs(X - q[0]) - h, 0.0), np.maximum(np.abs(Y - q[1]) - h, 0.0))
        m = (rho < self.tool.r - 0.02) & (self.D[w] - self.rho[0] > 1.5 * h)
        return bool((self.H[w][m] > z + self.tool.profile(rho[m]) + 1e-6).any())

    def _ridge(self, q, z, tol, side):
        """stock higher than tol into the cutter at q, z, with the cutter grown sideways by `side`"""
        w = self._window(q, self.tool.r + side)
        rho = np.hypot(self.X[w] - q[0], self.Y[w] - q[1]) - side
        m = rho <= self.tool.r - 0.02
        return bool((self.H[w][m] > z + self.tool.profile(np.maximum(rho[m], 0.0)) + tol).any())

    def emit(self, P, z, tag):
        for q in _prims(P, self.o["fit_tol"]):
            if q["k"] == "L":
                self.prog.line(q["b"][0], q["b"][1], z, self.feed, tag)
            else:
                self.prog.arc(q["b"][0], q["b"][1], z, q["c"][0], q["c"][1], q["ccw"], self.feed, tag)
        self.p = tuple(P[-1])

    # ---- entries
    def helix(self, c, rh, z):
        pr, tag = self.prog, self.tag + "_entry"
        zs = max(z, self.top_near(c, c, self.tool.r + rh)) + 0.3
        self.go((c[0] + rh, c[1]), z, z_to=zs)
        pr.line(c[0] + rh, c[1], zs, self.plunge, tag)
        n = 2 * max(1, math.ceil((zs - z) / (2 * math.pi * rh * math.tan(math.radians(self.o["ramp_deg"])))))
        for k in range(1, n + 3):
            s = -1 if k % 2 else 1
            pr.arc(c[0] + s * rh, c[1], zs - (zs - z) * min(k, n) / n, c[0], c[1], True, self.plunge if k <= n else self.feed, tag)
        a = np.linspace(0, 2 * math.pi, 49)
        self.cut(np.stack([c[0] + rh * np.cos(a), c[1] + rh * np.sin(a)], 1), z)
        self.p = (c[0] + rh, c[1])
        self.n["helix"] += 1

    def cut(self, P, z):
        """carve polyline P at z on the planner's fields, return its engagement per point"""
        e = np.zeros(len(P))
        _walk(np.ascontiguousarray(P), z, self.tool.r, self.tool.corner_r, self.B0, self.Ds, self.Ns, self.rr, self.H, self.Hc, self.goal, self.rho,
              self.g, e, True)
        return e

    def dry(self, P):
        """engagement per point of P if it were cut now"""
        e = np.zeros(len(P))
        _walk(np.ascontiguousarray(P), 0.0, self.tool.r, self.tool.corner_r, self.B0, self.Ds.copy(), self.Ns.copy(), self.rr, self.H.copy(),
              self.Hc.copy(), self.goal.copy(), self.rho, self.g, e, True)
        return e

    def ramp(self, P, z, e):
        """thin layers along P, zigzag (or round and round if closed), then one pass at z"""
        pr, tag = self.prog, self.tag + "_slot"
        s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
        L, closed = s[-1], math.dist(P[0], P[-1]) < 1e-6
        if L < 0.15 * self.tool.d:
            return False
        zs = max(z, max(self.top_near(a, b, self.tool.r) for a, b in zip(P[:-1], P[1:]))) + 0.1
        dz = min(L * math.tan(math.radians(self.o["ramp_deg"])), self.o["slot_ap"] * (1.0 if closed else 0.5))
        self.go(tuple(P[0]), z, z_to=zs)
        pr.line(P[0][0], P[0][1], zs, self.plunge, tag)
        d = np.diff(P, axis=0) / np.maximum(np.diff(s), 1e-12)[:, None]
        keep = np.r_[True, np.abs(d[1:, 0] * d[:-1, 1] - d[1:, 1] * d[:-1, 0]) + np.maximum(0.0, -(d[1:] * d[:-1]).sum(1)) > 1e-7, True]     # points along a straight are not needed: a 60 mm slot took a million moves
        whole, P, s = P, P[keep], s[keep]
        n, Q = math.ceil((zs - z) / dz - 1e-9), P
        for k in range(n + 1):
            za, zb = zs - (zs - z) * min(k, n) / n, zs - (zs - z) * min(k + 1, n) / n
            for q, t in zip(Q[1:], (s if Q is P else s[-1] - s[::-1])[1:] / L):
                pr.line(q[0], q[1], za + (zb - za) * t, self.feed, tag)
            if not closed and k < n:
                Q = P[::-1] if Q is P else P
        self.cut(whole, z)
        self.p = tuple(Q[-1])
        self.note(tag, e.max())
        self.n["ramps"] += 1
        return True

    def layers(self, P, z, poly, e):
        """P in flat layers of slot_ap, each entered from air beside its start: for slots too short to ramp along"""
        q = self._lead(P, poly)
        if q is None:
            return False
        tag, R = self.tag + "_slot", P if math.dist(q, P[0]) < 1e-9 else np.vstack([q, P])
        top = max(z, max(self.top_near(a, b, self.tool.r) for a, b in zip(R[:-1], R[1:])))
        n = max(1, math.ceil((top - z) / self.o["slot_ap"] - 1e-9))
        for k in range(1, n + 1):
            self.go(tuple(q), top - (top - z) * k / n, None, P=R)
            self.emit(R, top - (top - z) * k / n, tag)
        self.cut(R, z)
        self.note(tag, e.max())
        self.n["layered"] += 1
        return True

    # ---- one connected tip region
    def _mat(self, m):
        return np.minimum(self.S0[m], self.D - self.rho[m]) > EPS

    def _start(self, ban):
        """(position, heading, nearest-first) of a start in air beside material still to cut, or None"""
        from scipy.ndimage import distance_transform_edt as edt
        left = self.goal > 0
        if left.sum() * self.px ** 2 < self.o["min_patch"]:
            return None
        jj, ii = np.flatnonzero(left.any(1)), np.flatnonzero(left.any(0))
        # starts lie within rho[0] + clr + 5 px of what is left, and material only counts within rho + clr of them: nothing farther off changes the choice
        n = max(0, int((float(self.rho[0]) + float(np.max(self.rho)) + 2 * self.clr) / self.px)) + 12
        j0, i0 = max(0, jj[0] - n), max(0, ii[0] - n)
        w = slice(j0, jj[-1] + n + 1), slice(i0, ii[-1] + n + 1)
        d_left, ind = edt(~left[w], return_indices=True)
        room = np.full(d_left.shape, BIG)
        for m in range(len(self.rho)):
            mat = self._mat(m)[w]
            if mat.any():
                room = np.minimum(room, edt(~mat) * self.px - 0.5 * self.px - self.rho[m])
        near = (self.G[w] >= 0.1 * self.px) & ~ban[w] & (d_left * self.px < self.rho[0] + self.clr + 5 * self.px)
        for need in (self.clr, 0.5 * self.px, 0.0):                 # the whole disc in air, with side clearance if there is room for it
            jj, ii = np.nonzero(near & (room >= need))
            jj, ii = jj + j0, ii + i0
            if len(jj):
                p = self.prog.pos
                for k in np.argsort(np.hypot(self.X[jj, ii] - p[0], self.Y[jj, ii] - p[1]))[::3][:60]:
                    q = np.array([self.X[jj[k], ii[k]], self.Y[jj[k], ii[k]]])
                    if self._free(q, self.z):
                        a, b = ind[:, jj[k] - j0, ii[k] - i0] + (j0, i0)
                        return q, math.atan2(self.Y[a, b] - q[1], self.X[a, b] - q[0]) + 0.5 * math.pi
        return None

    def clear(self, poly, z):
        """engagement-limited clearing of one region: chains from air, a helix when there is no air"""
        from scipy.ndimage import distance_transform_edt as edt
        t, buf = self.tool, np.empty((200000, 2))
        ban, entered = np.zeros(self.goal.shape, bool), 0
        near = 2 + int(2 * (self.clr + 5 * self.px) / self.step)
        for _ in range(self.o["max_starts"]):
            st = self._start(ban)
            if st is not None:
                q, hd = st
                x, y, hd = _back(q[0], q[1], hd, self.B0, self.Ds, self.Ns, self.rr, self.G, self.rho, self.g, self.step, 3000)
                seed, hs = q, st[1]
                q = np.array([x, y])
                if not self._free(q, z):
                    q, hd = seed, hs
                if self._outside(q):
                    self.n["open_entries"] += 1
                opening = False
            else:
                left = (self.goal > 0) & ~ban
                if left.sum() * self.px ** 2 < self.o["min_patch"] or entered >= 8:
                    return
                site = np.where(edt(~left) * self.px < 0.5 * self.rho[0], self.G, -BIG)
                j, i = np.unravel_index(int(np.argmax(site)), site.shape)
                rh = min(0.8 * t.r, site[j, i] - 0.02)
                if rh < self.o["min_helix"] * t.r:
                    return                                          # too narrow for a helix: the wall pass ramps in
                c = (float(self.X[j, i]), float(self.Y[j, i]))
                self.helix(c, rh, z)
                entered += 1
                q, hd, opening = np.array([c[0] + rh, c[1]]), 0.5 * math.pi, True
                seed = q
            before = self.D.copy(), self.H.copy(), self.Hc.copy()
            n, e, got = _chain(q[0], q[1], hd, 0 if opening else near, z, t.r, t.corner_r, self.B0, self.Ds, self.Ns, self.rr, self.H, self.Hc, self.G,
                               self.goal, self.rho, self.g, self.step,
                               self.goal_e, 2.0, int(t.d / self.step), buf)
            if n > 1:
                P = buf[:n].copy()
                if not opening:                                     # the link is judged on the stock as it was before this chain
                    now = self.D, self.H, self.Hc
                    self.D, self.H, self.Hc = before
                    self.go(tuple(q), z, poly, P=P)
                    self.D, self.H, self.Hc = now
                self.emit(P, z, self.tag)
                self.note(self.tag, e)
                self.n["chains"] += 1
            if got * self.px ** 2 < 0.02 * t.d ** 2:                # hardly anything: do not start here again
                ban |= np.hypot(self.X - seed[0], self.Y - seed[1]) < (0.3 * t.r if got else t.r)

    def _outside(self, q):
        n, r = self.pad * self.px, self.tool.r
        x1, y1 = self.x0 + self.T.shape[1] * self.px - n, self.y0 + self.T.shape[0] * self.px - n
        return q[0] < self.x0 + n - r or q[1] < self.y0 + n - r or q[0] > x1 + r or q[1] > y1 + r

    def _lead(self, P, poly):
        """a point off the wall from which P[0] can be reached through air, or P[0] itself if the cutter is free there, or None"""
        from shapely.geometry import LineString
        d = P[min(2, len(P) - 1)] - P[0]
        t = d / max(1e-12, np.hypot(*d))
        nrm = np.array([-t[1], t[0]])                               # left of travel: away from the wall
        for L in (0.25 * self.tool.r, 0.1 * self.tool.r, 2 * self.px, 0.0):
            for b in ((1.0, 0.0) if L else (0.0,)):
                q = P[0] + L * (nrm - b * t)
                if self._free(q, self.z) and not _touch(q[0], q[1], P[0][0], P[0][1], self.S0, self.D, self.rho, self.g, 0.02) and \
                        poly.buffer(1e-6).covers(LineString([q, P[0] + 1e-9 * nrm])):
                    return q
        return None

    def wall(self, poly, z):
        """follow the region's contour where material is left: normal passes inside the limit, ramped thin layers where the cutter is slotting"""
        from shapely.geometry.polygon import orient
        po = orient(poly, 1.0)
        for ring in [po.exterior, *po.interiors]:
            P = _dense(ring.coords, 0.5 * self.step)
            e = np.zeros(len(P))
            _walk(P, 0.0, self.tool.r, self.tool.corner_r, self.B0, self.Ds, self.Ns, self.rr, self.H, self.Hc, self.goal, self.rho, self.g, e, False)
            for run in self._runs(P, e > 1.0, int(math.ceil(0.5 * self.tool.r / self.step))):
                e = self.dry(run)
                over = e > self.limit
                if over.any():
                    for sub in self._runs(run, over, 1 + int(0.15 * self.tool.d / self.step)):
                        if not self.ramp(sub, z, self.dry(sub)) and not self.layers(run, z, poly, e):
                            self.short.append(sub[0])
                    e = self.dry(run)
                    if e.max() > self.limit or e.max() <= 1.0:
                        continue
                q = self._lead(run, poly)
                if q is None:                                       # no air beside the start: come down in layers
                    self.ramp(run, z, e)
                    continue
                R = run if math.dist(q, run[0]) < 1e-9 else np.vstack([q, run])
                self.go(tuple(q), z, poly, P=R)
                self.note(self.tag + "_wall", self.cut(R, z).max())
                self.emit(R, z, self.tag + "_wall")

    @staticmethod
    def _runs(P, on, ext):
        """contiguous pieces of P where `on`, extended by ext points each way, across the seam of a closed line"""
        from scipy.ndimage import binary_dilation
        if not on.any():
            return []
        closed = math.dist(P[0], P[-1]) < 1e-9
        if closed:
            P, on = P[:-1], on[:-1]
            n = len(P)
            on = np.convolve(np.r_[on, on, on].astype(float), np.ones(2 * ext + 1), "same")[n:2 * n] > 0.5
            if on.all():
                return [np.vstack([P, P[:1]])]
            k = int(np.argmin(on))
            P, on = np.roll(P, -k, 0), np.roll(on, -k)
        else:
            on = binary_dilation(on, iterations=ext)
        ed = np.flatnonzero(np.diff(np.r_[0, on.astype(int), 0]))
        return [P[a:b] for a, b in zip(ed[::2], ed[1::2]) if b - a > 1]

    # ---- one level
    def level(self, z, ap, kind, group):
        import shapely
        t, px = self.tool, self.px
        cusp, self.z = self.o["cusp"], z
        top = max(cusp, min(t.corner_r, ap))
        hc = [cusp] if t.corner_r == 0 else list(np.linspace(cusp, top, 2 + int((top - cusp) / RING)))
        self.rho = np.array([_rad_at(t, h) for h in hc])
        H0 = group["H"]
        self.B0 = np.ascontiguousarray(np.stack([_sdf(H0 > z + h + 0.01, px) for h in hc]))        # the stock this group started from
        past = group["D"]
        self.rr = np.array([[_rad_at(t, z + h - zj) for h in hc] for zj, _, _ in past] + [list(self.rho)])
        self.S0 = self.B0.copy()                                    # per sample: that stock less the levels already cut in this group
        for k, (_, Dj, _) in enumerate(past):
            for m in range(len(hc)):
                if self.rr[k, m] > 0:
                    self.S0[m] = np.minimum(self.S0[m], Dj - self.rr[k, m])
        self.Ds = np.stack([Dj for _, Dj, _ in past] + [np.full(self.H.shape, BIG)])
        self.Ns = np.stack([Nj for _, _, Nj in past] + [np.zeros((*self.H.shape, 4))])
        self.D = self.Ds[-1]                                        # a view: this level's path
        F = self.cl - z - 1e-4                                      # target
        tip = tip_region(F, self.x0, self.y0, px, self.guard, 0.5 * t.r)
        if group["above"] is not None:                              # a lower region lies inside the one above it; smoothing may have broken that by a hair
            tip = _polys(shapely.union_all(tip).intersection(shapely.union_all(group["above"])))
        di, dj, dz = self.kern
        over = np.empty_like(self.H)
        K._dilate(np.ascontiguousarray(self.H), di, dj, dz, over)
        over -= z + ap + cusp + 0.02                                # more than a stepdown of stock under the cutter: a level above could not finish
        body = np.full(self.H.shape, -BIG)
        for zl, R, _ in t.body():
            m = self.Hc > z + zl + 1e-6                             # Hc: a sliver between two passes, thinner than a pixel, still stands in a holder's way
            if m.any():
                # a shank as wide as the cutter rubs on a wall taller than the flutes: it needs the same clearance as a holder; a relieved one may pass the wall
                body = np.maximum(body, (R + self.o["body_clear"] if R > t.r - px else min(R + self.o["body_clear"], t.r - px)) + _sdf(m, px))
        regs = self._cut_back(tip, np.maximum(over, body))
        if kind == "level":
            group["regs"] = regs
        rec = {"z": round(z, 4), "kind": kind, "ap": round(ap, 4), "tip_area_mm2": round(sum(p.area for p in regs), 2)}
        want = self._reach(tip) & self._above(z)
        have = self._reach(regs) & want
        for why, f in (("shank/holder", body), ("stock above", over)):
            a = float((want & ~have).sum()) * px * px
            if a > self.o["min_patch"] and (self._inside & (f > 0)).any():
                self.unreached.append({"z": round(z, 4), "reason": why, "stock_area_mm2": round(a, 2)})
        todo, self.short = [], []
        for p in regs:
            G = self._field(p)
            goal = (G > 0.75 * px - self.rho[0]) & self._above(z)
            if goal.sum() * px * px >= self.o["min_patch"]:
                todo.append((p, G, goal))
        while todo:
            at = self.prog.pos
            k = min(range(len(todo)), key=lambda i: todo[i][0].distance(_pt(at)))
            p, self.G, goal = todo.pop(k)
            self.goal = np.ascontiguousarray(goal.astype(np.uint8))
            for _ in range(2):
                self.clear(p, z)
                self.wall(p, z)
                if self.goal.sum() * px * px < self.o["min_patch"]:
                    break
        left = have & self._above(z)
        rec["left_mm2"] = round(float(left.sum()) * px * px, 3)
        for q in self.short:                                        # slots too short to ramp into, if nothing else took them
            if (left & (np.hypot(self.X - q[0], self.Y - q[1]) < t.r + px)).any():
                self.unreached.append({"z": round(z, 4), "reason": "short slot", "at": [round(float(v), 2) for v in q]})
        group["D"].append((z, self.D, self.Ns[-1]))
        return rec

    def _cut_back(self, tip, bad):
        """tip polygons without the positions where bad > 0 (judged at samples inside them: just outside, uncut wall is expected)"""
        from scipy.ndimage import maximum_filter
        from shapely.ops import unary_union
        self._inside = np.zeros(self.H.shape, bool)
        if not tip:
            return tip
        u = tip[0] if len(tip) == 1 else unary_union(tip)
        self._inside = self._field(u) > 0
        F = np.where(self._inside, bad, -BIG)
        F = np.where(self._inside, F, maximum_filter(F, 3))         # the strip between the last sample and the edge goes with its neighbour
        if F.max() <= 0:
            return tip
        return _polys(u.intersection(unary_union(tip_region(F, self.x0, self.y0, self.px, 0.0))))

    def _above(self, z):
        return np.minimum(self.S0[0], self.D - self.rho[0]) > 0.25 * self.px

    def _reach(self, polys):
        from shapely.ops import unary_union
        if not polys:
            return np.zeros(self.H.shape, bool)
        return self._field(polys[0] if len(polys) == 1 else unary_union(polys)) > 0.75 * self.px - self.rho[0]

    def _field(self, poly):
        """_region_field on this grid. A level asks for the same outline up to three times; the last few are kept"""
        k = poly.wkb
        if k not in self._fields:
            while len(self._fields) > 2:
                self._fields.pop(next(iter(self._fields)))
            self._fields[k] = _region_field(poly, self.X, self.Y, self.px)
        return self._fields[k]


def _polys(g):
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > 1e-4]


def _pt(p):
    from shapely.geometry import Point
    return Point(float(p[0]), float(p[1]))


def rough(prog, target, stock_top, tool, *, stock=None, stepdown, max_engagement_deg=None, stepover=None, leave, stepup=None, z_floor=None, tag="rough",
          engagement_margin_deg=5.0, ramp_deg=3.0, slot_ap=None, cusp=None, clear=0.5, body_clear=0.5, guard=1.0, flats=True, feed=None, fit_tol=0.005,
          min_patch=0.05, min_helix=0.25, max_starts=400):
    """rough `target` (HeightField = the part, its grid = the block outline) out of stock up to stock_top; appends to prog, returns stats.

    stock: HeightField left by earlier tools on the same grid (rest roughing), default the full block. One of max_engagement_deg / stepover (default
    stepover 0.25 d); stepover is turned into its straight-wall engagement angle. leave: stock kept, measured normal to the surface. stepup: terrace height
    wanted between full levels (None: stepdown). z_floor: lowest tip height. cusp: bull/ball only, height above the level below which ridges between passes
    are accepted (default min(corner_r, stepup or stepdown) / 4). guard: inward shrink of the tip region in pixels. feed: mm/min, default tool.feed().
    Returned: stock_after (HeightField), levels, engagement_max_deg per tag (predicted while planning: replay to confirm), unreached (why and how much),
    machinable (HeightField: lowest surface this tool could leave), excess_max_mm (most stock left above it, looking guard + 2 pixels sideways)."""
    if max_engagement_deg is not None and stepover is not None:
        raise ValueError("give max_engagement_deg or stepover, not both")
    limit = max_engagement_deg if max_engagement_deg is not None else engagement_deg(stepover or 0.25 * tool.d, tool.d)
    if not 15.0 + engagement_margin_deg <= limit <= 180.0:
        raise ValueError(f"engagement limit {limit:.1f} deg outside {15 + engagement_margin_deg:.0f}..180")
    if stepdown <= 0 or stepdown > tool.flute_len + 1e-9:
        raise ValueError(f"stepdown {stepdown} must be > 0 and within the flute length {tool.flute_len}")
    if leave < 0 or (stepup is not None and stepup <= 0):
        raise ValueError("leave must be >= 0 and stepup > 0")
    if prog.safe_z < stock_top + prog.clear_z - 1e-9:
        raise ValueError(f"safe_z {prog.safe_z} is not clear of the stock top {stock_top}")
    if not np.isfinite(target.z).all():
        raise ValueError("target height field has holes")
    if stock is None:
        H0 = np.full(target.z.shape, float(stock_top))
    else:
        if stock.z.shape != target.z.shape or max(abs(stock.x0 - target.x0), abs(stock.y0 - target.y0), abs(stock.px - target.px)) > 1e-9:
            raise ValueError("stock must be on the target's grid")
        H0 = np.array(stock.z, float)
        if H0.max() > stock_top + 1e-6:
            raise ValueError("stock is higher than stock_top")
    if cusp is None:
        cusp = 0.25 * min(tool.corner_r, stepup or stepdown)
    o = dict(ramp_deg=ramp_deg, slot_ap=slot_ap or min(stepdown, 0.1 * tool.d), cusp=cusp if tool.corner_r else 0.0, clear=clear, body_clear=body_clear,
             guard=guard, feed=feed, fit_tol=fit_tol, min_patch=min_patch, min_helix=min_helix, max_starts=max_starts)
    R = _Rough(prog, target, H0, stock_top, tool, limit, engagement_margin_deg, leave, tag, o)
    n = R.pad
    if getattr(stock, "standing", None) is not None:                # slivers thinner than a pixel that the cutter before left: nothing to clear, but in the way of a rapid
        R.Hc = np.pad(np.maximum(H0, stock.standing), n, constant_values=AIR)
    core = (slice(n, -n), slice(n, -n))
    z_min = float(R.cl[core].min()) if z_floor is None else max(z_floor, float(R.cl[core].min()))
    prog.use(tool)
    prog.rapid(z=prog.safe_z)
    levels, group = [], None
    if z_min < stock_top - 1e-6:
        for z, ap, kind in plan_levels(R.cl[core], stock_top, z_min, stepdown, stepup, 0.5 * math.pi * tool.r ** 2 if flats else None, target.px):
            if kind == "level":
                group = {"H": R.H.copy(), "D": [], "above": group and group["regs"]}
            levels.append(R.level(z, ap, kind, group))
    prog.rapid(z=prog.safe_z)
    after = target.like(R.H[core])
    after.standing = R.Hc[core].copy()
    low = machinable(R.hf.like(np.maximum(R.cl, z_min)), tool)
    from scipy.ndimage import maximum_filter
    near = maximum_filter(low.z, 2 * (math.ceil(guard) + 2) + 1)[core]                      # guard + 2 pixels sideways: the wall's own uncertainty
    ex = np.maximum(after.z - np.minimum(near, H0), 0.0)
    return {"note": NOTE, "tool": tool.id, "limit_deg": round(limit, 2), "engagement_max_deg": {k: round(v, 2) for k, v in R.eng.items()}, **R.n,
            "feed_mm_min": round(R.feed, 1), "levels": levels, "unreached": R.unreached, "left_mm2": round(sum(r["left_mm2"] for r in levels), 3),
            "volume_removed_mm3": round(float((H0 - after.z).sum()) * target.px ** 2, 1), "excess_max_mm": round(float(ex.max()), 3),
            "stock_after": after, "machinable": target.like(low.z[core])}


def machinable(cl, tool):
    """lowest stock a tool can leave when its tip may go anywhere on or above the tip surface `cl` (grey erosion, pixel accurate)"""
    n = int(math.ceil(tool.r / cl.px))
    k = np.arange(-n, n + 1)
    di, dj = np.meshgrid(k, k)
    rho = np.hypot(di, dj) * cl.px
    m = rho <= tool.r + 1e-9
    out = np.empty_like(cl.z)
    K._dilate(np.ascontiguousarray(-cl.z), di[m].astype(np.int64), dj[m].astype(np.int64), tool.profile(rho[m]), out)
    return cl.like(-out)
