"""phlasma cad build_ready: can this assembly be built from these files? Starts from the PART list (never from the screw list) and reports PASS / FAIL per rule with coordinates.

job (manifest): {"solids": [{"name", "id", "kind": "made|printed|bought|fastener", "shape": "a.step|a.stl|a.npz", "file": "cut/a.dxf", "process": "laser|cnc|print", ...}],
 "joints", "exempt", "rotating", "cavities", "bom", "build_order", "moves", "not_applicable": {"11": "reason"}}. Full key list: load() and the rule functions.
Python: Assembly([Part(...)], ...) then run(asm). A rule that has no data says NOT_CHECKED, and the assembly is then not ready: only a written reason in
"not_applicable" waives a rule. Geometry only (mesh booleans, cylinder matching, ray grids); no strength, no judgement. Simulation only, nothing built."""
import csv
import json
import math
import os
import re
import time
from collections import Counter, defaultdict

import numpy as np

from ..core.jobs import BadJob

TITLES = {1: "every part is joined", 2: "bolt patterns have partner holes", 3: "one file per part, all instances alike", 4: "fasteners", 5: "rotating parts held both ways",
          6: "rings slide onto their seats", 7: "slip fits clear at worst case", 8: "sleeve shorter than its stack", 9: "springs, collars, nuts land on material", 10: "bought parts match vendor size",
          11: "fluid parts have an open path", 12: "sheet bridges and bend relief", 13: "written build order has an insertion path", 14: "moves are clear", 15: "BOM equals model",
          16: "overlaps and exemptions", 17: "carriages and nuts stay on their rail or screw", 18: "index lock play", 19: "bought lengths match the model", 20: "parts named in the build order or firmware exist",
          21: "drawing notes match the holes"}
# ISO metric coarse pitch (ISO 261), read from en.wikipedia.org/wiki/ISO_metric_screw_thread, 1 Jan 2027
COARSE = {2.0: 0.4, 2.5: 0.45, 3.0: 0.5, 4.0: 0.7, 5.0: 0.8, 6.0: 1.0, 8.0: 1.25, 10.0: 1.5, 12.0: 1.75}
# hex key across flats per screw: ISO 4762 values and M3/M4 of ISO 10642 from search extracts of fasten.it/norms/norm/din_en_iso_4762 and accu-components.com (1 Jan 2027).
# M5 and M6 countersunk (3, 4) come only from a secondary DIN 7991 table.
KEY_CAP = {2.5: 2, 3.0: 2.5, 4.0: 3, 5.0: 4, 6.0: 5, 8.0: 6}
KEY_CSK = {3.0: 2, 4.0: 2.5, 5.0: 3, 6.0: 4}
# across flats: (short arm, standard long arm), DIN ISO 2936:2016, fasten.it/en/norms/norm/din_iso_2936 (1 Jan 2027)
KEY_ARMS = {1.5: (15.5, 46.5), 2: (18, 52), 2.5: (20.5, 58.5), 3: (23, 66), 4: (29, 74), 5: (33, 85), 6: (38, 96)}
# +- on a diameter when the part states no tolerance. laser: sendcutsend.com/faq/what-is-your-cut-tolerance (+-0.005 in, search extract). The others are ASSUMED.
TOL_DIA = {"laser": 0.127, "cnc": 0.05, "print": 0.2}
TOL_BOUGHT = {"hole": (-0.01, 0.01), "shaft": (-0.02, 0.0)}                  # ASSUMED: sold shafts, pins and bearing rings are on or under nominal
JOINTS = ("press", "bond", "clip", "captive", "insert", "runs_on", "thread", "clamped", "gravity")
# thread: a fitting screwed into a tapped port. clamped: squeezed between two parts by a screw elsewhere. gravity: only rests on b (said so, with a reason; rule 5 does not count it as held)
FIXED = ("screw", "press", "bond", "clip", "insert", "thread", "clamped")


# ------------------------------------------------------------------ geometry
def _unit(d):
    d = np.asarray(d, float)
    return d / np.linalg.norm(d)


def _frame(d):
    """rows u, v, w with w along d"""
    d = _unit(d)
    u = _unit(np.cross(d, [1.0, 0, 0] if abs(d[0]) < 0.9 else [0, 1.0, 0]))
    return np.array([u, np.cross(d, u), d])


def manifold(V, F):
    import manifold3d as mf
    V, F = np.asarray(V, float), np.asarray(F)
    _, ix, inv = np.unique(np.round(V, 5), axis=0, return_index=True, return_inverse=True)
    T = inv.reshape(-1)[F]
    T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])]
    return mf.Manifold(mf.Mesh64(V[ix], T.astype(np.uint64)))


def tube(p, d, r0, r1, L, n=48):
    """tube from p along d, radii r0 (0 = solid) to r1, length L"""
    import manifold3d as mf
    c = mf.Manifold.cylinder(L, r1, r1, n)
    if r0 > 0:
        c -= mf.Manifold.cylinder(L + 2, r0, r0, n).translate((0, 0, -1))
    return c.transform(np.column_stack([*_frame(d), np.asarray(p, float)]))


def _merge_cyl(raw):
    """[(point, axis, r, hole, t0, t1, area)] -> full round cylinders only, pieces of one cylinder joined, as (p, d, r, hole, length) with p at one end"""
    groups = []
    for p, d, r, h, t0, t1, a in raw:
        if t1 - t0 < 1e-3:
            continue
        for g in groups:
            if g[3] == h and abs(g[2] - r) < 0.01 and abs(np.dot(g[1], d)) > 0.99999 and np.linalg.norm(np.cross(p - g[0], g[1])) < 0.02:
                s, o = np.sign(np.dot(g[1], d)), np.dot(p - g[0], g[1])
                g[4].append(tuple(sorted((o + s * t0, o + s * t1))) + (a,))
                break
        else:
            groups.append([p, d, r, h, [(t0, t1, a)]])
    out = []
    for p, d, r, h, iv in groups:
        runs = []
        for t0, t1, a in sorted(iv):
            if runs and t0 < runs[-1][1] + 0.02:
                runs[-1][1] = max(runs[-1][1], t1)
                runs[-1][2] += a
            else:
                runs.append([t0, t1, a])
        out += [(p + d * t0, d, r, h, t1 - t0) for t0, t1, a in runs if a > 0.6 * 2 * math.pi * r * (t1 - t0)]
    return out


def mesh_cylinders(V, F):
    """round holes and round outsides of a triangle mesh"""
    import trimesh
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    m = trimesh.Trimesh(np.asarray(V, float), np.asarray(F), process=True)
    if not len(m.faces):
        return []
    adj, ang = m.face_adjacency, m.face_adjacency_angles
    k = ang < math.radians(32)
    n = len(m.faces)
    lab = connected_components(coo_matrix((np.ones(k.sum()), (adj[k, 0], adj[k, 1])), shape=(n, n)), directed=False)[1]
    raw, order = [], np.argsort(lab, kind="stable")
    for idx in np.split(order, np.flatnonzero(np.diff(lab[order])) + 1):
        N = m.face_normals[idx]
        if len(idx) < 12 or len(np.unique(np.round(N, 3), axis=0)) < 6:
            continue
        d = np.linalg.svd(N, full_matrices=False)[2][2]
        if np.abs(N @ d).max() > 0.01:
            continue
        P = m.vertices[np.unique(m.faces[idx])]
        R = _frame(d)
        q = P @ R.T
        A = np.column_stack([2 * q[:, :2], np.ones(len(q))])
        c = np.linalg.lstsq(A, (q[:, :2] ** 2).sum(1), rcond=None)[0]
        r = math.sqrt(max(c[2] + c[0] ** 2 + c[1] ** 2, 0))
        if r < 0.3 or np.abs(np.hypot(*(q[:, :2] - c[:2]).T) - r).max() > max(0.02, 0.01 * r):
            continue
        o = R[0] * c[0] + R[1] * c[1]
        hole = float(np.mean(np.einsum("ij,ij->i", N, m.triangles_center[idx] - o))) < 0
        raw.append((o, R[2], r, hole, q[:, 2].min(), q[:, 2].max(), float(m.area_faces[idx].sum())))
    return _merge_cyl(raw)


def brep_cylinders(shape):
    """the same from a build123d shape, exact"""
    from .step_mates import _cylinders
    return _merge_cyl([(p, d, r, h, t[0], t[1], a) for p, d, r, h, t, a in _cylinders(shape, area=True)])


class Part:
    """one solid. kind: made | printed | bought | fastener. Optional keyword data, all used by rules:
    id, file, process (laser|cnc|print), material, unit (solids of one BOUGHT thing), group (moves together), t (sheet stock thickness), tol {"hole": [lo, hi], "shaft": [lo, hi]} on diameter,
    min_bridge, bends, patterns [{"holes", "out", "dia", "type": "tapped|through", "depth"}], role (spring, or work: a tool or workpiece the machine handles, only used in the overlap and move rules), vendor (sizes), fluid {"ports": [...]}, ring,
    drill [diameters drilled after cutting, not in the file], ream [[diameter in the cut file, finished diameter], ...]: holes the laser leaves small and a reamer or drill opens, one entry per hole,
    flexible (a hose, belt or cable: it bends round things, so rule 13 does not ask for a straight way in),
    fasteners: type (screw|csk|grub|rod|nut|washer|collar), m (nominal), pitch, L"""
    KEYS = "id file process material unit group t tol min_bridge bends patterns role vendor fluid ring type m pitch L ground drill ream flexible".split()

    def __init__(self, name, kind, V=None, F=None, shape=None, cyl=None, man=None, **kw):
        bad = set(kw) - set(self.KEYS)
        if bad or kind not in ("made", "printed", "bought", "fastener"):
            raise BadJob(f"part {name}: unknown keys {sorted(bad)} or kind {kind!r}")
        for k in self.KEYS:
            setattr(self, k, kw.get(k))
        self.name, self.kind, self.id = name, kind, self.id or name
        if shape is not None:
            v, f = shape.tessellate(0.03, 0.12)
            V, F = np.array([[q.X, q.Y, q.Z] for q in v]), np.array(f)
            cyl = brep_cylinders(shape) if cyl is None else cyl
        if man is not None:
            g = man.to_mesh64()
            V, F = np.array(g.vert_properties)[:, :3], np.array(g.tri_verts).astype(int)
        self.V, self.F = np.asarray(V, float), np.asarray(F, int)
        self.man = man if man is not None else manifold(self.V, self.F)
        self.bad = self.man.is_empty()
        self.cyl = mesh_cylinders(self.V, self.F) if cyl is None else [(np.asarray(p, float), _unit(d), float(r), bool(h), float(L)) for p, d, r, h, L in cyl]
        self.bb = np.array([self.V.min(0), self.V.max(0)])
        self.vol = self.man.volume()
        if self.unit and self.unit != self.id and kind in ("made", "printed"):
            raise BadJob(f"part {name}: 'unit' hides overlaps, so only bought solids may share one")
        self.unit = self.unit or self.id

    @property
    def c(self):
        return self.bb.mean(0)

    def span(self, p, d):
        t = (self.V - p) @ d
        return float(t.min()), float(t.max())


class Assembly:
    def __init__(self, parts, name="assembly", **kw):
        self.name, self.parts = name, list(parts)
        for k in ("joints", "exempt", "rotating", "cavities", "moves", "build_order", "bom", "files", "frames", "blind_ok", "slides", "locks", "named", "notes"):
            setattr(self, k, kw.pop(k, None))
        self.down = _unit(kw.pop("down", None) or (0, 0, -1))
        self.pair_area = kw.pop("pair_area", None)      # mm2: contacts larger than this need their own joint
        self.gap_limit = kw.pop("gap_limit", 1.0)
        self.na = {str(k): v for k, v in (kw.pop("not_applicable", None) or {}).items()}
        self.base = kw.pop("base", ".")
        if kw:
            raise BadJob(f"build_ready: unknown keys {sorted(kw)}")
        self.by = {p.id: p for p in self.parts}
        if len(self.by) != len(self.parts):
            raise BadJob("build_ready: duplicate ids " + str([k for k, n in Counter(p.id for p in self.parts).items() if n > 1][:5]))
        for j in self.joints or []:
            if j.get("type") not in JOINTS or not j.get("note"):
                raise BadJob(f"joint {j}: type must be one of {JOINTS} and it needs a note (product and step, or how it is held)")
        self.ix = {p.id: i for i, p in enumerate(self.parts)}
        self.lo, self.hi = np.array([p.bb[0] for p in self.parts]), np.array([p.bb[1] for p in self.parts])
        self._gap, self._vol, self._memo = {}, {}, {}
        self.body = [p for p in self.parts if p.kind != "fastener" and p.role != "work"]

    def near(self, lo, hi, pad=0.0, skip=()):
        k = np.all((self.lo < np.asarray(hi) + pad) & (self.hi > np.asarray(lo) - pad), 1)
        return [self.parts[i] for i in np.flatnonzero(k) if self.parts[i].id not in skip]

    def around(self, p, pad=0.2, work=False):
        return [q for q in self.near(*p.bb, pad, (p.id,)) if work or q.role != "work"]

    def gap(self, a, b, lim=0.5):
        k = (a.id, b.id) if a.id < b.id else (b.id, a.id)
        if k not in self._gap:
            self._gap[k] = a.man.min_gap(b.man, 0.5)
        return self._gap[k]

    def vol(self, a, b):
        k = (a.id, b.id) if a.id < b.id else (b.id, a.id)
        if k not in self._vol:
            self._vol[k] = (a.man ^ b.man).volume()
        return self._vol[k]

    def probe(self, tool, skip=(), among=None, tol=0.3):
        """[(part, overlap volume)] of a tool solid"""
        b = np.array(tool.bounding_box()).reshape(2, 3)
        out = []
        for p in self.near(*b, 0.0, skip):
            if (among is None or p.id in among) and p.role != "work":
                v = (tool ^ p.man).volume()
                if v > tol:
                    out.append((p, v))
        return out

    def memo(self, key, fn):
        if key not in self._memo:
            self._memo[key] = fn()
        return self._memo[key]

    def declared(self, a, b, types=JOINTS):
        for j in self.joints or []:
            if j["type"] in types and {j["a"], j.get("b")} == {a.id, b.id}:
                return j


def coax(p, d, cyls, hole=None, tol=0.05):
    """cylinders on the line (p, d): [(r, hole, t0, t1)] with t measured from p along d"""
    out = []
    for q, e, r, h, L in cyls:
        if (hole is None or h == hole) and abs(np.dot(d, e)) > 0.9998 and np.linalg.norm(np.cross(q - p, d)) < tol:
            t = float(np.dot(q - p, d))
            out.append((r, h, *sorted((t, t + L * np.sign(np.dot(d, e))))))
    return out


