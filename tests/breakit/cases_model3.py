"""Operations real drawings need and `feature_tree` could not say: shell, smooth loft, sweep, draft on any outline and on named faces, "every edge not called out", groups repeated or mirrored,
and a closed STL for a block with every edge rounded.

Truth is a closed form written here: Steiner's formula for a rounded block, Pappus for what turns, prisms and frusta for the rest, the integrals of the smoothstep s = 3v^2 - 2v^3 (of s^2: 13/35, of
2 s (1 - s): 9/35) for a loft that leaves both ends squarely. Every job states its sizes, so a kernel that quietly returns the wrong solid fails on volume even when PHLASMA's own check misses it.
Before the round every new operation was refused as an unknown type, which the baseline records."""
import json
import math
import os

import build123d as bd
from scipy.integrate import quad

from tests.breakit.cases_cadgen import _dir, call
from tests.breakit.harness import Case

PI = math.pi
CORNER, OFF = 1 - PI / 4, (10 - 3 * PI) / (12 - 3 * PI)          # area of a fillet's corner piece over r^2, and its centroid's distance from the corner over r
TAN = lambda d: math.tan(math.radians(d))


def centre(P, C, name, c, p, q):
    """an arc's centre: the two ends leave it one freedom, taken by a helper point m..g level with it or straight above it"""
    up = abs(q[1] - p[1]) > abs(q[0] - p[0])
    P[name], P["g" + name] = list(c), [c[0], c[1] + 7] if up else [c[0] + 7, c[1]]
    C.append({"type": "vertical" if up else "horizontal", "a": name, "b": "g" + name})


def loop(sid, pts, plane="XY", circles=None, arcs=None, **k):
    """a fixed outline p0..pn with lines l0..ln-1 (or arcs a<k> about the centres in arcs), and circles {name: (x, y, r)}"""
    n = len(pts)
    P, C = {f"p{i}": list(p) for i, p in enumerate(pts)}, []
    L = {f"l{i}": [f"p{i}", f"p{(i + 1) % n}"] for i in range(n) if i not in (arcs or {})}
    A = {}
    for i, c in (arcs or {}).items():
        centre(P, C, f"m{i}", c, pts[i], pts[(i + 1) % n])
        A[f"a{i}"] = [f"m{i}", f"p{i}", f"p{(i + 1) % n}"]
    for c, (x, y, r) in (circles or {}).items():
        P[c] = [x, y]
        C.append({"type": "radius", "circle": "o" + c, "r": r})
    return {"id": sid, "type": "sketch", "plane": plane, "points": P, "lines": L, **({"arcs": A} if A else {}), **({"circles": {"o" + c: [c, v[2]] for c, v in circles.items()}} if circles else {}),
            "constraints": [{"type": "fix", "p": p} for p in P if p[0] != "m"] + C, **k}


def box(a, b, c, fid="body", at=(0, 0, 0), **k):
    return {"id": fid, "type": "box", "min": list(at), "size": [a, b, c], **k}


def tree(feats, vol=None, size=None, reqs=(), tol=1e-3):
    r = [{"type": "bodies", "count": 1}, *reqs]
    r += [{"id": "volume", "type": "volume", "value_mm3": vol, "tol_pct": tol}] if vol else []
    r += [{"id": "size", "type": "bbox", "size_mm": list(size)}] if size else []
    return call("feature_tree", {"name": "m3", "features": feats, "requirements": r})


def rounded(a, b, c, r):
    """volume of a block with every edge rounded r (Steiner: the inner block, its faces, its edges, its corners)"""
    a, b, c = a - 2 * r, b - 2 * r, c - 2 * r
    return a * b * c + 2 * r * (a * b + b * c + c * a) + PI * r * r * (a + b + c) + 4 / 3 * PI * r ** 3


def drum(R, h, r):
    """a cylinder with its bottom rim rounded r"""
    return PI * R * R * h - 2 * PI * (R - OFF * r) * CORNER * r * r


BOSS = lambda d, n: {"type": "bosses", "d_mm": d, "count": n}
TOP = [{"normal": "+z"}]
TRAY = 80 * 50 * 30


