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


def crease_normals(V, F, deg=36.0):
    """triangle soup with shading normals that are smooth across a surface and sharp across an edge: each corner averages the
    faces round its vertex that lie within `deg` of its own face. Returns (V, N) with three rows per face."""
    V, F = np.asarray(V, float), np.asarray(F, int)
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])          # length = 2 * area, so it is area weighted
    un = fn / np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-20)
    flat = F.reshape(-1)
    order = np.argsort(flat, kind="stable")
    vs, fs = flat[order], order // 3
    cnt = np.bincount(vs, minlength=len(V))[vs]
    start = np.searchsorted(vs, vs, "left")
    I = np.repeat(np.arange(len(vs)), cnt)
    J = np.repeat(start, cnt) + (np.arange(len(I)) - np.repeat(np.cumsum(cnt) - cnt, cnt))
    ok = np.einsum("ij,ij->i", un[fs[I]], un[fs[J]]) > math.cos(math.radians(deg))
    acc = np.zeros((len(vs), 3))
    np.add.at(acc, I[ok], fn[fs[J[ok]]])
    N = np.zeros((len(flat), 3))
    N[order] = acc / np.maximum(np.linalg.norm(acc, axis=1, keepdims=True), 1e-20)
    return V[flat], N


def _refine(V, N, res):
    """bisect the longest edge of every triangle longer than res (soup in, soup out), so a paint line can curve."""
    for _ in range(40):
        T = V.reshape(-1, 3, 3)
        L = np.linalg.norm(T - np.roll(T, -1, axis=1), axis=2)                # edge k: corner k -> k+1
        k = L.argmax(1)
        big = L.max(1) > res
        if not big.any():
            break
        Tn = N.reshape(-1, 3, 3)
        i = np.arange(len(T))[big]
        a, b, c = k[big], (k[big] + 1) % 3, (k[big] + 2) % 3
        A, B, C = T[i, a], T[i, b], T[i, c]
        nA, nB, nC = Tn[i, a], Tn[i, b], Tn[i, c]
        M, nM = (A + B) / 2, nA + nB
        nM = nM / np.maximum(np.linalg.norm(nM, axis=1, keepdims=True), 1e-20)
        V = np.vstack([T[~big].reshape(-1, 3), np.stack([A, M, C], 1).reshape(-1, 3), np.stack([M, B, C], 1).reshape(-1, 3)])
        N = np.vstack([Tn[~big].reshape(-1, 3), np.stack([nA, nM, nC], 1).reshape(-1, 3), np.stack([nM, nB, nC], 1).reshape(-1, 3)])
    return V, N


def _clip(V, N, phi):
    """cut a soup along phi = 0. Returns (inside where phi < 0, outside), each (V, N), with a clean straight cut per triangle."""
    T, Tn, P = V.reshape(-1, 3, 3), N.reshape(-1, 3, 3), phi.reshape(-1, 3)
    neg = P < 0
    k = neg.sum(1)
    ins, out = [T[k == 3].reshape(-1, 3)], [T[k == 0].reshape(-1, 3)]
    nin, nout = [Tn[k == 3].reshape(-1, 3)], [Tn[k == 0].reshape(-1, 3)]
    for lone_neg in (True, False):                # the vertex that is alone on its side is negative / positive
        sel = np.where(k == (1 if lone_neg else 2))[0]
        if not len(sel):
            continue
        a = (neg[sel] if lone_neg else ~neg[sel]).argmax(1)
        b, c = (a + 1) % 3, (a + 2) % 3
        A, B, C = T[sel, a], T[sel, b], T[sel, c]
        nA, nB, nC = Tn[sel, a], Tn[sel, b], Tn[sel, c]
        pA, pB, pC = P[sel, a], P[sel, b], P[sel, c]
        tb, tc = (pA / (pA - pB))[:, None], (pA / (pA - pC))[:, None]
        Pb, Pc, nPb, nPc = A + (B - A) * tb, A + (C - A) * tc, nA + (nB - nA) * tb, nA + (nC - nA) * tc
        lone = (np.stack([A, Pb, Pc], 1).reshape(-1, 3), np.stack([nA, nPb, nPc], 1).reshape(-1, 3))
        rest = (np.stack([Pb, B, C, Pb, C, Pc], 1).reshape(-1, 3), np.stack([nPb, nB, nC, nPb, nC, nPc], 1).reshape(-1, 3))
        (ins if lone_neg else out).append(lone[0]); (nin if lone_neg else nout).append(lone[1])
        (out if lone_neg else ins).append(rest[0]); (nout if lone_neg else nin).append(rest[1])
    return (np.vstack(ins), np.vstack(nin)), (np.vstack(out), np.vstack(nout))


