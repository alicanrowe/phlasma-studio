"""A patch sewn flat on a sheet keeps its flat shape when each vertex is held at its exact pattern point (patch_glue.py)."""
import numpy as np
import pytest

pytest.importorskip("warp")
from phlasma.garment.patch_glue import PatchGlue  # noqa: E402
from phlasma.garment.sim_xpbd import Cloth  # noqa: E402


class Piece:
    def __init__(self, **spec):
        self.spec = spec


def sheet(name, x0, x1, h, offset, y, **spec):
    a = np.linspace(x0, x1, round((x1 - x0) / h) + 1)
    U, W = np.meshgrid(a, a, indexing="ij")
    n, i = len(a), np.arange(len(a) ** 2).reshape(len(a), -1)
    q = np.c_[i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel(), i[:-1, 1:].ravel()]
    uv = np.c_[U.ravel(), W.ravel()]
    M = dict(name=name, uv=uv, tris=np.vstack([q[:, [0, 1, 2]], q[:, [0, 2, 3]]]), offset=offset, piece=Piece(**spec))
    return M, np.c_[uv[:, 0], np.full(n * n, y), uv[:, 1]]


def setup(**kw):
    host, Xh = sheet("front", 0.0, 0.12, 0.012, 0, -1.0)
    patch, Xp = sheet("pocket", 0.031, 0.081, 0.010, len(Xh), -1.02, **{"layer": 1, "glue_to": ["front"], "glue_exact": True, **kw})
    X = np.vstack([Xh, Xp])
    ball = np.array([[9, 9, 9], [9.1, 9, 9], [9, 9.1, 9], [9, 9, 9.1]], float), np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    cl = Cloth(X, np.vstack([host["uv"], patch["uv"]]), np.vstack([host["tris"], patch["tris"] + len(Xh)]),
               np.repeat([0, 1], [len(Xh), len(Xp)]), np.zeros((0, 2), int), *ball, device="cpu", log=lambda *a, **k: None)
    return cl, [host, patch], X, len(Xh)


def test_patch_lands_over_its_own_pattern_points():
    cl, meshes, X, n = setup()
    g = PatchGlue(cl, meshes, X, gap=0.003, log=lambda *a, **k: None)
    assert g.n == len(X) - n
    for _ in range(600):
        g.project()
    P = cl.positions()
    off = P[n:, [0, 2]] - X[n:, [0, 2]]
    assert np.abs(off - off.mean(0)).max() < 1.5e-3    # no sideways pull to buckle it; the nearest host vertex is up to 5 mm off here
    t = g.t.numpy()
    under = (P[t] * g.b.numpy()[..., None]).sum(1)
    assert np.allclose(np.linalg.norm(P[g.v.numpy()] - under, axis=1), 0.003, atol=1e-4)
    assert (P[g.v.numpy(), 1] < under[:, 1]).all()     # on the outer side (-y here)


def test_the_pull_does_not_move_the_garment_as_a_whole():
    cl, meshes, X, n = setup()
    w = cl.w.numpy()
    g = PatchGlue(cl, meshes, X, log=lambda *a, **k: None)
    for _ in range(20):
        g.project()
    drift = ((cl.positions() - X) / w[:, None]).sum(0) / (1 / w).sum()
    assert np.abs(drift).max() < 1e-6


def test_a_patch_that_is_not_on_its_host_is_refused():
    cl, meshes, X, n = setup()
    meshes[1]["uv"] = meshes[1]["uv"] + 5.0
    with pytest.raises(ValueError, match="no part of it lies over"):
        PatchGlue(cl, meshes, X)
    cl, meshes, X, n = setup()
    meshes[1]["uv"] = meshes[1]["uv"] + [0.06, 0.0]
    with pytest.raises(ValueError, match="hangs over the edge"):
        PatchGlue(cl, meshes, X)
    cl, meshes, X, n = setup(glue_to=["sleeve"])
    with pytest.raises(ValueError, match="glue_to"):
        PatchGlue(cl, meshes, X)
