"""An honest run of PHLASMA on a seeded sample of CADGenBench. NOT the official CAD Score: the ground truth is held privately and nothing is submitted.

    OMP_NUM_THREADS=1 PYTHONPATH=.:<cadgenbench clone>/src python tools/bench_cadgenbench.py --data DIR --cgb DIR --out DIR [--part gen|edit|planted|fixtures ...]

Needs the benchmark's own scorer (github.com/huggingface/cadgenbench, Apache-2.0) and its deps (build123d, trimesh, manifold3d, open3d, pyvista). Inputs are fetched from
huggingface.co/datasets/HuggingAI4Engineering/cadgenbench-data (ODC-BY) at a pinned revision into --data; nothing of theirs is stored in this repo.

What is scored here
  gen       8 drawings: the job below was written by an agent (Claude) that read the drawing; PHLASMA builds it. Then (a) the benchmark's validity gate, (b) every dimension the
            agent lists from the drawing, tested by point probes either side of each stated surface with OpenCascade's solid classifier (no PHLASMA code), (c) PHLASMA's own verdict.
  edit      8 edits by `step_edit`, judged the same way plus a hand-computed volume change where one exists.
  planted   right and wrong copies of two parts (the cases in tests/breakit/cases_cadgen.py): does `part_check` agree with the benchmark's metrics, where the right copy is the truth?
  fixtures  the benchmark's own jig fixtures (4 truths, 15 candidates), the only ground truth it publishes: interface score against `part_check`."""
import argparse
import json
import math
import os
import random
import subprocess
import sys
import time
import urllib.request

SEED, SEED_FRESH, SEED_THIRD, N = 20270101, 20270103, 20270105, 8
SEED_FOURTH, N_FOURTH = 20270107, 16          # fixed before any of these sheets was opened; nine drawings stay unseen after it
REV = "f76f965585817c621d6ea0d150d745adf670e66e"
URL = "https://huggingface.co/datasets/HuggingAI4Engineering/cadgenbench-data/resolve/" + REV + "/"
GEN = [i for i in range(101, 151) if i not in (144,)]      # the 49 generation fixtures at this revision
EDIT = [201, 202, 203, 204, 205, 206, 207, 208, 209, 211, 212, 214, 215, 217, 218, 224, 225, 229, 230, 231, 238, 240, 241, 242, 243, 244, 245, 246, 247, 248, 249, 250]
S60, C60 = math.sin(math.pi / 3), 0.5


# ------------------------------------------------------------------------------------------------ small job-writing helpers (they only write JSON)
def cyl(r, z0, z1, x=0, y=0):
    return {"prim": "cylinder", "r": r, "h": z1 - z0, "at": [x, y, z0]}