def painted(mesh, look, paint=(), res=10.0):
    """one mesh -> [(V, N, look)] soups in the part's own frame (mm). paint = [(phis, look), ...] in order, later coats over
    earlier ones; a coat covers where every phi(V, N) < 0 (points and normals, (n,3) each -> (n,) signed values: a plane, a band,
    a side of the skin)."""
    V, N = crease_normals(mesh.vertices, mesh.faces)
    regions = [(V, N, look)]
    if paint:
        V, N = _refine(V, N, res)
        regions = [(V, N, look)]
        for phis, lk in paint:
            nxt, got_v, got_n = [], [], []
            for rv, rn, rl in regions:
                iv, inn = rv, rn
                for phi in (phis if isinstance(phis, (list, tuple)) else [phis]):
                    if not len(iv):
                        break
                    (iv, inn), (ov, on) = _clip(iv, inn, np.asarray(phi(iv, inn), float))
                    if len(ov):
                        nxt.append((ov, on, rl))
                if len(iv):
                    got_v.append(iv); got_n.append(inn)
            if got_v:
                nxt.append((np.vstack(got_v), np.vstack(got_n), lk))
            regions = nxt
    return regions


def _prepare(mech, hide, accent):
    """per part, once: the painted soups in the part frame. Parts may carry meta look=(kind, colour), paint=[...], and
    subs=[(mesh, look, paint), ...] (the part's constituent solids, each with its own finish)."""
    out = {}
    for n, p in mech.parts.items():
        if n in hide or any(n.startswith(h[:-1]) for h in hide if h.endswith("*")):
            continue
        col = LOOK["accent"] if n in accent else LOOK.get(p.material, LOOK["aluminium"])
        look = p.meta.get("look") if (p.meta.get("look") and n not in accent) else ("clay", col)
        subs = p.meta.get("subs") or [(p.mesh, look, p.meta.get("paint", ()))]
        out[n] = [r for sm, lk, pt in subs for r in painted(sm, lk or look, pt or ())]
    return out


def _items(mech, W, prep):
    out = []
    for n, regs in prep.items():
        if n not in W:
            continue
        R = TURN @ W[n][:3, :3]
        for i, (V, N, (kind, col)) in enumerate(regs):
            Vw = (V @ W[n][:3, :3].T + W[n][:3, 3]) @ TURN.T * 0.001
            out.append({"name": f"{n}:{i}", "V": Vw, "F": np.arange(len(Vw)).reshape(-1, 3), "N": N @ R.T, "mat": kind, "color": col, "smooth": True})
    return out


def _lights(ctr, h, cam_dir):
    """car-studio rig in the camera's frame: a broad overhead bank for the long highlight down the back of the vehicle,
    a soft key, two rim strips from behind to cut the silhouette out of the black, and a low fill."""
    from phlasma.render import rect_light
    LIGHT = 0.09
    ctr = np.asarray(ctr, float)
    fwd = -cam_dir
    right = np.cross(fwd, (0, 0, 1)); right /= np.linalg.norm(right)
    up = np.array([0, 0, 1.0]); s = h
    P = lambda a, b, c: ctr + right * a * s + (-fwd) * b * s + up * c * s
    out = []
    for pos, w, hh, pw, rgb in RIG:
        L = rect_light(P(*pos), ctr, w * s, hh * s, pw * s * s * LIGHT, rgb)
        if np.dot(np.cross(L["hu"], L["hv"]), ctr - np.asarray(L["center"])) < 0:
            L["hv"] = tuple(-np.asarray(L["hv"]))
        out.append(L)
    return out


# (right, toward camera, up) in subject heights; width, height; power; colour
RIG = [((-1.2, 1.5, 1.6), 1.8, 1.8, 1500, (1.0, 0.97, 0.93)), ((1.9, 1.0, 0.7), 1.6, 1.6, 420, (0.88, 0.93, 1.0)),
       ((0.0, 0.2, 2.6), 2.2, 2.2, 600, (1, 1, 1)), ((1.4, -1.6, 1.0), 0.5, 1.8, 380, (1, 0.95, 0.9))]
FLOOR = ("clay", (0.012, 0.012, 0.013))


def _floor(z, r):
    n = 96
    ang = np.linspace(0, 2 * np.pi, n, endpoint=False)
    V = np.vstack([[0, 0, z], np.stack([r * np.cos(ang), r * np.sin(ang), np.full(n, z)], 1)])
    F = np.array([(0, 1 + i, 1 + (i + 1) % n) for i in range(n)])
    return {"name": "floor", "V": V, "F": F, "mat": FLOOR[0], "color": FLOOR[1], "smooth": False, "frame": False}


def render(mech, out, frames=None, n=120, size=(1280, 720), spp=64, fps=30, hide=(), accent=("crank", "pin"), azimuth=38.0,
           orbit=40.0, elevation=22.0, target=None, height=None, still=None, device=None, name="clip", log=print, lens=70.0, exposure=1.0, prep=None, floor=True):
    from phlasma.render import render_views, camera
    frames = frames or mech.frames(n=n)
    prep = prep or _prepare(mech, hide, accent)
    W0 = frames[0][1]
    allv = np.vstack([it["V"] for it in _items(mech, W0, prep)])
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
        items = _items(mech, frames[i][1], prep) + ([_floor(zfloor, 14 * h)] if floor else [])
        ang = azimuth + orbit * i / N
        cam, _ = camera(ctr, h, ang, size, elevation, lens)
        lights = _lights(ctr, h, -cam["fwd"] * np.array([1, 1, 0]) / max(np.linalg.norm(cam["fwd"][:2]), 1e-9))
        (png,) = render_views(items, fdir, views=[ang], size=tuple(size), spp=spp, target=ctr, height=h, device=device,
                              log=lambda *a, **k: None, prefix=f"f{i + 1:04d}", elev=elevation, lens=lens, lights=lights, ground="#000000", exposure=exposure, albedo_edge=0.06 if any(len(r) and "N" in r for r in items) else None)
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


