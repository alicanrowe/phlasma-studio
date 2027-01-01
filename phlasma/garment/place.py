"""Initial 3D placement of flat pieces around the mannequin (own method).

Body pieces: block x (centre back 0 -> centre front 0.57 m, signed L/R) wraps round an elliptical cylinder, then each point
is pushed out along a ray from the torso axis until it clears the body by `clear`. Sleeves wrap round the arm axis
from the shoulder joint. Collars wrap round the neck.
"""
import numpy as np

from . import mannequin as mq

NAPE_Z = 1.535


def classify(base, spec=None):
    if spec and spec.get("place"):
        return spec["place"]
    b = base.lower()
    if b.startswith(("collar", "neck", "stand", "hood")):
        return "neck"
    if b.startswith(("sleeve", "cuff", "elbow", "arm")):
        return "arm"
    return "body"


def _clear_along(P, C, clear, arm_angle, steps=60, rmax=0.45):
    """Move each point P along ray C->P outward until field (cm) > clear (cm)."""
    D = P - C
    r0 = np.linalg.norm(D, axis=1, keepdims=True)
    U = D / np.maximum(r0, 1e-9)
    rs = np.linspace(0.02, rmax, steps)
    Q = C[:, None, :] + U[:, None, :] * rs[None, :, None]
    f = mq.field(Q * 100.0, arm_angle)  # (n, steps)
    inside = f < clear * 100
    last = np.where(inside.any(1), steps - 1 - np.argmax(inside[:, ::-1], axis=1), 0)
    r_need = rs[np.minimum(last + 1, steps - 1)]
    r = np.maximum(r0[:, 0], r_need)
    return C + U * r[:, None]


def _smooth(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _leg(x, y, side, spec, J, arm_angle):
    """Trousers/culottes. x round the body from CB (0) to CF (`cf`, m, at the hip), y up from the waist (<0 below).
    Above the crotch the cloth wraps the hips like a body piece; below it each leg is a flattened tube round its own
    leg axis, the back inseam at the inside going round the outside to the front inseam (`span`: depth, x_lo, x_hi).
    The tube is smaller than the cut, on purpose: the surplus falls into folds as the sim relaxes it."""
    sg = -1.0 if side in ("L", "") else 1.0  # wearer's left is -X
    xa = np.abs(x)
    d = -y
    wz = float(spec.get("waist_z", 1.10))
    cf = float(spec.get("cf", 0.70))
    z = wz - d
    th = np.pi * np.clip(xa / cf, 0.0, 1.0)
    a, b = 0.12, 0.08  # inside the body: the ray-clear then hugs the real hip/waist section
    Ph = np.c_[sg * a * np.sin(th), -b * np.cos(th) - 0.005, z]
    Ch = np.c_[np.zeros(len(x)), np.full(len(x), -0.005), np.maximum(z, 0.86)]
    sp = np.asarray(spec.get("span", [[0.285, -0.14, 0.77], [0.74, -0.20, 0.85]]), float)
    xlo = np.interp(d, sp[:, 0], sp[:, 1])
    xhi = np.interp(d, sp[:, 0], sp[:, 2])
    phi = np.pi * (2 * np.clip((xa - xlo) / np.maximum(xhi - xlo, 1e-6), 0, 1) - 1)
    hip = J["hip_L" if sg < 0 else "hip_R"] / 100.0
    kn = J["knee_L" if sg < 0 else "knee_R"] / 100.0
    t = np.clip((hip[2] - z) / (hip[2] - kn[2]), 0, 1.6)
    axis = hip[None, :] + (kn - hip)[None, :] * t[:, None]
    cx = sg * np.maximum(np.abs(axis[:, 0]), 0.12)
    ax, by = 0.085, 0.13 + 0.05 * np.clip((d - 0.3) / 0.4, 0, 1)
    Pl = np.c_[cx + sg * ax * np.cos(phi), axis[:, 1] + by * np.sin(phi), z]
    Cl = np.c_[cx, axis[:, 1], z]
    w = _smooth((d - 0.20) / 0.12)[:, None]
    X = Ph * (1 - w) + Pl * w
    C = Ch * (1 - w) + Cl * w
    return X, C, (w[:, 0] < 0.5) | (np.cos(phi) > -0.2)


def from_map(uv, m):
    """Points of a flat piece carried on to a known 3D shape. m = {"uv": (n, 2), "xyz": (n, 3), "tris": (t, 3)}, all mm: the
    same mesh laid flat and in space. uv in metres -> xyz in metres. A point just off the flat mesh takes its nearest spot."""
    from scipy.spatial import cKDTree
    q, P, X, F = np.asarray(uv, float) * 1000.0, np.asarray(m["uv"], float), np.asarray(m["xyz"], float), np.asarray(m["tris"], int)
    T = P[F]
    near = cKDTree(T.mean(1)).query(q, k=min(24, len(T)))[1].reshape(len(q), -1)
    inv = np.linalg.inv(np.stack([T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]], 2))
    bc = np.einsum("nkab,nkb->nka", inv[near], q[:, None] - T[near, 0])
    bc = np.concatenate([1 - bc.sum(2, keepdims=True), bc], 2)
    i, k = np.arange(len(q)), np.argmax(bc.min(2), 1)
    w = np.clip(bc[i, k], 0, None)
    w /= w.sum(1, keepdims=True)
    return np.einsum("nj,njc->nc", w, X[F[near[i, k]]]) / 1000.0


