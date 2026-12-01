"""Render geometry for a draped glove: real thickness, outseam ridges, saddle stitches in the laser holes, engraving,
the tag. Everything is built from the job (holes and outlines are the cut files' own), nothing is drawn by hand.

An outseam joins two panels flesh to flesh with the raw edges out: both allowances turn outward along the seam and
lie face to face. Here each panel's mid-surface is shifted half a thickness to its own side at such a seam and
extended by the allowance, then given thickness, so the ridge shows both hides and their cut edges.
"""
import os
import sys

import numpy as np

from .drape import _rgb

EDGE = {"peach": "#7a5238", "ash": "#231f1d"}      # laser-cut edge: darkened, a little charred
ENGRAVE = {"peach": "#8a5a3a", "ash": "#1c1917"}   # laser engraving on each hide


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


class _Locator:
    """pattern point (uv, m) on one piece -> barycentric position on any per-vertex array of that piece"""

    def __init__(self, uv, F):
        from scipy.spatial import cKDTree
        self.uv, self.F = uv, F
        self.tree = cKDTree(uv[F].mean(1))

    def __call__(self, Q):
        Q = np.atleast_2d(Q)
        k = min(12, len(self.F))
        _, J = self.tree.query(Q, k=k)
        T = np.zeros(len(Q), int)
        B = np.zeros((len(Q), 3))
        best = np.full(len(Q), -1e9)
        for c in range(k):
            f = self.F[J[:, c]]
            a, b, cc = self.uv[f[:, 0]], self.uv[f[:, 1]], self.uv[f[:, 2]]
            v0, v1, v2 = b - a, cc - a, Q - a
            den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
            den = np.where(np.abs(den) < 1e-18, 1e-18, den)
            b1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
            b2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
            b0 = 1 - b1 - b2
            score = np.minimum(np.minimum(b0, b1), b2)
            m = score > best
            best[m] = score[m]
            T[m] = J[m, c]
            B[m] = np.c_[b0, b1, b2][m]
        B = np.clip(B, 0, None)
        B /= B.sum(1, keepdims=True)
        return T, B

    def at(self, Q, A):
        T, B = self(Q)
        f = self.F[T]
        return (A[f] * B[..., None]).sum(1)


def _tubes(segs, r, sides=6):
    """short thread dashes as closed prisms: segs (n, 2, 3) -> (V, F)"""
    segs = np.asarray(segs, float).reshape(-1, 2, 3)
    if not len(segs):
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    a, b = segs[:, 0], segs[:, 1]
    ax = _unit(b - a)
    ref = np.where(np.abs(ax[:, 2:3]) < 0.9, [[0.0, 0.0, 1.0]], [[1.0, 0.0, 0.0]])
    u = _unit(np.cross(ax, ref))
    v = np.cross(ax, u)
    ang = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    ring = (np.cos(ang)[None, :, None] * u[:, None] + np.sin(ang)[None, :, None] * v[:, None]) * r
    V = np.concatenate([a[:, None] + ring, b[:, None] + ring, a[:, None], b[:, None]], axis=1)  # (n, 2s+2, 3)
    F = []
    for q in range(sides):
        q2 = (q + 1) % sides
        F += [(q, q2, sides + q2), (q, sides + q2, sides + q), (2 * sides, q2, q), (2 * sides + 1, sides + q, sides + q2)]
    F = np.array(F)
    n, m = len(segs), 2 * sides + 2
    Fa = (F[None] + (np.arange(n) * m)[:, None, None]).reshape(-1, 3)
    return V.reshape(-1, 3), Fa


def _even_odd(contours):
    from shapely.geometry import Polygon
    polys = []
    for c in contours:
        if len(c) >= 3:
            p = Polygon(c).buffer(0)
            if not p.is_empty:
                polys.append(p)
    polys.sort(key=lambda p: -p.area)
    out = None
    for p in polys:
        out = p if out is None else out.symmetric_difference(p)
    if out is None:
        return []
    return [g for g in getattr(out, "geoms", [out]) if g.geom_type == "Polygon" and g.area > 1e-4]


