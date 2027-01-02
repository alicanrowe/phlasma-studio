"""Right or wrong said apart: a right part under a sheet full of dimension ink must not be called wrong, a wrong one must be called wrong and not merely "not fully checked". Parts and sheets as in cases_verdict6.

Three ways to read the status of part_check:
  word     only "ok" passes (as in cases_verdict6)
  calm     for a right part whose sheet leaves something open: "ok" and "not_fully_checked" pass, "check_failed" is the false alarm
  firm     for a part that plainly differs from what is drawn or printed: only "check_failed" counts as caught; "not_fully_checked" is scored as a false pass
`named` adds: the two readings that contradict each other must be listed under sheet_conflict.

Before this round read_sheet took no `count` on a dimension: the frozen baseline refuses those cases."""
import math

import build123d as bd
import numpy as np
from PIL import Image

from tests.breakit import cases_verdict6 as A
from tests.breakit.cases_draw4 import cyl, box
from tests.breakit.cases_read3 import SS, Sheet
from tests.breakit.cases_verdict6 import (B_END, B_R5, B_ROWS, B_SIDE, B_TOP, B_ISO, B_VIEWS, LEN, R63, ROWS, TOP, VIEWS, V_ISO, V_SEC, V_TOP, arc, draw, full, hole4, px, word, within)
from tests.breakit.harness import Case

E = 1e-6


def calm(r):
    return ("refused" if r["status"] == "bad_job" else "fail" if r["status"] == "check_failed" else "pass"), word(r)[1]


def firm(r):
    return ("refused" if r["status"] == "bad_job" else "fail" if r["status"] == "check_failed" else "pass"), word(r)[1]


def named(r, *ids):
    v, d = calm(r)
    t = str(r.get("checks", {}).get("sheet_conflict", ""))
    return ("fail" if v == "pass" and (r["status"] == "ok" or not all(i in t for i in ids)) else v), d + " " + t[:200]


# ---- more features for both solids: boxes and bores taken out, in the part, in the formula and in its edges
def less(p, boxes=(), bores=()):
    for b in boxes:
        p -= box(*b)
    for x, y, r, z0, z1 in bores:
        p -= cyl(x, y, z0, z1, r)
    return p


def less_in(f, boxes, bores):
    def g(Q):
        on = f(Q)
        for x0, y0, z0, x1, y1, z1 in boxes:
            on &= ~within(Q, x0 - 2 * E, y0 - 2 * E, z0 - 2 * E, x1 + 2 * E, y1 + 2 * E, z1)
        for x, y, r, z0, z1 in bores:
            on &= ~((np.hypot(Q[:, 0] - x, Q[:, 1] - y) <= r + E) & (Q[:, 2] > z0 - E) & (Q[:, 2] < z1 + E))
        return on
    return g


def less_edges(c, boxes, bores, top):
    c = list(c)
    for x0, y0, z0, x1, y1, _ in boxes:
        c += hole4(x0, y0, x1, y1, z0, top)
    for x, y, r, _, _ in bores:
        for z in (0, top):
            c.append(arc((x, y), r, 0, 360, lambda a, b, z=z: (a, b, z)))
    return c


def line(s, v, a, b, w=None, chain=False):
    p, q = np.array(px(v, a)), np.array(px(v, b))
    if not chain:
        return s.line(p, q, w)
    n, u, t = np.hypot(*(q - p)), (q - p) / np.hypot(*(q - p)), 0.0
    while t < n:
        for d, on in ((24, 1), (5, 0), (5, 1), (5, 0)):
            if on and t < n:
                s.line(p + t * u, p + min(n, t + d) * u, w)
            t += d


