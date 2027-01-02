"""Optional drape-job keys: spec start (flat -> 3D map), crease_deg (folds kept at rest), inner_lines; job point_ties, hold_order, pose_arms. Generic shapes only.
Run: PYTHONPATH=. python3 -m pytest tests/test_garment_start.py -q"""
import numpy as np
import pytest

from phlasma.garment import pattern, place

QUIET = lambda *a, **k: None


def strip_map(f, L=120.0, W=60.0, n=61, m=7):
    """flat L x W strip (mm) and where f takes it"""
    x, y = np.meshgrid(np.linspace(0, L, n), np.linspace(0, W, m))
    uv = np.c_[x.ravel(), y.ravel()]
    i = np.arange(n * m).reshape(m, n)
    a, b, c, d = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel()
    return dict(uv=uv.tolist(), xyz=f(uv).tolist(), tris=np.vstack([np.c_[a, b, d], np.c_[a, d, c]]).tolist())


def fold(uv, turn=150.0):
    """strip folded about x = 60 by `turn` degrees, 1.4 m up"""
    t = np.radians(turn); s = np.maximum(uv[:, 0] - 60, 0)
    return np.c_[np.minimum(uv[:, 0], 60) + s * np.cos(t), uv[:, 1], 1400 + s * np.sin(t)]


def job(**spec):
    return dict(patterns=[dict(name="strip", points=[[0, 0, 0], [120, 0, 0], [120, 60, 0], [0, 60, 0]], **spec)], seams=[])


def test_start_map_places_the_piece():
    f = lambda uv: np.c_[300 * np.sin(uv[:, 0] / 300), uv[:, 1] + 5, 1000 + 300 * np.cos(uv[:, 0] / 300)]
    M = pattern.build(job(start=strip_map(f)), h=0.01, log=QUIET)["meshes"]
    X = place.place(M, log=QUIET)[0]
    assert np.abs(X * 1000 - f(M[0]["uv"] * 1000)).max() < 0.02                # facets of the 2 mm map
    assert np.abs(place.place(pattern.build(job(), h=0.01, log=QUIET)["meshes"], log=QUIET)[0] - X).max() > 0.05   # key absent: wrapped as before


def test_ties_pick_the_nearest_vertices():
    pytest.importorskip("warp")
    from phlasma.garment.drape import tie_pairs
    j = job(); j["patterns"].append(dict(j["patterns"][0], name="other"))
    G = pattern.build(j, h=0.01, log=QUIET)
    p = tie_pairs(G, [dict(a="strip", b="other", pts=[[0, 0, 120, 60], [60, 30, 60, 30]])], QUIET)
    uv = np.vstack([m["uv"] for m in G["meshes"]]) * 1000; n = len(G["meshes"][0]["uv"])
    assert p.shape == (2, 2) and (p[:, 0] < n).all() and (p[:, 1] >= n).all()
    assert {tuple(np.round(uv[a]).tolist() + np.round(uv[b]).tolist()) for a, b in p} >= {(0, 0, 120, 60)}
    assert len(tie_pairs(G, None, QUIET)) == 0


def _turn(X, tris):
    from phlasma.garment.fabric_calib import hinges
    H = hinges(tris); a, b, u, v = (X[H[:, k]] for k in range(4))
    t = (b - a) / np.linalg.norm(b - a, axis=1)[:, None]
    u, v = (q - a - ((q - a) * t).sum(1)[:, None] * t for q in (u, v))
    return 180 - np.degrees(np.arctan2(np.linalg.norm(np.cross(u, v), axis=1), (u * v).sum(1)))


@pytest.mark.parametrize("keep", [True, False])
def test_crease_keeps_its_fold_only_when_asked(keep):
    """a folded strip left alone without gravity: flat-rest bending opens it, crease hinges hold it"""
    pytest.importorskip("warp")
    from phlasma.garment.fabric_calib import CLOTH_Q_SCALE, SeamBending, crease_hinges, strip_mesh
    from phlasma.garment.sim_xpbd import Cloth
    uv, tris = strip_mesh(0.12, 0.06, 0.01, clamp_cols=0)[:2]                  # has a mesh line on x = 60 mm
    X = fold(uv * 1000 - [uv[:, 0].min() * 1000, 0]) / 1000
    far = np.array([[9.0, 9, 9], [9.1, 9, 9], [9, 9.1, 9]])
    G = 0.004 * CLOTH_Q_SCALE
    cl = Cloth(X, uv, tris, np.zeros(len(X), int), np.zeros((0, 2), int), far, np.array([[0, 1, 2]]), device="cpu", log=QUIET,
               bending="quadratic", G=G, keep_cross=True)
    start = _turn(X, tris).max()
    assert start == pytest.approx(150, abs=1)
    if keep:
        H = crease_hinges(cl, tris, X, 25.0)
        assert 4 <= len(H) <= 8 and len(crease_hinges(cl, tris, X, np.inf)) == 0
        cl.sbend = SeamBending(cl, H, uv, X, G)
    for _ in range(240):
        cl.step(1 / 480, 4, g=0.0, damp=0.96, self_r=0.0)
    end = _turn(cl.positions(), tris).max()
    assert end > 145 if keep else end < 60


