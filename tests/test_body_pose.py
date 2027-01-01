"""Arms-down pose of a mesh body (garment/body_mesh.ArmsDown), on a body meshed from the parametric mannequin with made-up hand joints."""
import numpy as np
import pytest

from phlasma.garment import mannequin as mq
from phlasma.garment.body_mesh import Body

REST = 41.0


@pytest.fixture(scope="module")
def made():
    mq.use_body(None)
    V, F = mq.build_mesh(1.1, REST)
    J = mq.joints(REST)
    P = {}
    for n, nm, s in (("R", "r", 1), ("L", "l", -1)):
        P[f"{nm}-shoulder"], P[f"{nm}-elbow"], P[f"{nm}-hand"] = J[f"shoulder_{n}"], J[f"elbow_{n}"], J[f"wrist_{n}"]
        for a, b in (("upper-leg", "hip"), ("knee", "knee"), ("ankle", "ankle")):
            P[f"{nm}-{a}"] = J[f"{b}_{n}"]
        d = J[f"fore_dir_{n}"]
        across = np.cross(d, [0, 1.0, 0]) * s                        # a flat hand, palm forward: index finger toward the body
        across /= np.linalg.norm(across)
        across *= -np.sign(across[0] * s)
        for f in range(1, 6):
            for j in range(1, 5):
                P[f"{nm}-finger-{f}-{j}"] = P[f"{nm}-hand"] + d * (7 + 2.5 * j) + across * (3 - f) * 0.9 + np.array([0, 0.3 * (j - 1), 0])
    P["head"] = np.array([0, 0.9, 172.0])
    b = Body.__new__(Body)
    b.V, b.F, b.J, b.path = V, F, P, "made"
    return b


@pytest.fixture
def body(made, monkeypatch):
    monkeypatch.setattr(mq, "_BODY", made)
    monkeypatch.setattr(mq, "_ARM_POSE", None)
    return made


def _step(body, to):
    a = body.rest_arm_angle()
    return mq.pose(body.V, mq.arm_weights(body.V), a, to, a)


def _axis(body, P, a, b, r=0.03):
    """direction in the front view of the skin round joint a to that round joint b (degrees from vertical)"""
    c = [P[np.linalg.norm(body.V - body.J[k] / 100, axis=1) < 0.055].mean(0) for k in (a, b)]
    d = c[1] - c[0]
    return np.degrees(np.arctan2(abs(d[0]), -d[2])), np.degrees(np.arctan2(d[1], -d[2]))


def test_default_is_the_rigid_swing(body):
    V, W, a = body.V, mq.arm_weights(body.V), body.rest_arm_angle()
    P = mq.pose(V, W, a, 15.0, a)
    mq.set_arm_pose("down", 15.0)
    assert np.abs(mq.pose(V, W, a, 15.0, a) - P).max() > 0.05
    mq.set_arm_pose(None)
    assert np.array_equal(mq.pose(V, W, a, 15.0, a), P)


def test_ends_hang_down_and_rest_is_untouched(body):
    mq.set_arm_pose("down", 15.0)
    assert np.allclose(_step(body, body.rest_arm_angle()), body.V, atol=1e-9)
    P = _step(body, 15.0)
    for s in "rl":
        side, fwd = _axis(body, P, f"{s}-elbow", f"{s}-hand")
        assert 5 < side < 11 and 5 < fwd < 17
    assert np.allclose(_step(body, 5.0), P)                          # past the end stays at the end


def test_path_is_smooth_and_both_sides_move(body):
    mq.set_arm_pose("down", 15.0)
    a, n = body.rest_arm_angle(), 120
    prev, v = body.V, []
    for i in range(1, n + 1):
        Q = _step(body, a + (15.0 - a) * (0.5 - 0.5 * np.cos(np.pi * i / n)))
        v.append(np.linalg.norm(Q - prev, axis=1).max())
        prev = Q
    assert max(v) < 0.012 and np.abs(np.diff(v)).max() < 0.0015      # no jump between steps


def test_torso_legs_and_extra_colliders_stay(body):
    mq.set_arm_pose("down", 15.0)
    a = body.rest_arm_angle()
    V = np.vstack([body.V, [[0.3, 0.1, 1.0]]])
    P = mq.pose(V, {k: np.r_[w, 0] for k, w in mq.arm_weights(body.V).items()}, a, 15.0, a)
    still = np.r_[(np.abs(body.V[:, 0]) < 0.05) | (body.V[:, 2] < 0.7), True]
    assert np.abs(P - V)[still].max() < 1e-9


def test_bad_settings_raise(body, monkeypatch):
    with pytest.raises(ValueError):
        mq.set_arm_pose("up")
    mq.set_arm_pose("down", 15.0, elbow=3)
    with pytest.raises(ValueError):
        _step(body, 15.0)
    monkeypatch.setattr(mq, "_BODY", None)
    with pytest.raises(ValueError):
        mq.set_arm_pose("down")
