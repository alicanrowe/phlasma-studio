"""drape warm_start (coarse drape mapped onto a fine mesh) and settle_tol (stop rule)."""
import json

import numpy as np
import pytest

from phlasma.garment import pattern
from phlasma.garment.drape import drape
from phlasma.garment.warm import SettleRule, barycentric_map, map_state

# a flat-cut piece with a curved edge, two of them overlapping in the pattern plane, sewn along one side
ARC = [[200 + 60 * np.sin(t), 300 * t / np.pi, 1] for t in np.linspace(0, np.pi, 25)[1:-1]]


def _job():
    pts = [[0, 0, 0], [200, 0, 0]] + ARC + [[200, 300, 0], [0, 300, 0]]
    left = [[-x, y, f] for x, y, f in pts]
    return dict(name="t", patterns=[dict(name="front_R", base="front", side="R", points=pts),
                                    dict(name="front_L", base="front", side="L", points=left)],
                seams=[dict(a=0, la=3, a0=0, a1=1, b=1, lb=3, b0=0, b1=1, kind="closed")])


def _meshes(h):
    return pattern.build(_job(), h=h, log=lambda *a, **k: None)


def _bend(uv, off):
    """an isometric roll to a cylinder of radius 0.2 m, each piece at its own layer height"""
    r = 0.2 + off
    return np.c_[r * np.sin(uv[:, 0] / 0.2), -r * np.cos(uv[:, 0] / 0.2), uv[:, 1]]


def _save(path, G, f):
    np.savez(path, X=np.vstack([f(M["uv"], i) for i, M in enumerate(G["meshes"])]), uv=np.vstack([M["uv"] for M in G["meshes"]]),
             tris=np.vstack([M["tris"] + M["offset"] for M in G["meshes"]]),
             piece=np.concatenate([np.full(len(M["uv"]), i) for i, M in enumerate(G["meshes"])]), pairs=G["pairs"])


def test_map_is_exact_for_an_affine_state_even_outside_the_coarse_outline(tmp_path):
    A = np.array([[0.9, 0.1, 0.3], [-0.2, 1.1, 0.4]])
    f = lambda uv, i: uv @ A + [0.1, 0.2, 0.3 + 0.01 * i]
    _save(tmp_path / "garment_state.npz", _meshes(0.018), f)
    fine, seen = _meshes(0.008), {}
    X = map_state(str(tmp_path), fine["meshes"], log=lambda ev, **k: seen.update(k))
    assert seen["outside"] > 0  # the curved edge: fine points beyond the coarse chords
    want = np.vstack([f(M["uv"], i) for i, M in enumerate(fine["meshes"])])
    assert np.abs(X - want).max() < 1e-9


def test_map_keeps_layers_apart_and_seams_closed(tmp_path):
    # both pieces cover the same pattern |x|: piece 1 (mirrored) is rolled onto piece 0, 5 mm further out
    f = lambda uv, i: _bend(np.abs(uv) if i else uv, 0.005 * i)
    _save(tmp_path / "s.npz", C := _meshes(0.018), f)
    G = _meshes(0.008)
    X = map_state(str(tmp_path / "s.npz"), G["meshes"], log=lambda *a, **k: None)
    n0 = len(G["meshes"][0]["uv"])
    r = np.hypot(X[:, 0], X[:, 1])
    L = max(np.linalg.norm(M["uv"][M["tris"]] - M["uv"][np.roll(M["tris"], 1, 1)], axis=2).max() for M in C["meshes"])
    sag = L ** 2 / (6 * 0.2)  # a flat triangle with sides up to L dips at most L^2 / 3 / (2 r) below the roll
    assert sag < 0.001
    assert np.abs(r[:n0] - 0.200).max() < sag and np.abs(r[n0:] - 0.205).max() < sag
    gap = np.linalg.norm(X[G["pairs"][:, 0]] - X[G["pairs"][:, 1]], axis=1)
    assert np.abs(gap - 0.005).max() < 1e-4  # the 5 mm layer step and nothing else: partners land on the same point


def test_sliver_does_not_throw_a_point():
    uv = np.array([[0, 0], [0.01, 0], [0.005, 1e-6]])
    X = np.array([[0, 0, 0], [0.01, 0, 0], [0.005, 0, 0.004]])  # a sliver standing up: its plane extrapolates 4 m per mm
    x, out = barycentric_map(np.array([[0.005, 0.001]]), uv, np.array([[0, 1, 2]]), X)
    assert np.linalg.norm(x[0]) < 0.011 and out[0] == pytest.approx(0.001, rel=0.01)


def test_other_pattern_is_refused(tmp_path):
    G = _meshes(0.018)
    _save(tmp_path / "s.npz", G, lambda uv, i: _bend(uv, 0))
    with pytest.raises(ValueError, match="1|pieces"):
        map_state(str(tmp_path / "s.npz"), G["meshes"][:1], log=lambda *a, **k: None)
    other = _job()
    for q in other["patterns"][1]["points"]:
        q[1] *= 1.05
    with pytest.raises(ValueError, match="front_L"):
        map_state(str(tmp_path / "s.npz"), pattern.build(other, h=0.008, log=lambda *a, **k: None)["meshes"], log=lambda *a, **k: None)
    X = map_state(str(tmp_path / "s.npz"), pattern.build(other, h=0.008, log=lambda *a, **k: None)["meshes"], log=lambda *a, **k: None, near=1.0)  # a neighbouring pattern, when asked for
    assert np.isfinite(X).all()


