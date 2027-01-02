"""Contact between any two pieces of a garment: a piece may not pass through another one.

Cloth.k_self only keeps vertices 4 mm apart. On an 8-12 mm mesh a vertex slips through the middle of a triangle without coming
near a vertex, and once through nothing knows it is on the wrong side: on the IKIYA coat the under-sleeves went through the
fronts while the arms came down (1 Jan 2027). Here every vertex is held `gap` away from the triangles of every other piece, ON
THE SIDE IT CAME FROM, or, for pieces with a stated order, on the side that order gives. Otherwise the side is read when the vertex
first comes within `reach` of the piece and kept for as long as it stays
there (the vertex-triangle proximity test of Bridson, Fedkiw and Anderson 2002, with the side remembered instead of taken from the
current position, so a vertex that is pushed through is brought back).

Pairs are found by a box search in the cloth's own triangle tree. They are found again before any vertex can have moved far enough
for a pair that is not on the list to touch, so none is missed between searches. Not covered: a piece through itself, and two
edges that cross with no vertex near (the run's pieces_crossing check still counts those). Pairs of pieces with a stated
order get the gap `near`, smaller than that rule's own; covered pairs (a collar swinging down) change sides on purpose and are left out.
The first row of vertices beside a seam is left out while the seam closes, when the side it is on says nothing. Once the garment is sewn
(closed()) it is taken in, `near` from the other sheet, on the side it has then.

Where the body leaves less room than two skin clearances and the gap (8 mm between arm and torso against 11 mm), the body push, last in each step,
pressed an under-sleeve through the front. `final` contact passes after it let the skin clearance give way instead (on by default with
contact_all, sim key contact_final). Fine GPU runs of one coat, passing pieces_crossing: 0 of 5 without it (8 to 15 crossing edges); with it
the first run had none left at the sleeves but failed on one point of a stacked piece that had been read on the wrong side while sewing, which
is why stacked pieces now take the stated side. No fine run of that last change has been judged yet.

Until 1 Jan 2027 runs on a GPU did not repeat exactly: of six runs of a fine coat with the first version of this contact and the same settings,
four agreed to 0.02 mm on average, one differed from them by 1.7 mm (99th percentile 10 mm) and one by 3.5 mm (21 mm), and crossing edges were
20 to 23 in five and 47 in the last. The pushes here, in layer_order and in patch_glue were added as floats in whatever order the threads
finished; they are now added exactly (exact_sum.py). The coat still magnifies any small change of its settings, so a crossing check passed once
can be luck: run it again with, say, a slightly different time step before relying on it.
"""
import numpy as np
import warp as wp
from scipy import sparse

from .exact_sum import fixed, k_move, totals

TOL = 0.15  # a foot this far outside a triangle (barycentric) still counts, so a vertex over a ridge is not dropped


@wp.func
def foot(p: wp.vec3, a: wp.vec3, b: wp.vec3, c: wp.vec3):
    """Barycentric weights of p's foot on the plane of (a, b, c)."""
    u, v, d = b - a, c - a, p - a
    uu, uv, vv, du, dv = wp.dot(u, u), wp.dot(u, v), wp.dot(v, v), wp.dot(d, u), wp.dot(d, v)
    q = wp.max(uu * vv - uv * uv, 1.0e-20)
    s, t = (vv * du - uv * dv) / q, (uu * dv - uv * du) / q
    return wp.vec3(1.0 - s - t, s, t)


@wp.kernel
def k_near(x: wp.array(dtype=wp.vec3), tri: wp.array(dtype=wp.vec3i), piece: wp.array(dtype=int), root: wp.array(dtype=int),
           skip: wp.array2d(dtype=int), mesh: wp.uint64, reach: float, room: int, n: wp.array(dtype=int),
           pv: wp.array(dtype=int), pt: wp.array(dtype=int)):
    """List (vertex, triangle) for every triangle of another piece whose plane foot is on it and nearer than reach."""
    i = wp.tid()
    p, r = x[i], wp.vec3(reach, reach, reach)
    q = wp.mesh_query_aabb(mesh, p - r, p + r)
    f = int(0)
    while wp.mesh_query_aabb_next(q, f):
        t = tri[f]
        if skip[piece[i], piece[t[0]]] == 1 or root[t[0]] == root[i] or root[t[1]] == root[i] or root[t[2]] == root[i]:
            continue
        a, b, c = x[t[0]], x[t[1]], x[t[2]]
        w = foot(p, a, b, c)
        if wp.min(wp.min(w[0], w[1]), w[2]) < -TOL or wp.length(p - (a * w[0] + b * w[1] + c * w[2])) > reach:
            continue
        k = wp.atomic_add(n, 0, 1)
        if k < room:
            pv[k] = i
            pt[k] = f


@wp.func
def height(x: wp.array(dtype=wp.vec3), i: int, t: wp.vec3i):
    """(weights of the foot, signed height over the plane)"""
    a, b, c = x[t[0]], x[t[1]], x[t[2]]
    w = foot(x[i], a, b, c)
    return wp.vec4(w[0], w[1], w[2], wp.dot(x[i] - a, wp.normalize(wp.cross(b - a, c - a))))


