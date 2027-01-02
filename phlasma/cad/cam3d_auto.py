"""cam3d without a planner at the keyboard: mesh -> directions, setups, tools and ops for verb cam3d, judged, repaired, and either a pass or a plain list of
what no cutter of the crib can make. Deterministic, no model of any kind is asked. Simulation only, nothing cut (cam3d_core.NOTE).

How. (1) The surface is sampled (area weighted, every smooth region gets its share, points along concave edges). Each sample is a point Q just off the surface, `lim`
away: stock has to be gone there. A cutter reaches Q from direction u when some tip position puts Q inside the cutter (or above it in its sweep) while
cutter, shank and holder stay out of the part: exact drop-cutter on the triangles, tip positions from the surface normal, then a ring, then a pattern search.
(2) Directions: the axes of the part's own frame, normals of big planes, axes of round walls at any angle; 20 more only when something is hidden from all those.
Greedy cover, then try to drop one; ties: fewer setups, then the larger face to rest on. (3) Per setup: the largest flat that clears most of the volume, smaller
ones for what it leaves, drills for round holes, a ball where the surface is freeform, a flat where it is planes and walls. (4) Plan, post, replay, judge; each
leftover is traced to a cause, the missing tool or setup is added, at most `rounds` times.

"Impossible" is a claim about the crib and the directions tried, per place, with the radius or reach that it would take; a place some cutter of the crib could
get at is never called impossible, it is a fail of this planner. Limits: held stock is a rule of thumb (resting area), no clamps; reach is tested against the
finished part, not the stock that is there at that moment (the judge does that); samples can miss a feature smaller than their spacing (the judge does not)."""
from __future__ import annotations

import dataclasses
import itertools
import math

import numpy as np

from . import cam3d_parts as Q, cam3d_setups as S3, cam_finish as F, cam_sim3d as J
from .cam3d_core import NOTE, Tool3, height_field

GAP = 0.31                                                          # mm that cam3d's planner keeps shank and holder off everything
HOLDER_D, HOLDER_L = 28.0, 40.0                                      # assumed: a slim ER collet nut / shrink holder
CRIB_NOTE = "crib is assumed, not a maker's catalogue: diameters, flute and neck lengths, shanks, holder, speeds and chip loads"


# ---------------------------------------------------------------- crib

INCH = ((1 / 32, 1 / 16, 3 / 32, 1 / 8, 3 / 16, 1 / 4, 5 / 16, 3 / 8, 1 / 2, 5 / 8), (1 / 32, 1 / 16, 1 / 8, 3 / 16, 1 / 4, 3 / 8, 1 / 2))          # flats and balls of a shop that works in inches


def default_crib(inch=False):
    """[tool dict]: flats and balls 0.5..16 mm, each with short flutes (2.5 d), long flutes (5 d under 3 mm, 6 d from there) and either extra long
    ones (8 d, from 3 mm) or a long neck (under 3 mm: flutes 1.5 d, neck 0.94 d up to 10 d); drills 1..13 mm by 0.1, point 118 deg, flutes 12 d. All lengths are assumed round numbers, not read from a catalogue.
    `inch`: the mills in fractions of an inch, and drills by the 64th beside the metric ones"""
    out = []
    for kind, sizes in zip(("flat", "ball"), ([25.4 * d for d in q] for q in INCH)) if inch else (("flat", (0.5, 0.8, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 16.0)), ("ball", (0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 10.0, 12.0))):
        for d in sizes:
            sh = 4.0 if d < 3 else max(d, 6.0)
            fz = 0.008 * d if d < 6 else 0.05
            for name, fl, neck, sd, q in (("", 2.5 * d, 2.5 * d, d, 1.0), (" long", (5 if d < 3 else 6) * d, (5 if d < 3 else 6) * d, d, 0.7), (" neck", 1.5 * d, 10 * d, 0.94 * d, 0.5) if d < 3 else
                                           (" extra long", 8 * d, 8 * d, d, 0.5)):
                z = round(neck + 0.5 * (sh - d), 2)                 # the cone from the cutter up to the shank counts as shank from half way
                stick = max(z + 3.0, 15.0)
                out.append({"name": f"{kind} {d:g}{name}", "d": d, "flutes": 2 if kind == "ball" or d < 3 else 3, "kind": kind, "vc_m_min": 200.0, "fz_mm": round(q * fz, 5),
                            "max_rpm": 24000.0, "flute_len": round(fl, 2), "shank_d": round(sd, 3), "holder": ([[z, stick, sh]] if sh > d else []) + [[stick, stick + HOLDER_L, HOLDER_D]]})
    for d in sorted([k / 10 for k in range(10, 131)] + ([25.4 * k / 64 for k in range(4, 33)] if inch else [])):
        out.append({"name": f"drill {d:g}", "d": d, "flutes": 2, "kind": "drill", "point_deg": 118.0, "vc_m_min": 60.0, "fn_mm": round(0.02 * d, 3), "max_rpm": 18000.0,
                    "flute_len": 12.0 * d, "holder": [[12.0 * d + 3, 12.0 * d + 3 + HOLDER_L, HOLDER_D]]})
    return out


def _tool(t, tid=0):
    return Tool3(**{**{k: v for k, v in t.items() if k not in ("name", "point_deg")}, "id": tid})


def _mills(crib):
    return [t for t in crib if t["kind"] != "drill"]


# ---------------------------------------------------------------- directions

def rot_to_z(u):
    """rotation (3x3) that turns direction u to +Z; for +-Z and +-X, +-Y the other axes stay on axes"""
    u = np.asarray(u, float) / np.linalg.norm(u)
    a = np.eye(3)[int(np.argmin(np.abs(u) + [0.0, 1e-6, 2e-6]))]
    x = np.cross(a, u)
    x /= np.linalg.norm(x)
    return np.array([x, np.cross(u, x), u])


def _cluster(D, w, deg=0.5):
    """unit directions (n, 3) merged within deg, weights summed, heaviest first"""
    out, left = [], np.ones(len(D), bool)
    for k in np.argsort(-w, kind="stable"):
        if left[k]:
            m = left & (D @ D[k] > math.cos(math.radians(deg)))
            v = (D[m] * w[m, None]).sum(0)
            out.append((v / np.linalg.norm(v), float(w[m].sum())))
            left[m] = False
    return sorted(out, key=lambda q: -q[1])


def round_axes(mesh, max_turn_deg=25.0, most=12):
    """axes of cylindrical walls, holes and bosses, at any angle -> [(direction, weight)]: two neighbouring facets of a cylinder meet in a line along its axis. Weight =
    length x turn; an axis needs half a turn over its own length"""
    a, e = mesh.face_adjacency_angles, mesh.face_adjacency_edges
    k = (a > math.radians(0.5)) & (a < math.radians(max_turn_deg))
    if not k.any():
        return []
    v = mesh.vertices[e[k, 1]] - mesh.vertices[e[k, 0]]
    n = np.linalg.norm(v, axis=1)
    ok = n > 1e-6
    v, w = v[ok] / n[ok, None], n[ok] * a[k][ok]
    v[np.array([next((c < 0 for c in q if abs(c) > 1e-4), False) for q in v], bool)] *= -1                        # an axis has no sign: one half space
    big = np.argsort(-w, kind="stable")[:20000]
    c = _cluster(v[big], w[big])
    return [q for q in c if q[1] > 0.05 * c[0][1] and q[1] > math.pi * 1.0][:most]


def planes(mesh, share=0.002, most=20):
    """[(normal, area)] of flat faces with at least `share` of the surface, parallel ones added up"""
    if not len(mesh.facets):
        c = _cluster(mesh.face_normals, mesh.area_faces)
    else:
        t, a = mesh.face_adjacency_angles, np.zeros(len(mesh.faces), bool)
        a[mesh.face_adjacency[(t > math.radians(0.5)) & (t < math.radians(25))]] = True      # a strip of a cylinder is no plane
        k = [i for i, f in enumerate(mesh.facets) if len(f) > 4 or not a[f].any()]
        if not k:
            return []
        c = _cluster(np.asarray(mesh.facets_normal)[k], np.asarray(mesh.facets_area)[k])
    return [q for q in c if q[1] >= share * mesh.area][:most]


def own_frame(mesh):
    """rotation (3x3) to the frame a machinist would square the blank to: Z along the heaviest plane normal or cylinder axis, X along the plane normal at right angles to it that gives the smallest blank"""
    c = [(n, a) for n, a in planes(mesh)] + [(n, 2 * a) for n, a in round_axes(mesh)]
    if not c or abs(max(c, key=lambda q: q[1])[0]).max() > 1 - 1e-7 and not [1 for n, _ in c if abs(n).max() < 1 - 1e-7]:
        return np.eye(3)
    D = np.array([n for n, _ in c])
    w = np.array([a for _, a in c])
    s = (np.abs(D @ D.T) > 1 - 1e-5) @ w
    z = D[int(np.argmax(s))]
    z = z * (-1 if z @ [1e-6, 1e-3, 1] < 0 else 1)                   # top stays top
    p = np.abs(D @ z) < 1e-4
    x = None
    if p.any():                                                      # of the planes at right angles to it the one that gives the smallest blank
        V = mesh.vertices
        area = [float(np.ptp(V @ d) * np.ptp(V @ np.cross(z, d))) if k else np.inf for d, k in zip(D, p)]
        x = D[min(np.flatnonzero(p), key=lambda i: (round(area[i] / min(area), 3), -round(float(s[i]), 3), i))]
    # already square to the axes: leave it
    if abs(z).max() > 1 - 1e-7 and (x is None or abs(x).max() > 1 - 1e-7):
        return np.eye(3)
    if x is None:
        x = rot_to_z(z)[0]
    x = (x - z * (x @ z)) * (-1 if x @ [1, 1e-3, 1e-6] < 0 else 1)
    x /= np.linalg.norm(x)
    return np.array([x, np.cross(z, x), z])


