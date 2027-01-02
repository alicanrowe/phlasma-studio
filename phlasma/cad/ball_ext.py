"""A round made without the kernel's own fillet: the ball is rolled along the edge by solving where it touches both walls, and the faces are put together from what it leaves. rounds_ext.Rounder asks for it
only where the kernel refuses.

  roll(solid, edges, r)      edges that run on into each other smoothly, all outside or all inside -> (new solid, {"volume": what the round should add, ...}), or NoRoll with the reason

At every station along the edge the ball's middle is the point r away from both walls (four equations, Newton), so the two lines it touches along, its middle line and the section are known to 1e-9 and no
surface is ever intersected with one it is tangent to, which is where the kernel gives up. Then the faces are rebuilt on their own surfaces with new outlines: a wall ends at the line of touch, and the face the
edge ran into (a boss, a step, a flat end) gets the curve where the round meets it. Handled at an end of the edge:
  fades out   the two walls are one smooth surface there (a web's round tip flush with a bore): both lines of touch end in the corner itself
  a face      whatever its angle, also tangent to a wall (a pocket corner that touches a boss), on one side only (a step), or several in a row: the round stops flat against them
  a touch     the wall beside the edge ends because another only touches it there (a web's tip on the bore): the run is done in stretches that each end at the line of touch
  closed      an edge that runs once round
Along the way the walls may change where they go on smoothly, and a wall may be just as wide as the round: then it is gone, in parts, or cut in two.
Straight and circular rounds are true cylinders and tori; the rest are cubic in the run and true circles across, good to FIT_MM.
Not handled, and said so: a round wider than a strip beside it in the middle of the run, an edge in a wall rounder than the ball, a wall that changes just where the round ends."""
import math

import numpy as np

from ._occ import occ

FIT_MM = 2e-6          # MY CHOICE: how far a round that is neither straight nor circular may be off the true one between its stations
SMOOTH = 1e-3          # as in features.select_edges: walls nearer to one surface than this are one


CUTS = (.5, .37, .63, .24, .76, .11, .89)          # where a closed run may be cut: shares of its longest edge, and of the whole


class NoRoll(ValueError):
    pass


class _Cut(NoRoll):
    """a closed run was cut at a bad place: the next one is tried, or the share of its longest edge named here"""

    def __init__(self, say, share=None):
        super().__init__(say)
        self.share = share


class _Break(NoRoll):
    """a wall stops at a corner of the run and another begins there: two runs, each with an end there"""

    def __init__(self, say, corner):
        super().__init__(say)
        self.corner = corner


def _xyz(p):
    return np.array([p.X(), p.Y(), p.Z()])


def _pnt(p):
    return occ("gp").gp_Pnt(*[float(v) for v in p])


def _dir(p):
    return occ("gp").gp_Dir(*[float(v) for v in p])


def _unit(v):
    n = math.sqrt(float(v @ v))
    return v / n if n > 1e-15 else v * 0


# ------------------------------------------------------------------------------------------------ what the ball runs on
class _Wall:
    """a face: point, outward normal and their derivatives at (u, v)"""

    def __init__(self, face):
        self.face = face
        self.s = occ("BRepAdaptor").BRepAdaptor_Surface(face)
        self.sign = -1.0 if face.Orientation() == occ("TopAbs").TopAbs_Orientation.TopAbs_REVERSED else 1.0
        gp = occ("gp")
        self.p, self.v = gp.gp_Pnt(), [gp.gp_Vec() for _ in range(5)]

    def at(self, u, v):
        self.s.D2(float(u), float(v), self.p, *self.v)
        p, (a, b, aa, bb, ab) = _xyz(self.p), [_xyz(q) for q in self.v]
        n = np.cross(a, b)
        L = math.sqrt(float(n @ n))
        if L < 1e-14:
            raise NoRoll("a wall comes to a point there")
        n = n / L
        nu, nv = np.cross(aa, b) + np.cross(a, ab), np.cross(ab, b) + np.cross(a, bb)
        nu, nv = (nu - n * (n @ nu)) / L, (nv - n * (n @ nv)) / L
        return p, a, b, n * self.sign, nu * self.sign, nv * self.sign

    def foot(self, q, uv, hold=30):
        """(uv, signed distance) of the point of the surface nearest q, near uv"""
        u, v = uv
        for _ in range(hold):
            p, a, b, n, nu, nv = self.at(u, v)
            d = q - p
            k = float(d @ n)
            m = np.array([[a @ a + k * (nu @ a), a @ b + k * (nv @ a)], [a @ b + k * (nu @ b), b @ b + k * (nv @ b)]])
            try:
                du, dv = np.linalg.solve(m, [d @ a, d @ b])
            except np.linalg.LinAlgError:
                raise NoRoll("no nearest point on a face")
            u, v = u + du, v + dv
            if abs(du) * math.sqrt(a @ a) + abs(dv) * math.sqrt(b @ b) < 1e-11:
                break
        else:
            raise NoRoll("no nearest point on a face")
        p, _, _, n, _, _ = self.at(u, v)
        return (u, v), float((q - p) @ n)


class _Curve:
    """an edge's curve, carried on past its ends: a line and a circle as they are, anything else along its tangent"""

    def __init__(self, edge):
        self.edge = edge
        self.c = occ("BRepAdaptor").BRepAdaptor_Curve(edge)
        self.a, self.b = self.c.FirstParameter(), self.c.LastParameter()
        self.kind = self.c.GetType().name[8:]
        self.free = self.kind in ("Line", "Circle")
        gp = occ("gp")
        self.p, self.v, self.w = gp.gp_Pnt(), gp.gp_Vec(), gp.gp_Vec()

    def at(self, t):
        q = t if self.free else min(max(t, self.a), self.b)
        self.c.D2(float(q), self.p, self.v, self.w)
        p, v, w = _xyz(self.p), _xyz(self.v), _xyz(self.w)
        return (p, v, w) if q == t else (p + v * (t - q), v, w * 0)

    def near(self, q, t):
        """parameter of the point nearest q, near t"""
        for _ in range(40):
            p, v, w = self.at(t)
            d = q - p
            f, g = float(d @ v), float(v @ v) - float(d @ w)
            if g <= 0:
                g = float(v @ v)
            t += f / g
            if abs(f / g) * math.sqrt(v @ v) < 1e-11:
                return t
        raise NoRoll("no nearest point on an edge")


class _Key:
    """an edge or a corner as a name for dictionaries: equal when it is the same one, whichever way it is walked"""
    __slots__ = ("s", "h")

    def __init__(self, s):
        self.s, self.h = s, hash(s)

    def __hash__(self):
        return self.h

    def __eq__(self, o):
        return isinstance(o, _Key) and self.s.IsSame(o.s)


# ------------------------------------------------------------------------------------------------ the solid as a net of faces, edges and corners
class _Net:
    def __init__(self, solid):
        T, E, TD = occ("TopAbs").TopAbs_ShapeEnum, occ("TopExp"), occ("TopoDS").TopoDS
        cast = getattr(TD, "Edge_s", None) or TD.Edge
        self.as_edge = lambda e: cast(e.s if isinstance(e, _Key) else e)
        self.faces, self.of_edge, self.at_corner = [f.wrapped for f in solid.faces()], {}, {}
        for i, f in enumerate(self.faces):
            x = E.TopExp_Explorer(f, T.TopAbs_EDGE)
            while x.More():
                e = self.as_edge(x.Current())
                self.of_edge.setdefault(self.key(e), []).append((i, e))
                x.Next()
        for k, uses in self.of_edge.items():
            for v in self.ends(uses[0][1]):
                if v is not None:
                    self.at_corner.setdefault(self.key(v), {})[k] = uses[0][1]

    @staticmethod
    def key(s):
        return s if isinstance(s, _Key) else _Key(s)

    def ends(self, e):
        """corners at the first and the last parameter of the edge's curve"""
        F = occ("TopAbs").TopAbs_Orientation.TopAbs_FORWARD
        X = occ("TopExp").TopExp
        e = self.as_edge(e.Oriented(F))
        a, b = X.FirstVertex_s(e, False), X.LastVertex_s(e, False)
        return [None if v.IsNull() else v for v in (a, b)]

    def other(self, e, i):
        """the face on the other side of an edge from face i"""
        fs = {j for j, _ in self.of_edge[self.key(e)]} - {i}
        if len(fs) != 1:
            raise NoRoll("an edge beside it does not lie between two faces")
        return fs.pop()

    def fan(self, e, v, a, b):
        """[(edge, face), ...] going round the corner v from edge e in face a, the last face being b"""
        out, here, last = [], a, self.key(e)
        for _ in range(12):
            nxt = [k for k in self.at_corner[self.key(v)] if k != last and any(i == here for i, _ in self.of_edge[k])]
            if len(nxt) != 1:
                raise NoRoll("a face touches the end of the edge more than once")
            last = nxt[0]
            if last == self.key(e):
                raise NoRoll("the faces round the end of the edge do not close")
            here = self.other(last, here)
            out.append((self.as_edge(last), here))
            if here == b:
                return out
        raise NoRoll("too many faces at the end of the edge")


# ------------------------------------------------------------------------------------------------ rolling
class _Side:
    """one side of the edge: the walls the ball touches one after the other, and the edges between them"""

    def __init__(self):
        self.walls, self.cross, self.of = [], [], []          # cross[k]: (edge, corner) between walls k and k + 1; of[i]: which wall lies beside edge i of the chain
        self.before, self.after = [], []          # walls past the ends of the edge (reached because the last one runs on smoothly)


def _settle(A, B, h, p, t, x):
    """((u, v) on both walls, middle, touch on A, touch on B) of the ball |h| that touches both in the plane through p square to t, near x; h > 0: on the side the outward normals point to"""
    x, r = np.array(x, float), abs(h)
    for k in range(40):
        P, a, b, n, nu, nv = A.at(x[0], x[1])
        Q, c, d, m, mu, mv = B.at(x[2], x[3])
        C = P + h * n
        a, b, c, d = a + h * nu, b + h * nv, c + h * mu, d + h * mv
        f = np.array([*(C - Q - h * m), (C - p) @ t])
        J = np.column_stack([np.append(a, a @ t), np.append(b, b @ t), np.append(-c, 0), np.append(-d, 0)])
        try:
            dx = np.linalg.solve(J, -f)
        except np.linalg.LinAlgError:
            raise NoRoll("the ball has no one place there")
        big = max(float(np.linalg.norm(a * dx[0] + b * dx[1])), float(np.linalg.norm(c * dx[2] + d * dx[3])))
        if big > r:
            dx *= r / big
        x += dx
        if big < 1e-10 * max(1.0, r):
            break
    else:
        raise NoRoll("no ball of this size rolls there")
    P, _, _, n, _, _ = A.at(x[0], x[1])
    Q = B.at(x[2], x[3])[0]
    return x, P + h * n, P, Q