def _f(part, msg, at=None, other=None, **kw):
    r = {"part": part if isinstance(part, str) else part.id, "msg": msg, **kw}
    if other is not None:
        r["with"] = other if isinstance(other, str) else other.id
    at = part.c if at is None and not isinstance(part, str) else at
    if at is not None:
        r["at"] = [round(float(x), 2) for x in at]
    return r


def _res(findings, checked, listed=None, **kw):
    return {"status": "FAIL" if findings else "PASS", "checked": checked, "findings": findings, "listed": listed or [], **kw}


def _none(why):
    return {"status": "NOT_CHECKED", "checked": 0, "findings": [], "listed": [], "why": why}


# ------------------------------------------------------------------ fasteners
def screw(p):
    """type, nominal m, pitch, seat point (under the head; csk: top of the head), direction into the joint, length, head radius and height"""
    ext, ho = [c for c in p.cyl if not c[3]], [c for c in p.cyl if c[3]]
    ty = p.type
    if ty is None:
        thru = [c for c in ho if c[4] > 0.9 * np.ptp(p.span(c[0], c[1]))]
        ty = ("collar" if ext and max(c[2] for c in ext) > 1.25 * thru[0][2] else "nut") if thru else "screw"
    if ty in ("nut", "washer", "collar"):
        c = min(ho, key=lambda c: c[2]) if ho else None
        if c is None:
            return {"type": ty, "axis": None}
        t0, t1 = p.span(c[0], c[1])
        R = np.linalg.norm(np.cross(p.V - c[0], c[1]), axis=1)
        return {"type": ty, "p": c[0] + c[1] * t0, "d": c[1], "h": t1 - t0, "r_in": c[2], "r_out": float(R.max()), "m": p.m}
    if not ext:
        return {"type": ty, "axis": None}
    sh = max(ext, key=lambda c: c[4])
    hd = [c for c in ext if c[2] > 1.15 * sh[2] and abs(np.dot(c[1], sh[1])) > 0.999]
    d, o = sh[1], sh[0]
    rad = np.linalg.norm(np.cross(p.V - o, d), axis=1)
    t = (p.V - o) @ d
    m = p.m or min((k for k in COARSE if k >= 2 * sh[2] - 0.05), default=2 * sh[2])
    out = {"type": ty, "m": float(m), "P": p.pitch or COARSE.get(float(m), 0.2 * m), "r": sh[2], "head_r": 0.0, "head_h": 0.0}
    wide = rad > 1.15 * sh[2]
    if ty == "rod" or not wide.any():
        return {**out, "type": ty if ty in ("grub", "rod") else "rod", "p": o + d * t.min(), "d": d, "L": float(np.ptp(t))}
    if t[wide].mean() > t.mean():
        d, t = -d, -t
    tw = t[wide]                                          # a hex head has no cylinder either, but it is as wide at its underside as on top; a countersunk one is not
    hexa = not hd and np.ptp(tw) > 0.3 * m and rad[wide][tw > tw.max() - 0.01].max() > 0.95 * rad.max()
    csk = ty == "csk" or not (hd or hexa)
    out.update(type=ty if ty == "grub" else "csk" if csk else "screw", head_r=float(rad.max()), head_h=float(np.ptp(t[wide])))
    seat = t.min() if csk else t[wide].max()
    return {**out, "p": o + d * seat, "d": d, "L": float(t.max() - seat)}


def minor_range(m, P):
    """tap hole diameters that leave a usable thread: from 0.1 mm under the basic minor diameter D1 = d - 1.0825 P (ISO 68-1, fits.thread) to a quarter pitch over it"""
    from .fits import thread
    D1 = thread(m, P)["D1"]
    return D1 - 0.1, D1 + 0.25 * P


def fastener_table(asm):
    """for every screw, grub and threaded rod: what it clamps, where it threads, which nut"""
    def make():
        sc = {p.id: screw(p) for p in asm.parts if p.kind == "fastener"}
        ins = defaultdict(list)
        for j in asm.joints or []:
            if j["type"] == "insert":
                ins[j["a"]].append(j)
        rows = []
        for p in asm.parts:
            s = sc.get(p.id)
            if s is None or s["type"] in ("nut", "washer", "collar"):
                continue
            row = {"part": p, "s": s, "clear": [], "thread": [], "nut": [], "wrong": [], "through": []}
            rows.append(row)
            if s.get("p") is None:
                continue
            o, d, L, m = s["p"], s["d"], s["L"], s["m"]
            lo, hi = minor_range(m, s["P"])
            for q in asm.around(p, 0.6):
                if q.kind == "fastener":
                    n = sc[q.id]
                    if n["type"] == "nut" and n.get("p") is not None and np.linalg.norm(np.cross(n["p"] - o, d)) < 0.3 and abs(np.dot(n["d"], d)) > 0.999:
                        a, b = sorted((np.dot(n["p"] - o, d), np.dot(n["p"] + n["d"] * n["h"] - o, d)))
                        if b > 0 and a < L:
                            row["nut"].append((q, a, b))
                    continue
                depth = None
                for pt in q.patterns or []:
                    if pt.get("type") == "tapped":
                        for h in pt["holes"]:
                            h = np.asarray(h, float)
                            if np.linalg.norm(np.cross(h - o, d)) < 0.3 and abs(np.dot(h - o, d)) < L + 1 and abs(np.dot(d, _unit(pt["out"]))) > 0.99:
                                t = float(np.dot(h - o, d))
                                drawn = [x[3] - x[2] for x in coax(h, d, q.cyl, True, 0.3)]       # no vendor depth: trust the drawn hole
                                depth = (t, pt.get("depth") or max(drawn, default=0.0), pt.get("dia"))
                if depth:
                    if abs(depth[2] - m) < 0.05:
                        row["thread"].append((q, depth[0], depth[0] + depth[1], True))
                    else:
                        row["wrong"].append((q, depth[2], depth[0]))
                    continue
                hs = [h for h in coax(o, d, q.cyl, True, 0.3) if h[3] > 0.05 and h[2] < L - 0.05]
                thr = [h for h in hs if lo <= 2 * h[0] <= hi or any(abs(2 * h[0] - j["hole_d"]) < 0.06 and abs(j["m"] - m) < 0.05 for j in ins[q.id])]
                if thr:
                    a, b = min(h[2] for h in thr), max(h[3] for h in thr)
                    end = o + d * (b + 0.05)
                    blind = (tube(end, d, 0, 0.6 * s["r"], 0.3, 12) ^ q.man).volume() > 0.01
                    row["thread"].append((q, a, b, blind))
                elif hs:
                    h = min(hs)
                    # a screw is never over its nominal size (ISO 965 6g), so the maker's own m mm hole in a bought part passes it; a hole we cut needs room for our tolerance
                    row["clear" if 2 * h[0] >= m + (-0.01 if q.kind == "bought" else 0.05) else "wrong"].append((q, 2 * h[0], h[2]))
                elif asm.vol(p, q) > 0.5:
                    row["through"].append((q, asm.vol(p, q), 0))
                elif asm.gap(p, q) < 0.35:
                    row["clear"].append((q, None, 0))
        return rows, sc
    return asm.memo("fast", make)


def joint_graph(asm):
    """[(id, id, type)] from screws (head side to thread side), real interference fits and declared joints that the geometry confirms"""
    def make():
        rows, _ = fastener_table(asm)
        E, bad = [], []
        for r in rows:
            s, p = r["s"], r["part"]
            hold = [q for q, *_ in r["thread"]] + [n[0] for n in r["nut"]]
            if not hold:
                continue
            touch = [q for q, *_ in r["clear"] if s["type"] != "grub" or asm.gap(p, q) < 0.1]
            E += [(p.id, q.id, "screw") for q in hold + touch]
        for p in asm.parts:
            if p.kind == "fastener" and p.type == "collar":              # a clamp or set-screw collar brings its own screw
                E += [(p.id, x["shaft"].id, "screw") for q in asm.around(p, 0.2) for x in fit_pairs(asm, p, q) if x["hole"] is p and x["gap"] < 0.25]
        for p in asm.body:
            for q in asm.around(p, 0.05):
                if q.id > p.id and q.kind != "fastener":
                    for h in fit_pairs(asm, p, q):
                        if -0.12 <= h["gap"] < -0.004 and h["len"] >= 2:
                            E.append((p.id, q.id, "press"))
                            break
        for j in asm.joints or []:
            a, b = asm.by.get(j["a"]), asm.by.get(j.get("b") or j["a"])
            if a is None or b is None:
                bad.append(_f(str(j["a"]), f"declared {j['type']} joint names a part that is not in the model ({j.get('b')})", None))
                continue
            if j["type"] == "insert":
                if not any(h and abs(2 * r - j["hole_d"]) < 0.06 for _, _, r, h, _ in a.cyl):
                    bad.append(_f(a, f"declared insert for M{j['m']:g}: no {j['hole_d']} mm hole in the part"))
                continue
            g = asm.gap(a, b)
            if j["type"] == "press":
                f = press_holds(asm, a, b) if not j.get("hole") else maker_hole(asm, a, b, j)
                if f is not True:
                    bad.append(_f(a, "declared press fit, but " + f, other=b))
                    continue
            elif g > {"bond": 0.3, "clip": 0.3, "runs_on": 0.5, "captive": 0.5, "thread": 0.3, "clamped": 0.15, "gravity": 0.15}[j["type"]] - 1e-9:
                bad.append(_f(a, f"declared {j['type']} joint, but the parts are {'over ' if g >= 0.5 else ''}{g:.2f} mm apart", other=b))
                continue
            if j["type"] == "captive":
                out = free_ways(asm, a)
                if out:
                    bad.append(_f(a, f"declared captive, but it moves 3 mm free along {out[0]}", other=b))
                    continue
            why = seat_holds(asm, a, b, j["type"])
            if why:
                bad.append(_f(a, f"declared {j['type']} joint, but {why}", other=b))
                continue
            E.append((a.id, b.id, j["type"]))
        return E, bad
    return asm.memo("graph", make)


def _blocks(asm, a, v, among=None, base={}):
    """parts that a small move v of a runs into (more than it overlaps already)"""
    m, out = a.man.translate(tuple(float(x) for x in v)), []
    for q in asm.around(a, float(np.linalg.norm(v)) + 0.05):
        if (among is None or q.id in among) and (m ^ q.man).volume() > asm.vol(a, q) + 0.05:
            out.append(q.id)
    return out


def seat_holds(asm, a, b, ty):
    """what the geometry says against a declared thread, clamped or gravity seat, or None. A 0.3 mm push has to run into something:
    gravity: down, into b. clamped: both ways along one axis, one way into b and the other into some other part. thread: a round outside of a in a round hole of b, 3 mm or more long"""
    if ty == "gravity":
        if b.id not in _blocks(asm, a, np.asarray(asm.down) * 0.3):
            return f"it does not rest on {b.id}: the way down is free"
    elif ty == "clamped":
        ax = list(np.eye(3)) + [c[1] for c in a.cyl[:6]] + [flat_axis(a)]
        for d in ax:
            n, p = _blocks(asm, a, d * 0.3), _blocks(asm, a, -d * 0.3)
            if (b.id in n and set(p) - {b.id}) or (b.id in p and set(n) - {b.id}):
                return None
        return "nothing stands against it on the other side, so nothing clamps it"
    elif ty == "thread":
        # thread depth of pipe and machine threads up to M24 is under 1.7 mm on the radius; a CAD usually draws the two sides at different radii
        if not any(h[3] and min(t1, h[4]) - max(t0, 0) >= 2.9 and abs(h[2] - r) < 1.7 for x, y in ((a, b), (b, a)) for h in x.cyl for r, _, t0, t1 in coax(h[0], h[1], y.cyl, False, 0.3)):
            return "no round outside stands 3 mm deep in a round hole"


def press_holds(asm, a, b):
    """True if some round pair still interferes with the largest hole and the smallest shaft, else the reason"""
    f = [(x["gap"] + _tol(x["hole"], "hole", x["d_hole"])[1] - _tol(x["shaft"], "shaft", x["d_shaft"])[0], x) for x in fit_pairs(asm, a, b)]
    if not f:
        return "no round hole and shaft within 0.5 mm of each other"
    w, x = min(f, key=lambda t: t[0])
    return True if w <= 1e-6 else f"{x['d_hole']:.2f} hole on {x['d_shaft']:.2f} shaft can be {w:.3f} mm loose at worst-case tolerance"


def maker_hole(asm, a, b, j):
    """a press-in part whose maker gives no size for its outside but says which hole holds it: "hole": [smallest, largest], "source". True if the drawn hole with its tolerance stays inside"""
    if not str(j.get("source", "")).strip():
        raise BadJob(f"press joint {j['a']}: a maker's hole needs a source")
    f = [x for x in fit_pairs(asm, a, b) if x["hole"] is b]
    if not f:
        return "no round hole and shaft within 0.5 mm of each other"
    x = min(f, key=lambda x: abs(x["gap"]))
    lo, hi = (x["d_hole"] + t for t in _tol(b, "hole", x["d_hole"]))
    return True if lo >= j["hole"][0] - 2e-3 and hi <= j["hole"][1] + 2e-3 else f"the hole is {lo:.3f} to {hi:.3f} mm, the maker asks for {j['hole'][0]:.3f} to {j['hole'][1]:.3f}"


def free_ways(asm, a, dist=3.0):
    ob = [q for q in asm.around(a, dist + 0.1)]
    base = {q.id: asm.vol(a, q) for q in ob}
    out = []
    for d in np.vstack([np.eye(3), -np.eye(3)]):
        m = a.man.translate(tuple(d * dist))
        if not any((m ^ q.man).volume() > base[q.id] + 0.5 for q in ob):
            out.append([int(x) for x in d])
    return out


def clusters(ids, edges):
    par = {i: i for i in ids}

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for a, b in edges:
        if a in par and b in par:
            par[find(a)] = find(b)
    out = defaultdict(list)
    for i in ids:
        out[find(i)].append(i)
    return list(out.values())


