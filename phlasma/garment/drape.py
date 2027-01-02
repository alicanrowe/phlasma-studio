"""verb `drape`: pattern job (clo/jobs format) -> sewn, simulated garment on the mannequin -> OBJ/GLB + stills + checks."""
import json
import os
import time
from collections import deque

import numpy as np

from . import mannequin as mq
from . import dress, looks, pattern, place
from .sim_xpbd import Cloth

DEFAULTS = dict(h=0.012, pose_from=50.0, pose_to=15.0, dt=1 / 480, iters=4, sew_s=2.0, pose_s=0.8, settle_s=0.6,
                density=0.95, render=True, views=["front", "34", "side", "back"], samples=96, size=[1080, 1350],
                device=None, color=None, mannequin_res=0.7)

LEATHER_RGB = {"oxblood": (0.085, 0.011, 0.013), "black": (0.014, 0.013, 0.013), "natural": (0.40, 0.21, 0.10)}


def _colour(job, o):
    if o.get("color"):
        return tuple(o["color"])
    lth = " ".join(p.get("leather", "") for p in job["patterns"]).lower()
    for k in ("oxblood", "black", "natural"):
        if k in lth:
            return LEATHER_RGB[k]
    return LEATHER_RGB["black"]


def _rgb(c):
    """(r,g,b) linear floats, or '#rrggbb' sRGB hex -> linear."""
    if isinstance(c, str):
        h = c.lstrip("#")
        v = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        return tuple(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v)
    return tuple(c)


def normal_field(X, tris, pid, bV):
    """Outward unit normals of the draped cloth surface, queryable anywhere near it (IDW of vertex normals).
    Oriented per piece by majority vote against the nearest-body direction, so arms next to a side seam
    can't flip them."""
    import trimesh
    from scipy.spatial import cKDTree
    VN = np.asarray(trimesh.Trimesh(X, tris, process=False).vertex_normals).copy()
    out = X - bV[cKDTree(bV).query(X)[1]]
    flip = (VN * out).sum(1) < 0
    for i in np.unique(pid):
        m = pid == i
        if flip[m].mean() > 0.5:
            VN[m] *= -1
    gt = cKDTree(X)

    def nf(P):
        P = np.atleast_2d(P)
        d, j = gt.query(P, k=4)
        w = 1.0 / np.maximum(d, 1e-5) ** 2
        n = (VN[j] * w[..., None]).sum(1)
        return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
    return nf


def _at_point(X, tris, M, at, fallback):
    """the draped position of a pattern point: barycentric inside the piece triangle that holds it (a vertex
    snap moves it by up to half the mesh spacing, enough to stack pencils 8 mm apart onto each other)"""
    o, n = M["offset"], len(M["uv"])
    T = tris[np.all((tris >= o) & (tris < o + n), axis=1)]
    if not len(T):
        return fallback
    A, B, C = (M["uv"][T[:, k] - o] for k in range(3))
    v0, v1, v2 = B - A, C - A, at - A
    den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    ok = np.abs(den) > 1e-12
    b1 = np.where(ok, (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / np.where(ok, den, 1), -1)
    b2 = np.where(ok, (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / np.where(ok, den, 1), -1)
    b0 = 1 - b1 - b2
    inside = (b0 >= -1e-6) & (b1 >= -1e-6) & (b2 >= -1e-6)
    if not inside.any():
        return fallback
    i = int(np.flatnonzero(inside)[0])
    return b0[i] * X[T[i, 0]] + b1[i] * X[T[i, 1]] + b2[i] * X[T[i, 2]]


def topstitch(P, nf, rows=(-0.003, 0.003), lift=0.0021, on=0.0035, off=0.002, body=None):
    """Dashed stitch rows either side of a seam/edge polyline, sitting on the cloth surface.
    body=(kdtree, V): where the cloth normal disagrees with the body-outward direction (on a weld the two panels'
    normals average out sideways) use the outward direction, else the rows' offset turns into depth and they merge."""
    P = np.asarray(P, float)
    if len(P) < 2:
        return []
    N = nf(P)
    if body is not None:
        o = P - body[1][body[0].query(P)[1]]
        o /= np.maximum(np.linalg.norm(o, axis=1, keepdims=True), 1e-9)
        bad = (N * o).sum(1) < 0.6
        N[bad] = o[bad]
    T = np.gradient(P, axis=0)
    S = np.cross(T, N)
    S /= np.maximum(np.linalg.norm(S, axis=1, keepdims=True), 1e-9)
    out = []
    for r in rows:
        Q = P + N * lift + S * r
        d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]
        s0 = 0.002
        while s0 + on < d[-1]:
            ss = np.linspace(s0, s0 + on, 3)
            out.append(np.c_[[np.interp(ss, d, Q[:, k]) for k in range(3)]].T)
            s0 += on + off
    return out


def weld(X, F, pairs, return_mask=False):
    """Merge sewn vertex pairs into one vertex (at their mean) so seams render as one continuous hide."""
    n = len(X)
    par = np.arange(n)

    def f(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a
    for a, b in pairs:
        ra, rb = f(a), f(b)
        if ra != rb:
            par[max(ra, rb)] = min(ra, rb)
    root = np.array([f(a) for a in range(n)])
    uniq, inv = np.unique(root, return_inverse=True)
    V = np.zeros((len(uniq), 3))
    np.add.at(V, inv, X)
    V /= np.bincount(inv)[:, None]
    F2 = inv[F]
    ok = (F2[:, 0] != F2[:, 1]) & (F2[:, 1] != F2[:, 2]) & (F2[:, 0] != F2[:, 2])
    if return_mask:
        return V, F2[ok], ok
    return V, F2[ok]


def seam_lines(X, pairs, seam_report, lift=0.0016):
    """One polyline per seam (mean of the two sides), lifted off the surface a touch; for welt/topstitch geometry."""
    lines, k = [], 0
    for s in seam_report:
        n = max(s["na"], s["nb"])
        pr = pairs[k:k + n]
        k += n
        if n < 2:
            continue
        P = (X[pr[:, 0]] + X[pr[:, 1]]) / 2
        if len(P) > 6:  # light 5-tap smoothing so a seam over a fold doesn't read as a torn edge
            d1, d2 = P[1:-1] - P[:-2], P[2:] - P[1:-1]
            cos = (d1 * d2).sum(1) / np.maximum(np.linalg.norm(d1, axis=1) * np.linalg.norm(d2, axis=1), 1e-12)
            keep = np.r_[True, cos < 0.8, True]  # corners (a dovetail shoulder) stay sharp
            keep = keep | np.r_[False, keep[:-1]] | np.r_[keep[1:], False]
            Q = P.copy()
            for _ in range(2):
                S = Q.copy()
                S[2:-2] = (Q[:-4] + Q[1:-3] + Q[2:-2] + Q[3:-1] + Q[4:]) / 5
                Q = np.where(keep[:, None], Q, S)
            P = Q
        lines.append({"pts": P, "kind": s.get("kind"), "nostitch": "collar" in s["a"] + s["b"], "a": s["a"]})
    return lines


def glue_pairs(G, X, pid, log, every=3, reach=0.07):
    """Pieces with no seam (patches such as elbow cups) or on an under-layer are stitched flat to the nearest piece
    they sit on, so they ride the garment instead of falling off."""
    from scipy.spatial import cKDTree
    seamed = set()
    for s in G["seam_report"]:
        seamed.update([s["a"], s["b"]])
    out = []
    for i, M in enumerate(G["meshes"]):
        lay = int(M["piece"].spec.get("layer", 0) or 0)
        if M["name"] in seamed and lay == 0:
            continue
        if M["piece"].spec.get("glue_exact"):  # held at its exact pattern point instead (patch_glue.py)
            continue
        own = np.nonzero(pid == i)[0]
        other = np.nonzero(pid != i)[0]
        gt = M["piece"].spec.get("glue_to")  # optional: glue only to pieces whose name starts with one of these (a chest pocket to the front, not the sleeve beside it)
        if gt:
            keep = np.array([any(G["meshes"][k]["name"].startswith(t) for t in gt) for k in range(len(G["meshes"]))])
            other = other[keep[pid[other]]]
        at = M["piece"].spec.get("glue_at")  # optional: held only round these points (a strap sewn at one end and snapped at the other), {"p": [x, y], "r": mm, "pull": [dx, dy]}
        if at:                              # the host vertex is looked up in the shared pattern frame, `pull` mm away, so the piece can be longer than what it spans and arch up
            uv = np.vstack([m["uv"] for m in G["meshes"]]) * 1000.0
            tree, got = cKDTree(uv[other]), 0
            for a in at:
                away = np.linalg.norm(uv[own] - a["p"], axis=1)
                idx = own[away < a["r"]] if away.min() < a["r"] else own[[away.argmin()]]  # a coarse mesh may have no vertex that close
                if away.min() > a["r"] + 20.0:
                    raise ValueError(f"{M['name']}: glue_at point {a['p']} is not on the piece")
                j = tree.query(uv[idx] + np.asarray(a.get("pull", (0.0, 0.0)), float))[1]
                out += list(zip(idx, other[j]))
                got += len(idx)
            log("glue", piece=M["name"], layer=lay, pairs=got)
            continue
        tree = cKDTree(X[other])
        idx = own[::every] if lay != 0 else own  # outside patches (pockets) are stitched flat all over
        within = M["piece"].spec.get("glue_in")  # optional: outlines on the piece, mm; held only inside them and free in between (a strap: its sewn end and its button end)
        if within:
            at = np.asarray(M["uv"], float) * 1000.0
            idx = own[np.any([_in_poly(at, np.asarray(q, float)) for q in within], 0)]
            if not len(idx):
                raise ValueError(f"{M['name']}: no vertex lies inside glue_in")
        d, j = tree.query(X[idx])
        ok = d < reach
        out += list(zip(idx[ok], other[j[ok]]))
        log("glue", piece=M["name"], layer=lay, pairs=int(ok.sum()))
    return np.array(out, int).reshape(-1, 2)


def off_seams(glue, pairs, n):
    """glue without the pairs whose two points a seam already joins. Glue keeps its points one layer (4.5 mm) apart and the seam pulls the same two
    together, so neither holds: on a fine coat such points of the lapel seams stayed 3 to 4 mm open and the leather beside them took the peak stretch
    (1 Jan 2027)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    p = np.asarray(pairs, int).reshape(-1, 2)
    root = connected_components(coo_matrix((np.ones(len(p)), (p[:, 0], p[:, 1])), shape=(n, n)), directed=False)[1]
    return glue[root[glue[:, 0]] != root[glue[:, 1]]]


def _crease_limits(meshes):
    """Per vertex, the fold in degrees above which a piece keeps its starting fold (spec crease_deg; inf = none). With spec
    crease_in, outlines on the piece in mm, only folds wholly inside one of them stay; the rest of the piece rests flat."""
    out = []
    for M in meshes:
        spec, uv = M["piece"].spec, np.asarray(M["uv"], float) * 1000.0
        lim = np.full(len(uv), float(spec.get("crease_deg") or np.inf))
        within = spec.get("crease_in")
        if within:
            keep = np.any([_in_poly(uv, np.asarray(q, float)) for q in within], 0)
            if not keep.any():
                raise ValueError(f"{M['name']}: no vertex lies inside crease_in")
            lim[~keep] = np.inf
        out.append(lim)
    return np.concatenate(out)


def _in_poly(P, Q):
    """Which points (n, 2) lie inside the closed polygon Q (m, 2): even-odd rule."""
    a, b = Q, np.roll(Q, -1, 0)
    up = (a[:, 1] > P[:, 1:2]) != (b[:, 1] > P[:, 1:2])
    x = a[:, 0] + (P[:, 1:2] - a[:, 1]) * (b[:, 0] - a[:, 0]) / np.where(b[:, 1] == a[:, 1], 1.0, b[:, 1] - a[:, 1])
    return (up & (P[:, :1] < x)).sum(1) % 2 == 1


def skip_seams(names, skip, a, b):
    """Which seams (piece numbers a[i], b[i]) bend_seam_flat_skip leaves out. An entry is the start of a piece name (every seam of that piece:
    a collar on its stand is no flat seam) or two of them (the seams between those pieces: a sleeve meets the body at an angle, but its own
    long seams are flat)."""
    out = np.zeros(len(a), bool)
    for q in skip or ():
        u, v = (q, "") if isinstance(q, str) else q
        A, B = (np.array([n.startswith(w) for n in names]) for w in (u, v))
        out |= (A[a] & B[b]) | (A[b] & B[a])
    return out


def _runs(edges):
    """split mesh edges (k, 2) into joined-up runs: two pieces may share two seams, one on each side of a sleeve"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    u, e = np.unique(edges, return_inverse=True); e = e.reshape(-1, 2)
    lab = connected_components(coo_matrix((np.ones(len(e)), e.T), shape=(len(u),) * 2), directed=False)[1][e[:, 0]]
    return [np.flatnonzero(lab == k) for k in np.unique(lab)]


def _stack(hinges, uv, X):
    """arguments of SeamBending for several sets of hinges at once: a garment has one SeamBending"""
    H, G, turn, flat = (np.concatenate(z) for z in zip(*hinges))
    return H, uv, X, G, turn, flat


def left_alone(job, names):
    """(piece, piece) pairs that cloth_contact.py treats on their own, in two sets. ordered: pairs with a stated order, kept closer than the
    full gap. skipped: pairs it leaves alone, which are covered pairs (a collar swinging down changes sides on purpose) and, when the job names
    its contact_pairs = [[piece name, piece name], ...], every pair that is not on that list, ordered or not (safe beside hold_order, whose
    layers start closer than the contact gap)."""
    num = {n: i for i, n in enumerate(names)}
    ordered = {(num[a], num[b]) for q in job.get("order") or [] for a in q for b in q if a != b}
    skipped = {(num[a], num[b]) for r in job.get("cover") or [] for a in r["over"] for b in r["under"]}
    want = job.get("contact_pairs")
    if want:
        bad = sorted({n for q in want for n in q} - set(num))
        if bad:
            raise ValueError(f"contact_pairs: no piece named {bad}")
        on = {(num[a], num[b]) for a, b in want} | {(num[b], num[a]) for a, b in want}
        skipped |= {(i, j) for i in num.values() for j in num.values() if i != j and (i, j) not in on}
    return ordered, skipped


def faced(Gv, meshes, pid, uv):
    """spec faced = {"G": N*m, "poly": [[x, y], ...] pattern mm}: a part of a piece that is two layers, such as a faced lapel cut in one with
    its front, bends with its own flexural rigidity G (only with sim bend_G). Gv per vertex, changed in place."""
    for i, M in enumerate(meshes):
        fa = M["piece"].spec.get("faced")
        if fa:
            own = np.nonzero(pid == i)[0]
            inside = _in_poly(uv[own] * 1000.0, np.asarray(fa["poly"], float))
            if not inside.any():
                raise ValueError(f"{M['name']}: the faced area holds no mesh point")
            Gv[own[inside]] = float(fa["G"])


def tie_pairs(G, ties, log=print):
    """job["point_ties"] = [{"a": piece name, "b": piece name, "pts": [[xa, ya, xb, yb], ...] in pattern mm}]: fastenings that are not
    edge seams (a closed zip, snaps). Each point pair is snapped to the nearest mesh vertex of its piece. (k, 2) vertex ids."""
    from scipy.spatial import cKDTree
    M = {m["name"]: m for m in G["meshes"]}
    out = []
    for t in ties or []:
        a, b, P = M[t["a"]], M[t["b"]], np.asarray(t["pts"], float).reshape(-1, 4) / 1000.0
        out.append(np.unique(np.c_[a["offset"] + cKDTree(a["uv"]).query(P[:, :2])[1], b["offset"] + cKDTree(b["uv"]).query(P[:, 2:])[1]], axis=0))
        log("point_ties", a=t["a"], b=t["b"], pairs=len(out[-1]))
    return np.vstack(out).astype(int) if out else np.zeros((0, 2), int)


def _part_texture(gm, key):
    """(uv, png path) for a textured CAD part, so the render shows its real grain/etch; None when untextured"""
    import tempfile
    m = getattr(gm.visual, "material", None)
    uv = getattr(gm.visual, "uv", None)
    img = None if m is None else (getattr(m, "baseColorTexture", None) or getattr(m, "image", None))
    if img is None or uv is None or len(uv) != len(gm.vertices):
        return None
    d = os.path.join(tempfile.gettempdir(), "phlasma_tex")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "".join(c if c.isalnum() else "_" for c in key) + ".png")
    if not os.path.exists(path):
        img.convert("RGB").save(path)
    return np.asarray(uv, float), path


def _cut_keep(m, pnt, nrm):
    """keep the part of m on the +nrm side of a plane; untouched (texture kept) when it doesn't cross the plane"""
    s = (np.asarray(m.vertices) - pnt) @ nrm
    if (s >= 0).all():
        return m, True
    if (s < 0).all():
        return None, False
    for cap in (True, False):  # capping needs a watertight part; open CAD shells are cut without a cap
        try:
            r = m.slice_plane(pnt, nrm, cap=cap)
            if r is not None and len(r.faces):
                return r, False
        except Exception:
            pass
    keep = s >= 0  # last resort: drop the faces whose vertices are all inside
    f = np.asarray(m.faces)
    m = m.copy()
    m.update_faces(keep[f].any(1))
    m.remove_unreferenced_vertices()
    return m, False

def _part_color(gm):
    """a CAD part's base colour (0-1 sRGB): the texture's mean when it has one (wood, etched steel), else its factor"""
    m = getattr(gm.visual, "material", None)
    if m is None:
        return None
    img = getattr(m, "baseColorTexture", None)
    if img is None:
        img = getattr(m, "image", None)
    if img is not None:
        try:
            a = np.asarray(img.convert("RGB").resize((64, 64)), float) / 255.0
            return a.reshape(-1, 3).mean(0)
        except Exception:
            pass
    try:
        return np.asarray(m.main_color[:3], float) / 255.0
    except Exception:
        return None


def _closeup(c, meshes, sk, tgt, hgt, size, lens, px):
    """c: {"pieces": [names or bases], "part": [x0, y0, x1, y1] of their box (default all), "view", "pad"} -> (crop, full size) so
    that the crop's longer side is px pixels. It follows the pieces, so the same setting frames every version of a garment."""
    from phlasma.core.render import frame_box
    P = [sk.surf(i, sk.parts[i].uv)[0] for i, M in enumerate(meshes) if {M["name"], M["piece"].spec.get("base")} & set(c["pieces"])]
    if not P:
        raise ValueError(f"closeup: no piece called {c['pieces']}")
    x0, y0, x1, y1 = frame_box(np.vstack(P), c.get("view", "front"), tgt, hgt, size, lens, c.get("pad", 0.06))
    a = c.get("part", (0, 0, 1, 1))
    w, h = x1 - x0, y1 - y0
    box = (x0 + a[0] * w, y0 + a[1] * h, x0 + a[2] * w, y0 + a[3] * h)
    k = px / max((box[2] - box[0]) * size[0], (box[3] - box[1]) * size[1])
    return box, (round(size[0] * k), round(size[1] * k))


def _dressed(job, o, G, X, tris, pid, bVp, bF, n_body, dev, out, log):
    """the clean render path: items from dress.py, dark_product light rig; returns the files it wrote"""
    mat = o.get("material") or job.get("material") or "leather"
    thick = float(o.get("thickness_mm", 1.3 if mat == "leather" else 0.9)) / 1000.0
    tones, tmat = {}, {}
    for k, v in (o.get("tones") or {}).items():
        if isinstance(v, dict):
            tmat[k], v = v.get("mat", mat), v["color"]
        tones[k] = _rgb(v)
    stitch = _rgb(o["stitch"]) if o.get("stitch") else None
    if o.get("finish"):  # edge finish and thread (dress.dress), as a dict or a JSON file
        job = {**job, "finish": o["finish"] if isinstance(o["finish"], dict) else json.load(open(o["finish"]))}
    items, sk = dress.dress(job, G, X, tris, pid, thick, bVp[:n_body], _colour(job, o), mat, stitch, tones, tmat, _rgb,
                           h=float(o.get("skin_h", 0.003)), log=log)
    V = np.vstack([it["V"] for it in items if it.get("frame") is not False])
    items.insert(0, {"name": "mannequin", "V": bVp, "F": bF, "mat": "mannequin", "frame": False,
                     "color": tuple(o.get("mannequin_color", (0.30, 0.30, 0.31)))})
    lo, hi = V.min(0), V.max(0)
    full = o.get("frame", "garment") == "full"
    tgt, hgt = ((0, 0, 1.02), 1.95) if full else ((lo + hi) / 2, (hi[2] - lo[2]) * 1.2)
    if o.get("fit"):  # [top, bottom]: where the garment starts and ends, as fractions of the frame (to match a product photo)
        a, b = o["fit"]
        frame = (hi[2] - lo[2]) / (b - a)
        tgt, hgt = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, hi[2] + (a - 0.5) * frame), 0.84 * frame
    if o.get("items_dump"):
        import pickle
        with open(o["items_dump"], "wb") as fh:
            pickle.dump({"items": items, "target": tgt, "height": hgt, "n_body": n_body}, fh)
    if o.get("items_only"):
        return {}
    from phlasma.core.render import render_views
    kw = dict(target=tgt, height=hgt, device="cpu" if str(dev) == "cpu" else None, log=log, style=o.get("style", "dark_product"),
              mats=o.get("mats", {"leather": "steerhide"}), floor=False, ground=o.get("ground", "#000000"),
              lens=float(o.get("lens", 85)), exposure=float(o.get("exposure", 0.0)))
    imgs = render_views(items, out, o["views"], size=tuple(o["size"]), samples=o["samples"], **kw)
    for nm, c in (o.get("closeups") or {}).items():
        box, size = _closeup(c, G["meshes"], sk, tgt, hgt, o["size"], kw["lens"], int(o.get("closeup_px", 1600)))
        imgs += render_views(items, out, (c.get("view", "front"),), size=size, samples=o["samples"], crop=box, prefix=nm, **kw)
    return {"views": [os.path.basename(p) for p in imgs]}


