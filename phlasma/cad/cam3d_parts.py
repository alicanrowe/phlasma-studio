"""What cam3d needs for real parts: STEP in, holes found and drilled, drill points judged, a part cut from two sides, deviations inside tolerance, and the
list of corners no cutter in the job can make. Simulation only, nothing cut (cam3d_core.NOTE).

Two sides. After setup 1 every pixel column holds material from the underside of the block up to the height left. Turned over by exactly 180 deg the same
column is one interval [b, top], so two height maps describe the part without loss, as long as it has no hole or slot from the side: hidden_area() finds
those faces. A column is empty once setup 2 has cut down to b.

Drill points. The judge (cam_sim3d) models a drill as a flat cylinder at the depth of its tip. That removes more than a drill does, so gouges and
collisions are judged on it, and the stock is then put right: final stock = min(what the other tools leave, cone of every drilling stroke). Limits: the
cone that a drill leaves in a blind hole is not there for the tools that come after it (their rapids are not tested against it); lips, web and wander
are not modelled."""
from __future__ import annotations

import dataclasses
import math
import os

import numpy as np

from ..core.jobs import BadJob
from . import cam as C, cam_finish as F, cam_sim3d as J

FILM = 2e-3                                                          # mm: a column thinner than this is called cut through (G-code is rounded to 1e-4)


# ---------------------------------------------------------------- STEP

def load_step(path, tol, ang=0.1):
    """STEP solid -> trimesh within tol mm of the true surface, ang: largest turn between facets (rad). The mesher keeps its tolerance along the rims of a
    cylinder but joins them with diagonals over two steps, which lie four times as deep. So the result is measured (centre and edge middles of the 150 longest
    facets, to the STEP surface) and meshed again finer until it holds; the number is in metadata["step_measured_mm"]."""
    import trimesh
    try:
        from build123d import import_step
    except ImportError:
        raise BadJob("cam3d: STEP input needs build123d (pip install build123d); or export an STL") from None
    s = import_step(path)
    if not s.solids():
        raise BadJob(f"cam3d: {os.path.basename(path)} holds no solid")
    for part in (4, 8, 16, 32):
        v, t = import_step(path).tessellate(tol / part, ang)         # a fresh shape: a mesh once made is kept by the shape
        m = trimesh.Trimesh(np.array([(p.X, p.Y, p.Z) for p in v]), np.array(t), process=True)
        m.update_faces(m.nondegenerate_faces(height=None))          # the apex of a cone comes with a facet of no area
        e = np.linalg.norm(m.triangles - np.roll(m.triangles, 1, axis=1), axis=2).max(1)
        flat = np.zeros(len(m.faces), bool)
        for g in m.facets:                                          # a plane has no chord error: do not spend the samples there
            flat[g] = len(g) > 2
        q = m.triangles[np.argsort(np.where(flat, -1.0, e))[::-1][:150]]
        off = _off_surface(np.concatenate([q.mean(1), *(0.5 * (q[:, k] + q[:, k - 1]) for k in range(3))]), s.faces())
        if off <= tol:
            m.metadata["step_measured_mm"] = off
            return m
    raise BadJob(f"cam3d: the facets of {os.path.basename(path)} stay {off:.4f} mm off its surface, over step_tol_mm {tol}")


def _off_surface(pts, faces):
    """largest distance from any point to the nearest face"""
    from build123d import Compound, Vertex
    c = Compound(faces)                                             # faces, not the solid: inside it the distance would be 0
    return max(float(c.distance_to(Vertex(*p))) for p in pts.tolist())


# ---------------------------------------------------------------- holes

