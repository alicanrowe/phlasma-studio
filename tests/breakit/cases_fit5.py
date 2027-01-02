"""Printed numbers put together before modelling: does `cad reconcile` find a shape that prints as the sheet says, name the numbers that contradict each other, and say what nothing fixes?
Every sheet here is made by this file: a true shape from a seeded generator, its sizes rounded as printed, its positions shifted by up to 0.4 mm as if scaled off a picture. So a shape that meets all printed
numbers exists by construction. What comes back is measured with the formulas below, not with PHLASMA's. A contradiction is planted by changing one printed number by far more than all the
roundings together can hide, so no shape meets the list. "Caught" means the changed reading is named in a conflict; failing without naming it counts as a false pass.

  wedge    three-sided pocket with a round in each corner: two angles, the radius, the three straight pieces between the rounds (the last two follow from the others)
  yoke     walls that run into an arc about a pin and into a big arc: wall positions, radii and the heights of the sharp corners
  bend     two walls joined by two arcs, tangent to each other and to the walls: both radii, the sideways step, the height between the tangent points
  chain    lengths along one line, printed part by part in one view and as sums in another
Before the lane `reconcile` did not exist, so the frozen baseline refuses everything: right for bad ones by accident, a false alarm for good ones."""
import json
import math
import os
import random

import build123d as bd

from phlasma.cad.verbs import VERBS
from phlasma.core.jobs import BadJob, run_verb
from tests.breakit.cases_cadgen import _dir, step_of
from tests.breakit.harness import Case

V = "reconcile"


def txt(v, d):
    return f"{v:.{d}f}"


def band(s):
    return min(0.5 * 10 ** -(len(s.split(".")[1]) if "." in s else 0), 0.05)


def unit(a):
    return math.cos(math.radians(a)), math.sin(math.radians(a))


def jog(rnd, p, by=0.4):
    return [round(c + rnd.uniform(-by, by), 3) for c in p]


