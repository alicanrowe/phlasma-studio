"""Simulated garment -> render items the clean way: the hide from skin.Skin (exact outlines, real thickness), and hardware and
stitching from trims, all placed through the same surf(). drape.py calls dress() when a job uses nothing it cannot draw (`can_dress`).

Nothing here smooths the drape: a fold, an open seam or two layers that passed through each other stay in the picture."""
import numpy as np
import shapely
from scipy.spatial import cKDTree

from . import trims
from .skin import Skin

EDGE, SEAM = 0.0045, 0.003  # stitch distance from a free edge and from a seam, m
TURNED = ("lapel", "collar_fall")  # edges folded back and sewn, so they show two hides


def can_dress(job):
    """belts, held tools, inserts and shaped buttons still use drape.py's own path"""
    return not any(job.get(k) for k in ("belts", "held", "inserts", "buttons"))


def _base(M):
    return M["piece"].spec.get("base", M["name"])


def _sewn_lines(seams, n):
    """{piece: {line: [(kind, other piece)]}} from the job's seam table"""
    S = {i: {} for i in range(n)}
    for s in seams:
        for p, l, o in ((s["a"], s["la"], s["b"]), (s["b"], s["lb"], s["a"])):
            S[p].setdefault(l, []).append((s.get("kind"), o))
    return S


def _stitching(sk, meshes, seams, color):
    """one row inside every free edge, one row each side of every panel seam; none on a collar stand or on a roll/fold line"""
    S, out = _sewn_lines(seams, len(meshes)), []
    soft = [_base(M).startswith(("lapel", "collar")) for M in meshes]
    for i, M in enumerate(meshes):
        if _base(M) in ("collar", "stand"):
            continue
        for l in range(len(M["piece"].lines)):
            sewn = S[i].get(l)
            if sewn and (soft[i] or any(soft[o] for _, o in sewn)):
                continue
            path = sk.edge_uv(i, l, SEAM if sewn else EDGE)
            if len(path) > 1:
                out += trims.stitch_items(sk.surf, i, path, rows=(0.0,), color=color, name=f"topstitch_{M['name']}_{l}")
    return out


def _path(M, pts):
    return np.asarray(pts, float) / 1000.0 * ([-1.0, 1.0] if M["piece"].spec.get("side") == "R" else [1.0, 1.0])


def _on(meshes, d):
    for i, M in enumerate(meshes):
        if M["piece"].spec.get("base") == d["piece"] and not (d.get("side") and M["piece"].spec.get("side") != d["side"]):
            yield i, M


def _inside(M, uv, step=0.002, margin=0.0):
    """the longest run of a pattern path that lies on the piece (a detail drawn past the cut edge has no hide under it)"""
    poly = shapely.Polygon(np.vstack([l[:-1] for l in M["piece"].lines])).buffer(-margin)
    return _longest(uv, lambda q: shapely.contains_xy(poly, q[:, 0], q[:, 1]), step)


def _longest(uv, ok, step=0.002):
    """-> (longest stretch of the path where ok(points) holds, starts at its start, ends at its end); the path itself if all holds"""
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(uv, axis=0), axis=1))]
    t = np.linspace(0, s[-1], max(2, int(s[-1] / step) + 1))
    at = lambda v: np.c_[np.interp(v, s, uv[:, 0]), np.interp(v, s, uv[:, 1])]
    k = np.asarray(ok(at(t)), bool)
    if k.all():
        return uv, True, True
    e = np.flatnonzero(np.diff(np.r_[0, k.astype(int), 0]))
    if not len(e):
        return uv[:0], False, False
    a, b = max(zip(e[::2], e[1::2] - 1), key=lambda r: r[1] - r[0])
    if b - a < 2:
        return uv[:0], False, False
    keep = s[(s > t[a]) & (s < t[b])]
    return at(np.r_[t[a], keep, t[b]]), a == 0, b == len(t) - 1


