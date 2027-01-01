"""XPBD cloth with sewing, body collision and particle self-collision, in NVIDIA Warp (CUDA, or CPU fallback).

Own implementation of the public XPBD method (Macklin, Mueller, Chentanez 2016) with Jacobi averaging.
"""
import numpy as np
import warp as wp

wp.config.quiet = True


@wp.kernel
def k_predict(x: wp.array(dtype=wp.vec3), v: wp.array(dtype=wp.vec3), w: wp.array(dtype=float),
              xp: wp.array(dtype=wp.vec3), g: wp.vec3, dt: float, damp: float):
    i = wp.tid()
    xp[i] = x[i]
    if w[i] > 0.0:
        v[i] = v[i] * damp + g * dt
        x[i] = x[i] + v[i] * dt


@wp.kernel
def k_dist(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), e: wp.array(dtype=wp.vec2i),
           rest: wp.array(dtype=float), scale: float, alpha: float, compress: float,
           dx: wp.array(dtype=wp.vec3), cnt: wp.array(dtype=float)):
    k = wp.tid()
    i = e[k][0]
    j = e[k][1]
    wi = w[i]
    wj = w[j]
    ws = wi + wj
    if ws == 0.0:
        return
    d = x[i] - x[j]
    L = wp.length(d)
    if L < 1.0e-9:
        return
    r = rest[k] * scale
    C = L - r
    if C < 0.0:
        C = C * compress  # leather resists stretch far more than it resists buckling
    lam = -C / (ws + alpha)
    n = d / L
    wp.atomic_add(dx, i, n * (lam * wi))
    wp.atomic_add(dx, j, -n * (lam * wj))
    wp.atomic_add(cnt, i, 1.0)
    wp.atomic_add(cnt, j, 1.0)


@wp.kernel
def k_dist_gs(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), e: wp.array(dtype=wp.vec2i),
              rest: wp.array(dtype=float), kind: wp.array(dtype=int), lam: wp.array(dtype=float), start: int,
              a_s: float, a_b: float, a_m: float, a_c: float, seam_scale: float, sc: wp.array(dtype=float)):
    k = wp.tid() + start
    i = e[k][0]
    j = e[k][1]
    wi = w[i]
    wj = w[j]
    ws = wi + wj
    if ws == 0.0:
        return
    d = x[i] - x[j]
    L = wp.length(d)
    if L < 1.0e-9:
        return
    c = kind[k]
    r = rest[k]
    alpha = a_s
    if c == 1:
        alpha = a_b * sc[k]  # per-piece bend stiffness (a collar stand, a stiffened panel)
    if c == 2:
        alpha = a_m
        r = r * seam_scale
    if c == 3:
        alpha = a_m
    C = L - r
    if c == 0 and C < 0.0:
        alpha = a_c * sc[k]  # leather buckles easily but barely stretches
    dl = (-C - alpha * lam[k]) / (ws + alpha)
    lam[k] = lam[k] + dl
    n = d / L
    x[i] = x[i] + n * (dl * wi)
    x[j] = x[j] - n * (dl * wj)


@wp.kernel
def k_seam(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), e: wp.array(dtype=wp.vec2i), rest: wp.array(dtype=float), scale: float,
           start: int):
    k = wp.tid() + start
    i = e[k][0]
    j = e[k][1]
    ws = w[i] + w[j]
    d = x[i] - x[j]
    L = wp.length(d)
    if ws == 0.0 or L < 1.0e-9:
        return
    c = L - rest[k] * scale
    if c > 0.0:
        d = d * (c / (L * ws))
        x[i] = x[i] - d * w[i]
        x[j] = x[j] + d * w[j]


@wp.kernel
def k_apply(x: wp.array(dtype=wp.vec3), dx: wp.array(dtype=wp.vec3), cnt: wp.array(dtype=float), relax: float):
    i = wp.tid()
    c = cnt[i]
    if c > 0.0:
        x[i] = x[i] + dx[i] * (relax / c)
    dx[i] = wp.vec3(0.0)
    cnt[i] = 0.0


@wp.kernel
def k_body_pair(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), partner: wp.array(dtype=int), mesh: wp.uint64,
                thick: float, db: wp.array(dtype=wp.vec3), hit: wp.array(dtype=int)):
    """Sewn particles collide as ONE point (the midpoint of the pair): both get the same push, so a seam lying in a
    body crease (armpit, nape) stays closed instead of being held open by two separate collision shells.
    Writes a displacement only (never x), so the two partners read consistent positions."""
    i = wp.tid()
    j = partner[i]
    db[i] = wp.vec3(0.0)
    if j < 0 or w[i] == 0.0:
        return
    p = 0.5 * (x[i] + x[j])
    q = wp.mesh_query_point_sign_normal(mesh, p, 0.25)
    if q.result:
        cp = wp.mesh_eval_position(mesh, q.face, q.u, q.v)
        d = p - cp
        dist = wp.length(d)
        n = wp.mesh_eval_face_normal(mesh, q.face)
        if dist > 1.0e-9:
            n = d / dist * q.sign
        pen = thick - dist * q.sign
        if pen > 0.0:
            db[i] = n * pen
            hit[i] = 1


