"""Radius and chamfer callouts that never reach the part: does `read_sheet` ask for them, and does `part_check` find the edges they leave out?
Sheets are drawn by this file with PIL, parts are built from numbers it chooses, so which edge is sharp is known by construction. No benchmark drawing is used.

  sheet(...)   a front view w x h and a side view h x d with three lengths, leaders with the text given, notes in the margin
  put(...)     the whole road: read_sheet with the readings and callouts, then part_check with its found.json. The verdict is the run's own status; the part's own volume is stated, so nothing
               but the edge callouts can refuse it
Two bad cases use only what existed before the round (a callout read as one radius); the others need the new keys, so the frozen baseline refuses them all: right for bad ones by accident, a false alarm
for good ones."""
import os

import build123d as bd
import skimage  # noqa: F401  (the lane skips without it)

from tests.breakit.cases_cadgen import _dir, step_of
from tests.breakit.cases_draw4 import box, cyl
from tests.breakit.cases_read3 import Sheet
from tests.breakit.harness import Case

K = 7.0
PX = lambda x, y: (420 + K * x, 820 - K * y)


def sheet(w=80, h=50, d=12, leaders=(), notes=()):
    """leaders: ((x, y) mm in the front view, text); the tip lies there, the tail goes up and to the left or right"""
    s = Sheet(w=1700)
    s.poly([PX(0, 0), PX(w, 0), PX(w, h), PX(0, h)])
    Q = lambda z, y: (1250 + K * z, 820 - K * y)
    s.poly([Q(0, 0), Q(d, 0), Q(d, h), Q(0, h)])
    s.dim(PX(0, 0), PX(w, 0), -60, f"{w:.1f}"), s.dim(PX(0, 0), PX(0, h), 70, f"{h:.1f}"), s.dim(Q(0, 0), Q(d, 0), -60, f"{d:.1f}")
    for i, ((x, y), t) in enumerate(leaders):
        p, n = PX(x, y), len(s.dims)
        s.leader(p, (p[0] + (120 if x > w / 2 else -120), p[1] - 130 - 40 * i), t, kind="radius")
        del s.dims[n:]
    for i, t in enumerate(notes):
        s.text((1380, 130 + 36 * i), t)
    return s


PL = lambda *p: {"plane": list(p)}


def rows(w=80, h=50, d=12, at=None):
    """the three lengths, between flats touched at the heights given"""
    x, y, z = at or (w / 2, h / 2, d / 2)
    L = lambda i, v, a, b: {"id": f"d{i}", "type": "dimension", "value": f"{v:.1f}", "of": [PL(*a), PL(*b)], "reads": f"d{i}"}
    return [L(0, w, (0, y, z), (w, y, z)), L(1, h, (x, 0, z), (x, h, z)), L(2, d, (x, y, 0), (x, y, d))]


def put(part, s, edges=None, notes=(), req=None, extra=(), read=None, **job):
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    out = _dir()
    d = [dict(x, id=f"d{i}") for i, x in enumerate(s.dims)]
    new = {} if edges is None else {"edges": edges, **({} if notes is None else {"general_notes": list(notes)})}
    r = run_verb("cad", "read_sheet", VERBS["read_sheet"], {"image": s.save(), "dimensions": d, **new, **(read or {})}, out, echo=False)
    if r["status"] == "bad_job":
        return "refused", r["error"]
    if r["status"] == "error":
        raise RuntimeError(r["error"])
    q = (req or rows()) + [{"type": "volume", "value_mm3": part.volume}, *extra]
    r = run_verb("cad", "part_check", VERBS["part_check"], {"step": step_of(part), "sheet": os.path.join(out, "found.json"), "requirements": q, **job}, _dir(), echo=False)
    if r["status"] == "error":
        raise RuntimeError(r["error"])
    return {"ok": "pass", "check_failed": "fail", "bad_job": "refused"}[r["status"]], str(r.get("failed_checks") or r.get("error") or "")


# ------------------------------------------------------------------------------------------------ parts
mid = lambda e: e @ .5
on = lambda e, **k: all(abs(getattr(mid(e), a) - v) < 1e-6 for a, v in k.items())


