"""Parametric hand form (own design), the glove counterpart of mannequin.py: a smooth implicit hand, meshed.

The mannequin ends in a mitten at the wrist; gloves need real fingers. This is a faceless display hand on a short
forearm stub with a flat base, so it stands on its wrist like a shop glove form.

Frame ("hand frame", mm): a LEFT hand seen from the palm with the fingers up. x across the hand (thumb toward -x),
y up the fingers (y = 0 at the index/middle web, the wrist crease at about -108), z out of the palm (+z = palm side).
`side="R"` mirrors x. Default size: the average man's hand a men's 9 glove is drafted on (length 190 mm wrist crease
to middle fingertip, 216 mm round the knuckles); `length` and `circ` rescale it (EN 420 size 9 is 192 / 229).

Sources for the proportions: ANSUR II male means (hand length 193, breadth 89, circumference 214, wrist
circumference 176) and Garrett 1971 finger segment tables, rounded. They are a form for draping, not a scan.

Pose: `spread` scales the finger abduction, `thumb_radial` / `thumb_palmar` (degrees) place the thumb in the palm
plane (a flat glove former: palmar 0) or forward of it (a relaxed hand: palmar about 30).
"""
import numpy as np

from .mannequin import _smin

# finger rays: MCP joint centre (x, y), abduction (deg, + = tip toward the thumb), phalanx lengths joint to joint
# with the last one running to the fingertip, half-breadths at MCP / PIP / DIP / tip, thickness over breadth
FINGERS = {
    "index":  dict(mcp=(28.0, -23.0), abd=9.0, seg=(46.0, 26.0, 24.0), r=(10.4, 10.5, 9.2, 7.5), zs=0.90),
    "middle": dict(mcp=(50.5, -23.0), abd=1.5, seg=(50.0, 30.0, 25.0), r=(10.4, 10.7, 9.3, 7.6), zs=0.90),
    "ring":   dict(mcp=(71.5, -25.0), abd=-8.0, seg=(46.0, 28.0, 25.0), r=(9.9, 10.0, 8.8, 7.2), zs=0.90),
    "little": dict(mcp=(91.5, -31.0), abd=-16.5, seg=(38.0, 21.0, 22.0), r=(9.0, 8.8, 7.9, 6.5), zs=0.90),
}
WEB_Y = (0.0, -1.5, -11.0)   # crotch height between index/middle, middle/ring, ring/little
THUMB_WEB_Y = -40.0
CARPAL = {"index": 42.0, "middle": 55.0, "ring": 67.0, "little": 79.0}   # x of each metacarpal base at y = CARPAL_Y
CARPAL_Y, WRIST_Y, BASE_Y = -98.0, -108.0, -240.0
MC_R = {"index": 13.5, "middle": 14.5, "ring": 14.2, "little": 13.0}     # palm half-thickness at each knuckle
THUMB = dict(cmc=(31.0, -90.0, 2.0), seg=(46.0, 33.0, 28.0), r=(13.0, 12.2, 11.0, 9.0), zs=0.88)
DEFAULT = dict(length=190.0, circ=216.0, spread=1.0, thumb_radial=42.0, thumb_palmar=0.0, side="L")


def _rc(p, a, b, ra, rb, zs=1.0):
    """round cone a(ra) -> b(rb), flattened in z by zs (finger sections are wider than they are thick)"""
    q = p.copy()
    q[..., 2] = (p[..., 2] - a[2]) / zs
    a2 = np.array([a[0], a[1], 0.0])
    b2 = np.array([b[0], b[1], (b[2] - a[2]) / zs])
    ba = b2 - a2
    pa = q - a2
    t = np.clip((pa @ ba) / (ba @ ba), 0, 1)
    r = ra + (rb - ra) * t
    return np.linalg.norm(pa - t[..., None] * ba, axis=-1) - r


def _ell(p, c, r):
    q = (p - c) / r
    k0 = np.linalg.norm(q, axis=-1)
    k1 = np.linalg.norm(q / r, axis=-1)
    return k0 * (k0 - 1.0) / np.maximum(k1, 1e-9)


