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
# Arms-down pose (ArmsDown): degrees at the end of the path. up/fore = angle from vertical in the front view, flex = forearm
# forward of vertical, palm = how far the palm turns back from facing the thigh, curl = finger bend per knuckle. gap = mm kept clear
# between the inner arm and the side of the chest (two hides plus the solver's 4 mm per surface need about 12).
ARMS_DOWN = dict(up=8.0, fore=8.0, flex=12.0, palm=10.0, curl=(6.0, 10.0, 8.0), spread=0.3, shoulder_blend=0.5, gap=14.0)


def _sstep(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def _quat(axis, ang):
    return np.r_[np.cos(ang / 2), np.sin(ang / 2) * np.asarray(axis)]


def _qmul(a, b):
    w0, x0, y0, z0 = np.moveaxis(np.asarray(a), -1, 0)
    w1, x1, y1, z1 = np.moveaxis(np.asarray(b), -1, 0)
    return np.stack([w0 * w1 - x0 * x1 - y0 * y1 - z0 * z1, w0 * x1 + x0 * w1 + y0 * z1 - z0 * y1,
                     w0 * y1 - x0 * z1 + y0 * w1 + z0 * x1, w0 * z1 + x0 * y1 - y0 * x1 + z0 * w1], -1)


def _qrot(q, v):
    t = 2 * np.cross(q[..., 1:], v)
    return v + q[..., :1] * t + np.cross(q[..., 1:], t)


def _arc(a, b):
    """(unit axis, angle) of the shortest rotation taking unit vector a to b."""
    c = np.cross(a, b)
    n = np.linalg.norm(c)
    return (c / n if n > 1e-9 else np.array([1.0, 0, 0])), float(np.arctan2(n, a @ b))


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
        tmp = f"{cache[:-4]}.{os.getpid()}.tmp.npz"      # written aside and moved in: runs that share a body start together and must not mix their writes
        np.savez_compressed(tmp, g=g)
        os.replace(tmp, cache)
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

    def arms_down(self, V, s, **kw):
        """V (this body's vertices first, any collider vertices after them) with both arms at path position s (0 = rest, 1 = down)."""
        key = repr(sorted(kw.items()))
        if getattr(self, "_down", (None,))[0] != key:
            self._down = (key, ArmsDown(self, **kw))
        out = np.array(V, float)
        n = len(self.V)
        out[:n] = self._down[1](out[:n], s)
        return out

    def mesh(self):
        return self.V.copy(), self.F.copy()


class ArmsDown:
    """Arms lowered to the sides along one smooth path: the shoulder swings, the elbow straightens, the forearm rolls until the
    palm faces the thigh, the fingers close. Every joint is a turn about a fixed axis in its parent's rest frame by s times its
    final angle, so the path is continuous and its speed is that of s. Skinned with dual quaternions (a linear blend loses volume
    at the shoulder and in the rolled forearm); the shoulder weights are harmonic on the skin, so nothing steps at the armpit."""

    def __init__(self, body, **kw):
        bad = set(kw) - set(ARMS_DOWN)
        if bad:
            raise ValueError(f"unknown arms-down setting {sorted(bad)}; known: {sorted(ARMS_DOWN)}")
        self.o = {**ARMS_DOWN, **kw}
        self.side = {n: self._rig(body, n) for n in ("R", "L")}
        for n, R in self.side.items():
            self._clear(body, R, 1.0 if n == "R" else -1.0)

    KEYS = 17                                                        # path positions at which the clearance is solved

    def _clear(self, body, R, sg):
        """Flesh gives way where arm and chest close on each other: both skins are pressed apart sideways, half each and spread
        smoothly, until `gap` is open. Skin that was already close at rest (the armpit fold itself) is asked for less, down to
        nothing at the fold. Solved at KEYS path positions, each started from the last, and interpolated between them."""
        from scipy import sparse
        from scipy.spatial import cKDTree
        V, F, need = body.V, body.F, self.o["gap"] / 1000.0
        R["J"], R["off"] = np.zeros(0, int), None
        if need <= 0:
            return
        w = np.zeros(len(V))
        w[R["I"]] = 1 - R["W"][:, 0]
        S = R["bones"][0][1]
        near = (V[:, 0] * sg > 0.06) & (np.linalg.norm(V - S, axis=1) < 0.36)
        J = np.flatnonzero(near)
        f = F[near[F].all(1)]
        loc = np.full(len(V), -1)
        loc[J] = np.arange(len(J))
        f = loc[f]
        bary = np.array([[i, j, 4 - i - j] for i in range(5) for j in range(5 - i)]) / 4.0          # ~3 mm samples on each face
        ns = len(f) * len(bary)
        M = sparse.csr_matrix((np.tile(bary.ravel(), len(f)), (np.repeat(np.arange(ns), 3), np.repeat(f[:, None], len(bary), 1).ravel())),
                              (ns, len(J)))
        e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
        A = sparse.coo_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), (len(J),) * 2).tocsr()
        A = sparse.diags(1 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
        rim = np.zeros(len(V), bool)                                 # skin next to the patch edge stays put
        rim[F[(near[F].any(1)) & ~near[F].all(1)]] = True
        keep = ~rim[J]
        C = M.tocoo()
        big = C.data > 0.3
        P0, ws = M @ V[J], M @ w[J]
        arm, body_ = np.flatnonzero(ws > 0.6), np.flatnonzero(ws < 0.4)
        nrm = lambda X: np.repeat(np.cross(X[f[:, 1]] - X[f[:, 0]], X[f[:, 2]] - X[f[:, 0]]), len(bary), 0)
        off, u = [], np.zeros((len(J), 1))                           # u = outward shift of each vertex along x
        ex = np.array([[sg, 0.0, 0.0]])
        for s in np.linspace(0, 1, self.KEYS):
            X = self._skin(V, s, R)[J]
            for _ in range(60):
                Y = X + u * ex
                n = nrm(Y)[:, 0] * sg
                a, b = arm[n[arm] < 0], body_[n[body_] > 0]          # inner arm and outer chest
                P = M @ Y
                D = cKDTree(P[a]).sparse_distance_matrix(cKDTree(P[b]), need + 0.02, output_type="coo_matrix")
                ia, ib = a[D.row], b[D.col]
                rest = np.linalg.norm(P0[ia] - P0[ib], axis=1)
                side = np.where((P[ia, 0] - P[ib, 0]) * sg > 0, D.data, -D.data)       # past each other counts as negative
                d = np.minimum(need, need * _sstep(rest, 0.015, 0.045)) - side
                d[rest < 0.015] = 0
                if not len(d) or d.max() < 3e-4:
                    break
                push = np.zeros(ns)
                np.maximum.at(push, ia, d)
                np.maximum.at(push, ib, d)
                push[ws < 0.5] *= -1
                hi, lo = np.zeros(len(J)), np.zeros(len(J))          # a vertex takes the largest push among its samples
                np.maximum.at(hi, C.col[big], push[C.row[big]])
                np.minimum.at(lo, C.col[big], push[C.row[big]])
                v = (hi + lo) * keep
                for _ in range(3):
                    v = (0.4 * v + 0.6 * (A @ v)) * keep
                u = u + 0.5 * v[:, None]
            off.append(u[:, 0].copy())
        off = np.array(off)
        R["J"], R["off"], R["ex"] = J, off - off[0], ex

    def _rig(self, body, n):
        o, V, J = self.o, body.V, body.joints()
        sg, nm = (1.0, "r") if n == "R" else (-1.0, "l")
        rad = np.radians
        S, E, H = (J[f"{k}_{n}"] / 100.0 for k in ("shoulder", "elbow", "wrist"))
        du, df = J[f"arm_dir_{n}"], J[f"fore_dir_{n}"]
        unit = lambda v: v / np.linalg.norm(v)
        K = lambda f, j: body.J[f"{nm}-finger-{f}-{j}"] / 100.0
        bones = []                                                   # (parent, pivot, axis, angle), all in the rest pose
        ax_u, an_u = _arc(du, np.array([sg * np.sin(rad(o["up"])), 0.0, -np.cos(rad(o["up"]))]))
        bones.append((-1, S, ax_u, an_u))                            # 0 upper arm
        inv_u = _quat(ax_u, -an_u)
        tgt = unit(np.array([sg * np.tan(rad(o["fore"])), np.tan(rad(o["flex"])), -1.0]))
        ax_e, an_e = _arc(df, _qrot(inv_u, tgt))
        bones.append((0, E, ax_e, an_e))                             # 1 forearm, not rolled
        # roll: palm normal (out of the palm) against the direction to the thigh, both square to the forearm
        palm = np.cross(K(3, 1) - H, K(5, 1) - K(2, 1)) * sg
        if palm @ (K(1, 4) + K(3, 4) - 2 * K(3, 1)) < 0:             # fingers and thumb bend to the palm side
            palm = -palm
        inv = lambda v: _qrot(_quat(ax_e, -an_e), _qrot(inv_u, v))
        want = inv(np.array([-sg * np.cos(rad(o["palm"])), -np.sin(rad(o["palm"])), 0.0]))
        flat = lambda v: unit(v - (v @ df) * df)
        a, b = flat(palm), flat(want)
        bones.append((1, H, df, float(np.arctan2(np.cross(a, b) @ df, a @ b))))   # 2 hand and the rolled end of the forearm
        self.roll_deg = float(np.degrees(bones[-1][3]))
        palm = unit(palm)
        mid = unit(K(3, 2) - K(3, 1))
        for f in (2, 3, 4, 5):
            d = unit(K(f, 2) - K(f, 1))
            p = lambda v: unit(v - (v @ palm) * palm)
            x, y = p(d), p(mid)
            close = float(np.arctan2(np.cross(x, y) @ palm, x @ y)) * (1 - o["spread"])
            hinge = unit(np.cross(d, palm))
            bones.append((2, K(f, 1), palm, close))
            for j in (1, 2, 3):
                bones.append((len(bones) - 1, K(f, j), hinge, rad(o["curl"][j - 1])))
        # weights: cumulative along the chain, so each row sums to w (the arm share); the torso takes 1 - w
        w = self._shoulder(body, S, E, H, du, df, sg)
        I = np.flatnonzero(w > 1e-6)
        P = V[I]
        W = np.zeros((len(I), len(bones)))
        past = _sstep((P - E) @ unit(du + df), -0.045, 0.045)
        roll = np.clip(((P - E) @ df) / np.linalg.norm(H - E), 0.1, 0.95)
        roll = (roll - 0.1) / 0.85
        W[:, 0], W[:, 1], W[:, 2] = 1 - past, past * (1 - roll), past * roll
        seg = []
        for f in (2, 3, 4, 5):
            a, b = K(f, 1), K(f, 4)
            t = np.clip((P - a) @ (b - a) / ((b - a) @ (b - a)), 0, 1)
            seg.append(np.linalg.norm(P - a - t[:, None] * (b - a), axis=1))
        seg = np.array(seg)
        for k, f in enumerate((2, 3, 4, 5)):
            m = seg.argmin(0) == k
            c = [1.0 * m]
            for j in (1, 2, 3):
                d = unit(K(f, j + 1) - K(f, j))
                r = 0.012 if j == 1 else 0.006
                c.append(c[-1] * _sstep((P - K(f, j)) @ d, -r, r))
            b0 = 3 + 4 * k                                           # closing and first curl share the knuckle
            W[:, b0 + 1] = c[1] - c[2]
            W[:, b0 + 2], W[:, b0 + 3] = c[2] - c[3], c[3]
            W[:, 2] = np.where(m, W[:, 2] * (1 - c[1]), W[:, 2])
        W /= W.sum(1, keepdims=True)
        return dict(I=I, W=np.c_[1 - w[I], W * w[I, None]], bones=bones)

    def _shoulder(self, body, S, E, H, du, df, sg):
        """Arm share of every vertex: 1 on the arm, 0 on the torso, harmonic over the skin between (cotangent Laplacian)."""
        from scipy import sparse
        from scipy.sparse.csgraph import connected_components
        from scipy.sparse.linalg import spsolve
        V, F = body.V, body.F
        n = len(V)
        L = sparse.csr_matrix((n, n))
        for i, j, k in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
            a, b = V[F[:, i]] - V[F[:, k]], V[F[:, j]] - V[F[:, k]]
            c = np.clip((a * b).sum(1) / np.maximum(np.linalg.norm(np.cross(a, b), axis=1), 1e-12), 0.02, 20) / 2
            L = L + sparse.coo_matrix((c, (F[:, i], F[:, j])), (n, n)).tocsr()
        L = L + L.T
        t = (V - S) @ du
        along = np.clip(t, 0, np.linalg.norm(E - S))
        r = np.linalg.norm(V - S - along[:, None] * du, axis=1)
        arm = ((t > 0.095) & (r < 0.085)) | ((V - E) @ df > 0.0) & (np.linalg.norm(V - E, axis=1) < 0.55)
        arm &= V[:, 0] * sg > 0.17
        ia = np.flatnonzero(arm)
        lab = connected_components(L[ia][:, ia])[1]                  # keep the patch of skin that holds the wrist, never the hip
        arm[ia[lab != lab[np.linalg.norm(V[ia] - H, axis=1).argmin()]]] = False
        torso = ~arm & ((V[:, 0] * sg < 0.125) | (V[:, 2] < S[2] - 0.20))
        free = ~(arm | torso)
        A = sparse.diags(np.asarray(L.sum(1)).ravel()) - L
        w = arm.astype(float)
        w[free] = spsolve(A[free][:, free].tocsc(), -(A[free][:, arm] @ np.ones(arm.sum())))
        w = np.clip(w, 0, 1)
        k = self.o["shoulder_blend"]                                 # 0 = harmonic, 1 = smoothstep of it (flat at both ends)
        return w * (1 - k) + k * w * w * (3 - 2 * w)

    def __call__(self, V, s):
        out = V.copy()
        s = float(np.clip(s, 0.0, 1.0))
        for R in self.side.values():
            self._skin(V, s, R, out)
            if R["off"] is not None:
                k = min(int(s * (self.KEYS - 1)), self.KEYS - 2)
                f = s * (self.KEYS - 1) - k
                out[R["J"]] += ((1 - f) * R["off"][k] + f * R["off"][k + 1])[:, None] * R["ex"]
        return out

    def _skin(self, V, s, R, out=None):
        """V with one side's arm turned to path position s (written into out when given)."""
        out = V.copy() if out is None else out
        Q, T = [np.array([1.0, 0, 0, 0])], [np.zeros(3)]         # entry 0 is the torso, which stays
        for par, piv, ax, an in R["bones"]:
            q = _quat(ax, an * s)
            Q.append(_qmul(Q[par + 1], q))
            T.append(_qrot(Q[par + 1], piv - _qrot(q, piv)) + T[par + 1])
        Q, T = np.array(Q), np.array(T)
        Q[(Q @ Q[1]) < 0] *= -1
        D = 0.5 * _qmul(np.c_[np.zeros(len(T)), T], Q)
        q, d = R["W"] @ Q, R["W"] @ D
        m = np.linalg.norm(q, axis=1, keepdims=True)
        q, d = q / m, d / m
        t = 2 * _qmul(d, q * [1, -1, -1, -1])[:, 1:]
        out[R["I"]] = _qrot(q, V[R["I"]]) + t
        return out
