"""Why stock was left: every patch that the judge (cam_sim3d.verdict) reports gets a cause from one vocabulary, found by geometry, with what would take it away.
Simulation only, nothing cut (cam3d_core.NOTE).

    wall_hidden            faces no setup looks at: turn the part
    sharp_internal_corner  two surfaces meet at zero radius and neither is a level floor: a rotating cutter of any size leaves something there
    tool_too_big           corner radius, slot or nose: no cutter of the job gets there, a smaller (or flat, or ball) one does; the size is given
    too_deep               a cutter of the job fits, its shank or holder would hit the part: the free length needed is given
    drill_point            the cone under a drill
    rest_missing           a cutter of the job fits, shank and holder too, and the program did not go there
    planner_bug            the program cuts into the part, hits something, or is broken

Method. Each pixel over the limit is put to cam_sim3d.fits: branch and bound over the tool centre with the true cutter, shank and holder on the mesh, which finds
a centre or proves there is none (cases open to 0.5 um count as fitting). The size that would fit comes from bisection with the
same test. A sharp corner is an edge of the mesh, concave by more than SHARP degrees: below that it may be a facetted fillet, and is treated as one.
Limits: one tool direction per call; stock in the way is named but not planned round; sizes are nominal (a slot takes a cutter of its own width, no runout or
deflection); a size found is what reaches the tolerance, not what is sensible to buy. What the leftover patch hides between pixel centres stays hidden."""
from __future__ import annotations

import math

import numpy as np

from . import cam_finish as F, cam_sim3d as J
from .cam3d_core import Tool3, height_field

SHARP = 35.0                                                         # degrees between the normals; a fillet of 90 deg with three or more facets stays below
CAUSES = ("wall_hidden", "tool_too_big", "too_deep", "sharp_internal_corner", "drill_point", "rest_missing", "label", "planner_bug")
DMIN = 0.05                                                          # mm: smallest cutter asked about


def sharp_edges(tri, sharp=SHARP):
    """concave edges (n, 2, 3) that no rotating cutter gets into from above, and the angle between the two free sides in degrees (n,). Edges with a level floor on
    one side are left out: the corner of a flat end mill reaches them"""
    import trimesh
    m = trimesh.Trimesh(np.asarray(tri, float).reshape(-1, 3), np.arange(3 * len(tri)).reshape(-1, 3), process=False)
    m.merge_vertices(digits_vertex=6)
    m.update_faces(m.nondegenerate_faces())
    a = np.degrees(m.face_adjacency_angles)
    nz = m.face_normals[m.face_adjacency][:, :, 2]
    k = ~m.face_adjacency_convex & (a > sharp) & (nz < 0.9999).all(1) & (nz > -1e-3).all(1)
    return m.vertices[m.face_adjacency_edges[k]], 180.0 - a[k]


def _seg_dist(P, E):
    """distance from each point (n, 3) to each segment (m, 2, 3)"""
    a, u = E[None, :, 0], (E[:, 1] - E[:, 0])[None]
    t = np.clip(((P[:, None] - a) * u).sum(-1) / np.maximum((u * u).sum(-1), 1e-18), 0, 1)
    return np.linalg.norm(P[:, None] - a - t[..., None] * u, axis=-1)


