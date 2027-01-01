"""The whole `garment drape` path on an invented tunic: mesh, place, sew, pose, settle, check, write. Coarse and short, so a few seconds on CPU."""
import numpy as np
import pytest

pytest.importorskip("warp")
import trimesh  # noqa: E402

from phlasma.garment import mannequin as mq  # noqa: E402
from phlasma.garment.drape import drape  # noqa: E402

NOP = lambda *a, **k: None
FAST = dict(h=0.03, dt=1 / 240, iters=8, sew_s=1.2, pose_s=0.3, settle_s=0.3, render=False, device="cpu", mannequin_res=1.5)


def tunic():
    """A sleeveless tube: one back and one front per side, straight side and centre seams, shoulders joined."""
    P, S = [], []
    for s, f in (("L", 1.0), ("R", -1.0)):
        k = len(P)
        for base, pts in (("back", [(0, 0), (0, -500), (300, -500), (300, -250), (230, -30), (90, 10)]),
                          ("front_main", [(570, -60), (570, -500), (300, -500), (300, -250), (350, -30), (480, 10)])):
            P.append(dict(name=f"{base}_{s}", base=base, side=s, points=[[f * x, y, 0] for x, y in pts]))
        S += [dict(a=k, la=la, a0=0, a1=1, b=k + 1, lb=la, b0=0, b1=1, kind="closed") for la in (2, 4)]   # side, shoulder
    S += [dict(a=i, la=0, a0=0, a1=1, b=i + 2, lb=0, b0=0, b1=1, kind="closed") for i in (0, 1)]           # centre back, centre front
    return dict(name="invented tunic", patterns=P, seams=S)


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    d = tmp_path_factory.mktemp("plain")
    return d, drape(tunic(), str(d), NOP, **FAST)


def test_tunic_sews_closed_on_the_body(plain):
    d, r = plain
    z = np.load(d / "garment_state.npz")
    assert np.isfinite(z["X"]).all() and len(z["X"]) == len(z["uv"])
    c = r["checks"]
    assert c["seams_closed"]["p95_mm"] < 8 and c["no_penetration"]["pct"] < 2, c


def test_pose_body_ends_on_the_given_pose(plain, tmp_path):
    V, _ = mq.build_mesh(FAST["mannequin_res"], 50.0)
    target = mq.pose(V, mq.arm_weights(V, 50.0), 50.0, 15.0, 50.0)
    np.savez(tmp_path / "down.npz", V=target)
    o = dict(FAST, pose_body=str(tmp_path / "down.npz"))
    drape(tunic(), str(tmp_path / "out"), NOP, **o)
    got = trimesh.load(tmp_path / "out" / "mannequin.obj", process=False).vertices
    ref = trimesh.load(plain[0] / "mannequin.obj", process=False).vertices
    assert np.abs(got - ref).max() < 1e-5      # same end pose as the built-in arm rotation
    np.savez(tmp_path / "bad.npz", V=target[:-1])
    with pytest.raises(ValueError, match="same mesh"):
        drape(tunic(), str(tmp_path / "out2"), NOP, **dict(FAST, pose_body=str(tmp_path / "bad.npz")))
