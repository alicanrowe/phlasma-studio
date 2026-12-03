"""Target shapes to design backwards from. `torso_tube` is a stand-in for a body-fitted shell (waist-length, with a
chest bulge and a hollow at the waist so it is NOT developable); a real job passes panels cut from the body mesh."""
import numpy as np


def _grid_faces(nu, nv):
    F = []
    for i in range(nu - 1):
        for j in range(nv - 1):
            a = i * nv + j; b = a + 1; c = a + nv; d = c + 1
            F += [[a, c, b], [b, c, d]]
    return np.array(F)


def torso_tube(cuts=(np.pi / 2, 3 * np.pi / 2), n_per=13, n_z=33, a=170.0, b=110.0, height=520.0, bulge=38.0):
    """A closed elliptic shell cut into panels at the given angles (theta, radians, increasing, theta=0 is the front
    centre). Adjacent panels share a seam; the last wraps to the first. Returns panels, seams (see seamfit.Layout)."""
    def surf(th, z):
        zz = z / height
        r = 1.0 + bulge / b * np.exp(-((zz - 0.68) / 0.16) ** 2) * np.cos(th) ** 2 - 0.10 * np.exp(-((zz - 0.30) / 0.14) ** 2)
        return np.stack([a * r * np.sin(th), b * r * np.cos(th) * np.where(np.cos(th) > 0, 1.0, 0.8), z], -1)
    c = list(cuts)
    edges = [c[i % len(c)] + (2 * np.pi if i >= len(c) else 0) for i in range(len(c) + 1)]
    panels = []
    for k in range(len(c)):
        t0, t1 = edges[k], edges[k + 1]
        n_th = max(5, int(round(n_per * (t1 - t0) / (np.pi / 2))) + 1)
        th, z = np.meshgrid(np.linspace(t0, t1, n_th), np.linspace(0, height, n_z), indexing="ij")
        panels.append(dict(name=f"panel{k}", V=surf(th, z).reshape(-1, 3), F=_grid_faces(n_th, n_z), n_th=n_th))
    col = lambda p, i: np.arange(n_z) + i * n_z
    seams = []
    for k in range(len(c)):
        nxt = (k + 1) % len(c)
        seams.append((k, col(panels[k], panels[k]["n_th"] - 1), nxt, col(panels[nxt], 0)))
    return panels, seams
