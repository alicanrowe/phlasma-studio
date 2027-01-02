"""Solids made by carrying or joining outlines, for features.py: `sweep`, the smooth `loft`, and the drafted extrude whose outline has sharp corners at arcs.

  sweep   {"sketch": s, "outer": [...] or "circle": c, "path": P, "corner": "mitre", "mode"}. P is {"sketch": s2, "along": [lines and arcs, in order]} or {"points": [[x, y, z], [x, y, z, r], ...]},
          where r bends the corner at that point. The profile's plane must be square to the path where it starts; the profile need not sit on the path. A corner that is neither bent nor an arc's
          smooth end is refused unless "corner" says "mitre". The profile does not turn about the path by itself: it is carried round each bend rigidly.
  extrude "draft_deg": {"*": 2, "l3": 30} leans single sides by their own angle ("*" is the rest; 0 when it is not given).
  loft    with "smooth": true. Sections as in the ruled loft, but a circle may face an outline: it is divided where the outline's corners point, seen from the circle's centre. Lines may face arcs.
          "tangent": ["start", "end"] makes the surface leave those ends square to their plane, so that it runs on from a prism without a kink; "pull" (1) is how far that holds. Without it an end is
          free. Between sections the surface is a cubic in the height, equal to every section where it passes it.

Made from exact pieces (extrudes, revolves, rational Bezier patches), never by OpenCascade's pipe or through-sections, which answer some of these with a wrong solid. Each result is compared with a
volume worked out without the kernel: profile area times the length the profile's centroid travels for a sweep (Pappus; a mitre changes nothing, what one leg loses the other gains), Green's theorem on
the patches for a loft, whose level sections are measured as well, and the area of the exactly offset outline integrated over the height for a draft."""
import math

import numpy as np

from ._occ import occ
from .features_ext import ExtError, _dir, _points, _same, face, moments

GX, GW = np.polynomial.legendre.leggauss(12)
GX, GW = (GX + 1) / 2, GW / 2


def _u(v):
    return v / np.linalg.norm(v)


def _turn(v, k, a):
    """v turned by a about the unit axis k"""
    return v * math.cos(a) + np.cross(k, v) * math.sin(a) + k * (k @ v) * (1 - math.cos(a))


# ------------------------------------------------------------------------------------------------ sweep
def path_points(rows):
    """[("line", p, q) | ("arc", p, centre, axis, angle)] through points, a fourth number bending the corner there"""
    P = [np.array(r[:3], float) for r in rows]
    R = [float(r[3]) if len(r) == 4 else 0.0 for r in rows]
    if len(P) < 2 or any(np.linalg.norm(b - a) < 1e-9 for a, b in zip(P, P[1:])):
        raise ExtError("sweep: a path needs at least two points, no two in a row the same")
    if R[0] or R[-1] or min(R) < 0:
        raise ExtError("sweep: a bend radius belongs to a corner between two legs, and is not negative")
    out, at = [], P[0]
    for i in range(1, len(P)):
        a = _u(P[i] - P[i - 1])
        if not R[i]:
            legs = (P[i], None)
        else:
            b = _u(P[i + 1] - P[i])
            w = math.acos(max(-1.0, min(1.0, float(a @ b))))
            if w < 1e-9 or w > math.pi - 1e-6:
                raise ExtError(f"sweep: the corner at {rows[i][:3]} does not turn, so it cannot be bent")
            e = R[i] * math.tan(w / 2)
            if e > np.linalg.norm(P[i + 1] - P[i]) + 1e-9:
                raise ExtError(f"sweep: the bend at {rows[i][:3]} needs {e:.3f} mm of each leg")
            k = _u(np.cross(a, b))
            legs = (P[i] - a * e, ("arc", P[i] - a * e, P[i] - a * e + R[i] * np.cross(k, a), k, w))
        L = float((legs[0] - at) @ a)
        if L < -1e-9:
            raise ExtError(f"sweep: the bends either side of the leg to {rows[i][:3]} need more than its length")
        if L > 1e-9:
            out.append(("line", at, legs[0]))
        at = legs[0]
        if legs[1]:
            out.append(legs[1])
            at = legs[1][2] + _turn(legs[1][1] - legs[1][2], k, w)
    return out