def _tri_poly(poly, max_area):
    import triangle as tr
    from shapely.geometry import Polygon
    V, S, H = [], [], []
    for ring in [poly.exterior] + list(poly.interiors):
        c = np.asarray(ring.coords)[:-1]
        k = len(V)
        V += c.tolist()
        S += [(k + i, k + (i + 1) % len(c)) for i in range(len(c))]
    for ring in poly.interiors:
        H.append(list(Polygon(ring).representative_point().coords)[0])
    d = dict(vertices=np.array(V), segments=np.array(S))
    if H:
        d["holes"] = np.array(H)
    T = tr.triangulate(d, f"pa{max_area:.4f}Q")
    return T["vertices"], T["triangles"]


def relax(X, tris, pairs, t, hand_kw, iters=10, lam=0.5, mu=-0.52, keep=0.0004, free=None):
    """The hide as it reads at its real thickness: wrinkles finer than the leather is thick are solver noise, so the
    sewn surface gets a volume-keeping (Taubin) smooth with sewn vertices moving as one, then is laid back on the
    form wherever the smooth pulled its inner face closer than `keep`."""
    import scipy.sparse as sp
    from . import hand as hf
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
    W = np.zeros((len(uniq), 3))
    np.add.at(W, inv, X)
    W /= np.bincount(inv)[:, None]
    F = inv[tris]
    e = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    e = np.vstack([e, e[:, ::-1]])
    A = sp.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(len(uniq),) * 2).tocsr()
    A.data[:] = 1.0
    deg = np.maximum(np.asarray(A.sum(1)).ravel(), 1.0)[:, None]
    # outlines stay where they were cut: only vertices on an outseam (free=1) may slide along the surface, every
    # other vertex moves along its normal only, so a dovetail keeps its corners and a hem stays straight
    import trimesh
    fr = np.zeros(len(uniq))
    if free is not None:
        fr[inv[np.asarray(free, int)]] = 1.0
    for _ in range(iters):
        for k in (lam, mu):
            d = k * (A @ W / deg - W)
            N = np.asarray(trimesh.Trimesh(W, F, process=False).vertex_normals)
            dn = (d * N).sum(1, keepdims=True) * N
            W = W + np.where(fr[:, None] > 0, d, dn)
    # back onto the form: the mid-surface stays half a thickness (plus keep) off it
    need = (t / 2 + keep) * 1000.0
    e_ = 0.5
    for _ in range(3):
        H = np.stack([-W[:, 0], W[:, 2], W[:, 1]], -1) * 1000.0
        d = hf.field(H, **hand_kw)
        bad = np.nonzero(d < need)[0]
        if not len(bad):
            break
        g = np.zeros((len(bad), 3))
        for ax in range(3):
            dp = np.zeros(3)
            dp[ax] = e_
            g[:, ax] = hf.field(H[bad] + dp, **hand_kw) - hf.field(H[bad] - dp, **hand_kw)
        g = _unit(g)
        H[bad] += g * (need - d[bad])[:, None]
        W[bad] = np.stack([-H[bad, 0], H[bad, 2], H[bad, 1]], -1) / 1000.0
    return W[inv]


