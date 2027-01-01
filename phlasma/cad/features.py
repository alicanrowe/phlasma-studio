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
of earlier parameters. Solids that need no sketch, all in mm in the part frame ("mode": "add" (default) or "cut"):
    box          min [x,y,z], size [a,b,c]
    cylinder     base [x,y,z] = centre of the start face, axis "+x".."-z" = growth direction, d, length
    prism        normal x|y|z, points [[u,v],...], from, depth       (u, v): x -> (y, z), y -> (x, z), z -> (x, y); from `from` to `from`+`depth`
    hull_prism   normal, circles [[u,v,d],...], from, depth          convex hull of the circles; d = 0 is a sharp corner
    revolve      axis x|y|z, at [x,y,z], profile [[r,w],...]         full turn, w along the axis from `at`
    hole_at      at [x,y,z] on the surface, axis = drilling direction, d, depth or through, cbore {d, depth} or csk {d, angle_deg}
    pattern_rect of, du, dv, nu, nv;  pattern_circular of, axis, at, count (full circle)
    fillet, chamfer   r, edges: "vertical" | "all" | {"parallel": "x"[, "of": id]} | {"between": [id, id]}[, "optional": true]; r = 0 does nothing
"of" takes edges whose two faces that feature made; "between" takes edges where a face only one feature made meets a face only the other
made. A pattern's id stands for the original and all its copies. "skip_if": expr leaves a feature out when expr <= 0, and with it whatever
refers to it. "allow_overlap": true lets an add land wholly inside existing material.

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


class FeatureError(Exception):
    pass


_PLANES = {"XY", "XZ", "YZ"}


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
    if name not in _PLANES:
        raise FeatureError(f"sketch {f['id']}: plane must be one of {sorted(_PLANES)}")
    off = _num(f.get("offset", 0.0), params, f"sketch {f['id']} offset")
    p = getattr(Plane, name)
    return p.offset(off) if off else p


def _need(d, key, fid):
    if key not in d:
        raise FeatureError(f"feature {fid}: missing {key!r}")
    return d[key]


# ---- solids that need no sketch: each maker returns (tool, closed-form volume of the tool)

_AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}
_MODE = {"mode", "allow_overlap"}
_KEYS = {"box": {"min", "size"} | _MODE, "cylinder": {"base", "axis", "d", "length"} | _MODE, "prism": {"normal", "points", "from", "depth"} | _MODE,
         "hull_prism": {"normal", "circles", "from", "depth"} | _MODE, "revolve": {"axis", "at", "profile"} | _MODE,
         "hole_at": {"at", "axis", "d", "depth", "through", "cbore", "csk"}, "pattern_rect": {"of", "du", "dv", "nu", "nv"},
         "pattern_circular": {"of", "axis", "at", "count"}, "chamfer": {"r", "edges", "optional"}, "fillet": {"r", "edges", "optional"}}
_BATCH = {"box", "cylinder", "prism", "hull_prism", "revolve", "hole_at", "pattern_rect", "pattern_circular"}
_COMMON = {"id", "type", "skip_if", "why", "note"}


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
    return Plane(origin=a.vec("base"), z_dir=a.axis()).location * (Pos(0, 0, L / 2) * Cylinder(r, L)), math.pi * r * r * L


def _prism(a, body):
    from build123d import Polygon as BPoly, extrude
    w0, d = a.num("from"), a.num("depth", positive=True)
    pts, poly = _ring(a.rows("points", 2), a, "points")
    return _face_plane(a.axis("normal", signed=False), w0, d).location * extrude(BPoly(*pts, align=None), amount=d, dir=(0, 0, 1)), poly.area * d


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
    rw = a.rows("profile", 2)
    if min((r for r, _ in rw), default=0) < -1e-9:
        a.fail("profile radii must not be negative")
    rw, poly = _ring([(max(r, 0.0), w) for r, w in rw], a, "profile")
    return _spin(rw, a.vec("at"), a.axis(signed=False)), 2 * math.pi * poly.centroid.x * poly.area      # Pappus


