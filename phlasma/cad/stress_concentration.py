"""Elastic stress concentration factors from published fits. Simulation only.
Shoulder fillet on a round shaft, Kt on the nominal stress of the SMALLER diameter d (bending 32 M / (pi d^3), torsion 16 T / (pi d^3)):
Kt = C1 + C2 (2h/D) + C3 (2h/D)^2 + C4 (2h/D)^3, h = (D - d) / 2, with each C = a + b sqrt(h/r) + c h/r (Roark / Pilkey, Peterson's Stress Concentration Factors).
The form is the standard one; amesweb.info prints it with the C3 and C4 terms as (C3 x)^2 and (C4 x)^3, which is a typesetting slip (it would give Kt 1.87 where every other check gives 1.52 to 1.56), so the standard form is used.
Coefficient sets (a, b, c) for C1..C4:
  BENDING_A  read from a 2025 ASEE Midwest paper (peer.asee.org/57831) quoting the handbook, valid 0.25 <= h/r <= 2.0; the extraction lost the square roots, restored by me.
  BENDING_B  read from amesweb.info (Pilkey, Formulas for Stress, Strain and Structural Matrices, 2nd ed. 2005), valid 0.1 <= h/r <= 2.0.
  TORSION    read from amesweb.info (the same book), valid 0.25 <= h/r <= 4.0; ONE source only, not cross-checked against a second.
The two bending sets differ by up to 0.8 % in Kt at D/d 1.5, r/d 0.15 (1.547 and 1.559; a recalled Shigley power fit gives 1.519, constants unconfirmed), so the band is carried and the larger value is used.
Not covered: h/r above 2 (bending) or 4 (torsion), axial load, grooves, keyways, press fits. Elastic Kt only: notch sensitivity is not applied here."""
import math

BENDING_A = ((0.927, 1.149, -0.086), (0.015, -3.281, 0.837), (0.847, 1.716, -0.506), (-0.790, 0.417, -0.246))
BENDING_B = ((0.947, 1.206, -0.131), (0.022, -3.405, 0.915), (0.869, 1.777, -0.555), (-0.810, 0.422, -0.260))
TORSION = ((0.905, 0.783, -0.075), (-0.437, -1.969, 0.553), (1.557, 1.073, -0.578), (-1.061, 0.171, 0.086))


def _kt(coef, D, d, r, hr_lo, hr_hi):
    if not (D > d > 0 and r > 0):
        raise ValueError("need D > d > 0 and r > 0")
    h = (D - d) / 2.0
    hr = h / r
    if not hr_lo <= hr <= hr_hi:
        raise ValueError(f"h/r = {hr:.2f} is outside the fit's range {hr_lo:g} to {hr_hi:g} (h = (D - d)/2 = {h:g} mm, r = {r:g} mm)")
    s, x = math.sqrt(hr), 2 * h / D
    c = [a + b * s + cc * hr for a, b, cc in coef]
    return c[0] + c[1] * x + c[2] * x ** 2 + c[3] * x ** 3


def kt_shoulder_bending_band(D, d, r):
    """(lowest, highest) of the two published coefficient sets, h/r 0.25 to 2.0 (the narrower range)"""
    a = _kt(BENDING_A, D, d, r, 0.25, 2.0)
    b = _kt(BENDING_B, D, d, r, 0.25, 2.0)
    return min(a, b), max(a, b)


def kt_shoulder_bending(D, d, r):
    """the larger of the two sets (conservative)"""
    return kt_shoulder_bending_band(D, d, r)[1]


def kt_shoulder_torsion(D, d, r):
    return _kt(TORSION, D, d, r, 0.25, 4.0)
