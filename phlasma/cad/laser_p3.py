"""Verb `laser_p3`: cut files for the xTool P3 (80 W CO2) through xTool Studio, judged by re-reading the written files. Simulation only; nothing is cut.
Job: {"material", "thickness_mm", "kerf_mm" (leave out = assumed and flagged), "sheet": {"w_mm", "h_mm", "grain": "x"|"y"|null, "margin_mm", "max_sheets"}, "gap_mm", "lead_in_mm", "nest_in_holes",
      "tabs": {"count", "width_mm"}, "limits": {"edge_tol_mm", "min_web_mm", "min_skeleton_mm"}, "settings": {"cut"|"score"|"engrave": {"speed_mm_s", "power_pct", "passes", "line_mm", "source"}},
      "parts": [{"name", "qty", "grain", "outline": CONTOUR, "holes": [CONTOUR], "features" (see cut_nest), "score": [CONTOUR], "engrave": [CONTOUR], "tabs"}
                | {"name", "file": a DXF or SVG (also "dxf"), "units", "layers": {name or colour: "cut"|"score"|"engrave"|"ignore"}, "ignore_entities", "join_gap_mm", "kerf_in_file_mm", ...}],      (see laser_import; a file with several parts gives several)
      "slats": {"pitch_mm", "tabs": {"count", "width_mm"}}, "test_only": true (needed for a source marked DO_NOT_CUT; the output then says so and fails),
      "generate": [{"finger_box": {...}} | {"coupon": {...}}]}
CONTOUR: [[x,y] or [x,y,bulge], ...] (DXF bulge = tan(sweep/4)) or {"circle": [cx,cy,r]}, {"rrect": [x,y,w,h,r]}, {"slot": [x0,y0,x1,y1,width]}, {"path": [...], "closed": bool}.
Algorithms: contours are flattened to a 0.5 um sagitta, offset by lasercut.kerf_path, and the offset vertices that sit on a known source circle (radius +- kerf/2) are put back together as true arcs. Nesting is
laser_nest.nest per sheet (true shape, holes of big parts included). Each contour gets a nesting depth; layers run ENGRAVE, SCORE, then CUT_Dn ... CUT_D0 (deepest first, so
a part lying in scrap is done before the scrap comes loose), nearest neighbour inside a layer. One colour per layer, because Studio makes its layers from the stroke colour and can run them top to bottom ("By layer").
Judge (`replay`): own SVG and DXF text readers, independent of the writers; the kerf is swept along the paths, the sheet minus the swept area gives the freed pieces, and those are compared with the designed parts.
Limits: kerf is a constant-width slot (no taper, no heat-affected zone, no charring); Studio's own path planning is not modelled; the time estimate has no acceleration."""
import itertools
import json
import math
import os
import re
import xml.etree.ElementTree as ET

import numpy as np

from ..core.jobs import BadJob
from .laser_import import read_file
from .laser_nest import nest, offcut
from .lasercut import _angles, kerf_path, part_polygon

NOTE = "SIMULATION ONLY. NOTHING HAS BEEN CUT. Cut the coupon on an offcut and measure it before any full sheet."
# "The maximum processing area is 915 mm x 458 mm"; vector speed up to 400 mm/s; M lens (standard) spot 0.2 x 0.2 mm; "It can work with xTool Studio (PC version) only. Lightburn ... not supported".
# xTool Support, "xTool P3 FAQ", updated 21 Dec 2026, https://support.xtool.com/article/2553
BED = (915.0, 458.0)
RAPID_MM_S = 400.0
SPOT_MM = {"S": 0.18, "M": 0.20, "L": 0.23}
# Kerf: xTool gives no kerf per material. "Theoretically, the compensated width is supposed to be 0.5 x diameter of the laser spot ... you are advised to test" ("Kerf Offset Function Description", updated 12 Aug 2026,
# https://support.xtool.com/article/1425). So with no kerf_mm in the job the M lens spot is ASSUMED, and flagged.
ASSUMED_KERF_MM = SPOT_MM["M"]
# The only P3 cut setting for the owner's materials that could be opened: 3 mm acrylic, 22 mm/s, 70 %, 1 pass, a maker's record in Atomm, "Materials for xTool P Series", 10 Sep 2026,
# https://www.atomm.com/blog/2817-xtool-p-series-materials . Nothing found for 1/4 in hardwood or 2 mm vegetable-tanned leather on a P3, so those stay empty: test first.
SETTINGS = {("acrylic", 3.0): {"speed_mm_s": 22.0, "power_pct": 70.0, "passes": 1, "source": "maker's record, https://www.atomm.com/blog/2817-xtool-p-series-materials (10 Sep 2026); still test first"}}
# "Never put PVC or unidentified vinyl in a CO2 machine": same Atomm page. (xTool's P3 FAQ lists PVC as processable; the two disagree and the refusal is the safe side.)
REFUSED = re.compile(r"\b(pvc|vinyl|polyvinyl)\b", re.I)
JOB_KEYS = set("name material thickness_mm kerf_mm sheet gap_mm lead_in_mm nest_in_holes tabs limits settings parts slats test_only generate".split())
# words that say what a sheet is (wood, paper, leather, acrylic ...): a name with none of them is listed under not_checked, never taken as safe
KNOWN_WORDS = re.compile(r"\b(acrylic|pmma|plexiglass|perspex|leather|wood|hardwood|softwood|plywood|ply|mdf|hdf|veneer|walnut|oak|maple|birch|cherry|ash|beech|mahogany|alder|poplar|basswood|lime|cedar|pine|spruce|fir|teak|sapele|"
                         r"bamboo|cork|paper|card|cardboard|paperboard|chipboard|felt|cotton|linen|denim|canvas|wool|silk|polyester|rubber|delrin|acetal|pom)\b", re.I)
OPS = [("ENGRAVE", "#00FF00", 3), ("SCORE", "#FF00FF", 6), ("CUT_D5", "#8000FF", 200), ("CUT_D4", "#FF8000", 30), ("CUT_D3", "#FFFF00", 2), ("CUT_D2", "#00FFFF", 4), ("CUT_D1", "#0000FF", 5), ("CUT_D0", "#FF0000", 1)]
RANK = {o[0]: i for i, o in enumerate(OPS)}
COLOUR = {o[0]: o[1] for o in OPS}
MAX_DEPTH = 5
SAG = 5e-4                # flattening sagitta used when writing, mm
# "For thick, heavy materials, consider increasing the tab size to 1mm": xTool, "How to Set Tab Generation", updated 4 Sep 2025, https://support.xtool.com/article/2431 . The count of 2 is a project choice.
AUTO_TABS = {"count": 2, "width_mm": 1.0}
# Slat pitch: no xTool page found that gives it. "The package equips 17 slats, and they cannot cover the whole slat panel. You can move the slats to adapt to different-sized materials" (P3 FAQ, same page as BED): the user sets and
# measures it. A span of two pitches is the shortest that always rests on two slats, wherever it lies; slat direction isn't assumed, so the shorter side of the part counts.
LIMITS = {"edge_tol_mm": 0.02, "min_skeleton_mm": 1.0}     # project limits, set by the user; no published source. min_web_mm defaults to half the thickness (same status)


# ---------------------------------------------------------------- contours: closed or open lists of (x, y, bulge)
def contour(spec):
    """any CONTOUR form -> (verts [(x, y, bulge)], closed or None when the form doesn't say)"""
    if isinstance(spec, dict):
        if "circle" in spec:
            cx, cy, r = map(float, spec["circle"])
            return [(cx + r, cy, 1.0), (cx - r, cy, 1.0)], True
        if "rrect" in spec:
            x, y, w, h, r = map(float, spec["rrect"])
            if r <= 0 or 2 * r > min(w, h) + 1e-9:
                raise BadJob("laser_p3: rrect radius must be above 0 and at most half the short side")
            b = math.tan(math.pi / 8)
            v = [(x + r, y, 0), (x + w - r, y, b), (x + w, y + r, 0), (x + w, y + h - r, b), (x + w - r, y + h, 0), (x + r, y + h, b), (x, y + h - r, 0), (x, y + r, b)]
            return [p for i, p in enumerate(v) if math.dist(p[:2], v[(i + 1) % 8][:2]) > 1e-9], True
        if "slot" in spec:
            x0, y0, x1, y1, w = map(float, spec["slot"])
            L = math.hypot(x1 - x0, y1 - y0)
            nx, ny = -(y1 - y0) / L * w / 2, (x1 - x0) / L * w / 2
            return [(x0 - nx, y0 - ny, 0.0), (x1 - nx, y1 - ny, 1.0), (x1 + nx, y1 + ny, 0.0), (x0 + nx, y0 + ny, 1.0)], True
        if "path" in spec:
            return [(float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0) for p in spec["path"]], spec.get("closed")
        raise BadJob(f"laser_p3: unknown contour {sorted(spec)}")
    return [(float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0) for p in spec], None


def _arc(p0, p1, b):
    """centre, radius, start angle, signed sweep of a bulge segment"""
    (x0, y0), (x1, y1) = p0[:2], p1[:2]
    c = math.hypot(x1 - x0, y1 - y0)
    sw = 4 * math.atan(b)
    d = c * (1 - b * b) / (4 * b)                     # signed distance from the chord's midpoint to the centre, along the left normal
    cx, cy = (x0 + x1) / 2 - (y1 - y0) / c * d, (y0 + y1) / 2 + (x1 - x0) / c * d
    return cx, cy, c * (1 + b * b) / (4 * abs(b)), math.atan2(y0 - cy, x0 - cx), sw


def _segs(verts, closed):
    n = len(verts)
    return [(verts[i], verts[(i + 1) % n], verts[i][2]) for i in range(n if closed else n - 1)]


def _seg_len(s):
    c = math.dist(s[0][:2], s[1][:2])
    return c if abs(s[2]) < 1e-12 else _arc(*s)[2] * abs(4 * math.atan(s[2]))


def _length(verts, closed):
    return sum(_seg_len(s) for s in _segs(verts, closed))


