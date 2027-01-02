"""Verb `cut_pieces`: a flat sewing job (net pieces and seams, as `garment drape` takes it) to real cut pieces. Simulation only, nothing is cut.

What it adds: seam allowances by seam type, V notches that match on both sides of every seam, seam and piece numbers scored where the seam hides
them, a grain arrow, leather facings behind the front and the hem, second layers of collars and flaps, turn of cloth, stitch holes and a lining (cut_extras.py), and a check against a laser bed.
Leather is cut right side up, so a scored line outside an allowance would show on the coat: names, grain and sewing lines are drawn on GUIDE
layers that are not for the laser. Facings and second layers are mirrored, because their right side looks the other way.

Options (job["cut"], all optional):
  allowance     {type: mm}, over ALLOWANCE below        finish   [[piece glob, edge glob, type]], tried before FINISH
  grain         [[piece glob, [x, y]]], tried before GRAIN
  second_layer  [piece glob]                            facing_w, hem_facing_w  mm (0 = none)
  bed           {"w_mm", "h_mm", "margin_mm", "max_tilt_deg"}
  hardware      [piece glob], bought parts (zips): listed, not cut
  zips          {"window_mm", "tape_mm", "bag_depth_mm", "in": {zip: piece to cut}, "bag": {zip: {"depth", "to": [x, y]}}} over cut_openings.ZIPS; false = no windows
  welts         {"pieces": [glob], "slot_mm", "bag_depth_mm", "bag": {welt: {"depth", "to"}}} over cut_openings.WELTS: strips that become pockets; left out = none
  stitch        {"pitch_mm", "hole_mm", "edge_mm", "open": [[applied piece glob, E]], "sewn": [[glob, E]]}; E = the edges not, or the only ones, sewn down: [names], "top", "bottom" or a direction [x, y];
                "caught": [[applied piece glob, seam kind]] = its edges along a seam of that kind are sewn into that seam, the rest stays loose
  turn_of_cloth false = leave the turned layers as large as the ones below
  lining        {"pleat": {piece: [edge, edge]}, "pleat_mm", "raise_mm", "hem_ease_mm"} or true; left out = no lining. The pleat runs from the end of one edge to the end of the other
  move_seam     [{"from": [pieces], "edge": name, "max_mm": {next edge: mm, other next edge: mm}, "why": text}]: a seam that may be moved into `from`, by no
                more than needed and alike on all of them, when one is too long for the bed. Say why nobody will see it; a new seam is never added to a piece that shows.
Judge: `read_back` reads the written DXF with its own code and measures allowances and notches there."""
import copy
import fnmatch
import json
import math
import os

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import substring

from . import cut_extras as extras
from . import cut_openings as openings
from .parts.core import Garment, Part, Seam, arclen, at, length, sub

NOTE = "SIMULATION ONLY. DO NOT CUT. Sew one up in cheap material first."
# 10 mm on every seam: "All seams 1 cm", and 3 cm on the hem and sleeve hem, Lekala 4973 leather jacket instructions (undated, read 1 Jan 2027); 3/8 in (9.5 mm) at the centre front
# of a faux-leather jacket, Finished Seams (4 Feb 2025); "decreasing seam allowances to 3/8 inch (1 cm)", University of Nebraska EC77-498, Working with Leather (1977).
# No current source found for the edge inside a collar or front: it gets the same 10 mm, to be trimmed after sewing. The turned vent is ASSUMED.
ALLOWANCE = {"plain": 10.0, "armhole": 10.0, "collar": 10.0, "enclosed": 10.0, "faced hem": 10.0, "turned cuff": 30.0, "turned vent": 20.0, "facing inside": 10.0, "raw": 0.0}
# how an edge with no seam is finished, by name; a piece sewn on top (kind "trim") has raw edges, as cut by the laser
FINISH = [("*", "*hem*", "faced hem"), ("*", "bottom*", "turned cuff"), ("*", "vent*", "turned vent"), ("*", "edge*", "enclosed"), ("*", "lapel*", "enclosed"),
          ("*", "outer*", "enclosed"), ("*", "end_*", "enclosed"), ("*", "inner*", "facing inside")]
# grain: from neck to hem ("major pieces along" the backbone: EC77-498 above), except strips, which go along their length where leather stretches least (ASSUMED)
GRAIN = [("collar*", (1., 0.)), ("*_hem_facing", (1., 0.))]
HARDWARE = ["zip*"]                               # bought parts the job draws as pieces: not cut from leather
SECOND = ["collar*", "flap*", "epaulette*"]
# xTool P3: "The maximum processing area is 915 mm x 458 mm" (P3 FAQ, 21 Dec 2026, https://support.xtool.com/article/2553). The margin, the tilt and the room for the kerf are project choices.
BED = {"w_mm": 915.0, "h_mm": 458.0, "margin_mm": 2.0, "kerf_mm": 0.5, "max_tilt_deg": 5.0}
# P3 automatic conveyor feeder (FAQ of 26 Dec 2025, https://support.xtool.com/article/2603): material up to 1524 x 610 mm, "the front 9 cm and rear 8 cm ... cannot
# be processed", under 3 mm thick goes on "a 6 mm wooden board of the same size", under 1 mm error per metre. Cutting width through it isn't stated: the bed's is used.
FEEDER = {"max_len_mm": 1524.0, "max_w_mm": 610.0, "dead_mm": 170.0, "err_mm_per_m": 1.0, "min_thick_mm": 3.0}
NOTCH_D, NOTCH_W, NOTCH_GAP = 4.0, 3.0, 6.0      # mm: depth (never over 45 % of the allowance), width, and distance of the two notches of a pair; ASSUMED
DIGITS = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcdfg"}
SEG = {"a": ((0, 1), (.5, 1)), "b": ((.5, 1), (.5, .5)), "c": ((.5, .5), (.5, 0)), "d": ((0, 0), (.5, 0)), "e": ((0, 0), (0, .5)), "f": ((0, .5), (0, 1)), "g": ((0, .5), (.5, .5))}


# ---- job <-> garment ------------------------------------------------------------------------------------------------------
def from_job(job):
    """The job's net pieces as parts with named edges. Runs of one edge that the job splits at a corner point are joined again."""
    g, where = Garment(job.get("name", "garment")), []
    for p in job["patterns"]:
        q = np.asarray([r[:2] for r in p["points"]], float)
        c = [i for i, r in enumerate(p["points"]) if int(r[2]) == 0]
        names = [str(n).split("/")[-1] for n in (p.get("line_names") or [f"e{i}" for i in range(len(c))])]
        if len(names) != len(c) and not any(len(job["patterns"]) > s[k] and job["patterns"][s[k]] is p for s in job["seams"] for k in "ab"):
            names = [f"e{i}" for i in range(len(c))]         # a piece sewn on top, with no seam: nothing refers to its edges
        if len(names) != len(c):
            raise ValueError(f"{p['name']}: {len(names)} edge names for {len(c)} edges")
        runs = [np.vstack([q[a:b], q[b % len(q)]]) if b > a else np.vstack([q[a:], q[:b], q[b % len(q)]]) for a, b in zip(c, [*c[1:], c[0] + len(q) * (len(c) == 1)])]
        k0 = next((i for i in range(len(c)) if names[i] != names[i - 1]), 0)                     # do not start inside a run of one name
        edges, loc, last = {}, {}, None
        for i in [(k0 + d) % len(c) for d in range(len(c))]:
            n = names[i] or "side"
            if n != last:
                last, m = n, 2
                key = n
                while key in edges:
                    key, m = f"{n}_{m}", m + 1
                edges[key] = []
            edges[key].append(runs[i])
            loc[i] = (key, len(edges[key]) - 1)
        L = {k: np.r_[0, np.cumsum([length(r) for r in v])] for k, v in edges.items()}
        where.append({i: (k, L[k][m] / L[k][-1], L[k][m + 1] / L[k][-1]) for i, (k, m) in loc.items()})
        part = Part(p["name"], p.get("base", p["name"]), {k: np.vstack([v[0], *[r[1:] for r in v[1:]]]) for k, v in edges.items()}, side=p.get("side") or "L")
        part.spec = {"kind": p.get("kind", "shell"), **({"faced": p["faced"]} if p.get("faced") else {})}
        g.add(part)
    N = [p["name"] for p in job["patterns"]]
    for s in job["seams"]:
        (ea, a0, a1), (eb, b0, b1) = where[s["a"]][s["la"]], where[s["b"]][s["lb"]]
        g.sew(Seam(N[s["a"]], ea, N[s["b"]], eb, a0 + s["a0"] * (a1 - a0), a0 + s["a1"] * (a1 - a0), b0 + s["b0"] * (b1 - b0), b0 + s["b1"] * (b1 - b0), kind=s.get("kind", "plain")))
    return g


