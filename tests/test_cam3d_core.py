"""cam3d_core: cutter shapes, height fields and the grid cutter-location surface against closed forms (simulation only)."""
import math

import numpy as np
import pytest

pytest.importorskip("numba")
from phlasma.cad import cam3d_core as K  # noqa: E402


def test_profiles():
    assert abs(K.Tool3(1, 6.0, kind="ball").profile(3.0) - 3.0) < 1e-9
    assert K.Tool3(1, 6.0, kind="flat").profile(2.9) == 0.0
    b = K.Tool3(1, 6.0, kind="bull", corner_r=1.0)
    assert b.profile(2.0) == 0.0 and abs(b.profile(3.0) - 1.0) < 1e-9 and abs(b.profile(2.5) - (1 - math.sqrt(0.75))) < 1e-9
    assert np.isinf(b.profile(3.1))


@pytest.mark.parametrize("tilt", [0.0, 20.0, 45.0])
@pytest.mark.parametrize("kind,rc,leave", [("ball", 0, 0), ("flat", 0, 0), ("bull", 1.0, 0), ("bull", 1.0, 0.3), ("flat", 0, 0.3)])
def test_cl_surface_on_a_plane(tilt, kind, rc, leave):
    """tip height on a plane z = x tan(a): tip = (R - rc) tan a + rc (1/cos a - 1) above the surface, grown tool with leave"""
    t = K.Tool3(1, 6.0, kind=kind, corner_r=rc)
    a = math.radians(tilt)
    q = np.array([[[-20, -20, 0], [20, -20, 0], [20, 20, 0]], [[-20, -20, 0], [20, 20, 0], [-20, 20, 0]]], float)
    q[:, :, 2] = q[:, :, 0] * math.tan(a)
    hf = K.height_field(q, (-20, -20, 20, 20), 0.1, -50)
    cl = K.cl_surface(hf, t, leave)
    R, c = 3.0 + leave, t.corner_r + leave
    want = hf.xc[200] * math.tan(a) + (R - c) * math.tan(a) + c * (1 / math.cos(a) - 1) + leave
    assert want - 0.1 * math.tan(a) - 1e-3 <= cl.z[200, 200] <= want + 1e-6      # within one pixel, never above the true surface


def test_dome_height_field():
    hf = K.height_field(K.demo_dome(), (-30, -30, 30, 30), 0.25, 0.0)
    X, Y = np.meshgrid(hf.xc, hf.yc)
    want = np.maximum(np.sqrt(np.maximum(900 - X ** 2 - Y ** 2, 0)) - 20, 0)
    assert np.abs(hf.z - want).max() < 0.15 and np.abs(hf.z - want)[np.hypot(X, Y) < 20].max() < 2e-3


@pytest.mark.parametrize("r, px", [(3.0, 0.25), (8.0, 0.25), (1.0, 0.1), (5.0, 0.3)])
def test_the_quick_way_over_a_flat_cutter_gives_the_same_numbers(r, px):
    from phlasma.cad import cam3d_core as K
    h = np.random.default_rng(3).normal(size=(70, 53)) * 5
    n = int(np.ceil(r / px))
    di, dj = np.meshgrid(np.arange(-n, n + 1), np.arange(-n, n + 1))
    m = np.hypot(di, dj) * px <= r + 1e-9
    di, dj = di[m].astype(np.int64), dj[m].astype(np.int64)
    a, b = np.empty_like(h), np.empty_like(h)
    for dz in (np.zeros(len(di)), np.full(len(di), 0.3)):
        K._dilate(h, di, dj, dz, a)
        K._dilate_any(h, di, dj, dz, b)
        assert (a == b).all()
