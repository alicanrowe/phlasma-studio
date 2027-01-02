"""Steerhide relief as one seamless height tile (metres), used by core.render (Cycles bump) and the Warp tracer, so preview
and final show the same hide. Baked because a procedural Voronoi inside a bump costs Cycles about as much as the rest of
the shot. Domed pebbles of ~1.9 mm with soft valleys, grain strength wandering over the hide, 0.6 mm pores.
The sizes are read off the reference photo and set by eye, not measured on a skin."""
from functools import lru_cache

import numpy as np

TILE = 0.20  # m; longer than any fold, so the repeat does not show


def _noise(rng, n, wave):
    """Periodic smooth noise, unit variance; wave = feature size in px."""
    from scipy.ndimage import gaussian_filter
    a = gaussian_filter(rng.standard_normal((n, n)), wave / 2.5, mode="wrap")
    return (a - a.mean()) / a.std()


def _smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


@lru_cache(maxsize=2)
def height(n=1280, cell=0.0019, amp=(0.5e-4, 1.3e-4), pore=0.0006, pore_h=0.06e-4, seed=7):
    """(n,n) float32 heights in metres, periodic both ways."""
    from scipy.ndimage import gaussian_filter
    from scipy.spatial import cKDTree
    rng = np.random.default_rng(seed)
    px = TILE / n
    pts = rng.random((int((TILE / cell) ** 2), 2)) * TILE
    for _ in range(2):  # relax a little: real pebbles are more even than random points, less than a honeycomb
        t = cKDTree(pts, boxsize=TILE)
        d, j = t.query(pts, k=5)
        v = pts[:, None] - pts[j[:, 1:]]
        v -= TILE * np.round(v / TILE)
        pts = (pts + 0.25 * (v / d[:, 1:, None] * np.maximum(cell - d[:, 1:, None], 0)).sum(1)) % TILE
    g = (np.arange(n) + 0.5) * px
    q = np.stack(np.meshgrid(g, g), -1)
    q += 0.10 * cell * np.stack([_noise(rng, n, cell / px * 0.8) for _ in range(2)], -1)
    d, _ = cKDTree(pts, boxsize=TILE).query(q.reshape(-1, 2) % TILE, k=2, workers=-1)
    peb = np.sqrt(_smooth((d[:, 1] - d[:, 0]).reshape(n, n) / (0.95 * cell)) + 0.02)  # domes, so valleys are soft folds, not cracks
    peb = gaussian_filter(peb, 0.10 * cell / px, mode="wrap")
    peb = (peb - peb.min()) / (peb.max() - peb.min())
    a = amp[0] + (amp[1] - amp[0]) * _smooth(0.5 + 0.35 * _noise(rng, n, 0.03 / px))
    return (peb * a + pore_h * _noise(rng, n, pore / px)).astype(np.float32)