def find_holes(mesh, tol=0.01, max_turn_deg=25.0):
    """Vertical round holes of a mesh: runs of vertical facets joined at less than max_turn_deg whose corners lie on one circle within tol, go all the way
    round and face the axis. -> [{"x", "y", "d", "z_top", "z_bottom", "through", "open_above"}] by size, place. A counterbored hole gives one entry per
    diameter. through: nothing of the part on the axis, seen from +Z; open_above: a cutter of this size gets in from +Z."""
    import trimesh
    n, tri = mesh.face_normals, mesh.triangles
    wall = np.abs(n[:, 2]) < 2e-3
    adj = mesh.face_adjacency[(mesh.face_adjacency_angles < math.radians(max_turn_deg)) & wall[mesh.face_adjacency].all(1)]
    out, ix = [], None
    for g in trimesh.graph.connected_components(adj, nodes=np.flatnonzero(wall), min_len=6):
        P = tri[g].reshape(-1, 3)
        q = P[:, :2] - P[:, :2].mean(0)
        s, *_ = np.linalg.lstsq(np.column_stack([2 * q, np.ones(len(q))]), (q ** 2).sum(1), rcond=None)
        r = math.sqrt(max(s[2] + s[0] ** 2 + s[1] ** 2, 0.0))
        rel = q - s[:2]
        if r < 0.05 or np.abs(np.hypot(*rel.T) - r).max() > tol:
            continue
        a = np.sort(np.arctan2(rel[:, 1], rel[:, 0]))
        if np.diff(np.r_[a, a[0] + 2 * math.pi]).max() > 2 * math.radians(max_turn_deg):
            continue                                                # a fillet or a slot end
        mid = tri[g].mean(1)[:, :2] - P[:, :2].mean(0) - s[:2]
        if ((mid * n[g][:, :2]).sum(1) > 0).any():
            continue                                                # a boss
        c = s[:2] + P[:, :2].mean(0)
        ix = ix or F.Mesh(tri)
        floor = float(mesh.bounds[0][2]) - 1.0
        under = float(F.Surface(ix, _probe(1e-3), z_floor=floor).z([c])[0])           # on the axis: a drill point goes down to here
        clear = float(F.Surface(ix, _probe(0.9 * r), z_floor=floor).z([c])[0])
        out.append({"x": round(float(c[0]), 5), "y": round(float(c[1]), 5), "d": round(2 * r, 4), "z_top": round(float(P[:, 2].max()), 4),
                    "z_bottom": round(float(P[:, 2].min()), 4), "through": under <= floor + 1e-6, "z_axis": None if under <= floor + 1e-6 else round(under, 4),
                    "open_above": clear < float(P[:, 2].max()) - 1e-4})
    return sorted(out, key=lambda h: (h["d"], h["x"], h["y"]))


def _probe(r):
    from .cam3d_core import Tool3
    return Tool3(0, 2 * r, 1, "flat")


def drill_op(prog, tool, op, point_deg, mesh, stock_top, box_bottom):
    """plan one {"op": "drill"}: holes "auto" (every hole open from above whose diameter is the drill's within match_mm) or [[x, y], ...]; z: depth of the
    tip for all of them, default: blind holes to their bottom on the axis, through holes until the full diameter is breakthrough_mm out of the block"""
    bad = sorted(set(op) - {"op", "tool", "holes", "z", "peck", "r_plane", "match_mm", "breakthrough_mm", "tag"})
    if bad:
        raise BadJob(f"cam3d: op drill does not take {bad}; it takes holes, z, peck, r_plane, match_mm, breakthrough_mm, tag")
    if tool.kind != "drill":
        raise BadJob(f"cam3d: op drill needs a tool of kind drill, tool {tool.id} is {tool.kind}")
    if not tool.feed() > 0:
        raise BadJob(f"cam3d: drill {tool.id} needs fn_mm (feed per turn) and vc_m_min or max_rpm")
    point = 0.0 if point_deg >= 180 else tool.r / math.tan(math.radians(0.5 * point_deg))
    found = find_holes(mesh)
    want = op.get("holes", "auto")
    m = float(op.get("match_mm", 0.05))
    if want == "auto":
        H = [h for h in found if h["open_above"] and abs(h["d"] - tool.d) <= m]
        if not H:
            raise BadJob(f"cam3d: no open vertical hole of diameter {tool.d} +- {m} mm; found {sorted({h['d'] for h in found if h['open_above']})}")
    else:
        H = []
        for x, y in want:
            near = [h for h in found if math.dist((h["x"], h["y"]), (x, y)) < 0.05 and h["open_above"]]
            if not near and "z" not in op:
                raise BadJob(f"cam3d: no open vertical hole at {x}, {y}: give z to drill there anyway")
            H.append({"x": float(x), "y": float(y), **({k: near[0][k] for k in ("through", "z_axis")} if near else {"through": False, "z_axis": None})})
    by = {}
    for h in H:
        z = float(op["z"]) if "z" in op else box_bottom - point - float(op.get("breakthrough_mm", 0.2)) if h["through"] else h["z_axis"]
        by.setdefault(round(z, 4), []).append((h["x"], h["y"]))
    for z, pts in sorted(by.items(), reverse=True):
        left, at = list(dict.fromkeys(pts)), prog.pos[:2]
        order = []
        while left:                                                 # nearest next
            at = min(left, key=lambda p: math.dist(p, at))
            left.remove(at)
            order.append(at)
        C.drill(prog, tool, order, z, z_top=stock_top, peck=op.get("peck"), r_plane=float(op.get("r_plane", 1.0)), tag=op.get("tag", "drill"))
    return {"holes": sum(map(len, by.values())), "tip_z": sorted(by), "point_deg": point_deg, "point_length_mm": round(point, 4),
            "tip_below_block_mm": round(max(0.0, box_bottom - min(by)), 4)}


