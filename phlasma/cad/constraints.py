"""2D parametric sketch constraint solver.

A sketch is points, lines (two points), and circles (centre point + radius). Constraints are residual equations over the
point coordinates and radii; the solver finds the nearest sketch (smallest change from what you drew) that satisfies all
of them, then analyses the result so a design is never silently half-constrained.

Algorithm (named, deterministic, no randomness):
  * Levenberg-Marquardt damped Gauss-Newton on the stacked residual vector, central-difference Jacobian.
    Marquardt, "An algorithm for least-squares estimation of nonlinear parameters", J. SIAM 11(2), 1963.
    Damping keeps each step small, so the solution stays close to the drawn sketch and picks the intended branch of
    a multi-solution problem (same idea as the sketcher in Bettig & Shah, "Solving geometric constraint systems",
    Computer-Aided Design 35(11), 2003, which also reports degrees of freedom this way).
  * Degrees of freedom = unknowns - rank(J) at the solution (SVD, Golub & Van Loan, Matrix Computations, 4th ed. 2013,
    sec. 2.5). Free variables are read from the null space of J. Rigid motion counts as 3 dof until you fix something.
  * Redundant constraints (rank-deficient but consistent) and conflicting constraints (no zero-residual solution) are
    found by adding constraints in order and watching the rank / residual; the first offender is named.
Limits (stated, not hidden): local solver, so a sketch drawn far from the intended shape can land on another branch or
report "no solution found"; that message is not a proof the constraints conflict. Splines are fit-point cubics. Arcs are: centre, start and end point, counter-clockwise from start to end.
"""
import math
import numpy as np

TOL = 1e-9          # max |residual| (model units) counted as satisfied
RANK_TOL = 1e-7     # singular values below RANK_TOL * largest are zero


class SketchError(ValueError):
    pass


def _wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


