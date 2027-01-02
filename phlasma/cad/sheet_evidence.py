"""What a sheet says about a part without printing a number for it, and where on the part an arrow on the sheet points. Used by overlay_sheet (which writes it down) and part_check (which judges by it).

The report of overlay_sheet holds, for the STEP with that sha256, every view's placing and under "faces" what each face of the part shows there:
  seen     samples of its edges and outline that lie in the open, in a view where moving the face along its own normal would move that line sideways: a pocket floor seen from above shows its outline
           and says nothing of its depth, seen in a section or in a picture it does
  drawn    how many of them have their line on the sheet
  good_to  mm: a smaller error of the face would not show there
A face is settled by the sheet when two or more samples, and 7 in 10 of all in that view, are drawn, and no other view shows it with its sharp edges missing. Hidden (dashed) lines are never evidence.

`measured`: a printed length, angle or radius nobody made a row for is measured between the lines of the part that stand where its arrows stand. One pair of lines there: met or not met. More than one
that disagree: open, with all of them named."""
import hashlib
import json
import math
import os
import re

import numpy as np

from phlasma.core.jobs import BadJob
from ._occ import occ

LEAN = 0.25            # a line must move at least this share of the face's own move
NEAR = 0.7             # px: a sample belongs to the projected line this near
AT = (3.5, 6.0)        # px: an arrow points at an edge this near, when the tracer found its head / when the place was given by hand
SHORT = 6.0            # px
TIPS = 2.5             # px: the lines of the part that an arrow tip may stand for
V = lambda p: np.array([p.X(), p.Y(), p.Z()], float)
_x = lambda a, b: a[0] * b[..., 1] - a[1] * b[..., 0]
R2 = lambda p: [round(float(x), 2) + 0.0 for x in p]


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Look:
    """one placed view: from the part to the sheet and back, and what stands in the way"""
    def __init__(self, v, rays):
        from .overlay_sheet import frame
        self.d, self.x, self.y = frame(v["direction"], v["up"])
        self.o, self.k, self.rays = np.array(v["origin_px"], float), float(v["px_per_mm"]), rays
        self.cut = None if v.get("cut") is None else float(np.array(v["cut"], float) @ self.d)
        self.box, self.within = v["box"], v.get("within")

    def px(self, p):
        p = np.atleast_2d(p)
        return self.o + self.k * np.c_[p @ self.x, -(p @ self.y)]

    def holds(self, q, slack=0.0):
        x0, y0, x1, y1 = self.box
        return x0 - slack <= q[0] <= x1 + slack and y0 - slack <= q[1] <= y1 + slack and (not self.within or math.hypot(q[0] - self.within[0], q[1] - self.within[1]) <= self.within[2] + slack)

    def behind(self, p):
        """how far a point lies behind the cut (inf without one)"""
        return np.inf if self.cut is None else float(p @ self.d) - self.cut

    def open(self, p, n):
        """is the surface point p, with its free side along n, in sight?"""
        room = self.behind(p)
        if room < -1e-4:
            return False
        return not [t for t in self.rays.hits(p + 0.01 * n, -self.d) if 1e-6 < t < room - 0.02]

    def through(self, q):
        """[(from, to)] along the line of sight through sheet point q: the metal it meets behind the cut"""
        u = (np.array(q, float) - self.o) / self.k
        p = u[0] * self.x - u[1] * self.y + self.d * (0.0 if self.cut is None else self.cut)
        t = self.rays.hits(p, self.d, True)
        t = [x for x in t if self.cut is None or x > 1e-6]
        if len(t) % 2:                                           # the cut itself runs through metal
            t = [0.0] + t
        return p, list(zip(t[::2], t[1::2]))


class Rays:
    def __init__(self, shape):
        self.it = occ("IntCurvesFace").IntCurvesFace_ShapeIntersector()
        self.it.Load(shape.wrapped, 1e-7)
        self.gp = occ("gp")

    def hits(self, p, d, both=False):
        self.it.Perform(self.gp.gp_Lin(self.gp.gp_Pnt(*map(float, p)), self.gp.gp_Dir(*map(float, d))), -1e6 if both else 0.0, 1e6)
        t = sorted(self.it.WParameter(k) for k in range(1, self.it.NbPnt() + 1))
        return [x for i, x in enumerate(t) if i == 0 or x - t[i - 1] > 1e-6]


# ------------------------------------------------------------------------------------------------ what moves when a face moves
def border(S):
    """samples of every edge: (point, tangent, face, its normal, where the edge goes when the face moves 1 mm outwards, free side, sharp?, length mm)"""
    out = []
    B, gp = occ("BRepAdaptor"), occ("gp")
    for xs, sharp in ((S.sharp, True), (S.soft, False)):
        for e in xs:
            c = B.BRepAdaptor_Curve(e["edge"])
            a, b = c.FirstParameter(), c.LastParameter()
            i, j = e["faces"]
            long = float(occ("GCPnts").GCPnts_AbscissaPoint.Length_s(c))
            for n, s in enumerate((.5, .04, .96, .27, .73)):
                p, d = gp.gp_Pnt(), gp.gp_Vec()
                c.D1(a + (b - a) * s, p, d)
                t = V(d)
                if np.linalg.norm(t) < 1e-9:
                    continue
                t /= np.linalg.norm(t)
                ni, nj = e["nn"][0][n], e["nn"][1][n]
                free = ni + nj
                free = free / max(1e-9, np.linalg.norm(free))
                for f, m, o in ((i, ni, nj), (j, nj, ni)):
                    if sharp:
                        w = np.cross(t, o)
                        if abs(w @ m) < math.sin(math.radians(4)):
                            continue
                        go = w / (w @ m)
                    else:                                        # a round grows sideways over its neighbour; a flat face takes the edge of its round along
                        go = np.cross(t, m) if f in S.rounds and not S.rounds[f]["full"] else m
                    out.append((V(p), t, f, m, go, free, sharp, long))
    return out


