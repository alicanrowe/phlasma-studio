"""Practice round for reading drawings (docs/READING_DRAWINGS.md): jobs and dimension lists for sheets that were already used, written after `read_sheet` had checked the readings.
Not a one-shot score and never part of a headline number. Run: tools/bench_cadgenbench.py --sample read3. Nothing of the benchmark's is stored here but the numbers read off the sheets."""
import math

from bench_cadgenbench import E
from cadgenbench_fresh import g128, polar

DEG = math.pi / 180


# ------------------------------------------------------------------------------------------------ outlines as a string round pins
def tangent(a, b):
    """end points of the line that leaves pin a and lands on pin b. A pin is (x, y, r): r > 0 is passed anticlockwise, r < 0 clockwise, 0 is a sharp corner"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    D = math.hypot(dx, dy)
    c = max(-1.0, min(1.0, (b[2] - a[2]) / D))
    assert abs((b[2] - a[2]) / D) < 1.001, (a, b, "no tangent: one circle inside the other")
    t = math.atan2(dy, dx) + math.acos(c)                       # direction of the left-hand normal; the other root runs backwards
    l = (math.cos(t), math.sin(t))
    return (a[0] - a[2] * l[0], a[1] - a[2] * l[1]), (b[0] - b[2] * l[0], b[1] - b[2] * l[1])


def string(pins):
    """fold.py corners for a closed outline round the pins. An entry {"arc": [cx, cy], "ccw": bool} between two sharp pins makes the edge between them an arc"""
    P = [p for p in pins if not isinstance(p, dict)]
    arcs, n = {}, -1
    for p in pins:
        if isinstance(p, dict):
            arcs[n] = p
        else:
            n += 1
    out = []
    T = [tangent(P[i], P[(i + 1) % len(P)]) for i in range(len(P))]
    for i, p in enumerate(P):
        q0, q1 = T[i - 1][1], T[i][0]
        if p[2] and math.dist(q0, q1) > 1e-6:
            out.append([*q0, {"c": [p[0], p[1]], "ccw": p[2] > 0}])
        out.append([*q1, {"c": arcs[i]["arc"], "ccw": arcs[i]["ccw"]}] if i in arcs else list(q1))
    # a pin that touches the next one leaves no line between them
    keep = [q for q, r in zip(out, out[1:] + out[:1]) if math.dist(q[:2], r[:2]) > 1e-5]
    return keep


# ------------------------------------------------------------------------------------------------ where a flat point goes when the sheet is folded: plane trigonometry, no PHLASMA code
def folded(p, h, bends, t, k):
    """(x, y, z) of the flat point p at height h above the underside. bends: the ones between the fixed piece and p, nearest first, each (point on the line, unit vector across it away from the
    fixed piece, angle in degrees, inside radius, +1 up | -1 down)"""
    q, back = [p[0], p[1], h], []
    for c, n, ang, r, s in bends:
        back.append((c, n, ang * DEG, r, s))
    for c, n, a, r, s in reversed(back):
        w = (r + k * t) * a
        d = (q[0] - c[0]) * n[0] + (q[1] - c[1]) * n[1] + w / 2
        z = q[2] if s > 0 else t - q[2]
        # beyond the bend: turn by a about the axis that lies t + r above the near edge of the bent strip
        u, v = (t + r) * 0 + (d - w) * math.cos(a) + ((t + r) - z) * math.sin(a), (t + r) + (d - w) * math.sin(a) - ((t + r) - z) * math.cos(a)
        e = (q[0] - c[0]) * -n[1] + (q[1] - c[1]) * n[0]
        o = u - w / 2
        q = [c[0] + o * n[0] - e * n[1], c[1] + o * n[1] + e * n[0], v if s > 0 else t - v]
    return q


def g129():
    """bracket from its flat pattern: x from the left edge, y from the lower edge of the left tab; the plate with the curved slot stays put"""
    t, k = 3.0, 0.33
    x2 = 83.3 + 91.1                                   # first fold of the strip
    y22 = 9.5 + math.sqrt(29 ** 2 - 25.3 ** 2)         # R7 and R22 touch
    lo, hw = y22 - 22, 0.644
    yc = 151.4 - math.sqrt(14 ** 2 - 9.4 ** 2)         # R5 touches R9 and the edge at 83.2
    m = ((66.853 + 65.907) / 2 + 0.25, (35.593 + 34.707) / 2 - 0.25)
    out = string([(5, 5, 5), (14.9, 1, 1), (18.9, 4.5, 1), (27.9, 8.5, -8), (62.8, 9.5, -7), (88.1, y22, 22), (93.7, lo - 7, -7), (124.1, -6.4, 22), (x2 + 71.1, -18.4, 10), (x2 + 92.2, -17.2, -10),
                  (x2 + 157.4, -7.2, 0), (x2 + 151.4, 47.5, 6), (x2 + 148.4, 47.5, 6), (x2 + 139.4, 46.5, -3), (x2 + 65.8, 46.5, -3), (x2 + 56.8, 47.5, 6), (x2 + 53.8, 47.5, 6),
                  (x2 + 47.8, -3.3, 0), {"arc": [x2 + 47.8, -4.8], "ccw": False}, (x2 + 47.8, -6.3, 0), (131.5, -1.3, -5), (128.7, 60.6, -2.2), (128.7 + math.sqrt(3.2 ** 2 - 1), 61.6, 1),
                  (156.5, 70.6, 10), (171.5, yc, -5), (162.1, 151.4, 9), (160.8, 119.9, 30), (128.65, 84.0, -2.15), (109, 128.6, 17.5), (41.5, 131.1, 15), (49.06, 98.6, -17.5),
                  (67.56, 36.3, 1), (*m, -hw), (65.2, 34.0, 1), (5, 30, 5)])
    e1, e2 = (41.5 + 43.1, 75.0), (41.5 + 60.1, 93.2)
    half, mid = math.dist(e1, e2) / 2, ((e1[0] + e2[0]) / 2, (e1[1] + e2[1]) / 2)
    h = math.sqrt(25.7 ** 2 - half ** 2)
    O = (mid[0] - h * (e2[1] - e1[1]) / (2 * half), mid[1] + h * (e2[0] - e1[0]) / (2 * half))
    slot, curved = string([(70.1, 131.1, 2.2), (76.1, 131.1, 2.2)]), string([(*e1, 3), (*O, 28.7), (*e2, 3), (*O, -22.7)])
    H = {"8 at 41.5": (41.5, 131.1, 8), "8 at 112": (112.0, 133.7, 8), "6 tab": (13.7, 27.5, 6), "5 tab": (8.9, 13.5, 5), "6 middle": (83.3, 14.3, 6), "8 strip": (x2 + 71.1, -18.4, 8),
         "6 flange a": (x2 + 58.6, 33.3, 6), "6 flange b": (x2 + 146.6, 33.3, 6), "6 lug": (162.1, 151.4, 6), "17 lug": (154.3, 118.3, 17)}
    b = lambda i, p, q, ang, r, d: {"id": i, "line": [list(p), list(q)], "angle": ang, "r": r, "dir": d}
    bends = [b("lug", (130.8, 86.3), (166.5, 86.3), 90, 2, "down"), b("step top", (66.56, 58.6), (126.5, 58.6), 90, 1.5, "down"), b("step foot", (66.56, 38.8), (126.5, 38.8), 90, 2, "up"),
             b("tab b", (53.9, 16.5), (53.9, 35), 30, 2, "down"), b("tab a", (35.2, 16.5), (35.2, 35), 30, 2, "up"), b("strip a", (x2, -28.4), (x2, -6.3), 90, 2, "down"),
             b("strip b", (x2 + 45.4, -28.4), (x2 + 45.4, -6.3), 90, 2, "up"), b("flange", (x2 + 47.8, 20.2), (x2 + 157.4, 20.2), 90, 2, "up")]
    job = {"name": "g129", "t": t, "k": k, "outline": out, "cutouts": [slot, curved], "holes": [{"d": d, "at": [x, y]} for x, y, d in H.values()], "bends": bends, "fixed": [80, 110]}
    # probes, each in the piece it belongs to
    top, foot = ((90, 58.6), (0, -1), 90, 1.5, -1), ((90, 38.8), (0, -1), 90, 2, 1)
    lug, tb, ta = ((150, 86.3), (0, 1), 90, 2, -1), ((53.9, 25), (-1, 0), 30, 2, -1), ((35.2, 25), (-1, 0), 30, 2, 1)
    sa, sb, fl = ((x2, -15), (1, 0), 90, 2, -1), ((x2 + 45.4, -15), (1, 0), 90, 2, 1), ((x2 + 100, 20.2), (0, 1), 90, 2, 1)
    way = {"plate": [], "riser": [top], "middle": [top, foot], "lug": [lug], "slope": [top, foot, tb], "tab": [top, foot, tb, ta], "drop": [top, foot, sa], "strip": [top, foot, sa, sb], "flange": [top, foot, sa, sb, fl]}
    at = lambda w, p, h=1.5: folded(p, h, way[w], t, k)
    edge = lambda w, p, n: [(*at(w, (p[0] + s * e * n[0], p[1] + s * e * n[1])), e < 0) for s, e in ((1, -E), (1, E))]
    skin = lambda w, p: [(*at(w, p, h), 0 < h < t) for h in (-E, E, t - E, t + E)]
    ring = lambda w, c, r, n=8, a0=10.0, sweep=360.0, solid=False: [(*at(w, polar(r + e, a0 + sweep * i / n, c)), (e < 0) == solid) for i in range(n) for e in (-E, E)]
    R = math.sqrt(0.5)
    P = [("sheet 3 thick", [q for w, p in (("plate", (100, 120)), ("riser", (100, 49)), ("middle", (100, 20)), ("lug", (150, 100)), ("tab", (20, 25)), ("slope", (44.5, 25)), ("drop", (x2 + 20, -15)), ("strip", (x2 + 80, 5)), ("flange", (x2 + 100, 35))) for q in skin(w, p)]),
         ("146.1", edge("plate", (70, 146.1), (0, 1))), ("41.5, 131.1, dia 8", ring("plate", H["8 at 41.5"], 4)), ("28.6, 6 and 4.4 slot", [q for p, n in (((73, 133.3), (0, -1)), ((73, 128.9), (0, 1)), ((78.3, 131.1), (-1, 0)), ((67.9, 131.1), (1, 0))) for q in edge("plate", p, n)]),
         ("35.9, dia 8", ring("plate", H["8 at 112"], 4)), ("14.5", edge("plate", (126.5, 100), (1, 0))), ("R15", ring("plate", (41.5, 131.1), 15, 6, 100, 160, True)), ("R17.5 outside", ring("plate", (109, 128.6), 17.5, 5, 5, 80, True)),
         ("R17.5 inside, 98.6", ring("plate", (49.06, 98.6), 17.5, 5, 5, 75)), ("43.1, 75, R3", ring("plate", e1, 3, 4, 130, 110)), ("60.1, 93.2, R3", ring("plate", e2, 3, 4, 10, 120)), ("R28.7, 99.5", ring("plate", O, 28.7, 4, -60, 40)), ("R22.7", [(*q[:3], not q[3]) for q in ring("plate", O, 22.7, 4, -60, 40)]),
         ("4.3 gap, 2.3", edge("plate", (128.65, 81.85), (0, 1)) + edge("lug", (130.8, 105), (-1, 0))),
         ("dia 17 at 23.5, 32", ring("lug", H["17 lug"], 8.5)), ("dia 6 at 7.8, 65.1, 5.3", ring("lug", H["6 lug"], 3)), ("R9", ring("lug", H["6 lug"], 9, 6, -30, 150, True)), ("4.4, 83.2", edge("lug", (166.5, 110), (1, 0))), ("R5", ring("lug", (171.5, yc), 5, 2, 150, 40)),
         ("33.6", edge("lug", (160.8 - 30 * math.cos(20 * DEG), 119.9 + 30 * math.sin(20 * DEG)), (-math.cos(20 * DEG), math.sin(20 * DEG)))), ("R10, 73.2", edge("plate", (156.5 + 10 * R, 70.6 - 10 * R), (R, -R))), ("25.7", edge("plate", (145, 60.6), (0, -1))), ("R2.2", edge("plate", (128.7, 62.8), (0, -1))),
         ("58.6 down R1.5, 38.8 up", skin("riser", (80, 49)) + skin("middle", (110, 25))), ("40.8, R22", ring("middle", (124.1, -6.4), 22, 4, 200, 65, True)), ("4.8, R22", ring("middle", (88.1, y22), 22, 3, 225, 40, True)), ("10.4, R7", ring("middle", (93.7, lo - 7), 7, 3, 20, 60)), ("62.8, R7", ring("middle", (62.8, 9.5), 7, 3, 40, 45)),
         ("28.4", edge("middle", (150, -28.4), (0, -1))), ("48.2, R5", edge("middle", (131.5 - 5 * R, -1.3 - 5 * R), (R, R))), ("83.3, dia 6", ring("middle", H["6 middle"], 3)),
         ("53.9 and 35.2, 30 deg", skin("slope", (44, 20)) + skin("tab", (25, 20)) + skin("tab", (10, 20))), ("35", edge("tab", (20, 35), (0, 1))), ("dia 6 at 13.7, 27.5", ring("tab", H["6 tab"], 3)), ("dia 5 at 8.9, 13.5", ring("tab", H["5 tab"], 2.5)), ("left edge, 41.5", edge("tab", (0, 18), (-1, 0))),
         ("R5 twice", ring("tab", (5, 30), 5, 3, 110, 60, True) + ring("tab", (5, 5), 5, 3, 200, 60, True)), ("27.9, R8", ring("tab", (27.9, 8.5), 8, 3, 100, 70)), ("18.9, R1", edge("tab", (19.9, 6.5), (1, 0))), ("14.9, R1", edge("tab", (12, 0), (0, -1)) + edge("tab", (14.9 + math.sin(10 * DEG), 1 - math.cos(10 * DEG)), (math.sin(10 * DEG), -math.cos(10 * DEG)))),
         ("91.1, 45.4", skin("drop", (x2 + 25, -20)) + skin("strip", (x2 + 60, -15))), ("47.8", edge("strip", (x2 + 47.8, 8), (-1, 0))), ("R1.5", edge("strip", (x2 + 49.3, -4.8), (-1, 0))), ("71.1, dia 8, R10", ring("strip", H["8 strip"], 4) + ring("strip", H["8 strip"], 10, 4, -80, 75, True)), ("92.2, R10", ring("strip", (x2 + 92.2, -17.2), 10, 3, 100, 70)),
         ("21.2", edge("strip", (x2 + 120, -7.2), (0, -1))), ("157.4", edge("strip", (x2 + 157.4, 5), (1, 0)) + edge("flange", (x2 + 157.4, 40), (1, 0))), ("48.6 up", skin("flange", (x2 + 80, 30))), ("61.7, 58.6, dia 6", ring("flange", H["6 flange a"], 3)), ("146.6, dia 6", ring("flange", H["6 flange b"], 3)),
         ("71.9, 17.1", edge("flange", (x2 + 100, 43.5), (0, 1))), ("81.9", edge("flange", (x2 + 55, 53.5), (0, 1)) + edge("flange", (x2 + 150, 53.5), (0, 1))), ("53.8, 56.8, R6", ring("flange", (x2 + 53.8, 47.5), 6, 3, 100, 70, True) + ring("flange", (x2 + 56.8, 47.5), 6, 3, 10, 70, True)),
         ("148.4, 151.4, R6", ring("flange", (x2 + 148.4, 47.5), 6, 3, 100, 70, True) + ring("flange", (x2 + 151.4, 47.5), 6, 3, 10, 70, True)), ("139.4", edge("flange", (x2 + 139.4 + 3 * R, 46.5 - 3 * R), (-R, R)))]
    return {"verb": "fold", "job": job, "probes": P,
            "unstated": "scaled off the sheet: dia 8 hole 133.7 up, dia 6 hole at 83.3 is 14.3 up, tab edge 16.5 up, strip edge 6.3 down, lug R30, R3 beside the ears, 1 mm blend at the R2.2 relief, the 1.3 mm corner slit where tab meets step",
            "uncertain": "bend lines taken as the middle of each bend; the pattern taken as seen from above (the pictorial agrees)"}


JOBS = {128: g128, 129: g129}         # 128 is the earlier job, unchanged: 21 of 22. The sheet gives R68.00 to an arrow that ends where nothing is drawn
NOT_BUILT = {
    111: "not finished: 50 lengths read and checked, kidney grooves, lug, sections and two details not modelled",
    113: "pressed gussets: no operation for them in this branch. The flat pattern was read and checked (27 lengths), not folded",
    123: "not finished: 27 lengths read and checked, the ribbed casting with its chosen-edge radii not modelled",
    143: "not finished: about 200 dimensions, legible, not transcribed; its arrowheads are too small for read_sheet to find most spans",
    145: "not finished: the roller seats are dimensioned on a second sheet, input2.png, that the first attempt never opened; not transcribed",
}
