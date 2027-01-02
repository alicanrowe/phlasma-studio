"""`phlasma cad solid_fatigue`: fatigue of a solid part under repeated load, from quadratic-tet FEA on two meshes. Simulation only, nothing built.

What is judged: n, the factor by which ALL loads could be multiplied before the part reaches the allowed damage in the required cycles (or its fatigue limit, for `life: "infinite"`).

  1. One elastic solution per load case. Each cycle is a path of states, a state is a sum of load cases times factors. The stress at each place is read as static_check reads it
     (solid_common: judged_points, read_peak, judge_peak, finer_at), so the change between two meshes and the measured error band of the FEA carry over unchanged.
  2. Critical plane: at each place every cutting plane (GRID directions and the principal ones) gets two equivalent fully reversed stresses, and the larger one of all planes counts.
       normal stress     s_ar = s_max^(1-m) s_a^m          Walker; the same thing as MIL-HDBK-5's S_eq = S_max (1 - R)^m, which is 2^m s_ar. m = 0.5 is Smith-Watson-Topper.
       shear stress      (t_a + k s_n,max) / (sqrt(1+k^2)+k) x 2      Findley, NACA TN 2924; k is set by the ratio of torsion to bending fatigue strength. t_a is the radius of a circle
                         round the path of the shear vector, so out-of-phase loads are covered.
     Compressive mean stress is never credited (own choice, safe side).
  3. S-N curve at the asked reliability: MIL-HDBK-5G equations with their standard error, an estimate from the tensile strength for steel, or the job's own sourced curve. Strength falls with
     roughness (FKM), size (Shigley) and, for a part weaker than the specimens, with its tensile strength.
  4. Palmgren-Miner over all cycles with the allowed sum 0.3 (FKM) when there is more than one kind; then the curve goes on falling below the fatigue limit.
     The entries of `cycles` are taken in their worst order, so the swing from one to another counts.
  5. Several solids in one file, or a weld: the whole part is also held to the class of the stated joint (stress range at 2e6 cycles, slope 3).
No answer, but a refusal that says what is missing: a material without fatigue data, aluminium for infinite life, lives beyond the tests, sharp inside corners without a radius, a joint without a class,
a load case that a cycle does not mention, a strength or modulus that is not that of the named metal.
Not covered: the local stress of a weld toe, threads, fretting at clamps and press fits, corrosion, temperature, residual stress, cast or printed metal, plastic strain (low-cycle fatigue), crack growth.
Sources, comparisons with tests and their errors: docs/benchmarks/solid_fatigue.md.
"""
import json
import math
import os

import numpy as np

LABEL = "simulation only, nothing built"
KSI = 6.894757
_MIL = "MIL-HDBK-5G vol. 1 (1 Nov 1994), https://archive.org/details/DTIC_ADA295150, "
# log10 N = A - B log10(S_eq - C), S_eq = S_max (1 - R)^m in ksi, best fit to unnotched specimens in axial load; se = standard error of log10 N; R: tested range; n: cycles the tests span;
# sut in ksi as printed. Read from the page images on 2 Jan 2027.
FATIGUE = {
    "6061_T6": {"A": 20.68, "B": 9.84, "C": 0.0, "m": 0.63, "se": 0.48, "R": (-1, 0.5), "n": (1e4, 1e8), "sut": 45, "family": "aluminium", "source": _MIL + "fig. 3.6.2.2.8, p. 3-269, 55 tests"},
    "2024_T4": {"A": 20.83, "B": 9.09, "C": 0.0, "m": 0.52, "se": 0.566, "R": (-1, 0.5), "n": (1e4, 1e8), "sut": 69, "family": "aluminium", "source": _MIL + "fig. 3.2.3.1.8(a), p. 3-108, 134 tests"},
    "2024_T3_sheet": {"A": 11.1, "B": 3.97, "C": 15.8, "m": 0.56, "se": 0.38, "R": (-1, 0.5), "n": (1e4, 1e7), "sut": 72, "family": "aluminium", "source": _MIL + "fig. 3.2.3.1.8(e), p. 3-112, 107 tests"},
    "2014_T6": {"A": 21.49, "B": 9.44, "C": 0.0, "m": 0.67, "se": 0.51, "R": (-1, 0.06), "n": (1e4, 1e8), "sut": 67, "family": "aluminium", "source": _MIL + "fig. 3.2.1.1.8(a), p. 3-57, 127 tests"},
    "7075_T6": {"A": 14.86, "B": 5.80, "C": 0.0, "m": 0.49, "se": 0.41, "R": (-1, 0.4), "n": (1e4, 1e7), "sut": 82, "family": "aluminium", "source": _MIL + "fig. 3.7.4.1.8(d), p. 3-378, 176 tests, sheet"},
    "4340_125ksi": {"A": 14.96, "B": 6.46, "C": 60.0, "m": 0.70, "se": 0.35, "R": (-1, 0), "n": (1e4, 1e7), "sut": 125, "family": "steel", "source": _MIL + "fig. 2.3.1.3.8(a), p. 2-37, only 9 tests"},
    "4340_150ksi": {"A": 10.76, "B": 3.91, "C": 101.0, "m": 0.77, "se": 0.33, "R": (-1, 0), "n": (1e4, 1e7), "sut": 158, "family": "steel", "source": _MIL + "fig. 2.3.1.3.8(c), p. 2-39, only 9 tests"},
    "4340_200ksi": {"A": 9.31, "B": 2.73, "C": 93.4, "m": 0.59, "se": 0.49, "R": (-1, 0.43), "n": (1e4, 1e7), "sut": 208, "family": "steel", "source": _MIL + "fig. 2.3.1.3.8(k), p. 2-47, 26 tests"},
}
_FKM = "FKM guideline as given by McKelvey, Lee and Barkey, J. Fail. Anal. Prev. 12 (2012) 445, https://mbarkey.eng.ua.edu/courses/AEM649/McKelvey-Lee-Barkey-2012.pdf"
ESTIMATE = {"1018_cold_drawn": "steel", "8.8_steel": "steel", "304_annealed": "stainless"}  # materials.py names whose curve is estimated from their tensile strength
LIMIT_SHARE = {"steel": 0.5, "stainless": 0.40 / 0.85}  # fatigue limit / tensile strength in rotating bending: Shigley eq. 6-8; stainless: 0.40 in push-pull (FKM, table 7), here / 0.85
LIMIT_TOP = 700.0          # MPa, Shigley eq. 6-8: above 1400 MPa of tensile strength the limit does not rise any more
F_1000 = 0.77              # MY CHOICE: strength at 1000 cycles / tensile strength: the lowest value read from Shigley's fig. 6-23 in the Oakland ch. 6 solutions (0.77 to 0.9)
AXIAL = 0.85               # Shigley's load factor from rotating bending to push-pull (lifecycle.KC). A mesh does not say which of the two a stress is, so it is used unless the job says loading: bending
COV = 0.08                 # spread of the estimated fatigue limit: C_R = 1 - 0.08 z (the same source as FKM, 0.843 at 97.5 %; Shigley table 6-5, 0.814 at 99 %)
SWT = 0.5                  # Walker's m where the tests give none: Smith-Watson-Topper, "a good choice for general use" (same source)
ROUGH = {"steel": (0.22, 400.0), "stainless": (0.22, 400.0), "aluminium": (0.22, 133.0)}  # FKM a_R and R_m,N,min (table 9); K_R = 1 - a_R lg(Rz) lg(2 Rm / R_m,N,min)
SUPPORT = {"steel": (0.50, 2700.0), "stainless": (0.40, 2400.0), "aluminium": (0.05, 850.0)}  # FKM a_G and b_G (table 10)
RZ = {"polished": 1.0, "ground": 12.0, "machined": 100.0, "cold-drawn": 100.0, "hot-rolled": 200.0, "as-forged": 200.0}  # um: the rough end of the ranges the same source gives (ground 1-12, finished 6.3-100, skins 200)
TORSION = 1 / math.sqrt(3)  # MY CHOICE: torsion / bending fatigue strength, FKM's 0.577 for steel and aluminium; the lowest of common metals in NACA TN 3495 fig. 4 is just over 0.5
MINER_SUM = 0.3            # FKM, for steel and aluminium; failures were seen at sums from 0.15 to 1.06 (same source)
RELIABILITY = 99.0         # MY CHOICE, %
KNEE = 1e6                 # cycles that tests must reach before `endless` is believed: Shigley eq. 6-8 puts the fatigue limit of steel at 1e6
E_OF = {"steel": (180e3, 220e3), "stainless": (180e3, 220e3), "aluminium": (65e3, 80e3)}  # MPa, MY CHOICE: round the values in materials.py and MIL-HDBK-5G; outside it the metal is not what the job calls it
MORE_THAN_NAMED = 1.1      # MY CHOICE: a strength typed beside a material name may be this much above the table; lower is always taken
SKIN_RZ = 200.0            # um, FKM's roughness of a rolled, forged or cast skin. Such a skin is weaker than a cut surface as rough (scale, decarburised steel), so for steel it has to be named
_EN = "nominal stress classes of EN 1993-1-9 as given by Bartsch et al., Steel Construction 13 (2020) 280, https://publikationen.bibliothek.kit.edu/1000136968/136587964"  # opened 2 Jan 2027
JOINT_M, JOINT_N = 3.0, (1e4, 1e8)  # slope of weld classes, and their finite life from 1e4 to 5e6 cycles (_EN, p. 280-281). MY CHOICE: the line goes on falling to 1e8, below any standard; no life for ever
JOINT_TOP = 125.0          # MPa at 2e6 cycles: the highest class of a weld in _EN, tab. 3
JOINT_SD = 0.3             # MY CHOICE: standard deviation of log10 life of a weld class, to go from its 95 % of the parts to a higher share
LEVELS = (90.0, 99.99)
GRID = 200                 # directions over half a sphere, about 10 degrees apart; the principal planes come on top, and the worst two are followed in STEPS (degrees)
STEPS = (6.0, 3.0, 1.5)   # with them it reads at most 1.1 % low and 8.5 % high (circle round the shear path) against 4000 directions on random out-of-phase stress
ROUGH_GRID, ROUGH_LOW = 100, 1.2  # a first look with fewer directions picks the places worth the full grid; it reads at most 13 % low
LAW_KEYS = {"source", "sut_mpa", "family", "points", "R", "walker_m", "std_error_log_life", "survival_pct", "endless"}


