"""A shop drawing of one solid on white paper: SVG, PDF and DXF from one list of strokes.

The part is read from its exact B-rep: the view that shows its outline is put first, a round part with something inside is shown cut open (Section A-A),
and only the views that carry a size are drawn. Third angle throughout (top above, right side on the right).

Every size comes from the geometry or from the generator's own list (`driving`). The list is drawn first; overall sizes follow; after that an edge or a hole
only gets a size when nothing on the sheet fixes its place yet (a union-find over the coordinates), so the sheet is complete and says nothing twice.

Placement: dimensions stand outside the view in tiers, short ones inside. Hole notes, radii and control frames are put where their text is clear of every
stroke and their leader crosses no other leader and no dimension line. If a scale has no such place, the next smaller standard scale (ISO 5455) is used.

Line weights, dashes and text height follow ISO 128 / ISO 3098 practice (0.5 and 0.25 mm, 3.5 mm text); the type is the window's own, DM Sans and Space
Grotesk, and goes with every file, so that what is measured here is what is printed. A plate with many holes gets a table of them, and a part that fits A4 at full size gets A4."""
import base64
import contextvars
import hashlib
import json
import math
import os
import re
import time
import zlib

import numpy as np

from . import sheet_check as SC
from .drawing import _bounds, _gt, _project_poly_dir, _safe_analytic, holes

PAPER = {"A2": (594.0, 420.0), "A3": (420.0, 297.0), "A4": (297.0, 210.0),
         "ANSI A": (279.4, 215.9), "ANSI B": (431.8, 279.4), "ANSI C": (558.8, 431.8)}          # ASME Y14.1: 11 x 8.5, 17 x 11 and 22 x 17 in
PRINTED = {"ANSI A": "8.5 x 11 in", "ANSI B": "11 x 17 in", "ANSI C": "17 x 22 in"}          # what the paper is called where it is bought
EDGE, TEXT, SMALL, TIER, BLOCK = 10.0, 3.5, 2.5, 8.0, 30.0          # mm on paper: margin, text heights, distance between dimension lines, height of the title block
UNITS = "PHLASMA_DRAWING_UNITS"          # set by the app for a run: "in" when the person asked in inches
NAME, NAMED_H = 6.0, 3.0          # mm under a view for its name, and how high its letters are
CELL = 0.4          # mm: raster used to rule out most places for a note at once
# ISO 5455 (1, 2, 5 and their tens) with the steps between them that GOST 2.302-68 also lists, 4:1, 2.5:1, 1:2.5 and 1:4, so that a part fills its sheet
# and 1:1.5, an intermediate scale: most plates of 100 to 200 mm are too tall for A3 at full size and sit lost on it at half
SCALES = [50, 20, 10, 5, 4, 2.5, 2, 1, 1 / 1.5, 1 / 2, 1 / 2.5, 1 / 4, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100, 1 / 200, 1 / 500]
# pitch of ISO coarse threads, mm (ISO 261)
COARSE = {3: 0.5, 4: 0.7, 5: 0.8, 6: 1.0, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2.0, 16: 2.0, 20: 2.5, 24: 3.0}
TAP_DRILL = {3: 2.5, 4: 3.3, 5: 4.2, 6: 5.0, 8: 6.8, 10: 8.5, 12: 10.2}      # mm, coarse threads, ISO 2306 (as listed by Accu Components and Fractory, read 1 Jan 2027)
FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")          # DM Sans 400 and Space Grotesk 600, cut down to Windows-1252 from the window's own files; both SIL OFL 1.1, no reserved name
with open(os.path.join(FONTS, "widths.json"), encoding="utf-8") as _f:
    WIDTH = json.load(_f)          # advance widths in thousandths of the height, "R" for text and "B" for names
PEN = {"v": (0.5, None, 0.0), "h": (0.25, (2.4, 1.2), 0.25), "c": (0.18, (7.0, 1.2, 1.2, 1.2), 0.0), "z": (0.5, (5.0, 1.2, 0.8, 1.2), 0.0), "d": (0.18, None, 0.0), "x": (0.13, None, 0.0), "f": (0.25, None, 0.0), "F": (0.5, None, 0.0), "t": (0.25, None, 0.0)}          # width, dashes, grey
LAYER = {"v": "VISIBLE", "h": "HIDDEN", "c": "CENTRE", "z": "CENTRE", "d": "DIMENSIONS", "x": "HATCH", "f": "FRAME", "F": "FRAME", "t": "VISIBLE"}


SAME = str.maketrans({"\u2300": "\u00d8", "\u2205": "\u00d8", "\u2212": "-", "\u2011": "-", "\u03bc": "\u00b5", "\u2044": "/", "\u202f": " ", "\u00a0": " "})          # signs the sheet's typefaces don't have, and the ones they do have that say the same


def unprintable(text, bold=False):
    """the characters of a text that a sheet can't print: the PDF would show a question mark for each"""
    w = WIDTH["B" if bold else "R"]
    return sorted({c for c in str(text) if c not in w or not c.encode("cp1252", "ignore")})


def width(s, h=TEXT, bold=False):
    w = WIDTH["B" if bold else "R"]
    return sum(w.get(c, w["_missing"]) for c in s) * h / 1000


INCH = contextvars.ContextVar("inch", default=None)          # a sheet for someone who works in inches: every size in inches, its millimetres in brackets after it


WOOD = contextvars.ContextVar("wood", default=False)          # a sheet for a wooden part: a screw head's recess is given by the wood that stays under it, because it may start from a slope


def _inch():
    v = INCH.get()
    return os.environ.get(UNITS) == "in" if v is None else v


def papers():
    """the three sheets a part may stand on, small to large: what a printer in that country holds"""
    return ("ANSI A", "ANSI B", "ANSI C") if _inch() else ("A4", "A3", "A2")


def _told(text):
    """a generator's own words round a size, "(60 throat)", with that size as this sheet writes it"""
    return re.sub(r"(?<![\w.])\d+(?:\.\d+)?", lambda m: size(m[0]), str(text)) if _inch() else text


def _plain(v, n):
    """at most n decimals, no trailing zeros; a half goes up, so that 22.225 is 22.23 wherever it is printed and whatever its last bit says"""
    v = float(v)
    t = f"{math.copysign(math.floor(abs(v) * 10 ** n + 0.5 + 1e-6), v) / 10 ** n + 0.0:.{n}f}"
    return t.rstrip("0").rstrip(".") if n else t


def _in(v):
    """millimetres as inches: three decimals, or four where a sixteenth needs them"""
    i = float(v) / 25.4
    n = round(i * 16) / 16
    return _plain(n, 4) if abs(i - n) < 2.5e-4 else _plain(i, 3)          # 4.76 mm is 3/16 printed to a hundredth


def _fraction(v):
    """an inch size of a wooden part as a tape reads it, "5 1/2", or "" where there is none to say: a length over an inch to the nearest 1/32, a shorter one only where it is that fraction
    (within 0.002 in), since a drill of 0.197 in is no 3/16"""
    i = float(v) / 25.4
    n = math.floor(i * 32 + 0.5)
    if not n % 32 or abs(n / 32 - i) > (0.002 if i < 1 else 1 / 64 + 1e-9):
        return ""
    k = math.gcd(n % 32, 32)
    return (f"{n // 32} " if n >= 32 else "") + f"{n % 32 // k}/{32 // k}"


def long(v):
    """a size with its unit, for a table or a sentence"""
    mm = f"{_plain(v, 2)} mm"
    return f"{_in(v)} in [{mm}]" if _inch() else mm


def size(v):
    """a size as a shop writes it: no trailing zeros, at most two decimals; "12 [304.8]" on a sheet in inches"""
    mm = _plain(v, 2)
    f = _fraction(v) if _inch() == "wood" else ""
    return (f"{f} ({_in(v)}) [{mm}]" if f else f"{_in(v)} [{mm}]") if _inch() else mm


def both(text):
    """a sentence for a sheet in inches: every number that is followed by mm in inches, with the millimetres in brackets"""
    if not _inch() or not text:
        return text

    def one(m):
        v = [float(x) for x in re.split(r" ?[x\u00d7] ?", m[1])]
        return " x ".join(INCH.get() == "wood" and _fraction(x) or _in(x) for x in v) + f" in [{m[1]} mm]"
    text = re.sub(r"(?<![A-Za-z0-9_.\[])(\d+(?:\.\d+)?(?: ?[x\u00d7] ?\d+(?:\.\d+)?)*) mm\b(?![\u00b2\u00b3])", one, str(text))
    return re.sub(r"(?<![A-Za-z0-9_.\[])(\d+(?:\.\d+)?) (k?g)\b(?!/)", lambda m: f"{pounds(float(m[1]) * (1 if m[2] == 'kg' else 0.001))} [{m[0]}]", text)


def pounds(kg):
    """a weight as an inch shop says it: pounds, or ounces under one"""
    lb = kg / 0.45359237          # kg in one pound, exact by definition
    return f"{lb:.3g} lb" if lb >= 1 else f"{16 * lb:.2g} oz" if lb < 1 / 16 else f"{16 * lb:.3g} oz"


def scale_text(s):
    return f"{s:g}:1" if s >= 1 else f"1:{round(1 / s, 2):g}"


# ---------------------------------------------------------------- strokes
class Page:
    """strokes and text in paper millimetres, y down; knows what is already where"""

    def __init__(self, w, h):
        self.w, self.h, self.ops, self.segs, self.boxes, self.lead = w, h, [], [], [], []
        self._arr = np.zeros((0, 4))

    def line(self, pen, pts, block=True):
        pts = [(float(x), float(y)) for x, y in pts]
        self.ops.append(("line", pen, pts))
        if block:
            self.segs += [(*a, *b) for a, b in zip(pts, pts[1:])]

    def circle(self, pen, x, y, r):
        self.ops.append(("circle", pen, x, y, r))
        p = [(x + r * math.cos(t), y + r * math.sin(t)) for t in np.linspace(0, 2 * math.pi, 33)]
        self.segs += [(*a, *b) for a, b in zip(p, p[1:])]

    def fill(self, pts):
        self.ops.append(("fill", [(float(x), float(y)) for x, y in pts]))
        self.segs += [(*a, *b) for a, b in zip(pts, pts[1:] + pts[:1])]

    def text(self, x, y, s, h=TEXT, anchor="start", turn=False, bold=False, grey=0.0, tag=None):
        """(x, y) is the baseline at the anchor; turn: reads upwards; tag: what on the part it speaks of, for sheet_check.py"""
        s = str(s).translate(SAME)
        self.ops.append(("text", float(x), float(y), s, h, anchor, turn, bold, grey, tag or {}))
        self.boxes.append(box(x, y, s, h, anchor, turn, bold))

    def arr(self):
        """the strokes as an array, made again only when one was added"""
        if len(self._arr) != len(self.segs):
            self._arr = np.asarray(self.segs, float).reshape(-1, 4)
        return self._arr

    def cover(self):
        """a function that says for many boxes at once whether anything may lie in them: a summed raster of everything drawn, CELL mm fine. It can say yes
        for a stroke that just misses the box, never no for one that is in it"""
        nx, ny = int(self.w / CELL) + 3, int(self.h / CELL) + 3
        G = np.zeros((ny, nx), np.int32)
        S = self.arr()
        if len(S):
            n = np.maximum(2, np.ceil(np.hypot(S[:, 2] - S[:, 0], S[:, 3] - S[:, 1]) / (CELL / 2)).astype(int) + 1)
            k = np.repeat(np.arange(len(S)), n)
            t = (np.arange(len(k)) - np.repeat(np.cumsum(n) - n, n)) / (n[k] - 1)
            x, y = S[k, 0] + t * (S[k, 2] - S[k, 0]), S[k, 1] + t * (S[k, 3] - S[k, 1])
            G[np.clip((y / CELL).astype(int), 0, ny - 1), np.clip((x / CELL).astype(int), 0, nx - 1)] = 1
        for x0, y0, x1, y1 in self.boxes:
            G[max(0, int(y0 / CELL)):int(y1 / CELL) + 1, max(0, int(x0 / CELL)):int(x1 / CELL) + 1] = 1
        A = np.pad(G.cumsum(0).cumsum(1), ((1, 0), (1, 0)))

        def busy(x0, y0, x1, y1):
            ix = lambda v, hi, up: np.clip(np.floor(np.asarray(v) / CELL).astype(int) + up, 0, hi)
            a, b, c, d = ix(x0, nx, 0), ix(y0, ny, 0), ix(x1, nx, 1), ix(y1, ny, 1)
            return A[d, c] - A[b, c] - A[d, a] + A[b, a] > 0
        return busy

    def hits(self, b, pad=0.6):
        """does anything lie in this box?"""
        x0, y0, x1, y1 = b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad
        if any(x0 < q[2] and q[0] < x1 and y0 < q[3] and q[1] < y1 for q in self.boxes):
            return True
        return bool(len(self.segs)) and bool(cuts(self.arr(), x0, y0, x1, y1).any())


def box(x, y, s, h=TEXT, anchor="start", turn=False, bold=False):
    w = width(s, h, bold)
    a = {"start": 0.0, "middle": w / 2, "end": w}[anchor]
    return (x - 0.74 * h, y + a - w, x + 0.22 * h, y + a) if turn else (x - a, y - 0.74 * h, x - a + w, y + 0.22 * h)


def cuts(S, x0, y0, x1, y1):
    """which segments touch a box (Liang-Barsky)"""
    d = S[:, 2:] - S[:, :2]
    lo, hi = np.zeros(len(S)), np.ones(len(S))
    ok = np.ones(len(S), bool)
    for k, (a, b) in enumerate(((x0, x1), (y0, y1))):
        p, v = S[:, k], d[:, k]
        still = np.abs(v) < 1e-12
        ok &= ~still | ((p > a) & (p < b))
        with np.errstate(divide="ignore", invalid="ignore"):
            t0, t1 = (a - p) / v, (b - p) / v
        lo = np.where(still, lo, np.maximum(lo, np.minimum(t0, t1)))
        hi = np.where(still, hi, np.minimum(hi, np.maximum(t0, t1)))
    return ok & (lo < hi)


def crossing(S, a, b):
    """how many segments the stroke a-b crosses"""
    if not len(S):
        return 0
    S = np.asarray(S, float)
    side = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    A, B = (S[:, 0], S[:, 1]), (S[:, 2], S[:, 3])
    return int(((side(a, b, A) * side(a, b, B) < -1e-9) & (side(A, B, a) * side(A, B, b) < -1e-9)).sum())


def through(B, a, b):
    """does the stroke a-b enter any of these boxes?"""
    if not len(B):
        return False
    lo, hi = np.zeros(len(B)), np.ones(len(B))
    for k in (0, 1):
        v = b[k] - a[k]
        if abs(v) < 1e-12:
            hi = np.where((a[k] > B[:, k]) & (a[k] < B[:, k + 2]), hi, -1.0)
            continue
        t0, t1 = (B[:, k] - a[k]) / v, (B[:, k + 2] - a[k]) / v
        lo, hi = np.maximum(lo, np.minimum(t0, t1)), np.minimum(hi, np.maximum(t0, t1))
    return bool((lo < hi).any())


HEAD = 2.8          # mm, the length of an arrow head


def arrow(pg, x, y, ux, uy, n=HEAD):
    """a filled arrow head with its tip at (x, y), pointing along (ux, uy)"""
    pg.fill([(x, y), (x - ux * n - uy * 0.5, y - uy * n + ux * 0.5), (x - ux * n + uy * 0.5, y - uy * n - ux * 0.5)])


# ---------------------------------------------------------------- reading the part
def _frame(d, u):
    d, u = np.array(d, float), np.array(u, float)
    return {"d": d, "u": u, "x": np.cross(u, d)}


MAIN = {"z": ((0, 0, 1), (0, 1, 0)), "y": ((0, -1, 0), (0, 0, 1)), "x": ((1, 0, 0), (0, 0, 1))}          # seen along this axis
TURNED = {2: ((0, -1, 0), (-1, 0, 0)), 0: ((0, -1, 0), (0, 0, 1)), 1: ((1, 0, 0), (0, 0, 1))}          # round about this axis: lay it flat


def look(shape, hs, main=None):
    """(kind, main view) of a part: "round" (a turned part, laid on its side), "plate" (seen on its face) or "block" """
    bb = shape.bounding_box()
    ext = np.array([bb.size.X, bb.size.Y, bb.size.Z])
    mid = np.array([bb.center().X, bb.center().Y, bb.center().Z])
    flat = int(np.argmin(ext))
    rest = sorted(np.delete(ext, flat))
    if main:
        return ("plate" if ext["xyz".index(main)] <= 0.45 * rest[0] else "block"), _frame(*MAIN[main]), None
    if ext[flat] <= 0.45 * rest[0]:
        return "plate", _frame(*MAIN["xyz"[flat]]), None
    for h in hs:
        ax = int(np.argmax(np.abs(h["axis"])))
        o = [i for i in range(3) if i != ax]
        if h["kind"] == "boss" and abs(h["axis"][ax]) > 0.9999 and max(abs(h["at"][i] - mid[i]) for i in o) < 0.02 and max(abs(ext[i] - h["d"]) for i in o) < 0.02:
            return "round", _frame(*TURNED[ax]), ax
    return "block", _frame(*MAIN["y"]), None


def _flatten(e):
    """one projected edge as points; a circle gets enough of them to print round"""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    kind, c = _gt(e), BRepAdaptor_Curve(e.wrapped)
    a, b = c.FirstParameter(), c.LastParameter()
    n = 2 if kind == "LINE" else 25
    if kind in ("CIRCLE", "ELLIPSE"):          # within 0.007 mm of the curve up to 3.5 mm radius, 0.015 mm at 100 mm
        n = 49 if (c.Circle().Radius() if kind == "CIRCLE" else c.Ellipse().MajorRadius()) < 3.5 else 181
    return [(p.X(), p.Y()) for p in (c.Value(a + (b - a) * i / (n - 1)) for i in range(n))]