class _Roll:
    def __init__(self, solid, edges, r, cut=.5, breaks=()):
        from . import features as F
        self.breaks = {_Key(v) for v in breaks}
        self.net, self.r, self.split = _Net(solid), r, cut
        self.order(edges)
        xs = {self.net.key(x[0].wrapped): x for x in F._edge_sides(solid)}
        turn = set()
        for e in self.chain:
            x = xs.get(self.net.key(e[0]))
            if x is None:
                raise NoRoll("an edge does not lie between two faces")
            turn.add(next(F._samples(x, (.5,)))[2] > 0)
        if len(turn) != 1:
            raise NoRoll("inside and outside edges in one run")
        self.out = 1.0 if turn.pop() else -1.0          # the ball's middle is this way along the outward normals: in the air of an inside corner, in the metal of an outside one
        self.measure()
        self.sides()

    # ---- the run of the edge
    def order(self, edges):
        net = self.net
        left = [net.as_edge(e.wrapped) for e in edges]
        ends = lambda e: [(k if (k := net.key(v)) not in self.breaks else object()) if v is not None else None for v in net.ends(e)]
        run = [(left.pop(0), True)]
        while left:
            tail, head = ends(run[-1][0])[run[-1][1]], ends(run[0][0])[not run[0][1]]
            for i, e in enumerate(left):
                a, b = ends(e)
                if a == tail or b == tail:
                    run.append((left.pop(i), a == tail))
                    break
                if a == head or b == head:
                    run.insert(0, (left.pop(i), b == head))
                    break
            else:
                raise NoRoll("the edges are not one run")
        self.chain = run
        at = lambda: [net.ends(self.chain[0][0])[not self.chain[0][1]]] + [net.ends(e)[1 if f else 0] for e, f in self.chain]
        self.corners = at()
        if None in self.corners:
            raise NoRoll("the edge has no corner")
        self.round = net.key(self.corners[0]) == net.key(self.corners[-1]) and net.key(self.corners[0]) not in self.breaks
        if self.round:          # once round, from the middle of the longest edge to the middle of the same edge: it stands at both ends of the run
            i = max(range(len(run)), key=lambda k: occ("GCPnts").GCPnts_AbscissaPoint.Length_s(_Curve(run[k][0]).c))
            self.chain = run[i:] + run[:i] + [run[i]]
            self.corners = at()

    def measure(self):
        """a length along the run: sigma[i] to sigma[i + 1] is edge i"""
        self.curves, self.sigma = [], [0.0]
        for e, f in self.chain:
            c = _Curve(e)
            L = occ("GCPnts").GCPnts_AbscissaPoint.Length_s(c.c)
            self.curves.append((c, f, L))
            self.sigma.append(self.sigma[-1] + L)

    def share(self, edge):
        """where the plane square to the run's first edge holds the first corner of another edge, as a share of it; None when it does not"""
        c = _Curve(edge)
        p = c.at(c.a)[0]
        f = lambda k: (lambda q: (float((p - q[0]) @ q[1]), float(np.linalg.norm(p - q[0]))))(self.along(self.sigma[1] * k))
        k = min(np.linspace(0, 1, 101), key=lambda k: f(k)[1])
        for _ in range(40):
            d = f(k)[0] / self.sigma[1]
            k += d
            if abs(d) < 1e-14:
                break
        return float(k) if 1e-6 < k < 1 - 1e-6 else None

    def along(self, s):
        """(point, way of travel, edge, its parameter) at s"""
        i = min(max(int(np.searchsorted(self.sigma, s, side="right")) - 1, 0), len(self.chain) - 1)
        c, f, L = self.curves[i]
        k = (s - self.sigma[i]) / L
        t = c.a + (c.b - c.a) * (k if f else 1 - k)
        p, v, _ = c.at(t)
        return p, _unit(v) * (1 if f else -1), i, t

    # ---- the walls
    def sides(self):
        net, R = self.net, occ("TopAbs").TopAbs_Orientation.TopAbs_REVERSED
        rows = []
        for e, f in self.chain:
            way = {}
            for i, use in net.of_edge[net.key(e)]:
                way[(use.Orientation() != R) == f] = i          # True: this face walks the edge the way the run goes
            if len(way) != 2:
                raise NoRoll("an edge does not lie between two faces")
            rows.append((way[True], way[False]))
        self.wall = {}
        self.side = (_Side(), _Side())
        for k, S in enumerate(self.side):
            for i, row in enumerate(rows):
                seam = self.seam(row[k], self.corners[i], i) if S.walls and S.walls[-1] == row[k] else None
                if not S.walls or S.walls[-1] != row[k] or seam is not None:
                    if S.walls:
                        S.cross.append((seam, self.corners[i]) if seam is not None else self.between(S.walls[-1], row[k], self.corners[i]))
                    S.walls.append(row[k])
                S.of.append(len(S.walls) - 1)
        self.finish = [{"how": "round"}] * 2 if self.round else [self.end(0, rows[0]), self.end(-1, rows[-1])]

    def seam(self, i, corner, k):
        """the edge where a closed surface (a whole drum) is sewn to itself, when one starts at this corner of the run"""
        run = {self.net.key(e) for e, _ in self.chain}
        ks = [q for q in self.net.at_corner[self.net.key(corner)] if q not in run and any(j == i for j, _ in self.net.of_edge[q])]
        if not ks:
            return None
        if len(ks) > 1 or len(self.net.of_edge[ks[0]]) != 2 or {j for j, _ in self.net.of_edge[ks[0]]} != {i}:
            raise NoRoll(f"another edge meets the run at {self.where(corner)}")
        return self.net.as_edge(ks[0])

    def w(self, i):
        if i not in self.wall:
            self.wall[i] = _Wall(self.net.faces[i])
        return self.wall[i]

    def uv(self, i, edge, t, away=None):
        """(u, v) in face i of the point of edge at its parameter t; on a seam, of its two places the one further from `away`"""
        at = [occ("BRepAdaptor").BRepAdaptor_Curve2d(e, self.net.faces[i]).Value(float(t)) for j, e in self.net.of_edge.get(self.net.key(edge), ()) if j == i]
        if not at:          # a line of _Roll.meet, which is in no face yet
            at = [occ("ShapeAnalysis").ShapeAnalysis_Surface(occ("BRep").BRep_Tool.Surface_s(self.net.faces[i])).ValueOfUV(_pnt(_Curve(edge).at(float(t))[0]), 1e-7)]
        at = [(q.X(), q.Y()) for q in at]
        return at[0] if away is None else max(at, key=lambda q: math.dist(q, away))

    def normal(self, i, edge, corner):
        ends = self.net.ends(edge)
        c = _Curve(edge)
        t = c.a if ends[0] is not None and ends[0].IsSame(corner) else c.b
        return self.w(i).at(*self.uv(i, edge, t))[3]

    def smooth(self, edge, corner, i, j):
        """do faces i and j run on into each other across this edge, at this corner and half way along"""
        c = _Curve(edge)
        mid = (c.a + c.b) / 2
        a, b = (self.w(k).at(*self.uv(k, edge, mid))[3] for k in (i, j))
        return float(np.linalg.norm(np.cross(self.normal(i, edge, corner), self.normal(j, edge, corner)))) < SMOOTH and float(np.linalg.norm(np.cross(a, b))) < SMOOTH

    def between(self, i, j, corner):
        ks = [k for k in self.net.at_corner[self.net.key(corner)] if {q for q, _ in self.net.of_edge[k]} == {i, j}]
        if len(ks) != 1 or not self.smooth(self.net.as_edge(ks[0]), corner, i, j):
            raise _Break(f"a wall breaks off in the middle of the edge at {self.where(corner)}", corner)
        return self.net.as_edge(ks[0]), corner

    def where(self, corner):
        return [round(float(v), 3) for v in _xyz(occ("BRep").BRep_Tool.Pnt_s(corner))]

    def end(self, which, row):
        """what the edge runs into: {"how": "fades"} or {"how": "face", "face": G, "K": [edge of side 0 with G, of side 1]}; walls past the end are put on the sides"""
        e, _ = self.chain[which]
        v = self.corners[which]
        a, b = row
        na, nb = self.normal(a, e, v), self.normal(b, e, v)
        if float(np.linalg.norm(np.cross(na, nb))) < SMOOTH:
            if na @ nb < 0:
                raise NoRoll("the metal runs out to a knife edge")
            return {"how": "fades"}
        fan = self.net.fan(e, v, a, b)
        walls, edges = [a] + [f for _, f in fan], [k for k, _ in fan]
        past = ([], [])
        while len(walls) > 3:          # more than one face: those that only carry a wall on are walls
            if self.smooth(edges[0], v, walls[0], walls[1]):
                past[0].append((edges.pop(0), walls[1]))
                walls.pop(0)
            elif self.smooth(edges[-1], v, walls[-1], walls[-2]):
                past[1].append((edges.pop(), walls[-2]))
                walls.pop()
            else:
                break
        if len(walls) < 3:
            raise NoRoll(f"the edge stops in the middle of a surface at {self.where(v)}")
        bare = [False, False]
        for k in (0, 1) if len(walls) > 3 else ():          # a face further on that only touches this wall, in this corner: the round goes no further than there
            n = self.at_corner(walls[-k], v)
            for j in range(1, len(walls) - 2) if k else range(len(walls) - 2, 1, -1):
                m = self.at_corner(walls[j], v)
                if n @ m > 0 and float(np.linalg.norm(np.cross(n, m))) < SMOOTH and not self.same(walls[j], walls[-k], v):
                    walls, edges = (walls[:j + 1] + [walls[-1]], edges[:j] + [None]) if k else ([walls[0]] + walls[j:], [None] + edges[j:])
                    bare[k] = True
                    break
        ends = [self.meet(walls[-2 if k else 1], (a, b)[k], v, which, k) if past[k] or bare[k] else None for k in (0, 1)]
        edges = [z or m for z, m in zip((edges[0], edges[-1]), ends)][:1] + edges[1:-1] + [edges[-1] or ends[1]]
        if edges[0] is None or edges[-1] is None:
            raise NoRoll(f"a wall breaks off at the end of the edge at {self.where(v)}")
        return {"how": "face", "faces": walls[1:-1], "K": edges, "past": past, "bare": bare, "meet": ends, "at": [v] * len(edges), "used": []}

    def at_corner(self, i, v):
        """the normal of face i in its corner v"""
        e = next(k for k in self.net.at_corner[self.net.key(v)] if any(j == i for j, _ in self.net.of_edge[k]))
        return self.normal(i, self.net.as_edge(e), v)

    def same(self, i, j, v):
        """are faces i and j two parts of one surface, near their corner v"""
        W, p = (self.w(i), self.w(j)), _xyz(occ("BRep").BRep_Tool.Pnt_s(v))
        uv = [occ("ShapeAnalysis").ShapeAnalysis_Surface(occ("BRep").BRep_Tool.Surface_s(self.net.faces[q])).ValueOfUV(_pnt(p), 1e-7).Coord() for q in (i, j)]
        _, a, b, *_ = W[0].at(*uv[0])
        return all(abs(W[1].foot(W[0].at(*W[0].foot(p + .3 * self.r * _unit(d), uv[0])[0])[0], uv[1])[1]) < 1e-7 for d in (a, b, a + b, a - b))

    def meet(self, g, w, v, which, k):
        """the line in which faces g and w, which share this corner but no edge, meet when g is carried on: from the corner into w, as an edge; None when there is none"""
        s = self.sigma[0] if which == 0 else self.sigma[-1]
        p, t, _, _ = self.along(s)
        G, W = self.w(g), self.w(w)
        uv = [list(occ("ShapeAnalysis").ShapeAnalysis_Surface(occ("BRep").BRep_Tool.Surface_s(self.net.faces[i])).ValueOfUV(_pnt(p), 1e-7).Coord()) for i in (g, w)]
        n, m = G.at(*uv[0])[3], W.at(*uv[1])[3]
        into = _unit(np.cross(m, t)) * (1 if k == 0 else -1)
        d = np.cross(n, m)
        h = .05 * self.r

        def on(q, at):
            """q brought onto both faces"""
            x, y = list(at[0]), list(at[1])
            for _ in range(60):
                q0 = q
                x, _ = G.foot(q, x)
                q = G.at(*x)[0]
                y, _ = W.foot(q, y)
                q = W.at(*y)[0]
                if float(np.linalg.norm(q - q0)) < 1e-12:
                    break
            return q, [x, y], abs(G.foot(q, x)[1])
        if float(np.linalg.norm(d)) < SMOOTH:          # they only touch: along the way in which they bend alike
            way = [into * math.cos(a) + np.cross(m, into) * math.sin(a) for a in np.linspace(-math.pi / 2, math.pi / 2, 73)]
            off = lambda z: abs(G.foot(p + h * z, uv[0])[1] * (n @ m) - W.foot(p + h * z, uv[1])[1])
            i = min(range(73), key=lambda q: off(way[q]))
            a0, step = -math.pi / 2 + i * math.pi / 72, math.pi / 72
            for _ in range(40):
                step /= 2
                a0 = min((a0 - step, a0, a0 + step), key=lambda a: off(into * math.cos(a) + np.cross(m, into) * math.sin(a)))
            d = into * math.cos(a0) + np.cross(m, into) * math.sin(a0)
            if off(d) > 1e-7:
                return None
            d = into if float(np.linalg.norm(d - into)) < 1e-4 else d
            P = [p + d * 3 * self.r * q / 12 for q in range(13)]
            if any(abs(G.foot(q, uv[0])[1]) > 1e-7 or abs(W.foot(q, uv[1])[1]) > 1e-7 for q in P):
                return None
        else:
            d = _unit(d) * (1 if d @ into > 0 else -1)
            P, at, step = [p], uv, self.r / 4
            for _ in range(12):
                q, at, off = on(P[-1] + d * step, at)
                if off > 1e-8 or float(np.linalg.norm(q - P[-1])) < step / 4:
                    return None
                d = _unit(q - P[-1])
                P.append(q)
        P = np.array(P)
        g, a, b = _curve(np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]), P)
        end = occ("TopoDS").TopoDS_Vertex()
        B = occ("BRep").BRep_Builder()
        B.MakeVertex(end, _pnt(P[-1]), 1e-7)
        T = occ("TopAbs").TopAbs_Orientation
        e = occ("TopoDS").TopoDS_Edge()
        B.MakeEdge(e, g, 1e-7)
        B.Add(e, v.Oriented(T.TopAbs_FORWARD))
        B.Add(e, end.Oriented(T.TopAbs_REVERSED))
        B.Range(e, a, b)
        return e

    # ---- the ball at one station
    def ball(self, s, ia, ib, x):
        """(x = (u, v) on both walls, middle) of the ball that touches walls ia and ib in the plane square to the edge at s, near x"""
        p, t, _, _ = self.along(s)
        return _settle(self.w(ia), self.w(ib), self.out * self.r, p, t, x)

    def begin(self, i):
        """the ball half way along edge i (on a closed run: at its cut), found from the edge itself"""
        s = self.sigma[i] + (self.sigma[i + 1] - self.sigma[i]) * (self.split if self.round else .5)
        p, t, _, q = self.along(s)
        ia, ib = (S.walls[S.of[i]] for S in self.side)
        x, n = [], []
        for f in (ia, ib):
            uv = self.uv(f, self.chain[i][0], q)
            n.append(self.w(f).at(*uv)[3])
            x += uv
        phi = math.pi - math.acos(max(-1.0, min(1.0, float(n[0] @ n[1]))))
        for k, f in enumerate((ia, ib)):
            d = np.cross(n[k], t) * (1 if k == 0 else -1)          # into the face: it lies to the left of the edge it walks along
            x[2 * k:2 * k + 2] = _step(self.w(f), x[2 * k:2 * k + 2], d, self.r / math.tan(phi / 2))
        return s, self.ball(s, ia, ib, x)


