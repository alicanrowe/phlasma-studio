import numpy as np
from phlasma.render import render_views


def test_sphere_renders_lit_on_ground(tmp_path):
    import trimesh
    s = trimesh.creation.icosphere(2, 0.1)
    items = [{"name": "s", "V": np.asarray(s.vertices), "F": np.asarray(s.faces), "mat": "leather", "color": (0.4, 0.2, 0.1)}]
    (p,) = render_views(items, str(tmp_path), views=["34"], size=(60, 75), spp=4, device="cpu", log=lambda *a, **k: None)
    from PIL import Image
    im = np.asarray(Image.open(p)).astype(int)
    assert im[0, 0].tolist() == [9, 12, 14]          # corner is the site ground colour
    assert im[37, 30].sum() > 40                      # the sphere is lit