def true_points(sim, moves, tools, points, stock, px, bottom):
    """Sim3 with the cones of the drill points in the stock (see the module text). moves: the program the sim was made from; points: {tool id: degrees}"""
    idx = [i for i, m in enumerate(moves) if m.get("tool") not in points]
    used = {m.get("tool") for m in moves}
    sim.notes = [n for n in sim.notes if "drill point modelled flat" not in n or int(n.split(":")[0][1:]) in used]
    if len(idx) == len(moves):
        return sim
    rest = J.simulate3([moves[i] for i in idx], tools, stock, px=px, bottom=bottom)
    h = rest.hf.z.copy()
    last = np.where(rest.last >= 0, np.array(idx + [-1])[rest.last], -1)
    hf, top = sim.hf, float(sim.stock.z.max())
    for i, m in enumerate(moves):
        if m.get("tool") not in points or m["type"] == "rapid":
            continue
        s, e, t = m["start"], m["end"], tools[m["tool"]]
        if m["type"] == "arc" or math.dist(s[:2], e[:2]) > 1e-6:
            if min(s[2], e[2]) < top:
                sim.errors.append(f"line {m.get('line')}: drill T{t.id} cuts sideways")
            continue
        i0, i1 = np.searchsorted(hf.xc, [e[0] - t.r, e[0] + t.r])
        j0, j1 = np.searchsorted(hf.yc, [e[1] - t.r, e[1] + t.r])
        rho = np.hypot(hf.xc[i0:i1][None] - e[0], hf.yc[j0:j1][:, None] - e[1])
        z = np.maximum(min(s[2], e[2]) + (0.0 if points[t.id] >= 180 else rho / math.tan(math.radians(0.5 * points[t.id]))), bottom)
        w = h[j0:j1, i0:i1]
        cut = (rho <= t.r) & (z < w)
        w[cut] = z[cut]
        last[j0:j1, i0:i1][cut] = i
    sim.notes = [f"{n.split(':')[0]}: drill point {points[int(n.split(':')[0][1:])]} deg, its cone is in the stock that is compared with the part; collisions were "
                 "tested with a flat end at the tip's depth" if "drill point modelled flat" in n else n for n in sim.notes]
    return dataclasses.replace(sim, hf=hf.like(h), last=last)


# ---------------------------------------------------------------- deviations and corners

def target_of(tri, grid, floor):
    """The judge's target plus the wall facets it drops. cam_sim3d.as_target keeps facets with nz > -1e-6 and calls nz < -1e-3 an undercut; facets between are
    in neither. Triangulated cylinders (STEP, also STL in single precision) have every second wall facet tilted down by about 1e-4, so stock beside such a
    wall was measured to the next facet round the corner: too far, never too near. They are part of the surface, so they go back in."""
    tg = J.as_target(tri, grid, floor)
    t = np.ascontiguousarray(tri, dtype=float)
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    ln = np.linalg.norm(n, axis=1)
    k = (ln > 1e-14) & (n[:, 2] <= -1e-6 * ln) & (n[:, 2] >= -1e-3 * ln)
    return dataclasses.replace(tg, tri=np.concatenate([tg.tri, t[k]])) if k.any() else tg


