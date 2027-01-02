"""Fabric bending calibration: Peirce cantilever theory, the exact heavy elastica, and a fit of sim_xpbd's
`bend_alpha` to a measured flexural rigidity.

Theory and references
---------------------
* Peirce cantilever (Peirce, F.T. 1930, "The handle of cloth as a measurable quantity", J. Textile Inst. 21,
  T377-T416) and ASTM D1388-18 "Standard Test Method for Stiffness of Fabrics" (option A, fixed 41.5 deg
  plane): a strip of overhang length O whose tip chord makes 41.5 deg with the horizontal has bending length
  c = O/2, and flexural rigidity per unit width G = W c^3, with W the weight per unit area [N/m^2], so G is in
  N*m (N*m^2 per m of width).  Peirce's closed form c = O (cos(theta/2) / (8 tan theta))^(1/3) is an
  approximation of the elastica; `elastica()` below solves the exact large-deflection problem.
* Heavy elastica (inextensible strip clamped horizontally, own weight W per area):
      phi'(s) = M(s) / G,   M'(s) = -W (L - s) cos phi(s),   phi(0) = 0,  M(L) = 0,
  solved by shooting on M(0) with an adaptive RK integrator.  In units s/L and M/(W L^2) the only parameter is
  lambda = W L^3 / G = (L / c)^3.
* What `bend_alpha` means in sim_xpbd (read from its kernels, k_dist_gs kind 1): a bend constraint is a
  DISTANCE constraint between the two vertices opposite a shared edge ("cross spring"), rest length from the
  flat pattern, XPBD compliance alpha [m/N] (Macklin, Mueller, Chentanez 2016, "XPBD", MIG), energy
  U = C^2 / (2 alpha).  For a surface bent to curvature kappa about an axis normal to x, the distance between
  two points with in-plane offsets (dx, dy) is d^2 = dy^2 + (2/kappa sin(kappa dx / 2))^2, so
      C = d - d0 = -kappa^2 dx^4 / (24 d0) + O(kappa^4),   U = kappa^4 dx^8 / (1152 d0^2 alpha).
  The cross spring has NO quadratic term: its bending energy is quartic, its moment cubic, M = K3 kappa^3,
  with (summing over the mesh, A = pattern area)
      K3 = S_x / (288 alpha),   S_x = sum_pairs (dx^8 / d0^2) / A    [m^4].
  S_x scales as h^4 with the mesh size h, so alpha = S_x / (288 K3) keeps the material law mesh-independent.
  Worse, the constraint gradient d C / d x has no out-of-plane component at the flat state, so XPBD's
  projections cannot push a sagging flat strip back up: `virtual_cantilever` shows the strip hangs whatever
  bend_alpha is (1e-9 .. 1e-1). bend_alpha therefore cannot be calibrated to a measured G; it is not a
  bending stiffness in practice.
* What this module adds instead: `QuadraticBending`, an XPBD constraint for the quadratic bending energy of
  Bergou, Wardetzky, Harmon, Zorin, Grinspun 2006 ("A quadratic bending model for inextensible surfaces", SGP;
  the hinge-based cotangent operator also behind Discrete Shells, Grinspun et al. 2003, SCA). Per hinge
  K = sum_i c_i x_i (cotangent weights, zero when flat, rotation invariant), energy (G/2) |K|^2 / (A0 + A1),
  so the per-hinge compliance is (A0 + A1) / G: the measured G enters directly and the 1/A factor carries the
  mesh-size scaling (checked against an exact cylinder: interior ratio 1.000; free-edge rows O(h/b)).
  It runs with sim_xpbd's own kernels (`step_with_bending`) without editing sim_xpbd.py.
  Caveat: the model penalises mean curvature only, so saddle (anticlastic) shapes are resisted only through
  stretching; a narrow strip comes out a few % softer than Euler-Bernoulli at ASTM deflections
  (`static_cantilever`, 8.5 % at L = 2c, b = 25 mm), and ~21 % softer at tiny deflections.
* Two solvers for the strip: `static_cantilever` (Newton, float64, the equilibrium of the discrete model, used
  to show mesh independence) and `virtual_cantilever_q` (XPBD time stepping, sim_xpbd kernels). XPBD with a
  few Gauss-Seidel iterations does not reach that equilibrium (iteration-dependent sag), so
  `fit_bending_scale` fits the factor s with G_in = s * G that makes the XPBD tip drop equal the elastica drop
  at given (h, dt, iters): that factor is the calibration curve.
"""
import json
import math
import time

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

G_STD = 9.80665
ASTM_ANGLE_DEG = 41.5


# ----------------------------------------------------------------------------------------------- elastica
def _elastica(law, p, n_out=0):
    """Shooting solve of the clamped heavy strip in units s/L, M/(W L^2). law 'lin': phi' = p*M (p = lambda);
    'cubic': phi' = cbrt(p*M) (p = mu = W L^5 / K3). Returns dict(tip_drop, tip_x, tip_angle_deg,
    chord_angle_deg, m0, s, phi) all over L."""
    if law == "lin":
        def curv(M):
            return p * M
    else:
        def curv(M):
            return np.cbrt(p * M)

    def rhs(s, y):
        return [curv(max(y[1], 0.0)), -(1.0 - s) * math.cos(y[0]), math.cos(y[0]), math.sin(y[0])]

    def m_zero(s, y):
        return y[1]
    m_zero.terminal = True
    m_zero.direction = -1

    def run(m0, dense=False):
        return solve_ivp(rhs, [0.0, 1.0], [0.0, m0, 0.0, 0.0], rtol=1e-10, atol=1e-12, method="RK45",
                         dense_output=dense, events=None if dense else m_zero)

    def resid(m0):
        # monotone in m0: too small -> the moment runs out before the tip (negative), too large -> M(1) > 0
        r = run(m0)
        if r.status == 1:
            return -(1.0 - r.t[-1]) - 1e-15
        return r.y[1, -1]

    m0 = brentq(resid, 0.0, 0.5 + 1e-9, xtol=1e-14)
    sol = run(m0, dense=n_out > 0)
    phi, _, x, z = sol.y[:, -1]
    out = dict(tip_drop=float(z), tip_x=float(x), tip_angle_deg=math.degrees(phi),
               chord_angle_deg=math.degrees(math.atan2(z, x)), m0=float(m0))
    if n_out:
        s = np.linspace(0, 1, n_out)
        out["s"], out["phi"] = s, sol.sol(s)[0]
    return out


