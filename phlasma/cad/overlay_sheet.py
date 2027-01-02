"""The finished part laid over its own drawing: which drawn lines have no edge on the part, which edges of the part are not drawn, and which lie beside their line.

job: {"step": "part.step", "image": "sheet.png", "views": {"front": {...}, "A-A": {...}}}, "page"/"dpi" as in read_sheet. Each view:
  box        [x0, y0, x1, y1] px: the view on the sheet, no more than needed. Title, notes and neighbouring views outside it
  direction  [x, y, z] the way you look, from your eye into the part: [0, 0, -1] looks down on the top. A view from the right of the part looks along [-1, 0, 0]
  up         [x, y, z] what points up on the sheet
  scale      px per mm (read_sheet gives it as px_per_unit), and "anchor": [[x, y, z], [px, py]], one point of the part and where it is on the sheet (good to about 6 px).
             Or "anchors": two such pairs and no scale. Or the scale alone: the view is then searched for inside its box, which needs most of it to be right
  cut        [x, y, z] optional: a section. Everything between you and the plane through this point, square to the direction, is taken away
  within     [x, y, r] px, optional: only inside this circle (a detail view)
"sheet": "found.json" optional: read_sheet's report. Then every printed length, angle and radius of it is also measured on the part, between the edges that stand where its arrows stand: `readings`.
"limit_mm": {"front": 4} or one number: how much unexplained length a view may have. Without it: 1.5 % of the length of the part's edges in that view, at least 3 mm.

What is compared. The part is projected with hidden edges found by the kernel, the placing is fitted to the ink (shift, and scale within 1 %), and the same lines are drawn on an empty page, so that two
lines that melt into one on the sheet melt in the comparison too. Then
  not_drawn   edges of the part with no ink within 3 px
  beside      edges whose line stands off by more than 0.8 px over their length: `off_mm` says which way and how far. This is how a rib 1 mm too narrow shows
  no_edge     drawn lines and arcs inside or joined to the view that no edge of the part explains, after dimensions, extension lines, hatching (in sections), dashed lines and text are taken out
Dimension ink is known by the arrows read_sheet found or was told of ("sheet"): the line between two arrows, the line an arrow stands on and that ends a little past it, a leader that ends at its arrow. Chain and dashed
lines are known by their gaps, and the pen of the outline is measured on each view (`line_mm`).
A row with "open" proves nothing, and says why: less than a line's width off, a smooth edge, a number standing over it, a stroke that may be an extension line or an edge, a stroke thinner than
1/1.41 of this view's outlines (thin lines are half as wide as outlines in ISO 128, and a step is drawn as an outline). The others add up to `plain_mm`.
In a shaded picture the tone under the lines is taken away first. A picture is often no true isometric: solve direction and up from three or four places you can name on it, then check that nothing is left over.
A part with more than 150 free-form faces (a cut thread) is broken into flat pieces a tenth of a pixel fine before its hidden lines are found.
Each row has a place in mm (the coordinate along the view direction is null), a place in px, and a length. `compare.png` shows them: part green, not_drawn and beside red, no_edge blue.
The report is what part_check wants as "overlay": it holds the STEP's sha256, every view's placing, and which faces of the part this drawing vouches for (sheet_evidence.py).
What this does not say: nothing about hidden (dashed) lines, sizes smaller than about half a pixel, or depth along the view. A view the sheet has and the job does not is not looked at."""
import json
import math
import os

import numpy as np

from phlasma.core.jobs import BadJob
from ._occ import occ

VIEW = {"box", "direction", "up", "scale", "anchor", "anchors", "cut", "within", "limit_mm"}
KEYS = {"step", "image", "page", "dpi", "views", "limit_mm", "name", "note", "sheet"}
MANY = 150          # free-form faces: from here on hidden lines are found on flat pieces
REACH, OFF, RUN = 3.0, 0.8, 6.0          # px: how far a line may be to count as the edge's own, how far beside is beside, the shortest run worth naming


# ------------------------------------------------------------------------------------------------ the part, projected
def frame(d, up, what=""):
    d, up = np.array(d, float), np.array(up, float)
    if d.shape != (3,) or up.shape != (3,) or not np.linalg.norm(d) > 0 or np.linalg.norm(np.cross(d, up)) < 1e-6:
        raise BadJob(f"view {what}: direction and up are vectors of three numbers, not parallel")
    d = d / np.linalg.norm(d)
    x = np.cross(d, up)
    x /= np.linalg.norm(x)
    return d, x, np.cross(x, d)


def chain(segs):
    """pieces [(p, q)] that share an end, and no third piece with it, strung together: [n x 2]"""
    key = lambda p: (round(p[0], 4), round(p[1], 4))
    at = {}
    for i, s in enumerate(segs):
        for p in s:
            at.setdefault(key(p), []).append(i)
    used, out = set(), []
    for i, s in enumerate(segs):
        if i in used:
            continue
        used.add(i)
        q = [s[0], s[1]]
        for _ in (0, 1):
            while True:
                n = [j for j in at[key(q[-1])] if j not in used]
                if len(n) != 1 or len(at[key(q[-1])]) > 2:
                    break
                a, b = segs[n[0]]
                e, c = (b, q[-1] - q[-2]) if key(a) == key(q[-1]) else (a, q[-1] - q[-2])
                w = e - q[-1]
                if c @ w < 0.8 * np.hypot(*c) * np.hypot(*w):           # a corner ends the line
                    break
                used.add(n[0])
                q.append(e)
            q.reverse()
        out.append(np.array(q))
    return out


def faceted(shape, d, x, k):
    """`project` for a part with many free-form faces, a cut thread above all: the kernel's exact hidden-line removal compares every edge with every face and takes a quarter of an hour where it looks along
    a helix. Here the faces are first broken into flat pieces that lie within a tenth of a pixel, and the lines of those are sorted into visible and hidden in seconds"""
    A, T, gp = occ("HLRBRep"), occ("HLRAlgo"), occ("gp")
    from build123d import Shape
    occ("BRepTools").BRepTools.Clean_s(shape)
    occ("BRepMesh").BRepMesh_IncrementalMesh(shape, 0.1 / k, False, 0.1, False).Perform()
    a = A.HLRBRep_PolyAlgo()
    a.Load(shape)
    a.Projector(T.HLRAlgo_Projector(gp.gp_Ax2(gp.gp_Pnt(0, 0, 0), gp.gp_Dir(*map(float, -d)), gp.gp_Dir(*map(float, x)))))
    a.Update()
    h = A.HLRBRep_PolyHLRToShape()
    h.Update(a)
    Ex, tool = occ("TopExp").TopExp, occ("BRep").BRep_Tool

    def lines(*comps):
        segs = []
        for c in comps:
            for e in Shape(c).edges() if c is not None and not c.IsNull() else []:
                p, q = (np.array([v.X(), v.Y()]) for v in (tool.Pnt_s(f(e.wrapped, False)) for f in (Ex.FirstVertex_s, Ex.LastVertex_s)))
                if np.hypot(*(q - p)) > 1e-6:
                    segs.append((p, q))
        out = []
        for q in chain(segs):
            s = np.r_[0, np.cumsum(np.hypot(*np.diff(q, axis=0).T))]
            if s[-1] * k >= 0.5:
                t = np.linspace(0, s[-1], max(2, int(s[-1] * k * 2) + 1))
                out.append(np.c_[np.interp(t, s, q[:, 0]), np.interp(t, s, q[:, 1])])
        return out
    out = {"sharp": lines(h.VCompound(), h.OutLineVCompound()), "smooth": lines(h.Rg1LineVCompound(), h.RgNLineVCompound()), "hidden": lines(h.HCompound(), h.OutLineHCompound())}
    occ("BRepTools").BRepTools.Clean_s(shape)
    return out


