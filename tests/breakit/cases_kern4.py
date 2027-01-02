"""The modelling faults that cost an agent parts on unseen drawings: a broken solid called ok, rounds that were given up or crashed the kernel, and things a history could not say (keep only what two
bodies share, an ellipse, an outline beginning with an arc, arcs fixed by all their points, a folded sheet carried on, pressed beads, louvres, gussets, closed hems).

Every shape here is made up for this file. Truth is a closed form or a scipy integral written here, and a look at the written STEP that does not use PHLASMA: each face must stand BRepCheck alone and
take triangles, and a round of radius r on a square edge must leave the old edge r (sqrt 2 - 1) outside the skin. A wanted part that is delivered broken counts as "fail"."""
import math
import os
import subprocess
import sys

import build123d as bd
from OCP.BRep import BRep_Tool
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.TopLoc import TopLoc_Location
from scipy.integrate import quad

from phlasma.cad.verbs import VERBS
from phlasma.core.jobs import run_verb
from tests.breakit.cases_cadgen import _dir
from tests.breakit.harness import Case

PI, HALF = math.pi, math.sqrt(2) - 1


# ------------------------------------------------------------------------------------------------ an outside look at the file
def broken(step):
    s = bd.import_step(step)
    out = [] if s.is_valid and len(s.solids()) == 1 else [f"{len(s.solids())} bodies, valid {s.is_valid}"]
    for mm, rad in ((.05, .2), (.007, .1)):
        BRepTools.Clean_s(s.wrapped)
        BRepMesh_IncrementalMesh(s.wrapped, mm, False, rad, False)
        for f in s.faces():
            t = BRep_Tool.Triangulation_s(f.wrapped, TopLoc_Location())
            if t is None or not t.NbTriangles() or not BRepCheck_Analyzer(f.wrapped).IsValid():
                out.append(f"a {f.geom_type.name} at {[round(float(v), 2) for v in f.center()]}")
    return out


def gaps(step, rows):
    """rows [(point on the old edge, r)]: those not rounded r, for a square edge"""
    skin = bd.Compound(list(bd.import_step(step).faces()))
    d = lambda p: skin.distance_to(bd.Vertex(*p))
    return [(p, round(d(p), 4)) for p, r in rows if abs(d(p) - r * HALF) > .03 * r]


def made(job, vol=None, tol=1e-5, rounds=(), left=None, verb="feature_tree"):
    r = run_verb("cad", verb, VERBS[verb], {"name": "k4", **job}, _dir(), echo=False)
    if r["status"] == "error":
        raise RuntimeError(r["error"])
    if r["status"] != "ok":
        return {"check_failed": "fail", "bad_job": "refused"}[r["status"]], str(r.get("failed_checks") or r.get("error")) + str(r["checks"].get("history", {}).get("error") if r.get("checks") else "")
    step = r["outputs"]["step"]
    bad = broken(step)
    if bad:
        return "pass" if vol == "bad" else "fail", f"called ok, but the file is broken: {bad[:3]}"
    if vol == "bad":
        return "pass", ""
    got = bd.import_step(step).volume
    if vol and abs(got - vol) > tol * vol:
        return "fail", f"called ok, but the volume is {got:.3f} and should be {vol:.3f}"
    miss = gaps(step, rounds)
    if miss:
        return "fail", f"called ok, but not rounded at {miss[:4]}"
    if left is not None:
        import json
        h = json.load(open(r["outputs"]["history"]))["history"]
        rows = [q for x in h for q in x.get("left", [])]
        if len(rows) > left:
            return "fail", f"{len(rows)} edges left sharp where {left} have to be: {[q['at'] for q in rows[:4]]}"
    return "pass", ""


def tree(feats, *a, **k):
    return made({"features": feats}, *a, **k)


