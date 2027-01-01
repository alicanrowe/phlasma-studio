"""Small-strain metal plasticity of a 3D solid part: collapse load, plastic strain at the service load, permanent set after unloading. Simulation only, nothing built.

Material: von Mises (J2) yield, associated flow. Isotropic hardening is none (perfectly plastic, the default), linear, or a table of true stress
against plastic strain (flat after its last point); linear kinematic hardening (Prager) can be added. The stress update is the backward-Euler
radial return with its consistent tangent, in closed form for every kind of hardening here.

Element: 10-node tetrahedron, 4 integration points, mid-edge nodes on the CAD surface (solid_common.py). Plastic flow keeps its volume, and a P2 tet
that has to keep it at every integration point gets too stiff near collapse, so the volume change is taken as its element mean (B-bar; the
constant-dilatation idea of Nagtegaal, Parks and Rice 1974). `volumetric="full"` turns that off, for comparison only.

Solution: every step is a convex minimisation, solved by Newton with a line search and step halving. The load path is followed under WORK CONTROL:
the work of the load pattern, f . u, is prescribed and the load factor comes out of the solve, so a limit load shows as a plateau and not as
"did not converge". The load factor reported is always one at which equilibrium was reached with no point above yield, so it never exceeds the limit load
of the mesh (lower-bound theorem). A run that stops converging before a plateau keeps its last converged factor and is marked unsolved.

A limit load on a mesh converges from ABOVE (unsafe side): plastic_check solves at least two meshes and moves each value to the unsafe side by the change between them.
Units mm, N, MPa. Loads all grow together from zero. Small strains and displacements: the shape does not change, so buckling is screened separately."""
import json
import math
import os

import numpy as np
import scipy.sparse as sp
from scipy.linalg.blas import dsyrk, dtrsm
from scipy.linalg.lapack import dpotrf, dtrtrs
from scipy.sparse.linalg import splu

from . import solid_common as SC
from . import solid_fea as SF

LABEL = SF.LABEL
PlasticError = SC.SolidError

TOL = 1e-6                  # MY CHOICE: |internal - external force| over the largest |external force| of the run, free dofs
MAX_NEWTON = 30             # MY CHOICE: then the step is halved
MAX_HALVINGS = 6            # MY CHOICE
MIN_STEP = 0.01             # MY CHOICE: of the displacement so far; smaller steps only crawl
MAX_STEPS = 80              # MY CHOICE
REGULAR = 1e-6              # share of the elastic tangent mixed into the Newton matrix (not into the equations): keeps it invertible on a plateau
PLATEAU = 0.002             # MY CHOICE: collapse = the load rises by less than 0.2 % of the elastic slope ...
PLATEAU_SPAN = 0.25         # ... over a stretch in which the displacement grows by at least a quarter of the elastic displacement at that load
MAX_STRETCH = 200.0         # MY CHOICE: give up looking for a plateau at 200 x the elastic displacement
CURVED_VOIGT = np.array([1.0, 1, 1, 0, 0, 0])
MAX_CG = 60
PCG_ITERS = 20              # an old factor is used as preconditioner up to this many steps, then the matrix is factorised again
DIRECT_MAX_SEPARATOR = 4500 # MY CHOICE: dofs in the largest separator; above it CG with pyamg is used
ELASTIC_TOL = 1e-6
CHUNK = 3000
ORDER = 5                   # quadrature order (15 points, all weights positive)
VOLUMETRIC = ("linear", "mean", "full")

DEFAULT_COLLAPSE = 1.5      # MY CHOICE, labelled as a default in the row: not a standard
MAX_STRAIN = 0.05           # MY CHOICE: small-strain theory is not used above 5 % plastic strain
MAX_DISPLACEMENT = 0.1      # MY CHOICE: of the part size
MAX_MESH_CHANGE = 0.05      # brief: 5 % between the last two meshes
CAP = 1.3                   # the path is followed to 1.3 x the collapse factor asked for, unless the plateau comes first or trace_to_collapse is set
MAX_MESHES, MAX_ADAPT_DOFS = 4, 90000
MIN_MORE_TETS, HOT_RATIO = 1.5, 0.85
MAX_HELD = 0.5              # MY CHOICE: a spec that holds more than half of the surface has tested the support, not the part
TINY_STRAIN = 1e-9