def z_of(pct):
    """standard normal quantile of a reliability in %"""
    from scipy.stats import norm
    return float(norm.ppf(pct / 100.0))


def rainflow(series):
    """[(lowest, highest, count)] of a load history, counted by ASTM E1049-85 5.4.4 (rainflow): a range is a whole cycle once the next one is at least as big, and half a cycle when it holds the start"""
    x = [float(v) for v in series]
    turn = []
    for v in x:
        if turn and v == turn[-1]:
            continue
        if len(turn) > 1 and (turn[-1] - turn[-2]) * (v - turn[-1]) > 0:
            turn[-1] = v
        else:
            turn.append(v)
    out, st = [], []
    for v in turn:
        st.append(v)
        while len(st) >= 3:
            X, Y = abs(st[-1] - st[-2]), abs(st[-2] - st[-3])
            if X < Y:
                break
            pair = (min(st[-3], st[-2]), max(st[-3], st[-2]))
            if len(st) == 3:
                out.append((*pair, 0.5))
                del st[0]
            else:
                out.append((*pair, 1.0))
                del st[-3:-1]
    out += [(min(a, b), max(a, b), 0.5) for a, b in zip(st, st[1:])]
    got = {}
    for a, b, c in out:
        got[a, b] = got.get((a, b), 0.0) + c
    return [(a, b, c) for (a, b), c in got.items()]


def closed(series):
    """a repeated history started at its largest value: then rainflow leaves no half cycles open and no cycle between one pass and the next is missed"""
    x = list(series)
    k = max(range(len(x)), key=lambda i: abs(x[i]))
    return x[k:] + x[:k + 1]


def turning(F):
    """[(states (T, C), count)] of one pass of a repeated path F (states, load cases). States on one line: rainflow along it. Else no single order of size exists, so the whole path counts as
    often as the busiest sum of the loads swings: every stress is such a sum, so none has more cycles or a larger one. Swings below 1 % of the largest (MY CHOICE) are left out of that count"""
    d = F - F[0]
    move, x = np.ptp(F, axis=0) > 0, on_line(F)
    if not move.any():
        return [(F, 1.0)]
    if x is not None:
        return [(np.stack([F[int(np.abs(x - hi).argmin())], F[int(np.abs(x - lo).argmin())]]), c) for lo, hi, c in rainflow(closed(x))]
    if len(F) < 4:
        return [(F, 1.0)]
    d = d[:, move] / np.ptp(F[:, move], axis=0)
    C = d.shape[1]
    if C == 2:
        edge = np.roll(d, -1, axis=0) - d
        a = np.unique(np.concatenate([np.arange(0, math.pi, 0.01), (np.arctan2(edge[:, 1], edge[:, 0]) + math.pi / 2) % math.pi]))
        a = (a + np.append(a[1:], a[0] + math.pi)) / 2
        W = np.stack([np.cos(a), np.sin(a)], axis=1)
    else:
        W = np.concatenate([np.eye(C), np.random.default_rng(0).normal(size=(1000, C))])
    most = 1.0
    for x in (d @ W.T).T:
        most = max(most, sum(c for lo, hi, c in rainflow(closed(x)) if hi - lo > 0.01 * np.ptp(x)))
    return [(F, float(round(most)))]


def on_line(F):
    """position of each state along the line that all of them lie on, or None"""
    d = F - F[0]
    if np.linalg.matrix_rank(d, tol=1e-9 * max(np.abs(F).max(), 1e-300)) > 1:
        return None
    x = d @ d[np.abs(d).max(axis=1).argmax()]
    return (x / max(np.ptp(x), 1e-300)).round(12)


def between(entries, infinite):
    """the cycles of a whole life in the worst order of its entries, so with the swings from one entry to another. entries: [([(states, count per time), ...], times)]; infinite: times do not matter.
    Loads that change in step: highest peak with lowest valley, then the next ones; no order makes more cycles that span any given range. Else: the rarest entry takes part, as often as it happens, in a cycle
    through its own states and those of all others, then the next one with the rest, and so on: for any stress that is at least as much (docs/benchmarks/solid_fatigue.md).
    Returns ([(states, count)], True if that adds or widens a cycle)"""
    own = [np.unique(np.concatenate([F for F, _ in todo]), axis=0) for todo, _ in entries]
    both = np.concatenate(own)
    x = on_line(both)
    if infinite:  # a cycle through more states is never milder
        F = np.unique(both, axis=0) if x is None else both[[int(x.argmax()), int(x.argmin())]]
        return [(F, 1.0)], not any(len(F) == len(q) and all((q == f).all(axis=1).any() for f in F) for todo, _ in entries for q, _ in todo)
    out = [(F, c * n) for todo, n in entries for F, c in todo]
    if x is None:
        order, wider = sorted(range(len(entries)), key=lambda i: entries[i][1]), False
        for j, i in enumerate(order[:-1]):
            F = np.unique(np.concatenate([own[q] for q in order[j:]]), axis=0)
            if len(F) > len(own[i]):  # else the others have no state that this entry lacks
                y = on_line(F)
                out.append((F if y is None else F[[int(y.argmax()), int(y.argmin())]], entries[i][1]))
                wider = True
        return out, wider
    x = np.split(x, np.cumsum([len(q) for q in own])[:-1])
    out, ends = [], []
    for (todo, n), y, q in zip(entries, x, own):
        hi, lo = q[int(y.argmax())], q[int(y.argmin())]
        ends.append([float(y.max()), float(y.min()), hi, lo, n])
        once = False
        for F, c in todo:  # one swing from end to end leaves each pass, and comes back below with its best partner
            if not once and np.array_equal(np.unique(F, axis=0), np.unique(np.stack([hi, lo]), axis=0)):
                c, once = c - 1, True
            if c > 1e-9:
                out.append((F, c * n))
    top, low = sorted(([e[0], e[2], e[4]] for e in ends), key=lambda e: -e[0]), sorted(([e[1], e[3], e[4]] for e in ends), key=lambda e: e[0])
    wider = False
    while top and low and top[0][0] > low[0][0]:
        n = min(top[0][2], low[0][2])
        F = np.stack([top[0][1], low[0][1]])
        out.append((F, n))
        wider = wider or not any(np.array_equal(F[0], e[2]) and np.array_equal(F[1], e[3]) for e in ends)
        for q in (top, low):
            q[0][2] -= n
            if q[0][2] <= 1e-9 * n:
                q.pop(0)
    return out, wider


# ---------------------------------------------------------------- strength
class Law:
    """S-N curve in equivalent fully reversed stress (MPa): straight lines in log-log through (N, s)."""

    def __init__(self, N, s, m, family, sut, source, endless, R_top, note=""):
        self.N, self.s = np.asarray(N, float), np.asarray(s, float)
        self.m, self.family, self.sut, self.source, self.endless, self.R_top, self.note = float(m), family, float(sut), source, bool(endless), float(R_top), note

    def scaled(self, f):
        return Law(self.N, self.s * f, self.m, self.family, self.sut, self.source, self.endless, self.R_top, self.note)

    def strength(self, N):
        """stress for a life of N cycles; below the first tested life the first value (never more), at or beyond the last one of an endless curve its limit"""
        return float(np.exp(np.interp(math.log(N), np.log(self.N), np.log(self.s))))

    def log_life(self, log_s, falling=True):
        """ln N at ln stress. falling: the last slope goes on below the curve (Miner's elementary rule, for mixed cycles); else infinite there"""
        x, y = -np.log(self.s), np.log(self.N)
        keep = np.concatenate([[True], np.diff(x) > 1e-12])
        x, y = x[keep], y[keep]
        q = -np.asarray(log_s, float)
        out = np.interp(q, x, y)
        first, last = (y[1] - y[0]) / (x[1] - x[0]), (y[-1] - y[-2]) / (x[-1] - x[-2])
        out = np.where(q < x[0], y[0] + first * (q - x[0]), out)
        return np.where(q > x[-1] + 1e-12, y[-1] + last * (q - x[-1]) if falling else np.inf, out)


def spread(reliability):
    """share of the median strength left at a reliability, by the spread of strength itself. The spread of life says nothing where a curve is flat: moved sideways, a flat line stays where it is"""
    return 1 - COV * max(z_of(reliability), 0.0)


def mil_law(d, reliability=50.0):
    """Law from a MIL-HDBK-5 equation, at a reliability (50 = the best fit as printed): the lower of the curve moved by the spread of life and the one moved by the spread of strength"""
    N = np.geomspace(*d["n"], 60)
    seq = np.minimum(
        d["C"] + 10 ** ((d["A"] - z_of(reliability) * d["se"] - np.log10(N)) / d["B"]), spread(reliability) * (d["C"] + 10 ** ((d["A"] - np.log10(N)) / d["B"])))
    return Law(N, seq * KSI / 2 ** d["m"], d["m"], d["family"], d["sut"] * KSI, d["source"], d["family"] != "aluminium", d["R"][1])


def estimate_law(sut, family, reliability=50.0, loading="axial"):
    """Law of a steel from its tensile strength alone: 1000 cycles at 0.77 Rm, fatigue limit at 1e6 cycles"""
    c = 1 - COV * z_of(reliability)
    top = min(LIMIT_SHARE[family] * sut, LIMIT_TOP) * (AXIAL if loading == "axial" else 1.0)
    return Law([1e3, 1e6], [F_1000 * sut * c, top * c], SWT, family, sut, f"estimated from Rm {sut:g} MPa: fatigue limit {LIMIT_SHARE[family]:.3g} Rm in bending, at most {LIMIT_TOP:g} MPa (Shigley eq. 6-8{'; ' + _FKM if family == 'stainless' else ''})",
               True, 0.5, "an estimate, not tests on this steel")


def joint_law(joint, reliability):
    """Law of a joint from its class: stress range at 2e6 cycles that 95 % of the joints survive. No credit for any mean stress (welding leaves tension in the part)"""
    N = np.geomspace(*JOINT_N, 20)
    low = 10 ** (-JOINT_SD * max(z_of(reliability) - z_of(95.0), 0.0))
    return Law(N, joint["fat_mpa"] / 2 * (2e6 * low / N) ** (1 / JOINT_M), 1.0, "steel", joint["fat_mpa"], f"class {joint['fat_mpa']:g} MPa for {joint['what']!r} ({joint['source']}); {_EN}", False, 1.0,
               "stress range at 2e6 cycles, slope 3, 95 % of the joints moved to the asked share")


