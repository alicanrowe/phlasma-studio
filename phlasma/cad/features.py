"""Feature history: a part is an ordered list of features built from named sketches and named parameters, and it regenerates.

    {"params": {"w": 80, "t": 6},
     "features": [
        {"id": "s1", "type": "sketch", "plane": "XY", "points": {...}, "lines": {...}, "circles": {...}, "constraints": [...]},
        {"id": "base", "type": "extrude", "sketch": "s1", "outer": ["ab","bc","cd","da"], "depth": "$t"},
        {"id": "s2", "type": "sketch", "plane": "XY", "offset": "$t", ...},
        {"id": "holes", "type": "hole", "sketch": "s2", "circles": ["m1","m2"], "through": true},
        {"id": "rim", "type": "fillet", "edges": "vertical", "r": 2},
        {"id": "row", "type": "pattern_linear", "of": "holes", "count": 3, "step": [20, 0, 0]}]}

Any number may also be a parameter name or an expression string ("t + 2*e", functions as in design.py), and a parameter may be an expression
of earlier parameters. Solids that need no sketch, all in mm in the part frame ("mode": "add" (default), "cut", or "intersect": keep only
what lies inside both the body and this solid):
    box          min [x,y,z], size [a,b,c]
    cylinder     base [x,y,z] = centre of the start face, axis "+x".."-z" = growth direction, d, length
    prism        normal x|y|z, points [[u,v],...], from, depth       (u, v): x -> (y, z), y -> (x, z), z -> (x, y); from `from` to `from`+`depth`
                 a point [u,v,r] is a corner rounded to r, {"via": [u,v], "to": [u,v]} an arc; "round": r rounds every other corner
    hull_prism   normal, circles [[u,v,d],...], from, depth          convex hull of the circles; d = 0 is a sharp corner
    revolve      axis x|y|z, at [x,y,z], profile [[r,w],...]         full turn, w along the axis from `at`; points as in prism
    regular_prism  n, across_flats, at = centre of the start face, axis, length      a flat faces u; turn_deg turns it
    gear         at, axis, module, teeth, face           involute spur gear, tooth 0 on u
    hole_at      at [x,y,z] on the surface, axis = drilling direction, d or thread ("M5", "#8-32", "1/8 NPT": tapping drill, see
                 threads.py), depth or through, cbore {d, depth} or csk {d, angle_deg}
    "dir": [x,y,z] instead of axis on cylinder, hole_at, regular_prism and gear: any direction
    pattern_rect of, du, dv, nu, nv;  pattern_circular of, axis, at, count (full circle)
    fillet, chamfer   r, edges: "vertical" | "all" | {"parallel": "x"[, "of": id]} | {"between": [id, id]}[, "optional": true]; r = 0 does nothing
    revolve also as   sketch, outer, axis = a line of the sketch, angle_deg (360)      told from the form above by its "sketch"
    fillet, chamfer also with edges as a LIST of sketch names: [{"of": id, "cap": "start"|"end", "lines": [...]}, {"of": id, "side": [points]}].
                 The size is r, and for a chamfer d says the same
shell, draft, sweep, loft with "smooth", fillet_rest, pattern_group, mirror      hollow bodies, leaning faces, carried profiles, "all other edges", groups: model_ext.py names the module with each format
Arc outlines, tilted sketch planes, draft, revolve from a sketch, loft, and edges named from a sketch: features_ext.py, which has their formats.
"of" takes edges whose two faces that feature made; "between" takes edges where a face only one feature made meets a face only the other
made. A pattern's id stands for the original and all its copies. "skip_if": expr leaves a feature out when expr <= 0, and with it whatever
refers to it. Every copy of a pattern must change the body by as much as the original did; "uneven": true allows copies that differ. "allow_overlap": true lets an add land wholly inside existing material.

Every reference is by feature, sketch or entity NAME, never by a face or edge index, so editing a dimension upstream cannot silently
re-point a later feature (the topological-naming failure of index-based histories): a missing name stops the rebuild at that feature
and says which. Each sketch is solved by the constraint solver and must be fully constrained. After every feature the solid's volume
and bounding box are recorded, and checked: an add must add material, a cut must remove it, an extrude's added volume is area x depth
in closed form. Parameters are "$name" strings anywhere a number is expected, and rebuild(table) regenerates the whole history for
each parameter row, so a dimension set that makes the history fail is found before anyone cuts metal.
Needs build123d (OpenCascade)."""
import math

from . import constraints as K
from . import design as D
from . import features_ext as X
from . import kernel_ext as KX
from . import model_ext as M
from .threads import tap_drill


class FeatureError(Exception):
    pass


_PLANES = {"XY", "XZ", "YZ"}


def _exact_volume(solid):
    """the volume, integrated to a relative error of 1e-6. `solid.volume` takes a fixed number of points on each face, which is off where holes meet a curved wall"""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(solid.wrapped, g, 1e-6, False, False)
    return g.Mass()


def _num(v, params, what):
    """a number, "$name", or an expression string of the parameters -> finite float"""
    if isinstance(v, str):
        if v.startswith("$") and v[1:] in params:      # also covers names that are not valid in an expression
            v = params[v[1:]]
        else:
            try:
                v = D._eval(v.replace("$", "").strip(), {"pi": math.pi, **params})
            except (D.DesignError, SyntaxError, ArithmeticError, ValueError, TypeError) as e:
                m = str(e)
                raise FeatureError(f"{what}: unknown parameter {v!r}" if m.startswith("unknown name") else f"{what}: cannot evaluate {v!r} ({m[:80]})")
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise FeatureError(f"{what}: expected a number, got {v!r}")
    if not math.isfinite(x):
        raise FeatureError(f"{what}: {v!r} is not finite")
    return x


def resolve(job, params=None):
    """the job's parameters as numbers: overrides applied, then each expression string evaluated from the parameters before it"""
    P = {**job.get("params", {}), **(params or {})}
    seen = {}
    for k, v in P.items():
        seen[k] = _num(v, seen, f"parameter {k}") if isinstance(v, str) else v
    return seen


def _plane(f, params):
    from build123d import Plane
    name = f.get("plane", "XY")
    if isinstance(name, dict):
        if "offset" in f:
            raise FeatureError(f"sketch {f['id']}: a tilted plane is placed by its origin, not by offset")
        return X.sketch_plane(name, lambda v: _num(v, params, f"sketch {f['id']} plane"))
    if name not in _PLANES:
        raise FeatureError(f"sketch {f['id']}: plane must be one of {sorted(_PLANES)}")
    off = _num(f.get("offset", 0.0), params, f"sketch {f['id']} offset")
    p = getattr(Plane, name)
    return p.offset(off) if off else p


def _round(v):
    return round(v, 3) if abs(v) >= 1 else float(f"{v:.6g}")          # to 0.001 mm3 a hole in a part 1 mm across is nothing


def _need(d, key, fid):
    if key not in d:
        raise FeatureError(f"feature {fid}: missing {key!r}")
    return d[key]


# ---- solids that need no sketch: each maker returns (tool, closed-form volume of the tool)

_AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}
_MODE = {"mode", "allow_overlap"}
_KEYS = {"sketch": {"plane", "offset", "points", "lines", "circles", "arcs", "ellipses", "ellipse_arcs", "constraints"},
         "extrude": {"sketch", "outer", "circle", "circles", "depth", "through", "symmetric", "mode", "holes_in_profile", "one_sided", "draft_deg"},
         "hole": {"sketch", "circle", "circles", "depth", "through", "symmetric", "one_sided"},
         "box": {"min", "size"} | _MODE, "cylinder": {"base", "axis", "dir", "d", "length"} | _MODE, "prism": {"normal", "points", "from", "depth", "round"} | _MODE,
         "hull_prism": {"normal", "circles", "from", "depth"} | _MODE, "revolve": {"axis", "at", "profile"} | _MODE,
         "regular_prism": {"n", "across_flats", "at", "axis", "dir", "length", "turn_deg"} | _MODE, "gear": {"at", "axis", "dir", "module", "teeth", "face", "pressure_deg"} | _MODE,
         "hole_at": {"at", "axis", "dir", "d", "thread", "depth", "through", "cbore", "csk"}, "pattern_linear": {"of", "count", "step", "uneven"},
         "pattern_rect": {"of", "du", "dv", "nu", "nv", "uneven"}, "pattern_circular": {"of", "axis", "at", "count", "uneven"},
         "revolve sketch": {"sketch", "outer", "axis", "angle_deg", "mode"}, **M.KEYS,
         "chamfer": {"r", "d", "edges", "optional"}, "fillet": {"r", "edges", "optional"}}
_END = object()          # closes the list of features: whatever still waits is applied there
_BATCH = {"box", "cylinder", "prism", "hull_prism", "revolve", "loft", "regular_prism", "gear", "hole_at", "pattern_rect", "pattern_circular"}
_COMMON = {"id", "type", "skip_if", "why", "note", "quote"}


