"""Natural frequencies + mode shapes (modal) and linear buckling load factors of a 3D solid part: simulation only, nothing built.

Reuses phlasma.cad.solid_fea: the same Netgen mesh, 10-node quadratic tetrahedra (scikit-fem P2), selectors, fixes, loads and
materials. Units mm, N, MPa, so density goes in tonne/mm^3 (kg/m^3 x 1e-12) and eigenvalues come out in (rad/s)^2.

Modal: K phi = w^2 M phi with the consistent P2 mass matrix (rho u.v integrated exactly, quadrature order 4). Solved with ARPACK
Lanczos in shift-invert mode (scipy.sparse.linalg.eigsh, sigma = a small negative shift so a part with no fixes, whose K is
singular, still factorises and its six rigid-body modes come out near 0 Hz). Above EIGEN_AMG_DOFS the shift-invert solves go to
pyamg smoothed aggregation + CG (the same rigid-body near-null space as the static solve) with a direct fallback when it stalls.
LOBPCG + AMG was tried (17 Dec 2026, scipy 1.18) and rejected: on the coarse NAFEMS FV52 plate it hit an ill-conditioned Gram
matrix and returned wrong frequencies after 45 s, where shift-invert Lanczos takes 0.3 s.

Buckling: a static solve under the given loads gives the prestress sigma0; the geometric (initial-stress) stiffness is
Kg = integral of sigma0_ij du_k/dx_i dv_k/dx_j. The critical load factors solve (K + lambda Kg) phi = 0; they are found as the
largest mu of -Kg phi = mu K phi (lambda = 1 / mu, eigsh with K as the inner-product matrix and its LU as M^-1), which keeps
only the positive (the loads as given) factors. The buckling load is lambda x the applied load. Linear (eigen) buckling: no
imperfections, no plasticity, no follower loads; real parts buckle below it (knock-down factors are the designer's job).

Method choices, recorded 17 Dec 2026: shift-invert Lanczos is what the scipy docs recommend for interior/smallest eigenvalues of
a generalised problem (docs.scipy.org/doc/scipy/reference/generated/scipy.sparse.linalg.eigsh.html, scipy 1.18 here). The geometric stiffness form is the standard one (Bathe, Finite Element
Procedures, 2nd ed. 2014, sec. 6.3 / Cook et al., Concepts and Applications of FEA, 4th ed., ch. 18)."""
import json
import math
import os

import numpy as np
from scipy.sparse.linalg import LinearOperator, eigsh, splu

from . import solid_fea as SF

LABEL = SF.LABEL
EIGEN_AMG_DOFS = SF.DIRECT_MAX_DOFS  # above this the shift-invert solves use pyamg instead of SuperLU (same switch as the static solve)
AMG_TOL = 1e-10                      # MY CHOICE: inner solves tight enough that Lanczos sees an exact inverse
AMG_MAXITER = 300                    # MY CHOICE
RIGID_HZ = 1e-3             # MY CHOICE: |f| below this x the first elastic frequency counts as a rigid-body mode


class _Stalled(Exception):
    pass


def _rho_t_mm3(material=None, rho=None):
    """density in tonne/mm^3 from kg/m^3 (job value or materials.py)."""
    src = None
    if rho is None and material:
        from .materials import MATERIALS
        rho = MATERIALS[material].get("rho")
        src = f"rho {rho} kg/m3 from materials.py {material}"
    if rho is None:
        raise ValueError("solid_fea_eigen: modal needs a density: rho_kg_m3 or a material with rho")
    return float(rho) * 1e-12, src or f"rho {float(rho)} kg/m3 given"


def build_model(geometry=None, maxh=None, fixes=(), mesh=None, grading=0.3):
    if mesh is None:
        mesh = SF.mesh_geometry(geometry, maxh, grading=grading)
    M = SF.Model(mesh["points"], mesh["tets"], mesh.get("faces"), mesh.get("face_ids"))
    for fx in fixes:
        fx = dict(fx)
        M.fix(fx.pop("select"), **fx)
    return M


def stiffness(M, E, nu):
    from skfem.models.elasticity import lame_parameters, linear_elasticity
    lam, mu = lame_parameters(float(E), float(nu))
    M.E, M.nu, M.lam, M.mu = float(E), float(nu), lam, mu
    return linear_elasticity(lam, mu).assemble(M.basis).tocsr()


def mass(M, rho):
    """consistent mass matrix (P2 x P2 integrated exactly with order 4 quadrature), rho in t/mm^3."""
    from skfem import Basis, BilinearForm
    b = Basis(M.mesh, M.elem, intorder=4)

    @BilinearForm
    def m(u, v, w):
        return rho * (u[0] * v[0] + u[1] * v[1] + u[2] * v[2])
    return m.assemble(b).tocsr()


