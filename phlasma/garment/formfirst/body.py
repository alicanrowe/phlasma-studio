"""Torso and sleeve surfaces of the Y'2 rider's coat, cut into its real panels.

Torso: every point is (theta, q). theta goes round the body (0 front, +90 wearer's right, 180 back), q runs up the surface.
Below Z_ARCH a section at height z is a superellipse with half width a(z) read off the photo and depths bf(z), bb(z) set so
the girth matches the size chart. Above Z_ARCH the same section is carried over the shoulder by a superelliptic arch that
ends on the shoulder ridge, so front and back meet exactly on the shoulder seam. Seam curves are drawn in photo pixels and
projected on to that surface, so a panel's outline from the front or back is the photo's outline.

Sleeve: ring 0 is the armhole loop itself (same vertices as the body panels), then Hermite curves to an elliptical section
whose front-view width is the photo's, pushed clear of the torso.
"""
import numpy as np
from scipy.interpolate import PchipInterpolator as Pchip
from ...cad.mesh2d import mesh_ring
from . import frame
from .coat import Coat, Panel

N = 2.2                # section exponent (2 = ellipse)
M = 2.3                # shoulder arch exponent
Z_ARCH = 630.0
R_CHART = 175.0        # mm per radian, only for meshing
A_TOP = 220.0
# half width a(z): photo outline where the body shows, interpolated where the sleeves hide it
_Z = [-20, 28, 160, 300, 420, 520, 600, 700, 830, 930]
_A = [250, 247, 232, 221, 215, 214, 215, 218, 221, 221]
_BF = [126, 125, 121, 117, 117, 122, 127, 130, 130, 130]
_BB = [122, 121, 115, 107, 104, 110, 117, 121, 121, 121]
a_of, bf_of, bb_of = Pchip(_Z, _A), Pchip(_Z, _BF), Pchip(_Z, _BB)
# shoulder ridge height over |x|
_ridge = Pchip([-80, -40, 0, 40, 80, 150, 212, 240], [873, 889, 895, 889, 873, 845, 816, 802])   # mirrored past 0: no crease at centre


def _zr(th):
    return _ridge(np.abs(A_TOP * np.sin(th)))


def q_ridge(th):
    return (_zr(th) - Z_ARCH) * np.pi / 2


def surf(th, q):
    """(theta rad, q mm) -> xyz mm."""
    th, q = np.asarray(th, float), np.asarray(q, float)
    H = _zr(th) - Z_ARCH
    t = np.sin(np.clip(q / H, 0, np.pi / 2))
    z = np.where(q < 0, Z_ARCH + q, Z_ARCH + H * t)
    A = np.where(q < 0, 1.0, np.maximum(1 - t ** M, 0) ** (1 / M))
    s, c = np.sin(th), np.cos(th)
    y = np.maximum(1 - np.abs(s) ** N, 0) ** (1 / N) * np.where(c >= 0, bf_of(z), -bb_of(z)) * A
    return np.stack([a_of(z) * s, y, z], -1)


def chart(x, z, side):
    """Front (side='f') or back ('b') view position -> (theta, q)."""
    x, z = np.asarray(x, float), np.asarray(z, float)
    th = np.arcsin(np.clip(x / a_of(z), -1, 1))
    H = _zr(th) - Z_ARCH
    q = np.where(z < Z_ARCH, z - Z_ARCH, H * np.arcsin(np.clip((z - Z_ARCH) / H, 0, 1)))
    return np.stack([th if side == "f" else np.pi - th, q], -1)


def on_front(x, z):
    """Torso point seen at (x, z) in the front view (for trims)."""
    c = chart(x, z, "f")
    return surf(c[..., 0], c[..., 1])


def front_normal(x, z, h=1.0):
    x, z = np.asarray(x, float), np.asarray(z, float)
    dx = on_front(x + h, z) - on_front(x - h, z)
    dz = on_front(x, z + h) - on_front(x, z - h)
    n = np.cross(dz, dx)
    n *= np.sign(n[..., 1:2] + 1e-12)
    return n / np.linalg.norm(n, axis=-1, keepdims=True)


