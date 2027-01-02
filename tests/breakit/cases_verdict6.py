"""The last word on a part built from a sheet: ok on a right one although the sheet prints no volume, not ok on a wrong one. Sheets and parts are made here; no benchmark drawing is used.

A sheet is drawn from a formula for the solid (`inside`) and its edges: a point of an edge is drawn when nothing of the formula lies between it and the eye. So what a right view looks like does not come from
PHLASMA or its kernel. `verdict` walks the road an agent walks: read_sheet with readings and callouts, overlay_sheet, part_check with both reports. Nobody states a volume, except where a case says so.
The verdict is the run's own status: only "ok" counts as passed.

Before this round overlay_sheet took no `sheet`, part_check no `overlay` and read_sheet no `openings`: the frozen baseline refuses those cases, which is right for bad ones by accident and a false alarm for
good ones. The three `old-...` cases use only what existed."""
import hashlib
import json
import math
import os

import build123d as bd
import numpy as np
import skimage  # noqa: F401  (the lane skips without it)

from tests.breakit.cases_cadgen import _dir, step_of
from tests.breakit.cases_draw4 import box, cyl
from tests.breakit.cases_read3 import Sheet
from tests.breakit.harness import Case

E = 1e-6
TOP = {"direction": [0, 0, -1], "up": [0, 1, 0]}
FRONT = {"direction": [0, 1, 0], "up": [0, 0, 1]}
ISO = {"direction": [-1, 1, -1], "up": [0, 0, 1]}                 # the eye at +x, -y, +z


# ------------------------------------------------------------------------------------------------ drawing a solid that is a formula
def frame(v):
    d = np.array(v["direction"], float)
    d /= np.linalg.norm(d)
    x = np.cross(d, v["up"])
    x /= np.linalg.norm(x)
    return d, x, np.cross(x, d)


def px(v, p):
    d, x, y = frame(v)
    a, q = v["anchor"]
    w = np.array(p, float) - a
    return q[0] + v["scale"] * (w @ x), q[1] - v["scale"] * (w @ y)


def draw(s, v, inside, curves, cut=()):
    """the visible stretches of `curves` (lists of points: two for a straight line), and `cut`: the outline of the cut faces, always seen"""
    d = frame(v)[0]
    at = None if v.get("cut") is None else float(np.array(v["cut"], float) @ d)
    steps = np.arange(0.05, 160, 0.2)
    for c in curves:
        c = [np.array(p, float) for p in c]
        pts = [c[0] + (c[1] - c[0]) * t for t in np.linspace(0, 1, max(3, int(np.linalg.norm(c[1] - c[0]) * 4)))] if len(c) == 2 else c
        seen = []
        for p in pts:
            room = np.inf if at is None else p @ d - at
            Q = p - steps[steps < room][:, None] * d
            seen.append(room > -E and not (len(Q) and inside(Q).any()))
        i = 0
        while i < len(pts):
            j = i
            while j + 1 < len(pts) and seen[j + 1] and seen[i]:
                j += 1
            if j > i:
                q = [pts[i], pts[j]] if len(c) == 2 else pts[i:j + 1]
                for a, b in zip(q, q[1:]):
                    s.line(px(v, a), px(v, b))
            i = j + 1
    for c in cut:
        for a, b in zip(c, c[1:]):
            s.line(px(v, a), px(v, b))