def roughness_factor(rz_um, sut, family):
    """FKM K_R"""
    a, low = ROUGH[family]
    return min(1.0, 1 - a * max(math.log10(rz_um), 0.0) * max(math.log10(2 * sut / low), 0.0))


def size_factor(d_mm):
    """Shigley eq. 6-20, round bar in bending; nothing is credited below 7.62 mm, and 254 mm is where its tests end"""
    d = min(d_mm, 254.0)
    return 1.0 if d <= 7.62 else 1.24 * d ** -0.107 if d <= 51 else 1.51 * d ** -0.157


def support_factor(G, sut, family):
    """FKM n_sigma: how much more stress a place may carry because the stress falls with the relative gradient G (1/mm) below the surface"""
    a, b = SUPPORT[family]
    G = np.clip(np.asarray(G, float), 0.0, 100.0)
    return 1 + np.where(G <= 0.1, G * 10 ** -(a - 0.5 + sut / b), np.where(G <= 1, np.sqrt(G), G ** 0.25) * 10 ** -(a + sut / b))


# ---------------------------------------------------------------- stress on planes
def findley_k(ratio=TORSION):
    """Findley's k from torsion / bending fatigue strength: ratio = (1 + k / sqrt(1 + k^2)) / 2"""
    q = 2 * ratio - 1
    return q / math.sqrt(1 - q * q)


def directions(n=GRID):
    """n directions spread evenly over half a sphere (Fibonacci), and the axes and diagonals"""
    i = np.arange(n) + 0.5
    z, a = i / n, math.pi * (1 + 5 ** 0.5) * i
    r = np.sqrt(1 - z * z)
    extra = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 0], [1, -1, 0], [1, 0, 1], [1, 0, -1], [0, 1, 1], [0, 1, -1]], float)
    return np.concatenate([np.stack([r * np.cos(a), r * np.sin(a), z], axis=1), extra / np.linalg.norm(extra, axis=1)[:, None]])


def _on_planes(S, n, m, k, R_top, few=6):
    """equivalent fully reversed stress (P, Q) on planes. S (T, P, 3, 3), n (Q, 3) for all places or (P, Q, 3)"""
    T, P = S.shape[:2]
    if n.ndim == 2:
        t = (S.reshape(-1, 3) @ n.T).reshape(T, P, 3, -1)  # traction on each plane
        sn = np.einsum("tpiq,qi->tpq", t, n, optimize=True)
        N = n.T[None]
    else:
        t = S @ np.swapaxes(n, 1, 2)
        sn = np.einsum("tpiq,pqi->tpq", t, n, optimize=True)
        N = np.swapaxes(n, 1, 2)
    hi, lo = sn.max(axis=0), sn.min(axis=0)
    a = (hi - lo) / 2
    up = np.maximum(hi, 0.0)
    held = np.maximum(a, up * (1 - R_top) / 2)  # beyond the largest tested R the cycle is taken at that R
    normal = np.where(hi > a, up ** (1 - m) * held ** m, a)  # no credit for a compressive mean
    tau = t - sn[:, :, None] * N
    c = (tau.max(axis=0) + tau.min(axis=0)) / 2
    ta = np.sqrt(np.einsum("tpiq,tpiq->tpq", tau - c, tau - c).max(axis=0))  # a circle round the path of the shear vector: any centre gives one that holds it, so this is never too small
    big = 2 / (math.sqrt(1 + k * k) + k)
    shear = big * (ta + k * up)
    if T == 2:
        return np.maximum(normal, shear)
    top = np.argsort(-shear, axis=1)[:, :few]  # the circle is made smaller on the worst planes only; the others keep their first one
    tau, c, r = np.take_along_axis(tau, top[None, :, None], 3), np.take_along_axis(c, top[:, None], 2), np.take_along_axis(ta, top, 1)
    for i in range(12):  # steps towards the farthest point
        d = np.sqrt(np.einsum("tpiq,tpiq->tpq", tau - c, tau - c))
        r = np.minimum(r, d.max(axis=0))
        c = c + (np.take_along_axis(tau, d.argmax(axis=0)[None, :, None], 0)[0] - c) / (i + 2)
    np.put_along_axis(shear, top, big * (r + k * np.take_along_axis(up, top, 1)), 1)
    return np.maximum(normal, shear)


def _around(n, angle):
    """(P, 8, 3): eight directions at `angle` from each of n (P, 3)"""
    a = np.eye(3)[np.abs(n).argmin(axis=1)]
    a = np.cross(n, a)
    a /= np.linalg.norm(a, axis=1)[:, None]
    b, t = np.cross(n, a), np.arange(8) * math.pi / 4
    return math.cos(angle) * n[:, None] + math.sin(angle) * (np.cos(t)[None, :, None] * a[:, None] + np.sin(t)[None, :, None] * b[:, None])


def _own_planes(S, k):
    """for each place the principal planes of its largest state and of its largest change, and the planes of largest Findley shear between them: exact for proportional load"""
    far = np.abs(np.linalg.eigvalsh(S - S[:1])).max(axis=-1).argmax(axis=0)
    P = np.arange(S.shape[1])
    other = np.abs(np.linalg.eigvalsh(S - S[far, P])).max(axis=-1).argmax(axis=0)
    big = np.linalg.eigvalsh(S)[..., 2].argmax(axis=0)
    out = []
    th = 0.5 * math.atan2(1.0, k)
    for A in (S[far, P] - S[other, P], S[big, P]):
        V = np.linalg.eigh(A)[1]
        out += [V[..., i] for i in range(3)]
        for i, j in ((2, 0), (2, 1), (1, 0)):
            for s in (1, -1):
                out += [math.cos(th) * V[..., i] + s * math.sin(th) * V[..., j], math.cos(th) * V[..., j] + s * math.sin(th) * V[..., i]]
    return np.stack(out, axis=1)


def severity(S, m=SWT, k=None, R_top=0.5, n=None, grid=True, fine=True):
    """equivalent fully reversed stress (P,) of one cycle, given as the stress tensors of its states, S (T, P, 3, 3). grid False: the principal planes only, enough when all states are multiples of one"""
    S = np.asarray(S, float)
    k = findley_k() if k is None else k
    n = directions() if n is None else n
    out = np.zeros(S.shape[1])
    step = max(1, int(1.5e6 / (len(S) * len(n))))
    for i in range(0, len(out), step):
        q = S[:, i:i + step]
        v = _on_planes(q, _own_planes(q, k), m, k, R_top).max(axis=1)
        if grid:
            V, P = _on_planes(q, n, m, k, R_top), np.arange(q.shape[1])
            for first in range(2 * fine):  # from the worst two directions in smaller and smaller steps
                j = V.argmax(axis=1)
                at, best = n[j], V[P, j].copy()
                v = np.maximum(v, best)
                for angle in STEPS:
                    N = _around(at, math.radians(angle))
                    W = _on_planes(q, N, m, k, R_top)
                    j = W.argmax(axis=1)
                    up = W[P, j] > best
                    at, best = np.where(up[:, None], N[P, j], at), np.where(up, W[P, j], best)
                v = np.maximum(v, best)
                V[(at @ n.T) ** 2 > math.cos(math.radians(20)) ** 2] = 0.0
            v = np.maximum(v, V.max(axis=1))
        out[i:i + step] = v
    return out


def ceiling(S, m, k, R_top):
    """a value severity never exceeds, without looking at any plane: to leave out places that cannot matter"""
    def size(A):  # no eigenvalue is larger
        return np.sqrt(np.einsum("...ij,...ij->...", A, A))
    a = size(S - (S.max(axis=0) + S.min(axis=0)) / 2).max(axis=0)
    top = size(S).max(axis=0)
    return np.maximum(np.maximum(a, top ** (1 - m) * np.maximum(a, top * (1 - R_top) / 2) ** m), 2 * (a + k * top) / (math.sqrt(1 + k * k) + k))


def use(q, counts, law, D):
    """1 / n at each place: n x the load uses up the damage sum D. q (B, P): equivalent stress of each kind of cycle; counts (B,) cycles of each in the required life, or None for infinite life.
    One kind of cycle: against the strength at that life. More: Miner, with the curve falling on below its limit."""
    q = np.asarray(q, float)
    if counts is None:
        return q.max(axis=0) / law.s[-1]
    c = np.asarray(counts, float)
    if len(c) == 1:
        return q[0] / law.strength(c[0])
    hit = q.max(axis=0) > 0
    out = np.zeros(q.shape[1])
    if not hit.any():
        return out
    lq = np.log(np.maximum(q[:, hit], 1e-300))
    top = lq.max(axis=0)
    hi = top - math.log(law.s[-1]) + 60.0  # ln(1 / n) that is surely enough, and one that is surely too little
    lo = top - math.log(law.s[0]) - 60.0
    for _ in range(60):
        mid = (hi + lo) / 2
        bad = np.exp(np.minimum(np.log(c)[:, None] - law.log_life(lq - mid), 300.0)).sum(axis=0) > D
        lo, hi = np.where(bad, mid, lo), np.where(bad, hi, mid)
    first = lq.max(axis=0) - math.log(law.s[0])  # never above the strength at the first tested life
    out[hit] = np.exp(np.maximum(hi, first))
    return out


# ---------------------------------------------------------------- reading the job
DEFAULT_MIN_FACTOR = 1.3   # MY CHOICE: covers the worst unsafe error against tests, 1.28 on stress (7075-T6 sheet, Kt 4, with support; 1.18 without), on top of the reliability
MAX_KINDS, MAX_STATES = 400, 400
TURN_STEPS = 24            # states of a `rotate` cycle, on a polygon round the circle: reads 0 to 0.9 % high, never low
SUPPORT_DEPTH = 0.15       # MY CHOICE: of the radius, where the fall of the stress below the surface is read; a secant, so never steeper than at the surface
NEAR = 0.25                # MY CHOICE: of the radius: a place this close to one with a support factor, and not more stressed, gets the same one
MAX_SUPPORTED = 400        # places that get a support factor; the others count without one
CORNER_KEY = "corner_radius_mm"
_KEYS = {"name", "geometry", "maxh_mm", "refine", "material", "E_mpa", "nu", "yield_mpa", "values_from", "sut_mpa", "fatigue", "family", "fixes", "load_cases", "cycles", "min_factor", "reliability_pct", "surface", "size_mm",
         "loading", "support", "torsion_ratio", "stress_error_band", "max_mesh_change", "symmetry", "bonded", "joint", "separate_blocks", "deep_support", CORNER_KEY, "grading", "_dir", "kind", "type", "verb", "check", "stage", "out", "note"}