@A.once
def plate_sheet(pen=(1.6, 1.6), boxes=(), bores=(), dims=(), ink=None):
    """pen: widths of the part's lines and of everything else"""
    s = Sheet(w=1850, h=1150)
    s.w = pen[0]
    f, c = less_in(A._plate_in, boxes, bores), less_edges(A._plate_edges(), boxes, bores, 12)
    r = lambda x0, z0, x1, z1: [(x0, 23, z0), (x1, 23, z0), (x1, 23, z1), (x0, 23, z1), (x0, 23, z0)]
    for v in (V_TOP, V_SEC, V_ISO):
        draw(s, v, f, c, [r(0, 0, 20, 12), r(40, 0, 42, 12), [(50, 23, 0), (80, 23, 0), (80, 23, 12), (68, 23, 12), (68, 23, 7), (52, 23, 7), (52, 23, 12), (50, 23, 12), (50, 23, 0)]] if v is V_SEC else [])
    s.w = pen[1]
    T, S = (lambda *p: px(V_TOP, p)), (lambda *p: px(V_SEC, p))
    s.dim(T(0, 0, 12), T(80, 0, 12), -60, "80.0"), s.dim(T(0, 0, 12), T(0, 50, 12), 40, "50.0"), s.dim(S(80, 23, 12), S(80, 23, 0), 50, "12.0")
    for a, b, off, t, v, *k in dims:
        s.dim(px(v, a), px(v, b), off, t, **(k[0] if k else {}))
    g = math.sqrt(.5)
    for p, u, r in ((T(6 - 6 * g, 44 + 6 * g, 12), -1, 6), (T(77 + 3 * g, 47 + 3 * g, 12), 1, 3)):
        s.leader(p, (p[0] + 45 * u, p[1] - 62), f"R{r}", kind="radius")
    if ink:
        ink(s)
    return s


@A.once
def bracket_sheet(pen=(1.6, 1.6), boxes=(), bores=(), dims=(), ink=None):
    s = Sheet(w=1800, h=1150)
    s.w = pen[0]
    for v in (B_SIDE, B_TOP, B_END, B_ISO):
        draw(s, v, less_in(A._bracket_in, boxes, bores), less_edges(A._bracket_edges(), boxes, bores, 8))
    s.w = pen[1]
    S, T = (lambda *p: px(B_SIDE, p)), (lambda *p: px(B_TOP, p))
    s.dim(S(0, 0, 0), S(60, 0, 0), -45, "60.0"), s.dim(T(0, 0, 0), T(0, 40, 0), 36, "40.0"), s.dim(S(0, 0, 0), S(0, 0, 38), 36, "38.0"), s.dim(S(60, 0, 8), S(60, 0, 0), 30, "8.0")
    for a, b, off, t, v, *k in dims:
        s.dim(px(v, a), px(v, b), off, t, **(k[0] if k else {}))
    p = S(13 - 5 * math.sqrt(.5), 0, 13 - 5 * math.sqrt(.5))
    s.leader(p, (p[0] + 90, p[1] - 90), "R5", kind="radius")
    if ink:
        ink(s)
    return s


def bore_note(s, v, c, r, text, count):
    """a leader to the rim of a bore, with its count"""
    p = px(v, (c[0] + r * math.sqrt(.5), c[1] - r * math.sqrt(.5), c[2]))
    s.leader(p, (p[0] + 40, p[1] + 40), text, kind="diameter")
    s.dims[-1].update(value=text.split("Ø")[1], count=count)


# ---- dev
FOUR = [(8, 8, 2.5, -1, 13), (72, 8, 2.5, -1, 13), (10, 38, 2.5, -1, 13), (70, 40, 2.5, -1, 13)]
HOLES = lambda n: {"id": "small", "type": "holes", "d_mm": 5, "count": n, "through": True}
DIA5 = {"id": "d5", "type": "dimension", "kind": "diameter", "value": "5", "of": [{"round": [10.5, 8, 6]}], "reads": "d5"}
FOURX = lambda s: bore_note(s, V_TOP, (8, 8, 12), 2.5, "4X Ø5", 4)
GROOVE = (12, 36, 9, 60, 39, 13)
W20 = {"id": "w", "type": "dimension", "value": "20.0", "of": [{"plane": [20, 20, 6]}, {"plane": [40, 20, 6]}], "reads": "d3"}
TWICE = ((0, 23, 12), (80, 23, 12), 60, "80.3", V_SEC)
NOTE = "the sheet prints 80.0 and 80.3 for it"


def crowd(s):
    """centre lines, a centre cross, a leader over the pocket and a note on the face"""
    line(s, V_TOP, (-3, 23, 12), (83, 23, 12), chain=True), line(s, V_TOP, (46, 17, 12), (46, 29, 12), chain=True)
    p = px(V_TOP, (60, 23, 12))
    s.line(p, (p[0] - 60, p[1] - 90)), s.text((p[0] - 60, p[1] - 104), "POCKET")
    s.text(px(V_TOP, (30, 40, 12)), "SIDE B")


