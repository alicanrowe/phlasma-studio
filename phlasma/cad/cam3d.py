"""Verb `cam3d`: mesh -> 3-axis roughing and finishing -> controller code -> replay of that code against the part. The judge reads back the text that would
go to the machine (not the planner's moves), removes material with the real cutter shapes and fails the job on a gouge, a collision, a rapid through stock
or stock left over the limit. Simulation only: nothing here has been run on any machine.

Job: {"mesh": "part.stl" | "part.step" (facets within "step_tol_mm", default 0.005) | "demo": "dome" | "pebble", "rotate": [[axis, deg], ...],
"stock": {"margin_mm", "top_mm"}, "floor_mm": tip floor (default: the part's underside), "controller", "tools": [Tool3 fields, drills also point_deg],
"ops": [{"op": "rough" | "finish" | "raster" | "waterline" | "rest" | "pencil" | "drill", "tool", ...planner options}], "sim": {"px_mm", "gouge_tol_mm",
"leftover_limit_mm", "unreachable": "fail" | "report"}, "limits", "fixtures", "post": {...}}.
The part is moved so that its XY centre is X0 Y0 and its highest point is Z0. Several "rough" ops: each later one is rest roughing on what is left.
Facets that face down cannot be cut from above: they fail the job unless "other_side" is true (another setup makes them), and then they are listed.
Flat floors and vertical walls: rough with "leave", then "finish" with a flat cutter (raster on floors, a waterline level at every floor).
Give rough a "stepup" of at most the finish op's "stock" (1 mm): a ledge narrower than the cutter otherwise keeps up to a stepdown, which the judge reports
as a rapid through stock.

"cleanup" (default true after a "finish" op that keeps no leave, boundary or z limits): the plan is replayed and every cutter of the job, also the roughing
ones, is sent to the places where it can still get at stock over the limit (tag finish_cleanup, at most 2 rounds); and stock too high for the finishing
cutter's flutes or holder is first taken down with it in steps (an added "rough" in the report). False: only the ops as written.

Two sides: "setups": [{"ops": ..., "floor_mm": ...}, {"flip": "x" | "y", "ops": ...}]. A setup may also have its own limits, fixtures and table_z. The block is
margin_mm wider, top_mm higher and "bottom_mm" lower than the part. Setup 2 turns the part exactly 180 deg about X or Y and starts from the block that the
replay of setup 1's code left; every setup has its own Z0 = the highest point of the part. Gouges, collisions and travel are judged per setup, leftover on the
finished part from both sides, and every column round the part must be cut through. Assumed, not modelled: no error when the part is turned over, and
something that holds it. More setups, other angles and faces that only a side setup sees are refused or fail (cam3d_parts.hidden_area)."""
from __future__ import annotations

import dataclasses
import inspect
import json
import math
import os

import numpy as np

from ..core.jobs import BadJob
from . import cam3d_parts as Q, cam_finish as F, cam_posts as P, cam_sim3d as J
from .cam import Program, cycle_time
from .cam3d_core import NOTE, HeightField, Tool3, cl_surface, demo_dome, grid_for, height_field, undercut_area
from .cam_rough import rough, tip_region

PLAN = {"finish": F.finish, "raster": F.raster, "waterline": F.waterline, "rest": F.rest, "pencil": F.pencil}
ASSUMED = "surface speed, chip load, holder sizes, acceleration and rapid speed are whatever the job says; the demo values are assumed, not recommendations"


def demo_pebble(n=200, half=25.0):
    """analytic test surface with convex and concave areas (not any private design): z = 7 exp(-r^2/250) + 1.5 cos(x/5) cos(y/6), on -half..half"""
    g = np.linspace(-half, half, n + 1)
    X, Y = np.meshgrid(g, g)
    Q = np.stack([X, Y, 7 * np.exp(-(X ** 2 + Y ** 2) / 250) + 1.5 * np.cos(X / 5) * np.cos(Y / 6)], -1)
    a, b, c, d = Q[:-1, :-1], Q[:-1, 1:], Q[1:, 1:], Q[1:, :-1]
    return np.concatenate([np.stack([a, b, c], 2).reshape(-1, 3, 3), np.stack([a, c, d], 2).reshape(-1, 3, 3)])


