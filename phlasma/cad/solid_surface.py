"""The smooth surface that the flat facets of an STL stand for, and a fresh surface mesh on it: simulation only, nothing built.

An STL of a round part has its corners ON the true surface and everything between them inside (on a hole: outside) it. `recover` groups the facets into
planes, cylinders, cones, spheres and rings (tori), each accepted only when every corner of its facets lies on the fitted surface; what is left and finely
faceted is rounded through its corners with PN triangles (Vlachos et al. 2001), what is left and coarse stays flat. Edges that turn by more than MAX_STEP stay edges,
so a hexagon stays a hexagon. `remesh` covers that surface with new triangles whose corners and edge middles lie on it, and `volume` fills them with Netgen.
Nothing here knows about loads or stress: solid_common uses it."""
import math

import numpy as np

MAX_STEP = 29.0      # degrees. MY CHOICE: two facets that turn by more than this meet at a real edge. CAD exports step a circle by at most 0.5 rad = 28.6 degrees (13 flats); 12 flats (30 degrees) stay flats
FINE_STEP = 13.0     # degrees. MY CHOICE: a surface that fits no simple shape is rounded through its corners only where its facets turn by less than this
FLAT_STEP = 0.06     # degrees: facets that turn by less lie in one plane
FIT = 0.03           # x the height of the arc that a facet cuts off: how far a corner may lie off the fitted surface, on top of the rounding of the file


class Surface:
    """V, F: corners and facets (cleaned). face: group of each facet. kinds: per group ("plane", p, n) | ("round", a, d, R, r, z0) | ("sphere", c, r) | ("smooth",) | ("facets",).
    A round surface is a line (cone, cylinder) or a circle (torus) turned about the axis a + t d."""


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-300)


# ---------------------------------------------------------------- simple shapes
def _frame(d):
    u = _unit(np.cross(d, np.eye(3)[np.abs(d).argmin()]))
    return u, np.cross(d, u)


def _place(k, x):
    """nearest points of simple shape k for points x (n, 3), and the normals there (either way round)"""
    if k[0] == "plane":
        return x - ((x - k[1]) @ k[2])[:, None] * k[2], np.broadcast_to(k[2], x.shape)
    if k[0] == "sphere":
        n = _unit(x - k[1])
        return k[1] + k[2] * n, n
    _, a, d, shape = k
    q = x - a
    z = q @ d
    e = q - z[:, None] * d
    rho = np.linalg.norm(e, axis=1)
    e = e / np.maximum(rho, 1e-300)[:, None]
    if shape[0] == "line":  # through (r0, 0) with direction (sin, cos) in (rho, z)
        _, r0, t = shape
        s, c = math.sin(t), math.cos(t)
        u = (rho - r0) * s + z * c
        r2, z2, nr, nz = r0 + u * s, u * c, np.full(len(x), c), np.full(len(x), -s)
    else:
        _, R, z0, r = shape
        g = np.stack([rho - R, z - z0], axis=1)
        g = _unit(g)
        r2, z2, nr, nz = R + r * g[:, 0], z0 + r * g[:, 1], g[:, 0], g[:, 1]
    return a + z2[:, None] * d + r2[:, None] * e, nz[:, None] * d + nr[:, None] * e


def _radius(k):
    """smallest radius of curvature of a simple shape"""
    if k[0] == "sphere":
        return k[2]
    if k[0] == "round":
        s = k[3]
        return s[1] / max(math.cos(s[2]), 1e-3) if s[0] == "line" else s[3]
    return math.inf


def _circle(p):
    """(centre, radius) through 2D points"""
    m = p.mean(axis=0)
    q = p - m
    b = (q ** 2).sum(axis=1)
    A = np.column_stack([2 * q, np.ones(len(q))])
    s, *_ = np.linalg.lstsq(A, b, rcond=None)
    return m + s[:2], math.sqrt(max(s[2] + s[:2] @ s[:2], 0.0))


def _least(f, v):
    """Gauss-Newton with a numeric slope from a good start; damped when a step does not help"""
    y, damp = f(v), 1e-12
    for _ in range(12):
        J = np.stack([(f(v + h) - f(v - h)) / 2e-6 for h in 1e-6 * np.eye(len(v))], axis=1)
        H = J.T @ J
        for _ in range(5):
            step = np.linalg.lstsq(H + damp * np.trace(H) * np.eye(len(v)), -J.T @ y, rcond=None)[0]
            new = f(v + step)
            if new @ new <= y @ y:
                break
            damp = max(damp, 1e-6) * 30
        else:
            return v
        v, was, y, damp = v + step, y, new, damp / 30
        if np.abs(step).max() < 1e-11 or y @ y > 0.98 * (was @ was):
            break
    return v


def _tuned(k, x):
    """simple shape k with its numbers refined by least squares on points x"""
    size = max(float(np.ptp(x, axis=0).max()), 1e-12)
    if k[0] == "sphere":
        v = size * _least(lambda v: np.linalg.norm(x / size - v[:3], axis=1) - v[3], np.array([*k[1], k[2]]) / size)
        return ("sphere", v[:3], abs(float(v[3])))
    _, a, d, s = k
    u, w = _frame(d)
    a = a + ((x.mean(axis=0) - a) @ d) * d  # near the points, so that turning the axis does not move them far
    z0 = float((a - k[1]) @ d)
    s = ("line", s[1] + math.tan(s[2]) * z0, s[2]) if s[0] == "line" else ("arc", s[1], s[2] - z0, s[3])

    def made(v):
        dd = _unit(d + v[2] * u + v[3] * w)
        aa = a + size * (v[0] * u + v[1] * w)
        return ("round", aa, dd, ("line", s[1] + size * v[4], s[2] + v[5]) if s[0] == "line" else ("arc", s[1] + size * v[4], s[2] + size * v[5], s[3] + size * v[6]))

    def off(v):
        m = made(v)
        q = x - m[1]
        z = q @ m[2]
        rho = np.linalg.norm(q - z[:, None] * m[2], axis=1)
        t = m[3]
        if t[0] == "line":
            return ((rho - t[1]) * math.cos(t[2]) - z * math.sin(t[2])) / size
        return (np.hypot(rho - t[1], z - t[2]) - t[3]) / size
    n = 6 if s[0] == "line" else 7
    if len(x) < n:
        return k
    return made(_least(off, np.zeros(n)))


