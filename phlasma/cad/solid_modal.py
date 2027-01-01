"""Natural frequencies and mode shapes of a 3D solid part (STEP, BREP, STL or a build123d shape): simulation only, nothing built.

K phi = w^2 M phi on 10-node tetrahedra whose mid-edge nodes lie on the CAD surface (solid_common.py); an STL stays faceted. The consistent
mass matrix is integrated exactly: order 4 for P2 x P2 on straight tets, 7 on curved ones, where the volume factor is cubic. K: order 2 and 4. Undamped, small vibration, no preload, no contact.

Eigensolver, direct route (whenever the largest separator of a nested dissection, which sets the cost, is small enough): shift-invert Lanczos (ARPACK through scipy eigsh) on K - sM with a NEGATIVE
shift s, so the factored matrix is positive definite also for a free or half-held part. SuperLU runs in symmetric mode (minimum
degree order for thin parts, geometric nested dissection for bulky ones, diagonal pivots), which is several times faster than its default and makes the signs of U's diagonal the inertia of
the matrix. That gives the Sturm check: a second factorisation at a shift between two computed modes counts ALL modes below it
(Sylvester's law of inertia); the count must equal the number of modes found, or the solve is repeated with more modes and then fails.
Large systems: LOBPCG (Knyazev 2001; scipy) with pyamg smoothed aggregation, rigid-body modes as near-null space and deflated exactly.
There the Sturm check is not affordable; instead every residual is checked and a second LOBPCG run, kept orthogonal to all modes found,
looks for a mode below the highest one reported (a Ritz value is an upper bound, so finding one proves a miss; finding none is strong
evidence, not proof, and the report says so).

Rigid-body modes are never assumed to be six: the number is 6 per connected body minus the rank of the constraints acting on its rigid
motions, and the same number of computed frequencies must be negligible (< RIGID_RATIO x the first elastic one).

Attached masses (motors, payloads), which add inertia and no stiffness:
  {"select": sel, "mass_kg": m}                          spread evenly over the selected faces
  {"select": sel, "mass_kg": m, "at": [x, y, z], "inertia_kg_mm2": [Ixx, Iyy, Izz] (optional)}
     a rigid body with its centre of mass at `at`, following the area-weighted average translation and rotation of the faces (the
     "distributing coupling" of commercial codes; a real bolted-on motor also stiffens the face, so this errs to lower frequencies).

Finite element frequencies converge from ABOVE, so a coarse mesh looks safer than it is: modal_check solves two meshes. The second one is
also made finer where the first one's modes store their strain energy (a thin web keeps its element size when only maxh is lowered, so the
row would compare a wrong answer with itself), and it must be measurably finer there. The judged frequency is the finer one moved DOWN by
the change between the meshes; a mesh-convergence row limits that change. A mode inside an `avoid` band always fails, whatever the margin. Units mm, N, MPa; density and masses in kg/m3 and kg (tonne internally)."""
import itertools
import json
import math
import os

import numpy as np
from scipy.sparse.linalg import LinearOperator, eigsh, lobpcg, splu

from . import solid_common as SC
from .solid_fea import LABEL, Model, material_props

DIRECT_MAX_SEPARATOR = 2500  # MY CHOICE: dofs in the largest separator; measured times in docs/benchmarks/solid_modal.md, section 6
THIN_SEPARATOR = 1200     # sheets and bars: below this minimum degree fills less than nested dissection (a third, measured), above it up to 3 x more time
DIRECT_MAX_DOFS = 300000  # MY CHOICE: memory guard for the direct route
FALLBACK_SEPARATOR = 6000 # a stalled iterative solve may still go direct up to here: slow but possible
RESIDUAL_MAX = 1e-4       # MY CHOICE: |K phi - w^2 M phi| in the diag(M)^-1 norm over w^2; about the worst relative error of w^2
RIGID_RATIO = 1e-2        # MY CHOICE: a rigid-body mode must be below 1 % of the first elastic frequency (measured: below 1e-3)
MAX_MODES = 120           # MY CHOICE: cap when a high `avoid` band asks for many modes
LOBPCG_ROUNDS, LOBPCG_ITERS = 20, 15  # MY CHOICE: restarts, each checked against our own residual measure
MAX_SYMMETRY_PLANES = 3   # 8 combinations
GUARD = 4                 # extra modes computed above the ones reported
OLD_KEYS = {"n_modes": "modes", "min_first_hz": "min_hz"}  # job files written for the 17 Dec 2026 solid_modal verb
HOT_SHARE = 0.5           # MY CHOICE: the elements with the densest strain energy that together hold half of a mode's energy are refined on mesh 2
HOT_RATIO = 0.85          # MY CHOICE: mesh 2 must be at least 15 % finer there (energy-weighted mean element size)
MAX_MESHES = 5            # MY CHOICE: while the frequencies still move too much, up to three more meshes, each finer mostly where the energy sits;
MAX_ADAPT_DOFS = 60000    # no further mesh once one is this big
MIN_MORE_TETS = 1.5       # and have at least 1.5 x the elements (same rule as solid_buckling)
DENSITY_RANGE = (10.0, 25000.0)  # kg/m3: light foam to above osmium (22 590)
CONVERGENCE_MAX = 0.05     # brief: 5 % between the last two meshes
SPEC_KEYS = {"name", "geometry", "maxh_mm", "refine", "material", "E_mpa", "nu", "rho_kg_m3", "fixes", "masses", "modes", "min_hz", "avoid",
             "convergence_max", "allow_rigid_modes", "solver", "grading", "why",
             "free", "bonded", "symmetry", "_dir", "note"}
UNUSED_KEYS = {"loads": "modal analysis has no loads and no preload stiffening: remove `loads`, or check the loaded part with solid_fea / solid_buckling",
               "mass": "did you mean `masses`?", "yield_mpa": "a frequency does not depend on yield: remove it", "gravity": "modal analysis ignores gravity",
               "min_factor_of_safety": "modal analysis computes no stress: use solid_fea", "density_kg_m3": "the density key here is rho_kg_m3"}


class ModalError(SC.SolidError):
    """the eigensolver did not deliver modes that can be trusted."""


def element_size(vol):
    """edge of the regular tetrahedron of the same volume"""
    return (6 * math.sqrt(2) * np.asarray(vol)) ** (1 / 3)


def rigid_modes(X, origin):
    """6 rigid motions (3 translations, 3 rotations about `origin`, in rad) at dof locations X (3 x N, interleaved xyz): N x 6."""
    n = X.shape[1]
    comp = np.arange(n) % 3
    r = X - np.asarray(origin, float)[:, None]
    B = np.zeros((n, 6))
    for c in range(3):
        B[comp == c, c] = 1.0
    for k, (a, b) in enumerate(((1, 2), (2, 0), (0, 1))):  # u = w x r
        B[comp == a, 3 + k] = -r[b, comp == a]
        B[comp == b, 3 + k] = r[a, comp == b]
    return B


