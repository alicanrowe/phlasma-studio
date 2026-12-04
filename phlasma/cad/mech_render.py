"""Render a Mech's motion with PHLASMA's own path tracer (phlasma.render): black background, soft studio light, real
shadows, no text in the pixels. The machine's Z is its axle; the renderer wants Z up, so the scene is turned
(x, y, z) -> (x, -z, y): the machine's Y becomes up, its axle runs towards the camera at azimuth 0.

  render(mech, out, frames=None, size=(1280, 720), spp=64, hide=(), accent=("crank", "pin"), view=...)
"""
import math
import os
import shutil
import subprocess

import numpy as np

TURN = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)           # machine -> render axes (det +1)

# linear RGB for the tracer: pale matte aluminium, darker steel, a muted red accent for the driving parts
LOOK = {"aluminium": (0.58, 0.57, 0.54), "steel": (0.20, 0.21, 0.23), "bought": (0.075, 0.078, 0.085), "accent": (0.22, 0.02, 0.016), "composite": (0.17, 0.175, 0.19), "rubber": (0.05, 0.05, 0.055)}


def _items(mech, W, hide, accent, skin):
    out = []
    for n, p in mech.parts.items():
        if n in hide or any(n.startswith(h[:-1]) for h in hide if h.endswith("*")) or n not in W:
            continue
        sm = skin[n]
        V = (np.asarray(sm.vertices) @ W[n][:3, :3].T + W[n][:3, 3]) @ TURN.T * 0.001
        col = LOOK["accent"] if n in accent else (LOOK["bought"] if (p.role == "bought" and p.material == "steel" and n in ("motor",)) else LOOK.get(p.material, LOOK["aluminium"]))
        look = p.meta.get("look")          # (renderer material kind, colour): "wood" = lacquered/clear-coated, "metal" = bare metal
        kind, col = (look if look and n not in accent else ("clay", col))
        out.append({"name": n, "V": V, "F": np.asarray(sm.faces), "mat": kind, "color": col, "smooth": True})
    return out


def _lights(ctr, h, cam_dir):
    from phlasma.render import rect_light
    LIGHT = 0.09
    ctr = np.asarray(ctr, float)
    fwd = -cam_dir
    right = np.cross(fwd, (0, 0, 1)); right /= np.linalg.norm(right)
    up = np.array([0, 0, 1.0]); s = h
    P = lambda a, b, c: ctr + right * a * s + (-fwd) * b * s + up * c * s
    out = []
    for pos, w, hh, pw, rgb in ((P(-1.2, 1.5, 1.6), 1.8, 1.8, 1500, (1.0, 0.97, 0.93)), (P(1.9, 1.0, 0.7), 1.6, 1.6, 420, (0.88, 0.93, 1.0)),
                                (P(0.0, 0.2, 2.6), 2.2, 2.2, 600, (1, 1, 1)), (P(1.4, -1.6, 1.0), 0.5, 1.8, 380, (1, 0.95, 0.9))):
        L = rect_light(pos, ctr, w * s, hh * s, pw * s * s * LIGHT, rgb)
        if np.dot(np.cross(L["hu"], L["hv"]), ctr - np.asarray(L["center"])) < 0:
            L["hv"] = tuple(-np.asarray(L["hv"]))
        out.append(L)
    return out


def _floor(z, r):
    n = 96
    ang = np.linspace(0, 2 * np.pi, n, endpoint=False)
    V = np.vstack([[0, 0, z], np.stack([r * np.cos(ang), r * np.sin(ang), np.full(n, z)], 1)])
    F = np.array([(0, 1 + i, 1 + (i + 1) % n) for i in range(n)])
    return {"name": "floor", "V": V, "F": F, "mat": "clay", "color": (0.012, 0.012, 0.013), "smooth": False, "frame": False}


def render(mech, out, frames=None, n=120, size=(1280, 720), spp=64, fps=30, hide=(), accent=("crank", "pin"), azimuth=38.0,
           orbit=40.0, elevation=22.0, target=None, height=None, still=None, device=None, name="clip", log=print):
    from phlasma.render import render_views, camera
    frames = frames or mech.frames(n=n)
    skin = {nme: p.mesh.smooth_shaded if hasattr(p.mesh, "smooth_shaded") else p.mesh for nme, p in mech.parts.items()}
    W0 = frames[0][1]
    allv = np.vstack([it["V"] for it in _items(mech, W0, hide, accent, skin)])
    lo, hi = allv.min(0), allv.max(0)
    ctr = (lo + hi) / 2 if target is None else TURN @ (np.asarray(target, float) * 0.001)   # target in machine mm
    ctr = np.asarray(ctr, float)
    h = float((hi - lo).max()) * 0.9 if height is None else float(height) * 0.001
    zfloor = lo[2] - 0.003
    os.makedirs(out, exist_ok=True)
    fdir = os.path.join(out, f"frames_{name}")
    os.makedirs(fdir, exist_ok=True)
    N = len(frames)
    idx = range(N) if still is None else [still]
    for i in idx:
        items = _items(mech, frames[i][1], hide, accent, skin) + [_floor(zfloor, 14 * h)]
        ang = azimuth + orbit * i / N
        cam, _ = camera(ctr, h, ang, size, elevation, 70.0)
        lights = _lights(ctr, h, -cam["fwd"] * np.array([1, 1, 0]) / max(np.linalg.norm(cam["fwd"][:2]), 1e-9))
        (png,) = render_views(items, fdir, views=[ang], size=tuple(size), spp=spp, target=ctr, height=h, device=device,
                              log=lambda *a, **k: None, prefix=f"f{i + 1:04d}", elev=elevation, lens=70.0, lights=lights, ground="#000000")
        final = os.path.join(fdir, f"f_{i + 1:04d}.png")
        os.replace(png, final)
        al = png.replace(".png", "_alpha.png")
        if os.path.exists(al):
            os.remove(al)
        log(f"frame {i + 1}/{N}")
    res = {"dir": fdir, "frames": len(list(idx))}
    if still is None:
        exe = shutil.which("ffmpeg")
        if not exe:
            import imageio_ffmpeg
            exe = imageio_ffmpeg.get_ffmpeg_exe()
        mp4 = os.path.join(out, f"{name}.mp4")
        subprocess.run([exe, "-y", "-loglevel", "error", "-framerate", str(fps), "-start_number", "1", "-i", os.path.join(fdir, "f_%04d.png"),
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", mp4], check=True)
        res["mp4"] = mp4
    return res
