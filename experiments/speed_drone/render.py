"""Textless black-background renders of the B-rep: own painter's-algorithm shader on matplotlib, no labels in the picture
(labels live in the HTML sheet, per the black-background and text-in-HTML rules)."""
import math

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import PolyCollection

PALETTE = {"fuselage": (0.74, 0.76, 0.78), "pylon": (0.62, 0.64, 0.66), "pod": (0.30, 0.32, 0.34), "prop": (0.86, 0.87, 0.88)}


def tess(shape, tol=0.35):
    v, f = shape.tessellate(tol, 0.25)
    V = np.array([[p.X, p.Y, p.Z] for p in v], float)
    return V, np.array(f, int)


def view(az, el):
    a, e = math.radians(az), math.radians(el)
    fwd = np.array([math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)])
    right = np.cross([0, 0, 1], fwd); right /= np.linalg.norm(right)
    up = np.cross(fwd, right)
    return np.stack([right, up, fwd])


def _normals(V, F):
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    key = np.round(V, 2)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    acc = np.zeros((inv.max() + 1, 3))
    for k in range(3):
        np.add.at(acc, inv[F[:, k]], fn)
    n = acc[inv]
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def render(parts, path, az=-35, el=18, size=(2000, 1000), zoom=1.0, ss=2):
    """z-buffer render with smooth normals and a key/fill/rim rig on black. no text anywhere in the picture."""
    from phlasma.cad.preview import _raster
    R = view(az, el)
    Ps, Fs, Ns, ids, cols = [], [], [], [], []
    off = 0
    for j, (name, shp) in enumerate(parts.items()):
        V, F = tess(shp)
        N = _normals(V, F)
        Ps.append(V); Fs.append(F + off); Ns.append(N); off += len(V)
        ids.append(np.full(len(F), j, np.int32))
        cols.append(next(c for k, c in PALETTE.items() if name.startswith(k)))
    P, F, N, pid, cols = np.vstack(Ps), np.vstack(Fs).astype(np.int64), np.vstack(Ns), np.concatenate(ids), np.array(cols)
    # R rows: right, up, fwd (direction camera looks). camera space z toward camera = -fwd
    Rc = np.stack([R[0], R[1], -R[2]])
    Q, NQ = P @ Rc.T, N @ Rc.T
    W, H = size[0] * ss, size[1] * ss
    lo, hi = Q.min(0), Q.max(0)
    span = max((hi - lo)[0], (hi - lo)[1] * size[0] / size[1]) * 1.08 / zoom
    sc = W / span
    c = (lo + hi) / 2
    X = np.empty_like(Q)
    X[:, 0] = (Q[:, 0] - c[0]) * sc + W / 2
    X[:, 1] = (c[1] - Q[:, 1]) * sc + H / 2
    X[:, 2] = Q[:, 2]
    Z = np.full((H, W), -1e30); NB = np.zeros((H, W, 3)); ID = np.full((H, W), -1, np.int32)
    _raster(X, F, NQ, pid, W, H, Z, NB, ID)
    mask = ID >= 0
    n = NB / np.maximum(np.linalg.norm(NB, axis=2, keepdims=True), 1e-9)
    n = np.where((n[..., 2:3] < 0), -n, n)                      # two-sided
    key = np.array([-0.45, 0.60, 0.65]); key /= np.linalg.norm(key)
    fill = np.array([0.7, -0.1, 0.5]); fill /= np.linalg.norm(fill)
    lam, fil = np.clip(n @ key, 0, 1), np.clip(n @ fill, 0, 1)
    rim = (1 - np.clip(n[..., 2], 0, 1)) ** 2.5
    base = cols[np.clip(ID, 0, None)]
    hv = key + np.array([0, 0, 1.0]); hv /= np.linalg.norm(hv)
    spec = np.clip(n @ hv, 0, 1) ** 38
    img = np.clip(base * (0.16 + 0.62 * lam + 0.16 * fil + 0.38 * rim)[..., None] + 0.30 * spec[..., None], 0, 1)
    img[~mask] = 0.0
    out = img.reshape(size[1], ss, size[0], ss, 3).mean((1, 3))
    from PIL import Image
    Image.fromarray((out * 255).astype(np.uint8)).save(path)