class ModalModel(Model):
    """solid_fea.Model plus density, attached masses and the eigenproblem. Fixes come from the parent; no fix at all is allowed."""

    def __init__(self, mesh, E, nu, rho_kg_m3):
        super().__init__(mesh["points"], mesh["tets"], mesh.get("faces"), mesh.get("face_ids"))
        from skfem import Basis, BilinearForm
        from skfem.models.elasticity import lame_parameters, linear_elasticity
        self.straightened, self.curved = 0, bool(mesh.get("mid"))
        if self.curved:
            self.mesh, self.straightened = SC.curve_mesh(self.mesh, mesh["mid"])
            self.basis = Basis(self.mesh, self.elem, intorder=4)
        self.E, self.nu, self.rho = float(E), float(nu), float(rho_kg_m3) * 1e-12  # tonne/mm3
        self.lam, self.mu = lame_parameters(self.E, self.nu)
        self.K = linear_elasticity(self.lam, self.mu).assemble(self.basis).tocsr()

        @BilinearForm
        def mass(u, v, w):
            return sum(u[i] * v[i] for i in range(3))
        self._massform = mass
        self.M = (self.rho * mass.assemble(Basis(self.mesh, self.elem, intorder=7 if self.curved else 4))).tocsr()
        self.U = np.zeros((self.basis.N, 0))  # attached rigid bodies: full mass matrix = M + U U^T
        self.masses = []
        self._nd = None
        self.fix_sets = []  # the dofs held by each fix entry on its own
        self.X = self.basis.doflocs
        t = np.zeros(self.basis.N)
        t[0::3] = 1.0
        self.part_mass = float(t @ (self.M @ t))

    def area(self, fac):
        """true area of curved faces (the parent uses the flat triangle)"""
        from skfem import FacetBasis
        return float(FacetBasis(self.mesh, self.elem, facets=fac, intorder=4).dx.sum())

    def add_mass(self, select, mass_kg, at=None, inertia_kg_mm2=None):
        from skfem import FacetBasis
        fac = self.facets(select)
        if len(fac) == 0:
            raise ValueError(f"solid_modal: mass selector {select!r} picked no boundary faces")
        m = float(mass_kg) * 1e-3
        if not (m > 0 and math.isfinite(m)):
            raise ValueError("solid_modal: mass_kg must be a positive number")
        W = self._massform.assemble(FacetBasis(self.mesh, self.elem, facets=fac, intorder=6 if self.curved else 4)).tocsr()
        if at is None:
            if inertia_kg_mm2 is not None:
                raise ValueError("solid_modal: inertia_kg_mm2 needs `at`, the centre of mass")
            self.M = (self.M + (m / self.area(fac)) * W).tocsr()
        else:
            at = np.asarray(at, float)
            J = np.zeros(3) if inertia_kg_mm2 is None else np.asarray(inertia_kg_mm2, float) * 1e-3
            if at.shape != (3,) or J.shape != (3,) or not np.all(np.isfinite(np.r_[at, J])) or np.any(J < 0):
                raise ValueError("solid_modal: `at` and inertia_kg_mm2 need three finite numbers, inertia >= 0")
            R = rigid_modes(self.X, at)
            WR = W @ R
            T = np.linalg.solve(R.T @ WR, WR.T)  # 6 x N: best-fit rigid motion of the faces, taken at the centre of mass
            self.U = np.hstack([self.U, (np.sqrt(np.r_[m, m, m, J])[:, None] * T)[np.r_[True, True, True, J > 0]].T])
        self.masses.append({"mass_kg": float(mass_kg), "faces": int(len(fac)), "area_mm2": self.area(fac),
                            "at": None if at is None else at.tolist()})

    def mdot(self, V):
        return self.M @ V + self.U @ (self.U.T @ V)

    # ------------------------------------------------------------ rigid motions left by the fixes
    def rigid_basis(self):
        """N x r matrix of the rigid motions the fixes leave free, body by body; r is the number of zero-frequency modes to expect."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        t = self.mesh.t
        i, j = np.repeat(t[0], 3), t[1:].T.ravel()
        nb, lab = connected_components(coo_matrix((np.ones(len(i)), (i, j)), shape=(self.mesh.nvertices,) * 2), directed=False)
        ed = self.basis.element_dofs  # every dof belongs to the body of any element that owns it
        body = np.zeros(self.basis.N, dtype=int)
        body[ed] = lab[t[0]][None, :]
        D = np.zeros(self.basis.N, dtype=bool)
        D[sorted(self.fixed)] = True
        cols = []
        for b in range(nb):
            on = body == b
            R = rigid_modes(self.X, self.X[:, on].mean(axis=1))
            R[:, 3:] /= self.scale
            R[~on] = 0.0
            A = R[D & on]
            if len(A):
                _, s, Vt = np.linalg.svd(A, full_matrices=True)
                rank = int((s > 1e-6 * s.max()).sum()) if s.max() > 0 else 0
                R = R @ Vt[rank:].T
            cols.append(R)
        self.bodies = nb
        return np.hstack(cols)

    def fix(self, select, dofs="xyz", on="faces"):
        before, self.fixed = self.fixed, {}
        try:
            return super().fix(select, dofs, on)
        finally:
            self.fix_sets.append(set(self.fixed))
            self.fixed = {**before, **self.fixed}

    def _antisymmetric(self, planes):
        """the supports with each of `planes` turned from symmetric to antisymmetric: its normal released (unless another support that is not
        itself a guide holds it there), its two in-plane directions held"""
        fixed = set(self.fixed)  # no planes: the supports as they are
        for p in planes:
            a = p["axis"]
            for nd in p["nodes"]:
                d = 3 * int(nd)
                if not any(d + a in e and (d + (a + 1) % 3 in e or d + (a + 2) % 3 in e) for e in self.fix_sets):
                    fixed.discard(d + a)
        for p in planes:
            fixed |= {3 * int(nd) + (p["axis"] + k) % 3 for nd in p["nodes"] for k in (1, 2)}
        return dict.fromkeys(fixed, 0.0)

    def solve_all(self, n, symmetry=False, solver="auto", cover_hz=0.0):
        """modes() for the supports as given; with symmetry=True also for every symmetric / antisymmetric combination of the planes found by
        guide_planes (None: only if they lie square to the axes). Together those are the modes of the whole part, rigid-body motions included. n grows until the modes reach cover_hz."""
        self.planes = SC.guide_planes(self.mesh, self.basis, self.fixed)
        sets = [()]
        tilted = [p["label"] for p in self.planes if abs(p["normal"][p["axis"]]) < 1 - 1e-8]
        if symmetry and tilted:
            raise ValueError(f"solid_modal: the symmetry cut {', '.join(tilted)} is turned away from the x, y, z axes, along which supports hold: the answer would be "
                             "too stiff. Turn the part so that the cut lies square to an axis")
        if symmetry is None:
            symmetry = not tilted
        if symmetry:
            if len(self.planes) > MAX_SYMMETRY_PLANES:
                raise ValueError(f"solid_modal: {len(self.planes)} symmetry planes ({', '.join(p['label'] for p in self.planes)}); at most {MAX_SYMMETRY_PLANES} are supported")
            sets = [c for k in range(len(self.planes) + 1) for c in itertools.combinations(self.planes, k)]
        given, parts = self.fixed, []
        try:
            for c in sets:
                self.fixed = given
                self.fixed = self._antisymmetric(c)
                m = int(n)
                f = self.modes(m, solver=solver)
                while f[-1] < cover_hz and m < MAX_MODES:
                    m = min(2 * m, MAX_MODES)
                    f = self.modes(m, solver=solver)
                parts.append((self.n_rigid, self.f_hz, self.phi, self.info, self._n, "antisymmetric across " + " and ".join(p["label"] for p in c) if c else "symmetric" if symmetry and self.planes else ""))
        finally:
            self.fixed = given
        self._n = parts[0][4]
        top = min(p[1][-1] for p in parts)  # above this some combination has no modes yet
        rig = [(p[1][i], p[2][:, i], p[5]) for p in parts for i in range(p[0])]
        el = sorted(((p[1][i], p[2][:, i], p[5]) for p in parts for i in range(p[0], len(p[1])) if p[1][i] <= top), key=lambda q: q[0])
        self.n_rigid, every = len(rig), rig + el
        self.f_hz, self.phi, self.family = np.array([q[0] for q in every]), np.column_stack([q[1] for q in every]), [q[2] for q in every]
        infos = [p[3] for p in parts]
        self.info = {**infos[0], "max_rel_residual": max(i["max_rel_residual"] for i in infos), "rigid_ratio": max(i["rigid_ratio"] for i in infos),
                     "complete": next(c for c in ("not checked", "probed", "proved") if any(i["complete"] == c for i in infos))}
        if len(parts) > 1:
            self.info["combinations"] = [{"supports": p[5], "first_hz": float(p[1][p[0]]), "rigid_body_modes": p[0], **p[3]} for p in parts]
        return self.f_hz[self.n_rigid:]

    def hot_spots(self, n_elastic):
        """where the first n elastic modes store their strain energy: (centroids, element sizes, energy weights) of the densest half of each mode."""
        n_elastic = min(n_elastic, self.phi.shape[1] - self.n_rigid)
        vol = self.basis.dx.sum(axis=1)
        keep = np.zeros(len(vol))
        for i in range(self.n_rigid, self.n_rigid + n_elastic):
            G = np.asarray(self.basis.interpolate(self.phi[:, i]).grad)
            eps = 0.5 * (G + np.transpose(G, (1, 0, 2, 3)))
            w = self.mu * np.sum(eps ** 2, axis=(0, 1)) + 0.5 * self.lam * (eps[0, 0] + eps[1, 1] + eps[2, 2]) ** 2
            e = np.sum(w * self.basis.dx, axis=1)
            o = np.argsort(-e / vol, kind="stable")
            k = int(np.searchsorted(np.cumsum(e[o]), HOT_SHARE * e.sum())) + 1
            keep[o[:k]] += e[o[:k]] / e.sum()
        h = np.nonzero(keep)[0]
        c = self.mesh.p[:, self.mesh.t[:, h]].mean(axis=1).T
        return c, element_size(vol[h]), keep[h]

    # ------------------------------------------------------------ eigenproblem
    def _nested_dissection(self):
        """fill-reducing node order by recursive coordinate bisection (George 1973, here with the node graph's own separators) and the dofs in the
        largest separator; once per mesh."""
        if self._nd is not None:
            return self._nd
        N, t = self.basis.N // 3, self.basis.element_dofs[::3] // 3
        from scipy.sparse import csr_matrix
        E = csr_matrix((np.ones(t.size, np.int32), (t.ravel(), np.tile(np.arange(t.shape[1]), t.shape[0]))), shape=(N, t.shape[1]))
        G, X = (E @ E.T).tocsr(), self.X[:, ::3].T
        out, biggest, right_side = [], 0, np.zeros(N, bool)
        stack = [np.arange(N)]  # post-order: pop, push the separator first so that it is numbered last
        while stack:
            idx = stack.pop()
            if isinstance(idx, tuple) or len(idx) <= 60:
                out.append(idx[0] if isinstance(idx, tuple) else idx)
                continue
            best = None
            for x in X[idx].T:  # try all three directions: on a bent sheet the widest one can cut along the sheet
                o = np.argsort(x, kind="stable")
                left, right = idx[o[:len(o) // 2]], idx[o[len(o) // 2:]]
                right_side[right] = True
                sub = G[left]
                cut = np.add.reduceat(right_side[sub.indices].astype(np.int64), sub.indptr[:-1]) > 0  # no empty rows: every node is its own neighbour
                right_side[right] = False
                if best is None or cut.sum() < best[2].sum():
                    best = left, right, cut
            left, right, touch = best
            biggest = max(biggest, int(touch.sum()))
            stack += [(left[touch],), right, left[~touch]]
        self._nd = np.concatenate(out), 3 * biggest
        return self._nd

    def _factor(self, s):
        """factorisation of K - s M0 on the free dofs. Returns (solve, number of negative pivots or None when pivoting broke symmetry)."""
        q = self._q
        A = self._Kc - s * self._Mc
        thin = self._sep <= THIN_SEPARATOR
        lu = splu(A.tocsc() if thin else A.tocsr()[q][:, q].tocsc(), permc_spec="MMD_AT_PLUS_A" if thin else "NATURAL", diag_pivot_thresh=0.0, options={"SymmetricMode": True})
        neg = int((lu.U.diagonal() < 0).sum()) if np.array_equal(lu.perm_r, lu.perm_c) else None

        def solve(b):
            if thin:
                return lu.solve(b)
            x = np.empty_like(b)
            x[q] = lu.solve(b[q])
            return x
        return solve, neg

    def _count_below(self, s):
        """number of modes with w^2 < s, s > 0, by Sylvester's law of inertia; None when it cannot be told."""
        try:
            solve, neg = self._factor(s)
        except (RuntimeError, MemoryError):  # exactly singular (s hit an eigenvalue) or too big
            return None
        if neg is None:
            return None
        Uc = self._Uc
        # the factorisation ran without pivoting on an indefinite matrix: only trust its signs when it also solves accurately
        b = np.random.default_rng(1).standard_normal(self._n)
        x = solve(b)
        r = self._Kc @ x - s * (self._Mc @ x) - b
        if not np.linalg.norm(r) <= 1e-5 * np.linalg.norm(b):
            return None
        if Uc.shape[1]:  # K - s(M0 + UU^T): inertia additivity on [[K - sM0, U], [U^T, I/s]]
            S = np.eye(Uc.shape[1]) / s - Uc.T @ solve(Uc)
            neg += int((np.linalg.eigvalsh(0.5 * (S + S.T)) < 0).sum())
        return neg

    def _residuals(self, lam, V):
        MV = self._Mc @ V + self._Uc @ (self._Uc.T @ V)
        R = self._Kc @ V - MV * lam
        d = self._Mc.diagonal() + np.sum(self._Uc ** 2, axis=1)
        return np.sqrt(np.sum(R ** 2 / d[:, None], axis=0) / np.sum(V * MV, axis=0)), MV

    def _lanczos(self, k, s):
        n, Uc = self._n, self._Uc
        solve, _ = self._factor(s)
        if Uc.shape[1]:  # Woodbury for the attached rigid bodies
            Z = solve(Uc)
            C = np.linalg.inv(np.eye(Uc.shape[1]) / (-s) + Uc.T @ Z)

            def inv(b):
                y = solve(b)
                return y - Z @ (C @ (Uc.T @ y))
        else:
            inv = solve
        Mop = LinearOperator((n, n), matvec=lambda v: self._Mc @ v + Uc @ (Uc.T @ v), dtype=float)
        v0 = np.random.default_rng(0).standard_normal(n)
        lam, V = eigsh(self._Kc, k=k, M=Mop, sigma=s, OPinv=LinearOperator((n, n), matvec=inv, dtype=float), which="LM", v0=v0, tol=1e-10)
        o = np.argsort(lam)
        return lam[o], V[:, o]

    def _lobpcg(self, k, s, Y):
        """modes above the deflated rigid motions Y. Returns (lam, V, info)."""
        import pyamg
        n = self._n
        # work in units where the shift is 1 and the mean nodal mass is 1, so scipy's absolute tolerance means something
        mu = float(self._Mc.diagonal().mean())
        A, B, Uc = self._Kc / (-s * mu), self._Mc / mu, self._Uc / math.sqrt(mu)
        near = rigid_modes(self.X, self.X.mean(axis=1))[self._I]
        near[:, 3:] /= self.scale
        state = np.random.get_state()
        np.random.seed(0)  # pyamg estimates spectral radii from numpy's global random state
        try:
            ml = pyamg.smoothed_aggregation_solver((A + B).tocsr(), B=near, max_coarse=1000)
        finally:
            np.random.set_state(state)

        def prec(R):
            R = R.reshape(n, -1)
            return np.column_stack([ml.solve(R[:, j], tol=1e-14, maxiter=1, cycle="V") for j in range(R.shape[1])])

        def mass(V):
            return B @ V + Uc @ (Uc.T @ V)
        P = LinearOperator((n, n), matvec=prec, matmat=prec, dtype=float)
        Mop = LinearOperator((n, n), matvec=mass, matmat=mass, dtype=float)
        rng = np.random.default_rng(0)

        def run(X, Yc, want, rounds):
            import warnings
            tol = 1e-3
            for it in range(rounds):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")  # non-convergence is judged below from our own residuals
                    lam, X = lobpcg(A, X, B=Mop, M=P, Y=Yc, tol=tol, maxiter=LOBPCG_ITERS, largest=False)
                o = np.argsort(lam)
                lam, X = lam[o], X[:, o]
                res = self._residuals(lam * -s, X)[0] / np.maximum(np.abs(lam * -s), 1e-300)
                if not np.all(np.isfinite(lam)):
                    raise ModalError("LOBPCG returned NaN")
                if res[:want].max() < 0.1 * RESIDUAL_MAX:
                    break
                tol = 0.05 * RESIDUAL_MAX * max(float(lam[0]), 1e-6)
            return lam, X, it + 1
        block = k + GUARD
        lam, X, rounds = run(prec(rng.standard_normal((n, block))), Y if Y.shape[1] else None, k, LOBPCG_ROUNDS)
        lam, X = lam[:k], X[:, :k]
        # completeness probe: anything left below the highest mode, orthogonal to everything found?
        probe, _, _ = run(prec(rng.standard_normal((n, 4))), np.hstack([Y, X]), 1, 1)
        missed = int((probe < lam[-1] * (1 - 1e-4)).sum())
        return lam * -s, X, {"kind": "LOBPCG + pyamg SA", "rounds_of_15_iterations": rounds, "probe_found_below_top_mode": missed}

    def modes(self, n_elastic=6, solver="auto"):
        """solve for the lowest n_elastic elastic modes. Sets f_hz, phi (mass-normalised, tonne), n_rigid, info; raises ModalError."""
        D = np.array(sorted(self.fixed), dtype=np.int64)
        I = np.setdiff1d(np.arange(self.basis.N), D)
        self._I, self._n = I, len(I)
        self._Kc, self._Mc, self._Uc = self.K[I][:, I].tocsr(), self.M[I][:, I].tocsr(), self.U[I]
        Rb = self.rigid_basis()[I]
        nr = self.n_rigid = Rb.shape[1]
        k = nr + int(n_elastic)
        if self._n < 3 * (k + GUARD) + 20:
            raise ModalError(f"mesh too coarse: {self._n} free dofs for {k} modes")
        size = float(np.linalg.norm(np.ptp(self.mesh.p, axis=1)))
        s = -(2 * math.pi * 0.01 * math.sqrt(self.E / self.rho) / size) ** 2  # shift at 1 % of bar-wave speed / size: near the first bending mode of a 1:20 beam
        order, sep = self._nested_dissection()
        place = np.full(self.basis.N, -1, dtype=np.int64)
        place[I] = np.arange(len(I))
        q = place[(3 * order[:, None] + np.arange(3)).ravel()]
        self._q, self._sep = q[q >= 0], sep
        direct = solver == "direct" or (solver == "auto" and sep <= DIRECT_MAX_SEPARATOR and self._n <= DIRECT_MAX_DOFS)
        if not direct:
            try:
                Y = Rb
                if nr:
                    MY = self._Mc @ Y + self._Uc @ (self._Uc.T @ Y)
                    Y = np.linalg.solve(np.linalg.cholesky(Y.T @ MY), Y.T).T
                lam, V, info = self._lobpcg(int(n_elastic), s, Y)
                lam = np.r_[np.sum(Y * (self._Kc @ Y), axis=0), lam]
                V = np.hstack([Y, V])
                bad = (self._residuals(lam, V)[0][nr:] / lam[nr:]).max()
                if info["probe_found_below_top_mode"] or not bad < RESIDUAL_MAX:
                    raise ModalError(f"LOBPCG residual {bad:.1e}, probe found {info['probe_found_below_top_mode']} missed modes")
                info["complete"] = "probed"
            except (ModalError, ValueError, np.linalg.LinAlgError) as e:
                if sep > FALLBACK_SEPARATOR or self._n > DIRECT_MAX_DOFS:
                    raise ModalError(f"iterative eigensolver failed and the system is too large for the direct one: {e}") from None
                direct, why = True, str(e)
            else:
                why = None
        else:
            why = None
        if direct:
            info = {"kind": "shift-invert Lanczos (SuperLU symmetric mode)"}
            if why:
                info["fell_back_because"] = why
            kk = k + GUARD
            for _ in range(3):
                try:
                    lam, V = self._lanczos(kk, s)
                except Exception as e:  # ArpackNoConvergence, ArpackError, singular factor
                    raise ModalError(f"Lanczos failed: {e!r}") from None
                if not np.all(np.isfinite(lam)):
                    raise ModalError("Lanczos returned NaN")
                j = k + int(np.argmax(np.diff(lam[k - 1:])))  # widest gap at or above the last mode we report: modes 0..j-1 lie below it
                sc = 0.5 * (lam[j - 1] + lam[j])
                cnt = self._count_below(sc)
                info.update(sturm_shift_hz=math.sqrt(max(sc, 0.0)) / (2 * math.pi), sturm_count=cnt, modes_found_below_shift=j)
                if cnt is None or cnt == j:
                    break
                kk += max(cnt - j, 1) + GUARD
            if cnt is not None and cnt != j:
                raise ModalError(f"Sturm check: {cnt} modes lie below {info['sturm_shift_hz']:.6g} Hz but {j} were found")
            info["complete"] = "proved" if cnt is not None else "not checked"
            lam, V = lam[:k], V[:, :k]
        res, MV = self._residuals(lam, V)
        V = V / np.sqrt(np.sum(V * MV, axis=0))
        big = np.abs(V).argmax(axis=0)
        V = V * np.sign(V[big, np.arange(V.shape[1])])  # fixed sign, so results repeat
        if not (np.all(np.isfinite(lam)) and np.all(np.isfinite(V))):
            raise ModalError("NaN in the modes")
        if lam[nr] <= 0:
            raise ModalError("the first elastic mode has a non-positive w^2")
        f = np.sqrt(np.abs(lam)) / (2 * math.pi)
        info["max_rel_residual"] = float((res[nr:] / lam[nr:]).max())
        info["rigid_ratio"] = float(f[:nr].max() / f[nr]) if nr else 0.0
        if info["rigid_ratio"] > RIGID_RATIO:
            raise ModalError(f"{nr} rigid-body modes expected from the supports, but mode {nr} is at {f[:nr].max():.4g} Hz against {f[nr]:.4g} Hz")
        info["largest_separator_dofs"] = sep
        self.info, self.f_hz = info, f
        self.phi = np.zeros((self.basis.N, V.shape[1]))
        self.phi[I] = V
        return f[nr:]

    # ------------------------------------------------------------ results
    def participation(self):
        """per mode and direction x, y, z: participation factor and effective mass (kg). Returns (gamma, meff, total_kg)."""
        R = rigid_modes(self.X, [0, 0, 0])[:, :3]
        MR = self.mdot(R)
        g = self.phi.T @ MR
        return g, g ** 2 * 1e3, np.sum(R * MR, axis=0) * 1e3

    def mode_at(self, points, i):
        return (self.basis.probes(np.asarray(points, float).T) @ self.phi[:, i]).reshape(-1, 3)

    def summary(self):
        g, me, tot = self.participation()
        out = {"label": LABEL, "nodes": int(self.mesh.nvertices), "tets": int(self.mesh.nelements), "dofs": int(self.basis.N), "free_dofs": self._n,
               "element": "10-node tetrahedron (P2), consistent mass", "E_mpa": self.E, "nu": self.nu, "rho_kg_m3": self.rho * 1e12,
               "bodies": self.bodies, "curved_elements": self.curved, "straightened_elements": self.straightened, "symmetry_like_planes": [p["label"] for p in self.planes], "part_mass_kg": self.part_mass * 1e3, "attached_masses": self.masses, "total_mass_kg": float(tot[0]),
               "rigid_body_modes": self.n_rigid, "rigid_body_hz": self.f_hz[:self.n_rigid].tolist(), "solver": self.info, "modes": []}
        for i in range(self.n_rigid, len(self.f_hz)):
            U = np.linalg.norm(self.phi[:, i].reshape(-1, 3), axis=1)
            j = int(U.argmax())
            out["modes"].append({"mode": i - self.n_rigid + 1, "hz": float(self.f_hz[i]), "participation_factor_sqrt_tonne": g[i].tolist(),
                                 "effective_mass_fraction": (me[i] / tot).tolist(), "moves_most_at": self.X[:, 3 * j].tolist(),
                                 **({"family": self.family[i]} if self.family[i] else {}),
                                 "direction_there": (self.phi[3 * j:3 * j + 3, i] / U[j]).tolist()})
        out["effective_mass_fraction_sum"] = (me.sum(axis=0) / tot).tolist()
        return out

    def write(self, out, name="solid_modal"):
        os.makedirs(out, exist_ok=True)
        nv, nr = self.mesh.nvertices, self.n_rigid
        sh = {}
        for i in range(nr, len(self.f_hz)):  # vertex displacement, scaled so the largest is 1
            u = self.phi[: 3 * nv, i].reshape(-1, 3)
            sh[f"mode_{i - nr + 1}"] = u / max(np.linalg.norm(u, axis=1).max(), 1e-300)
        npz = os.path.join(out, name + ".npz")
        np.savez_compressed(npz, points=self.mesh.p[:, :nv].T, tets=self.mesh.t.T, hz=self.f_hz[nr:], shapes=np.stack(list(sh.values())))
        files = {"modes_npz": npz}
        try:
            import meshio
        except ImportError:
            return files
        files["modes_vtu"] = os.path.join(out, name + ".vtu")
        meshio.write_points_cells(files["modes_vtu"], self.mesh.p[:, :nv].T, [("tetra", self.mesh.t.T)], point_data=sh)
        return files


def run_modal(geometry=None, maxh=None, fixes=(), masses=(), material=None, E=None, nu=None, rho=None, modes=6, cover_hz=0.0, mesh=None,
              grading=0.3, solver="auto", symmetry=False):
    """mesh, constrain, attach masses, solve. symmetry: see ModalModel.solve_all. cover_hz: keep adding modes until one lies above it (or MAX_MODES). Returns (ModalModel, summary)."""
    E, nu, _, src = material_props(material, E, nu)
    if rho is None:
        if not material:
            raise ValueError("solid_modal: give a material name or rho_kg_m3")
        from .materials import MATERIALS
        rho = MATERIALS[material]["rho"]
        src.append(f"density {rho} kg/m3 from materials.py {material}")
    if not (E > 0 and -1 < nu < 0.5 and float(rho) > 0 and math.isfinite(E * float(rho))):
        raise ValueError(f"solid_modal: impossible material: E {E} MPa, nu {nu}, density {rho} kg/m3")
    if mesh is None:
        mesh = SC.mesh_curved(geometry, maxh, grading=grading)
    M = ModalModel(mesh, E, nu, rho)
    for fx in fixes:
        fx = dict(fx)
        M.fix(fx.pop("select"), **fx)
    for ms in masses:
        ms = dict(ms)
        M.add_mass(ms.pop("select"), **ms)
    M.solve_all(modes, symmetry=symmetry, solver=solver, cover_hz=cover_hz)
    s = M.summary()
    s["material_source"], s["maxh_mm"] = src, maxh
    return M, s


# ---------------------------------------------------------------- the check
def _modern(spec):
    """a copy of the spec with the keys of the 17 Dec 2026 verb renamed; the two names together must agree."""
    from phlasma.core.jobs import BadJob
    if not isinstance(spec, dict):
        raise BadJob("solid_modal: the spec must be a dict")
    spec = SC.without_private(spec)
    for old, new in OLD_KEYS.items():
        if old in spec:
            v = spec.pop(old)
            if spec.setdefault(new, v) != v:
                raise BadJob(f"solid_modal: {old} and {new} are the same setting but differ: {v!r}, {spec[new]!r}")
    return spec


def _num(v, what, lo=0.0):
    from phlasma.core.jobs import BadJob
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= lo:
        raise BadJob(f"solid_modal: {what} must be a number above {lo:g}, got {v!r}")
    return float(v)


def _bands(spec):
    from phlasma.core.jobs import BadJob
    out = []
    avoid = spec.get("avoid") or []
    if not isinstance(avoid, (list, tuple)):
        raise BadJob("solid_modal: avoid must be a list of {hz, margin, why}")
    for a in avoid:
        SC.known_keys(a, {"hz", "margin", "why"}, "solid_modal: avoid")
        if "hz" not in a:
            raise BadJob(f"solid_modal: avoid entry needs hz: {a!r}")
        hz = a["hz"] if isinstance(a["hz"], (list, tuple)) else [a["hz"], a["hz"]]
        if len(hz) != 2:
            raise BadJob(f"solid_modal: avoid hz must be a frequency or [low, high], got {a['hz']!r}")
        lo, hi = (_num(h, "avoid hz") for h in hz)
        m = _num(a.get("margin", 0.2), "avoid margin", lo=-1e-12)
        if hi < lo or m >= 1:
            raise BadJob(f"solid_modal: avoid band {a!r}: need low <= high and margin < 1")
        if lo == hi and m <= 0:
            raise BadJob(f"solid_modal: avoid {a!r}: margin 0 around a single frequency judges nothing")
        out.append((lo, hi, m, str(a.get("why") or "")))
    return out


def _check_select(sel, where):
    """the keys that belong to the one kind of selector given: solid_fea would silently drop an `at` beside a box"""
    SC.check_select(sel, where)
    if callable(sel):
        return
    allowed = {"tol"} | next({k} | more for k, more in (("plane", {"at"}), ("box", set()), ("near", {"radius"}), ("cad_face", set())) if k in sel)
    if isinstance(sel.get("plane"), dict):
        SC.known_keys(sel["plane"], {"point", "normal"}, where + " select plane")
        allowed.discard("at")
    SC.known_keys(sel, allowed, where + " select")


def _strict(spec, standalone):
    """every key at every level must be one we use, and what is easy to get wrong must be said aloud"""
    from phlasma.core.jobs import BadJob
    for k, why in UNUSED_KEYS.items():
        if k in spec:
            raise BadJob(f"solid_modal: {k!r} is not used: {why}")
    SC.known_keys(spec, SPEC_KEYS, "solid_modal")
    for key, item, needs in (("fixes", {"select", "dofs", "on"}, "select"), ("masses", {"select", "mass_kg", "at", "inertia_kg_mm2"}, "select")):
        v = spec.get(key)
        if v is None:
            continue
        if not isinstance(v, (list, tuple)):
            raise BadJob(f"solid_modal: {key} must be a list")
        for i, d in enumerate(v):
            where = f"solid_modal: {key}[{i}]"
            SC.known_keys(d, item, where)
            if needs not in d:
                raise BadJob(f"{where} needs {needs!r}")
            _check_select(d["select"], where)
            if d.get("on", "faces") not in ("faces", "points"):
                raise BadJob(f"{where}: on must be faces or points, got {d['on']!r}")
            dofs = d.get("dofs", "xyz")
            if not isinstance(dofs, str) or not dofs or set(dofs) - set("xyz"):
                raise BadJob(f"{where}: dofs must be letters out of xyz, got {dofs!r}")
    free = SC.flag(spec, "free", False, "solid_modal")
    SC.flag(spec, "bonded", False, "solid_modal")
    if "symmetry" in spec:
        SC.flag(spec, "symmetry", False, "solid_modal")
    if free and spec.get("fixes"):
        raise BadJob("solid_modal: free is true but fixes are given")
    if not free and not spec.get("fixes") and not (standalone and spec.get("fixes") == []):
        raise BadJob('solid_modal: no fixes: give the supports, or "free": true for a part that floats (free-free)')


def _moved(f1, f2, n):
    """relative change of the first n frequencies between two meshes"""
    n = min(n, len(f1), len(f2))
    return np.abs(f2[:n] / f1[:n] - 1)


def _finer_mesh(geo, h1, h, ratio, grading, tets1, hot):
    """a mesh that is finer overall AND where the last run's modes store their energy. h1: maxh of the first mesh (sets the curvature rule).
    Returns (mesh, maxh, size ratio at the energy)."""
    from scipy.spatial import cKDTree
    c, size, w = hot
    for _ in range(5):
        # Netgen's elements come out at about 0.8 x the size asked for: 1.2 turns a measured size back into a request
        mesh = SC.mesh_curved(geo, h, grading=grading, curvature=h1 / h, local=[(p, 1.2 * q * ratio) for p, q in zip(c, size)])
        P = mesh["points"][mesh["tets"]]
        vol = np.abs(np.einsum("ij,ij->i", np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), P[:, 3] - P[:, 0])) / 6
        _, near = cKDTree(P.mean(axis=1)).query(c, k=min(4, len(P)))
        got = float(w @ (element_size(vol[near]).reshape(len(c), -1).mean(axis=1) / size) / w.sum())
        if len(mesh["tets"]) >= MIN_MORE_TETS * tets1 and got <= HOT_RATIO:
            return mesh, h, got
        h, ratio = 0.8 * h, 0.8 * ratio
    raise ModalError(f"could not make a second mesh that is really finer: {len(mesh['tets'])} against {tets1} elements, size ratio {got:.2f} where the part bends most")