class _Cover:
    """Which points of a piece are under a stitched-on piece (a zip run below the lapel): leather there hides the part, and the
    sim knows nothing of the part's height, so drawn in full it would stick out through the piece above."""

    def __init__(self, sk, meshes):
        lay = lambda M: int(M["piece"].spec.get("layer", 0) or 0)
        self.lay = [lay(M) for M in meshes]
        self.sk, self.tree = sk, {}
        for l in sorted({x for x in self.lay if x > 0}):
            self.tree[l] = cKDTree(np.vstack([sk.surf(i, sk.parts[i].uv)[0] for i in range(len(meshes)) if self.lay[i] == l]))

    def top(self, i, uv):
        """a snap goes through every layer: (piece, uv) of the outermost stitched-on piece over this point, or the point itself"""
        P, N = self.sk.surf(i, uv[None])
        best = (i, uv, 0.0)
        for j, l in enumerate(self.lay):
            if l > self.lay[i]:
                Q, _ = self.sk.surf(j, self.sk.parts[j].uv)
                h = (Q - P) @ N[0]
                side = np.linalg.norm(Q - P - h[:, None] * N, axis=1)
                side[(h < 0) | (h > 0.02)] = 1.0
                k = int(side.argmin())
                if side[k] < 0.0035 and h[k] > best[2]:
                    best = (j, self.sk.parts[j].uv[k], h[k])
        return best[:2]

    def open(self, i):
        def ok(uv):
            P, N = self.sk.surf(i, uv)
            hid = np.zeros(len(P), bool)
            for l, t in self.tree.items():
                if l > self.lay[i]:
                    for h in np.arange(0.0, 0.020, 0.003):  # look up along the normal
                        hid |= t.query(P + N * h)[0] < 0.0035
            return ~hid
        return ok


def dress(job, G, X, tris, pid, thick, body_V, color, mat, stitch=None, tones=None, tmat=None, rgb=tuple, h=0.003, log=None):
    """-> (items, Skin). stitch: thread colour or None. rgb: '#hex' or tuple -> linear."""
    ms = G["meshes"]
    for M in ms:  # a job can set its own with spec "turned"
        M["piece"].spec.setdefault("turned", _base(M).startswith(TURNED))
    sk = Skin(ms, X, tris, pid, G["pairs"], G["seam_report"], thick, body_V, h_render=h, log=log)
    items = sk.items(color, mat, tones, tmat)
    extra = []
    if stitch is not None:
        extra += _stitching(sk, ms, job.get("seams") or [], stitch)
    zips = [(z["piece"], z.get("side"), np.asarray(z["pts"], float)) for z in job.get("hardware") or [] if z["kind"] == "zip"]
    strips = {(M["piece"].spec.get("side")) for M in ms if M["name"].startswith("pocket_welt")}
    for k, ln in enumerate(job.get("lines") or []):
        pts, rows = np.asarray(ln["pts"], float), tuple(ln.get("rows", (0.005,)))
        on_zip = any(p == ln["piece"] and q.shape == pts.shape and np.allclose(q, pts, atol=1.0) for p, _, q in zips)
        for i, M in _on(ms, ln):
            uv, _, _ = _inside(M, _path(M, pts))
            if len(uv) < 2:
                continue
            if len(pts) == 2 and len(rows) == 2 and not on_zip:  # a slit with a row each side: a pocket mouth
                if M["piece"].spec.get("side") not in strips:    # unless the job already has real welt pieces over it
                    extra += trims.welt_items(sk.surf, i, uv, color=tuple(color), stitch=stitch, zip_pull=ln.get("pull"), name=f"welt{k}_{M['name']}")
            elif stitch is not None and not on_zip:
                extra += trims.stitch_items(sk.surf, i, uv, rows=rows, color=stitch, name=f"lstitch{k}_{M['name']}")
    cover = _Cover(sk, ms)
    for k, hw in enumerate(job.get("hardware") or []):
        metal = rgb(hw.get("metal", "#b9b6ae"))
        for i, M in _on(ms, hw):
            uv = _path(M, hw["pts"])
            nm = f"{hw['kind']}{k}_{M['name']}"
            if hw["kind"] == "snap":
                for q in uv:
                    j, v = cover.top(i, q)
                    extra += trims.snap_items(sk.surf, j, v[None], r=hw.get("r", 0.0062), color=metal, name=nm)
            elif hw["kind"] == "zip":
                uv, a0, a1 = _longest(uv, cover.open(i))
                if len(uv) < 2:
                    continue
                pull = hw.get("pull", "start")
                if not {"start": a0, "end": a1}.get(pull, True):
                    pull = "none"  # the slider's end is under leather
                bottom = hw.get("bottom") if a0 and a1 else "none"
                L = float(np.linalg.norm(np.diff(uv, axis=0), axis=1).sum())
                size = int(hw.get("size", 8 if L > 0.3 else 5))
                extra += trims.zip_items(sk.surf, i, uv, metal, pull=pull, size=size, rows=hw.get("rows", "both"),
                                         bottom=bottom, name=nm)
                if stitch is not None:
                    w = 0.95 * trims.ZIP[size][0] + 0.002
                    extra += trims.stitch_items(sk.surf, i, uv, rows=(w, -w), color=stitch, name=nm + "_stitch")
    for it in extra:
        it["frame"] = False
    return items + extra, sk
