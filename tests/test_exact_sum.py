import numpy as np
import pytest

wp = pytest.importorskip("warp")
from phlasma.garment import exact_sum as E  # noqa: E402
from phlasma.garment import layer_order as L  # noqa: E402


class Sheet:
    def __init__(self, X):
        self.n, self.dev = len(X), "cpu"
        self.x = wp.array(X.astype(np.float32), dtype=wp.vec3, device="cpu")
        self.w = wp.array(np.linspace(1, 3, self.n).astype(np.float32), dtype=float, device="cpu")
        self.cnt = wp.zeros(self.n, dtype=float, device="cpu")


def test_pushes_give_the_same_bits_in_any_order():
    """3000 pairs on 60 vertices, pushed in five different orders"""
    r = np.random.default_rng(1)
    X, v = r.uniform(-.5, .5, (60, 3)), r.integers(0, 60, 3000)
    t = np.array([r.choice(60, 3, replace=False) for _ in v])
    b = r.dirichlet((1, 1, 1), len(v))
    out = []
    for _ in range(5):
        o, c = r.permutation(len(v)), Sheet(X)
        A = lambda a, d: wp.array(a[o], dtype=d, device="cpu")
        L.push(c, len(v), A(v.astype(np.int32), int), A(t.astype(np.int32), wp.vec3i), A(b.astype(np.float32), wp.vec3),
               A(np.ones(len(v), np.float32), float), .004)
        out.append(c.x.numpy())
    assert np.abs(out[0] - X).max() > 1e-3
    assert all((q == out[0]).all() for q in out)
    assert not E.totals(c).numpy().any()
