"""Linear (eigenvalue) buckling of 3D solids on top of solid_fea.py: simulation only, nothing built.

Pipeline: Netgen tets -> 10-node quadratic tets (mid-edge nodes on the CAD surface) -> linear static prestress -> initial-stress
stiffness Kg from the quadratic element stress field -> (K + Kc + lambda Ks) phi = 0, where Kc comes from the constant loads and Ks
from the scaled loads. lambda is the factor on the scaled loads at which the perfect, elastic part buckles.

  Kg(u, v) = integral of sigma_ij u_k,i v_k,j dV                                    (stress stiffness, all three displacement parts)
  KL(u, v) = p * integral over the face of v . [(div u) n - (grad u)^T n] dA        (pressure turns with the surface; a "follower" load)
KL is symmetric for a closed surface or a surface whose rim is held; otherwise its symmetric part is used and the asymmetry is
reported. Dropping it overstates the critical pressure of a ring by 4/3 (docs/benchmarks/solid_buckling.md), so it is on by default.

Eigenproblem: A = -Ks is indefinite, B = K + Kc is symmetric positive definite, so A phi = mu B phi is solved with B as the metric and
lambda = 1/mu. The largest mu > 0 is the lowest buckling factor, the most negative mu is the lowest factor with the load reversed. Each
mode is checked with || A phi - mu B phi ||_(B^-1) / (|mu| ||phi||_B), a bound on the relative distance from mu to a true eigenvalue.

Linear solves: own multifrontal Cholesky with a geometric nested-dissection ordering (4 x faster than SuperLU with the same ordering on 92k dofs);
when the largest separator says a factorisation would be too big, pyamg-preconditioned CG, and a loud BucklingError if that stalls.

WHAT THIS IS NOT. Linear buckling is an upper estimate for a perfect part: no imperfections, no plasticity, no contact, no change of
shape before buckling. Thin curved shells really buckle far lower: NASA/SP-8007-2019 (REV), p. 16 eqs. (9)-(10), gives
gamma = 1 - 0.901 (1 - exp(-sqrt(R/t)/16)) for axially compressed isotropic cylinders with R/t < 1500 (0.45 at R/t 200).
Pass it as `knockdown`; `cylinder_knockdown(R, t)` computes it. A part with a thin curved wall and no `knockdown` is rejected (`thin_curved`).
No positive factor (a part in tension): the value reported is a lower bound, the factor up to which K + lambda Ks was shown positive definite.
Strength: when a yield stress is known the judged factor follows the AISC E3 column curve (see `column_curve`), never the elastic one alone.

`buckling_fixes` (same form as fixes) replaces the supports in the eigenvalue step only. A model cut at a symmetry plane finds only
symmetric modes; a second run with antisymmetry there (release the normal, hold the in-plane dofs) finds the others.
Extra load keys on top of solid_fea's vocabulary: "constant": true (not scaled by lambda: preload, dead weight), "follower": false
(pressure keeps its direction), and {"gravity": [gx, gy, gz]} in m/s^2 with `density_kg_m3`."""
import json
import math
import os
import warnings

import numpy as np
import scipy.sparse as sp
from scipy.linalg.blas import dsyrk, dtrsm
from scipy.linalg.lapack import dpotrf, dtrtrs
from scipy.sparse.linalg import ArpackError, LinearOperator, cg, eigsh, lobpcg

from . import solid_common as SC
from . import solid_fea as SF

LABEL = SF.LABEL
DEFAULT_MIN_LOAD_FACTOR = 3.0  # MY CHOICE, used (and labelled) when the spec gives none; not from a standard
DEFAULT_MAX_MESH_CHANGE = 0.05  # brief: 5 % between the two meshes
MAX_RESIDUAL = 1e-4            # MY CHOICE: bound on the relative eigenvalue error left by the solver (0.01 %; round-off alone gives 1e-5 on very slender parts)
NO_BUCKLING_STRAIN = 0.1       # MY CHOICE: modes are searched up to a typical stress of 0.1 E, or 4 x yield if that is higher
STRESS_QUANTILE = 0.99         # MY CHOICE: "buckling stress" = von Mises exceeded in 1 % of the volume (skips point singularities at clamps)
MODE_QUANTILE = 0.90           # MY CHOICE: same idea inside the member that buckles, weighted by the strain energy of the mode
MAX_ASYMMETRY = 0.05           # MY CHOICE: above this share of non-conservative pressure force the dead-load answer is solved as well
MAX_STRAIN = 0.05              # MY CHOICE: typical stress / E at the required load above which small-strain linear buckling is not accepted
DIRECT_MAX_SEPARATOR = 3500    # MY CHOICE: dofs in the largest separator; above this the iterative route is used 
DIRECT_MAX_DOFS = 400000       # MY CHOICE: memory guard for the direct route
PROOF_SPAN = 10.0              # with no positive factor, stability is proved up to this x the limit, and that is the value reported
THIN_RT = 10.0                 # MY CHOICE: radius / thickness above which a curved wall counts as a thin shell (SP-8007 gamma there: 0.84)
SHELL_PATCH = 3.0              # MY CHOICE: a thin curved patch smaller than 3 R t cannot hold one shell buckle (classical half-wave 1.73 sqrt(R t)):
#                                the ligament between a bolt hole and a round rim is not a shell
CG_TOL, CG_MAXITER = 1e-11, 400


CORNER_CAD = 25.0              # degrees. MY CHOICE: a fillet facet that spans 90 degrees still reads tangent to within 6 (120 degrees: 11), so more than this is a corner
CORNER_FLAT = 75.0             # degrees. MY CHOICE: flat facets round a 90 degree fillet turn by at most 45 an edge, so only more than this is surely a corner; less counts in full
# Known error of the peak stress after it is moved by the change between the two meshes, measured 1 Jan 2027 on parts with a known answer at 8-14 starting sizes each,
# the largest as big as the part (table in docs/benchmarks/solid_buckling.md). The peak is raised by it before it meets its limit; a spec may raise it, never lower it.
STRESS_BAND = 0.40             # STEP/BREP: worst 25.3 % low, true / judged 1.34 (0.4 mm web, 7 mm elements); holes, notches and fillets at worst 11.1 % low, 1.13
STRESS_BAND_FACETS = 0.50      # STL, whose flat facets leave out part of a fillet: worst 28.9 % low, true / judged 1.41 (hole d 8, elements as big as the part)
SCRAP_ELEMENTS, SCRAP_VOLUME = 10, 1e-3  # MY CHOICE: a mode with half its energy in so few elements AND in so small a share of the part is a wrinkle of a sliver,
SCRAP_SURE = 1e-6              # or in this small a share whatever their number (slivers of the K mold: 1-9 elements, 1e-9 to 1e-3; its real modes: over 88 elements, over 1e-2; a d 4 to 8 pin on a 100 mm block: 12 or more)
SLIVER = 2e-4                  # MY CHOICE: an STL facet lower than this x the part size is called a sliver in a message

BucklingError = SC.SolidError


# ---------------------------------------------------------------- what an STL file itself says
def _on_segments(x, seg, tol):
    """for points x (k, n, 3): True for each n whose k points all lie within tol of some segment in seg (m, 2, 3)"""
    from scipy.spatial import cKDTree
    if len(seg) == 0 or x.shape[1] == 0:
        return np.zeros(x.shape[1], dtype=bool)
    a, d = seg[:, 0], seg[:, 1] - seg[:, 0]
    L = np.linalg.norm(d, axis=1)
    step = max(float(np.median(L)), tol)
    n = np.maximum(np.ceil(L / step).astype(int), 1)
    own = np.repeat(np.arange(len(seg)), n)
    t = (np.arange(len(own)) - np.repeat(np.cumsum(n) - n, n) + 0.5) / n[own]
    tree = cKDTree(a[own] + t[:, None] * d[own])
    ok = np.ones(x.shape[1], dtype=bool)
    for p in x:
        for i, near in enumerate(tree.query_ball_point(p, 0.5 * step + tol)):
            if ok[i]:
                j = np.unique(own[near]) if near else []
                ok[i] = bool(len(j)) and float(np.linalg.norm(p[i] - a[j] - np.clip(np.einsum("ij,ij->i", p[i] - a[j], d[j]) / L[j] ** 2, 0, 1)[:, None] * d[j], axis=1).min()) <= tol
    return ok


def stl_facts(path):
    """{"corners": inside edges of the file that turn by more than CORNER_FLAT, (m, 2, 3); "slivers": facets lower than SLIVER x the part; "thinnest_mm"}"""
    import trimesh
    m = trimesh.load(str(path), file_type="stl", process=False)
    t = m.triangles
    high = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) / np.maximum(np.linalg.norm(t - np.roll(t, 1, axis=1), axis=2).max(axis=1), 1e-300)
    limit = SLIVER * float(np.ptp(t.reshape(-1, 3), axis=0).max())
    m.merge_vertices()
    k = (m.face_adjacency_angles > math.radians(CORNER_FLAT)) & ~m.face_adjacency_convex
    return {"corners": m.vertices[m.face_adjacency_edges[k]], "slivers": int((high < limit).sum()), "sliver_mm": limit, "thinnest_mm": float(high.min())}


# ---------------------------------------------------------------- closed-form helpers used by the checks
def column_curve(squash, elastic):
    """load factor at failure from the yield factor and the elastic buckling factor: AISC 360 section E3 column curve written in load factors.
    Fcr = 0.658^(Fy/Fe) Fy for Fy/Fe <= 2.25, else 0.877 Fe. Read 1 Jan 2027 in Purdue CE 470 (Varma), Ch. 4, eqs. (4.3), (4.4), pp. 7-8."""
    if squash <= 0 or elastic <= 0:
        return 0.0
    r = squash / elastic
    return squash * 0.658 ** r if r <= 2.25 else 0.877 * elastic


def cylinder_knockdown(radius, thickness):
    """NASA/SP-8007-2019 (REV) p. 16 eqs. (9)-(10): isotropic cylinder, axial compression, R/t < 1500."""
    rt = float(radius) / float(thickness)
    if not 0 < rt < 1500:
        raise ValueError("solid_buckling: the SP-8007 cylinder knock-down is for 0 < R/t < 1500")
    return 1 - 0.901 * (1 - math.exp(-math.sqrt(rt) / 16))


# ---------------------------------------------------------------- linear solver for one SPD matrix
_CUTS = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 0], [1, -1, 0], [1, 0, 1], [1, 0, -1], [0, 1, 1], [0, 1, -1]], float)


