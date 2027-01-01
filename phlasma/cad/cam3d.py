"""Verb `cam3d`: mesh -> 3-axis roughing and finishing -> controller code -> replay of that code against the part. The judge reads back the text that would
go to the machine (not the planner's moves), removes material with the real cutter shapes and fails the job on a gouge, a collision, a rapid through stock
or stock left over the limit. Simulation only: nothing here has been run on any machine.

Job: {"mesh": "part.stl" | "demo": "dome" | "pebble", "rotate": [[axis, deg], ...], "stock": {"margin_mm", "top_mm"}, "floor_mm": tip floor (default: the
part's underside), "controller", "tools": [Tool3 fields], "ops": [{"op": "rough" | "finish" | "raster" | "waterline" | "rest" | "pencil", "tool", ...planner
options}], "sim": {"px_mm", "gouge_tol_mm", "leftover_limit_mm", "unreachable": "fail" | "report"}, "limits", "fixtures", "post": {...}}.
The part is moved so that its XY centre is X0 Y0 and its highest point is Z0. Several "rough" ops: each later one is rest roughing on what is left.
Facets that face down cannot be cut from above: they fail the job unless "other_side" is true (another setup makes them), and then they are listed."""
from __future__ import annotations

import inspect
import json
import math
import os

import numpy as np

from ..core.jobs import BadJob
from . import cam_finish as F, cam_posts as P, cam_sim3d as J
from .cam import Program, cycle_time
from .cam3d_core import NOTE, Tool3, demo_dome, height_field, undercut_area
from .cam_rough import rough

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
        m = trimesh.load(path, force="mesh")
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


def plan(job):
    """-> dict(prog, tools, tri, mesh, target (triangles incl. the floor round the part), box, stats)"""
    tri, mesh = load_part(job)
    tools = {}
    for t in job["tools"]:
        bad = set(t) - set(Tool3.__dataclass_fields__)
        if bad:
            raise BadJob(f"cam3d: tool {t.get('id')}: unknown fields {sorted(bad)}")
        if t["id"] in tools:
            raise BadJob(f"cam3d: tool id {t['id']} given twice")
        try:
            tools[t["id"]] = Tool3(**t)
        except ValueError as e:
            raise BadJob(f"cam3d: {e}") from None
    st = job.get("stock", {})
    (x0, y0, z0), (x1, y1, _) = mesh.bounds
    m, top = float(st.get("margin_mm", 0.0)), float(st.get("top_mm", 1.0))
    floor = float(job["floor_mm"]) if "floor_mm" in job else float(z0)
    if floor < z0 - 1e-9:
        raise BadJob(f"cam3d: floor_mm {floor} is under the part's underside {z0:.3f}; the stock ends there")
    px = float(job.get("sim", {}).get("px_mm", 0.1))
    bx = (x0 - m, y0 - m, x1 + m, y1 + m)
    if (bx[2] - bx[0]) * (bx[3] - bx[1]) / px ** 2 > 2.5e7:
        raise BadJob(f"cam3d: {px} mm pixels give more than 25 million columns; raise sim.px_mm")
    a, b, c, d = [bx[0], bx[1], floor], [bx[2], bx[1], floor], [bx[2], bx[3], floor], [bx[0], bx[3], floor]
    full = np.concatenate([tri, np.array([[a, b, c], [a, c, d]])])               # the plane the cutter stops on round the part
    prog = Program(safe_z=top + float(job.get("safe_above_stock_mm", 5.0)))
    left, hf, stats = None, None, []
    for op in job["ops"]:
        if op.get("tool") not in tools:
            raise BadJob(f"cam3d: op {op.get('op')} names tool {op.get('tool')}, which is not in tools")
        t = tools[op["tool"]]
        prog.use(t)
        if op["op"] == "rough":
            if hf is None:
                hf = height_field(full, bx, float(job.get("plan_px_mm", 0.25)), floor)
            r = rough(prog, hf, top, t, **{"stock": left, "z_floor": floor, **_opts(rough, op, {"prog", "target", "stock_top", "tool"})})
            left = r["stock_after"]
            stats.append({"op": "rough", "tool": t.id, **{k: v for k, v in r.items() if k not in ("stock_after", "machinable")}})
        elif op["op"] in PLAN:
            fn = PLAN[op["op"]]
            kw = _opts(fn, op, {"prog", "tri", "tool", "prev_tool"})
            if op.get("prev_tool") is not None:
                kw["prev_tool"] = tools[op["prev_tool"]]
            stats.append({"op": op["op"], "tool": t.id, **(fn(prog, full, t, **{"z_floor": floor, **kw}) or {})})
        else:
            raise BadJob(f"cam3d: unknown op {op['op']}; have rough, {', '.join(PLAN)}")
        prog.rapid(z=prog.safe_z)
    return {"prog": prog, "tools": tools, "mesh": mesh, "target": full, "box": (bx[0], bx[1], float(z0), bx[2], bx[3], top), "floor": floor, "stats": stats, "px": px}