def euler_xyz(R):
    """[["x", a], ["y", b], ["z", c]] whose rotations, applied in that order, give R: the job's "rotate" """
    b = math.asin(max(-1.0, min(1.0, -R[2, 0])))
    if abs(R[2, 0]) < 1 - 1e-12:
        a, c = math.atan2(R[2, 1], R[2, 2]), math.atan2(R[1, 0], R[0, 0])
    else:
        a, c = math.atan2(-R[1, 2], R[1, 1]), 0.0
    return [[n, math.degrees(v)] for n, v in zip("xyz", (a, b, c)) if abs(v) > 1e-12]


def directions(mesh, extra=False):
    """candidate "up" directions (n, 3) in the mesh's frame, the six axes first. extra: the 20 edge and corner directions of a cube as well"""
    D = [np.array(v, float) for v in ((0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0))]
    more = [n for n, _ in planes(mesh, 0.004, 12)] + [s * n for n, _ in round_axes(mesh) for s in (1, -1)]
    if extra:
        more += [np.array(v, float) / math.sqrt(sum(map(abs, v))) for v in itertools.product((1, 0, -1), repeat=3) if sum(map(abs, v)) > 1]
    for n in more:
        if max(float(n @ d) for d in D) < math.cos(math.radians(0.5)):
            D.append(n)
    return np.array(D)


# ---------------------------------------------------------------- samples and reach

def samples(mesh, lim, n=1600, seed=0):
    """-> dict(q (m, 3) points lim off the surface, n normals, w areas, edge flags). Edge samples stand lim off both faces of a concave edge"""
    import trimesh
    g = np.random.default_rng(seed)
    A, N, T = mesh.area_faces, mesh.face_normals, mesh.triangles
    ok = mesh.face_adjacency[mesh.face_adjacency_angles < math.radians(20)]
    lab = trimesh.graph.connected_component_labels(ok, node_count=len(A))
    area = np.bincount(lab, A)
    cnt = np.ceil(np.maximum(n * area / area.sum(), min(20, 1.5 * n / len(area)) * (area > 1e-4))).astype(int)
    per = cnt[lab] * A / np.maximum(area[lab], 1e-12)
    face = []
    for r in np.flatnonzero(cnt):
        i = np.flatnonzero(lab == r)
        c = np.cumsum(per[i])
        face.append(i[np.minimum(np.searchsorted(c, (np.arange(cnt[r]) + 0.5) / cnt[r] * c[-1]), len(i) - 1)])
    face = np.concatenate(face)
    u = np.sqrt(g.random(len(face)))
    v = g.random(len(face))
    P = T[face, 0] * (1 - u)[:, None] + T[face, 1] * (u * (1 - v))[:, None] + T[face, 2] * (u * v)[:, None]
    nn, w = N[face], area[lab[face]] / cnt[lab[face]]
    k = np.flatnonzero(~mesh.face_adjacency_convex & (mesh.face_adjacency_angles > math.radians(20)) & (mesh.face_adjacency_angles < math.radians(175)))
    E, EN, EG = [], [], []
    a, b = (mesh.vertices[mesh.face_adjacency_edges[k, i]] for i in (0, 1))
    n1, n2 = (N[mesh.face_adjacency[k, i]] for i in (0, 1))
    off = (n1 + n2) / np.maximum(1 + (n1 * n2).sum(1), 0.05)[:, None]
    L = np.linalg.norm(b - a, axis=1)
    step = max(0.5, L.sum() / 500)
    acc = 0.0
    for i in np.argsort(-L, kind="stable"):
        if L[i] < 0.3:                                              # short pieces of a curved edge: one every `step`
            acc += L[i]
            if acc < step:
                continue
            acc, t = 0.0, [0.5]
        else:
            e = min(lim / L[i], 0.5)
            t = np.r_[e, np.linspace(0, 1, 2 + int(L[i] / step))[1:-1], 1 - e] if L[i] > 2 * lim else [0.5]
        for s in t:
            E.append(a[i] + s * (b[i] - a[i]) + lim * off[i])
            EN.append(off[i] / np.linalg.norm(off[i]))
            EG.append(i)
    q = P + lim * nn
    out = {"q": np.vstack([q, np.reshape(E, (-1, 3))]), "n": np.vstack([nn, np.reshape(EN, (-1, 3))]), "w": np.r_[w, np.zeros(len(E))],
           "edge": np.r_[np.zeros(len(q), bool), np.ones(len(E), bool)], "group": np.r_[np.full(len(q), -1), np.array(EG, int)],
           "region": np.r_[lab[face], np.full(len(E), -1)]}
    solid = S3.Solid(mesh, np.concatenate(mesh.bounds + [[-1], [1]]))  # nearer than lim to another face: stock may stay there
    ok = (solid.dist(out["q"], 2 * lim) > 0.98 * lim) & ~solid.inside(out["q"])
    return {**{k: v[ok] for k, v in out.items()}, "label": lab}


class View:
    """the part turned so that direction `up` is +Z, its triangles indexed for the drop-cutter; tests reach"""

    def __init__(self, mesh, up):
        self.up, self.R = np.asarray(up, float), S3.orient(up).R
        self.tri = mesh.triangles @ self.R.T
        self.mesh = F.Mesh(self.tri)
        self.top, self.bot = float(self.tri[..., 2].max()), float(self.tri[..., 2].min())
        self._s = {}

    def _surf(self, r, rc):
        k = (round(r, 5), round(rc, 5))
        if k not in self._s:
            self._s[k] = F.Surface(self.mesh, Tool3(0, 2 * r, 1, "flat" if rc == 0 else "ball" if rc >= r - 1e-9 else "bull", corner_r=rc), z_floor=self.bot - 1000)
        return self._s[k]

    def tip(self, c, tool, bodies=True, gap=0.0, most=None):
        """lowest tip height at centres c (n, 2) with cutter, shank and holder out of the part, shank and holder `gap` clear of it. most (n,): a centre that is not under
        it with the cutter alone, or with what was asked so far, is of no use to the caller: the rest, which can only lift it, is not worked out"""
        z = self._surf(tool.r, tool.corner_r).z(c, most)
        if bodies:
            for zl, r, _ in tool.body():
                if zl < self.top - self.bot and r > tool.r - 5e-3:    # a shank as wide as the cutter rubs beside a wall (the judge's rule), a thinner neck does not
                    k = slice(None) if most is None else np.flatnonzero(z < most)
                    if most is None or len(k):
                        z[k] = np.maximum(z[k], self._surf(r + max(gap, 0.01 * (r < tool.r + 0.01)), 0.0).z(c[k], None if most is None else most[k] + zl) - zl)
        return z

    def over(self, q, n, tool, bodies=True, hard=True, good=1e-3, gap=0.0):
        """height (m,) by which the lowest sweep of the tool over points q (m, 3), setup frame, stays above them: <= 0 = reached, over `good` = not (by how much is then only a guess).
        hard: ring and pattern search"""
        if not len(q):
            return np.zeros(0)
        r, rc = tool.r, tool.corner_r
        h = np.hypot(n[:, 0], n[:, 1])
        d = n[:, :2] / np.maximum(h, 1e-9)[:, None] * (h > 1e-6)[:, None]
        lim = 1e-3
        c = q[:, :2] + d * (max(r - rc, 0) - (lim if rc < r - 1e-9 else 0)) + rc * 0.999 * n[:, :2]

        def val(q, c, now=None):
            """now (m,): values that are to be beaten; where that fails the answer is only some number that fails too"""
            e = np.where((p := np.hypot(*(c - q[:, :2]).T)) <= r, tool.profile(np.minimum(p, r)), 1e6) - q[:, 2]
            return self.tip(c, tool, bodies, gap, None if now is None else now - e + 1e-9) + e
        best, at = val(q, c), c.copy()
        if not hard:
            return best
        th = np.arange(12) * math.pi / 6
        ring = np.array([[0.0, 0.0]] + [[f * r * math.cos(t), f * r * math.sin(t)] for f in (0.97, 0.5) for t in th])
        k = np.flatnonzero(best > good)
        for zl, b, _ in tool.body() if bodies else ():               # a body that is b wide stands over everything within b - r of the point wherever the cutter is: no search for what is hopeless
            w = b + max(gap, 0.01 * (b < r + 0.01)) - r - 1e-6
            if len(k) and w > 1e-3 and b > r - 5e-3 and zl < self.top - self.bot:
                k = k[self._surf(w, 0.0).z(q[k, :2]) - zl <= q[k, 2] + good + 1e-6]
        live = np.zeros(len(q), bool)
        live[k] = True
        if not len(k):
            return best
        cc = (q[k, None, :2] + ring[None]).reshape(-1, 2)
        V = val(np.repeat(q[k], len(ring), 0), cc, np.repeat(best[k], len(ring))).reshape(len(k), -1)
        j = V.argmin(1)
        b = V[np.arange(len(k)), j]
        m = b < best[k]
        best[k[m]], at[k[m]] = b[m], cc.reshape(len(k), -1, 2)[m, j[m]]
        s, star = 0.25 * r, np.array([[math.cos(t), math.sin(t)] for t in np.arange(8) * math.pi / 4])
        while s > 0.002 and len(k := np.flatnonzero(live & (best > good))):
            cc = (at[k, None] + s * star[None]).reshape(-1, 2)
            V = val(np.repeat(q[k], 8, 0), cc, np.repeat(best[k], 8)).reshape(len(k), -1)
            j = V.argmin(1)
            b = V[np.arange(len(k)), j]
            m = b < best[k] - 1e-6
            best[k[m]], at[k[m]] = b[m], cc.reshape(len(k), -1, 2)[m, j[m]]
            s *= 0.6
        return best

    def visible(self, q):
        """nothing of the part above q"""
        return self._surf(1e-3, 0.0).z(q[:, :2]) <= q[:, 2] + 1e-6

    def points(self, q, n):
        return q @ self.R.T, n @ self.R.T


# ---------------------------------------------------------------- cover

def free_samples(mesh, S, lim, margin, top, bottom):
    """samples on faces of the blank that carry no allowance: nothing to cut there"""
    (x0, y0, z0), (x1, y1, z1) = mesh.bounds
    q, n, e = S["q"], S["n"], 1e-4
    f = np.zeros(len(q), bool)
    for ax, sg, at, al in ((0, -1, x0, margin), (0, 1, x1, margin), (1, -1, y0, margin), (1, 1, y1, margin), (2, -1, z0, bottom), (2, 1, z1, top)):
        if al <= 1e-9:
            f |= ((q[:, ax] - at) * sg > lim - e)
    return f & ~S["edge"] | (((q < mesh.bounds[0] - [margin, margin, bottom]) | (q > mesh.bounds[1] + [margin, margin, top])).any(1))