def project(shape, d, x, k):
    """{"sharp" | "smooth" | "hidden": [n x 2 arrays, mm on the sheet plane]}, points no further apart than about half a pixel"""
    A, T, gp, BA = occ("HLRBRep"), occ("HLRAlgo"), occ("gp"), occ("BRepAdaptor")
    from build123d import Shape
    G = occ("GeomAbs").GeomAbs_SurfaceType
    plain = {G.GeomAbs_Plane, G.GeomAbs_Cylinder, G.GeomAbs_Cone, G.GeomAbs_Sphere, G.GeomAbs_Torus}
    if sum(BA.BRepAdaptor_Surface(f.wrapped).GetType() not in plain for f in Shape(shape).faces()) > MANY:
        return faceted(shape, d, x, k)
    a = A.HLRBRep_Algo()
    a.Add(shape)
    a.Projector(T.HLRAlgo_Projector(gp.gp_Ax2(gp.gp_Pnt(0, 0, 0), gp.gp_Dir(*map(float, -d)), gp.gp_Dir(*map(float, x)))))
    a.Update()
    a.Hide()
    h = A.HLRBRep_HLRToShape(a)

    def lines(*comps):
        out = []
        for c in comps:
            if c is None or c.IsNull():
                continue
            B = occ("BRepLib").BRepLib
            for e in Shape(c).edges():
                try:
                    B.BuildCurve3d_s(e.wrapped)
                except Exception:                            # a curve of no length: the kernel refuses it, and there is nothing to see
                    continue
                g = BA.BRepAdaptor_Curve(e.wrapped)
                s, t = g.FirstParameter(), g.LastParameter()
                q = np.array([[p.X(), p.Y()] for p in (g.Value(s + (t - s) * i / 32) for i in range(33))])
                L = np.hypot(*np.diff(q, axis=0).T).sum()
                n = max(2, int(L * k * 2) + 1)
                if L * k < 0.5:
                    continue
                out.append(np.array([[p.X(), p.Y()] for p in (g.Value(s + (t - s) * i / (n - 1)) for i in range(n))]))
        return out
    try:
        out = {"sharp": lines(h.VCompound(), h.OutLineVCompound()), "smooth": lines(h.Rg1LineVCompound(), h.RgNLineVCompound())}
    except Exception as e:
        raise BadJob(f"the kernel could not project the part along {d.round(3).tolist()}: {str(e)[:80]}")
    try:
        out["hidden"] = lines(h.HCompound(), h.OutLineHCompound())
    except Exception:                                        # a degenerate hidden curve: only used to recognise dashed lines, so the view goes on without
        out["hidden"] = []
    return out


def halve(shape, at, d):
    """what is left behind the plane through `at`, square to d"""
    from build123d import Box, Plane, Pos, Compound
    bb = shape.bounding_box()
    R = 2 * (bb.diagonal + max(abs(v) for v in (*bb.min, *bb.max)) + float(np.abs(at).max()))
    tool = Plane(origin=tuple(at), z_dir=tuple(-d)) * (Pos(0, 0, R / 2) * Box(R, R, R))
    left = shape - tool
    left = Compound(children=list(left)) if isinstance(left, list) else left
    if left is None or left.volume <= 0 or left.volume > 0.999999 * shape.volume:
        raise BadJob(f"the cut at {list(at)} takes away {'everything' if left is None or left.volume <= 0 else 'nothing'}")
    return left


# ------------------------------------------------------------------------------------------------ the ink beside an edge
W = np.arange(-REACH - 1.5, REACH + 1.51, 0.25)


def normals(q):
    t = np.gradient(q, axis=0)
    t /= np.maximum(np.hypot(*t.T), 1e-12)[:, None]
    return np.c_[-t[:, 1], t[:, 0]]


def ridge(ink, q, n, reach=REACH, near=None, order=3):
    """for each point of an edge: how far along n the nearest line of ink stands (px), NaN when there is none within reach. `near`: look for the one nearest to this offset instead of 0"""
    from scipy.ndimage import map_coordinates
    w = W if reach <= REACH else np.arange(-reach - 1.5, reach + 1.51, 0.25)
    v = map_coordinates(ink, [q[:, 1:2] + w * n[:, 1:2], q[:, 0:1] + w * n[:, 0:1]], order=order, mode="constant", prefilter=False)
    top = (v[:, 1:-1] >= v[:, :-2]) & (v[:, 1:-1] > v[:, 2:]) & (v[:, 1:-1] > np.maximum(0.02, 0.3 * v.max(1))[:, None])
    c = w[1:-1]
    a, b, e = v[:, :-2], v[:, 1:-1], v[:, 2:]
    with np.errstate(divide="ignore", invalid="ignore"):
        c = c + np.where(top, 0.25 * 0.5 * (a - e) / (a - 2 * b + e), 0)          # the top of the parabola through three samples
    far = np.where(top & (np.abs(c) <= reach), np.abs(c - (0 if near is None else near[:, None])), np.inf)
    i = far.argmin(1)
    return np.where(np.isfinite(far.min(1)), c[np.arange(len(q)), i], np.nan)


def softened(ink):
    """ink as the smooth surface `ridge` reads: a stroke two pixels wide has a flat top, and only softened can its middle be found"""
    from scipy.ndimage import gaussian_filter, spline_filter
    return spline_filter(gaussian_filter(ink, 0.7), order=3)


def untoned(ink):
    """a shaded picture with its tones taken away: what is wider than any line (11 px) is tone, and the ink of a line is what is darker than the tone round it"""
    from scipy.ndimage import grey_opening, uniform_filter
    tone = grey_opening(ink, (11, 11))
    if (tone > 0.05).mean() < 0.15:          # arrowheads and filled marks, no shading
        return ink
    a = np.clip(ink - uniform_filter(tone, 5), 0, 1)
    return np.where(a > 0.06, a, 0.0)          # a step from one tone to the next is no line


def fit(ink, E, o, k):
    """(origin px, px per mm): o + k (u, -v) laid on the ink, by the offsets across every edge, each weighted down the further it is off. Lines a few pixels apart make false resting places, so it starts
    from nine places round the given one and keeps the best"""
    P = np.concatenate(E)
    N = np.concatenate([normals(np.c_[q[:, 0], -q[:, 1]]) for q in E])
    P = np.c_[P[:, 0], -P[:, 1]]
    k0, m = k, P.mean(0)
    size = np.ptp(P, 0).max()
    thin = lambda n: np.linspace(0, len(P) - 1, min(len(P), n)).astype(int)
    cost = lambda o, k, i: float(np.minimum(np.nan_to_num(np.abs(ridge(ink, o + k * P[i], N[i])), nan=REACH), REACH).mean())

    def go(o, k, i, reach, n, order=3):
        for _ in range(n):
            f = ridge(ink, o + k * P[i], N[i], reach, order=order)
            ok = np.isfinite(f)
            if ok.sum() < 20:
                break
            g, p = N[i][ok], P[i][ok] - m
            s = max(0.6, 1.5 * np.median(np.abs(f[ok])))
            w = 1 / (1 + (f[ok] / s) ** 2) ** 2
            J = np.c_[g, (g * p).sum(1)]
            x = np.linalg.solve(J.T @ (w[:, None] * J) + np.diag([1e-3, 1e-3, 1e-3 * max(1.0, size) ** 2]), J.T @ (w * f[ok]))
            dk = float(np.clip(k + x[2], 0.99 * k0, 1.01 * k0) - k)
            o, k = o + x[:2] - dk * m, k + dk
            if np.hypot(*x[:2]) < 0.01 and abs(dk) * size < 0.02:
                break
        return o, k
    few, many = thin(700), thin(4000)
    tries = []
    for dx in (0, -3, 3):
        for dy in (0, -3, 3):
            q = go(*go(o + np.array([dx, dy], float), k, few, 6.0, 5, 1), few, 3.0, 5, 1)          # a straight line between pixels will do to choose by
            tries.append((round(cost(*q, few) + 10 * abs(q[1] / k0 - 1), 4), len(tries), q))          # between equals, the one that keeps the stated scale
            if len(tries) == 1 and tries[0][0] < 0.3:            # a third of a pixel off on average, lines without any ink counted as three: no other place is better by more than that
                return go(*q, many, 3.0, 8)
    return go(*min(tries)[2], many, 3.0, 8)


