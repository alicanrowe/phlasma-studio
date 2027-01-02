"""Verb `turn`: a round part -> two lathe programs (front, then turned over and finished from the back), or a refusal that names the place no tool reaches. 2-axis: facing, drilling on the centre line, outside and inside profiles,
grooves, single-point threads, parting. Simulation only: nothing here has been turned.

Job: {"step": file, "material": key of request/matdb.py, "threads": [{"thread": "M20x1.5", "outside": bool, "at": [x, y, z] on the plain cylinder, "length_mm": number or None}], "controller": a key of turn_post.POSTS,
"minutes": 10}. Writes <out>/turn.json, turn_report.json and a program per setup and controller. result: "turn" | "refused" ("because": "not_round" | "unreachable" | "size" | "holding" | "no_data" | "thread" | "planner").

How it plans. The half plane through the axis is all there is: the part's outline comes from a cut through the exact faces. Where a tool's programmed point may be is the plane without the Minkowski sum of the part and the mirrored
tool (insert, shank and holder). Roughing runs along levels of that free region, finishing along its edge, blades plunge in it; where stock is left the next tool follows, chosen by how much of it it reaches. Tools, machine and cutting
data are assumed (turn_tools.py). The programs are then read back from their text and judged by turn_sim.py, which takes the part's outline from the mesh instead."""
from __future__ import annotations

import json
import math
import os

import time

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, box

from ..core.jobs import BadJob
from . import turn_sim as sim, turn_tools as tt
from .cam import fit_arcs

LABEL = "simulation only: nothing has been turned"
FACE, BACK = 1.0, 0.3                                               # stock in front of the first face; behind the back face after parting
AIM = 0.004                                                         # tools are led this far inside the nominal outline, so a slot as wide as the blade still takes it
ROUGH = 0.2                                                         # left on for finishing
CLEAR = 1.0
MIN_GRIP, SHARE = 1.0, 0.15                                        # plain surface the jaws need: mm, and a share of what stands out of them. OURS
DEBUG = False


class No(Exception):
    """a refusal: (because, sentence, [spots])"""

    def __init__(self, because, text, spots=()):
        super().__init__(text)
        self.because, self.text, self.spots = because, text, list(spots)


# ---------------------------------------------------------------- the part

def find_axis(solid):
    """-> (origin on the axis, unit axis, [faces that are not round about it]) or None when no face is round"""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_SurfaceOfRevolution, GeomAbs_Torus
    S, votes = [], []
    for f in solid.faces():
        a = BRepAdaptor_Surface(f.wrapped)
        k, ax = a.GetType(), None
        if k == GeomAbs_Cylinder:
            ax = a.Cylinder().Axis()
        elif k == GeomAbs_Cone:
            ax = a.Cone().Axis()
        elif k == GeomAbs_Torus:
            ax = a.Torus().Axis()
        elif k == GeomAbs_SurfaceOfRevolution:
            ax = a.AxeOfRevolution()
        p = d = None
        if ax is not None:
            p, d = ax.Location(), ax.Direction()
            p, d = np.array([p.X(), p.Y(), p.Z()]), np.array([d.X(), d.Y(), d.Z()])
            votes.append((f.area, p, d))
        S.append((f, k, p, d, a))
    if not votes:
        return None
    best, w, o = 0, None, None
    for _, p, d in votes:
        s = sum(a for a, q, e in votes if abs(abs(e @ d) - 1) < 1e-6 and np.linalg.norm(np.cross(q - p, d)) < 1e-3)
        if s > best * (1 + 1e-9):
            best, w, o = s, d, p
    off = []
    for f, k, p, d, a in S:
        if k == GeomAbs_Plane:
            n = f.normal_at()
            ok = abs(abs(np.dot([n.X, n.Y, n.Z], w)) - 1) < 1e-6
        elif k == GeomAbs_Sphere:
            c = a.Sphere().Location()
            ok = np.linalg.norm(np.cross(np.array([c.X(), c.Y(), c.Z()]) - o, w)) < 1e-3
        else:
            ok = p is not None and abs(abs(d @ w) - 1) < 1e-6 and np.linalg.norm(np.cross(p - o, w)) < 1e-3
        if not ok:
            c = f.center()
            off.append({"at": [round(c.X, 3), round(c.Y, 3), round(c.Z, 3)], "area_mm2": round(f.area, 2)})
    return o, w, off


def exact_outline(solid, o, w, tol=4e-4):
    for k, t in ((1.0, 0.7317), (1.31, 0.7317), (1.0, 1.9), (1.7, 2.6), (2.3, 4.1)):      # the kernel now and then finds nothing for one size of sheet: another size or angle does
        g = _outline_at(solid, o, w, tol, k, t)
        if g is not None:
            return g
    raise No("planner", "The modelling kernel can't cut this part through its axis.")


def _outline_at(solid, o, w, tol, size, t):
    """the part cut by a half plane through its axis, from the exact faces -> polygon in (z from o, r)"""
    from build123d import Face, Plane, Vector, Wire
    u = np.cross(w, [1.0, 0, 0] if abs(w[0]) < 0.9 else [0, 1.0, 0])
    u /= np.linalg.norm(u)
    u = math.cos(t) * u + math.sin(t) * np.cross(w, u)
    bb = solid.bounding_box()
    far = size * 2 * max(bb.size.X, bb.size.Y, bb.size.Z) + 2 * max(np.abs([*bb.min, *bb.max]).max(), np.abs(o).max()) + 10
    P = lambda z, r: Vector(*(o + z * w + r * u))
    sheet = Face(Wire.make_polygon([P(-far, 0), P(far, 0), P(far, far), P(-far, far)], close=True))
    got = solid.intersect(sheet)
    faces = [f for g in (got if isinstance(got, (list, tuple)) or hasattr(got, "__iter__") else [got]) if g is not None for f in g.faces()]
    if not faces:
        return None
    out = []
    for f in faces:
        rings = []
        for wire in [f.outer_wire(), *f.inner_wires()]:
            left = []
            for e in wire.edges():
                n = 1
                if e.geom_type.name != "LINE":
                    ts = np.linspace(0, 1, 9)
                    q = np.array([tuple(e.position_at(x)) for x in ts])
                    bend = np.linalg.norm(q[1:-1:2] - 0.5 * (q[:-2:2] + q[2::2]), axis=1).max() * 16     # the whole edge's sagitta
                    n = max(4, math.ceil(math.sqrt(bend / tol)))
                q = np.array([tuple(e.position_at(x)) for x in np.linspace(0, 1, n + 1)]) - o
                left.append(np.column_stack([q @ w, np.maximum(0, q @ u)]).round(6))
            if len(left) > 1 and min(math.dist(left[0][-1], q[k]) for q in left[1:] for k in (0, -1)) > min(math.dist(left[0][0], q[k]) for q in left[1:] for k in (0, -1)):
                left[0] = left[0][::-1]
            ring = list(left.pop(0))                                # end to end, each edge the way round that fits: ends of a spline meet to 1e-5 only
            while left:
                k, turn = min(((k, t) for k in range(len(left)) for t in (1, -1)), key=lambda c: math.dist(left[c[0]][::c[1]][0], ring[-1]))
                ring += list(left.pop(k)[::turn][1:])
            rings.append(ring)
        out.append(Polygon(rings[0], rings[1:]).buffer(0))
    g = shapely.unary_union(out).buffer(0)
    g = shapely.simplify(g, 2e-5)
    if g.is_empty:
        return None
    if g.geom_type != "Polygon":
        g = max(sim.polys(g), key=lambda p: p.area)
    return g


# ---------------------------------------------------------------- where a tool may be

def probe(solid, o, w, part, n=90, angles=(0.4, 2.1, 4.3)):
    """lines shot across and along the exact solid at other angles than the outline's: the farthest hit from it, mm; 9 when the outline has an edge no line met"""
    from OCP.BRepIntCurveSurface import BRepIntCurveSurface_Inter
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    u = across(w)
    v = np.cross(w, u)
    z0, _, z1, r1 = part.bounds
    worst, H, edge = 0.0, [], shapely.boundary(part)
    for a in angles:
        d = math.cos(a) * u + math.sin(a) * v
        L = [(o + z * w, d) for z in np.linspace(z0, z1, n + 2)[1:-1] + 1e-4] + [(o + (z0 - 1) * w + r * d, w) for r in np.linspace(0, r1, n + 2)[1:-1] + 1e-4]
        for p, q in L:
            it = BRepIntCurveSurface_Inter()
            it.Init(solid.wrapped, gp_Lin(gp_Pnt(*map(float, p)), gp_Dir(*map(float, q))), 1e-7)
            while it.More():
                x = it.Pnt()
                y = np.array([x.X(), x.Y(), x.Z()]) - o
                if (q is w) or it.W() > 0:
                    H.append((y @ w, np.linalg.norm(y - (y @ w) * w)))
                it.Next()
    if not H:
        return 9.0
    P = shapely.points(np.array(H))
    worst = float(shapely.distance(P, edge).max())
    step = 2.5 * max(z1 - z0, r1) / n                               # and no long stretch of the outline without a hit
    walk = shapely.line_interpolate_point(edge, np.linspace(0, edge.length, 400)) if edge.geom_type == "LineString" else shapely.points([c for g in getattr(edge, "geoms", [edge]) for c in g.coords])
    walk = [p for p in walk if p.y > 0.05]
    tree = shapely.STRtree(P)
    gap = float(tree.query_nearest(walk, return_distance=True, all_matches=False)[1].max())
    return worst if gap < 3 * step else 9.0


def _rings(g):
    return [np.array(r.coords) for p in sim.polys(g) for r in (p.exterior, *p.interiors)]


def spread(g, C):
    """Minkowski sum of an outline and a convex polygon"""
    E = np.vstack([np.stack([r[:-1], r[1:]], 1) for r in _rings(g)])
    C = np.asarray(C, float)
    V = (E[:, :, None, :] + C[None, None]).reshape(len(E), -1, 2)
    H = shapely.convex_hull(shapely.multipoints(shapely.points(V.reshape(-1, 2)), indices=np.repeat(np.arange(len(E)), V.shape[1])))
    from shapely import affinity
    return shapely.union_all([*H, *[affinity.translate(p, *C[0]) for p in sim.polys(g)]])


def mirrored(g):
    from shapely import affinity
    return shapely.union(g, affinity.scale(g, 1, -1, origin=(0, 0)))


def free(tool, solid2, win, extra=None):
    """the places of the programmed point where neither insert nor holder touches solid2, joined to the outside corner of the window"""
    F = shapely.difference(win, shapely.union_all([spread(solid2, -c) for c in (tool["cut"], *tool["body"])] + ([spread(extra, -c) for c in (tool["cut"], *tool["body"])] if extra is not None else [])))
    home = Point(win.bounds[2] - 0.01, win.bounds[3] - 0.01)
    return next((p for p in sim.polys(F) if p.distance(home) < 0.1), Polygon())