def to_job(g, job):
    """The net pieces back as a job (drape settings kept), for the sewing check or a new drape after `move_seam`."""
    out = {k: copy.deepcopy(v) for k, v in job.items() if k not in ("patterns", "seams")}
    old, ix = {p["name"]: p for p in job["patterns"]}, {n: i for i, n in enumerate(g.parts)}
    out["patterns"] = [{**{k: v for k, v in old.get(n, {}).items() if k != "points"}, "name": n, "line_names": list(p.edges),
                        "points": [[float(x), float(y), int(i > 0)] for e in p.edges.values() for i, (x, y) in enumerate(e[:-1])]} for n, p in g.parts.items()]
    out["seams"] = [dict(a=ix[s.a], la=g.parts[s.a].edge_index(s.ea), a0=s.a0, a1=s.a1, b=ix[s.b], lb=g.parts[s.b].edge_index(s.eb), b0=s.b0, b1=s.b1, kind=s.kind,
                         name=f"{s.a}.{s.ea}|{s.b}.{s.eb}") for s in g.seams]
    return out


# ---- seam type ------------------------------------------------------------------------------------------------------------
def seam_type(kind):
    k = kind.split()[0]
    return k if k in ("armhole", "collar") else "enclosed" if k == "facing" else "facing inside" if k in ("join", "lining") else "plain"


def finish(g, opts=None):
    """{piece: {edge: type}} for every edge; raises for an edge that has no seam and no rule, so none is left at zero unnoticed"""
    rules = [*map(tuple, (opts or {}).get("finish", [])), *FINISH]
    sewn = {}
    for s in g.seams:
        if s.kind == "turned lining":                        # sewn to the turned allowance, which keeps its own width
            continue
        for p, e in ((s.a, s.ea), (s.b, s.eb)):
            t = seam_type(s.kind)
            if sewn.get((p, e)) in (None, "enclosed", "facing inside"):
                sewn[p, e] = t
    out, lost = {}, []
    for n, p in g.parts.items():
        out[n] = {}
        for e in p.edges:
            t = p.spec.get("finish", {}).get(e) or sewn.get((n, e))
            t = t or ("raw" if p.spec.get("kind") == "trim" else None) or next((t for a, b, t in rules if fnmatch.fnmatch(n, a) and fnmatch.fnmatch(e, b)), None)
            out[n][e] = t
            lost += [] if t else [f"{n}.{e}"]
    if lost:
        raise ValueError("no seam and no finish rule for: " + ", ".join(lost))
    return out


# ---- pieces made from other pieces ----------------------------------------------------------------------------------------
def locate(E, P):
    """(fraction along E, distance) of the point P"""
    l = LineString(E)
    return l.project(Point(P), normalized=True), l.distance(Point(P))


def inherit(part, area, tol=0.02):
    """{edge name: polyline} of an area cut out of a part: what lies on the part's outline keeps its edge name, the rest is inner*."""
    area = area.intersection(part.polygon())
    area = max(getattr(area, "geoms", [area]), key=lambda a: a.area)
    R = np.asarray(area.exterior.coords)[:-1]
    R = R[np.linalg.norm(R - np.roll(R, 1, 0), axis=1) > 1e-6]
    if Polygon(R).exterior.is_ccw != part.polygon().exterior.is_ccw:
        R = R[::-1]
    L = {k: LineString(e) for k, e in part.edges.items()}

    def name(a, b):
        d = {k: max(l.distance(Point(x)) for x in (a, (a + b) / 2, b)) for k, l in L.items()}
        k = min(d, key=d.get)
        return k if d[k] < tol else "inner"
    T = [name(R[i], R[(i + 1) % len(R)]) for i in range(len(R))]
    k0 = next((i for i in range(len(T)) if T[i] != T[i - 1]), 0)
    edges, last = {}, None
    for i in [(k0 + d) % len(T) for d in range(len(T))]:
        if T[i] != last:
            last, key, m = T[i], T[i], 2
            while key in edges:
                key, m = f"{T[i]}_{m}", m + 1
            edges[key] = [R[i]]
        edges[key].append(R[(i + 1) % len(R)])
    return {k: np.asarray(v) for k, v in edges.items()}


def _derived(part, area, name, of):
    q = Part(name, part.base, inherit(part, area), side=part.side, grain=part.grain)
    q.spec = {"kind": "facing", "of": part.name, "what": of}
    return q


def _strip(part, edges, width):
    from shapely.ops import unary_union

    def longer(E):                                           # past both ends, so that no sliver is left where the next edge leans outwards
        a, b = E[0] - E[1], E[-1] - E[-2]
        return np.vstack([E[0] + width * a / np.linalg.norm(a), E, E[-1] + width * b / np.linalg.norm(b)])
    return unary_union([LineString(longer(part.edges[e])).buffer(width, cap_style="flat", join_style="mitre") for e in edges]).buffer(0)


def facings(g, types, opts, fits):
    """Facing behind the front opening (the job's `faced` area, or a strip along its enclosed edges), strips behind a faced hem, second layers; each
    joined to its piece by `facing` seams. A facing too long for the bed is pieced below the lapel, where it can't be seen."""
    new, W, Wh = [], float(opts.get("facing_w", 80.0)), float(opts.get("hem_facing_w", 40.0))
    for n, p in list(g.parts.items()):
        if p.spec["kind"] != "shell" and not any(fnmatch.fnmatch(n, s) for s in opts.get("second_layer", SECOND)):
            continue
        if any(fnmatch.fnmatch(n, s) for s in opts.get("second_layer", SECOND)):
            q = copy.deepcopy(p)
            q.name, q.spec = n + "_under", {"kind": "facing", "of": n, "what": "second layer"}
            if p.spec["kind"] == "trim":                     # two raw layers sewn together at the edge: nothing to turn
                q.spec["finish"] = {e: p.spec.get("finish", {}).get(e, "raw") for e in q.edges}
            new.append(q)
            continue
        enc, hem = [e for e, t in types[n].items() if t == "enclosed"], [e for e, t in types[n].items() if t == "faced hem"]
        front = None
        if W and (p.spec.get("faced") or enc):
            front = Polygon(p.spec["faced"]["poly"]).buffer(0.3) if p.spec.get("faced") else _strip(p, enc, W)
            q = _derived(p, front, n + "_facing", "front facing")
            new += _piece(q, p, fits)
        if Wh and hem:
            a = _strip(p, hem, Wh)
            a = a.difference(front.buffer(0.01)) if front is not None else a
            new.append(_derived(p, a, n + "_hem_facing", "hem facing"))
    for q in new:
        extras.split_corners(q)
        g.add(q)
        p = g.parts[q.spec["of"]]
        for e, E in q.edges.items():
            b = e.rsplit("_", 1)[0] if e not in p.edges else e
            if b in p.edges and (types[p.name][b] in ("enclosed", "faced hem") or (types[p.name][b] == "turned vent" and q.spec["what"] == "hem facing")) or (q.spec["what"] == "second layer" and types[p.name][e] == "raw"):
                (f0, _), (f1, _) = locate(p.edges[b], E[0]), locate(p.edges[b], E[-1])
                if q.spec["what"] == "second layer":
                    f0, f1 = 0.0, 1.0
                if abs(f1 - f0) * p.length(b) > 15:
                    g.sew(Seam(p.name, b, q.name, e, f0, f1, 0.0, 1.0, kind="facing"))
                    p.spec.setdefault("finish", {})[b] = types[p.name][b]
        for e in q.edges:                                  # an edge that lies in one of the piece's own seams is sewn into it
            b = e if e in p.edges else e.rsplit("_", 1)[0]
            if b in p.edges:
                q.spec.setdefault("finish", {}).setdefault(e, types[p.name][b])
    _join_facings(g, new)
    return new