def _step(W, uv, d, far):
    """(u, v) of about the point `far` along d from uv"""
    _, a, b, _, _, _ = W.at(*uv)
    return list(np.array(uv) + np.linalg.lstsq(np.column_stack([a, b]), _unit(d) * far, rcond=None)[0])


def ball_at(x, r, t):
    """(middle, the point of the ball nearest the old edge) of the ball in the corner of x = (edge, side, side) as features._edge_sides gives it, at the share t of the edge's own parameter"""
    from . import features as F
    c = _Curve(x[0].wrapped)
    q = c.a + (c.b - c.a) * t
    p, v, _ = c.at(q)
    v = _unit(v)
    out = 1.0 if next(F._samples(x, (t,)))[2] > 0 else -1.0
    W, uv, n, d = [], [], [], []
    for s in x[1:]:
        W.append(_Wall(s.face))
        z = s.c2.Value(q)
        uv.append((z.X(), z.Y()))
        m, into = s.at(q, tuple(v))
        n.append(np.array(m))
        d.append(np.array(into))
    phi = math.pi - math.acos(max(-1.0, min(1.0, float(n[0] @ n[1]))))
    x0 = [w for W_, a, b in zip(W, uv, d) for w in _step(W_, a, b, r / math.tan(phi / 2))]
    _, C, P, Q = _settle(*W, out * r, p, v, x0)
    return C, C + r * _unit(_unit(P - C) + _unit(Q - C))


class _Crossing:
    """on which side of an edge the touching point is, as it runs over the wall"""

    def __init__(self, roll, wall, edge, corner):
        self.c, self.roll, self.i = _Curve(edge), roll, wall
        ends = roll.net.ends(edge)
        self.t0 = self.t = self.c.a if ends[0] is not None and ends[0].IsSame(corner) else self.c.b
        self.edge, self.corner = edge, corner

    def side(self, x, P):
        uv = x[:2] if self.roll.now[0] == self.i else x[2:]
        self.t = self.c.near(P, self.t)
        if self.c.kind == "Circle":          # counted from the corner, not a turn further round
            self.t -= 2 * math.pi * round((self.t - self.t0) / (2 * math.pi))
        p, v, _ = self.c.at(self.t)
        self.far = float(np.linalg.norm(P - p)) > 3 * (self.roll.step + self.roll.r)          # the other side of a drum, where the sign changes too
        return float(np.cross(P - p, _unit(v)) @ self.roll.w(self.i).at(*uv)[3])


def _root(f, a, fa, b, fb):
    """where f is 0 between a and b (Illinois)"""
    for _ in range(80):
        m = b - fb * (b - a) / (fb - fa)
        fm = f(m)
        if abs(fm) < 1e-12 or abs(b - a) < 1e-13:
            return m
        if fm * fb < 0:
            a, fa = b, fb
        else:
            fa /= 2
        b, fb = m, fm
    return m


# ------------------------------------------------------------------------------------------------ the pieces between two changes of wall
class _Piece:
    def __init__(self, walls, k):
        self.walls, self.k = walls, k          # the two walls, and how many each side is along
        self.rows = {}          # s -> (x, middle, touch on side 0, touch on side 1)
        self.lo = self.hi = None          # {"s": [s of side 0, s of side 1], "how": ...}


def _travel(R):
    """the pieces, in order along the run"""
    i = 0 if R.round else max(range(len(R.chain)), key=lambda q: R.curves[q][2])
    s0, first = R.begin(i)
    k0 = [S.of[i] for S in R.side]
    R.step = min(R.r / 2, max(R.sigma[-1] / 24, R.r / 8))
    mid = _Piece([S.walls[k] for S, k in zip(R.side, k0)], list(k0))
    mid.rows[s0] = first
    out = [mid]
    for way in (1,) if R.round else (1, -1):
        piece, s, row = mid, s0, first
        fin = R.finish[0 if way < 0 else -1]
        stop = R.sigma[0] if way < 0 else R.sigma[-1]
        while True:
            watch = []
            for k, S in enumerate(R.side):
                q = piece.k[k]
                last = (q <= 0) if way < 0 else (q >= len(S.walls) - 1)
                if not last:
                    watch.append((k, "wall", _Crossing(R, piece.walls[k], *S.cross[q - 1 if way < 0 else q]), (S.walls[q + way], q + way)))
                elif fin["how"] == "face":
                    past = fin["past"][k]
                    n = piece.k[k] - (len(S.walls) - 1) if way > 0 else -piece.k[k]
                    if n < len(past):
                        watch.append((k, "wall", _Crossing(R, piece.walls[k], past[n][0], R.corners[0 if way < 0 else -1]), (past[n][1], q + way)))
                    elif not fin["bare"][k]:
                        watch.append((k, "end", _Crossing(R, piece.walls[k], fin["K"][-k], R.corners[0 if way < 0 else -1]), None))
                    if n == 0 and fin["meet"][k] is not None:
                        watch.append((k, "touch", _Crossing(R, piece.walls[k], fin["meet"][k], R.corners[0 if way < 0 else -1]), None))
            if fin["how"] == "fades" and not watch:
                _fade(R, piece, s, row, way, stop)
                break
            if fin["how"] == "round":
                stop = R.sigma[-2] + s0
            s, row, hits = _until(R, piece, s, row, way, stop, watch, fin)
            if hits is None:          # fades out with walls still to come
                break
            if hits in ("round", "end"):
                break
            nxt_walls, nxt_k = list(piece.walls), list(piece.k)
            for k, _, c, (w, q) in hits:
                nxt_walls[k], nxt_k[k] = w, q
            node = {"s": [s, s], "how": "on", "row": row, "cross": [(k, c.edge, c.corner, c.t) for k, _, c, _ in hits]}
            new = _Piece(nxt_walls, nxt_k)
            x = list(row[0])
            for k, _, c, (w, q) in hits:
                same = w == piece.walls[k]          # across a seam: the same surface, one turn on
                x[2 * k], x[2 * k + 1] = R.uv(w, c.edge, c.t, row[0][2 * k:2 * k + 2] if same else None)
            row = R.ball(s, *new.walls, x)
            new.rows[s] = row
            if way > 0:
                piece.hi = node
                new.lo = node
                out.append(new)
            else:
                piece.lo = node
                new.hi = node
                out.insert(0, new)
            piece = new
    if R.round:
        a, b, name = out[0], out[-1], object()
        if a is b:          # two halves, so that no face closes on itself
            m = min(a.rows, key=lambda q: abs(q - s0 - (stop - s0) * R.split))
            b = _Piece(list(a.walls), list(a.k))
            b.rows = {q: z for q, z in a.rows.items() if q >= m}
            a.rows = {q: z for q, z in a.rows.items() if q <= m}
            a.hi = b.lo = {"s": [m, m], "how": "on", "row": a.rows[m], "cross": []}
            out.append(b)
        a.lo = {"s": [s0, s0], "how": "on", "row": first, "cross": [], "name": name}
        b.hi = {"s": [stop, stop], "how": "on", "row": b.rows[max(b.rows)], "cross": [], "name": name}
    return out


