"""PHLASMA items -> standalone Cycles scene (XML) for final-quality renders. Cycles is Apache-2.0 and separate from Blender;
nothing from Blender (GPL) is used. Same inputs as phlasma.render.render_views, same camera framing and studio rig, so the
Warp tracer (fast preview) and Cycles (final) show the same shot.

  write_scene(items, "scene.xml", view="34", size=(1080,1350), samples=256)   then:   cycles --device CUDA --samples N scene.xml --output out.png
Status: runs against standalone Cycles built on the tower (CUDA). Lights/camera use <transform matrix> (column-major).
"""
import math
import os
from xml.sax.saxutils import quoteattr

import numpy as np

from . import camera, rig
from .scene import Scene, MAT_COLS


def _f(a):
    return " ".join(f"{float(x):.6g}" for x in np.asarray(a).ravel())


def _shader(i, m):
    c, rough, metal, coat, coatr, spec, kind = m[0:3], m[3], m[4], m[5], m[6], m[7], int(m[8])
    n = [f'<shader name="m{i}">']
    if kind == 4:  # the standalone scene has no grain tile: a noise of the same scale and depth stands in
        m = m.copy()
        m[10], m[11] = 420.0, 1.3e-4
    base = f'base_color="{_f(c)}"'
    rtxt = f'roughness="{rough:.4g}"'
    if kind in (1, 2, 4):  # cloudy dye: noise mixes two tints of the base colour; grain: a bump from fine noise.
        # Procedural coords are world metres in the Warp path; meshes here are in world space, so Object coords match.
        var = float(m[12])
        n += ['<texture_coordinate name="tc" />',
              f'<noise_texture name="cloud" scale="{m[9]:.6g}" detail="3" />',
              '<connect from="tc object" to="cloud vector" />',
              f'<mix name="dye" fac="0.5" color1="{_f(c * (1 - var))}" color2="{_f(c * (1 + var))}" />',
              '<connect from="cloud fac" to="dye fac" />',
              f'<noise_texture name="grain" scale="{m[10]:.6g}" detail="2" />',
              '<connect from="tc object" to="grain vector" />',
              f'<bump name="bump" strength="1" distance="{float(m[11]):.6g}" />',
              '<connect from="grain fac" to="bump height" />']
        if kind in (1, 4):  # leather roughness varies with the same cloud, lo..hi
            n += [f'<mix_float name="rmix" a="{m[13]:.4g}" b="{m[14]:.4g}" />', '<connect from="cloud fac" to="rmix fac" />',
                  '<connect from="rmix result" to="p roughness" />']
            rtxt = ""
        base = ""
    n.append(f'<principled_bsdf name="p" {base} {rtxt} metallic="{metal:.4g}" '
             f'coat_weight="{coat:.4g}" coat_roughness="{coatr:.4g}" specular_ior_level="{spec:.4g}" />')
    if kind in (1, 2, 4):
        n += ['<connect from="dye color" to="p base_color" />', '<connect from="bump normal" to="p normal" />']
    n.append('<connect from="p bsdf" to="output surface" />')
    n.append("</shader>")
    return n