def box(x0, x1, y0, y1, z0, z1):
    return {"prim": "box", "size": [x1 - x0, y1 - y0, z1 - z0], "at": [(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2]}


def tor(R, r, z, x=0, y=0):
    return {"prim": "torus", "R": R, "r": r, "at": [x, y, z]}


def op(k, *items):
    return {"op": k, "items": list(items)}


def ext(pts, z0, z1):
    return {"prim": "extrude", "outline": [[float(a), float(b)] for a, b in pts], "h": z1 - z0, "at": [0, 0, z0]}


def fil(item, r, edges):
    return {"op": "fillet", "item": item, "r": r, "edges": edges}


def ring(n, r, a0=0.0):
    return [(r * math.cos(math.radians(a0 + 360 * k / n)), r * math.sin(math.radians(a0 + 360 * k / n))) for k in range(n)]


def part(name, tree, reqs):
    return {"name": name, "kind": "object", "units": "mm", "export": ["step"], "parts": [{"name": name, "material": "steel", "tree": tree}], "requirements": reqs}


# ------------------------------------------------------------------------------------------------ independent probes: (label, [(x, y, z, solid?), ...])
E = 0.04


def round_(x, y, z, r, solid_inside, axis="z", n=8, a0=11.0, arc=360.0):
    """points E inside and E outside a cylinder surface of radius r"""
    out = []
    for k in range(n):
        a = math.radians(a0 + arc * k / n)
        for q, s in ((r - E, solid_inside), (r + E, not solid_inside)):
            u, v = q * math.cos(a), q * math.sin(a)
            out.append((*{"z": (x + u, y + v, z), "x": (x, y + u, z + v), "y": (x + u, y, z + v)}[axis], s))
    return out


def face(p, n):
    """solid E behind, empty E in front of a surface point p with outward normal n"""
    return [(*[a - E * b for a, b in zip(p, n)], True), (*[a + E * b for a, b in zip(p, n)], False)]


# ------------------------------------------------------------------------------------------------ the 8 drawings
def g132():
    """hub: z runs down the part, top face at 0"""
    Z = lambda a, b: (-b, -a)
    c = lambda r, a, b, x=0, y=0: cyl(r, *Z(a, b), x, y)
    lobes, saddle = ring(6, 45), ring(6, 45 * S60 + math.sqrt(50 ** 2 - 22.5 ** 2), 30)
    star = [p for k in range(6) for p in (lobes[k], saddle[k])]
    spider = op("union", op("cut", ext(star, -12, 0), *[c(40, -1, 13, *p) for p in saddle]), *[c(10, 0, 12, *p) for p in lobes])
    fl = lambda rr, r, a, b, at: op("cut", c(rr, a, b), tor(rr, r, -at))
    solid = op("union", spider, c(35, 0, 140), c(65, 27, 32), c(65, 135, 140), fl(40, 5, 12, 17, 17), fl(45, 10, 17, 27, 17), fl(45, 10, 32, 42, 42), fl(45, 10, 125, 135, 125))
    bolt, small = ring(12, 55), ring(6, 45)
    tree = op("cut", solid, c(31, -1, 141), c(35, -1, 10), *[c(5, -1, 12.5, *p) for p in small], *[c(4, 26, 33, *p) for p in bolt], *[c(4, 134, 141, *p) for p in bolt])
    at = lambda ps, z: [[*p, z] for p in ps]
    reqs = [{"id": "overall", "type": "bbox", "size_mm": [130, 130, 140]}, {"type": "bodies", "count": 1},
            {"id": "flange holes", "type": "holes", "d_mm": 8, "through": True, "axis": "z", "count": 24},
            {"id": "spider holes", "type": "holes", "d_mm": 10, "through": True, "axis": "z", "at": at(small, -6)},
            {"id": "top bore", "type": "holes", "d_mm": 70, "depth_mm": 10, "opens": "+z", "axis": "z", "at": [[0, 0, 0]]},
            {"id": "bore (scaled off the sheet)", "type": "holes", "d_mm": 62, "through": True, "axis": "z", "at": [[0, 0, 0]]},
            {"id": "flange rims", "type": "bosses", "d_mm": 130, "length_mm": 5, "count": 2, "axis": "z"}, {"id": "tube", "type": "bosses", "d_mm": 70, "length_mm": 83, "count": 1, "axis": "z"},
            {"id": "R10 fillets", "type": "radius", "r_mm": 10, "kind": "concave", "count": 3}, {"id": "R5 fillet", "type": "radius", "r_mm": 5, "kind": "concave", "count": 1},
            {"id": "lobes", "type": "radius", "r_mm": 10, "kind": "convex", "count": 6}, {"id": "scallops", "type": "radius", "r_mm": 40, "kind": "concave", "count": 6}]
    z = lambda d: -d
    probes = [("overall length 140", face((36.5, 0, 0), (0, 0, 1)) + face((33, 0, -140), (0, 0, -1))),
              ("flange dia 130, upper", round_(0, 0, z(29.5), 65, True)), ("flange dia 130, lower", round_(0, 0, z(137.5), 65, True)), ("tube dia 70", round_(0, 0, z(80), 35, True)),
              ("bore dia 70, 10 deep", round_(0, 0, z(5), 35, False) + face((33, 0, z(10)), (0, 0, 1))),
              ("spider 12 thick", face((45 * C60 + 7, 45 * S60, z(12)), (0, 0, -1))), ("upper flange at 27 to 32", face((60, 5, z(27)), (0, 0, 1)) + face((60, 5, z(32)), (0, 0, -1))),
              ("lower flange at 135 to 140", face((60, 5, z(135)), (0, 0, 1)) + face((60, 5, z(140)), (0, 0, -1))),
              ("12 x dia 8, upper", [q for p in bolt for q in round_(*p, z(29.5), 4, False, n=4)]), ("12 x dia 8, lower", [q for p in bolt for q in round_(*p, z(137.5), 4, False, n=4)]),
              ("6 x dia 10", [q for p in small for q in round_(*p, z(6), 5, False, n=4)]), ("lobes R10, 110 over tips", [q for a in range(6) for q in face((*ring(6, 55)[a], z(6)), (*ring(6, 1)[a], 0))]),
              ("scallops R40, 87.25 across", [q for a in range(6) for q in face((*ring(6, 87.25 / 2, 30)[a], z(6)), (*ring(6, 1, 30)[a], 0))]),
              ("R10 above the upper flange (starts dia 90)", face((45 - 10 * C60, 0, z(17 + 10 * S60)), (C60, 0, S60))), ("R10 below the upper flange, ends at 42", face((45 - 10 * C60, 0, z(42 - 10 * S60)), (C60, 0, -S60))),
              ("R10 at the lower flange, from 125", face((45 - 10 * C60, 0, z(125 + 10 * S60)), (C60, 0, S60))), ("R5 under the spider (starts dia 80)", face((40 - 5 * C60, 0, z(17 - 5 * S60)), (C60, 0, -S60)))]
    return {"verb": "build", "job": part("g132", tree, reqs), "probes": probes, "unstated": "bore below the dia 70 recess (no dimension; scaled as dia 62); small edge breaks on the rims drawn, not dimensioned"}


def g101():
    """cover: origin under the centre of the dia 200 arcs, z = 0 on the open face"""
    def prism(y, R, x, r, z0, z1):
        """flat sides at +-y, end arcs of radius R about the origin, corners r centred at (+-x, +-(y - r))"""
        cy = y - r
        mid = ext([(x * s, t * y) for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))], z0, z1)
        corner = [cyl(r, z0, z1, s * x, t * cy) for s in (-1, 1) for t in (-1, 1)]
        ends = op("intersect", cyl(R, z0, z1), ext([(0, 0), (4 * x, -4 * cy), (4 * x, 4 * cy)], z0, z1)), op("intersect", cyl(R, z0, z1), ext([(0, 0), (-4 * x, 4 * cy), (-4 * x, -4 * cy)], z0, z1))
        return op("union", mid, *corner, *ends)
    XC = math.sqrt(82 ** 2 - 42 ** 2)          # 70.43: the corner centre that makes R18 tangent to the R100 end arc (the sheet rounds it to 110.4 - 40 = 70.4)
    bosses = [(s * 57, t * 60) for s in (1, -1) for t in (1, -1)]
    big, small = (40, 0), (-20, 15)
    d = math.dist(big, small)
    ux, uy = (small[0] - big[0]) / d, (small[1] - big[1]) / d
    a = (d * d + 51 ** 2 - 40 ** 2) / (2 * d)
    h = math.sqrt(51 ** 2 - a * a)
    neck = [(big[0] + a * ux - s * h * uy, big[1] + a * uy + s * h * ux) for s in (1, -1)]
    pad = op("union", op("cut", ext([big, neck[0], small, neck[1]], 29, 45), *[cyl(10, 28, 46, *p) for p in neck]), cyl(41, 29, 45, *big), cyl(30, 29, 45, *small))

    def wedge(c, p, q, far=60):
        """the sector of circle c between the directions of p and q, as a polygon that reaches past the fillet"""
        f = lambda w: (c[0] + far * (w[0] - c[0]) / math.dist(c, w), c[1] + far * (w[1] - c[1]) / math.dist(c, w))
        a0, a1 = (math.atan2(w[1] - c[1], w[0] - c[0]) for w in (p, q))
        while a1 < a0:
            a1 += 2 * math.pi
        return ext([c, f(p)] + [(c[0] + 1.3 * far * math.cos(a0 + (a1 - a0) * t), c[1] + 1.3 * far * math.sin(a0 + (a1 - a0) * t)) for t in (0.2, 0.4, 0.6, 0.8)] + [f(q)], 30, 33)
    foot = [op("cut", op("intersect", cyl(44, 30, 33, *big), wedge(big, neck[0], neck[1])), tor(44, 3, 33, *big)),
            op("cut", op("intersect", cyl(33, 30, 33, *small), wedge(small, neck[1], neck[0])), tor(33, 3, 33, *small))]
    for n in neck:
        foot.append(op("cut", ext([big, n, small], 30, 33), cyl(7, 29, 34, *n), tor(7, 3, 33, *n)))
    outer = fil(prism(60, 100, XC, 18, 0, 30), 10, ">Z")
    hollow = fil(op("cut", prism(54, 94, XC, 12, -5, 24), *[cyl(14, -6, 25, *p) for p in bosses], cyl(25, 19, 25, *big), cyl(19, 19, 25, *small)), 4, ">Z")
    bolt = [(40 + x, y) for x, y in ring(6, 30.5, 30)]
    cone = lambda x, y, z, r1, r2, hh: {"prim": "cone", "r1": r1, "r2": r2, "h": hh, "at": [x, y, z]}
    md = 12 - 1.0825 * 1.75
    tools = [cyl(20, -1, 46, *big), cyl(14, -1, 46, *small), cyl(17.5, 40, 46, *small)]
    for p in bosses:
        tools += [cyl(6, -1, 36, *p), cone(*p, 0, 7.5, 6, 1.5), cone(*p, 33.5, 6, 7.5, 1.5)]
    for p in bolt:
        tools += [cyl(md / 2, 30, 46, *p), cone(*p, 45 - (6 - md / 2), md / 2, 6, 6 - md / 2)]
    tree = op("cut", op("union", op("cut", op("union", outer, *[fil(cyl(14, 0, 35, *p), 2, ">Z") for p in bosses]), hollow), pad, *foot), *tools)
    at = lambda ps, z: [[*p, z] for p in ps]
    reqs = [{"id": "overall", "type": "bbox", "size_mm": [200, 148, 45]}, {"type": "bodies", "count": 1}, {"id": "4x12", "type": "holes", "d_mm": 12, "through": True, "axis": "z", "at": at(bosses, 0)},
            {"id": "bore 40", "type": "holes", "d_mm": 40, "through": True, "axis": "z", "at": [[40, 0, 0]]}, {"id": "bore 28", "type": "holes", "d_mm": 28, "through": True, "axis": "z", "at": [[-20, 15, 0]]},
            {"id": "cbore 35", "type": "holes", "d_mm": 35, "depth_mm": 5, "opens": "+z", "axis": "z", "at": [[-20, 15, 0]]},
            {"id": "6xM12 tap drill", "type": "holes", "d_mm": md, "depth_mm": 15, "opens": "+z", "axis": "z", "at": at(bolt, 45)},
            {"id": "corner bosses (scaled off the sheet)", "type": "bosses", "d_mm": 28, "count": 4, "axis": "z"}, {"id": "boss ring 50", "type": "bosses", "d_mm": 50, "count": 1, "at": [[40, 0, 0]]}, {"id": "boss ring 38", "type": "bosses", "d_mm": 38, "count": 1, "at": [[-20, 15, 0]]},
            {"id": "4x R2.5 at the boss feet", "type": "radius", "r_mm": 2.5, "kind": "concave"}, {"id": "ceiling", "type": "plane", "normal": "-z", "offset_mm": -24}]
    r2 = math.sqrt(0.5)
    probes = [("45 over all", face((78, 0, 45), (0, 0, 1)) + face((97, 0, 0), (0, 0, -1))), ("bosses 35 high", [q for p in bosses for q in face((p[0] + 10, p[1], 35), (0, 0, 1))]), ("lid 30 high", face((-60, 0, 30), (0, 0, 1))),
              ("cavity 24 deep", face((-60, 0, 24), (0, 0, -1))), ("rings to 19", face((40 + 22.5, 0, 19), (0, 0, -1)) + face((-20 + 16.5, 15, 19), (0, 0, -1))), ("ends dia 200", face((100, 0, 10), (1, 0, 0)) + face((-100, 0, 10), (-1, 0, 0))),
              ("inner ends dia 188", face((94, 0, 10), (-1, 0, 0)) + face((-94, 0, 10), (1, 0, 0))), ("sides at 60 (42 + R18)", face((0, 60, 10), (0, 1, 0)) + face((0, -60, 10), (0, -1, 0))), ("inner sides at 54", face((0, 54, 10), (0, -1, 0)) + face((0, -54, 10), (0, 1, 0))),
              ("outer corners R18 at 70.4, 42", [q for s in (1, -1) for t in (1, -1) for q in face((s * (70.4 + 18 * 0.8), t * (42 + 18 * 0.6), 10), (0.8 * s, 0.6 * t, 0))]),
              ("inner corners R12 at 70.4, 42", [q for s in (1, -1) for t in (1, -1) for q in face((s * (70.4 + 12 * 0.8), t * (42 + 12 * 0.6), 10), (-0.8 * s, -0.6 * t, 0))]),
              ("rim R10", face((90 + 10 * r2, 0, 20 + 10 * r2), (r2, 0, r2)) + face((0, 50 + 10 * r2, 20 + 10 * r2), (0, r2, r2))), ("ceiling R4", face((90 + 4 * r2, 0, 20 + 4 * r2), (-r2, 0, -r2)) + face((0, 50 + 4 * r2, 20 + 4 * r2), (0, -r2, -r2))),
              ("4 x dia 12 thru at 97 / 17 and 60", [q for p in bosses for z in (3, 17, 32) for q in round_(*p, z, 6, False, n=4)]), ("8 x 1.5 x 45", [q for p in bosses for q in face((p[0] + 6.75, p[1], 34.25), (-r2, 0, r2)) + face((p[0] + 6.75, p[1], 0.75), (-r2, 0, -r2))]),
              ("bore dia 40 thru", round_(*big, 20.5, 20, False) + round_(*big, 44, 20, False)), ("bore dia 28 thru", round_(*small, 20.5, 14, False) + round_(*small, 38, 14, False)), ("counterbore dia 35 x 5", round_(*small, 43, 17.5, False) + face((-20 + 16, 15, 40), (0, 0, 1))),
              ("pad dia 82", round_(*big, 40, 41, True, arc=180, a0=-90)), ("pad dia 60 at 60, 15", round_(*small, 40, 30, True, arc=120, a0=110)), ("pad necks R10", [q for n in neck for q in face((n[0] + 10 * ((big[0] + small[0]) / 2 - n[0]) / math.dist(n, ((big[0] + small[0]) / 2, (big[1] + small[1]) / 2)),
                n[1] + 10 * ((big[1] + small[1]) / 2 - n[1]) / math.dist(n, ((big[0] + small[0]) / 2, (big[1] + small[1]) / 2)), 40),
                [-((big[i] + small[i]) / 2 - n[i]) / math.dist(n, ((big[0] + small[0]) / 2, (big[1] + small[1]) / 2)) if i < 2 else 0 for i in range(3)])]),
              ("pad foot R3", face((40, -44 + 3 * r2, 33 - 3 * r2), (0, -r2, r2)) + face((-20, 48 - 3 * r2, 33 - 3 * r2), (0, r2, r2))), ("ring dia 50", round_(*big, 21 - 1.5, 25, True, n=6)), ("ring dia 38", round_(*small, 19.5, 19, True, n=6)),
              ("6 x M12 on dia 61, 15 deep", [q for p in bolt for q in round_(*p, 38, md / 2, False, n=4) + [(p[0], p[1], 30 + E, False), (p[0], p[1], 30 - E, True)]]), ("countersink dia 12 x 90", [q for p in bolt for q in face((p[0] + (6 + md / 2) / 2, p[1], 45 - (6 - md / 2) / 2), (-r2, 0, r2))]),
              ("4 x R2 on the boss tops", [q for p in bosses for q in face((p[0], p[1] + math.copysign(12 + 2 * r2, p[1]), 33 + 2 * r2), (0, math.copysign(r2, p[1]), r2))]),
              ("4 x R2.5 at the boss feet", [(p[0] - math.copysign(14.5, p[0]), p[1] + math.copysign(0.5, p[1]), 10, True) for p in bosses])]
    return {"verb": "build", "job": part("g101", tree, reqs), "probes": probes, "blocked": "R2.5 fillet where each corner boss runs into the rounded rim: brep.py can only fillet all edges, or those at the top, bottom or parallel to Z",
            "unstated": "outside diameter of the four corner bosses (scaled as dia 28); tap drill taken as the ISO 68-1 minor diameter 12 - 1.0825 x 1.75"}


