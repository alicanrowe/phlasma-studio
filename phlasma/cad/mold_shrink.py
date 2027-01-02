"""Shrinkage of a casting that is still on its mold, as a contact problem: how much of it the mold really holds back, and the tension that puts in the concrete.
moldcheck's thin ring takes a guessed fraction ("restraint") of E eps. Here the fraction comes out of the stiffness of the pieces, and of a soft strip in a seam where there is one.
Called by mold_fea for a job with "shrink_fe". Simulation only, nothing built.

Model    the casting and every mold piece are bodies of bricks (mold_fea_stack.Body). The casting shrinks freely by eps in all directions; what the mold does to that is solved.
         Casting to mold: points that only push, no gap to begin with, no friction (release coat; friction is the pull force's business, mold_gates.release_gate).
         Mold piece to mold piece: glued, which is the stiffest a bolted seam can be. A "foam" seam is a spring of E/t per mm2 that pushes only; "b": "^CAST" puts the strip between a piece and the casting.
         Creep is in the effective modulus E_MPa of the young concrete (ACI 209R), not stepped in time.
Result   the largest principal tension, per brick the worst layer, then the mean over the brick and those that share a face with it, as in mold_fea_stack. It includes the corners of
         openings, so it is larger than the hoop stress of a ring.
job:  "shrink_fe": {"cast": STL of the casting, "E_MPa", "eps", "mold_E_MPa": 2000, "cast_res": 6, "mold_res": 8, "half": "x" or "y" (only the + half, for a mold that is its own mirror image), "skip": regex of parts left out (bench, rods), "report": mold_shrink.json,
      "foam": [{"a": regex, "b": regex, "t_mm", "E_MPa", "normal"?: [x, y, z] only faces along it}], "tensile_MPa", "margin"}"""
import json
import os
import re

import numpy as np

from . import mold_fea_stack as S
from . import mold_gates as MG
from .mold import PETG_E_MPA, load_parts


def principal(s):
    """largest principal stress of [..., 6] (xx yy zz xy yz zx), tension positive"""
    T = np.empty(s.shape[:-1] + (3, 3))
    for (i, j), k in {(0, 0): 0, (1, 1): 1, (2, 2): 2, (0, 1): 3, (1, 2): 4, (0, 2): 5}.items():
        T[..., i, j] = T[..., j, i] = s[..., k]
    return np.linalg.eigvalsh(T)[..., 2]


def wet_points(cast, parts, per_mm2=16.0, near=4.0, seed=7):
    """rows like mold_gates.contacts for the faces of the mold that look at the casting, gap 0: the casting's mesh may come from a grid and stand a millimetre off"""
    import trimesh
    out = []
    for n, m in parts.items():
        k = int(np.clip(m.area / per_mm2, 500, 60000))
        p, f = trimesh.sample.sample_surface(m, k, seed=seed)
        nr = m.face_normals[f]
        i = np.flatnonzero(np.all((p > cast.bounds[0] - near) & (p < cast.bounds[1] + near), 1))
        if not len(i):
            continue
        loc, ri, tri = cast.ray.intersects_location(p[i] - 2.5 * nr[i], nr[i], multiple_hits=False)
        ok = (np.linalg.norm(loc - p[i][ri], axis=1) < near) & ((nr[i][ri] * cast.face_normals[tri]).sum(1) < -0.5)
        j = i[ri[ok]]
        if len(j):
            out.append({"a": n, "b": "CAST", "P": p[j], "N": nr[j], "gap": np.zeros(len(j)), "dA": m.area / k})
    return out


def halve(m, axis):
    """the half of a mesh on the + side of the plane through 0"""
    import trimesh
    lo, hi = m.bounds[0] - 10, m.bounds[1] + 10
    if lo[axis] + 10 >= 0:
        return m
    if hi[axis] - 10 <= 0.5:
        return None
    lo[axis] = 0.0
    b = trimesh.creation.box(hi - lo, trimesh.transformations.translation_matrix((lo + hi) / 2))
    c = trimesh.boolean.intersection([m, b], engine="manifold")
    return c if c.volume > 20 else None


