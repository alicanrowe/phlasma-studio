"""body_ease: a garment that starts inside the body is not thrown out of it; the arm grows inside its sleeve, and ends as it was given. Invented shapes."""
import numpy as np
import pytest

wp = pytest.importorskip("warp")
trimesh = pytest.importorskip("trimesh")
from phlasma.garment import sim_xpbd as sx, truth_check as tc  # noqa: E402
from phlasma.garment.body_ease import Ease, sleeves_of, thin_arms  # noqa: E402
from phlasma.garment.cloth_contact import ClothContact  # noqa: E402

ARM, R = -0.20, 0.045  # where the arm stands and how thick it is [m]
JOINTS = {f"{k}_{s}": [x * 100, 0, z] for s, x in (("L", ARM), ("R", -ARM)) for k, z in (("shoulder", 90), ("elbow", 60), ("wrist", 30))}


def _grid(nu, nv, at, wrap=False):
    """a strip of cloth: nu steps round or across, nv up; at(u, v) in metres gives the place"""
    h = 0.012
    uv = np.array([(i * h, k * h) for k in range(nv + 1) for i in range(nu + 1)], float)
    T = np.array([t for k in range(nv) for i in range(nu) for a in [k * (nu + 1) + i] for t in ((a, a + 1, a + nu + 2), (a, a + nu + 2, a + nu + 1))])
    return uv, np.array([at(u, v) for u, v in uv]), T


def _scene():
    """An arm and a torso; a sleeve drawn 35 mm further out than the arm, and a side panel that starts inside the arm"""
    arm = trimesh.creation.cylinder(R, 0.7, sections=48).subdivide()
    arm.apply_translation([ARM, 0, 0.6])
    torso = trimesh.creation.box([0.16, 0.2, 0.8])
    torso.apply_translation([0, 0, 0.6])
    V, F = np.vstack([arm.vertices, torso.vertices]), np.vstack([arm.faces, torso.faces + len(arm.vertices)])
    W = {"L": np.r_[np.ones(len(arm.vertices)), np.zeros(len(torso.vertices))], "R": np.zeros(len(V))}
    n = 30
    r = n * 0.012 / (2 * np.pi)
    a = _grid(n, 16, lambda u, v: (ARM - 0.035 + r * np.cos(u / r), r * np.sin(u / r), 0.5 + v))
    b = _grid(12, 16, lambda u, v: (ARM + 0.035, u - 0.072, 0.5 + v))
    m = len(a[1])
    pid = np.repeat([0, 1], [m, len(b[1])])
    ring = np.array([(k * (n + 1), k * (n + 1) + n) for k in range(17)])
    cl = sx.Cloth(np.vstack([a[1], b[1]]), np.vstack([a[0], b[0]]), np.vstack([a[2], b[2] + m]), pid, ring, V, F, device="cpu", log=lambda *q, **k: None)
    T = np.vstack([a[2], b[2] + m])
    cl.contact = ClothContact(cl, T, pid)
    cl.contact.always = True
    return cl, V, W, T, pid, ring


def _run(ease, steps=120):
    cl, V, W, T, pid, ring = _scene()
    x0 = cl.positions().copy()
    e = Ease(cl, V, W, JOINTS, sleeves_of(["sleeve_L", "side_L"], pid, x0), 60, 0.003) if ease else None
    first = None
    for i in range(steps):
        skin = e.step(i) if e else None
        cl.step(1 / 1500, 12, g=0.0, damp=0.9, self_r=0.0, thick=0.003 if skin is None else skin)
        if first is None:
            first = np.linalg.norm(cl.positions() - x0, axis=1).max()
    X = cl.positions()
    return first, X, sum(n for n, _ in tc.crossings(X, T, pid, ring).values()), cl, V


def test_the_sleeve_leaves_the_arm_on_the_right_side():
    jump, *_ = _run(False, 1)
    first, X, crossing, cl, V = _run(True)
    assert jump > 0.02 and first < 0.008
    assert crossing == 0
    assert np.array_equal(cl._bV, V.astype(np.float32))  # the body ends as given
    assert cl.depth(X).max() < 0.0005  # and nothing was left inside it, though the clearance grew while points stood still


def test_thin_arm_stands_in_the_middle_of_its_sleeve():
    cl, V, W, T, pid, _ = _scene()
    X = cl.positions()
    t = thin_arms(V, W, {"L": [[ARM, 0, .9], [ARM, 0, .6], [ARM, 0, .3]], "R": [[-ARM, 0, .9], [-ARM, 0, .6], [-ARM, 0, .3]]}, sleeves_of(["sleeve_L", "side_L"], pid, X))
    arm = W["L"] > 0
    assert np.abs(t[arm, 0] - (ARM - 0.035)).max() < 0.15 * R + 0.002
    assert np.array_equal(t[~arm], V[~arm]) and np.array_equal(t[:, 2], V[:, 2])
    held_out = {"L": [[ARM, 0, .9], [ARM - .3, 0, .8], [ARM - .6, 0, .7]], "R": [[.2, 0, .9], [.2, 0, .3]]}
    assert np.array_equal(thin_arms(V, W, held_out, {"L": X[pid == 0]}), V)