def skeleton(**kw):
    """Joint points (mm, hand frame of a left hand at base size). Returns {"finger": [mcp, pip, dip, tip_centre, tip]}."""
    o = {**DEFAULT, **kw}
    S = {}
    for n, f in FINGERS.items():
        a = np.radians(f["abd"] * o["spread"])
        d = np.array([-np.sin(a), np.cos(a), 0.0])
        m = np.array([f["mcp"][0], f["mcp"][1], 0.0])
        pip = m + d * f["seg"][0]
        dip = pip + d * f["seg"][1]
        tip = dip + d * f["seg"][2]
        S[n] = dict(pts=[m, pip, dip, tip - d * f["r"][3], tip], dir=d,
                    carpal=np.array([CARPAL[n], CARPAL_Y, 0.0]))
    ra, pa = np.radians(o["thumb_radial"]), np.radians(o["thumb_palmar"])
    d = np.array([-np.sin(ra) * np.cos(pa), np.cos(ra) * np.cos(pa), np.sin(pa)])
    c = np.array(THUMB["cmc"])
    m = c + d * THUMB["seg"][0]
    ip = m + d * THUMB["seg"][1]
    tip = ip + d * THUMB["seg"][2]
    S["thumb"] = dict(pts=[c, m, ip, tip - d * THUMB["r"][3], tip], dir=d, carpal=c)
    return S


def field(p, **kw):
    """Signed distance-ish field in mm (negative inside); p (...,3) in mm, hand frame."""
    o = {**DEFAULT, **kw}
    sx, sy = o["circ"] / DEFAULT["circ"], o["length"] / DEFAULT["length"]
    p = np.asarray(p, float).copy()
    if o["side"] == "R":
        p[..., 0] = 123.0 - p[..., 0]
    p[..., 0] = (p[..., 0] - 61.5) / sx + 61.5
    p[..., 2] = p[..., 2] / sx
    p[..., 1] = p[..., 1] / sy
    S = skeleton(**o)
    # palm: four metacarpals blended into one slab
    palm = None
    for n in FINGERS:
        m = S[n]["pts"][0]
        c = S[n]["carpal"]
        d = _rc(p, c, m, 18.5, MC_R[n])
        palm = d if palm is None else _smin(palm, d, 7.0)
    # heel of the hand and the wrist / forearm stub (elliptical, widening toward the elbow)
    fore = _rc(p, np.array([61.5, CARPAL_Y + 4, 0.0]), np.array([61.5, BASE_Y - 40, 0.0]), 31.5, 39.0, zs=0.70)
    palm = _smin(palm, fore, 9.0)
    hypo = _ell(p, np.array([86.0, -72.0, 3.0]), np.array([15.0, 30.0, 15.5]))
    palm = _smin(palm, hypo, 6.0)
    # thumb: metacarpal buried in the thenar, then two phalanges
    T = S["thumb"]["pts"]
    r, zs = THUMB["r"], THUMB["zs"]
    th = _rc(p, T[0], T[1], r[0], r[1], zs)
    th = _smin(th, _rc(p, T[1], T[2], r[1], r[2], zs), 1.5)
    th = _smin(th, _rc(p, T[2], T[3], r[2], r[3], zs), 1.5)
    thenar = _ell(p, (T[0] + T[1]) / 2 + np.array([6.0, -2.0, 5.0]), np.array([19.0, 27.0, 15.0]))
    th = _smin(th, thenar, 6.0)
    d = _smin(palm, th, 7.0)
    # webs: the skin between neighbouring fingers ends at the crotch (WEB_Y), well above the knuckle joints
    names = list(FINGERS)
    for k, wy in enumerate(WEB_Y):
        a, b = S[names[k]], S[names[k + 1]]
        m0 = (a["pts"][0] + b["pts"][0]) / 2
        ta = (wy - a["pts"][0][1]) / a["dir"][1]
        tb = (wy - b["pts"][0][1]) / b["dir"][1]
        top = (a["pts"][0] + a["dir"] * ta + b["pts"][0] + b["dir"] * tb) / 2
        web = _rc(p, m0, top - np.array([0.0, 6.5, 0.0]), 9.0, 6.5, zs=0.9)
        d = _smin(d, web, 2.0)
    tw = _rc(p, np.array([17.0, -62.0, 1.0]), np.array([12.0, THUMB_WEB_Y - 8.0, 1.0]), 10.0, 8.0, zs=0.6)
    d = _smin(d, tw, 4.0)
    # fingers: hard union between neighbours (they stay separate above the web), smooth into the palm
    fing = None
    for n, f in FINGERS.items():
        P = S[n]["pts"]
        r, zs = f["r"], f["zs"]
        fd = _rc(p, P[0], P[1], r[0], r[1], zs)
        fd = _smin(fd, _rc(p, P[1], P[2], r[1], r[2], zs), 1.2)
        fd = _smin(fd, _rc(p, P[2], P[3], r[2], r[3], zs), 1.2)
        fing = fd if fing is None else np.minimum(fing, fd)
    d = _smin(d, fing, 5.0)
    d = np.maximum(d, BASE_Y - p[..., 1])   # flat base: the form stands on its wrist
    return d