def locate(ink, E, k, box):
    """where the view lies in its box, by sliding its edges over the ink: a coarse place in px, or None"""
    from scipy.ndimage import distance_transform_edt
    from scipy.signal import fftconvolve
    x0, y0, x1, y1 = box
    a = ink[y0:y1, x0:x1]
    from .sheet_trace import drawn
    S = np.exp(-distance_transform_edt(~drawn(a)) / 1.5)[::2, ::2]
    P = np.concatenate(E) * k * [1, -1] / 2
    lo = P.min(0)
    q = np.round(P - lo).astype(int)
    M = np.zeros(q.max(0)[::-1] + 1)
    M[q[:, 1], q[:, 0]] = 1
    C = fftconvolve(S, M[::-1, ::-1], mode="full") / M.sum()
    i, j = np.unravel_index(C.argmax(), C.shape)
    return np.array([x0 + 2 * (j - M.shape[1] + 1 - lo[0]), y0 + 2 * (i - M.shape[0] + 1 - lo[1])])


def draw(lines, size, width, level=None):
    """the same strokes on an empty page"""
    from PIL import Image, ImageDraw
    im = Image.new("L", (size[0] * 4, size[1] * 4), 0)
    d = ImageDraw.Draw(im)
    w = max(1, round(4 * width))
    for i, q in enumerate(lines):
        d.line([(float(4 * (p[0] + 0.5) - 0.5), float(4 * (p[1] + 0.5) - 0.5)) for p in q], fill=255 if level is None else int(255 * level[i]), width=w)
    return np.asarray(im.resize(size, Image.BOX), float) / 255


# ------------------------------------------------------------------------------------------------ what a run of points is, in words and numbers
def runs(bad, gap=3):
    """[(first, last)] of the stretches where bad is true, small gaps closed"""
    i = np.nonzero(bad)[0]
    if not len(i):
        return []
    c = np.nonzero(np.diff(i) > gap + 1)[0]
    return list(zip(i[np.r_[0, c + 1]], i[np.r_[c, len(i) - 1]]))


def clusters(items, reach):
    """items with "q" (points, px) that come within reach of one another, together"""
    from scipy.spatial import cKDTree
    n = len(items)
    up = list(range(n))

    def root(i):
        while up[i] != i:
            i = up[i]
        return i
    trees = [cKDTree(t["q"]) for t in items]
    for i in range(n):
        for j in range(i):
            if root(i) != root(j) and trees[i].query(trees[j].data, distance_upper_bound=reach)[0].min() < np.inf:
                up[root(i)] = root(j)
    out = {}
    for i in range(n):
        out.setdefault(root(i), []).append(items[i])
    return list(out.values())


# ------------------------------------------------------------------------------------------------ drawn strokes that are not the part
def dips(c):
    """does the ink along a stroke come and go evenly? Short dashes blur into a line that never quite stops: their number, or 0"""
    if len(c) < 40:
        return 0
    from scipy.ndimage import maximum_filter1d, minimum_filter1d
    low = np.nonzero((c == minimum_filter1d(c, 5)) & (c < 0.75 * maximum_filter1d(c, 15)))[0]
    low = low[np.r_[True, np.diff(low) > 2]] if len(low) else low
    g = np.diff(low)
    return len(low) if len(low) >= 6 and np.median(g) < 25 and np.ptp(low) > 0.6 * len(c) and np.median(np.abs(g - np.median(g))) <= 0.3 * np.median(g) else 0


def pen(ink, q, n):
    """px: how wide the line along q is drawn, at half its height, and the ink across it"""
    from scipy.ndimage import map_coordinates
    w = np.arange(-5, 5.01, 0.25)
    v = map_coordinates(ink, [q[:, 1:2] + w * n[:, 1:2], q[:, 0:1] + w * n[:, 0:1]], order=1, mode="constant")
    m = np.median(v, 0)
    i = 16 + int(m[16:25].argmax())
    on, a, b = m > 0.5 * m[i], i, i
    while a > 0 and on[a - 1]:
        a -= 1
    while b < len(w) - 1 and on[b + 1]:
        b += 1
    return 0.25 * (b - a + 1), 0.25 * float(m[a:b + 1].sum())


def meets(ink, p, out):
    """does ink lead sideways from the end p of a stroke that runs in the direction out, more than 40 degrees off the stroke itself both ways? The tracer misses short pieces, and the end of a line that runs into one is not loose"""
    from scipy.ndimage import map_coordinates
    if not np.hypot(*out) > 0:
        return False
    a = math.atan2(*out[::-1]) + np.radians(np.r_[np.arange(40, 141, 8), np.arange(220, 321, 8)])
    v = [map_coordinates(ink, [p[1] + r * np.sin(a), p[0] + r * np.cos(a)], order=1, mode="constant") for r in (2.0, 3.5, 5.0, 6.5)]
    top = float(map_coordinates(ink, [[p[1] - out[1] / 2], [p[0] - out[0] / 2]], order=1)[0])
    return bool((np.min([np.maximum(np.maximum(x, np.roll(x, 1)), np.roll(x, -1)) for x in v], 0)[1:-1] > 0.4 * max(top, 0.1)).any())


def strokes(ink, move):
    """every traced line and arc of a view with its points, and what is annotation about it"""
    from . import sheet_trace as T
    t = T.trace(ink)
    at = move                       # the traced piece may begin outside the view: its places are brought to the view's
    out = []
    for i, f in enumerate(t["lines"]):
        L = np.hypot(*(f["b"] - f["a"]))
        q = f["a"] + np.linspace(0, 1, max(2, int(L) + 1))[:, None] * (f["b"] - f["a"])
        out.append({"kind": "line", "key": ("line", i), "q": q, "L": L, "u": f["u"]})
    for i, f in enumerate(t["arcs"]):
        L = math.radians(f["sweep"]) * f["r"]
        a = np.radians(f["a0"]) + np.linspace(0, 1, max(2, int(L) + 1)) * math.radians(f["sweep"])
        out.append({"kind": "arc", "key": ("arc", i), "q": f["c"] + f["r"] * np.c_[np.cos(a), np.sin(a)], "L": L, "c": f["c"], "r": f["r"], "sweep": f["sweep"]})
    from scipy.ndimage import map_coordinates, maximum_filter1d
    for h in t["heads"]:
        h["tip"] = h["tip"] + at
    for s in out:
        n = normals(s["q"])
        w = np.arange(-2.5, 2.51, 0.5)
        v = map_coordinates(ink, [s["q"][:, 1:2] + w * n[:, 1:2], s["q"][:, 0:1] + w * n[:, 0:1]], order=1, mode="constant")
        s["peak"] = v.max(1)
        s["weight"] = float(np.median(v.max(1)))
        s["own"] = v[:, 3:-3].max(1) > 0.35 * max(1e-6, s["weight"])          # ink on the stroke itself: an arc fitted across two lines close together has none
        s["dips"] = dips(v[:, 2:-2].sum(1))          # summed across: a thin slanting line has dark and light pixels along it, and the same ink everywhere
        on = v[:, 2:-2].max(1) > 0.35 * max(1e-6, np.percentile(v.max(1), 80))
        s["solid"] = float(on.mean())
        s["gaps"] = len([1 for a, b in runs(~on, 0) if b - a >= 1])
        head = lambda p: any(np.hypot(*(h["tip"] - at - p)) < 1.3 * h["len"] for h in t["heads"])          # the barbs of an arrowhead lead away too
        s["go_on"] = [s["kind"] == "line" and s["L"] > 20 and not head(s["q"][e]) and meets(ink, s["q"][e], s["q"][e] - s["q"][i]) for e, i in ((0, min(6, len(s["q"]) - 1)), (-1, -min(7, len(s["q"]))))]
        s["q"] = s["q"] + at
    return out, t


def arrows(sheet, box):
    """[(tip, the other tip or None, middle of an angle or None)] of every dimension and leader read_sheet found or was told of, in px of the view's box"""
    out, o = [], np.array(box[:2], float)
    p = lambda q: np.array(q, float) - o
    for r in (sheet or {}).get("readings", {}).values():
        if "a" in r:
            m = p(r["vertex"]) if "vertex" in r else None
            out += [(p(r["a"]), p(r["b"]), m), (p(r["b"]), p(r["a"]), m)]
        elif "at" in r:
            out.append((p(r["at"]), None, None))
    for r in (sheet or {}).get("spans", {}).values():
        if r["kind"] == "length":
            out += [(p(r["from"]), p(r["to"]), None), (p(r["to"]), p(r["from"]), None)]
    return out + [(p(r["tip"]), None, None) for r in (sheet or {}).get("leaders", {}).values()] + [(p(q[:2]), None, None) for e in ((sheet or {}).get("edges") or {}).values() for q in e.get("tips", [])]


