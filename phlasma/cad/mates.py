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
        u2, _ = _perp(d2)

        def raw(v):
            a, b = self._wd(v, b1, u1), self._wd(v, b2, u2)
            return math.atan2(float(np.dot(np.cross(b, a), self._wd(v, b2, d2))), float(np.dot(a, b)))
        ref = raw(self.x)   # the angle the bodies are built at is the locked one (local bases differ when the axes differ)
        return self._row("roll_lock", [b1, a1, b2, a2], lambda v: [(raw(v) - ref + math.pi) % (2 * math.pi) - math.pi], 1, name)

    def angle_about(self, b1, a1, b2, a2, deg, name=None, at_build=False):
        """prescribed rotation of body 1 relative to body 2 about their shared axis (the driver of a revolute)"""
        _, d1 = self._f(b1, a1, "axis")
        _, d2 = self._f(b2, a2, "axis")
        u1, w1 = _perp(d1)
        u2, w2 = _perp(d2)
        key = name or f"angle#{len(self.cons)}"
        self.drv[key] = math.radians(deg)
        off = [0.0]

        def raw(v):
            a, b = self._wd(v, b1, u1), self._wd(v, b2, u2)
            D = self._wd(v, b2, d2)
            return math.atan2(float(np.dot(np.cross(b, a), D)), float(np.dot(a, b)))
        if at_build:   # the two bodies' local bases differ when the axis is not +Z: take the angle the bodies are built at as `deg`
            off[0] = raw(self.x) - self.drv[key]

        def f(v):
            th = self.drv[key] + off[0]
            return [(raw(v) - th + math.pi) % (2 * math.pi) - math.pi]
        return self._row("angle_about", [b1, a1, b2, a2, deg], f, 1, key, count=False)

    def distance_along(self, b1, a1, b2, a2, d, name=None):
        """prescribed slide of axis-1 origin along axis 2 (the driver of a prismatic)"""
        p1, _ = self._f(b1, a1, "axis")
        p2, d2 = self._f(b2, a2, "axis")
        key = name or f"slide#{len(self.cons)}"
        self.drv[key] = float(d)
        return self._row("distance_along", [b1, a1, b2, a2, d], lambda v: [float(np.dot(self._wp(v, b1, p1) - self._wp(v, b2, p2), self._wd(v, b2, d2))) - self.drv[key]], 1, key, count=False)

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
            E = (r2.T @ r1) @ rel_R.T - np.eye(3)      # identity at the weld pose whatever the relative orientation, so the three skew entries are independent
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
            rep = Sketch.solve(self, quick=True)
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


# ---------------------------------------------------------------------------------------------- Mech bridge
def _rotvec(R):
    from scipy.spatial.transform import Rotation
    return Rotation.from_matrix(R).as_rotvec()


def from_mech(mech, q=None):
    """Build an Assembly from a phlasma.cad.mech.Mech at joint values q (default home). Parts joined by fixed joints are one rigid body
    (Mech.groups(), so 39 parts of the Stinger index drive are 4 bodies); every non-fixed joint becomes a revolute (continuous or limited)
    or prismatic mate between the bodies of its parent and child, with a driver at its current value.
    Returns (assembly, drivers, group_of): drivers maps joint name -> (driver name, kind), group_of maps part -> body name."""
    W = mech.pose(q)
    v = mech.values(q)
    group_of = mech.groups()
    a = Assembly()
    reps = sorted(set(group_of.values()))
    for g in reps:
        a.body(g, W[g][:3, 3], _rotvec(W[g][:3, :3]))
    roots = {group_of[r] for r in mech.root()}
    for r in sorted(roots):
        a.fix(r)
    drivers = {}
    for name, j in mech.joints.items():
        if j.kind == "fixed":
            continue
        F = W[j.parent] @ j.origin
        ax_w, p_w = F[:3, :3] @ np.asarray(j.axis, float), F[:3, 3]
        gp, gc = group_of[j.parent], group_of[j.child]
        for body in (gp, gc):
            Mi = np.linalg.inv(W[body])
            # a prismatic child sits `value` along the axis from the zero-value frame F; put its axis point there so the slide is the value
            pb = p_w + (float(v[name]) * ax_w if (body == gc and j.kind == "prismatic") else 0.0)
            a.axis(body, name, Mi[:3, :3] @ pb + Mi[:3, 3], Mi[:3, :3] @ ax_w)
        if j.kind in ("revolute", "continuous"):
            a.revolute(gc, name, gp, name, name=name)
            drivers[name] = (a.angle_about(gc, name, gp, name, float(v[name]), name=f"drive:{name}", at_build=True), "angle")
        else:
            a.coaxial(gc, name, gp, name, name=f"{name}:coaxial")
            a.roll_lock(gc, name, gp, name, name=f"{name}:roll")
            drivers[name] = (a.distance_along(gc, name, gp, name, float(v[name]), name=f"drive:{name}"), "slide")
    return a, drivers, group_of