def plane_springs(B, axis, nn):
    """stiffness that holds the faces on the plane of symmetry in that plane"""
    import trimesh
    from scipy.sparse import csr_matrix
    K = None
    for b in B.values():
        k = np.flatnonzero((b.mesh.face_normals[:, axis] < -0.999) & (np.abs(b.mesh.triangles_center[:, axis]) < 1e-3))
        if not len(k):
            continue
        f = b.mesh.submesh([k], append=True, repair=False)
        n = int(max(20, f.area / 9.0))
        P, _ = trimesh.sample.sample_surface(f, n, seed=3)
        N = np.zeros_like(P)
        N[:, axis] = -1
        i, w = b.weights(P, N)
        D = csr_matrix((w.ravel(), (np.repeat(np.arange(n), 8), 3 * i.ravel() + axis)), shape=(n, 3 * nn))
        Q = (D.T @ D) * (20.0 * b.E / b.h * f.area / n)
        K = Q if K is None else K + Q
    return K


def solve(parts, cast, q, log=lambda *a: None):
    """parts: {name: mesh} of the mold, cast: mesh of the casting. -> {"max_tension_MPa", "at_mm", "held_fraction", ...}"""
    from scipy import ndimage
    from scipy.sparse import bsr_matrix
    eps, Ec, nu = float(q["eps"]), float(q["E_MPa"]), 0.2
    axis = {"x": 0, "y": 1}.get(q.get("half"))
    if axis is not None:
        parts = {n: h for n, h in ((n, halve(m, axis)) for n, m in parts.items()) if h is not None}
        cast = halve(cast, axis)
    B, first = {}, 0
    for n, m in {**parts, "CAST": cast}.items():
        b = S.Body(n, m, q.get("cast_res", 6.0) if n == "CAST" else q.get("mold_res", 8.0), Ec if n == "CAST" else q.get("mold_E_MPa", PETG_E_MPA), nu if n == "CAST" else 0.38)
        b.first, b.rule = first, {}
        first += len(b.X)
        B[n] = b
    log(f"{len(B)} bodies, {sum(len(b.el) for b in B.values())} bricks")
    dry = MG.contacts(parts, per_mm2=float(q.get("per_mm2", 8.0)))
    wet = wet_points(cast, parts)
    sp = S.Springs(B, dry + wet, [], 0.0, 2.0, 0.0)
    w = np.array([p[1] == "CAST" for p in sp.pair])
    sp.gap[:] = 0.0
    sp.tied = ~w
    soft_mm2 = 0.0
    for r in q.get("foam", ()):
        k = np.array([bool((re.search(r["a"], a) and re.search(r["b"], b)) or (re.search(r["a"], b) and re.search(r["b"], a))) for a, b in sp.pair])
        k &= w if r["b"] == "^CAST" else ~w
        if r.get("normal"):
            k &= np.abs(sp.N @ np.array(r["normal"], float)) > 0.9
        if not k.any():
            raise ValueError(f"shrink_fe.foam picks no seam: {r}")
        dA = np.concatenate([np.full(len(c["P"]), c["dA"]) for c in dry + wet])
        sp.k = np.where(k, dA * float(r["E_MPa"]) / float(r["t_mm"]), sp.k)
        sp.tied &= ~k
        soft_mm2 += float(dA[k].sum())
    nn = first
    K0 = S._assemble(B, nn)
    X = np.vstack([b.X for b in B.values()])
    K = (K0 + bsr_matrix((1e-2 * np.eye(3)[None].repeat(nn, 0), np.arange(nn), np.arange(nn + 1)), shape=K0.shape)).tobsr((3, 3))
    if axis is not None:
        K = (K + plane_springs(B, axis, nn).tobsr((3, 3))).tobsr((3, 3))
    c = B["CAST"]
    u0 = np.zeros((nn, 3))
    mid = (cast.bounds[0] + cast.bounds[1]) / 2
    mid[2] = cast.bounds[0][2]
    if axis is not None:
        mid[axis] = 0.0
    u0[c.first:c.first + len(c.X)] = -eps * (c.X - mid)
    u0 = u0.ravel()
    f = K0 @ u0                                                     # the casting without a mold goes to u0 and is free of stress there
    Y = X - X.mean(0)
    R = np.zeros((3 * nn, 6))
    for d in range(3):
        R[d::3, d] = 1
    R[0::3, 3], R[1::3, 3], R[1::3, 4], R[2::3, 4], R[2::3, 5], R[0::3, 5] = -Y[:, 1], Y[:, 0], -Y[:, 2], Y[:, 1], -Y[:, 0], Y[:, 2]
    u, act = S.newton(K, sp, f, u0.copy(), sp.open(u0) < 0, R, log, 60, False, float(q.get("force_scale_n", 2500.0)))
    v = (u - u0).reshape(-1, 3)
    t = c.stress(v, principal)
    full = c.frac[tuple(c.el.T)]
    V = np.zeros(c.occ.shape)
    V[tuple(c.el.T)] = t * full
    cross = ndimage.generate_binary_structure(3, 1).astype(float)
    mean = (ndimage.convolve(V, cross, mode="constant") / np.maximum(ndimage.convolve(np.where(c.occ, c.frac, 0.0), cross, mode="constant"), 1.0))[tuple(c.el.T)]
    xyz = c.lo + (c.el + 0.5) * c.h
    top = []
    for i in np.argsort(-mean):
        if all(np.linalg.norm(xyz[i] - o[1]) > 40 for o in top):
            top.append((round(float(mean[i]), 3), xyz[i].round(1).tolist()))
        if len(top) == 12:
            break
    free = Ec * eps
    lev = {}
    for z in np.arange(np.floor(xyz[:, 2].min() / 60) * 60, xyz[:, 2].max(), 60):
        k = (xyz[:, 2] >= z) & (xyz[:, 2] < z + 60)
        if k.sum() > 20:
            lev[f"{z:.0f}"] = [round(float(mean[k].max()), 2), round(float(np.median(mean[k])), 2)]
    return {"max_tension_MPa": top[0][0], "at_mm": top[0][1], "spots": top, "by_level_max_median_MPa": lev, "p99_MPa": round(float(np.percentile(mean, 99)), 3), "p50_MPa": round(float(np.percentile(mean, 50)), 3), "held_fraction": round(top[0][0] / free, 3),
            "free_E_eps_MPa": round(free, 3), "bricks": {"casting": len(c.el), "all": sum(len(b.el) for b in B.values())}, "res_mm": [c.h, float(q.get("mold_res", 8.0))], "foam_cm2": round(soft_mm2 / 100, 1)}