# ------------------------------------------------------------------ rules
def rule_1(asm):
    """every part has a joint, and the joints lead to the frame"""
    E, bad = joint_graph(asm)
    units = {p.id: p.unit for p in asm.parts}
    have = Counter()
    for a, b, _ in E:
        if units[a] != units[b]:
            have[units[a]] += 1
            have[units[b]] += 1
    out, listed = list(bad), []
    rep = {}
    for p in asm.body:
        rep.setdefault(p.unit, p)
    for p in asm.body:
        if p.vol > rep[p.unit].vol:
            rep[p.unit] = p
    lone, said = set(), {units[f["part"]] for f in bad if f["part"] in units}           # a declared joint the geometry denies is the cause: say it once
    for u, p in rep.items():
        if not have[u]:
            lone.add(u)
            if u in said:
                continue
            t = sorted({q.id for r in asm.body if r.unit == u for q in asm.around(r) if q.unit != u and asm.gap(r, q) <= 0.15})
            out.append(_f(p, "no joint: no screw with a thread or nut, press, bond, clip or captive seat. " + (f"Touches {', '.join(t[:5])}" if t else "Touches nothing within 0.15 mm"), other=t[0] if t else None))
    us = list(rep) + [p.id for p in asm.parts if p.kind == "fastener"]
    cl = clusters(us, [(units[a], units[b]) for a, b, _ in E])
    g = next((p.unit for p in asm.body if p.ground), max(rep, key=lambda u: rep[u].vol) if rep else None)
    for c in cl:
        mem = [u for u in c if u in rep]
        if g not in c and mem and not (len(mem) == 1 and mem[0] in lone):
            big = max(mem, key=lambda u: rep[u].vol)
            out.append(_f(rep[big], f"{len(mem)} parts are joined to each other but not to the frame ({g}): {', '.join(mem[:6])}"))
    direct = {frozenset((units[a], units[b])) for a, b, _ in E}
    rows, _ = fastener_table(asm)
    for r in rows:
        us = {units[q.id] for q, *_ in r["clear"] + r["thread"]}
        direct |= {frozenset((a, b)) for a in us for b in us if a != b}
    for i, p in enumerate(asm.body):
        for q in asm.around(p):
            if q.kind == "fastener" or q.id <= p.id or p.unit == q.unit or frozenset((p.unit, q.unit)) in direct or asm.gap(p, q) > 0.05:
                continue
            A = contact_area(p, q)
            if A > 1:
                row = _f(p, f"touch over {A:.0f} mm2 with no joint of their own", (np.maximum(p.bb[0], q.bb[0]) + np.minimum(p.bb[1], q.bb[1])) / 2, q, area_mm2=round(A))
                (out if asm.pair_area and A > asm.pair_area else listed).append(row)
    return _res(out, len(rep), listed)


def contact_area(p, q, e=0.1):
    """overlap volume after a small shift, over the shift: the largest of six directions"""
    return max((p.man.translate(tuple(d * e)) ^ q.man).volume() for d in np.vstack([np.eye(3), -np.eye(3)])) / e


def rule_2(asm):
    """a bolt hole in a bought part (vendor pattern or modelled), or any screw-size hole that opens onto a neighbour, continues in that neighbour"""
    out, n = [], 0
    for b in asm.blind_ok or []:
        if not str(b.get("note", "")).strip():
            raise BadJob(f"blind_ok {b}: it needs a note that says what the hole is for")
    ok = {(b["part"], b["with"]) for b in asm.blind_ok or []}
    for p in asm.body:
        for pt in p.patterns or []:
            d, miss = _unit(pt["out"]), []
            for h in np.asarray(pt["holes"], float):
                n += 1
                good = False
                for q in asm.near(h - 2, h + 2, 1.0, (p.id,)):
                    if q.unit == p.unit or q.kind == "fastener":
                        continue
                    for r, _, t0, t1 in coax(h, d, q.cyl, True, 0.3):
                        if t0 < 1.0 and t1 > 0.5:
                            lo, hi = minor_range(pt["dia"], COARSE.get(float(pt["dia"]), 0.2 * pt["dia"]))
                            good |= 2 * r >= pt["dia"] + 0.1 or (pt.get("type") == "through" and lo <= 2 * r <= hi)
                if not good:
                    miss.append(h)
            if miss:
                t = asm.near(miss[0] - 1, miss[0] + 1, 0.5, (p.id,))
                t = [q for q in t if q.unit != p.unit and q.kind != "fastener"]
                out.append(_f(p, f"{pt.get('name', 'bolt pattern')}: {len(miss)} of {len(pt['holes'])} M{pt['dia']:g} holes have no partner hole", miss[0], t[0] if t else None, holes=[[round(float(x), 2) for x in h] for h in miss]))
        if p.patterns:
            continue
        miss = defaultdict(list)
        for c, d, r, hole, L in p.cyl:
            if not hole or not 1.0 <= r <= 4.5:
                continue
            # the hole's screw is in the model: rule 4 follows that screw to its thread, so a blind end is no fault
            if any((q.kind == "fastener" or q.unit == p.unit) and any(min(x[3], L) - max(x[2], 0) > 0.3 and x[0] <= r + 0.05 for x in coax(c, d, q.cyl, False, 0.3)) for q in asm.near(np.minimum(c, c + d * L), np.maximum(c, c + d * L), 0.5, (p.id,))):
                n += 2
                continue
            for e, s in ((c, -d), (c + d * L, d)):
                n += 1
                disc = tube(e + s * 0.02, s, 0, 0.7 * r, 0.3, 16)
                for q, v in asm.probe(disc, (p.id,), tol=0.8 * disc.volume()):
                    pat = any(np.linalg.norm(np.cross(np.asarray(x, float) - e, s)) < 0.5 and abs(np.dot(np.asarray(x, float) - e, s)) < 1 for t in q.patterns or [] for x in t["holes"])
                    pin = any(x[0] <= r + 0.3 for x in coax(e, s, q.cyl, False, 0.3))             # a shaft or pin stands in the hole: not a bolt hole
                    if q.kind != "fastener" and q.unit != p.unit and (p.id, q.id) not in ok and not pat and not pin:
                        miss[q.id, round(r, 2)].append(e)
        for (q, r), hs in miss.items():
            out.append(_f(p, f"{len(hs)} hole(s) of {2 * r:g} mm open onto solid {q}: no partner hole", hs[0], q, holes=[[round(float(x), 2) for x in h] for h in hs]))
    return _res(out, n)


def signature(V, F):
    import trimesh
    m = trimesh.Trimesh(V, F, process=True)
    w, R = np.linalg.eigh(m.moment_inertia)
    return float(m.volume), float(m.area), w, R, np.asarray(m.center_mass), m


def same_shape(a, b, vtol=0.002):
    """None if the two (V, F) are the same body in different places, else the reason. Mirror images count as different."""
    va, aa, wa, Ra, ca, ma = signature(*a)
    vb, ab, wb, Rb, cb, mb = signature(*b)
    if abs(va - vb) > vtol * max(va, vb):
        return f"volume {va:.0f} against {vb:.0f} mm3"
    if abs(aa - ab) > 3 * vtol * max(aa, ab) or np.abs(wa - wb).max() > 5 * vtol * max(wa.max(), 1e-9):
        return f"same volume, different shape (area {aa:.0f} against {ab:.0f} mm2)"
    if np.diff(wa).min() < 0.01 * wa.max():
        return None                                    # a round or square body: axes not unique, the signature has to do
    Ra, Rb = Ra * [1, 1, np.sign(np.linalg.det(Ra))], Rb * [1, 1, np.sign(np.linalg.det(Rb))]
    A = manifold((ma.vertices - ca) @ Ra, ma.faces)
    best = 1e9
    for k in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        B = manifold((mb.vertices - cb) @ Rb * np.array([k[0], k[1], k[0] * k[1]]), mb.faces)
        best = min(best, (A - B).volume() + (B - A).volume())
        if best < 0.01 * aa + 1:                           # 10 micrometres of skin: tessellation and inertia-axis noise
            return None
    return f"same volume, but no rotation brings them together ({best:.0f} mm3 differ): mirrored, or holes in other places"


def read_shape(path):
    """(V, F, cylinders or None) of a STEP, STL or npz file"""
    if not path.lower().endswith((".step", ".stp", ".stl", ".npz")):
        raise BadJob(f"{path}: not a solid (STEP, STL or npz)")          # a mesh reader takes a DXF and finds no hole in it
    if path.endswith(".npz"):
        z = np.load(path)
        return z["V"], z["F"], [(c[:3], c[3:6], c[6], c[7] > 0.5, c[8]) for c in z["cyl"]] if "cyl" in z else None
    if path.lower().endswith((".step", ".stp")):
        from build123d import import_step
        s = import_step(path)
        v, f = s.tessellate(0.03, 0.12)
        return np.array([[q.X, q.Y, q.Z] for q in v]), np.array(f), brep_cylinders(s)
    import trimesh
    m = trimesh.load(path, force="mesh")
    return np.asarray(m.vertices), np.asarray(m.faces), None


def _dxf_diff(p, path, drill, ream=None):
    """compare a flat part with its cut file: outline size and every round hole at mid thickness (the file's own, opened as the ream list says, plus the drill list)"""
    for a, b in ream or []:
        if not 0.05 <= b - a <= 1.0:
            raise BadJob(f"part {p.id}: ream {a:g} to {b:g}: a finished hole is 0.05 to 1 mm larger than the cut one")
    from shapely.geometry import Polygon
    from .buildable import dxf_outline
    poly = dxf_outline(path)
    if poly is None:
        return "no closed outline in the file"
    sec, up = section(p, True)
    if sec is None or sec.is_empty:
        return "no section at mid thickness"
    ax = flat_axis(p)

    def dia(h, at=None):
        """a counterbore is milled after cutting, so a stepped hole counts with its smallest step"""
        d = math.sqrt(4 * Polygon(h).area / math.pi)
        return d if at is None else min([2 * x[0] for x in coax(at, ax, p.cyl, True, 0.05)] + [d])
    used = sorted([dia(h) for h in poly.interiors if _round(h)] + [float(x) for x in drill or []])
    for a, b in ream or []:
        k = next((x for x in used if abs(x - a) < 0.03), None)
        if k is None:
            return f"the {a:g} hole that is to be opened to {b:g} is not in the file"
        used[used.index(k)] = float(b)
    used.sort()
    want = sorted((dia(h, up(Polygon(h).centroid)), i, up(Polygon(h).centroid)) for i, h in enumerate(x for g in getattr(sec, "geoms", [sec]) for x in g.interiors if _round(x)))
    n, miss = len(used), []
    for a in want:
        k = next((x for x in used if abs(x - a[0]) < 0.15), None)
        if k is None:
            miss.append(a)
        else:
            used.remove(k)
    if miss or used:
        return f"holes differ: model has {len(want)}, file {n}. In the model only: " + (", ".join(f"{a[0]:.2f} at ({a[2][0]:.1f}, {a[2][1]:.1f}, {a[2][2]:.1f})" for a in miss[:6]) or "none") + \
            ". In the file only: " + (", ".join(f"{x:.2f}" for x in used[:6]) or "none")

    def size(g):
        c = np.array(g.minimum_rotated_rectangle.exterior.coords)
        return sorted(np.linalg.norm(c[1:3] - c[:2], axis=1))
    e, g = size(sec), size(poly)
    if max(abs(e[0] - g[0]), abs(e[1] - g[1])) > 0.3:
        return f"outline {g[0]:.2f} x {g[1]:.2f} in the file, {e[0]:.2f} x {e[1]:.2f} in the model"
    step = sum(Polygon(h).area - math.pi / 4 * dia(h, up(Polygon(h).centroid)) ** 2 for g in getattr(sec, "geoms", [sec]) for h in g.interiors if _round(h))
    if abs(sec.area + step - poly.area) > 0.01 * poly.area + sum(math.pi / 4 * float(x) ** 2 for x in drill or []):
        return f"outline area {poly.area:.0f} mm2 in the file, {sec.area:.0f} in the model"


def _round(ring):
    from shapely.geometry import Polygon
    a = Polygon(ring)
    return 4 * math.pi * a.area / a.length ** 2 > 0.97


def flat_axis(p):
    """unit normal of a sheet part: the direction most of its surface faces"""
    a, b, c = (p.V[p.F[:, i]] for i in range(3))
    N = np.cross(b - a, c - a)
    A = np.linalg.norm(N, axis=1)
    N = N[A > 1e-9] / A[A > 1e-9, None]
    N *= np.where((N[:, 0] + 1e-3 * N[:, 1] + 1e-6 * N[:, 2] < 0), -1, 1)[:, None]
    u, inv = np.unique(np.round(N, 2), axis=0, return_inverse=True)
    k = inv.reshape(-1) == np.argmax(np.bincount(inv.reshape(-1), A[A > 1e-9]))
    return _unit(N[k].mean(0))


def rule_3(asm):
    """instances of one file are congruent, each made or printed solid has a file, the file matches, and no file is left over"""
    out, listed, by = [], [], defaultdict(list)
    mk = [p for p in asm.body if p.kind in ("made", "printed")]
    for p in mk:
        if p.file:
            by[p.file].append(p)
        else:
            out.append(_f(p, f"{p.kind} part has no file"))
    for f, ps in by.items():
        for q in ps[1:]:
            why = same_shape((ps[0].V, ps[0].F), (q.V, q.F))
            if why:
                out.append(_f(q, f"shares {f} with {ps[0].id} but is not the same part: {why}", other=ps[0]))
        path = os.path.join(asm.base, f)
        if not os.path.exists(path):
            out.append(_f(ps[0], f"file {f} does not exist"))
            continue
        if not f.lower().endswith((".dxf", ".step", ".stp", ".stl", ".npz")) or ps[0].bends:
            listed.append(_f(ps[0], f"{f} exists but was not compared ({'flat pattern of a bent part' if ps[0].bends else 'file type'})"))
            continue
        for p in ps if f.lower().endswith(".dxf") else ps[:1]:
            if f.lower().endswith(".dxf"):
                why = _dxf_diff(p, path, p.drill, p.ream)
            else:
                V, F, _ = read_shape(path)
                if len(ps) > 1:                          # all instances may be printed from one file with as many bodies
                    import trimesh
                    bodies = trimesh.Trimesh(V, F, process=True).split(only_watertight=False)
                    if len(bodies) == len(ps):
                        V, F = np.asarray(bodies[0].vertices), np.asarray(bodies[0].faces)
                why = same_shape((p.V, p.F), (V, F))
            if why:
                out.append(_f(p, f"file {f} is not this part: {why}"))
                break
    for f in asm.files or []:
        if isinstance(f, dict):                              # {"file", "reason"}: a jig or an alternate that is meant to be there without a part
            if not str(f.get("reason", "")).strip():
                raise BadJob(f"files entry {f} needs a reason")
            listed.append(_f(f["file"], f"no part in the model: {f['reason']}"))
        elif f not in by:
            out.append(_f(f, "file has no part in the model"))
    return _res(out, len(mk), listed)


def _key_modes(s):
    """tool solids for a hex key or bit in the head, as groups: a group works if its axle and at least 60 degrees of arm swing are clear"""
    af = (KEY_CSK if s["type"] == "csk" else KEY_CAP).get(s["m"])
    if s["type"] == "grub":
        af = min(KEY_ARMS, key=lambda a: abs(a - 0.5 * s["m"]))            # ASSUMED: half the thread size; check with the key in hand
    if af is None:
        af = min(KEY_ARMS, key=lambda a: abs(a - 0.8 * s["m"]))
    sh, lg = KEY_ARMS.get(af, KEY_ARMS[6])
    return af / math.sqrt(3), ((lg, sh, "long arm in"), (sh, lg, "short arm in"))