# ------------------------------------------------------------------------------------------------ sheets: (job, {id: measure(geometry)}) from a seed
def wedge(seed, d=1, free=False):
    rnd = random.Random(seed)
    w, a, b, r = rnd.uniform(40, 90), rnd.uniform(25, 75), rnd.uniform(40, 80), rnd.uniform(3, 6)
    # corners A (0, 0), B (w, 0), C; the rounds' tangent points stand r / tan(half angle) from the corner
    c = 180 - a - b
    ac, bc = w * math.sin(math.radians(b)) / math.sin(math.radians(c)), w * math.sin(math.radians(a)) / math.sin(math.radians(c))
    cut = lambda ang: r / math.tan(math.radians(ang / 2))
    A, B, C_ = (0, 0), (w, 0), (ac * unit(a)[0], ac * unit(a)[1])
    mid = lambda p, ang, half: [p[0] + r / math.sin(math.radians(half)) * unit(ang)[0], p[1] + r / math.sin(math.radians(half)) * unit(ang)[1]]
    true = {"angle a": a, "angle b": b, "R": r, "ab": w - cut(a) - cut(b), "bc": bc - cut(b) - cut(c), "ca": ac - cut(c) - cut(a)}
    say = {k: txt(v, d) for k, v in true.items()}
    if free:
        del say["R"], say["bc"], say["ca"]
    job = {"points": {"A": [0, 0], "B": jog(rnd, B), "C": jog(rnd, C_), "ma": jog(rnd, mid(A, a / 2, a / 2)), "mb": jog(rnd, mid(B, 180 - b / 2, b / 2)), "mc": jog(rnd, mid(C_, a - 180 + c / 2, c / 2))},
           "lines": {"lab": ["A", "B"], "lbc": ["B", "C"], "lca": ["C", "A"]}, "circles": {k: [m, round(r + rnd.uniform(-.3, .3), 2)] for k, m in (("ra", "ma"), ("rb", "mb"), ("rc", "mc"))},
           "constraints": [{"type": "fix", "p": "A"}, {"type": "horizontal", "a": "lab"}, {"type": "equal_radius", "c1": "ra", "c2": "rb"}, {"type": "equal_radius", "c1": "ra", "c2": "rc"}]
           + [{"type": "tangent_line_circle", "line": ln, "circle": ci} for ln, ci in (("lab", "ra"), ("lca", "ra"), ("lab", "rb"), ("lbc", "rb"), ("lbc", "rc"), ("lca", "rc"))],
           "outlines": {"pocket": ["lab", "rb", "lbc", "rc", "lca", "ra"]}}
    form = {"angle a": {"kind": "angle", "of": ["lab", "lca"]}, "angle b": {"kind": "angle", "of": ["lab", "lbc"]}, "R": {"kind": "radius", "of": ["ra"]},
            "ab": {"of": [{"touch": ["lab", "ra"]}, {"touch": ["lab", "rb"]}]}, "bc": {"of": [{"touch": ["lbc", "rb"]}, {"touch": ["lbc", "rc"]}]}, "ca": {"of": [{"touch": ["lca", "rc"]}, {"touch": ["lca", "ra"]}]}}
    job["printed"] = [{"id": k, "value": v, **form[k]} for k, v in say.items()]

    def foot(g, ln, m):
        (x0, y0), (x1, y1), (x, y) = (g["points"][k] for k in (*job["lines"][ln], m))
        n = math.hypot(x1 - x0, y1 - y0)
        t = ((x - x0) * (x1 - x0) + (y - y0) * (y1 - y0)) / n
        return x0 + t * (x1 - x0) / n, y0 + t * (y1 - y0) / n

    def turn(g, l1, l2):
        v = lambda ln: [q - p for p, q in zip(*(g["points"][k] for k in job["lines"][ln]))]
        (p, q), (s, t) = v(l1), v(l2)
        e = math.degrees(math.acos(abs(p * s + q * t) / math.hypot(p, q) / math.hypot(s, t)))
        return e
    gap = lambda g, ln, m, n: math.dist(foot(g, ln, m), foot(g, ln, n))
    look = {"angle a": lambda g: turn(g, "lab", "lca"), "angle b": lambda g: turn(g, "lab", "lbc"), "R": lambda g: math.dist(foot(g, "lab", "ma"), g["points"]["ma"]),
            "ab": lambda g: gap(g, "lab", "ma", "mb"), "bc": lambda g: gap(g, "lbc", "mb", "mc"), "ca": lambda g: gap(g, "lca", "mc", "ma")}
    return job, {k: look[k] for k in say}