def outline(S, L, n=14):
    """samples of the curved faces where they turn away from the eye: (point, face, normal)"""
    G = occ("GeomAbs").GeomAbs_SurfaceType
    F2, P2 = occ("BRepTopAdaptor").BRepTopAdaptor_FClass2d, occ("gp").gp_Pnt2d
    IN = {occ("TopAbs").TopAbs_State.TopAbs_IN, occ("TopAbs").TopAbs_State.TopAbs_ON}
    out = []
    for i, s in enumerate(S.surf):
        if s.GetType() == G.GeomAbs_Plane:
            continue
        u, v = np.linspace(s.FirstUParameter(), s.LastUParameter(), n + 1), np.linspace(s.FirstVParameter(), s.LastVParameter(), n + 1)
        with np.errstate(all="ignore"):
            g = np.nan_to_num(np.array([[S.normal(i, a, b) @ L.d for b in v] for a in u]))
        hit = [(a, b, 0) for a, b in zip(*np.nonzero(g[:-1] * g[1:] < 0))] + [(a, b, 1) for a, b in zip(*np.nonzero(g[:, :-1] * g[:, 1:] < 0))]
        if not hit:
            continue
        inside = F2(S.faces[i].wrapped, 1e-6)
        for a, b, w in hit[::max(1, len(hit) // 12)]:
            p, q = np.array([u[a], v[b]]), np.array([u[a + (w == 0)], v[b + (w == 1)]])
            gp_, gq = g[a, b], g[a + (w == 0), b + (w == 1)]
            for _ in range(4):
                m = p + (q - p) * (gp_ / (gp_ - gq))
                gm = S.normal(i, *m) @ L.d
                if gm * gp_ > 0:
                    p, gp_ = m, gm
                else:
                    q, gq = m, gm
                if abs(gm) < 1e-9 or gp_ == gq:
                    break
            if inside.Perform(P2(*map(float, m))) in IN:
                out.append((V(s.Value(*map(float, m))), i, S.normal(i, *m)))
    return out


def crossing(shape, S, cut, L, at=(.06, .28, .5, .72, .94), short=0.0):
    """samples of the lines in which a cut meets the faces: (point, tangent, face, normal)"""
    gp, B = occ("gp"), occ("BRepAdaptor")
    from build123d import Shape
    c = np.array(cut, float)
    A = occ("BRepAlgoAPI").BRepAlgoAPI_Section(shape.wrapped, gp.gp_Pln(gp.gp_Pnt(*map(float, c)), gp.gp_Dir(*map(float, L.d))), False)
    A.ComputePCurveOn1(True)
    A.Build()
    out, know = [], {hash(f.wrapped): i for i, f in enumerate(S.faces)}
    for e in Shape(A.Shape()).edges():
        f = occ("TopoDS").TopoDS_Face()
        if not A.HasAncestorFaceOn1(e.wrapped, f):
            continue
        i = know.get(hash(f))
        if i is None:
            continue
        q = B.BRepAdaptor_Curve(e.wrapped)
        a, b = q.FirstParameter(), q.LastParameter()
        uv = occ("ShapeAnalysis").ShapeAnalysis_Surface(occ("BRep").BRep_Tool.Surface_s(S.faces[i].wrapped))
        if e.length * L.k < short:
            continue
        for s in at:
            p, d = gp.gp_Pnt(), gp.gp_Vec()
            q.D1(a + (b - a) * s, p, d)
            w = uv.ValueOfUV(p, 1e-6)
            out.append((V(p), V(d) / max(1e-12, np.linalg.norm(V(d))), i, S.normal(i, w.X(), w.Y())))
    return out


def halfway(S, f, n):
    """does a place with normal n say something about the size of round f? Where it runs into its neighbours it stands the same for every radius"""
    q = S.rounds.get(f)
    if not q or not q["joins"]:
        return True
    a, b = min(((a, b) for k, a in enumerate(q["sides"]) for b in q["sides"][:k]), key=lambda p: p[0] @ p[1])
    turn = lambda a, b: math.acos(max(-1.0, min(1.0, float(a @ b))))
    return min(turn(n, a), turn(n, b)) >= 0.2 * turn(a, b)


def faces(shape, S, v, L, lines, edges):
    """{face: {"seen", "drawn", "good_to", "bare"}} for one view. lines: (points px, normals px, off px: nan where no ink is, known?) of what the view shows"""
    from scipy.spatial import cKDTree
    Q, N, off, slack, known = lines
    tree = cKDTree(Q)
    got = {}

    def put(p, f, move, across, free, sharp):
        q = L.px(p)[0]
        if not L.holds(q, -2):
            return
        near = [i for i in tree.query_ball_point(q, NEAR) if abs(N[i] @ across) > 0.9]
        if not near:
            return                                               # nothing in sight there
        i = min(near, key=lambda i: np.hypot(*(Q[i] - q)))
        if not known[i] or not L.open(p, free):
            return
        r = got.setdefault(f, {"seen": 0, "drawn": 0, "good_to": None, "bare": 0})
        r["seen"] += 1
        if np.isfinite(off[i]) and abs(off[i]) <= slack[i]:
            r["drawn"] += 1
            g = round(slack[i] / L.k / abs(move), 3)
            r["good_to"] = g if r["good_to"] is None else min(g, r["good_to"])
        elif sharp:
            r["bare"] += 1
    flat = lambda w: np.array([w @ L.x, -(w @ L.y)])
    for p, t, f, m, go, free, sharp, long in edges:
        if L.behind(p) < -1e-4 or long * L.k < SHORT:             # shorter than that, overlay_sheet names nothing either
            continue
        a = flat(t)
        if np.hypot(*a) < 0.05:
            continue
        a = np.array([-a[1], a[0]]) / np.hypot(*a)
        s = flat(go) @ a
        if abs(s) >= LEAN and (not sharp or halfway(S, f, m)):
            put(p, f, s, a, free, sharp)
    rim = outline(S, L)
    far = {}
    for p, f, _ in rim:
        far.setdefault(f, []).append(L.px(p)[0])
    for p, f, m in rim:
        q = np.array(far[f])
        c = q[np.hypot(*(q - L.px(p)[0]).T) < 1.5 * SHORT]
        if len(c) > 1 and np.hypot(*np.ptp(c, 0)) < SHORT:       # a stub of an outline, such as the side of a small chamfer
            continue
        a = flat(m)
        if np.hypot(*a) > 0.5 and halfway(S, f, m):
            put(p, f, 1.0, a / np.hypot(*a), m, True)
    if v.get("cut") is not None:
        for p, t, f, m in crossing(shape, S, v["cut"], L, short=SHORT):
            a = flat(m)
            if np.hypot(*a) > 0.2 and halfway(S, f, m):
                put(p, f, 1 / np.hypot(*a), a / np.hypot(*a), m, True)
    return got


def settled(views):
    """({face: good_to mm}, {face: [view]} where its edges are in sight and not drawn) over all views of all reports"""
    yes, no = {}, {}
    for n, v in views.items():
        for f, r in v["faces"].items():
            f = int(f)
            if r["drawn"] >= 2 and r["drawn"] >= 0.7 * r["seen"]:
                yes[f] = min(yes.get(f, np.inf), r["good_to"])
            elif r["bare"] >= 3 and r["bare"] > 0.5 * r["seen"]:
                no.setdefault(f, []).append(n)
    return yes, no


# ------------------------------------------------------------------------------------------------ sizes printed on the sheet, measured where their arrows stand
def _spots(lines, u, tip, k):
    """{place along u, mm: px from the tip} of the lines, ends and outermost points of the part that an arrow or extension line at `tip` may belong to. lines: n x 2 arrays in mm, y up"""
    at = tip @ u
    out = []
    for q in lines:
        s = q @ u
        if s.max() < at - TIPS / k or s.min() > at + TIPS / k:
            continue
        c = [s[0], s[-1]]
        if np.ptp(s) > 1e-5 and len(s) > 2:                      # an arc's outermost point, through three samples
            for i in np.nonzero((s[1:-1] - s[:-2]) * (s[2:] - s[1:-1]) < 0)[0] + 1:
                a, b, e = s[i - 1], s[i], s[i + 1]
                c.append(b - (e - a) ** 2 / (8 * (a - 2 * b + e)))
        out += [x for x in c if abs(x - at) <= TIPS / k]
    return [(x, abs(x - at) * k) for x in out]


def _one_place(c):
    """the same place found several times, once: [(mm, px from the tip)], nearest first"""
    out = []
    for x, d in sorted(c):
        if out and x - out[-1][0] < 0.004:
            out[-1] = (out[-1][0], min(d, out[-1][1]))
        else:
            out.append((x, d))
    return sorted(out, key=lambda c: c[1])


def length(R, L, seen, hidden, centres):
    """(verdict, measured, why)"""
    flat = lambda q: (np.array(q, float) - L.o) / L.k * [1, -1]
    a, b = flat(R["a"]), flat(R["b"])
    n = np.hypot(*(b - a))
    u = (b - a) / max(n, 1e-9)
    for w in np.array([[1, 0], [0, 1]], float):                  # a level dimension is level, whatever the last pixel says
        if abs(u @ w) > math.cos(math.radians(0.6)):
            u = w * np.sign(u @ w)
    dots = [np.array([c, c]) for c in centres]
    ends = []
    for p in (a, b):
        c = _one_place(_spots(seen + dots, u, p, L.k)) or _one_place(_spots(hidden, u, p, L.k))
        if not c:
            return "open", None, None, f"no edge of the part stands within {TIPS:g} px of the arrow at {[round(float(x)) for x in (R['a'] if p is a else R['b'])]}"
        ends.append(c)
    v, m, why = _pick([(y - x, max(d, e)) for x, d in ends[0] for y, e in ends[1]], R)
    sole = all(len(c) == 1 or c[1][1] > c[0][1] + 1.0 for c in ends)          # no doubt which line of the part each arrow stands for
    w = u[0] * L.x + u[1] * L.y
    s = 1.0 if w[int(np.argmax(np.abs(w) > 0.7 * np.abs(w).max()))] > 0 else -1.0
    return v, m, {"along": [round(float(c * s), 6) + 0.0 for c in w], "ends": [round(float(c[0][0] * s), 4) for c in ends]} if sole else None, why


def on_axis(R, L, centres):
    """where the two arrows stand on the sheet, in mm of the part along their own direction, and the one that stands at an axis of the part and at no edge nearer"""
    flat = lambda q: (np.array(q, float) - L.o) / L.k * [1, -1]
    a, b = flat(R["a"]), flat(R["b"])
    u = (b - a) / max(1e-9, np.hypot(*(b - a)))
    i = int(np.argmax(np.abs(u)))
    if abs(u[i]) < math.cos(math.radians(0.6)):
        return {}
    w = [0.0, 0.0]
    w[i] = 1.0
    ends = [float(a[i]), float(b[i])]
    at = [e for e in (0, 1) if any(abs(c[i] - ends[e]) * L.k < TIPS for c in centres)]
    return {"tips": {"along": w, "ends": [round(e, 3) for e in ends]}, **({"axis": {"along": w, "datum": round(ends[1 - at[0]], 3)}} if len(at) == 1 else {})}


def _pick(pairs, R):
    """(verdict, measured, why) from (size, px from the tips). The lines nearest to the tips count; others within half a pixel of them have to say the same"""
    v, tol = R["read"], R["half"]
    best = min(d for _, d in pairs)
    near = [m for m, d in pairs if d <= best + 0.5]
    ok = [abs(m - v) <= tol + 1e-6 for m in near]
    if all(ok):
        return "met", round(float(near[0]), 4), None
    m = min(near, key=lambda m: abs(m - v))
    if not any(abs(x - v) <= max(tol, 0.05) + 1e-6 for x, _ in pairs) and np.ptp([x for x, _ in pairs]) < 0.1:          # one pair of lines, and not it: nearer than 0.05 mm it may be rounding, and stays open
        return "not_met", round(float(m), 4), None
    return "open", round(float(m), 4), f"nearest to the arrows {m:.3f}" + ("" if any(abs(x - v) <= tol + 1e-6 for x, _ in pairs) else f", and none of them makes {v:g}") + f"; more than one line of the part stands there: {sorted({round(float(x), 3) for x, _ in pairs})[:8]}"


def angle(R, L, seen, centres):
    flat = lambda q: (np.array(q, float) - L.o) / L.k * [1, -1]
    a, b, c = flat(R["a"]), flat(R["b"]), flat(R["vertex"])
    ways = []
    hub = [p for p in centres if np.hypot(*(p - c)) * L.k < 3]
    for p in (a, b):
        r = np.hypot(*(p - c))
        g = math.atan2(*(p - c)[::-1])
        w = []
        for q in seen:
            e = q[-1] - q[0]
            n = np.hypot(*e)
            if n * L.k < 8 or np.abs(_x(e / n, q - q[0])).max() > 1e-4:
                continue
            e /= n
            d = max(abs(_x(e, p - q[0])), abs(_x(e, c - q[0]))) * L.k
            if d < TIPS:
                t = math.atan2(e[1], e[0])
                w.append((t + math.pi * round((g - t) / math.pi), d))
        for h in hub:
            for q in centres:
                if np.hypot(*(q - h)) * L.k > 8:
                    t = math.atan2(*(q - h)[::-1])
                    t += 2 * math.pi * round((g - t) / (2 * math.pi))
                    if abs(t - g) * r * L.k < TIPS:
                        w.append((t, abs(t - g) * r * L.k))
        t = math.pi / 2 * round(g / (math.pi / 2))
        if abs(t - g) * r * L.k < 1.0:
            w.append((t, abs(t - g) * r * L.k))
        if not w:
            return "open", None, "no straight edge or pair of centres of the part lies under one of its arrows"
        ways.append(w)
    return _pick([(abs(math.degrees(y - x)), max(d, e)) for x, d in ways[0] for y, e in ways[1]], R)


# ------------------------------------------------------------------------------------------------ the round under an arrow
def grid(S, i, n=24):
    """points and normals over a face, or along an edge"""
    if not isinstance(i, int):
        c = occ("BRepAdaptor").BRepAdaptor_Curve(i)
        a, b = c.FirstParameter(), c.LastParameter()
        return [(V(c.Value(a + (b - a) * t / 40)), None) for t in range(41)]
    s = S.surf[i]
    F2, P2, OUT = occ("BRepTopAdaptor").BRepTopAdaptor_FClass2d(S.faces[i].wrapped, 1e-6), occ("gp").gp_Pnt2d, occ("TopAbs").TopAbs_State.TopAbs_OUT
    u, v = (np.linspace(a, b, n + 1) for a, b in ((s.FirstUParameter(), s.LastUParameter()), (s.FirstVParameter(), s.LastVParameter())))
    return [(V(s.Value(float(a), float(b))), S.normal(i, float(a), float(b))) for a in u for b in v if F2.Perform(P2(float(a), float(b))) != OUT]


class Under:
    """which faces or edges stand where an arrow points"""
    def __init__(self, S, shape=None):
        self.S, self.shape, self.known, self.cuts = S, shape, {}, {}

    def on_the_cut(self, L, q, reach):
        """{face: px} of the faces whose line in the cut passes within reach of q. An arrow at the outline of a section means what is cut there, not what stands behind it"""
        if L.cut is None or self.shape is None:
            return {}
        if id(L) not in self.cuts:
            c = crossing(self.shape, self.S, L.cut * L.d, L, np.linspace(0, 1, 33))
            self.cuts[id(L)] = (L.px(np.array([p for p, *_ in c])), np.array([f for _, _, f, _ in c])) if c else (np.zeros((0, 2)), np.zeros(0, int))
        P, F = self.cuts[id(L)]
        d, out = np.hypot(*(P - q).T), {}
        for i in np.nonzero(d <= reach)[0]:
            out[int(F[i])] = min(float(d[i]), out.get(int(F[i]), np.inf))
        return out

    def __call__(self, L, q, ids, reach):
        """[(px, id)] nearest first, of those of `ids` that are in sight within reach of sheet point q"""
        out = []
        cut = self.on_the_cut(L, q, reach)
        if self.on_the_cut(L, q, 3.5):
            return sorted(((cut[i], i) for i in ids if isinstance(i, int) and i in cut), key=lambda c: c[0])
        for i in ids:
            k = i if isinstance(i, int) else hash(i)
            if k not in self.known:
                g = grid(self.S, i)
                self.known[k] = (np.array([p for p, _ in g]), [n for _, n in g]) if g else None
            if self.known[k] is None:
                continue
            P, N = self.known[k]
            if L.cut is not None:
                keep = P @ L.d > L.cut - 1e-4
                if not keep.any():
                    continue
            else:
                keep = np.ones(len(P), bool)
            step = 0.5 * float(np.median(np.hypot(*np.diff(L.px(P), axis=0).T))) if len(P) > 1 else 0.0          # the grid is no finer than this
            d = np.hypot(*(L.px(P) - q).T)
            d[~keep] = np.inf
            for j in np.argsort(d)[:12]:
                if d[j] > reach + min(step, 3.0):
                    break
                if N[j] is None or L.open(P[j], N[j]):
                    out.append((float(d[j]), i))
                    break
        return sorted(out, key=lambda c: c[0])


# ------------------------------------------------------------------------------------------------ the reports put together
def reports(paths, step):
    """({view: its row}, [what is wrong with a report], {reading: [what it measures, view by view]}) of one or more overlay_sheet.json"""
    out, bad, sizes, mine = {}, [], {}, sha(step)
    for p in paths:
        try:
            with open(p) as f:
                r = json.load(f)
            views, other = r["views"], r["step_sha256"]
            assert all("faces" in v and "placing" in v for v in views.values())
        except (OSError, ValueError, KeyError, AssertionError, TypeError):
            raise BadJob(f"overlay: {p} is not an overlay_sheet.json that holds what each face shows: run overlay_sheet again on this STEP")
        if other != mine:
            bad.append(f"{os.path.basename(os.path.dirname(p)) or p}: made with another STEP file than the one checked here")
            continue
        for n, v in views.items():
            out[n if n not in out else f"{n} ({len(out)})"] = {**v, "image_sha256": r.get("image_sha256"), "checks": r["checks"], "name": n}
        for i, q in r.get("readings", {}).items():
            sizes.setdefault(i, []).extend(q)
    return out, bad, sizes


def round_at(S, under, r, m):
    """(verdict, measured, why) of a printed radius or diameter: the round or bore in sight under its arrow"""
    looks, near = under
    p, k = np.array(r["at"], float), 2 if r["kind"] == "diameter" else 1
    for L in sorted((v for v in looks if v.holds(p, 12)), key=lambda v: (v.box[2] - v.box[0]) * (v.box[3] - v.box[1])):
        got = near(L, p, list(S.rounds), AT[0])
        if got:
            v, m, why = _pick([(S.rounds[i]["r"] * k, d) for d, i in got], r)
            return ("open", m, f"under its arrow stands {m:g}") if v == "not_met" else (v, m, why)          # it may be the size of a line and not of a face
    return "open", None, "no round of the part stands under its arrow in a view that was laid over"


# ------------------------------------------------------------------------------------------------ the verdict's own rows
KEEPS = ("thread", "finish", "tolerance", "hardness", "weight")          # what a STEP does not carry
SAYS = re.compile(r"^\W*(thread\b|tapped\b|M\d+([.,]\d+)?\s*(x|×|\b.*thread)|UN[CF]\b|surface\b|finish\b|roughness\b|Ra\s?\d|tolerance\b|hardness\b|weight\b)", re.I)


def put_aside(left_out, sheet, rows, sizes, at, followed=(), fault=lambda i, part: None):
    """the row for printed sizes that were left out. rows: {reading: [passed?]} of the sizes that were asked for; sizes: overlay_sheet's `readings`; at(reading): (verdict, measured, why) of a radius or diameter under its arrow; followed: the edge callouts found under all their arrows"""
    read, wrong, open_, fine = sheet["readings"], [], [], {}
    for i, w in left_out.items():
        r = read.get(i)
        if r is None:
            continue
        if isinstance(w, dict) and (set(w) - {"why", "kind", "same_as"} or "kind" in w and w["kind"] not in KEEPS or not str(w.get("why") or w.get("same_as") or "").strip()):
            raise BadJob(f"left_out {i}: a reason in words, or {{'why', 'kind': one of {KEEPS}}}, or {{'same_as': id of a reading with the same number, 'why'}}")
        why, name = w if isinstance(w, str) else str(w.get("why") or ""), f"{i} ({r['read']:g})"
        if isinstance(w, dict) and "same_as" in w:
            o = read.get(w["same_as"])
            if o and o["kind"] == r["kind"] and abs(o["read"] - r["read"]) < 1e-9 and rows.get(w["same_as"]) and all(rows[w["same_as"]]):
                fine[i] = f"the same as {w['same_as']}, which is met"
                continue
            open_.append(f"{name}: said to be the same as {w['same_as']}, which is not a met size of the same kind and number")
            continue
        if isinstance(w, dict) and "kind" in w or SAYS.match(why):
            fine[i] = f"not in a STEP: {why or w['kind']}"
            continue
        c = next((c for c, e in (sheet.get("edges") or {}).items() if r["kind"] == "radius" and e["kind"] == "round" and abs(float(e["value"]) - r["read"]) < 1e-9 and c in followed
                  and any(math.hypot(r["at"][0] - t[0], r["at"][1] - t[1]) < 12 for t in e.get("tips", []) if "at" in r)), None)
        if c:
            fine[i] = f"the edge callout {c} has the same arrow, and the part has that radius there"
            continue
        got = [(q["verdict"], q["measured"], q.get("why"), q["view"]) for q in sizes.get(i, [])]
        if not got and "at" in r and at:
            got = [(*at(r), "under its arrow")]
        met, off = [q for q in got if q[0] == "met"], [q for q in got if q[0] == "not_met"]
        if met and not off:
            fine[i] = f"measured {met[0][1]:g} in {met[0][3]}"
        elif off and not met and (why_ := fault(i, off[0][1])):
            open_.append(f"{name}: {off[0][1]:g} on the part; see sheet_conflict: {why_}")
        elif off and not met:
            wrong.append(f"{name}: measures {off[0][1]:g} on the part, between the edges its arrows stand at ({off[0][3]}); left out because {why!r}")
        else:
            open_.append(f"{name}: left out because {why!r}" + (f"; {got[0][2] or 'two views disagree'}" if got else ""))
    return {"pass": not wrong, "left_out": len(left_out), "wrong": wrong, "settled": fine, **({"not_checked": open_} if open_ else {})}


INK = ("dimension line", "extension line", "centre line", "hidden line", "hatching", "text", "symbol")


def differences(views, explained):
    """where the views and the part differ: {"wrong": [lines plainly absent or plainly elsewhere, in a view where they add up to more than its limit], "little": [too little to tell, in mm], "ink": [drawn strokes
    that may be no edge], "said": [what was said about them], "limits": {view: {"line_mm", "limit_mm"}}, "sizes": {text: mm}}. An edge of the part that is not drawn can't be talked away; a drawn stroke can be named as
    ink that is no edge: explained [{"view", "at_px", "is": one of INK}]"""
    out, used = {"wrong": [], "little": [], "ink": [], "said": [], "limits": {}, "sizes": {}}, set()
    if not isinstance(explained, list) or any(not isinstance(q, dict) or set(q) != {"view", "at_px", "is"} or q["is"] not in INK for q in explained):
        raise BadJob(f"explained is a list of {{'view', 'at_px': the place overlay_sheet names, 'is': one of {INK}}}")
    for n, v in views.items():
        left = []
        for r in v["finds"]:
            k = next((i for i, q in enumerate(explained) if r["what"] == "no_edge" and q["view"] == v["name"] and math.dist(q["at_px"], r["at_px"]) < 8), None)
            if k is not None:
                used.add(k)
                out["said"].append(f"{n} at {r['at_px']}: {explained[k]['is']}, {r['length_mm']:g} mm")
            elif r["what"] != "not_drawn" or "smoothly" not in str(r.get("open")):          # a smooth line that is not drawn: the round it bounds has to be seen by itself
                left.append(r)
        plain = [r for r in left if "open" not in r]
        over = sum(r["length_mm"] for r in plain) > v["limit_mm"]
        out["limits"][n] = {"a_line_is_mm": v.get("line_mm"), "plain_mm": round(sum(r["length_mm"] for r in plain), 2), "limit_mm": v["limit_mm"]}
        for r in left:
            t = f"{n} at px {r['at_px']}, {r['at_mm']}: {r['say']}, over {r['length_mm']:g} mm" + (f", {r['off_mm']:g} mm off" if "off_mm" in r and r["what"] != "beside" else "")
            if "open" in r:
                t += f" ({r['open']})"
            out["sizes"][t] = r["length_mm"]
            out["wrong" if over and "open" not in r else "ink" if r["what"] == "no_edge" and "open" in r and "off_mm" not in r or "dimension" in str(r.get("open")) or "number" in str(r.get("open")) else "little"].append(t)
    idle = [q for i, q in enumerate(explained) if i not in used]
    if idle:
        out["ink"].append(f"explained: no drawn stroke without an edge is named there: {idle}")
    return out


# ------------------------------------------------------------------------------------------------ a sheet against itself
def _closes(E):
    """do these printed lengths between places of the part fit together? E: [(from, to, printed, half its last digit)]"""
    from scipy.optimize import linprog
    P = sorted({p for a, b, *_ in E for p in (a, b)})
    A, c = [], []
    for a, b, v, t in E:
        row = np.zeros(len(P))
        row[P.index(b)], row[P.index(a)] = 1, -1
        A += [row, -row]
        c += [v + t + 1e-9, t - v + 1e-9]
    return linprog(np.zeros(len(P)), A_ub=np.array(A), b_ub=c, bounds=[(None, None)] * len(P)).status == 0


def conflicts(sheet, sizes, views):
    """[{"ids", "say"}]: printed numbers of the sheet that can't all be right. Three sources: read_sheet found a number against the drawing or a chain that does not close; lengths between the same lines of the
    part, over all views, have no common set of positions (the smallest such set comes from `cad reconcile`); and two lengths from one datum that lie a printed unit off centre about the axis a third one gives,
    nearer than the sheet can draw"""
    out, read = [], sheet["readings"]
    for w in sheet.get("disagree") or []:
        if "id" in w and read.get(w["id"], {}).get("kind") in ("radius", "diameter"):          # its arrow may end at another circle beside the one meant: that is a reading to look at, not two numbers
            continue
        out.append({"ids": w.get("ids") or [w["id"]], "say": w["say"]})
    by = {}
    for i, Q in sizes.items():
        q = next((q for q in Q if q.get("on")), None)
        if q and i in read and read[i]["kind"] == "length":
            (a, b), v = q["on"]["ends"], read[i]
            by.setdefault(tuple(np.round(q["on"]["along"], 3) + 0.0), {})[i] = (round(min(a, b), 2), round(max(a, b), 2), v["read"], v["half"])
    for G in by.values():
        left = dict(G)
        while len(left) > 1 and not _closes(list(left.values())):
            P = {p: f"p{n}" for n, p in enumerate(sorted({p for e in left.values() for p in e[:2]}))}
            from .reconcile import reconcile
            quiet = lambda *a, **k: None
            r = reconcile({"points": {"O": [0, 0]}, "constraints": [{"type": "fix", "p": "O"}], "scalars": {n: p for p, n in P.items()},
                           "printed": [{"id": i, "value": f"{v:.{max(0, round(-math.log10(2 * t)))}f}", "tol_mm": t, "sum": {P[b]: 1, P[a]: -1}} for i, (a, b, v, t) in left.items()]}, ".", quiet)
            c = r["checks"]["printed_numbers_agree"]
            if c["pass"]:
                break
            for k in c["conflicts"]:
                ids = list(k["readings"])
                out.append({"ids": ids, "say": "between the same lines of the part: " + ", ".join(f"{i} = {read[i]['read']:g}" for i in ids) + ", which can't all be true"})
                for i in ids:
                    left.pop(i, None)
    wide = {n: v.get("line_mm") or 0.0 for n, v in views.items()}
    for i, Q in sizes.items():                                   # c: from the datum to an axis; a, b: from the same datum to the two sides of it
        for q in Q:
            if not q.get("axis") or i not in read:
                continue
            o = q["axis"]
            near = [(j, r, e) for j, R in sizes.items() if j != i and j in read and read[j]["kind"] == "length" for r in R if r["view"] == q["view"] and r.get("tips") and r["tips"]["along"] == o["along"]
                    for e in [r["tips"]["ends"] if abs(r["tips"]["ends"][0] - o["datum"]) < wide.get(q["view"], 0) else r["tips"]["ends"][::-1]] if abs(e[0] - o["datum"]) < wide.get(q["view"], 0)]
            c = read[i]["read"]
            for a, _, _ in near:
                for b, _, _ in near:
                    x, y = c - read[a]["read"], read[b]["read"] - c
                    if x > 0 and y > 0 and 1.01 * (read[a]["half"] + read[b]["half"] + 2 * read[i]["half"]) < abs(x - y) <= wide.get(q["view"], 0) and abs(x - y) < 0.1 * min(x, y):
                        out.append({"ids": [a, b, i], "say": f"{b} = {read[b]['read']:g} and {a} = {read[a]['read']:g} lie {y:g} and {x:g} from the axis that {i} = {c:g} gives: {abs(x - y):.4g} mm off centre, less than a line's width here. Meant to be even, one of them is wrong"})
    seen, uni = set(), []
    for c in out:
        k = frozenset(c["ids"])
        if k not in seen:
            seen.add(k)
            uni.append(c)
    return uni


def drawn_like(r, part):
    """does the sheet draw this reading as the part has it rather than as it is printed? None when the drawing is too coarse to say"""
    if r.get("measures") is None or part is None or abs(r["read"] - part) < 0.5 * r.get("resolution", np.inf):
        return None
    return abs(r["measures"] - part) < abs(r["measures"] - r["read"])


def counts(sheet, m, joined):
    """(wrong, conflict, open) for "4X dia 6": as many bores, shafts or slot ends of that size as printed"""
    wrong, clash, open_, ask = [], [], [], {}
    for i, r in sheet["readings"].items():
        if r.get("count"):
            ask.setdefault(r["read"], []).append(i)
    for v, ids in ask.items():
        need, tol = sum(sheet["readings"][i]["count"] for i in ids), max(0.02, sheet["readings"][ids[0]]["half"]) + 1e-6
        other = [i for i, r in sheet["readings"].items() if r["kind"] == "diameter" and abs(r["read"] - v) < 1e-9 and not r.get("count")]
        fit = lambda q: abs(q["d_mm"] - v) <= tol
        ways = {len([f for f in H if fit(f)]) + len([f for f in m["bosses"] if fit(f)]) for H in (m["holes"], joined)}
        if need in ways or other and max(ways) > need:
            continue
        what = f"{', '.join(ids)}: {need}X dia {v:g} is printed and the part has {' or '.join(map(str, sorted(ways)))}"
        if max(ways) > need:
            open_.append(what + ", more than that")
            continue
        r = sheet["readings"][ids[0]]
        k = (sheet.get("scales", {}).get(r.get("view")) or {}).get("px_per_unit")
        C = []
        for c in sheet.get("circles") or [] if k else []:
            if abs(2 * c["r_px"] / k - v) <= 2 * (0.9 + 4 * c["doubt_px"]) / k and c["sweep_deg"] > 200 and not any(math.dist(c["centre"], q) < 3 for q in C):
                C.append(c["centre"])
        if C and len(C) in ways:
            clash.append({"ids": ids, "say": what + f"; the sheet itself draws {len(C)} of that size"})
        else:
            wrong.append(what + (f"; the sheet draws {len(C)}" if C else ""))
    return wrong, clash, open_


def same_place(S, claimed):
    """faces that lie on a claimed one's own plane or cylinder: a number that fixes the one fixes where the other lies"""
    G = occ("GeomAbs").GeomAbs_SurfaceType

    def key(i):
        s = S.surf[i]
        if s.GetType() == G.GeomAbs_Plane:
            n = S.normal(i, 0.0, 0.0)
            return ("p", *np.round(n, 5), round(float(n @ V(s.Plane().Location())), 3))
        if s.GetType() == G.GeomAbs_Cylinder:
            a = s.Cylinder().Axis()
            d, p = V(a.Direction()), V(a.Location())
            d = d if d[int(np.argmax(np.abs(d)))] > 0 else -d
            return ("c", *np.round(d, 5), *np.round(p - (p @ d) * d, 3), round(float(s.Cylinder().Radius()), 4), S.rounds.get(i, {}).get("out"))
        return None
    clean = lambda k: k and tuple(x + 0.0 if isinstance(x, float) else x for x in k)
    have = {clean(key(i)) for i in claimed} - {None}
    return {i for i in range(len(S.faces)) if clean(key(i)) in have}


def unseen_views(sheet, views):
    """the views of the sheet that no overlay covers"""
    out = []
    for n, v in sheet["views"].items():
        if v.get("kind") != "drawing":
            continue
        a = v["box"]
        for o in views.values():
            if o.get("image_sha256") not in (None, sheet.get("image_sha256")):
                continue
            b = o["placing"]["box"]
            w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            if w > 0 and h > 0 and w * h > 0.3 * min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])):
                break
        else:
            out.append(f"{n} at {[int(c) for c in a]}")
    return out + [f"one that read_sheet was not told of, at {b}" for b in (sheet.get("views_not_named") or {}).values()]