def _solve_spec(spec, base, standalone=False):  # standalone: the verb, which also writes results nobody judges
    from phlasma.core.jobs import BadJob
    for k in ("geometry", "maxh_mm"):
        if k not in spec:
            raise BadJob(f"solid_modal: spec needs {k!r}")
    _strict(spec, standalone)
    bands = _bands(spec)
    min_hz = None if spec.get("min_hz") is None else _num(spec["min_hz"], "min_hz")
    if not standalone and min_hz is None and not bands:
        raise BadJob("solid_modal: nothing to judge: give min_hz and/or avoid")
    h1 = _num(spec["maxh_mm"], "maxh_mm")
    h2 = _num(spec.get("refine") or h1 / 1.5, "refine")
    if h2 >= h1:
        raise BadJob(f"solid_modal: refine ({h2:g} mm) must be finer than maxh_mm ({h1:g} mm)")
    tol = _num(spec.get("convergence_max", CONVERGENCE_MAX), "convergence_max")
    if tol > SC.MAX_MESH_CHANGE:
        raise BadJob(f"solid_modal: convergence_max {tol:g} is above {SC.MAX_MESH_CHANGE:g}: a mesh that moves the answer more than that shows nothing")
    n = spec.get("modes", 6)
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_MODES:
        raise BadJob(f"solid_modal: modes must be a whole number from 1 to {MAX_MODES}")
    lim = spec.get("allow_rigid_modes", 0)
    if isinstance(lim, bool) or not isinstance(lim, int) or lim < 0:
        raise BadJob("solid_modal: allow_rigid_modes must be a whole number >= 0")
    if spec.get("solver", "auto") not in ("auto", "direct", "lobpcg"):
        raise BadJob("solid_modal: solver must be auto, direct or lobpcg")
    if spec.get("rho_kg_m3") is not None:
        rho, (lo, hi) = _num(spec["rho_kg_m3"], "rho_kg_m3"), DENSITY_RANGE
        if not lo <= rho <= hi:
            raise BadJob(f"solid_modal: rho_kg_m3 {rho:g} is outside {lo:g} to {hi:g}: the unit is kg/m3 (steel 7850, not 7.85)")
    if spec.get("E_mpa") is not None:
        SC.check_material(_num(spec["E_mpa"], "E_mpa"), None, "solid_modal")
    grading = _num(spec.get("grading", 0.3), "grading")
    geo = spec["geometry"]
    if isinstance(geo, (str, os.PathLike)):
        geo = os.path.join(base or "", geo)
        if not os.path.isfile(geo):
            raise BadJob(f"solid_modal: no such geometry file: {geo}")
    cover = max([hi * (1 + m) for _, hi, m, _ in bands], default=0.0)
    kw = dict(fixes=spec.get("fixes") or (), masses=spec.get("masses") or (), material=spec.get("material"), E=spec.get("E_mpa"), nu=spec.get("nu"),
              rho=spec.get("rho_kg_m3"), modes=n, cover_hz=1.05 * cover, solver=spec.get("solver", "auto"),
              symmetry=spec.get("symmetry", None if standalone else False))  # unanswered, the verb takes the safe reading (and fails its symmetry_answered check); 5 % over: the judged value sits below the computed one
    runs, err, h = [], None, h1
    try:
        mesh = SC.mesh_curved(geo, h1, grading=grading)
        SC.require_bonded(mesh.get("solids", 1), spec.get("bonded", False), "solid_modal")
        runs.append(run_modal(mesh=mesh, maxh=h1, **kw))
        planes = runs[0][1]["symmetry_like_planes"]
        if planes and "symmetry" not in spec and not standalone:
            raise BadJob(f"solid_modal: the face {', '.join(planes)} is held only along its normal, as at a symmetry cut. Say \"symmetry\": true if the part goes on "
                         "behind it (the modes that bend the other way across it are then solved too), or \"symmetry\": false if a real guide holds it from both sides")
        if spec.get("symmetry") and not planes:
            raise BadJob("solid_modal: symmetry is true, but no flat face is held along its normal only (within 10 degrees), so there is no symmetry cut to treat")
        h, ratio = h2, h2 / h1
        while True:
            mesh, h, got = _finer_mesh(geo, h1, h, ratio, grading, len(mesh["tets"]), runs[-1][0].hot_spots(n))
            runs.append(run_modal(mesh=mesh, maxh=h, **kw))
            runs[-1][1]["hot_size_ratio"] = got
            a, b = (x[0].f_hz[x[0].n_rigid:] for x in runs[-2:])
            if _moved(a, b, max(n, int((b < cover).sum()) + 1)).max() <= tol or len(runs) >= MAX_MESHES or runs[-1][1]["dofs"] > MAX_ADAPT_DOFS:
                break
            h, ratio = 0.8 * h, 0.6
    except SC.SolidError as e:
        err = f"maxh {h:g} mm: {e}"
    except (ImportError, BadJob):
        raise
    except Exception as e:  # bad selector, bad material, or the mesher (its errors have their own types) could not read the part
        raise BadJob(f"solid_modal: {e if str(e).startswith('solid_') else repr(e)}") from None
    return runs, err, {"bands": bands, "min_hz": min_hz, "tol": tol, "n": n, "cover": cover}


