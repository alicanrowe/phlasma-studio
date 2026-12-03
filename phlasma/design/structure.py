"""Size a structure from the load backwards, before anything is simulated or drawn.

  tube_for_bending()   smallest round tube that carries a tip load at >= safety factor and under a deflection limit
  twist_open_vs_closed()  torsional stiffness of an open channel vs a closed box of the same plate: the Stinger yoke
                       twist was an open section; this puts the number on it before the part exists
  torque_margin()      torque needed vs torque available, house rule >= 2x
  topology()           2D SIMP topology optimisation (Bendsoe/Sigmund) on scikit-fem quads, linear systems by PyAMG,
                       optimality-criteria update, density filter; then a stress re-check of the thresholded part.
Units: mm, N, MPa, N*mm. Plane stress for topology (thickness t).
"""
import numpy as np

MATERIALS = {  # E MPa, yield MPa, density g/cc, nu   (typical handbook values; check the stock certificate)
    "6061-T6": dict(E=68900.0, yield_=276.0, rho=2.70, nu=0.33),
    "304": dict(E=193000.0, yield_=215.0, rho=8.00, nu=0.29),
    "PETG": dict(E=2100.0, yield_=40.0, rho=1.27, nu=0.38),
    "PA12-CF": dict(E=6000.0, yield_=55.0, rho=1.15, nu=0.38),
}


def tube_for_bending(load_N, length_mm, material="6061-T6", sf=2.0, defl_limit_mm=1.0, wall_mm=2.0):
    m = MATERIALS[material]
    best = None
    for od in np.arange(10.0, 120.0, 0.5):
        di = od - 2 * wall_mm
        if di <= 0:
            continue
        I = np.pi / 64 * (od ** 4 - di ** 4)
        sigma = load_N * length_mm * (od / 2) / I
        defl = load_N * length_mm ** 3 / (3 * m["E"] * I)
        mass = np.pi / 4 * (od ** 2 - di ** 2) * length_mm * m["rho"] * 1e-3
        if m["yield_"] / sigma >= sf and defl <= defl_limit_mm:
            best = dict(od_mm=float(od), wall_mm=wall_mm, stress_MPa=float(sigma), sf=float(m["yield_"] / sigma),
                        defl_mm=float(defl), mass_g=float(mass))
            break
    return best


def twist_open_vs_closed(torque_Nmm, length_mm, width_mm, depth_mm, t_mm, material="6061-T6"):
    """Open channel (3 plates, width x depth) vs the same section closed into a box (4 plates)."""
    m = MATERIALS[material]
    G = m["E"] / (2 * (1 + m["nu"]))
    J_open = (2 * depth_mm + width_mm) * t_mm ** 3 / 3.0
    A = (width_mm - t_mm) * (depth_mm - t_mm)
    perim_over_t = 2 * ((width_mm - t_mm) + (depth_mm - t_mm)) / t_mm
    J_closed = 4 * A ** 2 / perim_over_t
    tw = lambda J: float(np.degrees(torque_Nmm * length_mm / (G * J)))
    return dict(open_deg=tw(J_open), closed_deg=tw(J_closed), ratio=float(J_closed / J_open),
                open_shear_MPa=float(torque_Nmm * t_mm / J_open), closed_shear_MPa=float(torque_Nmm / (2 * A * t_mm)))


def torque_margin(torque_needed_Nm, torque_available_Nm, min_margin=2.0):
    r = torque_available_Nm / max(torque_needed_Nm, 1e-12)
    return dict(margin=float(r), ok=bool(r >= min_margin))


