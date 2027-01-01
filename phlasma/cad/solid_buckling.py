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

Linear solves: SuperLU with a geometric nested-dissection ordering (about 5x faster than scipy's default orderings on bulky parts);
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
import tempfile
import warnings

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import ArpackError, LinearOperator, cg, eigsh, lobpcg, splu

from . import solid_fea as SF

LABEL = SF.LABEL
DEFAULT_MIN_LOAD_FACTOR = 3.0  # MY CHOICE, used (and labelled) when the spec gives none; not from a standard
DEFAULT_MAX_MESH_CHANGE = 0.05  # brief: 5 % between the two meshes
MAX_RESIDUAL = 1e-4            # MY CHOICE: bound on the relative eigenvalue error left by the solver (0.01 %; round-off alone gives 1e-5 on very slender parts)
NO_BUCKLING_STRAIN = 0.1       # MY CHOICE: a mode that needs a typical stress above 0.1 E is not a real elastic mode: reported as "no buckling"
STRESS_QUANTILE = 0.99         # MY CHOICE: "buckling stress" = von Mises exceeded in 1 % of the volume (skips point singularities at clamps)
DIRECT_MAX_SEPARATOR = 3500    # MY CHOICE: dofs in the largest separator; above this the iterative route is used (a 76k-dof cube, near this limit, takes 54 s)
DIRECT_MAX_DOFS = 400000       # MY CHOICE: memory guard for the direct route
PROOF_SPAN = 10.0              # with no positive factor, stability is proved up to this x the limit, and that is the value reported
THIN_RT = 10.0                 # MY CHOICE: radius / thickness above which a curved wall counts as a thin shell (SP-8007 gamma there: 0.84)
SHELL_PATCH = 3.0              # MY CHOICE: a thin curved patch smaller than 3 R t cannot hold one shell buckle (classical half-wave 1.73 sqrt(R t)):
#                                the ligament between a bolt hole and a round rim is not a shell
CG_TOL, CG_MAXITER = 1e-11, 400


class BucklingError(RuntimeError):
    """the analysis did not produce a trustworthy answer"""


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


# ---------------------------------------------------------------- mesh with mid-edge nodes on the CAD surface
_NG_EDGES = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))  # Netgen TET10 mid-node order, checked on a cylinder 1 Jan 2027


def mesh_curved(src, maxh, grading=0.3, curvature=1.0):
    """like solid_fea.mesh_geometry (curvature = Netgen `curvaturesafety`, more = finer on curved faces), plus `mid` = {(i, j): point} for the edges whose mid-node lies off the chord (curved CAD faces)."""
    try:
        import OCP.TopoDS  # noqa: F401  before netgen: see solid_fea.mesh_geometry
    except ImportError:
        pass
    from netgen.occ import OCCGeometry
    tmp = None
    if hasattr(src, "wrapped") and hasattr(src, "volume"):
        from build123d import export_step
        fd, tmp = tempfile.mkstemp(suffix=".step")
        os.close(fd)
        export_step(src, tmp)
        src = tmp
    try:
        if os.path.splitext(str(src))[1].lower() not in (".step", ".stp", ".brep", ".iges", ".igs"):
            return SF.mesh_geometry(src, maxh, grading)  # STL: facets are the geometry; anything else raises there
        ngm = SF._glued(OCCGeometry(str(src))).GenerateMesh(maxh=float(maxh), grading=float(grading), curvaturesafety=float(curvature))
    finally:
        if tmp is not None:
            os.unlink(tmp)
    p, t, f, fid = SF._netgen_mesh_to_arrays(ngm)
    if len(t) == 0:
        raise ValueError("solid_buckling: the mesher produced no tetrahedra (is the geometry a closed solid?)")
    ngm.SecondOrder()
    P = np.asarray(ngm.Coordinates(), float)
    el = np.asarray(ngm.Elements3D().NumPy()["nodes"], np.int64)[:, :10] - 1
    mid = {}
    for k, (a, b) in enumerate(_NG_EDGES):
        pa, pb, pm = P[el[:, a]], P[el[:, b]], P[el[:, 4 + k]]
        off = np.linalg.norm(pm - 0.5 * (pa + pb), axis=1) > 1e-9 * np.linalg.norm(pb - pa, axis=1)
        for e in np.nonzero(off)[0]:
            i, j = sorted((int(t[e, a]), int(t[e, b])))
            mid[i, j] = pm[e]
    return {"points": p, "tets": t, "faces": f, "face_ids": fid, "mid": mid}


