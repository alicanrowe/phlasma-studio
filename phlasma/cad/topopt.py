"""Verb `topopt`: density-based minimum-compliance topology optimisation on a regular grid (2D plane-stress quads, 3D trilinear hexes).
Simulation only, nothing built.

Method (each piece reimplemented from the paper named, no code copied):
- SIMP stiffness E = Emin + xp^p (E0 - Emin) on the physical field xp (Andreassen et al. 2011, "88 lines", doi:10.1007/s00158-010-0594-7).
- Density filter xt = H x / Hs (Bruns & Tortorelli 2001; Bourdin 2001), filter edge either truncated ("dirichlet", the top88 kernel) or mirrored
  ("neumann", top99neo's 'symmetric' option; Ferrari & Sigmund 2020, doi:10.1007/s00158-020-02629-w).
- Smoothed Heaviside projection xp = (tanh(b eta) + tanh(b (xt - eta))) / (tanh(b eta) + tanh(b (1 - eta))) (Wang, Lazarov & Sigmund 2011), with eta either fixed
  or the volume-preserving eta* found by Newton so that mean(xp) = mean(xt) (Xu et al. 2010; used by top99neo). Unlike top99neo's listing, the gradient here
  includes the implicit d(eta*)/dx term, so it is exact (checked against finite differences in tests/test_topopt.py).
- Continuation on beta (doubling) with a stated schedule.
- Updates: optimality criteria (OC, bisection on the true physical volume) or MMA (Svanberg 1987 doi:10.1002/nme.1620240207; asymptote and p/q rules from
  Svanberg 2007 "MMA and GCMMA - two methods for nonlinear optimization"), MMA subproblem solved through its dual.
- Solvers: sparse direct (SuperLU) for 2D and small 3D; conjugate gradients preconditioned by pyamg smoothed aggregation with rigid-body modes for 3D.
- optimize_neo: the published top99neo / top3D125 OC loop (Ferrari & Sigmund 2020), reimplemented to reproduce its numbers, with the
  arXiv v1 / v2 / DTU-download listing differences selectable.
- Several load cases (weighted sum of compliances), passive solid and void elements, a legacy top88 sensitivity filter (only for reproducing top88).
Outputs: density.npz, a thresholded outline (2D: shapely polygon -> DXF + SVG) or surface (3D: marching tetrahedra -> STL), topopt.json.
Units: lengths in elements unless job["element_size_mm"] is given (outputs scale by it); E0 = 1 and loads are unitless unless the job says otherwise.
"""
import json
import math
import os
import time

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

LABEL = "simulation only, nothing built"


# ---------------------------------------------------------------- element stiffness (2x2 / 2x2x2 Gauss, exact for these elements on a unit cell)

def ke_quad(nu=0.3):
    """8x8 stiffness of a unit-square bilinear plane-stress quad, E = 1, thickness 1. Nodes (0,0),(1,0),(1,1),(0,1); DOFs ux,uy per node."""
    D = np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]]) / (1 - nu ** 2)
    xi_n = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]], float)
    g = 1 / math.sqrt(3)
    K = np.zeros((8, 8))
    for a in (-g, g):
        for b in (-g, g):
            dN = np.array([xi_n[:, 0] * (1 + b * xi_n[:, 1]), xi_n[:, 1] * (1 + a * xi_n[:, 0])]) / 4 * 2  # d/dx = 2 d/dxi on a unit cell
            B = np.zeros((3, 8))
            B[0, 0::2] = dN[0]
            B[1, 1::2] = dN[1]
            B[2, 0::2] = dN[1]
            B[2, 1::2] = dN[0]
            K += B.T @ D @ B * 0.25  # det J = 1/4, weight 1
    return K


def ke_hex(nu=0.3):
    """24x24 stiffness of a unit-cube trilinear hex, E = 1. Nodes: bottom face (z=0) counter-clockwise from the origin, then the top face."""
    lam, mu = nu / ((1 + nu) * (1 - 2 * nu)), 1 / (2 * (1 + nu))
    D = np.zeros((6, 6))
    D[:3, :3] = lam
    D[np.arange(3), np.arange(3)] += 2 * mu
    D[np.arange(3, 6), np.arange(3, 6)] = mu
    xn = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1], [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], float)
    g = 1 / math.sqrt(3)
    K = np.zeros((24, 24))
    for a in (-g, g):
        for b in (-g, g):
            for c in (-g, g):
                p = np.array([a, b, c])
                dN = np.empty((3, 8))
                for d in range(3):
                    o = [e for e in range(3) if e != d]
                    dN[d] = xn[:, d] * (1 + p[o[0]] * xn[:, o[0]]) * (1 + p[o[1]] * xn[:, o[1]]) / 8 * 2
                B = np.zeros((6, 24))
                for d in range(3):
                    B[d, d::3] = dN[d]
                B[3, 0::3], B[3, 1::3] = dN[1], dN[0]
                B[4, 1::3], B[4, 2::3] = dN[2], dN[1]
                B[5, 0::3], B[5, 2::3] = dN[2], dN[0]
                K += B.T @ D @ B * 0.125
    return K


# ---------------------------------------------------------------- grid

class Grid:
    """Regular grid of unit elements. Element (i, j[, k]) has index i + nx*j + nx*ny*k (x fastest; field.reshape(shape, order='F') gives [i, j, k]).
    Node (i, j[, k]) has index i + (nx+1)*j + (nx+1)*(ny+1)*k; DOF d of node n is dim*n + d."""

    def __init__(self, shape):
        self.shape = tuple(int(s) for s in shape)
        self.dim = len(self.shape)
        if self.dim not in (2, 3) or min(self.shape) < 1:
            raise ValueError("shape must be [nx, ny] or [nx, ny, nz] of positive ints")
        self.nel = int(np.prod(self.shape))
        self.nshape = tuple(s + 1 for s in self.shape)
        self.nnode = int(np.prod(self.nshape))
        self.ndof = self.dim * self.nnode
        ijk = np.indices(self.shape).reshape(self.dim, -1, order="F")  # element coords, x fastest
        self.ecoord = ijk.T
        strides = np.cumprod((1,) + self.nshape[:-1])
        if self.dim == 2:
            corners = [(0, 0), (1, 0), (1, 1), (0, 1)]
        else:
            corners = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
        nodes = np.stack([((ijk.T + np.array(c)) * strides).sum(1) for c in corners], 1)
        self.enodes = nodes
        self.edof = (self.dim * nodes[:, :, None] + np.arange(self.dim)).reshape(self.nel, -1)
        self.ncoord = np.indices(self.nshape).reshape(self.dim, -1, order="F").T.astype(float)

    def nodes_where(self, at):
        """Nodes whose coordinates (in elements) match `at`: {"x": v} / {"y": [lo, hi]} ... per axis; a missing axis matches all."""
        m = np.ones(self.nnode, bool)
        for ax, v in at.items():
            d = "xyz".index(ax)
            c = self.ncoord[:, d]
            m &= (c >= v[0] - 1e-9) & (c <= v[1] + 1e-9) if isinstance(v, (list, tuple)) else np.abs(c - v) < 1e-9
        return np.nonzero(m)[0]

    def elements_in_box(self, lo, hi):
        c = self.ecoord + 0.5
        return np.all((c >= np.asarray(lo, float)) & (c <= np.asarray(hi, float)), axis=1)