def block(r=1.0, skip=None, cut=bd.fillet):
    """80 x 50 x 12, every edge rounded but those `skip` picks"""
    p = box(0, 0, 0, 80, 50, 12)
    return cut([e for e in p.edges() if not (skip and skip(e))], r)


def corners(r=3.0, n=4, one=None):
    """80 x 50 x 12 with n upright corners rounded; the last of them by `one`"""
    p = box(0, 0, 0, 80, 50, 12)
    for i, (x, y) in enumerate(((0, 0), (80, 0), (80, 50), (0, 50))[:n]):
        p = bd.fillet([e for e in p.edges() if on(e, X=x, Y=y)], one if one and i == n - 1 else r)
    return p


def holed(r=.5, d=8):
    """every outside edge of the block rounded, then a hole drilled through: its mouths stay sharp"""
    return block(r) - cyl(40, 25, -1, 13, d / 2)


def chamfered(a=1.0, b=1.0):
    """a 1 x 45 chamfer on the two upright edges at x = 0"""
    p = box(0, 0, 0, 80, 50, 12)
    for y, c in ((0, a), (50, b)):
        p = bd.chamfer([e for e in p.edges() if on(e, X=0, Y=y)], c)
    return p


def tray(r=3.0, skip=None, outside=None):
    """a 60 x 30 pocket 8 deep: upright corners and floor edges rounded, the outside left sharp"""
    hole = box(10, 10, 4, 70, 40, 12)
    hole = bd.fillet([e for e in hole.edges() if not on(e, Z=12) and not (skip and skip(e))], r)
    p = box(0, 0, 0, 80, 50, 12)
    return (bd.fillet(p.edges(), outside) if outside else p) - hole


def noted(r=5.0, big=10.0, one=None):
    """a flat plate: three corners by the general note, one R10"""
    p = box(0, 0, 0, 80, 50, 12)
    for (x, y), q in (((0, 0), r), ((80, 0), r), ((80, 50), one or r), ((0, 50), big)):
        p = bd.fillet([e for e in p.edges() if on(e, X=x, Y=y)], q)
    return p


def leaning(r=2.0):
    """a round post that leans 20 degrees out of the block: the R2 at its foot is a free-form surface in the file"""
    p = box(0, 0, 0, 80, 50, 12)
    post = bd.Pos(40, 25, 12) * bd.Rot(0, 20, 0) * bd.Pos(0, 0, 7) * bd.Cylinder(8, 24)
    q = p + post
    foot = [e for e in q.edges() if abs(e.bounding_box().min.Z - 12) < 1e-5 and abs(e.bounding_box().max.Z - 12) < 1e-5 and e.geom_type != bd.GeomType.LINE]
    return bd.fillet(foot, r)


def shaft(r=1.0, c=1.0, other=None):
    """dia 30 x 20 and dia 20 x 30 on z: R1 at the shoulder, a 1 x 45 chamfer at each end"""
    p = cyl(0, 0, 0, 20, 15) + cyl(0, 0, 20, 50, 10)
    p = bd.fillet([e for e in p.edges() if on(e, Z=20) and abs(e.length - 62.83) < .1], r) if r else p
    for z, q in ((0, c), (50, other if other is not None else c)):
        p = bd.chamfer([e for e in p.edges() if on(e, Z=z)], q) if q else p
    return p


SHAFT = [{"id": "d0", "type": "dimension", "value": "50.0", "of": [PL(0, 0, 0), PL(0, 0, 50)], "reads": "d0"}, {"id": "d1", "type": "dimension", "kind": "diameter", "value": "30.0", "of": [{"round": [15, 0, 10]}], "reads": "d1"},
         {"id": "d2", "type": "dimension", "kind": "diameter", "value": "20.0", "of": [{"round": [10, 0, 35]}], "reads": "d2"}]


def hexagon(skip=False):
    """a six-sided block 80 long between two corners, 12 thick: its upright edges turn by 60 degrees only"""
    p = bd.Pos(40, 34.641016, 0) * bd.extrude(bd.RegularPolygon(40, 6), 12)
    return bd.fillet([e for e in p.edges() if not (skip and abs(e.length - 12) < 1e-6)], 1.0)


