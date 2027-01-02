"""Two-piece set-in sleeve: slim, nearly straight, slight forward bend, no fullness added at the elbow.

Frame (place.py 'arm'), mm: y = 0 at the cap top (shoulder point), down the arm negative, cuff near -600; x runs round the
arm, +x towards the front. The sleeve is drafted as one tube of circumference `bicep`, then cut along two lines that lie
past the front and back folds (x = +-bicep/4), on the under side. The under sleeve is drawn where the tube continues past
the upper's front seam, so its back seam sits near x = (upper back seam) + bicep.

Edges, counter-clockwise:
  sleeve_L        cap_front  front seam top -> shoulder point     cap_back   shoulder point -> back seam top
                  back_seam  cap -> cuff      cuff  back -> front      front_seam  cuff -> cap
  sleeve_under_L  front_seam cap -> cuff      cuff  front -> back      back_seam   cuff -> cap
                  cap_back   back seam top -> underarm point     cap_front  underarm point -> front seam top
Both long seams of the under sleeve are mirror images of the upper's, so each pair has the same length by construction.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq

from .core import Line, Part, Seam, length, par

N_TOP, N_LOW = 15, 12          # cap points from shoulder to seam, seam to underarm
MAX_EASE = 0.07               # most the leather is asked to shrink in over the cap head (assumed)
TAPER_RUN, BEND_RUN = 100.0, 140.0    # mm over which the taper / the bend comes in (a smooth curve, not a corner)


@dataclass
class SleeveParams:
    length: float = par(600.0, 570.0, 640.0, "chart: sleeve 600, taken as shoulder point to cuff edge down the middle of the sleeve")
    bicep: float = par(370.0, 345.0, 400.0, "assumed: circumference at the underarm; slim in the photo, which does not show it square on")
    cuff: float = par(260.0, 235.0, 290.0, "assumed: circumference; photo cuffs read 91-93 mm wide, a round tube would be 290, a flattened one less")
    cap_ease: float = par(0.01, 0.0, 0.03, "assumed: leather hardly shrinks in, so about 1%", unit="ratio")
    ease_back: float = par(0.55, 0.4, 0.6, "assumed: share of the ease that goes to the back half of the cap", unit="ratio")
    head_share: float = par(0.8, 0.6, 0.9, "assumed: share of each half's ease that goes over the cap head", unit="ratio")
    head_frac: float = par(0.6, 0.5, 0.7, "assumed: cap head as a fraction of the armhole sewn to the upper sleeve", unit="ratio")
    cap_round_front: float = par(0.50, 0.42, 0.60, "assumed: roundness of the cap head, front", unit="ratio")
    cap_round_back: float = par(0.56, 0.45, 0.65, "assumed: roundness of the cap head, back (fuller than the front)", unit="ratio")
    front_seam_in: float = par(25.0, 10.0, 35.0, "assumed: front seam past the front fold; the photo shows no seam on the sleeve's face")
    back_seam_in: float = par(15.0, 0.0, 30.0, "assumed: back seam past the back fold")
    taper_back: float = par(0.6, 0.4, 0.8, "assumed: share of the bicep-to-cuff taper taken at the back seam", unit="ratio")
    bend: float = par(5.0, 0.0, 10.0, "assumed: forward bend of the forearm; the photo sleeve is nearly straight", unit="deg")
    elbow: float = par(320.0, 260.0, 360.0, "assumed: elbow level below the shoulder point")
    zip_length: float = par(175.0, 150.0, 190.0, "assumed: the photo shows only the puller, below the cuff")
    zip_in: float = par(20.0, 18.0, 30.0, "assumed: zip to back seam; photo puller hangs near the outer edge")
    zip_end: float = par(12.0, 8.0, 20.0, "assumed: lower end of the zip above the cuff edge")


def _ramp(d, w):
    """0 before d = 0, slope 1 after d = w, smooth between."""
    d = np.maximum(np.asarray(d, float), 0.0)
    return np.where(d < w, d * d / (2 * w), d - w / 2)


def _cap_half(w, H, xs, top, low):
    """Half a cap from (0, 0) to (w, -H), level at both ends, sampled with a vertex at x = xs. Returns (head, lower) runs."""
    a, c = top, 1.0 - low
    fx = lambda t: 3 * (1 - t) ** 2 * t * a + 3 * (1 - t) * t * t * c + t ** 3
    ts = brentq(lambda t: fx(t) - min(xs / w, 0.95), 0.0, 1.0, xtol=1e-14)
    run = lambda t: np.c_[w * fx(t), -H * (3 * (1 - t) * t * t + t ** 3)]
    return run(np.linspace(0, ts, N_TOP)), run(np.linspace(ts, 1, N_LOW))


def _cap(sp, front, back):
    """Cap height and the two half widths for which each half has its exact length and the widths add up to the bicep."""
    E = sp.cap_ease * (front + back)
    halves = [(front + (1 - sp.ease_back) * E, sp.bicep / 4 + sp.front_seam_in, sp.cap_round_front, 0.50),
              (back + sp.ease_back * E, sp.bicep / 4 + sp.back_seam_in, sp.cap_round_back, 0.40)]

    def width(H, L, xs, top, low):
        return brentq(lambda w: sum(map(length, _cap_half(w, H, xs, top, low))) - L, 1.0, L, xtol=1e-11)

    lo, hi = 40.0, 0.97 * min(h[0] for h in halves)
    miss = lambda H: sum(width(H, *h) for h in halves) - sp.bicep
    if hi <= lo or miss(lo) < 0 or miss(hi) > 0:
        raise ValueError(f"no cap fits an armhole of {front:.0f} + {back:.0f} mm with a {sp.bicep:.0f} mm bicep")
    H = brentq(miss, lo, hi, xtol=1e-11)
    W = [width(H, *h) for h in halves]
    for w, h, s in zip(W, halves, ("front", "back")):
        if w - h[1] < 25:
            raise ValueError(f"{s} seam is only {w - h[1]:.0f} mm from the underarm point")
    (fh, fl), (bh, bl) = (_cap_half(w, H, *h[1:]) for w, h in zip(W, halves))
    m = np.array([-1.0, 1.0])
    return H, fh, fl, bh * m, bl * m


def sleeves(sp, arm_front, arm_back):
    """(upper, under) for an armhole whose front and back seam lengths are arm_front and arm_back (back = lower + yoke), mm."""
    H, fh, fl, bh, bl = _cap(sp, arm_front, arm_back)
    F, B, tan = fh[-1], bh[-1], math.tan(math.radians(sp.bend))
    bend = lambda y: tan * _ramp(-y - (sp.elbow - BEND_RUN / 2), BEND_RUN)     # forward shift of the arm axis
    ys = np.linspace(0, -sp.length, 400)
    d = np.r_[0, np.cumsum(np.hypot(np.diff(ys), np.diff(bend(ys))))]
    yc = float(np.interp(sp.length, d, ys))                                    # chart length measured along the bent axis
    taper = lambda y: _ramp(-y - H, TAPER_RUN) / _ramp(-yc - H, TAPER_RUN)
    front = lambda y, T: F[0] + bend(y) - T * (1 - sp.taper_back) * taper(y)
    back = lambda y, T: B[0] + bend(y) + T * sp.taper_back * taper(y)

    def ends(T):
        """Seam ends at the cuff: square to the forearm, so the front end is higher than the back end."""
        yf = yb = yc
        for _ in range(25):
            xf, xb = float(front(yf, T)), float(back(yb, T))
            k = tan * sp.cuff / 2 / (xf - xb)
            yf, yb = yc + k * (xf - float(bend(yc))), yc + k * (xb - float(bend(yc)))
        f, b = np.array([xf, yf]), np.array([xb, yb])
        return f, b, np.array([2 * F[0] - xf, yf]), np.array([2 * B[0] + sp.bicep - xb, yb])

    def girth(T):
        f, b, uf, ub = ends(T)
        return np.linalg.norm(f - b) + np.linalg.norm(ub - uf)

    T = brentq(lambda t: girth(t) - sp.cuff, 0.0, sp.bicep / 2, xtol=1e-11)   # taper per piece that gives the cuff asked for
    f, b, uf, ub = ends(T)
    yy = lambda y0, y1: np.linspace(y0, y1, max(2, math.ceil(abs(y1 - y0) / 15)) + 1)
    yF, yB = yy(F[1], f[1]), yy(B[1], b[1])
    sf, sb = np.c_[front(yF, T), yF], np.c_[back(yB, T), yB]                    # both from the cap down
    mirror = lambda P, x0: np.c_[2 * x0 - P[:, 0], P[:, 1]]
    usf, usb = mirror(sf, F[0]), mirror(sb, B[0] + sp.bicep / 2)
    line = lambda p, q: np.linspace(p, q, math.ceil(np.linalg.norm(q - p) / 15) + 1)
    sa = {"*": 10.0, "cuff": 0.0}                                              # the photo cuff is a bound raw edge

    upper = Part("sleeve_L", "sleeve", dict(cap_front=fh[::-1], cap_back=bh, back_seam=sb, cuff=line(b, f), front_seam=sf[::-1]),
                 allowance=sa, note="two-piece sleeve, upper; simulation only")
    under = Part("sleeve_under_L", "sleeve_under", dict(front_seam=usf, cuff=line(uf, ub), back_seam=usb[::-1],
                 cap_back=bl + [sp.bicep, 0.0], cap_front=fl[::-1]), allowance=dict(sa), note="two-piece sleeve, under; simulation only")
    k = (f[1] - b[1]) / (f[0] - b[0])
    y1 = b[1]
    for _ in range(25):
        y1 = b[1] + k * (float(back(y1, T)) + sp.zip_in - b[0]) + sp.zip_end
    zy = yy(y1 + sp.zip_length, y1)
    zp = lambda o, y=zy: np.c_[back(y, T) + o, y]
    upper.lines += [Line("cuff_zip", "zip", zp(sp.zip_in), pull="end", width=6.0),
                    Line("cuff_zip_stitch", "stitch", np.vstack([zp(sp.zip_in - 8)[::-1], zp(sp.zip_in + 8)]))]
    for p in (upper, under):
        C = p.edges["cuff"]
        up = np.array([-(C[-1] - C[0])[1], (C[-1] - C[0])[0]]) / np.linalg.norm(C[-1] - C[0]) * 6.0
        C = C + up
        C[0] += (C[-1] - C[0]) * 0.02
        C[-1] -= (C[-1] - C[0]) * 0.02
        p.lines.append(Line("cuff_stitch", "stitch", C))
    return upper, under


def _split(total, ease, head, share, cuts=()):
    """[(s0, s1, c0, c1)] from the shoulder point down: armhole run s0-s1 is sewn to cap run c0-c1. `share` of the ease lies in s < head."""
    e = lambda s: ease * (share * min(s / head, 1.0) + (1 - share) * max(0.0, (s - head) / (total - head)))
    for c in cuts:                                  # no sliver seams next to the yoke seam
        if abs(c - head) < 12:
            head = c
    if ease > 0:                                    # a short head takes less than its share, never less than an even spread
        share = max(min(share, MAX_EASE * head / ease), head / total)
    s = sorted({0.0, head, total, *cuts})
    return [(a, b, a + e(a), b + e(b)) for a, b in zip(s[:-1], s[1:])]


def cap_seams(sp, upper, under, arm):
    """Seams that set the sleeve in and close it: a list of core.Seam, a = armhole side, b = sleeve side.

    arm = dict(front=, back_lower=, yoke=): lengths of the edge 'armhole' of front, back_lower and back_yoke; they must be
    the ones the sleeve was drafted for. Armhole directions: front shoulder -> underarm, back_lower underarm -> yoke seam,
    yoke yoke seam -> shoulder.
    Ease follows the tailor's rule, for leather too: none under the arm, where a fold cannot be worked out and would sit in
    the armpit; `head_share` of it over the cap head, where the leather has to dome over the shoulder; the rest in between.
    No run is asked to ease in more than MAX_EASE over the head, so a large cap_ease spreads further down
    (evenly at the extreme, up to about 8% locally).
    """
    if not arm["back_lower"] > under.length("cap_back") + 12:
        raise ValueError("the back sleeve seam must meet the armhole below the yoke seam")
    side, out = upper.side, []
    up, un = upper.name, under.name
    FR, LO, YO = (f"{n}_{side}" for n in ("front", "back_lower", "back_yoke"))
    plain, eased = (-0.002, 0.002), (-0.002, 0.08)

    L, u, c = arm["front"], under.length("cap_front"), upper.length("cap_front")
    t = L - u
    for s0, s1, c0, c1 in _split(t, c - t, sp.head_frac * t, sp.head_share):
        out.append(Seam(FR, "armhole", up, "cap_front", s0 / L, s1 / L, 1 - c0 / c, 1 - c1 / c, eased, "eased", (1.0,) if s0 == 0 else ()))
    out.append(Seam(FR, "armhole", un, "cap_front", t / L, 1.0, 1.0, 0.0, plain, "closed", (0.5,)))

    Lo, Y, u, c = arm["back_lower"], arm["yoke"], under.length("cap_back"), upper.length("cap_back")
    t = Lo + Y - u
    for s0, s1, c0, c1 in _split(t, c - t, sp.head_frac * t, sp.head_share, (Y,)):
        if s1 <= Y + 1e-9:
            e, a0, a1 = YO, 1 - s0 / Y, 1 - s1 / Y
        else:
            e, a0, a1 = LO, 1 - (s0 - Y) / Lo, 1 - (s1 - Y) / Lo
        out.append(Seam(e, "armhole", up, "cap_back", max(a0, 0.0), max(a1, 0.0), c0 / c, c1 / c, eased, "eased", (1.0,) if s1 < t - 1e-9 else ()))
    out.append(Seam(LO, "armhole", un, "cap_back", u / Lo, 0.0, 0.0, 1.0, plain, "closed", (0.4, 0.6)))
    return out + [Seam(up, k, un, k, 0.0, 1.0, 1.0, 0.0, (-1e-6, 1e-6), "closed", (0.3, 0.7)) for k in ("front_seam", "back_seam")]
