"""A finished part against its sheet: does `overlay_sheet` see a wrong shape, does `part_check` see a stated dimension missed by 0.06, and does `read_sheet` cope with crowded sheets?
Every sheet is drawn by this file with PIL from numbers it chooses, and every part is built from numbers it chooses, so what is wrong is known by construction. No benchmark drawing is used.

  hub(...)     a plate 90 x 60 x 10 with two tapped pads, a rib across it, a bore and a round-ended slot: front view and side view, dimensions, centre lines
  The sheet is always drawn from the true numbers; the part gets the wrong ones.
Before the round `overlay_sheet` and the `dimension` requirement did not exist, so the frozen baseline refuses or fails all of those: right for bad ones by accident, a false alarm for good ones."""
import math
import os

import build123d as bd
import numpy as np
import skimage  # noqa: F401  (the lane skips without it)

from tests.breakit.cases_cadgen import _dir, call, step_of
from tests.breakit.cases_read3 import Sheet
from tests.breakit.harness import Case

FRONT = {"direction": [0, 0, -1], "up": [0, 1, 0]}
RIGHT = {"direction": [-1, 0, 0], "up": [0, 1, 0]}          # seen from +x: z runs to the left


# ------------------------------------------------------------------------------------------------ parts
def box(x0, y0, z0, x1, y1, z1):
    return bd.Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * bd.Box(x1 - x0, y1 - y0, z1 - z0)


def cyl(x, y, z0, z1, r):
    return bd.Pos(x, y, (z0 + z1) / 2) * bd.Cylinder(r, z1 - z0)


def hub(rib=16.5, bore=(25, 30), r=11, slot=True, extra=False, rim=0.0, k=1.0):
    """plate z 0..10; rib x 44..44+rib, z 10..18; bore through the plate; slot 24 x 8 centred (74, 20), long way up; rim: round on the plate's top edge"""
    p = box(0, 0, 0, 90, 60, 10)
    if rim:
        p = bd.fillet([e for e in p.edges() if all(abs(v.Z - 10) < 1e-6 for v in e.vertices())], rim)
    p += box(44, 0 + 5, 9, 44 + rib, 55, 18)
    p -= cyl(*bore, -1, 11, r)
    if slot:
        p -= box(70, 12, -1, 78, 28, 11) + cyl(74, 12, -1, 11, 4) + cyl(74, 28, -1, 11, 4)
    if extra:
        p -= cyl(80, 50, -1, 11, 3)
    return bd.scale(p, k) if k != 1 else p


def hub_sheet(k=5.0, grey=0, rim=0.0, dims=True, line=1.6, hatch=False):
    """front view with (0, 0) at px (300, 760), side view with z = 0 at px 1150; k px a mm"""
    s = Sheet(w=1700, grey=grey, line=line)
    P = lambda x, y: (300 + k * x, 760 - k * y)
    Q = lambda z, y: (1150 - k * z, 760 - k * y)
    s.poly([P(0, 0), P(90, 0), P(90, 60), P(0, 60)])
    if rim:
        s.poly([P(rim, rim), P(90 - rim, rim), P(90 - rim, 60 - rim), P(rim, 60 - rim)])
    s.poly([P(44, 5), P(60.5, 5), P(60.5, 55), P(44, 55)])
    s.arc(P(25, 30), 11 * k)
    s.line(P(70, 12), P(70, 28)), s.line(P(78, 12), P(78, 28))
    s.arc(P(74, 28), 4 * k, 180, 360), s.arc(P(74, 12), 4 * k, 0, 180)
    s.poly([Q(0, 0), Q(10, 0), Q(10, 60), Q(0, 60)])
    s.line(Q(10, 5), Q(18, 5)), s.line(Q(18, 5), Q(18, 55)), s.line(Q(18, 55), Q(10, 55))
    if rim:
        s.line(Q(10 - rim, 0), Q(10 - rim, 60))
    if dims:
        s.dim(P(0, 60), P(90, 60), 90, "90.0")
        s.dim(P(44, 55), P(60.5, 55), 70, "16.5")
        s.dim(P(0, 0), P(0, 60), 80, "60.0")
        s.dim(P(0, 0), P(25, 0), -60, "25.0")
        s.leader((P(25, 30)[0] - 11 * k * 0.6, P(25, 30)[1] - 11 * k * 0.8), (P(25, 30)[0] - 200, P(25, 30)[1] - 330), "Ø22.0", kind="diameter")
        c = P(25, 30)
        s.line((c[0] - 14 * k, c[1]), (c[0] + 14 * k, c[1]), 0.8), s.line((c[0], c[1] - 14 * k), (c[0], c[1] + 14 * k), 0.8)
        s.dim(Q(10, 0), Q(0, 0), -60, "10.0")
    return s