def _piece(q, p, fits):
    """Split a facing across its length until it fits; the join lies in its narrow lower part."""
    if fits(q.polygon().buffer(10, join_style="mitre")):
        return [q]
    P = q.polygon()
    x0, y0, x1, y1 = P.bounds
    best = None
    for y in np.linspace(y0 + .2 * (y1 - y0), y1 - .2 * (y1 - y0), 61):
        c = P.intersection(LineString([(x0 - 1, y), (x1 + 1, y)]))
        lo, hi = P.intersection(Polygon([(x0 - 1, y0 - 1), (x1 + 1, y0 - 1), (x1 + 1, y), (x0 - 1, y)])), P.intersection(Polygon([(x0 - 1, y), (x1 + 1, y), (x1 + 1, y1 + 1), (x0 - 1, y1 + 1)]))
        if c.geom_type != "LineString" or "Multi" in lo.geom_type + hi.geom_type:
            continue
        k = (round(c.length / 5), abs(y - (y0 + y1) / 2))
        if all(fits(a.buffer(10, join_style="mitre")) for a in (lo, hi)) and (best is None or k < best[0]):
            best = (k, lo, hi)
    if best is None:
        raise ValueError(f"{q.name}: no place to piece it so that it fits the bed")
    out = []
    for a, s in zip(best[1:], ("lower", "upper")):
        r = Part(f"{q.name}_{s}", q.base, inherit(q, a), side=q.side, grain=q.grain, spec=dict(q.spec))
        out.append(r)
    # the cut is the one inner edge that both halves share
    for a, b in ((out[0], out[1]), (out[1], out[0])):
        hit = [e for e, E in a.edges.items() if e.startswith("inner") and b.polygon().distance(Point(at(E, .5))) < 1e-3]
        ren = {e: "join" if e in hit else e for e in a.edges}
        a.edges = {ren[e]: E for e, E in a.edges.items()}
    return out


def _range(p, e, q):
    """where q's own copy of edge e lies on p's edge e, as fractions, with q's edge name"""
    return [(k, *(locate(p.edges[e], E[i])[0] for i in (0, -1))) for k, E in q.edges.items() if k == e or (k.rsplit("_", 1)[0] == e and k not in p.edges)]


def _join_facings(g, new, mixed=False):
    """Facings of neighbouring pieces are joined where the pieces themselves are (side seams of the hem facing), and halves of one facing at their cut.
    mixed: only where a lining piece meets a facing or an upper collar."""
    by = {}
    for q in new:
        by.setdefault(q.spec["of"], []).append(q)
    for n, l in by.items():
        h = [q for q in l if "join" in q.edges]
        if len(h) == 2 and not mixed:
            a, b = h
            far = np.linalg.norm(a.edges["join"][0] - b.edges["join"][0]) > np.linalg.norm(a.edges["join"][0] - b.edges["join"][-1])
            g.sew(Seam(a.name, "join", b.name, "join", 0., 1., *((1., 0.) if far else (0., 1.)), kind="join of a facing"))
        for q in l if not mixed else []:                     # the end of the hem facing, where it meets the front facing
            for r in l if q.spec["what"] == "hem facing" else []:
                for e, E in q.edges.items():
                    for k, F in r.edges.items() if e.startswith("inner") and r.spec["what"] == "front facing" else []:
                        if k.startswith("inner") and max(locate(F, at(E, x))[1] for x in (.02, .5, .98)) < .1 and length(E) > 10:
                            g.sew(Seam(q.name, e, r.name, k, 0., 1., locate(F, E[0])[0], locate(F, E[-1])[0], kind="join of a facing"))
    for s in [s for s in g.seams if s.a in by and s.b in by and s.kind.split()[0] not in ("facing", "join", "lining")]:
        for qa in by[s.a]:
            for qb in by[s.b]:
                if mixed and (qa.spec["kind"] == "lining") == (qb.spec["kind"] == "lining"):
                    continue
                for ka, x0, x1 in _range(g.parts[s.a], s.ea, qa):
                    for kb, y0, y1 in _range(g.parts[s.b], s.eb, qb):
                        t = lambda x, f0, f1: (x - f0) / (f1 - f0)  # noqa: E731  position along the seam
                        u, v = (t(x0, s.a0, s.a1), t(x1, s.a0, s.a1)), (t(y0, s.b0, s.b1), t(y1, s.b0, s.b1))
                        lo, hi = max(min(u), min(v), 0), min(max(u), max(v), 1)
                        if (hi - lo) * abs(s.a1 - s.a0) * g.parts[s.a].length(s.ea) > 10:
                            f = lambda w, r: (w - r[0]) / (r[1] - r[0])  # noqa: E731
                            g.sew(Seam(qa.name, ka, qb.name, kb, f(lo, u), f(hi, u), f(lo, v), f(hi, v), kind=s.kind))


def move_seam(g, frm, edge, d, d_end=None):
    """Move the seam at `edge` of piece `frm` d mm into that piece (d at the edge's start, d_end at its end; the bigger end falls off with
    the square of the distance, so the middle stays close to the old seam): the strip goes to the piece it is sewn to. Nothing is added or lost, and both
    sides of the moved seam are the same curve. Returns the strip's worst fit to the other piece before it was made to match, mm."""
    s = next(s for s in g.seams if (s.a, s.ea) == (frm, edge) or (s.b, s.eb) == (frm, edge))
    mine, to, te = ((s.a0, s.a1), s.b, s.eb) if (s.a, s.ea) == (frm, edge) else ((s.b0, s.b1), s.a, s.ea)
    other = (s.b0, s.b1) if to == s.b and te == s.eb else (s.a0, s.a1)
    if sorted(mine) != [0., 1.] or sorted(other) != [0., 1.]:
        raise ValueError(f"{frm}.{edge}: only a seam that runs the whole edge can be moved")
    p, q = g.parts[frm], g.parts[to]
    names = list(p.edges)
    i = names.index(edge)
    prv, nxt, S = names[i - 1], names[(i + 1) % len(names)], p.edges[edge]
    d_end, sgn = d if d_end is None else d_end, -1 if p.polygon().exterior.is_ccw else 1
    if min(d, d_end) <= 0:
        raise ValueError("move_seam: distances must be above 0")
    depth = lambda f: d_end + (d - d_end) * (1 - f) ** 2 if d > d_end else d + (d_end - d) * f ** 2  # noqa: E731
    w = np.linspace(0, 1, 200)
    X = np.array([at(S, x) for x in w])
    t = np.gradient(X, axis=0)
    t /= np.linalg.norm(t, axis=1)[:, None]
    C = X + sgn * np.c_[t[:, 1], -t[:, 0]] * depth(w)[:, None]
    far = 3 * max(d, d_end)
    long_ = LineString(np.vstack([C[0] - (C[3] - C[0]) / np.linalg.norm(C[3] - C[0]) * far, C, C[-1] + (C[-1] - C[-4]) / np.linalg.norm(C[-1] - C[-4]) * far]))

    def cut(E, last):                                        # fraction of the next edge where the new seam meets it, nearest to the old corner
        x = LineString(E).intersection(long_)
        f = [LineString(E).project(Point(c.coords[0]), normalized=True) for c in getattr(x, "geoms", [x]) if not c.is_empty]
        if not f:
            raise ValueError(f"{frm}.{edge}: moved that far, the seam misses the next edge")
        return max(f) if last else min(f)
    fp, fn = cut(p.edges[prv], True), cut(p.edges[nxt], False)
    A, B = at(p.edges[prv], fp), at(p.edges[nxt], fn)
    a, b = sorted((long_.project(Point(A)), long_.project(Point(B))))
    C = np.asarray(substring(long_, a, b).coords)
    C[0], C[-1] = A, B                                                                              # new edge of `frm`, same direction as the old one
    sa, sb = sub(p.edges[prv], fp, 1.0), sub(p.edges[nxt], 0.0, fn)                                  # the strip's ends: on prv from A, on nxt to B
    # strip onto the other piece: its seam edge runs the other way round there when the seam does
    T = q.edges[te] if (mine[0] < mine[1]) == (other[0] < other[1]) else q.edges[te][::-1]
    P0, P1 = np.array([at(S, x) for x in w]), np.array([at(T, x) for x in w])
    c0, c1 = P0.mean(0), P1.mean(0)
    U, _, V = np.linalg.svd((P0 - c0).T @ (P1 - c1))
    D = np.diag([1, np.sign(np.linalg.det(U @ V))])
    R = lambda X: (np.asarray(X) - c0) @ U @ D @ V + c1  # noqa: E731
    gap = P1 - R(P0)
    st, L = LineString(S), length(S)

    def put(X):                                              # the small misfit of the two old edges fades out over the strip
        f = np.array([st.project(Point(x)) for x in np.atleast_2d(X)]) / L
        h = np.clip(1 - np.array([st.distance(Point(x)) for x in np.atleast_2d(X)]) / depth(f), 0, 1)
        return R(X) + np.c_[np.interp(f, w, gap[:, 0]), np.interp(f, w, gap[:, 1])] * h[:, None]
    sa, sb, C2 = put(sa), put(sb), put(C)
    fwd = [(f"{te}.{prv}", sa[::-1]), (te, C2), (f"{te}.{nxt}", sb[::-1])]                           # along T: from the seam's start out to A, along C, and back
    if T is not q.edges[te]:
        fwd = [(k, E[::-1]) for k, E in fwd[::-1]]
    new = {}
    for k, E in q.edges.items():
        new.update({a: b for a, b in fwd} if k == te else {k: E})
    lp, ln = p.edges[prv], p.edges[nxt]
    p.edges = {k: (sub(lp, 0., fp) if k == prv else C if k == edge else sub(ln, fn, 1.) if k == nxt else E) for k, E in p.edges.items()}
    q.edges = new
    for x in (p, q):                                         # ends meet exactly
        ks = list(x.edges)
        for j, k in enumerate(ks):
            x.edges[k] = np.vstack([x.edges[k][:-1], x.edges[ks[(j + 1) % len(ks)]][0]])
    keep = {prv: (0., fp), nxt: (fn, 1.)}
    lost = {prv: (fp, 1.), nxt: (0., fn)}
    rev = {k: (np.linalg.norm(q.edges[f"{te}.{k}"][0] - E[0]) > np.linalg.norm(q.edges[f"{te}.{k}"][0] - E[-1])) for k, E in ((prv, sa), (nxt, sb))}
    seams = []
    for z in g.seams:
        for side in "ab":
            if getattr(z, side) == frm and getattr(z, "e" + side) in keep:
                e, z0, z1 = getattr(z, "e" + side), getattr(z, side + "0"), getattr(z, side + "1")
                o_ = "b" if side == "a" else "a"
                for (lo, hi), host, he, rv in ((keep[e], frm, e, False), (lost[e], to, f"{te}.{e}", rev[e])):
                    u = sorted(((lo - z0) / (z1 - z0), (hi - z0) / (z1 - z0)))
                    u = [max(u[0], 0.), min(u[1], 1.)]
                    if u[1] - u[0] < 1e-6:
                        continue
                    f = [(z0 + x * (z1 - z0) - lo) / (hi - lo) for x in u]
                    f = [1 - x for x in f] if rv else f
                    y0, y1 = getattr(z, o_ + "0"), getattr(z, o_ + "1")
                    n = copy.copy(z)
                    for k_, v in ((side, host), ("e" + side, he), (side + "0", f[0]), (side + "1", f[1]), (o_ + "0", y0 + u[0] * (y1 - y0)), (o_ + "1", y0 + u[1] * (y1 - y0))):
                        setattr(n, k_, v)
                    seams.append(n)
                break
        else:
            seams.append(z)
    g.seams = seams
    return float(np.linalg.norm(gap, axis=1).max())