def g135():
    """bent frame: top of the sheet at z = 0, sheet 2 thick, channel 19 deep"""
    along_x = lambda y, z0, z1, r, L: {"op": "fillet", "item": {"prim": "box", "size": [z1 - z0, 2 * y, L]}, "r": r, "edges": "|Z", "rot": [0, 90, 0], "at": [0, 0, (z0 + z1) / 2]}
    along_y = lambda x, z0, z1, r, L: {"op": "fillet", "item": {"prim": "box", "size": [2 * x, z1 - z0, L]}, "r": r, "edges": "|Z", "rot": [90, 0, 0], "at": [0, 0, (z0 + z1) / 2]}
    shell = op("cut", op("intersect", along_x(57, -19, 0, 4, 300), along_y(127, -60, 0, 4, 200)), op("intersect", along_x(55, -17, -2, 2, 300), along_y(125, -60, -2, 2, 200)),
               box(121, 130, -60, 60, -20, -17), box(-130, -121, -60, 60, -20, -17))
    corner = [op("cut", op("intersect", cyl(35, -20, 1, s * 125, t * 55), box(min(s * 80, s * 127), max(s * 80, s * 127), min(t * 10, t * 57), max(t * 10, t * 57), -20, 1)), cyl(15, -21, 2, s * 125, t * 55),
                 box(min(s * 125, s * 140), max(s * 125, s * 140), min(t * 40, t * 60), max(t * 40, t * 60), -21, 2), box(min(s * 110, s * 140), max(s * 110, s * 140), min(t * 55, t * 60), max(t * 55, t * 60), -21, 2)) for s in (1, -1) for t in (1, -1)]
    plan = op("union", box(-110, 110, -57, -53, -20, 1), box(-127, -123, -40, 40, -20, 1), box(123, 127, -40, 40, -20, 1), *corner)
    w = 40.46 / 2

    def ear(s):
        q = lambda r: {"prim": "cylinder", "r": r, "h": 2 * w, "centre": True, "rot": [90, 0, 0], "at": [s * 123, 0, 4]}
        bend = op("intersect", op("cut", q(6), q(4)), box(min(s * 117, s * 123), max(s * 117, s * 123), -w, w, -2, 4))
        blade = op("intersect", {"op": "fillet", "item": {"prim": "box", "size": [2 * w, 60, 2]}, "r": 17, "edges": "|Z", "rot": [90, 90, 0], "at": [s * 118, 0, 21 - 30]}, box(min(s * 117, s * 119), max(s * 117, s * 119), -w, w, 4, 21))
        hole = {"op": "union", "items": [box(s * 118 - 2, s * 118 + 2, -6, 6, 7, 12)] + [{"prim": "cylinder", "r": 2.5, "h": 4, "centre": True, "rot": [0, 90, 0], "at": [s * 118, y, 9.5]} for y in (6, -6)]}
        return op("cut", op("union", blade, bend), hole)
    tree = op("union", op("intersect", shell, plan), ear(1), ear(-1))
    reqs = [{"id": "overall", "type": "bbox", "size_mm": [254, 114, 40]}, {"type": "bodies", "count": 1}, {"id": "slots 5 x 17", "type": "slots", "width_mm": 5, "length_mm": 17, "count": 2, "through": True, "axis": "x"},
            {"id": "sheet, top", "type": "wall", "at": [-100, -40, -1], "dir": [0, 0, 1], "t_mm": 2}, {"id": "sheet, web", "type": "wall", "at": [0, -56, -9], "dir": [0, 1, 0], "t_mm": 2}, {"id": "sheet, side", "type": "wall", "at": [126, 0, -9], "dir": [1, 0, 0], "t_mm": 2},
            {"id": "sheet, ear", "type": "wall", "at": [118, 15, 8], "dir": [1, 0, 0], "t_mm": 2}, {"id": "R35", "type": "radius", "r_mm": 35, "kind": "convex"}, {"id": "R15", "type": "radius", "r_mm": 15, "kind": "concave"}, {"id": "R17", "type": "radius", "r_mm": 17, "kind": "convex", "count": 4},
            *[{"id": f"bend R{r} {k}", "type": "radius", "r_mm": r, "kind": k} for r, k in ((4, "convex"), (2, "concave"), (4, "concave"), (6, "convex"))],
            *[{"id": f"{n} {o}", "type": "plane", "normal": n, "offset_mm": o} for n, o in (("+z", 0), ("-z", 2), ("-z", 19), ("+z", -17), ("-z", 17), ("+y", -55), ("+y", -53), ("-y", -55), ("+x", -125), ("-x", -125), ("+x", 110), ("-x", 110),
                                                                                       ("+x", 121), ("-x", 121), ("+x", 119), ("-x", 119), ("+x", -117), ("-x", -117), ("+y", 40), ("-y", 40), ("+y", 20.23), ("-y", 20.23))]]
    r2 = math.sqrt(0.5)
    both = lambda f: [q for s in (1, -1) for q in f(s)]
    four = lambda f: [q for s in (1, -1) for t in (1, -1) for q in f(s, t)]
    probes = [("254 over all", both(lambda s: face((s * 127, 0, -10), (s, 0, 0)))), ("114 over all", both(lambda s: face((s * 100, 57, -9), (0, 1, 0))) + face((0, -57, -9), (0, -1, 0))), ("channel 19 deep", four(lambda s, t: face((s * 105, t * 40, 0), (0, 0, 1)) + face((s * 105, t * 40, -19), (0, 0, -1)))),
              ("sheet 2 thick, pads", four(lambda s, t: face((s * 105, t * 40, -2), (0, 0, -1)) + face((s * 105, t * 40, -17), (0, 0, 1)))), ("sheet 2 thick, web", face((0, -55, -9), (0, 1, 0)) + both(lambda s: face((s * 100, 55, -9), (0, -1, 0)))), ("sheet 2 thick, sides", both(lambda s: face((s * 125, 0, -10), (-s, 0, 0)))),
              ("side walls 17 deep", both(lambda s: face((s * 126, 0, -17), (0, 0, -1)))), ("lower pads 242 apart", four(lambda s, t: face((s * 121, t * 30, -18), (s, 0, 0)))), ("web 220 long", both(lambda s: face((s * 110, -55.5, -9), (s, 0, 0)))), ("side walls 80 long", four(lambda s, t: face((s * 126, t * 40, -9), (0, t, 0)))),
              ("R15 scallops", four(lambda s, t: face((s * (125 - 15 * r2), t * (55 - 15 * r2), -1), (s * r2, t * r2, 0)))), ("R35 pads (180.11, 19.94, 40.11, 36.77 follow)", four(lambda s, t: face((s * (125 - 35 * r2), t * (55 - 35 * r2), -1), (-s * r2, -t * r2, 0)) + face((s * (125 - 35 * r2), t * (55 - 35 * r2), -18), (-s * r2, -t * r2, 0)))),
              ("bends R4 outside", both(lambda s: face((s * (123 + 4 * r2), 0, -4 + 4 * r2), (s * r2, 0, r2))) + face((0, -53 - 4 * r2, -4 + 4 * r2), (0, -r2, r2)) + face((0, -53 - 4 * r2, -15 - 4 * r2), (0, -r2, -r2))), ("bends R2 inside", both(lambda s: face((s * (123 + 2 * r2), 0, -4 + 2 * r2), (-s * r2, 0, -r2)))),
              ("ear bends R4", both(lambda s: face((s * (123 - 4 * r2), 0, 4 - 4 * r2), (s * r2, 0, r2)))), ("ears 21 high, 40 over all", both(lambda s: face((s * 118, 0, 21), (0, 0, 1)))), ("ears 40.46 wide", four(lambda s, t: face((s * 118, t * w, 3.99), (0, t, 0)))),
              ("ear corners R17", four(lambda s, t: face((s * 118, t * (w - 17 + 17 * r2), 4 + 17 * r2), (0, t * r2, r2)))), ("slots 5 x 17", both(lambda s: face((s * 118, 0, 7), (0, 0, 1)) + face((s * 118, 0, 12), (0, 0, -1)) + face((s * 118, 8.5, 9.5), (0, -1, 0)) + face((s * 118, -8.5, 9.5), (0, 1, 0))))]
    return {"verb": "build", "job": part("g135", tree, reqs), "probes": probes, "unstated": "height of the slots in the ears (scaled: centre 9.5 above the sheet)"}


