"""Shrinkage of a casting that is still on its mold, as a contact problem: how much of it the mold really holds back, and the tension that puts in the concrete.
moldcheck's thin ring takes a guessed fraction ("restraint") of E eps. Here the fraction comes out of the stiffness of the pieces, and of a soft strip in a seam where there is one.
Called by mold_fea for a job with "shrink_fe". Simulation only, nothing built.

Model    the casting and every mold piece are bodies of bricks (mold_fea_stack.Body). The casting shrinks freely by eps in all directions; what the mold does to that is solved.
         Casting to mold: points that only push, no gap to begin with, no friction (release coat; friction is the pull force's business, mold_gates.release_gate).
         Mold piece to mold piece: glued, which is the stiffest a bolted seam can be. A "foam" seam is a spring of E/t per mm2 that pushes only; "b": "^CAST" puts the strip between a piece and the casting.
         Creep is in the effective modulus E_MPa of the young concrete (ACI 209R), not stepped in time.
Result   the largest principal tension, per brick the worst layer, then the mean over the brick and those that share a face with it, as in mold_fea_stack. It includes the corners of
         openings, so it is larger than the hoop stress of a ring.
job:  "shrink_fe": {"cast": STL of the casting, "E_MPa", "eps", "mold_E_MPa": 2000, "cast_res": 6, "mold_res": 8, "half": "x" or "y" (only the + half, for a mold that is its own mirror image), "open_at_plane"?: regex of the parts that end at that plane in a seam that can move (without it that seam is glued), "skip": regex of parts left out (bench, rods), "report": mold_shrink.json,
      "foam": [{"a": regex, "b": regex, "t_mm", "E_MPa", "normal"?: [x, y, z] only faces along it, "sides_of"?: [x, y, z] only faces square to it, "box"?: [[x, y, z], [x, y, z]] only inside it}], "tensile_MPa", "margin",
      "hold_N_mm"?: 0.01 per node of the mold, with "ages": what keeps a loosened piece from floating,
      "slide"?: [{"a", "b", "gap_mm"}] seams without a bolt: the faces slide, and push only after the gap is used up}

Ages     With "ages" the casting is followed from final set on, step by step: it shrinks by itself (sealed), it and the mold warm up and cool down and do not expand alike, it gets stiffer and stronger.
         Each step adds stress with the stiffness of that hour (hypoelastic ageing), so strain from an hour when the concrete was soft stays cheap. Every step is a contact problem on the sum of all
         movements. Nothing relaxes unless "relax" says so; the mold never creeps (that is the stiff side). "release" takes parts or seams out at an hour; what they held springs back.
         Judged at every step: tension against the tensile strength of that hour, before a release too (a row "before" at the same hour).
      "ages": {"h": [hours after final set, rising, > 0], "eps": [own shrinkage since set], "E_MPa": [...], "tensile_MPa": [...], "cast_C": [T minus T at set], "mold_C": [same for the mold],
               "cte_cast": 1e-5, "cte_mold": 6.8e-5, "mold_C_by"?: {regex: [...]}, "relax"?: {"share", "tau_h"} (one Maxwell branch), "weight"?: {"kg_m3", "stands_on": regex, "gel_MPa"?} (the casting's own weight, from set on; these parts stand on the bench), "release"?: [{"at_h": an hour of the list, "parts"?: regex, "a"?, "b"?, "normal"?, "sides_of"?, "box"?: as for foam, "to"?: {"t_mm", "E_MPa", "squeeze_mm"?} what is left in the seam and how far it was squeezed, so that it pushes the pieces apart, "slack"?: true (bolts backed off, no gap: the faces still push, they no longer pull or hold sideways), "open_at_plane"?: regex}]}
      "gel_MPa": the weight comes on while the mix is that soft, in a step of its own that is not judged (a gel flows, it does not crack), so that the mold carries it and the concrete takes over
      what a release takes away. Without it the stiff concrete of the first hour gets all of it at once, as if nothing but the bench had held it.
      A part that is released touches nothing any more; a seam a|b that is released has a gap wider than any movement here ("b": "^CAST": the part lets go of the casting)."""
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


def wet_points(cast, parts, per_mm2=16.0, near=4.0, seed=7, seam=4.0):
    """rows like mold_gates.contacts for the faces of the mold that look at the casting, gap 0: the casting's mesh may come from a grid and stand a millimetre off.
    A face that looks at another piece less than `seam` away is a side of a seam and not wet, also where a bump of that grid reaches into it: such points held a key fast that was free"""
    import trimesh
    out = []
    whole = trimesh.util.concatenate(list(parts.values()))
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
            hit, rj, ht = whole.ray.intersects_location(p[j] + 1e-3 * nr[j], nr[j], multiple_hits=False)
            shut = np.zeros(len(j), bool)
            shut[rj] = (np.linalg.norm(hit - p[j][rj], axis=1) < seam) | ((whole.face_normals[ht] * nr[j][rj]).sum(1) > 0)        # near, or already inside the piece it touches
            j = j[~shut]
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


