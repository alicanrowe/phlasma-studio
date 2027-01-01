"""Denoise, tone map, composite on the site ground colour. numpy/scipy only."""
import numpy as np

GROUND_HEX = "#090c0e"


def srgb_to_lin(c):
    c = np.asarray(c, float)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def hex_rgb(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)])


def atrous(rgb, albedo, normal, depth, alpha, iters=5, s_c=0.6, s_n=0.25, s_z=0.02, s_a=None):
    """Edge-avoiding a-trous wavelet on demodulated radiance (radiance / albedo), guided by albedo, normal, depth."""
    from scipy.ndimage import convolve
    eps = 0.02
    illum = rgb / np.maximum(albedo, eps)
    nrm = normal / np.maximum(np.linalg.norm(normal, axis=2, keepdims=True), 1e-6)
    zs = depth / max(float(depth[alpha > 0.5].mean()) if (alpha > 0.5).any() else 1.0, 1e-6)
    k1 = np.array([1, 4, 6, 4, 1], float) / 16.0
    cur = illum.copy()
    H, W, _ = cur.shape
    for it in range(iters):
        step = 2 ** it
        num = np.zeros_like(cur); den = np.zeros((H, W, 1))
        lum = cur @ np.array([0.2126, 0.7152, 0.0722])
        sig_c = s_c * (1.0 + 0.0 * it)
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                oy, ox = dy * step, dx * step
                sh = lambda a: np.roll(np.roll(a, oy, 0), ox, 1)
                w = k1[dy + 2] * k1[dx + 2]
                dl = np.abs(sh(lum) - lum) / (sig_c * (lum + 0.05) ** 0.5 + 1e-3)
                dn = np.maximum(0.0, 1.0 - np.sum(sh(nrm) * nrm, axis=2)) / s_n ** 2 * 0.05
                dz = np.abs(sh(zs) - zs) / s_z
                wt = w * np.exp(-(dl ** 2 + dn * 4.0 + dz ** 2))
                if s_a:        # stop at paint edges: a saturated colour next to a grey one must not trade highlights with it
                    wt = wt * np.exp(-np.sum((sh(albedo) - albedo) ** 2, axis=2) / s_a ** 2)
                wt = wt[..., None]
                num += sh(cur) * wt; den += wt
        cur = num / np.maximum(den, 1e-8)
    return cur * np.maximum(albedo, eps)


def tonemap(x, exposure=1.0, contrast=1.0):
    """ACES (Narkowicz fit) with a slight contrast lift. Scene-linear in, display-linear out."""
    x = np.maximum(x * exposure, 0)
    a, b, c, d, e = 2.51, 0.03, 2.43, 0.59, 0.14
    y = np.clip((x * (a * x + b)) / (x * (c * x + d) + e), 0, 1)
    if contrast != 1.0:
        y = np.clip(0.5 + (y - 0.5) * contrast, 0, 1) if False else y ** contrast
    return y


# display values Blender 5.3.1 gives grey at 0.18 * 2^ev, ev = -10 .. 6 (measured through bpy, 1 Jan 2027)
AGX = (0.0, 0.0002, 0.0016, 0.0059, 0.0163, 0.0402, 0.0805, 0.1357, 0.2126, 0.3204, 0.4613, 0.6055, 0.7242, 0.8162, 0.8863,
       0.9404, 0.9824)


def agx(x, exposure=1.0):
    """Blender's "AgX - Base Contrast" grey curve, applied per channel: matches core.render on near-neutral black goods
    (no gamut inset, so saturated brights keep more colour). Scene-linear in, display-linear out."""
    ev = np.log2(np.maximum(x * exposure, 1e-9) / 0.18)
    return srgb_to_lin(np.interp(ev, np.arange(-10, 7), AGX))


def finish(res, exposure=1.0, denoise=True, ground=GROUND_HEX, contrast=1.0, iters=5, albedo_edge=None, tone="aces"):
    rgb = res["rgb"]
    if denoise:
        rgb = atrous(rgb, res["albedo"], res["normal"], res["depth"], res["alpha"], iters=iters, s_a=albedo_edge)
    disp = agx(rgb, exposure) if tone == "agx" else tonemap(rgb, exposure, contrast)
    a = np.clip(res["alpha"], 0, 1)[..., None]
    g = hex_rgb(ground)
    # radiance is premultiplied by coverage already (misses are black), so composite = disp + (1-a)*ground, in display space
    out = lin_to_srgb(disp) + (1 - a) * g
    rgba = np.concatenate([lin_to_srgb(disp) / np.maximum(a, 1e-6) * (a > 0), a], axis=2) if False else None
    return (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8), a[..., 0]


def edge_strength(res, n_deg=28.0, z_rel=0.012):
    """Seam / crease / silhouette mask 0..1 from the AOVs: object-id change (a seam where parts meet), normal angle
    above n_deg (a crease), relative depth jump (a silhouette against a farther surface)."""
    from scipy.ndimage import gaussian_filter
    ids, a = res["id"], res["alpha"] > 0.5
    nrm = res["normal"] / np.maximum(np.linalg.norm(res["normal"], axis=2, keepdims=True), 1e-6)
    z = res["depth"]
    E = np.zeros(ids.shape, bool)
    cn = np.cos(np.radians(n_deg))
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        sh = lambda x: np.roll(np.roll(x, dy, 0), dx, 1)
        both = a & sh(a)
        E |= both & (ids != sh(ids))
        E |= both & (np.sum(nrm * sh(nrm), axis=2) < cn)
        E |= both & (np.abs(z - sh(z)) > z_rel * np.maximum(z, 1e-6))
        E |= a != sh(a)
    E[:2, :] = E[-2:, :] = False  # np.roll wraps: without this, lines from the far edge land on the frame border
    E[:, :2] = E[:, -2:] = False
    m = np.clip(gaussian_filter(E.astype(float), 0.7) * 1.6, 0, 1)
    m[:2, :] = m[-2:, :] = 0.0
    m[:, :2] = m[:, -2:] = 0.0
    return m


def draw_lines(img_u8, res, color="#05070a", opacity=0.85, width=1.0, **kw):
    """Darken the composited image along the edge mask."""
    from scipy.ndimage import gaussian_filter
    m = edge_strength(res, **kw)
    if width > 1.0:
        m = np.clip(gaussian_filter(m, width * 0.5) * (1.0 + 0.8 * width), 0, 1)
    c = hex_rgb(color) * 255
    out = img_u8.astype(float) * (1 - opacity * m[..., None]) + c * opacity * m[..., None]
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def fade_floor(img_u8, res, fade, height_px=None):
    """Fade the floor (highest object id) to black with distance from the nearest non-floor pixel, so the ground reads
    pure black and only the shadow pool under the parts stays. fade = fraction of the subject height (K uses 0.18)."""
    from scipy.ndimage import distance_transform_edt
    ids = res["id"]
    hit = res["alpha"] > 0.5
    fl = hit & (ids == ids[hit].max())
    if not fl.any():
        return img_u8
    parts = hit & ~fl
    d = distance_transform_edt(~parts) if parts.any() else np.full(fl.shape, 1e9)  # distance to the nearest part pixel
    if height_px is None:
        rows = np.where((hit & ~fl).any(axis=1))[0]
        height_px = float(rows.max() - rows.min() + 1) if len(rows) else float(img_u8.shape[0])
    k = np.clip(1.0 - d / max(fade * height_px, 1.0), 0.0, 1.0) ** 1.5
    out = img_u8.astype(float)
    out[fl] *= k[fl][:, None]
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)
