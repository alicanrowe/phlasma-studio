"""The printed numbers of a drawing, put together before anything is modelled: one set of positions and radii that prints as the sheet says, or the smallest set of printed numbers that contradict each other.

A printed 8.3 is anything from 8.25 to 8.35. Taken as exact, 9.4, R12.5 and 8.3 have no common shape; as bands they do (9.37). Here every printed number is a band, every relation the sheet draws
(tangent, parallel, equal, symmetric) is exact, and every position scaled off the picture is only a weak pull that gives way to any printed number.

job: {
 "points": {"O": [0, 0], "a": [-12.5, 30], ...}     where the sheet draws them, scaled off it. Lengths in mm
 "lines": {"wall": ["a", "b"]}, "circles": {"pin": ["O", 12.4]}, "arcs", "constraints": [{"type": "tangent_line_circle", "line": .., "circle": ..}, ...]      as in `cad sketch`; `fix` one point and
           one direction. Use `circles` for rounds and big arcs: where they start and end is worked out. No printed number goes in here
           "hold": true keeps one exactly as printed if the others can stay inside their bands at all: for hole sizes and datum positions
 "scalars": {"depth": 8.1}                          sizes with no place in this view, as drawn. {"type": "linear", "of": {"w": 1, "pin.r": -2}, "is": 0} ties them to others exactly
 "printed": [
   {"id": "gap",     "value": "64.2", "of": ["wall", "wall2"]}                                     between two parallel lines, a line and a point, or two points. A circle's name means its centre
   {"id": "height",  "value": "8.3",  "along": "y", "of": ["O", {"meet": ["wall", "pin"], "near": [-9.4, 8.3]}]}     to the sharp corner where two would meet if they ran on; `near` picks one of two
   {"id": "flat",    "value": "32.2", "of": [{"touch": ["floor", "r1"]}, {"touch": ["floor", "r2"]}]}                the straight piece left between two rounds
   {"id": "overall", "value": "43.55", "along": "x", "of": [{"side": "r1", "to": "-x"}, "wall"]}                     to the outermost point of an arc
   {"id": "slope",   "value": "28.44", "kind": "angle", "of": ["wall", "ramp"]},  {"id": "R", "value": "5", "kind": "radius", "of": ["r1"]}       or "diameter"
   {"id": "total",   "value": "139.2", "sum": {"top": 1, "crown.r": 1, "foot.y": -1}}]                               scalars, radii and coordinates added up, also across views
           value as printed, as a string; its band is half the last printed digit and never more than 0.05 mm or 0.1 degree, the same as `dimension` in part_check, or `tol_mm`.
           along: "x" | "y" | [dx, dy] | {"line": name} | {"square_to": name}
 "drawn_mm": 0.3                                    how far off a scaled position can be. With it, a position that had to move more than 5 times that fails: a number sits on the wrong feature
 "set_aside": {"id": "why"}                         a printed number you decided against: kept in the report with what the shape gives instead
 "outlines": {"pocket": ["floor", "r1", "ramp", "r2"]}   closed chains, given back as points for a feature_tree prism; "+r1" or "-r1" forces an arc counter-clockwise or clockwise, otherwise the shorter way
 "place": {"origin": [0, 0, 0], "x": [1, 0, 0], "y": [0, 1, 0], "at": 4}    where this view lies on the part; `at` is the height at which its walls are to be measured, in a row too. "probe": {"pin": [x, y]}: a place where that face exists
}
out: reconciled.json {points, circles, scalars, outlines, requirements}, only when everything printed is met. `"reconciled": "reconciled.json"` in a part_check job puts the same printed list, with the same bands, to
the finished STEP. A row it cannot put there (a sum, a point nothing marks) needs `"part": {"of": [...], "along": ...}` in the words of stated_dims.py, or a reason under part_check's `left_out`.

Method, without randomness: positions first follow the printed values by Gauss-Newton with exact relations as equalities and bands as inequalities; each step is least squares with inequalities, solved as least distance
programming on non-negative least squares (Lawson & Hanson, Solving Least Squares Problems, 1974, ch. 23). If a band is missed, the largest miss, in bands, is made as small as possible by successive linear programming in a trust region
(Madsen, "An algorithm for minimax solution of overdetermined systems of non-linear equations", IMA J. Appl. Math. 16(3), 1975). More than one band left means contradiction: the smallest contradicting
set is the sparsest solution of the dual system (Gleeson & Ryan, "Identifying minimally infeasible subsystems of inequalities", ORSA J. Computing 2(1), 1990), found by integer programming and confirmed on the curved
equations by leaving out one reading at a time (Chinneck & Dravnieks, ORSA J. Computing 3(2), 1991).
Scaled positions pull with Cauchy weights (Holland & Welsch, "Robust regression using iteratively reweighted least-squares", Commun. Statist. A6(9), 1977), so one bad guess does not drag the rest.
Rounds last: the printed value itself is held wherever the others stay inside half their band and no position is pushed further off the drawing than drawn_mm, rounder numbers first.
Limits: it searches from the drawn positions, so a corner drawn on the wrong side stays there, and "contradiction" means near the drawn shape. It reads nothing and checks no reading against the picture."""
import json
import math
import os

import numpy as np

from phlasma.core.jobs import BadJob
from .constraints import SketchError, Sketch, from_job
from .stated_dims import printed as band_of

ROOM = 0.5            # a printed value is held exactly only while every other stays within this part of its band
DRAWN = 0.5           # mm: how far off a scaled position is taken to be when drawn_mm is not given
NEAR = 1.0            # mm: below this a scaled position does not say which of two ends is on which side
KEYS = {"points", "lines", "circles", "arcs", "constraints", "scalars", "printed", "drawn_mm", "set_aside", "outlines", "place", "probe", "name"}
ROW = {"id", "value", "kind", "of", "along", "sum", "reads", "tol_mm", "at", "part", "hold"}


