"""Is every radius and chamfer callout of the sheet on the part? The `edge_callouts_placed` check of part_check, run whenever it is given "sheet" (read_sheet's found.json, callouts as in edge_notes.py).

  "edge_places": {"rim": {"at": [[x, y, z], ...]}}      for a count: a point on each place or on the corner it cut off, in the STEP's coordinates. Needed when the places run into each other, or when the count comes up short
                 {"pk": {"within": [[[x0, y0, z0], [x1, y1, z1]], ...]}}   for a scope with "only": the boxes that hold the edges the text means
  "edge_exempt": [{"at": [x, y, z] or a list, "why": "..."}]   a sharp edge that a scope covers and the sheet draws sharp: the whole smooth run of edges through that point
                 {"face": [x, y, z], ...} every edge of that face;  {"hole": 8, ...} the mouths of every hole and boss of that diameter;  {"radius": 4, ...} rounds of a size no callout states
                 "for": "rim" limits it to one callout. Each must catch something, each needs a reason, and each comes back in the verdict with its count and length

How it looks. An edge is sharp when the outward normals of its two faces differ by 5 degrees or more along it; outside or inside follows from which way they open. A round is a face with one radius of
curvature all over: cylinder, torus, sphere, or a free-form face whose strongest curvature is the same everywhere (that is how kernels write most fillets). A full bore or shaft is none, and under a scope neither is a
wall that merely is part of a cylinder: a round has to join two faces smoothly. A chamfer is a
strip of even width between two faces it makes the same turn with.
  count    that many separate places with the stated size. Rounds of one size that run into each other are one place. Two callouts of one size need the sum
  scope    over the WHOLE part: no sharp edge of that side left that is neither the rim of a stated chamfer nor exempted, and no round of that side with a size nobody stated
  radii    no round on the part, of either side, with a size nobody stated
`rounds_no_callout_covers` lists the rounds on the part that the sheet does not explain. They fail only under a scope: elsewhere a drawing may leave a size to be scaled.
Where the arrow points is only looked at when part_check is given "overlay" (the views laid over): then every counted callout has to stand under its own arrowhead, in `tips` of found.json. A head that
was found and stands on another size, or on a sharp edge, fails; a place given by hand that does not fit is listed under `arrows_followed`, and the run is then not fully checked. So is an edge let off by
"edge_exempt" from a scope the sheet prints (`edges_let_off`). Without "overlay", give "at".
Not seen: rounds of changing radius, which are listed under `free_form`."""
import math

import numpy as np

from phlasma.core.jobs import BadJob
from ._occ import occ

SHARP = 5.0            # degrees: MY CHOICE. Faces that should be tangent come out of a kernel within a fraction of a degree, a 6 degree draft is meant
NEAR = 1.0             # mm: an exemption's point lies this near its edge
SIDE = {"outside": (True,), "inside": (False,), "all": (True, False), "radii": (True, False)}
V = lambda p: np.array([p.X(), p.Y(), p.Z()], float)
R3 = lambda p: [round(float(x), 3) + 0.0 for x in p]
unit = lambda v: v / max(1e-300, float(np.linalg.norm(v)))


