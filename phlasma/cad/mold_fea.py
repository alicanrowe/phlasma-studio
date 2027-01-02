"""phlasma cad mold_fea: stress and deflection of real mold pieces under the pour, on their own shape. Simulation only, nothing poured.
mold.py screens every skin as a flat rectangle the size of the piece's bounding box, clamped at its edges. A piece cut by a window is a narrow
triangle, not that rectangle, so the screen can be several times too severe (or miss a thin strip). This solves the piece itself.

Model    linear elastic, 8-node brick on the voxelised piece, with Wilson's incompatible modes (Wilson et al. 1973; Taylor, Beresford & Wilson 1976,
         on a cube both are the same element) so that two bricks through a 6 mm skin bend correctly; one element matrix for the whole grid.
Load     p = rho g (fill - z) on the wet faces: those that look at another piece across the wall gap (a ray along the normal lands on it within
         gap_mm). The force of each mesh triangle goes to the nodes of the voxel behind it, so the staircase does not inflate the area.
Supports a piece with bolt holes is held only at the washers (touching flanges between bolts are left free, which is conservative). A core piece is
         pressed into its neighbours: it is held on the touching faces that face the push, plus its bolts if it has any.
Solver   conjugate gradients with smoothed-aggregation multigrid (pyamg, MIT) and the six rigid-body modes.
Reported deflection of the wet face (max), and von Mises stress at brick centres, as the 99.5th percentile away from the
         supports (within support_clear_mm of a held node the staircase makes a false peak). Limits are mold.py's: allow_MPa and max_deflection_mm.
job: the mold job, plus "fea": {"parts": regex, "res": 2.5, "gap_mm": [8, 35], "support_clear_mm": 6, "workers": 3}
With "load_path" in the job the clamped stack (cap, core, base, bench) is also solved as one contact problem under the rod preload: mold_fea_stack.py.
With "shrink_fe" the casting is let shrink on the mold: mold_shrink.py."""
import json
import math
import os
import re

import numpy as np

from .mold import PETG_E_MPA
from .moldcheck import bolt_holes

G = 9.80665
NU = 0.38          # PETG Poisson ratio, MY CHOICE inside the usual 0.35 to 0.40 for amorphous polymers


def brick(E, nu, h):
    """24 x 24 stiffness of a cube of side h with incompatible modes condensed out, and the centre strain matrix. Node order: x fastest, then y, z."""
    C = np.zeros((6, 6))
    lam, mu = E * nu / ((1 + nu) * (1 - 2 * nu)), E / (2 * (1 + nu))
    C[:3, :3] = lam
    C[np.arange(3), np.arange(3)] += 2 * mu
    C[np.arange(3, 6), np.arange(3, 6)] = mu
    s = np.array([[x, y, z] for z in (-1, 1) for y in (-1, 1) for x in (-1, 1)], float)

    def bmat(g):                                    # g: gradients [m, 3] -> [6, 3 m]
        B = np.zeros((6, 3 * len(g)))
        for i, (a, b, c) in enumerate(g):
            B[:, 3 * i:3 * i + 3] = [[a, 0, 0], [0, b, 0], [0, 0, c], [b, a, 0], [0, c, b], [c, 0, a]]
        return B

    def grad(x):
        return np.array([[q[0] * (1 + q[1] * x[1]) * (1 + q[2] * x[2]), q[1] * (1 + q[0] * x[0]) * (1 + q[2] * x[2]), q[2] * (1 + q[0] * x[0]) * (1 + q[1] * x[1])] for q in s]) / 8 * 2 / h
    p = 1 / math.sqrt(3)
    K = np.zeros((33, 33))
    for x in ([a, b, c] for a in (-p, p) for b in (-p, p) for c in (-p, p)):
        inc = np.diag([-2 * x[0], -2 * x[1], -2 * x[2]]) * 2 / h          # modes 1 - xi^2, 1 - eta^2, 1 - zeta^2
        B = np.hstack([bmat(grad(x)), bmat(inc)])
        K += B.T @ C @ B * (h / 2) ** 3
    return K[:24, :24] - K[:24, 24:] @ np.linalg.solve(K[24:, 24:], K[24:, :24]), C @ bmat(grad([0, 0, 0]))