# ---- bed ------------------------------------------------------------------------------------------------------------------
def bed_fit(poly, bed=None, grain=(0.0, 1.0)):
    """Smallest length the piece needs with its grain within max_tilt_deg of the bed's long side, and whether it fits."""
    b = {**BED, **(bed or {})}
    P = np.asarray(poly.convex_hull.exterior.coords)
    W, H = b["w_mm"] - 2 * b["margin_mm"] - b["kerf_mm"], b["h_mm"] - 2 * b["margin_mm"] - b["kerf_mm"]
    u = np.asarray(grain, float) / np.linalg.norm(grain)
    best = None
    for t in np.arange(-b["max_tilt_deg"], b["max_tilt_deg"] + 1e-9, 0.1):
        for turned in (0, 90):
            c, s = math.cos(math.radians(t + turned)), math.sin(math.radians(t + turned))
            a = np.array([c * u[0] - s * u[1], s * u[0] + c * u[1]])
            x, y = np.ptp(P @ a), np.ptp(P @ [-a[1], a[0]])
            over = max(x - W, y - H, 0.0)
            k = (over, turned, abs(t))
            if best is None or k < best[0]:
                best = (k, dict(length_mm=round(x, 1), width_mm=round(y, 1), tilt_deg=round(float(t), 1), grain_along="length" if not turned else "width", over_mm=round(over, 1), fits=over <= 1e-9))
    return best[1]


def pass_through(poly, thick, bed=None):
    """What the same piece needs on the P3's conveyor feeder"""
    b = {**BED, **(bed or {})}
    f = bed_fit(poly, {**b, "w_mm": FEEDER["max_len_mm"] - FEEDER["dead_mm"]})
    need = f["length_mm"] + FEEDER["dead_mm"] + 2 * b["margin_mm"]
    return dict(hide_length_mm=round(need, 1), hide_width_mm=round(f["width_mm"] + 2 * b["margin_mm"], 1), possible=f["fits"],
                wasted_ends_mm=FEEDER["dead_mm"], length_error_mm=round(f["length_mm"] / 1000 * FEEDER["err_mm_per_m"], 2), needs_board=thick < FEEDER["min_thick_mm"],
                needs="the automatic conveyor feeder, an accessory sold separately" + (", and a 6 mm board as big as the hide piece under it" if thick < FEEDER["min_thick_mm"] else ""))


# ---- notches and scored numbers ---------------------------------------------------------------------------------------------
def marks_of(L):
    """[(fraction along the seam, 1 or 2 notches)]: never symmetric, so a piece can't be sewn on the wrong way round"""
    if L < 25:
        return []
    if L < 60:
        return [(0.4, 1)]
    return [(0.3, 1), (0.65, 2)] if L < 300 else [(0.2, 1), (0.45, 1), (0.7, 2)]


def _ray(p, n, ring, reach):
    """distance from p along n to the cut line"""
    x = LineString([p, p + n * reach]).intersection(ring)
    return min((float(np.linalg.norm(np.asarray(c.coords[0]) - p)) for c in getattr(x, "geoms", [x]) if not c.is_empty), default=None)


def _frame(part, e, s):
    """point on edge e, s mm along it, with the tangent and the outward normal there"""
    E, L = part.edges[e], part.length(e)
    p, a, b = at(E, s / L), at(E, max(s - 1.5, 0) / L), at(E, min(s + 1.5, L) / L)
    t = (b - a) / np.linalg.norm(b - a)
    return p, t, np.array([t[1], -t[0]]) * (1 if part.polygon().exterior.is_ccw else -1)


