"""native_cpu (numba, threaded) gives the same bits as the Warp kernels it replaces."""
import numpy as np
import pytest

pytest.importorskip("numba")
pytest.importorskip("warp")

from phlasma.garment import native_cpu
from phlasma.garment.fabric_calib import strip_mesh
from phlasma.garment.sim_xpbd import Cloth

BALL_V = np.array([[0.2, 0.05, 0.03], [-0.2, 0.05, 0.03], [0.05, 0.3, 0.03], [0.05, -0.2, 0.03], [0.05, 0.05, 0.06],
                   [0.05, 0.05, -0.2]])
BALL_F = np.array([[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4], [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]])


def cloth(native, bending="quadratic", h=0.004, threads=None, seed=0):
    """Three layers: A sewn to B along an edge, patch C glued on A; noisy start, some pinned particles."""
    uv, tris, _, _ = strip_mesh(0.10, 0.10, h)
    n = len(uv)
    rng = np.random.default_rng(seed)
    X = np.vstack([np.c_[uv, np.full(n, z)] for z in (0.075, 0.078, 0.081)]) + rng.normal(0, 4e-4, (3 * n, 3))
    edge = np.nonzero(uv[:, 1] < 1e-9)[0]
    inner = np.nonzero(np.abs(uv - 0.05).max(axis=1) < 0.02)[0][::3]
    stiff = np.r_[np.ones(2 * n), np.full(n, 3.0)]
    cl = Cloth(X, np.tile(uv, (3, 1)), np.vstack([tris + q * n for q in range(3)]), np.repeat(np.arange(3), n),
               np.c_[edge, edge + n], BALL_V, BALL_F, device="cpu", log=lambda *a, **k: None,
               glue=np.c_[inner, inner + 2 * n], stiff=stiff, bending=bending,
               G=3e-4 if bending == "quadratic" else None, keep_cross=True)
    cl.pin(np.nonzero(uv[:, 0] < 1e-9)[0])
    cl.native = native_cpu.Native(cl, threads) if native else False
    return cl


def run(cl, steps=3, **kw):
    for q in range(steps):
        cl.step(1 / 480, 9, seam_scale=0.5 - 0.1 * q, **kw)
    return cl.x.numpy().copy(), cl.v.numpy().copy()


@pytest.mark.parametrize("bending", ["cross", "quadratic"])
@pytest.mark.parametrize("threads", [1, 2, 4])
def test_whole_step_same_bits(bending, threads, monkeypatch):
    monkeypatch.setattr(native_cpu, "BLOCK", 200)  # many blocks and phases on this small mesh
    monkeypatch.setattr(native_cpu, "SMALL", 50)  # and threads in all but the smallest
    a, b = cloth(False, bending), cloth(True, bending, threads=threads)
    if bending == "quadratic":
        assert set(np.unique(a.Ck.numpy())) == {0, 1, 2, 3}
        phase, small = b.native._where[0]
        assert len(phase) > 3 and not small[:2].any()
    for u, v in zip(run(a), run(b)):
        assert np.array_equal(u, v)


def test_self_collision_same_bits():
    a, b = cloth(False), cloth(True)
    x0 = a.x.numpy().copy()
    for cl in (a, b):
        cl.step(1e-9, 1, g=0.0, self_r=0.004, thick=0.0, mu=0.0)
    assert np.array_equal(a.x.numpy(), b.x.numpy())
    c = cloth(False)
    c.step(1e-9, 1, g=0.0, self_r=0.0, thick=0.0, mu=0.0)
    assert np.abs(a.x.numpy() - c.x.numpy()).max() > 1e-4  # the layers really did touch
    assert np.isfinite(x0).all()


def test_zero_length_and_grid_wrap():
    """Coincident particles are skipped as in Warp; negative coordinates and grid wrap find the same neighbours."""
    a, b = cloth(False), cloth(True)
    x = a.x.numpy().copy()
    i, j = a.Cc.numpy()[7]
    x[i] = x[j]
    x += np.float32([-0.3, 0.12, 0.2])
    a.x.assign(x)
    b.x.assign(x)
    for u, v in zip(run(a), run(b)):
        assert np.array_equal(u, v) and np.isfinite(u).all()


def test_pin_and_dt_change_are_seen():
    a, b = cloth(False), cloth(True)
    for cl in (a, b):
        cl.step(1 / 480, 4)
        cl.pin([300, 301, 302])
        cl.step(1 / 960, 4)
    assert np.array_equal(a.x.numpy(), b.x.numpy())


def test_schedule_keeps_gauss_seidel_order():
    """Constraints sharing a particle are in different phases, or in one task, in colour order."""
    rng = np.random.default_rng(3)
    P = np.full((4000, 4), -1, np.int32)
    for k in range(len(P)):
        m = 2 if k < 2500 else 4
        P[k, :m] = (rng.integers(0, 500) + rng.permutation(12)[:m]) % 500
    phase, owner = native_cpu._schedule(P, (np.arange(500) // 63).astype(np.int32))
    last = {}
    for k in range(len(P)):
        for q in P[k][P[k] >= 0]:
            if q in last:
                e = last[q]
                assert phase[e] < phase[k] or (phase[e] == phase[k] and owner[e] == owner[k])
            last[q] = k


def test_fallback_and_threads(monkeypatch):
    monkeypatch.setenv("PHLASMA_THREADS", "3")
    assert native_cpu.default_threads() == 3
    assert not native_cpu.available("cuda:0")
    ref = run(cloth(True))[0]
    monkeypatch.setattr(native_cpu, "nb", None)  # as when numba is not installed
    cl = cloth(False)
    cl.native = None
    assert np.array_equal(run(cl)[0], ref)
    assert cl.native is False