def _square(name, z, n=5, s=100.0):
    g = np.linspace(0, s, n); uv = np.array([[x, y] for y in g for x in g])
    t = [[i * n + j, i * n + j + 1, (i + 1) * n + j] for i in range(n - 1) for j in range(n - 1)]
    t += [[i * n + j + 1, (i + 1) * n + j + 1, (i + 1) * n + j] for i in range(n - 1) for j in range(n - 1)]
    return dict(name=name, points=[[0, 0, 0], [s, 0, 0], [s, s, 0], [0, s, 0]], start=dict(uv=uv.tolist(), xyz=np.c_[uv, np.full(len(uv), z)].tolist(), tris=t))


def test_inner_lines_put_the_fold_on_mesh_edges():
    from phlasma.garment import pattern
    q = _square("a", 0.0); L = np.array([[13.0, 20.0], [71.0, 83.0]])
    plain = pattern.build(dict(patterns=[q]), h=0.01, log=lambda *a, **k: None)["meshes"][0]
    M = pattern.build(dict(patterns=[dict(q, inner_lines=[L.tolist()])]), h=0.01, log=lambda *a, **k: None)["meshes"][0]
    d = (L[1] - L[0]) / np.linalg.norm(L[1] - L[0])
    def along(M):
        P = M["uv"] * 1000 - L[0]; on = (np.abs(P @ [-d[1], d[0]]) < 1e-6) & (P @ d > -1e-6) & (P @ d < np.linalg.norm(L[1] - L[0]) + 1e-6)
        E = np.unique(np.sort(np.vstack([M["tris"][:, [0, 1]], M["tris"][:, [1, 2]], M["tris"][:, [2, 0]]]), 1), axis=0)
        E = E[on[E].all(1)]
        return np.linalg.norm(M["uv"][E[:, 0]] - M["uv"][E[:, 1]], axis=1).sum() * 1000
    assert along(plain) < 1.0 and abs(along(M) - np.linalg.norm(L[1] - L[0])) < 1e-6


def test_hold_order_keeps_the_sheets_apart():
    pytest.importorskip("warp")
    from phlasma.garment import pattern, place
    from phlasma.garment.sim_xpbd import Cloth
    from phlasma.garment.start_order import StartOrder
    q = lambda *a, **k: None
    G = pattern.build(dict(patterns=[_square("low", 0.0), _square("high", 3.0)]), h=0.02, log=q)
    X = np.vstack([place.from_map(M["uv"], M["piece"].spec["start"]) for M in G["meshes"]])
    uv = np.vstack([M["uv"] for M in G["meshes"]]); T = np.vstack([M["tris"] + M["offset"] for M in G["meshes"]])
    pid = np.repeat([0, 1], [len(M["uv"]) for M in G["meshes"]])
    floor = _square("floor", 0.0)["start"]; bV = np.array(floor["xyz"]) / 100 - [0.5, 0.5, 0.5]; bF = np.array(floor["tris"])   # 1 m plate below
    def after(hold):
        cl = Cloth(X, uv, T, pid, np.zeros((0, 2), int), bV, bF, device="cpu", log=q)
        so = StartOrder(cl, G["meshes"], X, bV, bF)
        assert so.n > 0
        x = X.copy(); x[pid == 1, 2] = -0.002; cl.x.assign(x.astype(np.float32))           # the upper sheet is pushed through the lower one
        if hold:
            for _ in range(30):
                so.project()
        return so.wrong_side()
    assert after(False) == 1.0 and after(True) == 0.0