class Sketch:
    def __init__(self):
        self.x = []                 # flat variable vector
        self.pts = {}               # name -> index of x (y at +1)
        self.lines = {}             # name -> (p, q) point names
        self.circles = {}           # name -> (centre point name, index of radius)
        self.arcs = {}              # name -> (centre, start, end) point names, counter-clockwise from start to end
        self.ellipses = {}          # name -> (centre point name, half axis, half axis, turn in degrees): its size is given, only its centre moves
        self.ellipse_arcs = {}      # name -> (ellipse, start, end) point names, counter-clockwise from start to end
        self.splines = {}           # name -> [point names] a natural cubic spline through the points (chord-length parameter)
        self.cons = []              # (name, kind, args, fn)

    # ------------------------------------------------------------------ entities
    def point(self, name, x, y):
        if name in self.pts:
            raise SketchError(f"point {name} exists")
        self.pts[name] = len(self.x)
        self.x += [float(x), float(y)]
        return name

    def line(self, name, p, q):
        self._p(p), self._p(q)
        self.lines[name] = (p, q)
        return name

    def circle(self, name, c, r):
        self._p(c)
        self.circles[name] = (c, len(self.x))
        self.x.append(float(r))
        return name

    def arc(self, name, c, s, e):
        """arc about centre c from point s counter-clockwise to point e. Its two ends must lie at one radius: that is one built-in
        equation (`name:ends_on_circle`), so an arc has the unknowns of three points and a free radius."""
        for n in (c, s, e):
            self._p(n)
        self.arcs[name] = (c, s, e)
        self._add("arc_ends", [name], lambda v: [math.dist(self._xy(v, c), self._xy(v, s)) - math.dist(self._xy(v, c), self._xy(v, e))], f"{name}:ends_on_circle")
        return name

    def ellipse(self, name, c, rx, ry, deg=0.0):
        """ellipse about point c with half axes rx (along the sketch's x, turned by deg) and ry"""
        self._p(c)
        if not (rx > 0 and ry > 0):
            raise SketchError(f"ellipse {name}: both half axes must be positive, got {rx} and {ry}")
        self.ellipses[name] = (c, float(rx), float(ry), float(deg))
        return name

    def _on_ellipse(self, v, n, p):
        """(x / rx, y / ry) of a point in the ellipse's own frame: on it when their squares add to 1"""
        c, rx, ry, deg = self.ellipses[n]
        (cx, cy), (x, y), a = self._xy(v, c), self._xy(v, p), math.radians(deg)
        x, y = x - cx, y - cy
        return (x * math.cos(a) + y * math.sin(a)) / rx, (y * math.cos(a) - x * math.sin(a)) / ry

    def ellipse_arc(self, name, ellipse, s, e):
        """part of an ellipse from point s counter-clockwise to point e; both are held on it (two built-in equations)"""
        if ellipse not in self.ellipses:
            raise SketchError(f"unknown ellipse {ellipse}")
        for n in (s, e):
            self._p(n)
        self.ellipse_arcs[name] = (ellipse, s, e)
        size = min(self.ellipses[ellipse][1:3])
        self._add("ellipse_ends", [name], lambda v: [size * (math.hypot(*self._on_ellipse(v, ellipse, n)) - 1) for n in (s, e)], f"{name}:ends_on_ellipse")
        return name

    def ellipse_geom(self, n):
        """(centre, rx, ry, turn, start, sweep), angles in radians; start and sweep in the ellipse's own parameter. n is an ellipse or an ellipse arc"""
        if n in self.ellipses:
            c, rx, ry, deg = self.ellipses[n]
            return self.get(c), rx, ry, math.radians(deg), 0.0, 2 * math.pi
        e, s, t = self.ellipse_arcs[n]
        c, rx, ry, deg = self.ellipses[e]
        a, b = (math.atan2(*self._on_ellipse(self.x, e, p)[::-1]) for p in (s, t))
        return self.get(c), rx, ry, math.radians(deg), a, (b - a) % (2 * math.pi)

    def spline(self, name, pts, bc="natural"):
        """open cubic spline through the listed points (chord-length parameter, so it is smooth and has no overshoot rules to
        learn): moving a fit point moves the curve. Its two ends are the first and last point. At least 3 points.
        bc "natural" has zero curvature at both ends (it cannot join an arc with curvature continuity); "not-a-knot" (at least 4 points)
        leaves the end curvature free, which is what `g2_spline_arc`, `g2_spline_spline` and `spline_curvature` need."""
        if len(pts) < 3:
            raise SketchError(f"spline {name}: needs at least 3 points")
        if bc not in ("natural", "not-a-knot"):
            raise SketchError(f"spline {name}: bc must be natural or not-a-knot")
        if bc == "not-a-knot" and len(pts) < 4:
            raise SketchError(f"spline {name}: not-a-knot needs at least 4 points")
        for n in pts:
            self._p(n)
        self.splines[name] = list(pts)
        self.spline_bc = getattr(self, "spline_bc", {})
        self.spline_bc[name] = bc
        return name

    def spline_curve(self, name, v=None):
        """scipy BSpline through the current fit points (control points and knots are what a DXF SPLINE needs)"""
        from scipy.interpolate import make_interp_spline
        v = self.x if v is None else v
        P = np.array([self._xy(v, n) for n in self.splines[name]], float)
        d = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
        if d[-1] <= 0:
            raise SketchError(f"spline {name}: fit points coincide")
        return make_interp_spline(d / d[-1], P, k=3, bc_type=getattr(self, "spline_bc", {}).get(name, "natural"))

    def tangent_line_spline(self, line, spline, at="start", name=None):
        """the line leaves the spline's `start` or `end` along its tangent there (cross product of directions is zero; add `coincident`
        to share the vertex)"""
        if spline not in self.splines:
            raise SketchError(f"unknown spline {spline}")

        def f(v):
            u = self._dir(self._l(v, line))
            try:
                c = self.spline_curve(spline, v)
            except Exception:
                return [1.0]
            d = c.derivative()(0.0 if at == "start" else 1.0)
            n = math.hypot(d[0], d[1]) or 1e-12
            return [(u[0] * d[1] - u[1] * d[0]) / n]
        return self._add("tangent_line_spline", [line, spline, at], f, name)

    def _spline_end(self, v, spline, at):
        """(point, unit tangent, curvature vector kappa*N) of a spline's end; the curvature vector does not change with travel direction"""
        c = self.spline_curve(spline, v)
        t = 0.0 if at == "start" else 1.0
        d, dd = c.derivative(1)(t), c.derivative(2)(t)
        sp = math.hypot(d[0], d[1]) or 1e-12
        kap = (d[0] * dd[1] - d[1] * dd[0]) / sp ** 3
        T = (d[0] / sp, d[1] / sp)
        return c(t), T, (-kap * T[1], kap * T[0])

    def spline_curvature(self, spline, at="start", k=0.0, name=None):
        """signed curvature (1/mm, positive turns left along the spline's own direction) at its `start` or `end` equals k. Needs bc="not-a-knot"."""
        if spline not in self.splines:
            raise SketchError(f"unknown spline {spline}")

        def f(v):
            d, dd = None, None
            try:
                c = self.spline_curve(spline, v)
            except Exception:
                return [1.0]
            t = 0.0 if at == "start" else 1.0
            d, dd = c.derivative(1)(t), c.derivative(2)(t)
            sp = math.hypot(d[0], d[1]) or 1e-12
            return [((d[0] * dd[1] - d[1] * dd[0]) / sp ** 3 - k) * 100.0]   # x100 so 0.01/mm weighs like a millimetre
        return self._add("spline_curvature", [spline, at, k], f, name)

    def g2_spline_arc(self, spline, arc, at="end", arc_at="start", name=None):
        """curvature-continuous (G2) join of a spline end and an arc end: same tangent line and the same curvature vector (1/R toward the
        centre). Add `coincident` on the two end points for position."""
        if spline not in self.splines or arc not in self.arcs:
            raise SketchError(f"g2_spline_arc: unknown spline {spline} or arc {arc}")
        pe = self.arcs[arc][1 if arc_at == "start" else 2]

        def f(v):
            try:
                _, T, K = self._spline_end(v, spline, at)
            except Exception:
                return [1.0, 1.0, 1.0]
            c, r = self._cc(v, arc)
            p = self._xy(v, pe)
            rx, ry = p[0] - c[0], p[1] - c[1]
            n = math.hypot(rx, ry) or 1e-12
            Ta = (-ry / n, rx / n)
            Ka = (-rx / n / r, -ry / n / r)
            return [T[0] * Ta[1] - T[1] * Ta[0], (K[0] - Ka[0]) * 100.0, (K[1] - Ka[1]) * 100.0]
        return self._add("g2_spline_arc", [spline, arc, at, arc_at], f, name)

    def g2_spline_spline(self, a, b, at_a="end", at_b="start", name=None):
        """curvature-continuous join of two splines' ends: parallel tangents and equal curvature vectors (both need bc="not-a-knot" to be free)"""
        for n in (a, b):
            if n not in self.splines:
                raise SketchError(f"unknown spline {n}")

        def f(v):
            try:
                _, Ta, Ka = self._spline_end(v, a, at_a)
                _, Tb, Kb = self._spline_end(v, b, at_b)
            except Exception:
                return [1.0, 1.0, 1.0]
            return [Ta[0] * Tb[1] - Ta[1] * Tb[0], (Ka[0] - Kb[0]) * 100.0, (Ka[1] - Kb[1]) * 100.0]
        return self._add("g2_spline_spline", [a, b, at_a, at_b], f, name)

    def _cc(self, v, n):
        """(centre, radius) of a circle or of an arc's circle"""
        if n in self.arcs:
            c, st, _ = self.arcs[n]
            return self._xy(v, c), math.dist(self._xy(v, c), self._xy(v, st))
        return self._c(v, n)

    def _p(self, n):
        if n not in self.pts:
            raise SketchError(f"unknown point {n}")
        return self.pts[n]

    def _xy(self, x, n):
        i = self._p(n)
        return x[i], x[i + 1]

    def _l(self, x, n):
        if n not in self.lines:
            raise SketchError(f"unknown line {n}")
        p, q = self.lines[n]
        return self._xy(x, p), self._xy(x, q)

    def _c(self, x, n):
        if n not in self.circles:
            raise SketchError(f"unknown circle {n}")
        c, ri = self.circles[n]
        return self._xy(x, c), x[ri]

    # ------------------------------------------------------------------ constraints (each returns residual list)
    def _add(self, kind, args, fn, name=None):
        self.cons.append((name or f"{kind}#{len(self.cons)}", kind, args, fn))
        return self.cons[-1][0]

    def fix(self, p, x=None, y=None, name=None):
        """pin point p at (x, y); default = where it is now"""
        i = self._p(p)
        x0, y0 = (self.x[i] if x is None else x), (self.x[i + 1] if y is None else y)
        return self._add("fix", [p, x0, y0], lambda v: [v[i] - x0, v[i + 1] - y0], name)

    def coincident(self, p, q, name=None):
        return self._add("coincident", [p, q], lambda v: [a - b for a, b in zip(self._xy(v, p), self._xy(v, q))], name)

    def horizontal(self, a, b=None, name=None):
        """a line, or two points, share y"""
        pa, pb = self.lines[a] if b is None else (a, b)
        return self._add("horizontal", [a, b], lambda v: [self._xy(v, pa)[1] - self._xy(v, pb)[1]], name)

    def vertical(self, a, b=None, name=None):
        pa, pb = self.lines[a] if b is None else (a, b)
        return self._add("vertical", [a, b], lambda v: [self._xy(v, pa)[0] - self._xy(v, pb)[0]], name)

    def distance(self, p, q, d, name=None):
        return self._add("distance", [p, q, d], lambda v: [math.dist(self._xy(v, p), self._xy(v, q)) - d], name)

    def length(self, line, d, name=None):
        p, q = self.lines[line]
        return self._add("length", [line, d], lambda v: [math.dist(self._xy(v, p), self._xy(v, q)) - d], name)

    def equal_length(self, l1, l2, name=None):
        def f(v):
            (a, b), (c, d) = self._l(v, l1), self._l(v, l2)
            return [math.dist(a, b) - math.dist(c, d)]
        return self._add("equal_length", [l1, l2], f, name)

    @staticmethod
    def _dir(seg):
        (a, b) = seg
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dy) or 1e-12
        return dx / n, dy / n

    def parallel(self, l1, l2, name=None):
        def f(v):
            u, w = self._dir(self._l(v, l1)), self._dir(self._l(v, l2))
            return [u[0] * w[1] - u[1] * w[0]]
        return self._add("parallel", [l1, l2], f, name)

    def perpendicular(self, l1, l2, name=None):
        def f(v):
            u, w = self._dir(self._l(v, l1)), self._dir(self._l(v, l2))
            return [u[0] * w[0] + u[1] * w[1]]
        return self._add("perpendicular", [l1, l2], f, name)

    def angle(self, l1, l2, deg, name=None):
        """counter-clockwise angle from l1 to l2 (their directions), degrees"""
        th = math.radians(deg)

        def f(v):
            u, w = self._dir(self._l(v, l1)), self._dir(self._l(v, l2))
            return [_wrap(math.atan2(u[0] * w[1] - u[1] * w[0], u[0] * w[0] + u[1] * w[1]) - th)]
        return self._add("angle", [l1, l2, deg], f, name)

    def point_on_line(self, p, line, name=None):
        """p on the infinite line through `line` (use twice or with coincident for collinear segments)"""
        def f(v):
            (a, b), q = self._l(v, line), self._xy(v, p)
            u = self._dir((a, b))
            return [u[0] * (q[1] - a[1]) - u[1] * (q[0] - a[0])]
        return self._add("point_on_line", [p, line], f, name)

    def midpoint(self, p, a, b, name=None):
        return self._add("midpoint", [p, a, b], lambda v: [self._xy(v, p)[0] - (self._xy(v, a)[0] + self._xy(v, b)[0]) / 2,
                                                         self._xy(v, p)[1] - (self._xy(v, a)[1] + self._xy(v, b)[1]) / 2], name)

    def radius(self, circle, r, name=None):
        """a circle's or an arc's radius"""
        if circle in self.arcs:
            return self._add("radius", [circle, r], lambda v: [self._cc(v, circle)[1] - r], name)
        ri = self.circles[circle][1]
        return self._add("radius", [circle, r], lambda v: [v[ri] - r], name)

    def equal_radius(self, c1, c2, name=None):
        return self._add("equal_radius", [c1, c2], lambda v: [self._cc(v, c1)[1] - self._cc(v, c2)[1]], name)

    def concentric(self, c1, c2, name=None):
        a = (self.arcs[c1][0] if c1 in self.arcs else self.circles[c1][0])
        b = (self.arcs[c2][0] if c2 in self.arcs else self.circles[c2][0])
        return self._add("concentric", [c1, c2], lambda v: [p - q for p, q in zip(self._xy(v, a), self._xy(v, b))], name)

    def point_on_circle(self, p, circle, name=None):
        def f(v):
            c, r = self._cc(v, circle)
            return [math.dist(self._xy(v, p), c) - r]
        return self._add("point_on_circle", [p, circle], f, name)

    def _shared_end(self, a, b):
        """the point two lines or arcs both end in, or None"""
        ends = lambda n: self.lines[n] if n in self.lines else self.arcs[n][1:] if n in self.arcs else ()
        return next((p for p in ends(a) if p in ends(b)), None)

    def tangent_line_circle(self, line, circle, name=None):
        p = self._shared_end(line, circle)

        def f(v):
            (a, b), (c, r) = self._l(v, line), self._cc(v, circle)
            u = self._dir((a, b))
            s = u[0] * (c[1] - a[1]) - u[1] * (c[0] - a[0])
            if p is not None and abs(abs(s) - r) < .1 * r:          # the line ends on this arc: touching there is a direction, and the plain distance has no slope at the very point it holds
                q = self._xy(v, p)
                return [u[0] * (q[0] - c[0]) + u[1] * (q[1] - c[1])]
            return [abs(s) - r]
        return self._add("tangent_line_circle", [line, circle], f, name)

    def tangent_circles(self, c1, c2, internal=False, name=None):
        p = self._shared_end(c1, c2)

        def f(v):
            (a, r1), (b, r2) = self._cc(v, c1), self._cc(v, c2)
            if p is not None:          # two arcs that share an end: there both radii lie on one line. The distance of the centres says the same but has no slope at the solution, so it would pass for a repeat
                q = self._xy(v, p)
                (x1, y1), (x2, y2) = (q[0] - a[0], q[1] - a[1]), (q[0] - b[0], q[1] - b[1])
                if (x1 * x2 + y1 * y2 > 0) == bool(internal):
                    return [(x1 * y2 - y1 * x2) / max(r1, r2, 1e-12)]
            return [math.dist(a, b) - (abs(r1 - r2) if internal else r1 + r2)]
        return self._add("tangent_circles", [c1, c2, internal], f, name)

    def tangent_line_arc(self, line, arc, at="start", name=None):
        """the line meets the arc smoothly at the arc's `start` or `end` point: that point is on the line (add `coincident` to share the
        vertex) and the line direction is perpendicular to the radius there. One equation: the direction/radius dot product."""
        if arc not in self.arcs:
            raise SketchError(f"unknown arc {arc}")
        c, st, en = self.arcs[arc]
        pt = {"start": st, "end": en}[at]

        def f(v):
            u = self._dir(self._l(v, line))
            C, P = self._xy(v, c), self._xy(v, pt)
            rx, ry = P[0] - C[0], P[1] - C[1]
            n = math.hypot(rx, ry) or 1e-12
            return [(u[0] * rx + u[1] * ry) / n]
        return self._add("tangent_line_arc", [line, arc, at], f, name)

    def arc_angle(self, arc, deg, name=None):
        """counter-clockwise sweep of the arc, degrees (0 to 360)"""
        c, st, en = self.arcs[arc]
        th = math.radians(deg)

        def f(v):
            C, S, E = self._xy(v, c), self._xy(v, st), self._xy(v, en)
            a = math.atan2(E[1] - C[1], E[0] - C[0]) - math.atan2(S[1] - C[1], S[0] - C[0])
            return [_wrap(a - th)]
        return self._add("arc_angle", [arc, deg], f, name)

    def symmetric(self, p, q, line, name=None):
        """p and q mirror images across `line`"""
        def f(v):
            (a, b), P, Q = self._l(v, line), self._xy(v, p), self._xy(v, q)
            u = self._dir((a, b))
            mx, my = (P[0] + Q[0]) / 2, (P[1] + Q[1]) / 2
            return [u[0] * (my - a[1]) - u[1] * (mx - a[0]), u[0] * (Q[0] - P[0]) + u[1] * (Q[1] - P[1])]
        return self._add("symmetric", [p, q, line], f, name)

    # ------------------------------------------------------------------ solve
    def _res(self, v, k=None):
        out, owner = [], []
        for ci, (_, _, _, fn) in enumerate(self.cons if k is None else self.cons[:k]):
            r = fn(v)
            out += r
            owner += [ci] * len(r)
        return np.array(out, float), owner

    def _pattern(self, v, k):
        """which variables each constraint depends on, found once by nudging every variable by a random amount and seeing which constraint
        outputs move (cached while the constraint list and variable count stay the same). A column of the Jacobian then re-evaluates only the
        constraints that can change."""
        cons = self.cons if k is None else self.cons[:k]
        key = (len(cons), len(v), id(cons[-1][3]) if cons else 0)
        if getattr(self, "_pat_key", None) == key:
            return self._pat
        rng = np.random.default_rng(7)
        v = v + 0.3 * rng.standard_normal(len(v))        # a generic point: at a special pose (a rotation about a mate's own axis) a real dependence can vanish
        base = [list(c[3](v)) for c in cons]
        users = [[] for _ in range(len(v))]
        for i in range(len(v)):
            vp = v.copy()
            vp[i] += 0.37 + 0.1 * rng.random()
            for ci, c in enumerate(cons):
                if not all(abs(p - q) <= 1e-12 for p, q in zip(c[3](vp), base[ci])):
                    users[i].append(ci)
        self._pat_key, self._pat = key, users
        return users

    def _jac(self, v, k=None):
        n = len(v)
        h = 1e-6 * max(1.0, float(np.max(np.abs(v))) if n else 1.0)
        cons = self.cons if k is None else self.cons[:k]
        sizes = [len(c[3](v)) for c in cons]
        offs = np.concatenate([[0], np.cumsum(sizes)]).astype(int)
        users = self._pattern(v, k) if n > 12 else [list(range(len(cons)))] * n       # small sketches: not worth the probing
        J = np.zeros((int(offs[-1]), n))
        for i in range(n):
            vp, vm = v.copy(), v.copy()
            vp[i] += h
            vm[i] -= h
            for ci in users[i]:
                fn = cons[ci][3]
                J[offs[ci]:offs[ci + 1], i] = (np.asarray(fn(vp), float) - np.asarray(fn(vm), float)) / (2 * h)
        return J if n else np.zeros((0, 0))

    def _lm(self, v, k=None, iters=300):
        lam = 1e-3
        r = self._res(v, k)[0]
        for it in range(iters):
            if r.size == 0 or np.max(np.abs(r)) < TOL:
                return v, r, it
            J = self._jac(v, k)
            A, g = J.T @ J, J.T @ r
            for _ in range(30):
                try:
                    step = np.linalg.solve(A + lam * np.eye(len(v)), -g)
                except np.linalg.LinAlgError:
                    lam *= 10
                    continue
                r2 = self._res(v + step, k)[0]
                if r2 @ r2 < r @ r:
                    v, r, lam = v + step, r2, max(lam / 5, 1e-12)
                    break
                lam *= 5
            else:
                break
        return v, r, iters

    def solve(self, apply=True, quick=False):
        """Solve. Returns a report; with apply=True the sketch is updated to the solution (not when it fails).
        status: fully_constrained | under_constrained | over_constrained (redundant but consistent) | no_solution"""
        v0 = np.array(self.x, float)
        v, r, it = self._lm(v0.copy())
        ok = r.size == 0 or float(np.max(np.abs(r))) < TOL
        rep = {"iterations": it, "residual": float(np.max(np.abs(r))) if r.size else 0.0, "unknowns": len(v0),
               "equations": int(r.size), "constraints": len(self.cons)}
        if not ok:
            rep.update(status="no_solution", culprit=self._first_offender(v0), conflict_set=self._conflict_set(v0),
                       why="no zero-residual sketch found from the drawn start; the constraints conflict, or the drawing "
                           "is too far from the intended shape (this solver is local)")
            return rep
        if quick:       # a sweep step: only the positions matter, so skip the rank, redundancy and free-variable analysis
            rep.update(status="solved", moved=float(np.max(np.abs(v - v0))) if len(v) else 0.0)
            if apply:
                self.x = [float(a) for a in v]
            return rep
        J = self._jac(v)
        sv = np.linalg.svd(J, compute_uv=False) if J.size else np.array([])
        rank = int((sv > RANK_TOL * (sv[0] if sv.size else 1)).sum()) if sv.size else 0
        dof = len(v) - rank
        rep.update(rank=rank, dof=dof, redundant=self._redundant(v))
        if rep["redundant"]:
            status = "over_constrained"
        else:
            status = "fully_constrained" if dof == 0 else "under_constrained"
        rep["status"] = status
        rep["free"] = self._free_vars(J) if dof else []
        rep["moved"] = float(np.max(np.abs(v - v0))) if len(v) else 0.0
        if apply:
            self.x = [float(a) for a in v]
        return rep

    def _redundant(self, v):
        """constraints that add no rank when taken in order (consistent but unnecessary)"""
        out, prev, rows = [], 0, 0
        full = self._jac(v)          # a constraint's rows do not depend on the constraints after it, so the first k constraints are the first rows of the one Jacobian
        for k in range(1, len(self.cons) + 1):
            prev_rows, rows = rows, rows + len(self.cons[k - 1][3](v))
            sv = np.linalg.svd(full[:rows], compute_uv=False)
            rk = int((sv > RANK_TOL * sv[0]).sum()) if sv.size and sv[0] > 0 else 0
            if rk - prev < rows - prev_rows:
                out.append(self.cons[k - 1][0])
            prev = rk
        return out

    def _conflict_set(self, v0, limit=80):
        """constraints whose removal, one at a time, lets the rest solve from the drawn start: the members of the conflict. [] when no single removal helps (several independent conflicts)"""
        if len(self.cons) > limit:
            return []
        out = []
        for i in range(len(self.cons)):
            keep = self.cons[:]
            self.cons = keep[:i] + keep[i + 1:]
            try:
                v, r, _ = self._lm(v0.copy())
                if r.size == 0 or float(np.max(np.abs(r))) < TOL:
                    out.append(keep[i][0])
            finally:
                self.cons = keep
        return out

    def _first_offender(self, v0):
        v = v0.copy()
        for k in range(1, len(self.cons) + 1):
            v, r, _ = self._lm(v, k)
            if r.size and np.max(np.abs(r)) >= TOL:
                return self.cons[k - 1][0]
        return None

    def _free_vars(self, J):
        """names of variables that can still move (non-zero component in the null space of J)"""
        _, s, Vt = np.linalg.svd(J) if J.size else (None, np.array([]), np.eye(len(self.x)))
        rank = int((s > RANK_TOL * s[0]).sum()) if s.size and s[0] > 0 else 0
        N = Vt[rank:]
        names = {}
        for n, i in self.pts.items():
            names[i], names[i + 1] = f"{n}.x", f"{n}.y"
        for n, (_, ri) in self.circles.items():
            names[ri] = f"{n}.r"
        return [names[i] for i in range(len(self.x)) if N.size and np.max(np.abs(N[:, i])) > 1e-6]

    # ------------------------------------------------------------------ read back
    def get(self, p):
        return self._xy(self.x, p)

    def r(self, circle):
        return self._c(self.x, circle)[1]

    def _ends(self, n):
        if n in self.lines:
            return self.lines[n]
        if n in self.arcs:
            return (self.arcs[n][1], self.arcs[n][2])
        if n in self.splines:
            return (self.splines[n][0], self.splines[n][-1])
        if n in self.ellipse_arcs:
            return self.ellipse_arcs[n][1:]
        raise SketchError(f"unknown line, arc or spline {n}")

    def chain(self, names):
        """walk a closed chain of lines and arcs, in the order given and each in either direction: [(name, reversed, from_point, to_point)]; raises if it is open or broken"""
        segs = [self._ends(n) for n in names]
        back = len(segs) > 1 and segs[0][1] not in segs[1] and segs[0][0] in segs[1]          # the first one may be walked from its end, like any other
        order, rev = [segs[0][1], segs[0][0]] if back else [segs[0][0], segs[0][1]], [back]
        for p, q in segs[1:]:
            if order[-1] == p:
                order.append(q); rev.append(False)
            elif order[-1] == q:
                order.append(p); rev.append(True)
            else:
                raise SketchError("lines do not form a chain")
        if order[0] != order[-1]:
            raise SketchError("chain is open")
        return [(n, r, order[k], order[k + 1]) for k, (n, r) in enumerate(zip(names, rev))]

    def arc_geom(self, n):
        """(centre, radius, start angle deg, end angle deg) of an arc, counter-clockwise from start to end (0 <= sweep < 360)"""
        c, st, en = self.arcs[n]
        C, S, E = self.get(c), self.get(st), self.get(en)
        a0 = math.degrees(math.atan2(S[1] - C[1], S[0] - C[0]))
        a1 = math.degrees(math.atan2(E[1] - C[1], E[0] - C[0]))
        return C, math.dist(C, S), a0, a1

    def ellipse_points(self, n, k):
        """k + 1 points along it, both ends included"""
        (cx, cy), rx, ry, a, t0, sw = self.ellipse_geom(n)
        c, s = math.cos(a), math.sin(a)
        return [(cx + rx * math.cos(t) * c - ry * math.sin(t) * s, cy + rx * math.cos(t) * s + ry * math.sin(t) * c) for t in (t0 + sw * i / k for i in range(k + 1))]

    def loop(self, names, n_arc=48):
        """ordered vertex list of a closed chain of lines and arcs (a plate outline); raises if the chain does not close.
        An arc contributes n_arc chord points along its counter-clockwise sweep (reversed when the chain walks it end to start)."""
        pts = []
        for n, rev, a, b in self.chain(names) if list(names) != [n for n in names if n in self.ellipses] else [(names[0], False, None, None)]:
            if n in self.ellipses or n in self.ellipse_arcs:
                mids = self.ellipse_points(n, 4 * n_arc)
                pts += mids[:-1] if not rev else mids[:0:-1]
                continue
            pts.append(self.get(a))
            if n in self.arcs:
                C, r, a0, a1 = self.arc_geom(n)
                a0, sw = math.radians(a0), math.radians((a1 - a0) % 360.0)
                mids = [(C[0] + r * math.cos(a0 + sw * i / n_arc), C[1] + r * math.sin(a0 + sw * i / n_arc)) for i in range(1, n_arc)]
                pts += mids[::-1] if rev else mids
            elif n in self.splines:
                c = self.spline_curve(n)
                mids = [tuple(c(i / (4 * n_arc))) for i in range(1, 4 * n_arc)]
                pts += mids[::-1] if rev else mids
        return pts


