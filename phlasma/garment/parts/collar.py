"""Two-piece collar: a curved stand and the big pointed leaf that falls over it. Left halves; the pair meets at centre back.

Both parts are drawn with centre back at x = 0. The stand runs forward (+x) from there to the gorge, where the collar stops.
Edge directions: stand neck cb -> front, front up, roll front -> cb, cb down. Leaf roll front -> cb, cb down, outer cb -> tip,
front tip -> roll. BOTH roll edges run front -> cb, so their seam is Seam(stand, "roll", leaf, "roll", b0=0, b1=1).

Why the leaf flares. The leaf is a band hinged on the roll line, which goes round the neck through `wrap` radians on each
side. If it leans out from the vertical by an angle t, a point at depth d sits d*sin(t) further out than the roll, so its
ring is wrap*d*sin(t) longer. Flat, that is a band whose roll edge turns through wrap*sin(t). `spread` is sin(t) averaged
round the neck: 0 hangs like a tube and grips the neck, 1 is a flat cape.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from shapely.geometry import LineString

from .core import Line, Part, Point, bezier, length, par, polyline

NECK_Y = -30.0        # mm, y of the neck edge at centre back; the placer puts y = 0 about 12 mm above the nape
STIFF_STAND, STIFF_LEAF = 30.0, 1.0      # drape factors carried over from the v34 job
TIP_WRAP = 170.0      # deg, the placer never starts a leaf tip further round than this (180 = centre front)


@dataclass
class CollarParams:
    stand_back: float = par(66.0, 40.0, 76.0, "photo: 65-75 mm of collar shows inside centre back, neck seam to roll")
    stand_front: float = par(12.0, 6.0, 40.0, "assumed: hidden by the leaf; low, so the collar roll runs on into the lapel roll")
    stand_turn: float = par(28.0, 0.0, 40.0, "assumed: how far the neck edge turns up by the gorge, makes the roll edge shorter", "deg")
    leaf_cover: float = par(12.0, 5.0, 25.0, "assumed: leaf depth at centre back beyond the stand height, hides the neck seam")
    front_len: float = par(123.0, 90.0, 145.0, "photo: leaf front edge, roll to point")
    front_angle: float = par(84.0, 70.0, 105.0, "photo: corner between roll and front edge, about 82 by eye", "deg")
    spread: float = par(0.28, 0.10, 0.50, "assumed: mean sine of the leaf's lean from vertical, steep at the back, flatter on the shoulder", "")
    belly: float = par(4.0, 0.0, 12.0, "photo: outer edge bows out slightly; its end tangent against the chord, size assumed", "deg")
    gorge_gap: float = par(40.0, 20.0, 60.0, "photo: centre front to the gorge point, 39 left and 42 right")
    neck_r: float = par(82.0, 70.0, 95.0, "assumed: neck ring radius, the value the drape placer uses")
    stitch_inset: float = par(6.0, 5.0, 10.0, "photo: one topstitch row just inside the edge, distance by eye")
    stitch_gap: float = par(0.0, 0.0, 6.0, "photo: a single row (0); above 0 gives two rows this far apart")
    snap_clear: float = par(10.5, 10.0, 14.0, "photo: snap centre to both edges at the point, by eye")
    snap_dia: float = par(15.0, 10.0, 17.0, "photo: snap cap, by eye")


def wrap_angle(cp):
    """Radians round the neck from centre back to the gorge."""
    return math.pi - math.asin(cp.gorge_gap / cp.neck_r)


def neck_full(cp, neck_len):
    """Half neck ring (mm) for the placer, which puts x = this at centre front: the gorge then starts gorge_gap off centre."""
    return neck_len * math.pi / wrap_angle(cp)


def leaf_turn(cp):
    """Radians the flat leaf's roll edge turns through (the cone argument in the module docstring)."""
    return cp.spread * wrap_angle(cp)


def outer_needed(cp, roll_len):
    """Shortest outer edge that lets a leaf of the centre-back depth lie at the asked spread."""
    return roll_len + leaf_turn(cp) * (cp.stand_back + cp.leaf_cover)


def _walk(start, seg, turn):
    """Polyline with exactly these segment lengths, its heading going evenly from 0 to `turn`. -> points, heading at each."""
    s = np.r_[0.0, np.cumsum(seg)]
    mid = turn * (s[1:] + s[:-1]) / 2 / s[-1]
    P = np.asarray(start, float) + np.vstack([[0.0, 0.0], np.cumsum(np.c_[np.cos(mid), np.sin(mid)] * np.asarray(seg)[:, None], axis=0)])
    return P, turn * s / s[-1]


