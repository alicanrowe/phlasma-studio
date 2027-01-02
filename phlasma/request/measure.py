"""Read a finished part back: what holes, bosses, faces, slots, pockets and walls does this solid really have?

    M = Measured(solid)          a build123d solid, or
    M = Measured.from_step(path) a STEP file
    M.cyls    [{"kind": "hole"|"boss", "d", "axis": [x,y,z] unit, "lo", "hi" (along axis), "at": point of the axis line, "length", "arc_deg", "ends": (lo end, hi end)}]
              an end is "open", "closed" (flat or conical floor) or "step" (a smaller hole or a shoulder goes on)
    M.planes  [{"n", "w" (offset along n), "poly" (shapely, in the plane's u, v), "area"}]
    M.cones, M.bbox, M.volume, M.bodies, M.valid
    M.section(n, w), M.slot_at(...), M.cavity_at(...), M.pad_at(...), M.holes_near(...), M.walls(), M.min_wall(), M.inside_corners(), M.concave_edges()

This module never sees the feature tree, its parameters or the candidate. A caller may say WHERE to look (a face, a point); every size returned is read from the
B-rep, so it is an independent check of the generator. Curved outlines are sampled at 33 points an arc, extremes included, which is exact for widths and lengths and
within 0.2 % for areas. Wall thickness of curved walls is sampled by rays, so a thin spot smaller than the sampling can be missed: `min_wall` says how many rays it used."""
import math

import numpy as np

AX = {"x": 0, "y": 1, "z": 2}
UV = {0: (1, 2), 1: (0, 2), 2: (0, 1)}          # CONTRACT.md face axes: +-x -> (y, z), +-y -> (x, z), +-z -> (x, y)
EPS = 1e-3                                      # mm: coaxial, coplanar and touching mean "within this"


def normal(s):
    """"-x" -> unit vector"""
    v = np.zeros(3)
    v[AX[s[1]]] = -1.0 if s[0] == "-" else 1.0
    return v


def basis(n):
    """(u, v) unit vectors of a plane with normal n: the contract's axes for axis-aligned planes, any pair otherwise; the same pair for n and -n"""
    n = np.asarray(n, float)
    k = int(np.argmax(np.abs(n)))
    if abs(n[k]) > 1 - 1e-9:
        return tuple(np.eye(3)[i] for i in UV[k])
    n = n * (1.0 if n[k] > 0 else -1.0)
    u = np.cross(n, np.eye(3)[int(np.argmin(np.abs(n)))])
    u /= np.linalg.norm(u)
    return u, np.cross(n, u)


def _v(p):
    return np.array([p.X, p.Y, p.Z])


def _canon(d):
    """a line has no sense: make the largest component positive"""
    return d if d[int(np.argmax(np.abs(d)))] > 0 else -d


def _ring(wire, u, v):
    """a wire as (N, 2) points, edges chained by their end points"""
    parts = []
    for e in wire.edges():
        n = 2 if e.geom_type.name == "LINE" else 33
        parts.append(np.array([_v(e.position_at(t)) for t in np.linspace(0, 1, n)]) @ np.column_stack([u, v]))
    out = [parts.pop(0)]
    while parts:
        end = out[-1][-1]
        gaps = [min((np.linalg.norm(p[0] - end), 0), (np.linalg.norm(p[-1] - end), 1)) for p in parts]
        i = min(range(len(parts)), key=lambda j: gaps[j])
        p = parts.pop(i)
        out.append(p[::-1] if gaps[i][1] else p)
    # the first edge may have been walked backwards
    if len(out) > 1 and np.linalg.norm(out[0][-1] - out[1][0]) > 1e-3 and np.linalg.norm(out[0][0] - out[1][0]) < 1e-3:
        out[0] = out[0][::-1]
    q = np.vstack(out)                                       # each corner comes twice, 1e-15 apart: left in, that is a self-crossing and the whole face is thrown away
    q = q[np.append(True, np.linalg.norm(np.diff(q, axis=0), axis=1) > 1e-7)]
    return q[:-1] if len(q) > 3 and np.linalg.norm(q[0] - q[-1]) < 1e-7 else q


def _poly(face, u, v):
    from shapely.geometry import Polygon
    inner = [_ring(w, u, v) for w in face.inner_wires()]
    # an inner wire of one straight edge (a seam or a scar left by a fillet that runs out in the face) bounds no hole
    p = Polygon(_ring(face.outer_wire(), u, v), [q for q in inner if len(q) > 2 and Polygon(q).area > 1e-9])
    return p if p.is_valid else p.buffer(0)


def _geoms(g):
    return [x for x in getattr(g, "geoms", [g]) if not x.is_empty and x.area > 0]


