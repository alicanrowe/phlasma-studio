"""skin.py on a bent analytic sheet: two sewn panels on a cylinder with a patch on top."""
import numpy as np
import pytest

from phlasma.garment import pattern
from phlasma.garment.skin import CloughTocher, Skin, raggedness

R, T = 0.15, 0.0013


def roll(uv, dr=0.0):
    a = uv[:, 0] / R
    return np.c_[(R + dr) * np.sin(a), (R + dr) * np.cos(a), uv[:, 1] + 0.004 * np.sin(uv[:, 0] * 30)]


def nrm(uv):
    return np.c_[np.sin(uv[:, 0] / R), np.cos(uv[:, 0] / R), 0 * uv[:, 0]]


def box(n, x0, x1, y0, y1, **k):
    return dict(name=n, points=[[x0, y0, 0], [x1, y0, 0], [x1, y1, 0], [x0, y1, 0]], **k)


def scene(gap=None, sink=0.0004, **kw):
    job = dict(patterns=[box("A", 0, 150, 0, 200), box("B", 0, 120, 0, 200), box("pocket", 40, 110, 60, 140, layer=1)],
               seams=[dict(a=0, la=1, a0=0, a1=1, b=1, lb=3, b0=1, b1=0, kind="closed")])
    G = pattern.build(job, h=0.012)
    X = []
    for i, M in enumerate(G["meshes"]):
        uv = M["uv"] + [0.15 if i == 1 else 0.0, 0]
        P = roll(uv, sink if i == 2 else 0.0)
        if i == 1 and gap is not None:
            P[:, 2] += gap(uv[:, 1])
        X.append(P)
    X = np.vstack(X)
    tris = np.vstack([M["tris"] + M["offset"] for M in G["meshes"]])
    pid = np.concatenate([np.full(len(M["uv"]), i) for i, M in enumerate(G["meshes"])])
    body = np.c_[np.zeros(50), np.zeros(50), np.linspace(-0.05, 0.25, 50)]
    return Skin(G["meshes"], X, tris, pid, G["pairs"], G["seam_report"], T, body, **kw), G


def edges(F):
    E = np.sort(np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1)
    return np.unique(E, axis=0, return_counts=True)


def test_clough_tocher_exact_and_c1():
    M = pattern.build(dict(patterns=[box("A", 0, 100, 0, 80)]), h=0.012)["meshes"][0]
    uv = M["uv"]
    lin = uv @ np.array([[1.0, 0.3, 0], [0, 2.0, 1.0]])
    q = np.random.default_rng(0).uniform([-0.003, -0.003], [0.103, 0.083], (400, 2))
    P, du, _ = CloughTocher(uv, M["tris"], lin)(q)
    assert np.abs(P - q @ np.array([[1.0, 0.3, 0], [0, 2.0, 1.0]])).max() < 1e-7 and np.allclose(du, [1, 0.3, 0], atol=1e-4)
    f = CloughTocher(uv, M["tris"], np.random.default_rng(1).normal(size=(len(uv), 3)) * 0.003)
    e = f.edges[~np.isin(f.edges @ [9999, 1], f.be @ [9999, 1])]  # across inner edges value and slope agree
    m, n = uv[e].mean(1) * 0.7 + uv[e[:, 0]] * 0.3, uv[e[:, 1]] - uv[e[:, 0]]
    n = np.c_[-n[:, 1], n[:, 0]] / np.linalg.norm(n, axis=1, keepdims=True) * 1e-8
    for a, b in zip(f(m + n), f(m - n)):
        assert np.abs(a - b).max() < 1e-4


def test_surface_matches_sheet_and_sim_vertices():
    sk, G = scene()
    assert sk.report["interp"]["max_dev_at_sim_verts_mm"] < 1e-6
    uv = np.random.default_rng(0).uniform([0.002, 0.002], [0.14, 0.198], (500, 2))
    P, N = sk.surf(0, uv)
    assert np.linalg.norm(P - roll(uv, T), axis=1).max() < 1e-4
    assert (N * nrm(uv)).sum(1).min() > 0.999