def shelled(t=2, walls=(), open_=TOP, vol=None, reqs=(), body=None):
    return tree([*(body or [box(80, 50, 30)]), {"id": "sh", "type": "shell", "t": t, "open": open_, **({"walls": list(walls)} if walls else {})}], vol, None, reqs)


def cup(R=30, h=40, r=6, t=1.5):
    """a dia 60 cup, rounded at the foot, hollowed from the top: the hollow's own foot radius is r - t"""
    s = loop("s", [(0, 0), (R - r, 0), (R, r), (R, h), (0, h)], "XZ", arcs={1: (R - r, r)})
    return tree([s, {"id": "body", "type": "revolve", "sketch": "s", "outer": ["l0", "a1", "l2", "l3", "l4"], "axis": "l4"}, {"id": "sh", "type": "shell", "t": t, "open": TOP}],
                drum(R, h, r) - drum(R - t, h - t, r - t), (2 * R, 2 * R, h), [BOSS(2 * R, 1), {"type": "holes", "d_mm": 2 * (R - t), "count": 1, "axis": "z"}])


def hopper(a=60, h=40, deg=8, t=2):
    """a square block with leaning sides, shelled from its wide open foot: the hollow is the same pyramid moved in by t measured square to each wall"""
    fr = lambda p, q, z: z / 3 * (p * p + p * q + q * q)
    k = TAN(deg)
    side = lambda z: a - 2 * k * z - 2 * t / math.cos(math.radians(deg))
    return tree([loop("s", [(0, 0), (a, 0), (a, a), (0, a)]), {"id": "body", "type": "extrude", "sketch": "s", "outer": ["l0", "l1", "l2", "l3"], "depth": h, "draft_deg": deg},
                 {"id": "sh", "type": "shell", "t": t, "open": [{"of": "body", "cap": "start"}]}], fr(a, a - 2 * k * h, h) - fr(side(0), side(h - t), h - t))


# ------------------------------------------------------------------------------------------------ loft
def disc(sid, r, z):
    return {"id": sid, "type": "sketch", "plane": "XY", "offset": z, "points": {"c": [0, 0]}, "circles": {"o": ["c", r]}, "constraints": [{"type": "fix", "p": "c"}, {"type": "radius", "circle": "o", "r": r}]}


def square(sid, a, z, turn=0):
    p = [(-a, -a), (a, -a), (a, a), (-a, a)]
    return loop(sid, p[turn:] + p[:turn], offset=z)


Q = lambda n: {"sketch": n, "outer": ["l0", "l1", "l2", "l3"]}
O = lambda n: {"sketch": n, "circle": "o"}


def loft(sk, secs, vol, **k):
    return tree([*sk, {"id": "lo", "type": "loft", "sections": secs, "smooth": True, "tangent": ["start", "end"], **k}], vol)


def round_loft(vol=None, r0=30, r1=12, h=50):
    return loft([disc("a", r0, 0), disc("b", r1, h)], [O("a"), O("b")], vol or PI * h * (13 / 35 * (r0 ** 2 + r1 ** 2) + 9 / 35 * r0 * r1))


def box_to_round(a=20, r=15, h=50):
    """square 40 to dia 30. A point of the circle at angle f from the middle of a side is joined to the point of that side at a sqrt2 sin f (corners to the corner directions); that gives the mixed area"""
    M = 2 * math.sqrt(2) * a * r * (.5 + PI / 4)
    return loft([square("a", a, 0), disc("b", r, h)], [Q("a"), O("b")], h * (13 / 35 * (4 * a * a + PI * r * r) + 9 / 35 * M))


