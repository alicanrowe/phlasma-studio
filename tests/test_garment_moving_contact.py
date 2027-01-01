"""Contact found again as pieces move (job key `cover`), and the body grid cache. Invented sheets and a box body."""
import numpy as np
import pytest

from phlasma.garment import pattern

QUIET = dict(log=lambda *a, **k: None)


def rect(name, w, h):
    return dict(name=name, base="front", side="L", points=[[0, 0, 0], [w, 0, 0], [w, h, 0], [0, h, 0]])


def scene(place):
    import trimesh
    from phlasma.garment.sim_xpbd import Cloth
    G = pattern.build(dict(patterns=[rect("coat", 120, 120), rect("leaf", 80, 80)], seams=[]), h=0.02, **QUIET)
    X = np.vstack([place(m["name"], m["uv"]) for m in G["meshes"]])
    uv, tris = np.vstack([m["uv"] for m in G["meshes"]]), np.vstack([m["tris"] + m["offset"] for m in G["meshes"]])
    pid = np.repeat([0, 1], [len(m["uv"]) for m in G["meshes"]])
    b = trimesh.creation.box(extents=(.4, .1, .6)).subdivide().subdivide().subdivide()
    return G, X, Cloth(X, uv, tris, pid, np.zeros((0, 2), int), np.array(b.vertices), np.array(b.faces), device="cpu", **QUIET)


def test_a_leaf_that_has_sunk_in_is_brought_out_again():
    pytest.importorskip("warp")
    from phlasma.garment.layer_contact import LayerContact
    at = lambda y: lambda n, uv: np.c_[uv[:, 0] - .06, np.full(len(uv), y[n]), uv[:, 1]]  # noqa: E731
    for use in (False, True):
        G, X, cl = scene(at({"coat": .110, "leaf": .102}))                  # the leaf starts 8 mm under the coat
        lc = LayerContact(cl, G["meshes"], [dict(over=["leaf"], under=["coat"])], every=8)
        assert lc.wrong_side() == 1.0
        cl.order = lc if use else None
        for _ in range(10):
            cl.step(1 / 480, 4, g=0.0)
        assert (lc.wrong_side() == 0) == use
        if use:
            assert np.isfinite(cl.positions()).all()


def test_pairs_are_found_after_the_leaf_has_moved():
    pytest.importorskip("warp")
    from phlasma.garment.layer_contact import LayerContact
    far = lambda n, uv: np.c_[uv[:, 0] - .06, np.full(len(uv), .104 if n == "coat" else .110), uv[:, 1] + (0 if n == "coat" else .3)]  # noqa: E731
    G, X, cl = scene(far)
    lc = LayerContact(cl, G["meshes"], [dict(over=["leaf"], under=["coat"])])
    lc.match()
    assert lc.n == 0
    i = len(G["meshes"][0]["uv"])
    X[i:, 2] -= .3
    cl.x.assign(X.astype(np.float32))
    lc.match()
    inside = (G["meshes"][0]["uv"] < .0799).all(1).sum()
    assert lc.n >= 0.8 * inside
    with pytest.raises(ValueError):
        LayerContact(cl, G["meshes"], [dict(over=["leaf"], under=["nope"])])


def test_body_grid_cache_is_moved_in_whole(tmp_path):
    import trimesh
    from phlasma.garment import body_mesh
    b = trimesh.creation.box(extents=(.4, .3, 1.6))
    b.apply_translation((0, 0, .9))
    f = tmp_path / "b.npz"
    np.savez(f, V=b.vertices, F=b.faces, joint_names=np.array(["head"]), joint_pos=np.array([[0., 0., 170.]]))
    a = body_mesh.Body(str(f))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["b.npz", f"b_sdf{body_mesh.PITCH}.npz"]      # no temporary file left
    assert np.array_equal(body_mesh.Body(str(f)).g, a.g)