def path_sketch(s, pl, names):
    """the same from lines and arcs of a sketch, in the order given"""
    o, x, y, z = (np.array(tuple(v)) for v in (pl.origin, pl.x_dir, pl.y_dir, pl.z_dir))
    at = lambda p: o + p[0] * x + p[1] * y
    ends = {}
    for n in names:
        if n in s.lines:
            ends[n] = s.lines[n]
        elif n in s.arcs:
            ends[n] = s.arcs[n][1:]
        else:
            raise ExtError(f"sweep: the path's sketch has no line or arc {n!r}")
    xy = lambda n, k: np.array(s.get(ends[n][k]))
    touch = lambda p, q: np.linalg.norm(p - q) < 1e-6
    out, here = [], None
    for i, n in enumerate(names):
        a, b = xy(n, 0), xy(n, 1)
        if here is None:
            nx = [xy(names[i + 1], k) for k in (0, 1)] if len(names) > 1 else []
            rev = bool(nx) and any(touch(a, q) for q in nx) and not any(touch(b, q) for q in nx)
        elif touch(a, here):
            rev = False
        elif touch(b, here):
            rev = True
        else:
            raise ExtError(f"sweep: {n!r} does not start where the path has got to")
        p, q = (b, a) if rev else (a, b)
        if n in s.lines:
            out.append(("line", at(p), at(q)))
        else:
            c, r, a0, a1 = s.arc_geom(n)
            out.append(("arc", at(p), at(c), -z if rev else z, math.radians((a1 - a0) % 360.0)))
        here = q
    return out


def _way(g, end):
    """direction of travel at the start (0) or end (1) of a piece of path"""
    if g[0] == "line":
        return _u(g[2] - g[1])
    d = _u(np.cross(g[3], g[1] - g[2]))
    return _turn(d, g[3], g[4]) if end else d