class Skin:
    """the sharp edges, rounds and face neighbours of a shape"""
    def __init__(self, shape, full=()):
        """full: numbers of the faces that are whole bores and shafts, which are no rounds"""
        self.faces = list(shape.faces())
        self.surf = [occ("BRepAdaptor").BRepAdaptor_Surface(f.wrapped) for f in self.faces]
        self.rev = [f.wrapped.Orientation() == occ("TopAbs").TopAbs_Orientation.TopAbs_REVERSED for f in self.faces]
        self.sharp, self.soft, self.free = [], [], []
        self._edges()
        self.rounds = {}
        for i in range(len(self.faces)):
            q = self._round(i)
            if q == "free":
                self.free.append(i)
            elif q:
                self.rounds[i] = {**q, "full": i in full, "sides": []}
        for x in self.soft:
            for i, n in zip(x["faces"], x["nn"]):
                q = self.rounds.get(i)          # does the face run on smoothly here along its length? Going round its curve the normal turns by 1/r a mm; along a long side it hardly does
                if q and (self.surf[i].GetType() == occ("GeomAbs").GeomAbs_SurfaceType.GeomAbs_Sphere or np.linalg.norm(n[0] - n[3]) * q["r"] < 0.5 * np.linalg.norm(x["pts"][0] - x["pts"][3])):
                    q["sides"].append(n[0])
        for q in self.rounds.values():          # a round joins two faces; the wall of a barrel or of an arc-shaped pocket end joins none
            q["joins"] = not q["full"] and any(a @ b < math.cos(math.radians(SHARP)) for k, a in enumerate(q["sides"]) for b in q["sides"][:k])

    def normal(self, i, u, v):
        p, a, b = occ("gp").gp_Pnt(), occ("gp").gp_Vec(), occ("gp").gp_Vec()
        self.surf[i].D1(u, v, p, a, b)
        return unit(np.cross(V(a), V(b))) * (-1 if self.rev[i] else 1)

    def _edges(self):
        A, T, B = occ("TopAbs"), occ("TopExp"), occ("BRepAdaptor")
        EDGE, REV, cast = A.TopAbs_ShapeEnum.TopAbs_EDGE, A.TopAbs_Orientation.TopAbs_REVERSED, occ("TopoDS").TopoDS
        cast = getattr(cast, "Edge_s", None) or cast.Edge
        m = {}
        for i, f in enumerate(self.faces):
            x = T.TopExp_Explorer(f.wrapped, EDGE)
            while x.More():
                e = cast(x.Current())
                if not occ("BRep").BRep_Tool.Degenerated_s(e):
                    m.setdefault(hash(e), []).append((i, e))
                x.Next()
        for uses in m.values():
            if len(uses) != 2 or uses[0][0] == uses[1][0]:          # a seam
                continue
            (i, e), (j, g) = uses
            c = B.BRepAdaptor_Curve(e)
            a, b = c.FirstParameter(), c.LastParameter()
            ci, cj = B.BRepAdaptor_Curve2d(e, self.faces[i].wrapped), B.BRepAdaptor_Curve2d(g, self.faces[j].wrapped)
            best, P, N = (0.0, 0.0), [], ([], [])
            for s in (.5, .04, .96, .27, .73):
                t, p, d = a + (b - a) * s, occ("gp").gp_Pnt(), occ("gp").gp_Vec()
                c.D1(t, p, d)
                P.append(V(p))
                tan = unit(V(d)) * (-1 if e.Orientation() == REV else 1)
                u, w = ci.Value(t), cj.Value(t)
                n, k = self.normal(i, u.X(), u.Y()), self.normal(j, w.X(), w.Y())
                N[0].append(n), N[1].append(k)
                turn = math.degrees(math.atan2(np.linalg.norm(np.cross(n, k)), n @ k))
                if turn > best[0]:
                    best = (turn, float(np.cross(n, tan) @ k))          # n x tan points out of the edge into face i: below the other face's plane at an outside edge
            row = {"pts": P, "faces": (i, j), "edge": e, "turn": best[0], "mid": P[0], "nn": N}
            if best[0] < SHARP:
                self.soft.append(row)
                continue
            ends = []
            for s, o in ((a, 1), (b, -1)):
                p, d = occ("gp").gp_Pnt(), occ("gp").gp_Vec()
                c.D1(s, p, d)
                ends.append((V(p), unit(V(d)) * o))
            L = occ("GCPnts").GCPnts_AbscissaPoint.Length_s(c)
            self.sharp.append({**row, "out": best[1] < 0, "length": float(L), "ends": ends})

    def _round(self, i):
        """{"r", "out"} | "free" | None"""
        G, s = occ("GeomAbs").GeomAbs_SurfaceType, self.surf[i]
        t = s.GetType()
        if t in (G.GeomAbs_Plane, G.GeomAbs_Cone):
            return None
        r = (float(s.Cylinder().Radius()) if t == G.GeomAbs_Cylinder else float(s.Torus().MinorRadius()) if t == G.GeomAbs_Torus else float(s.Sphere().Radius()) if t == G.GeomAbs_Sphere else None)
        k = []
        u0, u1, v0, v1 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()
        q = occ("BRepLProp").BRepLProp_SLProps(s, 2, 1e-9)
        for a in (.15, .35, .5, .65, .85):
            for b in (.15, .35, .5, .65, .85):
                q.SetParameters(u0 + a * (u1 - u0), v0 + b * (v1 - v0))
                if not q.IsCurvatureDefined():
                    continue
                c = (q.MaxCurvature(), q.MinCurvature())
                k.append(max(c, key=abs) if r is None else min(c, key=lambda x: abs(abs(x) - 1 / r)))
        if not k:
            return "free"
        k = np.array(k) * (-1 if self.rev[i] else 1)          # counted against the outward normal: below zero where the surface bulges out
        m = float(np.median(k))
        if r is None:
            if abs(m) < 1e-6:
                return None if np.abs(k).max() < 1e-4 else "free"
            if np.abs(k / m - 1).max() > 0.03:
                return "free"
            r = 1 / abs(m)
        return {"r": r, "out": m < 0}

    def places(self, ids):
        """these faces in groups that run into each other smoothly with one radius and one side"""
        up = {i: i for i in ids}

        def root(i):
            while up[i] != i:
                i = up[i]
            return i
        for e in self.soft:
            i, j = e["faces"]
            if i in up and j in up and self.rounds[i]["out"] == self.rounds[j]["out"] and abs(self.rounds[i]["r"] / self.rounds[j]["r"] - 1) < 0.02:
                up[root(i)] = root(j)
        out = {}
        for i in ids:
            out.setdefault(root(i), []).append(i)
        return list(out.values())

    def chains(self, xs):
        """sharp edges in runs that carry on without a corner"""
        ends, up = {}, list(range(len(xs)))

        def root(i):
            while up[i] != i:
                i = up[i]
            return i
        for n, x in enumerate(xs):
            for p, d in x["ends"]:
                ends.setdefault(tuple(np.round(p, 3) + 0.0), []).append((n, d))
        for q in ends.values():
            for a in range(len(q)):
                for b in range(a):
                    if q[a][1] @ q[b][1] < -0.985 and xs[q[a][0]]["out"] == xs[q[b][0]]["out"]:
                        up[root(q[a][0])] = root(q[b][0])
        out = {}
        for n in range(len(xs)):
            out.setdefault(root(n), []).append(xs[n])
        return list(out.values())

    def arcs(self, fits):
        """circular edges (no full circles) of a size, and in groups about one axis"""
        out, by = [], {}
        for x in self.sharp + self.soft:
            c = occ("BRepAdaptor").BRepAdaptor_Curve(x["edge"])
            if c.GetType() == occ("GeomAbs").GeomAbs_CurveType.GeomAbs_Circle and abs(c.LastParameter() - c.FirstParameter()) < 6.2 and fits(float(c.Circle().Radius())):
                d, p = V(c.Circle().Axis().Direction()), V(c.Circle().Axis().Location())
                d = d if d[int(np.argmax(np.abs(d)))] > 0 else -d
                out.append(x["edge"])
                by.setdefault(tuple(np.round(np.r_[d, p - (p @ d) * d], 2) + 0.0), []).append(x["edge"])
        return out, list(by.values())

    def shape(self, f):
        return self.faces[f].wrapped if isinstance(f, int) else f

    def on(self, i):
        """a point on face i, or on an edge"""
        if not isinstance(i, int):
            c = occ("BRepAdaptor").BRepAdaptor_Curve(i)
            return V(c.Value((c.FirstParameter() + c.LastParameter()) / 2))
        return np.array(tuple(self.faces[i].center()), float) if i not in self.rounds else self._inner(i)

    def _inner(self, i):
        s = self.surf[i]
        return V(s.Value((s.FirstUParameter() + s.LastUParameter()) / 2, (s.FirstVParameter() + s.LastVParameter()) / 2))

    def chamfers(self, v, angle, tol):
        """{face: outside?} of the strips that cut a corner back by v at this angle"""
        by, out = {}, {}
        for x in self.sharp:
            for i in x["faces"]:
                by.setdefault(i, []).append(x)
        for i, xs in by.items():
            if i in self.rounds and not self.rounds[i]["full"]:
                continue
            for n, x in enumerate(xs):
                for y in xs[:n]:
                    if x["out"] != y["out"] or i in out or max(x["turn"], y["turn"]) > 89:
                        continue
                    a, b = (next(j for j in z["faces"] if j != i) for z in (x, y))
                    w = [distance(p, y["edge"]) for p in x["pts"][:1] + x["pts"][3:]]
                    if a == b and not (x["length"] and y["length"]) or max(w) - min(w) > 0.02 * max(w) + 1e-4:
                        continue
                    T = math.radians(x["turn"] + y["turn"])
                    leg = {n_: w[0] * math.sin(math.radians(z["turn"])) / max(1e-9, math.sin(T)) for n_, z in (("x", y), ("y", x))}          # law of sines in the corner that was cut off
                    if angle == 45 and abs(math.degrees(T) - 90) < 1:
                        ok = all(abs(q - v) <= tol for q in leg.values())
                    elif angle == 45:
                        ok = any(abs(q - v) <= tol for q in leg.values())
                    else:
                        ok = any(abs(leg[q] - v) <= tol for q in leg) and min(abs(x["turn"] - angle), abs(y["turn"] - angle)) < 0.5
                    if ok:
                        out[i] = x["out"]
        return out

    def strips(self, ids):
        """chamfer faces in groups that share an edge"""
        up = {i: i for i in ids}

        def root(i):
            while up[i] != i:
                i = up[i]
            return i
        for e in self.soft + self.sharp:
            i, j = e["faces"]
            if i in up and j in up:
                up[root(i)] = root(j)
        out = {}
        for i in ids:
            out.setdefault(root(i), []).append(i)
        return list(out.values())


