"""A tailor's form made to measure (own design): neck, shoulders and torso, no head, arms or legs. Same interface as body_mesh.Body, so
place, drape and the checks use it like any other body: mannequin.use_body({"chest": 1000, "waist": 880, "hip": 1000, "who": "man"}).

The torso is a stack of smooth sections (width, front depth, back depth) scaled until a tape round the chest, waist, hip and neck reads the
measurements asked for. Measurements nobody typed come from the proportion table of FreeSewing's `models` package (MIT licence, Joost De
Cock and contributors): an average man and woman plus one growth exponent per measurement, driven here by the girth that was given.
https://github.com/freesewing/freesewing/blob/develop/packages/models/src/neckstimate.mjs (`base` and `ratio`, read 1 Jan 2027)
Waist and hip defaults: EN 13402-3 as tabulated at https://en.wikipedia.org/wiki/EN_13402 (men: waist = chest - 12 cm; women: hip by waist)."""
import numpy as np

from .mannequin import _round_cone, _smin

# (woman, man), growth exponent. Millimetres; degrees for the slope.
TABLE = {"chest": ((925, 1000), 1.0), "hpsToWaistBack": ((395, 470), 0.65), "neck": ((340, 380), 1.0), "shoulderSlope": ((13, 13), 0.0),
         "shoulderToShoulder": ((415, 450), 0.65), "waist": ((750, 810), 0.85), "waistToArmpit": ((170, 210), 0.65)}
EN_WAIST = (60, 64, 68, 72, 76, 80, 84, 88, 94, 100, 106, 112, 118, 124, 130, 136)
EN_HIP = (84, 88, 92, 96, 100, 104, 108, 112, 117, 122, 127, 132, 137, 142, 147, 152)
# own sections, cm: height, half width, depth in front of and behind the axis, squareness. Shaped by eye, then scaled to the tape.
MAN = ((74, 15.8, 9.6, 10.6, 2.5), (84, 17.0, 10.4, 11.9, 2.45), (92, 17.3, 10.8, 12.4, 2.35), (100, 16.5, 11.0, 11.0, 2.3), (109, 15.2, 11.0, 9.3, 2.25), (118, 15.7, 11.5, 9.9, 2.25),
       (126, 16.8, 12.3, 11.0, 2.3), (132, 17.7, 12.4, 11.7, 2.35), (138, 18.3, 11.0, 11.9, 2.4), (143, 18.3, 8.4, 11.0, 2.4), (147, 16.5, 5.6, 8.8, 2.3), (150, 12.0, 4.2, 7.0, 2.2), (153, 6.0, 4.0, 5.6, 2.0))
WOMAN = ((74, 16.6, 9.6, 10.8, 2.4), (84, 17.9, 10.2, 12.2, 2.35), (92, 17.5, 10.3, 12.5, 2.25), (100, 15.4, 10.0, 10.5, 2.2), (109, 13.2, 9.4, 8.6, 2.15), (118, 13.9, 9.8, 9.0, 2.15),
         (126, 15.4, 11.0, 10.0, 2.2), (132, 16.0, 11.0, 10.6, 2.25), (138, 16.4, 9.4, 10.7, 2.3), (143, 16.4, 7.2, 9.8, 2.35), (147, 14.6, 5.2, 7.9, 2.3), (150, 10.6, 4.0, 6.4, 2.2), (153, 5.4, 3.8, 5.2, 2.0))
LEVELS = {"man": {"hip": 92.0, "waist": 109.0, "chest": 130.0, "neck": 156.0}, "woman": {"hip": 88.0, "waist": 109.0, "chest": 128.0, "neck": 156.0}}  # heights on a 180 cm figure where each tape goes, cm
TOP, BOTTOM = 160.0, 76.0
STATURE = {"man": 1.0, "woman": 0.935}  # of 180 cm. 168 cm for the woman is our choice, not a claim about a population


def proportion(key, factor, who="man"):
    """the table's value for a body whose driving girth is `factor` times the average one"""
    (w, m), r = TABLE[key]
    b = m if who == "man" else w
    return b + (factor * b - b) * r


def hip_for(waist_mm, who="man"):
    """EN 13402-3 women's hip for a waist; the men's table has no hip, so a man's defaults to the chest its waist implies (drop 12)"""
    return float(np.interp(waist_mm / 10.0, EN_WAIST, EN_HIP)) * 10.0 if who == "woman" else waist_mm + 120.0