def yoke(seed, d=1):
    rnd = random.Random(seed)
    r, big = rnd.uniform(10, 15), rnd.uniform(34, 44)
    cx, cy = rnd.uniform(30, 40), rnd.uniform(40, 48)
    a, b, e = rnd.uniform(.55, .8) * r, rnd.uniform(.2, .45) * r, rnd.uniform(.85, .95) * r
    top = lambda x: math.sqrt(r * r - x * x)
    low = lambda x: cy - math.sqrt(big * big - (cx - x) ** 2)
    f = rnd.uniform(1.02, 1.2) * r
    true = {"left": a, "right": b, "r": r, "left top": top(a), "right top": top(b), "foot x": e, "foot y": top(e), "cx": cx, "cy": cy, "big": big, "f": f, "f top": low(f)}
    say = {k: txt(abs(v), d) for k, v in true.items()}          # a sheet prints no sign: an end below the axis is a height like any other
    P = {"O": [0, 0], "a0": jog(rnd, (-a, 0)), "a1": jog(rnd, (-a, 30)), "b0": jog(rnd, (b, 0)), "b1": jog(rnd, (b, 30)), "e0": jog(rnd, (e, -20)), "e1": jog(rnd, (e, 2)), "f0": jog(rnd, (f, 0)), "f1": jog(rnd, (f, 20)), "M": jog(rnd, (cx, cy))}
    lines = {"wa": ["a0", "a1"], "wb": ["b0", "b1"], "we": ["e0", "e1"], "wf": ["f0", "f1"]}
    meet = lambda w, c, near: {"meet": [w, c], "near": [round(v, 1) for v in near]}
    form = {"left": {"along": "x", "of": ["O", "wa"]}, "right": {"along": "x", "of": ["O", "wb"]}, "r": {"kind": "radius", "of": ["pin"]}, "big": {"kind": "radius", "of": ["arch"]},
            "left top": {"along": "y", "of": ["O", meet("wa", "pin", (-a, top(a)))]}, "right top": {"along": "y", "of": ["O", meet("wb", "pin", (b, top(b)))]}, "foot x": {"along": "x", "of": ["O", "we"]},
            "foot y": {"along": "y", "of": ["O", meet("we", "pin", (e, -top(e)))]}, "cx": {"along": "x", "of": ["O", "M"]}, "cy": {"along": "y", "of": ["O", "M"]}, "f": {"along": "x", "of": ["O", "wf"]},
            "f top": {"along": "y", "of": ["O", meet("wf", "arch", (f, low(f)))]}}
    job = {"points": P, "lines": lines, "circles": {"pin": ["O", round(r + .2, 2)], "arch": ["M", round(big - .3, 2)]}, "constraints": [{"type": "fix", "p": "O"}] + [{"type": "vertical", "a": w} for w in lines],
           "printed": [{"id": k, "value": v, **form[k]} for k, v in say.items()]}
    X, R = lambda g, w: g["points"][lines[w][0]][0], lambda g, c: g["circles"][c][1]
    up = lambda g, w: math.sqrt(R(g, "pin") ** 2 - X(g, w) ** 2)
    look = {"left": lambda g: -X(g, "wa"), "right": lambda g: X(g, "wb"), "r": lambda g: R(g, "pin"), "big": lambda g: R(g, "arch"), "left top": lambda g: up(g, "wa"), "right top": lambda g: up(g, "wb"),
            "foot x": lambda g: X(g, "we"), "foot y": lambda g: up(g, "we"), "cx": lambda g: g["points"]["M"][0], "cy": lambda g: g["points"]["M"][1], "f": lambda g: X(g, "wf"),
            "f top": lambda g: abs(g["points"]["M"][1] - math.sqrt(R(g, "arch") ** 2 - (g["points"]["M"][0] - X(g, "wf")) ** 2))}
    return job, look


def bend(seed, d=2):
    rnd = random.Random(seed)
    r1, r2, sweep = rnd.uniform(20, 40), rnd.uniform(20, 40), rnd.uniform(18, 40)
    step, rise = (r1 + r2) * (1 - math.cos(math.radians(sweep))), (r1 + r2) * math.sin(math.radians(sweep))
    y0 = rnd.uniform(20, 30)
    true = {"r1": r1, "r2": r2, "step": step, "rise": rise, "start": y0, "end": y0 + rise}
    say = {k: txt(v, d) for k, v in true.items()}
    P = {"O": [0, 0], "a": jog(rnd, (0, 10)), "b": jog(rnd, (step, 90)), "b2": jog(rnd, (step, 100)), "m1": jog(rnd, (r1, y0)), "m2": jog(rnd, (step - r2, y0 + rise))}
    job = {"points": P, "lines": {"w1": ["O", "a"], "w2": ["b", "b2"]}, "circles": {"c1": ["m1", round(r1 + .3, 2)], "c2": ["m2", round(r2 - .3, 2)]},
           "constraints": [{"type": "fix", "p": "O"}, {"type": "vertical", "a": "w1"}, {"type": "vertical", "a": "w2"}, {"type": "tangent_line_circle", "line": "w1", "circle": "c1"},
                           {"type": "tangent_line_circle", "line": "w2", "circle": "c2"}, {"type": "tangent_circles", "c1": "c1", "c2": "c2"}],
           "printed": [{"id": "r1", "value": say["r1"], "kind": "radius", "of": ["c1"]}, {"id": "r2", "value": say["r2"], "kind": "radius", "of": ["c2"]}, {"id": "step", "value": say["step"], "of": ["w1", "w2"]},
                       {"id": "rise", "value": say["rise"], "along": "y", "of": [{"touch": ["w1", "c1"]}, {"touch": ["w2", "c2"]}]}, {"id": "start", "value": say["start"], "along": "y", "of": ["O", {"touch": ["w1", "c1"]}]},
                       {"id": "end", "value": say["end"], "along": "y", "of": ["O", {"touch": ["w2", "c2"]}]}]}
    p = lambda g, k: g["points"][k]
    look = {"r1": lambda g: p(g, "m1")[0], "r2": lambda g: p(g, "b")[0] - p(g, "m2")[0], "step": lambda g: p(g, "b")[0], "rise": lambda g: p(g, "m2")[1] - p(g, "m1")[1], "start": lambda g: p(g, "m1")[1], "end": lambda g: p(g, "m2")[1]}
    # tangent to each other: measured too, as the distance of the centres against the two radii that were measured to the walls
    look["_touch"] = lambda g: math.dist(p(g, "m1"), p(g, "m2")) - p(g, "m1")[0] - (p(g, "b")[0] - p(g, "m2")[0])
    return job, look