def _subst(v, params):
    """"$name" -> params[name] anywhere in a constraint argument (numbers only; unknown names are an error, never a silent 0)"""
    if isinstance(v, str) and v.startswith("$"):
        if v[1:] not in params:
            raise SketchError(f"unknown parameter {v}")
        return params[v[1:]]
    if isinstance(v, str) and v.startswith("-$"):
        return -_subst(v[1:], params)
    if isinstance(v, list):
        return [_subst(x, params) for x in v]
    return v


def from_job(job, params=None):
    """JSON form: {params:{n:value}, points:{n:[x,y]}, lines:{n:[p,q]}, circles:{n:[c,r]}, constraints:[{type, ...args}]}.
    Any argument "$name" (or "-$name") is a named dimension from job["params"], overridden by `params`: change one number, re-solve."""
    P = {**job.get("params", {}), **(params or {})}
    s = Sketch()
    for n, (x, y) in job.get("points", {}).items():
        s.point(n, _subst(x, P), _subst(y, P))
    for n, (p, q) in job.get("lines", {}).items():
        s.line(n, p, q)
    for n, (c, r) in job.get("circles", {}).items():
        s.circle(n, c, _subst(r, P))
    for n, (c, st, en) in job.get("arcs", {}).items():
        s.arc(n, c, st, en)
    for n, (c, *size) in job.get("ellipses", {}).items():
        s.ellipse(n, c, *[_subst(v, P) for v in size])
    for n, (c, st, en) in job.get("ellipse_arcs", {}).items():
        s.ellipse_arc(n, c, st, en)
    for n, ps in job.get("splines", {}).items():
        if isinstance(ps, dict):
            s.spline(n, ps["points"], ps.get("bc", "natural"))
        else:
            s.spline(n, ps)
    for c in job.get("constraints", []):
        c = {k: _subst(v, P) for k, v in dict(c).items()}
        t = c.pop("type")
        fn = getattr(s, t, None)
        if t.startswith("_") or t in ("solve", "get", "loop", "point", "line", "circle", "arc", "spline", "ellipse", "ellipse_arc", "ellipse_geom", "ellipse_points", "spline_curve", "chain", "arc_geom", "r") or fn is None:
            raise SketchError(f"unknown constraint type {t}")
        try:
            fn(**c)
        except TypeError as e:
            raise SketchError(f"constraint {t}: {e}")
    return s


