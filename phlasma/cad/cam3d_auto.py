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

from . import cam3d_parts as Q, cam_finish as F
from .cam3d_core import NOTE, Tool3, height_field, cl_surface

HOLDER_D, HOLDER_L = 28.0, 40.0                                      # assumed: a slim ER collet nut / shrink holder
CRIB_NOTE = "crib is assumed, not a maker's catalogue: diameters, flute and neck lengths, shanks, holder, speeds and chip loads"


# ---------------------------------------------------------------- crib

def default_crib():
    """[tool dict]: flats and balls 0.5..16 mm in a short (flutes 2.5 d) and a long-neck version (flutes 1.5 d, neck 0.94 d up to 6 d, 8 d under 3 mm), drills
    1..13 mm by 0.1, point 118 deg, flutes 10 d. All lengths are assumed round numbers that keep L/D where such tools are sold, not read from a catalogue."""
    out = []
    for kind, sizes in (("flat", (0.5, 0.8, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 16.0)), ("ball", (0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 10.0, 12.0))):
        for d in sizes:
            sh = 4.0 if d < 3 else max(d, 6.0) if d != 3 else 3.0
            com = {"d": d, "flutes": 2 if kind == "ball" or d < 3 else 3, "kind": kind, "vc_m_min": 200.0, "fz_mm": round(0.008 * d, 4) if d < 6 else 0.05, "max_rpm": 24000.0}
            fl = round(2.5 * d, 2)
            stick = max(fl + 3.0, 15.0)
            out.append({**com, "flute_len": fl, "shank_d": d, "holder": [[fl + 0.5 * (sh - d), stick, sh], [stick, stick + HOLDER_L, HOLDER_D]] if sh > d else
                        [[stick, stick + HOLDER_L, HOLDER_D]], "name": f"{kind} {d:g}"})
            neck = round((8 if d < 3 else 6) * d, 2)
            stick = max(neck + 3.0, 15.0)
            out.append({**com, "flute_len": round(1.5 * d, 2), "shank_d": round(0.94 * d, 3), "fz_mm": round(0.7 * com["fz_mm"], 4),
                        "holder": ([[neck, stick, sh]] if sh > d or neck < stick else []) + [[stick, stick + HOLDER_L, HOLDER_D]], "name": f"{kind} {d:g} long neck"})
    for k in range(10, 131):
        d = k / 10
        out.append({"d": d, "flutes": 2, "kind": "drill", "point_deg": 118.0, "vc_m_min": 60.0, "fn_mm": round(0.02 * d, 3), "max_rpm": 18000.0, "flute_len": 10.0 * d,
                    "holder": [[10.0 * d + 3, 10.0 * d + 3 + HOLDER_L, HOLDER_D]], "name": f"drill {d:g}"})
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
    """rotation (3x3) to the frame a machinist would square the blank to: Z along the heaviest plane normal or cylinder axis, X along the heaviest at right angles to it"""
    c = [(n, a) for n, a in planes(mesh)] + [(n, 2 * a) for n, a in round_axes(mesh)]
    if not c or abs(max(c, key=lambda q: q[1])[0]).max() > 1 - 1e-7 and not [1 for n, _ in c if abs(n).max() < 1 - 1e-7]:
        return np.eye(3)
    D = np.array([n for n, _ in c])
    w = np.array([a for _, a in c])
    s = (np.abs(D @ D.T) > 1 - 1e-5) @ w
    z = D[int(np.argmax(s))]
    p = np.abs(D @ z) < 1e-4
    x = D[int(np.argmax(np.where(p, s, -1)))] if p.any() else None
    # already square to the axes: leave it
    if abs(z).max() > 1 - 1e-7 and (x is None or abs(x).max() > 1 - 1e-7):
        return np.eye(3)
    if x is None:
        x = rot_to_z(z)[0]
    x = x - z * (x @ z)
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