def demo_job():
    hold = [[30.0, 60.0, 40.0]]
    return {"demo": "pebble", "controller": "grbl", "stock": {"margin_mm": 0.0, "top_mm": 1.0},
            "tools": [{"id": 1, "d": 6.0, "flutes": 3, "kind": "flat", "vc_m_min": 200.0, "fz_mm": 0.04, "max_rpm": 18000, "flute_len": 20.0, "holder": hold},
                      {"id": 2, "d": 6.0, "flutes": 2, "kind": "ball", "vc_m_min": 200.0, "fz_mm": 0.04, "max_rpm": 18000, "flute_len": 20.0, "holder": hold}],
            "ops": [{"op": "rough", "tool": 1, "stepdown": 3.0, "stepup": 1.0, "max_engagement_deg": 80.0, "leave": 0.3},
                    {"op": "finish", "tool": 2, "scallop": 0.01}],
            "sim": {"px_mm": 0.1, "gouge_tol_mm": 0.02, "leftover_limit_mm": 0.05}, "assumed_inputs": ASSUMED}


def load_part(job):
    """triangles (n, 3, 3) in the job's pose: XY centre at 0, top at Z0; and the trimesh"""
    import trimesh
    if job.get("mesh"):
        path = os.path.join(job.get("_dir", "."), job["mesh"])
        if not os.path.exists(path):
            raise BadJob(f"cam3d: no mesh file {path}")
        m = Q.load_step(path, float(job.get("step_tol_mm", 0.005))) if path.lower().endswith((".step", ".stp")) else trimesh.load(path, force="mesh")
        if not m.is_watertight:
            raise BadJob(f"cam3d: {job['mesh']} is not watertight; repair it first (verb remesh)")
    else:
        demos = {"dome": demo_dome, "pebble": demo_pebble}
        if job.get("demo") not in demos:
            raise BadJob(f"cam3d: give mesh, or demo one of {sorted(demos)}")
        t = demos[job["demo"]]()
        m = trimesh.Trimesh(t.reshape(-1, 3), np.arange(3 * len(t)).reshape(-1, 3), process=True)
    for ax, deg in job.get("rotate", []):
        m.apply_transform(trimesh.transformations.rotation_matrix(math.radians(deg), {"x": [1, 0, 0], "y": [0, 1, 0], "z": [0, 0, 1]}[ax]))
    lo, hi = m.bounds
    m.apply_translation([-0.5 * (lo[0] + hi[0]), -0.5 * (lo[1] + hi[1]), -hi[2]])
    return m.triangles.astype(float), m


def _opts(fn, op, skip):
    """planner options from an op, refusing names the planner does not know"""
    known = set(inspect.signature(fn).parameters) - skip
    kw = {k: v for k, v in op.items() if k not in ("op", "tool", "prev_tool")}
    bad = sorted(set(kw) - known)
    if bad:
        raise BadJob(f"cam3d: op {op['op']} does not take {bad}; it takes {sorted(known)}")
    return kw


def _tools(job):
    """{id: Tool3}, {drill id: point angle in degrees}"""
    tools, points = {}, {}
    for t in job["tools"]:
        t = dict(t)
        pt = t.pop("point_deg", None)
        bad = set(t) - set(Tool3.__dataclass_fields__)
        if bad:
            raise BadJob(f"cam3d: tool {t.get('id')}: unknown fields {sorted(bad)}")
        if t["id"] in tools:
            raise BadJob(f"cam3d: tool id {t['id']} given twice")
        try:
            tools[t["id"]] = Tool3(**t)
        except ValueError as e:
            raise BadJob(f"cam3d: {e}") from None
        if (t.get("kind") == "drill") != (pt is not None) or pt is not None and not 30 <= pt <= 180:
            raise BadJob(f"cam3d: tool {t['id']}: a drill, and only a drill, needs point_deg, 30..180 (180 = flat)")
        if pt is not None:
            points[t["id"]] = float(pt)
    return tools, points


def _on_grid(hf, like):
    """height map on another pixel grid: the highest sample within reach of each new pixel, so never too low"""
    from scipy.ndimage import maximum_filter
    z = maximum_filter(hf.z, 2 * int(math.ceil(0.5 * (like.px / hf.px + 1))) + 1)
    i, j = [np.clip(np.round((c - o) / hf.px - 0.5).astype(int), 0, n - 1) for c, o, n in ((like.xc, hf.x0, z.shape[1]), (like.yc, hf.y0, z.shape[0]))]
    return like.like(z[np.ix_(j, i)])


def _top_field(tri, bounds, px, floor, k=3):
    """height field whose pixel holds the highest of k x k samples in it: a thin wall or an edge between pixel centres is never planned through"""
    x0, y0, nx, ny = grid_for(bounds, px)
    z = height_field(tri, (x0, y0, x0 + nx * px, y0 + ny * px), px / k, floor).z[:ny * k, :nx * k]
    return HeightField(x0, y0, px, z.reshape(ny, k, nx, k).max((1, 3)))