def drill_cover(view, holes, drills, q, lim):
    """(m,) bool: points that a drill of the crib takes: holes of its own size, its point at the hole's bottom; and [(hole, drill)]"""
    ok, used = np.zeros(len(q), bool), []
    for h in holes:
        t = match_drill(h, drills, holes)
        if t is None:
            continue
        used.append((h, t))
        rho = np.hypot(q[:, 0] - h["x"], q[:, 1] - h["y"])
        low = -1e9 if h["through"] else h["z_axis"] + rho / math.tan(math.radians(0.5 * t["point_deg"]))
        ok |= (rho <= 0.5 * t["d"] + 0.5 * lim) & (q[:, 2] >= low)
    return ok, used


def match_drill(h, drills, holes=()):
    """the crib's drill for a hole: at most 0.02 wider and 0.08 narrower, long enough, and no narrower hole below it on the same axis"""
    if not h["open_above"] or any(o["d"] < h["d"] - 0.02 and math.dist((o["x"], o["y"]), (h["x"], h["y"])) < 0.05 and o["z_top"] <= h["z_top"] + 1e-3 for o in holes):
        return None
    c = [t for t in drills if -0.08 <= t["d"] - h["d"] <= 0.02 and t["flute_len"] >= h["top_z"] - h["z_bottom"] + 0.5 * t["d"]]
    return min(c, key=lambda t: abs(t["d"] - h["d"])) if c else None


def setup_holes(mesh, view):
    """round holes along the view's axis, in its frame; top_z: highest material of the part, the drill's flutes have to reach from there"""
    m = mesh.copy()
    T = np.eye(4)
    T[:3, :3] = view.R
    m.apply_transform(T)
    return [{**h, "top_z": view.top} for h in Q.find_holes(m)]


def _by_reach(crib):
    """cutters worth trying for reach, good guesses first: of each size and kind the one with the longest neck"""
    best = {}
    for t in _mills(crib):
        k = (t["kind"], t["d"])
        L = min((z for z, r, _ in _tool(t).body() if r > 0.5 * t["d"] + 1e-9), default=1e3)
        if k not in best or L > best[k][0]:
            best[k] = (L, t)
    first = {6.0: 0, 3.0: 1, 10.0: 2, 2.0: 3, 1.0: 4, 16.0: 5}
    return [t for _, t in sorted(best.values(), key=lambda q: (first.get(q[1]["d"], 9), q[1]["kind"] == "ball", q[1]["d"]))]


def reach_any(view, q, n, tools, good=1e-3, want=None, gap=GAP):
    """(m,) index into tools of a cutter that reaches the point, -1 none. q, n in the part frame"""
    q, n = view.points(q, n)
    out = np.full(len(q), -1)
    todo = np.flatnonzero(view.visible(q) if want is None else view.visible(q) & want)
    for hard in (False, True):
        if hard and len(todo) and len(tools) > 2:                   # where the thinnest cutter without shank and holder does not fit, nothing does
            thin = min((_tool(t) for t in tools), key=lambda t: (t.d, t.corner_r))
            todo = todo[view.over(q[todo], n[todo], thin, bodies=False, good=good) <= good]
        for i, t in enumerate(tools):
            if not len(todo):
                return out
            o = view.over(q[todo], n[todo], _tool(t), hard=hard, good=good, gap=gap) <= good
            out[todo[o]] = i
            todo = todo[~o]
    return out


def cover(mesh, crib, S, free, sawn=False):
    """-> dict(views, reach (directions, samples) bool, chosen [index], hidden (samples) bool no direction and cutter of the crib gets). Greedy on area plus edge
    samples; then every choice is dropped again that the others make up for; ties go to the direction with the larger resting face.
    sawn: the blank has the part's outline already, so look from the top and bottom first"""
    tools, drills = _by_reach(crib), [t for t in crib if t["kind"] == "drill"]
    views, reach, holes = [], [], []
    need, few = ~free, [t for t in tools if t["kind"] == "flat" and t["d"] in (16.0, 6.0, 3.0, 1.0)] or tools

    def look(D):
        for u in D:
            v = View(mesh, u)
            r = np.zeros(len(need), bool)
            h = setup_holes(mesh, v)
            q, _ = v.points(S["q"], S["n"])
            d, _ = drill_cover(v, h, drills, q, 0.05)
            i = np.flatnonzero(need & ~d)
            r[i] = reach_any(v, S["q"][i], S["n"][i], few) >= 0
            i = np.flatnonzero(need & ~d & ~r & ~np.any([r, *reach], 0))      # the whole crib only for what no direction gets so far
            r[i] = reach_any(v, S["q"][i], S["n"][i], tools) >= 0
            views.append(v)
            holes.append(h)
            reach.append(r | d & need)
    slack = max(2, int(0.0007 * need.sum()))                         # one or two odd samples do not buy a setup; if they are real the judge brings them back
    D = directions(mesh)
    pairs = [[D[2 * i], D[2 * i + 1]] for i in range(3)]
    for p in sorted(pairs, key=lambda p: -1e9 * (sawn and p is pairs[0]) - round(max(resting(mesh, -u)[0] for u in p), 1)):       # one or two opposite sides are enough for most parts: stop there
        look(p)
        if min((need & ~reach[-1]).sum(), (need & ~reach[-2]).sum(), (need & ~(reach[-1] | reach[-2])).sum()) <= slack:
            break
    else:
        look(D[6:])
        if (need & ~np.any(reach, 0)).any():
            look([u for u in directions(mesh, True) if max(float(u @ v.up) for v in views) < 1 - 1e-6])
    if (i := np.flatnonzero(need & ~np.any(reach, 0))).size:          # last: with a shank that just clears the part, which the planner may not manage
        for v, r in zip(views, reach):
            r[i] = reach_any(v, S["q"][i], S["n"][i], tools, gap=0.0) >= 0
    M = np.array(reach)
    lost = need & ~M.any(0)                                          # an edge with a place that nothing gets into is lost: no setup for the rest of it
    lost |= need & np.isin(S["group"], np.unique(S["group"][lost & S["edge"]])) & S["edge"]
    need = need & ~lost
    rest = np.array([resting(mesh, -v.up)[0] for v in views])
    w = S["w"] + 0.02 * S["w"].sum() / max(len(need), 1)
    left, pick = need & M.any(0), []
    while left.sum() > slack and len(pick) < 6:                      # cam3d takes six setups
        gain = (M[:, left] * w[left]).sum(1)
        k = max(range(len(views)), key=lambda i: (round(gain[i] / w[left].sum(), 3), round(rest[i]), -i))
        if not (M[k] & left).any():
            break
        pick.append(k)
        left &= ~M[k]
    for k in sorted(pick, key=lambda i: M[i].sum()):
        o = [i for i in pick if i != k]
        if o and (need & M.any(0) & ~M[o].any(0)).sum() <= slack:
            pick = o
    # fewer: one swapped in for two
    for a, b in itertools.combinations(list(pick), 2):
        o = [i for i in pick if i not in (a, b)]
        miss = need & M.any(0) & ~(M[o].any(0) if o else np.zeros(len(need), bool))
        c = [i for i in range(len(views)) if (miss & ~M[i]).sum() <= slack]
        if a in pick and b in pick and c:
            pick = o + [max(c, key=lambda i: (round(rest[i]), -i))]
            break
    return {"views": views, "holes": holes, "reach": M, "pick": pick, "rest": rest, "need": need, "hidden": lost, "slack": slack,
            "missed": need & M.any(0) & ~M[pick].any(0) if pick else need & M.any(0)}


def resting(mesh, down):
    """(convex area mm2, mm2 touching) of the part on a table in direction `down`"""
    from shapely.geometry import MultiPoint
    R = rot_to_z(-np.asarray(down))
    t = mesh.triangles @ R.T
    low = t[..., 2].min()
    k = t[..., 2].max(1) < low + 0.01
    return (float(MultiPoint(t[k][..., :2].reshape(-1, 2)).convex_hull.area), float(mesh.area_faces[k].sum())) if k.any() else (0.0, 0.0)


def order(mesh, C, stock, skip=()):
    """order of the chosen setups (none of `skip`; None when all are used up): a side is opened from both ends as late as can be, for that is what cuts the part loose from
    the blank; then the order in which the worst resting face is largest. A setup rests on the blank's face as long as no earlier one has cut from that side, then
    on what the part offers there. Later: the setup that makes most of the part first, so that the last one only opens the back"""
    e = mesh.extents + [2 * stock["margin_mm"], 2 * stock["margin_mm"], stock["top_mm"] + stock["bottom_mm"]]
    up = [C["views"][k].up for k in C["pick"]]
    block = [float(np.prod(e) / e[np.argmax(np.abs(u))]) if np.abs(u).max() > 1 - 1e-6 else 0.0 for u in up]
    part = [resting(mesh, -u)[0] for u in up]
    made = [float(C["reach"][k].sum()) for k in C["pick"]]
    best = None
    for p in itertools.permutations(range(len(up))) if len(up) < 7 else [range(len(up))]:
        if tuple(C["pick"][k] for k in p) in skip:
            continue
        f = []
        for i, k in enumerate(p):
            cut = any(up[j] @ up[k] < -0.5 for j in p[:i])
            f.append(part[k] if cut else max(block[k], part[k]))
        loose = sum(any(up[a] @ up[b] < -0.5 for a, b in itertools.combinations(p[:i], 2)) for i in range(2, len(p)))
        s = (-loose, round(min(f)), *[round(made[k]) for k in p])
        if best is None or s > best[0]:
            best = (s, p, f)
    if best is None:
        return None
    return [C["pick"][k] for k in best[1]], [round(x, 1) for x in best[2]]


# ---------------------------------------------------------------- tools and ops of one setup