def chain(seed, d=1):
    rnd = random.Random(seed)
    parts = [rnd.uniform(5, 60) for _ in range(5)]
    groups = {"sum 1": (0, 1), "sum 2": (1, 2, 3), "sum 3": (3, 4), "all": (0, 1, 2, 3, 4)}
    say = {f"p{i}": txt(v, d) for i, v in enumerate(parts)} | {k: txt(sum(parts[i] for i in g), d) for k, g in groups.items()}
    job = {"scalars": {f"s{i}": round(v + rnd.uniform(-.4, .4), 2) for i, v in enumerate(parts)},
           "printed": [{"id": f"p{i}", "value": say[f"p{i}"], "sum": {f"s{i}": 1}} for i in range(5)] + [{"id": k, "value": say[k], "sum": {f"s{i}": 1 for i in g}} for k, g in groups.items()]}
    return job, {f"p{i}": (lambda g, i=i: g["scalars"][f"s{i}"]) for i in range(5)} | {k: (lambda g, t=t: sum(g["scalars"][f"s{i}"] for i in t)) for k, t in groups.items()}


# ------------------------------------------------------------------------------------------------ verdicts
def call(verb, job, o=None):
    """the whole run report"""
    if verb not in VERBS:
        raise BadJob(f"PHLASMA has no verb {verb!r}")
    r = run_verb("cad", verb, VERBS[verb], job, o or _dir(), echo=False)
    if r["status"] == "error":
        raise RuntimeError(r["error"])
    return r


def run(job):
    o = _dir()
    r = call("reconcile", job, o)
    f = os.path.join(o, "reconciled.json")
    return r, json.load(open(f)) if os.path.exists(f) else None


def status(r):
    return "refused" if r["status"] in ("bad_job", "error") else r["status"]


def all_met(make, seeds, **k):
    """good: every sheet of these seeds comes back with every printed number met, by this file's own formulas"""
    for s in seeds:
        job, look = make(s, **k)
        r, g = run(job)
        if r["status"] != "ok":
            return ("refused" if r["status"] in ("bad_job", "error") else "fail"), f"seed {s}: {r['status']} {r.get('error') or r.get('failed_checks')}"
        said = {q["id"]: q["value"] for q in job["printed"]}
        off = {i: f(g) - float(said.get(i, 0)) for i, f in look.items()}
        bad = {i: round(v, 4) for i, v in off.items() if abs(v) > (band(said[i]) if i in said else 1e-6) + 1e-7}
        if bad:
            return "fail", f"seed {s}: said ok, off by {bad}"
    return "pass", f"{len(list(seeds))} sheets"


