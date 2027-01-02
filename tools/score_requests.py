"""Blind scorer for `phlasma cad make`: does the exported part do what the sentence asked?

  python tools/score_requests.py REQUESTS.json --out DIR            run `python -m phlasma --out DIR/<id> cad make job.json` per entry, then score
  python tools/score_requests.py REQUESTS.json --out DIR --score-only   score the folders that are already there

  python tools/score_requests.py REQUESTS.json --prompts READS        write READS/<id>/prompt_spec.md and prompt_facts.md (two separate readers, who see only their own prompt)
  python tools/score_requests.py REQUESTS.json --out DIR --reads READS  run with the answers READS/<id>/spec.json and facts.json (retries: spec.2.json, facts.2.json, then .3), then score

After a --reads run that was refused or failed for a reason a reader can mend, READS/<id>/retry_spec.md and/or retry_facts.md hold the whole message for the next try (prompt, last answer,
what went wrong). Save the answer as the next number and run the same command again: requests with no new answer keep their result, the older result moves to DIR/<id>.try<n>.

REQUESTS.json: [{"id","text","expect":"part"|"refuse"|"impossible","why","facts":[...]}]. The tool's own rows are never used. The STEP file is re-opened with
OpenCascade and every fact is measured here; loads are checked by a brick finite-element model written for this file (incompatible-mode hexahedra on a grid
snapped to the part's flat faces), not by phlasma's solvers. Taken from the tool: the status, the STEP path and which material it says it used.

Outcomes: correct_part, wrong_part (claimed verified, a fact fails: the worst kind), correct_refusal, missed (refused or failed something satisfiable),
false_accept (verified something impossible or vague), crash, timeout.

Small fillets and chamfers (BLEND) change no measured length or depth.

Facts ("k" names the measurement; ranges are [lo, hi], null = open; lengths mm; a selector is a diameter range or {"boss":r} / {"arc":r} / {"slot":width range}):
  holes d n through depth csk      full round concave cylinders; coaxial ones of one diameter count once
  boss d n len                     full round convex cylinders; separate lengths on one axis count separately
  arc d                            any concave cylinder face
  pattern kind=pair|rect|line|grid|bcd d ...   some subset of the holes forms it
  center holes / concentric a b / hole_dist a b dist / axes_angle a b deg / axis_to_face holes|arc dist / axis_tilt holes deg
  bbox dims tol                    dims in any order, null = free
  extent_along holes v             size of the part along the hole axis
  across v n                       solid between opposite flat faces, in n directions
  gap w n                          air between facing flat faces, n separate ones
  slot w len n / corner r n / plane_angle deg / runs n (most solid runs on a straight scan line) / ring n (solid runs on a circle round the axis)
  volume v / mass max / material any
  load N fix on dir sf defl_max    see strength()"""
import argparse, concurrent.futures as cf, itertools, json, math, multiprocessing, os, re, shutil, signal, subprocess, sys, time
from pathlib import Path
import numpy as np

WORST = "wrong_part"
OUTCOMES = ("correct_part", "wrong_part", "correct_refusal", "missed", "false_accept", "crash", "timeout")

# name: (regex, tags, yield MPa, E MPa, density kg/m3). 304, 1018 and 6061 as in phlasma/cad/materials.py, which names their sources. ALL OTHERS ARE RECALLED TYPICAL
# VALUES, NOT READ IN A SOURCE: good enough for a sanity check with the bands below, not for design. First match wins, so grades stand before families.
MATERIALS = {
    "7075": (r"7075", "7075 alumin", 503, 71700, 2810), "5052": (r"5052", "5052 alumin", 193, 70300, 2680), "6063": (r"6063", "6063 alumin", 214, 68900, 2700),
    "6082": (r"6082", "6082 alumin", 260, 70000, 2700), "2024": (r"2024", "2024 alumin", 324, 73100, 2780), "6061": (r"6061|alumin|\bal\b", "6061 alumin", 276, 68900, 2700),
    "316": (r"316", "316 stainless steel", 205, 193000, 8000), "304": (r"304|stainless|inox", "304 stainless steel", 205, 193000, 8000),
    "4140": (r"4140|42crmo", "4140 steel", 415, 205000, 7850), "1045": (r"1045|c45", "1045 c45 steel", 310, 205000, 7850),
    "1018": (r"1018", "1018 steel", 370, 207000, 7870), "s355": (r"s355", "s355 steel", 355, 205000, 7850),
    "mild": (r"steel|a36|s235|s275|dc01|galv", "steel a36 s235 1018 galvan", 235, 205000, 7850),
    "ti64": (r"6al|titan|ti64", "titan", 880, 113800, 4430), "bronze": (r"bronze", "bronze", 125, 100000, 8800), "brass": (r"brass", "brass", 124, 97000, 8500),
    "petg": (r"petg", "petg", 45, 2000, 1270), "pla": (r"\bpla\b", "pla", 50, 3000, 1240), "abs": (r"\babs\b|\basa\b", "abs", 35, 2000, 1050),
    "nylon": (r"nylon|\bpa[-_ ]?(6|11|12|66)", "nylon pa12 pa6 pa66", 45, 1700, 1100), "acetal": (r"acetal|delrin|\bpom", "delrin acetal pom", 65, 2900, 1410),
    "acrylic": (r"acryl|pmma|plexi", "acryl pmma", 65, 3000, 1190), "cfrp": (r"carbon.?fib|cfrp", "carbon cfrp", 400, 50000, 1600)}
SF_BAND, DEFL_BAND = 0.85, 1.25   # MY CHOICE: the coarse check must miss the limit by this much before the part is called wrong; inside the band it is "marginal"
BLEND, BLEND_SHARE = 1.0, 0.1   # MY CHOICE: a fillet or chamfer up to 1 mm, or up to this share of the cylinder it ends, is edge finish and not a change of size
CELLS = 25000   # bricks in the check model, about; MY CHOICE: a few seconds a solve


# ---------- geometry read back from the STEP file ----------
def unit(v):
    return np.asarray(v, float) / np.linalg.norm(v)


def canon(u):
    """one sign for a direction, so that parallel axes compare equal"""
    u = unit(u)
    return u if u[np.argmax(np.abs(u) > 1e-6)] > 0 else -u


def perp(u):
    a = unit(np.cross(u, np.eye(3)[np.argmin(np.abs(u))]))
    return a, np.cross(u, a)


def within(x, r, tol=0.0):
    return (r[0] is None or x >= r[0] - tol) and (r[1] is None or x <= r[1] + tol)