def geometric_stiffness(M, u):
    """initial-stress stiffness Kg from the displacement u of a static solve (M.lam, M.mu set)."""
    from skfem import Basis, BilinearForm
    b = Basis(M.mesh, M.elem, intorder=4)
    G = b.interpolate(u).grad
    G = np.asarray(G)
    eps = 0.5 * (G + np.transpose(G, (1, 0, 2, 3)))
    tr = eps[0, 0] + eps[1, 1] + eps[2, 2]
    S = 2 * M.mu * eps
    for i in range(3):
        S[i, i] += M.lam * tr

    @BilinearForm
    def kg(du, v, w):
        gu, gv = du.grad, v.grad
        out = 0.0
        for i in range(3):
            for j in range(3):
                out = out + S[i, j] * (gu[0, i] * gv[0, j] + gu[1, i] * gv[1, j] + gu[2, i] * gv[2, j])
        return out
    return kg.assemble(b).tocsr()


def _free(M):
    D = np.array(sorted(M.fixed), dtype=np.int64)
    return np.setdiff1d(np.arange(M.basis.N), D), D


def _rbm(M, I):
    X = M.basis.doflocs[:, I]
    comp = I % 3
    B = np.zeros((len(I), 6))
    for c in range(3):
        B[comp == c, c] = 1.0
    for k, (a, b) in enumerate(((1, 2), (2, 0), (0, 1))):
        B[comp == a, 3 + k] = -X[b, comp == a]
        B[comp == b, 3 + k] = X[a, comp == b]
    return B


def modal(M, E, nu, rho, n_modes=6, solver="auto", shift_hz=None):
    """natural frequencies (Hz) and mass-normalised mode shapes (full dof vectors, columns)."""
    K = stiffness(M, E, nu)
    Mm = mass(M, rho)
    I, D = _free(M)
    Kc, Mc = K[I][:, I].tocsc(), Mm[I][:, I].tocsc()
    n = Kc.shape[0]
    k = int(n_modes) + (0 if len(D) else 6)
    if shift_hz is None:
        # small negative shift: K - sigma M is positive definite even when K is singular (a free part)
        sigma = -1e-6 * float(np.median(Kc.diagonal() / Mc.diagonal()))
    else:
        sigma = (2 * math.pi * float(shift_hz)) ** 2
    A = (Kc - sigma * Mc).tocsr()
    use_amg = solver == "amg" or (solver == "auto" and n > EIGEN_AMG_DOFS)
    stalled = False
    if use_amg:
        # the shift-invert solves go to smoothed-aggregation AMG + CG (rigid-body near-null space), solved tightly so
        # Lanczos stays exact; a stalled solve falls back to the direct factorisation
        import pyamg
        ml = pyamg.smoothed_aggregation_solver(A, B=_rbm(M, I), max_coarse=2000, coarse_solver="splu")
        stats = {"solves": 0, "max_iterations": 0}

        def solve(b):
            res = []
            x = ml.solve(b, tol=AMG_TOL, accel="cg", maxiter=AMG_MAXITER, residuals=res)
            if res and res[-1] > 10 * AMG_TOL * res[0]:
                raise _Stalled()
            stats["solves"] += 1
            stats["max_iterations"] = max(stats["max_iterations"], len(res))
            return x
        try:
            lam, V = eigsh(Kc, k=k, M=Mc, sigma=sigma, which="LM", OPinv=LinearOperator(A.shape, matvec=solve, dtype=float), v0=np.ones(n))
            M.eigen_solver = {"kind": "ARPACK shift-invert Lanczos (scipy eigsh), inner solves pyamg SA + CG", "sigma_rad2_s2": sigma, **stats}
        except _Stalled:
            use_amg, stalled = False, True
    if not use_amg:
        lu = splu(A.tocsc())
        lam, V = eigsh(Kc, k=k, M=Mc, sigma=sigma, which="LM", OPinv=LinearOperator(A.shape, matvec=lu.solve, dtype=float), v0=np.ones(n))
        M.eigen_solver = {"kind": "ARPACK shift-invert Lanczos (scipy eigsh) on SuperLU" + (" (pyamg stalled)" if stalled else ""),
                          "sigma_rad2_s2": sigma}
    o = np.argsort(lam)
    lam, V = lam[o], V[:, o]
    phi = np.zeros((M.basis.N, len(lam)))
    phi[I] = V
    freqs = np.sign(lam) * np.sqrt(np.abs(lam)) / (2 * math.pi)
    M.K, M.Mmass, M.D = K, Mm, D
    return freqs, phi