def swept(segs, pl, path, corner=None):
    """(solid, volume): the outline (features_ext segments, or [(centre, r)]) on the plane pl carried along the path"""
    from build123d import Axis, Edge, Face, Plane, Solid, Wire, extrude
    if corner not in (None, "mitre"):
        raise ExtError(f"sweep: corner must be 'mitre', got {corner!r}")
    o, x, y, z = (np.array(tuple(v)) for v in (pl.origin, pl.x_dir, pl.y_dir, pl.z_dir))
    d0 = _way(path[0], 0)
    if abs(abs(z @ d0) - 1) > 1e-9:
        raise ExtError(f"sweep: the profile's plane is {math.degrees(math.asin(min(1, abs(float(z @ d0))))):.3f} degrees from holding the path, and must be square to it where it starts")
    if abs((path[0][1] - o) @ z) > 1e-6:
        raise ExtError("sweep: the path must start in the profile's plane")
    if len(segs) == 1:
        (cx, cy), r = segs[0]
        A, c2, rim = math.pi * r * r, (cx, cy), [(cx + r * math.cos(t), cy + r * math.sin(t)) for t in np.linspace(0, 2 * math.pi, 181)]
        f = Face(Wire([Edge.make_circle(r).moved(Plane(origin=(cx, cy, 0)).location)]))
    else:
        A, X, Y = moments(segs)
        c2, rim, f = (X / A, Y / A), [p for g in segs for p in _points(g)], face(segs)
    f = f.moved(pl.location)
    world = lambda p: o + p[0] * x + p[1] * y
    c, Q, want, parts = world(c2), np.array([world(p) for p in rim]), 0.0, []
    place = lambda a: np.array(tuple(a))
    for i, g in enumerate(path):
        d = _way(g, 0)
        before = _way(path[i - 1], 1) if i else d
        nxt = _way(path[i + 1], 0) if i + 1 < len(path) else _way(g, 1)
        bend0, bend1 = (math.acos(max(-1.0, min(1.0, float(a @ b)))) for a, b in ((before, d), (_way(g, 1), nxt)))
        if max(bend0, bend1) > 1e-6:
            if corner != "mitre":
                raise ExtError(f"sweep: the path turns sharply by {math.degrees(max(bend0, bend1)):.2f} degrees at {[round(float(v), 3) for v in (g[1] if bend0 > 1e-6 else (path[i + 1][1]))]}: say corner: 'mitre', or bend it")
            if "arc" in (g[0], path[i - 1][0] if bend0 > 1e-6 else g[0], path[i + 1][0] if bend1 > 1e-6 else g[0]):
                raise ExtError("sweep: a mitred corner needs a straight leg on both sides")
            if max(bend0, bend1) > math.radians(170):
                raise ExtError("sweep: the path doubles back on itself")
        if g[0] == "arc":
            _, p, m, k, w = g
            out = _u(m - p)
            R = np.linalg.norm(m - p)
            reach = float(((Q - p) @ out).max())
            if reach > R * (1 + 1e-9):
                raise ExtError(f"sweep: the profile reaches {reach:.3f} mm towards the centre of a bend of radius {R:g}, so it would run through itself")
            want += A * w * (R - float((c - p) @ out))
            parts.append(Solid.revolve(f, math.degrees(w), Axis(tuple(m), tuple(k))))
            turn = lambda v: m + _turn(v - m, k, w)
            c, Q = turn(c), np.array([turn(q) for q in Q])
            f = f.rotate(Axis(tuple(m), tuple(k)), math.degrees(w))
            continue
        # a straight leg: f lies square to d through g[1] (pulled back or forward by the mitre at its start, which the shear of the corner plane gives)
        cut0 = _u(before + d) if bend0 > 1e-6 else d
        cut1 = _u(d + nxt) if bend1 > 1e-6 else d
        along = lambda q, e, n: float((e - q) @ n / (d @ n))          # how far from q along d the plane through e with normal n is
        s0, s1 = [along(q, g[1], cut0) for q in Q], [along(q, g[2], cut1) for q in Q]
        if min(b - a for a, b in zip(s0, s1)) < -1e-9:
            raise ExtError("sweep: a leg is shorter than the mitres at its two ends need")
        lo, hi = min(s0), max(s1)
        body = extrude(f.translate(tuple(d * lo)), amount=hi - lo, dir=tuple(d)).solid()
        for e, n, keep in ((g[1], cut0, 1), (g[2], cut1, -1)):
            if abs(n @ d) < 1 - 1e-12:
                body = _half(body, e, n * keep)
        want += A * (along(c, g[2], cut1) - along(c, g[1], cut0))
        parts.append(body)
        L = float((g[2] - g[1]) @ d)
        go = lambda v: v + d * L
        if bend1 > 1e-6:          # on into the next leg: the section turns about the line both legs' sections share
            k = _u(np.cross(d, nxt))
            turn = lambda v: g[2] + _turn(v - g[2], k, bend1)
            c, Q = turn(go(c)), np.array([turn(go(q)) for q in Q])
            f = f.translate(tuple(d * L)).rotate(Axis(tuple(g[2]), tuple(k)), math.degrees(bend1))
        else:
            c, Q, f = go(c), np.array([go(q) for q in Q]), f.translate(tuple(d * L))
    for b in parts:
        if not b.is_valid:
            raise ExtError("sweep: the kernel made a broken piece")
    body = parts[0] if len(parts) == 1 else parts[0].fuse(*parts[1:]).clean()
    got = body.solids() if hasattr(body, "solids") else list(body)
    if len(got) != 1 or not got[0].is_valid or abs(got[0].volume - want) > 1e-6 * want:
        raise ExtError(f"sweep: the pieces join to {sum(s.volume for s in got):.6g} mm3 in {len(got)} bodies, and a profile of {A:.6g} mm2 carried along this path sweeps {want:.6g}: the path runs through itself")
    return got[0], want


