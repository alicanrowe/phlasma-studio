"""Lapels, collar and trims of the form-first rider's coat: shape against traced photo points, clean topology, no penetration."""
import numpy as np
import pytest
from scipy.spatial import cKDTree

from phlasma.garment.formfirst import body, frame, trim

# Visible outlines read off enlarged crops of the front photo (pixels), not the control points in trim.py. The long edge of
# lapel_L was read twice: a 4x crop mistook the seam shadow for the edge by about 4 px, these are from an 8x crop.
SEEN = dict(
    lapel_L=[(437, 312), (455, 321), (470, 330), (483, 340.6), (470, 352.5), (450, 371), (420, 395), (400, 409), (380, 424)],
    lapel_R=[(330, 305), (305, 316), (277, 326), (270, 334), (271, 342), (295, 370), (320, 395), (345, 417)],
    collar_R=[(320, 287), (282, 291), (257, 295), (240, 296), (233, 290), (242, 270), (252, 250), (262, 230), (274, 205)],
    collar_L=[(437, 290), (470, 297), (495, 305), (512, 311), (519, 305), (515, 292), (505, 265), (497, 235), (490, 215)])


@pytest.fixture(scope="module", params=[12.0, 8.0])
def coat(request):
    return trim.add_trims(body.build(request.param), request.param)


def _faces(c, part):
    """faces of one layer: a front panel splits into shell and lapel, the collar into stand and fall"""
    if part.startswith("lapel"):
        p = c.panels["front_" + part[-1]]
        return p.V, p.F[(p.F >= p.meta["lapel_from"]).any(1)]
    p = c.panels["collar" if part in ("stand", "fall") else part]
    if part.startswith("front"):
        return p.V, p.F[(p.F < p.meta["lapel_from"]).all(1)]
    if part in ("stand", "fall"):
        a, b = p.meta["fold_rows"]
        return p.V, p.F[(p.F > b).any(1)] if part == "fall" else p.F[(p.F < a).all(1)]
    return p.V, p.F


def _hits(A, B):
    """edges of A that pass through a triangle of B (pairs touching at a common point left out)"""
    (Va, Fa), (Vb, Fb) = A, B
    E = np.unique(np.sort(np.vstack([Fa[:, [0, 1]], Fa[:, [1, 2]], Fa[:, [2, 0]]]), 1), axis=0)
    P, Q, T = Va[E[:, 0]], Va[E[:, 1]], Vb[Fb]
    c = T.mean(1)
    r = np.linalg.norm(T - c[:, None], axis=2).max() + np.linalg.norm(P - Q, axis=1).max() / 2
    L = cKDTree(c).query_ball_point((P + Q) / 2, r)
    i = np.repeat(np.arange(len(E)), [len(x) for x in L])
    if not len(i):
        return 0
    j = np.concatenate([np.asarray(x, int) for x in L])
    o, d, a, e1, e2 = P[i], Q[i] - P[i], T[j, 0], T[j, 1] - T[j, 0], T[j, 2] - T[j, 0]
    h = np.cross(d, e2)
    D = (e1 * h).sum(1)
    D = np.where(np.abs(D) < 1e-9, np.inf, D)
    s = o - a
    q = np.cross(s, e1)
    u, v, t = (s * h).sum(1) / D, (d * q).sum(1) / D, (e2 * q).sum(1) / D
    hit = np.isfinite(D) & (u >= 0) & (v >= 0) & (u + v <= 1) & (t >= 0) & (t <= 1)
    touch = np.zeros(len(i), bool)
    for x in (o, Q[i]):
        for k in range(3):
            touch |= np.linalg.norm(x - T[j, k], axis=1) < 1e-6
    return int((hit & ~touch).sum())


def test_outlines_match_the_photo(coat):
    for name, px in SEEN.items():
        t = name[-1]
        p = coat.panels["collar" if name.startswith("collar") else f"front_{t}"]
        e = ("lapel_edge", "lapel_notch") if name.startswith("lapel") else (f"end_{t}", "outer")
        P = np.vstack([body.resample(p.V[p.edges[k]], 800) for k in e])
        d = cKDTree(P[:, [0, 2]]).query(frame.front(px))[0]
        assert np.sqrt((d ** 2).mean()) < 2.0 and d.max() < 4.0, (name, d.round(1))


