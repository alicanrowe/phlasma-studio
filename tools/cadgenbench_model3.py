"""CADGenBench drawings tried again with the modelling operations of model_ext.py (shell, draft by side, fillet_rest, sweep, smooth loft, groups). Same format as cadgenbench_fresh.py, run by
bench_cadgenbench.py --sample model3. These drawings had been seen before, so nothing here is a blind score.

Written by an agent (Claude) that read the sheets. Sizes the sheet does not state were measured off it in pixels and are named in `unstated`. Nothing of the benchmark's is stored here."""
import math

from bench_cadgenbench import E, face, round_
from cadgenbench_fresh import DEG, polar, sketch


def rot(p, deg, c=(0.0, 0.0)):
    a, x, y = deg * DEG, p[0] - c[0], p[1] - c[1]
    return c[0] + x * math.cos(a) - y * math.sin(a), c[1] + x * math.sin(a) + y * math.cos(a)


# ------------------------------------------------------------------------------------------------ 147: impeller
def g147():
    """axis z, flat face at z = 0, blades up; x right and y up as in the plan view"""
    T2, T30 = math.tan(2 * DEG), math.tan(30 * DEG)
    C, N = (29.5517, 46.5517), 8.0          # centre of the blade arcs: R56.2 through (46.6, -7) and through the dia 200 circle at x = 85.5. N: the height at which R56.2 and R63.8 hold
    OUT = 112.0                             # the disc is made larger, rounded, and then turned down to dia 200, so that the blades' ends are cut off with it
    # profile: the R800 arc passes (100, 3) and (31, 10.2); the hub leans 2 degrees and is dia 60.3 where its top fillet begins
    hub = lambda z: 30.15 - (z - 30 + 4 * (1 - math.sin(2 * DEG))) * T2
    p, q = (100.0, 3.0), (31.0, 10.2)
    L = math.dist(p, q)
    k = math.sqrt(800 ** 2 - L * L / 4) / L
    c = ((p[0] + q[0]) / 2 + (q[1] - p[1]) * k, (p[1] + q[1]) / 2 - (q[0] - p[0]) * k)
    c = c if c[1] < 0 else (p[0] + q[0] - c[0], p[1] + q[1] - c[1])
    dome = lambda r: c[1] + math.sqrt(800 ** 2 - (r - c[0]) ** 2)
    foot = 10.0
    for _ in range(50):
        foot = dome(hub(foot))
    s, n = sketch("profile", {"p": [(0, 0), (OUT, 0), (OUT, dome(OUT), c, 1), (hub(foot), foot), (hub(30), 30), (0, 30)]}, "XZ")
    rims = [{"at": [OUT, 0, 0]}, {"at": [OUT, 0, dome(OUT)]}]
    F = [s, {"id": "disc", "type": "revolve", "sketch": "profile", "outer": n["p"], "axis": "p_5"},
         {"id": "hub", "type": "fillet_rest", "r": 4, "except": rims}]
    # blade outline at z = 1, every side moved out from where it is at height N by its own lean
    low = N - 1
    ri, ro = 56.2 - low * T2, 63.8 + low * T2
    a_in = math.degrees(math.atan2(-7 - C[1], 46.6 - C[0]))          # at the top of the foot fillet, 1.8 above N, the R2 of the upright corner begins at (46.6, -7), so the 30 degree wall is that much further round
    end = a_in - math.degrees((2 + 1.8 * T30) / 56.2)
    u, v = polar(1, end), polar(1, end + 90)          # along the end wall, and into the blade
    at = lambda r, back: next(((C[0] + w * u[0] + back * v[0], C[1] + w * u[1] + back * v[1]) for w in [math.sqrt(r * r - back * back)]))
    y_out = 46.0 + low * T2          # outer end wall: level, scaled off the plan
    on = lambda r: (C[0] + math.sqrt(r * r - (y_out - C[1]) ** 2), y_out)
    back = -low * T30
    F_, m = sketch("blade0", {"b": [(*at(ro, back), C, 1), on(ro), (*on(ri), C, -1), at(ri, back)]}, offset=1.0)
    F += [F_, {"id": "blade", "type": "extrude", "sketch": "blade0", "outer": m["b"], "depth": 30, "draft_deg": {"*": 2, "b_3": 30}},
          {"id": "blades", "type": "pattern_circular", "of": "blade", "axis": "z", "at": [0, 0, 0], "count": 6}]
    F += [{"id": "round", "type": "fillet_rest", "r": 2, "except": rims},
          {"id": "turn", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[100, -1], [OUT + 20, -1], [OUT + 20, 40], [100, 40]], "mode": "cut"},
          {"id": "tap", "type": "hole_at", "at": [0, 0, 0], "axis": "+z", "thread": "M12x1.25", "depth": 24},
          {"id": "point", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[0, 24], [10.75 / 2, 24], [0, 24 + 10.75 / 2 / math.tan(59 * DEG)]], "mode": "cut"}]
    # ---- the dimension list, from the sheet's numbers and plain trigonometry
    h2, c2, s2 = math.sqrt(.5), math.cos(2 * DEG), math.sin(2 * DEG)
    # the rim is probed at 55 and 295 degrees, not at 175: beside the seam of the turned face (180) the kernel's classifier says "outside" 1 mm deep in metal, where the mesh and the distance to the
    # skin both show the full 3 mm
    BLADES = [60 * k for k in range(6)]
    wall = lambda R, out, w, z, b: face((*rot((C[0] + (R + (-out) * (z - N) * T2) * math.cos(w * DEG), C[1] + (R - out * (z - N) * T2) * math.sin(w * DEG)), b), z),
                                        (*rot((out * c2 * math.cos(w * DEG), out * c2 * math.sin(w * DEG)), b), s2))
    sides = lambda R, out, zs, ws: [q for b in BLADES for w in ws for z in zs for q in wall(R, out, w, z, b)]
    free = lambda r, b: b + 30 + math.degrees(math.atan2(C[1], C[0]) - math.acos((r * r + C[0] ** 2 + C[1] ** 2 - 3600) / (2 * r * math.hypot(*C))))          # midway between two blades
    bowl = [q for r in (45, 60, 75, 90, 98) for b in (0, 120, 240) for q in face((*polar(r, free(r, b)), dome(r)), (*polar((r - c[0]) / 800, free(r, b)), (dome(r) - c[1]) / 800))]
    top = (30.15 - 4 * c2, 26.0)          # centre of the hub's top R4: 4 inside the leaning wall, 4 below 30
    lo, hi = 30.0, 45.0
    for _ in range(60):          # centre of its foot R4: 4 outside the wall and 804 from the dome's centre
        r = (lo + hi) / 2
        z = c[1] + math.sqrt(804 ** 2 - (r - c[0]) ** 2)
        lo, hi = (r, hi) if (r - hub(z)) * c2 < 4 else (lo, r)
    d = lambda a, u, w: face((*polar(a[0] + u, 10), a[1] + w), (*polar(u / 4, 10), w / 4))
    inv = lambda P: [(x, y, zz, not m) for x, y, zz, m in P]
    slope = lambda z: [q for b in BLADES for q in face((*rot((C[0] + 60 * math.cos(end * DEG) + (z - N) * T30 * v[0], C[1] + 60 * math.sin(end * DEG) + (z - N) * T30 * v[1]), b), z),
                                                       (*rot((-math.cos(30 * DEG) * v[0], -math.cos(30 * DEG) * v[1]), b), .5))]
    along = lambda w, z, r=56.2: rot((C[0] + (r + (z - N) * T2 + .3) * math.cos(w * DEG), C[1] + (r + (z - N) * T2 + .3) * math.sin(w * DEG)), 0)
    zf = dome(47.1) + 2 * .5 + .3
    probes = [("dia 200", round_(0, 0, 1.5, 100, True)), ("blades cut off at dia 200", [(*rot((C[0] + 60 * math.cos(w * DEG), C[1] + 60 * math.sin(w * DEG)), b), 20, s) for b in BLADES for w, s in ((-3.2, True), (-1.5, False))]),
              ("31 to the blade tops", [q for b in BLADES for q in face((*rot((C[0] + 60 * math.cos(-25 * DEG), C[1] + 60 * math.sin(-25 * DEG)), b), 31), (0, 0, 1))]), ("30 to the hub", face((15, 5, 30), (0, 0, 1)) + face((60, 0, 0), (0, 0, -1))),
              ("3 at the rim", [(*polar(99.9, free(99, b)), zz, m) for b in (0, 240) for zz, m in ((3 - E, True), (3.014 + E, False))]), ("R800", bowl), ("dia 60.3 below the top R4", round_(0, 0, 30 - 4 * (1 - s2), 30.15, True)),
              ("R4 at the hub's top", d(top, 4 * h2, 4 * h2) + d(top, 2, 2 * math.sqrt(3))), ("R4 at the hub's foot", inv(d((r, z), -4 * h2, -4 * h2)) + inv(d((r, z), -2, -2 * math.sqrt(3)))),
              ("R56.2, 2 deg, 6x", sides(56.2, -1, (12, 20, 28), (-45, -25, -8))), ("R63.8, 2 deg, 6x", sides(63.8, 1, (12, 20, 28), (-45, -35, -25))), ("30 deg end, 6x", slope(15) + slope(25)),
              ("46.6 and 7: the inner side starts there", [(*along(a_in + .8, zf), zf, True), (*along(end - 1.0, zf), zf, False)]),
              ("85.5: the inner side's arc meets dia 200 there", face((*rot((85.5 + 4 * T2, math.sqrt(56.2 ** 2 - (85.5 - C[0]) ** 2) * -1 + C[1]), 0), 12), (-math.cos(5.4 * DEG), math.sin(5.4 * DEG), 0))),
              ("2 mm at the blade tops", [q for b in BLADES for w in (-45, -25) for q in _rim(C, w, b, 56.2 + (31 - N) * T2, 2)]),
              ("2 mm at the blade feet", [q for b in BLADES for w in (-45, -25) for q in _foot(C, w, b, c, N, T2)]),
              ("M12 x 1.25 tap drill, 24 deep", round_(0, 0, 12, 10.75 / 2, False) + [(5.3, 0, 24 - E, False), (5.3, 0, 24.06, True)])]
    reqs = [{"id": "overall", "type": "bbox", "min_mm": [-100, -100, 0], "max_mm": [100, 100, 31]}, {"type": "bodies", "count": 1}, {"id": "dia 200", "type": "bosses", "d_mm": 200, "count": 1, "axis": "z"},
            {"id": "tap drill", "type": "holes", "d_mm": 10.75, "depth_mm": 24, "opens": "-z", "axis": "z", "at": [[0, 0, 0]]}, {"id": "R2", "type": "radius", "r_mm": 2, "kind": "convex"},
            {"id": "R4", "type": "radius", "r_mm": 4, "kind": "convex"}, {"id": "hub top", "type": "plane", "normal": "+z", "offset_mm": 30}, {"id": "blade tops", "type": "plane", "normal": "+z", "offset_mm": 31},
            {"id": "volume by adding up columns, blade fillets left out", "type": "volume", "value_mm3": _columns(C, N, end, v, y_out, hub, dome, top, (r, z)), "tol_pct": 0.5}]
    return {"verb": "feature_tree", "job": {"name": "g147", "features": F, "requirements": reqs}, "probes": probes,
            "unstated": "height at which R56.2 and R63.8 hold (8, from the spacing of the lines in the plan), where the blades end near the rim (level, y = 46), height of the dome at the hub (10.2 at radius 31), "
                        "the hub's 2 degrees are taken from the blades' note, and the upright corners' radius (R2, 'all around')",
            "uncertain": "46.6 / 7 and 85.5 are read as points on the R56.2 line in plan, the first where it starts behind the rounded corner; the thread's drawn length (12) is not stated"}


