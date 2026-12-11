"""3D assembly mates on the same solver as the sketch (constraints.py): rigid bodies, mate constraints, mobility by rank.

Each body has six unknowns (translation + rotation vector, Rodrigues). A mate is a set of residual equations between features
fixed in two bodies (points, axes, planes). Composite joints (revolute, prismatic, cylindrical, planar, spherical, fixed) are mates
that remove the textbook number of degrees of freedom.

Mobility is measured, not assumed: dof = 6 (bodies - ground) - rank(J) at the solved pose (SVD, Golub & Van Loan 2013 sec. 2.5).
It is reported next to the Chebychev-Grubler-Kutzbach count M = 6 (n - 1) - sum(constraints removed) (Gruebler 1917; Norton, Design of
Machinery 6th ed. sec. 2.2): when the two differ the assembly is over-constrained by geometry (every planar linkage built from
parallel-axis revolutes in 3D is, so Grubler says -2 and the measured mobility is 1). Redundant mates and conflicting mates are
named, as in the sketch solver.
Limits: rigid bodies, local solver (one assembly branch from the starting pose), no contact or clearance. Joint limits are reported
as violations along a sweep, not enforced as inequalities."""
import math
import numpy as np
from .constraints import Sketch, TOL


def _rot(rv):
    th = float(np.linalg.norm(rv))
    if th < 1e-12:
        return np.eye(3)
    k = np.asarray(rv, float) / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * K @ K


def _unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def _perp(d):
    """two unit vectors orthogonal to d and to each other (a fixed local basis, so the equations stay smooth)"""
    d = _unit(d)
    a = np.array([1.0, 0, 0]) if abs(d[0]) < 0.9 else np.array([0, 1.0, 0])
    u = _unit(np.cross(d, a))
    return u, np.cross(d, u)


