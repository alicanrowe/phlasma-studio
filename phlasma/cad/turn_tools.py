"""The lathe, tools and cutting data turn.py assumes. None of it is a shop's own list: change it here or give `tools` in the job. Outlines are (z, r) from the programmed point, mm.

The programmed point of an insert is where its leftmost and its innermost (boring: outermost) tangents cross, the "imaginary tip" a tool setter touches off; programs need no G41/G42."""
from __future__ import annotations

import math

import numpy as np

from .howto import CUT, GROUP, SFM, UFL, UPENN

MMC = "Mitsubishi Materials, Turning Inserts C010B, recommended cutting conditions for 7 degree positive inserts, data.mmc-carbide.com (read 2 Jan 2027)"
HAAS = "Haas ST-20, haascnc.com: 210 mm chuck, 63.5 mm bar, 4000 rpm (read 2 Jan 2027)"
CADEM = "CADEM, CNC lathe work holding, cadem.com/?p=2146: chuck alone to 3 diameters, to 5 with reduced cutting (read 2 Jan 2027)"
SANDVIK = "Sandvik Coromant, boring bar overhang: steel 4 diameters for turning and 3 for grooving and threading, carbide 6 and 5 (read 2 Jan 2027)"
KYO = "Kyocera Threading catalogue: passes per pitch and 30 m/min, the low end, asia.kyocera.com (read 2 Jan 2027)"
PARTING = "University of Florida, Speeds and Feeds: carbide part-off inserts about 625 ft/min in aluminium and 250 in mild steel, 0.001 in per turn in steel (read 2 Jan 2027)"
MACHINE = {"name": "2-axis lathe with a 210 mm chuck (assumed)", "source": HAAS, "bar_mm": 63.5, "chuck_mm": 210.0, "turn_d_mm": 298.0, "turn_l_mm": 500.0, "max_rpm": 4000.0}
BARS = (6, 8, 10, 12, 14, 15, 16, 18, 20, 22, 25, 28, 30, 32, 35, 38, 40, 45, 50, 55, 60, 63, 65, 70, 75, 80, 90, 100, 110, 120, 130, 140, 150, 160, 180, 200, 220, 250, 280, 300)
SLENDER, EASY = 5.0, 3.0                                            # stick-out in diameters: the limit, and where cuts are halved
# group -> surface speed roughing, finishing (m/min), feed range (mm per turn), step of the roughing cut (OURS, inside the chart's range); all the low end of the chart.
TURN = {"aluminium": (300, 300, (0.04, 0.30), 2.0, MMC), "mild steel": (210, 250, (0.04, 0.25), 1.5, MMC), "medium steel": (155, 185, (0.04, 0.25), 1.2, MMC), "stainless steel": (120, 140, (0.04, 0.20), 1.0, MMC), "titanium": (35, 40, (0.04, 0.12), 0.8, MMC),
        "brass": (91, 91, (0.04, 0.25), 1.5, UPENN), "bronze": (76, 76, (0.04, 0.25), 1.2, UFL), "plastic": (180, 180, (0.04, 0.30), 2.0, UPENN + "; the plastic row follows aluminium's, ours")}
# pitch -> radial infeeds of an outside thread; other pitches scale from the nearest coarser row
INFEED = {0.5: (.10, .10, .07, .04, .02), 0.75: (.10, .10, .10, .08, .07, .05, .02), 0.8: (.10, .10, .10, .10, .08, .06, .02), 1.0: (.18, .15, .12, .10, .06, .03, .02), 1.25: (.20, .18, .13, .10, .10, .07, .05, .02),
          1.5: (.20, .18, .14, .12, .10, .10, .08, .05, .05, .02)}


DEEPEST = {"aluminium": 3.0, "mild steel": 2.0, "medium steel": 2.0, "stainless steel": 2.0, "titanium": 3.0, "brass": 2.0, "bronze": 2.0, "plastic": 3.0}      # the chart's deepest cut; brass, bronze and plastic as steel's and aluminium's, OURS
FINE = 1.0                                                          # the chart's deepest cut for its finishing breakers (LP, LM)