def _turned(x, c, n, w):
    """a surface of revolution for facets with corners x, middles c, normals n, weights w: the lines along the normals all meet the axis (Pottmann & Randrup 1998)"""
    m = c.mean(axis=0)
    s = max(float(np.ptp(x, axis=0).max()), 1e-12)
    q = (c - m) / s
    sv = np.linalg.eigh(np.einsum("i,ij,ik->jk", w / w.sum(), n, n))
    if sv[0][0] < 1e-5:  # all normals in one plane: a cylinder
        d = sv[1][:, 0]
        u, v = _frame(d)
        cc, r = _circle(np.column_stack([(x - m) @ u, (x - m) @ v]))
        return ("round", m + cc[0] * u + cc[1] * v, d, ("line", r, 0.0))
    L = np.column_stack([np.cross(q, n), n]) * np.sqrt(w / w.sum())[:, None]
    M = L.T @ L
    try:
        D = M[:3, :3] - M[:3, 3:] @ np.linalg.solve(M[3:, 3:] + 1e-14 * np.eye(3), M[3:, :3])
    except np.linalg.LinAlgError:
        return None
    d = np.linalg.eigh(D)[1][:, 0]
    b = -np.linalg.solve(M[3:, 3:] + 1e-14 * np.eye(3), M[3:, :3] @ d)
    a = m + s * np.cross(d, b)
    z = (x - a) @ d
    rho = np.linalg.norm(x - a - z[:, None] * d, axis=1)
    g = np.column_stack([rho, z])
    e = np.linalg.eigh(np.cov((g - g.mean(axis=0)).T))
    if e[0][0] < 1e-6 * e[0][1]:
        t = e[1][:, 1] * (1 if e[1][1, 1] >= 0 else -1)
        t = math.atan2(t[0], t[1])
        if abs(abs(t) - math.pi / 2) < 0.02:
            return None  # a plane
        return ("round", a + g[:, 1].mean() * d, d, ("line", float(g[:, 0].mean()), t))
    if (np.diff(np.sort((g - g.mean(axis=0)) @ e[1][:, 1])) > 1e-4 * s).sum() < 3:
        return None  # a circle goes through any three rings
    cc, r = _circle(g)
    return ("round", a, d, ("arc", float(cc[0]), float(cc[1]), r))


def _ball(x):
    m = x.mean(axis=0)
    q = x - m
    s, *_ = np.linalg.lstsq(np.column_stack([2 * q, np.ones(len(q))]), (q ** 2).sum(axis=1), rcond=None)
    return ("sphere", m + s[:3], math.sqrt(max(s[3] + s[:3] @ s[:3], 0.0)))


