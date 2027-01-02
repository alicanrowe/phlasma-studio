"""Lapel: the part of a front beyond its roll line, drawn flat (unfolded) in the front's own frame.

Edges roll (A -> B), outer (B -> tip), top (tip -> N), gorge (N -> A). A is the gorge point, B the break. The top and outer
lengths are set and the tip follows from them and the front's roll line, so a change of the front moves the tip and not the
zip length. The gorge is the only place the collar's front end can be sewn; the rest of the notch is open.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from shapely.geometry import Polygon

from .collar import corner_point, inset_line
from .core import Line, Part, Point, length, par, sub

STIFF = 10.0          # drape factor carried over from the v34 job


@dataclass
class LapelParams:
    top: float = par(87.0, 72.0, 108.0, "photo: top edge reads 92 from the gorge point, less the gorge seam")
    outer: float = par(194.0, 165.0, 215.0, "photo: the edge reads 187, break to point reads 200; the middle, 7 mm from each")
    gorge: float = par(5.0, 2.0, 15.0, "photo: collar and lapel only touch at the gorge point, length assumed")
    gorge_angle: float = par(80.0, 60.0, 110.0, "assumed: corner between roll line and gorge edge", "deg")
    top_bow: float = par(1.5, -3.0, 5.0, "photo: top edge nearly straight, slightly full; size assumed")
    outer_bow: float = par(1.5, -3.0, 6.0, "photo: outer edge nearly straight, slightly full; size assumed")
    stitch_inset: float = par(7.0, 5.0, 10.0, "photo: topstitch row just inside the edge, distance by eye")
    stitch_gap: float = par(0.0, 0.0, 6.0, "photo: a single row (0); above 0 gives two rows this far apart")
    snap_clear: float = par(10.5, 10.0, 14.0, "photo: snap centre to both edges at the point, by eye")
    snap_dia: float = par(15.0, 10.0, 17.0, "photo: snap cap, by eye")
    zip_inset: float = par(3.0, 2.0, 6.0, "photo: teeth run along the very edge, distance assumed")
    zip_start: float = par(4.0, 2.0, 15.0, "assumed: break to the first lapel tooth")
    zip_end: float = par(22.0, 10.0, 45.0, "photo: zip stops short of the point, by eye")
    zip: bool = True

    @classmethod
    def left(cls, **k):
        return cls(**k)

    @classmethod
    def right(cls, **k):
        """Right lapel: no zip. Its edge runs under the left front, so its full length is not visible; 187 is assumed."""
        return cls(**{**dict(outer=187.0, zip=False), **k})


def _bow_chord(L, bow):
    w = 8.0 * bow / L                                       # turn of a shallow arc of this length and sagitta
    return L * (1.0 if abs(w) < 1e-9 else math.sin(w / 2) / (w / 2))


def _bowed(p, q, L, bow):
    """Shallow arc from p to q of length L, bulging to the right of p -> q (outwards on a CCW outline)."""
    n = max(8, math.ceil(L / 11))
    w, h0 = 8.0 * bow / L, math.atan2(q[1] - p[1], q[0] - p[0])
    a = h0 - w / 2 + w * (np.arange(n) + 0.5) / n
    P = np.vstack([[0.0, 0.0], np.cumsum(np.c_[np.cos(a), np.sin(a)], axis=0)])
    P = p + P * np.linalg.norm(q - p) / np.linalg.norm(P[-1])
    P[-1] = q
    return P


def lapel(lp, front):
    """Lapel for `front` (side L or R), on exactly its roll line. Raises ValueError if top + outer cannot span the roll."""
    right = front.side == "R"
    roll = np.asarray(front.edges["roll"], float)[::-1] * ((-1.0, 1.0) if right else (1.0, 1.0))
    A, B = roll[0], roll[-1]
    u = (B - A) / np.linalg.norm(B - A)
    n = np.array([-u[1], u[0]])                             # away from the front, over the opening
    g = math.radians(lp.gorge_angle)
    N = A + lp.gorge * (math.cos(g) * u + math.sin(g) * n)
    ct, co, D = _bow_chord(lp.top, lp.top_bow), _bow_chord(lp.outer, lp.outer_bow), np.linalg.norm(B - N)
    a = (ct ** 2 - co ** 2 + D ** 2) / (2 * D)
    if ct ** 2 - a ** 2 < (0.25 * ct) ** 2:
        raise ValueError(f"lapel: top {lp.top:.0f} and outer {lp.outer:.0f} mm do not make a lapel on a {length(roll):.0f} mm roll line")
    v = (B - N) / D
    tip = N + a * v + math.sqrt(ct ** 2 - a ** 2) * np.array([-v[1], v[0]])
    O, T = _bowed(B, tip, lp.outer, lp.outer_bow), _bowed(tip, N, lp.top, lp.top_bow)
    p = Part("lapel_L", "lapel", dict(roll=roll, outer=O, top=T, gorge=np.array([N, A])), layer=2,
             allowance={"*": 8.0, "roll": 0.0}, note="cut in one with the front; the roll edge is a fold, not a seam",
             spec=dict(fold=[[float(c) for c in A], [float(c) for c in B]], glue_to=["front_L"], stiff=STIFF))
    poly = p.polygon()
    p.lines = [Line("lapel_topstitch", "stitch", inset_line([O, T], poly, lp.stitch_inset), width=lp.stitch_gap)]
    if lp.zip:
        Z = inset_line([O], poly, lp.zip_inset)
        p.lines.append(Line("lapel_zip", "zip", sub(Z, lp.zip_start / length(Z), 1 - lp.zip_end / length(Z)), pull="start"))
    p.points = [Point("lapel_snap", "snap", corner_point(O[-2], tip, T[1], lp.snap_clear), lp.snap_dia)]
    return p.mirrored() if right else p


def fold_points(part, P):
    """Points of a flat lapel where they land once it is folded back on its roll line."""
    A, B = part.edges["roll"][0], part.edges["roll"][-1]
    u = (B - A) / np.linalg.norm(B - A)
    d = np.asarray(P, float) - A
    return A + 2 * np.outer(d @ u, u) - d if d.ndim == 2 else A + 2 * (d @ u) * u - d


def lapel_folded(part):
    """Polygon of the lapel folded back onto its front."""
    return Polygon(fold_points(part, part.outline()))