def _flat_max(z, r):
    """highest value within r pixels (a disc), pixel centre to pixel centre: one running maximum per row offset"""
    from scipy.ndimage import maximum_filter1d
    n, out = int(r + 1e-9), np.full(z.shape, -np.inf)
    for dj in range(-min(n, len(z) - 1), min(n, len(z) - 1) + 1):
        w = maximum_filter1d(z, 2 * int(math.sqrt(max(r * r - dj * dj, 0.0))) + 1, axis=1, mode="constant", cval=-np.inf)
        a, b = (slice(dj, None), slice(None, len(z) - dj)) if dj >= 0 else (slice(None, dj), slice(-dj, None))
        out[b] = np.maximum(out[b], w[a])
    return out


def _sample(hf, X, Y, outside):
    """nearest pixel of a height field; `outside` beyond its edge"""
    i, j = np.floor((X - hf.x0) / hf.px).astype(int), np.floor((Y - hf.y0) / hf.px).astype(int)
    ok = (i >= 0) & (j >= 0) & (i < hf.z.shape[1]) & (j < hf.z.shape[0])
    return np.where(ok, hf.z[np.clip(j, 0, hf.z.shape[0] - 1), np.clip(i, 0, hf.z.shape[1] - 1)], outside)


def _holder_region(mesh, tool, left, top, bx, px, floor, leave, sim_px, clear=0.3):
    """where the tip may go in a finishing op so that shank and holder stay `clear` off the stock that is there when it starts. -> (None = everywhere, or the
    shapely region of tool centres, blocked mm^2, fields of the lowest tip height that keeps all bodies clear, and only those wider than the cutter). mesh: cam_finish.Mesh; left: HeightField of the stock, None = the full
    block. Tip heights come from the drop-cutter, lowest of 3 x 3 nodes. The bodies are wider by `clear`, or by what two pixel grids can hide plus the pixel
    within which the judge calls a shank as wide as its cutter rubbing, whichever is more."""
    low = [(z, r) for z, r, _ in tool.body() if z < top - floor + clear]    # the others stay above everything
    if not low:
        return None, 0.0, None
    m = tool.r + leave + 0.05 + 3 * px
    h = max(min(px, 0.1), math.sqrt((bx[2] - bx[0] + 2 * m) * (bx[3] - bx[1] + 2 * m) / 2e5))
    x0, y0, nx, ny = grid_for((bx[0] - m, bx[1] - m, bx[2] + m, bx[3] + m), h)
    hf = HeightField(x0, y0, h, np.zeros((ny, nx)))
    X, Y = np.meshgrid(hf.xc, hf.yc)
    inside = (X > bx[0] - 0.5 * h) & (X < bx[2] + 0.5 * h) & (Y > bx[1] - 0.5 * h) & (Y < bx[3] + 0.5 * h)
    there = np.full(X.shape, -1e6)
    there[inside] = top if left is None else _sample(left, np.clip(X[inside], bx[0] + 1e-6, bx[2] - 1e-6), np.clip(Y[inside], bx[1] + 1e-6, bx[3] - 1e-6), floor)
    slack = max(clear, 0.71 * (h + (left.px if left is not None else 0.0)) + sim_px + 0.01)
    from scipy.ndimage import minimum_filter
    cl, lift, wide = None, np.full(X.shape, -1e5), np.full(X.shape, -1e5)
    for z_low, r in low:
        body = _flat_max(there, (r + slack) / h) - z_low
        if body.max() <= floor:
            continue
        if cl is None:
            cl = minimum_filter(F.Surface(mesh, tool, leave, floor).z(np.column_stack([X.ravel(), Y.ravel()])).reshape(X.shape), 3)
        lift = np.maximum(lift, body)
        if r > tool.r + 1e-9:
            wide = np.maximum(wide, body)
    if cl is None:
        return None, 0.0, None
    bad = lift - cl                                                  # a pit narrower than the nodes can still hide here: touch-up checks its own places
    if bad.max() <= 0:
        return None, 0.0, (hf.like(lift), hf.like(wide))
    from shapely.geometry import MultiPolygon
    ok = MultiPolygon(tip_region(bad, hf.x0, hf.y0, h, h))
    return ok, float((bad[inside] > 0).sum()) * h * h, (hf.like(lift), hf.like(wide))


