"""phlasma cad mech: the assembly layer. Parts joined by named joints, an exact interference check, every joint swept
through its range, and the function and manufacturing checks a design must pass before it is called ready.

    m = Mech("stinger")
    m.add("plate", step="plate.step", material="aluminium", process="plate_cut")
    m.add("crank", step="crank.step", material="aluminium", process="plate_cut")
    m.revolute("motor", "plate", "crank", origin=T(0, 63.5, 14), axis=(0, 0, 1))        # continuous: no limits
    m.revolute("wheel", "plate", "wheel", origin=T(0, 0, 14), mimic=geneva(6, 63.5, 31.75, crank="motor"))
    m.allow("crank", "motor_shaft", why="shaft in bore, measured by fit()")
    m.fit("motor_shaft", "crank", lo=0.02, hi=0.25)
    report = m.check(out="run/")            # report["ready"] is True only when every check passes

Frames: every part is modelled in its own frame (a STEP file as it came, a build123d shape, or a mesh). A joint places
the child's frame in the parent's: T_child = T_parent @ origin @ Rot(axis, q). The part with no parent joint is the ground.
Units: mm and degrees. Joint values are degrees (revolute) or mm (prismatic).

Checks (all exact or sampled from the meshes, nothing is typed in):
  mobility        every part reaches the ground through joints; degrees of freedom per joint
  interference    manifold boolean volume of every overlapping pair, at the home pose and over every sweep; pairs the
                  designer declared with allow() may touch or overlap up to a stated volume
  clearance       smallest gap of every moving pair over the sweep (>= min_clear_mm unless allowed)
                  between two sampled poses each pair is halved until its gaps are larger than the distance it can have moved, so a
                  thin blade cannot jump over a pin from one pose to the next
  solids          every part's mesh is one closed, outward-facing surface (an open one has no inside, so it can clash unseen)
  limits          every joint's range is reached in the sweep without a clash; home and every follower stay inside their own limits
  function        assertions about the motion itself (geneva_indexing, stroke, ratio) with the numbers they measured
  fits            shaft in bore: smallest and largest radial gap over the circumference
  walls           plate-cut and milled parts: thinnest web between holes and edges (2D, at mid thickness) and the
                  thinnest 3D wall (ray sampled) against the process floor
  purchasable     every bought part has a maker part number, a vendor and a price; "verified" says a person checked it
"""
import json
import math
import os
import time
from itertools import combinations

import numpy as np

# ---------------------------------------------------------------- transforms


def T(x=0.0, y=0.0, z=0.0, rx=0.0, ry=0.0, rz=0.0):
    """4x4 from a position (mm) and XYZ Euler angles (deg), applied X then Y then Z about fixed axes."""
    cx, sx = math.cos(math.radians(rx)), math.sin(math.radians(rx))
    cy, sy = math.cos(math.radians(ry)), math.sin(math.radians(ry))
    cz, sz = math.cos(math.radians(rz)), math.sin(math.radians(rz))
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    M = np.eye(4)
    M[:3, :3] = Rz @ Ry @ Rx
    M[:3, 3] = (x, y, z)
    return M


def axis_rot(axis, deg):
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    t = math.radians(deg)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    M = np.eye(4)
    M[:3, :3] = np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * (K @ K)
    return M


def translate_along(axis, d):
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    M = np.eye(4)
    M[:3, 3] = a * d
    return M


# ---------------------------------------------------------------- couplings (a joint that follows another)


class Mimic:
    """value(child joint) = f(value(driver joint)). fn(q_driver) -> q_child."""

    def __init__(self, of, fn, name="mimic", **info):
        self.of, self.fn, self.name, self.info = of, fn, name, info

    def __call__(self, q):
        return self.fn(q)


def gear(of, ratio, offset=0.0):
    """q_child = offset + ratio * q_driver. ratio is negative for an external gear pair (it turns the other way)."""
    return Mimic(of, lambda q: offset + ratio * q, "gear", ratio=ratio, offset=offset)


def geneva(n, C, a, crank, engage_deg=180.0, sign=-1.0, rest_deg=0.0):
    """Geneva wheel (n slots, centre distance C, crank radius a) driven by joint `crank`.

    The pin is on the line between the two axes, nearest the wheel, when the crank joint reads `engage_deg`.
    While the pin is in a slot the wheel turns 360/n; for the rest of the crank turn it is still.
    sign -1 = the wheel turns the opposite way to the crank (the external Geneva). rest_deg = the wheel's angle
    when the crank sits at engage_deg - 180 (pin far from the wheel).
    Needs a/C = sin(180/n); this is checked, because any other ratio makes the pin jam or leave the slot.
    """
    half = 90.0 - 180.0 / n                         # crank angle either side of centre while the pin is in the slot
    ratio = a / C

    def f(q):
        th = ((q - engage_deg + 180.0) % 360.0) - 180.0      # -180..180, 0 = pin at the wheel
        k = math.floor((q - engage_deg + 180.0) / 360.0)     # whole crank turns so far
        step = 360.0 / n
        if abs(th) <= half:
            t = math.radians(th)
            phi = math.degrees(math.atan2(ratio * math.sin(t), 1.0 - ratio * math.cos(t)))   # -180/n .. +180/n
            ind = k * step + step / 2 + phi
        else:
            ind = k * step + (step if th > 0 else 0.0)
        return rest_deg + sign * ind

    ok = abs(ratio - math.sin(math.radians(180.0 / n))) < 1e-3
    return Mimic(crank, f, "geneva", n=n, C=C, a=a, ratio_ok=bool(ok), engage_deg=engage_deg, sign=sign,
                 in_slot_deg=2 * half)


# ---------------------------------------------------------------- parts and joints


class MPart:
    def __init__(self, name, mesh, shape=None, material="aluminium", role="part", process=None, bom=None, **meta):
        self.name, self.mesh, self.shape = name, mesh, shape
        self.material, self.role, self.process, self.bom, self.meta = material, role, process, bom or {}, meta
        self._man = None
        self._problem = False                # not looked yet
        self.lo, self.hi = mesh.bounds[0].copy(), mesh.bounds[1].copy()

    def problem(self):
        """why this part's mesh is not a solid whose clashes can be measured, or None"""
        if self._problem is False:
            from .checks import solid_problem
            self._problem = solid_problem(self.mesh)
        return self._problem

    def manifold(self):
        if self._man is None:
            import manifold3d as mf
            self._man = mf.Manifold(mf.Mesh(vert_properties=np.asarray(self.mesh.vertices, np.float32),
                                            tri_verts=np.asarray(self.mesh.faces, np.uint32)))
        return self._man


KINDS = ("fixed", "revolute", "continuous", "prismatic")