def _once(lines):
    """equal strokes only once: a row of holes seen from the side falls on itself"""
    out = {}
    for p, straight in lines:
        m = p[len(p) // 2]
        k = (*sorted(((round(p[0][0], 2), round(p[0][1], 2)), (round(p[-1][0], 2), round(p[-1][1], 2)))), round(m[0], 1) if len(p) > 2 else 0, round(m[1], 1) if len(p) > 2 else 0)
        out.setdefault(k, (p, straight))
    return list(out.values())


def square(V):
    """does this view look along x, y or z?"""
    return max(abs(float(c)) for c in V["d"]) > 0.999


def fits(shape):
    """None when the exact projector can take this part, the axis of a prism with too many edges for it, or "mesh" for the rest (a coil spring)"""
    n = len(shape.edges())
    if n > CROWD:
        return _prism(shape) or "mesh"
    return "mesh" if any(_gt(f) not in ("PLANE", "CYLINDER", "CONE", "SPHERE", "TORUS") for f in shape.faces()) and n < 12 else None


def _project(shape, V, fast=False, hidden=True):
    prism = None if fast else fits(shape)
    if prism in ("x", "y", "z"):
        return _prism_view(shape, V, prism)
    bb = shape.bounding_box()
    picture = not hidden and not fast and (len(shape.edges()) > 120 or any(_gt(f) == "TORUS" for f in shape.faces()))
    if picture and not square(V) and len(shape.edges()) > CROWD:          # every flank of a gear's teeth is made of strips: only its real corners are drawn, or the lines run into a black rim
        v, f = shape.tessellate(0.02, 0.2)
        rims = [[tuple(e.position_at(t)) for t in np.linspace(0, 1, 181)] for e in shape.edges() if _gt(e) == "CIRCLE" and e.length > math.pi * e.radius]          # where a rounded floor begins: without it a recess looks flat
        out, _, _, k = _strokes([([tuple(p) for p in v], f, False)], V["d"], V["u"], 2000.0, rims)
        vis, hid = [[(a / k, -b / k), (c / k, -e / k)] for a, b, c, e in out[False]], []
        return _lined_up(bb, V, vis, hid, [])
    if fast or prism or (picture and not square(V)):          # the small picture carries no size: a fine mesh draws it in a tenth of the time
        vis, hid = _project_poly_dir(shape, V["d"], V["u"], 0.4 if fast else 0.02)
    else:
        _safe_analytic()
        c = bb.center()
        o = V["d"] * 1e4 + np.array([c.X, c.Y, c.Z])
        vis, hid = shape.project_to_viewport(tuple(o), tuple(V["u"]), (c.X, c.Y, c.Z))
    lines, hid = _once([(_flatten(e), _gt(e) == "LINE") for e in vis]), [p for p, _ in _once([(_flatten(e), False) for e in hid])] if hidden else []
    return _lined_up(bb, V, [p for p, _ in lines], hid, [straight for _, straight in lines])


def _lined_up(bb, V, vis, hid, straight):
    """(seen lines, hidden lines, the straight ones of the first), in the part's own places"""
    # where the projector puts its origin is its own business: line the picture up with the solid's own corners
    C = np.array([[x, y, z] for x in (bb.min.X, bb.max.X) for y in (bb.min.Y, bb.max.Y) for z in (bb.min.Z, bb.max.Z)])
    b = _bounds(vis + hid)
    sx, sy = (C @ V["x"]).min() - b[0], (C @ V["u"]).min() - b[1]
    mv = lambda ps: [[(x + sx, y + sy) for x, y in p] for p in ps]
    vis = mv(vis)
    return vis, mv(hid), [p for p, s in zip(vis, straight) if s]


CROWD = 300          # edges: past this the exact projector takes a minute (a gear pair: 55 s), and every tooth flank would be a line


def _prism(shape):
    """"x", "y" or "z" when every wall of a part with very many edges runs along that axis (a gear), else None"""
    fs = [f.normal_at() for f in shape.faces() if _gt(f) == "PLANE"]
    N = np.abs([[n.X, n.Y, n.Z] for n in fs])
    for k in range(3):
        if len(N) and ((N[:, k] > 0.9999) | (N[:, k] < 1e-4)).all() and all(_gt(f) in ("PLANE", "CYLINDER") for f in shape.faces()):
            return "xyz"[k]
    return None


def _prism_view(shape, V, axis):
    """a prism's outline in this view: its end face, and the silhouette of the whole when it is seen from the side or at an angle"""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    k = "xyz".index(axis)
    bb = shape.bounding_box()
    lo, hi = np.array([bb.min.X, bb.min.Y, bb.min.Z])[k], np.array([bb.max.X, bb.max.Y, bb.max.Z])[k]
    near = V["d"][k] >= 0
    ends = {}
    for f in shape.faces():
        c = np.array([f.center().X, f.center().Y, f.center().Z])[k]
        n = f.normal_at()
        if abs([n.X, n.Y, n.Z][k]) > 0.9999:
            ends.setdefault("hi" if abs(c - hi) < abs(c - lo) else "lo", []).append(f)
    face = ends["hi" if near else "lo"][0]
    if abs(V["d"][k]) < 1e-6:
        C = np.array([[x, y, z] for x in (bb.min.X, bb.max.X) for y in (bb.min.Y, bb.max.Y) for z in (bb.min.Z, bb.max.Z)])
        x0, x1, y0, y1 = (C @ V["x"]).min(), (C @ V["x"]).max(), (C @ V["u"]).min(), (C @ V["u"]).max()
        box_ = [[(x0, y0), (x1, y0)], [(x1, y0), (x1, y1)], [(x1, y1), (x0, y1)], [(x0, y1), (x0, y0)]]
        return box_, [], box_
    rings = [_ring(face.outer_wire(), V)] + [_ring(w, V) for w in face.inner_wires()]
    rings = [r + r[:1] for r in rings]
    if abs(V["d"][k]) > 0.9999:
        return rings, [], [r[i:i + 2] for r in rings for i in range(len(r) - 1)]
    ax = np.zeros(3)
    ax[k] = (lo - hi) if near else (hi - lo)
    dx, dy = float(ax @ V["x"]), float(ax @ V["u"])
    out = rings[0]
    quads = [Polygon([a, b, (b[0] + dx, b[1] + dy), (a[0] + dx, a[1] + dy)]).buffer(1e-4) for a, b in zip(out, out[1:]) if math.dist(a, b) > 1e-6]
    whole = unary_union([Polygon(out).buffer(0), *quads])
    return [*rings, list(whole.exterior.coords)], [], []


def _cut(shape, V, mid):
    """the half of the part behind the plane through its middle facing the viewer, and the cut faces as polygons in the view"""
    from build123d import Box, Plane, Vector
    from shapely.geometry import Polygon
    bb = shape.bounding_box()
    big = 4 * max(bb.size.X, bb.size.Y, bb.size.Z)
    pl = Plane(origin=Vector(*mid), x_dir=Vector(*V["x"]), z_dir=Vector(*V["d"]))
    half = shape - pl * Box(big, big, big).translate((0, 0, big / 2))
    out = []
    for f in half.faces():
        n, c = f.normal_at(), f.center()
        if _gt(f) == "PLANE" and np.dot([n.X, n.Y, n.Z], V["d"]) > 0.9999 and abs(np.dot(np.array([c.X, c.Y, c.Z]) - mid, V["d"])) < 1e-3:
            out.append(Polygon(_ring(f.outer_wire(), V), [_ring(w, V) for w in f.inner_wires()]).buffer(0))
    return half, out


def _ring(w, V):
    pts = []
    from build123d import Edge
    from OCP.BRepTools import BRepTools_WireExplorer
    x = BRepTools_WireExplorer(w.wrapped)          # in order, in one pass: order_edges compares every edge with every other (20 s for a gear)
    while x.More():
        e = Edge(x.Current())
        x.Next()
        n = 2 if _gt(e) == "LINE" else 97
        q = [(float(np.dot([p.X, p.Y, p.Z], V["x"])), float(np.dot([p.X, p.Y, p.Z], V["u"]))) for p in (e.position_at(i / (n - 1)) for i in range(n))]
        if pts and math.dist(pts[-1], q[-1]) < math.dist(pts[-1], q[0]):
            q.reverse()
        elif len(pts) and pts is not None and len(pts) <= 25 and math.dist(pts[0], q[0]) < 1e-6 < math.dist(pts[-1], q[0]):
            pts.reverse()
        pts += q
    return pts


class View:
    """one projection: its strokes, the sizes that go round it, and where it stands on the page"""

    def __init__(self, name, V, vis, hid, straight, section=None):
        self.name, self.V, self.vis, self.hid, self.straight, self.section = name, V, vis, hid, straight, section
        self.b = _bounds(vis + hid)
        self.label, self.points = name, None
        self.dims, self.linked = [], {}          # linked is shared by the views of one sheet: a place fixed in one view is fixed in all
        self.threads = []          # (centre, radius, half its length along the axis, or None when seen end on): the thin lines of a thread
        self.bored = False          # cut open along a bore: a turned part's view, with its diameters on it
        self.axes, self.off = [], {}          # off: a side whose dimensions start further out, to leave room for a datum

    def flat(self, P):
        return float(np.dot(P, self.V["x"])), float(np.dot(P, self.V["u"]))

    def at(self, x, y):
        return self.px + (x - self.b[0]) * self.s, self.py + (self.b[3] - y) * self.s

    # sizes ------------------------------------------------------
    def _axis(self, way):
        w = self.V["x" if way == "h" else "u"]
        k = int(np.argmax(np.abs(w)))
        return k, float(np.sign(w[k]))

    def _root(self, way, c):
        ax, sg = self._axis(way)
        g, k = self.linked.setdefault(ax, {}), round(c * sg, 2)
        k = next((q for q in g if abs(q - k) < 0.015), k)
        g.setdefault(k, k)
        while g[k] != k:
            k = g[k]
        return k

    def join(self, way, a, b):
        """True when this size fixes something that was still loose"""
        x, y = self._root(way, a), self._root(way, b)
        self.linked[self._axis(way)[0]][x] = y
        return x != y

    def add(self, way, a, b, text, pa=None, pb=None, side=None, ref=False, basic=False, marks=None):
        """a size between two places along "h" or "v"; pa, pb: the point each extension line starts from, across the other direction; marks: every place an even row passes"""
        k, sg = self._axis(way)
        tag = {"size": " ".join(["xyz"[k], *(f"{c * sg + 0.0:.3f}" for c in marks or (a, b))])}
        if a > b:
            a, b, pa, pb = b, a, pb, pa
        self.dims.append({"way": way, "a": a, "b": b, "text": f"({text})" if ref else text, "pa": pa, "pb": pb, "side": side, "basic": basic, "tag": tag})

    def reach(self, way, c, side):
        """how near to this side of the view the part's own edges come at coordinate c: an extension line starts there"""
        k, o = (0, 1) if way == "h" else (1, 0)
        if self.points is None:
            self.points = np.array([p for pl in self.vis for p in pl], float).reshape(-1, 2)
        v = self.points[np.abs(self.points[:, k] - c) < 0.02, o]
        if not len(v):          # nothing to be seen there: a hidden edge has to do
            v = np.array([p[o] for pl in self.hid for p in pl if abs(p[k] - c) < 0.02], float)
        if not len(v):
            return None
        return float(v.min() if side in ("bottom", "left") else v.max())

    def _cost(self, d, n, own=True):
        """how far this size's extension lines run over the part when it stands on side n"""
        lo, hi = (self.b[1], self.b[3]) if d["way"] == "h" else (self.b[0], self.b[2])
        far = 0.0
        for c, p in ((d["a"], d["pa"]), (d["b"], d["pb"])):
            r = p if p is not None and own else self.reach(d["way"], c, n)
            r = (lo + hi) / 2 if r is None else r
            far += (r - lo) if n in ("bottom", "left") else (hi - r)
        return far

    def sides(self, d):
        """the sides this size could stand on, best first: the one whose extension lines cross least of the part"""
        names = ("bottom", "top") if d["way"] == "h" else ("left", "right")
        if d.get("away"):
            return [d["away"]]
        cost = [self._cost(d, n) for n in names]
        order = [names[0], names[1]] if cost[0] <= cost[1] + 1e-6 else [names[1], names[0]]
        if d["side"] in names:
            order.sort(key=lambda n: n != d["side"])
        return order

    def plan(self, s, banned=()):
        """give every size a side and a tier at this scale, and move one whose text would stand on a longer size's extension line to the free side. -> room needed on each side, mm"""
        for d in self.dims:
            d["away"] = None
        need = self._tiers(s, banned)
        for d in [d for d in self.dims if d["way"] == "v" and not d["inside"] and self._struck(d)]:
            was, d["away"] = self.need, {"left": "right", "right": "left"}[d["on"]]
            if d["away"] in banned or abs(self._cost(d, "left", False) - self._cost(d, "right", False)) > 0.02:          # its own extension lines would run across the part
                d["away"] = None
                continue
            need = self._tiers(s, banned)
            if self._struck(d):
                d["away"] = None
                need = self._tiers(s, banned)
        return need

    def _struck(self, d):
        """does a longer size's extension line run through this one's text, which stands past its end?"""
        a, b = d["a"] * self.s, d["b"] * self.s
        lo, hi = (b + 4, b + 4 + d["room"]) if d["tail"] > 0 else (a - 4 - d["room"], a - 4)
        return any(o["on"] == d["on"] and o["way"] == d["way"] and o["tier"] > d["tier"] and any(lo < o[k] * self.s < hi for k in "ab") for o in self.dims if o is not d)

    def _tiers(self, s, banned):
        self.s, used, need = s, {}, {"bottom": 4.0, "top": 5.0, "left": 4.0, "right": 4.0, **{k: v - 3.0 for k, v in self.off.items()}}
        for d in sorted(self.dims, key=lambda d: d["b"] - d["a"]):
            n = next((q for q in self.sides(d) if q not in banned), self.sides(d)[0])
            a, b = d["a"] * s, d["b"] * s
            pad = 4.4 if d.get("basic") else 2.4
            w = width(d["text"]) + pad
            d["inside"] = w + 2 * HEAD <= b - a          # between the arrow heads, not over them
            d["upright"] = d["way"] == "v" and not d["inside"] and width(d["text"]) <= UPRIGHT          # a lone 8 lying on its side reads as a sign
            d["room"] = w = 0.96 * TEXT + pad if d["upright"] else w
            d["arrows_in"] = b - a >= 8.0
            first, last = ((self.b[0], self.b[2]) if d["way"] == "h" else (self.b[1], self.b[3]))
            inward = (1 if d["a"] + d["b"] < first + last else -1) * (-1 if d["way"] == "h" and getattr(self, "flip", False) else 1)          # short text goes towards the middle: past the corner stand the other direction's sizes

            def span(tail):
                out = 0.0 if d["inside"] else w + 4.0
                arrows = 0 if d["arrows_in"] else 5
                return a - (out if out and tail < 0 else arrows), b + (out if out and tail > 0 else arrows)
            gap = -0.05 if d["inside"] else 3.0          # a text that hangs out past its size keeps clear of the next one, or "170" and "15" read as one number
            free = lambda q, t: not any(q[0] < o[1] + max(gap, o[2]) and o[0] - max(gap, o[2]) < q[1] for o in used.get((n, t), []))
            fits_ = lambda q: q[0] >= first * s - 0.1 and q[1] <= last * s + 0.1
            t = 0
            while True:
                d["tail"] = next((k for k in (inward, -inward) if free(span(k), t) and (k == inward or fits_(span(k)))), None)
                if d["tail"]:
                    break
                t += 1
            lo, hi = span(d["tail"])
            used.setdefault((n, t), []).append((lo, hi, gap))
            d["on"], d["tier"] = n, t
            need[n] = max(need[n], self.off.get(n, 9.0) + TIER * t + (5.5 if n in ("top", "left") else 2.5))
            over = ("left", "right") if d["way"] == "h" else ("bottom", "top")
            need[over[0]] = max(need[over[0]], first * s - lo + 1)
            need[over[1]] = max(need[over[1]], hi - last * s + 1)
        self.low = need["bottom"]
        need["bottom"] += NAME          # the view's name stands under its sizes
        self.need = need
        return need

    # strokes ----------------------------------------------------
    def draw(self, pg):
        from shapely.geometry import LineString
        for pl in self.hid:
            pg.line("h", [self.at(*p) for p in pl])
        if self.section:
            x0, y0, x1, y1 = self.b
            step = 2.6 / self.s * math.sqrt(2)
            k = y0 - (x1 - x0)
            while k < y1:
                ln = LineString([(x0 - 1, k - 1), (x1 + 1, k + (x1 - x0) + 1)])
                for poly in self.section:
                    g = poly.intersection(ln)
                    for q in getattr(g, "geoms", [g]):
                        if q.geom_type == "LineString" and q.length > 0.2 / self.s:
                            pg.line("x", [self.at(*p) for p in q.coords])
                k += step
        for pl in self.vis:
            pg.line("v", [self.at(*p) for p in pl])
        for a, b, out in getattr(self, "zones", []):          # the stretch of a surface a note speaks of: a thick dash-dot line beside it (ISO 128-2, line 04.2)
            n = np.array([float(out @ self.V["x"]), -float(out @ self.V["u"])]) * 1.3
            pg.line("z", [tuple(np.array(self.at(*self.flat(P))) + n) for P in (a, b)])
        for c, r, half in self.threads:
            if half is None:
                x, y = self.at(*c)
                pg.line("d", [(x + r * self.s * math.cos(a), y + r * self.s * math.sin(a)) for a in np.linspace(math.radians(10), math.radians(280), 40)])
                continue
            n = half / np.linalg.norm(half)
            for sg in (r, -r):
                o = np.array([-n[1], n[0]]) * sg
                pg.line("d", [self.at(*(np.array(c) - half + o)), self.at(*(np.array(c) + half + o))])
        for x0, y0, x1, y1 in self.axes:          # centre lines run 3 mm past the part
            a, b = self.at(x0, y0), self.at(x1, y1)
            n = math.dist(a, b) or 1.0
            k = 1.5 if getattr(self, "table", None) else getattr(self, "over", 3.0) if abs(a[0] - b[0]) < 1e-6 or getattr(self, "table", None) else 3.0
            ux, uy = (b[0] - a[0]) / n * k, (b[1] - a[1]) / n * k
            pg.line("c", [(a[0] - ux, a[1] - uy), (b[0] + ux, b[1] + uy)])

    def size_lines(self, pg):
        ok, texts, lines = True, [], []
        for d in sorted(self.dims, key=lambda d: d["tier"]):
            h, n = d["way"] == "h", d["on"]
            lo, hi = (self.b[1], self.b[3]) if h else (self.b[0], self.b[2])
            off = self.off.get(n, 9.0) + TIER * d["tier"]
            edge = {"bottom": lambda: self.at(0, lo)[1] + off, "top": lambda: self.at(0, hi)[1] - off, "left": lambda: self.at(lo, 0)[0] - off, "right": lambda: self.at(hi, 0)[0] + off}[n]()
            ends = []
            for c, p in ((d["a"], d["pa"]), (d["b"], d["pb"])):
                r = p if p is not None and not d.get("away") else self.reach(d["way"], c, n)
                r = (lo if n in ("bottom", "left") else hi) if r is None else r
                q = self.at(c, r) if h else self.at(r, c)
                sg = 1 if edge > (q[1] if h else q[0]) else -1
                ends.append(q[0] if h else q[1])
                lines.append([(q[0], q[1] + sg), (q[0], edge + sg * 1.5)] if h else [(q[0] + sg, q[1]), (edge + sg * 1.5, q[1])])
            a, b = min(ends), max(ends)
            pt = (lambda t: (t, edge)) if h else (lambda t: (edge, t))
            u = (1, 0) if h else (0, 1)
            tail = d["tail"] if h else -d["tail"]          # y runs down the page
            w = d["room"]
            span = [a, b]
            if d["arrows_in"]:
                arrow(pg, *pt(a), -u[0], -u[1]), arrow(pg, *pt(b), u[0], u[1])
            else:
                arrow(pg, *pt(a), *u), arrow(pg, *pt(b), -u[0], -u[1])
                span = [a - 5, b + 5]
            if not d["inside"]:
                span = [span[0], b + w + 4] if tail > 0 else [a - w - 4, span[1]]
            pg.line("d", [pt(span[0]), pt(span[1])])
            pg.lead.append((*pt(span[0]), *pt(span[1])))
            texts.append((d, h, edge, a, b, w, tail))
        words = []
        for d, h, edge, a, b, w, tail in texts:          # after every line is down, so that each text can keep clear of all of them
            spots = [a + (b - a) * k for k in (0.5, 0.4, 0.6, 0.33, 0.67, 0.25, 0.75)] + [a + w / 2, b - w / 2] if d["inside"] else [b + 4 + w / 2 if tail > 0 else a - 4 - w / 2]
            up = 2.1 if d.get("basic") else 1.5
            spots = [(m, edge - up) if h else (edge - up, m + 0.26 * TEXT if d["upright"] else m) for m in spots if not d["inside"] or a + w / 2 - 0.01 <= m <= b - w / 2 + 0.01]
            how = ("end", False) if d["upright"] else ("middle", not h)
            clear = [q for q in spots if not pg.hits(box(*q, d["text"], TEXT, *how), 0.15)]
            E = np.asarray(lines, float).reshape(-1, 4)
            best = next((q for q in clear if not cuts(E, *box(*q, d["text"], TEXT, *how)).any()), None)
            ok = ok and bool(clear)
            pg.text(*(best or (clear or spots)[0]), d["text"], TEXT, *how, tag=d["tag"])
            if d.get("basic"):          # an exact size in a box: the frame on the feature gives the tolerance (ASME Y14.5)
                x0, y0, x1, y1 = pg.boxes[-1]
                x0, y0, x1, y1 = (x0 - 0.9, edge - 5.6, x1 + 0.9, edge - 1.3) if h else (x0 - 0.9, y0 - 0.7, edge - 1.3, y1 + 0.1) if d["upright"] else (edge - 5.6, y0 - 0.9, edge - 1.3, y1 + 0.9)
                pg.line("f", [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])
                pg.boxes[-1] = (x0, y0, x1, y1)
            words.append(pg.boxes[-1])
        for (x0, y0), (x1, y1) in lines:          # where a size stands in the way, its extension line is interrupted (ISO 129-1)
            k = 1 if x0 == x1 else 0
            lo, hi = sorted(((x0, y0)[k], (x1, y1)[k]))
            gaps = sorted((b[k] - 0.8, b[k + 2] + 0.8) for b in words if b[1 - k] - 0.4 < (x0, y0)[1 - k] < b[3 - k] + 0.4)
            for g0, g1 in [*gaps, (hi, hi)]:
                if min(g0, hi) - lo > 0.3:
                    pg.line("d", [(x0, lo), (x0, min(g0, hi))] if k else [(lo, y0), (min(g0, hi), y0)])
                lo = max(lo, g1)
        return ok


# ---------------------------------------------------------------- what has to be said
def _stacks(hs, shape):
    """holes on one axis that open into each other are one hole with steps: {"at", "axis", "d" (the smallest), "len" (all of it), "through", "steps": [(d, length, at an end)]}"""
    from OCP.gp import gp_Pnt
    lines = {}
    for h in hs:
        ax, at = np.array(h["axis"]), np.array(h["at"])
        m = float(at @ ax)
        foot = at - m * ax
        key = next((k for k in lines if np.linalg.norm(np.array(k) - foot) < 0.03), tuple(foot))
        lines.setdefault(key, []).append((m - h["len"] / 2, m + h["len"] / 2, h))
    out = []
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON
    solids = [BRepClass3d_SolidClassifier(s.wrapped) for s in shape.solids()]          # one for all holes: making it is what takes time

    def inside(s, q):
        s.Perform(gp_Pnt(*map(float, q)), 1e-6)
        return s.State() in (TopAbs_IN, TopAbs_ON)

    def metal(h, end, sign):          # past the end of a hole, near its wall: inside a counterbore or outside the part there is air
        ax = np.array(h["axis"])
        n = np.cross(ax, [0.0, 0.0, 1.0] if abs(ax[2]) < 0.9 else [1.0, 0.0, 0.0])
        q = np.array(h["at"]) + ax * (end - float(np.array(h["at"]) @ ax) + sign * 0.05)
        return any(inside(s, q + f * n * h["d"] / 2) for s in solids for f in (0.0, 0.85))
    cones = [(c, [(np.array(P), r) for P, r in c["rims"]]) for c in SC.faces(shape) if c["kind"] == "CONE"] if any(_gt(f) == "CONE" for f in shape.faces()) else []
    floors = [f for f in SC.faces(shape) if f["kind"] == "TORUS"] if any(_gt(f) == "TORUS" for f in shape.faces()) else []
    for runs in lines.values():
        for n, (a, b, h) in enumerate(runs):          # a recess with a rounded floor is as deep as its floor, not as its straight wall
            ax = np.array(h["axis"])
            for f in floors:
                at = float(f["p"] @ ax)
                if np.linalg.norm(np.cross(f["p"] - np.array(h["at"]), ax)) < 0.03 and abs(f["R"] + f["r"] - h["d"] / 2) < 0.02:
                    a, b = (at - f["r"], b) if abs(at - a) < 0.02 else (a, at + f["r"]) if abs(at - b) < 0.02 else (a, b)
            runs[n] = (a, b, h)
        runs.sort(key=lambda r: r[:2])
        pack = [[runs[0]]]
        for r in runs[1:]:
            (pack[-1].append(r) if r[0] <= max(q[1] for q in pack[-1]) + 0.1 else pack.append([r]))
        for p in pack:
            lo, hi = min(r[0] for r in p), max(r[1] for r in p)
            steps = {}
            for a, b, h in p:
                k = round(h["d"], 2)
                was = next((q for q in steps.setdefault(k, []) if a <= q[1] + 0.1 and b >= q[0] - 0.1), None)          # the same width again at the other end is a second recess, not one hole between the two
                if was:
                    was[:] = [min(a, was[0]), max(b, was[1])]
                else:
                    steps[k].append([a, b])
            h0 = min(p, key=lambda r: r[2]["d"])[2]
            ends = [metal(next(r[2] for r in p if r[i] == e), e, sg) for i, e, sg in ((0, lo, -1), (1, hi, 1))]
            ax = np.array(h0["axis"])
            at = np.array(h0["at"]) + ax * ((lo + hi) / 2 - float(np.array(h0["at"]) @ ax))
            sunk = None
            for c, rims in cones:          # a countersink: a cone that opens from one end of the hole
                (P, r), (Q, R_) = sorted(rims, key=lambda q: q[1])
                deep = abs(float((Q - P) @ ax))
                if float(np.linalg.norm(np.cross(P - at, ax))) < 0.03 and abs(float(c["n"] @ ax)) > 0.9999 and any(abs(r - h["d"] / 2) < 0.02 for _, _, h in p) and min(abs(float(P @ ax) - e) for e in (lo, hi)) < 0.05 and deep > 0.35 * R_ and R_ > r:
                    sunk = (2 * R_, 2 * math.degrees(math.atan2(R_ - r, deep)))
                    lo, hi = min(lo, float(Q @ ax)), max(hi, float(Q @ ax))
            out.append({"at": at, "axis": h0["axis"], "sunk": sunk, "d": h0["d"], "len": hi - lo, "through": not any(ends), "steps": [(d, b - a, a < lo + 0.02 or b > hi - 0.02) for d, rs in sorted(steps.items()) for a, b in sorted(rs)]})
    if WOOD.get():
        for h in out:
            if h["through"] and len(h["steps"]) == 2 and h["steps"][1][2]:
                h["left"] = h["len"] - h["steps"][1][1]
    return out


def _groups(stacks):
    """equal holes, as one note each"""
    out = {}
    for h in stacks:
        out.setdefault((h["through"], tuple(round(c, 1) for c in h["sunk"] or ()), *((round(d, 2), round(h["left"] if "left" in h else n, 1)) for d, n, _ in h["steps"])), []).append(h)
    return list(out.values())


def _ring_of(pts):
    """(centre x, y, radius) when three or more holes stand evenly on a circle"""
    if len(pts) < 3:
        return None
    P = np.array(pts)
    c = P.mean(0)
    r = np.hypot(*(P - c).T)
    a = np.sort(np.arctan2(*(P - c).T[::-1]))
    gap = np.diff(np.r_[a, a[0] + 2 * math.pi])
    return (float(c[0]), float(c[1]), float(r.mean())) if np.ptp(r) < 0.02 and np.ptp(gap) < 0.01 else None


def _thread(name):
    m = re.match(r"M(\d+)$", name)
    return f"{name} \u00d7 {COARSE[int(m[1])]:g}" if m and int(m[1]) in COARSE else name


def _minor(name):
    """the diameter at the root of an outside thread, for the two thin lines (M: ISO 68-1, d - 1.2269 P; Tr: d - P)"""
    d = float(re.search(r"\d+(?:\.\d+)?", name)[0])
    p = re.search(r"[x\u00d7] ?(\d+(?:\.\d+)?)", name)
    p = float(p[1]) if p else COARSE.get(int(d), 0.16 * d)
    return d - 1.2269 * p if name[0] == "M" else d - p


def _drill(name):
    """the tap drill of a metric thread, as "drill \u00d85"; a trapezoidal thread is bored to the same"""
    m = re.match(r"(?:M|Tr)(\d+)(?: \u00d7 ([\d.]+))?$", name)
    p = (float(m[2]) if m[2] else COARSE.get(int(m[1]))) if m else None
    if p and name[0] == "M" and p == COARSE.get(int(m[1])) and int(m[1]) in TAP_DRILL:
        return f"drill \u00d8{TAP_DRILL[int(m[1])]:g}{' mm' if _inch() else ''}"          # the size a drill is sold in, as the notes say it
    return f"{'drill' if name[0] == 'M' else 'bore'} \u00d8{size(int(m[1]) - p)}" if p else ""


def _chamfers(shape):
    """[{size, angle, axis, out, big, small}] of every bevelled round edge: out: on the outside; big and small: (place along the axis, radius) of its two rims"""
    out = []
    for f in shape.faces():
        if _gt(f) != "CONE":
            continue
        es = [(e.arc_center, e.radius) for e in f.edges() if _gt(e) == "CIRCLE"]
        if len(es) < 2:
            continue
        (c0, r0), (c1, r1) = max(es, key=lambda q: q[1]), min(es, key=lambda q: q[1])
        P, Q = np.array([c0.X, c0.Y, c0.Z]), np.array([c1.X, c1.Y, c1.Z])
        h = float(np.linalg.norm(P - Q))
        if h < 1e-6 or r0 - r1 < 1e-6 or h > 0.35 * r0:
            continue
        q = f.position_at(0.5, 0.5)
        n = f.normal_at(q)
        away = np.array([q.X, q.Y, q.Z]) - P
        ax = (Q - P) / h
        away -= ax * (away @ ax)
        outside = float(away @ np.array([n.X, n.Y, n.Z])) > 0
        out.append({"size": h, "angle": math.degrees(math.atan2(r0 - r1, h)), "axis": ax, "out": outside, "big": (P, r0), "small": (Q, r1)})
    return out


def limit(v):
    """a limit of size from its nominal, to a thousandth of a millimetre: "+0.021" """
    mm = f"{v:+.3f}".rstrip("0").rstrip(".") if abs(v) > 5e-4 else "0"
    return f"{v / 25.4:+.4f} [{mm}]" if _inch() and mm != "0" else mm


def _hole_note(group, places, spec, tapped):
    """what to make, in the order it is made; a second line for the steps of a bore. places: how many of them are seen apart (the rest stand behind)"""
    text, sunk = _hole_words(group, places, spec, tapped), group[0].get("sunk")
    return text + (f"\ncountersink \u00d8{size(sunk[0])} \u00d7 {sunk[1]:.0f}\u00b0" if sunk else "")


def full_thread(name, deep):
    """mm of full thread in a blind hole drilled this deep, to the half millimetre below: a form C tap, the one for blind holes, cuts no full thread over its first 2 to 3 pitches
    (https://voelkel.com/en/blog/form-b-or-form-c-machine-taps, read 2 Jan 2027), and one more pitch is clearance (ours). None: no coarse metric thread, or under one diameter would be left"""
    m = re.match(r"M(\d+)$", name)
    p = COARSE.get(int(m[1])) if m else None
    full = math.floor(2 * (deep - 4 * p) + 1e-6) / 2 if p else 0
    return full if m and full >= int(m[1]) else None


def _hole_words(group, places, spec, tapped):
    h = group[0]
    n = f"{places}\u00d7 " if places > 1 else ""
    both = (", both faces" if h["d"] > 2 * h["len"] and not h["through"] else ", at both ends") if len(group) == 2 * places else f", {len(group)} in all" if len(group) > places else ""
    how = "through" if h["through"] else f"{size(h['len'])} deep"
    sep = " " if h["through"] else ", "
    if tapped:
        drill = _drill(tapped)
        if not h["through"] and drill:          # the depth drawn is the drill's: a tap never cuts a full thread to the bottom
            full = full_thread(tapped, h["len"])
            return f"{n}{_thread(tapped)} tapped{f', full thread {size(full)} deep' if full else ''}{both}\n{drill}, {how}"
        return f"{n}{_thread(tapped)} tapped, {how}{both}" + (f"\n{drill}" if drill else "")
    lo, hi = (spec or {}).get("size_tol", [0.0, 0.0])
    # a fit is given to a thousandth
    sign = lambda v: limit(v)
    tol = f"{' ' + spec['class'] if spec.get('class') else ''} {sign(hi)}/{sign(lo)}" if lo or hi else ""
    text = f"{n}\u00d8{size(h['d'])}{tol}{sep}{how}{both}"
    steps = h["steps"][1:]
    if "left" in h:
        return f"{text}\ncounterbore \u00d8{size(steps[0][0])},\n{size(h['left'])} of wood left under the head"
    if len(steps) == 1 and steps[0][2]:
        return f"{text}\ncounterbore \u00d8{size(steps[0][0])}, {size(steps[0][1])} deep"
    if len(steps) == 2 and steps[0][2] and steps[1][2] and steps[0][0] == steps[1][0] and abs(steps[0][1] - steps[1][1]) < 0.01:
        return f"{text}\ncounterbore \u00d8{size(steps[0][0])}, {size(steps[0][1])} deep, both faces"
    if steps:
        seat = (spec or {}).get("_seat") or (0, "", "")          # a bearing's seat among the steps: its own limits and finish
        text += "\n" + ", ".join(f"\u00d8{size(d)} {seat[1] + ' ' if abs(d - seat[0]) < 0.02 else ''}{'by ' + size(k) + ' deep' if end else 'groove ' + size(k) + ' wide'}" for d, k, end in steps) + (f"\n{seat[2]} in the seat" if seat[2] else "")
    return text


def _hole_tag(v, g):
    """what a hole note speaks of: every one of its holes, and the circle they stand on"""
    tag = {"holes": SC.tag(g[0]["axis"], [h["at"] for h in g])}
    pts = [v.flat(h["at"]) for h in g]
    ring = next((r for r in getattr(v, "ring", []) if all(abs(math.dist(p, r[:2]) - r[2]) < 0.03 for p in pts)), None)
    if ring:
        c = ring[0] * v.V["x"] + ring[1] * v.V["u"] + np.dot(g[0]["at"], v.V["d"]) * v.V["d"]
        tag["ring"] = " ".join(f"{q + 0.0:.3f}" for q in (*c, 2 * ring[2]))
    return tag


def _arc_note(v, r, at):
    """(what a radius note says, what it stands on). Equal arcs whose middles stand evenly round a circle, as the finger scallops of a knob do, say so and need no places of their own"""
    mid = [c for n, (_, c, _) in enumerate(at) if not any(math.dist(c, q[1]) < 0.03 for q in at[:n])]
    ring = _ring_of(mid) if len(mid) not in (0, 4) else None          # four may be the corners of a square
    tag = {"arcs": SC.tag(v.V["d"], [p for _, _, p in at]), **({"sheet": f"{v.bent[r]:g}"} if r in getattr(v, "bent", {}) else {})}          # sheet: the other side of the bend is this much further out
    if not ring or ring[2] < 0.03:
        return f"R{size(r)}", tag
    c = ring[0] * v.V["x"] + ring[1] * v.V["u"] + np.dot(at[0][2], v.V["d"]) * v.V["d"]
    return f"R{size(r)}, equally spaced on \u00d8{size(2 * ring[2])}", {**tag, "ring": " ".join(f"{q + 0.0:.3f}" for q in (*c, 2 * ring[2]))}


def _symbol(pg, kind, x, y):
    """a control-frame symbol centred on (x, y)"""
    if kind == "position":
        pg.circle("f", x, y, 1.3)
        pg.line("f", [(x - 2.1, y), (x + 2.1, y)]), pg.line("f", [(x, y - 2.1), (x, y + 2.1)])
    elif kind == "flatness":
        pg.line("f", [(x - 2.1, y + 1), (x - 0.8, y - 1), (x + 2.1, y - 1), (x + 0.8, y + 1), (x - 2.1, y + 1)])
    elif kind == "runout":          # circular run-out: one arrow
        pg.line("f", [(x - 1.6, y + 1.7), (x + 1.5, y - 1.5)])
        pg.fill([(x + 1.7, y - 1.7), (x + 1.1, y + 0.1), (x - 0.1, y - 1.1)])
    elif kind == "cylindricity":
        pg.circle("f", x, y, 1.05)
        pg.line("f", [(x - 2.2, y + 1.5), (x - 0.6, y - 1.8)]), pg.line("f", [(x + 0.6, y + 1.8), (x + 2.2, y - 1.5)])
    else:
        pg.line("f", [(x - 1.5, y + 1.7), (x - 0.1, y - 1.7)]), pg.line("f", [(x + 0.3, y + 1.7), (x + 1.7, y - 1.7)])


def _id(*what):
    """a short name for a note, the same in every run: its lines carry it, so that a reader knows they belong together"""
    return f"{zlib.crc32(repr(what).encode()):08x}"


class Note:
    """a line of text and the control frames under it, with a leader to one of `targets` (page points on the feature, each with the way out of it)"""

    def __init__(self, text, targets, frames=(), dot=False, tag=None):
        self.text, self.targets, self.frames, self.dot = text, targets, list(frames), dot
        self.tag = {"note": _id(text, tag), **tag} if tag else None
        self.cells = [[6.0] + [max(6.0, width(t) + 2.6 + (4.2 if m else 0)) for t, m in cs] for _, cs in self.frames]
        self.lines = text.split("\n")
        self.w = max([width(t) if t else 0.0 for t in self.lines] + [sum(c) for c in self.cells])
        self.drop = 4.9 * (len(self.lines) - 1)          # the second line stands under the leader's shelf

    def put(self, pg, x, y, right):
        """draw it with its left edge at x and its first line's underline at y; `right`: the leader arrives at the left end"""
        if self.text:
            pg.text(x, y - 1.2, self.lines[0], tag=self.tag)
            for i, t in enumerate(self.lines[1:]):
                pg.text(x, y + 3.9 + 4.9 * i, t, tag=self.tag and {"note": self.tag["note"]})
        for i, ((kind, cs), ws) in enumerate(zip(self.frames, self.cells)):
            top, cx = y + 1.0 + self.drop + 6.0 * i, x
            pg.line("f", [(x, top), (x + sum(ws), top), (x + sum(ws), top + 6), (x, top + 6), (x, top)])
            _symbol(pg, kind, x + 3, top + 3)
            cx += ws[0]
            for (t, m), w in zip(cs, ws[1:]):
                pg.line("f", [(cx, top), (cx, top + 6)])
                pg.text(cx + 1.3, top + 4.25, t)
                if m:
                    pg.circle("f", cx + w - 2.8, top + 3, 1.75)
                    pg.text(cx + w - 2.8, top + 3.9, m, SMALL, "middle")
                cx += w
        if self.text:
            pg.line("d", [(x, y), (x + ((max(map(width, self.lines)) if self.frames else self.w)), y)])

    def place(self, pg, area):
        """the nearest free spot whose leader crosses no leader and no dimension line, and as little else as can be"""
        top = TEXT + 1.6 if self.text else 3.0          # frames alone hang half a frame over the leader
        low = self.drop + 6.0 * len(self.frames) + ((1.0 if self.text else -3.0) if self.frames else 0.6)
        T = np.array(self.targets, float).reshape(-1, 4)
        ang = np.radians(np.arange(0, 360, 10.0))
        ang = ang[np.abs(np.cos(ang)) >= 0.17]
        t, r, a = (q.ravel() for q in np.meshgrid(np.arange(len(T)), np.arange(9.0, 120.0, 3.0), ang, indexing="ij"))
        tx, ty, ux, uy = T[t].T
        ca, sa = np.cos(a), np.sin(a)
        ex, ey, right = tx + r * ca, ty + r * sa, ca > 0
        x = np.where(right, ex + 2.5, ex - 2.5 - self.w)
        ok = ((ux == 0) & (uy == 0) | (ca * ux + sa * uy >= 0.3)) & (x >= area[0]) & (ey - top >= area[1]) & (x + self.w <= area[2]) & (ey + low <= area[3])
        ok[ok] = ~pg.cover()(x[ok] - 1, ey[ok] - top - 1, x[ok] + self.w + 1, ey[ok] + low + 1)
        least = r + 4 * np.abs(np.abs(sa) - 0.7)          # what a place costs before its leader crosses anything
        S, B, L = pg.arr(), np.array(pg.boxes, float).reshape(-1, 4), np.asarray(pg.lead, float).reshape(-1, 4)
        best = None
        near = np.array([-0.8, -0.8, 0.8, 0.8])          # a leader keeps this far from the words of another note
        for i in np.flatnonzero(ok)[np.argsort(least[ok], kind="stable")]:
            if best and least[i] >= best[0]:
                break
            p, q = (tx[i], ty[i]), (ex[i], ey[i])
            if crossing(L, p, q) or through(B + near, p, q):
                continue
            cost = least[i] + 2.0 * crossing(S, (tx[i] + ca[i], ty[i] + sa[i]), q)
            if best is None or cost < best[0]:
                best = (cost, *p, *q, x[i], bool(right[i]), ca[i], sa[i])
        if best is None:
            return False
        _, tx, ty, ex, ey, x, right, ca, sa = best
        end = x if right else x + self.w
        fy = ey
        pg.line("d", [(tx, ty), (ex, fy), (end, fy)])
        pg.lead += [(tx, ty, ex, fy), (ex, fy, end, fy)]
        if self.dot:
            pg.ops.append(("dot", tx, ty, 0.6))
        else:
            arrow(pg, tx, ty, -ca, -sa)
        if self.frames and not self.text:          # the leader meets the first frame half way up
            self.put(pg, x, ey - 4.0, right)
        else:
            self.put(pg, x, ey, right)
        return True


# ---------------------------------------------------------------- the sheet
def _views(shape, hs, kind, V, fast, extra=(), opened=False, drawn=None):
    """the projections this part needs: the main one, and a second or third only when it shows something the main one cannot, or `extra` names it.
    opened: cut the main view through a pocket, so that its floor and walls are seen; drawn: {name: projection} of views made before"""
    drawn = {} if drawn is None else drawn
    bb = shape.bounding_box()
    mid = np.array([bb.center().X, bb.center().Y, bb.center().Z])
    top, right = _frame(V["u"], -V["d"]), _frame(V["x"], V["u"])
    section, body, name = None, shape, "Front"
    inner = [h for h in hs if h["kind"] == "hole" and abs(np.dot(h["axis"], V["x"])) > 0.999 and h["len"] > 0.5 * h["d"]]
    if not fast and (kind != "plate" and inner or opened):
        body, section = _cut(shape, V, mid)
        name = "Section A\u2013A"
    mesh = not fast and fits(shape) == "mesh"
    see = lambda n, *q, **k: drawn.setdefault(n, None) or drawn.__setitem__(n, _project(*q, **k)) or drawn[n]
    out = [View(name, V, *see(name, body, V, fast, hidden=section is None and not mesh), section)]
    out[0].bored = bool(section) and kind != "plate" and bool(inner)
    if mesh:
        out[0].straight = []          # pieces of a curve, not edges
        return out, mid
    end_on = lambda W: any(h["kind"] == "hole" and abs(np.dot(h["axis"], W["d"])) > 0.999 for h in hs)
    want = [(n, W) for n, W in (("Top", top), ("Right side", right)) if end_on(W)]
    if fast:
        want = [("Top", top), ("Right side", right)]
    elif not want and not (kind == "round" and not section):
        want = [("Right side", right)]
    elif kind == "round" and not any(n == "Right side" for n, _ in want):
        want.append(("Right side", right))
    want += [(n, W) for n, W in (("Top", top), ("Right side", right)) if n in extra and n not in [w[0] for w in want]]
    for n, W in want:
        out.append(View(n, W, *see(n, shape, W, fast)))
    return out, mid


def _keyed(shape):
    """bores and shafts that a key seat or a flat opens, which are still measured across"""
    return [{"kind": "round", "at": at, "axis": ax, "d": 2 * r} for at, ax, r in _fillets(shape, math.pi * 1.01, math.pi * 1.999)]


def _across(hs, P, Q):
    """is this size a diameter: of a hole or a boss, or of the circle a set of holes stands on?"""
    mid, v, n = (P + Q) / 2, Q - P, float(np.linalg.norm(Q - P))
    if n < 1e-6:
        return False
    on = lambda h, p: float(np.linalg.norm(np.cross(p - np.array(h["at"]), h["axis"]))) < 0.03
    for h in hs:
        if abs(float(np.dot(v / n, h["axis"]))) < 1e-3 and on(h, mid) and abs(h["d"] - n) < 0.05:
            return True
    ring = [h for h in hs if h["kind"] == "hole" and abs(float(np.dot(v / n, h["axis"]))) < 1e-3]
    return any(on(h, P) for h in ring) and any(on(h, Q) for h in ring) and any(on(h, mid) for h in hs if h["d"] > n)


def _dimension(views, shape, hs, kind, ax, mid, driving, fast, gdt, tapped, threads=None, arcs=()):
    """fill each view with its sizes and centre lines. -> notes as (view, text, hole group, spec)"""
    M = views[0]
    for v in views[1:]:
        v.linked = M.linked
    notes, used = [], []
    disc_ = kind == "plate"
    threads = threads or {}
    thread_of = lambda h: next((t for d_, t in threads.items() if h["kind"] == "boss" and abs(h["d"] - d_) < 0.02), None)
    M.table = []
    full = [h for h in hs if h["kind"] == "hole" and abs(np.dot(h["axis"], M.V["d"])) > 0.999]
    ring_ = abs((M.b[2] - M.b[0]) - (M.b[3] - M.b[1])) < 0.01 * (M.b[2] - M.b[0]) and not any(len(p) == 2 and math.dist(*p) > 0.3 * (M.b[2] - M.b[0]) for p in M.straight)          # a disc
    many = kind == "plate" and not ring_ and not fast and len({tuple(round(c, 1) for c in M.flat(h["at"])) for h in full}) >= MANY and not (gdt or {}).get("holes")
    at_hole = lambda P: any(math.dist(M.flat(P), M.flat(h["at"])) < 0.03 for h in full)
    rounds_ = hs + ([] if fast else _keyed(shape))
    for q in driving or []:          # the generator's own sizes come first
        if q.get("from") is None or q.get("to") is None:
            continue
        P, Q = (np.array(q[k], float) for k in ("from", "to"))
        if q.get("side") == "radius" and any(abs(r - float(q["value"])) < 0.02 for r in arcs) or q.get("side") == "diameter" and _noted(hs, kind, M, mid, P, Q):
            used.append(q.get("label"))          # its own note on the sheet says it, once
            continue
        if many and at_hole(P) and at_hole(Q):
            used.append(q.get("label"))          # the table of holes says it
            continue
        text = _told(q.get("text")) if q.get("text") else (("\u00d8" if q.get("dia") or _across(rounds_, P, Q) or re.match(r"[\u2300\u00d8]", str(q.get("label", ""))) else "") + size(q["value"]))
        for v in views:
            (ax_, ay), (bx, by) = v.flat(P), v.flat(Q)
            dx, dy, off = abs(bx - ax_), abs(by - ay), abs(np.dot(Q - P, v.V["d"]))
            if v is not M and q.get("side") == "diameter" and not disc_ and (kind == "round" or M.bored) and any(abs(h["d"] - float(q["value"])) < 0.05 and abs(np.dot(h["axis"], M.V["x"])) > 0.999 for h in hs):
                continue          # a turned part's diameters stand on the view along its axis
            if off > 0.02 or max(dx, dy) < 0.05 or abs(max(dx, dy) - float(q["value"])) > 0.05 * max(1.0, float(q["value"])):
                continue
            if dx >= dy:
                v.join("h", ax_, bx), v.add("h", ax_, bx, text, ay, by, q.get("side"), basic=q.get("basic", False))
            else:
                v.join("v", ay, by), v.add("v", ay, by, text, ax_, bx, q.get("side"), basic=q.get("basic", False))
            used.append(q.get("label") or text)
            break
    b = shape.bounding_box()
    C = np.array([[x, y, z] for x in (b.min.X, b.max.X) for y in (b.min.Y, b.max.Y) for z in (b.min.Z, b.max.Z)])
    span = lambda a: ((C @ a).min(), (C @ a).max())
    on_axis = lambda h, W: max(abs(np.dot(np.array(h["at"]) - mid, W[k])) for k in ("x", "u")) < 0.02
    face = next((v for v in views if kind == "plate"), None)
    disc = bool(face) and abs((face.b[2] - face.b[0]) - (face.b[3] - face.b[1])) < 0.01 * (face.b[2] - face.b[0]) and not any(len(p) == 2 and math.dist(*p) > 0.3 * (face.b[2] - face.b[0]) for p in face.straight)
    said = lambda v, way, a, b_: any(d["way"] == way and abs(d["a"] - a) < 0.02 and abs(d["b"] - b_) < 0.02 for d in v.dims)

    def overall(way, v, mark=""):
        a, e = span(v.V["x" if way == "h" else "u"])
        if said(v, way, a, e):
            return
        new = v.join(way, a, e)
        if not new and any(d["way"] == way for d in v.dims) and v is not M:
            return
        v.add(way, a, e, mark + size(e - a), ref=not new and not mark)
    shown = lambda a: any(d_way for v in views for d_way in ("h", "v") if abs(np.dot(v.V["x" if d_way == "h" else "u"], a)) > 0.999 and said(v, d_way, *v_span(v, d_way)))
    v_span = lambda v, way: span(v.V["x" if way == "h" else "u"])
    if kind != "round" and not disc:
        overall("h", M), overall("v", M)
    if kind == "round" or M.bored:
        overall("h", M)
        for h in sorted((h for h in hs if (kind == "round" or h["kind"] == "hole") and abs(np.dot(h["axis"], M.V["x"])) > 0.999 and on_axis(h, {"x": M.V["u"], "u": M.V["d"]})), key=lambda h: h["d"]):
            c, r = M.flat(h["at"]), h["d"] / 2
            if not said(M, "v", c[1] - r, c[1] + r):
                x = c[0] + (h["len"] / 2 if c[0] >= (M.b[0] + M.b[2]) / 2 else -h["len"] / 2)
                M.join("v", c[1] - r, c[1] + r)
                M.add("v", c[1] - r, c[1] + r, "\u00d8" + size(h["d"]), x, x)
            if thread_of(h):
                for q in M.dims:
                    if q["way"] == "v" and q["text"] == "\u00d8" + size(h["d"]):
                        q["text"] = _thread(thread_of(h))
    if disc:
        overall("h", M, "\u00d8")
        c = M.flat(mid)
        d = 2 * max(math.dist(p, c) for pl in M.vis for p in pl)          # no tooth of a gear need stand exactly on the axis the box measures along
        if M.dims and M.dims[-1]["text"] == "\u00d8" + size(M.b[2] - M.b[0]) and d < 1.01 * (M.b[2] - M.b[0]):
            M.dims[-1]["text"] = "\u00d8" + size(d)
        M.join("v", *span(M.V["u"]))
    for v in views[1:]:          # depth: once
        way = "h" if v.name == "Right side" else "v"
        if kind != "round" and not shown(M.V["d"]):
            overall(way, v)
    if not fast:
        rounds = _fillets(shape)
        bevels = _chamfers(shape)
        skips = {}
        for v in views:          # where an edge is only the wall of a cross hole or the place a rounded corner begins, its note says it
            sk = ([], [])
            for h in hs:
                a = (abs(np.dot(h["axis"], v.V["x"])), abs(np.dot(h["axis"], v.V["u"])))
                if (h["kind"] == "hole" or kind != "round") and max(a) > 0.999:
                    k = 1 if a[0] > 0.999 else 0
                    c = v.flat(h["at"])[k]
                    sk[k].extend((c - h["d"] / 2, c + h["d"] / 2))
            for at, axis, r in rounds:
                a = (abs(np.dot(axis, v.V["x"])), abs(np.dot(axis, v.V["u"])))
                if max(a) > 0.999:
                    k = 1 if a[0] > 0.999 else 0
                    sk[k].append(v.flat(at)[k])
            for c_ in bevels:          # the rim a bevel leaves on the cylinder: its note gives the size
                P, _r = c_["big"] if c_["out"] else c_["small"]
                for k, e in ((0, "x"), (1, "u")):
                    if abs(np.dot(c_["axis"], v.V[e])) > 0.999:
                        sk[k].append(v.flat(P)[k])
            skips[id(v)] = sk
        for v in views:          # every straight edge that is still loose
            for way, k in (("h", 0), ("v", 1)):
                if kind == "round" and (way == "v" or v is not M) or disc and v is M or M.bored and v is M and way == "v":
                    continue
                if v is not M and (way == "v") == (v.name == "Right side"):
                    continue          # this direction is already on the main view
                cs = []
                skip = skips[id(v)][k]
                for p in v.straight:
                    if abs(p[0][k] - p[1][k]) < 1e-3 and not any(abs(c - p[0][k]) < 0.015 for c in skip) and not any(abs(c - p[0][k]) < 0.015 for c in cs):
                        cs.append(p[0][k])
                cs.sort()
                if len(cs) > 10:
                    continue
                if kind == "round" and M.bored and len(cs) > 2:          # a bored part is measured from the end it is nearer to
                    for c in sorted(cs[1:-1], key=lambda c: min(c - cs[0], cs[-1] - c)):
                        a, e = (cs[0], c) if c - cs[0] <= cs[-1] - c else (c, cs[-1])
                        if v.join(way, a, e):
                            v.add(way, a, e, size(e - a))
                    continue
                for a, e in sorted(zip(cs, cs[1:]), key=lambda q: 0 if kind == "round" or M.bored else round(q[1] - q[0], 2)):          # the thinnest first: a shop wants the thickness of an arm, not what is left beside it
                    if v.join(way, a, e):
                        v.add(way, a, e, size(e - a))
    if many:          # seen from the side, all those holes are a fence of dashes that says nothing the table doesn't; a step or a pocket keeps its lines
        for v in views[1:]:
            k = 1 if abs(np.dot(M.V["d"], v.V["x"])) > 0.999 else 0
            bands = [(v.flat(h["at"])[k] - h["d"] / 2 - 0.02, v.flat(h["at"])[k] + h["d"] / 2 + 0.02) for h in full]
            v.hid = [p for p in v.hid if not any(a <= min(q[k] for q in p) and max(q[k] for q in p) <= b for a, b in bands)]
    for v in views:          # holes: a note on the view that sees them end on, their places from the edges, centre lines on every view
        d = v.V["d"]
        here = [h for h in hs if h["kind"] == "hole" and abs(np.dot(h["axis"], d)) > 0.999]
        if fast:
            continue
        for h in hs:
            c, r = v.flat(h["at"]), h["d"] / 2
            if thread_of(h):
                v.threads.append((c, _minor(_thread(thread_of(h))) / 2, None if abs(np.dot(h["axis"], d)) > 0.999 else np.array([np.dot(h["axis"], v.V["x"]), np.dot(h["axis"], v.V["u"])]) * h["len"] / 2))
            if abs(np.dot(h["axis"], d)) > 0.999:
                v.axes += [(c[0] - r, c[1], c[0] + r, c[1]), (c[0], c[1] - r, c[0], c[1] + r)]
            elif (h["kind"] == "hole" or kind == "round") and not many:
                a = np.array([np.dot(h["axis"], v.V["x"]), np.dot(h["axis"], v.V["u"])]) * h["len"] / 2
                v.axes.append((c[0] - a[0], c[1] - a[1], c[0] + a[0], c[1] + a[1]))
        if disc and v is M:
            v.axes += [(v.b[0], (v.b[1] + v.b[3]) / 2, v.b[2], (v.b[1] + v.b[3]) / 2), ((v.b[0] + v.b[2]) / 2, v.b[1], (v.b[0] + v.b[2]) / 2, v.b[3])]
        v.axes = _longest(v.axes)
        if M.bored and v.name == "Right side":          # the line that says where the section is taken stands in for the centre line under it
            c = v.flat(mid)[0]
            v.axes = [a for a in v.axes if abs(a[0] - c) > 0.02 or abs(a[2] - c) > 0.02] + [(c, v.b[1], c, v.b[3])]
            v.over = 7.0
        for g in _groups(_stacks(here, shape)):
            spec = next((s for s in (gdt or {}).get("holes", []) if any(s.get("d_min", 0) <= q[0] <= s.get("d_max", 1e9) for q in g[0]["steps"])), None)
            thread = (spec or {}).get("tapped") or next((m for d_, m in tapped.items() if abs(d_ - g[0]["d"]) < 0.06), None)
            pts = []
            for h in g:
                q = v.flat(h["at"])
                if not any(math.dist(q, o) < 0.03 for o in pts):
                    pts.append(q)
            if (kind == "round" or M.bored) and v is not M and on_axis(g[0], v.V) and abs(np.dot(g[0]["axis"], M.V["x"])) > 0.999:
                mine = [q for q in M.dims if q["way"] == "v" and q["text"] == "\u00d8" + size(g[0]["d"])]
                if mine and thread:
                    mine[0]["text"] = ", ".join(x for x in (_thread(thread) + " tapped", _drill(thread)) if x)
                    if thread[0] == "M":
                        c, R_ = M.flat(g[0]["at"]), float(re.search(r"\d+(?:\.\d+)?", thread)[0]) / 2
                        M.threads.append((c, R_, np.array([np.dot(g[0]["axis"], M.V["x"]), np.dot(g[0]["axis"], M.V["u"])]) * g[0]["len"] / 2))
                if mine or not thread:
                    continue          # already a diameter on the section
            text = _hole_note(g, len(pts), spec, thread)
            if many and v is M:          # too many to give each a size of its own: a letter on the plate, and a table
                M.table.append((text.split("\n"), pts, _spots(M, pts), g, M))
                continue
            ring = _ring_of(pts) if len(pts) != 4 or kind == "round" or disc else None
            if ring:
                a, _, b_ = text.partition("\n")
                text = f"{a}, equally spaced on \u00d8{size(2 * ring[2])}" + ("\n" + b_ if b_ else "")
                v.ring = getattr(v, "ring", []) + [ring]
            elif not (disc or kind == "round") or max(math.dist(p, v.flat(mid)) for p in pts) > 0.02:
                for way, k in (("h", 0), ("v", 1)):
                    if kind == "round" and abs(np.dot(v.V["xu"[k]], M.V["x"])) < 1e-3 and all(abs(p[k] - v.flat(mid)[k]) < 0.02 for p in pts):
                        continue          # on the axis of a turned part: the centre line says so
                    _places(v, way, k, pts, [q for o in views for q in o.dims] if spec and spec.get("_boxed") else None)
            notes.append((v, text, g, {**(spec or {}), **({"tapped": thread} if thread else {})} or None))
    return notes, used


def _noted(hs, kind, M, mid, P, Q):
    """does a note say this diameter already: a hole that lies off the main axis, or the circle a set of holes stands on?"""
    c, v = (P + Q) / 2, Q - P
    n = float(np.linalg.norm(v))
    at = lambda h, p: float(np.linalg.norm(np.cross(p - np.array(h["at"]), h["axis"])))
    square_ = [h for h in hs if h["kind"] == "hole" and abs(float(np.dot(v / n, h["axis"]))) < 1e-3]
    main = lambda h: (kind == "round" or M.bored) and abs(np.dot(h["axis"], M.V["x"])) > 0.999 and at(h, mid) < 0.02
    mine = [h for h in square_ if at(h, c) < 0.03 and abs(h["d"] - n) < 0.05]
    if mine:
        return not any(main(h) for h in mine)
    ring = [h for h in square_ if at(h, P) < 0.03 or at(h, Q) < 0.03]
    return bool(ring) and _across(hs, P, Q) and sum(abs(at(h, c) - n / 2) < 0.03 for h in square_) >= 3


MANY = 12          # holes on one face from which a table says more than sizes do


def _spots(v, pts):
    """where the holes stand, from the lower left corner: [("X ...", "Y ...", the places themselves)], one row for every column of holes, equal columns together"""
    cols = {}
    for x, y in pts:
        k = next((q for q in cols if abs(q - x) < 0.02), x)
        cols.setdefault(k, []).append(y - v.b[1])
    rows = {}
    for x in sorted(cols):
        rows.setdefault(tuple(round(y, 2) for y in sorted(cols[x])), []).append(x - v.b[0])

    def say(c):
        step = {round(b - a, 2) for a, b in zip(c, c[1:])}
        return f"{size(c[0])}, then {len(c) - 1} \u00d7 {size(c[1] - c[0])} = {size(c[-1] - c[0])}" if len(c) > 3 and max(step) - min(step) < 0.03 else ", ".join(map(size, c))
    return [(say(xs), say(ys), [x + v.b[0] for x in xs], [y + v.b[1] for y in ys]) for ys, xs in rows.items()]


def _places(v, way, k, pts, said=None):
    """where the holes stand: a chain from the edge, an even row as "15 \u00d7 20 = 300". said: every size so far, for holes with a position tolerance: their places are exact sizes in boxes, and none is left to follow from sizes that have a tolerance of their own"""
    basic = said is not None
    def say(a, c, text, pa, pc, **kw):
        if v.join(way, a, c) or basic:
            ax, sg = v._axis(way)
            here = sorted((a * sg, c * sg))
            same = next((d for d in said or () if d["tag"]["size"][0] == "xyz"[ax] and len(q := sorted(map(float, d["tag"]["size"].split()[1:]))) == 2 and max(abs(q[0] - here[0]), abs(q[1] - here[1])) < 0.02), None)
            if same:
                same["basic"] = True
            else:
                v.add(way, a, c, text, pa, pc, basic=basic, **kw)
    lo = (v.b[0], v.b[1])[k]
    cs = []
    for c in sorted(p[k] for p in pts):
        if not cs or c - cs[-1] > 0.015:
            cs.append(c)
    at = lambda c: next(p for p in pts if abs(p[k] - c) < 0.02)[1 - k]
    i, prev = 0, None
    while i < len(cs):
        c = cs[i]
        if prev is not None:
            j = i
            while j + 1 < len(cs) and abs((cs[j + 1] - cs[j]) - (c - prev)) < 0.02:
                j += 1
            if j - i >= 2:          # three steps or more alike
                news = [v.join(way, x, y) for x, y in zip([prev, *cs[i:j]], cs[i:j + 1])]
                if any(news) or basic:
                    v.add(way, prev, cs[j], f"{j - i + 1} \u00d7 {size(c - prev)} = {size(cs[j] - prev)}", at(prev), at(cs[j]), marks=[prev, *cs[i:j + 1]], basic=basic)
                prev, i = cs[j], j + 1
                continue
        a = lo if prev is None else prev
        say(a, c, size(c - a), None if prev is None else at(prev), at(c))
        prev, i = c, i + 1


def _longest(axes):
    """centre lines on one line that touch or overlap, as one"""
    rows = {}
    for x0, y0, x1, y1 in axes:
        flat = abs(y1 - y0) < 1e-6
        rows.setdefault((flat, round(y0 if flat else x0, 1)), []).append((min(x0, x1), max(x0, x1), y0) if flat else (min(y0, y1), max(y0, y1), x0))
    out = []
    for (flat, _), runs in rows.items():
        runs.sort()
        cur = list(runs[0])
        for a, b, _c in runs[1:] + [(math.inf, math.inf, 0)]:
            if a > cur[1] + 0.05:
                out.append((cur[0], cur[2], cur[1], cur[2]) if flat else (cur[2], cur[0], cur[2], cur[1]))
                cur = [a, b, _c]
            cur[1] = max(cur[1], b)
    return out


def _fillets(shape, over=0.0, under=math.pi * 1.01):
    """[(a point on the axis, axis, radius)] of every cylinder wall that turns between these two angles: by default half a turn or less, a rounded corner"""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    out = []
    for f in shape.faces():
        if _gt(f) == "CYLINDER":
            s = BRepAdaptor_Surface(f.wrapped, True)
            if over <= s.LastUParameter() - s.FirstUParameter() < under:
                c, d = s.Cylinder().Location(), s.Cylinder().Axis().Direction()
                out.append((np.array([c.X(), c.Y(), c.Z()]), np.array([d.X(), d.Y(), d.Z()]), s.Cylinder().Radius()))
    return out


def _arcs(shape, v):
    """rounded corners seen in this view: {radius: [(mid point, way in)]}"""
    out = {}
    for f in shape.faces():
        if _gt(f) != "CYLINDER":
            continue
        try:
            from OCP.BRepAdaptor import BRepAdaptor_Surface
            s = BRepAdaptor_Surface(f.wrapped, True)
            D = s.Cylinder().Axis().Direction()
            if abs(np.dot([D.X(), D.Y(), D.Z()], v.V["d"])) < 0.999 or s.LastUParameter() - s.FirstUParameter() > math.pi * 1.01:
                continue
            p, c = f.position_at(0.5, 0.5), s.Cylinder().Location()
            a, b = v.flat([p.X, p.Y, p.Z]), v.flat([c.X(), c.Y(), c.Z()])
            out.setdefault(round(s.Cylinder().Radius(), 2), []).append((a, b, (c.X(), c.Y(), c.Z())))
        except Exception:  # noqa: BLE001, S112 - an odd face only loses its radius note, and the test over every sheet would show it
            continue
    return out


def _edge(views, face):
    """(view, 0 or 1 for the axis across it, its place, from, to, the way out of it) of an outside face seen edge on, in the first view that shows it well; None when none does"""
    n, best = np.zeros(3), None
    n["xyz".index(face[1])] = 1.0 if face[0] == "+" else -1.0
    for v in views:
        x, y = float(np.dot(n, v.V["x"])), float(np.dot(n, v.V["u"]))
        if max(abs(x), abs(y)) < 0.999:
            continue
        k, c = (0, v.b[2] if x > 0 else v.b[0]) if abs(x) > 0.999 else (1, v.b[3] if y > 0 else v.b[1])
        run = max((sorted((p[0][1 - k], p[1][1 - k])) for p in v.straight if abs(p[0][k] - c) < 0.02 and abs(p[1][k] - c) < 0.02), key=lambda q: q[1] - q[0], default=None)
        if run and (best is None or run[1] - run[0] > 2 * (best[4] - best[3])):          # the end of a 4 mm wall is a poor place for a datum when another view shows its whole length
            best = (v, k, c, *run, (x, y))
    return best


def _edge_side(views, face):
    """(view, side) on which a face named "+x" is seen edge on"""
    e = _edge(views, face)
    return (e[0], (("right" if e[5][0] > 0 else "left") if e[1] == 0 else ("top" if e[5][1] > 0 else "bottom"))) if e else (None, None)


def _on_edge(views, face):
    """(view, [(page point, way out)]) of an outside face seen edge on: its middle first, then other places along it"""
    e = _edge(views, face)
    if e is None:
        return None, []
    v, k, c, a, b, (x, y) = e
    return v, [(*((v.at(c, q)) if k == 0 else v.at(q, c)), x, -y) for q in (a + (b - a) * t for t in (0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9))]


def _by_point(views, q):
    """(view, [(page point, the way out of it)]) of a point on the part's outline: the first view that sees its way out edge on"""
    at, out = np.array(q["at"], float), np.array(q["out"], float)
    for v in views:
        x, y = float(out @ v.V["x"]), float(out @ v.V["u"])
        if x * x + y * y > 0.999:
            return v, [(*v.at(*v.flat(at)), x, -y)]
    return None, []


def _corner(shape, V, fast, plain):
    """the small picture: from above and the right, unless another corner shows clearly more of the part (the rib under a shelf bracket)"""
    views = []
    for x, u in ((1, 1),) if plain or fast else ((1, 1), (-1, 1), (1, -1), (-1, -1)):
        d = V["d"] + V["x"] * 0.9 * x + V["u"] * 0.7 * u
        d = d / np.linalg.norm(d)
        w = V["u"] - d * np.dot(V["u"], d)
        views.append(_frame(d, w / np.linalg.norm(w)))
    if len(views) > 1:
        seen = [sum(math.dist(a, b) for p in (_flatten(e) for e in _project_poly_dir(shape, I["d"], I["u"], 0.4)[0]) for a, b in zip(p, p[1:])) for I in views]
        n = int(np.argmax(seen))
        views = [views[n if seen[n] > 1.08 * seen[0] else 0]]          # 1.08: a real difference, not a rounded edge more or less
    return View("", views[0], *_project(shape, views[0], fast, hidden=False))


def _plan(shape, hs, kind, V, ax, fast, gdt, driving, tapped, threads):
    """the views with every size that goes on them. What the usual sizes leave open is found by the same reading a finished sheet gets (sheet_check.py) and
    given a size of its own; when no view shows it, one more is drawn"""
    fs = None if fast or fits(shape) else SC.faces(shape)
    best, drawn = None, {}
    for extra, opened in [((), False)] if fs is None else [((), False), (("Right side",), False), (("Top",), False), (("Top", "Right side"), False), (("Top",), True), (("Top", "Right side"), True)]:
        if opened and (kind == "round" or best and best[2] == 0):
            continue
        views, mid = _views(shape, hs, kind, V, fast, extra, opened, drawn)
        names = (*(v.name for v in views),)
        if best and names in best[3]:
            continue
        notes, used = _dimension(views, shape, hs, kind, ax, mid, driving, fast, gdt, tapped, threads, [] if fast else [r for _, _, r in _fillets(shape)])
        arcs, bevels = ({}, {}) if fast else _rounded(shape, views, fs)
        gone, dashed = _complete(views, shape, fs, notes, arcs, bevels) if fs is not None else (0, 0)
        got = (gone, dashed, len(views))
        if best is None or (gone, dashed) < best[0][:2]:
            best = [got, (views, mid, notes, used, arcs, bevels), dashed, (best[3] if best else set())]
        best[3].add(names)
        if best[0][0] == 0 and (best[0][1] == 0 or opened):
            break
    return best[1]


def _rounded(shape, views, fs=None):
    """-> (radii, bevels), each on the first view that shows it"""
    arcs, said = {}, set()
    for v in views:
        way = tuple(np.round(np.abs(v.V["d"]), 3))
        mine = {r: q for r, q in _arcs(shape, v).items() if (r, way) not in said}
        said |= {(r, way) for r in mine}
        arcs[id(v)] = (v, mine)
    for f in fs or []:          # the rounded edge of something round
        if f["kind"] in ("TORUS", "SPHERE"):
            v = next((v for v in views if f["kind"] == "SPHERE" or abs(float(np.dot(f["n"], v.V["d"]))) < 1e-3), None)
            if v:
                m = min(f["ring"], key=lambda q: abs(float(np.dot(q - f["p"], v.V["d"]))))
                e = m - f["p"] - (f["n"] * float((m - f["p"]) @ f["n"]) if "n" in f else m - f["p"])
                c = f["p"] + (e / np.linalg.norm(e) * f["R"] if "R" in f and np.linalg.norm(e) > 1e-9 else 0)
                arcs[id(v)][1].setdefault(round(f["r"], 2), []).append((v.flat(m), v.flat(c), tuple(f["p"])))
    bevels = {}
    for c in _chamfers(shape):
        v = next((v for v in views if abs(np.dot(c["axis"], v.V["d"])) < 1e-3), None)
        if v:
            P, Q = (c["big"][0] + c["small"][0]) / 2, (c["big"][1] + c["small"][1]) / 2
            n = np.cross(c["axis"], v.V["d"])
            bevels.setdefault((id(v), round(c["size"], 2), round(c["angle"])), (v, []))[1].append(([(*v.flat(P + n * Q * sg), c["out"]) for sg in (1, -1)], c))
    return arcs, bevels


def _one_thickness(M, shape, sheet=False):
    """an angle bent or cut from one thickness says it once: "2\u00d7 5" on one leg stands for the other, which the same view shows"""
    w, h = M.b[2] - M.b[0], M.b[3] - M.b[1]
    bb = shape.bounding_box()
    deep = abs(float(np.dot(np.array([bb.size.X, bb.size.Y, bb.size.Z]), np.abs(M.V["d"]))))
    for a in [d for d in M.dims if d["way"] == "v"]:
        t = a["b"] - a["a"]
        b = next((d for d in M.dims if d["way"] == "h" and d["text"] == a["text"] == size(t) and abs(d["b"] - d["a"] - t) < 0.01), None)
        if b and t < 0.4 * min(w, h) and abs(shape.volume / deep - t * (w + h - t)) < 0.1 * t * (w + h - t):
            if not sheet:          # a bent sheet has one thickness, and everyone at a brake knows it
                a["text"] = f"2\u00d7 {a['text']}"
            a["tag"]["also"] = b["tag"]["size"]
            if sheet:
                a["tag"]["sheet"] = "1"
            M.dims.remove(b)
            return


def _said_so_far(views, notes, arcs, bevels):
    """the plan, in the words and places the sheet will carry"""
    L = [(q["text"], q["tag"]) for v in views for q in v.dims]
    L += [(text, _hole_tag(v, g)) for v, text, g, _ in notes]
    L += [_arc_note(v, r, at) for v, q in arcs.values() for r, at in q.items()]
    L += [(f"{size(h)} \u00d7 {a:g}\u00b0", {"bevels": SC.tag(at[0][1]["axis"], [c["big"][0] for _, c in at])}) for (_, h, a), (_, at) in bevels.items()]
    for v in views:
        lines = {}
        for _, x, y, rest, of in _hole_rows(getattr(v, "table", None) or []):
            for t, q in zip((rest, x, y), of):
                if q and t:          # the lines of one note are read together, as they are off the finished sheet
                    words, tag = lines.setdefault(q["note"], ([], {}))
                    words.append(t), tag.update(q)
        L += [("\n".join(words), tag) for words, tag in lines.values()]
    return {**SC.gather(L), "free": True}          # where a face has no size a sheet can give, the sheet says so itself (FREE)


def _complete(views, shape, fs, notes, arcs, bevels):
    """give a size to every face the sheet leaves open. -> (how many are still open, how many sizes had to stand on a hidden edge)"""
    dashed, tried = 0, set()
    while True:
        said = _said_so_far(views, notes, arcs, bevels)
        gone = SC.missing(shape, said, fs)
        K = said["known"]
        for g in sorted(gone, key=lambda g: g["kind"] != "PLANE" or len(g["need"]) != 1):          # the flat faces first: a slope runs into them
            got = None
            for k, c in g["need"]:
                if (k, round(c, 2)) not in tried:
                    tried.add((k, round(c, 2)))
                    got = _give(views, fs, K, g, k, c)
                    if got is not None:
                        break
            if got is None and not g["need"] and id(g["face"]) not in tried:
                tried.add(id(g["face"]))
                got = _name_it(views, g["face"], notes, arcs, fs)
            if got is not None:
                dashed += got
                break
        else:
            return len(gone), dashed


def _name_it(views, f, notes, arcs, fs):
    """a round wall whose middle is known but not how wide it is: a diameter for a boss or a taper, a radius for a wall that is not a full circle. -> 0, or None when no view can carry it"""
    if f["kind"] == "CYLINDER":
        v = next((v for v in views if abs(float(np.dot(f["n"], v.V["d"]))) > 0.999), None)
        if v is None:
            return None
        if f["turn"] > 6.2:
            a, b = f["ends"]
            at = f["p"] + f["n"] * ((a + b) / 2 - float(f["p"] @ f["n"]))
            one = {"at": at, "axis": f["n"], "d": 2 * f["r"], "through": False, "len": b - a, "steps": [(2 * f["r"], b - a, True)]}
            n = next((n for n, q in enumerate(notes) if q[0] is v and q[1].endswith(" boss") and abs(q[2][0]["d"] - one["d"]) < 0.01), None)
            g = [*(notes.pop(n)[2] if n is not None else []), one]
            notes.append((v, (f"{len(g)}\u00d7 " if len(g) > 1 else "") + f"\u00d8{size(one['d'])} boss", g, None))
        else:
            c, m = v.flat(f["p"]), v.flat(f["mid"])
            arcs.setdefault(id(v), (v, {}))[1].setdefault(round(f["r"], 2), []).append((m, c, tuple(f["p"])))
        return 0
    if f["kind"] == "CONE":
        for v in views:
            w = np.array([np.dot(f["n"], v.V["x"]), np.dot(f["n"], v.V["u"])])
            k = next((k for k in (0, 1) if abs(w[k]) > 0.999), None)
            if k is not None:
                for P, r in f["rims"]:
                    c, way = v.flat(P), "v" if k == 0 else "h"
                    if r > 0.02 and not any(q["way"] == way and abs(q["a"] - c[1 - k] + r) < 0.02 and abs(q["b"] - c[1 - k] - r) < 0.02 for q in v.dims):
                        v.join(way, c[1 - k] - r, c[1 - k] + r)
                        v.add(way, c[1 - k] - r, c[1 - k] + r, "\u00d8" + size(2 * r), c[k], c[k])
                return 0
    return None


def _give(views, fs, K, g, k, c):
    """put the size that fixes place c along axis k on the view that shows it best. -> 1 when it stands on a hidden edge, 0 when not, None when no view can carry it"""
    f = g["face"]
    ref = _from(fs, K, f, k, c)
    if ref is None:
        return None
    best = None
    for i, v in enumerate(views):
        for way in ("h", "v"):
            ax, sg = v._axis(way)
            if ax != k or not square(v.V):
                continue
            a, b, j = ref * sg, c * sg, 0 if way == "h" else 1
            middles = [float(h["p"][k]) * sg for h in fs if h["kind"] == "CYLINDER" and h["turn"] > 6.2 and abs(h["n"][k]) < 1e-4]          # a centre line can be measured from
            seen = lambda q, lines: any(abs(p[j] - q) < 0.02 for pl in lines for p in pl) or any(abs(q - w) < 0.02 for w in middles)
            if not (seen(b, v.vis) or seen(b, v.hid)) or not (seen(a, v.vis) or seen(a, v.hid)):
                continue
            edge = "n" not in f or abs(float(np.dot(f["n"], v.V["d"]))) < 1e-4 if f["kind"] == "PLANE" else abs(float(np.dot(f["n"], v.V["d"]))) > 0.999
            hid = not seen(b, v.vis) + 0
            cost = (hid, not edge, i)
            if best is None or cost < best[0]:
                best = (cost, v, way, a, b)
    if best is None:
        return None
    (hid, *_), v, way, a, b = best
    if any(d["way"] == way and abs(d["a"] - min(a, b)) < 0.02 and abs(d["b"] - max(a, b)) < 0.02 for d in v.dims):
        return None
    v.join(way, a, b)
    v.add(way, a, b, size(abs(b - a)))
    return int(bool(hid))


def _from(fs, K, f, k, c):
    """the place along axis k that c is measured from: for a flat face the other side of the metal it bounds, for the tip of a slope the face its other end runs into, else the nearer end of the part"""
    base = K.base(k)
    firm = [float(h["p"][k]) for h in fs if h["kind"] == "PLANE" and abs(h["n"][k]) > 0.9999 or h["kind"] in ("CYLINDER", "CONE") and abs(h["n"][k]) < 1e-4]          # flat faces and centre lines; nobody measures from the side of a round
    base = [q for q in base if any(abs(q - w) < 0.02 for w in firm)] or base
    far = [q for q in (min(base, default=None), max(base, default=None)) if q is not None and abs(q - c) > 0.02]
    if not far:
        return None
    if f["kind"] == "PLANE" and abs(f["n"][k]) > 0.9999:
        sg = np.sign(f["n"][k])
        over = [q for h in fs if h["kind"] == "PLANE" and h["n"][k] * sg < -0.9999 and (q := float(h["p"][k])) * sg < c * sg - 0.02 and K.has(k, q) and _facing(f, h, k)]
        if over:
            return max(over, key=lambda q: q * sg)
        ends = [float(q[k]) for h in fs for q in h["pts"]]
        if ends and not any(K.has(k, q) for q in (min(ends), max(ends))) and abs(c - min(ends)) < 0.02 and max(ends) - c > 0.02 and not any(abs(q[0] - min(ends)) < 0.02 and abs(q[-1] - max(ends)) < 0.02 for q in K.g[k]):
            return max(ends)          # the whole width first, when nothing says it yet
    elif f["kind"] == "PLANE":
        other = max((float(p[k]) for p in f["pts"]), key=lambda q: abs(q - c))
        side = [q for q in far if (q - c) * (other - c) > 0]
        if side:
            return max(side, key=lambda q: abs(q - c))
    return min(far, key=lambda q: abs(q - c))


def _facing(f, h, k):
    """do two parallel faces lie over each other?"""
    A, B = np.array(f["pts"]), np.array(h["pts"])
    return len(A) > 0 and len(B) > 0 and all(min(A[:, j].max(), B[:, j].max()) - max(A[:, j].min(), B[:, j].min()) > 0.02 for j in range(3) if j != k)


def _tidy(title):
    """a part's name as a person writes it"""
    t = re.sub(r"\s*\([^)]*\)", "", title).replace("_", " ").strip()
    return t[:1].upper() + t[1:]


def picture(meshes, d=(0.55, -0.70, 0.45), up=(0.0, 0.0, 1.0), px=900.0):
    """a thing drawn in lines from one side, as one SVG in the colour of the text round it: for a page that has to print. meshes: [(points, triangles, fine)], all in their places;
    fine: draw its edges thin (a thread). d points from the thing to the eye. An edge is drawn where two faces meet at an angle or where a round wall turns away, and only where
    nothing nearer covers it, by a raster of depths"""
    out, w, h, *_ = _strokes(meshes, d, up, px)
    say = {fine: " ".join(dict.fromkeys(f"M{a:.1f} {b:.1f} {c:.1f} {e:.1f}" for a, b, c, e in out[fine])) for fine in out}
    lines = "".join(f'<path stroke-width="{pen}" d="{say[fine]}"/>' for fine, pen in ((False, 1.3), (True, 0.5)) if out[fine])
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-3 -3 {w + 6} {h + 6}" role="img" aria-label="The whole thing, drawn in lines" fill="none" stroke="currentColor" stroke-linecap="round">{lines}</svg>'


def _strokes(meshes, d, up, px, rims=()):
    """the lines of `picture`, and `rims`, rows of points that are lines too where nothing covers them: ({fine: [(x, y, x, y)]}, width, height, dots to a mm), in dots, y down"""
    d, up = np.array(d, float), np.array(up, float)
    d /= np.linalg.norm(d)
    x = np.cross(up, d)
    x /= np.linalg.norm(x)
    R = np.array([x, np.cross(d, x), d])
    M = []
    for v, f, fine in meshes:
        v, back = np.unique(np.round(np.asarray(v, float), 4), axis=0, return_inverse=True)          # corners that shading split are one corner again
        f = back.reshape(-1)[np.asarray(f, int)]
        f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
        M.append((v @ R.T, f, fine))
    P = np.vstack([v for v, _, _ in M])
    lo, hi = P.min(0), P.max(0)
    k = px / max(hi[0] - lo[0], 1.5 * (hi[1] - lo[1]), 1e-9)
    w, h = (int(math.ceil(q)) + 3 for q in (hi[:2] - lo[:2]) * k)
    Z = np.full((h, w), -1e18)
    M = [(np.column_stack([(v[:, 0] - lo[0]) * k + 1, (hi[1] - v[:, 1]) * k + 1, v[:, 2] * k]), f, fine) for v, f, fine in M]
    for v, f, _ in M:
        T = v[f]
        T = T[np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])[:, 2] < 0]          # y runs down: these look at the eye; a closed body hides its other half itself
        tiny = (T[:, :, :2].max(1) - T[:, :, :2].min(1)).max(1) < 1.0          # smaller than a dot: its middle stands for it
        c = T[tiny].mean(1)
        np.maximum.at(Z, (np.round(c[:, 1]).astype(int), np.round(c[:, 0]).astype(int)), c[:, 2])
        for a, b, c in T[~tiny]:
            x0, x1 = int(min(a[0], b[0], c[0])), int(max(a[0], b[0], c[0])) + 1
            y0, y1 = int(min(a[1], b[1], c[1])), int(max(a[1], b[1], c[1])) + 1
            D = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if abs(D) < 1e-9:
                continue
            X, Y = np.arange(x0, x1 + 1)[None, :] - a[0], np.arange(y0, y1 + 1)[:, None] - a[1]
            s_, t = (X * (c[1] - a[1]) - Y * (c[0] - a[0])) / D, (Y * (b[0] - a[0]) - X * (b[1] - a[1])) / D
            z = np.where((s_ >= -1e-6) & (t >= -1e-6) & (s_ + t <= 1 + 1e-6), a[2] + s_ * (b[2] - a[2]) + t * (c[2] - a[2]), -1e18)
            q = Z[y0:y1 + 1, x0:x1 + 1]
            np.maximum(q, z[:q.shape[0], :q.shape[1]], out=q)
    near = Z.copy()          # the farthest of a point and its neighbours: a line along the rim of its own part is not hidden by that rim
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            near = np.minimum(near, np.roll(np.roll(Z, dy, 0), dx, 1))
    out = {False: [], True: []}
    for v, f, fine in M:
        n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
        E = np.sort(np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
        of = np.tile(np.arange(len(f)), 3)
        order = np.lexsort((E[:, 1], E[:, 0]))
        E, of = E[order], of[order]
        first = np.flatnonzero(np.r_[True, (E[1:] != E[:-1]).any(1)])
        m = np.diff(np.r_[first, len(E)])
        A, B = n[of[first]], n[of[np.minimum(first + 1, len(of) - 1)]]
        plain = (m == 2) & (((A * B).sum(1) > (0.5 if fine else 0.9)) & (A[:, 2] * B[:, 2] > 0) | (A[:, 2] > 0) & (B[:, 2] > 0))          # 26 degrees: a real corner, not the next strip of a round wall; or both faces look away
        for i in first[~plain]:
            a, b = v[E[i, 0]], v[E[i, 1]]
            q = a + (b - a) * np.linspace(0, 1, max(2, int(np.hypot(*(b - a)[:2]) / 1.5) + 1))[:, None]
            see = q[:, 2] >= near[np.clip(np.round(q[:, 1]).astype(int), 0, h - 1), np.clip(np.round(q[:, 0]).astype(int), 0, w - 1)] - 1.5
            r = 0
            while r < len(q):
                if see[r]:
                    e = r
                    while e + 1 < len(q) and see[e + 1]:
                        e += 1
                    if e > r:
                        out[fine].append((*q[r][:2], *q[e][:2]))
                    r = e
                r += 1
    for p in rims:
        q = np.asarray(p, float) @ R.T
        q = np.column_stack([(q[:, 0] - lo[0]) * k + 1, (hi[1] - q[:, 1]) * k + 1, q[:, 2] * k])
        see = q[:, 2] >= near[np.clip(np.round(q[:, 1]).astype(int), 0, h - 1), np.clip(np.round(q[:, 0]).astype(int), 0, w - 1)] - 3.0          # a rim lies on a mesh that cuts its corners a little
        out[False] += [(*q[i][:2], *q[i + 1][:2]) for i in np.flatnonzero(see[:-1] & see[1:])]
    return out, w, h, k


def _zone(x):
    """a tolerance zone in full: 0.005 must not be drawn as 0.01"""
    mm = _plain(x, 2) if abs(round(x, 2) - x) < 1e-9 else f"{x:g}"
    return f"{_plain(x / 25.4, 3 if x >= 0.1 else 4)} [{mm}]" if _inch() else mm          # thousandths, as every other size there; a finer zone keeps its last place


FACES = ("-x", "+x", "-y", "+y", "-z", "+z")


def _at_point(face):
    """a datum on something round has no face of the six: {"at": a point on its outline, "out": the way out of it}"""
    return isinstance(face, dict) and len(face.get("at") or ()) == 3 == len(face.get("out") or ())


def _sane(g):
    """refuse a tolerance that cannot mean anything: a face that is not one of the six, a zone of zero or less, limits the wrong way round, a modifier that is none"""
    from ..core.jobs import BadJob

    def zone(x, what, zero_ok=False):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not (math.isfinite(x) and (x > 0 or zero_ok and x == 0)):
            raise BadJob(f"gdt: {what} must be a number above zero, got {x!r}" + ("" if zero_ok else " (a zero position zone needs modifier MMC or LMC)" if "position" in what else ""))
    for what, face in [*((f"datum {k}", v) for k, v in g.get("datums", {}).items()), *(("a face callout", s.get("face")) for s in g.get("faces", []))]:
        if face not in FACES and not (what.startswith("datum") and _at_point(face)):
            raise BadJob(f"gdt: {what} is on face {face!r}; the faces are {', '.join(FACES)}")
    for s in g.get("holes", []):
        odd = sorted(k for k in s if k not in ("d_min", "d_max", "size_tol", "class", "modifier", "position", "datums", "note", "tapped") and not k.startswith("_"))
        if odd:
            raise BadJob(f"gdt: a hole callout has {odd}, which nothing reads")
        mod = s.get("modifier", "RFS")
        if mod not in ("MMC", "LMC", "RFS"):
            raise BadJob(f"gdt: modifier {mod!r} is none of MMC, LMC, RFS")
        if s.get("position") is not None or not (s.get("class") and "size_tol" in s):          # a bore with a fit may carry its limits alone
            zone(s.get("position"), "the position zone", zero_ok=mod != "RFS")
        st = s.get("size_tol", [0.0, 0.0])
        if not isinstance(st, (list, tuple)) or len(st) != 2 or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in st) or st[0] > st[1]:
            raise BadJob(f"gdt: size_tol is [lower, upper] with the lower one first, got {st!r}")
    for s in g.get("faces", []):
        for k in ("flatness", "parallelism"):
            if k in s:
                zone(s[k], f"{k} of face {s['face']}")
        if "parallelism" in s and "datum" not in s:
            raise BadJob(f"gdt: parallelism of face {s['face']} needs a datum")