def smooth(pts, n=200):
    """Pchip through control points, n samples evenly spaced along the curve."""
    p = np.asarray(pts, float)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    c = Pchip(d, p)(np.linspace(0, d[-1], 8 * n)) if len(p) > 2 else p[0] + np.linspace(0, 1, 8 * n)[:, None] * (p[1] - p[0])
    return resample(c, n)


def resample(c, n):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))]
    s = np.linspace(0, d[-1], n)
    return np.stack([np.interp(s, d, c[:, k]) for k in range(c.shape[1])], -1)


def smooth_chart(C, n=200):
    k = np.array([R_CHART, 1.0])
    return smooth(np.asarray(C, float) * k, n) / k


class Curve:
    """A seam curve on the torso, sampled once so both panels share its vertices. C: chart (n, 2), P: xyz (n, 3)."""
    def __init__(self, C, P=None):
        self.C = np.asarray(C, float)
        self.P = surf(self.C[:, 0], self.C[:, 1]) if P is None else P

    @staticmethod
    def through(C, h):
        """resample a dense chart polyline at ~h mm of real surface length"""
        P = surf(C[:, 0], C[:, 1])
        d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
        n = max(2, int(round(d[-1] / h)) + 1)
        s = np.linspace(0, d[-1], n)
        return Curve(np.c_[np.interp(s, d, C[:, 0]), np.interp(s, d, C[:, 1])])

    def rev(self):
        return Curve(self.C[::-1], self.P[::-1])


def panel(name, edges, h, lift=None):
    """edges: [(edge name, Curve)] head to tail round the panel. Meshes in the chart, lifts to the surface."""
    B, P, ids, k = [], [], {}, 0
    total = sum(len(c.C) - 1 for _, c in edges)
    th0 = edges[0][1].C[0, 0]
    for e, c in edges:
        C = c.C.copy()
        C[:, 0] = th0 + (C[:, 0] - th0 + np.pi) % (2 * np.pi) - np.pi
        m = len(C) - 1
        if B:
            gap = np.linalg.norm(P[-1][-1] - c.P[0]) if len(P[-1]) else 0
        B.append(C[:-1]); P.append(c.P[:-1])
        ids[e] = [(k + i) % total for i in range(m + 1)]
        k += m
    C, P3 = np.vstack(B), np.vstack(P)
    G = np.c_[-C[:, 0] * R_CHART, C[:, 1]]
    area = 0.5 * np.sum(G[:, 0] * np.roll(G[:, 1], -1) - np.roll(G[:, 0], -1) * G[:, 1])
    U, F = mesh_ring(G, h)
    V = surf(-U[:, 0] / R_CHART, U[:, 1])
    V[:len(P3)] = P3
    e1, e2 = U[F[:, 1]] - U[F[:, 0]], U[F[:, 2]] - U[F[:, 0]]
    neg = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0] < 0
    F = F.copy(); F[neg] = F[neg][:, ::-1]
    if lift is not None:
        V = lift(V)
    return Panel(name, V, F, {e: np.array(i) for e, i in ids.items()}, meta=dict(ccw=bool(area > 0)))


# ---- seam curves, photo pixels averaged left/right, as (|x|, z) mm ---------------------------------------------------
ARM_F = [(212, 816), (197, 772), (186, 715), (184, 660), (192, 622), (206, 602)]      # shoulder -> underarm, front view
ARM_B = [(212, 816), (202, 770), (196, 715), (197, 660), (203, 622), (210, 602)]      # shoulder -> underarm, back view
YOKE = [(199.5, 751), (140, 748), (85, 740), (40, 727), (0, 718)]                      # armhole -> centre back V
BACKDART = [(182, 750), (160, 620), (145, 510), (131, 418)]                            # yoke -> waist seam
PRINCESS = [(199, 640), (187, 590), (178, 531), (173, 440), (172, 418), (172, 340), (180, 240), (191, 117), (197, 22)]
SIDE_F = [(200, 610), (192, 540), (190, 420), (200, 300), (216, 160), (229, 60), (233, 22)]   # front/side seam, front view
WAIST = [(172, 418), (90, 414), (0, 410)]
NECK_B = [(80, 873), (62, 866), (35, 862), (0, 861)]
CF = dict(   # front edge, front photo pixels: L = wearer's left (on top), R = wearer's right (under)
    L=dict(hem=[(600, 962), (550, 978), (450, 979), (400, 973), (376, 961), (363, 937)], edge=[(363, 937), (357, 880), (352, 700), (351, 447)],
           roll=[(351, 447), (411, 293)], neck=[(411, 293), (428, 250), (446, 215), (457.5, 192)]),
    R=dict(hem=[(172, 954), (200, 969), (250, 982), (330, 984), (352, 972), (365, 948)], edge=[(365, 948), (372, 800), (380, 600), (392, 447)],
           roll=[(392, 447), (344, 293)], neck=[(344, 293), (330, 250), (322, 215), (314.5, 192)]))