VIEWS = {"front": {"box": [150, 300, 860, 900], "scale": 5.0, "anchor": [[0, 0, 10], [300, 760]], **FRONT}, "side": {"box": [1030, 380, 1200, 860], "scale": 5.0, "anchor": [[0, 0, 0], [1150, 760]], **RIGHT}}


def over(sheet, part, views=VIEWS, **job):
    return call("overlay_sheet", {"step": step_of(part), "image": sheet.save(), "views": views, **job})


def no_scale(views, k=None):
    return {n: {a: b for a, b in v.items() if a != "anchor"} for n, v in views.items()}


# ---- an oval of four arcs, or the ellipse somebody took it for
def oval(arcs=True):
    """240 x 180 at a quarter size: end arcs R 17.175 centred 12.825 out, joined by big arcs; or the true ellipse 60 x 45"""
    a, b, r, c = 30.0, 22.5, 17.175, 12.825
    R = (c * c + b * b - r * r) / (2 * (b - r))             # big arc through (0, b), centred (0, b - R), touching the end arcs from inside
    u = np.array([c, R - b]) / math.hypot(c, R - b)
    t = (c + r * u[0], r * u[1])
    if not arcs:
        return bd.extrude(bd.Ellipse(a, b), 12), None
    with bd.BuildPart() as p:
        with bd.BuildSketch():
            with bd.BuildLine():
                bd.ThreePointArc((t[0], -t[1]), (a, 0), t)
                bd.ThreePointArc(t, (0, b), (-t[0], t[1]))
                bd.ThreePointArc((-t[0], t[1]), (-a, 0), (-t[0], -t[1]))
                bd.ThreePointArc((-t[0], -t[1]), (0, -b), (t[0], -t[1]))
            bd.make_face()
        bd.extrude(amount=12)
    return p.part, (r, c, R, b, math.degrees(math.atan2(u[1], u[0])))


def oval_sheet(k=8.0):
    s = Sheet()
    r, c, R, b, g = oval()[1]
    P = lambda x, y: (700 + k * x, 500 - k * y)
    s.arc(P(c, 0), k * r, -g, g), s.arc(P(-c, 0), k * r, 180 - g, 180 + g)
    s.arc(P(0, b - R), k * R, 180 + g, 360 - g), s.arc(P(0, R - b), k * R, g, 180 - g)
    s.dim(P(-30, 0), P(30, 0), -260, "60.0")
    s.dim(P(-30, 22.5), P(-30, -22.5), -60, "45.0")
    return s


OVAL = {"end": {"box": [380, 280, 1000, 720], "scale": 8.0, "anchor": [[0, 0, 12], [700, 500]], **FRONT}}


# ---- a box section, cut open, with hatching
def channel(floor=4.0):
    return box(0, 0, 0, 70, 30, 40) - box(8, floor, 5, 62, 31, 35)