class Sheet(Sketch):
    """a sketch with free scalars, exact sums, and printed sizes that are measured and not imposed"""
    def __init__(self):
        super().__init__()
        self.scalars = {}

    def linear(self, of, name=None, **k):
        idx = [(self.index(n), float(c)) for n, c in of.items()]
        v0 = float(k.pop("is", 0.0))
        if k:
            raise TypeError(f"unknown keys {sorted(k)}")
        return self._add("linear", [dict(of)], lambda v: [sum(c * v[i] for i, c in idx) - v0], name)

    def index(self, n):
        if n in self.scalars:
            return self.scalars[n]
        p, _, k = str(n).rpartition(".")
        if k in ("x", "y") and p in self.pts:
            return self.pts[p] + (k == "y")
        if k == "r" and p in self.circles:
            return self.circles[p][1]
        raise SketchError(f"{n!r} is no scalar, point.x, point.y or circle.r")

    # ---------------------------------------------------------------- places a dimension starts from
    def spot(self, v, F):
        """a place as a point"""
        if isinstance(F, str):
            if F in self.pts:
                return self._xy(v, F)
            if F in self.circles or F in self.arcs:
                return self._cc(v, F)[0]
            (a, b) = self._l(v, F)
            return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        if "side" in F:
            (c, r), (dx, dy) = self._cc(v, F["side"]), toward(F["to"])
            return c[0] + r * dx, c[1] + r * dy
        a, b = F.get("touch") or F["meet"]
        if a not in self.lines:
            a, b = b, a
        if "touch" in F:
            if a in self.lines:
                (p, q), (c, r) = self._l(v, a), self._cc(v, b)
                u = self._dir((p, q))
                t = (c[0] - p[0]) * u[0] + (c[1] - p[1]) * u[1]
                return p[0] + t * u[0], p[1] + t * u[1]
            (c, r), (e, s) = self._cc(v, a), self._cc(v, b)
            if s > r:
                (c, r), (e, s) = (e, s), (c, r)
            D = math.dist(c, e) or 1e-12          # on the larger circle, on the line of centres, on the smaller one's side: right for one inside the other and for two side by side
            return c[0] + r * (e[0] - c[0]) / D, c[1] + r * (e[1] - c[1]) / D
        if a in self.lines and b in self.lines:
            (p, q), (s, t) = self._l(v, a), self._l(v, b)
            u, w = self._dir((p, q)), self._dir((s, t))
            d = u[0] * w[1] - u[1] * w[0]
            k = ((s[0] - p[0]) * w[1] - (s[1] - p[1]) * w[0]) / (d if abs(d) > 1e-9 else 1e-9)
            return p[0] + k * u[0], p[1] + k * u[1]
        if a in self.lines:
            (p, q), (c, r) = self._l(v, a), self._cc(v, b)
            u = self._dir((p, q))
            n, h = (-u[1], u[0]), (p[0] - c[0]) * -u[1] + (p[1] - c[1]) * u[0]
        else:
            (c, r), (e, s) = self._cc(v, a), self._cc(v, b)
            D = math.dist(c, e) or 1e-12
            n = ((e[0] - c[0]) / D, (e[1] - c[1]) / D)
            h, u = (D * D + r * r - s * s) / (2 * D), (-n[1], n[0])
        k = math.sqrt(max(r * r - h * h, 0.0))
        near = F.get("near") or self.spot(v, a) if a in self.lines or F.get("near") else None
        ends = [(c[0] + h * n[0] + z * k * u[0], c[1] + h * n[1] + z * k * u[1]) for z in (1, -1)]
        return min(ends, key=lambda p: math.dist(p, near)) if near else ends[0]

    def known(self, F, what, angle=False):
        names = lambda *kinds: [n for k in kinds for n in getattr(self, k)]
        if isinstance(F, str):
            if F not in names("lines") + ([] if angle else names("pts", "circles", "arcs")):
                raise BadJob(f"{what}: {F!r} is not a {'line' if angle else 'point, line or circle'} of this job")
            return
        if isinstance(F, dict) and not angle:
            if set(F) == {"side", "to"}:
                if F["side"] not in names("circles", "arcs"):
                    raise BadJob(f"{what}: side takes a circle, got {F['side']!r}")
                toward(F["to"])
                return
            for k, allowed in (("meet", {"meet", "near"}), ("touch", {"touch"})):
                if k in F and not set(F) - allowed:
                    two = F[k]
                    if not isinstance(two, list) or len(two) != 2 or any(n not in names("lines", "circles", "arcs") for n in two):
                        raise BadJob(f"{what}: {k} takes the names of two lines or circles, got {two!r}")
                    if k == "touch" and all(n in self.lines for n in two):
                        raise BadJob(f"{what}: two lines do not touch; use meet")
                    return
        raise BadJob(f"{what}: a place is a name, {{'meet': [a, b], 'near': [x, y]}}, {{'touch': [a, b]}} or {{'side': circle, 'to': '+x'}}, got {F!r}")

    # ---------------------------------------------------------------- one printed size
    def size(self, q, want):
        """v -> what the drawn shape measures there. want: the printed value, which of two angles that add up to 180 is meant"""
        what, kind = f"printed {q['id']}", q.get("kind", "length")
        if "sum" in q:
            if not isinstance(q["sum"], dict) or not q["sum"] or "of" in q:
                raise BadJob(f"{what}: sum is {{name: factor}}, without `of`")
            try:
                idx = [(self.index(n), float(c)) for n, c in q["sum"].items()]
            except SketchError as e:
                raise BadJob(f"{what}: {e}")
            return lambda v: sum(c * v[i] for i, c in idx)
        F = q.get("of")
        need = 1 if kind in ("radius", "diameter") else 2
        if kind not in ("length", "angle", "radius", "diameter") or not isinstance(F, list) or len(F) != need:
            raise BadJob(f"{what}: kind is length, angle, radius or diameter, and of lists {need} place{'s' if need > 1 else ''}")
        if need == 1:
            if F[0] not in self.circles and F[0] not in self.arcs:
                raise BadJob(f"{what}: a {kind} is a circle's, got {F[0]!r}")
            return lambda v: self._cc(v, F[0])[1] * (1 if kind == "radius" else 2)
        for f in F:
            self.known(f, what, kind == "angle")
        if kind == "angle":
            def turn(v):
                (a, b), (c, d) = (self._dir(self._l(v, n)) for n in F)
                g = math.degrees(math.atan2(a * d - b * c, a * c + b * d))
                return min((g, -g, 180 - g, 180 + g), key=lambda c: abs(c - want))
            return turn
        a, b = F
        if "along" in q:
            A = q["along"]
            if isinstance(A, dict):
                k = next(iter(A), None)
                if len(A) != 1 or k not in ("line", "square_to") or A[k] not in self.lines:
                    raise BadJob(f"{what}: along is x, y, [dx, dy], {{'line': name}} or {{'square_to': name}}")
                aim = (lambda v: self._dir(self._l(v, A[k]))) if k == "line" else (lambda v: (lambda u: (-u[1], u[0]))(self._dir(self._l(v, A[k]))))
            else:
                e = toward(A)
                aim = lambda v: e

            def gap(v):
                u, p, s = aim(v), self.spot(v, a), self.spot(v, b)
                return (s[0] - p[0]) * u[0] + (s[1] - p[1]) * u[1]
            self.signed.add(q["id"])
            self.square.append((q["id"], [n for n in F if isinstance(n, str) and n in self.lines], aim))
            return gap
        on = lambda f: isinstance(f, str) and f in self.lines
        if on(b) and not on(a):
            a, b = b, a
        if on(a):
            if on(b):
                self.square.append((q["id"], [a, b], None))

            def off(v):
                (p, r), s = self._l(v, a), self.spot(v, b)
                u = self._dir((p, r))
                return u[0] * (s[1] - p[1]) - u[1] * (s[0] - p[0])
            self.signed.add(q["id"])
            return off
        return lambda v: math.dist(self.spot(v, a), self.spot(v, b))