def tool_ok(asm, s, skip, among):
    """(works, blockers) for a real hex key or a 1/4 in bit driver (6.4 mm bit for 50 mm, 24 mm handle for 90 mm: ASSUMED size)"""
    top, out = s["p"] - s["d"] * (0 if s["type"] in ("csk", "grub", "rod") else s["head_h"]), -s["d"]
    blk = Counter()
    r, modes = _key_modes(s)
    bit = tube(top + out * 0.05, out, 0, 3.2, 50, 16) + tube(top + out * 50, out, 0, 12, 90, 24)
    slim = tube(top + out * 0.05, out, 0, r + 0.2, 75, 16) + tube(top + out * 75, out, 0, 9, 90, 24)        # a hex screwdriver: 75 mm blade, 18 mm handle (ASSUMED, common for 2 to 4 mm)
    for t in (bit, slim):
        h = asm.probe(t, skip, among)
        if not h:
            return True, []
        blk.update(p.id for p, _ in h)
    U = _frame(out)
    for ax, arm, _ in modes:
        h = asm.probe(tube(top + out * 0.05, out, 0, r, ax, 12), skip, among)
        blk.update(p.id for p, _ in h)
        if h:
            continue
        free = []
        for k in range(24):
            e = U[0] * math.cos(k * math.pi / 12) + U[1] * math.sin(k * math.pi / 12)
            h = asm.probe(tube(top + out * (ax - r), e, 0, r, arm, 12), skip, among)
            free.append(not h)
            blk.update(p.id for p, _ in h)
        run = best = 0
        for k in range(48):
            run = run + 1 if free[k % 24] else 0
            best = max(best, run)
        if best >= 5:                                  # five 15 degree stations = 60 degrees of swing, one flat of the hexagon
            return True, []
    return False, [k for k, _ in blk.most_common(4)]


def _open_gaps(asm, r):
    """stretches of a screw between its head and its thread or nut where nothing surrounds it"""
    s = r["s"]
    end = min([x[1] for x in r["thread"] + r["nut"]], default=0)
    top = s["head_h"] if s["type"] == "csk" else 0.0          # a countersunk head fills its own cone
    if end - top <= 0.2:
        return []
    R = max([h[0] for q, *_ in r["clear"] for h in coax(s["p"], s["d"], q.cyl, True, 0.3) if h[0] < 1.5 * s["m"] / 2] + [s["m"] / 2]) + 0.05
    N = max(4, int(math.ceil((end - top) / 0.5)))
    h, ids = (end - top) / N, {r["part"].id}
    whole = tube(s["p"] + s["d"] * top, s["d"], R, R + 1.5, end - top, 16)
    bits = [m for q in asm.near(*np.array(whole.bounding_box()).reshape(2, 3), 0.0, ids) if q.role != "work" for m in [whole ^ q.man] if not m.is_empty()]
    fill = []
    for i in range(N):
        t = tube(s["p"] + s["d"] * (top + i * h + 0.02), s["d"], R - 0.1, R + 1.6, h - 0.04, 16)
        fill.append(sum((t ^ m).volume() for m in bits) > 0.15 * math.pi * ((R + 1.5) ** 2 - R ** 2) * (h - 0.04))
    out, a = [], None
    for i, f in enumerate(fill + [True]):
        if not f and a is None:
            a = i
        elif f and a is not None:
            if (i - a) * h > 0.45:
                out.append((top + a * h, top + i * h))
            a = None
    return out


def nut_ok(asm, p, n, skip, among):
    """a nut is held by its pocket, or a socket (2.5 mm wall, ASSUMED) or a flat wrench reaches it"""
    c, d = n["p"], n["d"]
    R = _frame(d)
    rot = R.T @ np.array([[math.cos(0.45), -math.sin(0.45), 0], [math.sin(0.45), math.cos(0.45), 0], [0, 0, 1]]) @ R
    turned = p.man.transform(np.column_stack([rot, c - rot @ c]))
    if any(v > 0.3 for _, v in asm.probe(turned, skip, among)):
        return True
    for e, s in ((c, -d), (c + d * n["h"], d)):
        if not asm.probe(tube(e - s * n["h"], s, n["r_out"] + 0.02, n["r_out"] + 2.5, 25, 24), skip, among):
            return True
    import manifold3d as mf
    for k in range(12):
        box = mf.Manifold.cube((90, 2.2 * n["r_out"], 0.9 * n["h"])).translate((n["r_out"], -1.1 * n["r_out"], 0.05 * n["h"])).rotate((0, 0, 30 * k))
        if not asm.probe(box.transform(np.column_stack([*R, c])), skip, among):
            return True
    return False


def rule_4(asm):
    """screws, grubs, threaded rods and nuts"""
    rows, sc = fastener_table(asm)
    present = order_state(asm)["present"]
    out, listed, done = [], [], set()
    fs = [p for p in asm.parts if p.kind == "fastener"]
    for r in rows:
        p, s = r["part"], r["s"]
        if s.get("p") is None:
            out.append(_f(p, "fastener with no round shank: cannot be checked"))
            continue
        o, d, L, m = s["p"], s["d"], s["L"], s["m"]
        mates = {q.id for k in ("clear", "thread", "through", "nut") for q, *_ in r[k]}
        for q, dia, t in r["wrong"]:
            out.append(_f(p, f"hole of {dia:.2f} mm in {q.id} is neither a clearance nor a tap hole for M{m:g} (tap {minor_range(m, s['P'])[0] + 0.1:.2f}, clear {m + 0.05:.2f} or more)", o + d * max(t, 0), q))
        for q, v, _ in r["through"]:
            out.append(_f(p, f"runs through solid {q.id} ({v:.0f} mm3): no hole there", other=q))
        if s["type"] == "rod":
            for end, e in ((0.0, "start"), (L, "end")):
                near = [x for x in r["thread"] if min(x[2], L) - max(x[1], 0) >= m * 0.999 and min(abs(x[1] - end), abs(x[2] - end)) < 1.5 * m] + [x for x in r["nut"] if min(abs(x[1] - end), abs(x[2] - end)) < 1.5 * m]
                if not near:
                    q = min((c for c in r["clear"] if c[0].kind != "fastener"), key=lambda c: abs(c[2] - end), default=(None, None))
                    out.append(_f(p, f"rod {e} has no nut and no tapped hole" + (f": hole in {q[0].id} is {q[1]:.2f} mm, M{m:g} needs {minor_range(m, s['P'])[0] + 0.1:.2f}" if q[0] is not None and q[1] else ""), o + d * end, q[0]))
        elif not r["thread"] and not r["nut"]:
            out.append(_f(p, f"M{m:g} x {L:.1f} has no thread and no nut: it only passes " + (", ".join(sorted(q.id for q, *_ in r["clear"])[:4]) or "through air"), o + d * L))
        elif not r["nut"]:
            e = max(min(b, L) - max(a, 0) for _, a, b, _ in r["thread"])
            q, a, b, blind = max(r["thread"], key=lambda x: min(x[2], L) - max(x[1], 0))
            if e < 0.995 * m:
                out.append(_f(p, f"{e:.2f} mm of thread in {q.id}, under 1 d = {m:g}", o + d * max(a, 0), q))
            if blind and L > b - 0.1 and s["type"] != "grub":
                out.append(_f(p, f"bottoms out: reaches {L - a:.2f} mm into a {b - a:.2f} mm deep hole in {q.id}", o + d * b, q))
            if len({q.id for q, *_ in r["thread"]}) > 1 and s["type"] not in ("grub",):
                out.append(_f(p, "threads into two parts at once, so it cannot pull them together: " + ", ".join(q.id for q, *_ in r["thread"]), other=q))
        for g0, g1 in _open_gaps(asm, r) if s["type"] in ("screw", "csk") else []:
            # a washer or spacer beside the screw can carry the clamp: then the part on the head side cannot move along the screw
            up_ = [q for q, *_ in r["clear"] if q.kind != "fastener" and q.span(o, d)[0] < g0 + 0.05]
            via = [b for q in up_[-1:] for b in _blocks(asm, max(up_, key=lambda q: min(q.span(o, d)[1], g0 + 0.1)), d * 0.3) if b not in {x.id for x in up_}]
            if via and g1 - g0 < 2.0:
                listed.append(_f(p, f"gap of {g1 - g0:.2f} mm round the screw; the clamp goes through {', '.join(via[:3])}", o + d * g0))
                continue
            out.append(_f(p, f"pulls across an open gap of {g1 - g0:.2f} mm: the bolted faces do not touch", o + d * g0))
        for q, a, b in r["nut"]:
            if b > L + 0.05 and s["type"] != "rod":
                out.append(_f(p, f"ends {b - L:.2f} mm inside nut {q.id}", o + d * L, q))
        skip = {p.id} | {n[0].id for n in r["nut"]}
        if s["type"] == "screw":
            ring = tube(o, d, s["r"], s["head_r"], 0.3)
            v = sum(v for q, v in asm.probe(ring, skip, tol=0.01) if sc.get(q.id, {}).get("type") in (None, "washer"))
            if v < 0.35 * ring.volume():
                out.append(_f(p, f"head bears on {100 * v / ring.volume():.0f} % of its ring: nothing solid under it", o))
        elif s["type"] == "csk" and not any(asm.gap(p, q) < 0.15 for q, *_ in r["clear"]):
            out.append(_f(p, "countersunk head does not touch its seat", o))
        among = present.get(p.id)
        rr = max(s["head_r"], s["r"])
        way = lambda o, d: asm.probe(tube(o - d * (s["head_h"] + 0.05 if s["type"] == "screw" else 0.05), -d, 0, rr * 0.98, L + 1, 24), skip, among)
        h = way(o, d) if s["type"] != "rod" else []
        if s["type"] == "grub" and not s["head_r"] and (h or not tool_ok(asm, s, skip, among)[0]):        # no head: it may go in from the other side
            flip = {**s, "p": o + d * L, "d": -d}
            if not way(flip["p"], flip["d"]):
                h, s = [], flip
        if h:
            out.append(_f(p, f"no straight way in: {', '.join(q.id for q, _ in h[:4])} stand(s) in front of the head", o, h[0][0], stage="insertion"))
        elif s["type"] != "rod":
            ok, blk = tool_ok(asm, s, skip, among)
            if not ok:
                out.append(_f(p, f"no hex key or bit driver reaches the head: {', '.join(blk)}", o, blk[0] if blk else None, stage="tool"))
        for q, a, b in r["nut"]:
            if q.id not in done:
                done.add(q.id)
                if not nut_ok(asm, q, sc[q.id], {p.id, q.id}, present.get(q.id)):
                    out.append(_f(q, "nut is not held and no socket or wrench reaches it", other=p, stage="tool"))
                hit = [(x, v) for x in asm.around(q, 0) if x.id != p.id for v in [asm.vol(q, x)] if v > 0.5]
                if hit:
                    out.append(_f(q, f"no room for the nut: overlaps {hit[0][0].id} by {hit[0][1]:.1f} mm3", other=hit[0][0]))
        for q in asm.around(p, 0):
            if q.kind == "fastener" and q.id > p.id and q.id not in mates and q.id not in skip:
                v = asm.vol(p, q)
                if v > 0.05 and not (sc[q.id]["type"] in ("collar", "washer")):
                    out.append(_f(p, f"hits fastener {q.id} ({v:.1f} mm3)", other=q))
    return _res(out, len(fs), listed)


def rule_5(asm, dist=3.0):
    """push each rigid piece of a rotating group along its axis: something that is not itself free has to stop it, both ways"""
    if asm.rotating is None:
        return _none("no 'rotating' groups given")
    E, _ = joint_graph(asm)
    fix = [(a, b) for a, b, t in E if t in FIXED]
    out, n = [], 0
    for g in asm.rotating:
        ids = [i for i in g["ids"] if i in asm.by]
        if not ids:
            out.append(_f(g["name"], "rotating group has no part in the model"))
            continue
        first = {}
        same = [(i, first.setdefault(asm.by[i].unit, i)) for i in ids]
        d, C = _unit(g["axis"]), clusters(ids, fix + same)
        where = {i: k for k, c in enumerate(C) for i in c}
        push = {}

        def hits(k, s):
            """what a push of cluster k by dist runs into: True = something outside the group, else the clusters of the group it takes along"""
            if (k, s) not in push:
                got = set()
                for i in C[k]:
                    p, v = asm.by[i], d * s * dist
                    m = None
                    for q in asm.near(np.minimum(p.bb[0], p.bb[0] + v), np.maximum(p.bb[1], p.bb[1] + v), 0, (i,)):
                        kq = where.get(q.id)
                        if q.role == "work" or kq == k or kq in got:
                            continue
                        m = m or p.man.translate(tuple(v))
                        if (m ^ q.man).volume() > asm.vol(p, q) + 1:
                            if kq is None:
                                push[k, s] = True
                                return True
                            got.add(kq)
                push[k, s] = got
            return push[k, s]
        for k, c in enumerate(C):
            if all(asm.by[i].kind == "fastener" for i in c):
                continue
            n += 1
            for s in (1, -1):
                S, todo, held = {k}, [k], any((a in c) != (b in c) and (a in where) != (b in where) for a, b in fix)
                while todo and not held:
                    h = hits(todo.pop(), s)
                    held = h is True
                    if not held:
                        todo += h - S
                        S |= h
                if not held:
                    big = max(c, key=lambda i: asm.by[i].vol)
                    out.append(_f(asm.by[big], f"{g['name']}: {len(c)} part(s) fixed together slide {dist:g} mm along ({', '.join(f'{x:.2f}' for x in d * s)}) with no stop: {', '.join(c[:5])}"))
    return _res(out, n)


def is_ring(p):
    ho, ex = [c for c in p.cyl if c[3]], [c for c in p.cyl if not c[3]]
    if p.ring is False or len(ho) != 1 or not ex:
        return None
    h, e = ho[0], max(ex, key=lambda c: c[2])
    if np.linalg.norm(np.cross(h[0] - e[0], e[1])) > 0.05 or abs(np.dot(h[1], e[1])) < 0.999:
        return None
    if p.ring or abs(p.vol - math.pi * (e[2] ** 2 - h[2] ** 2) * h[4]) < 0.1 * p.vol:
        return h[0], h[1], h[2], e[2], h[4]