def _part_world(a, mech, group_of, W0, n):
    g = group_of[n]
    t, R = a.pose(g)
    G = np.eye(4)
    G[:3, :3], G[:3, 3] = np.array(R), np.array(t)
    return G @ np.linalg.inv(W0[g]) @ W0[n]


def _drive(a, drivers, mech, q):
    """walk the mate model's drivers from where it stands to the joint values q (dict of driven joints), solving at each step; step count
    comes from the driven joints, followers (a worm, a Geneva) move in lockstep, and a failed walk is retried at half the step."""
    vals = mech.values(q)
    tgt = {d: (math.radians(vals[name]) if kind == "angle" else float(vals[name])) for name, (d, kind) in drivers.items()}
    cur = dict(a.drv)
    free = [(d, k) for name, (d, k) in drivers.items() if mech.joints[name].mimic is None]
    steps = max(1, int(math.ceil(max([abs(tgt[d] - cur[d]) / (math.radians(5) if k == "angle" else 2.0) for d, k in free] + [0.0]))))
    x0 = list(a.x)
    rep = {"status": "fully_constrained", "residual": 0.0}
    for attempt in range(5):
        a.x = list(x0)
        for i in range(1, steps + 1):
            for d in tgt:
                a.drv[d] = cur[d] + (tgt[d] - cur[d]) * i / steps
            rep = Sketch.solve(a, quick=True)
            if rep["status"] == "no_solution":
                break
        if rep["status"] != "no_solution":
            break
        steps *= 2
    return rep


def solved_poses(mech, q=None):
    """every part's 4x4 world pose as the MATE MODEL solves it at joint values q (not Mech.pose): {part: matrix}, or None if the model cannot get there"""
    a, drivers, group_of = from_mech(mech)
    W0 = mech.pose()
    if _drive(a, drivers, mech, q or {})["status"] == "no_solution":
        return None
    return {n: _part_world(a, mech, group_of, W0, n) for n in mech.parts}


def export_step_at(mech, qs, out_dir, prefix=None):
    """STEP assemblies of the mechanism with every part placed by the mate solver at each joint-value set in `qs` (dict, or list of dicts).
    Parts without a solid shape are skipped. Returns [{"q", "path", "parts"}]; a pose the mate model cannot reach is reported, not written."""
    import os
    from build123d import Compound, Location, export_step
    from .mech import _euler_zyx
    os.makedirs(out_dir, exist_ok=True)
    qs = [qs] if isinstance(qs, dict) else list(qs)
    a, drivers, group_of = from_mech(mech)
    W0 = mech.pose()
    rows = []
    for i, q in enumerate(qs):
        rep = _drive(a, drivers, mech, q)
        if rep["status"] == "no_solution":
            rows.append({"q": q, "path": None, "parts": 0, "error": "the mate model cannot reach this pose"})
            continue
        shapes = []
        for n, part in mech.parts.items():
            if part.shape is None:
                continue
            G = _part_world(a, mech, group_of, W0, n)
            sh = part.shape.moved(Location(tuple(G[:3, 3]), _euler_zyx(G[:3, :3])))
            sh.label = n
            shapes.append(sh)
        path = os.path.join(out_dir, f"{prefix or mech.name}_pose{i}.step")
        export_step(Compound(shapes, label=mech.name), path)
        rows.append({"q": q, "path": path, "parts": len(shapes)})
    return rows


