"""verb `glove`: a glove pattern job -> sewn round the hand form's armature, filled, seated -> checks, fit report, stills.

Job (mm, all pieces drawn on their STITCH lines in the hand frame of hand.py):
  patterns[i] = {name, tone, points [[x, y, flag]] (flag 0 = corner, as in the drape jobs), place, holes, engrave}
    place {"kind": "flat", "side": +1 palm | -1 back}            a panel laid over that face of the hand
    place {"kind": "between", "on": piece, "line", "f0", "f1"}   a fourchette: bent along that span of the panel's
                                                                 outline, its width across the hand's thickness
  seams[j]    = the drape format; kind "outseam" (edges out, the allowance shows as a ridge) or "dovetail" (butted)
  tag         = {piece, at, size, color, thick_mm, holes}; tones = {tone: "#hex"}; hand = {length, circ, ...}
  leather_mm, allowance_mm

Stages: sew (seams close round the hand form shrunk by 8 mm, no gravity) -> fill (the form grows back to size,
which is the fit test: a glove that is too small shows as stretch) -> seat (hand upright, gravity pulls the glove down
onto the webs). Checks: seams_closed, no_penetration, stretch, clipping (leather through the form, leather through
leather). `fit` in run.json is the pattern report: tip slack and girth ease per finger, wrist opening, strain by piece.
"""
import json
import os
import time

import numpy as np

from . import hand as hf
from . import pattern
from .drape import _rgb, weld
from .sim_xpbd import Cloth

DEFAULTS = dict(h=0.002, dt=1 / 600, iters=6, sew_s=1.2, fill_s=1.8, seat_s=1.8, density=None, device=None,
                hand_res=1.0, shrink0=0.008, zc=0.008, bend_rel=0.2, stretch_alpha=1e-8, compress_rel=0.3, mu=0.3, gravity=1.5,
                render=True, views=["front", "back", "34"], samples=128, width=1080, room="white",
                stitch="#E7DFD0", clip_tol_mm=0.5, studio_kit="/mnt/project-files/reels/one-studio")


import warp as wp
from .sim_xpbd import k_apply, k_dist_gs, k_predict, k_self, k_vel


@wp.func
def _vol(vol: wp.array3d(dtype=float), i: int, j: int, k: int):
    return vol[wp.clamp(i, 0, vol.shape[0] - 1), wp.clamp(j, 0, vol.shape[1] - 1), wp.clamp(k, 0, vol.shape[2] - 1)]


@wp.func
def _sdf(vol: wp.array3d(dtype=float), lo: wp.vec3, inv: float, h: wp.vec3):
    """trilinear sample of the hand field (m) at hand-frame point h (m); far outside the grid reads as far away"""
    q = (h - lo) * inv
    if q[0] < 0.0 or q[1] < 0.0 or q[2] < 0.0 or q[0] > float(vol.shape[0] - 1) or q[1] > float(vol.shape[1] - 1) \
            or q[2] > float(vol.shape[2] - 1):
        return 1.0
    i = int(wp.floor(q[0]))
    j = int(wp.floor(q[1]))
    k = int(wp.floor(q[2]))
    fx = q[0] - float(i)
    fy = q[1] - float(j)
    fz = q[2] - float(k)
    c00 = _vol(vol, i, j, k) * (1.0 - fx) + _vol(vol, i + 1, j, k) * fx
    c10 = _vol(vol, i, j + 1, k) * (1.0 - fx) + _vol(vol, i + 1, j + 1, k) * fx
    c01 = _vol(vol, i, j, k + 1) * (1.0 - fx) + _vol(vol, i + 1, j, k + 1) * fx
    c11 = _vol(vol, i, j + 1, k + 1) * (1.0 - fx) + _vol(vol, i + 1, j + 1, k + 1) * fx
    return (c00 * (1.0 - fy) + c10 * fy) * (1.0 - fz) + (c01 * (1.0 - fy) + c11 * fy) * fz


