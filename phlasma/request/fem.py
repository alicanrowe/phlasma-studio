"""The judge's linear-elastic solve: cad/solid_fea.py's Netgen mesh and 10-node tetrahedra, with its own fast assembly, elastic supports and loads that do not depend on where the
mesh happens to put its nodes. Solid wood is solved with its grain (`Fem.wood`, grain.py). Simulation only, nothing built.

Regions. A support or load acts on a `Region`: boundary triangles picked by a coarse test, plus a mask evaluated at 48 points inside each triangle. A washer's ring or a pad smaller than
its face is therefore the same size on every mesh, which is what makes two meshes comparable.

Supports are springs on a region (k in N/mm3, all three directions), not nodes nailed to zero. A nailed region's rim is a stress singularity that grows with every refinement; the usual
advice is an elastic support (engineering.com, "Avoiding singularities in FEA boundary conditions", extract read 1 Jan 2027). judge.py chooses k.

Loads: `wrench` spreads a total force and moment as the traction t = a + b x (r - c) with exactly that resultant; `bearing` presses a cylinder wall with p = p0 cos(theta) over the half
that faces the force (the usual pin-load distribution; ANSYS's Bearing Load does the same), scaled to the exact force; `pressure` is a uniform normal pressure.

Assembly is a closed-form sum over barycentric gradients (straight-sided P2), checked against scikit-fem's in the tests. Factorisation: SuperLU with the MMD_AT_PLUS_A ordering in
symmetric mode, 2 to 2.5 x faster than the default here at 17 k unknowns (0.6 s against 1.4 s), and all load cases share it. Since 2027-01-01 chol.py does it in dense blocks instead, with the same
figures to the last digit shown (57 k unknowns and 48 right-hand sides: 3.3 s against 9.4 s with SuperLU, CPU seconds), and SuperLU is what it falls back on."""
import itertools
import math

import numpy as np
from scipy.optimize import nnls
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.linalg import splu

from ..cad import solid_fea as S
from . import grain as GR
from .chol import Chol

DIRECT_MAX = 110000          # unknowns up to which the direct solve is simply taken. MY CHOICE from timings, 2 Jan 2027: a plain L bracket of 79 k, one element through its thickness in places, took the block Cholesky of chol.py 11 s and 1.4 GB, and CG 84 s (375 steps) on the same machine; 47 k in a bulky pillow block 7 s against 11 s, 29 k 4 s against 9 s
THIN = 0.54                  # share of the nodes on the surface from which the direct solve goes first. MY CHOICE from 14 meshes of brackets and plates: from 0.547 up it was 1 to 11 x faster, at 0.53 and below CG mostly was
DIRECT_LAST = 110000         # the largest system the direct solve takes over when CG stalls. MY CHOICE: 55 k took 0.4 GB on a plate and 1 GB on a bracket
DIRECT_THIN = 260000         # the same for a part with THIN or more of its nodes on the surface, where CG is at its worst and the factor stays small. MY CHOICE: a folded tray of 1.5 mm sheet, 156 k, took 3.3 s and 2.2 GB in all, and CG never got there
CG_MAX, CG_MORE = 300, 3000  # iterations one right-hand side may be heading for before CG counts as stalled; and the limit where no direct solve can take over. MY CHOICE
# Seconds, 1 thread, shared machine: CG | SuperLU MMD_AT_PLUS_A | COLAMD. Neither always wins: the bulkier the part, the more a factorisation fills in; the thinner it is, the worse CG converges
#   dev01 L bracket, no ribs   26 k    2.1 |  2.8 |  6.7        51 k   4.3 | 51 | 27
#   dev08 link                 30 k    1.8 | 13.5 | 11.5        59 k   3.7
#   the L bracket at 1.5 mm    34 k   11.7 | 1.8 | 4.7         70 k   46 | 9.8 | 12.1        (every round of the wall contact costs CG a new solve)
#   the same with a thin rib   31 k   13.2 | 1.4 | 2.7         73 k   64 | 5.9 | 14.6
#   1200 x 300 x 3 mm shelf    24 k   stalled | 1.3 | 1.5       55 k   stalled (400 steps, 39 s) | 4.8 | 8.7


def _bary(d, powers):
    """integral of a monomial of barycentric coordinates over a d-simplex of unit measure: d! prod(p_i!) / (d + sum p)!"""
    from math import factorial as f
    return f(d) * np.prod([f(p) for p in powers]) / f(d + sum(powers))