def _read_all(g):
    """a tolerance block is drawn whole or refused: a key nothing reads, or a datum the sheet does not show, would leave a tolerance off without a word"""
    from ..core.jobs import BadJob
    odd = sorted(set(g) - {"datums", "holes", "faces", "note"})
    if odd:
        raise BadJob(f"gdt: {odd} is not read; a block has datums, holes and faces")
    for spec in [*g.get("holes", []), *g.get("faces", [])]:
        for lab in [*spec.get("datums", []), *([spec["datum"]] if "datum" in spec else [])]:
            if lab not in g.get("datums", {}):
                raise BadJob(f"gdt: a callout refers to datum {lab!r}, which the drawing does not define (it has {sorted(g.get('datums', {}))})")
    _sane(g)


def compose(shape, title, paper=None, info=None, fast=False, gdt=None, driving=None, meta=None, main=None, data=None, tapped=None, threads=None, rings=None, picture=None, notes_=None, zones=None):
    """-> (Page, facts). meta: {part, material, thickness, finish, quantity, tolerance, date, note}; data: [(name, value)] rows for a small table (gear data)"""
    _read_all(gdt or {})
    meta = dict(meta or {})
    blank = meta.pop("flat", None)
    meta["number"], meta["revision"] = number(shape, {"part": title, **meta})
    meta["free"] = bool(meta.get("free")) or not fast and fits(shape) is None and any(f["kind"] not in ("PLANE", "CYLINDER", "CONE", "TORUS", "SPHERE") or f["kind"] in ("CYLINDER", "CONE") and SC._along(f["n"]) is None for f in SC.faces(shape))
    tapped = {float(k): v for k, v in (tapped or {}).items()}
    hs = holes(shape) if not fast else []
    crowd = None if fast else fits(shape)
    kind, V, ax = look(shape, hs, main or ("y" if fast else crowd if crowd in ("x", "y", "z") else None))
    if crowd in ("x", "y", "z"):
        kind = "plate"
    views, mid, notes, used, arcs, bevels = _plan(shape, hs, kind, V, ax, fast, gdt, driving, tapped, threads)
    if not fast and square(V):
        _one_thickness(views[0], shape, bool(blank))
    if blank:          # a bend is made to its inside radius: the outer one only follows from it, and two numbers on one bend contradict each other on a press brake
        for v, q in arcs.values():
            for b in blank["bends"]:
                inner = next((r for r in q if abs(r - b["r_inner"]) < 0.02), None)
                outer = next((r for r in q if abs(r - b["r_inner"] - blank["thickness"]) < 0.02), None)
                if inner is not None and outer is not None:
                    q.pop(outer)
                    v.bent = {**getattr(v, "bent", {}), inner: blank["thickness"]}
    lies = kind == "plate" and abs(V["d"][2]) > 0.999 and not any(h["kind"] == "hole" and abs(h["axis"][2]) < 0.9 for h in hs) and not (crowd or abs((views[0].b[2] - views[0].b[0]) - (views[0].b[3] - views[0].b[1])) < 1e-6 and not views[0].straight)
    if lies:          # a flat plate is seen from above, and its picture lies flat too
        for v in views:
            v.label = {"Front": "Top", "Top": "Back"}.get(v.name, v.name)
        V = _frame(*MAIN["y"])
    iso = _corner(picture if picture is not None else shape, V, fast, lies or kind == "round" or crowd)
    views[0].zones = [(np.array(a, float), np.array(b, float), np.array(o, float)) for a, b, o in zones or []]
    for v in views:          # a gear's pitch and root circles, where it is seen on its face
        v.rings = [(d_, pen) for d_, pen in rings or [] if abs(v.V["d"][2]) > 0.999]
    T = {v.name.split()[0]: v for v in views}
    M, top, right = views[0], T.get("Top"), T.get("Right")
    holes_ = _hole_rows(M.table) if M.table else []
    th, tw = (6.2 + HOLES_L * len(holes_) + 1.2 * len(M.table) + 2, HOLES_W) if holes_ else (6.0 * len(data or []), 60.0 if data else 0.0)
    tabled = th
    if blank:
        blank = _laid(blank)
        th, tw = th + blank["h"], max(tw, blank["w"])
    for face in (gdt or {}).get("datums", {}).values():
        if _at_point(face):
            continue
        v, side = _edge_side(views, face)
        if v:
            v.off[side] = 16.0
    if M.section and right:
        right.off.update(top=17.0, bottom=17.0)
    for q in notes_ or []:          # a note with frames under it needs room beside a slim part
        M.off.setdefault(q.get("side", "top"), 12.0 + 5.0 * q["text"].count("\n") + 6.0 * len(q.get("frames") or ()))
    got, only = {}, paper
    small_, mid_, large_ = papers()
    boxed = "boxed" if any(d["basic"] for v in views for d in v.dims) else bool((gdt or {}).get("datums") or any(h.get("position") for h in (gdt or {}).get("holes", [])))
    for paper in [paper] if paper else [small_, mid_, large_]:          # A4 when the part stands on it at full size or larger, or as large as on A3; A2 when a part has more to say than A3 holds
        if paper == large_ and not only and any(q[3] for q in got.values()):
            break
        W, H = PAPER[paper]
        deep = _notes(meta, info, boxed, W)["deep"]
        last = None
        for s in SCALES:
            if paper == large_ and not only and s > 1:          # the larger sheet is for room, not for size
                continue
            if paper == small_ and not only and s < 0.5:          # so large a part is drawn on A3
                break
            for flip in (False, True):          # a second try with the short sizes' texts at their other end: two of them may have met round a corner
                for v in views:
                    v.flip = flip
                pg = Page(W, H)
                pg.segs += [(EDGE, EDGE, W - EDGE, EDGE), (EDGE, EDGE, EDGE, H - EDGE), (W - EDGE, EDGE, W - EDGE, H - EDGE), (EDGE, H - EDGE - deep, W - EDGE, H - EDGE - deep)]
                x0, y0, x1, y1 = area = (EDGE + 3, EDGE + 3, W - EDGE - 3, H - EDGE - deep - 2)
                sz = {id(v): ((v.b[2] - v.b[0]) * s, (v.b[3] - v.b[1]) * s) for v in views}
                need = {id(v): v.plan(s) for v in views}
                g = lambda v, k: need[id(v)][k] if v else 0.0
                w = lambda v: sz[id(v)][0] if v else 0.0
                h = lambda v: sz[id(v)][1] if v else 0.0
                loose = 20.0 if notes or any(q for _, q in arcs.values()) else 8.0
                L, R1 = max(g(M, "left"), g(top, "left")), max(g(M, "right"), g(top, "right"))
                wide = L + max(w(M), w(top)) + R1 + (loose / 2 + g(right, "left") + w(right) + g(right, "right") if right else 0)
                tall = max(g(M, "top"), g(right, "top")) + max(h(M), h(right)) + max(g(M, "bottom"), g(right, "bottom")) + (g(top, "top") + h(top) + g(top, "bottom") if top else 0)
                iw, ih = iso.b[2] - iso.b[0], iso.b[3] - iso.b[1]
                room = (x1 - x0) - wide, (y1 - y0) - tall
                if room[0] < 0 or room[1] < 0:
                    continue
                # the picture of the part: where it can be largest, in a free corner, in a column of its own, or above
                spots = []
                fit_ = lambda cw, ch: min(cw * 0.86 / max(iw, 1e-9), (ch - 12) * 0.86 / max(ih, 1e-9), s)
                if top and right:
                    cw = x1 - (x0 + L + max(w(M), w(top)) + R1 + 10)
                    spots.append((fit_(cw, g(top, "top") + h(top) + g(top, "bottom") + room[1]), "corner", tw))
                else:
                    si = fit_(room[0] - 10, (y1 - y0) - th - 20)
                    spots.append((si, "column", max(iw * si + 16, tw)))
                if not top:
                    spots.append((min(fit_((x1 - x0) - tw, room[1]), 0.8 * s), "above", tw))
                elif right:
                    si = fit_(room[0] - 10, (y1 - y0) - th - 10)
                    spots.append((si, "column", max(iw * si + 16, tw)))
                spots = [q for q in spots if q[0] * max(iw, ih) >= 26 and room[0] >= q[2]]
                if not spots:
                    continue
                si, place, aside = max(spots, key=lambda q: q[0])
                split = room[0] - aside
                gx = split / (3 if right else 2)
                left = room[1] - (ih * si + 12 if place == "above" else 0.0)
                M.px = x0 + L + gx
                M.py = y1 - max(g(M, "bottom"), g(right, "bottom")) - h(M) - left * (0.35 if top else 0.5)
                if top:
                    top.px, top.py = M.px, M.py - max(g(M, "top"), g(right, "top")) - g(top, "bottom") - h(top) - room[1] * 0.3
                if right:
                    right.px, right.py = M.px + max(w(M), w(top)) + R1 + loose / 2 + g(right, "left") + (gx if not top else min(gx, 20)), M.py
                iso.s = si
                if place == "corner":
                    iso.px, iso.py = x1 - cw / 2 - iw * si / 2, y0 + 6 + max(0.0, (top.py + h(top) - y0 - ih * si) / 2)
                elif place == "above":
                    iso.px, iso.py = (x0 + x1 - tw) / 2 - iw * si / 2, y0 + 6 + left * 0.3
                else:
                    iso.px = x1 - (x1 - (right.px + w(right) + g(right, "right") if right else M.px + w(M) + R1)) / 2 - iw * si / 2
                    iso.px = min(iso.px, x1 - iw * si - 4)
                    iso.py = y0 + 10 + max(0.0, (y1 - y0 - th - 20 - ih * si) * 0.35)
                for v in views:
                    v.draw(pg)
                for pl in iso.vis:
                    pg.line("t", [iso.at(*p) for p in pl])
                pg.boxes.append((iso.px - 2, iso.py - 2, iso.px + iw * si + 2, iso.py + ih * si + 2))
                ok = all([v.size_lines(pg) for v in views])
                facts = {"gdt": {"datums": {}, "frames": []}, "holes": hs}
                ok = ok and _mark(pg, views, M, right, notes, arcs, gdt, s, area, facts, bevels)
                for q in notes_ or []:
                    N = [(*M.at(*M.flat(P)), *(float(np.dot(q["out"], M.V[k])) * sg for k, sg in (("x", 1), ("u", -1)))) for P in q["at"]]
                    ok = Note(q["text"], N, q.get("frames") or ()).place(pg, area) and ok
                if holes_:
                    ok = all([_holes_table(pg, holes_, x1 - HOLES_W, y1 - tabled), _letters(pg, M, s), ok])
                if data:
                    ok = ok and _table(pg, data, x1 - 62, y1 - tabled - 2)
                if blank:
                    _flat_pattern(pg, blank, x1 - blank["w"], y1 - th)
                for v in views:          # the name under its view, in line with the one beside it
                    row = [q for q in views if abs(q.py + h(q) - v.py - h(v)) < 0.01]
                    y = v.py + h(v) + max(q.low for q in row) + 3.4
                    spots = [(v.px + w(v) * k, y + down) for down in (0.0, 3.0, 6.0, 9.0) for k in (0.5, 0.25, 0.75, 0.08, 0.92)] + [(v.px + w(v) * k, v.py - up) for up in np.arange(6.0, 40.0, 3.0) for k in (0.5, 0.12, 0.88)]
                    at = next((q for q in spots if y0 + 2 < q[1] < y1 + 1.5 and not pg.hits(box(*q, v.label, NAMED_H, "middle"), 1.0)), None)
                    ok = ok and at is not None
                    pg.text(*(at or spots[0]), v.label, NAMED_H, "middle", grey=0.25)
                if meta.get("grain"):
                    _grain(pg, views, "xyz".index(meta["grain"]), (x0, y0, x1, y1))
                _block(pg, title, meta, s, paper, info, boxed, fast)
                ok = ok and pg.low <= H - EDGE
                if last is None or ok:
                    last = (pg, facts, s, ok, paper)
                if ok:
                    break
            else:
                continue
            break
        if last:
            got[paper] = last
            if last[3] and last[2] >= 1 - 1e-9:
                break
    small, large = got.get(small_), got.get(large_) or got.get(mid_)
    last = small if small and small[3] and (not large or small[2] >= min(1.0, large[2]) - 1e-9 or not large[3]) else large or small
    if last is None:
        raise ValueError(f"no standard scale fits this part on a sheet")
    pg, facts, s, ok, paper = last
    bb = shape.bounding_box()
    out = {"size_mm": [round(x, 3) for x in (bb.size.X, bb.size.Y, bb.size.Z)], "scale": scale_text(s), "paper": paper, "holes": hs, "views": [v.name for v in views],
           "sizes": [q["text"] for v in views for q in v.dims] + [n[1] for n in notes] + ["\n".join(t[0]) for t in M.table], "driving": used, "clear": bool(ok), "number": meta["number"], "revision": meta["revision"]}
    if gdt:
        out["gdt"] = facts["gdt"]
    return pg, out, s


