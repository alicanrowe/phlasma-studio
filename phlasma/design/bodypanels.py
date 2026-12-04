"""Cut a coat's panels out of a body mesh (shell = body offset by ease), ready for flatten.py / seamfit.py.

The body is a triangle mesh, metres, z up, faces +Y, wearer's right +X (garment/body_mesh.py). Every face is given a
panel label; a mesh edge whose two faces carry different labels is a seam, and its two sides are by construction the same
3D curve. That is what the flat pattern has to reproduce.
Panels (hip-length coat, hem at hem_z): front_R/L, back_R/L (cut at the centre plane x=0 and the side plane), and per arm
a front and a back sleeve half (cut by the plane through the arm axis). The neck hole is left open.
"""
import numpy as np
import trimesh


def load(path):
    d = np.load(path)
    J = {str(n): p.astype(float) / 100.0 for n, p in zip(d["joint_names"], d["joint_pos"])}   # joints to metres
    return d["V"].astype(float), d["F"].astype(int), J


def _dist_to_arm(P, S, E, W):
    best = np.full(len(P), 9.0); along = np.zeros(len(P)); L0 = 0.0; foot = np.zeros_like(P)
    for a, b in ((S, E), (E, W)):
        ab = b - a; l = np.linalg.norm(ab)
        t = np.clip(((P - a) @ ab) / (ab @ ab), 0, 1)
        d = np.linalg.norm(P - (a + t[:, None] * ab), axis=1)
        better = d < best
        best = np.where(better, d, best); along = np.where(better, L0 + t * l, along)
        foot = np.where(better[:, None], a + t[:, None] * ab, foot)
        L0 += l
    return best, along, foot


def coat_labels(V, F, J, hem_z=0.90, sleeve_len=0.50, ease=0.03, sleeve_ease=0.015, arm_radius=0.075, armhole_in=0.012, smooth=10, torso_cuts_x=(), yoke_z=None, sleeve_split="front_back"):
    """Shell vertices Vs and a label per face ('' = not in the coat)."""
    m = trimesh.Trimesh(V, F, process=False)
    cen = V[F].mean(1)
    lab = np.full(len(F), "", dtype=object)
    arm_any = np.zeros(len(F), bool)
    xa = abs(J["r-shoulder"][0]) - armhole_in      # armhole: the vertical plane through the shoulder joint, a little inside
    for nm in ("r", "l"):
        S, E, W = J[f"{nm}-shoulder"], J[f"{nm}-elbow"], J[f"{nm}-hand"]
        d, al, foot = _dist_to_arm(cen, S, E, W)
        inarm = (np.abs(cen[:, 0]) > xa) & (np.sign(cen[:, 0]) == np.sign(S[0])) & (d < arm_radius) & (al < sleeve_len)
        arm_any |= inarm
        ad = (E - S) / np.linalg.norm(E - S)
        n = np.cross(ad, [1.0, 0, 0]); n /= np.linalg.norm(n)
        if n[1] < 0:
            n = -n
        if sleeve_split == "in_out":                  # outer arm / inner (underarm) arm
            front = (cen[:, 0] - foot[:, 0]) * np.sign(S[0]) > 0
            a_, b_ = "outer", "inner"
        else:                                         # front / back of the arm
            front = (cen[:, 1] - foot[:, 1]) > 0
            a_, b_ = "front", "back"
        lab[inarm & front] = f"sleeve_{a_}_{nm.upper()}"
        lab[inarm & ~front] = f"sleeve_{b_}_{nm.upper()}"
    keep = (cen[:, 2] > hem_z) & (np.abs(cen[:, 0]) <= xa)
    neck = J["neck"]
    r_neck = np.hypot(cen[:, 0] / 0.085, (cen[:, 1] - 0.012) / 0.08)
    keep &= (cen[:, 2] < neck[2] - 0.045) | ((r_neck > 1.0) & (cen[:, 2] < neck[2]))
    side = np.where(cen[:, 1] >= J["r-shoulder"][1], "front", "back")
    bins = np.digitize(np.abs(cen[:, 0]), list(torso_cuts_x))          # extra vertical cuts (princess-style)
    rows = np.digitize(cen[:, 2], [yoke_z] if yoke_z else [])           # optional horizontal cut (yoke)
    for sd, nm in ((1.0, "R"), (-1.0, "L")):
        sel = keep & (np.sign(cen[:, 0]) == sd)
        for fb in ("front", "back"):
            for bi in range(len(torso_cuts_x) + 1):
                for ri in range(2 if yoke_z else 1):
                    tag = f"{fb}_{nm}" + (f"_c{bi}" if torso_cuts_x else "") + (("_yoke" if ri else "_low") if yoke_z else "")
                    lab[sel & (side == fb) & (bins == bi) & (rows == ri)] = tag
    lab = lab.astype(str)
    sl = np.zeros(len(V), bool); sl[np.unique(F[np.char.startswith(lab, "sleeve")])] = True
    if smooth:   # the skin mesh is irregular; smooth the shell (Taubin, no shrink) so the flat pieces are not noisy
        m = trimesh.Trimesh(V, F, process=False); trimesh.smoothing.filter_taubin(m, iterations=smooth)
        V = np.asarray(m.vertices)
    Vs = V + m.vertex_normals * np.where(sl, sleeve_ease, ease)[:, None]
    return Vs, lab


def largest_component(F, lab):
    """Keep only the largest edge-connected set of faces per label (islands become uncovered)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    out = lab.copy()
    for name in sorted(set(lab) - {""}):
        idx = np.nonzero(lab == name)[0]
        edge, rows, cols = {}, [], []
        for k, f in enumerate(F[idx]):
            for i in range(3):
                e = (min(f[i], f[(i + 1) % 3]), max(f[i], f[(i + 1) % 3]))
                if e in edge:
                    rows.append(edge[e]); cols.append(k)
                else:
                    edge[e] = k
        n = len(idx)
        nc, cl = connected_components(coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n)), directed=False)
        out[idx[cl != np.argmax(np.bincount(cl))]] = ""
    return out


def split(Vs, F, lab):
    """panels: list of dict(name, V, F (local ids), vid (global vertex ids)); seams: {(a, b): [global edge (u, v), ...]}."""
    panels = []
    for name in sorted(set(lab) - {""}):
        Fg = F[lab == name]
        vid = np.unique(Fg)
        loc = {int(g): i for i, g in enumerate(vid)}
        panels.append(dict(name=name, V=Vs[vid], F=np.array([[loc[int(x)] for x in t] for t in Fg]), vid=vid, loc=loc))
    emap = {}
    for k, f in enumerate(F):
        if lab[k] == "":
            continue
        for i in range(3):
            u, v = int(f[i]), int(f[(i + 1) % 3])
            emap.setdefault((min(u, v), max(u, v)), set()).add(lab[k])
    seams = {}
    for e, ls in emap.items():
        if len(ls) == 2:
            seams.setdefault(tuple(sorted(ls)), []).append(e)
    return panels, seams