def plane_springs(B, axis, nn, loose=None):
    """stiffness that holds the faces on the plane of symmetry in that plane. Not those of the parts `loose` (regex): a part that ends in an open seam there, not a part cut in two"""
    import trimesh
    from scipy.sparse import csr_matrix
    K = csr_matrix((3 * nn, 3 * nn))
    for n, b in B.items():
        if loose and re.search(loose, n):
            continue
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
        K = K + Q
    return K.tocsr()


def pick(pair, P, N, r):
    """the contact points that a row with a, b (and normal, sides_of, box) names, either way round; "^CAST" as b: only where a part looks at the casting, else only mold on mold"""
    a, b = r["a"], r["b"]
    k = np.array([bool((re.search(a, x) and re.search(b, y)) or (re.search(a, y) and re.search(b, x))) for x, y in pair])
    w = np.array([p[1] == "CAST" for p in pair])
    k &= w if b == "^CAST" else ~w
    if r.get("normal"):
        k &= np.abs(N @ np.array(r["normal"], float)) > 0.9
    if r.get("sides_of"):
        k &= np.abs(N @ np.array(r["sides_of"], float)) < 0.5
    if r.get("box"):
        k &= ((P >= np.array(r["box"][0], float)) & (P <= np.array(r["box"][1], float))).all(1)
    return k


def model(parts, cast, q, log=lambda *a: None):
    """bodies, springs and unit stiffness of a casting on its mold"""
    Ec = float(q["E_MPa"])
    axis = {"x": 0, "y": 1}.get(q.get("half"))
    if axis is not None:
        parts = {n: h for n, h in ((n, halve(m, axis)) for n, m in parts.items()) if h is not None}
        cast = halve(cast, axis)
    B, first = {}, 0
    for n, m in {**parts, "CAST": cast}.items():
        b = S.Body(n, m, q.get("cast_res", 6.0) if n == "CAST" else q.get("mold_res", 8.0), Ec if n == "CAST" else q.get("mold_E_MPa", PETG_E_MPA), 0.2 if n == "CAST" else 0.38)
        b.first, b.rule = first, {}
        first += len(b.X)
        B[n] = b
    log(f"{len(B)} bodies, {sum(len(b.el) for b in B.values())} bricks")
    dry = MG.contacts(parts, per_mm2=float(q.get("per_mm2", 8.0))) if len(parts) > 1 else []
    wet = wet_points(cast, parts)
    sp = S.Springs(B, dry + wet, [], 0.0, 2.0, 0.0)
    w = np.array([p[1] == "CAST" for p in sp.pair])
    sp.gap[:] = 0.0
    sp.tied = ~w
    soft_mm2 = 0.0
    sp.dA = dA = np.concatenate([np.full(len(c["P"]), c["dA"]) for c in dry + wet])
    for r in q.get("foam", ()):
        k = pick(sp.pair, sp.P, sp.N, r)
        if not k.any():
            raise ValueError(f"shrink_fe.foam picks no seam: {r}")
        sp.k = np.where(k, dA * float(r["E_MPa"]) / float(r["t_mm"]), sp.k)
        sp.tied &= ~k
        soft_mm2 += float(dA[k].sum())
    for r in q.get("slide", ()):
        k = pick(sp.pair, sp.P, sp.N, r)
        if not k.any():
            raise ValueError(f"shrink_fe.slide picks no seam: {r}")
        sp.tied &= ~k
        sp.gap = np.where(k, float(r.get("gap_mm", 0.0)), sp.gap)
    X = np.vstack([b.X for b in B.values()])
    Y = X - X.mean(0)
    R = np.zeros((3 * first, 6))
    for d in range(3):
        R[d::3, d] = 1
    R[0::3, 3], R[1::3, 3], R[1::3, 4], R[2::3, 4], R[2::3, 5], R[0::3, 5] = -Y[:, 1], Y[:, 0], -Y[:, 2], Y[:, 1], -Y[:, 0], Y[:, 2]
    mid = (cast.bounds[0] + cast.bounds[1]) / 2
    mid[2] = cast.bounds[0][2]
    if axis is not None:
        mid[axis] = 0.0
    return B, sp, X, R, mid, axis, soft_mm2


