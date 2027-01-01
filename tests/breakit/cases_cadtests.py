"""What CADTestBench and CADGenBench asked of `feature_tree` and could not get, and parts about 1 mm across, the size of every CADTestBench part.

Good cases are parts PHLASMA must make: the job states the volume worked out by hand below (closed form in the comment of each case), measured on the written STEP. Bad cases are jobs that describe
no such part (an arc that turns the wrong way, an edge that is gone, a draft that closes the outline, a loft that twists) or finished parts that miss a stated dimension by far more than 1 %,
but by less than part_check's default tolerances in mm.
Corrected after the freeze: five good jobs (tiny-hole, oblique-hole, revolve-arc, chamfer-hole-rim, tiny-row) did not state their own hole, which part_check rightly refuses. They were refused before
that point at the freeze (no such feature, or the rounding), so their frozen verdicts are the same either way."""
import math

import build123d as bd

from tests.breakit.cases_cadgen import _cyl, call, stated
from tests.breakit.harness import Case

D, H = "dev", "heldout"
PI = math.pi
BY = "closed form, by construction"


def sk(id, pts, lines=None, arcs=None, circles=None, plane="XY", **k):
    """a sketch whose points are all fixed; lines "ab" join points a and b"""
    circles = circles or {}
    return {"id": id, "type": "sketch", "plane": plane, "points": {n: list(p) for n, p in pts.items()}, **({"lines": {n: list(n) for n in lines}} if lines else {}), **({"arcs": arcs} if arcs else {}),
            **({"circles": circles} if circles else {}),
            # an arc's end is on the circle through its start by a built-in equation, so one coordinate of it must stay free: fixing both would repeat that equation
            "constraints": [{"type": "fix", "p": n} for n in pts if n not in [a[2] for a in (arcs or {}).values()]] + [{"type": "radius", "circle": c, "r": v[1]} for c, v in circles.items()]
            + k.pop("more", []), **k}


def rect(id, x0, y0, x1, y1, **k):
    return sk(id, {"a": (x0, y0), "b": (x1, y0), "c": (x1, y1), "d": (x0, y1)}, ["ab", "bc", "cd", "da"], **k)


OUT = ["ab", "bc", "cd", "da"]
BOX = [rect("s", 0, 0, 40, 30), {"id": "base", "type": "extrude", "sketch": "s", "outer": OUT, "depth": 10}]


def tree(features, volume, size=None, extra=()):
    req = [{"id": "volume", "type": "volume", "value_mm3": volume, "tol_pct": 0.01}] + ([{"id": "size", "type": "bbox", "size_mm": size, "tol_mm": 1e-3 * max(size)}] if size else []) + list(extra)
    return lambda: call("feature_tree", {"name": "p", "features": features, "requirements": req})


def obround(swap=False):
    """40 between centres, R10, 8 thick. swap: each arc's ends are given the wrong way round, so it turns into the plate"""
    p = {"a": (0, -10), "b": (40, -10), "c": (40, 10), "d": (0, 10), "m": (0, 0), "n": (40, 0)}
    arcs = {"r": ["n", "b", "c"], "l": ["m", "d", "a"]} if not swap else {"r": ["n", "c", "b"], "l": ["m", "a", "d"]}
    ends = [v[2] for v in arcs.values()]
    return [sk("s", p, ["ab", "cd"], arcs, more=[{"type": "vertical", "a": e, "b": {"a": "m", "b": "n", "c": "n", "d": "m"}[e]} for e in ends]),
            {"id": "base", "type": "extrude", "sketch": "s", "outer": ["ab", "r", "cd", "l"], "depth": 8}]


def tilted(x=(1, 0, 0)):
    """a 10 mm cube standing on a plane turned 30 degrees about X"""
    a = math.radians(30)
    return [rect("s", 0, 0, 10, 10, plane={"origin": [0, 0, 0], "normal": [0, -math.sin(a), math.cos(a)], "x": list(x)}), {"id": "base", "type": "extrude", "sketch": "s", "outer": OUT, "depth": 10}]


def frustum(a, b, h, deg):
    """a x b at the sketch, every side leaning in by deg: integral of (a - 2 z t)(b - 2 z t)"""
    t = math.tan(math.radians(deg))
    return a * b * h - (a + b) * t * h * h + 4 / 3 * t * t * h ** 3


def tiny(hole=.125, at=(.2, 0), t=.004, L=.75, boss=None):
    """a plate .75 x .2 x .004 with a hole .125, made outside PHLASMA"""
    s = bd.Pos(0, 0, t / 2) * bd.Box(L, .2, t) - _cyl(hole / 2, -1, 1, *at)
    return s + _cyl(.04, 0, boss, -.25, 0) if boss else s