def _sg(p, s):
    p = np.asarray(p, float).copy()
    p[:, 0] *= s
    return p


def armhole(s, h):
    """Closed armhole loop of one side, ordered shoulder -> front -> underarm -> back -> shoulder, with the stations where
    body seams arrive. Returns dict(P, C, k: station name -> index)."""
    f, b = smooth(ARM_F, 400), smooth(ARM_B, 400)
    Cf, Cb = chart(f[:, 0] * s, f[:, 1], "f"), chart(b[:, 0] * s, b[:, 1], "b")
    # pin the ends: shoulder on the ridge, underarm on the side line
    Cf[0, 1], Cb[0, 1] = q_ridge(Cf[0, 0]), q_ridge(Cb[0, 0])
    Cb[0, 0] = np.pi - Cf[0, 0]
    if s < 0:
        Cb[:, 0] -= 2 * np.pi
    w = np.linspace(0, 1, 400) ** 6
    for C, sg in ((Cf, 1), (Cb, -1)):
        C[:, 0] += w * (s * np.pi / 2 - C[-1, 0]); C[:, 1] += w * (602 - Z_ARCH - C[-1, 1])
    C = np.vstack([Cf, Cb[::-1][1:]])
    P = surf(C[:, 0], C[:, 1])
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    zf, zb = P[:400, 2], P[399:, 2]
    st = [0.0, np.interp(-610, -zf, d[:400]), np.interp(640, zb, d[399:]), np.interp(751, zb, d[399:]), d[-1]]
    S, k = [0.0], [0]
    for u, v in zip(st[:-1], st[1:]):
        n = max(2, int(round((v - u) / h)))
        S += list(u + (v - u) * np.arange(1, n + 1) / n); k.append(len(S) - 1)
    Ci = np.c_[np.interp(S, d, C[:, 0]), np.interp(S, d, C[:, 1])]
    return dict(C=Ci, P=surf(Ci[:, 0], Ci[:, 1]), S=np.array(S), k=dict(zip(["shoulder", "side", "princess", "yoke", "end"], k)))


def _slide(C, c0=None, c1=None):
    """bend a dense chart polyline so its ends land exactly on c0 / c1"""
    C = C.copy(); u = np.linspace(0, 1, len(C))[:, None]
    wrap = lambda d: np.array([(d[0] + np.pi) % (2 * np.pi) - np.pi, d[1]])
    if c0 is not None: C += (1 - u) * wrap(c0 - C[0])
    if c1 is not None: C += u * wrap(c1 - C[-1])
    return C


OVERLAP_LIFT = 4.5     # the wearer's left front lies this far proud of the right one (mm)


def lift_left(V):
    """ramp the left front outwards past centre so it lies over the right front; 0 at the side, full from x = -45"""
    w = np.clip((V[:, 0] + 130) / 85, 0, 1); w = w * w * (3 - 2 * w)
    w *= np.clip((862 - V[:, 2]) / 80, 0, 1)
    V = V.copy()
    V[:, 1] += OVERLAP_LIFT * w
    return V