class Joint:
    def __init__(self, name, kind, parent, child, origin, axis, limits, home, mimic):
        self.name, self.kind, self.parent, self.child = name, kind, parent, child
        self.origin, self.axis, self.limits, self.home, self.mimic = origin, np.asarray(axis, float), limits, home, mimic

    def motion(self, q):
        if self.kind == "fixed":
            return np.eye(4)
        if self.kind in ("revolute", "continuous"):
            return axis_rot(self.axis, q)
        return translate_along(self.axis, q)


def _tess(shape, tol=0.02, ang=0.1):  # tol/ang per part: thin or huge skins can ask for coarser meshes via add(..., tol=, ang=)
    import trimesh
    V, F = shape.tessellate(tol, ang)
    V = np.array([(v.X, v.Y, v.Z) for v in V], float)
    m = trimesh.Trimesh(V, np.array(F, int), process=True)
    m.merge_vertices()
    return m


class _Boxes:
    """the two things trimesh's ray test asks of an r-tree, answered by comparing every box: for a few hundred triangles that is quicker than building a tree"""

    def __init__(self, tri):
        self.lo, self.hi = tri.min(1), tri.max(1)
        self.bounds = np.r_[self.lo.min(0), self.hi.max(0)]

    def intersection(self, b):
        return np.flatnonzero(((self.lo <= b[3:]) & (self.hi >= b[:3])).all(1)).tolist()


def _ray_hits(mesh, origins, directions):
    """(points hit, ray index of each) of every ray through a mesh"""
    if len(mesh.faces) > 4000:
        loc, k, _ = mesh.ray.intersects_location(origins, directions, multiple_hits=True)
        return loc, k
    from trimesh.ray.ray_triangle import ray_triangle_id
    tri, normals = mesh.triangles.view(np.ndarray), mesh.face_normals
    flat = np.flatnonzero((directions == 0).all(0))          # a ring of rays in one plane meets only the triangles that cross that plane
    if len(flat):
        o = origins[:, flat]
        near = ((tri.min(1)[:, flat] <= o.max(0) + 1e-5) & (tri.max(1)[:, flat] >= o.min(0) - 1e-5)).all(1)
        tri, normals = tri[near], normals[near]
        if not len(tri):
            return np.zeros((0, 3)), np.zeros(0, int)
    _, k, loc = ray_triangle_id(tri, origins, directions, triangles_normal=normals, tree=_Boxes(tri), multiple_hits=True)
    return loc, k


def _ring_gaps(ma, mb, c, ax, z, steps, nearest=False):
    """(radial gap between shaft skin and bore wall on each of `steps` rays from the axis at height z that meets both, largest shaft radius there)"""
    oth = [i for i in range(3) if i != ax]
    gaps, rmax = [], 0.0
    o = np.array(c, float); o[ax] = z
    D = np.zeros((steps, 3))
    t = 2 * math.pi * np.arange(steps) / steps
    D[:, oth[0]], D[:, oth[1]] = np.cos(t), np.sin(t)
    O = np.tile(o, (steps, 1))          # every ray of the ring in one call: the same rays one at a time cost most of a parameter search
    (ls, ks), (lb, kb) = _ray_hits(ma, O, D), _ray_hits(mb, O, D)
    ds = np.linalg.norm(ls - o, axis=1) if len(ls) else np.zeros(0)
    db = np.linalg.norm(lb - o, axis=1) if len(lb) else np.zeros(0)
    for k in range(steps):
        sk, rb_all = ds[ks == k], db[kb == k]
        if not len(sk) or not len(rb_all):
            continue
        rs = max(sk)
        rmax = max(rmax, float(rs))
        rb = rb_all if nearest else rb_all[rb_all >= rs - 0.5]      # nearest: the bore wall is the first surface from the axis (an interference fit has it inside the shaft's skin)
        buried = [r for r in rb_all if r < rs - 0.5 and int((sk > r).sum()) % 2 == 1]       # a bore wall deep inside the shaft's own metal is the bore too, far too small
        if buried:
            rb = np.array([min(buried)])
        if len(rb):
            gaps.append(float(rb.min() - rs))
    return gaps, rmax


def _along_fit(ma, mb, c, ax, z0, z1, rs, f, steps=72):
    """(mm of the overlap z0..z1 where the gap is within hi, mm where the bore goes round the shaft at all, smallest gap, its height).
    The heights are those where a corner of either part near the shaft lies, each stretch looked at close to both its ends; past 24 stretches (a curved
    or tilted wall) 48 even slices instead, so a feature shorter than 1/48 of the overlap can then be missed."""
    oth = [i for i in range(3) if i != ax]
    V = np.vstack([ma.vertices, mb.vertices])
    near = (np.linalg.norm(V[:, oth] - np.asarray(c)[oth], axis=1) < 3 * rs) & (V[:, ax] > z0) & (V[:, ax] < z1)
    L = z1 - z0
    z = np.unique(np.r_[z0, V[near, ax], z1])
    z = z[np.r_[True, np.diff(z) > 1e-3 * L]]
    if len(z) > 25:
        z = np.linspace(z0, z1, 49)
    held = bore = 0.0
    low, zlow = math.inf, z0
    for a, b in zip(z, z[1:]):
        ends = []
        for h in (a + 0.02 * (b - a), b - 0.02 * (b - a)):
            g, _ = _ring_gaps(ma, mb, c, ax, h, steps, f.get("nearest"))
            ends.append(max(g) if len(g) >= steps / 2 else None)            # fewer: an open stretch (between two lugs), no bore there
            if g and min(g) < low:
                low, zlow = min(g), float(h)
        if None in ends:
            continue
        bore += b - a
        (p, q), hi = sorted(ends), f["hi"] + 0.01
        held += (b - a) * (1.0 if q <= hi else 0.0 if p > hi else (hi - p) / (q - p))
    return float(held), float(bore), low, zlow


