"""Form-first photo gauge and renderer. Synthetic photos only, plus a check of the real ones when they are on this machine."""
import os
import numpy as np
import pytest
from scipy import ndimage as ndi
from phlasma.garment.formfirst import body, frame, photo, show
from phlasma.garment.formfirst.coat import Coat, Panel


@pytest.fixture(scope="module")
def coat():
    return body.build()


def fake_photo(coat, view, cord=True):
    """white ground, dark coat, soft drop shadow to the lower right, a cord under one cuff"""
    m = photo.silhouette(coat, view); r, c = np.mgrid[:1024, :768]
    f = photo.px_to_uz(np.c_[c.ravel(), r.ravel()], view)
    i, j = (photo.Z[0] - f[:, 1]) / photo.STEP, (f[:, 0] - photo.U[0]) / photo.STEP
    a = ndi.map_coordinates(ndi.gaussian_filter(m.astype(float), .8), [i, j], order=1).reshape(1024, 768)
    sh = ndi.shift(ndi.gaussian_filter(a, 4), (4, 4), order=1) * 130
    lum = (255 - sh) * (1 - a) + 35 * a
    if cord:
        u = -270.0 if view == "front" else 270.0
        x, y = photo.uz_to_px(u, 185.0, view)[0]; lum[int(y):int(y) + 45, int(x):int(x) + 6] = 5
    lum[20:100, 50:700] = 0            # shop header
    return np.repeat(np.round(lum)[..., None], 3, 2).astype(np.uint8)


def test_raster_is_watertight_and_every_covered_pixel_has_its_triangle():
    r = np.random.default_rng(0); from scipy.spatial import Delaunay
    P = np.vstack([r.random((400, 2)) * 90 + 5, [[5, 5], [95, 5], [5, 95], [95, 95]]]); F = Delaunay(P).simplices
    X = np.c_[P, 100 + P[:, 0] * .37 + P[:, 1] * .11]
    t, z = show.raster(X, F, 100, 100, chunk=500)
    assert ((t >= 0) == np.isfinite(z)).all() and (t[5:95, 5:95] >= 0).all() and (t >= 0).sum() == 90 * 90
    y, x = np.mgrid[5:95, 5:95] + .5
    assert np.abs(z[5:95, 5:95] - (100 + x * .37 + y * .11)).max() < 1e-3
    pix = np.nonzero(t.ravel() >= 0)[0]; w = show.bary(X, F, t.ravel()[pix], pix, 100)
    assert w.min() > -1e-6 and np.abs((X[F[t.ravel()[pix]], 0] * w).sum(1) - (pix % 100 + .5)).max() < 1e-6


def test_contours_sub_pixel_circle():
    y, x = np.mgrid[:80, :80]; c = photo.contours(np.hypot(x - 40.3, y - 39.6), 21.25)
    assert len(c) == 1 and np.abs(np.hypot(c[0][:, 1] - 40.3, c[0][:, 0] - 39.6) - 21.25).max() < .02
    assert np.linalg.norm(np.diff(c[0], axis=0), axis=1).max() < 1.5            # ordered


@pytest.mark.parametrize("view", ["front", "back"])
def test_coat_against_its_own_picture(coat, view):
    o = photo.outline(view, fake_photo(coat, view)); s = photo.view_score(coat, view, o)
    assert s["iou"] > .993 and s["contour"]["mean"] < .8 and s["contour"]["max"] < 6
    e = [v for k, b in s["edges"].items() if k.startswith("sleeve_") and "inner" not in k for _, v in b]
    assert len(e) > 40 and np.abs(e).max() < 1.5
    u, z = (-267.0 if view == "front" else 267.0), 160.0                       # the cord is not coat
    assert not o["mask"][int((photo.Z[0] - z) / photo.STEP), int((u - photo.U[0]) / photo.STEP)]


def test_edge_error_has_the_right_sign_and_size(coat):
    o = photo.outline("front", fake_photo(coat, "front")); c = Coat(lines=list(coat.lines))
    for p in coat.panels.values():
        V = p.V.copy(); V[:, 0] += 6.0 * np.sign(V[:, 0]) * (np.abs(V[:, 0]) > 150); V[:, 2] -= 0
        c.add(Panel(p.name, V, p.F, p.edges, kind=p.kind, meta=p.meta))
    e = photo.view_score(c, "front", o)["edges"]
    for k in ("body_left", "body_right", "sleeve_left", "sleeve_right"):
        v = [x for z, x in e[k] if z > 40]
        assert v and np.abs(np.array(v) - 6).max() < 1.6, k


def test_landmarks_measure_a_known_shift(coat):
    c = Coat(panels=coat.panels, seams=coat.seams)
    q = frame.front(np.array(photo.LANDMARKS["D_panel"][2], float))
    c.lines = [dict(name="D_panel_edge", kind="edge", P=np.c_[q[:, 0] - 3, np.full(len(q), 130.), q[:, 1] + 2]),
               dict(name="flap_snap", kind="snap", P=np.array([[*frame.front([(474, 555.5)])[0], 0]])[:, [0, 2, 1]])]
    r = photo.landmarks(c)
    assert r["flap_snap"]["err"] < .01 and r["collar_point_R"]["feature"] is None
    assert 1 < r["D_panel"]["err"] <= np.hypot(3, 2) and r["D_panel"]["du"] > 0 and r["D_panel"]["dz"] > 0
    assert r["V_bottom"]["feature"] and r["yoke_V"]["feature"]


def test_render_is_a_clean_picture(coat):
    c = Coat(panels=coat.panels, seams=coat.seams)
    z = np.linspace(200, 480, 30); x = np.full(30, 41.0)
    c.lines = [dict(name="main_zip", kind="zip", P=body.on_front(x, z) + [0, 1, 0])]
    sc = show.Scene(c); im = show.render(sc, 0, height=400); s, W, H = show.size(400)
    assert im.shape == (H, W, 3) and im.dtype == np.uint8
    assert im[:25].max() == 0 and im[:, :10].max() == 0                         # black ground
    px = lambda u, zz: im[int((show.WIN["z1"] - zz) * s), int(u * s + W / 2)].astype(int)
    assert px(-5, 800)[1] > 2 * px(-5, 800)[0]                                  # teal lining in the neck
    a, b = px(-120, 400), im[int((show.WIN["z1"] - 300) * s), int(-41 * s + W / 2) - 3:int(-41 * s + W / 2) + 4].max()
    assert 8 < a.max() < 110 and b > a.max() + 40                               # dark leather, bright zip
    cov = im.max(2) > 4; sil = ndi.zoom(photo.silhouette(c, "front").astype(float), 1, order=0)
    assert abs(cov.sum() / s ** 2 / (sil.sum() * photo.STEP ** 2) - 1) < .03    # no holes, right scale
    fake = fake_photo(coat, "front"); both = show.compose(fake, im, "front")
    assert both.shape == (H, 2 * W, 3) and both[H // 2, 3].min() == 255
    assert show.overlay(fake, c, "front", height=400).shape == (H, W, 3)


@pytest.mark.skipif(not os.path.exists(photo.path("front")), reason="private reference photos are not on this machine")
def test_real_photo_masks():
    for v, inside, outside in (("front", [(380, 250), (376, 370), (600, 790), (350, 160)], [(139, 845), (100, 60), (385, 995), (612, 960)]),
                               ("back", [(380, 190), (160, 760), (600, 795)], [(149, 810), (622, 830), (100, 60)])):
        m = photo.outline(v)["px_mask"]
        assert all(m[y, x] for x, y in inside) and not any(m[y, x] for x, y in outside)
