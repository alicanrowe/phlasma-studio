"""Pockets and zips of the Y'2 rider's coat: D chest panel, patch pocket and flap, hand welts, zip lines, pocket bags.

Everything is drawn in the left body frame (x = cf - u, so the photo's left side of a left part is its LARGER x) and mirrored
for the right. `d` is mm below the back neck seam. Corner params are photo readings (+-4 mm) unless they say "assumed".

Layers and glue, as place.py / drape.py use them: a patch starts 8 mm further out per layer and is drawn one hide prouder per
layer, so D = 1, patch = 2, flap = 3 (the flap lies over the patch). `glue_to` is a list of piece-NAME PREFIXES; each patch
is glued to what it is sewn to. The renderer puts a line on every piece with the same base and side, so each kind of patch
has a base of its own (pocket, pocket_patch, pocket_flap, pocket_welt); place.py treats all of them as body pieces.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.geometry import Point as SPoint

from .core import Line, Part, Point, at, bezier, length, par, polyline
from .y2 import to_job

BAGS = ("hand_L", "hand_R", "chest_L", "side_R")
DEFAULT_MARGIN = 8.0


@dataclass
class PocketParams:
    cf: float = par(570.0, 550.0, 590.0, "assumed: centre front of the drape frame; keep equal to BlockParams.cf")
    # D panel; "from the front edge" = towards the side seam
    d_front_u: float = par(-11.0, -18.0, -4.0, "photo: d_panel, straight front edge")
    d_top_d: float = par(259.0, 250.0, 268.0, "photo: d_panel, top edge")
    d_front_len: float = par(191.0, 186.0, 205.0, "photo: d_panel, 259 to 450")
    d_chamfer_w: float = par(28.0, 18.0, 32.0, "photo: d_panel, -11 to 17")
    d_chamfer_h: float = par(50.0, 44.0, 62.0, "photo: d_panel, 450 to 500")
    d_top_len: float = par(61.0, 45.0, 75.0, "photo: d_panel, -11 to 50; where the curve starts is a judgement")
    d_width: float = par(215.0, 195.0, 225.0, "photo: d_panel, -11 to 204")
    d_widest: float = par(153.0, 140.0, 165.0, "photo: d_panel, widest point below the top edge, 259 to 412")
    d_low: float = par(131.0, 115.0, 145.0, "photo: lowest point from the front edge, read off the enlarged crop")
    d_sag: float = par(18.0, 8.0, 26.0, "photo: lowest point below the chamfer's end, read off the enlarged crop")
    d_full: float = par(0.48, 0.42, 0.56, "photo: handle length of the curve, set to pass near (145, 301); 0.552 is an ellipse", "")
    d_zip_in: float = par(33.0, 30.0, 38.0, "photo: d_zip, 22 from the edge at -11")
    d_zip_top: float = par(19.0, 15.0, 22.0, "photo: d_zip, 278 below the edge at 259")
    d_zip_len: float = par(170.0, 155.0, 175.0, "photo: d_zip, 278 to 448")
    # patch pocket and flap, on one centre line
    pocket_u: float = par(101.0, 96.0, 106.0, "photo: middle of flap (45..157) and patch (51..150)")
    flap_top_d: float = par(334.0, 328.0, 340.0, "photo: flap.top")
    flap_w: float = par(112.0, 108.0, 118.0, "photo: flap.u")
    flap_side: float = par(50.0, 44.0, 56.0, "photo: flap.top to flap.side")
    flap_dip: float = par(12.0, 8.0, 16.0, "photo: flap.side to flap.point")
    flap_r: float = par(6.0, 6.0, 9.0, "assumed: corners look slightly rounded in the crop")
    snap_up: float = par(18.0, 15.0, 21.0, "photo: flap.point to flap.snap; its 4 mm sideways offset is dropped")
    snap_dia: float = par(15.0, 12.0, 16.0, "photo: about 16 px in the comparison image")
    patch_w: float = par(99.0, 92.0, 104.0, "photo: patch.u")
    patch_drop: float = par(7.0, 4.0, 12.0, "assumed: the open top is hidden under the flap")
    patch_bottom_d: float = par(476.0, 468.0, 480.0, "photo: patch.bottom")
    patch_r: float = par(10.0, 6.0, 18.0, "photo: lower corners, rough reading off the crop")
    # hand welts: mean of both sides, |u|
    welt_top_u: float = par(134.5, 124.0, 145.0, "photo: mean of 143 (R) and 126 (L)")
    welt_top_d: float = par(546.0, 538.0, 556.0, "photo: mean of 542 (R) and 550 (L)")
    welt_bot_u: float = par(195.0, 180.0, 205.0, "photo: 195 on both sides")
    welt_bot_d: float = par(685.5, 675.0, 696.0, "photo: mean of 682 (R) and 689 (L)")
    welt_asym: float = par(0.0, 0.0, 1.0, "assumed: 0 = symmetric; 1 = each side as it reads in the photo", "")
    welt_width: float = par(17.0, 14.0, 20.0, "photo: welt_width")
    # main zip
    main_zip_u: float = par(-39.0, -44.0, -34.0, "photo: main_zip_u; right half below the break")
    zip_break_u: float = par(-46.0, -52.0, -40.0, "photo: right_zip_break; right half at the break")
    main_zip_bottom_d: float = par(672.0, 655.0, 690.0, "photo: main_zip_bottom_d")
    lapel_zip_len: float = par(187.0, 165.0, 205.0, "photo: lapel_edge_L; upper run of the right half, set it to the lapel's edge length")
    zip_lean: float = par(16.0, 10.0, 22.0, "photo: upper run of the right half from vertical, (-46, 272) to (-98, 90)", "deg")
    zip_tip_gap: float = par(0.0, 0.0, 30.0, "assumed: how far short of the lapel point the left half stops; teeth look about 20 mm short")
    # pocket zips
    chest_u0: float = par(46.0, 40.0, 54.0, "photo: chest_slant_zip, front end")
    chest_d0: float = par(222.0, 215.0, 228.0, "photo: chest_slant_zip, front end")
    chest_u1: float = par(157.0, 148.0, 165.0, "photo: chest_slant_zip, side end")
    chest_d1: float = par(194.0, 186.0, 202.0, "photo: chest_slant_zip, side end")
    side_u0: float = par(120.0, 112.0, 128.0, "photo: side_zip_R, top")
    side_d0: float = par(320.0, 310.0, 330.0, "photo: side_zip_R, top")
    side_u1: float = par(172.0, 163.0, 180.0, "photo: side_zip_R, bottom")
    side_d1: float = par(490.0, 480.0, 500.0, "photo: side_zip_R, bottom")
    zip_window: float = par(9.0, 7.0, 12.0, "photo: opening round the teeth of the D zip, about 20 px in the crop")
    zip_box: float = par(9.0, 7.5, 12.0, "photo: stitch row to zip centre line, rough reading off the crop")
    # bags: nothing of them shows
    hand_bag_w: float = par(140.0, 115.0, 145.0, "assumed: from the lower mouth end towards the front")
    hand_bag_depth: float = par(95.0, 70.0, 105.0, "assumed: below the lower mouth end, clear of the hem")
    chest_bag_depth: float = par(150.0, 120.0, 170.0, "assumed: below the front end of the zip")
    side_bag_w: float = par(105.0, 90.0, 115.0, "assumed: from the lower mouth end towards the front")
    side_bag_depth: float = par(45.0, 30.0, 55.0, "assumed: stops above the hand pocket")
    bag_r: float = par(25.0, 12.0, 28.0, "assumed: rounded bottom corners")


# ---------------------------------------------------------------- drawing helpers
def _xy(pp, u, d):
    return np.array(to_job(u, d, "L", cf=pp.cf))


def _join(*runs):
    return np.vstack([runs[0]] + [r[1:] for r in runs[1:]])


def _even(P, step):
    n = max(2, round(length(P) / step))
    return np.array([at(P, k / n) for k in range(n + 1)])


def _arc(c, r, a0, a1):
    """Arc in degrees, chords of about 2.6 mm but never more than 22.5 degrees each."""
    n = max(math.ceil(abs(a1 - a0) / 22.5), round(math.radians(abs(a1 - a0)) * r / 2.6))
    t = np.radians(np.linspace(a0, a1, n + 1))
    return np.c_[c[0] + r * np.cos(t), c[1] + r * np.sin(t)]


def _u(x0, x1, y_side, y_front, y_bot, r):
    """Side (down), rounded bottom, front (up) of a pocket whose top is at y_side on the left and y_front on the right."""
    bottom = _join(_arc((x0 + r, y_bot + r), r, 180, 270), polyline((x0 + r, y_bot), (x1 - r, y_bot)), _arc((x1 - r, y_bot + r), r, 270, 360))
    return polyline((x0, y_side), (x0, y_bot + r)), bottom, polyline((x1, y_bot + r), (x1, y_front))


def _frame(a, b, half, end):
    """Closed rectangle round the line a-b."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    t = (b - a) / np.linalg.norm(b - a)
    n = np.array([-t[1], t[0]]) * half
    p, q = a - t * end, b + t * end
    return np.array([p + n, q + n, q - n, p - n, p + n])


