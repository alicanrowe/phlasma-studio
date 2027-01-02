"""Pattern drafting from body measurements: a sleeveless vest and an A-line skirt. Pure geometry, millimetres; y up, x across.

Vest: the construction of FreeSewing's Brian (a menswear bodice block) with the insets of Wahid (its waistcoat), both MIT licence, Joost De
Cock and contributors, rewritten here from the published drafting steps and default options (read 1 Jan 2027):
  https://github.com/freesewing/freesewing/blob/develop/designs/brian/src/base.mjs     neck width = 1.05 neck / 4.8; back neck depth = 5 % of
      neck; shoulder line at the measured slope out to half the shoulder width; underarm at waist - 0.905 x waist-to-armpit (armhole depth 2 %,
      half of 15 % biceps ease); chest quarter = (chest + ease) / 4; across-back 97-98 % of the shoulder; armhole through pitch and hollow points
  https://github.com/freesewing/freesewing/blob/develop/designs/wahid/src/options.mjs  shoulder inset 10 %, neck inset 5 %, front and back armhole
      inset 15 % of the shoulder seam, front armhole deeper by 0.5 % of the chest, waist and hip ease 8 %
      the waist reduction is shared over the side seams and darts (wahid/src/shared.mjs, constructMainDart), the dart at mid front
      panel with its tip 35 % of the way up from the waist
Ours, not theirs: no dart in the back (the back keeps that ease), the front dart runs out at the hem at its waist width, 6 % ease at the hem, and
the fronts meet edge to edge on a zip.

Skirt: simple geometry derived here. A skirt with no darts that has the waist girth W at the top and the hip girth H at depth D is a cone; its flat
pattern is a ring sector of angle (H - W) / D and inner radius W / angle, cut into a front and two backs. Same idea as closing the waist dart of a
straight block to open the hem."""
import numpy as np

from . import form as F