def distance(p, shape):
    v = occ("BRepBuilderAPI").BRepBuilderAPI_MakeVertex(occ("gp").gp_Pnt(*map(float, p))).Vertex()
    return float(occ("BRepExtrema").BRepExtrema_DistShapeShape(v, shape).Value())


def _points(q, what):
    a = q if isinstance(q, list) and q and isinstance(q[0], (list, tuple)) else [q]
    try:
        a = [np.array(p, float) for p in a]
        assert a and all(p.shape == (3,) and np.isfinite(p).all() for p in a)
    except (TypeError, ValueError, AssertionError):
        raise BadJob(f"{what}: a place is [x, y, z] in the STEP's coordinates, or a list of them")
    return a


def _boxes(q, what):
    try:
        b = np.array(q, float)
        b = b[None] if b.ndim == 2 else b
        assert b.ndim == 3 and b.shape[1:] == (2, 3) and np.isfinite(b).all() and (b[:, 0] < b[:, 1]).all()
    except (TypeError, ValueError, AssertionError):
        raise BadJob(f"{what}: within is a list of boxes [[x0, y0, z0], [x1, y1, z1]], the smaller corner first")
    return b


def _exempt(given, ids):
    out = []
    for n, x in enumerate(given or []):
        what = f"edge_exempt {n + 1}"
        kind = [k for k in ("at", "face", "hole", "radius") if isinstance(x, dict) and k in x]
        if len(kind) != 1 or set(x) - {kind[0], "why", "for"}:
            raise BadJob(f"{what}: names one place, by 'at', 'face', 'hole' or 'radius', with a 'why' (and 'for' one callout); got {x!r}"[:300])
        if len(str(x.get("why") or "").strip()) < 8:
            raise BadJob(f"{what}: needs a reason in words: 'why'")
        if "for" in x and x["for"] not in ids:
            raise BadJob(f"{what}: there is no callout {x['for']!r}")
        k = kind[0]
        if k in ("hole", "radius") and not (isinstance(x[k], (int, float)) and not isinstance(x[k], bool) and x[k] > 0):
            raise BadJob(f"{what}: {k} is a size in mm")
        out.append({"kind": k, "where": _points(x[k], what) if k in ("at", "face") else float(x[k]), "why": str(x["why"]).strip(), "for": x.get("for"), "edges": {}, "rounds": set(), "of": set()})
    return out