_CYCLE = {"max", "min", "path", "history", "rotate", "with", "case", "count", "note"}


def _bad(text):
    from phlasma.core.jobs import BadJob
    return BadJob("solid_fatigue: " + text)


def _number(d, key, default, lo, hi=math.inf, where=""):
    v = d.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (math.isfinite(v) and lo <= v <= hi):
        raise _bad(f"{where}{key} must be a number from {lo:g}{'' if hi == math.inf else f' to {hi:g}'}, got {v!r}")
    return float(v)


def read_cycles(spec, cases):
    """(list of cycles, each an array (states, cases) of factors; counts or None for infinite life; words for the row)"""
    from . import solid_common as SC
    given = spec["cycles"]
    if not isinstance(given, (list, tuple)):
        raise _bad("cycles must be a list")

    def state(d, where, moving=()):
        SC.known_keys(d, set(cases), where + " (the names of the load cases)")
        gone = [c for c in cases if c not in d and c not in moving]
        if gone:
            raise _bad(f"{where} does not say what {', '.join(map(repr, gone))} does meanwhile: give every load case its factor, 0 if it is off")
        return np.array([_number(d, c, 0.0, -math.inf, where=where + " ") for c in cases])

    def one_case(c, where):
        if c not in cases:
            raise _bad(f"{where}: {c!r} is not a load case; they are {', '.join(cases)}")
        return cases.index(c)
    words, entries = [], []
    for i, cy in enumerate(given):
        at = f"cycles[{i}]"
        SC.known_keys(cy, _CYCLE, "solid_fatigue: " + at)
        how = [k for k in ("max", "path", "history", "rotate") if cy.get(k) is not None]
        if len(how) != 1 or (how[0] == "max") != (cy.get("min") is not None):
            raise _bad(f"{at} needs exactly one of: max and min, path, history, rotate")
        n = cy.get("count")
        if n != "infinite":
            n = _number(cy, "count", None, 1e-9, 1e15, at + ": how often it happens in the whole life, or \"infinite\"; ")
        if cy.get("with") is not None and how[0] in ("max", "path"):
            raise _bad(f"{at}: with goes with history and rotate; in max, min and path give every case its factor")
        if cy.get("case") is not None and how[0] != "history":
            raise _bad(f"{at}: case goes with history")
        if how[0] == "max":
            todo = [(np.stack([state(cy["max"], at + " max"), state(cy["min"], at + " min")]), 1.0)]
        elif how[0] == "path":
            if not isinstance(cy["path"], (list, tuple)) or len(cy["path"]) < 2:
                raise _bad(f"{at}: path needs at least two states")
            todo = turning(np.stack([state(s, f"{at} path[{j}]") for j, s in enumerate(cy["path"])]))
            if len(todo) > 1 or todo[0][1] > 1:
                words.append(f"{at} swings more than once in a pass: {sum(c for _, c in todo):g} cycles each time" + (" by rainflow counting (ASTM E1049)" if len(todo[0][0]) == 2 else
                             ", each taken as large as the whole path, because its loads do not change in step (split it into single cycles for less)"))
        elif how[0] == "rotate":
            pair = cy["rotate"]
            if not isinstance(pair, (list, tuple)) or len(pair) != 2 or pair[0] == pair[1]:
                raise _bad(f"{at}: rotate needs the names of two load cases, the load along x and the same along y")
            turns = [one_case(c, at) for c in pair]
            base = state(cy.get("with") or {}, f"{at} with", pair)
            a = 2 * math.pi * np.arange(TURN_STEPS) / TURN_STEPS
            F = np.repeat(base[None], TURN_STEPS, axis=0)
            F[:, turns[0]] += np.cos(a) / math.cos(math.pi / TURN_STEPS)
            F[:, turns[1]] += np.sin(a) / math.cos(math.pi / TURN_STEPS)
            todo = [(F, 1.0)]
        else:
            h = cy["history"]
            if not isinstance(h, (list, tuple)) or len(h) < 2 or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in h):
                raise _bad(f"{at}: history must be a list of at least two factors of one load case. Several loads that change at different times cannot be counted this way: give their cycles as path")
            k = one_case(cy.get("case", cases[0] if len(cases) == 1 else None), at)
            base = state(cy.get("with") or {}, f"{at} with", (cases[k],))
            todo = []
            for lo, hi, c in rainflow(closed(h)):
                F = np.stack([base, base])
                F[0, k] += hi
                F[1, k] += lo
                todo.append((F, c))
            words.append(f"history of {len(h)} points: {len(todo)} kinds of cycle by rainflow counting (ASTM E1049)")
        for F, c in todo:
            if np.ptp(F, axis=0).max() == 0:
                raise _bad(f"{at} does not change the load, so nothing can tire")
        entries.append((todo, n))
    forever = [n == "infinite" for _, n in entries]
    if any(forever) and not all(forever):
        raise _bad('give every cycle a count, or every cycle "infinite": a mix has no life')
    apart, kinds = SC.flag(spec, "separate_blocks", False, "solid_fatigue"), [(F, 1.0 if forever[0] else c * n) for todo, n in entries for F, c in todo]
    if len(entries) > 1 and apart:
        words.append("the job says that the entries of cycles never follow each other (separate_blocks: true), so the swing from one to another is NOT counted")
    elif len(entries) > 1:
        kinds, wider = between(entries, forever[0])
        if wider:
            words.append("the swings from one entry of cycles to another are counted too, in the worst order; if they never follow each other, set separate_blocks: true")
    out, counts = {}, {}
    for F, n in kinds:
        key = F.tobytes(), F.shape
        out[key], counts[key] = F, counts.get(key, 0.0) + n
    if len(out) > MAX_KINDS or sum(len(F) for F in out.values()) > 2 * MAX_STATES:
        raise _bad(f"more than {MAX_KINDS} kinds of cycle or {2 * MAX_STATES} states: put nearly equal ones together, rounding the ranges up")
    return list(out.values()), None if forever[0] else np.array(list(counts.values())), words


def as_named(spec, mat, name):
    """refuse a strength that the named material does not have"""
    for key, k in (("sut_mpa", "sut"), ("yield_mpa", "sy")):
        if k in mat and isinstance(spec.get(key), (int, float)) and spec[key] > MORE_THAN_NAMED * mat[k]:
            raise _bad(f"{key} {spec[key]:g} MPa is not {name}, which has {mat[k]:g} MPa in materials.py (at most {100 * MORE_THAN_NAMED - 100:.0f} % more is taken). Another steel or temper: leave out material and give E_mpa, nu, yield_mpa, sut_mpa")


def read_joint(spec, family):
    """the joint of the job, checked, or None"""
    from . import solid_common as SC
    j = spec.get("joint")
    if j is None:
        return None
    SC.known_keys(j, {"what", "fat_mpa", "source"}, "solid_fatigue: joint")
    for k, hint in (("what", "what holds the solids together, e.g. transverse butt weld, as welded"), ("source", "where the class was read: standard, table, detail")):
        if not isinstance(j.get(k), str) or len(j[k].strip()) < 8:
            raise _bad(f"joint needs {k}: {hint}")
    if family == "aluminium":
        raise _bad("joint: the weld classes used here are for steel; an aluminium joint is not covered")
    return {**j, "fat_mpa": _number(j, "fat_mpa", None, 10.0, JOINT_TOP, "joint: the stress range at 2e6 cycles, ")}


def read_law(spec, reliability):
    """(Law at the reliability before the part's own factors, tensile strength of the part)"""
    from . import solid_common as SC
    from .materials import MATERIALS
    name, want = spec.get("material"), spec.get("fatigue")
    mat = MATERIALS.get(name, {}) if isinstance(name, str) else {}
    sut = spec.get("sut_mpa", mat.get("sut"))
    if sut is not None:
        sut = _number({"sut_mpa": sut}, "sut_mpa", None, 1.0, 1e4)
    as_named(spec, mat, name)
    loading = spec.get("loading", "axial")
    if loading not in ("axial", "bending"):
        raise _bad(f"loading must be axial or bending, got {loading!r}")
    if want is None:
        want = name if name in FATIGUE else "estimate" if name in ESTIMATE else None
    known = f"Known: {', '.join(FATIGUE)}; \"estimate\" for a steel (with sut_mpa and family); or your own curve {{source, sut_mpa, family, points, R, std_error_log_life or survival_pct}}"
    if want is None:
        raise _bad(f"no fatigue data for this material: give `fatigue`. Nothing is guessed. {known}")
    if isinstance(want, dict):
        where = "solid_fatigue: fatigue"
        SC.known_keys(want, LAW_KEYS, where)
        if not isinstance(want.get("source"), str) or len(want["source"].strip()) < 8:
            raise _bad("fatigue needs a source: where the curve was read")
        fam = want.get("family")
        if fam not in ROUGH:
            raise _bad(f"fatigue family must be one of {', '.join(ROUGH)}, got {fam!r}")
        _number(want, "sut_mpa", None, 1.0, 1e4, "fatigue ")
        m = _number(want, "walker_m", SWT, 0.3, 1.0, "fatigue ")
        R = _number(want, "R", None, -1.0, 0.7, "fatigue ")
        pts = want.get("points")
        if not isinstance(pts, (list, tuple)) or len(pts) < 2 or not all(isinstance(p, (list, tuple)) and len(p) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 for v in p) for p in pts):
            raise _bad("fatigue points must be a list of [cycles, stress amplitude in MPa], at least two")
        N, a = np.array(pts, float).T
        if (np.diff(N) <= 0).any() or (np.diff(a) >= 0).any():
            raise _bad("fatigue points: cycles must rise and stress must fall from one to the next")
        if a[0] * 2 / (1 - R) > want.get("sut_mpa", 0):
            raise _bad("fatigue points: the largest stress of a cycle is above the tensile strength sut_mpa")
        if N[0] < 1e3:
            raise _bad("fatigue points start below 1000 cycles, where stress says little about life")
        if ("std_error_log_life" in want) == ("survival_pct" in want):
            raise _bad("fatigue needs either std_error_log_life (the spread of log10 of the life; points are the median) or survival_pct (the points already hold for that share of the parts)")
        endless = SC.flag(want, "endless", False, where)
        if endless and fam == "aluminium":
            raise _bad("aluminium has no fatigue limit: endless must stay false")
        if endless and pts[-1][0] < KNEE:
            raise _bad(f"endless is not believed: the curve stops at {pts[-1][0]:.3g} cycles, and steels go on falling to {KNEE:g} or later. Give points up to there, or a number of cycles within the tests")
        if "std_error_log_life" in want:
            early = 10 ** (-z_of(reliability) * _number(want, "std_error_log_life", None, 0.01, 2.0, "fatigue "))
            grid = np.unique(np.concatenate([np.geomspace(N[0] * early, N[-1] * (1 if endless else early), 60), N * early]))
            grid = grid[grid <= N[-1] * (1 if endless else early) * (1 + 1e-12)]
            a = np.exp(np.minimum(np.interp(np.log(grid), np.log(N * early), np.log(a)), np.interp(np.log(grid), np.log(N), np.log(a)) + math.log(spread(reliability))))  # as in mil_law
            N = grid
        elif _number(want, "survival_pct", None, 50.0, 99.9999, "fatigue ") < reliability - 1e-9:
            raise _bad(f"the curve holds for {want['survival_pct']:g} % of the parts, the job asks for {reliability:g} %")
        law = Law(N, (2 * a / (1 - R)) ** (1 - m) * a ** m, m, fam, _number(want, "sut_mpa", None, 1.0, 1e4, "fatigue "), want["source"], endless, max(0.5, R))
    elif want == "estimate":
        fam = spec.get("family", ESTIMATE.get(name))
        if fam not in LIMIT_SHARE or sut is None:
            raise _bad("an estimate needs sut_mpa and family: steel or stainless. It is not made for aluminium or other metals: give `fatigue`")
        law = estimate_law(sut, fam, reliability, loading)
    elif isinstance(want, str) and want in FATIGUE:
        law = mil_law(FATIGUE[want], reliability)
    else:
        raise _bad(f"unknown fatigue data {want!r}. {known}")
    if loading == "bending" and want != "estimate":
        raise _bad("loading is only for an estimate; the test curves say how they were loaded")
    if spec.get("family") not in (None, law.family):
        raise _bad(f"family {spec['family']!r} is not that of the fatigue data ({law.family})")
    if mat and mat["steel"] != (law.family != "aluminium"):
        raise _bad(f"the fatigue data are for {law.family}, the material is {name}")
    if sut is None:
        raise _bad("needs sut_mpa, the tensile strength of the part, to compare it with that of the specimens")
    return law, sut


