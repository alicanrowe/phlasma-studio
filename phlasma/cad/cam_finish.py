"""3-axis finishing toolpaths on a triangle mesh with ball, bull and flat cutters: raster, waterline, steep/shallow split, rest and pencil.
Simulation only, nothing cut (cam3d_core.NOTE). Own code; no CAM library is used or copied.

Drop-cutter. The cutter's lower surface is the convex height function f(rho) of Tool3.profile. The lowest tip height at (x, y) that leaves a triangle
untouched is max over its points p of p_z - f(|p_xy - (x, y)|). The maximum sits on a vertex (closed form), inside an edge (p_z - f is concave along an
edge: one root, closed form for ball and flat, bracketed Newton for bull) or inside the facet (closed form from the facet normal). Every case is exact
to rounding. The same maximum gives the contact normal, and the gradient of the tip height is -n_xy / n_z.

Paths are 1D profiles of that function, subdivided until flat within `tol`, reduced, then RAISED where a chord would cut in: path error is leftover up to tol,
gouge at most tol/8 (between samples). Waterlines are contours of "tip height > z", found by bisection on a grid and refined with a cutter that is tol/2 too wide.
Limits: between samples (R/16 apart) a feature can hide at most about (R/32)^2 / 2R high (ball) or deep sideways (flat); the mesh is taken as the truth
(its own chord error comes on top); holder and shank are NOT checked; stock is assumed to be within `stock` mm of the surface; not thread-safe."""
from __future__ import annotations

import math

import numba as nb
import numpy as np

from . import cam as C
from .cam3d_core import NOTE, Tool3  # noqa: F401  (NOTE is re-exported: every output must carry it)

EPS_Z = 1e-6                     # mm: "tip height > z" for waterlines; a floor exactly at z is free
NONE = -1e30
RIM = 0.005                      # mm: touch-up does not count on the outermost edge of a cutter (G-code is rounded)


# ---------------------------------------------------------------- drop-cutter kernels

@nb.njit(cache=True)
def _build_index(tri, x0, y0, cell, nx, ny):
    n = tri.shape[0]
    bb = np.empty((n, 4))
    zmax = np.empty(n)
    nrm = np.zeros((n, 3))
    ptr = np.zeros(nx * ny + 1, np.int64)
    rng = np.empty((n, 4), np.int64)
    for t in range(n):
        a, b, c = tri[t, 0], tri[t, 1], tri[t, 2]
        bb[t, 0], bb[t, 1] = min(a[0], b[0], c[0]), min(a[1], b[1], c[1])
        bb[t, 2], bb[t, 3] = max(a[0], b[0], c[0]), max(a[1], b[1], c[1])
        zmax[t] = max(a[2], b[2], c[2])
        u, v = b - a, c - a
        w = np.array([u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]])
        L = math.sqrt(w[0] ** 2 + w[1] ** 2 + w[2] ** 2)
        if L > 1e-14:
            nrm[t] = w / L if w[2] >= 0 else -w / L
        for k in range(4):
            rng[t, k] = min(max(int(math.floor((bb[t, k] - (x0 if k % 2 == 0 else y0)) / cell)), 0), (nx if k % 2 == 0 else ny) - 1)
        for j in range(rng[t, 1], rng[t, 3] + 1):
            for i in range(rng[t, 0], rng[t, 2] + 1):
                ptr[j * nx + i + 1] += 1
    ptr = np.cumsum(ptr)
    fill = ptr[:-1].copy()
    items = np.empty(ptr[-1], np.int64)
    cmax = np.full(nx * ny, NONE)
    for t in range(n):
        for j in range(rng[t, 1], rng[t, 3] + 1):
            for i in range(rng[t, 0], rng[t, 2] + 1):
                k = j * nx + i
                items[fill[k]] = t
                fill[k] += 1
                cmax[k] = max(cmax[k], zmax[t])
    return bb, zmax, nrm, ptr, items, cmax


@nb.njit(cache=True)
def _f(rho, R, rc):
    q = rho - (R - rc)
    if q <= 0.0:
        return 0.0
    return rc - math.sqrt(max(rc * rc - q * q, 0.0))


@nb.njit(cache=True)
def _edge_s(d, m, R, rc):
    """distance along an edge (slope m >= 0, perpendicular distance d < R from the axis) from the foot point to the contact: argmax of m s - f(hypot(d, s))"""
    smax = math.sqrt(R * R - d * d)
    if m <= 0.0:
        return 0.0
    if rc <= 0.0:
        return smax
    rf = R - rc
    if rf <= 0.0:
        return smax * m / math.sqrt(1.0 + m * m)
    # contact at corner angle th, rho = rf + rc sin(th): sin(th) s - m cos(th) rho = 0, increasing in th
    lo = 0.0 if d <= rf else math.asin(min((d - rf) / rc, 1.0))
    hi = 0.5 * math.pi
    th = 0.5 * (lo + hi)
    for _ in range(80):
        sn, cs = math.sin(th), math.cos(th)
        rho = rf + rc * sn
        s = math.sqrt(max(rho * rho - d * d, 0.0))
        h = sn * s - m * cs * rho
        if h > 0.0:
            hi = th
        else:
            lo = th
        if hi - lo < 1e-12:
            break
        new = NONE
        if s > 1e-12:
            dh = cs * s + sn * rho * rc * cs / s + m * sn * rho - m * cs * cs * rc
            if dh > 0.0:
                new = th - h / dh
        if not lo < new < hi:
            new = 0.5 * (lo + hi)
        if abs(new - th) < 1e-11:                                   # the height is stationary here: its error is of the order of this squared
            th = new
            break
        th = new
    rho = rf + rc * math.sin(th)
    return math.sqrt(max(rho * rho - d * d, 0.0))


@nb.njit(cache=True)
def _drop1(x, y, R, rc, ix, out, start=NONE):
    """tip height (with start: only whether it is above start, the first height found above it ends the search); out = contact normal (3), contact point (3), contact type (0 none, 1 facet, 2 edge, 3 vertex)"""
    tri, bb, zmax, nrm, ptr, items, cmax, stamp, x0, y0, cell, nx, ny = ix
    best = start
    out[:] = 0.0
    out[2] = 1.0
    rf = R - rc
    nt = tri.shape[0]
    stamp[nt] += 1
    q = stamp[nt]
    i0, i1 = max(int(math.floor((x - R - x0) / cell)), 0), min(int(math.floor((x + R - x0) / cell)), nx - 1)
    j0, j1 = max(int(math.floor((y - R - y0) / cell)), 0), min(int(math.floor((y + R - y0) / cell)), ny - 1)
    if i0 > i1 or j0 > j1:
        return best
    ic, jc = min(max(int(math.floor((x - x0) / cell)), i0), i1), min(max(int(math.floor((y - y0) / cell)), j0), j1)
    nci = i1 - i0 + 1
    first = (jc - j0) * nci + ic - i0
    for kk in range(-1, nci * (j1 - j0 + 1)):                       # the cell under the axis first: it prunes most of the others
        k = first if kk < 0 else kk
        if kk == first:
            continue
        i, j = i0 + k % nci, j0 + k // nci
        g = j * nx + i
        if cmax[g] <= best:
            continue
        cx, cy = x0 + i * cell, y0 + j * cell
        ddx, ddy = max(cx - x, 0.0, x - cx - cell), max(cy - y, 0.0, y - cy - cell)
        dm = math.sqrt(ddx * ddx + ddy * ddy)
        # border cells also hold triangles that reach beyond the grid: no distance pruning there
        if 0 < i < nx - 1 and 0 < j < ny - 1 and (dm > R or cmax[g] - _f(dm, R, rc) <= best):
            continue
        for p in range(ptr[g], ptr[g + 1]):
            if best > start > NONE:
                return best
            t = items[p]
            if stamp[t] == q:
                continue
            stamp[t] = q
            ddx, ddy = max(bb[t, 0] - x, 0.0, x - bb[t, 2]), max(bb[t, 1] - y, 0.0, y - bb[t, 3])
            dm = math.sqrt(ddx * ddx + ddy * ddy)
            if dm > R or zmax[t] - _f(dm, R, rc) <= best:
                continue
            # facet
            n0, n1, n2 = nrm[t, 0], nrm[t, 1], nrm[t, 2]
            if n2 > 1e-9:
                h = math.sqrt(n0 * n0 + n1 * n1)
                px, py = x, y
                if h > 1e-12:
                    px -= rf * n0 / h + rc * n0
                    py -= rf * n1 / h + rc * n1
                ax, ay = tri[t, 0, 0], tri[t, 0, 1]
                # tip height on the facet's whole plane: nothing on the triangle can hold the cutter higher
                if tri[t, 0, 2] - (n0 * (px - ax) + n1 * (py - ay)) / n2 + rc * n2 - rc <= best + 1e-12:
                    continue
                e0, e1 = tri[t, 1, 0] - ax, tri[t, 1, 1] - ay
                f0, f1 = tri[t, 2, 0] - ax, tri[t, 2, 1] - ay
                det = e0 * f1 - f0 * e1
                if abs(det) > 1e-300:
                    u = ((px - ax) * f1 - f0 * (py - ay)) / det
                    v = (e0 * (py - ay) - (px - ax) * e1) / det
                    if u >= -1e-10 and v >= -1e-10 and u + v <= 1.0 + 1e-10:
                        pz = tri[t, 0, 2] + u * (tri[t, 1, 2] - tri[t, 0, 2]) + v * (tri[t, 2, 2] - tri[t, 0, 2])
                        z = pz + rc * n2 - rc
                        if z > best:
                            best = z
                            out[0], out[1], out[2], out[3], out[4], out[5], out[6] = n0, n1, n2, px, py, pz, 1.0
            for e in range(3):
                # vertex
                vx, vy, vz = tri[t, e, 0], tri[t, e, 1], tri[t, e, 2]
                rho = math.sqrt((vx - x) ** 2 + (vy - y) ** 2)
                if rho <= R and vz > best:
                    z = vz - _f(rho, R, rc)
                    if z > best:
                        best = z
                        sn = min(max(rho - rf, 0.0) / rc, 1.0) if rc > 0 else 0.0
                        cs = math.sqrt(max(1.0 - sn * sn, 0.0))
                        w = sn / rho if rho > 0 else 0.0
                        out[0], out[1], out[2], out[3], out[4], out[5], out[6] = (x - vx) * w, (y - vy) * w, cs, vx, vy, vz, 3.0
                # edge
                k2 = (e + 1) % 3
                ux, uy, uz = tri[t, k2, 0] - vx, tri[t, k2, 1] - vy, tri[t, k2, 2] - vz
                L = math.sqrt(ux * ux + uy * uy)
                if L < 1e-12 or max(vz, vz + uz) <= best:
                    continue
                ux /= L
                uy /= L
                foot = (x - vx) * ux + (y - vy) * uy
                d = abs((x - vx) * uy - (y - vy) * ux)
                if d >= R:
                    continue
                m = uz / L
                am = abs(m)
                if rf > 0.0 and rc > 0.0 and am > 1e-9 and d > 1e-9:
                    # cheap upper bound before the root search: the plane through the edge that a ball of radius R would touch
                    s = math.sqrt(R * R - d * d) * am / math.sqrt(1.0 + am * am)
                    rho = math.sqrt(d * d + s * s)
                    tn = am * rho / s
                    cs = 1.0 / math.sqrt(1.0 + tn * tn)
                    if vz + m * (foot + (s if m >= 0 else -s)) - tn * (rho - rf - rc * tn * cs) + rc * cs - rc <= best + 1e-12:
                        continue
                s = _edge_s(d, am, R, rc)
                sl = foot + (s if m >= 0 else -s)
                if not 0.0 < sl < L:
                    continue                                        # concave along the edge: the nearer end is a vertex case
                rho = math.sqrt(d * d + s * s)
                pz = vz + m * sl
                z = pz - _f(rho, R, rc)
                if z > best:
                    best = z
                    px, py = vx + ux * sl, vy + uy * sl
                    if s > 1e-12:
                        tn = abs(m) * rho / s
                        cs = 1.0 / math.sqrt(1.0 + tn * tn)
                        sn = tn * cs
                    else:
                        sn = min(max(rho - rf, 0.0) / rc, 1.0) if rc > 0 else 0.0
                        cs = math.sqrt(max(1.0 - sn * sn, 0.0))
                    w = sn / rho if rho > 0 else 0.0
                    out[0], out[1], out[2], out[3], out[4], out[5], out[6] = (x - px) * w, (y - py) * w, cs, px, py, pz, 2.0
    return best