def test_lapel_is_part_of_the_front(coat):
    for t in "RL":
        p = coat.panels[f"front_{t}"]
        assert "roll" not in p.edges and len(p.meta["creases"]["roll"]) > 5
        ring = ["shoulder", "armhole", "side", "hem", "edge", "lapel_edge", "lapel_notch", "neck"]
        for a, b in zip(ring, ring[1:] + ring[:1]):
            assert p.edges[a][-1] == p.edges[b][0], (a, b)


def test_meshes_are_clean_discs(coat):
    for p in coat.panels.values():
        F = p.F
        E = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
        assert len(np.unique(E, axis=0)) == len(E), p.name                       # consistent orientation, no doubled triangle
        u, c = np.unique(np.sort(E, 1), axis=0, return_counts=True)
        assert c.max() <= 2 and len(p.V) - len(u) + len(F) == 1, p.name
        n = np.cross(p.V[F[:, 1]] - p.V[F[:, 0]], p.V[F[:, 2]] - p.V[F[:, 0]])
        assert np.linalg.norm(n, axis=1).min() > 1e-3, p.name
        if p.name.startswith("front") or p.name == "collar" or p.kind == "trim":     # the surface turns, it never folds back sharply
            n = n / np.linalg.norm(n, axis=1)[:, None]
            f = {tuple(e): i % len(F) for i, e in enumerate(E)}
            assert min(n[i] @ n[f[b, a]] for (a, b), i in f.items() if (b, a) in f) > np.cos(np.radians(60)), p.name


def test_collar_is_sewn_on_the_neck(coat):
    s = [x for x in coat.seams if x[4] == "collar"]
    assert len(s) == 4
    for a, ea, b, eb, _ in s:
        A, B = coat.panels[a], coat.panels[b]
        assert np.abs(A.V[A.edges[ea]] - B.V[B.edges[eb]]).max() < 1e-9


def test_no_layer_passes_through_another(coat):
    parts = ["lapel_L", "lapel_R", "front_L", "front_R", "stand", "fall", "yoke", "back_center"]
    parts += [p.name for p in coat.panels.values() if p.kind == "trim" or p.name.startswith("sleeve_top")]
    S = {n: _faces(coat, n) for n in parts}
    bad = {(a, b): _hits(S[a], S[b]) for a in parts for b in parts if a != b}
    bad[("collar", "collar")] = _hits(_faces(coat, "collar"), _faces(coat, "collar"))
    assert not {k: v for k, v in bad.items() if v}


def test_layers_keep_their_distance(coat):
    def gap(a, b):
        V, F = _faces(coat, a)
        P = V[F].mean(1)
        return np.linalg.norm(P - trim.closest(P, *_faces(coat, b), k=20)[0], axis=1)
    for t in "LR":
        g = gap(f"lapel_{t}", f"front_{t}")
        assert 2.9 < np.median(g) < 6.5
        assert gap("fall", f"front_{t}").min() > 4
    assert gap("lapel_R", "front_L").min() > 1.2                                    # tucked under the left front
    assert gap("fall", "stand").min() > 5
    for a, b in (("d_panel", "front_L"), ("pocket", "d_panel"), ("welt_R", "front_R")):
        g = gap(a, b)
        assert g.min() > 1.4 and g.max() < 2.2, (a, b)
    assert gap("flap", "pocket").min() > 1.4                                       # the flap starts above the pocket's top edge
    g = gap("flap", "front_L")
    assert g.min() > 5.0 and g.max() < 5.8                                          # three layers up


def test_lines(coat):
    assert {"stitch", "zip", "snap", "edge"} == {x["kind"] for x in coat.lines}
    for x in coat.lines:
        assert np.isfinite(x["P"]).all() and len(x["P"]) > 1
        assert np.linalg.norm(np.diff(x["P"], axis=0), axis=1).max() < 30, x["name"]


def test_develop_recovers_a_cylinder():
    a, z = np.meshgrid(np.linspace(0, 2, 41), np.linspace(0, 80, 9))
    uv, _, e = trim.develop(np.stack([100 * np.cos(a), 100 * np.sin(a), z], -1))
    assert np.abs(e).max() < 1e-3
    assert abs(np.linalg.norm(uv[0, -1] - uv[0, 0]) - 200) < 0.1