_E = [(0, 1), (1, 2), (0, 2), (0, 3), (1, 3), (2, 3)]


def _ref():
    """R[i, j, a, b] = mean over the tet of dN_i/dL_a dN_j/dL_b for the P2 shape functions in barycentric coordinates L"""
    # dN_i/dL_a as {monomial index or None: coefficient}: vertex i: N = L(2L - 1) -> 4L - 1; edge (p, q): N = 4 Lp Lq
    g = [[[] for _ in range(4)] for _ in range(10)]
    for i in range(4):
        g[i][i] = [(4.0, i), (-1.0, None)]
    for k, (p, q) in enumerate(_E):
        g[4 + k][p], g[4 + k][q] = [(4.0, q)], [(4.0, p)]
    R = np.zeros((10, 10, 4, 4))
    for i, j, a, b in itertools.product(range(10), range(10), range(4), range(4)):
        for c1, m1 in g[i][a]:
            for c2, m2 in g[j][b]:
                pw = [0] * 4
                for m in (m1, m2):
                    if m is not None:
                        pw[m] += 1
                R[i, j, a, b] += c1 * c2 * _bary(3, pw)
    return R


_R = _ref()


def _tri_rule(n=4):
    """points (barycentric) and weights: n^2 equal sub-triangles with the 3-point rule in each, so that a masked region's edge is resolved inside a triangle"""
    P = []
    for i in range(n):
        for j in range(n - i):
            P.append([(i, j), (i + 1, j), (i, j + 1)])
            if i + j < n - 1:
                P.append([(i + 1, j), (i + 1, j + 1), (i, j + 1)])
    L = []
    for t in P:
        t = np.array(t, float) / n
        for b in ((4, 1, 1), (1, 4, 1), (1, 1, 4)):
            xy = np.array(b) / 6 @ t
            L.append([1 - xy.sum(), xy[0], xy[1]])
    return np.array(L), np.full(len(L), 1.0 / len(L))


_TP, _TW = _tri_rule()
_TN = np.column_stack([_TP * (2 * _TP - 1), 4 * _TP[:, 0] * _TP[:, 1], 4 * _TP[:, 1] * _TP[:, 2], 4 * _TP[:, 0] * _TP[:, 2]])


def mesh_part(src, maxh, curvature=1.0, grading=0.35, near=()):
    """tet mesh of a STEP file or a build123d solid: solid_fea.mesh_apart with Netgen's curvature refinement exposed (its default 2 doubles the element count of a small bracket with
    screw holes). near: [(point, h)], places where the elements may be no larger than h. -> {"points", "tets"}"""
    m = S.mesh_apart(src, maxh, grading, curvature, [(*q, h) for q, h in near])  # in the mesher's own process: on macOS Netgen can't be loaded beside build123d
    return {"points": m["points"], "tets": m["tets"]}


class Stalled(Exception):
    pass


TIGHT, LOOSE = 1e-7, 1e-3          # residual over the load: of every answer, and while it is only being found which patches of the wall touch


def _pcg(mul, b, x, pre, most, rtol=TIGHT):
    """preconditioned conjugate gradients -> (x, steps). Raises Stalled when, from step 60 on, the pace of the last 30 steps would not
    get there within `most`. Not sooner and not by the mean: on a slender bracket the residual first rises for 30 steps and then falls 1e-7 within 90; on a thin shelf it never falls"""
    x = np.zeros_like(b) if x is None else x.copy()
    r = b - mul(x)
    goal, p, rz, past = rtol * np.linalg.norm(b), None, 1.0, []
    for k in range(most + 1):
        now = np.linalg.norm(r)
        if now <= goal:
            return x, k
        past.append(now)
        if k >= 60 and k % 10 == 0:
            pace = math.log(min(past[-40:-30]) / min(past[-10:])) / 30
            if k + math.log(now / goal) / max(pace, 1e-9) > most:
                break
        z = pre(r)
        rz, old = r @ z, rz
        p = z if p is None else z + rz / old * p
        q = mul(p)
        a = rz / (p @ q)
        x += a * p
        r -= a * q
    raise Stalled(f"CG stalled after {k} steps at {now / max(np.linalg.norm(b), 1e-300):.1e} of the load")