def elastica(lam):
    """Linear (Kirchhoff) heavy elastica for lambda = W L^3 / G. Drops/coords are over L."""
    return _elastica("lin", float(lam))


def elastica_cubic(mu):
    """Same strip with the cross-spring law M = K3 kappa^3, mu = W L^5 / K3."""
    return _elastica("cubic", float(mu))


def lambda_for_chord(angle_deg=ASTM_ANGLE_DEG):
    """lambda at which the tip chord makes `angle_deg` with the horizontal (ASTM D1388 fixed-angle test)."""
    return brentq(lambda l: elastica(l)["chord_angle_deg"] - angle_deg, 1e-3, 500.0, xtol=1e-12)


def bending_length_ratio(angle_deg=ASTM_ANGLE_DEG):
    """c / O from the exact elastica (ASTM D1388 uses 0.5 at 41.5 deg)."""
    return lambda_for_chord(angle_deg) ** (-1.0 / 3.0)


def peirce_ratio(angle_deg):
    """Peirce's 1930 closed-form approximation c / O = (cos(theta/2) / (8 tan theta))^(1/3)."""
    t = math.radians(angle_deg)
    return (math.cos(t / 2) / (8 * math.tan(t))) ** (1.0 / 3.0)


def flexural_rigidity(c_m, areal_mass_kg_m2):
    """G = W c^3 [N*m], W = areal mass * g."""
    return areal_mass_kg_m2 * G_STD * c_m ** 3


def bending_length(G, areal_mass_kg_m2):
    return (G / (areal_mass_kg_m2 * G_STD)) ** (1.0 / 3.0)


def tip_drop(G, areal_mass_kg_m2, L):
    """Predicted tip drop [m] of a strip of overhang L clamped horizontally (exact elastica)."""
    return elastica(areal_mass_kg_m2 * G_STD * L ** 3 / G)["tip_drop"] * L


# ----------------------------------------------------------------------------------------------- mapping
def strip_mesh(L, b, h, clamp_cols=2, pattern="alt"):
    """Regular triangulated strip: x in [-clamp_cols*h, L], y in [0, b]. Returns uv (n,2), tris, clamp idx, tip idx."""
    nx = int(round(L / h))
    ny = max(1, int(round(b / h)))
    xs = np.linspace(-clamp_cols * h, L, nx + clamp_cols + 1)
    ys = np.linspace(0.0, b, ny + 1)
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    uv = np.c_[X.ravel(), Y.ravel()]
    idx = np.arange(len(uv)).reshape(len(xs), len(ys))
    tris = []
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            a, bb, c, d = idx[i, j], idx[i + 1, j], idx[i + 1, j + 1], idx[i, j + 1]
            if pattern == "same" or (i + j) % 2 == 0:  # "alt": alternate diagonals, no preferred shear
                tris += [(a, bb, c), (a, c, d)]
            else:
                tris += [(a, bb, d), (bb, c, d)]
    tris = np.array(tris, int)
    clamp = np.nonzero(uv[:, 0] <= 1e-9)[0]
    tip = idx[-1]
    return uv, tris, clamp, tip


def bend_pairs(tris):
    """Opposite-vertex pairs across interior edges, exactly as sim_xpbd.Cloth builds them."""
    E = np.sort(np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
    _, inv = np.unique(E, axis=0, return_inverse=True)
    opp = np.concatenate([tris[:, 2], tris[:, 0], tris[:, 1]])
    d = {}
    for k, e in enumerate(inv.reshape(-1)):
        d.setdefault(int(e), []).append(int(opp[k]))
    return np.array([v for v in d.values() if len(v) == 2], int).reshape(-1, 2)


def mesh_bend_moment(uv, tris, direction=(1.0, 0.0)):
    """S [m^4] = sum over bend pairs of (dx^8 / d0^2) / area, dx = offset along `direction` (the strip axis)."""
    B = bend_pairs(tris)
    D = uv[B[:, 1]] - uv[B[:, 0]]
    u = np.asarray(direction, float) / np.linalg.norm(direction)
    dx = D @ u
    d0 = np.linalg.norm(D, axis=1)
    e1 = uv[tris[:, 1]] - uv[tris[:, 0]]
    e2 = uv[tris[:, 2]] - uv[tris[:, 0]]
    A = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]).sum()
    return float(np.sum(dx ** 8 / d0 ** 2) / A)


def alpha_from_k3(K3, S):
    """bend_alpha [m/N] that gives the cross-spring law M = K3 kappa^3 (K3 in N*m^3 per m width)."""
    return S / (288.0 * K3)


def k3_from_alpha(alpha, S):
    return S / (288.0 * alpha)


def k3_matching(G, areal_mass_kg_m2, L):
    """K3 whose cubic elastica gives the same tip drop as the linear elastica (G) for overhang L (secant match)."""
    W = areal_mass_kg_m2 * G_STD
    target = elastica(W * L ** 3 / G)["tip_drop"]
    def f(lm):
        return elastica_cubic(math.exp(lm))["tip_drop"] - target
    lo = math.log(1e-3)  # drop rises with mu until the strip hangs; bracket the first crossing
    hi = lo + 1.0
    while f(hi) < 0:
        lo, hi = hi, hi + 1.0
        if hi > 30:
            raise ValueError("no cross-spring law reaches this tip drop")
    mu = math.exp(brentq(f, lo, hi, xtol=1e-12))
    return W * L ** 5 / mu


def cubic_vs_linear_band(G, areal_mass_kg_m2, L_match, lengths):
    """Tip drop (over L) of the linear material and of the cross-spring calibrated at L_match, for other lengths."""
    W = areal_mass_kg_m2 * G_STD
    K3 = k3_matching(G, areal_mass_kg_m2, L_match)
    rows = []
    for L in lengths:
        lin = elastica(W * L ** 3 / G)["tip_drop"]
        cub = elastica_cubic(W * L ** 5 / K3)["tip_drop"]
        rows.append(dict(L=L, linear=lin, cross_spring=cub, rel_err=(cub - lin) / lin))
    return rows