def _from_sketch(f):
    """a revolve has two forms: an outline and a line of a sketch, or a profile of [r, w] points"""
    return f.get("type") == "revolve" and ("sketch" in f or "outer" in f)


def _known(f):
    """a key nothing reads is a request nobody carried out (a counterbore, a misspelt depth): refuse it, never drop it"""
    t = "revolve sketch" if _from_sketch(f) else f.get("type")
    odd = sorted(k for k in set(f) - _KEYS.get(t, set(f)) - _COMMON if not k.startswith("_"))
    if odd:
        raise FeatureError(f"feature {f['id']}: unknown key {odd}: {t} does not know {'it' if len(odd) == 1 else 'them'}; it knows {sorted(_KEYS[t])}")
    if f.get("mode", "add") not in ("add", "cut", "intersect"):
        raise FeatureError(f"feature {f['id']}: mode must be 'add', 'cut' or 'intersect', got {f['mode']!r}")


def thread_drill(name):
    """tapping drill diameter in mm for a thread callout"""
    return tap_drill(name)["drill_mm"]


class _Args:
    """reads one feature's fields: every number may be an expression and every error names the feature"""

    def __init__(self, f, params):
        self.f, self.P, self.id = f, params, f["id"]

    def fail(self, msg):
        raise FeatureError(f"feature {self.id}: {msg}")

    def num(self, key, src=None, positive=False):
        v = _num(_need(self.f if src is None else src, key, self.id), self.P, f"feature {self.id} {key}")
        if positive and v <= 0:
            self.fail(f"{key} must be positive, got {v:g}")
        return v

    def vec(self, key, n=3):
        return self._row(_need(self.f, key, self.id), key, n)

    def _row(self, v, key, n):
        if not isinstance(v, (list, tuple)) or len(v) != n:
            self.fail(f"{key} needs {n} numbers, got {v!r}")
        return [_num(x, self.P, f"feature {self.id} {key}") for x in v]

    def rows(self, key, n):
        v = _need(self.f, key, self.id)
        if not isinstance(v, (list, tuple)):
            self.fail(f"{key} must be a list")
        return [self._row(r, key, n) for r in v]

    def count(self, key):
        v = self.num(key)
        if abs(v - round(v)) > 1e-6 or round(v) < 1:
            self.fail(f"{key} must be a whole number of at least 1, got {v:g} (use skip_if to leave the feature out)")
        return int(round(v))

    def aim(self):
        """unit vector from "axis" ("-z") or "dir" ([x, y, z], any length: a hole or cylinder at an angle)"""
        if "dir" not in self.f:
            return self.axis()
        if "axis" in self.f:
            self.fail("give axis or dir, not both")
        d = self.vec("dir")
        n = math.sqrt(sum(c * c for c in d))
        if n < 1e-9:
            self.fail("dir must not be zero")
        return tuple(c / n for c in d)

    def axis(self, key="axis", signed=True):
        v = _need(self.f, key, self.id)
        a = v if isinstance(v, str) else ""
        if a in _AXES:
            return _AXES[a]
        if signed and len(a) == 2 and a[0] in "+-" and a[1] in _AXES:
            return tuple(c if a[0] == "+" else -c for c in _AXES[a[1]])
        self.fail(f"{key} must be one of {'+x -x +y -y +z -z' if signed else 'x y z'}, got {v!r}")


def _ring(pts, a, what):
    """polygon corners without repeated or in-line points (parametric profiles collapse edges), and its area; refuses a self-crossing one"""
    from shapely.geometry import Polygon as SPoly
    pts = [tuple(p) for i, p in enumerate(pts) if math.dist(p, pts[i - 1]) > 1e-7]
    out = []
    for i, q in enumerate(pts):
        p, r = pts[i - 1], pts[(i + 1) % len(pts)]
        cr = (q[0] - p[0]) * (r[1] - q[1]) - (q[1] - p[1]) * (r[0] - q[0])
        if abs(cr) > 1e-9 * math.dist(p, q) * math.dist(q, r) or (q[0] - p[0]) * (r[0] - q[0]) + (q[1] - p[1]) * (r[1] - q[1]) < 0:
            out.append(q)
    if len(out) < 3:
        a.fail(f"{what} encloses no area")
    poly = SPoly(out)
    if not poly.is_valid or poly.area <= 1e-9:
        a.fail(f"{what} is not a simple closed polygon")
    return out, poly


def _arc(p, m, q, a, what):
    """(centre, radius, start angle, signed sweep) of the arc p -> m -> q"""
    ax, ay, bx, by = m[0] - p[0], m[1] - p[1], q[0] - p[0], q[1] - p[1]
    d = 2 * (ax * by - ay * bx)
    if abs(d) < 1e-9 * (math.hypot(ax, ay) * math.hypot(bx, by) + 1e-12):
        a.fail(f"{what}: an arc's three points lie on a line")
    u, v = (by * (ax * ax + ay * ay) - ay * (bx * bx + by * by)) / d, (ax * (bx * bx + by * by) - bx * (ax * ax + ay * ay)) / d
    c, r = (p[0] + u, p[1] + v), math.hypot(u, v)
    a0, a1 = (math.atan2(w[1] - c[1], w[0] - c[0]) for w in (p, q))
    sw = (a1 - a0) % (2 * math.pi)
    return c, r, a0, sw if d > 0 else sw - 2 * math.pi


class _Profile:
    """a closed outline of lines and arcs: its exact area and first moment, and its face. Entries: [u, v], [u, v, r] (this corner rounded to radius r), or
    {"via": [u, v], "to": [u, v]} (an arc from the point before, through via); `round` rounds every corner that has no radius of its own"""

    def __init__(self, a, key, round_all=None, clamp=False):
        from shapely.geometry import Polygon as SPoly
        raw = _need(a.f, key, a.id)
        if not isinstance(raw, (list, tuple)):
            a.fail(f"{key} must be a list")
        R0 = a.num("round") if round_all else 0.0
        if R0 < 0:
            a.fail(f"round must not be negative, got {R0:g}")
        V = []          # [point, corner radius, via of the arc that arrives here]
        for q in raw:
            if isinstance(q, dict):
                if set(q) != {"via", "to"}:
                    a.fail(f"{key}: an arc is {{'via': [u, v], 'to': [u, v]}}, got {q!r}")
                V.append([tuple(a._row(q["to"], key, 2)), None, tuple(a._row(q["via"], key, 2))])
            else:
                v = a._row(q, key, 3 if isinstance(q, (list, tuple)) and len(q) == 3 else 2)
                V.append([tuple(v[:2]), v[2] if len(v) == 3 else None, None])
                if len(v) == 3 and v[2] < 0:
                    a.fail(f"{key}: a corner radius must not be negative, got {v[2]:g}")
        if clamp and min((v[0][0] for v in V), default=0) < -1e-9:
            a.fail("profile radii must not be negative")
        if clamp:
            V = [[(max(p[0], 0.0), p[1]), r, m] for p, r, m in V]
        if not any(m or r for _, r, m in V) and not R0:
            ring, self.poly = _ring([p for p, _, _ in V], a, key)
            self.segs = [(p, None, q) for p, q in zip(ring, ring[1:] + ring[:1])]
        else:
            V = [v for i, v in enumerate(V) if v[2] or math.dist(v[0], V[i - 1][0]) > 1e-7]
            n, cut = len(V), []
            for i, (q, r, m) in enumerate(V):          # how far each rounding eats into the two edges at its corner
                p, nx = V[i - 1][0], V[(i + 1) % n]
                r = R0 if r is None else r
                if not r:
                    cut.append((0.0, 0.0))
                    continue
                if m or nx[2]:
                    a.fail(f"{key}: only a corner between two straight edges can be rounded, not the one at {[round(c, 3) for c in q]}")
                e, g = _unit((p[0] - q[0], p[1] - q[1], 0)), _unit((nx[0][0] - q[0], nx[0][1] - q[1], 0))
                th = math.acos(max(-1.0, min(1.0, _dot(e, g))))
                cut.append((r / math.tan(th / 2), th) if 1e-6 < th < math.pi - 1e-6 else (0.0, 0.0))
            self.segs, ends = [], []
            for i, (q, _, _) in enumerate(V):
                t, th = cut[i]
                p, nx = V[i - 1][0], V[(i + 1) % n][0]
                if t:
                    for o, j in ((p, i - 1), (nx, (i + 1) % n)):
                        if t + cut[j][0] > math.dist(q, o) + 1e-6:
                            a.fail(f"{key}: the radius at {[round(c, 3) for c in q]} needs {t + cut[j][0]:.3f} mm of an edge {math.dist(q, o):.3f} mm long")
                    e, g = _unit((p[0] - q[0], p[1] - q[1], 0)), _unit((nx[0] - q[0], nx[1] - q[1], 0))
                    b, k = _unit((e[0] + g[0], e[1] + g[1], 0)), t / math.cos(th / 2) - t * math.tan(th / 2)          # corner to the middle of the arc
                    ends.append(((q[0] + t * e[0], q[1] + t * e[1]), (q[0] + k * b[0], q[1] + k * b[1]), (q[0] + t * g[0], q[1] + t * g[1])))
                else:
                    ends.append((q, None, q))
            for i in range(n):
                p, (q, m, o) = ends[i - 1][2], ends[i]
                if V[i][2] or math.dist(p, q) > 1e-6:
                    self.segs.append((p, V[i][2], q))
                if m:
                    self.segs.append((self.segs[-1][2] if self.segs and not (V[i][2]) and math.dist(p, q) <= 1e-6 else q, m, o))
            pts = []
            for p, m, q in self.segs:
                pts.append(p)
                if m:
                    c, r, a0, sw = _arc(p, m, q, a, key)
                    pts += [(c[0] + r * math.cos(a0 + sw * j / 16), c[1] + r * math.sin(a0 + sw * j / 16)) for j in range(1, 16)]
            self.poly = SPoly(pts) if len(pts) > 2 else None
            if self.poly is None or not self.poly.is_valid or self.poly.area <= 1e-9:
                a.fail(f"{key} is not a simple closed outline")
        A = M = 0.0
        for p, m, q in self.segs:          # area = loop of x dy, first moment = loop of x^2/2 dy; exact for lines, and for an arc from its closed integrals
            if m:
                c, r, a0, sw = _arc(p, m, q, a, key)
                s1, s0, c1, c0 = math.sin(a0 + sw), math.sin(a0), math.cos(a0 + sw), math.cos(a0)
                I1, I2, I3 = s1 - s0, sw / 2 + (s1 * c1 - s0 * c0) / 2, (s1 - s1 ** 3 / 3) - (s0 - s0 ** 3 / 3)          # integrals of cos, cos^2, cos^3
                A += r * (c[0] * I1 + r * I2)
                M += r * (c[0] ** 2 * I1 + 2 * c[0] * r * I2 + r * r * I3) / 2
            else:
                A += (p[0] + q[0]) / 2 * (q[1] - p[1])
                M += (p[0] ** 2 + p[0] * q[0] + q[0] ** 2) / 6 * (q[1] - p[1])
        self.area, self.moment = abs(A), abs(M)

    def face(self):
        from build123d import Edge, Face, Wire
        return Face(Wire([Edge.make_three_point_arc(p, m, q) if m else Edge.make_line(p, q) for p, m, q in self.segs]))


