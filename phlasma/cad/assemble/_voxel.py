"""Mesh loading, pull-direction parsing and voxel rasterising used by the assembly animator.

Vendored from the K mold skill's moldcheck.py (same author, MIT); only the pieces the
animator needs. Parts are rasterised by z-ray parity, so each part must be a watertight solid.
"""
import glob, math, os, re
import numpy as np
import trimesh

# ---------------------------------------------------------------- loading
def load_parts(path, units):
    scale = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}[units]
    parts = {}
    if os.path.isdir(path):
        files = sorted(glob.glob(os.path.join(path, "*.stl")) + glob.glob(os.path.join(path, "*.STL")))
        for f in files:
            m = trimesh.load(f, force="mesh", process=True)
            parts[os.path.splitext(os.path.basename(f))[0]] = m
    else:
        sc = trimesh.load(path, force="scene")
        for node in sc.graph.nodes_geometry:
            T, gname = sc.graph[node]
            m = sc.geometry[gname].copy()
            m.apply_transform(T)
            parts[node] = m
    for k, m in parts.items():
        if scale != 1.0:
            m.apply_scale(scale)
    return parts


def to_z_up(parts, up):
    if up == "z":
        return
    # glTF is Y up: (x, y, z) -> (x, -z, y)
    R = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], float)
    for m in parts.values():
        m.apply_transform(R)


def pull_of(name, spec_parts):
    for pat, cfg in spec_parts.items():
        if re.search(pat, name) and "pull" in cfg:
            return parse_pull(cfg["pull"])
    m = re.search(r"pull_(-?\d+(?:\.\d+)?)_deg", name)
    if m:
        a = math.radians(float(m.group(1)))
        return np.array([math.cos(a), math.sin(a), 0.0])
    if re.search(r"pull_up", name):
        return np.array([0, 0, 1.0])
    if re.search(r"pull_down", name):
        return np.array([0, 0, -1.0])
    return None


def parse_pull(p):
    if isinstance(p, str):
        if p == "up":
            return np.array([0, 0, 1.0])
        if p == "down":
            return np.array([0, 0, -1.0])
        p = float(p)
    if isinstance(p, (int, float)):
        a = math.radians(p)
        return np.array([math.cos(a), math.sin(a), 0.0])
    v = np.array(p, float)
    return v / np.linalg.norm(v)


def cfg_of(name, spec_parts):
    """the first entry of the job's "parts" that names a role for this part"""
    return next((c for p, c in spec_parts.items() if re.search(p, name) and "role" in c), {})


def role_of(name, spec_parts):
    for pat, cfg in spec_parts.items():
        if re.search(pat, name) and "role" in cfg:
            return cfg["role"]
    return "mold"

# ---------------------------------------------------------------- voxels
class Grid:
    def __init__(self, lo, hi, res, pad):
        self.res = res
        self.lo = np.asarray(lo, float) - pad
        hi = np.asarray(hi, float) + pad
        self.n = np.ceil((hi - self.lo) / res).astype(int)
        # jitter keeps rays off exact vertices and edges
        self.off = np.array([0.5 + 0.01237, 0.5 + 0.00731, 0.5])

    def centers(self, axis):
        return self.lo[axis] + (np.arange(self.n[axis]) + self.off[axis]) * self.res

    def z_of(self, iz):
        return self.lo[2] + (iz + 0.5) * self.res

    def index(self, p):
        return tuple(np.floor((np.asarray(p) - self.lo) / self.res).astype(int)[::-1])  # (iz, iy, ix)