def solve_voxels(occ, h, E, nu, node_force, fixed):
    """occ [nx, ny, nz] bool; node_force: function(node ids lookup) or array [n nodes, 3] on the full node grid; fixed: bool on the full node grid.
    Returns (u on the full node grid [.., 3], von Mises per voxel [nx, ny, nz], voxels solved). Only voxels connected to a support are solved."""
    from scipy import ndimage
    from scipy.sparse import coo_matrix
    import pyamg
    N = np.array(occ.shape) + 1
    nid = lambda i, j, k: (i * N[1] + j) * N[2] + k
    lab, _ = ndimage.label(occ)                      # face-connected bodies that touch a support
    held = np.zeros(occ.shape, bool)
    f3 = fixed.reshape(N)
    for a in (0, 1):
        for b in (0, 1):
            for c in (0, 1):
                held |= f3[a:N[0] - 1 + a, b:N[1] - 1 + b, c:N[2] - 1 + c]
    keep = np.isin(lab, np.setdiff1d(np.unique(lab[held & occ]), [0]))
    el = np.argwhere(keep)
    if not len(el):
        raise ValueError("no voxel is held: the piece has no support")
    conn = np.stack([nid(el[:, 0] + a, el[:, 1] + b, el[:, 2] + c) for c in (0, 1) for b in (0, 1) for a in (0, 1)], 1)
    used = np.unique(conn)
    new = np.full(int(np.prod(N)), -1)
    free = used[~fixed[used]]
    new[free] = np.arange(len(free))
    Ke, S = brick(E, nu, h)
    cn = new[conn]
    dof = (cn[:, :, None] * 3 + np.arange(3)).reshape(len(el), 24)
    bad = np.repeat(cn < 0, 3, axis=1)
    I, J = np.repeat(dof, 24, 1), np.tile(dof, (1, 24))
    ok = ~(np.repeat(bad, 24, 1) | np.tile(bad, (1, 24)))
    A = coo_matrix((np.broadcast_to(Ke.ravel(), I.shape)[ok], (I[ok], J[ok])), shape=(3 * len(free), 3 * len(free))).tocsr()
    A = A.tobsr((3, 3))
    X = np.stack(np.unravel_index(free, N), 1) * h
    X = X - X.mean(0)
    R = np.zeros((3 * len(free), 6))
    for d in range(3):
        R[d::3, d] = 1
    R[0::3, 3], R[1::3, 3] = -X[:, 1], X[:, 0]
    R[1::3, 4], R[2::3, 4] = -X[:, 2], X[:, 1]
    R[2::3, 5], R[0::3, 5] = -X[:, 0], X[:, 2]
    b = node_force[free].reshape(-1)
    ml = pyamg.smoothed_aggregation_solver(A, B=R, symmetry="symmetric", max_coarse=300)
    res = []
    x = ml.solve(b, tol=1e-6, accel="cg", maxiter=400, residuals=res)
    if np.linalg.norm(b - A @ x) > 1e-4 * np.linalg.norm(b):
        raise RuntimeError("mold_fea: the solver did not converge")
    u = np.zeros((int(np.prod(N)), 3))
    u[free] = x.reshape(-1, 3)
    s = u[conn].reshape(len(el), 24) @ S.T
    vm = np.sqrt(0.5 * ((s[:, 0] - s[:, 1]) ** 2 + (s[:, 1] - s[:, 2]) ** 2 + (s[:, 2] - s[:, 0]) ** 2) + 3 * (s[:, 3:] ** 2).sum(1))
    V = np.zeros(occ.shape)
    V[tuple(el.T)] = vm
    return u, V, keep