@wp.kernel
def k_count(x: wp.array(dtype=wp.vec3), v: wp.array(dtype=int), t: wp.array(dtype=wp.vec3i), s: wp.array(dtype=float), gap: wp.array(dtype=float),
            cnt: wp.array(dtype=float)):
    k = wp.tid()
    h = height(x, v[k], t[k])
    if h[3] * s[k] >= gap[k] or wp.min(wp.min(h[0], h[1]), h[2]) < -TOL:
        return
    wp.atomic_add(cnt, v[k], 1.0)
    for j in range(3):
        wp.atomic_add(cnt, t[k][j], 1.0)


@wp.kernel
def k_push(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), v: wp.array(dtype=int), t: wp.array(dtype=wp.vec3i), s: wp.array(dtype=float),
           gap: wp.array(dtype=float), cnt: wp.array(dtype=float), dx: wp.array(dtype=wp.vec3i)):
    """Both sides of a pair take the same share, as in layer_order.k_order, so a push never moves the garment as a whole."""
    k = wp.tid()
    i, f = v[k], t[k]
    h = height(x, i, f)
    if h[3] * s[k] >= gap[k] or wp.min(wp.min(h[0], h[1]), h[2]) < -TOL:
        return
    d = w[i] + w[f[0]] * h[0] * h[0] + w[f[1]] * h[1] * h[1] + w[f[2]] * h[2] * h[2]
    if d <= 0.0:
        return
    m = (gap[k] - h[3] * s[k]) / (d * wp.max(wp.max(cnt[i], cnt[f[0]]), wp.max(cnt[f[1]], cnt[f[2]])))
    n = wp.normalize(wp.cross(x[f[1]] - x[f[0]], x[f[2]] - x[f[0]])) * s[k]
    wp.atomic_add(dx, i, fixed(n * (m * w[i])))
    for j in range(3):
        wp.atomic_add(dx, f[j], fixed(-n * (m * w[f[j]] * h[j])))


def stated_sides(orders, names, X, tris, piece):
    """Side of a vertex of piece i on a triangle of piece j, where the job states which of them lies on top: a (P, P) table of 1 and -1, 0 = not stated.
    orders: lists of piece names, lowest first. X: placed start positions, which say which side of a piece is out (as in LayerOrder)."""
    num, T = {n: i for i, n in enumerate(names)}, np.asarray(tris)
    N = np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]])
    away = (N[:, :2] * X[T].mean(1)[:, :2]).sum(1)  # from the body's upright axis
    out = np.where(np.bincount(np.asarray(piece)[T[:, 0]], away, len(names)) > 0, 1, -1)
    S = np.zeros((len(names), len(names)), int)
    for q in orders or []:
        for k, lo in enumerate(q):
            for hi in q[k + 1:]:
                a, b = num[lo], num[hi]
                S[b, a], S[a, b] = out[a], -out[b]
    return S