def _interp1d(nc):
    """Linear interpolation from nc coarse nodes to 2(nc-1)+1 fine nodes."""
    nf = 2 * (nc - 1) + 1
    i = np.arange(nf)
    r = np.concatenate([i, i[i % 2 == 1]])
    c = np.concatenate([i // 2, i[i % 2 == 1] // 2 + 1])
    v = np.where(np.concatenate([i % 2 == 0, np.zeros((i % 2 == 1).sum(), bool)]), 1.0, 0.5)
    return sp.csr_matrix((v, (r, c)), shape=(nf, nc))


def nd_order(nshape, leaf=6):
    """Geometric nested dissection of a structured node grid (x-fastest numbering): split the longest axis at its middle plane, order both halves
    recursively, the separator plane last (George 1973, "Nested dissection of a regular finite element mesh", doi:10.1137/0710032)."""
    strides = np.cumprod((1,) + tuple(nshape[:-1]))
    out = []

    def block(lo, hi):
        ext = [b - a for a, b in zip(lo, hi)]
        idx = np.indices(ext).reshape(len(ext), -1, order="F").T + np.array(lo)
        out.append((idx * strides).sum(1))

    stack = [("r", list(map(int, [0] * len(nshape))), list(map(int, nshape)))]
    while stack:  # iterative post-order: halves first, then the separator
        kind, lo, hi = stack.pop()
        ext = [b - a for a, b in zip(lo, hi)]
        if kind == "s" or max(ext) <= leaf:
            block(lo, hi)
            continue
        d = int(np.argmax(ext))
        m = (lo[d] + hi[d]) // 2
        a_hi, b_lo, s_lo, s_hi = list(hi), list(lo), list(lo), list(hi)
        a_hi[d], b_lo[d], s_lo[d], s_hi[d] = m, m + 1, m, m + 1
        stack.append(("s", s_lo, s_hi))
        stack.append(("r", b_lo, hi))
        stack.append(("r", lo, a_hi))
    return np.concatenate(out)


def density_filter(grid, rmin, boundary="dirichlet"):
    """Sparse H (nel x nel) with weights max(0, rmin - dist) over centre distance; 'dirichlet' truncates at the edge (top88), 'neumann' mirrors the
    field across the edge (imfilter 'symmetric', top99neo 'N'). Returns (H, Hs) with Hs = row sums."""
    r = int(math.ceil(rmin)) - 1
    rng = range(-r, r + 1)
    offs = np.array(np.meshgrid(*([list(rng)] * grid.dim), indexing="ij")).reshape(grid.dim, -1).T
    rows, cols, vals = [], [], []
    e = np.arange(grid.nel)
    shape = np.array(grid.shape)
    strides = np.cumprod((1,) + grid.shape[:-1])
    for o in offs:
        w = rmin - math.sqrt(float((o ** 2).sum()))
        if w <= 0:
            continue
        nb = grid.ecoord + o
        if boundary == "neumann":
            nb = np.where(nb < 0, -nb - 1, nb)
            nb = np.where(nb >= shape, 2 * shape - nb - 1, nb)
            ok = np.ones(grid.nel, bool)
        else:
            ok = np.all((nb >= 0) & (nb < shape), axis=1)
        rows.append(e[ok])
        cols.append((nb[ok] * strides).sum(1))
        vals.append(np.full(int(ok.sum()), w))
    H = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(grid.nel, grid.nel))
    return H, np.asarray(H.sum(1)).ravel()


# ---------------------------------------------------------------- projection

def project(xt, eta, beta):
    tb = math.tanh(beta * eta)
    return (tb + np.tanh(beta * (xt - eta))) / (tb + math.tanh(beta * (1 - eta)))


def project_dx(xt, eta, beta):
    return beta * (1 - np.tanh(beta * (xt - eta)) ** 2) / (math.tanh(beta * eta) + math.tanh(beta * (1 - eta)))


def project_deta(xt, eta, beta):
    a, b = math.tanh(beta * eta), math.tanh(beta * (1 - eta))
    t = np.tanh(beta * (xt - eta))
    num, den = a + t, a + b
    dnum = beta * (1 - a * a) - beta * (1 - t * t)
    dden = beta * (1 - a * a) - beta * (1 - b * b)
    return (dnum * den - num * dden) / den ** 2


def eta_star(xt, beta, eta0=0.5, target=None, tol=1e-12):
    """Threshold eta with mean(project(xt, eta)) = target (default mean(xt)); mean(project) falls monotonically in eta, so Newton with a bisection
    safeguard on [0, 1] always converges."""
    target = float(np.mean(xt)) if target is None else target
    lo, hi, eta = 0.0, 1.0, float(eta0)
    for _ in range(100):
        f = float(np.mean(project(xt, eta, beta))) - target
        if abs(f) < tol:
            break
        if f > 0:
            lo = eta
        else:
            hi = eta
        d = float(np.mean(project_deta(xt, eta, beta)))
        nxt = eta - f / d if d < 0 else 0.5 * (lo + hi)
        eta = nxt if lo < nxt < hi else 0.5 * (lo + hi)
    return eta


# ---------------------------------------------------------------- MMA (Svanberg 1987 / 2007 notes), dual subproblem

class MMA:
    """Method of Moving Asymptotes for min f0(x) s.t. fi(x) <= 0, xmin <= x <= xmax, without the artificial y/z variables (the caller keeps the
    feasible set non-empty). Asymptotes: init 0.5, shrink 0.7 / grow 1.2 on oscillation / monotone steps, kept within [0.01, 10] x (xmax - xmin);
    move limit `move`; p/q coefficients with the 1.001 / 0.001 split and raa0 = 1e-5 of the 2007 notes. The convex separable subproblem is solved by
    maximising its concave dual over lambda >= 0 (bisection for one constraint, L-BFGS-B for several)."""

    def __init__(self, n, m, xmin=0.0, xmax=1.0, move=0.2, asyinit=0.5, asyincr=1.2, asydecr=0.7):
        self.n, self.m = n, m
        self.xmin = np.broadcast_to(np.asarray(xmin, float), (n,)).copy()
        self.xmax = np.broadcast_to(np.asarray(xmax, float), (n,)).copy()
        self.move, self.asyinit, self.asyincr, self.asydecr = move, asyinit, asyincr, asydecr
        self.it = 0
        self.xold1 = self.xold2 = None
        self.low = self.upp = None

    def update(self, x, f0, df0, fval, dfdx):
        """x (n,), f0 scalar, df0 (n,), fval (m,), dfdx (m, n). Returns the next x."""
        x = np.asarray(x, float)
        fval, dfdx = np.atleast_1d(np.asarray(fval, float)), np.atleast_2d(np.asarray(dfdx, float))
        self.it += 1
        span = self.xmax - self.xmin
        if self.it <= 2:
            low, upp = x - self.asyinit * span, x + self.asyinit * span
        else:
            s = (x - self.xold1) * (self.xold1 - self.xold2)
            gam = np.where(s > 0, self.asyincr, np.where(s < 0, self.asydecr, 1.0))
            low = x - gam * (self.xold1 - self.low)
            upp = x + gam * (self.upp - self.xold1)
            low = np.clip(low, x - 10 * span, x - 0.01 * span)
            upp = np.clip(upp, x + 0.01 * span, x + 10 * span)
        alpha = np.maximum.reduce([self.xmin, low + 0.1 * (x - low), x - self.move * span])
        beta = np.minimum.reduce([self.xmax, upp - 0.1 * (upp - x), x + self.move * span])
        ux2, xl2 = (upp - x) ** 2, (x - low) ** 2
        raa = 1e-5 / span

        def pq(df):
            dp, dn = np.maximum(df, 0), np.maximum(-df, 0)
            return ux2 * (1.001 * dp + 0.001 * dn + raa), xl2 * (0.001 * dp + 1.001 * dn + raa)

        p0, q0 = pq(df0)
        P, Q = zip(*(pq(dfdx[i]) for i in range(self.m)))
        P, Q = np.array(P), np.array(Q)
        b = (P / (upp - x)).sum(1) + (Q / (x - low)).sum(1) - fval  # constraint i: sum P/(U-x) + Q/(x-L) <= b_i

        def xof(lam):
            pp, qq = p0 + lam @ P, q0 + lam @ Q
            sp_, sq = np.sqrt(pp), np.sqrt(qq)
            return np.clip((sp_ * low + sq * upp) / (sp_ + sq), alpha, beta)

        def grad(lam):  # d(dual)/d(lam) = constraint value of the subproblem at x(lam)
            xx = xof(lam)
            return (P / (upp - xx)).sum(1) + (Q / (xx - low)).sum(1) - b, xx

        if self.m == 1:
            g0, xx = grad(np.zeros(1))
            if g0[0] > 0:  # constraint active: bisection on the monotone dual gradient
                lo, hi = 0.0, 1.0
                while grad(np.array([hi]))[0][0] > 0 and hi < 1e15:
                    hi *= 2
                for _ in range(100):
                    mid = 0.5 * (lo + hi)
                    if grad(np.array([mid]))[0][0] > 0:
                        lo = mid
                    else:
                        hi = mid
                    if hi - lo <= 1e-12 * max(hi, 1e-30):
                        break
                xx = xof(np.array([hi]))
        else:
            from scipy.optimize import minimize

            def negdual(lam):
                xx = xof(lam)
                pp, qq = p0 + lam @ P, q0 + lam @ Q
                W = (pp / (upp - xx)).sum() + (qq / (xx - low)).sum() - lam @ b
                g = (P / (upp - xx)).sum(1) + (Q / (xx - low)).sum(1) - b
                return -W, -g
            r = minimize(negdual, np.ones(self.m), jac=True, method="L-BFGS-B", bounds=[(0, None)] * self.m, options={"gtol": 1e-12, "maxiter": 500})
            xx = xof(r.x)
        self.xold2, self.xold1 = self.xold1, x.copy()
        if self.xold2 is None:
            self.xold2 = x.copy()
        self.low, self.upp = low, upp
        return xx


# ---------------------------------------------------------------- the problem

class TopOpt:
    """Minimum compliance (weighted sum over load cases) subject to mean(xp) <= volfrac.
    prob keys: shape, volfrac, penal (3), rmin, nu (0.3), E0 (1), Emin (1e-9), fixed (DOF index array), loads (list of (ndof,) force vectors),
    weights (per case, default 1), passive_solid / passive_void (bool masks over elements), filter ('density' | 'sensitivity'),
    filter_bc ('dirichlet' | 'neumann'), solver ('direct' | 'amg' | 'auto'), cg_rtol (1e-8)."""

    def __init__(self, prob):
        self.p = prob
        self.grid = g = Grid(prob["shape"])
        self.volfrac = float(prob["volfrac"])
        self.penal = float(prob.get("penal", 3.0))
        self.E0, self.Emin = float(prob.get("E0", 1.0)), float(prob.get("Emin", 1e-9))
        nu = float(prob.get("nu", 0.3))
        self.Ke = ke_quad(nu) if g.dim == 2 else ke_hex(nu)
        self.filter = prob.get("filter", "density")
        self.H, self.Hs = density_filter(g, float(prob["rmin"]), prob.get("filter_bc", "dirichlet"))
        self.HT = self.H.T.tocsr()
        self.solid = np.zeros(g.nel, bool) if prob.get("passive_solid") is None else np.asarray(prob["passive_solid"], bool)
        self.void = np.zeros(g.nel, bool) if prob.get("passive_void") is None else np.asarray(prob["passive_void"], bool)
        self.active = ~(self.solid | self.void)
        fixed = np.unique(np.asarray(prob["fixed"], int))
        self.free = np.setdiff1d(np.arange(g.ndof), fixed)
        F = np.atleast_2d(np.asarray(prob["loads"], float))
        self.F = F
        self.w = np.asarray(prob.get("weights") if prob.get("weights") is not None else np.ones(len(F)), float)
        solver = prob.get("solver", "auto")
        self.solver = ("direct" if (g.dim == 2 or self.free.size < 30000) else "mgcg") if solver == "auto" else solver
        self.cg_rtol = float(prob.get("cg_rtol", 1e-8))
        self.mg_coarse = int(prob.get("mg_coarse", 15000))
        self._pattern()
        self.U = np.zeros((len(F), g.ndof))
        self.stats = {"solve_s": 0.0, "assemble_s": 0.0, "amg_setup_s": 0.0, "amg_builds": 0, "cg_iters": []}
        self._ml, self._ml_its = None, 0

    def _pattern(self):
        """CSR pattern of K restricted to free DOFs, plus the map from each (element, i, j) entry to its slot, so assembly is one bincount."""
        g = self.grid
        nd = g.edof.shape[1]
        if self.solver == "direct":  # geometric nested dissection of the node grid: less fill than SuperLU's MMD on these grids
            order = nd_order(g.nshape)
            dof = (g.dim * order[:, None] + np.arange(g.dim)).ravel()
            isfree = np.zeros(g.ndof, bool)
            isfree[self.free] = True
            self.mfree = dof[isfree[dof]]
        else:
            self.mfree = self.free
        loc = -np.ones(g.ndof, np.int64)
        loc[self.mfree] = np.arange(self.mfree.size)
        le = loc[g.edof]
        I = np.repeat(le, nd, axis=1).ravel()
        J = np.tile(le, (1, nd)).ravel()
        keep = (I >= 0) & (J >= 0)
        I, J = I[keep], J[keep]
        n = self.free.size
        key = I * n + J
        ukey, slot = np.unique(key, return_inverse=True)
        self._keep, self._slot, self._nnz = keep, slot, ukey.size
        r, c = ukey // n, ukey % n
        self._indptr = np.concatenate([[0], np.cumsum(np.bincount(r, minlength=n))])
        self._indices = c.astype(np.int32)
        self._kef = self.Ke.ravel()

    def stiffness(self, E):
        t = time.perf_counter()
        vals = (E[:, None] * self._kef[None, :]).ravel()[self._keep]
        data = np.bincount(self._slot, weights=vals, minlength=self._nnz)
        K = sp.csr_matrix((data, self._indices, self._indptr), shape=(self.free.size,) * 2)
        self.stats["assemble_s"] += time.perf_counter() - t
        return K

    def solve(self, E):
        K = self.stiffness(E)
        t = time.perf_counter()
        rhs = self.F[:, self.mfree]
        if self.solver == "direct":
            lu = spla.splu(K.tocsc(), permc_spec="NATURAL", diag_pivot_thresh=0.0, options={"SymmetricMode": True})
            for k in range(len(rhs)):
                self.U[k, self.mfree] = lu.solve(rhs[k])
        elif self.solver == "mgcg":
            self._mg_setup(K)
            M = spla.LinearOperator(K.shape, matvec=lambda r: self._vcycle(0, r), dtype=float)
            for k in range(len(rhs)):
                its = [0]

                def cb(_):
                    its[0] += 1
                u, info = spla.cg(K, rhs[k], x0=self.U[k, self.mfree], rtol=self.cg_rtol, atol=0.0, maxiter=2000, M=M, callback=cb)
                self.U[k, self.mfree] = u
                self.stats["cg_iters"].append(its[0])
        else:
            # the AMG hierarchy is rebuilt only when CG slows down: a stale hierarchy is still a fixed SPD preconditioner, so CG stays valid
            # (preconditioner reuse across design iterations; MY CHOICE of rule: rebuild when iterations exceed 1.5x those after the last build + 5)
            rebuilt = False
            if self._ml is None:
                self._ml, rebuilt = self._amg(K), True
            for k in range(len(rhs)):
                cap = 1000 if rebuilt else int(1.5 * self._ml_its) + 10
                u, its, ok = self._cg(K, rhs[k], self.U[k, self.mfree], cap)
                if not ok and not rebuilt:  # stale hierarchy too weak (e.g. new void elements): rebuild and continue from u
                    self._ml, rebuilt = self._amg(K), True
                    u, its2, ok = self._cg(K, rhs[k], u, 1000)
                    its += its2
                    self._ml_its = its2
                elif rebuilt and k == 0:
                    self._ml_its = its
                self.U[k, self.mfree] = u
                self.stats["cg_iters"].append(its)
            self.stats["amg_builds"] += int(rebuilt)
        self.stats["solve_s"] += time.perf_counter() - t
        return self.U

    # -- geometric multigrid (Amir, Aage & Lazarov 2014, doi:10.1007/s00158-013-1015-5): trilinear/bilinear nodal prolongation between grids
    #    halved in every axis, Galerkin coarse operators P^T K P, damped Jacobi smoothing, sparse direct solve on the coarsest grid; used as a
    #    V-cycle preconditioner for CG. MY CHOICES (measured on the 48x24x24 cantilever, docs/benchmarks/topopt.md): one forward / one backward
    #    Gauss-Seidel sweep instead of Jacobi (fewer CG iterations for the same cost), and halve only while the coarse grid has more than
    #    mg_coarse (15000) DOFs: a large coarsest grid solved directly beat a deeper hierarchy on these high-contrast (1e-9 void) fields.
    def _mg_build(self):
        g = self.grid
        shapes = [g.shape]
        while all(s_ % 2 == 0 and s_ >= 4 for s_ in shapes[-1]) and g.dim * np.prod([s_ + 1 for s_ in shapes[-1]]) > self.mg_coarse:
            shapes.append(tuple(s_ // 2 for s_ in shapes[-1]))
        fixed = np.ones(g.ndof, bool)
        fixed[self.free] = False
        free = self.mfree
        self._mgP = []
        for lv in range(len(shapes) - 1):
            fs, cs = shapes[lv], shapes[lv + 1]
            P = None
            for n in cs:
                m = _interp1d(n + 1)
                P = m if P is None else sp.kron(m, P, format="csr")
            P = sp.kron(P, sp.identity(g.dim, format="csr"), format="csr")
            cn = Grid(cs).ncoord.astype(np.int64) * 2
            fnode = (cn * np.cumprod((1,) + tuple(s_ + 1 for s_ in fs[:-1]))).sum(1)
            cfixed = fixed.reshape(-1, g.dim)[fnode].ravel()
            cfree = np.nonzero(~cfixed)[0]
            self._mgP.append(P[free][:, cfree].tocsr())
            fixed, free = cfixed, cfree
        cs = shapes[-1]
        o = nd_order(tuple(s_ + 1 for s_ in cs), leaf=4)
        dof = (g.dim * o[:, None] + np.arange(g.dim)).ravel()
        loc = -np.ones(fixed.size, np.int64)
        loc[free] = np.arange(free.size)
        perm = loc[dof]
        self._mgperm = perm[perm >= 0]  # nested-dissection order of the coarsest free DOFs for its direct factorisation

    def _mg_setup(self, K):
        t = time.perf_counter()
        if not hasattr(self, "_mgP"):
            self._mg_build()
        self._mgA = [K]
        for P in self._mgP:
            self._mgA.append((P.T @ self._mgA[-1] @ P).tocsr())
        q = self._mgperm
        self._mglu = spla.splu(self._mgA[-1][q][:, q].tocsc(), permc_spec="NATURAL", diag_pivot_thresh=0.0, options={"SymmetricMode": True})
        self.stats["amg_setup_s"] += time.perf_counter() - t

    def _vcycle(self, lv, r):
        if lv == len(self._mgA) - 1:
            x = np.empty_like(r)
            x[self._mgperm] = self._mglu.solve(r[self._mgperm])
            return x
        from pyamg.relaxation.relaxation import gauss_seidel
        A = self._mgA[lv]
        x = np.zeros_like(r)
        gauss_seidel(A, x, r, sweep="forward")
        x += self._mgP[lv] @ self._vcycle(lv + 1, self._mgP[lv].T @ (r - A @ x))
        gauss_seidel(A, x, r, sweep="backward")  # forward then backward: the V-cycle stays symmetric, as CG needs
        return x

    def _cg(self, K, b, x0, maxiter):
        import pyamg
        res = []
        u, info = pyamg.krylov.cg(K, b, x0=x0, tol=self.cg_rtol, maxiter=maxiter, M=self._M, residuals=res)  # stops at ||r|| < tol ||b||
        return u, len(res) - 1, info == 0

    def _amg(self, K):
        import pyamg
        g = self.grid
        c = g.ncoord - g.ncoord.mean(0)
        if g.dim == 2:
            B = np.zeros((g.ndof, 3))
            B[0::2, 0] = 1
            B[1::2, 1] = 1
            B[0::2, 2], B[1::2, 2] = -c[:, 1], c[:, 0]
        else:
            B = np.zeros((g.ndof, 6))
            for d in range(3):
                B[d::3, d] = 1
            B[1::3, 3], B[2::3, 3] = -c[:, 2], c[:, 1]
            B[0::3, 4], B[2::3, 4] = c[:, 2], -c[:, 0]
            B[0::3, 5], B[1::3, 5] = -c[:, 1], c[:, 0]
        t = time.perf_counter()
        ml = pyamg.smoothed_aggregation_solver(K, B=B[self.mfree], max_coarse=500, coarse_solver="splu")  # symmetric Gauss-Seidel smoothing (pyamg default)
        self.stats["amg_setup_s"] += time.perf_counter() - t
        self._M = ml.aspreconditioner(cycle="V")
        return ml

    # -- density chain x -> xt -> xp (with passive overrides) and its adjoint
    def physical(self, x, beta=None, eta=None):
        """eta: a number (fixed threshold) or 'vp' (volume-preserving eta*). beta None: no projection. Returns xp and a state for the adjoint."""
        st = {"beta": beta, "eta": eta}
        if self.filter == "density":
            xt = (self.H @ x) / self.Hs
        else:
            xt = x.copy()
        st["xt"] = xt
        if beta is None:
            xp = xt.copy()
        else:
            e = eta_star(xt, beta, self.__dict__.get("_eta_last", 0.5)) if eta == "vp" else float(eta)
            self._eta_last = e
            st["eta_val"] = e
            xp = np.clip(project(xt, e, beta), 0.0, 1.0)  # round-off can leave -1e-17 at xt = 0, which a fractional exponent turns into NaN
        xp[self.solid], xp[self.void] = 1.0, 0.0
        return xp, st

    def chain(self, dxp, st):
        """Pull a gradient w.r.t. xp back to the design variables x (exact, including d(eta*)/dxt)."""
        dxp = dxp.copy()
        dxp[~self.active] = 0.0
        xt, beta = st["xt"], st["beta"]
        if beta is None:
            dxt = dxp
        else:
            e = st["eta_val"]
            dxt = dxp * project_dx(xt, e, beta)
            if st["eta"] == "vp":  # g(eta, xt) = mean(prj) - mean(xt) = 0  ->  d eta / d xt_i = -(prj'_i - 1) / sum(d prj / d eta)
                pe = project_deta(xt, e, beta)
                pe_s = pe.copy()
                pe_s[~self.active] = 0.0  # passive entries are overridden, their prj is not seen downstream
                deta_dxt = -(project_dx(xt, e, beta) - 1.0) / pe.sum()
                dxt = dxt + (dxp * pe_s).sum() * deta_dxt
        if self.filter == "density":
            dx = self.HT @ (dxt / self.Hs)
        else:
            dx = dxt
        dx[~self.active] = 0.0
        return dx

    def compliance(self, xp):
        """Weighted compliance and its gradient w.r.t. xp."""
        E = self.Emin + xp ** self.penal * (self.E0 - self.Emin)
        U = self.solve(E)
        c, dc = 0.0, np.zeros_like(xp)
        for k in range(len(U)):
            ue = U[k][self.grid.edof]
            ce = np.einsum("ij,jk,ik->i", ue, self.Ke, ue)
            c += self.w[k] * float((E * ce).sum())
            dc -= self.w[k] * self.penal * (self.E0 - self.Emin) * xp ** (self.penal - 1) * ce
        return c, dc

    def evaluate(self, x, beta=None, eta=None):
        """(c, dc/dx, volume, dV/dx, xp)."""
        xp, st = self.physical(x, beta, eta)
        c, dcp = self.compliance(xp)
        dc = self.chain(dcp, st)
        n = self.grid.nel
        dv = self.chain(np.full(n, 1.0 / n), st)
        return c, dc, float(xp.mean()), dv, xp


def grayness(xp):
    """Measure of non-discreteness Mnd = 4 mean(xp (1 - xp)) (Sigmund 2007, doi:10.1007/s00158-006-0087-x); 0 = black/white, 1 = all 0.5."""
    return float(4 * np.mean(xp * (1 - xp)))


# ---------------------------------------------------------------- optimiser loop

def optimize(tp, update="mma", max_iter=200, tol=0.01, move=None, projection=None, x0=None, log=None, top88_oc=False, penal_cont=None):
    """Run the loop. projection: None or {"beta0": 1, "beta_max": 32, "factor": 2, "every": 50, "eta": "vp" | number}. beta is multiplied by
    factor when `every` iterations have passed since the last change or the design change max|dx| < tol, until beta_max; the run stops when
    beta == beta_max (or no projection) and change < tol, or at max_iter. top88_oc=True: the exact top88 OC loop (bisection on [0, 1e9] to 1e-3,
    move 0.2, sensitivity or density filter, stop at change <= 0.01) for reproducing Andreassen et al. 2011.
    penal_cont: {"start": 1, "step": 0.25, "every": 25, "max": 3} raises the SIMP exponent by step after every `every` iterations up to max
    (top99neo's penalCnt continuation); the run does not stop before the exponent reaches max."""
    g = tp.grid
    n = g.nel
    x = np.full(n, tp.volfrac) if x0 is None else np.asarray(x0, float).copy()
    if x0 is None and (tp.solid.any() or tp.void.any()):
        x[tp.active] = (tp.volfrac * n - tp.solid.sum()) / max(tp.active.sum(), 1)
    x[tp.solid], x[tp.void] = 1.0, 0.0
    move = (0.2 if update == "oc" else 0.1) if move is None else move
    proj = projection or None
    beta = float(proj.get("beta0", 1.0)) if proj else None
    eta = proj.get("eta", "vp") if proj else None
    last_bump = 0
    if penal_cont:
        tp.penal = float(penal_cont.get("start", 1.0))
    hist = []
    mma = MMA(int(tp.active.sum()), 1, move=move) if update == "mma" else None
    c0 = None
    t0 = time.perf_counter()
    change = 1.0
    it = 0
    for it in range(1, max_iter + 1):
        if tp.filter == "sensitivity":
            xp, _ = tp.physical(x)
            c, dcp = tp.compliance(xp)
            dc = tp.H @ (x * dcp) / tp.Hs / np.maximum(1e-3, x)  # heuristic top88 sensitivity filter (ft=1); not an exact gradient
            dv, vol = np.ones(n), float(xp.mean())
        else:
            c, dc, vol, dv, xp = tp.evaluate(x, beta, eta)
        c0 = c if c0 is None else c0
        hist.append({"it": it, "c": c, "vol": vol, "change": change, "beta": beta, "penal": tp.penal, "eta": tp.__dict__.get("_eta_last") if beta else None, "gray": grayness(xp)})
        if log:
            log("topopt_iter", it=it, c=round(c, 6), vol=round(vol, 5), change=round(change, 5), beta=beta)
        a = tp.active
        if update == "oc":
            xnew = _oc(tp, x, dc, dv * n if top88_oc else dv, move, beta, eta, top88=top88_oc)  # top88 uses dv = H(1/Hs), not 1/n
        else:
            gval = np.array([vol / tp.volfrac - 1.0])
            xa = mma.update(x[a], c / c0, dc[a] / c0, gval, (dv[a] / tp.volfrac)[None, :])
            xnew = x.copy()
            xnew[a] = xa
        change = float(np.max(np.abs(xnew - x))) if n else 0.0
        x = xnew
        if penal_cont and it % int(penal_cont.get("every", 25)) == 0 and tp.penal < float(penal_cont.get("max", 3.0)):
            tp.penal = min(tp.penal + float(penal_cont.get("step", 0.25)), float(penal_cont.get("max", 3.0)))
        at_max = ((not proj) or beta >= float(proj.get("beta_max", 32)) - 1e-12) and (not penal_cont or tp.penal >= float(penal_cont.get("max", 3.0)))
        if top88_oc and change <= tol:
            break
        if not top88_oc and change < tol and at_max:
            break
        if proj and not at_max and (change < tol or it - last_bump >= int(proj.get("every", 50))):
            beta = min(beta * float(proj.get("factor", 2.0)), float(proj.get("beta_max", 32)))
            last_bump = it
            if mma is not None:
                mma.it = 0  # restart asymptotes: the problem changed
    wall = time.perf_counter() - t0
    xp, st = tp.physical(x, beta, eta) if tp.filter == "density" else (x.copy(), None)
    return {"x": x, "xp": xp, "history": hist, "iterations": it, "seconds": wall, "beta": beta, "eta": tp.__dict__.get("_eta_last") if beta else None}


def _oc(tp, x, dc, dv, move, beta, eta, top88=False):
    """Optimality-criteria resize x_new = clip(x sqrt(-dc / (lam dv))) with lam by bisection so the physical volume meets volfrac."""
    a = tp.active
    n = tp.grid.nel
    dcn = np.maximum(-dc, 0.0)
    dvp = np.maximum(dv, 1e-30)
    lo, hi = 0.0, 1e9
    target = tp.volfrac
    simple = tp.filter == "sensitivity"
    while (hi - lo) / (hi + lo) > (1e-3 if top88 else 1e-6):
        lm = 0.5 * (lo + hi)
        xn = x.copy()
        xn[a] = np.maximum(0.0, np.maximum(x[a] - move, np.minimum(1.0, np.minimum(x[a] + move, x[a] * np.sqrt(dcn[a] / dvp[a] / lm)))))
        v = xn.sum() / n if simple else tp.physical(xn, beta, eta)[0].mean()
        if v > target:
            lo = lm
        else:
            hi = lm
    return xn


def optimize_neo(tp, ft=3, eta=0.5, beta=2.0, move=0.2, maxit=100, penal_cnt=(1, 1, 25, 0.25), beta_cnt=(1, 1, 25, 2.0), listing="dtu",
                 log=None):
    """The published top99neo / top3D125 loop (Ferrari & Sigmund 2020, doi:10.1007/s00158-020-02629-w), reimplemented (not transcribed) so its
    numbers can be reproduced with the exact call top99neo(nelx, nely, volfrac, penal, rmin, ft, ftBC, eta, beta, move, maxit). The filter BC and
    penal / rmin / volfrac come from tp. Behaviour copied on purpose, including what the rest of this module does differently:
    - ft=1 density filter only; ft=2 projection with fixed eta; ft=3 eta* by Newton (|f| <= 1e-6) so that mean(xPhys) = volfrac.
    - Gradient WITHOUT the d(eta*)/dx term (as published), chained through dprj and the filter.
    - OC: x_new = clip(x sqrt(-dc / dV0) / lam, x +- move, [0, 1]); lam bisected on [0, mean(ocP)/volfrac] to 1e-4 relative, against the mean of
      the DESIGN variables (not the physical field).
    - Continuation par += delta when loop >= istart and par < maxPar and loop % isteps == 0, applied after the update (penalCnt / betaCnt; the DTU
      download sets maxPar = 1, i.e. off; the arXiv listing sets penal {1,3,25,0.25}, beta {1,2,25,2}).
    - Stop when ch <= 1e-6 or loop == maxit; ch = ||xPhys - xOld|| / sqrt(nEl) in 2D, / nEl in 3D (as in each listing).
    - listing="arxiv" in 3D reproduces the arXiv v2 listing's filter order: xTilde = H(x / Hs), dc = H(dc) / dHs (the DTU file and the 2D code
      use H(x) / Hs and H(dc / dHs)). The two coincide only where dHs is uniform. listing="arxiv_v1" (arXiv v1, 13 May 2020, 2D and 3D) uses
      that same order AND evaluates dprj at the already projected field (dHs = Hs / dprj(prj(xTilde))), with ch / sqrt(nEl) in 3D too.
    Compliance is F'U with U solved for the xPhys of that iteration (the printed 'C'). Returns the same dict shape as optimize()."""
    n = tp.grid.nel
    vf = tp.volfrac
    a = tp.active
    x = np.zeros(n)
    x[a] = (vf * (n - tp.void.sum()) - tp.solid.sum()) / max(a.sum(), 1)
    x[tp.solid] = 1.0
    H, Hs = tp.H, tp.Hs  # imfilter with a symmetric kernel: H is symmetric for both edge rules, so H = H^T
    dV = np.zeros(n)
    dV[a] = 1.0 / n / vf
    penal, beta, eta = float(tp.penal), float(beta), float(eta)
    xOld, ch, loop, hist = None, 1.0, 0, []
    if listing not in ("dtu", "arxiv", "arxiv_v1"):
        raise ValueError("listing must be dtu | arxiv | arxiv_v1")
    arx = listing == "arxiv_v1" or (listing == "arxiv" and tp.grid.dim == 3)
    norm_div = math.sqrt(n) if (tp.grid.dim == 2 or listing == "arxiv_v1") else n
    t0 = time.perf_counter()

    def cnt(v, c, lp):
        return v + (lp >= c[0]) * (v < c[1]) * (lp % c[2] == 0) * c[3]

    while ch > 1e-6 and loop < maxit:
        loop += 1
        xt = H @ (x / Hs) if arx else (H @ x) / Hs
        xp = x.copy()
        xp[a] = xt[a]
        dHs = Hs
        if ft > 1:
            if ft == 3:
                f = float(np.mean(project(xp, eta, beta))) - vf
                for _ in range(100):
                    if abs(f) <= 1e-6:
                        break
                    eta -= f / float(np.mean(project_deta(xp, eta, beta)))
                    f = float(np.mean(project(xp, eta, beta))) - vf
            if listing == "arxiv_v1":  # v1 listings evaluate dprj at the already projected field
                xp = np.maximum(project(xp, eta, beta), 0.0)
                dHs = Hs / project_dx(xp, eta, beta)
            else:
                dHs = Hs / project_dx(xp, eta, beta)
                xp = np.maximum(project(xp, eta, beta), 0.0)  # no upper clip: H(x / Hs) exceeds 1 near a zero-padded edge, as in the listing
        ch = 1.0 if xOld is None else float(np.linalg.norm(xp - xOld)) / norm_div
        xOld = xp.copy()
        E = tp.Emin + xp ** penal * (tp.E0 - tp.Emin)
        dsK = np.zeros(n)
        dsK[a] = -penal * (tp.E0 - tp.Emin) * xp[a] ** (penal - 1)
        tp.penal = penal
        U = tp.solve(E)[0]
        ue = U[tp.grid.edof]
        ce = np.einsum("ij,jk,ik->i", ue, tp.Ke, ue)
        c = float(tp.F[0] @ U)
        dc = dsK * ce
        if arx:
            dc, dV0 = (H @ dc) / dHs, (H @ dV) / dHs
        else:
            dc, dV0 = H @ (dc / dHs), H @ (dV / dHs)
        hist.append({"it": loop, "c": c, "vol": float(xp.mean()), "change": ch, "beta": beta if ft > 1 else None, "penal": penal,
                     "eta": eta if ft > 1 else None, "gray": grayness(xp)})
        if log:
            log("topopt_iter", it=loop, c=round(c, 6), vol=round(float(xp.mean()), 5), change=ch, beta=beta)
        xT = x[a]
        xU, xL = xT + move, xT - move
        ocP = xT * np.sqrt(np.maximum(-dc[a] / dV0[a], 0.0))
        l1, l2 = 0.0, float(np.mean(ocP)) / vf
        while (l2 - l1) / (l2 + l1) > 1e-4:
            lm = 0.5 * (l1 + l2)
            x[a] = np.maximum(np.maximum(np.minimum(np.minimum(ocP / lm, xU), 1.0), xL), 0.0)
            if x.mean() > vf:
                l1 = lm
            else:
                l2 = lm
        penal, beta = cnt(penal, penal_cnt, loop), cnt(beta, beta_cnt, loop)
    tp.penal = penal
    return {"x": x, "xp": xOld, "history": hist, "iterations": loop, "seconds": time.perf_counter() - t0, "beta": beta, "eta": eta}


# ---------------------------------------------------------------- geometry out

def outline_2d(xp, shape, level=0.5, h=1.0):
    """Threshold contour of the element field (values at element centres, padded with void so every region closes) as a shapely geometry."""
    import contourpy
    from shapely.geometry import Polygon, MultiPolygon
    from shapely.ops import unary_union
    nx, ny = shape
    z = np.zeros((ny + 2, nx + 2))
    z[1:-1, 1:-1] = xp.reshape(shape, order="F").T
    xs = (np.arange(nx + 2) - 0.5) * h
    ys = (np.arange(ny + 2) - 0.5) * h
    gen = contourpy.contour_generator(xs, ys, z, fill_type="OuterOffset")
    pts, offs = gen.filled(level, 2.0)
    polys = []
    for P, O in zip(pts, offs):
        rings = [P[O[i]:O[i + 1]] for i in range(len(O) - 1)]
        if len(rings[0]) >= 4:
            polys.append(Polygon(rings[0], [r for r in rings[1:] if len(r) >= 4]))
    geom = unary_union([p.buffer(0) for p in polys]) if polys else MultiPolygon()
    return geom


def write_dxf_svg(geom, path_dxf, path_svg):
    import ezdxf
    from shapely.geometry import MultiPolygon
    polys = list(geom.geoms) if isinstance(geom, MultiPolygon) else ([geom] if not geom.is_empty else [])
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for p in polys:
        for ring in [p.exterior, *p.interiors]:
            msp.add_lwpolyline(list(ring.coords)[:-1], close=True)
    doc.saveas(path_dxf)
    minx, miny, maxx, maxy = geom.bounds if polys else (0, 0, 1, 1)
    d = []
    for p in polys:
        for ring in [p.exterior, *p.interiors]:
            c = list(ring.coords)
            d.append("M" + " L".join(f"{x:.3f},{maxy + miny - y:.3f}" for x, y in c) + " Z")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{minx:.3f} {miny:.3f} {maxx - minx:.3f} {maxy - miny:.3f}">'
           f'<title>topopt outline ({LABEL})</title><path fill="#222" fill-rule="evenodd" d="{" ".join(d)}"/></svg>')
    with open(path_svg, "w") as f:
        f.write(svg)


_KUHN = [(0, 1, 3, 7), (0, 1, 5, 7), (0, 2, 3, 7), (0, 2, 6, 7), (0, 4, 5, 7), (0, 4, 6, 7)]  # corner bits: 1 = +x, 2 = +y, 4 = +z


def marching_tets(V, level=0.5, h=1.0, origin=(0.0, 0.0, 0.0)):
    """Iso-surface {V = level} of a point grid V[i, j, k] by marching tetrahedra on the Kuhn (6-tet) split of each cube. The split is conforming
    across cubes and vertices on shared edges are merged, so a field padded with outside values gives a closed, consistently oriented surface
    (normals point from V > level to V < level). Returns (vertices, faces)."""
    a, b, c = V.shape
    vf = V.ravel(order="F")
    base = np.indices((a - 1, b - 1, c - 1)).reshape(3, -1, order="F").T
    corner = np.array([[(q >> 0) & 1, (q >> 1) & 1, (q >> 2) & 1] for q in range(8)])
    gid = lambda ijk: ijk[..., 0] + a * (ijk[..., 1] + b * ijk[..., 2])
    cid = gid(base[:, None, :] + corner[None, :, :])  # (ncube, 8)
    tets = cid[:, np.array(_KUHN)].reshape(-1, 4)
    val = vf[tets]
    inside = val > level
    cnt = inside.sum(1)
    keep = (cnt > 0) & (cnt < 4)
    tets, val, inside, cnt = tets[keep], val[keep], inside[keep], cnt[keep]
    pts = np.stack(np.unravel_index(np.arange(a * b * c), (a, b, c), order="F"), 1).astype(float)
    edges, tris_e = [], []
    # sort each tet's vertices so inside ones come first; then the cut edges are fixed per count
    order = np.argsort(~inside, axis=1, kind="stable")
    T = np.take_along_axis(tets, order, 1)
    for k, pairs in ((1, [[(0, 1), (0, 2), (0, 3)]]), (3, [[(0, 3), (1, 3), (2, 3)]]), (2, [[(0, 2), (0, 3), (1, 3)], [(0, 2), (1, 3), (1, 2)]])):
        sel = cnt == k
        if not sel.any():
            continue
        Ts = T[sel]
        for tri in pairs:
            tris_e.append(np.stack([np.sort(Ts[:, list(p)], axis=1) for p in tri], 1))  # (m, 3, 2) global point pairs
    E = np.concatenate(tris_e, 0)
    flat = E.reshape(-1, 2)
    key = flat[:, 0].astype(np.int64) * (a * b * c) + flat[:, 1]
    ukey, inv = np.unique(key, return_inverse=True)
    p0, p1 = ukey // (a * b * c), ukey % (a * b * c)
    v0, v1 = vf[p0], vf[p1]
    t = np.clip((level - v0) / (v1 - v0), 0.0, 1.0)
    verts = pts[p0] + t[:, None] * (pts[p1] - pts[p0])
    faces = inv.reshape(-1, 3)
    # orient: normal along decreasing V (estimate the gradient direction from the edge end values)
    tri_pts = verts[faces]
    nrm = np.cross(tri_pts[:, 1] - tri_pts[:, 0], tri_pts[:, 2] - tri_pts[:, 0])
    e0 = E[:, 0, :]
    hi_end = np.where((vf[e0[:, 0]] > level)[:, None], pts[e0[:, 0]], pts[e0[:, 1]])
    lo_end = np.where((vf[e0[:, 0]] > level)[:, None], pts[e0[:, 1]], pts[e0[:, 0]])
    flip = (nrm * (lo_end - hi_end)).sum(1) < 0
    faces[flip] = faces[flip][:, ::-1]
    area = np.linalg.norm(nrm, axis=1)
    faces = faces[area > 1e-14]
    return verts * h + np.asarray(origin, float), faces


def surface_3d(xp, shape, level=0.5, h=1.0):
    nx, ny, nz = shape
    V = np.zeros((nx + 2, ny + 2, nz + 2))
    V[1:-1, 1:-1, 1:-1] = xp.reshape(shape, order="F")
    return marching_tets(V, level, h, origin=(-0.5 * h,) * 3)


# ---------------------------------------------------------------- job -> problem

def _sel_nodes(g, spec):
    return g.nodes_where(spec.get("at", {}))


def _rigid_modes(g):
    """ndof x (3 or 6): translations and rotations of the whole grid, coordinates centred and scaled to about 1"""
    X = (g.ncoord - g.ncoord.mean(0)) / max(g.shape)
    R = np.zeros((g.ndof, 3 * g.dim - 3))
    for d in range(g.dim):
        R[d::g.dim, d] = 1.0
    for k, (a, b) in enumerate([(0, 1)] if g.dim == 2 else [(0, 1), (1, 2), (2, 0)]):
        R[a::g.dim, g.dim + k], R[b::g.dim, g.dim + k] = -X[:, b], X[:, a]
    return R


def load_path(g, xp, fixed, loads, level=0.5):
    """does the thresholded result join every loaded node to a support? Elements are joined when they share a face (an edge in 2D); a shared corner carries no bending."""
    from scipy.ndimage import label
    lab = label((np.asarray(xp) > level).reshape(g.shape, order="F"))[0].reshape(-1, order="F")
    held = set(lab[np.isin(g.enodes, np.unique(np.asarray(fixed) // g.dim)).any(1)].tolist()) - {0}
    node_ok = np.zeros(g.nnode, bool)
    node_ok[g.enodes[np.isin(lab, sorted(held))].reshape(-1)] = True
    lost = {i: int((~node_ok[n]).sum()) for i, n in ((i, np.unique(np.nonzero(F)[0] // g.dim)) for i, F in enumerate(loads)) if not node_ok[n].all()}
    return {"pass": not lost, "loaded_nodes_without_a_path": lost, "bodies": int(lab.max())}


def problem_from_job(job):
    """Build the TopOpt problem dict from a job (see `topopt` docstring)."""
    shape = [int(v) for v in job["shape"]]
    g = Grid(shape)
    preset = job.get("preset")
    supports, cases = job.get("supports"), job.get("load_cases")
    if preset == "mbb":  # half MBB beam: symmetry on x = 0, roller at the bottom right, unit load down at the top left
        nx, ny = shape
        supports = [{"at": {"x": 0}, "dofs": ["x"]}, {"at": {"x": nx, "y": 0}, "dofs": ["y"]}]
        cases = [[{"at": {"x": 0, "y": ny}, "force": [0, -1]}]]
    elif preset == "cantilever3d":  # top3D125 cantilever (Ferrari & Sigmund 2020 Fig. 8a): x = 0 clamped, free-end bottom edge loaded -sin(pi y / ny) in z
        nx, ny, nz = shape
        supports = [{"at": {"x": 0}, "dofs": ["x", "y", "z"]}]
        cases = [[{"at": {"x": nx, "z": 0}, "force_fn": "sin_y", "force": [0, 0, -1]}]]
    elif preset == "cantilever2d":
        nx, ny = shape
        supports = [{"at": {"x": 0}, "dofs": ["x", "y"]}]
        cases = [[{"at": {"x": nx, "y": ny / 2.0 if ny % 2 == 0 else [ny / 2.0 - 0.5, ny / 2.0 + 0.5]}, "total_force": [0, -1]}]]
    if not supports or not cases:
        raise ValueError("topopt: job needs supports and load_cases (or a preset: mbb, cantilever2d, cantilever3d)")
    fixed = []
    for s in supports:
        nodes = _sel_nodes(g, s)
        if nodes.size == 0:
            raise ValueError(f"topopt: support selects no nodes: {s}")
        for d in s.get("dofs", ["x", "y", "z"][:g.dim]):
            fixed.append(g.dim * nodes + "xyz".index(d))
    fixed = np.concatenate(fixed)
    loads = []
    for case in cases:
        F = np.zeros(g.ndof)
        for ld in case:
            nodes = _sel_nodes(g, ld)
            if nodes.size == 0:
                raise ValueError(f"topopt: load selects no nodes: {ld}")
            if "total_force" in ld:
                f = np.asarray(ld["total_force"], float) / nodes.size
                scale = np.ones(nodes.size)
            else:
                f = np.asarray(ld["force"], float)
                scale = np.ones(nodes.size)
                if ld.get("force_fn") == "sin_y":
                    scale = np.sin(g.ncoord[nodes, 1] / shape[1] * math.pi)
            for d in range(g.dim):
                np.add.at(F, g.dim * nodes + d, f[d] * scale)
        loads.append(F)
    w = job.get("weights") or [1.0] * len(loads)
    if len(w) != len(loads) or not all(math.isfinite(float(v)) and float(v) > 0 for v in w):
        raise ValueError(f"topopt: weights must give one number above zero per load case ({len(loads)}), got {w}: a case with weight 0 is not designed for, one below 0 is designed against")
    for i, F in enumerate(loads):
        if not np.all(np.isfinite(F)) or not np.any(F):
            raise ValueError(f"topopt: load case {i} is {'not finite' if not np.all(np.isfinite(F)) else 'zero'}: there is nothing to design for")
    if not 0 < float(job.get("volfrac", 0.4)) <= 1:
        raise ValueError(f"topopt: volfrac is {job['volfrac']}; it is the share of the box to fill, above 0 and up to 1")
    R, nr = _rigid_modes(g), 3 * g.dim - 3
    if np.linalg.matrix_rank(R[fixed], tol=1e-6) < nr:
        raise ValueError(f"topopt: the supports leave the part free to slide or turn (they stop {np.linalg.matrix_rank(R[fixed], tol=1e-6)} of {nr} rigid motions)")
    solid = np.zeros(g.nel, bool)
    void = np.zeros(g.nel, bool)
    for pz in job.get("passive", []):
        m = g.elements_in_box(pz["box"][0], pz["box"][1])
        if pz.get("kind", "void") == "solid":
            solid |= m
        else:
            void |= m
    void &= ~solid
    return {"shape": shape, "volfrac": float(job.get("volfrac", 0.4)), "penal": float(job.get("penal", 3.0)), "rmin": float(job.get("rmin", 1.5)),
            "nu": float(job.get("nu", 0.3)), "E0": float(job.get("E0", 1.0)), "Emin": float(job.get("Emin", 1e-9)), "fixed": fixed, "loads": loads,
            "weights": job.get("weights"), "passive_solid": solid, "passive_void": void, "filter": job.get("filter", "density"),
            "filter_bc": job.get("filter_bc", "neumann"), "solver": job.get("solver", "auto")}


DEFAULT_PROJECTION = {"beta0": 1.0, "beta_max": 32.0, "factor": 2.0, "every": 40, "eta": "vp"}  # MY CHOICE (schedule), see docs/benchmarks/topopt.md


def topopt(job, out, log, **opts):
    """density topology optimisation (min compliance, volume constraint; 2D quads / 3D hexes; density filter, Heaviside projection, OC or MMA)
    Job: {"shape": [nx, ny] or [nx, ny, nz], "volfrac", "rmin", "penal": 3, "preset": "mbb"|"cantilever2d"|"cantilever3d" or
    "supports": [{"at": {"x": 0}, "dofs": ["x", "y"]}], "load_cases": [[{"at": {...}, "force": [fx, fy(, fz)] per node | "total_force": [...]}]],
    "weights": [per case], "passive": [{"box": [[lo...], [hi...]], "kind": "solid"|"void"}], "update": "mma"|"oc", "projection": {...} or false,
    "max_iter": 300, "tol": 0.01, "penal_cont": {"start", "step", "every", "max"}, "filter_bc": "neumann"|"dirichlet", "element_size_mm": 1, "threshold": 0.5, "gray_limit": 0.05}.
    Writes density.npz, topopt.json and outline.dxf/svg (2D) or surface.stl (3D). Simulation only, nothing built."""
    from ..core.jobs import BadJob
    try:
        prob = problem_from_job(job)
    except (KeyError, ValueError) as e:
        raise BadJob(str(e))
    os.makedirs(out, exist_ok=True)
    tp = TopOpt(prob)
    projection = job.get("projection", DEFAULT_PROJECTION)
    projection = None if projection is False else ({**DEFAULT_PROJECTION, **projection} if isinstance(projection, dict) else DEFAULT_PROJECTION)
    res = optimize(tp, update=job.get("update", "mma"), max_iter=int(job.get("max_iter", 300)), tol=float(job.get("tol", 0.01)),
                   move=job.get("move"), projection=projection, log=log, penal_cont=job.get("penal_cont"))
    h = float(job.get("element_size_mm", 1.0))
    lvl = float(job.get("threshold", 0.5))
    xp = res["xp"]
    hist = res["history"]
    final_c, _ = tp.compliance(xp)
    vol = float(xp.mean())
    gray = grayness(xp)
    outputs = {}
    np.savez_compressed(os.path.join(out, "density.npz"), x=res["x"], xp=xp, shape=np.array(prob["shape"]), compliance=np.array([h["c"] for h in hist]))
    outputs["density"] = os.path.join(out, "density.npz")
    geo = {}
    if tp.grid.dim == 2:
        geom = outline_2d(xp, prob["shape"], lvl, h)
        write_dxf_svg(geom, os.path.join(out, "outline.dxf"), os.path.join(out, "outline.svg"))
        outputs["outline_dxf"], outputs["outline_svg"] = os.path.join(out, "outline.dxf"), os.path.join(out, "outline.svg")
        geo = {"outline_area_mm2": round(float(geom.area), 4), "thresholded_area_mm2": round(float((xp > lvl).sum()) * h * h, 4),
               "regions": len(getattr(geom, "geoms", [geom]))}
    else:
        import trimesh
        v, f = surface_3d(xp, prob["shape"], lvl, h)
        mesh = trimesh.Trimesh(v, f, process=True)
        mesh.export(os.path.join(out, "surface.stl"))
        outputs["surface_stl"] = os.path.join(out, "surface.stl")
        geo = {"watertight": bool(mesh.is_watertight), "mesh_volume_mm3": round(float(mesh.volume), 3) if mesh.is_watertight else None,
               "thresholded_volume_mm3": round(float((xp > lvl).sum()) * h ** 3, 3), "faces": int(len(mesh.faces))}
    gray_limit = float(job.get("gray_limit", 0.05))
    vol_ok = vol <= tp.volfrac + 1e-3
    checks = {"volume": {"pass": bool(vol_ok), "value": round(vol, 6), "limit": tp.volfrac},
              "grayness": {"pass": bool(gray <= gray_limit) if projection else True, "value": round(gray, 5), "limit": gray_limit,
                           "note": "Mnd = 4 mean(xp(1-xp)); only gated when projection is on"},
              "converged": {"pass": bool(res["iterations"] < int(job.get("max_iter", 300))), "iterations": res["iterations"]}}
    checks["load_path"] = load_path(tp.grid, xp, prob["fixed"], prob["loads"], lvl)
    if tp.grid.dim == 3:
        checks["surface_closed"] = {"pass": geo["watertight"]}
    summary = {"label": LABEL, "shape": prob["shape"], "volfrac": tp.volfrac, "rmin": float(prob["rmin"]), "penal": tp.penal, "update": job.get("update", "mma"),
               "projection": projection, "filter_bc": prob["filter_bc"], "solver": tp.solver, "load_cases": len(prob["loads"]),
               "compliance_final": final_c, "compliance_first": hist[0]["c"], "volume": vol, "grayness_Mnd": gray, "iterations": res["iterations"],
               "seconds": round(res["seconds"], 3), "it_per_s": round(res["iterations"] / max(res["seconds"], 1e-9), 3), "beta_final": res["beta"],
               "eta_final": res["eta"], "element_size_mm": h, "geometry": geo, "units": "compliance in E0*element units unless the job's loads/E0 carry units",
               "history": [{k: (round(v, 6) if isinstance(v, float) else v) for k, v in r.items()} for r in hist]}
    with open(os.path.join(out, "topopt.json"), "w") as f:
        json.dump(summary, f, indent=1)
    outputs["summary"] = os.path.join(out, "topopt.json")
    log("topopt_done", c=round(final_c, 6), vol=round(vol, 5), gray=round(gray, 5), iterations=res["iterations"])
    return {"outputs": outputs, "checks": checks, "metrics": {"compliance": final_c, "volume": vol, "grayness": gray, "iterations": res["iterations"],
                                                             "it_per_s": summary["it_per_s"], "label": LABEL}}