def _curved_mesh(X, t):
    """skfem MeshTet2 with a sturdier inverse map: skfem's own Newton starts outside the tet and clips to a cube, which cycles on elements
    that are strongly curved (seen 1 Jan 2027 on a cylinder with 6 elements around)."""
    from skfem import MeshTet2
    from skfem.mapping import MappingIsoparametric

    class Mapping(MappingIsoparametric):
        def invF(self, x, tind=None, newton_max_iters=50, newton_tol=1e-10):
            Y = np.full(x.shape, 0.25)
            for _ in range(newton_max_iters):
                d = np.einsum("ijkl,jkl->ikl", self.invDF(Y, tind), x - self.F(Y, tind))
                Y = Y + d
                if np.abs(d).max() < newton_tol:
                    return Y
            raise BucklingError("curved element too distorted: use a smaller maxh_mm")
    m = MeshTet2(X, t)
    object.__setattr__(m, "_cached_mapping", Mapping(m, m.elem(), m.bndelem))
    return m


# ---------------------------------------------------------------- linear solver for one SPD matrix
def _nested_dissection(G, X, leaf=60):
    """fill-reducing node order by recursive coordinate bisection of node graph G (csr) with positions X. Returns (order, largest separator)."""
    out, biggest = [], [0]
    mark = np.zeros(len(X), dtype=bool)

    def rec(idx):
        if len(idx) <= leaf:
            out.append(idx)
            return
        x = X[idx]
        o = np.argsort(x[:, int(np.argmax(np.ptp(x, axis=0)))], kind="stable")
        h = len(idx) // 2
        left, right = idx[o[:h]], idx[o[h:]]
        mark[right] = True
        sub = G[left]
        touch = np.add.reduceat(mark[sub.indices].astype(np.int64), sub.indptr[:-1]) > 0  # every row holds its own diagonal: no empty rows
        mark[right] = False
        sep = left[touch]
        biggest[0] = max(biggest[0], len(sep))
        rec(left[~touch])
        rec(right)
        out.append(sep)
    rec(np.arange(len(X)))
    return np.concatenate(out), biggest[0]