def part_law(law, sut, spec, size):
    """the curve of this part, and its factors {name: (value, why)}"""
    from . import solid_common as SC
    from .lifecycle import SURFACE, SURFACE_11TH
    s = spec.get("surface")
    if s is not None:
        SC.known_keys(s, {"finish", "rz_um"}, "solid_fatigue: surface")
        if ("finish" in s) == ("rz_um" in s):
            raise _bad("surface needs finish or rz_um, and not both")
        if "finish" in s and s["finish"] not in RZ:
            raise _bad(f"surface finish must be one of {', '.join(RZ)}, got {s['finish']!r}")
    finish = (s or {"finish": "machined"}).get("finish")
    rz = RZ[finish] if finish else _number(s, "rz_um", None, 0.01, 1000.0, "surface ")
    if not finish and rz >= SKIN_RZ and law.family != "aluminium":
        raise _bad(f"surface rz_um {rz:g} is a rolled or forged skin, which is weaker than a cut surface as rough: give finish hot-rolled or as-forged, or machine it")
    k = roughness_factor(rz, sut, law.family)
    why = f"{finish or 'cut, not a rolled or forged skin'}, Rz {rz:g} um, FKM" + ("" if s else "; the job does not say, so machined is taken")
    if not finish:
        finish = "machined" if rz >= RZ["machined"] else "ground" if rz >= RZ["ground"] else None  # never better than the finish of that roughness by name
    if finish in SURFACE and law.family != "aluminium":
        ka = min(a * sut ** b for a, b in (q[finish] for q in (SURFACE, SURFACE_11TH) if finish in q))
        if ka < k:
            k, why = ka, why.replace("FKM", "Shigley table 6-2, lower than FKM")
    given = spec.get("size_mm")
    d = _number(spec, "size_mm", None, 0.1) if given is not None else size
    f = {"surface": (k, why), "size": (size_factor(d), f"{d:.3g} mm" + ("" if given is not None else ", from the two smaller sides of the part") + ", Shigley eq. 6-20"),
         "strength": (min(1.0, sut / law.sut), f"Rm {sut:g} MPa, specimens {law.sut:.4g}")}
    return law.scaled(f["surface"][0] * f["size"][0] * f["strength"][0]), f


# ---------------------------------------------------------------- the check
def solve_cases(M, forces, E, nu):
    """displacements for several load vectors on the same supports; leaves M ready for reading stress"""
    from . import solid_fea as SF
    out = []
    if M.basis.N > SF.DIRECT_MAX_DOFS:
        for f in forces:
            M.f = f
            out.append(M.solve(E, nu))
        return out
    from scipy.sparse.linalg import splu
    from skfem.models.elasticity import lame_parameters, linear_elasticity
    M.E, M.nu = float(E), float(nu)
    M.lam, M.mu = lame_parameters(M.E, M.nu)
    M.K = linear_elasticity(M.lam, M.mu).assemble(M.basis).tocsr()
    free = np.setdiff1d(np.arange(M.basis.N), M.D)
    lu = splu(M.K[free][:, free].tocsc())
    M.solver = {"kind": "scipy SuperLU direct"}
    for f in forces:
        u = np.zeros(M.basis.N)
        u[free] = lu.solve(f[free])
        out.append(u)
    M.u = out[-1]
    return out


def balance(M, u, f):
    """size of the support forces that do not balance the load / sum of its nodal forces"""
    r = M.K @ u - f
    return float(np.linalg.norm([f[c::3].sum() + r[M.D][M.D % 3 == c].sum() for c in range(3)]) / max(np.linalg.norm(f.reshape(-1, 3), axis=1).sum(), 1e-300))


def _inward(M, x):
    """directions into the part at places x (3, n) on holes and fillets: across the nearest triangle whose corners all lie on one"""
    from scipy.spatial import cKDTree
    m, hollow = M.mesh, M._sharp()[2]
    fac = M.bfacets[hollow[m.facets[:, M.bfacets]].all(axis=0)]
    if not len(fac):
        return np.zeros((x.shape[1], 3))
    p = m.p[:, m.facets[:, fac]]
    N = np.cross((p[:, 1] - p[:, 0]).T, (p[:, 2] - p[:, 0]).T)
    N *= np.sign(np.einsum("ij,ji->i", N, m.p[:, m.t[:4, m.f2t[0, fac]]].mean(axis=1) - p.mean(axis=1)))[:, None]
    N /= np.maximum(np.linalg.norm(N, axis=1), 1e-300)[:, None]
    near = cKDTree(p.mean(axis=1).T).query(x.T)[1]
    return N[near]


def gradients(M, us, S, x, R):
    """relative stress gradient (1/mm) at places x (3, n) on holes and fillets of radius R: the fall of the largest principal stress over SUPPORT_DEPTH x R below the surface, smallest over the load
    cases that matter there, and at most 2 / R. S (C, n, 3, 3). nan where it cannot be read; 0 in a bore pulled along its axis"""
    G = 2 / R
    deep = x.T + _inward(M, x) * (SUPPORT_DEPTH * R)[:, None]
    deep = np.clip(deep, M.mesh.p.min(axis=1), M.mesh.p.max(axis=1))  # a place on a symmetry plane stays on it
    big = np.linalg.norm(S, axis=(2, 3))
    keep = getattr(M, "u", None)
    for c, u in enumerate(us):
        lam, V = np.linalg.eigh(S[c])
        j = np.abs(lam).argmax(axis=1)
        q = np.arange(len(j))
        e, top = V[q, :, j], lam[q, j]
        M.u, M._nodal = u, None
        for i in np.nonzero(big[c] > 0.1 * big.max(axis=0))[0]:
            try:
                s = float(e[i] @ M.stress_at(deep[i:i + 1])[0] @ e[i])
                G[i] = min(G[i], max((1 - s / top[i]) / (SUPPORT_DEPTH * R[i]), 0.0)) if G[i] == G[i] else np.nan
            except ValueError:  # outside the part: a wall thinner than that, or a rough triangle
                G[i] = np.nan
    M.u, M._nodal = keep, None
    return G


