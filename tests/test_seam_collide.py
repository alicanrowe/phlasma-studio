"""Sewn particle pairs collide with the body as one point, so a seam lying on the body stays closed."""
import numpy as np
import trimesh

from phlasma.garment.sim_xpbd import Cloth


def _strip(x0, n=6, h=0.01, y=0.0):
    """a small flat strip of cloth: returns X, uv, tris"""
    xs = x0 + np.arange(n) * h
    X = np.array([[x, y, z] for z in (0.0, h) for x in xs], float)
    uv = X[:, [0, 2]].copy()
    tris = []
    for i in range(n - 1):
        a, b, c, d = i, i + 1, n + i, n + i + 1
        tris += [[a, b, c], [b, d, c]]
    return X, uv, np.array(tris, int)


def test_pair_on_body_surface_closes():
    body = trimesh.creation.icosphere(3, 0.1)
    # two strips touching along the sphere's top: right edge of A sewn to left edge of B
    XA, uvA, tA = _strip(-0.06, y=0.0)
    XB, uvB, tB = _strip(0.01, y=0.0)
    for X in (XA, XB):
        X[:, 2] += 0.093            # skim the sphere (radius 0.1) inside the 4 mm collision shell
    n = len(XA)
    X = np.vstack([XA, XB]); uv = np.vstack([uvA, uvB]); tris = np.vstack([tA, tB + n])
    pid = np.r_[np.zeros(n, int), np.ones(n, int)]
    pairs = np.array([[5, n + 0], [11, n + 6]])
    gaps = {}
    for pc in (False, True):
        cl = Cloth(X.copy(), uv, tris, pid, pairs, np.asarray(body.vertices), np.asarray(body.faces),
                   density=0.95, device="cpu", log=lambda *a, **k: None)
        for _ in range(150):
            cl.step(1 / 480, 8, seam_scale=0.0, g=0.0, damp=0.95, self_r=0.0, pair_collide=pc)
        gaps[pc] = cl.metrics()["seam_gap_max_mm"]
    assert gaps[True] <= gaps[False] + 1e-6
    assert gaps[True] < 3.0