# ---------------------------------------------------------------- material
class Material:
    """sy(p) piecewise linear: points p_k, s_k and a slope after the last one; kinematic modulus C (d stress / d plastic strain in tension)."""

    def __init__(self, E, nu, sy, hardening=0.0, table=None, kinematic=0.0):
        if not (E > 0 and -1 < nu < 0.5 and sy > 0):
            raise ValueError("solid_plastic: needs E > 0, -1 < nu < 0.5 and a yield stress > 0")
        if hardening < 0 or kinematic < 0:
            raise ValueError("solid_plastic: softening (a negative hardening modulus) is not supported")
        self.E, self.nu, self.sy = float(E), float(nu), float(sy)
        self.G, self.K = E / (2 * (1 + nu)), E / (3 * (1 - 2 * nu))
        if table is not None:
            t = np.asarray(table, float)
            if t.ndim != 2 or t.shape[1] != 2 or len(t) < 2 or not np.isfinite(t).all():
                raise ValueError("solid_plastic: the hardening table needs at least two rows [plastic strain, true stress]")
            if t[0, 0] != 0 or np.any(np.diff(t[:, 0]) <= 0) or np.any(np.diff(t[:, 1]) < 0) or t[0, 1] <= 0:
                raise ValueError("solid_plastic: hardening table: plastic strain must start at 0 and increase, stress must not fall")
            self.p, self.s = t[:, 0], t[:, 1]
            self.h = np.r_[np.diff(self.s) / np.diff(self.p), 0.0]
            self.sy = float(self.s[0])
        else:
            self.p, self.s, self.h = np.zeros(1), np.array([self.sy]), np.array([float(hardening)])
        self.C = float(kinematic)
        self.unbounded = bool(self.h[-1] > 0 or self.C > 0)  # no limit load: the load can always grow
        m = CURVED_VOIGT
        self.De = self.K * np.outer(m, m) + 2 * self.G * (np.diag([1, 1, 1, .5, .5, .5]) - np.outer(m, m) / 3)

    def flow(self, p):
        """yield stress at accumulated plastic strain p, and its slope"""
        k = np.clip(np.searchsorted(self.p, p, side="right") - 1, 0, len(self.p) - 1)
        return self.s[k] + self.h[k] * (p - self.p[k]), self.h[k]

    def update(self, eps, ep, p):
        """backward Euler from plastic strain ep (engineering shear) and p to total strain eps: (stress, new ep, new p, tangent data)"""
        G = self.G
        tr = eps[..., 0] + eps[..., 1] + eps[..., 2]
        e = eps - ep
        half = np.array([1, 1, 1, .5, .5, .5])
        s = 2 * G * half * e
        s[..., :3] -= 2 * G * tr[..., None] / 3  # plastic strain has no trace
        xi = s - (2 * self.C / 3) * half * ep
        norm = np.sqrt((xi[..., :3] ** 2).sum(-1) + 2 * (xi[..., 3:] ** 2).sum(-1))
        q = math.sqrt(1.5) * norm
        y, _ = self.flow(p)
        yields = q > y * (1 + 1e-12)
        dp, slope = np.zeros_like(q), np.zeros_like(q)
        if yields.any():
            qy, py, a = q[yields], p[yields], 3 * G + self.C
            # g(new p) = q - a (new p - p) - sy(new p) falls strictly: the piece holding its zero is the last one whose start still has g > 0
            k = np.zeros(len(qy), dtype=np.int64)
            for j in range(1, len(self.p)):
                k[qy - a * (self.p[j] - py) - self.s[j] > 0] = j
            d = (qy - self.s[k] - self.h[k] * (py - self.p[k])) / (a + self.h[k])
            dp[yields], slope[yields] = d, self.h[k]
        n = xi / np.maximum(norm, 1e-300)[..., None]
        flow = math.sqrt(1.5) * dp[..., None] * n
        stress = s - 2 * G * flow
        stress[..., :3] += self.K * tr[..., None]
        ep2 = ep + flow * np.array([1, 1, 1, 2, 2, 2])
        theta = 1 - 3 * G * dp / np.maximum(q, 1e-300)
        bar = np.where(yields, 1 / (1 + (slope + self.C) / (3 * G)) - (1 - theta), 0.0)
        return stress, ep2, p + dp, (yields, theta, bar, n)

    def tangent(self, data, mix=REGULAR):
        """consistent tangent (..., 6, 6) for strains with engineering shear"""
        _, theta, bar, n = data
        m = CURVED_VOIGT
        dev = np.diag([1, 1, 1, .5, .5, .5]) - np.outer(m, m) / 3
        D = self.K * np.outer(m, m) + (2 * self.G * theta)[..., None, None] * dev - (2 * self.G * bar)[..., None, None] * (n[..., :, None] * n[..., None, :])
        return (1 - mix) * D + mix * self.De


