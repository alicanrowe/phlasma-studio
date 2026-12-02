"""Render an assembly clip with PHLASMA's own Warp path tracer (phlasma.render), in the K reel's look on black.

Pale matte mold parts, a muted red core, soft area lights (path-traced, so contact shadows come with them), a dark floor
whose pool of light falls off to black, a slow 3/4 camera that keeps every visible part in frame. No Blender.

  phlasma cad render_assembly job.json --out DIR      job: {"run": RUN_DIR, "clip": "demold", "mold": STL_DIR,
                                                         "size": [1920, 1080], "fps": 30, "spp": 96, "frames": [1, 120] | null,
                                                         "still": 240 | null, "device": "cuda:0" | "cpu"}
RUN_DIR is a `cad assemble` run (it holds poses.json). Writes frames to DIR/frames_CLIP/ and DIR/CLIP_k_black.mp4.
"""
import json, math, os, shutil, subprocess
import numpy as np

# linear base colours (the tracer takes linear RGB); sRGB ~0.80 pale grey-white is ~0.60 linear
LOOK = {"shell": (0.58, 0.57, 0.54), "cap": (0.58, 0.57, 0.54), "funnel": (0.58, 0.57, 0.54), "core": (0.22, 0.02, 0.016),
        "base": (0.035, 0.035, 0.036), "wood": (0.30, 0.18, 0.09), "steel": (0.55, 0.56, 0.58), "gfrc": (0.012, 0.012, 0.012)}
FLOOR = (0.012, 0.012, 0.013)
LIGHT = 0.09   # scene exposure of the whole rig


def framing(P, fps, smooth=0.05):
    """per-frame look-at centre and radius (mm): every visible part's box at its pose, smoothed both ways so the camera glides"""
    n = int(math.ceil(P["duration"] * fps)) + 1
    C, R = np.zeros((n, 3)), np.zeros(n)
    for fi in range(n):
        k = min(len(P["t"]) - 1, int(round(min(fi / fps, P["duration"]) * P["fps"])))
        lo = np.full(3, 1e9); hi = np.full(3, -1e9)
        for p in P["parts"].values():
            if p["scale"][k] < 0.5:
                continue
            o = np.array(p["offs"][k]); lo = np.minimum(lo, np.array(p["lo"]) + o); hi = np.maximum(hi, np.array(p["hi"]) + o)
        if lo[0] > hi[0]:   # nothing visible: hold the last framing
            C[fi], R[fi] = (C[fi - 1], R[fi - 1]) if fi else (np.zeros(3), 1.0)
            continue
        C[fi], R[fi] = (lo + hi) / 2, np.linalg.norm(hi - lo) / 2
    Craw, Rraw = C.copy(), R.copy()
    from scipy.ndimage import maximum_filter1d

    def glide(arr):   # forward-backward exponential smoothing: no lag, no jumps
        for idx in (range(1, n), range(n - 2, -1, -1)):
            step = -1 if idx.start == n - 2 else 1
            for i in idx:
                arr[i] = arr[i - step] + (arr[i] - arr[i - step]) * smooth
        return arr
    C = glide(C)
    w = int(0.9 * fps)   # look 0.9 s ahead and behind: the camera starts easing out before a part leaves the frame
    need = np.linalg.norm(Craw - C, axis=1) + Rraw          # radius that still holds every part box from the smoothed centre
    R = glide(maximum_filter1d(need, 2 * w + 1, mode="nearest"))
    return C, R


def k_lights(ctr, h, cam_dir):
    """soft studio on black: big front-left key, wide cool fill, soft top, thin warm rim. Same frame as render.rig."""
    from phlasma.render import rect_light
    ctr = np.asarray(ctr, float); fwd = -cam_dir
    right = np.cross(fwd, (0, 0, 1)); right /= np.linalg.norm(right); up = np.array([0, 0, 1.0]); s = h
    P = lambda a, b, c: ctr + right * a * s + (-fwd) * b * s + up * c * s
    out = []
    for pos, w, hh, pw, rgb in ((P(-1.2, 1.5, 1.6), 1.8, 1.8, 1500, (1.0, 0.97, 0.93)), (P(1.9, 1.0, 0.7), 1.6, 1.6, 420, (0.88, 0.93, 1.0)),
                                (P(0.0, 0.2, 2.6), 2.2, 2.2, 600, (1, 1, 1)), (P(1.4, -1.6, 1.0), 0.5, 1.8, 380, (1, 0.95, 0.9))):
        L = rect_light(pos, ctr, w * s, hh * s, pw * s * s * LIGHT, rgb)
        if np.dot(np.cross(L["hu"], L["hv"]), ctr - np.asarray(L["center"])) < 0:
            L["hv"] = tuple(-np.asarray(L["hv"]))
        out.append(L)
    return out


def floor_item(z, r, color=FLOOR):
    n = 96; ang = np.linspace(0, 2 * np.pi, n, endpoint=False)
    V = np.vstack([[0, 0, z], np.stack([r * np.cos(ang), r * np.sin(ang), np.full(n, z)], 1)])
    F = np.array([(0, 1 + i, 1 + (i + 1) % n) for i in range(n)])
    return {"name": "floor", "V": V, "F": F, "mat": "clay", "color": tuple(color), "smooth": False, "frame": False}