NOT_BUILT = {
    115: "formed sheet metal: louvres, a rolled bead, a formed (not pierced) square cut-out and closed hems. `fold` bends a flat pattern along straight lines and nothing else",
    116: "not attempted to the end. Arc outlines, draft and fillets on named edges exist now; the depths of the two upper pockets and the blend from the round tube to the block are not dimensioned on the sheet",
    123: "not attempted to the end. Ribbed casting with R1 on every edge not called out and R5 / R10 on others: the edges can be named now, but no run was made that shows the kernel can build them all",
    142: "the free-form rounded bulge on the back of the hook: one dimension (6.9) for a doubly curved surface, and the loft here is ruled, not smooth",
    143: "not attempted to the end. Arc outlines and tilted sketches exist now; about 200 dimensions were not transcribed"}
JOBS = {101: g101, 132: g132, 135: g135}


# ------------------------------------------------------------------------------------------------ the 8 edits (what was asked is in the dataset; here only what was done and how it was judged)
def edits():
    one = {"prim": "extrude", "outline": [[40, 16], [62.52, 16], [40, -4.98]], "h": 15, "at": [0, 7.5, 0], "rot": [90, 0, 0]}
    rib = {"op": "polar", "item": one, "n": 3, "start": 90}
    half = lambda a: (math.cos(math.radians(a)), math.sin(math.radians(a)))
    block = {"op": "fillet", "r": 5, "edges": "<Z", "item": {"op": "fillet", "r": 5, "edges": "|Z", "item": {"prim": "box", "size": [130, 50, 15]}}, "rot": [0, 0, 60], "at": [-158.72241 * S60 + 103.99571 * C60, 158.72241 * C60 + 103.99571 * S60, -55.5749 + 7.5]}
    vf = 2 * math.pi * (95 + 2 * (10 - 3 * math.pi) / (12 - 3 * math.pi)) * (1 - math.pi / 4) * 4       # Pappus: a concave R2 fillet round a dia 190 boss
    r2, f3, g = math.sqrt(0.5), 3, (10 - 3 * math.pi) / (12 - 3 * math.pi)       # g r: how far the centroid of a fillet's corner piece is from the corner
    return {
        208: {"ops": [{"op": "remove_faces", "select": [{"kind": "cone", "axis": "z", "at": [0, 0, 0], "within": [[-35.1, -35.1, -108.8], [35.1, 35.1, -107.7]], "count": 2}]},
                      {"op": "fillet", "select": {"axis": "z", "d_mm": 70, "at": [0, 0, -108.768]}, "r_mm": 3}, {"op": "fillet", "select": {"axis": "z", "d_mm": 50, "at": [0, 0, -108.768]}, "r_mm": 3}],
              "dv": 2 * math.pi * ((35 - 1 / 3) + (25 + 1 / 3)) / 2 - 2 * math.pi * (1 - math.pi / 4) * 9 * ((35 - 3 * g) + (25 + 3 * g)),
              "probes": [("outer edge R3", face((32 + f3 * r2, 0, -105.768 - f3 * r2), (r2, 0, -r2)) + face((0, 32 + f3 * r2, -105.768 - f3 * r2), (0, r2, -r2))), ("inner edge R3", face((28 - f3 * r2, 0, -105.768 - f3 * r2), (-r2, 0, -r2)))],
              "reading": "the only end face with a chamfer on both its circles is at -Z, not -X; taken as the one meant"},
        209: {"ops": [{"op": "move_face", "select": {"normal": "+z", "offset_mm": 17.08, "at": [-140, -38, 17.08]}, "by_mm": 2.5, "allow_step": True}], "dv": 12405.73 * 2.5,
              "probes": [("top face up 2.5", face((0, -30, 19.58), (0, 0, 1))), ("underside kept", face((0, -30, 13.08), (0, 0, -1)))],
              "reading": "the flat plate is thickened; the bent flange keeps its thickness, so a 2.5 mm step is left along the bend"},
        218: {"ops": [{"op": "remove_faces", "select": {"kind": "torus", "r_mm": 2, "R_mm": 97, "count": 2}}], "dv": -vf,
              "probes": [("corner square", face((70, 95, -11), (0, 1, 0)) + face((70, 96, -10), (0, 0, -1)))], "reading": "the only boss with a foot fillet is on the -Z side of the file; taken as the one meant"},
        224: {"ops": [{"op": "remove_faces", "select": [{"kind": "cylinder", "r_mm": 15.5295, "axis": "x"}, {"kind": "plane", "normal": "+x", "offset_mm": 5, "within": [[4.9, -15, -21.1], [5.1, 16.2, 10.1]]},
                                                       {"kind": "plane", "normal": "-x", "offset_mm": -10, "within": [[9.9, -15, -21.1], [10.1, 16.2, 10.1]]}]}],
              "probes": [("bore dia 28.5 where the groove was", round_(7.5, 0.592, -5.5, 14.25, False, "x", n=12, a0=75)), ("cross hole still open", [(8.684, 8.748, z, False) for z in (6.5, 8, 12)])], "reading": ""},
        231: {"ops": [{"op": "add", "tree": {**rib, "at": [0, 13, 0]}}],
              "probes": [("ribs 15 thick", [q for a in (90, 210, 330) for s in (1, -1) for q in face((52 * half(a)[0] - s * 7.5 * half(a)[1], 13 + 52 * half(a)[1] + s * 7.5 * half(a)[0], 12), (-s * half(a)[1], s * half(a)[0], 0))]),
                         ("slope kept", [q for a in (90, 210, 330) for w in (-6, 0, 6) for q in face((52.69 * half(a)[0] - w * half(a)[1], 13 + 52.69 * half(a)[1] + w * half(a)[0], 6.84), (0.6815 * half(a)[0], 0.6815 * half(a)[1], -0.7318))])],
              "reading": "10 mm in all, 5 each side: 5 mm ribs become 15 mm"},
        243: {"ops": [{"op": "move_face", "select": {"normal": "+y", "offset_mm": 47.368, "within": [[-20.7, 47.3, 27.9], [-5.5, 47.4, 43.1]]}, "by_mm": 1.5}],
              "probes": [("boss face out 1.5", face((-13.132 + 6.8, 48.868, 35.499), (0, 1, 0))), ("boss wall dia 15 carried on", face((-13.132 + 7.5 * r2, 48.2, 35.499 + 7.5 * r2), (r2, 0, r2)))], "reading": ""},
        248: {"ops": [{"op": "add", "tree": block}],
              "probes": [("block face at 40", face((-85.46, 169.425, -55.57), (0, 0, -1))), ("sides carried up", [q for s in (1, -1) for q in face((-85.46 - s * 25 * S60, 169.425 + s * 25 * C60, -46), (-s * S60, s * C60, 0))]),
                         ("R5 on the new top edge", [q for s in (1, -1) for q in face((-85.46 - s * (20 + 5 * r2) * S60, 169.425 + s * (20 + 5 * r2) * C60, -50.57 - 5 * r2), (-s * S60 * r2, s * C60 * r2, -r2))])],
              "reading": "the block is placed from the offsets of its existing faces, not from rounded coordinates"},
        250: {"ops": [{"op": "move_face", "select": {"normal": "+z", "offset_mm": -12.439, "at": [118.023 + 7.7, 100.515, -12.439]}, "by_mm": 31.467}],
              "probes": [("boss face level with the next hole's", face((118.023 + 7.7, 100.515, 19.028), (0, 0, 1))), ("boss wall dia 18", round_(118.023, 100.515, 5, 9, True, n=8)), ("its hole carried on", round_(118.023, 100.515, 5, 12.655 / 2, False, n=8))],
              "reading": "the dia 18 boss; next nearest mounting hole taken as the dia 13 hole 39 mm away, whose face is at z = 19.03"}}