def _rim(C, w, b, R, r):
    """the rounded top edge of a blade's inner side: centre r inside the 2 degree wall and r below 31"""
    k = 1 / math.cos(2 * DEG)
    rc = R - r * math.tan(2 * DEG) + r * k
    p = lambda a: rot((C[0] + a * math.cos(w * DEG), C[1] + a * math.sin(w * DEG)), b)
    u = math.sqrt(.5)
    n = rot((-u * math.cos(w * DEG), -u * math.sin(w * DEG)), b)
    return face((*p(rc - r * u), 31 - r + r * u), (*n, u))


def _foot(C, w, b, c, N, T2, r=2.0):
    """the fillet between a blade's outer side and the dome: the ball's centre is r outside the wall and 800 + r from the dome's own centre circle. The dome's slope across the blade is under 8
    degrees, so the nearest point to the old corner lies on the line from the centre to that corner"""
    u = (math.cos(w * DEG), math.sin(w * DEG))
    lo, hi = 60.0, 75.0
    dm = lambda R, rr: c[1] + math.sqrt(rr ** 2 - (math.hypot(C[0] + R * u[0], C[1] + R * u[1]) - c[0]) ** 2)
    gap = lambda R, z: (R - (63.8 - (z - N) * T2)) * math.cos(2 * DEG)
    for _ in range(60):
        R = (lo + hi) / 2
        lo, hi = (R, hi) if gap(R, dm(R, 800 + r)) < r else (lo, R)
    zc = dm(R, 800 + r)
    e = zc - r
    k = (63.8 - (e - N) * T2, e)
    d = math.hypot(k[0] - R, k[1] - zc)
    n = ((k[0] - R) / d, (k[1] - zc) / d)
    P = (R + r * n[0], zc + r * n[1])
    xy = rot((C[0] + P[0] * u[0], C[1] + P[0] * u[1]), b)
    m = rot((-n[0] * u[0], -n[0] * u[1]), b)
    return face((*xy, P[1]), (*m, -n[1]))