def torso(h=12.0):
    """Coat with the torso shell panels only, plus the armhole loops for sleeves(). Front panels stop at the roll line:
    edge 'roll' (break -> gorge) is where a lapel is grafted on, edge 'neck' takes the collar."""
    c = Coat(meta=dict(units="mm", scale=frame.MM_PER_PX, h=h))
    arms = {}
    v = lambda pts, s, side: (lambda p: chart(p[:, 0], p[:, 1], side))(smooth(_sg(pts, s)))
    cv = {}
    for s, t in ((1, "R"), (-1, "L")):
        A = arms[t] = armhole(s, h); k = A["k"]
        seg = lambda i, j: Curve(A["C"][k[i]:k[j] + 1], A["P"][k[i]:k[j] + 1])
        cv[t] = d = dict(af=seg("shoulder", "side"), as_=seg("side", "princess"), ab=seg("princess", "yoke"), ay=seg("yoke", "end"))
        q = lambda n: A["C"][k[n]]
        pf = frame.front(CF[t]["neck"][-1:])[0]; thn = float(np.arcsin(pf[0] / a_of(873)))
        # shoulder seam on the ridge, neck -> armhole
        th = np.linspace(thn, A["C"][0, 0], 300)
        sh = Curve.through(np.c_[th, q_ridge(th)], h)
        d["sh_f"] = sh
        d["sh_b"] = Curve(np.c_[np.pi - sh.C[:, 0], sh.C[:, 1]], sh.P)
        d["side"] = Curve.through(_slide(v(SIDE_F, s, "f"), q("side")), h)
        e = CF[t]
        fr = lambda px: (lambda p: chart(p[:, 0], p[:, 1], "f"))(smooth(frame.front(px)))
        d["hem_f"] = Curve.through(_slide(fr(e["hem"]), d["side"].C[-1]), h)
        d["edge"] = Curve.through(_slide(fr(e["edge"]), d["hem_f"].C[-1]), h)
        d["roll"] = Curve.through(_slide(fr(e["roll"]), d["edge"].C[-1]), h)
        d["neck_f"] = Curve.through(_slide(fr(e["neck"]), d["roll"].C[-1], sh.C[0]), h)
        d["princess_u"] = Curve.through(_slide(v(PRINCESS[:5], s, "b"), q("princess")), h)
        d["princess_l"] = Curve.through(_slide(v(PRINCESS[4:], s, "b"), d["princess_u"].C[-1]), h)
        hs = np.vstack([chart([197 * s, 222 * s], [22, 23], "b"), [[s * np.pi / 2, 24 - Z_ARCH]], chart([240 * s], [23], "f"), d["side"].C[-1:]])
        hs[0] = d["princess_l"].C[-1]
        hs[:, 0] = hs[0, 0] + (hs[:, 0] - hs[0, 0] + np.pi) % (2 * np.pi) - np.pi
        d["hem_s"] = Curve.through(smooth_chart(hs), h)
        d["yoke_o"] = Curve.through(_slide(v([(199.5, 751), (182, 750.5)], s, "b"), q("yoke")), h)
        d["yoke_i"] = Curve.through(_slide(v([(182, 750.5)] + YOKE[1:], s, "b"), d["yoke_o"].C[-1]), h)
        d["dart"] = Curve.through(_slide(v(BACKDART, s, "b"), d["yoke_o"].C[-1]), h)
        d["waist_o"] = Curve.through(_slide(v([(172, 418), (131, 416.5)], s, "b"), d["princess_u"].C[-1], d["dart"].C[-1]), h)
        d["waist_i"] = Curve.through(_slide(v([(131, 416.5), (60, 412), (0, 410)], s, "b"), d["waist_o"].C[-1]), h)
        d["hem_b"] = Curve.through(_slide(v([(197, 22), (120, 12), (0, 5)], s, "b"), d["princess_l"].C[-1]), h)
        d["neck_b"] = Curve.through(_slide(v(NECK_B, s, "b"), d["sh_b"].C[0]), h)
        lift = lift_left if t == "L" else None
        c.add(panel(f"front_{t}", [("shoulder", d["sh_f"]), ("armhole", d["af"]), ("side", d["side"]), ("hem", d["hem_f"]),
                                   ("edge", d["edge"]), ("roll", d["roll"]), ("neck", d["neck_f"])], h, lift))
        c.add(panel(f"side_{t}", [("armhole", d["as_"]), ("princess_u", d["princess_u"]), ("princess_l", d["princess_l"]),
                                  ("hem", d["hem_s"]), ("side", d["side"].rev())], h))
        c.add(panel(f"back_side_{t}", [("armhole", d["ab"]), ("yoke", d["yoke_o"]), ("dart", d["dart"]), ("waist", d["waist_o"].rev()),
                                       ("princess_u", d["princess_u"].rev())], h))
    L, R = cv["L"], cv["R"]
    c.add(panel("yoke", [("neck_R", R["neck_b"]), ("neck_L", L["neck_b"].rev()), ("shoulder_L", L["sh_b"]), ("armhole_L", L["ay"].rev()),
                         ("yoke_oL", L["yoke_o"]), ("yoke_iL", L["yoke_i"]), ("yoke_iR", R["yoke_i"].rev()), ("yoke_oR", R["yoke_o"].rev()),
                         ("armhole_R", R["ay"]), ("shoulder_R", R["sh_b"].rev())], h))
    c.add(panel("back_center", [("yoke_iR", R["yoke_i"]), ("yoke_iL", L["yoke_i"].rev()), ("dart_L", L["dart"]), ("waist_iL", L["waist_i"]),
                                ("waist_iR", R["waist_i"].rev()), ("dart_R", R["dart"].rev())], h))
    cb = Curve.through(smooth_chart(np.array([R["waist_i"].C[-1], R["hem_b"].C[-1]])), h)
    for s, t in ((1, "R"), (-1, "L")):
        d = cv[t]
        c.add(panel(f"skirt_{t}", [("waist_o", d["waist_o"]), ("waist_i", d["waist_i"]), ("cb", cb), ("hem", d["hem_b"].rev()),
                                   ("princess_l", d["princess_l"].rev())], h))
    def sew(a, ea, b, eb, rev=True, kind="plain"):
        if rev:
            B = c.panels[b]; B.edges[eb + "~"] = B.edges[eb][::-1]; eb += "~"
        c.sew(a, ea, b, eb, kind)
    for t in "RL":
        sew(f"front_{t}", "shoulder", "yoke", f"shoulder_{t}", rev=(t == "R"))
        sew(f"front_{t}", "side", f"side_{t}", "side")
        sew(f"side_{t}", "princess_u", f"back_side_{t}", "princess_u")
        sew(f"side_{t}", "princess_l", f"skirt_{t}", "princess_l")
        sew(f"back_side_{t}", "yoke", "yoke", f"yoke_o{t}", rev=(t == "R"))
        sew(f"back_side_{t}", "dart", "back_center", f"dart_{t}", rev=(t == "R"))
        sew(f"back_side_{t}", "waist", f"skirt_{t}", "waist_o")
        sew("back_center", f"yoke_i{t}", "yoke", f"yoke_i{t}")
        sew("back_center", f"waist_i{t}", f"skirt_{t}", "waist_i", rev=(t == "R"))
    c.sew("skirt_R", "cb", "skirt_L", "cb", "vent below z=200")
    return c, arms