def shadow(g, up):
    """everything straight under (or over) the outline"""
    H = []
    for r in _rings(g):
        a, b = r[:-1], r[1:]
        y = 1e4 if up else 0.0
        H += [Polygon([p, q, (q[0], y), (p[0], y)]) for p, q in zip(a, b) if abs(p[0] - q[0]) > 1e-9]
    return shapely.union_all([h if h.is_valid else h.buffer(0) for h in H])


def behind(part):
    """room that is open to the back face but not to the front: left for the second chucking"""
    from shapely import affinity
    sw = lambda g: affinity.affine_transform(g, [0, 1, 1, 0, 0, 0])
    x = affinity.translate(sw(part), 0, 2e3)                        # z as height: shadows along the axis
    far = lambda up: affinity.affine_transform(affinity.translate(shadow(x, up), 0, -2e3), [0, 1, 1, 0, 0, 0])
    front_blocked, back_blocked = far(False), far(True)             # part material in front of it; part material behind it
    return shapely.difference(shapely.difference(front_blocked, back_blocked), part).buffer(-1e-3, join_style="mitre")


def sides(part):
    """-> (inside: room under the part, recess: room with part over and under it)"""
    dn, up = shapely.difference(shadow(part, False), part), shapely.difference(shadow(part, True), part)
    return dn, shapely.intersection(dn, up).buffer(-1e-4).buffer(1e-4)


# ---------------------------------------------------------------- the bench: stock, and moves that are checked as they are made

class Stuck(Exception):
    pass


class Bench:
    def __init__(self, stock, part, jaws, clear_r):
        self.stock, self.part, self.jaws, self.top = stock, part, jaws, clear_r
        self.moves, self.t, self.at, self.notes = [], None, None, []
        self.front = stock.bounds[2] + 2.0

    def use(self, tool, mode="css", share=1.0):
        self.was = (len(self.moves), self.t, self.at)
        if self.t is not None and self.t["id"] == tool["id"] and mode == "css" and tool["kind"] != "drill":
            return                                                  # it is in the turret's place already
        self.off()
        self.was = (len(self.moves), self.t, self.at)
        self.t, self.at = tool, None
        self.moves.append({"type": "tool", "tool": tool["id"]})
        self.share = share
        vc = tool["vc"]
        if mode == "css":
            self.moves.append({"type": "spindle", "mode": "css", "s": math.floor(vc), "max": int(min(tool["max_rpm"], self.cap))} if vc >= 1 else None)
        else:
            self.moves.append({"type": "spindle", "mode": "rpm", "s": int(mode), "max": int(mode)})

    def unused(self):
        """was nothing cut since use()? Then the tool change is taken back"""
        if any(m["type"] in ("line", "arc") for m in self.moves[self.was[0]:]):
            return False
        del self.moves[self.was[0]:]
        self.t, self.at = self.was[1:]
        return True

    cap = tt.MACHINE["max_rpm"]

    def _sweep(self, a, b):
        return sim.folded(shapely.union_all([sim.hull(c, a, b) for c in (self.t["cut"], *self.t["body"])]))

    def hits(self, a, b, tol=sim.TOUCH * 0.6):
        g = self._sweep(np.asarray(a, float), np.asarray(b, float))
        return any(o is not None and not shapely.intersection(g, o).buffer(-tol / 2).is_empty for o in (self.stock, self.jaws))

    def away(self, p):
        q = np.vstack([self.t["cut"], *self.t["body"]]) + np.asarray(p)
        return q[:, 0].min() > self.stock.bounds[2] + 0.2 or q[:, 1].min() > self.stock.bounds[3] and not self.hits(p, (p[0], p[1] + 300.0))

    def _rapid(self, p):
        p = (round(float(p[0]), 4), round(float(p[1]), 4))
        if self.at is None or math.dist(p, self.at) > 1e-6:
            self.moves.append({"type": "rapid", "z": p[0], "r": p[1]})
        self.at = p

    def go(self, p, lanes=(), again=True):
        """rapid to p along the axes, through places that are free now"""
        p = (float(p[0]), float(p[1]))
        if self.at is None:
            z = self.front + 1 - min(0, np.vstack([self.t["cut"], *self.t["body"]])[:, 0].min())
            for r in (p[1], self.top):
                if not self.hits((z, r), (z, r)):
                    self._rapid((z, r))
                    break
        a = self.at
        if math.dist(a, p) < 1e-6:
            return
        ways = [[p]] if min(abs(a[0] - p[0]), abs(a[1] - p[1])) < 1e-6 else []
        ways += [[(p[0], a[1]), p], [(a[0], p[1]), p]]
        ways += [[(a[0], r), (p[0], r), p] for r in (*lanes, self.top)]
        z = self.front + 1 - min(0, np.vstack([self.t["cut"], *self.t["body"]])[:, 0].min())
        ways += [[(z, a[1]), (z, p[1]), p]] + [[(a[0], r), (z, r), (z, p[1]), p] for r in (*lanes, self.top)] + [[(z, a[1]), (z, r), (p[0], r), p] for r in (*lanes, self.top)] + [[(a[0], r), (z, r), (z, q), (p[0], q), p] for r in lanes for q in lanes]
        for w in ways:
            q, ok = a, True
            for b in w:
                if math.dist(q, b) > 1e-6 and self.hits(q, b):
                    ok = False
                    break
                q = b
            if ok:
                for b in w:
                    self._rapid(b)
                return
        if again and self.unhook():
            return self.go(p, lanes, False)
        raise Stuck(f"no free way to z {p[0]:.2f}, r {p[1]:.2f}")

    def unhook(self):
        """a feed move off the metal, where a cut was broken off"""
        for d in (0.3, 0.6, 1.2, 2.4):
            for g in range(0, 360, 15):
                q = (self.at[0] + d * math.cos(math.radians(g)), self.at[1] + d * math.sin(math.radians(g)))
                m = (self.at[0] + 0.1 * d * math.cos(math.radians(g)), self.at[1] + 0.1 * d * math.sin(math.radians(g)))
                if not self.hits(q, q) and not self.hits(m, q) and not self.hits(self.at, m, 0.02) and not any(self.hits((q[0] + 0.05 * math.cos(a), q[1] + 0.05 * math.sin(a)), q) for a in (0, 1.6, 3.1, 4.7)):
                    self.cut(q, self.t["f"][0])
                    return True
        return False

    def off(self, lanes=(), again=True):
        if self.t is None or self.at is None or self.away(self.at):
            return
        z = self.front + 1 - min(0, np.vstack([self.t["cut"], *self.t["body"]])[:, 0].min())
        for p in ((z, self.at[1]), (self.at[0], self.top)):
            if not self.hits(self.at, p):
                self._rapid(p)
                return
        for r in (*lanes, self.top):
            if not self.hits(self.at, (self.at[0], r)) and not self.hits((self.at[0], r), (z, r)):
                self._rapid((self.at[0], r))
                self._rapid((z, r))
                return
        if again and self.unhook():
            return self.off(lanes, False)
        raise Stuck("no free way out")

    def cut(self, b, f, c=None, ccw=None):
        """feed in a line, or an arc about c"""
        b = (round(float(b[0]), 4), round(float(b[1]), 4))
        if math.dist(b, self.at) < 1e-6:
            return
        Q = sim.chords(self.at, b, c, ccw) if c is not None else np.array([self.at, b], float)
        B = sim.folded(shapely.union_all([sim.hull(o, p, q) for p, q in zip(Q[:-1], Q[1:]) for o in self.t["body"]]))
        C = sim.folded(shapely.union_all([sim.hull(self.t["cut"], p, q) for p, q in zip(Q[:-1], Q[1:])]))
        if not shapely.intersection(B, shapely.difference(self.stock, C)).buffer(-sim.TOUCH * 0.4).is_empty or self.jaws is not None and not shapely.intersection(shapely.union(B, C), self.jaws).buffer(-sim.TOUCH * 0.4).is_empty:
            raise Stuck(f"the holder would touch metal at z {b[0]:.2f}, r {b[1]:.2f}")
        if self.t["kind"] not in ("drill", "part") and shapely.intersection(C, self.stock).area > self.t["ap"] * 0.24:
            now, run, lim = self.stock, [0.0, 0.0], self.t["ap"] * 1.02 + 0.005      # the same look at the width of cut as the judge's
            for p, q in zip(Q[:-1], Q[1:]):
                n = max(1, math.ceil(math.dist(p, q) / sim.STEP))
                for k in range(n):
                    u, v = p + (q - p) * k / n, p + (q - p) * (k + 1) / n
                    g = sim.folded(sim.hull(self.t["cut"], u, v))
                    took, d = shapely.intersection(now, g).area, math.dist(u, v)
                    if took > 1e-10:
                        now = shapely.difference(now, g)
                        run = [run[0] + took, run[1] + d] if run[1] < sim.STEP / 2 else [took, d]
                        if (took / d if d >= sim.STEP / 2 else run[0] / max(run[1], sim.STEP / 2)) > lim:
                            raise Stuck(f"the cut would be too wide at z {v[0]:.2f}, r {v[1]:.2f}")
            self.stock = now
        else:
            self.stock = shapely.difference(self.stock, C)
        self.moves.append({"type": "arc", "z": b[0], "r": b[1], "c": [float(x) for x in c], "ccw": bool(ccw), "f": f} if c is not None else {"type": "line", "z": b[0], "r": b[1], "f": f})
        self.at = b

    def path(self, Q, f):
        Q = np.array(shapely.simplify(LineString(Q), 2e-5).coords) if len(Q) > 2 else Q
        for s in fit_arcs(Q, 0.0015):
            b = s["b"]
            if s["k"] == "A" and math.dist(s["a"], b) > 0.02:
                r, half = math.dist(s["a"], s["c"]), None
                u, v = np.subtract(s["a"], s["c"]), np.subtract(b, s["c"])
                turn = (math.atan2(v[1], v[0]) - math.atan2(u[1], u[0])) * (1 if s["ccw"] else -1) % (2 * math.pi)
                if turn > 2.6:                                      # written with R: kept well under a half turn
                    m = math.atan2(u[1], u[0]) + (turn / 2 if s["ccw"] else -turn / 2)
                    self.cut((s["c"][0] + r * math.cos(m), s["c"][1] + r * math.sin(m)), f, s["c"], s["ccw"])
                self.cut(b, f, s["c"], s["ccw"])
            else:
                self.cut(b, f)

    def tidy(self):
        self.stock = max(sim.polys(shapely.simplify(self.stock, 2e-5).buffer(0)), key=lambda p: p.area) if self.jaws is None else shapely.union_all([p for p in sim.polys(shapely.simplify(self.stock, 2e-5).buffer(0)) if p.area > 1e-6])


# ---------------------------------------------------------------- kinds of work