class ClothContact:
    def __init__(self, cl, tris, piece, skip=(), gap=0.003, reach=0.01, held=(), near=0.0015, sides=None):
        """skip: pairs of piece numbers left alone. held: pairs that other rules space, kept `near` apart here. gap, reach, near in m.
        sides: stated_sides(...), used instead of the side a vertex is first seen on."""
        self.cl, self.gap, self.reach, self.n, self.searches = cl, float(gap), float(reach), 0, 0
        self.T, self.pid = np.asarray(tris, np.int32), np.asarray(piece, int)
        P = self.P = int(self.pid.max()) + 1
        S = np.eye(P, dtype=np.int32)
        for a, b in skip:
            S[a, b] = S[b, a] = 1
        self.gaps, self.near_gap = np.full((P, P), self.gap, np.float32), float(near)
        for a, b in held:
            self.gaps[a, b] = self.gaps[b, a] = near
        d = cl.dev
        self.tri, self.skip = wp.array(self.T, dtype=wp.vec3i, device=d), wp.array(S, dtype=int, device=d)
        self.pts = wp.clone(cl.x)
        self.mesh = wp.Mesh(self.pts, wp.array(self.T.ravel(), dtype=int, device=d))
        e = np.vstack([self.T[:, [0, 1]], self.T[:, [1, 2]], self.T[:, [2, 0]]])
        self.near = sparse.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(cl.n, cl.n)).tocsr()
        self.near = ((self.near + self.near.T) > 0).astype(float)
        # the first row beside a seam folds with it, and the side of a triangle one row away on the other sheet says nothing there
        self.root = cl.root.numpy()
        near = self.near.tocoo()
        sewn = np.bincount(self.root, minlength=cl.n)[self.root[near.col]] > 1
        self.beside = np.unique(near.row[sewn].astype(np.int64) * cl.n + self.root[near.col[sewn]])
        self.sides = np.zeros((P, P), int) if sides is None else np.asarray(sides)[:P, :P]
        self.room = 0
        self.keys, self.sgn = np.zeros(0, np.int64), np.zeros(0)  # sorted vertex * P + piece, and the side each was first seen on
        self.at = self.last = None
        self.sewn = False  # closed() sets it
        self.final = 0  # passes after the step's last body contact
        self.first = 0.04  # m, reach of the first search where contact runs from the first step (always), see begin()
        self.always = False  # True: also in the steps that run without cloth-cloth spacing (self_r = 0, the first third of sewing)

    def closed(self):
        """The seams are shut: from the next step on the first row beside them is in contact too."""
        if not self.sewn:
            self.sewn, self.at = True, None

    def begin(self):
        """Once per time step, before the iterations. Two bodies that close on each other each move at most m, so a pair farther apart
        than reach cannot be within gap until 2 m > reach - gap; the last step's own motion is added for the step to come.
        The first step has no earlier motion to go by, and it can be a jump: a garment that starts at its place on the body is pushed off the
        skin in one go (sleeve and side panel met from 30 mm apart, 2 Jan 2027). Their sides were then first read when they were already
        through each other, and kept. So the first search looks farther, while every sheet is still where the job put it."""
        X = self.cl.x.numpy()
        if self.at is not None:
            m = np.sqrt(((X - self.at) ** 2).sum(1).max()) + np.sqrt(((X - self.last) ** 2).sum(1).max())
        self.last = X.copy()
        if self.at is None or 2 * m > self.reach - self.gap:
            far = self.always and not self.searches
            self.at = self.last
            self.search(X, self.first if far else self.reach)

    def search(self, X, reach=None):
        c, d = self.cl, self.cl.dev
        wp.copy(self.pts, c.x)
        self.mesh.refit()
        while True:
            n = wp.zeros(1, dtype=int, device=d)
            if self.room:
                wp.launch(k_near, c.n, [c.x, self.tri, c.piece, c.root, self.skip, self.mesh.id, reach or self.reach, self.room, n, self.pv, self.pt], device=d)
                if int(n.numpy()[0]) <= self.room:
                    break
            self.room = max(4 * c.n, int(1.5 * int(n.numpy()[0])))
            self.pv, self.pt = wp.zeros(self.room, dtype=int, device=d), wp.zeros(self.room, dtype=int, device=d)
        self.n, self.searches = int(n.numpy()[0]), self.searches + 1
        v, f = self.pv.numpy()[:self.n], self.pt.numpy()[:self.n]
        o = np.lexsort((f, v))  # the order of a parallel search is arbitrary
        v, t = v[o], self.T[f[o]]
        row = np.isin(v[:, None].astype(np.int64) * self.cl.n + self.root[t], self.beside).any(1)
        if not self.sewn:
            v, t, row = v[~row], t[~row], row[~row]
        self.n = len(v)
        A = X[t[:, 0]]
        N = np.cross(X[t[:, 1]] - A, X[t[:, 2]] - A)
        h = ((X[v] - A) * N).sum(1) / np.maximum(np.linalg.norm(N, axis=1), 1e-20)
        key = v.astype(np.int64) * self.P + self.pid[t[:, 0]]
        by = np.lexsort((np.abs(h), key))
        keys, first = np.unique(key[by], return_index=True)
        now = np.where(h[by][first] >= 0, 1.0, -1.0)  # the side of the nearest triangle of that piece ...
        new = np.ones(len(keys), bool)
        if len(self.keys):
            k = np.minimum(np.searchsorted(self.keys, keys), len(self.keys) - 1)
            new = self.keys[k] != keys
            now = np.where(new, now, self.sgn[k])  # ... unless it is already known
        told = self.sides[self.pid[keys // self.P], keys % self.P]
        now, new = np.where(told != 0, told, now), new & (told == 0)
        now = self.vote(keys, now, new & ~np.isin(keys, key[row]))  # beside a seam the neighbours may well be on the other side
        self.keys, self.sgn = keys, now
        s = now[np.searchsorted(keys, key)]
        if self.n:
            self.v, self.t = wp.array(v, dtype=int, device=d), wp.array(t, dtype=wp.vec3i, device=d)
            self.s = wp.array(s.astype(np.float32), dtype=float, device=d)
            g = self.gaps[self.pid[v], self.pid[t[:, 0]]]
            self.g = wp.array(np.where(row, np.minimum(g, self.near_gap), g), dtype=float, device=d)

    def vote(self, keys, side, new):
        """A vertex seen for the first time takes the side most of its mesh neighbours are on, so one that is already poking through (pieces
        are laid out before contact starts) is brought back to the others instead of being held where it is."""
        v, p = keys // self.P, keys % self.P
        for _ in range(4):
            S = sparse.csr_matrix((side, (v, p)), shape=(self.cl.n, self.P))
            total = side + np.asarray((self.near @ S)[v, p]).ravel()
            out = np.where(new & (total * side < 0), -side, side)
            if (out == side).all():
                break
            side = out
        return side

    def project(self):
        if self.n:
            c = self.cl
            wp.launch(k_count, self.n, [c.x, self.v, self.t, self.s, self.g, c.cnt], device=c.dev)
            wp.launch(k_push, self.n, [c.x, c.w, self.v, self.t, self.s, self.g, c.cnt, totals(c)], device=c.dev)
            wp.launch(k_move, c.n, [c.x, totals(c), c.cnt], device=c.dev)
