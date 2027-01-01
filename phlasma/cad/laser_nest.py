"""True-shape sheet nest for `laser_p3`. Deterministic, a heuristic and not an optimum: it reports what it reached and never does worse than the greedy `lasercut.nest`, which stays one of the candidates.
Algorithm: parts and sheet are sampled on a pixel grid; for one part in one rotation the correlation of the placed parts (grown by the gap) with the part is the discrete no-fit map: zero = it fits with its corner on that pixel. The
correlation is done by FFT, and the transform of the placed parts is a sum, so each trial costs one inverse transform. The best free pixels (inside hole scrap first, then lowest edge in the packing direction) are checked on the exact
polygons, the part is pushed against its neighbours by bisection, and exact corner-to-corner positions compete with the pixel ones. Several part orders times two packing directions run per sheet; the one that holds most area wins,
and on the last sheet the one that leaves the largest free rectangle strip. A fixed work budget, never a clock, decides how many orders run and how fine the grid is."""
import math

import numpy as np

from .lasercut import _angles
from .lasercut import nest as greedy

BUDGET = 4e8              # pixels transformed per sheet, all orders together; with the box packing about 5 s per full sheet on one core of the test VM
KEYS = [lambda p: -p.area, lambda p: -(p.bounds[3] - p.bounds[1]), lambda p: -(p.bounds[2] - p.bounds[0]), lambda p: -p.length, lambda p: -max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]),
        lambda p: -(p.bounds[2] - p.bounds[0]) * (p.bounds[3] - p.bounds[1])]


def _mask(poly, nx, ny, px, grow):
    """pixels (ny, nx) whose centre lies within `grow` of the polygon"""
    from shapely import contains_xy
    g = poly.buffer(grow, quad_segs=4) if grow else poly
    x0, y0, x1, y1 = g.bounds
    i0, i1, j0, j1 = max(0, int(x0 / px - 1)), min(nx, int(x1 / px + 2)), max(0, int(y0 / px - 1)), min(ny, int(y1 / px + 2))
    m = np.zeros((ny, nx), np.float32)
    if i1 > i0 and j1 > j0:
        X, Y = np.meshgrid((np.arange(i0, i1) + .5) * px, (np.arange(j0, j1) + .5) * px)
        m[j0:j1, i0:i1] = contains_xy(g, X, Y)
    return m


class _Sheet:
    def __init__(self, W, H, margin, gap, px, holes):
        from scipy.fft import next_fast_len
        self.W, self.H, self.m, self.gap, self.px, self.holes = W, H, margin, gap, px, holes
        self.nx, self.ny = int((W - 2 * margin) / px + 1e-9), int((H - 2 * margin) / px + 1e-9)
        self.shape = (next_fast_len(2 * self.ny, real=True), next_fast_len(2 * self.nx, real=True))
        self.cache = {}

    def shape_of(self, key, poly, ang):
        """the part turned, its corner at 0,0, with its transform"""
        from scipy.fft import rfft2
        from shapely import affinity
        if (key, ang) not in self.cache:
            g = affinity.rotate(poly, ang, origin=(0, 0))
            g = affinity.translate(g, -g.bounds[0], -g.bounds[1])
            self.cache[key, ang] = (g, np.conj(rfft2(_mask(g, self.nx, self.ny, self.px, 0.0), self.shape)))
        return self.cache[key, ang]