# ----------------------------------------------------------------------------------------------- quadratic bending
def hinges(tris):
    """Interior edges as stencils (x0, x1 = shared edge, x2, x3 = opposite vertices)."""
    E = np.sort(np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
    _, inv = np.unique(E, axis=0, return_inverse=True)
    opp = np.concatenate([tris[:, 2], tris[:, 0], tris[:, 1]])
    ed = np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    d = {}
    for k, e in enumerate(inv.reshape(-1)):
        d.setdefault(int(e), []).append((int(ed[k, 0]), int(ed[k, 1]), int(opp[k])))
    H = [(v[0][0], v[0][1], v[0][2], v[1][2]) for v in d.values() if len(v) == 2]
    return np.array(H, int).reshape(-1, 4)


def _cot(u, v):
    return np.einsum("ij,ij->i", u, v) / np.linalg.norm(np.cross(u, v), axis=1)


def quadratic_bending(rest, H, tris=None):
    """Isometric quadratic bending (Bergou, Wardetzky, Harmon, Zorin, Grinspun 2006, "A quadratic bending model for
    inextensible surfaces", SGP), flat rest state. Per hinge K = sum_i c_i x_i (vector, zero when flat) and the
    energy is (G/2) * k_hat * |K|^2 with k_hat = 1 / (A0 + A1) [1/m^2]. (Bergou et al. write 3/(A0+A1) for their
    curvature normalisation; for (G/2) kappa^2 per area the factor is 1, checked against an exact cylinder by
    `cylinder_energy_ratio`.) With `tris` the boundary hinges get the area of the boundary edges they stand in for. Returns c (m,4), k_hat (m,).
    `rest` is (n,2) or (n,3) rest positions."""
    P = np.c_[rest, np.zeros(len(rest))] if rest.shape[1] == 2 else np.asarray(rest, float)
    x0, x1, x2, x3 = (P[H[:, k]] for k in range(4))
    e0, e1, e2, e3, e4 = x1 - x0, x2 - x0, x3 - x0, x2 - x1, x3 - x1
    c01, c02 = _cot(e0, e1), _cot(e0, e2)
    c03, c04 = _cot(-e0, e3), _cot(-e0, e4)
    c = np.c_[c03 + c04, c01 + c02, -c01 - c03, -c02 - c04]
    A0 = 0.5 * np.linalg.norm(np.cross(e0, e1), axis=1)
    A1 = 0.5 * np.linalg.norm(np.cross(e0, e2), axis=1)
    k_hat = 1.0 / (A0 + A1)
    if tris is not None:
        # free boundary: a triangle's area is shared by its interior edges only, so boundary rows are not soft
        ni = np.zeros(len(tris))
        key = {}
        for q, t in enumerate(tris):
            for a, b in ((0, 1), (1, 2), (2, 0)):
                key.setdefault(tuple(sorted((t[a], t[b]))), []).append(q)
        for v in key.values():
            if len(v) == 2:
                ni[v] += 1
        tA = [key[tuple(sorted((i0, i1)))] for i0, i1 in H[:, :2]]
        share = np.array([sum(3.0 / ni[q] for q in qq) / 2.0 for qq in tA])
        k_hat = k_hat * share
    return c, k_hat


def bending_energy(X, H, c, k_hat, G):
    K = np.einsum("hk,hkd->hd", c, X[H])
    return 0.5 * G * float(np.sum(k_hat * np.einsum("hd,hd->h", K, K)))


def cylinder_energy_ratio(h, kappa=10.0, L=0.10, b=0.04):
    """Bend the flat strip isometrically onto a cylinder of curvature kappa; return discrete energy / continuum
    energy (G/2) kappa^2 * area, using only the interior so boundary hinges do not bias it. 1.0 = consistent."""
    uv, tris, _, _ = strip_mesh(L, b, h, clamp_cols=0)
    H = hinges(tris)
    c, kh = quadratic_bending(uv, H, tris)
    s = uv[:, 0]
    X = np.c_[np.sin(kappa * s) / kappa, uv[:, 1], (1 - np.cos(kappa * s)) / kappa]
    Ed = bending_energy(X, H, c, kh, 1.0)
    return Ed / (0.5 * kappa ** 2 * L * b)


def _colour_stencils(S, n):
    col = np.full(len(S), -1, np.int32)
    used = [set() for _ in range(n)]
    for k in range(len(S)):
        u = set().union(*(used[v] for v in S[k]))
        c = 0
        while c in u:
            c += 1
        col[k] = c
        for v in S[k]:
            used[v].add(c)
    return col


_WARP_KERNEL = None


def _bend_kernel():
    global _WARP_KERNEL
    if _WARP_KERNEL is None:
        import warp as wp

        @wp.kernel
        def k_bend_q(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), H: wp.array(dtype=wp.vec4i),
                     c: wp.array(dtype=wp.vec4), alpha: wp.array(dtype=float), lam: wp.array(dtype=wp.vec3),
                     start: int):
            k = wp.tid() + start
            i0 = H[k][0]
            i1 = H[k][1]
            i2 = H[k][2]
            i3 = H[k][3]
            cc = c[k]
            C = cc[0] * x[i0] + cc[1] * x[i1] + cc[2] * x[i2] + cc[3] * x[i3]
            den = (w[i0] * cc[0] * cc[0] + w[i1] * cc[1] * cc[1] + w[i2] * cc[2] * cc[2] + w[i3] * cc[3] * cc[3]
                   + alpha[k])
            if den <= 0.0:
                return
            dl = (-C - alpha[k] * lam[k]) / den
            lam[k] = lam[k] + dl
            x[i0] = x[i0] + dl * (w[i0] * cc[0])
            x[i1] = x[i1] + dl * (w[i1] * cc[1])
            x[i2] = x[i2] + dl * (w[i2] * cc[2])
            x[i3] = x[i3] + dl * (w[i3] * cc[3])
        _WARP_KERNEL = k_bend_q
    return _WARP_KERNEL


class QuadraticBending:
    """XPBD constraint for the quadratic bending energy, to run beside sim_xpbd.Cloth: per hinge the vector
    constraint K = sum c_i x_i with compliance alpha_e = 1 / (G k_hat_e) [m/N]. Mesh-independent by construction
    (k_hat carries the 3/A scaling), so G is the measured flexural rigidity [N*m] directly."""

    def __init__(self, cloth, uv, tris, G):
        import warp as wp
        self.cl = cloth
        H = hinges(tris)
        c, kh = quadratic_bending(uv, H, tris)
        G = np.broadcast_to(np.asarray(G, float), (len(H),))
        col = _colour_stencils(H, len(uv))
        o = np.argsort(col, kind="stable")
        H, c, kh, G, col = H[o], c[o], kh[o], G[o], col[o]
        self.ranges = [(int(np.nonzero(col == q)[0][0]), int((col == q).sum())) for q in range(col.max() + 1)]
        dev = cloth.dev
        self.H = wp.array(H.astype(np.int32), dtype=wp.vec4i, device=dev)
        self.c = wp.array(c.astype(np.float32), dtype=wp.vec4, device=dev)
        self.alpha0 = (1.0 / (G * kh)).astype(np.float64)
        self.alpha = wp.zeros(len(H), dtype=float, device=dev)
        self.lam = wp.zeros(len(H), dtype=wp.vec3, device=dev)
        self._dt = None

    def reset(self, dt):
        if dt != self._dt:
            self.alpha.assign((self.alpha0 / dt ** 2).astype(np.float32))
            self._dt = dt
        self.lam.zero_()

    def project(self):
        import warp as wp
        k = _bend_kernel()
        for start, cnt in self.ranges:
            wp.launch(k, cnt, [self.cl.x, self.cl.w, self.H, self.c, self.alpha, self.lam, start], device=self.cl.dev)