def _body(path):
    """the parametric mannequin, arms 50 degrees out, as a mesh body file"""
    from phlasma.garment import mannequin as mq
    mq.use_body(None)
    V, F = mq.build_mesh(1.5, 50.0); J = mq.joints(50.0)
    n, p = ["head"], [J["nape"] + [0, 6.0, 10.0]]
    for s in "RL":
        for a, b in (("shoulder", "shoulder"), ("elbow", "elbow"), ("hand", "wrist"), ("upper-leg", "hip"), ("knee", "knee"), ("ankle", "ankle")):
            n.append(f"{s.lower()}-{a}"); p.append(J[f"{b}_{s}"])
    np.savez(path, V=V, F=F, joint_names=np.array(n), joint_pos=np.array(p))
    return str(path)


ARMS = {"R": dict(upper_deg=[14, 6], fore_deg=[2, 9], hand_out_deg=10), "L": dict(upper_deg=[20, 0], fore_deg=[5, 3])}


def test_pose_arms_puts_the_bones_at_the_stated_angles(tmp_path):
    from phlasma.garment.arm_pose import angles, pose_arms
    d = dict(np.load(_body(tmp_path / "b.npz"))); p = pose_arms(d, ARMS)
    at = lambda q, n: q["joint_pos"][list(d["joint_names"]).index(n)]
    for s in "RL":
        for a, b, k in (("shoulder", "elbow", "upper_deg"), ("elbow", "hand", "fore_deg")):
            v, w = (at(q, f"{s.lower()}-{b}") - at(q, f"{s.lower()}-{a}") for q in (p, d))
            assert angles(v, s) == pytest.approx(ARMS[s][k], abs=1e-6) and np.linalg.norm(v) == pytest.approx(np.linalg.norm(w))
    moved = np.linalg.norm(p["V"] - d["V"], axis=1)
    assert moved.max() > 0.2 and (moved[np.abs(d["V"][:, 0]) < 0.10] == 0).all()     # arms only
    with pytest.raises(ValueError, match="unknown key"):
        pose_arms(d, {"R": dict(upper=3)})


def test_drape_with_pose_arms_ignores_the_sweep(tmp_path):
    pytest.importorskip("warp")
    import trimesh
    from phlasma.garment.arm_pose import pose_arms
    from phlasma.garment.drape import drape
    body = _body(tmp_path / "b.npz"); log = []
    f = lambda uv: np.c_[uv[:, 0] - 60, uv[:, 1] + 200, np.full(len(uv), 1400.0)]
    j = dict(job(start=strip_map(f)), name="strip", pose_arms=ARMS)
    o = dict(h=0.02, iters=2, sew_s=0.02, pose_s=1.6, pose_to=60, settle_s=0.02, render=False, device="cpu")
    drape(j, str(tmp_path / "out"), lambda e, *a, **k: log.append(e), body=body, **o)
    got = trimesh.load(tmp_path / "out" / "mannequin.obj", process=False).vertices
    assert np.abs(got - pose_arms(dict(np.load(body)), ARMS)["V"]).max() < 1e-5 and "pose" not in log
    with pytest.raises(ValueError, match="pose_arms"):
        drape(j, str(tmp_path / "out2"), QUIET, **o)


def test_faced_area_bends_stiffer():
    pytest.importorskip("warp")
    from phlasma.garment.drape import faced
    area = [[60, -1], [121, -1], [121, 61], [60, 61]]
    M = pattern.build(job(faced=dict(G=0.013, poly=area)), h=0.01, log=QUIET)["meshes"]
    uv = M[0]["uv"]; G = np.full(len(uv), 0.004)
    faced(G, M, np.zeros(len(uv), int), uv)
    x = uv[:, 0] * 1000
    assert (G[x > 60.5] == 0.013).all() and (G[x < 59.5] == 0.004).all()
    with pytest.raises(ValueError, match="no mesh point"):
        faced(G, pattern.build(job(faced=dict(G=0.013, poly=[[500, 0], [510, 0], [510, 9]])), h=0.01, log=QUIET)["meshes"], np.zeros(len(uv), int), uv)