def toward(d):
    named = {"x": (1.0, 0.0), "+x": (1.0, 0.0), "-x": (-1.0, 0.0), "y": (0.0, 1.0), "+y": (0.0, 1.0), "-y": (0.0, -1.0)}
    if isinstance(d, str) and d in named:
        return named[d]
    try:
        x, y = (float(c) for c in d)
        n = math.hypot(x, y)
        return x / n, y / n
    except (TypeError, ValueError, ZeroDivisionError):
        raise BadJob(f"a direction is x, -x, y, -y or [dx, dy], got {d!r}")


# ------------------------------------------------------------------------------------------------ numbers
def _rows(A, b):
    """independent rows with the same solutions: redundant exact relations are common (three equal radii, a tangency stated twice)"""
    if not len(A):
        return A, b
    U, s, Vt = np.linalg.svd(A, full_matrices=False)
    k = int((s > 1e-7 * s[0]).sum()) if s.size and s[0] > 0 else 0
    return Vt[:k], (U[:, :k].T @ b) / s[:k]


def lsi(E, f, A, b, G, h):
    """min |E d - f| with A d = b (rows independent) and G d <= h; None when there is no such d"""
    from scipy.optimize import nnls
    n = E.shape[1]
    d0, Z = (A.T @ b, np.linalg.svd(A, full_matrices=True)[2][len(A):].T) if len(A) else (np.zeros(n), np.eye(n))
    if not Z.shape[1]:
        return d0 if not len(G) or (G @ d0 <= h + 1e-7).all() else None
    Q, R = np.linalg.qr(E @ Z)
    y0 = np.linalg.solve(R, Q.T @ (f - E @ d0))
    d = d0 + Z @ y0
    if not len(G) or (G @ d <= h + 1e-12).all():
        return d
    M = np.linalg.solve(R.T, (G @ Z).T).T                      # u = R (y - y0):  M u <= g
    g = h - G @ d
    try:
        u, _ = nnls(np.vstack([-M.T, -g]), np.r_[np.zeros(M.shape[1]), 1.0], maxiter=50 * len(g) + 200)
    except RuntimeError:
        return None
    r = np.r_[-M.T @ u, -g @ u - 1.0]
    if abs(r[-1]) < 1e-9 or np.linalg.norm(r) < 1e-7:
        return None
    return d + Z @ np.linalg.solve(R, -r[:-1] / r[-1])