# a cutter for the kernels is (R, rc, lift, floor): tip = max(drop + lift, floor)
@nb.njit(cache=True)
def _tip(x, y, T, ix, out):
    z = _drop1(x, y, T[0], T[1], ix, out) + T[2]
    if z < T[3] - 1e-9:                                              # a real floor at the same height stays a contact
        out[:] = 0.0
        out[2] = 1.0
    return max(z, T[3])


@nb.njit(cache=True)
def _tip_many(P, T, ix):
    z = np.empty(P.shape[0])
    o = np.empty((P.shape[0], 7))
    for i in range(P.shape[0]):
        z[i] = _tip(P[i, 0], P[i, 1], T, ix, o[i])
    return z, o


@nb.njit(cache=True)
def _tip_under(P, T, ix, most):
    """_tip_many() for a caller who only wants heights up to most[i]: over it, any number over it"""
    z, o = np.empty(P.shape[0]), np.empty(7)
    for i in range(P.shape[0]):
        z[i] = T[3]
        if T[3] <= most[i]:
            z[i] = _drop1(P[i, 0], P[i, 1], T[0], T[1], ix, o, most[i] - T[2]) + T[2]
            if not z[i] > most[i]:                                  # not over it: the height itself, please
                z[i] = _tip(P[i, 0], P[i, 1], T, ix, o)
    return z


@nb.njit(cache=True)
def _excess(x, y, z, o, T2, ix, tmp):
    """how far (mm, along the surface normal) the bigger tool T2 stays off the contact point o of the small tool: 0 = it reaches it"""
    if o[6] == 0.0:
        return 0.0
    R, rc = T2[0], T2[1]
    h = math.sqrt(o[0] ** 2 + o[1] ** 2)
    want = o[5] + rc * o[2] - rc + T2[2]
    if h < 1e-6 and R > rc:                                          # flat bottom on a flat spot: any place under the flat will do, 17 are tried
        e = _tip(o[3], o[4], T2, ix, tmp) - want
        for k in range(16):
            r = (R - rc) * (1.0 if k % 2 == 0 else 0.5)
            a = k * math.pi / 8
            e = min(e, _tip(o[3] + r * math.cos(a), o[4] + r * math.sin(a), T2, ix, tmp) - want)
        return max(e, 0.0)
    px, py = o[3] + rc * o[0], o[4] + rc * o[1]
    if h > 1e-12:
        px += (R - rc) * o[0] / h
        py += (R - rc) * o[1] / h
    return max(_tip(px, py, T2, ix, tmp) - want, 0.0) * o[2]


@nb.njit(cache=True)
def _inside(mode, x, y, par, T, T2, ix, o, tmp):
    """predicates whose boundaries get traced. 0: the tool at height par[0] would cut (waterline); 1: steeper than tan = par[0], also by a jump within
    par[1]; 2: the bigger tool T2 leaves more than par[0]"""
    if mode == 0:
        lim = par[0] + EPS_Z
        return T[3] > lim or _drop1(x, y, T[0], T[1], ix, o, lim - T[2]) > lim - T[2]
    z = _tip(x, y, T, ix, o)
    if mode == 1:
        if math.sqrt(o[0] ** 2 + o[1] ** 2) > par[0] * o[2]:
            return True
        if par[1] > 0:
            for k in range(8):
                a = k * math.pi / 4
                if abs(_tip(x + par[1] * math.cos(a), y + par[1] * math.sin(a), T, ix, tmp) - z) > par[0] * par[1]:
                    return True
        return False
    return _excess(x, y, z, o, T2, ix, tmp) > par[0]


@nb.njit(cache=True)
def _inside_many(mode, P, par, T, T2, ix):
    r = np.empty(P.shape[0], np.bool_)
    o, tmp = np.empty(7), np.empty(7)
    for i in range(P.shape[0]):
        r[i] = _inside(mode, P[i, 0], P[i, 1], par, T, T2, ix, o, tmp)
    return r


@nb.njit(cache=True)
def _cross(mode, xo, yo, xi, yi, par, T, T2, ix, o, tmp, eps):
    """bisect between a free and an inside point; returns the free side"""
    L = math.hypot(xi - xo, yi - yo)
    while L > eps:
        xm, ym = 0.5 * (xo + xi), 0.5 * (yo + yi)
        if _inside(mode, xm, ym, par, T, T2, ix, o, tmp):
            xi, yi = xm, ym
        else:
            xo, yo = xm, ym
        L *= 0.5
    return xo, yo


@nb.njit(cache=True)
def _cross_many(mode, E, par, T, T2, ix, eps):
    o, tmp = np.empty(7), np.empty(7)
    out = np.empty((E.shape[0], 2))
    for i in range(E.shape[0]):
        out[i, 0], out[i, 1] = _cross(mode, E[i, 0], E[i, 1], E[i, 2], E[i, 3], par, T, T2, ix, o, tmp, eps)
    return out


@nb.njit(cache=True)
def _refine_ring(mode, P, par, T, T2, ix, dev, lmin, eps):
    """closed contour: put a boundary point on the normal of every chord until the chord is within dev of it (midpoint test, chords start <= 1 cell)"""
    o, tmp = np.empty(7), np.empty(7)
    out = [(P[0, 0], P[0, 1])]
    n = P.shape[0]
    for i in range(n):
        st = [(P[(i + 1) % n, 0], P[(i + 1) % n, 1])]
        ax, ay = P[i, 0], P[i, 1]
        while len(st):
            bx, by = st[-1]
            dx, dy = bx - ax, by - ay
            L = math.hypot(dx, dy)
            done = L <= lmin
            if not done:
                mx, my = 0.5 * (ax + bx), 0.5 * (ay + by)
                nx, ny = -dy / L, dx / L                              # left of travel = free side
                ins = _inside(mode, mx, my, par, T, T2, ix, o, tmp)
                sg = 1.0 if ins else -1.0
                a, t, hit = 0.0, dev, False
                while t <= L:
                    if _inside(mode, mx + sg * t * nx, my + sg * t * ny, par, T, T2, ix, o, tmp) != ins:
                        hit = True
                        break
                    a, t = t, 2 * t
                if hit and a > 0.0:
                    u, v = (t, a) if ins else (a, t)                 # u free, v inside
                    qx, qy = _cross(mode, mx + sg * u * nx, my + sg * u * ny, mx + sg * v * nx, my + sg * v * ny, par, T, T2, ix, o, tmp, eps)
                    st.append((qx, qy))
                    continue
            out.append((bx, by))
            ax, ay = bx, by
            st.pop()
    return np.array(out)


@nb.njit(cache=True)
def _profile_line(ax, ay, bx, by, T, ix, ds, hmin, dev):
    """samples (s, z) of the tip height along a segment: spacing <= ds, halved while a midpoint is off its chord by more than dev, down to hmin.
    A jump (vertical wall) becomes a vertical move on its low side."""
    o = np.empty(7)
    L = math.hypot(bx - ax, by - ay)
    n = max(1, int(math.ceil(L / ds)))
    S, Z = [0.0], [_tip(ax, ay, T, ix, o)]
    for i in range(n):
        s1 = L * (i + 1) / n
        f = s1 / L if L > 0 else 0.0
        st = [(s1, _tip(ax + f * (bx - ax), ay + f * (by - ay), T, ix, o))]
        while len(st):
            s0, z0 = S[-1], Z[-1]
            s1, z1 = st[-1]
            h = s1 - s0
            if h > hmin:
                sm = 0.5 * (s0 + s1)
                zm = _tip(ax + sm / L * (bx - ax), ay + sm / L * (by - ay), T, ix, o)
                if abs(zm - 0.5 * (z0 + z1)) > dev:
                    st.append((sm, zm))
                    continue
                S.append(sm)
                Z.append(zm)
                S.append(s1)
                Z.append(z1)
            else:
                if abs(z1 - z0) > dev:
                    S.append(s0 if z0 < z1 else s1)
                    Z.append(max(z0, z1))
                S.append(s1)
                Z.append(z1)
            st.pop()
    return np.array(S), np.array(Z)


@nb.njit(cache=True)
def _reduce(S, Z, tol):
    """Douglas-Peucker on a profile: a sample may sit above its chord by tol/2 (vertical) or below it by tol/2 (normal to the chord). Then each kept
    point is raised by what its chords cut into the samples, so the path never dips below a sample and stays within about tol of it. Between samples the
    surface was seen to be flat within tol/8: that much can still be cut too deep."""
    n = S.shape[0]
    keep = np.zeros(n, np.bool_)
    keep[0] = keep[n - 1] = True
    st = [(0, n - 1)]
    while len(st):
        a, b = st.pop()
        if b - a < 2:
            continue
        h = S[b] - S[a]
        m = (Z[b] - Z[a]) / h if h > 1e-12 else 0.0
        c = 1.0 / math.sqrt(1.0 + m * m)
        w, k = 0.0, -1
        for i in range(a + 1, b):
            if h > 1e-12:
                e = Z[i] - Z[a] - m * (S[i] - S[a])
                e = e if e > 0 else -e * c
            else:
                e = max(min(Z[a], Z[b]) - Z[i], Z[i] - max(Z[a], Z[b]), 0.0)
            if e > w:
                w, k = e, i
        if w > 0.5 * tol:
            keep[k] = True
            st.append((a, k))
            st.append((k, b))
    I = np.nonzero(keep)[0]
    up = np.zeros(I.shape[0])
    for j in range(I.shape[0] - 1):
        a, b = I[j], I[j + 1]
        h = S[b] - S[a]
        if h > 1e-12:
            for i in range(a + 1, b):
                e = Z[i] - Z[a] - (Z[b] - Z[a]) * (S[i] - S[a]) / h
                up[j], up[j + 1] = max(up[j], e), max(up[j + 1], e)
    return S[I], Z[I] + up


@nb.njit(cache=True)
def _min_clear(P, T, ix, ds):
    """min over a 3D polyline (sampled every ds) of z - tip height"""
    o = np.empty(7)
    w = 1e30
    for i in range(P.shape[0] - 1):
        L = math.sqrt(((P[i + 1] - P[i]) ** 2).sum())
        n = max(1, int(math.ceil(L / ds)))
        for k in range(n + 1):
            q = P[i] + (P[i + 1] - P[i]) * (k / n)
            w = min(w, q[2] - _tip(q[0], q[1], T, ix, o))
    return w


@nb.njit(cache=True)
def _creases(E, cosmin, T, ix):
    """grid edges whose end normals differ: bisect to the spot where the normal jumps. Rows: x, y, ok (concave jump above the limit)"""
    out = np.zeros((E.shape[0], 3))
    oa, ob, om = np.empty(7), np.empty(7), np.empty(7)
    for i in range(E.shape[0]):
        ax, ay, bx, by = E[i]
        L = math.hypot(bx - ax, by - ay)
        ux, uy = (bx - ax) / L, (by - ay) / L
        za, zb = _tip(ax, ay, T, ix, oa), _tip(bx, by, T, ix, ob)
        while L > 1e-6:
            mx, my = 0.5 * (ax + bx), 0.5 * (ay + by)
            zm = _tip(mx, my, T, ix, om)
            da, db = oa[0] * om[0] + oa[1] * om[1] + oa[2] * om[2], ob[0] * om[0] + ob[1] * om[1] + ob[2] * om[2]
            if da < db:
                bx, by, zb = mx, my, zm
                ob[:] = om
            else:
                ax, ay, za = mx, my, zm
                oa[:] = om
            L *= 0.5
        if oa[0] * ob[0] + oa[1] * ob[1] + oa[2] * ob[2] < cosmin:
            ga = -(oa[0] * ux + oa[1] * uy) / max(oa[2], 1e-9)
            gb = -(ob[0] * ux + ob[1] * uy) / max(ob[2], 1e-9)
            out[i, 2] = 1.0 if gb > ga and (oa[6] if za <= zb else ob[6]) > 0 else 0.0      # not against z_floor: nothing is there
        out[i, 0], out[i, 1] = (ax, ay) if za <= zb else (bx, by)
    return out


