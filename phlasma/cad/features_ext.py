"""Feature history, part two: what features.py calls for arc outlines, tilted sketches, drafted extrudes, lofts, revolves, and fillets or chamfers on named edges.

  sketch   "arcs": {name: [centre, start, end]} (counter-clockwise), usable in any outline. "plane": {"origin": [x, y, z], "normal": [..], "x": [..]} puts the sketch on a tilted plane;
           x is the sketch's own x direction and must lie in the plane, because a normal alone leaves the sketch free to spin.
           "ellipses": {name: [centre, half axis, half axis, turn in degrees]} is an outline by itself ("outer": [name]), "ellipse_arcs": {name: [ellipse, start, end]} (counter-clockwise) part of one.
           Both for extrude and revolve. They cannot be drafted, lofted or swept, and no edge can be named from them: an offset ellipse is no ellipse.
  extrude  "draft_deg": a: every side leans in by a degrees going away from the sketch (a negative angle leans out).
  revolve  {"sketch", "outer", "axis": a line of the sketch, "angle_deg": 360, "mode"}: counter-clockwise seen from the far end of the axis line.
  loft     {"sections": [{"sketch", "outer"} or {"sketch", "circle"}, ...], "mode"}: flat (ruled) sides between parallel sketches. Line k of one outline meets line k of the next.
  fillet / chamfer   "edges": [{"of": feature, "cap": "start"|"end", "lines"|"arcs"|"circles": [names]}, {"of": feature, "side": [points]}], with "r" or "d".
           {"of": feature, "meets": feature} is every edge where the surfaces of those two meet (a boss on a plate, a hole through a curved wall), which no sketch draws.
           {"at": [x, y, z]} is the one edge that runs through this point (1e-3), as `left` in the history names it; an edge that goes on smoothly into the next takes that along.
           "cap" is the sketch plane (start) or the far face (end) of that extrude. "side" is the edge a sketch point sweeps. With "hole": feature the names are taken from that feature's sketch
           instead: the rim a hole leaves in the cap. An edge is found again from its sketch, so it cannot drift to another one; if it is no longer on the body the rebuild stops.

Each solid is compared with a volume worked out without the kernel (Green's theorem over the lines and arcs, Pappus for a revolve, the prismatoid rule for a loft, the offset-area polynomial for
a draft). A shape outside those closed forms is refused, never built unchecked."""
import math

import numpy as np

from .constraints import SketchError


class ExtError(ValueError):
    pass


def sketch_plane(spec, num):
    """{"origin", "normal", "x"} -> build123d Plane"""
    from build123d import Plane
    odd = sorted(set(spec) - {"origin", "normal", "x"})
    gone = sorted({"origin", "normal", "x"} - set(spec))
    if odd or gone:
        raise ExtError(f"a tilted plane needs origin, normal and x: unknown {odd}, missing {gone}")
    o, n, x = (np.array([num(v) for v in spec[k]], float) for k in ("origin", "normal", "x"))
    if any(v.shape != (3,) for v in (o, n, x)) or np.linalg.norm(n) < 1e-12 or np.linalg.norm(x) < 1e-12:
        raise ExtError("plane origin, normal and x are three numbers each, normal and x not zero")
    n, x = n / np.linalg.norm(n), x / np.linalg.norm(x)
    if abs(n @ x) > 1e-6:
        raise ExtError(f"plane x is {abs(90 - math.degrees(math.acos(max(-1, min(1, n @ x))))):.4f} degrees out of the plane: it must be at right angles to the normal")
    return Plane(origin=tuple(o), x_dir=tuple(x - (n @ x) * n), z_dir=tuple(n))


