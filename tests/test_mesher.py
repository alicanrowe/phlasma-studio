import numpy as np
from shapely.geometry import LinearRing, Polygon
from phlasma.garment import mesher


def _ring(pts, h):
    L = LinearRing(pts)
    n = int(L.length / h)
    return np.array([L.interpolate(i * L.length / n).coords[0] for i in range(n)])


def _area(V, F):
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    return (np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])) / 2)


def test_square_with_hole_keeps_boundary_and_area():
    outer = _ring([(0, 0), (40, 0), (40, 20), (0, 20)], 1.0)
    hole = _ring([(10, 5), (15, 5), (15, 12), (10, 12)], 1.0)
    V, F, nb = mesher.triangulate([outer, hole], 0.7)
    assert nb == len(outer) + len(hole)
    assert np.allclose(V[:nb], np.vstack([outer, hole]))      # boundary vertices first, in order
    assert abs(_area(V, F).sum() - Polygon(outer, [hole]).area) < 1.0
    assert (_area(V, F) > 0).all()


def test_l_shape_no_boundary_steiner():
    ring = _ring([(0, 0), (30, 0), (30, 10), (10, 10), (10, 30), (0, 30)], 1.5)
    V, F, nb = mesher.triangulate([ring], 1.0)
    assert nb == len(ring)
    assert abs(_area(V, F).sum() - Polygon(ring).area) < 1.0
