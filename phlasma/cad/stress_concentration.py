"""Elastic stress concentration factors from published fits. Simulation only.
Shoulder fillet on a round shaft, Kt on the nominal stress of the SMALLER diameter d (bending 32 M / (pi d^3), torsion 16 T / (pi d^3)):
Kt = C1 + C2 (2h/D) + C3 (2h/D)^2 + C4 (2h/D)^3, h = (D - d) / 2, with each C = a + b sqrt(h/r) + c h/r (Roark / Pilkey, Peterson's Stress Concentration Factors).
The form is the standard one; amesweb.info prints it with the C3 and C4 terms as (C3 x)^2 and (C4 x)^3, which is a typesetting slip (it would give Kt 1.87 where every other check gives 1.52 to 1.56), so the standard form is used.
Coefficient sets (a, b, c) for C1..C4:
  BENDING_A  read from a 2025 ASEE Midwest paper (peer.asee.org/57831) quoting the handbook, valid 0.25 <= h/r <= 2.0; the extraction lost the square roots, restored by me.
  BENDING_B  read from amesweb.info (Pilkey, Formulas for Stress, Strain and Structural Matrices, 2nd ed. 2005), valid 0.1 <= h/r <= 2.0.
  TORSION    read from amesweb.info and Roark Table 6-1 (same lineage), valid 0.25 <= h/r <= 4.0. Cross-checked against Noda's torsion table (Table 5): on the 34 grid points where both exist the handbook fit is within -4.1 % to +1.7 % of Noda, so unlike bending there is no systematic gap; kt_shoulder_torsion still takes the larger.
The two bending sets differ by up to 0.8 % in Kt at D/d 1.5, r/d 0.15 (1.547 and 1.559; a recalled Shigley power fit gives 1.519, constants unconfirmed), so the band is carried and the larger value is used.
  BENDING_B_HI  2.0 <= h/r <= 20.0, read from Roark's Formulas for Stress and Strain, chapter 6, Table 6-1 case II-2b (a PDF of the chapter, 13 Dec 2026; its low range row and the torsion row equal BENDING_B and TORSION above, so those two are now confirmed against Roark too, though Roark and Pilkey share one lineage, not independent measurements). One source for the high range; the two ranges agree at h/r = 2 to about 1 percent (tested).
  NODA      Noda, Takase, Monda, Int. J. Fatigue 19 (1997) 75-84, Table 4 (body force method, a numerical solution, not a handbook fit). Against it the handbook fits are up to 12.6 % LOW at sharp fillets (2r/D 0.03 to 0.05, h/r 2 to 13) and up to 5.1 % high at blunt ones, over the 52 geometries where both exist; kt_shoulder_bending takes the larger. A 2025 paper by Noda et al. (J. Japan Society for Design Engineering 61(3), abstract read 15 Dec 2026, full text and formula NOT read) states that Peterson's handbook factor errs by up to 15 % in bending, including at very small fillet radii, which agrees with the 12.6 % found here inside the 1997 table; below 2r/D 0.03 (outside that table) the handbook fit may be up to about that much low and no correction is applied. An ASME FEA study reporting up to about 21 % under-estimate in bending was NOT read (its page was blocked).
Not covered: h/r above 20 (bending) or 4 (torsion), axial load, grooves, keyways, press fits. Elastic Kt only: notch sensitivity is not applied here."""
import math