def _left_by(T, tool, pad_low):
    """heights of the lowest surface a flat cutter can leave on the sampled part T (closing with a disc; shank and holder as discs over the same part)"""
    from .cam3d import _flat_max
    n = int(math.ceil(tool.r / T.px)) + 1
    z = np.pad(T.z, n, constant_values=pad_low)
    cl = _flat_max(z, tool.r / T.px)
    for zl, r, _ in tool.body():
        if zl < T.z.max() - T.z.min() and r > tool.r - 5e-3:
            cl = np.maximum(cl, _flat_max(z, r / T.px) - zl)
    return -_flat_max(-cl, tool.r / T.px)[n:-n, n:-n]


def _rough_ladder(T, top, mills, finest, biggest, share=0.9):
    """flats to rough with, big to small: the largest that takes `share` of what the finest takes, then smaller ones only where more than 0.6 of their diameter stands that
    the one before left over at least a few cutter areas. T: the part seen from above, floor included"""
    flats = [t for t in mills if t["kind"] == "flat" and t["d"] <= biggest + 1e-9]
    flats = flats or [min((t for t in mills if t["kind"] == "flat"), key=lambda t: t["d"])]
    low = float(T.z.min())
    best = {}
    deep = top - low
    for t in sorted(flats, key=lambda t: t["flute_len"] if t["flute_len"] >= deep else 1e3 - t["flute_len"]):       # shortest flutes that are as long as the cut is deep, else the longest
        if t["d"] not in best:
            z = _left_by(T, _tool(t), low)
            best[t["d"]] = (float(np.maximum(top - z, 0).sum()), t, z)
    all_ = max(v for v, _, _ in best.values())
    sizes = sorted(best, reverse=True)
    first = next((d for d in sizes if best[d][0] >= share * all_), sizes[-1])
    out, z = [best[first][1]], best[first][2]
    for d in sizes:
        if d < 0.7 * out[-1]["d"] and d >= finest - 1e-9:
            more = z - best[d][2] > max(0.6 * d, 0.3)
            if more.sum() * T.px ** 2 > 1.5 * d * d:
                out.append(best[d][1])
                z = np.minimum(z, best[d][2])
    return out[:4]


def _classes(mesh, view, S, own):
    """(share of curved slopes, share of plane slopes) in the area of the samples `own`"""
    nz = S["n"][own] @ view.up
    w, sl = S["w"][own], (np.abs(nz) > 0.02) & (nz < 0.9995)
    if not w.sum() > 0:
        return 0.0, 0.0
    flat = np.zeros(len(nz), bool)
    for n, _ in planes(mesh, 0.001, 60):
        flat |= S["n"][own] @ n > 1 - 1e-6
    return float(w[sl & ~flat].sum() / w.sum()), float(w[sl & flat].sum() / w.sum())


def choose_tools(mesh, view, S, own, crib, T, top, biggest):
    """-> dict(rough [tool], finish tool, extra [tool], unreached (samples) bool). own: samples this setup has to make"""
    mills = _mills(crib)
    i = np.flatnonzero(own)
    most = 900 if len(mesh.faces) < 8000 else 300                    # the judge finds what so few samples overlook
    if len(i) > most:
        i = i[np.linspace(0, len(i) - 1, most).astype(int)]
    q, n = view.points(S["q"][i], S["n"][i])
    w = S["w"][i] + 0.3 * S["w"][i].sum() / max(len(i), 1)
    got = {}
    thin = min((_tool(t) for t in mills), key=lambda t: (t.d, t.corner_r))
    open_ = np.flatnonzero(view.over(q, n, thin, bodies=False) <= 1e-3)      # where the thinnest cutter without a shank does not fit, nothing does

    def reach(t):
        if t["name"] not in got:
            g = got[t["name"]] = np.zeros(len(i), bool)
            g[open_] = view.over(q[open_], n[open_], _tool(t), gap=GAP) <= 1e-3
        return got[t["name"]]
    curved, plane = _classes(mesh, view, S, own)
    kind = "ball" if curved > 0.03 or plane > 0.25 else "flat"
    deep = top - float(T.z.min())
    line = sorted([t for t in mills if t["d"] <= biggest + 1e-9], key=lambda t: (-t["d"], t["flute_len"] if t["flute_len"] >= deep else 1e3 - t["flute_len"]))
    # big first; of one size the shortest flutes that are as long as the cut is deep: stock may still stand beside the shank
    line = line or sorted(mills, key=lambda t: t["d"])[:2]
    have = np.zeros(len(i), bool)
    for t in sorted(line, key=lambda t: (-t["flute_len"], t["d"])):
        if have.all():
            break
        have |= reach(t)
    if not have.all():                                               # only the thick ones are long enough: the smallest of them that gets the rest
        more = [t for t in mills if t["d"] > biggest]
        gain = [int((reach(t) & ~have).sum()) for t in more]
        if max(gain, default=0) > 0:
            line.insert(0, min((t for t, g in zip(more, gain) if g >= 0.95 * max(gain)), key=lambda t: (t["d"], t["flute_len"])))
            biggest = line[0]["d"]
    mine = [t for t in line if t["kind"] == kind and t["d"] >= 1.0]
    part = {t["name"]: float(w[reach(t)].sum()) for t in mine}
    best = max(part.values(), default=0.0)
    fin = next((t for t in mine if part[t["name"]] >= 0.96 * best), line[0])
    have, extra = reach(fin).copy(), []
    while not have.all() and len(extra) < 5:
        gain = [(float(w[reach(t) & ~have].sum()), int((reach(t) & ~have).sum()), t) for t in line]
        m = max(g for g, _, _ in gain)
        if m <= 0:
            break
        t = next(t for g, c, t in gain if g >= 0.85 * m)
        have |= reach(t)
        extra.append(t)
    small = min([fin["d"]] + [t["d"] for t in extra])
    un = np.zeros(len(own), bool)
    un[i[~have]] = True
    return {"rough": _rough_ladder(T, top, mills, max(small, 1.0), biggest), "finish": fin, "extra": extra, "unreached": un, "kind": kind}


def _stepdown(t):
    return round(min(0.5 * t["d"], 0.8 * t["flute_len"], 4.0), 3)


def setup_ops(mesh, view, S, own, crib, stock, drilled, name_id, opts):
    """ops of one setup in cam3d's words -> (setup entry, tool choice, holes drilled [part-frame point])"""
    pose = S3.on_part(S3.orient(view.up), mesh)
    block = block_of(stock, mesh)
    low = S3.frame(pose, block, 1.0)[4]
    z0 = float(pose.to_setup(mesh.vertices)[:, 2].min())
    q = pose.to_setup(S["q"][own])
    ext = np.ptp(pose.to_setup(mesh.vertices), axis=0)
    biggest = max(3.0, min(16.0, 0.45 * min(ext[0], ext[1]))) if opts.get("biggest") is None else opts["biggest"]
    need = max(z0, float(q[:, 2].min()) - 2 * opts["lim"]) if len(q) else z0
    zs = pose.to_setup(S["q"])[:, 2]
    for r in np.unique(S["region"][own]):                            # a face goes down to its next sample that another setup makes, and 0.5 on, so that two cuts overlap; or to its end
        if r >= 0:
            o = S["region"] == r
            low_, under = float(zs[o & own].min()), zs[o & ~own]
            under = under[under < low_]
            f = S["label"] == r
            end = float(pose.to_setup(mesh.triangles[f].reshape(-1, 3))[:, 2].min())
            need = min(need, max(z0, end, float(under.max()) - 0.5 if len(under) else -np.inf))
    if need < z0 + 0.3:
        need = z0
    b = pose.to_setup(S3.corners(block))
    top = float(b[:, 2].max())
    px = max(0.1, min(0.5, math.sqrt(np.prod(np.ptp(b, axis=0)[:2]) / 4e4)))
    tri = pose.to_setup(mesh.triangles)
    T = height_field(tri, (*b.min(0)[:2], *b.max(0)[:2]), px, need)
    ch = choose_tools(mesh, view, S, own, crib, T, top, biggest)
    floor = need
    if ch["finish"]["kind"] == "ball" and need <= z0 + 1e-6:          # so that the ball's side, not its nose, meets the lowest edge
        floor = max(need - 0.5 * ch["finish"]["d"], low)
    ops = []
    for t in ch["rough"]:
        sd = round(_stepdown(t) * opts.get("stepdown", 1.0), 3)
        ops.append({"op": "rough", "tool": name_id(t), "stepdown": sd, "stepup": min(1.0, sd), "leave": 0.2 if t["d"] >= 2 else 0.1,
                    **({"z_floor": round(top - t["flute_len"], 3)} if t["flute_len"] < top - floor else {})})
    new = []
    drills = [t for t in crib if t["kind"] == "drill"]
    posed = mesh.copy()
    posed.vertices = pose.to_setup(mesh.vertices)
    holes = [{**h, "top_z": top} for h in Q.find_holes(posed)]
    by = {}
    for h in holes:
        t = match_drill(h, drills, holes)
        p = pose.to_part([h["x"], h["y"], 0.5 * (h["z_top"] + h["z_bottom"])])
        if t is None or any(np.linalg.norm(p - o) < 0.05 for o in drilled) or h["z_bottom"] < floor - 50:
            continue
        depth = h["z_top"] - h["z_bottom"]
        if h["d"] > 6 and depth < h["d"]:                           # wide and shallow: a mill is there anyway
            continue
        by.setdefault(t["name"], (t, []))[1].append([round(float(v), 4) for v in p])
        new.append(p)
    for t, H in by.values():
        ops.append({"op": "drill", "tool": name_id(t), "holes": H, "peck": round(t["d"], 2), "breakthrough_mm": 0.1})
    f = ch["finish"]
    ops.append({"op": "finish", "tool": name_id(f), "scallop": opts["scallop"]})
    for t in ch["extra"]:
        name_id(t)
    return {"up": [float(v) for v in view.up], "floor_mm": _up(floor), "ops": ops}, ch, new


def _up(z):
    """a height G-code can write, not under z"""
    return math.ceil(1e4 * z - 1e-6) / 1e4


def block_of(stock, mesh):
    m = stock["margin_mm"]
    lo, hi = mesh.bounds
    return (lo[0] - m, lo[1] - m, lo[2] - stock["bottom_mm"], hi[0] + m, hi[1] + m, hi[2] + stock["top_mm"])


