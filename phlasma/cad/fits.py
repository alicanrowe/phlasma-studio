"""ISO 286 limits and fits for sizes up to 120 mm, and ISO 68-1 / 965-1 thread geometry, as closed-form lookups with the numbers written out.

ISO 286-1 (2010): standard tolerance grades IT5 to IT11 by size range (Table 1) and fundamental deviations for the hole letters G, H and shaft letters e, f, g, h, k, m, n, p
(Tables 2 and 3); the tables below were typed from the standard's values for these letters and are pinned by the worked examples in tests/test_fits.py (25 H7/g6, 50 H7/p6, 10 H7/k6,
25 H7/f7, 40 H7/h6, 6 H7/g6). Other letters and sizes above 120 mm are refused, not guessed.
Threads: ISO 68-1 basic profile H = 0.866 P, d2 = d - 0.6495 P, D1 = d - 1.0825 P; external fundamental deviations e, f, g from ISO 965-1 (es = -(50 + 11 P), -(30 + 11 P), -(15 + 11 P) um for P in mm), h = 0;
tensile stress area A_t = pi/4 (d - 0.9382 P)^2 (ISO 898-1, Shigley eq. 8-1). Thread tolerance grades are not tabulated here."""
import math

_RANGES = [(3, 0), (6, 1), (10, 2), (18, 3), (30, 4), (50, 5), (80, 6), (120, 7)]       # upper bound mm -> column
_IT = {5: [4, 5, 6, 8, 9, 11, 13, 15], 6: [6, 8, 9, 11, 13, 16, 19, 22], 7: [10, 12, 15, 18, 21, 25, 30, 35], 8: [14, 18, 22, 27, 33, 39, 46, 54],
       9: [25, 30, 36, 43, 52, 62, 74, 87], 10: [40, 48, 58, 70, 84, 100, 120, 140], 11: [60, 75, 90, 110, 130, 160, 190, 220]}
# um. holes: EI for G, F (H = 0). shafts: es for h (0), g, f, e (negative); ei for k, m, n, p (positive, k for IT5 to IT7)
_HOLE_EI = {"H": [0] * 8, "G": [2, 4, 5, 6, 7, 9, 10, 12], "F": [6, 10, 13, 16, 20, 25, 30, 36]}
_SHAFT_ES = {"h": [0] * 8, "g": [-2, -4, -5, -6, -7, -9, -10, -12], "f": [-6, -10, -13, -16, -20, -25, -30, -36], "e": [-14, -20, -25, -32, -40, -50, -60, -72]}
_SHAFT_EI = {"k": [0, 1, 1, 1, 2, 2, 2, 3], "m": [2, 4, 6, 7, 8, 9, 11, 13], "n": [4, 8, 10, 12, 15, 17, 20, 23], "p": [6, 12, 15, 18, 22, 26, 32, 37]}


def _col(size):
    if not 0 < size <= 120:
        raise ValueError(f"fits: ISO 286 table here covers 0 to 120 mm, not {size}")
    for ub, c in _RANGES:
        if size <= ub:
            return c


def limits(size_mm, zone):
    """(lower, upper) limit in mm of a hole 'H7' or a shaft 'g6' of nominal size_mm. The zone letter case says hole (capital) or shaft (lower case)."""
    c = _col(size_mm)
    letter, grade = zone[0], int(zone[1:])
    if grade not in _IT:
        raise ValueError(f"fits: IT{grade} is not tabulated (IT5 to IT11)")
    it = _IT[grade][c]
    if letter in _HOLE_EI:
        ei = _HOLE_EI[letter][c]
        lo, hi = ei, ei + it
    elif letter == "P" and grade <= 7:          # a hole for a press fit: ES = -ei of shaft p, plus IT(n) - IT(n-1) above 3 mm (ISO 286-1, the special rule for K to ZC)
        hi = -_SHAFT_EI["p"][c] + (it - _IT[grade - 1][c] if c and grade > 5 else 0)
        lo = hi - it
    elif letter in _SHAFT_ES:
        es = _SHAFT_ES[letter][c]
        lo, hi = es - it, es
    elif letter in _SHAFT_EI:
        if letter == "k" and not 4 <= grade <= 7:
            raise ValueError("fits: k is tabulated for IT5 to IT7 only")
        ei = _SHAFT_EI[letter][c]
        lo, hi = ei, ei + it
    else:
        raise ValueError(f"fits: zone letter {letter!r} is not tabulated (H G F P; h g f e k m n p)")
    return size_mm + lo / 1000.0, size_mm + hi / 1000.0