# ---------------------------------------------------------------- mesh + cutter

class Mesh:
    """triangle soup (n, 3, 3) with the spatial grid that the drop-cutter uses; build once, share between tools"""

    def __init__(self, tri, cell=None):
        tri = np.ascontiguousarray(tri, dtype=np.float64)
        if tri.ndim != 3 or tri.shape[1:] != (3, 3) or not len(tri) or not np.isfinite(tri).all():
            raise ValueError("mesh: need a finite (n, 3, 3) triangle array")
        lo, hi = tri.min((0, 1)), tri.max((0, 1))
        self.tri, self.lo, self.hi = tri, lo, hi
        span = max(hi[0] - lo[0], hi[1] - lo[1], 1e-6)
        cell = max(1.5 * float(np.median(np.ptp(tri[:, :, :2], axis=1).max(1))), span / 200.0) if cell is None else cell
        cell = min(cell, span / 24.0)
        nx, ny = int((hi[0] - lo[0]) / cell) + 1, int((hi[1] - lo[1]) / cell) + 1
        bb, zmax, nrm, ptr, items, cmax = _build_index(tri, lo[0], lo[1], cell, nx, ny)
        self.ix = (tri, bb, zmax, nrm, ptr, items, cmax, np.zeros(len(tri) + 1, np.int64), float(lo[0]), float(lo[1]), float(cell), nx, ny)


class Surface:
    """cutter-location surface of one tool on a mesh. `leave` mm of stock stays (grown tool); the tip never goes below z_floor (default: mesh bottom,
    also where there is no mesh under the tool; a surface that still slopes at the mesh bottom needs a lower floor to be finished to its edge). `widen` grows the tool sideways only."""

    def __init__(self, mesh, tool, leave=0.0, z_floor=None, widen=0.0):
        self.mesh = mesh if isinstance(mesh, Mesh) else Mesh(mesh)
        self.tool, self.leave = tool, leave
        self.z_floor = float(self.mesh.lo[2] if z_floor is None else z_floor)
        self.T = (float(tool.r + leave + widen), float(tool.corner_r + leave), float(leave), self.z_floor)
        self.ds = tool.r / 16.0

    def drop(self, xy):
        """tip heights, contact normals (n, 3), contact points (n, 3), contact type (0 floor or nothing, 1 facet, 2 edge, 3 vertex)"""
        z, o = _tip_many(np.ascontiguousarray(np.atleast_2d(np.asarray(xy, float))), self.T, self.mesh.ix)
        return z, o[:, :3], o[:, 3:6], o[:, 6].astype(int)

    def z(self, xy, most=None):
        """tip heights. most (n,): where the height is over it, any number over it will do"""
        if most is not None:
            return _tip_under(np.ascontiguousarray(np.atleast_2d(np.asarray(xy, float))), self.T, self.mesh.ix, np.ascontiguousarray(most, dtype=float))
        return self.drop(xy)[0]

    def clearance(self, pts, ds=None):
        """min of z - tip height along a 3D polyline"""
        return float(_min_clear(np.ascontiguousarray(np.asarray(pts, float)), self.T, self.mesh.ix, ds or self.ds))


def drop_cutter(tri, tool, xy, leave=0.0, z_floor=NONE):
    """exact lowest gouge-free tip height at each xy, contact normals, points and types. No triangle under the cutter: z_floor (-1e30)"""
    return Surface(tri, tool, leave, z_floor).drop(xy)


# ---------------------------------------------------------------- scallops, effective diameter

def scallop_height(R, s):
    """cusp between two ball passes a distance s apart along a flat (possibly tilted) surface: h = R - sqrt(R^2 - (s/2)^2), plain geometry"""
    return R - math.sqrt(max(R * R - 0.25 * s * s, 0.0))


def stepover_for_scallop(R, h):
    """inverse of scallop_height: s = 2 sqrt(h (2R - h))"""
    return 2.0 * math.sqrt(h * (2.0 * R - h)) if h < R else 2.0 * R


def ball_effective_diameter(d, ap, tilt_deg=0.0):
    """largest diameter of a ball nose that cuts at axial depth ap, tool axis tilted tilt_deg from the surface normal:
    Deff = 2 sqrt(ap (D - ap)); tilted: Deff = D sin(tilt + acos((D - 2 ap) / D)), D once that angle passes 90 deg (the ball's equator cuts).
    Source: Harvey Performance, "Ball Nose Milling Strategy Guide", figures 2 and 5 and the 15 deg table,
    https://www.harveyperformance.com/in-the-loupe/ball-nose-milling-strategy-guide/ (published 2017-06-26, modified 2023-10-12)."""
    if not 0 < ap:
        raise ValueError("ap must be > 0")
    a = math.radians(tilt_deg) + math.acos(max(1.0 - 2.0 * min(ap, 0.5 * d) / d, -1.0))
    return d if a >= 0.5 * math.pi else d * math.sin(a)


def ball_feed(tool, ap, tilt_deg=0.0):
    """(rpm, feed mm/min) that keep the tool's surface speed at the effective diameter, rpm capped at tool.max_rpm; chip load is tool.fz_mm, no thinning"""
    if tool.vc_m_min <= 0:
        raise ValueError("tool.vc_m_min is needed")
    rpm = min(C.spindle_rpm(tool.vc_m_min, ball_effective_diameter(tool.d, ap, tilt_deg)), tool.max_rpm)
    return rpm, rpm * tool.flutes * tool.fz_mm


def _cusp(tool, a, am, b, na, nm, nb_, t, step):
    """cusp height between parallel passes `step` apart in XY: tips a and b (n, 3), am the tip halfway, normals, t the feed direction on the surface.
    Ball: the crossing of two balls against the centre curve through am, which brings in slope and curvature. Bull: the same with the spheres of the
    corner radius at the contact, or, when that is lower, the flat cutter's estimate: step triangle across plus (R - sqrt(R^2 - step^2/4)) sin(slope)
    along the feed. Also returns which rows are smooth; at a crease or a wall the cusp is a corner no stepover removes (pencil, outline, waterline)."""
    rc, rf = tool.corner_r, tool.r - tool.corner_r
    n3 = [na, nm, nb_]
    c3 = [a, am, b]
    if rc > 0 and rf > 1e-9:
        c3 = [p + np.column_stack([rf * n[:, :2] / np.maximum(np.hypot(n[:, 0], n[:, 1]), 1e-12)[:, None], 0 * n[:, 2]]) for p, n in zip(c3, n3)]
    w = c3[2] - c3[0]
    w = w - t * (w * t).sum(1)[:, None]
    D = np.linalg.norm(w, axis=1)
    v = c3[1] - 0.5 * (c3[0] + c3[2])
    v = v - t * (v * t).sum(1)[:, None]
    up = na + nb_
    up = up - t * (up * t).sum(1)[:, None]
    up = up - w * ((up * w).sum(1) / np.maximum(D * D, 1e-18))[:, None]
    sag = (v * up).sum(1) / np.maximum(np.linalg.norm(up, axis=1), 1e-12)
    arc = np.where(D < 2 * rc, rc - np.sqrt(np.maximum(rc * rc - 0.25 * D * D, 0.0)), np.inf) if rc > 0 else np.full(len(D), np.inf)
    dz, cs = np.abs(b[:, 2] - a[:, 2]), np.minimum(na[:, 2], nb_[:, 2])
    smooth = (np.hypot(step, dz) * cs <= 1.5 * step + 1e-9) & ((na * nb_).sum(1) > math.cos(math.radians(40)))
    if rc > 0:
        smooth &= sag > -2.0 * np.where(np.isfinite(arc), arc, rc) - 1e-9
    h = np.maximum(arc - sag, 0.0)
    if rf > 1e-9:
        tri = dz * step / np.hypot(dz, step) + (tool.r - math.sqrt(max(tool.r ** 2 - 0.25 * step * step, 0.0))) * np.abs(t[:, 2])
        level = np.minimum(np.minimum(na[:, 2], nm[:, 2]), nb_[:, 2]) > 1 - 1e-9
        h = np.where(level | ~np.isfinite(h), tri, np.minimum(h, tri))
    return h, smooth


# ---------------------------------------------------------------- regions

def _boundary(mesh, tool, boundary, overrun, leave=0.0):
    """where the tool CENTRE may go: machining boundary (polygon or (x0, y0, x1, y1), default mesh outline box) grown by overrun (default just over R)"""
    import shapely
    if boundary is None:
        boundary = (mesh.lo[0], mesh.lo[1], mesh.hi[0], mesh.hi[1])
    g = shapely.box(*boundary) if isinstance(boundary, (tuple, list)) and np.ndim(boundary[0]) == 0 else C.regions_from(boundary)
    g = g.buffer(tool.r + leave + 0.05 if overrun is None else overrun, quad_segs=32)
    if g.is_empty:
        raise ValueError("machining boundary is empty")
    return g


def _polys(g):
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > 1e-9]


def _lines(g):
    return [q for p in getattr(g, "geoms", [g]) for q in ([p] if p.geom_type == "LineString" else _lines(p) if hasattr(p, "geoms") else []) if q.length > 1e-9]


class _Grid:
    """nodes over a region with two spare cells all round, and the contour tracer"""

    def __init__(self, sf, region, g):
        x0, y0, x1, y1 = region.bounds
        self.sf, self.g, self.x0, self.y0 = sf, g, x0 - 2.5 * g, y0 - 2.5 * g
        self.nx, self.ny = int((x1 - x0) / g) + 6, int((y1 - y0) / g) + 6
        X, Y = np.meshgrid(self.x0 + np.arange(self.nx) * g, self.y0 + np.arange(self.ny) * g)
        self.P = np.stack([X, Y], -1)
        z, n, _, _ = sf.drop(self.P.reshape(-1, 2))
        self.z, self.n = z.reshape(X.shape), n.reshape(X.shape + (3,))

    def rings(self, inside, border, mode, par, sf=None, T2=None, dev=0.002, lmin=None, eps=1e-7):
        """closed contours of a predicate, its inside on the RIGHT of travel (climb milling for M3), points on the free side"""
        sf = sf or self.sf
        T2 = T2 or sf.T
        A = inside.copy()
        A[0], A[-1], A[:, 0], A[:, -1] = border, border, border, border
        nx = self.nx
        E, nxt = {}, {}
        c = np.stack([A[:-1, :-1], A[:-1, 1:], A[1:, 1:], A[1:, :-1]], -1)
        off = ((0, 0), (0, 1), (1, 1), (1, 0))

        def key(j, i, e):                                            # global edge id: horizontal (j, i) or vertical
            return {0: (0, j, i), 1: (1, j, i + 1), 2: (0, j + 1, i), 3: (1, j, i)}[e]
        for j, i in zip(*np.nonzero(c.any(-1) & ~c.all(-1))):
            b = c[j, i]
            enter = [e for e in range(4) if not b[e] and b[(e + 1) % 4]]
            leave = [e for e in range(4) if b[e] and not b[(e + 1) % 4]]
            for e in enter + leave:
                k = key(j, i, e)
                if k not in E:
                    p, q = [self.P[j + off[m][0], i + off[m][1]] for m in (e, (e + 1) % 4)]
                    E[k] = (*p, *q) if not b[e] else (*q, *p)
            if len(enter) == 1:
                nxt[key(j, i, enter[0])] = key(j, i, leave[0])
            else:
                mid = _inside_many(mode, self.P[j:j + 1, i] + 0.5 * self.g, par, sf.T, T2, sf.mesh.ix)[0]
                for e in enter:                                      # joined through the middle: cut off the free corners, else the inside ones
                    nxt[key(j, i, e)] = key(j, i, (e - 1) % 4 if mid else (e + 1) % 4)
        if not E:
            return []
        keys = list(E)
        pts = dict(zip(keys, _cross_many(mode, np.array([E[k] for k in keys], float), par, sf.T, T2, sf.mesh.ix, eps)))
        out, left = [], dict(nxt)
        while left:
            k0 = next(iter(left))
            ring, k = [], k0
            while k in left:
                ring.append(pts[k])
                k = left.pop(k)
            R = np.array(ring)
            out.append(_refine_ring(mode, R, par, sf.T, T2, sf.mesh.ix, dev, lmin or dev, eps))
        return out

    def region(self, inside, mode, par, free=True, **kw):
        """polygons of the free side (or the inside) of a predicate"""
        import shapely
        rings = self.rings(inside, free, mode, par, **kw)
        ps = sorted((shapely.make_valid(shapely.Polygon(r)) for r in rings if len(r) > 3), key=lambda p: -p.area)
        g = shapely.Polygon()
        for p in ps:
            g = g.symmetric_difference(p)
        return shapely.make_valid(g).buffer(0)