# ------------------------------------------------------------------------------------------------ sweep
def rod(d=10, R=20, along=("l0", "a1", "l2"), vol=None, **k):
    """path in XZ: up 40, a quarter turn of radius R towards +x, 30 along"""
    P, C = {"a": [0, 0], "b": [0, 40], "c": [R, 40 + R], "d": [R + 30, 40 + R]}, []
    centre(P, C, "m", (R, 40), P["b"], P["c"])
    path = {"id": "path", "type": "sketch", "plane": "XZ", "points": P, "lines": {"l0": ["a", "b"], "l2": ["c", "d"]}, "arcs": {"a1": ["m", "c", "b"]},
            "constraints": [{"type": "fix", "p": p} for p in P if p != "m"] + C}
    return tree([path, disc("s", d / 2, 0), {"id": "sw", "type": "sweep", "sketch": "s", "circle": "o", "path": {"sketch": "path", "along": list(along)}, **k}],
                vol or PI * d * d / 4 * (70 + PI / 2 * R), None, [BOSS(d, 2)])


def bar(pts, vol, prof=((-4, -2), (4, -2), (4, 2), (-4, 2)), plane="YZ", **k):
    return tree([loop("s", prof, plane), {"id": "sw", "type": "sweep", "sketch": "s", "outer": ["l0", "l1", "l2", "l3"], "path": {"points": pts}, **k}], vol)


# ------------------------------------------------------------------------------------------------ draft
def dee(h=10, deg=5, R=20, c=5, vol=None):
    """a D: the part of a dia 2R circle beyond a chord c from its centre, sharp at both ends of the chord, every side leaning in"""
    y = math.sqrt(R * R - c * c)
    seg = lambda e: (R - e) ** 2 * math.acos((c + e) / (R - e)) - (c + e) * math.sqrt((R - e) ** 2 - (c + e) ** 2)
    v = vol or quad(lambda z: seg(z * TAN(deg)), 0, h)[0]
    return tree([loop("s", [(c, y), (c, -y)], arcs={1: (0, 0)}), {"id": "d", "type": "extrude", "sketch": "s", "outer": ["l0", "a1"], "depth": h, "draft_deg": deg}], v)


def rib(deg=2, top=None, faces=({"of": "rib", "normal": "+x"}, {"of": "rib", "normal": "-x"})):
    """a rib 4 x 60 x 20 on a plate, its long sides leaning in from the foot"""
    v = 80 * 60 * 10 + 60 * (4 * 20 - 400 * TAN(2))
    return tree([box(80, 60, 10), box(4, 60, 20, "rib", (38, 0, 10)), {"id": "dr", "type": "draft", "faces": list(faces), "deg": deg, "neutral": {"normal": "+z", "offset": 10}}],
                v, None, [{"type": "wall", "at": [40, 30, 29.9], "dir": [1, 0, 0], "t_mm": top or 4 - 2 * 19.9 * TAN(2)}])


# ------------------------------------------------------------------------------------------------ every edge not called out
def rest(body, r, vol, **k):
    return tree([*body, {"id": "rest", "type": "fillet_rest", "r": r, **k}], vol)


RIM = [{"of": "body", "cap": "end", "lines": ["l0", "l1", "l2", "l3"]}]
SLAB = [loop("s", [(0, 0), (80, 0), (80, 50), (0, 50)]), {"id": "body", "type": "extrude", "sketch": "s", "outer": ["l0", "l1", "l2", "l3"], "depth": 20}]
STEP = [box(60, 40, 10), box(20, 40, .3, "step", (0, 0, 10))]                       # a step 0.3 high cannot take R0.5


def named(job):
    """the part is made, and the edges left sharp are in the written history by position"""
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    out = _dir()
    r = run_verb("cad", "feature_tree", VERBS["feature_tree"], job, out, echo=False)
    if r["status"] != "ok":
        return "fail", str(r.get("failed_checks") or r.get("error"))
    left = [e for h in json.load(open(os.path.join(out, "history.json")))["history"] for e in h.get("left", [])]
    return ("pass" if any(abs(e["at"][2] - 10.3) < .31 for e in left) else "fail"), f"{len(left)} edges named"