# ------------------------------------------------------------------------------------------------ outlines of lines and arcs
def chain(s, names, curves=False):
    """[("line", p, q), ("arc", centre, r, start angle, signed sweep, p, q) or, with curves, ("ellipse", centre, rx, ry, turn, start, signed sweep, p, q)] round a closed outline, counter-clockwise"""
    for n in names:
        if n not in s.lines and n not in s.arcs and n not in s.ellipses and n not in s.ellipse_arcs:
            raise ExtError(f"the sketch has no line or arc {n!r}")
    if any(n in s.ellipses for n in names) and len(names) > 1:
        raise ExtError("a whole ellipse is an outline by itself; to join it to lines use ellipse_arcs")
    if any(n in s.ellipses or n in s.ellipse_arcs for n in names) and not curves:
        raise ExtError("an ellipse can be extruded or turned, and nothing else yet: an offset ellipse is no ellipse")
    if names[0] in s.ellipses:
        p = s.ellipse_points(names[0], 1)
        return [("ellipse", *s.ellipse_geom(names[0]), p[0], p[0])]
    out = []
    for n, rev, a, b in s.chain(names):
        p, q = s.get(a), s.get(b)
        if n in s.ellipse_arcs:
            c, rx, ry, w, a0, sw = s.ellipse_geom(n)
            if sw < 1e-9:
                raise ExtError(f"ellipse arc {n!r} has no length")
            out.append(("ellipse", c, rx, ry, w, a0 + sw, -sw, p, q) if rev else ("ellipse", c, rx, ry, w, a0, sw, p, q))
            continue
        if n in s.lines:
            out.append(("line", p, q))
            continue
        c, r, a0, a1 = s.arc_geom(n)
        a0, sw = math.radians(a0), math.radians((a1 - a0) % 360.0)
        if sw < 1e-9 or r < 1e-12:
            raise ExtError(f"arc {n!r} has no length")
        out.append(("arc", c, r, a0 + sw, -sw, p, q) if rev else ("arc", c, r, a0, sw, p, q))
    ring = _ring(s, names)
    if not ring.is_simple or abs(moments(out)[0]) < 1e-12 * max(1e-12, ring.length) ** 2:
        raise ExtError(f"the outline {list(names)} crosses itself or encloses nothing")
    return out if moments(out)[0] > 0 else [_flip(g) for g in out[::-1]]


def _ring(s, names):
    from shapely.geometry import LinearRing
    return LinearRing(s.loop(list(names)))


def _flip(g):
    if g[0] == "ellipse":
        return (*g[:5], g[5] + g[6], -g[6], g[8], g[7])
    return ("line", g[2], g[1]) if g[0] == "line" else ("arc", g[1], g[2], g[3] + g[4], -g[4], g[6], g[5])