DENSITY_G_CC = {"aluminium": 2.70, "aluminum": 2.70, "steel": 7.85, "stainless": 8.0, "titanium": 4.43, "brass": 8.5, "bronze": 8.8,
                "printed": 1.25, "composite": 1.6, "rubber": 1.1, "copper": 8.96, "stone": 2.4, "wood": 0.6}


def part_mass_kg(mech, name):
    """mass of a part from its mesh volume and its material's density (proxy shapes give proxy masses: say so wherever it is used)"""
    p = mech.parts[name]
    d = DENSITY_G_CC.get(str(p.material).lower())
    if d is None:
        raise ValueError(f"part {name}: no density for material {p.material!r}")
    return float(p.mesh.volume) / 1000.0 * d / 1000.0


def _set_targets(a, drivers, mech, q):
    vals = mech.values(q)
    for name, (d, kind) in drivers.items():
        a.drv[d] = math.radians(vals[name]) if kind == "angle" else float(vals[name])


def driver_loads(mech, q, loads, eps=1e-4):
    """Torque or force each driven joint must supply to hold `loads` in equilibrium at joint values q (frictionless, quasi-static),
    by the principle of virtual work on the mate model: tau_j = -sum_i F_i . dP_i/dq_j (central difference), with dP/dq taken by moving that joint a small step
    (its mimic followers move in lockstep through their coupling, so a worm or Geneva carries its ratio automatically) and re-solving.
    loads: [{"part": name, "point": [x, y, z] in the part's own frame (mm), "force": [Fx, Fy, Fz] world newtons}], or "gravity_kg" on a
    part (force = m g at the point), or "self_weight": true (the part's own weight at its centre of mass), or "world_point": [x, y, z] with
    optional "at": q (the point as placed at pose q, then carried with the part). Returns {joint: value}: N*m for a revolute, N for a prismatic. Only the non-mimic joints are driven."""
    a, drivers, group_of = from_mech(mech)
    W0 = mech.pose()
    rep = _drive(a, drivers, mech, q or {})
    if rep["status"] == "no_solution":
        return None
    base_x = list(a.x)
    pts, F = [], []
    Wq = mech.pose(q)
    for ld in loads:
        if ld.get("self_weight"):        # the part's own weight at its centre of mass (mesh volume x material density)
            pt = list(np.asarray(mech.parts[ld["part"]].mesh.center_mass, float))
            force = np.array([0.0, 0.0, -9.80665 * part_mass_kg(mech, ld["part"])])
        else:
            if "world_point" in ld:       # a point given in world coordinates at the pose `at` (default: the pose being solved)
                Wp = mech.pose(ld.get("at", q))[ld["part"]]
                pt = list((np.linalg.inv(Wp) @ np.array(list(ld["world_point"]) + [1.0]))[:3])
            else:
                pt = list(ld.get("point", (0, 0, 0)))
            force = np.array(ld["force"], float) if "force" in ld else np.array([0.0, 0.0, -9.80665 * float(ld["gravity_kg"])])
        pts.append((ld["part"], np.array(pt + [1.0], float)))
        F.append(force)

    def world(n, p):
        return (_part_world(a, mech, group_of, W0, n) @ p)[:3]
    P0 = [world(n, p) for n, p in pts]
    out = {}
    for name, j in mech.joints.items():
        if j.kind == "fixed" or j.mimic is not None:
            continue
        cur = (q or {}).get(name, mech.values(q)[name])
        step = eps * (180.0 / math.pi) if j.kind in ("revolute", "continuous") else eps * 1000.0     # deg for an angle, mm for a slide
        dq = math.radians(step) if j.kind in ("revolute", "continuous") else step
        work, okk = [], True
        for sgn in (1.0, -1.0):         # central difference
            a.x = list(base_x)
            _set_targets(a, drivers, mech, {**(q or {}), name: cur + sgn * step})
            if Sketch.solve(a, quick=True)["status"] == "no_solution":
                okk = False
                break
            work.append(sum(float(f @ (world(n, p) - p0)) for f, (n, p), p0 in zip(F, pts, P0)))       # N*mm
        _set_targets(a, drivers, mech, q or {})
        # the joint must supply the opposite of the loads' virtual work per unit motion: tau = -dW/dq
        out[name] = (-(work[0] - work[1]) / (2 * dq) / (1000.0 if j.kind in ("revolute", "continuous") else 1.0)) if okk else None
    a.x = list(base_x)
    return out


