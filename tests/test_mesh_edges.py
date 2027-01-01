"""mesh_ring must keep every boundary edge, also where a fixed point sits right beside it."""
import numpy as np
from scipy.spatial import Delaunay

from phlasma.cad.mesh2d import mesh_ring


def edges(F):
    return {tuple(sorted((int(a), int(b)))) for t in F for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0]))}


def test_a_point_close_to_the_outline_does_not_lose_the_edge():
    B = np.array([[x, 0] for x in range(0, 100, 10)] + [[100, y] for y in range(0, 60, 10)] + [[x, 60] for x in range(100, 0, -10)]
                 + [[0, y] for y in range(60, 0, -10)], float)
    # a long boundary edge with two fixed points just inside and a third just outside its ends' circle
    B = np.delete(B, [4, 5], axis=0)                     # edge (30, 0) to (60, 0)
    B[3], B[4] = (30.0, 0.0), (60.0, 0.0)
    B = np.insert(B, 4, [[45.0, 14.0]], axis=0)          # a notch: the edges up to its tip pass close to the fixed points
    extra = np.array([[33.0, 4.5], [57.0, 4.5]])
    extra[:, 1] += 1.5
    n = len(B)
    want = {tuple(sorted((i, (i + 1) % n))) for i in range(n)}
    assert want - edges(Delaunay(np.vstack([B, extra])).simplices), "the case is too easy: plain Delaunay keeps every edge"
    V, F = mesh_ring(B, 10.0, extra)
    assert want <= edges(F)
    a = V[F]
    d = (a[:, 1, 0] - a[:, 0, 0]) * (a[:, 2, 1] - a[:, 0, 1]) - (a[:, 1, 1] - a[:, 0, 1]) * (a[:, 2, 0] - a[:, 0, 0])
    assert (d > 0).all()
    assert np.isclose(d.sum() / 2, 6000 - 30 * 14 / 2)