def told_by_arrows(S, A, explained, why, joined):
    """what the arrows of the sheet say about the strokes that carry no edge of the part: {key: why} where it is certain, {key: why} where the stroke could be either"""
    sure, maybe = {}, {}
    if not A:
        return sure, maybe
    T = np.array([a[0] for a in A])
    for s in S:
        k = s["key"]
        if k in why or s["kind"] != "line" or explained[k] > 0.93 or s["L"] < 5:
            continue
        a, b, u = s["q"][0], s["q"][-1], s["u"]
        n = np.array([-u[1], u[0]])
        for i in np.nonzero((np.abs((T - a) @ n) < 2.5) & ((T - a) @ u > -40) & ((T - b) @ u < 40))[0]:
            tip, far, mid = A[i]
            way = None if far is None else (far - tip) / max(1e-9, np.hypot(*(far - tip)))
            along = way is not None and mid is None and abs(way @ u) > 0.996 or way is None
            d = [np.hypot(*(e - tip)) for e in (a, b)]
            if along:                                            # on the line of the two arrows, or a leader that ends at its arrow
                if way is None and min(d) > 6:
                    continue
                (sure if explained[k] < 0.5 else maybe)[k] = "dimension or leader"
            elif min(d) < 40:                                    # a line an arrow stands on, and that runs on a little past it
                e = (a, b)[int(np.argmin(d))]
                open_end = not joined(e, k)
                if open_end and explained[k] < 0.5:
                    sure[k] = "extension line"
                else:
                    maybe.setdefault(k, "an arrow stands on it: an extension line, or an edge")
            elif -2 < (tip - a) @ u < s["L"] + 2:
                maybe.setdefault(k, "an arrow stands on it: an extension line, or an edge")
    return sure, {k: w for k, w in maybe.items() if k not in sure}


def annotation(S, t, explained, cut, place):
    """{key: why} for the strokes that belong to dimensions, hatching, dashed lines or text. `explained`: share of each stroke lying on an edge of the part"""
    why = {}
    byk = {s["key"]: s for s in S}
    paired = {i for p in t["spans"] for i in p["heads"]}
    touched = {}
    for i, h in enumerate(t["heads"]):
        s = byk.get(h["on"])
        # a lone head counts when its stroke runs on behind it, as a leader's does
        if s is not None and explained[h["on"]] < 0.5 and (i in paired or h.get("touches") is not None):
            why[h["on"]] = "dimension or leader"
        if h.get("touches") is not None and (i in paired or explained.get(h["on"], 1) < 0.5):
            touched.setdefault(h["touches"], []).append(h["tip"])
    for s in S:                     # an arc that stops at an arrow pointing along it is the line of an angle
        if s["kind"] == "arc" and s["key"] not in why and explained[s["key"]] < 0.5:
            for p, q in ((s["q"][0], s["q"][min(6, len(s["q"]) - 1)]), (s["q"][-1], s["q"][-min(7, len(s["q"]))])):
                g = (p - q) / max(1e-9, np.hypot(*(p - q)))
                if any(np.hypot(*(h["tip"] - p)) < 1.3 * h["len"] and h["dir"] @ g > 0.9 for h in t["heads"]):
                    why[s["key"]] = "dimension or leader"
    ends = {s["key"]: (s["q"][0], s["q"][-1]) for s in S}

    def joined(p, me, skip=()):
        """does a drawn stroke other than `me` pass within 3 px of p"""
        return any(o["key"] != me and o["key"] not in skip and np.hypot(*(o["q"] - p).T).min() < 3.0 for o in S if o["L"] > 5)
    for k, tips in touched.items():
        s = byk.get(k)
        if s is None or k in why or explained[k] >= 0.5:
            continue
        # an extension line ends in the open just past the arrow; an outline does not
        for e in ends[k]:
            if min(np.hypot(*(e - p)) for p in tips) < 22 and not joined(e, k, [o for o in why]):
                why[k] = "extension line"
    for s in S:
        if s["key"] not in why and s["kind"] == "line" and s["L"] > 20 and s["gaps"] >= 2 and s["solid"] < 0.93 or s["kind"] == "arc" and s["gaps"] >= 4 and s["solid"] < 0.95 or s["key"] not in why and s["dips"]:
            why.setdefault(s["key"], "dashed or chain line")
    L = [s for s in S if s["kind"] == "line" and s["key"] not in why and explained[s["key"]] < 0.5]
    for s in L:                     # three or more pieces end to end on one straight line, with even gaps: the long strokes of a centre line
        n = np.array([-s["u"][1], s["u"][0]])
        row = sorted((sorted(((o["q"][0] - s["q"][0]) @ s["u"], (o["q"][-1] - s["q"][0]) @ s["u"])), o["key"]) for o in L if np.abs((o["q"][[0, -1]] - s["q"][0]) @ n).max() < 1.2)
        g = [b[0][0] - a[0][1] for a, b in zip(row, row[1:])]
        if len(row) >= 3 and min(g) > 2 and np.median(g) < 30 and np.median(np.abs(np.array(g) - np.median(g))) < 0.3 * np.median(g):
            for _, key in row:
                why.setdefault(key, "dashed or chain line")
    if cut:
        L = [s for s in S if s["kind"] == "line" and s["key"] not in why and explained[s["key"]] < 0.5]
        ang = np.array([math.degrees(math.atan2(s["u"][1], s["u"][0])) % 180 for s in L])
        for a in np.unique(np.round(ang)) if len(L) else []:
            G = [s for s, b in zip(L, ang) if abs((b - a + 90) % 180 - 90) < 1.6]
            if len(G) < 4 or min(a % 90, 90 - a % 90) < 8:
                continue
            n = np.array([-math.sin(math.radians(a)), math.cos(math.radians(a))])
            d = np.sort([s["q"].mean(0) @ n for s in G])
            g = np.diff(d)
            g = g[g > 1.5]
            if len(g) >= 3 and np.median(np.abs(g - np.median(g))) < 0.25 * np.median(g):
                for s in G:
                    why[s["key"]] = "hatching"
    return why, joined


def lettering(ink):
    """where printed numbers stand: rows, level or upright, of three or more separate marks of one height, close together, at least two of them slimmer than high. A row of holes is none: a circle is as
    wide as high. True also for a diameter sign or letter beside such a row"""
    from scipy import ndimage as nd
    from .sheet_trace import drawn
    lab, n = nd.label(drawn(ink), np.ones((3, 3)))
    out = np.zeros(ink.shape, bool)
    for turn in (0, 1):
        B = []
        for q in nd.find_objects(lab):
            (a, b), (c, d) = ((q[i].start, q[i].stop) for i in ((1, 0) if turn else (0, 1)))
            if 9 <= b - a <= 60 and d - c <= 1.6 * (b - a):
                B.append((c, d, a, b))
        B.sort()
        up = list(range(len(B)))

        def root(i):
            while up[i] != i:
                i = up[i]
            return i
        for i, p in enumerate(B):
            for j in range(i + 1, len(B)):
                q, h = B[j], p[3] - p[2]
                if q[0] - p[1] > 1.1 * h:
                    if q[0] - p[0] > 4 * h:
                        break
                    continue
                if 0.62 < (q[3] - q[2]) / h < 1.6 and abs(q[3] + q[2] - p[3] - p[2]) < 0.35 * h and q[0] - p[1] > -0.2 * h:
                    up[root(j)] = root(i)
        G = {}
        for i, p in enumerate(B):
            G.setdefault(root(i), []).append(p)
        for g in G.values():
            if len(g) >= 3 and sum(d - c < 0.8 * (b - a) for c, d, a, b in g) >= 2:
                for c, d, a, b in g:
                    w = (slice(c, d), slice(a, b)) if turn else (slice(a, b), slice(c, d))
                    out[w] = True
    return out