def _grid_for(sf, region, limit_deg=None):
    """node spacing: R/8, finer when the band in which the corner rolls over a sharp edge at > limit_deg would fall between nodes; if that band is
    too thin (flat, small corner) a jump test over one spacing takes over. Returns (grid, jump distance)"""
    R, rc = sf.T[0], sf.T[1]
    g, jump = R / 8.0, 0.0
    if limit_deg is not None:
        band = 0.7 * rc * (1.0 - math.sin(math.radians(limit_deg)))
        g, jump = (min(g, band), 0.0) if band > R / 24.0 else (g, g)
    return _Grid(sf, region, g), jump


def _slope_region(gr, jump, limit_deg):
    """where the contact is no steeper than limit_deg, cleaned of specks that facets make"""
    par = (math.tan(math.radians(limit_deg)), jump)
    P = gr.P.reshape(-1, 2)
    ins = _inside_many(1, P, par, gr.sf.T, gr.sf.T, gr.sf.mesh.ix).reshape(gr.z.shape)
    return gr.region(ins, 1, par, dev=gr.g / 20, lmin=gr.g / 4, eps=1e-4)


# ---------------------------------------------------------------- moves

class _Out:
    """writes checked moves: entries ramp down along the path, links stay down only if the drop-cutter says so"""

    def __init__(self, prog, sf, tool, tol, feed, plunge, stock, tag, max_link):
        if prog.safe_z < sf.mesh.hi[2] + stock:
            raise ValueError(f"safe_z {prog.safe_z} is not {stock} mm above the mesh top {sf.mesh.hi[2]:.3f}")
        prog.use(tool)
        self.p, self.sf, self.tol, self.tag, self.max_link, self.keep = prog, sf, tol, tag, max_link, None
        self.feed = tool.feed() if feed is None else feed
        if not self.feed > 0:
            raise ValueError("feed is 0: give feed=, or vc_m_min / fz_mm on the tool")
        self.plunge = 0.3 * self.feed if plunge is None else plunge
        self.near = Surface(sf.mesh, sf.tool, sf.leave + stock, sf.z_floor)      # a rapid stays this far off the finished surface
        self.hr = max(20 * tol, 0.05 * tool.d)                                   # ramp height
        self.stats = {"links": 0, "retracts": 0, "cut_mm": 0.0}
        prog.rapid(z=prog.safe_z)

    def line(self, q, tag=None, feed=None):
        a = self.p.pos
        h = math.hypot(q[0] - a[0], q[1] - a[1])
        steep = a[2] - q[2] > h + 1e-9                                           # going down steeper than 45 deg: plunge feed
        self.p.line(q[0], q[1], q[2], feed or (self.plunge if steep else self.feed), tag or self.tag)

    def approach(self, q):
        """rapid over q, rapid down to where the cutter is `stock` off the surface, feed down to q. q is above the surface, not on it"""
        self.p.rapid(z=self.p.safe_z)
        self.p.rapid(q[0], q[1])
        z = max(float(self.near.z(q[:2])[0]), q[2])
        self.p.rapid(z=min(z, self.p.safe_z))
        self.p.line(q[0], q[1], q[2], self.plunge, "plunge")
        self.stats["retracts"] += 1

    def drop_path(self, xy):
        """3D path over an XY polyline: tip heights, reduced within tol, chords raised clear of the surface"""
        out = []
        for a, b in zip(xy[:-1], xy[1:]):
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            if L < 1e-9:
                continue
            S, Z = _profile_line(a[0], a[1], b[0], b[1], self.sf.T, self.sf.mesh.ix, self.sf.ds, 0.2 * self.tol, 0.125 * self.tol)
            S, Z = _reduce(S, Z, self.tol)
            q = np.stack([a[0] + S / L * (b[0] - a[0]), a[1] + S / L * (b[1] - a[1]), Z], 1)
            if out:
                z = max(out[-1][-1, 2], q[0, 2])
                out[-1][-1, 2] = q[0, 2] = z
                q = q[1:]
            out.append(q)
        return np.vstack(out) if out else np.zeros((0, 3))

    def ramp(self, P):
        """path start pulled back along itself: from ramp height above the path down to its first point, then the cut goes over it again"""
        d = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])
        L = min(10 * self.hr, d[-1])
        k = int(np.searchsorted(d, L - 1e-12))
        f = (L - d[k - 1]) / max(d[k] - d[k - 1], 1e-12)
        Q = np.vstack([P[:k], P[k - 1] + f * (P[k] - P[k - 1])])
        u = np.append(d[:k], L) / L
        Q[:, 2] += self.hr * u
        return Q[::-1]

    def link(self, a, b, within=None):
        """surface-following XY straight link a -> b (3D points), or None"""
        import shapely
        L = math.dist(a[:2], b[:2])
        if L > self.max_link or (within is not None and L > 1e-6 and not within.covers(shapely.LineString([a[:2], b[:2]]))):
            return None
        if L < 1e-9:
            return np.array([a, b])
        q = self.drop_path(np.array([a[:2], b[:2]]))
        if q[:, 2].max() > max(a[2], b[2]) + self.sf.tool.r or q[:, 2].min() < min(a[2], b[2]) - self.sf.tool.r:
            return None                                              # over a wall or into a hole: retract instead
        q[0, 2], q[-1, 2] = max(q[0, 2], a[2]), max(q[-1, 2], b[2])
        return q

    def cut(self, P, within=None, tag=None, down=False):
        """one surface-following pass; stays down from the last one when that link is safe"""
        q = self.link(np.array(self.p.pos), P[0], within) if down else None
        if q is not None:
            for r in q:
                self.line(r, "link")
            self.stats["links"] += 1
        else:
            R = self.ramp(P)
            self.approach(R[0])
            for r in R[1:]:
                self.line(r, "entry")
        for r in P:
            self.line(r, tag)
        self.stats["cut_mm"] += float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum())

    def end(self):
        self.p.rapid(z=self.p.safe_z)
        return self.stats


def _setup(prog, tri, tool, tol, leave, z_floor, boundary, overrun, feed, plunge, stock, tag, max_link):
    if not tol > 0:
        raise ValueError("tol must be > 0")
    sf = Surface(tri, tool, leave, z_floor)
    region = _boundary(sf.mesh, tool, boundary, overrun, leave)
    o = _Out(prog, sf, tool, tol, feed, plunge, stock, tag, max_link)
    if boundary is not None:                                         # a boundary that was given holds for the leads too: shank or holder may be the reason for it
        o.keep = region.buffer(1e-3)
    return sf, region, o


# ---------------------------------------------------------------- raster

def _raster_lines(sf, region, tool, ang, stepover, scallop, min_step, stats):
    """offsets v of the scan lines (direction ang). With a scallop limit each step is found from the cusp of trial lines"""
    import shapely
    from shapely import affinity
    g = affinity.rotate(region, -ang, origin=(0, 0), use_radians=True)
    u0, v0, u1, v1 = g.bounds
    e = min(1e-3, 0.01 * (v1 - v0))
    lo, hi = v0 + e, v1 - e
    if scallop is None:
        n = max(1, math.ceil((hi - lo) / stepover - 1e-9))
        return g, np.linspace(lo, hi, n + 1)
    c, s = math.cos(ang), math.sin(ang)
    U = np.linspace(u0, u1, max(3, int(math.ceil((u1 - u0) / (tool.r / 6.0)))))
    top = stepover_for_scallop(tool.corner_r, scallop) if tool.corner_r > 0 else 2 * tool.r
    if tool.corner_r < tool.r - 1e-9:                                # flat bottom: wide steps where the surface is flat, but never past the flat part
        top = 1.8 * (tool.r - tool.corner_r) + (top if tool.corner_r > 0 else 0.0)
    min_step = 0.1 * stepover_for_scallop(max(tool.corner_r, 0.25 * tool.r), scallop) if min_step is None else min_step
    shapely.prepare(g)

    def row(v):
        xy = np.stack([c * U - s * v, s * U + c * v], 1)
        z, n, _, _ = sf.drop(xy)
        nu = n[:, 0] * c + n[:, 1] * s
        t = np.stack([n[:, 2] * c, n[:, 2] * s, -nu], 1)             # feed direction on the surface
        L = np.linalg.norm(t, axis=1)
        t = np.where(L[:, None] > 1e-9, t / np.maximum(L, 1e-12)[:, None], [[c, s, 0.0]])
        return np.column_stack([xy, z]), n, t, shapely.contains_xy(g, U, np.full(len(U), v))

    def worst(A, v, d):
        M, B = row(v + 0.5 * d), row(v + d)
        h, ok = _cusp(tool, A[0], M[0], B[0], A[1], M[1], B[1], A[2], d)
        ok &= A[3] & M[3] & B[3]
        return float(h[ok].max()) if ok.any() else 0.0

    V, v, d, capped = [lo], lo, top, 0
    while v < hi - 1e-9:
        A = row(v)
        d = min(top, 1.3 * d)
        for _ in range(12):
            h = worst(A, v, d)
            if h <= scallop or d <= min_step * (1 + 1e-9):
                break
            d = max(min_step, d * min(0.95, max(0.3, 0.98 * math.sqrt(scallop / h))))
        capped += h > scallop
        v = min(v + d, hi)
        V.append(v)
    stats["lines_over_scallop"] = capped
    return g, np.array(V)


def _raster(o, region, tool, angle, stepover, scallop, min_step, outline=None):
    import shapely
    ang = math.radians(angle)
    c, s = math.cos(ang), math.sin(ang)
    todo = []
    g, V = _raster_lines(o.sf, region, tool, ang, stepover, scallop, min_step, o.stats)
    u0, _, u1, _ = g.bounds
    shapely.prepare(g)
    for k, v in enumerate(V):
        for q in _lines(g.intersection(shapely.LineString([(u0 - 1, v), (u1 + 1, v)]))):
            ua, ub = sorted((q.coords[0][0], q.coords[-1][0]))
            if ub - ua > 0.02:
                todo.append([k, (c * ua - s * v, s * ua + c * v), (c * ub - s * v, s * ub + c * v)])
    o.stats["lines"], o.stats["runs"] = len(V), len(todo)
    o.stats["step_min"], o.stats["step_max"] = (float(np.diff(V).min()), float(np.diff(V).max())) if len(V) > 1 else (0.0, 0.0)
    within = region.buffer(1e-6)
    shapely.prepare(within)
    if todo:                                                         # nearest run end next; zigzag falls out of it
        K = np.array([t[0] for t in todo])
        A, B = np.array([t[1] for t in todo]), np.array([t[2] for t in todo])
        left = np.ones(len(todo), bool)
        i, flip, down = 0, False, False
        while True:
            left[i] = False
            xy = np.array([B[i], A[i]] if flip else [A[i], B[i]])
            o.cut(o.drop_path(xy), within, down=down)
            down = True
            if not left.any():
                break
            J = np.nonzero(left)[0]
            p = np.array(o.p.pos[:2])
            da, db = np.hypot(*(A[J] - p).T), np.hypot(*(B[J] - p).T)
            m = np.minimum(da, db) + 1e-3 * np.abs(K[J] - K[i])
            j = int(np.argmin(m))
            i, flip = int(J[j]), bool(db[j] < da[j])
    for xy in outline or []:
        o.cut(o.drop_path(xy), within, tag=o.tag + "_outline", down=False)