def _with_tools(prog, k0, tid):
    """the program's rapids, lines and arcs from move k0 on, each with its tool: what the replay takes. -> (moves, tool in the spindle at the end)"""
    out = []
    for m in prog.moves[k0:]:
        if m["type"] == "tool":
            tid = m["tool"]
        elif m["type"] in ("rapid", "line", "arc"):
            out.append({**m, "tool": tid})
    return out, tid


def _cleanup(job, prog, tools, mesh, full, bx, low, top, floor, px, ppx, stock, rounds=2):
    """After the finishing ops: replay the plan so far, take the stock over the limit that one of the job's milling cutters can still get at (exact reach by
    drop-cutter, not the judge's pixel estimate), and send that cutter there. Causes it is for: places that stock kept the shank or holder away from before, the
    fillet that a ball leaves beside a wall and a flat end mill of the job takes out, creases and ledges between two raster lines or two waterlines. The cutters
    of the finishing ops go first. Drill cycles are not replayed here: they only take more away. -> stats"""
    lim = float(job.get("sim", {}).get("leftover_limit_mm", 0.05))
    opt = {o["tool"]: {k: o[k] for k in ("feed", "plunge") if k in o} for o in job["ops"] if o["op"] != "drill"}
    last = [o["tool"] for o in job["ops"] if o["op"] in PLAN]
    order = [t for t in dict.fromkeys(last[::-1] + list(tools)) if tools[t].kind != "drill" and (opt.get(t, {}).get("feed") or tools[t].feed() > 0)]
    if stock is None:                                                # finer than the judge's pixels where that is cheap: what lies between them counts too
        n3 = 3 if px > 0.06 and (bx[2] - bx[0]) * (bx[3] - bx[1]) < 1e6 * (px / 3) ** 2 else 1
        hf = J.box_stock((bx[0], bx[1], low, bx[2], bx[3], top), px)
        if n3 > 1:                                                   # same outline: every pixel in three, so that the middle one has the judge's pixel centre
            hf = HeightField(hf.x0, hf.y0, px / 3, hf.z.repeat(3, 0).repeat(3, 1))
    else:
        hf, n3 = stock, 1
    target = Q.target_of(full, hf, low)
    rough_target = target if n3 == 1 else Q.target_of(full, HeightField(hf.x0, hf.y0, px, hf.z[1::3, 1::3]), low)
    sim, k0, tid, stats = None, 0, None, {"op": "cleanup", "rounds": []}

    def replayed():
        nonlocal sim, k0, tid, hf
        mv, tid = _with_tools(prog, k0, tid)
        k0 = len(prog.moves)
        sim = J.simulate3(mv, tools, hf, bottom=low, target=target)
        hf = sim.hf

    def candidates():
        """pixels with stock over the limit, without the inside of areas that the judge's (generous) reach test on its own pixels gives up"""
        from scipy.ndimage import minimum_filter
        c = sim if n3 == 1 else dataclasses.replace(sim, hf=HeightField(hf.x0, hf.y0, px, hf.z[1::3, 1::3]), target=rough_target, last=sim.last[1::3, 1::3])
        m = J.verdict(c, leftover_limit=lim, unreachable="report")["_maps"]
        if n3 == 1:
            return m["left"] & ~m["stuck"]
        on = (hf.z - target.T > lim) & ~minimum_filter(m["stuck"], 3).repeat(3, 0).repeat(3, 1)
        if on.any():
            d = hf.z[on] - target.T[on]
            on[on] = near(np.column_stack([X[on], Y[on], hf.z[on]]), d)[0] > lim
        return on
    X, Y = np.meshgrid(hf.xc, hf.yc)
    near = J._Near(target, hf)
    replayed()
    idle = {}                                                        # tool: length of the program when it last found nothing to do
    for r in range(rounds):
        did = False
        for t in order:
            tool = tools[t]
            if idle.get(t) == len(prog.moves):
                continue
            on = candidates()
            if not on.any():
                continue
            P, h, zt = np.column_stack([X[on], Y[on]]), hf.z[on], target.T[on]
            ok, _, lift = _holder_region(mesh, tool, hf, top, bx, ppx, floor, 0.0, px)

            def clear(p):
                """lowest tip height for shank and holder; the grid's (generous) answer, and for a shank as wide as the cutter pixel by pixel where that is lower"""
                z, w = [_sample(q, p[:, 0], p[:, 1], -1e5) for q in lift]
                k = np.flatnonzero(z > np.maximum(w, floor))
                if len(k):
                    z[k] = np.maximum(w[k], np.minimum(z[k], F.highest(hf, p[k], tool.r + max(px, 0.05) + 0.71 * hf.px + 0.005) - tool.flute_len))
                return z

            def off(k, z):
                q = np.clip(z, zt[k], 1e6)
                return near(np.column_stack([P[k], q]), q - zt[k] + 1e-9)[0]
            C, after = F.reach(mesh, tool, P, h, zt, floor, off, 0.9 * lim, lift and clear)
            if not len(C):
                idle[t] = len(prog.moves)
                continue
            n = int(math.ceil(tool.r / hf.px)) + 1

            def stock_top(p):
                i, j = int((p[0] - hf.x0) / hf.px), int((p[1] - hf.y0) / hf.px)
                w = hf.z[max(0, j - n):max(0, j + n + 1), max(0, i - n):max(0, i + n + 1)]
                return float(w.max()) if w.size else floor
            st = F.touch_up(prog, mesh, tool, C, floor, stock_top, lift and clear, **opt.get(t, {}))
            stats["rounds"].append({"round": r + 1, "tool": t, "stock_mm2": round(float((after < h - 0.01).sum()) * hf.px ** 2, 3), **st})
            replayed()
            did = True
        if not did:
            break
    return stats