# ------------------------------------------------------------------------------------------------ one view
def drawn_lines(S, angle=5.0):
    """points, 1 in 40 of its length apart, of the edges whose faces meet at less than `angle` degrees, and of the others"""
    B = occ("BRepAdaptor")
    out = [], []
    for E, w in ((S.soft, None), (S.sharp, "turn")):
        for e in E:
            c = B.BRepAdaptor_Curve(e["edge"])
            a, b = c.FirstParameter(), c.LastParameter()
            out[1 if w else 0].append(np.array([[p.X(), p.Y(), p.Z()] for p in (c.Value(a + (b - a) * i / 40) for i in range(41))]))
    return [np.concatenate([np.linspace(q[i], q[i + 1], 5)[:-1] for q in G for i in range(40)]) if G else np.zeros((0, 3)) for G in out]


def judge(rows, groups, S, why, k, wide, told, crease, at):
    """what each difference is worth: row["open"] says why it proves nothing, and a row without it is a line plainly absent, or plainly elsewhere. `wide`, px: two strokes of that width nearer than that to each
    other still touch, so nothing nearer is told apart on this sheet"""
    from scipy.ndimage import binary_dilation
    from scipy.spatial import cKDTree
    near = binary_dilation(told, np.ones((3, 3)), iterations=10) if told.any() else told
    ink = [s for s in S if s["key"] in why and s["L"] > 12]
    notes = cKDTree(np.concatenate([s["q"] for s in ink])) if ink else None
    soft, sharp = (cKDTree(at(c)) if len(c) else None for c in crease)
    line = {w: [(g["q"], normals(g["q"])) for r, G in zip(rows, groups) if r["what"] == w for g in G] for w in ("not_drawn", "no_edge")}
    for r, G in zip(rows, groups):
        q = np.concatenate([g["q"] for g in G])
        n = np.concatenate([normals(g["q"]) for g in G])
        if r["what"] == "beside":
            r["open"] = "less than a line's width" if r["off_mm"] * k <= wide else None
            off = np.concatenate([g["q"] + g["off"] * g["n"] for g in G])
            if notes and np.mean(notes.query(off)[0] < 1.2) > 0.6:
                r["open"] = "the line nearest to it belongs to a dimension"
            continue
        o = line["no_edge" if r["what"] == "not_drawn" else "not_drawn"]
        if o:                                                    # the same line on the sheet and on the part, further apart than `beside` looks
            Q, N = (np.concatenate([c[i] for c in o]) for i in (0, 1))
            d, i = cKDTree(Q).query(q)
            ok = (np.abs((N[i] * n).sum(1)) > 0.9) & (d < 40)
            if ok.mean() > 0.5:
                r["off_mm"] = round(float(np.median(d[ok])) / k, 3)
        r["open"] = next((g["maybe"] for g in sorted(G, key=lambda g: -g["px"]) if g.get("maybe")), None)
        if r.get("off_mm", np.inf) * k <= wide:
            r["open"] = "less than a line's width"
        if r["what"] == "not_drawn":
            i = np.round(q).astype(int)
            if all(g["edge"] == "smooth" for g in G):
                r["open"] = "faces run into each other smoothly there, and not every sheet draws that"
            elif soft and np.mean(soft.query(q)[0] < 1) > 0.5 and not (sharp and np.mean(sharp.query(q)[0] < 1) > 0.5):
                r["open"] = "the faces meet at less than 5 degrees there, and not every sheet draws that"
            elif near[i[:, 1].clip(0, near.shape[0] - 1), i[:, 0].clip(0, near.shape[1] - 1)].mean() > 0.5:
                r["open"] = "a number or note stands over it"
    for r in rows:
        if r.get("open") is None:
            r.pop("open", None)


