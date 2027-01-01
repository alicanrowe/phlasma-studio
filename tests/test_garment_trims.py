"""Garment hardware (phlasma/garment/trims.py) on a bent cylinder and, when a drape is at hand, on the drape's own triangles.
`python tests/test_garment_trims.py OUT [hide | all slider box welt snap | drape drape_close]` renders close-ups on black."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from phlasma.garment import trims as T  # noqa: E402

BASE = os.environ.get("PHLASMA_DRAPE", "/tmp/base/garment_state.npz")


def cylinder(R=0.16, bend=0.9):
    """A vertical chest-sized cylinder facing +Y whose axis also leans along z: u right-to-left, v up. Isometric in u."""
    def surf(piece, uv):
        uv = np.asarray(uv, float)
        a, z = uv[:, 0] / R, uv[:, 1]
        N = np.c_[-np.sin(a), np.cos(a), 0 * a]
        slope = bend * z
        P = np.c_[-R * np.sin(a), R * np.cos(a) - bend * z ** 2 / 2, z]
        N[:, 2] = slope * np.cos(a)
        return P, N / np.linalg.norm(N, axis=1, keepdims=True)
    return surf


def barycentric(state):
    """The simplest honest surf over the simulated triangles: inside a pattern triangle, blend its three corners."""
    from scipy.spatial import cKDTree
    X, uv, tris, piece = (state[k] for k in ("X", "uv", "tris", "piece"))
    fp = piece[tris[:, 0]]
    fn = np.cross(X[tris[:, 1]] - X[tris[:, 0]], X[tris[:, 2]] - X[tris[:, 0]])
    vn = np.zeros_like(X)
    for k in range(3):
        np.add.at(vn, tris[:, k], fn)
    vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)
    cache = {}

    def surf(p, q):
        q = np.asarray(q, float)
        if p not in cache:
            t = tris[fp == p]
            own = np.flatnonzero(piece == p)
            o = X[own] - [0, X[own, 1].mean() * 0.3, 0]
            # sign: the front faces +Y; a piece is flipped as a whole, never triangle by triangle
            sg = np.sign((vn[own][:, :2] * (X[own] - X.mean(0))[:, :2]).sum())
            A = uv[t[:, 0]]
            cache[p] = (t, A, np.linalg.inv(np.stack([uv[t[:, 1]] - A, uv[t[:, 2]] - A], -1)), cKDTree(uv[t].mean(1)), sg or 1.0)
        t, A, inv, tree, sg = cache[p]
        _, c = tree.query(q, k=min(16, len(t)))
        bc = np.einsum("qkij,qkj->qki", inv[c], q[:, None] - A[c])
        b = np.concatenate([1 - bc.sum(-1, keepdims=True), bc], -1)
        j = b.min(-1).argmax(1)
        i = np.arange(len(q))
        b, f = b[i, j], t[c[i, j]]
        N = (vn[f] * b[..., None]).sum(1) * sg
        return (X[f] * b[..., None]).sum(1), N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
    return surf


def pick(items, end):
    return next(i for i in items if i["name"].endswith(end))


def gaps(P):
    return np.linalg.norm(np.diff(P, axis=0), axis=1)


PATHS = {"vertical": [[0.0, 0.1], [0.0, -0.1]], "across": [[-0.06, 0.0], [0.05, 0.03]], "diagonal": [[0.03, 0.08], [-0.05, -0.08]]}


@pytest.mark.parametrize("path", PATHS.values(), ids=PATHS)
@pytest.mark.parametrize("size", [5, 8, 10])
def test_teeth_pitch_even_and_rows_staggered(path, size):
    w, p = T.ZIP[size]
    for row in pick(T.zip_items(cylinder(), 0, path, size=size), "_teeth")["rows"]:
        assert abs(gaps(row) - p).max() < 0.01 * p
    a, b = pick(T.zip_items(cylinder(), 0, path, size=size), "_teeth")["rows"]
    n = min(len(a), len(b)) - 1
    assert np.allclose(np.linalg.norm(b[:n] - a[:n], axis=1), p / 2, rtol=0.02)


def test_straight_pattern_line_stays_in_its_plane():
    row = pick(T.zip_items(cylinder(), 0, PATHS["vertical"]), "_teeth")["rows"][0]
    assert abs(row[:, 0]).max() < 1e-9  # the line u = 0 maps into the plane x = 0


def test_parts_are_finite_closed_and_sit_on_the_hide():
    surf = cylinder()
    items = (T.zip_items(surf, 0, PATHS["vertical"]) + T.snap_items(surf, 0, [[0.03, 0.02], [-0.03, 0.02]])
             + T.welt_items(surf, 0, PATHS["diagonal"], zip_pull="start") + T.stitch_items(surf, 0, PATHS["across"], rows=(-.003, .003)))
    for it in items:
        V, F = it["V"], it["F"]
        assert np.isfinite(V).all() and F.min() >= 0 and F.max() < len(V), it["name"]
        E = np.sort(np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1)
        if not it["name"].endswith(("snap", "slider")):  # a snap cap is open underneath; links share their seam ring
            assert (np.unique(E, axis=0, return_counts=True)[1] == 2).all(), it["name"]
        v = V[:, 2]
        u = -np.arctan2(V[:, 0], V[:, 1] + 0.45 * v ** 2) * 0.16
        P, N = surf(0, np.c_[u, v])
        h = ((V - P) * N).sum(1)
        assert -0.0015 < h.min() and h.max() < 0.011, (it["name"], h.min(), h.max())


def test_pull_end_and_exposed():
    surf = cylinder()
    a, b = (pick(T.zip_items(surf, 0, PATHS["vertical"], pull=e, bottom="none", lanyard=0), "_slider")["V"][:, 2].mean() for e in ("start", "end"))
    assert a > 0.05 and b < -0.05
    names = [i["name"] for i in T.zip_items(surf, 0, PATHS["vertical"], exposed=False)]
    assert names == ["zip_lanyard", "zip_slider"]
    assert not any("slider" in i["name"] for i in T.zip_items(surf, 0, PATHS["vertical"], pull="none", bottom="none"))


def test_strap_rides_over_the_teeth():
    flat = lambda i, q: (np.c_[q[:, 0], 0 * q[:, 0], q[:, 1]], np.tile([0., 1., 0.], (len(q), 1)))
    for size in (5, 8):
        items = T.zip_items(flat, 0, PATHS["vertical"], size=size)
        V, top = pick(items, "_lanyard")["V"], pick(items, "_teeth")["V"][:, 1].max()
        assert V[abs(V[:, 0]) < T.ZIP[size][0] / 2, 1].min() > top - 2e-4


def test_stitch_rows_are_parallel_and_turn_corners():
    flat = lambda i, q: (np.c_[q[:, 0], 0 * q[:, 0], q[:, 1]], np.tile([0., 1., 0.], (len(q), 1)))
    a = np.linspace(0, np.pi, 90)
    path = np.vstack([[[0.05, -0.08]], np.c_[0.05 * np.cos(a), 0.05 * np.sin(a)], [[-0.05, -0.08]]])
    it = T.stitch_items(flat, 0, path, rows=(0.003, 0.009))[0]
    M = it["mid"][:, [0, 2]]
    A, B = path[:-1], path[1:]
    k = np.clip(((M[:, None] - A) * (B - A)).sum(-1) / ((B - A) ** 2).sum(-1), 0, 1)
    d = np.linalg.norm(M[:, None] - (A + k[..., None] * (B - A)), axis=-1).min(1)
    assert abs(d - np.array([0.003, 0.009])[it["row"]]).max() < 5e-5
    sq = np.array([[0, 0], [.05, 0], [.05, .04], [0, .04], [0, 0]])
    V = T.stitch_items(flat, 0, sq, rows=(0.004,))[0]["V"]  # inside row of a closed square
    assert np.allclose(V[:, [0, 2]].min(0), .004, atol=5e-4) and np.allclose(V[:, [0, 2]].max(0), [.046, .036], atol=5e-4)


@pytest.mark.skipif(not os.path.exists(BASE), reason="no drape")
def test_on_the_drape():
    surf, p, path = drape_zip()
    row = pick(T.zip_items(surf, p, path), "_teeth")["rows"][0]
    g = gaps(row)
    assert abs(g.mean() - 0.0035) < 1e-4 and g.std() < 1.5e-4


def drape_zip(x=0.600):
    """The front zip of the coat: on the base piece that holds the whole line (pattern metres, x mirrored on side R)."""
    S = np.load(BASE, allow_pickle=True)
    surf = barycentric(S)
    for sx in (-1, 1):
        path = np.array([[sx * x, -0.380], [sx * x, -0.7887]])
        for p in np.unique(S["piece"]):
            U = S["uv"][S["piece"] == p]
            if all(np.linalg.norm(U - q, axis=1).min() < 0.02 for q in path):
                return surf, int(p), path
    raise AssertionError("front zip not on any piece")


def straightness(P):
    """RMS sideways wander of a tooth row: distance from its best plane (the hide's own curvature lies in that plane)."""
    Q = P - P.mean(0)
    return np.linalg.svd(Q, full_matrices=False)[1][2] / np.sqrt(len(P))


def hide(surf, lo, hi, n=90, piece=0):
    u, v = np.meshgrid(np.linspace(lo[0], hi[0], n), np.linspace(lo[1], hi[1], n), indexing="ij")
    P, N = surf(piece, np.c_[u.ravel(), v.ravel()])
    return {"name": "hide", "V": P, "F": T._grid(n, n), "mat": "leather", "color": T.HIDE}


def main(out, what):
    from phlasma.core.render import render_views
    surf = cylinder()
    kw = dict(samples=48, log=lambda *a, **k: None, views=("front",), ground="#000000", floor=False, size=(700, 700))
    if what[0] not in ("drape", "drape_close"):
        items = [hide(surf, (-.08, -.09), (.08, .09))]
        items += T.zip_items(surf, 0, [[-0.03, 0.05], [-0.03, -0.055]], name="front")
        items += T.stitch_items(surf, 0, [[-0.03, 0.06], [-0.03, -0.07]], rows=(-.012, .012))
        items += T.welt_items(surf, 0, [[0.028, 0.055], [0.05, -0.05]], zip_pull="start")
        items += T.snap_items(surf, 0, [[0.005, 0.045], [0.005, -0.03]])
        for nm, c, h in (("all", (0, 0), .14), ("slider", (-.03, .035), .05), ("box", (-.03, -.04), .045), ("welt", (.035, .03), .07), ("snap", (.005, .045), .045)):
            if what[0] == "hide" or nm in what:
                render_views(items, out, target=surf(0, np.array([c]))[0][0], height=h, prefix=f"trims_{nm}", **kw)
    if {"drape", "drape_close"} & set(what):
        surf, p, path = drape_zip()
        zi = T.zip_items(surf, p, path)
        for r in pick(zi, "_teeth")["rows"]:
            print(f"drape: pitch {gaps(r).mean()*1e3:.3f} mm, sd {gaps(r).std()*1e3:.3f}; sideways rms {straightness(r)*1e3:.2f} mm")
        S = np.load(BASE, allow_pickle=True)
        f = S["tris"][S["piece"][S["tris"][:, 0]] == p]
        items = [{"name": "hide", "V": S["X"], "F": f, "mat": "leather", "color": T.HIDE, "frame": True}] + zi
        items += T.stitch_items(surf, p, path, rows=(-.012, .012))
        for nm, v, h in (("drape", -.58, .46), ("drape_close", -.40, .09)):
            if nm not in what:
                continue
            c, _ = surf(p, np.array([[path[0, 0], v]]))
            render_views(items, out, target=c[0], height=h, prefix=f"trims_{nm}", **kw)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:] or ["hide"])