def read_use(M, us, cycles, counts, law, k, D, supported, sut, low, band, grid):
    """as solid_common.read_peak, for v = 1 / n: n x the loads use up the allowed damage at that place. Adds the stress of each load case, and the equivalent stress of every kind of cycle at the worst place"""
    got = [M.judged_points(u) for u in us]
    S = np.stack([np.moveaxis(q["S"], 2, 0) for q in got])  # (C, P, 3, 3)
    J = got[0]
    R = J["R"]
    combine = lambda F, at: np.einsum("tc,cpij->tpij", F, S[:, at], optimize=True)  # noqa: E731
    parts = [slice(i, i + 20000) for i in range(0, S.shape[1], 20000)]
    line = [np.linalg.matrix_rank(F, tol=1e-9 * np.abs(F).max()) < 2 for F in cycles]
    v = use(np.stack([np.concatenate([ceiling(combine(F, at), law.m, k, law.R_top) for at in parts]) for F in cycles]), counts, law, D)
    gain = np.where(J["ok"], 1.25 * (1 + low), 1.05 * (1 + np.where(J["blind"], max(band, 3.0), band)))  # with its band a place below the best may govern. One left out keeps its ceiling: too high, never too low
    order, best, worst, done = np.argsort(-v * gain), 0.0, None, 0
    few = directions(ROUGH_GRID)
    while done < len(order):
        at = order[done:done + 1000]
        at = at[v[at] * gain[at] >= best]
        done += 1000
        if len(at) and not all(line):
            w = use(np.stack([severity(combine(F, at), law.m, k, law.R_top, few, not one, False) for F, one in zip(cycles, line)]), counts, law, D)
            best = max(best, 0.95 * float(w.max()))  # the full grid may miss a little of what this one saw
            v[at] = np.minimum(v[at], ROUGH_LOW * w)
            at = at[v[at] * gain[at] >= best]
            if not len(at):
                continue
        if not len(at):
            break
        q = np.stack([severity(combine(F, at), law.m, k, law.R_top, grid, not one) for F, one in zip(cycles, line)])
        w = use(q, counts, law, D)
        v[at] = w
        if worst is None or w.max() >= best:
            best, worst = float(w.max()), (int(at[w.argmax()]), q[:, w.argmax()])
    n_s = np.ones(len(v))
    if supported and best > 0:
        at = np.nonzero(np.isfinite(R) & (v >= 0.5 * best))[0]
        at = at[np.argsort(-v[at])][:MAX_SUPPORTED]
        if len(at):
            G = gradients(M, us, S[:, at], J["x"][:, at], R[at])
            at, G = at[np.isfinite(G)], G[np.isfinite(G)]
        if len(at):
            n_s[at] = support_factor(G, sut, law.family)
            from scipy.spatial import cKDTree
            by = np.setdiff1d(np.nonzero(v >= 0.5 * best)[0], at)  # places just beside or below them, in the same falling stress
            d, j = cKDTree(J["x"][:, at].T).query(J["x"][:, by].T, k=np.arange(1, min(len(at), 100) + 1))
            fits = (d < NEAR * R[at[j]]) & (v[by][:, None] <= 1.05 * v[at[j]])
            n_s[by] = np.where(fits.any(axis=1), np.where(fits, n_s[at[j]], np.inf).min(axis=1), 1.0)
            v = v / n_s
            i = int(v.argmax())
            worst = i, np.array([severity(combine(F, [i]), law.m, k, law.R_top, grid, not one)[0] for F, one in zip(cycles, line)]) / n_s[i]
    i, q = worst if worst else (int(v.argmax()), np.zeros(len(cycles)))
    if v.max() > v[i] * (1 + 1e-9):  # a place left out keeps its ceiling, which is below the best: it never leads
        raise RuntimeError("solid_fatigue: the worst place was not examined")
    now = {"v": v, "x": J["x"], "ok": J["ok"], "blind": J["blind"], "free": J["free"], "e": J["e"], "S": J["S"], "peak": float(v[i]), "at": J["x"][:, i].tolist()}
    return now, S, {"q": q, "support": float(n_s[i]), "radius": float(R[i])}


def states_of(cycles):
    """the states that can hold the largest von Mises stress: all, or the ends where only one load case changes"""
    F = np.unique(np.concatenate(cycles), axis=0)
    move = np.ptp(F, axis=0) > 0
    return F[[F[:, move][:, 0].argmin(), F[:, move][:, 0].argmax()]] if move.sum() == 1 else F


def fatigue_fe_check(spec, base):
    """fatigue of one part on two meshes. Returns {"name", "pass", "rows", "result"}; bad input raises BadJob. spec: see solid_fatigue."""
    return _check(spec, base)[0]


def _check(spec, base):
    from phlasma.core.jobs import BadJob
    from . import solid_buckling as SB
    from . import solid_common as SC
    from . import solid_fea as SF
    if not isinstance(spec, dict):
        raise _bad("the job must be an object")
    spec = {k: v for k, v in SC.without_private(spec).items() if v is not None}
    SC.known_keys(spec, _KEYS, "solid_fatigue")
    for k in ("geometry", "maxh_mm", "fixes", "load_cases", "cycles"):
        if not spec.get(k):
            raise _bad(f"job needs {k!r}")
    lc = spec["load_cases"]
    if not isinstance(lc, dict) or not all(isinstance(v, (list, tuple)) and v for v in lc.values()):
        raise _bad('load_cases must be {"name": [loads], ...}, each with at least one load')
    cases = list(lc)
    SC.read_lists({"fixes": spec["fixes"]}, "solid_fatigue", ("fixes",), set())
    for c in cases:
        SC.read_lists({"loads": lc[c]}, f"solid_fatigue: load case {c!r}", (), {"select", "force", "pressure"})
        for j, ld in enumerate(lc[c]):
            if ("force" in ld) == ("pressure" in ld):
                raise _bad(f"load case {c!r}: loads[{j}] needs force or pressure, and not both")
            if not np.any(np.asarray(ld.get("force", ld.get("pressure")), float)):
                raise _bad(f"load case {c!r}: loads[{j}] is zero, so it tests nothing")
    cycles, counts, words = read_cycles(spec, cases)
    idle = [c for i, c in enumerate(cases) if not any(F[:, i].any() for F in cycles)]
    if idle:
        raise _bad(f"load case {idle[0]!r} is in no cycle")
    geo = spec["geometry"]
    if isinstance(geo, (str, os.PathLike)):
        geo = os.path.join(base or "", geo)
        if not os.path.isfile(geo):
            raise _bad(f"no such geometry file: {geo}")
    stl = str(geo).lower().endswith(".stl")
    h1 = _number(spec, "maxh_mm", None, 1e-9)
    h2 = _number(spec, "refine", h1 / 1.5, 1e-9)
    if h2 > 0.9 * h1:
        raise _bad("refine must be at most 0.9 x maxh_mm, or the second mesh shows nothing")
    bar = _number(spec, "min_factor", DEFAULT_MIN_FACTOR, 1.0)
    tol = _number(spec, "max_mesh_change", SF.DEFAULT_MESH_CHANGE, 1e-6, SC.MAX_MESH_CHANGE)
    least = SC.STRESS_BAND_FACETS if stl else SC.STRESS_BAND
    band = _number(spec, "stress_error_band", least, least, 10.0)
    low = band if "stress_error_band" in spec else SC.STRESS_BAND_FACETS_SETTLED if stl else SC.STRESS_BAND_SETTLED
    reliability = _number(spec, "reliability_pct", RELIABILITY, *LEVELS)
    ratio = _number(spec, "torsion_ratio", TORSION, 0.5, 0.8)
    radius = _number(spec, CORNER_KEY, None, 0.01) if CORNER_KEY in spec else None
    grading = _number(spec, "grading", 0.3, 0.01, 1.0)
    flags = {k: SC.flag(spec, k, where="solid_fatigue") for k in ("symmetry", "bonded", "deep_support")}

    def one_piece(solids):
        SC.require_bonded(solids, flags["bonded"], "solid_fatigue")
        if solids > 1 and joint is None:
            raise _bad(f"the file holds {solids} solids, and a joint tires long before the metal beside it. Say what joins them: joint: {{what, fat_mpa, source}} with its class from EN 1993-1-9 or IIW "
                       "(stress range at 2e6 cycles), or make them one solid in CAD if they are one piece of metal")
    support = spec.get("support", "none")
    if support not in ("none", "fkm"):
        raise _bad(f'support must be "none" or "fkm", got {support!r}')
    for k in ("E_mpa", "nu", "yield_mpa"):
        if k in spec:
            _number(spec, k, None, -math.inf)
    try:
        E, nu, sy, src = SF.material_props(spec.get("material"), spec.get("E_mpa"), spec.get("nu"), spec.get("yield_mpa"), spec.get("values_from"))
    except (KeyError, TypeError) as e:
        raise _bad(f"unknown material {e}")
    except ValueError as e:
        raise _bad(str(e) if "typed beside" in str(e) else "give a material by name, or E_mpa, nu, yield_mpa and sut_mpa")
    SC.check_material(E, sy, "solid_fatigue")
    if sy is None:
        raise _bad("needs yield_mpa: an S-N curve says nothing about a part that yields")
    if not -1 < nu < 0.5:
        raise _bad(f"nu = {nu:g} is not possible for a solid: it lies between -1 and 0.5")
    law0, sut = read_law(spec, reliability)
    lo, hi = E_OF[law0.family]
    if not lo <= E <= hi:
        raise _bad(f"the fatigue data are for {law0.family}, whose E is {lo:g} to {hi:g} MPa; this part has {E:g} MPa, so it is another metal")
    joint = read_joint(spec, law0.family)
    weld = joint_law(joint, reliability) if joint else None
    if weld and counts is None:
        raise _bad("a joint has no proven life for ever here: give the number of cycles")
    if weld and counts.sum() > weld.N[-1] * (1 + 1e-9):
        raise _bad(f"{counts.sum():.3g} cycles are more than the {weld.N[-1]:.3g} that the class of a joint is used for")
    if sut < sy:
        raise _bad(f"the tensile strength {sut:g} MPa is below the yield strength {sy:g} MPa")
    part_law(law0, sut, spec, 10.0)  # refuses a bad surface or size before anything is meshed
    last = law0.N[-1]
    if not law0.endless:
        if counts is None:
            raise _bad(f"infinite life cannot be shown for {law0.family}: it has no fatigue limit in these data. Give the number of cycles, at most {last:.3g}")
        if counts.sum() > last * (1 + 1e-9):
            raise _bad(f"{counts.sum():.3g} cycles are more than the {last:.3g} that the fatigue data reach at {reliability:g} % reliability, and this material has no fatigue limit")
    D = 1.0 if counts is None or len(counts) == 1 else MINER_SUM
    k, grid = findley_k(ratio), directions()
    facts = SC.stl_facts(geo) if stl else None
    if facts:
        one_piece(facts["pieces"])
    hard = states_of(cycles)

    def solved(h, local=()):
        mesh = SC.mesh_curved(geo, h, grading, SF.CURVATURE * h1 / h, local)
        if facts:
            mesh["stl_corners"], mesh["stl_arcs"] = facts["corners"], facts["arcs"]
        one_piece(mesh.get("solids", 1))
        return mesh

    def model(mesh):
        M = SB.BucklingModel(**mesh)
        M.tool, M.part_facets = "solid_fatigue", True
        if M.bodies() > 1:
            raise _bad(f"the file holds {M.bodies()} bodies that are not joined through a face, so they are not one part")
        for fx in spec["fixes"]:
            M.fix(**fx)
        M.D = np.array(sorted(M.fixed), dtype=np.int64)
        forces = []
        for c in cases:
            M.f, total = np.zeros(M.basis.N), 0.0
            for j, ld in enumerate(lc[c]):
                f = np.abs(M.load(**ld))
                total += f.sum()
                if f[M.D].sum() > SF.MAX_LOAD_HELD * f.sum():
                    raise _bad(f"load case {c!r}: {100 * f[M.D].sum() / f.sum():.0f} % of loads[{j}] sits on held nodes, so it loads the clamp and not the part")
            if np.abs(np.delete(M.f, M.D)).sum() < 1e-6 * total:
                raise _bad(f"load case {c!r}: its loads cancel each other node by node, so nothing is loaded")
            forces.append(M.f)
        M._check_held(M.D, "fixes")
        SC.check_mirror(M, spec.get("symmetry"), "solid_fatigue")
        return M, forces
    runs, peaks, yields, fail, h, local, earning, M, factors, law = [], [], [], None, h1, [], False, None, {}, law0
    try:
        while True:  # the loop of solid_fea._check
            mesh = solved(h, local)
            for _ in range(6):
                if not runs or len(mesh["tets"]) >= (1.1 if earning else 1.5) * runs[-1]["tets"]:
                    break
                h *= 0.75
                mesh = solved(h, local)
            else:
                raise SC.SolidError("could not make a finer mesh with at least 1.5 x the elements: use a smaller maxh_mm")
            if earning and len(mesh["tets"]) > 1.5 * SF.MAX_EARN_TETS:
                break
            if SC.no_area(mesh):
                raise SC.SolidError("some mesh elements have no volume or a face without area: repair the file")
            M, forces = model(mesh)
            if not runs and len(mesh["tets"]) < 10000 and M.rim_share() > SF.MAX_RIM_SHARE:
                h *= 0.7
                continue
            if not factors:
                side = np.sort(np.ptp(M.mesh.p, axis=1))
                law, factors = part_law(law0, sut, spec, float(math.sqrt(side[0] * side[1])))
            us = solve_cases(M, forces, E, nu)
            now, S, more = read_use(M, us, cycles, counts, law, k, D, support == "fkm", sut, low, band, grid)
            leads = law
            if weld:  # the class is taken everywhere: a mesh does not say where the joint ends. Its stress is the range on the worst plane, as Tresca (k = 0)
                other, _, w_more = read_use(M, us, cycles, counts, weld, 0.0, D, False, sut, low, band, grid)
                if other["peak"] > now["peak"]:
                    more, leads, other, now = w_more, weld, now, other
                now = {**now, "v": np.maximum(now["v"], other["v"])}
            if now["peak"] <= 0:
                raise SC.SolidError("the loads make no stress")
            vm = np.stack([M.von_mises(np.einsum("c,cpij->ijp", F, S)) for F in hard]).max(axis=0) / sy
            i = int(vm.argmax())
            y = {**now, "v": vm, "peak": float(vm[i]), "at": now["x"][:, i].tolist()}
            J = SC.judge_peak(now, peaks[-1] if peaks else None, low, band)
            Y = SC.judge_peak(y, yields[-1] if yields else None, low, band)
            peaks.append(now)
            yields.append(y)
            r = {"maxh_mm": mesh.get("maxh_used", h), "tets": len(mesh["tets"]), "nodes": int(M.mesh.nvertices), "dofs": int(M.basis.N), "solids": mesh.get("solids", 1), "use": now["peak"], "at": now["at"],
                 **{q: J[q] for q in ("moved", "judged", "band", "settled")}, "yield_use": y["peak"], "yield_judged": Y["judged"], "yield_at": y["at"], "wrapped": M.wrapped(),
                 "equivalent_stress_mpa": more["q"].tolist() if len(more["q"]) <= 50 else float(more["q"].max()), "support_factor": more["support"],
                 "displacement_mm": [float(np.linalg.norm(u.reshape(-1, 3), axis=1).max()) for u in us], "equilibrium": max(balance(M, u, f) for u, f in zip(us, forces))}
            corner = [M.sharp_corner_stress(u) for u in us]
            r["corners"] = corner[0][0].shape[2]
            if r["corners"]:
                _, cx, size, turn = corner[0]
                if radius is not None:
                    z = M.corner_read()
                    raise_ = SC.corner_raise(size, z(cx) if z else None) * np.maximum(size / radius, 1.0) ** SC.corner_power(turn)
                    cs = np.stack([np.moveaxis(c[0], 2, 0) for c in corner]) * np.reshape(raise_, (1, -1, 1, 1))
                    w = np.max([use(np.stack([severity(np.einsum("tc,cpij->tpij", F, cs), q.m, kq, q.R_top, grid) for F in cycles]), counts, q, D) for q, kq in ((law, k), (weld, 0.0)) if q], axis=0)
                    r["corner_use"] = float(w.max())
                    cx = cx[:, [int(w.argmax())]]
                else:
                    cx = cx[:, [int((np.stack([c[0] for c in corner]) ** 2).sum(axis=(0, 1, 2)).argmax())]]
                r["corner_at"] = cx[:, 0].tolist()
            runs.append(r)
            q_last = more["q"]
            hopeless = len(runs) == 1 and now["peak"] * (1 + low) * bar > 1 / (SF.HOPELESS if now["ok"][int(now["v"].argmax())] else 0.4) and not now["blind"].any()
            if hopeless or (r["wrapped"] > SF.MAX_WRAP and not flags["deep_support"]):
                break
            a, b = (runs * 2)[-2:]
            change = abs(a["use"] / max(b["use"], 1e-300) - 1)
            if len(runs) > 1 and band > low and len(runs) < SF.MAX_MESHES and r["dofs"] <= SF.MAX_ADAPT_DOFS:
                n = None
                if J["judged"] > 1 / bar and now["peak"] * (1 + low) * bar <= 1 / 0.97:
                    finer, n = SC.finer_at(M, now, J["moved"] - now["peak"], 1 / bar, low, band)
                elif Y["judged"] > 1 and y["peak"] * (1 + low) <= 1 / 0.97:
                    finer, n = SC.finer_at(M, y, Y["moved"] - y["peak"], 1.0, low, band)
                if n is not None and finer and n <= SF.MAX_EARN_TETS:
                    local, earning = local + finer, True
                    continue
            earning = False
            if len(runs) >= 3 or (len(runs) > 1 and (change <= tol or r["dofs"] > SF.MAX_ADAPT_DOFS)):
                break
            local = []
            if M.unread_rim():
                for u in us:
                    rs, rx, size = M.rim_elements(u)
                    hot = np.nonzero(M.von_mises(rs) > SF.RIM_HOT * y["peak"] * sy)[0]
                    local += [(q, 1.2 * SF.RIM_FINER * d) for q, d in zip(rx[:, hot].T, size[hot])]
            h = min(h2, h / 1.5)
    except SC.SolidError as e:
        fail = str(e)
    except BadJob:
        raise
    except (ValueError, KeyError, TypeError, IndexError) as e:
        raise BadJob(str(e) if str(e).startswith("solid_") else f"solid_fatigue: {e!r}")
    if weld and runs and leads is weld:
        law, factors = weld, {"joint": (1.0, "the class holds for the joint as made: no surface, size or strength factor")}
    return _report(spec, runs, fail, M, law, joint, factors, cycles, counts, words, D, bar, tol, band, low, reliability, ratio, radius, support, sy, src, flags,
                   q_last if runs else None, [u for u in us] if runs else None, peaks[-1] if peaks else None)