def moments(segs):
    """(area, integral of x, integral of y) of the region inside, exactly, by Green's theorem; positive when the outline runs counter-clockwise"""
    A = X = Y = 0.0
    for g in segs:
        if g[0] == "line":
            (x0, y0), (x1, y1) = g[1:]
            A += (x0 * y1 - x1 * y0) / 2
            X += (y1 - y0) * (x0 * x0 + x0 * x1 + x1 * x1) / 6
            Y -= (x1 - x0) * (y0 * y0 + y0 * y1 + y1 * y1) / 6
            continue
        if g[0] == "ellipse":          # x = cx + P cos t + Q sin t, y likewise; the three integrals of products of sines and cosines over the sweep
            (cx, cy), rx, ry, w, a, sw = g[1:7]
            b = a + sw
            P, Q, R, S = rx * math.cos(w), -ry * math.sin(w), rx * math.sin(w), ry * math.cos(w)
            x, y = np.array([cx, P, Q]), np.array([cy, R, S])
            dx, dy = np.array([0, Q, -P]), np.array([0, S, -R])          # derivative in t, on the same basis 1, cos, sin
            sa, sb, ca, cb = math.sin(a), math.sin(b), math.cos(a), math.cos(b)
            c1, s1, c2, s2, sc = sb - sa, ca - cb, sw / 2 + (sb * cb - sa * ca) / 2, sw / 2 - (sb * cb - sa * ca) / 2, (sb * sb - sa * sa) / 2
            two = np.array([[sw, c1, s1], [c1, c2, sc], [s1, sc, s2]])
            c3, s3, c2s, cs2 = (sb - sb ** 3 / 3) - (sa - sa ** 3 / 3), (ca - ca ** 3 / 3) - (cb - cb ** 3 / 3), (ca ** 3 - cb ** 3) / 3, (sb ** 3 - sa ** 3) / 3
            three = np.array([two, [[c1, c2, sc], [c2, c3, c2s], [sc, c2s, cs2]], [[s1, sc, s2], [sc, c2s, cs2], [s2, cs2, s3]]])
            A += float(x @ two @ dy - y @ two @ dx) / 2
            X += float(np.einsum("ijk,i,j,k", three, x, x, dy)) / 2
            Y -= float(np.einsum("ijk,i,j,k", three, y, y, dx)) / 2
            continue
        (cx, cy), r, a, w = g[1:5]
        b = a + w
        ds, dc, d2 = math.sin(b) - math.sin(a), math.cos(b) - math.cos(a), (math.sin(2 * b) - math.sin(2 * a)) / 4
        A += (r * r * w + cx * r * ds - cy * r * dc) / 2
        X += r / 2 * (cx * cx * ds + 2 * cx * r * (w / 2 + d2) + r * r * (ds - (math.sin(b) ** 3 - math.sin(a) ** 3) / 3))
        Y += r / 2 * (-cy * cy * dc + 2 * cy * r * (w / 2 - d2) + r * r * (-dc + (math.cos(b) ** 3 - math.cos(a) ** 3) / 3))
    return A, X, Y


def face(segs):
    """the exact planar face in the sketch's own coordinates"""
    from build123d import Edge, Face, Wire
    E = []
    for g in segs:
        if g[0] == "line":
            E.append(Edge.make_line((*g[1], 0), (*g[2], 0)))
        elif g[0] == "ellipse":
            E.append(_ellipse_edge(*g[1:7]))
        else:
            m = g[3] + g[4] / 2
            E.append(Edge.make_three_point_arc((*g[5], 0), (g[1][0] + g[2] * math.cos(m), g[1][1] + g[2] * math.sin(m), 0), (*g[6], 0)))
    return Face(Wire(E))


def _ellipse_edge(c, rx, ry, w, a, sw):
    """OpenCascade wants the long axis first, so a tall ellipse is a wide one turned a quarter and started a quarter earlier"""
    from build123d import Edge
    from ._occ import occ
    gp = occ("gp")
    if rx < ry:
        rx, ry, w, a = ry, rx, w + math.pi / 2, a - math.pi / 2
    e = gp.gp_Elips(gp.gp_Ax2(gp.gp_Pnt(*c, 0), gp.gp_Dir(0, 0, 1), gp.gp_Dir(math.cos(w), math.sin(w), 0)), rx, ry)
    lo, hi = sorted((a, a + sw))
    mk = occ("BRepBuilderAPI").BRepBuilderAPI_MakeEdge
    return Edge(mk(e).Edge() if hi - lo > 2 * math.pi - 1e-9 else mk(e, lo, hi).Edge())


def _same(solid, want, what):
    if solid is None or not solid.is_valid or abs(solid.volume - want) > 1e-6 * abs(want):
        raise ExtError(f"{what}: the kernel made {solid.volume if solid is not None else 0:.6g} mm3, by hand it is {want:.6g}")
    return solid


