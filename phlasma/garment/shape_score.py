"""Deterministic shape score of a garment front view against a traced reference (0..10 per part, 10 = same shape).

Seam gap, stretch and penetration say a drape is physically sound; they say nothing about whether it is the right garment. This module
compares two `garment-layout/1` files: a reference traced from a photo and a candidate made from a flat pattern or a drape
(see `layout_from.py`). No learned model and no image similarity: every number is a named geometric measure in millimetres.

Measures
  iou     region overlap |A n B| / |A u B| (Jaccard index)
  assd    average symmetric surface distance, mm: mean distance between the two outlines, both ways
  hd95    95th percentile symmetric Hausdorff distance, mm
  frechet discrete Frechet distance of two open curves, mm (Eiter and Mannila 1994)
  width   RMS difference of the horizontal width profile, mm
  rough   RMS distance of an outline from its own 10 mm Gaussian-smoothed self, mm, sharp design corners left out
  wiggle  excess total absolute curvature: how much more the outline turns than the reference's, as a fraction (ragged or wavy edges)

Order: outer silhouette first. The total is capped at silhouette + 1 and at weakest group + 3, so neat details cannot buy back a wrong
outline and a missing collar cannot be averaged away.

What the photo does not show. In a flat product shot the sleeves lie over the sides of the body, so the body's own width is only visible
below the cuffs. Body width is compared there and nowhere else; chest width comes from the size chart when the reference carries
`"measures": {"chest_flat": mm}` and the candidate is flat. Sleeves are swung about the shoulder to the reference's hang angle and laid
where the reference sleeves lie before the outline is compared, for flat and worn alike: where a sleeve hangs is pose, not pattern.
Position along the sleeve, length and width are still scored.

Pose `worn`. A body in a tube shows less than the flat half-girth, so the torso gets ONE horizontal factor about centre front, 1 at the
shoulder line and full from RAMP down, fitted on the visible width and limited to WORN_X. Outside the limit it is a fault. Small
parts get 1.5x tolerance for folds; the outline and the edges get none. A flat pattern must match at true size. Because the factor is
fitted, a worn score alone cannot see a moderate error in girth or flare: a drape only passes together with its flat pattern
(`score_both`, and `--state` on the command line, do both and keep the lower total).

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

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.ops import unary_union

SCHEMA = "garment-layout/1"
STEP = 2.0              # mm, outline sampling
MAX_SHIFT = 15.0        # mm, whole-garment registration allowed before scoring
WORN_X = (1.0, 1.35)    # horizontal factor allowed on a worn torso (flat half-girth / projected width)
RAMP = (-40.0, -250.0)  # mm, height range over which that factor comes in (shoulder line to underarm)
PASS_SIL, PASS_GROUP = 9.0, 8.0

GROUPS = {              # group: (weight, parts)
    "silhouette": (0.30, ()),
    "collar": (0.11, ("collar_leaf_wR", "collar_leaf_wL", "snap_collar_wR", "snap_collar_wL")),
    "lapels": (0.11, ("lapel_wR", "lapel_wL", "neck_opening", "snap_lapel_wR", "snap_lapel_wL")),
    "d_panel": (0.10, ("d_panel",)),
    "pockets": (0.08, ("pocket", "pocket_flap", "welt_wR", "welt_wL", "snap_flap")),
    "zips": (0.10, ("zip_main_lower", "zip_main_upper_wR", "zip_main_upper_wL", "zip_chest_diag", "zip_chest_vert", "zip_hand_wR")),
    "epaulettes": (0.04, ("epaulette_wR", "epaulette_wL")),
    "hem": (0.08, ("hem_wR", "hem_wL")),
    "edges": (0.08, ()),
}
# (full marks at or under, zero at or over), mm unless noted. The full-mark ends sit just above the spread between two people
# tracing the same photo, so a perfect coat is not marked down for tracing noise.
TOL = {
    "sil_assd": (4.0, 30.0), "sil_iou": (0.04, 0.25), "width": (8.0, 60.0), "length": (8.0, 70.0), "shoulder": (8.0, 50.0),
    "sleeve_assd": (5.0, 30.0), "sleeve_len": (10.0, 80.0), "sleeve_width": (6.0, 40.0), "chest": (15.0, 80.0),
    "assd": (3.0, 22.0), "iou": (0.10, 0.60), "frechet": (8.0, 60.0), "angle": (3.0, 25.0), "len_ratio": (0.06, 0.5),
    "point": (6.0, 40.0), "corner": (8.0, 30.0), "rise": (8.0, 35.0), "rough": (0.45, 1.3),
    "wiggle": (0.15, 1.0),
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


def _worn_factor(R, body):
    ys = _visible_rows(R, body)
    a, b = width_profile(R["body"], ys), width_profile(body, ys)
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < 5:
        return 1.0, 1.0
    f = float((a[m] * b[m]).sum() / (b[m] ** 2).sum())
    return f, float(np.clip(f, *WORN_X))


def _widen(p, fx):
    u = np.clip((RAMP[0] - p[:, 1]) / (RAMP[0] - RAMP[1]), 0.0, 1.0)
    return np.c_[p[:, 0] * (1.0 + (fx - 1.0) * u * u * (3 - 2 * u)), p[:, 1]]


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
def score(ref, cand):
    """Compare two layouts. Returns {total, pass, groups, parts, missing, faults, pose}."""
    check(ref)
    check(cand)
    worn = cand["pose"] == "worn"
    slack = 1.5 if worn else 1.0           # folds and perspective of a worn coat; the outline and edges get no slack
    R = {k: (_poly(v["pts"]) if v["type"] == "region" else np.asarray(v["pts"], float)) for k, v in ref["parts"].items()}
    C = {k: (_poly(v["pts"]) if v["type"] == "region" else np.asarray(v["pts"], float)) for k, v in cand["parts"].items()}
    faults, parts = [], {}
    # pose
    raw, fx = _worn_factor(R, C["body"]) if worn else (1.0, 1.0)
    if worn and abs(raw - fx) > 0.03:
        faults.append(f"worn width factor {raw:.2f} is outside {WORN_X[0]}..{WORN_X[1]}")
    sl = ("sleeve_wR", "sleeve_wL")
    if worn:
        C = {k: (g if k in sl else _poly(_widen(_ring(g), fx)) if isinstance(g, Polygon) else _widen(g if len(g) == 1 else resample(g, False), fx))
             for k, g in C.items()}
    t = _register(R["body"], R["silhouette"], C["body"])
    C = {k: (affinity.translate(g, *t) if isinstance(g, Polygon) else g + t) for k, g in C.items()}
    # silhouette: body plus re-hung sleeves
    ang = {k: (axis_angle(R[k]), axis_angle(C[k])) for k in sl}
    hung = {}
    for k in sl:
        g = _swing(C[k], ang[k][0])
        a, b = R[k].bounds, g.bounds
        hung[k] = affinity.translate(g, (a[0] + a[2] - b[0] - b[2]) / 2, a[3] - b[3])
    whole = unary_union([C["body"]] + list(hung.values())).buffer(3).buffer(-3)
    if isinstance(whole, MultiPolygon):
        whole = max(whole.geoms, key=lambda g: g.area)
    whole = Polygon(whole.exterior)
    sil = {}
    sil["assd"], sil["hd95"] = surface_distances(_ring(R["silhouette"]), _ring(whole))
    sil["iou"] = iou(R["silhouette"], whole)
    ys = _visible_rows(R, C["body"])
    a, b = width_profile(R["body"], ys), width_profile(C["body"], ys)
    sil["width"] = float(np.sqrt(np.nanmean((a - np.nan_to_num(b)) ** 2)))
    sil["length"] = abs(R["body"].bounds[1] - C["body"].bounds[1] + t[1])
    sh = lambda D: max(D["sleeve_wL"].exterior.coords, key=lambda p: p[1])[0] - max(D["sleeve_wR"].exterior.coords, key=lambda p: p[1])[0]
    sil["shoulder"] = abs(sh(R) - sh(C))
    g = {"assd": grade(sil["assd"], "sil_assd"), "iou": grade(1 - sil["iou"], "sil_iou"), "width": grade(sil["width"], "width"),
         "length": grade(sil["length"], "length"), "shoulder": grade(sil["shoulder"], "shoulder")}
    chest = (ref.get("measures") or {}).get("chest_flat")
    if chest and not worn and not (cand.get("measures") or {}).get("sides_hidden"):                 # size chart (a photo trace has its sides hidden): widest flat body width at underarm height
        sil["chest"] = float(np.nanmax(width_profile(C["body"], np.linspace(-320.0, -230.0, 10))))
        g["chest"] = grade(abs(sil["chest"] - chest), "chest")
    sg = []
    for k in sl:
        p = _swing(hung[k], 0.0)
        q = _swing(R[k], 0.0)
        pb, qb = p.bounds, q.bounds
        p = affinity.translate(p, (qb[0] + qb[2] - pb[0] - pb[2]) / 2, qb[3] - pb[3])
        assd, hd = surface_distances(_ring(q), _ring(p))
        yy = np.linspace(qb[1] + 20, qb[3] - 120, 30)
        wp = float(np.sqrt(np.nanmean((width_profile(q, yy) - np.nan_to_num(width_profile(p, yy))) ** 2)))
        m = {"assd": assd, "hd95": hd, "length_diff": abs((qb[3] - qb[1]) - (pb[3] - pb[1])), "width": wp, "hang_deg": ang[k][1], "ref_hang_deg": ang[k][0]}
        gs = [grade(assd, "sleeve_assd"), grade(m["length_diff"], "sleeve_len"), grade(wp, "sleeve_width")]
        parts[k] = {"score": float(np.mean(gs)), **m}
        sg.append(parts[k]["score"])
    g["sleeves"] = float(np.mean(sg))
    if worn and not faults:
        g.pop("width")                     # one factor was fitted on it, so it proves nothing here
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
    w = {k: GROUPS[k][0] for k in groups}
    mean = sum(w[k] * groups[k] for k in groups) / sum(w.values())
    total = min(mean, groups["silhouette"] + 1.0, min(groups.values()) + 3.0)
    ok = groups["silhouette"] >= PASS_SIL and all(v >= PASS_GROUP for k, v in groups.items() if k != "silhouette") and not missing and not faults
    return {"total": round(total, 2), "pass": bool(ok), "weighted_mean": round(mean, 2), "groups": {k: round(v, 2) for k, v in groups.items()},
            "missing": missing, "faults": faults, "parts": parts,
            "pose": {"pose": cand["pose"], "width_factor": round(fx, 3), "width_factor_raw": round(raw, 3), "shift_mm": [round(float(x), 1) for x in t]}}


def score_both(ref, flat, worn):
    """A drape and the pattern it came from: both must pass, the lower total counts."""
    a, b = score(ref, flat), score(ref, worn)
    return {"total": min(a["total"], b["total"]), "pass": a["pass"] and b["pass"], "flat": a, "worn": b}


def report(r):
    o = [f"TOTAL {r['total']:.1f} / 10  {'PASS' if r['pass'] else 'FAIL'}  (weighted mean {r['weighted_mean']:.1f}, pose {r['pose']})"]
    for k, v in r["groups"].items():
        o.append(f"  {k:11s} {v:5.1f}")
    s = r["parts"]["silhouette"]
    o.append(f"  outline: mean gap {s['assd']:.1f} mm, overlap {s['iou']:.2f}, width profile {s['width']:.0f} mm rms, length off {s['length']:.0f} mm, shoulders off {s['shoulder']:.0f} mm")
    e = r["parts"]["edges"]
    o.append(f"  edges: roughest four {e['worst4_rough']:.2f} mm, {e['worst4_wiggle'] * 100:.0f} % more turning than the reference")
    if r["missing"]:
        o.append("  missing: " + ", ".join(r["missing"]))
    for k, v in sorted(r["parts"].items(), key=lambda kv: kv[1]["score"]):
        if k not in ("silhouette", "edges") and not v.get("missing"):
            o.append(f"    {k:18s} {v['score']:4.1f}  " + ", ".join(f"{a} {b:.2f}" for a, b in v.items() if a != "score" and isinstance(b, float)))
    return "\n".join(o + ["  fault: " + f for f in r["faults"]])


def overlay_svg(ref, cand, path):
    """Reference (green) and candidate (orange) outlines on black, same frame, no pose change."""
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
    a.add_argument("--parts-map", help='JSON piece-name to part map, e.g. {"chest_D*": "d_panel"}')
    a.add_argument("--json")
    a.add_argument("--overlay")
    o = a.parse_args(argv)
    ref = load(o.reference)
    with open(o.candidate) as fh:
        cand = json.load(fh)
    worn = None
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
        r = score_both(ref, cand, worn)
        print("FLAT PATTERN\n" + report(r["flat"]) + "\nDRAPE\n" + report(r["worn"]))
        print(f"COMBINED {r['total']:.1f} / 10  {'PASS' if r['pass'] else 'FAIL'}")
        cand = worn
    else:
        r = score(ref, cand)
        print(report(r))
    if o.json:
        with open(o.json, "w") as fh:
            json.dump(r, fh, indent=1)
    if o.overlay:
        overlay_svg(ref, cand, o.overlay)
    return 0 if r["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