def _zip_lines(pp, name, a, b, pull="start"):
    """A pocket zip: teeth, the cut window they show through, one row of topstitching round it."""
    return [Line(name, "zip", np.array([a, b]), pull=pull), Line(f"slit_{name}", "slit", _frame(a, b, pp.zip_window / 2, 2.0)),
            Line(f"box_{name}", "stitch", _frame(a, b, pp.zip_box, 7.0))]


def _inset(part, d):
    R = part.polygon().buffer(-d, join_style=2).exterior
    return np.array(R.coords)


# ---------------------------------------------------------------- patches
def d_panel(pp):
    """Large D on the left chest. Edges, CCW: top (front -> side), curve (round the side to the chamfer), chamfer (-> front), front (up).
    The panel is stitched down all round, so panel and front together ARE the pocket behind its zip: no bag, no cut in the front."""
    x1, y1 = _xy(pp, pp.d_front_u, pp.d_top_d)
    T = np.array([x1 - pp.d_top_len, y1])
    W = np.array([x1 - pp.d_width, y1 - pp.d_widest])
    C = np.array([x1 - pp.d_chamfer_w, y1 - pp.d_front_len - pp.d_chamfer_h])
    L = np.array([x1 - pp.d_low, C[1] - pp.d_sag])
    F = np.array([x1, y1 - pp.d_front_len])
    k = pp.d_full
    q1 = bezier(T, T + [k * (W[0] - T[0]), 0], W + [0, k * (T[1] - W[1])], W, 60)
    q2 = bezier(W, W - [0, 0.5523 * (W[1] - L[1])], L - [0.5523 * (L[0] - W[0]), 0], L, 60)
    q3 = bezier(L, L + [0.4 * (C[0] - L[0]), 0], C - [0.33 * (C[0] - L[0]), 0.5 * (C[1] - L[1])], C, 40)
    part = Part("pocket_D_L", "pocket", dict(top=polyline((x1, y1), T), curve=_even(_join(q1, q2, q3), 8.0), chamfer=polyline(C, F), front=polyline(F, (x1, y1))),
                allowance={"*": 8.0}, layer=1, spec=dict(glue_to=["front_L"]), note="stitched down all round; the zip opens into the space behind it")
    xz, y0 = x1 - pp.d_zip_in, y1 - pp.d_zip_top
    a, b = (xz, y0), (xz, y0 - pp.d_zip_len)
    teeth, slit, _ = _zip_lines(pp, "d_zip", a, b)
    o, e = pp.zip_box + 3.0, 7.0                       # centre of a double row, 6 mm apart
    q = _frame(a, b, o, e)                             # a is the top end, so +n is the front side
    part.lines = [teeth, slit] + [Line(f"stitch_d_zip_{n}", "stitch", q[i:i + 2], width=6.0) for i, n in enumerate(("front", "bottom", "side", "top"))]
    part.lines.append(Line("stitch_D", "stitch", _inset(part, 5.0), width=4.0))
    return part