# ------------------------------------------------------------------------------------------------ running and judging
def fetch(data, name):
    f = os.path.join(data, name)
    if not (os.path.exists(f) and os.path.getsize(f)):
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with urllib.request.urlopen(URL + name) as r, open(f + ".part", "wb") as w:
            w.write(r.read())
        os.replace(f + ".part", f)
    return f


def run(verb, job, out):
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    return run_verb("cad", verb, VERBS[verb], job, out, echo=False)


GATE = "import sys, json; sys.path.insert(0, sys.argv[1]); from cadgenbench.common.validity import analyze_step as f; v = f(sys.argv[2]).validation; print('GATE' + json.dumps([bool(v.is_valid), list(v.topology_errors)[:3]]))"
GATE_PY = [sys.executable, None]        # interpreter and the clone's src, set from the command line


def gate(step):
    """the benchmark's own validity gate, in an interpreter of its own: it unpacks Bnd_Box.Get(), which breaks on OCP 8 (build123d 0.14), so it is run where OCP 7.9 is installed"""
    r = subprocess.run([GATE_PY[0], "-I", "-c", GATE, GATE_PY[1], os.path.abspath(step)], capture_output=True, text=True)
    got = [x for x in r.stdout.splitlines() if x.startswith("GATE")]
    if not got:
        raise RuntimeError(f"the benchmark's gate did not run: {r.stderr[-400:]}")
    return tuple(json.loads(got[0][4:]))