def _run(rule, speed, metrics, n=100, dt=0.01):
    """feed a cloth of two pieces; speed(t) -> (piece 0, piece 1) in m/s; returns the stop step"""
    X = np.zeros((20, 3))
    rule.update(0, X, metrics(0.0))
    for i in range(1, n + 1):
        X[:10, 0] += speed(i * dt)[0] * dt
        X[10:, 0] += speed(i * dt)[1] * dt
        if rule.due(i) and rule.update(i, X, metrics(i * dt)):
            return i
    return None


PID = np.r_[np.zeros(10, int), np.ones(10, int)]
FLAT = dict(seam_gap_p95_mm=1.0, stretch_p95=0.02, penetrating_pct=0.1)


def test_rule_waits_for_the_piece_that_still_moves():
    # 1 mm per 0.1 s = 0.01 m/s. Piece 1 slows below that at 0.5 s; two calm 0.1 s windows follow
    assert _run(SettleRule(1.0, 0.01, PID), lambda t: (0.0, 0.05 if t <= 0.5 else 0.005), lambda t: FLAT) == 70
    assert _run(SettleRule(1.0, 0.01, PID), lambda t: (0.0, 0.05), lambda t: FLAT) is None


@pytest.mark.parametrize("key,rate", [("seam_gap_p95_mm", 1.0), ("stretch_p95", 0.01), ("penetrating_pct", 1.0)])
def test_rule_waits_for_each_check(key, rate):
    m = lambda t: {**FLAT, key: FLAT[key] + rate * min(t, 0.4)}
    assert _run(SettleRule(1.0, 0.01, PID), lambda t: (0.0, 0.0), m) == 60


def test_rule_minimum_time_and_nan():
    still = lambda t: (0.0, 0.0)
    assert _run(SettleRule(1.0, 0.01, PID, min_s=0.55), still, lambda t: FLAT) == 60
    assert _run(SettleRule(1.0, 0.01, PID), lambda t: (np.nan, 0.0), lambda t: FLAT) is None
    with pytest.raises(ValueError):
        SettleRule(0, 0.01, PID)


def test_rule_state_survives_a_checkpoint():
    a, b = SettleRule(1.0, 0.01, PID), SettleRule(1.0, 0.01, PID)
    X = np.zeros((20, 3))
    for i in (0, 10):
        a.update(i, X, FLAT)
    b.load(a.state())
    assert a.update(20, X, FLAT) and b.update(20, X, FLAT)


def test_drape_options_end_to_end(tmp_path):
    """tiny garment: cold at 24 mm, then warm at 16 mm with an early stop; checkpoint of the other kind is refused"""
    job, logs = _job(), []
    log = lambda ev, *a, **k: logs.append((ev, k))
    kw = dict(render=False, device="cpu", mannequin_res=2.0, pose_s=0.05, settle_s=0.1)
    drape(json.loads(json.dumps(job)), str(tmp_path / "c"), log, h=0.024, sew_s=0.3, checkpoint=str(tmp_path / "ck.npz"), checkpoint_every=24, **kw)
    assert not [e for e, _ in logs if e in ("steps", "settle", "warm_start")]  # off by default
    r = drape(json.loads(json.dumps(job)), str(tmp_path / "w"), log, h=0.016, warm_start=str(tmp_path / "c"),
          settle_tol=1e6, settle_window_s=0.01, settle_min_s=0.03, **kw)
    st = [k for e, k in logs if e == "steps"][-1]
    assert st["sew"] == st["pose"] == 0 and st["settle"] < st["settle_cap"] and st["stopped"] in ("settled", "cap")
    assert "settled" in r["checks"] and r["metrics"]["steps"] == st["settle"]  # an early stop is still judged, on the steps that ran
    drape(json.loads(json.dumps(job)), str(tmp_path / "s"), log, h=0.024, sew_s=0.3, **{**kw, "pose_s": 0, "settle_s": 0})
    drape(json.loads(json.dumps(job)), str(tmp_path / "p"), log, h=0.016, warm_start=str(tmp_path / "s"), warm_pose=True, **kw)
    st = [k for e, k in logs if e == "steps"][-1]
    assert (st["sew"], st["pose"], st["settle"], st["stopped"]) == (0, 24, 48, "fixed")  # the arms still come down in full
    with pytest.raises(ValueError, match="warm_start"):
        drape(json.loads(json.dumps(job)), str(tmp_path / "x"), log, h=0.016, warm_pose=True, **kw)
    with pytest.raises(ValueError, match="cold"):
        drape(json.loads(json.dumps(job)), str(tmp_path / "x"), log, h=0.024, warm_start=str(tmp_path / "c"), checkpoint=str(tmp_path / "ck.npz"), **kw)