def _judge(spec, runs, err, q):
    method = ("eigenvalues of a 3D solid model with quadratic tetrahedra and consistent mass: shift-invert Lanczos with a Sturm count, "
              "or LOBPCG with algebraic multigrid on large models")
    rows = []

    def row(text, plain, ok, value, limit, op, unit, assumes):
        rows.append({"text": text, "plain": plain, "pass": bool(ok), "value": value, "limit": limit, "op": op, "unit": unit,
                     "method": method, "assumes": assumes})
    if err:
        row(f"The vibration solution must be reliable: it failed ({err}).", "Could the vibration be computed at all?", False, None, RESIDUAL_MAX, "<=", "",
            "A failed solution counts as a failed part, never as a pass.")
        return rows, {"label": LABEL, "error": err}
    (M1, s1), (M2, s2) = runs[-2:]  # the finest mesh is judged, against the one before it
    f1, f2 = (np.array([m["hz"] for m in s["modes"]]) for s in (s1, s2))
    held = bool(spec.get("fixes"))
    nu_src = [t for t in s2["material_source"] if "ASSUMED" in t]
    base = ("Linear elastic, no damping, no preload; " + ("supports are perfectly stiff, real bolted joints are softer and lower the frequency"
            if held else "the part floats free, as if hung on soft cords") + "; attached masses add weight and no stiffness"
            + ("; a point or edge support on a solid has no mesh-independent stiffness, so the frequency keeps creeping down as the mesh is refined"
               if any(isinstance(x, dict) and x.get("on") == "points" for x in spec.get("fixes") or ()) else "")
            + ("; " + "; ".join(nu_src) if nu_src else "") + ". Simulation only, nothing built.")
    planes, warn = ", ".join(s2["symmetry_like_planes"]), []
    cut = "combinations" in s2["solver"]
    if cut:
        base = f"The part continues as a mirror image behind {planes}; symmetric and antisymmetric modes were both solved. " + base
    elif planes and "symmetry" not in spec:
        warn.append(f"modes antisymmetric across face {planes}, which is held only along its normal, were NOT looked for")
    elif planes:
        warn.append(f"the spec states that face {planes} is a real two-sided guide, not a symmetry plane")
    fam = [m.get("family", "") for m in s2["modes"]]

    def kind(i):
        return f", {fam[i]}" if fam[i] else ""
    # the change between the meshes, mode by mode (modes only the finer run has: the worst change of the others)
    m = min(len(f1), len(f2))
    gap = np.abs(f2[:m] - f1[:m])
    gap = np.r_[gap, f2[m:] * (gap / f2[:m]).max()]
    low, high = np.maximum(f2 - gap, 0.0), f2 + np.where(np.r_[f2[:m] > f1[:m], np.zeros(len(f2) - m, bool)], gap, 0.0)  # the true value lies further in the direction the mesh moved it, and never trust up
    worst = max(s1["solver"]["max_rel_residual"], s2["solver"]["max_rel_residual"])
    proof = {s["solver"]["complete"] for s in (s1, s2)}
    how = {"proved": "a Sturm count proves no mode was missed", "probed": "a search for missed modes found none (strong evidence, not proof)",
           "not checked": "the count of modes could not be checked"}
    state = "not checked" if "not checked" in proof else "probed" if "probed" in proof else "proved"
    row(f"The computed modes must satisfy the vibration equations to {RESIDUAL_MAX:g}: worst residual {worst:.1e}; {how[state]}.",
        "Did the solver really find the vibration modes, and all of them?", worst <= RESIDUAL_MAX and state != "not checked", worst, RESIDUAL_MAX, "<=", "", base)
    nr = s2["rigid_body_modes"]
    lim = spec.get("allow_rigid_modes", 0 if held else 6 * s2["bodies"])
    row(f"The supports may leave at most {lim} ways to move without bending: {nr} found{' in the whole mirrored part' if cut else ''}." + "".join(f" {w[0].upper()}{w[1:]}." for w in warn),
        "Is the part held firmly, with no way to slide or spin?" if held else "Does the free-floating part have only its natural free motions?",
        nr <= lim and s1["rigid_body_modes"] == nr, nr, lim, "<=", "modes", "Counted from the supports and confirmed by near-zero computed frequencies.")
    if q["min_hz"] is not None:
        i = int(low.argmin())
        row(f"The lowest natural frequency must be at least {q['min_hz']:g} Hz: {low[i]:.4g} Hz ({f2[i]:.4g} Hz computed{kind(i)}, less the {gap[i]:.2g} Hz it moved between the meshes).",
            "Is the part stiff enough not to ring at low speed?",
            low[i] >= q["min_hz"], float(low[i]), q["min_hz"], ">=", "Hz", base)
    for lo, hi, m, why in q["bands"]:
        sep = np.where(high < lo, 1 - high / lo, np.where(low > hi, low / hi - 1, 0.0))
        i = int(sep.argmin())
        covered = low[-1] >= hi * (1 + m)
        name = f"{lo:g} Hz" if lo == hi else f"{lo:g} to {hi:g} Hz"
        t = f"No natural frequency may lie within {100 * m:g} % of {name}{' (' + why + ')' if why else ''}: nearest is mode {i + 1} at {f2[i]:.4g} Hz{kind(i)}, " + \
            (f"{100 * sep[i]:.3g} % away after allowing for the {gap[i]:.2g} Hz it moved between the meshes" if sep[i] > 0 else "in the band")
        row(t + ("." if covered else f"; only searched up to {f2[-1]:.4g} Hz, which is not enough."),
            f"Does the part stay out of resonance with {why or name}?", covered and sep[i] > 0 and sep[i] >= m, float(sep[i]), m, ">=", "fraction", base)
    n = min(len(f1), len(f2), max(q["n"], int((f2 < q["cover"]).sum()) + 1))
    ch = _moved(f1, f2, n)
    i = int(ch.argmax())
    hot = s2["hot_size_ratio"]
    finer = s2["dofs"] >= 1.3 * s1["dofs"]
    row(f"The frequencies must settle when the mesh is refined: at most {100 * q['tol']:g} % change, got {100 * ch[i]:.3g} % (mode {i + 1} of {n}, "
        f"{s1['dofs']} to {s2['dofs']} unknowns, elements {hot:.2f} x the size where it bends most)" + ("." if finer else "; the second mesh is barely finer, so this proves nothing.") + SC.loosened(q["tol"], CONVERGENCE_MAX, "mesh-change"),
        "Is the computer model fine enough to trust the answer?", finer and ch[i] <= q["tol"], float(ch[i]), q["tol"], "<=", "fraction",
        f"{len(runs)} meshes, the last two at most {s1['maxh_mm']:.3g} and {s2['maxh_mm']:.3g} mm, finer where the modes store energy; the finer one is judged, moved by this change to the unsafe side. Coarse meshes overestimate frequency.")
    res = {**s2, "elastic_hz": f2.tolist(), "judged_hz": low.tolist(), "warnings": warn, "meshes": [{"maxh_mm": s["maxh_mm"], "dofs": s["dofs"], "elastic_hz": [x["hz"] for x in s["modes"]]} for _, s in runs],
           "coarse": {"maxh_mm": s1["maxh_mm"], "dofs": s1["dofs"], "elastic_hz": f1.tolist(), "solver": s1["solver"]}}
    return rows, res