# ---- sleeves ---------------------------------------------------------------------------------------------------------
# front-view outline of the hanging sleeve (photo, left/right averaged): z, outer x, inner x; then depth half width and centre y
_SL = np.array([[620, 259, 193, 71, 6], [560, 268, 192, 70, 13], [531, 272, 193, 68, 15], [419, 284, 199, 62, 22], [307, 294, 206, 55, 31], [180, 304, 208, 47, 46]], float)[::-1]
_sl = [Pchip(_SL[:, 0], _SL[:, k]) for k in (1, 2, 3, 4)]
Z_BICEP, Z_CUFF, Z_ELBOW = 560.0, 180.0, 550.0


def sleeve_section(z, phi, s):
    """phi 0 outer, 90 front, 180 inner, 270 back (deg in rad)"""
    o, i, d, y0 = (f(z) for f in _sl)
    return np.stack([s * ((o + i) / 2 + (o - i) / 2 * np.cos(phi)), y0 + d * np.sin(phi), np.broadcast_to(z, np.shape(phi)) + 0.0], -1)


def clear_torso(P, s, gap=4.0):
    """push sleeve points sideways until they clear the torso section at their height"""
    z = P[:, 2]; b = np.where(P[:, 1] >= 0, bf_of(z), bb_of(z))
    w = np.maximum(1 - np.minimum(np.abs(P[:, 1]) / b, 1) ** N, 0) ** (1 / N) * a_of(z) + gap
    w = np.where(np.abs(P[:, 1]) >= b, -1e9, w)
    Q = P.copy(); Q[:, 0] = s * np.maximum(s * P[:, 0], w)
    return Q