def samples(mesh, lim, n=2500, seed=0):
    """-> dict(q (m, 3) points lim off the surface, n normals, w areas, edge flags). Edge samples stand lim off both faces of a concave edge"""
    import trimesh
    g = np.random.default_rng(seed)
    A, N, T = mesh.area_faces, mesh.face_normals, mesh.triangles
    ok = mesh.face_adjacency[mesh.face_adjacency_angles < math.radians(20)]
    lab = trimesh.graph.connected_component_labels(ok, node_count=len(A))
    area = np.bincount(lab, A)
    cnt = np.ceil(np.maximum(n * area / area.sum(), min(40, 4 * n / len(area)) * (area > 1e-4))).astype(int)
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
    E, EN = [], []
    a, b = (mesh.vertices[mesh.face_adjacency_edges[k, i]] for i in (0, 1))
    n1, n2 = (N[mesh.face_adjacency[k, i]] for i in (0, 1))
    off = (n1 + n2) / np.maximum(1 + (n1 * n2).sum(1), 0.05)[:, None]
    L = np.linalg.norm(b - a, axis=1)
    step = max(0.5, L.sum() / 1500)
    acc = 0.0
    for i in np.argsort(-L, kind="stable"):
        if L[i] < 0.3:                                              # short pieces of a curved edge: one every `step`
            acc += L[i]
            if acc < step:
                continue
            acc, t = 0.0, [0.5]
        else:
            e = min(lim / L[i], 0.5)
            t = np.r_[e, np.linspace(0, 1, 2 + int(L[i] / step))[1:-1], 1 - e]
        for s in t:
            E.append(a[i] + s * (b[i] - a[i]) + lim * off[i])
            EN.append(off[i] / np.linalg.norm(off[i]))
    q = P + lim * nn
    out = {"q": np.vstack([q, np.reshape(E, (-1, 3))]), "n": np.vstack([nn, np.reshape(EN, (-1, 3))]), "w": np.r_[w, np.zeros(len(E))],
           "edge": np.r_[np.zeros(len(q), bool), np.ones(len(E), bool)]}
    return out


class View:
    """the part turned so that direction `up` is +Z, its triangles indexed for the drop-cutter; tests reach"""

    def __init__(self, mesh, up):
        self.up, self.R = np.asarray(up, float), rot_to_z(up)
        self.tri = mesh.triangles @ self.R.T
        self.mesh = F.Mesh(self.tri)
        self.top, self.bot = float(self.tri[..., 2].max()), float(self.tri[..., 2].min())
        self._s = {}

    def _surf(self, r, rc):
        k = (round(r, 5), round(rc, 5))
        if k not in self._s:
            self._s[k] = F.Surface(self.mesh, Tool3(0, 2 * r, 1, "flat" if rc == 0 else "ball" if rc >= r - 1e-9 else "bull", corner_r=rc), z_floor=self.bot - 1000)
        return self._s[k]

    def tip(self, c, tool, bodies=True):
        """lowest tip height at centres c (n, 2) with cutter, shank and holder out of the part"""
        z = self._surf(tool.r, tool.corner_r).z(c)
        if bodies:
            for zl, r, _ in tool.body():
                if zl < self.top - self.bot and (r > tool.r + 1e-9):   # a neck as thin as the cutter or thinner goes where the cutter went
                    z = np.maximum(z, self._surf(r, 0.0).z(c) - zl)
        return z

    def over(self, q, n, tool, bodies=True, hard=True, good=1e-3):
        """height (m,) by which the lowest sweep of the tool over points q (m, 3), setup frame, stays above them: <= 0 = reached. hard: ring and pattern search"""
        if not len(q):
            return np.zeros(0)
        r, rc = tool.r, tool.corner_r
        h = np.hypot(n[:, 0], n[:, 1])
        d = n[:, :2] / np.maximum(h, 1e-9)[:, None] * (h > 1e-6)[:, None]
        lim = 1e-3
        c = q[:, :2] + d * (max(r - rc, 0) - (lim if rc < r - 1e-9 else 0)) + rc * 0.999 * n[:, :2]

        def val(q, c):
            return self.tip(c, tool, bodies) + np.where((p := np.hypot(*(c - q[:, :2]).T)) <= r, tool.profile(np.minimum(p, r)), 1e6) - q[:, 2]
        best, at = val(q, c), c.copy()
        if not hard:
            return best
        th = np.arange(12) * math.pi / 6
        ring = np.array([[0.0, 0.0]] + [[f * r * math.cos(t), f * r * math.sin(t)] for f in (0.97, 0.5) for t in th])
        k = np.flatnonzero(best > good)
        if not len(k):
            return best
        cc = (q[k, None, :2] + ring[None]).reshape(-1, 2)
        V = val(np.repeat(q[k], len(ring), 0), cc).reshape(len(k), -1)
        j = V.argmin(1)
        b = V[np.arange(len(k)), j]
        m = b < best[k]
        best[k[m]], at[k[m]] = b[m], cc.reshape(len(k), -1, 2)[m, j[m]]
        s, star = 0.25 * r, np.array([[math.cos(t), math.sin(t)] for t in np.arange(8) * math.pi / 4])
        while s > 0.002 and len(k := np.flatnonzero(best > good)):
            cc = (at[k, None] + s * star[None]).reshape(-1, 2)
            V = val(np.repeat(q[k], 8, 0), cc).reshape(len(k), -1)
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
        L = max([z for z, r, _ in _tool(t).body() if r > 0.5 * t["d"] + 1e-9] or [0])
        if k not in best or L > best[k][0]:
            best[k] = (L, t)
    first = {6.0: 0, 3.0: 1, 10.0: 2, 2.0: 3, 1.0: 4, 16.0: 5}
    return [t for _, t in sorted(best.values(), key=lambda q: (first.get(q[1]["d"], 9), q[1]["kind"] == "ball", q[1]["d"]))]


