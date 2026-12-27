"""phlasma cad pour_fill and mold_fea: closed-form cases for the shortest-path Bingham fill, the sealed-air test, the brick element and the bolt count."""
import numpy as np
import pytest

from phlasma.cad import mold_fea as FE
from phlasma.cad import moldcheck as MC
from phlasma.cad import pour_fill as PF
from phlasma.cad import rheology as R


def slot(nx, ny, nz, res=2.0):
    """a flat slot ny voxels thick between two walls, nx long, nz high, in a solid block open at the top"""
    solid = np.ones((nz + 4, ny + 4, nx + 4), bool)
    solid[2:, 2:2 + ny, 2:2 + nx] = False
    cast = ~solid
    cast[2 + nz:] = False
    w = PF.local_gap(cast, solid, res)
    return PF.Cavity(cast, w, [0, 0, 0], res), w[cast], cast


def test_local_gap_is_never_over_and_at_most_one_voxel_under():
    for ny in (9, 10):
        _, w, _ = slot(60, ny, 40)
        mid = np.median(w)
        assert 2.0 * ny - 2.0 <= mid <= 2.0 * ny


def test_slot_matches_the_plug_formula():
    # one corner fed at the top: along the top row the level drops by 2 k L / w, the same balance as rheology.gap_fill
    cav, w, _ = slot(100, 9, 30)
    z = cav.xyz[:, 2]
    top = np.nonzero(cav.ijk[:, 0] == cav.ijk[:, 0].max())[0]
    src = top[cav.xyz[top, 0] < cav.xyz[:, 0].min() + 1]
    T, _ = cav.solve(src)
    far = top[np.argmax(cav.xyz[top, 0])]
    L = cav.xyz[far, 0] - cav.xyz[src[0], 0]
    k = 3.0
    ref = R.gap_fill(k / 1000 * 2200 * R.G, 2200, float(np.median(w)), L, 50.0)["level_drop_mm"]
    assert abs(k * T[far] / ref - 1) < 0.02
    assert z.max() == z[far]


def test_capacity_respects_the_level_along_the_path():
    # head above the top row is 40 mm: the far top corner governs and k_max = 40 w / (2 L)
    cav, w, _ = slot(100, 9, 30)
    top = np.nonzero(cav.ijk[:, 0] == cav.ijk[:, 0].max())[0]
    src = top[cav.xyz[top, 0] < cav.xyz[:, 0].min() + 1]
    H = float(cav.xyz[top[0], 2]) + 40.0
    k, where = cav.capacity(src, np.ones(cav.n, bool), H, tol=0.005)
    L = np.ptp(cav.xyz[top, 0])
    assert abs(k / (40.0 * float(np.median(w)) / (2 * L)) - 1) < 0.03
    assert cav.reached(src, 0.98 * k, H).all() and not cav.reached(src, 1.05 * k, H).all()


def disc_floor():
    """a round floor gap 18 mm high under a core, open to an 18 mm ring wall all round (the K floor in small)"""
    res, n = 2.0, 121
    y, x = np.mgrid[:n, :n] - n // 2
    r = np.hypot(x, y) * res
    solid = np.ones((60, n, n), bool)
    solid[2:11] &= ~(r < 112)[None]
    solid[11:] &= ~((r < 112) & (r > 94))[None]
    cast = ~solid
    cast[58:] = False
    cav = PF.Cavity(cast, PF.local_gap(cast, solid, res), [-n * res / 2, -n * res / 2, 0], res)
    top = np.nonzero(cav.ijk[:, 0] == 57)[0]
    return cav, cast, top


@pytest.mark.parametrize("one_side", [False, True])
def test_even_feed_seals_the_floor_and_one_sided_feed_does_not(one_side):
    cav, cast, top = disc_floor()
    a = np.degrees(np.arctan2(cav.xyz[top, 1], cav.xyz[top, 0]))
    src = top[np.abs(a) < 10] if one_side else top
    wet = PF._wetted(cav, cast, src)
    mask, _ = cav.sealed(cav.running(wet, 4.0), top)
    cm3 = mask.sum() * cav.res ** 3 / 1000
    assert cm3 < 1.0 if one_side else cm3 > 20.0


def test_a_water_like_mix_seals_nothing():
    cav, cast, top = disc_floor()
    mask, _ = cav.sealed(cav.running(PF._wetted(cav, cast, top), 1e-3), top)
    assert mask.sum() * cav.res ** 3 / 1000 < 1.0


def test_brick_plate_against_roark():
    # clamped square plate, a = 100, t = 5, p = 0.01 MPa, E = 1500, nu = 0.3: Roark 8th ed. Table 11.4 case 8, a/b = 1: y = 0.0138 p a^4 / (E t^3)
    n, h, t = 40, 2.5, 2
    occ = np.ones((n, n, t), bool)
    X = np.stack(np.meshgrid(*[np.arange(q + 1) for q in occ.shape], indexing="ij"), -1).reshape(-1, 3)
    fixed = (X[:, 0] == 0) | (X[:, 0] == n) | (X[:, 1] == 0) | (X[:, 1] == n)
    f = np.zeros((len(X), 3))
    f[X[:, 2] == t, 2] = 0.01 * h * h
    u, _, _ = FE.solve_voxels(occ, h, 1500.0, 0.3, f, fixed)
    assert abs(np.abs(u[:, 2]).max() / (0.0138 * 0.01 * 100 ** 4 / (1500 * 5.0 ** 3)) - 1) < 0.06      # shear adds about 3 % at t/a = 1/20


def test_unheld_piece_is_an_error():
    occ = np.ones((3, 3, 3), bool)
    with pytest.raises(ValueError):
        FE.solve_voxels(occ, 1.0, 1500.0, 0.3, np.zeros((64, 3)), np.zeros(64, bool))


def test_bolt_holes_and_bracing():
    trimesh = pytest.importorskip("trimesh")
    mf = pytest.importorskip("manifold3d")
    b = mf.Manifold.cube([40, 40, 8])
    for x in (10, 30):
        b = b - mf.Manifold.cylinder(20, 3.55, 3.55, 32).translate([x, 20, -5])
    o = b.to_mesh()
    m = trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3], np.asarray(o.tri_verts))
    assert MC.bolt_holes(m) == 2 and MC.bolt_holes(trimesh.creation.box([1, 1, 1])) == 0
    a = trimesh.creation.box([20, 20, 20])
    n = trimesh.creation.box([20, 20, 20]); n.apply_translation([20, 0, 0])
    into, away = MC.bracing(a, [100, 0, 0], [n]), MC.bracing(a, [-100, 0, 0], [n])
    assert abs(into["bearing_mpa"] - 0.25) < 0.02 and away["area_mm2"] == 0
