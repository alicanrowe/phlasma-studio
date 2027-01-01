"""Checks every drape gets without a spec, on small made-up shapes with a known answer. The whole-garment cases are in tests/breakit/cases_garment.py."""
import numpy as np
import pytest

from phlasma.garment import truth_check as G


def sheet(n=9, size=0.4, z=1.2, tilt=0.0):
    u = np.linspace(-size / 2, size / 2, n)
    uv = np.array([[a, b] for b in u for a in u])
    X = np.c_[uv, np.full(len(uv), z)]
    c, s = np.cos(tilt), np.sin(tilt)
    X = (X - [0, 0, z]) @ np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]) + [0, 0, z]
    i = np.arange(n * n).reshape(n, n)
    T = np.vstack([np.c_[i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel()], np.c_[i[:-1, :-1].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()]])
    return X, uv, T


def two(dz=0.02, tilt=0.0, pairs=()):
    A, B = sheet(), sheet(n=8, z=1.2 + dz, tilt=tilt)
    n = len(A[0])
    return np.vstack([A[0], B[0]]), np.vstack([A[2], B[2] + n]), np.r_[np.zeros(n, int), np.ones(len(B[0]), int)], np.array(pairs, int).reshape(-1, 2)


def test_crossing_is_found_and_layers_are_not():
    assert G.crossings(*two()) == {}
    hit = G.crossings(*two(dz=0.0, tilt=0.6))
    assert hit[(0, 1)][0] > 3 and hit[(1, 0)][0] > 3


def test_crossing_at_a_sewn_vertex_is_left_out():
    X, T, pid, _ = two(dz=0.0, tilt=0.6)
    a, b = np.flatnonzero(pid == 0), np.flatnonzero(pid == 1)
    sew = [(i, b[np.argmin(np.linalg.norm(X[b] - X[i], axis=1))]) for i in a if abs(X[i, 0]) < 0.11]
    assert G.crossings(X, T, pid, np.array(sew)) == {}


def test_lengths_of_a_known_sheet():
    X, uv, T = sheet()
    assert G.piece_length(X, uv, T) == pytest.approx(400, abs=0.1)
    X2 = np.c_[X[:, 0], np.zeros(len(X)), 1 + X[:, 1]]
    assert G.girth(X2, T, 0.5) == pytest.approx(400, abs=0.1)


JOB = dict(patterns=[dict(name="a", points=[[0, 0, 0], [400, 0, 0], [400, 400, 0], [0, 400, 0]])], seams=[])


def test_no_spec_is_reported_not_passed_and_unknown_key_is_refused():
    X, uv, T = sheet()
    st = dict(X=X, uv=uv, tris=T, piece=np.zeros(len(X), int), pairs=np.zeros((0, 2), int))
    checks, unseen = G.for_drape(JOB, st, None, None, None, None)
    assert all(c["pass"] for c in checks.values())
    assert {"pieces", "seam_graph", "measurements", "collar", "settled", "worn"} <= {u["check"] for u in unseen}
    with pytest.raises(ValueError, match="sizes"):
        G.for_drape({**JOB, "spec": {"sizes": {}}}, st, None, None, None, None)


def test_moving_and_spiked_cloth_fail():
    X, uv, T = sheet()
    st = dict(X=X, uv=uv, tris=T, piece=np.zeros(len(X), int), pairs=np.zeros((0, 2), int))
    assert not G.for_drape(JOB, st, None, X + [0, 0, -0.05], 0.125, 10)[0]["settled"]["pass"]
    assert G.for_drape(JOB, st, None, X + [0, 0, -0.001], 0.125, 10)[0]["settled"]["pass"]
    Y = X.copy()
    Y[40, 2] += 0.12
    assert not G.for_drape(JOB, {**st, "X": Y}, None, None, None, None)[0]["stretch"]["pass"]