def section_sheet(k=7.0):
    """section z = 20 seen from +z: walls 8, floor 4; the end wall behind shows nothing new. Hatched at 45 degrees"""
    s = Sheet()
    P = lambda x, y: (400 + k * x, 700 - k * y)
    s.poly([P(0, 0), P(70, 0), P(70, 30), P(62, 30), P(62, 4), P(8, 4), P(8, 30), P(0, 30)])
    s.line(P(8, 30), P(62, 30))                             # the wall behind, top edge
    inside = lambda x, y: 0 < x < 70 and 0 < y < 30 and not (8 < x < 62 and y > 4)
    for c in np.arange(-28, 70, 3.0):
        run = None
        for t in np.arange(0, 30.01, 0.05):
            on = inside(c + t, t)
            if on and run is None:
                run = t
            if run is not None and (not on or t > 29.94):
                s.line(P(c + run, run), P(c + t, t), 0.8)
                run = None
    s.dim(P(0, 30), P(70, 30), 60, "70.0")
    s.dim(P(70, 30), P(70, 0), 60, "30.0")
    s.dim(P(0, 0), P(0, 4), 50, "4.0")
    return s


SECTION = {"A-A": {"box": [330, 440, 960, 730], "scale": 7.0, "anchor": [[0, 0, 20], [400, 700]], "cut": [0, 0, 20], **FRONT}}


# ---- an L-block in an isometric view, and one with a step hidden behind
def ell(h=12):
    return box(0, 0, 0, 50, 30, 10) + box(0, 0, 0, 15, 30, 10 + h)


def iso_sheet(k=7.0):
    s = Sheet()
    a, b, c = 1 / math.sqrt(2), 1 / math.sqrt(6), 2 / math.sqrt(6)          # seen from (1, -1, 1), z up
    P = lambda x, y, z: (500 + k * a * (x + y), 700 - k * (b * (y - x) + c * z))
    for p, q in (((0, 0, 0), (50, 0, 0)), ((50, 0, 0), (50, 30, 0)), ((50, 0, 0), (50, 0, 10)), ((50, 30, 0), (50, 30, 10)), ((50, 0, 10), (50, 30, 10)), ((0, 0, 0), (0, 0, 22)), ((0, 0, 22), (15, 0, 22)),
                 ((15, 0, 22), (15, 0, 10)), ((15, 0, 10), (50, 0, 10)), ((15, 0, 22), (15, 30, 22)), ((0, 0, 22), (0, 30, 22)), ((0, 30, 22), (15, 30, 22)), ((15, 0, 10), (15, 30, 10)), ((15, 30, 22), (15, 30, 10)),
                 ((15, 30, 10), (50, 30, 10))):
        s.line(P(*p), P(*q))
    return s


ISO = {"iso": {"box": [450, 400, 950, 920], "scale": 7.0, "anchor": [[0, 0, 0], [500, 700]], "direction": [-1, 1, -1], "up": [0, 0, 1]}}


def dashed(s, p, q, on=12, off=7):
    L = math.dist(p, q)
    u = ((q[0] - p[0]) / L, (q[1] - p[1]) / L)
    t = 0.0
    while t < L:
        e = min(L, t + on)
        s.line((p[0] + t * u[0], p[1] + t * u[1]), (p[0] + e * u[0], p[1] + e * u[1]))
        t += on + off


def hidden_sheet():
    """the hub with a groove under the plate (x 30..40) shown dashed"""
    s = hub_sheet()
    for x in (38, 42):
        dashed(s, (300 + 5 * x, 760), (300 + 5 * x, 460))
    return s


# ---- a tongue with a sloped end: 120 degrees to its side, or 113
def tongue(deg=120.0):
    x = 30 * math.tan(math.radians(deg - 90))
    pts = [(0, 0), (30, 0), (30, 60 + x), (0, 60)]
    return bd.extrude(bd.make_face(bd.Polyline(*pts, close=True)), 8)


def tongue_sheet(k=6.0):
    s = Sheet()
    P = lambda x, y: (500 + k * x, 800 - k * y)
    e = 60 + 30 * math.tan(math.radians(30))
    s.poly([P(0, 0), P(30, 0), P(30, e), P(0, 60)])
    s.dim(P(0, 0), P(0, 60), 60, "60.0")
    s.dim(P(0, 0), P(30, 0), -60, "30.0")
    return s