def _columns(C, N, end, v, y_out, hub, dome, top, foot, h=.2):
    """volume by adding up square columns h wide, straight from the sheet's numbers; fillets of the blades left out (they give and take about 0.1 %)"""
    import numpy as np
    T2, T30 = math.tan(2 * DEG), math.tan(30 * DEG)
    R = np.arange(0, 100, .002) + .001
    z = np.array([dome(r) for r in R])
    z = np.where(R < foot[0], foot[1] - np.sqrt(np.maximum(0, 16 - (R - foot[0]) ** 2)), z)          # the R4 foot, then the hub's wall and its top R4
    wallz = 30 + (30.15 - 4 * (1 - math.sin(2 * DEG)) * 0 - R) / T2 - 4 * (1 - math.sin(2 * DEG))
    z = np.where(R < foot[0] - 4 * math.cos(2 * DEG), np.minimum(wallz, 30), z)
    z = np.where((R > top[0]) & (R < 30.15), 26 + np.sqrt(np.maximum(0, 16 - (R - top[0]) ** 2)), np.where(R <= top[0], 30, z))
    body = float((2 * math.pi * R * z).sum() * .002) - math.pi * (10.75 / 2) ** 2 * (24 + 10.75 / 6 / math.tan(59 * DEG))
    x, y = np.meshgrid(np.arange(-100, 100, h) + h / 2, np.arange(-100, 100, h) + h / 2)
    r, q = np.hypot(x, y), np.hypot(x - C[0], y - C[1])
    a = np.array([C[0] + 60 * math.cos(end * DEG), C[1] + 60 * math.sin(end * DEG)])
    inner = (x - a[0]) * v[0] + (y - a[1]) * v[1]          # distance into the blade from its 30 degree end at height N
    hi = np.minimum.reduce([np.full_like(x, 31.0), N + (q - 56.2) / T2, N + (63.8 - q) / T2, N + inner / T30, N + (y_out - (N - 1) * T2 - y) / T2])
    ok = (r < 100) & (x > 0) & (y < 60)
    lo = np.interp(r, np.linspace(0, 100, 4001), [dome(t) for t in np.linspace(0, 100, 4001)])
    return body + 6 * float(np.maximum(0, hi - lo)[ok].sum()) * h * h


