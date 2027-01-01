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


JOBS = {147: g147, 142: g142}
NOT_BUILT = {}