def mode_participation(M, phi):
    """effective modal mass fraction in x, y, z for each mode (translational participation, mass-normalised modes)."""
    Mm = M.Mmass
    tot = float(np.ones(M.basis.N // 3) @ (Mm[0::3][:, 0::3] @ np.ones(M.basis.N // 3)))
    out = []
    for j in range(phi.shape[1]):
        p = phi[:, j]
        mn = float(p @ (Mm @ p))
        row = []
        for c in range(3):
            r = np.zeros(M.basis.N)
            r[c::3] = 1.0
            g = float(p @ (Mm @ r))
            row.append(g * g / mn / tot)
        out.append(row)
    return np.array(out)


def buckling(M, E, nu, n_modes=4):
    """load factors of smallest magnitude, sorted by value, and their buckling mode shapes. M must have fixes and loads set.
    A positive factor buckles under the loads as given; a negative one only with every load reversed."""
    M.solve(E, nu, solver="direct")
    Kg = geometric_stiffness(M, M.u)
    I, _ = _free(M)
    Kc, Gc = M.K[I][:, I].tocsc(), Kg[I][:, I].tocsc()
    lu = splu(Kc)
    Kinv = LinearOperator(Kc.shape, matvec=lu.solve, dtype=float)
    # -Kg phi = mu K phi, largest |mu| <-> smallest |lambda| = 1/|mu| (Kc positive definite, so this is a plain Lanczos run in
    # the K inner product); "LM" rather than "LA" so a part with no compression (no positive mu) still converges
    mu, V = eigsh(-Gc, k=int(n_modes), M=Kc, Minv=Kinv, which="LM", v0=np.ones(Kc.shape[0]))
    lam = 1.0 / mu
    pos, neg = np.nonzero(lam > 0)[0], np.nonzero(lam <= 0)[0]
    o = np.concatenate([pos[np.argsort(lam[pos])], neg[np.argsort(-lam[neg])]])  # positive smallest first, then negative nearest 0
    lam, V = lam[o], V[:, o]
    phi = np.zeros((M.basis.N, len(lam)))
    phi[I] = V
    M.eigen_solver = {"kind": "ARPACK Lanczos (scipy eigsh) on -Kg x = mu K x, K inverse by SuperLU"}
    return lam, phi


def _write_modes(M, out, name, values, phi, key):
    os.makedirs(out, exist_ok=True)
    nv = M.mesh.nvertices
    U = np.stack([phi[:, j].reshape(-1, 3)[:nv] for j in range(phi.shape[1])])
    files = {}
    npz = os.path.join(out, name + ".npz")
    np.savez_compressed(npz, points=M.mesh.p.T, tets=M.mesh.t.T, modes=U, **{key: np.asarray(values)})
    files["modes_npz"] = npz
    try:
        import meshio
        vtu = os.path.join(out, name + ".vtu")
        meshio.write_points_cells(vtu, M.mesh.p.T, [("tetra", M.mesh.t.T)], point_data={f"mode_{j + 1}": U[j] for j in range(len(U))})
        files["modes_vtu"] = vtu
    except ImportError:
        pass
    return files


def _job_common(job, verb):
    from phlasma.core.jobs import BadJob
    for k in ("geometry", "maxh_mm"):
        if k not in job:
            raise BadJob(f"{verb}: job needs {k!r}")
    geo = job["geometry"]
    if not os.path.isabs(geo) and job.get("_dir"):
        geo = os.path.join(job["_dir"], geo)
    return geo


def solid_modal(job, out, log, **opts):
    """natural frequencies and mode shapes of a STEP/STL part (P2 tets, consistent mass, shift-invert Lanczos); simulation only.

    job: {geometry, maxh_mm, material (materials.py name, gives E, rho) or E_mpa + nu + rho_kg_m3, fixes: [{select, dofs?, on?}]
          (none = free-free: six ~0 Hz rigid-body modes come first), n_modes (default 6), refine: optional second maxh,
          min_first_hz: optional pass bar on the first elastic frequency}. Selectors as solid_fea."""
    from phlasma.core.jobs import BadJob
    geo = _job_common(job, "solid_modal")
    n = int(job.get("n_modes", 6))

    def one(h):
        M = build_model(geo, h, job.get("fixes", ()))
        E, nu, _, src = SF.material_props(job.get("material"), job.get("E_mpa"), job.get("nu"), None)
        rho, rsrc = _rho_t_mm3(job.get("material"), job.get("rho_kg_m3"))
        f, phi = modal(M, E, nu, rho, n_modes=n)
        return M, f, phi, src + [rsrc]
    try:
        M, f, phi, src = one(float(job["maxh_mm"]))
    except (ValueError, KeyError) as e:
        raise BadJob(f"solid_modal: {e}")
    os.makedirs(out, exist_ok=True)
    el = f[np.abs(f) > RIGID_HZ * max(abs(f[-1]), 1e-30)]
    pf = mode_participation(M, phi)
    s = {"label": LABEL, "study": "modal", "nodes": int(M.mesh.nvertices), "tets": int(M.mesh.nelements), "dofs": int(M.basis.N),
         "element": "10-node tetrahedron (P2), consistent mass", "solver": M.eigen_solver, "material_source": src,
         "frequencies_hz": f.tolist(), "rigid_body_modes": int(len(f) - len(el)), "first_elastic_hz": float(el[0]) if len(el) else None,
         "effective_mass_fraction_xyz": pf.tolist(), "maxh_mm": float(job["maxh_mm"])}
    log("solid_modal_solved", dofs=s["dofs"], first_hz=s["first_elastic_hz"])
    if job.get("refine"):
        _, f2, _, _ = one(float(job["refine"]))
        s["convergence"] = {"maxh_mm": [float(job["maxh_mm"]), float(job["refine"])], "frequencies_hz": [f.tolist(), f2.tolist()],
                            "max_change": float(np.max(np.abs(f2[-len(el):] / el - 1))) if len(el) else None}
    files = _write_modes(M, out, "solid_modal", f, phi, "frequencies_hz")
    path = os.path.join(out, "solid_modal.json")
    with open(path, "w") as fh:
        json.dump(s, fh, indent=1, default=float)
    checks = {}
    if job.get("min_first_hz") and s["first_elastic_hz"] is not None:
        checks["first_frequency"] = {"pass": s["first_elastic_hz"] >= float(job["min_first_hz"]), "value": s["first_elastic_hz"], "min": float(job["min_first_hz"])}
    return {"outputs": {"summary": path, **files}, "checks": checks,
            "metrics": {"first_elastic_hz": s["first_elastic_hz"], "frequencies_hz": s["frequencies_hz"], "label": LABEL}}


def solid_buckling(job, out, log, **opts):
    """linear (eigen) buckling load factors and mode shapes of a STEP/STL part under its loads (P2 tets, geometric stiffness); simulation only.

    job: {geometry, maxh_mm, material or E_mpa + nu, fixes, loads (as solid_fea), n_modes (default 4), refine: optional second maxh,
          min_load_factor: optional pass bar on the first factor}. Buckling load = factor x applied load; no imperfections."""
    from phlasma.core.jobs import BadJob
    geo = _job_common(job, "solid_buckling")
    if "loads" not in job or "fixes" not in job:
        raise BadJob("solid_buckling: job needs 'fixes' and 'loads'")
    n = int(job.get("n_modes", 4))

    def one(h):
        M = build_model(geo, h, job["fixes"])
        for ld in job["loads"]:
            ld = dict(ld)
            M.load(ld.pop("select"), **ld)
        E, nu, _, src = SF.material_props(job.get("material"), job.get("E_mpa"), job.get("nu"), None)
        lam, phi = buckling(M, E, nu, n_modes=n)
        return M, lam, phi, src
    try:
        M, lam, phi, src = one(float(job["maxh_mm"]))
    except (ValueError, KeyError) as e:
        raise BadJob(f"solid_buckling: {e}")
    os.makedirs(out, exist_ok=True)
    s = {"label": LABEL, "study": "buckling", "nodes": int(M.mesh.nvertices), "tets": int(M.mesh.nelements), "dofs": int(M.basis.N),
         "element": "10-node tetrahedron (P2), geometric stiffness from the static prestress", "solver": M.eigen_solver,
         "material_source": src, "load_factors": lam.tolist(), "first_load_factor": float(lam[0]) if lam[0] > 0 else None, "loads": M.loads,
         "maxh_mm": float(job["maxh_mm"]), "note": "linear eigen buckling: no imperfections or plasticity; real parts buckle lower. A negative factor means buckling only with the loads reversed"}
    log("solid_buckling_solved", dofs=s["dofs"], first_factor=s["first_load_factor"])
    if job.get("refine"):
        _, lam2, _, _ = one(float(job["refine"]))
        s["convergence"] = {"maxh_mm": [float(job["maxh_mm"]), float(job["refine"])], "load_factors": [lam.tolist(), lam2.tolist()],
                            "first_change": float(abs(lam2[0] / lam[0] - 1))}
    files = _write_modes(M, out, "solid_buckling", lam, phi, "load_factors")
    path = os.path.join(out, "solid_buckling.json")
    with open(path, "w") as fh:
        json.dump(s, fh, indent=1, default=float)
    checks = {}
    if job.get("min_load_factor"):
        v = s["first_load_factor"]
        checks["load_factor"] = {"pass": v is None or v >= float(job["min_load_factor"]), "value": v, "min": float(job["min_load_factor"])}
    return {"outputs": {"summary": path, **files}, "checks": checks,
            "metrics": {"first_load_factor": s["first_load_factor"], "load_factors": s["load_factors"], "label": LABEL}}