def write_scene(items, path, view="34", size=(1080, 1350), samples=256, target=None, height=None, elev=0.0, lens=85.0,
                style="dark", exposure=0.0, transparent=False):
    from . import VIEWS
    sc = Scene()
    # one mesh element per item so shaders stay per item
    parts = []
    for it in items:
        sc2 = Scene()
        sc2.add_item(it)
        S = sc2.finalize()
        parts.append((S, it))
    allV = np.vstack([S["P"] for S, _ in parts])
    lo, hi = allV.min(0), allV.max(0)
    ctr = (lo + hi) / 2 if target is None else np.asarray(target, float)
    h = float((hi - lo).max()) if height is None else float(height)
    ang = VIEWS.get(view, float(view) if str(view).replace(".", "").replace("-", "").isdigit() else 0.0)
    cam, _ = camera(ctr, h, ang, size, elev, lens)
    cd = -cam["fwd"] * np.array([1, 1, 0]); cd = cd / max(np.linalg.norm(cd), 1e-9)
    W, H = size
    X = ['<cycles>', f'<film exposure="{2 ** exposure:.4g}" />',
         '<integrator max_bounce="8" max_diffuse_bounce="4" max_glossy_bounce="6" transparent_max_bounce="8" />',
         f'<camera width="{W}" height="{H}" />',
         # Cycles camera: looks along +Z with +Y up; its fov is the HORIZONTAL one (a vertical fov shrinks portrait shots by H/W).
         # XML matrix is column-major: right, up, forward, position
         f'<transform matrix="{_f(np.concatenate([cam["right"], [0], cam["up"], [0], cam["fwd"], [0], cam["pos"], [1]]))}">'
         f'<camera type="perspective" fov="{2 * math.atan(cam["tx"]):.6g}" /></transform>',
         f'<background transparent="{"true" if transparent else "false"}"><background name="bg" strength="0" color="0 0 0" /><connect from="bg background" to="output surface" /></background>']
    k = 0
    for S, it in parts:
        for m in S["mats"]:
            X += _shader(k, m); k += 1
    k = 0
    for j, (S, it) in enumerate(parts):
        mat_ids = S["mat_id"]
        for local in np.unique(mat_ids):  # a solidified item with a rim colour has two materials
            Fm = S["F"][mat_ids == local]
            X.append(f'<state shader="m{k + int(local)}" interpolation="{"smooth" if S["smooth"][mat_ids == local][0] else "flat"}">')
            X.append(f'<mesh P="{_f(S["P"])}" nverts="{" ".join(["3"] * len(Fm))}" verts="{" ".join(map(str, Fm.ravel()))}" />')
            X.append("</state>")
        k += len(S["mats"])
    for i, L in enumerate(rig(ctr, h, cd, style)):
        hu, hv = np.asarray(L["hu"]), np.asarray(L["hv"])
        nrm = np.cross(hu, hv); nrm /= np.linalg.norm(nrm)
        # Cycles area lights sit in the enclosing <transform> and emit along -Z of that frame. Our lights emit along
        # hu x hv, so z = -nrm; hv is flipped to keep the frame right-handed (the rectangle is symmetric).
        u, v = hu / np.linalg.norm(hu), -hv / np.linalg.norm(hv)
        su, sv = 2 * np.linalg.norm(hu), 2 * np.linalg.norm(hv)
        tfm = np.concatenate([u, [0], v, [0], -nrm, [0], np.asarray(L["center"], float), [1]])
        # rig gives radiance; Cycles area light radiance = strength / (pi * area)
        st = np.asarray(L["rgb"], float) * math.pi * su * sv
        X += [f'<shader name="l{i}"><emission name="e" color="1 1 1" strength="1" />'
              f'<connect from="e emission" to="output surface" /></shader>',
              f'<transform matrix="{_f(tfm)}"><state shader="l{i}"><light light_type="area" strength="{_f(st)}" '
              f'sizeu="{su:.6g}" sizev="{sv:.6g}" use_mis="true" /></state></transform>']
    X.append("</cycles>")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    open(path, "w").write("\n".join(X))
    return path


def render_cmd(scene_path, out_png, size=(1080, 1350), samples=256, device="CUDA", cycles="~/cycles/install/cycles"):
    """Command line for the standalone binary. The <camera width/height> in the XML is ignored by it: pass --width/--height."""
    return f"{cycles} --device {device} --samples {samples} --width {size[0]} --height {size[1]} --output {out_png} {scene_path}"


def encode_srgb(src, dst, ev=0.0, ground=None):
    """Cycles standalone writes linear values straight into the 8-bit PNG (no colour management). Encode to sRGB like the
    Warp path's finish() so the two shots can be compared; ev = exposure shift in stops."""
    from PIL import Image
    a = np.asarray(Image.open(src).convert("RGBA"), np.float32) / 255.0
    rgb = a[..., :3] * 2 ** ev
    if ground is not None:  # render with transparent=True; composite the premultiplied render over a flat sRGB colour
        g = np.array([int(ground.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)], np.float32)
        g = np.where(g <= 0.04045, g / 12.92, ((g + 0.055) / 1.055) ** 2.4)
        rgb = rgb + (1 - a[..., 3:]) * g
        a[..., 3] = 1.0
    rgb = np.clip(rgb, 0, 1)
    rgb = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.power(rgb, 1 / 2.4) - 0.055)
    out = np.concatenate([rgb, a[..., 3:]], -1)
    Image.fromarray((out * 255 + 0.5).astype(np.uint8)).save(dst)
    return dst