def planted(make, seeds, change, exact=None, **k):
    """bad: change(job's printed rows by id, seed) alters one number and returns its id. Caught only when that id stands in a conflict (and, with `exact`, when the conflict is exactly the smallest set known by hand)"""
    for s in seeds:
        job, _ = make(s, **k)
        who = change({q["id"]: q for q in job["printed"]}, s)
        r, g = run(job)
        if status(r) == "refused":
            return "refused", r.get("error", "")
        named = [set(c["readings"]) for c in r["checks"]["printed_numbers_agree"].get("conflicts", [])]
        if r["status"] == "ok" or g is not None or not any(who in c for c in named):
            return "pass", f"seed {s}: {who} changed; status {r['status']}, named {named}"
        if exact and not any(c == exact for c in named):
            return "pass", f"seed {s}: named {named}, the smallest set is {exact}"
    return "fail", f"{len(list(seeds))} sheets, each time the changed number named"


def add(i, by):
    def f(q, seed):
        s = q[i]["value"]
        q[i]["value"] = txt(float(s) + by, len(s.split(".")[1]))
        return i
    return f


def unfixed(job, want):
    """what the report calls scaled only"""
    r, g = run(job)
    if r["status"] not in ("ok", "not_fully_checked"):
        return ("refused" if r["status"] in ("bad_job", "error") else "fail"), r.get("error") or r.get("failed_checks")
    got = set(r["metrics"]["scaled_only"])
    return ("pass" if got == want else "fail"), f"scaled only: {sorted(got)}, by construction {sorted(want)}"