def rule_6(asm):
    """bearings, collars, shims, bushes: from the seat to one end of the shaft (and of the housing) the way is free"""
    out, n = [], 0
    for p in asm.parts:
        g = is_ring(p)
        if not g:
            continue
        o, d, ri, ro, L = g
        n += 1
        for q in asm.around(p, 0.3):
            if q.unit == p.unit or (q.kind == "fastener" and q.type not in ("collar",)) or is_ring(q) or asm.declared(p, q, ("clip",)):
                continue
            on = any(min(t1, L) - max(t0, 0) > 0.3 * L and ri - 0.6 < r <= ri + 0.06 for r, h, t0, t1 in coax(o, d, q.cyl, False, 0.3))
            inn = any(min(t1, L) - max(t0, 0) > 0.3 * L and ro - 0.06 <= r < ro + 0.6 for r, h, t0, t1 in coax(o, d, q.cyl, True, 0.3))
            if not (on or inn):
                continue
            a, b = q.span(o, d)
            r0, r1 = (ri + 0.06, ro) if on else (ri, ro - 0.06)
            blk = []
            for base, s, far in ((o + d * L, d, b - L), (o, -d, -a)):
                v = (tube(base, s, r0, r1, far + 1) ^ q.man).volume() if far > 0.01 else 0
                blk.append(v)
            if min(blk) > 1.5:
                out.append(_f(p, f"trapped {'on' if on else 'in'} {q.id}: {2 * ri:.2f} bore, {2 * ro:.1f} OD ring is blocked both ways ({blk[0]:.0f} and {blk[1]:.0f} mm3)", other=q))
    return _res(out, n)


def fit_pairs(asm, a, b):
    """round hole / round outside pairs on one axis: diametral gap (hole - shaft) within 0.5 mm"""
    def make():
        out = []
        for h, s in ((a, b), (b, a)):
            for p, d, r, hole, L in h.cyl:
                if not hole:
                    continue
                for r2, _, t0, t1 in coax(p, d, s.cyl, False, 0.15):
                    ov = min(t1, L) - max(t0, 0)
                    if ov > 0.5 and abs(2 * (r - r2)) <= 0.5:
                        out.append({"hole": h, "shaft": s, "d_hole": 2 * r, "d_shaft": 2 * r2, "gap": 2 * (r - r2), "len": ov, "at": p + d * max(t0, 0), "axis": d})
        return out
    return asm.memo(("fit", a.id, b.id), make)


def _tol(p, which, d=None):
    """tolerance on a diameter. tol {"hole 8": [0, 0.015]} is for the 8 mm holes only (within 0.06), "hole" for the rest"""
    for k, v in (p.tol or {}).items():
        w = k.split()
        if len(w) == 2 and w[0] == which and d is not None and abs(float(w[1]) - d) < 0.06:
            return v
    if p.tol and which in p.tol:
        return p.tol[which]
    if p.kind in ("bought", "fastener"):
        return TOL_BOUGHT[which]
    t = TOL_DIA[p.process or ("print" if p.kind == "printed" else "cnc")]
    return (-t, t)


def rule_7(asm):
    """a slip fit still has clearance with the smallest hole and the largest shaft"""
    out, n = [], 0
    for p in asm.parts:
        for q in asm.around(p, 0.05):
            if q.id <= p.id or p.unit == q.unit or asm.declared(p, q, ("thread", "clip")) or (asm.declared(p, q, ("bond",)) or {}).get("formed") or (asm.declared(p, q, ("press",)) and press_holds(asm, p, q) is True) or any(x.kind == "fastener" and x.type != "collar" for x in (p, q)):
                continue
            worst = None
            for f in fit_pairs(asm, p, q):
                n += 1
                w = f["gap"] + _tol(f["hole"], "hole", f["d_hole"])[0] - _tol(f["shaft"], "shaft", f["d_shaft"])[1]
                if p.kind in ("bought", "fastener") and q.kind in ("bought", "fastener") and f["gap"] > -1e-3:
                    continue                           # both bought for each other: nominal sizes have to agree, the makers keep the tolerance
                if (asm.declared(p, q, ("press",)) or {}).get("hole") and maker_hole(asm, *((p, q) if f["shaft"] is p else (q, p)), asm.declared(p, q, ("press",))) is True:
                    continue
                if w < -1e-6 and (worst is None or w < worst[0]):
                    worst = (w, f)
            if worst:
                w, f = worst
                out.append(_f(f["hole"], f"{f['d_hole']:.2f} hole on {f['d_shaft']:.2f} {f['shaft'].id}: {f['gap']:+.2f} nominal, {w:+.3f} mm at worst-case tolerance: neither a sure slip fit nor a sure press fit", f["at"], f["shaft"]))
    return _res(out, n)


def rule_8(asm):
    """a tube inside a clamped stack must end below the stack, or the clamp closes on the tube and the stack stays loose"""
    out, n = [], 0
    for p in asm.body:
        ex = [c for c in p.cyl if not c[3]]
        if not ex or not any(c[3] for c in p.cyl):
            continue
        o, d, R, _, _ = max(ex, key=lambda c: c[2])
        L0, L1 = p.span(o, d)
        if sum(h[3] - h[2] for h in coax(o, d, p.cyl, True, 0.3)) < 0.9 * (L1 - L0):         # a rod with tapped ends is no sleeve
            continue
        mem, ends = [], [None, None]
        ring = [q for q in asm.around(p, 0.3) if q.kind != "fastener"]
        for q in ring:                                       # round the sleeve, most of it beside the sleeve
            a, b = q.span(o, d)
            if min(b, L1) - max(a, L0) > 0.5 * (b - a) and any(R - 0.05 <= h[0] < R + 1.0 for h in coax(o, d, q.cyl, True, 0.3)):
                mem.append(q)
        if mem:
            m0, m1 = min(q.span(o, d)[0] for q in mem), max(q.span(o, d)[1] for q in mem)
            ids = {p.id, *(q.id for q in mem)}
            for q in {x.id: x for m in [p, *mem] for x in asm.around(m, 0.3) if x.kind != "fastener" and x.id not in ids and x.span(o, d)[1] - x.span(o, d)[0] > 1}.values():
                a, b = q.span(o, d)
                if min(abs(a - m1), abs(a - L1)) < 0.3:          # the end plate lands on the stack or, in the fault, on the sleeve
                    ends[1] = q
                elif min(abs(b - m0), abs(b - L0)) < 0.3:
                    ends[0] = q
        if not mem or None in ends:
            continue
        n += 1
        s = sum(q.t or np.ptp(q.span(o, d)) for q in mem)
        if L1 - L0 > s - 1e-6:
            out.append(_f(p, f"{L1 - L0:.2f} mm long inside a stack of {len(mem)} parts = {s:.2f} mm: {ends[0].id} and {ends[1].id} close on the sleeve, the stack stays {L1 - L0 - s:.2f} mm loose", other=mem[0]))
    return _res(out, n)


def rule_9(asm):
    """a spring has material under both ends, a collar, nut or washer under at least one"""
    out, n = [], 0
    for p in asm.parts:
        both = p.role == "spring"
        if not (both or p.kind == "fastener"):
            continue
        s = screw(p) if p.kind == "fastener" else None
        if s and s["type"] not in ("nut", "washer", "collar"):
            continue
        if s is None:
            g = is_ring(p)
            s = {"p": g[0], "d": g[1], "r_in": g[2], "r_out": g[3], "h": g[4]} if g else {}
        if s.get("p") is None:
            out.append(_f(p, "no round bore found: seat cannot be checked"))
            continue
        n += 1
        cov = []
        for e, k in ((s["p"], -s["d"]), (s["p"] + s["d"] * s["h"], s["d"])):
            ring = tube(e + k * 0.1, k, s["r_in"], s["r_out"] * (0.9 if p.type == "nut" else 1), 0.5)
            hits = [(q, v) for q, v in asm.probe(ring, (p.id,), tol=0.01)]
            cov.append((sum(v for _, v in hits) / ring.volume(), e))
        bad = [c for c in cov if c[0] < 0.2]
        if (both and bad) or len(bad) == 2:
            c = bad[0]
            out.append(_f(p, f"{2 * s['r_in']:.1f} / {2 * s['r_out']:.1f} mm ring lands on {100 * c[0]:.0f} % material at this end: it falls through or hangs in air", c[1], (lambda t: t[0] if t else None)([q for q in asm.near(c[1] - s["r_out"], c[1] + s["r_out"], 0.5, (p.id,)) if q.kind != "fastener"])))
    return _res(out, n)


def rule_10(asm):
    """the modelled stand-in has the vendor's size, and each pocket for a bought part fits that size"""
    out, n = [], 0
    for p in asm.body:
        if p.vendor and p.vendor.get("size"):
            n += 1
            # "with": pattern on names of the same unit that belong to the size (a case and its ears). "turn": degrees about x that square a tilted part up
            m = p.man
            for q in asm.parts:
                if p.vendor.get("with") and q is not p and q.unit == p.unit and re.search(p.vendor["with"], q.name):
                    m += q.man
            if p.vendor.get("turn"):
                m = m.rotate((float(p.vendor["turn"]), 0, 0))
            e = np.sort(m.bounding_box()[3:] - np.array(m.bounding_box()[:3]))
            w = np.sort(np.asarray(p.vendor["size"], float))
            if np.abs(e - w).max() > p.vendor.get("tol", 0.5):
                out.append(_f(p, f"modelled {' x '.join(f'{x:.1f}' for x in e)}, vendor {' x '.join(f'{x:.1f}' for x in w)} mm ({p.vendor.get('source', 'no source given')})"))
    for c in asm.cavities or []:
        p = asm.by.get(c["part"])
        n += 1
        if p is None:
            out.append(_f(c["part"], f"pocket for {c['item']}: part not in the model"))
            continue
        ho = [h for h in p.cyl if h[3]]
        lo, hi = c["d"] - (0.05 if c.get("press") else 0), c["d"] + c.get("clear", 0.5)
        if not any(lo <= 2 * h[2] <= hi and h[4] >= 0.9 * c.get("L", 0) for h in ho):
            big = max(ho, key=lambda h: h[2], default=None)
            out.append(_f(p, f"{c['item']} is {c['d']:g} OD x {c.get('L', 0):g} ({c.get('source', 'no source given')}); largest bore here is " + (f"{2 * big[2]:.2f} x {big[4]:.1f}" if big else "none"), big[0] if big else None))
    if not n:
        return _none("no vendor sizes given")
    return _res(out, n)


def rule_11(asm):
    """the empty space of a fluid part connects its ports (or, with no ports given, opens at two places)"""
    ps = [p for p in asm.body if p.fluid is not None]
    if not ps:
        return _none("no part is marked as a fluid part")
    out = []
    for p in ps:
        hull = p.man.hull()
        void = [v for v in (hull - p.man).decompose() if v.volume() > 0.5]
        ports = [np.asarray(x, float) for x in p.fluid.get("ports", [])]
        if ports:
            tip = [tube(x - np.array([0, 0, 0.5]), [0, 0, 1], 0, 0.5, 1, 12) for x in ports]
            good = any(all((v ^ t).volume() > 0.02 for t in tip) for v in void)
        else:
            c = np.array(hull.bounding_box()).reshape(2, 3).mean(0)
            skin = hull - hull.translate(tuple(-c)).scale((0.985,) * 3).translate(tuple(c))
            good = any(len([x for x in (v ^ skin).decompose() if x.volume() > 0.01]) >= 2 for v in void)
        if not good:
            out.append(_f(p, "no open path " + ("between its ports" if ports else "from one opening to another") + (": the body is solid" if p.vol > 0.999 * hull.volume() else "")))
    return _res(out, len(ps))


def section(p, as_cut=False):
    """mid-thickness outline of a sheet part: (shapely polygon, function from 2D back to 3D). as_cut: holes drilled into its edges afterwards are filled first"""
    import trimesh
    from shapely.ops import unary_union
    d = flat_axis(p)
    V, F = p.V, p.F
    side = [c for c in p.cyl if c[3] and abs(np.dot(c[1], d)) < 0.02 and c[2] < 5] if as_cut else []
    if side:
        m = p.man
        for c in side:
            m += tube(c[0], c[1], 0, c[2] * 1.02, c[4], 48)
        g = m.to_mesh64()
        V, F = np.array(g.vert_properties)[:, :3], np.array(g.tri_verts).astype(int)
    s = trimesh.Trimesh(V, F, process=True).section(plane_origin=d * sum(p.span(np.zeros(3), d)) / 2, plane_normal=d)
    if s is None:
        return None, None
    pl, T = s.to_2D()
    return unary_union(list(pl.polygons_full)), lambda q: (T @ [q.x, q.y, 0, 1])[:3]


KERF = 0.5                                                                  # mm, buildable_rules.json kerf_mm


def rule_12(asm):
    """laser cut sheet: no crack narrower than the laser's own cut, narrowest metal between two cuts, and bends that do not run into each other"""
    from shapely.geometry import LineString
    from shapely.ops import nearest_points
    ps = [p for p in asm.body if p.process == "laser"]
    if not ps:
        return _none("no laser cut part")
    out, n = [], 0
    for p in ps:
        path = os.path.join(asm.base, p.file or "")
        if p.file and p.file.lower().endswith(".dxf") and os.path.exists(path):
            from .buildable import dxf_outline, narrow_cuts
            poly = dxf_outline(path)
            if poly is not None:
                n += 1
                for w, L, at in narrow_cuts(poly, KERF)[:1]:
                    out.append(_f(p, f"a crack {w:.2f} mm wide at most and {L:.1f} long at ({at[0]:.1f}, {at[1]:.1f}) in {p.file}: narrower than the laser's cut ({KERF} mm, ASSUMED)"))
        if p.min_bridge:
            n += 1
            path = os.path.join(asm.base, p.file or "")
            flat = bool(p.file) and p.file.lower().endswith(".dxf") and os.path.exists(path)
            if flat:                                         # what the laser cuts: holes drilled later do not count. Places are in the file's own x, y
                from .buildable import dxf_outline
                poly, up = dxf_outline(path), lambda q: (q.x, q.y, 0.0)
            else:
                poly, up = section(p, True)
            if poly is None or poly.is_empty:
                out.append(_f(p, "no outline to measure"))
                continue
            w, bad, at2 = p.min_bridge, [], []
            for g in getattr(poly, "geoms", [poly]):
                R = [g.exterior, *g.interiors]
                for i in range(len(R)):
                    for j in range(i + 1, len(R)):
                        if R[i].distance(R[j]) < w - 0.01:
                            a, b = nearest_points(R[i], R[j])
                            at2.append(LineString([a, b]).centroid if a.distance(b) else a)
                            bad.append((a.distance(b), up(at2[-1])))
                rest = g.difference(g.buffer(-w / 2 + 0.01, join_style=2).buffer(w / 2, join_style=2))
                for k in getattr(rest, "geoms", [rest]):
                    if k.area > w * w and not any(k.distance(q) < w for q in at2):
                        bad.append((2 * k.area / max(k.length, 1e-9) if k.length else 0, up(k.representative_point())))
            if bad:
                bad.sort(key=lambda x: x[0])
                out.append(_f(p, f"{len(bad)} bridge(s) under {w:g} mm, narrowest about {bad[0][0]:.2f}" + (f" at ({bad[0][1][0]:.1f}, {bad[0][1][1]:.1f}) in {p.file}" if flat else ""), None if flat else bad[0][1], bridges=[[round(float(x), 2) for x in (b, *q)] for b, q in bad]))
        if p.bends:
            n += 1
            # {"lines": [[[x, y], [x, y]], ...], "r": inside radius, "k": K factor, "outline": [[x, y], ...]} in the flat file's own coordinates, 90 degree bends
            from shapely.geometry import Polygon
            t = p.t or float(np.min(p.bb[1] - p.bb[0]))
            half = math.pi / 4 * (p.bends["r"] + p.bends["k"] * t)
            ln = [LineString(x) for x in p.bends["lines"]]
            blank = Polygon(p.bends["outline"])
            zone = [x.buffer(half, cap_style=2).intersection(blank) for x in ln]
            for i in range(len(ln)):
                for j in range(i + 1, len(ln)):
                    x = zone[i].intersection(zone[j])
                    if x.area > 0.05:
                        out.append(_f(p, f"bend zones {i} and {j} overlap ({half * 2:.2f} mm wide each): no relief at the corner, flat ({x.centroid.x:.1f}, {x.centroid.y:.1f})"))
    return _res(out, n) if n else _none("no laser part states a minimum bridge (min_bridge) or bends")