HEX = [{"id": "d0", "type": "dimension", "value": "80.0", "of": [{"side": [0, 34.64, 6], "to": "-x"}, {"side": [80, 34.64, 6], "to": "+x"}], "reads": "d0"}]


# ------------------------------------------------------------------------------------------------ callouts
E = lambda i, v, text, **k: {"id": i, "kind": "round", "value": v, "text": text, **k}
TIP = list(map(round, PX(80, 50)))
TIP0 = list(map(round, PX(0, 50)))
ALL1 = E("all", "1", "R1 (ALL OUTSIDE EDGES)", scope="outside", at=TIP)
S_ALL = lambda t="R1 (ALL OUTSIDE EDGES)": sheet(leaders=[((80, 50), t)])
FOUR = E("c", "3", "4X R3", count=4, at=TIP)
CH = lambda i, v, text, **k: {**E(i, v, text, **k), "kind": "chamfer"}
OLD = {"id": "r", "type": "dimension", "kind": "radius", "value": "1", "of": [{"round": [79.7, 49.7, 6]}], "reads": "d3"}


def old(part, s, v, q):
    """the callout handed in the way it was before: one radius, one place"""
    s.dims.append({"value": v, "kind": "radius", "at": TIP})
    return put(part, s, req=rows() + [q])