def hole_points(m, d_mm=7.1, tol=0.4):
    """points on the walls of the bolt holes: faces that look at their own part across one hole diameter, and that stand all the way round one axis. A slot, a groove or two ribs a hole's
    width apart also look at each other at that distance; they hold no bolt and must not hold the piece."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    c, n = m.triangles_center, m.face_normals
    loc, ri, _ = m.ray.intersects_location(c + n * 0.02, n, multiple_hits=False)
    far = np.linalg.norm(loc - c[ri], axis=1)
    near = np.abs(far - d_mm) < tol
    k, mid = ri[near], (c[ri] + n[ri] * far[:, None] / 2)[near]           # mid: on the axis, if it is a hole
    if not len(k):
        return np.zeros((0, 3))
    e = cKDTree(mid).query_pairs(d_mm / 2, output_type="ndarray")
    _, lab = connected_components(coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(len(k), len(k))), directed=False)
    good = np.zeros(len(k), bool)
    for g in range(lab.max() + 1):
        i = np.flatnonzero(lab == g)
        if len(i) < 6:
            continue
        w, V = np.linalg.eigh(n[k[i]].T @ n[k[i]] / len(i))
        if w[0] > 0.02:                                                   # the normals do not lie in one plane: no cylinder
            continue
        a = np.sort(np.arctan2(n[k[i]] @ V[:, 2], n[k[i]] @ V[:, 1]))
        q = (mid[i] - mid[i].mean(0)) @ V[:, 1:]
        good[i] = np.diff(np.r_[a, a[0] + 2 * np.pi]).max() < np.radians(60) and np.linalg.norm(q, axis=1).max() < 0.15 * d_mm
    k = k[good]
    if not len(k):
        return np.zeros((0, 3))
    T = m.triangles[k]                              # long thin triangles: points along their edges
    t = np.linspace(0, 1, 6)[:, None, None, None]
    return (T[None] * (1 - t) + np.roll(T, 1, axis=1)[None] * t).reshape(-1, 3)


def piece(m, others, facing, job, res=2.5, gap=(8.0, 35.0), clear=6.0, core=False):
    """FEA of one piece. others: trimesh of all the other mold pieces together; facing: only those across the wall gap (core for a shell piece,
    shell and base for a core piece)."""
    import trimesh
    from scipy import ndimage
    from scipy.spatial import cKDTree
    from .assemble import _voxel as vx
    pet = job.get("pet", {})
    E, rho, H = pet.get("E_MPa", PETG_E_MPA), float(job.get("density", 2100.0)), float(job["fill_level"])
    g = vx.Grid(m.bounds[0], m.bounds[1], res, pad=2 * res)
    occ = np.transpose(vx.rasterize(m, g)[0], (2, 1, 0))
    N = np.array(occ.shape) + 1
    axes = [g.lo[a] + np.arange(N[a]) * res for a in range(3)]
    xyz = np.stack(np.meshgrid(*axes, indexing="ij"), -1).reshape(-1, 3)
    # wet faces and their load
    s = m.subdivide_to_size(max_edge=3 * res, max_iter=12)
    c, n, A = s.triangles_center, s.face_normals, s.area_faces
    dist = _look(facing, c, n)
    dist[_look(others, c, n) < dist - 0.01] = 1e9                 # something else is in between: not the wall gap
    wet = (dist > gap[0]) & (dist < gap[1]) & (c[:, 2] < min(H, float(job.get("skin_z_max", H))))
    if not wet.any():
        raise ValueError("no face of the piece looks at the wall gap")
    F = -(n * (rho * G * np.clip(H - c[:, 2], 0, None) / 1000.0 * 1e-6 * A)[:, None])[wet]      # N
    # each force to the eight nodes of the nearest solid voxel
    _, near = ndimage.distance_transform_edt(~occ, return_indices=True)
    iv = np.clip(np.floor((c[wet] - n[wet] * res / 2 - g.lo) / res).astype(int), 0, np.array(occ.shape) - 1)
    iv = near[:, iv[:, 0], iv[:, 1], iv[:, 2]].T
    nf = np.zeros((int(np.prod(N)), 3))
    wn = np.zeros(len(nf), bool)
    for a in (0, 1):
        for b in (0, 1):
            for d in (0, 1):
                k = ((iv[:, 0] + a) * N[1] + iv[:, 1] + b) * N[2] + iv[:, 2] + d
                np.add.at(nf, k, F / 8.0)
                wn[k] = True
    # supports
    fixed = np.zeros(len(xyz), bool)
    held_by = []
    if bolt_holes(m):
        hp = hole_points(m)
        if len(hp):
            d, _ = cKDTree(hp).query(xyz, distance_upper_bound=5.0)       # 3.55 mm hole radius + 5 mm = under the washer (8 mm)
            fixed |= np.isfinite(d)
            held_by.append("bolts")
    if core:                                        # pressed into its neighbours: held on the touching faces that face the push
        P, fi = trimesh.sample.sample_surface(m, 20000, seed=6)
        pn = m.face_normals[fi]
        push = F.sum(0) / np.linalg.norm(F.sum(0))
        k = pn @ push > 0.1
        P, pn = P[k], pn[k]
        k = _look(others, P - pn * 0.3, pn, 0.0) < 0.6
        if k.any():
            d, _ = cKDTree(P[k]).query(xyz, distance_upper_bound=0.9 * res)
            fixed |= np.isfinite(d)
            held_by.append("contact")
    if not fixed.any():
        raise ValueError("the piece is held by nothing: no bolt hole and no contact facing the push")
    u, vm, keep = solve_voxels(occ, res, E, NU, nf, fixed)
    far = ndimage.distance_transform_edt(~_node_to_voxel(fixed.reshape(N)), sampling=res) > clear
    sel = keep & far
    un = np.linalg.norm(u, axis=1)
    at = int(np.argmax(np.where(wn, un, -1)))
    return {"held_by": "+".join(held_by), "load_n": round(float(np.linalg.norm(F.sum(0))), 1), "wet_cm2": round(float(A[wet].sum()) / 100, 1), "defl_mm": round(float(un[at]), 3),
            "defl_at_mm": xyz[at].round(1).tolist(), "stress_MPa": round(float(np.percentile(vm[sel], 99.5)), 2), "stress_max_MPa": round(float(vm[sel].max()), 2),
            "voxels": int(keep.sum()), "res_mm": res}


def _look(mesh, P, nrm, off=0.05):
    """distance along the normal to the next face of mesh (1e9 if none)"""
    loc, ri, _ = mesh.ray.intersects_location(P + nrm * off, nrm, multiple_hits=False)
    d = np.full(len(P), 1e9)
    d[ri] = np.linalg.norm(loc - P[ri], axis=1)
    return d


def _node_to_voxel(f):
    v = np.zeros(np.array(f.shape) - 1, bool)
    for a in (0, 1):
        for b in (0, 1):
            for c in (0, 1):
                v |= f[a:f.shape[0] - 1 + a, b:f.shape[1] - 1 + b, c:f.shape[2] - 1 + c]
    return v


def _one(args):
    name, job, res, gap, clear = args
    import trimesh
    from . import mold as M
    parts = {k: m for k, m in M.load_parts(job).items() if not k.startswith("HD")}
    try:
        core = re.compile(job.get("groups", {}).get("core", r"^K[A-D]\d"))
        is_core = bool(core.match(name))
        rest = {k: m for k, m in parts.items() if k != name}
        facing = trimesh.util.concatenate([m for k, m in rest.items() if bool(core.match(k)) != is_core])
        return name, piece(parts[name], trimesh.util.concatenate(list(rest.values())), facing, job, res, gap, clear, core=is_core)
    except (ValueError, RuntimeError) as e:
        return name, {"error": str(e)}


def run_parts(job, names):
    import multiprocessing as mp
    f = job.get("fea", {})
    a = [(n, {k: v for k, v in job.items()}, float(f.get("res", 2.5)), tuple(f.get("gap_mm", (8.0, 35.0))), float(f.get("support_clear_mm", 6.0))) for n in names]
    w = min(int(f.get("workers", 3)), len(a), os.cpu_count() or 1)
    if w <= 1:
        return dict(map(_one, a))
    with mp.get_context("spawn").Pool(w) as p:
        return dict(p.imap_unordered(_one, a))


def judge(rows, job):
    allow, sdef = job.get("pet", {}).get("allow_MPa", 10.0), job.get("max_deflection_mm", 1.9)
    return [k for k, r in rows.items() if "error" in r or r["stress_MPa"] > allow or r["defl_mm"] > sdef]


def mold_fea(job, out, log, **opts):
    """phlasma cad mold_fea: voxel FEA of each mold piece on its real shape under the pour (stress, deflection), same limits as `mold`. Simulation only, nothing poured."""
    import glob
    j = dict(job)
    if not os.path.isabs(j["mold"]):
        j["mold"] = os.path.join(job.get("_dir", "."), j["mold"])
    names = [os.path.basename(p).split("_")[0] for p in sorted(glob.glob(os.path.join(j["mold"], "*.stl")))]
    names = [n for n in names if re.match(j.get("fea", {}).get("parts", j.get("skin_parts", r"^K?[A-D]\d$")), n)]
    rows = run_parts(j, names)
    bad = judge(rows, j)
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "mold_fea.json")
    with open(path, "w") as f:
        json.dump({"density": j.get("density"), "fill_level": j["fill_level"], "failing": bad, "parts": {k: rows[k] for k in sorted(rows)}, "note": "Simulation only, nothing poured."}, f, indent=1, default=float)
    good = [r for r in rows.values() if "error" not in r]
    more = {}
    if j.get("load_path"):
        from . import mold_fea_stack as FS
        st = FS.run(j, out, log)
        missing = []
        from . import mold_gates as MG
        from .mold import load_parts
        parts = {k: m for k, m in load_parts(j).items() if not re.search(j.get("physics", {}).get("rods", {}).get("parts", r"(?i)_rod"), k)}
        MG.load_path_gate({**j, "load_path": {**j["load_path"], "report": st}}, parts, MG.contacts(parts), ["rods"], lambda kind, where, msg, **k: missing.append(f"{where}: {msg}") if kind == "fea_missing_part" else None)
        more = {"stack_holds": {"pass": not st["failing"], "failing": st["failing"]}, "load_path_covered": {"pass": not missing, "failing": missing}}
    if j.get("shrink_fe"):
        from . import mold_shrink as SH
        r = SH.run(j, out, log)
        d = r["cases"]["design"]
        more["casting_shrinks_without_a_crack"] = {"pass": d["margin"] >= r["margin_wanted"], "margin": d["margin"], "max_tension_MPa": d["max_tension_MPa"], "at_mm": d["at_mm"]}
    return {"outputs": {"report": path}, "checks": {"pieces_hold": {"pass": not bad, "failing": bad}, **more},
            "metrics": {"worst_stress_MPa": max((r["stress_MPa"] for r in good), default=None), "worst_defl_mm": max((r["defl_mm"] for r in good), default=None)}}