def _face_plane(normal, w0, d):
    """(plane, sign) whose local (x, y) are the (u, v) of the face axes; y -> (x, z) is left-handed, so it is drawn on the far side facing -y"""
    from build123d import Plane
    if normal[0]:
        return Plane(origin=(w0, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
    if normal[1]:
        return Plane(origin=(0, w0 + d, 0), x_dir=(1, 0, 0), z_dir=(0, -1, 0))
    return Plane(origin=(0, 0, w0))


def hull_arcs(circles):
    """convex hull of circles [(u, v, r)] as [(u, v, r, start, sweep)] counter-clockwise (radians), straight tangents between them, and its exact area"""
    cs = [c for i, c in enumerate(circles) if not any(
        math.dist(c[:2], o[:2]) + c[2] <= o[2] + 1e-9 and (j < i or math.dist(c[:2], o[:2]) + o[2] > c[2] + 1e-9) for j, o in enumerate(circles) if j != i)]
    if len(cs) == 1:
        return [(*cs[0], 0.0, 2 * math.pi)], math.pi * cs[0][2] ** 2
    brk = []      # directions in which two circles reach equally far: the only places the outermost circle can change
    for i, (x1, y1, r1) in enumerate(cs):
        for x2, y2, r2 in cs[i + 1:]:
            D0, ph = math.hypot(x1 - x2, y1 - y2), math.atan2(y1 - y2, x1 - x2)
            if abs(r2 - r1) <= D0:
                h = math.acos((r2 - r1) / D0)
                brk += [(ph - h) % (2 * math.pi), (ph + h) % (2 * math.pi)]
    brk.sort()
    spans = []
    for k, a0 in enumerate(brk):
        a1 = brk[k + 1] if k + 1 < len(brk) else brk[0] + 2 * math.pi
        if a1 - a0 < 1e-9:
            continue
        m = (a0 + a1) / 2
        i = max(range(len(cs)), key=lambda j: cs[j][0] * math.cos(m) + cs[j][1] * math.sin(m) + cs[j][2])
        if spans and spans[-1][0] == i:
            spans[-1][2] = a1
        else:
            spans.append([i, a0, a1])
    if len(spans) > 1 and spans[0][0] == spans[-1][0]:
        last = spans.pop()
        spans[0][1] = last[1] - 2 * math.pi
    arcs = [(*cs[i], a0, a1 - a0) for i, a0, a1 in spans]
    ends = [(x + r * math.cos(t), y + r * math.sin(t)) for x, y, r, a0, sw in arcs for t in (a0, a0 + sw)]
    area = sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(ends, ends[1:] + ends[:1])) / 2 + sum(r * r * (sw - math.sin(sw)) / 2 for _, _, r, _, sw in arcs)
    return arcs, area


def _hull_wire(arcs):
    from build123d import Edge, Wire
    if len(arcs) == 1:
        x, y, r, _, _ = arcs[0]
        from build123d import Pos
        return Wire([Pos(x, y) * Edge.make_circle(r)])
    at = lambda x, y, r, t: (x + r * math.cos(t), y + r * math.sin(t))
    edges = []
    for k, (x, y, r, a0, sw) in enumerate(arcs):
        if r > 1e-9:
            edges.append(Edge.make_three_point_arc(at(x, y, r, a0), at(x, y, r, a0 + sw / 2), at(x, y, r, a0 + sw)))
        n = arcs[(k + 1) % len(arcs)]
        p, q = at(x, y, r, a0 + sw), at(*n[:3], n[3])
        if math.dist(p, q) > 1e-7:
            edges.append(Edge.make_line(p, q))
    return Wire(edges)


def _box(a, body):
    from build123d import Box, Pos
    lo, sz = a.vec("min"), a.vec("size")
    if min(sz) <= 0:
        a.fail(f"size must be positive, got {[round(v, 6) for v in sz]}")
    return Pos(*[l + s / 2 for l, s in zip(lo, sz)]) * Box(*sz), sz[0] * sz[1] * sz[2]


def _cylinder(a, body):
    from build123d import Cylinder, Plane, Pos
    r, L = a.num("d", positive=True) / 2, a.num("length", positive=True)
    return Plane(origin=a.vec("base"), z_dir=a.aim()).location * (Pos(0, 0, L / 2) * Cylinder(r, L)), math.pi * r * r * L


def _prism(a, body):
    from build123d import extrude
    w0, d = a.num("from"), a.num("depth", positive=True)
    pr = _Profile(a, "points", "round" in a.f)
    return _face_plane(a.axis("normal", signed=False), w0, d).location * extrude(pr.face(), amount=d, dir=(0, 0, 1)), pr.area * d


def _frame(at, ax):
    """local z along ax, local x along the face axis u of CONTRACT.md where ax is a coordinate axis"""
    from build123d import Plane
    x = (1, 0, 0) if abs(ax[0]) < 0.9 else (0, 1, 0)
    k = _dot(x, ax)
    return Plane(origin=at, x_dir=tuple(c - k * n for c, n in zip(x, ax)), z_dir=ax)


def _regular_prism(a, body):
    from build123d import Polygon as BPoly, extrude
    n, ap, L = a.count("n"), a.num("across_flats", positive=True) / 2, a.num("length", positive=True)
    if n < 3:
        a.fail(f"n must be at least 3, got {n}")
    R, t0 = ap / math.cos(math.pi / n), math.pi / n + math.radians(a.num("turn_deg") if "turn_deg" in a.f else 0.0)          # a flat faces u
    pts = [(R * math.cos(t0 + 2 * math.pi * i / n), R * math.sin(t0 + 2 * math.pi * i / n)) for i in range(n)]
    return _frame(a.vec("at"), a.aim()).location * extrude(BPoly(*pts, align=None), amount=L, dir=(0, 0, 1)), n * ap * ap * math.tan(math.pi / n) * L


def _gear(a, body):
    """the tooth form of gear_profile.py (20 degrees unless said, addendum m, dedendum 1.25 m, radial below the base circle) with true arcs and a spline per flank"""
    from build123d import Edge, Face, Wire, extrude
    from .gear_profile import inv
    m, N, L = a.num("module", positive=True), a.count("teeth"), a.num("face", positive=True)
    ph = math.radians(a.num("pressure_deg") if "pressure_deg" in a.f else 20.0)
    if not 0.1 < ph < 0.8:
        a.fail("pressure_deg must be between 6 and 45")
    r = m * N / 2
    rb, ra, rr = r * math.cos(ph), r + m, r - 1.25 * m
    if N < 6 or rr <= 0:
        a.fail(f"teeth must be at least 6, got {N}")
    ta, ts = math.sqrt((ra / rb) ** 2 - 1), math.sqrt(max(0.0, (rr / rb) ** 2 - 1))          # roll angles at the tip and where the flank starts
    half = lambda t: math.pi / (2 * N) + inv(ph) - (t - math.atan(t))
    if half(ta) <= 0 or half(ts) >= math.pi / N:
        a.fail(f"{N} teeth come to a point or run into each other")
    P = lambda ro, t: (ro * math.cos(t), ro * math.sin(t))
    roll = [ts + (ta - ts) * i / 12 for i in range(13)]          # also the spline's parameter: the involute is smooth in it, and is not in arc length at the base circle
    flank = [(rb * math.sqrt(1 + t * t), half(t)) for t in roll]
    E = []
    for k in range(N):
        c = 2 * math.pi * k / N
        up, down = [P(ro, c - h) for ro, h in flank], [P(ro, c + h) for ro, h in reversed(flank)]
        foot, off, nxt = P(rr, c - half(ts)), P(rr, c + half(ts)), c + 2 * math.pi / N - half(ts)
        if rr < rb - 1e-9:
            E.append(Edge.make_line(foot, up[0]))
        E += [Edge.make_spline(up, parameters=roll), Edge.make_three_point_arc(up[-1], P(ra, c), down[0]), Edge.make_spline(down, parameters=[ta - t for t in reversed(roll)])]
        if rr < rb - 1e-9:
            E.append(Edge.make_line(down[-1], off))
        E.append(Edge.make_three_point_arc(off, P(rr, (c + half(ts) + nxt) / 2), P(rr, nxt)))
    # one involute sweeps rb^2 t^3 / 6 about the centre; tip and root arcs sweep their sectors
    area = N * (ra * ra * half(ta) + rb * rb * (ta ** 3 - ts ** 3) / 3 + rr * rr * (math.pi / N - half(ts)))
    return _frame(a.vec("at"), a.aim()).location * extrude(Face(Wire(E)), amount=L, dir=(0, 0, 1)), area * L


def _hull_prism(a, body):
    from build123d import Face, extrude
    w0, d = a.num("from"), a.num("depth", positive=True)
    cs = [(u, v, dd / 2) for u, v, dd in a.rows("circles", 3)]
    if not cs or min(c[2] for c in cs) < 0:
        a.fail("circles needs at least one [u, v, d] with d >= 0")
    arcs, area = hull_arcs(cs)
    if area <= 1e-9:
        a.fail("circles enclose no area")
    return _face_plane(a.axis("normal", signed=False), w0, d).location * extrude(Face(_hull_wire(arcs)), amount=d, dir=(0, 0, 1)), area * d


def _spin(rw, at, z_dir):
    """full revolution of an (r, w) ring about the line through `at` along z_dir"""
    from build123d import Axis, Plane, Polygon as BPoly, revolve
    return Plane(origin=at, z_dir=z_dir).location * revolve(Plane.XZ * BPoly(*rw, align=None), axis=Axis.Z)


def _revolve(a, body):
    from build123d import Axis, Plane, revolve
    pr = _Profile(a, "profile", clamp=True)
    if pr.poly.bounds[0] < -1e-6:
        a.fail("profile radii must not be negative")
    return Plane(origin=a.vec("at"), z_dir=a.axis(signed=False)).location * revolve(Plane.XZ.location * pr.face(), axis=Axis.Z), 2 * math.pi * pr.moment      # Pappus


def _tilt_at(body, at, ax):
    """tan of the angle between the drill and the normal of the face `at` lies on (0 when no face is there)"""
    for fc in body.faces():
        bb = fc.bounding_box()
        if all(l - 1e-3 <= p <= h + 1e-3 for l, p, h in zip(bb.min, at, bb.max)) and fc.distance_to(tuple(at)) < 1e-3:
            c = abs(_dot(tuple(fc.normal_at(tuple(at))), ax))
            if c > 1e-3:
                return math.sqrt(max(0.0, 1 - c * c)) / c
    return 0.0


def _hole_at(a, body):
    """-> (tool, V, spare): V is what the hole removes at most, spare the part of the tool that only ever clears air (past the far side, and behind a slanted face)"""
    from build123d import Cylinder, Pos
    f, at, ax = a.f, a.vec("at"), a.aim()
    if ("thread" in f and f["thread"] is not None) == (f.get("d") is not None):
        a.fail("missing 'd' (or give thread instead)" if f.get("d") is None else "give d or thread, not both (the thread sets its tapping drill)")
    if f.get("thread"):
        try:
            a.thread = tap_drill(f["thread"])
        except ValueError as e:
            a.fail(str(e))
    r = (a.thread["drill_mm"] if f.get("thread") else a.num("d", positive=True)) / 2
    if body is None:
        a.fail("a hole needs a body before it")
    if bool(f.get("through")) == (f.get("depth") is not None):
        a.fail("give either depth or through")
    over = 0.0
    if f.get("through"):
        bb = body.bounding_box()
        L = sum(max(c * l, c * h) for c, l, h in zip(ax, bb.min, bb.max)) - sum(c * p for c, p in zip(ax, at))      # how far the body reaches along the drilling direction
        if L <= 1e-6:
            a.fail("the hole drills away from the body (axis is the drilling direction, into the part)")
        over = 0.05      # clear of the far face
    else:
        L = a.num("depth", positive=True)
    cb, cs = f.get("cbore"), f.get("csk")
    if cb and cs:
        a.fail("give cbore or csk, not both")
    R, prof, V = r, None, math.pi * r * r * L
    if cb or cs:
        R = a.num("d", cb or cs, positive=True) / 2
        if R <= r:
            a.fail(f"the {'cbore' if cb else 'csk'} diameter {2 * R:g} must be larger than the hole {2 * r:g}")
        if cb:
            h = a.num("depth", cb, positive=True)
            V, prof = V + math.pi * (R * R - r * r) * h, [(R, h), (r, h)]
        else:
            ang = a.num("angle_deg", cs)
            if not 0 < ang < 180:
                a.fail(f"csk angle_deg must be between 0 and 180, got {ang:g}")
            h = (R - r) / math.tan(math.radians(ang / 2))
            V, prof = V + math.pi * h * ((R * R + R * r + r * r) / 3 - r * r), [(R, 0), (r, h)]
        if h >= L:
            a.fail(f"the {'cbore' if cb else 'csk'} is {h:g} deep but the hole only {L:g}")
    back = R * _tilt_at(body, at, ax)          # a slanted face: start far enough back that the whole mouth is open
    back = back + 0.01 if back > 1e-6 else 0.0
    if back > 20 * R:
        a.fail("the hole runs along the surface it starts on")
    if prof:
        tool = _spin(_ring([(0, -back), (R, -back), *prof, (r, L + over), (0, L + over)], a, "hole")[0], at, ax)
    else:
        tool = _frame(at, ax).location * (Pos(0, 0, (L + over - back) / 2) * Cylinder(r, L + over + back))
    eps = back + 1e-3
    if any(s.is_inside(tuple(p - eps * c for p, c in zip(at, ax)), 1e-6) for s in body.solids()):
        a.fail("the hole starts inside the material, so no drill can reach it (at must be on the surface)")
    if back:
        V += math.pi * R * R * back          # at most: how much of the slanted mouth is metal depends on the face
        return tool, V, math.pi * r * r * over
    return tool, V, math.pi * r * r * over


_SOLID = {"box": _box, "cylinder": _cylinder, "prism": _prism, "hull_prism": _hull_prism, "revolve": _revolve, "regular_prism": _regular_prism, "gear": _gear, "hole_at": _hole_at}


# ---- named edge selections. OCP directly: build123d's per-point wrappers made one selection cost ten booleans, and an optimizer makes hundreds

_dot = lambda a, b: a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
_cross = lambda a, b: (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(v):
    n = math.sqrt(_dot(v, v))
    return (v[0] / n, v[1] / n, v[2] / n) if n > 1e-14 else (0.0, 0.0, 0.0)


def _normal(surf, u, v):
    from OCP.gp import gp_Pnt, gp_Vec
    p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
    surf.D1(u, v, p, du, dv)
    return _unit(_cross((du.X(), du.Y(), du.Z()), (dv.X(), dv.Y(), dv.Z())))


class _Side:
    """one face of an edge: outward normal and the in-face direction away from the edge, at a curve parameter"""

    def __init__(self, edge, face):
        from OCP.BRepAdaptor import BRepAdaptor_Curve2d, BRepAdaptor_Surface
        from OCP.TopAbs import TopAbs_REVERSED
        self.face, self.c2, self.surf = face, BRepAdaptor_Curve2d(edge, face), BRepAdaptor_Surface(face)
        self.fs = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0
        self.es = -1.0 if edge.Orientation() == TopAbs_REVERSED else 1.0

    def at(self, t, tangent):
        q = self.c2.Value(t)
        n = _normal(self.surf, q.X(), q.Y())
        n = (n[0] * self.fs, n[1] * self.fs, n[2] * self.fs)
        d = _unit(_cross(n, tangent))      # the face lies to the left of its oriented boundary, seen from outside
        return n, (d[0] * self.es, d[1] * self.es, d[2] * self.es)


def _edge_sides(solid):
    """{edge: (TopoDS edge, side, side)} for every edge where two different faces meet"""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    m = {}
    for fc in solid.faces():
        ex = TopExp_Explorer(fc.wrapped, TopAbs_EDGE)
        while ex.More():
            e = TopoDS.Edge_s(ex.Current()) if hasattr(TopoDS, "Edge_s") else TopoDS.Edge(ex.Current())
            if not BRep_Tool.Degenerated_s(e):
                m.setdefault(hash(e), []).append((e, fc.wrapped))
            ex.Next()
    out = []
    for e in solid.edges():
        fs = m.get(hash(e.wrapped), [])
        if len(fs) == 2 and not fs[0][1].IsSame(fs[1][1]):
            out.append((e, _Side(*fs[0]), _Side(*fs[1])))
    return out


def _samples(x, ts=(0.5, 0.04, 0.96, 0.27, 0.73)):
    """points a hair inside each face beside the edge, with the face normals: ((p1, n1), (p2, n2), turn), turn < 0 convex, > 0 concave, 0 smooth"""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.gp import gp_Pnt, gp_Vec
    e, s1, s2 = x
    c = BRepAdaptor_Curve(e.wrapped)
    a, b = c.FirstParameter(), c.LastParameter()
    for t in ts:
        t, p, v = a + (b - a) * t, gp_Pnt(), gp_Vec()
        c.D1(t, p, v)
        m, tg = (p.X(), p.Y(), p.Z()), _unit((v.X(), v.Y(), v.Z()))
        eps = min(0.01, v.Magnitude() * (b - a) * 0.02)
        (n1, d1), (n2, d2) = s1.at(t, tg), s2.at(t, tg)
        yield (tuple(q + eps * d for q, d in zip(m, d1)), n1), (tuple(q + eps * d for q, d in zip(m, d2)), n2), _dot(d1, n2)


def _tool_faces(entry):
    """a feature's tool faces prepared for many point queries (kept with the feature)"""
    if "faces" not in entry:
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
        from OCP.ShapeAnalysis import ShapeAnalysis_Surface
        entry["faces"] = []
        for tl in entry["tools"]:
            for fc in tl.faces():
                bb = fc.bounding_box()
                entry["faces"].append((tuple(v - 2e-3 for v in bb.min), tuple(v + 2e-3 for v in bb.max), ShapeAnalysis_Surface(BRep_Tool.Surface_s(fc.wrapped)),
                                       BRepAdaptor_Surface(fc.wrapped), BRepTopAdaptor_FClass2d(fc.wrapped, 1e-6)))
    return entry["faces"]


def _on(entry, p, n):
    """does any face this feature's tools made pass through p with normal +-n"""
    x, y, z = p
    for (x0, y0, z0), (x1, y1, z1), sas, surf, cls in _tool_faces(entry):
        if x0 <= x <= x1 and y0 <= y <= y1 and z0 <= z <= z1:
            from OCP.gp import gp_Pnt
            from OCP.TopAbs import TopAbs_OUT
            uv = sas.ValueOfUV(gp_Pnt(*p), 1e-6)
            if sas.Gap() < 1e-3 and abs(_dot(_normal(surf, uv.X(), uv.Y()), n)) > 1 - 1e-4 and cls.Perform(uv) != TopAbs_OUT:
                return True
    return False


def _edge_spec(which, fail):
    """a selection in dict form ("vertical" is {"parallel": "z"}), or a loud error before anything is tried"""
    if which == "vertical":
        return {"parallel": "z"}
    if which == "all":
        return {}
    form = set(which) if isinstance(which, dict) else None
    if form in ({"parallel"}, {"parallel", "of"}) and which["parallel"] in _AXES and isinstance(which.get("of", ""), str):
        return which
    if form == {"between"} and isinstance(which["between"], (list, tuple)) and len(which["between"]) == 2 and all(isinstance(x, str) for x in which["between"]):
        return which
    fail("edges must be 'vertical', 'all', {'parallel': 'x'|'y'|'z'[, 'of': id]} or {'between': [id, id]}, or a list of edges named from a sketch (named selections, not indices)")


def select_edges(solid, spec, made):
    """[(edge, side, side)] of `solid` for a selection from _edge_spec; smooth edges and the seams of round faces are never selected"""
    from build123d import Axis
    xs = _edge_sides(solid)
    if "parallel" in spec:
        keep = set(solid.edges().filter_by({"x": Axis.X, "y": Axis.Y, "z": Axis.Z}[spec["parallel"]]))
        xs = [x for x in xs if x[0] in keep]
    xs = [x for x in xs if abs(next(_samples(x, (0.5,)))[2]) > 1e-3]
    if "of" in spec:
        o = made[spec["of"]]
        xs = [x for x in xs if any(_on(o, *p) and _on(o, *q) for p, q, _ in _samples(x))]
    if "between" in spec:
        A, B = (made[i] for i in spec["between"])

        def owner(p, n):
            a, b = _on(A, p, n), _on(B, p, n)
            return None if a == b else "A" if a else "B"
        xs = [x for x in xs if any({owner(*p), owner(*q)} == {"A", "B"} for p, q, _ in _samples(x))]
    return xs


def _blend_volume(xs, r, kind):
    """(signs of the edges as a set, closed-form volume change or None): a fillet on a straight edge between planes meeting at angle q changes
    r^2 (cot(q/2) - (pi - q)/2) per mm, a chamfer r^2 sin(q)/2; less on an outside edge, more on an inside one. Exact for an edge with square
    ends and no selected neighbour, so it is recorded, not enforced. None when an edge is curved."""
    from build123d import GeomType
    signs, total = set(), 0.0
    for x in xs:
        (p1, n1), (p2, n2), turn = next(_samples(x, (0.5,)))
        signs.add(1 if turn > 0 else -1)
        if total is None or x[0].geom_type != GeomType.LINE or any(sd.surf.GetType().name != "GeomAbs_Plane" for sd in x[1:]):
            total = None
            continue
        q = math.pi - math.acos(max(-1.0, min(1.0, _dot(n1, n2))))
        per = r * r * (1 / math.tan(q / 2) - (math.pi - q) / 2) if kind == "fillet" else r * r * math.sin(q) / 2
        total += math.copysign(per * x[0].length, turn)
    return signs, total


def _refs(f):
    """names this feature refers to"""
    e, out = f.get("edges"), [f.get("sketch"), f.get("of")]
    for q in e if isinstance(e, (list, tuple)) else [e]:
        if isinstance(q, dict):
            out += [q.get("of"), q.get("hole"), *(q.get("between") or [])]
    if isinstance(f.get("sections"), (list, tuple)):
        out += [q.get("sketch") for q in f["sections"] if isinstance(q, dict)]
    return [x for x in out if isinstance(x, str)] + M.refs(f)


def _sketched(f, sk, P):
    """(tool, closed-form volume) of a revolve or loft drawn in sketches; sk finds the sketch a dict names"""
    fid = f["id"]
    if f["type"] == "revolve":
        s, pl = sk(f)
        tool, want = X.revolved(s, _need(f, "outer", fid), _need(f, "axis", fid), _num(f.get("angle_deg", 360), P, f"feature {fid} angle_deg"))
        return pl.location * tool, want
    secs = []
    for q in _need(f, "sections", fid):
        s, pl = sk(q)
        if set(q) not in ({"sketch", "outer"}, {"sketch", "circle"}):
            raise FeatureError(f"feature {fid}: a loft section is a sketch with outer or circle, got {sorted(q)}")
        if "circle" in q:
            if q["circle"] not in s.circles:
                raise FeatureError(f"feature {fid}: sketch {q['sketch']} has no circle {q['circle']!r}")
            secs.append((pl, (s.get(s.circles[q["circle"]][0]), s.r(q["circle"]))))
            continue
        if any(n not in s.lines for n in q["outer"]):
            raise FeatureError(f"feature {fid}: a loft outline is made of lines, and {q['outer']} are not all lines of {q['sketch']}")
        X.chain(s, q["outer"])
        secs.append((pl, s.loop(q["outer"])))
    return X.lofted(secs)


def _solids(x):
    return [] if x is None else list(x.solids())


def _sketch_numbers(sk, P, fid):
    """a sketch job with every numeric field evaluated, so sketches take expressions too; names of points, lines, arcs and circles are left alone"""
    n = lambda v: v if v is None else _num(v, P, f"sketch {fid}")
    sk = dict(sk)
    if "points" in sk:
        sk["points"] = {k: [n(x), n(y)] for k, (x, y) in sk["points"].items()}
    if "circles" in sk:
        sk["circles"] = {k: [c, n(r)] for k, (c, r) in sk["circles"].items()}
    if "ellipses" in sk:
        sk["ellipses"] = {k: [v[0], *map(n, v[1:])] for k, v in sk["ellipses"].items()}
    if "constraints" in sk:
        sk["constraints"] = [{k: n(v) if k in ("x", "y", "d", "r", "deg", "k") else v for k, v in c.items()} for c in sk["constraints"]]
    return sk


def _body(x):
    """boolean results come back as Part, Compound or a list; always one shape"""
    from build123d import Compound
    return Compound(list(x)) if isinstance(x, (list, tuple)) else x


def build(job, params=None, fast=False):
    """run the history. Returns {"solid", "history": [...], "params", "threads": [{"id", "callout", "count", "drill_mm", "major_mm", "depth_mm", "at", "dir"}], "ok", "error"}. history rows: id, type, volume_mm3, delta_mm3, bbox_mm, checks.
    fast=True leaves out the per-feature bounding box and validity check (the final solid is still checked); every add/cut/volume check stays."""
    from build123d import Pos, Cylinder, Polygon as BPoly, extrude, Rot, Plane
    from shapely.geometry import Polygon as SPoly
    try:
        P = resolve(job, params)
    except FeatureError as e:
        return {"solid": None, "history": [], "params": {**job.get("params", {}), **(params or {})}, "threads": [], "ok": False, "error": f"FeatureError: {e}"}
    uneven, threads = [], {}          # pattern copies that did not do what the patterned feature did; tapped holes
    patterned = {f["of"] for f in job.get("features", []) if str(f.get("type")).startswith("pattern") and isinstance(f.get("of"), str)}
    single, snaps = M.grouped(job.get("features", [])), []          # features a later group copies, and every feature's body before and after
    sketches, solid, hist, made, skipped = {}, None, [], {}, set()
    names, valid = {}, None          # extrudes and holes as edge names need them; validity of the solid so far, None when not looked at
    ok, err, volume, pending, at_fault = True, None, 0.0, [], None
    merged = None          # how far apart the last boolean had to take surfaces as one

    def rec(f, new, extra=None, vol=None):
        nonlocal solid, volume, valid, merged
        new = _body(new)
        vol, old = new.volume if vol is None else vol, volume
        row = {"id": f["id"], "type": f["type"], "volume_mm3": _round(vol), "delta_mm3": _round(vol - old)}
        valid = None if fast else bool(new.is_valid)
        if not fast:
            sz = new.bounding_box().size
            row.update(bbox_mm=[round(v, 3) for v in (sz.X, sz.Y, sz.Z)], valid=valid)
        row.update({**(extra or {}), **(merged or {})})
        merged = None
        snaps.append((f["id"], solid, new))
        solid, volume = new, vol
        hist.append(row)
        return row

    def sk(d):
        if _need(d, "sketch", fid) not in sketches:
            raise FeatureError(f"feature {fid}: no sketch named {d['sketch']!r} before it")
        return sketches[d["sketch"]]

    def skip(f, why):
        skipped.add(f["id"])
        hist.append({"id": f["id"], "type": f.get("type"), "skipped": why})

    def place(f, groups, V, cut, extra=None):
        """add or cut `groups` (one list of tools per copy, closed-form volume V each). No copy can change the body by more than V, so a total
        above (n - 1) V proves that every copy did something, and a total of n V that each did all of it; otherwise each copy is measured."""
        alone = not fast or f["id"] in single
        if pending and (alone or pending[0][3] != cut):
            flush()
        pending.append((f, groups, V, cut, extra))
        if alone:
            flush()

    def flush():
        """apply the waiting same-sign features in one boolean; when the volumes do not prove every one of them good, apply them one by one"""
        todo, pending[:] = list(pending), []
        nonlocal at_fault
        if not todo:
            return
        cut = todo[0][3]
        if cut and solid is None:
            at_fault = todo[0][0]
            raise FeatureError(f"feature {at_fault['id']}: a cut needs a body before it")
        if len(todo) > 1:
            tools = [tl for _, groups, *_ in todo for g in groups for tl in g]
            strict = [V for f, _, V, *_ in todo if cut or not f.get("allow_overlap")]
            total = sum(V * len(groups) for _, groups, V, *_ in todo)
            at_fault = todo[-1][0]
            new = boolean(tools, cut)
            vol = new.volume
            at_fault = None
            d = volume - vol if cut else vol - volume
            sl = min(1e-6, 1e-4 * min(V for _, _, V, *_ in todo))
            full = abs(d - total) <= 1e-7 * total + sl
            need = any(f["id"] in patterned or f["type"].startswith("pattern") for f, *_ in todo)          # these have to be known one by one
            if vol > 1e-6 and (full or not need and total - min(strict, default=total) + sl < d <= total * (1 + 1e-6) + sl):
                for f, groups, V, *_ in todo:
                    made[f["id"]]["did"] = V * (len(groups) + f["type"].startswith("pattern")) if full else None
                for f, groups, V, _, extra in todo[:-1]:
                    hist.append({"id": f["id"], "type": f["type"], "expected_mm3": _round(V * len(groups)), "batched": True, **(extra or {})})
                f, groups, V, _, extra = todo[-1]
                rec(f, new, {"expected_mm3": _round(V * len(groups)), "batched": True, **(extra or {})}, vol)
                return
        for item in todo:
            apply(*item)

    def boolean(tools, cut):
        nonlocal merged
        new, merged = KX.combine(solid, tools, "cut" if cut else "add", fast)
        return new

    def intersect(f, tool, V):
        """keep what the body and this tool share; V is the tool's closed-form volume, and no result is larger than either"""
        nonlocal merged
        if solid is None:
            raise FeatureError(f"feature {f['id']}: an intersect needs a body before it")
        was = volume
        new, merged = KX.combine(solid, [tool], "intersect", fast)
        if not new.solids() or new.volume <= 1e-6:
            raise FeatureError(f"feature {f['id']}: the body and this solid share nothing")
        row = rec(f, new)
        made[f["id"]], names[f["id"]] = {"tools": [tool], "cut": True, "volume": V}, {**names.get(f["id"], {}), "tool": tool}
        row["check_removes_material"] = was - volume > 1e-6
        if not row["check_removes_material"]:
            raise FeatureError(f"feature {f['id']}: the body lies wholly inside this solid, so the intersect does nothing")
        row["check_closed_form"] = volume <= V * (1 + 1e-6) + 1e-6
        if not row["check_closed_form"]:
            raise FeatureError(f"feature {f['id']}: {volume:.3f} mm3 is left, more than the solid's own {V:.3f}")

    def apply(f, groups, V, cut, extra):
        nonlocal at_fault
        at_fault = f
        fid, before, want = f["id"], solid, V * len(groups)
        was_vol = volume
        row = rec(f, boolean([tl for g in groups for tl in g], cut), extra)
        d = was_vol - volume if cut else volume - was_vol
        row["expected_mm3"] = _round(want)
        if d <= 1e-6 and cut:
            raise FeatureError(f"feature {fid}: the cut removed no material (tool misses the body)")
        if cut and volume <= 1e-6:
            raise FeatureError(f"feature {fid}: the cut removed the whole body")
        if d <= 1e-6 and not f.get("allow_overlap"):
            raise FeatureError(f"feature {fid}: the {f['type']} added no material (it lies inside the body; say allow_overlap if that is meant)")
        row["check_removes_material" if cut else "check_adds_material"] = True
        sl = min(1e-3, 1e-3 * V)          # kernel noise on a large body, and never as much as one copy of a tiny feature
        row["check_closed_form"] = -sl <= d <= want * (1 + 1e-3) + made[fid].get("spare", 0.0) + sl
        if not row["check_closed_form"]:
            raise FeatureError(f"feature {fid}: {'removed' if cut else 'added'} {d:.3f} mm3, outside the closed-form 0 to {want:.3f}")
        made[fid]["did"] = d
        made[fid]["around"] = None if f["type"].startswith("pattern") else (before, solid)
        if f["type"].startswith("pattern"):
            per = made[f["of"]]["did"]
            made[fid]["did"] = per + d
            if abs(d - len(groups) * per) > 1e-6 * want + sl or abs(per - V) > 1e-6 * V + sl:
                now = was = before
                for i, g in enumerate(groups):
                    now = _body(was - g if cut else was + g)
                    did, before_it, was = abs(now.volume - was.volume), was, now
                    same = abs(did - per) <= 1e-3 * per
                    if not same and made[f["of"]].get("around"):          # round a curved wall the kernel's quick volume of one cut is off by up to 2 % from copy to copy: integrate again to 1e-6
                        first = abs(_exact_volume(made[f["of"]]["around"][0]) - _exact_volume(made[f["of"]]["around"][1]))
                        same = abs(abs(_exact_volume(now) - _exact_volume(before_it)) - first) <= 1e-3 * first
                    if did < 1e-6 and not f.get("allow_overlap") or not f.get("uneven") and not same:
                        why = (f"feature {fid}: copy {i + 2} of {len(groups) + 1} {'removes' if cut else 'adds'} " + ("no material" if did < 1e-6 else f"{did:.3f} mm3") +
                               f" where {f['of']!r} {'removed' if cut else 'added'} {per:.3f}: it misses or runs off the body, or overlaps another copy "
                               "(uneven: true allows copies that differ, never one that does nothing)")
                        if f["type"] != "pattern_linear":
                            raise FeatureError(why)
                        uneven.append(why)          # a loose body, found at the end, is the better reason
                        break
        at_fault = None

    for f in [*job.get("features", []), {"id": "the end", "type": _END}]:
        fid = f.get("id") or f"f{len(hist)}"
        f = {**f, "id": fid}
        t = f.get("type")
        try:
            if t != _END and (fid in made or fid in sketches or fid in skipped):
                raise FeatureError(f"feature {fid}: two features have this id")
            _known(f)
            if f.get("skip_if") is not None and _num(f["skip_if"], P, f"feature {fid} skip_if") <= 0:
                skip(f, f"skip_if {f['skip_if']} <= 0")
                continue
            gone = [x for x in _refs(f) if x in skipped]
            if gone:
                skip(f, f"{gone[0]} was skipped")
                continue
            if t == "sketch":
                s = K.from_job(_sketch_numbers({k: f[k] for k in ("points", "lines", "circles", "arcs", "ellipses", "ellipse_arcs", "constraints") if k in f}, P, fid), P)
                rep = s.solve()
                if rep["status"] != "fully_constrained" and not (rep["status"] == "over_constrained" and rep["dof"] == 0):          # said twice, and both agree to 1e-9: one shape
                    raise FeatureError(f"sketch {fid} is {rep['status']} (dof {rep.get('dof')}, culprit {rep.get('culprit')}, free {rep.get('free')})")
                sketches[fid] = (s, _plane(f, P))
                hist.append({"id": fid, "type": "sketch", "status": rep["status"], "dof": rep.get("dof"), "plane": f.get("plane", "XY"), **({"said_twice": rep["redundant"]} if rep.get("redundant") else {})})
                continue
            if t not in _BATCH:
                flush()
            if t == _END:
                break
            if t in ("extrude", "hole"):
                s, pl = sk(f)
                sid = f["sketch"]
                cut = t == "hole" or f.get("mode", "add") == "cut"
                depth = 1e4 if f.get("through") else _num(_need(f, "depth", fid), P, f"feature {fid} depth")
                if depth <= 0:
                    raise FeatureError(f"feature {fid}: depth must be positive, got {depth}")
                z0 = -depth / 2 if f.get("symmetric") else 0.0
                tool, area = None, 0.0
                draft = f.get("draft_deg", 0.0)
                draft = {k: _num(v, P, f"feature {fid} draft_deg") for k, v in draft.items()} if isinstance(draft, dict) else _num(draft, P, f"feature {fid} draft_deg")
                circles = f.get("circles") or ([f["circle"]] if "circle" in f else [])
                names[fid] = {"sketch": s, "plane": pl, "z0": z0, "depth": depth, "draft": draft}
                if draft:
                    if f.get("through") or f.get("symmetric") or len(circles) + ("outer" in f) != 1:
                        raise FeatureError(f"feature {fid}: draft_deg works on one outline or one circle with a stated depth on one side of the sketch")
                    if circles and circles[0] not in s.circles:
                        raise FeatureError(f"feature {fid}: sketch {sid} has no circle {circles[0]!r}")
                    tool, v = M.leaned_by_side(s, f, depth, draft) if isinstance(draft, dict) else X.drafted([(s.get(s.circles[circles[0]][0]), s.r(circles[0]))] if circles else X.chain(s, f["outer"]), depth, draft)
                    area, circles = v / depth, []
                elif t == "extrude" and "outer" in f:
                    for ln in f["outer"]:
                        if ln not in s.lines and ln not in s.arcs and ln not in s.ellipses and ln not in s.ellipse_arcs:
                            raise FeatureError(f"feature {fid}: sketch {sid} has no line {ln!r}")
                    segs = X.chain(s, f["outer"], True)
                    if any(g[0] != "line" for g in segs):
                        tool, area = extrude(X.face(segs), amount=depth, dir=(0, 0, 1)), X.moments(segs)[0]
                        X._same(tool, area * depth, f"feature {fid}")
                    else:
                        pts = s.loop(f["outer"])
                        tool = extrude(BPoly(*pts, align=None), amount=depth, dir=(0, 0, 1))      # a clockwise outline faces down, and would go the other way
                        area = SPoly(pts).area
                    tool = Pos(0, 0, z0) * tool
                for c in circles:
                    if c not in s.circles:
                        raise FeatureError(f"feature {fid}: sketch {sid} has no circle {c!r}")
                    (cx, cy), r = s.get(s.circles[c][0]), s.r(c)
                    cyl = Pos(cx, cy, z0 + depth / 2) * Cylinder(r, depth)
                    if t == "extrude" and not cut and "outer" in f and f.get("holes_in_profile", True) and tool is not None:
                        tool = tool - cyl      # a circle listed with an outline is a hole in that profile
                        area -= math.pi * r * r
                    else:
                        tool = cyl if tool is None else tool + cyl
                        area += math.pi * r * r
                if tool is None:
                    raise FeatureError(f"feature {fid}: nothing to extrude (give outer and/or circles)")
                tool = pl.location * tool
                if f.get("mode") == "intersect":
                    if f.get("through") and not f.get("symmetric") and not f.get("one_sided"):
                        raise FeatureError(f"feature {fid}: an intersect through everything has to say symmetric: true, or one_sided: true when what lies behind the sketch goes")
                    intersect(f, tool, area * depth)
                    continue
                if cut and solid is None:
                    raise FeatureError(f"feature {fid}: a cut needs a body before it")
                new = boolean([tool], cut)
                was = volume
                row = rec(f, new)
                d = volume - was          # the checks use this, not the rounded row
                made[fid] = {"tools": [tool], "cut": cut, "volume": area * depth, "did": abs(d)}
                names[fid]["tool"] = tool
                if cut:
                    row["check_removes_material"] = d < -1e-6
                    if not row["check_removes_material"]:
                        raise FeatureError(f"feature {fid}: the cut removed no material (tool misses the body)")
                    if f.get("through") and not f.get("symmetric") and not f.get("one_sided"):
                        back = new & (pl.location * Pos(0, 0, -depth) * pl.location.inverse() * tool)      # the same tool behind the sketch plane
                        left = sum(s.volume for s in back.solids()) if back else 0.0
                        row["check_goes_through"] = left <= 1e-6
                        if not row["check_goes_through"]:
                            raise FeatureError(f"feature {fid}: marked through, but it is cut on one side of its sketch plane only and {left:.3f} mm3 of the body is still in "
                                               "its way behind the plane: add symmetric: true, move the sketch to the face, or say one_sided: true")
                else:
                    row["check_adds_material"] = d > 1e-6
                    if not row["check_adds_material"]:
                        raise FeatureError(f"feature {fid}: the extrude added no material")
                    want = area * depth      # closed form; an add that overlaps the body adds less, never more
                    row["expected_mm3"] = _round(want)
                    row["check_closed_form"] = d <= want * (1 + 1e-3)
                    if not row["check_closed_form"]:
                        raise FeatureError(f"feature {fid}: added {row['delta_mm3']} mm3, more than area x depth {want:.3f}")
                continue
            if M.takes(f):
                flush()
                kind, new, x = M.run(f, _Args(f, P), solid, sk, made, names, snaps)
                if kind == "body":
                    was = volume
                    row = rec(f, new, x)
                    row["check_changes_body"] = abs(volume - was) > 1e-9 * was or t == "draft"          # a draft about a plane half way up may give as much as it takes
                    if not row["check_changes_body"]:
                        raise FeatureError(f"feature {fid}: the {t} changed nothing")
                    continue
                if f.get("mode") == "intersect":
                    intersect(f, new, x)
                    continue
                cut = f.get("mode", "add") == "cut"
                made[fid] = {"tools": [new], "cut": cut, "volume": x}
                names.setdefault(fid, {})["tool"] = new
                place(f, [[new]], x, cut)
                continue
            if t == "loft" or _from_sketch(f):
                tool, want = _sketched(f, sk, P)
                if f.get("mode") == "intersect":
                    flush()
                    intersect(f, tool, want)
                    continue
                cut = f.get("mode", "add") == "cut"
                made[fid] = {"tools": [tool], "cut": cut, "volume": want}
                names.setdefault(fid, {})["tool"] = tool
                place(f, [[tool]], want, cut)
                continue
            if t in _SOLID:
                a = _Args(f, P)
                mode = "cut" if t == "hole_at" else f.get("mode", "add")
                if pending and (mode == "intersect" or pending[0][3] != (mode == "cut")):
                    flush()
                try:
                    tool, want, *spare = _SOLID[t](a, solid)
                except FeatureError:      # it may depend on a waiting feature (a hole from the floor of a pocket), or a waiting one may be the real fault
                    if not pending:
                        raise
                    flush()
                    tool, want, *spare = _SOLID[t](a, solid)
                if not fast and abs(tool.volume - want - sum(spare)) > 1e-5 * want + 1e-6:
                    a.fail(f"the {t} came out as {tool.volume:.6g} mm3, not the closed-form {want + sum(spare):.6g}")
                if mode == "intersect":
                    intersect(f, tool, want)
                    continue
                made[fid] = {"tools": [tool], "cut": mode == "cut", "volume": want, "spare": sum(spare), "overlap": f.get("allow_overlap")}
                names.setdefault(fid, {})["tool"] = tool
                if t == "hole_at" and f.get("thread"):
                    made[fid]["thread"] = {**a.thread, "depth_mm": None if f.get("through") else a.num("depth"), "dir": list(a.aim()), "at": [a.vec("at")]}
                    threads[fid] = made[fid]["thread"]
                place(f, [[tool]], want, mode == "cut")
                continue
            if t in ("fillet", "chamfer"):
                if solid is None:
                    raise FeatureError(f"feature {fid}: no body to {t}")
                a = _Args(f, P)
                size = "d" if t == "chamfer" and "d" in f else "r"
                if size == "d" and "r" in f:
                    a.fail("give r or d, not both")
                r = a.num(size)
                if r < 0:
                    a.fail(f"{size} must not be negative, got {r:g}")
                if r == 0:
                    skip(f, f"{size} = 0")
                    continue
                if isinstance(f.get("edges"), list):          # edges named from a sketch
                    try:
                        edges = X.named_edges(solid, f["edges"], names)
                        new, how = M.rounds_ext.named(solid, t, edges, r)
                    except X.ExtError as e:
                        if f.get("optional"):
                            skip(f, f"optional: {e}")
                            continue
                        raise
                    was = volume
                    row = rec(f, new, {"edges": len(edges), "edge_length_mm": _round(sum(e.length for e in edges)), **how})
                    row["check_removes_material" if volume < was else "check_adds_material"] = True
                    continue
                spec = _edge_spec(f.get("edges", "vertical"), a.fail)
                for x in _refs(f):
                    if x not in made:
                        a.fail(f"no earlier solid feature named {x!r}")
                try:
                    xs = select_edges(solid, spec, made)
                    edges = [x[0] for x in xs]
                    if not edges:
                        a.fail(f"no edge matches {f.get('edges', 'vertical')!r}")
                    try:
                        new, how = M.rounds_ext.named(solid, t, edges, r)
                        vol, (signs, want) = new.volume, _blend_volume(xs, r, t)
                        good = new.is_valid and (vol - volume) * (sum(signs) or vol - volume) > 0      # outside edges only lose material, inside edges only gain
                    except Exception as e:      # OpenCascade refuses a radius larger than the geometry allows
                        raise FeatureError(f"feature {fid}: {t} r={r:g} failed ({str(e)[:600]})")
                    if not good:
                        a.fail(f"{t} r={r:g} failed (the result is not a valid changed solid)")
                except FeatureError as e:
                    if f.get("optional"):
                        skip(f, f"optional: {e}")
                        continue
                    raise
                row = rec(f, new, {"edges": len(edges), **how}, vol)
                if want is not None:
                    row["expected_mm3"] = _round(want)
                row["check_removes_material" if row["delta_mm3"] < 0 else "check_adds_material"] = True
                continue
            if str(t).startswith("pattern_"):
                a = _Args(f, P)
                of = _need(f, "of", fid)
                if of not in made:
                    a.fail(f"no earlier extrude or hole named {of!r}" if t == "pattern_linear" else f"no earlier solid feature named {of!r}")
                src = made[of]
                if t == "pattern_linear":
                    n, step = int(a.num("count")), a.vec("step")
                    locs = [Pos(*[v * i for v in step]) for i in range(1, n)]
                elif t == "pattern_rect":
                    du, dv, nu, nv = a.vec("du"), a.vec("dv"), a.count("nu"), a.count("nv")
                    locs = [Pos(*[i * p + j * q for p, q in zip(du, dv)]) for i in range(nu) for j in range(nv) if i or j]
                else:
                    n, pl = a.count("count"), Plane(origin=a.vec("at"), z_dir=a.axis(signed=False)).location
                    locs = [pl * Rot(0, 0, 360.0 * i / n) * pl.inverse() for i in range(1, n)]
                n = len(locs) + 1
                if n == 1:
                    flush()
                    made[fid] = src
                    hist.append({"id": fid, "type": t, "copies": 1, "volume_mm3": _round(volume), "delta_mm3": 0.0})
                    continue
                copies = [[lc * tl for tl in src["tools"]] for lc in locs]
                made[fid] = {**{k: v for k, v in src.items() if k != "faces"}, "tools": src["tools"] + [tl for c in copies for tl in c], "volume": src["volume"] * n, "spare": src.get("spare", 0.0) * n}
                if src.get("thread"):
                    made[fid]["thread"] = threads[fid] = {**src["thread"], "at": src["thread"]["at"] + [list((lc * Pos(*p)).position) for lc in locs for p in src["thread"]["at"]]}
                    threads.pop(of, None)          # now counted with its copies
                place({**f, "allow_overlap": src.get("overlap")}, copies, src["volume"], src["cut"], {"copies": n})
                continue
            raise FeatureError(f"feature {fid}: unknown type {t!r}")
        except Exception as e:      # OpenCascade or a malformed field: still a failed history that names its feature, not a crash inside an optimizer
            bad = at_fault or f
            if not isinstance(e, (FeatureError, X.ExtError, K.SketchError)):
                e = FeatureError(f"feature {bad['id']}: {type(e).__name__}: {str(e)[:120]}")
            ok, err = False, f"{type(e).__name__}: {e}"
            hist.append({"id": bad["id"], "type": bad.get("type"), "error": str(e)})
            break
    if ok and (solid is None or not (solid.is_valid if valid is None else valid)):
        ill = next((h["id"] for h in hist if h.get("valid") is False), None)
        ok, err = False, "the history ends without a valid solid" + (f": it is broken from feature {ill} on" if ill else "")
    if ok and len(solid.solids()) != 1:
        ok, err = False, f"the history ends with {len(solid.solids())} separate bodies"
    if fast and not ok and err.startswith("the history ends with"):
        return build(job, params)          # the quick booleans do not look for surfaces that coincide
    grown = [i for i, h in enumerate(hist) if h["type"] == "extrude" and h["id"] in made and not made[h["id"]]["cut"]]
    if ok and len(grown) > 1:
        for i in grown:
            fid = hist[i]["id"]
            if any(made.get(h["id"], {}).get("cut") for h in hist[i + 1:]):
                tool = made[fid]["tools"][0]
                if KX.gone(solid, tool):
                    ok, err = False, f"feature {fid}: nothing of it is left in the finished part, a later cut took all of it"
                    break
    if ok and uneven:
        ok, err = False, f"FeatureError: {uneven[0]}"
    return {"solid": solid, "history": hist, "params": P, "threads": [{"id": k, **v, "count": len(v["at"])} for k, v in threads.items()], "ok": ok, "error": err,
            "states": [(i, new) for i, _, new in snaps],
            "not_checked": [{"check": k, "why": w} for k, v in names.items() for w in v.get("not_checked", [])]}


def rebuild(job, table):
    """regenerate the whole history for each parameter row; return one summary row per row"""
    rows = []
    for r in table:
        res = build(job, r)
        s = res["solid"]
        rows.append({"params": r, "ok": res["ok"], "error": res["error"],
                     "volume_mm3": round(s.volume, 3) if (s is not None and res["ok"]) else None,
                     "failed_at": next((h["id"] for h in res["history"] if "error" in h), None)})
    return rows