def seam_hinges(tris, pid, pairs, flange, X0=None, min_wing=2e-3):
    """Hinges across seams: for each boundary edge (a, b) of a `flange` piece (e.g. a collar) whose seam partners a2, b2
    form a boundary edge of one other piece, the stencil (a, b, wing of a's triangle, wing of that other triangle,
    a2, b2). a, b stand for the seamed edge (the seam ties a2, b2 to them). Returns an (m, 6) int array."""
    from collections import defaultdict
    partner = defaultdict(set)
    for a, b in pairs:
        partner[int(a)].add(int(b))
        partner[int(b)].add(int(a))
    edges = defaultdict(list)
    for t, tr in enumerate(tris):
        for i in range(3):
            a, b = int(tr[i]), int(tr[(i + 1) % 3])
            edges[(min(a, b), max(a, b))].append(int(tr[(i + 2) % 3]))
    bnd = {e: v[0] for e, v in edges.items() if len(v) == 1}
    out = []
    for (a, b), w1 in bnd.items():
        if not flange[pid[a]]:
            continue
        for a2 in partner[a]:
            for b2 in partner[b]:
                e = (min(a2, b2), max(a2, b2))
                if flange[pid[a2]] or pid[a2] != pid[b2] or e not in bnd:
                    continue
                out.append((a, b, w1, bnd[e], a2, b2))
    H = np.array(out, int).reshape(-1, 6)
    if X0 is not None and len(H):
        keep = []
        for a, b, w1, w2, a2, b2 in H:
            e, e2 = X0[b] - X0[a], X0[b2] - X0[a2]
            if np.linalg.norm(e) < 1e-9 or np.linalg.norm(e2) < 1e-9:
                keep.append(False)
                continue
            e, e2 = e / np.linalg.norm(e), e2 / np.linalg.norm(e2)
            r1, r2 = X0[w1] - X0[a], X0[w2] - X0[a2]
            keep.append(np.linalg.norm(r1 - e * (r1 @ e)) > min_wing and np.linalg.norm(r2 - e2 * (r2 @ e2)) > min_wing)
        H = H[np.array(keep, bool)]
    return H


_SEAM_KERNEL = None


def _seam_kernel():
    global _SEAM_KERNEL
    if _SEAM_KERNEL is None:
        import warp as wp

        @wp.kernel
        def k_seam_angle(x: wp.array(dtype=wp.vec3), w: wp.array(dtype=float), H: wp.array(dtype=wp.vec4i),
                         phi0: wp.array(dtype=float), alpha: wp.array(dtype=float), lam: wp.array(dtype=float),
                         start: int):
            k = wp.tid() + start
            i0 = H[k][0]
            i1 = H[k][1]
            i2 = H[k][2]
            i3 = H[k][3]
            e = x[i1] - x[i0]
            le = wp.length(e)
            if le < 1.0e-9:
                return
            eh = e / le
            d2 = x[i2] - x[i0]
            d3 = x[i3] - x[i0]
            t2 = wp.dot(d2, eh) / le
            t3 = wp.dot(d3, eh) / le
            r2 = d2 - eh * wp.dot(d2, eh)
            r3 = d3 - eh * wp.dot(d3, eh)
            l2 = wp.dot(r2, r2)
            l3 = wp.dot(r3, r3)
            if l2 < 1.0e-14 or l3 < 1.0e-14:
                return
            phi = wp.atan2(wp.dot(wp.cross(r2, r3), eh), wp.dot(r2, r3))
            C = phi - phi0[k]
            if C > 3.14159265:
                C = C - 6.2831853
            if C < -3.14159265:
                C = C + 6.2831853
            g3 = wp.cross(eh, r3) / l3
            g2 = -wp.cross(eh, r2) / l2
            g1 = -(t2 * g2 + t3 * g3)
            g0 = (t2 - 1.0) * g2 + (t3 - 1.0) * g3
            den = (w[i0] * wp.dot(g0, g0) + w[i1] * wp.dot(g1, g1) + w[i2] * wp.dot(g2, g2) + w[i3] * wp.dot(g3, g3)
                   + alpha[k])
            if den <= 0.0:
                return
            dl = (-C - alpha[k] * lam[k]) / den
            lam[k] = lam[k] + dl
            x[i0] = x[i0] + dl * w[i0] * g0
            x[i1] = x[i1] + dl * w[i1] * g1
            x[i2] = x[i2] + dl * w[i2] * g2
            x[i3] = x[i3] + dl * w[i3] * g3
        _SEAM_KERNEL = k_seam_angle
    return _SEAM_KERNEL


def crease_hinges(cl, tris, X0, min_deg):
    """Hinges that start folded sharper than min_deg (scalar or per vertex; inf = piece has no crease) keep that fold as
    their rest shape. QuadraticBending and the cross springs both rest flat, so on these hinges the first is switched off
    and the second rests at its starting length. Returns (m, 6) stencils for SeamBending, which holds the start angle."""
    H = hinges(tris)
    X = np.asarray(X0, float)
    x0, x1, x2, x3 = (X[H[:, k]] for k in range(4))
    e = x1 - x0
    e = e / np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-12)
    r2, r3 = x2 - x0, x3 - x0
    r2, r3 = r2 - (r2 * e).sum(1, keepdims=True) * e, r3 - (r3 * e).sum(1, keepdims=True) * e
    opening = np.degrees(np.arctan2(np.linalg.norm(np.cross(r2, r3), axis=1), (r2 * r3).sum(1)))  # 180 = flat
    lim = np.broadcast_to(np.asarray(min_deg, float), (len(X),))[H].max(1)
    H = H[180.0 - opening > lim]
    if not len(H):
        return np.zeros((0, 6), int)
    n = len(X)
    key = lambda a: np.sort(a, 1) @ np.array([n, 1], dtype=np.int64)
    C, kind, rest = cl.Cc.numpy(), cl.Ck.numpy(), cl.Cr.numpy().copy()
    m = (kind == 1) & np.isin(key(C.astype(np.int64)), key(H[:, 2:4].astype(np.int64)))
    rest[m] = np.linalg.norm(X[C[m, 0]] - X[C[m, 1]], axis=1)
    cl.Cr.assign(rest)
    if cl.qbend is not None:
        cl.qbend.alpha0[np.isin(key(cl.qbend.H.numpy()[:, :2].astype(np.int64)), key(H[:, :2].astype(np.int64)))] = 1e20
    return np.c_[H, H[:, :2]]


