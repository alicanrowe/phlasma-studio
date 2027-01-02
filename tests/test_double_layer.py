"""double_layer: which vertices of a garment are two sheets thick."""
from types import SimpleNamespace as NS

import numpy as np
import pytest

pytest.importorskip("warp")
from phlasma.garment.double_layer import doubled  # noqa: E402


def test_welts_and_zip_boxes_are_doubled_on_the_right_side_only():
    mesh = lambda base, side: {"piece": NS(spec={"base": base, "side": side})}  # noqa: E731
    M = [mesh("front", "L"), mesh("front", "R"), mesh("pocket_welt", "L")]
    g = np.array([(x, y) for x in (0.005, 0.015, 0.025) for y in (0.005, 0.015)])
    uv = np.vstack([g, g * [-1, 1], g])
    pid = np.repeat([0, 1, 2], 6)
    box = {"name": "box_side_zip_R", "piece": "front", "side": "R", "pts": [[10, 0], [20, 0], [20, 20], [10, 20], [10, 0]]}
    two = doubled(M, [box, {"name": "slit_side_zip_R", "piece": "front", "side": "R", "pts": [[0, 0], [30, 20]]}], pid, uv)
    assert two[pid == 2].all() and not two[pid == 0].any()
    assert np.allclose(uv[two & (pid == 1)][:, 0], -0.015) and two[pid == 1].sum() == 2