def bez(p0, p1, p2, p3, n=80):
    t = np.linspace(0, 1, n)[:, None]
    p0, p1, p2, p3 = (np.asarray(p, float) for p in (p0, p1, p2, p3))
    return (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * p3


def chain(*parts):
    return np.vstack([parts[0]] + [p[1:] for p in parts[1:]])


def length(P):
    return float(np.linalg.norm(np.diff(np.asarray(P, float), axis=0), axis=1).sum())


def resample(P, step=4.0):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    s = np.linspace(0, d[-1], max(2, int(np.ceil(d[-1] / step)) + 1))
    return np.c_[np.interp(s, d, P[:, 0]), np.interp(s, d, P[:, 1])]


class Piece:
    """name, lines = [(edge name, polyline)] walked anticlockwise, each ending where the next begins"""

    def __init__(self, name, lines, grain, notches=(), cut=1, **spec):
        self.name, self.grain, self.notches, self.cut, self.spec = name, grain, list(notches), cut, spec
        self.edges = [n for n, _ in lines]
        self.lines = [np.asarray(P, float) for _, P in lines]

    def line(self, edge):
        return self.lines[self.edges.index(edge)]

    def outline(self):
        return np.vstack([P[:-1] for P in self.lines])

    def cut_line(self, sa):
        """the outline grown by the seam allowance, mitred at the corners"""
        from shapely.geometry import Polygon
        O = np.vstack([P[:-1] for n, P in zip(self.edges, self.lines) if not n.startswith("dart")])  # a dart is stitched and folded, not cut out
        g = Polygon(O).buffer(sa, join_style="mitre", mitre_limit=2.0) if sa > 0 else Polygon(O)
        return np.array(g.exterior.coords)[:-1]

    def job(self, step=4.0):
        pts = []
        for P in self.lines:
            Q = resample(P, step)[:-1]
            pts += [[round(float(x), 4), round(float(y), 4), 0 if i == 0 else 1] for i, (x, y) in enumerate(Q)]
        return {"name": self.name, "points": pts, **self.spec}


def mirrored(piece, name, **spec):
    """the other-hand piece: x flipped, edges walked the other way so they stay anticlockwise"""
    fl = np.array([-1.0, 1.0])
    return Piece(name, [(e, P[::-1] * fl) for e, P in zip(piece.edges[::-1], piece.lines[::-1])], [[-x, y] for x, y in piece.grain], [(e, 1 - f) for e, f in piece.notches], piece.cut, **{**piece.spec, **spec})


def seam(pieces, a, ea, b, eb, kind="plain", flip=True, a0=0.0, a1=1.0, b0=0.0, b1=1.0):
    """sew edge `ea` of piece a to edge `eb` of piece b; flip when the two edges run opposite ways (they do, for two anticlockwise outlines)"""
    i, j = (next(k for k, p in enumerate(pieces) if p.name == n) for n in (a, b))
    if flip:
        b0, b1 = b1, b0
    return {"a": i, "la": pieces[i].edges.index(ea), "a0": a0, "a1": a1, "b": j, "lb": pieces[j].edges.index(eb), "b0": b0, "b1": b1, "kind": kind, "edges": [ea, eb]}


def shoulder_fit(ridge, nx, sx):
    """(neck point, slope) of the shoulder seam. ridge = [(mm from the centre, mm high)] along the top of the body's shoulder: the neck point goes out
    until the seam's straight line no longer climbs the side of the neck, where the whole garment would hang from that one point, and the slope is the
    body's own. At most 35 mm wider than drafted (ours). Without a ridge: the average slope of the size table."""
    if ridge is None:
        return nx, float(np.radians(F.TABLE["shoulderSlope"][0][1]))
    x, z = np.asarray(ridge, float).T

    def h(a):
        return float(np.interp(a, x, z))
    end = sx - 0.12 * (sx - nx)
    xs = np.arange(nx, nx + 25.1, 1.0)
    n = next((a for a in xs if (h(a - 5) - h(a + 5)) / 10.0 <= (h(a) - h(end)) / (end - a)), xs[-1])
    n += 10.0  # worn, the body draws both seams in toward the neck by about a fifth of its width (drapes of 84 to 128 cm chests): room for that, ours
    return float(n), float(np.arctan((h(n) - h(end)) / (end - n)))


def vest(m):
    """m: chest, waist, hip, ease, length, shoulder, neck, neck_drop, neckline ("v" or "round"), zip -> (pieces, seams, facts)"""
    who = m.get("who", "man")
    f = m["chest"] / F.TABLE["chest"][0][who == "man"]
    waist_y = F.proportion("hpsToWaistBack", f, who)
    armpit = F.proportion("waistToArmpit", f, who)
    quarter = (m["chest"] + m["ease"]) / 4.0
    nx = 1.05 * m["neck"] / 4.8
    sx = m["shoulder"] / 2.0
    nx, slope = shoulder_fit(m.get("ridge"), nx, sx)
    hps, tip = np.array([nx, 0.0]), np.array([sx, -(sx - nx) * np.tan(slope)])
    u = (tip - hps) / np.linalg.norm(tip - hps)
    L = np.linalg.norm(tip - hps)
    hps_i, tip_i = hps + u * 0.05 * L, tip - u * 0.10 * L
    under_y = -(waist_y - 0.905 * armpit)
    spare = max(0.0, m["chest"] + m["ease"] - 1.08 * m["waist"]) / 4.0  # a quarter of what the waist must lose to keep Wahid's 8 % ease there
    take, dart = (min(12.0, 0.3 * spare), min(12.0, 0.3 * spare)) if who == "man" else (min(16.0, 0.4 * spare), min(22.0, 0.6 * spare))  # per edge. Wahid shares it over twelve edges; the four of its back darts are not here, so the eight that are take it. On a curved form the front darts take most. On a straight one a deep dart would raise a bust where there is none, and a deep side seam an hourglass: each takes a little and the rest stays in as room, so it hangs nearly straight (ours; draped three ways)
    nb = 0.15 * m["neck"]  # deeper than Brian's 5 %, a shirt's: the edge lies level below the neck's base instead of riding up it and puckering (ours; 5, 7.5, 12 and 15 % were draped)
    fall = 0.018 * m["chest"]  # the front travels over the chest, so its hem is cut lower toward the centre (ours; set by draping it level)
    hem_y = hps_i[1] - m["length"]
    for _ in range(4):  # length: from the neck point straight down the front to its hem
        level = np.interp(-hem_y, [waist_y, waist_y + 0.36 * waist_y], [m["waist"], m["hip"]])  # body girth where the hem falls
        hipq = float(np.clip(1.06 * level / 4.0 + dart / 2.0, quarter - take, quarter + 12.0))
        shut = hipq - (2 * dart if dart > 3 and hem_y < -waist_y - 30 else 0.0)
        hem_y = hps_i[1] - m["length"] + fall * (0.5 + 0.5 * np.cos(np.pi * hps_i[0] / shut))

    def side():
        """hem -> underarm, taken in at the waist; the same curve front and back so the seam matches by construction"""
        A, W, H = np.array([quarter, under_y]), np.array([quarter - take, -waist_y]), np.array([hipq, hem_y])
        up, dn = A[1] - W[1], W[1] - H[1]
        if dn < 40:
            return bez(H, H + [0, 0.35 * (A[1] - H[1])], A - [0, 0.35 * (A[1] - H[1])], A)
        return chain(bez(H, H + [(W[0] - H[0]) * 0.25, dn * 0.35], W - [0, dn * 0.4], W), bez(W, W + [0, up * 0.4], A - [(A[0] - W[0]) * 0.2, up * 0.35], A))

    def armhole(inset, deeper):
        """underarm -> shoulder tip through the hollow and the pitch point"""
        pitch = np.array([0.97 * sx - inset - deeper, (tip[1] + under_y) / 2.0])
        A, S = np.array([quarter, under_y]), tip_i
        corner = np.array([pitch[0], A[1]])
        dx, dy = A[0] - corner[0], pitch[1] - A[1]
        hollow = corner + 0.5 * dx * dy / (dx + dy)  # half way from the square corner to the chord, on the 45 degree line
        t = np.array([-dx, dy]) / np.hypot(dx, dy)
        low = chain(bez(A, A - [dx * 0.30, 0], hollow - t * 0.19 * np.hypot(dx, dy), hollow), bez(hollow, hollow + t * 0.30 * np.hypot(dx, dy) * 0.8, pitch - [0, dy * 0.45], pitch))
        n = np.array([u[1], -u[0]])  # square to the shoulder seam, pointing down
        return chain(low, bez(pitch, pitch + [0, (S[1] - pitch[1]) * 0.5], S + n * (S[1] - pitch[1]) * 0.35, S))
    inset = 0.15 * L
    ab, af = armhole(inset, 0.0), armhole(inset, 0.005 * m["chest"])
    n_in = np.array([u[1], -u[0]])
    back_neck = bez(hps_i, hps_i + n_in * nb * 0.75, [hps_i[0] * 0.55, -nb], [0.0, -nb])  # shoulder -> centre back
    drop = m["neck_drop"]
    cf = np.array([0.0, -drop])
    if m.get("neckline", "v") == "v":
        fn = bez(cf, cf + [hps_i[0] * 0.55, drop * 0.34], hps_i + n_in * drop * 0.34, hps_i)
    else:
        fn = bez(cf, cf + [hps_i[0] * 0.80, 0.0], hps_i + n_in * drop * 0.55, hps_i)
    fl = np.array([-1.0, 1.0])
    s = side()
    full = [("side_r", s), ("armhole_r", ab), ("shoulder_r", np.array([tip_i, hps_i])), ("neck", chain(back_neck, back_neck[::-1] * fl)), ("shoulder_l", np.array([hps_i, tip_i]) * fl), ("armhole_l", ab[::-1] * fl),
            ("side_l", s[::-1] * fl), ("hem", np.array([[-hipq, hem_y], [hipq, hem_y]]))]
    wl = length(s[: int(np.argmin(np.abs(s[:, 1] + waist_y))) + 1]) / length(s)
    notch = [("side_r", wl), ("side_l", 1 - wl), ("shoulder_r", 0.5), ("shoulder_l", 0.5), ("neck", 0.5), ("hem", 0.5)]
    g = [[0.0, hem_y + 80], [0.0, -nb - 80]]
    half = 2 * quarter
    a, b = half / np.pi * 1.12, half / np.pi * 0.90
    wrap = {"half": half / 1000, "a": a / 1000, "b": b / 1000}
    back = Piece("back", full, g, notch, wrap={**wrap})
    dc, top = max(quarter * 0.5, hps_i[0] + dart + 12.0), -waist_y + (0.28 if who == "man" else 0.35) * waist_y  # dart centre and tip: Wahid's `constructMainDart`, moved out on a small size so the length runs clear of it, and ending lower on a straight form (ours)
    leg = chain(np.array([[dc - dart, hem_y], [dc - dart, -waist_y - 20]]), bez([dc - dart, -waist_y - 20], [dc - dart, -waist_y + 0.35 * (top + waist_y)], [dc - 0.15 * dart, top - 0.35 * (top + waist_y)], [dc, top]))
    leg2 = np.c_[2 * dc - leg[:, 0], leg[:, 1]][::-1]

    def hem(xa, xb):
        """heights follow the hem with the dart closed, so it sews up without a step"""
        x = np.linspace(xa, xb, 30)
        s = np.where(x > dc, x - 2 * dart, x) / (hipq - 2 * dart)
        return np.c_[x, hem_y - fall * (0.5 + 0.5 * np.cos(np.pi * s))]
    if not (dart > 3 and hem_y < -waist_y - 30):
        dart = 0.0
    leg = leg + np.c_[np.zeros(len(leg)), np.where(np.arange(len(leg)) == 0, hem(dc - dart, dc - dart)[0, 1] - hem_y, 0.0)]
    leg2 = np.c_[2 * dc - leg[:, 0], leg[:, 1]][::-1]
    hemline = [("hem_f", np.vstack([hem(0.0, dc - dart)[:-1], leg[:1]])), ("dart_f", leg), ("dart_s", leg2), ("hem_s", chain(leg2[-1:], hem(dc + dart, hipq)[1:]))] if dart else [("hem", hem(0.0, hipq))]
    gx = 0.55 * (dc - dart)  # the grain arrow: between the zip and the dart, square to the hem
    fr = Piece("front right", [*hemline, ("side", s), ("armhole", af), ("shoulder", np.array([tip_i, hps_i])), ("neck", fn[::-1]), ("front", np.array([cf, [0.0, hem_y - fall]]))],
               [[gx, hem_y + 60], [gx, -drop - 30.0]], [("side", wl), ("shoulder", 0.5), *([("hem_f", 1.0), ("hem_s", 0.0)] if dart else [])])
    flp = mirrored(fr, "front left")
    # bearing: the back's +x is the wearer's left (engine convention), so the front whose side sits at +x is measured from centre front
    fr.spec["wrap"] = {**wrap, "x0": half / 1000}
    flp.spec["wrap"] = {**wrap, "x0": half / 1000}
    P = [back, fr, flp]
    # +x on the back meets -x of a front (x0 puts x = -quarter at half - quarter, the same side seam)
    S = [seam(P, "back", "side_r", "front left", "side"), seam(P, "back", "side_l", "front right", "side"), seam(P, "back", "shoulder_r", "front left", "shoulder"), seam(P, "back", "shoulder_l", "front right", "shoulder"),
         seam(P, "front right", "front", "front left", "front", kind="zip")]
    if len(hemline) > 1:
        S += [seam(P, n, "dart_f", n, "dart_s", kind="dart") for n in ("front right", "front left")]
    return P, S, {"underarm_y": under_y, "waist_y": -waist_y, "hem_y": hem_y, "quarter": quarter, "take_in": take, "back_neck_y": -nb, "dart_x": dc, "front_hem_y": hps_i[1] - m["length"], "hps": hps_i.tolist(), "tip": tip_i.tolist()}


def skirt(m):
    """m: waist, waist_ease, ease, length, flare, band, profile -> (pieces, seams, facts). profile = [(mm below the waist, girth of the body there)], the hip last:
    the cone must clear every one of them by the ease, and the tightest sets its angle"""
    W, L = m["waist"] + m["waist_ease"], m["length"] - m["band"]
    low = m["profile"][-1][0]
    fit = max((g + m["waist_ease"] + (m["ease"] - m["waist_ease"]) * d / low - W) / (d - m["band"] / 2.0) for d, g in m["profile"] if d > 0.4 * low)  # ease grows from the waist's to the hip's; the band is centred on the waist; the skirt starts half a band below it
    D = m["profile"][-1][0] - m["band"] / 2.0
    ang = max(fit, 0.06) + m["flare"] / L
    r0 = W / ang
    R = r0 + L
    q = ang / 4.0

    def arc(r, a0, a1, n=80):
        t = np.linspace(a0, a1, n)
        return np.c_[r * np.sin(t), r0 - r * np.cos(t)]  # apex at (0, r0): the waist's middle is the origin, the hem hangs below

    def level(t):
        """extra length toward the sides and the back, so the hem hangs level: a flared skirt stands out most over the hips, which lifts it there. Measured
        on drapes of 62 to 98 cm waists, 38 to 78 cm long (ours); nothing at the centre front, where the length is taken"""
        w = np.pi * np.asarray(t, float) / (2 * q)
        return L * (0.012 * (1 - np.cos(w)) + 0.0125 * (1 - np.cos(2 * w)))

    def hemline(t0, a0, a1, n=120):
        """the hem of a panel whose own angle 0 lies at angle t0 of the skirt, seen from the centre front"""
        t = np.linspace(a0, a1, n)
        r = R + level(t + t0)
        return np.c_[r * np.sin(t), r0 - r * np.cos(t)]
    side = R + float(level(q))
    back_r = R + float(level(2 * q))

    def ray(t, r_a, r_b):
        return np.array([[r_a * np.sin(t), r0 - r_a * np.cos(t)], [r_b * np.sin(t), r0 - r_b * np.cos(t)]])
    a, b = W / (2 * np.pi) * 1.10, W / (2 * np.pi) * 0.92
    wr = {"apex": [0.0, r0 / 1000], "span": ang / 2, "r0": r0 / 1000, "a": a / 1000, "b": b / 1000, "clear": 0.012}
    nd, nb = D / (side - r0), D / (back_r - r0)  # where the hip notch falls along a side and along the back
    front = Piece("front", [("hem", hemline(0.0, -q, q)), ("side_r", ray(q, side, r0)), ("waist", arc(r0, q, -q)), ("side_l", ray(-q, r0, side))], [[0.0, -L + 60], [0.0, -60]], [("side_r", 1 - nd), ("side_l", nd), ("side_r", 0.25), ("side_l", 0.75), ("waist", 0.5), ("hem", 0.5)], wrap={**wr, "bearing": float(np.pi)})
    gx = np.sin(q / 2) * (r0 + L / 2)
    bl = Piece("back left", [("hem", hemline(2 * q, 0, q)), ("side", ray(q, side, r0)), ("waist", arc(r0, q, 0)), ("back", ray(0.0, r0, back_r))], [[gx, -L + 60], [gx, -60]], [("side", 1 - nd), ("side", 0.25), ("back", nb)], wrap={**wr, "bearing": 0.0})
    br = mirrored(bl, "back right")
    h = m["band"]
    band = Piece("waistband", [("low", np.array([[0.0, 0.0], [W / 4, 0], [3 * W / 4, 0], [W, 0.0]])), ("end_b", np.array([[W, 0.0], [W, h]])), ("top", np.array([[W, h], [0.0, h]])), ("end_a", np.array([[0.0, h], [0.0, 0.0]]))],
                 [[W * 0.28, h / 2], [W * 0.40, h / 2]], [("low", 0.25), ("low", 0.5), ("low", 0.75), ("top", 0.5)], 2, wrap={"half": W / 2000, "a": a / 1000, "b": b / 1000, "clear": 0.012}, stiff=4.0, stay=["low", "top"])
    P = [front, bl, br, band]
    # th = pi * x / half on the band, pi * angle / span + bearing on the panels: +x and +angle turn the same way
    S = [seam(P, "waistband", "low", "back left", "waist", a0=0.0, a1=0.25), seam(P, "waistband", "low", "front", "waist", a0=0.25, a1=0.75), seam(P, "waistband", "low", "back right", "waist", a0=0.75, a1=1.0),
         seam(P, "front", "side_l", "back left", "side"), seam(P, "front", "side_r", "back right", "side"), seam(P, "back left", "back", "back right", "back", kind="zip"), seam(P, "waistband", "end_a", "waistband", "end_b", kind="zip")]
    return P, S, {"angle_deg": float(np.degrees(ang)), "r0": r0, "hem_girth": sum(length(p.line("hem")) for p in P[:3]), "hip_girth": W + ang * D, "waist_girth": W, "panel_length": L, "hip_drop": D}


def edge_length(pieces, s, side):
    i, k = (s["a"], s["la"]) if side == "a" else (s["b"], s["lb"])
    a0, a1 = (s["a0"], s["a1"]) if side == "a" else (s["b0"], s["b1"])
    return length(pieces[i].lines[k]) * abs(a1 - a0)