def probe(step, probes):
    """the stated dimensions tested with OpenCascade's solid classifier alone: [(label, ok, first miss)]"""
    from build123d import import_step
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_State
    cs = [BRepClass3d_SolidClassifier(s.wrapped) for s in import_step(step).solids()]

    def inside(p):
        for c in cs:
            c.Perform(gp_Pnt(*[float(x) for x in p]), 1e-7)
            if c.State() == TopAbs_State.TopAbs_IN:
                return True
        return False
    rows = []
    for label, pts in probes:
        bad = [p for p in pts if inside(p[:3]) != p[3]]
        rows.append({"dimension": label, "ok": bool(pts) and not bad, "points": len(pts), "misses": len(bad), "first_miss": [round(float(x), 3) for x in bad[0][:3]] if bad else None})
    return rows


def sample(which="first"):
    """"first": the sample of the first run. "fresh": drawn from what the first did not use. "third": drawings neither used"""
    if which == "read3":
        return ["111", "113", "123", "128", "129", "143", "145"], []
    r = random.Random(SEED)
    g, e = sorted(r.sample([str(i) for i in GEN], N), key=int), sorted(r.sample([str(i) for i in EDIT], N), key=int)
    if which == "fresh":
        r = random.Random(SEED_FRESH)
        g, e = (sorted(r.sample([str(i) for i in pool if str(i) not in used], N), key=int) for pool, used in ((GEN, g), (EDIT, e)))
    if which == "third":                                              # drawings only, one shot: drawn from what neither sample used
        seen = {*g, *(x for x in sample("fresh")[0])}
        return sorted(random.Random(SEED_THIRD).sample([str(i) for i in GEN if str(i) not in seen], N), key=int), []
    if which == "fourth":                                             # drawings only, one shot, twice the size
        seen = {*g, *(x for s in ("fresh", "third") for x in sample(s)[0])}
        return sorted(random.Random(SEED_FOURTH).sample([str(i) for i in GEN if str(i) not in seen], N_FOURTH), key=int), []
    return g, e