def _half(body, p, n):
    """the part of body on the side of the plane (p, n) that n points to"""
    from build123d import Plane, Solid
    s = 4 * (body.bounding_box().diagonal + float(np.linalg.norm(np.array(tuple(body.center())) - p)))
    q = Plane(origin=tuple(p), z_dir=tuple(n))
    return (body & Solid.make_box(s, s, s, Plane(origin=tuple(q.from_local_coords((-s / 2, -s / 2, 0))), x_dir=q.x_dir, z_dir=q.z_dir))).solid()


# ------------------------------------------------------------------------------------------------ smooth loft
def _bez(g, parts, w=None):
    """a segment as `parts` rational quadratics [(3 control points, weight of the middle one)]; a line takes the weight w of whatever it faces"""
    out = []
    for i in range(parts):
        if g[0] == "line":
            a, b = (np.array(g[1]) + (np.array(g[2]) - np.array(g[1])) * t for t in (i / parts, (i + 1) / parts))
            out.append((np.array([a, (a + b) / 2, b]), w or 1.0))
        else:
            (c, r, a0, sw), h = g[1:5], g[4] / parts / 2
            m = a0 + sw * (i + .5) / parts
            p = lambda t, q: np.array(c) + q * np.array([math.cos(t), math.sin(t)])
            out.append((np.array([p(m - h, r), p(m, r / math.cos(h)), p(m + h, r)]), math.cos(h)))
    return out