def notch(g, cut):
    """Put the notches into the cut outlines. Returns {piece: outline} and one record per seam. A mark that runs into a corner on either side is
    moved along the seam, on both sides together."""
    V, rec, net = {n: [] for n in g.parts}, [], {n: p.polygon() for n, p in g.parts.items()}
    from shapely.ops import unary_union

    def vee(n, e, s):
        p, t, o = _frame(g.parts[n], e, s)
        a = g.parts[n].sa(e)
        if a <= 0 or not NOTCH_W < s < g.parts[n].length(e) - NOTCH_W:
            return None
        r = _ray(p, o, cut[n].exterior, 1.15 * a + .5)
        if r is None or r < .9 * a:
            return None
        d = min(NOTCH_D, .45 * a)
        c, z = p + o * r, NOTCH_W * .75
        if min(net[n].distance(Point(c + q * t * NOTCH_W / 2)) for q in (-1, 1)) < a - .1:
            return None                                                            # opens into an inward corner and would thin the allowance round it
        return Polygon([c - o * d, c + o * .5 * d - t * z, c + o * .5 * d + t * z])
    for i, s in enumerate(g.seams):
        pa, pb = g.parts[s.a], g.parts[s.b]
        la, lb = abs(s.a1 - s.a0) * pa.length(s.ea), abs(s.b1 - s.b0) * pb.length(s.eb)
        r = dict(no=i + 1, a=f"{s.a}.{s.ea}", b=f"{s.b}.{s.eb}", kind=s.kind, len_a=la, len_b=lb, marks=[])
        rec.append(r)
        if min(pa.sa(s.ea), pb.sa(s.eb)) <= 0:
            r["none"] = "raw edge"
            continue
        want = marks_of(la)
        for f, k in want:
            for shift in (0, 8, -8, 16, -16, 24, -24, 32, -32):
                x = [f * la + shift + q for q in ((0,) if k == 1 else (-NOTCH_GAP / 2, NOTCH_GAP / 2))]
                if min(x) < 8 or max(x) > la - 8 or any(abs(x[0] - m["at"][0]) < 20 for m in r["marks"]):
                    continue
                v = [(vee(s.a, s.ea, s.a0 * pa.length(s.ea) + math.copysign(q, s.a1 - s.a0)), vee(s.b, s.eb, s.b0 * pb.length(s.eb) + math.copysign(q * lb / la, s.b1 - s.b0))) for q in x]
                if all(a is not None and b is not None for a, b in v):
                    for a, b in v:
                        V[s.a].append(a)
                        V[s.b].append(b)
                    r["marks"].append(dict(at=[round(q, 2) for q in x], n=k))
                    break
        if len(r["marks"]) < len(want):
            r["missing"] = len(want) - len(r["marks"])
        elif not want:
            r["none"] = "shorter than 25 mm"
    out = {}
    for n, c in cut.items():
        o = c.difference(unary_union(V[n])) if V[n] else c
        if o.geom_type != "Polygon" or len(o.interiors):
            raise ValueError(f"{n}: a notch cuts the piece apart")
        out[n] = o
    return out, rec


def digits(text, h=3.5):
    """strokes of a number, lower left at 0,0; digits only, seven-segment"""
    return [np.array(SEG[k]) * h + [i * h * .85, 0] for i, c in enumerate(text) for k in DIGITS[c]]


def number(part, e, f, text, outline, sewn, bar=False, near=()):
    """`text` scored inside the allowance of edge e, near fraction f; None when there is no room. bar: underlined (a piece number, not a seam number)"""
    a, L = part.sa(e), part.length(e)
    h = min(3.5, a - 3.0)
    if h < 2.5:
        return None
    S = digits(text, h)
    w = max(float(s[:, 0].max()) for s in S)
    if bar:
        S.append(np.array([[0, -.8], [w, -.8]]))
    for d in [0, *[x for k in range(1, 40) for x in (k * 5, -k * 5)]]:
        s = f * L + d
        if not w < s < L - w:
            continue
        p, t, o = _frame(part, e, s)
        x = t if t[0] >= 0 else -t                           # reads left to right
        y = np.array([-x[1], x[0]])
        c = p + o * a / 2 - x * w / 2 - y * h / 2
        Q = [c + q @ np.array([x, y]) for q in S]
        if all(outline.contains(z := LineString(q).buffer(.6)) and sewn.distance(z) > .2 and all(z.distance(LineString(o)) > .4 for o in near) for q in Q):
            return Q
    return None


# ---- verb -----------------------------------------------------------------------------------------------------------------
def cut_pieces(job, out=None, log=print, thick=None, **over):
    """-> dict(garment, pieces: [{name, outline, sew, grain, score, ...}], seams, bed, checks, job: net job after any moved seam)"""
    opts = {**job.get("cut", {}), **over}
    bed, sa = {**BED, **opts.get("bed", {})}, {**ALLOWANCE, **opts.get("allowance", {})}
    thick = float(thick or job.get("sim", {}).get("thick", .0013) * 1000)
    g = from_job(job)
    fits = lambda P: bed_fit(P, bed)["fits"]  # noqa: E731

    def grow(h):
        T = finish(h, opts)
        for n, p in h.parts.items():
            p.allowance = {e: sa[t] for e, t in T[n].items()}
        return T
    types = grow(g)
    bad = wrong_hand(g)
    if bad:
        raise ValueError("drawn as a mirror image, so it can't be sewn right side out: " + ", ".join(bad))
    plan = {}
    for n in [n for n, p in g.parts.items() if p.spec["kind"] == "shell"]:
        f = bed_fit(g.parts[n].cut_polygon(), bed)
        if f["fits"]:
            continue
        plan[n] = {"before": f, "pass_through": pass_through(g.parts[n].cut_polygon(), thick, bed)}
    for m in opts.get("move_seam", []):
        who = [n for n in m["from"] if n in plan]
        if not who:
            continue
        for share in np.arange(.1, 1.001, .025):
            h, gap = copy.deepcopy(g), {}
            for n in m["from"]:                              # left and right alike
                names = list(h.parts[n].edges)
                i = names.index(m["edge"])
                gap[n] = move_seam(h, n, m["edge"], *(share * float(m["max_mm"][names[j % len(names)]]) for j in (i - 1, i + 1)))
            grow(h)
            k = {n: bed_fit(h.parts[n].cut_polygon(), bed) for n in who}
            if all(f["fits"] for f in k.values()):
                for n in who:
                    plan[n].update(after=k[n], moved=dict(edge=m["edge"], mm={e: round(share * v, 1) for e, v in m["max_mm"].items()}, old_edges_misfit_mm=round(gap[n], 2), why=m.get("why", "")))
                g = h
                break
    types = grow(g)
    net = to_job(g, job)
    hardware = [dict(name=n, length_mm=round(max(length(np.asarray(p.polygon().minimum_rotated_rectangle.exterior.coords)[i:i + 2]) for i in (0, 1))))
                for n, p in g.parts.items() if any(fnmatch.fnmatch(n, h) for h in opts.get("hardware", HARDWARE))]
    zparts = {n: g.parts[n] for n in (h["name"] for h in hardware) if fnmatch.fnmatch(n, "zip*")}
    for h in hardware:
        del g.parts[h["name"]]
    charts = {}
    for n, p in g.parts.items():
        kind = next((k for a, k in opts.get("stitch", {}).get("caught", []) if fnmatch.fnmatch(n, a)), None)
        E = extras.caught_edges(g, job, n, kind, charts) if kind and p.spec["kind"] == "trim" else []
        if E:
            p.spec["caught"] = {"edges": E, "seam": kind}
            p.spec["finish"] = {**p.spec.get("finish", {}), **{e: seam_type(kind) for e in E}}
    types = grow(g)
    shell = types
    made = facings(g, types, opts, fits)
    types, lined = grow(g), None
    if opts.get("lining"):
        new, lined = extras.lining(g, shell, made, job, opts, (inherit, _strip, _join_facings))
        made += new
        types = grow(g)
    zips, bags = openings.windows(g, zparts, job, opts, {**extras.STITCH, **opts.get("stitch", {})}["edge_mm"], extras.Chart)
    more = openings.slots(g, made, job, opts, {**extras.STITCH, **opts.get("stitch", {})}["edge_mm"], extras.Chart)
    zips, bags = zips + more[0], bags + more[1]
    openings.sew_bags(g, bags)
    made += bags[1::2]                                       # the layer next to the leather shows its right side to the other one
    types = grow(g)
    turned = _turn(g, made, types, job, thick, opts)
    for q in made:                                           # their right side looks the other way
        m = q.mirrored(q.name)
        q.edges = m.edges
    for n, p in g.parts.items():
        p.grain = next((tuple(v) for a, v in [*opts.get("grain", []), *GRAIN] if fnmatch.fnmatch(n, a)), (0., 1.))
    # slits under 1 mm, where two allowances almost meet in an inward corner, are closed: the laser would only burn them wide
    cut = {n: p.cut_polygon().buffer(.5, join_style="mitre").buffer(-.5, join_style="mitre").union(p.polygon()).simplify(.002) for n, p in g.parts.items()}
    bad = [n for n, c in cut.items() if c.geom_type != "Polygon" or not c.is_valid]
    if bad:
        raise ValueError("cut outline falls apart: " + ", ".join(bad))
    cut, seams = notch(g, cut)
    for z in zips:
        if z["on"]:
            cut[z["on"]] = cut[z["on"]].difference(Polygon(z["window"]))
    H, stitches, put = extras.holes(g, cut, job, opts, zips)
    pcs = []
    for i, (n, p) in enumerate(g.parts.items(), 1):
        score, lost, cloth = [], [], p.spec["kind"] == "lining"
        ring = [LineString(x + .5 * np.array([[1, 0], [.5, .87], [-.5, .87], [-1, 0], [-.5, -.87], [.5, -.87], [1, 0]])) for x in H[n]]
        net_p = p.polygon()
        for no, s in enumerate(g.seams, 1):
            for a, e, f0, f1 in ((s.a, s.ea, s.a0, s.a1), (s.b, s.eb, s.b0, s.b1)):
                if a == n and p.sa(e) > 0 and abs(f1 - f0) * p.length(e) >= 25:
                    q = number(p, e, f0 + .52 * (f1 - f0), str(no), cut[n], net_p, near=score + ring)
                    score += q or []
                    lost += [] if q else [no]
        ids = next((q for e in sorted(p.edges, key=lambda e: -p.length(e)) for f in (.12, .88) if (q := number(p, e, f, str(i), cut[n], net_p, True, score + ring))), None)
        f = bed_fit(cut[n], bed, p.grain)
        if cloth:                                            # cut from cloth, not on the leather laser: nothing is burnt into it
            score, ids, lost = [], None, []
        pcs.append(dict(no=i, material="lining" if cloth else "leather", holes=H[n], windows=[z["window"] for z in zips if z["on"] == n], placed=put[n], name=n, what=p.spec.get("what", p.spec["kind"]), outline=np.asarray(cut[n].exterior.coords)[:-1], sew=np.asarray(net_p.exterior.coords)[:-1], score=score + (ids or []),
                        number_scored=bool(ids), seam_numbers_without_room=lost, allowance={e: (types[n][e], p.sa(e)) for e in p.edges}, grain=list(p.grain), bed=f, clip=clips(p), area_mm2=round(cut[n].area)))
    res = dict(note=NOTE, garment=g, pieces=pcs, seams=seams, too_long=plan, job=net, options=opts, hardware=hardware, openings=zips, stitches=stitches, lining=lined, turn_of_cloth=turned)
    res["checks"] = checks(res)
    if out:
        write(res, out, log)
        res["checks"]["files_read_back"] = read_back(out, res)
        _report(res, out)
    return res


