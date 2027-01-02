"""Shared geometry for 3-axis CAM (planners, simulator, posts): cutter shapes with shank and holder, height fields from meshes, and the grid
cutter-location surface. Simulation only, nothing cut.

Conventions: millimetres, Z up, tool axis = -Z. A tool position is its TIP: the lowest point of the cutter on its axis (also for bull and flat).
Arrays are [iy, ix]; pixel centres at x0 + (ix + 0.5) px. 3-axis from above cannot make undercuts, so a height field loses nothing for the cut itself."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numba as nb
import numpy as np

from .cam import Tool

NOTE = "SIMULATION ONLY. NOT RUN ON ANY MACHINE. Nobody has cut a part with this output; verify on your controller before running."


@dataclass
class Tool3(Tool):
    """end mill with a corner radius: kind "flat" (corner_r 0), "bull" (0 < corner_r < r) or "ball" (corner_r = r). `holder` is a list of
    [z_low, z_high, diameter] cylinders, z measured from the tip with this tool's stickout; shank_d applies from flute_len to the first holder cylinder."""
    corner_r: float = 0.0
    flute_len: float = 20.0
    shank_d: float = 0.0            # 0 = same as d
    holder: list = field(default_factory=list)
    center_cutting: bool = True     # False: must not plunge straight into material
    core_r: float | None = None     # radius of the dead centre when not centre cutting (None: the judge's 0.3 r, its own choice)

    def __post_init__(self):
        if self.kind == "ball":
            self.corner_r = self.r
        if self.kind in ("flat", "endmill"):
            self.corner_r = 0.0
        if not 0.0 <= self.corner_r <= self.r + 1e-9:
            raise ValueError(f"tool {self.id}: corner radius {self.corner_r} outside 0..{self.r}")
        if self.kind == "bull" and not 0 < self.corner_r < self.r:
            raise ValueError(f"tool {self.id}: bull nose needs 0 < corner_r < {self.r}")

    def profile(self, rho):
        """height of the cutter's lower surface above the tip at radius rho (inf outside the cutter)"""
        rho = np.asarray(rho, float)
        rf = self.r - self.corner_r                                 # flat part
        q = np.clip(rho - rf, 0.0, self.corner_r)
        z = self.corner_r - np.sqrt(np.maximum(self.corner_r ** 2 - q * q, 0.0))
        return np.where(rho <= self.r + 1e-9, z, np.inf)

    def body(self):
        """non-cutting cylinders [z_low, radius, name]: shank above the flutes, then the holder"""
        sd = self.shank_d or self.d
        return [(self.flute_len, 0.5 * sd, "shank")] + [(float(z0), 0.5 * float(d), "holder") for z0, _z1, d in self.holder]

    def grown(self, leave):
        """(tool grown by `leave`, tip shift): keeping the real tool `leave` off a surface = touching it with the grown tool, tip_real = tip_grown + leave"""
        return Tool3(self.id, self.d + 2 * leave, self.flutes, "flat" if self.corner_r + leave == 0 else ("ball" if self.kind == "ball" else "bull"),
                     corner_r=self.corner_r + leave), leave


@dataclass
class HeightField:
    x0: float
    y0: float
    px: float
    z: np.ndarray                    # [ny, nx] float64

    @property
    def xc(self):
        return self.x0 + (np.arange(self.z.shape[1]) + 0.5) * self.px

    @property
    def yc(self):
        return self.y0 + (np.arange(self.z.shape[0]) + 0.5) * self.px

    def like(self, z):
        return HeightField(self.x0, self.y0, self.px, np.asarray(z, float))


def grid_for(bounds, px):
    """(x0, y0, nx, ny) covering (xmin, ymin, xmax, ymax)"""
    x0, y0, x1, y1 = bounds
    return x0, y0, int(math.ceil((x1 - x0) / px - 1e-9)), int(math.ceil((y1 - y0) / px - 1e-9))


@nb.njit(cache=True)
def _raster(tri, x0, y0, px, nx, ny, z):
    for t in range(tri.shape[0]):
        ax, ay, az = tri[t, 0]
        bx, by, bz = tri[t, 1]
        cx, cy, cz = tri[t, 2]
        det = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        if abs(det) < 1e-14:
            continue                                                # vertical facet: its edges belong to neighbours
        i0 = max(0, int(math.floor((min(ax, bx, cx) - x0) / px - 0.5)))
        i1 = min(nx - 1, int(math.ceil((max(ax, bx, cx) - x0) / px - 0.5)))
        j0 = max(0, int(math.floor((min(ay, by, cy) - y0) / px - 0.5)))
        j1 = min(ny - 1, int(math.ceil((max(ay, by, cy) - y0) / px - 0.5)))
        for j in range(j0, j1 + 1):
            y = y0 + (j + 0.5) * px
            for i in range(i0, i1 + 1):
                x = x0 + (i + 0.5) * px
                u = ((x - ax) * (cy - ay) - (cx - ax) * (y - ay)) / det
                v = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) / det
                if u >= -1e-9 and v >= -1e-9 and u + v <= 1 + 1e-9:
                    h = az + u * (bz - az) + v * (cz - az)
                    if h > z[j, i]:
                        z[j, i] = h