# ------------------------------------------------------------------ ray grid: straight moves, exact along each ray
def raster(V, F, R, h, box=None):
    """all crossings of a mesh with a grid of rays along R[2]: (iu, iv, depth, entering). Rays sit off round numbers so they miss edges and walls of drawn parts. box = (min, max) across the rays, to leave the rest out"""
    P = V @ R.T
    T = P[F]
    e1, e2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    nz = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    k = np.abs(nz) > 1e-9
    T, nz = T[k], nz[k]
    off = (0.3719 * h, 0.4337 * h)
    lo = np.ceil((T[:, :, :2].min(1) - off) / h).astype(int)
    hi = np.floor((T[:, :, :2].max(1) - off) / h).astype(int)
    if box is not None:
        lo, hi = np.maximum(lo, np.floor(box[0][:2] / h).astype(int) - 1), np.minimum(hi, np.ceil(box[1][:2] / h).astype(int) + 1)
    k = np.all(hi >= lo, 1)
    T, nz, lo, hi = T[k], nz[k], lo[k], hi[k]
    nu, nv = (hi - lo + 1).T
    cnt = nu * nv
    out = []
    edge = np.concatenate([[0], np.cumsum(cnt)])
    s = 0
    while s < len(T):
        e = max(s + 1, int(np.searchsorted(edge, edge[s] + 4_000_000, "right")) - 1)
        c = cnt[s:e]
        ti = np.repeat(np.arange(s, e), c)
        j = np.arange(c.sum()) - np.repeat(edge[s:e] - edge[s], c)
        iu, iv = lo[ti, 0] + j % np.maximum(nu[ti], 1), lo[ti, 1] + j // np.maximum(nu[ti], 1)
        x, y = iu * h + off[0], iv * h + off[1]
        A, B, C = T[ti, 0], T[ti, 1], T[ti, 2]
        w1 = ((x - A[:, 0]) * (C[:, 1] - A[:, 1]) - (y - A[:, 1]) * (C[:, 0] - A[:, 0])) / nz[ti]
        w2 = ((B[:, 0] - A[:, 0]) * (y - A[:, 1]) - (B[:, 1] - A[:, 1]) * (x - A[:, 0])) / nz[ti]
        g = (w1 >= 0) & (w2 >= 0) & (w1 + w2 <= 1)
        z = A[:, 2] + w1 * (B[:, 2] - A[:, 2]) + w2 * (C[:, 2] - A[:, 2])
        out.append(np.column_stack([iu[g], iv[g], z[g], nz[ti][g] < 0]))
        s = e
    return np.concatenate(out) if out else np.zeros((0, 4))


def _expand(asm, sel):
    """ids from a list of ids or 're:pattern' on ids"""
    out = []
    for x in [sel] if isinstance(sel, str) else sel:
        hit = [p.id for p in asm.parts if re.search(x[3:], p.id)] if x.startswith("re:") else ([x] if x in asm.by else [])
        out += [i for i in hit if i not in out]
    return out


TRAVEL = 200.0                                                # mm, or the part's own length + 20 mm if that is more