def near_edge(s):
    """a dimension line 8 px under the lower edge, as long as half of it, and its extension lines"""
    a, b = px(V_TOP, (20, 0, 12)), px(V_TOP, (40, 0, 12))
    s.line((a[0], a[1] + 8), (b[0], b[1] + 8)), s.tip((a[0], a[1] + 8), (-1, 0)), s.tip((b[0], b[1] + 8), (1, 0))


def seam(w):
    """a line across the pocket from wall to wall, in the width w: where a smooth surface runs into the next, a sheet draws it thin; a step is drawn as wide as the outline"""
    return lambda s: line(s, V_SEC, (60, 23, 7), (60, 23, 12), w)


def shaded(v, light, dark, turn, steps=14):
    """the picture in box v laid out in grey, as a CAD system shades it: tones between light and dark across it, in bands, and every second face a shade darker; the lines stay"""
    def ink(s):
        from scipy.ndimage import binary_fill_holes, label
        k = SS
        a = np.array(s.im)
        x0, y0, x1, y1 = (c * k for c in v["box"])
        b = a[y0:y1, x0:x1].astype(float)
        body = binary_fill_holes(b < 128)
        yy, xx = np.mgrid[0:b.shape[0], 0:b.shape[1]]
        t = np.cos((xx * math.cos(turn) + yy * math.sin(turn)) / (110 * k))
        t = np.round((t + 1) / 2 * steps) / steps
        face = label(b > 128)[0] % 2
        b = np.where(body, np.minimum(b, light + (dark - light) * t - 14 * face), b)
        a[y0:y1, x0:x1] = b.astype(a.dtype)
        s.im.paste(Image.fromarray(a))
    return ink


TONE = shaded(V_ISO, 225, 130, 0.6)


# ---- held out
def bend(w):
    """the line where the bend of the foot runs out into the base, seen from above"""
    return lambda s: line(s, B_TOP, (17, 0, 8), (17, 40, 8), w)


B_TONE = shaded(B_ISO, 200, 95, -1.1, 40)
TWO = [(20, 8, 2.0, -1, 9), (20, 32, 2.0, -1, 9)]
TWOX = lambda s: bore_note(s, B_TOP, (20, 8, 8), 2.0, "2X Ø4", 2)
B_HOLES = lambda n: {"id": "small", "type": "holes", "d_mm": 4, "count": n, "through": True}
DIA4 = {"id": "d4", "type": "dimension", "kind": "diameter", "value": "4", "of": [{"round": [22, 8, 4]}], "reads": "d5"}
CHAIN = [((0, 0, 38), (8, 0, 38), 40, "8.0", B_SIDE), ((8, 0, 8), (60, 0, 8), 250, "52.5", B_SIDE)]
CUT = (50, 6, 5, 56, 34, 9)
UP = {"id": "up", "type": "dimension", "value": "12.0", "of": [{"plane": [4, 20, 20]}, {"plane": [4, 20, 32]}], "reads": "d4"}


def stack(s):
    """two stacked dimension lines across the upright, seen from the back, a centre line, and a note on the base"""
    line(s, B_END, (0, 20, -3), (0, 20, 41), chain=True), line(s, B_SIDE, (-3, 0, 26), (11, 0, 26), chain=True)
    s.text(px(B_TOP, (20, 31, 8)), "NO PAINT")
    for z in (24, 28):
        a, b = px(B_END, (0, 13, z)), px(B_END, (0, 27, z))
        s.line(a, b), s.tip(a, (1 if a[0] > b[0] else -1, 0)), s.tip(b, (1 if b[0] > a[0] else -1, 0))


def corners(p, *c, r=3.0):
    return bd.fillet([e for e in p.edges() if any(abs((e @ .5).X - x) < E and abs((e @ .5).Y - y) < E for x, y in c) and abs((e @ 0).Z - (e @ 1).Z) > 7], r)


def B(part, sheet, rows=B_ROWS, edges=B_R5, **k):
    return full(part, sheet, rows, B_VIEWS, edges, **k)


def up_window(z):
    """the bracket with its window moved up by z"""
    p = A.bracket()
    p += box(0, 13, 20, 8, 27, 32)
    return p - box(-1, 13, 20 + z, 9, 27, 32 + z)


