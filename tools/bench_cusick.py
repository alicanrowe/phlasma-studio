"""Cusick drape test of the cloth sim against published measurements. Simulation only.

Source: Yun & Yun (2023), "Fashion and Textiles" 10:35, doi 10.1186/s40691-023-00355-7 (CC BY 4.0), Table 1(a), read 1 Jan 2027 from the publisher's PDF.
Drape coefficient: ISO 9073-9:2008, specimen radius 15 cm on a 9 cm disk. Bending: cantilever tester, ISO 9073-7:1995, column "M (moving distance)", warp and weft.
The table prints no unit for M; 29-71 is read as the overhang in mm (INFERRED: cm or inches would be impossible cloth). Bending length c = M / 2 and
flexural rigidity G = w g c^3 (ISO 9073-7 / Peirce), G from the mean of the warp and weft c^3. PHLASMA's cloth is isotropic in bending.

    PYTHONPATH=. python3 tools/bench_cusick.py [--h 0.01] [--only R1 R3] [--mode quadratic|cross]"""
import argparse
import os
import sys
import time

import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# code: (drape coefficient %, g/m2, M warp, M weft)
TABLE = {"R1": (21.86, 62.8, 29, 27), "R2": (34.70, 158.4, 31, 29), "R3": (47.75, 200.0, 39, 34), "R4": (78.43, 232.3, 44, 71), "R5": (94.73, 305.1, 54, 37),
         "R12": (26.66, 102.0, 39, 33), "R23": (37.54, 192.3, 45, 45), "R34": (52.68, 207.0, 41, 47), "R45": (86.41, 281.0, 55, 33)}
R, B, GRAV = 0.15, 0.09, 9.81


def disk(h):
    from scipy.spatial import Delaunay
    P = [[0.0, 0.0]]
    for k in range(1, int(round(R / h)) + 1):
        r, n = k * R / round(R / h), 6 * k
        a = 2 * np.pi * (np.arange(n) + 0.5 * (k % 2)) / n
        P += np.c_[r * np.cos(a), r * np.sin(a)].tolist()
    P = np.array(P)
    return P, Delaunay(P).simplices.astype(int)


def dc(X, T):
    a = unary_union([p for p in (Polygon(X[t, :2]) for t in T) if p.area > 1e-12]).area
    return 100 * (a - np.pi * B ** 2) / (np.pi * R ** 2 - np.pi * B ** 2)


def run(w, G, h, mode, t_end, dt=1 / 960, iters=20):
    from phlasma.garment.fabric_calib import CLOTH_Q_SCALE
    from phlasma.garment.sim_xpbd import Cloth
    uv, T = disk(h)
    X = np.c_[uv, np.zeros(len(uv))]
    X[:, 2] += np.random.default_rng(0).normal(0, 2e-4, len(X))     # lets folds start
    bV, bF = np.array([[0, 0, -50.0], [1, 0, -50], [0, 1, -50]]), np.array([[0, 1, 2]])
    kw = dict(bending="quadratic", G=G * CLOTH_Q_SCALE) if mode == "quadratic" else {}
    cl = Cloth(X, uv, T, np.zeros(len(uv), int), np.zeros((0, 2), int), bV, bF, density=w, device="cpu", log=lambda *a, **k: None, **kw)
    cl.pin(np.flatnonzero(np.hypot(*uv.T) <= B + 1e-6))
    hist = []
    for k in range(int(t_end / dt)):
        cl.step(dt, iters=iters, g=-GRAV, damp=0.985 if k * dt < 0.6 * t_end else 0.95, self_r=0.0, thick=0.0, mu=0.0, pair_collide=False)
        if k % 96 == 95:
            hist.append(dc(cl.positions(), T))
    return hist


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--h", type=float, default=0.01)
    a.add_argument("--only", nargs="*")
    a.add_argument("--mode", default="quadratic", choices=("quadratic", "cross"))
    a.add_argument("--t", type=float, default=1.5)
    o = a.parse_args()
    err = []
    for k in o.only or TABLE:
        d, g, m1, m2 = TABLE[k]
        w = g / 1000
        c3 = ((m1 / 2000) ** 3 + (m2 / 2000) ** 3) / 2
        t = time.time()
        q = run(w, w * GRAV * c3, o.h, o.mode, o.t)
        err.append(q[-1] - d)
        print(f"{k:4s} G={w * GRAV * c3:.2e} N*m c={1000 * c3 ** (1 / 3):.1f} mm  measured DC {d:.1f} %  sim {q[-1]:.1f} %  (0.1 s earlier {q[-2]:.1f})  {time.time() - t:.0f} s", flush=True)
    print(f"{o.mode}: mean error {np.mean(err):+.1f}, mean absolute error {np.mean(np.abs(err)):.1f} points of DC over {len(err)} fabrics")


if __name__ == "__main__":
    main()
