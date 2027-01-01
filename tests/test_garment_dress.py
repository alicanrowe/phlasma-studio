import numpy as np
import pytest
from phlasma.garment import dress, pattern


def rect(name, base, x0, y0, x1, y1, **k):
    return dict(name=name, base=base, side="L", points=[[x0, y0, 0], [x1, y0, 0], [x1, y1, 0], [x0, y1, 0]], **k)


@pytest.fixture(scope="module")
def dressed():
    """a flat 300 x 400 mm front with a 90 x 90 mm pocket on it, facing +Y in front of a body plane"""
    job = dict(patterns=[rect("front_L", "front_main", 0, 0, 300, 400), rect("pocket_L", "pocket", 100, 100, 190, 190, layer=1)], seams=[],
               hardware=[dict(kind="zip", piece="front_main", side="L", pts=[[145, 20], [145, 380]]),
                         dict(kind="snap", piece="front_main", side="L", pts=[[120, 150]])],
               lines=[dict(piece="front_main", side="L", pts=[[200, 300], [260, 300], [420, 300]], rows=[0.0])])
    G = pattern.build(job, h=0.012, log=lambda *a, **k: None)
    G["pairs"] = np.zeros((0, 2), int)
    X = np.vstack([np.c_[M["uv"][:, 0], np.full(len(M["uv"]), 0.1), M["uv"][:, 1]] for M in G["meshes"]])
    tris = np.vstack([M["tris"] + M["offset"] for M in G["meshes"]])
    pid = np.concatenate([np.full(len(M["uv"]), i) for i, M in enumerate(G["meshes"])])
    g = np.linspace(-0.1, 0.5, 30)
    body = np.array([[x, 0.0, z] for x in g for z in g])
    items, _ = dress.dress(job, G, X, tris, pid, 0.0013, body, (0.01,) * 3, "leather", stitch=(0, 0.1, 0.1))
    return {it["name"]: np.asarray(it["V"]) for it in items}


def test_zip_stops_where_the_pocket_covers_it(dressed):
    z = next(v for k, v in dressed.items() if k.startswith("zip") and k.endswith("teeth"))[:, 2]
    assert z.min() > 0.188 and z.max() > 0.37


def test_snap_sits_on_the_pocket_not_under_it(dressed):
    s = next(v for k, v in dressed.items() if k.startswith("snap"))
    assert s[:, 1].max() > 0.1 + 2 * 0.0013 + 0.001


def test_lines_past_the_cut_edge_are_clipped(dressed):
    s = next(v for k, v in dressed.items() if k.startswith("lstitch"))
    assert s[:, 0].max() < 0.302


def test_can_dress():
    assert dress.can_dress({"hardware": [1]}) and not dress.can_dress({"belts": [1]})
