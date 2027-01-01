"""Natural frequencies and mode shapes of a 3D solid part (STEP, BREP, STL or a build123d shape): simulation only, nothing built.

K phi = w^2 M phi on the 10-node tetrahedra of solid_fea.py. K and the consistent mass matrix M are both integrated exactly for
straight-sided tets (order 2 for K, order 4 for the P2 x P2 mass). Undamped, small vibration, no preload, no contact.

Eigensolver, small systems (<= DIRECT_MAX_DOFS free dofs): shift-invert Lanczos (ARPACK through scipy eigsh) on K - sM with a NEGATIVE
shift s, so the factored matrix is positive definite also for a free or half-held part. SuperLU runs in symmetric mode (minimum degree
on A+A^T, diagonal pivots), which halves the time of the default column ordering and makes the signs of U's diagonal the inertia of the
matrix. That gives the Sturm check: a second factorisation at a shift between two computed modes counts ALL modes below it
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

Finite element frequencies converge from ABOVE, so a coarse mesh looks safer than it is: modal_check solves two meshes, judges the finer
one and has a mesh-convergence row. Units mm, N, MPa; density and masses in kg/m3 and kg (tonne internally)."""
import json
import math
import os

import numpy as np
from scipy.sparse.linalg import LinearOperator, eigsh, lobpcg, splu

from .solid_fea import LABEL, Model, material_props, mesh_geometry

DIRECT_MAX_DOFS = 45000   # MY CHOICE: bulky parts fill in fast; see docs/benchmarks/solid_modal.md for measured times
RESIDUAL_MAX = 1e-4       # MY CHOICE: |K phi - w^2 M phi| in the diag(M)^-1 norm over w^2; about the worst relative error of w^2
RIGID_RATIO = 1e-2        # MY CHOICE: a rigid-body mode must be below 1 % of the first elastic frequency (measured: below 1e-3)
MAX_MODES = 120           # MY CHOICE: cap when a high `avoid` band asks for many modes
LOBPCG_ROUNDS, LOBPCG_ITERS = 20, 15  # MY CHOICE: restarts, each checked against our own residual measure
GUARD = 4                 # extra modes computed above the ones reported
OLD_KEYS = {"n_modes": "modes", "min_first_hz": "min_hz"}  # job files written for the 17 Dec 2026 solid_modal verb
SPEC_KEYS = {"name", "geometry", "maxh_mm", "refine", "material", "E_mpa", "nu", "rho_kg_m3", "fixes", "masses", "modes", "min_hz", "avoid",
             "convergence_max", "allow_rigid_modes", "solver", "grading", "why"}