def height_field(triangles, bounds, px, floor):
    """top surface of a triangle soup (n, 3, 3) sampled at pixel centres; `floor` where no triangle is above the pixel. Undercuts are hidden by
    definition: compare with `undercut_area`."""
    x0, y0, nx, ny = grid_for(bounds, px)
    z = np.full((ny, nx), float(floor))
    _raster(np.ascontiguousarray(triangles, dtype=np.float64), x0, y0, px, nx, ny, z)
    return HeightField(x0, y0, px, z)


def undercut_area(mesh, hf, tol=0.02):
    """area (mm^2) of mesh facets that face down or sit under other material, excluding the bottom plane: not reachable from +Z in this setup"""
    c, n, a = mesh.triangles_center, mesh.face_normals, mesh.area_faces
    i = np.clip(((c[:, 0] - hf.x0) / hf.px).astype(int), 0, hf.z.shape[1] - 1)
    j = np.clip(((c[:, 1] - hf.y0) / hf.px).astype(int), 0, hf.z.shape[0] - 1)
    bottom = c[:, 2] < mesh.bounds[0][2] + 1e-6
    slope = np.hypot(n[:, 0], n[:, 1]) / np.maximum(np.abs(n[:, 2]), 1e-9)
    hidden = c[:, 2] < hf.z[j, i] - tol - 1.5 * hf.px * np.minimum(slope, 1e6)
    return float(a[((n[:, 2] < -1e-3) | (hidden & (n[:, 2] > 1e-3))) & ~bottom].sum())


@nb.njit(cache=True, parallel=True)
def _flat_rows(h, half, out):
    """max of h over a disk given by its rows: half[k] pixels to each side in the rows k up and k down. A running maximum per row (van Herk 1992, Gil and Werman 1993), so that the cost goes with the radius and not with
    its square"""
    ny, nx = h.shape
    out[:] = -1e30
    M = np.empty((ny, nx))
    for k in range(half.shape[0]):
        w = half[k]
        L = 2 * w + 1
        for j in nb.prange(ny):
            n = nx + 2 * w
            f, g = np.empty(n), np.empty(n)
            for i in range(n):
                v = h[j, i - w] if w <= i < nx + w else -1e30
                f[i] = v if i % L == 0 else max(f[i - 1], v)
            for i in range(n - 1, -1, -1):
                v = h[j, i - w] if w <= i < nx + w else -1e30
                g[i] = v if i == n - 1 or (i + 1) % L == 0 else max(g[i + 1], v)
            for i in range(nx):
                M[j, i] = max(g[i], f[i + 2 * w])
        for j in nb.prange(ny):
            if j + k < ny:
                for i in range(nx):
                    out[j, i] = max(out[j, i], M[j + k, i])
            if k and j - k >= 0:
                for i in range(nx):
                    out[j, i] = max(out[j, i], M[j - k, i])


def _dilate(h, di, dj, dz, out):
    """out = max over the offsets (di, dj) of h - dz. An end mill's flat end is the same height all over and goes row by row; the answer is the same number for number"""
    if len(dz) > 60 and dz.min() == dz.max():
        n = int(dj.max())
        half = np.array([int(di[dj == k].max()) for k in range(n + 1)], np.int64)
        if int((2 * half + 1).sum() * 2 - (2 * half[0] + 1)) == len(dz):          # nothing but whole rows, the same up and down
            _flat_rows(h, half, out)
            out -= dz[0]
            return
    _dilate_any(h, di, dj, dz, out)


@nb.njit(cache=True, parallel=True)
def _dilate_any(h, di, dj, dz, out):
    ny, nx = h.shape
    for j in nb.prange(ny):
        for i in range(nx):
            best = -1e30
            for k in range(di.shape[0]):
                a, b = j + dj[k], i + di[k]
                if 0 <= a < ny and 0 <= b < nx:
                    v = h[a, b] - dz[k]
                    if v > best:
                        best = v
            out[j, i] = best


def cl_surface(hf, tool, leave=0.0):
    """lowest gouge-free tip height at every pixel for the sampled surface (grey dilation by the cutter shape), keeping `leave` of stock.
    Error is of the order of the pixel on steep walls: planners that need exact contact use triangles, this is for clearing and checks."""
    t, up = tool.grown(leave) if leave > 0 else (tool, 0.0)
    n = int(math.ceil(t.r / hf.px))
    g = np.arange(-n, n + 1)
    di, dj = np.meshgrid(g, g)
    rho = np.hypot(di, dj) * hf.px
    m = rho <= t.r + 1e-9
    out = np.empty_like(hf.z)
    _dilate(np.ascontiguousarray(hf.z), di[m].astype(np.int64), dj[m].astype(np.int64), t.profile(rho[m]), out)
    return hf.like(out + up)


def demo_dome():
    """analytic test surface, triangles (n, 3, 3): spherical cap R 30 mm, 10 mm high on a flat 60 x 60 x 0 plate (not any private design)"""
    n, half = 240, 30.0
    g = np.linspace(-half, half, n + 1)
    X, Y = np.meshgrid(g, g)
    Z = np.maximum(np.sqrt(np.maximum(30.0 ** 2 - X ** 2 - Y ** 2, 0)) - 20.0, 0.0)
    P = np.stack([X, Y, Z], -1)
    a, b, c, d = P[:-1, :-1], P[:-1, 1:], P[1:, 1:], P[1:, :-1]
    return np.concatenate([np.stack([a, b, c], 2).reshape(-1, 3, 3), np.stack([a, c, d], 2).reshape(-1, 3, 3)])