class Setup:
    """one chucking: target outline (front face z = 0), stock, jaws, and what the tools do about it"""

    def __init__(self, target, part, stock, jaws, tools, drill_vc, zend, easy=1.0):
        self.T, self.P, self.tools, self.drill_vc, self.zend, self.easy = target, part, tools, drill_vc, zend, easy
        self.need = zend - 1                                        # nothing behind it has to be cleared
        R = max(stock.bounds[3], part.bounds[3])
        self.top = math.ceil(max(R, jaws.bounds[3] if jaws is not None else 0)) + 2.0 if jaws is not None and jaws.bounds[3] < R + 12 else math.ceil(R) + 2.0
        self.win = box(zend, -2.0, stock.bounds[2] + 4, self.top + 1)
        self.b = Bench(stock, part, jaws, self.top)
        self.aim = mirrored(target).buffer(-AIM, join_style="mitre")
        self.ins, self.rec = sides(shapely.union(part, target))
        self._f = {}

    def free(self, t, a=0.0):
        k = (t["id"], round(a, 3))
        if k not in self._f:
            self._f[k] = free(t, self.aim if not a else mirrored(self.T).buffer(a, quad_segs=6), self.win, self.b.jaws)
        return self._f[k]

    def feed(self, t, rough=False):
        f0, f1 = t["f"]
        f = (0.7 if rough else 0.45) * f1 * self.easy if t["kind"] in ("turn", "turn_left", "bore") else 0.6 * f1
        return round(min(f1, max(f0, f)), 3)

    def slow(self, t, f):
        return round(max(t["f"][0], 0.6 * f), 4)

    def side(self, where):
        """the region whose stock a kind of tool is asked to take away"""
        far = box(self.need, 0, 1e3, 1e4)
        in_ = shapely.intersection(self.ins, far)
        return {"in": shapely.difference(in_, self.rec), "out": shapely.difference(far, in_), "face": shapely.intersection(self.rec, far)}[where]

    def left(self, where, lim=0.02):
        g = shapely.intersection(shapely.difference(self.b.stock, self.T.buffer(lim)), self.side(where))
        return shapely.union_all([p for p in sim.polys(g) if p.area > 2e-4 and not p.buffer(-0.002).is_empty] or [Polygon()])

    def reach(self, t, left):
        F = self.free(t)
        if F.is_empty or left.is_empty:
            return Polygon()
        F = shapely.intersection(F, box(*(np.array(left.bounds) + [-40, -40, 40, 40])))
        return shapely.intersection(left, sim.folded(shapely.union_all([spread(p, t["cut"]) for p in sim.polys(F)] or [Polygon()])))

    # -- facing
    def face(self, t, to=0.0):
        b = self.b
        z0 = b.stock.bounds[2]
        n = max(1, math.ceil((z0 - to) / (t["step"] * 0.9 * self.easy) - 1e-9))
        hole = min((r[1] for g in _rings(shapely.intersection(b.stock, box(to - 0.5, 0, z0, 1e4))) for r in g), default=0.0)
        inner = max(-t["R"], hole - t["R"] - 0.5) if hole > 0.6 else -t["R"] * 1.02
        b.use(t)
        for k in range(1, n + 1):
            z = z0 + (to - z0) * k / n
            b.go((z, b.stock.bounds[3] + CLEAR))
            b.cut((z, inner), self.feed(t, True))
            b.go((z + 0.5, inner))
            b.go((z + 0.5, b.stock.bounds[3] + CLEAR))
        b.tidy()

    # -- levels: rough passes along the axis
    def levels(self, t, where, a=ROUGH, again=True):
        b, s = self.b, -1 if where == "in" else 1
        F = self.free(t, a)
        todo = shapely.intersection(shapely.difference(b.stock, self.T.buffer(a + 0.02)), self.side(where))
        todo = self.reach_from(t, F, todo)
        if todo.is_empty:
            return False
        lh = t["kind"] == "turn_left"
        ap, f = t["step"] * 0.95 * self.easy, self.feed(t, True)
        y = [v for p in sim.polys(todo) for v in (p.bounds[1], p.bounds[3])]
        lo, hi = min(y), max(y)
        top, end = (hi, max(lo, F.bounds[1])) if s > 0 else (lo, min(hi, F.bounds[3]))
        n = max(1, math.ceil(abs(top - end) / ap - 1e-9))
        done, edge, cut_off = False, shapely.boundary(F), False
        for k in range(1, n + 1):
            lev, prev = top + (end - top) * k / n, top + (end - top) * (k - 1) / n
            if k == n:
                lev -= s * 1e-4 * -1
            line = shapely.intersection(F, LineString([(self.zend, lev), (self.win.bounds[2], lev)]))
            for g in sorted((x for x in getattr(line, "geoms", [line]) if x.geom_type == "LineString" and x.length > 0.02), key=lambda x: -x.bounds[0]):
                zl, zr = g.bounds[0], g.bounds[2]
                got = shapely.intersection(todo, sim.folded(sim.hull(t["cut"], np.array([zl, lev]), np.array([zr, lev]))))
                got = shapely.union_all([p for p in sim.polys(got) if p.area > 0.01] or [Polygon()])
                got = shapely.intersection(got, b.stock)
                if got.is_empty or got.area < 0.02:
                    continue
                open_r, open_l = zr > self.win.bounds[2] - 0.05, False
                w = (zl, min(zr, got.bounds[2] + CLEAR)) if not lh else (max(zl, got.bounds[0] - CLEAR), zr)
                start, stop = (w[1], w[0]) if not lh else (w[0], w[1])
                try:
                    wall = self.wall(F, edge, (zr, lev) if not lh else (zl, lev), prev, s, top, not lh) if abs(start - (zr if not lh else zl)) < 1e-6 and not open_r else None
                    lanes = self.lanes(t, where, prev + s * 0.3)
                    if wall is not None:                            # no steeper than the insert's own back edge allows: below that only its corner would cut
                        b_ = math.radians(t["tail"] - 2)
                        h, sg = abs(wall[0][1] - lev), -1 if not lh else 1
                        if any(abs(v[1] - u[1]) > 1e-6 and math.atan2(abs(v[1] - u[1]), max(0.0, sg * (v[0] - u[0]))) > b_ + math.radians(3.5) for u, v in zip(wall[:-1], wall[1:])):
                            z0 = (min if not lh else max)(q[0] for q in wall) + sg * 0.02
                            wall = [(z0, wall[0][1]), (z0 + sg * h / math.tan(b_), lev)]
                            if sg * (stop - wall[1][0]) < 0.3:
                                continue
                    if wall is not None:
                        b_ok = self.enter(t, wall[0], s, lanes)
                        if not b_ok:
                            continue
                        b.cut(wall[0], self.slow(t, f))
                        for q in wall[1:]:
                            b.cut(q, self.slow(t, f))
                    else:
                        if b.hits((start, lev), (start, lev)):
                            continue
                        b.go((start, lev), lanes)
                    shorts = [0.0, 0.5, 1.5, 4.0, 10.0]             # where the holder meets metal still standing, the pass ends before it
                    if t["kind"] == "bore" and 0.5 - t["long"] - stop > 10.0:       # the thick end of the bar stays outside until the mouth is open
                        shorts.append(0.5 - t["long"] - stop)
                    for short in shorts:
                        e = stop + (short if not lh else -short)
                        if (e > start - 0.3) != lh:
                            raise Stuck(f"no room for a pass at r {lev:.2f}")
                        try:
                            b.cut((e, lev), f)
                            cut_off |= short > 10.0
                            break
                        except Stuck:
                            if short == shorts[-1]:
                                raise
                    self.leave(t, s, f)
                    done = True
                except Stuck as e:
                    b.notes.append(f"{t['name']}: {e}")
            shapely.prepare(b.stock)
        b.tidy()
        if cut_off and again:                                       # the mouth is open now: once more, all the way in
            self.levels(t, where, a, False)
        return done

    def reach_from(self, t, F, todo):
        if F.is_empty or todo.is_empty:
            return Polygon()
        G = shapely.intersection(F, box(*(np.array(todo.bounds) + [-20, -20, 20, 20])))
        g = shapely.intersection(todo, sim.folded(shapely.union_all([spread(p, t["cut"]) for p in sim.polys(G)] or [Polygon()])))
        return shapely.union_all([p for p in sim.polys(g) if p.area > 0.01 and not p.buffer(-0.05).is_empty] or [Polygon()])

    def lanes(self, t, where, near=None):
        """radii at which the tool may run along the axis"""
        if where != "in":
            return [x for x in (near, self.b.stock.bounds[3] + CLEAR) if x is not None]
        body = np.vstack([t["cut"], *t["body"][:-1]])
        mid = -(body[:, 1].max() + body[:, 1].min()) / 2
        return [x for x in (near, mid, mid + 0.3, mid - 0.3) if x is not None]

    def wall(self, F, edge, p, prev, s, top, right):
        """the free region's edge from the level before down to p, for an entry in closed ground"""
        for ring in _rings(F):
            L = LineString(ring)
            if L.distance(Point(p)) > 1e-4:
                continue
            n, d = L.length, L.project(Point(p))
            best = None
            for way in (1, -1):
                Q, x, ok = [tuple(p)], d, False
                C = np.array(ring)[:-1]
                cum = np.r_[0, np.cumsum(np.hypot(*np.diff(ring, axis=0).T))]
                order = [c for c in (np.argsort((way * (cum[:-1] - d)) % n))]
                for i in order:
                    q = C[i]
                    if math.dist(q, Q[-1]) < 1e-7:
                        continue
                    u = Q[-1]
                    if s * (q[1] - u[1]) < -1e-6:
                        break
                    if s * (q[1] - prev) >= 0:
                        k = (prev - u[1]) / (q[1] - u[1]) if abs(q[1] - u[1]) > 1e-9 else 0
                        Q.append((u[0] + k * (q[0] - u[0]), prev))
                        ok = True
                        break
                    Q.append(tuple(q))
                if ok and (best is None or (Q[-1][0] > best[0][0]) == right):
                    best = Q[::-1]
            return best
        return None

    def enter(self, t, p, s, lanes):
        """rapid to a free place beside p; False when there is none"""
        b = self.b
        for d in (0.6, 0.3, 1.2, 0.15):
            for g in (90, 60, 120, 45, 30, 135, 0, 150, 180, 15):
                q = (p[0] + d * math.cos(math.radians(g)), p[1] + s * d * math.sin(math.radians(g)))
                if b.at is not None and b.hits(q, q) or b.at is None and b.hits(q, q) or self.bad(t, q, p):
                    continue
                try:
                    b.go(q, lanes)
                    return True
                except Stuck:
                    continue
        return False

    def bad(self, t, q, p):
        """does the straight way q -> p leave the free region?"""
        return LineString([q, p]).difference(self.free(t).buffer(2e-3)).length > 0.01

    # -- finishing: along the edge of the free region, where stock is left
    def trace(self, t, where, a=0.0, rough=False):
        b, s = self.b, -1 if where == "in" else 1
        F = self.free(t, a)
        L = shapely.intersection(shapely.difference(b.stock, self.T.buffer(a + (0.012 if not rough else 0.03))), self.side(where))
        L = shapely.union_all([p for p in sim.polys(L) if p.area > 1e-5] or [Polygon()])
        if F.is_empty or L.is_empty:
            return False
        x0, y0, x1, y1 = self.win.bounds
        done, runs = False, []
        lh = t["kind"] == "turn_left"
        ring = shapely.Polygon(F.exterior)
        C = np.array(shapely.geometry.polygon.orient(ring, -1 if (s > 0) != lh else 1).exterior.coords)
        far = int(np.argmax(C[:-1, 0] + C[:-1, 1]))                 # starts at the corner far outside
        C = np.vstack([C[far:-1], C[:far + 1]])
        Q = [C[0]]
        for p, q in zip(C[:-1], C[1:]):
            n = max(1, math.ceil(math.dist(p, q) / 0.5))
            Q += [p + (q - p) * k / n for k in range(1, n + 1)]
        Q = np.array(Q)
        A, B = Q[:-1], Q[1:]
        wall = np.array([(abs(p[0] - q[0]) < 1e-9 and min(abs(p[0] - x0), abs(p[0] - x1)) < 1e-6) or (abs(p[1] - q[1]) < 1e-9 and min(abs(p[1] - y0), abs(p[1] - y1)) < 1e-6) for p, q in zip(A, B)])
        V = np.concatenate([A[:, None] + t["cut"][None], B[:, None] + t["cut"][None]], 1)
        H = shapely.convex_hull(shapely.multipoints(shapely.points(V.reshape(-1, 2)), indices=np.repeat(np.arange(len(A)), V.shape[1])))
        shapely.prepare(L)
        hot = np.zeros(len(A), bool)
        k = np.flatnonzero(shapely.intersects(H, L) & ~wall)
        hot[k] = shapely.area(shapely.intersection(H[k], L)) > 1e-5
        d = np.r_[0, np.cumsum(np.hypot(*(B - A).T))]
        i, n = 0, len(A)
        while i < n:
            if not hot[i]:
                i += 1
                continue
            j = i
            while True:                                             # short cold stretches are run through
                nx = next((m for m in range(j + 1, n) if hot[m]), None)
                if nx is None or d[nx] - d[j + 1] > 2.0 or wall[j + 1:nx].any():
                    break
                j = nx
            p, q = i, j
            while p > 0 and not wall[p - 1] and d[i] - d[p - 1] < 0.4:
                p -= 1
            while q < n - 1 and not wall[q + 1] and d[q + 2] - d[j + 1] < 0.4:
                q += 1
            runs.append(Q[p:q + 2])
            i = j + 1
        f = self.feed(t, rough)
        for r in runs:
            parts = [r]
            if t["kind"] in ("groove", "groove_in", "groove_face"):  # a blade works towards the bottom from both walls
                m = (r[:, 1] if s > 0 else -r[:, 1]) if t["kind"] != "groove_face" else r[:, 0]
                low = np.flatnonzero(m < m.min() + 1e-4)
                k = int(low[len(low) // 2])
                parts = [x for x in (r[:k + 1], r[k:][::-1]) if len(x) > 1]
            for x in parts:
                lanes = self.lanes(t, where)
                try:
                    ok = self.enter(t, x[0], s, lanes)
                    if not ok and len(x) > 2:                       # the start is closed in: try the run the other way
                        x = x[::-1]
                        ok = self.enter(t, x[0], s, lanes)
                    if not ok:
                        continue
                    b.cut(x[0], f)
                    b.path(x, f)
                    done = True
                    self.leave(t, s, f)
                except Stuck as e:
                    b.notes.append(f"{t['name']}: {e}")
        b.tidy()
        return done

    def leave(self, t, s, f):
        """feed a little off the surface, into free ground"""
        b, F = self.b, self.free(t).buffer(2e-3)
        for d in (0.3, 0.15, 0.08):
            for g in ((45, 60, 30, 90, 0, 120, 135, 150, 180) if b.t["kind"] != "turn_left" else (135, 120, 150, 90, 180, 60, 45, 30, 0)):
                q = (b.at[0] + d * math.cos(math.radians(g)), b.at[1] + s * d * math.sin(math.radians(g)))
                if LineString([b.at, q]).difference(F).length < 1e-6:
                    b.cut(q, f)
                    return

    # -- blades: plunge beside plunge, then the walls
    def plunge(self, t, where, a=0.05):
        b, s, w = self.b, -1 if where == "in" else 1, t["w"]
        ax = t["kind"] == "groove_face"
        L = self.reach(t, self.left(where, 0.03))
        L = shapely.union_all([p for p in sim.polys(L) if p.area > 1e-3] or [Polygon()])
        if L.is_empty:
            return False
        Fa = self.free(t, a)
        F = Fa if not Fa.is_empty and self.reach_from(t, Fa, L).area > 0.5 * L.area else self.free(t)
        f, done = self.feed(t), False
        i = 1 if ax else 0
        for g in sorted(sim.polys(L), key=lambda p: -p.bounds[2]):
            lo, hi = g.bounds[i], g.bounds[i + 2]
            lo, hi = (lo, max(lo, hi - w)) if not ax else (lo, max(lo, hi - w))
            n = max(1, math.ceil((hi - lo) / (0.8 * w) - 1e-6) + 1) if hi - lo > 0.05 else 1
            for c in np.linspace(hi, lo, n):
                for shift in (0, a, -a, 0.03, -0.03):               # the allowance may close the place exactly above the slot
                    ray = LineString([(c + shift, self.win.bounds[3]), (c + shift, -2)] if not ax and s > 0 else [(c + shift, -2), (c + shift, self.win.bounds[3])] if not ax else [(self.win.bounds[2], c + shift), (self.zend, c + shift)])
                    X = shapely.intersection(F, ray)
                    X = [x for x in getattr(X, "geoms", [X]) if x.geom_type == "LineString" and x.length > 1e-3 and x.distance(g) < 3 * w + 1 + t["reach"]]
                    if X:
                        break
                if not X:
                    continue
                if ax:
                    x = max(X, key=lambda x: x.bounds[2])
                    top, bot = (min(x.bounds[2], b.stock.bounds[2] + CLEAR), c + shift), (x.bounds[0], c + shift)
                elif s > 0:
                    x = max(X, key=lambda x: x.bounds[3])
                    top, bot = (c + shift, min(x.bounds[3], g.bounds[3] + 0.5)), (c + shift, x.bounds[1])
                else:
                    x = min(X, key=lambda x: abs(x.bounds[1] - g.bounds[1]))
                    top, bot = (c + shift, max(x.bounds[1], g.bounds[1] - 0.5)), (c + shift, x.bounds[3])
                if sim.folded(sim.hull(t["cut"], np.array(top), np.array(bot))).intersection(L).area < 1e-3:
                    continue
                try:
                    for up in (0.0, 0.5, 1.5, 4.0):
                        q = (top[0] + up, top[1]) if ax else (top[0], top[1] + s * up)
                        if not b.hits(q, q):
                            break
                    else:
                        continue
                    b.go(q, self.lanes(t, where))
                    b.cut(bot, f)
                    b.go(q)
                    done = True
                except Stuck as e:
                    b.notes.append(f"{t['name']}: {e}")
        b.tidy()
        return done

    # -- drilling on the centre line
    def bottom(self, t, solid2):
        """the lowest place on the centre line the drill may stand"""
        hi = self.b.stock.bounds[2] + 3
        lo = hi - 3 - t["long"] + 0.5                               # the chuck stays in front of the face
        bad = lambda z: not shapely.intersection(shapely.union_all([sim.hull(c, np.array([hi, 0.0]), np.array([z, 0.0])) for c in (t["cut"], *t["body"])]), solid2).area < 1e-6
        if bad(hi):
            return None
        if not bad(lo):
            return lo
        for _ in range(26):
            m = 0.5 * (lo + hi)
            lo, hi = (m, hi) if bad(m) else (lo, m)
        return hi

    def drills(self):
        """on-size drills for bores no bar fits in, one under size before the bars, countersinks; only where stock is left"""
        ins = self.side("in")
        L = self.left("in", 0.03)
        if L.is_empty:
            return
        prof = [(r[i], r[i + 1]) for r in _rings(shapely.intersection(ins, box(self.zend - 1, 0, 1, 1e4))) for i in range(len(r) - 1)]
        R = sorted({round(float(p[1]), 3) for p, q in prof if abs(p[1] - q[1]) < 1e-4 and abs(p[0] - q[0]) > 0.05 and p[1] > 0.2})
        ids, last = max(t["id"] for t in self.tools) + 1, None
        bars = [t for t in self.tools if t["kind"] == "bore"]
        target = mirrored(shapely.union(self.T, self.b.jaws) if self.b.jaws is not None else self.T).buffer(-0.012, join_style="mitre")
        tries = []
        for r in R:
            d = math.floor((2 * r + 0.03) * 10 + 1e-6) / 10
            tries.append(d)
            u = math.floor((2 * r - 2 * ROUGH) * 2) / 2
            tries += [u] if u >= 3 else []
        y = max((p[1] for p, q in prof), default=0)
        tries += [x for x in (3.0, 5.0, 8.0, 12.0, 16.0, 20.0, 25.0, 30.0) if x / 2 < y - 0.3]
        tries = [(x, pt) for x in sorted({x for x in tries if made_as(x)}) for pt in (140, 118, 180)]
        made = []
        while True:
            L = self.left("in", 0.03)
            if L.is_empty:
                break
            best = None
            for d, pt in tries:
                if True:
                    t = tt.drill_tool(ids, d, pt, self.drill_vc)
                    z = self.bottom(t, target)
                    if z is None or z > self.b.stock.bounds[2] - 0.05:
                        continue
                    z = max(z, L.bounds[0] - t["cut"][1][0] * (pt < 180) - 0.3)
                    G = sim.folded(sim.hull(t["cut"], np.array([self.b.stock.bounds[2] + 3, 0]), np.array([z, 0])))
                    took = shapely.intersection(G, L)
                    gain = took.area
                    if gain < 0.001 or gain < 0.02 and pt != 180 and took.buffer(-0.02).is_empty:
                        continue
                    k = gain * (0.97 if pt == 118 else 0.9 if pt == 180 else 1.0) * (0.85 if d > 8 and abs(d / 2 - min(R, key=lambda r: abs(r - d / 2), default=0)) < 0.06 else 1.0)      # wide holes are bored to size
                    if best is None or k > best[0]:
                        best = (k, gain, t, z)
            if best is None:
                break
            _, gain, t, z = best
            rest = shapely.difference(L, sim.folded(sim.hull(t["cut"], np.array([self.b.stock.bounds[2] + 3, 0]), np.array([z, 0]))))
            if made:
                # a bar that takes all of it is as good as another drill
                mine = shapely.difference(L, rest)
                hole = max((m["d"] for m in made), default=0)
                if (t["point"] != 180 or mine.bounds[1] > 0.3 * t["d"]) and any(x["d_min"] <= hole + 0.05 and self.reach(x, mine).area > 0.995 * mine.area for x in bars):
                    tries = [x for x in tries if x != (t["d"], t["point"])]
                    continue
            self.bore_drill(t, z)
            made.append(t)
            ids += 1
            tries = [x for x in tries if x[0] != t["d"] or x[1] != t["point"] and t["point"] != 180]
        self.sinks(ids)

    def sinks(self, ids):
        L = self.left("in", 0.02)
        if L.is_empty:
            return
        target = mirrored(self.T).buffer(-0.012, join_style="mitre")
        if any(self.reach(x, L).area > 0.995 * L.area for x in self.tools if x["kind"] == "bore"):
            return
        for d, pt in [(d, pt) for pt in (90, 60, 120) for d in (6.0, 10.0, 16.0, 20.0)]:
            t = tt.drill_tool(ids, d, pt, self.drill_vc)
            z = self.bottom(t, target)
            if z is None or z < self.b.stock.bounds[2] - d:
                continue
            G = sim.folded(sim.hull(t["cut"], np.array([self.b.stock.bounds[2] + 3, 0]), np.array([z, 0])))
            if shapely.intersection(G, L).area > 0.5 * min(p.area for p in sim.polys(L)) and shapely.intersection(G, L).area > 1e-3:
                self.bore_drill(t, z, peck=False)
                return

    def bore_drill(self, t, z, peck=True):
        b = self.b
        self.tools.append(t)
        if DEBUG:
            print("drill", t["name"], z, [(round(p.area, 4), p.bounds) for p in sim.polys(self.left("in", 0.03))])
        rpm = min(t["max_rpm"], 1000 * t["vc"] / (math.pi * t["d"]))
        b.use(t, max(1, math.floor(rpm)))
        top = b.stock.bounds[2] + 1.0
        b.go((top + 1, 0.0))
        b.go((top, 0.0))
        f, at = self.feed_drill(t), b.stock.bounds[2]
        step = t["d"] if peck else 1e9
        while at > z + 1e-6:
            n = max(z, at - step)
            if n - z < 0.2 * step:
                n = z
            if b.at[0] > at + 0.5 and at < b.stock.bounds[2] - 0.6:
                b.go((at + 0.3, 0.0))
            b.cut((n, 0.0), f)
            b.go((top, 0.0))
            at = n
        b.tidy()

    def feed_drill(self, t):
        return round(0.8 * t["f"][1], 4)

    # -- which tool next
    def work(self, where, kinds):
        b, used = self.b, set()
        dull = 0
        for _ in range(9):
            L = self.left(where)
            if L.is_empty:
                return
            T = [t for t in self.tools if t["kind"] in kinds and t["id"] not in used]
            R = {t["id"]: shapely.union_all([p for p in sim.polys(self.reach(t, L)) if p.area > 1e-4] or [Polygon()]) for t in T}
            every = shapely.union_all(list(R.values()) or [Polygon()])
            if every.area < 1e-3:
                return
            def score(t):                                           # all of it with the stiffest tool, or else the most
                return R[t["id"]].area / every.area
            good = [t for t in T if score(t) > 0.995]
            if good:
                t = min(good, key=self.stiff)
            else:
                top = max(score(t) for t in T)
                if top < 1e-4:
                    return
                t = min((t for t in T if score(t) > 0.9 * top), key=self.stiff)
            used.add(t["id"])
            kept = (len(b.moves), b.stock, b.t, b.at)
            try:
                b.use(t)
                before = L.area
                self._one(t, where, L)
                if not b.unused():
                    b.off(self.lanes(t, where))
            except Stuck as e:                                      # it got in and can't get out: as if it had never been
                b.notes.append(f"{t['name']}: {e}")
                del b.moves[kept[0]:]
                b.stock, b.t, b.at = kept[1:]
                shapely.prepare(b.stock)
                continue
            if before - self.left(where).area < 0.2 * R[t["id"]].area:      # it did not do what its shape promised: twice, and the place is given up
                dull += 1
                if dull > 2:
                    return

    def _one(self, t, where, L):
        b = self.b
        if t["kind"].startswith("groove"):
            self.plunge(t, where)
            self.trace(t, where)
        else:
            thick = not L.buffer(-0.5 * t["step"] - 0.05).is_empty
            if thick and self.levels(t, where, 0.1):
                self.trace(t, where, 0.1, True)
            n = len(b.notes)
            self.trace(t, where)
            if any("too wide" in x for x in b.notes[n:]) and self.levels(t, where, 0.04):   # a thin layer across the tool's way: short passes, then the edge again
                self.trace(t, where)

    def stiff(self, t):
        """small is better: blades wide, bars thick, corners large, long overhang last"""
        k = {"turn": 0, "turn_left": 2, "bore": 0, "groove": 1, "groove_in": 1, "groove_face": 1}[t["kind"]]
        return (k, -t["R"], -(t.get("d_bar") or 0), -(t.get("w") or 0), t["reach"] if "reach" in t else 0)

    def rough(self, where, kind):
        L = self.left(where, ROUGH)
        if L.is_empty or L.buffer(-0.15).is_empty:
            return
        T = [t for t in self.tools if t["kind"] == kind and (t.get("rough") or kind == "bore" and t["R"] >= 0.1)]
        R = {t["id"]: self.reach_from(t, self.free(t, ROUGH), L).area for t in T}
        if not T or max(R.values()) < 0.3:
            return
        t = max((t for t in T if R[t["id"]] > 0.6 * max(R.values())), key=lambda t: (t.get("d_bar", 0), t["R"]))
        b = self.b
        b.use(t)
        self.levels(t, where)
        self.trace(t, where, ROUGH, True)
        if not b.unused():
            b.off(self.lanes(t, where))


# ---------------------------------------------------------------- threads

def read_threads(job_threads, part, o, w, length):
    """where each thread lies on the outline: [{"name", "outside", "r", "pitch", "z0", "z1", "depth", "major"}] in the first orientation"""
    from .threads_iso import pitch_of
    out = []
    E = [(r[i], r[i + 1]) for r in _rings(part) for i in range(len(r) - 1)]
    for t in job_threads or []:
        try:
            d, P = pitch_of(t["thread"])
        except BadJob:
            raise No("thread", f"{t['thread']}: this planner cuts 60 degree metric and inch threads, named like M20x1.5 or 1/2-20") from None
        q = np.asarray(t["at"], float) - o
        z, r = float(q @ w), float(np.linalg.norm(q - (q @ w) * w))
        C = [(min(p[0], e[0]), max(p[0], e[0]), p[1]) for p, e in E if abs(p[1] - e[1]) < 1e-4 and abs(p[0] - e[0]) > 1e-3 and abs(p[1] - r) < 0.3 and min(p[0], e[0]) - 0.5 < z < max(p[0], e[0]) + 0.5]
        if not C:
            raise No("thread", f"{t['thread']}: no plain cylinder lies at the place given for it")
        a, e, r = min(C, key=lambda c: abs(c[2] - r))
        for _ in range(3):                                          # a cylinder may come in pieces
            for x in E:
                if abs(x[0][1] - r) < 1e-4 and abs(x[1][1] - r) < 1e-4:
                    lo, hi = sorted((x[0][0], x[1][0]))
                    if lo <= e + 1e-4 and hi >= a - 1e-4:
                        a, e = min(a, lo), max(e, hi)
        depth = 0.6134 * P if t["outside"] else max(0.5 * (d - 2 * r), 0.5 * P)
        if t["outside"] and not d - 0.1 * P - 0.35 < 2 * r < d + 0.05 or not t["outside"] and not d - 1.35 * P < 2 * r < d - 0.8 * P:
            raise No("thread", f"{t['thread']}: the plain cylinder is {2 * r:.2f} mm across, which does not fit this thread")
        n = t.get("length_mm")
        if n is not None and 0 < n < e - a - 1e-6:                  # counted from the end a nut (or a screw) comes from: the one where the outline falls away
            sgn = 1 if t["outside"] else -1
            free_ = lambda x: not part.covers(Point(x, r + sgn * 0.01)) and not part.covers(Point(x, r - sgn * 0.01))
            a, e = (a, a + n) if free_(a - 0.05) and not free_(e + 0.05) else (e - n, e)
        out.append({"name": t["thread"], "outside": bool(t["outside"]), "r": r, "pitch": P, "z0": e, "z1": a, "depth": depth, "major": d, "length": None})
    return out


def cylinders(part):
    """plain cylinders of the outline: [(z low, z high, r, is it an outside)]"""
    out = []
    for g in _rings(part):
        for a, b in zip(g[:-1], g[1:]):
            if abs(a[1] - b[1]) < 1e-4 and abs(a[0] - b[0]) > 0.05 and a[1] > 0.05:
                z0, z1 = sorted((float(a[0]), float(b[0])))
                out.append((z0, z1, float(a[1]), not part.contains(Point(0.5 * (z0 + z1), a[1] + 1e-3))))
    return out


def across(w):
    u = np.cross(w, [1.0, 0, 0] if abs(w[0]) < 0.9 else [0, 1.0, 0])
    return u / np.linalg.norm(u)


def flip_threads(T, L):
    return [{**t, "z0": -L - t["z1"], "z1": -L - t["z0"]} for t in T]


def thread_tool(S, t):
    """the stiffest insert that runs the whole thread in this chucking -> (tool, start z, end z, run-out left short) or None"""
    s, P = 1 if t["outside"] else -1, t["pitch"]
    want = t["length"]
    z1 = t["z1"] if want is None else max(t["z1"], t["z0"] - want)
    best = None
    for x in S.tools:
        if x["kind"] != ("thread_od" if t["outside"] else "thread_id") or P > x["pmax"] + 1e-9:
            continue
        solid = shapely.union(S.T, S.b.jaws) if S.b.jaws is not None else S.T
        solid = shapely.difference(solid, sim.thread_zone(S.T, t).buffer(1e-3, join_style="mitre")).buffer(-0.008)
        whole = (shapely.union(S.T, S.b.jaws) if S.b.jaws is not None else S.T).buffer(-0.008)
        r = t["r"] - s * t["depth"]
        def clash(a, b):                                            # the bar beside the insert gets no room from the thread
            C, B = (sim.folded(shapely.union_all([sim.hull(c, np.array(a), np.array(b)) for c in cs])) for cs in ([x["cut"]], x["body"]))
            return not shapely.intersection(C, solid).is_empty or not shapely.intersection(B, shapely.difference(whole, C)).is_empty
        start = next((t["z0"] + k * P for k in (3.0, 2.5, 2.0) if not clash((t["z0"] + k * P, r), (t["z0"], r)) and not clash((t["z0"] + k * P, r), (t["z0"] + k * P, t["r"] + s * 0.5))), None)
        if start is None:
            continue
        lo = next((z for z in np.arange(z1 - 0.9 * P, z1 + 2.45 * P, 0.1 * P) if not clash((start, r), (z, r))), None)
        if lo is None:
            continue
        k = (round(max(0.0, lo - z1) / P, 1), x.get("d_bar") and -x["d_bar"] or 0, x["pmax"])
        if best is None or k < best[0]:
            best = (k, x, start, float(lo))
    return best and best[1:]


def cut_thread(S, t, got, group):
    x, start, end = got
    b, s, P = S.b, 1 if t["outside"] else -1, t["pitch"]
    b.stock_before = b.stock
    rpm = min(x["max_rpm"], 1000 * x["vc"] / (2 * math.pi * (t["r"] + (t["depth"] if s < 0 else 0))), 2000 / P, 1500)
    b.use(x, max(1, math.floor(rpm)))
    lane = t["r"] + s * 1.0
    if s < 0 and b.hits((start, lane), (end, lane)):
        lane = t["r"] + s * 0.3
    b.go((start, lane), S.lanes(x, "in" if s < 0 else "out", lane))
    cap = min(0.2, x["ap"]) if group in ("aluminium", "brass", "plastic", "mild steel", "bronze", "medium steel") else 0.15
    steps = tt.infeeds(P, t["depth"], 3 if group in ("stainless steel", "titanium") else 0, cap if s > 0 else min(cap, 0.07 if P <= 1 else 0.12))
    V, d = None, 0.0
    for q in steps:
        d += q
        r = round(t["r"] - s * d, 4)
        g = sim.folded(sim.hull(x["cut"], np.array([start, r]), np.array([end, r])))
        V = g if V is None else shapely.union(V, g)
        b._rapid((start, r))
        b.moves.append({"type": "thread", "z": round(end, 4), "r": r, "pitch": P})
        b.at = (round(end, 4), r)
        b._rapid((end, lane))
        b._rapid((start, lane))
    b.off(S.lanes(x, "in" if s < 0 else "out", lane))


# ---------------------------------------------------------------- holding

def outer(part, z):
    g = shapely.intersection(part, LineString([(z, 0), (z, 1e4)]))
    return 0.0 if g.is_empty else g.bounds[3]


def soft_jaws(back, part, threads, zcut, chuck_r):
    """jaws bored to the part's outside, for the second chucking (front face z = 0, the finished front at -L). zcut: nothing below it needs a tool any more -> (outline, contact length, widest contact radius) or None"""
    L = -part.bounds[0]
    zj = min(zcut - 0.4, -max(0.6, min(2.0, 0.25 * L)))
    least = max(MIN_GRIP, SHARE * -zj)
    if zj < -L + least:
        return None
    Z = np.unique(np.r_[np.arange(-L + 1e-3, zj, max(0.05, L / 2000)), [v[0] + e for r in _rings(part) for v in r for e in (-1e-3, 1e-3) if -L < v[0] + e < zj], zj])
    R = np.array([outer(part, z) for z in Z])
    M = np.maximum.accumulate(R)
    S = np.array([outer(back, z) for z in Z])
    M = np.maximum(M, np.maximum.accumulate(S))
    flat = np.r_[np.abs(np.diff(M)) < 1e-4, False] & (np.abs(R - M) < 2e-3) & (M > 0.5)
    for t in threads:
        if t["outside"]:
            flat &= ~((Z > t["z1"] - 0.1) & (Z < t["z0"] + 0.1))
    best = {}
    dz = np.r_[np.diff(Z), 0]
    for m in np.unique(M[flat].round(3)):
        best[m] = float(dz[flat & (np.abs(M - m) < 2e-3)].sum())
    if not best or sum(best.values()) < least:
        return None
    r = max(best, key=lambda m: (best[m] >= min(1.0, max(best.values())), m))
    pts = [(-L - 20, M[0] + 0.0)] + [(float(z), float(m)) for z, m in zip(Z, M)]
    g = Polygon([*pts, (zj, chuck_r), (-L - 20, chuck_r)]).buffer(0)
    g = shapely.difference(g, part.buffer(1e-3, join_style="mitre"))
    return shapely.simplify(g, 1e-3), sum(v for m, v in best.items()), r


# ---------------------------------------------------------------- the whole plan

def made_as(d):
    """drills are taken to come in steps of 0.1 mm to 13 mm and 0.5 mm to 32 mm"""
    return 0.5 <= d <= 13.0 or d <= 32.0 and abs(2 * d - round(2 * d)) < 1e-6


def mandrel(back, part, zcut, threads):
    """an expanding mandrel in the finished bore, for a part with no outside to hold: the same answer as soft_jaws, r the bore's"""
    L = -part.bounds[0]
    zj = min(zcut - 0.4, -0.6)
    inner = lambda g, z: shapely.intersection(g, LineString([(z, 0), (z, 1e4)])).bounds[1]
    Z = np.unique(np.r_[np.arange(-L + 1e-3, zj, max(0.05, L / 2000)), zj])
    if len(Z) < 3:
        return None
    R, S = np.array([inner(part, z) for z in Z]), np.array([inner(back, z) for z in Z])
    M = np.minimum.accumulate(np.minimum(R, S))                     # it goes in from the finished end
    flat = np.r_[np.abs(np.diff(M)) < 1e-4, False] & (np.abs(R - M) < 2e-3)
    for t in threads:
        if not t["outside"]:
            flat &= ~((Z > t["z1"] - 0.1) & (Z < t["z0"] + 0.1))
    best, dz = {}, np.r_[np.diff(Z), 0]
    for m in np.unique(M[flat].round(3)):
        best[m] = float(dz[flat & (np.abs(M - m) < 2e-3)].sum())
    if not best or sum(best.values()) < max(MIN_GRIP, SHARE * -zj) or max(best) < 5.0:
        return None
    r = max(best, key=lambda m: (best[m] >= min(1.0, max(best.values())), m))
    g = Polygon([(-L - 20, 0), (zj, 0), *[(float(z), float(m)) for z, m in zip(Z[::-1], M[::-1])], (-L - 0.5, float(M[0])), (-L - 0.5, float(part.bounds[3])), (-L - 20, float(part.bounds[3]))]).buffer(0)
    return shapely.simplify(shapely.difference(g, part.buffer(1e-3, join_style="mitre")), 1e-3), sum(best.values()), r


def bar_for(d, sold=None):
    """the bar to chuck: the one on the shopping list (`sold`) when it leaves something to turn off, else the next size"""
    return sold if sold and sold >= d + 1.0 else next((b for b in tt.BARS if b >= d + 1.0), None)


def spot(g, part, flipped=False, L=0.0):
    k = max(sim.polys(g), key=lambda p: p.area)
    q = shapely.points(shapely.get_coordinates(k))
    i = int(np.argmax(shapely.distance(q, part)))
    z, r = float(q[i].x), float(q[i].y)
    return {"z": round(-L - z if flipped else z, 3), "r": round(r, 3), "deep_mm": round(float(shapely.distance(q[i], part)), 3), "area_mm2": round(k.area, 3)}


def unreachable(part, tools, drill_vc):
    """places no tool of the crib gets at from either end, whatever the holding: [{"z", "r", "why"}]"""
    L, lost = -part.bounds[0], None
    D = 2 * part.bounds[3]
    shell = shapely.difference(box(-L, 0, 0, part.bounds[3]), part.buffer(sim.LEFT, quad_segs=32))
    lost = shapely.union_all([p for p in sim.polys(shell) if p.area > 1e-5] or [Polygon()])
    both = []
    for turned in (False, True):
        p = sim.turned_over(part, L) if turned else part
        S = Setup(p, p, box(-L, 0, FACE, D / 2 + 1), None, list(tools), drill_vc, -L - 1)
        M = sim.turned_over(lost, L) if turned else lost
        for where, kinds in (("out", ("turn", "turn_left", "groove")), ("in", ("bore", "groove_in")), ("face", ("groove_face", "bore"))):
            for t in S.tools:
                m = shapely.intersection(M, S.side(where).buffer(1e-3)) if where != "out" else shapely.difference(M, S.side("in").buffer(-1e-3))
                if t["kind"] in kinds and not m.is_empty:
                    got = S.reach(t, m)
                    if not got.is_empty:
                        M = shapely.difference(M, got.buffer(1e-4))
        target = mirrored(p).buffer(-0.012, join_style="mitre")
        if not shapely.intersection(M, S.side("in")).is_empty:
            wide = {round(float(v), 3) for r in _rings(shapely.intersection(S.side("in"), box(-L, 0, 0, 1e4))) for v in r[:, 1] if v > 0.25}
            for d in {math.floor((2 * v + 0.03) * 10 + 1e-6) / 10 for v in wide}:
                for pt in (140, 118, 180, 90, 60, 120):
                    if not made_as(d) and pt not in (90, 60, 120):
                        continue
                    t = tt.drill_tool(999, d if pt not in (90, 60, 120) else 20.0, pt, drill_vc)
                    z = S.bottom(t, target)
                    if z is not None:
                        M = shapely.difference(M, sim.folded(sim.hull(t["cut"], np.array([4.0, 0]), np.array([z, 0]))).buffer(1e-4))
        M = shapely.union_all([p for p in sim.polys(M) if p.area > 2e-5 and not p.buffer(-5e-4).is_empty] or [Polygon()])
        lost = sim.turned_over(M, L) if turned else M
        both.append(S)
    out = []
    for g in sim.polys(lost):
        out.append({**spot(g, part), "why": why_not(g, part, both[0], L)})
    return sorted(out, key=lambda s: -s["area_mm2"])


def why_not(g, part, S, L):
    """the reason in words: a corner, a deep bore, a narrow slot or a hidden place"""
    w = 2 * max((x for x in (0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 5.0) if not g.buffer(-x).is_empty), default=0.0)
    z, r = g.centroid.x, g.centroid.y
    inside = S.side("in").buffer(0.01).contains(g.centroid)
    if g.area < 0.3 and w < 0.2:
        return "a sharp inside corner: every insert has a round corner, 0.1 mm at the least here, and leaves metal in it"
    if inside:
        line = shapely.intersection(S.side("in"), LineString([(-L, r), (0, r)]))
        mouth = [min((p[1] for p in _rings(shapely.intersection(part, box(a, 0, b, 1e4)))[0]), default=0) if not shapely.intersection(part, box(a, 0, b, 1e4)).is_empty else 1e9 for a, b in ((z, 0), (-L, z))]
        d = 2 * max(m for m in mouth if m < 1e9) if any(m < 1e9 for m in mouth) else 0
        deep = min(-z, L + z)
        if d < 2 * r - 0.1:
            return f"an inside place wider than its way in: the hole in front of it is {d:.1f} mm wide, and no bar with a hook that long fits through it and reaches {deep:.1f} mm deep"
        return f"too deep for a boring bar: {deep:.1f} mm down a hole {2 * r:.1f} mm wide, where a drill reaches 8 of its diameters and a bar stands out 6 times its thickness"
    return f"a closed-in place {max(w, 0.02):.1f} mm wide: no blade or insert of the set goes in without its holder hitting the part"


def sentence(s, L, name="one end"):
    return f"{-s['z']:.1f} mm behind {name}, {2 * s['r']:.1f} mm across: {s['why']}."


def plan(part, threads, group, log=None, wait=True, single=False, sold=None):
    """one way round: part outline with its front face at z = 0 -> {"setups", "tools", "stock", ...}; raises No"""
    say = log or (lambda *_, **__: None)
    L, D = -part.bounds[0], 2 * part.bounds[3]
    bar = bar_for(D, sold)
    if bar is None or bar > tt.MACHINE["turn_d_mm"] + 2 or D > tt.MACHINE["turn_d_mm"]:
        raise No("size", f"{D:.0f} mm across is more than the {tt.MACHINE['turn_d_mm']:g} mm this lathe turns")
    tools, drill_vc = tt.crib(group, D)
    back_r = [shapely.intersection(part, LineString([(z, 0), (z, 1e4)])) for z in (-L + 1e-3,)][0].bounds
    hole = back_r[1] if back_r and back_r[1] > 0.3 else 0.0
    through = hole > 0 and shapely.intersection(part, LineString([(-L - 1, 1e-3), (1, 1e-3)])).is_empty
    part_tool = next(t for t in tools if t["kind"] == "part")
    rb = max(back_r[3] if back_r else 0, 0.5 * D / 2)
    saw = bar > tt.MACHINE["bar_mm"] or D / 2 - (hole if through else 0) > part_tool["reach"] - 2
    w = part_tool["w"]
    if single and (not through or saw):
        raise No("holding", "a part without a hole through it can't be parted off clean in one chucking")
    zpart = -L - BACK * (not single) - w if not saw else -L - 3.0
    zend = zpart - 0.6
    zj = zend - 1.5
    stick = (FACE - zj) / bar
    limit(stick, "the first chucking", L, D)
    grip = max(15.0, 0.4 * bar) if saw else 60.0
    stock = box(zj - grip, 0, FACE, bar / 2)
    jaws = box(zj - grip, bar / 2, zj, max(bar / 2 + 25, 60))
    inner = hole if through else 0.0
    stub = shapely.union(box(zend, inner, -L, max(rb, inner + 1)), box(zj - 200, inner, zend, bar))
    target = shapely.union(part, stub)
    if wait:
        target = shapely.union(target, shapely.intersection(behind(part), box(zend, 0, 0, 1e3))).buffer(1e-3, join_style="mitre").buffer(-1e-3, join_style="mitre")
    S = Setup(target, part, stock, None, tools, drill_vc, zend, 0.5 if stick > tt.EASY else 1.0)
    S.b.jaws = jaws
    S.top = S.b.top = math.ceil(bar / 2) + 2.0
    S.need = zpart - 0.4
    S.b.cap = spin(bar, stick)
    t0 = S.tools[0]
    S.face(t0)
    S.drills()
    S.rough("out", "turn")
    S.rough("in", "bore")
    S.work("out", ("turn",))
    S.work("in", ("bore",))
    for where, kinds in (("out", ("groove", "turn_left")), ("in", ("groove_in",)), ("face", ("groove_face", "bore"))):
        S.work(where, kinds)
    first, rest = [], []
    for t in threads:
        got = thread_tool(S, t) if t["z0"] > -L / 2 - 1e9 else None
        (first if got else rest).append((t, got))
    flipped = flip_threads([t for t, _ in rest], L)
    for t, got in first:
        cut_thread(S, t, got, group)
    b = S.b
    if not saw:
        b.use(part_tool)
        f = round(part_tool["f"][0] * 1.27, 4) if group not in ("aluminium", "plastic", "brass") else 0.05
        r0 = shapely.intersection(b.stock, box(zpart - 0.1, 0, zpart + w + 0.1, 1e4)).bounds[3]
        b.go((zpart, r0 + 1.0), [b.stock.bounds[3] + 1])
        keep = b.stock
        b.cut((zpart, max(hole - 0.5, 0) if through else -0.3), f)
        b.at_part = True
        piece = max(sim.polys(b.stock), key=lambda p: p.bounds[2])
        b.stock = shapely.difference(keep, box(zpart, 0, zpart + w, 1e4))
        b.go((zpart, b.top), [])
    else:
        b.off()
        piece = max(sim.polys(shapely.intersection(b.stock, box(zpart, 0, 1e4, 1e4))), key=lambda p: p.area)
    one = {"moves": b.moves, "jaws": jaws, "stock": stock, "saw": zpart if saw else None, "notes": b.notes}
    want = [{**t, "setup": 1} for t, _ in first]
    if single:
        if rest:
            raise No("thread", f"{rest[0][0]['name']}: no room for it in one chucking")
        used = {m["tool"] for m in one["moves"] if m["type"] == "tool"}
        return {"setups": [one], "tools": {t["id"]: t for t in tools if t["id"] in used}, "want": want, "bar": bar, "length": round(FACE - zpart, 1), "saw": False, "contact_mm": None, "grip_d": None, "how": "single", "stick": [round(stick, 2)], "L": L, "D": D, "jaw_mm": round(-zj, 1)}
    # ---- second chucking
    P2, st = sim.turned_over(part, L), sim.turned_over(piece, L)
    todo = shapely.union_all([p for p in sim.polys(shapely.difference(st, P2.buffer(0.03))) if p.area > 1e-4] or [Polygon()])
    I2, _ = sides(P2)
    out_ = [p for p in sim.polys(shapely.difference(todo, I2)) if p.area > 1e-4 and p.bounds[1] < st.bounds[3]]
    zc = min([p.bounds[0] for p in out_] + [t["z1"] - t["pitch"] for t in flipped if t["outside"]] + [0.0])
    inner_ = [p.bounds[0] for p in sim.polys(shapely.intersection(todo, I2)) if p.area > 1e-4]
    held, how = soft_jaws(st, P2, flip_threads(threads, L), zc, max(D / 2 + 25, 60)), "jaws"
    if held is None and through:
        held, how = mandrel(st, P2, min(inner_ + [t["z1"] - t["pitch"] for t in flipped if not t["outside"]] + [0.0]), flip_threads(threads, L)), "mandrel"
    if held is None:
        raise No("holding", "after the first chucking too little plain outside is left to hold the part by while the other end is turned")
    jaws2, contact, rc = held
    zj2 = jaws2.bounds[2]
    stick2 = (st.bounds[2] - zj2) / (2 * rc)
    limit(stick2, "the second chucking", L, 2 * rc)
    S2 = Setup(P2, P2, st, jaws2, tools, drill_vc, -L - 1, 0.5 if stick2 > tt.EASY else 1.0)
    S2.top = S2.b.top = math.ceil(st.bounds[3]) + 2.0
    S2.win = box(-L - 1, -2.0, st.bounds[2] + 4, S2.top + 1)
    S2.b.cap = spin(D, stick2)
    S2.face(t0)
    S2.drills()
    S2.rough("out", "turn")
    S2.rough("in", "bore")
    S2.work("out", ("turn", "turn_left", "groove"))
    S2.work("in", ("bore", "groove_in"))
    S2.work("face", ("groove_face", "bore"))
    for t in flipped:
        got = thread_tool(S2, t)
        if got is None:
            x = "a threading insert with two turns of room in front of the thread" if t["outside"] else "a threading bar that fits the hole and reaches the thread"
            raise No("thread", f"{t['name']}: no place for {x}, from either end")
        cut_thread(S2, t, got, group)
    S2.b.off()
    two = {"moves": S2.b.moves, "jaws": jaws2, "stock": None, "saw": None, "notes": S2.b.notes}
    want += [{**t, "setup": 2} for t in flipped]
    for t in want:
        t["z1"] = t["z1"] if t["length"] is None else max(t["z1"], t["z0"] - t["length"])
    used = {m["tool"] for s in (one, two) for m in s["moves"] if m["type"] == "tool"}
    return {"setups": [one, two], "tools": {t["id"]: t for t in tools if t["id"] in used}, "want": want, "bar": bar, "length": round(FACE - stock.bounds[0], 1) if saw else round(FACE - zpart, 1), "saw": saw, "contact_mm": round(contact, 2), "grip_d": round(2 * rc, 3), "how": how, "stick": [round(stick, 2), round(stick2, 2)],
            "planned_left": sim.left_over(S2.b.stock, P2)[:5], "L": L, "D": D, "jaw_mm": round(-zj, 1)}


def limit(k, where, L, D):
    if k > tt.SLENDER:
        raise No("holding", f"too slender: {where} would stand {k:.1f} diameters out of the jaws, where {tt.SLENDER:g} is the most without a tailstock, and this planner has none")


def spin(d, stick):
    return min(tt.MACHINE["max_rpm"], 4000.0 if stick <= tt.EASY else 2000.0)


def solve(part, threads, group, mesh, log=None, minutes=10.0, sold=None):
    """both ends first, closed-in backs early or late: the plan whose programs pass the judge -> (plan, report, turned) or raises No. part, mesh: outlines with the front at z = 0, from the faces and from the mesh"""
    say = log or (lambda *_, **__: None)
    L, end = -part.bounds[0], time.time() + 60 * minutes
    D = 2 * part.bounds[3]
    if D > tt.MACHINE["turn_d_mm"] or L > tt.MACHINE["turn_l_mm"]:
        raise No("size", f"{D:.0f} mm across and {L:.0f} mm long is more than this lathe takes ({tt.MACHINE['turn_d_mm']:g} by {tt.MACHINE['turn_l_mm']:g} mm)")
    lost = unreachable(part, *tt.crib(group, D))
    if lost:
        raise No("unreachable", "No tool of the set gets at " + ("one place" if len(lost) == 1 else f"{len(lost)} places") + ". " + sentence(lost[0], L)[0].upper() + sentence(lost[0], L)[1:], lost)
    hand, whole = [], []
    for t in threads:
        if not t["outside"] and not any(x["d_min"] <= 2 * t["r"] + 0.05 and t["pitch"] <= x["pmax"] + 1e-9 for x in tt.crib(group, D)[0] if x["kind"] == "thread_id"):
            hand.append(f"Tap {t['name']} on the centre line: the hole is too small for a threading bar.")
        else:
            whole.append(t)
    fails, tried = [], []
    for turned in (False, True):
        for wait, single in ((True, False), (False, False), (False, True)):
            if time.time() > end:
                break
            g, m = (sim.turned_over(part, L), sim.turned_over(mesh, L)) if turned else (part, mesh)
            T = flip_threads(whole, L) if turned else whole
            try:
                P = plan(g, T, group, say, wait, single, sold)
            except (No, Stuck) as e:
                tried.append((e.because, e.text) if isinstance(e, No) else ("planner", str(e)))
                say("turn_try", turned=turned, wait=wait, ok=False, why=str(e))
                continue
            used = list(dict.fromkeys(m_["tool"] for s in P["setups"] for m_ in s["moves"] if m_["type"] == "tool"))
            for n, i in enumerate(used, 1):
                P["tools"][i]["no"] = n
            R = check(P, m)
            say("turn_try", turned=turned, wait=wait, ok=R["pass"], why=[k for k, c in R["checks"].items() if not c["pass"]])
            if R["pass"]:
                P["by_hand"] = hand
                return P, R, turned
            fails.append((P, R, turned))
    if fails:
        fails.sort(key=lambda f: (sum(not c["pass"] for c in f[1]["checks"].values()), f[1]["checks"]["leftover"]["deepest_mm"]))      # the nearest miss is the one to report
        e = No("planner", "A program was written, but it did not pass its own replay: " + "; ".join(bad_words(fails[0][1])) + ".")
        e.fails = fails
        raise e
    raise No(*min(tried, key=lambda t: ("thread", "holding", "size", "planner").index(t[0]))) if tried else No("planner", "out of time")


def bad_words(R):
    say = {"gouge": "it cuts too deep", "leftover": "metal is left over", "rapid": "a rapid move meets metal", "body": "a holder or bar touches metal", "jaws": "a tool comes into the jaws", "loose": "a piece would come loose", "width": "a cut is too wide for its insert",
           "feed": "a feed is outside the insert's range", "speed": "a surface speed is too high", "rpm": "the spindle turns too fast", "spindle": "the spindle is not on", "threads": "a thread is not right"}
    return [say[k] + (f" ({c['deepest_mm']:.3f} mm)" if "deepest_mm" in c else "") for k, c in R["checks"].items() if not c["pass"]]


def check(P, mesh, post=None):
    """write each setup in every dialect, read the text back and judge it: the worst report of them, with the programs"""
    from . import turn_post as tp
    number = {t["no"]: i for i, t in P["tools"].items()}
    worst, texts, seen = None, {}, []
    for p in ([post] if post else tp.POSTS):
        S = []
        for k, s in enumerate(P["setups"]):
            text = tp.write(s["moves"], P["tools"], p, P.get("title", "TURNED PART"), k + 1, notes_for(P, k))
            texts[(p, k)] = text
            S.append({**s, "moves": tp.read(text, p, number)})
        bare = [[{k: v for k, v in m.items() if k != "line"} for m in s["moves"]] for s in S]
        if any(bare == b for b in seen):                            # the same moves, number for number, in another dialect
            continue
        seen.append(bare)
        R = sim.judge(S, P["tools"], mesh, P["want"])
        R["post"] = p
        if worst is None or worst["pass"] and not R["pass"]:
            worst = R
    worst["programs"] = texts
    return worst


def notes_for(P, k):
    if k == 0:
        return [f"SETUP 1: ROUND BAR {P['bar']:g} MM, {P['length']:g} MM OUT OF THE JAWS PLUS GRIP", "Z0 IS 1 MM BEHIND THE END OF THE BAR"]
    return [f"SETUP 2: TURNED OVER, {'SOFT JAWS BORED TO' if P['how'] == 'jaws' else 'EXPANDING MANDREL IN THE BORE,'} {P['grip_d']:g} MM", f"JAW FRONT AT Z{P['setups'][1]['jaws'].bounds[2]:.2f}"]


# ---------------------------------------------------------------- the verb

def prepare(step):
    """-> (solid, origin, axis, outline from the faces, outline from the mesh); raises No("not_round") and names the faces that are not"""
    from build123d import import_step
    solid = import_step(step) if isinstance(step, (str, os.PathLike)) else step
    if len(solid.solids()) != 1:
        raise No("not_round", f"It is {len(solid.solids())} separate solids, and a lathe program here makes one.")
    solid = solid.solids()[0]
    ax = find_axis(solid)
    if ax is None:
        raise No("not_round", "It has no round face, so a lathe can't make it.")
    o, w, off = ax
    if off:
        n = len(off)
        raise No("not_round", f"{'One face is' if n == 1 else f'{n} faces are'} not round about the main axis, such as a flat, a slot or a hole beside the centre. A 2-axis lathe can't cut {'it' if n == 1 else 'them'}.", [{**s, "why": "not round about the main axis"} for s in off])
    part = exact_outline(solid, o, w)
    from shapely import affinity
    x = part.bounds[2]
    part, o = affinity.translate(part, -x, 0), o + x * w
    v, t = solid.tessellate(0.003, 0.1)
    mesh, off_mm2 = sim.roundness(np.array([tuple(q) for q in v])[np.array(t)], o, w)
    if off_mm2 > 0.02 or max(shapely.difference(a, b.buffer(0.004)).area for a, b in ((part, mesh), (mesh, part))) > 1e-3:
        # the kernel's mesh is off by more than it promises on some crowned faces: straight lines shot through the exact solid decide instead
        far = probe(solid, o, w, part)
        if far > 0.005:
            raise No("planner", f"Lines shot through the part meet its faces up to {far:.3f} mm away from the outline found, so the outline is not trusted.")
        mesh = part
    return solid, o, w, part, mesh


HEAD = {"not_round": "It can't be turned: it is not round all the way.", "unreachable": "It can't be turned: no tool of the set gets at part of it.", "size": "It is too big for this lathe.", "holding": "It can't be held well enough to turn it from both ends.",
        "no_data": "There is no turning data here for this material.", "thread": "It can't be turned: a thread can't be cut.", "planner": "No lathe program that passes its own check was found."}


def turn(job, out, log, **opts):
    """verb: a round part (STEP, material, threads) -> lathe programs for both ends, judged by replaying their own text against the part, or a refusal that names the place no tool reaches (simulation only, nothing turned)"""
    from .generator_contract import only_keys
    only_keys("turn", job, {"step", "material", "threads", "controller", "minutes", "title", "bar_mm"})
    from . import turn_post as tp
    t0 = time.time()
    if not isinstance(job.get("step"), str) or not os.path.exists(job["step"]):
        raise BadJob("turn: needs \"step\", an existing file")
    post = job.get("controller")
    if post is not None and post not in tp.POSTS:
        raise BadJob(f"turn: unknown controller {post!r}; have {sorted(tp.POSTS)}")
    for t in job.get("threads") or []:
        if not {"thread", "outside", "at"} <= set(t):
            raise BadJob("turn: a thread needs \"thread\", \"outside\" and \"at\"")
    minutes = float(job.get("minutes", 10))
    if not minutes > 0:
        raise BadJob("turn: minutes must be over 0")
    os.makedirs(out, exist_ok=True)
    path, rep = os.path.join(out, "turn.json"), os.path.join(out, "turn_report.json")
    for f in (path, rep):
        if os.path.exists(f):
            os.remove(f)
    say = lambda ev, **k: log(ev, **k) if log else None
    doc, files = {"schema": "phlasma.turn/1", "material": job.get("material"), "label": LABEL}, []
    try:
        group = tt.data(job.get("material"))
        if group is None:
            raise No("no_data", f"No source here gives turning speeds for {job.get('material')}.")
        solid, o, w, part, mesh = prepare(job["step"])
        L, D = -part.bounds[0], 2 * part.bounds[3]
        doc.update(length_mm=round(L, 3), diameter_mm=round(D, 3), outline_checked_by="straight lines shot through the exact solid" if mesh is part else "the mesh of the STEP file")
        T = read_threads(job.get("threads"), part, o, w, L)
        P, R, turned = solve(part, T, group, mesh, say, minutes, job.get("bar_mm"))
    except No as e:
        S = []
        for s in e.spots[:12]:
            if "at" not in s:
                s = {**s, "at": [round(float(x), 3) for x in o + s["z"] * w + s["r"] * across(w)]}
            S.append({"at": s["at"], "text": (f"{-s['z']:.1f} mm behind one end, {2 * s['r']:.1f} mm across: {s['why']}." if "z" in s else f"A face here is {s['why']}."), **{k: s[k] for k in ("deep_mm", "area_mm2") if k in s}})
        doc.update(result="refused", because=e.because, headline=HEAD[e.because], why=[e.text if e.text.endswith(".") else e.text[0].upper() + e.text[1:] + "."], spots=S, more_spots=max(0, len(e.spots) - 12), tools=[], files=[], by_hand=[],
                   assumes=["The tool set and the machine are assumed. A longer, thinner or sharper tool could change the answer."] if e.because in ("unreachable", "planner", "holding", "thread") else [])
        if getattr(e, "fails", None):
            doc["failed_checks"] = [k for k, c in e.fails[0][1]["checks"].items() if not c["pass"]]
    else:
        tools = sorted(P["tools"].values(), key=lambda t: t["no"])
        for (p, k), text in R.pop("programs").items():
            if post and p != post:
                continue
            f = os.path.join(out, f"{p}_setup{k + 1}{tp.POSTS[p]['ext']}")
            with open(f, "w", encoding="ascii") as h:
                h.write(text)
            files.append({"path": os.path.basename(f), "controller": p, "name": tp.POSTS[p]["name"], "setup": k + 1, "source": tp.POSTS[p]["source"]})
        mins = sum(u["minutes"] for s in R["setups"] for u in s["used"].values())
        front = o if not turned else o - L * w
        facing = w if not turned else -w
        saw = P["saw"]
        one = f"Chuck a {P['bar']:g} mm round bar with {P['length']:g} mm standing out" + (", plus what the jaws grip. " if not saw else f" in all, of which the jaws grip {P['length'] - P['jaw_mm'] - 1:.0f} mm. ") + "Z0 is 1 mm behind its end."
        two = "" if P["how"] == "single" else (f"Saw the part off {-P['setups'][0]['saw']:.1f} mm behind the finished face. " if saw else "The blade cuts the part off 0.3 mm long. ") + f"Turn it over, hold it " + (f"in soft jaws bored to {P['grip_d']:g} mm with their front" if P["how"] == "jaws" else f"on an expanding mandrel in the {P['grip_d']:g} mm bore, its front") + f" {-P['setups'][1]['jaws'].bounds[2]:.1f} mm behind the finished end, and run the second program. {'They hold' if P['how'] == 'jaws' else 'It holds'} {P['contact_mm']:g} mm of plain {'outside' if P['how'] == 'jaws' else 'bore'}."
        doc.update(result="turn", headline=f"A 2-axis lathe makes it from {P['bar']:g} mm round bar in {'two chuckings' if two else 'one chucking'}.", why=[("Both programs" if two else "The program") + " passed a replay of " + ("their" if two else "its") + " own text against the part."], bar_mm=P["bar"], setups=[{"text": x} for x in (one, two) if x], minutes_cutting=round(mins, 1),
                   machine={k: tt.MACHINE[k] for k in ("name", "source")}, front={"at": [round(float(x), 4) for x in front], "outward": [round(float(x), 6) for x in facing]},
                   tools=[{"no": t["no"], "name": t["name"], "vc_m_min": t["vc"], "source": "assumed; cutting data: " + t["source"]} for t in tools], threads=R["checks"]["threads"]["threads"], stick_out_d=P["stick"], by_hand=P["by_hand"], spots=[], files=files,
                   sources=sorted({t["source"] for t in tools} | {tt.HAAS, tt.CADEM}),
                   assumes=["Machine, tools, holders and cutting data are assumed. Check them against your own before you cut.", *(["The back face is the one the parting blade leaves. Blades wander a little, so check it is flat."] if not two else []), "Clamping force, vibration, bending of thin walls and tool wear are not simulated.", *([f"{len(tools)} tools are more than a turret of 12 takes at once."] if len(tools) > 12 else []),
                            *([f"The bar stands out {max(P['stick']):.1f} diameters, so cuts are halved there."] if max(P["stick"]) > tt.EASY else [])])
        R.pop("stock", None)
        _dump(rep, {k: v for k, v in R.items()})
    doc["seconds"] = round(time.time() - t0, 1)
    _dump(path, doc)
    say("turn", result=doc["result"], headline=doc["headline"])
    return {"outputs": {"turn": path, **({"report": rep} if os.path.exists(rep) else {}), **{f"program_{i}": os.path.join(out, f["path"]) for i, f in enumerate(files, 1)}}, "checks": {"lathe_programs_pass_their_replay": {"pass": doc["result"] == "turn", "value": doc["headline"]}},
            "metrics": {"result": doc["result"], "label": LABEL}}


def _dump(path, doc):
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, default=float, ensure_ascii=False)
    os.replace(path + ".part", path)