def raster(prog, tri, tool, stepover=None, scallop=None, angle=0.0, tol=0.01, leave=0.0, z_floor=None, boundary=None, overrun=None, min_step=None,
           feed=None, plunge=None, stock=1.0, max_link=None, tag="finish_raster"):
    """parallel passes at `angle` deg, zigzag. Give `stepover` (mm in XY) or `scallop` (mm, normal to the surface): then every step is set by the
    highest cusp along its line, with slope and curvature, but no finer than min_step (stats lines_over_scallop counts where that, or a wall, wins).
    Steep walls across the feed need many lines: use finish()."""
    if (stepover is None) == (scallop is None) or not (stepover or scallop) > 0:
        raise ValueError("give stepover or scallop, one of them, > 0")
    max_link = 2.0 * tool.d if max_link is None else max_link
    sf, region, o = _setup(prog, tri, tool, tol, leave, z_floor, boundary, overrun, feed, plunge, stock, tag, max_link)
    _raster(o, region, tool, angle, stepover, scallop, min_step)
    return o.end()


# ---------------------------------------------------------------- waterline

def _merge_lines(prims, tol):
    """join runs of short lines between arcs (Douglas-Peucker within tol)"""
    import shapely
    out, run = [], []

    def flush():
        if run:
            p = np.array(shapely.LineString([run[0]["a"]] + [q["b"] for q in run]).simplify(tol, preserve_topology=False).coords)
            out.extend({"k": "L", "a": tuple(a), "b": tuple(b)} for a, b in zip(p[:-1], p[1:]))
            run.clear()
    for q in prims:
        if q["k"] == "L":
            run.append(q)
        else:
            flush()
            out.append(q)
    flush()
    return out


def _prim_pts(q, ds):
    n = max(1, int(math.ceil(C._prim_len(q) / ds)))
    return np.array([C._prim_at(q, k / n) for k in range(n + 1)])


def _dedupe(p):
    """polyline without edges of (almost) no length: they have no direction, and a division by that length puts NaN into the program"""
    k = np.concatenate([[True], np.hypot(*np.diff(p, axis=0).T) > 1e-6])
    if not k[-1]:                                                    # the end point stays, its double goes
        k[np.flatnonzero(k)[-1]], k[-1] = len(np.flatnonzero(k)) == 1, True
    return p[k]


def _contour(gr, wide, z, clip, tol, lmin):
    """clipped contours at height z as [(points, closed)], the cut on the right. Traced with the widened cutter"""
    import shapely
    dev = tol / 8.0
    out = []
    for r in gr.rings(gr.z > z + EPS_Z, False, 0, (z, 0.0), sf=wide, dev=dev, lmin=lmin):
        if len(r) < 4:
            continue
        ls = shapely.LineString(r)
        if clip.covers(ls):
            p = _dedupe(np.array(ls.simplify(dev, preserve_topology=True).coords))
            if len(p) > 3:
                out.append((p, True))
            continue
        g = ls.intersection(clip)
        parts = _lines(g)
        if len(parts) > 1:
            parts = _lines(shapely.line_merge(shapely.MultiLineString(parts), directed=True))
        for q in parts:
            if q.length > 2 * tol:
                out.append((_dedupe(np.array(q.simplify(dev, preserve_topology=False).coords)), False))
    return out


def _next_level(wide, tool, z, contours, scallop, zmin, deg, d0):
    """next lower level: the step is set by the highest cusp along this level's contours, found by looking to their free side for the contour below"""
    rc = tool.corner_r
    safe = stepover_for_scallop(rc, scallop) * math.sin(math.radians(deg)) if rc > 0 else scallop / math.cos(math.radians(deg))
    Q, N = [], []
    for p, _ in contours:
        e = np.diff(p, axis=0)
        L = np.hypot(e[:, 0], e[:, 1])
        c = np.concatenate([[0], np.cumsum(L)])
        for f in np.linspace(0, c[-1], max(4, min(60, int(c[-1] / (0.5 * tool.r)))) + 1)[:-1] + 1e-6:
            k = min(int(np.searchsorted(c, f)) - 1, len(L) - 1)
            Q.append(p[k] + e[k] / L[k] * (f - c[k]))
            N.append((-e[k, 1] / L[k], e[k, 0] / L[k]))
    if not Q:
        return max(z - safe, zmin)
    q, dirs = np.array(Q), np.array(N)
    T, d = wide.T, min(d0, z - zmin)
    for _ in range(12):
        far = d / math.tan(math.radians(max(deg - 15, 5)))
        H = []
        for zz in (z - 0.5 * d, z - d):
            E = np.ascontiguousarray(np.column_stack([q + far * dirs, q]))
            reach = ~_inside_many(0, np.ascontiguousarray(E[:, :2]), (zz, 0.0), T, T, wide.mesh.ix)
            H.append(np.where(reach, np.hypot(*(_cross_many(0, E, (zz, 0.0), T, T, wide.mesh.ix, 1e-6) - q).T), np.nan))
        good = np.isfinite(H[0]) & np.isfinite(H[1])
        if not good.any():
            d = min(d, safe)
            break
        m, b = H[0][good], H[1][good]                                # plane across the contour: (0, 0) -> (m, -d/2) -> (b, -d)
        D = np.hypot(b, d)
        sag = ((m - 0.5 * b) * d) / D                                # > 0: the centre curve bulges away from the wall
        tri = d * b / D
        if rc > 0:
            arc = np.where(D < 2 * rc, rc - np.sqrt(np.maximum(rc * rc - 0.25 * D * D, 0.0)), np.inf)
            smooth = sag > -2.0 * np.where(np.isfinite(arc), arc, rc) - 1e-9
            h = np.maximum(arc - sag, 0) if tool.r - rc < 1e-9 else np.minimum(np.maximum(arc - sag, 0), tri)
        else:
            smooth, h = np.ones(len(D), bool), tri
        h = float(h[smooth].max()) if smooth.any() else 0.0
        if h <= scallop or d <= 0.5 * safe:
            break
        d = max(0.5 * safe, d * min(0.95, max(0.3, 0.98 * (math.sqrt(scallop / h) if rc > 0 else scallop / h))))
    return max(z - d, zmin)


def _flat_heights(tri, min_area):
    """heights of horizontal, upward facets whose total area is at least min_area, highest first"""
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    flat = n[:, 2] > (1 - 1e-9) * np.maximum(np.linalg.norm(n, axis=1), 1e-14)
    z, k = np.unique(np.round(tri[flat, :, 2].max(1), 4), return_inverse=True)
    area = np.bincount(k.ravel(), 0.5 * n[flat, 2], minlength=len(z))
    return [float(tri[flat, :, 2].max(1)[k.ravel() == i].max()) for i in np.flatnonzero(area >= min_area)[::-1]]


def _waterline(o, gr, clip, tool, tol, stepdown, scallop, z_top, z_bottom, deg, lead_r, arcs):
    import shapely
    sf = o.sf
    wide = Surface(sf.mesh, tool, sf.leave, sf.z_floor, widen=0.5 * tol)
    st = o.stats
    st.update(levels=0, loops=0, arcs=0, lines=0, arcs_rejected=0, level_z=[])
    if z_top - z_bottom < EPS_Z:
        return
    shapely.prepare(clip)
    here, cs = z_top, []
    stops = [f + sf.leave for f in _flat_heights(sf.mesh.tri, 0.5 * math.pi * tool.r ** 2)]      # a wall is cut down to the floor it stands on
    dz0 = stepdown or (stepover_for_scallop(tool.corner_r, scallop) if tool.corner_r > 0 else tool.r)   # a step on a vertical wall: no cusp, cap
    while True:
        stop = max([f for f in stops if z_bottom + 1e-6 < f < here - 1e-6], default=z_bottom)
        if stepdown:
            znext = here - (here - stop) / max(1, math.ceil((here - stop) / stepdown - 1e-9))
        else:
            znext = max(_next_level(wide, tool, here, cs, scallop, z_bottom, deg, dz0), stop)
        here = znext
        cs = _contour(gr, wide, here, clip, tol, tol)
        st["levels"] += 1
        st["level_z"].append(round(here, 6))
        left = list(cs)
        while left:
            p0 = np.array(o.p.pos[:2])
            i = int(np.argmin([np.hypot(*(c[0] - p0).T).min() if c[1] else math.dist(c[0][0], p0) for c in left]))
            _loop(o, wide, *left.pop(i), here, tol, lead_r, arcs, tool)
        if here <= z_bottom + 1e-9:
            break


def _loop(o, wide, pts, closed, z, tol, lead_r, arcs, tool):
    """one contour: arcs fitted where the result still clears the real cutter, tangent helical lead-in from the free side, tangent lead-out"""
    import shapely
    sf, st = o.sf, o.stats
    if closed:                                                       # start near the tool, in the middle of the longest close-by segment
        q = pts[:-1]
        e = np.hypot(*(np.roll(q, -1, 0) - q).T)
        far = np.hypot(*(q - np.array(o.p.pos[:2])).T)
        k = int(np.argmin(far - 0.5 * np.minimum(e, tool.r)))
        m = 0.5 * (q[k] + q[(k + 1) % len(q)])
        pts = np.vstack([m, np.roll(q, -(k + 1), 0), m])
    fit = tol / 8.0
    prims = C.fit_arcs(pts, fit) if arcs else [{"k": "L", "a": tuple(a), "b": tuple(b)} for a, b in zip(pts[:-1], pts[1:])]
    good = []
    for q in prims:                                                  # an arc that the real cutter cannot follow goes back to its chords
        if q["k"] == "A":
            P = _prim_pts(q, sf.ds)
            if sf.clearance(np.column_stack([P, np.full(len(P), z)])) < -EPS_Z:
                i, j = [int(np.argmin(np.hypot(*(pts - np.array(q[e])).T))) for e in "ab"]
                j = j if j > i else len(pts) - 1
                good += [{"k": "L", "a": tuple(a), "b": tuple(b)} for a, b in zip(pts[i:j], pts[i + 1:j + 1])]
                st["arcs_rejected"] += 1
                continue
        good.append(q)
    prims = _merge_lines(good, fit)
    st["arcs"] += sum(q["k"] == "A" for q in prims)
    st["lines"] += sum(q["k"] == "L" for q in prims)
    st["loops"] += 1
    th = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    ring = np.stack([np.cos(th), np.sin(th)], 1)


    def free(c, lr):
        q = np.array(c) + lr * ring
        return bool((sf.z(q) <= z + EPS_Z).all()) and (o.keep is None or o.keep.covers(shapely.LineString(q)))

    def lead(p, t, entry):                                           # quarter circle on the free (left) side, tangent at p
        t, lr = np.array(t) / np.hypot(*t), lead_r
        while lr > 0.05 * tool.r:
            c = p + lr * np.array([-t[1], t[0]])
            if free(c, lr):
                return {"k": "A", "a": tuple(c - t * lr) if entry else tuple(p), "b": tuple(p) if entry else tuple(c + t * lr), "c": tuple(c), "ccw": True}
            lr *= 0.7
    p0, p1 = np.array(prims[0]["a"]), np.array(prims[-1]["b"])
    lin = lead(p0, np.array(C._prim_at(prims[0], 1e-3)) - p0, True)
    lout = lead(p1, p1 - np.array(C._prim_at(prims[-1], 0.999)), False)
    zs = z + o.hr
    if lin:
        s = (*lin["a"], zs)
        here = np.array(o.p.pos)
        if (here[2] < o.p.safe_z - 1e-9 and math.dist(here[:2], s[:2]) <= o.max_link and sf.clearance([here, s]) >= -EPS_Z
                and (o.keep is None or o.keep.covers(shapely.LineString([here[:2], s[:2]])))):
            o.line(s, "link")
            st["links"] += 1
        else:
            o.approach(s)
        o.p.arc(*lin["b"], z, *lin["c"], lin["ccw"], o.plunge, "lead")
    else:                                                            # no room beside the contour: ramp down along it
        P = np.vstack([_prim_pts(q, sf.ds) for q in prims])
        R = o.ramp(np.column_stack([P, np.full(len(P), z)]))
        o.approach(R[0])
        for r in R[1:]:
            o.line(r, "entry")
    for q in prims:
        st["cut_mm"] += C._prim_len(q)
    o.p.prims(prims, z, o.feed, o.tag)
    if lout:
        o.p.prims([lout], z, o.feed, "lead")