def smooth(sections, tangent=(), pull=1.0):
    """sections: [(Plane, segments or [(centre, r)])] -> (solid, volume)"""
    from build123d import Compound, Face, Plane, Solid
    if len(sections) < 2:
        raise ExtError("loft: at least two sections")
    if set(tangent) - {"start", "end"} or not 0 < pull <= 2:
        raise ExtError("loft: tangent is a list of 'start' and 'end', and pull is over 0 and at most 2")
    z, O_ = np.array(tuple(sections[0][0].z_dir)), np.array(tuple(sections[0][0].origin))
    if any(np.linalg.norm(np.cross(z, np.array(tuple(pl.z_dir)))) > 1e-9 for pl, _ in sections):
        raise ExtError("loft: the sections must lie on parallel planes")
    H = [float((np.array(tuple(pl.origin)) - O_) @ z) for pl, _ in sections]
    if any((b - a) * (H[1] - H[0]) <= 1e-9 for a, b in zip(H, H[1:])):
        raise ExtError("loft: each section must be further along than the one before")
    ex, ey = np.array(tuple(sections[0][0].x_dir)), np.array(tuple(sections[0][0].y_dir))
    rows = []
    for pl, g in sections:          # every outline in the axes of the first section's plane
        o, x, y = (np.array(tuple(v)) for v in (pl.origin, pl.x_dir, pl.y_dir))
        M = np.array([[x @ ex, y @ ex], [x @ ey, y @ ey]])
        t, hand = np.array([(o - O_) @ ex, (o - O_) @ ey]), float(np.linalg.det(M))
        go = lambda p: tuple(M @ np.array(p) + t)
        if len(g) == 1:
            rows.append(("circle", go(g[0][0]), g[0][1]))
            continue
        q = []
        for s in g:
            if s[0] == "line":
                q.append(("line", go(s[1]), go(s[2])))
            else:
                a = go(s[5])
                c = go(s[1])
                q.append(("arc", c, s[2], math.atan2(a[1] - c[1], a[0] - c[0]), s[4] * hand, a, go(s[6])))
        rows.append(("outline", q if hand > 0 else [_back(s) for s in q[::-1]], None))
    n = {len(r[1]) for r in rows if r[0] == "outline"}
    if len(n) > 1:
        raise ExtError(f"loft: the outlines have {sorted(n)} sides; each side needs its partner")
    lead = next((r[1] for r in rows if r[0] == "outline"), None)
    segs = []
    for r in rows:
        if r[0] == "outline":
            segs.append(r[1])
            continue
        c, R = r[1:]
        if lead is None:
            a = [math.pi / 2 * k for k in range(5)]
        else:
            a = [math.atan2(s[1][1] - c[1], s[1][0] - c[0]) if s[0] == "line" else math.atan2(s[5][1] - c[1], s[5][0] - c[0]) for s in lead]
            for k in range(1, len(a)):
                a[k] = a[k - 1] + (a[k] - a[k - 1]) % (2 * math.pi)
            a.append(a[0] + 2 * math.pi)
            if a[-1] <= a[-2] or min(b - p for p, b in zip(a, a[1:])) < 1e-9:
                raise ExtError("loft: the circle's centre does not see the outline's corners in order; move it inside the outline")
        at = lambda w: (c[0] + R * math.cos(w), c[1] + R * math.sin(w))
        segs.append([("arc", c, R, p, b - p, at(p), at(b)) for p, b in zip(a, a[1:])])
    ctr, wts = [], []          # per section: [patch column][3 points], and the middle weight of each column
    cols = [max(1, *(math.ceil(abs(s[k][4]) / (math.pi / 2 + 1e-9)) for s in segs if s[k][0] == "arc"), 1) for k in range(len(segs[0]))]
    for s in segs:
        row, w = [], []
        for k, g in enumerate(s):
            face_to = next((q[k] for q in segs if q[k][0] == "arc"), None)
            for p, m in _bez(g, cols[k], math.cos(face_to[4] / cols[k] / 2) if g[0] == "line" and face_to is not None else None):
                row.append(p)
                w.append(m)
        ctr.append(np.array(row))
        wts.append(np.array(w))
    K, m = len(sections), len(ctr[0])
    P3 = [np.concatenate([c, np.full((m, 3, 1), h)], axis=2) for c, h in zip(ctr, H)]
    T = []          # how each section's points move with the height
    for j in range(K):
        end = "start" if j == 0 else "end" if j == K - 1 else None
        if end in tangent:
            T.append(("square", np.array([0, 0, 1.0]) * pull))
        elif end:
            i = 0 if j == 0 else K - 2
            T.append(("slope", (P3[i + 1] - P3[i]) / (H[i + 1] - H[i])))
        else:
            a, b = H[j] - H[j - 1], H[j + 1] - H[j]
            T.append(("slope", ((P3[j] - P3[j - 1]) / a * b + (P3[j + 1] - P3[j]) / b * a) / (a + b)))
    patches = []          # homogeneous control points [3 along the outline][4 up]
    for j in range(K - 1):
        h = H[j + 1] - H[j]
        for q in range(m):
            A, B = P3[j][q], P3[j + 1][q]
            ta, tb = (T[i][1] if T[i][0] == "square" else T[i][1][q] for i in (j, j + 1))
            W = [np.array([1, wts[i][q], 1.0]) for i in (j, j, j + 1, j + 1)]
            N = [A, A + ta * h / 3, B - tb * h / 3, B]
            patches.append((j, q, np.stack([np.concatenate([p * w[:, None], w[:, None]], axis=1) for p, w in zip(N, W)], axis=1)))
    for i in range(K):
        if not _ring2([_eval(p, t, 0.0 if i < K - 1 else 1.0)[:2] for j, q, p in patches if j == min(i, K - 2) for t in np.linspace(0, 1, 9)[:-1]]).is_valid:
            raise ExtError("loft: a section crosses itself")
    levels = []
    for j in range(K - 1):
        mine = [p for i, q, p in patches if i == j]
        end = min(abs(moments(s)[0]) for s in segs[j:j + 2])
        if _waist(mine) < .05 * end:          # opposite corners joined: every side runs through the axis, and the solid is pinched to a point there without any section crossing itself
            raise ExtError("loft: the sides cross between the sections: side k of one outline must face side k of the next, so start both at matching corners")
        for v in np.linspace(0, 1, 11)[1:-1]:
            zc = H[j] + (H[j + 1] - H[j]) * v
            ring, area = _level(mine, zc)
            if not ring.is_valid or area <= 1e-6 * min(abs(moments(s)[0]) for s in segs):
                raise ExtError("loft: the sides cross between the sections: side k of one outline must face side k of the next, so start both at matching corners")
            if abs(v - .5) < .01 or abs(v - .2) < .01:
                levels.append((zc, area))
    world = lambda p: O_ + p[0] * ex + p[1] * ey + p[2] * z
    faces = [Face.make_bezier_surface([[tuple(world(p[a, b, :3] / p[a, b, 3])) for b in range(4)] for a in range(3)], [[float(p[a, b, 3]) for b in range(4)] for a in range(3)]).wrapped for _, _, p in patches]
    for (pl, _), s, h in ((sections[0], segs[0], H[0]), (sections[-1], segs[-1], H[-1])):
        q = type(pl)(origin=tuple(O_ + z * h), x_dir=tuple(ex), z_dir=tuple(z))
        faces.append(face(s).moved(q.location).wrapped)
    sew = occ("BRepBuilderAPI").BRepBuilderAPI_Sewing(1e-5)
    for f in faces:
        sew.Add(f)
    sew.Perform()
    sh = Compound(sew.SewedShape()).shells() if sew.SewedShape() is not None else []
    if len(sh) != 1 or sew.NbFreeEdges():
        raise ExtError("loft: the sides did not close")
    solid = Solid(sh[0])
    solid = -solid if solid.volume < 0 else solid
    want = abs(sum(_flux(p) for _, _, p in patches) * 1.0 + H[-1] * moments(segs[-1])[0] - H[0] * moments(segs[0])[0])
    from .volume import volume
    got = volume(solid)[0]
    if not solid.is_valid or abs(got - want) > 1e-5 * want:
        raise ExtError(f"loft: the kernel made {got:.6g} mm3, worked out from the patches it is {want:.6g}")
    for h, a in levels:          # and the sections between, measured on the solid
        cut = solid.intersect(Plane(origin=tuple(O_ + z * h), z_dir=tuple(z)))
        b = sum(f.area for c in (cut if isinstance(cut, (list, tuple)) else [cut]) for f in c.faces()) if cut is not None else 0.0
        if abs(b - a) > 2e-3 * a:
            raise ExtError(f"loft: the section at {h:g} is {b:.6g} mm2 on the solid and {a:.6g} worked out")
    return solid, want