TINY = [{"id": "size", "type": "bbox", "size_mm": [.75, .2, .004]}, {"id": "hole", "type": "holes", "d_mm": .125, "at": [[.2, 0, 0]], "through": True}]
T30 = math.radians(30)


def loft(p2, size=(20, 10)):
    """a 20 x 20 square at z = 0 to a 10 x 10 square 30 above it, its corners listed as p2"""
    q = size[1] / 2
    c = {"a": (-q, -q), "b": (q, -q), "c": (q, q), "d": (-q, q)}
    return [rect("s", -10, -10, 10, 10), sk("t", {n: c[m] for n, m in zip("abcd", p2)}, OUT, offset=30),
            {"id": "base", "type": "loft", "sections": [{"sketch": "s", "outer": OUT}, {"sketch": "t", "outer": OUT}]}]


def halfround(r=3.0, x=10.0):
    """a half disc of radius r whose flat side is at x from the axis line pq, spun right round"""
    return [sk("s", {"p": (0, -5), "q": (0, 5), "a": (x, -r), "b": (x, r), "m": (x, 0)}, ["pq", "ba"], {"w": ["m", "a", "b"]}, plane="XZ", more=[{"type": "vertical", "a": "b", "b": "m"}]),
            {"id": "base", "type": "revolve", "sketch": "s", "outer": ["w", "ba"], "axis": "pq"}]


HOLED = BOX + [sk("h", {"m": (20, 15)}, circles={"c": ["m", 4]}, offset=10), {"id": "bore", "type": "hole", "sketch": "h", "circle": "c", "through": True, "symmetric": True}]
STRIP = [rect("s", 0, 0, .8, .1), {"id": "base", "type": "extrude", "sketch": "s", "outer": OUT, "depth": .01}, sk("h", {"m": (.1, .05)}, circles={"c": ["m", .01]}),
         {"id": "one", "type": "hole", "sketch": "h", "circle": "c", "through": True}, {"id": "row", "type": "pattern_linear", "of": "one", "count": 4, "step": [.2, 0, 0]}]