def inset_line(part_edges, polygon, d):
    """Line d mm inside consecutive edges of a CCW outline, mitred at their corner and trimmed to the polygon."""
    P = np.vstack([part_edges[0]] + [e[1:] for e in part_edges[1:]])
    g = LineString(P).offset_curve(d, join_style=2, mitre_limit=10).intersection(polygon)
    if g.geom_type != "LineString":
        g = max(g.geoms, key=lambda q: q.length)
    Q = np.array(g.coords)
    return Q if np.linalg.norm(Q[0] - P[0]) < np.linalg.norm(Q[-1] - P[0]) else Q[::-1]


def corner_point(p, tip, q, clear):
    """Point `clear` mm from both edges p-tip and tip-q, on the bisector."""
    u, v = np.asarray(p, float) - tip, np.asarray(q, float) - tip
    u, v = u / np.linalg.norm(u), v / np.linalg.norm(v)
    b = (u + v) / np.linalg.norm(u + v)
    return tuple(float(c) for c in tip + b * clear / math.sqrt((1 - u @ v) / 2))


def collar_stand(cp, neck_back, neck_front):
    """Half stand. Its neck edge is exactly neck_back + neck_front long, with a vertex at the shoulder seam."""
    if min(neck_back, neck_front) <= 0:
        raise ValueError("collar_stand: both neck lengths must be positive")
    S = neck_back + neck_front
    nb, nf = math.ceil(neck_back / 9), math.ceil(neck_front / 9)
    N, a = _walk((0.0, NECK_Y), np.r_[np.full(nb, neck_back / nb), np.full(nf, neck_front / nf)], math.radians(cp.stand_turn))
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(N, axis=0), axis=1))]
    h = cp.stand_front + (cp.stand_back - cp.stand_front) * np.cos(math.pi / 2 * s / S)   # full at the back, falling to the gorge
    R = N + np.c_[-np.sin(a), np.cos(a)] * h[:, None]
    edges = dict(neck=N, front=polyline(N[-1], R[-1]), roll=R[::-1], cb=polyline(R[0], N[0]))
    return Part("collar_stand_L", "collar", edges, allowance={"*": 8.0, "neck": 10.0, "cb": 0.0},
                spec=dict(stiff=STIFF_STAND, neck_full_mm=round(neck_full(cp, S), 3)),
                note=f"centre back on the fold; shoulder seam at {neck_back / S:.4f} of the neck edge")


def collar_leaf(cp, stand):
    """Half leaf, hanging below its roll edge, which has the segment lengths of the stand's roll edge."""
    roll = stand.edges["roll"][::-1]
    turn, depth = leaf_turn(cp), cp.stand_back + cp.leaf_cover
    R, _ = _walk(roll[0], np.linalg.norm(np.diff(roll, axis=0), axis=1), turn)
    f = turn - math.pi + math.radians(cp.front_angle)
    tip = R[-1] + cp.front_len * np.array([math.cos(f), math.sin(f)])
    low = R[0] - (0.0, depth)
    c = tip - low
    k, e = np.linalg.norm(c) / 3, math.atan2(c[1], c[0]) + math.radians(cp.belly)
    O = bezier(low, low + (k, 0.0), tip - k * np.array([math.cos(e), math.sin(e)]), tip, n=max(12, math.ceil(3 * k / 11)))
    edges = dict(roll=R[::-1], cb=polyline(R[0], low), outer=O, front=polyline(tip, R[-1]))
    p = Part("collar_fall_L", "collar_fall", edges, allowance={"*": 8.0, "cb": 0.0}, note="centre back on the fold")
    # the tip reaches further round than the roll; widen the placer's ring if the two halves would start crossed at centre front
    p.spec = dict(stiff=STIFF_LEAF, neck_full_mm=round(float(max(stand.spec["neck_full_mm"], p.outline()[:, 0].max() * 180 / TIP_WRAP)), 3))
    p.lines = [Line("leaf_topstitch", "stitch", inset_line([O, edges["front"]], p.polygon(), cp.stitch_inset), width=cp.stitch_gap)]
    p.points = [Point("leaf_snap", "snap", corner_point(O[-2], tip, R[-1], cp.snap_clear), cp.snap_dia)]
    return p


def roll_matches(stand, leaf):
    """Length difference of the two roll edges (mm); zero by construction."""
    return length(leaf.edges["roll"]) - length(stand.edges["roll"])