def _c(R, n=64):
    t = np.linspace(0, 2 * math.pi, n, endpoint=False) + math.pi / n
    return R / math.cos(math.pi / n) * np.column_stack([np.cos(t), np.sin(t)])


def _hull(*P):
    import shapely
    return np.array(shapely.convex_hull(shapely.multipoints(np.vstack(P))).exterior.coords)[:-1]


def insert(R, lead, angle, edge, reach=80.0, shank=25.0):
    """outside turning tool feeding to -z: nose R, leading edge at `lead` from +z, the insert's own nose angle, edge length"""
    a, b = math.radians(lead), math.radians(lead - angle)
    u, v = np.array([math.cos(a), math.sin(a)]), np.array([math.cos(b), math.sin(b)])
    cut = _hull(_c(R), _c(R) + edge * u, _c(R) + edge * v) + R
    p, q = 0.55 * edge * u + [0.4, 0.4], 0.7 * edge * v + [0.0, 0.4]
    return cut, [_hull([p, q, [shank, q[1] + 4], [shank, reach], [p[0] + 0.5, reach]]) + R]


def crib(group, d_max=100.0):
    """the tools for one material group: [{"id", "name", "kind", "cut", "body", "ap", "f", "vc", ...}]"""
    vr, vf, (f0, f1), ap, src = TURN[group]
    drill, groove = CUT[group][1] * SFM, {"aluminium": 625 * SFM, "plastic": 625 * SFM, "mild steel": 250 * SFM}.get(group, 0.35 * vr)      # the last is OURS: part-off against turning speed of mild steel in the same sources
    thr, rpm = min(30.0, vf), MACHINE["max_rpm"]
    out = []

    def add(kind, name, cut, body, ap, f, vc, source, **k):
        out.append({"id": len(out) + 1, "kind": kind, "name": name, "cut": np.asarray(cut, float), "body": [np.asarray(b, float) for b in body], "ap": k.pop("most", ap), "step": ap, "f": f, "vc": round(vc, 1), "max_rpm": rpm, "source": source, **k})
    deep = DEEPEST[group]
    small = min(ap, max(0.5, d_max / 20))
    add("turn", "80 degree insert, 0.8 mm corner", *insert(0.8, 85, 80, 12.0), small, (0.08, min(f1, 0.4)), vr, src, R=0.8, tail=5, rough=True, most=deep)
    for R, n, lead, ang, e in ((0.4, "55 degree insert, 0.4 mm corner", 87, 55, 11.0), (0.2, "35 degree insert, 0.2 mm corner", 87, 35, 14.0), (0.1, "35 degree insert, 0.1 mm corner", 87, 35, 10.0)):
        c, b = insert(R, lead, ang, e)
        add("turn", n, c, b, min(ap, 1.0 if R > 0.3 else 0.5), (f0, max(f0, min(f1, 0.4 * R))), vf, src, R=R, tail=32 if R > 0.3 else 52, most=deep if R > 0.3 else FINE)
    for R, n in ((0.4, "55 degree left-hand insert, 0.4 mm corner"), (0.1, "35 degree left-hand insert, 0.1 mm corner")):
        c, b = insert(R, 87, 55 if R > 0.3 else 35, 11.0)
        add("turn_left", n, c * [-1, 1], [x * [-1, 1] for x in b], min(ap, 1.0 if R > 0.3 else 0.5), (f0, max(f0, min(f1, 0.4 * R))), vf, src, R=R, tail=32 if R > 0.3 else 52, most=deep if R > 0.3 else FINE)
    for d, dmin in ((3, 4), (4, 5), (5, 6), (6, 8), (8, 11), (10, 13), (12, 16), (16, 20), (20, 25), (25, 32)):
        for R in ((0.4, 0.1) if d >= 8 else (0.1,)):
            e = {3: 0.9, 4: 1.0, 5: 1.1, 6: 2.0}.get(d, min(11.0, 0.55 * (dmin - 0.3)))
            a, b = math.radians(87), math.radians(32)
            u, v = np.array([math.cos(a), math.sin(a)]), np.array([math.cos(b), math.sin(b)])
            c = (_hull(_c(R), _c(R) + e * u, _c(R) + e * v) + R) * [1, -1]
            side = dmin - d - 0.15
            long = 6.0 * d
            bar = [[max(0.35, 0.3 * e), -side - 0.15 * d], [max(1.0, e), -side], [long, -side], [long, -side - d], [max(0.35, 0.3 * e), -side - d]]
            add("bore", f"boring bar {d} mm, {R:g} mm corner", c, [bar, [[long, 15], [long + 40, 15], [long + 40, -45], [long, -45]]], min(ap, 0.08 * d + 0.06 if d < 8 else 1.0 if R > 0.3 else 0.5), (min(f0, 0.03), max(f0, min(f1, 0.4 * R))), vf, src + "; " + SANDVIK, R=R, tail=32, most=max(0.4, 0.12 * d) if d < 8 else min(deep, 2.0) if R > 0.3 else FINE,
                d_bar=d, d_min=dmin, long=long, over=4.0)
    for w, t in ((0.8, 2.0), (1.0, 3.5), (1.5, 5.0), (2.0, 12.0), (3.0, 20.0), (2.0, 20.0), (3.0, 32.0)):
        R = 0.1
        c = _hull(*[_c(R, 16) + [x, y] for x in (R, w - R) for y in (R, max(1.0, 0.8 * w))])
        b = [[[0.06 * w, 0.8 * w], [0.94 * w, 0.8 * w], [0.94 * w, t], [0.06 * w, t]], [[-0.5, t], [22, t], [22, 80], [-0.5, 80]]]
        add("groove", f"grooving blade {w:g} mm, {t:g} mm deep", c, b, w, (0.02, 0.10), groove, PARTING, R=R, w=w, reach=t)
        if w >= 1.5 and (w, t) in ((1.5, 5.0), (2.0, 12.0), (3.0, 20.0)):
            add("groove_face", f"face grooving blade {w:g} mm, {min(t, 6 * w):g} mm deep", c[:, ::-1], [np.array(b[0])[:, ::-1] * [min(t, 6 * w) / t, 1], [[min(t, 6 * w), -0.5], [80, -0.5], [80, 22], [min(t, 6 * w), 22]]], w, (0.02, 0.08), groove, PARTING, R=R, w=w, reach=min(t, 6 * w))
    for d, dmin, t in ((6, 8, 1.5), (8, 11, 2.5), (12, 16, 3.5), (16, 21, 4.5), (25, 32, 6.0)):
        for w in ((1.0, 1.5) if d < 12 else (1.0, 2.0, 3.0)):
            R, tt = 0.1, min(t, 2.5 * w)
            c = _hull(*[_c(R, 16) + [x, y] for x in (R, w - R) for y in (R, max(0.9, 0.5 * w))]) * [1, -1]
            long = 5.0 * d
            b = [[[0.06 * w, -0.5 * w], [0.94 * w, -0.5 * w], [0.94 * w, -tt], [0.06 * w, -tt]], [[-0.3, -tt], [long, -tt], [long, -tt - d], [-0.3, -tt - d]], [[long, 15], [long + 40, 15], [long + 40, -45], [long, -45]]]
            add("groove_in", f"inside grooving bar {d} mm, blade {w:g} mm, {tt:g} mm deep", c, b, w, (0.02, 0.06), groove, PARTING + "; " + SANDVIK, R=R, w=w, reach=tt, d_bar=d, d_min=dmin, long=long, over=3.0)
    for P in (1.5, 3.0):
        h, y = (1.6, 0.9) if P < 2 else (3.0, 1.7)
        R = 0.05 if P < 2 else 0.2
        c = _v(R, h)
        add("thread_od", f"60 degree threading insert, pitch to {P:g} mm", c, [[[-y, h], [16, h], [16, 80], [-y + 3, 80], [-y, h + 3]]], 0.25, None, thr, KYO, pmax=P, R=R)
    for d, dmin, P in ((5, 6, 1.0), (8, 10.5, 1.5), (12, 16, 2.0), (16, 20, 3.0), (25, 32, 3.0)):
        h, y = (0.8, 0.5) if d == 5 else (1.6, 0.9) if P < 2 else (3.0, 1.7) if d > 12 else (2.0, 1.2)
        R = 0.05 if P < 2 else 0.1
        long = 5.0 * d
        add("thread_id", f"60 degree threading bar {d} mm, pitch to {P:g} mm", _v(R, h) * [1, -1], [[[-y, -h], [long, -h], [long, -dmin + 0.1], [-y, -dmin + 0.1]], [[long, 15], [long + 40, 15], [long + 40, -45], [long, -45]]], 0.25, None, thr, KYO + "; " + SANDVIK, pmax=P, R=R,
            d_bar=d, d_min=dmin, long=long, over=3.0)
    add("part", "parting blade 3 mm, 32 mm deep", _hull(*[_c(0.2, 16) + [x, y] for x in (0.2, 2.8) for y in (0.2, 2.0)]), [[[0.2, 2], [2.8, 2], [2.8, 32], [0.2, 32]], [[-2, 32], [20, 32], [20, 90], [-2, 90]]], 3.0, (0.02, 0.10), groove, PARTING, R=0.2, w=3.0, reach=32.0)
    for t in out:
        if t["kind"] == "part":
            t["part"] = True
    return out, drill