# ------------------------------------------------------------------------------------------------ draft
def drafted(segs, h, deg):
    """(solid, volume): the outline extruded h with sides leaning in by deg. Area at depth d is A - P d + K d^2, with K the sum of tan(turn / 2) at corners and sweep / 2 on arcs."""
    from build123d import Solid, extrude
    if not 0 < abs(deg) < 89:
        raise ExtError(f"draft_deg must be between 0 and 89 either way, got {deg}")
    if len(segs) == 1:                                   # a circle: (centre, r)
        (c, r), e = segs[0], h * math.tan(math.radians(deg))
        if r - e <= 1e-9 * r:
            raise ExtError(f"draft: the sides of a radius {r:g} circle meet before {h:g}")
        from build123d import Location
        v = math.pi * h / 3 * (r * r + r * (r - e) + (r - e) ** 2)
        return _same(Solid.make_cone(r, r - e, h).moved(Location((*c, 0))), v, "draft"), v
    from shapely.geometry import Polygon
    t = math.tan(math.radians(deg))
    A, K, P = moments(segs)[0], 0.0, 0.0
    for k, g in enumerate(segs):
        n = segs[(k + 1) % len(segs)]
        turn = math.atan2(_cross(_dir(g, 1), _dir(n, 0)), sum(a * b for a, b in zip(_dir(g, 1), _dir(n, 0))))
        if "arc" in (g[0], n[0]) and abs(turn) > 1e-6:
            from .sweep_ext import leaned
            return leaned(segs, h, deg)          # a sharp corner at an arc: its path up the side is no straight line, and has its own closed form
        K += math.tan(turn / 2) + (g[4] / 2 if g[0] == "arc" else 0.0)
        P += math.dist(g[1], g[2]) if g[0] == "line" else g[2] * abs(g[4])
    d = h * t
    end = A - P * d + K * d * d
    pts = [p for g in segs for p in _points(g)]
    off = Polygon(pts).buffer(-d, join_style=2, mitre_limit=1e6)
    if off.geom_type != "Polygon" or off.is_empty or end <= 0 or abs(off.area - end) > 1e-3 * A:
        raise ExtError(f"draft: at {deg:g} degrees the sides meet before the full {h:g}, so that shape does not exist")
    v = h * (A - P * d / 2 + K * d * d / 3)
    return _same(extrude(face(segs), amount=h, dir=(0, 0, 1), taper=deg), v, "draft"), v


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _dir(g, end):
    """unit direction of travel at the start (0) or end (1) of a segment"""
    if g[0] == "line":
        L = math.dist(g[1], g[2])
        return (g[2][0] - g[1][0]) / L, (g[2][1] - g[1][1]) / L
    a, s = g[3] + (g[4] if end else 0.0), math.copysign(1.0, g[4])
    return -s * math.sin(a), s * math.cos(a)


def _points(g, n=64):
    if g[0] == "line":
        return [g[1]]
    if g[0] == "ellipse":
        (cx, cy), rx, ry, w, a, sw = g[1:7]
        c, s = math.cos(w), math.sin(w)
        return [(cx + rx * math.cos(t) * c - ry * math.sin(t) * s, cy + rx * math.cos(t) * s + ry * math.sin(t) * c) for t in (a + sw * i / n for i in range(n))]
    return [(g[1][0] + g[2] * math.cos(g[3] + g[4] * i / n), g[1][1] + g[2] * math.sin(g[3] + g[4] * i / n)) for i in range(n)]


# ------------------------------------------------------------------------------------------------ revolve and loft
def revolved(s, outer, axis, deg):
    """(solid in sketch coordinates, volume): Pappus, angle x integral of the distance to the axis"""
    from build123d import Axis, Solid
    if axis not in s.lines:
        raise ExtError(f"revolve: the sketch has no line {axis!r} to turn about")
    if not 0 < deg <= 360:
        raise ExtError(f"revolve: angle_deg must be over 0 and at most 360, got {deg}")
    segs = chain(s, outer, True)
    (px, py), (qx, qy) = (s.get(p) for p in s.lines[axis])
    L = math.hypot(qx - px, qy - py)
    u = ((qx - px) / L, (qy - py) / L)
    d = [u[0] * (y - py) - u[1] * (x - px) for g in segs for x, y in _points(g, 256)]
    if min(d) < -1e-7 * L and max(d) > 1e-7 * L:
        raise ExtError(f"revolve: the outline lies on both sides of {axis!r} ({min(d):.4g} to {max(d):.4g}), so the solid would run through itself")
    A, X, Y = moments(segs)
    v = math.radians(deg) * abs(u[0] * (Y - py * A) - u[1] * (X - px * A))
    return _same(Solid.revolve(face(segs), deg, Axis((px, py, 0), (*u, 0))), v, "revolve"), v


