"""phlasma.render: PHLASMA's own renderer (Warp path tracer). No Blender, no text in the pixels (labels live in HTML).

  render_views(items, out_dir, views=("34",), size=(1080, 1350), spp=96, ...)   same items as core.render
  phlasma render items items.pkl --out DIR --set views='["34"]'
"""
import math
import os
import pickle
import time

import numpy as np

VIEWS = {"front": 0.0, "34": 35.0, "side": 90.0, "back": 180.0}


def rect_light(pos, target, w, h, power_w, rgb=(1.0, 1.0, 1.0), up=(0, 0, 1)):
    """Area light looking at target. power_w in Blender watts: radiance = P / (pi^2 * area)."""
    pos, target = np.asarray(pos, float), np.asarray(target, float)
    f = target - pos; f /= np.linalg.norm(f)
    r = np.cross(f, up); r /= np.linalg.norm(r)
    u = np.cross(r, f)
    L = power_w / (math.pi ** 2 * w * h)
    return {"center": tuple(pos), "hu": tuple(r * w / 2), "hv": tuple(u * h / 2), "rgb": tuple(np.asarray(rgb) * L)}
    # normal = hu x hv = r x u = -f ... checked in _light_hit: emits towards -normal? see rig() below


def rig(ctr, h, cam_dir, style="dark"):
    """Studio lights placed in the camera's frame so every view is lit the same."""
    ctr = np.asarray(ctr, float)
    fwd = -cam_dir  # camera looks along fwd
    right = np.cross(fwd, (0, 0, 1)); right /= np.linalg.norm(right)
    up = np.array([0, 0, 1.0])
    s = h  # scale everything by subject size
    P = lambda a, b, c: ctr + right * a * s + (-fwd) * b * s + up * c * s   # right, toward camera, up
    lights = []

    def add(pos, w, hh, pw, rgb=(1, 1, 1)):
        L = rect_light(pos, ctr, w * s, hh * s, pw, rgb)
        # make the light face the subject: emission goes towards the subject
        n = np.cross(L["hu"], L["hv"])
        if np.dot(n, ctr - np.asarray(L["center"])) < 0:
            L["hv"] = tuple(-np.asarray(L["hv"]))
        lights.append(L)
    if style == "dark":
        add(P(-1.1, 1.4, 1.5), 1.4, 1.4, 700 * s * s)                   # key: big soft box, front-left, above
        add(P(1.8, -0.6, 0.6), 0.5, 1.8, 500 * s * s, (0.85, 0.92, 1))  # rim strip right, behind
        add(P(-1.8, -0.6, 0.6), 0.5, 1.8, 380 * s * s, (1, 0.93, 0.85))  # rim strip left, behind
        add(P(1.3, 1.2, 0.1), 1.6, 1.2, 90 * s * s)                     # low fill, camera right
    if style == "dark_product":
        # Black oiled hide is a dim mirror: what reads is the reflection of big sources, so the rig is laid out as what each
        # part of the garment reflects. Values are radiance, independent of subject size. All lights sit out of frame.
        def soft(pos, w, hh, L, rgb=(1, 1, 1), grade=None):
            add(pos, w, hh, L * math.pi ** 2 * w * s * hh * s, rgb)
            if grade:  # a card lit from one side: strips falling off across its width
                C = lights.pop()
                c, hu = np.asarray(C["center"]), np.asarray(C["hu"])
                for k, g in enumerate(grade):
                    lights.append({**C, "center": tuple(c + hu * ((2 * k + 1) / len(grade) - 1)), "hu": tuple(hu / len(grade)),
                                   "rgb": tuple(np.asarray(C["rgb"]) * g)})
        for a in DARK_PRODUCT:
            soft(P(*a[0]), *a[1:])
    return lights


#   position (right, toward camera, up), width, height [subject heights], radiance, tint, grading across the width
DARK_PRODUCT = [
    ((-1.00, 1.70, 1.05), 1.7, 1.6, 4.6),                                        # soft key, front-left above
    ((1.40, 1.35, 0.10), 1.3, 2.0, 2.0, (0.94, 0.97, 1.0), (0.35, 0.7, 1.1, 1.6)),  # graded fill card, front-right
    ((-1.25, -0.90, 0.05), 0.28, 2.4, 4.8, (1.0, 0.98, 0.95)),                   # rim strips, both sides, behind
    ((1.25, -0.90, 0.05), 0.28, 2.4, 4.8, (0.93, 0.97, 1.0)),
    ((0.0, -0.70, 1.30), 2.0, 0.35, 8.0),                                        # top strip, above and behind: shoulders, collar
    ((0.0, -1.0, 0.0), 0.30, 1.1, 6.0),                                          # hidden behind the subject: armpits, collar stand
    ((-0.60, -0.9, -1.10), 1.0, 0.6, 9.0),                                       # low strips behind: inner sleeves, underarms
    ((0.60, -0.9, -1.10), 1.0, 0.6, 9.0),
    ((0.0, 1.10, -1.25), 1.8, 0.5, 2.5),                                         # low strip in front: hem and cuffs
]