def rect(x0, y0, x1, y1, z):
    a = [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
    return [[p, q] for p, q in zip(a, a[1:] + a[:1])]


def hole4(x0, y0, x1, y1, z0, z1):
    """the edges of a rectangular opening from z0 to z1"""
    return rect(x0, y0, x1, y1, z0) + rect(x0, y0, x1, y1, z1) + [[(x, y, z0), (x, y, z1)] for x in (x0, x1) for y in (y0, y1)]


def arc(c, r, a0, a1, at):
    """at(u, v): the third coordinate put in"""
    return [at(c[0] + r * math.cos(math.radians(a)), c[1] + r * math.sin(math.radians(a))) for a in np.linspace(a0, a1, max(5, int(abs(a1 - a0) / 3)))]


def within(Q, x0, y0, z0, x1, y1, z1):
    return (Q > np.array([x0, y0, z0]) + E).all(1) & (Q < np.array([x1, y1, z1]) - E).all(1)


# ------------------------------------------------------------------------------------------------ the plate (dev)
# 80 x 50 x 12; window 20 x 16 right through; pocket 16 x 16, 5 deep; hole dia 8 between them; R6 on the upright edge at the upper left, R3 at the upper right
WIN, PKT = (20, 15, 40, 31), (52, 15, 68, 31)


def plate(left=6.0, right=3.0, floor=7.0, skin=0.0, back=False, boss=False, win=WIN, low=0.0, pocket=True):
    p = box(0, 0, 0, 80, 50, 12)
    for x, y, r in ((0, 50, left), (80, 50, right), (0, 0, low)):
        if r:
            p = bd.fillet([e for e in p.edges() if abs((e @ .5).X - x) < E and abs((e @ .5).Y - y) < E], r)
    p -= cyl(46, 23, -1, 13, 4)
    p -= box(win[0], win[1], -1, win[2], win[3], 13)
    if pocket:
        p -= box(PKT[0], PKT[1], floor, PKT[2], PKT[3], 13)
    if skin:
        p += box(win[0], win[1], 4, win[2], win[3], 4 + skin)
    if back:                                                        # a shallow pocket in the underside
        p -= box(56, 36, -1, 70, 45, 2)
    if boss:
        p += box(6, 4, 12, 14, 10, 14)
    return p


def _plate_in(Q):
    x, y = Q[:, 0], Q[:, 1]
    on = within(Q, 0, 0, 0, 80, 50, 12)
    on &= ~((x < 6) & (y > 44) & (np.hypot(x - 6, y - 44) >= 6 - E)) & ~((x > 77) & (y > 47) & (np.hypot(x - 77, y - 47) >= 3 - E))
    return on & (np.hypot(x - 46, y - 23) > 4 + E) & ~within(Q, WIN[0] - 2 * E, WIN[1] - 2 * E, -1, WIN[2] + 2 * E, WIN[3] + 2 * E, 13) & ~within(Q, PKT[0] - 2 * E, PKT[1] - 2 * E, 7 - 2 * E, PKT[2] + 2 * E, PKT[3] + 2 * E, 13)


def _plate_edges():
    c = []
    for z in (0, 12):
        at = lambda a, b, z=z: (a, b, z)
        c += [[(0, 0, z), (80, 0, z)], [(80, 0, z), (80, 47, z)], [(77, 50, z), (6, 50, z)], [(0, 44, z), (0, 0, z)], arc((6, 44), 6, 90, 180, at), arc((77, 47), 3, 0, 90, at), arc((46, 23), 4, 0, 360, at)]
    g = 3 / math.sqrt(2)
    return c + [[(x, 0, 0), (x, 0, 12)] for x in (0, 80)] + hole4(*WIN, 0, 12) + hole4(*PKT, 7, 12) + [[(77 + g, 47 + g, 0), (77 + g, 47 + g, 12)]]          # the last: the outline of the R3 in the picture


V_TOP = {"box": [240, 560, 900, 1040], "scale": 7.0, "anchor": [[0, 0, 12], [290, 980]], **TOP}
V_SEC = {"box": [250, 170, 890, 330], "scale": 7.0, "anchor": [[0, 23, 0], [290, 290]], "cut": [0, 23, 0], **FRONT}
V_ISO = {"box": [1020, 380, 1720, 1010], "scale": 7.0, "anchor": [[0, 0, 0], [1060, 640]], **ISO}
VIEWS = {"top": V_TOP, "A-A": V_SEC, "iso": V_ISO}


def once(f):
    """the same sheet is drawn once: what is in the arguments decides what is on it"""
    made = {}

    def g(*a, **k):
        key = repr((a, sorted(k.items())))
        if key not in made:
            made[key] = f(*a, **k)
        return made[key]
    return g


READ = {}          # what read_sheet said about a sheet and a job it has seen before


@once
def plate_sheet(pictorial=True, more=(), callouts=True, thread=False):
    """more: extra lengths ((x, y, z), (x, y, z), off, text, view)"""
    s = Sheet(w=1850, h=1150)
    for v in (V_TOP, V_SEC, V_ISO)[:3 if pictorial else 2]:
        r = lambda x0, z0, x1, z1: [(x0, 23, z0), (x1, 23, z0), (x1, 23, z1), (x0, 23, z1), (x0, 23, z0)]
        cut = [r(0, 0, 20, 12), r(40, 0, 42, 12), r(50, 0, 52, 12)[1:] + [(52, 23, 0)], [(50, 23, 0), (80, 23, 0), (80, 23, 12), (68, 23, 12), (68, 23, 7), (52, 23, 7), (52, 23, 12), (50, 23, 12), (50, 23, 0)]] if v is V_SEC else []
        cut = [cut[0], cut[1], cut[3]] if cut else []
        draw(s, v, _plate_in, _plate_edges(), cut)
    for x0, x1, z1 in ((0, 20, 12), (52, 80, 7)):                  # hatching, kept clear of the small webs
        for c in np.arange(x0 - 12, x1, 2.5):
            a, b = max(c, x0), min(c + z1, x1)
            if b - a > 0.5:
                s.line(px(V_SEC, (a, 23, a - c)), px(V_SEC, (b, 23, b - c)), 0.8)
    T, A = (lambda *p: px(V_TOP, p)), (lambda *p: px(V_SEC, p))
    s.dim(T(0, 0, 12), T(80, 0, 12), -60, "80.0"), s.dim(T(0, 0, 12), T(0, 50, 12), 40, "50.0"), s.dim(A(80, 23, 12), A(80, 23, 0), 50, "12.0")
    for a, b, off, t, v in more:
        s.dim(px(v, a), px(v, b), off, t)
    if callouts:
        g = math.sqrt(.5)
        for c, r, u in (((6, 44), 6, -1), ((77, 47), 3, 1)):
            p = T(c[0] + u * r * g, c[1] + r * g, 12)
            s.leader(p, (p[0] + 45 * u, p[1] - 62), f"R{r}", kind="radius")
    return s


PL = lambda *p: {"plane": list(p)}
LEN = lambda i, v, a, b: {"id": f"d{i}", "type": "dimension", "value": v, "of": [PL(*a), PL(*b)], "reads": f"d{i}"}
ROWS = [LEN(0, "80.0", (0, 20, 6), (80, 20, 6)), LEN(1, "50.0", (40, 0, 6), (40, 50, 6)), LEN(2, "12.0", (10, 10, 0), (10, 10, 12)), {"id": "hole", "type": "holes", "d_mm": 8, "count": 1, "through": True}]
ROUND = lambda i, r, p: {"id": f"r{i}", "type": "dimension", "kind": "radius", "value": str(r), "of": [{"round": list(p)}], "reads": f"d{i}"}
R63 = [{"id": "c6", "kind": "round", "value": "6", "text": "R6", "count": 1}, {"id": "c3", "kind": "round", "value": "3", "text": "R3", "count": 1}]


def run(verb, job):
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    out = _dir()
    r = run_verb("cad", verb, VERBS[verb], job, out, echo=False)
    if r["status"] == "error":
        raise RuntimeError(r["error"])
    return r, out


def word(r):
    return {"ok": "pass", "bad_job": "refused"}.get(r["status"], "fail"), f"{r['status']} {r.get('failed_checks') or r.get('must_state') or r.get('error') or ''}"


def full(part, sheet, rows=ROWS, views=VIEWS, edges=R63, read=None, old=None, overlay=True, **job):
    """(the run of part_check, or of the step that refused). old: the STEP the overlay was made with, when it is another one"""
    dims = [dict(d, id=f"d{i}") for i, d in enumerate(sheet.dims)]
    tips = [d["at"] for d in dims if d["kind"] == "radius"]
    edges = [dict(e, at=e.get("at") or tips[i]) for i, e in enumerate(edges)]
    ask = {"dimensions": [d for d in dims if d["kind"] != "radius"], "edges": edges, "general_notes": [], **(read or {})}
    key = (hashlib.sha256(sheet.im.tobytes()).hexdigest(), json.dumps(ask, sort_keys=True))
    if key not in READ:
        f = sheet.save()
        READ[key] = (f, *run("read_sheet", {"image": f, **ask}))
    f, r, o = READ[key]
    if r["status"] == "bad_job":
        return r
    found, step = os.path.join(o, "found.json"), step_of(part)
    if overlay:
        r, o = run("overlay_sheet", {"step": step_of(old) if old is not None else step, "image": f, "views": views, "sheet": found})
        if r["status"] == "bad_job":
            return r
        job = {**job, "overlay": os.path.join(o, "overlay_sheet.json")}
    return run("part_check", {"step": step, "sheet": found, "requirements": rows, **job})[0]


def verdict(*a, **k):
    return word(full(*a, **k))


WIDE = ((20, 31, 12), (40, 31, 12), 60, "20.0", V_TOP)          # the window's width, printed
DEEP = ((68, 23, 12), (68, 23, 7), 25, "5.0", V_SEC)
VOL = lambda p: [{"type": "volume", "value_mm3": p.volume}]
WINDOW = {"openings": [{"id": "window", "at": [round(c) for c in px(V_ISO, (24, 29, 0))], "text": "seen through in the picture"}]}


# ------------------------------------------------------------------------------------------------ the bracket (held out)
# base 60 x 40 x 8, upright 8 thick and 38 high at x = 0, R5 where they meet, a slot 20 x 8 through the base, a rectangular window 14 x 12 through the upright
def bracket(r=5.0, slot=True, back=False, skin=0.0, nose=0.0, rib=False, tall=38.0, deep=None):
    p = box(0, 0, 0, 60, 40, 8) + box(0, 0, 0, 8, 40, tall)
    if r:
        p = bd.fillet([e for e in p.edges() if abs((e @ .5).X - 8) < E and abs((e @ .5).Z - 8) < E], r)
    if nose:
        p = bd.fillet([e for e in p.edges() if abs((e @ .5).X - 60) < E and abs((e @ .5).Z - 8) < E], nose)
    if slot:
        z = -1 if deep is None else 8 - deep
        p -= box(30, 16, z, 42, 24, 9) + cyl(30, 20, z, 9, 4) + cyl(42, 20, z, 9, 4)
    p -= box(-1, 13, 20, 9, 27, 32)
    if skin:
        p += box(0, 13, 20, skin, 27, 32)
    if back:
        p -= box(-1, 4, 20, 3, 10, 32)
    if rib:
        p += box(2, 2, tall, 6, 8, tall + 1.5)
    return p


def _bracket_in(Q):
    x, y, z = Q.T
    base = within(Q, 0, 0, 0, 60, 40, 8) & ~((y > 16 - E) & (y < 24 + E) & (x > 30) & (x < 42)) & (np.hypot(x - 30, y - 20) > 4 + E) & (np.hypot(x - 42, y - 20) > 4 + E)
    up = within(Q, 0, 0, 0, 8, 40, 38) & ~((y > 13 - E) & (y < 27 + E) & (z > 20 - E) & (z < 32 + E))
    foot = (x > 8 - 2 * E) & (x < 13) & (z > 8 - 2 * E) & (z < 13) & (y > E) & (y < 40 - E) & (np.hypot(x - 13, z - 13) > 5 + E)
    return base | up | foot


def _bracket_edges():
    c = []
    for y in (0, 40):
        c += [[(0, y, 0), (60, y, 0)], [(60, y, 0), (60, y, 8)], [(60, y, 8), (13, y, 8)], [(8, y, 13), (8, y, 38)], [(8, y, 38), (0, y, 38)], [(0, y, 38), (0, y, 0)], arc((13, 13), 5, 180, 270, lambda a, b, y=y: (a, y, b))]
    c += [[(x, 0, z), (x, 40, z)] for x, z in ((0, 0), (60, 0), (60, 8), (8, 38), (0, 38))]
    for z in (0, 8):
        at = lambda a, b, z=z: (a, b, z)
        c += [[(30, 16, z), (42, 16, z)], [(30, 24, z), (42, 24, z)], arc((30, 20), 4, 90, 270, at), arc((42, 20), 4, -90, 90, at)]
    for x in (0, 8):
        q = [(x, 13, 20), (x, 27, 20), (x, 27, 32), (x, 13, 32)]
        c += [[a, b] for a, b in zip(q, q[1:] + q[:1])]
    return c + [[(0, y, z), (8, y, z)] for y in (13, 27) for z in (20, 32)]


B_SIDE = {"box": [200, 180, 680, 530], "scale": 7.0, "anchor": [[0, 0, 0], [240, 480]], **FRONT}
B_TOP = {"box": [200, 660, 680, 1030], "scale": 7.0, "anchor": [[0, 0, 0], [240, 980]], **TOP}
B_ISO = {"box": [1060, 300, 1660, 1010], "scale": 7.0, "anchor": [[0, 0, 0], [1110, 760]], **ISO}
B_END = {"box": [720, 180, 1030, 530], "scale": 7.0, "anchor": [[0, 0, 0], [760, 480]], "direction": [-1, 0, 0], "up": [0, 0, 1]}
B_VIEWS = {"side": B_SIDE, "top": B_TOP, "end": B_END, "iso": B_ISO}


@once
def bracket_sheet(more=(), pictorial=True):
    s = Sheet(w=1800, h=1150)
    for v in (B_SIDE, B_TOP, B_END, B_ISO)[:4 if pictorial else 3]:
        draw(s, v, _bracket_in, _bracket_edges())
    S, T = (lambda *p: px(B_SIDE, p)), (lambda *p: px(B_TOP, p))
    s.dim(S(0, 0, 0), S(60, 0, 0), -45, "60.0"), s.dim(T(0, 0, 0), T(0, 40, 0), 36, "40.0"), s.dim(S(0, 0, 0), S(0, 0, 38), 36, "38.0"), s.dim(S(60, 0, 8), S(60, 0, 0), 30, "8.0")
    for a, b, off, t, v in more:
        s.dim(px(v, a), px(v, b), off, t)
    p = S(13 - 5 * math.sqrt(.5), 0, 13 - 5 * math.sqrt(.5))
    s.leader(p, (p[0] + 90, p[1] - 90), "R5", kind="radius")
    return s


B_ROWS = [LEN(0, "60.0", (0, 2, 10), (60, 20, 4)), LEN(1, "40.0", (20, 0, 4), (20, 40, 4)), LEN(2, "38.0", (20, 5, 0), (4, 5, 38)), LEN(3, "8.0", (50, 5, 0), (50, 5, 8)),
          {"id": "slot", "type": "slots", "width_mm": 8, "length_mm": 20, "count": 1}]
B_R5 = [{"id": "foot", "kind": "round", "value": "5", "text": "R5", "count": 1}]
LONG = ((30, 20, 8), (42, 20, 8), 130, "12.0", B_TOP)          # between the middles of the slot's ends
B_WIN = {"openings": [{"id": "window", "at": [round(c) for c in px(B_ISO, (4, 18, 27))], "text": "THRU"}]}


def B(part, sheet=None, rows=B_ROWS, views=B_VIEWS, edges=B_R5, **k):
    return verdict(part, sheet or bracket_sheet(), rows, views, edges, **k)


def wide(v, w):
    return {**v, "scale": v["scale"] * w}


C = lambda i, area, truth, split, why, run: Case(f"verdict6/{i}", area, truth, why, run, split=split)
P, O = "part_check", "overlay_sheet"
no = lambda V, *n: {k: v for k, v in V.items() if k not in n}
CASES = [
    # ---- the faces no number explains, settled by the sheet and not by a volume
    C("plate-right", P, "good", "dev", "the part the sheet shows; no volume stated", lambda: verdict(plate(), plate_sheet())),
    C("plate-right-window", P, "good", "dev", "the same, and the opening said to be seen through is open", lambda: verdict(plate(), plate_sheet(), read=WINDOW)),
    C("plate-skin", P, "bad", "dev", "the window is closed by a 1 mm skin: only the picture shows it, and it was laid over", lambda: verdict(plate(skin=1.0), plate_sheet())),
    C("plate-skin-picture-left-out", P, "bad", "dev", "the same skin with the picture not laid over: a view left out must not help", lambda: verdict(plate(skin=1.0), plate_sheet(), views=no(VIEWS, "iso"))),
    C("plate-skin-opening", P, "bad", "dev", "the same skin where the opening was written down", lambda: verdict(plate(skin=1.0), plate_sheet(), read=WINDOW)),
    C("plate-back-pocket", P, "bad", "dev", "a pocket 2 deep in the underside, which no view shows", lambda: verdict(plate(back=True), plate_sheet())),
    C("plate-boss", P, "bad", "dev", "a block 8 x 6 x 2 nobody drew", lambda: verdict(plate(boss=True), plate_sheet())),
    C("plate-floor", P, "bad", "dev", "the pocket 6 deep where the section draws 5 and prints nothing", lambda: verdict(plate(floor=6.0), plate_sheet())),
    C("plate-no-pocket", P, "bad", "dev", "the pocket left out", lambda: verdict(plate(pocket=False), plate_sheet())),
    C("plate-section-left-out", P, "bad", "dev", "the pocket 6 deep, and the section that shows it not laid over", lambda: verdict(plate(floor=6.0), plate_sheet(), views=no(VIEWS, "A-A"))),
    C("plate-other-step", P, "bad", "dev", "the overlay was made with the right part, the STEP checked is another one", lambda: verdict(plate(back=True), plate_sheet(), old=plate())),
    C("bracket-right", P, "good", "heldout", "another part, four views, no volume", lambda: B(bracket())),
    C("bracket-right-window", P, "good", "heldout", "the same with THRU written down", lambda: B(bracket(), read=B_WIN)),
    C("bracket-right-no-picture", P, "good", "heldout", "a sheet without a pictorial view: three views say everything but the slot's depth, and its row says through",
      lambda: B(bracket(), bracket_sheet(pictorial=False), [*B_ROWS[:4], {**B_ROWS[4], "through": True}], no(B_VIEWS, "iso"))),
    C("bracket-skin", P, "bad", "heldout", "the window in the upright closed by 1 mm at the back", lambda: B(bracket(skin=1.0))),
    C("bracket-skin-thru", P, "bad", "heldout", "the same with THRU written down", lambda: B(bracket(skin=1.0), read=B_WIN)),
    C("bracket-back", P, "bad", "heldout", "a pocket 3 deep in the back of the upright, seen in no view", lambda: B(bracket(back=True))),
    C("bracket-rib", P, "bad", "heldout", "a lug 1.5 high on the upright that is not drawn; the height row still finds its plane", lambda: B(bracket(rib=True))),
    C("bracket-nose", P, "bad", "heldout", "an R2 on the base's free edge that is drawn sharp", lambda: B(bracket(nose=2.0))),
    C("bracket-slot-blind", P, "bad", "heldout", "the slot only 6 deep, drawn through in the picture", lambda: B(bracket(deep=6.0))),
    # ---- a callout belongs to the edge its arrow points at
    C("arrow-swapped", P, "bad", "dev", "R3 where the R6 arrow points and R6 where the R3 arrow points", lambda: verdict(plate(left=3.0, right=6.0), plate_sheet())),
    C("arrow-sharp", P, "bad", "dev", "the corner under the R3 arrow is sharp; an R3 stands at another corner", lambda: verdict(plate(right=0.0, low=3.0), plate_sheet())),
    C("arrow-right-other-order", P, "good", "dev", "the right part, the two callouts listed the other way round with their places given to the pixel",
      lambda: verdict(plate(), plate_sheet(), edges=[R63[1] | {"at": [round(c) for c in px(V_TOP, (77 + 3 * math.sqrt(.5), 47 + 3 * math.sqrt(.5), 12))]}, R63[0] | {"at": [round(c) for c in px(V_TOP, (6 - 6 * math.sqrt(.5), 44 + 6 * math.sqrt(.5), 12))]}])),
    C("arrow-wrong-size", P, "bad", "dev", "R2.5 built where R3 is called; another R3 stands at the lower left", lambda: verdict(plate(right=2.5, low=3.0), plate_sheet())),
    C("arrow-foot-sharp", P, "bad", "heldout", "the foot of the upright sharp, and an R5 on the free edge instead", lambda: B(bracket(r=0.0, nose=5.0))),
    C("arrow-foot-4", P, "bad", "heldout", "the foot R4, and an R5 on the free edge", lambda: B(bracket(r=4.0, nose=5.0))),
    C("arrow-no-view", P, "bad", "heldout", "the foot sharp, an R5 elsewhere, and the view with the arrow not laid over", lambda: B(bracket(r=0.0, nose=5.0), views=no(B_VIEWS, "side"))),
    # ---- printed sizes that were put aside
    C("old-left-out-wrong", P, "bad", "dev", "the window 20.5 wide, its printed 20.0 left out as 'built so', the part's own volume stated: nothing new is used",
      lambda: verdict(plate(win=(20, 15, 40.5, 31)), plate_sheet(more=[WIDE]), ROWS + VOL(plate(win=(20, 15, 40.5, 31))), left_out={"d3": "rim, built so"}, overlay=False)),
    C("old-left-out-thread", P, "good", "dev", "a length that is the depth of a thread, left out as such, with the volume stated", lambda: verdict(plate(), plate_sheet(more=[DEEP]), ROWS + VOL(plate()), left_out={"d3": "thread depth: a STEP does not carry it"}, overlay=False)),
    C("left-out-wrong", P, "bad", "dev", "the window 20.3 wide, 20.0 left out, the sheet laid over", lambda: verdict(plate(win=(20, 15, 40.3, 31)), plate_sheet(more=[WIDE]), left_out={"d3": "rim, built so"})),
    C("left-out-right", P, "good", "dev", "the window right and its width left out of the rows: it can be measured between the lines the arrows stand at", lambda: verdict(plate(), plate_sheet(more=[WIDE]), left_out={"d3": "no row written"})),
    C("left-out-same", P, "good", "dev", "a printed length repeated in a second view, left out as the same as the first", lambda: verdict(plate(), plate_sheet(more=[((0, 23, 0), (80, 23, 0), -25, "80.0", V_SEC)]), left_out={"d3": {"same_as": "d0", "why": "repeated in A-A"}})),
    C("old-left-out-height", P, "bad", "heldout", "the upright 37.5 high, its 38.0 left out with a confident reason, the part's own volume stated",
      lambda: B(bracket(tall=37.5), None, [*B_ROWS[:2], *B_ROWS[3:], *VOL(bracket(tall=37.5))], left_out={"d2": "held by the bounding box"}, overlay=False)),
    C("left-out-height", P, "bad", "heldout", "the upright 37.8 high, 38.0 left out, the sheet laid over", lambda: B(bracket(tall=37.8), None, [*B_ROWS[:2], *B_ROWS[3:]], left_out={"d2": "held by the bounding box"})),
    C("left-out-same-wrong", P, "bad", "heldout", "the upright 37.8 high, its 38.0 left out as the same as the 40.0", lambda: B(bracket(tall=37.8), None, [*B_ROWS[:2], *B_ROWS[3:]], left_out={"d2": {"same_as": "d1", "why": "the same size"}})),
    C("left-out-height-right", P, "good", "heldout", "the upright right, its 38.0 left out of the rows", lambda: B(bracket(), None, [*B_ROWS[:2], *B_ROWS[3:]], left_out={"d2": "no row written"})),
    C("bracket-right-middles", P, "good", "heldout", "the right part, with 12.0 between the middles of the slot's ends as a row of its own",
      lambda: B(bracket(), bracket_sheet(more=[LONG]), [*B_ROWS, {"id": "mid", "type": "dimension", "value": "12.0", "of": [{"axis": [26, 20, 4]}, {"axis": [46, 20, 4]}], "reads": "d4"}])),
]