def sleeves(c, arms, h=12.0):
    """adds sleeve_top_*, sleeve_upper_*, sleeve_lower_* and sews them into the armholes"""
    for s, t in ((1, "R"), (-1, "L")):
        A = arms[t]; P0, S = A["P"][:-1], A["S"]; n = len(P0); L = S[-1]
        # target phi at the bicep ring: shoulder -> 0, underarm (side line) -> 180, by arc length each way
        iu = int(np.argmin(P0[:, 2]))
        ph = np.where(np.arange(n) <= iu, np.pi * S[:n] / S[iu], np.pi + np.pi * (S[:n] - S[iu]) / (L - S[iu]))
        # cap: Hermite from the armhole to the bicep section
        B = clear_torso(sleeve_section(Z_BICEP, ph, s), s)
        ch = np.linalg.norm(B - P0, axis=1)[:, None]
        top = np.clip((P0[:, 2:3] - 602) / (816 - 602), 0, 1)
        T0 = np.c_[s * (0.25 + 0.1 * top[:, 0]), 0.0 * top[:, 0], -np.ones(n)]
        T0 = T0 / np.linalg.norm(T0, axis=1)[:, None] * ch * 1.0
        T1 = B - clear_torso(sleeve_section(Z_BICEP + 1.0, ph, s), s)         # the lower sleeve's own slope: no kink at the join
        T1 = T1 / np.linalg.norm(T1, axis=1)[:, None] * ch
        m = 20
        rings = []
        for u in np.linspace(0, 1, m + 1):
            H = (2 * u**3 - 3 * u**2 + 1, u**3 - 2 * u**2 + u, -2 * u**3 + 3 * u**2, u**3 - u**2)
            rings.append(H[0] * P0 + H[1] * T0 + H[2] * B + H[3] * T1)
        zs = np.linspace(Z_BICEP, Z_CUFF, int(round((Z_BICEP - Z_CUFF) / h)) + 1)[1:]
        # even out columns below the bicep: blend to equal arc length so the cuff mesh is regular
        for z in zs:
            rings.append(clear_torso(sleeve_section(z, ph, s), s))
        G = np.array(rings)                            # (rings, n, 3)
        ie = m + int(np.argmin(np.abs(zs - Z_ELBOW))) + 1
        k = A["k"]
        # seams: back sleeve seam starts just below the yoke and runs to the outer back; front underarm seam near the side seam
        jb, jf = (k["princess"] + k["yoke"]) // 2 + 1, k["side"]
        G = _shift_seams(G, ph, jf, jb, m, s)
        col = np.arange(n + 1) % n
        def grid(name, j0, j1, r0, r1, armedge):
            cols = np.array([j % n for j in range(j0, j1 + 1)]); rows = np.arange(r0, r1 + 1)
            V = G[np.ix_(rows, cols)].reshape(-1, 3); nc = len(cols); nr = len(rows)
            idx = np.arange(nr * nc).reshape(nr, nc)
            a, b_, d, e = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()
            F = np.vstack([np.c_[a, d, b_], np.c_[b_, d, e]])
            if s < 0: F = F[:, ::-1]
            return c.add(Panel(name, V, F, dict(top=idx[0], bottom=idx[-1], first=idx[:, 0], last=idx[:, -1])))
        R = len(G) - 1
        topn, up, lo = f"sleeve_top_{t}", f"sleeve_upper_{t}", f"sleeve_lower_{t}"
        p = grid(topn, jb, n + jf, 0, R, None)
        p.edges["last_u"], p.edges["last_l"] = p.edges["last"][:ie + 1], p.edges["last"][ie:]
        p.edges["first_u"], p.edges["first_l"] = p.edges["first"][:ie + 1], p.edges["first"][ie:]
        grid(up, jf, jb, 0, ie, None); grid(lo, jf, jb, ie, R, None)
        c.sew(topn, "last_u", up, "first"); c.sew(topn, "last_l", lo, "first")
        c.sew(topn, "first_u", up, "last"); c.sew(topn, "first_l", lo, "last"); c.sew(up, "bottom", lo, "top")
        # armhole: body edges run shoulder->front->under->back->shoulder in station order
        T, U = c.panels[topn], c.panels[up]
        off = n - jb
        T.edges["arm_yoke"] = T.edges["top"][k["yoke"] - jb: off + 1]
        T.edges["arm_back"] = T.edges["top"][: k["yoke"] - jb + 1]
        T.edges["arm_front"] = T.edges["top"][off: off + jf + 1]
        U.edges["arm_side"] = U.edges["top"][: k["princess"] - jf + 1]
        U.edges["arm_back"] = U.edges["top"][k["princess"] - jf:]
        bs = c.panels[f"back_side_{t}"]
        bs.edges["arm_lo"], bs.edges["arm_hi"] = bs.edges["armhole"][: jb - k["princess"] + 1], bs.edges["armhole"][jb - k["princess"]:]
        y = c.panels["yoke"]; e = y.edges[f"armhole_{t}"]; y.edges[f"arm_{t}"] = e if t == "R" else e[::-1]
        c.sew(f"front_{t}", "armhole", topn, "arm_front", "armhole")
        c.sew(f"side_{t}", "armhole", up, "arm_side", "armhole")
        c.sew(f"back_side_{t}", "arm_lo", up, "arm_back", "armhole")
        c.sew(f"back_side_{t}", "arm_hi", topn, "arm_back", "armhole")
        c.sew("yoke", f"arm_{t}", topn, "arm_yoke", "armhole")
    return c