@pytest.mark.parametrize("turned", [False, True])
def test_solid_has_no_cracks(turned):
    sk, _ = scene(turned=turned)
    E, n = edges(sk.F)
    assert (n == 2).all()
    a, b, c = (sk.V[sk.F[:, k]] for k in range(3))
    vol = (a * np.cross(b, c)).sum() / 6
    area = 0.27 * 0.2 + 0.07 * 0.08
    assert vol > 0 and (abs(vol / (area * T) - 1) < 0.03 or turned and vol > area * T)
    it = sk.items((0, 0, 0), "leather")[0]
    assert it["uv"].shape == (len(it["V"]), 2) and it["uv_face"].shape == (len(it["F"]), 3, 2)


def test_patch_rests_on_outer_face():
    sk, _ = scene()
    r = sk.report["layers"]["pocket"]
    assert abs(r["move_max_mm"] - 0.9) < 0.1 and abs(r["move_mean_mm"] - 0.9) < 0.1 and r["left_under_mm"] < 0.03
    sk, _ = scene(sink=0.003)  # already clear of the hide: left where the sim put it
    assert sk.report["layers"]["pocket"]["move_max_mm"] == 0
    sk, _ = scene(sink=0.003, settle=("pocket",))  # unless asked to lie down
    assert sk.report["layers"]["pocket"]["stands_off_p95_mm"] < 0.3


def test_wide_gap_stays_open():
    sk, _ = scene(gap=lambda y: 0.06 * np.clip(y - 0.1, 0, 1))  # 0 mm at mid-seam to 6 mm at the top
    S = sk.seams[0]
    assert 20 < sk.report["seams"]["open_pct"] < 30
    a, b = sk.parts[0], sk.parts[1]
    d = np.linalg.norm(sk.V[a.top[S["ia"]]] - sk.V[b.top[S["ib"]]], axis=1)
    assert d[S["ok"]].max() == 0 and d[~S["ok"]].min() >= 0
    w = S["gap"] > 0.0041
    assert w.sum() > 8 and np.allclose(d[w], S["gap"][w], atol=2e-4)


def test_folded_flap_rolls_over():
    """a flap sewn to the sheet's edge and folded back on it (a lapel): solid, rolled at the fold, its back on the hide"""
    job = dict(patterns=[box("A", 0, 150, 0, 200), box("flap", 150, 210, 0, 200, layer=1)],
               seams=[dict(a=0, la=1, a0=0, a1=1, b=1, lb=3, b0=1, b1=0, kind="closed")])
    G = pattern.build(job, h=0.012)
    X = np.vstack([roll(M["uv"] if i == 0 else np.c_[0.3 - M["uv"][:, 0], M["uv"][:, 1]]) for i, M in enumerate(G["meshes"])])
    tris = np.vstack([M["tris"] + M["offset"] for M in G["meshes"]])
    pid = np.repeat([0, 1], [len(M["uv"]) for M in G["meshes"]])
    sk = Skin(G["meshes"], X, tris, pid, G["pairs"], G["seam_report"], T, np.c_[np.zeros(9), np.zeros(9), np.linspace(0, 0.2, 9)])
    assert sk.seams[0]["fold"] and sk.seams[0]["b_over"]
    assert (edges(sk.F)[1] == 2).all()
    r = np.linalg.norm(sk.surf(1, [[0.18, 0.1]])[0][0, :2])
    assert abs(r - (R + 2 * T)) < 5e-5
    a = np.arctan2(sk.V[:, 0], sk.V[:, 1]) * R
    assert 0.5 * T < a.max() - 0.15 < 1.6 * T


def test_edge_uv_and_raggedness():
    sk, _ = scene(turned=True)
    L = sk.edge_uv(2, 0, 0.003)
    assert np.allclose(L[:, 1], 0.063) and np.allclose(L[[0, -1], 0], [0.043, 0.107], atol=1e-5)
    assert np.allclose(sk.edge_uv(0, 0, 0.003)[[0, -1], 0], [0.003, 0.15], atol=1e-5)  # free at one end, sewn at the other
    O = sk.edge_uv(2, None, 0.003)
    assert np.allclose(O[0], O[-1])
    P = sk.surf(2, L)[0]
    assert raggedness(P) < 2e-5
    assert abs(np.linalg.norm(P[:, :2], axis=1).mean() - (R + 3 * T)) < 2e-4  # sheet + doubled patch edge
