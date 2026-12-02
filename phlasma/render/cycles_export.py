"""PHLASMA items -> standalone Cycles scene (XML) for final-quality renders. Cycles is Apache-2.0 and separate from Blender;
nothing from Blender (GPL) is used. Same inputs as phlasma.render.render_views, same camera framing and studio rig, so the
Warp tracer (fast preview) and Cycles (final) show the same shot.

  write_scene(items, "scene.xml", view="34", size=(1080,1350), samples=256)   then:   cycles --device OPTIX --samples N scene.xml --output out.png
Status: exporter written and XML-checked only; not yet run against a built Cycles binary (see thread notes).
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
    base = f'base_color="{_f(c)}"'
    if kind in (1, 2):  # cloudy dye: noise mixes two tints of the base colour; grain: a bump from fine noise
        var = float(m[12])
        n += [f'<noise_texture name="cloud" scale="{m[9]:.6g}" detail="3" />',
              f'<mix name="dye" fac="0.5" color1="{_f(c * (1 - var))}" color2="{_f(np.minimum(c * (1 + var), 1))}" />',
              '<connect from="cloud fac" to="dye fac" />',
              f'<noise_texture name="grain" scale="{m[10]:.6g}" detail="2" />',
              f'<bump name="bump" strength="1" distance="{float(m[11]):.6g}" />',
              '<connect from="grain fac" to="bump height" />']
        base = ""
    n.append(f'<principled_bsdf name="p" {base} roughness="{rough:.4g}" metallic="{metal:.4g}" '
             f'coat_weight="{coat:.4g}" coat_roughness="{coatr:.4g}" specular_ior_level="{spec:.4g}" />')
    if kind in (1, 2):
        n += ['<connect from="dye color" to="p base_color" />', '<connect from="bump normal" to="p normal" />']
    n.append('<connect from="p bsdf" to="output surface" />')
    n.append("</shader>")
    return n


def write_scene(items, path, view="34", size=(1080, 1350), samples=256, target=None, height=None, elev=0.0, lens=85.0,
                style="dark", exposure=0.0):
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
         # Cycles camera: looks along +Z with +Y up; the matrix columns are right, up, forward, then position
         f'<transform matrix="{_f(np.array([[*cam["right"], cam["pos"][0]], [*cam["up"], cam["pos"][1]], [*cam["fwd"], cam["pos"][2]], [0, 0, 0, 1]]).T.reshape(-1))}">'
         f'<camera type="perspective" fov="{2 * math.atan(cam["ty"]):.6g}" /></transform>',
         '<background><background name="bg" strength="0" color="0 0 0" /><connect from="bg background" to="output surface" /></background>']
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
        tfm = np.array([[*(hu / np.linalg.norm(hu)), L["center"][0]], [*(hv / np.linalg.norm(hv)), L["center"][1]],
                        [*(-nrm), L["center"][2]]])  # Cycles area lights emit along -Z of their frame
        rgb = np.asarray(L["rgb"]); lum = float(rgb.max())
        X += [f'<shader name="l{i}"><emission name="e" color="{_f(rgb / lum)}" strength="{lum:.6g}" />'
              f'<connect from="e emission" to="output surface" /></shader>',
              f'<state shader="l{i}"><light light_type="area" strength="1 1 1" tfm="{_f(tfm)}" '
              f'sizeu="{2 * np.linalg.norm(hu):.6g}" sizev="{2 * np.linalg.norm(hv):.6g}" axisu="{_f(hu / np.linalg.norm(hu))}" '
              f'axisv="{_f(hv / np.linalg.norm(hv))}" use_mis="true" /></state>']
    X.append("</cycles>")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    open(path, "w").write("\n".join(X))
    return path