def _v(R, h):
    """60 degree V, tip radius R, apex flat at the programmed point"""
    k = (h - R) * math.tan(math.radians(30)) + R / math.cos(math.radians(30))
    return _hull(_c(R, 24) * math.cos(math.pi / 24) + [0, R], [[-k, h], [k, h]])


def drill_tool(i, d, point, vc, hss=True):
    """drill on the centre line; point 180 = flat end. Flutes 8 diameters long"""
    h, long = (d / 2) / math.tan(math.radians(point / 2)) if point < 180 else 0.0, max(8.0 * d, 20.0)
    cut = [[0, 0], [h, d / 2], [h + d, d / 2], [h + d, -d / 2], [h, -d / 2]] if h else [[0, d / 2], [d, d / 2], [d, -d / 2], [0, -d / 2]]
    f = max(0.02, min(0.016 * d, 0.25))
    name = f"drill {d:g} mm, " + ("flat end" if point == 180 else f"{point:g} degree point") if point > 120 or point == 118 else f"countersink {point:g} degrees, {d:g} mm"
    return {"id": i, "kind": "drill", "name": name, "cut": np.array(cut, float), "body": [np.array([[h, d / 2], [long, d / 2], [long, -d / 2], [h, -d / 2]]), np.array([[long, d / 2 + 6], [long + 60, d / 2 + 6], [long + 60, -d / 2 - 6], [long, -d / 2 - 6]])],
            "ap": d / 2, "f": (round(0.5 * f, 4), round(f, 4)), "vc": round(vc, 1), "max_rpm": MACHINE["max_rpm"], "d": d, "long": long, "point": point, "source": UFL}


def infeeds(P, depth, n_more=0, cap=0.2):
    """radial infeed of each thread pass, the depth shared out as the catalogue's row for the next coarser pitch"""
    row = INFEED[min((p for p in INFEED if p >= P - 1e-9), default=1.5)]
    k = max(1, math.ceil(depth / sum(row)))
    row = sorted([x for x in row for _ in range(k)], reverse=True) + [row[-1]] * n_more
    s = depth / sum(row)
    while max(row) * s > cap:
        row = sorted(row + [max(row)], reverse=True)
        s = depth / sum(row)
    return [x * s for x in row]


def data(material):
    return GROUP.get(material) if GROUP.get(material) in TURN else None