def lofted(sections):
    """sections: [(Plane, [corner, ...] or (centre, r))]. Ruled between parallel planes; the prismatoid rule h / 6 (A0 + 4 Am + A1) is exact for both kinds"""
    from build123d import Edge, Solid, Wire
    if len(sections) < 2:
        raise ExtError("loft: at least two sections")
    z = np.array(tuple(sections[0][0].z_dir))
    wires, rows = [], []
    for pl, g in sections:
        if np.linalg.norm(np.cross(z, np.array(tuple(pl.z_dir)))) > 1e-9:
            raise ExtError("loft: the sections must lie on parallel planes")
        o, x, y = (np.array(tuple(v)) for v in (pl.origin, pl.x_dir, pl.y_dir))
        if isinstance(g, tuple):
            c = o + g[0][0] * x + g[0][1] * y
            rows.append(("circle", c, g[1]))
            wires.append(Wire([Edge.make_circle(g[1]).moved(type(pl)(origin=tuple(c), x_dir=tuple(x), z_dir=tuple(pl.z_dir)).location)]))
        else:
            P = [o + a * x + b * y for a, b in g]
            rows.append(("lines", P, None))
            wires.append(Wire.make_polygon([tuple(p) for p in P], close=True))
    area = lambda P: float(sum(np.cross(a, b) for a, b in zip(P, P[1:] + P[:1])) @ z) / 2
    v = 0.0
    at = [float((r[1] if r[0] == "circle" else r[1][0]) @ z) for r in rows]
    for a, b, h in zip(rows, rows[1:], np.diff(at)):
        if abs(h) < 1e-9 or h * (at[1] - at[0]) < 0:
            raise ExtError("loft: each section must be further along than the one before")
        if a[0] != b[0]:
            raise ExtError("loft: a circle and a straight-sided outline have no one-to-one sides; use the same kind for both")
        if a[0] == "circle":
            v += abs(h) * math.pi / 3 * (a[2] ** 2 + a[2] * b[2] + b[2] ** 2)
            continue
        if len(a[1]) != len(b[1]):
            raise ExtError(f"loft: the outlines have {len(a[1])} and {len(b[1])} corners; each line needs its partner")
        A0, A1, Am = area(a[1]), area(b[1]), area([(p + q) / 2 for p, q in zip(a[1], b[1])])
        if A0 * A1 <= 0:
            raise ExtError("loft: the two outlines run opposite ways round; list both in the same direction")
        m = _shapely([(p + q) / 2 for p, q in zip(a[1], b[1])], z)
        if not m.is_valid or abs(Am) < .25 * min(abs(A0), abs(A1)):
            raise ExtError("loft: the sides cross between the sections: line k of one outline must face line k of the next, so start both at matching corners")
        v += abs(h) / 6 * abs(A0 + 4 * Am + A1)
    return _same((getattr(Solid, "loft", None) or Solid.make_loft)(wires, ruled=True), v, "loft (do the outlines start at matching corners?)"), v


def _shapely(P, z):
    from shapely.geometry import Polygon
    x = np.cross(z, [1.0, 0, 0] if abs(z[0]) < .9 else [0, 1.0, 0])
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    return Polygon([(p @ x, p @ y) for p in P])


# ------------------------------------------------------------------------------------------------ edges by name
def _one_arc(hits, solid):
    """the edges of `hits` that nobody would call different ones: a round wall's seam is no edge at all, and where the seam cuts a circle in two the halves are one. Else None"""
    from ._occ import occ
    T = occ("BRep").BRep_Tool
    real = [(k, e) for k, e in hits if not any(T.IsClosed_s(e.wrapped, f.wrapped) for f in solid.faces() if any(e.wrapped.IsSame(x.wrapped) for x in f.edges()))]
    if not real or any(e.geom_type.name != "CIRCLE" for _, e in real):
        return [real[0][0]] if len(real) == 1 else None
    at = [(*tuple(e.arc_center), e.radius) for _, e in real]
    return [k for k, _ in real] if max(math.dist(a, at[0]) for a in at) < 1e-6 else None