# ---------------------------------------------------------------- the job

class Plan:
    """what auto_job decided, and the handles the repair loop needs"""

    def __init__(self, mesh, path, crib, controller, stock, sim, opts):
        self.mesh, self.path, self.crib, self.controller, self.stock, self.sim, self.opts = mesh, path, crib, controller, stock, sim, opts
        self.ids, self.setups, self.choice, self.cover, self.S = {}, [], [], None, None
        self.by_name = {t["name"]: t for t in crib}

    def id(self, t):
        return self.ids.setdefault(t["name"], len(self.ids) + 1)

    def job(self):
        tools = [{**{k: v for k, v in self.by_name[n].items() if k != "name"}, "id": i} for n, i in self.ids.items()]
        return {"mesh": self.path, **({"step_tol_mm": self.step_tol} if self.path.lower().endswith((".step", ".stp")) else {}), **({"rotate": self.rotate} if self.rotate else {}), "controller": self.controller, "stock": dict(self.stock), "tools": tools, "setups": self.setups,
                "sim": dict(self.sim), "plan_px_mm": self.opts["plan_px"], "assumed_inputs": CRIB_NOTE + "; nothing holds the part in this model"}


def _posed(path, rotate, tol):
    """the mesh as cam3d.load_part will hold it: turned, XY centre 0, top Z0"""
    from . import cam3d as M
    return M.load_part({"mesh": path, "rotate": rotate, "step_tol_mm": tol})[1]


def make_plan(path, crib=None, controller="linuxcnc", stock=None, sim=None, step_tol_mm=0.005, **opts):
    """-> Plan for a mesh or STEP file. stock: margin_mm, top_mm, bottom_mm (default 1, 0.5, 0.5; 0 = that face of the blank is the finished face)"""
    crib = default_crib() if crib is None else [{**t, "name": t.get("name") or f"{t['kind']} {t['d']:g} #{i + 1}"} for i, t in enumerate(crib)]
    stock = {"margin_mm": 1.0, "top_mm": 0.5, "bottom_mm": 0.5, **(stock or {})}
    raw = _posed(path, [], step_tol_mm)
    rotate = euler_xyz(own_frame(raw))
    mesh = _posed(path, rotate, step_tol_mm) if rotate else raw
    size = float(np.sort(mesh.extents)[-2:].max())
    sim = {"px_mm": 0.1 if size <= 60 else 0.15 if size <= 150 else 0.2, "gouge_tol_mm": 0.02, "leftover_limit_mm": 0.05, **(sim or {})}
    lim = float(sim["leftover_limit_mm"])
    P = Plan(mesh, path, crib, controller, stock, sim, {"lim": lim, "scallop": 0.35 * lim, "plan_px": 0.25, **opts})
    P.rotate, P.step_tol = rotate, step_tol_mm
    P.S = samples(mesh, lim)
    P.cover = cover(mesh, crib, P.S, free_samples(mesh, P.S, lim, stock["margin_mm"], stock["top_mm"], stock["bottom_mm"]), sawn=stock["margin_mm"] <= 0)
    P.order, P.rest = order(mesh, P.cover, stock)
    build(P)
    return P


def build(P):
    """ops of every setup, in order; each makes the samples it reaches that no earlier one made"""
    C, done = P.cover, np.zeros(len(P.S["q"]), bool)
    P.setups, P.choice, drilled = [], [], []
    for u, k in enumerate(P.order):
        own = C["need"] & C["reach"][k] & ~done
        for j in P.order[u + 1:]:                                    # what a later setup gets from nearer its top is left to it where this one would have to go deep
            a, b = C["views"][k], C["views"][j]
            own &= ~(C["reach"][j] & (a.top - P.S["q"] @ a.up > DEEP) & (b.top - P.S["q"] @ b.up < a.top - P.S["q"] @ a.up))
        view = C["views"][k]
        s, ch, new = setup_ops(P.mesh, view, P.S, own, P.crib, P.stock, drilled, P.id, P.opts)
        done |= own
        drilled += new
        meet = [-ptp - x["floor_mm"] for x in P.setups for ptp in [np.ptp(P.mesh.vertices @ view.up)] if np.dot(x["up"], view.up) < -1 + 1e-9]
        o = s["ops"][0]
        if meet and o["op"] == "rough" and s["floor_mm"] + 0.2 < (z := max(meet) - 0.1) < -0.5 and z > o.get("z_floor", -1e9):
            s["ops"].insert(0, {**o, "z_floor": round(z, 3)})        # first just through to what the opposite setup opened: no thin skin left over the hollow for a small cutter
        P.setups.append(s)
        P.choice.append(ch)
    P.opts["plan_px"] = round(max(0.1, min(0.25, 0.2 * min(t["d"] for c in P.choice for t in c["rough"]))), 3)


def auto_job(mesh, crib=None, controller="linuxcnc", stock=None, sim=None, **opts):
    """a complete cam3d job for a mesh or STEP file (path), planned but not yet tried: solve() tries and repairs it"""
    return make_plan(mesh, crib, controller, stock, sim, **opts).job()


# ---------------------------------------------------------------- try, trace, repair

DEEP = 30.0                                                         # mm: from here on a cut is shared between two opposite setups that both could make it
LAST = ("sharp_internal_corner", "tool_too_big", "too_deep", "wall_hidden")


def _exact(view, q, tool, bodies):
    """cam_sim3d.fits for one point: branch and bound over the tool centre, so a no is a proof; what is open at 1 um counts as yes"""
    return J.fits(view.mesh, tool, q[None, :2], np.array([view.top + 1.0]), q[None, 2], view.bot - 10.0, px=0.01, bodies=bodies, finest=1e-3)[0][0] != 0


def _fit(view, q, n, tools, gap=0.0):
    """index of the first tool that reaches the one point, or None. With no gap a None is proved: the pattern search first, then the exact one"""
    k = next((i for i, t in enumerate(tools) if view.over(q[None], n[None], _tool(t), gap=gap)[0] <= 1e-3), None)
    if k is not None or gap > 0 or not tools:
        return k
    thin = [min((t for t in tools if t["kind"] == kind), key=lambda t: t["d"], default=None) for kind in ("flat", "ball")]
    if not any(_exact(view, q, _tool(t), False) for t in thin if t):  # a wider cutter that takes the point holds a thinner one that does
        return None
    return next((i for i, t in enumerate(tools) if _exact(view, q, _tool(t), True)), None)


def _largest(view, q, n, kind, hi):
    """largest diameter of a bare cutter (no shank, no holder) that reaches the point, 0 = under 0.02 mm"""
    def f(d):
        t = Tool3(0, d, 1, kind)
        return view.over(q[None], n[None], t, bodies=False)[0] <= 1e-3 or _exact(view, q, t, False)
    if not f(0.02):
        return 0.0
    lo = 0.02
    while hi - lo > 0.02 * max(lo, 0.5):
        m = math.sqrt(lo * hi)
        lo, hi = (m, hi) if f(m) else (lo, m)
    return lo


def demands(P, at, box=None):
    """points that have to be free of stock for the place `at` to be in tolerance, each (point, direction away from the surface): at itself, the point 1.0004 limits off the
    surface below it, as far off both faces of a concave edge beside it, and, straight below at in every setup that looks at it, the lowest point in the island's box.
    Third entry: for a point over the surface or beside an edge the one 0.94 limits off, what a tool should get at so that it does not depend on the last um; None for others"""
    import trimesh
    edge = {}
    m, L = P.mesh, 1.15 * P.opts["lim"]
    p, d, f = trimesh.proximity.closest_point(m, at[None])
    n = (at - p[0]) / float(d[0]) if d[0] > 1e-6 else m.face_normals[f[0]]
    out = [(at, n)]
    if d[0] > 1.0004 * P.opts["lim"]:
        edge[1] = p[0] + 0.94 * P.opts["lim"] * n
        out.append((p[0] + 1.0004 * P.opts["lim"] * n, n))
    k = np.flatnonzero(~m.face_adjacency_convex & (m.face_adjacency_angles > math.radians(20)) & (m.face_adjacency_angles < math.radians(175)))
    if len(k):
        a, b = (m.vertices[m.face_adjacency_edges[k, i]] for i in (0, 1))
        u = b - a
        t = np.clip(((at - a) * u).sum(1) / np.maximum((u * u).sum(1), 1e-18), 0, 1)
        r = np.linalg.norm(a + t[:, None] * u - at, axis=1)
        for i in np.argsort(r, kind="stable")[:3]:
            if r[i] < 4 * float(d[0]) + 0.05:
                n1, n2 = m.face_normals[m.face_adjacency[k[i]]]
                s = min(max(t[i], L / max(np.linalg.norm(u[i]), 1e-9)), 1 - L / max(np.linalg.norm(u[i]), 1e-9)) if np.linalg.norm(u[i]) > 2 * L else 0.5
                o = (n1 + n2) / max(1 + float(n1 @ n2), 0.05)
                edge[len(out)] = a[i] + s * u[i] + 0.94 * P.opts["lim"] * o
                out.append((a[i] + s * u[i] + 1.0004 * P.opts["lim"] * o, o / np.linalg.norm(o)))
    solid = S3.Solid(m, np.concatenate(m.bounds + [[-1], [1]]))
    for k_ in P.order if box is not None else ():
        u = P.cover["views"][k_].up
        b = np.array(box, float).reshape(2, 3) + [[-0.02] * 3, [0.02] * 3]
        x = at - np.linspace(0, float(np.abs(b[1] - b[0]) @ np.abs(u)), 60)[:, None] * u
        ok = ((x >= b[0]) & (x <= b[1])).all(1) & (solid.dist(x, 1.0) > P.opts["lim"] * 1.02) & ~solid.inside(x)
        j = len(ok) if ok.all() else int(np.argmin(ok))             # down to where the part, or its tolerance, begins
        if j > 1:
            y = x[j - 1]
            c, e, _ = trimesh.proximity.closest_point(m, y[None])
            out.append((y, (y - c[0]) / max(float(e[0]), 1e-9)))
    q = np.array([x for x, _ in out])
    need = np.full(len(q), P.opts["lim"] * 1.02)
    need[list(edge)] = P.opts["lim"] * 1.0002                       # nearer to another face than that: not asked to be free
    ok = (solid.dist(q, 1.0) > need) & ~solid.inside(q)
    ok[0] = True
    return [(*x, edge.get(i)) for i, (x, g) in enumerate(zip(out, ok)) if g]