# ------------------------------------------------------------------------------------------------ 142: hook lever
def g142():
    """x along the arm from the dia 6 hole, z up from the hook's centre, y from the face with the pin (y = 0) to the far face (74). Every edge carries a 0.5 round, and several of the sheet's sizes are
    taken at the inner line of that round: 131.1 + 0.5, 156.4 + 0.5 = 135.8 + 21.1, dia 19.7 + 1 (only so do 142, 99.8, 71 and 18.7 of the front view fit the side view)"""
    A, B, I, M = (18.7, 81.6), (18.1, 0.0), (17.9, 69.6), (135.8, 110.5)
    RB, top, low = 10.35, 131.6, -10.35
    f = math.acos((50 - RB) / math.dist(A, B))
    w = math.atan2(B[1] - A[1], B[0] - A[0]) - f
    n = (math.cos(w), math.sin(w))
    T = (B[0] + math.sqrt(RB ** 2 - (low + 18.7) ** 2), low + 18.7)          # the hook's tip: 18.7 above the lowest point
    L = 64.8 + 2 * .5 / math.tan(30 * DEG)          # 64.8 runs between the ends of the two R0.5 corner rounds
    N, U_, W = polar(1, 25), polar(1, 115), polar(1, 55)

    def notch(d):
        """line at 65 degrees, d from the hook's centre -> lower corner, upper corner, and the point 7.9 off the line"""
        h = (T[0] - B[0] - d * N[0], T[1] - B[1] - d * N[1])
        D = U_[0] * W[1] - U_[1] * W[0]
        t = (h[0] * W[1] - h[1] * W[0]) / D
        V = (B[0] + d * N[0] + t * U_[0], B[1] + d * N[1] + t * U_[1])
        U = (V[0] + L * U_[0], V[1] + L * U_[1])
        q = polar(7.9 / math.sin(60 * DEG), -5)
        return V, U, (U[0] + q[0], U[1] + q[1])
    lo, hi = 0.0, 4.0
    for _ in range(60):          # the upper corner's outer point lies on the R19.9 arc: that places the line (1.44 from the hook's centre)
        d = (lo + hi) / 2
        lo, hi = (lo, d) if math.dist(notch(d)[2], I) < 19.9 else (d, hi)
    V, U, P = notch(d)
    at = lambda c, r: (c[0] + r * n[0], c[1] + r * n[1])
    body, nb = sketch("side", {"s": [(135.8, 89.4, M, 1), (135.8, top), (18.7, top, A, 1), at(A, 50), (*at(B, RB), B, 1), T, V, U, (*P, I, -1), (17.9, 89.5)]}, "XZ", offset=-74)
    # the bulge: R50 above and R138 below its widest point at x = 156.9 - 195, both measured off the sheet; its inner side is buried in the body
    K, Q, far = (11.9, 81.6), (-38.1, 81.6), (98.739 - math.sqrt(138 ** 2 - 107.167 ** 2), -7.7)
    m, c = ((Q[0] + far[0]) / 2, (Q[1] + far[1]) / 2), math.dist(Q, far)
    k = math.sqrt(138 ** 2 - c * c / 4) / c
    G = (m[0] - (far[1] - Q[1]) * k, m[1] + (far[0] - Q[0]) * k)
    # the two arcs meet at 10 degrees, which the kernel cannot carry the crown's R5 across: an R8 takes the corner off, and the outline moves out by the 0.03 that costs
    D8, a8, b8 = math.dist(K, G), 50 - 8, 138 - 8
    u8 = (a8 * a8 - b8 * b8 + D8 * D8) / (2 * D8)
    h8 = math.sqrt(a8 * a8 - u8 * u8)
    e8 = ((G[0] - K[0]) / D8, (G[1] - K[1]) / D8)
    J = min(((K[0] + u8 * e8[0] + t * h8 * e8[1], K[1] + u8 * e8[1] - t * h8 * e8[0]) for t in (1, -1)), key=lambda p: p[0])
    out = lambda o, R: (o[0] + (J[0] - o[0]) * R / (R - 8), o[1] + (J[1] - o[1]) * R / (R - 8))
    dx = J[0] - 8 - Q[0]
    left = lambda p: (p[0] - dx, p[1])
    hump, nh = sketch("humps", {"h": [(*left((11.9, top)), left(K), 1), (*left(out(K, 50)), left(J), 1), (*left(out(G, 138)), left(G), 1), left(far), (17, -1.5), (-14, 60), (-20, 82), (18.7, 115), (18.7, top)]}, "XZ", offset=-54)
    R = (22.5 ** 2 + 42.15 ** 2) / 45          # slot end: a round wall through x = 41 at the underside and 63.5 at the top, measured off the plan and the pictorial view
    slot, ns = sketch("slots", {"s": [(170, 80), (170, 140), (63.5, 140), (63.5, top, (41 + R, 89.45), 1), (41, 89.45), (41, 80)]}, "XZ", offset=-59)
    F = [hump, {"id": "hump", "type": "extrude", "sketch": "humps", "outer": nh["h"], "depth": 34},
         {"id": "crown", "type": "fillet", "r": 5, "edges": [{"of": "hump", "cap": e, "arcs": ["h_0", "h_1", "h_2"]} for e in ("start", "end")]},
         body, {"id": "body", "type": "extrude", "sketch": "side", "outer": nb["s"], "depth": 74}]
    F += [slot, {"id": "slot", "type": "extrude", "sketch": "slots", "outer": ns["s"], "depth": 44, "mode": "cut"},
          {"id": "eye", "type": "cylinder", "base": [135.8, -1, 110.5], "axis": "+y", "d": 22, "length": 80, "mode": "cut"},
          {"id": "pinhole", "type": "cylinder", "base": [0, -1, 29.1], "axis": "+y", "d": 6, "length": 80, "mode": "cut"},
          {"id": "edges", "type": "fillet_rest", "r": .5},          # before the pin: its foot runs over the top edge of the face, and that edge could no longer be rounded
          {"id": "pin", "type": "cylinder", "base": [45.8, -10, 123.1], "axis": "+y", "d": 16, "length": 12, "allow_overlap": True},
          {"id": "pinfoot", "type": "fillet", "edges": [{"of": "body", "meets": "pin"}], "r": 1},
          {"id": "tip", "type": "fillet_rest", "r": .5, "only": "convex"}]
    # ---- the dimension list
    yax = lambda x, z, rr, y, solid: round_(x, y, z, rr, solid, "y")
    f2 = lambda q, a, y=7.0: face((q[0], y, q[1]), (math.cos(a * DEG), 0, math.sin(a * DEG)))          # a point of the side view and the direction out of the metal
    arc = lambda o, rr, A_, inner=False, y=7.0: [t for a in A_ for t in f2((o[0] + rr * math.cos(a * DEG), o[1] + rr * math.sin(a * DEG)), a + (180 if inner else 0), y)]
    go = lambda q, a, t: (q[0] + t * math.cos(a * DEG), q[1] + t * math.sin(a * DEG))
    h = math.sqrt(.5)
    rim = lambda c0, e1, e2, rr=.5, sign=1: face([c_ + sign * rr * h * (a + b) for c_, a, b in zip(c0, e1, e2)], [h * (a + b) for a, b in zip(e1, e2)])
    X, Y, Z = (1, 0, 0), (0, 1, 0), (0, 0, 1)
    neg = lambda v: tuple(-t for t in v)
    half = [t for y, e in ((.5, neg(Y)), (73.5, Y)) for x in (70, 110) for t in rim((x, y, top - .5), Z, e)] + [t for y, e in ((.5, neg(Y)), (73.5, Y)) for t in rim((156.4, y, 110.5), X, e)]
    half += [t for y, e in ((14.5, Y), (59.5, neg(Y))) for t in rim((100, y, top - .5), Z, e)] + [t for z in (29.1 - 3.5,) for t in rim((0, .5, z), Z, neg(Y))] + rim((0, 73.5, 29.1 - 3.5), Z, Y)
    half += [t for y, e in ((.5, neg(Y)), (14.5, Y), (59.5, neg(Y)), (73.5, Y)) for t in rim((135.8, y, 110.5 - 11.5), Z, e)] + rim((-30.8, .5, 81.6), neg(X), neg(Y))
    half += [(a, b, c_, not m) for y, e in ((54.5, Y), (19.5, neg(Y))) for a, b, c_, m in rim((-31.8, y, 81.6), X, neg(e))] + rim((45.8, -9.5, 123.1 - 7.5), neg(Z), neg(Y))
    on = [t for k_ in (10, 30, 55) for t in f2(go(V, 115, k_), 25)]
    probes = [("195 over all", face((-38.1, 37, J[1]), neg(X)) + f2((156.9, 110.5), 0)), ("6.9 bulge (the sheet's rounded numbers give 6.8 to 6.9)", [(-31.2 + .14, 5, 81.6, True), (-31.2 - .14, 5, 81.6, False)]),
              ("75.9 to the pin", face((37.8, -5, 123.1), neg(X))), ("131.1, to the inner line of the R0.5", face((90, 7, 131.6), Z)), ("81.6, 17.9 + 0.8: outer arc", arc(A, 50, (100, 130, 160, 185))),
              ("69.6, 17.9, (R1)9.9: inner arc", arc(I, 19.9, (110, 140, 170, 190), True)), ("29.1, dia 6 thru", yax(0, 29.1, 3, 5, False) + yax(0, 29.1, 3, 37, False) + yax(0, 29.1, 3, 70, False)), ("dia 7 rim", rim((0, .5, 29.1 + 3.5), neg(Z), neg(Y))),
              ("18.1, dia 19.7 inside the R0.5", arc(B, RB, (-100, -45, 0, 35))), ("45.8, dia 16 pin", yax(45.8, 123.1, 8, -5, True)), ("dia 18 pin foot", [(a, b, c_, not m) for a, b, c_, m in face((45.8, -1 + h, 123.1 - 9 + h), (0, h, h))]),
              ("135.8, 2 x dia 22", yax(135.8, 110.5, 11, 7, False) + yax(135.8, 110.5, 11, 66, False)), ("156.4, dia 42.2", arc(M, 21.1, (-60, -20, 30, 70))), ("65 deg", on),
              ("60 deg, lower, and 18.7", f2(go(V, 55, 4), 145) + f2(go(T, 235, 1.5), 145) + arc(B, RB, (math.degrees(math.asin(8.35 / RB)) - 8,))), ("60 deg, upper, and 64.8", f2(go(U, -5, 4), -95)),
              ("7.9 and 71", f2(go(P, 175, 1.5), -95) + arc(I, 19.9, (math.degrees(math.atan2(P[1] - I[1], P[0] - I[0])) - 5,), True)), ("84", face((45.8, -10, 123.1), neg(Y)) + face((100, 74, 120), Y)),
              ("69 and 25: slot", face((100, 15, 120), Y) + face((100, 59, 120), neg(Y))), ("10", face((100, 0, 120), neg(Y))), ("142", arc(B, RB, (-90,))), ("99.8", face((76.85, 7, 89.45), neg(Z))),
              ("0.5 on all edges", half), ("the leader on the bulge in detail A: its text is cut off the sheet", [])]
    from shapely.geometry import Polygon
    ring = lambda *parts: Polygon([q for part_ in parts for q in part_])
    sweep = lambda o, rr, a, b: [(o[0] + rr * math.cos(a + (b - a) * k_ / 200), o[1] + rr * math.sin(a + (b - a) * k_ / 200)) for k_ in range(201)]
    w0 = math.atan2(n[1], n[0]) + 2 * math.pi
    side = ring(sweep(M, 21.1, -math.pi / 2, math.pi / 2), sweep(A, 50, math.pi / 2, w0), sweep(B, RB, w0, 2 * math.pi + math.asin(8.35 / RB)), [V, U], sweep(I, 19.9, math.atan2(P[1] - I[1], P[0] - I[0]) % (2 * math.pi), math.pi / 2))
    gap = ring(sweep((41 + R, 89.45), R, math.pi, math.pi - math.asin(42.15 / R)), [(200, 131.6), (200, 89.45)])
    bump = ring(sweep(K, 50, math.pi / 2, math.pi), sweep(G, 138, math.pi + math.atan2(G[1] - Q[1], G[0] - Q[0]), math.pi + math.atan2(G[1] - far[1], G[0] - far[0])), [(17, -1.5), (-14, 60), (-20, 82), (18.7, 115), (18.7, top)]).difference(side)
    hole = math.pi * 121 * 30 + math.pi * 9 * 74
    vol = side.area * 74 - side.intersection(gap).area * 44 - hole + math.pi * 64 * 10 + bump.area * (34 - 2 * (1 - math.pi / 4) * 25 / 5)          # the crown's R5 takes about this much off the bulge's width
    reqs = [{"id": "overall", "type": "bbox", "min_mm": [-38.1, -10, low], "max_mm": [156.9, 74, top]}, {"type": "bodies", "count": 1}, {"id": "2 x dia 22", "type": "holes", "d_mm": 22, "axis": "y", "count": 2},
            {"id": "dia 6", "type": "holes", "d_mm": 6, "axis": "y", "through": True, "count": 1}, {"id": "pin", "type": "bosses", "d_mm": 16, "axis": "y", "count": 1},
            {"id": "volume by plane areas", "type": "volume", "value_mm3": vol, "tol_pct": 0.5}]
    return {"verb": "feature_tree", "job": {"name": "g142", "features": F, "requirements": reqs}, "probes": probes,
            "unstated": "height of the pin (123.1), width, crown R5 and outline of the bulge (34, R50, R138), the round end of the slot; all measured off the sheet. The bulge's feet are drawn with about R5, without a "
                        "number; the kernel cannot run an R5 out to nothing where the bulge melts into the body, so they have the general 0.5",
            "uncertain": "one leader of detail A has lost its text at the edge of the view (it points at the bulge), and another shows only '9.9', read as R19.9 because 99.8, 142 and 69.6 give 19.85"}