def _fade(R, piece, s, row, way, stop):
    """on to the corner where the two walls are one: both lines of touch end there"""
    while True:
        rest = abs(stop - s)
        if rest < 2e-3 * R.r:
            break
        s2 = s + way * min(R.step, rest / 2)
        row = R.ball(s2, *piece.walls, _ahead(piece, s2, row, way))
        s = s2
        piece.rows[s] = row
        if rest < 4e-3 * R.r:
            break
    v = R.corners[0 if way < 0 else -1]
    setattr(piece, "lo" if way < 0 else "hi", {"s": [stop, stop], "how": "fades", "corner": v})


def _ahead(piece, s, row, way):
    """a guess at x for station s from the last two"""
    near = sorted(piece.rows, key=lambda q: abs(q - s))[:2]
    if len(near) < 2 or abs(near[0] - near[1]) < 1e-9:
        return row[0]
    a, b = near
    xa, xb = piece.rows[a][0], piece.rows[b][0]
    k = (s - a) / (a - b)
    return xa + (xa - xb) * k if abs(k) < 3 else xa


TIE = 1e-7


def _until(R, piece, s, row, way, stop, watch, fin):
    """roll on until the ball touches an edge it has to change at, or has met the last face on both sides: (s, row, the watches that struck)"""
    R.now = piece.walls
    val = [w[2].side(row[0], row[2 + w[0]]) for w in watch]
    done = {}
    far = stop if fin["how"] == "round" else stop + way * (4 * R.r + 2 * R.step)
    while (far - s) * way > 0:
        if fin["how"] == "fades" and (stop - s) * way < R.step:
            raise NoRoll("a wall changes just where the round fades out")
        s2 = s + way * R.step
        if fin["how"] == "round" and s2 > stop - R.step / 4:
            s2 = stop
        row2 = R.ball(s2, *piece.walls, _ahead(piece, s2, row, way))
        hits = []
        for j, w in enumerate(watch):
            if w[0] in {watch[i][0] for i in done}:
                continue
            v2 = w[2].side(row2[0], row2[2 + w[0]])
            if abs(val[j]) < 1e-10 and len(piece.rows) > 1:
                hits.append((s, j))
            elif val[j] * v2 <= 0 and val[j] != 0 and not w[2].far:
                def f(q, c=w[2], k=w[0]):
                    z = R.ball(q, *piece.walls, _ahead(piece, q, row, way))
                    return c.side(z[0], z[2 + k])
                hits.append((_root(f, s, val[j], s2, v2), j))
            else:
                val[j] = v2
        hits.sort(key=lambda h: h[0] * way)
        hits = [h for h in hits if watch[h[1]][1] != "touch" or _ahead_of(R, piece, row, way, watch[h[1]], h[0])]
        for h in [h for h in hits if watch[h[1]][1] == "touch"]:          # of two lines met on one side, the first; of two in one place, the edge that is there already
            if any(o is not h and watch[o[1]][0] == watch[h[1]][0] and (o[0] - h[0]) * way < TIE for o in hits):
                hits.remove(h)
            else:
                hits = [o for o in hits if o is h or watch[o[1]][0] != watch[h[1]][0]]
        if hits:
            kind = {j: "end" if watch[j][1] in ("end", "touch") or _deeper(R, piece, row, way, watch[j], q, fin) else "wall" for q, j in hits}
            walls, ends = ([h for h in hits if kind[h[1]] == z] for z in ("wall", "end"))
            first = hits[0]
            if kind[first[1]] == "wall" and not done:
                same = [h for h in walls if abs(h[0] - first[0]) < TIE]
                q = first[0]
                z = R.ball(q, *piece.walls, _ahead(piece, q, row, way))
                for _, j in same:
                    watch[j][2].side(z[0], z[2 + watch[j][0]])
                piece.rows[q] = z
                return q, z, [watch[j] for _, j in same]
            if walls and (done or walls[0][0] * way < max(h[0] * way for h in hits)):
                raise NoRoll("a wall changes while the round runs out")
            turned = False
            for q, j in ends:
                z = R.ball(q, *piece.walls, _ahead(piece, q, row, way))
                watch[j][2].side(z[0], z[2 + watch[j][0]])
                while watch[j][1] == "end" and (on := _next_end(R, piece, watch[j], fin)):
                    watch[j] = on
                    back = _back(R, piece, on, q, z, way)          # where the two edges bend away from each other the line of touch has crossed the next one already
                    if back is None:
                        turned = True
                        break
                    q, z = back
                if turned:
                    val[j] = watch[j][2].side(row[0], row[2 + watch[j][0]])
                    break
                done[j] = (q, z, watch[j][2].t)
            if turned:
                done = {j: d for j, d in done.items() if (d[0] - s) * way <= 0}
                continue
        piece.rows[s2] = row2
        s, row = s2, row2
        if len(done) == 2 and {watch[j][0] for j in done} == {0, 1}:
            a, b = (next((*done[j], watch[j]) for j in done if watch[j][0] == k) for k in (0, 1))
            for q, z, _, _ in (a, b):
                piece.rows[q] = z
            node = {"s": [a[0], b[0]], "how": "face", "faces": fin["faces"], "K": fin["K"], "t": [a[2], b[2]], "rows": [a[1], b[1]], "corner": R.corners[0 if way < 0 else -1], "at": fin["at"], "used": fin["used"]}
            over = [k for k, w in enumerate((a[3], b[3])) if w[1] == "wall"]
            if len(over) > 1:
                raise NoRoll("walls change on both sides while the round runs out")
            node["touch"] = [(k, w[2].edge, (a, b)[k][2], fin["faces"][-1 if k else 0], piece.walls[k]) for k, w in enumerate((a[3], b[3])) if w[1] == "touch"]
            for k, *_ in node["touch"]:
                node["t"][k] = None
            for k in over:
                w = (a, b)[k][3]
                node["t"][k] = None
                node["deeper"] = (k, w[2].edge, (a, b)[k][2], w[3][0], fin["faces"][-1 if k else 0])
            setattr(piece, "lo" if way < 0 else "hi", node)
            return s, row, "end"
    if fin["how"] == "round":
        return s, row, "round"
    raise NoRoll("the round never meets the face at its end")


def _next_end(R, piece, w, fin):
    """the watch on the wall's next edge, when the line of touch left the wall past the far end of this one: the round then also meets the face behind that next edge"""
    c, k = w[2], w[0]
    far = c.c.b if c.t0 == c.c.a else c.c.a
    if (c.t - far) * (far - c.t0) <= 1e-9 * abs(far - c.t0):
        return None
    net, wall = R.net, piece.walls[k]
    v = next((q for q in net.ends(c.edge) if q is not None and not q.IsSame(c.corner)), None)
    at = {} if v is None else net.at_corner.get(net.key(v), {})
    nxt = [q for q in at if q != net.key(c.edge) and any(i == wall for i, _ in net.of_edge[q])]
    if len(nxt) != 1:
        raise NoRoll("the round is wider than a face beside it")
    G, H = fin["faces"][-1 if k else 0], net.other(nxt[0], wall)
    mid = [q for q in at if {i for i, _ in net.of_edge[q]} == {G, H}]
    if H in fin["faces"] or len(mid) != 1 or len(fin["used"]) > 6:
        raise NoRoll("the round meets too many faces at its end")
    i = -1 if k else 0
    e, m = net.as_edge(nxt[0]), net.as_edge(mid[0])
    fin["used"].append(net.key(c.edge))
    fin["K"][i], fin["at"][i] = m, v
    fin["K"].insert(len(fin["K"]) if k else 0, e)
    fin["at"].insert(len(fin["at"]) if k else 0, v)
    fin["faces"].insert(len(fin["faces"]) if k else 0, H)
    return k, "end", _Crossing(R, wall, e, v), None


def _back(R, piece, w, q, z, way):
    """(station, row) where the line of touch crossed this edge before station q; None when it has not"""
    def f(x, near):
        y = R.ball(x, *piece.walls, _ahead(piece, x, near, way))
        return w[2].side(y[0], y[2 + w[0]]), y
    b, vb, yb = q, w[2].side(z[0], z[2 + w[0]]), z
    for a in sorted((x for x in piece.rows if (q - x) * way > 1e-9), key=lambda x: -x * way):
        ya = piece.rows[a]
        va = w[2].side(ya[0], ya[2 + w[0]])
        if w[2].far:
            return None
        if va * vb <= 0:
            x = _root(lambda x: f(x, ya)[0], a, va, b, vb)
            return x, f(x, ya)[1]
        b, vb = a, va
    return None


def _ahead_of(R, piece, row, way, w, q):
    """is the line met on this side of the corner it starts from (and not on its own extension backwards)"""
    z = R.ball(q, *piece.walls, _ahead(piece, q, row, way))
    w[2].side(z[0], z[2 + w[0]])
    return w[2].t > w[2].t0 + 1e-9


def _deeper(R, piece, row, way, w, q, fin):
    """the face at the end begins just where this wall is carried on by the next one: then the round stops there too, against that face made deeper by what the round takes away"""
    if fin["how"] != "face" or not w[2].corner.IsSame(R.corners[0 if way < 0 else -1]):
        return False
    k = w[0]
    G, K = fin["faces"][-1 if k else 0], fin["K"][-1 if k else 0]
    z = R.ball(q, *piece.walls, _ahead(piece, q, row, way))
    return abs(R.w(G).foot(z[2 + k], R.uv(G, K, _Crossing(R, G, K, w[2].corner).t0))[1]) < 1e-6


# ------------------------------------------------------------------------------------------------ curves and surfaces through what was found
def _fit_line(P):
    d = P[-1] - P[0]
    L = math.sqrt(float(d @ d))
    if L < 1e-9:
        return None
    d = d / L
    off = P - P[0] - np.outer((P - P[0]) @ d, d)
    return d if float(np.abs(off).max()) < 1e-7 else None