@wp.kernel
def k_add(x: wp.array(dtype=wp.vec3), db: wp.array(dtype=wp.vec3)):
    i = wp.tid()
    x[i] = x[i] + db[i]


@wp.kernel
def k_body(x: wp.array(dtype=wp.vec3), xp: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), mesh: wp.uint64,
           thick: float, mu: float, hit: wp.array(dtype=int), partner: wp.array(dtype=int)):
    i = wp.tid()
    if w[i] == 0.0 or partner[i] >= 0:
        return
    p = x[i]
    q = wp.mesh_query_point_sign_normal(mesh, p, 0.25)
    if q.result:
        cp = wp.mesh_eval_position(mesh, q.face, q.u, q.v)
        d = p - cp
        dist = wp.length(d)
        n = wp.mesh_eval_face_normal(mesh, q.face)
        if dist > 1.0e-9:
            n = d / dist * q.sign
        pen = thick - dist * q.sign
        if pen > 0.0:
            p = p + n * pen
            # friction: remove part of the tangential motion this step
            mv = p - xp[i]
            tn = mv - n * wp.dot(mv, n)
            p = p - tn * mu
            x[i] = p
            hit[i] = 1


@wp.func
def near_body(p: wp.vec3, i: int, mesh: wp.uint64, thick: float, near_p: wp.array(dtype=wp.vec3), near_r: wp.array(dtype=float),
              near_f: wp.array(dtype=int), near_uv: wp.array(dtype=wp.vec2), pad: float, solid: int):
    """The push out of the body at p, as k_body finds it, without searching the body mesh when the answer is already known.
    near_r: p cannot touch the body while it stays within near_r of near_p, the place of this particle's last search (the
    distance to a surface changes by no more than the distance moved; set_body takes the body's own motion off near_r).
    near_f, near_uv: the body point found last time. The nearest point now is no farther than that one, so the search
    starts with that radius instead of 0.25 m. Both are bounds, not approximations: the contact found is the same.
    solid: the body is one closed surface, so a point found more than `thick` inside is checked again by casting rays. Warp's
    normal-based sign adds up the normals of every face within 1e-3 mean edges of the nearest distance; midway between an
    arm and the torso that mixes two opposite surfaces, and a point well OUTSIDE reads as inside and is thrown through the
    arm (seen on the coat: 33 mm in one iteration, 1 Jan 2027)."""
    if near_r[i] > 0.0 and wp.length(p - near_p[i]) < near_r[i]:
        return wp.vec4(0.0)
    far = 0.25
    if near_f[i] >= 0:
        far = wp.min(far, wp.length(p - wp.mesh_eval_position(mesh, near_f[i], near_uv[i][0], near_uv[i][1])) + pad)
    q = wp.mesh_query_point_sign_normal(mesh, p, far)
    near_p[i] = p
    if not q.result:
        near_f[i] = -1
        near_r[i] = 0.25 - thick - 1.0e-4
        return wp.vec4(0.0)
    near_f[i] = q.face
    near_uv[i] = wp.vec2(q.u, q.v)
    d = p - wp.mesh_eval_position(mesh, q.face, q.u, q.v)
    dist = wp.length(d)
    side = q.sign
    if solid == 1 and side < 0.0 and dist > thick:
        side = wp.mesh_query_point(mesh, p, dist + pad).sign
    near_r[i] = wp.where(side > 0.0, (dist - thick) * 0.999 - 1.0e-6, 0.0)
    pen = thick - dist * side
    if pen <= 0.0:
        return wp.vec4(0.0)
    n = wp.mesh_eval_face_normal(mesh, q.face)
    if dist > 1.0e-9:
        n = d / dist * side
    return wp.vec4(n[0], n[1], n[2], pen)


@wp.kernel
def k_body_pair_near(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), partner: wp.array(dtype=int), mesh: wp.uint64, thick: float,
                     db: wp.array(dtype=wp.vec3), hit: wp.array(dtype=int), near_p: wp.array(dtype=wp.vec3), near_r: wp.array(dtype=float),
                     near_f: wp.array(dtype=int), near_uv: wp.array(dtype=wp.vec2), pad: float, solid: int, start: int):
    """k_body_pair with near_body"""
    i = wp.tid() + start
    j = partner[i]
    db[i] = wp.vec3(0.0)
    if j < 0 or w[i] == 0.0:
        return
    c = near_body(0.5 * (x[i] + x[j]), i, mesh, thick, near_p, near_r, near_f, near_uv, pad, solid)
    if c[3] > 0.0:
        db[i] = wp.vec3(c[0], c[1], c[2]) * c[3]
        hit[i] = 1