def _back(s):
    return ("line", s[2], s[1]) if s[0] == "line" else ("arc", s[1], s[2], s[3] + s[4], -s[4], s[6], s[5])


def _ring2(pts):
    from shapely.geometry import Polygon
    return Polygon([tuple(p) for p in pts])


def _eval(p, u, v):
    bu, bv = np.array([(1 - u) ** 2, 2 * u * (1 - u), u * u]), np.array([(1 - v) ** 3, 3 * v * (1 - v) ** 2, 3 * v * v * (1 - v), v ** 3])
    q = np.einsum("a,b,abk->k", bu, bv, p)
    return q[:3] / q[3]


def _waist(mine):
    """the smallest area any section between has, over sections at one share of the height"""
    from scipy.optimize import minimize_scalar
    P, u = np.array(mine), np.linspace(0, 1, 9)[:-1]
    U = np.stack([(1 - u) ** 2, 2 * u * (1 - u), u * u])

    def area(v):
        q = np.einsum("pabk,au,b->puk", P, U, [(1 - v) ** 3, 3 * v * (1 - v) ** 2, 3 * v * v * (1 - v), v ** 3]).reshape(-1, 4)
        x, y = q[:, 0] / q[:, 3], q[:, 1] / q[:, 3]
        return abs(float(x @ np.roll(y, -1) - y @ np.roll(x, -1))) / 2
    V = np.linspace(0, 1, 41)
    k = int(np.argmin([area(v) for v in V]))
    return float(minimize_scalar(area, bounds=(V[max(0, k - 1)], V[min(40, k + 1)]), method="bounded", options={"xatol": 1e-9}).fun)