def test_flat_seams_keep_the_folds(monkeypatch, tmp_path):
    """bend_seam_flat beside crease_deg: the folds stay, and only the seam hinges rest flat"""
    pytest.importorskip("warp")
    from phlasma.garment import drape, fabric_calib as fc
    seen = []
    real = fc.SeamBending.__init__
    monkeypatch.setattr(fc.SeamBending, "__init__", lambda self, *a, **k: (real(self, *a, **k), seen.append(self))[0])
    f = lambda uv: np.c_[uv[:, 1] - 30, 300 + 0 * uv[:, 0], 1200 + uv[:, 0]]
    g = lambda uv: np.c_[uv[:, 1] - 30, 300 + np.maximum(uv[:, 0] - 60, 0) * 0.5, 1320 + np.minimum(uv[:, 0], 60) + np.maximum(uv[:, 0] - 60, 0) * 0.1]
    a, b = (dict(job(start=strip_map(q), crease_deg=25.0)["patterns"][0], name=n) for q, n in ((f, "low"), (g, "high")))
    j = dict(patterns=[a, b], seams=[dict(a=0, la=1, a0=0, a1=1, b=1, lb=3, b0=1, b1=0, kind="sew")])
    drape.drape(j, str(tmp_path), QUIET, h=0.012, sew_s=0.01, pose_s=0.0, settle_s=0.01, iters=2, render=False, bend_G=0.004, bend_seam_flat=0.004)
    p = np.abs(np.degrees(seen[-1].phi0.numpy()))
    assert (p > 179.9).sum() >= 4 and ((p > 60) & (p < 150)).sum() >= 4


def test_skipped_seams():
    pytest.importorskip("warp")
    from phlasma.garment.drape import skip_seams
    names = ["collar", "front", "sleeve_a", "sleeve_b"]
    a, b = np.array([0, 1, 2]), np.array([1, 2, 3])                            # collar-front, front-sleeve, sleeve-sleeve
    assert skip_seams(names, None, a, b).tolist() == [False] * 3
    assert skip_seams(names, ["collar"], a, b).tolist() == [True, False, False]
    assert skip_seams(names, [["sleeve", "front"]], a, b).tolist() == [False, True, False]


def test_creased_seam(monkeypatch, tmp_path):
    """bend_seam_crease: a named seam rests that many degrees off flat, all of it to one side, as stiff as the flat seams"""
    pytest.importorskip("warp")
    from phlasma.garment import drape, fabric_calib as fc
    seen = []
    real = fc.SeamBending.__init__
    monkeypatch.setattr(fc.SeamBending, "__init__", lambda self, *a, **k: (real(self, *a, **k), seen.append(self))[0])
    f = lambda uv: np.c_[uv[:, 1] - 30, 300 + 0 * uv[:, 0], 1200 + uv[:, 0]]
    g = lambda uv: np.c_[uv[:, 1] - 30, 300 + uv[:, 0] * 0.1, 1320 + uv[:, 0]]
    a, b = (dict(job(start=strip_map(q))["patterns"][0], name=n) for q, n in ((f, "low"), (g, "high")))
    j = dict(patterns=[a, b], seams=[dict(a=0, la=1, a0=0, a1=1, b=1, lb=3, b0=1, b1=0, kind="sew")])
    rest = []
    for crease in (None, [["low", "high", 90]], [["low", "sleeve", 90]]):
        drape.drape(j, str(tmp_path), QUIET, h=0.012, sew_s=0.01, pose_s=0.0, settle_s=0.01, iters=2, render=False, bend_G=0.004, bend_seam_flat=0.004, bend_seam_crease=crease)
        rest.append(np.degrees(seen[-1].phi0.numpy()))
    assert np.allclose(np.abs(rest[0]), 180, atol=0.1) and np.allclose(np.abs(rest[2]), 180, atol=0.1)
    assert np.allclose(np.abs(rest[1]), 90, atol=0.1) and len(set(np.sign(rest[1]))) == 1


def test_crease_in_keeps_folds_only_inside_its_outlines():
    """crease_in beside crease_deg: a limit inside the outlines, none outside, and an outline that holds nothing is refused"""
    pytest.importorskip("warp")
    from types import SimpleNamespace as NS
    from phlasma.garment.drape import _crease_limits
    uv = np.array([[x, y] for x in range(0, 101, 10) for y in range(0, 101, 10)], float) / 1000
    mesh = lambda **spec: dict(name="p", uv=uv, piece=NS(spec=spec))
    low = [[-1, -1], [101, -1], [101, 45], [-1, 45]]
    lim = _crease_limits([mesh(crease_deg=9.0, crease_in=[low]), mesh(crease_deg=12.0), mesh()])
    n, inside = len(uv), uv[:, 1] < 0.045
    assert (lim[:n][inside] == 9.0).all() and np.isinf(lim[:n][~inside]).all()
    assert (lim[n:2 * n] == 12.0).all() and np.isinf(lim[2 * n:]).all()
    with pytest.raises(ValueError, match="crease_in"):
        _crease_limits([mesh(crease_deg=9.0, crease_in=[[[300, 300], [310, 300], [310, 310]]])])