def _grain(pg, views, k, area):
    """which way the grain of a wooden part runs: a double arrow with its word, beside or inside the first view that shows it. The note says it too, so a full sheet goes without"""
    for v in views:
        ux, uy = float(v.V["x"][k]), -float(v.V["u"][k])
        if abs(ux) + abs(uy) < 0.99:
            continue
        L, flat = 11.0, abs(ux) > 0.5
        W, H = (v.b[2] - v.b[0]) * v.s, (v.b[3] - v.b[1]) * v.s
        spots = [(v.px + W * a, v.py + H * b) for b in (0.5, 0.35, 0.65, 0.2, 0.8, 0.12, 0.9) for a in (0.5, 0.3, 0.7, 0.15, 0.85)] + [(v.px + W * a, v.py + H + d) for d in (6, 12, 18, 24, 30) for a in (0.5, 0.2, 0.8)] + [(v.px + W + d, v.py + H * b) for d in (8, 14, 20, 28) for b in (0.5, 0.8, 0.2)]
        for x, y in spots:
            b = (x - L, y - 4.5, x + L, y + 1.5) if flat else (x - 4.5, y - L, x + 1.5, y + L)
            if b[0] < area[0] or b[1] < area[1] or b[2] > area[2] or b[3] > area[3] or pg.hits(b, 0.8):
                continue
            e = (1.0, 0.0) if flat else (0.0, 1.0)
            pg.line("d", [(x - e[0] * L, y - e[1] * L), (x + e[0] * L, y + e[1] * L)])
            arrow(pg, x + e[0] * L, y + e[1] * L, *e)
            arrow(pg, x - e[0] * L, y - e[1] * L, -e[0], -e[1])
            pg.text(*((x, y - 1.4) if flat else (x - 1.4, y)), "Grain", SMALL, "middle", turn=not flat)
            return True
    return False