@wp.kernel
def k_body_sdf(x: wp.array(dtype=wp.vec3), xp: wp.array(dtype=wp.vec3), w: wp.array(dtype=float),
               vol: wp.array3d(dtype=float), lo: wp.vec3, inv: float, shrink: float, thick: float, mu: float):
    """collision against the hand field: the form shrunk by `shrink` (m) is the level set field = -shrink.
    World (X, Y, Z) = hand (-x, z, y)."""
    i = wp.tid()
    if w[i] == 0.0:
        return
    p = x[i]
    h = wp.vec3(-p[0], p[2], p[1])
    d = _sdf(vol, lo, inv, h)
    pen = thick - (d + shrink)
    if pen > 0.0:
        e = 0.0007
        gx = _sdf(vol, lo, inv, h + wp.vec3(e, 0.0, 0.0)) - _sdf(vol, lo, inv, h - wp.vec3(e, 0.0, 0.0))
        gy = _sdf(vol, lo, inv, h + wp.vec3(0.0, e, 0.0)) - _sdf(vol, lo, inv, h - wp.vec3(0.0, e, 0.0))
        gz = _sdf(vol, lo, inv, h + wp.vec3(0.0, 0.0, e)) - _sdf(vol, lo, inv, h - wp.vec3(0.0, 0.0, e))
        n = wp.vec3(-gx, gz, gy)
        L = wp.length(n)
        if L > 1.0e-9:
            n = n / L
            p = p + n * wp.min(pen, 0.004)
            mv = p - xp[i]
            tn = mv - n * wp.dot(mv, n)
            x[i] = p - tn * mu


class GloveCloth(Cloth):
    """the garment solver with the body as a sampled field instead of a mesh (same constraints, same order)"""

    def set_field(self, vol_mm, lo_mm, res_mm):
        self.vol = wp.array(np.ascontiguousarray(vol_mm, np.float32) / 1000.0, dtype=float, device=self.dev)
        self.vlo = wp.vec3(*(np.asarray(lo_mm, float) / 1000.0))
        self.vinv = 1000.0 / float(res_mm)

    def step(self, dt, iters=20, seam_scale=0.0, seam_alpha=1e-9, g=-9.81, damp=0.99, stretch_alpha=1e-8,
             bend_alpha=5e-5, compress_alpha=2e-6, self_r=0.004, thick=0.004, mu=0.4, self_every=3, shrink=0.0):
        n = self.n
        wp.launch(k_predict, n, [self.x, self.v, self.w, self.xp, wp.vec3(0, 0, g), dt, damp], device=self.dev)
        a_s, a_b, a_m, a_c = (a / dt ** 2 for a in (stretch_alpha, bend_alpha, seam_alpha, compress_alpha))
        self.lam.zero_()
        for it in range(iters):
            for start, cnt in self.colour_ranges:
                wp.launch(k_dist_gs, cnt, [self.x, self.w, self.Cc, self.Cr, self.Ck, self.lam, start, a_s, a_b, a_m,
                                           a_c, seam_scale, self.Cs], device=self.dev)
            if self_r > 0 and it % self_every == 0:
                self.grid.build(self.x, self_r)
                wp.launch(k_self, n, [self.x, self.w, self.grid.id, self.uv, self.piece, self.root, self_r, self.dx,
                                      self.cnt], device=self.dev)
                wp.launch(k_apply, n, [self.x, self.dx, self.cnt, 1.0], device=self.dev)
            wp.launch(k_body_sdf, n, [self.x, self.xp, self.w, self.vol, self.vlo, self.vinv, shrink, thick,
                                      mu if it == iters - 1 else 0.0], device=self.dev)
        wp.launch(k_vel, n, [self.x, self.xp, self.v, dt, 3.0], device=self.dev)


def from_world(P):
    P = np.asarray(P, float)
    return np.stack([-P[..., 0], P[..., 2], P[..., 1]], -1)