def _rects(sizes, W, H, gap, rule):
    """maximal-rectangles packing of boxes (Jylanki, "A Thousand Ways to Pack the Bin", 2010, describes the family): sizes = per box a list of (w, h, tag) choices; -> [(x, y, tag) or None]. rule 0: best short side fit, 1: bottom-left"""
    free, out = np.array([[0.0, 0.0, W + gap, H + gap]]), []
    for ch in sizes:
        best = None
        for w, h, tag in ch:
            w, h = w + gap, h + gap
            ok = (free[:, 2] - free[:, 0] >= w - 1e-9) & (free[:, 3] - free[:, 1] >= h - 1e-9)
            if not ok.any():
                continue
            f = free[ok]
            a, b = f[:, 2] - f[:, 0] - w, f[:, 3] - f[:, 1] - h
            s = (np.minimum(a, b), np.maximum(a, b)) if rule == 0 else (f[:, 1] + h, f[:, 0])
            k = np.lexsort((f[:, 0], f[:, 1], s[1], s[0]))[0]
            v = (float(s[0][k]), float(s[1][k]))
            if best is None or v < best[0]:
                best = (v, float(f[k, 0]), float(f[k, 1]), w, h, tag)
        if best is None:
            out.append(None)
            continue
        _, x, y, w, h, tag = best
        out.append((x, y, tag))
        hit = (free[:, 0] < x + w - 1e-9) & (free[:, 2] > x + 1e-9) & (free[:, 1] < y + h - 1e-9) & (free[:, 3] > y + 1e-9)
        f = free[hit]
        new = np.vstack([np.column_stack(c) for c in ((f[:, 0], f[:, 1], np.full(len(f), x), f[:, 3]), (np.full(len(f), x + w), f[:, 1], f[:, 2], f[:, 3]), (f[:, 0], f[:, 1], f[:, 2], np.full(len(f), y)), (f[:, 0], np.full(len(f), y + h), f[:, 2], f[:, 3]))])
        new = np.unique(np.vstack([free[~hit], new[(new[:, 2] - new[:, 0] > gap) & (new[:, 3] - new[:, 1] > gap)]]), axis=0)
        inside = (new[:, None, 0] >= new[None, :, 0]) & (new[:, None, 1] >= new[None, :, 1]) & (new[:, None, 2] <= new[None, :, 2]) & (new[:, None, 3] <= new[None, :, 3])
        free = new[inside.sum(1) == 1]
        if not len(free):
            free = np.zeros((1, 4))
    return out