def look_through(sheet, looks):
    """the row for the openings written down: nothing may stand in the line of sight"""
    wrong, open_, clear = [], [], []
    for i, q in (sheet.get("openings") or {}).items():
        L = sorted((v for v in looks if v.holds(q["at"])), key=lambda v: (v.box[2] - v.box[0]) * (v.box[3] - v.box[1]))
        what = f"{i} ({q.get('text') or q.get('drawn')})"
        if not L:
            open_.append(f"{what}: lies in no view that was laid over")
            continue
        p, metal = L[0].through(q["at"])
        if metal:
            a, b = metal[0]
            wrong.append(f"{what}: closed by {b - a:.2f} mm of metal at {R2(p + a * L[0].d)}")
        else:
            clear.append(i)
    return {"pass": not wrong, "open": clear, "wrong": wrong, **({"not_checked": open_} if open_ else {})}


def name_face(S, m, rays, i):
    """one face in words, with its place and what is behind it"""
    G = occ("GeomAbs").GeomAbs_SurfaceType
    s, f = S.surf[i], S.faces[i]
    kind = {G.GeomAbs_Plane: "flat", G.GeomAbs_Cylinder: "cylinder", G.GeomAbs_Cone: "cone", G.GeomAbs_Torus: "round", G.GeomAbs_Sphere: "sphere"}.get(s.GetType(), "free-form")
    r = f" R{S.rounds[i]['r']:.2f}" if i in S.rounds else ""
    g = grid(S, i, 8)
    c = np.mean([p for p, _ in g], 0) if g else S.on(i)
    p, n = min(g, key=lambda q: np.linalg.norm(q[0] - c)) if g else (S.on(i), None)
    thick = [t for t in rays.hits(p - 1e-3 * n, -n)][:1] if n is not None else []
    return f"{kind}{r} face at {R2(p)}" + (f" facing {R2(n)}" if kind == "flat" else "") + f", {f.area:.1f} mm2" + (f", {thick[0]:.2f} mm of metal behind it" if thick else "")