def _nearest(S, near, v, p, everything, good):
    """the arrow stops short of its line, or its place was read off by eye: is the round nearest to it, within 12 px, of that size, and no other sharp edge nearer?"""
    if near.on_the_cut(v, p, 3.5):
        return False
    g = near(v, p, everything, 12.0)
    if not g or g[0][1] not in good:
        return False
    if S.rounds.get(g[0][1], {}).get("r", 0.0) * v.k > 12:          # an edge that was not rounded would stand 5 px off or more
        return True
    own = {hash(e["edge"]) for e in S.sharp if set(e["faces"]) & {f for _, f in g if f in good}}
    return not any(d < g[0][0] for d, e in near(v, p, [e["edge"] for e in S.sharp if hash(e["edge"]) not in own], g[0][0]))


def under_arrows(S, C, places, under, done):
    """(what is wrong, what is open, {callout: faces}): does each counted callout stand where its arrow points? places: {callout: faces or edges of that size}; under: (views, sheet_evidence.Under)"""
    from .sheet_evidence import AT
    wrong, open_, views, near = [], [], *under
    everything = [f for f, q in S.rounds.items() if not q["full"]]
    for i, q in C.items():
        if "count" not in q or not q.get("tips"):
            continue
        what, hit = f"{i} ({q.get('text') or q['drawn']})", 0
        for x, y, exact in q["tips"]:
            p = np.array([x, y], float)
            L = sorted((v for v in views if v.holds(p, 12)), key=lambda v: (v.box[2] - v.box[0]) * (v.box[3] - v.box[1]))
            if not L:
                open_.append(f"{what}: its arrow at [{x:g}, {y:g}] lies in no view that was laid over")
                continue
            reach = AT[0 if exact else 1]
            if any(near(v, p, places[i], reach) for v in L):
                hit += 1
                continue
            if any(_nearest(S, near, v, p, everything, places[i]) for v in L):
                hit += 1
                continue
            wide = lambda v: reach + min(25.0, 0.42 * float(q["value"]) * v.k)          # a corner that was not rounded, or otherwise, stands this far from the arc the arrow touches
            g, v = next(((g, v) for v in L for g in [near(v, p, everything, wide(v))] if g), (None, None))
            if g:
                found = f"stands R{S.rounds[g[0][1]]['r']:.3f}, at {R3(S.on(g[0][1]))}"
            else:
                g, v = next(((g, v) for v in L for g in [near(v, p, [e["edge"] for e in S.sharp], wide(v))] if g), (None, None))
                found = f"the edge is sharp, at {R3(S.on(g[0][1]))}" if g else None
                if not g and (c := next((c for v in L for c in [near.on_the_cut(v, p, reach)] if c), None)):
                    found = f"the cut runs over faces without a round, at {R3(S.on(min(c, key=c.get)))}"
            # a place given by hand that no arrowhead was found at may be a few px off: that is no proof against the part
            by = any(near(v, p, places[i], 25.0) for v in L)       # one of the right size stands close by: then the tip may have been read off wrong, and that is no proof against the part
            (wrong if exact and found and not by else open_).append(f"{what}: under its arrow at [{x:g}, {y:g}] " + (found if found else f"no edge or round of the part stands within {reach:g} px")
                                                                                              + ("" if exact and not by else ". If that is not the arrow's tip, give the tip"))
        if hit and i in done:
            done[i]["under_its_arrows"] = hit
    return wrong, open_