def waterline(prog, tri, tool, stepdown=None, scallop=None, z_top=None, z_bottom=None, tol=0.01, leave=0.0, z_floor=None, boundary=None, overrun=None,
              lead_r=None, arcs=True, feed=None, plunge=None, stock=1.0, max_link=None, tag="finish_waterline"):
    """constant-Z passes, top to bottom, climb (wall on the right of travel), last one at z_bottom. Give `stepdown` or `scallop` (levels then follow
    the slope and curvature). Every flat floor of at least half the
    cutter's area gets a level of its own. Contours stay 0..tol off the surface sideways. G2/G3 only where the fitted arc still clears the cutter."""
    if (stepdown is None) == (scallop is None) or not (stepdown or scallop) > 0:
        raise ValueError("give stepdown or scallop, one of them, > 0")
    max_link = 2.0 * tool.d if max_link is None else max_link
    sf, region, o = _setup(prog, tri, tool, tol, leave, z_floor, boundary, overrun, feed, plunge, stock, tag, max_link)
    gr, _ = _grid_for(sf, region)
    z_top = float(gr.z.max()) if z_top is None else z_top
    z_bottom = sf.z_floor if z_bottom is None else max(z_bottom, sf.z_floor)
    _waterline(o, gr, region, tool, tol, stepdown, scallop, z_top, z_bottom, 45.0, 0.5 * tool.r if lead_r is None else lead_r, arcs)
    return o.end()


# ---------------------------------------------------------------- steep / shallow

def finish(prog, tri, tool, scallop=0.01, split_deg=45.0, overlap_deg=5.0, angle=0.0, tol=0.01, leave=0.0, z_floor=None, boundary=None, overrun=None,
           min_step=None, lead_r=None, arcs=True, feed=None, plunge=None, stock=1.0, max_link=None, tag="finish"):
    """steep/shallow finishing. Contact slopes above split - overlap get waterlines, below split + overlap a raster; both regions come from the
    drop-cutter's contact normals. The raster region's own edge is cut once more as a contour on the surface: that closes the strip between the last
    parallel line and a wall. Stats say which fraction of the area each strategy takes."""
    if not 10 <= split_deg <= 80 or not 0 < overlap_deg <= min(split_deg - 5, 85 - split_deg):
        raise ValueError("split_deg 10..80 with room for overlap_deg on both sides (5..85)")
    max_link = 2.0 * tool.d if max_link is None else max_link
    sf, region, o = _setup(prog, tri, tool, tol, leave, z_floor, boundary, overrun, feed, plunge, stock, tag + "_waterline", max_link)
    gr, jump = _grid_for(sf, region, split_deg + overlap_deg)
    low, high = (_slope_region(gr, jump, split_deg - overlap_deg), _slope_region(gr, jump, split_deg + overlap_deg))
    a = 0.5 * gr.g
    core = low.buffer(-2 * a)                                        # safely shallow: no waterline there
    steep = region.difference(core)
    flat = high.buffer(a).buffer(-a - 2 * tol - 1e-3).intersection(region)
    out = {"steep_area": steep.area, "shallow_area": flat.area, "region_area": region.area}
    # height range of the steep part: steep nodes and jumps between nodes, with their lower neighbours
    import shapely
    t = math.tan(math.radians(split_deg - overlap_deg))
    inreg = shapely.contains_xy(region.buffer(gr.g), gr.P[..., 0], gr.P[..., 1])
    S = (np.hypot(gr.n[..., 0], gr.n[..., 1]) > t * gr.n[..., 2]) & inreg
    for ax in (0, 1):
        J = (np.abs(np.diff(gr.z, axis=ax)) > t * gr.g) & (inreg[1:] & inreg[:-1] if ax == 0 else inreg[:, 1:] & inreg[:, :-1])
        if ax == 0:
            S[1:] |= J
            S[:-1] |= J
        else:
            S[:, 1:] |= J
            S[:, :-1] |= J
    if S.any():
        from scipy.ndimage import binary_dilation
        N = binary_dilation(S, np.ones((3, 3), bool)) & inreg
        _waterline(o, gr, steep, tool, tol, None, scallop, float(gr.z[N].max()), float(gr.z[N].min()), split_deg - overlap_deg,
                   0.5 * tool.r if lead_r is None else lead_r, arcs)
    out["waterline"] = dict(o.end())
    o2 = _Out(prog, sf, tool, tol, feed, plunge, stock, tag + "_raster", max_link)
    if not flat.is_empty:
        inner = region.buffer(-1e-3)
        edge = []
        for p in _polys(flat):
            for r in (p.exterior, *p.interiors):
                g = shapely.LineString(r.coords).simplify(0.2 * tol + 1e-3)
                if inner.covers(g):
                    edge.append(np.array(g.coords))
                else:
                    q = _lines(g.intersection(inner))
                    q = _lines(shapely.line_merge(shapely.MultiLineString(q))) if len(q) > 1 else q
                    edge += [np.array(k.coords) for k in q if k.length > 0.02]
        _raster(o2, flat, tool, angle, None, scallop, min_step, edge)
    out["raster"] = o2.end()
    return out


# ---------------------------------------------------------------- rest and pencil

def _crease_lines(gr, min_deg, keep=None):
    """concave creases of the cutter-location surface (the tool touches two places): per grid cell, joined into polylines on the low side of walls"""
    import shapely
    P, n = gr.P, gr.n
    cm = math.cos(math.radians(min_deg))
    segs, keys = [], []
    for ax in (0, 1):
        a, b = (slice(None, -1), slice(None)) if ax == 0 else (slice(None), slice(None, -1)), (slice(1, None), slice(None)) if ax == 0 else (slice(None), slice(1, None))
        for j, i in zip(*np.nonzero((n[a] * n[b]).sum(-1) < cm)):
            keys.append((ax, j, i))
            segs.append((*P[a][j, i], *P[b][j, i]))
    if not segs:
        return []
    c = _creases(np.array(segs, float), cm, gr.sf.T, gr.sf.mesh.ix)
    ok = c[:, 2] > 0
    if keep is not None and ok.any():
        ok[ok] = keep(c[ok, :2])
    pt = {k: tuple(q[:2]) for k, q, g in zip(keys, c, ok) if g}
    cells, L = {}, []
    for (ax, j, i), q in pt.items():                                 # a grid edge borders two cells
        for cell in ((j, i), (j, i - 1) if ax == 0 else (j - 1, i)):
            cells.setdefault(cell, []).append(q)
    for q in cells.values():
        if len(q) == 2:
            L.append(q)
        elif len(q) > 2:
            m = tuple(np.mean(q, 0))
            L += [[k, m] for k in q]
    L = [s for s in L if math.dist(*s) > 1e-9]
    if not L:
        return []
    return [np.array(q.simplify(1e-3).coords) for q in _lines(shapely.line_merge(shapely.MultiLineString(L))) if q.length > gr.g]


def pencil(prog, tri, tool, min_deg=15.0, prev_tool=None, rest_tol=0.02, tol=0.01, leave=0.0, z_floor=None, boundary=None, overrun=None, feed=None,
           plunge=None, stock=1.0, max_link=None, tag="finish_pencil"):
    """one pass along every concave corner line where the tool touches two places at more than min_deg between the contact normals. With prev_tool only
    where that tool leaves more than rest_tol. Needs a corner radius (ball, bull). Where three creases meet the lines join at a cell's middle."""
    if tool.corner_r <= 0:
        raise ValueError("pencil needs a ball or bull nose; a flat cutter gets its corners from waterline")
    sf, region, o = _setup(prog, tri, tool, tol, leave, z_floor, boundary, overrun, feed, plunge, stock, tag, 2.0 * tool.d if max_link is None else max_link)
    gr, _ = _grid_for(sf, region)
    keep = None
    if prev_tool is not None:
        big = Surface(sf.mesh, prev_tool, leave, sf.z_floor)
        keep = lambda q: _inside_many(2, np.ascontiguousarray(q), (rest_tol, 0.0), sf.T, big.T, sf.mesh.ix)  # noqa: E731
    import shapely
    o.stats["creases"] = 0
    for c in _crease_lines(gr, min_deg, keep):
        for q in _lines(shapely.LineString(c).intersection(region)):
            o.cut(o.drop_path(np.array(q.coords)), region)
            o.stats["creases"] += 1
    return o.end()


def rest(prog, tri, tool, prev_tool, scallop=0.01, rest_tol=0.02, tol=0.01, leave=0.0, z_floor=None, boundary=None, overrun=None, feed=None, plunge=None,
         stock=1.0, max_link=None, with_pencil=True, tag="finish_rest"):
    """re-machine only where prev_tool could not reach. At each contact of the small tool the big one is dropped so that it would touch the same point
    with the same normal; what it stays off is the rest height (exact for a ball; for a bull or flat on level ground 17 positions are tried, so the
    region can come out too big, not too small). The region is cut by inward offset loops on the surface, then pencil lines. Not for tall vertical
    corners in one go: the small tool meets the whole height there."""
    if prev_tool.r <= tool.r:
        raise ValueError("prev_tool must be bigger than tool")
    sf, region, o = _setup(prog, tri, tool, tol, leave, z_floor, boundary, overrun, feed, plunge, stock, tag, 2.0 * tool.d if max_link is None else max_link)
    big = Surface(sf.mesh, prev_tool, leave, sf.z_floor)
    gr, _ = _grid_for(sf, region)
    ins = _inside_many(2, gr.P.reshape(-1, 2), (rest_tol, 0.0), sf.T, big.T, sf.mesh.ix).reshape(gr.z.shape)
    reg = gr.region(ins, 2, (rest_tol, 0.0), free=False, T2=big.T, dev=gr.g / 20, lmin=gr.g / 4, eps=1e-4)
    a = 0.5 * gr.g
    reg = reg.buffer(a).intersection(region)
    o.stats.update(rest_area=reg.area, loops=0)
    if not reg.is_empty:
        import shapely
        nz = gr.n[..., 2][ins & shapely.contains_xy(reg, gr.P[..., 0], gr.P[..., 1])]
        cs = max(math.cos(math.radians(75)), float(np.quantile(nz, 0.05))) if len(nz) else 1.0
        step = (stepover_for_scallop(tool.corner_r, scallop) if tool.corner_r > 0 else 0.5 * tool.r) * cs
        for p in _polys(reg):
            g, first = p, True
            while not g.is_empty:
                for q in _polys(g):
                    for r in (q.exterior, *q.interiors):
                        xy = np.array(shapely.LineString(r.coords).simplify(0.2 * tol + 1e-3).coords)
                        o.cut(o.drop_path(xy), reg, down=not first)
                        first = False
                        o.stats["loops"] += 1
                g = g.buffer(-step)
    st = o.end()
    if with_pencil and tool.corner_r > 0 and not reg.is_empty:
        st["pencil"] = pencil(prog, sf.mesh, tool, prev_tool=prev_tool, rest_tol=rest_tol, tol=tol, leave=leave, z_floor=z_floor, boundary=boundary,
                              overrun=overrun, feed=feed, plunge=plunge, stock=stock, max_link=max_link, tag=tag + "_pencil")
    return st


# ---------------------------------------------------------------- touch-up of single places

@nb.njit(cache=True)
def _best_node(P, X, Y, Z, R, rc, out):
    """lowest Z + profile over the nodes within R of each point: value and place of the best node in each quadrant round the point"""
    ny, nx, h = Z.shape[0], Z.shape[1], X[1] - X[0]
    for n in range(P.shape[0]):
        x, y = P[n, 0], P[n, 1]
        out[n, :, 0] = 1e30
        for j in range(max(0, int((y - R - Y[0]) / h)), min(ny, int((y + R - Y[0]) / h) + 2)):
            for i in range(max(0, int((x - R - X[0]) / h)), min(nx, int((x + R - X[0]) / h) + 2)):
                r = math.hypot(X[i] - x, Y[j] - y)
                if r > R - RIM or Z[j, i] >= 1e29:
                    continue
                q = (2 if Y[j] > y else 0) + (1 if X[i] > x else 0)
                v = Z[j, i] + _f(r, R, rc)
                if v < out[n, q, 0]:
                    out[n, q, 0], out[n, q, 1], out[n, q, 2] = v, X[i], Y[j]