# ------------------------------------------------------------------------------------------------ groups
POST = [{"id": "post", "type": "cylinder", "base": [15, 15, 10], "axis": "+z", "d": 12, "length": 15}, {"id": "bore", "type": "hole_at", "at": [15, 15, 25], "axis": "-z", "d": 5, "depth": 20}]
POST_V = PI * 36 * 15 - PI * 6.25 * 20
POSTS = lambda n: [BOSS(12, n), {"type": "holes", "d_mm": 5, "count": n, "axis": "z"}]
PLATE = box(100, 60, 10)
FOOT = {"id": "foot", "type": "fillet", "edges": [{"of": "post", "meets": "body"}], "r": 2}
FOOT_V = 2 * PI * (6 + OFF * 2) * CORNER * 4


def open_shell():
    from phlasma.cad._occ import write_stl
    b = bd.Box(20, 20, 20)
    return ("pass" if write_stl(bd.Shell(b.faces()[:5]), os.path.join(_dir(), "o.stl")).is_watertight else "fail"), ""


def dome():
    """a half ball on a stub, its pole on the axis: a face that runs to a point"""
    s = loop("s", [(0, 0), (20, 0), (20, 10), (0, 30)], "XZ", arcs={2: (0, 10)})
    return tree([s, {"id": "b", "type": "revolve", "sketch": "s", "outer": ["l0", "l1", "a2", "l3"], "axis": "l3"}], PI * 400 * 10 + 2 / 3 * PI * 8000, None, [BOSS(40, 1)])