class ModalError(RuntimeError):
    """the eigensolver did not deliver modes that can be trusted."""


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
        self.E, self.nu, self.rho = float(E), float(nu), float(rho_kg_m3) * 1e-12  # tonne/mm3
        self.lam, self.mu = lame_parameters(self.E, self.nu)
        self.K = linear_elasticity(self.lam, self.mu).assemble(self.basis).tocsr()

        @BilinearForm
        def mass(u, v, w):
            return sum(u[i] * v[i] for i in range(3))
        self._massform = mass
        self.M = (self.rho * mass.assemble(Basis(self.mesh, self.elem, intorder=4))).tocsr()
        self.U = np.zeros((self.basis.N, 0))  # attached rigid bodies: full mass matrix = M + U U^T
        self.masses = []
        self.X = self.basis.doflocs
        t = np.zeros(self.basis.N)
        t[0::3] = 1.0
        self.part_mass = float(t @ (self.M @ t))

    def add_mass(self, select, mass_kg, at=None, inertia_kg_mm2=None):
        from skfem import FacetBasis
        fac = self.facets(select)
        if len(fac) == 0:
            raise ValueError(f"solid_modal: mass selector {select!r} picked no boundary faces")
        m = float(mass_kg) * 1e-3
        if not (m > 0 and math.isfinite(m)):
            raise ValueError("solid_modal: mass_kg must be a positive number")
        W = self._massform.assemble(FacetBasis(self.mesh, self.elem, facets=fac, intorder=4)).tocsr()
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

    # ------------------------------------------------------------ eigenproblem
    def _factor(self, s):
        """LU of K - s M0 on the free dofs, symmetric mode. Returns (lu, number of negative pivots or None when pivoting broke symmetry)."""
        lu = splu((self._Kc - s * self._Mc).tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options={"SymmetricMode": True})
        neg = int((lu.U.diagonal() < 0).sum()) if np.array_equal(lu.perm_r, lu.perm_c) else None
        return lu, neg

    def _count_below(self, s):
        """number of modes with w^2 < s, s > 0, by Sylvester's law of inertia; None when it cannot be told."""
        try:
            lu, neg = self._factor(s)
        except (RuntimeError, MemoryError):  # exactly singular (s hit an eigenvalue) or too big
            return None
        if neg is None:
            return None
        Uc = self._Uc
        # the factorisation ran without pivoting on an indefinite matrix: only trust its signs when it also solves accurately
        b = np.random.default_rng(1).standard_normal(self._n)
        x = lu.solve(b)
        r = self._Kc @ x - s * (self._Mc @ x) - b
        if not np.linalg.norm(r) <= 1e-5 * np.linalg.norm(b):
            return None
        if Uc.shape[1]:  # K - s(M0 + UU^T): inertia additivity on [[K - sM0, U], [U^T, I/s]]
            S = np.eye(Uc.shape[1]) / s - Uc.T @ lu.solve(Uc)
            neg += int((np.linalg.eigvalsh(0.5 * (S + S.T)) < 0).sum())
        return neg

    def _residuals(self, lam, V):
        MV = self._Mc @ V + self._Uc @ (self._Uc.T @ V)
        R = self._Kc @ V - MV * lam
        d = self._Mc.diagonal() + np.sum(self._Uc ** 2, axis=1)
        return np.sqrt(np.sum(R ** 2 / d[:, None], axis=0) / np.sum(V * MV, axis=0)), MV

    def _lanczos(self, k, s):
        n, Uc = self._n, self._Uc
        lu, _ = self._factor(s)
        if Uc.shape[1]:  # Woodbury for the attached rigid bodies
            Z = lu.solve(Uc)
            C = np.linalg.inv(np.eye(Uc.shape[1]) / (-s) + Uc.T @ Z)

            def inv(b):
                y = lu.solve(b)
                return y - Z @ (C @ (Uc.T @ y))
        else:
            inv = lu.solve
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
        """solve for the lowest n_elastic elastic modes. Sets lam, phi (mass-normalised, tonne), n_rigid, info; raises ModalError."""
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
        direct = solver == "direct" or (solver == "auto" and self._n <= DIRECT_MAX_DOFS)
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
                if self._n > 3 * DIRECT_MAX_DOFS:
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
        self.info, self.lam, self.f_hz = info, lam, f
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
               "bodies": self.bodies, "part_mass_kg": self.part_mass * 1e3, "attached_masses": self.masses, "total_mass_kg": float(tot[0]),
               "rigid_body_modes": self.n_rigid, "rigid_body_hz": self.f_hz[:self.n_rigid].tolist(), "solver": self.info, "modes": []}
        for i in range(self.n_rigid, len(self.f_hz)):
            U = np.linalg.norm(self.phi[:, i].reshape(-1, 3), axis=1)
            j = int(U.argmax())
            out["modes"].append({"mode": i - self.n_rigid + 1, "hz": float(self.f_hz[i]), "participation_factor_sqrt_tonne": g[i].tolist(),
                                 "effective_mass_fraction": (me[i] / tot).tolist(), "moves_most_at": self.X[:, 3 * j].tolist(),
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
        np.savez_compressed(npz, points=self.mesh.p.T, tets=self.mesh.t.T, hz=self.f_hz[nr:], shapes=np.stack(list(sh.values())))
        files = {"modes_npz": npz}
        try:
            import meshio
        except ImportError:
            return files
        files["modes_vtu"] = os.path.join(out, name + ".vtu")
        meshio.write_points_cells(files["modes_vtu"], self.mesh.p.T, [("tetra", self.mesh.t.T)], point_data=sh)
        return files


def run_modal(geometry=None, maxh=None, fixes=(), masses=(), material=None, E=None, nu=None, rho=None, modes=6, cover_hz=0.0, mesh=None,
              grading=0.3, solver="auto"):
    """mesh, constrain, attach masses, solve. cover_hz: keep adding modes until one lies above it (or MAX_MODES). Returns (ModalModel, summary)."""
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
        mesh = mesh_geometry(geometry, maxh, grading=grading)
    M = ModalModel(mesh, E, nu, rho)
    for fx in fixes:
        fx = dict(fx)
        M.fix(fx.pop("select"), **fx)
    for ms in masses:
        ms = dict(ms)
        M.add_mass(ms.pop("select"), **ms)
    n = int(modes)
    f = M.modes(n, solver=solver)
    while f[-1] < cover_hz and n < MAX_MODES:
        n = min(2 * n, MAX_MODES)
        f = M.modes(n, solver=solver)
    s = M.summary()
    s["material_source"], s["maxh_mm"] = src, maxh
    return M, s


# ---------------------------------------------------------------- the check
def _modern(spec):
    """a copy of the spec with the keys of the 17 Dec 2026 verb renamed; the two names together must agree."""
    from phlasma.core.jobs import BadJob
    if not isinstance(spec, dict):
        raise BadJob("solid_modal: the spec must be a dict")
    spec = dict(spec)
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
        if not isinstance(a, dict) or "hz" not in a:
            raise BadJob(f"solid_modal: avoid entry needs hz: {a!r}")
        hz = a["hz"] if isinstance(a["hz"], (list, tuple)) else [a["hz"], a["hz"]]
        if len(hz) != 2:
            raise BadJob(f"solid_modal: avoid hz must be a frequency or [low, high], got {a['hz']!r}")
        lo, hi = (_num(h, "avoid hz") for h in hz)
        m = _num(a.get("margin", 0.2), "avoid margin", lo=-1e-12)
        if hi < lo or m >= 1:
            raise BadJob(f"solid_modal: avoid band {a!r}: need low <= high and margin < 1")
        out.append((lo, hi, m, str(a.get("why") or "")))
    return out


def _solve_spec(spec, base, need_requirement=True):
    from phlasma.core.jobs import BadJob
    for k in ("geometry", "maxh_mm"):
        if k not in spec:
            raise BadJob(f"solid_modal: spec needs {k!r}")
    bands = _bands(spec)
    min_hz = None if spec.get("min_hz") is None else _num(spec["min_hz"], "min_hz")
    if need_requirement and min_hz is None and not bands:
        raise BadJob("solid_modal: nothing to judge: give min_hz and/or avoid")
    h1 = _num(spec["maxh_mm"], "maxh_mm")
    h2 = _num(spec.get("refine") or h1 / 1.5, "refine")
    if h2 >= h1:
        raise BadJob(f"solid_modal: refine ({h2:g} mm) must be finer than maxh_mm ({h1:g} mm)")
    tol = _num(spec.get("convergence_max", 0.05), "convergence_max")
    n = spec.get("modes", 6)
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_MODES:
        raise BadJob(f"solid_modal: modes must be a whole number from 1 to {MAX_MODES}")
    if spec.get("solver", "auto") not in ("auto", "direct", "lobpcg"):
        raise BadJob("solid_modal: solver must be auto, direct or lobpcg")
    geo = spec["geometry"]
    if isinstance(geo, (str, os.PathLike)):
        geo = os.path.join(base or "", geo)
        if not os.path.isfile(geo):
            raise BadJob(f"solid_modal: no such geometry file: {geo}")
    cover = max([hi * (1 + m) for _, hi, m, _ in bands], default=0.0)
    kw = dict(fixes=spec.get("fixes") or (), masses=spec.get("masses") or (), material=spec.get("material"), E=spec.get("E_mpa"), nu=spec.get("nu"),
              rho=spec.get("rho_kg_m3"), modes=n, cover_hz=cover, grading=spec.get("grading", 0.3), solver=spec.get("solver", "auto"))
    runs, err = [], None
    for h in (h1, h2):
        try:
            runs.append(run_modal(geo, h, **kw))
        except ModalError as e:
            err = f"maxh {h:g} mm: {e}"
            break
        except ImportError:
            raise
        except Exception as e:  # bad selector, bad material, or the mesher (its errors have their own types) could not read the part
            raise BadJob(f"solid_modal: {e if str(e).startswith('solid_') else repr(e)}") from None
    return runs, err, {"h": (h1, h2), "bands": bands, "min_hz": min_hz, "tol": tol, "n": n, "cover": cover}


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
    (M1, s1), (M2, s2) = runs
    f1, f2 = (np.array([m["hz"] for m in s["modes"]]) for s in (s1, s2))
    held = bool(spec.get("fixes"))
    nu_src = [t for t in s2["material_source"] if "ASSUMED" in t]
    base = ("Linear elastic, no damping, no preload; " + ("supports are perfectly stiff, real bolted joints are softer and lower the frequency"
            if held else "the part floats free, as if hung on soft cords") + "; attached masses add weight and no stiffness"
            + ("; a point or edge support on a solid has no mesh-independent stiffness, so the frequency keeps creeping down as the mesh is refined"
               if any(isinstance(x, dict) and x.get("on") == "points" for x in spec.get("fixes") or ()) else "")
            + ("; " + "; ".join(nu_src) if nu_src else "") + ". Simulation only, nothing built.")
    worst = max(s1["solver"]["max_rel_residual"], s2["solver"]["max_rel_residual"])
    proof = {s["solver"]["complete"] for s in (s1, s2)}
    how = {"proved": "a Sturm count proves no mode was missed", "probed": "a search for missed modes found none (strong evidence, not proof)",
           "not checked": "the count of modes could not be checked"}
    state = "not checked" if "not checked" in proof else "probed" if "probed" in proof else "proved"
    row(f"The computed modes must satisfy the vibration equations to {RESIDUAL_MAX:g}: worst residual {worst:.1e}; {how[state]}.",
        "Did the solver really find the vibration modes, and all of them?", worst <= RESIDUAL_MAX and state != "not checked", worst, RESIDUAL_MAX, "<=", "", base)
    nr = s2["rigid_body_modes"]
    lim = spec.get("allow_rigid_modes", 0 if held else 6 * s2["bodies"])
    if isinstance(lim, bool) or not isinstance(lim, int) or lim < 0:
        from phlasma.core.jobs import BadJob
        raise BadJob("solid_modal: allow_rigid_modes must be a whole number >= 0")
    row(f"The supports may leave at most {lim} ways to move without bending: {nr} found.",
        "Is the part held firmly, with no way to slide or spin?" if held else "Does the free-floating part have only its natural free motions?",
        nr <= lim and s1["rigid_body_modes"] == nr, nr, lim, "<=", "modes", "Counted from the supports and confirmed by near-zero computed frequencies.")
    if q["min_hz"] is not None:
        row(f"The lowest natural frequency must be at least {q['min_hz']:g} Hz: {f2[0]:.4g} Hz.", "Is the part stiff enough not to ring at low speed?",
            f2[0] >= q["min_hz"], float(f2[0]), q["min_hz"], ">=", "Hz", base)
    for lo, hi, m, why in q["bands"]:
        sep = np.where(f2 < lo, 1 - f2 / lo, np.where(f2 > hi, f2 / hi - 1, 0.0))
        i = int(sep.argmin())
        covered = f2[-1] >= hi * (1 + m)
        name = f"{lo:g} Hz" if lo == hi else f"{lo:g} to {hi:g} Hz"
        t = f"No natural frequency may lie within {100 * m:g} % of {name}{' (' + why + ')' if why else ''}: nearest is mode {i + 1} at {f2[i]:.4g} Hz, {100 * sep[i]:.3g} % away"
        row(t + ("." if covered else f"; only searched up to {f2[-1]:.4g} Hz, which is not enough."),
            f"Does the part stay out of resonance with {why or name}?", covered and sep[i] >= m, float(sep[i]), m, ">=", "fraction", base)
    n = min(len(f1), len(f2), max(q["n"], int((f2 < q["cover"]).sum()) + 1))
    ch = np.abs(f2[:n] / f1[:n] - 1)
    i = int(ch.argmax())
    finer = s2["dofs"] >= 1.3 * s1["dofs"]
    row(f"The frequencies must settle when the mesh is refined: at most {100 * q['tol']:g} % change, got {100 * ch[i]:.3g} % (mode {i + 1} of {n}, "
        f"{s1['dofs']} to {s2['dofs']} unknowns)" + ("." if finer else "; the second mesh is barely finer, so this proves nothing."),
        "Is the computer model fine enough to trust the answer?", finer and ch[i] <= q["tol"], float(ch[i]), q["tol"], "<=", "fraction",
        f"Meshes of {q['h'][0]:g} and {q['h'][1]:g} mm; the finer one is judged. Coarse meshes overestimate frequency.")
    res = {**s2, "elastic_hz": f2.tolist(), "coarse": {"maxh_mm": s1["maxh_mm"], "dofs": s1["dofs"], "elastic_hz": f1.tolist(), "solver": s1["solver"]}}
    if extra := sorted(k for k in spec if k not in SPEC_KEYS and not k.startswith("_")):
        res["ignored_spec_keys"] = extra
    return rows, res


def modal_check(spec, base=""):
    """judge one manifest spec. Keys: geometry, maxh_mm, refine?, material | E_mpa + nu + rho_kg_m3, fixes? (none = free-free), masses?,
    modes? (6), min_hz? and/or avoid? [{hz: f | [lo, hi], margin: 0.2, why}], convergence_max? (0.05), allow_rigid_modes?, solver?."""
    spec = _modern(spec)
    runs, err, q = _solve_spec(spec, base)
    rows, res = _judge(spec, runs, err, q)
    return {"name": spec.get("name") or "natural frequencies", "pass": all(r["pass"] for r in rows), "rows": rows, "result": res}


def solid_modal(job, out, log, **opts):
    """Natural frequencies and mode shapes of a STEP/STL part with quadratic tets: lowest frequency, resonance bands to avoid, effective mass, rigid-body motions, mesh convergence; simulation only.

    job: {geometry, maxh_mm, refine?, material (materials.py name) or E_mpa + nu + rho_kg_m3, fixes?: [{select, dofs?, on?}] (none = free),
          masses?: [{select, mass_kg, at?, inertia_kg_mm2?}], modes?, min_hz?, avoid?: [{hz: f or [lo, hi], margin?, why?}],
          convergence_max?, allow_rigid_modes?}. The older names n_modes and min_first_hz still work. Selectors: see solid_fea."""
    job = _modern(job)
    runs, err, q = _solve_spec(job, job.get("_dir") or "", need_requirement=False)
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
    return {"outputs": {"summary": path, **files}, "checks": checks,
            "metrics": {"first_elastic_hz": hz[0], "elastic_hz": hz, "frequencies_hz": (res.get("rigid_body_hz") or []) + [f for f in hz if f is not None], "rigid_body_modes": res.get("rigid_body_modes"), "label": LABEL}}