def build_items(job, G, Xf, uv, tris, pid, bV, bF, t, o, log):
    """Returns (items, Xr, Nr, report). Xr = the leather mid-surface as rendered (seam shifts applied), Nr = outward
    normals; the clipping gate runs on these."""
    import trimesh
    from scipy.spatial import cKDTree
    from .glove import _pair_kinds
    allow = float(job.get("allowance_mm", 2.3)) / 1000.0
    meshes = G["meshes"]
    n_all = len(Xf)
    # outward normals: away from the hand, voted per piece
    VN = np.asarray(trimesh.Trimesh(Xf, tris, process=False).vertex_normals).copy()
    away = Xf - bV[cKDTree(bV).query(Xf)[1]]
    for i in range(len(meshes)):
        m = pid == i
        if ((VN[m] * away[m]).sum(1) < 0).mean() > 0.5:
            VN[m] *= -1
    # boundary co-normals (in the surface, pointing off the piece)
    C = np.zeros((n_all, 3))
    for M in meshes:
        o_, nb, F = M["offset"], M["nb"], M["tris"]
        V = Xf[o_:o_ + len(M["uv"])]
        k = np.arange(nb)
        tan = _unit(V[(k + 1) % nb] - V[(k - 1) % nb])
        c = _unit(np.cross(tan, VN[o_ + k]))
        cen = np.zeros((nb, 3))
        cnt = np.zeros(nb)
        for col in range(3):
            idx = F[:, col]
            ok = idx < nb
            np.add.at(cen, idx[ok], V[F[ok]].mean(1))
            np.add.at(cnt, idx[ok], 1)
        cen /= np.maximum(cnt, 1)[:, None]
        flip = ((V[:nb] - cen) * c).sum(1) < 0
        c[flip] *= -1
        C[o_ + k] = c
    kinds = _pair_kinds(G)
    part = {}
    for (a, b), kd in zip(G["pairs"], kinds):
        if kd == "outseam" and pid[a] != pid[b]:
            part.setdefault(int(a), []).append(int(b))
            part.setdefault(int(b), []).append(int(a))
    D = np.zeros((n_all, 3))   # ridge direction
    Mv = np.zeros((n_all, 3))  # the layer's own side of the seam plane
    for a, bs in part.items():
        d = C[a] + C[bs].mean(0)
        if np.linalg.norm(d) < 0.35:
            d = VN[a] + VN[bs].mean(0)
        D[a] = _unit(d)
    for a, bs in part.items():   # both sides share one direction
        D[a] = _unit(D[a] + D[bs].mean(0))
    for a, bs in part.items():
        ma = VN[a] - (VN[a] @ D[a]) * D[a]
        mb = VN[bs].mean(0) - (VN[bs].mean(0) @ D[a]) * D[a]
        m = ma - mb
        Mv[a] = _unit(m) if np.linalg.norm(m) > 1e-6 else VN[a]
    Xr, Nr = Xf.copy(), VN.copy()
    items = [{"name": "hand_form", "V": bV, "F": bF, "mat": "mannequin"}]
    gain = o.get("tone_gain") or {}   # per-tone linear gain, so the rendered hide matches its swatch under the rig
    tones = {k: tuple(c * g for c, g in zip(_rgb(v), gain.get(k, (1, 1, 1)))) for k, v in (job.get("tones") or {}).items()}
    loc, seam_of, ext = {}, {}, {}
    n_fin = 0
    for i, M in enumerate(meshes):
        o_, nb, F = M["offset"], M["nb"], M["tris"]
        n_ = len(M["uv"])
        V, N, puv = Xf[o_:o_ + n_].copy(), VN[o_:o_ + n_].copy(), M["uv"]
        sb = np.array([k for k in range(nb) if (o_ + k) in part], int)   # boundary vertices on an outseam
        d_b, m_b = D[o_ + np.arange(nb)].copy(), Mv[o_ + np.arange(nb)].copy()
        on = np.zeros(nb, bool)
        on[sb] = True
        for _ in range(8):   # smooth the ridge along the seam
            for arr in (d_b, m_b):
                s = arr + np.roll(arr, 1, 0) * np.roll(on, 1)[:, None] + np.roll(arr, -1, 0) * np.roll(on, -1)[:, None]
                arr[on] = _unit(s[on])
        for k in sb:   # the ends of a seam run take their neighbour's ridge, so the allowance ends square at a hem
            for nbk in ((k + 1) % nb, (k - 1) % nb):
                if not on[nbk] and on[(2 * k - nbk) % nb]:
                    d_b[k], m_b[k] = d_b[(2 * k - nbk) % nb], m_b[(2 * k - nbk) % nb]
        if len(sb):
            kt = cKDTree(puv[sb])
            r, j = kt.query(puv)
            w = np.clip(1 - r / (3.0 * t), 0, 1)
            w = w * w * (3 - 2 * w)
            V += m_b[sb[j]] * (t / 2) * w[:, None]
            N[sb] = _unit(N[sb] + m_b[sb])
        Xr[o_:o_ + n_] = V
        Nr[o_:o_ + n_] = N
        loc[i] = _Locator(puv, F)
        seam_of[i] = (sb, d_b, m_b, cKDTree(puv[sb]) if len(sb) else None)
        # extended mesh: the allowance beyond every outseam edge
        fin_id = -np.ones(nb, int)
        fin_id[sb] = n_ + np.arange(len(sb))
        Vx = np.vstack([V, V[sb] + d_b[sb] * allow]) if len(sb) else V
        Nx = np.vstack([N, m_b[sb]]) if len(sb) else N
        # face orientation: outer side = +N
        fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        Fo = F if (fn * N[F].mean(1)).sum() > 0 else F[:, ::-1]
        FF = [Fo]
        for k in sb:
            k2 = (k + 1) % nb
            if on[k2]:
                q = np.array([[k, k2, fin_id[k2]], [k, fin_id[k2], fin_id[k]]])
                nq = np.cross(Vx[q[0, 1]] - Vx[q[0, 0]], Vx[q[0, 2]] - Vx[q[0, 0]])
                FF.append(q if nq @ (m_b[k] + m_b[k2]) > 0 else q[:, ::-1])
                n_fin += 1
        Fx = np.vstack(FF)
        ext[i] = (Vx, Nx, Fx)
        outer, inner = Vx + Nx * (t / 2), Vx - Nx * (t / 2)
        nv = len(Vx)
        tone = M["piece"].spec.get("tone", "")
        col = tones.get(tone, (0.3, 0.2, 0.1))
        items.append({"name": f"leather_{M['name']}", "V": np.vstack([outer, inner]),
                      "F": np.vstack([Fx, Fx[:, ::-1] + nv]), "mat": "leather", "color": col})
        # cut edges: every open edge of the extended sheet
        E = np.vstack([Fx[:, [0, 1]], Fx[:, [1, 2]], Fx[:, [2, 0]]])
        key = np.sort(E, axis=1)
        _, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
        be = E[cnt[inv.reshape(-1)] == 1]
        if len(be):
            Vr = np.vstack([outer[be[:, 0]], outer[be[:, 1]], inner[be[:, 1]], inner[be[:, 0]]])
            ne = len(be)
            a_ = np.arange(ne)
            Fr = np.vstack([np.c_[a_, a_ + ne, a_ + 2 * ne], np.c_[a_, a_ + 2 * ne, a_ + 3 * ne]])
            items.append({"name": f"edge_{M['name']}", "V": Vr, "F": Fr, "mat": "clay",
                          "color": _rgb(EDGE.get(tone, "#3a2a20")), "smooth": False})
    # ---- stitches: thread between consecutive laser holes
    names = [M["name"] for M in meshes]
    dashes, n_holes = [], 0
    tag = job.get("tag")
    tag_holes = np.array(tag["holes"], float) / 1000.0 if tag else np.zeros((0, 2))
    lift_s = 0.00022
    for i, M in enumerate(meshes):
        H = np.array(M["piece"].spec.get("holes") or [], float).reshape(-1, 2) / 1000.0
        if not len(H):
            continue
        n_holes += len(H)
        o_, n_, nb = M["offset"], len(M["uv"]), M["nb"]
        V, N, puv = Xr[o_:o_ + n_], Nr[o_:o_ + n_], M["uv"]
        if tag and M["name"] == tag["piece"] and len(tag_holes):   # the tag's own holes are stitched on the tag
            dt_ = np.linalg.norm(H[:, None] - tag_holes[None], axis=2).min(1)
            H = H[dt_ > 1e-4]
        bt = cKDTree(puv[:nb])
        _, kb = bt.query(H)
        db = np.full(len(H), 1e9)   # distance to the outline itself (its vertices can be a mesh edge apart)
        for k2 in (-1, 0):
            a_, b_ = puv[(kb + k2) % nb], puv[(kb + k2 + 1) % nb]
            ab = b_ - a_
            tt_ = np.clip(((H - a_) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-18), 0, 1)
            db = np.minimum(db, np.linalg.norm(H - (a_ + tt_[:, None] * ab), axis=1))
        sb, d_b, m_b, st = seam_of[i]
        edge = db < 0.0007
        P = loc[i].at(H, V)
        Nh = _unit(loc[i].at(H, N))
        # on a seam: the thread shows on this layer's face of the ridge
        He = np.nonzero(edge)[0]
        if len(He) and st is not None:
            _, js = st.query(H[He])
            dd, mm = d_b[sb[js]], m_b[sb[js]]
            Pe = P[He] + dd * 0.0009 + mm * (t / 2 + lift_s)
            order = np.argsort(kb[He] + 1e-3 * np.arange(len(He)) / max(1, len(He)), kind="stable")
            Pe = Pe[order]
            gap = np.linalg.norm(np.diff(Pe, axis=0), axis=1)
            for k in np.nonzero(gap < 0.0062)[0]:
                a, b = Pe[k], Pe[k + 1]
                u = _unit(b - a)
                dashes.append((a + u * 0.0005, b - u * 0.0005))
        # inside a panel: rows through the backing strip, tack stitches through the tails
        Hi = np.nonzero(~edge)[0]
        if len(Hi):
            Pi = P[Hi] + Nh[Hi] * (t / 2 + lift_s)
            ht = cKDTree(H[Hi])
            pr = ht.query_pairs(0.0052, output_type="ndarray")
            used = np.zeros(len(Hi), bool)
            for a_, b_ in pr:
                a, b = Pi[a_], Pi[b_]
                u = _unit(b - a)
                dashes.append((a + u * 0.0005, b - u * 0.0005))
                used[[a_, b_]] = True
            for k in np.nonzero(~used)[0]:   # a lone hole: one short tack
                q = loc[i].at(np.array([H[Hi[k]] + [0.0, 0.0014], H[Hi[k]] - [0.0, 0.0014]]), V)
                nq = _unit(loc[i].at(np.array([H[Hi[k]] + [0.0, 0.0014], H[Hi[k]] - [0.0, 0.0014]]), N))
                dashes.append((q[0] + nq[0] * (t / 2 + lift_s), q[1] + nq[1] * (t / 2 + lift_s)))
    # ---- engraving: the outlines from the cut file, laid on the grain
    n_eng = 0
    for i, M in enumerate(meshes):
        sp = M["piece"].spec
        cons = sp.get("engrave") or []
        if not cons:
            continue
        o_, n_ = M["offset"], len(M["uv"])
        V, N = Xr[o_:o_ + n_], Nr[o_:o_ + n_]
        EV, EF, k0 = [], [], 0
        for poly in _even_odd([np.asarray(c, float) for c in cons]):
            try:
                v2, f2 = _tri_poly(poly, 0.35)
            except Exception:
                continue
            if sp.get("engrave_mirror"):   # read from outside the back of the hand
                v2 = v2 * [-1.0, 1.0] + [123.0, 0.0]
                f2 = f2[:, ::-1]
            q = v2 / 1000.0
            P3 = loc[i].at(q, V) + _unit(loc[i].at(q, N)) * (t / 2 + 0.00006)
            EV.append(P3)
            EF.append(f2 + k0)
            k0 += len(P3)
        if EV:
            EV, EF = np.vstack(EV), np.vstack(EF)
            n_eng += len(EF)
            items.append({"name": f"engrave_{M['name']}", "V": EV, "F": EF, "mat": "clay",
                          "color": _rgb(ENGRAVE.get(sp.get("tone", ""), "#3a2a20")), "smooth": False})
    # ---- the tag: a small leather label stitched on through its four holes
    if tag and tag["piece"] in names:
        i = names.index(tag["piece"])
        M = meshes[i]
        o_, n_ = M["offset"], len(M["uv"])
        V, N = Xr[o_:o_ + n_], Nr[o_:o_ + n_]
        w, hgt = np.array(tag["size"], float) / 1000.0
        c = np.array(tag["at"], float) / 1000.0
        nx, ny = int(round(w / 0.00075)) + 1, int(round(hgt / 0.00075)) + 1
        gx, gy = np.meshgrid(np.linspace(-w / 2, w / 2, nx), np.linspace(-hgt / 2, hgt / 2, ny), indexing="ij")
        q = np.c_[gx.ravel(), gy.ravel()] + c
        base = loc[i].at(q, V)
        nn = _unit(loc[i].at(q, N))
        tt = float(tag.get("thick_mm", 1.2)) / 1000.0
        lo_, hi_ = base + nn * (t / 2 + 0.00003), base + nn * (t / 2 + tt)
        idx = np.arange(nx * ny).reshape(nx, ny)
        a, b, c_, d_ = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
        Ft = np.vstack([np.c_[a, b, c_], np.c_[a, c_, d_]])
        items.append({"name": "tag", "V": hi_, "F": Ft, "mat": "clay",
                      "color": tuple(c * g for c, g in zip(_rgb(tag.get("color", "#1D847E")), gain.get("tag", (1, 1, 1))))})
        ring = np.r_[idx[:, 0], idx[-1, 1:], idx[-2::-1, -1], idx[0, -2:0:-1]]
        r2 = np.roll(ring, -1)
        nr = len(ring)
        Vr = np.vstack([hi_[ring], hi_[r2], lo_[r2], lo_[ring]])
        a_ = np.arange(nr)
        Fr = np.vstack([np.c_[a_, a_ + nr, a_ + 2 * nr], np.c_[a_, a_ + 2 * nr, a_ + 3 * nr]])
        items.append({"name": "tag_edge", "V": Vr, "F": Fr, "mat": "clay",
                      "color": tuple(x * 0.55 for x in _rgb(tag.get("color", "#1D847E"))), "smooth": False})
        # text on the patch: contours in mm about the patch centre (x across, y up), laid on its top face
        tcons = tag.get("engrave") or []
        if tcons:
            TV, TF, tk = [], [], 0
            for poly in _even_odd([np.asarray(c_, float) for c_ in tcons]):
                try:
                    v2, f2 = _tri_poly(poly, 0.25)
                except Exception:
                    continue
                q2 = v2 / 1000.0 + c
                P3 = loc[i].at(q2, V) + _unit(loc[i].at(q2, N)) * (t / 2 + tt + 0.00005)
                TV.append(P3); TF.append(f2 + tk); tk += len(P3)
            if TV:
                items.append({"name": "tag_text", "V": np.vstack(TV), "F": np.vstack(TF), "mat": "clay",
                              "color": _rgb(tag.get("text_color", "#EFE6D2")), "smooth": False})
        th = np.array(tag["holes"], float) / 1000.0
        Pt = loc[i].at(th, V) + _unit(loc[i].at(th, N)) * (t / 2 + tt + lift_s)
        for a_, b_ in cKDTree(th).query_pairs(0.0052):
            dashes.append((Pt[a_], Pt[b_]))
    if dashes:
        Vs, Fs = _tubes(np.array(dashes), 0.00033)
        items.append({"name": "stitches", "V": Vs, "F": Fs, "mat": "clay", "color": _rgb(o.get("stitch", "#E7DFD0")),
                      "smooth": True})
    rep = {"ridge_quads": int(n_fin), "stitches": len(dashes), "holes": int(n_holes), "engrave_tris": int(n_eng)}
    log("scene", **rep)
    return items, Xr, Nr, rep