def volume(res_mm=1.0, **kw):
    """The field sampled on a grid: (vol [mm], lo [mm], res_mm). Gloves collide against this directly (fast, and the
    level set vol = -d is the form shrunk by d, which is how a glove is sewn round it before it is filled)."""
    o = {**DEFAULT, **kw}
    sx, sy = o["circ"] / DEFAULT["circ"], o["length"] / DEFAULT["length"]
    lo = np.array([61.5 - 135 * sx, (BASE_Y - 3) * sy, -45.0 * sx])
    hi = np.array([61.5 + 80 * sx, 112.0 * sy, 75.0 * sx])
    n = np.ceil((hi - lo) / res_mm).astype(int) + 1
    xs, ys, zs = (lo[i] + np.arange(n[i]) * res_mm for i in range(3))
    vol = np.empty(n, np.float32)
    for k, z in enumerate(zs):
        X, Y = np.meshgrid(xs, ys, indexing="ij")
        vol[:, :, k] = field(np.stack([X, Y, np.full_like(X, z)], -1), **o)
    return vol, lo, float(res_mm)


def build_mesh(res_mm=1.0, vol=None, **kw):
    """Returns (verts [m] in the hand frame, faces), outward winding, via marching cubes."""
    from skimage.measure import marching_cubes
    vol, lo, res_mm = vol if vol is not None else volume(res_mm, **kw)
    v, f, _, _ = marching_cubes(vol, 0.0, spacing=(res_mm,) * 3)
    v = (v + lo) / 1000.0
    f = f.astype(np.int32)
    import trimesh
    m = trimesh.Trimesh(v, f, process=False)
    if m.volume < 0:
        f = f[:, ::-1]
    return v.astype(np.float64), f


def anchors(V, **kw):
    """For each form vertex (m): the nearest point of the bone lines. grow(f) = A + (V - A) * f slides the form
    between a thin armature (f -> 0) and itself (f = 1), so a glove can be sewn round the armature, then filled."""
    o = {**DEFAULT, **kw}
    sx, sy = o["circ"] / DEFAULT["circ"], o["length"] / DEFAULT["length"]
    S = skeleton(**o)
    segs = []
    for n, s in S.items():
        segs.append((s["carpal"], s["pts"][0]))
        segs.append((s["pts"][0], s["pts"][3]))
    segs.append((np.array([61.5, CARPAL_Y, 0.0]), np.array([61.5, BASE_Y, 0.0])))
    P = np.asarray(V, float) * 1000.0
    sc = np.array([sx, sy, sx])
    c0 = np.array([61.5, 0, 0])
    best = np.full(len(P), 1e9)
    A = np.zeros_like(P)
    for a, b in segs:
        a, b = (a - c0) * sc + c0, (b - c0) * sc + c0
        if o["side"] == "R":
            a, b = a * [-1, 1, 1] + [123, 0, 0], b * [-1, 1, 1] + [123, 0, 0]
        ba = b - a
        t = np.clip(((P - a) @ ba) / (ba @ ba), 0, 1)
        Q = a + t[:, None] * ba
        d = np.linalg.norm(P - Q, axis=1)
        m = d < best
        best[m] = d[m]
        A[m] = Q[m]
    A[:, 1] = np.where(P[:, 1] < (BASE_Y + 2) * sy, P[:, 1], A[:, 1])
    return A / 1000.0