def compare(ink, shape, v, name, sheet=None, crease=None):
    d, x, y = frame(v["direction"], v["up"], name)
    H, Wd = ink.shape
    x0, y0, x1, y1 = (int(round(c)) for c in v["box"])
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(Wd, x1), min(H, y1)
    if x1 - x0 < 20 or y1 - y0 < 20:
        raise BadJob(f"view {name}: box is [x0, y0, x1, y1] in px on a {Wd} x {H} sheet")
    a = ink[y0:y1, x0:x1].copy()
    ink = ink.copy()
    ink[y0:y1, x0:x1] = a = untoned(a)
    a = a.copy()
    if v.get("within"):
        cx, cy, r = v["within"]
        yy, xx = np.mgrid[y0:y1, x0:x1]
        a[np.hypot(xx - cx, yy - cy) > r] = 0
    on = lambda p: np.array([np.dot(p, x), np.dot(p, y)], float)
    k = v.get("scale")
    try:
        if "anchors" in v:
            (p, q), (p2, q2) = ((on(np.array(m, float)), np.array(s, float)) for m, s in v["anchors"])
            if np.hypot(*(p2 - p)) < 1e-6:
                raise BadJob(f"view {name}: the two anchors are one point in this view")
            k = float(np.hypot(*(q2 - q)) / np.hypot(*(p2 - p)))
            turn = (q2 - q) @ ((p2 - p) * [1, -1]) / np.hypot(*(q2 - q)) / np.hypot(*(p2 - p))
            if turn < 0.995:
                raise BadJob(f"view {name}: the anchors say the view is turned by {math.degrees(math.acos(max(-1, turn))):.0f} degrees: direction, up or an anchor is wrong")
            o = (q + q2) / 2 - k * (p + p2) / 2 * [1, -1]
        elif "anchor" in v and k:
            m, s = v["anchor"]
            o = np.array(s, float) - k * on(np.array(m, float)) * [1, -1]
        else:
            o = None
    except (TypeError, ValueError) as e:
        if isinstance(e, BadJob):
            raise
        raise BadJob(f"view {name}: an anchor is [[x, y, z], [px, py]]")
    if not k or not (isinstance(k, (int, float)) and k > 0):
        raise BadJob(f"view {name}: give scale (px per mm) and an anchor, or two anchors, or the scale alone")
    part = halve(shape, np.array(v["cut"], float), d) if v.get("cut") is not None else shape
    E = project(part.wrapped, d, x, k)
    solid = E["sharp"] + E["smooth"]
    if not solid:
        raise BadJob(f"view {name}: the part shows no edges from there")
    off = np.array([x0, y0], float)
    if o is None:
        o = locate(ink, solid, k, (x0, y0, x1, y1))
    o = o - off
    given = k
    # clip to the box (and the circle) before fitting, or a detail view would be pulled about by edges that are not on it
    def inside(p, m=2.0):
        ok = (p[:, 0] > m) & (p[:, 1] > m) & (p[:, 0] < x1 - x0 - m) & (p[:, 1] < y1 - y0 - m)
        return ok & (np.hypot(*(p + off - v["within"][:2]).T) < v["within"][2] - 3) if v.get("within") else ok
    at = lambda q: o + k * np.c_[q[:, 0], -q[:, 1]]
    use = [q[s:e + 1] for q in solid for s, e in runs(inside(at(q)), 0) if e - s > 4]
    if sum(len(q) for q in use) < 40:
        raise BadJob(f"view {name}: with this anchor and scale hardly any edge of the part falls inside the box: wrong place, scale or direction")
    from scipy.ndimage import map_coordinates
    soft = softened(a)
    o, k = fit(soft, use, o, k)
    groups = {c: [p[s:e + 1] for p in (at(q) for q in E[c]) for s, e in runs(inside(p), 0) if e - s >= 2] for c in E}
    edges = [("sharp", q) for q in groups["sharp"]] + [("smooth", q) for q in groups["smooth"]]
    # the part's own lines on an empty page, as dark and wide as the sheet's
    dark = [float(np.clip(np.nanmedian(map_coordinates(a, [q[:, 1], q[:, 0]], order=1)), 0.15, 1)) for _, q in edges]
    own = softened(draw([q for _, q in edges], (x1 - x0, y1 - y0), 1.4, dark))
    rows, tot, drawn_smooth = [], 0.0, [0, 0]
    for c, q in edges:
        n = normals(q)
        e = ridge(own, q, n)
        e = np.where(np.isfinite(e), e, 0)
        f = ridge(soft, q, n, near=e)
        L = np.hypot(*np.diff(q, axis=0).T).sum()
        if c == "smooth":
            drawn_smooth[0] += L * np.isfinite(f).mean()
            drawn_smooth[1] += L
        else:
            tot += L
        rows.append((c, q, n, f - e, L))
    skip_smooth = drawn_smooth[1] > 0 and drawn_smooth[0] < 0.6 * drawn_smooth[1]
    if not skip_smooth:
        tot += drawn_smooth[1]
    good = np.concatenate([r[3] for r in rows if r[0] == "sharp"] or [r[3] for r in rows])
    good = good[np.isfinite(good)]
    # where two of the part's own lines run within 4 px of each other they melt into one on the sheet, and "beside" needs more than that blur
    from scipy.spatial import cKDTree
    Q = np.concatenate([q for _, q in edges])
    D = np.concatenate([normals(q) for _, q in edges])
    own_id = np.concatenate([np.full(len(q), i) for i, (_, q) in enumerate(edges)])
    tree = cKDTree(Q)

    def crowded(i, q, n):
        sub = np.unique(np.linspace(0, len(q) - 1, min(len(q), 60)).astype(int))
        c = []
        for j, near in zip(sub, tree.query_ball_point(q[sub], 4.0)):
            near = np.array(near)
            near = near[own_id[near] != i]
            c.append(bool(len(near)) and bool(((np.abs(D[near] @ n[j]) > 0.9) & (np.abs((Q[near] - q[j]) @ n[j]) > 0.5)).any()))
        return np.array(c)[np.searchsorted(sub, np.arange(len(q))).clip(0, len(sub) - 1)]
    tight = [crowded(i, q, n) for i, (c, q, n, f, L) in enumerate(rows)]
    finds = []
    step = lambda q: np.hypot(*np.diff(q, axis=0).T).sum() / max(1, len(q) - 1)
    for i, (c, q, n, f, L) in enumerate(rows):
        if c == "smooth" and skip_smooth:
            continue
        h = step(q)
        gone = np.isnan(f)
        for s, e in runs(gone, int(3 / h) + 1):
            if (e - s) * h >= RUN:
                finds.append({"what": "not_drawn", "q": q[s:e + 1], "px": (e - s) * h, "edge": c})
        g = f[~gone]
        if len(g) * h >= 1.5 * RUN:
            w = np.median(g)
            # beside over its length, or over a stretch of it (an ellipse crosses an oval and is right in places)
            sm = np.convolve(np.where(gone, 0, f), np.ones(m := min(len(f), max(3, int(8 / h)))) / m, "same")
            bad = np.abs(sm) > OFF
            if bad.any():
                bad &= ~(tight[i] & (np.abs(sm) < 2.0))
            for s, e in runs(bad & ~gone, int(3 / h) + 1):
                z = f[s:e + 1][np.isfinite(f[s:e + 1])]
                if (e - s) * h >= 1.5 * RUN and len(z) and abs(np.median(z)) > OFF and np.median(np.abs(z - np.median(z))) < 0.5:
                    finds.append({"what": "beside", "q": q[s:e + 1], "px": (e - s) * h, "edge": c, "off": float(np.median(z)), "n": n[s:e + 1].mean(0), "whole": bool(abs(w) > OFF)})
    # the sheet's strokes, one by one
    PAD = 90                       # traced a little further out, so that arrows and lines that only pass through are seen for what they are
    X0, Y0 = max(0, x0 - PAD), max(0, y0 - PAD)
    told = lettering(ink[y0:y1, x0:x1])
    S, t = strokes(ink[Y0:min(H, y1 + PAD), X0:min(Wd, x1 + PAD)], np.array([X0 - x0, Y0 - y0], float))
    Hq = np.concatenate(groups["hidden"]) if groups["hidden"] else None
    hid = cKDTree(Hq) if Hq is not None else None
    explained, free = {}, {}
    for s in S:
        n = normals(s["q"])
        near = tree.query_ball_point(s["q"], 1.7)
        ok = np.array([bool(i) and bool((np.abs(D[i] @ m) > 0.9).any()) for i, m in zip(near, n)])
        free[s["key"]], explained[s["key"]] = ~ok, float(ok.mean())
    why, joined = annotation(S, t, explained, v.get("cut") is not None, name)
    sure, either = told_by_arrows(S, arrows(sheet, (x0, y0)), explained, why, joined)
    why.update(sure)
    wide = [pen(a, q[2:-2], normals(q)[2:-2]) for c, q in edges if c == "sharp" and len(q) > 24 and np.hypot(*(q[-1] - q[0])) > 12]
    wide, full = (max(1.5, float(np.median([w[0] for w in wide]))), float(np.median([w[1] for w in wide]))) if wide else (2.0, 0.0)
    reach = 3.0 + (wide - 1.5) / 2                            # the tracer ends a stroke where the line across it begins
    # is the part drawn darker or lighter than its dimensions? If clearly so, that tells them apart
    ep = [s["weight"] for s in S if explained[s["key"]] > 0.8 and s["L"] > 15]
    an = [s["weight"] for s in S if why.get(s["key"], "")[:4] in ("dime", "exte") and s["L"] > 15]
    split = None
    if len(ep) >= 4 and len(an) >= 3:
        lo, hi = np.percentile(ep, [10, 90])
        al, ah = np.percentile(an, [15, 85])
        if al > hi * 1.15:
            split = (1, (al + hi) / 2)
        elif ah < lo / 1.15:
            split = (-1, (ah + lo) / 2)
    # a line that leaves the box belongs to a dimension, unless the part itself does
    cuts = lambda p: (p[:, 0] < 1) | (p[:, 1] < 1) | (p[:, 0] > x1 - x0 - 2) | (p[:, 1] > y1 - y0 - 2)
    if v.get("within"):                                       # a detail is cut off at its circle: what goes on beyond it is not the part
        cuts = lambda p: np.hypot(*(p + off - v["within"][:2]).T) > v["within"][2] + 8
    ends = cKDTree(np.concatenate([q[[0, -1]] for _, q in edges]))
    for s in S:
        c = cuts(s["q"])
        if s["key"] not in why and c.any():
            i = np.nonzero(c[:-1] != c[1:])[0]
            if v.get("within") or not len(i) or ends.query(s["q"][i])[0].min() > 8:
                why[s["key"]] = "runs out of the view"
    # and so does what lies on the same straight line as one of those
    L = [s for s in S if s["kind"] == "line"]
    strong = [s for s in L if why.get(s["key"], "")[:4] in ("dime", "exte", "runs")]
    along = {}
    for s in L:
        if s["key"] in why or explained[s["key"]] > 0.93:
            continue
        for g in strong:
            n = np.array([-g["u"][1], g["u"][0]])
            if np.abs((s["q"][[0, -1]] - g["q"][0]) @ n).max() < 1.2 and np.hypot(*(s["q"][:, None] - g["q"][None, [0, -1]]).reshape(-1, 2).T).min() < 90:
                along[s["key"]] = "in line with a dimension's line"
                break
    dropped, maybe, move = {}, [], np.array([X0 - x0, Y0 - y0], float)
    lo, hi = Q.min(0), Q.max(0)
    for s in S:
        kx = s["key"]
        bad = free[kx] & (s["peak"] > 0.05)
        q = np.round(s["q"]).astype(int)
        on = told[q[:, 1].clip(0, told.shape[0] - 1), q[:, 0].clip(0, told.shape[1] - 1)] & inside(s["q"], 0.0)
        if (bad & on).any():
            dropped["text or a mark"] = dropped.get("text or a mark", 0) + int((bad & on).sum())
            bad &= ~on
        L = bad.sum()
        if L < RUN or explained[kx] > 0.93:
            continue
        w = why.get(kx)
        if not w and s["own"][bad].mean() < 0.5:
            w = "no ink of its own"
        if not w and kx in along:
            w = along[kx]
            maybe += [((s["q"][p] + s["q"][q]) / 2, float(q - p)) for p, q in runs(bad, 2) if q - p >= 2 * RUN and inside(s["q"][[p, q]]).all()]
        if not w and split and (s["weight"] - split[1]) * split[0] > 0:
            w = "drawn in the weight of the dimensions"
        if not w and hid is not None and s["gaps"] >= 1 and np.mean(hid.query(s["q"])[0] < 1.7) > 0.7:
            w = "dashed or chain line"
        if not w:
            closed = s["kind"] == "arc" and s["sweep"] > 300 and s["r"] > 5 and (s["c"] + move > lo - 4).all() and (s["c"] + move < hi + 4).all()
            if not closed:
                skip = [o for o in why]                       # an edge of the part is one also where a dimension's line goes on from it in the same stroke
                e = [joined(p, kx, skip) or tree.query(p)[0] < reach or g and not any(np.hypot(*(o["q"] - p).T).min() < 9 for o in S if o["key"] in why) or not inside(p[None], 5.0)[0] for p, g in zip((s["q"][0], s["q"][-1]), s["go_on"])]
                touch = tree.query(s["q"])[0].min() < 3.5
                if L < 14 and not touch:
                    w = "text or a mark"
                elif not all(e):
                    w = "has a loose end"
                elif (s["q"].max(0) < lo - 4).any() or (s["q"].min(0) > hi + 4).any():
                    w = "outside the part" if not touch else None
        if w:
            dropped[w] = dropped.get(w, 0) + int(L)
            continue
        # drawing standards make thin lines half as wide as outlines (ISO 128): on the thin side of the middle between them it is a smooth edge, an axis or a note, and never the outline
        thin = pen(a, s["q"][bad], normals(s["q"])[bad])[1] < full / math.sqrt(2)
        for p, q in runs(bad & inside(s["q"], 0.0), 2):
            if q - p >= RUN:
                finds.append({"what": "no_edge", "q": s["q"][p:q + 1], "px": float(q - p), "stroke": s["kind"], "maybe": either.get(kx) or ("drawn thinner than the outlines: a smooth edge, an axis or a dimension" if thin else None), **({"r": s["r"]} if s["kind"] == "arc" else {})})
    # text that slipped through: a find that touches nothing of the part and is small in both directions
    out, groups_ = [], []
    ax = [None if abs(d[i]) > 0.999 else i for i in range(3)]
    flat = sum(i is None for i in ax) == 1
    for what in ("not_drawn", "beside", "no_edge"):
        for g in [g for sort in (True, False) for g in clusters([f for f in finds if f["what"] == what and bool(f.get("maybe")) is sort], 5.0)]:
            q = np.concatenate([f["q"] for f in g])
            a0, b0 = q.min(0), q.max(0)
            if what == "no_edge" and max(b0 - a0) < 26 and tree.query(q)[0].min() > 4 and not any(f.get("stroke") == "arc" and f["r"] > 5 and f["px"] > 5 * f["r"] for f in g):
                dropped["text or a mark"] = dropped.get("text or a mark", 0) + int(sum(f["px"] for f in g))
                continue
            mid = q[np.hypot(*(q - q.mean(0)).T).argmin()]
            u = (mid - o) / k * [1, -1]
            w3 = u[0] * x + u[1] * y
            row = {"what": what, "at_mm": [None if flat and abs(d[i]) > 0.999 else round(float(w3[i]), 2) + 0.0 for i in range(3)], "at_px": [int(round(c)) for c in mid + off],
                   "length_mm": round(sum(f["px"] for f in g) / k, 2), "box_mm": [round(float(c), 2) for c in (b0 - a0) / k], "pieces": len(g), "_q": [f["q"] for f in g]}
            if what == "beside":
                b = max(g, key=lambda f: f["px"])
                m = b["n"] * np.sign(b["off"]) * [1, -1]
                m3 = m[0] * x + m[1] * y
                row["off_mm"] = round(abs(b["off"]) / k, 3)
                row["towards"] = [round(float(c), 2) + 0.0 for c in m3]
                row["say"] = f"the sheet draws this edge {row['off_mm']:g} mm further towards {row['towards']}"
            elif what == "not_drawn":
                row["say"] = "the part has an edge here and the sheet draws none" + (" (a smooth edge: the sheet draws such edges elsewhere)" if all(f["edge"] == "smooth" for f in g) else "")
            else:
                r = [f["r"] / k for f in g if f.get("stroke") == "arc"]
                row["say"] = "the sheet draws a line here and the part has no edge" + (f"; arcs of about R{', R'.join(f'{z:.3g}' for z in sorted(r)[:4])}" if r else "")
            out.append(row)
            groups_.append(g)
    judge(out, groups_, S, why, k, wide, told, [c @ np.c_[x, y] for c in crease] if crease else ([], []), at)
    out.sort(key=lambda r: -r["length_mm"])
    hidden = sum(len(q) for q in groups["hidden"])
    return {"rows": out, "origin_px": (o + off).tolist(), "scale": k, "given": given, "fit_px": float(np.median(np.abs(good))) if len(good) else None, "found": float(len(good) / max(1, sum(len(r[3]) for r in rows if r[0] == "sharp"))),
            "edges_mm": tot / k, "line_px": wide, "set_aside_px": dropped, "smooth_skipped": bool(skip_smooth), "hidden": hidden > 0, "_part": E, "_shown": (Q + off, D, np.concatenate([r[3] for r in rows]), np.where(np.concatenate(tight), 2.0, OFF), np.concatenate([np.full(len(r[1]), not (r[0] == "smooth" and skip_smooth)) for r in rows])), "box": [x0, y0, x1, y1], "lines": [q + off for _, q in edges],
            "maybe": [{"at_px": [int(round(c)) for c in p + off], "length_mm": round(l / k, 2)} for p, l in sorted(maybe, key=lambda m: -m[1])]}