def add_deviation(sim, v):
    """signed distance to the target for every pixel, in tolerance or not: put into v["_maps"]["signed"] (for deviation_png) and returned as numbers"""
    dev = sim.hf.z - sim.target.T
    S = np.zeros(dev.shape)
    c = np.abs(dev) > 1e-7
    out = {"measured": "at pixel centres, 3D distance to the nearest facet; below the surface is negative", "pixels": int(dev.size)}
    if c.any():
        X, Y = np.meshgrid(sim.hf.xc, sim.hf.yc)
        S[c] = np.sign(dev[c]) * J._Near(sim.target, sim.hf)(np.stack([X[c], Y[c], sim.hf.z[c]], 1), np.abs(dev[c]))[0]
    v["_maps"]["signed"] = S
    T, E = sim.target.T, np.zeros(S.shape, bool)                     # steps of the part, so that a picture without any deviation still shows what was compared
    E[:, 1:] |= np.abs(np.diff(T, axis=1)) > 3 * sim.hf.px
    E[1:] |= np.abs(np.diff(T, axis=0)) > 3 * sim.hf.px
    v["_maps"]["edges"] = E
    for k, name, w in ((np.argmin(S), "worst_below", -1), (np.argmax(S), "worst_above", 1)):
        j, i = np.unravel_index(int(k), S.shape)
        out[name + "_mm"] = round(max(0.0, w * float(S[j, i])), 5)
        out[name + "_at"] = [round(float(q), 3) for q in (sim.hf.xc[i], sim.hf.yc[j], sim.hf.z[j, i])]
    out["rms_mm"] = round(float(np.sqrt((S ** 2).mean())), 5)
    return out


def corner_radius(T, px, j, i, rmax, tol=0.02):
    """radius of the largest cutter, seen from above, that covers pixel (j, i) at the target's height there and stays out of everything higher; to about a pixel"""
    from scipy.ndimage import distance_transform_edt
    n = int(math.ceil(2 * rmax / px)) + 2
    W = np.pad(T, n, constant_values=-np.inf)[j:j + 2 * n + 1, i:i + 2 * n + 1]
    D = (distance_transform_edt(W <= T[j, i] + tol) - 0.5) * px if (W > T[j, i] + tol).any() else np.full(W.shape, np.inf)
    g = np.arange(-n, n + 1) * px
    ok = np.hypot(*np.meshgrid(g, g)) <= D
    return float(min(D[ok].max(initial=0.0), rmax))


def unreachable_corners(sim, v, most=40):
    """every island of stock that no tool of the job can take: where, how deep, and the cutter radius that would fit, worst first"""
    from scipy.ndimage import label
    m = v["_maps"]
    D = np.abs(m.get("signed", m["dist"]))                           # "dist" stops counting at a few tolerances
    lab, n = label(m["stuck"], np.ones((3, 3)))
    mills = [t for t in sim.tools.values() if t.kind != "drill"]
    small = min((t.r for t in mills), default=0.0)
    big = max([t.r for t in mills] + [1.0])
    out = []
    size = np.bincount(lab.ravel(), minlength=n + 1)
    depth = np.zeros(n + 1)
    np.maximum.at(depth, lab.ravel(), D.ravel())
    for k in (np.argsort(-depth[1:]) + 1)[:most]:
        J_, I_ = np.nonzero(lab == k)
        w = int(np.argmax(D[J_, I_]))
        j, i = int(J_[w]), int(I_[w])
        pick = np.unique(np.linspace(0, len(J_) - 1, 12).astype(int))
        r = min(corner_radius(sim.target.T, sim.hf.px, int(J_[q]), int(I_[q]), 1.5 * big) for q in {*pick.tolist(), w})
        fits = r >= small - sim.hf.px
        out.append({"at": [round(float(sim.hf.xc[i]), 3), round(float(sim.hf.yc[j]), 3)], "z_part": round(float(sim.target.T[j, i]), 3),
                    "z_stock_left": round(float(sim.hf.z[j, i]), 3), "left_mm": round(float(depth[k]), 4), "area_mm2": round(float(size[k]) * sim.hf.px ** 2, 3),
                    "largest_cutter_radius_mm": round(max(r, 0.0), 2), "smallest_cutter_in_job_mm": small,
                    "why": "a cutter this small fits from above: its nose radius, shank or holder is in the way" if fits else
                           "the corner or gap is narrower than the smallest cutter"})
    return {"islands": n, "listed": len(out), "radius_accuracy_mm": sim.hf.px, "corners": out}


# ---------------------------------------------------------------- two sides