class Part:
    def __init__(self, step):
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from OCP.STEPControl import STEPControl_Reader
        from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopoDS import TopoDS
        rd = STEPControl_Reader()
        if int(rd.ReadFile(str(step))) != 1:
            raise ValueError("STEP file does not read")
        rd.TransferRoots()
        shape = rd.OneShape()
        ex, self.solids = TopExp_Explorer(shape, TopAbs_SOLID), 0
        while ex.More():
            self.solids += 1
            ex.Next()
        if not self.solids:
            raise ValueError("STEP file holds no solid")
        g = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, g)
        self.volume = abs(g.Mass())
        BRepMesh_IncrementalMesh(shape, 0.02, False, 0.15, False)
        self.planes, cyl, self.cones, self.curved, T = [], [], [], [], []
        as_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face   # OCCT 7 / OCCT 8 bindings
        ex = TopExp_Explorer(shape, TopAbs_FACE)
        while ex.More():
            self._face(as_face(ex.Current()), cyl, T)
            ex.Next()
        self.tri = np.concatenate(T)
        self.pts = self.tri.reshape(-1, 3)
        self.holes, self.arcs, self.bosses, self.rounds = self._cylinders(cyl, self.curved)
        self._bare_countersinks()
        self._soft(cyl)

    def _face(self, f, cyl, T):
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.BRepTools import BRepTools
        from OCP.TopAbs import TopAbs_REVERSED
        from OCP.TopLoc import TopLoc_Location
        loc = TopLoc_Location()
        m = BRep_Tool.Triangulation_s(f, loc)
        if m is None:
            return
        tr = loc.Transformation()
        xyz = lambda p: (p.X(), p.Y(), p.Z())
        P = np.array([xyz(m.Node(i + 1).Transformed(tr)) for i in range(m.NbNodes())])
        I = np.array([m.Triangle(i + 1).Get() for i in range(m.NbTriangles())]) - 1
        flip = f.Orientation() == TopAbs_REVERSED
        t = P[I][:, ::-1] if flip else P[I]
        T.append(t)
        s = BRepAdaptor_Surface(f)
        kind = str(s.GetType()).split("_")[-1]
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        area = np.linalg.norm(n, axis=1) / 2
        if kind == "Plane":
            self.planes.append({"n": unit(n.sum(0)), "p": t[0, 0], "area": area.sum(), "tri": t, "ta": area})
        elif kind != "Cylinder":
            self.curved.append(t.reshape(-1, 3))
        if kind in ("Cylinder", "Cone"):
            q = s.Cylinder() if kind == "Cylinder" else s.Cone()
            a, o = np.array(xyz(q.Axis().Direction())), np.array(xyz(q.Axis().Location()))
            c = t.mean(1) - o
            rad = c - np.outer(c @ a, a)
            convex = float((n * rad).sum()) > 0
            if kind == "Cone":
                self.cones.append({"a": canon(a), "o": o, "convex": convex, "deg": 2 * abs(math.degrees(q.SemiAngle())),
                                   "r": self._span(np.linalg.norm(np.cross(t.reshape(-1, 3) - o, a), axis=1)), "iv": self._span(t.reshape(-1, 3) @ canon(a))})
                return
            x, y = np.array(xyz(q.XAxis().Direction())), np.array(xyz(q.YAxis().Direction()))
            u0, u1, *_ = BRepTools.UVBounds_s(f)
            th = np.linspace(u0, u1, 181)
            w = canon(a)
            e1, e2 = perp(w)
            d = np.outer(np.cos(th), x) + np.outer(np.sin(th), y)
            bins = set(np.floor((np.degrees(np.arctan2(d @ e2, d @ e1)) % 360) / 5).astype(int) % 72)
            h = t.reshape(-1, 3) @ w
            cyl.append({"a": w, "o": o - (o @ w) * w, "d": 2 * q.Radius(), "convex": convex, "bins": bins, "iv": [h.min(), h.max()], "pts": t.reshape(-1, 3)})

    @staticmethod
    def _span(x):
        return [float(x.min()), float(x.max())]

    @staticmethod
    def _past_blends(g, iv, curved):
        """the length of a cylinder up to the faces beyond the small fillets and chamfers at its ends"""
        r, lo, hi = g["d"] / 2, *iv
        size = 1.02 * max(BLEND, BLEND_SHARE * min(g["d"], hi - lo))
        for P in curved:
            t, q = P @ g["a"], np.linalg.norm(np.cross(P - g["o"], g["a"]), axis=1)
            # it starts on the cylinder's rim, stays small, and is no drill point (those run to the axis)
            if np.ptp(t) > size or q.min() < max(0.3 * r, r - size) or q.max() > r + size or min(abs(q.min() - r), abs(q.max() - r)) > 0.03:
                continue
            if abs(t.max() - iv[0]) < 0.03:
                lo = min(lo, t.min())
            if abs(t.min() - iv[1]) < 0.03:
                hi = max(hi, t.max())
        return [lo, hi]

    @staticmethod
    def _cylinders(cyl, curved=()):
        groups = []
        for c in cyl:
            for g in groups:
                if g["convex"] == c["convex"] and abs(g["d"] - c["d"]) < 0.01 and abs(g["a"] @ c["a"]) > 1 - 1e-7 and np.linalg.norm(g["o"] - c["o"]) < 0.02:
                    g["faces"].append(c)
                    break
            else:
                groups.append({**c, "faces": [c]})
        out = [], [], [], []
        for g in groups:
            g["bins"] = set().union(*(c["bins"] for c in g["faces"]))
            iv = []
            for a, b in sorted(c["iv"] for c in g.pop("faces")):
                if iv and a <= iv[-1][1] + 0.01:
                    iv[-1][1] = max(iv[-1][1], b)
                else:
                    iv.append([a, b])
            iv = [Part._past_blends(g, x, curved) for x in iv]
            g["ivs"], g["iv"] = iv, [iv[0][0], iv[-1][1]]
            full = len(g["bins"]) >= 66   # 330 deg
            (out[2 if g["convex"] else 0] if full else out[3 if g["convex"] else 1]).append(g)
        return out

    def _bare_countersinks(self):
        """a hole whose short straight part is used up by its countersink and edge finish still is a hole, as wide as its narrowest place"""
        for c in self.cones:
            o = c["o"] - (c["o"] @ c["a"]) * c["a"]
            if c["convex"] or any(abs(h["a"] @ c["a"]) > 1 - 1e-6 and np.linalg.norm(h["o"] - o) < 0.05 for h in self.holes + self.arcs):
                continue
            near = [(np.linalg.norm(np.cross(P - o, c["a"]), axis=1), P @ c["a"]) for P in self.curved]
            near = [(q, t) for q, t in near if q.max() < c["r"][1] + 1.5 * BLEND and np.ptp(q) < 0.9 * q.max() and t.min() < c["iv"][1] + 0.03 and t.max() > c["iv"][0] - 0.03]
            lo = min(q.min() for q, _ in near) if near else 0
            if lo > 0.3:   # a drill point runs to the axis
                iv = [min(t.min() for _, t in near), max(t.max() for _, t in near)]
                self.holes.append({"a": c["a"], "o": o, "d": 2 * lo, "convex": False, "bins": set(range(72)), "ivs": [iv], "iv": iv})

    def _soft(self, cyl):
        """faces that are edge finish, and the curved faces that are not (for sizes measured to a rounded tip)"""
        flat = [p["tri"].reshape(-1, 3) for p in self.planes if min(np.ptp(p["tri"].reshape(-1, 3) @ e) for e in self._in_plane(p)) <= 1.5 * BLEND]
        small = [c["pts"] for c in cyl if c["convex"] and c["d"] <= 2.04 * BLEND and len(c["bins"]) < 66]
        big = [c["pts"] for c in cyl if c["convex"] and not (c["d"] <= 2.04 * BLEND and len(c["bins"]) < 66)]
        none = [np.empty((0, 3))]
        self.soft, self.round = np.concatenate(flat + small + none), np.concatenate(big + none)

    def tips(self, e):
        """how many ends of the part in direction e are sharp tips that were rounded or cut by edge finish, so that up to BLEND is missing there"""
        n = 0
        for d in (e, -e):
            top = (self.pts @ d).max() - 0.01
            held = any(p["n"] @ d > 1 - 1e-6 and p["p"] @ d > top for p in self.planes) or (len(self.round) and (self.round @ d).max() > top)
            n += bool(not held and len(self.soft) and (self.soft @ d).max() > top)
        return n

    # lines through the part: crossings of the mesh, sorted, per line
    def cross(self, uv, axis, e1, e2):
        z, tri = [[] for _ in uv], self.tri
        A = np.stack([tri @ e1, tri @ e2], -1)
        H = tri @ axis
        order = np.argsort(uv[:, 0])
        us = uv[order, 0]
        lo, hi = np.searchsorted(us, A[..., 0].min(1)), np.searchsorted(us, A[..., 0].max(1))
        for k in np.nonzero(hi > lo)[0]:
            idx = order[lo[k]:hi[k]]
            p, (a, b, c) = uv[idx], A[k]
            det = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
            if abs(det) < 1e-12:
                continue
            s = ((p[:, 0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (p[:, 1] - a[1])) / det
            t = ((b[0] - a[0]) * (p[:, 1] - a[1]) - (p[:, 0] - a[0]) * (b[1] - a[1])) / det
            for i in np.nonzero((s >= 0) & (t >= 0) & (s + t <= 1))[0]:
                z[idx[i]].append((H[k, 0] + s[i] * (H[k, 1] - H[k, 0]) + t[i] * (H[k, 2] - H[k, 0]), k))
        return [sorted(q) for q in z]

    def runs_of(self, hits):
        h = [q[0] for q in hits]
        h = [x for i, x in enumerate(h) if i == 0 or x - h[i - 1] > 1e-6]
        return list(zip(h[::2], h[1::2])) if len(h) % 2 == 0 else []

    def frames(self):
        out = [np.eye(3)]
        big = sorted(self.planes, key=lambda p: -p["area"])[:6]
        for p, q in itertools.combinations(big, 2):
            if abs(p["n"] @ q["n"]) < 1e-6:
                out.append(np.array([p["n"], q["n"], np.cross(p["n"], q["n"])]))
        return out

    def facing(self, sign):
        """(distance, direction, middle, plane) from points on flat faces through solid (sign -1) or air (+1) to an opposite flat face; weight = face area share"""
        rng, out = np.random.default_rng(0), []
        flat = [(p["n"], p["p"] @ p["n"]) for p in self.planes]
        N = np.cross(self.tri[:, 1] - self.tri[:, 0], self.tri[:, 2] - self.tri[:, 0])
        N /= np.maximum(np.linalg.norm(N, axis=1), 1e-300)[:, None]
        for p in self.planes:
            m = 16
            k = rng.choice(len(p["tri"]), m, p=p["ta"] / p["ta"].sum())
            b = rng.dirichlet((1, 1, 1), m)
            q = (p["tri"][k] * b[:, :, None]).sum(1)
            d = sign * p["n"]
            e1, e2 = perp(d)
            for x, hits in zip(q, self.cross(np.stack([q @ e1, q @ e2], 1), d, e1, e2)):
                nxt = [(h - x @ d, i) for h, i in hits if h - x @ d > 1e-4]
                if nxt and N[nxt[0][1]] @ p["n"] < -1 + 1e-6 and any(abs(f @ N[nxt[0][1]] - 1) < 1e-6 and abs(self.tri[nxt[0][1], 0] @ f - c) < 1e-3 for f, c in flat):
                    out.append((nxt[0][0], canon(d), x + d * nxt[0][0] / 2, p, p["area"] / m))
        return out

    def gaps(self, w):
        """separate air gaps of width w: same direction, same middle plane, and not split by solid along the way"""
        found = []
        for dist, d, mid, p, _ in self.facing(+1):
            if not within(dist, w, 0.02):
                continue
            V = p["tri"].reshape(-1, 3)
            L = max((np.ptp(V @ a), tuple(a)) for a in self._in_plane(p))
            c = (V.max(0) + V.min(0)) / 2
            c = c - ((c - mid) @ d) * d
            for g in found:
                if abs(g["d"] @ d) > 1 - 1e-6 and np.linalg.norm(g["c"] - c) < 0.5 + 0.25 * min(L[0], g["len"]) and abs((g["c"] - c) @ d) < 0.3:
                    break
            else:
                found.append({"d": d, "c": c, "w": dist, "len": L[0], "a": canon(np.cross(d, L[1]))})
        return found

    def _in_plane(self, p):
        best = None
        t = p["tri"]
        for e in np.concatenate([t[:, 1] - t[:, 0], t[:, 2] - t[:, 1], t[:, 0] - t[:, 2]]):
            if np.linalg.norm(e) > 1e-6:
                u = unit(e)
                v = np.cross(p["n"], u)
                V = t.reshape(-1, 3)
                a = np.ptp(V @ u) * np.ptp(V @ v)
                if best is None or a < best[0] - 1e-9:
                    best = (a, u, v)
        return best[1:]

    def sel(self, s):
        if isinstance(s, (list, tuple)):
            return [h for h in self.holes if within(h["d"], s, 0.005)]
        if "boss" in s:
            return [h for h in self.bosses if within(h["d"], s["boss"], 0.005)]
        if "arc" in s:
            return [h for h in self.arcs + self.holes if within(h["d"], s["arc"], 0.005)]
        if "slot" in s:
            return [{"a": g["a"], "o": g["c"] - (g["c"] @ g["a"]) * g["a"]} for g in self.gaps(s["slot"])]
        raise ValueError(f"unknown selector {s}")


# ---------- facts ----------
def plane_xy(hs):
    """axes of the holes as points in the plane across them, per set of parallel holes"""
    sets = []
    for h in hs:
        for a, L in sets:
            if abs(a @ h["a"]) > 1 - 1e-6:
                L.append(h)
                break
        else:
            sets.append((h["a"], [h]))
    for a, L in sets:
        e1, e2 = perp(a)
        yield a, e1, e2, np.array([[h["o"] @ e1, h["o"] @ e2] for h in L])


def has(X, p, tol):
    return bool((np.linalg.norm(X - p, axis=1) <= tol).any())


def pattern(part, f):
    tol, kind, near = f.get("tol", 0.2), f["kind"], []
    for a, e1, e2, X in plane_xy(part.sel(f["d"])):
        D = np.linalg.norm(X[:, None] - X[None], axis=2)
        pairs = [(i, j) for i in range(len(X)) for j in range(len(X)) if i != j]
        if kind == "pair":
            near += [round(float(D[i, j]), 2) for i, j in pairs if i < j]
            if any(abs(D[i, j] - f["dist"]) <= tol for i, j in pairs):
                return True, f"pair at {f['dist']}"
        elif kind in ("rect", "grid"):
            nu, nv, pu, pv = (2, 2, f["a"], f["b"]) if kind == "rect" else (f["nu"], f["nv"], f["pu"], f["pv"])
            near += sorted({round(float(D[i, j]), 2) for i, j in pairs if i < j})[:6]
            for i, j in pairs:
                if abs(D[i, j] - pu) <= tol:
                    u = (X[j] - X[i]) / D[i, j]
                    v = np.array([-u[1], u[0]])
                    if all(has(X, X[i] + r * pu * u + s * pv * v, tol * 1.5) for r in range(nu) for s in range(nv)):
                        return True, f"{nu} x {nv} at {pu} x {pv}"
        elif kind == "line":
            for i, j in pairs:
                p = f.get("pitch") or D[i, j]
                if abs(D[i, j] - p) <= tol and all(has(X, X[i] + r * p * (X[j] - X[i]) / D[i, j], tol * 1.5) for r in range(f["n"])):
                    return True, f"{f['n']} in line at {p:.2f}"
            near += [round(float(D[i, j]), 2) for i, j in pairs if i < j][:6]
        elif kind == "bcd":
            C = [X.mean(0)] + [np.array([h["o"] @ e1, h["o"] @ e2]) for h in part.holes + part.bosses + part.arcs if abs(h["a"] @ a) > 1 - 1e-6]
            for c in C:
                on = X[np.abs(np.linalg.norm(X - c, axis=1) - f["dia"] / 2) <= tol]
                near.append(round(float(2 * np.linalg.norm(X - c, axis=1).mean()), 2))
                if len(on) == f["n"]:
                    th = np.sort(np.degrees(np.arctan2(*(on - c).T[::-1])) % 360)
                    if np.abs(np.diff(np.append(th, th[0] + 360)) - 360 / f["n"]).max() < 1.5:
                        return True, f"{f['n']} on dia {f['dia']}"
        else:
            raise ValueError(f"unknown pattern {kind}")
    return False, f"not found; spacings seen {near[:8]}"


def material(text):
    for name, (rx, tags, sy, E, rho) in MATERIALS.items():
        if re.search(rx, text.lower().replace("_", " ")):
            return {"name": name, "tags": tags.split(), "sy": sy, "E": E, "rho": rho}


def claimed_material(rec):
    """the material the tool says it used; its echo of the request text does not count"""
    found = []

    def walk(o, key=""):
        if isinstance(o, dict):
            if re.search("material", str(o.get("key", "")), re.I) and o.get("value") is not None:
                found.append(str(o["value"]))
            for k, v in o.items():
                walk(v, k)
        elif isinstance(o, list):
            for v in o:
                walk(v, key)
        elif isinstance(o, str) and re.fullmatch("material(_?(name|id|key))?", key, re.I):
            found.append(o)
    walk(rec.get("requirements"))
    walk({k: v for k, v in rec.items() if k != "requirements"})
    return next((m for m in map(material, found) if m), None)


def check(part, f, mat):
    """(True | False | None = cannot be checked here, what was measured)"""
    k, tol = f["k"], f.get("tol", 0.2)
    if k in ("holes", "boss"):
        hs = part.sel(f["d"] if k == "holes" else {"boss": f["d"]})
        if k == "holes":
            if f.get("through") is not None or f.get("csk"):
                keep = []
                for h in hs:
                    e1, e2 = perp(h["a"])
                    ends = [x for iv in h["ivs"] for x in iv]          # metal more than 12 d away, such as a slanted peg in front of a screw hole, closes no hole (2 Jan 2027; before, it did)
                    solid = any(min(ends) - 12 * h["d"] < z[0] < max(ends) + 12 * h["d"] for z in part.cross(np.array([[h["o"] @ e1 + 1e-4, h["o"] @ e2 + 2e-4]]), h["a"], e1, e2)[0])
                    csk = any(not c["convex"] and abs(c["a"] @ h["a"]) > 1 - 1e-6 and np.linalg.norm(np.cross(c["o"] - h["o"], h["a"])) < 0.05 and 60 <= c["deg"] <= 130
                              and max(q["r"][1] for q in part.cones if np.linalg.norm(np.cross(q["o"] - h["o"], h["a"])) < 0.05) - h["d"] / 2 > max(0.6, 0.2 * h["d"]) for c in part.cones)   # a broken edge is no countersink
                    if (f.get("through") is None or solid != f["through"]) and (not f.get("csk") or csk):
                        keep.append(h)
                hs = keep
            size = f.get("depth") or f.get("step_depth")
            if size:
                hs = [h for h in hs if any(within(b - a, size, 0.02) for a, b in h["ivs"])]
            n = len(hs)
        else:
            n = sum(1 for h in hs for a, b in h["ivs"] if within(b - a, f.get("len", [None, None]), 0.02))
        want = f.get("n", [1, None])
        want = [want, want] if isinstance(want, int) else want
        seen = sorted(round(h["d"], 2) for h in (part.holes if k == "holes" else part.bosses))
        return within(n, want), f"{n} found, all diameters {seen[:14]}"
    if k == "arc":
        return bool(part.sel({"arc": f["d"]})), f"concave diameters {sorted({round(h['d'], 2) for h in part.arcs + part.holes})[:12]}"
    if k == "pattern":
        return pattern(part, f)
    if k == "center":
        hs = part.sel(f["holes"])
        if not hs:
            return False, "no such hole"
        a = hs[0]["a"]
        off = [abs(np.mean([h["o"] @ e for h in hs]) - (np.max(part.pts @ e) + np.min(part.pts @ e)) / 2) for e in perp_frame(part, a)]
        return max(off) <= f.get("tol", 0.3), f"off centre by {max(off):.2f}"
    if k == "concentric":
        A, B = part.sel(f["a"]), part.sel(f["b"])
        if not A or not B:
            return False, "no such holes"
        d = np.mean([h["o"] for h in A], 0) - np.mean([h["o"] for h in B], 0)
        d = np.linalg.norm(d - (d @ A[0]["a"]) * A[0]["a"])
        return d <= tol, f"centres {d:.2f} apart"
    if k == "hole_dist":
        ds = [float(np.linalg.norm(a["o"] - b["o"])) for a in part.sel(f["a"]) for b in part.sel(f["b"]) if a is not b and abs(a["a"] @ b["a"]) > 1 - 1e-6]
        return any(abs(d - f["dist"]) <= tol for d in ds), f"distances {[round(d, 2) for d in ds[:6]]}"
    if k == "axes_angle":
        an = {round(math.degrees(math.acos(min(1, abs(a["a"] @ b["a"])))), 1) for a in part.sel(f["a"]) for b in part.sel(f["b"]) if a is not b}
        return any(abs(x - f["deg"]) <= 1 for x in an), f"angles {sorted(an)}"
    if k == "axis_to_face":
        ds = {round(float(abs((p["p"] - h["o"]) @ p["n"])), 2) for h in part.sel(f["holes"] if "holes" in f else {"arc": f["arc"]}) for p in part.planes if abs(p["n"] @ h["a"]) < 1e-6}
        return any(abs(d - f["dist"]) <= tol for d in ds), f"axis to flat faces {sorted(ds)[:10]}"
    if k == "axis_tilt":
        big = max((p["area"] for p in part.planes), default=0)
        an = {round(math.degrees(math.acos(min(1, abs(h["a"] @ p["n"])))), 1) for h in part.sel(f["holes"]) for p in part.planes if p["area"] > 0.15 * big}
        return any(abs(x - f["deg"]) <= 0.5 for x in an), f"angles to the main faces {sorted(an)}"
    if k == "bbox":
        seen = None
        for F in part.frames():
            s = np.ptp(part.pts @ F.T, axis=0)
            seen = s if seen is None else seen
            short = [BLEND * part.tips(e) for e in F]
            for d in itertools.permutations(f["dims"]):
                if all(w is None or (within(x, [None, w[1]], 0.05) and within(x + m, [w[0], None], 0.05) if isinstance(w, list) else -f.get("tol", 0.3) - m <= x - w <= f.get("tol", 0.3)) for x, w, m in zip(s, d, short)):
                    return True, f"{np.round(s, 2).tolist()}"
        return False, f"{np.round(seen, 2).tolist()}"
    if k == "extent_along":
        hs = part.sel(f["holes"])
        s = {round(float(np.ptp(part.pts @ h["a"])), 2) for h in hs}
        return any(within(x, f["v"], 0.1) for x in s), f"size along the axis {sorted(s)}"
    if k == "across":
        F = part.facing(-1)
        hit = [x for x in F if abs(x[0] - f["v"]) <= f.get("tol", 0.1)]
        dirs = []
        for x in hit:
            if not any(abs(x[1] @ d) > 1 - 1e-6 for d in dirs):
                dirs.append(x[1])
        share = sum(x[4] for x in hit) / max(1e-9, sum(x[4] for x in F))
        return len(dirs) >= f.get("n", 1) and share >= 0.25, f"{len(dirs)} directions, {100 * share:.0f}% of the flat area; seen {sorted({round(x[0], 2) for x in F})[:10]}"
    if k == "gap":
        g = part.gaps(f["w"])
        return len(g) >= f.get("n", 1), f"{len(g)} gaps; all gaps {sorted({round(x[0], 2) for x in part.facing(+1)})[:10]}"
    if k == "slot":
        g = [x for x in part.gaps(f["w"]) if within(x["len"], [f["len"][0] - x["w"], f["len"][1]], 0.1)]
        return len(g) == f["n"], f"{len(g)} slots, flat lengths {[round(x['len'], 1) for x in g][:8]}"
    if k == "corner":
        g = [h for h in part.rounds if within(h["d"] / 2, f["r"], 0.005)]
        return len(g) >= f["n"], f"{len(g)} rounded corners, radii {sorted({round(h['d'] / 2, 2) for h in part.rounds})[:8]}"
    if k == "plane_angle":
        ps, seen = [p for p in part.planes if p["area"] > 1 and min(np.ptp(p["tri"].reshape(-1, 3) @ e) for e in part._in_plane(p)) > 1.5 * BLEND], set()   # chamfers do not count
        for p, q in itertools.combinations(ps, 2):
            a = math.degrees(math.acos(min(1, abs(p["n"] @ q["n"]))))
            seen.add(round(a, 1))
            if abs(a - f["deg"]) <= 0.5 and (not f.get("oblique") or any(abs(abs(r["n"] @ p["n"]) - math.sqrt(.5)) < 0.01 and abs(abs(r["n"] @ q["n"]) - math.sqrt(.5)) < 0.01 for r in ps)):
                return True, f"{a:.1f} deg"
        return False, f"angles {sorted(seen)[:10]}"
    if k == "runs":
        best = 0
        for i in range(3):
            a, e1, e2 = np.eye(3)[i], np.eye(3)[i - 1], np.eye(3)[i - 2]
            lo, hi = part.pts.min(0), part.pts.max(0)
            g = [lo @ e + (np.arange(40) + 0.513) / 40 * ((hi - lo) @ e) for e in (e1, e2)]
            best = max([best] + [len(part.runs_of(h)) for h in part.cross(np.stack(np.meshgrid(*g), -1).reshape(-1, 2), a, e1, e2)])
        return best == f["n"], f"{best} runs"
    if k == "ring":
        cyl = sorted(part.bosses + part.holes, key=lambda c: -c["d"])
        if not cyl and not part.arcs:
            return False, "no round axis"
        # measured in the middle of the part, round the largest full cylinders
        seen = set()
        for c in (cyl or part.arcs)[:3]:
            e1, e2 = perp(c["a"])
            h = part.pts @ c["a"]
            R = np.linalg.norm(part.pts - c["o"] - np.outer(h, c["a"]), axis=1).max()
            rs, th = np.linspace(0.1, 0.995, 40) * R, np.radians(np.arange(0, 360, 0.5) + 0.123)
            uv = np.array([c["o"] @ e1, c["o"] @ e2]) + np.stack([np.outer(rs, np.cos(th)), np.outer(rs, np.sin(th))], -1)
            mid = (h.max() + h.min()) / 2 + 0.0137
            ins = np.array([any(a < mid < b for a, b in part.runs_of(q)) for q in part.cross(uv.reshape(-1, 2), c["a"], e1, e2)]).reshape(40, -1)
            seen |= set((ins & ~np.roll(ins, 1, 1)).sum(1).tolist())
        return f["n"] in seen, f"solid runs round the axis {sorted(seen)}"
    if k == "volume":
        return within(part.volume, f["v"]), f"{part.volume:.0f} mm3"
    if k == "material":
        return (None, "the tool names no material") if not mat else (bool(set(mat["tags"]) & set(f["any"])), mat["name"])
    if k == "mass":
        if not mat:
            return None, "the tool names no material"
        m = part.volume * 1e-9 * mat["rho"]
        return m <= f["max"] * 1.01, f"{1000 * m:.1f} g"
    if k == "load":
        return strength(part, f, mat)
    raise ValueError(f"unknown fact {k}")


def perp_frame(part, a):
    """the two directions across `a` that follow the part: global axes if they fit, else its flat faces"""
    c = [e for e in np.eye(3) if abs(e @ a) < 1e-6] + [p["n"] for p in sorted(part.planes, key=lambda p: -p["area"]) if abs(p["n"] @ a) < 1e-6]
    return (c[0], np.cross(a, c[0])) if c else perp(a)


# ---------- strength: own brick FEA ----------
XI = np.array([[i, j, k] for k in (-1, 1) for j in (-1, 1) for i in (-1, 1)], float)


def bmat(p, d):
    """strain from 8 corner displacements and 3 incompatible modes (Wilson's 1-xi^2), at natural point p of a d[0] x d[1] x d[2] box"""
    g = np.empty((11, 3))
    for a in range(3):
        o = [b for b in range(3) if b != a]
        g[:8, a] = XI[:, a] / 8 * (1 + XI[:, o[0]] * p[o[0]]) * (1 + XI[:, o[1]] * p[o[1]]) * 2 / d[a]
        g[8:, a] = 0
        g[8 + a, a] = -2 * p[a] * 2 / d[a]
    B = np.zeros((6, 33))
    for n in range(11):
        x, y, z = g[n]
        B[:, 3 * n:3 * n + 3] = [[x, 0, 0], [0, y, 0], [0, 0, z], [y, x, 0], [0, z, y], [z, 0, x]]
    return B


def brick(d, E, nu=0.33):
    lam, mu = E * nu / (1 + nu) / (1 - 2 * nu), E / 2 / (1 + nu)
    C = np.diag([2 * mu] * 3 + [mu] * 3)
    C[:3, :3] += lam
    K, q = np.zeros((33, 33)), 1 / math.sqrt(3)
    for p in XI * q:
        B = bmat(p, d)
        K += B.T @ C @ B * np.prod(d) / 8
    R = -np.linalg.solve(K[24:, 24:], K[24:, :24])
    S = [C @ (lambda B: B[:, :24] + B[:, 24:] @ R)(bmat(p, d)) for p in np.vstack([np.zeros(3), np.eye(3), -np.eye(3)])]
    return K[:24, :24] + K[:24, 24:] @ R, np.array(S)


def grid_lines(part, h):
    out = []
    for i in range(3):
        lo, hi = part.pts[:, i].min(), part.pts[:, i].max()
        cut = sorted([lo, hi] + [float(p["p"][i]) for p in part.planes if abs(p["n"][i]) > 1 - 1e-9])
        keep = [lo]
        for c in cut:
            if c - keep[-1] > 0.15 * h:
                keep.append(c)
        if len(keep) > 1 and hi - keep[-1] > 0:
            keep[-1] = hi
        out.append(np.concatenate([np.linspace(a, b, max(1 if b - a < 0.6 * h else 2, math.ceil((b - a) / h)) + 1)[:-1] for a, b in zip(keep, keep[1:])] + [[hi]]))
    return out


class Bricks:
    def __init__(self, part, E, cells=None):
        import scipy.sparse as sp
        from scipy.sparse.csgraph import connected_components
        h = (part.volume / (cells or CELLS)) ** (1 / 3)
        G = self.G = grid_lines(part, h)
        n = [len(g) - 1 for g in G]
        D = [np.diff(g) for g in G]
        uv = np.stack(np.meshgrid(*[(g[:-1, None] + np.diff(g)[:, None] * np.array([0.2537, 0.7519])).ravel() for g in G[:2]], indexing="ij"), -1).reshape(-1, 2)
        fill = np.zeros(n)
        for m, hits in enumerate(part.cross(uv, np.eye(3)[2], *np.eye(3)[:2])):
            i, j = divmod(m, 2 * n[1])
            for a, b in part.runs_of(hits):
                fill[i // 2, j // 2] += np.clip(np.minimum(b, G[2][1:]) - np.maximum(a, G[2][:-1]), 0, None) / D[2] / 4
        ijk = np.argwhere(fill > 0.3)
        nid = lambda q: (q[..., 0] * (n[1] + 1) + q[..., 1]) * (n[2] + 1) + q[..., 2]
        con = nid(ijk[:, None, :] + ((XI + 1) / 2).astype(int)[None])
        used, con = np.unique(con, return_inverse=True)
        con = con.reshape(-1, 8)
        m = len(con)
        _, lab = connected_components(sp.coo_matrix((np.ones(7 * m), (np.repeat(con[:, 0], 7), con[:, 1:].ravel())), shape=(len(used),) * 2), directed=False)
        ok = lab[con[:, 0]] == np.bincount(lab).argmax()
        ijk, con = ijk[ok], con[ok]
        u2, con = np.unique(con, return_inverse=True)
        self.con, used = con.reshape(-1, 8), used[u2]
        i, r = np.divmod(used, (n[1] + 1) * (n[2] + 1))
        j, k = np.divmod(r, n[2] + 1)
        self.X = np.stack([G[0][i], G[1][j], G[2][k]], 1)
        self.h = h
        self.size = np.stack([D[a][ijk[:, a]] for a in range(3)], 1)
        self.fill = np.clip(fill[tuple(ijk.T)], 0, 1)
        self.mid = self.X[self.con].mean(1)
        uniq, self.kind = np.unique(np.round(self.size, 4), axis=0, return_inverse=True)
        self.kind = self.kind.ravel()
        KS = [brick(d, E) for d in uniq]
        self.S = [x[1] for x in KS]
        dof = (3 * self.con[:, :, None] + np.arange(3)).reshape(-1, 24)
        V = np.stack([x[0] for x in KS])[self.kind] * self.fill[:, None, None]
        self.dof = dof
        self.K = sp.csr_matrix((V.ravel(), (np.repeat(dof, 24, 1).ravel(), np.tile(dof, (1, 24)).ravel())), shape=(3 * len(self.X),) * 2)

    def solve(self, fixed, loaded, F):
        """max displacement of the loaded nodes along F, and the von Mises stress away from the supports and the load"""
        import pyamg
        import scipy.sparse.linalg as sl
        X = self.X
        free = np.ones(3 * len(X), bool)
        free[(3 * fixed[:, None] + np.arange(3)).ravel()] = False
        f = np.zeros((len(X), 3))
        f[loaded] = F / len(loaded)
        x, y, z = (X - X.mean(0)).T
        B = np.zeros((3 * len(X), 6))
        B[0::3, 0] = B[1::3, 1] = B[2::3, 2] = 1
        B[0::3, 3], B[1::3, 3], B[1::3, 4], B[2::3, 4], B[2::3, 5], B[0::3, 5] = -y, x, -z, y, -x, z
        A = self.K[free][:, free].tobsr((1, 1)).tocsr()
        ml = pyamg.smoothed_aggregation_solver(A, B=B[free], max_coarse=300)
        sol, info = sl.cg(A, f.ravel()[free], rtol=1e-6, maxiter=1500, M=ml.aspreconditioner())
        if info:
            raise RuntimeError("the check model did not converge")
        u = np.zeros(3 * len(X))
        u[free] = sol
        vm = np.zeros(len(self.con))
        for k, S in enumerate(self.S):
            e = np.nonzero(self.kind == k)[0]
            s = np.einsum("pij,ej->epi", S, u[self.dof[e]])
            a, b, c, xy, yz, zx = np.moveaxis(s, 2, 0)
            vm[e] = np.sqrt(((a - b) ** 2 + (b - c) ** 2 + (c - a) ** 2) / 2 + 3 * (xy ** 2 + yz ** 2 + zx ** 2)).max(1)
        from scipy.spatial import cKDTree
        away = np.minimum(cKDTree(X[fixed]).query(self.mid)[0], cKDTree(X[loaded]).query(self.mid)[0]) > 1.5 * self.size.max(1)
        away &= self.fill > 0.5
        if not away.any():
            raise RuntimeError("no material away from supports and load")
        v, w = vm[away], (self.fill * self.size.prod(1))[away]
        o = np.argsort(v)
        top = v[o][min(len(o) - 1, np.searchsorted(np.cumsum(w[o]), 0.997 * w.sum()))]   # MY CHOICE: the top 0.3 % of volume is corner noise of the stepped mesh
        return float((u.reshape(-1, 3)[loaded] @ unit(F)).max()), float(top)


def strength(part, f, mat):
    """Load N (newton) on `on`, held at `fix`, both {"holes": range, "pick": i}, {"arc": range}, {"gap": range}; `on` also takes
      {"reach": L} at L from the mounting face along the fixing-hole axis, {"far": q} the outermost fraction q of that reach, {"far_from_fix": q} the end farthest from the support,
      {"spread": true} everything off the wall, {"center_patch": s} an s-wide patch in the middle.
    dir: along_fix | perp_fix | perp_both (fix and load axes) | along_line, perp_line (line of the fixing holes if there are several, else fix to load) | perp_thin | perp_any.
    Where the sentence leaves the direction open, the kindest one counts and the other is reported. The support is the hole walls plus a washer patch; if that fails on a part that
    stands off its wall and is not loaded along the screws, the whole mounting face is clamped and the part is only called wrong when it fails then too."""
    if not mat:
        return None, "the tool names no material"
    m = Bricks(part, mat["E"])
    X = m.X

    def near(h):
        r = np.linalg.norm(np.cross(X - h["o"], h["a"]), axis=1)
        t = X @ h["a"]
        inside = np.any([(t >= a - 0.6 * m.h) & (t <= b + 0.6 * m.h) for a, b in h["ivs"]], 0)
        for q in (0.8, 1.2, 2):
            idx = np.nonzero(inside & (r < h["d"] / 2 + q * m.h) & (r > h["d"] / 2 - m.h))[0]
            if len(idx) >= 8:
                break
        return idx

    def pick(s):
        if "gap" in s:
            g = part.gaps(s["gap"])
            d = [np.nonzero((np.abs(np.abs((X - q["c"]) @ q["d"]) - q["w"] / 2) < 0.8 * m.h) & (np.linalg.norm(X - q["c"], axis=1) < q["w"]))[0] for q in g]
            return [], np.unique(np.concatenate(d)) if d else np.array([], int)
        hs = part.sel(s["holes"] if "holes" in s else {"arc": s["arc"]})
        hs = sorted(hs, key=lambda h: tuple(np.round(h["o"], 3)))
        hs = hs[s["pick"]:s["pick"] + 1] if "pick" in s else hs
        return hs, np.unique(np.concatenate([near(h) for h in hs])) if hs else np.array([], int)
    fh, fixed = pick(f["fix"])
    if not len(fixed):
        return None, "the support is not there to hold the part by"
    face = None
    if fh:
        a = fh[0]["a"]
        t, lo, hi = X @ a, min(h["iv"][0] for h in fh), max(h["iv"][1] for h in fh)
        s = 1 if lo - t.min() <= t.max() - hi else -1
        dist = (t - t.min()) if s > 0 else (t.max() - t)
        face = np.nonzero(dist < 1e-6)[0]
        washer = [i for h in fh for i in face[np.linalg.norm(np.cross(X[face] - h["o"], a), axis=1) < 1.5 * h["d"]]]
        fixed = np.unique(np.concatenate([fixed, np.array(washer, int)]))
    on, lh = f["on"], []
    if "holes" in on or "arc" in on or "gap" in on:
        lh, loaded = pick(on)
    elif "far_from_fix" in on:
        ax = np.argmax(np.ptp(X, axis=0))
        c = X[fixed, ax].mean()
        r = np.abs(X[:, ax] - c)
        loaded = np.nonzero(r > r.max() - on["far_from_fix"] * np.ptp(X[:, ax]))[0]
    elif "center_patch" in on:
        e1, e2 = perp_frame(part, a)
        c = np.mean([h["o"] for h in fh], 0)
        loaded = np.nonzero((np.abs((X - c) @ e1) <= on["center_patch"] / 2) & (np.abs((X - c) @ e2) <= on["center_patch"] / 2) & (dist > dist.max() - 1e-6))[0]
    else:
        band = {"reach": lambda: np.abs(dist - on["reach"]) <= max(3, 0.03 * on["reach"], m.h), "far": lambda: dist >= (1 - on["far"]) * dist.max(),
                "spread": lambda: dist >= 0.05 * dist.max()}[next(iter(on))]
        loaded = np.nonzero(band())[0]
    loaded = np.setdiff1d(loaded, fixed)
    if not len(loaded):
        return None, "nothing where the load should act"
    line = X[loaded].mean(0) - X[fixed].mean(0)
    if len(fh) > 1 and f["dir"] in ("along_line", "perp_line"):
        P = np.array([h["o"] for h in fh])
        line = P[np.argmax(np.linalg.norm(P - P[0], axis=1))] - P[0]
    if f["dir"] in ("perp_line", "along_line") and fh:
        line = line - (line @ a) * a
    d = f["dir"]
    if d == "along_fix":
        dirs = [a]
    elif d == "perp_fix":
        dirs = list(perp_frame(part, a))
    elif d == "perp_both":
        dirs = [np.cross(a, lh[0]["a"])] if lh and abs(a @ lh[0]["a"]) < 0.99 else list(perp_frame(part, a))
    elif d == "along_line":
        dirs = [line]
    elif d == "perp_line":
        dirs = [np.cross(a, line)]
    elif d == "perp_thin":
        dirs = [np.cross(np.eye(3)[np.argmin(np.ptp(X, axis=0))], np.eye(3)[np.argmax(np.ptp(X, axis=0))])]
    elif d == "perp_any":
        dirs = [e for i, e in enumerate(np.eye(3)) if i != np.argmax(np.ptp(X, axis=0))]
    else:
        raise ValueError(f"unknown load direction {d}")
    need, lim = f.get("sf") or 1.0, f.get("defl_max")

    def run(fx):
        """(fails in the kindest direction, text)"""
        res = []
        for v in dirs:
            u, s = m.solve(fx, np.setdiff1d(loaded, fx), f["N"] * unit(v))
            sf = mat["sy"] / max(s, 1e-9)
            res.append((min(sf / need, lim / max(u, 1e-12) if lim else 1e9), sf, u, s))
        fails = lambda q: q[1] < SF_BAND * need or bool(lim and q[2] > DEFL_BAND * lim)
        res.sort(reverse=True)
        (_, sf, u, s), bad = res[0], fails(res[0])
        text = f"own FEA: {s:.1f} MPa, yield {mat['sy']}, factor {sf:.2f} (asked {need:g}), deflection {u:.3f} mm" + (f" (limit {lim:g})" if lim else "")
        if not bad and fails(res[-1]):
            text += f" MARGINAL: loaded the other way the factor is {res[-1][1]:.2f} and the deflection {res[-1][2]:.3f} mm"
        elif not bad and (sf < need or (lim and u > lim)):
            text += " MARGINAL: inside the error band of this check"
        return bad, text
    bad, text = run(fixed)
    # only for a part that stands off its wall: on a flat plate or a bridge this face is the part itself, and a load along the screws lifts the face or spans its gap
    off_wall = face is not None and d != "along_fix" and dist[loaded].max() > 1.5 * max(b - a for h in fh for a, b in h["ivs"])
    if bad and off_wall and len(fh) > 1 and len(np.setdiff1d(loaded, face)):
        bad2, t2 = run(np.union1d(fixed, face))
        if not bad2:
            return True, t2 + " MARGINAL: only with the whole mounting face clamped"
    return not bad, text


# ---------- one request ----------
def find(out, name):
    p = Path(name)
    for q in (p, out / p, out / p.name):
        if q.is_file():
            return q
    return next(iter(sorted(out.rglob(p.name))), None)


def score(entry, out, run=None):
    """outcome for one entry from its output folder"""
    out, r = Path(out), {"id": entry["id"], "expect": entry["expect"], "outcome": "crash", "facts": [], **(run or {})}
    if r.get("timeout"):
        return {**r, "outcome": "timeout"}
    mk = find(out, "make.json")
    try:
        rec = json.loads(mk.read_text())
        status = rec["status"]
    except Exception as e:
        return {**r, "detail": f"no readable make.json ({type(e).__name__})"}
    r.update(status=status, reason=str(rec.get("reason") or "")[:400])
    if status in ("refused", "failed"):
        return {**r, "outcome": "missed" if entry["expect"] == "part" else "correct_refusal"}
    if status != "verified":
        return {**r, "detail": f"unknown status {status}"}
    if entry["expect"] != "part":
        return {**r, "outcome": "false_accept"}
    step = (rec.get("files") or {}).get("step")
    step = step and find(out, step)
    if not step:
        return {**r, "outcome": WORST, "detail": "says verified but there is no STEP file"}
    try:
        part = Part(step)
    except Exception as e:
        return {**r, "outcome": WORST, "detail": f"STEP unusable: {e}"}
    mat = claimed_material(rec)
    rows = [{"fact": {"k": "one_solid"}, "ok": part.solids == 1, "measured": f"{part.solids} solids"}]
    for f in entry["facts"]:
        try:
            ok, seen = check(part, f, mat)
        except Exception as e:   # a fault of this scorer must not pass or fail the tool
            ok, seen = None, f"scorer error {type(e).__name__}: {e}"
        rows.append({"fact": f, "ok": None if ok is None else bool(ok), "measured": seen})
    bad = [x for x in rows if x["ok"] is False]
    return {**r, "outcome": WORST if bad else "correct_part", "facts": rows, "unchecked": sum(x["ok"] is None for x in rows), "marginal": any("MARGINAL" in x["measured"] for x in rows)}


MAX_TRIES = 3            # CONTRACT.md section 6: a first answer and at most two retries


def answers(folder):
    """{"spec": text, "facts": text, "try": n} from a reader's folder, the newest answer of each kind; None when there is no spec answer"""
    got = {"try": 1}
    for kind in ("spec", "facts"):
        for n in range(1, MAX_TRIES + 1):
            f = Path(folder) / (f"{kind}.json" if n == 1 else f"{kind}.{n}.json")
            if f.exists():
                got[kind], got["try"] = f.read_text(), max(got["try"], n)
    return got if "spec" in got else None


def loads(text):
    """the JSON object in an answer, or the raw text when there is none (the tool then says so and the reader is asked again)"""
    i, j = text.find("{"), text.rfind("}")
    try:
        return json.loads(text[i:j + 1])
    except ValueError:
        return text


def ask(src, python, fn, *args):
    """a prompt text from the phlasma under test: llm_spec.<fn>(*args)"""
    code = "import sys, json; from phlasma.request import llm_spec as L; sys.stdout.write(getattr(L, sys.argv[1])(*json.load(sys.stdin)))"
    r = subprocess.run([python, "-c", code, fn], input=json.dumps(args), capture_output=True, text=True, cwd=src, env={**os.environ, "PYTHONPATH": str(src)})
    if r.returncode:
        raise SystemExit(f"{fn} failed: {r.stderr[-400:]}")
    return r.stdout


def write_retry(entry, folder, got, made, src, python):
    for kind, notes in (("spec", made.get("feedback")), ("facts", made.get("feedback_facts"))):
        f = Path(folder) / f"retry_{kind}.md"
        f.unlink(missing_ok=True)
        if notes and kind in got and got["try"] < MAX_TRIES and made.get("status") != "verified":
            f.write_text(ask(src, python, "prompt_retry", entry["text"], got[kind], notes, kind))


def run_one(entry, out, src, timeout, python, reads=None):
    out = Path(out).resolve()
    body, got, old = {"text": entry["text"]}, None, out / "make.json"
    if reads is not None:
        got = answers(Path(reads) / entry["id"])
        if got:
            body.update(spec=loads(got["spec"]), **({"facts": loads(got["facts"])} if "facts" in got else {}), **{"try": got["try"]})
        if out.exists() and (out / "job.json").exists():
            before = json.loads((out / "job.json").read_text())
            if before == body and old.exists():
                return json.loads((out / "runner.json").read_text()) if (out / "runner.json").exists() else None
            keep = out.with_name(f"{out.name}.try{before.get('try', 1)}")
            if keep.exists():
                shutil.rmtree(keep)
            out.rename(keep)
    if old.exists() or (out.exists() and any(out.iterdir())):
        raise SystemExit(f"{out} is not empty: use a new --out, or --score-only")
    out.mkdir(parents=True, exist_ok=True)
    job = out / "job.json"
    job.write_text(json.dumps(body))
    env = {**os.environ, "PYTHONPATH": str(src), "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    t = time.time()
    with open(out / "run.log", "w") as log:
        p = subprocess.Popen([python, "-m", "phlasma", "--out", str(out), "cad", "make", str(job)], cwd=out, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            p.wait(timeout)
            late = False
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            late = True
    run = {"seconds": round(time.time() - t, 1), "exit": p.returncode, "timeout": late, **({"tries": body.get("try", 1), "read": bool(got)} if reads is not None else {})}
    (out / "runner.json").write_text(json.dumps(run))
    if got and old.exists():
        write_retry(entry, Path(reads) / entry["id"], got, json.loads(old.read_text()), src, python)
    return run


def job(a):
    entry, out, src, timeout, python, only, reads = a
    run = None if only else run_one(entry, out, src, timeout, python, reads)
    return score(entry, out, run)


def wilson(k, n):
    """95 % Wilson score interval of a proportion"""
    if not n:
        return [0.0, 1.0]
    z, p = 1.96, k / n
    c, w = p + z * z / 2 / n, z * math.sqrt(p * (1 - p) / n + z * z / 4 / n / n)
    return [round((c - w) / (1 + z * z / n), 3), round((c + w) / (1 + z * z / n), 3)]


def summary(rs):
    n = {o: sum(r["outcome"] == o for r in rs) for o in OUTCOMES}
    part, no = [r for r in rs if r["expect"] == "part"], [r for r in rs if r["expect"] != "part"]
    claimed = [r for r in rs if r.get("status") == "verified"]
    wrong = n["wrong_part"] + n["false_accept"]
    rate = lambda k, d: {"count": k, "of": d, "rate": round(k / d, 3) if d else None, "ci95": wilson(k, d)}
    return {"requests": len(rs), "outcomes": n, "right_overall": rate(n["correct_part"] + n["correct_refusal"], len(rs)), "parts_made_right": rate(n["correct_part"], len(part)),
            "refusals_right": rate(n["correct_refusal"], len(no)), "verified_but_wrong": rate(wrong, len(claimed)),
            "correct_parts_with_unchecked_facts": sum(r["outcome"] == "correct_part" and r.get("unchecked", 0) > 0 for r in rs), "marginal_strength": sum(bool(r.get("marginal")) for r in rs)}


def table(rs, s):
    for r in rs:
        bad = [f"{x['fact']['k']}: {x['measured']}" for x in r["facts"] if x["ok"] is False]
        note = " | ".join(bad) or r.get("detail") or (r.get("reason") if r["outcome"] != "correct_part" else f"{r['unchecked']} facts unchecked" if r.get("unchecked") else "") or ""
        print(f"{r['id']:<8}{r['expect']:<11}{'!! ' if r['outcome'] in (WORST, 'false_accept') else '   '}{r['outcome']:<16}{r.get('seconds', ''):>7}  {note[:150]}")
    print("\n" + "  ".join(f"{k} {v}" for k, v in s["outcomes"].items()))
    for k in ("right_overall", "parts_made_right", "refusals_right", "verified_but_wrong"):
        v = s[k]
        print(f"{k:<20}{v['count']:>4} of {v['of']:<4} 95% interval {v['ci95'][0]:.0%} to {v['ci95'][1]:.0%}")
    print(f"{s['correct_parts_with_unchecked_facts']} correct parts have facts that could not be checked; {s['marginal_strength']} are marginal in strength")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("requests")
    ap.add_argument("--out")
    ap.add_argument("--src", default=str(Path(__file__).resolve().parents[1]), help="source tree of the phlasma to test")
    ap.add_argument("--score-only", action="store_true")
    ap.add_argument("--reads", help="folder with the readers' answers, <id>/spec.json and <id>/facts.json")
    ap.add_argument("--prompts", help="only write the readers' prompts to this folder")
    ap.add_argument("--timeout", type=float, default=900)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--only", help="comma separated ids")
    ap.add_argument("--python", default=sys.executable)
    a = ap.parse_args(argv)
    es = json.loads(Path(a.requests).read_text())
    if a.only:
        es = [e for e in es if e["id"] in a.only.split(",")]
    if a.prompts:
        for e in es:
            d = Path(a.prompts) / e["id"]
            d.mkdir(parents=True, exist_ok=True)
            for kind in ("spec", "facts"):
                (d / f"prompt_{kind}.md").write_text(ask(a.src, a.python, f"prompt_{kind}", e["text"]))
        print(f"{len(es)} requests: prompts in {a.prompts}")
        return 0
    if not a.out:
        ap.error("--out is needed")
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ.setdefault(v, "1")
    with cf.ProcessPoolExecutor(a.jobs, mp_context=multiprocessing.get_context("spawn")) as ex:
        rs = list(ex.map(job, [(e, Path(a.out) / e["id"], a.src, a.timeout, a.python, a.score_only, a.reads) for e in es]))
    s = summary(rs)
    table(rs, s)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / "scores.json").write_text(json.dumps({"summary": s, "results": rs}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