class Region:
    """quadrature points of a loaded or held part of the surface: x (N, 3), n (N, 3), w (N,) areas, nodes (N, 6), N (N, 6) shape values"""

    def __init__(self, fem, facets, mask=None):
        self.facets = facets
        f = fem.bf[facets]
        p = fem.p[f]
        cr = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        A = np.linalg.norm(cr, axis=1)
        self.x = np.einsum("qk,fkc->fqc", _TP, p).reshape(-1, 3)
        self.n = np.repeat(cr / A[:, None] * fem.sign[facets][:, None], len(_TW), 0)
        self.w = (A[:, None] / 2 * _TW).ravel()
        self.nodes = np.repeat(fem.fn[facets], len(_TW), 0)
        self.N = np.tile(_TN, (len(f), 1))
        if mask is not None:
            ok = np.asarray(mask(self.x), bool)
            self.x, self.n, self.w, self.nodes, self.N = (a[ok] for a in (self.x, self.n, self.w, self.nodes, self.N))
        self.area = float(self.w.sum())
        self.dir = None                                   # a unit vector: the springs on this region act along it only
        self.s = np.ones(len(self.w))                     # share of the spring stiffness or traction at each point; see taper

    def centroid(self):
        q = self.w * self.s
        return (q[:, None] * self.x).sum(0) / q.sum()

    def taper(self, f):
        """scale the region's stiffness or traction by f(x) >= 0, mean kept at 1. A washer ring whose pressure falls to nothing at its rim has no jump there, and so no singularity"""
        s = f(self.x)
        self.s = s * self.w.sum() / (s * self.w).sum()
        return self