def _turn(g, made, types, job, thick, opts):
    """The layer that shows when a collar or lapel is turned down (facing, second layer) is made larger for the leather's thickness"""
    roll, done = extras.rolls(job), []
    for q in made:
        n = q.spec["of"]
        e = next((e for e in extras.ROLL_BEYOND if e in q.edges and e in g.parts[n].edges), None)
        if q.spec["kind"] == "lining" or n not in roll or not e or not thick or opts.get("turn_of_cloth") is False:
            continue
        far = extras.beyond(q.polygon(), roll[n], q.edges[e])
        before = extras.reach(roll[n], g.parts[n].edges[e])
        extras.turn_of_cloth(q, roll[n], far, {k for k, t in types[q.name].items() if t == "enclosed"}, thick)
        after = extras.reach(roll[n], q.edges[e])
        done.append(dict(piece=q.name, over=n, thickness_mm=thick, asked_mm=round((math.pi + 1) * thick, 2), measured_mm=round(after - before, 2) if before and after else None))
    return done


def clips(part):
    """Corners that turn inward by more than 30 degrees between two allowances: the allowance has to be clipped there, up to 1 mm from the sewing line, or it won't open"""
    out, names = [], list(part.edges)
    sgn = 1 if part.polygon().exterior.is_ccw else -1
    for i, e in enumerate(names):
        n = names[(i + 1) % len(names)]
        u, v = part.edges[e][-1] - part.edges[e][-2], part.edges[n][1] - part.edges[n][0]
        t = math.degrees(math.atan2(sgn * (u[0] * v[1] - u[1] * v[0]), u @ v))
        if t < -30 and min(part.sa(e), part.sa(n)) > 0:
            o = sgn * np.array([u[1], -u[0]]) / np.linalg.norm(u) + sgn * np.array([v[1], -v[0]]) / np.linalg.norm(v)
            out.append(dict(at=part.edges[e][-1].round(2).tolist(), towards=(o / np.linalg.norm(o)).round(4).tolist(), between=[e, n], turn_deg=round(-t, 1)))
    return out


def wrong_hand(g):
    """Seams whose two edges run the same way round their pieces. Two pieces lying right side up can only be joined along edges that
    run opposite ways, so such a seam means one of the pieces is drawn as its own mirror image."""
    way = {n: 1 if p.polygon().exterior.is_ccw else -1 for n, p in g.parts.items()}
    return [f"{s.a}.{s.ea} | {s.b}.{s.eb}" for s in g.seams if (s.a1 - s.a0) * way[s.a] * (s.b1 - s.b0) * way[s.b] > 0]


def checks(r):
    g = r["garment"]
    more = {t["piece"]: t["asked_mm"] for t in r["turn_of_cloth"]}     # a turned layer is longer across its fold on purpose: eased in when sewn
    off = [f"{s['no']} {s['a']} {s['len_a']:.1f} | {s['b']} {s['len_b']:.1f}" for s in r["seams"] if not -max(1.5, .03 * s["len_a"]) <= s["len_b"] - s["len_a"] <= max(1.5, .03 * s["len_a"]) + (more.get(s["b"].split(".")[0], 0) if s["kind"] == "facing" else 0)]
    miss = [f"{s['no']} {s['a']} | {s['b']}" for s in r["seams"] if s.get("missing")]
    uneven = [f"{s.a}.{s.ea} {g.parts[s.a].sa(s.ea):g} | {s.b}.{s.eb} {g.parts[s.b].sa(s.eb):g}" for s in g.seams if s.kind != "turned lining" and abs(g.parts[s.a].sa(s.ea) - g.parts[s.b].sa(s.eb)) > 1e-6]
    long_ = [f"{p['name']} {p['bed']['length_mm']} x {p['bed']['width_mm']}" for p in r["pieces"] if not p["bed"]["fits"] and p.get("material") != "lining"]
    bent = []
    for n, p in g.parts.items():
        for e, E in p.edges.items():
            if p.allowance[e] >= 15:
                c = E[-1] - E[0]
                sag = np.abs((E - E[0]) @ np.array([-c[1], c[0]])).max() / np.linalg.norm(c)
                bent += [f"{n}.{e} bows {sag:.1f} mm"] if sag > .04 * np.linalg.norm(c) else []
    C = lambda bad, **k: {"pass": not bad, "problems": bad, **k}  # noqa: E731
    need = 2 * r["turn_of_cloth"][0]["thickness_mm"] if r["turn_of_cloth"] else 2.6
    tear, o = [], {**extras.STITCH, **r["options"].get("stitch", {})}
    for p in r["pieces"]:
        if len(p["holes"]):
            X = Polygon(p["outline"], p["windows"]).boundary
            d = min(X.distance(Point(x)) for x in p["holes"])
            tear += [f"{p['name']}: a hole {d:.2f} mm from the cut edge"] if d < min(need, o["edge_mm"]) - .05 else []
    empty = [f"{s.get('a', s.get('applied'))}: {s['holes']} of {s['holes'] + s['skipped']} holes" for s in r["stitches"] if s["holes"] < .8 * (s["holes"] + s["skipped"]) - 1]
    thin = [f"{t['piece']}: {t['measured_mm']} mm of {t['asked_mm']}" for t in r["turn_of_cloth"] if t["measured_mm"] is None or abs(t["measured_mm"] - t["asked_mm"]) > .6]
    loose = [f"{s['applied']}: {s['holes_below'] + s['caught']} holes hold it" for s in r["stitches"] if s.get("caught") is not None and "holes_below" in s and s["holes_below"] + s["caught"] < 4]
    lost = {s["applied"]: s["no_room_below"] for s in r["stitches"] if s.get("no_room_below")}
    tight = [f"{z['name']}: {lost[z['name']]} of its holes have no room in {z['on']}" for z in r["openings"] if z["kind"] == "welt" and lost.get(z["name"], 0) > 2]
    gaps = [f"{e}: {mm} mm open" for e, mm in (r["lining"] or {}).get("vent_gaps", []) if mm > 12]
    return {"pocket_openings": C([f"{z['name']}: {z['problem']}" for z in r["openings"] if z.get("problem")] + tight, cut=sum(bool(z["on"]) for z in r["openings"])), "lining_closes_the_vent": C(gaps), "sewn_on_pieces_are_held": C(loose), "holes_clear_of_edges": C(tear, holes=sum(len(p["holes"]) for p in r["pieces"])), "seams_have_their_holes": C(empty), "outer_layers_larger": C(thin), "no_mirrored_pieces": C(wrong_hand(g)), "seam_lengths": C(off, seams=len(r["seams"])), "same_allowance_on_both_sides": C(uneven), "notches_on_every_seam": C(miss, notches=sum(m["n"] for s in r["seams"] for m in s["marks"]),
            without=[f"{s['no']}: {s['none']}" for s in r["seams"] if s.get("none")]), "fits_the_bed": C(long_), "turned_edges_are_straight": C(bent),
            "every_piece_numbered": C([p["name"] for p in r["pieces"] if not p["number_scored"] and p.get("material") != "lining" and max(a for _, a in p["allowance"].values()) > 0])}