def _nested_dissection(G, X, leaf=60):
    """fill-reducing node order by recursive coordinate bisection of node graph G (csr) with positions X. Returns (order, largest separator,
    blocks): blocks = [(number of nodes, child blocks)] in elimination order, a leaf or a separator each."""
    out, blocks, biggest = [], [], [0]
    mark = np.zeros(len(X), dtype=bool)

    def rec(idx):
        if len(idx) <= leaf:
            out.append(idx)
            blocks.append((len(idx), ()))
            return len(blocks) - 1
        x = X[idx]
        h = len(idx) // 2
        ways = _CUTS if len(idx) > 1000 else np.eye(3)[[int(np.argmax(np.ptp(x, axis=0)))]]
        best = None
        for d in ways:  # a cut across the longest side can run along the inside of a bent sheet: on big pieces try several and keep the smallest
            o = np.argsort(x @ d, kind="stable")
            lt, rt = idx[o[:h]], idx[o[h:]]
            mark[rt] = True
            sub = G[lt]
            hit = np.add.reduceat(mark[sub.indices].astype(np.int64), sub.indptr[:-1]) > 0  # every row holds its own diagonal: no empty rows
            mark[rt] = False
            if best is None or hit.sum() < best[2].sum():
                best = lt, rt, hit
        left, right, touch = best
        sep = left[touch]
        biggest[0] = max(biggest[0], len(sep))
        below = (rec(left[~touch]), rec(right))
        out.append(sep)
        blocks.append((len(sep), below))
        return len(blocks) - 1
    rec(np.arange(len(X)))
    return np.concatenate(out), biggest[0], blocks


class _Cholesky:
    """multifrontal Cholesky of a sparse symmetric matrix already in nested-dissection order: one dense LAPACK step per block. SuperLU took 69 s for
    a 92k-dof bent sheet where this takes a few seconds (1 Jan 2027). Raises NotDefinite when a pivot is not positive, so success proves the matrix
    positive definite (up to round-off)."""

    class NotDefinite(RuntimeError):
        pass

    def __init__(self, A, sizes, children):
        """A: csr, full pattern; sizes: dofs per block; children: blocks whose update goes into this one"""
        A = A.tocsr()
        A.sort_indices()
        self.n, self.parts = A.shape[0], []
        ends = np.cumsum(sizes)
        local = np.zeros(self.n, dtype=np.int64)
        update = {}
        for k, (e, size, below) in enumerate(zip(ends, sizes, children)):
            s = int(e - size)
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
                F[np.ix_(q, q)] += S  # `local` is increasing on i, so lower stays lower
            if size:
                L, info = dpotrf(F[:size, :size], lower=1, clean=1)
                if info != 0:
                    raise self.NotDefinite(f"pivot {s + info} of {self.n} is not positive")
                L21 = dtrsm(1.0, L, F[size:, :size], side=1, lower=1, trans_a=1) if len(rest) else np.zeros((0, size))
                self.parts.append((s, int(e), rest, L, L21))
                if len(rest):
                    update[k] = (rest, dsyrk(-1.0, L21, beta=1.0, c=F[size:, size:], lower=1))
                    continue
            update[k] = (rest, F[size:, size:])

    def solve(self, b):
        x = np.array(b, float)
        for s, e, rest, L, L21 in self.parts:
            x[s:e] = dtrtrs(L, x[s:e], lower=1)[0]
            if len(rest):
                x[rest] -= L21 @ x[s:e]
        for s, e, rest, L, L21 in reversed(self.parts):
            if len(rest):
                x[s:e] -= x[rest] @ L21
            x[s:e] = dtrtrs(L, x[s:e], lower=1, trans=1)[0]
        return x


