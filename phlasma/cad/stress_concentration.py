"""Elastic stress concentration factors from published fits. Simulation only.
kt_shoulder_bending(D, d, r): round shaft with a shoulder fillet in bending, Kt on the nominal stress of the SMALLER diameter d: Roark / Pilkey (Peterson's Stress Concentration Factors) fit
Kt = C1 + C2 (2h/D) + C3 (2h/D)^2 + C4 (2h/D)^3, h = (D - d) / 2, with
C1 = 0.927 + 1.149 sqrt(h/r) - 0.086 h/r;  C2 = 0.015 - 3.281 sqrt(h/r) + 0.837 h/r;  C3 = 0.847 + 1.716 sqrt(h/r) - 0.506 h/r;  C4 = -0.790 + 0.417 sqrt(h/r) - 0.246 h/r,
valid for 0.25 <= h/r <= 2.0. The coefficients were read from a 2025 ASEE Midwest conference paper (peer.asee.org/57831) that quotes them from the handbook; the extraction lost the square-root
signs and I restored them from the standard form, so they are checked against an independent fit (below) rather than against the handbook page itself.
Independent check: at D/d = 1.5, r/d = 0.15 this gives 1.547 and the Shigley table A-15-9 power fit as I recall it (0.93232 (r/d)^-0.25759) gives 1.519, 1.8 % apart (the recalled constants are NOT confirmed by a source).
Not covered: the range h/r 2 to 20, torsion and axial load, grooves, keyways, press fits. Elastic Kt only: notch sensitivity is not applied by this function."""
import math


def kt_shoulder_bending(D, d, r):
    if not (D > d > 0 and r > 0):
        raise ValueError("need D > d > 0 and r > 0")
    h = (D - d) / 2.0
    hr = h / r
    if not 0.25 <= hr <= 2.0:
        raise ValueError(f"h/r = {hr:.2f} is outside the fit's range 0.25 to 2.0 (h = (D - d)/2 = {h:g} mm, r = {r:g} mm)")
    s = math.sqrt(hr)
    x = 2 * h / D
    c1 = 0.927 + 1.149 * s - 0.086 * hr
    c2 = 0.015 - 3.281 * s + 0.837 * hr
    c3 = 0.847 + 1.716 * s - 0.506 * hr
    c4 = -0.790 + 0.417 * s - 0.246 * hr
    return c1 + c2 * x + c3 * x ** 2 + c4 * x ** 3