def _wrap(uv, w):
    """Start positions of a piece wrapped round an upright ellipse (a, b in metres, centred on y0) at height z0 + y. Bearing 0 = centre back,
    pi = centre front: pi * x / half for a straight piece; for a cone development (`apex` [x, y] and `span`, its half angle) the polar angle
    about the apex plays x and the distance from the apex plays height, and the ellipse grows with that distance by `grow` per metre."""
    x, y = uv[:, 0], uv[:, 1]
    a, b = float(w["a"]), float(w["b"])
    k = np.ones(len(x))
    if w.get("apex"):
        q = uv - np.asarray(w["apex"], float)
        r = np.hypot(q[:, 0], q[:, 1])
        th = np.pi * np.arctan2(q[:, 0], -q[:, 1]) / float(w["span"]) + float(w.get("bearing", 0.0))
        y = float(w["r0"]) - r
        k = r / float(w["r0"])
    else:
        th = np.pi * (x + float(w.get("x0", 0.0))) / float(w["half"])
    y0 = float(w.get("y0", -0.005))
    z = float(w["z0"]) + y
    X = np.c_[-a * k * np.sin(th), y0 - b * k * np.cos(th), z]
    return X, np.c_[np.zeros(len(x)), np.full(len(x), y0), np.minimum(z, float(w.get("axis_top", 1.30)))]