def _place(G, zc):
    """Start positions in the hand frame (m): panels flat either side of the armature, fourchettes bent between."""
    names = [M["name"] for M in G["meshes"]]
    out = []
    for M in G["meshes"]:
        pl = M["piece"].spec.get("place") or {"kind": "flat", "side": 1}
        uv = M["uv"]
        if pl["kind"] == "flat":
            X = np.c_[uv[:, 0], uv[:, 1], np.full(len(uv), zc * float(pl["side"]))]
        else:
            host = G["meshes"][names.index(pl["on"])]["piece"].lines[int(pl["line"])]
            d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(host, axis=0), axis=1))]
            L = uv[:, 0].max() - uv[:, 0].min()
            s = (pl["f0"] + (pl["f1"] - pl["f0"]) * (uv[:, 0] - uv[:, 0].min()) / L) * d[-1]
            half = np.abs(uv[:, 1]).max()
            X = np.c_[np.interp(s, d, host[:, 0]), np.interp(s, d, host[:, 1]), uv[:, 1] / half * zc]
        out.append(X)
    return np.vstack(out)


def _pair_kinds(G):
    k, kinds = 0, []
    for s in G["seam_report"]:
        n = max(s["na"], s["nb"])
        kinds += [s.get("kind") or ""] * n
        k += n
    return np.array(kinds, object)


def _loop_girth(V, F, pt, nrm):
    """perimeter (m) of the section loop of mesh (V, F) round point pt in the plane through pt with normal nrm"""
    import trimesh
    from shapely.geometry import Polygon, Point
    m = trimesh.Trimesh(V, F, process=False)
    sec = m.section(plane_origin=pt, plane_normal=nrm)
    if sec is None:
        return None
    nrm = np.asarray(nrm, float) / np.linalg.norm(nrm)
    a = np.cross(nrm, [0.0, 0.0, 1.0] if abs(nrm[2]) < 0.9 else [1.0, 0.0, 0.0])
    a /= np.linalg.norm(a)
    b = np.cross(nrm, a)
    best, bd = None, 1e9
    for L in sec.discrete:
        q = np.c_[(L - pt) @ a, (L - pt) @ b]
        closed = np.linalg.norm(L[0] - L[-1]) < 1e-6
        per = float(np.linalg.norm(np.diff(L, axis=0), axis=1).sum())
        if closed and len(q) > 3:
            try:
                if Polygon(q).buffer(0).contains(Point(0, 0)):
                    return per
            except Exception:
                pass
        d = float(np.linalg.norm(q, axis=1).min())
        if d < bd:
            bd, best = d, per
    return best