def _hole_at(a, body):
    f, at, ax, r = a.f, a.vec("at"), a.axis(), a.num("d", positive=True) / 2
    if body is None:
        a.fail("a hole needs a body before it")
    if bool(f.get("through")) == (f.get("depth") is not None):
        a.fail("give either depth or through")
    if f.get("through"):
        bb = body.bounding_box()
        far = sum(max(c * l, c * h) for c, l, h in zip(ax, bb.min, bb.max))      # how far the body reaches along the drilling direction
        L = far - sum(c * p for c, p in zip(ax, at))
        if L <= 1e-6:
            a.fail("the hole drills away from the body (axis is the drilling direction, into the part)")
        L += 0.05      # clear of the far face, and short enough that the closed form stays close
    else:
        L = a.num("depth", positive=True)
    cb, cs = f.get("cbore"), f.get("csk")
    if cb and cs:
        a.fail("give cbore or csk, not both")
    if not cb and not cs:
        from build123d import Cylinder, Plane, Pos
        tool, V = Plane(origin=at, z_dir=ax).location * (Pos(0, 0, L / 2) * Cylinder(r, L)), math.pi * r * r * L
    else:
        R = a.num("d", cb or cs, positive=True) / 2
        if R <= r:
            a.fail(f"the {'cbore' if cb else 'csk'} diameter {2 * R:g} must be larger than the hole {2 * r:g}")
        if cb:
            h = a.num("depth", cb, positive=True)
            extra, prof = math.pi * (R * R - r * r) * h, [(0, 0), (R, 0), (R, h), (r, h), (r, L), (0, L)]
        else:
            ang = a.num("angle_deg", cs)
            if not 0 < ang < 180:
                a.fail(f"csk angle_deg must be between 0 and 180, got {ang:g}")
            h = (R - r) / math.tan(math.radians(ang / 2))
            extra, prof = math.pi * h * ((R * R + R * r + r * r) / 3 - r * r), [(0, 0), (R, 0), (r, h), (r, L), (0, L)]
        if h >= L:
            a.fail(f"the {'cbore' if cb else 'csk'} is {h:g} deep but the hole only {L:g}")
        tool, V = _spin(prof, at, ax), math.pi * r * r * L + extra
    if body.solids() and any(s.is_inside(tuple(p - 1e-3 * c for p, c in zip(at, ax)), 1e-6) for s in body.solids()):
        a.fail("the hole starts inside the material, so no drill can reach it (at must be on the surface)")
    return tool, V


_SOLID = {"box": _box, "cylinder": _cylinder, "prism": _prism, "hull_prism": _hull_prism, "revolve": _revolve, "hole_at": _hole_at}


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
    fail("edges must be 'vertical', 'all', {'parallel': 'x'|'y'|'z'[, 'of': id]} or {'between': [id, id]} (named selections, not indices)")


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
    e = f.get("edges")
    return [x for x in [f.get("sketch"), f.get("of")] + ([e.get("of"), *(e.get("between") or [])] if isinstance(e, dict) else []) if isinstance(x, str)]


def _solids(x):
    return [] if x is None else list(x.solids())


def _sketch_numbers(sk, P, fid):
    """a sketch job with every numeric field evaluated, so sketches take expressions too; names of points, lines and circles are left alone"""
    n = lambda v: v if v is None else _num(v, P, f"sketch {fid}")
    sk = dict(sk)
    if "points" in sk:
        sk["points"] = {k: [n(x), n(y)] for k, (x, y) in sk["points"].items()}
    if "circles" in sk:
        sk["circles"] = {k: [c, n(r)] for k, (c, r) in sk["circles"].items()}
    if "constraints" in sk:
        sk["constraints"] = [{k: n(v) if k in ("x", "y", "d", "r", "deg", "k") else v for k, v in c.items()} for c in sk["constraints"]]
    return sk


def _body(x):
    """boolean results come back as Part, Compound or a list; always one shape"""
    from build123d import Compound
    return Compound(list(x)) if isinstance(x, (list, tuple)) else x