def drape(job, out, log, **opts):
    """Sew and drape a 2D pattern job on the mannequin; outputs garment.obj, stills and seam/penetration/stretch checks."""
    job = pattern.with_starts(job)
    o = {**DEFAULTS, **(job.get("sim") or {}), **opts}
    import warp as wp
    wp.init()
    dev = o["device"] or ("cuda" if wp.is_cuda_available() else "cpu")
    o = {**looks.look(job, {**o, "gpu": str(dev) != "cpu"}), **o}
    T = {}
    t = time.time()
    G = o.get("built") or pattern.build(job, h=o["h"], log=log)  # built: meshes already made (block.py keeps one topology across edits)
    if o.get("from_state") and not o.get("built"):
        with np.load(o["from_state"]) as z:
            here = np.vstack([M["uv"] for M in G["meshes"]])
            if "uv" in z.files and (z["uv"].shape != here.shape or np.abs(z["uv"] - here).max() > 1e-6):
                pattern.adopt(G, z)
                log("mesh_from_state", why="the mesher placed inner points differently here")
    for s in G["seam_report"]:
        if abs(s["La_mm"] - s["Lb_mm"]) > max(3.0, 0.04 * max(s["La_mm"], s["Lb_mm"])):
            log("seam_length_mismatch", "warn", **s)
    T["mesh"] = time.time() - t
    t = time.time()
    mq.STANCE_DEG = float(o.get("stance_deg", job.get("stance_deg", 0.0)) or 0.0)
    if job.get("pose_arms"):  # the body's arms are put where the start shapes have their sleeves, before anything else, and stay there
        if not o.get("body") or o.get("pose_body") or o.get("arm_pose"):
            raise ValueError("pose_arms needs a mesh `body`, and replaces pose_body and arm_pose")
        from .arm_pose import posed_file
        o["body"] = posed_file(o["body"], job["pose_arms"], out)
    if o.get("body"):  # a mesh body (npz, e.g. the CC0 MakeHuman body) instead of the parametric mannequin; pose_from = its own arm angle
        o["pose_from"] = mq.use_body(o["body"])
        log("body", path=o["body"], arm_angle=round(o["pose_from"], 1))
        if job.get("pose_arms"):  # no sweep, whatever pose_to and pose_s say
            o["pose_to"], o["pose_s"] = o["pose_from"], 0.0
    else:
        mq.use_body(None)
    mq.set_arm_pose(o.get("arm_pose"), o["pose_to"])  # "down": arms hang at the sides (mesh bodies)
    bV, bF = mq.build_mesh(o["mannequin_res"], o["pose_from"])
    n_body = len(bV)  # mannequin only (colliders added below are not drawn)
    W = mq.arm_weights(bV, o["pose_from"])
    grow = None
    if o.get("colliders"):  # static props the cloth rests on (tools in a pocket...): boxes grown out of the body
        import trimesh as _tm
        nb0 = len(bV)
        CV, CFs, anc = [], [], []
        for c in o["colliders"]:
            bx = _tm.creation.box(extents=c["size"])  # size = (radial, across, along) before rotation
            a = np.radians(c.get("rot_z", 0.0))
            R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
            v = bx.vertices @ R.T + np.asarray(c["at"], float)
            out = R @ np.array([1.0, 0, 0]) * (1 if c.get("outward", "+x") == "+x" else -1)
            A = np.asarray(c["at"], float) - out * c["size"][0] / 2
            CFs.append(bx.faces + nb0 + sum(len(x) for x in CV))
            CV.append(v)
            anc.append(np.repeat(A[None], len(v), 0))
        CV, anc = np.vstack(CV), np.vstack(anc)
        bF = np.vstack([bF] + CFs)
        W = {k: np.r_[w, np.zeros(len(CV))] for k, w in W.items()}
        grow = lambda f: np.vstack([bV[:nb0], anc + (CV - anc) * f])
        bV = grow(1.0)
    if o.get("under"):  # garments already draped underneath (layering a whole fit): static colliders grown out
        # from the body during the sew phase, each one offset outward by its leather plus the patches on it
        from scipy.spatial import cKDTree as _KD
        nb0 = len(bV)
        UV_, UF_, UN_ = [], [], []
        for u in o["under"]:
            d_ = np.load(u["state"])
            Xu, Fu = d_["X"], d_["tris"]
            nfu = normal_field(Xu, Fu, d_["piece"], bV[:nb0])
            Nu = nfu(Xu)
            Xu = Xu + Nu * float(u.get("offset_mm", 6.0)) / 1000.0
            # the body collision is signed by face winding: wind every face of the garment outward (mirrored pieces
            # come in reversed), or cloth beside it reads as inside and is thrown through
            Fu = np.asarray(Fu).copy()
            fn = np.cross(Xu[Fu[:, 1]] - Xu[Fu[:, 0]], Xu[Fu[:, 2]] - Xu[Fu[:, 0]])
            flip = (fn * Nu[Fu].mean(1)).sum(1) < 0
            Fu[flip] = Fu[flip][:, [0, 2, 1]]
            UN_.append(Nu)
            UF_.append(Fu + len(bV) + sum(len(x) for x in UV_))
            UV_.append(Xu)
            for mp in u.get("meshes") or []:  # rigid parts worn with it (tools in its pockets), already in place
                import trimesh as _tm
                mm_ = _tm.load(mp, force="mesh", process=False)
                grow_mm = float(u.get("mesh_offset_mm", 1.0)) / 1000.0
                Vm = np.asarray(mm_.vertices, float) + np.asarray(mm_.vertex_normals, float) * grow_mm
                UF_.append(np.asarray(mm_.faces) + len(bV) + sum(len(x) for x in UV_))
                UV_.append(Vm)
                UN_.append(np.asarray(mm_.vertex_normals, float))
        UV_ = np.vstack(UV_)
        if o.get("under_hull", True):  # open cloth makes a poor signed collider (a point beside it can read as
            # inside): wrap everything under into one closed radial hull round the torso axis instead
            UV_, Fh, Nh = radial_hull(UV_, **(o.get("under_hull") if isinstance(o.get("under_hull"), dict) else {}))
            UF_ = [Fh + len(bV)]
            UN_ = [Nh]
            log("under_hull", verts=int(len(UV_)), faces=int(len(Fh)))
        under_pts = (UV_.copy(), np.vstack(UN_))
        uanc = bV[:nb0][_KD(bV[:nb0]).query(UV_)[1]]
        base_grow = grow
        bF = np.vstack([bF] + UF_)
        W = {k: np.r_[w, np.zeros(len(UV_))] for k, w in W.items()}
        nprev = len(bV)
        def grow(f, _bg=base_grow, _n=nprev):
            head = _bg(f) if _bg else bV0[:_n]
            return np.vstack([head, uanc + (UV_ - uanc) * f])
        bV0 = bV
        bV = grow(1.0)
        log("under", garments=len(o["under"]), verts=int(len(UV_)))
    T["mannequin"] = time.time() - t
    t = time.time()
    Xs = place.place(G["meshes"], o["pose_from"], log=log)
    X = np.vstack(Xs)
    if o.get("start_X") is not None:  # warm start from an earlier drape of the same topology
        X = np.asarray(o["start_X"], float)
    if o.get("under"):  # start every piece OUTSIDE the garments under it: a hem placed inside a flared leg is caught
        # on the wrong side as the collider grows, and the whole garment is dragged apart
        from scipy.spatial import cKDTree as _KD2
        Pu, Nu = under_pts
        dd, jj = _KD2(Pu).query(X)
        hgt = ((X - Pu[jj]) * Nu[jj]).sum(1)
        need = float(o.get("under_start_mm", 10.0)) / 1000.0
        inside = (hgt < need) & (dd < 0.08)
        X[inside] += Nu[jj[inside]] * (need - hgt[inside])[:, None]
        log("under_start", moved=int(inside.sum()), max_mm=round(float(((need - hgt[inside]).max() if inside.any() else 0) * 1000), 1))
    uv = np.vstack([M["uv"] for M in G["meshes"]])
    tris = np.vstack([M["tris"] + M["offset"] for M in G["meshes"]])
    pid = np.concatenate([np.full(len(M["uv"]), i) for i, M in enumerate(G["meshes"])])
    glue = glue_pairs(G, X, pid, log)
    glue, had = off_seams(glue, G["pairs"], len(X)), len(glue)
    if len(glue) < had:
        log("glue_off_seams", dropped=had - len(glue))
    glue_kw = {}
    tp = tie_pairs(G, job.get("point_ties"), log)
    started = np.array([bool(M["piece"].spec.get("start") and not M["piece"].spec.get("glue_at")) for M in G["meshes"]])[pid]
    if len(tp) or (len(glue) and started.any()):  # ties, and glue between pieces with a start shape, hold their starting
        # distance; other glue keeps the one-layer gap (pulling a vertex to 4.5 mm from one 7 mm off beside it stretches both)
        glue = np.vstack([glue, tp]).astype(int)
        gap0 = np.linalg.norm(X[glue[:, 0]] - X[glue[:, 1]], axis=1)
        gap0[:len(glue) - len(tp)][~started[glue[:len(glue) - len(tp)]].all(1)] = 0.0045
        glue_kw = dict(glue_gap=gap0)
    if o.get("from_state"):  # re-render a finished drape (new colourway/lighting) without re-simulating
        X = np.load(o["from_state"])["X"]
    stiff = np.array([float(G["meshes"][i]["piece"].spec.get("stiff", 1.0)) for i in pid])
    bend_kw = {}
    if not o.get("bend_G") and (o.get("bend_G_collar") or o.get("bend_G_lapel")):
        raise ValueError("bend_G_collar / bend_G_lapel only work together with bend_G: without it the cloth has no real bending")
    if o.get("bend_G"):
        # Real bending: linear hinge model of Bergou 2006 (fabric_calib), flexural rigidity bend_G [N*m] from a measured or
        # sourced band (e.g. examples/cad/ikiya/reports/collar_band.md). bend_G_collar overrides it on pieces whose spec
        # has stiff > 1. The old per-piece stiff factor was a stand-in for missing bending, so it is switched off here.
        # The old cross springs stay on (bend_keep_cross=false turns them off): without them the sewn jacket tears at the seams
        # even at G=1e-9 (23 Dec: stretch p95 14.7 % vs 4.5 % at h=0.008 on CPU, tower GPU 11-13 %).
        from .fabric_calib import CLOTH_Q_SCALE
        Gv = np.full(len(X), float(o["bend_G"]))
        if o.get("bend_G_collar"):
            Gv[stiff > 1.0] = float(o["bend_G_collar"])
        if o.get("bend_G_lapel"):  # lapel facing/interfacing: its own flexural rigidity, on pieces whose base is "lapel"
            lp = np.array([G["meshes"][i]["piece"].spec.get("base") == "lapel" for i in pid])
            Gv[lp] = float(o["bend_G_lapel"])
        if o.get("bend_G_double"):  # opt-in: welts and zip facings are two sheets
            from .double_layer import doubled
            two = doubled(G["meshes"], job.get("lines"), pid, uv)
            Gv[two] = np.maximum(Gv[two], float(o["bend_G_double"]))
            log("bend_double", vertices=int(two.sum()), G=float(o["bend_G_double"]))
        faced(Gv, G["meshes"], pid, uv)
        stiff = np.ones_like(stiff)
        bend_kw = dict(bending="quadratic", G=Gv * CLOTH_Q_SCALE, keep_cross=bool(o.get("bend_keep_cross", True)))
        log("bend", G=o["bend_G"], G_collar=o.get("bend_G_collar"), scale=CLOTH_Q_SCALE)
    elif any(M["piece"].spec.get("faced") for M in G["meshes"]):
        log("faced_ignored", level="warn", why="a faced area needs bend_G: without it the cloth has no real bending")
    cl = Cloth(X, uv, tris, pid, G["pairs"], grow(0.05) if grow and not o.get("from_state") else bV, bF,
               density=o["density"], device=dev, log=log, glue=glue, stiff=stiff, graph=o.get("graph"), **glue_kw, **bend_kw)
    if any(M["piece"].spec.get("glue_exact") for M in G["meshes"]):
        from .patch_glue import PatchGlue
        cl.patch = PatchGlue(cl, G["meshes"], X if not o.get("from_state") else np.vstack(Xs), log=log)
        glue = np.vstack([glue, cl.patch.pairs]).astype(int)  # the renderer lays every glued piece flat on its host
    hinges = []  # (stencils, stiffness, turn in degrees, rests flat) of every seam and fold that carries bending
    if o.get("bend_seam") and o.get("bend_G"):
        # Stiff junction between a stand collar (a piece with stiff > 1) and the neckline: quadratic bending across the seam
        # with a REST ANGLE taken from the placed pattern (ASSUMED), turned by bend_seam_dtheta degrees. Plain seam ties are
        # free hinges, so a stiff collar otherwise hangs from the neckline instead of standing (23 Dec).
        from .fabric_calib import CLOTH_Q_SCALE, SeamBending, seam_hinges
        flange = np.array([float(M["piece"].spec.get("stiff", 1.0)) > 1.0 for M in G["meshes"]])
        H6 = seam_hinges(tris, pid, G["pairs"], flange, X)
        Gs = float(o.get("bend_seam_G") or o.get("bend_G_collar") or o["bend_G"])
        if len(H6):
            hinges.append((H6, np.full(len(H6), Gs * CLOTH_Q_SCALE), np.full(len(H6), float(o.get("bend_seam_dtheta", 0.0))), np.zeros(len(H6), bool)))
            cl.sbend = SeamBending(cl, H6, uv, X, *hinges[0][1:3])
        log("bend_seam", rest_deg=[round(float(np.percentile(cl.sbend.rest_deg, q)), 1) for q in (5, 50, 95)] if len(H6) else None, hinges=int(len(H6)), G=Gs, dtheta_deg=float(o.get("bend_seam_dtheta", 0.0)))
    crease = _crease_limits(G["meshes"])
    if o.get("bend_G") and np.isfinite(crease).any():  # spec crease_deg: folds sharper than this in the start shape stay folded at rest
        from .fabric_calib import CLOTH_Q_SCALE, SeamBending, crease_hinges
        Hc = crease_hinges(cl, tris, X, crease)
        if len(Hc):
            hinges.append((Hc, Gv[Hc[:, :4]].min(1) * CLOTH_Q_SCALE, np.zeros(len(Hc)), np.zeros(len(Hc), bool)))
            cl.sbend = SeamBending(cl, *_stack(hinges, uv, X))
        log("crease", hinges=int(len(Hc)))
    if job.get("order"):  # which overlapping piece lies on top: lists of names, lowest first
        from .layer_order import LayerOrder
        cl.order = LayerOrder(cl, G["meshes"], job["order"], X, both=bool(o.get("order_both")))
        log("order", pairs=cl.order.n)
    if job.get("cover"):  # pieces that swing down onto others (a collar leaf on the fronts): contact found as they move
        from .layer_contact import LayerContact
        cl.order = LayerContact(cl, G["meshes"], job["cover"], inner=getattr(cl, "order", None))
    if job.get("hold_order"):  # every sheet stays on the side of the others it starts on (pieces with a start shape)
        from .start_order import StartOrder
        cl.order = StartOrder(cl, G["meshes"], X, bV, bF, inner=getattr(cl, "order", None), **(job["hold_order"] if isinstance(job["hold_order"], dict) else {}))
        log("hold_order", pairs=cl.order.n)
    if o.get("contact_all") or job.get("contact_pairs"):  # opt-in: no piece may pass through another one, or only those named in contact_pairs
        from .cloth_contact import ClothContact, stated_sides
        names = [M["name"] for M in G["meshes"]]
        ordered, skipped = left_alone(job, names)
        held = ordered - skipped  # kept a little closer than their own rule keeps them
        cl.contact = ClothContact(cl, tris, pid, skipped, held=held, near=float(o.get("contact_near", 0.0015)), sides=stated_sides(job.get("order"), names, X, tris, pid))
        # Flat pieces wrapped round the body may have to pass each other while the seams pull in; pieces that start from their 3D shape are already in order
        cl.contact.final = int(o.get("contact_final", 1 if o.get("contact_all") else 0))  # contact after the last body push of each step
        cl.contact.always = all(M["piece"].spec.get("start") for M in G["meshes"])
        log("contact_all" if not job.get("contact_pairs") else "contact_pairs", stacked_pairs=len(held), left_to_other_rules=len(skipped))
    if o.get("bend_seam_flat") and o.get("bend_G"):
        # Every seam carries bending too, at rest flat: a sewn and pressed seam is no weaker in bending than the sheet beside it (its allowances
        # double it), while plain seam ties are free hinges, so two stiff panels meet in a sharp fin. Value = flexural rigidity [N*m].
        from .fabric_calib import CLOTH_Q_SCALE, SeamBending, seam_hinges
        H6 = [seam_hinges(tris, pid, G["pairs"], np.arange(len(G["meshes"])) == i) for i in range(len(G["meshes"]))]
        H6 = np.vstack([h[pid[h[:, 4]] > i] for i, h in enumerate(H6) if len(h)])  # each seam once
        H6 = H6[~skip_seams([M["name"] for M in G["meshes"]], o.get("bend_seam_flat_skip"), pid[H6[:, 0]], pid[H6[:, 4]])]
        if len(H6):
            held = {tuple(sorted(e)) for h in hinges for e in np.vstack([h[0][:, [0, 1]], h[0][:, [4, 5]]]).tolist()}  # the collar seam above keeps its own angle
            H6 = H6[[tuple(sorted(e)) not in held for e in H6[:, :2].tolist()]]
            hinges.append((H6, np.full(len(H6), float(o["bend_seam_flat"]) * CLOTH_Q_SCALE), np.zeros(len(H6)), np.ones(len(H6), bool)))
            n0, names, creases = sum(len(h[0]) for h in hinges[:-1]), [M["name"] for M in G["meshes"]], []
            for *two, deg in o.get("bend_seam_crease") or ():  # [[piece, piece, degrees off flat], ...]: seams pressed to a crease, as stiff as the rest
                pa, pb = pid[H6[:, 0]], pid[H6[:, 4]]; i = np.flatnonzero(skip_seams(names, [two], pa, pb))
                for q in {tuple(sorted(p)) for p in zip(pa[i].tolist(), pb[i].tolist())}:
                    j = i[[tuple(sorted(p)) == q for p in zip(pa[i].tolist(), pb[i].tolist())]]
                    for s in _runs(H6[j][:, :2]): creases.append((n0 + j[s], float(deg)))
            cl.sbend = SeamBending(cl, *_stack(hinges, uv, X), crease=creases)  # with the collar seam and the kept folds, which it used to replace
        log("bend_seam_flat", hinges=int(len(H6)), G=float(o["bend_seam_flat"]))
    T["setup"] = time.time() - t
    t = time.time()
    dt = o["dt"]
    _pb = None
    if o.get("pose_body"):  # opt-in: final pose = this npz (same topology as `body`, e.g. arms down); arms blend linearly from the rest body as the pose angle runs pose_from -> pose_to
        _pb = np.load(o["pose_body"])["V"].astype(float)
        if _pb.shape != bV[:n_body].shape:
            raise ValueError(f"pose_body has {len(_pb)} vertices, body has {n_body}: they must be the same mesh in two poses")

    def _posed(a):
        if _pb is None:
            return mq.pose(bV, W, o["pose_from"], a, o["pose_from"])
        s_ = np.clip((a - o["pose_from"]) / (o["pose_to"] - o["pose_from"]), 0.0, 1.0) if o["pose_to"] != o["pose_from"] else 1.0
        out_ = bV.copy()
        out_[:n_body] = bV[:n_body] * (1 - s_) + _pb * s_
        return out_

    n_sew, n_pose, n_settle = (int(o[k] / dt) for k in ("sew_s", "pose_s", "settle_s"))
    # Optional `warm_start=<garment_state.npz or run folder>` of a finished drape of the same pattern (any h): every vertex
    # starts where its pattern point lies in that drape, in the final pose, at rest, seams closed; sew and pose are skipped.
    # `warm_relax_s` (default 0) first runs that many seconds at the pose phase's settings, without moving the arms.
    # It inherits the coarse drape's folds, so it is NOT a stand-in for the cold run: on the IKIYA coat (h 12 mm from 18 mm,
    # 8 and 32 iterations) the left sleeve kept the coarse fold, up to 45-51 mm off, and longer settling did not mend it. The Cloth above is still built from the placed pattern, so glue pairs and the
    # bend_seam rest angles are those of a cold run.
    # `warm_pose=true`: the coarse drape is sewn but its arms are still up (run it with pose_s=0, settle_s=0); only sew is
    # skipped and the fine mesh makes its own folds as the arms come down. Closer to the cold run (mean 0.5 mm at 8
    # iterations, 2.8 mm at 32) but not proven equal: at 32 iterations the left sleeve still differed beyond a 5 % dt change.
    # `warm_near_mm` (default 5) lets it start from a neighbouring pattern, for a search over small pattern changes; confirm the winner cold.
    warm, arms_up = bool(o.get("warm_start")), bool(o.get("warm_pose"))
    if arms_up and not warm:
        raise ValueError("warm_pose needs warm_start")
    if warm:
        if o.get("from_state"):
            raise ValueError("warm_start and from_state can't be combined")
        from .warm import map_state
        x0 = map_state(o["warm_start"], G["meshes"], log=log, near=float(o.get("warm_near_mm", 5.0)) / 1000).astype(np.float32)
        cl.x.assign(x0)
        cl.xp.assign(x0)
        cl.v.zero_()
        n_sew = 0
        if not arms_up:
            n_pose = int(float(o.get("warm_relax_s", 0.0)) / dt)
        cl.set_body(_posed(o["pose_from"] if arms_up else o["pose_to"]))
        m0 = cl.metrics()
        log("warm_checks", "warn" if m0["penetrating_pct"] > 2.0 else "info",  # many points inside the body: the arms are in another pose
            **{k: round(v, 4) for k, v in m0.items()})
    if o.get("from_state"):
        n_sew = n_pose = n_settle = 0
        cl.set_body(_posed(o["pose_to"]))
    step = 0
    self_r = float(o.get("self_r", 0.004))  # cloth-cloth reach [m]; layers that start closer than this are pushed apart
    watch = o.get("watch")  # opt-in observer: start(...) once, then frame(phase, i, n, positions) every watch.every steps; never touches the sim
    if watch is not None:
        watch.start(X=X, tris=tris, uv=uv, piece=pid, meshes=G["meshes"], pairs=G["pairs"], body=(bV[:n_body], bF), total=n_sew + n_pose + n_settle)
    mk = {k: o[k] for k in ("bend_alpha", "stretch_alpha", "compress_alpha", "mu", "pair_collide", "thick", "seam_last") if k in o}  # cloth stiffness
    for i, M in enumerate(G["meshes"]):  # opt-in stay tape: spec["stay"] names edges of a piece that close into a ring and may not grow
        for e in M["piece"].spec.get("stay", ()):
            k = M["piece"].spec["edges"].index(e)
            on = [j for j, (kk, _) in enumerate(M["seq"]) if kk == k]
            on.append((on[-1] + 1) % len(M["seq"]))
            cl.stay(np.nonzero(pid == i)[0][0] + np.array(on[:-1]), np.linalg.norm(np.diff(M["uv"][on], axis=0), axis=1).sum())
    pins = np.nonzero(np.isin(pid, [i for i, M in enumerate(G["meshes"]) if M["piece"].spec.get("pin")]))[0]
    if warm and len(pins):
        cl.pin(pins)
    rule = None
    if o.get("settle_tol") is not None:  # optional early stop of the settle phase [mm per 0.1 s]; settle_s stays the cap
        from .warm import SettleRule
        rule = SettleRule(o["settle_tol"], dt, pid, window=float(o.get("settle_window_s", 0.1)),
                          min_s=float(o.get("settle_min_s", 0.2)))
    gf = float(o.get("gravity_from", 0.9 if len(pins) else 0.5))  # share of the sew phase before gravity ramps in
    ease = None
    if o.get("body_ease_s") and not warm and not grow and n_sew:  # opt-in: the body grows into a garment that starts in its worn place (body_ease.py)
        from .body_ease import Ease, sleeves_of
        ease = Ease(cl, bV, W, mq.joints(o["pose_from"]), sleeves_of([M["name"] for M in G["meshes"]], pid, cl.positions(), o.get("body_ease_sleeves")),
                    min(max(1, int(float(o["body_ease_s"]) / dt)), n_sew), float(mk.get("thick", 0.004)))
        log("body_ease", steps=ease.steps, deepest_mm=round(ease.sunk * 1000, 1))
    # Optional checkpoint file (`checkpoint=path`, `checkpoint_every=N` steps): a long drape survives a restart. The file holds
    # the loop position and the cloth's x, xp, v and inverse masses (pins); on start it is loaded and the loops resume.
    ck, ck_every = o.get("checkpoint"), int(o.get("checkpoint_every", 400))
    ph0, i0 = 0, 0
    if ck and os.path.exists(ck):
        z = np.load(ck)
        if bool(z["warm"] if "warm" in z else False) != warm:
            raise ValueError(f"checkpoint {ck} is from a {'cold' if warm else 'warm'} run; use another checkpoint file")
        ph0, i0 = int(z["phase"]), int(z["i"])
        cl.x.assign(z["x"])
        cl.xp.assign(z["xp"])
        cl.v.assign(z["v"])
        cl.w.assign(z["w"])
        if ph0 == 0 and grow:
            cl.set_body(grow(0.05 + 0.95 * min(1.0, i0 / (0.6 * max(n_sew, 1)))))
        elif ph0 == 1 and (arms_up or not warm):  # else the body is in the final pose already
            cl.set_body(_posed(o["pose_from"] + (o["pose_to"] - o["pose_from"]) * (0.5 - 0.5 * np.cos(np.pi * max(i0, 1) / max(n_pose, 1)))))
        elif ph0 == 2:
            cl.set_body(_posed(o["pose_to"]))
        if rule and ph0 == 2:
            rule.load(z)
        log("resume", phase=ph0, i=i0, path=ck)

    def save_ck(phase, i):
        tmp = ck + ".tmp.npz"
        np.savez(tmp, phase=phase, i=i, x=cl.x.numpy(), xp=cl.xp.numpy(), v=cl.v.numpy(), w=cl.w.numpy(),
                 warm=warm, **(rule.state() if rule and phase == 2 else {}))
        os.replace(tmp, ck)

    for i in range(i0 if ph0 == 0 else n_sew, n_sew):  # 1. sew: seam rest length shrinks to zero, low gravity, A-pose
        f = 1 - min(1.0, (i + 1) / (0.8 * n_sew))
        if len(pins) and i == int(gf * n_sew):  # seams closed: cinch the waistband where it sits
            cl.pin(pins)
            log("pin", particles=int(len(pins)))
        if grow and i % 8 == 0 and i <= 0.7 * n_sew:
            cl.set_body(grow(0.05 + 0.95 * min(1.0, i / (0.6 * n_sew))))
        skin = ease.step(i) if ease else None
        cl.step(dt, o["iters"], seam_scale=f, g=-9.81 * min(1.0, max(0.0, (i - gf * n_sew) / ((1 - gf) * n_sew))), damp=0.95,
                self_r=0.0 if i < n_sew // 3 else self_r, **(mk if skin is None else {**mk, "thick": skin}))
        step += 1
        if i % 60 == 0:
            log("sew", step=i, of=n_sew)
        if watch is not None and i % watch.every == 0:
            watch.frame("sew", i, n_sew, cl.positions())
        if ck and (i + 1) % ck_every == 0:
            save_ck(0, i + 1)
    # bend_release ("pose" or "settle", with bend_G): from that phase on the cross springs are dropped and bending is the flexural rigidity alone. They are
    # close to rigid struts, which keeps flat pieces from folding through each other while they are sewn but makes an edge stretch where leather would bend.
    release = o.get("bend_release")
    if release not in (None, "pose", "settle"):
        raise ValueError(f"bend_release is pose or settle, not {release!r}")
    if release == "pose" or (release and ph0 == 2):
        cl.keep_cross = False
    if getattr(cl, "contact", None) is not None:
        cl.contact.closed()
    for i in range(i0 if ph0 == 1 else (n_pose if ph0 == 2 else 0), n_pose):  # 2. arms come down to the photo pose while the cloth settles under full gravity
        a = o["pose_from"] + (o["pose_to"] - o["pose_from"]) * (0.5 - 0.5 * np.cos(np.pi * (i + 1) / n_pose))
        if arms_up or not warm:
            cl.set_body(_posed(a))
        cl.step(dt, o["iters"], seam_scale=0.0, g=-9.81, damp=0.985, self_r=self_r, **mk)
        if i % 60 == 0:
            log("pose", step=i, angle=round(float(a), 1))
        if watch is not None and i % watch.every == 0:
            watch.frame("pose", i, n_pose, cl.positions())
        if ck and (i + 1) % ck_every == 0:
            save_ck(1, i + 1)
    # The settled check compares the cloth's mean place over two halves of the last 0.25 s, so a bounded buzz of a millimetre or two is not read as travel.
    # With settle_tol the end is not known in advance, so the samples are kept as the phase runs and the last 0.25 s is cut out afterwards.
    n_half = min(n_settle // 2, max(1, int(0.125 / dt)))
    every = max(1, n_half // 10)
    late = deque(maxlen=2 * n_half // every + 2)
    more = int(o.get("settle_more_s", 0.0) / dt) if watch is not None else 0  # opt-in: hang on until the watcher sees it still
    i_settle, why = i0 if ph0 == 2 else 0, "cap"
    if rule and rule.prev is None:
        rule.update(i_settle, cl.positions(), cl.metrics())
    # settle_iters_end, opt-in: more sweeps for the second half of the phase. What is left unsolved shows as stretch where a whole panel hangs from a few
    # points (a neck point, a seam end), and is not in the cloth; the first half only has to fall into place.
    it_settle = o.get("settle_iters", 3 * o["iters"])
    it_end = o.get("settle_iters_end", it_settle)
    if release:
        cl.keep_cross = False
    for i in range(i_settle, n_settle):  # 3. settle
        cl.step(dt, it_settle if i < n_settle // 2 else it_end, seam_scale=0.0, g=-9.81, damp=o.get("settle_damp", 0.96), self_r=self_r, **mk)
        i_settle = i + 1
        if (n_settle - i_settle) % every == 0 and (rule or more or n_settle - i_settle < 2 * n_half):
            late.append((i_settle, cl.positions()))
        if rule and rule.due(i + 1):
            stop = rule.update(i + 1, cl.positions(), cl.metrics())
            log("settle", step=i + 1, of=n_settle, **{**rule.last, "piece": G["meshes"][rule.last["piece"]]["name"]})
            if stop:
                why = "settled"
        if watch is not None and (i % watch.every == 0 or i == n_settle - 1):
            watch.frame("settle", i, n_settle, cl.positions())
        if ck and (i + 1) % ck_every == 0:
            save_ck(2, i + 1)
        if why == "settled":
            break
    while why == "cap" and i_settle < n_settle + more and not watch.still():
        cl.step(dt, it_end, seam_scale=0.0, g=-9.81, damp=o.get("settle_damp", 0.96), self_r=self_r, **mk)
        i_settle += 1
        if (n_settle - i_settle) % every == 0:
            late.append((i_settle, cl.positions()))
        if (i_settle - n_settle) % watch.every == 0:
            watch.frame("settle", n_settle - 1, n_settle, cl.positions())
    if dev.startswith("cuda") if isinstance(dev, str) else False:
        wp.synchronize()
    T["simulate"] = time.time() - t
    if warm or rule:
        log("steps", sew=n_sew, pose=n_pose, settle=i_settle, settle_cap=n_settle, stopped=why if rule else "fixed",
            solver_iters=int((n_sew + n_pose) * o["iters"] + min(i_settle, n_settle // 2) * it_settle + max(0, i_settle - n_settle // 2) * it_end))
    Xf = cl.positions()
    bVp = _posed(o["pose_to"])
    checks_m = cl.metrics()
    checks = {
        "seams_closed": {"pass": checks_m["seam_gap_p95_mm"] < 3.0, "p95_mm": round(checks_m["seam_gap_p95_mm"], 2),
                         "max_mm": round(checks_m["seam_gap_max_mm"], 2)},
        "no_penetration": {"pass": checks_m["penetrating_pct"] < 0.5, "pct": round(checks_m["penetrating_pct"], 3),
                           "max_mm": round(checks_m["penetration_max_mm"], 2)},
        "stretch": {"pass": checks_m["stretch_p95"] < 0.03, "p95_pct": round(checks_m["stretch_p95"] * 100, 2),
                    "max_pct": round(checks_m["stretch_max"] * 100, 2)},
    }
    if getattr(cl, "order", None) is not None:
        ws = cl.order.wrong_side() * 100
        checks["layer_order"] = {"pass": ws < 2.0, "wrong_side_pct": round(ws, 2)}
    from . import truth_check  # right garment, worn, at rest, nothing torn or through anything: job["spec"] says what was asked for
    move, over = None, None
    n_half = min(i_settle // 2, n_half)
    half, n_in = [0.0, 0.0], [0, 0]
    for at, P in late:
        if i_settle - at < 2 * n_half:
            k = int(i_settle - at < n_half)
            half[k], n_in[k] = half[k] + P, n_in[k] + 1
    if all(n_in):
        move, over = half[1] / n_in[1] - half[0] / n_in[0], n_half * dt
    elif n_sew + n_pose and not n_settle:  # no settle phase to look at: the final velocity
        move, over = cl.v.numpy().astype(float) * dt, dt
    more, unseen = truth_check.for_drape(job, dict(X=Xf, uv=uv, tris=tris, piece=pid, pairs=G["pairs"]), (bVp[:n_body], bF), None if move is None else Xf + move, over,
                                         None if o.get("from_state") else n_sew + n_pose + i_settle, depth=cl.depth)
    for k, old in (("seam_gap", "seams_closed"), ("penetration", "no_penetration"), ("stretch", "stretch")):  # the same quantity: one check, both verdicts
        v = more.pop(k, None)
        if v is not None:
            checks[old] = {**v, **checks[old], "pass": bool(v["pass"] and checks[old]["pass"])}
    checks.update(more)
    from .straight import check as straight_lines  # a buckled front passes every check above, but its zips and welts bend
    sl = straight_lines([M["piece"].spec for M in G["meshes"]], job.get("hardware"), Xf, uv, tris, pid)
    if sl:
        checks["lines_straight"] = sl
    log("checks", **{k: v for k, v in checks.items()})
    # outputs
    import trimesh
    os.makedirs(out, exist_ok=True)
    gm = trimesh.Trimesh(Xf, tris, process=False)
    gm.export(os.path.join(out, "garment.obj"))
    trimesh.Trimesh(bVp, bF, process=False).export(os.path.join(out, "mannequin.obj"))
    np.savez_compressed(os.path.join(out, "garment_state.npz"), X=Xf, uv=uv, tris=tris, piece=pid, pairs=G["pairs"])
    files = {"garment_obj": "garment.obj", "mannequin_obj": "mannequin.obj", "state": "garment_state.npz"}
    if o["render"]:
        try:
            import bpy  # noqa: F401
        except ImportError:
            log("render_skipped", "warn", reason="bpy not installed (needs Python 3.13); sim outputs are still written")
            o["render"] = False
    if o["render"] and o.get("skin", True) and dress.can_dress(job):  # exact outlines, real thickness, built hardware (dress.py)
        t = time.time()
        files.update(_dressed(job, o, G, Xf, tris, pid, bVp, bF, n_body, dev, out, log))
        T["render"] = time.time() - t
    elif o["render"]:
        t = time.time()
        from phlasma.core.render import render_views
        col = _colour(job, o)
        Xr = Xf.copy()
        mat = o.get("material") or job.get("material") or "leather"
        thick = float(o.get("thickness_mm", 1.3 if mat == "leather" else 0.9)) / 1000.0
        nf = normal_field(Xf, tris, pid, bVp)
        if len(glue):  # stitched-on patches are laid flat on the hide under them, one hide thickness proud per layer
            from scipy.spatial import cKDTree
            btree = cKDTree(bVp)
            gl = set(pid[glue[:, 0]].tolist())
            base = np.nonzero(~np.isin(pid, list(gl)))[0]
            stree = cKDTree(Xf[base])
            for i, M in enumerate(G["meshes"]):
                if i not in gl:
                    continue
                lay = int(M["piece"].spec.get("layer", 0) or 0)
                v = np.nonzero(pid == i)[0]
                if lay >= 0:  # conform: smooth (inverse-distance) projection onto the surface below
                    d, j = stree.query(Xf[v], k=8)
                    w = 1.0 / np.maximum(d, 1e-4) ** 2
                    Xr[v] = (Xf[base][j] * w[..., None]).sum(1) / w.sum(1)[:, None]
                nrm = nf(Xr[v])
                Xr[v] += nrm * ((thick + 0.0004) * (lay + 1) + 0.0015 * lay if lay >= 0 else -0.0015)
        tones, tmat, trim = {}, {}, {}
        for k, v in (o.get("tones") or {}).items():  # "#hex" | rgb | {"color", "mat", "edge"}
            if isinstance(v, dict):
                tmat[k] = v.get("mat", mat)
                if v.get("edge"):
                    trim[k] = _rgb(v["edge"])
                v = v["color"]
            tones[k] = _rgb(v)
        hw_items, rigid = [], []  # rigid parts on/in the leather: (name, mesh, over-mask)
        btn = o.get("button_color")
        for k, bt in enumerate(job.get("buttons") or []):  # shank buttons at pattern points, sat on the cloth normal
            import trimesh as _tm
            names = [M["name"] for M in G["meshes"]]
            if bt["piece"] not in names:
                continue
            i = names.index(bt["piece"])
            M = G["meshes"][i]
            j = int(np.argmin(np.linalg.norm(M["uv"] - np.array(bt["at"]) / 1000.0, axis=1))) + M["offset"]
            pnt = Xr[j]
            nrm = nf(pnt)[0]
            r = bt.get("r", 0.0075)
            cyl = (_tm.creation.box(extents=bt["box"]) if bt.get("box") else
                   _tm.creation.cylinder(radius=r, height=0.003, sections=28))
            # frame on the cloth: z = outward normal, y = world up projected (so a box's 2nd extent is its height)
            up = np.array([0.0, 0.0, 1.0]) - nrm * nrm[2]
            up = up / max(np.linalg.norm(up), 1e-9) if np.linalg.norm(up) > 1e-6 else np.array([0.0, 1.0, 0.0])
            Tb = np.eye(4)
            Tb[:3, :3] = np.c_[np.cross(up, nrm), up, nrm]
            cyl.apply_transform(Tb)
            depth = (bt["box"][2] / 2 if bt.get("box") else 0.0015) + bt.get("gap", 0.0003)
            cyl.apply_translation(pnt + nrm * (thick + depth + bt.get("lift", 0.0)) + up * bt.get("drop", 0.0)
                                  + np.cross(up, nrm) * bt.get("shift", 0.0))
            rigid.append((f"button{k}/box", cyl.copy(), np.zeros(len(Xr), bool), len(hw_items), nrm.copy(), f"button{k}"))
            tn = bt.get("tone")
            if bt.get("color"):  # a fixed-colour part (tag, the top of a cigarette pack)
                hw_items.append({"name": f"hw{k}", "V": cyl.vertices, "F": cyl.faces, "mat": bt.get("mat", "clay"),
                              "color": _rgb(bt["color"]), "smooth": False, "frame": False})
            elif tn is not None:  # a leather piece (holster, tab) in one of the garment's leathers
                hw_items.append({"name": f"hw{k}", "V": cyl.vertices, "F": cyl.faces, "mat": tmat.get(tn, mat),
                              "color": tones.get(tn, col), "smooth": False, "frame": False})
            else:
                hw_items.append({"name": f"button{k}", "V": cyl.vertices, "F": cyl.faces, "mat": "metal",
                              "smooth": False, "color": _rgb(btn) if btn else (0.30, 0.20, 0.09), "frame": False})
        for k, hd in enumerate(job.get("held") or []):
            # a real tool held in a pocket/sleeve/holster: photo-matched CAD (Z up, longest axis +X) placed on the
            # cloth frame, its long axis along "dir", the tool point at_mm on its long axis at the pocket mouth.
            # seat: the named part (e.g. the blade) lies IN the pocket, on the hide under it; the cloth is then seated
            # round the whole tool (pressed in under it, lifted over it) and the clipping gate checks the result.
            import trimesh as _tm
            names = [M["name"] for M in G["meshes"]]
            if hd["piece"] not in names or not os.path.exists(hd["obj"]):
                log("held_skipped", "warn", piece=hd["piece"], obj=hd["obj"])
                continue
            i = names.index(hd["piece"])
            M = G["meshes"][i]
            j = int(np.argmin(np.linalg.norm(M["uv"] - np.array(hd["at"]) / 1000.0, axis=1))) + M["offset"]
            pnt = _at_point(Xr, tris, M, np.array(hd["at"]) / 1000.0, Xr[j])  # exact, not snapped to a vertex
            near = M["offset"] + np.flatnonzero(np.linalg.norm(Xr[M["offset"]:M["offset"] + len(M["uv"])] - pnt, axis=1) < 0.035)
            nrm = nf(Xr[near]).mean(0) if len(near) else nf(pnt)[0]
            nrm = nrm / max(np.linalg.norm(nrm), 1e-9)
            up = np.array([0.0, 0.0, 1.0]) - nrm * nrm[2]
            up = up / max(np.linalg.norm(up), 1e-9)
            sd = np.cross(up, nrm)
            ang = np.radians(float(hd.get("tilt_deg", 0.0)))
            sgn = {"down": 1.0, "up": -1.0}[hd.get("dir", "down")]
            dvec = np.cos(ang) * -up + np.sin(ang) * sd
            if hd.get("align", bool(hd.get("seat"))):  # follow the pocket as draped: its long axis, centred across it
                Pp = Xr[M["offset"]:M["offset"] + len(M["uv"])]
                cpp = Pp.mean(0)
                Cp = np.cov((Pp - cpp).T)
                Cp = Cp - np.outer(nrm, nrm) * (nrm @ Cp @ nrm)
                ax_p = np.linalg.eigh(Cp)[1][:, -1]
                ax_p = ax_p - nrm * (ax_p @ nrm)
                ax_p /= max(np.linalg.norm(ax_p), 1e-9)
                if ax_p @ dvec < 0:
                    ax_p = -ax_p
                dvec = np.cos(ang) * ax_p + np.sin(ang) * np.cross(ax_p, nrm)
                sv_ = np.cross(nrm, dvec)
                if hd.get("center"):  # one tool per pocket: centred across it (not for a strip of pencils)
                    pnt = pnt + sv_ * float((cpp - pnt) @ sv_)
                elif hd.get("center_ref") is not None:  # a bundle: shift every member so the bundle is centred
                    ref = _at_point(Xr, tris, M, np.array(hd["center_ref"]) / 1000.0, pnt)
                    pnt = pnt + sv_ * float((cpp - ref) @ sv_)
            svec = np.cross(nrm, dvec)
            roll = bool(hd.get("flip_side"))
            over_names = hd.get("over") or [hd["piece"]]
            over_ids = [ii for ii, MM in enumerate(G["meshes"]) if MM["name"] in over_names]
            over_mask = np.isin(pid, over_ids)
            seat_on = hd.get("seat")
            base_pt = pnt + nrm * thick
            if seat_on:  # the hide under the pocket: cast from the pocket mouth along -normal through the cloth below
                keepF = ~np.isin(pid[tris[:, 0]], over_ids)
                under = _tm.Trimesh(Xr, tris[keepF], process=False)
                loc, _, _ = under.ray.intersects_location([pnt + nrm * 0.002], [-nrm])
                if len(loc):
                    h = loc[np.argmin(np.linalg.norm(loc - pnt, axis=1))]
                    base_pt = h + nf(h)[0] * thick
            sc = _tm.load(hd["obj"], force="scene")
            parts = []
            for gm in sc.dump(concatenate=False):
                gname = gm.metadata.get("name") or gm.metadata.get("node") or "part"
                m = gm.copy()
                if hd["obj"].endswith(".glb"):
                    m.apply_transform(_tm.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
                Vt = np.asarray(m.vertices, float) * float(hd.get("scale", 0.001))
                parts.append((gname, gm, m, Vt))
            zall = np.vstack([p_[3] for p_ in parts])[:, 2]
            zmax_all = zall.max()
            def lz(Vt):
                return (zmax_all - Vt[:, 2]) if roll else Vt[:, 2]
            if seat_on:
                zs = [lz(Vt) for (gname, gm, m, Vt) in parts if seat_on in gname.lower()]
                z0 = min(z.min() for z in zs) if zs else 0.0
            else:
                z0 = 0.0
            lift = float(hd.get("lift", 0.0006 if seat_on else 0.0005))
            for gname, gm, m, Vt in parts:
                a = np.array([float(hd.get("at_mm", 0.0)) / 1000.0, float(hd.get("y0_mm", 0.0)) / 1000.0, 0.0])
                L = Vt - a
                if roll:
                    L[:, 1] = -L[:, 1]
                L2 = lz(Vt) - z0
                org = base_pt + nrm * lift if seat_on else pnt + nrm * (thick + lift)
                W = org + np.outer(sgn * L[:, 0], dvec) + np.outer(sgn * L[:, 1], svec) \
                    + np.outer(L2 * (-1 if hd.get("face_in") else 1), nrm)
                mm = _tm.Trimesh(W, m.faces, process=False)
                whole = True
                if not seat_on and hd.get("hide_below", True):  # legacy: cut at the mouth plane
                    mm, whole = _cut_keep(mm, pnt, -dvec)
                if mm is None or len(mm.faces) == 0:
                    continue
                # the job's "over" pieces lie over the whole tool wherever they meet it (a pencil's ferrule as much as
                # its cedar); a pad the tool rests on (a welt under a square's head) must not be listed as over
                ov = over_mask
                rigid.append((f"held{k}/{gname}", mm, ov, len(hw_items), nrm.copy(), hd.get("rest_with") or f"held{k}"))
                tx = _part_texture(mm, os.path.basename(hd["obj"]) + gname)
                low = gname.lower()
                kd = _part_color(gm)
                metal = any(t in low for t in ("blade", "brass", "steel", "stainless", "pvd", "bronze", "ferrule", "screw", "iron", "metal"))
                mf = getattr(getattr(gm.visual, "material", None), "metallicFactor", None)
                if mf is not None:  # a PBR part says for itself whether it is metal
                    metal = float(mf) >= 0.5
                if metal and (kd is None or float(np.mean(kd)) < 0.35):
                    kd = np.array([0.74, 0.75, 0.77])
                if "black" in low or "web" in low:
                    kd = np.array([0.06, 0.06, 0.065])
                col = tuple(float(c) for c in (kd if kd is not None else (0.6, 0.6, 0.6)))
                col = tuple(c ** 2.2 for c in col)
                hw_items.append({"name": f"held{k}_{gname}", "V": mm.vertices, "F": mm.faces,
                                 "mat": hd.get("mats", {}).get(gname, "metal" if metal else "clay"), "color": col,
                                 "smooth": False, "frame": False, **({"uv": tx[0], "image": tx[1]} if tx else {})})
        if rigid:  # the cloth gives way round every rigid part, then the hard clipping gate
            from . import contact
            if o.get("contact_dump"):  # inputs for tuning the seat offline
                import pickle
                pickle.dump({"names": [M_["name"] for M_ in G["meshes"]], "Xr": Xr.copy(), "tris": tris, "Xf": Xf, "pid": pid, "bVp": bVp, "thick": thick,
                             "rigid": [(r[0], np.asarray(r[1].vertices), np.asarray(r[1].faces), r[2], r[4], r[5]) for r in rigid]},
                            open(o["contact_dump"], "wb"))
            if o.get("seat", True):
                groups = {}
                for r in rigid:
                    groups.setdefault(r[5], []).append(r)  # a strip of pencils rests as one bundle
                for gk, rs in groups.items():  # each tool / button rests ON the cloth it isn't tucked under
                    up_, tl_ = contact.rest(Xr, nf, thick, [r[1] for r in rs], [~r[2] for r in rs], rs[0][4])
                    for r in rs:
                        hw_items[r[3]]["V"] = np.asarray(r[1].vertices).copy()
                    if up_ > 1e-5:
                        log("rest", part=gk, lift_mm=round(up_ * 1000, 2), tilt_deg=round(float(np.degrees(tl_)), 2))
                contact.seat(Xr, tris, nf, thick, [r[1] for r in rigid], [r[2] for r in rigid], log=log)
            rep = contact.clip_report(Xr, tris, nf, thick, [r[1] for r in rigid], [r[0] for r in rigid],
                                      tol=float(o.get("clip_tol_mm", 0.5)) / 1000.0)
            checks["clipping"] = rep
            log("clipping", **{k_: v_ for k_, v_ in rep.items() if k_ != "hits"}, hits=rep["hits"][:8])
            json.dump(rep, open(os.path.join(out, "clipping.json"), "w"), indent=1)
            if not rep["pass"] and not o.get("allow_clip"):
                raise RuntimeError(f"clipping gate failed (worst {rep['worst_mm']} mm): {rep['hits'][:4]}")
        WV, WF, okf = weld(Xr, tris, G["pairs"], return_mask=True)
        ftone = np.array([M["piece"].spec.get("tone", "") for M in G["meshes"]], object)[pid[tris[okf, 0]]]
        items = [{"name": "mannequin", "V": bVp, "F": bF, "mat": "mannequin", "frame": False,
                  "color": tuple(o.get("mannequin_color", (0.30, 0.30, 0.31)))}]  # mid grey: white clips to flat on the black ground
        for tn in sorted(set(ftone)):
            Fi = WF[ftone == tn]
            used, Fc = np.unique(Fi, return_inverse=True)
            items.append({"name": f"garment_{tn or 'main'}", "V": WV[used], "F": Fc.reshape(-1, 3), "mat": tmat.get(tn, mat),
                          "color": tones.get(tn, col), "thick": thick, "subsurf": 1, "rim_color": trim.get(tn)})
        ridge = tuple(c * 0.8 for c in tones.get("lower", col))
        stitch = []
        from scipy.spatial import cKDTree as _T
        btree2 = _T(bVp)
        ptone = {M["name"]: M["piece"].spec.get("tone", "") for M in G["meshes"]}
        # stitch-row normals from the welded hide, each face's sign set against the body first: mirrored L/R pieces
        # are wound opposite ways, so plain averaging cancels on the CF weld and the two rows fold into one
        _fn = np.cross(WV[WF[:, 1]] - WV[WF[:, 0]], WV[WF[:, 2]] - WV[WF[:, 0]])
        _c = WV[WF].mean(1)
        _fn *= np.sign(((_c - bVp[btree2.query(_c)[1]]) * _fn).sum(1) + 1e-12)[:, None]
        _VN = np.zeros_like(WV)
        for _k in range(3):
            np.add.at(_VN, WF[:, _k], _fn)
        _VN /= np.maximum(np.linalg.norm(_VN, axis=1, keepdims=True), 1e-12)
        _wt = _T(WV)

        def nf_w(P):
            dd, jj = _wt.query(np.atleast_2d(P), k=4)
            ww = 1.0 / np.maximum(dd, 1e-5) ** 2
            n = (_VN[jj] * ww[..., None]).sum(1)
            return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
        for i, L in enumerate(seam_lines(Xf, G["pairs"], G["seam_report"])):
            rc = tuple(c * 0.8 for c in tones[ptone.get(L["a"])]) if ptone.get(L["a"]) in tones else ridge
            items.append({"name": f"seam{i}", "curve": L["pts"], "radius": 0.0016 if "welt" in (L["kind"] or "") else 0.0011,
                          "mat": mat, "color": rc, "frame": False})
            if o.get("stitch") and not L.get("nostitch"):
                sp = np.asarray(L["pts"], float)
                if len(sp) >= 7:  # sewn rows run straight: take out the drape's few-mm wobble (the snap puts them back on)
                    sp = _straighten(sp)
                stitch += topstitch(sp, nf_w, lift=thick + 0.0006)
        if o.get("stitch"):
            glued = set(pid[glue[:, 0]].tolist()) if len(glue) else set()
            for i in glued:  # patches: stitch round their outline, 3 mm in
                M = G["meshes"][i]
                B = Xr[M["offset"] + np.arange(M["nb"])]
                c = B.mean(0)
                B = B + (c - B) / np.maximum(np.linalg.norm(c - B, axis=1, keepdims=True), 1e-9) * 0.003
                lay = max(0, int(M["piece"].spec.get("layer", 0) or 0))
                stitch += topstitch(np.vstack([B, B[:1]]), nf, rows=(0.0,), lift=thick + 0.0006)
            items.append({"name": "topstitch", "curve": stitch, "radius": 0.00045, "mat": "clay",
                          "color": _rgb(o["stitch"]), "frame": False})
        for bi, bl in enumerate(job.get("belts") or []):  # a strap riding on a band: ribbon between its long edges
            for M in G["meshes"]:
                if M["piece"].spec.get("base") not in bl["pieces"]:
                    continue
                Bi = M["offset"] + np.arange(M["nb"])
                ks = np.array([k for k, _ in M["seq"]])
                nl = int(ks.max()) + 1
                def edge(k):
                    idx = list(np.nonzero(ks == k)[0]) + [int(np.nonzero(ks == (k + 1) % nl)[0][0])]
                    P = Xr[Bi[idx]]
                    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
                    t = np.linspace(0, d[-1], 48)
                    return np.c_[[np.interp(t, d, P[:, c]) for c in range(3)]].T
                ll, ul = bl.get("low_line", 0), bl.get("up_line", 2)
                if M["piece"].spec.get("side") == "R":
                    ll, ul = (nl - 1 - ll) % nl, (nl - 1 - ul) % nl
                lo_e, up_e = edge(ll), edge(ul)[::-1]
                fr = bl.get("inset", 0.125)
                rows = [lo_e + (up_e - lo_e) * f for f in np.linspace(fr, 1 - fr, 4)]
                R = np.vstack(rows)
                nrm = nf(R)
                R = R + nrm * (thick + 0.0004)
                n = 48
                F = [(r * n + c, r * n + c + 1, (r + 1) * n + c + 1) for r in range(3) for c in range(n - 1)]
                F += [(r * n + c, (r + 1) * n + c + 1, (r + 1) * n + c) for r in range(3) for c in range(n - 1)]
                tn = bl.get("tone", "lower")
                items.append({"name": f"belt{bi}_{M['name']}", "V": R, "F": np.array(F), "mat": tmat.get(tn, mat),
                              "color": tones.get(tn, col), "thick": thick, "subsurf": 1, "rim_color": trim.get(tn),
                              "frame": False})
        for ln in job.get("lines") or []:  # stitched details drawn on a piece (pocket openings, fly): pattern mm
            for M in G["meshes"]:
                sp = M["piece"].spec
                if sp.get("base") != ln["piece"]:
                    continue
                if ln.get("side") and sp.get("side") != ln["side"]:  # asymmetric detail: draw on one side only
                    continue
                P2 = np.asarray(ln["pts"], float) / 1000.0 * ([-1.0, 1.0] if sp.get("side") == "R" else [1.0, 1.0])
                d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P2, axis=0), axis=1))]
                tl = np.linspace(0, d[-1], max(2, int(d[-1] / 0.004)))
                P2 = np.c_[np.interp(tl, d, P2[:, 0]), np.interp(tl, d, P2[:, 1])]
                from scipy.spatial import cKDTree as _T2
                dd, jj = _T2(M["uv"]).query(P2, k=6)
                w = 1.0 / np.maximum(dd, 1e-5) ** 2
                P3 = (Xr[M["offset"] + jj] * w[..., None]).sum(1) / w.sum(1)[:, None]
                nrm = nf(P3)
                tn = sp.get("tone", "")
                if ln.get("ridge", True):
                    items.append({"name": f"line_{M['name']}_{len(items)}", "curve": P3 + nrm * (thick + 0.0003),
                                  "radius": 0.0012, "mat": tmat.get(tn, mat),
                                  "color": tuple(c * 0.55 for c in tones.get(tn, col)), "frame": False})
                if o.get("stitch"):
                    items.append({"name": f"lstitch_{M['name']}_{len(items)}", "curve": topstitch(
                        P3, nf, rows=tuple(ln.get("rows", (0.005,))), lift=thick + 0.0006),
                        "radius": 0.00045, "mat": "clay", "color": _rgb(o["stitch"]), "frame": False})
        for hi_, hw in enumerate(job.get("hardware") or []):  # zips (tape, teeth, slider + pull), snaps: real 3D parts placed on the draped hide; pattern mm
            import trimesh as _tmh
            from scipy.spatial import cKDTree as _T3
            for M in G["meshes"]:
                sp = M["piece"].spec
                if sp.get("base") != hw["piece"] or (hw.get("side") and sp.get("side") != hw["side"]):
                    continue
                mir = [-1.0, 1.0] if sp.get("side") == "R" else [1.0, 1.0]
                P2 = np.asarray(hw["pts"], float) / 1000.0 * mir
                if hw["kind"] == "zip":
                    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P2, axis=0), axis=1))]
                    tl = np.linspace(0, d[-1], max(2, int(d[-1] / 0.004)))
                    P2 = np.c_[np.interp(tl, d, P2[:, 0]), np.interp(tl, d, P2[:, 1])]
                dd, jj = _T3(M["uv"]).query(P2, k=6)
                w = 1.0 / np.maximum(dd, 1e-5) ** 2
                P3 = (Xr[M["offset"] + jj] * w[..., None]).sum(1) / w.sum(1)[:, None]
                nrm = nf(P3)
                metal_c = _rgb(hw.get("metal", "#b9b6ae"))
                if hw["kind"] == "zip":
                    tape_c = _rgb(hw.get("tape", "#0b0b0c"))
                    items.append({"name": f"zip{hi_}_tape", "curve": P3 + nrm * (thick + 0.0009), "radius": hw.get("tape_w", 0.0042),
                                  "mat": "clay", "color": tape_c, "frame": False})
                    items.append({"name": f"zip{hi_}_teeth", "curve": topstitch(P3, nf, rows=(0.0,), lift=thick + 0.0030, on=0.0019, off=0.0011),
                                  "radius": 0.0017, "mat": "metal", "color": metal_c, "frame": False})
                    if hw.get("pull", "start") == "none":
                        continue
                    end = P3[0] if hw.get("pull", "start") == "start" else P3[-1]
                    en = nrm[0] if hw.get("pull", "start") == "start" else nrm[-1]
                    tg = (P3[1] - P3[0]) if hw.get("pull", "start") == "start" else (P3[-1] - P3[-2])
                    tg = tg / max(np.linalg.norm(tg), 1e-9)
                    sl = np.cross(en, tg); sl /= max(np.linalg.norm(sl), 1e-9)
                    tg2 = np.cross(sl, en)   # tangent in the surface plane
                    down = np.array([0.0, 0.0, -1.0]); down = down - en * (down @ en)
                    down = down / max(np.linalg.norm(down), 1e-9) if np.linalg.norm(down) > 1e-6 else tg2
                    sz = hw.get("slider", (0.016, 0.011, 0.005))
                    bx = _tmh.creation.box(extents=sz)
                    Tm = np.eye(4); Tm[:3, :3] = np.c_[sl, tg2, en]; bx.apply_transform(Tm)
                    bx.apply_translation(end + en * (thick + 0.0030 + sz[2] / 2))
                    items.append({"name": f"zip{hi_}_slider", "V": bx.vertices, "F": bx.faces, "mat": "metal", "color": metal_c, "smooth": False, "frame": False})
                    tl_ = hw.get("tab", (0.008, 0.030, 0.0022))
                    tb = _pull_tab(tl_)   # rounded tab with a slot, so it reads as a pull, not a floating block
                    Tm = np.eye(4); Tm[:3, :3] = np.c_[np.cross(down, en), down, en]; tb.apply_transform(Tm)
                    tb.apply_translation(end + en * (thick + 0.0030 + sz[2] * 0.55 + tl_[2] / 2) + down * (tl_[1] / 2 + sz[1] * 0.2))
                    items.append({"name": f"zip{hi_}_pull", "V": tb.vertices, "F": tb.faces, "mat": "metal", "color": metal_c, "smooth": False, "frame": False})
                elif hw["kind"] == "snap":
                    for q, nq in zip(P3, nrm):
                        cy = _tmh.creation.cylinder(radius=hw.get("r", 0.0058), height=0.0032, sections=28)
                        z = nq / max(np.linalg.norm(nq), 1e-9)
                        ax = np.cross([0.0, 0.0, 1.0], z); ax = ax / max(np.linalg.norm(ax), 1e-9) if np.linalg.norm(ax) > 1e-6 else np.array([1.0, 0.0, 0.0])
                        ay = np.cross(z, ax)
                        Tm = np.eye(4); Tm[:3, :3] = np.c_[ax, ay, z]; cy.apply_transform(Tm)
                        cy.apply_translation(q + z * (thick + 0.0016))
                        items.append({"name": f"snap{hi_}", "V": cy.vertices, "F": cy.faces, "mat": "metal", "color": metal_c, "smooth": False, "frame": False})
        for k, ins in enumerate(job.get("inserts") or []):
            # hidden hardware (magnet | stiffener | weight) sewn between two layers: it shows only as a soft dome in
            # the hide over it plus a saddle-stitched ring round it, never as a visible part on top
            names = [M["name"] for M in G["meshes"]]
            if ins["piece"] not in names:
                continue
            i = names.index(ins["piece"])
            M = G["meshes"][i]
            j = int(np.argmin(np.linalg.norm(M["uv"] - np.array(ins["at"]) / 1000.0, axis=1))) + M["offset"]
            pnt = Xr[j]
            # the pocket's plane, not one vertex: average the normals over the piece within 35 mm of the mouth
            near = M["offset"] + np.flatnonzero(np.linalg.norm(Xr[M["offset"]:M["offset"] + len(M["uv"])] - pnt, axis=1) < 0.035)
            nrm = nf(Xr[near]).mean(0) if len(near) else nf(pnt)[0]
            nrm = nrm / max(np.linalg.norm(nrm), 1e-9)
            up = np.array([0.0, 0.0, 1.0]) - nrm * nrm[2]
            up = up / max(np.linalg.norm(up), 1e-9)
            sd = np.cross(up, nrm)
            R = float(ins.get("d", 0.019)) / 2 + 0.002  # dome runs out 2 mm past the insert
            h = float(ins.get("h", 0.0012))
            base = pnt + nrm * thick  # outer face of the hide (render positions already carry the patch layers)
            nr, na = 10, 36
            rr = np.linspace(0, 1, nr)
            aa = np.linspace(0, 2 * np.pi, na, endpoint=False)
            Vd = [base + nrm * (h - 0.0003)]
            for r_ in rr[1:]:
                z = h * (1 - r_ ** 2) ** 2 - 0.0003  # smooth falloff, edge sinks just under the surface
                for a in aa:
                    Vd.append(base + (np.cos(a) * sd + np.sin(a) * up) * R * r_ + nrm * z)
            Fd = [(0, 1 + (q + 1) % na, 1 + q) for q in range(na)]
            for ri in range(nr - 2):
                o0, o1 = 1 + ri * na, 1 + (ri + 1) * na
                for q in range(na):
                    a_, b_ = o0 + q, o0 + (q + 1) % na
                    Fd += [(a_, b_, o1 + (q + 1) % na), (a_, o1 + (q + 1) % na, o1 + q)]
            # conform the dome to the hide under it (IDW onto that piece's render surface), so it is a displacement
            # of the surface, not a disc laid on it
            from scipy.spatial import cKDTree as _K
            pv = np.nonzero(pid == i)[0]
            kt = _K(Xr[pv])
            Vd = np.array(Vd)
            hgt = (Vd - base) @ nrm
            dd, jj = kt.query(Vd - np.outer(hgt, nrm), k=4)
            ww = 1.0 / np.maximum(dd, 1e-4) ** 2
            S = (Xr[pv][jj] * ww[..., None]).sum(1) / ww.sum(1)[:, None]
            Vd = S + nf(S) * (thick + hgt[:, None])
            tn = ins.get("tone", M["piece"].spec.get("tone"))
            if o.get("insert_dome", True):  # false: the insert sits flush, only its stitched ring shows
                items.append({"name": f"insert{k}", "V": Vd, "F": np.array(Fd), "mat": tmat.get(tn, mat),
                              "color": tones.get(tn, col), "smooth": True, "frame": False})
            if o.get("stitch") and ins.get("ring", 0.006):
                rs = float(ins.get("d", 0.019)) / 2 + float(ins.get("ring", 0.006))
                ring = np.array([base + (np.cos(a) * sd + np.sin(a) * up) * rs for a in np.linspace(0, 2 * np.pi, 72)])
                if not o.get("snap_curves", True):  # conform to the cloth vertices (lumpy); the snap below does it cleanly
                    dd, jj = kt.query(ring, k=4)
                    ww = 1.0 / np.maximum(dd, 1e-4) ** 2
                    ring = (Xr[pv][jj] * ww[..., None]).sum(1) / ww.sum(1)[:, None]
                    ring = ring + nf(ring) * thick
                items.append({"name": f"insert{k}_ring", "curve": topstitch(ring, nf, rows=(0.0,), lift=0.0004),
                              "radius": 0.00045, "mat": "clay", "color": _rgb(o["stitch"]), "frame": False})
        if o.get("snap_curves", True):
            _snap_curves(items, WV, WF, nf_w, thick, log)
        items += hw_items
        for k, it in enumerate(o.get("props") or []):  # simple extra meshes (buttons, straps, tools), already in place
            items.append({"name": f"prop{k}", **it, "frame": False})
        lo, hi = WV.min(0), WV.max(0)
        if o.get("frame", "garment") == "full":
            tgt, hgt = (0, 0, 1.02), 1.95
        else:  # product framing: the garment fills the frame with ~9% margin (PHOTO_STANDARD)
            tgt, hgt = (lo + hi) / 2, (hi[2] - lo[2]) * 1.2
        if o.get("items_dump"):  # the render scene as data, so several garments can be layered into one fit render
            import pickle
            with open(o["items_dump"], "wb") as fh:
                pickle.dump({"items": items, "target": tgt, "height": hgt, "n_body": n_body}, fh)
        if o.get("items_only"):
            return {"outputs": files, "checks": checks, "not_checked": unseen, "must_check": list(truth_check.MUST_STATE), "metrics": {}, "seams": G["seam_report"]}
        imgs = render_views(items, out, o["views"], size=tuple(o["size"]), samples=o["samples"],
                            target=tgt, height=hgt, device=None if dev != "cpu" else "cpu", log=log,
                            floor=o.get("frame", "garment") == "full", ground=o.get("ground", "#000000"))
        files["views"] = [os.path.basename(p) for p in imgs]
        T["render"] = time.time() - t
    return {"outputs": files, "checks": checks, "not_checked": unseen, "must_check": list(truth_check.MUST_STATE), "metrics": {"seconds": {k: round(v, 2) for k, v in T.items()},
            "particles": cl.n, "triangles": int(len(tris)), "seam_pairs": int(len(G["pairs"])), "device": str(dev),
            "steps": n_sew + n_pose + i_settle}, "seams": G["seam_report"]}


def radial_hull(P, z=(0.40, 1.70), rmax=0.21, dz=0.005, dphi_deg=2.0, axis=(0.0, -0.005), smooth=2, rmax_z=None):
    """Closed surface r(z, bearing) round the torso axis enclosing every point of P (within rmax of the axis):
    max radius per bin, dilated one bin, lightly smoothed, capped top and bottom. Bins with no points sit on the
    axis (inside the body). rmax_z=[[z, rmax], ...] varies the reach with height (wide below the hands for a
    flared hem, narrow at the arms). Returns V, F (outward), vertex normals."""
    P = np.asarray(P, float)
    ax, ay = axis
    dx, dy = P[:, 0] - ax, P[:, 1] - ay
    rho = np.hypot(dx, dy)
    if rmax_z:
        zz, rr = np.asarray(rmax_z, float).T
        rlim = np.interp(P[:, 2], zz, rr)
    else:
        rlim = rmax
    k = (rho < rlim) & (P[:, 2] >= z[0]) & (P[:, 2] <= z[1])
    zb = np.arange(z[0], z[1] + dz, dz)
    nphi = int(round(360.0 / dphi_deg))
    R = np.zeros((len(zb), nphi))
    iz = np.clip(((P[k, 2] - z[0]) / dz).astype(int), 0, len(zb) - 1)
    ip = (((np.arctan2(dy[k], dx[k]) + np.pi) / (2 * np.pi)) * nphi).astype(int) % nphi
    np.maximum.at(R, (iz, ip), rho[k])
    D = R.copy()
    for a in (-1, 1):
        D = np.maximum(D, np.roll(R, a, 1))
    R = D.copy()
    for a in (-1, 1):
        R[1:-1] = np.maximum(R[1:-1], D[1 + a:len(D) - 1 + a])
    for _ in range(smooth):  # smooth upward only (never pull the hull inside a point)
        S = (R + np.roll(R, 1, 1) + np.roll(R, -1, 1)) / 3.0
        R = np.maximum(R, S)
    R = np.maximum(R, 0.002)
    ph = (np.arange(nphi) + 0.5) / nphi * 2 * np.pi - np.pi
    V = np.stack([ax + R * np.cos(ph)[None], ay + R * np.sin(ph)[None], np.broadcast_to(zb[:, None], R.shape)], -1).reshape(-1, 3)
    idx = np.arange(len(zb) * nphi).reshape(len(zb), nphi)
    a_, b_ = idx[:-1], np.roll(idx, -1, 1)[:-1]
    c_, d_ = idx[1:], np.roll(idx, -1, 1)[1:]
    F = np.concatenate([np.stack([a_, b_, c_], -1).reshape(-1, 3), np.stack([b_, d_, c_], -1).reshape(-1, 3)])
    nb, nt = len(V), len(V) + 1
    V = np.vstack([V, [ax, ay, zb[0]], [ax, ay, zb[-1]]])
    bot = np.stack([np.full(nphi, nb), idx[0, 1:].tolist() + [idx[0, 0]], idx[0]], -1)
    top = np.stack([np.full(nphi, nt), idx[-1], idx[-1, 1:].tolist() + [idx[-1, 0]]], -1)
    F = np.concatenate([F, bot, top])
    cen = V[F].mean(1)
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    out = cen - np.c_[np.full(len(cen), ax), np.full(len(cen), ay), cen[:, 2]]
    out[np.abs(out).sum(1) < 1e-9] = 0
    out[len(F) - 2 * nphi:len(F) - nphi, 2] = -1.0  # caps face down / up
    out[len(F) - nphi:, 2] = 1.0
    flip = (fn * out).sum(1) < 0
    F[flip] = F[flip][:, [0, 2, 1]]
    N = np.zeros_like(V)
    np.add.at(N, F.reshape(-1), np.repeat(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), 3, 0))
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
    return V, F, N


def _straighten(P, win=9, corner_deg=25.0):
    """Moving-average a seam path, but hold every corner (dovetail tails, notches) and the ends where they are."""
    from scipy.ndimage import uniform_filter1d
    P = np.asarray(P, float)
    n = len(P)
    if n < 5:
        return P
    a, b = P[1:-1] - P[:-2], P[2:] - P[1:-1]
    cos = (a * b).sum(1) / np.maximum(np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1), 1e-12)
    hold = np.zeros(n, bool)
    hold[[0, n - 1]] = True
    hold[1:-1] = np.degrees(np.arccos(np.clip(cos, -1, 1))) > corner_deg
    Q = P.copy()
    idx = np.flatnonzero(hold)
    for s_, e_ in zip(idx[:-1], idx[1:]):  # smooth each straight-ish run between held points, ends pinned
        if e_ - s_ < 4:
            continue
        seg = P[s_:e_ + 1]
        w = min(win, (len(seg) // 2) * 2 - 1)
        sm = uniform_filter1d(seg, w, axis=0, mode="nearest")
        t = np.linspace(0, 1, len(seg))[:, None]
        line = seg[0] + (seg[-1] - seg[0]) * t
        sm = sm - (uniform_filter1d(line, w, axis=0, mode="nearest") - line)  # no end pull-in
        sm[0], sm[-1] = seg[0], seg[-1]
        Q[s_:e_ + 1] = sm
    return Q


def _pull_tab(ext):
    """Zip pull: an elliptical ring (w, length, thickness in m), long axis along local y, so it reads as a pull and not a flat block."""
    import trimesh
    w, l, t = ext
    ring = trimesh.creation.annulus(r_min=w * 0.30, r_max=w * 0.5, height=t, sections=36)
    ring.apply_scale([1.0, l / w, 1.0])
    return ring


def _snap_curves(items, WV, WF, nf, thick, log=print):
    """Seam ridges and stitch rows were laid on the control cage; the render smooths the hide (subsurf), which pulls
    convex edges in, so curves floated off sleeves and side seams. Project every curve point onto a once-subdivided
    copy of the welded hide and lift it off the outer face (seam ridge: on the face; stitches: 0.4 mm proud)."""
    import trimesh
    from trimesh.proximity import closest_point
    m = trimesh.Trimesh(WV, WF, process=False).subdivide_loop(iterations=1)
    # the render solidifies the hide along its face winding; draped cloth comes out wound inward, so the visible face
    # is the cloth surface itself and adding `thick` floated every stitch ~2 mm off it (white gap at the silhouette)
    c0 = WV[WF].mean(1)
    fn0 = np.cross(WV[WF[:, 1]] - WV[WF[:, 0]], WV[WF[:, 2]] - WV[WF[:, 0]])
    outward = float(np.mean(np.sign((fn0 * nf(c0)).sum(1)))) > 0
    base = thick if outward else 0.0
    log("snap_curves_face", outward=outward)
    moved = dropped = 0
    for it in items:
        if "curve" not in it:
            continue
        nm = it.get("name", "")
        if not nm.startswith(("seam", "topstitch", "line_", "lstitch_", "insert")):
            continue
        lift = base + (0.0005 if nm.startswith(("seam", "line_")) else 0.0009)
        polys = it["curve"] if isinstance(it["curve"], (list, tuple)) else [it["curve"]]
        out = []
        for P in polys:
            P = np.asarray(P, float)
            if len(P) == 0:
                out.append(P)
                continue
            n = nf(P)
            # move each point along its own normal onto the smoothed hide (a nearest-point snap slid ring halves
            # across the placket); a miss falls back to the nearest point, and anything still off is dropped below
            loc, ri, _ = m.ray.intersects_location(P + n * 0.008, -n, multiple_hits=False)
            Q = P.copy()
            hit = np.zeros(len(P), bool)
            if len(ri):
                h = ((P[ri] + n[ri] * 0.008 - loc) * n[ri]).sum(1)
                ok = h < 0.016
                Q[ri[ok]] = loc[ok] + n[ri[ok]] * lift
                hit[ri[ok]] = True
            if (~hit).any():
                cp, _, tri = closest_point(m, P[~hit])
                Q[~hit] = cp + m.face_normals[tri] * np.sign((m.face_normals[tri] * n[~hit]).sum(1) + 1e-9)[:, None] * lift
            if len(P) <= 6:  # a stitch dash moves as one piece: per-point snaps on overlapping layers bent dashes into chevrons
                dv = Q - P
                hv = hit if hit.any() else np.ones(len(P), bool)
                Q = P + np.median(dv[hv], axis=0)
            # anything still off the hide is dropped, never drawn floating ("snap them onto the panel or drop them")
            _, gap, _ = closest_point(m, Q)
            keep = gap < lift + 0.0015
            dropped += int((~keep).sum())
            moved += int((np.linalg.norm(Q - P, axis=1) > 0.001).sum())
            runs, cur = [], []
            for k in range(len(Q)):
                if keep[k]:
                    cur.append(Q[k])
                elif cur:
                    runs.append(cur); cur = []
            if cur:
                runs.append(cur)
            out += [np.asarray(r) for r in runs if len(r) >= 2]
        it["curve"] = out if isinstance(it["curve"], (list, tuple)) or len(out) != 1 else out[0]
        it["surf_lift"] = lift - base  # the renderer re-snaps onto its own subdivided hide
    log("snap_curves", moved=moved, dropped=dropped)