class _SPDSolver:
    def __init__(self, K, free, X, kind="auto"):
        """K full csr, free = free dof indices, X = dof positions (3, N)."""
        N = K.shape[0]
        node = sp.csr_matrix((np.ones(N), (np.arange(N), np.arange(N) // 3)), shape=(N, N // 3))
        pat = sp.csr_matrix((np.ones(K.nnz), K.indices, K.indptr), shape=K.shape)
        order, sep = _nested_dissection((node.T @ pat @ node).tocsr(), X[:, ::3].T)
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
            self.q = q[q >= 0]
            try:
                self.lu = splu(self.Kff[self.q][:, self.q].tocsc(), permc_spec="NATURAL", diag_pivot_thresh=0.0, options={"SymmetricMode": True})
            except (RuntimeError, MemoryError) as e:
                raise BucklingError(f"factorisation failed ({e}): singular stiffness or not enough memory") from e
            self.info["kind"] = "SuperLU direct, nested dissection"
        elif kind == "amg":
            import pyamg
            comp, x = free % 3, X[:, free]
            self.ml = pyamg.smoothed_aggregation_solver(self.Kff, B=_rigid_modes(comp, x), max_coarse=2000)
            self.M = self.ml.aspreconditioner()
            self.info["kind"] = "pyamg smoothed aggregation + CG"
        else:
            raise ValueError(f"solid_buckling: solver must be auto, direct or amg, not {kind!r}")
        self.kind = kind

    def negative_pivots(self, A):
        """Sturm count: how many eigenvalues of the symmetric matrix A (same free dofs) are negative, from the pivot signs of an unpivoted
        symmetric elimination. 0 proves A positive definite (up to round-off). None when rows were exchanged, so the signs prove nothing."""
        try:
            lu = splu(A.tocsr()[self.q][:, self.q].tocsc(), permc_spec="NATURAL", diag_pivot_thresh=0.0, options={"SymmetricMode": True})
        except (RuntimeError, MemoryError) as e:
            raise BucklingError(f"stability factorisation failed ({e})") from e
        if not np.array_equal(lu.perm_r, lu.perm_c):
            return None
        d = lu.U.diagonal()
        return int((d <= 0).sum()) if np.isfinite(d).all() else None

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

    def __init__(self, points, tets, faces=None, face_ids=None, mid=None, density=None):
        super().__init__(points, tets, faces, face_ids)
        from skfem import Basis, ElementTetP2, MeshTet2
        self.density = density
        self.straightened = 0
        self.curved = False
        order = 3  # straight tets: grad . sigma . grad is cubic
        if mid:
            m = self.mesh
            edge = {(int(i), int(j)): e for e, (i, j) in enumerate(np.sort(m.edges, axis=0).T)}
            b2 = Basis(m, ElementTetP2(), intorder=2)
            X = b2.doflocs.copy()
            straight = X.copy()
            dof = b2.edge_dofs[0]
            idx = np.array([edge[k] for k in mid if k in edge], dtype=np.int64)
            X[:, dof[idx]] = np.array([mid[k] for k in mid if k in edge]).T
            corners = np.array([[0., 1, 0, 0, .5, .5, 0, 0, .5, 0], [0., 0, 1, 0, 0, .5, .5, 0, 0, .5], [0., 0, 0, 1, 0, 0, 0, .5, .5, .5]])
            vol = np.abs(MeshTet2(straight, m.t).mapping().detDF(corners)[:, 0])
            for _ in range(20):  # a mid-node pushed onto the surface can fold a thin element: put its edges back on the chord
                det = MeshTet2(X, m.t).mapping().detDF(corners)
                sgn = np.sign(MeshTet2(straight, m.t).mapping().detDF(corners)[:, :1])
                bad = np.nonzero((det * sgn < 0.05 * vol[:, None]).any(axis=1))[0]
                if len(bad) == 0:
                    break
                self.straightened += len(bad)
                X[:, dof[m.t2e[:, bad]]] = straight[:, dof[m.t2e[:, bad]]]
            self.mesh = _curved_mesh(X, m.t)
            order = 4
            self.curved = True
        self.basis = Basis(self.mesh, self.elem, intorder=order)
        self.sets = {False: np.zeros(self.basis.N), True: np.zeros(self.basis.N)}  # key: constant?
        self.pressures = []
        self.fixed_buckling = {}

    def load(self, select=None, force=None, pressure=None, gravity=None, constant=False, follower=True):
        constant = bool(constant)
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

    def _stress_q(self, u):
        G = self.basis.interpolate(u).grad
        eps = 0.5 * (G + np.transpose(G, (1, 0, 2, 3)))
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

    def buckle(self, E, nu, modes=3, solver="auto", bound=None, prove_reverse=False):
        """solve; returns a dict with the positive factors (ascending), the lowest-magnitude negative factor, residual bounds and stresses.

        When there is no positive factor below `cut`, `no_buckling_below` is the load factor (`bound`, or `cut` if that is lower) up to which
        K + lambda Ks was shown positive definite; the same for the
        reversed load when `prove_reverse` is set. Found modes are checked not to hide a lower one."""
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
        self.K, self.D, self.u = K, D, u[False] + u[True]
        self.f = self.sets[False] + self.sets[True]
        self.sig = sig
        self.w = self.basis.dx
        lin_b = lin
        if self.fixed_buckling:
            Db = np.array(sorted(self.fixed_buckling), dtype=np.int64)
            self._check_held(Db, "buckling_fixes")
            free = self._free(Db)
            lin_b = _SPDSolver(K, free, X, solver)
        self.free = free
        KLs, anti = self.pressure_stiffness(False)
        A = -(self.geometric_stiffness(sig[False]) + KLs)[free][:, free].tocsr()
        B, constant_factor = lin_b.Kff, None
        if self.sets[True].any():
            KLc, _ = self.pressure_stiffness(True)
            Kc = (self.geometric_stiffness(sig[True]) + KLc).tocsr()
            pos, _ = self._eigs(-Kc[free][:, free].tocsr(), B, lin_b, 1, NO_BUCKLING_STRAIN * self.E / max(self.typical_stress(1.0, 0.0), 1e-300))
            constant_factor = pos[0][0] if pos else None
            if constant_factor is not None and constant_factor <= 1.0:
                return {"buckled_under_constant_load": True, "constant_load_factor": constant_factor, "factors": [], "reverse_factor": None,
                        "residual": pos[0][1], "static_residual": equil, "solver": lin_b.info, "dofs": int(len(free)), "tets": int(self.mesh.nelements)}
            lin_b = _SPDSolver((K + Kc).tocsr(), free, X, lin_b.kind)
            B = lin_b.Kff
        cut = NO_BUCKLING_STRAIN * self.E / max(self.typical_stress(0.0, 1.0), 1e-300)
        pos, neg = self._eigs(A, B, lin_b, modes, cut)
        top = min(float(bound), cut) if bound else cut
        below = self._prove(A, B, lin_b, pos[0][0] if pos else None, top, 1.0)
        below_rev = self._prove(A, B, lin_b, -neg[0][0] if neg else None, top, -1.0) if prove_reverse else None
        self.modes = np.zeros((len(pos), N))
        for k, q in enumerate(pos):
            self.modes[k, free] = q[2] / np.abs(q[2]).max()
        asym = 0.0
        if pos and anti.nnz:  # size of the dropped antisymmetric force in the lowest mode, in the same norm as the residual
            lam, _, v = pos[0]
            g = lam * (anti[free][:, free] @ v)
            asym = math.sqrt(max(float(g @ lin_b.solve(g)), 0.0) / float(v @ (B @ v)))
        return {"buckled_under_constant_load": False, "constant_load_factor": constant_factor, "factors": [q[0] for q in pos],
                "ignored_above_factor": cut, "reverse_factor": neg[0][0] if neg else None,
                "no_buckling_below": None if pos else below, "reverse_no_buckling_below": None if neg else below_rev,
                "stability_proof": "pivot signs of a symmetric factorisation" if lin_b.kind == "direct" else "converged iterative eigensolve only",
                "thin_curved": self.thin_curved(),
                "residual": max([q[1] for q in pos + neg[:1]], default=0.0), "static_residual": equil,
                "typical_von_mises_mpa_at_factor_1": self.typical_stress(1.0, 1.0), "pressure_stiffness_asymmetry": asym,
                "peak_von_mises_mpa_at_factor_1": float(self.von_mises(sig[False] + sig[True]).max()), "volume_mm3": float(self.w.sum()),
                "solver": lin_b.info, "dofs": int(len(free)), "tets": int(self.mesh.nelements),
                "straightened_elements": self.straightened}

    @staticmethod
    def _prove(A, B, lin, found, top, sign):
        """no instability at sign * lambda for 0 <= lambda <= (just below the factor found, or `top` when none was found). K + Kc is positive
        definite at 0, and the lowest eigenvalue is concave in lambda, so one positive definite matrix at the far end covers the whole range."""
        lam = top if found is None else found * (1 - 1e-3)
        if lin.kind == "direct":
            neg = lin.negative_pivots(B - sign * lam * A)
            if neg != 0:
                raise BucklingError(f"stability check failed at factor {lam:.4g}: "
                                    + ("no usable pivots" if neg is None else f"{neg} buckling mode(s) below it that the eigensolver did not return"))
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

    def _eigs(self, A, B, lin, k, cut):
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
        for which, kk in (("LA", k), ("SA", 1)):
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
        return out[0], out[1]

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

    def typical_stress(self, c, s):
        """von Mises stress exceeded in only 1 % of the volume, for c x constant loads + s x scaled loads."""
        vm = self.von_mises(c * self.sig[True] + s * self.sig[False]).ravel()
        o = np.argsort(vm)
        cw = np.cumsum(self.w.ravel()[o])
        return float(vm[o][np.searchsorted(cw, STRESS_QUANTILE * cw[-1])])

    def yield_factor(self, sy):
        """factor on the scaled loads at which the typical stress reaches sy (0 when the constant loads alone do)."""
        if not self.sets[True].any():
            return sy / max(self.typical_stress(0.0, 1.0), 1e-300)
        if self.typical_stress(1.0, 0.0) >= sy:
            return 0.0
        hi = 1e-6
        while self.typical_stress(1.0, hi) < sy:  # first crossing, to within the 5 % step; then bisection
            hi *= 1.05 if hi > 1e-2 else 10.0
        lo = hi / (1.05 if hi > 1.05e-2 else 10.0)
        for _ in range(40):
            m = 0.5 * (lo + hi)
            lo, hi = (m, hi) if self.typical_stress(1.0, m) < sy else (lo, m)
        return lo


def run(geometry=None, maxh=None, fixes=(), loads=(), E=None, nu=None, mesh=None, modes=3, density=None, solver="auto", grading=0.3, curved=True, buckling_fixes=(), curvature=1.0, bound=None, prove_reverse=False):
    """mesh, fix, load and solve the buckling problem once. Returns (BucklingModel, result dict)."""
    if mesh is None:
        mesh = mesh_curved(geometry, maxh, grading, curvature)
    M = BucklingModel(mesh["points"], mesh["tets"], mesh.get("faces"), mesh.get("face_ids"), mesh.get("mid") if curved else None, density)
    for fx in fixes:
        M.fix(**fx)
    for fx in buckling_fixes:
        M.fix_buckling(**fx)
    for ld in loads:
        M.load(**ld)
    return M, M.buckle(float(E), float(nu), modes=modes, solver=solver, bound=bound, prove_reverse=prove_reverse)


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
         "modes", "n_modes", "max_mesh_change", "reversible", "solver", "_dir", "kind", "type", "verb", "check", "stage", "out", "note"}


def buckling_check(spec, base):
    """run one buckling spec and judge it. Returns {"name", "pass", "rows", "result"}; bad input raises BadJob.

    spec: geometry, maxh_mm, refine (second maxh, default maxh_mm / 1.5), material or E_mpa + nu, yield_mpa (required unless the material has
    one), fixes, loads (see the module docstring), min_load_factor (default 3, labelled as a default), knockdown (0-1, multiplies the elastic
    factor; needed for thin curved shells), max_mesh_change (default 0.05), reversible (true: the reversed load must pass as well), modes (default 3)."""
    return _check(spec, base)[0]


def _check(spec, base, need_yield=True):
    from phlasma.core.jobs import BadJob
    if not isinstance(spec, dict):
        raise BadJob("solid_buckling: the spec must be an object")
    unknown = sorted(set(spec) - _KEYS)
    if unknown:
        raise BadJob(f"solid_buckling: unknown keys {unknown}")
    for k in ("geometry", "fixes", "loads"):
        if not spec.get(k):
            raise BadJob(f"solid_buckling: spec needs {k!r}")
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
    bar = _number(spec, "min_load_factor", DEFAULT_MIN_LOAD_FACTOR)
    kd = _number(spec, "knockdown", 1.0, hi=1.0)
    tol = _number(spec, "max_mesh_change", DEFAULT_MAX_MESH_CHANGE, hi=1.0)
    modes = int(_number(spec, "modes" if spec.get("modes") is not None else "n_modes", 3, lo=1, hi=50, lo_open=False))
    try:
        E, nu, sy, src = SF.material_props(spec.get("material"), spec.get("E_mpa"), spec.get("nu"), spec.get("yield_mpa"))
    except (ValueError, KeyError, TypeError) as e:
        raise BadJob(f"solid_buckling: material: {e}")
    if (sy is None and need_yield) or (sy is not None and sy <= 0):
        raise BadJob("solid_buckling: needs yield_mpa (or a material with one): without it an elastic buckling factor cannot be trusted as a strength")
    density = spec.get("density_kg_m3")
    if density is not None:
        density = _number(spec, "density_kg_m3")
    if spec.get("reversible") and any(isinstance(ld, dict) and ld.get("constant") for ld in spec["loads"]):
        raise BadJob("solid_buckling: reversible with constant loads is not supported; write a second spec with the reversed load")
    name = spec.get("name", "buckling")
    runs, M, fail = [], None, None
    for h in (h1, h2):
        try:
            mesh = mesh_curved(geo, h, curvature=h1 / h)
            for _ in range(6):  # small features or curvature can set the mesh size instead of maxh: force a mesh that is really finer
                if not runs or len(mesh["tets"]) >= 1.5 * runs[0]["tets"]:
                    break
                h *= 0.75
                mesh = mesh_curved(geo, h, curvature=h1 / h)
            else:
                raise BucklingError("could not make a second mesh with at least 1.5 x the elements")
            M, r = run(None, None, spec["fixes"], spec["loads"], E, nu, mesh=mesh, modes=modes, density=density, solver=spec.get("solver", "auto"), bound=PROOF_SPAN * bar / kd, prove_reverse=bool(spec.get("reversible")),
                       buckling_fixes=spec.get("buckling_fixes") or ())
        except BucklingError as e:
            fail = f"maxh {h:g} mm: {e}"
            break
        except (ValueError, KeyError, TypeError, IndexError) as e:
            raise BadJob(f"solid_buckling: {e}")
        except Exception as e:  # netgen raises its own exception types
            if type(e).__module__.split(".")[0] in ("netgen", "pyngcore") or "netgen" in type(e).__name__.lower():
                raise BadJob(f"solid_buckling: meshing failed: {e}")
            raise
        r["maxh_mm"] = h
        if sy and not r["buckled_under_constant_load"]:
            r["yield_factor"] = M.yield_factor(sy)
        runs.append(r)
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
    if fine["pressure_stiffness_asymmetry"] > 0.05:
        warn.append("the pressure acts on a face with a free rim: its follower stiffness is unsymmetric and only the symmetric part is used")
    if sy and sy / fine["peak_von_mises_mpa_at_factor_1"] < bar:
        warn.append(f"the peak stress reaches yield at {sy / fine['peak_von_mises_mpa_at_factor_1']:.3g} x load, somewhere in under 1 % of the volume "
                        "or at a clamp: check it with solid_fea")
    res["warnings"] = warn

    def reading(r):
        return r["factors"][0] if r["factors"] else None
    lam = reading(fine)
    rows, names = [], []

    def strength_rows(lam, below, tag, plain):
        names.extend(["load_factor", "load_factor_with_yield"] if tag == "" else ["reversed_load_factor", "reversed_load_factor_with_yield"])
        el = kd * (below if lam is None else lam)
        if lam is None:
            how = ("shown by a positive definite stiffness there" if fine["solver"]["kind"].startswith("SuperLU")
                   else "from a converged iterative eigensolve, without the factorisation proof")
            txt = (f"Lowest {tag}buckling load factor must be at least {bar:g}: no elastic buckling found, and it is at least {el:.3g} "
                   f"(a LOWER BOUND, {how}; the real factor is higher or there is none).")
        else:
            txt = (f"Lowest {tag}buckling load factor must be at least {bar:g}: it is {el:.3g}"
                   + (f" (computed {lam:.3g} x knock-down {kd:g})." if kd < 1 else "."))
        rows.append(_row(txt, plain, el >= bar, el, bar, ">=", "x load", perfect))
        if not sy:
            rows.append(_row(f"{tag.capitalize()}{'load' if tag else 'Load'} factor allowing for yield must be at least {bar:g}: NOT JUDGED, the job has no yield_mpa.",
                             "Is it still strong enough once the material can yield?", False, None, bar, ">=", "x load", "give yield_mpa or a material that has one"))
            return {"elastic": el, "elastic_is_lower_bound": lam is None, "with_yield": None}
        ys = fine["yield_factor"] if tag == "" else sy / max(M.typical_stress(0.0, 1.0), 1e-300)
        cap = column_curve(ys, math.inf if lam is None else el)
        s_cr = None if lam is None else M.typical_stress(1.0, lam if tag == "" else -lam)
        valid = s_cr is not None and s_cr <= sy
        rows.append(_row(f"{tag.capitalize()}{'load' if tag else 'Load'} factor allowing for yield must be at least {bar:g}: it is {cap:.3g} "
                         + (f"(stress at elastic buckling {s_cr:.3g} MPa, {'below' if valid else 'ABOVE'} yield {sy:g} MPa"
                            + (")." if valid else ": the elastic factor overstates the strength).") if s_cr is not None else f"(yield {sy:g} MPa governs)."),
                         "Is it still strong enough once the material can yield?", cap >= bar, cap, bar, ">=", "x load",
                         "AISC 360 E3 column curve, 0.658^(Fy/Fe) Fy or 0.877 Fe, used in load factors for any shape; the stress is the von Mises level "
                         "exceeded in 1 % of the volume; the curve covers normal column crookedness, not shell imperfections"))
        return {"elastic": el, "elastic_is_lower_bound": lam is None, "with_yield": cap, "stress_at_buckling_mpa": s_cr, "elastic_buckling_valid": valid if s_cr is not None else None}
    res["judged"] = strength_rows(lam, fine["no_buckling_below"], "", "Does it stay straight under the load?")
    if spec.get("reversible"):
        rf = fine["reverse_factor"]
        res["judged_reversed"] = strength_rows(None if rf is None else -rf, fine["reverse_no_buckling_below"], "reversed-load ", "Does it stay straight if the load is reversed?")
    shell = fine["thin_curved"]
    if shell and spec.get("knockdown") is None:
        names.append("knockdown_given")
        rows.append(_row(f"A thin curved wall needs an imperfection knock-down: radius / thickness is about {shell['radius_over_thickness']:.3g} "
                         f"(over {THIN_RT:g}) on {100 * shell['area_fraction']:.2g} % of the surface and the spec gives none. Set `knockdown` "
                         "(0 to 1; 1.0 is accepted if you mean it).", "Has the effect of small dents in a thin shell been allowed for?", False,
                         shell["radius_over_thickness"], THIN_RT, "<=", "radius / thickness",
                         "curvature from the CAD surface, thickness straight through the wall; any curved wall counts, also where a knock-down would matter little"))
    names.extend(["mesh_convergence", "solver"])
    pairs = [("lowest factor", reading(runs[0]), lam)]
    if spec.get("reversible"):
        pairs.append(("reversed factor", runs[0]["reverse_factor"], fine["reverse_factor"]))
    if lam is None and sy:
        pairs.append(("yield factor", runs[0]["yield_factor"], fine["yield_factor"]))
    change, what = 0.0, "no buckling up to the lower bound on either mesh"
    for label, a, b in pairs:
        if a is None and b is None:
            continue
        c = 1.0 if a is None or b is None or b == 0 else abs(a / b - 1)
        if c >= change:
            change, what = c, label
    res["mesh_change"] = change
    rows.append(_row(f"Refining the mesh from {runs[0]['tets']} to {fine['tets']} elements must change the result by at most {100 * tol:g} %: {100 * change:.2g} % ({what}).",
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