class Solver:
    def __init__(self, sk, rows, pull):
        """rows: [(id, value, half band, measure)]"""
        self.sk, self.m = sk, 0
        self.exact = len(sk.cons)
        self.ids = [r[0] for r in rows]
        self.half = np.array([r[2] for r in rows], float)
        self.val = np.array([r[1] for r in rows], float)
        self.x0 = np.array(sk.x, float)
        self.size = max(float(np.ptp(self.x0)) if len(self.x0) else 1.0, 1.0)
        x = self.true(self.x0)
        self.start = self.x0 if x is None else x                   # the drawn positions with every exact relation true
        self.side = [-1.0 if i in sk.signed and fn(self.start) < 0 else 1.0 for i, _, _, fn in rows]          # a sheet prints no sign: which side the other end lies on is taken from the drawn positions
        for k, (i, v, _, fn) in enumerate(rows):
            sk._add("printed", [i], lambda x, fn=fn, v=v, k=k: [self.side[k] * fn(x) - v], f"printed:{i}")
        self.pull, self.m = pull, len(rows)

    def at(self, x):
        r = self.sk._res(x)[0]
        k = len(r) - self.m
        return r[:k], r[k:]

    def slope(self, x):
        J = self.sk._jac(x)
        k = len(J) - self.m
        return J[:k], J[k:]

    def true(self, x, steps=40):
        """the nearest x with every exact relation true, or None"""
        for _ in range(steps):
            h = self.at(x)[0]
            if not len(h) or np.abs(h).max() < 1e-10:
                return x
            A, b = _rows(self.slope(x)[0], -h)
            d = A.T @ b
            x = x + d * min(1.0, 0.25 * self.size / max(np.abs(d).max(), 1e-12))
        return x if np.abs(self.at(x)[0]).max() < 1e-8 else None

    def worst(self, x, use):
        r = self.at(x)[1]
        return float(np.max(np.abs(r[use]) / self.half[use])) if len(use) else 0.0

    def fit(self, x, use, hold=None, room=None, steps=40):
        """least squares on the printed values, exact relations kept, `hold` {row: offset from the printed value} exact too, and with `room` (one number a row) every used row within that part of its band"""
        hold = hold or {}
        H = sorted(hold)
        free = [i for i in use if i not in hold]
        for _ in range(steps):
            h, r = self.at(x)
            Jh, J = self.slope(x)
            A, b = _rows(np.vstack([Jh, J[H] / self.half[H, None]]) if H else Jh, np.r_[-h, [(hold[i] - r[i]) / self.half[i] for i in H]] if H else -h)
            w = self.pull / (1 + (self.pull * (x - self.x0) / 2.385) ** 2) ** 0.5           # a position far off what it can have been scaled wrong by is a bad guess: it stops pulling
            E = np.vstack([J[free] / self.half[free, None], np.diag(w)])
            f = np.r_[-r[free] / self.half[free], w * (self.x0 - x)]
            G, g = np.zeros((0, len(x))), np.zeros(0)
            if room is not None and free:
                G = np.vstack([J[free], -J[free]]) / np.r_[self.half[free], self.half[free]][:, None]
                g = np.r_[room[free] - r[free] / self.half[free], room[free] + r[free] / self.half[free]]
            d = lsi(E, f, A, b, G, g)
            if d is None:
                return None
            big = np.abs(d).max() if len(d) else 0.0
            x = x + d * min(1.0, 0.1 * self.size / max(big, 1e-12))
            if big < 1e-8:
                break
        h, r = self.at(x)
        if len(h) and np.abs(h).max() > 1e-7 or any(abs(r[i] - hold[i]) > 1e-6 for i in H):
            return None
        return x

    def minimax(self, x, use):
        """(x, largest miss in bands) as small as it gets near x"""
        from scipy.optimize import linprog
        s, tr, n = self.worst(x, use), 0.05 * self.size, len(x)
        for _ in range(80):
            h, r = self.at(x)
            Jh, J = self.slope(x)
            A, b = _rows(Jh, -h)
            K, c = J[use] / self.half[use, None], r[use] / self.half[use]
            one = -np.ones((len(use), 1))
            q = linprog(np.r_[np.zeros(n), 1.0], A_ub=np.vstack([np.hstack([K, one]), np.hstack([-K, one])]), b_ub=np.r_[-c, c], A_eq=np.hstack([A, np.zeros((len(A), 1))]) if len(A) else None, b_eq=b if len(A) else None,
                        bounds=[(-tr, tr)] * n + [(0, None)], method="highs")
            if q.x is None or s - q.x[-1] < 1e-7 * max(s, 1e-3):
                break
            V, V_ = np.linalg.svd(np.vstack([A, K]), full_matrices=False)[1:]
            V_ = V_[V > 1e-9 * V[0]]                               # only the part of the step that changes a number: what nothing measures stays where it was drawn
            y = self.true(x + V_.T @ (V_ @ q.x[:n]), 8)
            t = self.worst(y, use) if y is not None else math.inf
            if t < s - 0.1 * (s - q.x[-1]):
                x, s, tr = y, t, tr * 2
            else:
                tr /= 4
                if tr < 1e-9 * self.size:
                    break
        return x, s

    def solve(self, use, x=None):
        """(x, largest miss in bands): at most 1 when the used rows have a shape"""
        x = self.true(self.x0 if x is None else x)
        y = self.fit(x, use)
        y = x if y is None else y
        s = self.worst(y, use)
        if s <= ROOM:
            return y, s
        z, t = self.minimax(y, use)
        if t > 1 and y is not x:                                   # a second start, from the drawn positions alone
            w, u = self.minimax(x, use)
            if u < t:
                z, t = w, u
        return z, t

    # ---------------------------------------------------------------- contradictions
    def sparsest(self, x, use, s):
        """the fewest rows that still contradict, by the equations as they are straight lines at x"""
        from scipy.optimize import Bounds, LinearConstraint, milp
        h, r = self.at(x)
        Jh, J = self.slope(x)
        A, _ = _rows(Jh, -h)
        K, c, m, n = J[use] / self.half[use, None], r[use] / self.half[use], len(use), len(x)
        over = 1 + min(0.02, (s - 1) / 2)
        # unknowns: y+ , y- (m each, sum 1), z (one for each exact row, free), pick (m)
        k = len(A)
        rows = [LinearConstraint(np.hstack([K.T, -K.T, A.T if k else np.zeros((n, 0)), np.zeros((n, m))]), 0, 0),
                LinearConstraint(np.r_[np.ones(2 * m), np.zeros(k + m)][None], 1, 1), LinearConstraint(np.r_[c, -c, np.zeros(k + m)][None], over, np.inf),
                LinearConstraint(np.hstack([np.eye(m), np.eye(m), np.zeros((m, k)), -np.eye(m)]), -np.inf, 0)]
        q = milp(np.r_[np.zeros(2 * m + k), np.ones(m)], constraints=rows, integrality=np.r_[np.zeros(2 * m + k), np.ones(m)],
                 bounds=Bounds(np.r_[np.zeros(2 * m), np.full(k, -np.inf), np.zeros(m)], np.r_[np.ones(2 * m), np.full(k, np.inf), np.ones(m)]), options={"node_limit": 20000})
        return ([use[i] for i in range(m) if q.x[2 * m + k + i] > 0.5], q.status == 0) if q.x is not None else (list(use), False)

    def contradiction(self, use, x, s):
        """(rows, proven smallest): a set with no common shape of which every smaller part has one"""
        few, best = self.sparsest(x, use, s)
        if self.solve(few)[1] <= 1 + 1e-6:                        # curvature matters: fall back on leaving out one at a time from all of them
            few, best = list(use), False
        for i in list(few):
            rest = [j for j in few if j != i]
            if rest and self.solve(rest)[1] > 1 + 1e-6:
                few, best = rest, False
        return few, best

    def span(self, x, use, row):
        """lowest and highest value the used rows leave to `row` (a gradient or a printed row), by the straight-line equations at x; None for no limit"""
        from scipy.optimize import linprog
        h, r = self.at(x)
        Jh, J = self.slope(x)
        A, _ = _rows(Jh, -h)
        g, base = (J[row], self.val[row] + r[row]) if isinstance(row, (int, np.integer)) else (row, 0.0)
        K, c = J[use] / self.half[use, None], r[use] / self.half[use]
        out = []
        for z in (1, -1):
            q = linprog(z * g, A_ub=np.vstack([K, -K]), b_ub=np.r_[np.maximum(1 - c, 0), np.maximum(1 + c, 0)], A_eq=A if len(A) else None, b_eq=np.zeros(len(A)) if len(A) else None, bounds=[(-self.size, self.size)] * len(x), method="highs")
            # only a value that the search box itself limits is free; another unknown at the edge of the box says nothing about this one
            boxed = q.x is None or max(np.abs(q.lower.marginals).max(), np.abs(q.upper.marginals).max()) > 1e-7
            v = None if boxed else float(base + z * q.fun)
            out.append(v)
        return out

    # ---------------------------------------------------------------- the shape
    def settle(self, x, s, use, first=()):
        """centre the margins, then hold printed values exactly where the others allow it: those in `first` as long as the others stay in their bands at all"""
        y = self.fit(x, use, room=np.full(self.m, max(ROOM, s + 0.1 * (1 - s)) if s < 1 else s + 1e-6))
        x = x if y is None else y                                         # the bands leave no room to step: the point of smallest largest miss is the answer
        part = lambda y: np.abs(self.at(y)[1]) / self.half
        hold, no_limit = {}, np.ones(self.m)
        for i in first:
            y = self.fit(x, use, {**hold, i: 0.0}, no_limit, steps=20)
            if y is not None and (part(y)[use] <= 1 + 1e-6).all():
                x, hold[i] = y, 0.0
        for t in (ROOM, .6, .7, .8, .9) if hold else ():             # and the margins of the rest centred again
            y = self.fit(x, use, hold, np.full(self.m, t))
            if y is not None and (part(y)[use] <= t + 1e-6).all():
                x = y
                break
        room = np.maximum(ROOM, np.minimum(1.0, part(x) + 0.05))           # a tight chain uses more of its own bands, not of everybody's
        move = lambda y: np.abs(y - self.x0)
        reach = np.maximum(move(x), 1 / self.pull)                         # a round number is not worth pushing a position further off the drawing than it can have been scaled wrong

        def round_(v):
            return next((i for i, g in enumerate((10, 5, 1, .5, .1, .05, .01)) if abs(v / g - round(v / g)) < 1e-6), 9)
        order = sorted(use, key=lambda i: (round_(self.val[i]), -self.val[i], self.ids[i]))
        for finer in (False, True):
            for i in order:
                if i in hold:
                    continue
                off = 0.0
                if finer:
                    now, d = self.val[i] + self.at(x)[1][i], max(0, 2 - int(math.floor(math.log10(2 * self.half[i]) + 2.5)))
                    off = min((round(now, k) - self.val[i] for k in (d + 1, d + 2)), key=lambda o: abs(o) > room[i] * self.half[i])
                    if abs(off) > room[i] * self.half[i]:
                        continue
                y = self.fit(x, use, {**hold, i: off}, room, steps=12)
                if y is not None and (part(y)[use] <= room[use] + 1e-6).all() and (move(y) <= reach + 1e-6).all():
                    x, hold[i] = y, off
        return x

    def loose(self, x, use):
        """{name: direction or ''} of everything the printed numbers and exact relations leave free; ends of a line that only slide along it are left out"""
        sk = self.sk
        Jh, J = self.slope(x)
        M = np.vstack([Jh, J[use] / self.half[use, None] * self.half.min() if len(use) else J[:0]])
        sv = np.linalg.svd(M, full_matrices=True) if len(M) else (None, np.array([]), np.eye(len(x)))
        k = int((sv[1] > 1e-6 * sv[1][0]).sum()) if sv[1].size and sv[1][0] > 0 else 0
        N, out = sv[2][k:].T, {}
        centres = {c[0] for c in sk.circles.values()} | {p for a in sk.arcs.values() for p in a}
        for p, i in sk.pts.items():
            W = N[i:i + 2]
            if not W.size or np.abs(W).max() < 1e-5:
                continue
            on = [sk._dir(sk._l(x, n)) for n, e in sk.lines.items() if p in e]
            if on and p not in centres and all(np.abs(-u[1] * W[0] + u[0] * W[1]).max() < 1e-5 for u in on):
                continue
            s, u = np.linalg.svd(W)[1], np.linalg.svd(W)[0][:, 0]
            out[p] = "" if len(s) > 1 and s[1] > 1e-5 else [round(float(c), 4) for c in u]
        for n, i in [(f"{c}.r", v[1]) for c, v in sk.circles.items()] + list(sk.scalars.items()):
            if N.size and np.abs(N[i]).max() > 1e-5:
                out[n] = ""
        return out