def _report(spec, runs, fail, M, law, joint, factors, cycles, counts, words, D, bar, tol, band, low, reliability, ratio, radius, support, sy, src, flags, q, us, now):
    from . import solid_common as SC
    from . import solid_fea as SF
    name, rows, names = spec.get("name", "fatigue"), [], []
    asm = f"linear elastic, small displacement, one piece, laboratory air at room temperature, no residual stress, no growth of bending under compression (solid_buckling); {'no welds but the stated joint' if joint else 'no welds'}, no threads, fretting, corrosion, cast or printed metal; {LABEL}"

    def row(key, text, plain, ok, value, limit, op, unit, assumes=asm):
        names.append(key)
        rows.append({"text": text, "plain": plain, "pass": bool(ok), "value": None if value is None else float(value), "limit": float(limit), "op": op, "unit": unit,
                     "method": "3D linear FEA of each load case (quadratic tets on the CAD surface, two meshes or more unless the first fails clearly), critical plane, S-N curve, Miner (solid_fatigue.py)", "assumes": assumes})
    default = "" if "min_factor" in spec else f" The limit {bar:g} is this tool's default, the job gives no min_factor."
    life = "for ever" if counts is None else f"{counts.sum():.4g} cycles"
    res = {"label": LABEL, "material_source": src, "fatigue_source": law.source, "runs": runs, "error": fail, "row_names": names, "reliability_pct": reliability, "walker_m": law.m, "findley_k": findley_k(ratio),
           "kinds_of_cycle": len(cycles), "cycles": None if counts is None else float(counts.sum()), "allowed_damage": D, "factors": {k: {"value": v, "why": w} for k, (v, w) in factors.items()},
           "curve": {"cycles": law.N[[0, -1]].tolist(), "strength_mpa": law.s[[0, -1]].tolist(), "endless": law.endless}}
    if fail:
        row("fatigue_factor", f"The loads may be multiplied by at least {bar:g} and the part still lasts {life}: NOT FOUND ({fail}).{default}", "Does it last as long as it has to?", False, None, bar, ">=", "x load")
        return {"name": name, "pass": False, "rows": rows, "result": res}, None, None, None
    a, b = (runs * 2)[-2:]
    once = len(runs) == 1
    at = lambda x: "(" + ", ".join(f"{v:.4g}" for v in x) + ")"  # noqa: E731
    n, alone = 1 / b["judged"], 1 / b["moved"]
    worst = q * b["judged"] / b["use"]  # equivalent stresses at the worst place, moved to the unsafe side as the verdict is
    if counts is None:
        reach = math.inf if worst.max() <= law.s[-1] else float(np.exp(law.log_life(math.log(worst.max()), False)))
    elif len(counts) == 1:
        reach = float(np.exp(law.log_life(math.log(max(worst[0], 1e-300)), not law.endless)))
    else:
        use_up = float((counts / np.exp(np.minimum(law.log_life(np.log(np.maximum(worst, 1e-300))), 600))).sum())
        reach = counts.sum() * D / max(use_up, 1e-300)
    cap = f"over {law.N[-1]:.3g}" if reach > law.N[-1] else f"under {law.N[0]:.3g}" if reach < law.N[0] and D == 1 else f"{reach:.3g}"
    need = law.s[-1] if counts is None else law.strength(counts[0]) if len(counts) == 1 else None
    judged = ("the fatigue limit " if counts is None else f"the strength at {counts[0]:.4g} cycles ") + f"of this part, {need:.4g} MPa" if need is not None and (counts is None or len(counts) == 1) else \
        f"{len(counts)} kinds of cycle, added up by Miner's rule with an allowed sum of {D:g}"
    fac = "; ".join(f"{k} {v:.3g} ({w})" for k, (v, w) in factors.items())
    note = (" " + "; ".join(words) + "." if words else "") + (f" The {b['solids']} solids of the file are taken as one piece where they touch (bonded: true)." if b["solids"] > 1 else "")
    if joint:
        note += f" The whole part is also held to the class of its joint, {joint['what']!r}, {joint['fat_mpa']:g} MPa range at 2e6 cycles, and that {'decides' if 'joint' in factors else 'does not decide'}."
    s = spec.get("surface")
    skin = f" The surface is not stated in the job and is taken as machined, Rz {RZ['machined']:g} um; a rolled or forged skin is weaker." if s is None else f" Surface: {s['finish']}." if "finish" in s else \
        f" Surface: cut, Rz {s['rz_um']:g} um; a rolled or forged skin is weaker and has to be named."
    if b["wrapped"] > 0.1:
        note += f" At least {100 * b['wrapped']:.0f} % of the part lies inside a support" + (" (the job says deep_support: true)" if flags["deep_support"] else "") + "; nothing is judged in there."
    if reliability < RELIABILITY:
        note += f" The job asks for {reliability:g} % reliability, less than this tool's default of {RELIABILITY:g} %."
    sup = f" A support factor of {b['support_factor']:.3g} for the falling stress at the notch is used (FKM)." if support == "fkm" else ""
    row("fatigue_factor", f"The loads may be multiplied by at least {bar:g} and {reliability:g} % of the parts still last {life}: it is {n:.3g}. Largest equivalent fully reversed stress {q.max():.4g} MPa at {at(b['at'])}, "
        + ("on the first mesh (the verdict is clear, so no finer one was made)" if once else f"on the finer mesh, moved up by the change between the meshes ({alone:.3g} x load)")
        + f", raised by the {100 * b['band']:.3g} % error band, against {judged}.{sup} At the loads as given the worst place lasts {cap} cycles; lives of equal parts scatter: one standard deviation is a factor of 2 to 4 in the test series behind this tool."
        + (" Without the band it would pass, so the margin is INSIDE the known error: not shown to be safe." if n < bar <= alone else "") + skin + default + note,
        "Does it last as long as it has to?", n >= bar, n, bar, ">=", "x load",
        f"curve: {law.source}{' (' + law.note + ')' if law.note else ''}, at {reliability:g} % reliability; its factors: {fac}. Walker m {law.m:g}, Findley k {findley_k(ratio):.3g} (torsion / bending strength {ratio:.3g}). "
        f"Error band: {'set in the job' if 'stress_error_band' in spec else f'{100 * low:.3g} % where the peak has settled, {100 * band:.3g} % elsewhere (docs/benchmarks/solid_fea.md)'}. {asm}")
    row("no_yielding", f"The part must stay elastic in every state of the cycles, or stress says nothing about its life: largest von Mises stress {b['yield_use'] * sy:.4g} MPa at {at(b['yield_at'])}, "
        f"on the unsafe side {b['yield_judged'] * sy:.4g} of {sy:g} MPa yield." + (" A life with local yielding needs a strain-life method, which this is not." if b["yield_judged"] > 1 else ""),
        "Does it stay elastic?", b["yield_judged"] <= 1, b["yield_judged"], 1.0, "<=", "of yield", f"no safety factor in this row: static_check judges the largest load once. {asm}")
    if b["corners"]:
        if radius is None:
            row("sharp_corners", f"A sharp inside corner is drawn at {at(b['corner_at'])}: its stress has no limit, so its life cannot be found. Draw the real fillet, or give {CORNER_KEY}. If it is a weld, its toe has no radius to judge: draw the smooth part and give joint with the class of the weld.",
                "Is every inside corner drawn as it is made?", False, 0.0, 1.0, ">=", "radius given")
        else:
            w = 1 / max(r.get("corner_use", 0.0) for r in runs[-2:])
            row("sharp_corners", f"A sharp inside corner at {at(b['corner_at'])}, taken with the radius of {radius:g} mm that the job gives, must keep a factor of at least {bar:g}: {w:.3g}.", "Will it crack at an inside corner?", w >= bar, w, bar, ">=", "x load",
                f"mean stress of the elements at the corner, raised as in solid_fea (Williams 1952, docs/benchmarks/solid_fea.md); no support factor; not for welds. {asm}")
    if not once:
        change = abs(a["use"] / b["use"] - 1)
        dmove = max(abs(p / max(s, 1e-300) - 1) for p, s in zip(a["displacement_mm"], b["displacement_mm"]))
        res["mesh_change"], res["displacement_change"] = change, dmove
        row("mesh_convergence", f"Going from {a['tets']} to {b['tets']} elements must change the worst place and the largest displacement by at most {100 * tol:g} %: {100 * change:.2g} % and {100 * dmove:.2g} %."
            + SC.loosened(100 * tol, 100 * SF.DEFAULT_MESH_CHANGE, "mesh-change"), "Is the mesh fine enough to trust the number?", max(change, dmove) <= tol, 100 * max(change, dmove), 100 * tol, "<=", "%")
    err = max(r["equilibrium"] for r in runs)
    row("equilibrium", f"Support forces must balance every load case to 1e-06 of its size: {err:.1e}.", "Did the solver finish?", err < 1e-6, err, 1e-6, "<=", "relative")
    move = max(float(np.abs(F) @ np.array(b["displacement_mm"])) for C in cycles for F in C) / M.scale
    if move > SF.MAX_MOVE:
        row("small_displacement", f"The part may move by at most {SF.MAX_MOVE:g} x its size: it moves up to {move:.2g} x, so its shape changes too much for this method.", "Does it bend so far that the sums no longer hold?", False, move, SF.MAX_MOVE, "<=", "part sizes")
    if b["wrapped"] > SF.MAX_WRAP and not flags["deep_support"]:
        row("support_reach", f"A support may enclose at most {100 * SF.MAX_WRAP:g} % of the part: it encloses at least {100 * b['wrapped']:.0f} %, and whatever breaks in there is not seen. Hold only the faces that are really "
            "clamped, or set deep_support: true if it really is held that deep.", "Does the clamp hide the spot that would break?", False, b["wrapped"], SF.MAX_WRAP, "<=", "of the volume")
    res["judged"] = {"factor": n, "before_band": alone, "life_cycles": None if counts is None else float(min(reach, law.N[-1])), "equivalent_stress_mpa": float(worst.max()), "strength_mpa": None if need is None else float(need), "at": b["at"]}
    return {"name": name, "pass": all(r["pass"] for r in rows), "rows": rows, "result": res}, M, us, now