class Fem:
    def __init__(self, mesh):
        from skfem import ElementTetP2, Basis
        M = self.M = S.Model(mesh["points"], mesh["tets"])
        m = self.mesh = M.mesh
        self.p, self.nv = m.p.T, m.nvertices
        self.nn = self.nv + m.edges.shape[1]
        ed = {}
        key = lambda a, b: np.minimum(a, b) * self.nv + np.maximum(a, b)
        ek = key(m.edges[0], m.edges[1])
        order = np.argsort(ek)
        find = lambda a, b: self.nv + order[np.searchsorted(ek[order], key(a, b))]
        t = m.t.T
        self.conn = np.column_stack([t] + [find(t[:, a], t[:, b]) for a, b in _E])
        self.bf = m.facets[:, M.bfacets].T
        self.fn = np.column_stack([self.bf] + [find(self.bf[:, a], self.bf[:, b]) for a, b in ((0, 1), (1, 2), (0, 2))])
        opp = m.f2t[0, M.bfacets]
        c = self.p[t[opp]].mean(1)
        q = self.p[self.bf]
        nr = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])
        self.sign = np.where(np.einsum("ij,ij->i", nr, q[:, 0] - c) > 0, 1.0, -1.0)
        self.fnormal = nr / np.linalg.norm(nr, axis=1)[:, None] * self.sign[:, None]
        self.X = np.vstack([self.p, (self.p[m.edges[0]] + self.p[m.edges[1]]) / 2])
        self.springs, self.means, self.patches, self.pushes, self.stalled, self.K = [], [], [], [], False, None
        self.wood = None                                     # (matdb record's `grain`, the direction it runs): solved and judged with its grain

    def surface_share(self):
        """share of the nodes that lie on the surface: near 1 in a part one element thick, whose stiffness matrix is almost that of a flat net and factorises with little fill"""
        return len(np.unique(self.fn)) / self.nn

    # ------------------------------------------------------------ regions
    def flat(self, n, w, mask=None, tol=0.02):
        """the boundary triangles lying on the plane n . x = w, masked"""
        ok = (self.fnormal @ n > 0.999) & (np.abs(self.p[self.bf] @ n - w) < tol).all(1)
        return Region(self, np.nonzero(ok)[0], mask)

    def round(self, at, axis, d, lo, hi, tol=0.02):
        """the boundary triangles lying on the cylinder about the line (at, axis)"""
        q = self.p[self.bf] - at
        s = q @ axis
        r = np.linalg.norm(q - s[..., None] * axis, axis=2)
        ok = (np.abs(r - d / 2) < tol).all(1) & (s > lo - tol).all(1) & (s < hi + tol).all(1) & (np.abs(self.fnormal @ axis) < 0.7)
        g = Region(self, np.nonzero(ok)[0])
        if len(g.w):                                         # the true radial normal, not the facet's, which leans on a skew mesh
            e = g.x - at
            e -= (e @ axis)[:, None] * axis
            e /= np.linalg.norm(e, axis=1)[:, None]
            g.n = e * np.sign((g.w * np.einsum("ij,ij->i", g.n, e)).sum())
        return g

    def where(self, mask, facets=None):
        """the boundary points for which mask(x) holds, on any face (or on the facets picked by facets(normals))"""
        ok = np.ones(len(self.bf), bool) if facets is None else facets(self.fnormal)
        return Region(self, np.nonzero(ok)[0], mask)

    # ------------------------------------------------------------ stiffness, supports, loads
    def stiffness(self, E, nu):
        lam, mu = E * nu / ((1 + nu) * (1 - 2 * nu)), E / (2 * (1 + nu))
        p = self.p[self.conn[:, :4]]
        J = p[:, 1:] - p[:, :1]
        V = np.abs(np.linalg.det(J)) / 6
        Gi = np.linalg.inv(J)                                                    # columns: gradients of L1..L3
        G = np.concatenate([-Gi.sum(2, keepdims=True), Gi], axis=2)              # (ne, 3, 4)
        # A_ij^{cd} = V sum_ab R_ijab G_ca G_db
        T = np.einsum("nca,ndb->ncdab", G, G).reshape(len(V), 9, 16) * V[:, None, None]
        A = (T @ _R.reshape(100, 16).T).reshape(len(V), 3, 3, 10, 10)            # (ne, c, d, i, j)
        if self.wood:
            self.C = GR.stiffness(*self.wood)
            K = np.einsum("abcd,nbdij->nacij", self.C, A, optimize=True)
        else:
            K = lam * A + mu * A.transpose(0, 2, 1, 3, 4)
            tr = mu * np.einsum("nccij->nij", A)
            for c in range(3):
                K[:, c, c] += tr
        dof = 3 * self.conn[:, None, :] + np.arange(3)[None, :, None]            # (ne, c, i)
        I = np.broadcast_to(dof[:, :, None, :, None], K.shape)
        Jx = np.broadcast_to(dof[:, None, :, None, :], K.shape)
        n = 3 * self.nn
        self.E, self.nu, self.lam, self.mu = E, nu, lam, mu
        return coo_matrix((K.ravel(), (I.ravel(), Jx.ravel())), shape=(n, n)).tocsr()

    def support(self, region, k, name, direction=None):
        """springs of k N/mm3 on a region, in every direction or along one only"""
        region.dir = None if direction is None else np.asarray(direction, float)
        self.springs.append((region, float(k), name))

    def clear(self):
        """take every support away, to hold the same mesh another way"""
        self.springs, self.means, self.patches, self.pushes = [], [], [], []

    def hold(self, region, k, name, at, directions):
        """a spring of k N/mm on the region's MEAN movement, in each of these directions: it holds the part there and lets it tilt, so it carries no moment about `at`. The weights are
        leaned a little so that their centre is `at` itself and not a mesh's idea of it: 0.003 mm beside a line of bolts is enough to tip a part that balances on them"""
        at = np.asarray(at, float)
        q, d = region.w * region.s, region.x - at
        J = np.einsum("q,qi,qj->ij", q, d, d)
        q = q * (1 - d @ np.linalg.lstsq(J, q @ d, rcond=1e-9)[0])
        g = np.zeros(self.nn)
        np.add.at(g, region.nodes, region.N * (q / q.sum())[:, None])
        self.means += [(g, np.asarray(e, float), float(k), name, at) for e in directions]

    def wall(self, n, plane, mask, k, name, cells=40):
        """a wall behind a flat face that can push and never pull: about `cells` patches, each a spring of k N/mm3 on the patch's mean movement into the wall"""
        self.push(self.flat(n, plane, mask), k, name, cells, n)

    def push(self, r, k, name, cells, n):
        if not len(r.w):
            return
        a = np.cross(n, np.eye(3)[int(np.argmin(np.abs(n)))])
        a /= np.linalg.norm(a)
        q = np.column_stack([r.x @ a, r.x @ np.cross(n, a)])
        lo, L = q.min(0), np.maximum(np.ptp(q, axis=0), 1e-6)
        h = math.sqrt(r.area / cells)
        m = np.maximum(1, np.ceil(L / h)).astype(int)
        ij = np.minimum((q - lo) / L * m, m - 1).astype(int)
        cell = ij[:, 0] * m[1] + ij[:, 1]
        for c in np.unique(cell):
            ok = cell == c
            A = float(r.w[ok].sum())
            if A < 1e-3 * r.area:
                continue
            v = np.zeros((self.nn, 3))
            np.add.at(v, r.nodes[ok], r.N[ok][:, :, None] * (n * (r.w[ok] / A)[:, None])[:, None, :])
            self.patches.append((v.ravel(), k * A, n, (r.w[ok][:, None] * r.x[ok]).sum(0) / A, name))

    def pull(self, r, k, name, n, at):
        """a screw that can pull the part toward `n` and never push it: one spring of k N/mm on the mean movement of r away from what it is screwed into"""
        q, v = r.w * r.s, np.zeros((self.nn, 3))
        np.add.at(v, r.nodes, r.N[:, :, None] * (-n * (q / q.sum())[:, None])[:, None, :])
        self.patches.append((v.ravel(), k, -n, np.asarray(at, float), name))

    def _vec(self, r, t):
        f = np.zeros((self.nn, 3))
        np.add.at(f, r.nodes, r.N[:, :, None] * (t * r.w[:, None])[:, None, :])
        return f.ravel()

    def wrench(self, r, force, moment=(0, 0, 0), about=None):
        """traction s (a + b x (x - c)) over r, s the region's taper, whose resultant at `about` is exactly (force, moment)"""
        c = r.centroid()
        about = c if about is None else np.asarray(about, float)
        F = np.asarray(force, float)
        Mc = np.asarray(moment, float) + np.cross(about - c, F)
        d = r.x - c
        J = np.einsum("q,qij->ij", r.w * r.s, np.einsum("qk,qk->q", d, d)[:, None, None] * np.eye(3) - d[:, :, None] * d[:, None, :])
        b = np.linalg.lstsq(J, Mc, rcond=1e-9)[0]
        return self._vec(r, r.s[:, None] * (F / r.area + np.cross(b, d)))

    def bearing(self, r, force):
        """cosine pressure on the half of a round wall that faces `force` (which has no part along the axis)"""
        F = np.asarray(force, float)
        m = np.linalg.norm(F)
        p = np.maximum(0.0, -(r.n @ F) / m)
        got = -((p[:, None] * r.n * r.w[:, None]).sum(0)) @ F / m
        return self._vec(r, -(p * m / got)[:, None] * r.n)

    def pressure(self, r, p):
        return self._vec(r, -p * r.n)

    # ------------------------------------------------------------ solve
    def solve(self, E, nu, cases):
        """cases: [load vector]. -> displacements [(nn, 3)]"""
        if self.K is None:
            self.K = self.stiffness(E, nu)
        K, I, J, V = self.K, [], [], []
        for r, k, _ in self.springs:
            B = np.einsum("qi,qj->qij", r.N, r.N) * (k * r.w * r.s)[:, None, None]
            D = np.eye(3) if r.dir is None else np.outer(r.dir, r.dir)
            for c, d in itertools.product(range(3), range(3)):
                if abs(D[c, d]) > 1e-12:
                    I.append(np.broadcast_to(3 * r.nodes[:, :, None] + c, B.shape).ravel())
                    J.append(np.broadcast_to(3 * r.nodes[:, None, :] + d, B.shape).ravel())
                    V.append(B.ravel() * D[c, d])
        for g, e, k, _, _ in self.means:
            at = np.nonzero(g)[0]
            G = k * np.outer(g[at], g[at])
            for c, d in itertools.product(range(3), range(3)):
                if abs(e[c] * e[d]) > 1e-12:
                    I.append(np.broadcast_to(3 * at[:, None] + c, G.shape).ravel())
                    J.append(np.broadcast_to(3 * at[None, :] + d, G.shape).ravel())
                    V.append(G.ravel() * e[c] * e[d])
        n = K.shape[0]
        A = (K + coo_matrix((np.concatenate(V), (np.concatenate(I), np.concatenate(J))), shape=(n, n)).tocsr()).tocsc()
        self.A, self.lu = A, None
        F = np.column_stack(cases)
        C, kp = (np.column_stack([p[0] for p in self.patches]), np.array([p[1] for p in self.patches])) if self.patches else (np.zeros((n, 0)), np.zeros(0))
        nc, m, self.pushes = F.shape[1], len(kp), [np.zeros(len(kp))] * F.shape[1]
        U = None
        thin = n > min(DIRECT_LAST, DIRECT_MAX) and self.surface_share() > THIN
        last = max(DIRECT_LAST, DIRECT_THIN) if thin else DIRECT_LAST
        if n > (last if self.stalled or thin else DIRECT_MAX):
            try:
                U = self._iterate(A, F, C, kp, CG_MAX if n <= last else CG_MORE)
            except Stalled as e:
                self.stalled = True                          # the next solve on this part, and its finer mesh, go straight to the factorisation
                if n > last:
                    raise ValueError(f"the FEA solve did not converge ({e}), and {n} unknowns are too many for the direct solve") from None
        if U is None:
            B = np.column_stack([F, C])
            try:
                lu, how = Chol(A, self.X), "block Cholesky"
                X = lu.solve(B)
                if not np.abs(B - A @ X).max() < 1e-6 * max(np.abs(B).max(), 1e-30):
                    raise np.linalg.LinAlgError("the block solve left a residual")
            except np.linalg.LinAlgError:
                lu, how = splu(A, permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options=dict(SymmetricMode=True)), "SuperLU"
                X = lu.solve(B)
            self.lu = lu
            X += lu.solve(B - A @ X)                         # one step of iterative refinement: thin parts on weak springs are badly conditioned
            self.solver = how + (", CG stalled" if self.stalled else "")
            U, XC = [X[:, i] for i in range(nc)], X[:, nc:]
            if m:                                            # push = k max(0, movement into the wall): a small quadratic programme over the patches, solved exactly (non-negative least squares)
                S_ = C.T @ XC
                L = np.linalg.cholesky((S_ + S_.T) / 2 + np.diag(1.0 / kp))
                for i in range(nc):
                    lam, _ = nnls(L.T, np.linalg.solve(L, C.T @ U[i]), maxiter=50 * m)
                    U[i], self.pushes[i] = U[i] - XC @ lam, lam
        got = A @ np.column_stack(U) + C @ np.column_stack(self.pushes)
        res = np.abs(got - F).max() / max(np.abs(F).max(), 1e-30)
        if not res < 1e-4:
            raise ValueError(f"the FEA solve did not converge (residual {res:.1e})")
        self.applied = [f.reshape(-1, 3).sum(0) for f in F.T]
        return [x.reshape(-1, 3) for x in U]

    def _iterate(self, A, F, C, kp, most):
        """CG with smoothed-aggregation multigrid for every load case. Raises Stalled"""
        import pyamg
        n, m = len(F), len(kp)
        B = np.zeros((n, 6))
        for c in range(3):
            B[c::3, c] = 1.0
        for k, (a, b) in enumerate(((1, 2), (2, 0), (0, 1))):
            B[a::3, 3 + k], B[b::3, 3 + k] = -self.X[:, b], self.X[:, a]
        # wood is so much stiffer along its grain that lumping every neighbour together loses the weak way: only the stronger couplings are lumped. On an oak bracket, 204 000 unknowns, 189 steps became 64 with the same answer
        weak = {"strength": ("symmetric", {"theta": 0.06})} if self.wood else {}
        pre = pyamg.smoothed_aggregation_solver(A.tobsr((3, 3)), B=B, max_coarse=300, coarse_solver="splu", **weak).aspreconditioner()
        A_, Cs, U, steps = A.tocsr(), csr_matrix(C), [], 0
        for i in range(F.shape[1]):
            x, on, spent, rtol = None, np.ones(m, bool), 0, LOOSE
            for _ in range(25):                              # which patches touch: guess, solve, look again (an active set, the semi-smooth Newton of cad/solid_contact.py)
                x, k = _pcg(lambda v: A_ @ v + Cs @ (np.where(on, kp, 0.0) * (Cs.T @ v)), F[:, i], x, pre.matvec, most, rtol)
                steps, spent = steps + k, spent + k
                w = Cs.T @ x
                if ((w > 0) == on).all():
                    if rtol == TIGHT:
                        break
                    rtol = TIGHT                                 # the patches have settled: the answer itself, and the patches once more with it
                    continue
                if spent > 2 * most:
                    raise Stalled(f"the wall contact had not settled after {spent} CG steps")
                on = w > 0
            else:
                raise Stalled("the wall contact did not settle")
            U.append(x)
            self.pushes[i] = np.where(on, kp * w, 0.0)
        self.solver = f"pyamg SA + CG, {steps} steps"
        return U

    def buckle(self, u, case=0, steps=80):
        """the lowest factor on this load at which the part buckles, from (K + f Kg) x = 0 with Kg of the stress of the displacements u (linear, perfect shape, the load keeps its direction), or inf
        when nothing in it is pressed enough. The wall patches that push in this case hold; the others don't. A mode that lives in the weak "drift" springs is the part turning on its
        supports as a whole and not buckling: it is left out. None when the part is too large for the factorisation this needs. Lanczos on K^-1 Kg, the largest 1 / f"""
        n = self.A.shape[0]
        if n > (DIRECT_THIN if self.surface_share() > THIN else DIRECT_LAST):
            return None
        A, lu = self.A, self.lu
        on = [(lam, p) for lam, p in zip(self.pushes[case], self.patches) if lam > 0]
        if on:
            C = csr_matrix(np.column_stack([math.sqrt(p[1]) * p[0] for _, p in on]))
            A, lu = (A + C @ C.T).tocsc(), None
        if lu is None:
            try:
                lu = Chol(A, self.X)
            except np.linalg.LinAlgError:
                lu = splu(A, permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options=dict(SymmetricMode=True))
        p = self.p[self.conn[:, :4]]
        J = p[:, 1:] - p[:, :1]
        V, Gi = np.abs(np.linalg.det(J)) / 6, np.linalg.inv(J)
        G = np.concatenate([-Gi.sum(2, keepdims=True), Gi], axis=2)              # (ne, c, a)
        U, k = u[self.conn], np.zeros((len(V), 10, 10))
        for q in range(4):                                                       # the 4-point rule
            L = np.full(4, 0.1381966011250105)
            L[q] = 0.5854101966249685
            dN = np.zeros((10, 4))
            for i in range(4):
                dN[i, i] = 4 * L[i] - 1
            for e, (a, b) in enumerate(_E):
                dN[4 + e, a], dN[4 + e, b] = 4 * L[b], 4 * L[a]
            D = np.einsum("ia,nca->nic", dN, G)
            g = np.einsum("nid,nic->ndc", U, D)
            e = (g + g.transpose(0, 2, 1)) / 2
            s = np.einsum("abcd,ncd->nab", self.C, e, optimize=True) if self.wood else 2 * self.mu * e + self.lam * np.einsum("ncc->n", e)[:, None, None] * np.eye(3)
            k += np.einsum("nic,ncd,njd->nij", D, s, D, optimize=True) * (V / 4)[:, None, None]
        I, Jx = np.broadcast_to(self.conn[:, :, None], k.shape), np.broadcast_to(self.conn[:, None, :], k.shape)
        S_ = coo_matrix((-k.ravel(), (I.ravel(), Jx.ravel())), shape=(self.nn, self.nn)).tocsr()
        KG = lambda x: (S_ @ x.reshape(-1, 3)).ravel()
        x = lu.solve(np.random.default_rng(0).standard_normal((n, 1))).ravel()   # Lanczos in the product x . A y with every step made orthogonal again. It finds the ends of the spectrum first
        x /= math.sqrt(x @ (A @ x))
        Q, AQ, al, be, last = [x], [A @ x], [], [], None
        for j in range(steps):
            y = lu.solve(KG(Q[-1])[:, None]).ravel()
            al.append(float(y @ AQ[-1]))
            for _ in range(2):
                y -= np.column_stack(Q) @ (np.column_stack(AQ).T @ y)
            Ay = A @ y
            be.append(math.sqrt(max(float(y @ Ay), 0.0)))
            if be[-1] < 1e-12 * max(map(abs, al)):
                break
            if j >= 9 and j % 5 == 4:
                w, Z = np.linalg.eigh(np.diag(al) + np.diag(be[:-1], 1) + np.diag(be[:-1], -1))
                top = self._firm_modes(w[::-1], Z[:, ::-1], Q, AQ)
                if last is not None and abs(top - last) < max(2e-3 * top, 2e-3):          # a factor of 500 is as good as none
                    return 1.0 / top if top > 2e-3 else math.inf
                last = top
            Q.append(y / be[-1])
            AQ.append(Ay / be[-1])
        w, Z = np.linalg.eigh(np.diag(al) + np.diag(be[:len(al) - 1], 1) + np.diag(be[:len(al) - 1], -1))
        top = self._firm_modes(w[::-1], Z[:, ::-1], Q, AQ)
        return 1.0 / top if top > 2e-3 else math.inf

    def _firm_modes(self, w, Z, Q, AQ):
        """the largest positive 1 / f whose mode does not live in the weak springs, or 0"""
        for m, z in zip(w, Z.T):
            if m <= 0:
                break
            x = (np.column_stack(Q[:len(z)]) @ z).reshape(-1, 3)                 # x . A x = 1
            weak = 0.0
            for r, ks, name in self.springs:
                if name[0] == "drift":
                    y = np.einsum("qi,qic->qc", r.N, x[r.nodes])
                    y = y if r.dir is None else (y @ r.dir)[:, None]
                    weak += ks * float((r.w * r.s) @ (y ** 2).sum(1))
            if weak < 0.5:
                return float(m)
        return 0.0

    def reactions(self, u, case=0):
        """[(name, force on the part, moment about the region's centroid, centroid)] of each support; the walls' pushes of load case number `case` last"""
        out = []
        for r, k, name in self.springs:
            t = -k * np.einsum("qi,qic->qc", r.N, u[r.nodes]) * (r.w * r.s)[:, None]
            if r.dir is not None:
                t = (t @ r.dir)[:, None] * r.dir
            c = r.centroid()
            out.append((name, t.sum(0), np.cross(r.x - c, t).sum(0), c))
        for name in dict.fromkeys(m[3] for m in self.means):
            ms = [m for m in self.means if m[3] == name]
            out.append((name, sum(-k * (g @ u @ e) * e for g, e, k, _, _ in ms), np.zeros(3), ms[0][4]))
        for name in dict.fromkeys(p[4] for p in self.patches):
            ps = [(lam, p) for lam, p in zip(self.pushes[case], self.patches) if p[4] == name]
            f = np.array([-lam * p[2] for lam, p in ps])
            c = sum((lam * p[3] for lam, p in ps), np.zeros(3)) / max(sum(lam for lam, _ in ps), 1e-30)
            out.append((name, f.sum(0), np.cross(np.array([p[3] for _, p in ps]) - c, f).sum(0), c))
        return out

    def von_mises(self, u):
        """node-averaged von Mises at the mesh vertices (x = self.p), and the raw element-corner maximum. Superconvergent patch recovery was tried and dropped: on the coarse mesh it
        flattened the steep gradient beside a washer and read 15 to 25 % LOW, where plain averaging reads a few percent high"""
        p = self.p[self.conn[:, :4]]
        Gi = np.linalg.inv(p[:, 1:] - p[:, :1])
        G = np.concatenate([-Gi.sum(2, keepdims=True), Gi], axis=2)              # (ne, c, a)
        U = u[self.conn]                                                         # (ne, 10, 3)
        sig = np.zeros((6, self.nv))
        cnt = np.bincount(self.conn[:, :4].ravel(), minlength=self.nv).astype(float)
        raw = 0.0
        for k in range(4):
            dN = np.zeros((10, 4))                                               # dN_i/dL_a at corner k: L_k = 1
            for i in range(4):
                dN[i, i] = 3.0 if i == k else -1.0
            for e, (a, b) in enumerate(_E):
                if a == k:
                    dN[4 + e, b] = 4.0
                if b == k:
                    dN[4 + e, a] = 4.0
            g = np.einsum("nid,ia,nca->ndc", U, dN, G, optimize=True)
            e = (g + g.transpose(0, 2, 1)) / 2
            if self.wood:
                q = np.einsum("abcd,ncd->abn", self.C, e, optimize=True)
                s = [q[a, b] for a, b in GR.SIX]
            else:
                tr = self.lam * np.einsum("ncc->n", e)
                s = [2 * self.mu * e[:, i, i] + tr for i in range(3)] + [2 * self.mu * e[:, a, b] for a, b in ((0, 1), (1, 2), (0, 2))]
            raw = max(raw, float(self.worth(s).max()))
            for i in range(6):
                sig[i] += np.bincount(self.conn[:, k], s[i], self.nv)
        self.sig = sig / cnt                                                     # kept for the picture (app/sims.between)
        return self.worth(self.sig), raw

    def worth(self, s):
        """the one figure a stress is judged by: von Mises, or for wood the pull across the grain that uses up as much of it"""
        return GR.worth(s, *self.wood) if self.wood else _vm(s)


def _vm(s):
    return np.sqrt(0.5 * ((s[0] - s[1]) ** 2 + (s[1] - s[2]) ** 2 + (s[2] - s[0]) ** 2) + 3 * (s[3] ** 2 + s[4] ** 2 + s[5] ** 2))


def mesh_size(volume, area, target):
    """Netgen maxh that gives about `target` tets in a body with this volume and surface: n ~ 5.5 V / (h^2 min(h, t)), t = 2 V / A the mean wall. The 5.5 is fitted on the brackets in the tests"""
    t = 2 * volume / area
    h = (5.5 * volume / target) ** (1 / 3)
    return h if h < t else (5.5 * volume / (target * t)) ** 0.5