def _fit_circle(P):
    """(middle, axis, radius) of the circle through the points, its axis so that they run anticlockwise"""
    a, b, c = P[0], P[len(P) // 2], P[-1]
    n = np.cross(b - a, c - a)
    L = math.sqrt(float(n @ n))
    if L < 1e-9 * max(1e-3, float((c - a) @ (c - a))):
        return None
    n = n / L
    M = np.array([b - a, c - a, n])
    o = np.linalg.solve(M, [(b @ b - a @ a) / 2, (c @ c - a @ a) / 2, n @ a])
    R = math.sqrt(float((a - o) @ (a - o)))
    if R > 1e5 or np.abs(np.linalg.norm(P - o, axis=1) - R).max() > 1e-7 or np.abs((P - o) @ n).max() > 1e-7:
        return None
    return o, n, R


def _bspline(S, P):
    """cubic through P at parameters S"""
    from scipy.interpolate import make_interp_spline
    k = min(3, len(S) - 1)
    b = make_interp_spline(S, P, k=k)
    kn, mu = np.unique(b.t, return_counts=True)
    return b, kn, mu, k


def _array(what, *size):
    """the kernel's own arrays; OpenCascade 8 keeps them all in one module under other names"""
    dim, kind = len(size) // 2, {"Pnt": ("TColgp", "Pnt", "gp_Pnt"), "Real": ("TColStd", "Real", "double"), "Integer": ("TColStd", "Integer", "int")}[what]
    old = getattr(occ(kind[0]), f"{kind[0]}_Array{dim}Of{kind[1]}", None)
    return (old or getattr(occ("collections"), f"Array{dim}_{kind[2]}"))(*size)


def _arr(what, v):
    a = _array(what, 1, len(v))
    for i, q in enumerate(v):
        a.SetValue(i + 1, float(q) if what == "Real" else int(q))
    return a


def _clean(S, P):
    """stations at least 1e-5 apart, the two ends kept"""
    keep = [0]
    for i in range(1, len(S)):
        if S[i] - S[keep[-1]] > 1e-4 * max(1e-2, S[-1] - S[0]):
            keep.append(i)
    if keep[-1] != len(S) - 1:
        keep[-1] = len(S) - 1
    if keep[0] != 0:
        keep.insert(0, 0)
    return np.array(S)[keep], np.array(P)[keep]


def _curve(S, P):
    """(Geom curve, first parameter, last parameter) through points P"""
    gp, G = occ("gp"), occ("Geom")
    S, P = np.array(S, float), np.array(P, float)
    d = _fit_line(P)
    if d is not None:
        return G.Geom_Line(_pnt(P[0]), _dir(d)), 0.0, float(np.linalg.norm(P[-1] - P[0]))
    c = _fit_circle(P) if len(P) > 3 else None
    if c:
        o, n, R = c
        x, e = _unit(P[0] - o), P[-1] - o
        a = math.atan2(float(np.cross(x, e) @ n), float(x @ e)) % (2 * math.pi)
        return G.Geom_Circle(gp.gp_Ax2(_pnt(o), _dir(n), _dir(x)), R), 0.0, a
    S, P = _clean(S, P)
    b, kn, mu, k = _bspline(S, P)
    A = _array("Pnt", 1, len(b.c))
    for i, q in enumerate(b.c):
        A.SetValue(i + 1, _pnt(q))
    return G.Geom_BSplineCurve(A, _arr("Real", kn), _arr("Integer", mu), k), float(S[0]), float(S[-1])


def _frames(R, piece):
    """S, middles, e1 (towards the old edge), e2 (from side 0 to side 1), half the angle of the round, at every station; at a fading end the frame is carried on from its neighbours"""
    S = sorted(piece.rows)
    C = np.array([piece.rows[s][1] for s in S])
    m0 = np.array([_unit(piece.rows[s][2] - piece.rows[s][1]) for s in S])
    m1 = np.array([_unit(piece.rows[s][3] - piece.rows[s][1]) for s in S])
    e1 = m0 + m1
    e1 /= np.linalg.norm(e1, axis=1)[:, None]
    e2 = m1 - m0
    half = np.arcsin(np.clip(np.linalg.norm(e2, axis=1) / 2, 0, 1))
    e2 /= np.linalg.norm(e2, axis=1)[:, None]
    for end, way in ((piece.lo, -1), (piece.hi, 1)):
        if end["how"] != "fades":
            continue
        v = _xyz(occ("BRep").BRep_Tool.Pnt_s(end["corner"]))
        e, _ = R.chain[0 if way < 0 else -1]
        n = R.normal(piece.walls[0], e, end["corner"])
        at = end["s"][0]
        idx = list(range(4)) if way < 0 else list(range(len(S) - 4, len(S)))
        s4 = np.array([S[i] for i in idx])
        w = [np.prod([(at - s4[j]) / (s4[i] - s4[j]) for j in range(4) if j != i]) for i in range(4)]
        f1 = -R.out * n
        f2 = sum(k * e2[i] for k, i in zip(w, idx))
        f2 = _unit(f2 - f1 * (f2 @ f1))
        row = (v + R.out * R.r * n, f1, f2, 0.0)
        put = (lambda A, q: np.concatenate([[q], A]) if way < 0 else np.concatenate([A, [q]]))
        C, e1, e2, half, S = put(C, row[0]), put(e1, row[1]), put(e2, row[2]), put(half, 0.0), ([at] + S if way < 0 else S + [at])
    return np.array(S), C, e1, e2, half


def _surface(R, S, C, e1, e2, half):
    """(Geom surface of the round, exact?)"""
    gp, G, r = occ("gp"), occ("Geom"), R.r
    mid = len(S) // 2
    d = _fit_line(C)
    if d is not None and np.abs(e1 - e1[0]).max() < 1e-7 and abs(e1[0] @ d) < 1e-8:
        return G.Geom_CylindricalSurface(gp.gp_Ax3(_pnt(C[0]), _dir(d), _dir(-e1[0])), r)
    if np.linalg.norm(C - C[0], axis=1).max() < 1e-7:          # the ball turns on the spot: a corner of its own radius
        z = e2[mid]
        return G.Geom_SphericalSurface(gp.gp_Ax3(_pnt(C[0]), _dir(z), _dir(-e1[mid])), r)
    c = _fit_circle(C) if len(C) > 3 else None
    if c:
        o, n, Rm = c
        flat = np.abs(np.einsum("ij,ij->i", np.cross(e1, e2), np.cross(np.tile(n, (len(C), 1)), (C - o) / Rm))).min()
        if flat > 1 - 1e-7 and Rm > r * (1 + 1e-6):
            return G.Geom_ToroidalSurface(gp.gp_Ax3(_pnt(o), _dir(n), _dir(o - C[mid])), Rm, r)
    # a strip of fixed angle either side of e1, so that it stays a good surface where the round itself narrows to nothing
    wide = min(float(half.max()) * 1.1 + .1, 1.55)
    if half.max() > 1.5:
        raise NoRoll("the two walls stand nearly against each other")
    ks = [-wide, 0.0, wide] if wide > .6 else [-wide, wide]
    poles, weights, dh = [], [], (ks[1] - ks[0]) / 2
    for i, a in enumerate(ks):
        poles.append((math.cos(a), math.sin(a)))
        weights.append(1.0)
        if i + 1 < len(ks):
            poles.append((math.cos(a + dh) / math.cos(dh), math.sin(a + dh) / math.cos(dh)))
            weights.append(math.cos(dh))
    S2, D = _clean(S, np.hstack([C, e1, e2]))
    b, kn, mu, k = _bspline(S2, D)
    A, W = _array("Pnt", 1, len(poles), 1, len(b.c)), _array("Real", 1, len(poles), 1, len(b.c))
    for j, q in enumerate(b.c):
        for i, ((x, y), w) in enumerate(zip(poles, weights)):
            A.SetValue(i + 1, j + 1, _pnt(q[:3] + r * (x * q[3:6] + y * q[6:])))
            W.SetValue(i + 1, j + 1, w)
    return G.Geom_BSplineSurface(A, W, _arr("Real", ks), _arr("Real", kn),
                                 _arr("Integer", [3] + [2] * (len(ks) - 2) + [3]), _arr("Integer", mu), 2, k, False, False)


def _dense(R, piece):
    """stations added until a cubic through them is good to FIT_MM half way between"""
    lo, hi = min(piece.rows), max(piece.rows)
    for _ in range(7):
        S, C, e1, e2, half = _frames(R, piece)
        if _fit_line(C) is not None or _fit_circle(C) is not None:
            if len([s for s in S if lo <= s <= hi]) >= 7:
                break
            bad = [(a + b) / 2 for a, b in zip(S, S[1:]) if lo <= (a + b) / 2 <= hi]
        else:
            S2, D = _clean(S, np.hstack([C, e1, e2]))
            b = _bspline(S2, D)[0]
            bad = []
            for a, c in zip(S2, S2[1:]):
                q = (a + c) / 2
                if not lo <= q <= hi or c - a < 1e-3 * R.r:
                    continue
                x = R.ball(q, *piece.walls, _ahead(piece, q, piece.rows[min(piece.rows, key=lambda z: abs(z - q))], 1))
                z = b(q)
                m0, m1 = _unit(x[2] - x[1]), _unit(x[3] - x[1])
                if float(np.linalg.norm(z[:3] - x[1])) + R.r * float(np.linalg.norm(z[3:6] - _unit(m0 + m1))) > FIT_MM:
                    bad.append(q)
        if not bad:
            break
        for q in bad:
            piece.rows[q] = R.ball(q, *piece.walls, _ahead(piece, q, piece.rows[min(piece.rows, key=lambda z: abs(z - q))], 1))
    return _frames(R, piece)


def _on_round(R, piece, s, k, x):
    """(row, point) of the round at station s, the share k of the way from side 0 to side 1"""
    row = R.ball(s, *piece.walls, x)
    a, b = _unit(row[2] - row[1]), _unit(row[3] - row[1])
    w = math.acos(max(-1.0, min(1.0, float(a @ b))))
    return row, row[1] + R.r * (math.sin((1 - k) * w) * a + math.sin(k * w) * b) / math.sin(w)


def _end_curves(R, piece, end):
    """[(face, run, points, [edge, its parameter] where it goes over to the next face or None)], from side 0 to side 1: where the round meets the faces at its end"""
    marks = [(end["s"][0], 0.0, end["rows"][0], end["rows"][0][2], None)]
    at = end.get("at") or [end["corner"]] * len(end["K"])
    for e, v0 in zip(end["K"][1:-1], at[1:-1]):
        c = _Crossing(R, end["faces"][0], e, v0)
        s, k, t, h = sum(end["s"]) / 2, .5, c.t0, 1e-6 * max(1.0, R.r)
        x = end["rows"][0][0] * .5 + end["rows"][1][0] * .5
        for _ in range(60):
            row, p = _on_round(R, piece, s, k, x)
            q, v, _ = c.c.at(t)
            f = p - q
            if float(np.linalg.norm(f)) < 1e-10:
                break
            J = np.column_stack([(_on_round(R, piece, s + h, k, row[0])[1] - p) / h, (_on_round(R, piece, s, k + 1e-6, row[0])[1] - p) / 1e-6, -v])
            d = np.linalg.lstsq(J, -f, rcond=None)[0]
            m = max(abs(d[0]) / R.r, abs(d[1]) / .5, abs(d[2]) * float(np.linalg.norm(v)) / R.r)
            d = d / max(1.0, 2 * m)
            s, k, t, x = s + d[0], k + d[1], t + d[2], row[0]
        else:
            raise NoRoll("the round misses the edge between the faces at its end")
        if not marks[-1][1] < k < 1:
            raise NoRoll("the round meets the faces at its end in another order")
        marks.append((s, k, row, p, (e, t, v0)))
    marks.append((end["s"][1], 1.0, end["rows"][1], end["rows"][1][3], None))
    return [(g, *_end_curve(R, piece, end, g, end["K"][i:i + 2], at[i:i + 2], a, b), b[4]) for i, (g, a, b) in enumerate(zip(end["faces"], marks, marks[1:]))]


def _end_curve(R, piece, end, g, K, at, m0, m1):
    G, n = R.w(g), 24
    lam = (1 - np.cos(np.linspace(0, math.pi, n + 1))) / 2 * (m1[1] - m0[1]) + m0[1]
    span, h = max(abs(m1[0] - m0[0]), 1e-3 * R.r), 1e-6 * max(1.0, R.r)

    def slope(s, k, x, uv, d):
        return (G.foot(_on_round(R, piece, s + h, k, x)[1], uv)[1] - d) / h
    uvs, steep = [], []
    for e, v, m in zip(K, at, (m0, m1)):
        uvs.append(G.foot(m[3], R.uv(g, e, _Crossing(R, g, e, v).t0)))
        steep.append(abs(slope(m[0], m[1], m[2][0], *uvs[-1])))
    a = 0 if steep[0] >= steep[1] else 1          # from the side where the round meets the face more squarely: at the other the two may only touch, and a search that starts there goes astray
    first, last = (m0, m1) if a == 0 else (m1, m0)
    x, uv, ss, ks, pts = first[2][0], uvs[a][0], [first[0]], [first[1]], [first[3]]
    for k in (lam[1:-1] if a == 0 else lam[-2:0:-1]):
        q = ss[-1] if len(ss) < 2 else ss[-1] + (ss[-1] - ss[-2]) * (k - ks[-1]) / (ks[-1] - ks[-2])
        for _ in range(40):
            row, p = _on_round(R, piece, q, k, x)
            uv2, d = G.foot(p, uv)
            if abs(d) < 1e-10:
                break
            m = slope(q, k, row[0], uv2, d)
            if abs(m) < 1e-9:
                raise NoRoll("the round grazes the face at its end")
            q += max(-.1 * span, min(.1 * span, -d / m))
            if abs(d / m) < 1e-11:
                break
        else:
            raise NoRoll("the round does not meet the face at its end")
        x, uv = row[0], uv2
        pts.append(p)
        ss.append(q)
        ks.append(k)
        piece.rows.setdefault(q, row)
    pts.append(last[3])
    P = np.array(pts if a == 0 else pts[::-1])
    steps = np.linalg.norm(np.diff(P, axis=0), axis=1)
    if steps.max() > 6 * (steps.sum() + R.r) / n:          # it jumped to another place where the two meet
        raise NoRoll("the round meets the face at its end in more than one place")
    return np.concatenate([[0], np.cumsum(steps)]), P


# ------------------------------------------------------------------------------------------------ putting the faces together
class _Maker:
    def __init__(self, R):
        self.R, self.net = R, R.net
        self.B = occ("BRep").BRep_Builder()
        self.split, self.half = {}, {}          # an edge in two halves, and which of them stays with the wall; a half -> its edge
        self.cut, self.whole, self.off = {}, set(), set()          # shortened edges; edges used up; (edge, face) used up in that face only
        X = occ("BRep").BRep_Tool.Pnt_s
        self.old = [k.s for k in self.net.at_corner]
        self.pts = np.array([_xyz(X(v)) for v in self.old])

    def vertex(self, p):
        """the corner at p: one the solid has already, or a new one"""
        d = np.linalg.norm(self.pts - p, axis=1)
        if d.min() < 1e-6:
            return self.old[int(d.argmin())]
        v = occ("TopoDS").TopoDS_Vertex()
        self.B.MakeVertex(v, _pnt(p), 1e-7)
        self.old.append(v)
        self.pts = np.vstack([self.pts, p])
        return v

    def edge(self, S, P, v0, v1):
        T = occ("TopAbs").TopAbs_Orientation
        g, a, b = _curve(S, P)
        e = occ("TopoDS").TopoDS_Edge()
        self.B.MakeEdge(e, g, 1e-7)
        self.B.Add(e, v0.Oriented(T.TopAbs_FORWARD))
        self.B.Add(e, v1.Oriented(T.TopAbs_REVERSED))
        self.B.Range(e, a, b)
        self.B.SameParameter(e, False)          # measured, and set right, once all its lines in the faces are there
        self.B.SameRange(e, False)
        return e

    def shorten(self, edge, corner, t, v):
        """this edge now ends at parameter t, in corner v, where it ended in `corner`"""
        k = self.net.key(edge)
        ends = self.net.ends(edge)
        first = ends[0] is not None and ends[0].IsSame(corner)
        if first and ends[1] is not None and ends[1].IsSame(corner):
            raise NoRoll("a closed edge ends where the round ends")
        if any(q is not None and q.IsSame(v) for q in ends):
            if v.IsSame(corner):
                raise NoRoll("the round takes nothing off an edge at its end")
            self.whole.add(k)          # all the way to its other end
            return
        row = self.cut.setdefault(k, {})
        if first in row:
            raise NoRoll("two rounds end on one corner")
        row[first] = (t, v)

    def parted(self, edge, v, first):
        """an edge cut in two at corner v: the half the round runs along (the first, or the second, in the edge's own way)"""
        k, c, ends = self.net.key(edge), _Curve(edge), self.net.ends(edge)
        if k in self.split:          # the other half, for the stretch on the other side of a cut
            two, stays, at = self.split[k]
            if not at.IsSame(v) or stays != (0 if first else 1):
                raise _Cut("an edge beside the round would be cut twice", self.R.share(edge))
            self.split[k] = (two, None, at)
            self.half[self.net.key(two[stays])] = k
            return two[stays].Oriented(occ("TopAbs").TopAbs_Orientation.TopAbs_FORWARD)
        t = c.near(self.at(v), (c.a + c.b) / 2)
        if not c.a < t < c.b:
            raise NoRoll("the round ends beside an edge, but not on it")
        two = [self.part(edge, ends[0], t, v, True), self.part(edge, ends[1], t, v, False)]
        self.split[k] = (two, 1 if first else 0, v)
        self.half[self.net.key(two[0 if first else 1])] = k
        return two[0 if first else 1].Oriented(occ("TopAbs").TopAbs_Orientation.TopAbs_FORWARD)

    def at(self, v):
        return _xyz(occ("BRep").BRep_Tool.Pnt_s(v))

    def corner(self, e, first):
        return self.net.ends(e)[0 if first else 1]

    def part(self, edge, corner, t, v, first=None):
        """the stretch of an edge from its corner to v at parameter t, as an edge of its own that is walked as the old one is"""
        T = occ("TopAbs").TopAbs_Orientation
        ends, c = self.net.ends(edge), _Curve(edge)
        first = ends[0] is not None and ends[0].IsSame(corner) if first is None else first          # (a closed edge has one corner at both its ends)
        n = self.net.as_edge(edge.Oriented(T.TopAbs_FORWARD).EmptyCopied())
        self.B.Add(n, (corner if first else v).Oriented(T.TopAbs_FORWARD))
        self.B.Add(n, (v if first else corner).Oriented(T.TopAbs_REVERSED))
        self.B.Range(n, *((c.a, t) if first else (t, c.b)))
        return n

    def trimmed(self, k):
        """the shortened copy of an edge: same curves, new ends"""
        T = occ("TopAbs").TopAbs_Orientation
        e = self.net.as_edge(k)
        c, row, ends = _Curve(e), self.cut[k], self.net.ends(e)
        a, va = row.get(True, (c.a, ends[0]))
        b, vb = row.get(False, (c.b, ends[1]))
        if b - a < 1e-7 * max(1.0, c.b - c.a):
            raise NoRoll("the round is wider than a face beside it")
        if (a < c.a - 1e-9 or b > c.b + 1e-9) and not c.free:
            raise NoRoll("an edge beside it would have to be made longer")
        n = self.net.as_edge(e.Oriented(T.TopAbs_FORWARD).EmptyCopied())
        self.B.Add(n, va.Oriented(T.TopAbs_FORWARD))
        self.B.Add(n, vb.Oriented(T.TopAbs_REVERSED))
        self.B.Range(n, a, b)
        return n

    def closed(self, kept, fresh):
        """[closed wire as edges in order]: each kept wire is a list of edges in order, None where an old edge is gone; the gaps are bridged by the new edges. A round that runs along a wall's other border joins two wires to one, or parts one in two"""
        X = occ("TopExp").TopExp
        a, b = (lambda e: self.net.key(X.FirstVertex_s(e, True))), (lambda e: self.net.key(X.LastVertex_s(e, True)))
        fresh, runs, out = list(fresh), [], []
        for ring in kept:
            at = [i for i, e in enumerate(ring) if e is not None]
            torn = [(j - i) % len(ring) != 1 % len(ring) or b(ring[i]) != a(ring[j]) for i, j in zip(at, at[1:] + at[:1])]
            if not at:
                continue
            if True not in torn:
                out.append([ring[i] for i in at])
                continue
            k = torn.index(True) + 1
            run = []
            for i, t in zip(at[k:] + at[:k], torn[k:] + torn[:k]):
                run.append(ring[i])
                if t:
                    runs.append(run)
                    run = []
        while runs or fresh:
            loop = list(runs.pop(0)) if runs else [fresh.pop(0)]
            new = False
            to = a(loop[0])
            while True:
                at = b(loop[-1])
                nxt = [e for e in fresh if a(e) == at]
                if at == to and (new or not nxt):
                    break
                if len(nxt) == 1:
                    fresh.remove(nxt[0])
                    loop.append(nxt[0])
                    new = True
                    continue
                on = [r for r in runs if a(r[0]) == at]
                if nxt or len(on) != 1:
                    raise NoRoll("the outline of a face beside the round does not close")
                runs.remove(on[0])
                loop += on[0]
                new = False
            out.append(loop)
        return out

    def outline(self, face, kept, fresh, hints, whole=()):
        """[faces on the surface of `face` (bare, turned forward)]: the old wires with the new edges put in, and those the round leaves as they are; more than one face where the round cuts the wall in parts"""
        for e in fresh:
            self.pcurve(e, face, hints.get(self.net.key(e)))
        wires = []
        for ring in self.closed(kept, fresh):
            w = occ("TopoDS").TopoDS_Wire()
            self.B.MakeWire(w)
            for e in ring:
                self.B.Add(w, e)
            w.Closed(True)
            wires.append(w)
        wires += whole
        out = [(w, self.only(face, [w])) for w in wires] if kept and len(wires) > 1 else []
        OUT = occ("TopAbs").TopAbs_State.TopAbs_OUT
        cls = [occ("BRepTopAdaptor").BRepTopAdaptor_FClass2d(f, 1e-7) for _, f in out]
        outer = [i for i, c in enumerate(cls) if c.PerformInfinitePoint() == OUT]
        if len(outer) < 2:
            return [self.only(face, wires)]
        parts = {i: [wires[i]] for i in outer}
        for i, w in enumerate(wires):
            if i not in parts:
                e = next(_edges(w))
                c = occ("BRepAdaptor").BRepAdaptor_Curve2d(self.net.as_edge(e), face)
                q = c.Value((c.FirstParameter() + c.LastParameter()) / 2)
                home = [j for j in outer if cls[j].Perform(q) != OUT]
                if len(home) != 1:
                    raise NoRoll("a hole in a wall the round cuts in parts belongs to none of them")
                parts[home[0]].append(w)
        return [self.only(face, ws) for ws in parts.values()]

    def only(self, face, wires):
        new = face.EmptyCopied()
        new = (getattr(occ("TopoDS").TopoDS, "Face_s", None) or occ("TopoDS").TopoDS.Face)(new)
        for w in wires:
            self.B.Add(new, w)
        return new

    def pcurve(self, e, face, hint):
        """the edge's line in the face's own (u, v), on the turn of a round surface where hint (a point in u, v half way along) lies"""
        BT = occ("BRep").BRep_Tool
        try:
            have = BT.CurveOnSurface_s(e, face, 0.0, 0.0)
        except TypeError:
            have = BT.CurveOnSurface_s(e, face)
        have = have[0] if isinstance(have, tuple) else have
        if have is not None and hint is None:
            return
        if have is None and not occ("ShapeFix").ShapeFix_Edge().FixAddPCurve(e, face, False, 1e-7):
            raise NoRoll("a new edge cannot be drawn on the face beside it")
        if hint is None:
            return
        ad = occ("BRepAdaptor").BRepAdaptor_Surface(face, False)
        c2 = occ("BRepAdaptor").BRepAdaptor_Curve2d(e, face)
        q = c2.Value((c2.FirstParameter() + c2.LastParameter()) / 2)
        d = [0.0, 0.0]
        if ad.IsUPeriodic():
            d[0] = round((hint[0] - q.X()) / ad.UPeriod()) * ad.UPeriod()
        if ad.IsVPeriodic():
            d[1] = round((hint[1] - q.Y()) / ad.VPeriod()) * ad.VPeriod()
        if d != [0.0, 0.0]:
            raw = self.curve2d(e, face)
            raw = raw.Copy()
            raw.Translate(occ("gp").gp_Vec2d(*d))
            self.B.UpdateEdge(e, raw, face, 1e-7)

    def curve2d(self, e, face):
        BT = occ("BRep").BRep_Tool
        try:
            g = BT.CurveOnSurface_s(e, face, 0.0, 0.0)
        except TypeError:
            g = BT.CurveOnSurface_s(e, face)
        return g[0] if isinstance(g, tuple) else g


def roll(solid, edges, r):
    """_run, once for every stretch when a wall breaks off in the middle of the run: each then ends where it meets that wall"""
    breaks, size = [], {"volume": 0.0, "faces": 0}
    while True:
        try:
            if not breaks:
                return _run(solid, edges, r)
            break
        except _Break as e:
            breaks.append(e.corner)
    net = _Net(solid)
    while True:          # the other corners of the run where that happens
        left, runs = list(edges), []
        while left:
            run = [left.pop()]
            grown = True
            while grown:
                free = {net.key(v) for e in run for v in net.ends(net.as_edge(e.wrapped)) if v is not None} - {net.key(v) for v in breaks}
                near = [e for e in left if any(v is not None and net.key(v) in free for v in net.ends(net.as_edge(e.wrapped)))]
                run, left, grown = run + near, [e for e in left if not any(e is n for n in near)], bool(near)
            runs.append(run)
        more = []
        for run in runs:
            try:
                _Roll(solid, run, float(r), breaks=breaks)
            except _Break as e:
                more.append(e.corner)
        if not more:
            break
        breaks += more
    for run in runs:
        solid, i = _run(solid, run, r, breaks)
        size = {k: size[k] + i[k] for k in size}
    return solid, size


def _run(solid, edges, r, breaks=()):
    """(new solid, {"volume": change of volume the ball's path asks for, "faces": how many}); NoRoll says why not"""
    try:
        cuts, why = list(CUTS), None
        while cuts:
            try:
                return _roll(solid, edges, float(r), cuts.pop(0), breaks)
            except _Cut as e:
                if why is None and e.share is not None:
                    cuts.insert(0, e.share)
                why = e
        raise why
    except NoRoll:
        raise
    except Exception as e:          # whatever the kernel throws while the faces are put together
        raise NoRoll(f"{type(e).__name__}: {str(e)[:80]}")


def _roll(solid, edges, r, cut=.5, breaks=()):
    from build123d import Solid
    R = _Roll(solid, edges, r, cut, breaks)
    T = occ("TopAbs").TopAbs_Orientation
    FWD, REV = T.TopAbs_FORWARD, T.TopAbs_REVERSED
    pieces = _travel(R)
    M, net = _Maker(R), R.net
    add = {}          # face -> [(edge, walked forward in the solid's sense, hint)]
    gone = {net.key(e) for e, _ in R.chain}
    vol = 0.0
    nodes = {}          # a change or an end, once for both pieces that share it: (corner on side 0, corner on side 1, edge from 0 to 1)
    new_faces = []
    name = lambda end: id(end.get("name", end))
    for q in pieces:
        for end in (q.lo, q.hi):
            if name(end) in nodes:
                continue
            if end["how"] == "fades":
                nodes[name(end)] = (end["corner"], end["corner"], [])
                continue
            if end["how"] == "on":
                _, mid, P0, P1 = end["row"]
                v0, v1 = M.vertex(P0), M.vertex(P1)
                a, b = _unit(P0 - mid), _unit(P1 - mid)
                w = math.acos(max(-1.0, min(1.0, float(a @ b))))
                L = np.linspace(0, 1, 9)
                P = np.array([mid + r * (math.sin((1 - k) * w) * a + math.sin(k * w) * b) / math.sin(w) for k in L])
                for k, e, corner, t in end["cross"]:
                    M.shorten(e, corner, t, (v0, v1)[k])
                nodes[name(end)] = (v0, v1, [M.edge(L, P, v0, v1)])
                continue
            parts = _end_curves(R, q, end)
            ends = [M.vertex(parts[0][2][0])] + [M.vertex(x[2][-1]) for x in parts]
            at = end.get("at") or [end["corner"]] * len(end["K"])
            M.whole |= set(end.get("used", ()))
            for k in (0, 1):
                if end["t"][k] is not None:
                    M.shorten(end["K"][-k], at[-k], end["t"][k], ends[-k])
            line = []
            for (g, S, P, over), va, vb in zip(parts, ends, ends[1:]):
                e = M.edge(S, P, va, vb)
                line.append(e)
                G, e0 = R.w(g), end["K"][end["faces"].index(g)]
                uv, _ = G.foot(P[len(P) // 2], R.uv(g, e0, _Crossing(R, g, e0, at[end["faces"].index(g)]).t0))
                add.setdefault(g, []).append((e, end is q.hi, uv))
                if over:
                    M.shorten(over[0], over[2], over[1], vb)
            if "deeper" in end:
                k, e, t, past, g = end["deeper"]
                up = M.part(e, end["corner"], t, ends[-k])
                M.shorten(e, end["corner"], t, ends[-k])
                use = next(u for f, u in net.of_edge[net.key(e)] if f == past).Orientation() == FWD
                add.setdefault(past, []).append((up, use, None))
                add.setdefault(g, []).append((up, not use, None))
            for k, e, t, g, w in end.get("touch", ()):
                new = M.part(e, end["corner"], t, ends[-k])
                use = (k == 1) == (end is q.hi)
                add.setdefault(w, []).append((new, use, None))
                add.setdefault(g, []).append((new, not use, None))
            nodes[name(end)] = (ends[0], ends[-1], line)
    for q in pieces:
        S, C, e1, e2, half = _dense(R, q)
        a, b = nodes[name(q.lo)], nodes[name(q.hi)]
        surf = _surface(R, S, C, e1, e2, half)
        face = occ("TopoDS").TopoDS_Face()
        M.B.MakeFace(face, surf, 1e-7)
        mid = len(S) // 2
        touch = []
        for k in (0, 1):
            s0, s1 = q.lo["s"][k], q.hi["s"][k]
            if s1 - s0 < 1e-7:
                raise NoRoll("the edge is too short for the round")
            rows = [(s, q.rows[s][2 + k], q.rows[s][0][2 * k:2 * k + 2]) for s in sorted(q.rows) if s0 - 1e-12 <= s <= s1 + 1e-12]
            pt = lambda end, v: M.at(v)
            inner = [z for z in rows if s0 + 1e-6 < z[0] < s1 - 1e-6]
            S1, P1 = [s0] + [z[0] for z in inner] + [s1], [pt(q.lo, a[k])] + [z[1] for z in inner] + [pt(q.hi, b[k])]
            if len(inner) < 2:
                for f in np.linspace(s0, s1, 7)[1:-1]:
                    z = R.ball(f, *q.walls, _ahead(q, f, q.rows[min(q.rows, key=lambda y: abs(y - f))], 1))
                    inner.append((f, z[2 + k], z[0][2 * k:2 * k + 2]))
                inner.sort(key=lambda z: z[0])
                S1, P1 = [s0] + [z[0] for z in inner] + [s1], [pt(q.lo, a[k])] + [z[1] for z in inner] + [pt(q.hi, b[k])]
            f = q.walls[k]
            _inside(net.faces[f], [z[2] for z in inner])
            at, va, run = s0, a[k], []
            for sa, sb, e, along in [*_shared(R, q, k, s0, s1, gone), (s1, s1, None, True)]:
                short = e is not None and (sa < s0 - 1e-6, sb > s1 + 1e-6)          # only part of that edge: the round ends beside it, and it is parted there
                if short and any(short):
                    if all(short):
                        raise _Cut("the round lies in the middle of an edge beside it", R.share(e))
                    sa, sb = max(sa, s0), min(sb, s1)
                    e = M.parted(e, (b if short[1] else a)[k], first=short[1] == along)
                vb = b[k] if e is None else M.corner(e, along)
                if sb == sa and s1 - at > 1e-6 or sa - at > 1e-6:          # a stretch of its own
                    some = [(x, y, z) for x, y, z in zip(S1, P1, [None, *[z[2] for z in inner], None]) if at + 1e-6 < x < sa - 1e-6]
                    while len(some) < 3:
                        cuts = np.linspace(at, sa, 2 * len(some) + 7)[1:-1]
                        some = []
                        for c in cuts:
                            z = R.ball(c, *q.walls, _ahead(q, c, q.rows[min(q.rows, key=lambda y: abs(y - c))], 1))
                            some.append((c, z[2 + k], z[0][2 * k:2 * k + 2]))
                    new = M.edge([at] + [z[0] for z in some] + [sa], [M.at(va)] + [z[1] for z in some] + [M.at(vb)], va, vb)
                    add.setdefault(f, []).append((new, k == 0, min(some, key=lambda z: abs(z[0] - (at + sa) / 2))[2]))          # side 0 walks the edge the way the run goes
                    run.append((new, True))
                if e is not None:          # the round takes the wall away right up to this edge, and now borders on what lies behind it
                    M.off.add((M.half.get(net.key(e), net.key(e)), f))
                    run.append((e, along))
                    at, va = sb, M.corner(e, not along)
            touch.append(run)
        # the round itself: every edge the other way round from its neighbour
        n = _natural(surf, C[mid] + r * e1[mid])
        turned = (n @ e1[mid] > 0) != (R.out < 0)
        walk = [(e, not along) for e, along in touch[0]] + touch[1] + [(e, True) for e in a[2]] + [(e, False) for e in b[2]]
        rows = [net.as_edge(e.Oriented(FWD if f != turned else REV)) for e, f in walk]
        uv = occ("ShapeAnalysis").ShapeAnalysis_Surface(surf).ValueOfUV(_pnt(C[mid] + r * e1[mid]), 1e-7)
        face = M.outline(face, [], rows, {net.key(e): (uv.X(), uv.Y()) for e, _ in walk})[0]
        new_faces.append(face.Oriented(REV if turned else FWD))
        vol += _sliver(R, q, S, C)
    gone |= M.whole
    cut = {k: M.trimmed(k) for k in M.cut if k not in gone}
    shell = occ("TopoDS").TopoDS_Shell()
    M.B.MakeShell(shell)
    WX = occ("TopExp").TopExp_Explorer
    TS, TD = occ("TopAbs").TopAbs_ShapeEnum, occ("TopoDS").TopoDS
    wire, as_face = getattr(TD, "Wire_s", None) or TD.Wire, getattr(TD, "Face_s", None) or TD.Face
    for i, f in enumerate(net.faces):
        lost = gone | {k for k, j in M.off if j == i}
        uses = [k for k, u in net.of_edge.items() if (k in lost or k in cut or k in M.split) and any(j == i for j, _ in u)]
        if not uses and i not in add:
            M.B.Add(shell, f)
            continue
        flip = f.Orientation() == REV
        plain = as_face(f.Oriented(FWD))
        new = as_face(plain.EmptyCopied())
        loose, keep = [], []
        x = WX(plain, TS.TopAbs_WIRE)
        while x.More():
            es, y = [], occ("BRepTools").BRepTools_WireExplorer(wire(x.Current()), plain)
            while y.More():
                es.append(net.as_edge(y.Current()))
                y.Next()
            (loose if any(net.key(e) in lost or net.key(e) in cut or net.key(e) in M.split for e in es) else keep).append((x.Current(), es))
            x.Next()
        kept = []
        for w, es in loose:
            if len(es) != sum(1 for _ in _edges(w)):
                raise NoRoll("a face beside the round has an outline that cannot be followed")
            ring = []
            for e in es:
                k = net.key(e)
                if k in M.split:
                    if k in cut or k in gone:
                        raise NoRoll("two rounds end beside one edge")
                    two, stays, _ = M.split[k]
                    two = [net.as_edge(z.Oriented(e.Orientation())) for z in two]
                    two = [None if k in lost and n != stays else z for n, z in enumerate(two)]
                    ring += two if e.Orientation() == FWD else two[::-1]
                else:
                    ring.append(None if k in lost else net.as_edge(cut[k].Oriented(e.Orientation())) if k in cut else e)
            kept.append(ring)
        fresh, hints = [], {}
        for e, forward, uv in add.get(i, []):
            fresh.append(net.as_edge(e.Oriented(FWD if forward != flip else REV)))
            hints[net.key(e)] = uv
        if not keep and not fresh and not any(e is not None for w in kept for e in w):
            continue          # the round has taken all of it
        for part in M.outline(new, kept, fresh, hints, [w for w, _ in keep]):
            M.B.Add(shell, part.Oriented(f.Orientation()))
    for f in new_faces:
        M.B.Add(shell, f)
    shell.Closed(True)
    so = occ("TopoDS").TopoDS_Solid()
    M.B.MakeSolid(so)
    M.B.Add(so, shell)
    occ("BRepLib").BRepLib.SameParameter_s(so, 1e-7, False)
    occ("BRepLib").BRepLib.UpdateTolerances_s(so, False)
    got = Solid(so)
    return got, {"volume": vol, "faces": len(new_faces)}


def _edges(shape):
    x = occ("TopExp").TopExp_Explorer(shape, occ("TopAbs").TopAbs_ShapeEnum.TopAbs_EDGE)
    while x.More():
        yield x.Current()
        x.Next()


def _natural(surf, p):
    q = occ("ShapeAnalysis").ShapeAnalysis_Surface(surf).ValueOfUV(_pnt(p), 1e-7)
    gp = occ("gp")
    o, a, b = gp.gp_Pnt(), gp.gp_Vec(), gp.gp_Vec()
    surf.D1(q.X(), q.Y(), o, a, b)
    return _unit(np.cross(_xyz(a), _xyz(b)))


def _shared(R, piece, k, s0, s1, gone):
    """[(from, to, edge, the edge's own way is the run's)]: edges of the wall that the line of touch runs along: a wall exactly as wide as the round"""
    f, out = piece.walls[k], []
    T = np.array([piece.rows[s][2 + k] for s in sorted(piece.rows) if s0 - 1e-9 <= s <= s1 + 1e-9])
    if len(T) < 2:
        return []
    lo, hi = T.min(0) - .1 * R.r, T.max(0) + .1 * R.r

    def station(p):
        """where the plane square to the edge holds p"""
        s = min((q for q in piece.rows), key=lambda q: float(np.linalg.norm(piece.rows[q][2 + k] - p)))
        for _ in range(30):
            e, t, _, _ = R.along(s)
            d = float((p - e) @ t)
            s += d * (1 if abs(d) < R.r else R.r / abs(d))
            if abs(d) < 1e-11:
                break
        return s
    for e, uses in R.net.of_edge.items():
        if e in gone or not any(i == f for i, _ in uses):
            continue
        c = _Curve(uses[0][1])
        P = [c.at(c.a + (c.b - c.a) * q)[0] for q in np.linspace(0, 1, 25)]
        if all((p < lo).any() or (p > hi).any() for p in P):
            continue
        S = [station(p) for p in P]
        if R.round:          # one way along the edge, from a point that lies on this piece, and not a turn of the run further
            i, turn = next((i for i, q in enumerate(S[1:-1], 1) if s0 - 1e-6 <= q <= s1 + 1e-6), None), R.sigma[-2]
            if i is None:
                continue
            for way in (1, -1):
                for j in range(i + way, 25 if way > 0 else -1, way):
                    S[j] += turn * round((S[j - way] - S[j]) / turn)
        over = min(S) < s0 - 1e-6 or max(S) > s1 + 1e-6
        if min(S) > s1 - 1e-6 or max(S) < s0 + 1e-6:
            continue
        on = [(s, p) for s, p in zip(S, P) if s0 - 1e-6 <= s <= s1 + 1e-6][:: 1 if over else 5]
        if len(on) > 2 and all(float(np.linalg.norm(R.ball(s, *piece.walls, _ahead(piece, s, piece.rows[min(piece.rows, key=lambda y: abs(y - s))], 1))[2 + k] - p)) < 1e-6 for s, p in on):
            out.append((min(S[0], S[-1]), max(S[0], S[-1]), R.net.as_edge(e).Oriented(occ("TopAbs").TopAbs_Orientation.TopAbs_FORWARD), S[0] < S[-1]))
    return sorted(((a, b, R.net.as_edge(e), w) for a, b, e, w in out), key=lambda q: q[0])


def _inside(face, uvs):
    """the line of touch has to stay on the wall it was found on"""
    cls = occ("BRepTopAdaptor").BRepTopAdaptor_FClass2d(face, 1e-6)
    OUT = occ("TopAbs").TopAbs_State.TopAbs_OUT
    for uv in uvs[:: max(1, len(uvs) // 12)]:
        if cls.Perform(occ("gp").gp_Pnt2d(float(uv[0]), float(uv[1]))) == OUT:
            raise NoRoll("the round is wider than a face beside it")


def _sliver(R, piece, S, C):
    """volume between the old corner and the round (+ where metal is added): the section at every station, moved along the path of its own middle (Pappus); the ends are taken as square. The walls in the section are
    drawn as curves that leave the edge and reach the ball the way the walls do"""
    s0, s1 = sum(piece.lo["s"]) / 2, sum(piece.hi["s"]) / 2
    q = np.linspace(0, 1, 33)[:, None]
    tot, last = 0.0, None
    for s in sorted(piece.rows):
        if not s0 - 1e-9 <= s <= s1 + 1e-9:
            continue
        _, c, P0, P1 = piece.rows[s]
        p, t, i, u = R.along(s)
        ring = []
        for k, P in enumerate((P0, P1)):
            f = R.side[k].walls[R.side[k].of[i]]
            n = R.w(f).at(*R.uv(f, R.chain[i][0], min(max(u, R.curves[i][0].a), R.curves[i][0].b)))[3]
            L = float(np.linalg.norm(P - p))
            a, b = _unit(np.cross(n, t)) * (1 if k == 0 else -1) * L, _unit(np.cross(P - c, t)) * L
            b = b if b @ (P - p) > 0 else -b
            ring.append(p * (1 - 3 * q ** 2 + 2 * q ** 3) + P * (3 * q ** 2 - 2 * q ** 3) + a * (q - 2 * q ** 2 + q ** 3) + b * (q ** 3 - q ** 2))
        m = c + (lambda d: R.r * d / np.maximum(np.linalg.norm(d, axis=1)[:, None], 1e-12))((1 - q) * (P0 - c) + q * (P1 - c))
        loop = np.vstack([ring[0], m[1:-1], ring[1][::-1]]) - p
        x = np.cross(loop, np.roll(loop, -1, 0)) @ t / 2
        area = float(x.sum())
        g = p + ((loop + np.roll(loop, -1, 0)) / 3 * x[:, None]).sum(0) / area if abs(area) > 1e-12 else p
        if last is not None:
            tot += (abs(area) + last[0]) / 2 * float(np.linalg.norm(g - last[1]))
        last = (abs(area), g)
    return R.out * tot