def _shift_seams(G, ph, jf, jb, m, s):
    """Below the cap the columns slide round the sleeve so the back seam drifts to the outer back (photo) and columns
    between seams stay evenly spaced."""
    n = G.shape[1]; out = G.copy()
    for r in range(1, len(G)):
        u = min(1.0, r / m)
        z = G[r, :, 2].mean()
        w = np.clip((Z_BICEP + 120 - z) / 260, 0, 1)
        fb = np.radians(300 + 15 * w) * u + ph[jb] * (1 - u)      # back seam angle
        ff = np.radians(150) * u + ph[jf] * (1 - u)                # front/under seam angle
        j = np.arange(n, dtype=float)
        inner = (j >= jf) & (j <= jb)
        tgt = np.where(inner, ff + (fb - ff) * (j - jf) / (jb - jf), 0.0)
        jo = np.where(j < jf, j + n, j)
        tgt = np.where(inner, tgt, fb + (ff + 2 * np.pi - fb) * (jo - jb) / (n + jf - jb))
        tgt = tgt * u + np.where(j < jf, ph + 2 * np.pi, ph) * (1 - u)
        # sample ring r at the new angles
        pe = np.r_[ph - 2 * np.pi, ph, ph + 2 * np.pi, ph[0] + 4 * np.pi]
        Q = np.vstack([G[r]] * 3 + [G[r][:1]])
        for a in range(3):
            out[r, :, a] = np.interp(tgt, pe, Q[:, a])
    return out


def girth(z, n=720):
    P = surf(np.linspace(0, 2 * np.pi, n), np.full(n, z - Z_ARCH))
    return float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum())


def build(h=12.0):
    c, arms = torso(h)
    c.meta["girth"] = {str(z): round(girth(z), 1) for z in (590, 420, 30)}
    c.meta["armhole"] = round(float(arms["R"]["S"][-1]), 1)
    return sleeves(c, arms, h)