def _mark(pg, views, M, right, notes, arcs, gdt, s, area, facts, bevels=None):
    """hole notes, radii, datums and control frames. False when one of them has no clear place at this scale"""
    from ..core.jobs import BadJob
    ok = True
    for v in views:
        for cx, cy, r in getattr(v, "ring", []):
            x, y = v.at(cx, cy)
            pg.ops.append(("circle", "c", x, y, r * s))
            p = [(x + r * s * math.cos(t), y + r * s * math.sin(t)) for t in np.linspace(0, 2 * math.pi, 49)]
            pg.segs += [(*a, *b) for a, b in zip(p, p[1:])]
        for d, pen in getattr(v, "rings", []):
            pg.circle(pen, *v.at(*v.flat(np.zeros(3))), d / 2 * s)
    if views[0].section and right:          # where the section is taken
        x = right.px + (right.b[2] - right.b[0]) * s / 2
        t, b = right.py - 7.0, right.py + (right.b[3] - right.b[1]) * s + 7.0
        for y in (t, b):
            arrow(pg, x, y, 1, 0), pg.line("F", [(x - 6, y), (x - 1.5, y)])          # the way one looks at it: from the front, which is on the left of this view
            pg.text(x - 7.5, y + 1.3, "A", TEXT, "end", bold=True)
    for face in [(k, f) for k, f in (gdt or {}).get("datums", {}).items()]:
        v, spots = _by_point(views, face[1]) if _at_point(face[1]) else _on_edge(views, face[1])
        facts["gdt"]["datums"][face[0]] = face[1]
        for x, y, ux, uy in spots[1:] + spots[:1]:
            for n in (6.0, 4.0, 10.0, 15.0, 19.0, 24.0):
                ex, ey = x + ux * n, y + uy * n
                k = 2.6 / max(abs(ux), abs(uy))          # from the middle of the box to its side, along the line
                b = (ex + ux * k - 2.6, ey + uy * k - 2.6, ex + ux * k + 2.6, ey + uy * k + 2.6)
                if not pg.hits(b, 0.8) and not crossing(pg.lead, (x, y), (ex, ey)) and not any(cuts(np.array([[x, y, ex, ey]]), *q)[0] for q in pg.boxes):
                    break
            else:
                continue
            pg.line("f", [(x, y), (ex, ey)]), pg.lead.append((x, y, ex, ey))
            pg.fill([(x, y), (x + ux * 2.6 - uy * 1.5, y + uy * 2.6 + ux * 1.5), (x + ux * 2.6 + uy * 1.5, y + uy * 2.6 - ux * 1.5)])
            cx, cy = ex + ux * k, ey + uy * k
            pg.line("f", [(cx - 2.6, cy - 2.6), (cx + 2.6, cy - 2.6), (cx + 2.6, cy + 2.6), (cx - 2.6, cy + 2.6), (cx - 2.6, cy - 2.6)])
            pg.text(cx, cy + 1.3, face[0], TEXT, "middle")
            break
        else:
            ok = False
    holed = [h for h in facts["holes"] if h["kind"] == "hole"]
    for spec in (gdt or {}).get("holes", []):          # say what is wrong rather than leave a tolerance off the sheet
        found = [h for h in holed if spec.get("d_min", 0) <= h["d"] <= spec.get("d_max", 1e9)]
        rng = f"d {spec.get('d_min', 0):g} to {spec.get('d_max', 1e9):g} mm"
        if not found:
            raise BadJob(f"gdt: no hole of {rng} on this part (it has {sorted({h['d'] for h in holed})}): the position tolerance would be missing from the sheet")
        if max(h["d"] for h in found) - min(h["d"] for h in found) > 1e-3:
            raise BadJob(f"gdt: {rng} catches holes of different size {sorted({h['d'] for h in found})}: one callout states one diameter, give each size its own row")
    for v, text, g, spec in sorted(notes, key=lambda n: -len(n[2])):
        targets = []
        for i, h in enumerate(g):
            x, y = v.at(*v.flat(h["at"]))
            r = h["d"] / 2 * s
            t = re.match(r"M([\d.]+)", (spec or {}).get("tapped") or "")          # only when the design says so: a plain 10.1 mm hole is also the drill for M12
            if t:          # a tapped hole: three quarters of a thin circle at the thread's outside
                R = float(t[1]) / 2 * s
                pg.line("d", [(x + R * math.cos(a), y + R * math.sin(a)) for a in np.linspace(math.radians(10), math.radians(280), 40)])
                r = R
            if i % max(1, len(g) // 6) == 0:          # one note speaks for the pattern: a few of its holes are places enough to point at
                targets += [(x + r * math.cos(a), y + r * math.sin(a), math.cos(a), math.sin(a)) for a in np.radians(np.arange(15, 360, 30))]
        frames = []
        if spec and spec.get("position") is not None:
            mod = {"MMC": "M", "LMC": "L"}.get(spec.get("modifier"))
            frames.append(("position", [(f"\u00d8{_zone(spec['position'])}", mod)] + [(q, None) for q in spec.get("datums", [])]))
            facts["gdt"]["frames"].append({"feature": f"{len(g)} holes d={g[0]['d']}", "symbol": "position", "zone": spec["position"], "modifier": spec.get("modifier", "RFS"), "datums": spec.get("datums", []), "size_tol": list(spec.get("size_tol", [0.0, 0.0]))})
        ok &= Note(text, targets, frames, tag=_hole_tag(v, g)).place(pg, area)
    for v, r, at, (words, tag) in [(v, r, [p[:2] for p in at], _arc_note(v, r, at)) for v, q in arcs.values() for r, at in sorted(q.items())]:
        n = f"{len(at)}\u00d7 " if len(at) > 1 else ""
        targets = []
        for (px, py), (cx, cy) in at:
            x, y = v.at(px, py)
            q = math.hypot(cx - px, cy - py) or 1.0
            targets += [(x, y, (cx - px) / q, -(cy - py) / q), (x, y, -(cx - px) / q, (cy - py) / q)]
        ok &= Note(f"{n}{words}", targets, tag=tag).place(pg, area)
    for (_, h, a), (v, at) in (bevels or {}).items():
        targets = []
        for pair, _ in at:
            for x, y, out in pair:
                px, py = v.at(x, y)
                mx, my = v.at((v.b[0] + v.b[2]) / 2, (v.b[1] + v.b[3]) / 2)
                ux, uy = np.sign(px - mx) * 0.7071, np.sign(py - my) * 0.7071
                targets.append((px, py, ux, uy) if out else (px, py, -ux, -uy))
        ok &= Note(f"{len(at)}\u00d7 {size(h)} \u00d7 {a:g}\u00b0" if len(at) > 1 else f"{size(h)} \u00d7 {a:g}\u00b0", targets, tag={"bevels": SC.tag(at[0][1]["axis"], [c["big"][0] for _, c in at])}).place(pg, area)
    for spec in (gdt or {}).get("faces", []):
        sym = "flatness" if "flatness" in spec else "parallelism"
        if sym not in spec:
            raise BadJob(f"gdt: face {spec['face']}: only flatness and parallelism can be drawn, got {sorted(set(spec) - {'face', 'datum'})}")
        v, spots = _on_edge(views, spec["face"])
        cells = [(_zone(spec[sym]), None)] + ([(spec["datum"], None)] if sym == "parallelism" else [])
        ok &= bool(spots) and Note("", spots, [(sym, cells)]).place(pg, area)
        facts["gdt"]["frames"].append({"feature": f"face {spec['face']}", "symbol": sym, "zone": spec[sym], "datum": spec.get("datum")})
    return ok


FREE = "Curved and slanting faces without a size: make them from the STEP file."
HOLES_W, HOLES_L = 96.0, 4.9          # the hole table: how wide, and from line to line


def _hole_rows(table):
    """the table's lines: [(letter or "", X, Y, a line of words instead, what the words, X and Y speak of)]"""
    out = []
    for i, (text, _, spots, g, v) in enumerate(table):
        t0 = _hole_tag(v, g)
        for n, t in enumerate(text):
            out.append((chr(65 + i) if n == 0 else "", "", "", t, ({"note": _id("hole", i), **(t0 if n == 0 else {})}, None, None)))
        for j, (x, y, xs, ys) in enumerate(spots):
            a, b = _wrap(x, 32.0, 2.8), _wrap(y, 46.0, 2.8)
            tx, ty = ({"note": _id("row", i, j, w), "row": " ".join(["xyz"[k], *(f"{c * sg + 0.0:.3f}" for c in (v.b[q], *cs))])} for w, q, cs in (("h", 0, xs), ("v", 1, ys)) for k, sg in [v._axis(w)])
            for n in range(max(len(a), len(b))):
                keep = lambda q: q if n == 0 else {"note": q["note"]}
                out.append(("", a[n] if n < len(a) else "", b[n] if n < len(b) else "", "", (None, keep(tx), keep(ty))))
    return out


def _holes_table(pg, rows, x, y):
    """every kind of hole by its letter: what to make, and where, in mm from the corner marked 0"""
    w = HOLES_W
    pg.line("F", [(x, y), (x + w, y)])
    pg.text(x + 1.5, y + 4.4, "Holes", 3.3, bold=True), pg.text(x + 14, y + 4.4, "X from corner 0", SMALL, grey=0.35), pg.text(x + 50, y + 4.4, "Y from corner 0", SMALL, grey=0.35)
    y += 6.2
    for n, (tag, a, b, words, of) in enumerate(rows):
        if tag:
            y += 1.2 if n else 0.0
            pg.line("f", [(x, y), (x + w, y)])
            pg.text(x + 1.5, y + 3.9, tag, 3.3, bold=True)
        if words:
            pg.text(x + 14, y + 3.9, words, 3.0, tag=of[0])
        for c, t, q in ((14, a, of[1]), (50, b, of[2])):
            if t:
                pg.text(x + c, y + 3.8, t, 2.8, tag=q)
        y += HOLES_L
    y += 1.2
    pg.line("F", [(x, y), (x + w, y)])
    return True


def _rows(pts):
    """the even rows of four holes or more, along either direction, each hole in one row at most"""
    out, left = [], list(pts)
    for k in (0, 1):
        for c in sorted({round(p[k], 2) for p in left}):
            q = sorted((p for p in left if abs(p[k] - c) < 0.02), key=lambda p: p[1 - k])
            step = [b[1 - k] - a[1 - k] for a, b in zip(q, q[1:])]
            if len(q) > 3 and max(step) - min(step) < 0.03:
                out.append(q)
                left = [p for p in left if p not in q]
    return out


def _named(pg, at, r, say):
    """a hole's letter, as large as a size, clear of everything and on a short line to the hole: to the first of these places where that can be"""
    w, h = width(say, TEXT, True) / 2, 0.36 * TEXT
    boxes = np.array(pg.boxes, float).reshape(-1, 4)
    for far in np.arange(r + 4.5, r + 20, 1.5):
        for x, y in at:
            for t in np.radians((-45, -135, 45, 135, -60, -120, -30, -150, 60, 120, 30, 150, -75, -105, 75, 105, -15, -165, 15, 165)):
                c, n = math.cos(t), math.sin(t)
                a, b = x + far * c, y + far * n
                out = min((w + 0.7) / max(abs(c), 1e-9), (h + 0.7) / max(abs(n), 1e-9))          # where the line meets the letter
                q = (x + r * c, y + r * n), (a - out * c, b - out * n)
                if far - out - r < 1.0 or pg.hits((a - w, b - h, a + w, b + h), 0.5) or through(boxes, *q) or crossing(pg.lead, *q):
                    continue
                pg.line("d", q), pg.lead.append((*q[0], *q[1]))
                pg.text(a, b + h, say, TEXT, "middle", bold=True)
                return True
    return False


def _letters(pg, v, s):
    """the letter of its kind beside every hole, and the corner the table measures from"""
    ok = True
    for i, (_, pts, _, g, _) in enumerate(v.table):
        r = max([q[0] for q in g[0]["steps"]] + [g[0]["d"]]) / 2 * s
        rows = _rows(pts)
        for p in [p for p in pts if not any(p in q for q in rows)]:
            ok = _named(pg, [v.at(*p)], r, chr(65 + i)) and ok
        for row in rows:          # an even row of equal holes is named once, with how many it has
            ends = sorted((v.at(*row[0]), v.at(*row[-1])), key=lambda q: (q[1], q[0]))
            ok = _named(pg, ends, r, f"{len(row)}\u00d7 {chr(65 + i)}") and ok
    x, y = v.at(v.b[0], v.b[1])
    pg.ops.append(("dot", x, y, 0.9))
    at = next((q for q in ((x - 1.6, y + 3.4, "end"), (x + 1.6, y - 1.6, "start")) if not pg.hits(box(q[0], q[1], "0", SMALL, q[2]), 0.3)), None)
    if at:
        pg.text(at[0], at[1], "0", SMALL, at[2], bold=True)
    return ok and at is not None


FLAT = (150.0, 66.0)          # mm of paper the flat pattern of a bent part may take, beside its views. MY CHOICE
FLAT_SCALES = [1, 1 / 2, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100], [1, 1 / 2, 1 / 4, 1 / 8, 1 / 16, 1 / 32, 1 / 64]          # a pattern is read with a scale rule at the brake: the reductions of ISO 5455, and the halvings an inch rule has
FLAT_ROWS = 4          # hole places across or along the pattern that get sizes of their own; with more, the cutting file has them. MY CHOICE


def _laid(r):
    """the flat pattern of unfold.py turned so that its bend lines stand upright, its scale, and the paper it needs with its sizes:
    {"s", "w", "h", "rings", "round", "bends", "upright", "size", "along", "up"}; along: [(from, to)] sizes below it, up: the same at its left"""
    (a, b), (c, d) = r["bends"][0]["line"]
    turn = abs(c - a) > abs(d - b)
    x0, y0, x1, y1 = r["polygon"].bounds
    at = (lambda p: (y1 - p[1], p[0] - x0)) if turn else (lambda p: (p[0] - x0, p[1] - y0))          # a quarter turn, never a mirror: up stays up
    size_ = (y1 - y0, x1 - x0) if turn else (x1 - x0, y1 - y0)
    row = FLAT_SCALES[1 if _inch() else 0]
    s = next((s for s in row if size_[0] * s <= FLAT[0] and size_[1] * s <= FLAT[1]), row[-1])
    bends = [{**b, "line": [at(p) for p in b["line"]]} for b in r["bends"]]
    round_ = [(*at((h["x"], h["y"])), h["d"] / 2) for h in r["holes"] if h["round"]]
    inner = [[at(p) for p in q.coords] for q in r["polygon"].interiors]
    inner = [q for q in inner if not any(math.hypot(np.mean([p[0] for p in q[:-1]]) - x, np.mean([p[1] for p in q[:-1]]) - y) < 0.1 for x, y, _ in round_)]
    up = sorted((b for b in bends if abs(b["line"][0][0] - b["line"][1][0]) < 0.01), key=lambda b: b["line"][0][0])
    L, B = size_
    places = [sorted({_near(q[k]) for q in round_}) for k in (0, 1)]
    along = [(0.0, b["line"][0][0]) for b in up]
    if len(places[0]) <= FLAT_ROWS:          # each hole from the end it is nearer to, where no bend lies between: that size is true before the bend and after it
        along += [(0.0, c) if c <= L / 2 else (c, L) for c in places[0]]
    rise = [(0.0, c) for c in places[1]] if len(places[1]) <= FLAT_ROWS else []
    out = {"s": s, "rings": [[at(p) for p in r["polygon"].simplify(0.005).exterior.coords], *inner], "round": round_, "bends": bends, "upright": up, "size": size_}
    out["along"], out["up"] = _tiered([*along, (0.0, L)], s), _tiered(rise, s)
    out["left"] = 7.0 * (max((t for *_, t in out["up"]), default=-1) + 1) + (5.0 if rise else 0.0)
    return {**out, "w": max(L * s + 24 + out["left"], 62.0), "h": B * s + 4.2 * len(bends) + 20 + 7.0 * (max(t for *_, t in out["along"]) + 1)}


def _near(c):
    return round(float(c), 2)


def _tiered(spans, s):
    """[(from, to, middle of its text, tier)]: the short sizes nearest the part, two in one row only where they stay apart. A text too long for its size stands past the end of it,
    inwards, or outside the part where another size's line would run through it"""
    spans = sorted({(a, b) for a, b in spans if b - a > 0.01}, key=lambda q: q[1] - q[0])
    ends, out = {c * s for q in spans for c in q}, []
    for a, b in spans:
        w, a_, b_ = width(size(b - a), SMALL + 0.5), a * s, b * s
        m = (a_ + b_) / 2
        if w + 2 > b_ - a_:
            ways = [b_ + 5 + w / 2, a_ - 5 - w / 2]
            m = next((m for m in (ways if a < 0.01 else ways[::-1]) if not any(m - w / 2 - 0.5 < c < m + w / 2 + 0.5 for c in ends)), ways[1 if a < 0.01 else 0])
        lo, hi = min(a_, m - w / 2), max(b_, m + w / 2)
        t = next(t for t in range(99) if not any(q[5] == t and lo < q[4] + 2 and q[3] - 2 < hi for q in out))
        t = max([t, *(q[5] + 1 for q in out if a - 0.01 <= q[0] and q[1] <= b + 0.01)])          # a longer size stands outside the ones it holds
        out.append((a, b, m, lo, hi, t))
    return [(a, b, m, t) for a, b, m, _, _, t in out]


def _flat_pattern(pg, q, x, y):
    """the sheet before bending, with what the person who marks it out and the one at the brake need: every hole from the edges, each bend line, which way it goes, how far and how tight"""
    s, (L, B) = q["s"], q["size"]
    x0, top = x + q["left"] + (q["w"] - q["left"] - 12 - L * s) / 2, y + 4 + 4.2 * len(q["bends"])
    at = lambda p: (x0 + p[0] * s, top + (B - p[1]) * s)
    for ring in q["rings"]:
        pg.line("v", [at(p) for p in ring])
    for a, b, r in q["round"]:
        cx, cy = at((a, b))
        pg.circle("v", cx, cy, r * s)
        n = r * s + 1.2
        pg.line("c", [(cx - n, cy), (cx + n, cy)]), pg.line("c", [(cx, cy - n), (cx, cy + n)])
    for n, b in enumerate(q["bends"]):
        (ax, ay), (bx, by) = sorted((at(p) for p in b["line"]), key=lambda p: p[1])
        high = y + 4.2 * (n + 1)
        pg.line("c", [(ax, high + 1.2 if b in q["upright"] else ay), (bx, by + 2)])
        words = f"Bend {b['dir']} {b['angle_deg']:.4g}\u00b0, R{size(b['r_inner'])} inside"
        half = width(words, SMALL + 0.3) / 2
        pg.text(min(max(ax, x + half), x + q["w"] - half), high if b in q["upright"] else ay - 1.2, words, SMALL + 0.3, "middle")
    low, h_ = top + B * s, SMALL + 0.5
    bent = {_near(b["line"][0][0]) for b in q["upright"]}

    def one(a, b, m, on, text, turn):          # a, b and on are on paper; a size too short for its arrows gets them from outside
        pt = (lambda t: (on, t)) if turn else (lambda t: (t, on))
        u, far = (0, 1) if turn else (1, 0), b - a >= 7.0
        w = width(text, h_) / 2
        pg.line("d", [pt(min(a - (0 if far else 4), m - w if m < a else a)), pt(max(b + (0 if far else 4), m + w if m > b else b))])
        k = 1 if far else -1
        arrow(pg, *pt(a), -u[0] * k, -u[1] * k), arrow(pg, *pt(b), u[0] * k, u[1] * k)
        up_ = turn and width(text, h_) <= 5.0
        pg.text(*((on - 1, m + (0.36 * h_ if up_ else 0)) if turn else (m, on - 1)), text, h_, "end" if up_ else "middle", turn=turn and not up_)
    for a, b, m, t in q["along"]:
        y_ = low + 7.0 * (t + 1)
        for c in (a, b):
            e = at((c, 0))[0]
            hole = min((v for u, v, _ in q["round"] if abs(u - c) < 0.02), default=None) if _near(c) not in bent and 0.01 < c < L - 0.01 else None
            pg.line("d", [(e, low + 2.5 if _near(c) in bent else low + 1 if hole is None else at((c, hole))[1] + 1.5), (e, y_ + 1)])
        one(at((a, 0))[0], at((b, 0))[0], x0 + m, y_, size(b - a), False)
    for a, b, m, t in q["up"]:
        x_ = x0 - 7.0 * (t + 1)
        first = min(u for u, v, _ in q["round"] if abs(v - b) < 0.02)
        pg.line("d", [(x0 - 1, low), (x_ - 1, low)]), pg.line("d", [(at((first, b))[0] - 1.5, at((0, b))[1]), (x_ - 1, at((0, b))[1])])
        one(at((0, b))[1], low, low - m, x_, size(b - a), True)
    e = x0 + L * s
    for v in (top, low):
        pg.line("d", [(e + 1, v), (e + 7, v)])
    one(top, low, (top + low) / 2, e + 6, size(B), True)
    pg.text(x0 + L * s / 2, low + 7.0 * (max(t for *_, t in q["along"]) + 1) + 5, f"Flat pattern, {scale_text(s)}", NAMED_H, "middle", grey=0.25)


def _table(pg, data, x, y):
    w, a = 62.0, 33.0
    for i, (k, v) in enumerate(data):
        t = y + 6.0 * i
        pg.line("f", [(x, t), (x + w, t)])
        pg.text(x + 1.5, t + 4.1, str(k), SMALL + 0.3, grey=0.35), pg.text(x + a, t + 4.2, str(v), SMALL + 0.5)
    t = y + 6.0 * len(data)
    pg.line("f", [(x, t), (x + w, t)])
    return True


def _fit(text, room, h, bold=False):
    while width(text, h, bold) > room and len(text) > 4:
        text = text[:-2].rstrip(" ,.") + "\u2013"
    return text


def _wrap(text, room, h):
    out, line = [], ""
    for w in text.split():
        if width(f"{line} {w}".strip(), h) > room and line:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    return out + [line] if line else out


def material(name):
    """a material as the window names it; outside the app its own name without the underscores"""
    try:
        from ..app.catalog import STEELS
        from ..app.checks import LABELS
        known = {**LABELS, **{m["value"]: m["label"] for m in STEELS}}
    except ImportError:
        known = {}
    text = known.get(name, str(name).replace("_", " ")) if name else ""
    return text[:1].upper() + text[1:]


# One system to a sheet: in millimetres ISO 2768-m with frames to ISO 1101, in inches an inch tolerance with frames to ASME Y14.5. The inch steps are ours: ISO 2768-m gives 0.1 mm
# up to 6 mm, 0.2 to 30, 0.3 to 120 and 0.5 to 400 (nx.ISO2768_M), which is 0.004, 0.008, 0.012 and 0.020 in, and half a degree on an angle with a 10 to 50 mm leg
INCH_TOL = "Sizes with no tolerance of their own: \u00b10.005 in up to 1/4 in, \u00b10.01 in up to 4 in, \u00b10.02 in above that, angles \u00b10.5\u00b0 (our choice)."
ROUGH = "Ra 3.2 \u00b5m"          # what a machine shop gives unless asked for finer: "the standard as-machined Ra is 3.2 \u00b5m (125 \u00b5in)", hubs.com knowledge base, surface finishes for CNC machining (read 2 Jan 2027)
SERIES = "PHLASMA_DRAWING"          # set by the app for a run: "PH-7D4E32 2", the drawing number every version of this design keeps, and the version


def number(shape, meta):
    """(drawing number, revision) of a sheet: the run's own number with the part's place in the set, and the run's version. Without a run the number comes from the shape, its
    name and its material, so two parts that differ never share one"""
    if meta.get("number"):
        return str(meta["number"]), str(meta.get("revision") or 1)
    at = os.environ.get(SERIES, "").split()
    if len(at) == 2 and re.fullmatch(r"PH-[0-9A-F]{6}", at[0]) and at[1].isdigit():
        return f"{at[0]}-{int(meta.get('place') or 1):02d}", at[1]
    bb = shape.bounding_box()
    c = shape.center()
    key = [meta.get("part"), meta.get("material"), *(f"{float(v):.2f}" for v in (*bb.size, shape.volume, shape.area, c.X - bb.min.X, c.Y - bb.min.Y, c.Z - bb.min.Z))]
    return "PH-" + hashlib.sha256(repr(key).encode()).hexdigest()[:6].upper(), "1"


UPRIGHT = 5.5          # mm, the widest text that stands upright beside an upright size line when it has no room between the arrows. MY CHOICE
DEEP = 50.0, 42.0          # mm, the tallest the title block gets so that its notes stay readable: on a large sheet, on a small one. MY CHOICE


def _notes(meta, info, gdt, W):
    """the numbered notes of the title block on a sheet this wide -> {"lines": [(y, x, text, tag)] from the block's corner, "h": their height, "low": where they end, "deep": the block's height}.
    The block grows with what there is to say before the letters get small"""
    how, inch = meta.get("finish"), _inch()          # "cut": machined; "profile": an outline cut from plate, whose edges may stay as they come, save the ones in meta["fine"]; "wood"
    fine, rough = meta.get("fine"), ROUGH + (" (125 \u00b5in)" if inch else "")
    note = ["Simulation only. Nothing has been built or measured. No engineer has checked it."]
    units_ = ["Sizes are in inches, with millimetres in brackets." + (" Fractions are to the nearest 1/32 in." if inch == "wood" else "") + (" The notes after this one are in millimetres." if meta.get("note") and meta.get("place") else "")] if inch else []
    if meta.get("only"):          # a thing that is ordered, not cut: the notes about cut faces and general tolerances are not for it
        note += units_ + [both(x) for x in meta["only"]]
    else:
        if how == "wood":          # what a hand-made wooden part is held to, and the last paper before oil or varnish (both ours)
            note.append("Keep every size within " + ("1/32 in." if inch else "1 mm.") + " Sand to 180 grit.")
        else:
            note.append((INCH_TOL if inch else "General tolerance ISO 2768-m.") + " No special fit unless a note says so." + ("" if how in ("cut", "profile") else " No surface finish asked for."))
            if how == "cut":
                note.append(f"Cut faces {rough}, faces of the stock as bought.")
            elif how == "profile":
                note.append("Edges may stay as the laser or waterjet leaves them" + (f", except {fine}: {rough}." if fine else "."))
        if gdt:
            note.append(f"Frames: {'ASME Y14.5' if inch else 'ISO 1101'}." + (" A boxed size is exact: the frame on the hole gives its tolerance." if gdt == "boxed" else ""))
        note += units_ + ([FREE] if meta.get("free") else []) + ([both(info)] if info else [])
        said = (meta["note"] if meta.get("place") else both(meta["note"])) if meta.get("note") else ""
        note += re.split(r"(?<=[a-z\])\d]\.) (?=[A-Z])", said) if len(said) > 140 else [said] if said else []          # a long one is several jobs, and each gets its number
    k = (W - 2 * EDGE) / 400.0
    room = (128 if W > 400 else 150) * k - 5
    got = None
    for h in (3.0, 2.8, 2.5, 2.3, 2.1) if W > 400 else (2.5, 2.3, 2.1):
        L, y, hang = [], 5.0, width("0. " if len(note) < 10 else "00. ", h) + 0.6
        for n, para in enumerate(note, 1):
            L.append((y, 2.5, f"{n}.", None))
            for ln in _wrap(para, room - hang, h):
                L.append((y, 2.5 + hang, ln, {"free": "1"} if para == FREE and "STEP" in ln else None))
                y += 1.35 * h
            y += 0.2 * h
        low = y - 1.35 * h
        got = {"lines": L, "h": h, "low": low, "deep": min(max(BLOCK, low + 1.0), DEEP[W < 400])}
        if low + 1.0 <= DEEP[W < 400]:
            break
    return got


def _block(pg, title, meta, s, paper, info, gdt, fast):
    """border and title block in plain words"""
    W, H = pg.w, pg.h
    l, r, b = EDGE, W - EDGE, H - EDGE
    N = _notes(meta, info, gdt, W)
    t = b - N["deep"]
    pg.line("F", [(l, EDGE), (r, EDGE), (r, b), (l, b), (l, EDGE)])
    pg.line("F", [(l, t), (r, t)])
    k = (r - l) / 400.0          # A4 gets the same block, narrower
    col = [l + c * k for c in ((0, 128, 236, 296, 345, 400) if W > 400 else (0, 150, 244, 302, 348, 400))]
    for x in col[1:5]:
        pg.line("f", [(x, t), (x, b)])
    row = N["deep"] / 3
    for n in (1, 2):
        pg.line("f", [(col[1], t + row * n), (col[5 if n == 1 else 4], t + row * n)])

    def cell(c, n, name, text, big=False):
        x, room = col[c] + 2, col[c + 1] - col[c] - 4
        y = t + row * n
        pg.text(x, y + 3.2, name, 2.0, grey=0.35)
        h = 4.4 if big else 3.2
        pg.text(x, y + (8.6 if big else 8.2), _fit(str(text), room, h, big), h, bold=big)
    how, inch = meta.get("finish"), _inch()
    fine, cut = meta.get("fine"), how == "cut"
    for y_, x_, ln, tag in N["lines"]:
        pg.text(l + x_, t + y_, ln, N["h"], tag=tag)
    pg.low = t + N["low"]          # where the last note ends: a part with more to say than this block holds needs the larger sheet
    cell(1, 0, "Part", meta.get("part") or _tidy(title), True)
    cell(1, 1, "Material", material(meta.get("material")) or "Not stated on this sheet")
    cell(1, 2, "Stock" if meta.get("thickness") else "Sizes in", both(f"{_plain(meta['thickness'], 2)} mm plate" if isinstance(meta.get("thickness"), (int, float)) else meta.get("thickness")) or ("Inches [mm]" if inch else "Millimetres"))
    cell(2, 0, "Drawing number", meta["number"]), cell(3, 0, "Revision", meta["revision"])
    cell(4, 0, "Date", meta.get("date") or time.strftime("%-d %b %Y" if os.name != "nt" else "%d %b %Y"))
    cell(2, 1, "Scale", scale_text(s)), cell(3, 1, "Sheet", f"{paper}, {PRINTED[paper]}" if W > 400 and paper in PRINTED else paper)
    cell(2, 2, "Make" if meta.get("quantity") else "Drawn by", meta.get("quantity") or "PHLASMA")
    x, y = col[3] + 2, t + 2 * row          # the surface symbol of ISO 1302: a tick, closed with a bar where the face is cut
    pg.text(x, y + 3.2, "Surfaces", 2.0, grey=0.35)
    if how in ("profile", "wood"):
        pg.text(x, y + 8.2, _fit("See the note" if fine else "As cut" if how == "profile" else "Sanded, 180 grit", col[4] - col[3] - 4, 3.2), 3.2)
    v = [(x + 0.4, y + 7.0), (x + 1.8, y + 9.4), (x + 4.6, y + 4.6)]
    if how not in ("profile", "wood"):
        pg.line("f", [*v, (x + (14.5 if cut else 4.6), y + 4.6)])
    if cut:
        pg.line("f", [v[0], (v[0][0] + 2.8, v[0][1])])
        pg.text(x + 5.2, y + 8.6, ROUGH.replace(" \u00b5m", ""), 2.8)
    mid = t + 2 * row
    pg.text(col[4] + 2, t + row + 3.2, "Third angle, inches [mm]" if inch else "Third angle, mm", 2.0, grey=0.35)          # the ISO symbol: a cone from its side and its end
    x, y = col[4] + 7, mid + 1.5
    pg.line("f", [(x, y - 1.6), (x + 7, y - 3.2), (x + 7, y + 3.2), (x, y + 1.6), (x, y - 1.6)]), pg.line("c", [(x - 1.5, y), (x + 8.5, y)])
    x += 16
    pg.circle("f", x, y, 3.2), pg.circle("f", x, y, 1.6), pg.line("c", [(x - 4.6, y), (x + 4.6, y)]), pg.line("c", [(x, y - 4.2), (x, y + 4.2)])


# ---------------------------------------------------------------- writing
FONT = '"DM Sans",Helvetica,Arial,"Liberation Sans",sans-serif'
NAMED = '"Space Grotesk",' + FONT
TTF = {"R": "DMSans-400.ttf", "B": "SpaceGrotesk-600.ttf"}


def _ttf(k):
    with open(os.path.join(FONTS, TTF[k]), "rb") as f:
        return f.read()


def font_css():
    """the two typefaces as rules for an SVG's own style"""
    return "".join(f'@font-face{{font-family:"{n}";font-weight:{w};src:url(data:font/ttf;base64,{base64.b64encode(_ttf(q)).decode()})}}' for q, n, w in (("R", "DM Sans", 400), ("B", "Space Grotesk", 600)))


def _esc(t):
    return str(t).replace("&", "&amp;").replace("<", "&lt;")


def svg(pg, title, desc=""):
    grey = lambda g: "#%02x%02x%02x" % ((round(255 * g),) * 3)
    css = "".join(f".{k if k != 'F' else 'ff'}{{stroke:{grey(g)};stroke-width:{w};fill:none{';stroke-dasharray:' + ' '.join(map(str, d)) if d else ''}}}" for k, (w, d, g) in PEN.items())
    L = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{pg.w:g}mm" height="{pg.h:g}mm" viewBox="0 0 {pg.w:g} {pg.h:g}" role="img"><title>{_esc(title)}</title><desc>{_esc(desc)}</desc>',
         f"<style>{css}{font_css()}.v,.t{{stroke-linejoin:round;stroke-linecap:round}}text{{font-family:{FONT};fill:#000}}text[font-weight]{{font-family:{NAMED}}}</style>", f'<rect width="{pg.w:g}" height="{pg.h:g}" fill="#fff"/>']
    for o in pg.ops:
        if o[0] == "line":
            L.append(f'<polyline class="{o[1] if o[1] != "F" else "ff"}" points="' + " ".join(f"{x:.2f},{y:.2f}" for x, y in o[2]) + '"/>')
        elif o[0] == "circle":
            L.append(f'<circle class="{o[1]}" cx="{o[2]:.2f}" cy="{o[3]:.2f}" r="{o[4]:.2f}"/>')
        elif o[0] == "dot":
            L.append(f'<circle cx="{o[1]:.2f}" cy="{o[2]:.2f}" r="{o[3]}"/>')
        elif o[0] == "fill":
            L.append('<polygon points="' + " ".join(f"{x:.2f},{y:.2f}" for x, y in o[1]) + '"/>')
        else:
            _, x, y, s, h, anchor, turn, bold, g, tag = o
            L.append(f'<text x="{x:.2f}" y="{y:.2f}" font-size="{h:g}"' + (f' text-anchor="{anchor}"' if anchor != "start" else "") + (f' transform="rotate(-90 {x:.2f} {y:.2f})"' if turn else "") + (' font-weight="600"' if bold else "") + (f' style="fill:{grey(g)}"' if g else "") + f' textLength="{width(s, h, bold):.2f}" lengthAdjust="spacingAndGlyphs"' + "".join(f' data-{k}="{_esc(v)}"' for k, v in tag.items()) + f">{_esc(s)}</text>")
    return "\n".join(L + ["</svg>"])