LAYERS = [("CUT", 1), ("CUT_INNER", 2), ("SCORE", 6), ("GUIDE_SEW", 8), ("GUIDE_GRAIN", 3), ("GUIDE_CLIP", 30), ("GUIDE_TEXT", 7), ("GUIDE_PLACE", 4)]


def _sets(r):
    """file name -> its pieces: leather and lining never share a file"""
    a = {"cut_pieces.dxf": [p for p in r["pieces"] if p["material"] == "leather"], "lining_pieces.dxf": [p for p in r["pieces"] if p["material"] == "lining"]}
    return {k: v for k, v in a.items() if v}


def write(r, out, log=print):
    for name, pieces in _sets(r).items():
        _write(pieces, os.path.join(out, name), r)
    log(f"cut_pieces: {len(r['pieces'])} pieces, {len(r['seams'])} seams, {sum(len(p['holes']) for p in r['pieces'])} holes")


def _write(pieces, path, r, gap=30.0, row=2400.0):
    """One DXF, mm, true scale: CUT and SCORE are for the laser, GUIDE_* are not. Pieces in rows, grain up the page."""
    import ezdxf
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    for n, c in LAYERS:
        doc.layers.add(n, color=c)
    m, x, y, h = doc.modelspace(), 0., 0., 0.
    m.add_text(NOTE, dxfattribs=dict(layer="GUIDE_TEXT", height=25)).set_placement((0, 40))
    hole = {**extras.STITCH, **r["options"].get("stitch", {})}["hole_mm"] / 2
    for p in pieces:
        lo, hi = p["outline"].min(0), p["outline"].max(0)
        w = hi - lo
        if x and x + w[0] > row:
            x, y, h = 0., y - h - gap, 0.
        T = lambda P: [(float(a), float(b)) for a, b in np.asarray(P) - [lo[0], hi[1]] + [x, y]]  # noqa: E731
        p["sheet_offset"] = [float(x - lo[0]), float(y - hi[1])]
        m.add_lwpolyline(T(p["outline"]), close=True, dxfattribs=dict(layer="CUT"))
        m.add_lwpolyline(T(p["sew"]), close=True, dxfattribs=dict(layer="GUIDE_SEW"))
        for z in p["windows"]:
            m.add_lwpolyline(T(z[:-1]), close=True, dxfattribs=dict(layer="CUT_INNER"))
        for s in p["score"]:
            m.add_lwpolyline(T(s), dxfattribs=dict(layer="SCORE"))
        for z in T(p["holes"]) if len(p["holes"]) else []:
            m.add_circle(z, hole, dxfattribs=dict(layer="CUT"))
        for _, runs in p["placed"]:
            for q in runs:
                m.add_lwpolyline(T(q), dxfattribs=dict(layer="GUIDE_PLACE"))
        for q in p["clip"]:
            a, u = np.asarray(q["at"]), np.asarray(q["towards"])
            m.add_lwpolyline(T([a + u, a + 8 * u]), dxfattribs=dict(layer="GUIDE_CLIP"))
        c = np.asarray(Polygon(p["sew"]).representative_point().coords[0])
        u, L = np.asarray(p["grain"], float), .3 * min(w.max(), 300)
        a, b, k = c - u * L / 2, c + u * L / 2, np.array([-u[1], u[0]])
        for q in ((a, b), (a + u * L * .12 + k * L * .06, a, a + u * L * .12 - k * L * .06)):            # arrow towards the hem: neck to tail
            m.add_lwpolyline(T(q), dxfattribs=dict(layer="GUIDE_GRAIN"))
        m.add_text(f"{p['no']} {p['name']}", dxfattribs=dict(layer="GUIDE_TEXT", height=min(8, max(3, w[0] / 14)))).set_placement(T([c + [2, 0]])[0])
        x, h = x + w[0] + gap, max(h, w[1])
    doc.saveas(path)


def read_back(out, r, tol=.05):
    """Measure the written files in folder `out`: every sewing line lies inside its cut line by the allowance asked for, and the notches of a seam sit at the same
    distance from its start on both pieces. Notches are found in the cut line itself, as its points nearest the sewing line."""
    import ezdxf
    C, S, ps, bad, n, O, I = [], [], [], [], 0, {}, {}
    for name, l in _sets(r).items():
        m = ezdxf.readfile(os.path.join(out, name)).modelspace()
        get = lambda k: [np.array([(a, b) for a, b, *_ in e.get_points()]) for e in m.query(f'LWPOLYLINE[layer=="{k}"]')]  # noqa: E731
        C, S, ps = C + get("CUT"), S + get("GUIDE_SEW"), ps + l
        I[name] = [Polygon(w) for w in get("CUT_INNER")]
        O[name] = np.array([tuple(e.dxf.center)[:2] for e in m.query('CIRCLE[layer=="CUT"]')]).reshape(-1, 2)
    if not len(C) == len(S) == len(r["pieces"]):
        return {"pass": False, "problems": [f"{len(C)} cut lines for {len(r['pieces'])} pieces"]}
    g, tips, mine = r["garment"], {}, {}
    for p, c, s in zip(ps, C, S):
        P, Q = Polygon(c), Polygon(s)
        o = O["lining_pieces.dxf" if p["material"] == "lining" else "cut_pieces.dxf"]
        k = (o > c.min(0)).all(1) & (o < c.max(0)).all(1) if len(o) else np.zeros(0, bool)
        win = [w for w in I["lining_pieces.dxf" if p["material"] == "lining" else "cut_pieces.dxf"] if P.contains(w)]
        if len(win) != len(p["windows"]) or abs(sum(w.area for w in win) - sum(Polygon(w).area for w in p["windows"])) > .5:
            bad.append(f"{p['name']}: {len(win)} windows in the file, {len(p['windows'])} planned")
        edge = {**extras.STITCH, **r["options"].get("stitch", {})}["edge_mm"]
        bad += [f"{p['name']}: a hole {w.distance(Point(x)):.2f} mm from an opening" for w in win for x in o[k] if w.distance(Point(x)) < edge - tol]
        mine[p["name"]] = o[k] - p["sheet_offset"]
        if k.sum() != len(p["holes"]) or any(not P.contains(Point(x)) for x in o[k]):
            bad.append(f"{p['name']}: {k.sum()} holes in the file, {len(p['holes'])} planned")
        if not P.is_valid or not P.buffer(.01).contains(Q):
            bad.append(f"{p['name']}: the sewing line leaves the cut line")
        off = np.asarray(p["sheet_offset"])
        part = g.parts[p["name"]]
        a_, b_ = np.roll(c, 1, 0), np.roll(c, -1, 0)
        sgn = 1 if P.exterior.is_ccw else -1
        u, v = c - a_, b_ - c
        turn = np.degrees(np.arctan2(sgn * (u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]), (u * v).sum(1)))
        tip = c[turn < -60]                                                        # sharp inward corners
        for e, E in part.edges.items():
            a, l = part.sa(e), LineString(E + off)
            d = np.array([l.distance(Point(t)) for t in tip]) if len(tip) else np.zeros(0)
            tips[p["name"], e] = sorted(l.project(Point(t)) for t, x in zip(tip, d) if a > 0 and .4 * a < x < max(.8 * a, a - NOTCH_D + .5))
            if a <= 0:
                continue
            for f in np.linspace(.1, .9, 9):
                pt, _, o = _frame(part, e, f * l.length)
                w = _ray(pt + off, o, P.exterior, 3 * a)
                if w is not None and w < a - tol and not any(abs(f * l.length - t) < NOTCH_W for t in tips[p["name"], e]) \
                        and abs(l.project(Point(pt + off + w * np.asarray(o))) - f * l.length) < 2:   # round an inward corner the ray meets the other side's cut line
                    bad.append(f"{p['name']}.{e}: {w} mm at {f:.1f} of the edge, {a:g} asked for")
                    break
    for s, q in zip(g.seams, r["seams"]):
        want = [x for m in q["marks"] for x in m["at"]]
        got = []
        for a, e, f0, f1 in ((s.a, s.ea, s.a0, s.a1), (s.b, s.eb, s.b0, s.b1)):
            L = g.parts[a].length(e)
            k = q["len_a"] / (abs(f1 - f0) * L)
            got.append(sorted(x for t in tips[a, e] if -1 < (x := (t - f0 * L) * math.copysign(k, f1 - f0)) < q["len_a"] + 1))
        for x in want:
            d = [min((abs(x - t) for t in l), default=99) for l in got]
            n += 1
            if max(d) > .6:
                bad.append(f"seam {q['no']} {q['a']} | {q['b']}: the notch at {x} mm is {d[0]:.2f} and {d[1]:.2f} mm off in the file")
    holed = {t["seam"]: t for t in r["stitches"] if "seam" in t}
    for i, s in enumerate(g.seams, 1):                       # the holes that lie on each side's sewing line sit at the same fractions of the seam
        if i not in holed:
            continue
        f = []
        for a, e, f0, f1 in ((s.a, s.ea, s.a0, s.a1), (s.b, s.eb, s.b0, s.b1)):
            l = LineString(g.parts[a].edges[e])
            x = [(l.project(Point(h), normalized=True) - f0) / (f1 - f0) for h in mine[a] if l.distance(Point(h)) < .03]
            f.append(sorted(x))
        L = holed[i]["length_mm"]
        near = [min((abs(x - y) for y in f[1]), default=9) * L for x in f[0] if 0 < x < 1]
        if sum(d < .3 for d in near) < holed[i]["holes"]:
            bad.append(f"seam {i} {s.a} | {s.b}: {sum(d < .3 for d in near)} of {holed[i]['holes']} holes meet")
    return {"pass": not bad, "problems": bad, "notch_pairs_measured": n, "holes_measured": int(sum(len(x) for x in mine.values()))}