def plan(job, stock=None):
    """-> dict(prog, tools, mesh, target (triangles incl. the floor round the part), box, stats, ...). stock: HeightField of an earlier setup, else a block"""
    tri, mesh = load_part(job)
    tools, points = _tools(job)
    st = job.get("stock", {})
    (x0, y0, z0), (x1, y1, _) = mesh.bounds
    m, top = float(st.get("margin_mm", 0.0)), float(st.get("top_mm", 1.0))
    low = z0 - float(st.get("bottom_mm", 0.0))
    floor = float(job["floor_mm"]) if "floor_mm" in job else float(z0)
    if floor < low - 1e-9:
        raise BadJob(f"cam3d: floor_mm {floor} is under the part's underside {low:.3f}; the stock ends there")
    px = float(job.get("sim", {}).get("px_mm", 0.1))
    bx = (x0 - m, y0 - m, x1 + m, y1 + m)
    if job.get("_two"):                                              # whole pixels, symmetric: turning the block over maps pixel centres onto pixel centres
        w, h = [0.5 * px * math.ceil((b - a) / px - 1e-6) for a, b in ((bx[0], bx[2]), (bx[1], bx[3]))]
        bx = (-w, -h, w, h)
    if (bx[2] - bx[0]) * (bx[3] - bx[1]) / px ** 2 > 2.5e7:
        raise BadJob(f"cam3d: {px} mm pixels give more than 25 million columns; raise sim.px_mm")
    a, b, c, d = [bx[0], bx[1], floor], [bx[2], bx[1], floor], [bx[2], bx[3], floor], [bx[0], bx[3], floor]
    full = np.concatenate([tri, np.array([[a, b, c], [a, c, d]])])               # the plane the cutter stops on round the part
    ppx = float(job.get("plan_px_mm", 0.25))
    over = {}                                                        # highest stock above the surface a finishing op can meet, op by op
    worst = top - floor
    for k, op in enumerate(job["ops"]):
        if op["op"] == "rough":
            worst = min(worst, float(op.get("stepdown", worst)) + float(op.get("leave", 0.0)))
        over[k] = worst + 1.0
    need = max([0.0] + [float(op.get("stock", over[k])) for k, op in enumerate(job["ops"]) if op["op"] in PLAN])
    prog = Program(safe_z=math.ceil(1e3 * (top + max(float(job.get("safe_above_stock_mm", 5.0)), need + 1.0)) - 1e-6) / 1e3)      # a height G-code can write
    left, hf, stats = None, None, []
    mesh3 = F.Mesh(full)
    auto = [op for op in job["ops"] if op["op"] in PLAN]             # clean up after a whole-part finish, not when the job keeps stock or a part of the area back
    clean = job.get("cleanup", any(op["op"] == "finish" for op in auto) and not any(k in op for op in auto for k in ("leave", "boundary", "z_floor", "z_top", "z_bottom")))
    for k, op in enumerate(job["ops"]):
        if op.get("tool") not in tools:
            raise BadJob(f"cam3d: op {op.get('op')} names tool {op.get('tool')}, which is not in tools")
        t = tools[op["tool"]]
        if (t.kind == "drill") != (op["op"] == "drill"):
            raise BadJob(f"cam3d: op {op['op']} with tool {t.id}, a {t.kind} tool")
        prog.use(t)
        if op["op"] == "rough":
            if hf is None:
                hf = _top_field(full, bx, ppx, floor)
                if stock is not None:
                    left = _on_grid(stock, hf)
                    left = hf.like(np.maximum(left.z, floor))
            r = rough(prog, hf, top, t, **{"stock": left, "z_floor": floor, **_opts(rough, op, {"prog", "target", "stock_top", "tool"})})
            left = r["stock_after"]
            stats.append({"op": "rough", "tool": t.id, **{k: v for k, v in r.items() if k not in ("stock_after", "machinable")}})
        elif op["op"] == "drill":
            stats.append({"op": "drill", "tool": t.id, **Q.drill_op(prog, t, op, points[t.id], mesh, top, low)})
        elif op["op"] in PLAN:
            fn = PLAN[op["op"]]
            kw = _opts(fn, op, {"prog", "tri", "tool", "prev_tool"})
            if op.get("prev_tool") is not None:
                kw["prev_tool"] = tools[op["prev_tool"]]
            blocked = 0.0
            if "boundary" not in kw:
                lv = float(kw.get("leave", 0.0))
                ok, blocked, _ = _holder_region(mesh3, t, left if left is not None else stock, top, bx, ppx, floor, lv, px)
                if blocked > 0 and clean and left is not None:       # stock too high for this cutter's reach: take it down in steps first, as another rough op would
                    base = [o for o in job["ops"][:k] if o["op"] == "rough"][-1]
                    sd = min(float(base.get("stepdown", t.flute_len)), 0.5 * t.r if t.kind == "ball" else t.r, 0.8 * t.flute_len)
                    kr = {**_opts(rough, base, {"prog", "target", "stock_top", "tool"}), "stepdown": sd, "stock": left, "z_floor": floor}
                    for q in ("stepover", "stepup", "feed", "plunge"):
                        kr.pop(q, None)
                    r = rough(prog, hf, top, t, **kr)
                    left = r["stock_after"]
                    stats.append({"op": "rough", "tool": t.id, "added": f"{blocked:.1f} mm2 were out of reach of the next op", **{q: v for q, v in r.items() if q not in ("stock_after", "machinable")}})
                    prog.rapid(z=prog.safe_z)
                    ok, blocked, _ = _holder_region(mesh3, t, left, top, bx, ppx, floor, lv, px)
                if ok is not None:
                    if ok.is_empty:
                        stats.append({"op": op["op"], "tool": t.id, "skipped": "shank or holder would hit stock everywhere", "holder_blocked_mm2": round(blocked, 1)})
                        continue
                    kw.update(boundary=ok, overrun=0.0)
            stats.append({"op": op["op"], "tool": t.id, "holder_blocked_mm2": round(blocked, 1), **(fn(prog, mesh3, t, **{"z_floor": floor, "stock": over[k], **kw}) or {})})
        else:
            raise BadJob(f"cam3d: unknown op {op['op']}; have rough, drill, {', '.join(PLAN)}")
        prog.rapid(z=prog.safe_z)
    if clean:
        stats.append(_cleanup(job, prog, tools, mesh3, full, bx, low, top, floor, px, ppx, stock))
    return {"prog": prog, "tools": tools, "points": points, "mesh": mesh, "target": full, "box": (bx[0], bx[1], float(low), bx[2], bx[3], top), "floor": floor,
            "stats": stats, "px": px, "stock": stock}