def patch_pocket(pp):
    """Patch pocket on the D. Edges, CCW: top (open, front -> side), side (down), bottom (with both rounded corners), front (up)."""
    x0, yt = _xy(pp, pp.pocket_u + pp.patch_w / 2, pp.flap_top_d + pp.patch_drop)
    x1, yb = _xy(pp, pp.pocket_u - pp.patch_w / 2, pp.patch_bottom_d)
    s, b, f = _u(x0, x1, yt, yt, yb, pp.patch_r)
    i = 5.0
    row = _join(*_u(x0 + i, x1 - i, yt, yt, yb + i, max(pp.patch_r - i, 1.0)))
    return Part("pocket_patch_L", "pocket_patch", dict(top=polyline((x1, yt), (x0, yt)), side=s, bottom=b, front=f), allowance={"*": 8.0, "top": 20.0},
                lines=[Line("stitch_patch", "stitch", row, width=4.0)], layer=2, spec=dict(glue_to=["pocket_D_L"]), note="top edge stays open")


def pocket_flap(pp):
    """Flap over the patch. Edges, CCW: top (sewn, front -> side), side (down), lower (dips to a soft point in the middle), front (up)."""
    x0, yt = _xy(pp, pp.pocket_u + pp.flap_w / 2, pp.flap_top_d)
    x1, ys, r = x0 + pp.flap_w, yt - pp.flap_side, pp.flap_r
    tip = np.array([(x0 + x1) / 2, ys - pp.flap_dip])
    A, B = np.array([x0 + r, ys]), np.array([x1 - r, ys])
    h = tip[0] - A[0]
    half = _even(bezier(A, A + [0.42 * h, 0], tip - [0.2 * h, 0], tip, 60), 4.0)
    lower = _join(_arc((x0 + r, ys + r), r, 180, 270), half, (half * [-1, 1] + [2 * tip[0], 0])[::-1], _arc((x1 - r, ys + r), r, 270, 360))
    lower[-1] = (x1, ys + r)
    part = Part("pocket_flap_L", "pocket_flap", dict(top=polyline((x1, yt), (x0, yt)), side=polyline((x0, yt), (x0, ys + r)), lower=lower, front=polyline((x1, ys + r), (x1, yt))),
                allowance={"*": 6.0, "top": 10.0}, points=[Point("snap_flap", "snap", (float(tip[0]), float(tip[1] + pp.snap_up)), pp.snap_dia)],
                layer=3, spec=dict(glue_to=["pocket_patch_L", "pocket_D_L"]), note="sewn along the top, closed by one snap")
    part.lines = [Line("stitch_flap", "stitch", _inset(part, 4.0))]
    return part