def fit_report(Xh, tris, pairs, pid, names, strain_v, bV, bF, hand_kw, t):
    """What the drape says about the pattern. Xh = cloth in the hand frame (m)."""
    Hm = hf.measures(bV, bF, **hand_kw)
    WV, WF = weld(Xh, tris, pairs)
    rep = {"hand": {k: v for k, v in Hm.items() if not isinstance(v, dict)}, "fingers": {}}
    sk = hf.skeleton(**hand_kw)
    for n in ("index", "middle", "ring", "little", "thumb"):
        d = np.array(Hm[n]["dir"])
        tip = np.array(Hm[n]["tip"]) / 1000.0
        mcp = np.array(Hm[n]["mcp"]) / 1000.0
        ax = (WV - mcp) @ d
        lat = np.linalg.norm((WV - mcp) - np.outer(ax, d), axis=1)
        tube = (lat < 0.016) & (ax > (tip - mcp) @ d - 0.03)
        end = float(ax[tube].max()) if tube.any() else float("nan")
        slack = (end - (tip - mcp) @ d) * 1000.0 - t * 500.0
        row = {"tip_slack_mm": round(slack, 1)}
        L = float((tip - mcp) @ d)
        segs = sk[n]["pts"]
        for lab, j in ((("ip", 2),) if n == "thumb" else (("pip", 1), ("dip", 2))):
            s_ = float(np.linalg.norm(segs[j] - segs[0])) / float(np.linalg.norm(segs[4] - segs[0])) * L
            g = _loop_girth(WV, WF, mcp + d * s_, d)
            hg = Hm[n]["dip_girth" if lab == "ip" else f"{lab}_girth"]
            if g:
                inner = g * 1000.0 - np.pi * t * 1000.0
                row[f"{lab}_glove_inner_girth_mm"] = round(inner, 1)
                row[f"{lab}_hand_girth_mm"] = hg
                row[f"{lab}_ease_mm"] = round(inner - hg, 1)
        rep["fingers"][n] = row
    for lab, y, hk in (("knuckles", -0.027, "knuckle_girth"), ("wrist_seam", hf.WRIST_Y / 1000.0 + 0.002, "wrist_girth")):
        g = _loop_girth(WV, WF, np.array([0.0615, y, 0.0]), np.array([0.0, 1.0, 0.0]))
        if g:
            inner = g * 1000.0 - np.pi * t * 1000.0
            rep[lab] = {"glove_inner_girth_mm": round(inner, 1), "hand_girth_mm": Hm[hk], "ease_mm": round(inner - Hm[hk], 1)}
    if "wrist_seam" in rep:  # to put the glove on, the knuckles (and the thumb folded in) pass through the wrist seam
        o = rep["wrist_seam"]["glove_inner_girth_mm"]
        need = Hm["knuckle_girth"] + 0.45 * Hm["thumb"]["dip_girth"]
        rep["donning"] = {"opening_inner_girth_mm": o, "hand_knuckle_girth_mm": Hm["knuckle_girth"],
                          "hand_with_thumb_folded_mm_est": round(need, 1), "passes": bool(o >= need),
                          "short_by_mm": round(max(0.0, need - o), 1)}
    rep["strain_by_piece_p95_pct"] = {nm: round(float(np.percentile(strain_v[pid == i], 95)) * 100, 2)
                                      for i, nm in enumerate(names) if (pid == i).any()}
    return rep


def _leather_pairs(Xr, pid, uv, pairs, t, lim):
    """Vertex pairs whose mid-surfaces are closer than `lim`, away from the seam that joins them."""
    from scipy.spatial import cKDTree
    e = np.zeros(0, int)
    pr = cKDTree(Xr).query_pairs(lim, output_type="ndarray")
    if not len(pr):
        return e, e
    i, j = pr[:, 0], pr[:, 1]
    keep = (pid[i] != pid[j]) | (np.linalg.norm(uv[i] - uv[j], axis=1) > 4.0 * t)
    i, j = i[keep], j[keep]
    if not len(i):
        return e, e
    par = np.arange(len(Xr))  # sewn neighbours: both within 3.5 thicknesses of seam vertices sewn to each other

    def fnd(a_):
        while par[a_] != a_:
            par[a_] = par[par[a_]]
            a_ = par[a_]
        return a_
    for p_, q_ in pairs:
        ra, rb = fnd(p_), fnd(q_)
        if ra != rb:
            par[ra] = rb
    sv = np.unique(pairs.reshape(-1))
    root = np.array([fnd(v) for v in sv])
    st = cKDTree(Xr[sv])
    ni = st.query_ball_point(Xr[i], 3.5 * t)
    nj = st.query_ball_point(Xr[j], 3.5 * t)
    ok = np.array([len(set(root[a_]) & set(root[b_])) == 0 for a_, b_ in zip(ni, nj)], bool)
    return i[ok], j[ok]