class SeamBending:
    """Bending across a seam with a REST ANGLE, as an XPBD dihedral-angle constraint C = phi - phi0 about the seam edge
    (the junction of a stand collar and its neckline is held by the seam allowance and stitching; plain seam ties are
    free hinges). phi is the signed angle between the two wings' projections perpendicular to the edge, so the constraint
    is invariant to rigid motion of the garment (a first version used a fixed world-frame vector and did not follow the
    posed shoulders). Energy (k/2)(phi - phi0)^2 with k = 3 G l^2 / (A0 + A1) from the flat layout of the two triangles'
    own rest shapes (uv), G in N*m already scaled for the cloth (CLOTH_Q_SCALE) by the caller. phi0 is taken from the
    starting (placed) positions X0 with the other side's edge brought onto (a, b), plus `dtheta_deg`. The rest angle is
    ASSUMED from the placed pattern."""

    def __init__(self, cloth, H6, uv, X0, G, dtheta_deg=0.0, flat=None, crease=None):
        """flat: which hinges rest flat (180 degrees) instead of at their starting angle, one bool per hinge
        crease: [(hinge numbers of one seam, degrees)]: a seam pressed to rest that many degrees off flat, towards the side it already bends to"""
        import warp as wp
        self.cl = cloth
        n = len(H6)
        G, dtheta_deg = np.broadcast_to(np.asarray(G, float), (n,)), np.broadcast_to(np.asarray(dtheta_deg, float), (n,))  # scalar or per hinge
        phi0 = np.zeros(n)
        kk = np.zeros(n)
        self.rest_deg = []
        for q, (a, b, w1, w2, a2, b2) in enumerate(H6):
            l = float(np.linalg.norm(uv[b] - uv[a]))
            A0 = 0.5 * l * np.sqrt(max(np.linalg.norm(uv[w1] - uv[a]) ** 2 - ((np.linalg.norm(uv[w1] - uv[a]) ** 2 - np.linalg.norm(uv[w1] - uv[b]) ** 2 + l * l) / (2 * l)) ** 2, 1e-12))
            A1 = 0.5 * l * np.sqrt(max(np.linalg.norm(uv[w2] - uv[a2]) ** 2 - ((np.linalg.norm(uv[w2] - uv[a2]) ** 2 - np.linalg.norm(uv[w2] - uv[b2]) ** 2 + l * l) / (2 * l)) ** 2, 1e-12))
            kk[q] = 3.0 * G[q] * l * l / (A0 + A1)
            A, B, W1 = X0[a], X0[b], X0[w1]
            A2, B2 = X0[a2], X0[b2]
            e1, e2 = (B - A) / np.linalg.norm(B - A), (B2 - A2) / np.linalg.norm(B2 - A2)
            v, cs = np.cross(e2, e1), float(e2 @ e1)
            vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
            Rm = np.eye(3) + vx + vx @ vx / (1 + cs) if cs > -0.999 else -np.eye(3)
            W2 = A + Rm @ (X0[w2] - A2)
            r2, r3 = W1 - A, W2 - A
            r2, r3 = r2 - e1 * (r2 @ e1), r3 - e1 * (r3 @ e1)
            ph = float(np.arctan2(np.cross(r2, r3) @ e1, r2 @ r3))
            self.rest_deg.append(abs(np.degrees(ph)))
            phi0[q] = ph + np.radians(dtheta_deg[q])
        if flat is not None:
            start, phi0 = phi0, np.where(flat, np.pi, phi0)
            for i, deg in crease or ():                                                # one side for the whole seam: a nearly flat start has no side of its own
                phi0[i] = (1.0 if np.sin(start[i]).sum() >= 0 else -1.0) * (np.pi - np.radians(deg))
        Hs = H6[:, :4]
        col = _colour_stencils(Hs, len(uv))
        o = np.argsort(col, kind="stable")
        Hs, phi0, kk, col = Hs[o], phi0[o], kk[o], col[o]
        self.ranges = [(int(np.nonzero(col == q)[0][0]), int((col == q).sum())) for q in range(col.max() + 1)]
        dev = cloth.dev
        self.H = wp.array(Hs.astype(np.int32), dtype=wp.vec4i, device=dev)
        self.phi0 = wp.array(phi0.astype(np.float32), dtype=float, device=dev)
        self.alpha0 = 1.0 / kk
        self.alpha = wp.zeros(n, dtype=float, device=dev)
        self.lam = wp.zeros(n, dtype=float, device=dev)
        self._dt = None
        self.n = n

    def reset(self, dt):
        if dt != self._dt:
            self.alpha.assign((self.alpha0 / dt ** 2).astype(np.float32))
            self._dt = dt
        self.lam.zero_()

    def project(self):
        import warp as wp
        k = _seam_kernel()
        for start, cnt in self.ranges:
            wp.launch(k, cnt, [self.cl.x, self.cl.w, self.H, self.phi0, self.alpha, self.lam, start],
                      device=self.cl.dev)