def named_edges(solid, specs, made):
    """edges of the body that lie on the curves the names stand for. made: {feature: {"sketch", "plane", "z0", "depth", "draft"}}"""
    got, seen = [], set()
    bb = solid.bounding_box()
    tol = 1e-6 * max(bb.size.X, bb.size.Y, bb.size.Z) + 1e-7
    E = [(e, [np.array(tuple(e.position_at(t))) for t in (0, .25, .5, .75, 1)]) for e in solid.edges()]
    for q in specs:
        if not isinstance(q, dict):
            raise ExtError("edges is 'vertical', 'all', or a list of {of, cap, lines|arcs|circles} / {of, side} / {of, meets} / {at}")
        if "at" in q:          # a point on one edge, as `left` in the history names it
            try:
                p = np.array([float(v) for v in q["at"]])
            except (TypeError, ValueError):
                p = np.zeros(0)
            if set(q) != {"at"} or p.shape != (3,) or not np.isfinite(p).all():
                raise ExtError(f"edge {q}: 'at' is a point [x, y, z] in numbers, and stands alone")
            from .skin_ext import gap
            hits = [k for k, (e, _) in enumerate(E) if gap(p, e)[0] < 1e-3]
            one = _one_arc([(k, E[k][0]) for k in hits], solid) if len(hits) > 1 else None
            hits = one or hits
            if len(hits) != 1 and not one:
                raise ExtError(f"edge {q}: " + ("no edge of the body passes there" if not hits else f"{len(hits)} edges meet there: give a point further along the one that is meant"))
            got += [E[k][0] for k in hits if k not in seen]
            seen |= set(hits)
            continue
        if "meets" in q:
            if set(q) != {"of", "meets"}:
                raise ExtError(f"edge {q}: 'meets' goes with 'of' and nothing else")
            bodies = []
            for k in ("of", "meets"):
                if "tool" not in made.get(q[k], {}):
                    raise ExtError(f"no earlier solid feature named {q[k]!r} to take an edge from")
                bodies.append(made[q[k]]["tool"])
            from .edges_ext import meeting
            on = meeting(solid, *bodies)
            hits = [k for k, (e, _) in enumerate(E) if any(e.wrapped.IsSame(x.wrapped) for x in on)]
            if not hits:
                raise ExtError(f"edge {q['of']} meets {q['meets']}: the two share no edge on the body")
            got += [E[k][0] for k in hits if k not in seen]
            seen |= set(hits)
            continue
        odd = sorted(set(q) - {"of", "cap", "side", "lines", "arcs", "circles", "hole"})
        if odd or ("cap" in q) == ("side" in q):
            raise ExtError(f"edge {q}: " + (f"unknown keys {odd}" if odd else "give either cap or side"))
        for name, dist in _curves(q, made):
            hits = [(k, e) for k, (e, pts) in enumerate(E) if all(dist(p) <= tol for p in pts)]
            if not hits:
                raise ExtError(f"edge {name}: no edge of the body lies there any more, or it never did")
            got += [e for k, e in hits if k not in seen]
            seen |= {k for k, _ in hits}
    if not got:
        raise ExtError("no edge named")
    return got


def _feature(name, made):
    if name not in made or "sketch" not in made[name]:
        raise ExtError(f"no earlier extrude or hole named {name!r} to take an edge from")
    return made[name]