def separate(X, pid, uv, pairs, t, hand_kw, iters=12, margin=0.00015, keep=0.0004):
    """Leather cannot pass through leather: where two layers ended closer than one thickness (a tight fold between
    two fingers), push them apart to a thickness, then lay any moved point back off the form. Returns (X, moved)."""
    X = X.copy()
    moved = np.zeros(len(X), bool)
    need = (t / 2 + keep) * 1000.0
    for _ in range(iters):
        i, j = _leather_pairs(X, pid, uv, pairs, t, t - margin)
        if not len(i):
            break
        d = X[i] - X[j]
        L = np.linalg.norm(d, axis=1, keepdims=True)
        c = d / np.maximum(L, 1e-9) * (t - margin * 0.3 - L) * 0.5
        acc = np.zeros_like(X); cnt = np.zeros(len(X))
        np.add.at(acc, i, c); np.add.at(acc, j, -c); np.add.at(cnt, i, 1); np.add.at(cnt, j, 1)
        m = cnt > 0
        X[m] += acc[m] / cnt[m, None]
        moved |= m
        P = from_world(X[m]) * 1000.0
        f = hf.field(P, **hand_kw)
        low = f < need
        if low.any():
            Q = P[low]; g = np.zeros_like(Q)
            for k in range(3):
                e = np.zeros(3); e[k] = 0.25
                g[:, k] = hf.field(Q + e, **hand_kw) - hf.field(Q - e, **hand_kw)
            g /= np.maximum(np.linalg.norm(g, axis=1, keepdims=True), 1e-9)
            Q = Q + g * (need - f[low])[:, None]
            idx = np.flatnonzero(m)[low]
            X[idx] = hf.to_world(Q / 1000.0)
    return X, int(moved.sum())


def clip_gate(Xr, N, tris, pid, uv, pairs, t, hand_kw, tol):
    """Hard gate. (a) the leather's inner face against the hand form; (b) leather against leather: two mid-surfaces
    closer than one thickness less the tolerance, away from the seam that joins them."""
    from scipy.spatial import cKDTree
    inner = from_world(Xr - N * (t / 2))
    cen = from_world(Xr[tris].mean(1) - N[tris].mean(1) * (t / 2))
    f = np.r_[hf.field(inner * 1000.0, **hand_kw), hf.field(cen * 1000.0, **hand_kw)]
    deep = np.maximum(0.0, -f)
    a = {"worst_mm": round(float(deep.max()), 3), "points_over_tol": int((deep > tol * 1000).sum()), "points": int(len(f))}
    i, j = _leather_pairs(Xr, pid, uv, pairs, t, t - tol)
    worst, hits = 0.0, int(len(i))
    if hits:
        worst = float((t - np.linalg.norm(Xr[i] - Xr[j], axis=1)).max())
    b = {"worst_overlap_mm": round(worst * 1000, 3), "pairs_over_tol": hits}
    return {"pass": bool(a["points_over_tol"] == 0 and hits == 0), "tol_mm": tol * 1000, "leather_in_form": a,
            "leather_in_leather": b}