def picture(ink, R, f):
    from PIL import Image, ImageDraw
    from .read_sheet import _font
    x0, y0, x1, y1 = R["box"]
    m = max(1, min(6, int(1800 / max(x1 - x0, y1 - y0))))
    im = Image.fromarray((255 - 150 * ink[y0:y1, x0:x1]).astype(np.uint8)).resize(((x1 - x0) * m, (y1 - y0) * m), Image.BICUBIC).convert("RGB")
    d = ImageDraw.Draw(im)
    P = lambda q, o: [((p[0] - o[0] + 0.5) * m, (p[1] - o[1] + 0.5) * m) for p in q]
    for q in R["lines"]:
        d.line(P(q, (x0, y0)), fill=(0, 150, 60), width=1)
    for i, r in enumerate(R["rows"]):
        c = (20, 70, 240) if r["what"] == "no_edge" else (230, 0, 0)
        for q in r["_q"]:
            d.line(P(q, (0, 0)), fill=c, width=3)
        d.text(((r["at_px"][0] - x0) * m + 6, (r["at_px"][1] - y0) * m + 6), str(i + 1), fill=c, font=_font(16))
    im.save(f)


def _full(shape):
    """numbers of the faces that are whole bores and shafts"""
    from .part_check import measure
    m = measure(shape)
    return {i for k in ("holes", "bosses") for f in m[k] for i in f["faces"]}


def measured(sheet, L, E, S):
    """{reading: {"verdict", "measured", "why"}} for the printed lengths and angles whose arrows belong to this view"""
    from . import sheet_evidence as EV
    b = L.box
    out, seen = {}, [q for q in E["sharp"] + E["smooth"] if len(q) > 1]
    G = occ("GeomAbs").GeomAbs_SurfaceType
    axes = {tuple(np.round([c @ L.x, c @ L.y], 6)) for s in S.surf for q in [s.Cylinder() if s.GetType() == G.GeomAbs_Cylinder else s.Cone() if s.GetType() == G.GeomAbs_Cone else None] if q is not None
            for c in [np.array([q.Axis().Location().X(), q.Axis().Location().Y(), q.Axis().Location().Z()])] if abs(EV.V(q.Axis().Direction()) @ L.d) > 0.999999}
    axes = [np.array(a) for a in axes]
    for i, r in sheet["readings"].items():
        w = sheet["views"].get(r.get("view"), {}).get("box")
        if "a" not in r or not w or r.get("nts") or r["kind"] == "angle" and "vertex" not in r:
            continue
        c = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        if not (w[0] <= c[0] <= w[2] and w[1] <= c[1] <= w[3]):
            continue
        v, m, on, why = (lambda q: (q[0], q[1], None, q[2]))(EV.angle(r, L, seen, axes)) if r["kind"] == "angle" else EV.length(r, L, seen, E["hidden"], axes)
        out[i] = {"verdict": v, "printed": r["read"], "measured": m, **({"on": on} if on else {}), **({"why": why} if why else {}), **(EV.on_axis(r, L, axes) if r["kind"] == "length" else {})}
    return out