# ------------------------------------------------------------------------------------------------ 116: cast bracket with a cylinder tower
def g116():
    """x and y as in the front view, z towards the viewer: 0 at the lug's back, 65 the arm's front, 75 the rim's front. The tower's axis is parallel to y through (7.5, 35). The sheet marks a section A-A
    through the tower and the two pockets and does not show it, so every depth along that section is a guess and is named below"""
    s5, c5 = math.sin(5 * DEG), math.cos(5 * DEG)
    L0, RL = (-102.05, 10.34), 117.5 - 102.05
    yc = (-s5 * L0[0] + c5 * L0[1] + RL + 35 + s5 * -77.5) / c5          # centre of the R35, which touches x = -42.5 and the 5 degree line
    t35, tl = (-77.5 + 35 * s5, yc - 35 * c5), (L0[0] - RL * s5, L0[1] + RL * c5)
    low = (-112.6, L0[1] - math.sqrt(RL ** 2 - (112.6 + L0[0]) ** 2))
    H, B, TW = (-30.5, 62.5), (45.5, 6.5), (7.5, 35.0)
    F, n = [], {}

    def ex(i, loop, depth, **k):
        m = {q: k.pop(q) for q in ("mode", "allow_overlap") if q in k}
        f, nn = sketch(i + "_s", {"p": loop}, **k)
        F.extend([f, {"id": i, "type": "extrude", "sketch": i + "_s", "outer": nn["p"], "depth": depth, **m}])
    cut = lambda i, lo, hi: F.append({"id": i, "type": "box", "min": list(lo), "size": [b - a for a, b in zip(lo, hi)], "mode": "cut"})
    bore = lambda i, p, a, d, l: F.append({"id": i, "type": "cylinder", "base": list(p), "axis": a, "d": d, "length": l, "mode": "cut"})
    tap = lambda i, p, a, th, dp: F.append({"id": i, "type": "hole_at", "at": list(p), "axis": a, "thread": th, **({"depth": dp} if dp else {"through": True})})
    ex("body", [(-112.6, -5.5), (*B[:1], -5.5, B, 1), (57.5, 6.5), (57.5, 67, (50, 67), 1), (50, 74.5), (-34.5, 74.5, (-34.5, 66.5), 1), (-42.5, 66.5), (-42.5, yc, (-77.5, yc), -1), t35, (*tl, L0, 1), low], 60, offset=5)
    cut("step", (-120, -10, 4), (-99.5, 30, 10))
    a0 = 20 * DEG
    ex("rim", [(45.5, -5.5, B, 1), (57.5, 6.5), (57.5, 69, (50, 69), 1), (50 - math.sqrt(26), 74.5), (-34.5, 74.5, (-34.5, 66.5), 1), (-42.5, 66.5), (-42.5, yc, H, 1),
               (-18.5, H[1] - math.sqrt(144 + (yc - 62.5) ** 2 - 144)), (-18.5, 66.5), (41.1, 66.5), (49.5, 59.2), (49.5, 18.5), (37.5, 18.5, (37.5, 14.5), 1), (33.5, 14.5), (33.5, 6.5, B, 1)], 10, offset=65)
    ex("bump", [(57.5, 67), (57.5, 69, (50, 69), 1), (50 - math.sqrt(26), 74.5), (50, 74.5, (50, 67), -1)], 15, offset=50)
    ex("lug", [(40, -5.5), (102.5, -5.5, (102.5, 9.5), 1), (102.5, 24.5), (72.5, 24.5, (72.5, 39.5), -1), (57.5, 39.5), (40, 39.5)], 43)
    ex("sweepdown", [(62.5, 43, (87.5, 43), 1), (87.5, 18), (130, 18), (130, 60), (62.5, 60)], 60, plane="XZ", offset=-50, mode="cut")
    ex("pad", [(33.5, -5.5), (45, -5.5), (45, 34.5), (33.5, 34.5)], 5)
    cut("padtop", (30, 34.5, -1), (90, 60, 5))
    # tower: a D, 60 wide, round at the back; flared R8 into the body
    X = lambda u: TW[0] + u
    ex("tower", [(X(-30), 65), (X(-30), 35, TW, 1), (X(30), 35), (X(30), 65)], 70, plane="XZ", offset=5.5)
    F.append({"id": "flare", "type": "revolve", "axis": "y", "at": [7.5, 0, 35], "profile": [[25, -13.5], [30, -13.5], {"via": [38 - 8 * math.sqrt(.5), -13.5 + 8 * math.sqrt(.5)], "to": [38, -5.5]}, [25, -5.5]]})
    cut("flare_back", (-40, -14, -10), (60, -5.5, 0))
    cut("flare_back2", (-40, -14, 0), (60, -5.5, 5))
    cut("flare_front", (-40, -14, 65), (60, -5.5, 80))
    for i, k in (("flare_l", -1), ("flare_r", 1)):
        loop = [(X(30 * k), -5.5), (X(30 * k), -13.5, (X(38 * k), -13.5), -k), (X(38 * k), -5.5)]
        ex(i, loop, 30, offset=35)
    q = math.sqrt(35 ** 2 - 29 ** 2)
    half = [(14, 0, (14, 10), 1), (24, 10), (24, 35 - q, (29, 35 - q), -1), (30 * 29 / 35, 35 - 30 * q / 35, (0, 35), 1), (30, 35), (30, 49, (35, 49), -1), (31, 52, (23, 58), 1), (29, 66), (17, 66), (14, 65)]
    other = []
    for j in range(len(half) - 1, -1, -1):          # the mirrored half, run backwards: an arc belongs to the corner it leaves, which is now its other end
        p = half[j]
        arc = half[j - 1][2:] if j else ()
        other.append((X(-p[0]), p[1], *(((X(-arc[0][0]), arc[0][1]), arc[1]) if arc else ())))
    ex("flange", [(X(p[0]), p[1], *(((X(p[2][0]), p[2][1]), p[3]) if len(p) > 2 else ())) for p in half] + other, 10, plane="XZ", offset=65.5)
    F.append({"id": "lip", "type": "cylinder", "base": [7.5, -75.5, 35], "axis": "-y", "d": 44, "length": 1})
    bore("bore", (7.5, -80, 35), "+y", 40, 94.5)
    # pockets
    rr = lambda x0, y0, x1, y1, r: [(x0 + r, y0), (x1 - r, y0, (x1 - r, y0 + r), 1), (x1, y0 + r), (x1, y1 - r, (x1 - r, y1 - r), 1), (x1 - r, y1), (x0 + r, y1, (x0 + r, y1 - r), 1), (x0, y1 - r), (x0, y0 + r, (x0 + r, y0 + r), 1)]
    up = lambda i, loop, z0, z1: ex(i, loop, z1 - z0, offset=z0, mode="cut")
    up("pocket26", rr(-18.5, 38.5, 7.5, 66.5, 3), 25, 65)
    up("pocket34", [(18.5, 38.5), (46.5, 38.5, (46.5, 41.5), 1), (49.5, 41.5), (49.5, 59.2), (41.1, 66.5), (18.5, 66.5, (18.5, 63.5), 1), (15.5, 63.5), (15.5, 41.5, (18.5, 41.5), 1)], 25, 65)
    a, b, d = (-81.64, 14.59), (-39.5, 18.27), (-39.5, 14.59 - 3.68)
    w = math.atan2(b[1] - a[1], b[0] - a[0])
    o = lambda p, q: (p[0] + 5 * math.cos(q), p[1] + 5 * math.sin(q))
    up("wedge", [(*o(a, w + math.pi / 2), a, 1), o(a, -w - math.pi / 2), (*o(d, -w - math.pi / 2), d, 1), o(d, 0), (*o(b, 0), b, 1), o(b, w + math.pi / 2)], 61, 65)
    cut("band", (-87.5, -8, 5), (-32.5, -2.5, 65))
    ex("under", [(x, z, *c) for x, z, *c in rr(-87.5, 13, -32.5, 45, 5)], 5.5, plane="XZ", offset=-3, mode="cut")
    up("window44", rr(-14.5, -57.5, 29.5, -13.5, 5), 64.5, 65)
    up("window", rr(-2.5, -48.4, 17.5, -28.4, 5), 50, 64.5)
    up("square", rr(-2.5, -5.5, 17.5, 14.5, 4), 64.5, 65)
    # holes
    bore("h14", (*L0, 70), "-z", 14, 50)
    F.append({"id": "h14tip", "type": "revolve", "axis": "z", "at": [*L0, 0], "profile": [[0, 20], [7, 20], [0, 20 - 7 / math.tan(59 * DEG)]], "mode": "cut"})
    bore("h14r", (102.5, 9.5, -1), "+z", 14, 30)
    bore("h155", (*B, -1), "+z", 15.5, 80)
    bore("h155b", (*H, 0), "+z", 15.5, 80)
    bore("h13", (-30.5, 43.5, 70), "-z", 13, 35)
    tap("m6a", (11.5, 69.5, 75), "-z", "M6", 15)
    tap("m8", (50, 69.5, 75), "-z", "M8", None)
    tap("m3", (37.5, 14.5, 75), "-z", "M3", 7)
    tap("m6b", (-12.5, 8.5, 65), "-z", "M6", 15)
    tap("m6c", (-25.5, 1.5, 65), "-z", "M6", 15)
    for k in (-1, 1):
        bore(f"m8f{k + 1}", (X(14 * k), -75.5, 10), "+y", 6.8, 20)
        bore(f"m10f{k + 1}", (X(23 * k), -75.5, 58), "+y", 8.5, 20)
    bore("side", (-15.5, -71, 66), "-z", 4.2, 8)
    tap("m4a", (-93.4, -5.5, 10.1), "+y", "M4", 8)
    tap("m4b", (-107.3, -5.5, 17.2), "+y", "M4", 8)
    # ---- the dimension list
    X1, Y1, Z1 = (1, 0, 0), (0, 1, 0), (0, 0, 1)
    neg = lambda v: tuple(-t for t in v)
    hz = lambda c, z, r, **k: round_(c[0], c[1], z, r, False, **k)
    hy = lambda x, z, y, r, **k: round_(x, y, z, r, False, "y", **k)
    end = lambda p, v: [(*[q + E * t for q, t in zip(p, v)], True), (*[q - E * t for q, t in zip(p, v)], False)]          # a blind hole's end, v = the direction it was drilled in
    cyl = lambda c, z, r, A, solid=True: [q for a_ in A for q in round_(c[0], c[1], z, r, solid, n=1, a0=a_)]
    cy = lambda u, zc, y, r, A, solid=True: [q for a_ in A for q in round_(X(u), y, zc, r, solid, "y", n=1, a0=a_)]
    line = lambda p, a_, t, z: face((p[0] + t * math.cos(a_), p[1] + t * math.sin(a_), z), (-math.sin(a_), math.cos(a_), 0))
    wedge_lo = [(x, y, z, not m) for t in (10, 30) for x, y, z, m in face((*[p + t * q for p, q in zip(o(a, -w - math.pi / 2), (math.cos(w), -math.sin(w)))], 63), (-s5, -c5, 0))]
    wedge_hi = [(x, y, z, not m) for t in (10, 30) for x, y, z, m in face((*[p + t * q for p, q in zip(o(a, w + math.pi / 2), (math.cos(w), math.sin(w)))], 63), (-s5, c5, 0))]
    flip = lambda P: [(x, y, z, not m) for x, y, z, m in P]
    probes = [("117.5 left", face((-117.5, 10.34, 40), neg(X1))), ("117.5 right", face((117.5, 9.5, 9), X1)), ("235", face((-117.5, 10.34, 40), neg(X1)) + face((117.5, 9.5, 9), X1)),
              ("102.05, 10.34, dia 14, 45 deep", hz(L0, 40, 7) + [(L0[0] + 6.96, L0[1], 20 + E, False), (L0[0] + 6.96, L0[1], 20 - E, True)]), ("102.5, 9.5, dia 14", hz((102.5, 9.5), 9, 7)),
              ("81.64, 14.59, R5", cyl(a, 63, 5, (110, 180, 250), False)), ("39.5, 18.27", cyl(b, 63, 5, (10, 45, 80), False)), ("5 deg, wedge", wedge_hi + wedge_lo), ("5 deg, arm", line(tl, 5 * DEG, 8, 40) + line(tl, 5 * DEG, 24, 40)),
              ("42.5", face((-42.5, 64.8, 40), neg(X1))), ("49.5", flip(face((49.5, 30, 70), X1))), ("50, 69.5, M8 through", hz((50, 69.5), 74, 3.4) + hz((50, 69.5), 40, 3.4) + hz((50, 69.5), 6, 3.4)),
              ("11.5, 69.5, M6 15 deep", hz((11.5, 69.5), 65, 2.5) + end((11.5 + 2, 69.5, 60), neg(Z1))), ("30.5 and 62.5", hz(H, 70, 7.75) + hz(H, 8, 7.75)), ("30.5 and 43.5", hz((-30.5, 43.5), 50, 6.5)),
              ("28", flip(face((0, 38.5, 60), neg(Y1)) + face((0, 66.5, 60), Y1))), ("26", flip(face((-18.5, 50, 60), neg(X1)) + face((7.5, 50, 60), X1))), ("34", flip(face((15.5, 50, 60), neg(X1)) + face((49.5, 50, 60), X1))),
              ("37.5, 14.5, M3 7 deep", hz((37.5, 14.5), 71, 1.25) + end((37.5 + .9, 14.5, 68), neg(Z1))), ("R15", cyl((72.5, 39.5), 30, 15, (200, 215), False) + cyl((72.5, 39.5), 12, 15, (200, 235, 260), False)),
              ("R35", cyl((-77.5, yc), 40, 35, (-80, -50, -20, -5), False)), ("74.5", face((0, 74.5, 40), Y1)), ("153", face((50, 76.5, 70), Y1) + face((7.5 + 21, -76.5, 35), neg(Y1))), ("76.5", face((7.5 + 21, -76.5, 35), neg(Y1))),
              ("8.5, 12.5, M6", hz((-12.5, 8.5), 58, 2.5)), ("1.5, 25.5 (M6)", hz((-25.5, 1.5), 58, 2.5)), ("dia 5, 15 deep, 2x", end((-12.5 + 2, 8.5, 50), neg(Z1)) + end((-25.5 + 2, 1.5, 50), neg(Z1))), ("6.5, dia 15.5", hz(B, 5, 7.75) + hz(B, 40, 7.75) + hz(B, 72, 7.75)),
              ("71, 15.5", round_(-15.5, -71, 64, 2.1, False)), ("R8", flip([q for k in (-1, 1) for t in (20, 45, 70) for q in face((X(k * (38 - 8 * math.cos(t * DEG))), -13.5 + 8 * math.sin(t * DEG), 50), (-k * math.cos(t * DEG), math.sin(t * DEG), 0))])),
              ("11 flange", face((X(31.5), -65.5, 58), Y1)), ("22.5", face((-22.5, -40, 50), neg(X1))), ("37.5", face((37.5, -40, 50), X1)), ("25.5", face((-25.5, -70, 58), neg(X1))), ("40.5", face((40.5, -70, 58), X1)),
              ("75", face((45.5 + 9.5, 6.5, 75), Z1) + face((55, 6.5, 0), neg(Z1))), ("65", face((-60, 25, 65), Z1)), ("5 pad", face((20, 30, 5), neg(Z1)) + face((40, 20, 0), neg(Z1))), ("5 step", face((-105, 0, 10), neg(Z1)) + face((-95, 0, 5), neg(Z1))),
              ("18", face((95, 20, 18), Z1)), ("R25", flip([(x, y, z, m) for t in (200, 225, 250) for x, y, z, m in face((87.5 + 25 * math.cos(t * DEG), 10, 43 + 25 * math.sin(t * DEG)), (math.cos(t * DEG), 0, math.sin(t * DEG)))])),
              ("23, 23, M10 20 deep", hy(X(-23), 58, -62, 4.25) + hy(X(23), 58, -62, 4.25) + end((X(-23) + 3, -55.5, 58), Y1) + end((X(23) + 3, -55.5, 58), Y1)), ("21.5, 14, M8 20 deep", hy(X(14), 10, -70, 3.4) + hy(X(-14), 10, -70, 3.4) + [(X(14 * k), y, 10 + 2.5, m) for k in (-1, 1) for y, m in ((-55.5 - E, False), (-55.5 + E, True))]),
              ("7.5, dia 40", hy(7.5, 35, -72, 20) + hy(7.5, 35, -25, 20, n=3, a0=170)), ("dia 44", round_(7.5, -76, 35, 22, True, "y")), ("60 and 8.5: recess in the underside", flip(face((-60, 0, 13), neg(Z1)) + face((-60, 0, 45), Z1))), ("55 wide", flip(face((-87.5, 0, 29), neg(X1)) + face((-32.5, 0, 29), X1))),
              ("32", flip(face((-50, 0, 13), neg(Z1)) + face((-50, 0, 45), Z1))), ("R5 recess", flip([q for x, z, s_, t_ in ((-82.5, 18, -1, -1), (-37.5, 40, 1, 1)) for q in face((x + s_ * 5 * math.sqrt(.5), 0, z + t_ * 5 * math.sqrt(.5)), (s_ * math.sqrt(.5), 0, t_ * math.sqrt(.5)))])),
              ("R10 flange top", cy(14, 10, -70, 10, (-80, -45, -10)) + cy(-14, 10, -70, 10, (190, 225, 260))), ("R10 flange ears", cy(23, 58, -70, 10, (-25, 10, 40)) + cy(-23, 58, -70, 10, (140, 170, 205))),
              ("R5, upper", cy(29, 35 - q, -70, 5, (165, 155), False) + cy(-29, 35 - q, -70, 5, (15, 25), False)), ("R5, lower", cy(35, 49, -70, 5, (170, 155), False) + cy(-35, 49, -70, 5, (10, 25), False)),
              ("55 high", face((-105, 0, 10), neg(Z1)) + face((-105, 0, 65), Z1)), ("60 high", face((-95, 0, 5), neg(Z1)) + face((-95, 0, 65), Z1)), ("70", face((20, 30, 5), neg(Z1)) + face((20, 70, 75), Z1)),
              ("M4, 8 deep, 2x", hy(-93.4, 10.1, -2, 1.65) + hy(-107.3, 17.2, -2, 1.65) + end((-93.4 + 1, 2.5, 10.1), Y1) + end((-107.3 + 1, 2.5, 17.2), Y1))]
    reqs = [{"id": "overall", "type": "bbox", "min_mm": [-117.5, -76.5, 0], "max_mm": [117.5, 76.5, 75]}, {"type": "bodies", "count": 1}, {"id": "2 x dia 15.5", "type": "holes", "d_mm": 15.5, "axis": "z", "count": 2, "through": True},
            {"id": "2 x dia 14", "type": "holes", "d_mm": 14, "axis": "z", "count": 2}, {"id": "bore", "type": "holes", "d_mm": 40, "axis": "y", "count": 1}, {"id": "lip", "type": "bosses", "d_mm": 44, "axis": "y", "count": 1}]
    reqs += [{"id": i, "type": "holes", "d_mm": d_, "axis": ax, "count": k, **({"depth_mm": dp} if dp else {"through": True})} for i, d_, ax, k, dp in
             (("M8 front", 6.8, "y", 2, 20), ("M10", 8.5, "y", 2, 20), ("M4", 3.3, "y", 2, 8), ("M8 through", 6.75, "z", 1, None), ("dia 13", 13, "z", 1, 30), ("M6", 5, "z", 3, 15), ("dia 4.2 into an M10", 4.2, "z", 1, None), ("M3", 2.5, "z", 1, 7))]
    reqs.append({"id": "volume by adding up level slices", "type": "volume", "value_mm3": _slices116(yc, a, b, d), "tol_pct": 0.5})
    return {"verb": "feature_tree", "job": {"name": "g116", "features": F, "requirements": reqs}, "probes": probes,
            "unstated": "everything only section A-A would show: depth of the bore (to y = 14.5), of the two pockets (40), of the underside recess (5) and of the three shallow windows; dia 13 and its depth, dia 15.5 of the upper "
                        "hole, the small hole at 15.5 / 71 (4.2), places of the M4 and M10 / M8 holes along z, step x = 62.5 and height 43, rim and corner radii (measured off the sheet). Left out: the small chamfers at the holes and "
                        "front edges, the recess with a round mark on the tower's side, the round mark under the left boss",
            "uncertain": "section A-A is marked on the sheet but not drawn, so the inside is a guess; 69.50-2X is read as the M6 and the M8, though the M8's centre mark looks 0.4 lower"}