# Noda, Takase, Monda, Int. J. Fatigue 19 (1997) 75-84, Table 4: round bar under bending, body force method (read from the paper's PDF, 13 Dec 2026; the printed table was OCR-read and spot-checked for smooth trends).
# Kt on the nominal stress 32 M / (pi d^3) of the SMALL diameter d; rows 2h/D = (D - d)/D, columns 2rho/D = 2 r / D.
NODA_ETA = (0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
NODA_XI = (0.03, 0.05, 0.1, 0.2, 0.5, 1.0)
NODA_KT = ((2.329, 2.008, 1.691, 1.469, 1.264, 1.177), (2.739, 2.304, 1.875, 1.576, 1.323, 1.193), (3.091, 2.549, 2.034, 1.644, 1.335, 1.189),
           (3.163, 2.576, 2.067, 1.632, 1.307, 1.168), (3.081, 2.494, 2.001, 1.579, 1.270, 1.146), (2.902, 2.352, 1.891, 1.501, 1.227, 1.125),
           (2.667, 2.182, 1.739, 1.418, 1.178, 1.105), (2.390, 1.981, 1.579, 1.324, 1.131, 1.082), (2.059, 1.729, 1.411, 1.225, 1.101, 1.057),
           (1.624, 1.431, 1.229, 1.122, 1.053, 1.026))

BENDING_A = ((0.927, 1.149, -0.086), (0.015, -3.281, 0.837), (0.847, 1.716, -0.506), (-0.790, 0.417, -0.246))
BENDING_B_HI = ((1.232, 0.832, -0.008), (-3.813, 0.968, -0.260), (7.423, -4.868, 0.869), (-3.839, 3.070, -0.600))   # 2.0 <= h/r <= 20.0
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
    """(lowest, highest): two published coefficient sets for h/r 0.25 to 2.0; above 2.0 (to 20.0) only the Roark / Pilkey high range set exists here, so the band collapses to one value"""
    h = (D - d) / 2.0
    if r > 0 and 2.0 < h / r <= 20.0:
        v = _kt(BENDING_B_HI, D, d, r, 2.0, 20.0)
        return v, v
    a = _kt(BENDING_A, D, d, r, 0.25, 2.0)
    b = _kt(BENDING_B, D, d, r, 0.25, 2.0)
    return min(a, b), max(a, b)


def kt_shoulder_bending(D, d, r):
    """conservative: the larger of the handbook fits and, where the geometry lies inside its table, the Noda body force method value.
    On the 52 geometries where both exist the handbook fit is below Noda by up to 12.6 % (sharp fillets, 2r/D 0.03 to 0.05) and above it by up to 5.1 % (blunt fillets)."""
    hi = kt_shoulder_bending_band(D, d, r)[1]
    try:
        return max(hi, kt_shoulder_bending_noda(D, d, r))
    except ValueError:
        return hi


def kt_shoulder_torsion_handbook(D, d, r):
    return _kt(TORSION, D, d, r, 0.25, 4.0)


def kt_shoulder_torsion(D, d, r):
    """the larger of the Roark torsion fit (h/r 0.25 to 4) and, inside its table, the Noda body force value; outside the fit's range the Noda value alone if it applies"""
    vals = []
    for f in (kt_shoulder_torsion_handbook, kt_shoulder_torsion_noda):
        try:
            vals.append(f(D, d, r))
        except ValueError:
            pass
    if not vals:
        raise ValueError("torsion Kt: geometry outside both the handbook fit (h/r 0.25 to 4) and the Noda table")
    return max(vals)

# Same paper, Table 5: round bar under torsion, Kt on 16 T / (pi d^3); same grid.
NODA_KT_TORSION = ((1.663, 1.498, 1.334, 1.221, 1.124, 1.076), (1.858, 1.638, 1.420, 1.270, 1.144, 1.085), (2.011, 1.746, 1.479, 1.297, 1.149, 1.083),
                   (2.025, 1.753, 1.476, 1.288, 1.138, 1.075), (1.977, 1.711, 1.443, 1.262, 1.122, 1.065), (1.893, 1.642, 1.393, 1.229, 1.104, 1.054),
                   (1.782, 1.555, 1.334, 1.190, 1.084, 1.043), (1.649, 1.453, 1.266, 1.148, 1.062, 1.029), (1.489, 1.333, 1.189, 1.101, 1.036, 1.020),
                   (1.287, 1.186, 1.097, 1.044, 1.014, 1.008))


def kt_shoulder_bending_noda(D, d, r):
    """Noda, Takase and Monda (1997) body force method values, cubic interpolation in (2h/D, ln 2rho/D) of their Table 4; raises ValueError outside 2h/D 0.05-0.9 and 2rho/D 0.03-1.0.
    Interpolation uncertainty: leave-one-out on their own grid gives a mean error of about 2 % (worst 8 %), because the grid is coarse."""
    if not (D > d > 0 and r > 0):
        raise ValueError("need D > d > 0 and r > 0")
    eta, xi = (D - d) / D, 2 * r / D
    if not (NODA_ETA[0] <= eta <= NODA_ETA[-1] and NODA_XI[0] <= xi <= NODA_XI[-1]):
        raise ValueError(f"2h/D = {eta:.3f}, 2r/D = {xi:.3f} is outside the Noda table (2h/D 0.05 to 0.9, 2r/D 0.03 to 1.0)")
    return _noda(NODA_KT, eta, xi)


def _noda(table, eta, xi):
    import numpy as np
    from scipy.interpolate import RegularGridInterpolator
    f = RegularGridInterpolator((np.array(NODA_ETA), np.log(np.array(NODA_XI))), np.array(table), method="cubic")
    return float(f((eta, math.log(xi))))


def kt_shoulder_torsion_noda(D, d, r):
    """Noda 1997 Table 5 (torsion), same grid and interpolation as the bending one"""
    if not (D > d > 0 and r > 0):
        raise ValueError("need D > d > 0 and r > 0")
    eta, xi = (D - d) / D, 2 * r / D
    if not (NODA_ETA[0] <= eta <= NODA_ETA[-1] and NODA_XI[0] <= xi <= NODA_XI[-1]):
        raise ValueError(f"2h/D = {eta:.3f}, 2r/D = {xi:.3f} is outside the Noda table (2h/D 0.05 to 0.9, 2r/D 0.03 to 1.0)")
    return _noda(NODA_KT_TORSION, eta, xi)


KEYSEAT_BENDING = (1.426, 0.1643, -0.0019)       # Peterson fit as printed in an ASEE 2013 paper (nemo.asee.org/public/conferences/327/papers/39427): Kt = a + b x + c x^2, x = 0.1 / (r/d)
KEYSEAT_TORSION = (1.953, 0.1434, -0.0021)       # same paper, eq. 3
KEYSEAT_RD = (0.01, 0.05)                        # the paper states no range; this window around the usual r/d = 0.02 is MY choice


def _keyseat(coef, r, d):
    if not (d > 0 and r > 0):
        raise ValueError("need d > 0 and r > 0")
    if not (KEYSEAT_RD[0] <= r / d <= KEYSEAT_RD[1]):
        raise ValueError(f"keyseat fillet r/d = {r / d:.4f} is outside {KEYSEAT_RD[0]} to {KEYSEAT_RD[1]} (the window checked here; the source gives no range)")
    x = 0.1 / (r / d)
    return coef[0] + coef[1] * x + coef[2] * x * x


def kt_keyseat_bending(d, r):
    """Peterson profile (end-milled) keyseat, bending, nominal stress on the gross shaft section. r/d = 0.02 gives 2.20 (Shigley's table: 2.14)"""
    return _keyseat(KEYSEAT_BENDING, r, d)


def kt_keyseat_torsion(d, r):
    """Peterson profile keyseat, torsion. r/d = 0.02 gives 2.62, equal to the 2.62 a lecture set attributes to Peterson. The 3.0 I recalled from Shigley and Roark's 3.4 (a surface value) are not reproduced, so the lower figure is a risk: the paper says Le and Le's FE torsion values are lower still, which would be on the safe side"""
    return _keyseat(KEYSEAT_TORSION, r, d)
