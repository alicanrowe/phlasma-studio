"""SeamBending: a stiff flange standing on a pinned base through a seam of plain ties hangs; with seam bending it stands
and follows the rest-angle offset (fabric_calib.SeamBending)."""
import numpy as np
import pytest

pytest.importorskip("warp")
from phlasma.garment import fabric_calib as fc  # noqa: E402
from phlasma.garment.sim_xpbd import Cloth  # noqa: E402


def _grid(nx, ny, d):
    uv = np.array([(i * d, j * d) for j in range(ny + 1) for i in range(nx + 1)], float)
    ix = lambda i, j: j * (nx + 1) + i  # noqa: E731
    T = []
    for j in range(ny):
        for i in range(nx):
            T += [(ix(i, j), ix(i + 1, j), ix(i + 1, j + 1)), (ix(i, j), ix(i + 1, j + 1), ix(i, j + 1))]
    return uv, np.array(T), ix


def _lean_deg(G_seam, dtheta=0.0):
    nx, ny, h = 12, 6, 0.005
    uvb, tb, ix = _grid(nx, ny, h)
    nb = len(uvb)
    X = np.vstack([np.c_[uvb[:, 0], uvb[:, 1], np.zeros(nb)], np.c_[uvb[:, 0], np.full(nb, ny * h), uvb[:, 1]]])
    uv, tris = np.vstack([uvb, uvb]), np.vstack([tb, tb + nb])
    pid = np.r_[np.zeros(nb, int), np.ones(nb, int)]
    pairs = np.array([(ix(i, ny), nb + ix(i, 0)) for i in range(nx + 1)])
    cl = Cloth(X, uv, tris, pid, pairs, np.array([[0, 0, -50.], [1, 0, -50.], [0, 1, -50.]]), np.array([[0, 1, 2]]),
               density=0.9, device="cpu", log=lambda *a, **k: None, bending="quadratic",
               G=2e-3 * fc.CLOTH_Q_SCALE, keep_cross=True)
    cl.pin([ix(i, 0) for i in range(nx + 1)] + [ix(i, 1) for i in range(nx + 1)])
    if G_seam:
        H6 = fc.seam_hinges(tris, pid, pairs, np.array([False, True]))
        assert len(H6) == nx
        cl.sbend = fc.SeamBending(cl, H6, uv, X, G_seam * fc.CLOTH_Q_SCALE, dtheta)
    for _ in range(960):
        cl.step(1 / 960, iters=20, seam_scale=0.0, g=-9.81, damp=0.98, stretch_alpha=1e-9, compress_alpha=1e-9,
                self_r=0.0, thick=0.0, mu=0.0, pair_collide=False)
    P = cl.positions()
    d = P[nb + ix(nx // 2, ny)] - P[nb + ix(nx // 2, 0)]
    return float(np.degrees(np.arctan2(d[1], d[2])))  # from vertical, + toward the base's free side


def test_seam_bending_holds_and_turns_a_flange():
    assert abs(_lean_deg(0.0)) > 120          # plain ties: a free hinge, the flange hangs
    assert abs(_lean_deg(1e-3)) < 3           # held at the rest angle
    assert abs(_lean_deg(1e-3, 20.0) - _lean_deg(1e-3, -20.0)) > 30  # rest-angle offset moves it (about 2 x 20 deg)