def torque_sweep(mech, joint, values, loads, q0=None):
    """driver_loads at each value of one joint (others at q0): [{value, loads}], so the peak holding torque over a range is a number"""
    rows = []
    for v in values:
        rows.append({"value": float(v), "loads": driver_loads(mech, {**(q0 or {}), joint: float(v)}, loads)})
    return rows


def verify_against_mech(mech, qs):
    """Cross-check two independent kinematic implementations. For each joint-value set in `qs` (dicts of driven joints, degrees or mm):
    pose the Mech directly, then drive the mate model to the same values (in small continuation steps) and solve; report the worst
    part position and orientation error over every part. A large error means a joint's origin or axis in the Mech is not what its
    mates say, or the solver left the branch."""
    a, drivers, group_of = from_mech(mech)
    W0 = mech.pose()
    rows = []
    for q in qs:
        want = mech.pose(q)
        rep = _drive(a, drivers, mech, q)
        row = {"q": q, "status": rep["status"], "residual": rep["residual"]}
        if rep["status"] != "no_solution":
            perr = rerr = 0.0
            for n in mech.parts:
                G = _part_world(a, mech, group_of, W0, n)
                perr = max(perr, float(np.linalg.norm(G[:3, 3] - want[n][:3, 3])))
                c = (np.trace(G[:3, :3].T @ want[n][:3, :3]) - 1) / 2
                rerr = max(rerr, float(np.degrees(np.arccos(max(-1.0, min(1.0, c))))))
            row.update(max_position_error_mm=round(perr, 6), max_orientation_error_deg=round(rerr, 6))
        rows.append(row)
    return {"rows": rows, "bodies": len(a.bodies), "parts": len(mech.parts),
            "worst_position_mm": max((r.get("max_position_error_mm", 1e9) for r in rows), default=0.0),
            "worst_orientation_deg": max((r.get("max_orientation_error_deg", 1e9) for r in rows), default=0.0)}


def mobility_of_mech(mech):
    """measured mobility of the mate model with every driver released: must equal the number of non-fixed joints (each is one dof);
    more means a joint did not constrain what it claims, less means two joints fight (over-constrained)."""
    a, drivers, _ = from_mech(mech)
    for d, _k in drivers.values():
        a.cons = [c for c in a.cons if c[0] != d]
    rep = a.solve(apply=False)
    n = sum(1 for j in mech.joints.values() if j.kind != "fixed")
    return {"measured": rep.get("mobility"), "expected": n, "ok": rep.get("mobility") == n, "status": rep["status"], "free": rep.get("free")}


def limit_sweep(mech, n=37):
    """sweep every limited, non-mimic joint through its range (others at home), solve the mates, and report per joint: reachable poses,
    the largest pose disagreement with Mech.pose, and the range reached. Continuous joints sweep 0 to 360 degrees."""
    out = {}
    for name, j in mech.joints.items():
        if j.kind == "fixed" or j.mimic is not None:
            continue
        lo, hi = (0.0, 360.0) if j.limits is None else j.limits
        vals = np.linspace(lo, hi, n)
        v = verify_against_mech(mech, [{name: float(x)} for x in vals])
        out[name] = {"kind": j.kind, "range": [lo, hi], "poses": n, "reachable": sum(1 for r in v["rows"] if r["status"] != "no_solution"),
                     "worst_position_mm": v["worst_position_mm"], "worst_orientation_deg": v["worst_orientation_deg"]}
    return out