def von_mises(s):
    return np.sqrt(0.5 * ((s[..., 0] - s[..., 1]) ** 2 + (s[..., 1] - s[..., 2]) ** 2 + (s[..., 2] - s[..., 0]) ** 2) + 3 * (s[..., 3:] ** 2).sum(-1))


# ---------------------------------------------------------------- linear solver
class NotDefinite(RuntimeError):
    pass


class _Factor:
    """multifrontal factorisation of [[A, B'], [B, -C]] with A and C positive definite (A alone: plain Cholesky), in nested-dissection order. Such a
    quasi-definite matrix has a factor L D L' with D = +-1 for EVERY ordering (Vanderbei 1995), so no pivoting is needed. Each block holds its
    displacements first, then its pressures. Same scheme as solid_buckling._Cholesky, with a sign."""

    def __init__(self, A, sizes, children):
        """A: csr with sorted indices; sizes: (displacements, pressures) per block; children: blocks whose update goes into this one"""
        self.n, self.parts = A.shape[0], []
        local, update, s = np.zeros(self.n, dtype=np.int64), {}, 0
        for k, ((nu, npr), below) in enumerate(zip(sizes, children)):
            size = int(nu + npr)
            e = s + size
            lo, hi = A.indptr[s], A.indptr[e]
            col = A.indices[lo:hi].astype(np.int64)
            row = np.repeat(np.arange(size), np.diff(A.indptr[s:e + 1]))
            use = col >= s
            kids = [update.pop(c) for c in below]
            rest = np.unique(np.concatenate([col[col >= e]] + [i[i >= e] for i, _ in kids]))
            m = size + len(rest)
            local[s:e] = np.arange(size)
            local[rest] = size + np.arange(len(rest))
            F = np.zeros((m, m), order="F")  # lower triangle is used
            F[local[col[use]], row[use]] = A.data[lo:hi][use]
            for i, S in kids:
                q = local[i]
                F[np.ix_(q, q)] += S
            at = 0
            for part, sign in ((int(nu), 1.0), (int(npr), -1.0)):
                if not part:
                    continue
                b = at + part
                L, info = dpotrf(sign * F[at:b, at:b], lower=1, clean=1)
                if info != 0:
                    raise NotDefinite(f"pivot {s + at + info} of {self.n} has the wrong sign")
                L21 = dtrsm(sign, L, F[b:, at:b], side=1, lower=1, trans_a=1) if b < m else np.zeros((0, part))
                if b < m:
                    F[b:, b:] = dsyrk(-sign, L21, beta=1.0, c=F[b:, b:], lower=1)
                self.parts.append((s + at, s + b, np.concatenate([np.arange(s + b, e), rest]), L, L21, sign))
                at = b
            update[k] = (rest, F[size:, size:])
            s = e

    def solve(self, b):
        x = np.array(b, float)
        for s, e, rest, L, L21, sign in self.parts:
            x[s:e] = dtrtrs(L, x[s:e], lower=1)[0]
            if len(rest):
                x[rest] -= L21 @ x[s:e]
        for s, e, rest, L, L21, sign in reversed(self.parts):
            y = sign * x[s:e]
            if len(rest):
                y -= x[rest] @ L21
            x[s:e] = dtrtrs(L, y, lower=1, trans=1)[0]
        return x