def order_state(asm, h=1.0, tol=0.3):
    """replay the build order. step: {"step", "add": [[ids moved as one], id, "re:..."], "space": "main"} or {"step", "join": "bench name", "space": "main"}.
    A part is free if one straight direction of the frames leads it out past everything already there, or far enough away (TRAVEL). present[id] = what was there when it went in."""
    def make():
        st = {"present": {}, "findings": [], "missing": [], "n": 0}
        if not asm.build_order:
            return st
        frames = [np.asarray(f, float) for f in (asm.frames or [np.eye(3)])]
        way = []
        for f in frames:
            way += [f[i] for i in range(3) if not any(abs(f[i] @ w) > 1 - 1e-9 for w in way)]
        axes = [_frame(w) for w in frames[0]]                  # depth maps along the first frame only; the others are asked near the part
        lo = asm.lo.min(0), asm.hi.max(0)
        cor = np.array([[lo[i][0], lo[j][1], lo[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)])
        grid = []
        for R in axes:
            q = np.floor(cor @ R.T / h).astype(int)
            o = q.min(0)[:2] - 2
            grid.append((o, int(np.ptp(q[:, 1])) + 6, (int(np.ptp(q[:, 0])) + 6) * (int(np.ptp(q[:, 1])) + 6)))
        maps = {}

        def depth(i, k):
            if (i, k) not in maps:
                p = asm.by[i]
                x = raster(p.V, p.F, axes[k], h)
                o, nv, _ = grid[k]
                f = ((x[:, 0] - o[0]) * nv + x[:, 1] - o[1]).astype(int)
                s = np.lexsort((x[:, 2], f))
                f, z = f[s], x[s, 2]
                a = np.flatnonzero(np.r_[True, f[1:] != f[:-1]]) if len(f) else np.zeros(0, int)
                maps[i, k] = (f[a], z[a], z[np.r_[a[1:], len(f)] - 1]) if len(f) else (a, z, z)
            return maps[i, k]
        space = {}

        def get(s):
            return space.setdefault(s, {"ids": [], "top": [np.full(g[2], -np.inf) for g in grid], "bot": [np.full(g[2], np.inf) for g in grid]})
        seen = set()
        snap = {j["a"] for j in asm.joints or [] if j["type"] == "clip"}
        for step in asm.build_order:
            sp = get(step.get("space", "main"))
            todo = []
            if step.get("join"):
                todo.append((space.pop(step["join"], {"ids": []})["ids"], step["join"]))
            for g in step.get("add", []):
                ids = [i for i in _expand(asm, g) if i not in seen]
                if not ids:
                    st["findings"].append(_f(f"step {step['step']}", f"no part in the model (left to place) matches {g}"))
                todo += [(ids, None)] if isinstance(g, list) else [([i], None) for i in ids]
            for ids, label in todo:
                if not ids:
                    continue
                st["n"] += 1
                for i in ids:
                    st["present"].setdefault(i, set(sp["ids"]) | set(ids))
                # screws: rule 4 looks at their way in. Hoses bend, and a split ring that is clipped on is opened to get over the shaft
                fast = all(asm.by[i].kind == "fastener" or asm.by[i].flexible or asm.by[i].role == "work" or (i in snap and is_ring(asm.by[i])) for i in ids)
                free = not sp["ids"]
                for k in range(len(axes)):
                    if free or fast:
                        break
                    up = dn = 0
                    for i in ids:
                        f, a, b = depth(i, k)
                        up += int((sp["top"][k][f] > a + tol).sum())
                        dn += int((sp["bot"][k][f] < b - tol).sum())
                    free = up < 3 or dn < 3
                if not free and not fast:
                    # something far off stands in the way: is there room for the travel that sets it free of its neighbours? If not at once, then after backing off a little (a plug out of its socket)
                    ps, here = [asm.by[i] for i in ids], set(sp["ids"])
                    bb = np.array([np.min([p.bb[0] for p in ps], 0), np.max([p.bb[1] for p in ps], 0)])
                    pts = np.concatenate([p.V for p in ps])

                    own = {p.unit for p in ps}             # pieces of one bought unit were made to go together

                    def stops(v, off=None):
                        q0 = np.zeros(3) if off is None else off
                        sta = [q for q in asm.near(np.minimum(bb[0], bb[0] + v) + q0, np.maximum(bb[1], bb[1] + v) + q0, 0, set(ids)) if q.id in here]
                        c = Counter()
                        for (_, q), (_, _, px) in _leg(asm, ps, sta, {}, v, off=off, fits=True).items():
                            c[asm.parts[q].id] += px if px >= 3 and asm.by[asm.parts[q].id].unit not in own else 0
                        return +c
                    dirs, first = [s * w for w in way for s in (1, -1)], []
                    far = lambda d: max(np.ptp(pts @ d) + 20, TRAVEL)
                    for d in dirs:
                        c = stops(d * 8.0)
                        first.append((1, sum(c.values()), d, c))
                        if not c:
                            c = stops(d * far(d))
                            first[-1] = (0, sum(c.values()), d, c)          # clear of its neighbours, then stopped further on: the more useful thing to say
                            if not c:
                                free = True
                                break
                    if not free:
                        out_ = [d for _, _, d, _ in first if not stops(d * 8.0)]
                        for d, e in ((d, e) for d in out_ for e in dirs if abs(e @ d) < 0.9):
                            for k in (8.0, 15.0, float(np.ptp(pts @ d)) + 5):
                                if not free and (k == 8.0 or not stops(d * k)) and not stops(e * far(e), d * k):
                                    free = True
                            if free:
                                break
                if not free and not fast:
                    _, _, d, blk = min(first, key=lambda x: x[:2])
                    p = asm.by[max(ids, key=lambda i: asm.by[i].vol)]
                    st["findings"].append(_f(p, f"step {step['step']}: {label or p.name} has no straight way in past what is already there; the best way out, along ({', '.join(f'{x:.2f}' for x in d)}), is stopped by {', '.join(i for i, _ in blk.most_common(4))}", step=step["step"]))
                for k in range(len(axes)):
                    for i in ids:
                        f, a, b = depth(i, k)
                        sp["bot"][k][f] = np.minimum(sp["bot"][k][f], a)
                        sp["top"][k][f] = np.maximum(sp["top"][k][f], b)
                sp["ids"] += ids
                seen |= set(ids)
        st["missing"] = [p for p in asm.parts if p.id not in seen and p.role != "work"]
        for s, v in space.items():
            if s != "main" and v["ids"]:
                st["findings"].append(_f(s, f"sub-assembly with {len(v['ids'])} parts is never joined to the machine"))
        return st
    return asm.memo("order", make)


def rule_13(asm):
    if not asm.build_order:
        return _none("no build_order given")
    st = order_state(asm)
    return _res(st["findings"] + [_f(p, "in the model but in no build step") for p in st["missing"]], st["n"])


def _leg(asm, mov, sta, T, v, h=1.0, off=None, fits=False):
    """first contact on a straight move v of the parts mov (each at its start pose T[group]): {(moving, standing): (travel, xyz)}.
    fits: a part drawn with the same diameter as its bore slides along that bore: facets that touch at the fit's own radius do not count, and neither does a declared thread that screws out that way"""
    L = float(np.linalg.norm(v))
    R = _frame(v)
    if off is not None:                                    # whole cells sideways, so the same rays serve every start
        o = R @ np.asarray(off, float)
        o[:2] = np.round(o[:2] / h) * h
        off = o @ R

    def at(p):
        M = T.get(p.group)
        return p.V if M is None else p.V @ np.asarray(M)[:3, :3].T + np.asarray(M)[:3, 3]
    mv = [(p, at(p) if off is None else at(p) + off) for p in mov]
    st = [(p, at(p)) for p in sta]
    lo = np.min([x.min(0) for _, x in mv], 0)
    hi = np.max([x.max(0) for _, x in mv], 0)
    lo, hi = np.minimum(lo, lo + v), np.maximum(hi, hi + v)
    st = [(p, x) for p, x in st if np.all(x.min(0) < hi) and np.all(x.max(0) > lo)]
    E = []
    W = [x @ R.T for _, x in mv]
    cell = np.floor(np.min([x.min(0) for x in W], 0)[:2] / h) - 1, np.ceil(np.max([x.max(0) for x in W], 0)[:2] / h) + 1
    for side, grp in ((0, mv), (1, st)):
        for p, x in grp:
            M = T.get(p.group)
            key = ("rays", p.id, tuple(np.round(R[2], 6)), h, None if M is None else np.round(np.asarray(M, float), 6).tobytes())
            r = asm.memo(key, lambda: raster(at(p), p.F, R, h))
            if side == 0 and off is not None:
                r = r + np.r_[np.round(o[:2] / h), o[2], 0]
            r = r[(r[:, 0] >= cell[0][0]) & (r[:, 0] <= cell[1][0]) & (r[:, 1] >= cell[0][1]) & (r[:, 1] <= cell[1][1])]
            E.append(np.column_stack([r, np.full(len(r), side), np.full(len(r), asm.ix[p.id])]))
    E = np.concatenate(E) if E else np.zeros((0, 6))
    found = {}
    E = E[np.lexsort((E[:, 2], E[:, 1], E[:, 0]))]
    # walk outwards from each exit of a moving part to the next entry of a standing part on the same ray
    ex, en = E[(E[:, 4] == 0) & (E[:, 3] == 0)], E[(E[:, 4] == 1) & (E[:, 3] == 1)]
    if not len(ex) or not len(en):
        return found
    key = lambda a: (a[:, 0] + 1e5) * 2e5 + a[:, 1] + 1e5
    span = np.ptp(E[:, 2]) + L + 10.0                    # the next ray starts out of reach of the move
    z0 = E[:, 2].min()
    ke, kx = np.unique(key(en)), None
    ci = {c: i for i, c in enumerate(ke)}
    kx = np.array([ci.get(c, -1) for c in key(ex)])
    ex, kx = ex[kx >= 0], kx[kx >= 0]
    a = np.searchsorted(ke, key(en)) * span + en[:, 2] - z0
    s = np.argsort(a)
    a, en = a[s], en[s]
    b = kx * span + ex[:, 2] - z0
    j = np.searchsorted(a, b - 0.05)
    for k in range(4):                                    # the next few standing surfaces: the first may be an allowed running pair
        jj = j + k
        ok = jj < len(a)
        g = np.full(len(b), np.inf)
        g[ok] = a[jj[ok]] - b[ok]
        for i in np.flatnonzero(g < L - 1e-6):
            m, q = int(ex[i, 5]), int(en[jj[i], 5])
            if fits:
                a_, b_ = asm.parts[m], asm.parts[q]
                near = asm.memo(("slide", a_.id, b_.id, tuple(np.round(R[2], 4))), lambda: [(f["at"], f["d_hole"] / 2, f["d_shaft"] / 2) for f in fit_pairs(asm, a_, b_) if abs(f["axis"] @ R[2]) > 0.9998 and f["gap"] > -0.12] + (
                    [(c[0], np.inf, 0.0) for c in a_.cyl if abs(c[1] @ R[2]) > 0.9998][:1] if asm.declared(a_, b_, ("thread",)) else []))
                if near:
                    c = np.array([(ex[i, 0] + 0.3719) * h, (ex[i, 1] + 0.4337) * h, 0.0]) @ R - (0 if off is None else off)
                    if any(rs - 0.12 <= np.linalg.norm(np.cross(c - at_, R[2])) <= rh + 0.12 for at_, rh, rs in near):
                        continue
            if (m, q) not in found or g[i] < found[m, q][0]:
                c = np.array([(ex[i, 0] + 0.3719) * h, (ex[i, 1] + 0.4337) * h, en[jj[i], 2]]) @ R
                found[m, q] = (max(0.0, float(g[i])), c, found.get((m, q), (0, 0, 0))[2] + 1)
            else:
                found[m, q] = (*found[m, q][:2], found[m, q][2] + 1)
    return found


def _mat(d):
    """pose of a group: {"t": [x, y, z]} and/or {"rot": {"axis", "point", "deg"}}, or a 3 x 4 matrix"""
    if not isinstance(d, dict):
        return np.asarray(d, float)
    M = np.eye(4)
    if d.get("rot"):
        from scipy.spatial.transform import Rotation
        r = d["rot"]
        Q = Rotation.from_rotvec(_unit(r["axis"]) * math.radians(r["deg"])).as_matrix()
        M[:3, :3], M[:3, 3] = Q, np.asarray(r["point"], float) - Q @ np.asarray(r["point"], float)
    M[:3, 3] += np.asarray(d.get("t", (0, 0, 0)), float)
    return M


def rule_14(asm):
    """moves: {"name", "start": {group: pose}, "ignore": [groups that bend, left out], "legs": [{"groups": [..], "by": [x, y, z]} or {"groups", "rot": {"axis", "point", "deg"}}]}. Legs run one after the other from the start pose."""
    if not asm.moves:
        return _none("no moves given (poses, travel between them, homing)")
    runs = {frozenset((j["a"], j["b"])) for j in asm.joints or [] if j["type"] == "runs_on" and j.get("b")}
    out, listed, n = [], [], 0
    groups = defaultdict(list)
    for p in asm.parts:
        groups[p.group].append(p)
    near = {}
    for mv in asm.moves:
        T = {g: _mat(x) for g, x in (mv.get("start") or {}).items()}
        for k, leg in enumerate(mv["legs"]):
            n += 1
            gs = set(leg["groups"])
            if gs - set(groups):
                raise BadJob(f"move {mv['name']}: no part is in group {sorted(gs - set(groups))}")
            mov = [p for g in gs for p in groups[g]]
            sta = [p for g in groups if g not in gs and g not in mv.get("ignore", ()) for p in groups[g]]
            hits = {}
            if leg.get("by") is not None:
                v = np.asarray(leg["by"], float)
                for (a, b), (g, c, px) in _leg(asm, mov, sta, T, v).items():
                    if px >= 2:
                        hits[a, b] = (f"after {g:.1f} of {np.linalg.norm(v):.1f} mm", c)
                step = [np.array([[1, 0, 0, v[0] * f], [0, 1, 0, v[1] * f], [0, 0, 1, v[2] * f], [0, 0, 0, 1]]) for f in (0, 0.5, 1)]
            else:
                r = leg["rot"]
                reach = max(np.linalg.norm(np.cross(np.concatenate([p.bb for p in mov]) - r["point"], _unit(r["axis"])), axis=1).max(), 1)
                N = max(2, int(math.ceil(abs(math.radians(r["deg"])) * reach / 4.0)))
                step = [_mat({"rot": {**r, "deg": r["deg"] * i / N}}) for i in range(N + 1)]
            full = lambda M: M if M.shape[0] == 4 else np.vstack([M, [0, 0, 0, 1]])
            place = lambda p, M: p.man.transform((M @ full(T[p.group]) if p.group in T else M)[:3])
            fixed = [(q, place(q, np.eye(4)) if q.group in T else q.man) for q in sta]
            fb = np.array([m.bounding_box() for _, m in fixed])
            for i, M in enumerate(step):
                for p in mov:
                    m = place(p, M)
                    b = np.array(m.bounding_box())
                    for c in np.flatnonzero(np.all((fb[:, :3] < b[3:] + asm.gap_limit) & (fb[:, 3:] > b[:3] - asm.gap_limit), 1)):
                        q, qm = fixed[c]
                        if frozenset((p.id, q.id)) in runs or (p.unit == q.unit):
                            continue
                        key = (asm.ix[p.id], asm.ix[q.id])
                        if leg.get("by") is None and key not in hits and (m ^ qm).volume() > 1.0:
                            hits[key] = (f"at {leg['rot']['deg'] * i / (len(step) - 1):.0f} deg", np.array((m ^ qm).bounding_box()).reshape(2, 3).mean(0))
                        g = m.min_gap(qm, asm.gap_limit)
                        if g < asm.gap_limit - 1e-6 and g < near.get(key, (9,))[0]:
                            near[key] = (g, mv["name"], b.reshape(2, 3).mean(0))
            for (a, b), (txt, c) in hits.items():
                p, q = asm.parts[a], asm.parts[b]
                if p.unit != q.unit and frozenset((p.id, q.id)) not in runs:
                    out.append(_f(p, f"{mv['name']}, leg {k + 1}: hits {q.id} {txt}", c, q))
            for g in gs:
                T[g] = (step[-1] @ full(T[g]) if g in T else step[-1])
    hit = {(f["part"], f.get("with")) for f in out}
    for (a, b), (g, nm, c) in sorted(near.items(), key=lambda x: x[1][0]):
        p, q = asm.parts[a], asm.parts[b]
        if (p.id, q.id) in hit:
            continue
        row = _f(p, f"{nm}: {g:.2f} mm from {q.id}", c, q, gap_mm=round(float(g), 3))
        if g < 0.005:
            row["msg"] += " while one moves and the other stands: they rub, and no runs_on joint is declared"
            out.append(row)
        else:
            listed.append(row)
    return _res(out, n, listed)


def rule_15(asm):
    """bom: [{"item", "qty", "match": regex on part names (or "ids"), "per": "unit"|"solid", "not_modelled": reason}]"""
    if asm.bom is None:
        return _none("no BOM given")
    out, seen, listed = [], set(), []
    for r in asm.bom:
        if r.get("not_modelled"):
            listed.append(_f(r["item"], f"qty {r['qty']}, not in the model: {r['not_modelled']}"))
            continue
        ps = [p for p in asm.parts if p.id in r.get("ids", ()) or (r.get("match") and re.search(r["match"], p.name))]
        seen |= {p.id for p in ps}
        # "kit": one row buys a set (belt with its pulleys), so it only has to be there
        n = len(ps) if r.get("per") == "solid" else (r["qty"] if ps else 0) if r.get("per") == "kit" else len({p.unit for p in ps})
        if n != r["qty"]:
            out.append(_f(r["item"], f"BOM {r['qty']}, model {n}", ps[0].c if ps else None))
    for u, ps in _groupby([p for p in asm.parts if p.kind in ("bought", "fastener") and p.role != "work"], lambda p: p.unit).items():
        if not any(p.id in seen for p in ps):
            out.append(_f(ps[0], f"{ps[0].kind} part with no BOM row"))
    return _res(out, len(asm.bom), listed)


def _groupby(xs, key):
    d = defaultdict(list)
    for x in xs:
        d[key(x)].append(x)
    return d


def rule_16(asm, lim=0.5):
    """every overlap over 0.5 mm3 is a thread this module recognised (with its expected volume) or an explicit pair {"a", "b", "volume", "tol", "reason"}"""
    out, ex = [], {}
    for e in asm.exempt or []:
        if not all(k in e for k in ("a", "b", "volume", "reason")) or not str(e["reason"]).strip():
            out.append(_f(str(e.get("a")), f"exemption without a pair, an expected volume and a reason: {e}"))
        elif e["a"] not in asm.by or e["b"] not in asm.by:
            out.append(_f(e["a"], f"exemption must name two parts by id, not a pattern or prefix: {e['a']} / {e['b']}"))
        else:
            ex[frozenset((e["a"], e["b"]))] = e
    thread = {}
    for r in fastener_table(asm)[0]:
        s = r["s"]
        for q, a, b, *_ in r["thread"] + r["nut"]:
            if s.get("p") is None:
                continue
            e = max(0.0, min(b, s["L"]) - max(a, 0.0))
            holes = [h[0] for h in coax(s["p"], s["d"], q.cyl, True, 0.3)]
            ri = min(holes, default=s["r"])
            thread[frozenset((r["part"].id, q.id))] = math.pi * max(s["r"] ** 2 - ri ** 2, 0) * e * 1.2 + 1.0
    for p in asm.parts:
        if p.bad:
            out.append(_f(p.id, "solid is not closed, so nothing about it can be checked", p.bb.mean(0)))
        for q in asm.around(p, 0, True):
            if q.id <= p.id or (p.unit == q.unit):
                continue
            v, k = asm.vol(p, q), frozenset((p.id, q.id))
            if k in ex:
                e = ex.pop(k)
                if abs(v - e["volume"]) > e.get("tol", max(0.1 * e["volume"], 0.5)):
                    out.append(_f(p, f"exempt overlap is {v:.1f} mm3, {e['volume']:g} was expected ({e['reason']})", other=q))
            elif v > max(lim, thread.get(k, 0)):
                c = np.array((p.man ^ q.man).bounding_box()).reshape(2, 3).mean(0)
                out.append(_f(p, f"overlap of {v:.1f} mm3", c, q, volume_mm3=round(v, 2)))
    for k, e in ex.items():
        out.append(_f(e["a"], f"exemption with {e['b']} is stale: the parts do not meet"))
    return _res(out, len(asm.parts))


def rule_17(asm):
    """slides: [{"name", "rail": id, "ids": [parts of one carriage or nut], "axis", "travel": [least, most] move from the modelled place, "margin": mm}]. At both ends of the travel the whole carriage is still on the rail (or the nut on the screw)"""
    if not asm.slides:
        return _none("no slides given (rail, carriage, travel)")
    out, listed = [], []
    for s in asm.slides:
        rail, ids = asm.by.get(s["rail"]), [asm.by[i] for i in s["ids"] if i in asm.by]
        if rail is None or not ids:
            out.append(_f(s["name"], f"rail {s['rail']} or its carriage is not in the model"))
            continue
        d, o = _unit(s["axis"]), np.zeros(3)
        r0, r1 = rail.span(o, d)
        a, b = min(p.span(o, d)[0] for p in ids), max(p.span(o, d)[1] for p in ids)
        room = (a + min(s["travel"]) - r0, r1 - b - max(s["travel"]))
        for k, (m, t) in enumerate(zip(room, (min(s["travel"]), max(s["travel"])))):
            at = ids[0].c + d * t
            if m < s.get("margin", 0) - 1e-6:
                out.append(_f(ids[0], f"{s['name']}: at travel {t:+.1f} it runs {-m:.1f} mm past the end of {rail.id}" if m < 0 else f"{s['name']}: at travel {t:+.1f} only {m:.1f} mm of {rail.id} is left, {s['margin']:g} is asked", at, rail, room_mm=round(m, 2)))
            else:
                listed.append(_f(ids[0], f"{s['name']}: {m:.1f} mm left at travel {t:+.1f}", at, rail))
    return _res(out, len(asm.slides), listed)


def rule_18(asm):
    """locks: [{"name", "turn": [ids], "against": [ids], "axis", "point", "limit": degrees in all, "why"}]. How far the turning parts can rock, both ways, before they touch what locks them"""
    if not asm.locks:
        return _none("no index locks given")
    out, listed = [], []
    for k in asm.locks:
        A, Bs = [asm.by[i] for i in k["turn"] if i in asm.by], [asm.by[i] for i in k["against"] if i in asm.by]
        if not A or not Bs:
            out.append(_f(k["name"], "lock parts are not in the model"))
            continue

        def hit(deg):
            M = _mat({"rot": {"axis": k["axis"], "point": k["point"], "deg": deg}})[:3]
            return sum((p.man.transform(M) ^ q.man).volume() for p in A for q in Bs) > 0.02
        if hit(0.0):
            out.append(_f(A[0], f"{k['name']}: the lock parts already run into each other as drawn", other=Bs[0]))
            continue
        free = []
        for s in (1, -1):
            lo, hi = 0.0, 10.0
            if not any(hit(s * x) for x in np.arange(0.25, 10.01, 0.25)):
                free.append(None)
                continue
            hi = next(x for x in np.arange(0.25, 10.01, 0.25) if hit(s * x))
            lo = hi - 0.25
            for _ in range(8):
                m = (lo + hi) / 2
                lo, hi = (lo, m) if hit(s * m) else (m, hi)
            free.append(hi)
        if None in free:
            out.append(_f(A[0], f"{k['name']}: turns 10 degrees without meeting the lock", other=Bs[0]))
            continue
        row = _f(A[0], f"{k['name']}: rocks {sum(free):.2f} degrees in all (+{free[0]:.2f} / -{free[1]:.2f}), limit {k['limit']:g} ({k.get('why', 'no reason given')})", other=Bs[0], play_deg=round(sum(free), 3))
        (out if sum(free) > k["limit"] else listed).append(row)
    return _res(out, len(asm.locks), listed)


def length(p):
    """what a shop calls its length: a screw from under the head, anything else its longest side"""
    if p.kind == "fastener":
        s = screw(p)
        if s.get("L"):
            return s["L"]
    g = is_ring(p)
    if g:
        return g[4]
    e = np.ptp(p.V, 0)
    for _, d, _, _, _ in p.cyl[:4]:
        e = np.append(e, np.ptp(p.span(p.c, d)))
    return float(e.max())


def rule_19(asm):
    """a BOM row with "length" (mm) against the longest side of the solids it stands for; "cut": true means stock that is cut, so it only has to be long enough. A screw called M4x25 is 25 long"""
    out, n = [], 0
    for r in asm.bom or []:
        if not r.get("length"):
            continue
        ps = [p for p in asm.parts if p.id in r.get("ids", ()) or (r.get("match") and re.search(r["match"], p.name))]
        big = {}
        for p in ps:
            if p.unit not in big or length(p) > length(big[p.unit]):
                big[p.unit] = p
        for p in big.values():
            n += 1
            L, w, t = length(p), float(r["length"]), r.get("tol", 0.6)
            if (L > w + t) if r.get("cut") else abs(L - w) > t:
                out.append(_f(p, f"is {L:.1f} mm long in the model, '{r['item']}' buys {w:g}" + (" mm stock: too short" if r.get("cut") else "")))
    for p in asm.parts:
        m = re.match(r"M[\d.]+x(\d+)\b", p.name) if p.kind == "fastener" else None
        if m:
            n += 1
            if abs(length(p) - int(m[1])) > 0.6:
                out.append(_f(p, f"is called {m[0]} but is {length(p):.1f} mm long in the model"))
    return _res(out, n) if n else _none("no BOM row gives a length")


def rule_20(asm):
    """named: [{"name", "source", "match": regex on part names, "per": least count (1), "absent": written reason}]: whatever the build order, the wiring table or the firmware names has to be in the model"""
    if not asm.named:
        return _none("no list of parts named in the build order or the firmware")
    out, listed = [], []
    for r in asm.named:
        n = len({p.unit for p in asm.parts if r.get("match") and re.search(r["match"], p.name)})
        if n >= r.get("per", 1):
            continue
        if str(r.get("absent", "")).strip():
            listed.append(_f(r["name"], f"not in the model, {r['source']}: {r['absent']}"))
        else:
            out.append(_f(r["name"], f"named in {r['source']}, " + (f"{n} of {r.get('per', 1)} in the model" if r.get("match") else "but nobody says which part of the model it is")))
    return _res(out, len(asm.named), listed)


def hole_notes(text):
    """[{"n", "dia", "tap", "depth", "pcd", "text"}] from drawing notes such as '4 x dia 3.3 through, TAP M4 through on 55 PCD', '2 x dia 5 H7 x 5.5 deep' or '3 x M3 tapped'. A note that gives no number of holes is left out"""
    out = []
    for whole in re.split(r"[;\n]", text.replace("\u2300", "dia ")):
        tapped = re.search(r"\btapped\b", whole)
        for line in re.split(r"(?<=\S) and (?=\d+ x )", whole):
            m = re.match(r"\s*(?:.*\bwith )?(\d+) x (?:dia )?(M)?(\d+(?:\.\d+)?)(?![\d.]*\s*(?:wide|deg))", line)
            if not m or re.search(r"\bslots?\b|\barcs?\b|\bc-?bor|\bcounterbor|\bflats?\b|\bDIN\b", line[: m.end() + 12]):
                continue
            t = re.search(r"\btap\b\s*M?(\d+(?:\.\d+)?)", line, re.I)
            tap = float(m[3]) if m[2] and tapped else float(t[1]) if t else None
            q = re.search(r"x (\d+(?:\.\d+)?) (?:deep|blind)", line)
            pcd = re.search(r"on (?:a )?(\d+(?:\.\d+)?) (?:mm )?(?:PCD|circle)", line)
            alt = [float(x) for x in re.findall(r"(?:dia|drill|ream|from|cut|a)\s+(\d+(?:\.\d+)?)", line)]
            out.append(dict(n=int(m[1]), dia=None if m[2] else float(m[3]), tap=tap, thread=float(m[3]) if m[2] else None, alt=alt, depth=float(q[1]) if q else None, pcd=float(pcd[1]) if pcd else None, text=line.strip()))
    return out


def rule_21(asm):
    """notes: [{"part": id, "text": drawing or order notes, "source", "file": STEP to measure instead of the model}]: number, diameter, depth and pitch circle of every counted hole"""
    if not asm.notes:
        return _none("no drawing notes given")
    out, n = [], 0
    for r in asm.notes:
        p = asm.by.get(r["part"])
        if p is None:
            out.append(_f(r["part"], f"{r['source']} describes a part that is not in the model"))
            continue
        cyls = p.cyl
        if r.get("file"):
            V, F, c = read_shape(os.path.join(asm.base, r["file"]))
            cyls = mesh_cylinders(V, F) if c is None else c
        ho, used = [c for c in cyls if c[3]], Counter()
        rows = hole_notes(r["text"])
        for h in rows:
            m = h["tap"] or h["thread"]
            lo, hi = (h["dia"] - 0.06, h["dia"] + 0.06) if h["dia"] else minor_range(m, COARSE.get(m, 0.2 * m)) if h["tap"] else (m + 0.05, 1.25 * m + 0.1)
            h["lo"], h["hi"] = lo, hi
            if h["dia"] and h["tap"]:
                a, b = minor_range(h["tap"], COARSE.get(h["tap"], 0.2 * h["tap"]))
                if not any(a <= x <= b for x in [h["dia"], *h["alt"]]):
                    out.append(_f(p, f"{r['source']}: '{h['text'][:90]}': M{h['tap']:g} needs a {a + 0.1:.2f} hole, {h['dia']:g} is called for"))
        for h in rows:
            n += 1
            same = [k for k in rows if k["lo"] < h["hi"] and h["lo"] < k["hi"]]                       # two notes can share a diameter
            hit = [c for c in ho if h["lo"] <= 2 * c[2] <= h["hi"]]
            deep = [c for c in hit if h["depth"] is None or abs(c[4] - h["depth"]) < 0.15]
            want = sum(k["n"] for k in same)
            if len(hit) != want and len(same) == 1 or len(hit) < want:
                out.append(_f(p, f"{r['source']}: '{h['text'][:90]}': the part has {len(hit)} hole(s) of {h['lo']:.2f} to {h['hi']:.2f} mm" + (f", the notes ask {want}" if len(same) > 1 else ""), hit[0][0] if hit else None))
                continue
            if len(deep) < h["n"]:
                out.append(_f(p, f"{r['source']}: '{h['text'][:90]}': depth is {', '.join(sorted({f'{c[4]:.2f}' for c in hit}))} in the part", hit[0][0]))
                continue
            if h["pcd"] and h["n"] > 1 and len(same) == 1:
                big = max(cyls, key=lambda c: c[2])
                d = hit[0][1]
                mid = big[0] if h["n"] == 2 or abs(np.dot(big[1], d)) > 0.999 else np.mean([c[0] for c in hit], 0)
                P = [2 * np.linalg.norm(np.cross(c[0] - mid, d)) for c in hit]
                P2 = [2 * np.linalg.norm(np.cross(c[0] - np.mean([x[0] for x in hit], 0), d)) for c in hit]
                if min(max(abs(x - h["pcd"]) for x in P), max(abs(x - h["pcd"]) for x in P2)) > 0.15:
                    out.append(_f(p, f"{r['source']}: '{h['text'][:90]}': the holes sit on {np.mean(P):.2f}, not {h['pcd']:g}", hit[0][0]))
    return _res(out, n) if n else _none("the notes give no counted hole")


def grouped(asm, fs):
    """findings that say the same about instances of one design (same name, same partner, same words) become one, with a count and every place: one drum fault is one finding, not twenty. Nothing is dropped"""
    nm = {p.id: p.name for p in asm.parts}

    def plain(t):
        return re.sub(r" #\d+( \[[^\]]*\])?", "", str(t))
    out = {}
    for f in fs:
        txt = f["msg"]
        k = (plain(nm.get(f["part"], f["part"])), plain(nm.get(f.get("with"), f.get("with"))), plain(txt), f.get("stage"), f.get("step"))
        if k in out:
            g = out[k]
            g["n"] = g.get("n", 1) + 1
            g.setdefault("more", []).append({"part": f["part"], **({"at": f["at"]} if f.get("at") else {})})
        else:
            out[k] = f
    return list(out.values())


RULES = {i: globals()[f"rule_{i}"] for i in TITLES}


# ------------------------------------------------------------------ run, load, verb
def run(asm, rules=None):
    """-> {"ready", "rules": {n: {"title", "status", "checked", "findings", "listed", "seconds"}}}"""
    rep = {"name": asm.name, "parts": len(asm.parts), "rules": {}}
    for i in rules or RULES:
        t = time.time()
        if str(i) in asm.na:
            if not str(asm.na[str(i)]).strip():
                raise BadJob(f"not_applicable {i} needs a reason")
            r = {"status": "NOT_APPLICABLE", "checked": 0, "findings": [], "listed": [], "why": asm.na[str(i)]}
        else:
            r = RULES[i](asm)
            r["findings"] = grouped(asm, r["findings"])
        rep["rules"][i] = {"title": TITLES[i], **r, "seconds": round(time.time() - t, 2)}
    rep["failed"] = [i for i, r in rep["rules"].items() if r["status"] == "FAIL"]
    rep["not_checked"] = [i for i, r in rep["rules"].items() if r["status"] == "NOT_CHECKED"]
    rep["ready"] = not rep["failed"] and not rep["not_checked"]
    rep["label"] = "geometry check only, nothing built"
    return rep


def text(rep, most=None):
    """plain text; findings that differ only in numbers are shown once with a count (the JSON report has every one)"""
    out = [f"{rep['name']}: {'READY' if rep['ready'] else 'NOT READY'}, {rep['parts']} solids ({rep['label']})"]
    for i, r in rep["rules"].items():
        out.append(f"{r['status']:<14} {i:>2} {r['title']}: {len(r['findings'])} finding(s), {r['checked']} checked" + (f" ({r['why']})" if r.get("why") else ""))
        same = _groupby(r["findings"], lambda f: re.sub(r"#?\d+(\.\d+)?|[+-]", "", f["part"] + f["msg"]))
        for fs in list(same.values())[:most]:
            f, k = fs[0], sum(f.get("n", 1) for f in fs)
            out.append("      " + (f"[x{k}] " if k > 1 else "") + f["part"] + (f" @ ({', '.join(f'{x:g}' for x in f['at'])})" if f.get("at") else "") + ": " + f["msg"])
        if most and len(same) > most:
            out.append(f"      ... {len(same) - most} more kinds in the report")
    return "\n".join(out)


def load(job, base="."):
    """manifest dict -> Assembly. Shapes are STEP / STL / npz (V, F, cyl) in assembly coordinates, or carry "at": a 3 x 4 matrix. "folder" adds every STEP/STL in it as a made part.
    "bom" may be a CSV path (columns item, qty, match, not_modelled)."""
    parts = []
    jobs = list(job.get("solids", []))
    if job.get("folder"):
        named = {s.get("shape") for s in jobs}
        for f in sorted(os.listdir(os.path.join(base, job["folder"]))):
            r = os.path.join(job["folder"], f)
            if f.lower().endswith((".step", ".stp", ".stl")) and r not in named:
                jobs.append({"name": os.path.splitext(f)[0], "kind": "printed" if f.lower().endswith(".stl") else "made", "shape": r, "file": r})
    for s in jobs:
        s = dict(s)
        try:
            V, F, cyl = read_shape(os.path.join(base, s.pop("shape")))
        except (KeyError, OSError, ValueError) as e:
            raise BadJob(f"solid {s.get('name')}: {e!r}")
        at = s.pop("at", None)
        if at is not None:
            M = np.asarray(at, float)
            V = V @ M[:3, :3].T + M[:3, 3]
            cyl = None if cyl is None else [(M[:3, :3] @ np.asarray(c[0]) + M[:3, 3], M[:3, :3] @ np.asarray(c[1]), *c[2:]) for c in cyl]
        parts.append(Part(s.pop("name"), s.pop("kind"), V, F, cyl=cyl, **s))
    if not parts:
        raise BadJob("build_ready: the manifest has no solids")
    kw = {k: v for k, v in job.items() if k not in ("solids", "folder", "rules") and not k.startswith("_")}
    if isinstance(kw.get("bom"), str):
        with open(os.path.join(base, kw["bom"])) as f:
            kw["bom"] = [{**{k: v for k, v in r.items() if v}, "qty": int(float(r["qty"]))} for r in csv.DictReader(f)]
    return Assembly(parts, base=base, **kw)


def save(asm, folder, **extra):
    """write an Assembly as manifest.json + one npz per solid, so the verb can run it again"""
    os.makedirs(folder, exist_ok=True)
    sol = []
    for i, p in enumerate(asm.parts):
        fn = f"{i:04d}.npz"
        np.savez_compressed(os.path.join(folder, fn), V=p.V, F=p.F, cyl=np.array([[*c[0], *c[1], c[2], c[3], c[4]] for c in p.cyl]).reshape(-1, 9))
        sol.append({"name": p.name, "kind": p.kind, "shape": fn, **{k: getattr(p, k) for k in Part.KEYS if getattr(p, k) is not None}})
    kw = {k: getattr(asm, k) for k in ("name", "joints", "exempt", "rotating", "cavities", "moves", "build_order", "bom", "files", "frames", "blind_ok", "slides", "locks", "named", "notes", "pair_area", "gap_limit") if getattr(asm, k) is not None}
    enc = lambda o: o.tolist() if hasattr(o, "tolist") else str(o)
    for s in sol:
        if s.get("file") and asm.base != ".":
            s["file"] = os.path.relpath(os.path.join(asm.base, s["file"]), folder)
    if kw.get("files"):
        kw["files"] = [os.path.relpath(os.path.join(asm.base, f), folder) for f in kw["files"]]
    path = os.path.join(folder, "manifest.json")
    with open(path, "w") as f:
        json.dump({**kw, "not_applicable": asm.na, "solids": sol, **extra}, f, indent=1, default=enc)
    return path


def build_ready(job, out, log, **opts):
    asm = load(job, job.get("_dir", "."))
    log("model_loaded", parts=len(asm.parts))
    rep = run(asm, [int(r) for r in job["rules"]] if job.get("rules") else None)
    path = os.path.join(out, "build_ready.json")
    with open(path, "w") as f:
        json.dump(rep, f, indent=1)
    with open(os.path.join(out, "build_ready.txt"), "w") as f:
        f.write(text(rep) + "\n")
    chk = {f"{i:02d} {r['title']}": {"pass": r["status"] in ("PASS", "NOT_APPLICABLE"), "status": r["status"], "findings": len(r["findings"])} for i, r in rep["rules"].items()}
    return {"outputs": {"report": path, "text": os.path.join(out, "build_ready.txt")}, "checks": chk, "metrics": {"solids": len(asm.parts), "failed_rules": rep["failed"], "not_checked": rep["not_checked"]}}