VIEW_AZ = {"front": 180.0, "back": 0.0, "34": 232.0, "back34": 34.0, "side": 270.0}


def render_studio(items, out, o, log, prefix="glove"):
    """Stills in the one white studio (reels/one-studio kit): house rig, 50 mm, 1080 x 1920, the palm is the front."""
    import bpy
    kit = o.get("studio_kit")
    if kit not in sys.path:
        sys.path.insert(0, kit)
    import one_studio as OS
    from phlasma.core.render import _add_mesh
    outs = []
    for v in o["views"]:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        os.environ["OS_PCT"] = str(int(o.get("pct", 100)))
        OS.scene_setup(int(o.get("width", 1080)), int(o["samples"]), gpu=bool(o.get("gpu")))
        obs = [_add_mesh(bpy, it) for it in items]
        bpy.context.view_layer.update()
        az = VIEW_AZ.get(v, 214.0)
        black = o.get("room") == "black"   # no floor, no stand, a black world: the glove alone
        OS.studio(obs, az=az, with_camera=True, room=("charcoal" if black else o.get("room", "white")),
                  el=float(o.get("el", OS.EL)), fill=float(o.get("fill", OS.FILL)))
        if black:
            keep = set(obs)
            for ob in list(bpy.data.objects):
                if ob not in keep and ob.type not in ("CAMERA", "LIGHT"):
                    bpy.data.objects.remove(ob, do_unlink=True)
            w = bpy.context.scene.world
            if w is not None and w.use_nodes:
                for nd in w.node_tree.nodes:
                    if nd.type == "BACKGROUND":
                        nd.inputs[0].default_value = (0, 0, 0, 1)
                        nd.inputs[1].default_value = 0.0
        path = os.path.join(out, f"{prefix}_{v}.png")
        bpy.context.scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
        outs.append(os.path.basename(path))
        log("render", view=v, file=path)
    return outs