def run(job, out, log=print):
    """writes mold_shrink.json: the job's own case and, if given, the "also" cases (other eps, E, foam), each judged against tensile_MPa / margin"""
    import glob
    import trimesh
    q = job["shrink_fe"]
    parts = {n: m for n, m in load_parts(job).items() if not re.search(q.get("skip", "^(HD|SEAL)"), n)}
    cast = trimesh.load(os.path.join(job.get("_dir", "."), q["cast"]))
    res = {"input": {k: q[k] for k in q if k not in ("cast", "report", "also")}, "cases": {}}
    for name, more in {"design": {}, **q.get("also", {})}.items():
        log(f"shrink {name}")
        res["cases"][name] = r = solve(parts, cast, {**q, **more}, log)
        r.update(more=more, margin=round(float(q["tensile_MPa"]) / r["max_tension_MPa"], 2))
    res["margin_wanted"] = float(q["margin"])
    res["sha"] = {MG.code(os.path.splitext(os.path.basename(p))[0]): MG.file_hash(p) for p in glob.glob(os.path.join(job["mold"], "*.stl")) if not re.search(q.get("skip", "^(HD|SEAL)"), os.path.basename(p))}
    res["note"] = "Simulation only, nothing built."
    with open(os.path.join(out, "mold_shrink.json"), "w") as f:
        json.dump(res, f, indent=1, default=float)
    return res