def place(meshes, arm_angle=50.0, clear=0.025, log=print):
    J = mq.joints(arm_angle)
    out = []
    for M in meshes:
        spec = M["piece"].spec
        uv = M["uv"]
        if spec.get("start"):  # optional: the piece starts from a given 3D shape (body frame) instead of a wrap round the body
            out.append(from_map(uv, spec["start"]))
            log("place", piece=M["name"], kind="start", n=len(uv))
            continue
        kind = classify(spec.get("base", spec["name"]), spec)
        side = spec.get("side", "")
        x, y = uv[:, 0], uv[:, 1]
        lay = float(spec.get("layer", 0) or 0)
        clear_p = clear + 0.008 * lay  # under-layers (layer -1) start inside their outer piece
        if spec.get("wrap"):  # a piece that states its own start: bearing round the figure and height, from the block generator
            X, C = _wrap(uv, spec["wrap"])
            X = _clear_along(X, C, clear_p if spec["wrap"].get("clear") is None else float(spec["wrap"]["clear"]), arm_angle)
        elif kind == "body":
            fold = spec.get("fold")  # a lapel: the flat piece is mirrored across its roll line, then lies on the chest
            if fold:
                p0, p1 = (np.asarray(q, float) / 1000.0 for q in fold)
                u = (p1 - p0) / np.linalg.norm(p1 - p0)
                nrm = np.array([-u[1], u[0]])
                d = uv - p0
                uv = uv - 2.0 * (d @ nrm)[:, None] * nrm  # full mirror image about the roll line
                x, y = uv[:, 0], uv[:, 1]
            th = np.pi * x / 0.57
            a, b = 0.215, 0.165
            X = np.c_[-a * np.sin(th), -b * np.cos(th) - 0.005, NAPE_Z + y]
            C = np.c_[np.zeros(len(X)), np.full(len(X), -0.005), np.minimum(X[:, 2], 1.30)]
            ramp = spec.get("overlap_ramp_mm")  # an overlapping front: sits this much proud of its under-wrap where it passes centre front
            if ramp:
                cl = clear_p + float(ramp) / 1000.0 * _smooth(np.clip((np.abs(x) - 0.49) / 0.08, 0.0, 1.0))
                X = _clear_along(X, C, cl[:, None], arm_angle)
            else:
                X = _clear_along(X, C, clear_p, arm_angle)
        elif kind == "arm":
            s = "L" if side in ("L", "") else "R"
            S = J[f"shoulder_{s}"] / 100.0
            d = J[f"arm_dir_{s}"]
            sg = -1.0 if s == "L" else 1.0  # wearer's left is -X
            up = np.array([sg * np.cos(np.radians(arm_angle)), 0.0, np.sin(np.radians(arm_angle))])
            up -= d * (up @ d)
            up /= np.linalg.norm(up)
            fw = np.cross(up, d) if s == "R" else np.cross(d, up)
            if fw[1] < 0:
                fw = -fw
            xs = x if s == "L" else -x  # mirrored R pieces: undo the mirror so +x is the front for both
            R = 0.088
            phi = xs / R
            t = -y + 0.07  # distance down the arm from the shoulder joint (sleeve starts past the armpit)
            E = J[f"elbow_{s}"] / 100.0
            d2 = J[f"fore_dir_{s}"]
            L1 = np.linalg.norm(E - S)
            X = np.zeros((len(t), 3))
            C = np.zeros((len(t), 3))
            for k in range(len(t)):
                # follow the bent arm: upper arm, then forearm (blend round the elbow)
                b = np.clip((t[k] - (L1 - 0.06)) / 0.12, 0, 1)
                dk = d * (1 - b) + d2 * b
                dk /= np.linalg.norm(dk)
                ck = S + d * t[k] if t[k] <= L1 else E + d2 * (t[k] - L1)
                uk = up - dk * (up @ dk)
                uk /= np.linalg.norm(uk)
                fk = fw - dk * (fw @ dk) - uk * (fw @ uk)
                fk /= np.linalg.norm(fk)
                Rk = R - 0.023 * np.clip((t[k] - 0.30) / 0.35, 0, 1)  # taper toward the wrist: less gap to close
                X[k] = ck + Rk * (np.cos(xs[k] / Rk) * uk + np.sin(xs[k] / Rk) * fk) + uk * 0.012
                C[k] = ck
            X = _clear_along(X, C, clear_p * 0.8, arm_angle, rmax=0.25)
        elif kind == "leg":
            X, C, outer = _leg(x, y, side, spec, J, arm_angle)
            cl = 0.006 if spec.get("pin") else 0.018
            X = np.where(outer[:, None], _clear_along(X, C, cl, arm_angle), X)
        else:  # neck
            top = y >= y.max() - 2.0e-3
            xm = float(spec["neck_full_mm"]) / 1000.0 if spec.get("neck_full_mm") else max(np.abs(x[top]).max(), 1e-6)
            th = np.pi * x / xm  # neck_full_mm: a collar cut short at the front (open lapel neckline) still wraps at the full-ring scale
            if "fall" not in spec.get("base", ""):
                th = np.clip(th, -np.pi, np.pi)
            R = np.full(len(x), 0.082)
            if "fall" in spec.get("base", ""):  # a collar fall hinged on the stand's top edge: folded down, flared out
                R = 0.090 + 0.35 * (y.max() - y)
            X = np.c_[-R * np.sin(th), -R * np.cos(th) - 0.006, NAPE_Z + 0.012 + y]
        out.append(X)
        log("place", piece=M["name"], kind=kind, n=len(X))
    return out