def profile(sk, outer, holes=(), hole_loops=(), n_arc=96):
    """a solved sketch as a cut profile: `outer` a closed chain of line names, `holes` circle names, `hole_loops` more closed chains.
    Returns a shapely Polygon with holes (circles as n_arc-gons, which err inside the true circle by at most r(1 - cos(pi/n_arc)))."""
    from shapely.geometry import Polygon, Point
    shell = Polygon(sk.loop(list(outer)))
    if not shell.is_valid or shell.area <= 0:
        raise SketchError("outer profile is not a simple closed polygon")
    rings = [Point(sk.get(sk.circles[c][0])).buffer(sk.r(c), quad_segs=n_arc // 4) for c in holes]
    rings += [Polygon(sk.loop(list(h))) for h in hole_loops]
    g = shell
    for r in rings:
        if not shell.contains(r):
            raise SketchError("a hole leaves the outer profile")
        g = g.difference(r)
    return g


def web_report(g, thickness=None):
    """thinnest web between any two cut edges (holes to holes, holes to the outline): shapely distance between rings"""
    rings = [g.exterior] + list(g.interiors)
    webs = [rings[i].distance(rings[j]) for i in range(len(rings)) for j in range(i + 1, len(rings))]
    holes = [(2 * math.sqrt(Polygon_area(r) / math.pi)) for r in g.interiors]
    return {"min_web_mm": round(min(webs), 4) if webs else None, "min_hole_dia_mm": round(min(holes), 4) if holes else None}


def Polygon_area(ring):
    from shapely.geometry import Polygon
    return Polygon(ring).area