# ------------------------------------------------------------------------------------------------ what comes back
def outline(sk, names, what):
    """(points for a prism, {name: a point on that piece}) of a closed chain"""
    clean = [str(n).lstrip("+-") for n in names]
    for n in clean:
        if n not in sk.lines and n not in sk.circles:
            raise BadJob(f"outline {what}: {n!r} is no line or circle of this job")
    if len(clean) < 2:
        raise BadJob(f"outline {what}: at least two pieces")
    x, J = sk.x, []
    for a, b in zip(clean, clean[1:] + clean[:1]):
        if a in sk.lines and b in sk.lines:
            J.append(sk.spot(x, {"meet": [a, b]}))
            continue
        t = sk.spot(x, {"touch": [a, b]})
        gap = lambda n: abs(math.dist(sk._cc(x, n)[0], t) - sk._cc(x, n)[1]) if n in sk.circles else 0.0
        if max(gap(a), gap(b)) < 1e-6:
            J.append(t)
            continue
        ln = next((n for n in (a, b) if n in sk.lines), None)          # they cross: of the two crossings the one nearer an end of the line, as drawn
        both = [sk.spot(x, {"meet": [a, b], "near": p}) for p in ([sk._xy(x, e) for e in sk.lines[ln]] if ln else [sk._cc(x, a)[0]])]
        J.append(min(both, key=lambda p: min(math.dist(p, sk._xy(x, e)) for e in sk.lines[ln])) if ln else both[0])
    pts, on = [list(J[-1])], {}
    for i, (raw, n) in enumerate(zip(names, clean)):
        p, q = J[i - 1], J[i]
        if n in sk.lines:
            pts.append(list(q))
            on[n] = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            continue
        c, r = sk._cc(x, n)
        a0, a1 = (math.atan2(e[1] - c[1], e[0] - c[0]) for e in (p, q))
        sw = (a1 - a0) % (2 * math.pi)
        if str(raw)[0] == "-" or str(raw)[0] != "+" and sw > math.pi:
            sw -= 2 * math.pi
        on[n] = (c[0] + r * math.cos(a0 + sw / 2), c[1] + r * math.sin(a0 + sw / 2))
        pts.append({"via": list(on[n]), "to": list(q)})
    if not isinstance(pts[-1], dict):
        pts.pop()
    r9 = lambda p: [round(float(c), 9) for c in p]
    return [{k: r9(v) for k, v in p.items()} if isinstance(p, dict) else r9(p) for p in pts], on