class Form:
    def __init__(self, chest, waist, hip, who="man", shoulder=None, neck=None, res_cm=0.6):
        from scipy.interpolate import PchipInterpolator
        self.who, self.res = who, res_cm
        self.s, self.L = STATURE[who], LEVELS[who]
        f = chest / TABLE["chest"][0][1 if who == "man" else 0]
        self.shoulder = shoulder or proportion("shoulderToShoulder", f, who)
        self.neck = neck or proportion("neck", f, who)
        self.T = np.array(MAN if who == "man" else WOMAN, float)
        self._pch = PchipInterpolator
        want = {"hip": hip, "waist": waist, "chest": chest, "neck": self.neck}
        k = {n: 1.0 for n in want}
        for _ in range(12):  # one width factor per level, until the tape reads right
            self._shape(k)
            self.girths = {n: self.girth(self.L[n] * self.s) for n in want}
            if all(abs(self.girths[n] - want[n]) < 0.5 for n in want):
                break
            for n in want:
                k[n] *= want[n] / self.girths[n]

    def _shape(self, k):
        T, P = self.T, self._pch
        self.half = self.shoulder / 20.0 / self.s  # shoulder point, cm from the centre, unscaled figure
        top = self.half / 22.5 if self.who == "man" else self.half / 20.75
        zk = P([70.0, self.L["hip"], self.L["waist"], self.L["chest"], 145.0, 153.0], [k["hip"], k["hip"], k["waist"], k["chest"], top, top])
        z = np.arange(T[0, 0] - 1, T[-1, 0] + 0.1, 0.25)
        kk = zk(np.clip(z, 70, 153))
        from scipy.ndimage import gaussian_filter1d
        C = [gaussian_filter1d(P(T[:, 0], T[:, i], extrapolate=True)(z), 6.0, mode="nearest") for i in range(1, 5)]
        self.z, self.A, self.Bf, self.Bb, self.N = z, C[0] * kk, C[1] * kk, C[2] * kk, C[3]
        self.kn, self.kc = k["neck"], k["chest"]
        self.at_chest = float(np.interp(self.L["chest"], z, self.A))

    def field(self, p, arm_angle=None):
        """signed distance-like field, cm"""
        p = np.asarray(p, float) / self.s
        z = p[..., 2]
        a, bf, bb, n = (np.interp(z, self.z, c) for c in (self.A, self.Bf, self.Bb, self.N))
        x, y = np.abs(p[..., 0]), p[..., 1] + 0.5
        b = np.where(y > 0, bf, bb)
        d = (((x / a) ** n + (np.abs(y) / b) ** n) ** (1 / n) - 1) * np.minimum(a, b) * 0.95
        d = -_smin(-d, self.z[-1] - 1.5 - z, 3.0)
        q = np.stack([x, p[..., 1], z], -1)
        h, m = self.half, self.who == "man"
        r = (5.5 if m else 4.7) * (0.5 + 0.5 * self.kc)
        zs = 141.8 if m else 142.6
        cap = np.array([h - r - 0.6, -1.5, zs])
        d = _smin(d, _round_cone(q, cap, np.array([0.60 * self.at_chest, -0.9, zs - 17.0]), r, 0.72 * r), 6.0)  # shoulder and the side under it in one line, as a form without arms has
        if not m:
            k = self.kc
            d = _smin(d, _round_cone(q, np.array([6.6 * k, 4.6 * k, 130.5]), np.array([8.0 * k, 6.6 * k, 127.3]), 6.4 * k, 6.2 * k), 6.0)
        neck = _round_cone(p, np.array([0, -2.6, 146.0]), np.array([0, -0.2, 166.0]), 6.2 * self.kn, 5.7 * self.kn)
        d = _smin(d, neck, 6.0)
        rr = 0.8  # rounded rims where the form is cut: neck, armholes, bottom
        dn = np.maximum(zs + 2.0 - z, 0.0)
        plate = (x - (h - 0.8) + 0.14 * dn - 0.07 * np.maximum(dn - 12.0, 0.0) ** 2) * 0.99  # the flat plate a form has where an arm would be: from the shoulder point 8 degrees inward going down to the armpit (by eye, ours)
        for cut in (z - TOP, BOTTOM - z, plate):
            d = -_smin(-d, -cut, rr)
        return d * self.s

    def girth(self, z_cm, n=240, rmax=48.0):
        """a tape round the form at a height: convex hull of the section, mm"""
        from scipy.spatial import ConvexHull
        a = np.linspace(0, 2 * np.pi, n, endpoint=False)
        r = np.linspace(2.0, rmax, 160)
        P = np.stack([r[None] * np.cos(a)[:, None], r[None] * np.sin(a)[:, None], np.full((n, len(r)), z_cm)], -1)
        f = self.field(P)
        i, k = np.maximum(np.argmax(f > 0, axis=1), 1), np.arange(n)
        R = r[i - 1] - f[k, i - 1] * (r[i] - r[i - 1]) / (f[k, i] - f[k, i - 1])
        return float(ConvexHull(np.c_[R * np.cos(a), R * np.sin(a)]).area) * 10.0  # of a 2D hull `area` is the perimeter

    def profile(self, top, low, n=6):
        """[(mm below `top`, girth there)] at n evenly spaced heights down to `low`, read with the tape on this form"""
        a, b = self.L[top] * self.s, self.L[low] * self.s
        return [(float(a - z) * 10.0, self.girth(z)) for z in np.linspace(a, b, n + 1)[1:]]

    def level(self, name):
        """height of a tape level, metres"""
        return self.L[name] * self.s / 100.0

    def shoulder_ridge(self, x_cm):
        """top of the shoulder at a distance from the centre: (y, z) in cm"""
        y = np.linspace(-9, 7, 33)
        z = np.linspace(135, 158, 461) * self.s
        f = self.field(np.stack(np.broadcast_arrays(np.full((1, 1), x_cm), y[:, None], z[None]), -1))
        top = np.where((f < 0).any(1), z[len(z) - 1 - np.argmax((f < 0)[:, ::-1], axis=1)], -1)
        i = int(np.argmax(top))
        return float(y[i]), float(top[i])

    def joints(self, arm_angle=None):
        h, s = self.half * self.s, self.s
        J = {}
        for g, n in ((1, "R"), (-1, "L")):
            S = np.array([g * (h - 5), -1.5 * s, 143.0 * s])
            d = np.array([g * 0.77, 0.0, -0.64])
            J[f"shoulder_{n}"], J[f"elbow_{n}"], J[f"wrist_{n}"] = S, S + 30 * s * d, S + 55 * s * d
            J[f"arm_dir_{n}"] = J[f"fore_dir_{n}"] = d
            for i, (k, z) in enumerate((("hip", 90), ("knee", 50), ("ankle", 8))):
                J[f"{k}_{n}"] = np.array([g * (9.4 + i), 0.0, z * s])
        J["nape"] = np.array([0.0, -7.0 * s, 152.0 * s])
        return J

    def rest_arm_angle(self):
        return 50.0

    def arm_weights(self, V):
        return {n: np.zeros(len(V)) for n in ("R", "L")}

    def mesh(self):
        from skimage.measure import marching_cubes
        r = self.res
        hi = np.array([self.half * self.s + 2, max(self.Bf) * self.s + 8, (TOP + 2) * self.s])
        lo = np.array([-hi[0], -(max(self.Bb) * self.s + 3), (BOTTOM - 2) * self.s])
        hi[0] = max(hi[0], max(self.A) * self.s + 2)
        lo[0] = -hi[0]
        n = np.ceil((hi - lo) / r).astype(int) + 1
        ax = [lo[i] + np.arange(n[i]) * r for i in range(3)]
        vol = self.field(np.stack(np.meshgrid(*ax, indexing="ij"), -1)).astype(np.float32)
        v, f, _, _ = marching_cubes(vol, 0.0, spacing=(r,) * 3)
        return ((v + lo) / 100.0).astype(np.float64), f[:, ::1].astype(np.int32)

    def normals(self, V):
        """outward unit normals from the field, for drawing (smoother than averaging facets); V in metres"""
        P, e = np.asarray(V) * 100.0, 0.25
        g = np.stack([self.field(P + e * np.eye(3)[i]) - self.field(P - e * np.eye(3)[i]) for i in range(3)], -1)
        return g / np.maximum(np.linalg.norm(g, axis=1, keepdims=True), 1e-9)