def camera(ctr, h, ang_deg, size, elev=0.0, lens=85.0):
    W, H = size
    sensor_h = 36.0 * H / W if H > W else 36.0
    ang, el = math.radians(ang_deg), math.radians(elev)
    sens_w = 36.0 if H <= W else 36.0
    fov_v = 2 * math.atan((sensor_h if H > W else 36.0 * H / W) / 2 / lens)
    dist = (h / 0.84) / 2 / math.tan(fov_v / 2)
    ctr = np.asarray(ctr, float)
    pos = ctr + dist * np.array([math.cos(el) * math.sin(ang), math.cos(el) * math.cos(ang), math.sin(el)])
    fwd = ctr - pos; fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, (0, 0, 1)); right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    ty = math.tan(fov_v / 2)
    return {"pos": pos, "fwd": fwd, "right": right, "up": up, "ty": ty, "tx": ty * W / H}, dist


def render_views(items, out_dir, views=("34",), size=(1080, 1350), spp=96, target=None, height=None, device=None,
                 log=lambda *a, **k: print(*a, k), prefix="view", elev=0.0, lens=85.0, exposure=1.0, denoise=True, style="dark",
                 ground=None, progress=None, lights=None, ambient=0.0, lines=False, line_color="#05070a",
                 line_opacity=0.85, line_width=1.0, crease_deg=28.0, floor_fade=None, albedo_edge=None, mats=None):
    """style "dark" (default) | "dark_product" (rig and look matched to core.render's, ground #000000). mats: swap material
    kinds, e.g. {"leather": "steerhide"}."""
    import warp as wp
    from .scene import Scene
    from .pt import Tracer
    from .post import finish
    from PIL import Image
    t0 = time.time()
    product = style == "dark_product"
    ground = ground or ("#000000" if product else "#090c0e")
    if product or mats:
        from .scene import restyle
        items = restyle(items, style, mats)
    sc = Scene()
    for it in items:
        sc.add_item(it)
    S = sc.finalize()
    allV = np.vstack([np.asarray(it["V"] if isinstance(it, dict) else it.vertices) for it in items
                      if not (isinstance(it, dict) and (it.get("frame") is False or "curve" in it))])
    lo, hi = allV.min(0), allV.max(0)
    ctr = (lo + hi) / 2 if target is None else np.asarray(target, float)
    h = float((hi - lo).max()) if height is None else float(height)
    tr = Tracer(S, device)
    log("scene", tris=int(len(S["F"])), mats=int(len(S["mats"])), device=tr.dev, build_s=round(time.time() - t0, 2))
    os.makedirs(out_dir, exist_ok=True)
    outs = []
    for v in views:
        ang = VIEWS.get(v, float(v) if str(v).replace(".", "").replace("-", "").isdigit() else 0.0)
        cam, dist = camera(ctr, h, ang, size, elev, lens)
        Ls = lights if lights is not None else rig(ctr, h, -cam["fwd"] * np.array([1, 1, 0]) / max(np.linalg.norm(cam["fwd"][:2]), 1e-9), style)
        t1 = time.time()
        res = tr.render(cam, Ls, size, spp=spp, every=product, ambient=(ambient,) * 3 if np.isscalar(ambient) else tuple(ambient), on_progress=(lambda f, v=v: print(f"ORGANON progress {f:.2f} {v}", flush=True)) if progress else None)
        t2 = time.time()
        img, alpha = finish(res, exposure=exposure, denoise=denoise, ground=ground, albedo_edge=albedo_edge,
                            **({"iters": 2, "tone": "agx"} if product else {}))
        if floor_fade:
            from .post import fade_floor
            img = fade_floor(img, res, float(floor_fade))
        if lines:
            from .post import draw_lines
            img = draw_lines(img, res, line_color, line_opacity, line_width, n_deg=crease_deg)
        p = os.path.join(out_dir, f"{prefix}_{v}.png")
        Image.fromarray(img).save(p)
        Image.fromarray((alpha * 255 + 0.5).astype(np.uint8)).save(os.path.join(out_dir, f"{prefix}_{v}_alpha.png"))
        outs.append(p)
        log("render", view=v, file=p, trace_s=round(t2 - t1, 2), post_s=round(time.time() - t2, 2), spp=spp)
        print(f"ORGANON artifact {os.path.abspath(p)}", flush=True)
    return outs


def _load(path):
    with open(path, "rb") as fh:
        return pickle.load(fh)["items"]


def _verb_items(job, out, log=print, device=None, **o):
    """Render an items.pkl (as written by garment glove/drape) with the PHLASMA tracer."""
    items = _load(job["items"] if isinstance(job, dict) else job)
    outs = render_views(items, out, device=device, log=log, **{k: (tuple(v) if k == "size" else v) for k, v in o.items()})
    return {"outputs": {"views": [os.path.basename(p) for p in outs]}, "checks": {}, "metrics": {}}


VERBS = {"items": _verb_items}