def pdf_type(n):
    """the two typefaces as six PDF objects numbered from n: text is font n, names are font n + 1"""
    def font(key, name, desc):
        w = WIDTH[key]
        of = [w.get(bytes([c]).decode("cp1252", "replace"), w["_missing"]) for c in range(32, 256)]
        return f"<</Type/Font/Subtype/TrueType/BaseFont/{name}/Encoding/WinAnsiEncoding/FirstChar 32/LastChar 255/Widths[{' '.join(map(str, of))}]/FontDescriptor {desc} 0 R>>".encode()

    def about(name, box_, up, down, file, weight):
        return f"<</Type/FontDescriptor/FontName/{name}/Flags 32/FontBBox[{box_}]/ItalicAngle 0/Ascent {up}/Descent {down}/CapHeight 700/StemV {weight}/FontFile2 {file} 0 R>>".encode()

    def program(k):
        raw = _ttf(k)
        z = zlib.compress(raw)
        return f"<</Length {len(z)}/Length1 {len(raw)}/Filter/FlateDecode>>stream\n".encode() + z + b"\nendstream"
    one, two = "PHLSMA+DMSans-Regular", "PHLSMB+SpaceGrotesk-SemiBold"
    return [font("R", one, n + 2), font("B", two, n + 3), about(one, "-27 -260 1057 992", 992, -310, n + 4, 80), about(two, "-59 -292 952 984", 984, -292, n + 5, 110), program("R"), program("B")]


