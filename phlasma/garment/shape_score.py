"""Deterministic shape score of a garment front view against a traced reference (0..10 per part, 10 = same shape).

Seam gap, stretch and penetration say a drape is physically sound; they say nothing about whether it is the right garment. This module
compares two `garment-layout/1` files: a reference traced from a photo and a candidate made from a flat pattern or a drape
(see `layout_from.py`). No learned model and no image similarity: every number is a named geometric measure in millimetres.

Measures
  iou     region overlap |A n B| / |A u B| (Jaccard index)
  assd    average symmetric surface distance, mm: mean distance between the two outlines, both ways
  hd95    95th percentile symmetric Hausdorff distance, mm
  frechet discrete Frechet distance of two open curves, mm (Eiter and Mannila 1994)
  width   RMS difference of the horizontal width profile after the one width factor (taper error), mm
  rough   RMS distance of an outline from its own 10 mm Gaussian-smoothed self, mm, sharp design corners left out
  wiggle  excess total absolute curvature: how much more the outline turns than the reference's, as a fraction (ragged or wavy edges)

Order: outer silhouette first. The total is capped at silhouette + 1 and at weakest group + 3, so neat details cannot buy back a wrong
outline and a missing collar cannot be averaged away.

Girth is not visible in a photo. A hanging coat is a tube: what the camera sees is narrower than the same coat pressed flat, by an unknown
amount. So body girth is never read off the outline. It comes from the size chart (`"measures": {"chest_flat": mm}` on the reference,
scored on a flat candidate), and the outline gets ONE width factor per coat, fitted on the rows below the cuffs where the body's sides
show. What is left after that one factor, the taper, is scored. Factors are limited (FLAT_X, WORN_X); outside them is a fault.
Each height is treated as an ellipse: parts near centre front keep their distance from it, parts near the side seam are foreshortened.
Sleeves: the body hides the inner edge above the cuff, so a sleeve is judged on what shows, its outer edge, its length and its cuff
width, the cuff with one limited factor for both sleeves (SLEEVE_X).

Sleeves are swung about the shoulder to the reference's hang angle and laid where the reference sleeves lie before the outline is
compared: where a sleeve hangs is pose, not pattern.

Scale of a worn coat: the reference is scaled so that its drop from the back-neck seam to the lowest hem equals the coat's measured
length. Cloth runs over the shoulder blades and chest, so a worn coat drops less than it measures. `score_both` therefore enlarges
the worn layout by (its own pattern's length / its drop), the same convention, limited to DROP_X. It is computed from the candidate's
own pattern, not fitted to the reference, so a coat cut too short still reads short. Edges are measured before it.

Calibration, 1 Jan 2027: blind judges put the lead coat 1.7 points under this score, and named what it forgave. Hence: every detail is also graded on the HEIGHT of its
top and bottom (`height`, no slack for a worn coat), the outline
and taper of a worn coat are graded more strictly (`sil_assd_worn`, `taper_worn`), and a clean edge earns nothing for a wrong shape.
A second round the same day found this score 2.6 points too kind to a coat whose chest panel was squeezed by a fifth of its width: a worn chest panel, pocket and flap are now also graded on their left and right edges (`side`).
A pass of a worn coat (`score_both`) needs the numbers AND at least three blind judges with a median of 8 or more; without them `pass` is false and `numbers_pass` tells.

Blind spot, by construction: a coat whose girth is wrong by the same share at every height is caught only by the chart, and a worn coat
has no chart check. A drape therefore passes only together with its flat pattern (`score_both`; `--state` on the command line).
Small parts of a worn coat get 1.5x tolerance for folds; outline and edges get none.

  python -m phlasma.garment.shape_score REFERENCE.json CANDIDATE.json [--json out.json] [--overlay out.svg]
  python -m phlasma.garment.shape_score REFERENCE.json JOB.json                                   (flat pattern)
  python -m phlasma.garment.shape_score REFERENCE.json JOB.json --state garment_state.npz         (drape)
Exit code 0 = pass, 1 = fail. Pass needs silhouette >= 9, every other group >= 8 and no missing part.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from functools import lru_cache

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Polygon, box
from shapely.ops import unary_union

SCHEMA = "garment-layout/1"
STEP = 2.0              # mm, outline sampling
MAX_SHIFT = 15.0        # mm, whole-garment registration allowed before scoring
FLAT_X = (0.78, 1.02)   # width seen / width pressed flat; 2/pi = 0.64 is a round tube, 1 a pressed coat
WORN_X = (0.95, 1.35)   # width seen on the hanger / width seen on a body
SLEEVE_X = (0.64, 1.02), (0.85, 1.35)   # the same two, for sleeves (flat, worn)
DROP_X = (1.0, 1.04)    # pattern length / drop when worn; more than this is cloth bunching up, which is not forgiven
GIRTH_RATIO = 1.15      # flat / hanging width assumed for a worn coat scored without its pattern
RAMP = (-40.0, -250.0)  # mm, height range over which the factor comes in (shoulder line to underarm)
PASS_SIL, PASS_GROUP = 9.0, 8.0
HUNG_WIDTH = 0.05        # a hung coat against a picture of a hung coat: the fitted width may be off by this much
JUDGES, PASS_JUDGES = 3, 8.0     # blind judges needed, and their median out of 10

GROUPS = {              # group: (weight, parts)
    "silhouette": (0.25, ()),
    "collar": (0.25, ("collar_leaf_wR", "collar_leaf_wL", "snap_collar_wR", "snap_collar_wL")),
    "lapels": (0.15, ("lapel_wR", "lapel_wL", "neck_opening", "snap_lapel_wR", "snap_lapel_wL")),
    "d_panel": (0.07, ("d_panel",)),
    "pockets": (0.06, ("pocket", "pocket_flap", "welt_wR", "welt_wL", "snap_flap")),
    "zips": (0.10, ("zip_main_lower", "zip_main_upper_wR", "zip_main_upper_wL", "zip_chest_diag", "zip_chest_vert", "zip_hand_wR")),
    "epaulettes": (0.02, ("epaulette_wR", "epaulette_wL")),
    "hem": (0.08, ("hem_wR", "hem_wL")),
    "edges": (0.05, ()),
}
# (full marks at or under, zero at or over), mm unless noted. The full-mark ends sit just above the spread between two people
# tracing the same photo, so a perfect coat is not marked down for tracing noise.
TOL = {
    "sil_assd": (4.0, 30.0), "sil_iou": (0.04, 0.25), "width": (8.0, 60.0), "length": (8.0, 70.0), "shoulder": (8.0, 50.0),
    "sleeve_outer": (5.0, 30.0), "sleeve_len": (10.0, 80.0), "sleeve_width": (6.0, 40.0), "chest": (15.0, 80.0), "taper": (4.0, 25.0),
    "assd": (3.0, 22.0), "iou": (0.10, 0.60), "frechet": (8.0, 60.0), "angle": (3.0, 25.0), "len_ratio": (0.06, 0.5),
    "point": (6.0, 40.0), "corner": (8.0, 30.0), "rise": (8.0, 35.0), "rough": (0.45, 1.3),
    "wiggle": (0.40, 1.3),
    "height": (5.0, 30.0), "side": (6.0, 30.0), "sil_assd_worn": (4.0, 20.0), "taper_worn": (6.0, 18.0),
    "crown": (10.0, 90.0), "leaf_slope": (4.0, 24.0), "neck_width": (8.0, 140.0), "hung_width": (10.0, 160.0), "sleeve_gap": (2.0, 25.0), "zip_join": (3.0, 25.0),
}


def grade(v, key, slack=1.0):
    """10 at or under the good end, 0 at or over the bad end, straight line between."""
    a, b = TOL[key]
    a, b = a * slack, b * slack
    return float(np.clip((b - v) / (b - a), 0.0, 1.0) * 10.0)


# ---------------------------------------------------------------- geometry
def _poly(pts):
    p = Polygon(pts)
    if not p.is_valid:
        p = p.buffer(0)
    if isinstance(p, MultiPolygon):
        p = max(p.geoms, key=lambda g: g.area)
    return Polygon(p.exterior)


def resample(pts, closed, step=STEP):
    """Points evenly spaced along a polyline (closed: last segment back to the start, no repeated point)."""
    p = np.asarray(pts, float)
    if closed:
        p = np.vstack([p, p[:1]])
    s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    keep = np.r_[True, np.diff(s) > 1e-9]
    p, s = p[keep], s[keep]
    n = max(int(round(s[-1] / step)), 2)
    t = np.linspace(0.0, s[-1], n + 1)
    q = np.c_[np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])]
    return q[:-1] if closed else q


def _ring(poly):
    return resample(np.array(poly.exterior.coords)[:-1], True)


def surface_distances(a, b):
    """(assd, hd95) of two sampled outlines."""
    d = np.r_[cKDTree(b).query(a)[0], cKDTree(a).query(b)[0]]
    return float(d.mean()), float(np.percentile(d, 95))


def iou(p, q):
    u = p.union(q).area
    return float(p.intersection(q).area / u) if u else 0.0


def frechet(a, b):
    """Discrete Frechet distance."""
    d = np.hypot(a[:, None, 0] - b[None, :, 0], a[:, None, 1] - b[None, :, 1])
    c = np.empty_like(d)
    c[0] = np.maximum.accumulate(d[0])
    for i in range(1, len(a)):
        c[i, 0] = max(c[i - 1, 0], d[i, 0])
        m = np.minimum(c[i - 1, 1:], c[i - 1, :-1])
        for j in range(1, len(b)):
            c[i, j] = max(d[i, j], min(m[j - 1], c[i, j - 1]))
    return float(c[-1, -1])


def width_profile(poly, ys):
    """Outer width at each height (leftmost to rightmost), nan where the shape is absent."""
    x0, _, x1, _ = poly.bounds
    out = []
    for y in ys:
        g = poly.intersection(LineString([(x0 - 1, y), (x1 + 1, y)]))
        out.append(np.nan if g.is_empty else g.bounds[2] - g.bounds[0])
    return np.array(out)


def roughness(pts, closed, sigma=10.0, corner_r=18.0, guard=14.0):
    """(rms mm, length mm) of an outline against its own smoothed self, away from real corners (bends of the smoothed curve tighter than
    corner_r) and, for open curves, away from the ends."""
    p = resample(pts, closed, 1.0)
    if len(p) < 4 * guard:
        return None, 0.0
    mode = "wrap" if closed else "nearest"
    s = gaussian_filter1d(p, sigma, axis=0, mode=mode)
    # smoothing pulls a curve inwards by about sigma^2 k / 2; compare against the same curve smoothed again and corrected
    s = 2 * s - gaussian_filter1d(s, sigma, axis=0, mode=mode)
    w = gaussian_filter1d(p, 12.0, axis=0, mode=mode)
    d = np.gradient(w, axis=0)
    dd = np.gradient(d, axis=0)
    k = np.abs(d[:, 0] * dd[:, 1] - d[:, 1] * dd[:, 0]) / np.maximum(np.hypot(d[:, 0], d[:, 1]) ** 3, 1e-9)
    bad = k > 1.0 / corner_r
    g = int(guard)
    idx = np.nonzero(bad)[0]
    ok = np.ones(len(p), bool)
    for o in range(-g, g + 1):
        j = idx + o
        ok[j % len(p) if closed else j[(j >= 0) & (j < len(p))]] = False
    if not closed:
        ok[:g] = ok[-g:] = False
    if ok.sum() < 15:
        return None, 0.0
    r = np.hypot(*(p - s).T)[ok]
    return float(np.sqrt((r ** 2).mean())), float(ok.sum())


def total_turn(pts, closed, sigma=5.0):
    """Total absolute curvature (radians) of an outline after a 5 mm Gaussian: a clean convex shape gives 2 pi, every wave adds more."""
    p = resample(pts, closed, 1.0)
    if not closed and len(p) < 6 * sigma + 4:
        return 0.0
    p = gaussian_filter1d(p, sigma, axis=0, mode="wrap" if closed else "nearest")
    d = np.diff(np.vstack([p, p[:2]]) if closed else p, axis=0)
    if not closed:
        k = int(3 * sigma)
        d = d[k:-k]
    return float(np.abs(np.diff(np.unwrap(np.arctan2(d[:, 1], d[:, 0])))).sum())


def axis_angle(poly):
    """Angle of a long region's principal axis from straight down, degrees, + towards +x."""
    p = np.array(poly.exterior.coords)[:-1]
    lo = poly.bounds
    n = max(int((lo[2] - lo[0]) // 6), 4), max(int((lo[3] - lo[1]) // 6), 4)
    gx, gy = np.meshgrid(np.linspace(lo[0], lo[2], n[0]), np.linspace(lo[1], lo[3], n[1]))
    from shapely import contains_xy
    m = contains_xy(poly, gx.ravel(), gy.ravel())
    q = np.c_[gx.ravel(), gy.ravel()][m] if m.sum() > 10 else p
    q = q - q.mean(0)
    v = np.linalg.svd(q, full_matrices=False)[2][0]
    if v[1] > 0:
        v = -v
    return math.degrees(math.atan2(v[0], -v[1]))


# ---------------------------------------------------------------- layouts
def load(path):
    with open(path) as fh:
        d = json.load(fh)
    check(d)
    return d


def check(d):
    if d.get("schema") != SCHEMA or d.get("units") != "mm" or d.get("view") != "front" or d.get("pose") not in ("flat", "worn"):
        raise ValueError("need schema garment-layout/1, view front, units mm, pose flat or worn")
    for k in ("silhouette", "body", "sleeve_wR", "sleeve_wL"):
        if k not in d["parts"]:
            raise ValueError(f"layout has no {k}")
    need = {"region": 3, "line": 2, "point": 1}
    for k, v in d["parts"].items():
        p = np.asarray(v["pts"], float)
        if p.ndim != 2 or p.shape[1] != 2 or len(p) < need[v["type"]] or not np.isfinite(p).all():
            raise ValueError(f"{k}: bad points")


def from_pixels(parts, cf_x, nape_y, mm_per_px, pose="flat", source=""):
    """Pixel trace (y down) to a layout: origin at centre front, back-neck seam."""
    out = {k: {"type": v["type"], "pts": [[round((x - cf_x) * mm_per_px, 2), round((nape_y - y) * mm_per_px, 2)] for x, y in v["pts"]]}
           for k, v in parts.items() if not k.startswith("_")}
    return {"schema": SCHEMA, "view": "front", "pose": pose, "units": "mm", "source": source, "parts": out}


def _register(ref, sil, cand):
    """Translation (mm, clipped to MAX_SHIFT) that best lays the candidate body on the part of the reference body outline that is really
    visible, i.e. lies on the silhouette (translation-only ICP)."""
    a = _ring(ref)
    a = a[cKDTree(_ring(sil)).query(a)[0] < 4.0]
    b = _ring(cand)
    t = np.zeros(2)
    for _ in range(40):
        step = (a - (b + t)[cKDTree(b + t).query(a)[1]]).mean(0)
        t = np.clip(t + step, -MAX_SHIFT, MAX_SHIFT)
        if np.hypot(*step) < 0.02:
            break
    return t


def _visible_rows(R, body):
    """Heights below the reference cuffs and above both hems, where the body's sides are visible."""
    top = min(R["sleeve_wR"].bounds[1], R["sleeve_wL"].bounds[1]) - 8
    return np.linspace(max(R["body"].bounds[1], body.bounds[1]) + 45, top, 30)


def _fit_factor(a, b, lim):
    """(raw, limited) least-squares factor that takes widths b to widths a."""
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < 5:
        return 1.0, 1.0
    f = float((a[m] * b[m]).sum() / (b[m] ** 2).sum())
    return f, float(np.clip(f, *lim))


@lru_cache(maxsize=256)
def _ellipse(r):
    """Table (arc share u, x / quarter arc) of an ellipse whose half width is r times its quarter perimeter; r = 1 is flat."""
    t = np.linspace(0.0, math.pi / 2, 721)
    if r >= 0.999:
        return np.array([0.0, 1.0]), np.array([0.0, 1.0])
    lo, hi = 0.0, 3.0
    for _ in range(60):                    # depth b with a = r and quarter perimeter 1
        b = (lo + hi) / 2
        ds = np.hypot(r * np.cos(t), b * np.sin(t))
        if ((ds[1:] + ds[:-1]) / 2 * np.diff(t)).sum() < 1.0:
            lo = b
        else:
            hi = b
    s = np.r_[0.0, np.cumsum((ds[1:] + ds[:-1]) / 2 * np.diff(t))]
    return s / s[-1], r * np.sin(t)


def _true_girth(body, rows):
    """A flat layout shows the front only. Give the body the width of the pressed coat (half the girth, front and back together) at each
    height where the pattern has both: a front cut wider than the back wraps round the side and is not seen from the front."""
    rows = sorted(rows)
    y, w = np.array(rows).T
    tube = Polygon(np.r_[np.c_[-w / 2, y], np.c_[w / 2, y][::-1]])
    x0, y0, x1, y1 = body.bounds
    above = body.intersection(box(x0 - 1, y.max(), x1 + 1, y1 + 1))
    below = body.intersection(box(x0 - 1, y0 - 1, x1 + 1, y.min()))
    lim = np.interp(y.min(), y, w) / 2
    g = unary_union([tube.buffer(0.2), above.buffer(0.2), below.intersection(box(-lim, y0 - 1, lim, y.min() + 1)).buffer(0.2)])
    return _poly(np.array((max(g.geoms, key=lambda q: q.area) if isinstance(g, MultiPolygon) else g).exterior.coords))


def _rewrap(p, body, fx, r_from, r_to):
    """Move points from a tube seen at half width r_from * L to one seen at r_to * L (same cloth, L = quarter girth at that height)."""
    ys = np.linspace(body.bounds[1] + 2, RAMP[1] - 10, 60)
    half = width_profile(body, ys) / 2
    L = np.interp(p[:, 1], ys, half) / r_from
    ua, xa = _ellipse(round(r_from, 3))
    ub, xb = _ellipse(round(r_to, 3))
    q = np.abs(p[:, 0]) / L
    u = np.interp(q, xa, ua)
    x = np.interp(u, ub, xb) * L * np.sign(p[:, 0])
    w = np.clip((RAMP[0] - p[:, 1]) / (RAMP[0] - RAMP[1]), 0.0, 1.0)
    w = w * w * (3 - 2 * w)
    return np.c_[(1 - w) * p[:, 0] + w * x, p[:, 1]]


def _outer(poly, ys, k):
    """x of a sleeve's outer edge at each height, nan where the sleeve is absent."""
    x0, _, x1, _ = poly.bounds
    gs = [poly.intersection(LineString([(x0 - 1, y), (x1 + 1, y)])) for y in ys]
    return np.array([np.nan if g.is_empty else g.bounds[0 if k.endswith("R") else 2] for g in gs])


def _swing(sleeve, angle):
    """Turn a sleeve about its top (shoulder point) until its long axis hangs at `angle`."""
    c = np.array(sleeve.exterior.coords)
    piv = tuple(c[np.argmax(c[:, 1])])
    return affinity.rotate(sleeve, angle - axis_angle(sleeve), origin=piv)


def _hem_trim(line, up=45.0):
    """A hem line cut where its front corner has climbed `up` mm above the lowest point; how far up the front edge a trace runs is arbitrary."""
    p = resample(line, False)
    i = int(np.argmin(p[:, 1]))
    over = np.nonzero(p[i:, 1] > p[i, 1] + up)[0]
    return p[:i + over[0]] if len(over) else p


def _hem_facts(line):
    """(corner cut, side rise): how far the curve stays away from the square corner (front edge x, lowest y), and how much higher the
    side seam end is than the lowest point."""
    p = resample(line, False)
    low = p[:, 1].min()
    corner = np.array([p[-1, 0], low])
    return float(np.hypot(*(p - corner).T).min()), float(p[0, 1] - low)


# ---------------------------------------------------------------- scoring
def _leaf_slope(leaf, side):
    """Degrees the outer edge of a collar leaf runs outwards on its way down to the point; 0 is an upright edge. side: -1 or +1, the leaf's side of the picture."""
    g = affinity.scale(leaf, side, 1, origin=(0, 0))
    c = np.array(g.convex_hull.exterior.coords)
    y = c[np.argmax(c[:, 0] - c[:, 1]), 1]                                    # height of the point
    ys = y + np.linspace(0.12, 0.8, 12) * min(100.0, g.bounds[3] - y)
    x = [g.intersection(LineString([(-2000, v), (2000, v)])) for v in ys]
    q = np.array([(v, h.bounds[2]) for v, h in zip(ys, x) if not h.is_empty])
    return -math.degrees(math.atan(np.polyfit(q[:, 0], q[:, 1], 1)[0])) if len(q) > 3 and np.ptp(q[:, 0]) > 10 else 0.0


def _sleeve_gap(D, ys):
    """Mean empty width between the body and the two sleeves, both sides together, mm."""
    out = []
    for y in ys:
        b, l, r = (D[k].intersection(LineString([(-2000, y), (2000, y)])) for k in ("body", "sleeve_wL", "sleeve_wR"))
        if not (b.is_empty or l.is_empty or r.is_empty):
            out.append(max(l.bounds[0] - b.bounds[2], 0.0) + max(b.bounds[0] - r.bounds[2], 0.0))
    return float(np.mean(out)) if out else 0.0


def _zip_join(D):
    """Smallest distance between an end of the lower main zip and an end of the lapel zip, mm."""
    a, u = D["zip_main_lower"], D["zip_main_upper_wL"]
    return float(min(np.hypot(*(p - q)) for p in (a[0], a[-1]) for q in (u[0], u[-1])))


def score(ref, cand, girth_ratio=GIRTH_RATIO, posed=None, pattern_length=None, through=(), hung=False):
    """Compare two layouts. Returns {total, pass, groups, parts, missing, faults, pose}.
    through: pieces found passing through each other, each a fault.
    pattern_length: length of a worn coat's own flat pattern, back-neck seam to lowest hem, mm (see "Scale of a worn coat").
    hung: the coat and the reference both hang empty, so no body explains a difference in width. The parts are still compared after
    the width step, but a fitted width further than HUNG_WIDTH from 1 is a fault.
    posed: a dict to fill with the candidate layout as it was compared, after the pose and width steps (for the overlay)."""
    check(ref)
    check(cand)
    worn = cand["pose"] == "worn"
    slack = 1.5 if worn else 1.0           # folds and perspective of a worn coat; the outline and edges get no slack
    R = {k: (_poly(v["pts"]) if v["type"] == "region" else np.asarray(v["pts"], float)) for k, v in ref["parts"].items()}
    C = {k: (_poly(v["pts"]) if v["type"] == "region" else np.asarray(v["pts"], float)) for k, v in cand["parts"].items()}
    faults, parts = [], {}
    drop_raw, dx = 1.0, 1.0
    if worn and pattern_length:
        drop_raw = pattern_length / -C["body"].bounds[1]
        dx = float(np.clip(drop_raw, *DROP_X))
        C = {k: (affinity.scale(g, dx, dx, origin=(0, 0)) if isinstance(g, Polygon) else g * dx) for k, g in C.items()}
    if not worn and cand.get("girth_flat"):
        C["body"] = _true_girth(C["body"], cand["girth_flat"])
    flat_body = C["body"]                  # before any narrowing, for the size chart
    # pose
    lim = WORN_X if worn else FLAT_X
    ys = _visible_rows(R, C["body"])
    raw, fx = _fit_factor(width_profile(R["body"], ys), width_profile(C["body"], ys), lim)
    if abs(raw - fx) > 0.03:
        faults.append(f"width factor {raw:.2f} is outside {lim[0]}..{lim[1]}: the body is too {'wide' if raw < fx else 'narrow'} below the cuffs")
    if hung and worn and abs(raw - 1.0) > HUNG_WIDTH:
        faults.append(f"hangs {abs(1 - 1 / raw) * 100:.0f} % too {'narrow' if raw > 1 else 'wide'} below the cuffs, against a reference that hangs too")
    sl = ("sleeve_wR", "sleeve_wL")
    as_hung = dict(C)                      # before the width step
    if abs(fx - 1.0) > 0.005:
        r_to = 1.0 / girth_ratio if worn else fx
        wrap = lambda q, B=C["body"]: _rewrap(q, B, fx, r_to / fx, r_to)
        C = {k: (g if k in sl else _poly(wrap(_ring(g))) if isinstance(g, Polygon) else wrap(g if len(g) == 1 else resample(g, False))) for k, g in C.items()}
    t = _register(R["body"], R["silhouette"], C["body"])
    C = {k: (affinity.translate(g, *t) if isinstance(g, Polygon) else g + t) for k, g in C.items()}
    # silhouette: body plus re-hung sleeves
    ang = {k: (axis_angle(R[k]), axis_angle(C[k])) for k in sl}
    rehung, outer = {}, {}
    straight = {k: (_swing(R[k], 0.0), _swing(C[k], 0.0)) for k in sl}
    straight = {k: (q, affinity.translate(p, 0, q.bounds[3] - p.bounds[3])) for k, (q, p) in straight.items()}
    # cuff width: the lowest 20..90 mm of each sleeve against its own end, so a length error does not mix in
    cuff = lambda p: width_profile(p, p.bounds[1] + np.linspace(20, 90, 15))
    sraw, sx = _fit_factor(np.concatenate([cuff(straight[k][0]) for k in sl]), np.concatenate([cuff(straight[k][1]) for k in sl]), SLEEVE_X[worn])
    for k in sl:
        g = _swing(affinity.scale(straight[k][1], sx, 1.0), ang[k][0])
        yy = np.linspace(R[k].bounds[1] + 30, R[k].bounds[3] - 60, 40)
        g = affinity.translate(g, 0, R[k].bounds[3] - g.bounds[3])
        d = _outer(R[k], yy, k) - _outer(g, yy, k)
        off = float(np.nanmean(d))
        outer[k] = float(np.sqrt(np.nanmean((d - off) ** 2)))
        rehung[k] = affinity.translate(g, off, 0)
    whole = unary_union([C["body"]] + list(rehung.values())).buffer(3).buffer(-3)
    if isinstance(whole, MultiPolygon):
        whole = max(whole.geoms, key=lambda g: g.area)
    whole = Polygon(whole.exterior)
    if posed is not None:
        geo = {**C, **rehung, "silhouette": whole}
        posed.update(cand, parts={k: {"type": ref["parts"][k]["type"], "pts": (_ring(g) if isinstance(g, Polygon) else g).tolist()}
                                  for k, g in geo.items() if k in ref["parts"] and k != "body"})
    sil = {}
    sil["assd"], sil["hd95"] = surface_distances(_ring(R["silhouette"]), _ring(whole))
    sil["iou"] = iou(R["silhouette"], whole)
    ys = _visible_rows(R, C["body"])
    a, b = width_profile(R["body"], ys), width_profile(C["body"], ys)
    sil["width"] = float(np.sqrt(np.nanmean((a - np.nan_to_num(b)) ** 2)))
    sil["length"] = abs(R["body"].bounds[1] - C["body"].bounds[1] + t[1])
    sh = lambda D: max(D["sleeve_wL"].exterior.coords, key=lambda p: p[1])[0] - max(D["sleeve_wR"].exterior.coords, key=lambda p: p[1])[0]
    sil["shoulder"] = abs(sh(R) - sh(C))
    g = {"assd": grade(sil["assd"], "sil_assd_worn" if worn else "sil_assd"), "iou": grade(1 - sil["iou"], "sil_iou"), "width": grade(sil["width"], "taper_worn" if worn else "taper"),
         "length": grade(sil["length"], "length"), "shoulder": grade(sil["shoulder"], "shoulder")}
    if hung and worn:                      # what the width step hides: how wide the coat really hangs, and sleeves standing off a pinched waist
        sil["hung_width"] = float(np.nanmean(np.abs(width_profile(R["body"], ys) - np.nan_to_num(width_profile(as_hung["body"], ys)))))
        low, high = max(R[k].bounds[1] for k in sl) + 40, min(R[k].bounds[3] for k in sl) - 180
        sil["sleeve_gap"] = max(_sleeve_gap(as_hung, np.linspace(low, high, 20)) - _sleeve_gap(R, np.linspace(low, high, 20)), 0.0)
        g["hung_width"], g["sleeve_gap"] = grade(sil["hung_width"], "hung_width"), grade(sil["sleeve_gap"], "sleeve_gap")
    chest = (ref.get("measures") or {}).get("chest_flat")
    if chest and not worn and not (cand.get("measures") or {}).get("sides_hidden"):                 # size chart (a photo trace has its sides hidden): widest flat body width at underarm height
        sil["chest"] = float(np.nanmax(width_profile(flat_body, np.linspace(-320.0, -230.0, 10))))
        g["chest"] = grade(abs(sil["chest"] - chest), "chest")
    sg = []
    for k in sl:
        q, p = straight[k]
        dl = abs((q.bounds[3] - q.bounds[1]) - (p.bounds[3] - p.bounds[1]))
        cw = float(np.nanmean(np.abs(cuff(q) - sx * cuff(p))))
        m = {"outer_edge": outer[k], "length_diff": dl, "cuff_width": cw, "hang_deg": ang[k][1], "ref_hang_deg": ang[k][0]}
        gs = [grade(outer[k], "sleeve_outer"), grade(dl, "sleeve_len"), grade(cw, "sleeve_width")]
        parts[k] = {"score": float(np.mean(gs)), **m}
        sg.append(parts[k]["score"])
    g["sleeves"] = float(np.mean(sg))
    v = list(g.values())                   # half the mean, half the worst: length and overlap must not average away a wrong shoulder or sleeve
    parts["silhouette"] = {"score": float(0.5 * np.mean(v) + 0.5 * min(v)), **sil, "grades": g}
    # parts
    missing = []
    for grp, (_, names) in GROUPS.items():
        for k in names:
            if k not in R:
                continue
            if k not in C:
                missing.append(k)
                parts[k] = {"score": 0.0, "missing": True}
                continue
            typ = ref["parts"][k]["type"]
            if cand["parts"][k]["type"] != typ:
                raise ValueError(f"{k}: type differs from the reference")
            if typ == "region":
                assd, hd = surface_distances(_ring(R[k]), _ring(C[k]))
                j = iou(R[k], C[k])
                # a thin or small part is judged on distance to its own size, so "near" means the same on a flap and on a body
                gs = [grade(assd, "assd", slack)]
                if k.startswith("epaulette") and not worn:
                    # a strap lies over the shoulder and is seen almost edge-on; a flat pattern shows its full width, so only its place counts
                    d = float(np.hypot(R[k].centroid.x - C[k].centroid.x, R[k].centroid.y - C[k].centroid.y))
                    parts[k] = {"score": grade(d, "point", 1.5), "dist": d}
                    continue
                if R[k].area / R[k].length > 8:
                    gs.append(grade(1 - j, "iou", min(slack, 1.25)))
                parts[k] = {"score": float(np.mean(gs)), "assd": assd, "hd95": hd, "iou": j, "area_ratio": C[k].area / R[k].area}
            elif k.startswith("hem"):
                p, q = _hem_trim(R[k]), _hem_trim(C[k])
                assd, hd = surface_distances(p, q)
                (c0, r0), (c1, r1) = _hem_facts(p), _hem_facts(q)
                gs = [grade(assd, "assd", slack), grade(abs(c0 - c1), "corner", slack), grade(abs(r0 - r1), "rise", slack)]
                parts[k] = {"score": float(np.mean(gs)), "assd": assd, "hd95": hd, "corner_cut": c1, "ref_corner_cut": c0, "side_rise": r1, "ref_side_rise": r0}
            elif typ == "line":
                p, q = resample(R[k], False, 4.0), resample(C[k], False, 4.0)
                f = frechet(p, q)
                da, db = p[-1] - p[0], q[-1] - q[0]
                an = abs(math.degrees(math.atan2(da[0] * db[1] - da[1] * db[0], da @ db)))
                lr = abs(LineString(q).length / LineString(p).length - 1)
                gs = [grade(f, "frechet", slack), grade(an, "angle", slack), grade(lr, "len_ratio", slack)]
                parts[k] = {"score": float(np.mean([gs[0], gs[0], gs[1], gs[2]])), "frechet": f, "angle_err": an, "length_err": lr}
            else:
                d = float(np.hypot(*(R[k][0] - C[k][0])))
                parts[k] = {"score": grade(d, "point", slack), "dist": d}
    # height of each detail: mean error of its top and its bottom. People see a zip that starts 30 mm too high long before they see 10 mm sideways
    for grp, (_, names) in GROUPS.items():
        for k in names:
            if k in parts and not parts[k].get("missing") and not k.startswith(("hem", "epaulette")):
                a, b = (np.array(q[k].exterior.coords) if isinstance(q[k], Polygon) else q[k] for q in (R, C))
                side, e = (np.abs(a.max(0) - b.max(0)) + np.abs(a.min(0) - b.min(0))) / 2
                parts[k]["height"], g = float(e), grade(e, "height")
                if worn and k in ("d_panel", "pocket", "pocket_flap"):       # sewn on flat. A pocket squeezed 45 mm narrow keeps its outline close on three sides, so the mean gap hides it
                    parts[k]["side"] = float(side)
                    g = min(g, grade(side, "side"))
                parts[k]["score"] = 0.5 * parts[k]["score"] + 0.5 * g
    # crown: how wide the top of the collar stands, 8 to 40 mm below its own highest point, before any width step. Leaves in the
    # right place can still hang from a stand pinched into a tall pointed hood, which the leaves alone do not show
    if worn:
        for k, side in (("collar_leaf_wR", -1), ("collar_leaf_wL", 1)):
            if k in R and k in as_hung:
                off = _leaf_slope(as_hung[k], side) - _leaf_slope(R[k], side)
                parts["slope_" + k[-2:]] = {"score": grade(abs(off), "leaf_slope"), "degrees_off": off}
        if "neck_opening" in R and "neck_opening" in as_hung:
            under, (a, b) = np.linspace(10.0, 60.0, 9), (R["neck_opening"], as_hung["neck_opening"])
            d = np.nan_to_num(width_profile(b, b.bounds[3] - under)) - np.nan_to_num(width_profile(a, a.bounds[3] - under))
            parts["neck_width"] = {"score": grade(float(np.mean(np.abs(d))), "neck_width"), "wider": float(np.mean(d))}
        if all(k in D for k in ("zip_main_lower", "zip_main_upper_wL") for D in (R, as_hung)):
            d = max(_zip_join(as_hung) - _zip_join(R), 0.0)
            parts["zip_join"] = {"score": grade(d, "zip_join"), "further_apart": d}
        under = np.linspace(8.0, 40.0, 9)
        d = width_profile(flat_body, flat_body.bounds[3] - under) - width_profile(R["body"], R["body"].bounds[3] - under)
        parts["collar_crown"] = {"score": grade(float(np.nanmean(np.abs(d))), "crown"), "wider": float(np.nanmean(d))}
    # edges: on the candidate as given, before any pose change
    rough, wiggle = {}, {}
    for k, v in cand["parts"].items():
        if v["type"] == "point" or k in ("body", "collar_stand", "neck_opening"):
            continue
        r, n = roughness(v["pts"], v["type"] == "region")
        if r is not None:
            rough[k] = round(r, 3)
        if k in ref["parts"]:
            a, b = (total_turn(d["parts"][k]["pts"], v["type"] == "region") for d in (ref, cand))
            wiggle[k] = round(max(b - a, 0.0) / max(a, 3.0), 3)
    top = lambda d: float(np.mean(sorted(d.values(), reverse=True)[:4])) if d else 0.0     # the four worst parts: one ragged lapel is seen
    parts["edges"] = {"score": min(grade(top(rough), "rough"), grade(top(wiggle), "wiggle")), "worst4_rough": top(rough), "worst4_wiggle": top(wiggle),
                      "rough": rough, "wiggle": wiggle}
    if through:                            # cloth inside cloth is not a clean coat however smooth its outline is
        faults += list(through)
        if not hung:                       # hung sleeves press into the armpit; the worn drape judges that, so here it stays a fault and costs no marks
            parts["edges"]["score"] = min(parts["edges"]["score"], 5.0)
    # groups
    groups = {}
    for grp, (_, names) in GROUPS.items():
        if names:
            big = [parts[k]["score"] for k in names if k in parts and not k.startswith("snap")]
            sn = [parts[k]["score"] for k in names if k in parts and k.startswith("snap")]
            if big:
                groups[grp] = float(0.85 * np.mean(big) + 0.15 * np.mean(sn)) if sn else float(np.mean(big))
        else:
            groups[grp] = parts[grp]["score"]
    if worn and "collar" in groups:        # half the mean, half the worst: a pinched top or upright leaves change the coat's character wherever the leaves lie
        slopes = [parts[k]["score"] for k in ("slope_wR", "slope_wL") if k in parts]
        v = [groups["collar"], parts["collar_crown"]["score"]] + ([float(np.mean(slopes))] if slopes else []) + ([parts["neck_width"]["score"]] if "neck_width" in parts else [])
        groups["collar"] = min(groups["collar"], float(0.5 * np.mean(v) + 0.5 * min(v)))
    if "zip_join" in parts and "zips" in groups:
        groups["zips"] = min(groups["zips"], 0.5 * groups["zips"] + 0.5 * parts["zip_join"]["score"])
    w = {k: GROUPS[k][0] for k in groups}
    rest = [k for k in groups if k != "edges"]
    shape = sum(w[k] * groups[k] for k in rest) / sum(w[k] for k in rest)
    mean = sum(w[k] * (min(groups[k], shape) if k == "edges" else groups[k]) for k in groups) / sum(w.values())     # a clean outline earns nothing for a wrong shape
    if hung and worn:                      # people mark a coat down for one wrong main feature more than its share of the weight
        mean -= 0.25 * max(mean - min(groups[k] for k in ("silhouette", "collar", "lapels") if k in groups), 0.0)
    total = min(mean, groups["silhouette"] + 1.0, min(groups.values()) + 3.0)
    ok = groups["silhouette"] >= PASS_SIL and all(v >= PASS_GROUP for k, v in groups.items() if k != "silhouette") and not missing and not faults
    return {"total": round(total, 2), "pass": bool(ok), "weighted_mean": round(mean, 2), "groups": {k: round(v, 2) for k, v in groups.items()},
            "missing": missing, "faults": faults, "parts": parts,
            "pose": {"pose": cand["pose"], "width_factor": round(fx, 3), "width_factor_raw": round(raw, 3), "sleeve_factor": round(sx, 3), "sleeve_factor_raw": round(sraw, 3), "drop_scale": round(dx, 3), "drop_scale_raw": round(drop_raw, 3), "shift_mm": [round(float(x), 1) for x in t]}}


def score_both(ref, flat, worn, posed=None, judges=(), through=(), hung=True):
    """A drape and the pattern it came from: both must pass, the lower total counts.
    judges: overall marks (0..10) of blind judges who saw the reference and the coat; through: pieces found passing through each other (`crossing_faults`)."""
    a = score(ref, flat)
    b = score(ref, worn, girth_ratio=max(1.0 / a["pose"]["width_factor"], 1.0), posed=posed,
              pattern_length=-min(y for _, y in flat["parts"]["body"]["pts"]), through=through, hung=hung)
    n, med = len(judges), float(np.median(judges)) if len(judges) else None
    num = a["pass"] and b["pass"]
    why = [] if num else ["numbers"]
    if n < JUDGES:
        why.append(f"needs {JUDGES} blind judges, has {n}")
    elif med < PASS_JUDGES:
        why.append(f"blind judges' median {med:.1f} is under {PASS_JUDGES:.0f}")
    return {"total": min(a["total"], b["total"]), "pass": bool(not why), "numbers_pass": bool(num), "judges": {"marks": list(judges), "median": med}, "not_passed_because": why, "flat": a, "worn": b}


def crossing_faults(job, state):
    """Pieces that pass through each other in a drape state (truth_check.crossings), as fault texts."""
    from . import truth_check as tc
    z = np.load(state)
    names = [p["name"] for p in job["patterns"]]
    return [f"{names[a]} passes through {names[b]} ({k} edges)" for (a, b), (k, n) in tc.crossings(z["X"], z["tris"], z["piece"], z["pairs"]).items()
            if k > 1 and k > tc.LIMITS["crossing_pct"] / 100 * n]


def report(r):
    o = [f"TOTAL {r['total']:.1f} / 10  {'PASS' if r['pass'] else 'FAIL'}  (weighted mean {r['weighted_mean']:.1f}, pose {r['pose']})"]
    for k, v in r["groups"].items():
        o.append(f"  {k:11s} {v:5.1f}")
    s = r["parts"]["silhouette"]
    o.append(f"  outline: mean gap {s['assd']:.1f} mm, overlap {s['iou']:.2f}, taper error {s['width']:.0f} mm rms, length off {s['length']:.0f} mm, shoulders off {s['shoulder']:.0f} mm")
    e = r["parts"]["edges"]
    o.append(f"  edges: roughest four {e['worst4_rough']:.2f} mm, {e['worst4_wiggle'] * 100:.0f} % more turning than the reference")
    if r["missing"]:
        o.append("  missing: " + ", ".join(r["missing"]))
    for k, v in sorted(r["parts"].items(), key=lambda kv: kv[1]["score"]):
        if k not in ("silhouette", "edges") and not v.get("missing"):
            o.append(f"    {k:18s} {v['score']:4.1f}  " + ", ".join(f"{a} {b:.2f}" for a, b in v.items() if a != "score" and isinstance(b, float)))
    return "\n".join(o + ["  fault: " + f for f in r["faults"]])


def overlay_svg(ref, cand, path):
    """Reference (green) and candidate (orange) outlines on black. Pass score()'s `posed` layout to see what was compared."""
    def draw(d, c):
        o = []
        for v in d["parts"].values():
            p = " ".join(f"{x:.1f},{-y:.1f}" for x, y in v["pts"])
            if v["type"] == "point":
                x, y = v["pts"][0]
                o.append(f'<circle cx="{x}" cy="{-y}" r="5" fill="none" stroke="{c}"/>')
            else:
                o.append(f'<{"polygon" if v["type"] == "region" else "polyline"} points="{p}" fill="none" stroke="{c}" stroke-width="2"/>')
        return "".join(o)
    with open(path, "w") as fh:
        fh.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="-480 -110 960 1010" width="960" height="1010"><rect x="-480" y="-110" width="960" height="1010" fill="#000"/>'
                 + draw(ref, "#2fd6a0") + draw(cand, "#ff8a3c") + "</svg>")


def main(argv=None):
    a = argparse.ArgumentParser(prog="shape_score", description="score a garment layout against a traced reference")
    a.add_argument("reference")
    a.add_argument("candidate", help="layout JSON, or a garment job JSON (flat pattern; add --state for its drape)")
    a.add_argument("--state", help="garment_state.npz of the job's drape")
    a.add_argument("--hung", action="store_true", help="the drape hangs empty, like the reference (the default with --state)")
    a.add_argument("--worn", action="store_true", help="the drape is on a body: its width is fitted and not judged")
    a.add_argument("--parts-map", help='JSON piece-name to part map, e.g. {"chest_D*": "d_panel"}')
    a.add_argument("--judges", type=float, nargs="*", default=[], help="overall marks 0..10 of blind judges; a drape passes only with at least three")
    a.add_argument("--json")
    a.add_argument("--overlay")
    o = a.parse_args(argv)
    if o.hung and (o.worn or not o.state):
        a.error("--hung needs --state, the hung drape, and cannot go with --worn: without a drape no width is checked")
    ref = load(o.reference)
    with open(o.candidate) as fh:
        cand = json.load(fh)
    worn, posed = None, {}
    if "patterns" in cand:
        from .layout_from import layout_from_drape, layout_from_job
        pm = json.loads(o.parts_map) if o.parts_map else None
        job = cand
        cand = layout_from_job(job, parts_map=pm, neck_origin=True)
        if o.state:
            worn = layout_from_drape(job, o.state, parts_map=pm)
        for d in (cand, worn or {}):
            for n in d.get("notes", []):
                print("note:", n)
    if worn:
        r = score_both(ref, cand, worn, posed, judges=o.judges, through=crossing_faults(job, o.state), hung=not o.worn)
        print("FLAT PATTERN\n" + report(r["flat"]) + "\nDRAPE\n" + report(r["worn"]))
        print(f"COMBINED {r['total']:.1f} / 10  {'PASS' if r['pass'] else 'NOT PASSED: ' + '; '.join(r['not_passed_because'])}")
    else:
        r = score(ref, cand, posed=posed)
        print(report(r))
    if o.json:
        with open(o.json, "w") as fh:
            json.dump(r, fh, indent=1)
    if o.overlay:
        overlay_svg(ref, posed, o.overlay)
    return 0 if r["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