def solid_fatigue(job, out, log, **opts):
    """Fatigue of a STEP/STL part under repeated load: critical plane on the FEA stress of two meshes, sourced S-N data at a stated reliability, rainflow counting, Miner; simulation only.

    job: {geometry, maxh_mm, refine?, fixes: [{select, dofs?, on?}] as in solid_fea,
          material (materials.py name) or E_mpa + nu + yield_mpa + sut_mpa,
          fatigue?: a name of FATIGUE (6061_T6, 2024_T4, 2024_T3_sheet, 2014_T6, 7075_T6, 4340_125ksi, 4340_150ksi, 4340_200ksi: MIL-HDBK-5G) | "estimate" (steel, from sut_mpa and family: steel | stainless) |
            {source, sut_mpa, family: steel | stainless | aluminium, points: [[cycles, stress amplitude MPa], ...], R, std_error_log_life | survival_pct, walker_m? (0.5), endless? (false; needs points up to 1e6 cycles)};
            known materials have a default; anything else without data is refused,
          load_cases: {"name": [{select, force | pressure}], ...},
          cycles (every state names every load case, 0 if it is off): [{max: {"name": factor, ...}, min: {...}, count} | {path: [{...}, ...], count}: any states, also out of phase, counted by rainflow | {rotate: [caseX, caseY], with?: {...}, count}: a load turning round the part |
                   {history: [factors], case?, with?, count: repeats}: rainflow], count: how often in the whole life, or "infinite" for all of them,
          separate_blocks?: true if the entries of cycles never follow each other (else the swings between them count),
          joint?: {what, fat_mpa, source}: class of a steel weld or joint, stress range at 2e6 cycles; needed, with bonded: true, for a file of several solids,
          min_factor? (1.3, on all loads), reliability_pct? (99), surface?: {finish: polished | ground | machined | cold-drawn | hot-rolled | as-forged} | {rz_um: cut surface} (machined), size_mm?,
          loading?: "bending" for an estimate when the critical stress is known to be bending (else push-pull), support?: "fkm" to count the stress gradient at holes and fillets ("none"),
          torsion_ratio? (0.577), corner_radius_mm? (without it a sharp inside corner is refused), stress_error_band?, max_mesh_change? (0.15), bonded?, deep_support?, grading?}. Unknown keys are refused."""
    job = {**job, **opts}
    res, M, us, now = _check(job, job.get("_dir") or "")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "solid_fatigue.json")
    with open(path, "w") as f:
        json.dump({**res, "label": LABEL}, f, indent=1, default=float)
    files = {"summary": path}
    if M is not None:
        files["results_npz"] = os.path.join(out, "solid_fatigue.npz")
        nv = M.mesh.nvertices
        np.savez_compressed(files["results_npz"], points=M.mesh.p[:, :nv].T, tets=M.mesh.t[:4].T, displacement=np.stack([u.reshape(-1, 3)[:nv] for u in us]), places=now["x"].T, one_over_factor=now["v"])
    j = res["result"].get("judged", {})
    log("solid_fatigue_solved", ok=res["pass"], factor=j.get("factor"), life=j.get("life_cycles"))
    checks = {n: {"pass": r["pass"], "value": r["value"], "limit": r["limit"], "min" if r["op"] == ">=" else "max": r["limit"], "text": r["text"]} for n, r in zip(res["result"]["row_names"], res["rows"])}
    return {"outputs": files, "checks": checks, "metrics": {"fatigue_factor": j.get("factor"), "life_cycles": j.get("life_cycles"), "label": LABEL}}