class Parts:
    def __init__(self, P, mold, colors=None):
        import trimesh
        self.P = P; self.meshes = {}; self.colors = colors or {}
        for code, p in P["parts"].items():
            m = trimesh.load(os.path.join(mold, p["file"]), force="mesh", process=True)
            sm = m.smooth_shaded   # normals split at creases, so flat faces stay flat (the web-GLB shading lesson)
            self.meshes[code] = (np.asarray(sm.vertices, float), np.asarray(sm.faces))

    def items(self, k):
        out = []
        for code, p in self.P["parts"].items():
            s = p["scale"][k]
            if s < 0.5:
                continue
            V, F = self.meshes[code]; c = np.array(p["center"]); o = np.array(p["offs"][k])
            out.append({"name": code, "V": ((V - c) * s + c + o) * 0.001, "F": F, "mat": "clay",
                        "color": tuple(self.colors.get(p["material"]) or LOOK.get(p["material"], LOOK.get(p["role"], (0.5, 0.5, 0.5)))), "smooth": True})
        return out


def render(run, clip, mold=None, out=None, size=(1920, 1080), fps=30, spp=96, frames=None, still=None, device=None,
           azimuth=35.0, elevation=26.0, orbit=25.0, look=None, step=1, log=print):
    from phlasma.render import render_views
    lk = {"colors": {}, "ambient": 0.05, "line_color": "#05070a", "line_opacity": 0.85, "line_width": 1.0, "crease_deg": 28.0,
          "floor_fade": 0.18, "smooth": 0.05, "floor": FLOOR, **(look or {})}
    P = json.load(open(os.path.join(run, "poses.json")))[clip]
    mold = mold or P["mold"]; out = out or os.path.join(run, "pt"); os.makedirs(out, exist_ok=True)
    parts = Parts(P, mold, lk["colors"])
    C, R = framing(P, fps, lk["smooth"])
    zmin = min(p["lo"][2] for p in P["parts"].values()) - 3.0
    n = len(C)
    f0, f1 = (1, n) if frames is None else frames
    if still is not None:
        f0 = f1 = still
    fdir = os.path.join(out, f"frames_{clip}"); os.makedirs(fdir, exist_ok=True)
    # one fixed floor size and one fixed subject height for the whole clip keep the light and the scale steady
    H = float(2 * R.max() / 1000.0)
    for fi in range(f0 - 1, f1, step):
        k = min(len(P["t"]) - 1, int(round(min(fi / fps, P["duration"]) * P["fps"])))
        vis = parts.items(k)
        if not vis:   # nothing on screen (the clip's tail): the tracer can't take an empty scene, write a black frame
            from PIL import Image
            Image.new("RGB", tuple(size), (0, 0, 0)).save(os.path.join(fdir, f"f_{fi + 1:04d}.png")); log(f"frame {fi + 1}/{n} (empty)")
            continue
        items = vis + [floor_item(zmin * 0.001, 14 * H, lk["floor"])]
        ang = azimuth + orbit * fi / max(1, n)
        ctr = C[fi] * 0.001; h = max(float(2 * R[fi]) * 0.001 * 0.70, 0.25)
        from phlasma.render import camera
        cam, _ = camera(ctr, h, ang, size, elevation, 70.0)
        lights = k_lights(ctr, H, -cam["fwd"] * np.array([1, 1, 0]) / max(np.linalg.norm(cam["fwd"][:2]), 1e-9))
        (png,) = render_views(items, fdir, views=[ang], size=tuple(size), spp=spp, target=ctr, height=h, device=device,
                              log=lambda *a, **kw: None, prefix=f"f{fi + 1:04d}", elev=elevation, lens=70.0, lights=lights, ground="#000000", ambient=lk["ambient"], lines=True, line_color=lk["line_color"], line_opacity=lk["line_opacity"], line_width=lk["line_width"], crease_deg=lk["crease_deg"], floor_fade=lk["floor_fade"])
        # render_views names the file by the view angle; rename to a plain frame number
        final = os.path.join(fdir, f"f_{fi + 1:04d}.png")
        os.replace(png, final); a = png.replace(".png", "_alpha.png")
        if os.path.exists(a):
            os.remove(a)
        log(f"frame {fi + 1}/{n}")
    res = {"frames": f1 - f0 + 1, "dir": fdir}
    if still is None and step == 1:
        exe = shutil.which("ffmpeg")
        if not exe:
            import imageio_ffmpeg; exe = imageio_ffmpeg.get_ffmpeg_exe()
        mp4 = os.path.join(out, f"{clip}_k_black.mp4")
        subprocess.run([exe, "-y", "-loglevel", "error", "-framerate", str(fps), "-start_number", str(f0), "-i", os.path.join(fdir, "f_%04d.png"),
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", mp4], check=True)
        res["mp4"] = mp4
    return res
