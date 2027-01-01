"""Put the arms of a mesh body at stated angles, the same way every time.

A job whose pieces start from a 3D shape (spec `start`, place.from_map) has its sleeves in one fixed place. The body it is run
on comes as the raw file, arms spread, so the job says where they go:

  job["pose_arms"] = {"R": {"upper_deg": [out, forward], "fore_deg": [out, forward], "hand_out_deg": a}, "L": {...}}

out / forward: degrees of the bone from straight down, sideways away from the body in the front view and forward in the side
view. hand_out_deg: the hand swung sideways about the wrist. A side left out stays as it is. drape() then writes the posed
body into the run folder, uses it from the first step, and skips the pose sweep (pose_s, pose_to).
"""
import os

import numpy as np


def direction(deg, side):
    """unit vector of a bone hanging at [out, forward] degrees; wearer's right is +x, front +y"""
    a, b = np.tan(np.radians(np.asarray(deg, float)))
    d = np.array([a if side == "R" else -a, b, -1.0])
    return d / np.linalg.norm(d)


def angles(d, side):
    """[out, forward] degrees of a direction that points down: the inverse of direction()"""
    return [float(np.degrees(np.arctan2(d[0] if side == "R" else -d[0], -d[2]))), float(np.degrees(np.arctan2(d[1], -d[2])))]


def about_y(deg):
    """rotation that swings a hanging point towards +x for deg > 0"""
    a = np.radians(deg)
    return np.array([[np.cos(a), 0, -np.sin(a)], [0, 1, 0], [np.sin(a), 0, np.cos(a)]])


def _turn(a, b):
    """smallest rotation taking direction a to b"""
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v, c = np.cross(a, b), float(a @ b)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def _smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def pose_arms(d, arms):
    """d: dict of a body npz (V metres, F, joint_names, joint_pos cm). Returns a copy with the arms at `arms` (see the module
    text); bone lengths are kept, skin is blended over 60 mm at the elbow and 50 mm at the wrist."""
    from .body_mesh import Body
    bad = set(arms) - {"R", "L"} or {k for a in arms.values() for k in a} - {"upper_deg", "fore_deg", "hand_out_deg"}
    if bad:
        raise ValueError(f"pose_arms: unknown key {sorted(bad)}")
    b = Body.__new__(Body)                                                         # joints and weights only: no distance grid needed
    V = b.V = np.asarray(d["V"], float)
    names, jp = [str(n) for n in d["joint_names"]], np.array(d["joint_pos"], float)
    b.J = dict(zip(names, jp.copy()))
    J, W, X = b.joints(), b.arm_weights(V), V.copy()
    for s, a in arms.items():
        nm = s.lower()
        S, E, H = (J[f"{k}_{s}"] * 10 for k in ("shoulder", "elbow", "wrist"))      # mm
        E1 = S + direction(a["upper_deg"], s) * np.linalg.norm(E - S)
        H1 = E1 + direction(a["fore_deg"], s) * np.linalg.norm(H - E)
        out = float(a.get("hand_out_deg", 0.0))
        R1 = _turn(E - S, E1 - S); R2 = _turn(R1 @ (H - E), H1 - E1); Rh = about_y(out if s == "R" else -out)
        P = V * 1000
        bis = (E - S) / np.linalg.norm(E - S) + (H - E) / np.linalg.norm(H - E); bis /= np.linalg.norm(bis)
        f = _smooth((((P - E) @ bis) + 30) / 60)[:, None]
        up = (P - S) @ R1.T + S
        new = up * (1 - f) + ((up - E1) @ R2.T + E1) * f
        k = _smooth(((new - H1) @ direction(a["fore_deg"], s) + 25) / 50)[:, None]
        new = new * (1 - k) + ((new - H1) @ Rh.T + H1) * k
        X = X + W[s][:, None] * (new / 1000 - V)
        for i, n in enumerate(names):
            if n == f"{nm}-elbow":
                jp[i] = E1 / 10
            elif n.startswith(nm + "-") and any(q in n for q in ("hand", "finger", "wrist", "thumb")):
                jp[i] = (Rh @ (R2 @ (R1 @ (jp[i] * 10 - S) + S - E1) + E1 - H1) + H1) / 10
    return {**d, "V": X, "joint_pos": jp}


def posed_file(body, arms, out, name="body_posed.npz"):
    """pose_arms() from file to file: writes out/name and returns its path"""
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, name); cache = path.replace(".npz", "_sdf0.5.npz")
    with np.load(body) as z:
        d = pose_arms({k: z[k] for k in z.files}, arms)
    np.savez_compressed(path, **d)
    if os.path.exists(cache):                                                      # the distance grid of an earlier pose
        os.remove(cache)
    return path