upright = lambda e: on(e, X=80, Y=50)
low = lambda e: on(e, Y=0, Z=0)
floor = lambda e: on(e, Z=4) and on(e, Y=10)
C = lambda i, truth, split, why, run: Case(f"round5/{i}", "part_check", truth, why, run, split)
NOTE5 = "ALL RADII 5 UNLESS NOTED"
DRAWN = {"id": "rim", "kind": "round", "value": "1", "drawn": "double line along the whole outline in both views", "scope": "outside"}
CASES = [
    C("all-right", "good", "dev", "R1 on all outside edges, and every one has it", lambda: put(block(), S_ALL(), [ALL1])),
    C("all-one-sharp", "bad", "dev", "the same with one 80 mm edge left sharp", lambda: put(block(skip=low), S_ALL(), [ALL1])),
    C("all-read-as-one", "bad", "dev", "one edge sharp, and the callout handed in as a radius at one place", lambda: old(block(skip=low), S_ALL(), "1", OLD)),
    C("all-too-small", "bad", "dev", "every outside edge rounded, but by 0.6", lambda: put(block(.6), S_ALL(), [ALL1])),
    C("four-right", "good", "dev", "4X R3, four corners", lambda: put(corners(), sheet(leaders=[((80, 50), "4X R3")]), [FOUR])),
    C("four-three", "bad", "dev", "4X R3, three corners", lambda: put(corners(n=3), sheet(leaders=[((80, 50), "4X R3")]), [FOUR])),
    C("note-not-mentioned", "bad", "dev", "a note asks for R1 on all outside edges; the job never says that it looked for notes, and the part has none of them",
      lambda: put(block(skip=lambda e: not low(e)), sheet(notes=["ALL OUTSIDE EDGES R1"]), [], None)),
    C("chamfer-right", "good", "dev", "2X 1 x 45 on two upright edges", lambda: put(chamfered(), sheet(leaders=[((0, 50), "2X 1 x 45°")]), [CH("c", "1", "2X 1 x 45°", count=2, at=TIP0)])),
    C("chamfer-one-small", "bad", "dev", "one of the two chamfers is 0.7", lambda: put(chamfered(b=.7), sheet(leaders=[((0, 50), "2X 1 x 45°")]), [CH("c", "1", "2X 1 x 45°", count=2, at=TIP0)])),
    C("exempt-right", "good", "dev", "R0.5 on everything unmarked; the hole's two mouths are drawn sharp and exempted by name",
      lambda: put(holed(), sheet(notes=["UNMARKED EDGES R0.5"]), [E("u", "0.5", "UNMARKED EDGES R0.5", scope="all", note=True)], ["UNMARKED EDGES R0.5"],
                  req=rows(at=(20, 25, 6)), extra=[{"type": "holes", "d_mm": 8, "count": 1}], edge_exempt=[{"hole": 8, "why": "mouths of the dia 8 hole: drawn as one line in the front view"}])),
    C("exempt-not-enough", "bad", "dev", "the same with one outside edge sharp too, which the exemption does not name",
      lambda: put(block(.5, low) - cyl(40, 25, -1, 13, 4), sheet(notes=["UNMARKED EDGES R0.5"]), [E("u", "0.5", "UNMARKED EDGES R0.5", scope="all", note=True)], ["UNMARKED EDGES R0.5"],
                  req=rows(at=(20, 25, 6)), extra=[{"type": "holes", "d_mm": 8, "count": 1}], edge_exempt=[{"hole": 8, "why": "mouths of the dia 8 hole: drawn as one line in the front view"}])),
    C("none-right", "good", "dev", "a sheet without any radius, chamfer or note, and it says so", lambda: put(box(0, 0, 0, 80, 50, 12), sheet(), [])),
    C("leader-not-read", "bad", "dev", "the sheet has a leader R3; the list of callouts is handed in empty", lambda: put(box(0, 0, 0, 80, 50, 12), sheet(leaders=[((80, 50), "R3")]), [])),

    C("inside-right", "good", "heldout", "R3 on all inside corners of a pocket; outside is sharp, as drawn", lambda: put(tray(), sheet(notes=["ALL INSIDE CORNERS R3"]),
      [E("i", "3", "ALL INSIDE CORNERS R3", scope="inside", note=True)], ["ALL INSIDE CORNERS R3"], req=rows(at=(40, 25, 6))[:2] + [dict(rows()[2], of=[PL(40, 25, 0), PL(5, 5, 12)])])),
    C("inside-floor-sharp", "bad", "heldout", "one floor edge of the pocket left sharp", lambda: put(tray(skip=floor), sheet(notes=["ALL INSIDE CORNERS R3"]),
      [E("i", "3", "ALL INSIDE CORNERS R3", scope="inside", note=True)], ["ALL INSIDE CORNERS R3"], req=rows(at=(40, 25, 6))[:2] + [dict(rows()[2], of=[PL(40, 25, 0), PL(5, 5, 12)])])),
    C("wrong-side", "bad", "heldout", "R3 asked of the outside edges, and it is the pocket inside that has them", lambda: put(tray(), sheet(notes=["ALL OUTSIDE EDGES R3"]),
      [E("i", "3", "ALL OUTSIDE EDGES R3", scope="outside", note=True)], ["ALL OUTSIDE EDGES R3"], req=rows(at=(40, 25, 6))[:2] + [dict(rows()[2], of=[PL(40, 25, 0), PL(5, 5, 12)])])),
    C("radii-right", "good", "heldout", "a plate with sharp rims: the note gives a size to radii, it does not ask for rounds", lambda: put(noted(), sheet(leaders=[((0, 50), "R10")], notes=[NOTE5]),
      [E("big", "10", "R10", count=1, at=TIP0), E("n", "5", NOTE5, scope="radii", note=True)], [NOTE5])),
    C("radii-one-off", "bad", "heldout", "one corner R4 under the same note", lambda: put(noted(one=4.0), sheet(leaders=[((0, 50), "R10")], notes=[NOTE5]),
      [E("big", "10", "R10", count=1, at=TIP0), E("n", "5", NOTE5, scope="radii", note=True)], [NOTE5])),
    C("free-form-round", "good", "heldout", "the R2 round a leaning post, which the file holds as a spline surface", lambda: put(leaning(), sheet(leaders=[((40, 25), "R2")]),
      [E("f", "2", "R2", count=1, at=list(map(round, PX(40, 25))))], req=rows(at=(5, 5, 6)), extra=[{"type": "bosses", "d_mm": 16, "count": 1}])),
    C("free-form-too-big", "bad", "heldout", "the same round built 2.5", lambda: put(leaning(2.5), sheet(leaders=[((40, 25), "R2")]),
      [E("f", "2", "R2", count=1, at=list(map(round, PX(40, 25))))], req=rows(at=(5, 5, 6)), extra=[{"type": "bosses", "d_mm": 16, "count": 1}])),
    C("chamfer-for-round", "bad", "heldout", "all outside edges broken by 1 x 45 where R1 is asked", lambda: put(block(cut=bd.chamfer), S_ALL(), [ALL1])),
    C("chamfer-all", "good", "heldout", "1 x 45 on all outside edges, mitred at the corners", lambda: put(block(cut=bd.chamfer), S_ALL("1 x 45° ALL EDGES"), [CH("a", "1", "1 x 45° ALL EDGES", scope="outside", at=TIP)])),
    C("count-and-text-differ", "bad", "heldout", "the text says 4X, the job says one place, the part has one", lambda: put(corners(n=1), sheet(leaders=[((80, 50), "4X R3")]), [dict(FOUR, count=1)])),
    C("all-called-one", "bad", "heldout", "the text says ALL, the job says one place, the part has one", lambda: put(block(skip=lambda e: not low(e)), S_ALL(), [E("all", "1", "R1 (ALL OUTSIDE EDGES)", count=1, at=TIP)])),
    C("exempt-nowhere", "bad", "heldout", "a sharp edge waved through by a reason that names no place", lambda: put(block(skip=low), S_ALL(), [ALL1], edge_exempt=[{"why": "the kernel refused some edges"}])),
    C("drawn-not-printed", "bad", "heldout", "no callout, but a double line all round taken down as drawn; one upright edge is sharp", lambda: put(block(skip=upright), sheet(), [DRAWN])),
    C("drawn-right", "good", "heldout", "the same with every edge round", lambda: put(block(), sheet(), [DRAWN])),
    C("shaft-right", "good", "heldout", "a turned part: R1 at the shoulder, 2X 1 x 45 at the ends", lambda: put(shaft(), turned(), TURN, req=SHAFT, extra=[{"type": "bosses", "d_mm": 30, "count": 1}])),
    C("shaft-one-end", "bad", "heldout", "the chamfer at one end is missing", lambda: put(shaft(other=0), turned(), TURN, req=SHAFT, extra=[{"type": "bosses", "d_mm": 30, "count": 1}])),
    C("blunt-edges", "bad", "heldout", "six upright edges that turn by 60 degrees only, left sharp under ALL OUTSIDE EDGES", lambda: put(hexagon(True), flat6(), [ALL1], req=HEX)),
    C("blunt-edges-right", "good", "heldout", "the same with all of them round", lambda: put(hexagon(), flat6(), [ALL1], req=HEX)),
]