class Mech:
    def __init__(self, name):
        self.name = name
        self.parts, self.joints = {}, {}
        self.allowed, self.fits, self.functions = {}, [], []
        self.min_clear_mm = 0.15
        self.tol_mm3 = 0.5
        self.process = {   # floors a manufacturer would accept; plate_cut = laser / waterjet / mill from sheet
            "plate_cut": {"web_floor_mm": 1.5, "web_frac_of_thickness": 0.5},
            "milled": {"web_floor_mm": 1.0},
            "turned": {"web_floor_mm": 0.8},
            "printed": {"web_floor_mm": 0.8},
        }

    # ------------------------------------------------------------ building
    def add(self, name, shape=None, mesh=None, step=None, stl=None, tol=None, ang=None, **kw):
        import trimesh
        if name in self.parts:
            raise ValueError(f"part {name} exists")
        if step:
            from build123d import import_step
            shape = import_step(step)
        if shape is not None and mesh is None:
            mesh = _tess(shape, tol or 0.02, ang or 0.1)
        elif stl:
            mesh = trimesh.load(stl, force="mesh")
        if mesh is None:
            raise ValueError(f"part {name} has no geometry")
        self.parts[name] = MPart(name, mesh, shape, **kw)
        return self.parts[name]

    def joint(self, name, kind, parent, child, origin=None, axis=(0, 0, 1), limits=None, home=0.0, mimic=None):
        if parent not in self.parts or child not in self.parts:
            raise ValueError(f"joint {name}: unknown part")
        if kind not in KINDS:
            raise ValueError(f"joint {name}: kind {kind!r} is none of {', '.join(KINDS)}")
        if kind != "fixed" and not (np.isfinite(np.asarray(axis, float)).all() and np.linalg.norm(axis) > 1e-9):
            raise ValueError(f"joint {name}: axis {tuple(axis)} has no direction")
        if any(j.child == child for j in self.joints.values()):
            raise ValueError(f"part {child} already has a parent joint (the assembly is a tree)")
        self.joints[name] = Joint(name, kind, parent, child, np.eye(4) if origin is None else np.asarray(origin, float),
                                  axis, limits, home, mimic)
        return self.joints[name]

    def fixed(self, name, parent, child, origin=None):
        return self.joint(name, "fixed", parent, child, origin)

    def revolute(self, name, parent, child, origin=None, axis=(0, 0, 1), limits=None, home=0.0, mimic=None):
        return self.joint(name, "revolute" if limits else "continuous", parent, child, origin, axis, limits, home, mimic)

    def prismatic(self, name, parent, child, origin=None, axis=(0, 0, 1), limits=(0.0, 1.0), home=0.0, mimic=None):
        return self.joint(name, "prismatic", parent, child, origin, axis, limits, home, mimic)

    def allow(self, a, b, max_mm3=0.0, why="", min_clear=0.0):
        """declare a pair that is meant to touch (or, for a press fit, overlap up to max_mm3)."""
        self.allowed[frozenset((a, b))] = {"max_mm3": max_mm3, "why": why, "min_clear": min_clear}

    def fit(self, shaft, bore, lo, hi, why=""):
        """shaft in bore: radial gap over the circumference must lie in [lo, hi] mm (lo < 0 is an interference fit)."""
        self.fits.append({"shaft": shaft, "bore": bore, "lo": lo, "hi": hi, "why": why})

    def mate(self, a, b, max_gap=0.05, why=""):
        """a and b must be physically joined (touching) at home. A joint in the model is a claim; this checks it."""
        self.__dict__.setdefault("mates", []).append((a, b, float(max_gap), why))

    def check_mates(self):
        import trimesh
        # 100 points at a time: all 4000 at once held every triangle near any of them, over 6 GB for two parts far apart
        near = lambda m, P: min(float(trimesh.proximity.closest_point(m, P[i:i + 100])[1].min()) for i in range(0, len(P), 100))  # noqa: E731
        W = self.pose()
        out, ok = {}, True
        for a, b, gap, why in getattr(self, "mates", []):
            A, B = self._world_mesh(a, W), self._world_mesh(b, W)
            d = min(near(B, A.sample(4000)), near(A, B.sample(4000)))
            good = d <= gap
            out[f"{a}/{b}"] = {"pass": good, "gap_mm": round(d, 3), "max_gap_mm": gap, "why": why}
            ok &= good
        return {"pass": bool(ok), "mates": out}

    def expect(self, name, fn):
        """function check: fn(mech) -> (ok, metrics dict)."""
        self.functions.append((name, fn))

    # ------------------------------------------------------------ kinematics
    def root(self):
        kids = {j.child for j in self.joints.values()}
        roots = [p for p in self.parts if p not in kids]
        return roots

    def drivers(self):
        return [j for j in self.joints.values() if j.kind != "fixed" and j.mimic is None]

    def values(self, q=None):
        """full joint values: the driven ones from q (default home), followers from their mimic."""
        q = dict(q or {})
        v = {}
        for j in self.joints.values():
            if j.mimic is None:
                v[j.name] = q.get(j.name, j.home)
        for _ in range(len(self.joints)):
            for j in self.joints.values():
                if j.mimic is not None and j.mimic.of in v and j.name not in v:
                    v[j.name] = j.mimic(v[j.mimic.of])
        lost = [j.name for j in self.joints.values() if j.name not in v]
        if lost:
            raise ValueError("no value for " + ", ".join(f"joint {n} (follows '{self.joints[n].mimic.of}')" for n in lost) + ": the joint it follows does not exist, or they follow each other in a circle")
        return v

    def past_stops(self, q=None):
        """what is wrong with a stated pose: a joint that does not exist, or a value outside that joint's limits"""
        bad = [f"no joint is called {n!r}" for n in (q or {}) if n not in self.joints]
        for n, v in ({} if bad else self.values(q)).items():
            lim = self.joints[n].limits
            if lim is not None and not lim[0] - 1e-6 <= v <= lim[1] + 1e-6:
                bad.append(f"joint {n} at {v:g} is outside its stops, {lim[0]:g} to {lim[1]:g}")
        return bad

    def pose(self, q=None):
        """{part: 4x4 world} for joint values q."""
        v = self.values(q)
        roots = self.root()
        W = {r: np.eye(4) for r in roots}
        todo = list(self.joints.values())
        for _ in range(len(todo) + 1):
            for j in todo:
                if j.parent in W and j.child not in W:
                    W[j.child] = W[j.parent] @ j.origin @ j.motion(v[j.name])
        return W

    def groups(self):
        """rigid groups: parts that never move relative to each other (fixed joints), so their pairs are checked once."""
        par = {p: p for p in self.parts}

        def f(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x
        for j in self.joints.values():
            if j.kind == "fixed":
                par[f(j.child)] = f(j.parent)
        return {p: f(p) for p in self.parts}

    # ------------------------------------------------------------ geometry at a pose
    def _bounds(self, W):
        B = {}
        for n, p in self.parts.items():
            c = np.array([[x, y, z, 1] for x in (p.lo[0], p.hi[0]) for y in (p.lo[1], p.hi[1]) for z in (p.lo[2], p.hi[2])])
            w = (W[n] @ c.T).T[:, :3]
            B[n] = (w.min(0), w.max(0))
        return B

    def _pairs(self, W, margin, only=None):
        B = self._bounds(W)
        names = [n for n in self.parts if self.parts[n].problem() is None]        # the others fail check_solids
        out = []
        for a, b in combinations(names, 2):
            if only is not None and (a, b) not in only and (b, a) not in only:
                continue
            (la, ha), (lb, hb) = B[a], B[b]
            if np.all(la - margin <= hb) and np.all(lb - margin <= ha):
                out.append((a, b))
        return out

    def _meas(self, a, b, W, search):
        """(overlap volume mm3, smallest gap mm) of two parts at the pose W. gap is 0 when they overlap; search None: the overlap alone, gap None (the gap takes
        most of the time on a plate full of holes)."""
        import manifold3d as mf
        # overlap volume and gap depend only on how b sits relative to a, so a sweep that comes back to a pose it has
        # already measured (every run starts at home, mirrored legs repeat) reuses the answer: over half of all pair
        # measurements in the WAYFARER judge, and the sweep was three quarters of the TERN judge's time
        cache = self.__dict__.setdefault("_meas_cache", {})
        key = (a, b, search, np.round(np.linalg.inv(W[a]) @ W[b], 9).tobytes())
        if key in cache:
            return cache[key]
        ma = self.parts[a].manifold().transform(W[a][:3, :4])
        mb = self.parts[b].manifold().transform(W[b][:3, :4])
        vol = float((ma ^ mb).volume())
        gap = None if search is None else 0.0 if vol > 0 else float(ma.min_gap(mb, search))
        cache[key] = (vol, gap)
        return vol, gap

    def interference(self, q=None, pairs=None, search=5.0, moving_only=False, gaps=True):
        """[(a, b, volume, gap)] for every pair that overlaps or comes within `search` mm at joint values q.
        moving_only skips pairs inside one rigid group (they cannot change). gaps=False: overlaps only, gap None."""
        W = self.pose(q)
        grp = self.groups() if moving_only else None
        out = []
        for a, b in self._pairs(W, search, pairs):
            if moving_only and grp[a] == grp[b]:
                continue
            vol, gap = self._meas(a, b, W, search if gaps else None)
            out.append((a, b, vol, gap))
        return out

    # ------------------------------------------------------------ sweep
    def sweep_values(self, n=72):
        """default sweep: each driven joint alone over its range (continuous joints over 360), others at home;
        plus the all-together run of every continuous joint (the machine's real cycle)."""
        runs = []
        for j in self.drivers():
            lo, hi = (0.0, 360.0) if j.limits is None else j.limits
            m = n if j.limits is None else max(2, n // 2)
            vals = np.linspace(lo, hi, m, endpoint=j.limits is not None)
            runs.append((j.name, [{j.name: float(x)} for x in vals]))
        cont = [j for j in self.drivers() if j.limits is None]
        if len(cont) > 1:
            runs.append(("cycle", [{j.name: float(360.0 * i / n * (k + 1)) for k, j in enumerate(cont)} for i in range(n)]))
        return runs

    def _tol(self, a, b):
        """overlap that counts as contact: tol_mm3, but never more than 1 % of the smaller part, so a tiny part cannot hide in it"""
        return min(self.tol_mm3, 0.01 * min(abs(float(self.parts[a].mesh.volume)), abs(float(self.parts[b].mesh.volume))))

    def _lever(self, W):
        """how far a part can move relative to another: for each pair {joint: mm of travel per unit of joint value} over the joints between
        them. A turning joint moves the point where two parts come close by its distance from the axis, which both parts reach, so the
        nearer part's reach bounds it."""
        up = {j.child: j for j in self.joints.values()}
        def chain(p):
            out = []
            while p in up:
                out.append(up[p])
                p = up[p].parent
            return out
        ch = {p: chain(p) for p in self.parts}
        corners = {n: np.array([[x, y, z, 1] for x in (p.lo[0], p.hi[0]) for y in (p.lo[1], p.hi[1]) for z in (p.lo[2], p.hi[2])]) for n, p in self.parts.items()}

        def reach(n, j):
            F = W[j.parent] @ j.origin
            o, ax = F[:3, 3], F[:3, :3] @ (j.axis / np.linalg.norm(j.axis))
            q = (W[n] @ corners[n].T).T[:, :3] - o
            return float(np.linalg.norm(q - np.outer(q @ ax, ax), axis=1).max())

        def lever(a, b):
            between = [j for j in ch[a] if j not in ch[b]] + [j for j in ch[b] if j not in ch[a]]
            return {j.name: 1.0 if j.kind == "prismatic" else math.radians(1.0) * (min(reach(a, j), reach(b, j)) + self.min_clear_mm)
                    for j in between if j.kind != "fixed"}
        return lever

    def _refine(self, rname, qs, record, res, budget=2000, total=40000, far=10.0):
        """look between consecutive poses of a run. A pair is safe over a step when the gaps at its two ends add up to more than the travel
        between them (each moving point would need more than that to touch and come back out); otherwise the step is halved, down to a
        travel of 0.05 mm. Returns the pairs whose budget ran out. Gaps are searched up to `far` only (a wide search is slow on fine meshes)
        and count as `far` beyond it: a safe lower bound, which costs more halving, not certainty."""
        grp = self.groups()
        names = [n for n in self.parts if self.parts[n].problem() is None]
        pairs = [(a, b) for a, b in combinations(names, 2) if grp[a] != grp[b] and frozenset((a, b)) not in self.allowed]
        V = [self.values(q) for q in qs]
        Ws = [self.pose(q) for q in qs]
        Bs = [self._bounds(W) for W in Ws]
        levers = [self._lever(W) for W in Ws]
        open_, used_all = [], 0

        def box_gap(B, a, b):
            return float(np.linalg.norm(np.maximum(0, np.maximum(B[a][0] - B[b][1], B[b][0] - B[a][1]))))
        for a, b in pairs:
            used = 0
            seen = res.get(tuple(sorted((a, b))))
            if seen and (seen["max_vol"] > self._tol(a, b) or seen["min_gap"] < self.min_clear_mm):
                continue                        # already fails at a sampled pose
            near = [box_gap(B, a, b) for B in Bs]
            lev = [L(a, b) for L in levers]
            gaps = {}

            def gap(i, need):
                """gap at the sampled pose i, or a lower bound of it that is at least `need`"""
                if near[i] >= need:
                    return near[i]
                need = min(need, far)
                if i in gaps and (gaps[i][0] < gaps[i][1] or gaps[i][1] >= need):       # exact, or a bound good enough
                    return max(near[i], gaps[i][0])
                vol, g = self._meas(a, b, Ws[i], need)
                gaps[i] = (g, need)
                if g < need:                        # min_gap answers `need` when nothing is that near: a bound, not a gap
                    record(rname, (a, b), vol, g, qs[i])
                return max(near[i], g)
            for i in range(len(qs) - 1):
                travel = sum(abs(V[i + 1][j] - V[i][j]) * max(k, lev[i + 1][j]) for j, k in lev[i].items())
                if travel <= 0.05 or near[i] + near[i + 1] > travel:
                    continue
                keys = set(qs[i]) | set(qs[i + 1])
                q0, q1 = ({k: q.get(k, self.joints[k].home) for k in keys} for q in (qs[i], qs[i + 1]))
                todo = [(0.0, 1.0, gap(i, travel), gap(i + 1, travel))]
                while todo and used < budget and used_all + used < total:
                    s, e, gs, ge = todo.pop()
                    d = travel * (e - s)
                    if d <= 0.05 or gs + ge > d:
                        continue
                    m = (s + e) / 2
                    q = {k: q0[k] + m * (q1[k] - q0[k]) for k in keys}
                    W = self.pose(q)
                    used += 1
                    g = box_gap(self._bounds(W), a, b)
                    if g < d:
                        box, want = g, min(d, far)
                        vol, g = self._meas(a, b, W, want)
                        if g < want:
                            record(rname, (a, b), vol, g, q)
                        if vol > self._tol(a, b) or g <= 0:
                            todo = []
                            break
                        g = max(g, box)
                    todo += [(s, m, gs, g), (m, e, g, ge)]
                if todo:
                    open_.append(f"{a}/{b}")
                    break
                hit = res.get(tuple(sorted((a, b))))
                if hit and hit["max_vol"] > self._tol(a, b):
                    break
            used_all += used
        return open_

    def sweep(self, runs=None, n=72, log=lambda *a, **k: None, only=None):
        """walk the runs, measure every pair that can move relative to each other. Returns per-pair worst numbers.
        The default runs are also refined between their poses (_refine). Runs given by the caller are not: two of their poses in a row
        need not be one movement. only: names of the joints to move (default: every driven one)."""
        given = runs is not None
        runs = runs or [r for r in self.sweep_values(n) if only is None or r[0] in only]
        grp = self.groups()
        res = {}      # pair -> {"max_vol", "min_gap", "at"}
        n_eval, unresolved = 0, []

        def record(rname, pair, vol, gap, q):
            r = res.setdefault(tuple(sorted(pair)), {"max_vol": 0.0, "min_gap": 1e9, "at_vol": None, "at_gap": None})
            if vol > r["max_vol"]:
                r["max_vol"], r["at_vol"] = vol, {"run": rname, **{k_: round(v_, 3) for k_, v_ in self.values(q).items()}}
            if gap < r["min_gap"]:
                r["min_gap"], r["at_gap"] = gap, {"run": rname, **{k_: round(v_, 3) for k_, v_ in self.values(q).items()}}
        for rname, qs in runs:
            for q in qs:
                for a, b, vol, gap in self.interference(q, search=self.min_clear_mm * 4 + 2, moving_only=True):
                    record(rname, (a, b), vol, gap, q)
                n_eval += 1
            if not given:
                lim = self.joints[rname].limits if rname in self.joints else None
                close = [] if lim is not None or len(qs) < 2 else [{k: 2 * v - qs[-2][k] for k, v in qs[-1].items()}]      # a full turn: also the step back to the start
                unresolved += [f"{p} in {rname}" for p in self._refine(rname, qs + close, record, res)]
            log("sweep", run=rname, poses=len(qs))
        out = {"pairs": res, "poses": n_eval}
        if given:
            out["not_checked"] = "the poses are the caller's own: nothing was looked at between them"
        elif unresolved:
            out["not_checked"] = f"between sampled poses, still undecided when the step limit was reached: {unresolved[:12]}"
        return out

    def _combined(self):
        """limited joints are swept one at a time. Try each pair of them at its four end stops and say what was and was not looked at."""
        ds = self.drivers()
        if len(ds) < 2 or all(j.limits is None for j in ds):
            return None
        lim = [j for j in ds if j.limits is not None]
        hits = []
        for x, y in list(combinations(lim, 2))[:45]:
            for qx in x.limits:
                for qy in y.limits:
                    q = {x.name: float(qx), y.name: float(qy)}
                    for a, b, vol, _ in self.interference(q, search=0.01, moving_only=True):
                        al = self.allowed.get(frozenset((a, b)))
                        if vol > max(al["max_mm3"] if al else 0.0, self._tol(a, b)):
                            hits.append({"pair": [a, b], "volume_mm3": round(vol, 3), "at": q})
        why = "joints were moved one at a time; two limited joints together were tried only at their end stops"
        if hits:
            h = hits[0]
            why += f", where {len(hits)} clash(es) came up, e.g. {h['pair'][0]} / {h['pair'][1]} at {h['at']}: the control must keep these apart"
        return {"check": "combinations", "why": why, "clashes": hits[:12]}

    # ------------------------------------------------------------ checks
    def check_mobility(self):
        roots = self.root()
        W = self.pose()
        unreached = [p for p in self.parts if p not in W]
        dof = {j.name: ("mimics " + j.mimic.of + " (" + j.mimic.name + ")" if j.mimic else (1 if j.kind != "fixed" else 0))
               for j in self.joints.values()}
        nfree = sum(1 for j in self.joints.values() if j.kind != "fixed" and j.mimic is None)
        bad_geneva = [j.name for j in self.joints.values() if j.mimic and j.mimic.name == "geneva" and not j.mimic.info["ratio_ok"]]
        # a part cannot be mirrored or resized by putting it in an assembly
        warped = [j.name for j in self.joints.values() if not (np.isfinite(j.origin).all() and np.allclose(j.origin[:3, :3].T @ j.origin[:3, :3], np.eye(3), atol=1e-4)
                                                               and np.linalg.det(j.origin[:3, :3]) > 0)]
        return {"pass": len(roots) == 1 and not unreached and not bad_geneva and not warped, "roots": roots, "unreached": unreached,
                **({"origin_not_rigid": warped} if warped else {}),
                "joints": dof, "free_dof": nfree, "geneva_ratio_wrong": bad_geneva}

    def check_motion(self, sw=None, log=lambda *a, **k: None):
        sw = sw or self.sweep(log=log)
        grp = self.groups()
        clashes, tight, rows = [], [], []
        # static pairs, checked once at home
        for a, b, vol, gap in self.interference(search=self.min_clear_mm * 4 + 2):
            if grp[a] != grp[b]:
                continue
            al = self.allowed.get(frozenset((a, b)))
            if vol > (al["max_mm3"] if al else self._tol(a, b)):
                clashes.append({"pair": [a, b], "volume_mm3": round(vol, 3), "when": "home (rigid pair)"})
        for k, r in sorted(sw["pairs"].items()):
            al = self.allowed.get(frozenset(k))
            mx = al["max_mm3"] if al else self._tol(*k)
            mc = al["min_clear"] if al else self.min_clear_mm
            rows.append({"pair": list(k), "max_overlap_mm3": round(r["max_vol"], 3), "min_gap_mm": round(r["min_gap"], 3) if r["min_gap"] < 1e8 else None})
            if r["max_vol"] > max(mx, 0.0):
                clashes.append({"pair": list(k), "volume_mm3": round(r["max_vol"], 3), "when": r["at_vol"]})
            elif r["min_gap"] < mc and not (al and al["min_clear"] == 0.0):
                tight.append({"pair": list(k), "gap_mm": round(r["min_gap"], 3), "need_mm": mc, "when": r["at_gap"]})
        return {"pass": not clashes and not tight, "poses": sw["poses"], "clashes": clashes, "too_tight": tight,
                **({"not_checked": sw["not_checked"]} if sw.get("not_checked") else {}),
                "pairs_that_move": len(rows), "closest": sorted(rows, key=lambda r: (r["min_gap_mm"] is None, r["min_gap_mm"] or 0))[:12]}

    def check_limits(self, sw):
        """a joint's range counts only if every pose in it is free of clashes: report the free sub-range of each driver. Home must lie in
        the range, and a follower must stay inside its own limits while its driver goes through its range."""
        out, ok = {}, True
        bad, far = [], {}
        home = self.values()
        for j in self.joints.values():
            if j.kind == "fixed" or j.limits is None:
                continue
            lo, hi = j.limits
            if not lo <= hi:
                bad.append(f"{j.name}: limits {lo} to {hi} are reversed")
            elif not lo - 1e-6 <= home[j.name] <= hi + 1e-6:
                bad.append(f"{j.name}: stands at {home[j.name]:g} at home, outside {lo:g} to {hi:g}")
        for j in self.drivers():
            lo, hi = (0.0, 360.0) if j.limits is None else j.limits
            vals = np.linspace(lo, hi, 181)
            free = []
            for x in vals:
                q = {j.name: float(x)}
                for n, v in self.values(q).items():
                    f = self.joints[n]
                    if f.mimic is not None and f.limits is not None and not f.limits[0] - 1e-6 <= v <= f.limits[1] + 1e-6:
                        if abs(v) > abs(far.get(n, (0.0,))[0]) or n not in far:
                            far[n] = (float(v), j.name, float(x))
                clash = False
                W = self.pose(q)
                grp = self.groups()
                for a, b, vol, _ in self.interference(q, search=-1e-9, moving_only=True, gaps=False):          # parts that only touch (a plate lying on a plate) have no overlap to measure
                    al = self.allowed.get(frozenset((a, b)))
                    if vol > (max(al["max_mm3"], self.tol_mm3) if al else self._tol(a, b)):
                        clash = True
                        break
                free.append(not clash)
            frac = float(np.mean(free))
            out[j.name] = {"range": [lo, hi], "free_fraction": round(frac, 3)}
            ok &= frac >= 0.999
        bad += [f"{n}: reaches {v:g} when {d} is at {x:g}, outside its own {self.joints[n].limits[0]:g} to {self.joints[n].limits[1]:g}" for n, (v, d, x) in far.items()]
        return {"pass": bool(ok) and not bad, "joints": out, **({"out_of_range": bad} if bad else {})}

    def check_solids(self):
        bad = {n: p.problem() for n, p in self.parts.items() if p.problem()}
        return {"pass": not bad, "bad": bad}

    def _loose_fixed(self, max_gap=0.05):
        """parts a fixed joint holds that touch no part of their own rigid group at home. The joint is a claim; only mate() tests it."""
        W, grp = self.pose(), self.groups()
        out, search = [], self.min_clear_mm * 4 + 2              # the same reach as check_motion, so its measurements are reused
        tested = {p for a, b, *_ in getattr(self, "mates", []) for p in (a, b)}
        for j in self.joints.values():
            c = j.child
            if j.kind != "fixed" or c in tested or self.parts[c].problem():
                continue
            kin = {(c, n) for n in self.parts if n != c and grp[n] == grp[c]}
            if not any(self._meas(a, b, W, search)[1] <= max_gap for a, b in self._pairs(W, max_gap, kin)):
                out.append(c)
        return out

    def _world_mesh(self, name, W):
        import trimesh
        p = self.parts[name]
        v = (W[name] @ np.c_[p.mesh.vertices, np.ones(len(p.mesh.vertices))].T).T[:, :3]
        return trimesh.Trimesh(v, p.mesh.faces, process=False)

    def check_fits(self, steps=180):
        """shaft in bore, measured: from the shaft's axis, cast a ray every 2 degrees at mid-height of the overlap; the
        radial gap is (distance to the bore wall) - (distance to the shaft skin). Axis is world Z unless fit(axis=...).
        The same is then done at every other height where either part changes: a gap under lo anywhere fails; the length over which the gap is
        within hi is reported (held_mm of bore_mm), and under 90 % of it is listed as not checked, because a counterbore or a relief is often meant
        and the model does not say. 90 % leaves room for lead-in chamfers; it is this check's own choice, not from a standard."""
        out, ok, part = {}, True, {}
        W = self.pose()
        for f in self.fits:
            ma, mb = self._world_mesh(f["shaft"], W), self._world_mesh(f["bore"], W)
            ax = f.get("axis", 2)
            oth = [i for i in range(3) if i != ax]
            z0 = max(ma.bounds[0][ax], mb.bounds[0][ax]); z1 = min(ma.bounds[1][ax], mb.bounds[1][ax])
            if z1 <= z0:
                out[f"{f['shaft']}/{f['bore']}"] = {"pass": False, "why": "do not overlap along the axis"}
                ok = False
                continue
            zm = (z0 + z1) / 2
            c = (ma.bounds[0] + ma.bounds[1]) / 2
            gaps, rs = _ring_gaps(ma, mb, c, ax, zm, steps, f.get("nearest"))
            if not gaps:
                out[f"{f['shaft']}/{f['bore']}"] = {"pass": False, "why": "no rays hit"}
                ok = False
                continue
            mn, mx = min(gaps), max(gaps)
            g = (mn >= f["lo"] - 0.01) and (mx <= f["hi"] + 0.01)
            out[f"{f['shaft']}/{f['bore']}"] = {"pass": bool(g), "min_gap_mm": round(mn, 3), "max_gap_mm": round(mx, 3),
                                                "want": [f["lo"], f["hi"]], "why": f["why"]}
            key = f"{f['shaft']}/{f['bore']}"
            held, bore, low, zlow = _along_fit(ma, mb, c, ax, z0, z1, rs, f)
            out[key].update(held_mm=round(held, 3), bore_mm=round(bore, 3))
            if low < f["lo"] - 0.01:
                g = False
                out[key].update({"pass": False, "tightest_gap_mm": round(low, 3), "tightest_at_mm": round(zlow, 3)})
            elif g and held < 0.9 * bore:
                part[key] = f"the gap is within {f['hi']} mm over {held:.2f} mm of the {bore:.2f} mm of bore round the shaft; whether the rest is meant to be wider was not judged"
            ok &= bool(g)
        return {"pass": bool(ok), "fits": out, **({"not_checked": part} if part else {}), **({} if out else {"skipped": "no fit was declared with fit(), so none was measured"})}

    def _way_out(self, a, b, W, dirs, steps=24):
        """the first of these directions in which part a can be drawn out of part b in a straight line, every other part left out of account, or None"""
        ma, mb = self.parts[a].manifold().transform(W[a][:3, :4]), self.parts[b].manifold().transform(W[b][:3, :4])
        seated = float((ma ^ mb).volume())
        ba, bb = self._world_mesh(a, W).bounds, self._world_mesh(b, W).bounds
        for d in dirs:
            # travel until the two boxes part along d's largest component
            far = min(((bb[1][k] - ba[0][k]) if d[k] > 0 else (ba[1][k] - bb[0][k])) / abs(d[k]) for k in range(3) if abs(d[k]) > 1e-9)
            if all(float((ma.translate(tuple(d * far * n / steps)) ^ mb).volume()) <= seated + self._tol(a, b) for n in range(1, steps + 1)):
                return d
        return None

    def check_assembly(self, steps=24, most=400):
        """can the parts be put together at all? Each fitted shaft is moved out of its bore part in a straight line, both ways along the fit's axis and eight ways across it; if every way is
        blocked by more than the seated overlap, two one-piece parts are locked together (a collar on each side of a closed bore) and the check fails. Every other pair whose convex hulls
        overlap (two whose hulls do not can always be parted) gets the same test along x, y, z, the diagonals between them and the joint's axis. A way out is a way in. Where none is
        found a turn or a tilt might still do it, so that pair is listed under not_checked; so is a part that sits wholly inside another when there are more parts that may be in the way.
        A part that is meant to be captive (printed in place, a split housing drawn as one) says so with add(..., captive=True)."""
        W, bad, seen = self.pose(), {}, set()
        skip = {n for n, p in self.parts.items() if p.meta.get("captive") or p.problem()}
        for f in self.fits:
            a, b = f["shaft"], f["bore"]
            if a in skip or b in skip:
                continue
            seen.add(frozenset((a, b)))
            e = np.eye(3)[[f.get("axis", 2)] + [i for i in range(3) if i != f.get("axis", 2)]]
            if self._way_out(a, b, W, [e[0], -e[0]] + [math.cos(math.radians(45 * k)) * e[1] + math.sin(math.radians(45 * k)) * e[2] for k in range(8)], steps) is None:
                bad[f"{a}/{b}"] = f"{a} cannot be put into {b} or taken out of it in a straight line: split one of them, or make a collar a separate part"
        ways = [np.array(v, float) / np.linalg.norm(v) for n in (1, 2) for v in np.ndindex(3, 3, 3) for v in [np.array(v) - 1] if np.count_nonzero(v) == n]
        hull, notes, todo = {}, [], [(a, b) for a, b in self._pairs(W, 0.0) if a not in skip and b not in skip and frozenset((a, b)) not in seen]
        tested = 0
        for a, b in todo:
            for n in (a, b):
                if n not in hull:
                    hull[n] = self.parts[n].manifold().transform(W[n][:3, :4]).hull()
            va, vb, both = float(hull[a].volume()), float(hull[b].volume()), float((hull[a] ^ hull[b]).volume())
            if both <= 1e-3 * min(va, vb):
                continue
            if tested >= most:
                notes.append(f"stopped after {most} pairs of parts that reach into each other")
                break
            tested += 1
            if va > vb:
                a, b, va = b, a, vb
            ax = [s * W[j.child][:3, :3] @ (j.axis / np.linalg.norm(j.axis)) for j in self.joints.values() if {j.parent, j.child} == {a, b} and np.linalg.norm(j.axis) > 1e-9 for s in (1, -1)]
            d = self._way_out(a, b, W, ax + ways, steps)
            if d is None:
                notes.append(f"insertion: {a} cannot be put into {b} in a straight line from any of {len(ax + ways)} directions; nothing here shows that it can be assembled")
            elif both > 0.99 * va and len(self.parts) > 2:
                notes.append(f"assembly order: {a} sits inside {b}; alone it comes out along {[round(float(x), 2) + 0.0 for x in d]}, other parts in the way were not looked at")
        return {"pass": not bad, "locked": bad, "pairs_tried": len(seen) + tested, **({"not_checked": notes[:20] + ([f"and {len(notes) - 20} more"] if len(notes) > 20 else [])} if notes else {})}

    def check_walls(self):
        """each made part against its process' floor: the 2D web of a plate cut part, and for every process the 3D wall, as checks.walls() judges it (5th
        percentile of the wall at the floor, no web under half of it, one in between is listed). A plate's 3D floor is never more than half its own sheet."""
        from .checks import solid_problem, thinnest_web, wall_thickness
        out, ok, unseen, near = {}, True, [], {}
        for n, p in self.parts.items():
            if p.role == "bought":
                continue
            if not p.process:
                unseen.append(n)
                continue
            rule = self.process.get(p.process, {})
            floor = rule.get("web_floor_mm", 0.8)
            th = None
            res = {"process": p.process}
            if p.process == "plate_cut":
                web, th = _web_2d(p.mesh)
                frac = rule.get("web_frac_of_thickness", 0.5)
                need = max(floor, frac * th)
                res.update({"thickness_mm": round(th, 3), "web_mm": round(web, 3), "need_mm": round(need, 3), "pass": bool(web >= need - 1e-3)})
                floor = min(floor, frac * th)
            d = wall_thickness(p.mesh)
            p5 = float(np.percentile(d, 5)) if len(d) else 99.0
            res.update({"p5_mm": round(p5, 3), "pass": bool(res.get("pass", True) and p5 >= floor - 1e-3)})
            res.update({"floor_mm": floor} if p.process == "plate_cut" else {"need_mm": floor})
            if solid_problem(p.mesh):
                near[n] = "not a sound solid (see solids), so thin webs were not looked for"
            else:
                web3, at = thinnest_web(p.mesh, floor)
                if web3 < floor - 1e-3:
                    res.update(thinnest_web_mm=round(web3, 3), web_at=[round(float(x), 2) for x in at])
                    res["pass"] = bool(res["pass"] and web3 >= 0.5 * floor)
                    near[n] = f"a small web of {web3:.2f} mm at {res['web_at']} is under the {floor:g} mm floor of {p.process}; accepted because it is under 5 % of the surface"
            ok &= res["pass"]
            out[n] = res
        return {"pass": bool(ok), "parts": out, **({"not_checked": {**({"no process named, so no wall rule": unseen[:12]} if unseen else {}), **{n: w for n, w in near.items() if out[n]["pass"]}}} if unseen or near else {})}

    def check_purchasable(self):
        out, ok, unver = {}, True, []
        for n, p in self.parts.items():
            if p.role != "bought":
                continue
            miss = [k for k in ("mpn", "vendor", "price_usd") if p.bom.get(k) in (None, "")]      # a zero price is a price (sold with another part)
            res = {"missing": miss, "bom": p.bom}
            if miss:
                ok = False
            if not p.bom.get("verified"):
                unver.append(n)
            out[n] = res
        return {"pass": bool(ok and not unver), "parts": out, "unverified": unver,
                "note": "verified means a person checked the part number, size and price at the vendor"}

    def check_constraints(self):
        """joints are part of every assembly: more than one part and no joints (or a part nothing constrains) fails"""
        from . import nx
        js = [{"name": j.name, "kind": j.kind, "parent": j.parent, "child": j.child} for j in self.joints.values()]
        return nx.check_constraints(list(self.parts), js, getattr(self, "mates", []))

    def check_functions(self):
        out, ok = {}, True
        for name, fn in self.functions:
            try:
                good, m = fn(self)
            except Exception as e:  # a broken check is a failed check
                good, m = False, {"error": repr(e)}
            out[name] = {"pass": bool(good), **m}
            ok &= bool(good)
        return {"pass": bool(ok), "checks": out, **({} if out else {"skipped": "no function was declared with expect(), so none was tested"})}

    def check(self, out=None, n=72, log=lambda *a, **k: print(*a, k)):
        """run everything. report['ready'] is True only if every check passes."""
        t0 = time.time()
        rep = {"name": self.name, "parts": len(self.parts), "joints": len(self.joints), "checks": {}}
        rep["checks"]["constraints"] = self.check_constraints()
        log("constraints", ok=rep["checks"]["constraints"]["pass"])
        rep["checks"]["mobility"] = self.check_mobility()
        log("mobility", ok=rep["checks"]["mobility"]["pass"])
        rep["checks"]["solids"] = self.check_solids()
        sw = self.sweep(n=n, log=lambda *a, **k: log(*a, **k))
        rep["checks"]["motion"] = self.check_motion(sw)
        rep["checks"]["limits"] = self.check_limits(sw)
        rep["checks"]["function"] = self.check_functions()
        rep["checks"]["fits"] = self.check_fits()
        rep["checks"]["assembly"] = self.check_assembly()
        rep["checks"]["walls"] = self.check_walls()
        rep["checks"]["purchasable"] = self.check_purchasable()
        if getattr(self, "mates", None):
            rep["checks"]["mates"] = self.check_mates()
        rep["not_checked"] = [x for x in [self._combined()] if x]
        loose = self._loose_fixed()
        if loose:
            rep["not_checked"].append({"check": "mates", "why": f"held only by a fixed joint and touching nothing it is fixed to (gap over 0.05 mm at home): {loose[:12]}; declare mate() to test it"})
        rep["ready"] = all(c["pass"] for c in rep["checks"].values())
        rep["failed"] = [k for k, c in rep["checks"].items() if not c["pass"]]
        rep["seconds"] = round(time.time() - t0, 1)
        if out:
            os.makedirs(out, exist_ok=True)
            json.dump(rep, open(os.path.join(out, "mech_report.json"), "w"), indent=1, default=float)
        return rep

    # ------------------------------------------------------------ output
    def frames(self, runs=None, n=120):
        """joint trajectories as world poses, for the renderer. Default: the machine cycle (all continuous joints)."""
        if runs is None:
            cont = [j for j in self.drivers() if j.limits is None]
            lim = [j for j in self.drivers() if j.limits is not None]
            qs = []
            for i in range(n):
                q = {j.name: 360.0 * i / n * (k + 1) for k, j in enumerate(cont)}
                for j in lim:
                    lo, hi = j.limits
                    q[j.name] = lo + (hi - lo) * (0.5 - 0.5 * math.cos(2 * math.pi * i / n))
                qs.append(q)
        else:
            qs = runs
        return [(q, self.pose(q)) for q in qs]

    def export_poses(self, path, frames):
        P = {"parts": {n: {"material": p.material, "role": p.role} for n, p in self.parts.items()},
             "frames": [{"q": self.values(q), "T": {n: W[n].tolist() for n in W}} for q, W in frames]}
        json.dump(P, open(path, "w"))

    def export_step(self, path, q=None):
        from build123d import Compound, Location, export_step
        W = self.pose(q)
        shapes = []
        for n, p in self.parts.items():
            if p.shape is None:
                continue
            M = W[n]
            s = p.shape.moved(Location(tuple(M[:3, 3]), _euler_zyx(M[:3, :3])))
            s.label = n
            shapes.append(s)
        export_step(Compound(shapes, label=self.name), path)


def _euler_zyx(R):
    """rotation matrix -> build123d Location rotation (deg about X, Y, Z, applied in the order build123d uses)."""
    from scipy.spatial.transform import Rotation
    return tuple(Rotation.from_matrix(R).as_euler("xyz", degrees=True))


def _web_2d(mesh, step=0.3):
    """thinnest web of a flat part, from the mid-thickness section: from every boundary point (every `step` mm along
    the outline and every hole) cast a ray into the material along the inward normal and take the distance to the
    boundary on the far side. Returns (min web mm, plate thickness mm)."""
    from shapely.geometry import LineString, Point
    from shapely.ops import unary_union
    ext = mesh.bounds[1] - mesh.bounds[0]
    ax = int(np.argmin(ext))
    th = float(ext[ax])
    o = np.zeros(3); o[ax] = mesh.bounds[0][ax] + th / 2
    n = np.zeros(3); n[ax] = 1.0
    sec = mesh.section(plane_origin=o, plane_normal=n)
    if sec is None:
        return 99.0, th
    p2, _ = sec.to_2D()
    P = unary_union(list(p2.polygons_full))
    if P.is_empty:
        return 99.0, th
    geoms = list(P.geoms) if hasattr(P, "geoms") else [P]
    bnd = P.boundary
    web = 1e9
    for g in geoms:
        for ring in [g.exterior, *g.interiors]:
            L = ring.length
            m = max(16, int(L / step))
            ccw = ring.is_ccw
            for i in range(m):
                d = L * i / m
                p = ring.interpolate(d)
                q = ring.interpolate((d + 0.05) % L)
                tx, ty = q.x - p.x, q.y - p.y
                tl = math.hypot(tx, ty)
                if tl < 1e-9:
                    continue
                # inward normal: left of travel for a ccw exterior / cw hole ring, right otherwise
                nx, ny = (-ty / tl, tx / tl)
                if (ring is g.exterior) != ccw:
                    nx, ny = -nx, -ny
                # step off the boundary a hair so the start is not a hit
                s0 = Point(p.x + nx * 0.02, p.y + ny * 0.02)
                if not g.contains(s0):
                    continue
                ray = LineString([(s0.x, s0.y), (p.x + nx * 40, p.y + ny * 40)])
                hit = ray.intersection(bnd)
                if hit.is_empty:
                    continue
                pts = list(hit.geoms) if hasattr(hit, "geoms") else [hit]
                dm = min(math.hypot(h.x - p.x, h.y - p.y) for h in pts if hasattr(h, "x"))
                if dm > 0.03:
                    web = min(web, dm)
    return float(web), th