def pdf(pg, title):
    """the same strokes as a one-page PDF with its type inside; written here, so nothing has to be installed"""
    k = 72 / 25.4
    n = lambda v: f"{v:.3f}".rstrip("0").rstrip(".") or "0"
    X, Y = (lambda x: n(x * k)), (lambda y: n((pg.h - y) * k))
    C = ["1 J 1 j"]

    def pen(name):
        w, d, g = PEN[name]
        return f"{n(w * k)} w {n(g)} G [{' '.join(n(q * k) for q in d or ())}] 0 d"

    def ring(x, y, r):
        c = 0.5523 * r
        P = [(x + r, y), (x + r, y + c), (x + c, y + r), (x, y + r), (x - c, y + r), (x - r, y + c), (x - r, y), (x - r, y - c), (x - c, y - r), (x, y - r), (x + c, y - r), (x + r, y - c), (x + r, y)]
        q = [f"{X(a)} {Y(b)}" for a, b in P]
        return f"{q[0]} m " + " ".join(f"{q[i]} {q[i + 1]} {q[i + 2]} c" for i in (1, 4, 7, 10))
    for o in pg.ops:
        if o[0] == "line":
            C.append(pen(o[1]) + " " + f"{X(o[2][0][0])} {Y(o[2][0][1])} m " + " ".join(f"{X(x)} {Y(y)} l" for x, y in o[2][1:]) + " S")
        elif o[0] == "circle":
            C.append(f"{pen(o[1])} {ring(*o[2:5])} S")
        elif o[0] == "dot":
            C.append(f"0 g {ring(*o[1:4])} f")
        elif o[0] == "fill":
            C.append("0 g " + f"{X(o[1][0][0])} {Y(o[1][0][1])} m " + " ".join(f"{X(x)} {Y(y)} l" for x, y in o[1][1:]) + " f")
        else:
            _, x, y, s, h, anchor, turn, bold, g, _ = o
            a = {"start": 0.0, "middle": 0.5, "end": 1.0}[anchor] * width(s, h, bold)
            x, y = (x, y + a) if turn else (x - a, y)
            raw = s.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").decode("cp1252")
            C.append(f"BT /{'B' if bold else 'R'} {n(h * k)} Tf {n(g)} g {'0 1 -1 0' if turn else '1 0 0 1'} {X(x)} {Y(y)} Tm ({raw}) Tj ET")
    body = zlib.compress("\n".join(C).encode("cp1252"))
    hexed = "<" + ("\ufeff" + title).encode("utf-16-be").hex() + ">"

    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {n(pg.w * k)} {n(pg.h * k)}]/Contents 4 0 R/Resources<</Font<</R 5 0 R/B 6 0 R>>>>>>".encode(),
            f"<</Length {len(body)}/Filter/FlateDecode>>stream\n".encode() + body + b"\nendstream", *pdf_type(5), f"<</Title {hexed}/Producer(PHLASMA)>>".encode()]
    out, at = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    ref = len(out)
    return out + f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(b"%010d 00000 n \n" % a for a in at) + f"trailer<</Size {len(objs) + 1}/Root 1 0 R/Info 11 0 R>>\nstartxref\n{ref}\n%%EOF\n".encode()