def _curves(q, made):
    f = _feature(q.get("of"), made)
    src = _feature(q["hole"], made) if "hole" in q else f
    s, pl = src["sketch"], src["plane"]
    o, x, y, n = (np.array(tuple(v)) for v in (pl.origin, pl.x_dir, pl.y_dir, pl.z_dir))
    if f.get("draft") and ("side" in q or q.get("cap") == "end"):
        raise ExtError(f"edge of {q['of']!r}: a drafted extrude keeps only its start edges where the sketch is; those at the end are not named yet")
    fo, fn = np.array(tuple(f["plane"].origin)), np.array(tuple(f["plane"].z_dir))
    out = []
    if "side" in q:
        a, b = f["z0"], f["z0"] + f["depth"]
        for p in q["side"]:
            if p not in s.pts:
                raise ExtError(f"edge side {p!r}: the sketch has no such point")
            c = o + s.get(p)[0] * x + s.get(p)[1] * y
            out.append((f"{q['of']} side {p}", _segment(c + a * n, c + b * n)))
        return out
    if q["cap"] not in ("start", "end"):
        raise ExtError(f"edge cap must be 'start' or 'end', got {q['cap']!r}")
    if np.linalg.norm(np.cross(n, fn)) > 1e-9:
        raise ExtError(f"edge of {q['of']!r} cut by {q['hole']!r}: the hole does not meet that face squarely, so its rim is not a circle")
    lift = ((fo + (f["z0"] + (f["depth"] if q["cap"] == "end" else 0.0)) * fn - o) @ n) * n            # from the sketch plane onto the cap
    at = lambda p: o + p[0] * x + p[1] * y + lift
    for kind in ("lines", "arcs", "circles"):
        for name in q.get(kind, []):
            if name not in getattr(s, kind):
                raise ExtError(f"edge {name!r}: the sketch has no such {kind[:-1]}")
            label = f"{q.get('hole') or q['of']} {name} at the {q['cap']} of {q['of']}"
            if kind == "lines":
                a, b = (at(s.get(p)) for p in s.lines[name])
                out.append((label, _segment(a, b)))
            else:
                c, r = (s.get(s.circles[name][0]), s.r(name)) if kind == "circles" else s.arc_geom(name)[:2]
                a0, sw = (0.0, 360.0) if kind == "circles" else (s.arc_geom(name)[2], (s.arc_geom(name)[3] - s.arc_geom(name)[2]) % 360.0)
                out.append((label, _round(at(c), x, y, n, r, math.radians(a0), math.radians(sw))))
    if not out:
        raise ExtError(f"edge {q}: name its lines, arcs or circles")
    return out


def _segment(a, b):
    L = np.linalg.norm(b - a)
    u = (b - a) / L
    return lambda p: float(np.linalg.norm(p - a - np.clip((p - a) @ u, 0, L) * u))


def _round(c, x, y, n, r, a0, sw):
    def dist(p):
        d = p - c
        a = (math.atan2(d @ y, d @ x) - a0) % (2 * math.pi)
        if a > sw and min(a - sw, 2 * math.pi - a) * r > 1e-6 * r + 1e-7:
            return math.inf
        return math.hypot(math.hypot(d @ x, d @ y) - r, d @ n)
    return dist


def dress(solid, kind, edges, size):
    """fillet or chamfer these edges; the body must stay one valid solid and must change"""
    from build123d import chamfer, fillet
    if size <= 0:
        raise ExtError(f"{kind} size must be positive, got {size}")
    try:
        new = fillet(edges, size) if kind == "fillet" else chamfer(edges, size)
    except Exception as e:          # OpenCascade refuses a size the faces beside the edge have no room for
        raise ExtError(f"{kind} {size:g} failed ({str(e)[:80]})")
    if not new.is_valid or len(new.solids()) != len(solid.solids()) or abs(new.volume - solid.volume) < 1e-12 * solid.volume:
        raise ExtError(f"{kind} {size:g}: the result is broken or nothing changed")
    return new


__all__ = ["ExtError", "SketchError", "chain", "drafted", "dress", "face", "lofted", "moments", "named_edges", "revolved", "sketch_plane"]