# ---------------------------------------------------------------- facets into groups
def recover(V, F, real_flats=False, free=True):
    """Surface from the corners and facets of a closed STL (merged corners). real_flats: take every facet as meant. free: round what fits no simple shape but is finely faceted"""
    import trimesh
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    m = trimesh.Trimesh(V, F, process=False)
    V, F = np.asarray(m.vertices, float), np.asarray(m.faces, np.int64)
    nf = len(F)
    size = float(np.ptp(V, axis=0).max())
    grain = 4e-7 * float(np.abs(V).max()) + 1e-7 * size  # single precision in the file
    N = _unit(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]))
    A = np.asarray(m.area_faces)
    C = V[F].mean(axis=1)
    f, g = m.face_adjacency.T
    ed = np.asarray(m.face_adjacency_edges)
    cosines = np.clip(np.einsum("ij,ij->i", N[f], N[g]), -1, 1)
    turn = np.degrees(np.arctan2(np.linalg.norm(np.cross(N[f], N[g]), axis=1), cosines))
    sign = np.where(m.face_adjacency_convex, 1.0, -1.0)
    flat = turn < FLAT_STEP
    plane_of = connected_components(coo_matrix((np.ones(flat.sum()), (f[flat], g[flat])), shape=(nf, nf)), directed=False)[1]
    smooth = (turn <= MAX_STEP) & ~flat
    face, kinds = -np.ones(nf, np.int64), []
    # neighbours across smooth edges, as a table
    k = np.nonzero(turn <= MAX_STEP)[0]
    src, dst = np.r_[f[k], g[k]], np.r_[g[k], f[k]]
    o = np.argsort(src, kind="stable")
    dst, first = dst[o], np.searchsorted(src[o], np.arange(nf + 1))

    def around(s):
        n = first[s + 1] - first[s]
        return dst[np.repeat(first[s] - np.r_[0, np.cumsum(n)[:-1]], n) + np.arange(n.sum())] if len(s) else s

    wide = np.linalg.norm(V[F] - V[np.roll(F, 1, axis=1)], axis=2)
    wide = 2 * A / np.maximum(wide.max(axis=1), 1e-300)  # the narrow way across each facet

    def fits(kind, s, loose=1.0):
        x = V[F[s]].reshape(-1, 3)
        p, _ = _place(kind, x)
        off = np.linalg.norm(p - x, axis=1).reshape(-1, 3).max(axis=1)
        _, n = _place(kind, C[s])
        return (off < loose * (grain + FIT * np.minimum(wide[s] ** 2 / (8 * _radius(kind)), _radius(kind)))) & (np.abs(np.einsum("ij,ij->i", n, N[s])) > math.cos(math.radians(0.9 * MAX_STEP)))

    def grow(kind, seed):
        for again in range(3):
            have = np.zeros(nf, bool)
            have[seed] = True
            new = seed
            while len(new):
                new = np.unique(around(new))
                new = new[~have[new] & (face[new] == -1)]
                new = new[fits(kind, new, 2.0)]
                have[new] = True
            s = np.nonzero(have)[0]
            better = _tuned(kind, V[np.unique(F[s])])
            ok = fits(better, s)
            if not ok[np.isin(s, seed)].all():
                return None, None
            if ok.all() and again:
                return better, s
            kind = better
        return better, s[ok]

    def take(kind, s):
        face[s] = len(kinds)
        for _ in range(20):  # skewed facets at a pole or a seam turn far, yet all their corners lie on the surface and it bulges out no further than under one allowed step (twice that with the face on all three sides)
            on = face == len(kinds)
            near = np.bincount(f[on[g]], minlength=nf) + np.bincount(g[on[f]], minlength=nf)
            t = np.nonzero((face == -1) & (near >= 2))[0]
            if len(t):
                x = V[F[t]].reshape(-1, 3)
                off = np.linalg.norm(_place(kind, x)[0] - x, axis=1).reshape(-1, 3).max(axis=1)
                y, n = _place(kind, C[t])
                side = np.sign(np.einsum("ij,ij->i", _place(kind, C[s])[1], N[s]).sum())
                t = t[(off < 2 * grain) & (np.linalg.norm(y - C[t], axis=1) < np.where(near[t] == 3, 2, 1) * (1 - math.cos(math.radians(MAX_STEP / 2))) * _radius(kind)) & (side * np.einsum("ij,ij->i", n, N[t]) > 0.3)]
                t = t[np.bincount(plane_of[t], minlength=nf)[plane_of[t]] == np.bincount(plane_of, minlength=nf)[plane_of[t]]]  # an end cap is one flat, its corner triangles are not part of the side
            if not len(t):
                break
            face[t] = len(kinds)
        kinds.append(kind)

    def choose(s, x, c, share=1.0):
        """ball or surface of revolution through the corners x of facets s; a ball also goes through the two rims of a hole, so the normals decide"""
        best, least = None, np.inf
        for kind in (_ball(x), _turned(x, c[s], N[s], A[s])):
            if kind is None or not _radius(kind) < 50 * size:
                continue
            for again in range(2):
                if fits(kind, s).mean() >= share:
                    off = float((A[s] * (1 - np.abs(np.einsum("ij,ij->i", _place(kind, C[s])[1], N[s])))).sum() / A[s].sum())
                    if off < 0.8 * least:
                        best, least = kind, off
                    break
                kind = _tuned(kind, x)
        return best

    def spread(t):
        return (N[t] @ N[t].T if len(t) < 2000 else N[t[::len(t) // 1000]] @ N[t].T).min() < math.cos(math.radians(40))

    if not real_flats:
        size_of = np.bincount(plane_of)
        members = np.argsort(plane_of, kind="stable")
        start = np.r_[0, np.cumsum(size_of)]
        part = lambda c: members[start[c]:start[c + 1]]  # noqa: E731
        # one shape between sharp edges: the facets of a coarse cone are too skewed to start from a few
        k = turn <= MAX_STEP
        patch = connected_components(coo_matrix((np.ones(k.sum()), (f[k], g[k])), shape=(nf, nf)), directed=False)[1]
        for c in np.nonzero(np.bincount(patch) >= 16)[0]:
            s = np.nonzero(patch == c)[0]
            if not spread(s):
                continue
            kind = choose(s, V[np.unique(F[s])], C, 0.9)
            if kind is not None:
                better, t = grow(kind, s[fits(kind, s)])
                if better is not None:
                    take(better, t)
        # doubly curved, and cones: from a patch of facets round a seed
        tried, rng = 0, np.random.default_rng(1)
        bend = np.zeros(nf)
        np.maximum.at(bend, f[smooth], turn[smooth])
        np.maximum.at(bend, g[smooth], turn[smooth])
        flat_area = np.bincount(plane_of, A)[plane_of]
        mid = np.stack([np.bincount(plane_of, A * C[:, i]) for i in range(3)], axis=1)[plane_of] / flat_area[:, None]  # of a strip of a cone lies on its line of symmetry, of half a strip not
        M = np.einsum("fi,fj->fij", N, N)  # do the normals round a facet leave one plane?
        both = connected_components(coo_matrix((np.ones(flat.sum()), (f[flat], g[flat])), shape=(nf, nf)), directed=False)[1]
        T = np.zeros((both.max() + 1, 3, 3))
        np.add.at(T, both, M / np.maximum(np.bincount(both)[both], 1)[:, None, None])
        for p, q in ((f, g), (g, f)):
            np.add.at(T, both[p[smooth]], M[q[smooth]])
        two = np.linalg.eigvalsh(T)[:, 0] > 1e-5
        todo = np.nonzero((face < 0) & (bend > 0) & two[both])[0]
        for s0 in todo[np.argsort(-bend[todo] + rng.random(len(todo)))]:
            if face[s0] >= 0:
                continue
            tried += 1
            if tried > MAX_TRIES:
                break
            s = np.array([s0])
            for _ in range(6):
                n = np.unique(np.r_[s, around(s)])
                n = n[(face[n] < 0) & (flat_area[n] < 8 * flat_area[s0]) & (N[n] @ N[s0] > 0.5)]
                if len(n) == len(s):
                    break
                s = n
                if len(np.unique(plane_of[s])) < 5 or len(s) < 8:
                    continue
                x = V[np.unique(F[s])]
                if len(x) < 8:
                    continue
                best = choose(s, x, mid)
                if best:
                    better, t = grow(best, s)
                    if better is not None and len(t) >= len(s) and spread(t):
                        take(better, t)
                        break
                if len(s) > 40:
                    break
        # strips of a cylinder: three flats in a row that turn about one line, all corners on one circle
        k = np.nonzero(smooth & (turn > 0.2))[0]
        pair, idx = np.unique(np.stack([np.minimum(plane_of[f[k]], plane_of[g[k]]), np.maximum(plane_of[f[k]], plane_of[g[k]])], axis=1), axis=0, return_index=True)
        step, way = turn[k[idx]], sign[k[idx]]
        nb = {}
        for j, (a, b) in enumerate(pair.tolist()):
            nb.setdefault(a, []).append((b, j))
            nb.setdefault(b, []).append((a, j))
        lead = {c: members[start[c]:start[c + 1]][A[members[start[c]:start[c + 1]]].argmax()] for c in nb}
        for b in sorted(nb, key=lambda c: len(nb[c])):
            if face[lead[b]] != -1 or len(nb[b]) < 2:
                continue
            done = False
            for i, (a, ja) in enumerate(nb[b]):
                for c, jc in nb[b][i + 1:]:
                    if done or a == c or way[ja] != way[jc] or not 0.5 < step[ja] / step[jc] < 2 or face[lead[a]] != -1 or face[lead[c]] != -1:
                        continue
                    d = np.cross(N[lead[a]], N[lead[c]])
                    L = np.linalg.norm(d)
                    if L < 1e-9 or abs(d @ N[lead[b]]) > 2e-3 * L + 1e-4:
                        continue
                    seed = np.concatenate([part(q) for q in (a, b, c)])
                    x = V[np.unique(F[seed])]
                    d = d / L
                    u, v = _frame(d)
                    cc, r = _circle(np.column_stack([x @ u, x @ v]))
                    kind = ("round", cc[0] * u + cc[1] * v, d, ("line", r, 0.0))
                    w = np.array([np.ptp(V[np.unique(F[part(q)])] @ np.cross(d, N[lead[q]])) for q in (a, b, c)])
                    if r > 50 * size or w.max() > 3 * w.min() or not fits(kind, seed).all():
                        continue
                    better, s = grow(kind, seed)
                    if better is None:
                        continue
                    fan = np.unique(np.round(np.degrees(np.arctan2(N[s] @ v, N[s] @ u)), 1))
                    if len(fan) >= 12 or fan[-1] - fan[0] > 40:  # a few strips that hardly turn fit free form too: no evidence of a cylinder
                        take(better, s)
                    else:
                        face[s] = -2
                    done = True
    face[face == -2] = -1
    return _finish(V, F, N, A, face, kinds, plane_of, (f, g, ed, turn), grain, size, real_flats, free)


MAX_OFF = 2e-3      # MY CHOICE: x the part size: free form may be rounded by at most this; a file that needs more keeps its flats (and the large error band of an STL)
MAX_FACES = 2000    # MY CHOICE: an STL that falls into more faces than this has no surface worth looking for
MAX_TRIES = 250   # MY CHOICE: seeds tried for cones, spheres and rings before the rest is taken as free form


def _finish(V, F, N, A, face, kinds, plane_of, edges, grain, size, real_flats, free):
    """groups for the facets that fit no round shape: planes, finely faceted free form, coarse facets"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    f, g, ed, turn = edges
    nf = len(F)
    left = face < 0
    area = np.bincount(plane_of, A)
    count = np.bincount(plane_of)
    fine = (turn >= FLAT_STEP) & (turn <= FINE_STEP) & left[f] & left[g] & (not real_flats and free)
    a, b = np.r_[plane_of[f[fine]], plane_of[g[fine]]], np.r_[plane_of[g[fine]], plane_of[f[fine]]]
    mid = np.full(len(area), np.inf)  # typical size of the flats beside each flat
    o = np.argsort(a, kind="stable")
    for q, s in zip(*(lambda w: (w[0], np.split(b[o], w[1][1:])))(np.unique(a[o], return_index=True))) if len(a) else ():
        mid[q] = np.median(area[s])
    plane = ~np.isfinite(mid) | (count >= 4) & (area > 10 * np.where(np.isfinite(mid), mid, 0))
    flat = plane[plane_of] & left
    for c in np.unique(plane_of[flat]):
        s = np.nonzero((plane_of == c) & left)[0]
        n = _unit((N[s] * A[s, None]).sum(axis=0))
        x = V[np.unique(F[s])]
        face[s] = len(kinds)
        kinds.append(("plane", x.mean(axis=0), n))
    rest = np.nonzero(face < 0)[0]
    if len(rest):
        k = (face[f] < 0) & (face[g] < 0) & (turn <= FINE_STEP)
        lab = connected_components(coo_matrix((np.ones(k.sum()), (f[k], g[k])), shape=(nf, nf)), directed=False)[1]
        for c in np.unique(lab[rest]):
            s = rest[lab[rest] == c]
            face[s] = len(kinds)
            kinds.append(("smooth",))
    S = Surface()
    S.V, S.F, S.N, S.A, S.face, S.kinds, S.edges, S.grain, S.size = V, F, N, A, face, kinds, edges, grain, size
    simple = np.array([k[0] != "smooth" for k in kinds])
    # normals at the corners of free form: of the simple face that it runs into, else the mean of its own facets
    S.Nc = N[:, None].repeat(3, axis=1)
    sm = np.nonzero(~simple[face])[0]
    if len(sm):
        P = V[F[sm]]
        ang = np.stack([np.arccos(np.clip(np.einsum("ij,ij->i", _unit(P[:, (i + 1) % 3] - P[:, i]), _unit(P[:, (i + 2) % 3] - P[:, i])), -1, 1)) for i in range(3)], axis=1)
        key = face[sm][:, None] * len(V) + F[sm]
        u, inv = np.unique(key, return_inverse=True)
        inv = inv.reshape(key.shape)
        nn = np.zeros((len(u), 3))
        for i in range(3):
            np.add.at(nn, inv[:, i], ang[:, i, None] * N[sm])
        nn = _unit(nn)
        k = (face[f] != face[g]) & (turn <= FINE_STEP) & (simple[face[f]] != simple[face[g]])
        for p, q, e in zip(f[k], g[k], ed[k]):
            if simple[face[q]]:
                p, q = q, p
            n = _place(kinds[face[p]], V[e])[1]
            n = n * np.sign(n @ N[p])[:, None]
            j = np.searchsorted(u, face[q] * len(V) + e)
            nn[j] = n
        S.Nc[sm] = nn[inv]
    return S


# ---------------------------------------------------------------- points onto the surface
def _pn(P, N, b):
    """PN triangle: points and normals at barycentric coordinates b (n, 3) of triangles with corners P (n, 3, 3) and corner normals N"""
    x = np.zeros((len(P), 3))
    e = np.zeros((len(P), 3))
    for i in range(3):
        x += P[:, i] * b[:, i, None] ** 3
        for j in range(3):
            if i != j:
                q = (2 * P[:, i] + P[:, j] - np.einsum("ij,ij->i", P[:, j] - P[:, i], N[:, i])[:, None] * N[:, i]) / 3
                x += 3 * q * (b[:, i] ** 2 * b[:, j])[:, None]
                e += q / 6
    x += 6 * (e + (e - P.mean(axis=1)) / 2) * (b[:, 0] * b[:, 1] * b[:, 2])[:, None]
    return x, _unit(np.einsum("ij,ijk->ik", b, N))


class _Free:
    """free form as points with normals: a point goes onto the plane through the nearest one"""

    def __init__(self, S, c):
        from scipy.spatial import cKDTree
        s = np.nonzero(S.face == c)[0]
        P = S.V[S.F[s]]
        side = np.linalg.norm(P - np.roll(P, -1, axis=1), axis=2)
        step = np.maximum(0.7 * 2 * S.A[s] / side.max(axis=1), side.max(axis=1) / 30)
        n = np.clip(np.ceil(side.max(axis=1) / step), 2, 30).astype(int)
        xs, ns, own = [], [], []
        for q in np.unique(n):
            i, j = np.array([(i, j) for i in range(q + 1) for j in range(q + 1 - i)]).T
            b = np.stack([i, j, q - i - j], axis=1) / q
            k = np.nonzero(n == q)[0]
            K = np.repeat(k, len(b))
            t = np.tile(b, (len(k), 1))
            x, m = _pn(P[K], S.Nc[s][K], t)
            flat = np.einsum("ij,ijk->ik", t, P[K])  # corner normals beside slivers can be far off: no further from the facet than facets this fine can lie
            off, most = np.linalg.norm(x - flat, axis=1), 0.03 * (2 * S.A[s] / side.max(axis=1))[K]
            far = off > most
            x[far] = flat[far] + (x - flat)[far] * (most[far] / off[far])[:, None]
            m[far] = S.N[s][K[far]]
            xs.append(x)
            ns.append(m)
            own.append(K)
        self.x, self.n, own = np.vstack(xs), np.vstack(ns), np.concatenate(own)
        f, g, ed, turn = S.edges
        k = (S.face[f] == c) & (S.face[g] == c) & (turn > 0.3)
        w = 2 * S.A / np.maximum(np.linalg.norm(S.V[S.F] - S.V[np.roll(S.F, 1, axis=1)], axis=2).max(axis=1), 1e-300)
        k &= np.radians(turn) > 2 * max(getattr(S, "moved", 0.0), S.grain) * (1 / np.maximum(w[f], 1e-300) + 1 / np.maximum(w[g], 1e-300))  # narrow facets turn because of the clean-up or the rounding of the file
        C = S.V[S.F].mean(axis=1)
        d = _unit(S.V[ed[k, 1]] - S.V[ed[k, 0]])
        gap = C[g[k]] - C[f[k]]
        gap = np.linalg.norm(gap - np.einsum("ij,ij->i", gap, d)[:, None] * d, axis=1)
        r = np.full(len(S.F), np.inf)
        for q in (f, g):
            np.minimum.at(r, q[k], gap / np.radians(turn[k]))
        self.r, self.tree = r[s][own], cKDTree(self.x)

    def __call__(self, x):
        i = self.tree.query(x)[1]
        n = self.n[i]
        return x - np.einsum("ij,ij->i", x - self.x[i], n)[:, None] * n, n

    def radius(self, x):
        return self.r[self.tree.query(x)[1]]


def _walls(S):
    """(places, side that a triangle may have there): where a wall is thin the flat triangles of its two round skins must not cut through each other, and a flat strip needs enough elements
    along it to wrinkle. The thickness is that of the
    largest ball inside the part that touches the surface there and on the far side (shrinking balls, Ma et al. 2012)"""
    from scipy.spatial import cKDTree
    P = S.V[S.F]
    side = np.linalg.norm(P - np.roll(P, -1, axis=1), axis=2).max(axis=1)
    n = np.clip(np.ceil(side / np.maximum(2 * S.A / side, side / 12)), 1, 12).astype(int)
    xs, own = [], []
    for q in np.unique(n):
        i, j = np.array([(i, j) for i in range(q) for j in range(q - i)]).T
        b = np.stack([i + 1 / 3, j + 1 / 3, q - i - j - 2 / 3], axis=1) / q
        k = np.nonzero(n == q)[0]
        xs.append(np.einsum("bi,kij->kbj", b, P[k]).reshape(-1, 3))
        own.append(np.repeat(k, len(b)))
    x, own = np.vstack(xs), np.concatenate(own)
    m, R = S.N[own], np.array([_radius(k) for k in S.kinds])[S.face[own]]
    tree, hit = cKDTree(x), np.full(len(x), -1)
    todo = np.arange(len(x))
    for c, kind in enumerate(S.kinds):
        if kind[0] == "smooth":
            i = np.nonzero(S.face[own] == c)[0]
            R[i] = S.put[c].radius(x[i])
    r = np.minimum(0.45 * R, 0.5 * S.size)  # a thicker wall sets no limit
    for _ in range(25):
        d, q = tree.query(x[todo] - r[todo, None] * m[todo])
        go = (d < r[todo] * (1 - 1e-6)) & (q != todo)
        todo, q = todo[go], q[go]
        if not len(todo):
            break
        v = x[todo] - x[q]
        r[todo] = (v ** 2).sum(axis=1) / np.maximum(2 * np.einsum("ij,ij->i", v, m[todo]), 1e-300)
        hit[todo] = q
    k = np.nonzero((hit >= 0) & (np.einsum("ij,ij->i", m, m[np.maximum(hit, 0)]) < -0.7))[0]
    return x[k], np.minimum(np.sqrt(8 * R[k] * WALL_SAG * 2 * r[k]), WALL_LONG * 2 * r[k])


WALL_LONG = 10.0   # MY CHOICE: no side longer than this many wall thicknesses: one long element over a thin strip is too stiff to show its wrinkle
WALL_SAG = 0.15    # MY CHOICE: a flat triangle on a round face may cut at most this share of the wall thickness


def _placers(S):
    return [(lambda x, k=k: _place(k, x)) if k[0] != "smooth" else _Free(S, c) for c, k in enumerate(S.kinds)]


def _onto(put, x, labels):
    """points x (n, 3) onto all the surfaces in their row of labels (n, m; -1 = none) at once: the nearest point of a face, an edge or a corner"""
    x = x.copy()
    for _ in range(12):
        n, d = np.zeros((*labels.shape, 3)), np.zeros(labels.shape)
        for c in np.unique(labels[labels >= 0]):
            i, j = np.nonzero(labels == c)
            p, m = put[c](x[i])
            n[i, j] = m
            d[i, j] = np.einsum("ij,ij->i", p - x[i], m)
        G = np.einsum("nik,njk->nij", n, n) + 1e-4 * np.eye(labels.shape[1]) + np.einsum("ij,jk->ijk", (labels < 0).astype(float), np.eye(labels.shape[1]))
        step = np.einsum("nij,ni->nj", n, np.linalg.solve(G, d[:, :, None])[:, :, 0])
        x += step
        if np.abs(step).max(initial=0.0) < 1e-10 * max(np.abs(x).max(initial=0.0), 1e-300):
            break
    return x


# ---------------------------------------------------------------- new triangles on it
def _edge_table(T, nv):
    """edges (k, 2) of a closed triangle mesh, their two triangles and the two corners opposite"""
    a = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
    opp, own = np.concatenate([T[:, 2], T[:, 0], T[:, 1]]), np.tile(np.arange(len(T)), 3)
    key = a.min(axis=1) * nv + a.max(axis=1)
    o = np.argsort(key, kind="stable")
    key = key[o]
    if len(key) % 2 or (key[::2] != key[1::2]).any() or (key[1:-1:2] == key[2::2]).any():
        raise ValueError("the surface is not closed, or more than two facets meet at an edge")
    return np.stack([key[::2] // nv, key[::2] % nv], axis=1), own[o].reshape(-1, 2), opp[o].reshape(-1, 2), key[::2]


def _low(n, idx, val):
    out = np.full(n, np.inf)
    np.minimum.at(out, idx, val)
    return out


def _turned_over(V, T, n):
    c = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    return np.einsum("ij,ij->i", c, n) <= 0.2 * np.linalg.norm(c, axis=1)


def _shape(V, T):
    """1 for an even-sided triangle, 0 for a flat one"""
    P = V[T]
    return 2 * 3 ** 0.5 * np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1) / np.maximum(((P - np.roll(P, 1, axis=1)) ** 2).sum(axis=(1, 2)), 1e-300)


class Mesh:
    """V, T: triangles; face: group of each; put: see _placers"""


def _labels(T, face, nv, most=None):
    """the groups that meet at each corner, (nv, m), filled up with -1"""
    p = np.unique(np.stack([T.ravel(), np.repeat(face, 3)], axis=1), axis=0)
    n = np.bincount(p[:, 0], minlength=nv)
    out = -np.ones((nv, max(int(n.max()), 1)), np.int64)
    out[p[:, 0], np.arange(len(p)) - np.repeat(np.r_[0, np.cumsum(n)[:-1]], n)] = p[:, 1]
    return out, n


def remesh(S, maxh, curvature=2.0, grading=0.3, local=(), rounds=12, put=None):
    """new triangles on Surface S: sides about maxh, at most radius / curvature on round faces, and h round each ((x, y, z), h) of local, growing by `grading` per mm away from there.
    Returns (V, T, face of each triangle, {(i, j): middle of the side on the surface})."""
    put = S.put = put or getattr(S, "put", None) or _placers(S)
    V, T, face = S.V.copy(), S.F.copy(), S.face.copy()
    E, tr, _, _ = _edge_table(T, len(V))
    crease = face[tr[:, 0]] != face[tr[:, 1]]
    fixed = np.zeros(len(V), bool)  # corners: where an edge line ends, forks or turns
    lab, n = _labels(T, face, len(V))
    k = E[crease]
    cnt = np.bincount(k.ravel(), minlength=len(V))
    fixed |= (cnt != 2) & (cnt > 0) | (n > 2)
    d = _unit(V[k[:, 1]] - V[k[:, 0]])
    tot = np.zeros((len(V), 3))
    np.add.at(tot, k[:, 0], d)
    np.add.at(tot, k[:, 1], -d)
    fixed |= (cnt == 2) & (np.linalg.norm(tot, axis=1) > 2 * math.sin(math.radians(20)))
    at = np.array([q for q, _ in local], float).reshape(-1, 3)
    ah = np.array([h for _, h in local], float)
    rad = np.array([_radius(q) for q in S.kinds])
    free = [c for c, q in enumerate(S.kinds) if q[0] == "smooth"]
    least = 0.02 * maxh
    if getattr(S, "walls", None) is None:
        from scipy.spatial import cKDTree
        x, side = _walls(S)
        k = side < 0.5 * S.size
        S.walls = cKDTree(x[k]) if k.any() else None, side[k]
    walls, side = S.walls

    def sizes():
        h = np.full(len(V), float(maxh))
        r = np.where(lab >= 0, rad[lab], np.inf).min(axis=1)
        for c in free:
            i = np.nonzero((lab == c).any(axis=1))[0]
            if len(i):
                r[i] = np.minimum(r[i], put[c].radius(V[i]))
        h = np.minimum(h, np.maximum(r / curvature, least))
        if walls is not None:
            dist, i = walls.query(V)
            h = np.minimum(h, side[i] + grading * dist)
        for s in range(0, len(at), 50):
            dist = np.linalg.norm(V[:, None] - at[None, s:s + 50], axis=2)
            h = np.minimum(h, (ah[s:s + 50] + grading * np.maximum(dist - ah[s:s + 50], 0)).min(axis=1))
        L = np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1)
        for _ in range(60):
            was = h.copy()
            np.minimum.at(h, E[:, 0], was[E[:, 1]] + grading * L)
            np.minimum.at(h, E[:, 1], was[E[:, 0]] + grading * L)
            if (was - h).max() < 0.02 * maxh:
                break
        return h

    def per(h):
        """1 / size along each side, for a size that grows evenly from one end to the other"""
        a, b = np.minimum(h[E[:, 0]], h[E[:, 1]]), np.maximum(h[E[:, 0]], h[E[:, 1]])
        return np.where(b > 1.001 * a, np.log(b / a) / np.maximum(b - a, 1e-300), 1 / a)

    def normals():
        n = np.zeros((len(T), 3))
        c = V[T].mean(axis=1)
        for q in np.unique(face):
            i = np.nonzero(face == q)[0]
            n[i] = put[q](c[i])[1]
        m = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
        return n * np.where(np.einsum("ij,ij->i", n, m) < 0, -1.0, 1.0)[:, None]
    rng = np.random.default_rng(0)

    def flips(n):
        """the other diagonal of two triangles where that makes better angles"""
        for _ in range(n):
            E, tr, opp, key = _edge_table(T, len(V))
            k = np.nonzero(face[tr[:, 0]] == face[tr[:, 1]])[0]
            a, b, c, d = V[E[k, 0]], V[E[k, 1]], V[opp[k, 0]], V[opp[k, 1]]
            ang = lambda p, q, r: np.arccos(np.clip(np.einsum("ij,ij->i", _unit(q - p), _unit(r - p)), -1, 1))  # noqa: E731
            want = ang(c, a, b) + ang(d, a, b) > math.pi + 1e-3
            k = k[want]
            kn = np.minimum(opp[k, 0], opp[k, 1]) * len(V) + np.maximum(opp[k, 0], opp[k, 1])
            pos = np.minimum(np.searchsorted(key, kn), len(key) - 1)
            k = k[(key[pos] != kn) & (opp[k, 0] != opp[k, 1])]
            if not len(k):
                break
            nn = normals()
            t0, t1, e0, e1, c, d = tr[k, 0], tr[k, 1], E[k, 0].copy(), E[k, 1].copy(), opp[k, 0], opp[k, 1]
            # triangle 0 runs e0 -> e1 -> c; else swap
            q = T[t0]
            i0 = (q == e0[:, None]).argmax(axis=1)
            fwd = q[np.arange(len(k)), (i0 + 1) % 3] == e1
            e0, e1 = np.where(fwd, e0, e1), np.where(fwd, e1, e0)
            new0, new1 = np.stack([e0, d, c], axis=1), np.stack([e1, c, d], axis=1)
            good = ~_turned_over(V, new0, nn[t0]) & ~_turned_over(V, new1, nn[t1]) & (np.minimum(_shape(V, new0), _shape(V, new1)) > np.minimum(0.05, np.minimum(_shape(V, T[t0]), _shape(V, T[t1]))))
            val = rng.random(len(k))
            val[~good] = np.inf
            best = _low(len(T), np.r_[t0, t1], np.r_[val, val])
            s = good & (best[t0] == val) & (best[t1] == val)
            kn = np.minimum(c, d) * len(V) + np.maximum(c, d)
            _, firsts = np.unique(np.where(s, kn, -1 - np.arange(len(kn))), return_index=True)
            pick = np.zeros(len(k), bool)
            pick[firsts] = True
            s &= pick
            if not s.any():
                break
            T[t0[s]], T[t1[s]] = new0[s], new1[s]
    for turn in range(rounds):
        # long sides in two
        for _ in range(40):
            E, tr, opp, key = _edge_table(T, len(V))
            lab, n = _labels(T, face, len(V))
            h = sizes()
            L = np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1) * per(h)
            k = np.nonzero(L > 4 / 3)[0]
            if not len(k):
                break
            # only a side that is the longest of both its triangles is cut (Rivara 1997), or ever flatter triangles come out
            length = np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1) * (1 + 1e-6 * rng.random(len(E)))
            best = -_low(len(T), tr.ravel(), -np.repeat(length, 2))
            top = np.zeros(len(T), np.int64)
            for q in (0, 1):
                m = np.nonzero(length == best[tr[:, q]])[0]
                top[tr[m, q]] = m
            want = np.zeros(len(T), bool)
            want[tr[k]] = True
            for _ in range(50):
                more = want.copy()
                more[tr[top[want]]] = True
                if (more == want).all():
                    break
                want = more
            k = np.unique(top[want])
            k = k[(top[tr[k]] == k[:, None]).all(axis=1)]
            new = len(V) + np.arange(len(k))
            two = face[tr[k]]
            x = 0.5 * (V[E[k, 0]] + V[E[k, 1]])
            V = np.vstack([V, _onto(put, x, np.where(np.stack([np.ones(len(k), bool), two[:, 0] != two[:, 1]], axis=1), two, -1))])
            fixed = np.r_[fixed, np.zeros(len(k), bool)]
            more = []
            for s in (0, 1):
                t = tr[k, s]
                q = T[t].copy()
                a = np.where(q == E[k, 1][:, None], new[:, None], q)
                more.append(np.where(q == E[k, 0][:, None], new[:, None], q))
                T[t] = a
                face = np.r_[face, face[t]]
            T = np.vstack([T, *more])
            flips(2)
            if len(T) > 400000:
                raise ValueError("the surface mesh grows without end")
        # short sides away
        for _ in range(40):
            E, tr, opp, key = _edge_table(T, len(V))
            lab, n = _labels(T, face, len(V))
            h = sizes()
            L = np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1) * per(h)
            line = face[tr[:, 0]] != face[tr[:, 1]]
            on = n > 1
            k = np.nonzero(L < 0.7)[0]
            go = np.stack([~fixed[E[k, 0]] & (~on[E[k, 0]] | line[k]), ~fixed[E[k, 1]] & (~on[E[k, 1]] | line[k])], axis=1)
            keep = go.any(axis=1)
            k, go = k[keep], go[keep]
            if not len(k):
                break
            # the end that goes: the one not on an edge line, else either
            flip = ~go[:, 0] | (go[:, 1] & ~on[E[k, 1]] & on[E[k, 0]])
            a, b = np.where(flip, E[k, 1], E[k, 0]), np.where(flip, E[k, 0], E[k, 1])
            # only two corners may be joined to both ends
            nb = _common(E, len(V), a, b)
            # triangles round a, with a moved to b, must not turn over or grow long sides
            o = np.argsort(T.ravel(), kind="stable")
            first = np.r_[0, np.cumsum(np.bincount(T.ravel(), minlength=len(V)))]
            cn = first[a + 1] - first[a]
            who = np.repeat(np.arange(len(a)), cn)
            t = o[np.arange(cn.sum()) - np.repeat(np.cumsum(cn) - cn, cn) + np.repeat(first[a], cn)] // 3
            q = T[t]
            live = ~(q == b[who][:, None]).any(axis=1)
            who, t, q = who[live], t[live], q[live]
            q2 = np.where(q == a[who][:, None], b[who][:, None], q)
            nn = normals()
            bad = _turned_over(V, q2, nn[t])
            new = _shape(V, q2)
            far = np.linalg.norm(V[q2] - V[b[who]][:, None], axis=2).max(axis=1) > 1.4 * np.maximum(h[b[who]], h[q].min(axis=1))
            long = np.linalg.norm(V[q] - V[a[who]][:, None], axis=2).max(axis=1) > 1.4 * h[b[who]]
            bad |= far & ~long | (new < 0.05) & (new < _shape(V, q))
            ok = (nb == 2) & (np.bincount(who, bad, minlength=len(a)) == 0)
            k, a, b = k[ok], a[ok], b[ok]
            if not len(k):
                break
            val = L[k] + 1e-9 * rng.random(len(k))
            one = np.minimum(_low(len(V), a, val), _low(len(V), b, val))
            two = one.copy()
            np.minimum.at(two, E[:, 0], one[E[:, 1]])
            np.minimum.at(two, E[:, 1], one[E[:, 0]])
            s = (two[a] == val) & (two[b] == val)
            to = np.arange(len(V))
            to[a[s]] = b[s]
            T = to[T]
            live = (T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 2] != T[:, 0])
            T, face = T[live], face[live]
            used, inv = np.unique(T, return_inverse=True)
            V, fixed, T = V[used], fixed[used], inv.reshape(-1, 3)
        flips(8)
        # even out
        E, tr, opp, key = _edge_table(T, len(V))
        lab, n = _labels(T, face, len(V))
        h = sizes()
        for _ in range(3):
            nn = normals()
            c, w = V[T].mean(axis=1), np.linalg.norm(np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]), axis=1) / np.minimum(h[T].mean(axis=1), 1e300) ** 2
            goal, tot = np.zeros((len(V), 3)), np.zeros(len(V))
            for i in range(3):
                np.add.at(goal, T[:, i], c * w[:, None])
                np.add.at(tot, T[:, i], w)
            line = E[face[tr[:, 0]] != face[tr[:, 1]]]
            on = n > 1
            goal[on], tot[on] = 0, 0
            for i, j in ((0, 1), (1, 0)):
                np.add.at(goal, line[:, i], V[line[:, j]])
                np.add.at(tot, line[:, i], 1.0)
            x = np.where((fixed | (tot == 0))[:, None], V, goal / np.maximum(tot, 1e-300)[:, None])
            x = np.where(on[:, None], 0.5 * (x + V), x)
            i = np.nonzero(~fixed)[0]
            x[i] = _onto(put, x[i], lab[i])
            was = _shape(V, T)
            for _ in range(10):
                new = _shape(x, T)
                bad = _turned_over(x, T, nn) | (new < 0.05) & (new < was)
                v = np.unique(T[bad])
                if not len(v) or np.allclose(x[v], V[v]):
                    break
                x[v] = V[v]
            V = x
    return V, T, face, _middles(S, put, V, T, face)


def _common(E, nv, a, b):
    """number of corners joined to both a and b"""
    from scipy.sparse import coo_matrix
    G = coo_matrix((np.ones(2 * len(E)), (np.r_[E[:, 0], E[:, 1]], np.r_[E[:, 1], E[:, 0]])), shape=(nv, nv)).tocsr()
    return np.asarray(G[a].multiply(G[b]).sum(axis=1)).ravel().astype(int)


def _middles(S, put, V, T, face):
    """{(i, j): point} for the sides whose middle lies off the chord"""
    E, tr, _, _ = _edge_table(T, len(V))
    two = face[tr]
    x = 0.5 * (V[E[:, 0]] + V[E[:, 1]])
    y = _onto(put, x, np.where(np.stack([np.ones(len(E), bool), two[:, 0] != two[:, 1]], axis=1), two, -1))
    off = np.linalg.norm(y - x, axis=1) > 1e-7 * np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1)
    return {(int(i), int(j)): q for (i, j), q in zip(E[off], y[off])}


# ---------------------------------------------------------------- an STL file
def from_file(path, sliver, real_flats=False):
    """Surface of an STL file, with .put (see _placers), .volume, .off_mm (largest distance between it and the facets), .cleaned (facets before, after, mm the clean-up may move the
    surface) and .free (groups of free form). ValueError when it is not one closed skin"""
    import trimesh
    m = trimesh.load(str(path), file_type="stl", process=False)
    m.merge_vertices()
    m.update_faces(m.nondegenerate_faces(height=0))
    m.remove_unreferenced_vertices()
    if len(m.faces) < 4 or not m.is_watertight or not m.is_winding_consistent:
        raise ValueError("the STL is not one closed skin")
    V, F = np.asarray(m.vertices, float), np.asarray(m.faces, np.int64)
    if m.volume < 0:
        F = F[:, ::-1]
    size = float(np.ptp(V, axis=0).max())
    limit, before = sliver * size, len(F)
    side = V[F] - V[np.roll(F, 1, axis=1)]
    high = np.linalg.norm(np.cross(side[:, 0], side[:, 1]), axis=1) / np.linalg.norm(side, axis=2).max(axis=1)
    cleaned = (before, before, 0.0)
    _edge_table(F, len(V))
    S = recover(V, F, real_flats)
    wide = np.array([S.A[S.face == c].sum() / max(float(np.ptp(S.V[S.F[S.face == c]].reshape(-1, 3), axis=0).max()), 1e-300) for c in range(len(S.kinds))])
    loose = np.array([k[0] == "smooth" for k in S.kinds]) | (wide < limit)  # slivers inside a simple face do no harm
    if ((high < limit) & loose[S.face]).any():
        import manifold3d as mf
        M = mf.Manifold(mf.Mesh(np.asarray(V, np.float32), np.asarray(F, np.uint32)))
        if M.status() != mf.Error.NoError:
            raise ValueError("the STL is not one closed skin")
        o = M.simplify(limit).to_mesh()
        V, F = np.asarray(o.vert_properties)[:, :3].astype(float), np.asarray(o.tri_verts, np.int64)
        cleaned = (before, len(F), limit)
        _edge_table(F, len(V))
        S = recover(V, F, real_flats)
    S.moved, S.cleaned = cleaned[2], cleaned
    S.put = _placers(S)
    S.volume, S.off_mm, free = _measure(S)
    if free > MAX_OFF * size:  # too coarse to guess: those faces keep their flats
        S = recover(V, F, False, False)
        S.moved, S.cleaned = cleaned[2], cleaned
        S.put = _placers(S)
        S.volume, S.off_mm, free = _measure(S)
        f, g, _, turn = S.edges
        k = (S.face[f] != S.face[g]) & (turn <= MAX_STEP) & (turn > FLAT_STEP)
        flat = np.array([q[0] == "plane" for q in S.kinds])
        S.free = np.unique(np.r_[S.face[f[k]], S.face[g[k]]])
        S.free = [int(c) for c in S.free if flat[c]]
    else:
        S.free = [c for c, k in enumerate(S.kinds) if k[0] == "smooth"]
    if len(S.kinds) > MAX_FACES:
        raise ValueError(f"its facets make {len(S.kinds)} separate faces")
    return S


def _measure(S):
    a, b = _measured(S, 3), _measured(S, 6)
    return (4 * b[0] - a[0]) / 3, *b[1:]  # the error of flat pieces falls with the square of their number


def _measured(S, n):
    """volume inside the surface, and how far it lies from the facets: every facet in n x n pieces, each put on its own group"""
    ij = np.array([(i, j) for i in range(n + 1) for j in range(n + 1 - i)])
    at = {tuple(q): k for k, q in enumerate(ij.tolist())}
    tri = np.array([(at[i, j], at[i + 1, j], at[i, j + 1]) for i in range(n) for j in range(n - i)] + [(at[i + 1, j], at[i + 1, j + 1], at[i, j + 1]) for i in range(n) for j in range(n - 1 - i)])
    b = np.column_stack([n - ij.sum(axis=1), ij]) / n
    vol, off, free, c0 = 0.0, 0.0, 0.0, S.V.mean(axis=0)
    _, tr, opp, _ = _edge_table(S.F, len(S.V))
    beside = np.zeros((len(S.F), 3), np.int64)  # group across the side opposite each corner
    for s in (0, 1):
        beside[tr[:, s], (S.F[tr[:, s]] == opp[:, s, None]).argmax(axis=1)] = S.face[tr[:, 1 - s]]
    for c in np.unique(S.face):
        P = S.V[S.F[S.face == c]] - 0.0
        x = np.einsum("kb,fbi->fki", b, P)
        y = x.copy()
        if S.kinds[c][0] != "plane":
            y = S.put[c](x.reshape(-1, 3))[0].reshape(x.shape)
        for i in range(3):  # a side between two groups lies on both
            k = np.nonzero(beside[S.face == c, i] != c)[0]
            s = np.nonzero((b[:, i] == 0) & (b.max(axis=1) < 1))[0]
            if len(k):
                two = np.stack([np.full(len(k), c), beside[S.face == c, i][k]], axis=1)
                y[k[:, None], s] = _onto(S.put, x[k[:, None], s].reshape(-1, 3), np.repeat(two, len(s), axis=0)).reshape(len(k), len(s), 3)
        far = float(np.linalg.norm(y - x, axis=2).max())
        off, free = max(off, far), max(free, far if S.kinds[c][0] == "smooth" else 0.0)
        x = y
        q = x[:, tri] - c0
        vol += float(np.einsum("fti,fti->", q[:, :, 0], np.cross(q[:, :, 1], q[:, :, 2]))) / 6
    return vol, off, free