def against_edges(shape, sheet, m, claimed=(), places=None, exempt=None, under=None):
    """one check row. sheet: read_sheet's report; m: part_check.measure(shape); claimed: faces other requirements measured"""
    from .stated_dims import printed
    C, open_, bad = sheet.get("edges"), list(sheet.get("edges_open") or []), []
    places = places or {}
    if not isinstance(places, dict) or exempt is not None and not isinstance(exempt, list):
        raise BadJob("edge_places is {callout id: {'at' | 'within'}}, edge_exempt a list")
    if C is None:
        return {"pass": False, "callouts": 0, "open": open_ or ["this found.json is from a run without 'edges' and 'general_notes': read_sheet again with both"]}
    lost = sorted(set(places) - set(C))
    if lost:
        raise BadJob(f"edge_places: no callout {lost}; known: {sorted(C)}")
    full = {i for k in ("holes", "bosses") for f in m[k] for i in f["faces"]}
    S = Skin(shape, full)
    X = _exempt(exempt, C)
    size = {i: printed({"id": i, "value": q["value"]}) for i, q in C.items() if q["kind"] != "break"}
    fits = lambda r, i: abs(r - size[i][0]) <= size[i][1] + 1e-4
    rounds = {i: q for i, q in S.rounds.items()}
    cham = {i: S.chamfers(size[i][0], q["angle"], size[i][1]) for i, q in C.items() if q["kind"] == "chamfer"}
    strip = {f for q in cham.values() for f in q}
    read = [(r["read"] / (2 if r["kind"] == "diameter" else 1)) for r in sheet["readings"].values() if r["kind"] in ("radius", "diameter")]
    known = {f for f, q in rounds.items() if q["full"] or f in claimed or any(abs(q["r"] - r) <= 0.02 for r in read) or any(fits(q["r"], i) for i, c in C.items() if c["kind"] == "round")}
    done, seen, sized = {}, [], {}

    # ---- counted places
    for i, q in C.items():
        if "count" not in q:
            continue
        P = places.get(i, {})
        if not isinstance(P, dict) or set(P) - {"at"}:
            raise BadJob(f"edge_places {i}: a counted callout takes 'at', a point on each place")
        good = [f for f, r in rounds.items() if fits(r["r"], i)] if q["kind"] == "round" else list(cham[i])
        groups = S.places(good) if q["kind"] == "round" else S.strips(good)
        what = f"{i} ({q.get('text') or q['drawn']})"
        sized[i] = [*good, *(S.arcs(lambda r: fits(r, i))[0] if q["kind"] == "round" else [])]
        if q["kind"] == "round" and not good:          # a radius in a plan view may belong to a drawn line, such as the rim of a round along a curved wall, and no face has it
            good, groups = S.arcs(lambda r: fits(r, i))
            if good:
                seen.append(f"{what}: no face has this radius; measured on {len(good)} edge lines, {len(groups)} centres")
        if "at" in P:
            hit, reach = [], min(2.5, max(0.25, 0.75 * size[i][0]))          # the sharp corner that was cut off lies 0.41 r (an edge) or 0.73 r (a cube's corner) above the round
            for p in _points(P["at"], f"edge_places {i}"):
                d = sorted(((distance(p, S.shape(f)), f) for f in good), key=lambda q: q[0])
                if not d or d[0][0] > reach:
                    near = sorted((distance(p, S.faces[f].wrapped), f) for f in rounds if not rounds[f]["full"])
                    open_.append(f"{what}: none of that size at {R3(p)}" + (f"; the round there is R{rounds[near[0][1]]['r']:.3f}" if near and near[0][0] < reach else ""))
                elif d[0][1] in hit:
                    open_.append(f"{what}: {R3(p)} is a place already named")
                else:
                    hit.append(d[0][1])
            if len(hit) != q["count"] and len(_points(P["at"], i)) != q["count"]:
                open_.append(f"{what}: {q['count']} places stated, {len(_points(P['at'], i))} named")
            done[i] = {"places": len(hit), "asked": q["count"]}
            continue
        if "same_as" in q:
            done[i] = {"same_as": q["same_as"]}
            continue
        same = [j for j, c in C.items() if "count" in c and "same_as" not in c and "at" not in places.get(j, {}) and c["kind"] == q["kind"] and c.get("angle") == q.get("angle") and abs(size[j][0] - size[i][0]) < 1e-9]
        need = sum(C[j]["count"] for j in same)
        done[i] = {"places": len(groups), "asked": need, **({"together_with": [j for j in same if j != i]} if len(same) > 1 else {})}
        if len(groups) < need and same[0] == i:
            open_.append(f"{what}: {need} places asked, {len(groups)} on the part" + (f", at {', '.join(str(R3(S.on(g[0]))) for g in groups[:8])}" if groups else "")
                         + (f". They are {len(good)} faces that run into each other: name the places in edge_places" if len(good) >= need else "") + (". If one of them repeats the other, say so with same_as" if len(same) > 1 else ""))

    # ---- scopes, over the whole part
    for i, q in C.items():
        if "scope" not in q:
            continue
        if "same_as" in q:
            done[i] = {"same_as": q["same_as"]}
            continue
        P, what = places.get(i, {}), f"{i} ({q.get('text') or q['drawn']})"
        if not isinstance(P, dict) or set(P) - {"within"}:
            raise BadJob(f"edge_places {i}: a scope takes 'within', the boxes that hold what the text means")
        if ("within" in P) != ("only" in q):
            if "only" in q:
                open_.append(f"{what}: the text limits it to {q['only']!r}; say where that is: edge_places {{{i!r}: {{'within': boxes}}}}")
                continue
            raise BadJob(f"edge_places {i}: 'within' is for a callout whose own text limits it: read_sheet's 'only'")
        B = _boxes(P["within"], f"edge_places {i}") if "within" in P else None
        inside = lambda p: B is None or bool(((B[:, 0] - 1e-6 <= p) & (p <= B[:, 1] + 1e-6)).all(1).any())
        side = SIDE[q["scope"]]
        all_ = [] if q["scope"] == "radii" else [x for x in S.sharp if x["out"] in side and not set(x["faces"]) & strip]
        xs = [x for x in all_ if inside(x["mid"])]
        other = {f for f, r in rounds.items() if r["joins"] and r["out"] in side and f not in known and inside(S.on(f))}
        if B is not None:
            n_ = len(all_) - len(xs)
            seen.append(f"{what}: {n_} sharp edges of that side, {sum(x['length'] for x in all_) - sum(x['length'] for x in xs):.1f} mm, lie outside the boxes given and were not asked for")
        runs, kept = S.chains(xs), []
        for g in runs:
            for z in X:
                if z["for"] in (None, i) and _caught(S, z, g, m):
                    for x in g:
                        z["edges"][x["edge"]] = x["length"]
                    z["of"].add(i)
                    break
            else:
                kept.append(g)
        for z in X:
            if z["kind"] == "radius" and z["for"] in (None, i):
                z["rounds"] |= {f for f in other if abs(rounds[f]["r"] - z["where"]) <= 0.02}
        other -= {f for z in X if z["for"] in (None, i) for f in z["rounds"]}
        made = [f for f, r in rounds.items() if not r["full"] and r["out"] in side and fits(r["r"], i)] if q["kind"] == "round" else [f for f, o in cham[i].items() if o in side]
        done[i] = {"scope": q["scope"], "faces_with_it": len(made), "sharp_edges_left": sum(map(len, kept)), "sharp_mm_left": round(sum(x["length"] for g in kept for x in g), 2)}
        for g in sorted(kept, key=lambda g: -sum(x["length"] for x in g)):
            x = max(g, key=lambda x: x["length"])
            bad.append({"callout": i, "at": R3(x["mid"]), "length_mm": round(sum(y["length"] for y in g), 2), "edges": len(g), "side": "outside" if x["out"] else "inside", "turns_deg": round(x["turn"], 1)})
        if kept:
            open_.append(f"{what}: {done[i]['sharp_edges_left']} {'' if q['scope'] == 'all' else q['scope'] + ' '}edges in {len(kept)} runs, {done[i]['sharp_mm_left']} mm in all, are sharp, the longest at "
                         + ", ".join(f"{b['at']} ({b['length_mm']} mm)" for b in [b for b in bad if b["callout"] == i][:6]) + (" ..." if len(kept) > 6 else ""))
        if other:
            open_.append(f"{what}: rounds of a size no callout states: " + "; ".join(_sizes(S, other)) + ". The wrong radius, or a callout (or 'drawn' one) missing from the list")
        if not made and not xs and not any(z["edges"] for z in X):
            open_.append(f"{what}: not one place on the part has it, and no edge is left that could")
    if under:
        w, o = under_arrows(S, C, sized, under, done)
        open_ += w
        arrows = o
        spared = [f"{i} ({C[i]['text']}): {len(z['edges'])} sharp edges, {sum(z['edges'].values()):.1f} mm, at {z['kind']} {[R3(p) for p in z['where'][:3]] if isinstance(z['where'], list) else z['where']}, were let off because {z['why']!r}. The sheet asks for it there, and only the job says otherwise"
                  for z in X for i in sorted(z["of"]) if C[i].get("text")]
    idle = [n + 1 for n, z in enumerate(X) if not z["edges"] and not z["rounds"]]
    if idle:
        open_.append(f"edge_exempt {idle}: catches no sharp edge (or round) that a scope asks for; take it out, or give the right place")
    exempted = [{"why": z["why"], z["kind"]: [R3(p) for p in z["where"]] if isinstance(z["where"], list) else z["where"], "edges": len(z["edges"]), "length_mm": round(sum(z["edges"].values()), 2),
                 **({"rounds": len(z["rounds"])} if z["rounds"] else {})} for z in X]
    seen += [f"exempted: {z['edges']} edges, {z['length_mm']} mm" + (f", {z['rounds']} rounds" if "rounds" in z else "") + f": {z['why']}" for z in exempted]
    seen += [f"{i}: {q['text']!r} is not something a model shows" for i, q in C.items() if q["kind"] == "break"]
    more = {i: d["places"] for i, d in done.items() if d.get("asked") and d["places"] > d["asked"] and "scope" not in d and not any(c.get("scope") and c["kind"] == C[i]["kind"] and abs(size[j][0] - size[i][0]) < 1e-9 for j, c in C.items() if j in size)}
    told = {f for i, q in C.items() if q["kind"] == "round" and q.get("text") and i not in more for f in rounds if fits(rounds[f]["r"], i) and ("scope" in q or f in sized.get(i, ()))}
    return {"pass": not open_, **({"_told": told, "_arrows": arrows, "_spared": spared, "_groups": {i: [f for f in G if isinstance(f, int)] for i, G in sized.items() if i not in more}} if under else {}), "callouts": len(C), "placed": done, "open": open_, **({"sharp": bad[:60], "sharp_runs": len(bad)} if bad else {}), "exempted": exempted, "rounds_no_callout_covers": _sizes(S, {f for f, q in rounds.items() if q["joins"]} - known),
            **({"more_places_than_asked": more} if more else {}), **({"free_form": {"faces": len(S.free), "at": [R3(S._inner(f)) for f in S.free[:12]]}} if S.free else {}), **({"not_checked": "; ".join(seen)} if seen else {})}