class Assembly(Sketch):
    def __init__(self):
        super().__init__()
        self.bodies = {}        # name -> index
        self.feat = {}          # (body, feature) -> ("point"|"axis"|"plane", data)
        self.removed = 0        # rows the mates intend to remove, for the Grubler count
        self.ground = None
        self.limits = []
        self.drv = {}            # driver name -> current value (radians), swept by sweep()

    # ------------------------------------------------------------------ bodies and features
    def body(self, name, t=(0, 0, 0), rotvec=(0, 0, 0)):
        self.bodies[name] = len(self.x)
        self.x += [float(a) for a in t] + [float(a) for a in rotvec]
        return name

    def _T(self, v, b):
        i = self.bodies[b]
        return np.asarray(v[i:i + 3]), _rot(v[i + 3:i + 6])

    def point(self, body, name, p):
        self.feat[(body, name)] = ("point", np.asarray(p, float))

    def axis(self, body, name, p, d):
        self.feat[(body, name)] = ("axis", (np.asarray(p, float), _unit(d)))

    def plane(self, body, name, p, n):
        self.feat[(body, name)] = ("plane", (np.asarray(p, float), _unit(n)))

    def _f(self, b, n, kind):
        k, d = self.feat[(b, n)]
        if k != kind:
            raise ValueError(f"{b}.{n} is a {k}, not a {kind}")
        return d

    def _wp(self, v, b, p):
        t, R = self._T(v, b)
        return t + R @ p

    def _wd(self, v, b, d):
        return self._T(v, b)[1] @ d

    # ------------------------------------------------------------------ elementary mates
    def _row(self, kind, args, fn, n_rows, name=None, count=True):
        if count:
            self.removed += n_rows
        return self._add(kind, args, fn, name)

    def fix(self, body, name=None):
        """ground a body where it is (not counted as a mate: it is the frame)"""
        i = self.bodies[body]
        x0 = list(self.x[i:i + 6])
        self.ground = body
        return self._row("ground", [body], lambda v: [v[i + k] - x0[k] for k in range(6)], 6, name or f"ground:{body}", count=False)

    def coincident(self, b1, p1, b2, p2, name=None):
        P1, P2 = self._f(b1, p1, "point"), self._f(b2, p2, "point")
        return self._row("coincident", [b1, p1, b2, p2], lambda v: list(self._wp(v, b1, P1) - self._wp(v, b2, P2)), 3, name)

    def point_on_plane(self, b1, p, b2, pl, offset=0.0, name=None):
        P = self._f(b1, p, "point")
        q, n = self._f(b2, pl, "plane")
        return self._row("point_on_plane", [b1, p, b2, pl], lambda v: [float(np.dot(self._wp(v, b1, P) - self._wp(v, b2, q), self._wd(v, b2, n))) - offset], 1, name)

    def parallel_axes(self, b1, a1, b2, a2, name=None):
        _, d1 = self._f(b1, a1, "axis")
        _, d2 = self._f(b2, a2, "axis")
        u, w = _perp(d2)
        return self._row("parallel_axes", [b1, a1, b2, a2], lambda v: [float(np.dot(self._wd(v, b1, d1), self._wd(v, b2, u))), float(np.dot(self._wd(v, b1, d1), self._wd(v, b2, w)))], 2, name)

    def coaxial(self, b1, a1, b2, a2, name=None):
        p1, d1 = self._f(b1, a1, "axis")
        p2, d2 = self._f(b2, a2, "axis")
        u, w = _perp(d2)

        def f(v):
            D1, D2 = self._wd(v, b1, d1), self._wd(v, b2, d2)
            U, W = self._wd(v, b2, u), self._wd(v, b2, w)
            dp = self._wp(v, b1, p1) - self._wp(v, b2, p2)
            return [float(np.dot(D1, U)), float(np.dot(D1, W)), float(np.dot(dp, U)), float(np.dot(dp, W))]
        return self._row("coaxial", [b1, a1, b2, a2], f, 4, name)

    def axial_stop(self, b1, a1, b2, a2, offset=0.0, name=None):
        """the origin point of axis 1 sits `offset` along axis 2 from its origin (fixes sliding along a shared axis)"""
        p1, _ = self._f(b1, a1, "axis")
        p2, d2 = self._f(b2, a2, "axis")
        return self._row("axial_stop", [b1, a1, b2, a2], lambda v: [float(np.dot(self._wp(v, b1, p1) - self._wp(v, b2, p2), self._wd(v, b2, d2))) - offset], 1, name)

    def roll_lock(self, b1, a1, b2, a2, name=None):
        """stop rotation about a shared axis: a vector perpendicular to axis 1 stays perpendicular to the perpendicular of axis 2"""
        _, d1 = self._f(b1, a1, "axis")
        _, d2 = self._f(b2, a2, "axis")
        u1, _ = _perp(d1)
        u2, w2 = _perp(d2)
        return self._row("roll_lock", [b1, a1, b2, a2], lambda v: [float(np.dot(self._wd(v, b1, u1), self._wd(v, b2, w2)))], 1, name)

    def angle_about(self, b1, a1, b2, a2, deg, name=None):
        """prescribed rotation of body 1 relative to body 2 about their shared axis (the driver of a revolute)"""
        _, d1 = self._f(b1, a1, "axis")
        _, d2 = self._f(b2, a2, "axis")
        u1, w1 = _perp(d1)
        u2, w2 = _perp(d2)
        key = name or f"angle#{len(self.cons)}"
        self.drv[key] = math.radians(deg)

        def f(v):
            th = self.drv[key]
            a, b = self._wd(v, b1, u1), self._wd(v, b2, u2)
            D = self._wd(v, b2, d2)
            ang = math.atan2(float(np.dot(np.cross(b, a), D)), float(np.dot(a, b)))
            return [(ang - th + math.pi) % (2 * math.pi) - math.pi]
        return self._row("angle_about", [b1, a1, b2, a2, deg], f, 1, key, count=False)

    def distance_along(self, b1, a1, b2, a2, d, name=None):
        """prescribed slide of axis-1 origin along axis 2 (the driver of a prismatic)"""
        return self.axial_stop(b1, a1, b2, a2, offset=d, name=name or "slide_driver")

    # ------------------------------------------------------------------ joints = composite mates
    def revolute(self, b1, a1, b2, a2, name=None):
        self.coaxial(b1, a1, b2, a2, name and name + ":coaxial"), self.axial_stop(b1, a1, b2, a2, name=name and name + ":stop")
        return name

    def prismatic(self, b1, a1, b2, a2, name=None):
        self.coaxial(b1, a1, b2, a2, name and name + ":coaxial"), self.roll_lock(b1, a1, b2, a2, name and name + ":roll")
        return name

    def cylindrical(self, b1, a1, b2, a2, name=None):
        return self.coaxial(b1, a1, b2, a2, name)

    def spherical(self, b1, p1, b2, p2, name=None):
        return self.coincident(b1, p1, b2, p2, name)

    def planar(self, b1, pl1, b2, pl2, name=None):
        q1, n1 = self._f(b1, pl1, "plane")
        _, n2 = self._f(b2, pl2, "plane")
        u, w = _perp(n2)
        self._row("planes_parallel", [b1, pl1, b2, pl2], lambda v: [float(np.dot(self._wd(v, b1, n1), self._wd(v, b2, u))), float(np.dot(self._wd(v, b1, n1), self._wd(v, b2, w)))], 2, name and name + ":parallel")
        self._row("plane_contact", [b1, pl1, b2, pl2], lambda v: [float(np.dot(self._wp(v, b1, q1) - self._wp(v, b2, self._f(b2, pl2, "plane")[0]), self._wd(v, b2, n2)))], 1, name and name + ":contact")
        return name

    def rigid(self, b1, b2, name=None):
        """weld two bodies at their current relative pose"""
        T1, R1 = self._T(np.array(self.x), b1)
        T2, R2 = self._T(np.array(self.x), b2)
        rel_t, rel_R = R2.T @ (T1 - T2), R2.T @ R1

        def f(v):
            t1, r1 = self._T(v, b1)
            t2, r2 = self._T(v, b2)
            E = r2.T @ r1 - rel_R
            return list(r2.T @ (t1 - t2) - rel_t) + [E[0, 1], E[0, 2], E[1, 2]]
        return self._row("rigid", [b1, b2], f, 6, name)

    # ------------------------------------------------------------------ measures, limits, sweeps
    def rel_angle(self, b1, a1, b2, a2):
        """measure: signed rotation (deg) of body 1 relative to body 2 about their shared axis"""
        _, d1 = self._f(b1, a1, "axis")
        _, d2 = self._f(b2, a2, "axis")
        u1, _ = _perp(d1)
        u2, _ = _perp(d2)

        def m(v):
            a, b, D = self._wd(v, b1, u1), self._wd(v, b2, u2), self._wd(v, b2, d2)
            return math.degrees(math.atan2(float(np.dot(np.cross(b, a), D)), float(np.dot(a, b))))
        return m

    def rel_slide(self, b1, a1, b2, a2):
        """measure: distance of axis-1 origin along axis 2 from axis-2 origin"""
        p1, _ = self._f(b1, a1, "axis")
        p2, d2 = self._f(b2, a2, "axis")
        return lambda v: float(np.dot(self._wp(v, b1, p1) - self._wp(v, b2, p2), self._wd(v, b2, d2)))

    def limit(self, name, measure, lo, hi):
        """a joint range: reported as a violation wherever the measure leaves [lo, hi] (not enforced)"""
        self.limits.append((name, measure, lo, hi))

    def sweep(self, driver, values_deg, measures=None):
        """drive `driver` (an angle_about name) through values by continuation from the current pose. Rows: value, ok, measures, violations.
        A pose the solver cannot reach is ok=False (the mechanism cannot get there on this branch)."""
        rows = []
        x0 = list(self.x)
        for val in values_deg:
            self.drv[driver] = math.radians(val)
            rep = Sketch.solve(self)
            ok = rep["status"] != "no_solution"
            row = {"value": float(val), "ok": ok}
            if ok:
                v = np.array(self.x)
                row["measures"] = {k: float(f(v)) for k, f in (measures or {}).items()}
                row["violations"] = [n for n, f, lo, hi in self.limits if not (lo - 1e-9 <= f(v) <= hi + 1e-9)]
            rows.append(row)
        return rows

    # ------------------------------------------------------------------ analysis
    def _free_vars(self, J):
        _, s, Vt = np.linalg.svd(J) if J.size else (None, np.array([]), np.eye(len(self.x)))
        rank = int((s > 1e-7 * s[0]).sum()) if s.size and s[0] > 0 else 0
        N = Vt[rank:]
        nm = {}
        for b, i in self.bodies.items():
            for k, a in enumerate(("tx", "ty", "tz", "rx", "ry", "rz")):
                nm[i + k] = f"{b}.{a}"
        return [nm[i] for i in range(len(self.x)) if N.size and np.max(np.abs(N[:, i])) > 1e-6]

    def solve(self, apply=True):
        rep = super().solve(apply)
        n = len(self.bodies)
        rep["bodies"] = n
        rep["grubler"] = 6 * (n - 1) - self.removed          # textbook count, ground excluded
        if "dof" in rep:
            rep["mobility"] = rep["dof"] - (6 if self.ground is None else 0)
            rep["over_constrained_by_geometry"] = rep["mobility"] > rep["grubler"]
        return rep

    def pose(self, body):
        t, R = self._T(np.array(self.x), body)
        return t.tolist(), R.tolist()

    def world_point(self, body, name):
        return self._wp(np.array(self.x), body, self._f(body, name, "point")).tolist()