# ------------------------------------------------------------------------------------------------------------------
def topology(nx=90, ny=45, volfrac=0.4, load=(1.0, 0.0, -1.0), fixed="left", t_mm=6.0, size_mm=(180.0, 90.0),
             material="6061-T6", penal=3.0, rmin=1.5, iters=80, hole=None, log=None):
    """Cantilever-style design space size_mm = (W, H), nx x ny square elements. load = (x_frac, y_frac, Fy_N*...) is
    (x position as fraction of W, y fraction of H, force in N applied in -y if negative). hole = (cx, cy, r) in mm kept
    empty. Returns density field, compliance history and the thresholded part's stress check."""
    import scipy.sparse as sp
    import skfem as fem
    import pyamg
    W, H = size_mm
    m = MATERIALS[material]
    mesh = fem.MeshQuad.init_tensor(np.linspace(0, W, nx + 1), np.linspace(0, H, ny + 1))
    basis = fem.Basis(mesh, fem.ElementVector(fem.ElementQuad1()))
    lam = m["E"] * m["nu"] / (1 - m["nu"] ** 2); mu = m["E"] / (2 * (1 + m["nu"]))

    @fem.BilinearForm
    def stiff(u, v, w):
        def eps(f):
            return 0.5 * (f.grad + f.grad.transpose(1, 0, 2, 3)) if f.grad.ndim == 4 else f.grad
        eu, ev = eps(u), eps(v)
        tr = lambda e: e[0, 0] + e[1, 1]
        s = lam * tr(eu) * tr(ev) + 2 * mu * (eu[0, 0] * ev[0, 0] + eu[1, 1] * ev[1, 1] + 2 * eu[0, 1] * ev[0, 1])
        return w["x"] * s * t_mm

    ne = mesh.t.shape[1]
    c0 = mesh.p[:, mesh.t]
    assert np.allclose(c0[0, 0], c0[0, 1]) and np.allclose(c0[1, 0], c0[1, 3]), 'unexpected quad node order'
    nq = basis.X.shape[1] if basis.X.ndim == 2 else len(basis.W)
    cx = mesh.p[:, mesh.t].mean(axis=1)                   # (2, ne) element centres
    free_dens = np.ones(ne)
    if hole:
        free_dens[np.hypot(cx[0] - hole[0], cx[1] - hole[1]) < hole[2]] = 1e-3
    xp = np.full(ne, volfrac)
    xp[free_dens < 1] = 1e-3
    # element stiffness of a unit-density element (all elements identical): assemble one-element mesh
    K1 = _unit_ke(W / nx, H / ny, lam, mu, t_mm)
    edofs = basis.element_dofs                            # (8, ne)
    iK = np.repeat(edofs, 8, axis=0).T.reshape(-1); jK = np.tile(edofs, (8, 1)).T.reshape(-1)
    # fixed dofs and load
    nodes_x = mesh.p[0]
    fixed_nodes = np.nonzero(nodes_x < 1e-9)[0] if fixed == "left" else np.nonzero(mesh.p[1] < 1e-9)[0]
    fdofs = basis.nodal_dofs[:, fixed_nodes].ravel()
    lx, ly, Fy = load[0] * W, load[1] * H, load[2]
    ln = int(np.argmin((mesh.p[0] - lx) ** 2 + (mesh.p[1] - ly) ** 2))
    f = np.zeros(basis.N); f[basis.nodal_dofs[1, ln]] = Fy
    free = np.setdiff1d(np.arange(basis.N), fdofs)
    # filter
    ex = np.arange(nx) + 0.5; ey = np.arange(ny) + 0.5
    # element order of MeshQuad.init_tensor differs from (i,j) grid order: use centres
    ci = np.floor(cx[0] / (W / nx)).astype(int); cj = np.floor(cx[1] / (H / ny)).astype(int)
    R = int(np.ceil(rmin))
    fi, fj, fv = [], [], []
    order = np.full((nx, ny), -1); order[ci, cj] = np.arange(ne)
    for dx in range(-R, R + 1):
        for dy in range(-R, R + 1):
            w = max(0.0, rmin - np.hypot(dx, dy))
            if w <= 0:
                continue
            a, b = ci + dx, cj + dy
            ok = (a >= 0) & (a < nx) & (b >= 0) & (b < ny)
            fi.append(np.nonzero(ok)[0]); fj.append(order[a[ok], b[ok]]); fv.append(np.full(ok.sum(), w))
    Hf = sp.csr_matrix((np.concatenate(fv), (np.concatenate(fi), np.concatenate(fj))), shape=(ne, ne))
    Hs = np.asarray(Hf.sum(1)).ravel()
    Emin = 1e-9
    hist = []

    def solve(x):
        Ee = Emin + x ** penal * (1 - Emin)
        vals = (Ee[None, :, None] * K1.reshape(8 * 8, 1, 1).transpose(1, 2, 0)[0]).reshape(-1) if False else np.outer(K1.reshape(-1), Ee).T.reshape(-1)
        K = sp.csr_matrix((vals, (iK, jK)), shape=(basis.N, basis.N))
        Kf = K[free][:, free].tocsr()
        ml = pyamg.smoothed_aggregation_solver(Kf, max_coarse=50)
        u = np.zeros(basis.N)
        u[free] = ml.solve(f[free], tol=1e-10, maxiter=200, accel="cg")
        return u

    x = xp.copy()
    for it in range(iters):
        u = solve(x)
        ue = u[edofs].T
        ce = np.einsum("ei,ij,ej->e", ue, K1, ue)
        comp = float(((1e-9 + x ** penal) * ce).sum())
        dc = -penal * x ** (penal - 1) * ce
        dcf = np.asarray(Hf @ (x * dc)).ravel() / np.maximum(x, 1e-3) / Hs
        lo, hi = 0.0, 1e9
        while (hi - lo) / (hi + lo) > 1e-4:
            mid = 0.5 * (hi + lo)
            xn = np.clip(x * np.sqrt(np.maximum(-dcf, 1e-30) / mid), np.maximum(0.0, x - 0.2), np.minimum(1.0, x + 0.2))
            xn[free_dens < 1] = 1e-3
            xph = np.asarray(Hf @ xn).ravel() / Hs
            if xph.sum() > volfrac * ne:
                lo = mid
            else:
                hi = mid
        change = float(np.abs(xn - x).max())
        x = xn
        hist.append(comp)
        if log and it % 10 == 0:
            log(f"it {it} compliance {comp:.4g} change {change:.3f}")
        if change < 0.01 and it > 30:
            break
    xphys = np.asarray(Hf @ x).ravel() / Hs
    # ---- forward check of the thresholded, solid part
    solid = (xphys > 0.5).astype(float); solid[free_dens < 1] = 0.0
    Ee = 1e-6 + solid
    vals = np.outer(K1.reshape(-1), Ee).T.reshape(-1)
    K = sp.csr_matrix((vals, (iK, jK)), shape=(basis.N, basis.N))
    Kf = K[free][:, free].tocsr()
    ml = pyamg.smoothed_aggregation_solver(Kf, max_coarse=50)
    u = np.zeros(basis.N); u[free] = ml.solve(f[free], tol=1e-10, maxiter=300, accel="cg")
    vm = _von_mises(u[edofs].T, W / nx, H / ny, m)
    vm_solid = vm[solid > 0]
    # baseline: the same load on a full block of the same mass (thickness scaled to the volume fraction)
    ub = np.zeros(basis.N)
    Kb = sp.csr_matrix((np.outer(K1.reshape(-1), np.full(ne, volfrac)).T.reshape(-1), (iK, jK)), shape=(basis.N, basis.N))
    ub[free] = pyamg.smoothed_aggregation_solver(Kb[free][:, free].tocsr(), max_coarse=50).solve(f[free], tol=1e-10, maxiter=300, accel="cg")
    comp_block = float(f @ ub); comp_opt = float(f @ u)
    vmb = _von_mises(ub[edofs].T, W / nx, H / ny, m) / volfrac   # thinner plate => proportionally higher stress
    cell = np.zeros((nx, ny)); cell[ci, cj] = xphys
    sed = np.zeros((nx, ny)); sed[ci, cj] = np.einsum("ei,ij,ej->e", u[edofs].T, K1, u[edofs].T) * (solid > 0)
    vmg = np.zeros((nx, ny)); vmg[ci, cj] = vm * (solid > 0)
    vmbg = np.zeros((nx, ny)); vmbg[ci, cj] = vmb
    mass_g = float(solid.sum() * (W / nx) * (H / ny) * t_mm * m["rho"] * 1e-3)
    return dict(density=cell, solid=(cell > 0.5), vm=vmg, vm_block=vmbg, history=hist,
                compliance_opt=comp_opt, compliance_block=comp_block, stiffness_gain=comp_block / comp_opt,
                vm_p95_MPa=float(np.percentile(vm_solid, 95)), vm_max_MPa=float(vm_solid.max()),
                yield_MPa=m["yield_"], sf_p95=float(m["yield_"] / np.percentile(vm_solid, 95)),
                mass_g=mass_g, size_mm=(W, H), shape=(nx, ny), iterations=len(hist))