def _box_start(items, sheet_grain, W, H, m, gap, tries):
    """boxes of the parts packed in many seeded orders; the fullest sheet becomes the start of a true-shape pass -> (placed, left)"""
    from shapely import affinity
    turned = {}
    for it in items:
        for a in _angles(it["grain"], sheet_grain):
            if (it["key"], a % 180) not in turned:                                            # half a turn gives the same box
                g = affinity.rotate(it["poly"], a, origin=(0, 0))
                turned[it["key"], a % 180] = (affinity.translate(g, -g.bounds[0], -g.bounds[1]), a)
    choice = [[(*turned[it["key"], a][0].bounds[2:], a) for a in sorted({a % 180 for a in _angles(it["grain"], sheet_grain)})] for it in items]
    area = np.array([it["poly"].area for it in items])
    rng, best = np.random.default_rng(0), None
    base = [np.array([k(it["poly"]) for it in items]) for k in KEYS]
    for n in range(tries):
        v = base[n // 2 % len(base)] * (1 if n < 2 * len(base) else rng.uniform(0.6, 1.4, len(items)))
        o = np.argsort(v, kind="stable")
        r = _rects([choice[i] for i in o], W - 2 * m, H - 2 * m, gap, n % 2)
        s = float(sum(area[i] for i, q in zip(o, r) if q))
        if best is None or s > best[0] + 1e-6:
            best = (s, [(int(i), q) for i, q in zip(o, r)])
        if s >= area.sum() - 1e-6:
            break
    put = []
    for i, q in best[1]:
        if q:
            g, a = turned[items[i]["key"], q[2]]
            put.append((items[i], affinity.translate(g, m + q[0], m + q[1]), a))
    return put, [items[i] for i, q in best[1] if not q]


def _run(S, items, sheet_grain, axis, start=()):
    """one pass over the parts in the given order, on top of `start` [(item, geometry, angle)]; axis 1 packs from the bottom edge, 0 from the left edge"""
    from scipy.fft import irfft2, rfft2
    from shapely import affinity
    from shapely.geometry import Polygon
    px, m, gap, x1, y1 = S.px, S.m, S.gap, S.W - S.m, S.H - S.m
    F = np.zeros((S.shape[0], S.shape[1] // 2 + 1), np.complex64)
    near, placed, left, full = [], [], [], {}
    room = np.zeros((S.ny, S.nx), bool)                                                     # pixels in the holes of placed parts

    def fits(t):
        a, b, c, d = t.bounds
        if a < m - 1e-9 or b < m - 1e-9 or c > x1 + 1e-9 or d > y1 + 1e-9:
            return False
        return all(c + gap <= B[0] + 1e-9 or B[2] + gap <= a + 1e-9 or d + gap <= B[1] + 1e-9 or B[3] + gap <= b + 1e-9 or t.distance(g) >= gap - 1e-9 for B, g in near)

    def push(t):
        """against the neighbours: down and left in turn, by bisection, at most 3 pixels each time"""
        for ax in (axis, 1 - axis, axis, 1 - axis):
            lo, hi = 0.0, 3 * px
            at = lambda v, t=t, ax=ax: affinity.translate(t, 0 if ax else -v, -v if ax else 0)     # noqa: E731
            e = t.bounds[ax] - m
            hi = min(hi, e)
            if hi < 1e-6:
                continue
            if fits(at(hi)):
                t = at(hi)
                continue
            for _ in range(8):
                v = (lo + hi) / 2
                lo, hi = (v, hi) if fits(at(v)) else (lo, v)
            t = at(lo) if lo else t
        return t

    def keep(it, t, ang):
        nonlocal F, room
        q = affinity.translate(t, -m, -m)
        near.append((t.bounds, t if S.holes else Polygon(t.exterior)))
        placed.append({"name": it["name"], "geom": t, "angle_deg": ang})
        F = F + rfft2(_mask(q if S.holes else Polygon(q.exterior), S.nx, S.ny, px, max(0.0, gap - 0.3 * px)), S.shape)
        for hole in t.interiors if S.holes else ():
            room |= _mask(affinity.translate(Polygon(hole), -m, -m), S.nx, S.ny, px, 0.0) > 0
    for it, t, ang in start:
        keep(it, t, ang)
    for it in items:
        best = None
        angs = _angles(it["grain"], sheet_grain)
        seen = []
        for ang in angs:
            if full.get((it["key"], ang)):
                continue                                                                       # an identical part found no room, and room only shrinks
            g, G = S.shape_of(it["key"], it["poly"], ang)
            w, h = g.bounds[2:]
            if any(q.equals_exact(g, 1e-6) for q in seen):
                continue                                                                       # a symmetric part: same outline, same order of points
            seen.append(g)
            if w > x1 - m + 1e-9 or h > y1 - m + 1e-9:
                continue
            R = irfft2(F * G, S.shape, overwrite_x=True)[:S.ny, :S.nx] if placed else np.zeros((S.ny, S.nx))
            J, I = np.nonzero(R[:max(1, math.floor((y1 - m - h) / px) + 1), :max(1, math.floor((x1 - m - w) / px) + 1)] < 0.5)
            cand = []
            if len(J):
                inside = room[np.minimum(J + int(h / px / 2), S.ny - 1), np.minimum(I + int(w / px / 2), S.nx - 1)] & room[J, np.minimum(I + int(w / px / 2), S.nx - 1)]
                top, side = (J * px + h, I * px) if axis else (I * px + w, J * px)
                o = np.lexsort((side, top, ~inside))
                pick = list(o[:6]) + [o[k] for k in (np.unique(np.geomspace(6, len(o) - 1, 24).astype(int)) if len(o) > 7 else ())]
                cand = [(not bool(inside[k]), float(top[k]), (m + I[k] * px, m + J[k] * px)) for k in pick]
            corner = {(m, m)} | {p for B, q in near for p in ((B[2] + gap, B[1]), (B[0], B[3] + gap), (B[2] + gap, m), (m, B[3] + gap), (B[2] + gap, B[3] - h), (B[2] - w, B[3] + gap), (x1 - w, B[3] + gap), (B[2] + gap, y1 - h))}
            cand += [(True, (y + h if axis else x + w) - m, (x, y)) for x, y in corner]
            for c in sorted(cand):
                if best is not None and (c[0], c[1] - 3 * px) >= best[0][:2]:
                    break
                t = affinity.translate(g, *c[2])
                if not fits(t):
                    continue
                t = push(t)
                s = (c[0], t.bounds[3] - m, t.bounds[2]) if axis else (c[0], t.bounds[2] - m, t.bounds[3])
                if best is None or s < best[0]:
                    best = (s, t, ang)
                break
            else:
                if best is None:
                    full[it["key"], ang] = True
        if best is None:
            left.append(it)
            continue
        _, t, ang = best
        keep(it, t, ang)
    return placed, left


def offcut(placed, W, H, margin):
    """largest full-width or full-height strip of sheet left free, mm2"""
    if not placed:
        return W * H
    return max((W - max(q["geom"].bounds[2] for q in placed) - margin) * H, (H - max(q["geom"].bounds[3] for q in placed) - margin) * W)


def nest(parts, sheet, kerf_mm, gap_mm, holes=True, budget=BUDGET):
    """same contract as lasercut.nest (path polygons in, placements and unplaced names out) for one sheet, plus a list of what each order reached"""
    W, H, m = float(sheet["w_mm"]), float(sheet["h_mm"]), float(sheet.get("margin_mm", 5.0))
    from shapely.geometry import Polygon
    shapes, items, area = {}, [], {p["name"]: p["poly"].area for p in parts}
    low = min(Polygon(p["poly"].exterior).area for p in parts)
    parts = [{**p, "poly": Polygon(p["poly"].exterior, [h for h in p["poly"].interiors if holes and Polygon(h).area > low])} for p in parts]     # a hole that holds no part needs no care
    for p in parts:
        k = shapes.setdefault((p["poly"].wkb, p["grain"]), len(shapes))
        items.append({**p, "key": k})
    turns = {k: len(_angles(g, sheet.get("grain"))) for (_, g), k in shapes.items()}
    trials = sum(turns[i["key"]] for i in items) + 2 * len(items)
    px, runs = 1.0, 2 * len(KEYS)
    cost = lambda px: 4 * (W / px) * (H / px) * trials                                        # noqa: E731
    while cost(px) * runs > budget and px < 2.0:
        px += 0.25
    runs = max(2, min(runs, int(budget / cost(px))))
    px = max(px, min(W, H) / 1000)
    got, log = [], []
    total = sum(area.values())
    placed, un, _ = greedy(parts, sheet, kerf_mm, gap_mm)
    got.append((placed, un, "greedy"))
    S = _Sheet(W, H, m, gap_mm, px, holes)
    if S.nx > 0 and S.ny > 0 and len(parts) > 1:
        say = lambda a, b, how: got.append((a, [i["name"] for i in b], how))                     # noqa: E731
        gr = sheet.get("grain")
        put, rest = _box_start(items, gr, W, H, m, gap_mm, max(20, min(400, int(24000 / len(items)))))
        by = lambda k: sorted(items, key=lambda i: (k(i["poly"]), i["key"], i["name"]))          # noqa: E731
        say(*_run(S, sorted(rest, key=lambda i: -i["poly"].area), gr, 1, put), "boxes, then true shape")
        for r in range(runs):
            if r == 4 and any(not un for _, un, _ in got):
                break                                                                          # all on one sheet: more orders could only tidy the offcut
            if r < 4 or r < 2 * len(KEYS) and not got[-1][1]:
                order, how = by(KEYS[r // 2]), f"order {r // 2}"
            else:                                                                                # what found no room last time goes earlier
                miss = set(got[-1][1])
                order = [i for n, i in sorted(enumerate(order), key=lambda v: (v[0] - (len(items) / 3 + 1 if v[1]["name"] in miss else 0), v[0]))]
                how = "late parts first"
            say(*_run(S, order, gr, 1 - r % 2), how + (", left" if r % 2 else ", bottom"))
    for pl, un, how in got:
        log.append({"how": how, "placed": len(pl), "area_share": round(sum(area[q["name"]] for q in pl) / total, 4), "free_strip_mm2": round(offcut(pl, W, H, m))})
    best = max(range(len(got)), key=lambda i: (round(sum(area[q["name"]] for q in got[i][0]), 3), offcut(got[i][0], W, H, m), -i))
    return got[best][0], got[best][1], {"chosen": log[best]["how"], "pixel_mm": px, "orders": log}