def reach_any(view, q, n, tools, good=1e-3, want=None):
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
            o = view.over(q[todo], n[todo], _tool(t), hard=hard, good=good) <= good
            out[todo[o]] = i
            todo = todo[~o]
    return out


def cover(mesh, crib, S, free, log=None):
    """-> dict(views, reach (directions, samples) bool, chosen [index], hidden (samples) bool no direction and cutter of the crib gets). Greedy on area plus edge
    samples; then every choice is dropped again that the others make up for; ties go to the direction with the larger resting face"""
    tools, drills = _by_reach(crib), [t for t in crib if t["kind"] == "drill"]
    views, reach, holes = [], [], []
    need = ~free

    def look(D):
        for u in D:
            v = View(mesh, u)
            r = np.zeros(len(need), bool)
            h = setup_holes(mesh, v)
            q, _ = v.points(S["q"], S["n"])
            d, _ = drill_cover(v, h, drills, q, 0.05)
            r[need] = reach_any(v, S["q"][need], S["n"][need], tools)[...] >= 0
            views.append(v)
            holes.append(h)
            reach.append(r | d & need)
    slack = max(2, int(0.0007 * need.sum()))                         # one or two odd samples do not buy a setup; if they are real the judge brings them back
    D = directions(mesh)
    pairs = [[D[2 * i], D[2 * i + 1]] for i in range(3)]
    for p in sorted(pairs, key=lambda p: -round(sum(resting(mesh, -u)[0] for u in p))):       # one or two opposite sides are enough for most parts: stop there
        look(p)
        if min((need & ~reach[-1]).sum(), (need & ~reach[-2]).sum(), (need & ~(reach[-1] | reach[-2])).sum()) <= slack:
            break
    else:
        look(D[6:])
        if (need & ~np.any(reach, 0)).any():
            look([u for u in directions(mesh, True) if max(float(u @ v.up) for v in views) < 1 - 1e-6])
    M = np.array(reach)
    rest = np.array([resting(mesh, -v.up)[0] for v in views])
    w = S["w"] + 0.02 * S["w"].sum() / max(len(need), 1)
    left, pick = need & M.any(0), []
    while left.sum() > slack:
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
    return {"views": views, "holes": holes, "reach": M, "pick": pick, "rest": rest, "need": need, "hidden": need & ~M.any(0), "slack": slack}


def resting(mesh, down):
    """(convex area mm2, mm2 touching) of the part on a table in direction `down`"""
    from shapely.geometry import MultiPoint
    R = rot_to_z(-np.asarray(down))
    t = mesh.triangles @ R.T
    low = t[..., 2].min()
    k = t[..., 2].max(1) < low + 0.01
    return (float(MultiPoint(t[k][..., :2].reshape(-1, 2)).convex_hull.area), float(mesh.area_faces[k].sum())) if k.any() else (0.0, 0.0)


def order(mesh, C, stock):
    """order of the chosen setups in which the worst resting face is largest. A setup rests on the blank's face as long as no earlier one has cut from that side, then
    on what the part offers there. Later: the setup that makes most of the part first, so that the last one only opens the back"""
    e = mesh.extents + [2 * stock["margin_mm"], 2 * stock["margin_mm"], stock["top_mm"] + stock["bottom_mm"]]
    up = [C["views"][k].up for k in C["pick"]]
    block = [float(np.prod(e) / e[np.argmax(np.abs(u))]) if np.abs(u).max() > 1 - 1e-6 else 0.0 for u in up]
    part = [resting(mesh, -u)[0] for u in up]
    made = [float(C["reach"][k].sum()) for k in C["pick"]]
    best = None
    for p in itertools.permutations(range(len(up))) if len(up) < 7 else [range(len(up))]:
        f = []
        for i, k in enumerate(p):
            cut = any(up[j] @ up[k] < -0.5 for j in p[:i])
            f.append(part[k] if cut else max(block[k], part[k]))
        s = (round(min(f)), *[round(made[k]) for k in p])
        if best is None or s > best[0]:
            best = (s, p, f)
    return [C["pick"][k] for k in best[1]], [round(x, 1) for x in best[2]]
