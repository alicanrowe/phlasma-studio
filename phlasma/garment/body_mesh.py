"""A body given as a triangle mesh (for example a CC0 MakeHuman body, see body/build_body.py in the IKIYA handoff and
docs/LICENSES.md) in place of the parametric mannequin. Same interface as garment/mannequin.py: field(), joints(),
build_mesh(), so place/drape/fitgate keep working. Units: mesh in metres, z up, faces +Y, wearer's right +X; field in cm.

  mannequin.use_body("path/to/body.npz")      # npz: V (metres), F (tris), joint_names, joint_pos (cm)
The signed-distance grid is built once (unsigned distance to dense surface samples, sign by flood fill from outside)
and cached beside the npz.
"""
import os
import numpy as np

PITCH = 0.5  # cm


class Body:
    def __init__(self, path):
        d = np.load(path)
        self.V, self.F = d["V"].astype(float), d["F"].astype(np.int32)
        self.J = {str(n): p.astype(float) for n, p in zip(d["joint_names"], d["joint_pos"])}
        self.path = path
        self._grid()

    # ---- signed distance grid (cm) -------------------------------------------------------------------------------
    def _grid(self):
        cache = self.path.replace(".npz", f"_sdf{PITCH}.npz")
        lo = np.array([-85.0, -30.0, -4.0]); hi = np.array([85.0, 40.0, 192.0])
        n = np.ceil((hi - lo) / PITCH).astype(int) + 1
        if os.path.exists(cache):
            z = np.load(cache)
            if z["g"].shape == tuple(n):
                self.lo, self.n, self.g = lo, n, z["g"]
                return
        import trimesh
        from scipy import ndimage
        m = trimesh.Trimesh(self.V * 100.0, self.F, process=False)
        pts = m.sample(2500000)
        idx = np.round((pts - lo) / PITCH).astype(int)
        ok = ((idx >= 0) & (idx < n)).all(1)
        wall = np.zeros(n, bool)
        wall[tuple(idx[ok].T)] = True
        d = ndimage.distance_transform_edt(~wall).astype(np.float32) * PITCH
        lab, _ = ndimage.label(~wall)          # 6-connected air: a thin 26-connected shell seals the inside
        outside = lab == lab[0, 0, 0]
        g = np.where(outside, d, -d).astype(np.float32)
        np.savez_compressed(cache, g=g)
        self.lo, self.n, self.g = lo, n, g

    def field(self, p, arm_angle=None):
        from scipy.ndimage import map_coordinates
        p = np.asarray(p, float)
        q = ((p.reshape(-1, 3) - self.lo) / PITCH).T
        out = map_coordinates(self.g, q, order=1, mode="nearest")
        return out.reshape(p.shape[:-1])

    # ---- joints (cm) ---------------------------------------------------------------------------------------------
    def joints(self, arm_angle=None):
        J = {}
        for s, n, nm in ((1, "R", "r"), (-1, "L", "l")):
            sh, el, wr = self.J[f"{nm}-shoulder"], self.J[f"{nm}-elbow"], self.J[f"{nm}-hand"]
            d = (el - sh) / np.linalg.norm(el - sh)
            d2 = (wr - el) / np.linalg.norm(wr - el)
            J[f"shoulder_{n}"], J[f"elbow_{n}"], J[f"wrist_{n}"] = sh, el, wr
            J[f"arm_dir_{n}"], J[f"fore_dir_{n}"] = d, d2
            J[f"hip_{n}"], J[f"knee_{n}"], J[f"ankle_{n}"] = self.J[f"{nm}-upper-leg"], self.J[f"{nm}-knee"], self.J[f"{nm}-ankle"]
        J["nape"] = np.array([0.0, self.J["head"][1] - 6.0, self.J["l-shoulder"][2] + 9.5])
        return J

    def rest_arm_angle(self):
        d = self.joints()["arm_dir_R"]
        return float(np.degrees(np.arccos(-d[2])))

    def arm_weights(self, V):
        J = self.joints()
        W = {}
        for n in ("R", "L"):
            S, E, Wr = J[f"shoulder_{n}"] / 100.0, J[f"elbow_{n}"] / 100.0, J[f"wrist_{n}"] / 100.0
            tip = Wr + (Wr - E) * 0.9
            best = np.full(len(V), 9.0)
            for a, b in ((S, E), (E, Wr), (Wr, tip)):
                ab = b - a
                t = np.clip(((V - a) @ ab) / (ab @ ab), 0, 1)
                best = np.minimum(best, np.linalg.norm(V - (a + t[:, None] * ab), axis=1))
            d = J[f"arm_dir_{n}"]
            t0 = (V - S) @ d
            w = np.clip((t0 + 0.02) / 0.09, 0, 1)
            w = w * w * (3 - 2 * w)
            w *= np.clip((0.095 - best) / 0.015, 0, 1)
            hand = (((V - Wr) @ J[f"fore_dir_{n}"] > 0.0) & (np.linalg.norm(V - Wr, axis=1) < 0.24)
                    & (np.abs(V[:, 0]) > np.abs(S[0])))  # whole hand moves with the arm, thumb and fingertips too
            w = np.where(hand, 1.0, w)
            w *= (np.sign(V[:, 0]) == np.sign(S[0]))
            W[n] = w
        return W

    def mesh(self):
        return self.V.copy(), self.F.copy()
