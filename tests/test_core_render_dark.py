"""style="dark_product" / mat="steerhide": shared rig and hide, uv grain, legibility numbers. Cycles parts need bpy."""
import numpy as np
import pytest

from phlasma.render import rig
from phlasma.render.grain import TILE, height
from phlasma.render.measure import legibility
from phlasma.render.post import AGX, agx, lin_to_srgb
from phlasma.render.scene import QUIET, Scene, restyle

QUIETLY = {"log": lambda *a, **k: None, "device": "cpu"}


def _items(uv=False):
    import trimesh
    s = trimesh.creation.icosphere(3, 0.1)
    V, F = np.asarray(s.vertices), np.asarray(s.faces)
    hide = {"name": "garment_main", "V": V, "F": F, "mat": "leather", "color": (0.0144,) * 3, "thick": 0.0013, "subsurf": 1}
    if uv:
        hide["uv"] = V[F][..., [0, 2]]  # per face corner
    return [hide, {"name": "mannequin", "V": V * 0.5 + [0, 0, 0.14], "F": F, "mat": "mannequin", "color": (0.3, 0.3, 0.31), "frame": False}]


def test_grain_tile_is_seamless_and_real_scale():
    H = height()
    step = np.abs(np.diff(H, axis=1)).mean()
    assert np.abs(H[:, 0] - H[:, -1]).mean() < 1.3 * step and np.abs(H[0] - H[-1]).mean() < 1.3 * step
    assert 0.5e-4 < np.ptp(H) < 2.5e-4
    P = np.abs(np.fft.rfft2(H - H.mean())) ** 2
    f = np.hypot(np.fft.fftfreq(len(H))[:, None], np.fft.rfftfreq(len(H))[None]) * len(H) / TILE
    band = np.histogram(f, np.arange(100, 900, 50), weights=P)[0]
    assert 250 <= 100 + 50 * band.argmax() <= 550  # pebbles of roughly 2 to 4 mm carry the relief


def test_rig_radiance_does_not_depend_on_subject_size_and_old_rig_is_kept():
    d = np.array([0.0, 1.0, 0.0])
    a, b = rig((0, 0, 1), 0.2, d, "dark_product"), rig((0, 0, 1), 2.0, d, "dark_product")
    assert len(a) == 12 and all(np.allclose(x["rgb"], y["rgb"]) for x, y in zip(a, b))
    for L in a:  # every light faces the subject
        assert np.dot(np.cross(L["hu"], L["hv"]), np.array([0, 0, 1]) - L["center"]) > 0
    assert len(rig((0, 0, 1), 1.0, d)) == 4


def test_restyle_leaves_input_alone():
    it = _items()
    out = restyle(it, "dark_product", {"leather": "steerhide"})
    assert it[0]["mat"] == "leather" and "rim_color" not in it[0]
    assert out[0]["mat"] == "steerhide" and out[0]["rim_color"][0] > 1.5 * out[0]["color"][0]
    assert out[1]["mat"] == "form" and out[1]["color"] == QUIET


def test_agx_curve_goes_through_the_measured_points():
    y = lin_to_srgb(agx(np.repeat(0.18 * 2.0 ** np.arange(-10, 7)[:, None], 3, 1)))
    assert np.allclose(y[:, 0], AGX, atol=1e-6)


@pytest.mark.parametrize("corner", (False, True))
def test_scene_grain_coordinates(corner):
    sc = Scene()
    it = restyle(_items(uv=True), "dark_product", {"leather": "steerhide"})[0]
    if not corner:
        it["uv"] = it["V"][:, [0, 2]]
    sc.add_item(it)
    S = sc.finalize()
    assert len(S["T"]) == len(S["P"])
    T, P = S["T"][S["F"]][: 2 * len(it["F"])], S["P"][S["F"]][: 2 * len(it["F"])]
    assert np.abs(T[..., 0] - P[..., 0]).max() < 0.0014 and np.abs(T[..., 1] - P[..., 2]).max() < 0.0014


def test_legibility_numbers(tmp_path):
    from PIL import Image
    im, m = np.zeros((60, 60, 3), np.uint8), np.zeros((60, 60, 4), np.uint8)
    im[10:50, 10:50], m[10:50, 10:50] = 60, (255, 0, 0, 255)
    im[10:50, 40:50] = 2  # a side that sinks into the ground
    Image.fromarray(im).save(tmp_path / "a.png"); Image.fromarray(m).save(tmp_path / "m.png")
    r = legibility(str(tmp_path / "a.png"), str(tmp_path / "m.png"))
    assert r["rim_L_p5"] < 2 and 0.2 < r["rim_share_below_L5"] < 0.5 and r["clipped"] == 0
    assert abs(r["hide_Y_median"] - 0.0452) < 0.001


def test_warp_preview_reads_on_black(tmp_path):
    from PIL import Image
    from phlasma.render import render_views
    (p,) = render_views(_items(True), str(tmp_path), views=["front"], size=(60, 75), spp=4, style="dark_product",
                        mats={"leather": "steerhide"}, height=0.3, **QUIETLY)
    im = np.asarray(Image.open(p)).astype(int)
    assert im[0, 0].tolist() == [0, 0, 0] and im[37, 30].sum() > 40


def test_cycles_dark_product(tmp_path):
    pytest.importorskip("bpy")
    from PIL import Image
    from phlasma.core.render import render_views
    (p,) = render_views(_items(True), str(tmp_path), views=["front"], size=(120, 150), samples=8, style="dark_product",
                        mats={"leather": "steerhide"}, height=0.3, mask=True, **QUIETLY)
    assert np.asarray(Image.open(p))[0, 0].tolist() == [0, 0, 0]
    r = legibility(p, p[:-4] + "_mask.png")
    assert r["rim_L_p5"] > 8 and r["clipped"] < 1e-3 and r["hide_Y_median"] > r["mannequin_Y_median"]
    with pytest.raises(ValueError):
        render_views(_items(), str(tmp_path), style="nope")