class Measured:
    def __init__(self, solid):
        from build123d import GeomType as G
        bodies = solid.solids()
        self.bodies, self.valid, self.volume = len(bodies), bool(solid.is_valid), float(solid.volume)
        self.solid = bodies[0] if len(bodies) == 1 else solid
        bb = solid.bounding_box()
        self.bbox = np.array([_v(bb.min), _v(bb.max)])
        self.size = self.bbox[1] - self.bbox[0]
        self.faces = list(solid.faces())
        self.area = float(sum(f.area for f in self.faces))
        self.planes, self.cones, self.tori, self.other, raw = [], [], [], [], []
        for f in self.faces:
            t = f.geom_type
            if t == G.PLANE:
                n = _v(f.normal_at(f.center()))
                u, v = basis(n)
                self.planes.append({"n": n, "w": float(_v(f.center()) @ n), "poly": _poly(f, u, v), "area": float(f.area), "face": f})
            elif t == G.CYLINDER:
                raw.append(self._cyl(f))
            elif t == G.CONE:
                a = f.axis_of_rotation
                e = [x for x in f.edges() if x.geom_type.name == "CIRCLE"]
                rr = [float(x.radius) for x in e]
                self.cones.append({"axis": _canon(_v(a.direction)), "at": _v(a.position), "d_max": 2 * max(rr, default=0.0), "d_min": 2 * min(rr, default=0.0) if len(rr) > 1 else 0.0,
                                   "outside": self._outward(f, _v(a.position), _canon(_v(a.direction)))})
            elif t == G.TORUS:
                self.tori.append({"r": float(min(f.radii)) if getattr(f, "radii", None) else None, "face": f})
            else:
                self.other.append(t.name)
        self._tri = None
        self.cyls = self._group(raw)

    @classmethod
    def from_step(cls, path):
        from build123d import import_step
        return cls(import_step(str(path)))

    # ------------------------------------------------------------ triangles and rays
    @property
    def tri(self):
        if self._tri is None:
            v, f = self.solid.tessellate(max(0.02, 2e-3 * float(self.size.max())), 0.25)
            V, F = np.array([[p.X, p.Y, p.Z] for p in v]), np.array(f, dtype=int)
            a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
            n = np.cross(b - a, c - a)
            A = np.linalg.norm(n, axis=1)
            ok = A > 1e-12
            self._tri = (a[ok], b[ok], c[ok], n[ok] / A[ok, None], A[ok] / 2)
        return self._tri

    def rays(self, org, dirs, tmin=1e-4):
        """first hit beyond tmin of each ray: (distance or inf, the hit triangle's normal). Moller-Trumbore, all pairs, in blocks"""
        a, b, c, n, _ = self.tri
        org, dirs = np.atleast_2d(org).astype(float), np.atleast_2d(dirs).astype(float)
        e1, e2, D, N = b - a, c - a, np.full(len(org), np.inf), np.zeros((len(org), 3))
        step = max(1, int(1.5e6 // len(a)))
        for i in range(0, len(org), step):
            o, d = org[i:i + step, None, :], dirs[i:i + step, None, :]
            h = np.cross(d, e2[None])
            det = np.einsum("tk,rtk->rt", e1, h)
            with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
                f = 1.0 / det
                s = o - a[None]
                uu = f * np.einsum("rtk,rtk->rt", s, h)
                q = np.cross(s, e1[None])
                vv = f * np.einsum("rtk,rtk->rt", np.broadcast_to(d, q.shape), q)
                t = f * np.einsum("tk,rtk->rt", e2, q)
                t[~((np.abs(det) > 1e-12) & (uu >= -1e-9) & (vv >= -1e-9) & (uu + vv <= 1 + 1e-9) & (t > tmin))] = np.inf
            j = t.argmin(1)
            r = np.arange(len(j))
            D[i:i + step], N[i:i + step] = t[r, j], n[j]
        return D, N

    def inside(self, p):
        return bool(self.solid.is_inside(tuple(float(x) for x in p), tolerance=1e-6))

    # ------------------------------------------------------------ round things
    @staticmethod
    def _outward(f, at, axis):
        """does a round face look away from its axis?"""
        p = f.position_at(0.5, 0.5)
        r = _v(p) - at
        return bool(float(_v(f.normal_at(p)) @ (r - axis * (r @ axis))) > 0)

    def _cyl(self, f):
        a = f.axis_of_rotation
        d = _canon(_v(a.direction))
        o = _v(a.position)
        o = o - d * (o @ d)                                  # the point of the axis line nearest the origin: the same for every face on the line
        u0, u1, _, _ = f._uv_bounds()
        pm = _v(f.position_at(0.5, 0.5))
        rad = pm - o - d * ((pm - o) @ d)
        ts = [float(_v(e.position_at(t)) @ d) for e in f.edges() for t in (0, 0.25, 0.5, 0.75, 1)]
        return {"hole": float(_v(f.normal_at(f.position_at(0.5, 0.5))) @ rad) < 0, "r": float(f.radius), "axis": d, "o": o, "lo": min(ts), "hi": max(ts), "span": u1 - u0, "faces": [f],
                "mid": rad / max(np.linalg.norm(rad), 1e-12)}

    def _group(self, raw):
        groups = []
        for c in sorted(raw, key=lambda c: (c["lo"], c["hi"])):
            for g in groups:
                if g["hole"] == c["hole"] and abs(g["r"] - c["r"]) < EPS and abs(g["axis"] @ c["axis"]) > 1 - 1e-7 and np.linalg.norm(g["o"] - c["o"]) < EPS and c["lo"] <= g["hi"] + EPS:
                    g["weight"] += c["span"] * (c["hi"] - c["lo"])
                    g["hi"], g["faces"] = max(g["hi"], c["hi"]), g["faces"] + c["faces"]
                    break
            else:
                groups.append({**c, "weight": c["span"] * (c["hi"] - c["lo"])})
        out = []
        for g in groups:
            L = g["hi"] - g["lo"]
            arc = min(360.0, math.degrees(g["weight"] / L)) if L > 0 else 0.0
            r = {"kind": "hole" if g["hole"] else "boss", "d": 2 * g["r"], "axis": g["axis"], "at": g["o"], "lo": g["lo"], "hi": g["hi"], "length": L, "arc_deg": round(arc, 2), "mid": g["mid"], "faces": g["faces"]}
            if arc > 350 and g["hole"]:
                r["ends"] = (self._end(r, r["lo"], -1), self._end(r, r["hi"], 1))
            out.append(r)
        on = lambda a, b: abs(a["axis"] @ b["axis"]) > 1 - 1e-6 and np.linalg.norm(a["at"] - b["at"]) < 0.02
        for r in out:                                        # a "step" with no smaller round hole going on behind it is the cone a drill leaves: a floor
            if "ends" in r:
                goes = [any(c is not r and c["kind"] == "hole" and on(c, r) and c["d"] < r["d"] and abs((c["lo"] - r["hi"]) if k else (c["hi"] - r["lo"])) < r["d"] for c in out) for k in (0, 1)]
                r["ends"] = tuple("closed" if e == "step" and not g else e for e, g in zip(r["ends"], goes))
        return out

    def _end(self, c, w, sgn):
        q = c["at"] + c["axis"] * (w + sgn * 0.02)
        if self.inside(q):
            return "closed"
        u, v = basis(c["axis"])
        r = c["d"] / 2 - 0.02
        ring = [self.inside(q + r * (math.cos(t) * u + math.sin(t) * v)) for t in np.radians([10, 100, 190, 280])]
        return "step" if all(ring) else "open"

    def holes(self, full=True):
        return [c for c in self.cyls if c["kind"] == "hole" and (not full or c["arc_deg"] > 350)]

    def holes_near(self, n, centre, reach=None):
        """full holes whose axis is parallel to n, nearest first: [(distance of the axis from the line through `centre`, hole)]"""
        n, centre = np.asarray(n, float), np.asarray(centre, float)
        out = []
        for h in self.holes():
            if abs(h["axis"] @ n) > 1 - 1e-6:
                r = h["at"] - centre
                out.append((float(np.linalg.norm(r - n * (r @ n))), h))
        out = [x for x in out if reach is None or x[0] <= reach]
        return sorted(out, key=lambda x: x[0])

    def mouth(self, h, n):
        """offset along n of the outermost end of a hole's whole stepped run (bore plus any counterbore or countersink on the same axis). The run ends at open air: the hole in line with it in the other cheek of a fork
        opens on its own faces"""
        n, run = np.asarray(n, float), []
        for c in self.cyls:
            if c["kind"] == "hole" and abs(c["axis"] @ h["axis"]) > 1 - 1e-6 and np.linalg.norm(c["at"] - h["at"]) < 0.02:
                s = float(c["axis"] @ n)
                run.append((*sorted((s * c["lo"], s * c["hi"])), c["d"], c is h))
        run.sort(key=lambda x: x[:2])
        i = next((k for k, x in enumerate(run) if x[3]), 0)
        top, u = run[i][1], basis(h["axis"])
        for lo, hi, d, _ in run[i + 1:]:
            if lo > top + 0.05:                                  # no cylinder between them: the slope of a step, or air
                p = h["at"] + n * ((lo + top) / 2 - h["at"] @ n)
                if max(self.rays([p] * 4, [u[0], -u[0], u[1], -u[1]])[0]) > max(d, h["d"]):
                    break
            top = max(top, hi)
        return top

    def sunk(self, h):
        """{"csk": largest cone diameter on the hole's axis, "cbore": largest larger coaxial hole diameter}"""
        on = lambda c: abs(c["axis"] @ h["axis"]) > 1 - 1e-6 and np.linalg.norm(np.cross(c["at"] - h["at"], h["axis"])) < 0.02
        return {"csk": max((c["d_max"] for c in self.cones if on(c) and c["d_max"] > h["d"] + 0.1), default=0.0),
                "cbore": max((c["d"] for c in self.holes() if on(c) and c["d"] > h["d"] + 0.1), default=0.0)}

    def radii(self):
        """every partial round (fillet or rounded corner) and torus radius in the part, with the sense: [(radius, "inside"|"outside"|"any")]"""
        out = [(c["d"] / 2, "inside" if c["kind"] == "hole" else "outside") for c in self.cyls if c["arc_deg"] < 350]
        return out + [(t["r"], "any") for t in self.tori if t["r"]]

    # ------------------------------------------------------------ flat things
    def on_plane(self, n, w, tol=0.02):
        n = np.asarray(n, float)
        return [p for p in self.planes if p["n"] @ n > 1 - 1e-6 and abs(p["w"] - w) <= tol]

    def pad_at(self, n, centre, shape=None):
        """the flat face with outward normal n through `centre`. shape: shapely outline wanted, in the plane's (u, v), or None.
        -> None when there is no such face, else {"w", "h" (the face's extent along u and v), "covered" (share of the outline on the face, holes counted as face),
        "solid" (share really touching), "face" (shapely)}"""
        from shapely.geometry import Point, Polygon
        from shapely.ops import unary_union
        fs = self.on_plane(n, float(np.dot(n, centre)))
        if not fs:
            return None
        u, v = basis(n)
        g = unary_union([f["poly"] for f in fs])
        fill = unary_union([Polygon(p.exterior) for p in _geoms(g)])
        c = Point(float(centre @ u), float(centre @ v))
        part = min(_geoms(fill), key=lambda p: p.distance(c))
        want = shape if shape is not None else None
        b = part.bounds
        return {"w": b[2] - b[0], "h": b[3] - b[1], "off_mm": float(part.distance(c)), "covered": float(fill.intersection(want).area / want.area) if want is not None else None,
                "solid": float(g.intersection(want).area / want.area) if want is not None else None, "face": g, "outline": part}

    def section(self, n, w):
        """the cut through the part at offset w along n, as shapely polygons in the plane's (u, v)"""
        from build123d import Face, Plane, Vector, Wire
        from shapely.ops import unary_union
        n = np.asarray(n, float)
        u, v = basis(n)
        mid, L = self.bbox.mean(0), float(np.linalg.norm(self.size)) + 10
        o = mid - n * (mid @ n) + n * w
        sheet = Face(Wire.make_polygon([Vector(*(o + L * (a * u + b * v))) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))], close=True))
        r = sheet & self.solid
        fs = [] if r is None else r.faces()
        return unary_union([_poly(f, u, v) for f in fs])

    def gap_at(self, n, w, centre):
        """the empty space around `centre` in the section at offset w. Closed: its tightest rectangle. Open at a side: free travel along +-u, +-v (inf where nothing stops it).
        -> {"closed", "u", "v" (extents), "round" (diameter when it is a circle, else None), "void"} or None when `centre` is in material"""
        from shapely.geometry import LineString, Point, Polygon
        n = np.asarray(n, float)
        u, v = basis(n)
        c = Point(float(centre @ u), float(centre @ v))
        g = self.section(n, w)
        for p in _geoms(g):
            for ring in p.interiors:
                void = Polygon(ring)
                if void.contains(c):
                    b = void.bounds
                    dd = np.linalg.norm(np.asarray(ring.coords) - [void.centroid.x, void.centroid.y], axis=1)
                    return {"closed": True, "u": b[2] - b[0], "v": b[3] - b[1], "round": float(2 * dd.max()) if void.area > 0.985 * math.pi * dd.max() ** 2 else None, "void": void, "centre": ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)}
        if g.contains(c):
            return None
        L, out = 1e4, {}

        def free(c, e):
            t = []
            for s in (1, -1):
                x = LineString([c, (c.x + s * L * e[0], c.y + s * L * e[1])]).intersection(g)
                t.append(c.distance(x) if not x.is_empty else math.inf)
            return t
        ax = {"u": (1, 0), "v": (0, 1)}
        first = {k: free(c, e) for k, e in ax.items()}
        for (k, e), o in zip(ax.items(), ("v", "u")):            # beside the middle line too: a bore in a wall may lie exactly on it
            side = [Point(c.x + f * r * ax[o][0], c.y + f * r * ax[o][1]) for r, f in zip(first[o], (1, -1)) if math.isfinite(r) for f in (0.3 * f, 0.6 * f)]
            t = [first[k]] + [free(q, e) for q in side if not g.contains(q)]
            m = [sorted(x[i] for x in t) for i in (0, 1)]
            out[k] = sum(x[len(x) // 2] for x in m)
        return {"closed": False, **out, "round": None, "void": None, "centre": (c.x, c.y)}

    def slot_at(self, n, centre, along="u"):
        """{"w", "l", "through", "off_mm"} of the slot open on the face with normal n at `centre`, or None. along: "u", "v" or degrees from u towards v"""
        n, centre = np.asarray(n, float), np.asarray(centre, float)
        g = self.gap_at(n, float(centre @ n) - 0.05, centre)
        if g is None:
            return None
        u, v = basis(n)
        d, _ = self.rays([centre + n * 0.01], [-n])
        if along in ("u", "v"):
            w, l = (g["v"], g["u"]) if along == "u" else (g["u"], g["v"])
        elif g["void"] is None:                                  # open at a side: no outline of its own to turn
            return None
        else:
            from shapely.affinity import rotate
            b = rotate(g["void"], -float(along), origin=(float(centre @ u), float(centre @ v))).bounds
            w, l = b[3] - b[1], b[2] - b[0]
            c, s = math.cos(math.radians(along)), math.sin(math.radians(along))
            x, y = (b[0] + b[2]) / 2 - centre @ u, (b[1] + b[3]) / 2 - centre @ v
            g = {**g, "centre": (centre @ u + c * x - s * y, centre @ v + s * x + c * y)}
        # through: the ray leaves the part, or goes on past the thickness of the wall beside the opening (the side wall of a box has another wall behind it)
        return {"w": w, "l": l, "through": not math.isfinite(d[0]) or g["void"] is not None and d[0] - 0.01 > self._rim(n, centre, g["void"]) + 0.05, "off_mm": float(np.hypot(g["centre"][0] - centre @ u, g["centre"][1] - centre @ v)), "closed": g["closed"]}

    def _rim(self, n, centre, void):
        """thickness of the material beside an opening: straight down through the metal 0.2 mm outside it, median of 16"""
        u, v = basis(n)
        ring = void.buffer(0.2).exterior
        d, _ = self.rays([q.x * u + q.y * v + n * (centre @ n - 0.01) for q in (ring.interpolate(i / 16, normalized=True) for i in range(16))], [-n] * 16)
        d = d[np.isfinite(d)]
        return float(np.median(d)) + 0.01 if len(d) else 0.0

    def cavity_at(self, n, centre):
        """{"u", "v", "d" (round), "depth", "off_mm", "through"} of the pocket whose open side is the face with normal n at `centre`, or None. An opening without a floor is as deep as the
        material around it is thick (schema.py counts it as a cavity)."""
        n, centre = np.asarray(n, float), np.asarray(centre, float)
        u, v = basis(n)
        d, N = self.rays([centre + n * 0.01 + a * u + b * v for a, b in ((0, 0), (0.7, 0.4), (-0.6, 0.5), (0.3, -0.8), (-0.5, -0.5))], [-n] * 5)
        hit = np.isfinite(d) & (N @ n > 0.99)
        through = not np.isfinite(d).any()
        if through:
            g = self.gap_at(n, float(centre @ n) - 0.05, centre)
            if g is None or g["void"] is None:
                return None
            depth = self._rim(n, centre, g["void"])
        elif not hit.any() or d[hit].min() < 0.05:
            return None
        else:
            depth = float(np.median(d[hit])) - 0.01
        if depth < 0.05:
            return None
        gs = [x for x in (self.gap_at(n, float(centre @ n) - f * depth, centre) for f in (0.5, 0.25, 0.75)) if x]
        whole = [x for x in gs if x["closed"]]                   # a bore through a wall opens one level or widens it: take the level where the walls stand closest
        g = min(whole or gs, key=lambda x: round(x["u"] * x["v"], 4), default=None)
        if g is None:
            return None
        return {"u": g["u"], "v": g["v"], "d": g["round"], "depth": depth, "through": through, "closed": g["closed"], "off_mm": float(np.hypot(g["centre"][0] - centre @ u, g["centre"][1] - centre @ v))}

    # ------------------------------------------------------------ walls
    def walls(self):
        """thickness between opposed flat faces with metal between them: [{"t", "area" (overlap), "n"}], thinnest first"""
        cand = []
        for i, p in enumerate(self.planes):
            for q in self.planes[i + 1:]:
                if p["n"] @ q["n"] < -1 + 1e-6:
                    t = p["w"] + q["w"]                      # offsets along opposite normals
                    if t > 1e-4:
                        o = p["poly"].intersection(q["poly"])
                        if o.area > 1e-3:
                            cand.append((t, o, p))
        if not cand:
            return []
        org, dirs = [], []
        for t, o, p in cand:
            u, v = basis(p["n"])
            c = max(_geoms(o), key=lambda g: g.area).representative_point()
            org.append(c.x * u + c.y * v + p["n"] * p["w"])
            dirs.append(-p["n"])
        d, _ = self.rays(org, dirs)
        good = [abs(x - t) < 0.02 + 1e-3 * t for (t, _, _), x in zip(cand, d)]
        for i, (t, o, p) in enumerate(cand):          # that one point may sit over a bore that runs along inside the wall: a dozen more places, largest pieces first
            if good[i]:
                continue
            from shapely.ops import triangulate
            g = max(_geoms(o), key=lambda g: g.area)
            c = [x.centroid for x in sorted(triangulate(g), key=lambda x: -x.area) if g.contains(x.centroid)][:12]
            if c:
                u, v = basis(p["n"])
                e, _ = self.rays([x.x * u + x.y * v + p["n"] * p["w"] for x in c], [-p["n"]] * len(c))
                good[i] = any(abs(x - t) < 0.02 + 1e-3 * t for x in e)
        return sorted(({"t": float(t), "area": float(o.area), "n": p["n"]} for (t, o, p), k in zip(cand, good) if k), key=lambda r: r["t"])

    def round_walls(self):
        """walls between a hole and an outside round on one axis (tubes, eyes, hubs): [{"t", "area" (of the hole's wall, where both run side by side), "n" None, "outer" (diameter)}]"""
        out = []
        for h in self.cyls:
            for b in self.cyls:
                if h["kind"] == "hole" and b["kind"] == "boss" and h["arc_deg"] > 90 and b["arc_deg"] > 90 and abs(h["axis"] @ b["axis"]) > 1 - 1e-6 and b["d"] > h["d"] and np.linalg.norm(h["at"] - b["at"]) < 0.02:
                    L = min(h["hi"], b["hi"]) - max(h["lo"], b["lo"])
                    t = (b["d"] - h["d"]) / 2
                    u, v = basis(h["axis"])
                    ring = [b["mid"]] + [math.cos(x) * u + math.sin(x) * v for x in np.linspace(0.13, 0.13 + 2 * math.pi, 16, endpoint=False)]          # openings in the wall: metal somewhere round it will do
                    if L > 0.05 and any(self.inside(h["at"] + h["axis"] * (max(h["lo"], b["lo"]) + L / 2) + e * (h["d"] / 2 + t / 2)) for e in ring):
                        out.append({"t": float(t), "area": math.radians(min(h["arc_deg"], b["arc_deg"])) * h["d"] / 2 * L, "n": None, "outer": b["d"]})
        return sorted(out, key=lambda r: r["t"])

    def gaps(self):
        """air between two flat walls that face each other (slots, notches, pockets, channels):
        [{"w", "at" (middle), "n" (across), "a", "b": (direction, length, open ends 0|1|2) along the two other ways}]. A length is read from rays along the middle plane, so round ends count in
        full; where the gap is open it runs to the end of the walls"""
        if hasattr(self, "_gaps"):
            return self._gaps
        out = []
        for i, p in enumerate(self.planes):
            for q in self.planes[i + 1:]:
                if p["n"] @ q["n"] > -1 + 1e-6:
                    continue
                w = -(p["w"] + q["w"])
                if w < 1e-3:
                    continue
                o = p["poly"].intersection(q["poly"])
                for g in _geoms(o):
                    if g.area < 0.25:
                        continue
                    u, v = basis(p["n"])
                    rc = np.array(g.minimum_rotated_rectangle.exterior.coords)[:3] if g.minimum_rotated_rectangle.geom_type == "Polygon" else None
                    if rc is None:
                        continue
                    b0 = g.bounds
                    box = (b0[2] - b0[0]) * (b0[3] - b0[1])
                    e1 = np.array([1.0, 0.0]) if g.area > 0.9 * box else (rc[1] - rc[0]) / max(np.linalg.norm(rc[1] - rc[0]), 1e-12)
                    e2 = np.array([-e1[1], e1[0]])
                    X = np.asarray(g.exterior.coords)
                    c = (np.array([(X @ e1).min() + (X @ e1).max(), (X @ e2).min() + (X @ e2).max()]) / 2) @ np.array([e1, e2])
                    at = c[0] * u + c[1] * v + p["n"] * (p["w"] + w / 2)
                    d, _ = self.rays([at, at], [p["n"], -p["n"]])
                    if abs(d.sum() - w) > 0.02 + 1e-3 * w:       # something stands between them, or a hole in a wall lies on the line: look beside it
                        off = [at + a * np.ptp(X @ e1) * (e1[0] * u + e1[1] * v) + b * np.ptp(X @ e2) * (e2[0] * u + e2[1] * v) for a, b in ((.3, .3), (-.3, .3), (.3, -.3), (-.3, -.3))]
                        d, _ = self.rays(off + off, [p["n"]] * 4 + [-p["n"]] * 4)
                        if (np.abs(d[:4] + d[4:] - w) < 0.02 + 1e-3 * w).sum() < 2:
                            continue
                    r = {"w": float(w), "at": at, "n": p["n"], "area": float(g.area)}
                    for k, e, f in (("a", e1, e2), ("b", e2, e1)):
                        E, H, half, side = e[0] * u + e[1] * v, f[0] * u + f[1] * v, np.ptp(X @ e) / 2, np.ptp(X @ f)
                        P = [at + s * side * H for s in (0, 0.2, -0.2, 0.35, -0.35)]
                        ends = []
                        for s in (1, -1):
                            d, _ = self.rays(P, [s * E] * 5)
                            near = d[d < half + w + 1e-3]        # a floor or an end: no farther out than the walls reach, round ends allowed for
                            if len(near) < 3:                    # a finger notch in the middle of that end: closed when it is closed on both sides of the notch, equally far out
                                d = np.stack([self.rays([x + k * w * p["n"] for x in P], [s * E] * 5)[0] for k in (0.35, -0.35)])
                                if (np.sort(d)[:, 2] < half + w + 1e-3).all() and abs(np.median(d[0]) - np.median(d[1])) < 0.02:
                                    near = d[0]
                            ends.append((float(np.median(near)), 0) if len(near) >= 3 else (half, 1))
                        r[k] = (E, ends[0][0] + ends[1][0], ends[0][1] + ends[1][1])
                    out.append(r)
        self._gaps = out
        return out

    def directions(self, cap=14):
        """the part's own directions: normals of its larger flats and axes of its larger rounds, then x, y, z. Lines, not arrows"""
        c = [(p["area"], _canon(p["n"])) for p in self.planes] + [(math.pi * x["d"] * x["length"], x["axis"]) for x in self.cyls]
        out = []
        for _, d in sorted(c, key=lambda x: -x[0]) + [(0, e) for e in np.eye(3)]:
            if len(out) >= cap and not np.abs(d).max() > 1 - 1e-9:
                continue
            if all(abs(d @ e) < 1 - 1e-7 for e in out):
                out.append(d)
        return out

    def extent(self, d):
        """exact overall size along direction d (OpenCascade's optimal box of the turned part)"""
        d = np.asarray(d, float)
        k = int(np.argmax(np.abs(d)))
        if abs(d[k]) > 1 - 1e-9:
            return float(self.size[k])
        from build123d import Plane, Vector
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        b = Bnd_Box()
        BRepBndLib.AddOptimal_s(Plane(origin=(0, 0, 0), z_dir=Vector(*d)).to_local_coords(self.solid).wrapped, b, False, False)
        return float(b.CornerMax().Z() - b.CornerMin().Z())

    def min_wall(self, n=500, seed=0):
        """(thinnest wall mm, where, rays used): from points on the surface straight in to the far side, kept when the far side faces back (within 25 deg), so that a chamfer's or a
        wedge's edge is not called a wall. Each round hole also sends rays out to its surroundings, 16 to 48 around (fewer when there are many holes) at three heights, which finds the web between a hole and an edge."""
        a, b, c, N, A = self.tri
        rng = np.random.default_rng(seed)
        i = rng.choice(len(A), n, p=A / A.sum())
        r1, r2 = np.sqrt(rng.random(n)), rng.random(n)
        P = [(1 - r1)[:, None] * a[i] + (r1 * (1 - r2))[:, None] * b[i] + (r1 * r2)[:, None] * c[i]]
        D = [-N[i]]
        hs = self.holes()
        th = np.linspace(0, 2 * np.pi, 4 * min(12, max(4, 75 // max(len(hs), 1))), endpoint=False)
        for h in hs:
            u, v = basis(h["axis"])
            R = np.cos(th)[:, None] * u + np.sin(th)[:, None] * v
            for f in (0.1, 0.5, 0.9):
                P.append(h["at"] + h["axis"] * (h["lo"] + f * h["length"]) + R * h["d"] / 2)
                D.append(R)
        P, D = np.vstack(P), np.vstack(D)
        t, nh = self.rays(P + D * 0.03, D)                    # start just under the skin: clear of the facets of a tessellated hole
        t = np.where(np.einsum("ij,ij->i", nh, D) > math.cos(math.radians(25)), t + 0.03, np.inf)
        k = int(t.argmin())
        w = self.walls()
        if w and w[0]["t"] <= t[k] + 0.03:                    # a flat pair is exact, a ray is good to the tessellation
            return w[0]["t"], None, len(P)
        best, at = math.inf, k                                # a curved wall is thinner in its facets than in truth: the thinnest few once more on the surfaces themselves
        for j in np.argsort(t)[:60]:
            if t[j] >= best:
                break
            x = self._through(P[j], D[j], float(t[j]))
            if x < best:
                best, at = x, int(j)
        if w and w[0]["t"] <= best + 0.03:
            return w[0]["t"], None, len(P)
        return float(best), P[at].tolist(), len(P)

    def _through(self, p, d, t):
        """metal along the line through p (a point within a facet's depth of the surface) in direction d, between the true surfaces nearest to p and to p + t d; t when the line does not meet both"""
        from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
        from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
        if not hasattr(self, "_exact"):
            self._exact = IntCurvesFace_ShapeIntersector()
            self._exact.Load(self.solid.wrapped, 1e-6)
        slack = 0.5
        self._exact.Perform(gp_Lin(gp_Pnt(*map(float, p)), gp_Dir(*map(float, d))), -slack, t + slack)
        w = sorted(self._exact.WParameter(i + 1) for i in range(self._exact.NbPnt())) if self._exact.IsDone() else []
        if len(w) < 2:
            return t
        a = min(w, key=abs)
        b = min((x for x in w if x > a + 1e-4), key=lambda x: abs(x - t), default=None)
        return t if b is None or abs(a) > 0.3 or abs(b - t) > 0.3 else float(b - a)

    # ------------------------------------------------------------ inside corners
    def _edges2(self):
        if not hasattr(self, "_e2"):
            m = {}
            for f in self.faces:
                for e in f.edges():
                    m.setdefault(e, []).append(f)
            self._e2 = [(e, *fs) for e, fs in m.items() if len(fs) == 2 and not fs[0].is_same(fs[1])]
        return self._e2

    def concave_edges(self):
        """sharp inside edges: [{"p": N x 3 points along it, "n1", "n2", "dir", "straight", "length"}]"""
        if hasattr(self, "_concave"):
            return self._concave
        self._concave = out = []
        for e, f, g in self._edges2():
            m = e.position_at(0.5)
            n1, n2 = _v(f.normal_at(m)), _v(g.normal_at(m))
            if n1 @ n2 > 0.97:                                # within 14 deg of smooth
                continue
            if self.inside(_v(m) + 0.02 * (n1 - n2) / np.linalg.norm(n1 - n2)):       # past one face and still in metal: an inside corner
                straight = e.geom_type.name == "LINE"
                ts = np.linspace(0, 1, 2 + int(e.length / 1.0) if e.length < 60 else 60)
                out.append({"p": np.array([_v(e.position_at(t)) for t in ts]), "n1": n1, "n2": n2, "dir": _v(e.tangent_at(0.5)), "straight": straight, "length": float(e.length)})
        return out

    def inside_corners(self):
        """corners an end mill cannot cut square: [{"r", "depth", "at", "dir"}]. A sharp inside edge counts (r = 0) only when the view out of BOTH its faces is blocked, so the step at the
        root of an L bracket, cut with the cutter's end and side, does not count and the upright corner of a pocket or a window does. Partial round inside corners count by the same view test."""
        out = []
        for c in self.concave_edges():
            m = c["p"][len(c["p"]) // 2] + 0.05 * (c["n1"] + c["n2"])
            d, _ = self.rays([m, m], [c["n1"], c["n2"]])
            if c["straight"] and np.isfinite(d).all():
                out.append({"r": 0.0, "depth": c["length"], "at": m.tolist(), "dir": c["dir"]})
        for h in self.cyls:
            if h["kind"] == "hole" and 20 < h["arc_deg"] < 175:
                m = h["at"] + h["axis"] * (h["lo"] + h["hi"]) / 2
                half = math.radians(h["arc_deg"] / 2)
                t = np.cross(h["axis"], h["mid"])
                p = m + h["mid"] * (h["d"] / 2 - 0.05)
                d, _ = self.rays([p, p], [-h["mid"] * math.cos(math.pi / 2 - half) + s * t * math.sin(math.pi / 2 - half) for s in (1, -1)])
                if np.isfinite(d).all():
                    out.append({"r": h["d"] / 2, "depth": h["length"], "at": p.tolist(), "dir": h["axis"]})
        return out

    def pocket_corners(self):
        """places where three inside edges square to each other meet, such as the root of a bracket between two gussets: [{"r", "depth", "at", "dir"}], the best way in for each. Any one of the three edges can be cut
        with the end of a cutter, but never all three: whichever way the cutter stands, the edge along it stays upright and is as round as the cutter. So the corner is judged from each side a cutter can come
        from, as the radius of the upright edge against how deep the cutter has to reach there, and the kindest side counts. A corner no cutter can look into is not listed here (see inside_corners)."""
        E = []
        for c in self.concave_edges():
            if c["straight"]:
                E.append({"r": 0.0, "dir": c["dir"], "ends": (c["p"][0], c["p"][-1]), "off": 0.05 * (c["n1"] + c["n2"])})
        for h in self.cyls:
            if h["kind"] == "hole" and 20 < h["arc_deg"] < 175:
                foot = h["at"] + h["mid"] * h["d"] / 2
                E.append({"r": h["d"] / 2, "dir": h["axis"], "ends": (foot + h["axis"] * h["lo"], foot + h["axis"] * h["hi"]), "off": -h["mid"] * h["d"] / 2})
        ends = [(i, k) for i in range(len(E)) for k in (0, 1)]
        big = max([e["r"] for e in E] + [0.0])
        far = lambda x, y: float(np.linalg.norm(E[x[0]]["ends"][x[1]] - E[y[0]]["ends"][y[1]]))
        square = lambda x, y: x[0] != y[0] and abs(E[x[0]]["dir"] @ E[y[0]]["dir"]) < 0.02
        threes = []
        for n, x in enumerate(ends):
            near = [y for y in ends[n + 1:] if square(x, y) and far(x, y) < 2 * big + 0.1]
            for m, y in enumerate(near):
                for z in near[m + 1:]:
                    apart = max(far(x, y), far(y, z), far(x, z)) if square(y, z) else np.inf
                    if apart < 2 * max(E[e[0]]["r"] for e in (x, y, z)) + 0.1:          # round edges stop short of the corner by about their radius
                        threes.append((apart, x, y, z))
        out, used = [], set()
        for _, *three in sorted(threes, key=lambda c: c[0]):          # the closest three belong together
            if used & set(three):
                continue
            used |= set(three)
            ways = []
            for i, k in three:
                e, p0, p1 = E[i], E[i]["ends"][k], E[i]["ends"][1 - k]
                L = float(np.linalg.norm(p1 - p0))
                u = (p1 - p0) / L
                if not np.isfinite(self.rays([p0 + min(0.05, L / 4) * u + e["off"]], [u])[0][0]):
                    ways.append({"r": e["r"], "depth": L + max(E[j]["r"] for j, _ in three), "at": p0.tolist(), "dir": e["dir"]})
            if ways:
                out.append(max(ways, key=lambda w: (w["r"] / max(w["depth"] / 12.0, 0.5), -w["depth"])))
        return out

    def tooth_roots(self, corners):
        """which of `corners` are the tooth roots of an outside gear: (set of indices, number of teeth). Two curved flanks (neither flat nor round) to every tooth, all alike, evenly round one
        axis, and a corner at the foot of the flanks that repeats round the gear. A star-shaped pocket, or a ring of pockets with flat or round walls, is none."""
        out, teeth = set(), 0
        flank = [f for f in self.faces if f.geom_type.name not in ("PLANE", "CYLINDER", "CONE", "SPHERE", "TORUS")]
        if len(flank) < 12 or not corners:
            return out, teeth
        C, A = np.array([_v(f.center()) for f in flank]), np.array([f.area for f in flank])
        N = np.array([_v(f.normal_at(f.center())) for f in flank])
        for d in {tuple(np.round(_canon(c["dir"]), 6)) for c in corners}:
            d = np.array(d)
            u, v = basis(d)
            ok = (np.abs(N @ d) < 1e-3) & (np.abs(A / np.median(A) - 1) < 0.01)
            if ok.sum() < 12 or ok.sum() % 2:
                continue
            P, z = np.column_stack([C @ u, C @ v])[ok], int(ok.sum()) // 2
            o = P.mean(0)
            R = np.linalg.norm(P - o, axis=1)
            turn = lambda X, t: np.asarray(X) @ np.array([[math.cos(t), math.sin(t)], [-math.sin(t), math.cos(t)]])
            again = lambda q, X: np.mean([np.linalg.norm(X - turn(q, 2 * math.pi * k / z), axis=1).min() < 0.05 for k in range(z)])    # share of the teeth at which q repeats
            outward = ((N @ np.column_stack([u, v]))[ok] * (P - o)).sum(1) > 0           # an outside gear's flanks look away from the axis, an inside spline's towards it
            if np.ptp(R) > 0.02 or not outward.all() or again(P[0] - o, P - o) < 1:
                continue
            # every inside edge and round along d. Half the teeth are enough: where a flank meets its radial foot the kink is about the 14 degrees at which concave_edges starts to look
            X = [e["p"][len(e["p"]) // 2] + 0.05 * (e["n1"] + e["n2"]) for e in self.concave_edges() if abs(e["dir"] @ d) > 1 - 1e-6]
            X += [h["at"] + h["mid"] * (h["d"] / 2 - 0.05) for h in self.cyls if h["kind"] == "hole" and h["arc_deg"] < 175 and abs(h["axis"] @ d) > 1 - 1e-6]
            X = np.array([[x @ u, x @ v] for x in X]).reshape(-1, 2) - o
            for i, c in enumerate(corners):
                q = np.array([np.array(c["at"]) @ u, np.array(c["at"]) @ v]) - o
                if abs(c["dir"] @ d) > 1 - 1e-6 and R.min() * (1 - 3.2 / z) < np.linalg.norm(q) < R.min() and again(q, X) >= 0.5:      # a tooth's foot is 1.25 modules (2.5 R / z) below its middle; a bore's corners are farther in
                    out.add(i)
                    teeth = z
        return out, teeth

    def keyways(self, corners):
        """which of `corners` belong to a narrow groove along the whole of a bore that is open at both ends, so that a broach or a wire can pass: [{"corner", "w", "d" (of the bore)}].
        Narrow: at most half the bore's diameter (DIN 6885 keys are 0.25 to 0.4 of the shaft), and no deeper into the wall than wide. MY CHOICE. A square window or a pocket is none."""
        out = []
        for h in self.cyls:
            if h["kind"] != "hole" or not 180 <= h["arc_deg"] < 358:
                continue
            for c in corners:
                at = np.array(c["at"])
                if abs(c["dir"] @ h["axis"]) < 1 - 1e-6 or abs(c["depth"] - h["length"]) > 0.05 or abs(at @ h["axis"] - (h["lo"] + h["hi"]) / 2) > h["length"] / 2:
                    continue
                e = at - h["at"]
                e = e - h["axis"] * (e @ h["axis"])
                reach = float(np.linalg.norm(e)) - h["d"] / 2
                d, _ = self.rays([at, at], [h["axis"], -h["axis"]])
                if reach < 0 or np.isfinite(d).any():
                    continue
                for g in self.gaps():
                    x = at - g["at"]
                    if abs(g["n"] @ h["axis"]) < 1e-6 and abs(abs(x @ g["n"]) - g["w"] / 2) < 0.1 and g["w"] <= h["d"] / 2 and reach <= g["w"] and abs((h["at"] - g["at"]) @ g["n"]) < g["w"] / 2:
                        y = np.cross(g["n"], h["axis"])
                        if abs(x @ y) < g["w"] + 0.1 and (x @ y) * ((g["at"] - h["at"]) @ y) > 0:          # at the groove's floor, on the bore's far side
                            out.append({"corner": c, "w": g["w"], "d": h["d"]})
                            break
        return out

    def drill_depth(self, h):
        """how deep a drill has to go for a round hole: half its length when both ends are open and a drill can come straight at either, else all of it"""
        if h.get("ends") == ("open", "open"):
            d, _ = self.rays([h["at"] + h["axis"] * (h["hi"] + 0.01), h["at"] + h["axis"] * (h["lo"] - 0.01)], [h["axis"], -h["axis"]])
            if not np.isfinite(d).any():
                return h["length"] / 2
        return h["length"]

    def extent_hit(self, p, d):
        """distance from p along d to the last time the ray leaves the part (used for edge distances through other holes), and to the first surface"""
        d = np.asarray(d, float)
        first, _ = self.rays([p], [d], tmin=1e-3)
        return float(first[0])

    def summary(self):
        f = lambda v: [round(float(x), 4) for x in v]
        return {"bbox_mm": [f(self.bbox[0]), f(self.bbox[1])], "volume_mm3": round(self.volume, 3), "bodies": self.bodies, "valid": self.valid,
                "holes": [{"d_mm": round(c["d"], 4), "axis": f(c["axis"]), "at": f(c["at"] + c["axis"] * c["lo"]), "length_mm": round(c["length"], 4), "ends": c.get("ends")} for c in self.holes()],
                "bosses": [{"d_mm": round(c["d"], 4), "axis": f(c["axis"]), "at": f(c["at"] + c["axis"] * c["lo"]), "length_mm": round(c["length"], 4)} for c in self.cyls if c["kind"] == "boss" and c["arc_deg"] > 350],
                "radii_mm": sorted({round(r, 3) for r, _ in self.radii()}), "flat_faces": len(self.planes), "cones": len(self.cones), "other_surfaces": self.other}