def fit(size_mm, spec):
    """'H7/g6' -> hole and shaft limits, diametral and radial clearance range, and the kind (clearance, transition, interference)"""
    h, s = spec.split("/")
    hl, hh = limits(size_mm, h)
    sl, sh = limits(size_mm, s)
    cmin, cmax = hl - sh, hh - sl                     # diametral: smallest hole - largest shaft, largest hole - smallest shaft
    kind = "clearance" if cmin >= 0 else ("interference" if cmax <= 0 else "transition")
    return {"hole": (hl, hh), "shaft": (sl, sh), "clearance_min_mm": cmin, "clearance_max_mm": cmax, "radial_min_mm": cmin / 2, "radial_max_mm": cmax / 2, "kind": kind,
            "hole_mid_mm": (hl + hh) / 2, "shaft_mid_mm": (sl + sh) / 2}


# ISO 965-1:1998 table 1, external fundamental deviations es in micrometres, read from the standard's public preview (iteh.ai sample PDF).
# pitch: (e, f, g); h is 0.  None where the standard gives no value.
ISO965_ES = {0.2: (None, None, 17), 0.25: (None, None, 18), 0.3: (None, None, 18), 0.35: (None, 34, 19), 0.4: (None, 34, 19), 0.45: (None, 35, 20),
             0.5: (50, 36, 20), 0.6: (53, 36, 21), 0.7: (56, 38, 22), 0.75: (56, 38, 22), 0.8: (60, 38, 24), 1.0: (60, 40, 26), 1.25: (63, 42, 28),
             1.5: (67, 45, 32), 1.75: (71, 48, 34), 2.0: (71, 52, 38), 2.5: (80, 58, 42), 3.0: (85, 63, 48)}


def _es_um(P, cls):
    """Fundamental deviation es (um, negative) from the table; for a pitch not in it, the older approximation -(15+11P) g, -(30+11P) f, -(50+11P) e"""
    if cls == "h":
        return 0.0
    row = ISO965_ES.get(round(P, 3))
    if row is not None:
        v = row["efg".index(cls)]
        if v is not None:
            return -float(v)
    return -{"g": 15 + 11 * P, "f": 30 + 11 * P, "e": 50 + 11 * P}[cls]


def thread(d, pitch, cls="g"):
    """ISO metric thread geometry (mm): basic profile, the tap drill size D1 (the hole as drawn in CAD for a tapped hole), tensile stress area, external fundamental deviation for e, f, g, h"""
    P = float(pitch)
    es = _es_um(P, cls) / 1000.0
    return {"d": d, "P": P, "H": 0.866025 * P, "d2": d - 0.6495 * P, "D1": d - 1.0825 * P, "d3": d - 1.2269 * P, "A_t_mm2": math.pi / 4 * (d - 0.9382 * P) ** 2,
            "es_mm": es, "major_max_mm": d + es, "engagement_ring_per_mm_mm2": math.pi / 4 * (d * d - (d - 1.0825 * P) ** 2)}


BORE = {"clearance": "H11", "H7": "H7", "press": "P7"}          # the class a hole gets for the fit asked for. MY CHOICE: H11 for one that slides with room (the hole of ISO 286's loose running fit H11/c11), P7 to press an h6 pin or a bearing into


def bore(fit, drawn_mm):
    """(class, smallest, largest hole in mm) for a bore drawn at this size, or None: no fit asked for, or a size past the tables"""
    try:
        return (BORE[fit], *limits(drawn_mm, BORE[fit]))
    except (KeyError, ValueError):
        return None
