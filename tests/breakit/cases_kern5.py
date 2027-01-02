"""Small rounds builders had to leave off, because the kernel refuses them: an edge that runs out where its two walls become one (a web's round tip flush with a bore, a pocket corner touching a boss),
an edge that meets a boss at a few degrees, a rim that ends at a step, an upright corner between a sloped rib and a boss. And requests no ball can carry out, which must still be refused.

Every shape is made up for this file. Truth: a round of radius r in a corner of angle q leaves the old edge r (1 / sin(q / 2) - 1) outside the skin and, in the plane square to the edge, a point
of the ball's own circle on the skin; volume by Pappus where the edge is straight or round; the STEP file is looked at without PHLASMA (cases_kern4.broken). Shapes and truths here were written before the fix."""
import json
import math

import build123d as bd

from phlasma.cad.verbs import VERBS
from phlasma.core.jobs import run_verb
from tests.breakit.cases_cadgen import _dir
from tests.breakit.cases_kern4 import box, broken, cyl, prism, rest
from tests.breakit.harness import Case

PI = math.pi


def built(feats, at=(), less=None, tol=.02, left=0):
    """at: [(point on the old edge, r, angle of the corner in degrees, or minus the distance itself)]; less: (volume before, volume the rounds take away (+) or add (-)), to tol of that change; left: edges that may stay sharp, or "some" when
    the right answer is to name at least one"""
    r = run_verb("cad", "feature_tree", VERBS["feature_tree"], {"name": "k5", "features": feats}, _dir(), echo=False)
    if r["status"] == "error":
        raise RuntimeError(r["error"])
    if r["status"] != "ok":
        h = r["checks"].get("history", {}).get("error") if r.get("checks") else ""
        return {"check_failed": "fail", "bad_job": "refused"}[r["status"]], str(r.get("failed_checks") or r.get("error")) + str(h)
    step = r["outputs"]["step"]
    bad = broken(step)
    if bad:
        return "fail", f"called ok, but the file is broken: {bad[:3]}"
    rows = [q for x in json.load(open(r["outputs"]["history"]))["history"] for q in x.get("left", [])]
    if left == "some":
        return ("fail", "left edges are named") if rows else ("pass", "nothing is said to be left")
    if len(rows) > left:
        return "fail", f"{len(rows)} edges left sharp: {[q['at'] for q in rows[:4]]}"
    s = bd.import_step(step)
    skin = bd.Compound(list(s.faces()))
    for p, q, deg in at:
        want, got = -deg if deg < 0 else q * (1 / math.sin(math.radians(deg) / 2) - 1), skin.distance_to(bd.Vertex(*p))
        if abs(got - want) > .03 * want + 1e-6:
            return "fail", f"called ok, but the old edge at {p} is {got:.4f} from the skin and not {want:.4f}"
    if less and abs(less[0] - s.volume - less[1]) > tol * abs(less[1]):
        return "fail", f"called ok, but the rounds took {less[0] - s.volume:.3f} mm3 and not {less[1]:.3f}"
    return "pass", ""


def arc(c, r, a0, a1):
    """{"via", "to"} from angle a0 to a1 (degrees)"""
    p = lambda a: [c[0] + r * math.cos(math.radians(a)), c[1] + r * math.sin(math.radians(a))]
    return {"via": p((a0 + a1) / 2), "to": p(a1)}


SQ = 1 - PI / 4          # what a round of 1 takes off a square edge, per mm
OFF = (.5 - PI / 4 * (1 - 4 / (3 * PI))) / SQ          # and how far inside each of the two walls the middle of that sliver lies


def bar(w, top=10.0, tall=16.0, d=30.0, L=60.0):
    """a bar w wide and `top` high that runs into a boss of diameter d, `tall` high"""
    return [prism("bar", [[0, -w / 2], [L, -w / 2], [L, w / 2], [0, w / 2]], 0, top), cyl("boss", (0, 0, 0), d, tall)]


def link(h=10.0, tall=16.0, A=60.0, Ra=12.0, Rb=8.0, Rw=100.0):
    """two bosses joined by a lower link whose hollow sides of radius Rw touch both"""
    a, b = Ra + Rw, Rb + Rw          # centre of the hollow side: a from one boss, b from the other
    x = (a * a - b * b + A * A) / (2 * A)
    y = math.sqrt(a * a - x * x)
    ta, tb = (x * Ra / a, y * Ra / a), (A + (x - A) * Rb / b, y * Rb / b)
    mid = (x, y - Rw)
    f = lambda p, s=1: [p[0], s * p[1]]
    return [prism("web", [[0, 0], f(ta), {"via": f(mid), "to": f(tb)}, [A, 0], f(tb, -1), {"via": f(mid, -1), "to": f(ta, -1)}], 0, h), cyl("ba", (0, 0, 0), 2 * Ra, tall), cyl("bb", (A, 0, 0), 2 * Rb, tall)], mid


