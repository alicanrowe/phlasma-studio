"""The clamped stack of a mold as one contact problem: cap, core, base, bench and strongback under the rod preload, before and during the pour.
Called by mold_fea when the job has "load_path". Simulation only, nothing built.

mold_fea.py solves one piece under the wet pressure. The rods load a different thing: everything between the top bridge and the strongback, in series. A base that stands
on air under the core's feet passes every single-piece check and breaks when the nuts are turned.

Model    every part is its own body of 8-node bricks with incompatible modes on its own grid, which starts on the part's own underside, with its own E. A brick that the surface
         cuts keeps the stiffness of its solid part only (finite cell method), so skins that run across the grid keep their thickness.
         Parts touch through springs at points sampled on the facing surfaces (mold_gates.contacts): a spring only pushes, it starts at the gap measured there, and it rubs
         with at most `mu` (0.2) times its push (Coulomb). Around a bolt (`tie_mm`) the two flanges are tied. Active set until the contact pattern stops changing.
Load     "push": forces on named faces (the bridge on the cap, the rod plates on the strongback), plus rho g (fill - z) on the wet faces of the parts in the stack.
         The rod loads balance each other; what is left (the weight of the pour) goes to soft springs at the bench feet.
Stress   von Mises, per brick the worst of its four layers along each axis, so bending of a skin is read near its surface. `max_MPa` is the largest brick; `stress_MPa` is the
         largest mean over a brick and the bricks that share a face with it (one brick at a re-entrant corner has no mesh-independent stress).
job:  "load_path": {"source": regex of the part the bridge pushes on, "sink": regex of the part the rods pull on, "bodies": {regex: {"E_MPa", "res", "nu"?, "allow_MPa"}},
      "push": [{"part": regex, "box": [[x0,y0,z0],[x1,y1,z1]], "force": [fx,fy,fz]}], "feet": {"part": regex, "boxes": [...], "k_n_mm": 1000},
      "cases": {name: {"push": factor, "pour": true|false, "warp"?: [{"a", "b", "mm", "r_mm"}: a bowed face, mm of air on the z axis, none at r_mm],
      "shut"?: [{"a", "b", "mm"}: bolts that draw a gap of mm shut and then carry]}}, "zoom"?: [{"parts": regex, "res": [0.6], "keep"?: regex}], "bolts_csv"?: schedule (columns x_mm y_mm z_mm use), "max_mm"?: largest settlement of the source,
      "spans": [{"part": regex, "why": text}]}        (spans: see mold_gates.air_gaps)"""
import csv
import json
import os
import re

import numpy as np

from .mold import PETG_E_MPA, load_parts
from .mold_fea import G, NU, _look
from . import mold_gates as MG


SUB = 4                 # a brick is integrated over SUB^3 sub-cells that are in or out of the solid


