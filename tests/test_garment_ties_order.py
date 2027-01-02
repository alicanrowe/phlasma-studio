"""Zip ties and stated layer order of the drape job, on invented rectangles."""
import numpy as np
import pytest

from phlasma.cad.mesh2d import mesh_ring
from phlasma.garment import pattern

QUIET = dict(log=lambda *a, **k: None)


def rect(name, x0, w, h, **k):
    return dict(name=name, base="front", points=[[x0, 0, 0], [x0 + w, 0, 0], [x0 + w, h, 0], [x0, h, 0]], **k)


def test_extra_points_become_vertices():
    B = np.array([[0, 0], [.1, 0], [.2, 0], [.2, .1], [.2, .2], [.1, .2], [0, .2], [0, .1]])
    Q = np.array([[.05, .07], [.061, .083]])
    V, F = mesh_ring(B, .05, Q)
    assert np.allclose(V[:8], B) and all(np.linalg.norm(V - q, axis=1).min() < 1e-12 for q in Q)
    e = V[F]
    a = 0.5 * np.abs((e[:, 1, 0] - e[:, 0, 0]) * (e[:, 2, 1] - e[:, 0, 1]) - (e[:, 1, 1] - e[:, 0, 1]) * (e[:, 2, 0] - e[:, 0, 0]))
    assert a.sum() == pytest.approx(.04)
    assert all(np.array_equal(x, y) for x, y in zip(mesh_ring(B, .05), mesh_ring(B, .05, [])))


def tied(pts):
    return dict(patterns=[rect("a", 0, 100, 300), rect("b", 200, 150, 300)], seams=[], ties=[dict(a=0, la=1, a0=0.2, a1=0.9, b=1, pts=pts)])


def test_tie_pairs_an_edge_with_an_inside_line():
    G = pattern.build(tied([[240, 60], [250, 270]]), h=0.02, **QUIET)
    V = np.vstack([m["uv"] for m in G["meshes"]]) * 1000
    A, B = V[G["pairs"][:, 0]], V[G["pairs"][:, 1]]
    assert len(A) == G["seam_report"][-1]["na"] >= 10
    assert np.allclose(A[:, 0], 100) and A[0, 1] == pytest.approx(60, abs=.01) and A[-1, 1] == pytest.approx(270, abs=.01)
    assert np.allclose(B[:, 1], A[:, 1]) and np.allclose(B[:, 0], 240 + 10 * (B[:, 1] - 60) / 210)


def test_tie_line_outside_the_piece_is_refused():
    with pytest.raises(ValueError):
        pattern.build(tied([[400, 60], [400, 270]]), h=0.02, **QUIET)


@pytest.mark.parametrize("both", [False, True])
def test_swapped_sheets_are_put_back_in_order(both):
    pytest.importorskip("warp")
    import trimesh
    from phlasma.garment.layer_order import LayerOrder
    from phlasma.garment.sim_xpbd import Cloth
    G = pattern.build(dict(patterns=[rect("under", 0, 120, 120, side="L"), rect("over", 0, 120, 120, side="L")], seams=[]), h=0.02, **QUIET)
    lift = {"under": 0.102, "over": 0.110}
    place = lambda z: np.vstack([np.c_[m["uv"][:, 0] - .06, np.full(len(m["uv"]), z[m["name"]]), m["uv"][:, 1]] for m in G["meshes"]])  # noqa: E731
    X = place(lift)                                                         # upright sheets in front of a box, y is outwards
    uv, tris = np.vstack([m["uv"] for m in G["meshes"]]), np.vstack([m["tris"] + m["offset"] for m in G["meshes"]])
    pid = np.repeat([0, 1], [len(m["uv"]) for m in G["meshes"]])
    body = trimesh.creation.box(extents=(.4, .1, .6))
    cl = Cloth(X, uv, tris, pid, np.zeros((0, 2), int), np.array(body.vertices), np.array(body.faces), device="cpu", **QUIET)
    cl.order = LayerOrder(cl, G["meshes"], [["under", "over"]], X, both=both)
    assert cl.order.n == (2 if both else 1) * len(G["meshes"][0]["uv"]) and cl.order.wrong_side() == 0
    swapped = place({"under": 0.110, "over": 0.102}).astype(np.float32)
    for use in (False, True):
        cl.x.assign(swapped), cl.xp.assign(swapped), cl.v.zero_()
        keep, cl.order = cl.order, cl.order if use else None
        for _ in range(10):
            cl.step(1 / 480, 4, g=0.0)
        cl.order = keep
        assert (cl.order.wrong_side() == 0) == use
    cl.x.assign(swapped)
    for _ in range(50):
        cl.order.project()
    m = 1 / cl.w.numpy()[:, None]
    assert np.abs(((cl.positions() - swapped) * m).sum(0) / m.sum()).max() < 1e-6     # sorting the layers does not move the garment as a whole
    with pytest.raises(ValueError):
        LayerOrder(cl, G["meshes"], [["under", "nope"]], X)


def test_a_strap_held_at_two_points_can_be_longer_than_its_span():
    pytest.importorskip("warp")
    from phlasma.garment.drape import glue_pairs
    strap = rect("strap", 20, 100, 20, layer=2, glue_at=[dict(p=[20, 10], r=12), dict(p=[120, 10], r=12, pull=[-10, 0])], glue_to=["host"])
    G = pattern.build(dict(patterns=[rect("host", 0, 200, 60), strap], seams=[]), h=0.01, **QUIET)
    uv = np.vstack([m["uv"] for m in G["meshes"]]) * 1000
    pid = np.repeat([0, 1], [len(m["uv"]) for m in G["meshes"]])
    q = glue_pairs(G, np.c_[uv, 0 * uv[:, 0]] / 1000, pid, lambda *a, **k: None)
    q = q[pid[q[:, 0]] == 1]                                                # the host has no seam here either, so it is glued back; not the point
    a, b = uv[q[:, 0]], uv[q[:, 1]]
    left = a[:, 0] < 70
    assert left.any() and (~left).any() and (pid[q[:, 1]] == 0).all()
    assert ((a[:, 0] < 33) | (a[:, 0] > 107)).all()                         # the middle is free
    assert np.abs((b - a)[left]).max() < 8 and np.abs((b - a)[~left] - [-10, 0]).max() < 8


def test_a_patch_held_only_inside_outlines_is_free_between_them():
    pytest.importorskip("warp")
    from phlasma.garment.drape import glue_pairs
    box = lambda a, b: [[a, -1], [b, -1], [b, 21], [a, 21]]
    strap = rect("strap", 20, 100, 20, layer=1, glue_in=[box(19, 27), box(96, 121)], glue_to=["host"])
    G = pattern.build(dict(patterns=[rect("host", 0, 200, 60), strap], seams=[]), h=0.01, **QUIET)
    uv = np.vstack([m["uv"] for m in G["meshes"]]) * 1000
    pid = np.repeat([0, 1], [len(m["uv"]) for m in G["meshes"]]); X = np.c_[uv, 0 * uv[:, 0]] / 1000
    q = glue_pairs(G, X, pid, lambda *a, **k: None); q = q[pid[q[:, 0]] == 1]; x = uv[pid == 1, 0]
    assert len(q) == ((x < 27) | (x > 96)).sum() > 5                         # every vertex inside is held, none outside
    assert ((uv[q[:, 0], 0] < 27) | (uv[q[:, 0], 0] > 96)).all()
    G["meshes"][1]["piece"].spec["glue_in"] = [box(300, 310)]
    with pytest.raises(ValueError, match="glue_in"):
        glue_pairs(G, X, pid, lambda *a, **k: None)
