"""A run of features repeated or mirrored as one thing, for features.py: a post with its bore and the fillet at its foot.

  pattern_group   {"of": [features], "count": n, "step": [x, y, z]}   or   {"of": [...], "count": n, "axis": "z", "at": [x, y, z], "angle_deg": 360} (360 is shared out, less is the total span)
  mirror          {"of": [features] | "all", "plane": "x"|"y"|"z", "at": h}: across the plane square to that axis at h. "all" mirrors the whole body and joins the two halves

What the group did is taken from the body itself: the metal it added and the metal it took away, between the body before its first feature and after its last. So a group may hold fillets, drafts, shells
or anything else. Each copy must change the body by exactly as much as the original did ("uneven": true allows less, never nothing), and points just inside and outside the original's metal
must be metal or not in the same way at the copy."""
import math

import numpy as np

from .features_ext import ExtError
from .volume import volume, volume_change


def _vol(x):
    """by volume.py: the kernel's quick integral is off by 1e-5 and more on leaning curved walls, which would read as a copy that differs"""
    return sum(volume(s)[0] for s in _list(x))


def _list(x):
    return [] if x is None else list(x.solids()) if hasattr(x, "solids") else [s for y in x for s in y.solids()]


def runs(ids, snaps):
    """[(added solids, removed solids)] of each unbroken run of these features, in the order they were built"""
    order = [s[0] for s in snaps]
    lost = [i for i in ids if i not in order]
    if lost or not ids or len(set(ids)) != len(ids):
        raise ExtError(f"no earlier solid features named {lost}" if lost else "of: name at least one feature, each once")
    at, out = sorted(order.index(i) for i in ids), []
    for i in at:
        if out and out[-1][1] == i - 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    res = []
    for a, b in out:
        was, now = snaps[a][1], snaps[b][2]
        if was is None:
            raise ExtError(f"the group holds the first body {order[a]!r}; repeat features that stand on it, or mirror 'all'")
        res.append((_list(now - was), _list(was - now)))
    return res


def moves(f, a):
    """[(name, function on shapes, function on points)] for every copy"""
    from build123d import Axis, Plane, Pos, Rot
    if f["type"] == "mirror":
        d, h = np.array(a.axis("plane", signed=False), float), a.num("at") if "at" in f else 0.0
        pl = Plane(origin=tuple(d * h), z_dir=tuple(d))
        return [("the mirror image", lambda s: s.mirror(pl), lambda p: p - 2 * ((p @ d) - h) * d)]
    n = a.count("count")
    if n < 2:
        a.fail("count is the number in all, the original included: at least 2")
    if ("step" in f) == ("axis" in f):
        a.fail("give step (a row) or axis, at and angle_deg (a circle)")
    if "step" in f:
        v = np.array(a.vec("step"))
        if np.linalg.norm(v) < 1e-9:
            a.fail("step must not be zero")
        return [(f"copy {i + 1}", lambda s, i=i: s.moved(Pos(*(v * i))), lambda p, i=i: p + v * i) for i in range(1, n)]
    o, k, span = np.array(a.vec("at")), np.array(a.axis(signed=False), float), a.num("angle_deg") if "angle_deg" in f else 360.0
    if not 0 < abs(span) <= 360:
        a.fail("angle_deg must be over 0 and at most 360, either way")
    step = span / n if abs(span) == 360 else span / (n - 1)
    ax = Axis(tuple(o), tuple(k))

    def spin(p, w):
        q = p - o
        return o + q * math.cos(w) + np.cross(k, q) * math.sin(w) + k * (k @ q) * (1 - math.cos(w))
    return [(f"copy {i + 1}", lambda s, i=i: s.rotate(ax, step * i), lambda p, i=i: spin(p, math.radians(step * i))) for i in range(1, n)]


def _marks(solids, body, inside):
    """points near the walls of these solids, each with whether the body has metal there"""
    from .skin_ext import samples
    e = 1e-3 * max(1e-3, body.bounding_box().diagonal)
    P = [p + n * s * e for g in solids for f in g.faces() for p, n in samples(f, 1) for s in (1, -1)]
    return [(p, inside(p)) for p in P[:400]]


def repeat(solid, f, a, snaps):
    """(body, history fields)"""
    from .part_check import Inside
    was = Inside(solid)
    if f.get("of") == "all":
        if f["type"] != "mirror":
            a.fail("of: 'all' works for mirror; a pattern needs the names of the features")
        (_, go, to), v0 = moves(f, a)[0], solid.volume
        new = solid + go(solid)
        got = _list(new)
        v = sum(s.volume for s in got)
        if len(got) != 1 or not got[0].is_valid or v <= v0 * (1 + 1e-9) or v > 2 * v0 * (1 + 1e-9):
            a.fail(f"the mirror image joins to {len(got)} bodies of {v:.6g} mm3 in all, from {v0:.6g}: it must touch the body and add to it")
        new, now = got[0], Inside(got[0])
        for p, m in _marks([solid], solid, was):
            if now(p) != now(to(p)) or m and not now(p):
                a.fail(f"the joined body is not symmetric at {[round(float(x), 2) for x in p]}")
        return new, {"copies": 2}
    of = f.get("of")
    if not isinstance(of, (list, tuple)):
        a.fail("of must be a list of feature names")
    parts, new, each = runs(list(of), snaps), solid, []
    want = [(_vol(x), _vol(y)) for x, y in parts]
    marks = _marks([s for x, y in parts for s in x + y], solid, was)
    M = moves(f, a)
    for name, go, _ in M:
        for (add, cut), (va, vc) in zip(parts, want):
            for tools, v, sign in ((add, va, 1), (cut, vc, -1)):
                if not tools:
                    continue
                old = new
                new = new + [go(s) for s in tools] if sign > 0 else new - [go(s) for s in tools]
                new = new if hasattr(new, "solids") else _one(new)
                did = volume_change(old, new)[0] * sign
                each.append(did / v)
                if did < 1e-6 * v or not f.get("uneven") and abs(did - v) > 1e-4 * v + 1e-6:          # the kernel trims a curved joint to about 1 um, 3e-5 of a blade on a domed disc; plain patterns allow 1e-3
                    a.fail(f"{name} {'adds' if sign > 0 else 'removes'} " + ("nothing" if did < 1e-6 * v else f"{did:.3f} mm3") + f" where the original {'added' if sign > 0 else 'removed'} {v:.3f}: "
                           "it misses or runs off the body, or overlaps another copy (uneven: true allows copies that differ, never one that does nothing)")
    got = _list(new)
    if len(got) != 1 or not got[0].is_valid:
        a.fail(f"the copies leave {len(got)} separate bodies")
    if not f.get("uneven"):
        now = Inside(got[0])
        for name, _, to in M:
            for p, m in marks:
                if now(to(p)) != m:
                    a.fail(f"{name} differs from the original at {[round(float(x), 2) for x in to(p)]}")
    return got[0], {"copies": len(M) + 1, "points_checked": 0 if f.get("uneven") else len(marks) * len(M)}


def _one(x):
    from build123d import Compound
    return Compound(list(x))
