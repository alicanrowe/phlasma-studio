"""Does a dark garment read on a black ground? Numbers from a render and its mask (core.render mask=True). numpy/scipy only.

  legibility("view_front.png", "view_front_mask.png") -> dict
Luminance is display-linear (what the screen emits, 0..1); L* is CIE lightness, where 2-3 is about a just visible step.
"""
import numpy as np

from .post import srgb_to_lin

LUM = np.array([0.2126, 0.7152, 0.0722])


def lstar(Y):
    Y = np.asarray(Y, float)
    return np.where(Y > 0.008856, 116 * np.cbrt(Y) - 16, 903.3 * Y)


def _load(p):
    from PIL import Image
    return np.asarray(Image.open(p).convert("RGBA"), float) / 255.0


def legibility(image, mask, band=3, ground=0.0):
    """band: width in px of the strip inside the outline that is taken as the rim."""
    from scipy.ndimage import binary_erosion, distance_transform_edt, gaussian_filter, uniform_filter
    im, m = _load(image)[..., :3], _load(mask)
    Y = srgb_to_lin(im) @ LUM
    hide = (m[..., 0] > 0.99) & (m[..., 3] > 0.99)
    out = m[..., 3] < 0.01
    out_d = distance_transform_edt(~out)
    rim = hide & (out_d <= band + 1.5)  # the first 1.5 px are the anti-aliased edge itself
    edge = rim & (out_d <= 2.5)
    w = uniform_filter(rim.astype(float), 2 * band + 1)
    loc = uniform_filter(np.where(rim, Y, 0.0), 2 * band + 1) / np.maximum(w, 1e-9)
    R = loc[edge]
    core = binary_erosion(hide, iterations=4)
    lo = gaussian_filter(Y, 3.0)
    grain = (Y - gaussian_filter(Y, 1.5))[core] / np.maximum(lo[core], 1e-4)
    clip = (im >= 254.5 / 255).any(-1)
    metal, body = m[..., 1] > 0.99, (m[..., 2] > 0.99)
    q = lambda a, p: float(np.percentile(a, p)) if a.size else float("nan")
    return {"rim_L_p5": round(float(lstar(q(R, 5)) - lstar(ground)), 2), "rim_L_median": round(float(lstar(q(R, 50))), 2),
            "rim_Y_p5": round(q(R, 5), 5), "rim_ratio_p5": round((q(R, 5) + 0.05) / (ground + 0.05), 3),
            "rim_share_below_L5": round(float((lstar(R) < 5).mean()) if R.size else float("nan"), 4),
            "hide_Y_median": round(q(Y[hide], 50), 5), "hide_Y_p5_p95": [round(q(Y[hide], 5), 5), round(q(Y[hide], 95), 5)],
            "mannequin_Y_median": round(q(Y[body], 50), 5), "metal_Y_median": round(q(Y[metal], 50), 5),
            "clipped": round(float(clip[~out].mean()), 6), "clipped_metal": round(float(clip[metal].mean()) if metal.any() else 0.0, 6),
            "grain_rms": round(float(np.sqrt(np.mean(np.clip(grain, -2, 2) ** 2))), 4)}