def step_with_bending(cl, bend, dt, iters=20, g=-G_STD, damp=0.99, stretch_alpha=1e-9, compress_alpha=1e-9):
    """One time step built from sim_xpbd's own kernels (predict, stretch Gauss-Seidel, velocity) with the
    quadratic bending constraint in place of the cross springs (their compliance set huge, so they are inert)."""
    import warp as wp
    from . import sim_xpbd as sx
    n = cl.n
    wp.launch(sx.k_predict, n, [cl.x, cl.v, cl.w, cl.xp, wp.vec3(0, 0, g), dt, damp], device=cl.dev)
    a_s, a_c, a_b = stretch_alpha / dt ** 2, compress_alpha / dt ** 2, 1e30
    cl.lam.zero_()
    bend.reset(dt)
    for _ in range(iters):
        for start, cnt in cl.colour_ranges:
            wp.launch(sx.k_dist_gs, cnt, [cl.x, cl.w, cl.Cc, cl.Cr, cl.Ck, cl.lam, start, a_s, a_b, 1e30, a_c, 0.0,
                                          cl.Cs], device=cl.dev)
        bend.project()
    wp.launch(sx.k_vel, n, [cl.x, cl.xp, cl.v, dt, 3.0], device=cl.dev)


# ----------------------------------------------------------------------------------------------- virtual test
def virtual_cantilever(bend_alpha, L=0.05, b=0.02, h=0.005, areal_mass=0.9, dt=1.0 / 480, iters=4, t_end=1.0,
                       damp=0.98, stretch_alpha=1e-9, compress_alpha=1e-9, tol=2e-7, device="cpu", log=None):
    """Run sim_xpbd.Cloth AS IT IS (cross-spring bending, `bend_alpha`) on a clamped strip. Finding: the tip
    drop barely moves with bend_alpha from 1e-9 to 1e-1 and the strip hangs: the cross-spring constraint gradient
    has no out-of-plane component at the flat state, so XPBD cannot hold a cantilever. Returns tip drop [m]."""
    from .sim_xpbd import Cloth
    uv, tris, clamp, tip = strip_mesh(L, b, h)
    X = np.c_[uv, np.zeros(len(uv))]
    bV = np.array([[0.0, 0.0, -50.0], [1.0, 0.0, -50.0], [0.0, 1.0, -50.0]])  # collision body far away
    bF = np.array([[0, 1, 2]])
    quiet = log or (lambda *a, **k: None)
    cl = Cloth(X, uv, tris, np.zeros(len(uv), int), np.zeros((0, 2), int), bV, bF, density=areal_mass,
               device=device, log=quiet)
    cl.pin(clamp)
    t0 = time.time()
    steps = int(round(t_end / dt))
    prev = None
    k = 0
    for k in range(steps):
        cl.step(dt, iters=iters, g=-G_STD, damp=damp, stretch_alpha=stretch_alpha, bend_alpha=bend_alpha,
                compress_alpha=compress_alpha, self_r=0.0, thick=0.0, mu=0.0, pair_collide=False)
        if k % 20 == 19:
            z = -float(cl.positions()[tip, 2].mean())
            if prev is not None and abs(z - prev) < tol:
                break
            prev = z
    P = cl.positions()
    return dict(tip_drop=-float(P[tip, 2].mean()), steps=k + 1, seconds=time.time() - t0, n=len(uv))


def static_cantilever(G, L=0.10, b=0.025, h=0.005, areal_mass=0.9, Et=4.0e4, load_steps=8, tol=1e-9,
                      pattern="alt"):
    """Reference equilibrium of the SAME discrete model (quadratic bending + edge springs of stiffness Et [N/m])
    by Newton's method with load continuation (sparse direct solve, float64). Isolates discretisation error from
    XPBD iteration error. Returns dict(tip_drop [m], newton_iters)."""
    import scipy.sparse as sp
    import scipy.sparse.linalg as spl
    uv, tris, clamp, tip = strip_mesh(L, b, h, pattern=pattern)
    n = len(uv)
    H = hinges(tris)
    c, kh = quadratic_bending(uv, H, tris)
    E = np.unique(np.sort(np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1), axis=0)
    e0 = np.linalg.norm(uv[E[:, 0]] - uv[E[:, 1]], axis=1)
    a = uv[tris[:, 1]] - uv[tris[:, 0]]
    bb = uv[tris[:, 2]] - uv[tris[:, 0]]
    A = 0.5 * np.abs(a[:, 0] * bb[:, 1] - a[:, 1] * bb[:, 0])
    mass = np.zeros(n)
    for k in range(3):
        np.add.at(mass, tris[:, k], A * areal_mass / 3)
    free = np.ones(n, bool)
    free[clamp] = False
    dof = np.flatnonzero(np.repeat(free, 3))
    # constant bending Hessian: G kh c_a c_b I3
    rows, cols, vals = [], [], []
    for a_ in range(4):
        for b_ in range(4):
            for d in range(3):
                rows.append(3 * H[:, a_] + d)
                cols.append(3 * H[:, b_] + d)
                vals.append(G * kh * c[:, a_] * c[:, b_])
    Kb = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(3 * n, 3 * n))
    ks = Et * np.ones(len(E))
    X = np.c_[uv, np.zeros(n)]
    it_total = 0
    for step in range(1, load_steps + 1):
        g = G_STD * step / load_steps
        for _ in range(50):
            d = X[E[:, 0]] - X[E[:, 1]]
            l = np.linalg.norm(d, axis=1)
            f = (ks * (l - e0) / l)[:, None] * d
            grad = np.zeros((n, 3))
            np.add.at(grad, E[:, 0], f)
            np.add.at(grad, E[:, 1], -f)
            grad = grad.ravel() + Kb @ X.ravel()
            grad[2::3] += mass * g
            r = grad[dof]
            if np.linalg.norm(r) < tol * max(1.0, float(np.abs(mass).sum() * g)):
                break
            u = d / l[:, None]
            t = np.maximum(1.0 - e0 / l, 0.0)
            Hs = ks[:, None, None] * (t[:, None, None] * (np.eye(3)[None] - u[:, :, None] * u[:, None, :])
                                      + u[:, :, None] * u[:, None, :])
            ri, ci, vv = [], [], []
            for (p_, q_, sg) in ((0, 0, 1), (1, 1, 1), (0, 1, -1), (1, 0, -1)):
                for d1 in range(3):
                    for d2 in range(3):
                        ri.append(3 * E[:, p_] + d1)
                        ci.append(3 * E[:, q_] + d2)
                        vv.append(sg * Hs[:, d1, d2])
            K = Kb + sp.csr_matrix((np.concatenate(vv), (np.concatenate(ri), np.concatenate(ci))), shape=Kb.shape)
            dx = spl.spsolve(K[dof][:, dof].tocsc(), -r)
            x = X.ravel()
            x[dof] += dx
            X = x.reshape(n, 3)
            it_total += 1
    return dict(tip_drop=-float(X[tip, 2].mean()), newton_iters=it_total, n=n, X=X, uv=uv)