def on_step(sk, job, rows, where):
    """(part_check `dimension` rows for the printed list, {id: why there is none})"""
    pl = {"origin": [0, 0, 0], "x": [1, 0, 0], "y": [0, 1, 0], "at": 0.0, **(job.get("place") or {})}
    if set(pl) - {"origin", "x", "y", "at"}:
        raise BadJob(f"place: unknown keys {sorted(set(pl) - {'origin', 'x', 'y', 'at'})}")
    o, X, Y = (np.array(pl[k], float) for k in ("origin", "x", "y"))
    if abs(np.linalg.norm(X) - 1) > 1e-6 or abs(np.linalg.norm(Y) - 1) > 1e-6 or abs(X @ Y) > 1e-6:
        raise BadJob("place: x and y must be unit vectors square to each other")
    x = sk.x
    probe = job.get("probe") or {}

    def face(n):
        if n in probe:
            return probe[n]
        if n in where:
            return where[n]
        ends = [sk.spot(x, {"touch": a[:2]}) for _, k, a, _ in sk.cons if k in ("tangent_line_circle", "tangent_circles") and n in a[:2]]          # between the two places where its neighbours take over
        if n in sk.lines:
            return ((ends[0][0] + ends[1][0]) / 2, (ends[0][1] + ends[1][1]) / 2) if len(ends) == 2 else sk.spot(x, n)
        c, r = sk._cc(x, n)
        u = [sum(e[i] - c[i] for e in ends) for i in (0, 1)] if len(ends) == 2 else (0, 0)
        d = math.hypot(*u)
        return (c[0] + r * u[0] / d, c[1] + r * u[1] / d) if d > 0.05 * r else (c[0] + r, c[1])

    def row(q):
        at = float(q.get("at", pl["at"]))
        p3 = lambda p: [round(float(c), 6) for c in o + p[0] * X + p[1] * Y + at * np.cross(X, Y)]
        d3 = lambda u: [round(float(c), 9) for c in u[0] * X + u[1] * Y]

        def F(f):
            if isinstance(f, dict):
                if "side" in f:
                    c, r = sk._cc(x, f["side"])
                    u = toward(f["to"])
                    return {"side": p3((c[0] + r * u[0], c[1] + r * u[1]) if f["side"] not in probe else face(f["side"])), "to": d3(u)}
                k = "touch" if "touch" in f else "meet"
                return {k: [p3(face(n)) for n in f[k]]}
            if f in sk.lines:
                return {"plane": p3(face(f))}
            if f in sk.circles or f in sk.arcs:
                return {"axis": p3(sk._cc(x, f)[0])}
            if any(c[0] == f for c in sk.circles.values()):
                return {"axis": p3(sk._xy(x, f))}
            on = [n for n, e in sk.lines.items() if f in e] + [a[1] for _, k, a, _ in sk.cons if k in ("point_on_line", "point_on_circle") and a[0] == f]
            if len(on) < 2:
                raise LookupError(f"nothing on the part marks point {f}")
            return {"meet": [p3(face(n)) for n in on[:2]]}
        if "sum" in q:
            raise LookupError("a sum has no two places on the part")
        if q.get("kind") in ("radius", "diameter"):
            return {"of": [{"round": p3(face(q["of"][0]))}]}
        out = {"of": [F(f) for f in q["of"]]}
        if "along" in q:
            A = q["along"]
            u = toward(A) if not isinstance(A, dict) else sk._dir(sk._l(x, next(iter(A.values()))))
            out["along"] = d3(u if not isinstance(A, dict) or "line" in A else (-u[1], u[0]))
        return out
    done, left = [], {}
    for q in rows:
        keep = {k: q[k] for k in ("id", "value", "kind", "reads", "tol_mm") if k in q}
        try:
            done.append({"type": "dimension", **keep, **(q["part"] if "part" in q else row(q))})
        except LookupError as e:
            left[q["id"]] = str(e)
    return done, left