def flatten(verts, closed, sag=SAG):
    out = []
    for p0, p1, b in _segs(verts, closed):
        out.append((p0[0], p0[1]))
        if abs(b) > 1e-12:
            cx, cy, r, a0, sw = _arc(p0, p1, b)
            n = max(2, math.ceil(abs(sw) / (2 * math.acos(max(-1.0, 1 - sag / r)))) if r > sag else 2)
            out += [(cx + r * math.cos(a0 + sw * i / n), cy + r * math.sin(a0 + sw * i / n)) for i in range(1, n)]
    out.append(out[0] if closed else verts[-1][:2])
    return out


def _sub(verts, closed, s0, s1):
    """open sub-path between arc lengths s0 and s1 (s1 may run past the end of a closed path)"""
    segs = _segs(verts, closed)
    lens = [_seg_len(s) for s in segs]
    L = sum(lens)
    out, pos = [], 0.0
    for k in range(2 * len(segs) if closed else len(segs)):
        (p0, p1, b), l = segs[k % len(segs)], lens[k % len(segs)]
        a, e = max(s0, pos), min(s1, pos + l)
        if e - a > 1e-9:
            f0, f1 = (a - pos) / l, (e - pos) / l
            if abs(b) < 1e-12:
                at = [(p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f) for f in (f0, f1)]
                nb = 0.0
            else:
                cx, cy, r, a0, sw = _arc(p0, p1, b)
                at = [(cx + r * math.cos(a0 + sw * f), cy + r * math.sin(a0 + sw * f)) for f in (f0, f1)]
                nb = math.tan(sw * (f1 - f0) / 4)
            out.append((*at[0], nb))
            last = at[1]
        pos += l
        if pos >= s1 - 1e-9 or pos > 2 * L:
            break
    return out + [(*last, 0.0)]


def _reverse(verts):
    """the same open path run backwards"""
    return [(verts[i][0], verts[i][1], -verts[i - 1][2] if i else 0.0) for i in range(len(verts) - 1, -1, -1)]


def _ring(coords, arcs):
    """closed shapely ring -> bulge contour: consecutive chords whose ends and midpoint sit within 3 um of one known circle become one arc (split in halves above 180 degrees); all else stays straight"""
    P = np.asarray(coords, float)[:, :2]
    P = P[:-1] if np.allclose(P[0], P[-1]) else P
    P = P[np.hypot(*(P - np.roll(P, 1, 0)).T) > 1e-7]
    n = len(P)
    Q = np.roll(P, -1, 0)
    own = np.full(n, -1)
    for a, (cx, cy, r) in enumerate(arcs):
        on = [np.abs(np.hypot(X[:, 0] - cx, X[:, 1] - cy) - r) < 3e-3 for X in (P, Q, (P + Q) / 2)]
        own[(own < 0) & on[0] & on[1] & on[2]] = a
    start = next((i for i in range(n) if own[i] != own[i - 1] or own[i] < 0), None)
    idx = list(range(n)) if start is None else [(start + i) % n for i in range(n)]
    out, i = [], 0
    while i < n:
        j = i
        while j < n and own[idx[i]] >= 0 and own[idx[j]] == own[idx[i]]:
            j += 1
        if j - i < 3:
            out.append((*P[idx[i]], 0.0))
            i += 1
            continue
        cx, cy, r = arcs[own[idx[i]]]
        pts = np.vstack([P[idx[i:j]], Q[idx[j - 1]]])
        ang = np.unwrap(np.arctan2(pts[:, 1] - cy, pts[:, 0] - cx))
        sw = ang[-1] - ang[0]
        m = 1 if abs(sw) <= math.pi + 1e-9 else 2
        for q in range(m):
            a = ang[0] + sw * q / m
            p = pts[0] if q == 0 and start is not None else (cx + r * math.cos(a), cy + r * math.sin(a))
            out.append((float(p[0]), float(p[1]), math.tan(sw / m / 4)))
        i = j
    return out


def _as_circle(verts, closed):
    if closed and len(verts) == 2 and all(abs(abs(v[2]) - 1) < 1e-9 for v in verts):
        cx, cy, r, _, _ = _arc(verts[0], verts[1], verts[0][2])
        return cx, cy, r
    return None


def _poly(verts):
    from shapely.geometry import Polygon
    return Polygon(flatten(verts, True))


def _part(spec, base, cs=None, back=0.0):
    """-> {"poly": finished polygon (fine chords), "arcs": [(cx, cy, r)], "score": [(verts, closed)], "engrave": [verts]} in part coordinates. cs: contours from a file; back: the kerf those already hold, taken off again"""
    from shapely.geometry import Polygon
    cs = cs or [contour(spec["outline"])[0]] + [contour(h)[0] for h in spec.get("holes", [])]
    for c in cs:
        v = [x for p in c for x in p]
        if not all(map(math.isfinite, v)):
            raise BadJob(f"laser_p3: part {spec.get('name')} has a coordinate that isn't a number")
    poly = Polygon(flatten(cs[0], True), [flatten(h, True) for h in cs[1:]])
    poly = kerf_path(poly, -back) if back else poly
    if spec.get("features"):
        poly = part_polygon({"outline": list(poly.exterior.coords), "holes": [list(h.coords) for h in poly.interiors], "features": spec["features"]}, base)
    if not isinstance(poly, Polygon) or not poly.is_valid or poly.area <= 0:
        raise BadJob(f"laser_p3: part {spec.get('name')} is not one valid closed shape")
    arcs = {tuple(round(v, 9) for v in (x, y, r + d)) for c in cs for s in _segs(c, True) if abs(s[2]) > 1e-12 for x, y, r in [_arc(*s)[:3]] for d in ((-back / 2, back / 2) if back else (0.0,)) if r + d > 0}
    if back:                                                                                # of the two offsets of each arc keep the one the outline has
        V = np.vstack([np.asarray(r.coords) for r in [poly.exterior, *poly.interiors]])
        arcs = {(x, y, r) for x, y, r in arcs if np.sum(np.abs(np.hypot(V[:, 0] - x, V[:, 1] - y) - r) < 3e-3) > 2}
    return {"poly": poly, "arcs": sorted(arcs), "score": [(v, bool(c)) for v, c in map(contour, spec.get("score", []))], "engrave": [contour(c)[0] for c in spec.get("engrave", [])]}


def _parts(spec, base, test_only=False):
    """every part a spec stands for: [(name, part)], notes of the import. A source whose folder holds a DO_NOT_CUT note is refused unless the job is marked test_only."""
    f = spec.get("file") or spec.get("dxf")
    if not f:
        return [(spec["name"], _part(spec, base))], None
    f = f if os.path.isabs(f) else os.path.join(base, f)
    d = os.path.dirname(f) or "."
    stop = [n for n in (os.listdir(d) if os.path.isdir(d) else []) if re.match(r"do[_ -]?not[_ -]?cut", n, re.I)]
    if stop and not test_only:
        raise BadJob(f"laser_p3: {os.path.basename(f)} sits next to {stop[0]}; it isn't released for cutting. \"test_only\": true makes files for checking only")
    back = float(spec.get("kerf_in_file_mm", 0))
    got, note = read_file(f, spec.get("units"), spec.get("layers"), spec.get("ignore_entities", ()), spec.get("join_gap_mm"))
    if len(got) > 1 and any(spec.get(k) for k in ("features", "score", "engrave")):
        raise BadJob(f"laser_p3: {spec['name']} holds {len(got)} parts; features, score and engrave can only be added to a file with one")
    out, used = [], set()
    for i, p in enumerate(got, 1):
        n = spec["name"] if len(got) == 1 else f"{spec['name']}_{p['label'] or i}"
        n = n if n not in used else f"{n}_{i}"
        used.add(n)
        sp = {**spec, "name": n, "score": [*p["score"], *spec.get("score", [])], "engrave": [*(e["path"] for e in p["engrave"]), *spec.get("engrave", [])]}
        out.append((n, _part(sp, base, [p["outline"]] + p["holes"], back)))
    return out, {"part": spec["name"], "parts_found": len(got), **note, **({"do_not_cut": stop[0]} if stop else {})}