@wp.kernel
def k_body_near(x: wp.array(dtype=wp.vec3), xp: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), mesh: wp.uint64, thick: float, mu: float,
                hit: wp.array(dtype=int), partner: wp.array(dtype=int), near_p: wp.array(dtype=wp.vec3), near_r: wp.array(dtype=float),
                near_f: wp.array(dtype=int), near_uv: wp.array(dtype=wp.vec2), pad: float, solid: int, start: int):
    """k_body with near_body"""
    i = wp.tid() + start
    if w[i] == 0.0 or partner[i] >= 0:
        return
    c = near_body(x[i], i, mesh, thick, near_p, near_r, near_f, near_uv, pad, solid)
    if c[3] > 0.0:
        n = wp.vec3(c[0], c[1], c[2])
        p = x[i] + n * c[3]
        mv = p - xp[i]  # friction: remove part of the tangential motion this step
        tn = mv - n * wp.dot(mv, n)
        x[i] = p - tn * mu
        hit[i] = 1


@wp.kernel
def k_near_shrink(near_r: wp.array(dtype=float), d: float):
    i = wp.tid()
    near_r[i] = near_r[i] - d


@wp.kernel
def k_body_find(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), mesh: wp.uint64, partner: wp.array(dtype=int),
                cp: wp.array(dtype=wp.vec3), cn: wp.array(dtype=wp.vec3)):
    """contact_once: the nearest body point and its outward normal for this step; k_body_plane then reuses them every iteration"""
    i = wp.tid()
    cn[i] = wp.vec3(0.0)
    if w[i] == 0.0 or partner[i] >= 0:
        return
    q = wp.mesh_query_point_sign_normal(mesh, x[i], 0.25)
    if q.result:
        c = wp.mesh_eval_position(mesh, q.face, q.u, q.v)
        d = x[i] - c
        dist = wp.length(d)
        n = wp.mesh_eval_face_normal(mesh, q.face)
        if dist > 1.0e-5:
            n = d / dist * q.sign
        cp[i] = c
        cn[i] = n


@wp.kernel
def k_body_plane(x: wp.array(dtype=wp.vec3), xp: wp.array(dtype=wp.vec3), cp: wp.array(dtype=wp.vec3), cn: wp.array(dtype=wp.vec3),
                 thick: float, mu: float, hit: wp.array(dtype=int)):
    i = wp.tid()
    n = cn[i]
    if wp.dot(n, n) < 0.5:
        return
    p = x[i]
    pen = thick - wp.dot(p - cp[i], n)
    if pen > 0.0:
        p = p + n * pen
        mv = p - xp[i]
        tn = mv - n * wp.dot(mv, n)
        x[i] = p - tn * mu
        hit[i] = 1


@wp.kernel
def k_self(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), grid: wp.uint64, uv: wp.array(dtype=wp.vec2),
           piece: wp.array(dtype=int), root: wp.array(dtype=int), r: float,
           dx: wp.array(dtype=wp.vec3), cnt: wp.array(dtype=float)):
    tid = wp.tid()
    i = wp.hash_grid_point_id(grid, tid)
    p = x[i]
    q = wp.hash_grid_query(grid, p, r)
    j = int(0)
    while wp.hash_grid_query_next(q, j):
        if j == i or root[j] == root[i]:
            continue
        if piece[j] == piece[i]:
            if wp.length(uv[i] - uv[j]) < 2.5 * r:
                continue
        d = p - x[j]
        L = wp.length(d)
        if L < r and L > 1.0e-9:
            wi = w[i]
            wj = w[j]
            if wi + wj > 0.0:
                corr = d / L * ((r - L) * wi / (wi + wj)) * 0.5
                wp.atomic_add(dx, i, corr)
                wp.atomic_add(cnt, i, 1.0)


@wp.kernel
def k_vel(x: wp.array(dtype=wp.vec3), xp: wp.array(dtype=wp.vec3), v: wp.array(dtype=wp.vec3), dt: float,
          vmax: float):
    i = wp.tid()
    vi = (x[i] - xp[i]) / dt
    s = wp.length(vi)
    if s > vmax:
        vi = vi * (vmax / s)
    v[i] = vi


@wp.kernel
def k_loop_sum(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), ring: wp.array(dtype=int), m: int, grad: wp.array(dtype=wp.vec3),
               total: wp.array(dtype=float)):
    k = wp.tid()
    p = x[ring[k]]
    a = p - x[ring[(k + m - 1) % m]]
    b = p - x[ring[(k + 1) % m]]
    g = wp.normalize(a) + wp.normalize(b)
    grad[k] = g
    wp.atomic_add(total, 0, wp.length(b))
    wp.atomic_add(total, 1, w[ring[k]] * wp.dot(g, g))


@wp.kernel
def k_loop_pull(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), who: wp.array(dtype=int), at: wp.array(dtype=int), ring: wp.array(dtype=int),
                grad: wp.array(dtype=wp.vec3), total: wp.array(dtype=float), rest: float):
    k = wp.tid()
    over = total[0] - rest
    if over > 0.0 and total[1] > 1.0e-9 and w[who[k]] > 0.0:
        x[who[k]] = x[who[k]] - grad[at[k]] * (over * w[ring[at[k]]] / total[1])