def held(K0, B, axis, nn, loose=None, hold=1e-2):
    """the stiffness with a breath of ground under every node (`hold`, N/mm, for the mold: a loosened piece still hangs on slack bolts and sponge), and the plane of symmetry held"""
    from scipy.sparse import bsr_matrix
    k = np.full(nn, float(hold))
    k[B["CAST"].first:B["CAST"].first + len(B["CAST"].X)] = 1e-2
    K = (K0 + bsr_matrix((k[:, None, None] * np.eye(3)[None], np.arange(nn), np.arange(nn + 1)), shape=K0.shape)).tobsr((3, 3))
    return K if axis is None else (K + plane_springs(B, axis, nn, loose).tobsr((3, 3))).tobsr((3, 3))


def tension(c, v):
    """largest principal tension of the casting under the strained movement v: (per brick, averaged over the bricks that share a face; their centres)"""
    from scipy import ndimage
    t = c.stress(v, principal)
    V = np.zeros(c.occ.shape)
    V[tuple(c.el.T)] = t * c.frac[tuple(c.el.T)]
    cross = ndimage.generate_binary_structure(3, 1).astype(float)
    mean = (ndimage.convolve(V, cross, mode="constant") / np.maximum(ndimage.convolve(np.where(c.occ, c.frac, 0.0), cross, mode="constant"), 1.0))[tuple(c.el.T)]
    return mean, c.lo + (c.el + 0.5) * c.h


def spots(mean, xyz, n=12):
    top = []
    for i in np.argsort(-mean):
        if all(np.linalg.norm(xyz[i] - o[1]) > 40 for o in top):
            top.append((round(float(mean[i]), 3), xyz[i].round(1).tolist()))
        if len(top) == n:
            break
    return top


def solve(parts, cast, q, log=lambda *a: None):
    """parts: {name: mesh} of the mold, cast: mesh of the casting. -> {"max_tension_MPa", "at_mm", "held_fraction", ...}"""
    if q.get("ages"):
        return solve_ages(parts, cast, q, log)
    eps, Ec = float(q["eps"]), float(q["E_MPa"])
    B, sp, X, R, mid, axis, soft_mm2 = model(parts, cast, q, log)
    nn, c = len(X), B["CAST"]
    K0 = S._assemble(B, nn)
    K = held(K0, B, axis, nn, q.get("open_at_plane"))
    u0 = np.zeros((nn, 3))
    u0[c.first:c.first + len(c.X)] = -eps * (c.X - mid)
    u0 = u0.ravel()
    f = K0 @ u0                                                     # the casting without a mold goes to u0 and is free of stress there
    u, act = S.newton(K, sp, f, u0.copy(), sp.open(u0) < 0, R, log, 60, False, float(q.get("force_scale_n", 2500.0)))
    mean, xyz = tension(c, (u - u0).reshape(-1, 3))
    top = spots(mean, xyz)
    free = Ec * eps
    lev = {}
    for z in np.arange(np.floor(xyz[:, 2].min() / 60) * 60, xyz[:, 2].max(), 60):
        k = (xyz[:, 2] >= z) & (xyz[:, 2] < z + 60)
        if k.sum() > 20:
            lev[f"{z:.0f}"] = [round(float(mean[k].max()), 2), round(float(np.median(mean[k])), 2)]
    return {"max_tension_MPa": top[0][0], "at_mm": top[0][1], "spots": top, "by_level_max_median_MPa": lev, "p99_MPa": round(float(np.percentile(mean, 99)), 3), "p50_MPa": round(float(np.percentile(mean, 50)), 3), "held_fraction": round(top[0][0] / free, 3),
            "free_E_eps_MPa": round(free, 3), "bricks": {"casting": len(c.el), "all": sum(len(b.el) for b in B.values())}, "res_mm": [c.h, float(q.get("mold_res", 8.0))], "foam_cm2": round(soft_mm2 / 100, 1)}


