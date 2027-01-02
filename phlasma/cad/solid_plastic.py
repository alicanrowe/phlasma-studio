"""Small-strain metal plasticity of a 3D solid part: collapse load, plastic strain at the service load, permanent set after unloading. Simulation only, nothing built.

Material: von Mises (J2) yield, associated flow. Isotropic hardening is none (perfectly plastic, the default), linear, or a table of true stress
against plastic strain (flat after its last point); linear kinematic hardening (Prager) can be added. The stress update is the backward-Euler
radial return with its consistent tangent, in closed form for every kind of hardening here.

Element: 10-node tetrahedron, mid-edge nodes on the CAD surface (solid_common.py), 15 integration points, and a continuous linear pressure at the corner nodes
(Taylor-Hood P2/P1, `volumetric="linear"`). Plastic flow keeps its volume, and a plain P2 tet that has to do so at every point is too stiff near collapse: 12 % too
strong on a coarse deep-notched bar, 3.5 % with the linear pressure. Two other forms are kept for comparison only: "full" (plain P2) and "mean" (element-mean
volume change, B-bar), which lets thin plates bend almost for free (20 % too weak). Four integration points, the usual choice, put a thin plate 5 % too high.

Solution: every step is a convex minimisation, solved by Newton with a line search and step halving. The load path is followed under WORK CONTROL:
the work of the load pattern, f . u, is prescribed and the load factor comes out of the solve, so a limit load shows as a plateau and not as
"did not converge". The load factor reported is always one at which equilibrium was reached with no point above yield, so it never exceeds the limit load
of the mesh (lower-bound theorem). A run that stops converging before a plateau keeps its last converged factor and is marked unsolved.

A limit load on a mesh converges from ABOVE (unsafe side): plastic_check solves at least two meshes and moves each value to the unsafe side by the change between them.
Units mm, N, MPa. Loads all grow together from zero.

Shape changes: that collapse load belongs to the unchanged shape. Axial load makes bending grow, so when linear buckling is within 10 x the collapse load the part is solved again
with equilibrium on the deformed shape (SecondOrder) and an initial bow in the shape of the buckling mode; the lowest answer counts. Strains stay small there too."""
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
TRACE = np.array([1.0, 1, 1, 0, 0, 0])
MAX_CG = 60
PCG_ITERS = 20              # an old factor is used as preconditioner up to this many steps, then the matrix is factorised again
DIRECT_MAX_SEPARATOR = 4500 # MY CHOICE: dofs in the largest separator; above it CG with pyamg is used
ELASTIC_TOL = 1e-6
CHUNK = 3000
ORDER = 5                   # quadrature order (15 points, all weights positive)
VOLUMETRIC = ("linear", "mean", "full")