def judge_files(files, controller, pl, job, png=None):
    """replay the posted text. files: {name: text} in running order. -> (report, parsed moves)"""
    moves, errors, rules = [], [], []
    for name, text in files.items():
        rules += [{"file": name, **q} for q in P.validate(text, controller)]
        rb = P.read_back(text, controller)
        errors += [f"{name}: {e}" for e in rb["errors"]]
        moves += P.program_moves(rb)
    s = job.get("sim", {})
    sim = J.simulate3({"moves": moves, "errors": errors}, pl["tools"], pl["box"], px=pl["px"], target=pl["target"], limits=job.get("limits"),
                      fixtures=job.get("fixtures", ()), **({"table_z": job["table_z"]} if "table_z" in job else {}))
    v = J.verdict(sim, gouge_tol=float(s.get("gouge_tol_mm", 0.02)), leftover_limit=float(s.get("leftover_limit_mm", 0.05)), unreachable=s.get("unreachable", "fail"))
    rep = J.report(sim, v, png)
    rep["controller_rules"] = rules
    return rep, moves


def cam3d(job, out, log, **opts):
    """verb: mesh, stock, tools and ops (rough | finish | raster | waterline | rest | pencil) -> machine code for one of 12 controllers, replayed by material removal; fails on gouges, collisions or stock left over the limit (simulation only, nothing run on a machine)"""
    if not job.get("ops"):
        job = {**demo_job(), **{k: v for k, v in job.items() if v is not True}}
    cid = job.get("controller", "grbl")
    if cid not in P.CONTROLLERS:
        raise BadJob(f"cam3d: unknown controller {cid}; have {sorted(P.CONTROLLERS)}")
    os.makedirs(out, exist_ok=True)
    pl = plan(job)
    log("cam3d_planned", moves=len(pl["prog"].moves))
    bx = pl["box"]
    size = f"{bx[3] - bx[0]:.2f} x {bx[4] - bx[1]:.2f} x {bx[5] - bx[2]:.2f} mm, top at Z{bx[5]:.2f}"
    try:
        files = P.post_files(pl["prog"], cid, **{"stock": bx, "origin": "X0 Y0 part centre, Z0 part top", **job.get("post", {})})
    except P.PostError as e:
        raise BadJob(f"cam3d: {cid}: {e}") from None
    outs = {}
    for k, (name, text) in enumerate(files.items()):
        outs[f"code_{k + 1}"] = os.path.join(out, name)
        with open(outs[f"code_{k + 1}"], "w", newline="") as f:
            f.write(text)
    written = {os.path.basename(p): open(p, newline="").read() for k, p in outs.items()}           # judged from disk
    rep, moves = judge_files(written, cid, pl, job, os.path.join(out, "deviation.png"))
    outs["deviation_png"] = os.path.join(out, "deviation.png")
    hf = height_field(pl["target"], (bx[0], bx[1], bx[3], bx[4]), pl["px"], pl["floor"])
    hidden = undercut_area(pl["mesh"], hf)
    mach = job.get("machine", {})
    ct = cycle_time({"moves": moves}, mach.get("accel_mm_s2", 500.0), mach.get("rapid_mm_min", 5000.0))
    checks = {k: {"pass": v == "pass"} for k, v in rep["checks"].items()}
    checks["controller_rules"] = {"pass": not rep["controller_rules"], "problems": rep["controller_rules"][:10]}
    checks["all_faces_reachable_from_above"] = {"pass": hidden < 0.5 or bool(job.get("other_side")), "hidden_mm2": round(hidden, 1), "other_side": bool(job.get("other_side"))}
    ok = all(c["pass"] for c in checks.values())
    full = {"note": NOTE, "pass": ok, "controller": cid, "stock": size, "ops": pl["stats"], "judge": rep, "checks": checks, "cycle_time": ct,
            "tools": {k: {**vars(t), "rpm": round(t.rpm)} for k, t in pl["tools"].items()}, "assumed_inputs": job.get("assumed_inputs", "")}
    outs["report"] = os.path.join(out, "cam3d_report.json")
    with open(outs["report"], "w") as f:
        json.dump(full, f, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o))
    return {"outputs": outs, "checks": checks, "metrics": {"moves": len(moves), "cycle_time_s": round(ct["junction_s"], 1), "note": NOTE}}