CASES = [
    # ------------------------------------------------------------------ dev
    Case("cadtests/arc-outline-good", "feature_tree", "good", "an obround plate drawn with two true arcs: (40 x 20 + pi 10^2) x 8", tree(obround(), (800 + PI * 100) * 8, [60, 20, 8]), D, BY),
    Case("cadtests/arc-wrong-way", "feature_tree", "bad", "the same plate with both arcs turned into it: an area of 40 x 20 - pi 10^2, not the plate asked for", tree(obround(True), (800 + PI * 100) * 8), D, BY),
    Case("cadtests/fillet-one-edge-good", "feature_tree", "good", "R3 on one named top edge of a 40 x 30 x 10 block: 12000 - (1 - pi/4) 3^2 x 40",
         tree(BOX + [{"id": "r", "type": "fillet", "edges": [{"of": "base", "cap": "end", "lines": ["ab"]}], "r": 3}], 12000 - (1 - PI / 4) * 9 * 40, [40, 30, 10]), D, BY),
    Case("cadtests/fillet-edge-gone", "feature_tree", "bad", "the named edge was cut off by a step before the fillet: there is nothing there to round",
         tree(BOX + [rect("n", -1, -1, 41, 5, offset=5), {"id": "step", "type": "extrude", "sketch": "n", "outer": OUT, "depth": 6, "mode": "cut"},
                     {"id": "r", "type": "fillet", "edges": [{"of": "base", "cap": "end", "lines": ["ab"]}], "r": 2}], 12000 - 40 * 5 * 5), D, BY),
    Case("cadtests/fillet-too-big", "feature_tree", "bad", "R12 on the edge of a 10 thick block cannot exist",
         tree(BOX + [{"id": "r", "type": "fillet", "edges": [{"of": "base", "cap": "end", "lines": ["ab"]}], "r": 12}], 12000 - (1 - PI / 4) * 144 * 40), D, BY),
    Case("cadtests/tilted-sketch-good", "feature_tree", "good", "a 10 mm cube on a plane tilted 30 degrees about X: 1000 mm3, 10 (sin 30 + cos 30) = 13.66 in y and z",
         tree(tilted(), 1000, [10, 10 * (math.sin(T30) + math.cos(T30)), 10 * (math.sin(T30) + math.cos(T30))]), D, BY),
    Case("cadtests/tilted-x-not-in-plane", "feature_tree", "bad", "the sketch's x direction is 30 degrees out of its own plane, so the plane is not defined", tree(tilted((0, 1, 0)), 1000), D, BY),
    Case("cadtests/draft-good", "feature_tree", "good", "a 40 x 30 x 10 block with 5 degree sides: integral of (40 - 2zt)(30 - 2zt)",
         tree([BOX[0], {**BOX[1], "draft_deg": 5}], frustum(40, 30, 10, 5), [40, 30, 10]), D, BY),
    Case("cadtests/draft-closes", "feature_tree", "bad", "60 degree sides on a 30 wide block 10 high meet at 8.66 mm: there is no such block", tree([BOX[0], {**BOX[1], "draft_deg": 60}], frustum(40, 30, 10, 60)), D, BY),
    Case("cadtests/tiny-hole-good", "feature_tree", "good", "a dia .05 hole in a .8 x .2 x .004 plate removes 7.9e-6 mm3: small, not nothing",
         tree([rect("s", 0, 0, .8, .2), {"id": "base", "type": "extrude", "sketch": "s", "outer": OUT, "depth": .004}, sk("h", {"m": (.4, .1)}, circles={"c": ["m", .025]}),
               {"id": "bore", "type": "hole", "sketch": "h", "circle": "c", "through": True}], (.16 - PI * .025 ** 2) * .004, extra=[{"type": "holes", "d_mm": .05, "count": 1, "through": True}]), D, BY),
    Case("cadtests/tiny-right-good", "part_check", "good", "a .75 x .2 x .004 plate with its dia .125 hole, exactly as stated, no tolerance given", lambda: stated(tiny(), TINY + [{"type": "volume", "value_mm3": (.15 - PI * .0625 ** 2) * .004}]), D, BY),
    Case("cadtests/tiny-hole-12pct", "part_check", "bad", "the hole is .140, stated .125 (12 % over), no tolerance given", lambda: stated(tiny(hole=.14), TINY + [{"type": "volume", "value_mm3": (.15 - PI * .07 ** 2) * .004}]), D, BY),
    Case("cadtests/tiny-10x-thick", "part_check", "bad", "the plate is .04 thick, stated .004", lambda: stated(tiny(t=.04), TINY + [{"type": "volume", "value_mm3": (.15 - PI * .0625 ** 2) * .04}]), D, BY),
    # found when PHLASMA refused its own part for 00520638 (second sample): an outline listed clockwise was extruded the other way
    Case("cadtests/clockwise-outline-good", "feature_tree", "good", "a block whose corners are listed clockwise still stands on its sketch: z from 0 to 10",
         tree([{**BOX[0], "lines": {"da": ["a", "d"], "cd": ["d", "c"], "bc": ["c", "b"], "ab": ["b", "a"]}}, {**BOX[1], "outer": ["da", "cd", "bc", "ab"]}], 12000, [40, 30, 10],
              [{"id": "stands on the sketch", "type": "bbox", "min_mm": [0, 0, 0], "max_mm": [40, 30, 10]}]), D, BY),
    # ------------------------------------------------------------------ held out
    Case("cadtests/clockwise-pocket-good", "feature_tree", "good", "a 20 x 10 pocket from z = 4 up to the top at 10, its outline listed clockwise, takes 1200 mm3 and leaves a 4 mm floor",
         tree(BOX + [{**rect("p", 10, 10, 30, 20, offset=4), "lines": {"da": ["a", "d"], "cd": ["d", "c"], "bc": ["c", "b"], "ab": ["b", "a"]}},
                     {"id": "pocket", "type": "extrude", "sketch": "p", "outer": ["da", "cd", "bc", "ab"], "depth": 10, "mode": "cut"}], 12000 - 1200, [40, 30, 10],
              [{"id": "floor", "type": "plane", "normal": "+z", "offset_mm": 4}]), H, BY),
    Case("cadtests/oblique-hole-good", "feature_tree", "good", "a dia 6 hole at 30 degrees through a 10 thick block: pi 3^2 x 10 / cos 30 removed",
         tree(BOX + [sk("h", {"m": (0, 0)}, circles={"c": ["m", 3]}, plane={"origin": [20, 15, 5], "normal": [math.sin(T30), 0, math.cos(T30)], "x": [0, 1, 0]}),
                     {"id": "bore", "type": "hole", "sketch": "h", "circle": "c", "through": True, "symmetric": True}], 12000 - PI * 9 * 10 / math.cos(T30), [40, 30, 10], [{"type": "holes", "d_mm": 6, "count": 1}]), H, BY),
    Case("cadtests/loft-good", "feature_tree", "good", "a 20 square to a 10 square over 30: 30/3 (400 + 100 + 200) = 7000", tree(loft("abcd"), 7000, [20, 20, 30]), H, BY),
    Case("cadtests/loft-twisted", "feature_tree", "bad", "the upper square is listed from the opposite corner, so every side crosses over: not the 7000 mm3 frustum", tree(loft("cdab"), 7000), H, BY),
    Case("cadtests/revolve-arc-good", "feature_tree", "good", "a half disc R3 at 10 from the axis, spun round: 2 pi (10 + 4 x 3 / (3 pi)) x pi 3^2 / 2 (Pappus)",
         tree(halfround(), 2 * PI * (10 + 4 / PI) * PI * 4.5, [26, 26, 6], [{"type": "holes", "d_mm": 20, "count": 1}]), H, BY),
    Case("cadtests/revolve-crosses-axis", "feature_tree", "bad", "the same half disc 1 mm on the other side of the axis: the solid runs through itself", tree(halfround(x=-1.0), 2 * PI * (-1 + 4 / PI) * PI * 4.5), H, BY),
    Case("cadtests/chamfer-hole-rim-good", "feature_tree", "good", "a 1 x 45 chamfer on the top rim of a dia 8 hole takes another pi 1^2 (4 + 1/3)",
         tree(HOLED + [{"id": "k", "type": "chamfer", "edges": [{"of": "base", "cap": "end", "hole": "bore", "circles": ["c"]}], "d": 1}], 12000 - PI * 160 - PI * (4 + 1 / 3), [40, 30, 10], [{"type": "holes", "d_mm": 8, "count": 1}]), H, BY),
    Case("cadtests/chamfer-no-such-line", "feature_tree", "bad", "the chamfer names a line the sketch does not have", tree(BOX + [{"id": "k", "type": "chamfer", "edges": [{"of": "base", "cap": "end", "lines": ["xy"]}], "d": 1}], 12000 - .5 * 40), H, BY),
    Case("cadtests/arc-crosses-outline", "feature_tree", "bad", "a 20 x 4 strip whose top is an arc that dips 10 below it, through the bottom edge: the outline crosses itself",
         tree([sk("s", {"a": (0, 0), "b": (20, 0), "c": (20, 4), "d": (0, 4), "m": (10, 4)}, ["ab", "bc", "da"], {"w": ["m", "d", "c"]}, more=[{"type": "horizontal", "a": "c", "b": "m"}]),
               {"id": "base", "type": "extrude", "sketch": "s", "outer": ["ab", "bc", "w", "da"], "depth": 5}], (80 - PI * 50) * 5), H, BY),
    Case("cadtests/draft-pocket-good", "feature_tree", "good", "a 20 x 10 pocket, 6 deep, 3 degree sides",
         tree(BOX + [rect("p", 10, 10, 30, 20, plane={"origin": [0, 30, 10], "normal": [0, 0, -1], "x": [1, 0, 0]}), {"id": "pocket", "type": "extrude", "sketch": "p", "outer": OUT, "depth": 6, "mode": "cut", "draft_deg": 3}],
              12000 - frustum(20, 10, 6, 3), [40, 30, 10]), H, BY),
    Case("cadtests/tiny-row-good", "feature_tree", "good", "four dia .02 holes in a row on a .8 x .1 x .01 strip", tree(STRIP, (.08 - 4 * PI * 1e-4) * .01, [.8, .1, .01], [{"type": "holes", "d_mm": .02, "count": 4, "through": True}]), H, BY),
    Case("cadtests/tiny-hole-off", "part_check", "bad", "the hole is .04 from where it is stated on a plate .75 long, no tolerance given", lambda: stated(tiny(at=(.24, 0)), TINY + [{"type": "volume", "value_mm3": (.15 - PI * .0625 ** 2) * .004}]), H, BY),
    Case("cadtests/tiny-boss-half", "part_check", "bad", "a post .03 tall, stated .06, no tolerance given and no volume or size stated to catch it", lambda: stated(tiny(boss=.034), [
        {"id": "size", "type": "bbox", "size_mm": [.75, .2, .034]}, TINY[1], {"id": "post", "type": "bosses", "d_mm": .08, "length_mm": .06}, {"type": "volume", "value_mm3": (.15 - PI * .0625 ** 2) * .004 + PI * .0016 * .03}]), H, BY),
]