def _slices116(yc, a, b, d, h=.25):
    """volume of 116 from areas of level slices, drawn with shapely from the sheet's numbers and not from the features; taps and the taps' points are in it as plain cylinders"""
    from shapely.geometry import Point, Polygon, box
    from shapely.ops import unary_union
    disc = lambda c, r: Point(*c).buffer(r, 64)
    arm = unary_union([disc((-102.05, 10.34), 15.45), box(-112.6, -5.5, -32.5, 10.34)]).union(Polygon([(-102.05, -5.5), (-40, -5.5), (-40, 25.79 + (62.05 + 1.35) * math.tan(5 * DEG) + .06), (-103.4, 25.73)]))
    arm = arm.difference(box(-120, -10, -112.6, 5)).union(box(-42.5, -5.5, 57.5, 74.5))
    web = box(-77.5, 20, -42.5, yc).difference(disc((-77.5, yc), 35))          # under the R35
    arm = arm.union(web)
    corner = lambda x, y, sx, sy, r: box(min(x, x + sx * r), min(y, y + sy * r), max(x, x + sx * r), max(y, y + sy * r)).difference(disc((x + sx * r, y + sy * r), r))
    arm = arm.difference(corner(-42.5, 74.5, 1, -1, 8)).difference(corner(57.5, -5.5, -1, 1, 12))
    plain = arm.difference(corner(57.5, 74.5, -1, -1, 7.5))
    bumped = plain.union(disc((50, 69), 7.5)).union(box(50, 60, 57.5, 69))
    inner = Polygon([(-18.5, 66.5), (41.1, 66.5), (49.5, 59.2), (49.5, 18.5), (37.5, 18.5), (33.5, 18.5), (33.5, -5.5), (-18.5, -5.5)])
    rim = bumped.difference(box(-130, -10, -42.5, 80)).difference(inner).difference(box(-42.5, -10, -18.5, 62.5)).union(disc((-30.5, 62.5), 12)).union(disc((37.5, 14.5), 4)).union(box(33.5, 6.5, 45.5, 14.5))
    rim = rim.union(disc((45.5, 6.5), 12)).difference(box(-18.5, -10, 33.5, 30)).difference(disc((-130, 0), 1))
    lug = unary_union([box(40, -5.5, 102.5, 24.5), disc((102.5, 9.5), 15), box(40, 24.5, 57.5, 39.5), corner(57.5, 24.5, 1, 1, 15)])
    rnd = lambda x0, y0, x1, y1, r: box(x0 + r, y0 + r, x1 - r, y1 - r).buffer(r, 64)
    wedge = unary_union([disc(p, 5) for p in (a, b, d)]).convex_hull
    p34 = rnd(15.5, 38.5, 49.5, 66.5, 3).difference(Polygon([(41.1, 66.5), (49.5, 59.2), (60, 59.2), (60, 80), (41.1, 80)]))
    half = lambda r, z: math.sqrt(max(0, r * r - (z - 35) ** 2))
    total, z = 0.0, h / 2
    while z < 75:
        S = Polygon()
        if 5 < z < 65:
            S = (bumped if z > 50 else plain).difference(box(-130, -10, -99.5, 40) if z < 10 else Polygon())
            S = S.difference(box(-87.5, -8, -32.5, -2.5))
            w = 30 if z > 35 else half(30, z)
            S = S.union(box(7.5 - w, -75.5, 7.5 + w, -5.5))
            if z > 35:
                S = unary_union([S, corner(37.5, -5.5, 1, -1, 8), corner(-22.5, -5.5, -1, -1, 8)])
            else:          # the flare turned about the tower's axis
                n = 40
                S = S.union(unary_union([box(7.5 - q, -13.5 + 8 * k / n, 7.5 + q, -5.5) for k in range(n) for q in [half(38 - math.sqrt(64 - (8 * (k + .5) / n) ** 2), z)] if q > 0]))
            x = -87.5, -32.5
            if 13 < z < 45:
                t = min(5, z - 13, 45 - z)
                e = 5 - math.sqrt(25 - (5 - t) ** 2)
                S = S.difference(box(x[0] + e, -3, x[1] - e, 2.5))
            if z > 25:
                S = S.difference(rnd(-18.5, 38.5, 7.5, 66.5, 3)).difference(p34)
            if z > 61:
                S = S.difference(wedge)
            if z > 64.5:
                S = S.difference(rnd(-14.5, -57.5, 29.5, -13.5, 5)).difference(rnd(-2.5, -5.5, 17.5, 14.5, 4))
            if z > 50:
                S = S.difference(rnd(-2.5, -48.4, 17.5, -28.4, 5))
                S = S.difference(disc((-12.5, 8.5), 2.5)).difference(disc((-25.5, 1.5), 2.5))
            if z > 35:
                S = S.difference(disc((-30.5, 43.5), 6.5))
            if z > 20:
                S = S.difference(disc((-102.05, 10.34), 7))
        if z > 65:
            S = rim
        if z < 43:
            L = lug.intersection(box(0, -10, 62.5 if z > 43 else 87.5 - math.sqrt(625 - (43 - z) ** 2) if z > 18 else 130, 34.5 if z < 5 else 60))
            S = S.union(L).union(box(33.5, -5.5, 45, 34.5) if z < 5 else Polygon())
        if z < 66:          # flange: widest half width at this height
            w = 14 + half_(10, z - 10) if z < 10 else 24 if z < 15.4 else max(29 - half_(5, z - 15.404) if z < 18.3 else 0, half(30, z) if z < 35 else 30, 35 - half_(5, z - 49) if 49 < z < 52 else 0, 23 + half_(10, z - 58) if z > 52 else 0)
            F_ = box(7.5 - w, -75.5, 7.5 + w, -65.5)
            S = S.union(F_.difference(box(7.5 - 14 - 3 * (z - 65), -80, 7.5 + 14 + 3 * (z - 65), -60)) if z > 65 else F_)
            S = S.union(box(7.5 - half(22, z), -76.5, 7.5 + half(22, z), -75.5)) if abs(z - 35) < 22 else S
            if abs(z - 35) < 20:
                S = S.difference(box(7.5 - half(20, z), -80, 7.5 + half(20, z), 14.5))
            for u, zc, r, y0, y1 in ((-14, 10, 3.4, -75.5, -55.5), (14, 10, 3.4, -75.5, -55.5), (-23, 58, 4.25, -75.5, -55.5), (23, 58, 4.25, -75.5, -55.5), (-100.9, 10.1, 1.65, -5.5, 2.5), (-114.8, 17.2, 1.65, -5.5, 2.5)):
                if abs(z - zc) < r:
                    S = S.difference(box(7.5 + u - half_(r, z - zc), y0, 7.5 + u + half_(r, z - zc), y1))
        S = S.difference(disc((45.5, 6.5), 7.75)).difference(disc((-30.5, 62.5), 7.75)).difference(disc((102.5, 9.5), 7)).difference(disc((50, 69.5), 3.375))
        if z > 60:
            S = S.difference(disc((11.5, 69.5), 2.5))
        if z > 68:
            S = S.difference(disc((37.5, 14.5), 1.25))
        total, z = total + S.area * h, z + h
    return total


def half_(r, q):
    return math.sqrt(max(0, r * r - q * q))


JOBS = {147: g147, 142: g142, 116: g116}
NOT_BUILT = {}