class Body:
    """one part on a regular grid; a brick that the surface cuts keeps the stiffness of its solid sub-cells only (finite cell method: Parvizian, Duester & Rank 2007, Comput. Mech. 41),
    so a curved 6 mm skin on a 6 mm grid is neither a broken staircase nor too thick. Nodes are numbered from `first` in the global system"""

    def __init__(self, name, mesh, h, E, nu):
        from .assemble import _voxel as vx
        from scipy import ndimage
        self.name, self.h, self.mesh, self.E = name, float(h), mesh, float(E)
        n = np.ceil(mesh.extents / h - 1e-6).astype(int) + 2
        lo = mesh.bounds[0] - h
        lo[:2] -= ((n - 2) * h - mesh.extents)[:2] / 2                       # centred in x and y; the underside sits on a grid plane in z
        g = vx.Grid(lo, lo + n * h, self.h / SUB, pad=0.0)
        g.n = n * SUB
        self.lo = lo
        fine = np.transpose(vx.rasterize(mesh, g)[0], (2, 1, 0))
        sub = fine.reshape(n[0], SUB, n[1], SUB, n[2], SUB).transpose(0, 2, 4, 1, 3, 5).reshape(*n, SUB ** 3)
        self.frac = sub.mean(-1)
        self.occ = self.frac > 0.02                                         # a brick with less than one sub-cell in fifty carries nothing
        lab, k = ndimage.label(self.occ, ndimage.generate_binary_structure(3, 3))
        if k > 1:
            sz = np.bincount(lab.ravel(), self.frac.ravel())
            sz[0] = 0
            self.occ = lab == sz.argmax()
        self.N = np.array(self.occ.shape) + 1
        self.el = np.argwhere(self.occ)
        if not len(self.el):
            raise ValueError(f"{name}: no voxel, refine res")
        conn = np.stack([self._id(self.el + (a, b, c)) for c in (0, 1) for b in (0, 1) for a in (0, 1)], 1)
        self.used, inv = np.unique(conn, return_inverse=True)
        self.conn = inv.reshape(conn.shape)
        self.X = np.stack(np.unravel_index(self.used, self.N), 1) * self.h + self.lo
        self.sub = sub[tuple(self.el.T)]                                    # [bricks, SUB^3]
        self.cells = _cells(nu, self.h)                                     # unit modulus: (B [SUB^3, 6, 33], k [SUB^3, 33, 33], C)
        full = self.sub.all(1)
        B_, kk, C = self.cells
        self.Ke = np.empty((len(self.el), 24, 24))
        self.back = np.empty((len(self.el), 9, 24))
        whole, back = _condense(kk.sum(0)[None])
        self.Ke[full], self.back[full] = whole[0] * self.E, back[0]
        for i in np.array_split(np.flatnonzero(~full), max(1, (~full).sum() // 20000)):
            if len(i):
                K, bk = _condense((self.sub[i].astype(float) @ kk.reshape(SUB ** 3, -1)).reshape(len(i), 33, 33))
                self.Ke[i], self.back[i] = K * self.E, bk
        self.near = ndimage.distance_transform_edt(~(self.occ & (self.frac > 0.3)) if (self.occ & (self.frac > 0.3)).any() else ~self.occ, return_distances=False, return_indices=True)
        self.slot = np.full(self.occ.shape, -1)
        self.slot[tuple(self.el.T)] = np.arange(len(self.el))
        self.first = 0

    def _id(self, i):
        return (i[:, 0] * self.N[1] + i[:, 1]) * self.N[2] + i[:, 2]

    def weights(self, P, n):
        """(node numbers [m, 8], weights [m, 8]) of points on the surface, n pointing out: the brick at the point (or the nearest one that is a third full), its shape
        functions carried on to the point itself, so that a rigid motion of two touching parts strains no spring"""
        q = np.clip(np.floor((P - n * self.h / (2 * SUB) - self.lo) / self.h).astype(int), 0, np.array(self.occ.shape) - 1)
        q = self.near[:, q[:, 0], q[:, 1], q[:, 2]].T
        t = np.clip((P - self.lo) / self.h - q, -1.0, 2.0)
        w = np.stack([(t[:, 0] if a else 1 - t[:, 0]) * (t[:, 1] if b else 1 - t[:, 1]) * (t[:, 2] if c else 1 - t[:, 2]) for c in (0, 1) for b in (0, 1) for a in (0, 1)], 1)
        return self.conn[self.slot[tuple(q.T)]] + self.first, w

    def stress(self, U, measure=None):
        """von Mises (or another `measure` of the stress tensor) [bricks]: per brick the worst of its SUB layers along each axis (mean stress tensor of the solid sub-cells of a layer, the two outer layers carried on to the
        face of the brick), which reads the bending of a skin at its surface"""
        measure = measure or von_mises
        B_, _, C = self.cells
        D = np.array([self.E * C @ b for b in B_])                          # [SUB^3, 6, 33]
        idx = np.stack(np.unravel_index(np.arange(SUB ** 3), (SUB,) * 3), 1)
        worst = np.zeros(len(self.el))
        for i in np.array_split(np.arange(len(self.el)), max(1, len(self.el) // 20000)):
            ue = U[self.conn[i] + self.first].reshape(len(i), 24)
            u = np.hstack([ue, np.einsum("nij,nj->ni", self.back[i], ue)])
            sg = np.einsum("kij,nj->nki", D, u, optimize=True) * self.sub[i][:, :, None]
            for a in range(3):
                n = np.stack([self.sub[i][:, idx[:, a] == s].sum(1) for s in range(SUB)], 1)
                T = np.stack([sg[:, idx[:, a] == s].sum(1) for s in range(SUB)], 1) / np.maximum(n, 1)[:, :, None]
                ok = n >= SUB * SUB // 2
                v = np.where(ok, measure(T), 0.0)
                for s, q in ((0, 1), (SUB - 1, SUB - 2)):
                    v[:, s] = np.where(ok[:, s] & ok[:, q], measure(1.5 * T[:, s] - 0.5 * T[:, q]), v[:, s])
                worst[i] = np.maximum(worst[i], v.max(1))
        return worst


_CELLS = {}


def _cells(nu, h):
    """strain matrices at the centres of the sub-cells (8 shape functions + Wilson's 3 bending modes), stiffness of each sub-cell, elasticity for E = 1"""
    if (nu, h) in _CELLS:
        return _CELLS[nu, h]
    C = np.zeros((6, 6))
    lam, mu = nu / ((1 + nu) * (1 - 2 * nu)), 1 / (2 * (1 + nu))
    C[:3, :3] = lam
    C[np.arange(3), np.arange(3)] += 2 * mu
    C[np.arange(3, 6), np.arange(3, 6)] = mu
    s = np.array([[x, y, z] for z in (-1, 1) for y in (-1, 1) for x in (-1, 1)], float)

    def bmat(g):
        B = np.zeros((6, 3 * len(g)))
        for i, (a, b, c) in enumerate(g):
            B[:, 3 * i:3 * i + 3] = [[a, 0, 0], [0, b, 0], [0, 0, c], [b, a, 0], [0, c, b], [c, 0, a]]
        return B

    def full(x):
        g = np.array([[q[0] * (1 + q[1] * x[1]) * (1 + q[2] * x[2]), q[1] * (1 + q[0] * x[0]) * (1 + q[2] * x[2]), q[2] * (1 + q[0] * x[0]) * (1 + q[1] * x[1])] for q in s]) / 8 * 2 / h
        return np.hstack([bmat(g), bmat(np.diag([-2 * x[0], -2 * x[1], -2 * x[2]]) * 2 / h)])
    d = 2.0 / SUB
    mid = -1 + d * (np.arange(SUB) + 0.5)
    gp = d / 2 / np.sqrt(3)
    B, K = [], []
    for x in ([a, b, c] for a in mid for b in mid for c in mid):
        B.append(full(x))
        K.append(sum((lambda Q: Q.T @ C @ Q)(full([x[0] + i * gp, x[1] + j * gp, x[2] + k * gp])) for i in (-1, 1) for j in (-1, 1) for k in (-1, 1)) * (h / SUB) ** 3 / 8)
    _CELLS[nu, h] = np.array(B), np.array(K), C
    return _CELLS[nu, h]


def _condense(K):
    """[n, 33, 33] -> ([n, 24, 24], [n, 9, 24]): the bending modes follow the nodes. A sliver in a brick leaves some modes without stiffness: a hundredth is added to hold them (with that a 6.35 mm strip at any
    angle on a 4.5 to 6.35 mm grid bends 0.8 to 1.35 times the beam value: tests/test_mold_fea_stack.py)"""
    Kaa = K[:, 24:, 24:] + 1e-2 * np.trace(K[:, 24:, 24:], axis1=1, axis2=2)[:, None, None] * np.eye(9)
    back = -np.linalg.solve(Kaa, K[:, 24:, :24])
    out = K[:, :24, :24] + K[:, :24, 24:] @ back
    return (out + out.transpose(0, 2, 1)) / 2, back


def von_mises(s):
    return np.sqrt(0.5 * ((s[..., 0] - s[..., 1]) ** 2 + (s[..., 1] - s[..., 2]) ** 2 + (s[..., 2] - s[..., 0]) ** 2) + 3 * (s[..., 3:] ** 2).sum(-1))


class Springs:
    """contact and tie points between bodies, as rows of a sparse matrix"""

    def __init__(self, B, cons, bolts, tie_mm, stiff, friction):
        from scipy.sparse import csr_matrix
        rows = {"n": [], "t": []}
        self.pair, self.k, self.gap, self.tied, self.P, self.N, ia, wa, ib, wb = [], [], [], [], [], [], [], [], [], []
        for c in cons:
            if c["a"] not in B or c["b"] not in B:
                continue
            a, b = B[c["a"]], B[c["b"]]
            P, N, g = c["P"], c["N"], c["gap"]
            i, w = a.weights(P, N)
            ia.append(i), wa.append(w)
            i, w = b.weights(P + N * g[:, None], -N)
            ib.append(i), wb.append(w)
            tie = np.zeros(len(P), bool)
            for x, ax in bolts:
                d = P - x
                t = d @ ax
                tie |= (np.abs(t) < 3.0) & (np.linalg.norm(d - np.outer(t, ax), axis=1) < tie_mm)
            self.pair += [(c["a"], c["b"])] * len(P)
            self.k.append(np.full(len(P), stiff * c["dA"] * min(a.E / a.h, b.E / b.h)))
            self.gap.append(np.where(np.abs(g) < 0.06, 0.0, g))               # under 0.06 mm is the noise of a 32-bit STL: nominal contact
            self.tied.append(tie)
            self.P.append(P), self.N.append(N)
        cat = lambda v: np.concatenate(v)
        self.pull = np.zeros(len(self.k[0]) if len(self.k) == 1 else sum(map(len, self.k)))        # mm a tied point is drawn shut by its bolt: see "shut"
        self.raw = cat([c["gap"] for c in cons if c["a"] in B and c["b"] in B])
        self.k, self.gap, self.tied, self.P, self.N = map(cat, (self.k, self.gap, self.tied, self.P, self.N))
        ia, wa, ib, wb = map(cat, (ia, wa, ib, wb))
        n = len(self.k)
        nn = max(b.first + len(b.X) for b in B.values())
        r = np.repeat(np.arange(n), 16)
        col = np.hstack([ia, ib]).ravel()
        val = np.hstack([-wa, wb])
        self.D = [csr_matrix(((val).ravel(), (r, 3 * col + d)), shape=(n, 3 * nn)) for d in range(3)]       # opening along x, y, z
        from scipy.sparse import diags
        self.Bn = sum(diags(self.N[:, d]) @ self.D[d] for d in range(3)).tocsr()
        self.stick = np.where(self.tied, self.k, friction * self.k)          # sideways stiffness of a point that does not slide
        self.kt = np.where(self.tied, self.k, 0.0)                          # and what it has now: nothing until slide() finds a push to rub against

    def open(self, u):
        return self.gap + self.Bn @ u

    def forces(self, u, act):
        """[(pair, P, N, gap, force on b, pushes)] of every pair"""
        D = np.stack([self.D[d] @ u for d in range(3)], 1)
        op = (D * self.N).sum(1)
        kt = np.where(self.tied, self.k, self.kt)
        T = -kt[:, None] * (D - self.N * op[:, None]) - (np.where(self.tied | act, self.k * (op + np.where(self.tied, self.pull, self.gap)), 0.0))[:, None] * self.N
        pairs = {}
        for i, p in enumerate(self.pair):
            pairs.setdefault(p, []).append(i)
        return [(p, self.P[i], self.N[i], self.raw[i], T[i], act[i]) for p, i in pairs.items()]

    def slide(self, u, act, mu):
        """Coulomb: a point rubs with at most mu times its push, and with nothing where it does not touch. Sets the secant stiffness for the next solve; -> how much of the friction changed (0 to 1).
        Before this was here every point of two faces that only slide past each other held like glue, and the shell seemed to carry load that it cannot get hold of"""
        D = np.stack([self.D[d] @ u for d in range(3)], 1)
        op = (D * self.N).sum(1)
        s = np.linalg.norm(D - self.N * op[:, None], axis=1)
        cap = mu * self.k * np.maximum(-(op + self.gap), 0.0) * act
        kt = np.where(self.tied, self.k, np.minimum(self.stick, cap / np.maximum(s, 1e-9)))
        free = ~self.tied
        change = float((np.abs(kt - self.kt) * s)[free].sum() / max(cap[free].sum(), 1e-9))
        self.kt = kt
        return change

    def matrix(self, act):
        """(stiffness, load from the gaps) with the points `act` closed; ties hold all three ways"""
        from scipy.sparse import diags
        kn = np.where(act | self.tied, self.k, 0.0)
        kt = np.where(self.tied, self.k, self.kt)
        on = np.flatnonzero(kn + kt > 0)
        A = None
        for d in range(3):
            M = self.D[d][on]
            Q = M.T @ diags(kt[on]) @ M
            A = Q if A is None else A + Q
        Bn = self.Bn[on]
        A = A + Bn.T @ diags(kn[on] - kt[on]) @ Bn
        return A, -(Bn.T @ (kn[on] * np.where(self.tied[on], 0.0, self.gap[on])))


def wet_force(B, others, rho, H, gap=(8.0, 35.0)):
    """node forces of the pour on one body. others: mesh of the parts across the wall gap"""
    m = B.mesh.subdivide_to_size(max_edge=3 * B.h, max_iter=12)
    c, n, A = m.triangles_center, m.face_normals, m.area_faces
    d = _look(others, c, n)
    wet = (d > gap[0]) & (d < gap[1]) & (c[:, 2] < H)
    F = -(n * (rho * G * (H - c[:, 2]) * 1e-9 * A)[:, None])[wet]
    if not wet.any():
        return np.zeros((0, 8), int), np.zeros((0, 8)), F
    i, w = B.weights(c[wet], n[wet])
    return i, w, F


def _assemble(B, nn):
    """global stiffness, block by block: 64 node pairs a brick instead of 576 numbers"""
    from scipy.sparse import bsr_matrix, coo_matrix
    I = np.concatenate([np.repeat(b.conn + b.first, 8, 1).ravel() for b in B.values()]).astype(np.int32)
    J = np.concatenate([np.tile(b.conn + b.first, (1, 8)).ravel() for b in B.values()]).astype(np.int32)
    data = None
    for d in range(3):
        for e in range(3):
            V = np.concatenate([b.Ke[:, d::3, e::3].ravel() for b in B.values()])
            Q = coo_matrix((V, (I, J)), shape=(nn, nn)).tocsr()
            Q.sort_indices()
            if data is None:
                data, ind, ptr = np.empty((Q.nnz, 3, 3)), Q.indices, Q.indptr
            data[:, d, e] = Q.data
    return bsr_matrix((data, ind, ptr), shape=(3 * nn, 3 * nn))


def _linear(A, b, B, x0):
    """A u = b. Direct for small systems and where MKL PARDISO is installed (pypardiso); multigrid CG otherwise"""
    from scipy.sparse import bsr_matrix, triu
    if A.shape[0] < 40000:
        from scipy.sparse.linalg import spsolve
        return spsolve(A.tocsc(), b)
    try:
        import pypardiso
    except ImportError:
        import pyamg
        return pyamg.smoothed_aggregation_solver(A, B=B, symmetry="symmetric", max_coarse=500).solve(b, x0=x0, tol=1e-6, accel="cg", maxiter=1000)
    if A.format == "bsr":                                           # the lower half goes before the blocks are opened: that copy would be the largest of all
        row = np.repeat(np.arange(len(A.indptr) - 1, dtype=A.indices.dtype), np.diff(A.indptr))
        up = A.indices >= row
        ptr = np.r_[0, np.cumsum(np.bincount(row[up], minlength=len(A.indptr) - 1))]
        A = bsr_matrix((A.data[up], A.indices[up], ptr), shape=A.shape)
    T = triu(A, format="csr")
    T.sort_indices()
    del A
    ps = pypardiso.PyPardisoSolver(mtype=2)
    try:
        ps.factorize(T)
        return ps.solve(T, b)
    finally:
        ps.free_memory(everything=True)


def newton(K, S, f, u, act, R, log, rounds, jump, scale):
    """u and the closed points of the springs S under the nodal forces f. K: stiffness without the springs, R: rigid motions (for the multigrid), jump: the first step is taken whole
    (the start pattern `act` is a good one), scale: what 2 % of is the force left over when it stops"""
    for it in range(rounds):             # Newton on a convex energy (a spring that only pushes is half a parabola), so a line search makes every round go down
        C, f0 = S.matrix(act)
        b_ = f + f0
        v = _linear((K + C.tobsr((3, 3))).tobsr((3, 3)), b_, R, u)
        err = np.linalg.norm(b_ - K @ v - C @ v) / np.linalg.norm(b_)
        if not err < 1e-4:
            raise RuntimeError(f"mold_fea_stack: the solver did not converge ({err:.1e})")
        d = v - u
        base = S.matrix(np.zeros(len(act), bool))[0]
        Kd = K @ d + base @ d
        g0, g1, o0, o1 = d @ (K @ u + base @ u - f), d @ Kd, S.open(u), S.Bn @ d
        k_ = np.where(S.tied, 0.0, S.k)
        slope = lambda t: g0 + t * g1 + (k_ * np.minimum(o0 + t * o1, 0.0) * o1).sum()
        lo, hi = 0.0, 1.0
        while slope(hi) < 0 and hi < 8:
            hi *= 2
        for _ in range(40):
            t = (lo + hi) / 2
            lo, hi = (t, hi) if slope(t) < 0 else (lo, t)
        t = 1.0 if abs(slope(1.0)) <= 1e-9 * max(abs(slope(0.0)), 1e-30) else (lo + hi) / 2
        if jump and it == 0:
            t = 1.0
        u = u + t * d
        op = S.open(u)
        act = op < 0.0
        r = K @ u + base @ u - f + S.Bn.T @ (k_ * np.minimum(op, 0.0))
        left = float(np.abs(r).sum())
        log(f"round {it}: step {t:.2f}, {int(act.sum())} of {len(act)} points push, {left:.0f} N out of balance")
        if left < 0.02 * scale:
            return u, act
    raise RuntimeError("mold_fea_stack: the contact pattern did not settle")


def solve(parts, lp, density, fill, log=lambda *a: None, faces=None, only=None, res=1.0, given=None, keep=None):
    """parts: {name: mesh} of the whole mold (no seals). Returns {"bodies", "core_uplift_n", "cases": {case: {part: row}}, "_cut": {case: contact forces}}.
    only, res, given, keep: a piece of the stack again on a finer grid: the parts that match `only`, every brick `res` times as large (not those that match `keep`), loaded at the cut by the contact
    forces `given` of the whole-stack solution."""
    import trimesh
    from scipy.sparse import bsr_matrix, diags
    rule = lambda n: next((v for k, v in lp["bodies"].items() if re.search(k, n)), None)
    B, first = {}, 0
    for n, m in parts.items():
        r = rule(n)
        if r is not None and (only is None or re.search(only, n)):
            b = Body(n, m, r.get("res", 6.35) * (1.0 if keep and re.search(keep, n) else res), r.get("E_MPa", PETG_E_MPA), r.get("nu", NU))
            b.first, b.rule = first, r
            first += len(b.X)
            B[n] = b
    log(f"{len(B)} bodies, {sum(len(b.el) for b in B.values())} bricks, {first} nodes")
    sub = {n: parts[n] for n in B}
    cons = MG.contacts(sub, per_mm2=float(lp.get("per_mm2", 4.0)))
    bolts = []
    if lp.get("bolts_csv"):
        with open(os.path.join(lp.get("_dir", "."), lp["bolts_csv"])) as f:
            for r in csv.DictReader(f):
                if r["use"] == "bolt":
                    bolts.append((np.array([float(r[k]) for k in ("x_mm", "y_mm", "z_mm")]), np.array([float(r[k]) for k in ("ax", "ay", "az")])))
    S = Springs(B, cons, bolts, float(lp.get("tie_mm", 8.0)), float(lp.get("contact_stiffness", 2.0)), float(lp.get("stick", 0.1)))
    mu = float(lp.get("mu", 0.2))
    nn = first
    K = _assemble(B, nn)
    for b in B.values():
        b.Ke = None                                                 # 4.6 kB a brick
    X = np.vstack([b.X for b in B.values()])
    soft = np.full(nn, 1e-3)                                        # N/mm per node: keeps a loose piece from drifting, carries nothing
    ft = lp.get("feet")
    if ft:
        pick = np.zeros(nn, bool)
        for n, b in B.items():
            if re.search(ft["part"], n):
                for lo, hi in ft["boxes"]:
                    pick[b.first:b.first + len(b.X)] |= np.all((b.X > np.array(lo) - 1e-6) & (b.X < np.array(hi) + 1e-6), 1)
        if not pick.any() and not only:
            raise ValueError("load_path.feet picks no node")
        soft[pick] += float(ft.get("k_n_mm", 1000.0)) / max(pick.sum(), 1)
    K = (K + bsr_matrix((soft[:, None, None] * np.eye(3), np.arange(nn), np.arange(nn + 1)), shape=K.shape)).tobsr((3, 3))
    push = np.zeros((nn, 3))
    for p in lp["push"]:
        if not any(re.search(p["part"], n) for n in B) and only:
            continue
        hit = np.zeros(nn, bool)
        for n, b in B.items():
            if re.search(p["part"], n):
                hit[b.first:b.first + len(b.X)] |= np.all((b.X > np.array(p["box"][0]) - 1e-6) & (b.X < np.array(p["box"][1]) + 1e-6), 1)
        if not hit.any():
            raise ValueError(f"load_path.push picks no node on {p['part']!r}")
        push[hit] += np.array(p["force"], float) / hit.sum()
    pour = np.zeros((nn, 3))
    wetN = {}
    core = re.compile(faces or r"^K[A-D]\d|^CAP")
    for n, b in B.items():
        if b.rule.get("dry"):
            continue
        other = [m for k, m in parts.items() if bool(core.match(k)) != bool(core.match(n)) and not k.startswith("HD")]
        if not other:
            continue
        i, w, F = wet_force(b, trimesh.util.concatenate(other), density, fill)
        for k in range(8):
            np.add.at(pour, i[:, k], F * w[:, k:k + 1])
        wetN[n] = F.sum(0)
    c = X - X.mean(0)
    R = np.zeros((3 * nn, 6))
    for d in range(3):
        R[d::3, d] = 1
    R[0::3, 3], R[1::3, 3] = -c[:, 1], c[:, 0]
    R[1::3, 4], R[2::3, 4] = -c[:, 2], c[:, 1]
    R[2::3, 5], R[0::3, 5] = -c[:, 0], c[:, 2]
    out = {"bodies": {n: {"bricks": len(b.el), "res_mm": b.h, "E_MPa": b.E, "grid_over_solid": round(float(b.frac[b.occ].sum()) * b.h ** 3 / abs(b.mesh.volume), 3)} for n, b in B.items()},
           "core_uplift_n": round(float(sum(f[2] for n, f in wetN.items() if core.match(n))), 1), "cases": {}}
    cut = {}
    u = np.zeros(3 * nn)
    act = S.gap <= 0.0
    gap0 = S.gap
    for case, q in lp["cases"].items():
        S.gap = gap0.copy()                                         # what the STLs say, and what a warped print adds
        for w in q.get("warp", ()):
            k = np.array([bool((re.search(w["a"], a) and re.search(w["b"], b)) or (re.search(w["a"], b) and re.search(w["b"], a))) for a, b in S.pair])
            S.gap += np.where(k, w["mm"] * np.clip(1 - np.hypot(S.P[:, 0], S.P[:, 1]) ** 2 / w["r_mm"] ** 2, 0, None), 0.0)
        f = push * float(q.get("push", 1.0)) + (pour if q.get("pour") else 0.0)
        cuts = {}
        for (a_, b_), P, N, gp, T, on in (given or {}).get(case, ()):             # force T on b, -T on a, at the cut
            for n, pt, nr, sg in ((a_, P, N, -1.0), (b_, P + N * gp[:, None], -N, 1.0)):
                if n in B and (a_ in B) != (b_ in B):
                    i, w = B[n].weights(pt, nr)
                    cuts.setdefault(n, []).append(pt[np.abs(T).sum(1) > 1.0])
                    f = f.copy()
                    for k in range(8):
                        np.add.at(f, i[:, k], sg * T * w[:, k:k + 1])
        f = f.ravel()
        S.pull = np.zeros(len(S.k))
        for w in q.get("shut", ()):                                 # bolts that draw a gap shut: the force is what it takes to close it, whatever the torque
            k = np.array([bool((re.search(w["a"], a) and re.search(w["b"], b)) or (re.search(w["a"], b) and re.search(w["b"], a))) for a, b in S.pair]) & S.tied
            if not k.any() and only is None:
                raise ValueError(f"load_path.shut: no bolted point between {w['a']!r} and {w['b']!r}")
            S.pull = np.where(k, float(w["mm"]), S.pull)
        f = f - S.Bn.T @ (S.k * S.pull)
        known = {p: on for p, _, _, _, _, on in (given or {}).get(case, ())}        # the points are sampled the same way: start from the pattern of the whole stack
        if known:
            seen = {}
            for i, p in enumerate(S.pair):
                seen.setdefault(p, []).append(i)
            for p, i in seen.items():
                if len(known.get(p, ())) == len(i):
                    act[i] = known[p]
        for lap in range(int(lp.get("slide_laps", 8)) if mu > 0 else 1):
            if lap == 0 and mu > 0 and known:
                S.slide(u, act, mu)
            u, act = newton(K, S, f, u, act, R, lambda m: log(f"{case} {m}"), int(lp.get("max_rounds", 40)), bool(known) or lap > 0, max(np.abs(f[2::3]).sum(), 100.0))
            change = S.slide(u, act, mu) if mu > 0 else 0.0
            log(f"{case} lap {lap}: {change:.0%} of the friction moved")
            if change < 0.05:
                break
        out["cases"][case] = _rows(B, S, u, act, {n: (np.vstack(c), 1.25 * float(B[n].rule.get("res", 6.35))) for n, c in cuts.items()})
        if only is None:
            cut[case] = S.forces(u, act)
    out["_cut"] = cut
    return out


def _rows(B, S, u, act, cuts=None):
    """cuts: {part: (points where a zoom is loaded with point forces of the coarse run, how far they spoil the stress)}. Within that distance the stress is an artefact of the
    cut (Saint-Venant): it is kept as near_cut_MPa, and another zoom that has the seam inside judges that spot (see spots)"""
    from scipy import ndimage
    from scipy.spatial import cKDTree
    U = u.reshape(-1, 3)
    rows, field = {}, {}
    cross = ndimage.generate_binary_structure(3, 1).astype(float)
    op = S.open(u)
    N = np.where(S.tied, -(op - S.gap + S.pull) * S.k, np.where(act, -op * S.k, 0.0))
    for n, b in B.items():
        vm = b.stress(U)
        full = b.frac[tuple(b.el.T)]
        V = np.zeros(b.occ.shape)
        V[tuple(b.el.T)] = vm * full
        mean = ndimage.convolve(V, cross, mode="constant") / np.maximum(ndimage.convolve(np.where(b.occ, b.frac, 0.0), cross, mode="constant"), 1.0)       # weighted with the solid in each brick
        s = mean[tuple(b.el.T)]
        near = np.zeros(len(s), bool)
        if cuts and n in cuts and len(cuts[n][0]):
            near = cKDTree(cuts[n][0]).query(b.lo + (b.el + 0.5) * b.h)[0] < cuts[n][1]
            if near.all():
                near[:] = False
        field[n] = (b.lo + (b.el + 0.5) * b.h, s, near, b.h)
        s, edge = np.where(near, 0.0, s), float(s[near].max()) if near.any() else None
        i, allow = int(s.argmax()), float(b.rule.get("allow_MPa", 10.0))
        rows[n] = {"stress_MPa": round(float(s[i]), 2), "at_mm": (b.lo + (b.el[i] + 0.5) * b.h).round(1).tolist(), "max_MPa": round(float(vm[(full > 0.3) & ~near].max(initial=0.0)), 2), "p99_MPa": round(float(np.percentile(vm, 99)), 2),
                   "allow_MPa": allow, "over_allow_cm3": round(float(full[(vm > allow) & ~near].sum() * b.h ** 3 / 1000), 2), "down_mm": round(float(-U[b.first:b.first + len(b.X), 2].min()), 3), "up_mm": round(float(U[b.first:b.first + len(b.X), 2].max()), 3)}
        if edge is not None:
            rows[n]["near_cut_MPa"] = round(edge, 2)
    F = {}
    for p, x, nz in zip(S.pair, N, S.N[:, 2]):
        F[p] = F.get(p, 0.0) + x * nz
    rows["_vertical_n"] = {"/".join(MG.code(k) for k in p): round(float(v)) for p, v in F.items() if abs(v) > 20}
    rows["_field"] = field
    return rows


def spots(runs, apart=15.0, least=0.0):
    """One part, one case, every run that holds it: [(centres [n,3], stress [n], near a cut [n], brick size)]. The stress at a place is that of the finest run that has the place clear of its
    own cuts; a coarser run counts only where no finer one reaches. A place that is near the cut in its finest run is judged by another run with bricks as small, and where there is
    none it comes back as unjudged: it needs a zoom of its own, and until then it fails like any other value.
    -> ([(MPa, [x,y,z], brick size)] worst first, `apart` mm between them, [the same for the unjudged])"""
    from scipy.spatial import cKDTree
    tree = [cKDTree(r[0]) for r in runs]
    good, open_ = [], []
    for k, (c, s, near, h) in enumerate(runs):
        i = np.flatnonzero(s > least)
        done = np.zeros(len(i), bool)
        for m, (_, _, nr, hm) in enumerate(runs):
            if m == k or hm > h * 1.001 or not len(i):
                continue
            d, j = tree[m].query(c[i])
            done |= (d < h) & ~nr[np.minimum(j, len(nr) - 1)] & ((hm < h * 0.999) | near[i])
        for j in i[~done]:
            (open_ if near[j] else good).append((float(s[j]), c[j], float(h)))

    def thin(v):
        out = []
        for q in sorted(v, key=lambda t: -t[0]):
            if all(np.linalg.norm(q[1] - o[1]) > apart for o in out):
                out.append(q)
            if len(out) == 12:
                break
        return [(round(a, 2), np.round(b, 1).tolist(), round(c, 2)) for a, b, c in out]
    return thin(good), thin(open_)


def judge(res, lp):
    bad = []
    for case, rows in res["cases"].items():
        for n, r in rows.items():
            if n[0] != "_" and r["stress_MPa"] > r["allow_MPa"]:
                bad.append(f"{n} {case}: {r['stress_MPa']} of {r['allow_MPa']} MPa")
            if n[0] != "_" and r.get("unjudged_near_cut_MPa", 0.0) > r["allow_MPa"]:
                bad.append(f"{n} {case}: {r['unjudged_near_cut_MPa']} MPa at the cut of a zoom, near {r['unjudged_at_mm']}: add a zoom that holds this place well inside")
    if lp.get("max_mm"):
        for case, rows in res["cases"].items():
            for n, r in rows.items():
                if n[0] != "_" and re.search(lp["source"], n) and r["down_mm"] > lp["max_mm"]:
                    bad.append(f"{n} {case}: sinks {r['down_mm']} mm of {lp['max_mm']}")
    return bad


def run(job, out, log=print, whole=None):
    """whole stack first, then each part of "zoom" again on a finer grid; at every place the finest result that is clear of a cut counts (spots). whole: a whole-stack solution to start from"""
    lp = {**job["load_path"], "_dir": job.get("_dir", ".")}
    parts, rho, H = load_parts(job), float(job.get("density", 2100.0)), float(job["fill_level"])
    res = dict(whole or solve(parts, lp, rho, H, log))
    cut = res.pop("_cut")
    res["zoom"] = []
    runs = {c: {n: [f] for n, f in rows.pop("_field").items()} for c, rows in res["cases"].items()}
    meshes = {n: [[res["bodies"][n]["res_mm"], {c: res["cases"][c][n]["stress_MPa"] for c in res["cases"]}]] for n in res["bodies"]}
    for z in lp.get("zoom", ()):
        for r in z["res"]:
            log(f"zoom {z['parts']} x{r}")
            q = solve(parts, lp, rho, H, log, only=z["parts"], res=float(r), given=cut, keep=z.get("keep"))
            q.pop("_cut")
            for c, rows in q["cases"].items():
                for n, f in rows.pop("_field").items():
                    runs[c][n].append(f)
            for n in q["bodies"]:
                meshes[n].append([q["bodies"][n]["res_mm"], {c: q["cases"][c][n]["stress_MPa"] for c in q["cases"]}])
            res["zoom"].append({"parts": z["parts"], "res": r, "bodies": q["bodies"], "cases": q["cases"]})
    for c, by in runs.items():
        for n, v in by.items():
            row, (good, open_) = res["cases"][c][n], spots(v, least=0.3 * min(float(f[1].max()) for f in v))
            row.update(stress_MPa=good[0][0], at_mm=good[0][1], res_mm=good[0][2], spots=[g for g in good if g[0] > 0.8 * row["allow_MPa"]], stress_by_res_MPa=[[h, m[c]] for h, m in meshes[n]])      # how far it moves comes from the whole stack: a zoom floats
            for q in res["zoom"]:
                if n in q["bodies"] and q["bodies"][n]["res_mm"] < row["res_mm"] * 1.001:
                    row.update({k: q["cases"][c][n][k] for k in ("max_MPa", "p99_MPa", "over_allow_cm3")})
            if open_:
                row["unjudged_near_cut_MPa"], row["unjudged_at_mm"] = open_[0][0], open_[0][1]
    import glob
    sha = {MG.code(os.path.splitext(os.path.basename(p))[0]): MG.file_hash(p) for p in glob.glob(os.path.join(job["mold"], "*.stl"))}
    for n, b in res["bodies"].items():
        b["sha"] = sha.get(n)
    res["failing"] = judge(res, lp)
    res["note"] = "Simulation only, nothing built."
    with open(os.path.join(out, "mold_fea_stack.json"), "w") as f:
        json.dump(res, f, indent=1, default=float)
    return res