def _sizes(S, ids):
    """['R2.400 inside, 14 places, e.g. at [..]', ...]"""
    by = {}
    for g in S.places(sorted(ids)):
        q = S.rounds[g[0]]
        by.setdefault((round(q["r"], 2), q["out"]), []).append(g)
    return [f"R{S.rounds[G[0][0]]['r']:.3f} {'outside' if o else 'inside'}, {len(G)} place{'s' if len(G) > 1 else ''}, e.g. at {R3(S.on(G[0][0]))}" for (_, o), G in sorted(by.items(), key=lambda kv: -len(kv[1]))]


def _caught(S, z, run, m):
    """does exemption z name this run of sharp edges?"""
    if z["kind"] == "at":
        return any(_close(p, x) and distance(p, x["edge"]) <= NEAR for p in z["where"] for x in run)
    if z["kind"] == "face":
        z.setdefault("faces", [min(range(len(S.faces)), key=lambda f: distance(p, S.faces[f].wrapped)) for p in z["where"]])
        return any(f in x["faces"] for f in z["faces"] for x in run)
    if z["kind"] == "hole":
        f = {i for k in ("holes", "bosses") for h in m[k] if abs(h["d_mm"] - z["where"]) <= 0.02 for i in h["faces"]}
        return any(set(x["faces"]) & f for x in run)
    return False


def _close(p, x):
    return np.linalg.norm(p - x["mid"]) <= x["length"] + NEAR