def star(n=6, R=20.0, tip=3.0, out=45.0, deep=6.0, floor=None, half=None):
    """a disc with n pockets that open into its bore of radius R: the webs between them end in round tips that touch the bore's own circle"""
    half = half or 90.0 / n          # the pocket's walls are parallel to the middle of the web beside it, `tip` from it
    w = math.radians(180.0 / n)          # from the pocket's middle to the web's
    c = ((R + tip) * math.cos(w), (R + tip) * math.sin(w))          # the tip's centre
    u, v = (math.cos(w), math.sin(w)), (math.sin(w), -math.cos(w))          # along the web, and from it into the pocket
    ro = lambda t: (c[0] + tip * v[0] + t * u[0], c[1] + tip * v[1] + t * u[1])
    lo, hi = 0.0, out
    for _ in range(80):          # the wall is cut off by the outer wall at radius `out`
        m = (lo + hi) / 2
        lo, hi = (m, hi) if math.hypot(*ro(m)) < out else (lo, m)
    far, near, touch = ro(lo), ro(0), (R * u[0], R * u[1])
    k = tip * math.sqrt(.5)
    via = (c[0] + k * (v[0] - u[0]), c[1] + k * (v[1] - u[1]))
    mirror = lambda p: [p[0], -p[1]]
    pts = [list(mirror(touch)), {"via": mirror(via), "to": mirror(near)}, mirror(far), {"via": [out, 0], "to": list(far)}, list(near), {"via": list(via), "to": list(touch)}, {"via": [R, 0], "to": mirror(touch)}]
    F = [cyl("disc", (0, 0, 0), 110, 14), cyl("bo", (0, 0, -1), 2 * R, 16, mode="cut"), prism("pk", pts, 14 - deep, deep + 1, mode="cut")]
    F.append({"id": "pks", "type": "pattern_circular", "of": "pk", "axis": "z", "at": [0, 0, 0], "count": n})
    if floor:
        F.append({"id": "ff", "type": "fillet_rest", "r": floor, "only": "concave"})
    return F


def stepped(low=8.0, high=10.0, r=5.0, x=40.0):
    """a plate with a pocket right through, and the plate lower on one side of a line that runs through the point where the pocket's corner arc begins"""
    return [box("plate", (0, 0, 0), (80, 50, high)), prism("pk", [[20, 15, r], [60, 15, r], [60, 35, r], [20, 35, r]], -1, 20, mode="cut"), box("low", (x, -1, low), (60, 60, 5), mode="cut")]


def ribbed(slope=8.0, w=6.0, D=40.0):
    """a boss on a plate and a rib w wide against it whose top falls by `slope` towards its outer end"""
    return [box("plate", (-40, -30, 0), (100, 60, 8)), cyl("boss", (0, 0, 8), D, 30), {"id": "rib", "type": "prism", "normal": "y", "points": [[5, 8], [50, 8], [50, 26 - slope], [5, 26]], "from": -w / 2, "depth": w}]


def two(a, b, k="between"):
    return {k: [a, b]}


def round_on(a, b, r, i="f"):
    return {"id": i, "type": "fillet", "r": r, "edges": two(a, b)}


def notch(base, z=10.0, w=12.0, x=20.0):
    """a groove w wide and open at the +x end, its floor at z: the floor's rim there is an outside edge between two inside ones"""
    return [base, box("g", (x, -w / 2, z), (100, w, 50), mode="cut")]


def named(points, r, i="f"):
    return {"id": i, "type": "fillet", "r": r, "edges": [{"at": list(p)} for p in points]}


BLOCK = notch(box("b", (-10, -20, 0), (60, 40, 20)))
DRUM = notch(cyl("b", (0, 0, 0), 90, 24), 9.0, 20.0, 10.0)
LINK, MID = link()
LINK2, MID2 = link(8, 20, 70, 15, 15, 90)
EDGE = {"only": "convex", "allow_left": True}


def beside_drum(w, R, r):
    """(as a length, not an angle) how far a ball of r that touches the wall y = w and the drum R from outside stays off their corner"""
    return -(math.hypot(math.sqrt((R + r) ** 2 - (w + r) ** 2) - math.sqrt(R * R - w * w), r) - r)