def welt_line(pp, side):
    """Centre line of a hand welt, top then bottom, in LEFT coordinates. At welt_asym = 1 each side is as read in the photo;
    the symmetric default leaves a residual of 8.5 mm across and 4 mm down at the top end, 3.5 mm down at the bottom end."""
    s = pp.welt_asym * (1.0 if side == "R" else -1.0)
    return _xy(pp, pp.welt_top_u + 8.5 * s, pp.welt_top_d - 4.0 * s), _xy(pp, pp.welt_bot_u, pp.welt_bot_d - 3.5 * s)


def hand_welt(pp, side="L"):
    """Leather welt over a hand pocket. Edges, CCW (left): top, mouth (the free edge, towards the side seam), bottom, attach (sewn, front side)."""
    a, b = welt_line(pp, side)
    q = _frame(a, b, pp.welt_width / 2, 0.0)           # a+n, b+n, b-n, a-n; +n is the front side
    t = (b - a) / np.linalg.norm(b - a)
    m = _frame(a, b, pp.welt_width / 2 - 2.5, -2.5)
    part = Part("pocket_welt_L", "pocket_welt", dict(top=polyline(q[0], q[3]), mouth=polyline(q[3], q[2]), bottom=polyline(q[2], q[1]), attach=polyline(q[1], q[0])),
                allowance={"*": 8.0, "mouth": 20.0}, lines=[Line("stitch_welt", "stitch", np.array([m[3], m[0], m[1], m[2]]))],
                grain=(float(-t[0]), float(-t[1])), layer=1, spec=dict(glue_to=["front_L"]), note="mouth edge is a fold and stays open; the hand goes in from the side")
    return part if side == "L" else part.mirrored()


# ---------------------------------------------------------------- lines on the fronts
def _main_zip(pp, front):
    """Zip half of a front in LEFT coordinates, bottom to top."""
    E = np.asarray(front.edges["opening"], float) * ([-1.0, 1.0] if front.side == "R" else [1.0, 1.0])
    y_brk = float(E[-1, 1])
    y0 = float(_xy(pp, 0.0, pp.main_zip_bottom_d)[1])
    if not E[0, 1] < y0 < y_brk - 20.0:
        raise ValueError(f"main zip bottom y={y0:.0f} is not on the opening edge ({E[0, 1]:.0f} .. {y_brk:.0f})")
    if front.side == "R":
        x, t = pp.cf + pp.zip_break_u, math.radians(pp.zip_lean)
        return np.array([[pp.cf + pp.main_zip_u, y0], [x, y_brk], [x - pp.lapel_zip_len * math.sin(t), y_brk + pp.lapel_zip_len * math.cos(t)]])
    o = np.argsort(E[:, 1], kind="stable")
    ys = np.linspace(y0, y_brk, 24)
    return np.c_[np.interp(ys, E[o, 1], E[o, 0]) - 1.0, ys]