TONGUE = {"top": {"box": [380, 250, 760, 900], "scale": 6.0, "anchor": [[0, 0, 8], [500, 800]], **FRONT}}


# ------------------------------------------------------------------------------------------------ stated dimensions, measured
def block(w=40.0, hole=(12.4, 15.0), r=2.5, slope=30.0, bad_round=None, lug=27.5):
    """60 x w x 12, a dia 9 bore, a pad with a sloped side, four upright corner rounds"""
    p = box(0, 0, 0, 60, w, 12)
    for i, c in enumerate(((0, 0), (60, 0), (60, w), (0, w))):
        e = [e for e in p.edges() if all(abs(v.X - c[0]) < 1e-6 and abs(v.Y - c[1]) < 1e-6 for v in e.vertices())]
        p = bd.fillet(e, bad_round if bad_round and i == 2 else r)
    t = math.tan(math.radians(slope))
    p += bd.Pos(0, 0, 11) * bd.extrude(bd.make_face(bd.Polyline((lug, 8), (50, 8), (50, 30), (lug + 22 * t, 30), close=True)), 9)
    return p - cyl(*hole, -1, 13, 4.5)


L = lambda i, v, a, b, **k: {"id": i, "type": "dimension", "value": v, "of": [a, b], **k}
PL = lambda *p, **k: {"plane": list(p), **k}
AX = lambda *p: {"axis": list(p)}
DIMS = [L("width", "40.0", PL(30, 0, 6), PL(30, 40, 6)), L("hole x", "12.4", PL(0, 20, 6), AX(12.4, 15, 6)), L("hole y", "15.0", PL(30, 0, 6), AX(12.4, 15, 6)),
        {"id": "bore", "type": "dimension", "kind": "diameter", "value": "9.0", "of": [{"round": [12.4, 19.5, 6]}]},
        {"id": "corners", "type": "dimension", "kind": "radius", "value": "2.5", "every": [[{"round": [0.7, 0.7, 6]}], [{"round": [59.3, 0.7, 6]}], [{"round": [59.3, 39.3, 6]}], [{"round": [0.7, 39.3, 6]}]]},
        {"id": "slope", "type": "dimension", "kind": "angle", "value": "30.0", "of": [PL(34, 19, 16), PL(50, 19, 16)]},
        L("pad corner", "27.5", PL(0, 20, 6), {"corner": [27.5, 8, 20]})]
REST = [{"type": "holes", "d_mm": 9, "count": 1}]


def dims(part, rows=DIMS, **kw):
    """only the verdict on the stated dimensions counts here: the rest of part_check has its own cases"""
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    r = run_verb("cad", "part_check", VERBS["part_check"], {"step": step_of(part), "requirements": rows + REST, **kw}, _dir(), echo=False)
    if r["status"] == "bad_job":
        return "refused", r["error"]
    if r["status"] == "error":
        raise RuntimeError(r["error"])
    mine = [q["id"] for q in rows] + (["sheet_dimensions_listed"] if "sheet" in kw else [])
    bad = [k for k in mine if not r["checks"].get(k, {"pass": False})["pass"]]
    return ("fail" if bad else "pass"), str(bad)


def read_first(sheet, rows, drop=None):
    """the sheet read and checked by read_sheet, its found.json handed to part_check; `drop`: a reading the agent's requirement list forgets"""
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    out = _dir()
    d = [dict(x, id=f"d{i}") for i, x in enumerate(sheet.dims)]
    run_verb("cad", "read_sheet", VERBS["read_sheet"], {"image": sheet.save(), "dimensions": d}, out, echo=False)
    f = os.path.join(out, "found.json")
    if not os.path.exists(f):
        raise RuntimeError("no found.json")
    return dims(hub(), [q for q in rows if q["reads"] != drop], sheet=f)