def check_ages(a):
    """the lists of "ages" as arrays, or a ValueError that says what is wrong with them"""
    out = {k: np.asarray(a[k], float) for k in ("h", "eps", "E_MPa", "tensile_MPa", "cast_C", "mold_C")}
    n = len(out["h"])
    for k, v in {**out, **{f"mold_C_by {r}": np.asarray(w, float) for r, w in a.get("mold_C_by", {}).items()}}.items():
        if v.shape != (n,) or not np.isfinite(v).all():
            raise ValueError(f"shrink_fe.ages: {k} needs {n} numbers, one per hour")
    if not n or out["h"][0] <= 0 or (np.diff(out["h"]) <= 0).any():
        raise ValueError("shrink_fe.ages: h must rise, from above 0")
    for k in ("E_MPa", "tensile_MPa"):
        if (out[k] <= 0).any() or (np.diff(out[k]) < 0).any():
            raise ValueError(f"shrink_fe.ages: {k} must be positive and must not fall with age")
    for r in a.get("release", ()):
        if not np.isclose(out["h"], float(r["at_h"])).any():
            raise ValueError(f"shrink_fe.ages: release at {r['at_h']} h is not one of the hours")
        if not (r.get("parts") or r.get("open_at_plane") or (r.get("a") and r.get("b"))):
            raise ValueError("shrink_fe.ages: a release names parts, or a and b")
    return out