def _project(cam, P):
    """world points (render axes, metres) -> (u, v) in the frame, each 0..1 from the top left"""
    rel = np.asarray(P, float) - cam["pos"]
    z = rel @ cam["fwd"]
    return np.stack([(rel @ cam["right"] / (z * cam["tx"]) + 1) / 2, (1 - rel @ cam["up"] / (z * cam["ty"])) / 2], 1)


def callout_view(mech, W, out, inside=("motor*", "battery", "avionics"), anchors=None, size=(1600, 900), spp=48, azimuth=35.0, elevation=12.0,
                 lens=70.0, fill=0.86, shell=0.8, glow=(1.0, 0.45, 0.12), name="callout", device=None, log=print):
    """one textless picture that shows where things are: the outside dimmed, the parts normally hidden inside it drawn through
    it in one bright colour (two renders from the same camera, laid over each other), and the frame position of each anchor so a
    page can put its own numbered marks on top. anchors: {key: part name, or (x, y, z) in machine mm}. Returns
    {"image": png, "points": {key: [u, v]}} with u, v as fractions of the frame from the top left."""
    from phlasma.render import camera
    from PIL import Image
    is_in = lambda n: n in inside or any(n.startswith(h[:-1]) for h in inside if h.endswith("*"))
    outer = _prepare(mech, inside, ())
    inner = {n: [r for sm, _, _ in (p.meta.get("subs") or [(p.mesh, None, ())]) for r in painted(sm, ("clay", glow), ())]
             for n, p in mech.parts.items() if is_in(n)}
    allv = np.vstack([it["V"] for it in _items(mech, W, {**outer, **inner})])
    lo, hi = allv.min(0), allv.max(0)
    ctr = (lo + hi) / 2
    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    h = float((hi - lo).max())
    for _ in range(4):                     # frame height at which every corner of the bounding box sits inside the frame
        cam, _d = camera(ctr, h, azimuth, size, elevation, lens)
        worst = np.abs(_project(cam, corners) - 0.5).max() * 2
        h *= worst / fill
    cam, _d = camera(ctr, h, azimuth, size, elevation, lens)
    tgt = tuple(float(v) for v in (TURN.T @ ctr) * 1000.0)
    kw = dict(frames=[({}, W)], n=1, size=size, spp=spp, still=0, azimuth=azimuth, orbit=0.0, elevation=elevation, target=tgt, height=h * 1000.0, lens=lens,
              device=device, floor=False, log=lambda *a, **k: None)
    a = render(None, out, prep=outer, name=name + "_shell", **kw)
    A = np.asarray(Image.open(os.path.join(a["dir"], "f_0001.png")).convert("RGB"), float)
    if inner:
        b = render(None, out, prep=inner, name=name + "_inside", **kw)
        B = np.asarray(Image.open(os.path.join(b["dir"], "f_0001.png")).convert("RGB"), float)
        m = np.clip(B.max(2, keepdims=True) / 60.0, 0.0, 1.0)
        img = A * shell * (1 - 0.55 * m) + B * m
    else:
        img = A
    img = np.clip(img, 0, 255).astype(np.uint8)
    ys, xs = np.where(img.max(2) > 14)                # trim the empty black around the machine; marks move with it
    pad = int(0.05 * max(size))
    x0, x1, y0, y1 = max(xs.min() - pad, 0), min(xs.max() + pad, size[0]), max(ys.min() - pad, 0), min(ys.max() + pad, size[1])
    png = os.path.join(out, name + ".png")
    Image.fromarray(img[y0:y1, x0:x1]).save(png)
    pts = {}
    for key, a in (anchors or {}).items():
        if isinstance(a, str):
            if a not in mech.parts or a not in W:
                continue
            c = np.asarray(mech.parts[a].mesh.vertices)
            c = (c.min(0) + c.max(0)) / 2
            pw = (W[a][:3, :3] @ c + W[a][:3, 3])
        else:
            pw = np.asarray(a, float)
        u, v = _project(cam, [(TURN @ pw) * 0.001])[0]
        u, v = (u * size[0] - x0) / (x1 - x0), (v * size[1] - y0) / (y1 - y0)
        if 0.02 < u < 0.98 and 0.02 < v < 0.98:
            pts[key] = [round(float(u), 4), round(float(v), 4)]
    log("callout view", png, len(pts), "anchors")
    return {"image": png, "points": pts}