def measures(V, F, **kw):
    """Girths and lengths of the built form (mm), for fit reports: each finger's girth at PIP and DIP and its length
    from the neighbouring web, the knuckle girth, the wrist girth."""
    import trimesh
    o = {**DEFAULT, **kw}
    sx, sy = o["circ"] / DEFAULT["circ"], o["length"] / DEFAULT["length"]
    sc = np.array([sx, sy, sx])
    c0 = np.array([61.5, 0, 0])
    m = trimesh.Trimesh(np.asarray(V) * 1000.0, F, process=False)
    S = skeleton(**o)

    def W(q):
        q = (np.asarray(q, float) - c0) * sc + c0
        return q * [-1, 1, 1] + [123, 0, 0] if o["side"] == "R" else q

    def girth(pt, nrm):
        sec = m.section(plane_origin=pt, plane_normal=nrm)
        if sec is None:
            return 0.0
        best, bd = 0.0, 1e9
        for e in sec.entities:
            L = sec.vertices[e.points]
            d = np.linalg.norm(L.mean(0) - pt)
            if d < bd:
                bd, best = d, float(np.linalg.norm(np.diff(np.vstack([L, L[:1]]), axis=0), axis=1).sum())
        return best
    out = {}
    for n, s in S.items():
        d = s["dir"] * sc
        d = d / np.linalg.norm(d)
        if o["side"] == "R":
            d = d * [-1, 1, 1]
        P = [W(q) for q in s["pts"]]
        out[n] = dict(pip_girth=round(girth(P[1], d), 1), dip_girth=round(girth(P[2], d), 1),
                      tip=[round(float(x), 2) for x in P[4]], dir=[round(float(x), 4) for x in d],
                      mcp=[round(float(x), 2) for x in P[0]])
    names = list(FINGERS)
    for k in range(3):   # where the form's crotch really is: the highest solid point midway between the two fingers
        a, b = S[names[k]], S[names[k + 1]]
        ys = np.arange(-30.0, 30.0, 0.25)
        xa = a["pts"][0][0] + a["dir"][0] * (ys - a["pts"][0][1]) / a["dir"][1]
        xb = b["pts"][0][0] + b["dir"][0] * (ys - b["pts"][0][1]) / b["dir"][1]
        q = np.c_[(xa + xb) / 2, ys, np.zeros(len(ys))]
        inside = field(np.array([W(x) / sc * 1.0 for x in q]) if False else q, **{**o, "side": "L", "length": DEFAULT["length"], "circ": DEFAULT["circ"]}) < 0
        wy = float(ys[inside].max()) * sy if inside.any() else float("nan")
        out[f"web_{names[k]}_{names[k + 1]}_y"] = round(wy, 1)
        for n_ in (names[k], names[k + 1]):
            out[n_].setdefault("webs", []).append(wy)
    for n_ in names:
        out[n_]["length_from_web"] = round(out[n_]["tip"][1] - float(np.mean(out[n_]["webs"])), 1)
    out["knuckle_girth"] = round(girth(W([61.5, -27.0, 0.0]), np.array([0.0, 1.0, 0.0])), 1)
    out["wrist_girth"] = round(girth(W([61.5, WRIST_Y - 4, 0.0]), np.array([0.0, 1.0, 0.0])), 1)
    out["length"] = round(float(W(S["middle"]["pts"][4])[1] - WRIST_Y * sy), 1)
    return out


def to_world(P):
    """hand frame -> studio world (Z up, the PALM faces +Y, so the palm is the front view): (x, y, z) -> (-x, z, y)"""
    P = np.asarray(P, float)
    return np.stack([-P[..., 0], P[..., 2], P[..., 1]], -1)


def on_mannequin(J, side="L", **kw):
    """The form placed at a mannequin wrist (joints() dict, cm): returns (V [m], F) with the forearm stub along the
    forearm axis, palm toward the body. For props and colliders; mannequin.field itself is left unchanged."""
    V, F = build_mesh(side=side, **kw)
    wr = J[f"wrist_{side}"] / 100.0
    u = J[f"fore_dir_{side}"]
    u = u / np.linalg.norm(u)
    P = V * 1000.0 - np.array([61.5, WRIST_Y, 0.0])
    inw = np.array([1.0 if side == "L" else -1.0, 0.0, 0.0])   # palm faces the body
    inw = inw - u * (inw @ u)
    inw /= np.linalg.norm(inw)
    fw = np.cross(inw, u)                                        # hand x: thumb forward
    R = np.c_[-fw if side == "L" else fw, u, inw]
    keep = P[:, 1] > -30.0                                       # the stub is the mannequin's own forearm
    idx = np.full(len(P), -1)
    idx[keep] = np.arange(keep.sum())
    Fk = F[keep[F].all(1)]
    return (P[keep] @ R.T) / 1000.0 + wr, idx[Fk]


if __name__ == "__main__":
    import sys, json, trimesh
    v, f = build_mesh()
    m = trimesh.Trimesh(v, f, process=False)
    print(len(v), len(f), m.is_watertight, (m.bounds * 1000).round(1).tolist())
    print(json.dumps(measures(v, f), indent=1))
    if len(sys.argv) > 1:
        m.export(sys.argv[1])
