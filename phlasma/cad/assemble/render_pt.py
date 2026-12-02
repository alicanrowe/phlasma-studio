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


LOOK_DEFAULT = {"colors": {}, "ambient": 0.05, "line_color": "#05070a", "line_opacity": 0.85, "line_width": 1.0, "crease_deg": 28.0,
                "floor_fade": 0.18, "smooth": 0.05, "floor": FLOOR}


class Shots:
    """Renderer-independent shot list for one clip: per frame the part items at their proved poses, the smoothed camera
    (look-at centre, subject height, azimuth, elevation, lens) and the floor. The Warp tracer and Cycles both read this."""

    def __init__(self, run, clip, mold=None, fps=30, azimuth=35.0, elevation=26.0, orbit=25.0, look=None, lens=70.0):
        self.lk = {**LOOK_DEFAULT, **(look or {})}
        self.P = json.load(open(os.path.join(run, "poses.json")))[clip]
        self.mold = mold or self.P["mold"]
        self.parts = Parts(self.P, self.mold, self.lk["colors"])
        self.fps, self.az, self.el, self.orbit, self.lens = fps, azimuth, elevation, orbit, lens
        self.C, self.R = framing(self.P, fps, self.lk["smooth"])
        self.n = len(self.C)
        self.zfloor = (min(p["lo"][2] for p in self.P["parts"].values()) - 3.0) * 0.001
        self.H = float(2 * self.R.max() / 1000.0)   # one fixed subject height for the lights and the floor size

    def frame(self, fi):
        """0-based frame -> dict(items, ctr, h, ang, elev, lens, H) or None when no part is visible"""
        k = min(len(self.P["t"]) - 1, int(round(min(fi / self.fps, self.P["duration"]) * self.P["fps"])))
        vis = self.parts.items(k)
        if not vis:
            return None
        return {"items": vis + [floor_item(self.zfloor, 14 * self.H, self.lk["floor"])], "ctr": self.C[fi] * 0.001,
                "h": max(float(2 * self.R[fi]) * 0.001 * 0.70, 0.25), "ang": self.az + self.orbit * fi / max(1, self.n),
                "elev": self.el, "lens": self.lens, "H": self.H}


def render(run, clip, mold=None, out=None, size=(1920, 1080), fps=30, spp=96, frames=None, still=None, device=None,
           azimuth=35.0, elevation=26.0, orbit=25.0, look=None, step=1, log=print):
    from phlasma.render import render_views, camera
    sh = Shots(run, clip, mold, fps, azimuth, elevation, orbit, look); lk = sh.lk; n = sh.n
    out = out or os.path.join(run, "pt"); os.makedirs(out, exist_ok=True)
    f0, f1 = (1, n) if frames is None else frames
    if still is not None:
        f0 = f1 = still
    fdir = os.path.join(out, f"frames_{clip}"); os.makedirs(fdir, exist_ok=True)
    for fi in range(f0 - 1, f1, step):
        fr = sh.frame(fi)
        if fr is None:   # nothing on screen (the clip's tail): the tracer can't take an empty scene, write a black frame
            from PIL import Image
            Image.new("RGB", tuple(size), (0, 0, 0)).save(os.path.join(fdir, f"f_{fi + 1:04d}.png")); log(f"frame {fi + 1}/{n} (empty)")
            continue
        cam, _ = camera(fr["ctr"], fr["h"], fr["ang"], size, fr["elev"], fr["lens"])
        lights = k_lights(fr["ctr"], fr["H"], -cam["fwd"] * np.array([1, 1, 0]) / max(np.linalg.norm(cam["fwd"][:2]), 1e-9))
        (png,) = render_views(fr["items"], fdir, views=[fr["ang"]], size=tuple(size), spp=spp, target=fr["ctr"], height=fr["h"], device=device,
                              log=lambda *a, **kw: None, prefix=f"f{fi + 1:04d}", elev=fr["elev"], lens=fr["lens"], lights=lights, ground="#000000",
                              ambient=lk["ambient"], lines=True, line_color=lk["line_color"], line_opacity=lk["line_opacity"],
                              line_width=lk["line_width"], crease_deg=lk["crease_deg"], floor_fade=lk["floor_fade"])
        final = os.path.join(fdir, f"f_{fi + 1:04d}.png")   # render_views names the file by the view angle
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


def export_cycles(run, clip, mold=None, out=None, size=(1920, 1080), fps=30, samples=128, frames=None, still=None, step=1,
                  look=None, azimuth=35.0, elevation=26.0, orbit=25.0, log=print):
    """write one standalone-Cycles scene (XML) per frame from the same shots as the Warp path, plus cycles_cmds.txt
    (one `cycles ...` command per line, frame-numbered PNGs). Seam lines are a Warp post step and are not in Cycles yet."""
    from phlasma.render.cycles_export import write_scene
    sh = Shots(run, clip, mold, fps, azimuth, elevation, orbit, look)
    out = out or os.path.join(run, "cycles"); os.makedirs(out, exist_ok=True)
    f0, f1 = (1, sh.n) if frames is None else frames
    if still is not None:
        f0 = f1 = still
    cmds = []
    for fi in range(f0 - 1, f1, step):
        fr = sh.frame(fi)
        if fr is None:
            continue
        x = os.path.join(out, f"s_{fi + 1:04d}.xml")
        write_scene(fr["items"], x, view=str(fr["ang"]), size=tuple(size), samples=samples, target=fr["ctr"], height=fr["h"],
                    elev=fr["elev"], lens=fr["lens"])
        cmds.append(f"cycles --device OPTIX --samples {samples} {x} --output {os.path.join(out, 'f_%04d.png' % (fi + 1))}")
    open(os.path.join(out, "cycles_cmds.txt"), "w").write("\n".join(cmds) + "\n")
    log(f"{len(cmds)} Cycles scenes written")
    return {"scenes": len(cmds), "dir": out, "cmds": os.path.join(out, "cycles_cmds.txt")}