def modal_check(spec, base=""):
    """judge one manifest spec. Keys: geometry, maxh_mm, refine?, material | E_mpa + nu + rho_kg_m3, fixes (or "free": true for a floating part),
    masses?, modes? (6), min_hz? and/or avoid? [{hz: f | [lo, hi], margin: 0.2, why}], convergence_max? (0.05), allow_rigid_modes?, solver?,
    bonded? (true: several touching solids in the file really are one part), symmetry? (true / false, required when a flat face is held only
    along its normal: true = a symmetry cut, the antisymmetric modes are solved as well; false = a real two-sided guide), why?, note?. Any other key is an error."""
    spec = _modern(spec)
    spec.pop("_dir", None)
    runs, err, q = _solve_spec(spec, base)
    rows, res = _judge(spec, runs, err, q)
    return {"name": spec.get("name") or "natural frequencies", "pass": all(r["pass"] for r in rows), "rows": rows, "result": res}


def solid_modal(job, out, log, **opts):
    """Natural frequencies and mode shapes of a STEP/STL part with quadratic tets: lowest frequency, resonance bands to avoid, effective mass, rigid-body motions, mesh convergence; simulation only.

    job: {geometry, maxh_mm, refine?, material (materials.py name) or E_mpa + nu + rho_kg_m3, fixes: [{select, dofs?, on?}] ([] or "free": true = floating),
          masses?: [{select, mass_kg, at?, inertia_kg_mm2?}], modes?, min_hz?, avoid?: [{hz: f or [lo, hi], margin?, why?}],
          convergence_max?, allow_rigid_modes?, bonded?, symmetry?}. The older names n_modes and min_first_hz still work. Selectors: see solid_fea."""
    job = _modern(job)
    runs, err, q = _solve_spec(job, job.get("_dir") or "", standalone=True)
    rows, res = _judge(job, runs, err, q)
    os.makedirs(out, exist_ok=True)
    files = runs[-1][0].write(out) if not err else {}
    path = os.path.join(out, "solid_modal.json")
    with open(path, "w") as f:
        json.dump({"label": LABEL, "pass": all(r["pass"] for r in rows), "rows": rows, "result": res}, f, indent=1, default=float)
    hz = res.get("elastic_hz") or [None]
    log("solid_modal_solved", first_hz=hz[0], rigid=res.get("rigid_body_modes"), error=err)
    names = ["solver"]
    if not err:
        names += ["rigid_body_modes"] + ["first_frequency"] * (q["min_hz"] is not None) + [f"avoid_{i + 1}" for i in range(len(q["bands"]))] + ["mesh_convergence"]
    checks = {n: {k: r[k] for k in ("pass", "text", "value", "limit", "op", "unit")} for n, r in zip(names, rows, strict=True)}
    for name, ok, text in (("requirement_given", q["min_hz"] is not None or bool(q["bands"]), "the job must say what the frequencies have to satisfy: min_hz and/or avoid"),
                           ("free_declared", bool(job.get("fixes")) or job.get("free") is True, 'a part without fixes needs "free": true'),
                           ("symmetry_answered", bool(err) or "symmetry" in job or not res["symmetry_like_planes"],
                            'a flat face is held only along its normal: say "symmetry": true (a cut, solved as such here) or false (a real guide)')):
        checks[name] = {"pass": ok, "text": text}
    return {"outputs": {"summary": path, **files}, "checks": checks,
            "metrics": {"first_elastic_hz": hz[0], "elastic_hz": hz, "frequencies_hz": (res.get("rigid_body_hz") or []) + [f for f in hz if f is not None], "rigid_body_modes": res.get("rigid_body_modes"), "label": LABEL}}