def replay(files, controller, pl, job):
    """read the posted text back and replay it. files: {name: text} in running order. -> (Sim3, rule problems, moves)"""
    moves, errors, rules, table = [], [], P.same_program(pl["prog"], files, controller), {}
    for name, text in files.items():
        rules += [{"file": name, **q} for q in P.validate(text, controller)]
        rb = P.read_back(text, controller)
        errors += [f"{name}: {e}" for e in rb["errors"]]
        moves += P.program_moves(rb)
        table.update(rb["tools"])
    stock = pl.get("stock") or pl["box"]
    target = Q.target_of(pl["target"], pl.get("stock") or J.box_stock(pl["box"], pl["px"]), pl["box"][2])
    sim = J.simulate3({"moves": moves, "errors": errors, "tools": table}, pl["tools"], stock, px=pl["px"], bottom=pl["box"][2], target=target, limits=job.get("limits"),
                      fixtures=job.get("fixtures", ()), **({"table_z": job["table_z"]} if "table_z" in job else {}))
    return Q.true_points(sim, moves, pl["tools"], pl.get("points", {}), stock, pl["px"], pl["box"][2]), rules, moves


def _judge(sim, rules, job, png=None, undercut_ok=None):
    """report on one replay. undercut_ok: None = the judge's own rule (any face that looks down fails), else what other setups say about those faces"""
    s = job.get("sim", {})
    v = J.verdict(sim, gouge_tol=float(s.get("gouge_tol_mm", 0.02)), leftover_limit=float(s.get("leftover_limit_mm", 0.05)), unreachable=s.get("unreachable", "fail"))
    if undercut_ok is not None:
        v["checks"]["undercut"] = undercut_ok
        v["pass"] = all(v["checks"].values())
    dev = Q.add_deviation(sim, v)
    rep = J.report(sim, v, png)
    return {**rep, "deviation": dev, "deviation_scale": J.deviation_scale(v), "unreachable_corners": Q.unreachable_corners(sim, v), "controller_rules": rules}