def virtual_cantilever_q(G, L=0.10, b=0.025, h=0.005, areal_mass=0.9, dt=1.0 / 1440, iters=4, t_end=3.0,
                         damp=0.98, tol=2e-8, device="cpu"):
    """Clamped strip on sim_xpbd's kernels + QuadraticBending with flexural rigidity G [N*m]. Returns tip drop [m]."""
    from .sim_xpbd import Cloth
    uv, tris, clamp, tip = strip_mesh(L, b, h)
    X = np.c_[uv, np.zeros(len(uv))]
    bV = np.array([[0.0, 0.0, -50.0], [1.0, 0.0, -50.0], [0.0, 1.0, -50.0]])
    cl = Cloth(X, uv, tris, np.zeros(len(uv), int), np.zeros((0, 2), int), bV, np.array([[0, 1, 2]]),
               density=areal_mass, device=device, log=lambda *a, **k: None)
    cl.pin(clamp)
    bend = QuadraticBending(cl, uv, tris, G)
    t0 = time.time()
    prev, k, calm = None, 0, 0
    for k in range(int(round(t_end / dt))):
        step_with_bending(cl, bend, dt, iters=iters, damp=damp)
        if k % 20 == 19:
            z = -float(cl.positions()[tip, 2].mean())
            calm = calm + 1 if prev is not None and abs(z - prev) < tol else 0
            if calm >= 3:
                break
            prev = z
    return dict(tip_drop=-float(cl.positions()[tip, 2].mean()), steps=k + 1, seconds=time.time() - t0, n=len(uv))


# Calibration of the main sim (Cloth(bending="quadratic") + Cloth.step) at h = 10 mm, dt = 1/960 s, 20 iterations,
# damp 0.95: G_in = CLOTH_Q_SCALE * G. Fitted once at L = 2c (c = 5 cm, L = 10 cm, b = 25 mm, 0.9 kg/m^2) with
# fit_bending_scale(runner=cloth_cantilever), 21 Dec 2026; it then predicts the elastica at lambda 2.0-23.3 within
# 2.5 % without refitting (docs/benchmarks/fabric_calib.md, 21 Dec section). Without it the raw model is 6-30 % soft.
CLOTH_Q_SCALE = 1.367


def cloth_cantilever(G, L=0.10, b=0.025, h=0.01, areal_mass=0.9, dt=1.0 / 960, iters=20, t_end=3.0, damp=0.95,
                     tol=1e-6, device="cpu"):
    """Clamped strip through the MAIN sim: sim_xpbd.Cloth(bending="quadratic", G=G) and Cloth.step (not
    step_with_bending). Stops when the tip moves less than `tol` [m] per 20 steps three times running."""
    from .sim_xpbd import Cloth
    uv, tris, clamp, tip = strip_mesh(L, b, h)
    X = np.c_[uv, np.zeros(len(uv))]
    bV = np.array([[0.0, 0.0, -50.0], [1.0, 0.0, -50.0], [0.0, 1.0, -50.0]])
    cl = Cloth(X, uv, tris, np.zeros(len(uv), int), np.zeros((0, 2), int), bV, np.array([[0, 1, 2]]),
               density=areal_mass, device=device, log=lambda *a, **k: None, bending="quadratic", G=G)
    cl.pin(clamp)
    t0 = time.time()
    prev, k, calm = None, 0, 0
    for k in range(int(round(t_end / dt))):
        cl.step(dt, iters=iters, g=-G_STD, damp=damp, stretch_alpha=1e-9, compress_alpha=1e-9, self_r=0.0, thick=0.0,
                mu=0.0, pair_collide=False)
        if k % 20 == 19:
            z = -float(cl.positions()[tip, 2].mean())
            calm = calm + 1 if prev is not None and abs(z - prev) < tol else 0
            if calm >= 3:
                break
            prev = z
    P = cl.positions()
    return dict(tip_drop=-float(P[tip, 2].mean()), steps=k + 1, seconds=time.time() - t0, n=len(uv), X=P)


def fit_bending_scale(G, areal_mass, L=0.10, b=0.025, h=0.005, rtol=0.01, max_runs=10, runner=None, **sim):
    """Calibration: find the input rigidity G_in = s * G such that the XPBD virtual cantilever (sim_xpbd kernels +
    QuadraticBending, at the given h, dt, iters) has the elastica tip drop of the measured G. Secant in log(s)
    (tip drop falls monotonically with G_in). Returns dict(scale, G_in, target, drop, rel_err, history)."""
    target = tip_drop(G, areal_mass, L)
    hist = []

    def f(ls):
        r = (runner or virtual_cantilever_q)(G * math.exp(ls), L=L, b=b, h=h, areal_mass=areal_mass, **sim)
        hist.append(dict(scale=math.exp(ls), tip_drop=r["tip_drop"], seconds=round(r["seconds"], 2)))
        return math.log(r["tip_drop"] / target)

    # bracket in log(s) with bounded steps, then Illinois false position (robust, few runs)
    x0, f0 = 0.0, f(0.0)
    step = 1.0 if f0 > 0 else -1.0
    x1 = max(-3.0, min(3.0, -2.5 * f0))
    if x1 * step <= 0:
        x1 = step * 0.25
    f1 = f(x1)
    while f1 * f0 > 0 and len(hist) < max_runs:
        if abs(x1) >= math.log(1e3):
            return dict(scale=None, G_in=None, target=target, drop=min(r["tip_drop"] for r in hist), rel_err=None,
                        history=hist, unreachable=True)
        x0, f0 = x1, f1
        x1 = max(-math.log(1e3), min(math.log(1e3), x1 + step * 1.5))
        f1 = f(x1)
    side = 0
    while abs(f1) >= rtol / 2 and f1 * f0 < 0 and len(hist) < max_runs:
        x2 = x1 - f1 * (x1 - x0) / (f1 - f0)
        f2 = f(x2)
        if f2 * f1 < 0:
            x0, f0 = x1, f1
            side = 0
        else:
            side += 1
            if side >= 1:
                f0 *= 0.5
        x1, f1 = x2, f2
    best = min(hist, key=lambda r: abs(r["tip_drop"] / target - 1))
    return dict(scale=best["scale"], G_in=G * best["scale"], target=target, drop=best["tip_drop"],
                rel_err=best["tip_drop"] / target - 1, history=hist, unreachable=False)


def load_fabric_data(path=None):
    import os
    p = path or os.path.join(os.path.dirname(__file__), "fabric_data.json")
    with open(p) as fh:
        return json.load(fh)