class Loop:
    """One constraint on the length of a closed ring of particles. Edge by edge, a ring that is evenly too long hardly shrinks (neighbouring edges
    cancel each other), so a waistband with a skirt hanging from it creeps longer; the gradient of the WHOLE length points inwards everywhere.
    Particles sewn to the ring move with it."""

    def __init__(self, cl, ring, rest):
        root = cl.root.numpy()
        who = np.nonzero(np.isin(root, root[ring]))[0]
        first = {int(r): i for i, r in reversed(list(enumerate(root[ring])))}
        W = lambda a: wp.array(np.asarray(a, np.int32), dtype=int, device=cl.dev)
        self.m, self.rest, self.start = len(ring), rest, float(np.linalg.norm(cl.x0[ring] - np.roll(cl.x0[ring], -1, 0), axis=1).sum())
        self.ring, self.who, self.at = W(ring), W(who), W([first[int(root[i])] for i in who])
        self.grad = wp.zeros(self.m, dtype=wp.vec3, device=cl.dev)
        self.total = wp.zeros(2, dtype=float, device=cl.dev)

    def project(self, cl, open_share):
        """open_share: 1 at the start of sewing (the ring may keep its starting length) to 0 when the seams are shut"""
        self.total.zero_()
        wp.launch(k_loop_sum, self.m, [cl.x, cl.w, self.ring, self.m, self.grad, self.total], device=cl.dev)
        wp.launch(k_loop_pull, len(self.who), [cl.x, cl.w, self.who, self.at, self.ring, self.grad, self.total, self.rest + open_share * max(0.0, self.start - self.rest)], device=cl.dev)


@wp.kernel
def k_seam_rest(rest: wp.array(dtype=float), kind: wp.array(dtype=int), seam_scale: float, out: wp.array(dtype=float)):
    """Rest lengths with the seams already scaled, so a recorded graph can keep seam_scale = 1 (see Cloth._run)."""
    k = wp.tid()
    out[k] = rest[k]
    if kind[k] == 2:
        out[k] = rest[k] * seam_scale