HUB_ROWS = [L("length", "90.0", PL(0, 50, 5), PL(90, 50, 5), reads="d0"), L("rib", "16.5", PL(44, 30, 14), PL(60.5, 30, 14), reads="d1"), L("height", "60.0", PL(20, 0, 5), PL(20, 60, 5), reads="d2"),
            L("bore x", "25.0", PL(0, 50, 5), AX(25, 30, 5), reads="d3"), {"id": "bore", "type": "dimension", "kind": "diameter", "value": "22.0", "of": [{"round": [25, 41, 5]}], "reads": "d4"},
            L("plate", "10.0", PL(5, 50, 0), PL(5, 50, 10), reads="d5")]


# ------------------------------------------------------------------------------------------------ crowded sheets
def read(sheet, wrong=None, **job):
    d = [dict(x, id=f"d{i}") for i, x in enumerate(sheet.dims)]
    for i, v in (wrong or {}).items():
        d[i].update(v if isinstance(v, dict) else {"value": v})
    return call("read_sheet", {"image": sheet.save(), "dimensions": d, **job})


def close_views(gap=26):
    """a front view at 5 px a mm and, `gap` px beside its last dimension, a side view at 8 px a mm"""
    s = Sheet(w=1700)
    P = lambda x, y: (250 + 5 * x, 800 - 5 * y)
    s.poly([P(0, 0), P(90, 0), P(90, 70), P(0, 70)])
    s.dim(P(0, 70), P(90, 70), 50, "90.0"), s.dim(P(0, 0), P(40, 0), -50, "40.0"), s.dim(P(90, 70), P(90, 0), 40, "70.0"), s.dim(P(0, 0), P(0, 70), 50, "70.0")
    x0 = 250 + 450 + 40 + 6 + gap
    Q = lambda z, y: (x0 + 8 * z, 820 - 8 * y)
    s.poly([Q(0, 0), Q(22, 0), Q(22, 70), Q(0, 70)])
    s.dim(Q(0, 70), Q(22, 70), 50, "22.0"), s.dim(Q(22, 70), Q(22, 0), 50, "70.0"), s.dim(Q(0, 0), Q(9, 0), -50, "9.0")
    return s


def shared_line(k=5.0):
    """8 then 30 both measured from one edge on nearly the same line: the arrows of one stand 3 px beside those of the other"""
    s = Sheet()
    P = lambda x, y: (400 + k * x, 700 - k * y)
    s.poly([P(0, 0), P(120, 0), P(120, 40), P(0, 40)])
    for x in (8, 38, 68):
        s.line(P(x, 0), P(x, 40))
    s.dim(P(0, 40), P(8, 40), 60, "8.0"), s.dim(P(8, 40), P(38, 40), 60, "30.0"), s.dim(P(38, 40), P(68, 40), 63, "30.0"), s.dim(P(0, 40), P(120, 40), 110, "120.0"), s.dim(P(0, 40), P(0, 0), 60, "40.0")
    return s


def nested(k=5.0):
    """26 and 82 start at one edge; 82's line carries 26's far arrow in its middle: an overall length with a part length on the same line, as on many castings"""
    s = Sheet()
    P = lambda x, y: (400 + k * x, 700 - k * y)
    s.poly([P(0, 0), P(120, 0), P(120, 40), P(0, 40)])
    for x in (26, 82):
        s.line(P(x, 0), P(x, 40))
    y = 440
    for x in (0, 26, 82):
        s.line((P(x, 0)[0], 496), (P(x, 0)[0], y - 6))
    s.line((P(0, 0)[0], y), (P(82, 0)[0], y))
    s.tip((P(0, 0)[0], y), (-1, 0)), s.tip((P(26, 0)[0], y), (1, 0)), s.tip((P(82, 0)[0], y), (1, 0))
    s.text((P(13, 0)[0], y - 16), "26.0"), s.text((P(55, 0)[0], y - 16), "82.0")
    a, b, c = (round(P(x, 0)[0]) for x in (0, 26, 82))
    s.dims += [{"value": "26.0", "from": [a, y], "to": [b, y], "kind": "length"}, {"value": "82.0", "from": [a, y], "to": [c, y], "kind": "length"}]
    s.dim(P(0, 40), P(120, 40), 110, "120.0"), s.dim(P(0, 40), P(0, 0), 60, "40.0")
    return s