# ---------------------------------------------------------------- generators
def finger_box(length_mm, width_mm, height_mm, thickness_mm, finger_mm=12.0, clearance_mm=0.1, extras=None, prefix=""):
    """open-topped finger-jointed box from five parts, outside size length x width x height, grain along every panel's x axis (round the box on the walls). Every edge has an odd number of cells; each corner cube belongs to
    exactly one panel (front and back own cells 0, 2, ... of their edges, the sides own the even cells of their bottom edge). A notch is clearance wider than the finger that enters it, a gap of half the clearance each side; depth = thickness."""
    from shapely.geometry import box
    L, W, H, t, c = (float(v) for v in (length_mm, width_mm, height_mm, thickness_mm, clearance_mm))

    def cells(span):
        n = max(3, (int(span / max(finger_mm, t)) - 1) // 2 * 2 + 1)                       # largest odd count with cells no narrower than finger_mm
        if span / n < t:
            raise BadJob(f"finger_box: an edge of {span} mm is too short for {t} mm stock (three cells at least as wide as the stock are needed)")
        return [(span * i / n, span * (i + 1) / n) for i in range(n)]

    def cut(w, h, sides):
        """sides: {"bottom"|"top"|"left"|"right": (cells, parity of the notched cells)}"""
        p = box(0, 0, w, h)
        for s, (cs, par) in sides.items():
            span = cs[-1][1]
            for i, (a, b) in enumerate(cs):
                if i % 2 == par:
                    a, b = (a - c / 4 if a > 0 else a - 1), (b + c / 4 if b < span else b + 1)     # both panels step back c/4, so finger and notch differ by c
                    p = p.difference({"bottom": box(a, -1, b, t), "top": box(a, h - t, b, h + 1), "left": box(-1, a, t, b), "right": box(w - t, a, w + 1, b)}[s])
        return [[round(x, 6), round(y, 6)] for x, y in list(p.exterior.coords)[:-1]]
    cl, cw, ch = cells(L), cells(W), cells(H)
    wall, side = cut(L, H, {"left": (ch, 1), "right": (ch, 1), "bottom": (cl, 1)}), cut(W, H, {"left": (ch, 0), "right": (ch, 0), "bottom": (cw, 1)})
    base = cut(L, W, {"bottom": (cl, 0), "top": (cl, 0), "left": (cw, 0), "right": (cw, 0)})
    out = [{"name": prefix + n, "outline": o, "grain": "along"} for n, o in (("front", wall), ("back", wall), ("left", side), ("right", side), ("bottom", base))]
    for p in out:
        p.update((extras or {}).get(p["name"][len(prefix):], {}))
    return out


COUPON = {"square_mm": 50.0, "hole_mm": 20.0}


def coupon(thickness_mm, clearances_mm=(-0.1, 0.0, 0.1, 0.2, 0.3), finger_mm=10.0, depth_mm=None, fit=True):
    """kerf and fit coupon, no text on it. gauge: a 50 mm square with a 20 mm hole; cut it with the kerf in the job, measure both, then kerf_from_coupon(). comb: slots for the stock's own edge along the top
    (thickness + clearance) and for the key's finger along the bottom (finger + clearance); the number of scored ticks over a slot is its place in clearances_mm (1 = first). fit=False gives the gauge alone (leather)."""
    t, F = float(thickness_mm), float(finger_mm)
    s, d = COUPON["square_mm"], COUPON["hole_mm"]
    out = [{"name": "gauge", "outline": [[0, 0], [s, 0], [s, s], [0, s]], "holes": [{"circle": [s / 2, s / 2, d / 2]}], "grain": "along"}]
    if not fit:
        return out
    D = float(depth_mm or max(10.0, 1.5 * t))
    pitch = max(t, F) + max(clearances_mm) + max(8.0, 1.25 * t)
    w, h = pitch * len(clearances_mm), 2 * D + 14.0
    from shapely.geometry import box
    p, ticks = box(0, 0, w, h), []
    for i, c in enumerate(clearances_mm):
        x = pitch * (i + 0.5)
        p = p.difference(box(x - (t + c) / 2, h - D, x + (t + c) / 2, h + 1)).difference(box(x - (F + c) / 2, -1, x + (F + c) / 2, D))
        ticks += [[[x + (j - i / 2) * 1.6, h / 2 - 2.0], [x + (j - i / 2) * 1.6, h / 2 + 2.0]] for j in range(i + 1)]
    out.append({"name": "comb", "outline": [[round(x, 6), round(y, 6)] for x, y in list(p.exterior.coords)[:-1]], "score": ticks, "grain": "along"})
    k = [[0, 0], [30, 0], [30, 15], [15 + F / 2, 15], [15 + F / 2, 15 + D], [15 - F / 2, 15 + D], [15 - F / 2, 15], [0, 15]]
    return out + [{"name": "key", "outline": k, "grain": "along"}]


def kerf_from_coupon(used_kerf_mm, square_mm=None, hole_mm=None):
    """real kerf from the measured gauge. The path sits used/2 outside the edge, so square = 50 + used - real and hole = 20 - used + real. Returns the mean of what was measured."""
    v = ([used_kerf_mm + COUPON["square_mm"] - square_mm] if square_mm is not None else []) + ([used_kerf_mm + hole_mm - COUPON["hole_mm"]] if hole_mm is not None else [])
    if not v:
        raise BadJob("kerf_from_coupon: give square_mm and/or hole_mm")
    return sum(v) / len(v)


# ---------------------------------------------------------------- planning
def _move(ang, dx, dy):
    c, s = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[ang % 360]
    return lambda v: [(c * p[0] - s * p[1] + dx, s * p[0] + c * p[1] + dy, *p[2:]) for p in v]


def _ringpoly(r):
    from shapely.geometry import Polygon
    return Polygon(r)


def _lead(verts, L, outer, clear):
    """lead-in on the scrap side, 45 degrees to the cut, at the middle of the longest straight run that has room (arcs as a fallback); halves the length until it fits, gives up below 0.5 mm"""
    ring = _poly(verts)
    ccw = ring.exterior.is_ccw
    side = (-1 if ccw else 1) * (1 if outer else -1)              # +1: scrap on the left of travel
    segs = _segs(verts, True)
    lens = [_seg_len(s) for s in segs]
    pos = np.concatenate([[0], np.cumsum(lens)])
    while L >= 0.5:
        for i in sorted(range(len(segs)), key=lambda i: (abs(segs[i][2]) > 1e-12, -lens[i]))[:12]:
            s0 = pos[i] + lens[i] / 2
            run = _sub(verts, True, s0, s0 + pos[-1])
            (x, y), b = run[0][:2], run[0][2]
            a = _arc(run[0], run[1], b) if abs(b) > 1e-12 else None
            th = (a[3] + math.copysign(math.pi / 2, b)) if a else math.atan2(run[1][1] - y, run[1][0] - x)
            u = th + math.pi - side * math.pi / 4                  # back along the travel, turned to the scrap side
            q = (x + L * math.cos(u), y + L * math.sin(u))
            if clear(q, (x, y)):
                return [(*q, 0.0)] + run
        L /= 2
    return None


def _tab_runs(verts, n, width, kerf):
    """open runs that leave n bridges of `width`: the beam eats kerf/2 into each end, so the gap on the path is width + kerf. Bridges go to the nearest straight stretch that holds them, or to an arc when no straight one is left."""
    segs = _segs(verts, True)
    lens = [_seg_len(s) for s in segs]
    pos = np.concatenate([[0], np.cumsum(lens)])
    g, T = width + kerf, pos[-1]
    spans = [(pos[i] + g / 2 + 1.0, pos[i + 1] - g / 2 - 1.0) for i in range(len(segs)) if abs(segs[i][2]) < 1e-12 and lens[i] > g + 2.0]
    bent = [(pos[i] + g / 2 + 0.2, pos[i + 1] - g / 2 - 0.2) for i in range(len(segs)) if abs(segs[i][2]) > 1e-12 and lens[i] > g + 0.4 and _arc(*segs[i])[2] > 3 * g]
    at = []
    for i in range(n):
        want = (i + 0.5) * T / n
        for sp in (spans, bent):
            c = [min(max(want, a), b) for a, b in sp]
            c = [v for v in c if all(min(abs(v - o), T - abs(v - o)) > g + 2.0 for o in at)]
            if c:
                break
        if not c:
            raise BadJob(f"laser_p3: no room for tab {i + 1} of {n}")
        at.append(min(c, key=lambda v: abs(v - want)))
    at.sort()
    return [_sub(verts, True, a + g / 2, (at[i + 1] if i + 1 < n else at[0] + T) - g / 2) for i, a in enumerate(at)]


def _plan(placed, kerf, lead, W, H, skeleton):
    """placed parts of one sheet -> ordered operations [{"op","part","verts","closed"}]"""
    from shapely.geometry import LineString, box
    from shapely.ops import unary_union
    k = kerf / 2
    solid = unary_union([p["poly"] for p in placed])
    sheet = box(0, 0, W, H)
    cs = []
    for p in placed:
        arcs = [(x, y, r + d) for x, y, r in p["arcs"] for d in (k, -k) if r + d > 0]
        for i, r in enumerate([p["path"].exterior] + list(p["path"].interiors)):
            a, b, c, d = r.bounds
            cs.append({"part": p["name"], "outer": i == 0, "verts": _ring(r.coords, [q for q in arcs if q[0] + q[2] > a - 0.01 and q[0] - q[2] < c + 0.01 and q[1] + q[2] > b - 0.01 and q[1] - q[2] < d + 0.01]), "area": _ringpoly(r), "tabs": p["tabs"] if i == 0 else None})
    items, skipped, need, lines = [], 0, 0, [c["area"].exterior for c in cs]
    for p in placed:
        items += [{"op": "ENGRAVE", "part": p["name"], "verts": v, "closed": True} for v in p["engrave"]] + [{"op": "SCORE", "part": p["name"], "verts": v, "closed": c} for v, c in p["score"]]
    for i, c in enumerate(cs):
        rep = c["area"].representative_point() if not c["outer"] else c["area"].exterior.interpolate(0)
        depth = sum(1 for j, o in enumerate(cs) if j != i and o["area"].area > c["area"].area and o["area"].contains(rep))
        if depth > MAX_DEPTH:
            raise BadJob(f"laser_p3: contours nested {depth} deep; only {MAX_DEPTH} are supported")
        op = f"CUT_D{depth}"
        if c["tabs"]:
            items += [{"op": op, "part": c["part"], "verts": v, "closed": False, "fixed": False} for v in _tab_runs(c["verts"], int(c["tabs"]["count"]), float(c["tabs"]["width_mm"]), kerf)]
            continue
        got = None
        if lead > 0:
            need += 1

            def clear(q, x, c=c, i=i):
                ln = LineString([q, x])
                b = ln.buffer(k)
                tip = LineString([q, (q[0] + (x[0] - q[0]) * 0.98, q[1] + (x[1] - q[1]) * 0.98)])
                if not sheet.contains(b) or b.intersection(solid).area > 1e-3 or tip.distance(lines[i]) < 1e-6:
                    return False
                return all(ln.distance(o) >= kerf + skeleton for j, o in enumerate(lines) if j != i)
            got = _lead(c["verts"], lead, c["outer"], clear)
            skipped += got is None
        items.append({"op": op, "part": c["part"], "verts": got or c["verts"], "closed": got is None, "fixed": got is not None})
    return _order(items), {"leads_wanted": need, "leads_without_room": skipped}


def _order(items):
    """nearest neighbour inside each layer; closed paths may start at any vertex, open ones at either end unless they carry a lead-in"""
    out, at = [], (0.0, 0.0)
    for op, _, _ in OPS:
        todo = [i for i in items if i["op"] == op]
        while todo:
            best = None
            for i, it in enumerate(todo):
                v = it["verts"]
                starts = [0] if it.get("fixed") or _as_circle(v, it["closed"]) else range(len(v)) if it["closed"] else (0, len(v) - 1)
                for s in starts:
                    d = math.dist(at, v[s][:2])
                    if best is None or d < best[0]:
                        best = (d, i, s)
            _, i, s = best
            it = dict(todo.pop(i))
            if it["closed"]:
                it["verts"] = it["verts"][s:] + it["verts"][:s]
                at = it["verts"][0][:2]
            else:
                it["verts"] = _reverse(it["verts"]) if s else it["verts"]
                at = it["verts"][-1][:2]
            out.append(it)
    return out


def _travel(items):
    d, at = 0.0, (0.0, 0.0)
    for it in items:
        d += math.dist(at, it["verts"][0][:2])
        at = it["verts"][0 if it["closed"] else -1][:2]
    return d


# ---------------------------------------------------------------- writers
def write_svg(items, W, H, path):
    """true-scale SVG: width and height in mm, viewBox in the same mm, y flipped, stroke on every element, circles and arcs kept, no transforms, no text"""
    f = lambda v: f"{v:.4f}".rstrip("0").rstrip(".") if abs(v) > 5e-5 else "0"          # noqa: E731
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="{f(W)}mm" height="{f(H)}mm" viewBox="0 0 {f(W)} {f(H)}">']
    for op, its in itertools.groupby(items, key=lambda i: i["op"]):                          # file order = cutting order; one group per layer when the plan is right
        col = COLOUR[op]
        o.append(f'<g id="{op}">')
        sty = f'fill="{col if op == "ENGRAVE" else "none"}" stroke="{col}" stroke-width="0.1"'
        for it in its:
            c = _as_circle(it["verts"], it["closed"])
            if c:
                o.append(f'<circle cx="{f(c[0])}" cy="{f(H - c[1])}" r="{f(c[2])}" {sty}/>')
                continue
            v = it["verts"]
            d = [f"M{f(v[0][0])},{f(H - v[0][1])}"]
            for p0, p1, b in _segs(v, it["closed"]):
                e = f"{f(p1[0])},{f(H - p1[1])}"
                d.append(f"L{e}" if abs(b) < 1e-12 else f"A{f(_arc(p0, p1, b)[2])},{f(_arc(p0, p1, b)[2])} 0 {int(abs(b) > 1)} {int(b < 0)} {e}")
            o.append(f'<path d="{" ".join(d)}{" Z" if it["closed"] else ""}" {sty}/>')
        o.append("</g>")
    open(path, "w").write("\n".join(o + ["</svg>"]) + "\n")
    return path


def write_dxf(items, W, H, path):
    """R2010 DXF in millimetres ($INSUNITS 4), one layer and colour per operation, LWPOLYLINE with bulges and CIRCLE; the sheet size is in $LIMMAX, not drawn (a drawn sheet edge would get cut)"""
    import ezdxf
    doc = ezdxf.new("R2010", units=4)
    for op, col, aci in OPS:
        if any(i["op"] == op for i in items):
            doc.layers.add(op, color=aci, true_color=int(col[1:], 16))
    att = {o: {"layer": o, "color": a, "true_color": int(c[1:], 16)} for o, c, a in OPS}
    msp = doc.modelspace()
    msp.reset_limits((0, 0), (W, H))
    doc.header["$LIMMIN"], doc.header["$LIMMAX"], doc.header["$MEASUREMENT"] = (0, 0), (W, H), 1
    for it in items:
        c = _as_circle(it["verts"], it["closed"])
        if c:
            msp.add_circle(c[:2], c[2], dxfattribs=att[it["op"]])
        else:
            msp.add_lwpolyline(it["verts"], format="xyb", close=it["closed"], dxfattribs=att[it["op"]])
    doc.saveas(path)
    return path


# ---------------------------------------------------------------- independent readers (share nothing with the writers but the layer and colour names)
def _sweep(cx, cy, r, a0, sw, sag=1e-3):
    n = max(2, math.ceil(abs(sw) / (2 * math.acos(max(-1.0, 1 - sag / r)))) if r > sag else 2)
    a = a0 + sw * np.arange(1, n + 1) / n
    return [(cx + r * math.cos(v), cy + r * math.sin(v)) for v in a]


def read_svg(path):
    """an SVG as a laser program sees it: every path in mm with y up, its layer from the stroke colour, in document order. Handles path M L H V A Z (absolute), circle, no transforms; raises on anything else.
    A length without a unit is a CSS pixel, 1/96 inch (W3C, CSS Values and Units Level 3, https://www.w3.org/TR/css-values-3/, opened 1 Jan 2027)."""
    root = ET.parse(path).getroot()
    tag = lambda e: e.tag.split("}")[-1]                                                     # noqa: E731
    if tag(root) != "svg":
        raise ValueError("not an SVG")
    unit = {"mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4 / 72, "px": 25.4 / 96, "": 25.4 / 96}
    size = []
    for a in ("width", "height"):
        m = re.fullmatch(r"\s*([\d.eE+-]+)\s*([a-z]*)\s*", root.get(a, ""))
        if not m or m.group(2) not in unit:
            raise ValueError(f"no usable {a}")
        size.append((float(m.group(1)) * unit[m.group(2)], m.group(2)))
    vb = [float(v) for v in re.split(r"[\s,]+", root.get("viewBox", f"0 0 {size[0][0]} {size[1][0]}").strip())]
    sx, sy = size[0][0] / vb[2], size[1][0] / vb[3]
    names = {c.lower(): n for n, c, _ in OPS}
    out = {"kind": "svg", "unit": size[0][1] or "px", "true_unit": size[0][1] in ("mm", "cm", "in"), "mm_per_unit": sx, "aspect_ok": abs(sx / sy - 1) < 1e-4, "w": size[0][0], "h": size[1][0], "paths": [], "curves": 0, "text": 0}

    def walk(e, stroke):
        stroke = e.get("stroke", stroke)
        if e.get("transform"):
            raise ValueError("transform not expected")
        t = tag(e)
        odd = set(e.attrib) - {"id", "stroke", "stroke-width", "fill", "cx", "cy", "r", "d"} - ({"width", "height", "viewBox", "version"} if e is root else set())
        if odd and t not in ("text", "tspan"):
            raise ValueError(f"attribute {sorted(odd)[0]} on {t} not expected")                  # style, class, display, clip-path ... can hide, recolour or move a line
        if t in ("svg", "g"):
            for c in e:
                walk(c, stroke)
            return
        if t in ("text", "tspan"):
            out["text"] += 1
            return
        if t == "circle":
            cx, cy, r = (float(e.get(a)) for a in ("cx", "cy", "r"))
            subs = [([(cx + r, cy)] + _sweep(cx, cy, r, 0.0, 2 * math.pi), True)]
            out["curves"] += 1
        elif t == "path":
            subs = _svg_d(e.get("d", ""), out)
        else:
            raise ValueError(f"element {t} not expected")
        for pts, closed in subs:
            xy = np.array([((x - vb[0]) * sx, size[1][0] - (y - vb[1]) * sy) for x, y in pts])
            out["paths"].append({"layer": names.get((stroke or "").lower(), f"?{stroke}"), "xy": xy, "closed": closed})
    walk(root, None)
    return out


def _svg_d(d, out):
    tok = re.findall(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", d)
    subs, cur, i, cmd = [], None, 0, None
    while i < len(tok):
        if tok[i].isalpha():
            cmd = tok[i]
            i += 1
        if cmd == "Z":
            if cur[0] != cur[-1]:
                cur.append(cur[0])
            subs.append((cur, True))
            cur = None
            continue
        n = {"M": 2, "L": 2, "H": 1, "V": 1, "A": 7}.get(cmd)
        if n is None:
            raise ValueError(f"path command {cmd} not expected")
        a = [float(v) for v in tok[i:i + n]]
        i += n
        if cmd == "M":
            if cur:
                subs.append((cur, False))
            cur, cmd = [(a[0], a[1])], "L"
        elif cmd == "L":
            cur.append((a[0], a[1]))
        elif cmd in "HV":
            cur.append((a[0], cur[-1][1]) if cmd == "H" else (cur[-1][0], a[0]))
        else:                                                                                # endpoint to centre form, SVG 2 appendix B.2.4, for rx = ry
            (x1, y1), r, x2, y2 = cur[-1], abs(a[0]), a[5], a[6]
            if abs(a[0] - a[1]) > 1e-9:
                raise ValueError("ellipse not expected")
            hx, hy = (x2 - x1) / 2, (y2 - y1) / 2
            q = hx * hx + hy * hy
            r = max(r, math.sqrt(q))
            s = math.sqrt(max(0.0, (r * r - q) / q)) * (1 if a[3] != a[4] else -1)
            cx, cy = x1 + hx - s * hy, y1 + hy + s * hx
            a0 = math.atan2(y1 - cy, x1 - cx)
            sw = math.atan2(y2 - cy, x2 - cx) - a0
            sw += 2 * math.pi if a[4] and sw < 0 else -2 * math.pi if not a[4] and sw > 0 else 0
            cur += _sweep(cx, cy, r, a0, sw)
            cur[-1] = (x2, y2)
            out["curves"] += 1
    if cur:
        subs.append((cur, False))
    return subs


def read_dxf(path):
    """an ASCII DXF straight from its group codes (no ezdxf): LINE, ARC, CIRCLE, LWPOLYLINE in file order, layer = operation, scaled by $INSUNITS. Raises on other entities."""
    raw = open(path, encoding="utf-8", errors="replace").read().splitlines()
    g = [(int(raw[i]), raw[i + 1].strip()) for i in range(0, len(raw) - 1, 2)]
    head, sec, ents, i, lays = {}, None, [], 0, {}
    while i < len(g):
        c, v = g[i]
        if c == 0 and v == "SECTION":
            sec = g[i + 1][1]
            i += 2
            continue
        if c == 0 and v == "ENDSEC":
            sec = None
        elif sec == "HEADER" and c == 9:
            j = i + 1
            while j < len(g) and g[j][0] not in (0, 9):
                head.setdefault(v, {})[g[j][0]] = g[j][1]
                j += 1
            i = j
            continue
        elif sec == "TABLES" and c == 0 and v == "LAYER":
            j, L = i + 1, {}
            while j < len(g) and g[j][0] != 0:
                L[g[j][0]] = g[j][1]
                j += 1
            lays[L.get(2, "")] = L
            i = j
            continue
        elif sec == "ENTITIES":
            if c == 0:
                ents.append((v, []))
            elif ents:
                ents[-1][1].append((c, v))
        i += 1
    code = int(head.get("$INSUNITS", {}).get(70, 0))
    u = {1: 25.4, 4: 1.0, 5: 10.0}.get(code)
    s = u or 1.0
    lim = head.get("$LIMMAX", {})
    out = {"kind": "dxf", "unit": {1: "in", 4: "mm", 5: "cm"}.get(code, f"code {code}"), "true_unit": u is not None, "mm_per_unit": s, "aspect_ok": True, "w": float(lim.get(10, 0)) * s, "h": float(lim.get(20, 0)) * s, "paths": [], "curves": 0, "text": 0}
    for t, gs in ents:
        d = {c: v for c, v in gs}
        F = lambda c, z=0.0, d=d: float(d.get(c, z)) * s                                    # noqa: E731
        if t in ("TEXT", "MTEXT"):
            out["text"] += 1
            continue
        if float(d.get(230, 1)) < 0 or abs(float(d.get(210, 0))) + abs(float(d.get(220, 0))) > 1e-9:
            raise ValueError(f"a mirrored or tilted {t}")
        lay = d.get(8, "0")
        L = lays.get(lay, {})
        if d.get(67, "0") != "0" or d.get(60, "0") != "0" or int(L.get(62, 7)) < 0 or int(L.get(70, 0)) & 1:
            raise ValueError(f"a hidden {t} on layer {lay} (paper space, invisible, or its layer is off or frozen)")
        if lay in RANK:                                                                     # the colour must say the same as the layer: Studio goes by colour
            aci = d.get(62, "256")
            aci = L.get(62) if aci in ("0", "256") else aci
            tc = d.get(420, L.get(420) if d.get(62, "256") == "256" else None)
            if aci != str(next(o[2] for o in OPS if o[0] == lay)) or tc is not None and int(tc) != int(COLOUR[lay][1:], 16):
                lay = f"?{lay} in another colour"
        if t == "LINE":
            pts, closed = [(F(10), F(20)), (F(11), F(21))], False
        elif t in ("CIRCLE", "ARC"):
            full = t == "CIRCLE"
            a0 = 0.0 if full else math.radians(float(d[50]))
            sw = 2 * math.pi if full else math.radians((float(d[51]) - float(d[50])) % 360)
            pts, closed = [(F(10) + F(40) * math.cos(a0), F(20) + F(40) * math.sin(a0))] + _sweep(F(10), F(20), F(40), a0, sw), full
            out["curves"] += 1
        elif t == "LWPOLYLINE":
            V = []
            for c, v in gs:
                if c == 10:
                    V.append([float(v) * s, 0.0, 0.0])
                elif c == 20:
                    V[-1][1] = float(v) * s
                elif c == 42:
                    V[-1][2] = float(v)
            closed = bool(int(d.get(70, 0)) & 1)
            pts = [tuple(V[0][:2])]
            for a, b in zip(V, V[1:] + ([V[0]] if closed else [])):
                if abs(a[2]) > 1e-9:
                    th, ch = 4 * math.atan(a[2]), math.dist(a[:2], b[:2])
                    r = ch / 2 / math.sin(abs(th) / 2)
                    e = math.atan2(b[1] - a[1], b[0] - a[0])
                    w = e + math.copysign(math.pi / 2, th) - th / 2                          # direction from the start point to the centre
                    cx, cy = a[0] + r * math.cos(w), a[1] + r * math.sin(w)
                    pts += _sweep(cx, cy, r, w + math.pi, th)
                    pts[-1] = tuple(b[:2])
                    out["curves"] += 1
                else:
                    pts.append(tuple(b[:2]))
        else:
            raise ValueError(f"entity {t} not expected")
        out["paths"].append({"layer": lay, "xy": np.array(pts), "closed": closed})
    return out


# ---------------------------------------------------------------- judge
def _polys(g):
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and not p.is_empty]


def _double(lines):
    """length cut twice: pieces of cut line within 0.02 mm of, and within 7 degrees of, another piece. Each overlapping pair counts once."""
    from shapely import STRtree, linestrings
    A = np.vstack([l[:-1] for l in lines])
    B = np.vstack([l[1:] for l in lines])
    L = np.hypot(*(B - A).T)
    A, B, L = A[L > 1e-9], B[L > 1e-9], L[L > 1e-9]
    U = (B - A) / L[:, None]
    seg = linestrings(np.stack([A, B], 1))
    i, j = STRtree(seg).query(seg, predicate="dwithin", distance=0.02)
    i, j = i[i < j], j[i < j]
    i, j = (v[np.abs(U[i, 0] * U[j, 1] - U[i, 1] * U[j, 0]) < 0.12] for v in (i, j))
    p, q = np.einsum("ij,ij->i", A[j] - A[i], U[i]), np.einsum("ij,ij->i", B[j] - A[i], U[i])
    lo, hi = np.maximum(0, np.minimum(p, q)), np.minimum(L[i], np.maximum(p, q))
    mid = A[i] + U[i] * ((lo + hi) / 2)[:, None]
    off = np.abs(U[j, 0] * (mid[:, 1] - A[j, 1]) - U[j, 1] * (mid[:, 0] - A[j, 0]))
    return float(np.sum(np.where((hi > lo) & (off < 0.02), hi - lo, 0.0)))


def _scale_name(r):
    known = {72 / 96: "72/96 dpi mix-up", 96 / 72: "96/72 dpi mix-up", 25.4 / 96: "millimetres read as 96 dpi pixels", 25.4 / 72: "millimetres read as 72 dpi points", 1 / 25.4: "millimetres read or written as inches (1/25.4)", 25.4: "inches read or written as millimetres (25.4)",
             96 / 25.4: "96 dpi pixels read as millimetres", 72 / 25.4: "72 dpi points read as millimetres"}
    k = min(known, key=lambda v: abs(math.log(r / v)))
    return known[k] if abs(r / k - 1) < 0.01 else f"scale {r:.4f}"


def replay(rd, want):
    """judge one sheet. rd: read_svg or read_dxf result. want: {"parts": [{"name", "poly" (finished, sheet coordinates), "tabs", "arcs"}], "score": [LineString], "engrave": [LineString], "sheet": (W, H), "kerf", "lead",
    "edge_tol", "min_web", "min_skeleton"} from the job and the nest, never from the file writer. Returns {check: {"pass", ...}}."""
    from shapely import STRtree
    from shapely.geometry import LineString, Point, box
    from shapely.ops import nearest_points, unary_union
    k, (W, H), tol = want["kerf"] / 2, want["sheet"], want["edge_tol"]
    C = {}
    cuts = [(i, p) for i, p in enumerate(rd["paths"]) if p["layer"].startswith("CUT_D")]
    unknown = sorted({p["layer"] for p in rd["paths"] if p["layer"] not in RANK})
    C["layers_known"] = {"pass": not unknown and not rd["text"], "unknown": unknown, "text_elements": rd["text"]}
    if not cuts:
        C["parts_freed"] = {"pass": False, "why": "no cut paths in the file"}
        return C
    lines = [LineString(p["xy"]) for _, p in cuts]
    # scale: content size against the designed size, before anything else, so that a unit mistake gets its name
    wb = unary_union([p["poly"] for p in want["parts"]]).buffer(k).bounds
    xy = np.vstack([p["xy"] for _, p in cuts])
    fw, fh = np.ptp(xy, axis=0)
    ww, wh = wb[2] - wb[0], wb[3] - wb[1]
    mb = unary_union([p["poly"].buffer(k, join_style=2, mitre_limit=10.0) for p in want["parts"]]).bounds           # a mitred path runs further past a sharp tip than the beam's round edge
    slack = 2 * want["lead"] + 0.05
    bad = not (ww - 0.05 <= fw <= mb[2] - mb[0] + slack and wh - 0.05 <= fh <= mb[3] - mb[1] + slack)
    C["true_scale"] = {"pass": bool(not bad and rd["true_unit"] and rd["aspect_ok"] and abs(rd["w"] - W) < 0.01 and abs(rd["h"] - H) < 0.01), "file_mm": [round(float(fw), 3), round(float(fh), 3)], "designed_mm": [round(ww, 3), round(wh, 3)], "unit": rd["unit"],
                       "sheet_in_file_mm": [round(rd["w"], 3), round(rd["h"], 3)], **({"looks_like": _scale_name(float((fw + fh) / (ww + wh)))} if bad else {})}
    allxy = np.vstack([p["xy"] for p in rd["paths"]])
    r = np.array([k if p["layer"].startswith("CUT_D") else 0.0 for p in rd["paths"] for _ in p["xy"]])
    out = (allxy[:, 0] - r < 0) | (allxy[:, 1] - r < 0) | (allxy[:, 0] + r > W) | (allxy[:, 1] + r > H)
    C["on_the_bed"] = {"pass": bool(not out.any() and W <= BED[0] and H <= BED[1]), "points_outside": int(out.sum()), "sheet_mm": [W, H], "bed_mm": list(BED)}
    # order: layer rank must never fall; then cut one path at a time and see whether anything still to do lies in a piece that is already loose.
    # Studio may reorder inside a layer, so a path of the same layer inside the loosened piece fails too, whatever its place in the file
    rk = [RANK.get(p["layer"], -1) for p in rd["paths"]]
    falls = [i for i in range(1, len(rk)) if rk[i] < rk[i - 1]]
    bufs = [l.buffer(k, quad_segs=16) for l in lines]
    pts = [Point(p["xy"][len(p["xy"]) // 2]) for p in rd["paths"]]
    tree, groups, late = STRtree(pts), [], []
    for (i, _), b in zip(cuts, bufs):
        hit = [g for g in groups if g.intersects(b)]
        g = unary_union(hit + [b])
        groups = [q for q in groups if q not in hit] + [g]
        for p in _polys(g):
            for h in p.interiors:
                late += [(int(j), i) for j in tree.query(_ringpoly(h), predicate="contains") if j > i or (j != i and rk[j] == rk[i])]
    # the cut sheet names one colour per nesting depth; a path in another cut colour may still be in a safe order, but nobody is told to set that colour
    from shapely import prepare
    rings = [(_ringpoly(r), i > 0) for p in want["parts"] for i, r in enumerate([p["poly"].exterior, *p["poly"].interiors])]
    for g, _ in rings:
        prepare(g)
    rt, off = STRtree([g for g, _ in rings]), []
    for i, p in cuts:
        q = pts[i]
        d = sum(1 - (rings[j][1] and rings[j][0].exterior.distance(q) < k + 0.5) for j in rt.query(q, predicate="within"))
        if p["layer"] != f"CUT_D{min(d, MAX_DEPTH)}":
            off.append(i)
    C["order"] = {"pass": not falls and not late and not off, "not_the_layer_of_its_depth": off[:5], "layer_order_breaks": falls[:5], "cut_after_its_piece_came_loose": sorted(set(late))[:5]}
    # crossing and double lines
    tr = STRtree(lines)
    a, b = tr.query(lines, predicate="crosses")
    cross = sorted({(int(i), int(j)) for i, j in zip(a, b) if i < j})
    over = [(p["name"], q["name"]) for i, p in enumerate(want["parts"]) for q in want["parts"][i + 1:] if p["poly"].intersects(q["poly"]) and p["poly"].intersection(q["poly"]).area > 1e-6]
    C["no_overlap"] = {"pass": not cross and not over, "crossing_paths": cross[:5], "overlapping_parts": over[:5]}
    dbl = sum(_double(q) for q in ([p["xy"] for p in rd["paths"] if (p["layer"].startswith("CUT_D") if op == "CUT" else p["layer"] == op)] for op in ("CUT", "SCORE", "ENGRAVE")) if q)
    C["no_double_cuts"] = {"pass": dbl < 0.2, "length_mm": round(dbl, 3)}
    # sweep the kerf
    swept = unary_union(bufs)
    sheet = box(0, 0, W, H)
    pieces = _polys(sheet.difference(swept))
    edge = sheet.exterior

    def piece_of(part, ps, t):
        c = [(ps[i].intersection(part).area, i) for i in t.query(part, predicate="intersects")]
        return ps[max(c)[1]] if c else None
    tabbed = [p for p in want["parts"] if p.get("tabs")]
    if tabbed:
        ends = [Point(e) for l, (_, p) in zip(lines, cuts) if not p["closed"] and l.distance(unary_union([q["poly"] for q in tabbed])) < 2 * k + tol for e in (l.coords[0], l.coords[-1])]
        t0, joins, bad, used = STRtree(pieces), [], [], set()
        for p in tabbed:
            n, w = int(p["tabs"]["count"]), float(p["tabs"]["width_mm"])
            pc = piece_of(p["poly"], pieces, t0)
            held = pc is not None and pc.intersects(edge) or (pc is not None and pc.area > 1.05 * p["poly"].area)
            E = [(i, e) for i, e in enumerate(ends) if i not in used and p["poly"].distance(e) < k + tol]
            got = []
            while E:
                i, e = E.pop()
                c = [(e.distance(f), j, f) for j, f in E]
                if c and min(c)[0] < 2 * w + 2 * k + 1.0:
                    dd, j, f = min(c, key=lambda v: v[0])
                    E = [v for v in E if v[0] != j]
                    used |= {i, j}
                    got.append(dd - 2 * k)
                    joins.append(LineString([e, f]).buffer(k))
            if not held or len(got) != n or any(abs(g - w) > 0.05 for g in got):
                bad.append({"part": p["name"], "held": bool(held), "bridges_mm": [round(g, 3) for g in got], "wanted": [n, w]})
        C["tabs_hold"] = {"pass": not bad, "parts": bad}
        swept = unary_union([swept] + joins)                     # snap the bridges, then compare as usual
        pieces = _polys(sheet.difference(swept))
    tree = STRtree(pieces)
    lost, uncut, missing, size, hurt, thin, matched, worst = [], [], [], [], [], [], set(), 0.0
    for p in want["parts"]:
        P, n = p["poly"], p["name"]
        for g in _polys(P.buffer(-tol).intersection(swept)):
            if g.area > 1e-4:
                hurt.append(n)
                break
        pc = piece_of(P, pieces, tree)
        if pc is None or pc.intersection(P).area < 0.5 * P.area:
            missing.append(n)
            continue
        matched.add(id(pc))
        if pc.intersects(edge) or any(q is not p and q["poly"].intersects(pc) and q["poly"].intersection(pc).area > 0.01 * q["poly"].area for q in want["parts"]):
            uncut.append(n)
            continue
        best = P.buffer(k, quad_segs=16).buffer(-k, quad_segs=16)          # closing by the beam: the best any cut of this kerf can do in a tight inside corner
        odd = False
        prepare(pc)
        for h in P.interiors:
            hp = _ringpoly(h)
            if pc.intersects(hp) and pc.intersection(hp).area > 0.5 * hp.area:
                (uncut if any(hp.buffer(k / 2).contains(LineString(l.coords[1:])) for l in lines) else lost).append(n + " hole")
                odd = True
        for g in _polys(best.difference(P)) + ([] if odd else _polys(pc.difference(P.buffer(tol)))):
            if g.area < math.pi * (0.1 * k) ** 2:                              # too small to hold the disc the next line looks for
                continue
            core = g.buffer(-0.1 * k).buffer(0.1 * k)                         # without the rounding hairlines that trail from a notch's filled tip
            if not core.is_empty and math.hypot(core.bounds[2] - core.bounds[0], core.bounds[3] - core.bounds[1]) > 5 * k:
                lost.append(n)
                break
        D = pc.symmetric_difference(best)
        err = 0.0
        if not D.buffer(-tol / 2).is_empty:                                 # a band thicker than edge_tol somewhere along the outline
            lo, hi = tol / 2, max(P.bounds[2] - P.bounds[0], P.bounds[3] - P.bounds[1])
            for _ in range(20):
                m = math.sqrt(lo * hi)
                lo, hi = (m, hi) if not D.buffer(-m).is_empty else (lo, m)
            err = 2 * lo
            size.append({"part": n, "edge_error_mm": round(err, 3)})
        dim = max(abs((pc.bounds[q + 2] - pc.bounds[q]) - (P.bounds[q + 2] - P.bounds[q])) for q in (0, 1))
        worst = max(worst, dim)
        w = want["min_web"]
        rest = pc.difference(pc.buffer(-w / 2).buffer(w / 2 * 1.0001, quad_segs=32))
        for g in _polys(rest):                                              # corner fillets of the opening are small; anything fat or long is material thinner than the limit
            core = g.buffer(-0.005).buffer(0.005)                           # rounding leaves hairlines under 0.01 mm wide along a notch's sides; no real web is that thin
            if core.is_empty:
                continue
            a, b, c, d = core.bounds
            if math.hypot(c - a, d - b) > 1.5 * w or (g.area >= math.pi * (0.2 * w) ** 2 and not g.buffer(-0.2 * w).is_empty):
                thin.append(n)
                break
    C["parts_freed"] = {"pass": not missing, "missing": missing, "freed": len(want["parts"]) - len(missing) - len([u for u in uncut if " hole" not in u])}
    C["no_uncut_connections"] = {"pass": not uncut, "parts": uncut}
    C["no_lost_features"] = {"pass": not lost, "parts": sorted(set(lost)), "means": "a hole or notch of the design is missing or narrower than the kerf"}
    C["parts_intact"] = {"pass": not hurt, "parts": hurt, "means": "a cut runs through finished material"}
    C["size"] = {"pass": not size, "parts": size, "worst_outside_dimension_error_mm": round(worst, 4), "edge_tol_mm": tol}
    holes = [_ringpoly(h) for p in want["parts"] for h in p["poly"].interiors]
    ht = STRtree(holes)
    in_hole = lambda q: sum(q.intersection(holes[j]).area for j in ht.query(q, predicate="intersects"))  # noqa: E731
    stray = [round(q.area, 2) for q in pieces if id(q) not in matched and not q.intersects(edge) and q.area > 0.05 and in_hole(q) < 0.5 * q.area]
    C["no_stray_pieces"] = {"pass": not stray, "areas_mm2": stray[:10]}
    # webs between neighbouring cuts
    solid, near, ms, mw = unary_union([p["poly"] for p in want["parts"]]), [], math.inf, math.inf
    reach = max(want["min_web"], want["min_skeleton"]) + 2 * k + 5.0
    a, b = tr.query(lines, predicate="dwithin", distance=reach)
    maxtab = max([float(p["tabs"]["width_mm"]) for p in tabbed], default=-1.0) + 2 * k + 0.1
    for i, j in zip(a, b):
        if i >= j:
            continue
        q = nearest_points(lines[i], lines[j])
        d = q[0].distance(q[1])
        if d < 1e-3:                                                        # touching, crossing or doubled lines have their own checks
            continue
        if tabbed and not cuts[i][1]["closed"] and not cuts[j][1]["closed"] and d <= maxtab:
            continue
        mid = Point((q[0].x + q[1].x) / 2, (q[0].y + q[1].y) / 2)
        if solid.contains(mid):
            mw = min(mw, d - 2 * k)
        else:
            ms = min(ms, d - 2 * k)
    me = min(min(xy[:, 0].min(), xy[:, 1].min(), W - xy[:, 0].max(), H - xy[:, 1].max()) for xy in (p["xy"] for _, p in cuts)) - k
    near = [x for x, v in (("sheet edge", me < want["min_skeleton"] - 1e-3), ("part", mw < want["min_web"] - 1e-3), ("skeleton", ms < want["min_skeleton"] - 1e-3)) if v]
    C["no_thin_webs"] = {"pass": not thin and not near, "parts": thin, "between_cuts": near, "min_web_in_part_mm": None if mw == math.inf else round(mw, 3), "min_web_in_skeleton_mm": None if ms == math.inf else round(ms, 3), "min_web_to_sheet_edge_mm": round(float(me), 3),
                         "limits_mm": [want["min_web"], want["min_skeleton"]], "status": "limits set by the user or by project default; not from a published source"}
    # score and engrave lines where they should be
    bad = {}
    for op in ("SCORE", "ENGRAVE"):
        f, w = unary_union([LineString(p["xy"]) for p in rd["paths"] if p["layer"] == op]), unary_union(want[op.lower()])
        extra, gone = (f.difference(w.buffer(tol)).length if not f.is_empty else 0.0), (w.difference(f.buffer(tol)).length if not w.is_empty else 0.0)
        if max(extra, gone) > 0.05:
            bad[op] = {"extra_mm": round(extra, 2), "missing_mm": round(gone, 2)}
    C["marks_in_place"] = {"pass": not bad, **bad}
    nc = want["curves"]
    C["arcs_kept"] = {"pass": rd["curves"] >= nc, "in_file": rd["curves"], "designed": nc}
    return C


# ---------------------------------------------------------------- outputs
def _preview(items, parts, W, H, kerf, path):
    """sheet picture: black background, no text"""
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    fig = Figure(figsize=(16, 16 * H / W), dpi=120, facecolor="black")
    ax = fig.add_axes([0.01, 0.01, 0.98, 0.98], facecolor="black")
    ax.axis("off")
    ax.set_aspect("equal")
    ax.plot([0, W, W, 0, 0], [0, 0, H, H, 0], color="#555555", lw=0.8)
    for p in parts:
        ax.fill(*p["poly"].exterior.xy, color="#2A2A2A", lw=0)
        for h in p["poly"].interiors:
            ax.fill(*h.xy, color="black", lw=0)
    for it in items:
        ax.plot(*zip(*flatten(it["verts"], it["closed"], 0.01)), color={"#0000FF": "#4D7DFF"}.get(COLOUR[it["op"]], COLOUR[it["op"]]), lw=0.9)
    ax.set_xlim(-W * 0.005, W * 1.005)
    ax.set_ylim(-H * 0.005, H * 1.005)
    fig.savefig(path, facecolor="black")
    return path


def _time(sheets, settings):
    """seconds per operation at the given speeds, travel at 400 mm/s, no acceleration: a lower bound. Without a cut speed only lengths and a table for three speeds come back."""
    ln = {o: sum(_length(i["verts"], i["closed"]) for s in sheets for i in s if i["op"].startswith(o)) for o in ("CUT", "SCORE")}
    area = sum(_poly(i["verts"]).area for s in sheets for i in s if i["op"] == "ENGRAVE")
    tr = sum(_travel(s) for s in sheets)
    r = {"cut_length_mm": round(ln["CUT"], 1), "score_length_mm": round(ln["SCORE"], 1), "engrave_area_mm2": round(area, 1), "travel_mm": round(tr, 1), "seconds": {"travel": round(tr / RAPID_MM_S, 1)}, "missing_speed_for": [],
         "cut_seconds_per_pass_at_mm_s": {str(v): round(ln["CUT"] / v, 0) for v in (5, 10, 20)}, "note": "no acceleration, piercing or overhead: a lower bound"}
    for o, q in (("cut", ln["CUT"]), ("score", ln["SCORE"]), ("engrave", area)):
        s = settings.get(o, {})
        if q <= 0:
            continue
        v, line = s.get("speed_mm_s"), s.get("line_mm")
        if not v or (o == "engrave" and not line):
            r["missing_speed_for"].append(o)
            continue
        r["seconds"][o] = round((q / line if o == "engrave" else q) / v * int(s.get("passes", 1)), 1)
    r["total_seconds"] = None if r["missing_speed_for"] else round(sum(r["seconds"].values()), 1)
    return r


def _cut_sheet(path, job, sheets, sizes, kerf, assumed, settings, tm, W, H, failed, imports, pitch, parts):
    def row(o):
        s = settings.get(o, {})
        f = lambda key, u="": f"{s[key]:g}{u}" if s.get(key) is not None else "test first"     # noqa: E731
        return f"| {o} | {f('speed_mm_s', ' mm/s')} | {f('power_pct', ' %')} | {f('passes')} | {s.get('source') or 'no source: test first'} |"
    used = [o for o in ("ENGRAVE", "SCORE") if any(i["op"] == o for s in sheets for i in s)]
    o = [f"# Cut sheet: {job.get('material', 'material not given')}, {job['thickness_mm']:g} mm, xTool P3", "", NOTE, ""]
    o += ["**CHECKS FAILED, do not cut: " + ", ".join(failed) + "**", ""] if failed else []
    o += [f"- Sheets: {len(sheets)} of {W:g} x {H:g} mm. Grain: {job['sheet'].get('grain') or 'none'}.", f"- Kerf in the files: {kerf:g} mm" + (" **(ASSUMED from the lens spot size. Cut the coupon, measure, put kerf_mm in the job.)**" if assumed else " (from the job)."),
          "" if not imports else "- From drawings: " + "; ".join(f"{n['file']}: {n['parts_found']} part{'s' if n['parts_found'] > 1 else ''}" + "".join(f", {n[k]} {w}" for k, w in (("duplicates_dropped", "doubled lines dropped"), ("zero_length_dropped", "empty lines dropped"), ("gaps_joined", "gaps joined")) if n[k])
          + (", left out: " + ", ".join(n["ignored_layers"]) if n["ignored_layers"] else "") for n in imports) + ".",
          (f"- Slats {pitch:g} mm apart (from the job). Tabs hold {sum(bool(p['tabs']) for s in parts for p in s)} small parts; snap them off by hand." if pitch else
           "- **Slat spacing not checked.** It can be changed by moving slats and xTool gives no number. " + (f"Smallest part side {min(min(p['poly'].bounds[2] - p['poly'].bounds[0], p['poly'].bounds[3] - p['poly'].bounds[1]) for s in parts for p in s):.1f} mm: " if parts and parts[0] else "")
           + "a part with a side under two slat spacings can tip or drop. Measure the spacing and put slats.pitch_mm in the job to get tabs."), "",
          "| Operation | Speed | Power | Passes | Source |", "|---|---|---|---|---|"] + [row(x) for x in [u.lower() for u in used] + ["cut"]]
    o += ["", "## In xTool Studio", "1. Import one file per sheet, SVG or DXF, not both. In the editor settings set \"Imported image too large for the canvas\" to \"Keep its size\", and turn on \"Auto-detect units if possible\" for DXF. Keep the DXF auto-close tolerance below the lead-in and tab lengths.",
          "2. Select everything and read W and H. They must match this table. If not, change the SVG DPI in the import settings or use the DXF; don't drag the corner.", "", "| Sheet | W x H must read | dpi 96 taken as 72 | dpi 72 taken as 96 | mm taken as 96 dpi pixels |", "|---|---|---|---|---|"]
    o += [f"| {i + 1} | **{a:.2f} x {b:.2f}** | {a * 96 / 72:.2f} x {b * 96 / 72:.2f} | {a * .75:.2f} x {b * .75:.2f} | {a * 25.4 / 96:.2f} x {b * 25.4 / 96:.2f} |" for i, (a, b) in enumerate(sizes)]
    o += ["", "3. Click each colour layer and set its type; Studio doesn't do this from the file:", "", "| Order | Colour | Layer | Type |", "|---|---|---|---|"]
    ops = [x for x, _, _ in OPS if any(i["op"] == x for s in sheets for i in s)]
    o += [f"| {i + 1} | {COLOUR[x]} | {x} | {'Engrave' if x == 'ENGRAVE' else 'Score' if x == 'SCORE' else 'Cut'} |" for i, x in enumerate(ops)]
    o += ["", "4. Put the layers in that order, top first, choose User defining and By layer. Check the order in the preview.", "5. **Leave Kerf Offset at 0.** The kerf is already in the paths; setting it again doubles it. Leave Studio's own lead-in and tabs off where the file has them.", "",
          "## Time", f"- Cut {tm['cut_length_mm']:g} mm, score {tm['score_length_mm']:g} mm, engrave {tm['engrave_area_mm2']:g} mm2, travel {tm['travel_mm']:g} mm.",
          f"- Total: {tm['total_seconds']:g} s, a lower bound (no acceleration)." if tm["total_seconds"] is not None else "- No total: speed missing for " + ", ".join(tm["missing_speed_for"]) + ". One cutting pass: " + ", ".join(f"{s:g} s at {v} mm/s" for v, s in tm["cut_seconds_per_pass_at_mm_s"].items()) + ".", ""]
    open(path, "w").write("\n".join(o))
    return path


def laser_p3(job, out, log=print, **opts):
    """kerf-compensated, ordered, true-scale SVG + DXF per sheet for xTool Studio, a cut sheet, a picture, and the replay verdict. opts override job keys of the same name."""
    from shapely import affinity
    from .generator_contract import only_keys
    only_keys("laser_p3", job, JOB_KEYS)
    job = {**job, **{k: v for k, v in opts.items() if v is not None}}
    base = job.get("_dir", ".")
    if REFUSED.search(str(job.get("material", ""))):
        raise BadJob("laser_p3: PVC and vinyl release chlorine when cut; refused")
    t = float(job.get("thickness_mm") or 0)
    if t <= 0:
        raise BadJob("laser_p3: thickness_mm is required (measure the sheet)")
    assumed = job.get("kerf_mm") is None
    kerf = ASSUMED_KERF_MM if assumed else float(job["kerf_mm"])
    if not 0 < kerf < 2:
        raise BadJob("laser_p3: kerf_mm must be between 0 and 2")
    sheet = job["sheet"]
    W, H = float(sheet["w_mm"]), float(sheet["h_mm"])
    if W > BED[0] or H > BED[1]:
        raise BadJob(f"laser_p3: sheet {W} x {H} mm is bigger than the P3's {BED[0]} x {BED[1]} mm; cut it down (conveyor jobs are not supported)")
    lim = {**LIMITS, "min_web_mm": 0.5 * t, **job.get("limits", {})}
    lead, gap = float(job.get("lead_in_mm", 0.0)), float(job.get("gap_mm", max(2.0, lim["min_skeleton_mm"] + kerf)))
    specs = list(job.get("parts", []))
    for g in job.get("generate", []):
        (kind, a), = g.items()
        if kind not in ("finger_box", "coupon"):
            raise BadJob(f"laser_p3: unknown generator {kind}")
        specs += {"finger_box": finger_box, "coupon": coupon}[kind](**{"thickness_mm": t, **a})
    if not specs or len({s["name"] for s in specs}) != len(specs):
        raise BadJob("laser_p3: parts are missing or share a name")
    slats = job.get("slats") or {}
    pitch = float(slats["pitch_mm"]) if slats.get("pitch_mm") else None
    if slats and not (pitch and pitch > 0):
        raise BadJob("laser_p3: slats needs pitch_mm, measured on the machine")
    flat, imports, big = [], [], []
    for sp in specs:
        got, note = _parts(sp, base, bool(job.get("test_only")))
        imports += [note] if note else []
        q = int(sp.get("qty", 1))
        if q < 1:
            raise BadJob(f"laser_p3: qty of {sp['name']} must be at least 1")
        for name, p in got:
            try:
                p["path"] = kerf_path(p["poly"], kerf)
            except AttributeError:
                raise BadJob(f"laser_p3: a hole or outline of {name} pinches into pieces at {kerf} mm kerf") from None
            (a, b, c, d), grain = p["path"].bounds, sp.get("grain", "free")
            if not any((c - a if r % 180 == 0 else d - b) <= BED[0] and (d - b if r % 180 == 0 else c - a) <= BED[1] for r in _angles(grain, sheet.get("grain"))):
                x0, y0, x1, y1 = p["poly"].bounds
                big.append(f"{name} is {x1 - x0:.1f} x {y1 - y0:.1f} mm" + (f" (grain {grain} fixes how it lies)" if min(c - a, d - b) <= BED[1] and max(c - a, d - b) <= BED[0] else ""))
            tabs = sp.get("tabs", job.get("tabs"))
            if tabs is None and pitch and "tabs" not in sp and min(c - a, d - b) < 2 * pitch:
                tabs = _auto_tabs(p, kerf, {**AUTO_TABS, **slats.get("tabs", {})})
            flat += [{**p, "name": name + (f"_{i + 1}" if q > 1 else ""), "grain": grain, "tabs": tabs} for i in range(q)]
    if big:
        raise BadJob(f"laser_p3: bigger than the P3's {BED[0]:g} x {BED[1]:g} mm with the kerf, so it can't be cut in one piece: " + "; ".join(big[:20]) + (f"; and {len(big) - 20} more" if len(big) > 20 else ""))
    if len({f["name"] for f in flat}) != len(flat):
        raise BadJob("laser_p3: two parts end up with the same name")
    left, sheets, by, nests = flat, [], {f["name"]: f for f in flat}, []
    unplaced = []
    while left:
        if len(sheets) >= int(sheet.get("max_sheets", 50)):
            unplaced = [f["name"] for f in left]
            break
        placed, un, how = nest([{"name": f["name"], "poly": f["path"], "grain": f["grain"]} for f in left], sheet, kerf, gap, holes=job.get("nest_in_holes", True))
        if not placed:
            unplaced = un
            break
        sh = []
        for q in placed:
            f = by[q["name"]]
            r = affinity.rotate(f["path"], q["angle_deg"], origin=(0, 0)).bounds
            mv = [(q["angle_deg"], q["geom"].bounds[0] - r[0], q["geom"].bounds[1] - r[1])]
            sh.append((f, mv))
        nests.append({**how, "free_strip_mm2": round(offcut(placed, W, H, float(sheet.get("margin_mm", 5.0))))})
        sheets.append([_place(f, mv) for f, mv in sh])
        left = [f for f in left if f["name"] in un]
    os.makedirs(out, exist_ok=True)
    outputs, per, plans, sizes, lead_info = {}, {}, [], [], {"leads_wanted": 0, "leads_without_room": 0}
    for n, parts in enumerate(sheets, 1):
        items, li = _plan(parts, kerf, lead, W, H, lim["min_skeleton_mm"])
        lead_info = {k: lead_info[k] + v for k, v in li.items()}
        plans.append(items)
        b = np.vstack([flatten(i["verts"], i["closed"], 0.01) for i in items])
        sizes.append(tuple(np.ptp(b, axis=0)))
        fs = {"svg": write_svg(items, W, H, os.path.join(out, f"sheet_{n}.svg")), "dxf": write_dxf(items, W, H, os.path.join(out, f"sheet_{n}.dxf"))}
        outputs.update({f"{e}_{n}": p for e, p in fs.items()})
        outputs[f"png_{n}"] = _preview(items, parts, W, H, kerf, os.path.join(out, f"sheet_{n}.png"))
        want = expected(parts, W, H, kerf, lead, lim)
        for e, p in fs.items():
            try:
                r = replay(read_svg(p) if e == "svg" else read_dxf(p), want)
            except (ValueError, KeyError, IndexError, ET.ParseError) as x:
                r = {"readable": {"pass": False, "why": str(x)}}
            for c, v in r.items():
                per.setdefault(c, {})[f"sheet_{n}.{e}"] = v
        log(f"laser_p3: sheet {n}: {len(parts)} parts, {len(items)} paths")
    checks = {c: {"pass": all(x["pass"] for x in v.values()), "files": v} for c, v in per.items()}
    bad = [p["name"] for s in sheets for p in s if p["angle"] not in _angles(p["grain"], sheet.get("grain"))]
    checks["all_parts_placed"] = {"pass": not unplaced and bool(sheets), "unplaced": unplaced}
    checks["grain_respected"] = {"pass": not bad, "parts": bad}
    if pitch:
        loose = [p["name"] for s in sheets for p in s if min(p["path"].bounds[2] - p["path"].bounds[0], p["path"].bounds[3] - p["path"].bounds[1]) < 2 * pitch and not p["tabs"]]
        checks["small_parts_held"] = {"pass": not loose, "parts": loose, "slat_pitch_mm": pitch, "means": "a part with a side under two slat pitches may rest on one slat or none, and has no tabs"}
    if any("do_not_cut" in n for n in imports) or job.get("test_only"):
        checks["released_for_cutting"] = {"pass": False, "why": "the job is marked test_only" + "".join(f"; {n['file']} sits next to {n['do_not_cut']}" for n in imports if "do_not_cut" in n)}
    settings = {k: dict(v) for k, v in job.get("settings", {}).items()}
    mat = str(job.get("material", "")).lower()
    for (m, th), v in SETTINGS.items():
        if "cut" not in settings and m in mat.split() and abs(th - t) < 0.15:
            settings["cut"] = dict(v)
    tm = _time(plans, settings)
    failed = [c for c, v in checks.items() if not v["pass"]]
    outputs["cut_sheet"] = _cut_sheet(os.path.join(out, "cut_sheet.md"), {**job, "thickness_mm": t}, plans, sizes, kerf, assumed, settings, tm, W, H, failed, imports, pitch, sheets)
    used = sum(p["poly"].area for s in sheets for p in s) / (W * H * max(1, len(sheets)))
    small = round(min((min(p["poly"].bounds[2] - p["poly"].bounds[0], p["poly"].bounds[3] - p["poly"].bounds[1]) for s in sheets for p in s), default=0.0), 2)
    metrics = {"sheets": len(sheets), "parts": sum(map(len, sheets)), "kerf_mm": kerf, "kerf_assumed": assumed, "utilisation": round(used, 4), "parts_in_hole_scrap": sum(any(_ringpoly(h).contains(q["path"]) for p in s if p is not q for h in p["path"].interiors) for s in sheets for q in s), "nest": nests, "imports": imports,
               "smallest_part_side_mm": small, "slat_pitch_mm": pitch, "parts_with_tabs": sum(bool(p["tabs"]) for s in sheets for p in s), "time": tm, **lead_info,
               "worst_outside_dimension_error_mm": max((x.get("worst_outside_dimension_error_mm", 0.0) for x in per.get("size", {}).values()), default=None), "limits": lim}
    rep = {"note": NOTE, "checks": checks, "metrics": metrics, "settings": settings or "none given and none sourced: test first",
           "placed": [[{"name": p["name"], "angle_deg": p["angle"], "bounds_mm": [round(v, 3) for v in p["poly"].bounds]} for p in s] for s in sheets]}
    outputs["report"] = os.path.join(out, "laser_p3.json")
    json.dump(rep, open(outputs["report"], "w"), indent=1, default=float)
    return {"outputs": outputs, "checks": checks, "metrics": metrics, **({} if KNOWN_WORDS.search(mat) else {"not_checked": [{"check": "material", "why": f"{job.get('material') or 'no material given'}: not a material this verb knows, so nothing says it is safe to cut"}]})}


def _auto_tabs(p, kerf, want):
    """the wanted tabs, or fewer when the outline has no room; None when not even one fits (the slat check then fails)"""
    arcs = [(x, y, r + d) for x, y, r in p["arcs"] for d in (kerf / 2, -kerf / 2) if r + d > 0]
    v = _ring(p["path"].exterior.coords, arcs)
    for n in range(int(want["count"]), 0, -1):
        try:
            _tab_runs(v, n, float(want["width_mm"]), kerf)
            return {"count": n, "width_mm": float(want["width_mm"])}
        except BadJob:
            continue
    return None


def _place(f, moves):
    from shapely import affinity
    p = {**f, "angle": sum(m[0] for m in moves) % 360}
    for a, dx, dy in moves:
        mv = _move(a, dx, dy)
        for key in ("poly", "path"):
            p[key] = affinity.translate(affinity.rotate(p[key], a, origin=(0, 0)), dx, dy)
        p["arcs"] = [(*mv([(x, y)])[0], r) for x, y, r in p["arcs"]]
        p["score"] = [(mv(v), c) for v, c in p["score"]]
        p["engrave"] = [mv(v) for v in p["engrave"]]
    return p


def expected(parts, W, H, kerf, lead, lim):
    """what `replay` compares with: finished shapes in sheet coordinates, from the job and the nest"""
    from shapely.geometry import LineString
    curves = sum(len({(round(x, 6), round(y, 6), round(r, 6)) for x, y, r in p["arcs"]}) for p in parts)
    return {"parts": [{"name": p["name"], "poly": p["poly"], "tabs": p.get("tabs")} for p in parts], "score": [LineString(flatten(v, c)) for p in parts for v, c in p["score"]], "engrave": [LineString(flatten(v, True)) for p in parts for v in p["engrave"]],
            "sheet": (W, H), "kerf": kerf, "lead": lead, "edge_tol": lim["edge_tol_mm"], "min_web": lim["min_web_mm"], "min_skeleton": lim["min_skeleton_mm"], "curves": curves}
