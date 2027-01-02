"""The clamped stack of a mold (mold_fea_stack.py) against beams and by planted faults. Small invented shapes; simulation only, nothing built."""
import numpy as np
import pytest

trimesh = pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")

from phlasma.cad import mold_fea_stack as S             # noqa: E402
from tests.test_mold_gates import _mold_on_bench, box   # noqa: E402

E = 2000.0


@pytest.mark.parametrize("deg", [0, 10, 25, 45])
@pytest.mark.parametrize("h", [6.35, 4.5])
def test_a_skin_that_runs_across_the_grid_bends_like_a_beam(deg, h):
    """6.35 x 40 mm strip, 120 mm cantilever, 20 N at the end"""
    from scipy.sparse.linalg import spsolve
    t, R = 6.35, trimesh.transformations.rotation_matrix(np.radians(deg), [0, 1, 0])
    m = trimesh.creation.box([150, 40, t]).subdivide_to_size(20)
    m.apply_transform(R)
    b = S.Body("x", m, h, E, 0.38)
    nn = len(b.X)
    K = S._assemble({"x": b}, nn).tocsr()
    fr = np.repeat(~((b.X @ R[:3, :3])[:, 0] < -60), 3)
    tip = np.array([[60.0, y, z] for y in np.linspace(-19, 19, 40) for z in np.linspace(-t / 2 + .1, t / 2 - .1, 8)]) @ R[:3, :3].T
    i, w = b.weights(tip, np.zeros_like(tip))
    f = np.zeros((nn, 3))
    for k in range(8):
        np.add.at(f, i[:, k], (R[:3, 2] * 20 / len(tip))[None] * w[:, k:k + 1])
    u = np.zeros(3 * nn)
    u[fr] = spsolve(K[fr][:, fr].tocsc(), f.ravel()[fr])
    U, I = u.reshape(-1, 3), 40 * t ** 3 / 12
    d = (w[:, :, None] * U[i]).sum(1).mean(0) @ R[:3, 2] / (20 * 120 ** 3 / 3 / E / I)
    x = ((b.lo + (b.el + .5) * h) @ R[:3, :3])[:, 0]
    s = b.stress(U)[np.abs(x + 20) < h].max() / (20 * 80 * t / 2 / I)
    assert 0.75 < d < 1.4 and 0.55 < s < 1.1, (d, s)


def _lp(**k):
    F = 5000.0
    return {"source": "^CAP", "sink": "^HD7", "bodies": {"^(CAP|K1|BASE)": {"E_MPa": E, "res": 6.35}, "^HD4": {"E_MPa": 6000, "res": 9.5}, "^HD7": {"E_MPa": 9000, "res": 9.5}},
            "push": [{"part": "^CAP", "box": [[-50, -50, 109], [50, 50, 115]], "force": [0, 0, -F]}, {"part": "^HD7", "box": [[-150, -19, -161], [150, 19, -159]], "force": [0, 0, F]}],
            "cases": {"tight": {"push": 1.0}}, **k}


def test_posts_on_air_break_the_plate_and_blocks_cure_it():
    out = {}
    for plug in (False, True):
        r = S.solve(_mold_on_bench(plug=plug), _lp(), 2300.0, 0.0)
        v = r["cases"]["tight"]
        out[plug] = v["BASE_base"]["stress_MPa"]
        assert abs(v["_vertical_n"]["K1/BASE"] if "K1/BASE" in v["_vertical_n"] else -v["_vertical_n"]["BASE/K1"]) == pytest.approx(5000, rel=0.03)      # the whole preload runs through the posts
        assert bool(S.judge(r, _lp())) == (not plug), out
    assert out[False] > 2.5 * out[True]