def after():
    """jobs written once the missing capability had been built, with the sheets and the first answers already known: {sample: (drawings, edits)}. Never part of a headline number"""
    import cadgenbench_fresh as F
    d = g101()
    joined = d["job"]["parts"][0]["tree"]["items"][0]["items"][0]["items"]
    body = joined[0]
    for b in body["items"][1:]:
        joined[0] = fil(joined[0], 2.5, {"meet": [body["items"][0], b]})
    add = lambda t, **k: {"id": f"{t} {' '.join(str(v) for v in k.values())}", "type": t, **k}
    d["job"]["requirements"] += [add("plane", normal=n, offset_mm=o) for n, o in (("+z", 30), ("+z", 35), ("+z", 40), ("-z", -19), ("+y", 60), ("-y", 60), ("+y", -54), ("-y", -54))]
    d["job"]["requirements"] += [add("radius", r_mm=r, kind=k) for r, k in ((100, "convex"), (94, "concave"), (18, "convex"), (12, "concave"), (10, "convex"), (4, "concave"), (2, "convex"), (3, "concave"), (10, "concave"), (41, "convex"), (30, "convex"))]
    # the R2.5 ball touches the dia 28 boss at (57, 60) and, inboard, the flat side y = 60; outboard, the R18 corner about (70.43, 42): its centre is 16.5 from the one axis and 20.5 from the other
    ax, ay, bx, by, q = 57.0, 60.0, math.sqrt(82 ** 2 - 42 ** 2), 42.0, []
    D = math.dist((ax, ay), (bx, by))
    a = (16.5 ** 2 - 20.5 ** 2 + D * D) / (2 * D)
    h = math.sqrt(16.5 ** 2 - a * a)
    out = (ax + (a * (bx - ax) - h * (by - ay)) / D, ay + (a * (by - ay) + h * (bx - ax)) / D)
    for c, foot in (((ax - math.sqrt(16.5 ** 2 - 2.5 ** 2), 62.5), (ax - math.sqrt(16.5 ** 2 - 2.5 ** 2), 60.0)), (out, (bx, by))):
        v = [(w[0] - c[0], w[1] - c[1]) for w in ((ax, ay), foot)]
        v = [(x / math.hypot(x, y), y / math.hypot(x, y)) for x, y in v]
        u = (v[0][0] + v[1][0], v[0][1] + v[1][1])              # half way between the two touching points
        u = (u[0] / math.hypot(*u), u[1] / math.hypot(*u))
        q += [x for s in (1, -1) for t in (1, -1) for x in face((s * (c[0] + 2.5 * u[0]), t * (c[1] + 2.5 * u[1]), 10), (-s * u[0], -t * u[1], 0))]
    d["probes"] = d["probes"][:-1] + [("4 x R2.5 at the boss feet, both sides", q)]
    d.pop("blocked")
    return {"first": ({101: lambda: d}, {}), "fresh": ({}, F.edits_after())}


def jobs(a):
    """(drawing jobs, why the others were not built, edits, why the others were not made) for the sample and attempt asked for"""
    if a.sample == "model3":
        import cadgenbench_model3 as M3
        return M3.JOBS, M3.NOT_BUILT, {}, {}
    if a.sample == "read3":
        import cadgenbench_read3 as R3
        return R3.JOBS, R3.NOT_BUILT, {}, {}
    if a.sample == "third":
        import cadgenbench_third as T
        return T.JOBS, T.NOT_BUILT, {}, {}
    if a.attempt == 3:
        g, e = after()[a.sample]
        skip = dict.fromkeys(GEN + EDIT, "no job written after the change")
        return g, skip, e, skip
    if a.sample == "first":
        return JOBS, NOT_BUILT, edits(), {}
    import cadgenbench_fresh as F
    return F.FIRST if a.attempt == 1 else {**F.FIRST, **F.SECOND}, F.NOT_BUILT, F.edits_first(), F.EDIT_NOT_BUILT


SECOND_SHEET = {127: ("input2.png",), 145: ("input2.png",)}       # description.yaml lists the files; known for the 16 drawings used so far


def gen(a, ids):
    rows = []
    JOBS, NOT_BUILT = jobs(a)[:2]
    for i in ids:
        i = int(i)
        for f in ("input.png", *SECOND_SHEET.get(i, ())):
            fetch(a.data, f"{i}/{f}")
        if i not in JOBS:
            rows.append({"id": i, "result": "not expressible", "missing": NOT_BUILT[i]})
            continue
        d, t = JOBS[i](), time.time()
        r = run(d["verb"], d["job"], os.path.join(a.out, f"gen_{i}"))
        row = {"id": i, "phlasma": r["status"], "failed_checks": r.get("failed_checks") or r.get("error"), "seconds": round(time.time() - t, 1), "unstated": d.get("unstated"), "uncertain": d.get("uncertain"), "missing": d.get("blocked")}
        step = (r.get("outputs") or {}).get("step")
        if step:
            row["valid"], row["gate_errors"] = gate(step)
            p = probe(step, d["probes"])
            row.update(dimensions=len(p), met=sum(x["ok"] for x in p), not_met=[x for x in p if not x["ok"]])
            row["result"] = "all stated dimensions met" if row["valid"] and row["met"] == len(p) else "incomplete"
        else:
            row["result"] = "no part"
        rows.append(row)
        print(json.dumps(row), flush=True)
    return rows


def edit(a, ids):
    from build123d import import_step
    rows, (_, _, E_, gone) = [], jobs(a)
    for i in ids:
        i = int(i)
        if i not in E_:
            rows.append({"id": i, "result": "not expressible", "missing": gone[i]})
            continue
        src, d, t = fetch(a.data, f"{i}/input.step"), E_[int(i)], time.time()
        r = run("step_edit", {"step": src, "ops": d["ops"], **({"expect": {"volume_delta_mm3": d["dv"]}} if "dv" in d and not d.get("no_expect") else {})}, os.path.join(a.out, f"edit_{i}"))
        row = {"id": i, "phlasma": r["status"], "failed_checks": r.get("failed_checks") or r.get("error"), "seconds": round(time.time() - t, 1), "reading": d["reading"]}
        step = (r.get("outputs") or {}).get("step")
        if step:
            row["input_valid"] = gate(src)[0]
            row["valid"], row["gate_errors"] = gate(step)
            p = probe(step, d["probes"](src) if callable(d["probes"]) else d["probes"])
            row.update(dimensions=len(p), met=sum(x["ok"] for x in p), not_met=[x for x in p if not x["ok"]], volume_delta_mm3=round((r.get("metrics") or {}).get("volume_delta_mm3", 0), 2), hand_volume_mm3=round(d["dv"], 2) if "dv" in d else None)
            row["result"] = "edit as read, met" if row["valid"] and row["met"] == len(p) and r["status"] == "ok" else "incomplete"
        else:
            row["result"] = "no part"
        rows.append(row)
        print(json.dumps(row), flush=True)
    return rows


def metrics(cand, gt):
    """the benchmark's own shape and topology scores (its alignment step included). It counts a component that crashed as 0, so a crash (open3d without libEGL, say) stops the run here."""
    from cadgenbench.eval.shape_similarity import compare_step_files
    from cadgenbench.eval.topo_match import topo_match
    r = compare_step_files(cand, gt, align=True, aligned_output=os.path.join(os.path.dirname(cand), "aligned.step"))
    if r.metric_errors:
        raise RuntimeError(f"the benchmark's shape metric did not run: {r.metric_errors}")
    return {"shape": round(float(r.scores["shape_similarity_score"]), 4), "topology": round(float(topo_match(cand, gt).score), 4)}