def trace(P, at, box=None):
    """why stock is left at a place (part frame): dict(cause, setup (index) | None, tool, text). Tools of the job in the setups there are, then the crib in them, then the
    crib from every candidate direction; only when all of that fails for a point that has to be free is the place called impossible, with the size and reach it would take"""
    got = []
    for q, n, better in demands(P, np.asarray(at, float), box):
        c = _trace(P, q, n)
        if c["possible"] and better is not None and (b := _trace(P, better, n))["possible"]:
            c = b
        got.append({**c, "spot": [round(float(v), 4) for v in q], "normal": [float(v) for v in n]})       # the very point that the claim is about
    no = [c for c in got if not c["possible"]]
    if no:
        return min(no, key=lambda c: (LAST.index(c["cause"]), c.get("needs_d_mm", 0.0)))
    return max(got, key=lambda c: (("rest_missing", "tool_too_big", "wall_hidden").index(c["cause"]), -c["tool"]["d"]))      # the hardest of them


def _trace(P, at, n):
    crib = sorted(_mills(P.crib), key=lambda t: (-t["d"], t["kind"] == "ball", t["flute_len"] < 2 * t["d"]))
    mine = [t for t in crib if t["name"] in P.ids]
    views = [P.cover["views"][k] for k in P.order]
    seen = []
    for gap, lot, cause in ((GAP, mine, "rest_missing"), (GAP, crib, "tool_too_big"), (0.0, mine, "rest_missing"), (0.0, crib, "tool_too_big")):       # with room round the shank first
        for i, v in enumerate(views):
            q, m = v.points(at[None], n[None])
            if v.visible(q)[0]:
                seen.append(i)
                k = _fit(v, q[0], m[0], lot, gap)
                if k is not None:
                    return {"cause": cause, "setup": i, "tool": lot[k], "possible": True}
    have = [v.up for v in views]
    others = [v for v in P.cover["views"] if max(float(v.up @ u) for u in have) < 1 - 1e-6]
    others += [View(P.mesh, u) for u in directions(P.mesh, True) if max([float(u @ v.up) for v in P.cover["views"]]) < 1 - 1e-6]
    small = [t for t in crib if t["d"] <= 6]
    sight = [(v, *v.points(at[None], n[None])) for v in views + others]
    sight = [(v, q[0], m[0]) for v, q, m in sight if v.visible(q)[0]]
    for v, q, m in sight[len(set(seen)):]:
        k = _fit(v, q, m, small)
        if k is not None:
            return {"cause": "wall_hidden", "setup": None, "up": v.up, "tool": small[k], "possible": True}
    where = "feature at (%.2f, %.2f, %.2f)" % tuple(at)
    if not sight:
        return {"cause": "wall_hidden", "setup": None, "possible": False, "text": f"{where}: no straight line to it from any of {len(views) + len(others)} directions tried"}
    best = max(((_largest(v, q, m, k, 16.0), -i, k) for i, (v, q, m) in enumerate(sight) for k in ("flat", "ball")))
    dmin = min(t["d"] for t in crib)
    v, q, m = sight[-best[1]]
    up = "(%.2f, %.2f, %.2f)" % tuple(v.up)
    if best[0] < dmin:
        near = _corner(P.mesh, at)
        text = f"{where}: needs a cutter of {best[0]:.2f} mm or less" if best[0] > 0 else f"{where}: no cutter of any size gets in"
        return {"cause": "sharp_internal_corner" if near else "tool_too_big", "setup": None, "possible": False, "needs_d_mm": round(best[0], 3), "smallest_in_crib_mm": dmin, "up": v.up,
                "text": text + (" (a sharp internal corner: within the limit only, never exactly)" if near else "") + f"; smallest in the crib is {dmin:g} mm"}
    t = Tool3(0, max(dmin, min(best[0], 3.0)), 1, best[2])
    wide = 0.5 * HOLDER_D
    tip = v.over(q[None], m[None], t, bodies=False)[0]
    need = max(0.0, float(v._surf(wide, 0.0).z(q[None, :2])[0]) - q[2]) + 0.0 * tip
    have = max((t_["holder"][0][0] if t_["holder"] else t_["flute_len"] for t_ in crib if t_["d"] <= best[0] + 1e-6), default=0.0)
    return {"cause": "too_deep", "setup": None, "possible": False, "needs_d_mm": round(best[0], 3), "needs_reach_mm": round(need, 2), "up": v.up,
            "text": f"{where}: needs {need:.1f} mm of reach with a cutter of at most {best[0]:.2f} mm, from {up}; the crib's longest neck that thin is {have:.1f} mm"}


def _corner(mesh, at, sharp=20.0, near=0.3):
    """is the place at a sharp concave edge"""
    k = ~mesh.face_adjacency_convex & (mesh.face_adjacency_angles > math.radians(sharp))
    if not k.any():
        return False
    a, b = (mesh.vertices[mesh.face_adjacency_edges[k, i]] for i in (0, 1))
    u = b - a
    t = np.clip(((at - a) * u).sum(1) / np.maximum((u * u).sum(1), 1e-18), 0, 1)
    return bool(np.linalg.norm(a + t[:, None] * u - at, axis=1).min() < near)


def _boxes(B, most=10):
    """boxes [x0, y0, x1, y1] merged until none overlap and there are at most `most`"""
    B = [list(b) for b in B]
    while True:
        best = None
        for i, j in itertools.combinations(range(len(B)), 2):
            a, b = B[i], B[j]
            u = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
            grow = (u[2] - u[0]) * (u[3] - u[1]) - sum((q[2] - q[0]) * (q[3] - q[1]) for q in (a, b))
            if best is None or grow < best[0]:
                best = (grow, i, j, u)
        if best is None or best[0] > 0 and len(B) <= most:
            return B
        B = [b for k, b in enumerate(B) if k not in best[1:3]] + [best[3]]


def run(job, out, log=None, memo=None):
    """plan, post, replay, judge -> cam3d's report (dict)"""
    import json
    import os
    from . import cam3d as M
    r = M.cam3d({**job, "_pictures": "when it passes", "_memo": memo}, out, log or (lambda *a, **k: None))
    with open(os.path.join(out, "cam3d_report.json")) as f:
        rep = json.load(f)
    rep["pass"] = all(c["pass"] for c in r["checks"].values())
    rep["outputs"] = r["outputs"]
    return rep


def proofs(P, share=0.05, mm2=50.0, most=8):
    """[cause] of places that no cutter of the crib gets at from any direction, found without cutting anything; [] unless more than `share` of the part's surface, or more
    than `mm2` of it, is hidden: that is no corner a smaller cutter could still come near to.
    The places stand far apart from each other, deepest inside the hidden area first; each is put to the same exact test as a leftover"""
    S, C, L = P.S, P.cover, 1.15 * P.opts["lim"]
    h = C["hidden"] & ~S["edge"]
    if not S["w"][h].sum() > min(share * S["w"].sum(), mm2):
        return []
    q, n = S["q"][h] + 0.15 * P.opts["lim"] * S["n"][h], S["n"][h]
    solid = S3.Solid(P.mesh, np.concatenate(P.mesh.bounds + [[-1], [1]]))
    ok = (solid.dist(q, 1.0) > P.opts["lim"] * 1.02) & ~solid.inside(q)
    q, n, out = q[ok], n[ok], []
    o = S["q"][~C["hidden"]]
    far = np.array([np.linalg.norm(o - x, axis=1).min() for x in q]) if len(o) else np.ones(len(q))
    for _ in range(min(most, len(q))):
        i = int(far.argmax())
        c = _trace(P, q[i], n[i])
        if not c["possible"]:
            out.append({**c, "at": [round(float(v), 3) for v in q[i]], "spot": [round(float(v), 4) for v in q[i]], "normal": [float(v) for v in n[i]], "depth_mm": round(L, 4),
                        "area_mm2": None, "box": None})
        far = np.minimum(far, np.linalg.norm(q - q[i], axis=1))
    return out


def corner_proofs(P, most=8, look=24):
    """[cause] of sharp inside edges that no cutter of the crib gets into from any direction, found without cutting anything: the middle of up to `look` edges, longest first and far from each
    other, at the point as far off both faces as the limit allows, where the judge looks too. One such edge settles that no plan passes"""
    m, lim, out = P.mesh, 1.0004 * P.opts["lim"], []
    k = np.flatnonzero(~m.face_adjacency_convex & (m.face_adjacency_angles > math.radians(20)) & (m.face_adjacency_angles < math.radians(175)))
    if not len(k):
        return []
    a, b = (m.vertices[m.face_adjacency_edges[k, i]] for i in (0, 1))
    n1, n2 = (m.face_normals[m.face_adjacency[k, i]] for i in (0, 1))
    mid, o = 0.5 * (a + b), (n1 + n2) / np.maximum(1 + (n1 * n2).sum(1), 0.05)[:, None]
    q, long = mid + lim * o, np.linalg.norm(b - a, axis=1)
    solid = S3.Solid(m, np.concatenate(m.bounds + [[-1], [1]]))
    ok = (solid.dist(q, 1.0) > 1.0002 * P.opts["lim"]) & ~solid.inside(q) & (long > 4 * P.opts["lim"])
    mid, o, q, long = mid[ok], o[ok], q[ok], long[ok]
    far = np.full(len(q), np.inf)
    for _ in range(min(look, len(q))):
        i = int(np.argmax(np.minimum(far, 10.0) * np.minimum(long, 10.0)))
        if far[i] <= 0:
            break
        n = o[i] / np.linalg.norm(o[i])
        c = _trace(P, q[i], n)
        if not c["possible"]:
            out.append({**c, "at": [round(float(v), 3) for v in q[i]], "spot": [round(float(v), 4) for v in q[i]], "normal": [float(v) for v in n], "depth_mm": round(lim, 4), "area_mm2": None, "box": None})
            if len(out) >= most:
                break
        far = np.minimum(far, np.linalg.norm(mid - mid[i], axis=1))
    return out