def _level(mine, z):
    """the polygon where these patches stand at height z, found by bisection up every ruling"""
    pts = []
    for p in mine:
        for u in np.linspace(0, 1, 33)[:-1]:
            a, b = 0.0, 1.0
            up = _eval(p, u, 1.0)[2] > _eval(p, u, 0.0)[2]
            for _ in range(40):
                c = (a + b) / 2
                a, b = (c, b) if (_eval(p, u, c)[2] < z) == up else (a, c)
            pts.append(_eval(p, u, a)[:2])
    r = _ring2(pts)
    return r, r.area


def _flux(p):
    """integral of z over a patch's projection along the axis: its share of the volume by the divergence theorem (field (0, 0, z))"""
    s = 0.0
    for u, a in zip(GX, GW):
        for v, b in zip(GX, GW):
            bu, bv = np.array([(1 - u) ** 2, 2 * u * (1 - u), u * u]), np.array([(1 - v) ** 3, 3 * v * (1 - v) ** 2, 3 * v * v * (1 - v), v ** 3])
            du, dv = np.array([-2 * (1 - u), 2 - 4 * u, 2 * u]), np.array([-3 * (1 - v) ** 2, 3 * (1 - v) * (1 - 3 * v), 3 * v * (2 - 3 * v), 3 * v * v])
            q, qu, qv = (np.einsum("a,b,abk->k", f, g, p) for f, g in ((bu, bv), (du, bv), (bu, dv)))
            P = q[:3] / q[3]
            U, V = (qu[:3] - P * qu[3]) / q[3], (qv[:3] - P * qv[3]) / q[3]
            s += a * b * P[2] * (U[0] * V[1] - U[1] * V[0])
    return s


# ------------------------------------------------------------------------------------------------ draft on an outline with sharp corners at arcs
def _offset(segs, E):
    """the outline with side k moved in by E[k] to its own parallel, and every corner to where the parallels meet; None when a side has gone"""
    sides = []
    for g, e in zip(segs, E):
        if g[0] == "line":
            d = _dir(g, 0)
            sides.append(("line", (g[1][0] - e * d[1], g[1][1] + e * d[0]), d))
        else:
            r = g[2] - e * math.copysign(1.0, g[4])
            if r <= 1e-9:
                return None
            sides.append(("arc", g[1], r))
    start = lambda g: g[1] if g[0] == "line" else g[5]
    P = []
    for k, g in enumerate(segs):
        p = _meet(sides[k - 1], sides[k], start(g), _dir(segs[k - 1], 1), _dir(g, 0), E[k])
        if p is None:
            return None
        P.append(p)
    out = []
    for k, g in enumerate(segs):
        p, q = P[k], P[(k + 1) % len(P)]
        if g[0] == "line":
            d = _dir(g, 0)
            if (q[0] - p[0]) * d[0] + (q[1] - p[1]) * d[1] <= 0:
                return None
            out.append(("line", p, q))
        else:
            c, r = sides[k][1:]
            a0 = math.atan2(p[1] - c[1], p[0] - c[0])
            sw = (math.atan2(q[1] - c[1], q[0] - c[0]) - a0) % (2 * math.pi) - (0 if g[4] > 0 else 2 * math.pi)
            if abs(sw - g[4]) > math.pi:
                return None
            out.append(("arc", c, r, a0, sw, p, q))
    return out


