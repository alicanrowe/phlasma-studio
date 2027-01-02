"""Shoulder strap: caught in the armhole seam at the shoulder point, lying along the shoulder, its tip under the collar leaf.

Edges, counter-clockwise: base (armhole end, top -> bottom), lower (base -> tip), tip (round the nose), upper (tip -> base).
Only the armhole end shows in the photo; the tip and its snap are under the collar, so their shape is assumed.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from shapely.geometry import LineString

from .core import Line, Part, Point, Seam, at, bezier, length, par, polyline

SHOULDER = ((330.0, -19.0), (449.1, 20.0))    # front shoulder line of the shared frame: shoulder point, neck end


@dataclass
class EpauletteParams:
    width: float = par(42.0, 34.0, 50.0, "assumed: at the armhole; the photo sees the strap nearly edge on")
    tip_width: float = par(34.0, 26.0, 40.0, "assumed: where the point begins; hidden by the collar")
    length: float = par(108.0, 95.0, 118.0, "photo: about 70 mm shows before the collar leaf, the rest is assumed")
    point: float = par(15.0, 11.0, 20.0, "assumed: length of the pointed end; hidden by the collar")
    nose: float = par(0.55, 0.45, 0.65, "assumed: roundness of the nose, small = sharper", unit="ratio")
    snap_in: float = par(22.0, 18.0, 28.0, "assumed: snap centre to the end of the tip; hidden by the collar")
    snap_dia: float = par(14.0, 10.0, 15.0, "assumed: same snap as the collar points")
    stitch_in: float = par(3.0, 2.0, 5.0, "photo: first stitch row just inside the edge")
    stitch_gap: float = par(4.0, 0.0, 6.0, "assumed: second row inside the first; 0 = one row, which is all the photo shows")
    shoulder_gap: float = par(2.0, 0.0, 6.0, "assumed: clearance from the front shoulder seam, drape placement only")


def epaulette(ep, shoulder=SHOULDER, glue=("front_L", "back_yoke_L")):
    """'epaulette_L', wholly on the front beside `shoulder` (shoulder point, neck end); see epaulette_placement."""
    p, q = (np.asarray(s, float) for s in shoulder)
    u = (q - p) / np.linalg.norm(q - p)
    n = np.array([-u[1], u[0]])                            # towards the back, across the shoulder seam
    tw = min(ep.tip_width, ep.width)                       # never wider at the tip
    o = p - n * (ep.shoulder_gap + ep.width / 2)
    job = lambda P: o + np.outer(np.atleast_2d(P)[:, 0], u) + np.outer(np.atleast_2d(P)[:, 1], n)
    w, t, L = ep.width / 2, tw / 2, ep.length
    a = L - ep.point
    nose = bezier((a, -t), (a + 0.6 * ep.point, -t * 0.8), (L, -ep.nose * t), (L, 0), 60)
    nose = np.array([at(nose, f) for f in np.linspace(0, 1, round(length(nose) / 2.2) + 1)])
    tip = np.vstack([nose, (nose * [1, -1])[::-1][1:]])
    E = dict(base=polyline((0, w), (0, -w), step=12), lower=polyline((0, -w), (a, -t), step=15), tip=tip, upper=polyline((a, t), (0, w), step=15))
    rim = LineString(np.vstack([E["lower"], tip[1:], E["upper"][1:]])).offset_curve(ep.stitch_in + ep.stitch_gap / 2, join_style=1)
    rim = np.array(rim.coords)
    rim[:, 0] = np.maximum(rim[:, 0], 0.0)
    return Part("epaulette_L", "epaulette", {k: job(v) for k, v in E.items()}, layer=2, allowance={"base": 10.0, "*": 0.0},
                lines=[Line("epaulette_stitch", "stitch", job(rim), width=ep.stitch_gap)],
                points=[Point("epaulette_snap", "snap", tuple(float(v) for v in job((L - ep.snap_in, 0))[0]), ep.snap_dia)],
                grain=tuple(float(v) for v in u), spec=dict(glue_to=list(glue)), note="tip and snap assumed (under the collar)")


def epaulette_placement(ep, front):
    """Where the drape can put the strap: dict(part, layer, glue_to, seam, offset_mm, limit).

    The real strap straddles the shoulder seam. place.py lays a body piece at the angle pi * x / 570, and the front and back
    shoulder edges are far apart in x, so a flat piece cannot lie on both. The strap is therefore put wholly on the front,
    its upper edge beside the front shoulder edge: right angle, length and height, but `offset_mm` too far forward.
    `seam` joins the base to the front armhole. It is optional: the glue holds the strap by itself, and the extra seam
    ends on the armhole can leave the sleeve seam there one mesh vertex short on one side.
    """
    right, name = front.side == "R", front.name
    front = front.mirrored() if right else front           # draw on the left, mirror back at the end
    S = front.edges["shoulder"]
    p, q = S[-1], S[0]                                     # front.shoulder runs neck end -> shoulder point
    if np.linalg.norm(q - p) < ep.length:
        raise ValueError(f"epaulette ({ep.length:.0f} mm) is longer than the shoulder ({np.linalg.norm(q - p):.0f} mm)")
    part = epaulette(ep, (p, q))
    part = part.mirrored() if right else part
    d = front.length("armhole")
    a0, a1 = ep.shoulder_gap / d, (ep.shoulder_gap + part.length("base")) / d
    off = ep.shoulder_gap + ep.width / 2
    return dict(part=part, layer=2, glue_to=part.spec["glue_to"], offset_mm=off,
                seam=Seam(name, "armhole", part.name, "base", a0, a1, 0.0, 1.0, (-0.03, 0.03), "closed", ()),
                limit=f"strap lies {off:.0f} mm forward of its true place astride the shoulder seam, and flat, not standing off as in the photo")