def rasterize(mesh, grid):
    """Return bool array [nz, ny, nx] of voxel centres inside the watertight mesh (z-ray parity)."""
    nx, ny, nz = grid.n
    res = grid.res
    occ_diff = np.zeros((ny, nx, nz + 1), np.int16)
    tri = mesh.triangles  # (T,3,3)
    xs0 = grid.lo[0] + grid.off[0] * res
    ys0 = grid.lo[1] + grid.off[1] * res
    tx, ty = tri[:, :, 0], tri[:, :, 1]
    ix0 = np.ceil((tx.min(1) - xs0) / res).astype(int)
    ix1 = np.floor((tx.max(1) - xs0) / res).astype(int)
    iy0 = np.ceil((ty.min(1) - ys0) / res).astype(int)
    iy1 = np.floor((ty.max(1) - ys0) / res).astype(int)
    keep = (ix1 >= ix0) & (iy1 >= iy0)
    hits_c, hits_z = [], []
    span = np.maximum(ix1 - ix0 + 1, iy1 - iy0 + 1)
    for S in sorted(set(np.clip(span[keep], 1, None).tolist())):
        sel = np.where(keep & (span == S))[0]
        if len(sel) == 0:
            continue
        for chunk in np.array_split(sel, max(1, len(sel) * S * S // 2_000_000 + 1)):
            t = tri[chunk]
            gx = ix0[chunk][:, None, None] + np.arange(S)[None, :, None]
            gy = iy0[chunk][:, None, None] + np.arange(S)[None, None, :]
            gx, gy = np.broadcast_arrays(gx, gy)
            px = xs0 + gx * res
            py = ys0 + gy * res
            a, b, c = t[:, 0], t[:, 1], t[:, 2]
            v0x = (b[:, 0] - a[:, 0])[:, None, None]; v0y = (b[:, 1] - a[:, 1])[:, None, None]
            v1x = (c[:, 0] - a[:, 0])[:, None, None]; v1y = (c[:, 1] - a[:, 1])[:, None, None]
            wx = px - a[:, 0][:, None, None]; wy = py - a[:, 1][:, None, None]
            den = v0x * v1y - v1x * v0y
            with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
                u = (wx * v1y - v1x * wy) / den
                v = (v0x * wy - wx * v0y) / den
            u = np.nan_to_num(u, nan=-1, posinf=-1, neginf=-1); v = np.nan_to_num(v, nan=-1, posinf=-1, neginf=-1)
            inside = (u >= 0) & (v >= 0) & (u + v <= 1) & (np.abs(den) > 1e-12)
            inside &= (gx >= 0) & (gx < nx) & (gy >= 0) & (gy < ny)
            if not inside.any():
                continue
            z = a[:, 2][:, None, None] + u * (b[:, 2] - a[:, 2])[:, None, None] + v * (c[:, 2] - a[:, 2])[:, None, None]
            hits_c.append((gy[inside] * nx + gx[inside]).astype(np.int64))
            hits_z.append(z[inside])
    out = np.zeros((nz, ny, nx), bool)
    if not hits_c:
        return out, 0
    col = np.concatenate(hits_c); zz = np.concatenate(hits_z)
    order = np.lexsort((zz, col))
    col, zz = col[order], zz[order]
    # drop exact duplicate hits (shared edges)
    dup = np.r_[False, (col[1:] == col[:-1]) & (np.abs(zz[1:] - zz[:-1]) < 1e-7)]
    col, zz = col[~dup], zz[~dup]
    ucol, start, cnt = np.unique(col, return_index=True, return_counts=True)
    odd = cnt % 2 == 1
    bad_cols = int(odd.sum())
    good = np.repeat(~odd, cnt)
    col, zz = col[good], zz[good]
    z0 = zz[0::2]; z1 = zz[1::2]; c = col[0::2]
    zc0 = grid.lo[2] + grid.off[2] * res
    i0 = np.clip(np.ceil((z0 - zc0) / res).astype(int), 0, nz)
    i1 = np.clip(np.floor((z1 - zc0) / res).astype(int) + 1, 0, nz)
    ok = i1 > i0
    cy, cx = np.divmod(c[ok], nx)
    np.add.at(occ_diff, (cy, cx, i0[ok]), 1)
    np.add.at(occ_diff, (cy, cx, i1[ok]), -1)
    filled = np.cumsum(occ_diff[:, :, :nz], axis=2) > 0
    return np.transpose(filled, (2, 0, 1)), bad_cols