def on_part(move=0.0, drop=False):
    """a wedge pocket cut into a plate from the outline that comes back, then the same printed list put to the STEP without writing it again. move: one wall of the pocket shifted"""
    job, _ = wedge(5)
    job["place"] = {"at": 6}
    if drop:
        job["scalars"], job["printed"] = {"depth": 8.0}, job["printed"] + [{"id": "depth", "value": "8.0", "sum": {"depth": 1}}]
    r, g = run(job)
    if r["status"] != "ok":
        return ("refused" if r["status"] in ("bad_job", "error") else "fail"), r.get("error")
    pts = g["outlines"]["pocket"]
    with bd.BuildPart() as p:
        bd.Box(200, 200, 10, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        with bd.BuildSketch():
            with bd.BuildLine():
                at = pts[0]
                for q in pts[1:] + [pts[0]]:
                    if isinstance(q, dict):
                        bd.ThreePointArc(tuple(at), tuple(q["via"]), tuple(q["to"]))
                        at = q["to"]
                    elif math.dist(at, q) > 1e-7:
                        bd.Line(tuple(at), tuple(q))
                        at = q
            bd.make_face()
        bd.extrude(amount=10, mode=bd.Mode.SUBTRACT)
    shape = p.part
    if move:
        shape = shape + bd.Pos(0, -5 + move, 5) * bd.Box(150, 10, 10)
    o = _dir()
    json.dump(g, open(os.path.join(o, "reconciled.json"), "w"))
    r = call("part_check", {"step": step_of(shape), "reconciled": os.path.join(o, "reconciled.json"), "requirements": [{"type": "volume", "value_mm3": shape.volume}]})
    if r["status"] in ("bad_job", "error"):
        return "refused", r.get("error")
    mine = {k: v["pass"] for k, v in r["checks"].items() if k in {q["id"] for q in job["printed"]} or k.startswith("reconciled")}
    return ("pass" if all(mine.values()) and len(mine) >= len(job["printed"]) else "fail"), mine


def slope_and_slot():
    """printed 30 twice, as an angle and as a length, with a free scalar tied to a radius: integers are held to 0.05, not to 0.5"""
    return {"points": {"O": [0, 0], "a": [30.3, 0], "b": [26.2, 14.8]}, "lines": {"l": ["O", "a"], "m": ["O", "b"]}, "circles": {"c": ["a", 4.4]}, "scalars": {"w": 8.7},
            "constraints": [{"type": "fix", "p": "O"}, {"type": "horizontal", "a": "l"}, {"type": "linear", "of": {"w": 1, "c.r": -2}}],
            "printed": [{"id": "len", "value": "30", "of": ["O", "a"]}, {"id": "ang", "value": "30", "kind": "angle", "of": ["l", "m"]}, {"id": "width", "value": "9.0", "sum": {"w": 1}}, {"id": "R", "value": "4.5", "kind": "radius", "of": ["c"]}]}


def integers(off):
    job = slope_and_slot()
    job["printed"] += [{"id": "len again", "value": txt(30 + off, 2), "of": ["O", "a"]}]
    r, g = run(job)
    return status(r) if status(r) == "refused" else "pass" if r["status"] == "ok" else "fail", r.get("error") or r.get("failed_checks")


def C(name, truth, split, why, fn):
    return Case(f"fit5/{name}", V, truth, why, fn, split)


CASES = [
    C("wedge-met", "good", "dev", "12 rounded pockets, six numbers for four unknowns: a shape that prints like that exists", lambda: all_met(wedge, range(12))),
    C("chain-met", "good", "dev", "12 chains of five lengths and four sums", lambda: all_met(chain, range(12))),
    C("yoke-met", "good", "dev", "8 yokes: corner heights that follow from a wall and a radius, all three printed", lambda: all_met(yoke, range(8))),
    C("wedge-integer-met", "good", "dev", "a wall printed 30 and again 30.04: both hold", lambda: integers(0.04)),
    C("integer-apart", "bad", "dev", "a wall printed 30 and again 30.11: the two bands do not meet", lambda: integers(0.11)),
    C("chain-digit", "bad", "dev", "one part of a chain read 1 mm too long; the smallest contradiction is that part, its neighbour and their sum", lambda: planted(chain, range(6), add("p0", 1.0), {"p0", "p1", "sum 1"})),
    C("wedge-digit", "bad", "dev", "one straight piece read 2 mm too long", lambda: planted(wedge, range(6), add("ca", 2.0))),
    C("yoke-digit", "bad", "dev", "a corner height read 1 mm too low: it needs the wall and the radius to contradict it, nothing else", lambda: planted(yoke, range(4), add("left top", -1.0), {"left", "r", "left top"})),
    C("unfixed-radius", "good", "dev", "a pocket whose corner radius is printed nowhere: radius, round centres and the far corner's size are only scaled",
      lambda: unfixed(wedge(3, free=True)[0], {"B", "C", "ma", "mb", "mc", "ra.r", "rb.r", "rc.r"})),
    C("part-right", "good", "dev", "the pocket built from what came back meets the printed list, which was not written again", lambda: on_part()),
    C("part-wall-off", "bad", "dev", "the same part with the bottom wall 0.3 mm in", lambda: on_part(0.3)),
    C("bend-met", "good", "heldout", "10 S-bends printed to 0.01: six numbers for four unknowns, everything tangent", lambda: all_met(bend, range(10))),
    C("wedge-fine-met", "good", "heldout", "8 pockets printed to 0.01", lambda: all_met(wedge, range(100, 108), d=2)),
    C("yoke-more-met", "good", "heldout", "8 other yokes", lambda: all_met(yoke, range(50, 58))),
    C("bend-digit", "bad", "heldout", "the sideways step of an S-bend read 1 mm too big", lambda: planted(bend, range(5), add("step", 1.0))),
    C("bend-small-digit", "bad", "heldout", "start, rise and end of a bend: the end read 0.1 too high, where rounding explains 0.015", lambda: planted(bend, range(5), add("end", 0.1), {"start", "rise", "end"})),
    C("chain-last-digit", "bad", "heldout", "a sum read 0.3 too long, where rounding explains at most 0.15 + 0.05", lambda: planted(chain, range(20, 26), add("sum 1", 0.3), {"p0", "p1", "sum 1"})),
    C("unfixed-none", "good", "heldout", "a yoke with everything printed: nothing but the free ends of its walls is scaled, and those are not listed", lambda: unfixed(yoke(9)[0], set())),
    C("part-unmeasured", "bad", "heldout", "a depth in the printed list that no row can measure on the part must not be passed over", lambda: on_part(drop=True)),
]