def turned():
    """the shaft lying down: 50 long, dia 30 and dia 20"""
    s = Sheet(w=1700)
    P = lambda z, y: (420 + 10 * z, 500 - 10 * y)
    s.poly([P(1, -15), P(20, -15), P(20, -10), P(49, -10), P(50, -9), P(50, 9), P(49, 10), P(20, 10), P(20, 15), P(1, 15), P(0, 14), P(0, -14)])
    s.dim(P(0, -15), P(50, -15), -70, "50.0"), s.dim(P(0, -15), P(0, 15), 80, "30.0", kind="diameter"), s.dim(P(50, 10), P(50, -10), 80, "20.0", kind="diameter")
    s.leader(P(20.3, 10.3), (P(20, 10)[0] + 150, P(20, 10)[1] - 120), "R1"), s.leader(P(.5, 14.5), (P(0, 15)[0] - 60, P(0, 15)[1] - 130), "2X 1 x 45°")
    del s.dims[3:]
    return s


TURN = [E("s", "1", "R1", count=1, at=[623, 397]), CH("e", "1", "2X 1 x 45°", count=2, at=[425, 355])]


def flat6():
    s = Sheet(w=1700)
    h = 34.641016
    s.poly([PX(0, h), PX(20, 0), PX(60, 0), PX(80, h), PX(60, 2 * h), PX(20, 2 * h)])
    s.dim(PX(0, 0), PX(80, 0), -60, "80.0")
    s.leader(TIP, (TIP[0] + 130, TIP[1] - 150), "R1 (ALL OUTSIDE EDGES)")
    del s.dims[1:]
    return s