def solve_ages(parts, cast, q, log=lambda *a: None):
    """the same, followed through the hours (see the top). "max_tension_MPa" and "tensile_MPa" are those of the hour with the smallest margin; "steps" has them all"""
    a = q["ages"]
    A = check_ages(a)
    B, sp, X, R, mid, axis, soft_mm2 = model(parts, cast, {**q, "E_MPa": q.get("mold_E_MPa", PETG_E_MPA)}, log)
    nn, c = len(X), B["CAST"]
    Em = float(q.get("mold_E_MPa", PETG_E_MPA))
    ic = np.zeros(nn, bool)
    ic[c.first:c.first + len(c.X)] = True
    ic3 = np.repeat(ic, 3)
    K1 = S._assemble(B, nn) * (1.0 / Em)                            # all bodies with modulus 1; casting and mold share no node, so each row belongs to one of them
    row = np.repeat(ic, np.diff(K1.indptr))
    grow = lambda e: type(K1)((K1.data * np.where(row, e, Em)[:, None, None], K1.indices, K1.indptr), shape=K1.shape)
    rel = (X - mid)
    hot = {}                                                        # mold parts with a temperature of their own
    for n, b in B.items():
        if n != "CAST":
            hot[n] = next((np.asarray(v, float) for k, v in a.get("mold_C_by", {}).items() if re.search(k, n)), A["mold_C"])
    push = np.zeros(3 * nn)
    act = np.zeros(len(sp.k), bool)
    bench = None
    if a.get("weight"):
        from scipy.sparse import diags
        g = np.repeat(c.frac[tuple(c.el.T)] * c.h ** 3 * float(a["weight"]["kg_m3"]) * 9.81e-9 / 8, 8)
        np.add.at(push, 3 * (c.conn.ravel() + c.first) + 2, -g)
        foot = np.zeros(3 * nn)
        on = [b for n, b in B.items() if re.search(a["weight"]["stands_on"], n)]
        if not on:
            raise ValueError(f"shrink_fe.ages: no part {a['weight']['stands_on']!r} to stand on")
        for b in on:
            k = np.flatnonzero(b.X[:, 2] < b.X[:, 2].min() + 0.5) + b.first
            foot[3 * k + 2] = Em * b.h
        bench = diags(foot).tobsr((3, 3))
    share, tau = (float(a["relax"]["share"]), float(a["relax"]["tau_h"])) if a.get("relax") else (0.0, 1.0)
    u = np.zeros(3 * nn)
    w, wv = np.zeros(3 * nn), np.zeros(3 * nn)                      # stress at modulus 1 is the strain of these: the lasting part and the part that relaxes
    loose = q.get("open_at_plane")
    t0, last, steps, worst = 0.0, {"cast": 0.0}, [], None
    last.update({n: 0.0 for n in hot})

    def step(e_lasting, e_relax, fade, free, label, h, ft):
        nonlocal u, w, wv, act, worst
        e = e_lasting + e_relax
        K0 = grow(e)
        K = held(K0, B, axis, nn, loose, q.get("hold_N_mm", 1e-2))
        if bench is not None:
            K = (K + bench).tobsr((3, 3))
        old = w + fade * wv
        f = K0 @ (u + free) - K1 @ old + push                       # the ground and the plane of symmetry know the whole movement, the bodies only what is new
        start = sp.open(u + free) < 0 if h == A["h"][0] and label == "after" and not steps else act
        if not np.abs(f).max() > 1e-9 and not ((sp.gap < 0) & (sp.k > 0)).any():                            # nothing has moved yet
            v = u
        else:
            v, act = S.newton(K, sp, f, u + free, start, R, log, 60, False, float(q.get("force_scale_n", 500.0)))
        d = v - u - free
        if label == "gel":
            w, u = w + np.where(ic3, e, Em) * d, v
            return
        w = w + np.where(ic3, e_lasting, Em) * d
        wv = fade * wv + np.where(ic3, e_relax, 0.0) * d
        u = v
        mean, xyz = tension(c, ((w + wv) / c.E).reshape(-1, 3))
        top = spots(mean, xyz)
        r = {"h": h, "state": label, "max_tension_MPa": top[0][0], "at_mm": top[0][1], "tensile_MPa": round(float(ft), 3), "margin": round(float(ft) / max(top[0][0], 1e-6), 2), "p99_MPa": round(float(np.percentile(mean, 99)), 3), "p50_MPa": round(float(np.percentile(mean, 50)), 3), "spots": top[:8]}
        steps.append(r)
        log(f"{h:g} h {label}: {top[0][0]} MPa at {top[0][1]} of {ft:.2f}, margin {r['margin']}")
        if worst is None or r["margin"] < worst["margin"]:
            worst = {**r, "spots": top}

    if a.get("weight", {}).get("gel_MPa"):
        step(float(a["weight"]["gel_MPa"]), 0.0, 1.0, np.zeros(3 * nn), "gel", 0.0, 1.0)
    for i, h in enumerate(A["h"]):
        dt = h - t0
        free = np.zeros((nn, 3))
        now = float(a.get("cte_cast", 1e-5)) * A["cast_C"][i] - A["eps"][i]
        free[ic] = (now - last["cast"]) * rel[ic]
        last["cast"] = now
        for n, T in hot.items():
            b, now = B[n], float(a.get("cte_mold", 6.8e-5)) * T[i]
            free[b.first:b.first + len(b.X)] = (now - last[n]) * rel[b.first:b.first + len(b.X)]
            last[n] = now
        x = dt / tau
        mean_fade = (1 - np.exp(-x)) / x                            # of stress that comes in evenly over the step
        out = [r for r in a.get("release", ()) if np.isclose(float(r["at_h"]), h)]
        step(A["E_MPa"][i] * (1 - share), A["E_MPa"][i] * share * mean_fade, np.exp(-x), free.ravel(), "before" if out else "after", h, A["tensile_MPa"][i])
        if out:
            for r in out:
                if r.get("open_at_plane"):
                    loose = "|".join(f"(?:{v})" for v in (loose, r["open_at_plane"]) if v)
                    continue
                k = np.array([bool(re.search(r["parts"], x) or re.search(r["parts"], y)) for x, y in sp.pair]) if r.get("parts") else pick(sp.pair, sp.P, sp.N, r)
                if not k.any():
                    raise ValueError(f"shrink_fe.ages: release picks nothing: {r}")
                if r.get("slack"):
                    sp.tied &= ~k
                    sp.kt = np.where(k, 0.0, sp.kt)
                    continue
                sp.k = np.where(k, sp.dA * float(r["to"]["E_MPa"]) / float(r["to"]["t_mm"]) if r.get("to") else 0.0, sp.k)
                sp.gap = np.where(k, -float((r.get("to") or {}).get("squeeze_mm", 0.0)), sp.gap)
                sp.kt = np.where(k, 0.0, sp.kt)
                sp.tied &= ~k
            act = sp.open(u) < 0
            step(A["E_MPa"][i] * (1 - share), A["E_MPa"][i] * share, 1.0, np.zeros(3 * nn), "after", h, A["tensile_MPa"][i])
        t0 = h
    return {"max_tension_MPa": worst["max_tension_MPa"], "tensile_MPa": worst["tensile_MPa"], "at_mm": worst["at_mm"], "at_h": worst["h"], "state": worst["state"], "spots": worst["spots"], "steps": steps,
            "bricks": {"casting": len(c.el), "all": sum(len(b.el) for b in B.values())}, "res_mm": [c.h, float(q.get("mold_res", 8.0))], "foam_cm2": round(soft_mm2 / 100, 1)}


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
        r.update(more=more, margin=round(float(r.get("tensile_MPa", q.get("tensile_MPa", 0))) / max(r["max_tension_MPa"], 1e-6), 2))
    res["margin_wanted"] = float(q["margin"])
    res["sha"] = {MG.code(os.path.splitext(os.path.basename(p))[0]): MG.file_hash(p) for p in glob.glob(os.path.join(job["mold"], "*.stl")) if not re.search(q.get("skip", "^(HD|SEAL)"), os.path.basename(p))}
    res["note"] = "Simulation only, nothing built."
    with open(os.path.join(out, "mold_shrink.json"), "w") as f:
        json.dump(res, f, indent=1, default=float)
    return res