def front_lines(pp, front):
    """Lines to add to a front Part, in that part's own coordinates.

    Both: main_zip_<side>, its topstitch, slit_welt_<side>. Left: chest_zip_L, placement_D_L. Right: side_zip_R. A pocket zip comes
    with slit_<name> (cut window) and box_<name> (topstitch). The left main zip's teeth stand about 9 mm outside the hide below the
    break (edge at u = -30, teeth at -39), so its line follows the opening edge 1 mm inside it, where the tape is sewn.
    """
    s, Z = front.side, _main_zip(pp, front)
    row = np.array(LineString(Z).offset_curve(8.0, join_style=2).coords)      # 8 mm to the left of the upward path: on the hide
    out = [Line(f"main_zip_{s}", "zip", Z, pull="end" if s == "L" else "none"), Line(f"stitch_main_zip_{s}", "stitch", row)]
    if s == "L":
        out += _zip_lines(pp, "chest_zip_L", _xy(pp, pp.chest_u0, pp.chest_d0), _xy(pp, pp.chest_u1, pp.chest_d1))
        D = d_panel(pp).outline()
        out.append(Line("placement_D_L", "placement", np.vstack([D, D[:1]])))
    else:
        out += _zip_lines(pp, "side_zip_R", _xy(pp, pp.side_u0, pp.side_d0), _xy(pp, pp.side_u1, pp.side_d1))
    a, b = welt_line(pp, s)
    t = (b - a) / np.linalg.norm(b - a) * 8.0
    out.append(Line(f"slit_welt_{s}", "slit", np.array([a + t, b - t])))
    if s == "R":
        for l in out:
            l.pts = np.asarray(l.pts, float) * [-1.0, 1.0]
    return out


def zip_lengths(front_L, front_R, lapel_L, pp=None):
    """(left, right) total length of the two main zip halves, which must be equal. Left = its run on the opening edge + the lapel's
    outer edge; right = its lower + upper run. Uses the main_zip lines already on the fronts, else draws them from `pp`."""
    pp = pp or PocketParams()

    def run(front):
        have = [l.pts for l in front.lines if l.name == f"main_zip_{front.side}"]
        return length(have[0] if have else _main_zip(pp, front))
    return run(front_L) + lapel_L.length("outer") - pp.zip_tip_gap, run(front_R)


# ---------------------------------------------------------------- bags
def bag(pp, which):
    """Inner pocket bag: 'hand_L', 'hand_R', 'chest_L' or 'side_R'. Cut two each; base 'bag', not for the drape.
    The mouth edge lies on the centre line of the opening. Edges, CCW (left): top, mouth, side, bottom, front (chest: no top, the mouth is the top)."""
    if which not in BAGS:
        raise ValueError(f"no bag {which!r}; choose from {', '.join(BAGS)} (the D panel is its own pocket, see d_panel)")
    kind, s = which.split("_")
    if kind == "chest":
        a, b = _xy(pp, pp.chest_u0, pp.chest_d0), _xy(pp, pp.chest_u1, pp.chest_d1)
        sd, bt, fr = _u(b[0], a[0], b[1], a[1], a[1] - pp.chest_bag_depth, pp.bag_r)
        E = dict(mouth=polyline(a, b), side=sd, bottom=bt, front=fr)
    else:
        a, b = welt_line(pp, s) if kind == "hand" else (_xy(pp, pp.side_u0, pp.side_d0), _xy(pp, pp.side_u1, pp.side_d1))
        w, dep = (pp.hand_bag_w, pp.hand_bag_depth) if kind == "hand" else (pp.side_bag_w, pp.side_bag_depth)
        x1 = b[0] + w
        if x1 - a[0] < 20.0:
            raise ValueError(f"bag {which}: its top edge would be {x1 - a[0]:.0f} mm, widen the bag")
        sd, bt, fr = _u(b[0], x1, b[1], a[1], b[1] - dep, pp.bag_r)
        E = dict(top=polyline((x1, a[1]), a), mouth=polyline(a, b), side=sd, bottom=bt, front=fr)
    part = Part(f"bag_{kind}_L", "bag", E, allowance={"*": 10.0}, layer=-1, note="lining, cut 2; the mouth is sewn to the opening")
    return part if s == "L" else part.mirrored()