def cover(S, m, loose, views, rays, groups=None):
    """(row for `coverage`) when overlays are given: every face that no stated item explains has to be seen on the sheet"""
    yes, no = settled(views)
    alike, said = set(), []
    for c, ids in (groups or {}).items():                        # rounds and chamfers of one callout: when the views vouch for half of them or more, the rest (a mouth on the far side) is taken to be the same
        seen, rest = [i for i in ids if i in yes], [i for i in ids if i in loose and i not in yes and i not in no]
        if rest and len(seen) >= max(1, len(ids) / 2):
            alike |= set(rest)
            said.append(f"{c}: {len(rest)} of {len(ids)} faces are seen in no view and taken to be like the {len(seen)} that are, first {name_face(S, m, rays, rest[0])}")
    loose = [i for i in loose if i not in alike]
    bad = [i for i in loose if i in no and i not in yes]
    open_ = sorted((i for i in loose if i not in yes and i not in bad), key=lambda i: -S.faces[i].area)
    good = [yes[i] for i in loose if i in yes]
    say = lambda ids: [name_face(S, m, rays, i) for i in ids[:12]] + ([f"and {len(ids) - 12} more"] if len(ids) > 12 else [])
    open_ = bad + open_
    return {"pass": True, "faces": m["faces"], "faces_no_requirement_explains": len(loose), "seen_on_the_sheet": len(good), "good_to_mm": round(max(good), 2) if good else None, **({"assumed": said} if said else {}),
            **({"drawn_otherwise": [f"{w} (in {', '.join(no[i])})" for w, i in zip(say(bad), bad)]} if bad else {}),
            **({"not_checked": [f"{len(open_)} faces that no number explains and no view shows where the part has them: where they lie is not known from the sheet", *say(open_)]} if open_ else {})}