def planted(a):
    import tests.breakit.cases_cadgen as C
    sets = {"plate": (C._edit_plate, C.PLATE_REQ, {"right": {}, "hole missing": {"holes": C.HOLES[:3]}, "hole 1 mm off": {"holes": [[11, 10]] + C.HOLES[1:]}, "pocket mirrored": {"pocket": (65, 25)},
                                                    "pocket on the wrong side": {"side": "-z"}, "holes blind by 1 mm": {"blind": 9}, "half scale": {"k": 0.5}, "extra dia 5 hole": {"extra": True}}),
            "hub": (C.hub, C.HUB_REQ, {"right": {}, "pattern turned 30 degrees": {"phase": 30}, "counterbore at the other end": {"cbore_side": "bottom"}, "cross hole from the other side": {"cross": -1}, "pitch circle 62 for 60": {"pcd": 31},
                                       "counterbore 2 mm shallow": {"cbore": 6}, "bore dia 19 for 20": {"bore": 9.5}})}
    import build123d as bd

    def plate(holes=C.HOLES, pocket=(35, 25), side="+z", blind=None, k=1.0, extra=False):
        s = bd.Pos(50, 30, 5) * bd.Box(100, 60, 10)
        for x, y in holes:
            s -= C._cyl(4, -1, blind or 11, x, y)
        s -= C._cyl(10, *((4, 11) if side == "+z" else (-1, 6)), *pocket)
        if extra:
            s -= C._cyl(2.5, -1, 11, 70, 30)
        return bd.scale(s, k) if k != 1 else s
    rows = []
    for name, (truth, req, faults) in sets.items():
        d = os.path.join(a.out, "planted", name)
        os.makedirs(d, exist_ok=True)
        gt = os.path.join(d, "gt.step")
        bd.export_step(truth(), gt)
        for fault, kw in faults.items():
            f = os.path.join(d, fault.replace(" ", "_") + ".step")
            bd.export_step((plate if name == "plate" else C.hub)(**kw), f)
            r = run("part_check", {"step": f, "requirements": req}, os.path.join(d, "run_" + fault.replace(" ", "_")))
            rows.append({"part": name, "fault": fault, "part_check": r["status"], "failed": r.get("failed_checks"), "valid": gate(f)[0], **metrics(f, gt)})
            print(json.dumps(rows[-1]), flush=True)
    return rows


def fixture_reqs():
    """the requirement lists, written from the dimensions in the fixtures' own generator (tests/fixtures/jig_metric/generate.py), not measured from the files"""
    pl = lambda x, y, z: [{"id": "size", "type": "bbox", "size_mm": [x, y, z]}, {"type": "bodies", "count": 1}]
    hx = [{"id": f"hex flat {a}", "type": "plane", "normal": [0, math.cos(math.radians(a)), math.sin(math.radians(a))], "offset_mm": 7.5 + 40 * math.sin(math.radians(a))} for a in range(30, 390, 60)]
    return {"test_1": pl(60, 40, 8) + [{"type": "holes", "d_mm": 10, "through": True, "axis": "z", "at": [[0, 0, 0]]}],
            "test_2": pl(100, 60, 8) + [{"type": "holes", "d_mm": 10, "through": True, "axis": "z", "at": [[s * 35, t * 20, 0] for s in (1, -1) for t in (1, -1)]}],
            "test_3": pl(88, 60, 70) + [{"type": "holes", "d_mm": 8, "through": True, "axis": "z", "at": [[x, y, 0] for x in (24, 64) for y in (-15, 15)]}, {"type": "volume", "value_mm3": 80 * 60 * 8 + 8 * 60 * 62 - 4 * math.pi * 16 * 8 + 15 * 15 * math.sqrt(3) / 2 * 8}] + hx,
            "test_4": pl(100, 60, 8) + [{"type": "holes", "d_mm": 10, "through": True, "axis": "z", "at": [[35, 0, 0], [-35, 0, 0]]}, {"type": "slots", "width_mm": 12, "length_mm": 30, "through": True, "axis": "z", "at": [[0, 0, 0]]}]}


def fixtures(a):
    from cadgenbench.eval.interface_match import interface_score
    rows, root = [], os.path.join(a.cgb, "tests", "fixtures", "jig_metric")
    for t, req in fixture_reqs().items():
        for f in sorted(os.listdir(os.path.join(root, t, "candidates"))):
            p = os.path.join(root, t, "candidates", f)
            r = run("part_check", {"step": p, "requirements": req}, os.path.join(a.out, "fixtures", t, f[:-5]))
            rows.append({"fixture": t, "candidate": f[:-5], "interface": round(float(interface_score(p, os.path.join(root, t))), 4), "part_check": r["status"], "failed": r.get("failed_checks") or r.get("error")})
            print(json.dumps(rows[-1]), flush=True)
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", required=True)
    p.add_argument("--cgb", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--part", nargs="*", default=["gen", "edit", "fixtures", "planted"])
    p.add_argument("--only", nargs="*", type=int)
    p.add_argument("--sample", choices=["first", "fresh", "third", "read3", "model3"], default="first", help="third: one shot, built and checked by different agents. read3, model3: practice on sheets already used, after reading them with read_sheet; not blind")
    p.add_argument("--attempt", type=int, choices=[1, 2, 3], default=1, help="fresh sample: 1 is the headline, 2 came after PHLASMA's own errors. Both samples: 3 came after new capabilities were built, and is not blind")
    p.add_argument("--gate-python", default=sys.executable, help="python of an environment where the benchmark runs (OCP 7.9)")
    a = p.parse_args()
    GATE_PY[:] = [a.gate_python, os.path.join(os.path.abspath(a.cgb), "src")]
    a.out = os.path.abspath(a.out)
    os.makedirs(a.out, exist_ok=True)
    g, e = ([147, 142, 116, 127, 120], []) if a.sample == "model3" else sample(a.sample)          # model3: seen drawings tried again with the operations of model_ext.py
    if a.only:
        g, e = [i for i in g if int(i) in a.only], [i for i in e if int(i) in a.only]
    res = {"sample": a.sample, "seed": {"first": SEED, "fresh": SEED_FRESH}.get(a.sample), "dataset_revision": REV}
    for k in a.part:
        res[k] = {"gen": lambda: gen(a, g), "edit": lambda: edit(a, e), "planted": lambda: planted(a), "fixtures": lambda: fixtures(a)}[k]()
    with open(os.path.join(a.out, "results.json"), "w") as f:
        json.dump(res, f, indent=1)


if __name__ == "__main__":
    sys.exit(main())