def _meet(a, b, near, da, db, e):
    """where two moved sides meet, nearest the corner they came from"""
    if abs(da[0] * db[1] - da[1] * db[0]) < 1e-9 and da[0] * db[0] + da[1] * db[1] > 0:          # smooth: both moved the same way
        return near[0] - e * da[1], near[1] + e * da[0]
    if a[0] == b[0] == "line":
        D = a[2][0] * b[2][1] - a[2][1] * b[2][0]
        t = ((b[1][0] - a[1][0]) * b[2][1] - (b[1][1] - a[1][1]) * b[2][0]) / D
        return a[1][0] + t * a[2][0], a[1][1] + t * a[2][1]
    if "line" in (a[0], b[0]):
        (_, p, d), (_, c, r) = (a, b) if a[0] == "line" else (b, a)
        m = (c[0] - p[0]) * d[0] + (c[1] - p[1]) * d[1]
        f = (p[0] + m * d[0], p[1] + m * d[1])
        h2 = r * r - (f[0] - c[0]) ** 2 - (f[1] - c[1]) ** 2
        if h2 < 0:
            return None
        opts = [(f[0] + s * math.sqrt(h2) * d[0], f[1] + s * math.sqrt(h2) * d[1]) for s in (1, -1)]
    else:
        (_, c, r), (_, k, q) = a, b
        D = math.dist(c, k)
        if D < 1e-12:
            return None
        m = (D * D + r * r - q * q) / (2 * D)
        if r * r < m * m:
            return None
        h, ux, uy = math.sqrt(r * r - m * m), (k[0] - c[0]) / D, (k[1] - c[1]) / D
        opts = [(c[0] + m * ux - s * h * uy, c[1] + m * uy + s * h * ux) for s in (1, -1)]
    return min(opts, key=lambda p: math.dist(p, near))


def leaned(segs, h, deg):
    """(solid, volume): the outline extruded h along +z from its plane, every side leaning in by deg, or side k by deg[k]"""
    from build123d import extrude
    from .skin_ext import draft, gap
    D = list(deg) if isinstance(deg, (list, tuple)) else [deg] * len(segs)
    if any(not -89 < d < 89 for d in D):
        raise ExtError("draft_deg must be between -89 and 89")
    for k, g in enumerate(segs):
        a, b = _dir(segs[k - 1], 1), _dir(g, 0)
        if abs(D[k] - D[k - 1]) > 1e-12 and math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-6:
            raise ExtError("draft: two sides that run smoothly into each other cannot lean by different angles")
    A, T = [], [math.tan(math.radians(d)) for d in D]
    for z in [*(h * GX), h]:
        g = _offset(segs, [z * t for t in T])
        ring = _ring2([p for s in g for p in _points(s)]) if g else None
        if g is None or not ring.is_valid or moments(g)[0] <= 0:
            raise ExtError(f"draft: at {', '.join(f'{d:g}' for d in dict.fromkeys(D))} degrees the sides meet before the full {h:g}, so that shape does not exist")
        A.append(moments(g)[0])
    want = h * float(np.dot(GW, A[:-1]))
    b = extrude(face(segs), amount=h, dir=(0, 0, 1)).solid()
    Z = np.array([0, 0, 1.0])
    walls = {}          # angle: points on the sides that take it. One angle at a time, each side found again on the body the last one left
    for g, d in zip(segs, D):
        if d:
            m = g[3] + g[4] / 2 if g[0] == "arc" else None
            walls.setdefault(d, []).append(((g[1][0] + g[2][0]) / 2, (g[1][1] + g[2][1]) / 2, 0.0) if m is None else (g[1][0] + g[2] * math.cos(m), g[1][1] + g[2] * math.sin(m), 0.0))
    for d, P in walls.items():
        b, _ = draft(b, [f for f in b.faces() if abs(f.normal_at().Z) < 1e-9 and any(gap(p, f)[0] < 1e-6 for p in P)], d, (Z, 0.0), Z)
    return _same(b, want, "draft"), want