# ----------------------------------------------------------------------------------------------- cowhide G band
# 21 Dec 2026: a bending-rigidity band for 1-2 mm cowhide WITHOUT measuring strips. No published bending rigidity of
# 1-2 mm cowhide was readable (Roh 2020 still 403). Route: G = k * E * t^3 / 12 per unit width, where
#   E  = initial tensile modulus of veg-tanned bovine leather, SOURCED: Dietrich et al. 2021, Materials 14:1894,
#        Table 1, 9 veg-tan positions 24.1-53.0 MPa (median 32.1), https://doi.org/10.3390/ma14081894
#   k  = effective-modulus-in-bending factor G / (ITM t^2 / 12), DERIVED from paired measurements on the SAME
#        specimens: Phebe, Thanikaivelan, Krishnaraj, Chandrasekaran 2012, "Factors influencing the seam efficiency
#        of goat nappa leathers", JALCA 107:78-84, Table I (IS 6490 cantilever, G = W (L/2)^3 in mN*mm; initial
#        tensile modulus ITM = force per width per strain in N/mm, i.e. E*t), thickness 0.6 +- 0.1 mm.
#        https://journals.uc.edu/index.php/JALCA/article/download/3387/2638/3858
#   ASSUMED: k transfers from 0.6 mm chrome goat garment nappa to 1-2 mm veg-tan cowhide (both are grain-over-corium
#        collagen networks); the theory check below shows k = 0.24-0.71 is what a beam with a compression modulus
#        7-43 % of the tension modulus gives (bimodular beam), i.e. a fibrous sheet that buckles more easily than it
#        stretches, which is why the plate formula E t^3/12 (k = 1) over-predicts.
PHEBE_2012 = (  # (lot, direction, G mN*mm, ITM N/mm), Table I, means of five leathers per lot
    ("L1", "parallel", 107.2, 8.0), ("L1", "perpendicular", 115.0, 9.2),
    ("L2", "parallel", 112.0, 11.5), ("L2", "perpendicular", 124.0, 11.0),
    ("L3", "parallel", 102.5, 6.9), ("L3", "perpendicular", 96.0, 7.3),
)
PHEBE_T_MM = (0.5, 0.6, 0.7)  # 0.6 +- 0.1 mm as printed
DIETRICH_VEG_E_MPA = (53.0, 24.1, 30.6, 49.4, 38.5, 32.1, 39.9, 28.1, 29.6)  # Table 1, veg-tan L1-L3
COWHIDE_AREAL_MASS_BAND = (0.78, 1.13)  # kg/m^2: 600 kg/m^3 x 1.3 mm (Compte 2022) .. 1130 g/m^2 (Dietrich 2021 L2 back)


def bimodulus_factor(r):
    """Bending stiffness of a rectangular beam whose compression modulus is r times its tension modulus, over the
    homogeneous E t^3/12 (neutral axis shifts to the stiff side): k = 4 r / (1 + sqrt r)^2. Derived here: zero net
    force puts the neutral axis at depth a from the tension face with a^2 = r (t - a)^2, and the moment is
    (E a^3 + r E (t - a)^3) / 3; the test checks it against a numerical integral."""
    return 4.0 * r / (1.0 + math.sqrt(r)) ** 2


def bimodulus_ratio_for(k):
    """Inverse of bimodulus_factor: the compression/tension modulus ratio that gives factor k (0 < k <= 1)."""
    s = math.sqrt(k)
    q = s / (2.0 - s)  # sqrt(r): 2 sqrt(r) / (1 + sqrt(r)) = sqrt(k)
    return q * q


def leather_bending_factor():
    """k = G / (ITM t^2 / 12) from Phebe 2012 Table I. Returns the per-row values at the printed mean thickness and the
    band edges with the +-0.1 mm thickness tolerance (lowest ratio at 0.7 mm, highest at 0.5 mm)."""
    F = [g * 1e-3 / itm for _, _, g, itm in PHEBE_2012]  # G/ITM in mm^2 (mN*mm / (N/mm))
    k = lambda f, t: 12.0 * f / t ** 2
    rows = [dict(lot=l, direction=d, G_mNmm=g, ITM_N_mm=itm, k_at_0_6mm=k(f, 0.6))
            for (l, d, g, itm), f in zip(PHEBE_2012, F)]
    return dict(rows=rows, k_lo=k(min(F), PHEBE_T_MM[2]), k_mid=k(float(np.mean(F)), PHEBE_T_MM[1]),
                k_hi=k(max(F), PHEBE_T_MM[0]), k_rows_lo=k(min(F), 0.6), k_rows_hi=k(max(F), 0.6))


def cowhide_G_band(t_mm, E_mpa=None, k=None):
    """Flexural rigidity per unit width [N*m] of veg-tanned cowhide of thickness t_mm, from sourced E and the
    derived leather bending factor k, no strips measured. Band = (k_lo E_lo, k_hi E_hi) t^3/12; mid = mean-lot k at
    0.6 mm times the median veg-tan E. Also returns the homogeneous-plate ceiling E_hi t^3/12 (k = 1), which no
    leather in the sources reaches. Each input is labelled sourced / derived / ASSUMED."""
    kb = leather_bending_factor()
    E = sorted(DIETRICH_VEG_E_MPA) if E_mpa is None else sorted(E_mpa)
    E_lo, E_hi, E_mid = E[0] * 1e6, E[-1] * 1e6, float(np.median(E)) * 1e6
    k_lo, k_mid, k_hi = (kb["k_lo"], kb["k_mid"], kb["k_hi"]) if k is None else k
    I = (t_mm * 1e-3) ** 3 / 12.0
    return dict(t_mm=t_mm, G_lo=k_lo * E_lo * I, G_mid=k_mid * E_mid * I, G_hi=k_hi * E_hi * I, G_plate_ceiling=E_hi * I,
                k=(k_lo, k_mid, k_hi), E_MPa=(E_lo / 1e6, E_mid / 1e6, E_hi / 1e6),
                labels=dict(E="sourced: Dietrich 2021 Table 1, veg-tan bovine 1.56-1.86 mm, ISO 3376 initial slope",
                            k="derived: Phebe 2012 JALCA 107:78 Table I, G/(ITM t^2/12), t = 0.6 +- 0.1 mm",
                            transfer="ASSUMED: k of 0.6 mm goat nappa holds for 1-2 mm veg-tan cowhide",
                            t="input (thickness of the hide)"))