def _flipped(n):
    return not n.endswith("_bag_back")                       # every other made piece is mirrored


def _marks(r):
    """Every notch and hole by seam, in the coordinates of the DXF, for a check by someone else: pair k on side a is sewn to pair k on side b"""
    g, off = r["garment"], {p["name"]: (np.asarray(p["sheet_offset"]), p["material"]) for p in r["pieces"]}
    box = {p["name"]: p["outline"] for p in r["pieces"]}
    held, out = {t["seam"]: t["at"] for t in r["stitches"] if "seam" in t}, []
    for i, (s, q) in enumerate(zip(g.seams, r["seams"]), 1):
        side = {}
        for k, n, e, f0, f1 in (("a", s.a, s.ea, s.a0, s.a1), ("b", s.b, s.eb, s.b0, s.b1)):
            o = off[n][0]
            side[k] = dict(piece=n, edge=e, material=off[n][1], notches=[(at(g.parts[n].edges[e], f0 + x / q["len_a"] * (f1 - f0)) + o).round(3).tolist() for m in q["marks"] for x in m["at"]],
                           holes=[(np.asarray(h[k == "b"]) + o).round(3).tolist() for h in held.get(i, [])])
        out.append(dict(seam=i, kind=s.kind, **side))
    return {"note": r["note"] + " Notch positions are on the sewing line; each V is cut in the outline square to it.", "seams": out,
            **{key: [dict(name=z["name"], piece=z["on"], outline=(z["window"] + off[z["on"]][0]).round(3).tolist(), holes=(np.array(z["holes"]).reshape(-1, 2) + off[z["on"]][0]).round(3).tolist()) for z in r["openings"] if z["on"] and z["kind"] == kind] for key, kind in (("zip_windows", "zip"), ("welt_slots", "welt"))},
            "applied": [dict(piece=t["applied"], holes=[dict(at=(np.asarray(x) + off[t["applied"]][0]).round(3).tolist(), edge=e, below=b, at_below=(np.asarray(y) + off[b][0]).round(3).tolist() if b else None, state=w)
                                                        for x, e, b, y, w in t["pairs"]]) for t in r["stitches"] if "pairs" in t],
            "placement_rule": "point on the piece `on` = (x * sx, y) + move, for a point x, y of this piece, all in DXF coordinates; layers made larger for turn of cloth don't lie flat on it",
            "placement": {n: dict(file="lining_pieces.dxf" if off[n][1] == "lining" else "cut_pieces.dxf", cut_line_box=(np.vstack([box[n].min(0), box[n].max(0)]) + off[n][0]).round(3).tolist(), on=p.spec["of"], sx=s, move=(off[p.spec["of"]][0] - off[n][0] * [s, 1]).round(3).tolist()) for n, p in g.parts.items() if p.spec.get("of") in off for s in [-1 if _flipped(n) else 1]}}


def _report(r, out):
    clean = {"note": r["note"], "checks": r["checks"], "too_long": r["too_long"], "pieces": [{k: v for k, v in p.items() if k not in ("outline", "sew", "score", "sheet_offset", "holes", "placed", "windows")} for p in r["pieces"]], "seams": r["seams"],
             **{k: r[k] for k in ("hardware", "lining", "turn_of_cloth")}, "openings": [{k: v for k, v in z.items() if k not in ("window", "ring", "tape", "holes")} for z in r["openings"]], "stitches": [{k: v for k, v in t.items() if k not in ("at", "pairs")} for t in r["stitches"]]}
    with open(os.path.join(out, "cut_pieces.json"), "w") as f:
        json.dump(clean, f, indent=1, default=float)
    with open(os.path.join(out, "marks.json"), "w") as f:
        json.dump(_marks(r), f)
    with open(os.path.join(out, "net_job.json"), "w") as f:
        json.dump(r["job"], f)


def laser_job(r, material="leather", thick=1.3):
    """The same pieces as a job for `cad laser_p3` (nesting, kerf, cut order). Marked test_only, so that verb never releases it for cutting."""
    b = {**BED, **r["options"].get("bed", {})}
    parts = []
    d = {**extras.STITCH, **r["options"].get("stitch", {})}["hole_mm"]
    for p in r["pieces"]:
        if p["material"] != "leather":
            continue
        t = math.radians(p["bed"]["tilt_deg"])               # bed_fit turns the bed's long side by this from the grain: turn the piece back
        R = np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]])
        f = lambda P: np.round(np.asarray(P) @ R, 4).tolist()  # noqa: E731
        parts.append({"name": p["name"], "outline": f(p["outline"]), "holes": [{"circle": [*x, d / 2]} for x in (f(p["holes"]) if len(p["holes"]) else [])] + [{"path": f(z[:-1]), "closed": True} for z in p["windows"]], "score": [{"path": f(s), "closed": False} for s in p["score"]], "grain": "along" if (abs(p["grain"][0]) > .5) == (p["bed"]["grain_along"] == "length") else "across"})
    return {"material": material, "thickness_mm": thick, "test_only": True, "sheet": {"w_mm": b["w_mm"], "h_mm": b["h_mm"], "grain": "x", "margin_mm": b["margin_mm"]}, "parts": parts}


def cut_verb(job, out, log=print, **over):
    """`phlasma garment cut_pieces JOB --out DIR`: cut_pieces.dxf, cut_pieces.json, net_job.json (for the drape and the sewing check), laser_job.json"""
    r = cut_pieces(job, out, log, **over)
    with open(os.path.join(out, "laser_job.json"), "w") as f:
        json.dump(laser_job(r, thick=float(job.get("sim", {}).get("thick", .0013)) * 1000), f)
    return {"outputs": {k: os.path.join(out, v) for k, v in (("dxf", "cut_pieces.dxf"), ("report", "cut_pieces.json"), ("net_job", "net_job.json"), ("laser_job", "laser_job.json"))},
            "checks": r["checks"], "metrics": {"pieces": len(r["pieces"]), "seams": len(r["seams"]), "moved": {n: v.get("moved") for n, v in r["too_long"].items()}}}