def largest(mesh, kind, P, h, need, z_floor, dmax, steps=9):
    """diameter of the largest flat or ball cutter (no shank looked at) that brings every point down to its need, 0 = none down to DMIN. Hard points are
    collected: the size is searched on a few and checked on all"""
    def bad(d, k):
        return k[J.fits(mesh, Tool3(0, d, kind=kind), P[k], h[k], need[k], z_floor, bodies=False)[0] != 1]
    every = np.arange(len(P))
    k = np.unique(np.r_[np.argmax(h - need), np.linspace(0, len(P) - 1, 6).astype(int)])
    hi = dmax
    if not len(bad(dmax, every)):
        return dmax
    for _ in range(4):
        lo, up = DMIN, hi
        if len(bad(lo, k)):
            return 0.0
        if len(bad(up, k)):
            for _ in range(steps):
                d = math.sqrt(lo * up)
                lo, up = (lo, d) if len(bad(d, k)) else (d, up)
        else:
            lo = up
        more = bad(lo, every)
        if not len(more):
            return lo
        k, hi = np.unique(np.r_[k, more[:: max(1, len(more) // 6)]]), lo
    return lo


def near_label(mask, r):
    """scipy.ndimage.label, with pixels within about r of each other in one group"""
    from scipy.ndimage import distance_transform_edt, label
    lab, n = label(distance_transform_edt(~mask) <= r if mask.any() else mask, np.ones((3, 3)))
    return lab * mask, n


def _short(mesh, tool, C, z_floor, px):
    """[(part of the tool, its free length now, the length needed)] at the centres C (n, 3) where the cutter alone fits: the centre that asks least"""
    best = None
    for c in C:
        bad = []
        for zl, r, name in tool.body():
            r += px if name == "shank" and r >= tool.r - 0.005 else 0.0
            top = float(F._tip_many(np.ascontiguousarray(c[None, :2]), (r, 0.0, 0.0, z_floor), mesh.ix)[0][0])
            if top - c[2] > zl + 1e-9:
                bad.append((name, zl, top - c[2]))
        over = max((n - z for _, z, n in bad), default=0.0)
        if best is None or over < best[0]:
            best = (over, bad)
    return best[1]


def hidden_faces(mesh, setups=None, px=0.1, floor=None):
    """faces that no setup sees: (area mm^2, worst point (x, y, z) | None). mesh: trimesh or triangles (n, 3, 3), part frame. setups: objects with to_setup(points);
    None = the mesh as it stands, tool from +Z. Seen = facing up and at the top of its column, or upright: walls are judged by the stock beside them"""
    from scipy.ndimage import minimum_filter
    tri = np.asarray(getattr(mesh, "triangles", mesh), float)
    seen = np.zeros(len(tri), bool)
    for s in setups or [None]:
        t = tri if s is None else s.to_setup(tri.reshape(-1, 3)).reshape(-1, 3, 3)
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        a = 0.5 * np.linalg.norm(n, axis=1)
        nz = n[:, 2] / np.maximum(2 * a, 1e-15)
        lo, hi = t.min((0, 1)), t.max((0, 1))
        hf = height_field(t, (lo[0], lo[1], hi[0], hi[1]), max(px, float((hi - lo)[:2].max()) / 3000), lo[2])
        c, low = t.mean(1), minimum_filter(hf.z, 3)                  # the lowest of 3 x 3: a floor facet beside a wall is not under it
        i, j = [np.clip(((c[:, q] - o) / hf.px).astype(int), 0, n_ - 1) for q, o, n_ in ((0, hf.x0, hf.z.shape[1]), (1, hf.y0, hf.z.shape[0]))]
        slope = np.sqrt(np.maximum(1 - nz ** 2, 0)) / np.maximum(np.abs(nz), 1e-9)
        seen |= np.abs(nz) <= 1e-3
        seen |= (nz > 1e-3) & (c[:, 2] >= low[j, i] - 0.02 - 1.5 * hf.px * np.minimum(slope, 1e6))
        if not setups:                                               # one setup: the underside lies on the table
            seen |= (nz < 0) & (t[:, :, 2].max(1) < (lo[2] if floor is None else floor) + 1e-6)
    a = a * ~seen
    return float(a.sum()), (tri.mean(1)[int(np.argmax(a))] if a.sum() > 0 else None)


def causes(target, sim, v, tools=None, setups=None, here=None, detail=False):
    """[{"cause", "where" [x, y, z] part frame, "depth_mm" (distance from the surface at the worst pixel), "area_mm2", "needs" (text), and numbers behind the text}],
    largest area first. target: the part (trimesh or triangles, part frame, for its hidden faces) or None; sim: cam_sim3d.Sim3 with a mesh target; v: verdict(sim)
    with its _maps; tools {id: Tool3}, default the replay's. setups: every setup of the job; here: the one this sim replays (to_part maps the result back).
    "judge_said": the label in v when it disagrees. "pass_missing_too": a tool could take off more than the limit there, though not get it into tolerance. Empty for a part that passes."""
    tools = tools if tools is not None else sim.tools
    tg, hf, px = sim.target, sim.hf, sim.hf.px
    back = here.to_part if here is not None else lambda q: q
    out = []

    def add(cause, pos, depth, area, needs, **kw):
        q = np.asarray(back(np.asarray(pos, float).reshape(1, 3))).reshape(3)
        out.append({"cause": cause, "where": [round(float(x), 3) for x in q], "depth_mm": round(float(depth), 4), "area_mm2": round(float(area), 4), "needs": needs, **kw})
    m = v["_maps"]
    if target is not None:
        a, at = hidden_faces(target, setups, px)
        if a > 1e-3:
            out.append({"cause": "wall_hidden", "where": [round(float(x), 3) for x in at], "depth_mm": None, "area_mm2": round(a, 4),
                        "needs": "another setup: these faces look down or lie under other material in every setup so far"})
    if m["gouge"].any():
        g = v["gouge"]
        add("planner_bug", g["at"], g["depth_mm"], g["area_mm2"], f"the program cuts into the part: move {g['move']}, line {g['line']}")
    ev = {}
    for e in sim.events:
        if e["check"] not in ev or e["depth_mm"] > ev[e["check"]]["depth_mm"]:
            ev[e["check"]] = e
    for c, e in ev.items():
        add("planner_bug", e["pos"], e["depth_mm"], 0.0, f"{c}: move {e['move']}, line {e['line']}, tool {e['tool']}")
    for e in sim.errors[:1]:
        add("planner_bug", [0, 0, 0], 0.0, 0.0, f"program: {e}")
    left = m["left"]
    if not left.any():
        return out
    if tg.sampled:
        raise ValueError("causes need a mesh target")
    JI = np.argwhere(left)
    X, Y = hf.xc[JI[:, 1]], hf.yc[JI[:, 0]]
    P, h, T = np.column_stack([X, Y]), hf.z[left], tg.T[left]
    near, lim = J._Near(tg, hf), float(v["leftover_limit_mm"])
    need = J.tolerated(near, P, T, h, lim, float(v["hidden"]["lateral_band_mm"]))
    depth = near(np.column_stack([P, h]), h - T + 1e-9)[0]
    mesh, floor = F.Mesh(tg.tri), float(tg.T.min())
    n, kind = len(P), np.zeros(len(P), np.int8)                      # 1 rest_missing, 2 drill, 3 too_deep, 4 sharp, 5 too big
    who, C = np.full(n, -1), np.full((n, 3), np.nan)
    mills = [t for t in tools.values() if t.kind != "drill"]
    alone = {}
    for t in mills:                                                  # the whole tool
        k = np.flatnonzero(kind == 0)
        if len(k):
            ok, c = J.fits_or_snug(mesh, t, P[k], h[k], need[k], floor, px, depth[k], lim)
            kind[k[ok]], who[k[ok]], C[k[ok]] = 1, t.id, c[ok]
    part = np.full(n, -1)                                            # no tool gets it into tolerance, but one could take off more than the limit: a pass is missing too
    for t in mills:
        k = np.flatnonzero((kind == 0) & (part < 0) & (h - lim > need))
        if len(k):
            part[k[J.fits(mesh, t, P[k], h[k], h[k] - lim, floor, px)[0] == 1]] = t.id
    for t in mills:                                                  # the cutter alone
        k = np.flatnonzero((kind == 0) | (kind == 3))
        if len(k):
            ok, c = J.fits_or_snug(mesh, t, P[k], h[k], need[k], floor, px, depth[k], lim, bodies=False)
            alone[t.id] = np.full((n, 3), np.nan)
            alone[t.id][k] = c
            kind[k[ok]] = 3
    last = sim.last[left]
    drilled = np.array([q >= 0 and getattr(tools.get(sim.moves[q].get("tool")), "kind", "") == "drill" for q in last])
    kind[(kind == 0) & drilled] = 2
    small = min((t.r for t in mills), default=1.0)
    E, ang = sharp_edges(tg.tri)
    k = np.flatnonzero(kind == 0)
    if len(k) and len(E):                                            # a cutter of radius r touches the two sides r / tan(angle / 2) from the edge
        D = _seg_dist(np.column_stack([P[k], T[k] + np.minimum(h[k] - T[k], lim)]), E)
        kind[k[(D <= small / np.tan(np.radians(ang) / 2) + 1.5 * px).any(1)]] = 4
    kind[kind == 0] = 5
    said = np.where(m["stuck"][left], "unreachable", "reachable")
    dmax = max([2.0 * small] + [t.d for t in mills] + [6.0])
    body = max([r for t in mills for _, r, _ in t.body()] + [small])
    smallest = min(mills, key=lambda t: t.r, default=None)
    K = np.zeros(left.shape, np.int8)
    K[left] = kind
    for c in range(1, 6):
        lab, cnt = near_label(K == c, max(1, int(0.5 * small / px)))
        lab = lab[left]
        for q in range(1, cnt + 1):
            k = np.flatnonzero(lab == q)
            w = k[np.argmax(depth[k])]
            pos, kw = [*P[w], h[w]], {"pixels": len(k)}
            lie = (said[k] == "reachable") != ((c == 1) | (part[k] >= 0))
            if lie.any() and c != 2:                                 # the judge takes a drill for flat
                kw["judge_said"] = f"{said[k][lie][0]} on {int(lie.sum())} of {len(k)} pixels"
            if detail:
                kw["_points"] = (P[k], h[k], need[k])
            if (part[k] >= 0).any():
                kw["pass_missing_too"] = {"tools": sorted({int(i) for i in part[k][part[k] >= 0]}), "area_mm2": round(float((part[k] >= 0).sum()) * px * px, 4)}
            if c == 1:
                ids = sorted({int(i) for i in who[k]})
                at = C[w] if np.isfinite(C[w, 0]) else None
                kw.update(tools=ids, centre=None if at is None else [round(float(x), 4) for x in at], open=bool(np.isnan(C[k, 0]).any()))
                txt = f"tool {who[w]} fits" + ("" if at is None else f" with its tip at X{at[0]:.3f} Y{at[1]:.3f} Z{at[2]:.3f}") + ": send it there"
                if at is not None:
                    b = [nm for zl, r, nm in tools[int(who[w])].body() if F.highest(hf, np.ascontiguousarray(at[None, :2]), r)[0] > at[2] + zl + 1e-6]
                    if b:
                        kw["stock_in_the_way_of"] = b
                        txt += f", after stock in the way of its {' and '.join(sorted(set(b)))} is cleared"
                add("rest_missing", pos, depth[w], len(k) * px * px, txt, **kw)
                continue
            if c == 3:
                opt = []
                for tid, A in alone.items():
                    A = A[k]
                    A = A[np.isfinite(A[:, 0])]
                    if len(A):
                        opt.append((tid, _short(mesh, tools[tid], A[np.unique(np.linspace(0, len(A) - 1, 50).astype(int))], floor, px)))
                tid, bad = min(opt, key=lambda o: max((n_ - z for _, z, n_ in o[1]), default=0.0))
                kw.update(tool=int(tid), short=[{"part": nm, "has_mm": round(z, 3), "needs_mm": round(n_, 3)} for nm, z, n_ in bad])
                txt = "; ".join(f"{nm} of tool {tid} starts {z:.2f} mm above the tip, {n_:.2f} mm needed" for nm, z, n_ in bad) or f"tool {tid}: more free length"
                add("too_deep", pos, depth[w], len(k) * px * px, txt, **kw)
                continue
            if c == 2:
                add("drill_point", pos, depth[w], len(k) * px * px, "a drilled bottom in the drawing, a flatter drill, or an end mill that fits the hole", **kw)
                continue
            top = max(float(F.highest(sim.stock.like(tg.T), P[k[:: max(1, len(k) // 50)]], body).max()), float(h[k].max()))
            reach = top - float(T[k].min())
            flat, ball = [largest(mesh, s, P[k], h[k], need[k], floor, dmax) for s in ("flat", "ball")]
            d, s = (flat, "flat") if flat >= ball else (ball, "ball")
            kw.update(flat_d_mm=round(flat, 3), ball_d_mm=round(ball, 3), reach_mm=round(reach, 2), smallest_in_job_mm=2 * small)
            size = f"{s} cutter of {math.floor(100 * d) / 100:.2f} mm diameter or less, reach {reach:.1f} mm" if d else f"no cutter down to {DMIN} mm gets within tolerance"
            if c == 4:
                txt = f"a corner radius in the part (now 0; the smallest cutter here has {small:g} mm), or wire, EDM or broach; {size} comes within tolerance"
                add("sharp_internal_corner", pos, depth[w], len(k) * px * px, txt, **kw)
            else:
                if d >= 2 * small - 1e-6 and smallest is not None:
                    size += f" (the width fits, the nose of tool {smallest.id} does not)"
                add("tool_too_big", pos, depth[w], len(k) * px * px, size, **kw)
    return sorted(out, key=lambda o: -o["area_mm2"])


def smallest_change(target, sim, v, tools=None, cs=None):
    """the ONE cutter that would reach every patch no tool of the job reaches: {"kind", "d_mm", "flute_mm", ...} or None, plus what else the job lacks. Proved with
    the exact reach test for the cutter; its shank must be no wider than it and clear of walls. cs: causes(..., detail=True), made here when left out"""
    cs = causes(target, sim, v, tools, detail=True) if cs is None else cs
    out = {"rest": sum(c["cause"] == "rest_missing" for c in cs), "longer_tools": sorted({c["tool"] for c in cs if c["cause"] == "too_deep"}),
           "other_setup": any(c["cause"] == "wall_hidden" for c in cs), "bug": sum(c["cause"] == "planner_bug" for c in cs), "cutter": None}
    q = [c for c in cs if c["cause"] in ("tool_too_big", "sharp_internal_corner")]
    if q:
        P, h, need = [np.concatenate([c["_points"][i] for c in q]) for i in range(3)]
        mesh, top = F.Mesh(sim.target.tri), max(max(c["flat_d_mm"], c["ball_d_mm"]) for c in q)
        best = max(((largest(mesh, s, P, h, need, float(sim.target.T.min()), top), s) for s in ("flat", "ball")))
        out["cutter"] = {"kind": best[1], "d_mm": math.floor(100 * best[0]) / 100, "flute_mm": max(c["reach_mm"] for c in q)} if best[0] else "none"
    return out
