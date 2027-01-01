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


JOBS = {147: g147}
NOT_BUILT = {}