DEFAULT_COLLAPSE = 1.75     # MY CHOICE, labelled as a default in the row: a little above the two rules read, AISC 360-16 (1.67 on yielding) and EN 13445-3 Annex B
#                             (1.5 in all on a limit load, and yield cut by sqrt(3) / 2 when von Mises is used: 1.73); sources in docs/benchmarks/solid_plastic.md
MAX_STRAIN = 0.05           # MY CHOICE: small-strain theory is not used above 5 % plastic strain
MAX_DISPLACEMENT = 0.1      # MY CHOICE: of the part size
MAX_MESH_CHANGE = 0.05      # brief: 5 % between the last two meshes
CAP = 1.3                   # the path is followed to 1.3 x the collapse factor asked for, unless the plateau comes first or trace_to_collapse is set
MAX_MESHES, MAX_ADAPT_DOFS = 4, 90000
MIN_MORE_TETS, HOT_RATIO = 1.5, 0.85
MAX_HELD = 0.5              # MY CHOICE: a spec that holds more than half of the surface, or puts more than half of a load on a support, has tested the support, not the part
TINY_STRAIN = 1e-9
NEAR = 10.0                 # elastic buckling below 10 x the collapse load of the unchanged shape: the collapse load is solved on the bent shape
SHAPE_LOSS = 1.5            # above that: 1 / (1 / collapse + 1.5 / buckling). Against beam-columns integrated on the bent shape 1.06 to 1.40 is needed (Merchant-Rankine has 1)
NEAR_SERVICE = 50.0         # strain and set limits: second-order state when buckling is below 50 x the service load and yield is near
IMPERFECTION = 1 / 500      # of the part size, in the shape of the lowest buckling mode: the erection tolerance of AISC 360-16 (commentary C2.2 and App. 1); a bow of 1/1000 is usual there
STRAIN_SETTLED = 0.2        # MY CHOICE: a plastic strain that still changes by more than 20 % between the last two meshes is not judged
STRAIN_SHIFT = 3            # and a settled one is raised by 3 x its change: with meshes 1.3 to 1.5 x finer, what is left of a first-order error is 2 to 3.3 x the last change
HIGH_YIELD = 2500.0         # MY CHOICE: MPa, about the strongest maraging steels
CORNER_IDLE = 0.2           # MY CHOICE: a sharp inside corner stressed below 20 % of yield is left out
RESOLVE = 0.004             # MY CHOICE: the second-order load is raised until steps of 0.4 % fail
MAX_CLIMB = 80
MAX_TETS = 80000            # MY CHOICE: about 2 GB for the strain matrices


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
        m = TRACE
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
        m = TRACE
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
    displacements first, then its pressures. Same scheme as solid_buckling._Cholesky, with a sign. any_sign: a front whose pivots have the wrong sign is
    split by its eigenvalues instead, and `stable` then says whether the whole matrix has as many negative pivots as pressures, which is the case exactly
    when A + B' inv(C) B is positive definite (Sylvester's law of inertia): a single front can be indefinite in a stable part."""

    def __init__(self, A, sizes, children, any_sign=False):
        """A: csr with sorted indices; sizes: (displacements, pressures) per block; children: blocks whose update goes into this one"""
        self.n, self.parts = A.shape[0], []
        negative = 0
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
                    if not any_sign:
                        raise NotDefinite(f"pivot {s + at + info} of {self.n} has the wrong sign")
                    val, Q = np.linalg.eigh(F[at:size, at:size], UPLO="L")  # all that is left of this front at once
                    if not np.abs(val).min() > 1e-14 * np.abs(val).max():
                        raise NotDefinite("the matrix is singular")
                    sign, root = np.sign(val), np.sqrt(np.abs(val))
                    negative += int((val < 0).sum())
                    L21 = F[size:, at:size] @ Q / root * sign
                    if size < m:
                        F[size:, size:] -= np.tril((L21 * sign) @ L21.T)
                    self.parts.append((s + at, e, rest, Q.T / root[:, None], L21, sign))
                    break
                negative += part if sign < 0 else 0
                L21 = dtrsm(sign, L, F[b:, at:b], side=1, lower=1, trans_a=1) if b < m else np.zeros((0, part))
                if b < m:
                    F[b:, b:] = dsyrk(-sign, L21, beta=1.0, c=F[b:, b:], lower=1)
                self.parts.append((s + at, s + b, np.concatenate([np.arange(s + b, e), rest]), L, L21, sign))
                at = b
            update[k] = (rest, F[size:, size:])
            s = e
        self.stable = negative == sum(int(q[1]) for q in sizes)

    def solve(self, b):
        x = np.array(b, float)
        for s, e, rest, L, L21, sign in self.parts:
            x[s:e] = dtrtrs(L, x[s:e], lower=1)[0] if np.ndim(sign) == 0 else L @ x[s:e]
            if len(rest):
                x[rest] -= L21 @ x[s:e]
        for s, e, rest, L, L21, sign in reversed(self.parts):
            y = sign * x[s:e]
            if len(rest):
                y -= x[rest] @ L21
            x[s:e] = dtrtrs(L, y, lower=1, trans=1)[0] if np.ndim(sign) == 0 else L.T @ y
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
            self.GqT, self.Gq_nnz = self.Gq.T.tocsr(), G.nnz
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

    def set_volume(self, G):
        """a new displacement-to-volume matrix with the same pattern (it changes when the shape does)"""
        M = self.const[self.Gq_nnz:]
        self.const = np.concatenate([G.data, M])
        self.Gq = G[:, self.q].tocsr()
        self.GqT = self.Gq.T.tocsr()

    def stable(self):
        """factorise the matrix as it is; True when the displacement equation is positive definite (small movements about this state need work)"""
        take, ind, ptr = self.full
        try:
            L = _Factor(sp.csr_matrix((np.concatenate([self.K.data, self.const])[take], ind, ptr), shape=(len(ptr) - 1,) * 2), self.sizes, self.children, True)
        except NotDefinite:
            return False
        self.factorisations += 1
        if L.stable:
            self.L, self.fresh = L, True
        return L.stable

    def rough(self, r, rtol):
        """a Newton direction: exact where the matrix is definite, otherwise from a matrix with some elastic stiffness mixed in"""
        b = r[self.q]
        out = np.zeros(len(r))
        if self.L is not None:
            x, ok = self._cg(b, rtol, PCG_ITERS)
            if ok:
                out[self.q] = x
                return out
        if not self.fresh and not self.stable():
            K = self.K
            for mix in (1e-3, 1e-2, 0.1, 0.5, 1.0):
                self.K = K if mix == 0 else sp.csr_matrix(((1 - mix) * K.data + mix * self.K0.data, K.indices, K.indptr), shape=K.shape)
                ok = self.stable()
                self.K = K
                if ok:
                    self.fresh = False
                    out[self.q] = self._back(b)
                    return out
            raise PlasticError("no stiffness left")
        out[self.q] = self._cg(b, rtol, MAX_CG)[0]
        return out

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
        if self.mesh.nelements > MAX_TETS:
            raise PlasticError(f"{self.mesh.nelements} elements are more than this solver takes ({MAX_TETS}): use a larger maxh_mm, or symmetry")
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

    def area(self, fac):
        """area of the curved faces (the parent uses the flat triangle, which would overload a round face)"""
        from skfem import FacetBasis
        return float(FacetBasis(self.mesh, self.elem, facets=fac, intorder=4).dx.sum())

    # ------------------------------------------------------------ assembly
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

    def strain_max(self, state):
        """the same, and where no integration point of an element has yielded but the stress at a corner is above yield, the strain that a return from there gives"""
        vm = von_mises(np.einsum("cq,eqi->eci", self._corner, state.stress)).max(1)
        skin = np.where(state.p.any(1), 0.0, np.maximum(vm - self.mat.sy, 0) / (3 * self.mat.G + self.mat.C + self.mat.h[0]))
        return np.maximum(self.corner_max(state.p), skin)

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


# ---------------------------------------------------------------- second order: equilibrium of the bent shape
class SecondOrder(PlasticModel):
    """the same material and element with the equilibrium written on the deformed shape: Green-Lagrange strain of the full displacement, second Piola-Kirchhoff
    stress, pressures that turn with the face. Strains stay small (the stress update is the small-strain one), turns and displacements may be large.
    `start(shape)`: a stress-free initial displacement, the imperfection. Load control: a load factor counts only when equilibrium was reached along a path
    of STABLE states (tangent matrix positive definite), so what is reported is a load the meshed part does carry."""

    def __init__(self, mesh, material):
        self.pushed = []
        super().__init__(mesh, material)

    def load(self, select=None, force=None, pressure=None):
        fv = super().load(select, force=force, pressure=pressure)
        if pressure is not None:
            self.pushed.append((self.facets(select), float(pressure)))
        return fv

    def start(self, shape=None):
        u = super().start()
        if not self.lin.direct:
            raise PlasticError("the part is too large for the second-order solution: use a larger maxh_mm")
        B, ne = self.B, len(self.w)
        g = np.empty((ne, self.w.shape[1], 10, 3))  # shape function gradients, read back from the shear rows of B
        g[..., 1], g[..., 0], g[..., 2] = B[:, :, 3, 0::3], B[:, :, 3, 1::3], B[:, :, 4, 1::3]
        self.g, self.B = g, None
        self.u0 = np.zeros(self.basis.N) if shape is None else np.array(shape, float)
        self.E0 = self._strain_of(self.u0)
        from skfem import ElementTetP2, FacetBasis
        self.faces, dead = [], self.f.copy()
        for fac, p in self.pushed:
            b = FacetBasis(self.mesh, ElementTetP2(), facets=fac, intorder=4)
            phi = np.stack([np.broadcast_to(np.asarray(b.basis[i][0]), b.dx.shape) for i in range(10)])
            gr = np.stack([np.broadcast_to(np.asarray(b.basis[i][0].grad), (3, *b.dx.shape)) for i in range(10)])
            self.faces.append((p, self.mesh.f2t[0, fac], phi.transpose(1, 2, 0), gr.transpose(2, 3, 0, 1), np.asarray(b.normals).transpose(1, 2, 0), np.asarray(b.dx)))
            dead -= self._traction(fac, lambda w, p=p: -p * w.n)
        self.dead = dead
        return u

    def _gradient(self, U, c=slice(None), g=None, nodes=None):
        return np.einsum("eai,eqaJ->eqiJ", U.reshape(-1, 3)[self.nodes[c] if nodes is None else nodes], self.g[c] if g is None else g, optimize=True)

    def _strain_of(self, U):
        """Green-Lagrange strain, its volume part projected like that of the small-strain element"""
        out = np.empty((*self.w.shape, 6))
        for a in range(0, len(out), CHUNK):
            c = slice(a, a + CHUNK)
            H = self._gradient(U, c)
            C = H + H.transpose(0, 1, 3, 2) + np.einsum("eqiJ,eqiK->eqJK", H, H)
            for J in range(3):
                out[c, :, J] = 0.5 * C[..., J, J]
            out[c, :, 3], out[c, :, 4], out[c, :, 5] = C[..., 0, 1], C[..., 1, 2], C[..., 2, 0]
        tr = out[..., :3].sum(-1)
        th = self.volume[2].solve(np.bincount(self.t4.ravel(), ((tr * self.w) @ self.N).ravel(), self.mesh.nvertices))[self.t4] @ self.N.T
        out[..., :3] += (th - tr)[..., None] / 3
        return out

    def _pressures(self, U, tangent):
        """nodal forces of the pressures at factor 1 on the deformed faces, and (elements, symmetric part of their stiffness)"""
        f, Ks = np.zeros(self.basis.N), []
        eps = np.zeros((3, 3, 3))
        eps[0, 1, 2] = eps[1, 2, 0] = eps[2, 0, 1] = 1
        eps[0, 2, 1] = eps[2, 1, 0] = eps[1, 0, 2] = -1
        for p, el, phi, gr, n, dx in self.faces:
            F = self._gradient(U, g=gr, nodes=self.nodes[el]) + np.eye(3)
            Z = np.einsum("ijk,JKL,fqkL,fqJ->fqijK", eps, eps, F, n, optimize=True)  # derivative of cof(F) n by F
            cn = 0.5 * np.einsum("fqijK,fqjK->fqi", Z, F)
            fe = -p * np.einsum("fqa,fqi,fq->fai", phi, cn, dx)
            f += np.bincount(self.dofs[el].ravel(), fe.ravel(), self.basis.N)
            if tangent:
                k = -p * np.einsum("fqa,fqijK,fqbK,fq->faibj", phi, Z, gr, dx, optimize=True).reshape(len(el), 30, 30)
                Ks.append((el, 0.5 * (k + k.transpose(0, 2, 1))))
        return f, Ks

    def balance(self, u, lam, old, tangent=False):
        """(residual, State); tangent: also hand the Newton matrix to the linear solver"""
        U = self.u0 + u
        stress, ep, p, data = self.mat.update(self._strain_of(U) - self.E0, old.ep, old.p)
        ne = len(self.w)
        fe = np.empty((ne, 30))
        if tangent:
            Ke, Ge = np.empty((ne, 30, 30)), np.empty((ne, 4, 30))
        for a in range(0, ne, CHUNK):
            c = slice(a, a + CHUNK)
            g, w, s = self.g[c], self.w[c], stress[c]
            m, nq = w.shape
            F = self._gradient(U, c) + np.eye(3)
            S = s[..., [0, 3, 5, 3, 1, 4, 5, 4, 2]].reshape(m, nq, 3, 3)
            gS = np.einsum("eqaJ,eqJK,eq->eqaK", g, S, w, optimize=True)
            fe[c] = np.einsum("eqaK,eqiK->eai", gS, F, optimize=True).reshape(m, 30)
            if tangent:
                B = np.empty((m, nq, 6, 30))
                for i in range(3):
                    for J in range(3):
                        B[:, :, J, i::3] = F[:, :, i, J, None] * g[..., J]
                    for k, (J, K) in enumerate(((0, 1), (1, 2), (2, 0))):
                        B[:, :, 3 + k, i::3] = F[:, :, i, J, None] * g[..., K] + F[:, :, i, K, None] * g[..., J]
                tr = B[:, :, :3].sum(2)
                Ge[c] = np.einsum("qa,eqk,eq->eak", self.N, tr, w, optimize=True)
                B[:, :, :3] -= tr[:, :, None] / 3
                D = self.mat.tangent(tuple(d[c] for d in data)) * w[..., None, None]
                Kc = np.matmul(B.reshape(m, -1, 30).transpose(0, 2, 1), np.matmul(D, B).reshape(m, -1, 30))
                kg = np.matmul(gS.transpose(0, 2, 1, 3).reshape(m, 10, -1), g.transpose(0, 2, 1, 3).reshape(m, 10, -1).transpose(0, 2, 1))
                for i in range(3):
                    Kc[:, i::3, i::3] += kg
                Ke[c] = Kc
        fp, Kp = self._pressures(U, tangent) if self.faces else (0.0, ())
        self.pull = self.dead + fp
        r = lam * self.pull - np.bincount(self.dofs.ravel(), fe.ravel(), self.basis.N)
        self.support = -r.copy()
        r[self.D] = 0.0
        if tangent:
            for el, k in Kp:
                np.subtract.at(Ke, el, lam * k)
            nv = self.mesh.nvertices
            self.lin.set_volume(sp.coo_matrix((Ge.ravel(), (np.repeat(self.t4, 30, axis=1).ravel(), np.tile(self.dofs, (1, 4)).ravel())), shape=(nv, self.basis.N)).tocsr())
            self.lin.set(self._matrix(Ke))
        return r, State(u, ep, p, lam, stress)

    def settle(self, old, lam, guess):
        """Newton at a fixed load factor; raises PlasticError"""
        u, best = np.array(guess), math.inf
        u[self.D] = 0.0
        ref = max(lam, 0.1 * self.ref) * self.fnorm
        for it in range(14):
            r, new = self.balance(u, lam, old, True)
            self.iterations += 1
            err = float(np.linalg.norm(r)) / ref
            if err < 10 * TOL:
                return new
            if not err < 1e3 * min(best, 1.0) or (it > 5 and err > max(0.5 * best, 1e-3)):
                break
            best = min(best, err)
            d = self.lin.rough(r, min(1e-2, max(1e-7, 0.03 * err)))
            s = 1.0
            for _ in range(4):  # shorter steps only when the full one makes things much worse
                if np.linalg.norm(self.balance(u + s * d, lam, old)[0]) < max(2 * err, 1e-3) * ref or err > 1:
                    break
                s *= 0.5
            u = u + s * d
        raise PlasticError("none was found")

    def climb(self, cap, first, marks=(), log=None):
        """raise the load to `cap` through stable states. Returns dict(factor reached, end "cap" | "limit", why, states, curve [(factor, largest displacement)])"""
        cur, v, states, lam = self.virgin(), self.u_el, {}, 0.0
        r, _ = self.balance(cur.u, 0.0, cur, True)
        if self.lin.stable():
            v = self.lin.rough(np.where(np.isin(np.arange(len(r)), self.D), 0, self.pull), 1e-6)
        self.ref = cap
        step, curve, why, tries = min(first, cap), [(0.0, 0.0)], None, 0
        stops = sorted({m for m in marks if m < cap} | {cap})
        while lam < cap and tries < MAX_CLIMB:
            tries += 1
            to = next(m for m in stops if m > lam)
            aim = to if lam + 1.02 * step >= to else lam + step
            n0 = self.iterations
            try:
                new = self.settle(cur, aim, cur.u + (aim - lam) * v)
                if not self.lin.stable():
                    raise PlasticError("the next one is unstable: the part would move on by itself")
                pull = np.array(self.pull)
                pull[self.D] = 0.0
                w = self.lin.rough(pull, 1e-5)
                gone, most = np.linalg.norm(new.u - cur.u), (aim - lam) * max(np.linalg.norm(v), np.linalg.norm(w))
                if gone > 1.3 * most:  # stable states next to each other are no further apart than that; further off it has snapped through to another shape
                    raise PlasticError("the next one is another shape, which the part would jump to")
            except PlasticError as e:
                why = str(e)
                step = 0.4 * (aim - lam)
                if step < RESOLVE * max(lam, 0.05 * cap):
                    break
                continue
            step = max(step, aim - lam)
            cur, v, lam = new, w, aim
            if lam in marks:
                states[lam] = cur
            curve.append((lam, float(np.abs(cur.u).max())))
            used = self.iterations - n0
            if log:
                log("solid_plastic_second_order_step", factor=round(lam, 5), displacement=round(curve[-1][1], 5), newton=used)
            step *= 1.5 if used <= 5 else 1.0 if used <= 8 else 0.6
        return {"factor": lam, "end": "cap" if lam >= cap else "limit", "why": None if lam >= cap else why, "states": states, "curve": curve, "last": cur}


# ---------------------------------------------------------------- one mesh of a check
def element_size(vol):
    """edge of the regular tetrahedron of the same volume"""
    return (6 * math.sqrt(2) * np.asarray(vol)) ** (1 / 3)


def _hot(M, state):
    """(centres, sizes) of the elements that do half of the plastic work, or hold half of the strain energy when nothing yields"""
    V = M.w.sum(1)
    e = (M.w * state.p).sum(1)
    if not e.any():
        e = (M.w * von_mises(state.stress) ** 2).sum(1)
    o = np.argsort(-e / V)
    n = int(np.searchsorted(np.cumsum(e[o]), 0.5 * e.sum())) + 1
    pick = o[:n]
    return M.mesh.p[:, M.mesh.t[:4, pick]].mean(1).T, element_size(V[pick])


def _second_mesh(geo, h, h1, hot, tets):
    """a mesh that is finer everywhere and where the plastic flow sits: small features can otherwise keep their elements whatever maxh is"""
    from scipy.spatial import cKDTree
    centres, sizes = hot
    step = max(1, len(centres) // 150)
    shrink = 1.5
    for _ in range(5):
        local = [(c, max(s / shrink, h / 8)) for c, s in zip(centres[::step], sizes[::step])]
        m = SC.mesh_curved(geo, h, curvature=h1 / h, local=local)
        P = m["points"][m["tets"]]
        new = element_size(np.abs(np.linalg.det(P[:, 1:] - P[:, :1])) / 6)[cKDTree(P.mean(1)).query(centres)[1]]
        if len(m["tets"]) >= MIN_MORE_TETS * tets and np.mean(new / sizes) <= HOT_RATIO:
            return m
        h, shrink = 0.8 * h, 1.25 * shrink
    raise PlasticError("could not make a second mesh that is finer where the part yields")


def solve_mesh(mesh, mat, fixes, loads, cap, strain_cap=None, log=None):
    """load path, service state (load factor 1) and unloading on one mesh. Returns (model, dict of results)."""
    M = PlasticModel(mesh, mat)
    for fx in fixes:
        M.fix(**fx)
    held = np.zeros(M.basis.N, bool)
    held[list(M.fixed)] = True
    for k, ld in enumerate(loads):
        fv = M.load(**ld)
        if not np.linalg.norm(fv) > 0:
            raise ValueError(f"loads[{k}] is zero")
        if np.linalg.norm(fv[~held]) < 1e-9 * np.linalg.norm(fv):
            raise ValueError(f"loads[{k}] acts only on faces that are held in its direction, so it loads nothing")
        direct = float(np.abs(fv[held]).sum() / np.abs(fv).sum())
        M.loads[-1]["share_on_supports"] = direct
    M.start()
    r = M.trace(cap=cap, marks=(1.0,), strain_cap=strain_cap, log=log)
    out = {"tets": int(len(M.nodes)), "dofs": int(len(M.free)), "curve": [(a * M.c, b) for a, b in r["curve"]], "end": r["end"], "why": r["why"],
           "first_yield_factor": r["first_yield"], "collapse_factor": r["last"].lam if r["end"] != "strain" else r["curve"][-2][1],
           "maxh_mm": mesh.get("maxh_used"), "newton_steps": M.iterations, "factorisations": M.lin.factorisations, "linear_solver": M.lin.kind,
           "straightened_elements": M.straightened, "service": None}
    last = r["last"]
    reac, app = M.reactions(last), last.lam * M.f
    bal = [abs(float(reac[c::3][held[c::3]].sum() + app[c::3].sum())) for c in range(3)]
    out["equilibrium_error"] = max(float(np.linalg.norm(reac[M.free])), max(bal)) / max(float(np.linalg.norm(app[M.free])), float(np.linalg.norm(app.reshape(-1, 3).sum(0))))
    s1 = r["states"].get(1.0)
    if s1 is not None:
        U = np.linalg.norm(s1.u.reshape(-1, 3), axis=1)
        sv = {"max_plastic_strain": float(M.strain_max(s1).max()), "max_von_mises_mpa": M.peak_mises(s1.stress), "max_displacement_mm": float(U.max()),
              "yielded_volume": float(M.w[s1.p > TINY_STRAIN].sum() / M.w.sum()), "permanent_set_mm": 0.0, "residual_von_mises_mpa": 0.0, "reverse_plastic_strain": 0.0}
        sv["max_von_mises_mpa"] = min(sv["max_von_mises_mpa"], float(mat.flow(np.array([sv["max_plastic_strain"]]))[0][0]) + mat.C * sv["max_plastic_strain"]) if sv["max_plastic_strain"] else sv["max_von_mises_mpa"]
        i = int(M.strain_max(s1).argmax())
        sv["max_plastic_strain_at"] = M.mesh.p[:, M.mesh.t[:4, i]].mean(1).tolist() if sv["max_plastic_strain"] else None
        M.service = M.unloaded = s1
        if s1.p.any():
            s0 = M.to_load(s1, 0.0)
            sv["permanent_set_mm"] = float(np.linalg.norm(s0.u.reshape(-1, 3), axis=1).max())
            sv["residual_von_mises_mpa"] = float(von_mises(s0.stress).max())
            sv["reverse_plastic_strain"] = float(M.corner_max(s0.p - s1.p).max())
            M.unloaded = s0
        out["service"] = sv
    M.last = last
    return M, out


def _curve_change(a, b):
    """relative difference of two load paths: of the collapse factors when both have a plateau, else the largest one at equal displacement (work of the loads)"""
    if a["end"] == b["end"] == "plateau":
        return abs(a["collapse_factor"] / b["collapse_factor"] - 1)
    ca, cb = np.array(a["curve"]), np.array(b["curve"])
    top = min(ca[-1, 0], cb[-1, 0])
    x = np.unique(np.concatenate([ca[:, 0], cb[:, 0], [top]]))
    x = x[(x > 0) & (x <= top)]
    return float(np.max(np.abs(np.interp(x, *ca.T) / np.interp(x, *cb.T) - 1)))


# ---------------------------------------------------------------- the check
_KEYS = {"name", "geometry", "maxh_mm", "refine", "material", "E_mpa", "nu", "yield_mpa", "values_from", "ultimate_mpa", "hardening_mpa", "stress_strain", "kinematic_mpa", "fixes", "loads",
         "min_collapse_factor", "max_plastic_strain", "max_permanent_set_mm", "repeated", "max_mesh_change", "symmetry", "bonded", "trace_to_collapse", "_dir", "note", "why"}
_FIX_KEYS, _LOAD_KEYS = {"select", "dofs", "on"}, {"select", "force", "pressure"}
W = "solid_plastic"


def _number(spec, key, default=None, lo=0.0, hi=math.inf, lo_open=True, where=W):
    from phlasma.core.jobs import BadJob
    v = spec.get(key, default)
    if v is None:
        raise BadJob(f"{where}: spec needs {key!r}")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise BadJob(f"{where}: {key} must be a number, got {v!r}")
    v = float(v)
    if not (math.isfinite(v) and (v > lo if lo_open else v >= lo) and v <= hi):
        raise BadJob(f"{where}: {key} = {v:g} is out of range ({lo:g} to {hi:g})")
    return v


def _read_lists(spec):
    """strict reading of fixes and loads: a misspelt or mistyped entry is refused, never dropped or guessed"""
    from phlasma.core.jobs import BadJob

    def finite(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

    def selector(sel, where):
        SC.check_select(sel, where)
        if isinstance(sel, dict) and isinstance(sel.get("plane"), dict):
            SC.known_keys(sel["plane"], {"point", "normal"}, where + " select plane")
    for key in ("fixes", "loads"):
        if not isinstance(spec[key], (list, tuple)):
            raise BadJob(f"{W}: {key} must be a list")
    for k, fx in enumerate(spec["fixes"]):
        where = f"{W}: fixes[{k}]"
        SC.known_keys(fx, _FIX_KEYS, where)
        selector(fx.get("select"), where)
        d = fx.get("dofs", "xyz")
        if not (isinstance(d, str) and d and set(d) <= set("xyz")):
            raise BadJob(f"{where}: dofs must be made of x, y and z, got {d!r}")
        if fx.get("on", "faces") not in ("faces", "points"):
            raise BadJob(f"{where}: on must be faces or points, got {fx['on']!r}")
    for k, ld in enumerate(spec["loads"]):
        where = f"{W}: loads[{k}]"
        SC.known_keys(ld, _LOAD_KEYS, where)
        selector(ld.get("select"), where)
        if (ld.get("force") is None) == (ld.get("pressure") is None):
            raise BadJob(f"{where}: give exactly one of force and pressure")
        v = ld.get("force")
        if v is not None and not (isinstance(v, (list, tuple)) and len(v) == 3 and all(map(finite, v))):
            raise BadJob(f"{where}: force must be 3 finite numbers, got {v!r}")
        if v is None and not finite(ld["pressure"]):
            raise BadJob(f"{where}: pressure must be a finite number, got {ld['pressure']!r}")


def _material(spec):
    """(Material, text about where the numbers come from, has hardening, source list)"""
    from phlasma.core.jobs import BadJob
    name = spec.get("material")
    for k in ("E_mpa", "nu", "yield_mpa"):
        if spec.get(k) is not None:
            _number(spec, k, lo=-1.0 if k == "nu" else 0.0, hi=0.499 if k == "nu" else math.inf)
    try:
        E, nu, sy, src = SF.material_props(name, spec.get("E_mpa"), spec.get("nu"), spec.get("yield_mpa"), spec.get("values_from"))
    except (ValueError, KeyError, TypeError) as e:
        raise BadJob(f"{W}: material: {e}")
    if sy is None:
        raise BadJob(f"{W}: needs yield_mpa, or a material that has one")
    SC.check_material(E, sy, W)
    table = None
    if name:
        from .materials import MATERIALS
        table = MATERIALS[name]
        if table.get("sut") and sy > table["sut"]:
            raise BadJob(f"{W}: yield_mpa = {sy:g} MPa is above the ultimate strength of {name} ({table['sut']:g} MPa in materials.py): name the real material, or give E_mpa, nu and yield_mpa")
    if spec.get("yield_mpa") is None:
        text = f"yield {sy:g} MPa from materials.py ({name}; a typical value, not a guaranteed minimum)"
    elif table and table.get("sy"):
        text = f"yield {sy:g} MPa set by the spec, in place of {table['sy']:g} MPa in materials.py ({name})"
    else:
        text = f"yield {sy:g} MPa set by the spec"
    kinds = [k for k in ("hardening_mpa", "stress_strain", "kinematic_mpa") if spec.get(k) is not None]
    if not kinds:
        if spec.get("ultimate_mpa") is not None:
            raise BadJob(f"{W}: ultimate_mpa is only read together with hardening data")
        return Material(E, nu, sy), text + ", no hardening (perfectly plastic)", False, src
    if "hardening_mpa" in kinds and "stress_strain" in kinds:
        raise BadJob(f"{W}: give hardening_mpa or stress_strain, not both")
    su = _number(spec, "ultimate_mpa", (table or {}).get("sut"), lo=sy, hi=min(4 * sy, SC.MAX_YIELD_MPA), lo_open=False)  # hardening without an ultimate strength would let any load pass
    H = _number(spec, "hardening_mpa", 0.0, hi=E / 10, lo_open=False)
    C = _number(spec, "kinematic_mpa", 0.0, hi=E / 10, lo_open=False)
    rows = spec.get("stress_strain")
    if rows is not None:
        if not (isinstance(rows, (list, tuple)) and len(rows) >= 2 and all(isinstance(r, (list, tuple)) and len(r) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in r) for r in rows)):
            raise BadJob(f"{W}: stress_strain must be a list of [plastic strain, true stress in MPa] pairs")
        if abs(rows[0][1] / sy - 1) > 0.01:
            raise BadJob(f"{W}: stress_strain starts at {rows[0][1]:g} MPa but the yield stress is {sy:g} MPa: they must agree (set yield_mpa if the curve is right)")
        if rows[-1][0] > 1:
            raise BadJob(f"{W}: stress_strain: plastic strain {rows[-1][0]:g} is over 1; strain is a plain ratio, not per cent")
    try:
        mat = Material(E, nu, sy, H, rows, C)
    except ValueError as e:
        raise BadJob(f"{W}: {e}")
    at = np.unique(np.r_[mat.p, MAX_STRAIN])
    at = at[at <= max(MAX_STRAIN, mat.p[-1])]
    top = mat.flow(at)[0] + mat.C * at
    bad = np.nonzero(top > su * np.exp(at + top / E) * 1.001)[0]  # engineering stress = true stress / (1 + e) can never be above the ultimate strength
    if len(bad):
        raise BadJob(f"{W}: the hardening data reach {top[bad[0]]:.4g} MPa true stress at plastic strain {at[bad[0]]:g}, more than an ultimate strength of {su:g} MPa allows")
    what = {"hardening_mpa": f"linear isotropic hardening {H:g} MPa", "stress_strain": f"a stress-strain table of {len(rows or ())} points", "kinematic_mpa": f"linear kinematic hardening {C:g} MPa"}
    return mat, text + ", " + " and ".join(what[k] for k in kinds) + f" from the spec (ultimate {su:g} MPa)", True, src


def _row(text, plain, ok, value, limit, op, unit, assumes):
    return {"text": text, "plain": plain, "pass": bool(ok), "value": None if value is None else float(value), "limit": float(limit), "op": op, "unit": unit,
            "method": "3D small-strain von Mises plasticity (solid_plastic.py, quadratic tets, at least two meshes)", "assumes": assumes}


def plastic_check(spec, base):
    """run one plasticity spec and judge it. Returns {"name", "pass", "rows", "result"}; bad input raises BadJob.

    spec: geometry, maxh_mm, refine (second maxh, default maxh_mm / 1.5), material (materials.py, with its yield stress) or E_mpa + nu + yield_mpa, fixes, loads
    (force or pressure; they are the SERVICE loads and grow together), and the requirements:
      min_collapse_factor    the part must carry at least this many times the service load before it gives way (>= 1; judged at 1.75, labelled as a default, when absent)
      max_plastic_strain     largest equivalent plastic strain at the service load (at most 0.05, the limit of small-strain theory); refused when it has not settled or at a sharp inside corner
      max_permanent_set_mm   largest displacement left after the service load is taken off again
      repeated: true         taking the load off must not yield the part the other way, so that putting it on and off again adds no plastic strain
    Hardening is used only when given: hardening_mpa (d stress / d plastic strain), stress_strain [[plastic strain, true stress], ...] and/or kinematic_mpa, all with
    an ultimate strength (from the material or ultimate_mpa); collapse is then also called at 5 % plastic strain. symmetry (needed when a flat face is held only along its
    normal), bonded (several solids in one file are one part), max_mesh_change (default 0.05), trace_to_collapse (true: follow the load to its plateau, not just to 1.3 x the limit)."""
    return _check(spec, base)[0]


def _check(spec, base, log=None):
    from phlasma.core.jobs import BadJob
    if not isinstance(spec, dict):
        raise BadJob(f"{W}: the spec must be an object")
    spec = SC.without_private(spec)
    SC.known_keys(spec, _KEYS, W)
    for k in ("geometry", "fixes", "loads"):
        if not spec.get(k):
            raise BadJob(f"{W}: spec needs {k!r}")
    _read_lists(spec)
    symmetry, bonded, repeated, to_end = (SC.flag(spec, k, where=W) for k in ("symmetry", "bonded", "repeated", "trace_to_collapse"))
    geo = spec["geometry"]
    if isinstance(geo, (str, os.PathLike)):
        geo = os.path.join(base or "", geo)
        if not os.path.exists(geo):
            raise BadJob(f"{W}: geometry file not found: {geo}")
    h1 = _number(spec, "maxh_mm")
    h2 = _number(spec, "refine", h1 / 1.5)
    if h2 > 0.9 * h1:
        raise BadJob(f"{W}: refine must be at most 0.9 x maxh_mm, or the mesh-convergence row means nothing")
    given = [k for k in ("min_collapse_factor", "max_plastic_strain", "max_permanent_set_mm") if spec.get(k) is not None]
    bar = _number(spec, "min_collapse_factor", DEFAULT_COLLAPSE, lo=1.0, lo_open=False)
    lim_p = _number(spec, "max_plastic_strain", hi=MAX_STRAIN, lo_open=False) if "max_plastic_strain" in given else None
    lim_u = _number(spec, "max_permanent_set_mm", lo_open=False) if "max_permanent_set_mm" in given else None
    tol = _number(spec, "max_mesh_change", MAX_MESH_CHANGE, hi=SC.MAX_MESH_CHANGE)
    mat, mtext, hard, src = _material(spec)
    name = spec.get("name", "plastic")
    cap = math.inf if to_end else CAP * bar
    runs, M, fail, first = [], None, None, None
    h = h1
    try:
        mesh = first = SC.mesh_curved(geo, h1)
        SC.require_bonded(mesh.get("solids", 1), bonded, W)
        while True:
            M, r = solve_mesh(mesh, mat, spec["fixes"], spec["loads"], cap, MAX_STRAIN if hard else None, log)
            SC.check_mirror(M, spec.get("symmetry"), W)
            r.setdefault("maxh_mm", h)
            runs.append(r)
            if len(runs) > 1:
                j = _judge(runs, bar, lim_p)
                raw_ok = r["collapse_factor"] >= bar and r["service"] and (lim_p is None or r["service"]["max_plastic_strain"] <= lim_p) and (lim_u is None or r["service"]["permanent_set_mm"] <= lim_u)
                j_ok = j["collapse"] >= bar and (lim_p is None or (j["strain"] <= lim_p and j["strain_settled"])) and (lim_u is None or j["set"] <= lim_u)
                if len(runs) >= MAX_MESHES or r["dofs"] > MAX_ADAPT_DOFS or (j["change"] <= tol and (j_ok or not raw_ok)):
                    break
            h = h2 if len(runs) == 1 else h / 1.3
            mesh = _second_mesh(geo, h, h1, _hot(M, M.last), r["tets"])
    except PlasticError as e:
        fail = f"mesh {len(runs) + 1}: {e}"
    except (ValueError, KeyError, TypeError, IndexError) as e:
        raise BadJob(f"{W}: {e}")
    except Exception as e:  # netgen raises its own exception types
        if type(e).__module__.split(".")[0] in ("netgen", "pyngcore") or "netgen" in type(e).__name__.lower():
            raise BadJob(f"{W}: meshing failed: {e}")
        raise
    res = {"label": LABEL, "E_mpa": mat.E, "nu": mat.nu, "yield_mpa": mat.sy, "material_source": src, "material_text": mtext, "min_collapse_factor": bar,
           "min_collapse_factor_is_default": "min_collapse_factor" not in given, "runs": runs, "error": fail, "warnings": []}
    assumes = (f"{mtext}; ductile metal at room temperature; all loads grow together from zero, once; small displacements; supports are rigid (a clamp that cannot give sideways can raise a collapse load by up to 15 %); the part starts free of stress; no cracks, no fatigue")
    if "min_collapse_factor" not in given:
        assumes += f"; the limit {bar:g} is this tool's default, not a standard"
    if fail:
        row = _row(f"The part must carry at least {bar:g} x the service load: NOT SOLVED ({fail}).", "Does it hold without giving way?", False, None, bar, ">=", "x load", assumes)
        res["row_names"] = ["collapse"]
        return {"name": name, "pass": False, "rows": [row], "result": res}, M
    fine, j = runs[-1], _judge(runs, bar, lim_p)
    res["judged"] = j
    sv = fine["service"]
    bend = _bent(spec, first, mesh, mat, j, runs, bar, symmetry, res, sv is not None and (lim_p is not None or lim_u is not None or repeated), lim_p, log)
    rows, names = [], []

    def add(key, *a):
        names.append(key)
        rows.append(_row(*a))
    force = np.array([ld["resultant_n"] for ld in M.loads]).sum(0)
    size = sum(ld.get("magnitude_n", np.linalg.norm(ld["resultant_n"])) for ld in M.loads)  # a pressure that balances itself has no sum
    lam = fine["collapse_factor"]
    how = {"plateau": f"it gives way at {lam:.4g} x on the finest mesh (the load stops rising while the displacement keeps growing)",
           "cap": f"it still carries {lam:.4g} x on the finest mesh, where the run was stopped (a LOWER BOUND, collapse was not reached)",
           "strain": f"it reaches {100 * MAX_STRAIN:g} % plastic strain at {lam:.4g} x on the finest mesh, which counts as collapse when hardening is used",
           "unsolved": f"the last load in equilibrium was {lam:.4g} x on the finest mesh, then the solver stopped WITHOUT a plateau ({fine['why']})"}[fine["end"]]
    ok = j["collapse"] >= bar
    unsolved = not ok and any(r["end"] == "unsolved" for r in runs)
    first_text = (f"The part must carry at least {bar:g} x the service load ({f'total {np.linalg.norm(force):.4g} N' if np.linalg.norm(force) > 1e-6 * size else f'{size:.4g} N on its faces, balanced: no net force'}) before it gives way: {how}; {j['collapse']:.4g} x after taking off the change "
                  f"between the meshes. First yield at {fine['first_yield_factor']:.3g} x." + (" UNSOLVED: this is not evidence of collapse, but the part is not shown to hold." if unsolved else ""))
    add("collapse", first_text + f" Based on {mtext}.", "Does it hold without giving way?", ok, j["collapse"], bar, ">=", "x load", assumes)
    if sv is not None and sv["max_plastic_strain"] and lim_p is None and lim_u is None:  # nobody asked, so say it
        rows[0]["text"] += (f" At the service load itself {100 * sv['yielded_volume']:.2g} % of the volume has yielded (plastic strain up to {100 * j['strain_once']:.2g} %) and {j['set']:.2g} mm of bend stays; "
                            "the spec sets no limit on either.")
    warn = res["warnings"]
    if sv is not None and sv["max_von_mises_mpa"] < 0.005 * mat.sy:
        warn.append(f"the service load gives only {sv['max_von_mises_mpa']:.2g} MPa, next to nothing: check that forces are in N and pressures in MPa")
    elif fine["first_yield_factor"] > max(bar, 1.0):
        warn.append(f"nothing yields at the required {bar:g} x the load (first yield at {fine['first_yield_factor']:.3g} x), so this check adds nothing to an elastic one; if yielding was expected, check the units of the loads")
    if mat.sy > HIGH_YIELD and not spec.get("material"):
        warn.append(f"a yield stress of {mat.sy:g} MPa is above nearly every metal, and the spec names no material: check the number and its unit (MPa)")
    for w in warn:
        rows[0]["text"] += f" {'NOTE' if w.startswith('nothing yields') else 'WARNING'}: {w}."
    planes = SC.guide_planes(M.mesh, M.basis, M.fixed)
    labels = ", ".join(q["label"] for q in planes)
    if symmetry and not planes:
        raise BadJob(f"{W}: symmetry is true, but no flat face is held only along its normal")
    if planes and "symmetry" in spec:
        rows[0]["text"] += (f" The spec states that face {labels} is a symmetry plane, so the loads are those on the modelled part only." if symmetry
                            else f" The spec states that face {labels} is a real two-sided guide, not a symmetry plane.")
    if not given:
        add("requirement_given", "The spec must set min_collapse_factor, max_plastic_strain or max_permanent_set_mm: it sets none, so nothing was asked of the part.",
            "Was a requirement given?", False, 0, 1, ">=", "requirements", "a check without a requirement cannot pass")
    if planes and "symmetry" not in spec:
        add("symmetry_given", f"A flat face is held only along its normal ({labels}): set `symmetry` true (the part is cut there, and loads are those on the modelled part) or false (it really is a "
            "two-sided guide).", "Is a support that holds in one direction only real?", False, len(planes), 0, "<=", "faces", "flat faces within 10 degrees of square to x, y or z")
    none = f"the service load is not reached: the part gives way at {lam:.3g} x"
    if lim_p is not None:
        v = None if sv is None or not math.isfinite(j["strain"]) else j["strain"]
        why = []
        if v is not None and not j["strain_settled"]:
            why.append(f"NOT SETTLED: it was {100 * j['strain_before']:.3g} % on the mesh before, and a strain that changes by more than {100 * STRAIN_SETTLED:g} % is not judged (usual at the rim of a support and at sharp corners)")
        if bend["corner"]:
            why.append(f"REFUSED: the part has a sharp inside corner at ({', '.join(f'{c:.4g}' for c in bend['corner']['at'])}) stressed to {bend['corner']['stress']:.3g} MPa beside it. Strain there has no limit, it grows with every "
                       "finer mesh: model the real fillet, or ask for a collapse factor only")
        add("plastic_strain", f"Plastic strain at the service load must be at most {100 * lim_p:.4g} %: " + (none if sv is None else "the bent shape does not reach the service load" if v is None else
            f"it is {100 * v:.3g} % ({100 * sv['max_plastic_strain']:.3g} % on the finest mesh, plus {STRAIN_SHIFT} x the change between the meshes" + bend["said"] + f"); {100 * sv['yielded_volume']:.3g} % of the volume has yielded")
            + "." + "".join(f" {q}." for q in why), "Is it stretched too far anywhere?", v is not None and v <= lim_p and not why, v, lim_p, "<=",
            "strain", assumes + "; largest value in any element, taken out to its corners")
    if lim_u is not None:
        v = None if sv is None or not math.isfinite(j["set"]) else j["set"]
        add("permanent_set", f"After the service load is taken off, no point may stay displaced by more than {lim_u:.4g} mm: " + (none if sv is None else "the bent shape does not reach the service load" if v is None else f"the most is {v:.3g} mm ({sv['permanent_set_mm']:.3g} mm on the "
            f"finest mesh, plus the change between the meshes{bend['said']}), with up to {sv['residual_von_mises_mpa']:.3g} MPa locked in") + ".", "Does it spring back to its shape?", v is not None and v <= lim_u, v, lim_u, "<=", "mm",
            assumes)
    if repeated:
        v = None if sv is None or not math.isfinite(j["reverse"]) else j["reverse"]
        lim = 1e-6
        add("repeated", "Taking the service load off must not yield the part the other way (then putting it on and off again adds no plastic strain): " + (none if sv is None else "the bent shape does not reach the service load" if v is None else
            (f"plastic strain in unloading is {v:.3g}" if v > lim else "unloading is elastic")) + ".", "Is it safe to load it again and again, fatigue apart?", v is not None and v <= lim, v, lim, "<=", "strain",
            assumes.replace(", once", "") + "; load between zero and the service value only; if unloading is elastic, so is every later cycle; fatigue is not checked")
    if sv is not None:
        total = min(j["strain_once"], 1e3) + sv["max_von_mises_mpa"] / mat.E
        if total > MAX_STRAIN:
            add("small_strain", f"Strain at the service load must stay below {100 * MAX_STRAIN:g} % for this small-strain method to mean anything: it is {100 * total:.3g} %.",
                "Is it deformed too much for this kind of check?", False, total, MAX_STRAIN, "<=", "strain", assumes)
        d = max(sv["max_displacement_mm"], bend["displacement"]) / M.scale
        if d > MAX_DISPLACEMENT:
            add("small_displacement", f"Displacement at the service load must stay below {100 * MAX_DISPLACEMENT:g} % of the part size for this method to mean anything: it is {100 * d:.3g} %.",
                "Does it bend too far for this kind of check?", False, d, MAX_DISPLACEMENT, "<=", "of the part size", assumes)
    fac = M.bfacets
    held = np.zeros(M.basis.N // 3, int)
    for d in M.fixed:
        held[d // 3] += 1
    full = (held[M.mesh.facets[:3, fac]] == 3).all(axis=0)
    share = M.area(fac[full]) / M.area(fac) if full.any() else 0.0
    res["held_share_of_surface"] = share
    if share > MAX_HELD:
        add("support_size", f"At most {100 * MAX_HELD:g} % of the surface may be held: the fixes hold {100 * share:.3g} %, so the support is tested, not the part.", "Is the part held in a realistic way?",
            False, share, MAX_HELD, "<=", "of the surface", "surface held in x, y and z")
    direct = max(ld["share_on_supports"] for ld in M.loads)
    if direct > MAX_HELD:
        add("load_reaches_part", f"At most {100 * MAX_HELD:g} % of a load may act on held faces: {100 * direct:.3g} % of one does, and goes into the support without loading the part.", "Does the load go through the part?",
            False, direct, MAX_HELD, "<=", "of the load", "forces at nodes held in the direction of the force")
    add("buckling", f"Load factor allowing for buckling and for the shape the part bends into must be at least {bar:g}: {bend['text']}", "Could it buckle or fold before it is overloaded?",
        bend["value"] is not None and bend["value"] >= bar, bend["value"], bar, ">=", "x load", bend["note"] + assumes)
    add("mesh_convergence", f"Refining the mesh from {runs[-2]['tets']} to {fine['tets']} elements must change the load curve by at most {100 * tol:g} %: {100 * j['change']:.2g} %."
        + SC.loosened(100 * tol, 100 * MAX_MESH_CHANGE, "mesh-change"), "Is the mesh fine enough to trust the number?", j["change"] <= tol, 100 * j["change"], 100 * tol, "<=", "%",
        "collapse factors when both meshes reach collapse, otherwise the load at equal displacement; the finest mesh is judged")
    worst = max(r["equilibrium_error"] for r in runs)
    add("equilibrium", f"Loads, internal forces and reactions must balance to {10 * TOL:g}: {worst:.1e}.", "Did the solver converge?", worst <= 10 * TOL, worst, 10 * TOL, "<=", "relative",
        "at the last load of each run; stress never above the yield surface")
    res["row_names"] = names
    return {"name": name, "pass": all(r["pass"] for r in rows), "rows": rows, "result": res}, M


def _settled(a, b, limit):
    """whether a plastic strain can be judged from its values on the last two meshes: it changes little, or both are next to nothing beside the limit"""
    return abs(b - a) <= STRAIN_SETTLED * b or (limit is not None and max(a, b) <= 0.01 * limit)


def _judge(runs, bar, lim_p=None):
    """values of the last mesh moved to the unsafe side by the change from the mesh before it"""
    a, b = runs[-2:]
    change = _curve_change(a, b)
    out = {"change": change, "collapse": b["collapse_factor"] * max(0.0, 1 - change), "strain": math.inf, "strain_once": math.inf, "set": math.inf, "reverse": math.inf,
           "strain_settled": False, "strain_before": None}
    if b["service"]:
        before = a["service"] or {"max_plastic_strain": 0.0, "permanent_set_mm": 0.0, "reverse_plastic_strain": 0.0}
        for k, key, times in (("strain", "max_plastic_strain", STRAIN_SHIFT), ("strain_once", "max_plastic_strain", 1), ("set", "permanent_set_mm", 1), ("reverse", "reverse_plastic_strain", 1)):
            out[k] = b["service"][key] + times * abs(b["service"][key] - before[key])
        out["strain_before"] = before["max_plastic_strain"]
        out["strain_settled"] = bool(_settled(before["max_plastic_strain"], b["service"]["max_plastic_strain"], lim_p))
    return out


def second_order(mesh, mat, fixes, loads, cap, shape=None, marks=(), log=None):
    """climb() on one mesh, with the plastic strain, displacement and permanent set at load factor 1 when that is a mark. Returns (model, dict)."""
    M = SecondOrder(mesh, mat)
    for fx in fixes:
        M.fix(**fx)
    for ld in loads:
        M.load(**ld)
    M.start(shape)
    r = M.climb(cap, 0.25 * cap, marks, log)
    out = {"tets": int(len(M.nodes)), "factor": r["factor"], "end": r["end"], "why": r["why"], "curve": r["curve"], "newton_steps": M.iterations, "service": None}
    s1 = r["states"].get(1.0)
    if s1 is not None:
        sv = {"max_plastic_strain": float(M.strain_max(s1).max()), "max_displacement_mm": float(np.linalg.norm(s1.u.reshape(-1, 3), axis=1).max()), "permanent_set_mm": 0.0, "reverse_plastic_strain": 0.0}
        if s1.p.any():
            now, todo = s1, [0.5, 0.0]
            while todo:
                try:
                    now = M.settle(now, todo[0], now.u * (todo[0] / now.lam))
                    todo.pop(0)
                except PlasticError:
                    if len(todo) > 8:
                        raise
                    todo.insert(0, 0.5 * (now.lam + todo[0]))
            sv["permanent_set_mm"] = float(np.linalg.norm(now.u.reshape(-1, 3), axis=1).max())
            sv["reverse_plastic_strain"] = float(M.corner_max(now.p - s1.p).max())
        out["service"] = sv
    return M, out


def _sharp_corner(B, sy):
    """the most stressed element at a sharp inside corner of the buckling model, or None: {"at", "stress"}; elastic stress at the service load, cut off at yield"""
    pairs, _ = B._corner_edges()
    if not len(pairs):
        return None
    sharp = np.zeros(B.mesh.nvertices, bool)
    sharp[pairs] = True
    touch = np.nonzero(sharp[B.mesh.t[:4]].sum(0) >= 2)[0]  # elements with an edge in the corner
    if not len(touch):
        return None
    vm = B.von_mises(B.sig[False] + B.sig[True])[touch].max(1)
    k = int(vm.argmax())
    if vm[k] < CORNER_IDLE * sy:
        return None
    t = B.mesh.t[:4, touch[k]]
    return {"at": B.mesh.p[:, t[sharp[t]]].mean(1).tolist(), "stress": min(float(vm[k]), sy)}


def _bent(spec, first, last, mat, j, runs, bar, symmetry, res, limits, lim_p, log=None):
    """what an unchanged shape leaves out. Linear buckling on the first mesh gives the elastic factor and a mode. Three things then bound the load factor, and the lowest is judged:
    the AISC 360 column curve; with buckling NEAR the collapse load, the second-order collapse load of the part with an imperfection in the shape of that mode, on the first and the last mesh;
    with buckling further off, 1 / (1 / collapse + SHAPE_LOSS / buckling). Strain and set at the service load are raised to their second-order values (in j) when `limits` are asked for."""
    from . import solid_buckling as SB
    note = ("linear buckling of the perfect shape on the first mesh (solid_buckling.py); column curve of AISC 360; thin curved shells need solid_buckling with a knock-down of their own. ")
    out = {"text": "", "note": note, "value": None, "corner": None, "said": "", "displacement": 0.0}
    fixes, loads = spec["fixes"], spec["loads"]
    try:
        B, r = SB.run(mesh=first, fixes=fixes, loads=loads, E=mat.E, nu=mat.nu, modes=1, sy=mat.sy, symmetry=symmetry, reverse=False)
    except (SB.BucklingError, ValueError) as e:
        out["text"] = f"NOT SOLVED ({e})."
        out["corner"] = {"at": [math.nan] * 3, "stress": math.nan} if lim_p is not None else None
        return out
    if lim_p is not None:
        out["corner"] = _sharp_corner(B, mat.sy)
    lam = r["factors"][0] if r["factors"] else None
    shell = r.get("thin_curved")
    if lam is not None and shell:  # small dents matter in a thin curved wall
        kd = SB.cylinder_knockdown(min(shell["radius_over_thickness"], 1499.0), 1.0)
        lam *= kd
        out["note"] += f"The wall is thin and curved (radius / thickness about {shell['radius_over_thickness']:.3g}), so the elastic factor was multiplied by {kd:.2g} (NASA SP-8007). "
    res["buckling_factor"] = lam
    squash = j["collapse"]
    if lam is None:
        out["value"] = res["judged"]["with_buckling"] = squash
        out["text"] = f"no buckling under this load, so it stays {squash:.3g}."
        return out
    if SB.column_curve(squash, lam) < bar <= squash and runs[-1]["end"] == "cap":  # the run was stopped early: the true collapse load may be higher and the curve with it
        _, more = solve_mesh(first, mat, fixes, loads, 2.3 * lam)
        squash = max(squash, more["collapse_factor"] * max(0.0, 1 - j["change"]))
    column, simple = SB.column_curve(squash, lam), 1 / (1 / squash + SHAPE_LOSS / lam) if squash > 0 else 0.0
    sv = runs[-1]["service"]
    at_service = bool(limits and sv and lam < NEAR_SERVICE and runs[-1]["first_yield_factor"] * (1 - SHAPE_LOSS / lam) <= 1)
    wanted = column >= bar and (lam < NEAR * squash or simple < bar)
    text = f"elastic buckling at {lam:.3g} x and collapse of the unchanged shape at {squash:.3g} x (or more) give {column:.3g} by the column curve"
    if not (wanted or at_service):
        v = min(column, simple) if lam >= NEAR * squash else column
        out["value"] = res["judged"]["with_buckling"] = v
        out["text"] = text + (f"; buckling is far off, and 1 / (1 / collapse + {SHAPE_LOSS:g} / buckling) gives {simple:.3g}." if lam >= NEAR * squash else ".")
        return out
    if r["supports_judged"] != "as modelled":
        why = f"the lowest mode is {r['supports_judged']}, which the cut model cannot bend into: model the whole part"
        seconds = []
    else:
        seconds, why = [], None
        try:
            for m in (first, last):
                if m is last:
                    B, _ = SB.run(mesh=m, fixes=fixes, loads=loads, E=mat.E, nu=mat.nu, modes=1, sy=mat.sy, symmetry=symmetry, reverse=False)
                mode = B.modes[0] * (-1.0 if float(B.modes[0] @ B.f) < 0 else 1.0) * IMPERFECTION * B.scale  # towards where the load bends the part anyway
                M2, q = second_order(m, mat, fixes, loads, CAP * bar if wanted else 1.0, mode, (1.0,), log)
                seconds.append(q)
                if q["factor"] < 0.97 * bar and wanted:  # finer meshes only get softer
                    break
        except (PlasticError, SB.BucklingError) as e:
            why = str(e)
    res["second_order"] = seconds
    if why:
        out["text"] = text + f". The bent shape has to be solved here (buckling is within {NEAR:g} x collapse, or yield is near a limit): NOT SOLVED ({why})."
        out["value"] = None
        j.update(strain=math.inf, set=math.inf, reverse=math.inf) if limits else None
        return out
    a, b = seconds[0], seconds[-1]
    change = abs(b["factor"] - a["factor"]) / max(b["factor"], 1e-300)
    bent = b["factor"] * max(0.0, 1 - change)
    res["judged"]["second_order"] = bent
    v = min(column, bent) if wanted else min(column, simple)
    out["value"] = res["judged"]["with_buckling"] = v
    if wanted:
        out["text"] = (text + f". Solved again on the shape the part bends into, with a first bow of {IMPERFECTION * B.scale:.3g} mm: " + (f"still stable at {b['factor']:.4g} x, where the run was stopped (a LOWER BOUND)" if b["end"] == "cap"
                       else f"no stable equilibrium was found above {b['factor']:.4g} x ({b['why']})") + f"; " + (f"{bent:.4g} x after taking off the change between the meshes" if len(seconds) > 1 else "already too low on the first mesh, which is the stiffer one") + f". The lower one counts: {v:.3g}.")
    else:
        out["text"] = text + "."
    if b["service"] and a["service"]:
        sa, sb = a["service"], b["service"]
        out["displacement"] = sb["max_displacement_mm"]
        if limits:
            x, y = sa["max_plastic_strain"], sb["max_plastic_strain"]
            out["said"] = ", or the value on the bent shape where that is larger"
            if not _settled(x, y, lim_p) and y + STRAIN_SHIFT * abs(y - x) > j["strain"]:
                j["strain_settled"], j["strain_before"] = False, x
            j["strain"] = max(j["strain"], y + STRAIN_SHIFT * abs(y - x))
            for k, key in (("set", "permanent_set_mm"), ("reverse", "reverse_plastic_strain")):
                j[k] = max(j[k], sb[key] + abs(sb[key] - sa[key]))
    elif limits:
        j.update(strain=math.inf, set=math.inf, reverse=math.inf)
    return out


def solid_plastic(job, out, log, **opts):
    """Elastic-plastic strength of a STEP/STL part (von Mises, quadratic tets, two meshes): collapse load factor, plastic strain at the service load, permanent set after unloading; simulation only.

    job: the plastic_check spec. Writes solid_plastic.json and the finest mesh's fields at the service load and after unloading as solid_plastic.npz."""
    spec = {**job, **opts}
    res, M = _check(spec, job.get("_dir") or "", log)
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "solid_plastic.json")
    with open(path, "w") as f:
        json.dump({**res, "label": LABEL, "study": "plastic"}, f, indent=1, default=float)
    outputs = {"summary": path}
    if M is not None and getattr(M, "service", None) is not None and not res["result"]["error"]:
        nv = M.mesh.nvertices
        outputs["results_npz"] = os.path.join(out, "solid_plastic.npz")
        s1, s0 = M.service, M.unloaded if M.service.p.any() else None
        np.savez_compressed(outputs["results_npz"], points=M.mesh.p[:, :nv].T, tets=M.mesh.t[:4].T, displacement=s1.u.reshape(-1, 3)[:nv], plastic_strain=s1.p.max(1), von_mises=von_mises(s1.stress).max(1),
                            permanent_displacement=np.zeros((nv, 3)) if s0 is None else s0.u.reshape(-1, 3)[:nv], residual_von_mises=np.zeros(len(s1.p)) if s0 is None else von_mises(s0.stress).max(1))
    j = res["result"].get("judged", {})
    sv = (res["result"]["runs"][-1]["service"] if res["result"]["runs"] else None) or {}
    log("solid_plastic_solved", ok=res["pass"], collapse=j.get("collapse"))
    checks = {n: {"pass": r["pass"], "value": r["value"], "limit": r["limit"], "min" if r["op"] == ">=" else "max": r["limit"], "text": r["text"]} for n, r in zip(res["result"]["row_names"], res["rows"])}
    return {"outputs": outputs, "checks": checks,
            "metrics": {"collapse_factor": j.get("collapse"), "max_plastic_strain": sv.get("max_plastic_strain"), "permanent_set_mm": sv.get("permanent_set_mm"), "label": LABEL}}