def apart(name):
    """the case in a process of its own, because it is known to kill the kernel"""
    src = f"from tests.breakit import cases_kern4 as K; v = K.{name}; v = v if isinstance(v, tuple) else (v, ''); print('VERDICT', v[0], v[1])"
    p = subprocess.run([sys.executable, "-c", src], capture_output=True, text=True, timeout=300, cwd=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
    line = next((q for q in p.stdout.splitlines() if q.startswith("VERDICT")), None)
    if line is None:
        raise RuntimeError(f"the process died with {p.returncode}: {p.stderr[-120:]}")
    _, v, d = (line + "  ").split(" ", 2)
    return v, d.strip()


# ------------------------------------------------------------------------------------------------ shapes
def box(i, lo, size, **k):
    return {"id": i, "type": "box", "min": list(lo), "size": list(size), **k}


def cyl(i, base, d, L, axis="+z", **k):
    return {"id": i, "type": "cylinder", "base": list(base), "axis": axis, "d": d, "length": L, **k}


def prism(i, pts, z, h, **k):
    return {"id": i, "type": "prism", "normal": "z", "points": pts, "from": z, "depth": h, **k}


def fixed(*names):
    return [{"type": "fix", "p": p} for p in names]


def rest(r, i="rr", **k):
    return {"id": i, "type": "fillet_rest", "r": r, **k}


BORE, BR, YB = (60.0, 25.0), 10.0, 15.0


def pocket(r=5.0, digits=12, x0=10.0):
    """(outline, area) of a pocket 30 wide whose two long walls run into a dia 20 boss circle by arcs of r that exactly touch it"""
    yb = YB - r
    xc = BORE[0] - math.sqrt((BR + r) ** 2 - yb ** 2)          # arc centres at (xc, 25 -+ yb)
    hit = lambda s: (xc + (BORE[0] - xc) * r / (BR + r), BORE[1] + s * (yb - yb * r / (BR + r)))
    f = lambda p: [round(v, digits) for v in p]

    def via(s):
        a, b = (xc, BORE[1] + s * YB), hit(s)
        m = ((a[0] + b[0]) / 2 - xc, (a[1] + b[1]) / 2 - BORE[1] - s * yb)
        n = math.hypot(*m)
        return f((xc + m[0] / n * r, BORE[1] + s * yb + m[1] / n * r))
    pts = [[x0, BORE[1] - YB], f((xc, BORE[1] - YB)), {"via": via(-1), "to": f(hit(-1))}, {"via": [BORE[0] - BR, BORE[1]], "to": f(hit(1))}, {"via": via(1), "to": f((xc, BORE[1] + YB))}, [x0, BORE[1] + YB]]
    yh = hit(1)[1] - BORE[1]
    edge = lambda y: BORE[0] - math.sqrt(BR ** 2 - y * y) if y < yh else xc + math.sqrt(max(0.0, r * r - (y - yb) ** 2))
    return pts, 2 * (quad(edge, 0, yh, epsabs=1e-11)[0] + quad(edge, yh, YB, epsabs=1e-11)[0] - x0 * YB)


def lever(digits=12, floor=None, r=5.0, extra=(), web=5.0):
    """plate 80 x 50 x 24, that pocket right through, a 10 web back in it, and the boss 30 tall on the circle the pocket's wall already follows"""
    pts, a = pocket(r, digits)
    F = [box("plate", (0, 0, -12), (80, 50, 24)), prism("pk", pts, -13, 26, mode="cut"), box("web", (5, 5, -web), (55, 40, 2 * web)), cyl("boss", (*BORE, -15), 2 * BR, 30)]
    if floor:
        F.append({"id": "ff", "type": "fillet", "edges": {"between": ["web", "pk"]}, "r": floor})
    return F + list(extra), 80 * 50 * 24 - a * 24 + a * 2 * web + PI * BR ** 2 * 6


def ring_in_slot(digits, turn=0.0, R=27.5, w=8.0):
    """a 120 square plate with a slot whose end lies on the dia 55 circle, and then the dia 55 ring on that circle: two cylinders that are one, but for the rounding of the slot's corners"""
    x = math.sqrt(R * R - w * w)
    q = lambda p: [round(p[0] * math.cos(turn) - p[1] * math.sin(turn), digits), round(p[0] * math.sin(turn) + p[1] * math.cos(turn), digits)]
    pts = [q((x, -w)), q((50, -w)), q((50, w)), q((x, w)), {"via": q((R, 0)), "to": q((x, -w))}]
    a = 2 * w * 50 - (R * R * math.asin(w / R) + w * x)
    return [box("b", (-60, -60, 0), (120, 120, 10)), prism("s", pts, -1, 12, mode="cut"), cyl("ring", (0, 0, 0), 2 * R, 20)], 144000 - 10 * a + PI * R * R * 10


def arm_on_ring(digits):
    """a ring, and an arm whose inner end is drawn on the ring's own circle with rounded coordinates"""
    R, w = 27.5, 8.0
    x = math.sqrt(R * R - w * w)
    q = lambda *p: [round(v, digits) for v in p]
    return [cyl("ring", (0, 0, 0), 55, 20), prism("arm", [q(x, -w), [60, -w], [60, w], q(x, w), {"via": [R, 0], "to": q(x, -w)}], 0, 10)], PI * R * R * 20 + 10 * (2 * w * 60 - (R * R * math.asin(w / R) + w * x))


STEP03 = [box("body", (0, 0, 0), (60, 40, 20)), box("pad", (30, 0, 20), (30, 40, .3))]
NOTCHED = [box("body", (0, 0, 0), (60, 40, 20)), box("rib", (20, 0, 20), (6, 40, 12)), cyl("boss", (45, 20, 20), 16, 10), cyl("bore", (45, 20, -1), 8, 40, mode="cut"), box("slot", (-1, 15, 8), (12, 10, 20), mode="cut")]
NOTCH_AT = [((30, 0, 0), 1), ((30, 40, 0), 1), ((0, 5, 20), 1), ((60, 20, 0), 1), ((60, 20, 20), 1), ((20, 20, 32), 1), ((26, 20, 32), 1), ((45, 12, 30), 1), ((45, 28, 30), 1), ((0, 15, 14), 1), ((0, 25, 14), 1), ((5, 15, 20), 1), ((11, 15, 14), 1), ((5, 15, 8), 1), ((23, 0, 32), 1), ((11, 20, 8), 1)]
WEDGE = [prism("body", [[0, 0], [50, 0], [50, 30], [0, 30]], 0, 12), cyl("lug", (50, 15, 0), 30, 12), cyl("lb", (50, 15, -1), 12, 20, mode="cut"), prism("nib", [[10, 30], [30, 30], [30, 42, 4], [10, 42, 4]], 0, 7)]
WEDGE_AT = [((20, 0, 0), .5), ((20, 0, 12), .5), ((0, 15, 0), .5), ((0, 15, 12), .5), ((65, 15, 0), .5), ((65, 15, 12), .5), ((5, 30, 12), .5), ((20, 42, 7), .5), ((20, 42, 0), .5), ((10, 35, 7), .5), ((30, 35, 7), .5), ((44, 15, 12), .5), ((44, 15, 0), .5), ((20, 30, 7), .5)]


def outline(names, pts=None, cons=None, h=5, arcs=None, lines=None, **k):
    """a 40 x 20 block with a round end of R10: named, in the order given"""
    P = pts or {"a": [0, 0], "b": [40, 0], "c": [40, 20], "d": [0, 20], "m": [0, 10]}
    return [{"id": "s", "type": "sketch", "points": P, "lines": lines or {"l0": ["a", "b"], "l1": ["b", "c"], "l2": ["c", "d"]}, "arcs": arcs or {"r": ["m", "d", "a"]},
             "constraints": cons or fixed("a", "b", "c", "d") + [{"type": "vertical", "a": "a", "b": "m"}]}, {"id": "e", "type": "extrude", "sketch": "s", "outer": names, "depth": h, **k}]


def ess(internal=False, bad=0.0):
    """a bar with one wavy side: two arcs of 90 degrees that run into each other, R20 then R10, their shared point found by the sketch from `tangent_circles` alone"""
    h = math.sqrt(.5)
    c1, c2 = (0.0, 0.0), (30 * h, 30 * h)          # centres 30 apart along 45 degrees: the circles touch at 20 (h, h)
    P = {"o": [-40, 0], "s": [20, 0], "t": [20 * h + .2, 20 * h - .2], "e": [c2[0], c2[1] + 10], "k": [-40, c2[1] + 10], "c1": list(c1), "c2": list(c2)}
    L = {"l0": ["o", "s"], "l1": ["e", "k"], "l2": ["k", "o"]}
    A = {"a1": ["c1", "s", "t"], "a2": ["c2", "e", "t"]}
    C = fixed("o", "s", "e", "k", "c1", "c2") + [{"type": "radius", "circle": "a1", "r": 20 + bad}, {"type": "radius", "circle": "a2", "r": 10}, {"type": "tangent_circles", "c1": "a1", "c2": "a2", "internal": internal}]
    yt, ye = 20 * h, c2[1] + 10
    v = quad(lambda y: math.sqrt(400 - y * y) + 40, 0, yt)[0] + quad(lambda y: c2[0] - math.sqrt(max(0.0, 100 - (y - c2[1]) ** 2)) + 40, yt, ye, epsabs=1e-10)[0]
    return outline(["l0", "a1", "a2", "l1", "l2"], P, C, 6, A, L), v * 6


def ellipse(half=False, rx=30, ry=12, deg=0, **k):
    s = {"id": "s", "type": "sketch", "points": {"c": [0, 0]}, "ellipses": {"e": ["c", rx, ry, deg]}, "constraints": fixed("c")}
    if half:
        s["points"].update(p=[rx, 0], q=[-rx, 0])
        s["lines"], s["ellipse_arcs"] = {"l": ["q", "p"]}, {"u": ["e", "p", "q"]}
        s["constraints"] += fixed("p", "q")
    return [s, {"id": "b", "type": "extrude", "sketch": "s", "outer": ["l", "u"] if half else ["e"], "depth": 10, **k}]


# ------------------------------------------------------------------------------------------------ sheet metal
SHEET = {"t": 1.5, "k": .4, "outline": [[0, 0], [120, 0], [120, 60], [0, 60]], "fixed": [5, 5]}
BEND = {"id": "b1", "line": [[80, 0], [80, 60]], "angle": 90, "r": 2, "dir": "up"}


def sheet(bends=(BEND,), formed=(), vol=None, then=None, tol=1e-5, **k):
    j = {**SHEET, "bends": list(bends), **({"formed": list(formed)} if formed else {}), **k}
    return tree([{"id": "sheet", "type": "fold", **j}, *then], vol, tol) if then is not None else made(j, vol, tol, verb="fold")


def folded(t=1.5, k=.4, r=2, deg=90, w=60, area=7200):
    a = math.radians(deg)
    return t * (area - w * a * (r + k * t)) + w * t * a * (r + t / 2)


def pressed(r, die, d, t=1.5, L=0.0):
    """metal a bead adds: its wall keeps its thickness, measured square to itself. Two radii r (inside the crest) and die (inside the foot), integrated straight across in x, and about the end for the round ends"""
    S = r + die + t
    th = math.acos(1 - d / S)
    xf = S * math.sin(th)
    area = quad(lambda a: t * (r + t / 2) + t * (die + t / 2), 0, th)[0]
    ring = quad(lambda a: quad(lambda q: q * (q * math.sin(a)), r, r + t)[0] + quad(lambda q: q * (xf - q * math.sin(a)), die, die + t)[0], 0, th)[0]
    return 2 * L * (area - xf * t) + 2 * PI * (ring - xf * xf / 2 * t)


def gusset_v(depth, w, t=1.5, r=2, deg=90):
    """inside the corner a wedge w wide up to the ridge; from outside a hollow w - 2t wide up to t behind it. Both wedges measured by polygons with a fine arc"""
    from shapely.geometry import Polygon
    b = math.radians(180 - deg) / 2

    def wedge(R, D):          # the corner at the origin, opening along +x: between the rounded corner and the line x = D
        c, n = R / math.sin(b), 4000
        arc = [(c - R * math.cos(a), R * math.sin(a)) for a in [(PI / 2 - b) * (1 - 2 * i / n) for i in range(n + 1)]]
        return Polygon([(D, D * math.tan(b)), *arc, (D, -D * math.tan(b))]).area
    return w * wedge(r, depth) - (w - 2 * t) * wedge(r + t, depth - t + t / math.sin(b))


BEAD = {"id": "p", "type": "bead", "line": [[20, 30], [55, 30]], "r": 3, "die_r": 1, "depth": 2.5, "dir": "up"}
LOUVRE = {"id": "v", "type": "louvre", "line": [[20, 30], [50, 30]], "side": [35, 40], "r": 3, "die_r": 1, "depth": 4, "dir": "up"}
GUSSET = {"id": "g", "type": "gusset", "bend": "b1", "at": 30, "depth": 8, "width": 9}
HEM = {"id": "h", "line": [[110, 0], [110, 60]], "hem": "closed", "dir": "up"}
HEMMED = 1.5 * (7200 - 60 * PI * .4 * 1.5) + 60 * PI * 1.5 * 1.5 / 2


def C(name, truth, why, run, split="dev", area="feature_tree"):
    return Case(f"kern4/{name}", area, truth, why, run, split)


def unbroken(feats):
    """"pass" only when a file that is broken was called ok"""
    r = run_verb("cad", "feature_tree", VERBS["feature_tree"], {"name": "k4", "features": feats}, _dir(), echo=False)
    if r["status"] != "ok":
        return "fail", str(r.get("failed_checks") or r.get("error"))
    bad = broken(r["outputs"]["step"])
    return ("pass", f"called ok: {bad[:2]}") if bad else ("fail", "a sound solid was delivered")


def ledge(r, digits):
    F = lever(digits, 2.4, r)[0]
    F[3]["d"] = 20.1
    return F + [rest(.5, only="convex", allow_left=True)]


def tried(f, *a, **k):
    """a job from a maker that returns (features, volume)"""
    F, v = f(*a, **k)
    return tree(F, v)


CASES = [
    # ---- the solid that is written
    C("good-wall-touching-a-boss", "good", "a pocket whose corner arcs exactly touch a boss circle, and the boss on that circle; volume by integral", lambda: tried(lever)),
    C("good-ring-on-a-slot-3-digits", "good", "the slot's end lies on the ring's circle to 0.001: one plate with a ring, every face sound", lambda: (lambda q: tree(q[0], q[1], 1e-5))(ring_in_slot(3))),
    C("broken-file-3-digits", "bad", "the lever with its outline written to 3 digits and R2.4 on the floor: whatever comes out, a broken file must not be called ok", lambda: unbroken(lever(3, floor=2.4)[0])),
    C("broken-file-ledge", "bad", "a boss 0.05 proud of the circle the pocket follows, R2.4 on the floor, R0.5 on the outside edges", lambda: unbroken(ledge(5.0, 6))),
    C("good-lever-3-digits", "good", "the lever with its outline written to 3 digits", lambda: (lambda q: tree(q[0], q[1], 1e-5))(lever(3))),
    C("hole-touching-the-edge", "bad", "a dia 20 hole exactly 10 from the plate's edge leaves a wall of no thickness", lambda: tree([box("b", (0, 0, 0), (60, 40, 8)), cyl("h", (10, 20, -1), 20, 10, mode="cut")], "bad")),
    C("two-blocks-on-one-edge", "bad", "two blocks that share an edge and nothing else are no one body", lambda: tree([box("a", (0, 0, 0), (20, 20, 20)), box("b", (20, 20, 0), (20, 20, 20))], "bad")),
    C("good-arm-on-its-ring", "good", "an arm drawn to 3 digits onto the ring's own circle is joined to it", lambda: (lambda q: tree(q[0], q[1], 1e-5))(arm_on_ring(3))),
    # ---- rounds
    C("good-floor-round-beside-a-touching-boss", "good", "R2.5 round that pocket's web, past both touching points", lambda: tree(lever(floor=2.5)[0], rounds=[((30, 10, 5), 2.5), ((30, 40, 5), 2.5), ((10, 25, 5), 2.5), ((50, 25, 5), 2.5), ((30, 10, -5), 2.5)])),
    C("good-half-round-everywhere-on-the-lever", "good", "R0.5 on every edge of the lever", lambda: tree(lever(extra=[rest(.5, allow_left=True)])[0], rounds=[((40, 0, 12), .5), ((30, 10, 12), .5), ((70, 25, 15), .5), ((30, 40, 5), .5), ((10, 25, 12), .5), ((80, 25, 12), .5)], left=0)),
    C("round-as-big-as-the-corner", "bad", "R5.5 round a pocket whose corners are R5: no ball of that size goes in", lambda: apart("tree(K.lever(floor=5.5)[0], 'bad')")),
    C("good-the-kernel-dies", "good", "R5 on a floor whose corners are R5 kills the kernel: the run must live, and say which edges", lambda: apart("lives()")),
    C("good-step-of-0.3", "good", "R0.5 on a block with a 0.3 step: only the step's own edges and the four at its ends can stay sharp", lambda: tree(STEP03 + [rest(.5, allow_left=True)], rounds=[((30, 0, 0), .5), ((30, 40, 0), .5), ((0, 20, 0), .5), ((60, 20, 0), .5), ((0, 0, 10), .5), ((60, 0, 10), .5), ((60, 40, 10), .5), ((0, 20, 20), .5), ((60, 20, 20.3), .5), ((15, 0, 20), .5), ((45, 0, 20.3), .5), ((45, 40, 20.3), .5)], left=4)),
    C("good-r1-all-over", "good", "R1 on every edge, in and out, of a block with a rib, a bored boss and a slot", lambda: tree(NOTCHED + [rest(1, allow_left=True)], rounds=NOTCH_AT, left=0)),
    C("rest-of-no-room", "bad", "R7 on a rib 6 wide, and no leave to skip any edge", lambda: tree(NOTCHED[:2] + [rest(7)], "bad")),
    # ---- what a history can say
    C("good-intersect", "good", "a block cut down to what lies inside a dia 40 drum", lambda: tree([box("b", (-10, -30, 0), (20, 60, 30)), cyl("d", (0, 0, -5), 40, 20, mode="intersect")], 15 * 2 * quad(lambda x: 2 * math.sqrt(400 - x * x), 0, 10)[0])),
    C("intersect-that-misses", "bad", "a drum beside the block shares nothing with it", lambda: tree([box("b", (0, 0, 0), (20, 60, 30)), cyl("d", (60, 0, 0), 40, 20, mode="intersect")], "bad")),
    C("good-ellipse", "good", "a plate 60 x 24 elliptic, 10 thick: pi a b h", lambda: tree(ellipse(), PI * 30 * 12 * 10)),
    C("good-arc-first-clockwise", "good", "the outline is listed from its arc, against the arc's own way", lambda: tree(outline(["r", "l2", "l1", "l0"]), 5 * (800 + 50 * PI))),
    C("outline-with-a-gap", "bad", "the outline leaves out one side", lambda: tree(outline(["r", "l0", "l1"]), "bad")),
    C("good-arc-with-every-point-fixed", "good", "centre, start and end are all given, and agree", lambda: tree(outline(["l0", "l1", "l2", "r"], cons=fixed("a", "b", "c", "d", "m")), 5 * (800 + 50 * PI))),
    C("arc-with-points-that-disagree", "bad", "the centre is 0.5 off the middle, so the two ends are not at one radius", lambda: tree(outline(["l0", "l1", "l2", "r"], {"a": [0, 0], "b": [40, 0], "c": [40, 20], "d": [0, 20], "m": [0, 10.5]}, fixed("a", "b", "c", "d", "m")), "bad")),
    C("good-arcs-that-touch", "good", "R20 running into R10, told only that the circles touch", lambda: tried(ess)),
    C("arcs-that-cannot-touch", "bad", "the same with R21: the circles overlap", lambda: tree(ess(bad=1.0)[0], "bad")),
    # ---- sheet metal
    C("good-fold-carried-on", "good", "a bent sheet with a dia 10 hole drilled afterwards", lambda: sheet(then=[cyl("h", (30, 30, -1), 10, 5, mode="cut")], vol=folded() - PI * 25 * 1.5), area="fold"),
    C("good-bead", "good", "a round-nosed bead 2.5 deep in the flat piece", lambda: sheet(formed=[BEAD], vol=folded() + pressed(3, 1, 2.5, L=35)), area="fold"),
    C("bead-over-the-bend", "bad", "the bead runs into the bent strip", lambda: sheet(formed=[{**BEAD, "line": [[20, 30], [78, 30]]}], vol="bad"), area="fold"),
    C("good-gusset", "good", "a rib pressed across the bend, 9 wide, 8 from the corner to its ridge", lambda: sheet(formed=[GUSSET], vol=folded() + gusset_v(8, 9)), area="fold"),
    C("gusset-off-the-end", "bad", "the rib's middle is 2 from the end of the bend, and it is 9 wide", lambda: sheet(formed=[{**GUSSET, "at": 2}], vol="bad"), area="fold"),
    C("good-closed-hem", "good", "an edge folded flat on itself: a half round of R1.5 and two layers", lambda: sheet(bends=[HEM], vol=HEMMED), area="fold"),
    C("good-louvre", "good", "half a bead, open along its crest", lambda: sheet(formed=[LOUVRE], vol=folded() + pressed(3, 1, 4, L=30) / 2), area="fold"),
    # ---- held out
    C("good-wall-touching-a-boss-small", "good", "the same touch with corner arcs of R3 and a thin web", lambda: tried(lever, r=3.0, web=2.0), "heldout"),
    C("good-ring-on-a-slot-turned", "good", "the ring and slot turned 2 rad and drawn to 4 digits", lambda: (lambda q: tree(q[0], q[1], 1e-5))(ring_in_slot(4, 2.0)), "heldout"),
    C("cone-point-on-a-face", "bad", "a cone standing on its point: the two bodies share one point", lambda: tree([box("b", (-20, -20, 0), (40, 40, 5)), {"id": "c", "type": "revolve", "axis": "z", "at": [0, 0, 5], "profile": [[0, 0], [8, 10], [0, 10]]}], "bad"), "heldout"),
    C("holes-that-touch", "bad", "two dia 10 holes 10 apart: the wall between them has no thickness", lambda: tree([box("b", (-20, -20, 0), (40, 40, 5)), cyl("h1", (-5, 0, -1), 10, 8, mode="cut"), cyl("h2", (5, 0, -1), 10, 8, mode="cut")], "bad"), "heldout"),
    C("broken-file-r7", "bad", "the lever with R7 corner arcs written to 6 digits: whatever comes out, a broken file must not be called ok", lambda: unbroken(lever(6, r=7.0)[0]), "heldout"),
    C("broken-file-ledge-r7", "bad", "the lever with R7 arcs, a boss 0.05 proud of the circle and R0.5 on the outside edges", lambda: unbroken(ledge(7.0, 12)), "heldout"),
    C("good-half-round-on-a-lug-plate", "good", "R0.5 on every edge of a plate with a round lug, a bore and a lower nib beside it", lambda: tree(WEDGE + [rest(.5, allow_left=True)], rounds=WEDGE_AT, left=0), "heldout"),
    C("good-chamfer-all-over", "good", "0.5 chamfers on every outside edge of the block with rib and boss", lambda: tree(NOTCHED[:4] + [rest(.5, kind="chamfer", only="convex", allow_left=True)], left=0), "heldout"),
    C("round-wider-than-the-web", "bad", "R4 both sides of a 6 rib's top, with no leave to skip", lambda: tree(NOTCHED[:2] + [{"id": "f", "type": "fillet", "r": 4, "edges": {"between": ["rib", "body"]}}, rest(4, only="convex")], "bad"), "heldout"),
    C("good-intersect-two-outlines", "good", "a side outline and a plan outline: the part is what both allow", lambda: tree([prism("plan", [[0, 0], [60, 0], [60, 20], [0, 20]], 0, 40), {"id": "side", "type": "prism", "normal": "y", "points": [[0, 0], [60, 0], [0, 40]], "from": -5, "depth": 30, "mode": "intersect"}], 60 * 40 / 2 * 20), "heldout"),
    C("intersect-that-takes-nothing", "bad", "the block lies wholly inside the drum, so the feature does nothing", lambda: tree([box("b", (-5, -5, 0), (10, 10, 10)), cyl("d", (0, 0, -5), 40, 20, mode="intersect")], "bad"), "heldout"),
    C("good-half-ellipse-turned", "good", "the upper half of an ellipse, closed by its long axis", lambda: tree(ellipse(True), PI * 30 * 12 / 2 * 10), "heldout"),
    C("ellipse-end-off-the-curve", "bad", "an ellipse arc is asked to end at a point 3 outside it", lambda: tree([{**ellipse(True)[0], "points": {"c": [0, 0], "p": [33, 0], "q": [-30, 0]}}, ellipse(True)[1]], "bad"), "heldout"),
    C("good-outline-from-the-middle", "good", "the outline begins with a line walked backwards", lambda: tree(outline(["l1", "l0", "r", "l2"]), 5 * (800 + 50 * PI)), "heldout"),
    C("fixed-twice-with-two-sizes", "bad", "a length is given twice with different numbers", lambda: tree(outline(["l0", "l1", "l2", "r"], cons=fixed("a", "b", "c", "d") + [{"type": "vertical", "a": "a", "b": "m"}, {"type": "length", "line": "l0", "d": 41}]), "bad"), "heldout"),
    C("good-hem-carried-on", "good", "the hemmed sheet with a dia 6 hole through both layers", lambda: sheet(bends=[HEM], then=[cyl("h", (107, 30, -2), 4, 8, mode="cut")], vol=HEMMED - PI * 4 * 3), "heldout", "fold"),
    C("good-bead-past-60-degrees-down", "good", "a deeper bead pressed down, beside a bend of 60 degrees", lambda: sheet(bends=[{**BEND, "angle": 60}], formed=[{**BEAD, "dir": "down", "depth": 4.5, "r": 2, "die_r": 2}], vol=folded(deg=60) + pressed(2, 2, 4.5, L=35)), "heldout", "fold"),
    C("bead-too-deep-for-its-radii", "bad", "9 deep with radii that add to 5.5: the wall would have to lean back", lambda: sheet(formed=[{**BEAD, "depth": 9}], vol="bad"), "heldout", "fold"),
    C("louvre-that-does-not-open", "bad", "1 mm raised in a 1.5 sheet: the cut edges never part", lambda: sheet(formed=[{**LOUVRE, "depth": 1}], vol="bad"), "heldout", "fold"),
    C("good-gusset-at-120", "good", "the rib in a corner bent 60 degrees", lambda: sheet(bends=[{**BEND, "angle": 60}], formed=[{**GUSSET, "depth": 6}], vol=folded(deg=60) + gusset_v(6, 9, deg=60)), "heldout", "fold"),
    C("gusset-with-no-hollow", "bad", "2.5 wide in 1.5 sheet: no punch makes that", lambda: sheet(formed=[{**GUSSET, "width": 2.5}], vol="bad"), "heldout", "fold"),
    C("hem-onto-a-bend", "bad", "the hem's flap is longer than the flat it lies on and would reach into the bend", lambda: sheet(bends=[BEND, {**HEM, "line": [[98, 0], [98, 60]]}], vol="bad"), "heldout", "fold"),
]


def lives():
    """R5 on the floor of a pocket with R5 corners: done or refused are both right, a dead process is not; a refusal must name the edges"""
    v, d = tree(lever(floor=5.0)[0])
    return ("pass", d) if v == "pass" or "[" in d and v in ("fail", "refused") else ("fail", "refused without saying where: " + d)