# ---------------------------------------------------------------- placement check
def check_placement(front, parts, margin=DEFAULT_MARGIN):
    """Reasons why the pockets do not fit this front; empty when they do. Add front_lines() to the front first: an opening without
    its cut line is reported. `parts` is an iterable or dict of Parts; only those of the front's side count."""
    s = front.side
    parts = {p.name: p for p in (parts.values() if isinstance(parts, dict) else parts) if p.side == s and p.base.startswith(("pocket", "bag"))}
    F, geo = front.polygon(), {n: p.polygon() for n, p in parts.items()}
    inner, big = F.buffer(-margin), F.buffer(0.01)
    lines = {l.name: l for l in front.lines}
    out = [f"{n}: {m}" for n, p in parts.items() for m in p.problems()]

    def ring(l):
        P = np.asarray(l.pts, float)
        return Polygon(P) if len(P) > 3 and np.allclose(P[0], P[-1]) else LineString(P)

    def apart(n1, g1, n2, g2, gap):
        if g1.distance(g2) < gap:
            out.append(f"{n1} is {g1.distance(g2):.1f} mm from {n2}, needs {gap:g}")

    for n, g in geo.items():
        if not inner.covers(g):
            out.append(f"{n} is not inside {front.name} with {margin:g} mm to spare")
    for n, l in lines.items():
        if l.kind == "roll":
            continue
        ours = n.startswith(("chest_zip", "side_zip", "slit_", "box_", "placement_"))
        if not (inner if ours else big).covers(ring(l) if ours else LineString(l.pts)):
            out.append(f"line {n} is not inside {front.name}" + (f" with {margin:g} mm to spare" if ours else ""))
    D, patch, flap, welt = (geo.get(f"pocket_{k}_{s}") for k in ("D", "patch", "flap", "welt"))
    boxes = {n: ring(l) for n, l in lines.items() if n.startswith("box_")}
    main = lines.get(f"main_zip_{s}")
    if D is not None:
        for n, g in (("patch", patch), ("flap", flap)):
            if g is not None and not D.buffer(-margin).covers(g):
                out.append(f"pocket_{n}_{s} is not on the D panel with {margin:g} mm to spare")
        if welt is not None:
            apart(f"pocket_welt_{s}", welt, "the D panel", D, margin)
        st = [l for l in parts[f"pocket_D_{s}"].lines if "d_zip" in l.name]
        for n, g in (("patch", patch), ("flap", flap)):
            if g is not None:
                for l in st:
                    half = l.width / 2
                    if g.distance(ring(l)) < half + 2.0:
                        out.append(f"{l.name} runs into pocket_{n}_{s}")
    if flap is not None and patch is not None:
        fb, pb = flap.bounds, patch.bounds
        if not (fb[0] < pb[0] and fb[2] > pb[2]):
            out.append("flap is not wider than the patch pocket on both sides")
        if not flap.covers(LineString(parts[f"pocket_patch_{s}"].edges["top"])) or fb[1] > pb[3] - 20.0:
            out.append("flap does not cover the open top of the patch pocket")
    if welt is not None:
        slit = lines.get(f"slit_welt_{s}")
        if slit is None:
            out.append(f"no cut in {front.name} behind pocket_welt_{s}")
        elif not welt.buffer(-2.0).covers(ring(slit)):
            out.append(f"slit_welt_{s} is not hidden behind its welt")
    for n, b in boxes.items():
        for m in ("D", "patch", "flap", "welt"):
            if geo.get(f"pocket_{m}_{s}") is not None:
                apart(n, b, f"pocket_{m}_{s}", geo[f"pocket_{m}_{s}"], 3.0)
    for n, p in parts.items():
        if p.base == "bag":
            k = n.split("_")[1]
            cut = lines.get(f"slit_welt_{s}" if k == "hand" else f"slit_{k}_zip_{s}")
            if cut is None:
                out.append(f"no cut in {front.name} for {n}")
            elif ring(cut).distance(SPoint(*p.at("mouth", 0.5))) > 3.0:
                out.append(f"{n} does not open at its cut")
        if main is not None:
            apart(n, geo[n], main.name, ring(main), margin)
    return out