def overlay_sheet(job, out, log, **opts):
    """the finished part laid over its drawing, view by view: edges that are not drawn, edges that stand beside their line (with the offset in mm), drawn lines the part has no edge for, each with its place;
    fails above a stated length. Catches a wrong width, a missing round or slot, a misplaced hole before delivery. job: step, image, views with box, direction, up, scale and anchor; see overlay_sheet.py."""
    from .part_check import read_step, step_path
    from .read_sheet import ink_of, load
    odd = sorted(k for k in job if not k.startswith("_") and k not in KEYS)
    if odd:
        raise BadJob(f"overlay_sheet: unknown keys {odd}; known: {sorted(KEYS)}")
    p = job.get("image")
    if not p or not isinstance(p, str):
        raise BadJob("overlay_sheet: job needs 'image': the sheet as PNG, JPG or PDF")
    p = p if os.path.isabs(p) else os.path.join(job.get("_dir", "."), p)
    if not os.path.exists(p):
        raise BadJob(f"image not found: {p}")
    views = job.get("views")
    if not isinstance(views, dict) or not views:
        raise BadJob("overlay_sheet: 'views' is {name: {box, direction, up, scale, anchor}}, at least one")
    for n, v in views.items():
        bad = sorted(set(v) - VIEW) if isinstance(v, dict) else ["not an object"]
        gone = [k for k in ("box", "direction", "up") if k not in v] if not bad else []
        if bad or gone or not (isinstance(v["box"], (list, tuple)) and len(v["box"]) == 4):
            raise BadJob(f"view {n}: unknown {bad}, missing {gone}; known: {sorted(VIEW)}")
    try:
        import skimage  # noqa: F401
    except ImportError:
        raise BadJob("overlay_sheet needs scikit-image: pip install scikit-image")
    ink = ink_of(load(p, int(job.get("page", 1)), float(job.get("dpi", 300))))
    step = step_path(job, "overlay_sheet")
    shape = read_step(step)
    from . import sheet_evidence as EV
    from .edge_rounds import Skin
    S, rays, sheet, sizes = Skin(shape, _full(shape)), EV.Rays(shape), None, {}
    edges, crease = EV.border(S), drawn_lines(S)
    if job.get("sheet"):
        q = job["sheet"] if os.path.isabs(str(job["sheet"])) else os.path.join(job.get("_dir", "."), str(job["sheet"]))
        try:
            with open(q) as fh:
                sheet = json.load(fh)
            sheet["readings"], sheet["views"]
        except (OSError, ValueError, KeyError, TypeError):
            raise BadJob(f"overlay_sheet: 'sheet' is the found.json of read_sheet; cannot use {q}")
    res, outputs, over, lost, drift = {}, {}, {}, {}, {}
    not_checked = [{"check": "hidden edges", "why": "dashed lines are set aside: nothing here compares what lies behind, or the depth along a view"}]
    for n, v in views.items():
        R = compare(ink, shape, v, n, sheet if sheet and sheet.get("image_sha256") in (None, EV.sha(p)) else None, crease)
        f = os.path.join(out, f"compare_{''.join(c if c.isalnum() else '_' for c in n)}.png")
        picture(ink, R, f)
        outputs[f"compare_{n}"] = f
        total = {w: round(sum(r["length_mm"] for r in R["rows"] if r["what"] == w), 2) for w in ("not_drawn", "beside", "no_edge")}
        lim = v.get("limit_mm", job["limit_mm"].get(n) if isinstance(job.get("limit_mm"), dict) else job.get("limit_mm"))
        lim = float(lim) if lim is not None else max(3.0, 0.015 * R["edges_mm"])
        if sum(total.values()) > lim:
            over[n] = {"unexplained_mm": round(sum(total.values()), 2), "limit_mm": round(lim, 2)}
        if R["fit_px"] is None or R["fit_px"] > 1.0 or R["found"] < 0.5:
            lost[n] = f"only {100 * R['found']:.0f} % of the part's edges have ink near them: wrong direction, place or scale, or another part"
        if abs(R["scale"] / R["given"] - 1) > 0.005:
            drift[n] = f"fits best at {R['scale']:.4f} px per mm, the job says {R['given']:.4f}: {100 * (R['scale'] / R['given'] - 1):+.1f} %. A part of the wrong size, or a wrong scale"
        res[n] = {"px_per_mm": round(R["scale"], 4), "given_px_per_mm": round(R["given"], 4), "origin_px": [round(c, 1) for c in R["origin_px"]], "typical_distance_px": None if R["fit_px"] is None else round(R["fit_px"], 3),
                  "edges_mm": round(R["edges_mm"], 1), **total, "limit_mm": round(lim, 2), "plain_mm": round(sum(r["length_mm"] for r in R["rows"] if "open" not in r), 2), "line_mm": round(R["line_px"] / R["scale"], 3), "finds": [{a: b for a, b in r.items() if a[0] != "_"} for r in R["rows"]], "set_aside_px": R["set_aside_px"], "doubtful": R["maybe"],
                  "placing": {"direction": list(map(float, v["direction"])), "up": list(map(float, v["up"])), "cut": v.get("cut"), "within": v.get("within"), "box": R["box"], "origin_px": R["origin_px"], "px_per_mm": R["scale"]}}
        L = EV.Look(res[n]["placing"], rays)
        res[n]["faces"] = EV.faces(shape, S, v, L, R["_shown"], edges) if n not in lost else {}
        if sheet and n not in lost and sheet.get("image_sha256") in (None, EV.sha(p)):
            for i, r in measured(sheet, L, R["_part"], S).items():
                sizes.setdefault(i, []).append({"view": n, **r})
        if R["maybe"]:
            not_checked.append({"check": f"{n}: {len(R['maybe'])} drawn stretches in line with a dimension's line", "why": "an extension line, or an edge the part lacks with its extension line on it: look at "
                                + ", ".join(str(m["at_px"]) for m in R["maybe"][:8])})
        if R["set_aside_px"].get("has a loose end", 0) or R["set_aside_px"].get("drawn in the weight of the dimensions", 0):
            not_checked.append({"check": f"{n}: drawn strokes set aside", "why": f"{ {a: b for a, b in R['set_aside_px'].items() if a[:3] in ('has', 'dra')} } px taken for extension lines and marks: look at the picture"})
        if R["smooth_skipped"]:
            not_checked.append({"check": f"{n}: smooth edges", "why": "this view does not draw the edges where a round begins, so a missing round shows only in a view across it"})
    checks = {"views_found": {"pass": not lost, "wrong": lost}, "scale_holds": {"pass": not drift, "wrong": drift},
              "part_is_as_drawn": {"pass": not over, "over_limit": over, "first": {n: [r["say"] + f" at {r['at_mm']}, {r['length_mm']:g} mm" for r in res[n]["finds"][:6]] for n in over}}}
    rep = os.path.join(out, "overlay_sheet.json")
    with open(rep, "w") as fh:
        json.dump({"checks": checks, "step_sha256": EV.sha(step), "image_sha256": EV.sha(p), "views": res, "readings": sizes, "not_checked": not_checked}, fh, indent=1)
    outputs["report"] = rep
    log("overlay_sheet", "info", views=len(views), over_limit=sorted(over))
    return {"outputs": outputs, "checks": checks, "not_checked": not_checked, "metrics": {n: {a: b for a, b in r.items() if a not in ("finds", "faces", "placing")} | {"finds": len(r["finds"])} for n, r in res.items()}}