def _unit_ke(dx, dy, lam, mu, t):
    """4-node bilinear plane-stress element stiffness for a dx x dy rectangle (2x2 Gauss). Node order is skfem's
    MeshQuad.init_tensor order (0,0),(0,1),(1,1),(1,0); dof order x0 y0 x1 y1 ..."""
    g = 1 / np.sqrt(3)
    D = np.array([[lam + 2 * mu, lam, 0], [lam, lam + 2 * mu, 0], [0, 0, mu]])
    K = np.zeros((8, 8))
    for xi in (-g, g):
        for eta in (-g, g):
            dN = 0.25 * np.array([[-(1 - eta), -(1 + eta), (1 + eta), (1 - eta)], [-(1 - xi), (1 - xi), (1 + xi), -(1 + xi)]])
            dN[0] *= 2 / dx; dN[1] *= 2 / dy
            B = np.zeros((3, 8))
            B[0, 0::2] = dN[0]; B[1, 1::2] = dN[1]; B[2, 0::2] = dN[1]; B[2, 1::2] = dN[0]
            K += B.T @ D @ B * (dx * dy / 4) * t
    return K


def _von_mises(ue, dx, dy, m):
    lam = m["E"] * m["nu"] / (1 - m["nu"] ** 2); mu = m["E"] / (2 * (1 + m["nu"]))
    D = np.array([[lam + 2 * mu, lam, 0], [lam, lam + 2 * mu, 0], [0, 0, mu]])
    dN = 0.25 * np.array([[-1, -1, 1, 1], [-1, 1, 1, -1]], float); dN[0] *= 2 / dx; dN[1] *= 2 / dy
    B = np.zeros((3, 8)); B[0, 0::2] = dN[0]; B[1, 1::2] = dN[1]; B[2, 0::2] = dN[1]; B[2, 1::2] = dN[0]
    s = (ue @ (D @ B).T)
    return np.sqrt(s[:, 0] ** 2 - s[:, 0] * s[:, 1] + s[:, 1] ** 2 + 3 * s[:, 2] ** 2)