def judge_files(files, controller, pl, job, png=None):
    """replay the posted text of a one-setup job and judge it. -> (report, parsed moves)"""
    sim, rules, moves = replay(files, controller, pl, job)
    return _judge(sim, rules, job, png, True if job.get("other_side") else None), moves


def _post(pl, cid, job, out, outs, pre=""):
    """write the controller files and read them back from disk"""
    bx = pl["box"]
    opt = {"stock": bx, "origin": "X0 Y0 part centre, Z0 part top", **job.get("post", {})}
    try:
        files = P.post_files(pl["prog"], cid, **opt)
    except P.PostError as e:
        raise BadJob(f"cam3d: {cid}: {e}") from None
    written = {}
    for k, (name, text) in enumerate(files.items()):
        path = outs[f"{pre}code_{k + 1}"] = os.path.join(out, pre + name)
        with open(path, "w", newline="") as f:
            f.write(text)
        written[pre + name] = open(path, newline="").read()          # judged from disk
    return written


def _size(bx):
    return f"{bx[3] - bx[0]:.2f} x {bx[4] - bx[1]:.2f} x {bx[5] - bx[2]:.2f} mm, top at Z{bx[5]:.2f}"


def _checks(rep):
    c = {k: {"pass": v == "pass"} for k, v in rep["checks"].items()}
    c["controller_rules"] = {"pass": not rep["controller_rules"], "problems": rep["controller_rules"][:10]}
    return c


def _toolrow(pl):
    return {k: {**vars(t), "rpm": round(t.rpm), **({"point_deg": pl["points"][k]} if k in pl["points"] else {})} for k, t in pl["tools"].items()}


def _write(out, outs, full):
    outs["report"] = os.path.join(out, "cam3d_report.json")
    with open(outs["report"], "w") as f:
        json.dump(full, f, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o))


def two_sides(job, cid, out, log):
    """both setups of a job: plan 1, post, replay, turn the block that is left over, plan 2 on it, post, replay, then judge the finished part from both sides"""
    S = job["setups"]
    flip = S[1].get("flip") if len(S) == 2 else None
    if flip not in ("x", "y") or "flip" in S[0]:
        raise BadJob('cam3d: setups are [{"ops": ...}, {"flip": "x" or "y", "ops": ...}]: two, the second turned 180 deg; other setups cannot be judged')
    own = {"ops", "floor_mm", "limits", "fixtures", "table_z", "flip"}
    for k, s in enumerate(S):
        if set(s) - own or not s.get("ops"):
            raise BadJob(f"cam3d: setup {k + 1} needs ops and takes {sorted(own)}; not {sorted(set(s) - own)}")
    st = job.get("stock", {})
    base = {**{k: v for k, v in job.items() if k not in ("setups", "floor_mm")}, "_two": True}
    j1 = {**base, **S[0]}
    j2 = {**base, **S[1], "rotate": [*job.get("rotate", []), [flip, 180]],
          "stock": {**st, "top_mm": float(st.get("bottom_mm", 0.0)), "bottom_mm": float(st.get("top_mm", 1.0))}}
    outs, sims, plans, rules, moves, under = {}, [], [], [], [], None
    for k, j in enumerate((j1, j2)):
        if k:
            z_part = float(plans[0]["mesh"].bounds[0][2])
            turned, under = Q.turned_stock(sims[0], z_part, j["stock"]["top_mm"], flip)
        pl = plan(j, turned if k else None)
        log("cam3d_planned", setup=k + 1, moves=len(pl["prog"].moves))
        sim, r, mv = replay(_post(pl, cid, j, out, outs, f"setup{k + 1}_"), cid, pl, j)
        for a, b in ((plans, pl), (sims, sim), (rules, r), (moves, mv)):
            a.append(b)
    done, vol, waste = Q.finished(sims, under, plans[0]["mesh"], flip)
    hidden, at = Q.hidden_area(plans[0]["mesh"], sims, flip)
    limit = float(job.get("sim", {}).get("leftover_limit_mm", 0.05))
    checks, reps = {}, []
    for k, j in enumerate((j1, j2)):
        png = outs[f"deviation_{k + 1}_png"] = os.path.join(out, f"deviation_{k + 1}.png")
        reps.append(_judge(done[k], rules[k], j, png, hidden < 0.5))
        checks.update({f"setup{k + 1}_{n}": c for n, c in _checks(reps[k]).items() if n != "undercut"})
    checks["cut_free_all_round"] = {"pass": waste["farthest_from_part_mm"] <= limit, **waste}
    checks["all_faces_reachable_from_two_sides"] = {"pass": hidden < 0.5, "hidden_mm2": round(hidden, 1), "at_in_setup_1": at}
    volume = {"finished_mm3": round(vol, 2), "part_mm3": round(float(plans[0]["mesh"].volume), 2)}
    return outs, checks, plans, reps, moves, volume