def dxf(pg, path, s):
    """the sheet in full-size millimetres: a line of the part measures what it is, and paper sizes (text, frame) are scaled up to suit"""
    import ezdxf
    from ezdxf.enums import TextEntityAlignment as A
    doc = ezdxf.new("R2010", setup=["linetypes"])
    doc.units = ezdxf.units.MM
    doc.header["$LTSCALE"] = 0.4 / s
    for name, color, lt in (("VISIBLE", 7, "CONTINUOUS"), ("HIDDEN", 8, "DASHED"), ("CENTRE", 1, "CENTER"), ("DIMENSIONS", 5, "CONTINUOUS"), ("HATCH", 8, "CONTINUOUS"), ("TEXT", 7, "CONTINUOUS"), ("FRAME", 7, "CONTINUOUS")):
        doc.layers.add(name, color=color, linetype=lt)
    doc.styles.add("SANS", font="arial.ttf")
    msp, q = doc.modelspace(), 1 / s
    P = lambda x, y: (x * q, (pg.h - y) * q)
    for o in pg.ops:
        if o[0] == "line":
            msp.add_lwpolyline([P(*p) for p in o[2]], dxfattribs={"layer": LAYER[o[1]]})
        elif o[0] == "circle":
            msp.add_circle(P(o[2], o[3]), o[4] * q, dxfattribs={"layer": LAYER[o[1]]})
        elif o[0] == "fill":
            p = [P(*c) for c in o[1]]
            msp.add_solid([p[0], p[1], p[2], p[2]], dxfattribs={"layer": "DIMENSIONS"})
        elif o[0] == "text":
            _, x, y, t, h, anchor, turn, *_ = o
            msp.add_text(t, dxfattribs={"layer": "TEXT", "height": 0.72 * h * q, "rotation": 90 if turn else 0, "style": "SANS"}).set_placement(P(x, y), align={"start": A.LEFT, "middle": A.CENTER, "end": A.RIGHT}[anchor])
    doc.header["$INSUNITS"] = 4
    doc.saveas(path)