def solve(mesh, out, crib=None, controller="linuxcnc", stock=None, sim=None, rounds=4, log=None, trial=False, **opts):
    """plan a part, try it, add what is missing, try again (at most `rounds` repairs). -> dict(result: "pass" | "impossible" | "fail", job, report, causes, rounds).
    "impossible": every check but leftover passes and at least one place left is one that nothing in the crib gets at from any direction tried (others that the planner
    left are in causes with possible = True). "fail": anything else, with the reason.
    A part of which over 5 % or 50 mm2 of the surface is out of reach (a cavity, a bore too deep) is called impossible on that proof alone, with no program tried and report None;
    The same goes for a sharp inside edge that nothing gets into (corner_proofs). trial=True cuts what can be cut all the same."""
    say = log or (lambda *a, **k: None)
    P = mesh if isinstance(mesh, Plan) else make_plan(mesh, crib, controller, stock, sim, **opts)
    tried, hist, orders, memo = set(), [], set(), {}
    if not trial and (no := proofs(P) or corner_proofs(P)):
        say("cam3d_auto_proof", places=len(no))
        return {"result": "impossible", "job": P.job(), "report": None, "causes": no, "failed_checks": [], "rounds": [], "tools": {i: n for n, i in P.ids.items()}, "note": NOTE,
                "crib": CRIB_NOTE, "plan": P}
    for r in range(rounds + 1):
        job = P.job()
        rep = run(job, out, memo=memo)
        left = rep["finished_part"]["leftover"]
        bad = [k for k, c in rep["checks"].items() if not c["pass"] and k != "leftover"]
        cs = [{**trace(P, i["at"], i["box"]), "at": i["at"], "depth_mm": i["depth_mm"], "area_mm2": i.get("area_mm2"), "box": i["box"],
               "largest_cutter_radius_mm": i.get("largest_cutter_radius_mm")} for i in left["islands"]]
        hist.append({"failed": bad, "islands": left["count"], "fixable": sum(c["possible"] for c in cs)})
        say("cam3d_auto_round", round=r, **hist[-1])
        todo = [c for c in cs if c["possible"]]
        if r < rounds and any(k.endswith("still_held") for k in bad):   # cut loose too early: another order of the same setups, if there is one
            orders.add(tuple(P.order))
            nxt = order(P.mesh, P.cover, P.stock, orders)
            if nxt:
                P.order, P.rest = nxt
                build(P)
                tried = set()
                continue
        if rep["pass"] or r == rounds:
            break
        rest, walls = _walls(P, todo, tried)
        if not (walls | _flutes(P, rep["checks"], tried) | _repair(P, rest, tried, r > 0)):
            break
    res = "pass" if rep["pass"] else "impossible" if not bad and len(todo) < len(cs) else "fail"
    return {"result": res, "job": job, "report": rep, "causes": cs, "failed_checks": bad, "rounds": hist, "tools": {i: n for n, i in P.ids.items()}, "note": NOTE, "crib": CRIB_NOTE, "plan": P}


def _deep(t):
    """how deep a flat cutter takes the last 0.2 mm off an upright wall in one go"""
    return round(min(t["d"], 0.8 * t["flute_len"]), 3)


def _walls(P, todo, tried):
    """a ball does not get down to the foot of an upright wall when the block ends less than its radius below the part: the flat cutters of that setup go round its walls too. -> what is left for other repairs, something
    was added"""
    new, rest = False, list(todo)
    for i, s in enumerate(P.setups):
        k = next((k for k, o in enumerate(s["ops"]) if o["op"] == "finish"), None)
        kind = {P.ids[n]: P.by_name[n]["kind"] for n in P.ids}
        if k is None or kind.get(s["ops"][k]["tool"]) != "ball" or "region" in s["ops"][k] or (i, "walls") in tried:
            continue
        on = [c for c in rest if c["setup"] == i and abs(float(np.dot(c["normal"], s["up"]))) < 1e-3]
        if on:
            tried.add((i, "walls"))
            have = [P.ids[t["name"]] for t in (*P.choice[i]["rough"], *P.choice[i]["extra"]) if t["kind"] == "flat" and t["name"] in P.ids]
            flats = sorted(dict.fromkeys(have), key=lambda t: -next(P.by_name[n]["d"] for n, j in P.ids.items() if j == t))
            size = {P.ids[n]: P.by_name[n] for n in P.ids}
            s["ops"][k + 1:k + 1] = [{"op": "waterline", "tool": t, "stepdown": _deep(size[t])} for t in flats]
            if flats:
                new, rest = True, [c for c in rest if not any(c is w for w in on)]
    return rest, new


def _flutes(P, checks, tried):
    """a cutter that went deeper into standing stock than its flutes are long roughs that stock in steps first. -> something new was added"""
    new = False
    for i, s in enumerate(P.setups):
        t = (checks.get(f"setup{i + 1}_flute", {}).get("worst") or {}).get("tool")
        name = next((n for n, j in P.ids.items() if j == t), None)
        if name is None or P.by_name[name]["kind"] == "drill" or (i, name, "rough") in tried:
            continue
        tried.add((i, name, "rough"))
        sd = _stepdown(P.by_name[name])
        s["ops"].insert(next((k for k, o in enumerate(s["ops"]) if o["op"] == "finish"), len(s["ops"])), {"op": "rough", "tool": t, "stepdown": sd, "stepup": min(1.0, sd), "leave": 0.05})
        new = True
    return new


def _ball_for(P, view, up, c, grow=0.3):
    """where a face runs into an inside round a flat cutter leaves steps, however often it comes back. -> the largest ball that fits the sloping surface next to the place (most of it: its ends may lie at a wall), or None where nothing slopes"""
    import trimesh
    lo, hi = (np.array(v, float) for v in (c["box"][:3], c["box"][3:]))
    g = np.stack(np.meshgrid(*(np.linspace(a - grow, b + grow, 6) for a, b in zip(lo, hi))), -1).reshape(-1, 3)
    q, _, f = trimesh.proximity.closest_point(P.mesh, g)
    n = P.mesh.face_normals[f]
    lean = np.abs(n @ np.array(up, float))
    k = (lean > 0.02) & (lean < 0.98) & np.all((q > lo - grow) & (q < hi + grow), 1)
    if not k.any():
        return None
    q, n = view.points(q[k], n[k])
    return next((y for y in sorted(_mills(P.crib), key=lambda y: (-y["d"], -y["flute_len"])) if y["kind"] == "ball" and np.mean(view.over(q, n, _tool(y)) <= 5e-3) > 0.7), None)


