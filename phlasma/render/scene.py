"""Items -> flat triangle arrays + material table for the PHLASMA path tracer. No Blender, numpy only.

Items are the same dicts core/render.py takes: {"name","V","F","mat","color","smooth","thick","rim_color","curve","radius"}.
"""
import numpy as np

# material kinds
PLAIN, LEATHER, DENIM, WOOD = 0, 1, 2, 3
MAT_COLS = 16  # [0:3] base rgb, 3 rough, 4 metal, 5 coat, 6 coat rough, 7 spec level, 8 kind, 9 cloud scale,
#               10 grain scale, 11 grain strength (m), 12 colour var, 13 rough lo, 14 rough hi, 15 unused


def material(kind, color=None):
    m = np.zeros(MAT_COLS, np.float32)
    m[7] = 0.5
    m[12] = 0.0
    m[13] = m[14] = 0.5
    if kind == "mannequin":
        m[0:3] = (0.9, 0.9, 0.89); m[3] = 0.6; m[13] = m[14] = 0.6
    elif kind == "clay":
        m[0:3] = color if color is not None else (0.6, 0.6, 0.6); m[3] = 0.7; m[13] = m[14] = 0.7
    elif kind == "wood":
        m[0:3] = color if color is not None else (0.35, 0.18, 0.1); m[3] = 0.5; m[5] = 0.35; m[6] = 0.25
        m[13] = m[14] = 0.5
    elif kind == "metal":
        m[0:3] = color if color is not None else (0.9, 0.75, 0.45); m[4] = 1.0; m[3] = 0.25; m[13] = m[14] = 0.25
    elif kind == "paint":      # satin aircraft paint: soft sheen under a thin clear coat
        m[0:3] = color if color is not None else (0.2, 0.21, 0.23); m[3] = 0.42; m[5] = 0.3; m[6] = 0.32; m[13] = m[14] = 0.42
    elif kind == "gloss":      # glazing, lenses, polished clear coat
        m[0:3] = color if color is not None else (0.01, 0.012, 0.015); m[3] = 0.3; m[5] = 1.0; m[6] = 0.12; m[13] = m[14] = 0.3
    elif kind == "anod":       # bead-blasted, anodised metal
        m[0:3] = color if color is not None else (0.3, 0.31, 0.33); m[4] = 1.0; m[3] = 0.42; m[13] = m[14] = 0.42
    elif kind == "rubber":
        m[0:3] = color if color is not None else (0.02, 0.02, 0.022); m[3] = 0.85; m[7] = 0.3; m[13] = m[14] = 0.85
    elif kind == "matte":
        m[0:3] = color if color is not None else (0.05, 0.05, 0.055); m[3] = 0.8; m[7] = 0.35; m[13] = m[14] = 0.8
    elif kind == "denim":
        c = color if color is not None else (0.045, 0.054, 0.080)
        m[0:3] = c; m[3] = 0.88; m[13] = m[14] = 0.88; m[7] = 0.25; m[8] = DENIM; m[9] = 9.0
        m[10] = 260.0; m[11] = 0.0003; m[12] = 0.18
    else:  # leather: cloudy hand-dye colour, grain bump, waxy sheen (same numbers as core/render._mat)
        c = color if color is not None else (0.16, 0.022, 0.026)
        m[0:3] = c; m[8] = LEATHER; m[9] = 6.0; m[10] = 900.0; m[11] = 1.1e-4
        m[12] = 0.35; m[13] = 0.52; m[14] = 0.78; m[5] = 0.04; m[6] = 0.5; m[7] = 0.35
    return m


def vertex_normals(V, F):
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    N = np.zeros_like(V)
    for k in range(3):
        np.add.at(N, F[:, k], fn)
    n = np.linalg.norm(N, axis=1, keepdims=True)
    return N / np.maximum(n, 1e-20)


def solidify(V, F, thick, offset=1.0):
    """Blender-style solidify (offset +1 = along the normal). Returns V2, F2, rim face indices."""
    N = vertex_normals(V, F)
    nv = len(V)
    V2 = np.vstack([V, V + N * thick * offset])
    F2 = [F, F[:, ::-1] + nv]
    e = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    key = np.sort(e, axis=1)
    _, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    bnd = e[cnt[inv.ravel()] == 1]
    rim = []
    for a, b in bnd:  # directed edge a->b of the top surface; the rim wall faces away from the surface interior
        rim.append((a, b, b + nv)); rim.append((a, b + nv, a + nv))
    rim = np.array(rim, int).reshape(-1, 3)
    return V2, np.vstack(F2 + [rim]), len(F) * 2, len(rim)


