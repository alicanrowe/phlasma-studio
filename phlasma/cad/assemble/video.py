"""MP4 export of an assembly timeline without a browser: a small painter's-algorithm renderer (PIL + NumPy).

Orthographic orbit camera, Z up, flat shading, back faces culled. Parts that are moving at that moment are drawn in the
accent colour so the viewer sees what the step is about; parts not yet placed are not drawn. `mode="wire"` draws
hidden-line (filled with the background, outlined), `mode="shaded"` draws solid colour.
"""
import math, os, shutil, subprocess
import numpy as np
from PIL import Image, ImageDraw

BG = (14, 14, 14)
ROLE_RGB = {"shell": (214, 209, 199), "core": (204, 41, 36), "base": (66, 66, 66), "wood": (184, 148, 102),
            "steel": (158, 160, 166), "gfrc": (40, 39, 38), "cap": (214, 209, 199), "funnel": (214, 209, 199)}
ACCENT = (255, 176, 46)


def _ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        exe = shutil.which("ffmpeg")
        if not exe:
            raise RuntimeError("no ffmpeg: pip install imageio-ffmpeg")
        return exe


def _small(mesh, faces):
    if len(mesh.faces) <= faces:
        return mesh
    try:
        m = mesh.simplify_quadric_decimation(face_count=faces)
        if len(m.faces):
            return m
    except Exception:
        pass
    return mesh


def render_clip(timeline, parts, out_path, mode="shaded", size=(960, 540), fps=20, faces=500,
                azimuth=35.0, elevation=22.0, orbit_deg=40.0, hold_s=1.0, log=print):
    """Write one clip (Timeline) to an MP4. parts: code -> anim.Part. Returns {"frames", "seconds", "path"}."""
    names = [n for n in parts if n != "CAST" and timeline.k.get(n)]
    meshes = {n: _small(parts[n].mesh, faces) for n in names}
    verts = {n: np.asarray(m.vertices, np.float32) for n, m in meshes.items()}
    tris = {n: np.asarray(m.faces) for n, m in meshes.items()}
    fn = {n: np.asarray(m.face_normals, np.float32) for n, m in meshes.items()}
    T = timeline.end() + hold_s
    nf = int(math.ceil(T * fps))
    # fit: union of every part at every sampled pose
    lo = np.full(3, 1e9); hi = np.full(3, -1e9)
    for t in np.linspace(0, timeline.end(), 40):
        for n in names:
            o, s = timeline.pose(n, t)
            if s < 0.5:
                continue
            lo = np.minimum(lo, parts[n].lo + o); hi = np.maximum(hi, parts[n].hi + o)
    ctr = (lo + hi) / 2
    W, H = size
    light = np.array([-0.4, -0.6, 0.7]); light /= np.linalg.norm(light)
    ff = _ffmpeg()
    proc = subprocess.Popen([ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
                             "-movflags", "+faststart", out_path], stdin=subprocess.PIPE)
    prev = {n: timeline.pose(n, 0)[0] for n in names}
    ext = None
    for fi in range(nf):
        t = min(fi / fps, timeline.end())
        az = math.radians(azimuth + orbit_deg * fi / max(1, nf))
        el = math.radians(elevation)
        # camera basis (Z up): right, up, toward-viewer
        fwd = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])
        right = np.cross([0, 0, 1], fwd); right /= np.linalg.norm(right)
        up = np.cross(fwd, right)
        if ext is None:
            r = max(np.linalg.norm(hi - lo) / 2, 1)
            scale = 0.5 * min(W, H * 16 / 9 * 9 / 16 * 1.0) / r * 1.55
            scale = min(W, H) / (2 * r) * 1.7
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        items = []
        for n in names:
            o, s = timeline.pose(n, t)
            if s < 0.5:
                continue
            moving = np.linalg.norm(o - prev[n]) > 1e-4 or (fi == 0 and False)
            v = verts[n] + o.astype(np.float32) - ctr.astype(np.float32)
            sx = (v @ right) * scale + W / 2
            sy = H / 2 - (v @ up) * scale * 0.98 - H * 0.04
            dep = v @ fwd
            f = tris[n]
            vis = (fn[n] @ fwd) > 0
            idx = np.where(vis)[0]
            base = np.array(ROLE_RGB.get(parts[n].material, ROLE_RGB.get(parts[n].role, (200, 200, 200))), float)
            if moving:
                base = np.array(ACCENT, float)
            shade = np.clip(0.35 + 0.65 * (fn[n][idx] @ light), 0.18, 1.0)
            cd = dep[f[idx]].mean(1)
            for k, i in enumerate(idx):
                items.append((cd[k], f[i], sx, sy, base * shade[k], moving))
            prev[n] = o
        items.sort(key=lambda x: x[0])
        for _, tri, sx, sy, col, mv in items:
            pts = [(float(sx[a]), float(sy[a])) for a in tri]
            c = tuple(int(x) for x in col)
            if mode == "wire":
                d.polygon(pts, fill=BG, outline=ACCENT if mv else (170, 170, 170))
            else:
                d.polygon(pts, fill=c)
        proc.stdin.write(img.tobytes())
        if fi % 100 == 0:
            log(f"  frame {fi}/{nf}")
    proc.stdin.close(); proc.wait()
    return {"frames": nf, "seconds": round(nf / fps, 2), "path": out_path, "mode": mode, "fps": fps}
