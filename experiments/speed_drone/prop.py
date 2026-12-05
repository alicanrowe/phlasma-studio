"""Blade-element / momentum propeller model with tip-Mach effects, tabulated for fast use.

Why: a speed drone lives or dies on the propeller. Static-thrust numbers say nothing about 150 m/s. This solves each blade
station (lift and drag from a thin-airfoil model with stall and a transonic drag rise) against momentum theory with Prandtl
tip loss, then tabulates CT and CP over advance ratio J, tip Mach and pitch/diameter, so a flight solver can look them up.

ASSUMED, NOT MEASURED: airfoil lift slope, zero-lift angle, stall CL, drag polar and the transonic drag rise are generic
thin-section values. The result is calibrated only against the rough shape of published small-prop data (static CT about
0.10 to 0.13 for 5 to 6 in props, zero-thrust advance ratio a bit under pitch/diameter). A thrust-stand run and a tunnel or
GPS-logged run would replace the assumptions; until then the flight judge carries a +-10 percent coefficient uncertainty.
"""
import os

import numpy as np

B = 3                 # blades (the usual 6 in FPV prop)
NS = 24               # radial stations
HUB = 0.16            # hub radius / R
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prop_table.npz")
J_GRID = np.linspace(0.0, 3.0, 61)
M_GRID = np.array([0.25, 0.4, 0.55, 0.65, 0.75, 0.82, 0.9, 0.97, 1.05])
PD_GRID = np.array([0.6, 0.8, 1.0, 1.25, 1.5, 1.8, 2.1, 2.5, 3.0])
A_S = 340.0           # speed of sound used for the tables (m/s); real value enters through Mach


def _chord(x):
    return np.clip(0.165 * (1 - 0.62 * ((x - 0.5) / 0.55) ** 2), 0.06, None)     # c/R, fat mid-blade like a 6 in FPV prop


def _airfoil(alpha, M):
    """thin cambered section: lift slope with Prandtl-Glauert, soft stall, polar with stall and wave drag"""
    beta = np.sqrt(np.clip(1 - np.minimum(M, 0.88) ** 2, 0.08, None))
    a0 = np.radians(2.5)
    cla = 2 * np.pi * 0.85 / beta
    clmax = np.clip(1.15 - 1.6 * np.clip(M - 0.55, 0, None), 0.35, None)
    cl = clmax * np.tanh(cla * (alpha - a0) / clmax)
    over = np.clip(np.abs(alpha - a0) - np.radians(11), 0, None)
    cd = 0.016 + 0.012 * cl ** 2 + 1.6 * np.sin(over) ** 2
    mcr = 0.74 - 0.12 * np.abs(cl)
    cd = cd + 25.0 * np.clip(M - mcr, 0, None) ** 2.2 * (1 + 4 * np.clip(M - 1, 0, None))
    return cl, cd