def glove(job, out, log, **opts):
    """Sew a glove pattern round the hand form, fill and seat it; outputs state, checks, a fit report and stills."""
    o = {**DEFAULTS, **(job.get("sim") or {}), **opts}
    wp.init()
    dev = o["device"] or ("cuda" if wp.is_cuda_available() else "cpu")
    t = float(job.get("leather_mm", 1.9)) / 1000.0
    hand_kw = {**(job.get("hand") or {}), **(o.get("hand") or {}), "side": job.get("side", "L")}
    T, t0 = {}, time.time()
    G = pattern.build(job, h=o["h"], log=log)
    names = [M["name"] for M in G["meshes"]]
    uv = np.vstack([M["uv"] for M in G["meshes"]])
    tris = np.vstack([M["tris"] + M["offset"] for M in G["meshes"]])
    pid = np.concatenate([np.full(len(M["uv"]), i) for i, M in enumerate(G["meshes"])])
    T["mesh"] = time.time() - t0
    t0 = time.time()
    vol = hf.volume(o["hand_res"], **hand_kw)
    bVh, bF = hf.build_mesh(vol=vol, **hand_kw)
    bV = hf.to_world(bVh)
    T["hand"] = time.time() - t0
    t0 = time.time()
    os.makedirs(out, exist_ok=True)
    state = os.path.join(out, "glove_state.npz")
    n_sew, n_fill, n_seat = (int(o[k] / o["dt"]) for k in ("sew_s", "fill_s", "seat_s"))
    if o.get("from_state"):
        X0 = np.load(o["from_state"])["X"]
        n_sew = n_fill = n_seat = 0
    else:
        X0 = hf.to_world(_place(G, o["zc"]))
    dens = o["density"] or 1000.0 * t  # leather is about 1 g/cm3
    cl = GloveCloth(X0, uv, tris, pid, G["pairs"], bV, bF, density=dens, device=dev, log=log)
    cl.set_field(*vol)
    # compliances relative to a particle's inverse mass, so the hide behaves the same at any mesh size: it does not
    # stretch, gives a little in compression, and bends easily (a hard bend constraint on a 2 mm mesh is origami)
    w2 = 2.0 * float(np.mean(cl.w.numpy()))
    mk = {"stretch_alpha": o["stretch_alpha"], "bend_alpha": o["bend_rel"] * w2 * o["dt"] ** 2,
          "compress_alpha": o["compress_rel"] * w2 * o["dt"] ** 2}
    half = t / 2 + 0.00015   # contact margins: the gate allows 0.5 mm, the solver aims well inside it
    for i in range(n_sew):      # 1. sew round the armature
        f = 1 - min(1.0, (i + 1) / (0.8 * n_sew))
        cl.step(o["dt"], o["iters"], seam_scale=f, g=0.0, damp=0.94, self_r=0.0, thick=half, mu=0.0,
                shrink=o["shrink0"], **mk)
        if i % 120 == 0:
            log("sew", step=i, of=n_sew)
    def stage(nm):
        m_ = cl.metrics()
        log("stage", name=nm, stretch_p95_pct=round(m_["stretch_p95"] * 100, 2), seam_p95_mm=round(m_["seam_gap_p95_mm"], 2),
            pen_max_mm=round(m_["penetration_max_mm"], 2))
    if n_sew:
        stage("sew")
    sr = (t + 0.0002) * float(o.get("self_scale", 1.0))
    for i in range(n_fill):     # 2. the armature grows into the hand
        f = o["shrink0"] * (0.5 + 0.5 * np.cos(np.pi * min(1.0, (i + 1) / (0.85 * n_fill))))
        cl.step(o["dt"], o["iters"], seam_scale=0.0, g=0.0, damp=0.94, self_r=sr, self_every=int(o.get("self_every", 3)), thick=half, mu=0.0, shrink=float(f),
                **mk)
        if i % 120 == 0:
            log("fill", step=i, of=n_fill, shrink_mm=round(float(f) * 1000, 2))
    if n_fill:
        stage("fill")
    if o.get("pose_hand") and n_fill:   # 2b. the hand moves inside the glove (a relaxed thumb comes forward of the palm)
        k0 = {k: hand_kw.get(k, hf.DEFAULT[k]) for k in o["pose_hand"]}
        ns = int(o.get("pose_steps", 15))
        for q in range(1, ns + 1):
            kw = {**hand_kw, **{k: k0[k] + (float(v) - k0[k]) * q / ns for k, v in o["pose_hand"].items()}}
            vol = hf.volume(o["hand_res"] if q == ns else 1.5, **kw)
            cl.set_field(*vol)
            for i in range(int(o.get("pose_sub", 90))):
                cl.step(o["dt"], o["iters"], seam_scale=0.0, g=0.0, damp=0.94, self_r=sr, self_every=int(o.get("self_every", 3)), thick=half, mu=0.0, **mk)
            log("pose", step=q, of=ns, **{k: round(float(v), 1) for k, v in kw.items() if k in o["pose_hand"]})
        hand_kw = kw
        bVh, bF = hf.build_mesh(vol=vol, **hand_kw)
        bV = hf.to_world(bVh)
        stage("pose")
    # 3. upright: a light pull seats the crotches on the webs. Not full gravity: a few solver passes per step cannot
    # carry a hanging chain of 2 mm links, the glove would sag by several percent, and it weighs 140 g anyway
    for i in range(n_seat):
        cl.step(o["dt"], o["iters"] if i < n_seat * 0.6 else 2 * o["iters"], seam_scale=0.0, g=-float(o["gravity"]),
                damp=0.97 if i < n_seat * 0.6 else 0.9, self_r=sr, self_every=int(o.get("self_every", 3)), thick=half, mu=o["mu"], **mk)
        if i % 120 == 0:
            log("seat", step=i, of=n_seat)
    T["simulate"] = time.time() - t0
    Xf = cl.positions()
    m = cl.metrics()
    E = cl.E.numpy()
    Le = np.linalg.norm(Xf[E[:, 0]] - Xf[E[:, 1]], axis=1)
    st = np.where(cl.rest_s > 0.001, Le / np.maximum(cl.rest_s, 1e-9) - 1, 0.0)
    strain_v = np.zeros(len(Xf))
    np.maximum.at(strain_v, E[:, 0], st)
    np.maximum.at(strain_v, E[:, 1], st)
    depth = np.maximum(0.0, t * 500.0 - hf.field(from_world(Xf) * 1000.0, **hand_kw))   # inner face inside the form, mm
    pen_pct = float((depth > 0.5).mean() * 100)
    checks = {
        "seams_closed": {"pass": m["seam_gap_p95_mm"] < 1.0, "p95_mm": round(m["seam_gap_p95_mm"], 2),
                         "max_mm": round(m["seam_gap_max_mm"], 2)},
        "no_penetration": {"pass": pen_pct < 0.5, "pct": round(pen_pct, 3), "max_mm": round(float(depth.max()), 2)},
        "stretch": {"pass": m["stretch_p95"] < 0.03, "p95_pct": round(m["stretch_p95"] * 100, 2),
                    "max_pct": round(m["stretch_max"] * 100, 2)},
    }
    np.savez_compressed(state, X=Xf, uv=uv, tris=tris, piece=pid, pairs=G["pairs"], strain=strain_v)
    fit = fit_report(from_world(Xf), tris, G["pairs"], pid, names, strain_v, bVh, bF, hand_kw, t)
    json.dump(fit, open(os.path.join(out, "fit.json"), "w"), indent=1)
    files = {"state": "glove_state.npz", "fit": "fit.json"}
    from .glove_scene import build_items, relax
    kd = _pair_kinds(G)
    Xs = relax(Xf, tris, G["pairs"], t, hand_kw, iters=int(o.get("relax_iters", 120)), mu=float(o.get("relax_mu", -0.3)),
               free=np.unique(G["pairs"][kd == "outseam"].reshape(-1)))
    Xs, n_sep = separate(Xs, pid, uv, G["pairs"], t, hand_kw)
    log("separate", moved=n_sep)
    items, Xr, Nr, rep_scene = build_items(job, G, Xs, uv, tris, pid, bV, bF, t, o, log)
    clip = clip_gate(Xr, Nr, tris, pid, uv, G["pairs"], t, hand_kw, float(o["clip_tol_mm"]) / 1000.0)
    checks["clipping"] = clip
    json.dump(clip, open(os.path.join(out, "clipping.json"), "w"), indent=1)
    log("checks", **checks)
    import pickle
    with open(os.path.join(out, "items.pkl"), "wb") as fh:
        pickle.dump({"items": items}, fh)
    files["items"] = "items.pkl"
    if not clip["pass"] and not o.get("allow_clip"):
        raise RuntimeError(f"clipping gate failed: {json.dumps(clip)}")
    if o["render"]:
        t0 = time.time()
        from .glove_scene import render_studio
        files["views"] = render_studio(items, out, o, log)
        T["render"] = time.time() - t0
    return {"outputs": files, "checks": checks, "fit": fit,
            "metrics": {"seconds": {k: round(v, 2) for k, v in T.items()}, "particles": cl.n,
                        "triangles": int(len(tris)), "seam_pairs": int(len(G["pairs"])), "device": str(dev),
                        "steps": n_sew + n_fill + n_seat, **rep_scene}, "seams": G["seam_report"]}