class _Linear:
    """solves with the changing Newton matrix. The unknown pressures of volumetric="linear" are eliminated together with the displacements; what is
    solved is the displacement equation, by CG with the newest useful factor as preconditioner (one step when it is fresh). Above DIRECT_MAX_SEPARATOR:
    CG with a pyamg hierarchy of the elastic matrix."""

    def __init__(self, K, free, X, volume=None):
        from . import solid_buckling as SB
        N = K.shape[0]
        node = sp.csr_matrix((np.ones(N), (np.arange(N), np.arange(N) // 3)), shape=(N, N // 3))
        pat = sp.csr_matrix((np.ones(K.nnz), K.indices, K.indptr), shape=K.shape)
        order, sep, blocks = SB._nested_dissection((node.T @ pat @ node).tocsr(), X[:, ::3].T)
        self.direct = 3 * sep <= DIRECT_MAX_SEPARATOR
        free_node = np.zeros(N, bool)
        free_node[free] = True
        G, M, self.Mlu, self.bulk, self.Kv = volume or (None,) * 5
        nv = G.shape[0] if volume else 0
        q, sizes, s = [], [], 0
        for count, _ in blocks:
            nodes = order[s:s + count]
            s += count
            u = (3 * nodes[:, None] + np.arange(3)).ravel()
            u, pr = u[free_node[u]], nodes[nodes < nv]  # vertex nodes come first in the P2 numbering
            q += [u, N + pr]
            sizes.append((len(u), len(pr)))
        q = np.concatenate(q)
        self.sizes, self.children = sizes, [below for _, below in blocks]
        self.nu = q < N  # places of the displacements
        self.q = q[self.nu]
        if volume:
            G, M = G.tocsr(), M.tocsr()
            self.const = np.concatenate([G.data, -M.data / self.bulk])
            tags = np.arange(1, K.nnz + len(self.const) + 1, dtype=float)
            tK = sp.csr_matrix((tags[:K.nnz], K.indices, K.indptr), shape=K.shape)
            tG = sp.csr_matrix((tags[K.nnz:K.nnz + G.nnz], G.indices, G.indptr), shape=G.shape)
            tM = sp.csr_matrix((tags[K.nnz + G.nnz:], M.indices, M.indptr), shape=M.shape)
            tag = sp.bmat([[tK, tG.T], [tG, tM]], format="csr")
            self.Gq = G[:, self.q].tocsr()
            self.GqT = self.Gq.T.tocsr()
        else:
            self.const = np.zeros(0)
            tag = sp.csr_matrix((np.arange(1, K.nnz + 1, dtype=float), K.indices, K.indptr), shape=K.shape)

        def picked(t, i):
            t = t[i][:, i].tocsr()
            t.sort_indices()
            return t.data.astype(np.int64) - 1, t.indices, t.indptr
        self.full = picked(tag, q)
        self.only_u = picked(sp.csr_matrix((np.arange(1, K.nnz + 1, dtype=float), K.indices, K.indptr), shape=K.shape), self.q)
        self.L = self.prec = None
        self.patience, self.factorisations, self.iterations = PCG_ITERS, 0, 0
        self.kind = "multifrontal Cholesky, nested dissection" if self.direct else "CG with pyamg smoothed aggregation of the elastic matrix"
        self.K0 = K
        self.set(K)
        if not self.direct:
            import pyamg
            A = self.A if not volume else (self.A + self.Kv[self.q][:, self.q]).tocsr()
            A.sort_indices()
            self.prec = pyamg.smoothed_aggregation_solver(A, B=SB._rigid_modes(self.q % 3, X[:, self.q]), max_coarse=2000).aspreconditioner()

    def set(self, K):
        """K: the displacement matrix (without the volume term when that is projected)"""
        take, ind, ptr = self.only_u
        self.K, self.fresh = K, False
        self.A = sp.csr_matrix((K.data[take], ind, ptr), shape=(len(self.q),) * 2)

    def _factor(self):
        take, ind, ptr = self.full
        n = len(ptr) - 1
        for mix in (0.0, 1e-4, 1e-2):  # a mechanism can leave the matrix singular to round-off; some elastic stiffness in it costs steps, not accuracy
            try:
                data = np.concatenate([self.K.data if not mix else (1 - mix) * self.K.data + mix * self.K0.data, self.const])
                self.L = _Factor(sp.csr_matrix((data[take], ind, ptr), shape=(n, n)), self.sizes, self.children)
                break
            except NotDefinite as e:
                why = e
            except MemoryError as e:
                raise PlasticError("factorisation: not enough memory") from e
        else:
            raise PlasticError(f"factorisation failed ({why}): part not held") from why
        self.fresh = True
        self.factorisations += 1

    def _times(self, v):
        y = self.A @ v
        return y if self.bulk is None else y + self.bulk * (self.GqT @ self.Mlu.solve(self.Gq @ v))

    def _back(self, r):
        if not self.direct:
            return self.prec.matvec(r)
        b = np.zeros(len(self.nu))
        b[self.nu] = r
        return self.L.solve(b)[self.nu]

    def __call__(self, b, rtol=1e-8):
        """b: list of full vectors, rtol: one tolerance or one each; returns full vectors, zero at held dofs"""
        out = []
        for v, tol in zip(b, np.broadcast_to(rtol, len(b))):
            r = v[self.q]
            x = np.zeros(len(v))
            if r.any():
                x[self.q] = self._one(r, float(tol))
            out.append(x)
        return out

    def _cg(self, r, rtol, most):
        """(solution, converged)"""
        x, res = np.zeros_like(r), r.copy()
        stop, z = rtol * np.linalg.norm(r), self._back(r)
        d, rz = z.copy(), float(r @ z)
        for _ in range(most):
            Ad = self._times(d)
            dAd = float(d @ Ad)
            if not (dAd > 0 and rz > 0):
                break
            al = rz / dAd
            x += al * d
            res -= al * Ad
            self.iterations += 1
            if np.linalg.norm(res) <= stop:
                return x, True
            z = self._back(res)
            new = float(res @ z)
            d, rz = z + new / rz * d, new
        return x, False

    def _one(self, r, rtol):
        if not self.direct:
            x, ok = self._cg(r, rtol, 2000)
            if not ok:
                raise PlasticError("the iterative linear solver stalled: use a larger maxh_mm, or symmetry")
            return x
        if self.L is not None and not self.fresh:
            x, ok = self._cg(r, rtol, PCG_ITERS)
            if ok:
                return x
        if not self.fresh:
            self._factor()
        x, ok = self._cg(r, rtol, MAX_CG)
        if not ok and np.linalg.norm(self._times(x) - r) > 0.1 * np.linalg.norm(r):
            raise PlasticError("the linear solver stalled")
        return x


# ---------------------------------------------------------------- model
class State:
    """a converged point of the path"""
    __slots__ = ("u", "ep", "p", "lam", "stress")

    def __init__(self, u, ep, p, lam, stress):
        self.u, self.ep, self.p, self.lam, self.stress = u, ep, p, lam, stress


class PlasticModel(SF.Model):
    def __init__(self, mesh, material, volumetric="linear"):
        super().__init__(mesh["points"], mesh["tets"], mesh.get("faces"), mesh.get("face_ids"))
        from skfem import Basis, ElementTetP2
        if volumetric not in VOLUMETRIC:
            raise ValueError("solid_plastic: volumetric must be linear, mean or full")
        self.mat, self.straightened, self.curved = material, 0, bool(mesh.get("mid"))
        if self.curved:
            self.mesh, self.straightened = SC.curve_mesh(self.mesh, mesh["mid"])
            self.basis = Basis(self.mesh, self.elem, intorder=2)
        b = Basis(self.mesh, ElementTetP2(), intorder=ORDER)
        self.w = np.asarray(b.dx)  # elements x points
        if not self.w.min() > 0:
            raise PlasticError("an element of the mesh is folded: use a smaller maxh_mm")
        self.nodes = b.element_dofs.T  # elements x 10; vector dof = 3 node + component
        g = np.stack([np.broadcast_to(np.asarray(b.basis[i][0].grad), (3, *self.w.shape)) for i in range(10)])  # 10, 3, ne, nq
        g = g.transpose(2, 3, 0, 1)
        ne, nq = self.w.shape
        L = np.vstack([1 - b.X.sum(0), b.X]).T  # nq x 4 barycentric
        B = np.zeros((ne, nq, 6, 30))
        for a in range(3):
            B[:, :, a, a::3] = g[..., a]
        for k, (a, c) in enumerate(((0, 1), (1, 2), (2, 0))):
            B[:, :, 3 + k, a::3], B[:, :, 3 + k, c::3] = g[..., c], g[..., a]
        flat = g.reshape(ne, nq, 30)  # volume change per unit dof
        mean = np.einsum("eqk,eq->ek", flat, self.w) / self.w.sum(1)[:, None]
        if volumetric == "mean":
            B[:, :, :3] += (mean[:, None] - flat)[:, :, None] / 3
        elif volumetric == "linear":
            B[:, :, :3] -= flat[:, :, None] / 3  # the volume change comes from the projection below
        self.B, self.linear = B, volumetric == "linear"
        self.dofs = (3 * self.nodes[:, :, None] + np.arange(3)).reshape(ne, 30)
        nn = self.basis.N // 3
        key = (self.nodes[:, :, None].astype(np.int64) * nn + self.nodes[:, None, :]).ravel()
        uniq, self._slot = np.unique(key, return_inverse=True)
        self._slot = self._slot.ravel()
        self._nblock = len(uniq)
        self._bcol = uniq % nn
        self._bptr = np.r_[0, np.cumsum(np.bincount(uniq // nn, minlength=nn))]
        self._corner = np.linalg.pinv(L)  # linear field through the integration points -> element corners
        self.Ke = self._element_stiffness(np.arange(ne), np.broadcast_to(material.De, (ne, nq, 6, 6)))
        self.volume, self.iterations = None, 0
        if self.linear:
            # volume change = the L2 projection of div u on continuous linear functions N_a: G u = integral N_a div u, M = integral N_a N_b
            t, nv = self.mesh.t[:4].T, self.mesh.nvertices
            self.N, self.t4 = L, t
            Ge, Me = np.einsum("qa,eqk,eq->eak", L, flat, self.w), np.einsum("qa,qb,eq->eab", L, L, self.w)
            Gm = sp.csr_matrix((Ge.ravel(), (np.repeat(t, 30, axis=1).ravel(), np.tile(self.dofs, (1, 4)).ravel())), shape=(nv, self.basis.N))
            Mm = sp.csc_matrix((Me.ravel(), (np.repeat(t, 4, axis=1).ravel(), np.tile(t, (1, 4)).ravel())), shape=(nv, nv))
            rest = flat - mean[:, None]  # stand-in for it in the pyamg hierarchy, element by element
            V = self.w.sum(1)
            Kv = material.K * V[:, None, None] * mean[:, :, None] * mean[:, None] + 0.3 * material.G * np.einsum("eqi,eqj,eq->eij", rest, rest, self.w, optimize=True)
            self.volume = Gm, Mm, splu(Mm, permc_spec="MMD_AT_PLUS_A"), material.K, self._matrix(Kv)

    def _element_stiffness(self, idx, D):
        out = np.empty((len(idx), 30, 30))
        for a in range(0, len(idx), CHUNK):
            i = idx[a:a + CHUNK]
            B = self.B[i]
            DB = np.matmul(D[a:a + CHUNK] * self.w[i][..., None, None], B)
            out[a:a + CHUNK] = np.matmul(B.reshape(len(i), -1, 30).transpose(0, 2, 1), DB.reshape(len(i), -1, 30))
        return out

    def _matrix(self, Ke):
        blocks = Ke.reshape(-1, 10, 3, 10, 3).transpose(0, 1, 3, 2, 4).reshape(-1, 9)
        data = np.stack([np.bincount(self._slot, blocks[:, k], self._nblock) for k in range(9)], axis=1).reshape(-1, 3, 3)
        return sp.bsr_matrix((data, self._bcol, self._bptr), shape=(self.basis.N,) * 2).tocsr()

    def strain(self, u):
        e = np.matmul(self.B.reshape(len(self.w), -1, 30), u[self.dofs][..., None]).reshape(*self.w.shape, 6)
        if self.linear:
            th = self.volume[2].solve(self.volume[0] @ u)[self.t4]
            e[..., :3] += (th @ self.N.T)[..., None] / 3
        return e

    def internal(self, stress):
        """nodal forces of a stress field"""
        fe = np.matmul((stress * self.w[..., None]).reshape(len(self.w), 1, -1), self.B.reshape(len(self.w), -1, 30))[:, 0]
        out = np.bincount(self.dofs.ravel(), fe.ravel(), self.basis.N)
        if self.linear:
            pr = (stress[..., :3].sum(-1) * self.w / 3) @ self.N
            out += self.volume[0].T @ self.volume[2].solve(np.bincount(self.t4.ravel(), pr.ravel(), self.mesh.nvertices))
        return out

    def tangent_matrix(self, data):
        """Newton matrix (volumetric="linear": without its volume part, which never changes); only elements that yield are computed again"""
        pl = np.nonzero(data[0].any(axis=1))[0]
        if not len(pl):
            return self.K0
        new = self.Ke.copy()
        new[pl] = self._element_stiffness(pl, self.mat.tangent(tuple(d[pl] for d in data)))
        return self._matrix(new)

    # ------------------------------------------------------------ set-up
    def start(self):
        """factorise the elastic problem; returns the elastic displacement at load factor 1 (None without loads)"""
        if not self.fixed:
            raise ValueError("solid_plastic: nothing is fixed; the part would float")
        from . import solid_buckling as SB
        D = np.array(sorted(self.fixed), dtype=np.int64)
        X = self.basis.doflocs
        R = SB._rigid_modes(D % 3, (X[:, D] - X.mean(axis=1, keepdims=True)) / self.scale)
        if np.linalg.matrix_rank(R, tol=1e-6) < 6:
            raise ValueError("solid_plastic: the fixes leave the part free to move as a rigid body")
        self.D = D
        mask = np.ones(self.basis.N, bool)
        mask[D] = False
        self.free = np.nonzero(mask)[0]
        self.K0 = self._matrix(self.Ke)
        self.lin = _Linear(self.K0, self.free, X, self.volume)
        self.f_free = np.where(mask, self.f, 0.0)
        self.fnorm = float(np.linalg.norm(self.f_free))
        self.ref = 1.0
        if self.fnorm == 0:
            return None
        u, = self.lin([self.f_free])
        rel = np.linalg.norm((self.internal(self.strain(u) @ self.mat.De) - self.f)[self.free]) / self.fnorm
        if not rel < ELASTIC_TOL:
            raise PlasticError(f"elastic solve did not converge (relative residual {rel:.1e})")
        self.u_el, self.c = u, float(self.f_free @ u)
        if not (math.isfinite(self.c) and self.c > 0):
            raise PlasticError("elastic solve gave no positive work")
        return u

    def virgin(self):
        z = np.zeros((*self.w.shape, 6))
        return State(np.zeros(self.basis.N), z, np.zeros(self.w.shape), 0.0, z.copy())

    # ------------------------------------------------------------ one step
    def step(self, old, lam=None, work=None, held=None, guess=None):
        """equilibrium from the converged state `old` at a given load factor, or at a given work f . u (then the factor is an unknown), with the
        held dofs at `held` (full vector, default 0). Raises PlasticError when Newton fails."""
        f, free = self.f_free, self.free
        u = np.array(old.u if guess is None else guess)
        u[self.D] = 0.0 if held is None else held[self.D]
        now = old.lam if lam is None else lam
        ref = max(self.ref * self.fnorm, 1e-300)
        for it in range(MAX_NEWTON):
            stress, ep, p, data = self.mat.update(self.strain(u), old.ep, old.p)
            fi = self.internal(stress)
            self.iterations += 1
            gap = 0.0
            if work is not None:
                gap = abs(float(f @ u) - work) / max(abs(work), 1e-300)
                if it == 0:
                    now = float(fi[free] @ f[free]) / self.fnorm ** 2
            size = ref if held is None else max(ref, float(np.linalg.norm(fi)))
            r = now * f - fi
            r[self.D] = 0.0
            err = float(np.linalg.norm(r)) / size
            if not math.isfinite(err):
                raise PlasticError("the solution is not finite")
            if err < TOL and gap < 1e-9 and it > 0:
                return State(u, ep, p, now, stress)
            self.lin.set(self.tangent_matrix(data))
            tol = min(1e-3, max(1e-8, 0.03 * err)) if it else 1e-5
            if work is None:
                d, = self.lin([r], tol)
                new = now
            else:  # r balances the last factor, so x only has to carry its change
                x, y = self.lin([f, r], [min(tol, 1e-4), tol])
                new = now + (work - float(f @ u) - float(f @ y)) / float(f @ x)
                d = (new - now) * x + y
            # line search on the slope of the convex potential along d; for work control inside the plane of constant work
            s = 1.0
            if gap < 1e-9:
                g0 = -float((new * f - fi) @ d)
                if g0 < 0:
                    lo, hi, glo, ghi = 0.0, None, g0, 0.0
                    for _ in range(8):
                        fs = self.internal(self.mat.update(self.strain(u + s * d), old.ep, old.p)[0])
                        g = float((fs - new * f) @ d)
                        if abs(g) <= 0.5 * abs(g0) or (g < 0 and hi is None):
                            break
                        if g > 0:
                            hi, ghi = s, g
                        else:
                            lo, glo = s, g
                        t = lo + (hi - lo) * glo / (glo - ghi)
                        s = min(max(t, lo + 0.1 * (hi - lo)), hi - 0.1 * (hi - lo))
            u = u + s * d
            now = now + s * (new - now) if it else new
        raise PlasticError(f"Newton did not converge in {MAX_NEWTON} steps (residual {err:.1e})")

    def to_load(self, old, lam, parts=1):
        """load control to exactly `lam`, halving the step on failure; lam must be a load the part can carry"""
        todo, done = [old.lam + (lam - old.lam) * (k + 1) / parts for k in range(parts)], old
        halvings = 0
        while todo:
            try:
                done = self.step(done, lam=todo[0], guess=done.u + (todo[0] - done.lam) * self.u_el)
                todo.pop(0)
            except PlasticError:
                halvings += 1
                if halvings > MAX_HALVINGS:
                    raise
                todo.insert(0, 0.5 * (done.lam + todo[0]))
        return done

    def peak_mises(self, stress):
        """largest von Mises stress at integration points and, by the linear field through them, at element corners"""
        c = np.einsum("cq,eqi->eci", self._corner, stress)
        return max(float(von_mises(stress).max()), float(von_mises(c).max()))

    def corner_max(self, p):
        """elementwise largest plastic strain, the linear field through the integration points taken out to the corners (surface values)"""
        return np.maximum(p.max(1), (p @ self._corner.T).max(1))

    def first_yield(self):
        """load factor at which the first integration point reaches yield"""
        self.el_stress = self.strain(self.u_el) @ self.mat.De
        return self.mat.sy / max(float(von_mises(self.el_stress).max()), 1e-300)

    def trace(self, cap=math.inf, marks=(), strain_cap=None, log=None):
        """follow the load up to `cap` or to the plateau. Returns dict(curve [(f.u / c, factor)], states {mark: State}, end: "plateau" | "cap" | "strain" | "unsolved", last: State).
        marks: load factors at which the exact state is wanted. strain_cap: stop when the element-mean plastic strain reaches it (hardening has no plateau)."""
        ly = self.first_yield()
        self.ref = 1.0
        marks = sorted(marks)
        states, c = {}, self.c
        zero = self.virgin()

        def elastic(lam):
            return State(lam * self.u_el, zero.ep, zero.p, lam, lam * self.el_stress)
        for m in marks:
            if m <= ly:
                states[m] = elastic(m)
        curve = [(0.0, 0.0)]
        if cap <= ly:
            curve.append((cap, cap))
            return {"curve": curve, "states": states, "end": "cap", "last": elastic(cap), "first_yield": ly, "why": None}
        cur = elastic(ly)
        curve.append((ly, ly))
        dW, last, end, why, halvings = 0.15 * ly, self.u_el, None, None, 0
        for _ in range(MAX_STEPS):
            self.ref = max(self.ref, cur.lam)
            W = curve[-1][0]
            n0 = self.iterations
            try:
                new = self.step(cur, work=(W + dW) * c, guess=cur.u + last * (dW * c / float(self.f_free @ last)))
            except PlasticError as e:
                halvings += 1
                if halvings > MAX_HALVINGS or dW < MIN_STEP * W:
                    end, why = "unsolved", str(e)
                    break
                dW *= 0.5
                continue
            used = self.iterations - n0
            for m in marks:
                if m not in states and cur.lam < m <= new.lam:
                    states[m] = self.to_load(cur, m)
            slope = (new.lam - cur.lam) / dW
            curve.append((W + dW, new.lam))
            last = new.u - cur.u
            cur = new
            if log:
                log("solid_plastic_step", factor=round(cur.lam, 5), stretch=round(W + dW, 4), slope=round(slope, 5), newton=used)
            if cur.lam >= cap:
                end = "cap"
                break
            if slope < PLATEAU and dW >= PLATEAU_SPAN * cur.lam:
                end = "plateau"
                break
            if strain_cap and float(np.average(cur.p, axis=1, weights=None).max()) >= strain_cap:
                end = "strain"
                break
            if W + dW > MAX_STRETCH * cur.lam:
                end, why = "unsolved", f"no plateau within {MAX_STRETCH:g} x the elastic displacement"
                break
            halvings = max(0, halvings - 1)
            if used <= 8:
                dW *= 1.6
            elif used > 15:
                dW *= 0.7
            dW = min(dW, max(1.0 * W, 0.1 * ly))
        else:
            end, why = "unsolved", f"no plateau in {MAX_STEPS} steps"
        return {"curve": curve, "states": states, "end": end, "last": cur, "first_yield": ly, "why": why}

    def reactions(self, state):
        return self.internal(state.stress) - state.lam * self.f


def run(geometry=None, maxh=None, fixes=(), loads=(), material=None, mesh=None, volumetric="linear", grading=0.3, curvature=1.0):
    """mesh, fix, load and factorise the elastic problem. material: a Material. Returns the PlasticModel, ready for trace()."""
    if mesh is None:
        mesh = SC.mesh_curved(geometry, maxh, grading, curvature)
    M = PlasticModel(mesh, material, volumetric)
    for fx in fixes:
        M.fix(**fx)
    for ld in loads:
        M.load(**ld)
    M.start()
    return M