class Cloth:
    def __init__(self, X, uv, tris, piece_id, pairs, body_V, body_F, density=0.9, device=None, log=print, glue=None,
                 glue_gap=0.0045, stiff=None, bending="cross", G=None, keep_cross=False, graph=None):
        """X (n,3) start positions [m]; uv (n,2) rest pattern coords [m]; tris (m,3); pairs (k,2) seam vertex pairs.
        density kg/m^2 (1.3 mm steerhide ~ 0.9).
        bending: "cross" (default, unchanged: cross-spring distance constraints with step(bend_alpha=...); quartic in
        curvature and unable to hold a cantilever, see docs/benchmarks/fabric_calib.md section 3) or "quadratic": the
        linear hinge bending of Bergou et al. 2006 (fabric_calib.QuadraticBending) with flexural rigidity G [N*m] (scalar
        or per vertex), multiplied per hinge by the smallest `stiff` factor of its four vertices. With "quadratic" the
        cross springs are inert and step's bend_alpha is ignored unless keep_cross=True (they then keep running beside the
        quadratic constraint as before).
        graph: record the iterations of step() once and replay them (Warp graph capture) instead of launching every kernel
        from Python. Off unless asked for; also works on the CPU (used by the tests)."""
        self.dev = wp.get_device(device)
        self.graph = bool(graph)  # opt-in until tests/test_cloth_graph.py has passed on a GPU
        self._graphs, self._graph_key, self._seam_scale = {}, None, None
        self.log = log
        n = len(X)
        # masses from triangle areas
        A = 0.5 * np.abs(np.cross(np.c_[uv[tris[:, 1]] - uv[tris[:, 0]], np.zeros(len(tris))],
                                  np.c_[uv[tris[:, 2]] - uv[tris[:, 0]], np.zeros(len(tris))])[:, 2])
        m = np.zeros(n)
        for c in range(3):
            np.add.at(m, tris[:, c], A * density / 3)
        winv = np.where(m > 0, 1.0 / np.maximum(m, 1e-9), 0.0)
        # stretch edges + bending (cross) edges, rest lengths from the flat pattern
        E = np.sort(np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
        Eu, inv = np.unique(E, axis=0, return_inverse=True)
        tri_of_edge = {}
        opp = np.vstack([tris[:, 2], tris[:, 0], tris[:, 1]]).T.reshape(-1)  # opposite vertex per (tri, edge)
        opp = np.concatenate([tris[:, 2], tris[:, 0], tris[:, 1]])
        for k, e in enumerate(inv.reshape(-1)):
            tri_of_edge.setdefault(int(e), []).append(int(opp[k]))
        B = np.array([v for v in tri_of_edge.values() if len(v) == 2], int).reshape(-1, 2)
        rest_s = np.linalg.norm(uv[Eu[:, 0]] - uv[Eu[:, 1]], axis=1)
        rest_b = np.linalg.norm(uv[B[:, 0]] - uv[B[:, 1]], axis=1)
        # seams: union-find roots so sewn vertices skip each other in self-collision
        par = np.arange(n)

        def f(a):
            while par[a] != a:
                par[a] = par[par[a]]
                a = par[a]
            return a
        for a, b in pairs:
            ra, rb = f(a), f(b)
            if ra != rb:
                par[ra] = rb
        root = np.array([f(a) for a in range(n)])
        self.pairs = pairs
        seam0 = np.linalg.norm(X[pairs[:, 0]] - X[pairs[:, 1]], axis=1) if len(pairs) else np.zeros(0)
        self.n, self.nE, self.nB, self.nS = n, len(Eu), len(B), len(pairs)
        W = lambda a, dt: wp.array(a, dtype=dt, device=self.dev)
        self.x0 = np.asarray(X, float).copy()
        self.x = W(X.astype(np.float32), wp.vec3)
        self.xp = W(X.astype(np.float32), wp.vec3)
        self.v = wp.zeros(n, dtype=wp.vec3, device=self.dev)
        self.w = W(winv.astype(np.float32), float)
        self.E = W(Eu.astype(np.int32), wp.vec2i)
        self.rs = W(rest_s.astype(np.float32), float)
        self.B = W(B.astype(np.int32), wp.vec2i)
        self.rb = W(rest_b.astype(np.float32), float)
        self.S = W(pairs.astype(np.int32), wp.vec2i)
        self.r0 = W(seam0.astype(np.float32), float)
        self.uv = W(uv.astype(np.float32), wp.vec2)
        self.piece = W(piece_id.astype(np.int32), int)
        self.root = W(root.astype(np.int32), int)
        self.dx = wp.zeros(n, dtype=wp.vec3, device=self.dev)
        partner = np.full(n, -1, np.int32)  # first seam partner of each sewn particle (mutual only)
        for a, b in pairs:
            if partner[a] < 0 and partner[b] < 0 and a != b:
                partner[a], partner[b] = b, a
        self.partner = W(partner, int)
        self.db = wp.zeros(n, dtype=wp.vec3, device=self.dev)
        self.noparts = W(np.full(n, -1, np.int32), int)
        self.cnt = wp.zeros(n, dtype=float, device=self.dev)
        self.hit = wp.zeros(n, dtype=int, device=self.dev)
        self.bV = W(body_V.astype(np.float32), wp.vec3)
        self.bF = W(body_F.reshape(-1).astype(np.int32), int)
        self.mesh = wp.Mesh(points=self.bV, indices=self.bF)
        # what each particle's last body search found (near_body); body_cache = False searches afresh every time
        self.body_cache, self._pool, self._bV = True, None, body_V.astype(np.float32)
        self.near_p = wp.zeros(n, dtype=wp.vec3, device=self.dev)
        self.near_r = wp.zeros(n, dtype=float, device=self.dev)
        self.near_f = W(np.full(n, -1, np.int32), int)
        self.near_uv = wp.zeros(n, dtype=wp.vec2, device=self.dev)
        Ft = np.asarray(body_F).reshape(-1, 3)
        edge = np.mean([np.linalg.norm(body_V[Ft[:, k]] - body_V[Ft[:, k - 1]], axis=1).mean() for k in range(3)])
        self.near_pad = max(1e-4, 4e-3 * float(edge))  # Warp's search treats faces within 1e-3 mean edges as equally near
        self.body_solid = int(_one_closed_surface(Ft))
        self.grid = wp.HashGrid(64, 64, 64, device=self.dev)
        self.rest_s, self.tris, self.uv_np = rest_s, tris, uv
        # one constraint list (stretch 0, bend 1, seam 2), greedy-coloured so each colour runs in parallel as true
        # Gauss-Seidel (no two constraints in a colour share a particle)
        # glue (stitched-on patches, under-layers): held at one layer's gap, so the two hides don't fight collision
        glue = np.zeros((0, 2), int) if glue is None or len(glue) == 0 else np.asarray(glue, int)
        C = np.vstack([Eu, B, pairs.reshape(-1, 2), glue]).astype(np.int64)
        kind = np.r_[np.zeros(len(Eu)), np.ones(len(B)), np.full(len(pairs), 2), np.full(len(glue), 3)].astype(np.int32)
        rest = np.r_[rest_s, rest_b, seam0, np.full(len(glue), glue_gap)].astype(np.float32)
        # per-piece stiffness factor (1 = the cloth's own): compliance scale 1/factor on bend + compression
        sp = np.ones(n) if stiff is None else np.asarray(stiff, float)
        fe = np.minimum(sp[Eu[:, 0]], sp[Eu[:, 1]])
        fb = np.minimum(sp[B[:, 0]], sp[B[:, 1]]) if len(B) else np.zeros(0)
        scale = np.r_[1.0 / fe, 1.0 / fb, np.ones(len(pairs)), np.ones(len(glue))].astype(np.float32)
        col = _greedy_colour(C, n)
        order = np.lexsort((kind, col))
        C, kind, rest, col, scale = C[order], kind[order], rest[order], col[order], scale[order]
        self.colour_ranges = []
        for c in range(col.max() + 1):
            idx = np.nonzero(col == c)[0]
            self.colour_ranges.append((int(idx[0]), int(len(idx))))
        self.Cc = W(C.astype(np.int32), wp.vec2i)
        self.Ck = W(kind, int)
        self.Cr = W(rest, float)
        self.Cs = W(scale, float)
        self.Crs = wp.clone(self.Cr)  # Cr with the seams scaled, read by recorded graphs only
        self.lam = wp.zeros(len(C), dtype=float, device=self.dev)
        self.loops = []
        self.bending, self.qbend, self.keep_cross = bending, None, keep_cross
        if bending == "quadratic":
            from .fabric_calib import QuadraticBending, hinges
            if G is None:
                raise ValueError("bending='quadratic' needs the flexural rigidity G [N*m]")
            Gv = np.broadcast_to(np.asarray(G, float), (n,)) * sp
            Gh = Gv[hinges(tris)].min(axis=1)
            self.qbend = QuadraticBending(self, uv, tris, Gh)
        elif bending != "cross":
            raise ValueError(f"unknown bending model {bending!r}")
        self.native = None  # native_cpu.Native, made at the first step; False = use the Warp kernels
        log("colouring", colours=len(self.colour_ranges), constraints=len(C))
        log("cloth", particles=n, stretch=len(Eu), bend=len(B), seams=len(pairs), mass_kg=round(float(m.sum()), 3),
            device=str(self.dev))

    def pin(self, idx):
        """Make particles kinematic (inverse mass 0): a cinched belt or waistband that holds the garment up."""
        w = self.w.numpy()
        w[np.asarray(idx, int)] = 0.0
        self.w = wp.array(w.astype(np.float32), dtype=float, device=self.dev)
        v = self.v.numpy()
        v[np.asarray(idx, int)] = 0.0
        self.v = wp.array(v.astype(np.float32), dtype=wp.vec3, device=self.dev)

    def set_body(self, V):
        V = V.astype(np.float32)
        moved = float(np.sqrt(((V.astype(float) - self._bV) ** 2).sum(1).max())) if len(V) else 0.0
        self._bV = V
        self.bV.assign(V)
        self.mesh.refit()
        wp.launch(k_near_shrink, self.n, [self.near_r, moved * 1.0001 + 1e-7], device=self.dev)

    def step(self, dt, iters=20, seam_scale=0.0, seam_alpha=1e-9, g=-9.81, damp=0.99, stretch_alpha=1e-8,
             bend_alpha=5e-5, compress_alpha=2e-6, self_r=0.004, thick=0.004, mu=0.4, self_every=4, pair_collide=True, contact_once=False, seam_last=False):
        """compliances (m/N style XPBD alphas, divided by dt^2 inside). Leather: stiff stretch, soft compression.
        contact_once: find each particle's nearest body point once a step and hold it as a plane through the iterations (the mesh search is
        four fifths of the CPU time); the default searches again in every iteration.
        seam_last: pull the seams shut once more after bending in each iteration, so stiff leather does not hold them open."""
        n = self.n
        wp.launch(k_predict, n, [self.x, self.v, self.w, self.xp, wp.vec3(0, 0, g), dt, damp], device=self.dev)
        a_s = stretch_alpha / dt ** 2
        a_b = bend_alpha / dt ** 2 if (self.qbend is None or self.keep_cross) else 1e30  # quadratic: cross springs inert
        a_m = seam_alpha / dt ** 2
        a_c = compress_alpha / dt ** 2
        self.lam.zero_()
        if self.qbend is not None:
            self.qbend.reset(dt)
        sb = getattr(self, "sbend", None)
        if sb is not None:
            sb.reset(dt)
        if self.native is None:
            from . import native_cpu
            self.native = (not self.graph and native_cpu.make(self)) or False
        nat = self.native
        if nat:
            nat.begin_step(a_s, a_b, a_m, a_c, seam_scale)
        rest, sc = self.Cr, seam_scale
        if self.graph:  # scalars are frozen into a graph: the one that changes every step goes through an array instead
            if seam_scale != self._seam_scale:
                wp.launch(k_seam_rest, len(self.Cr), [self.Cr, self.Ck, seam_scale, self.Crs], device=self.dev)
                self._seam_scale = seam_scale
            rest, sc = self.Crs, 1.0

        first = [1]
        if self.graph and (self.loops or seam_last or contact_once):
            raise ValueError("graph=true cannot record stay tape, seam_last or contact_once")

        def solve():
            if nat:
                nat.constraints()
            else:
                for start, cnt in self.colour_ranges:
                    wp.launch(k_dist_gs, cnt, [self.x, self.w, self.Cc, rest, self.Ck, self.lam, start, a_s, a_b, a_m,
                                               a_c, sc, self.Cs], device=self.dev)
                if self.qbend is not None:
                    self.qbend.project()
            if sb is not None:
                sb.project()
            for loop in self.loops:
                loop.project(self, seam_scale)
            if seam_last:
                if getattr(self, "slast", None) is None:
                    self._seams_last()
                for start, cnt in self.slast[2]:
                    wp.launch(k_seam, cnt, [self.x, self.w, self.slast[0], self.slast[1], seam_scale, start], device=self.dev)

        def self_collide():
            if nat:
                nat.self_collide(self_r)
                return
            wp.launch(k_self, n, [self.x, self.w, self.grid.id, self.uv, self.piece, self.root, self_r, self.dx,
                                  self.cnt], device=self.dev)
            wp.launch(k_apply, n, [self.x, self.dx, self.cnt, 1.0], device=self.dev)

        def body(mu_it):
            free = self.partner if pair_collide else self.noparts
            if contact_once:
                if first:
                    first.clear()
                    if getattr(self, "cp", None) is None:
                        self.cp, self.cn = (wp.zeros(n, dtype=wp.vec3, device=self.dev) for _ in range(2))
                    wp.launch(k_body_find, n, [self.x, self.w, self.mesh.id, free, self.cp, self.cn], device=self.dev)
                if pair_collide:
                    wp.launch(k_body_pair, n, [self.x, self.w, self.partner, self.mesh.id, thick, self.db, self.hit], device=self.dev)
                    wp.launch(k_add, n, [self.x, self.db], device=self.dev)
                wp.launch(k_body_plane, n, [self.x, self.xp, self.cp, self.cn, thick, mu_it, self.hit], device=self.dev)
                return
            if self.body_cache:
                near = [self.near_p, self.near_r, self.near_f, self.near_uv, self.near_pad, self.body_solid]
                if pair_collide:
                    self._split(k_body_pair_near, [self.x, self.w, self.partner, self.mesh.id, thick, self.db, self.hit] + near)
                    wp.launch(k_add, n, [self.x, self.db], device=self.dev)
                self._split(k_body_near, [self.x, self.xp, self.w, self.mesh.id, thick, mu_it, self.hit, free] + near)
                return
            if pair_collide:
                wp.launch(k_body_pair, n, [self.x, self.w, self.partner, self.mesh.id, thick, self.db, self.hit], device=self.dev)
                wp.launch(k_add, n, [self.x, self.db], device=self.dev)
            wp.launch(k_body, n, [self.x, self.xp, self.w, self.mesh.id, thick, mu_it, self.hit, free], device=self.dev)

        # after self collision: patches held at their exact pattern point (patch_glue.py), then the stated layer order
        # (layer_order.py, layer_contact.py)
        hooks = [h for h in (getattr(self, "patch", None), getattr(self, "order", None)) if h is not None]
        ops = {"solve": solve, "self": self_collide, "body": lambda: body(0.0), "last": lambda: body(mu)}
        frozen = (a_s, a_b, a_m, a_c, self_r, thick, mu, pair_collide)
        seg = []
        for it in range(iters):
            seg.append("solve")
            if self_r > 0 and it % self_every == 0:
                self._run(seg, ops, frozen)
                if not nat:
                    self.grid.build(self.x, self_r)
                seg = ["self"]
            if hooks:  # never recorded: layer_contact finds its pairs again on the host every so often
                self._run(seg, ops, frozen)
                for h in hooks:
                    h.project()
                seg = []
            seg.append("last" if it == iters - 1 else "body")
        self._run(seg, ops, frozen)
        wp.launch(k_vel, n, [self.x, self.xp, self.v, dt, 3.0], device=self.dev)

    def _split(self, kernel, args):
        """One launch over all particles; on the CPU, where Warp runs a launch on one thread, in equal slices side by side.
        Only for kernels that write nothing but their own particle, so the slices cannot affect each other."""
        k = self.native.threads if self.native else 1
        if k < 2 or self.graph:
            wp.launch(kernel, self.n, args + [0], device=self.dev)
            return
        if self._pool is None:
            from concurrent.futures import ThreadPoolExecutor
            self._pool = ThreadPoolExecutor(k - 1)
            wp.launch(kernel, 0, args + [0], device=self.dev)
        cut = np.linspace(0, self.n, k + 1).astype(int)
        job = [self._pool.submit(wp.launch, kernel, int(b - a), args + [int(a)], device=self.dev) for a, b in zip(cut[1:-1], cut[2:])]
        wp.launch(kernel, int(cut[1]), args + [0], device=self.dev)
        for j in job:
            j.result()

    def _run(self, seg, ops, frozen):
        """Issue the kernel launches named in `seg`, or replay them as one graph.

        What a graph freezes: every scalar argument (`frozen`) and every array address. So the graphs are keyed by the
        scalars and dropped when an array is replaced (pin()) or a seam bending is added. Values written into the same
        arrays (body vertices and mesh.refit, seam rest lengths, bending compliance) are read afresh at each replay.
        HashGrid.build stays outside on purpose: Warp copies the grid descriptor from one static host variable shared by
        all grids, and a recorded copy would read whatever grid was built last. Gravity, damping and dt's predict/velocity
        launches are outside too. A segment is issued normally the first time (this also loads its kernels) and recorded
        the second time, so one-off settings cost no recording."""
        if not seg:
            return
        if self.graph:
            arrays = (self.x.ptr, self.xp.ptr, self.w.ptr, id(self.qbend), id(getattr(self, "sbend", None)))
            if arrays != self._graph_key or len(self._graphs) > 32:
                self._graphs, self._graph_key = {}, arrays
            key = (tuple(seg), frozen)
            if key in self._graphs:
                if self._graphs[key] is None:
                    with wp.ScopedCapture(device=self.dev) as cap:
                        for p in seg:
                            ops[p]()
                    self._graphs[key] = cap.graph
                wp.capture_launch(self._graphs[key])
                return
            self._graphs[key] = None
        for p in seg:
            ops[p]()

    def _seams_last(self):
        P = np.asarray(self.pairs, np.int64).reshape(-1, 2)
        P = P[P[:, 0] != P[:, 1]]
        r0 = np.linalg.norm(self.x0[P[:, 0]] - self.x0[P[:, 1]], axis=1)
        col = _greedy_colour(P, self.n)
        o = np.argsort(col, kind="stable")
        P, r0, col = P[o], r0[o], col[o]
        R = [(int(np.nonzero(col == c)[0][0]), int((col == c).sum())) for c in range(col.max() + 1)] if len(P) else []
        self.slast = (wp.array(P.astype(np.int32), dtype=wp.vec2i, device=self.dev), wp.array(r0.astype(np.float32), dtype=float, device=self.dev), R)

    def stay(self, ring, rest):
        """stay tape round a closed ring of particles (in order): the ring's whole length may not exceed `rest` [m]"""
        self.loops.append(Loop(self, np.asarray(ring, int), float(rest)))

    def positions(self):
        return self.x.numpy().astype(np.float64)

    def _signed(self, x, n):
        d = wp.zeros(n, dtype=float, device=self.dev)
        wp.launch(k_depth, n, [x, self.mesh.id, d], device=self.dev)
        return d.numpy()

    def depth(self, P):
        """Depth (m) of any points inside the body the cloth collides with, 0 outside."""
        P = np.asarray(P, np.float32)
        return np.maximum(-self._signed(wp.array(P, dtype=wp.vec3, device=self.dev), len(P)), 0.0)

    def metrics(self, body_V=None, body_F=None):
        X = self.positions()
        E = self.E.numpy()
        L = np.linalg.norm(X[E[:, 0]] - X[E[:, 1]], axis=1)
        ok = self.rest_s > 0.002  # sliver edges (< 2 mm rest, e.g. at cut corners) make the ratio meaningless
        strain = (L / np.maximum(self.rest_s, 1e-9) - 1)[ok] if ok.any() else np.zeros(1)
        S = self.pairs
        gap = np.linalg.norm(X[S[:, 0]] - X[S[:, 1]], axis=1) if len(S) else np.zeros(1)
        out = dict(stretch_p95=float(np.percentile(strain, 95)), stretch_max=float(strain.max()),
                   seam_gap_max_mm=float(gap.max() * 1000), seam_gap_p95_mm=float(np.percentile(gap, 95) * 1000))
        # penetration into the body
        dd = self._signed(self.x, self.n)
        out["penetrating_pct"] = float((dd < -0.0005).mean() * 100)
        out["penetration_max_mm"] = float(max(0.0, -dd.min()) * 1000)
        return out


def _one_closed_surface(F):
    """Every edge shared by exactly two faces and all of it connected (no props or garments added to the body)."""
    import scipy.sparse as sp
    import scipy.sparse.csgraph  # noqa: F401
    E = np.sort(np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    if not len(E) or (np.unique(E, axis=0, return_counts=True)[1] != 2).any():
        return False
    used = np.unique(F)
    n = int(F.max()) + 1
    lab = sp.csgraph.connected_components(sp.coo_matrix((np.ones(len(E)), (E[:, 0], E[:, 1])), shape=(n, n)), directed=False)[1]
    return len(np.unique(lab[used])) == 1


def _greedy_colour(C, n):
    """Greedy edge colouring: constraints sharing a particle get different colours."""
    col = np.full(len(C), -1, np.int32)
    used = [set() for _ in range(n)]
    deg = np.bincount(C.reshape(-1), minlength=n)
    order = np.argsort(-(deg[C[:, 0]] + deg[C[:, 1]]), kind="stable")
    for k in order:
        i, j = C[k]
        u = used[i] | used[j]
        c = 0
        while c in u:
            c += 1
        col[k] = c
        used[i].add(c)
        used[j].add(c)
    return col


@wp.kernel
def k_depth(x: wp.array(dtype=wp.vec3), mesh: wp.uint64, out: wp.array(dtype=float)):
    i = wp.tid()
    q = wp.mesh_query_point_sign_normal(mesh, x[i], 0.5)
    if q.result:
        cp = wp.mesh_eval_position(mesh, q.face, q.u, q.v)
        out[i] = wp.length(x[i] - cp) * q.sign
    else:
        out[i] = 1.0