class _SPDSolver:
    def __init__(self, K, free, X, kind="auto"):
        """K full csr, free = free dof indices, X = dof positions (3, N)."""
        N = K.shape[0]
        node = sp.csr_matrix((np.ones(N), (np.arange(N), np.arange(N) // 3)), shape=(N, N // 3))
        pat = sp.csr_matrix((np.ones(K.nnz), K.indices, K.indptr), shape=K.shape)
        order, sep, blocks = _nested_dissection((node.T @ pat @ node).tocsr(), X[:, ::3].T)
        self.n, self.iterations = len(free), 0
        direct_ok = 3 * sep <= DIRECT_MAX_SEPARATOR and self.n <= DIRECT_MAX_DOFS
        if kind == "auto":
            kind = "direct" if direct_ok else "amg"
        self.info = {"dofs": int(self.n), "largest_separator_dofs": int(3 * sep)}
        self.Kff = K[free][:, free].tocsr()
        if kind == "direct":
            isfree = np.full(N, -1, dtype=np.int64)
            isfree[free] = np.arange(len(free))
            q = isfree[(3 * order[:, None] + np.arange(3)).ravel()]
            first = np.concatenate([[0], np.cumsum([3 * n for n, _ in blocks])])
            held = np.concatenate([[0], np.cumsum(q >= 0)])
            self.blocks = np.diff(held[first]), [below for _, below in blocks]
            self.q = q[q >= 0]
            try:
                self.lu = _Cholesky(self.Kff[self.q][:, self.q], *self.blocks)
            except (_Cholesky.NotDefinite, MemoryError) as e:
                raise BucklingError(f"factorisation failed ({e}): singular stiffness or not enough memory") from e
            self.info["kind"] = "direct (multifrontal Cholesky, nested dissection)"
        elif kind == "amg":
            import pyamg
            comp, x = free % 3, X[:, free]
            self.ml = pyamg.smoothed_aggregation_solver(self.Kff, B=_rigid_modes(comp, x), max_coarse=2000)
            self.M = self.ml.aspreconditioner()
            self.info["kind"] = "pyamg smoothed aggregation + CG"
        else:
            raise ValueError(f"solid_buckling: solver must be auto, direct or amg, not {kind!r}")
        self.kind = kind

    def definite(self, A):
        """True proves the symmetric matrix A (same free dofs) positive definite, up to round-off: every pivot of its Cholesky factor is positive."""
        try:
            _Cholesky(A.tocsr()[self.q][:, self.q], *self.blocks)
        except _Cholesky.NotDefinite:
            return False
        except MemoryError as e:
            raise BucklingError("stability factorisation: not enough memory") from e
        return True

    def solve(self, b):
        b = np.asarray(b, float).ravel()
        if self.kind == "direct":
            x = np.empty_like(b)
            x[self.q] = self.lu.solve(b[self.q])
            return x
        if not b.any():
            return np.zeros_like(b)
        count = [0]

        def tick(_):
            count[0] += 1
        x, _ = cg(self.Kff, b, rtol=CG_TOL, atol=0.0, maxiter=CG_MAXITER, M=self.M, callback=tick)
        rel = float(np.linalg.norm(self.Kff @ x - b) / np.linalg.norm(b))
        self.iterations += count[0]
        self.info["cg_iterations_total"] = self.iterations
        if not rel < 1e-8:
            raise BucklingError(f"iterative solver stalled at relative residual {rel:.1e} on {self.n} dofs, and the part is too big for a direct "
                                "factorisation: use a larger maxh_mm, symmetry, or a smaller region")
        return x


def _rigid_modes(comp, x):
    B = np.zeros((len(comp), 6))
    for c in range(3):
        B[comp == c, c] = 1.0
    for k, (a, b) in enumerate(((1, 2), (2, 0), (0, 1))):
        B[comp == a, 3 + k] = -x[b, comp == a]
        B[comp == b, 3 + k] = x[a, comp == b]
    return B


# ---------------------------------------------------------------- model
class BucklingModel(SF.Model):
    """solid_fea.Model with curved elements, constant and scaled load sets, gravity, and the buckling eigenproblem."""

    def __init__(self, points, tets, faces=None, face_ids=None, mid=None, density=None, cad_volume=None, stl_corners=None, **_):  # **_: so that a mesh dict can be passed whole
        super().__init__(points, tets, faces, face_ids)
        self._mid = mid or {}
        self.from_cad = cad_volume is not None and self._face_of is not None  # solid_common.mesh_curved gives it for STEP/BREP only: face_ids are then real CAD faces
        self.stl_corners = stl_corners
        self.exact_facets = mid is None and faces is None  # a mesh built by hand, not by a mesher from a file: its facets are the part
        from skfem import Basis
        self.density = density
        self.straightened = 0
        self.curved = False
        order = 3  # straight tets: grad . sigma . grad is cubic
        if mid:
            self.mesh, self.straightened = SC.curve_mesh(self.mesh, mid)
            order = 4
            self.curved = True
        self.basis = Basis(self.mesh, self.elem, intorder=order)
        self.sets = {False: np.zeros(self.basis.N), True: np.zeros(self.basis.N)}  # key: constant?
        self.pressures = []
        self.fixed_buckling = {}

    def load(self, select=None, force=None, pressure=None, gravity=None, constant=False, follower=True):
        if not (isinstance(constant, bool) and isinstance(follower, bool)):
            raise ValueError("solid_buckling: constant and follower must be true or false")
        if gravity is not None:
            if select is not None or force is not None or pressure is not None:
                raise ValueError("solid_buckling: a gravity load takes no select, force or pressure")
            if not self.density:
                raise ValueError("solid_buckling: a gravity load needs density_kg_m3")
            from skfem import LinearForm
            g = self.density * 1e-12 * np.asarray(gravity, float) * 1e3  # tonne/mm3 x mm/s2 = N/mm3

            @LinearForm
            def body(v, w):
                return g[0] * v[0] + g[1] * v[1] + g[2] * v[2]
            fv = body.assemble(self.basis)
            self.loads.append({"gravity_m_s2": list(map(float, gravity)), "resultant_n": [float(fv[c::3].sum()) for c in range(3)]})
        else:
            if (force is None) == (pressure is None):
                raise ValueError("solid_buckling: a load needs exactly one of force, pressure or gravity")
            fv = super().load(select, force=force, pressure=pressure)
            if pressure is not None and follower:
                self.pressures.append((self.facets(select), float(pressure), constant))
        self.loads[-1]["constant"] = constant
        self.sets[constant] += fv
        return fv

    def fix_buckling(self, select, dofs="xyz", on="faces"):
        """supports for the buckling step only; once used, they REPLACE the static ones there (e.g. antisymmetry on a symmetry plane)."""
        keep, self.fixed = self.fixed, self.fixed_buckling
        try:
            return self.fix(select, dofs, on)
        finally:
            self.fixed = keep

    def _free(self, D):
        mask = np.ones(self.basis.N, dtype=bool)
        mask[D] = False
        return np.nonzero(mask)[0]

    def _check_held(self, D, what):
        X = self.basis.doflocs
        R = _rigid_modes(D % 3, (X[:, D] - X.mean(axis=1, keepdims=True)) / self.scale) if len(D) else np.zeros((1, 6))
        if np.linalg.matrix_rank(R, tol=1e-6) < 6:
            raise ValueError(f"solid_buckling: the {what} leave the part free to move as a rigid body")

    def area(self, fac):
        """area of the curved faces: using the flat-triangle area would overload a round end face (4.6 % on a 12-sided cylinder mesh)."""
        from skfem import FacetBasis
        return float(FacetBasis(self.mesh, self.elem, facets=fac, intorder=4).dx.sum())

    def _strain_q(self, u, basis=None):
        G = np.asarray((basis or self.basis).interpolate(u).grad)
        return 0.5 * (G + np.transpose(G, (1, 0, 2, 3)))

    def _stress_q(self, u, basis=None):
        eps = self._strain_q(u, basis)
        s = 2 * self.mu * eps
        tr = self.lam * (eps[0, 0] + eps[1, 1] + eps[2, 2])
        for i in range(3):
            s[i, i] += tr
        return s

    def geometric_stiffness(self, s):
        from skfem import BilinearForm

        @BilinearForm
        def kg(u, v, w):
            return np.einsum("ij...,ki...,kj...->...", w["s"], u.grad, v.grad)
        return kg.assemble(self.basis, s=s).tocsr()

    def pressure_stiffness(self, constant):
        """symmetric and antisymmetric parts of KL for the follower pressures."""
        from skfem import BilinearForm, FacetBasis
        out = sp.csr_matrix((self.basis.N, self.basis.N))

        @BilinearForm
        def kl(u, v, w):
            n, gu = w.n, u.grad
            div = gu[0, 0] + gu[1, 1] + gu[2, 2]
            return sum(v[i] * (div * n[i] - sum(gu[j, i] * n[j] for j in range(3))) for i in range(3))
        for fac, p, c in self.pressures:
            if c == constant:
                out = out + p * kl.assemble(FacetBasis(self.mesh, self.elem, facets=fac, intorder=4)).tocsr()
        return 0.5 * (out + out.T), 0.5 * (out - out.T)

    def buckle(self, E, nu, modes=3, solver="auto", bound=None, prove_reverse=False, sy=None, symmetry=False, reverse=True):
        """solve; returns a dict with the positive factors (ascending), the lowest-magnitude negative factor, residual bounds and stresses.

        When there is no positive factor, `no_buckling_below` is the load factor (`bound`, or `cut` if that is lower) up to which K + lambda Ks was
        shown positive definite; the same for the reversed load when `prove_reverse` is set. Found modes are checked not to hide a lower one.
        `cut` is where the typical stress reaches the larger of 0.1 E and 4 x yield (`sy`): beyond it nothing is searched.
        reverse = False skips the search for the negative factor. symmetry: also solve with every combination of the symmetry planes made antisymmetric, and report the lowest modes of all of them.
        When the follower pressure is not conservative here, everything is solved again with dead pressure and the lower answer is reported."""
        from skfem.models.elasticity import lame_parameters, linear_elasticity
        if not (E > 0 and -1 < nu < 0.5):
            raise ValueError("solid_buckling: needs E > 0 and -1 < nu < 0.5")
        self.E, self.nu = float(E), float(nu)
        self.lam, self.mu = lame_parameters(self.E, self.nu)
        N = self.basis.N
        D = np.array(sorted(self.fixed), dtype=np.int64)
        X = self.basis.doflocs
        self._check_held(D, "fixes")
        if not self.sets[False].any():
            raise ValueError("solid_buckling: no scaled load (every load is constant or zero), so there is nothing to multiply")
        free = self._free(D)
        if np.abs(self.sets[False][free]).max() <= 1e-12 * np.abs(self.sets[False]).max():
            raise ValueError("solid_buckling: the scaled load acts only on faces that are held, so it loads nothing")
        K = linear_elasticity(self.lam, self.mu).assemble(self.basis).tocsr()
        lin = _SPDSolver(K, free, X, solver)
        u, sig, equil = {}, {}, 0.0
        for c in (False, True):
            u[c] = np.zeros(N)
            b = self.sets[c]
            if b.any():
                u[c][free] = lin.solve(b[free])
                r = (K @ u[c] - b)[free]  # error of the displacement in the energy norm, like the mode residual below
                equil = max(equil, math.sqrt(max(float(r @ lin.solve(r)), 0.0) / max(float(u[c] @ b), 1e-300)))
            sig[c] = self._stress_q(u[c])
        if not np.isfinite(equil) or equil > MAX_RESIDUAL:
            raise BucklingError(f"static prestress solve did not converge (relative error {equil:.1e})")
        self.K, self.D, self.u, self.u_sets = K, D, u[False] + u[True], u
        self.f = self.sets[False] + self.sets[True]
        self.sig = sig
        self.w = self.basis.dx
        self.mode_w = {1: None, -1: None}
        cases = [("as modelled", None, lin)]
        planes, base = self.symmetry_planes(D), D
        any_plane = bool(planes)
        if self.fixed_buckling:
            base = np.array(sorted(self.fixed_buckling), dtype=np.int64)
            self._check_held(base, "buckling_fixes")
            cases = [("buckling_fixes", self._free(base), None)]
            still = [q for q in planes if q["turned"] or np.isin(q["dofs"], base).any()]  # only a plane whose normal is really let go has had its other modes looked at
            if len(still) < len(planes):
                cases.append(("as modelled", None, lin))  # the released planes may still buckle the symmetric way
            planes = still
        self.symmetry, pinned = planes, 0
        if symmetry:
            if not any_plane:
                raise ValueError("solid_buckling: symmetry is true, but no flat face is held only along its normal")
            for q in planes:
                if q["turned"]:  # supports hold x, y and z: holding two of them on a slanting face also stops most of its normal motion (1 degree: 15 % too strong)
                    raise ValueError(f"solid_buckling: the symmetry face {q['label']} is not square to x, y or z, so its antisymmetric modes cannot be solved: turn the part until it is")
            for combo in range(1, 2 ** len(self.symmetry)):
                planes = [q for k, q in enumerate(self.symmetry) if combo >> k & 1]
                Da, extra = self._antisymmetric(base, planes)
                pinned += extra
                cases.append(("antisymmetric about " + ", ".join(q["label"] for q in planes), self._free(Da), None))
        kg = {c: self.geometric_stiffness(sig[c]) for c in (False, True) if self.sets[c].any()}
        kl = {c: self.pressure_stiffness(c) for c in kg}
        cut_stress = max(NO_BUCKLING_STRAIN * self.E, 4 * sy if sy else 0.0)  # MY CHOICE of 4: the column curve then loses at most 10 % to what is not searched
        cut = cut_stress / max(self.typical_stress(0.0, 1.0), 1e-300)
        cut_c = cut_stress / max(self.typical_stress(1.0, 0.0), 1e-300)
        args = (K, kg, kl, cases, modes, solver, cut, cut_c, prove_reverse, reverse)
        best, pressure = self._stability(True, *args), "follower" if self.pressures else None
        loose = any(q[1].nnz and abs(q[1]).max() > 1e-6 * max(abs(q[0]).max(), 1e-300) for q in kl.values())
        asym = best["asym"]
        if loose and (asym > MAX_ASYMMETRY or not best["pos"]):
            asym = max(asym, 1.0 if not best["pos"] else 0.0)
            dead = self._stability(False, *args)
            if dead["order"] < best["order"]:
                best, pressure = dead, "dead"
        out = {"buckled_under_constant_load": best["buckled"], "constant_load_factor": best["constant"], "constant_no_buckling_below": None if best["constant"] else cut_c,
               "static_residual": equil, "residual": best["residual"], "solver": best["solver"], "dofs": int(len(free)), "tets": int(self.mesh.nelements),
               "pressure_stiffness_asymmetry": asym, "pressure_model_judged": pressure, "pinned_rigid_motions": pinned,
               "symmetry_planes": [{k: q[k] for k in ("label", "axis", "normal", "point")} for q in self.symmetry], "supports_judged": best["case"], "factors": [], "reverse_factor": None}
        if best["buckled"]:
            return out
        pos, neg = best["pos"], best["neg"]
        self.free = pos[0][3] if pos else cases[0][1] if cases[0][1] is not None else free
        self.modes = np.zeros((len(pos), N))
        for k, q in enumerate(pos):
            self.modes[k, q[3]] = q[2] / np.abs(q[2]).max()
        for sign, q in ((1, pos[:1]), (-1, neg[:1])):
            if q:
                v = np.zeros(N)
                v[q[0][3]] = q[0][2]
                e = self._strain_q(v)
                tr = e[0, 0] + e[1, 1] + e[2, 2]
                self.mode_w[sign] = (self.lam * tr ** 2 + 2 * self.mu * np.einsum("ij...,ij...->...", e, e)) * self.w
        top = min(float(bound), cut) if bound else cut
        out.update({"factors": [q[0] for q in pos], "searched_up_to_factor": cut, "reverse_factor": neg[0][0] if neg else None,
                    "no_buckling_below": None if pos else top, "reverse_no_buckling_below": None if neg or not prove_reverse else top,
                    "stability_proof": "Cholesky factorisation" if best["solver"]["kind"].startswith("direct") else "converged iterative eigensolve only",
                    "thin_curved": self.thin_curved(), "typical_von_mises_mpa_at_factor_1": self.typical_stress(1.0, 1.0), "volume_mm3": float(self.w.sum()),
                    "peak_von_mises_mpa": max(self.peak_stress(1.0, 1.0), self.peak_stress(1.0, 0.0)), "straightened_elements": self.straightened})
        return out

    def _stability(self, follower, K, kg, kl, cases, modes, solver, cut, cut_c, prove_reverse, reverse):
        """lowest factors over all support cases, with the pressure turning with the surface (follower) or not."""
        pos, neg, const, res, asym, info, judged = [], [], [], 0.0, 0.0, None, cases[0][0]
        for name, free, lin in cases:
            if free is None:
                free = self._free(self.D)
            lin = lin or _SPDSolver(K, free, self.basis.doflocs, solver)
            info = lin.info
            part = {c: (kg[c] + kl[c][0] if follower else kg[c]).tocsr() for c in kg}
            skew = {c: kl[c][1][free][:, free] for c in kg} if follower else {}
            A, B = -part[False][free][:, free].tocsr(), lin.Kff

            def asymmetry(terms, v, Bm, solver_):
                g = sum(f * (skew[c] @ v) for c, f in terms) if skew else np.zeros(len(v))
                return math.sqrt(max(float(g @ solver_.solve(g)), 0.0) / float(v @ (Bm @ v))) if np.any(g) else 0.0
            if True in kg:
                Ac = -part[True][free][:, free].tocsr()
                q, _ = self._eigs(Ac, B, lin, 1, cut_c)
                self._prove(Ac, B, lin, q[0][0] if q else None, cut_c, 1.0)
                if q:
                    const.append((q[0][0], name))
                    res = max(res, q[0][1])
                    asym = max(asym, asymmetry([(True, q[0][0])], q[0][2], B, lin))
                    if q[0][0] <= 1.0:
                        continue
                lin = _SPDSolver((K + part[True]).tocsr(), free, self.basis.doflocs, lin.kind)
                B = lin.Kff
            p, n = self._eigs(A, B, lin, modes, cut, reverse or prove_reverse)
            self._prove(A, B, lin, p[0][0] if p else None, cut, 1.0)
            if prove_reverse:
                self._prove(A, B, lin, -n[0][0] if n else None, cut, -1.0)
            if p:
                asym = max(asym, asymmetry([(False, p[0][0])] + ([(True, 1.0)] if True in kg else []), p[0][2], B, lin))
            res = max([res] + [q[1] for q in p + n[:1]])
            pos += [(*q, free, name) for q in p]
            neg += [(*q, free, name) for q in n[:1]]
        pos.sort(key=lambda q: q[0])
        neg.sort(key=lambda q: -q[0])
        c = min(const) if const else None
        buckled = bool(c and c[0] <= 1.0)
        judged = c[1] if buckled else pos[0][4] if pos else judged
        inf = math.inf
        return {"pos": [] if buckled else pos[:modes], "neg": [] if buckled else neg, "constant": c[0] if c else None, "buckled": buckled, "residual": res,
                "asym": asym, "solver": info, "case": judged,
                "order": (min(c[0] if c else inf, 1.0 if buckled else inf), 0.0) if buckled else (1.0 + 1e-12, min(pos[0][0] if pos else inf, c[0] if c else inf))}

    # ---------------------------------------------------------------- symmetry planes
    def symmetry_planes(self, D):
        """flat faces that the held dofs D hold only along their normal: a cut through a symmetric part, or a real frictionless guide; a mesh cannot
        tell. `dofs` = the normal dofs that only this face holds (not those on an edge shared with another support)."""
        m, fac = self.mesh, self.bfacets
        T = m.facets[:, fac]
        held = np.zeros(self.basis.N, dtype=bool)
        held[D] = True
        corner = self.basis.nodal_dofs[0] // 3  # vertex -> P2 node
        out = []
        for q in SC.guide_planes(m, self.basis, D):
            on = np.zeros(self.basis.N // 3, dtype=bool)
            on[q["nodes"]] = True
            other = fac[held[3 * corner[T] + q["axis"]].all(axis=0) & ~on[corner[T]].all(axis=0)]
            keep = self.basis.get_dofs(other).all() if len(other) else []
            d = 3 * np.asarray(q["nodes"]) + q["axis"]
            out.append({**q, "dofs": d[~np.isin(d, keep)], "turned": abs(q["normal"][q["axis"]]) < 1 - 1e-8})  # by more than 0.008 degrees
        return [q for q in out if len(q["dofs"])]

    def _antisymmetric(self, D, planes):
        """fixed dofs with the given planes made antisymmetric: normal released, in-plane dofs held. A rigid motion that this sets free (the whole
        part of a ring under pressure can turn) is pinned at single nodes. Returns (dofs, number of pinned motions)."""
        fixed = set(D.tolist())
        for q in planes:
            fixed -= set(q["dofs"].tolist())
        for q in planes:
            fixed |= {int(3 * n + c) for n in q["nodes"] for c in range(3) if c != q["axis"]}
        D = np.array(sorted(fixed), dtype=np.int64)
        X = self.basis.doflocs
        x = (X - X.mean(axis=1, keepdims=True)) / self.scale
        R = _rigid_modes(np.arange(X.shape[1]) % 3, x)
        _, sv, Vt = np.linalg.svd(R[D], full_matrices=True)
        rank = int((sv > 1e-6 * max(sv.max(), 1.0)).sum())
        if rank == 6:
            return D, 0
        from scipy.linalg import qr
        free = self._free(D)
        _, _, piv = qr((R[free] @ Vt[rank:].T).T, mode="economic", pivoting=True)
        return np.sort(np.concatenate([D, free[piv[:6 - rank]]])), 6 - rank

    @staticmethod
    def _prove(A, B, lin, found, top, sign):
        """no instability at sign * lambda for 0 <= lambda <= (just below the factor found, or `top` when none was found). K + Kc is positive
        definite at 0, and the lowest eigenvalue is concave in lambda, so one positive definite matrix at the far end covers the whole range."""
        lam = top if found is None else found * (1 - 1e-3)
        if lin.kind == "direct":
            if not lin.definite(B - sign * lam * A):
                raise BucklingError(f"stability check failed at factor {lam:.4g}: there is a buckling mode below it that the eigensolver did not return")
        return lam

    def thin_curved(self):
        """curved walls with radius / thickness > THIN_RT. Curvature = turn of the normal inside one boundary facet (exact for quadratic
        facets that follow a CAD surface, 0 on a flat face); thickness = distance straight through to the far side; a patch
        smaller than one shell buckle (SHELL_PATCH) is ignored. Facets of a straight-sided
        mesh carry no curvature, so there neighbours that meet at 0.5-50 degrees count as one curved wall.
        Returns {"radius_over_thickness" (typical), "area_fraction"} over the walls above the limit, or None when there are none."""
        m, fac = self.mesh, self.bfacets
        P = m.p[:, :m.nvertices].T
        T = m.facets[:, fac].T
        a, e1, e2 = P[T[:, 0]], P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]
        cr = np.cross(e1, e2)
        area = np.linalg.norm(cr, axis=1)
        n = cr / area[:, None]
        cen = P[T].mean(axis=1)
        inside = P[m.t[:, m.f2t[0, fac]].T].mean(axis=1)
        flip = np.einsum("ij,ij->i", n, cen - inside) < 0
        n[flip] *= -1
        ed = np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
        own = np.tile(np.arange(len(T)), 3)
        o = np.lexsort(ed.T)
        ed, own = ed[o], own[o]
        same = np.nonzero((ed[1:] == ed[:-1]).all(axis=1))[0]
        pair = own[same], own[same + 1]
        kappa = np.zeros(len(fac))
        if self.curved:
            G = np.array([[0.1, 0.8, 0.1], [0.1, 0.1, 0.8]])
            mp = m.mapping()
            x = mp.G(G, find=fac)
            t1 = np.array([mp.bndJ(i, 0, G, fac) for i in range(3)])
            t2 = np.array([mp.bndJ(i, 1, G, fac) for i in range(3)])
            nn = np.cross(t1, t2, axis=0)
            nn = nn / np.linalg.norm(nn, axis=0)
            for i, j in ((0, 1), (1, 2), (2, 0)):
                dn, dx = np.linalg.norm(nn[..., i] - nn[..., j], axis=0), np.linalg.norm(x[..., i] - x[..., j], axis=0)
                kappa = np.maximum(kappa, np.where(dn > 1e-7, dn / dx, 0.0))
        else:
            f, g = pair
            ang = np.arccos(np.clip(np.einsum("ij,ij->i", n[f], n[g]), -1, 1))
            mid = 0.5 * (P[ed[same, 0]] + P[ed[same, 1]])
            # distance across the shared edge, perpendicular to it
            ax = P[ed[same, 1]] - P[ed[same, 0]]
            ax /= np.linalg.norm(ax, axis=1)[:, None]
            d = sum(np.linalg.norm(np.cross(P[T[q]].mean(axis=1) - mid, ax), axis=1) for q in (f, g)) * 1.5
            k = np.where((ang > math.radians(0.5)) & (ang < math.radians(50)), ang / d, 0.0)
            np.maximum.at(kappa, f, k)
            np.maximum.at(kappa, g, k)
        cand = np.nonzero(kappa > 0.05 / self.scale)[0]  # a radius over 20 x the part size counts as flat
        if len(cand) == 0:
            return None
        from scipy.sparse.csgraph import connected_components
        from scipy.spatial import cKDTree
        # only a far side nearer than R / THIN_RT matters: ray from each curved facet along its inward normal against the facets in that reach
        reach = np.linalg.norm(P[T] - cen[:, None, :], axis=2).max() + 1.0 / (THIN_RT * kappa[cand])
        near = cKDTree(cen).query_ball_point(cen[cand], reach)
        i = np.repeat(np.arange(len(cand)), [len(q) for q in near])
        f = np.concatenate([np.asarray(q, dtype=np.int64) for q in near])
        d = -n[cand][i]
        par = np.einsum("ij,ij->i", n[f], d) > 0.7  # the far side of a wall is roughly parallel to the near side; a neighbouring edge face is not
        i, f, d = i[par], f[par], d[par]
        pv, sv = np.cross(d, e2[f]), cen[cand][i] - a[f]
        det = np.einsum("ij,ij->i", e1[f], pv)
        q = np.cross(sv, e1[f])
        u, v, t = np.einsum("ij,ij->i", sv, pv) / det, np.einsum("ij,ij->i", d, q) / det, np.einsum("ij,ij->i", e2[f], q) / det
        ok = (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (t > 1e-7 * self.scale)
        thick = np.full(len(cand), np.inf)
        np.minimum.at(thick, i[ok], t[ok])
        R = 1.0 / kappa[cand]
        hit = R > THIN_RT * thick
        if not hit.any():
            return None
        fid, R, thick, ar = cand[hit], R[hit], thick[hit], 0.5 * area[cand[hit]]
        pos = np.full(len(fac), -1, dtype=np.int64)
        pos[fid] = np.arange(len(fid))
        x, y = pos[pair[0]], pos[pair[1]]
        both = (x >= 0) & (y >= 0)
        nc, lab = connected_components(sp.csr_matrix((np.ones(both.sum()), (x[both], y[both])), shape=(len(fid),) * 2), directed=False)
        tot = np.bincount(lab, ar, nc)
        need = np.bincount(lab, ar * SHELL_PATCH * R * thick, nc) / tot
        big = tot >= need
        if not big.any():
            return None
        keep = big[lab]
        rt, ar = (R / thick)[keep], ar[keep]
        o = np.argsort(rt)  # area-weighted median: single facets of a coarse mesh see the far side too close
        mid = o[np.searchsorted(np.cumsum(ar[o]), 0.5 * ar.sum())]
        return {"radius_over_thickness": float(rt[mid]), "area_fraction": float(tot[big].sum() / (0.5 * area.sum()))}

    def _eigs(self, A, B, lin, k, cut, reverse=False):
        """[(lambda, residual bound, phi)] for the k lowest positive factors, and for the lowest negative one, none above |lambda| = cut."""
        n = A.shape[0]
        scale = abs(A).max()
        if not np.isfinite(scale):
            raise BucklingError("NaN in the stress stiffness")
        if scale == 0:
            return [], []
        v0 = np.random.default_rng(0).standard_normal(n)
        inv = LinearOperator((n, n), matvec=lin.solve, dtype=float)
        out = []
        for which, kk in (("LA", k), ("SA", 1))[: 1 + reverse]:
            # shifted by 1/cut away from zero: the cluster of meaningless modes at mu = 0 then sits at a finite value and a relative tolerance works on it
            sh = (1.0 if which == "LA" else -1.0) / cut
            Ash = (A + sh * B).tocsr()

            def arpack(k, tol):
                if lin.kind == "amg":
                    return self._lobpcg(Ash, B, lin, k, which, tol, v0)
                try:
                    return eigsh(Ash, k=min(k, n - 2), M=B, Minv=inv, which=which, v0=v0, tol=tol, ncv=min(n - 1, max(2 * k + 1, 12 if tol > 1e-3 else 20)), maxiter=3000)
                except ArpackError as e:
                    raise BucklingError(f"eigensolver failed: {e}") from e
            mu, V = arpack(1, 0.05)  # cheap look first: is there any mode below `cut` at all?
            if np.isfinite(mu).all() and abs(mu[0]) * cut < 1.8:
                out.append([])
                continue
            mu, V = arpack(kk, 1e-8)
            mu = mu - sh
            if not (np.isfinite(mu).all() and np.isfinite(V).all()):
                raise BucklingError("eigensolver returned NaN")
            sel = []
            for m, v in sorted(zip(mu, V.T), key=lambda q: -abs(q[0])):
                if (m > 0) != (which == "LA") or abs(m) * cut < 1:
                    continue
                r = A @ v - m * (B @ v)
                bb = float(v @ (B @ v))
                if bb <= 0:
                    raise BucklingError("stiffness with the constant load is not positive definite")
                res = math.sqrt(max(float(r @ lin.solve(r)), 0.0) / bb) / abs(m)
                if not res <= MAX_RESIDUAL:
                    raise BucklingError(f"buckling mode not converged: eigenvalue error bound {res:.1e} > {MAX_RESIDUAL:g}")
                sel.append((1.0 / float(m), res, v))
            out.append(sel)
        return out[0], out[1] if reverse else []

    @staticmethod
    def _lobpcg(A, B, lin, k, which, tol, v0):
        """the iterative route: LOBPCG with the multigrid cycle as preconditioner (one cycle per vector and step, no inner CG)."""
        sgn = 1.0 if which == "LA" else -1.0
        n, m = A.shape[0], k + 3
        V = np.column_stack([v0, np.random.default_rng(1).standard_normal((n, m - 1))])
        prec = LinearOperator((n, n), matvec=lin.M.matvec, matmat=lambda Z: np.column_stack([lin.M.matvec(z) for z in Z.T]), dtype=float)
        last = None
        for _ in range(12):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # it warns whenever one short burst ends before `tol`; convergence is judged below
                mu, V = lobpcg(sgn * A, V, B=B, M=prec, largest=True, tol=1e-14, maxiter=25)
            if not (np.isfinite(mu).all() and np.isfinite(V).all()):
                raise BucklingError("eigensolver returned NaN")
            o = np.argsort(-mu)
            mu, V = mu[o], V[:, o]
            if last is not None and np.abs(mu[:k] / last[:k] - 1).max() < max(tol, 1e-9):
                return sgn * mu[:k], V[:, :k]
            last = mu
        raise BucklingError(f"iterative eigensolver did not settle in 300 steps on {n} dofs, and the part is too big for a direct factorisation: "
                            "use a larger maxh_mm or symmetry")

    def typical_stress(self, c, s, mode=None):
        """von Mises stress exceeded in only 1 % of the volume, for c x constant loads + s x scaled loads. With mode = 1 or -1 (lowest positive or
        negative factor) the larger of that and the stress exceeded in the members that do the buckling (10 % of the strain energy of the mode),
        because a slim strut on a big block can be under 1 % of the volume."""
        vm = self.von_mises(c * self.sig[True] + s * self.sig[False]).ravel()
        o = np.argsort(vm)

        def level(w, q):
            cw = np.cumsum(w.ravel()[o])
            return float(vm[o][min(np.searchsorted(cw, q * cw[-1]), len(o) - 1)])
        w = self.mode_w[mode] if mode else None
        return max(level(self.w, STRESS_QUANTILE), level(w, MODE_QUANTILE) if w is not None else 0.0)

    def _corner_edges(self):
        """vertex pairs of the boundary edges that are sharp INSIDE corners, where elastic stress has no limit, as opposed to a fillet, where it has a
        value that must be counted however few elements there are around it.

        CAD: facets of two different CAD faces whose surface normals, taken at the shared edge from the true points of the CAD faces and not from the flat
        facets, turn by more than CORNER_CAD; a fillet is tangent there, a fillet facet of the same face never counts. Two flat CAD faces (a part redrawn from
        facets) and any other mesh turn by more than CORNER_FLAT, and an STL must itself have such an edge at that place. Anything else is counted in full.
        Returns (those pairs, vertices on hollow surfaces: fillets, holes, and inside edges too blunt to be a corner)."""
        m, fac = self.mesh, self.bfacets
        nv, P, T = m.nvertices, m.p.T, m.facets[:, fac].T  # (facets, 3)
        sides = ((0, 1, 2), (1, 2, 0), (2, 0, 1))  # edge a b, far corner c
        off = np.zeros((len(fac), 3, 3))  # how far the CAD puts each mid-edge node off its chord, also where curve_mesh had to hold it back
        if self._mid:
            q = np.array(list(self._mid), dtype=np.int64)
            key = q[:, 0] * nv + q[:, 1]
            o = np.argsort(key)
            key, val = key[o], (np.array(list(self._mid.values())) - 0.5 * (P[q[:, 0]] + P[q[:, 1]]))[o]
            for k, (a, b, _) in enumerate(sides):
                want = np.minimum(T[:, a], T[:, b]).astype(np.int64) * nv + np.maximum(T[:, a], T[:, b])
                i = np.minimum(np.searchsorted(key, want), len(key) - 1)
                off[:, k] = np.where((key[i] == want)[:, None], val[i], 0.0)
        out = P[T].mean(axis=1) - P[m.t[:, m.f2t[0, fac]].T].mean(axis=1)
        bent = np.linalg.norm(off, axis=2).max(axis=1) > 1e-9 * self.scale
        ed, own, nn, tt = [], [], [], []
        for k, (a, b, c) in enumerate(sides):
            along = P[T[:, b]] - P[T[:, a]]
            into = P[T[:, c]] - 0.5 * (P[T[:, a]] + P[T[:, b]]) - 2 * off[:, k] + 2 * off[:, (k + 1) % 3] + 2 * off[:, (k + 2) % 3]  # of the quadratic facet
            n = np.cross(along, into)
            n /= np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None]
            n[np.einsum("ij,ij->i", n, out) < 0] *= -1
            ed.append(np.sort(T[:, [a, b]], axis=1))
            own.append(np.arange(len(fac)))
            nn.append(n)
            tt.append(into / np.maximum(np.linalg.norm(into, axis=1), 1e-300)[:, None])
        ed, own, nn, tt = (np.concatenate(q) for q in (ed, own, nn, tt))
        o = np.lexsort(ed.T)
        ed, own, nn, tt = ed[o], own[o], nn[o], tt[o]
        k = np.nonzero((ed[1:] == ed[:-1]).all(axis=1))[0]
        turn = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", nn[k], nn[k + 1]), -1, 1)))
        inside = (np.einsum("ij,ij->i", nn[k], tt[k + 1]) > 0) & (np.einsum("ij,ij->i", nn[k + 1], tt[k]) > 0)  # both: a flat facet beside a small hole can fold in its own plane
        f, g = own[k], own[k + 1]
        if self.from_cad:
            sharp = (self._face_of[f] != self._face_of[g]) & (turn > np.where(bent[f] | bent[g], CORNER_CAD, CORNER_FLAT))
        elif self.stl_corners is None:
            sharp = np.zeros(len(k), dtype=bool) if not self.exact_facets else turn > CORNER_FLAT
        else:
            a, b = P[ed[k, 0]], P[ed[k, 1]]
            sharp = turn > CORNER_FLAT - 15  # the facets beside it may cut the corner a little; the file decides
            sharp[sharp] = _on_segments(np.stack([a, 0.5 * (a + b), b])[:, sharp], self.stl_corners, 1e-3 * self.scale)
        hollow = np.zeros(nv, dtype=bool)
        flat = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
        flat *= (np.sign(np.einsum("ij,ij->i", flat, out)) / np.maximum(np.linalg.norm(flat, axis=1), 1e-300))[:, None]
        hollow[T[(np.einsum("fki,fi->fk", off, flat) < -1e-6 * self.scale).any(axis=1)]] = True  # the CAD face lies inside the chord: a hollow
        hollow[ed[k[inside & ~sharp & (turn > 2)]]] = True
        return ed[k[sharp & inside]], hollow

    def peak_stress(self, c, s):
        """largest von Mises stress for c x constant + s x scaled loads: the larger of the values at the quadrature points and of the values at the 10 nodes of
        every element, averaged between the elements that meet there (one element alone overshoots by up to half on a coarse fillet). Elastic stress is infinite at
        the rim of a held face, at point supports and at sharp inside corners: nodes there are left out, and elements touching one count with their
        volume-mean stress, so a small member made only of them shows its load / area; but their nodes on a fillet or hole count where nothing else reaches them.
        See _corner_edges for what a sharp corner is, and STRESS_BAND for how low this can come out."""
        if getattr(self, "_peak", None) is None:
            from skfem import Basis
            m, fac = self.mesh, self.bfacets
            X = SC._NODES10
            b = Basis(m, self.elem, quadrature=(X, np.full(10, 1.0 / 60)))
            at = {k: self._stress_q(self.u_sets[k], b) for k in (False, True)}
            T = m.facets[:, fac]
            sharp = np.zeros(m.nvertices, dtype=bool)
            held = np.zeros(self.basis.N, dtype=bool)
            held[self.D] = True
            hv = held[:3 * m.nvertices].reshape(-1, 3)
            for a in range(3):  # rim: a held vertex on a boundary facet that is not held itself, unless that only ends a symmetry plane
                part = ~hv[T, a].all(axis=0)
                rim = np.zeros(m.nvertices, dtype=bool)
                rim[T[:, part]] = True
                sharp |= rim & hv[:, a] & (hv.sum(axis=1) > 1)
                inner = np.zeros(m.nvertices, dtype=bool)
                inner[T[:, ~part]] = True
                sharp |= hv[:, a] & ~inner  # points and lines
            corners, hollow = self._corner_edges()
            sharp[corners] = True
            ends = np.array([[0, 1, 2, 3, 0, 1, 0, 0, 1, 2], [0, 1, 2, 3, 1, 2, 2, 3, 3, 3]])  # of the 10 nodes: corners, then edges in the order of t2e
            node = np.concatenate([m.t.T, m.nvertices + m.t2e.T], axis=1)
            skip = sharp[m.t[ends[0]].T] & sharp[m.t[ends[1]].T]
            touch = sharp[m.t].any(axis=0)
            clear = np.zeros(m.nvertices + m.edges.shape[1], dtype=bool)
            clear[node[~touch]] = True  # has an element without a sharp node: only those are averaged there
            vol = self.w.sum(axis=1)
            fillet = (hollow[m.t[ends[0]].T] & hollow[m.t[ends[1]].T]) & ~skip & ~clear[node]  # no element there is free of sharp nodes, but a fillet is never left out
            e, q = np.nonzero(~touch[:, None] | fillet)
            w = np.bincount(node[e, q], vol[e], len(clear))

            def parts(k):
                """quadrature points, averaged nodes, element means: (3, 3, n) each"""
                avg = np.stack([np.bincount(node[e, q], at[k][i, j, e, q] * vol[e], len(clear))[w > 0] / w[w > 0] for i in range(3) for j in range(3)]).reshape(3, 3, -1)
                return self.sig[k][:, :, ~touch].reshape(3, 3, -1), avg, np.einsum("ijeq,eq->ije", self.sig[k][:, :, touch], self.w[touch]) / vol[touch]
            self._peak = {k: parts(k) for k in (False, True)}
        return max(float(self.von_mises(c * p + s * q).max(initial=0.0)) for p, q in zip(self._peak[True], self._peak[False]))

    def mode_home(self, sign=1):
        """where the lowest mode (sign 1, or -1 for the reversed load) lives: {"elements": how many of them hold half its strain energy, "volume": their share of
        the part's volume, "at": the most strained one}. None without a mode."""
        if self.mode_w[sign] is None:
            return None
        W, vol = self.mode_w[sign].sum(axis=1), self.w.sum(axis=1)
        o = np.argsort(-W)
        k = int(np.searchsorted(np.cumsum(W[o]), 0.5 * W.sum())) + 1
        return {"elements": k, "volume": float(vol[o[:k]].sum() / vol.sum()), "at": self.mesh.p[:, self.mesh.t[:, o[0]]].mean(axis=1).tolist()}

    def yield_factor(self, sy, mode=None):
        """factor on the scaled loads at which the typical stress reaches sy (0 when the constant loads alone do)."""
        if not self.sets[True].any():
            return sy / max(self.typical_stress(0.0, 1.0, mode), 1e-300)
        if self.typical_stress(1.0, 0.0, mode) >= sy:
            return 0.0
        hi = 1e-6
        while self.typical_stress(1.0, hi, mode) < sy:  # first crossing, to within the 5 % step; then bisection
            hi *= 1.05 if hi > 1e-2 else 10.0
        lo = hi / (1.05 if hi > 1.05e-2 else 10.0)
        for _ in range(40):
            m = 0.5 * (lo + hi)
            lo, hi = (m, hi) if self.typical_stress(1.0, m, mode) < sy else (lo, m)
        return lo


def run(geometry=None, maxh=None, fixes=(), loads=(), E=None, nu=None, mesh=None, modes=3, density=None, solver="auto", grading=0.3, curved=True, buckling_fixes=(), curvature=1.0, bound=None, prove_reverse=False, sy=None, symmetry=False, reverse=True):
    """mesh, fix, load and solve the buckling problem once. Returns (BucklingModel, result dict)."""
    if mesh is None:
        mesh = SC.mesh_curved(geometry, maxh, grading, curvature)
    M = BucklingModel(mesh["points"], mesh["tets"], mesh.get("faces"), mesh.get("face_ids"), mesh.get("mid") if curved else None, density, mesh.get("cad_volume"), mesh.get("stl_corners"))
    for fx in fixes:
        M.fix(**fx)
    for fx in buckling_fixes:
        M.fix_buckling(**fx)
    for ld in loads:
        M.load(**ld)
    return M, M.buckle(float(E), float(nu), modes=modes, solver=solver, bound=bound, prove_reverse=prove_reverse, sy=sy, symmetry=symmetry, reverse=reverse)


def _no_area(mesh):
    """tets of a mesh that are flat to round-off, or have a face that is; they come from facets without area in an STL"""
    V = np.asarray(mesh["points"])[np.asarray(mesh["tets"])]
    size = np.linalg.norm(V[:, [0, 0, 0, 1, 1, 2]] - V[:, [1, 2, 3, 2, 3, 3]], axis=2).max(axis=1)
    vol = np.abs(np.linalg.det(V[:, 1:] - V[:, :1]))
    face = np.stack([np.linalg.norm(np.cross(V[:, b] - V[:, a], V[:, c] - V[:, a]), axis=1) for a, b, c in ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))]).min(axis=0)
    return int(((vol < 1e-12 * size ** 3) | (face < 1e-9 * size ** 2)).sum())


# ---------------------------------------------------------------- the check
def _row(text, plain, ok, value, limit, op, unit, assumes):
    return {"text": text, "plain": plain, "pass": bool(ok), "value": None if value is None else float(value), "limit": float(limit), "op": op, "unit": unit,
            "method": "3D linear buckling eigenvalue (solid_buckling.py, quadratic tets)", "assumes": assumes}


def _number(spec, key, default=None, lo=0.0, hi=math.inf, lo_open=True):
    from phlasma.core.jobs import BadJob
    v = spec.get(key, default)
    if v is None:
        raise BadJob(f"solid_buckling: spec needs {key!r}")
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise BadJob(f"solid_buckling: {key} must be a number, got {v!r}")
    if not (math.isfinite(v) and (v > lo if lo_open else v >= lo) and v <= hi):
        raise BadJob(f"solid_buckling: {key} = {v:g} is out of range")
    return v


_KEYS = {"name", "geometry", "maxh_mm", "refine", "material", "E_mpa", "nu", "yield_mpa", "density_kg_m3", "fixes", "buckling_fixes", "loads", "min_load_factor", "knockdown",
         "modes", "n_modes", "max_mesh_change", "min_peak_yield_factor", "stress_error_band", "reversible", "symmetry", "bonded", "solver", "_dir", "kind", "type", "verb", "check", "stage", "out", "note"}


_FIX_KEYS, _LOAD_KEYS = {"select", "dofs", "on"}, {"select", "force", "pressure", "gravity", "constant", "follower"}


def _read_lists(spec):
    """strict reading of fixes and loads: a misspelt or mistyped entry is refused, never dropped or guessed"""
    from phlasma.core.jobs import BadJob

    def numbers(v, n, what):
        v = [v] if n == 1 else v
        if not (isinstance(v, (list, tuple)) and len(v) == n and all(isinstance(q, (int, float)) and not isinstance(q, bool) and math.isfinite(q) for q in v)):
            raise BadJob(f"solid_buckling: {what} must be {'a finite number' if n == 1 else f'{n} finite numbers'}, got {v!r}")

    def selector(sel, where):
        SC.check_select(sel, where)
        if isinstance(sel, dict) and isinstance(sel.get("plane"), dict):
            SC.known_keys(sel["plane"], {"point", "normal"}, where + " select plane")
    for key in ("fixes", "buckling_fixes", "loads"):
        if not isinstance(spec.get(key) or [], (list, tuple)):
            raise BadJob(f"solid_buckling: {key} must be a list")
    for key in ("fixes", "buckling_fixes"):
        for k, fx in enumerate(spec.get(key) or ()):
            where = f"solid_buckling: {key}[{k}]"
            SC.known_keys(fx, _FIX_KEYS, where)
            selector(fx.get("select"), where)
            d = fx.get("dofs", "xyz")
            if not (isinstance(d, str) and d and set(d) <= set("xyz")):
                raise BadJob(f"{where}: dofs must be made of x, y and z, got {d!r}")
            if fx.get("on", "faces") not in ("faces", "points"):
                raise BadJob(f"{where}: on must be faces or points, got {fx['on']!r}")
    for k, ld in enumerate(spec["loads"]):
        where = f"solid_buckling: loads[{k}]"
        SC.known_keys(ld, _LOAD_KEYS, where)
        for key, n in (("force", 3), ("pressure", 1), ("gravity", 3)):
            if ld.get(key) is not None:
                numbers(ld[key], n, f"loads[{k}] {key}")
        if ld.get("gravity") is None:
            selector(ld.get("select"), where)
        SC.flag(ld, "constant", False, where)
        SC.flag(ld, "follower", True, where)


def buckling_check(spec, base):
    """run one buckling spec and judge it. Returns {"name", "pass", "rows", "result"}; bad input raises BadJob.

    spec: geometry, maxh_mm, refine (second maxh, default maxh_mm / 1.5), material or E_mpa + nu, yield_mpa (required unless the material has
    one), fixes, loads (see the module docstring), min_load_factor (default 3, labelled as a default), knockdown (0-1, multiplies the elastic
    factor; needed for thin curved shells), max_mesh_change (default 0.05), reversible (true: the reversed load must pass as well), modes (default 3), min_peak_yield_factor (first yield at the worst point, default
    min_load_factor), stress_error_band (known error of that point's stress, default and least 0.4, STL 0.5), symmetry (needed when a flat face is held only along its normal: true = the part is cut at a symmetry plane, so the antisymmetric
    modes are solved too; false = it really is a frictionless guide), bonded (true: several solids in the file are one welded part)."""
    return _check(spec, base)[0]


def _check(spec, base, need_yield=True):
    from phlasma.core.jobs import BadJob
    if not isinstance(spec, dict):
        raise BadJob("solid_buckling: the spec must be an object")
    spec = SC.without_private(spec)  # a job file read by core.jobs.load_job carries _path and _job_dir
    SC.known_keys(spec, _KEYS, "solid_buckling")
    for k in ("geometry", "fixes", "loads"):
        if not spec.get(k):
            raise BadJob(f"solid_buckling: spec needs {k!r}")
    _read_lists(spec)
    reversible, bonded = SC.flag(spec, "reversible", where="solid_buckling"), SC.flag(spec, "bonded", where="solid_buckling")
    symmetry = SC.flag(spec, "symmetry", where="solid_buckling")
    geo = spec["geometry"]
    if isinstance(geo, (str, os.PathLike)):
        geo = os.path.join(base or "", geo)
        if not os.path.exists(geo):
            raise BadJob(f"solid_buckling: geometry file not found: {geo}")
    h1 = _number(spec, "maxh_mm")
    h2 = _number(spec, "refine", h1 / 1.5)
    if h2 > 0.9 * h1:
        raise BadJob("solid_buckling: refine must be at most 0.9 x maxh_mm, or the mesh-convergence row means nothing")
    default_bar = spec.get("min_load_factor") is None
    bar = _number(spec, "min_load_factor", DEFAULT_MIN_LOAD_FACTOR, lo=1.0, lo_open=False)  # below 1 the part may buckle under its own load
    kd = _number(spec, "knockdown", 1.0, hi=1.0)
    tol = _number(spec, "max_mesh_change", DEFAULT_MAX_MESH_CHANGE, hi=SC.MAX_MESH_CHANGE)
    modes = int(_number(spec, "modes" if spec.get("modes") is not None else "n_modes", 3, lo=1, hi=50, lo_open=False))
    try:
        E, nu, sy, src = SF.material_props(spec.get("material"), spec.get("E_mpa"), spec.get("nu"), spec.get("yield_mpa"))
    except (ValueError, KeyError, TypeError) as e:
        raise BadJob(f"solid_buckling: material: {e}")
    if (sy is None and need_yield) or (sy is not None and sy <= 0):
        raise BadJob("solid_buckling: needs yield_mpa (or a material with one): without it an elastic buckling factor cannot be trusted as a strength")
    SC.check_material(E, sy, "solid_buckling")
    density = spec.get("density_kg_m3")
    if density is not None:
        density = _number(spec, "density_kg_m3")
        if not 10 <= density <= 25000:
            raise BadJob(f"solid_buckling: density_kg_m3 = {density:g} is not a solid's density in kg/m3 (10 to 25000)")
    peak_bar = _number(spec, "min_peak_yield_factor", bar, lo=1.0, lo_open=False)
    least = STRESS_BAND_FACETS if str(geo).lower().endswith(".stl") else STRESS_BAND
    band = _number(spec, "stress_error_band", least, hi=10.0)
    if band < least:
        raise BadJob(f"solid_buckling: stress_error_band = {band:g} is below the known error {least:g}; a spec may only raise it")
    if reversible and any(ld.get("constant") for ld in spec["loads"]):
        raise BadJob("solid_buckling: reversible with constant loads is not supported; write a second spec with the reversed load")
    name = spec.get("name", "buckling")
    runs, M, fail = [], None, None
    facts, slivers = None, ""
    if isinstance(geo, (str, os.PathLike)) and str(geo).lower().endswith(".stl"):
        facts = stl_facts(geo)
        slivers = f"; the STL has {facts['slivers']} sliver facets (under {facts['sliver_mm']:.2g} mm high), its thinnest facet is {facts['thinnest_mm']:.2g} mm high"
    for h in (h1, h2):
        try:
            mesh = SC.mesh_curved(geo, h, curvature=h1 / h)
            SC.require_bonded(mesh.get("solids", 1), bonded, "solid_buckling")
            for _ in range(6):  # small features or curvature can set the mesh size instead of maxh: force a mesh that is really finer
                if not runs or len(mesh["tets"]) >= 1.5 * runs[0]["tets"]:
                    break
                h *= 0.75
                mesh = SC.mesh_curved(geo, h, curvature=h1 / h)
            else:
                raise BucklingError("could not make a second mesh with at least 1.5 x the elements")
            if facts:
                mesh["stl_corners"] = facts["corners"]
            flat = _no_area(mesh)
            if flat:
                raise BucklingError(f"cannot be judged: {flat} mesh elements have no volume or a face without area{slivers}. Repair the file")
            M, r = run(None, None, spec["fixes"], spec["loads"], E, nu, mesh=mesh, modes=modes, density=density, solver=spec.get("solver", "auto"),
                       bound=PROOF_SPAN * bar / kd, prove_reverse=reversible, buckling_fixes=spec.get("buckling_fixes") or (), sy=sy, symmetry=symmetry, reverse=reversible or not need_yield)
        except BucklingError as e:
            fail = f"maxh {h:g} mm: {e}"
            break
        except (ValueError, KeyError, TypeError, IndexError) as e:
            raise BadJob(f"solid_buckling: {e}")
        except Exception as e:  # netgen raises its own exception types
            if type(e).__module__.split(".")[0] in ("netgen", "pyngcore") or "netgen" in type(e).__name__.lower():
                raise BadJob(f"solid_buckling: meshing failed: {e}")
            raise
        r["maxh_mm"] = mesh.get("maxh_used", h)
        if sy and not r["buckled_under_constant_load"]:
            r["yield_factor"] = M.yield_factor(sy, 1)
            r["reverse_yield_factor"] = sy / max(M.typical_stress(0.0, 1.0, -1), 1e-300) if reversible else None
            r["peak_yield_factor"] = sy / max(r["peak_von_mises_mpa"], 1e-300)
        r["mode_home"], r["reverse_mode_home"] = (None, None) if r["buckled_under_constant_load"] else (M.mode_home(1), M.mode_home(-1) if reversible else None)
        runs.append(r)
        scrap = [q for q in (r["mode_home"], r["reverse_mode_home"]) if q and (q["elements"] < SCRAP_ELEMENTS and q["volume"] < SCRAP_VOLUME or q["volume"] < SCRAP_SURE)]
        if scrap:
            q = scrap[0]
            fail = (f"cannot be judged: the lowest buckling shape is a wrinkle of {q['elements']} elements near ({', '.join(f'{x:.4g}' for x in q['at'])}), {100 * q['volume']:.2g} % of "
                    f"the part, not of the part itself. That is a sliver left in the file, or a feature too thin for this mesh{slivers}. Clean the file there, or use a smaller maxh_mm")
            break
    res = {"label": LABEL, "E_mpa": E, "nu": nu, "yield_mpa": sy, "material_source": src, "knockdown": kd, "min_load_factor": bar,
           "min_load_factor_is_default": default_bar, "runs": runs, "error": fail}
    perfect = ("perfect shape, linear elastic, no contact; linear buckling ignores imperfections, so a real part buckles lower. "
               + (f"Knock-down {kd:g} set in the spec." if spec.get("knockdown") is not None else
                  "NO imperfection knock-down applied to this elastic factor: a thin curved shell can fail at 18 % (R/t 1500) to 58 % (R/t 100) of it "
                  "(NASA SP-8007); set `knockdown`.")
               + (f" The limit {bar:g} is this tool's default, not a standard." if default_bar else ""))
    warn = []
    if fail:
        row = _row(f"Lowest buckling load factor must be at least {bar:g}: NOT FOUND ({fail}).", "Does it stay straight under the load?", False, None, bar, ">=", "x load", perfect)
        return {"name": name, "pass": False, "rows": [row], "result": res}, M
    fine = runs[-1]
    if any(r["buckled_under_constant_load"] for r in runs):
        f0 = min(r["constant_load_factor"] for r in runs if r["buckled_under_constant_load"])
        row = _row(f"Lowest buckling load factor must be at least {bar:g}: it buckles under the constant load alone (at {f0:.3g} of it).",
                   "Does it stay straight under the load?", False, 0.0, bar, ">=", "x load", perfect)
        return {"name": name, "pass": False, "rows": [row], "result": res}, M
    if fine["pressure_stiffness_asymmetry"] > MAX_ASYMMETRY:
        warn.append(f"the pressure acts on a face with a free rim, so it is not conservative: turning with the face and keeping its direction were both solved "
                    f"and the lower is judged ({fine['pressure_model_judged']}); flutter (growing oscillation) cannot be found by this method")
    if fine["pinned_rigid_motions"]:
        warn.append("the antisymmetric case leaves the whole part free to move as a rigid body; that motion was pinned")
    res["warnings"] = warn

    first = runs[0]
    rows, names = [], []

    def moved(coarse, value):
        """the finer value pushed down by the whole change between the meshes: these factors usually converge from above"""
        return value if coarse is None else max(value - abs(coarse - value), 0.0)

    def both(raw, judged):
        return f"{judged:.3g} ({raw:.3g} on the finer mesh, less the change between the meshes)"

    def strength_rows(lam, coarse, below, ys, ys_coarse, tag, plain):
        names.extend(["load_factor", "load_factor_with_yield"] if tag == "" else ["reversed_load_factor", "reversed_load_factor_with_yield"])
        safe = None if lam is None else moved(coarse, lam)
        el = kd * (below if lam is None else safe)
        if lam is None:
            how = ("shown by a positive definite stiffness there" if fine["solver"]["kind"].startswith("direct")
                   else "from a converged iterative eigensolve, without the factorisation proof")
            txt = (f"Lowest {tag}buckling load factor must be at least {bar:g}: no elastic buckling found, and it is at least {el:.3g} "
                   f"(a LOWER BOUND, {how}; nothing is claimed above it).")
        else:
            txt = (f"Lowest {tag}buckling load factor must be at least {bar:g}: it is {both(lam, safe)}"
                   + (f", x knock-down {kd:g} = {el:.3g}." if kd < 1 else "."))
        rows.append(_row(txt, plain, el >= bar, el, bar, ">=", "x load", perfect))
        sign = 1 if tag == "" else -1
        out = {"elastic": el, "elastic_finer_mesh": lam, "elastic_is_lower_bound": lam is None, "supports": fine["supports_judged"], "with_yield": None}
        if not sy:
            rows.append(_row(f"{tag.capitalize()}{'load' if tag else 'Load'} factor allowing for yield must be at least {bar:g}: NOT JUDGED, the job has no yield_mpa.",
                             "Is it still strong enough once the material can yield?", False, None, bar, ">=", "x load", "give yield_mpa or a material that has one"))
            return out
        cap = column_curve(moved(ys_coarse, ys), kd * fine["searched_up_to_factor"] if lam is None else el)
        s_cr = None if lam is None else M.typical_stress(1.0, sign * lam, sign)
        valid = s_cr is not None and s_cr <= sy
        rows.append(_row(f"{tag.capitalize()}{'load' if tag else 'Load'} factor allowing for yield must be at least {bar:g}: it is {cap:.3g} "
                         + (f"(stress at elastic buckling {s_cr:.3g} MPa, {'below' if valid else 'ABOVE'} yield {sy:g} MPa"
                            + (")." if valid else ": the elastic factor overstates the strength).") if s_cr is not None else f"(yield {sy:g} MPa governs)."),
                         "Is it still strong enough once the material can yield?", cap >= bar, cap, bar, ">=", "x load",
                         "AISC 360 E3 column curve, 0.658^(Fy/Fe) Fy or 0.877 Fe, used in load factors for any shape; the stress is the larger of the von Mises "
                         "level exceeded in 1 % of the volume and the level in the member that buckles; the curve covers normal column crookedness, not shell imperfections"))
        return {**out, "with_yield": cap, "stress_at_buckling_mpa": s_cr, "elastic_buckling_valid": valid if s_cr is not None else None}
    planes = ", ".join(q["label"] for q in fine["symmetry_planes"])
    guides = "symmetry" in spec and not symmetry and bool(planes)
    lam = fine["factors"][0] if fine["factors"] else None
    lam1 = first["factors"][0] if first["factors"] else None
    res["judged"] = strength_rows(lam, lam1, fine["no_buckling_below"], fine.get("yield_factor"), first.get("yield_factor"), "", "Does it stay straight under the load?")
    if guides:  # a wrong answer must leave a trace in the record
        rows[0]["text"] += f" The spec states that face {planes} is a real two-sided guide, not a symmetry plane."
    pairs = [("lowest factor", lam1, lam)]
    if reversible:
        rf, rf1 = (None if q["reverse_factor"] is None else -q["reverse_factor"] for q in (fine, first))
        res["judged_reversed"] = strength_rows(rf, rf1, fine["reverse_no_buckling_below"], fine.get("reverse_yield_factor"), first.get("reverse_yield_factor"),
                                               "reversed-load ", "Does it stay straight if the load is reversed?")
        pairs.append(("reversed factor", rf1, rf))
    if any(ld.get("constant") for ld in spec["loads"]):
        c, c1 = fine["constant_load_factor"], first["constant_load_factor"]
        v = kd * (min(PROOF_SPAN * bar / kd, fine["constant_no_buckling_below"]) if c is None else moved(c1, c))
        res["judged"]["constant"] = v
        names.append("constant_load_factor")
        rows.append(_row(f"The constant load alone must be at least {bar:g} x away from buckling: "
                         + (f"no buckling found, at least {v:.3g} (a LOWER BOUND)." if c is None else f"it is {both(c, moved(c1, c))}" + (f", x knock-down {kd:g} = {v:.3g}." if kd < 1 else ".")),
                         "Does it stay straight under the load that is always there?", v >= bar, v, bar, ">=", "x constant load", perfect))
        pairs.append(("constant-load factor", c1, c))
    if sy:
        pk, pk1 = fine["peak_yield_factor"], first["peak_yield_factor"]
        alone = moved(pk1, pk)
        v = alone / (1 + band)
        res["judged"]["peak_yield"], res["judged"]["peak_yield_before_band"], res["stress_error_band"] = v, alone, band
        names.append("peak_yield")
        rows.append(_row(f"No spot may yield below {peak_bar:g} x load: the worst one yields at {v:.3g} ({pk:.3g} on the finer mesh, less the change between the meshes, divided by "
                         f"{1 + band:g}, the error band of a peak stress), {fine['peak_von_mises_mpa']:.3g} MPa against {sy:g} MPa."
                         + (f" It would clear the limit without the band ({alone:.3g}), so the margin is INSIDE the known error: not shown to be safe. Finer fillets in the mesh do not "
                            "lower the band; a thicker part, a larger radius or a stronger material does help." if v < peak_bar <= alone else "")
                         + (f" The spec sets this limit below the load factor limit of {bar:g}." if peak_bar < bar else ""),
                         "Is every small part of it strong enough?", v >= peak_bar, v, peak_bar, ">=", "x load",
                         f"largest von Mises stress at any node or quadrature point, all loads together. The error band {band:g} is "
                         + ("set in the spec" if band > least else f"the worst this tool was measured low ({'1.41' if least == STRESS_BAND_FACETS else '1.34'} x) on parts with a known answer, "
                            "plus an allowance; see docs/benchmarks/solid_buckling.md")
                         + ". Only sharp inside corners, support rims and point supports, where elastic stress has no limit, count with the mean stress of their elements; fillets and holes "
                         "count in full, set min_peak_yield_factor lower if local yield there is acceptable"))
        if lam is None:
            pairs.append(("yield factor", first["yield_factor"], fine["yield_factor"]))
    strain = bar * max(M.typical_stress(1.0, 1.0, 1), M.typical_stress(1.0, 1.0)) / E
    if strain > MAX_STRAIN:
        names.append("small_strain")
        rows.append(_row(f"Stress / E at {bar:g} x load must be at most {100 * MAX_STRAIN:g} %: it is {100 * strain:.3g} %, so the part squashes too much for linear "
                         "buckling to mean anything; use a large-strain analysis.", "Is the material stiff enough for this kind of check?", False, strain, MAX_STRAIN, "<=",
                         "strain", "small-strain linear elasticity"))
    if planes and "symmetry" not in spec:
        names.append("symmetry_given")
        rows.append(_row(f"A flat face is held only along its normal ({planes}): a model cut at a symmetry plane hides its antisymmetric buckling modes, often the "
                         "weakest. Set `symmetry` true (they are then solved as well) or false (it really is a two-sided guide)"
                         + ("; `buckling_fixes` does not let go of it." if spec.get("buckling_fixes") else "."),
                         "Could the missing half of the part buckle in a way this model cannot show?", False, len(fine["symmetry_planes"]), 0, "<=", "faces",
                         "flat faces within 10 degrees of square to x, y or z, the directions a support can hold"))
    shell = fine["thin_curved"]
    if shell and spec.get("knockdown") is None:
        names.append("knockdown_given")
        rows.append(_row(f"A thin curved wall needs an imperfection knock-down: radius / thickness is about {shell['radius_over_thickness']:.3g} "
                         f"(over {THIN_RT:g}) on {100 * shell['area_fraction']:.2g} % of the surface and the spec gives none. Set `knockdown` "
                         "(0 to 1; 1.0 is accepted if you mean it).", "Has the effect of small dents in a thin shell been allowed for?", False,
                         shell["radius_over_thickness"], THIN_RT, "<=", "radius / thickness",
                         "curvature from the CAD surface, thickness straight through the wall; any curved wall counts, also where a knock-down would matter little"))
    names.extend(["mesh_convergence", "solver"])
    change, what = 0.0, "no buckling up to the lower bound on either mesh"
    for label, a, b in pairs:
        if a is None and b is None:
            continue
        c = 1.0 if a is None or b is None or b == 0 else abs(a / b - 1)
        if c > change:
            change, what = c, label
    res["mesh_change"] = change
    rows.append(_row(f"Refining the mesh from {runs[0]['tets']} to {fine['tets']} elements must change the result by at most {100 * tol:g} %: {100 * change:.2g} % ({what})." + SC.loosened(100 * tol, 100 * DEFAULT_MAX_MESH_CHANGE, "mesh-change"),
                     "Is the mesh fine enough to trust the number?", change <= tol, 100 * change, 100 * tol, "<=", "%",
                     "finer mesh is the one judged; coarse meshes usually overstate buckling loads"))
    worst = max(r["residual"] for r in runs)
    rows.append(_row(f"The solver error bound on the factor must be at most {MAX_RESIDUAL:g}: {worst:.1e}.", "Did the solver converge?",
                     worst <= MAX_RESIDUAL, worst, MAX_RESIDUAL, "<=", "relative", "checked per mode against the stiffness matrices"))
    res["row_names"] = names
    if warn:
        rows[0]["assumes"] += " Warning: " + "; ".join(warn) + "."
    return {"name": name, "pass": all(r["pass"] for r in rows), "rows": rows, "result": res}, M


def solid_buckling(job, out, log, **opts):
    """Linear buckling of a STEP/STL part with quadratic tets: lowest load factor, yield-capped factor, mesh convergence; simulation only.

    job: the buckling_check spec (n_modes is accepted for modes; without a yield stress the run still writes its results, but the yield check
    fails). Writes solid_buckling.json and, when a mode exists, the mode shapes at the mesh vertices as solid_buckling.npz and .vtu."""
    res, M = _check({**job, **opts}, job.get("_dir") or "", need_yield=False)
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "solid_buckling.json")
    runs = res["result"]["runs"]
    fine = runs[-1] if runs else {"factors": [], "reverse_factor": None}
    factors = list(fine["factors"]) + ([fine["reverse_factor"]] if fine["reverse_factor"] is not None else [])
    first = fine["factors"][0] if fine["factors"] else None
    with open(path, "w") as f:
        json.dump({**res, "label": LABEL, "study": "buckling", "load_factors": factors, "first_load_factor": first}, f, indent=1, default=float)
    outputs = {"summary": path}
    if M is not None and len(getattr(M, "modes", ())) and not res["result"]["error"]:
        nv = M.mesh.nvertices  # P2 dofs start with the vertex dofs in vertex order
        pts, U = M.mesh.p[:, :nv].T, M.modes.reshape(len(M.modes), -1, 3)[:, :nv]
        outputs["modes_npz"] = os.path.join(out, "solid_buckling.npz")
        np.savez_compressed(outputs["modes_npz"], points=pts, tets=M.mesh.t.T, modes=U, load_factors=np.asarray(fine["factors"]))
        try:
            import meshio
            meshio.write_points_cells(os.path.join(out, "solid_buckling.vtu"), pts, [("tetra", M.mesh.t.T)],
                                      point_data={f"mode_{k + 1}": U[k] for k in range(len(U))})
            outputs["modes_vtu"] = os.path.join(out, "solid_buckling.vtu")
        except ImportError:
            pass
    j = res["result"].get("judged", {})
    log("solid_buckling_solved", ok=res["pass"], factor=j.get("elastic"), factor_with_yield=j.get("with_yield"))
    checks = {n: {"pass": r["pass"], "value": r["value"], "limit": r["limit"], "min" if r["op"] == ">=" else "max": r["limit"], "text": r["text"]}
              for n, r in zip(res["result"].get("row_names", ["load_factor"]), res["rows"])}
    return {"outputs": outputs, "checks": checks,
            "metrics": {"load_factor": j.get("elastic"), "load_factor_is_lower_bound": j.get("elastic_is_lower_bound"), "load_factor_with_yield": j.get("with_yield"),
                        "first_load_factor": first, "load_factors": factors, "label": LABEL}}