def cam3d(job, out, log, **opts):
    """verb: mesh or STEP, stock, tools and ops (rough | finish | raster | waterline | rest | pencil | drill), one or two setups -> machine code for one of 12 controllers, replayed by material removal; fails on gouges, collisions or stock left over the limit (simulation only, nothing run on a machine)"""
    if not job.get("ops"):
        job = {**demo_job(), **{k: v for k, v in job.items() if v is not True}}
    cid = job.get("controller", "grbl")
    if cid not in P.CONTROLLERS:
        raise BadJob(f"cam3d: unknown controller {cid}; have {sorted(P.CONTROLLERS)}")
    os.makedirs(out, exist_ok=True)
    mach = job.get("machine", {})
    acc, rap = mach.get("accel_mm_s2", 500.0), mach.get("rapid_mm_min", 5000.0)
    full = {"note": NOTE, "controller": cid, "assumed_inputs": job.get("assumed_inputs", "")}
    if str(job.get("mesh", "")).lower().endswith((".step", ".stp")):
        full["step_tol_mm"] = float(job.get("step_tol_mm", 0.005))                # measured and held by load_step
    if job.get("setups"):
        outs, checks, plans, reps, moves, volume = two_sides(job, cid, out, log)
        cts = [cycle_time({"moves": m}, acc, rap) for m in moves]
        full.update(setups=[{"stock": _size(p["box"]), "ops": p["stats"], "judge": r, "cycle_time": c} for p, r, c in zip(plans, reps, cts)],
                    volume=volume, handling="time to turn the part over and set it up again is not in the cycle time", tools=_toolrow(plans[0]))
        n, secs = sum(map(len, moves)), sum(c["junction_s"] for c in cts)
    else:
        if job.get("stock", {}).get("bottom_mm"):
            raise BadJob("cam3d: stock.bottom_mm is stock that only a second setup can take off; give setups")
        outs = {}
        pl = plan(job)
        log("cam3d_planned", moves=len(pl["prog"].moves))
        outs["deviation_png"] = os.path.join(out, "deviation.png")
        rep, moves = judge_files(_post(pl, cid, job, out, outs), cid, pl, job, outs["deviation_png"])
        bx = pl["box"]
        hidden = undercut_area(pl["mesh"], height_field(pl["target"], (bx[0], bx[1], bx[3], bx[4]), pl["px"], pl["floor"]))
        ct = cycle_time({"moves": moves}, acc, rap)
        checks = _checks(rep)
        checks["all_faces_reachable_from_above"] = {"pass": hidden < 0.5 or bool(job.get("other_side")), "hidden_mm2": round(hidden, 1), "other_side": bool(job.get("other_side"))}
        full.update(stock=_size(bx), ops=pl["stats"], judge=rep, cycle_time=ct, tools=_toolrow(pl))
        reps, n, secs = [rep], len(moves), ct["junction_s"]
    full.update(checks=checks)
    full["pass"] = all(c["pass"] for c in checks.values())
    _write(out, outs, full)
    dev = [r["deviation"] for r in reps]
    return {"outputs": outs, "checks": checks, "metrics": {"moves": n, "cycle_time_s": round(secs, 1), "worst_below_mm": max(d["worst_below_mm"] for d in dev),
                                                           "worst_above_mm": max(d["worst_above_mm"] for d in dev), "note": NOTE}}