def build(job, params=None, fast=False):
    """run the history. Returns {"solid", "history": [...], "params", "ok", "error"}. history rows: id, type, volume_mm3, delta_mm3, bbox_mm, checks.
    fast=True leaves out the per-feature bounding box and validity check (the final solid is still checked); every add/cut/volume check stays."""
    from build123d import Pos, Cylinder, Polygon as BPoly, extrude, fillet, chamfer, Rot, Plane
    from shapely.geometry import Polygon as SPoly
    try:
        P = resolve(job, params)
    except FeatureError as e:
        return {"solid": None, "history": [], "params": {**job.get("params", {}), **(params or {})}, "ok": False, "error": f"FeatureError: {e}"}
    sketches, solid, hist, made, skipped = {}, None, [], {}, set()
    ok, err, volume, pending, at_fault = True, None, 0.0, [], None

    def rec(f, new, extra=None, vol=None):
        nonlocal solid, volume
        new = _body(new)
        vol, old = new.volume if vol is None else vol, volume
        row = {"id": f["id"], "type": f["type"], "volume_mm3": round(vol, 3), "delta_mm3": round(vol - old, 3)}
        if not fast:
            sz = new.bounding_box().size
            row.update(bbox_mm=[round(v, 3) for v in (sz.X, sz.Y, sz.Z)], valid=bool(new.is_valid))
        row.update(extra or {})
        solid, volume = new, vol
        hist.append(row)
        return row

    def skip(f, why):
        skipped.add(f["id"])
        hist.append({"id": f["id"], "type": f.get("type"), "skipped": why})

    def place(f, groups, V, cut, extra=None):
        """add or cut `groups` (one list of tools per copy, closed-form volume V each). No copy can change the body by more than V, so a total
        above (n - 1) V proves that every copy did something; below that each copy is measured."""
        if pending and (not fast or pending[0][3] != cut):
            flush()
        pending.append((f, groups, V, cut, extra))
        if not fast:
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
            new = boolean(tools, cut)
            vol = new.volume
            d = volume - vol if cut else vol - volume
            if vol > 1e-6 and total - min(strict, default=total) + 1e-6 < d <= total * (1 + 1e-6) + 1e-6:
                for f, groups, V, _, extra in todo[:-1]:
                    hist.append({"id": f["id"], "type": f["type"], "expected_mm3": round(V * len(groups), 3), "batched": True, **(extra or {})})
                f, groups, V, _, extra = todo[-1]
                rec(f, new, {"expected_mm3": round(V * len(groups), 3), "batched": True, **(extra or {})}, vol)
                return
        for item in todo:
            apply(*item)

    def boolean(tools, cut):
        if solid is None:
            return _body(tools[0] + tools[1:] if tools[1:] else tools[0])
        return _body(solid - tools if cut else solid + tools)

    def apply(f, groups, V, cut, extra):
        nonlocal at_fault
        at_fault = f
        fid, before, want = f["id"], solid, V * len(groups)
        row = rec(f, boolean([tl for g in groups for tl in g], cut), extra)
        d = -row["delta_mm3"] if cut else row["delta_mm3"]
        row["expected_mm3"] = round(want, 3)
        if d <= 1e-6 and cut:
            raise FeatureError(f"feature {fid}: the cut removed no material (tool misses the body)")
        if cut and row["volume_mm3"] <= 1e-6:
            raise FeatureError(f"feature {fid}: the cut removed the whole body")
        if d <= 1e-6 and not f.get("allow_overlap"):
            raise FeatureError(f"feature {fid}: the {f['type']} added no material (it lies inside the body; say allow_overlap if that is meant)")
        row["check_removes_material" if cut else "check_adds_material"] = True
        row["check_closed_form"] = -1e-3 <= d <= want * (1 + 1e-3) + 1e-3
        if not row["check_closed_form"]:
            raise FeatureError(f"feature {fid}: {'removed' if cut else 'added'} {d} mm3, outside the closed-form 0 to {want:.3f}")
        if len(groups) > 1 and d <= want - V + 2e-3 and not f.get("allow_overlap"):
            for i, g in enumerate(groups):
                inside = sum(x.volume for tl in g for x in _solids(before & tl))
                if (inside if cut else sum(tl.volume for tl in g) - inside) <= 1e-6:
                    raise FeatureError(f"feature {fid}: copy {i + 2} of {len(groups) + 1} {'removes' if cut else 'adds'} no material")
        at_fault = None

    for f in [*job.get("features", []), {"id": "end", "type": "end"}]:
        fid = f.get("id") or f"f{len(hist)}"
        f = {**f, "id": fid}
        t = f.get("type")
        try:
            if fid in made or fid in sketches or fid in skipped:
                raise FeatureError(f"feature {fid}: two features have this id")
            if t in _KEYS and set(f) - _KEYS[t] - _COMMON:
                raise FeatureError(f"feature {fid}: unknown key {sorted(set(f) - _KEYS[t] - _COMMON)} for {t}")
            if f.get("skip_if") is not None and _num(f["skip_if"], P, f"feature {fid} skip_if") <= 0:
                skip(f, f"skip_if {f['skip_if']} <= 0")
                continue
            gone = [x for x in _refs(f) if x in skipped]
            if gone:
                skip(f, f"{gone[0]} was skipped")
                continue
            if t == "sketch":
                sk = _sketch_numbers({k: f[k] for k in ("points", "lines", "circles", "constraints") if k in f}, P, fid)
                s = K.from_job(sk, P)
                rep = s.solve()
                if rep["status"] != "fully_constrained":
                    raise FeatureError(f"sketch {fid} is {rep['status']} (dof {rep.get('dof')}, culprit {rep.get('culprit')}, free {rep.get('free')})")
                sketches[fid] = (s, _plane(f, P))
                hist.append({"id": fid, "type": "sketch", "status": rep["status"], "dof": rep.get("dof"), "plane": f.get("plane", "XY")})
                continue
            if t not in _BATCH:
                flush()
            if t == "end":
                break
            if t in ("extrude", "hole"):
                sid = _need(f, "sketch", fid)
                if sid not in sketches:
                    raise FeatureError(f"feature {fid}: no sketch named {sid!r} before it")
                s, pl = sketches[sid]
                cut = t == "hole" or f.get("mode", "add") == "cut"
                depth = 1e4 if f.get("through") else _num(_need(f, "depth", fid), P, f"feature {fid} depth")
                if depth <= 0:
                    raise FeatureError(f"feature {fid}: depth must be positive, got {depth}")
                z0 = -depth / 2 if f.get("symmetric") else 0.0
                tool, area = None, 0.0
                if t == "extrude" and "outer" in f:
                    for ln in f["outer"]:
                        if ln not in s.lines:
                            raise FeatureError(f"feature {fid}: sketch {sid} has no line {ln!r}")
                    pts = s.loop(f["outer"])
                    tool = extrude(BPoly(*pts, align=None), amount=depth)
                    area = SPoly(pts).area
                    tool = Pos(0, 0, z0) * tool
                for c in (f.get("circles") or ([f["circle"]] if "circle" in f else [])):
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
                if cut:
                    if solid is None:
                        raise FeatureError(f"feature {fid}: a cut needs a body before it")
                    new = solid - tool
                else:
                    new = tool if solid is None else solid + tool
                row = rec(f, new)
                made[fid] = {"tools": [tool], "cut": cut, "volume": area * depth}
                if cut:
                    row["check_removes_material"] = row["delta_mm3"] < -1e-6
                    if not row["check_removes_material"]:
                        raise FeatureError(f"feature {fid}: the cut removed no material (tool misses the body)")
                else:
                    row["check_adds_material"] = row["delta_mm3"] > 1e-6
                    if not row["check_adds_material"]:
                        raise FeatureError(f"feature {fid}: the extrude added no material")
                    want = area * depth      # closed form; an add that overlaps the body adds less, never more
                    row["expected_mm3"] = round(want, 3)
                    row["check_closed_form"] = row["delta_mm3"] <= want * (1 + 1e-3)
                    if not row["check_closed_form"]:
                        raise FeatureError(f"feature {fid}: added {row['delta_mm3']} mm3, more than area x depth {want:.3f}")
                continue
            if t in _SOLID:
                a = _Args(f, P)
                mode = "cut" if t == "hole_at" else f.get("mode", "add")
                if mode not in ("add", "cut"):
                    a.fail(f"mode must be add or cut, got {mode!r}")
                if pending and pending[0][3] != (mode == "cut"):
                    flush()
                try:
                    tool, want = _SOLID[t](a, solid)
                except FeatureError:      # it may depend on a waiting feature (a hole from the floor of a pocket), or a waiting one may be the real fault
                    if not pending:
                        raise
                    flush()
                    tool, want = _SOLID[t](a, solid)
                if not fast and abs(tool.volume - want) > 1e-5 * want + 1e-6:
                    a.fail(f"the {t} came out as {tool.volume:.6g} mm3, not the closed-form {want:.6g}")
                place(f, [[tool]], want, mode == "cut")
                made[fid] = {"tools": [tool], "cut": mode == "cut", "volume": want, "overlap": f.get("allow_overlap")}
                continue
            if t in ("fillet", "chamfer"):
                if solid is None:
                    raise FeatureError(f"feature {fid}: no body to {t}")
                a = _Args(f, P)
                r = a.num("r")
                if r < 0:
                    a.fail(f"r must not be negative, got {r:g}")
                if r == 0:
                    skip(f, "r = 0")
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
                        new = _body(fillet(edges, r) if t == "fillet" else chamfer(edges, r))
                        vol, (signs, want) = new.volume, _blend_volume(xs, r, t)
                        good = new.is_valid and (vol - volume) * (sum(signs) or vol - volume) > 0      # outside edges only lose material, inside edges only gain
                    except Exception as e:      # OpenCascade refuses a radius larger than the geometry allows
                        raise FeatureError(f"feature {fid}: {t} r={r:g} failed ({str(e)[:80]})")
                    if not good:
                        a.fail(f"{t} r={r:g} failed (the result is not a valid changed solid)")
                except FeatureError as e:
                    if f.get("optional"):
                        skip(f, f"optional: {e}")
                        continue
                    raise
                row = rec(f, new, {"edges": len(edges)}, vol)
                if want is not None:
                    row["expected_mm3"] = round(want, 3)
                row["check_removes_material" if row["delta_mm3"] < 0 else "check_adds_material"] = True
                continue
            if t == "pattern_linear":
                of = _need(f, "of", fid)
                if of not in made:
                    raise FeatureError(f"feature {fid}: no earlier extrude or hole named {of!r}")
                src = made[of]
                n = int(_num(_need(f, "count", fid), P, f"feature {fid} count"))
                step = [_num(v, P, f"feature {fid} step") for v in _need(f, "step", fid)]
                cutting = src["cut"]
                copies = [Pos(*[v * i for v in step]) * tl for i in range(1, n) for tl in src["tools"]]
                new = solid if not copies else solid - copies if cutting else solid + copies
                row = rec(f, new, {"copies": n})
                if (cutting and row["delta_mm3"] > 1e-6) or (not cutting and row["delta_mm3"] < -1e-6):
                    raise FeatureError(f"feature {fid}: the pattern moved material the wrong way")
                made[fid] = {"tools": src["tools"] + copies, "cut": cutting, "volume": src["volume"] * max(n, 1)}
                continue
            if t in ("pattern_rect", "pattern_circular"):
                a = _Args(f, P)
                of = _need(f, "of", fid)
                if of not in made:
                    a.fail(f"no earlier solid feature named {of!r}")
                src = made[of]
                if t == "pattern_rect":
                    du, dv, nu, nv = a.vec("du"), a.vec("dv"), a.count("nu"), a.count("nv")
                    locs = [Pos(*[i * p + j * q for p, q in zip(du, dv)]) for i in range(nu) for j in range(nv) if i or j]
                    n = nu * nv
                else:
                    n, pl = a.count("count"), Plane(origin=a.vec("at"), z_dir=a.axis(signed=False)).location
                    locs = [pl * Rot(0, 0, 360.0 * i / n) * pl.inverse() for i in range(1, n)]
                if n == 1:
                    made[fid] = src
                    hist.append({"id": fid, "type": t, "copies": 1, "volume_mm3": round(volume, 3), "delta_mm3": 0.0})
                    continue
                copies = [[lc * tl for tl in src["tools"]] for lc in locs]
                flat = [tl for c in copies for tl in c]
                place({**f, "allow_overlap": src.get("overlap")}, copies, src["volume"], src["cut"], {"copies": n})
                made[fid] = {"tools": src["tools"] + flat, "cut": src["cut"], "volume": src["volume"] * n, "overlap": src.get("overlap")}
                continue
            raise FeatureError(f"feature {fid}: unknown type {t!r}")
        except Exception as e:      # OpenCascade or a malformed field: still a failed history that names its feature, not a crash inside an optimizer
            bad = at_fault or f
            if not isinstance(e, (FeatureError, K.SketchError)):
                e = FeatureError(f"feature {bad['id']}: {type(e).__name__}: {str(e)[:120]}")
            ok, err = False, f"{type(e).__name__}: {e}"
            hist.append({"id": bad["id"], "type": bad.get("type"), "error": str(e)})
            break
    if ok and (solid is None or not solid.is_valid):
        ok, err = False, "the history ends without a valid solid"
    if ok and len(solid.solids()) != 1:
        ok, err = False, f"the history ends with {len(solid.solids())} separate bodies"
    return {"solid": solid, "history": hist, "params": P, "ok": ok, "error": err}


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