C = lambda i, truth, split, why, run: Case(f"verdict6b/{i}", "part_check", truth, why, run, split=split)
CASES = [
    # ---- annotation ink
    C("ink-inside", "good", "dev", "the window's width printed below it, across the face, its extension lines running over the face", lambda: word(full(A.plate(), plate_sheet(dims=[((20, 15, 12), (40, 15, 12), -50, "20.0", V_TOP)]), [*ROWS, W20]))),
    C("ink-near-edge", "good", "dev", "a dimension line 8 px beside the outline, nobody's reading", lambda: calm(full(A.plate(), plate_sheet(ink=near_edge), read={"ignore": {}}))),
    C("ink-crowd", "good", "dev", "centre lines, a leader and notes on the face, all in the pen of the outline", lambda: calm(full(A.plate(), plate_sheet(ink=crowd)))),
    C("ink-crowd-thin", "good", "dev", "the same with the outline drawn heavier than the rest", lambda: calm(full(A.plate(), plate_sheet(pen=(2.6, 1.2), ink=crowd)))),
    C("ink-groove-missing", "bad", "dev", "a groove 48 x 3 is drawn and the part has none; notes and centre lines all round it", lambda: firm(full(A.plate(), plate_sheet(boxes=[GROOVE], ink=crowd)))),
    C("seam-thin", "good", "dev", "a line from edge to edge of the section at less than half the outline's width: a smooth edge, or nothing", lambda: calm(full(A.plate(), plate_sheet(pen=(3.0, 1.3), ink=seam(1.3))))),
    C("seam-wide", "bad", "dev", "the same line as wide as the outline: a step the part has not", lambda: firm(full(A.plate(), plate_sheet(pen=(3.0, 1.3), ink=seam(3.0))))),
    # ---- a shaded picture: its tones are no lines. Only the picture is laid over, so nothing else can tell
    C("tone-right", "good", "dev", "the part under a picture shaded in bands", lambda: calm(full(A.plate(), plate_sheet(ink=TONE), views={"iso": V_ISO}))),
    C("tone-groove-missing", "bad", "dev", "a groove 48 x 3 in the shaded picture and none on the part", lambda: firm(full(A.plate(), plate_sheet(boxes=[GROOVE], ink=TONE), views={"iso": V_ISO}))),
    # ---- drawn and not printed: a little off is not wrong, plainly elsewhere is
    C("shape-a-little", "good", "dev", "the pocket's floor, not printed, 0.15 mm higher than drawn: one pixel", lambda: calm(full(A.plate(floor=7.15), plate_sheet()))),
    C("shape-plainly", "bad", "dev", "the pocket's floor 1.5 mm lower than drawn: ten pixels", lambda: firm(full(A.plate(floor=5.5), plate_sheet()))),
    # ---- counts
    C("count-right", "good", "dev", "4X dia 5 and four of them", lambda: word(full(less(A.plate(), (), FOUR), plate_sheet(bores=FOUR, ink=FOURX), [*ROWS, HOLES(4), DIA5]))),
    C("count-three", "bad", "dev", "4X dia 5 and three on the part; the builder's row says three", lambda: firm(full(less(A.plate(), (), FOUR[:3]), plate_sheet(bores=FOUR, ink=FOURX), [*ROWS, HOLES(3), DIA5]))),
    C("count-printed-only", "bad", "dev", "4X dia 5 printed with four drawn, one of them built dia 4.6",
      lambda: firm(full(less(A.plate(), (), FOUR[:3] + [(70, 40, 2.3, -1, 13)]), plate_sheet(bores=FOUR, ink=FOURX), [*ROWS, HOLES(3), {**HOLES(1), "id": "odd", "d_mm": 4.6}, DIA5]))),
    # ---- a sheet against itself
    C("conflict-left-out", "good", "dev", "the length printed 80.0 in one view and 80.3 in another; the part has 80.0, the other is left out", lambda: named(full(A.plate(), plate_sheet(dims=[TWICE]), left_out={"d3": NOTE}), "d0", "d3")),
    C("conflict-row", "good", "dev", "the same with a row for each: one of them can't be met, and that is the sheet's fault", lambda: named(full(A.plate(), plate_sheet(dims=[TWICE]), [*ROWS, LEN(3, "80.3", (0, 20, 6), (80, 20, 6))]), "d0", "d3")),
    C("conflict-part-wrong", "bad", "dev", "the same sheet, and the part 79.0 long: neither number",
      lambda: firm(full(A.plate() - box(79, -1, -1, 81, 51, 13), plate_sheet(dims=[TWICE]), [{**ROWS[0], "of": [{"plane": [0, 20, 6]}, {"plane": [79, 20, 6]}]}, *ROWS[1:]], left_out={"d3": NOTE}))),
    # ---- held out: another part, other ink, counts of rounds, a chain that does not close
    C("ink-stack", "good", "heldout", "dimension lines inside the view from the back, centre lines and a note on the base", lambda: calm(B(A.bracket(), bracket_sheet(ink=stack)))),
    C("ink-stack-heavy", "good", "heldout", "the same with the annotation drawn heavier than the outline", lambda: calm(B(A.bracket(), bracket_sheet(pen=(1.2, 2.4), ink=stack)))),
    C("ink-window-height", "good", "heldout", "the window's height printed inside the view from the back", lambda: word(B(A.bracket(), bracket_sheet(dims=[((0, 27, 32), (0, 27, 20), -40, "12.0", B_END)]), [*B_ROWS, UP]))),
    C("ink-cut-missing", "bad", "heldout", "a trough across the base is drawn and not built, the annotation heavier than the outline", lambda: firm(B(A.bracket(), bracket_sheet(pen=(1.2, 2.4), boxes=[CUT], ink=stack)))),
    C("bend-thin", "good", "heldout", "the run-out of a round drawn thin from side to side of the base", lambda: calm(B(A.bracket(), bracket_sheet(pen=(2.8, 1.2), ink=bend(1.2))))),
    C("bend-wide", "bad", "heldout", "the same line in the outline's width, a step that is not there", lambda: firm(B(A.bracket(), bracket_sheet(pen=(2.8, 1.2), ink=bend(2.8))))),
    C("bracket-tone-right", "good", "heldout", "the bracket under a darker picture, the light from elsewhere, finer bands", lambda: calm(full(A.bracket(), bracket_sheet(ink=B_TONE), B_ROWS, {"iso": B_ISO}, B_R5))),
    C("bracket-tone-window", "bad", "heldout", "the window 2 mm higher than in that picture", lambda: firm(full(up_window(2.0), bracket_sheet(ink=B_TONE), B_ROWS, {"iso": B_ISO}, B_R5))),
    C("shape-window-a-little", "good", "heldout", "the window, not printed, 0.12 mm higher than drawn", lambda: calm(B(up_window(0.12), bracket_sheet()))),
    C("shape-window-plainly", "bad", "heldout", "the window 2 mm higher than drawn", lambda: firm(B(up_window(2.0), bracket_sheet()))),
    C("count-two", "good", "heldout", "2X dia 4 in the base", lambda: word(B(less(A.bracket(), (), TWO), bracket_sheet(bores=TWO, ink=TWOX), [*B_ROWS, B_HOLES(2), DIA4]))),
    C("count-one", "bad", "heldout", "2X dia 4, drawn twice, one of them not built", lambda: firm(B(less(A.bracket(), (), TWO[:1]), bracket_sheet(bores=TWO, ink=TWOX), [*B_ROWS, B_HOLES(1), DIA4]))),
    C("count-rounds", "bad", "heldout", "3X R5 is printed and the part has the foot and one corner",
      lambda: firm(B(corners(A.bracket(), (60, 0), r=5.0), bracket_sheet(), edges=[{**B_R5[0], "text": "3X R5", "count": 3}]))),
    C("conflict-chain", "good", "heldout", "8.0 and 52.5 next to one another under an overall 60.0; the part has 60.0", lambda: named(B(A.bracket(), bracket_sheet(dims=CHAIN), [*B_ROWS, LEN(4, "8.0", (0, 5, 30), (8, 5, 30))], left_out={"d5": "the sheet contradicts itself"}), "d5")),
    C("conflict-chain-wrong", "bad", "heldout", "the same sheet, and the part follows the 52.5: 60.5 long",
      lambda: firm(B(A.bracket() + box(59, 0, 0, 60.5, 40, 8), bracket_sheet(dims=CHAIN), [*B_ROWS[1:], LEN(4, "8.0", (0, 5, 30), (8, 5, 30)), LEN(5, "52.5", (8, 5, 30), (60.5, 20, 4))], left_out={"d0": "the sheet contradicts itself"}))),
]
