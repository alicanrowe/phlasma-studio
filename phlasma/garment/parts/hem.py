"""Hem curves of the coat: lowest at centre back and by the front edge, higher at the side seam, rounded front corners.

Both curves are level where they meet the side seam, and `block` ends the side seam plumb, so the sewn hem runs through the
side without a corner. The back curve is level at centre back too, so the mirrored half continues it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .core import arclen, bezier, par

CIRCLE = 0.5523      # bezier handle of a quarter circle / ellipse


@dataclass
class HemParams:
    side_rise: float = par(28.0, 0.0, 50.0, "photo: hem 28 mm higher at the side (d 822) than by the front edge (d 850)")
    corner_w: float = par(50.0, 25.0, 60.0, "photo: front corner, across, read off the enlarged crop")
    cb_rise: float = par(0.0, 0.0, 25.0, "assumed: centre back level with the lowest front hem; the gap in the photo hints at some 15 mm higher")
    corner_h: float = par(75.0, 45.0, 90.0, "photo: front corner, up the opening, read off the enlarged crop")
    allowance: float = par(20.0, 8.0, 30.0, "assumed: turned hem; the photo shows one topstitch row, not the turn")


def smooth(p0, p1, p2, p3, step):
    """Cubic bezier resampled to equal segments no longer than `step`."""
    return resample(bezier(p0, p1, p2, p3, 400), step)


def resample(P, step):
    d = arclen(P)
    s = np.linspace(0.0, d[-1], max(2, math.ceil(d[-1] / step)) + 1)
    Q = np.c_[np.interp(s, d, P[:, 0]), np.interp(s, d, P[:, 1])]
    Q[0], Q[-1] = P[0], P[-1]
    return Q


def _sweep(a, b):
    """Level at both ends."""
    k = 0.42 * (b[0] - a[0])
    return smooth(a, (a[0] + k, a[1]), (b[0] - k, b[1]), b, 10.0)


def front_hem(hp, side_pt, opening_pt):
    """Side seam -> bottom of the opening. `opening_pt` is the TOP of the rounded corner, where the (plumb) opening starts;
    the lowest level of the hem is corner_h below it, corner_w back from the edge."""
    (xs, ys), (xo, yo) = side_pt, opening_pt
    low = (xo - hp.corner_w, yo - hp.corner_h)
    if low[0] - xs < 60.0:
        raise ValueError(f"front too narrow at the hem for a {hp.corner_w:.0f} mm corner")
    c = bezier(low, (low[0] + CIRCLE * hp.corner_w, low[1]), (xo, yo - CIRCLE * hp.corner_h), (xo, yo), 18)
    return np.vstack([_sweep((xs, ys), low), c[1:]])


def back_hem(hp, cb_pt, side_pt):
    """Centre back -> side seam."""
    return _sweep(tuple(cb_pt), tuple(side_pt))