def load(job):
    """(sheet, printed rows that count, rows set aside)"""
    odd = sorted(k for k in job if not k.startswith("_") and k not in KEYS)
    if odd:
        raise BadJob(f"reconcile: unknown keys {odd}; known: {sorted(KEYS)}")
    rows = job.get("printed")
    if not isinstance(rows, list) or not rows or any(not isinstance(q, dict) or "id" not in q or "value" not in q for q in rows):
        raise BadJob('reconcile: "printed" is a list of {"id", "value", "of" or "sum", ...}')
    ids = [q["id"] for q in rows]
    if len(set(ids)) != len(ids):
        raise BadJob(f"printed: ids used twice: {sorted({i for i in ids if ids.count(i) > 1})}")
    for q in rows:
        if set(q) - ROW:
            raise BadJob(f"printed {q['id']}: unknown keys {sorted(set(q) - ROW)}; known: {sorted(ROW)}")
        if not isinstance(q["value"], str):
            raise BadJob(f"printed {q['id']}: give the value as a string, as printed, so that 36.20 keeps its two decimals")
    aside = job.get("set_aside") or {}
    if not isinstance(aside, dict) or set(aside) - set(ids) or any(not str(w).strip() for w in aside.values()):
        raise BadJob("set_aside is {id of a printed number: why}")
    sk = Sheet()
    sk.square, sk.signed = [], set()
    try:
        base = from_job({k: job.get(k, {}) for k in ("points", "lines", "circles", "arcs")})
        sk.x, sk.pts, sk.lines, sk.circles, sk.arcs = base.x, base.pts, base.lines, base.circles, {}
        for n, v in (job.get("scalars") or {}).items():
            if n in sk.pts or n in sk.lines or n in sk.circles:
                raise BadJob(f"scalar {n}: that name is taken")
            sk.scalars[n] = len(sk.x)
            sk.x.append(float(v))
        for n, a in base.arcs.items():
            sk.arc(n, *a)
        bad = {"solve", "get", "loop", "point", "line", "circle", "arc", "chain", "arc_geom", "r", "index", "spot", "known", "size"}
        for c in job.get("constraints") or []:
            c = dict(c)
            t = c.pop("type", "")
            if t in bad or t.startswith("_") or not callable(getattr(sk, t, None)):
                raise BadJob(f"unknown constraint type {t!r}")
            getattr(sk, t)(**c)
    except (SketchError, TypeError, ValueError, KeyError) as e:
        raise BadJob(f"reconcile: {e}")
    return sk, [q for q in rows if q["id"] not in aside], [q for q in rows if q["id"] in aside]