def under_boss(R=15.0, r=.5, n=2000):
    """what the round of a top edge that touches a taller boss R does not take: near the point of touch the boss stands within r of the edge, and the round stops against it. The sliver is r - sqrt(r^2 - u^2) high at u
    from the line of touch; the boss covers u up to sqrt(R^2 - x^2) - (R - r). (Added after the freeze: the first truth left this 0.177 mm3 out and was 1.2 % too high.)"""
    X = math.sqrt(R * R - (R - r) ** 2)
    F = lambda u: r * u - (u * math.sqrt(r * r - u * u) + r * r * math.asin(u / r)) / 2
    return sum(F(min(r, math.sqrt(R * R - ((i + .5) * X / n) ** 2) - (R - r))) for i in range(n)) * X / n


def C(name, truth, why, run, split="dev"):
    return Case(f"kern5/{name}", "fillet_rest", truth, why, run, split)


CASES = [
    C("good-bar-as-wide-as-its-boss", "good", "R0.5 on every outside edge of a bar whose sides touch the boss it runs into", lambda: built(bar(30) + [rest(.5, **EDGE)], [((30, 15, 10), .5, 90), ((30, -15, 10), .5, 90), ((5, 15, 10), .5, 90), ((60, 0, 10), .5, 90), ((-15, 0, 16), .5, 90), ((30, 15, 0), .5, 90)])),
    C("good-bar-at-10-degrees-to-its-boss", "good", "the same, 0.23 narrower on each side: the edges meet the boss at 10 degrees", lambda: built(bar(30 * math.cos(math.radians(10))) + [rest(.5, **EDGE)], [((30, 15 * math.cos(math.radians(10)), 10), .5, 90), ((6, -15 * math.cos(math.radians(10)), 10), .5, 90), ((60, 0, 10), .5, 90)])),
    C("good-link-between-two-bosses", "good", "R0.5 on a low link whose hollow sides touch both bosses", lambda: built(LINK + [rest(.5, **EDGE)], [((*MID, 10), .5, 90), ((MID[0], -MID[1], 10), .5, 90), ((-12, 0, 16), .5, 90), ((68, 0, 16), .5, 90)])),
    C("good-webs-flush-with-a-bore", "good", "R1 on the floors of six pockets, then R1 on the outside edges: each pocket's rim at the bore fades out where the web's tip touches the bore", lambda: built(star(floor=1.0) + [rest(1.0, **EDGE)], [((20, 0, 8), 1, 90), ((-20, 0, 8), 1, 90), ((20, 0, 0), 1, 90)])),
    C("good-webs-flush-with-a-bore-no-floor-round", "good", "the same with sharp pocket floors", lambda: built(star() + [rest(.5, **EDGE)], [((20, 0, 8), .5, 90), ((0, 20, 0), .5, 90)])),
    C("good-rim-that-ends-at-a-step", "good", "R0.5 on all outside edges of a plate 10 high on one side and 8 on the other, the step beginning where the pocket's corner arc begins", lambda: built(stepped(x=55.0) + [rest(.5, **EDGE)], [((60, 25, 8), .5, 90), ((40, 15, 10), .5, 90), ((20, 25, 10), .5, 90), ((80, 25, 8), .5, 90), ((55, 5, 10), .5, 90)])),
    C("good-upright-corner-rib-and-boss", "good", "R1 on every inside edge of a sloped rib against a boss on a plate", lambda: built(ribbed() + [rest(1.0, only="concave", allow_left=True)], [((30, 3, 8), 1, 90), ((math.sqrt(391), 3, 16), 1, beside_drum(3, 20, 1)), ((math.sqrt(391), -3, 16), 1, beside_drum(3, 20, 1)), ((0, 20, 8), 1, 90)])),
    C("good-straight-edge-volume", "good", "R0.5 on the two top edges of the bar that touches its boss, alone: Pappus over their length, and round the foot of the boss, which the two lower ones run into", lambda: built(bar(30) + [{"id": "f", "type": "fillet", "r": .5, "edges": {"parallel": "x"}}], [((30, 15, 10), .5, 90), ((30, 15, 0), .5, 90)], (30 * 60 * 10 + PI * 225 * 16 - PI * 225 * 10 / 2, SQ * .25 * (240 + PI * (15 - .5 * OFF)) - 2 * under_boss()), .01)),
    C("good-floor-rim-between-two-walls", "good", "R1 on the rim of a groove's floor and along the foot of both its walls, the edges named by a point each; the upright edges stay sharp, so nothing may be left gaping beside the walls", lambda: built(BLOCK + [named([(50, 0, 10), (35, 6, 10), (35, -6, 10)], 1.0)], [((50, 0, 10), 1, 90), ((35, 6, 10), 1, 90), ((50, 6, 15), 1e-9, 90)], (60 * 40 * 20 - 30 * 12 * 10, SQ * (12 - 2 * 30)), .02)),
    C("point-on-no-edge", "bad", "an edge is named by a point that lies on none", lambda: built(BLOCK + [named([(50, 0, 10.5)], 1.0)])),
    C("ball-bigger-than-the-corner", "bad", "R4 on the floor of a pocket with corners of R3, and no leave to skip", lambda: built([box("b", (0, 0, 0), (60, 40, 20)), prism("pk", [[10, 10, 3], [50, 10, 3], [50, 30, 3], [10, 30, 3]], 8, 20, mode="cut"), round_on("pk", "b", 4.0), rest(4, only="concave")])),
    C("rounds-wider-than-the-bar", "bad", "R2.5 on both top edges of a bar 4 wide: together they need 5", lambda: built(bar(4) + [rest(2.5, only="convex")])),
    C("left-rounds-are-named", "bad", "the same with leave to skip: what is left has to be named", lambda: built(bar(4) + [rest(2.5, only="convex", allow_left=True)], left="some")),
    C("round-higher-than-the-step", "bad", "R3 on the outside edges of a plate with a step 2 high, and no leave to skip", lambda: built(stepped() + [rest(3.0, only="convex")])),
    # ---- held out
    C("good-two-equal-bosses", "good", "another link: R15 bosses, R90 sides, thinner", lambda: built(LINK2 + [rest(.8, **EDGE)], [((*MID2, 8), .8, 90), ((MID2[0], -MID2[1], 0), .8, 90), ((-15, 0, 20), .8, 90)]), "heldout"),
    C("good-eight-webs-deep", "good", "eight pockets 9 deep, tips of R2, R0.8 on floors and R0.8 on the rims", lambda: built(star(8, 30, 2, 50, 9, .8) + [rest(.8, **EDGE)], [((30, 0, 5), .8, 90), ((0, 30, 5), .8, 90)]), "heldout"),
    C("good-bar-through-a-dome", "good", "a bar running into a ball: its edges meet a round wall that leans", lambda: built([prism("bar", [[0, -6], [50, -6], [50, 6], [0, 6]], -6, 12), {"id": "ball", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[0, -16], {"via": [16, 0], "to": [0, 16]}]}, rest(1.0, **EDGE)], [((35, 6, 6), 1, 90), ((35, -6, -6), 1, 90), ((50, 0, 6), 1, 90)]), "heldout"),
    C("good-foot-round-of-a-tangent-rib", "good", "inside edges: a rib as wide as the boss it touches, standing on a plate", lambda: built([box("p", (-40, -40, -6), (120, 80, 6))] + bar(30) + [rest(1.5, only="concave", allow_left=True)], [((30, 15, 0), 1.5, 90), ((-15, 0, 0), 1.5, 90), ((60, 0, 0), 1.5, 90), ((15, 0, 10), 1.5, 90)]), "heldout"),
    C("good-step-across-a-straight-rim", "good", "the step crosses the pocket's straight wall", lambda: built(stepped(7, 10, 4, 40) + [rest(.6, **EDGE)], [((60, 25, 7), .6, 90), ((30, 15, 10), .6, 90), ((50, 35, 7), .6, 90)]), "heldout"),
    C("good-steep-rib", "good", "R1.5 on the inside edges of a steeper, wider rib on a larger boss", lambda: built(ribbed(14, 10, 50) + [rest(1.5, only="concave", allow_left=True)], [((40, 5, 8), 1.5, 90), ((math.sqrt(600), 5, 15), 1.5, beside_drum(5, 25, 1.5))]), "heldout"),
    C("good-floor-rim-on-a-drum", "good", "the same groove in a drum: the rim is an arc", lambda: built(DRUM + [named([(45, 0, 9), (30, 10, 9), (30, -10, 9)], .8)], [((45, 0, 9), .8, 90), ((30, 10, 9), .8, 90), ((30, -10, 9), .8, 90)]), "heldout"),
    C("ball-bigger-than-a-notch", "bad", "R3 in a groove 4 wide, no leave to skip", lambda: built([box("b", (0, 0, 0), (40, 30, 15)), box("g", (-1, 13, 9), (50, 4, 10), mode="cut"), rest(3.0, only="concave")]), "heldout"),
    C("left-in-a-notch-is-named", "bad", "the same with leave to skip: what is left has to be named", lambda: built([box("b", (0, 0, 0), (40, 30, 15)), box("g", (-1, 13, 9), (50, 4, 10), mode="cut"), rest(3.0, only="concave", allow_left=True)], left="some"), "heldout"),
]