def solve(J, Mtip, pd):
    """CT, CP for arrays of (J, Mtip, pitch/diameter). Vectorised; CT = T/(rho n^2 D^4), CP = P/(rho n^3 D^5)."""
    J, Mtip, pd = np.broadcast_arrays(np.asarray(J, float), np.asarray(Mtip, float), np.asarray(pd, float))
    shp = J.shape
    J, Mtip, pd = J.ravel()[None, :], Mtip.ravel()[None, :], pd.ravel()[None, :]
    x = np.linspace(HUB, 0.985, NS)[:, None]
    dx = (0.985 - HUB) / (NS - 1)
    # units: R = 1, Omega such that tip speed = 1 (everything relative to tip speed)
    lam = J / np.pi                             # V / (Omega R)
    Vx = lam * np.ones_like(x)
    Vy = x * np.ones_like(lam)
    theta = np.arctan(pd / (np.pi * x))         # pitch P = 2 pi r tan(theta), P = pd * 2R  ->  tan = pd/(pi x)
    c = _chord(x)
    sig = B * c / (2 * np.pi * x)
    ap = np.zeros((NS, J.shape[1]))
    lo = np.zeros((NS, J.shape[1]))
    hi = np.full((NS, J.shape[1]), 2.5)
    for _ in range(46):                          # bisection on the axial induced velocity w
        w = 0.5 * (lo + hi)
        for _ in range(3):
            phi = np.arctan2(Vx + w, Vy * (1 - ap))
            Wr = np.hypot(Vx + w, Vy * (1 - ap))
            M = Mtip * Wr
            cl, cd = _airfoil(theta - phi, M)
            cn = cl * np.cos(phi) - cd * np.sin(phi)
            ct = cl * np.sin(phi) + cd * np.cos(phi)
            f = B / 2 * (1 - x) / (x * np.maximum(np.sin(phi), 1e-3))
            F = np.clip(2 / np.pi * np.arccos(np.clip(np.exp(-np.minimum(f, 30)), 0, 1)), 0.05, 1)
            ap = np.clip(sig * ct / (4 * F * np.maximum(np.sin(phi) * np.cos(phi), 1e-3) + sig * ct), -0.5, 0.9)
        g = 4 * np.pi * x * F * (Vx + w) * w - 0.5 * Wr ** 2 * c * B * cn
        lo = np.where(g < 0, w, lo)
        hi = np.where(g < 0, hi, w)
    dT = 0.5 * Wr ** 2 * c * B * cn
    dQ = 0.5 * Wr ** 2 * c * B * ct * x
    T = dT.sum(0) * dx        # T/(rho Omega^2 R^4) with R=1, tip speed units
    Q = dQ.sum(0) * dx
    # convert: n = Omega/(2 pi), D = 2R:  CT = T/(rho n^2 D^4) = T' (2 pi)^2 / 16 ; CP = 2 pi Q' (2 pi)^2 / 32
    CT = T * (2 * np.pi) ** 2 / 16
    CP = Q * 2 * np.pi * (2 * np.pi) ** 2 / 32
    return CT.reshape(shp), CP.reshape(shp)


def build_table(force=False):
    if os.path.exists(CACHE) and not force:
        return
    JJ, MM, PP = np.meshgrid(J_GRID, M_GRID, PD_GRID, indexing="ij")
    CT, CP = solve(JJ, MM, PP)
    np.savez_compressed(CACHE, CT=CT, CP=CP)


_T = None


def table():
    global _T
    if _T is None:
        build_table()
        d = np.load(CACHE)
        _T = (d["CT"], d["CP"])
    return _T


def _interp(A, j, m, p):
    """trilinear on the (J, Mtip, pd) grid; j, m, p scalars or arrays; clamps at the edges"""
    def idx(g, v):
        v = np.clip(v, g[0], g[-1])
        i = np.clip(np.searchsorted(g, v) - 1, 0, len(g) - 2)
        return i, (v - g[i]) / (g[i + 1] - g[i])
    (i, fi), (k, fk), (l, fl) = idx(J_GRID, j), idx(M_GRID, m), idx(PD_GRID, p)
    out = 0
    for a, wa in ((0, 1 - fi), (1, fi)):
        for b, wb in ((0, 1 - fk), (1, fk)):
            for c_, wc in ((0, 1 - fl), (1, fl)):
                out = out + wa * wb * wc * A[i + a, k + b, l + c_]
    return out


def coeffs(J, Mtip, pd):
    CT, CP = table()
    return _interp(CT, J, Mtip, pd), _interp(CP, J, Mtip, pd)


if __name__ == "__main__":
    build_table(True)
    for pd in (0.7, 1.0, 1.5, 2.0):
        ct0, cp0 = coeffs(0.0, 0.4, pd)
        # zero-thrust J at low Mach
        js = np.linspace(0, 3.0, 300)
        cts = np.array([coeffs(j, 0.4, pd)[0] for j in js])
        j0 = js[np.argmax(cts < 0)] if (cts < 0).any() else float("nan")
        print(f"p/D {pd}: static CT {ct0:.3f} CP {cp0:.3f}  J(CT=0) {j0:.2f}")