def _repair(P, todo, tried, again=False):
    """add the pass, tool or setup that each leftover asks for. -> something new was added. again: this is not the first repair, so a strip that runs on into a corner also gets a cutter that fits all of it"""
    new, by = False, {}
    # raw block that stands out past the end of the part: only the last setup may cut all the way through, when nothing has to be held any more
    s = P.setups[-1]
    p = S3.on_part(S3.orient(s["up"]), P.mesh)
    z0, low = (float(p.to_setup(v)[:, 2].min()) for v in (P.mesh.vertices, S3.corners(block_of(P.stock, P.mesh))))
    past = [c for c in todo if float(p.to_setup(np.array(c["at"]))[2]) < z0 - 1.5 * P.opts["lim"]]
    if past and _up(low) < s["floor_mm"] - 1e-6:
        s["floor_mm"], new = _up(low), True
        todo = [c for c in todo if not any(c is q for q in past)]
    if again:                                                        # the last setup does not get at it: the one that does goes on to the bottom of the block too
        for i in {c["setup"] for c in todo if c["setup"] is not None and c["setup"] < len(P.setups) - 1}:
            s = P.setups[i]
            p = S3.on_part(S3.orient(s["up"]), P.mesh)
            z0, low = (float(p.to_setup(v)[:, 2].min()) for v in (P.mesh.vertices, S3.corners(block_of(P.stock, P.mesh))))
            past = [c for c in todo if c["setup"] == i and float(p.to_setup(np.array(c["at"]))[2]) < z0 - 1.5 * P.opts["lim"]]
            if past and _up(low) < s["floor_mm"] - 1e-6:
                s["floor_mm"], new = _up(low), True
                todo = [c for c in todo if not any(c is q for q in past)]
    for c in todo:
        if c["setup"] is None:
            k = next((i for i, v in enumerate(P.cover["views"]) if v.up @ c["up"] > 1 - 1e-9), None)
            if k is None:
                v = View(P.mesh, c["up"])
                q, n = v.points(P.S["q"], P.S["n"])
                P.cover["views"].append(v)
                P.cover["reach"] = np.vstack([P.cover["reach"], np.zeros((1, len(q)), bool)])
                P.cover["rest"] = np.r_[P.cover["rest"], resting(P.mesh, -v.up)[0]]
                k = len(P.cover["views"]) - 1
            if k in P.order or len(P.order) >= 6:
                continue
            P.id(c["tool"])
            p = S3.on_part(S3.orient(c["up"]), P.mesh)
            z = float(p.to_setup(S3.corners(np.array(c["box"])))[:, 2].min()) - 2 * P.opts["lim"]
            P.order.insert(0, k)                                     # first, while the blank still has its faces to hold it by
            z0 = float(p.to_setup(P.mesh.vertices)[:, 2].min())
            b = _box_in(p, c["box"], c["tool"]["d"] + 0.5)
            d = P.id(c["tool"])
            sd = _stepdown(c["tool"])
            P.setups.insert(0, {"up": [float(x) for x in c["up"]], "floor_mm": _up(max(z, z0)), "region": {"box": b},
                                "ops": [{"op": "rough", "tool": d, "stepdown": sd, "stepup": min(1.0, sd), "leave": 0.1}, {"op": "finish", "tool": d, "scallop": P.opts["scallop"]}]})
            P.choice.insert(0, {"rough": [], "extra": [c["tool"]], "finish": c["tool"]})
            return True
        u, spot, t = c["setup"], np.array(c["spot"]), c["tool"]       # a cutter that was sent here before and did not do it: the next smaller one that fits
        view = P.cover["views"][P.order[u]]
        q, n = view.points(spot[None], np.array(c["normal"])[None])
        for x in [t] + sorted([x for x in _mills(P.crib) if x["d"] < t["d"]], key=lambda x: (-x["d"], x["kind"] != t["kind"], -x["flute_len"])):
            if (u, x["name"], *np.round(spot)) not in tried and (x is t or view.over(q, n, _tool(x))[0] <= 1e-3):
                tried.add((u, x["name"], *np.round(spot)))
                by.setdefault((u, x["name"]), []).append(c)
                wide = c.get("largest_cutter_radius_mm")
                if again and wide and x["d"] > 2 * wide + 1e-6:
                    y = next((y for y in sorted(_mills(P.crib), key=lambda y: (-y["d"], y["kind"] != "flat", -y["flute_len"])) if y["d"] <= 2 * wide + 1e-6 and view.over(q, n, _tool(y))[0] <= 1e-3), None)
                    if y is not None:
                        by.setdefault((u, y["name"]), []).append(c)
                if again and x["kind"] == "flat" and (y := _ball_for(P, view, P.setups[u]["up"], c)) is not None:
                    by.setdefault((u, y["name"]), []).append(c)
                break
    for (i, name), cs in by.items():
        t = P.by_name[name]
        fresh = name not in P.ids
        P.id(t)
        s = P.setups[i]
        p = S3.on_part(S3.orient(s["up"]), P.mesh)
        floor = min(float(p.to_setup(np.array(c["at"]))[2]) for c in cs) - 2 * P.opts["lim"]
        if floor < s["floor_mm"] - 1e-6:
            # a little under the part's own end, where the block goes on: a skin between this cut and a later one from the side is gone then
            z0, low = (float(p.to_setup(v)[:, 2].min()) for v in (P.mesh.vertices, S3.corners(block_of(P.stock, P.mesh))))
            s["floor_mm"] = _up(max(floor, z0 - 2 * P.opts["lim"], low + 0.2 if low < z0 - 0.25 else z0))
            new = True
        if fresh:                                                    # the cleanup of the setup will use it
            new = True
        sd = min(_stepdown(t), 1.0)
        if max(c["depth_mm"] for c in cs) > 0.15 and (i, name, "rough") not in tried:       # rest roughing goes where stock is, and only there
            tried.add((i, name, "rough"))
            new = True
            k = next((k for k, o in enumerate(s["ops"]) if o["op"] == "finish"), len(s["ops"]))
            s["ops"].insert(k, {"op": "rough", "tool": P.id(t), "stepdown": sd, "stepup": sd, "leave": 0.05})
        for b in _boxes([_box_in(p, c["box"], t["d"] + 0.5) for c in cs]):
            key = (i, name, tuple(round(v) for v in b))
            if key in tried:
                continue
            tried.add(key)
            new = True
            # a flat cutter on upright walls needs a few levels; to finish() a cone or a dome in the same box as well takes it hundreds
            upright = t["kind"] == "flat" and all(abs(float(np.dot(c["normal"], s["up"]))) < 1e-3 for c in cs)
            s["ops"].append({**({"op": "waterline", "tool": P.id(t), "stepdown": _deep(t)} if upright else {"op": "finish", "tool": P.id(t), "scallop": P.opts["scallop"]}), "region": {"box": b}})
    if new:
        return True
    for c in todo:                                                   # nothing new to try from that side: another setup that gets there too
        for i, s in enumerate(P.setups):
            p = S3.on_part(S3.orient(s["up"]), P.mesh)
            if i == c["setup"] or (i, "other side", *np.round(c["spot"])) in tried or float(p.to_setup(np.array(c["at"]))[2]) < s["floor_mm"] - 1e-3:
                continue
            tried.add((i, "other side", *np.round(c["spot"])))
            q, n = P.cover["views"][P.order[i]].points(np.array(c["spot"])[None], np.array(c["normal"])[None])
            t = next((t for t in sorted(_mills(P.crib), key=lambda t: (t["name"] not in P.ids, -t["d"], t["kind"] != "flat", t["flute_len"])) if P.cover["views"][P.order[i]].over(q, n, _tool(t))[0] <= 1e-3), None)
            if t is None:
                continue
            upright = t["kind"] == "flat" and abs(float(np.dot(c["normal"], s["up"]))) < 1e-3
            s["ops"].append({**({"op": "waterline", "tool": P.id(t), "stepdown": _deep(t)} if upright else {"op": "finish", "tool": P.id(t), "scallop": P.opts["scallop"]}), "region": {"box": _box_in(p, c["box"], t["d"] + 0.5)}})
            new = True
            break
    return new


def _box_in(pose, box, grow):
    q = pose.to_setup(S3.corners(np.array(box)))[:, :2]
    return [round(float(v), 3) for v in (*(q.min(0) - grow), *(q.max(0) + grow))]


def explain(res):
    """plain lines: what passes, or what is left, where, why and what it would take"""
    if res["result"] == "pass":
        n = len(res["job"]["setups"])
        return [f"passes in {n} setup{'s' * (n > 1)} with {len(res['tools'])} tools (simulation only)"]
    out = []
    for c in sorted(res["causes"], key=lambda c: -c["depth_mm"]):
        t = c.get("text") or "feature at (%.2f, %.2f, %.2f): " % tuple(c["at"]) + (
            f"{c['tool']['name']} gets there from setup {c['setup'] + 1}, the planner did not" if c["setup"] is not None else
            f"{c['tool']['name']} gets there from ({', '.join(f'{v:.2f}' for v in c['up'])}), which is not among the setups")
        out.append(f"{t} [{c['cause']}; {'at least ' * (res['report'] is None)}{c['depth_mm']:.3f} mm left]")
    if res["report"] is None:
        out.append("no program was tried: what is out of reach settles it")
    more = 0 if res["report"] is None else res["report"]["finished_part"]["leftover"]["count"] - len(res["causes"])
    return [f"{res['result']}:"] + [f"check failed: {k}" for k in res["failed_checks"]] + out + ([f"and {more} more places"] if more > 0 else [])


# ---------------------------------------------------------------- verb

KEYS = {"mesh", "controller", "stock", "crib", "sim", "step_tol_mm", "rounds", "trial", "stepdown_share"}


def cam3d_auto(job, out, log, **opts):
    """verb: mesh or STEP alone -> setups, tools and ops chosen by reach, machine code, and the plan as a cam3d job; replayed, judged and repaired. Result: pass, impossible (each feature that no cutter of the crib gets at, with the size or reach it needs) or fail; only pass is ok (simulation only, nothing run on a machine)"""
    import json
    import os
    from . import cam_posts as posts
    from ..core.jobs import BadJob
    bad = sorted(k for k in set(job) - KEYS if not k.startswith("_"))
    if bad:
        raise BadJob(f"cam3d_auto takes {sorted(KEYS)}; not {bad}")
    if not isinstance(job.get("mesh"), str):
        raise BadJob('cam3d_auto: give "mesh", an STL or STEP file')
    path, cid, crib = os.path.join(job.get("_dir", "."), job["mesh"]), job.get("controller", "linuxcnc"), job.get("crib")
    if cid not in posts.CONTROLLERS:
        raise BadJob(f"cam3d_auto: unknown controller {cid}; have {sorted(posts.CONTROLLERS)}")
    if crib is not None:
        if not isinstance(crib, list) or not all(isinstance(t, dict) and t.get("kind") in ("flat", "ball", "drill") and float(t.get("d", 0)) > 0 for t in crib):
            raise BadJob('cam3d_auto: crib is a list of tools as in a cam3d job, each with d and kind "flat", "ball" or "drill"')
        if not any(t["kind"] == "flat" for t in crib):
            raise BadJob("cam3d_auto: the crib needs at least one flat cutter, to rough with")
        crib = [{"flute_len": 2.5 * t["d"], "shank_d": t["d"], "holder": [], **({"point_deg": 118.0} if t["kind"] == "drill" else {}), **{k: v for k, v in t.items() if k != "id"}} for t in crib]
    share = float(job.get("stepdown_share", 1.0))                    # of this planner's own depth per pass, for metals harder than aluminium
    if not 0 < share <= 1:
        raise BadJob(f"cam3d_auto: stepdown_share is over 0 and at most 1, got {share}")
    os.makedirs(out, exist_ok=True)
    res = solve(path, out, crib, cid, job.get("stock"), job.get("sim"), rounds=int(job.get("rounds", 4)), log=log, trial=bool(job.get("trial", False)), step_tol_mm=float(job.get("step_tol_mm", 0.005)), stepdown=share)
    rep, lines = res["report"], explain(res)
    outs = dict(rep["outputs"]) if rep else {}
    plan = {**res["job"], "mesh": os.path.relpath(path, out)}        # runs from where it lies: phlasma cad cam3d cam3d_job.json
    if job.get("crib") is not None:
        plan["assumed_inputs"] = "tools as given in the job; nothing holds the part in this model"
    no = [{k: v for k, v in c.items() if k in ("cause", "at", "text", "needs_d_mm", "needs_reach_mm", "smallest_in_crib_mm", "depth_mm")} for c in res["causes"] if not c["possible"]]
    full = {"note": NOTE, "result": res["result"], "text": lines, "impossible": no, "left_by_the_planner": [c["at"] for c in res["causes"] if c["possible"]],
            "program_tried": rep is not None, "rounds": res["rounds"], "setups": [s["up"] for s in res["job"]["setups"]], "tools": res["tools"], "assumed_inputs": plan["assumed_inputs"]}
    for k, name, x in (("job", "cam3d_job.json", plan), ("auto_report", "cam3d_auto_report.json", full)):
        outs[k] = os.path.join(out, name)
        with open(outs[k], "w") as f:
            json.dump(x, f, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o))
    checks = {"every_feature_has_a_cutter": {"pass": not no, "features": [c["text"] for c in no]}, **(rep["checks"] if rep else {}), "result": {"pass": res["result"] == "pass", "value": res["result"]}}
    return {"outputs": outs, "checks": checks, "metrics": {"result": res["result"], "setups": len(res["job"]["setups"]), "tools": len(res["tools"]), "repairs": max(0, len(res["rounds"]) - 1), "note": NOTE}}