def reconcile(job, out, log, **opts):
    """put all printed numbers of a drawing together before modelling: each is a band of half its last digit, drawn relations (tangent, parallel, equal) are exact, scaled positions only a weak pull.
    Gives positions, radii and outlines that meet every printed number, or names the smallest set that contradicts itself; says what no number fixes. The job format is in reconcile.py."""
    sk, rows, aside = load(job)
    drawn = float(job.get("drawn_mm", DRAWN))
    if not drawn > 0:
        raise BadJob("drawn_mm is how far off a scaled position can be, in mm, above 0")
    every = rows + aside
    bands = [band_of(q) for q in every]
    fns = [sk.size(q, v) for q, (v, _) in zip(every, bands)]
    relations = len(sk.cons)
    S = Solver(sk, [(q["id"], v, t, fn) for q, (v, t), fn in zip(every, bands, fns)], 1 / drawn)
    use = list(range(len(rows)))
    x = S.true(S.x0)
    if x is None:
        cons, sk.cons = sk.cons, sk.cons[:relations]
        names = sk._conflict_set(S.x0) or [sk._first_offender(S.x0)]
        sk.cons = cons
        raise BadJob(f"the exact relations alone have no shape near the drawn positions; look at {names}")
    x, s = S.solve(use, x)
    if s > 1 + 1e-6:                                             # two ends drawn so close that a scaling error can have swapped them: try them the other way round
        for i in [i for i in use if S.ids[i] in sk.signed and S.val[i] < NEAR and abs(fns[i](S.start)) < NEAR]:
            S.side[i] *= -1
            y, t = S.solve(use)
            if t <= 1 + 1e-6:
                x, s = y, t
                break
            S.side[i] *= -1
    checks, metrics = {}, {"printed": len(rows), "unknowns": len(S.x0)}
    if s > 1 + 1e-6:
        conflicts, left, y, t = [], list(use), x, s
        while t > 1 + 1e-6 and left and len(conflicts) < 10:
            few, best = S.contradiction(left, y, t)
            them = {}
            for i in few:
                rest = [j for j in few if j != i]
                z, _ = S.solve(rest) if rest else (x, 0)
                lo, hi = S.span(z, rest, i) if rest else (None, None)
                them[S.ids[i]] = {"printed": every[i]["value"], "the_others_give": [None if v is None else round(v, 4) for v in (lo, hi)], "without_it_all_fit": bool(S.solve([j for j in use if j != i])[1] <= 1 + 1e-6)}
            conflicts.append({"readings": them, "smallest": best})
            left = [j for j in left if j not in few]
            y, t = S.solve(left)
        checks["printed_numbers_agree"] = {"pass": False, "largest_miss_in_bands": round(s, 3), "conflicts": conflicts,
                                           "why": "no shape near the drawn one meets these together. One of them is misread, belongs to another feature, or the sheet contradicts itself: look again, then correct it or name it in set_aside"}
        log("reconcile", "warn", conflicts=[sorted(c["readings"]) for c in conflicts])
        return {"outputs": {}, "checks": checks, "metrics": metrics}
    x = S.settle(x, s, use, [i for i in use if rows[i].get("hold")])
    sk.x = [float(v) for v in x]
    r = S.at(x)[1]
    for i, names, aim in sk.square:                              # a distance between lines that are not parallel, or along a direction not square to a line, is no one number
        u = aim(x) if aim else sk._dir(sk._l(x, names[0]))
        for n in names:
            w = sk._dir(sk._l(x, n))
            if abs(w[0] * u[0] + w[1] * u[1] if aim else w[0] * u[1] - w[1] * u[0]) > 1e-6:
                raise BadJob(f"printed {i}: line {n} is not {'square to the direction it is measured along' if aim else 'parallel to the other'}: add that relation, or measure to a point")
    sizes = {q["id"]: {"printed": q["value"], "is": round(float(v + e), 6), "of_band": round(float(abs(e) / t), 3)} for q, (v, t), e in zip(every, bands, r)}
    loose = S.loose(x, use)
    moved = {n: round(float(max(abs(a - b) for a, b in zip(x[i:i + 2], S.x0[i:i + 2]))), 3) for n, i in sk.pts.items()} | {f"{n}.r": round(float(abs(x[c[1]] - S.x0[c[1]])), 3) for n, c in sk.circles.items()} | {n: round(float(abs(x[i] - S.x0[i])), 3) for n, i in sk.scalars.items()}
    wish = {q["id"]: sizes[q["id"]]["is"] for i, q in enumerate(rows) if q.get("hold") and abs(r[i]) > 1e-6}
    if wish:
        checks["held_exactly"] = {"pass": False, "not_held": wish, "why": "the other printed numbers leave no room for these to be exactly as printed: take `hold` off, the values given here meet all"}
    checks["printed_numbers_agree"] = {"pass": True, "largest_miss_in_bands": round(S.worst(x, use), 3)}
    seen = []
    if "drawn_mm" in job:
        far = {n: v for n, v in moved.items() if v > 5 * float(job["drawn_mm"])}
        checks["near_the_drawing"] = {"pass": not far, "moved_more_than_mm": 5 * float(job["drawn_mm"]), "far": far}
    else:
        seen.append({"check": "near_the_drawing", "why": f"no drawn_mm given; the largest move was {max(moved.values(), default=0)} mm, at {max(moved, key=moved.get) if moved else ''}"})
    play = {}
    for n, i in [(f"{p}.{k}", j + (k == "y")) for p, j in sk.pts.items() if p not in loose for k in "xy"] + [(f"{c}.r", v[1]) for c, v in sk.circles.items()] + list(sk.scalars.items()):
        if n in loose or len(x) > 200:
            continue
        g = np.zeros(len(x))
        g[i] = 1.0
        lo, hi = S.span(x, use, g)
        if lo is not None and hi is not None and hi - lo > 0.2 and hi - lo > 4 * S.half[use].max():
            play[n] = [round(float(x[i] + lo), 3), round(float(x[i] + hi), 3)]
    shapes, where = {}, {}
    for n, chain in (job.get("outlines") or {}).items():
        shapes[n], on = outline(sk, chain, n)
        where.update({k: v for k, v in on.items() if k not in where})
    reqs, unplaced = on_step(sk, job, rows, where)
    f6 = lambda v: round(float(v), 9)
    got = {"points": {n: [f6(c) for c in sk.get(n)] for n in sk.pts}, "circles": {n: [c[0], f6(sk.r(n))] for n, c in sk.circles.items()}, "scalars": {n: f6(x[i]) for n, i in sk.scalars.items()},
           "outlines": shapes, "sizes": sizes, "scaled_only": loose, "barely_fixed": play, "set_aside": job.get("set_aside") or {}, "requirements": reqs, "no_requirement": unplaced}
    path = os.path.join(out, "reconciled.json")
    with open(path, "w") as f:
        json.dump(got, f, indent=1)
    metrics.update(sizes=sizes, scaled_only=loose, barely_fixed=play, set_aside={q["id"]: {**sizes[q["id"]], "why": job["set_aside"][q["id"]]} for q in aside}, no_requirement=unplaced)
    log("reconcile", "info", held=sum(v["of_band"] < 1e-4 for v in sizes.values()), scaled_only=sorted(loose))
    return {"outputs": {"reconciled": path}, "checks": checks, "metrics": metrics, "not_checked": seen}