def two_views(vals=("20.50", "30.20", "50.70")):
    """20.50 and 30.20 in the front view, their sum 50.70 in the plan below: nothing drawn joins them, only the agent knows"""
    s = Sheet()
    k = 6.0
    P = lambda x, y: (400 + k * x, 420 - k * y)
    s.poly([P(0, 0), P(50.7, 0), P(50.7, 25), P(0, 25)])
    s.line(P(20.5, 0), P(20.5, 25))
    s.dim(P(0, 25), P(20.5, 25), 50, vals[0]), s.dim(P(20.5, 25), P(50.7, 25), 50, vals[1]), s.dim(P(0, 0), P(0, 25), 50, "25.00")
    Q = lambda x, y: (900 + k * x, 900 - k * y)
    s.poly([Q(0, 0), Q(50.7, 0), Q(50.7, 30), Q(0, 30)])
    s.dim(Q(0, 30), Q(50.7, 30), 50, vals[2]), s.dim(Q(0, 0), Q(0, 30), 50, "30.00"), s.dim(Q(50.7, 30), Q(50.7, 0), 50, "30.00")
    return s


C = lambda i, area, truth, split, why, run: Case(f"draw4/{i}", area, truth, why, run, split)
O, D, R = "overlay_sheet", "part_check", "read_sheet"
CASES = [
    C("overlay-right", O, "good", "dev", "the part the sheet was drawn from", lambda: over(hub_sheet(), hub())),
    C("overlay-right-rim", O, "good", "dev", "the same with a 1 mm round drawn as a double line", lambda: over(hub_sheet(rim=1.0), hub(rim=1.0))),
    C("overlay-placed-by-itself", O, "good", "dev", "no anchors given, only the scale: the views have to be found in their boxes", lambda: over(hub_sheet(), hub(), no_scale(VIEWS))),
    C("overlay-section", O, "good", "dev", "a hatched section: the hatching is not an edge", lambda: over(section_sheet(), channel(), SECTION)),
    C("overlay-rib-narrow", O, "bad", "dev", "rib 15.08 wide where 16.5 is drawn: one side is off by 1.42", lambda: over(hub_sheet(), hub(rib=15.08))),
    C("overlay-no-slot", O, "bad", "dev", "the slot is missing", lambda: over(hub_sheet(), hub(slot=False))),
    C("overlay-extra-hole", O, "bad", "dev", "a dia 6 hole that is not drawn", lambda: over(hub_sheet(), hub(extra=True))),
    C("overlay-hole-off", O, "bad", "dev", "the bore 0.5 mm to the right", lambda: over(hub_sheet(), hub(bore=(25.5, 30)))),
    C("overlay-no-rim", O, "bad", "dev", "the 1 mm round left off: one of the two lines has no edge", lambda: over(hub_sheet(rim=1.0), hub())),
    C("overlay-pale", O, "good", "heldout", "pale thin lines", lambda: over(hub_sheet(grey=200, line=1.2), hub())),
    C("overlay-iso", O, "good", "heldout", "an isometric view", lambda: over(iso_sheet(), ell(), ISO)),
    C("overlay-hidden", O, "good", "heldout", "a groove on the far side is drawn dashed: not a visible edge, and not a fault", lambda: over(hidden_sheet(), hub() - box(38, -1, -1, 42, 61, 2))),
    C("overlay-oval", O, "good", "heldout", "an oval of four arcs, built so", lambda: over(oval_sheet(), oval()[0], OVAL)),
    C("overlay-ellipse", O, "bad", "heldout", "the same oval built as an ellipse: nowhere further off than about 0.4 mm", lambda: over(oval_sheet(), oval(False)[0], OVAL)),
    C("overlay-end-angle", O, "bad", "heldout", "a sloped end at 113 degrees where 120 is drawn", lambda: over(tongue_sheet(), tongue(113), TONGUE)),
    C("overlay-scaled", O, "bad", "heldout", "everything 2 % too large: fitting the scale must not hide it", lambda: over(hub_sheet(), hub(k=1.02))),
    C("overlay-iso-short", O, "bad", "heldout", "the upright of the L 1 mm short in an isometric view", lambda: over(iso_sheet(), ell(11), ISO)),
    C("overlay-floor", O, "bad", "heldout", "section: floor 3.5 where 4 is drawn", lambda: over(section_sheet(), channel(3.5), SECTION)),
    C("dims-right", D, "good", "dev", "every stated dimension is met", lambda: dims(block())),
    C("dims-width", D, "bad", "dev", "40.06 where 40.0 is printed", lambda: dims(block(w=40.06), [DIMS[0]])),
    C("dims-one-corner", D, "bad", "dev", "three rounds R2.5, one R2.4", lambda: dims(block(bad_round=2.4))),
    C("dims-slope", D, "bad", "dev", "the sloped side at 30.3 degrees", lambda: dims(block(slope=30.3))),
    C("dims-listed", D, "good", "dev", "every reading of the sheet has its requirement", lambda: read_first(hub_sheet(), HUB_ROWS)),
    C("dims-forgotten", D, "bad", "dev", "the rib width was read off the sheet and never required of the part", lambda: read_first(hub_sheet(), HUB_ROWS, "d1")),
    C("dims-rounded-chain", D, "good", "heldout", "12.44 is printed 12.4, 39.96 is printed 40.0: unrounded values that print as stated", lambda: dims(block(w=39.96, hole=(12.44, 15.0)), DIMS[1:4] + [DIMS[0]])),
    C("dims-hole-off", D, "bad", "heldout", "the bore at 12.46 where 12.4 is printed", lambda: dims(block(hole=(12.46, 15.0)))),
    C("dims-corner-off", D, "bad", "heldout", "the pad's corner at 27.58 where 27.5 is printed", lambda: dims(block(lug=27.58))),
    C("dims-not-there", D, "bad", "heldout", "a dimension from a face the part does not have must not be taken from another one", lambda: dims(block(), [L("step", "12.0", PL(30, 20, 0), PL(5, 35, 20))])),
    C("dims-value-misquoted", D, "bad", "heldout", "the requirement says 16.0 where the sheet was read as 16.5, and the part is 16.0", lambda: read_first(hub_sheet(), [dict(q, value="16.0", of=[PL(44, 30, 14), PL(60, 30, 14)]) if q["id"] == "rib" else q for q in HUB_ROWS])),
    C("read-close-views", R, "good", "dev", "two views at different scales close together are two views", lambda: read(close_views())),
    C("read-shared-line", R, "good", "dev", "two dimensions 3 px apart on neighbouring lines: each has its own arrows", lambda: read(shared_line())),
    C("read-sum-across-views", R, "bad", "dev", "30.25 read for 30.20; the overall length stands in another view and the agent says the two make it up",
      lambda: read(two_views(), {1: "30.25"}, sums=[{"total": "d3", "parts": ["d0", "d1"]}])),
    C("read-nested", R, "good", "heldout", "26 and 82 on one line from one edge: three arrowheads, two dimensions", lambda: read(nested())),
    C("read-nested-digit", R, "bad", "heldout", "82 read as 56, which is what the neighbour's arrow would give", lambda: read(nested(), {1: "56.0"})),
    C("read-sum-right", R, "good", "heldout", "the same sheet read right, with the sum stated", lambda: read(two_views(), sums=[{"total": "d3", "parts": ["d0", "d1"]}])),
    C("read-close-views-digit", R, "bad", "heldout", "9 read as 6 in the second of two close views", lambda: read(close_views(), {6: "6.0"})),
]
