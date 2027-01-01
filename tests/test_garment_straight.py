"""A zip or welt that bends into an S must fail; one that follows the body in a smooth arc must pass."""
import numpy as np
import pytest

from phlasma.garment import straight


def _panel(shape):
    nx, ny, h = 30, 40, 0.006
    uv = np.array([(i * h, j * h) for j in range(ny + 1) for i in range(nx + 1)], float)
    T = np.array([t for j in range(ny) for i in range(nx) for a in [j * (nx + 1) + i] for t in ((a, a + 1, a + nx + 2), (a, a + nx + 2, a + nx + 1))])
    y = uv[:, 1]
    if shape == "flat":
        z, yy = 0 * y, y
    elif shape == "arc":  # wrapped on a 300 mm cylinder
        z, yy = 0.3 * (1 - np.cos(y / 0.3)), 0.3 * np.sin(y / 0.3)
    else:  # one S-shaped buckle along the zip
        z, yy = 0.012 * np.sin(2 * np.pi * y / 0.2), y
    return uv, T, np.c_[uv[:, 0], yy, z]


@pytest.mark.parametrize("side", ["L", "R"])
@pytest.mark.parametrize("shape,ok", [("flat", True), ("arc", True), ("s", False)])
def test_zip(shape, ok, side):
    uv, T, X = _panel(shape)
    if side == "R":
        uv = uv * [-1, 1]
    r = straight.check([{"name": "front_" + side, "base": "front", "side": side}],
                       [{"kind": "zip", "piece": "front", "side": side, "name": "hand_zip", "pts": [[90, 20], [90, 220]]}], X, uv, T, np.zeros(len(uv), int))
    assert r["pass"] is ok
    assert bool(r["bent"]) is not ok


def test_welt_and_lines_that_do_not_count():
    uv, T, X = _panel("s")
    pid = np.zeros(len(uv), int)
    assert not straight.check([{"name": "welt_L", "base": "pocket_welt", "side": "L"}], None, X, uv, T, pid)["pass"]
    curved = [{"kind": "zip", "piece": "front", "side": "L", "pts": [[20, 20], [90, 120], [20, 220]]}]  # curved in the pattern itself
    assert straight.check([{"name": "front_L", "base": "front", "side": "L"}], curved, X, uv, T, pid) is None


def test_zip_off_its_piece_fails():
    uv, T, X = _panel("flat")
    h = [{"kind": "zip", "piece": "front", "side": "L", "pts": [[900, 20], [900, 220]]}]
    assert not straight.check([{"name": "front_L", "base": "front", "side": "L"}], h, X, uv, T, np.zeros(len(uv), int))["pass"]