@nb.njit(cache=True)
def _best_place(P, N, h, T, ix, out, fine):
    """pattern search from the nodes of _best_node, and from a ring just inside the cutter's radius (a flat cutter beside a wall touches there and nowhere else)"""
    o = np.empty(7)
    R, rc = T[0], T[1]
    for n in range(P.shape[0]):
        px, py = P[n, 0], P[n, 1]
        st = [(N[n, q, 0], N[n, q, 1], N[n, q, 2]) for q in range(4)]
        if rc < R:
            for k in range(64):
                a, r = k * math.pi / 32, R - 0.01
                x, y = px + r * math.cos(a), py + r * math.sin(a)
                st.append((_tip(x, y, T, ix, o) + _f(r, R, rc), x, y))
        best = (1e30, px, py)
        for w in range(3):                                           # the three best starts
            u = 0
            for k in range(1, len(st)):
                if st[k][0] < st[u][0]:
                    u = k
            b, x, y = st[u]
            st[u] = (1e31, x, y)
            if b > 1e29:
                break
            s, left = h, 60
            while s > 5e-4 and rc > 0.0 and fine[n] and left > 0:                             # a flat cutter's height is constant between jumps: nothing to descend
                hit = False
                for k in range(16):
                    xx, yy = x + s * math.cos(k * math.pi / 8), y + s * math.sin(k * math.pi / 8)
                    r = math.hypot(xx - px, yy - py)
                    if r > R - RIM:
                        continue
                    v = _tip(xx, yy, T, ix, o) + _f(r, R, rc)
                    if v < b - 1e-7:
                        b, x, y, hit = v, xx, yy, True
                        break
                left -= 1
                if not hit:
                    s *= 0.5
            if b < best[0]:
                best = (b, x, y)
        out[n, 0], out[n, 1], out[n, 2] = best


@nb.njit(cache=True)
def _stamp(P, h, C, zc, R, rc):
    for k in range(C.shape[0]):
        for q in range(P.shape[0]):
            r = math.hypot(P[q, 0] - C[k, 0], P[q, 1] - C[k, 1])
            if r <= R - RIM:
                h[q] = min(h[q], zc[k] + _f(r, R, rc))


@nb.njit(cache=True)
def _highest(z, x0, y0, px, P, r, out):
    ny, nx = z.shape
    for n in range(P.shape[0]):
        out[n] = -1e30
        for j in range(max(0, int((P[n, 1] - r - y0) / px)), min(ny, int((P[n, 1] + r - y0) / px) + 1)):
            for i in range(max(0, int((P[n, 0] - r - x0) / px)), min(nx, int((P[n, 0] + r - x0) / px) + 1)):
                if z[j, i] > out[n] and math.hypot(x0 + (i + 0.5) * px - P[n, 0], y0 + (j + 0.5) * px - P[n, 1]) <= r:
                    out[n] = z[j, i]