def tubes(polys, r, sides=6):
    Vs, Fs, o = [], [], 0
    for P in polys:
        P = np.asarray(P, float)
        if len(P) < 2:
            continue
        T = np.gradient(P, axis=0)
        T /= np.maximum(np.linalg.norm(T, axis=1, keepdims=True), 1e-12)
        a = np.array([0.0, 0.0, 1.0]) if abs(T[0, 2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        U = np.cross(T[0], a); U /= np.linalg.norm(U)
        ring = []
        for k in range(len(P)):  # parallel transport
            if k:
                U = U - T[k] * (U @ T[k]); n_ = np.linalg.norm(U)
                U = U / n_ if n_ > 1e-9 else np.cross(T[k], a)
            W = np.cross(T[k], U)
            ang = np.linspace(0, 2 * np.pi, sides, endpoint=False)
            ring.append(P[k] + r * (np.outer(np.cos(ang), U) + np.outer(np.sin(ang), W)))
        ring = np.array(ring)
        Vs.append(ring.reshape(-1, 3))
        for k in range(len(P) - 1):
            for s in range(sides):
                s2 = (s + 1) % sides
                a0, b0, a1, b1 = o + k * sides + s, o + k * sides + s2, o + (k + 1) * sides + s, o + (k + 1) * sides + s2
                Fs += [(a0, b0, b1), (a0, b1, a1)]
        o += len(P) * sides
    if not Vs:
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    return np.vstack(Vs), np.array(Fs, int)


class Scene:
    def __init__(self):
        self.P, self.F, self.N, self.mat_id, self.smooth, self.mats, self.names = [], [], [], [], [], [], []
        self.obj, self.cur_obj = [], 0
        self._o = 0

    def add(self, V, F, m, smooth=True, name="", N=None):
        V = np.asarray(V, np.float64); F = np.asarray(F, np.int64)
        if len(F) == 0:
            return
        if N is not None:          # the caller's own shading normals (crease-aware CAD meshes)
            N = np.asarray(N, np.float64)
        else:
            N = vertex_normals(V, F) if smooth else np.zeros_like(V)
        self.P.append(V); self.N.append(N); self.F.append(F + self._o); self._o += len(V)
        self.mat_id.append(np.full(len(F), m, np.int32)); self.smooth.append(np.full(len(F), 1 if smooth else 0, np.int32))
        self.names.append(name)
        self.obj.append(np.full(len(F), self.cur_obj, np.int32))

    def add_item(self, it):
        self.cur_obj += 1  # one id per item, so seams show where parts meet
        if not isinstance(it, dict):  # trimesh
            it = {"name": "mesh", "V": np.asarray(it.vertices), "F": np.asarray(it.faces), "mat": "clay"}
        if "curve" in it:
            polys = it["curve"] if isinstance(it["curve"], (list, tuple)) else [it["curve"]]
            V, F = tubes(polys, it.get("radius", 0.001))
            self.add(V, F, self._mat(it), True, it.get("name", "curve"))
            return
        V, F = np.asarray(it["V"], float), np.asarray(it["F"], int)
        smooth = it.get("smooth", True)
        if it.get("thick"):
            V2, F2, n_face, n_rim = solidify(V, F, it["thick"])
            mid = self._mat(it)
            if it.get("rim_color"):
                rimm = material(it.get("mat", "clay"), it["rim_color"]); rimm[5] = 0.25
                rid = self._push(rimm)
                self.add(V2, F2[:n_face], mid, smooth, it.get("name", ""))
                self.add(V2, F2[n_face:], rid, False, it.get("name", "") + ":rim")
            else:
                self.add(V2, F2, mid, smooth, it.get("name", ""))
            return
        self.add(V, F, self._mat(it), smooth, it.get("name", ""), it.get("N"))

    def _push(self, m):
        self.mats.append(m)
        return len(self.mats) - 1

    def _mat(self, it):
        return self._push(material(it.get("mat", "clay"), it.get("color")))

    def finalize(self):
        return {"P": np.vstack(self.P).astype(np.float32), "N": np.vstack(self.N).astype(np.float32),
                "F": np.vstack(self.F).astype(np.int32), "mat_id": np.concatenate(self.mat_id),
                "smooth": np.concatenate(self.smooth), "obj": np.concatenate(self.obj), "mats": np.vstack(self.mats).astype(np.float32)}
