"""near_body (sim_xpbd) skips body searches it can prove unnecessary: the drape must be bit-identical to one that searches
afresh every time, and a point midway between two limbs must not be thrown through one of them."""
import numpy as np
import pytest

wp = pytest.importorskip("warp")
trimesh = pytest.importorskip("trimesh")
from phlasma.garment import sim_xpbd as sx  # noqa: E402


def _cloth(**kw):
    n, h = 24, 0.008
    uv = np.array([(i * h, j * h) for j in range(n + 1) for i in range(n + 1)], float)
    T = np.array([t for j in range(n) for i in range(n) for a in [j * (n + 1) + i] for t in ((a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1))])
    m = len(uv)
    flat = np.c_[uv - n * h / 2, np.full(m, 0.056)]
    X = np.vstack([flat - [n * h / 2 + 0.004, 0, 0], flat + [n * h / 2 + 0.004, 0, 0]])
    pairs = np.array([(j * (n + 1) + n, m + j * (n + 1)) for j in range(n + 1)])
    ball = trimesh.creation.icosphere(subdivisions=3, radius=0.05)
    return sx.Cloth(X, np.vstack([uv, uv]), np.vstack([T, T + m]), np.repeat([0, 1], m), pairs, np.asarray(ball.vertices), np.asarray(ball.faces),
                    device="cpu", log=lambda *a, **k: None, **kw), np.asarray(ball.vertices)


def _run(monkeypatch, afresh, native=None):
    cl, V = _cloth()
    cl.native = native
    split, searched = sx.Cloth._split, []

    def spy(self, kernel, args):
        if afresh:
            self.near_r.fill_(-1.0)
            self.near_f.fill_(-1)
        before = self.near_p.numpy().copy()
        split(self, kernel, args)
        searched.append(int((self.near_p.numpy() != before).any(1).sum()))
    monkeypatch.setattr(sx.Cloth, "_split", spy)
    for i in range(60):
        cl.set_body(V + [0.0002 * i, 0.0, 0.0003 * i])  # the body moves under the cloth
        cl.step(1 / 480, 8, seam_scale=max(0.0, 1 - i / 30), self_r=0.004)
    monkeypatch.setattr(sx.Cloth, "_split", split)
    return cl.positions(), cl.hit.numpy(), sum(searched)


@pytest.mark.parametrize("native", [None, False])
def test_same_drape_as_searching_afresh(monkeypatch, native):
    a, hit, few = _run(monkeypatch, False, native)
    b, _, many = _run(monkeypatch, True, native)
    assert hit.sum() > 50  # the cloth really lies on the body
    assert few < 0.7 * many
    assert np.array_equal(a, b)


def test_closed_surface():
    ball = trimesh.creation.icosphere(subdivisions=1)
    F = np.asarray(ball.faces)
    assert sx._one_closed_surface(F)
    assert not sx._one_closed_surface(F[1:])
    assert not sx._one_closed_surface(np.vstack([F, F + len(ball.vertices)]))  # a prop beside or inside the body


def test_point_between_two_limbs_is_left_alone():
    # one closed U: two arms with a gap; points on the middle of the gap are equally near both facing walls
    U = trimesh.creation.extrude_polygon(__import__("shapely.geometry", fromlist=["Polygon"]).Polygon(
        [(0, 0), (.16, 0), (.16, .2), (.11, .2), (.11, .05), (.05, .05), (.05, .2), (0, .2)]), 0.1)
    for _ in range(3):
        U = U.subdivide()
    U.merge_vertices()
    rng = np.random.default_rng(0)
    P = np.c_[0.08 + rng.uniform(-4e-6, 4e-6, 3000), rng.uniform(0.1, 0.17, 3000), rng.uniform(0.03, 0.07, 3000)]
    tri = np.arange(3000).reshape(-1, 3)
    cl = sx.Cloth(P, rng.uniform(0, 1, (3000, 2)), tri, np.zeros(3000, int), np.zeros((0, 2), int), np.asarray(U.vertices), np.asarray(U.faces),
                  device="cpu", log=lambda *a, **k: None)
    assert cl.body_solid
    cl._split(sx.k_body_near, [cl.x, cl.xp, cl.w, cl.mesh.id, 0.004, 0.0, cl.hit, cl.noparts, cl.near_p, cl.near_r, cl.near_f, cl.near_uv,
                               cl.near_pad, cl.body_solid])
    assert np.array_equal(cl.positions(), P.astype(np.float32).astype(float))
    assert not cl.depth(P).any()  # the penetration check agrees: the gap between two limbs is not inside the body
    assert np.allclose(cl.depth(P - [0.065, 0, 0]), 0.015, atol=1e-4)  # 15 mm inside an arm still counts