@nb.njit(cache=True)
def _highest_b(z, x0, y0, px, P, r, b, out):
    """_highest() with the maximum of every b x b pixels at hand: a square inside the circle is one look, one that is no higher than what was found is none"""
    ny, nx = z.shape
    my, mx = (ny + b - 1) // b, (nx + b - 1) // b
    M = np.full((my, mx), -np.inf)
    for j in range(ny):
        for i in range(nx):
            M[j // b, i // b] = max(M[j // b, i // b], z[j, i])
    for n in range(P.shape[0]):
        h = -1e30
        j0, j1 = max(0, int((P[n, 1] - r - y0) / px)), min(ny, int((P[n, 1] + r - y0) / px) + 1)
        i0, i1 = max(0, int((P[n, 0] - r - x0) / px)), min(nx, int((P[n, 0] + r - x0) / px) + 1)
        for v in range(j0 // b, (j1 + b - 1) // b if j1 > j0 else 0):
            for u in range(i0 // b, (i1 + b - 1) // b if i1 > i0 else 0):
                if M[v, u] <= h:
                    continue
                ja, jb, ia, ib = v * b, min(ny, v * b + b), u * b, min(nx, u * b + b)
                dx = max(abs(x0 + (ia + 0.5) * px - P[n, 0]), abs(x0 + (ib - 0.5) * px - P[n, 0]))
                dy = max(abs(y0 + (ja + 0.5) * px - P[n, 1]), abs(y0 + (jb - 0.5) * px - P[n, 1]))
                if math.hypot(dx, dy) <= r - 1e-9:
                    h = M[v, u]
                    continue
                for j in range(max(ja, j0), min(jb, j1)):
                    for i in range(max(ia, i0), min(ib, i1)):
                        if z[j, i] > h and math.hypot(x0 + (i + 0.5) * px - P[n, 0], y0 + (j + 0.5) * px - P[n, 1]) <= r:
                            h = z[j, i]
        out[n] = h


def highest(hf, P, r):
    """highest pixel centre of a height field within r of each point"""
    out = np.empty(len(P))
    n = r / hf.px
    if n > 12 and len(P) * n * n > hf.z.size:
        _highest_b(hf.z, hf.x0, hf.y0, hf.px, np.ascontiguousarray(P, dtype=float), float(r), int(n / 6), out)
        return out
    _highest(hf.z, hf.x0, hf.y0, hf.px, np.ascontiguousarray(P), float(r), out)
    return out


def _cells(P, need, size=0.5):
    """the points in squares of `size`: (order, start of each square in it, centre, half diagonal and highest need of each): lets _useful skip whole squares"""
    k = np.floor((P - P.min(0)) / size).astype(np.int64)
    o = np.lexsort((k[:, 1], k[:, 0]))
    at = np.flatnonzero(np.r_[True, (np.diff(k[o], axis=0) != 0).any(1)])
    mid = np.ascontiguousarray((k[o][at] + 0.5) * size + P.min(0))
    return np.ascontiguousarray(P[o]), need[o], np.r_[at, len(P)], mid, 0.7072 * size, np.maximum.reduceat(need[o], at)


@nb.njit(cache=True)
def _bin(P, s):
    """points in squares of s: (x0, y0, s, nx, ny, start of each square, point numbers, ascending in a square)"""
    x0, y0 = P[:, 0].min(), P[:, 1].min()
    s = max(s, math.sqrt((P[:, 0].max() - x0 + s) * (P[:, 1].max() - y0 + s) / 4e6))
    nx, ny = int((P[:, 0].max() - x0) / s) + 1, int((P[:, 1].max() - y0) / s) + 1
    n = np.zeros(nx * ny + 1, np.int64)
    c = np.empty(P.shape[0], np.int64)
    for k in range(P.shape[0]):
        c[k] = int((P[k, 1] - y0) / s) * nx + int((P[k, 0] - x0) / s)
        n[c[k] + 1] += 1
    n = np.cumsum(n)
    w, ix = n.copy(), np.empty(P.shape[0], np.int64)
    for k in range(P.shape[0]):
        ix[w[c[k]]] = k
        w[c[k]] += 1
    return x0, y0, s, nx, ny, n, ix


@nb.njit(cache=True)
def _near_bins(b, x, y, r):
    """the squares that a circle of r round (x, y) can touch: i0, i1, j0, j1 (the last ones excluded)"""
    e = 1e-6
    return max(0, int(math.floor((x - r - b[0]) / b[2] - e))), min(b[3], int(math.floor((x + r - b[0]) / b[2] + e)) + 1), \
        max(0, int(math.floor((y - r - b[1]) / b[2] - e))), min(b[4], int(math.floor((y + r - b[1]) / b[2] + e)) + 1)


@nb.njit(cache=True)
def _useful(P, need, at, mid, half, top, C, zc, grow, R, rc, out):
    """which centres bring some point down to need, if they may sit anywhere within `grow`. Points as sorted by _cells"""
    b = _bin(mid, max(half / 0.7072, 0.5 * R))
    for k in range(C.shape[0]):
        out[k] = False
        i0, i1, j0, j1 = _near_bins(b, C[k, 0], C[k, 1], R + grow + half)
        for w in range(j0 * b[3] + i0, j1 * b[3]):                   # square by square, row by row
            i = w % b[3]
            if i < i0 or i >= i1:
                continue
            for u in range(b[5][w], b[5][w + 1]):
                c = b[6][u]
                if zc[k] > top[c]:
                    continue
                r = max(math.hypot(mid[c, 0] - C[k, 0], mid[c, 1] - C[k, 1]) - grow - half, 0.0)
                if r > R - RIM or zc[k] + _f(r, R, rc) > top[c]:
                    continue
                for q in range(at[c], at[c + 1]):
                    r = max(math.hypot(P[q, 0] - C[k, 0], P[q, 1] - C[k, 1]) - grow, 0.0)
                    if r <= R - RIM and zc[k] + _f(r, R, rc) <= need[q]:
                        out[k] = True
                        break
                if out[k]:
                    break
            if out[k]:
                break


@nb.njit(cache=True)
def _serve(P, need, h, C, zc, R, rc):
    """every point still over need, highest first, gets the centre that brings it lowest; h follows"""
    pick = []
    U, V = _bin(C, 0.5 * R), _bin(P, 0.5 * R)
    for q in np.argsort(-h):
        if h[q] <= need[q]:
            continue
        b, at = need[q] + 1e-9, -1
        i0, i1, j0, j1 = _near_bins(U, P[q, 0], P[q, 1], R)
        for jj in range(j0, j1):
            for u in range(U[5][jj * U[3] + i0], U[5][jj * U[3] + i1]) if i1 > i0 else range(0):
                k = U[6][u]
                if zc[k] > b:
                    continue
                r = math.hypot(P[q, 0] - C[k, 0], P[q, 1] - C[k, 1])
                if r > R - RIM:
                    continue
                v = zc[k] + _f(r, R, rc)
                if v < b or (v == b and k < at):                     # of equals the first in C
                    b, at = v, k
        if at >= 0:
            pick.append(at)
            i0, i1, j0, j1 = _near_bins(V, C[at, 0], C[at, 1], R)
            for jj in range(j0, j1):
                for u in range(V[5][jj * V[3] + i0], V[5][jj * V[3] + i1]) if i1 > i0 else range(0):
                    j = V[6][u]
                    r = math.hypot(P[j, 0] - C[at, 0], P[j, 1] - C[at, 1])
                    if r <= R - RIM:
                        h[j] = min(h[j], zc[at] + _f(r, R, rc))
    return np.array(pick, np.int64)


@nb.njit(cache=True)
def _spread(P, J, d):
    """those of J, in order, that are more than d from every earlier one taken"""
    out = []
    for k in J:
        for q in out:
            if math.hypot(P[k, 0] - P[q, 0], P[k, 1] - P[q, 1]) <= d:
                break
        else:
            out.append(k)
    return np.array(out, np.int64)


def squeeze(mesh, tool, P, h, need, z_floor, lift=None, node=0.1, finest=0.006, most=60000):
    """Places for a cutter that hardly fits: branch and bound over the centre. A cutter shrunk by d all round lies inside every copy of the real one moved by
    up to d, so its drop height bounds the real one from below for all centres within d of a node. Nodes whose bound cannot bring any point of P down to
    need are dropped, the others are split in four, down to `finest` mm. -> (centres, stock (n,) after them). A point that stays over its need cannot be
    helped, unless only centres in a strip thinner than about `finest` do it, or there were more than `most` nodes. lift.low(xy, d), if there is one: a lower bound of
    lift within d of each centre; it only saves time."""
    from scipy.spatial import cKDTree
    sf = Surface(mesh, tool, 0.0, z_floor)
    P, need = np.ascontiguousarray(np.asarray(P, float).reshape(-1, 2)), np.ascontiguousarray(np.asarray(need, float))
    R, rc = float(tool.r), float(tool.corner_r)
    h, C, s = np.array(h, float), [], node
    left = h > need
    lo, hi = P.min(0) - R - node, P.max(0) + R + node
    G = np.stack(np.meshgrid(np.arange(lo[0], hi[0] + s, s), np.arange(lo[1], hi[1] + s, s)), -1).reshape(-1, 2)
    while s >= finest and left.any() and len(G):
        d = 0.7072 * s
        G = G[np.isfinite(cKDTree(P[left]).query(G, distance_upper_bound=R + d)[0])]
        if not len(G) or len(G) > most * (20 if s == node else 1):
            break
        small = (max(R - d, 1e-3), max(rc - d, 0.0), 0.0, sf.z_floor)
        if hasattr(lift, "low"):                                    # where the shank cannot come down far enough, nor anywhere within d
            low = np.ascontiguousarray(lift.low(G, d))
            keep = np.zeros(len(G), bool)
            _useful(*_cells(P[left], need[left]), G, low, d, R, rc, keep)
            G = np.ascontiguousarray(G[keep])
            if not len(G):
                break
        low = np.maximum(_tip_many(G, small, sf.mesh.ix)[0] - min(d, rc), sf.z_floor)
        keep = np.zeros(len(G), bool)
        _useful(*_cells(P[left], need[left]), G, low, d, R, rc, keep)
        G = np.ascontiguousarray(G[keep])
        if not len(G):
            break
        z = sf.z(G) if lift is None else np.maximum(sf.z(G), lift(G))
        C.append(G[_serve(P, need, h, G, z, R, rc)])
        left = h > need
        s *= 0.5
        G = np.concatenate([G + [a * 0.5 * s, b * 0.5 * s] for a in (-1, 1) for b in (-1, 1)])
    return np.vstack(C) if C else np.zeros((0, 2)), h


def reach(mesh, tool, P, h, z_part, z_floor, off, lim, lift=None, node=0.1, most=4000):
    """Tool centres that bring the stock h (n,) at the points P (n, 2) down to the part (height z_part), or as near to it as this cutter gets: -> (centres
    (m, 2), stock (n,) after them). The highest point first: its best centre (the place where the cutter's surface over that point gets lowest without
    touching the mesh) is found by drop-cutter on nodes `node` apart and a pattern search to 5e-4 mm; the cutter is then stamped on all points, and those
    within lim / 2 of the part need no centre of their own. Last, squeeze() looks for places that hardly fit. off(k, z) -> distance from the part of points k
    at heights z. lift(xy) -> lowest tip heights at which shank and holder are clear: the cutter goes as deep as they let it. Never claims too much: a centre found is a place the cutter can go to."""
    from scipy.spatial import cKDTree
    sf = Surface(mesh, tool, 0.0, z_floor)
    P, h = np.ascontiguousarray(np.asarray(P, float).reshape(-1, 2)), np.array(h, float)
    R, rc = float(tool.r), float(tool.corner_r)
    lo, hi = P.min(0) - R - node, P.max(0) + R + node
    X, Y = np.arange(lo[0], hi[0] + node, node), np.arange(lo[1], hi[1] + node, node)
    G = np.stack(np.meshgrid(X, Y), -1).reshape(-1, 2)
    tree = cKDTree(P)
    near = np.isfinite(tree.query(G, distance_upper_bound=R + node)[0])
    Z = np.full(len(G), 1e30)
    if near.any():
        z = sf.z(G[near])
        Z[near] = z if lift is None else np.maximum(z, lift(G[near]))
    N = np.zeros((len(P), 4, 3))
    _best_node(P, X, Y, Z.reshape(len(Y), len(X)), R, rc, N)
    done, C = off(np.arange(len(P)), h) <= 0.5 * lim, []
    while most > 0 and not done.all():
        J = np.flatnonzero(~done)
        J = J[np.argsort(-h[J])]
        pick = _spread(P, J[:400], 0.5 * R)[:64]                     # a few at a time, far enough apart not to do each other's work
        most -= len(pick)
        B = np.zeros((len(pick), 3))
        _best_place(P[pick], N[pick], node, sf.T, sf.mesh.ix, B, np.zeros(len(pick), bool))
        maybe = (off(pick, np.minimum(B[:, 0], 1e6)) > 0.5 * lim) & (B[:, 0] - max(0.1, 2 * node) < h[pick])
        if maybe.any():
            A = np.zeros((int(maybe.sum()), 3))
            _best_place(P[pick[maybe]], N[pick[maybe]], node, sf.T, sf.mesh.ix, A, np.ones(len(A), bool))
            B[maybe] = A
        if lift is not None:
            n = N[pick, N[pick, :, 0].argmin(1)]                     # the nodes know about shank and holder, the search does not
            z = sf.z(B[:, 1:])
            B[:, 0] += np.maximum(lift(B[:, 1:]) - z, 0.0)
            B = np.where(B[:, :1] <= n[:, :1], B, n)
        ok = B[:, 0] < h[pick] - 0.4 * lim                            # worth a visit: much lower, or a little lower and in tolerance
        ok |= (B[:, 0] < h[pick] - 1e-3) & (off(pick, np.minimum(B[:, 0], h[pick])) <= 0.98 * lim) & (off(pick, h[pick]) > 0.98 * lim)
        done[pick] = True
        for k in pick[~ok]:                                          # nothing to gain here: nor beside it (squeeze still looks there)
            done[tree.query_ball_point(P[k], 0.15)] = True
        if ok.any():
            c, old = np.ascontiguousarray(B[ok, 1:]), h.copy()
            C.append(c)
            _stamp(P, h, c, sf.z(c) if lift is None else np.maximum(sf.z(c), lift(c)), R, rc)
            new = np.flatnonzero(h < old)
            done[new[off(new, h[new]) <= 0.5 * lim]] = True
    U = np.flatnonzero(off(np.arange(len(P)), h) > lim)
    if len(U):
        c, h[U] = squeeze(mesh, tool, P[U], h[U], np.maximum(z_part[U] + 0.98 * lim, h[U] - lim), z_floor, lift, node)
        C.append(c)
        k = U[off(U, h[U]) > lim + 0.05]                             # a lot left: the place may be only some um wider than the cutter (3.00 in 3.003 mm), look again finer
        if len(k):
            sq = np.unique(np.floor(P[k] / R).astype(int), axis=0, return_inverse=True)[1].reshape(-1)
            for q in range(sq.max() + 1):
                j = k[sq == q]
                c, h[j] = squeeze(mesh, tool, P[j], h[j], z_part[j] + 0.98 * lim, z_floor, lift, node, 7e-4)
                C.append(c)
        k = U[(off(U, h[U]) > lim) & (off(U, h[U]) < lim + 0.05)]    # cannot get that near, but perhaps within 1.1 lim: the caller's lim is 0.9 of what the judge allows
        if len(k):
            lo, hi = z_part[k].copy(), h[k].copy()
            for _ in range(12):
                z = 0.5 * (lo + hi)
                ok = off(k, z) <= 1.1 * lim
                lo, hi = np.where(ok, z, lo), np.where(ok, hi, z)
            c, h[k] = squeeze(mesh, tool, P[k], h[k], lo, z_floor, lift, node)
            C.append(c)
    return np.vstack(C) if C else np.zeros((0, 2)), h


def touch_up(prog, mesh, tool, C, z_floor, stock_top, lift=None, tol=0.005, feed=None, plunge=None, max_link=None, tag="finish_cleanup", links=None, standing=None):
    """go to every tool centre in C (n, 2) at its drop-cutter height, or at lift(xy) where shank or holder would hit: nearest next, on the surface where the straight link between two stays over lift, else
    up and over. stock_top(xy) -> highest stock under the cutter: rapids end 0.5 mm above it. A cutter that cannot plunge ramps down beside the place.
    links(xy): lift for the sideways moves, where that is higher than for a plunge. standing(xy (1, 2)) -> highest stock that the cutter itself meets: a plunge deeper
    into it than the flutes are long goes in pecks, out of the hole after each."""
    sf = Surface(mesh, tool, 0.0, z_floor)
    o = _Out(prog, sf, tool, tol, feed, plunge, 0.0, tag, 1.5 * tool.d if max_link is None else max_link)
    left, P = np.ones(len(C), bool), np.column_stack([C, sf.z(C) if lift is None else np.maximum(sf.z(C), lift(C))])
    down, lift = False, links or lift

    def free(p):
        """every 0.05 mm of a path"""
        q = [p[:1]] + [a + (b - a) * np.linspace(0, 1, 2 + int(math.dist(a, b) / 0.05))[1:, None] for a, b in zip(p[:-1], p[1:])]
        q = np.vstack(q)
        return lift is None or bool((lift(q[:, :2]) <= q[:, 2] + 1e-6).all())
    o.stats.update(places=len(C), skipped=0)
    th = np.arange(8) * math.pi / 4
    while left.any():
        J = np.flatnonzero(left)
        k = J[np.argmin(np.hypot(*(C[J] - np.array(o.p.pos[:2])).T))]
        left[k] = False
        q = o.link(np.array(o.p.pos), P[k]) if down else None
        if q is not None and free(q):
            o.stats["links"] += 1
            for r in q:
                o.line(r)
            o.line(P[k])
            o.stats["cut_mm"] += float(np.linalg.norm(np.diff(q, axis=0), axis=1).sum())
            continue
        R = P[k:k + 1]
        if not tool.center_cutting:
            ways = [np.array([C[k], C[k] + 0.5 * tool.r * np.array([math.cos(a), math.sin(a)])]) for a in th]
            ways = [w for w in map(o.drop_path, ways) if free(w)]
            if not ways:
                o.stats["skipped"] += 1
                continue
            R = o.ramp(min(ways, key=lambda w: np.ptp(w[:, 2])))
        o.p.rapid(z=o.p.safe_z)
        o.p.rapid(*R[0, :2])
        o.p.rapid(z=min(o.p.safe_z, max(float(stock_top(R[0, :2])) + 0.5, R[0, 2])))
        if standing is not None and tool.center_cutting:
            up, top = o.p.pos[2], standing(R[:1, :2])
            step = max(0.9 * tool.flute_len - tool.corner_r, 0.2 * tool.flute_len)   # a round tip leaves a rim corner_r high for the next peck
            for z in np.linspace(top, R[0, 2], int(math.ceil((top - R[0, 2]) / step - 1e-9)) + 1)[1:-1] if top - R[0, 2] > tool.flute_len else ():
                o.p.line(*R[0, :2], z, o.plunge, "plunge")
                o.p.rapid(z=up)
        o.p.line(*R[0], o.plunge, "plunge")
        for r in R[1:]:
            o.line(r, "entry")
        o.stats["retracts"] += 1
        down = True
    return o.end()


# ---------------------------------------------------------------- own check

def check_moves(prog, tri, tool, leave=0.0, z_floor=None, tol=0.0, ds=None):
    """every move of this tool, sampled and compared with the drop-cutter of a cutter that is `tol` smaller all round: {"bad": moves deeper than tol into
    the surface (+leave), "worst": [move index, mm below the shrunk cutter's tip height], "below_floor"}. The planner's own geometry, so a check of the
    path logic, not of the drop-cutter: replay the G-code elsewhere for that."""
    small = Tool3(tool.id, tool.d - 2 * tol, tool.flutes, "bull" if tol < tool.corner_r < tool.r - 1e-9 else "ball" if tool.corner_r > tol else "flat",
                  corner_r=max(tool.corner_r - tol, 0.0))
    sf = Surface(tri, small, leave, NONE)
    fl = sf.mesh.lo[2] if z_floor is None else z_floor
    bad, worst, low, cur = 0, [None, 0.0], 0, None
    for i, m in enumerate(prog.moves):
        if m["type"] == "tool":
            cur = m["tool"]
            continue
        if cur != tool.id:
            continue
        P = np.array([m["start"], m["end"]]) if m["type"] != "arc" else C.arc_points(m, ds or sf.ds)
        P = P + [0, 0, tol]
        c = sf.clearance(P, ds)
        low += P[:, 2].min() - tol < fl - 1e-6
        if c < -2e-6:
            bad += 1
            if c < worst[1]:
                worst = [i, c]
    return {"bad": bad, "worst": worst, "below_floor": low, "note": NOTE}