def hidden_area(mesh, sims, flip, seg=1.0):
    """(mm^2, worst point) of facets that neither setup sees: not facing up, or under other material, both ways. mesh: pose of setup 1; sims: both replays"""
    import trimesh
    from scipy.ndimage import minimum_filter
    v, f = trimesh.remesh.subdivide_to_size(mesh.vertices, mesh.faces, seg, max_iter=12)
    t = v[f]
    nrm = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    a = 0.5 * np.linalg.norm(nrm, axis=1)
    t, nrm, a = t[a > 1e-12], nrm[a > 1e-12], a[a > 1e-12]
    n, c = nrm / (2 * a[:, None]), t.mean(1)
    seen = np.abs(n[:, 2]) <= 1e-3                                  # walls: judged by whether the columns beside them are empty
    for k, sim in enumerate(sims):
        p, m = (flip_points(c, flip, mesh), flip_points(n, flip)) if k else (c, n)
        hf = sim.hf
        low = minimum_filter(sim.target.T, 3)
        i = np.clip(((p[:, 0] - hf.x0) / hf.px).astype(int), 0, low.shape[1] - 1)
        j = np.clip(((p[:, 1] - hf.y0) / hf.px).astype(int), 0, low.shape[0] - 1)
        slope = np.hypot(m[:, 0], m[:, 1]) / np.maximum(np.abs(m[:, 2]), 1e-9)
        seen |= (m[:, 2] > 1e-3) & (p[:, 2] >= low[j, i] - 0.02 - 1.5 * hf.px * slope)
    bad = ~seen
    return float(a[bad].sum()), [round(float(q), 2) for q in c[bad][int(np.argmax(a[bad]))]] if bad.any() else None


def flip_points(P, flip, mesh=None):
    """points (or, without mesh, directions) of setup 1 in the pose of setup 2: 180 deg about X or Y, top of the part back at Z0"""
    s = np.array([1.0, -1, -1]) if flip == "x" else np.array([-1.0, 1, -1])
    return P * s + ([0, 0, mesh.bounds[0][2]] if mesh is not None else 0)


def flip_map(A, flip):
    return A[::-1] if flip == "x" else A[:, ::-1]


def turned_stock(sim, z_part, top, flip):
    """(stock height map of setup 2, underside of every column) from what setup 1 left. z_part: underside of the part in setup 1; top: of the block in setup 2"""
    h = flip_map(sim.hf.z, flip)
    b = z_part - h
    bottom = z_part - float(sim.stock.z.max())
    return sim.hf.like(np.where(h > sim.floor + FILM, top, bottom)), b


def finished(sims, under, mesh, flip):
    """both replays with the stock that is there when the part is done, its volume, and what is still attached round it. A column outside the part is not compared with
    either setup's stop plane once it is empty; one inside the part that is empty counts as cut to the bottom."""
    s1, s2 = sims
    empty2 = (s2.hf.z <= under + FILM) | (s2.hf.z <= s2.floor + FILM)
    out = []
    near = J._Near(target_of(flip_points(mesh.triangles, flip, mesh), s2.stock, s2.floor), s2.hf)
    for k, s in enumerate(sims):
        P = np.full(s.hf.z.shape, -np.inf)
        J._top(np.ascontiguousarray(flip_points(mesh.triangles, flip, mesh) if k else mesh.triangles, dtype=float), s.hf.x0, s.hf.y0, s.hf.px, P)
        void, empty = ~np.isfinite(P), empty2 if k else flip_map(empty2, flip)
        h = np.where(empty, s.floor, s.hf.z)
        h = np.where(void & (empty | (k == 0) | (s.hf.z < s.target.T)), s.target.T, h)
        out.append(dataclasses.replace(s, hf=s.hf.like(h)))
        if k:
            w = void & ~empty
    area, far, at = float(w.sum()) * s2.hf.px ** 2, 0.0, None
    if w.any():
        X, Y = np.meshgrid(s2.hf.xc, s2.hf.yc)
        Z = np.clip(s2.hf.z[w], mesh.bounds[0][2], 0.0)               # sideways distance to the part at the height of the waste
        d = near(np.stack([X[w], Y[w], Z], 1), np.full(int(w.sum()), 1e3))[0]
        k = int(np.argmax(d))
        far, at = float(d[k]), [round(float(X[w][k]), 3), round(float(Y[w][k]), 3)]
    vol = float((s2.hf.z - np.maximum(under, s2.floor))[~empty2].sum()) * s2.hf.px ** 2
    return out, vol, {"area_mm2": round(area, 3), "farthest_from_part_mm": round(far, 4), "at_in_setup_2": at}
