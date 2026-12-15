"""Blade-element-momentum model of a fixed-pitch small propeller, vectorised, with compressibility.

Why it exists: the limit on a very fast quad is not drag alone. The blade tips run out of Mach number first, and a thrust
number from a static-thrust chart says nothing about it. This solves each blade section (Prandtl tip and hub loss, swirl,
Prandtl-Glauert lift, wave-drag rise past Mcr, stall) and integrates thrust and torque.

Geometry is a constant-geometric-pitch blade (tan(beta) = pitch / (2 pi r)), chord peaking near 0.6 R, B blades.
Airfoil is generic thin cambered section, NOT any manufacturer's. Nothing here is fitted to wind-tunnel data; see README.
Units: SI. Returns thrust N, shaft torque N m for arrays of rpm and axial speed.
"""
import numpy as np

A_SOUND = 340.0
RHO = 1.225
IN = 0.0254


def _cl_cd(alpha, mach):
    m = np.minimum(mach, 1.4)
    pg = 1.0 / np.sqrt(1.0 - np.minimum(m, 0.72) ** 2)           # Prandtl-Glauert up to the critical Mach, then lift is lost
    drop = 1.0 / (1.0 + (np.maximum(m - 0.74, 0.0) / 0.10) ** 2)
    a0 = 2 * np.pi * pg * drop
    cl_lin = a0 * (alpha + 0.035)                               # zero-lift angle -2 deg (cambered)
    clmax = 1.25 * drop + 0.05
    cl = clmax * np.tanh(cl_lin / clmax)
    cd = 0.016 + 0.020 * cl ** 2 + 9.0 * np.maximum(m - 0.66, 0.0) ** 2 + 0.25 * np.maximum(m - 1.0, 0.0)
    cd = cd + 1.2 * np.maximum(np.abs(alpha) - 0.26, 0.0) ** 2   # post stall
    return cl, cd


class Prop:
    def __init__(self, d_in, pitch_in, blades=3, ns=18):
        self.R = d_in * IN / 2
        self.pitch = pitch_in * IN
        self.B = blades
        self.d_in, self.pitch_in = d_in, pitch_in
        x = np.linspace(0.18, 1.0, ns + 1)
        self.xm = 0.5 * (x[1:] + x[:-1])
        self.dx = np.diff(x)
        self.r = self.xm * self.R
        self.chord = 0.15 * self.R * np.sin(np.pi * np.clip(self.xm, 0.18, 1.0) ** 0.8 * 0.95) * 1.0 + 0.03 * self.R
        self.beta = np.arctan2(self.pitch, 2 * np.pi * self.r)

    def solve(self, rpm, vx, vin=0.0):
        """rpm, vx arrays of the same shape. vin = in-plane flow (m/s) raising the advancing tip speed. Returns T, Q, mach_tip."""
        rpm, vx = np.broadcast_arrays(np.asarray(rpm, float), np.asarray(vx, float))
        sh = rpm.shape
        om = (rpm * 2 * np.pi / 60.0).reshape(-1, 1)
        V = np.maximum(vx.reshape(-1, 1), 0.01 * om * self.R)      # floor: bisection needs a little inflow; J >= 0.01 is static for our purposes
        r, c, B, R = self.r[None, :], self.chord[None, :], self.B, self.R
        sig = B * c / (2 * np.pi * r)
        lo = np.full((om.shape[0], r.shape[1]), 1e-3)
        hi = np.full_like(lo, np.pi / 2 - 1e-3)

        def parts(phi):
            s, co = np.sin(phi), np.cos(phi)
            ft = B / 2 * (R - r) / (r * np.maximum(s, 1e-4))
            F = 2 / np.pi * np.arccos(np.clip(np.exp(-ft), 0, 1))
            fh = B / 2 * (r - 0.18 * R) / (0.18 * R * np.maximum(s, 1e-4))
            F = np.maximum(F * 2 / np.pi * np.arccos(np.clip(np.exp(-fh), 0, 1)), 1e-3)
            alpha = self.beta[None, :] - phi
            # relative speed solved from the inflow geometry: needs a, a' -> do it in the loop below
            return s, co, F, alpha

        def resid(phi):
            s, co, F, alpha = parts(phi)
            # fixed point for a, a' at this phi (a few passes are enough; the outer bisection finds phi)
            a = np.zeros_like(phi)
            ap = np.zeros_like(phi)
            for _ in range(6):
                W = np.sqrt((V * (1 + a)) ** 2 + (om * r * (1 - ap)) ** 2 + 1e-9)
                cl, cd = _cl_cd(alpha, W / A_SOUND)
                cn, ct = cl * co - cd * s, cl * s + cd * co
                k = sig * cn / (4 * F * np.maximum(s * s, 1e-6))
                kp = sig * ct / (4 * F * np.maximum(s * co, 1e-6))
                a = np.clip(k / (1 - np.minimum(k, 0.95)), -0.5, 6.0)
                ap = np.clip(kp / (1 + kp), -0.5, 0.95)
            f = s * om * r * (1 - ap) - co * V * (1 + a)
            return f, a, ap, W, cn, ct

        for _ in range(48):
            mid = 0.5 * (lo + hi)
            f, *_ = resid(mid)
            neg = f < 0                     # sin(phi) term too small -> raise phi
            lo = np.where(neg, mid, lo)
            hi = np.where(neg, hi, mid)
        phi = 0.5 * (lo + hi)
        f, a, ap, W, cn, ct = resid(phi)
        dT = 0.5 * RHO * W ** 2 * B * c * cn
        dQ = 0.5 * RHO * W ** 2 * B * c * ct * r
        dr = (self.dx * R)[None, :]
        T = (dT * dr).sum(1)
        Q = (dQ * dr).sum(1)
        mtip = (np.sqrt((om[:, 0] * R) ** 2 + V[:, 0] ** 2) + vin) / A_SOUND
        return T.reshape(sh), Q.reshape(sh), mtip.reshape(sh)


def coeffs(prop, rpm, vx):
    n = rpm / 60.0
    T, Q, m = prop.solve(rpm, vx)
    D = 2 * prop.R
    ct = T / (RHO * n ** 2 * D ** 4)
    cp = 2 * np.pi * Q / (RHO * n ** 2 * D ** 5)
    return ct, cp, m


if __name__ == "__main__":
    p = Prop(6.0, 4.0)
    rpm = np.array([15000.0, 20000.0])
    ct, cp, m = coeffs(p, rpm, np.zeros(2))
    print("6x4 static Ct, Cp at 15k, 20k rpm:", ct, cp, "typical published small-prop static Ct 0.10-0.12, Cp 0.04-0.06")
    J = np.linspace(0, 0.8, 9)
    ct, cp, m = coeffs(p, np.full_like(J, 15000.0), J * 250.0 * 2 * p.R)
    print("J", J.round(2)); print("Ct", ct.round(3)); print("Cp", cp.round(3)); print("eta", (J * ct / cp).round(2))