C = lambda i, truth, why, run, split="dev", area="feature_tree": Case("model3/" + i, area, truth, why, run, split)
CASES = [
    # ---- dev
    C("good-block-every-edge", "good", "80 x 50 x 10 with every edge rounded 1: a sound part whose STL came out open", lambda: tree([box(80, 50, 10), {"id": "f", "type": "fillet", "edges": "all", "r": 1}], rounded(80, 50, 10, 1))),
    C("good-tray", "good", "a block hollowed to 2 mm from the top", lambda: shelled(vol=TRAY - 76 * 46 * 28)),
    C("good-tray-thick-floor", "good", "walls 2, floor 5", lambda: shelled(walls=[{"face": {"normal": "-z"}, "t": 5}], vol=TRAY - 76 * 46 * 25)),
    C("shell-thicker-than-the-part", "bad", "26 mm walls in a part 50 wide: nothing is left to hollow", lambda: shelled(26)),
    C("shell-of-the-wrong-wall", "bad", "3 mm is stated and 2 built", lambda: shelled(vol=TRAY - 76 * 46 * 28, reqs=[{"type": "wall", "at": [1, 25, 15], "dir": [1, 0, 0], "t_mm": 3}])),
    C("good-round-loft", "good", "dia 60 to dia 24 over 50, leaving both ends squarely", round_loft),
    C("loft-twisted", "bad", "the second square starts at the opposite corner, so every side crosses the axis", lambda: loft([square("a", 20, 0), square("b", 20, 50, 2)], [Q("a"), Q("b")], None)),
    C("good-bent-rod", "good", "a dia 10 rod with a quarter bend of R20", rod),
    C("sweep-bend-too-tight", "bad", "a dia 30 rod round a bend of R10 runs through itself", lambda: rod(30, 10)),
    C("sweep-sharp-corner-unsaid", "bad", "a path with a sharp corner and no word on how the corner is made", lambda: bar([[0, 0, 0], [50, 0, 0], [50, 40, 0]], None)),
    C("good-dee-draft", "good", "a D outline, sharp where arc meets chord, all sides leaning 5 degrees", dee),
    C("draft-closes-up", "bad", "the same D 60 tall at 30 degrees: the sides meet long before", lambda: dee(60, 30, vol=1)),
    C("good-every-edge-but-the-rim", "good", "R2 on all edges except the four of the top rim", lambda: rest(SLAB, 2, rounded(80, 50, 20, 2) / 2 + 10 * (4000 - 4 * CORNER * 4), **{"except": RIM})),
    C("rest-too-big", "bad", "R11 on a block 20 thick", lambda: rest(SLAB, 11, None)),
    C("good-group-in-a-row", "good", "a post with a bore, three times", lambda: tree([PLATE, *POST, {"id": "p", "type": "pattern_group", "of": ["post", "bore"], "count": 3, "step": [30, 0, 0]}], 60000 + 3 * POST_V, None, POSTS(3))),
    C("group-runs-off", "bad", "the fourth copy of the post stands beside the plate", lambda: tree([PLATE, *POST, {"id": "p", "type": "pattern_group", "of": ["post", "bore"], "count": 4, "step": [40, 0, 0]}], None, None, POSTS(4))),
    # ---- held out
    C("good-dome-stl", "good", "a half ball whose pole lies on the axis", dome, "heldout"),
    C("open-shell-stl", "bad", "five faces of a cube: the mesh has a hole and must be reported open", open_shell, "heldout", "write_stl"),
    C("good-cup", "good", "a turned cup with a rounded foot hollowed to 1.5: the inside foot radius is 4.5", cup, "heldout"),
    C("good-hopper", "good", "a block with 8 degree sides hollowed to 2 from its wide end", hopper, "heldout"),
    C("shell-opening-that-is-not-there", "bad", "the face to open is named at an offset where no face lies", lambda: shelled(open_=[{"normal": "+x", "offset": 12}]), "heldout"),
    C("shell-thickness-on-an-open-face", "bad", "the same face is open and has a thickness", lambda: shelled(walls=[{"face": {"normal": "+z"}, "t": 3}]), "heldout"),
    C("good-box-to-round", "good", "a 40 square running smoothly into a dia 30 circle", box_to_round, "heldout"),
    C("loft-with-the-ruled-volume", "bad", "the smooth loft is built and the volume stated is the straight cone's", lambda: round_loft(PI * 50 / 3 * (900 + 360 + 144)), "heldout"),
    C("good-mitred-bar", "good", "an 8 x 4 bar round two mitred corners in space; its centre line is the path",
      lambda: bar([[0, 0, 0], [50, 0, 0], [50, 40, 0], [50, 40, 30]], 32 * 120, corner="mitre"), "heldout"),
    C("good-offset-bar-with-bends", "good", "a bar carried 10 outside a path with an R15 bend: its centre turns at R25",
      lambda: bar([[0, 0, 0], [50, 0, 0, 15], [50, 60, 0]], 32 * (35 + PI / 2 * 25 + 45), prof=((-14, -2), (-6, -2), (-6, 2), (-14, 2))), "heldout"),
    C("sweep-through-itself", "bad", "the path comes back through its own first leg", lambda: bar([[0, 0, 0], [80, 0, 0], [80, 40, 0], [30, 40, 0], [30, -40, 0]], None, corner="mitre"), "heldout"),
    C("sweep-profile-askew", "bad", "the profile's plane holds the path's first leg, so it sweeps no volume", lambda: bar([[0, 0, 0], [50, 0, 0]], None, plane="XY"), "heldout"),
    C("good-rib-draft", "good", "2 degrees on both long sides of a rib, from its foot", rib, "heldout"),
    C("rib-draft-doubled", "bad", "4 degrees built where the stated volume and top width are those of 2", lambda: rib(4), "heldout"),
    C("good-rest-leaves-and-names", "good", "R0.5 on every edge with a 0.3 step that cannot take it: made, and those edges named",
      lambda: named({"name": "m3", "features": [*STEP, {"id": "rest", "type": "fillet_rest", "r": .5, "allow_left": True}]}), "heldout"),
    C("rest-leaves-without-leave", "bad", "the same step, and nobody said edges may stay sharp", lambda: rest(STEP, .5, None), "heldout"),
    C("good-mirrored-group", "good", "a post, its bore and the R2 at its foot, mirrored across the plate", lambda: tree([PLATE, *POST, FOOT, {"id": "m", "type": "mirror", "of": ["post", "bore", "foot"], "plane": "x", "at": 50}],
      60000 + 2 * (POST_V + FOOT_V), None, POSTS(2)), "heldout"),
    C("mirror-onto-itself", "bad", "a mirror plane through the post: the copy changes nothing", lambda: tree([PLATE, *POST, {"id": "m", "type": "mirror", "of": ["post", "bore"], "plane": "x", "at": 15}], None, None, POSTS(1)), "heldout"),
]
