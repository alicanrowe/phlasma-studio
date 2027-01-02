"""Sheets for two things that are bought or ordered rather than cut from a block: a coil spring, as a spring maker reads one (free, at its load and shut, with a table), and
a shaft key with the two seats it needs (the key itself, and the section through shaft and hub). The same paper, type and title block as every other sheet (sheet.py)."""
import math
import os
import re

import numpy as np

from . import sheet as S
from .spur_gear import KEY_T2

# key width -> depth of the seat in the shaft, mm: DIN 6885-1 (1968) as reproduced at fasten.it/Norms/Norm/DIN_6885-1, read 2 Jan 2027; the depth in the hub is spur_gear.KEY_T2, same table
KEY_T1 = {2: 1.2, 3: 1.8, 4: 2.5, 5: 3.0, 6: 3.5, 8: 4.0, 10: 5.0, 12: 5.0, 14: 5.5, 16: 6.0}


def seat_tolerances(b):
    """((lower, upper) of the seat's width in the shaft, N9; in the hub, JS9; how much deeper than nominal both may be), mm. N9 and JS9 are DIN 6885's loose fit and the depths may be
    0.1 mm over, 0.2 from 8 mm wide up (Ganter Norm's DIN 6885 extract, page 2078, read 2 Jan 2027). IT9 from fits.py; N9 is 0 to -IT9 above 3 mm, -4 to -29 um up to it (ISO 286-2)"""
    from .fits import _IT, _col
    it = _IT[9][_col(b)] / 1000
    return ((-0.029, -0.004) if b <= 3 else (-it, 0.0)), (-it / 2, it / 2), 0.1 if b <= 6 else 0.2


def _view(name, lines, section=None):
    """a view made of its own lines, with room for its sizes, its notes and the hatching of a second part"""
    v = S.View(name, S._frame(*S.MAIN["y"]), [list(p) for p in lines], [], [], section)
    v.sizes, v.notes, v.other = [], [], []
    return v


def _rect(x0, y0, x1, y1):
    return [[(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]]


def _page(views, title, meta, rows, out, name, free=None):
    """views side by side with their feet in line, a table at the right, the largest scale that is clear. -> what drawing.sheet says of a sheet"""
    meta = dict(meta)
    meta["number"], meta["revision"] = S.number(free, {"part": title, **meta})
    wide_ = max([ROWS_W, *(36 + S.width(S.both(v), 3.0) for _, v in rows)])
    for v in views:
        for d in v.sizes:
            v.add(*d[:4], **d[4])
    best = None
    for paper in S.papers()[:2]:
        W, H = S.PAPER[paper]
        deep = S._notes(meta, None, False, W)["deep"]
        for s in S.SCALES:
            x0, y0, x1, y1 = S.EDGE + 3, S.EDGE + 3, W - S.EDGE - 3, H - S.EDGE - deep - 2
            tw = wide_ + 6 if rows else 0.0
            need = [v.plan(s) for v in views]
            w, h = [(v.b[2] - v.b[0]) * s for v in views], [(v.b[3] - v.b[1]) * s for v in views]
            wide = sum(n["left"] + k + n["right"] for n, k in zip(need, w)) + 2 * (len(views) - 1)
            top, low = max(n["top"] + k for n, k in zip(need, h)), max(n["bottom"] for n in need)
            if wide > x1 - x0 - tw or top + low > y1 - y0 or 6.0 * len(rows) > y1 - y0:
                continue
            pg = S.Page(W, H)
            gap = (x1 - x0 - tw - wide) / (len(views) + 1)
            x, foot = x0 + gap, y1 - low - (y1 - y0 - top - low) * 0.5
            for v, n, k, q in zip(views, need, w, h):
                v.px, v.py = x + n["left"], foot - q
                x += n["left"] + k + n["right"] + 2 + gap
                v.draw(pg)
                for a, b in v.other:          # the second part of a section is hatched the other way
                    pg.line("x", [v.at(*a), v.at(*b)])
            ok = all([v.size_lines(pg) for v in views])
            for v, k in zip(views, w):
                for text, at in v.notes:
                    ok = S.Note(text, [(*v.at(*p[:2]), p[2], -p[3]) for p in at]).place(pg, (x0, y0, x1 - tw, y1)) and ok
            for v, k in zip(views, w):
                at = next(((v.px + k * f, foot + low - 1.5 + d) for d in (0.0, -1.5, 1.5) for f in (0.5, 0.25, 0.75) if not pg.hits(S.box(v.px + k * f, foot + low - 1.5 + d, v.label, S.NAMED_H, "middle"), 0.8)), None)
                ok = ok and at is not None
                pg.text(*(at or (v.px + k / 2, foot + low)), v.label, S.NAMED_H, "middle", grey=0.25)
            if rows:
                _table(pg, rows, x1 - wide_, y0 + 6, wide_)
            S._block(pg, title, meta, s, paper, None, False, False)
            ok = ok and pg.low <= H - S.EDGE
            if best is None or ok and (not best[3] or s > best[1] * 1.01):
                best = (pg, s, paper, ok)
            if ok:
                break
        if best and best[3] and best[1] >= 1 - 1e-9:
            break
    pg, s, paper, ok = best
    base = os.path.join(out, name)
    with open(base + ".svg", "w", encoding="utf-8") as f:
        f.write(S.svg(pg, title, "; ".join(f"{k}: {v}" for k, v in rows) + ". Simulation only, nothing built."))
    with open(base + ".pdf", "wb") as f:
        f.write(S.pdf(pg, title))
    S.dxf(pg, base + ".dxf", s)
    return {"scale": S.scale_text(s), "paper": paper, "clear": bool(ok), "sizes": [d["text"] for v in views for d in v.dims], "number": meta["number"], "revision": meta["revision"]}


ROWS_W = 82.0          # mm, the table, and wider when a row has more to say


def _table(pg, rows, x, y, w):
    for i, (k, v) in enumerate(rows):
        t = y + 6.0 * i
        pg.line("f", [(x, t), (x + w, t)])
        pg.text(x + 1.5, t + 4.2, k, 2.8, grey=0.35), pg.text(x + 34, t + 4.2, S.both(v), 3.0)
    pg.line("f", [(x, y + 6.0 * len(rows)), (x + w, y + 6.0 * len(rows))])


def spring_lines(d, D, Na, L):
    """the spring as it stands, closed and ground at both ends, seen from the side: its outlines with what is behind left out"""
    from ..app.assembly import coil
    v, f, _ = coil(d, D, Na, L, turns=48, around=24)
    px = 2400.0
    svg = S.picture([(v, f, False)], d=(0.0, -1.0, 0.0), px=px)
    lo, hi = v.min(0), v.max(0)
    k = px / max(hi[0] - lo[0], 1.5 * (hi[2] - lo[2]))
    return [[(lo[0] + (a - 1) / k, hi[2] - (b - 1) / k), (lo[0] + (c - 1) / k, hi[2] - (e - 1) / k)] for a, b, c, e in (map(float, m.split()) for m in re.findall(r"M([\d.]+ [\d.]+ [\d.]+ [\d.]+)", svg))]


LBF = 4.4482216152605          # N in a pound-force, exact by definition (app/units.py)


def _push(n, per=""):
    """a force as the sheet says it, or a rate where `per` is "/": in pound-forces with newtons in brackets on a sheet in inches"""
    told = f"{n:.3g} N/mm" if per else f"{S._plain(n, 1 if n < 100 else 0)} N"
    return (f"{n * 25.4 / LBF:.3g} lbf/in [{told}]" if per else f"{n / LBF:.3g} lbf [{told}]") if S._inch() else told


def spring_sheet(q, out, solid):
    """the sheet of a compression spring from its summary (spring.json): free, at its load, and shut. -> the sheet's report"""
    req = q["requirements"]
    d, D, Na, Nt = q["wire_mm"], q["mean_diameter_mm"], q["active_coils"], q["total_coils"]
    L0, Ls, F, y = q["free_length_mm"], q["solid_length_mm"], float(req["force_n"]), float(req["deflection_mm"])
    R, L1, tol = (D + d) / 2, L0 - y, float(req.get("rate_tolerance", 0.10))
    fig = S.size
    views = []
    for name, L, side in (("Free", L0, "left"), (f"Pushing {_push(F)}", L1, "left"), (f"Shut, {_push(q['force_at_solid_n'])}", Ls, "left")):
        v = _view(name, spring_lines(d, D, Na, L))
        v.axes = [(0, v.b[1], 0, v.b[3])]
        v.sizes = [("v", 0.0, L, fig(L), {"side": side})]
        views.append(v)
    views[0].sizes += [("h", -R, R, "\u00d8" + fig(2 * R), {"side": "top"})]
    z = d + (L0 - 2 * d) / Na * math.floor(Na / 2)          # where the wire stands out at the right, half way up
    views[0].notes = [(f"wire \u00d8{fig(d)}", [(R, z, 1.0, 0.0)])]
    rows = [("Wire", f"\u00d8{S.long(d)}, music wire, ASTM A228"), ("Outside diameter", f"{S.long(2 * R)}"), ("Middle of the wire", f"{S.long(D)} across"), ("Inside diameter", f"{S.long(D - d)}"),
            ("Coils that move", f"{Na:g}"), ("Coils in all", f"{Nt:g}"), ("Ends", "closed and ground flat"), ("Free length", f"{S.long(L0)}, for reference"),
            ("Rate", _push(q["rate_n_per_mm"], "/")), ("Load", f"{_push(F)} \u00b1 {100 * tol:g} % at {S.long(L1)}"), ("Shut length", f"{S.long(Ls)} at most"), ("Force when shut", _push(q["force_at_solid_n"])), ("Goes in a hole of", f"{S.long(req['max_od_mm'])}"),
            *([("Goes over a rod of", f"{S.long(req['min_id_mm'])}")] if float(req.get("min_id_mm") or 0) else []), ("Wound", "either hand")]
    meta = {"part": req.get("title") or "Compression spring", "material": "Music wire, ASTM A228", "thickness": f"{S.long(d)} wire", "quantity": "1 piece", "place": 1,
            "only": ["The length under load decides: the maker may change the free length a little to reach it. Other sizes to EN 15800 grade 2, our choice. Not shot peened."]}
    return _page(views, meta["part"], meta, rows, out, "spring", solid)


def key_sheet(q, out, solid):
    """the sheet of a parallel key and of the seats it needs in the shaft and the hub. -> the sheet's report"""
    req = q["requirements"]
    b, h, L, d, hub = q["key_width_mm"], q["key_height_mm"], q["key_length_mm"], float(req["shaft_diameter_mm"]), float(req["hub_length_mm"])
    t1, t2 = KEY_T1[b], KEY_T2[b]
    (n0, n1), (j0, j1), over = seat_tolerances(b)
    from shapely.geometry import LineString, Point, Polygon, box
    r, ro = d / 2, d / 2 + max(1.5 * h, 0.35 * d)
    fig = S.size
    side = _view("Key, from the side", _rect(0, 0, L, h))
    side.sizes = [("h", 0.0, float(L), fig(L), {"side": "bottom"}), ("v", 0.0, float(h), fig(h), {"side": "left"})]
    up = r + t2          # the seat's floor in the hub; the key itself stands on the shaft's
    shaft = Point(0, 0).buffer(r, 128) - box(-b / 2, r - t1, b / 2, r + 1)
    ring = Point(0, 0).buffer(ro, 128) - Point(0, 0).buffer(r, 128) - box(-b / 2, 0, b / 2, up)
    ring = ring if isinstance(ring, Polygon) else max(ring.geoms, key=lambda g: g.area)
    key = [[(-b / 2, r - t1), (b / 2, r - t1), (b / 2, r - t1 + h), (-b / 2, r - t1 + h), (-b / 2, r - t1)]]
    lines = [list(shaft.exterior.coords), list(ring.exterior.coords), [(-b / 2, math.sqrt(r * r - b * b / 4)), (-b / 2, up), (b / 2, up), (b / 2, math.sqrt(r * r - b * b / 4))], *key]
    sec = _view("Across the shaft and the hub", lines, section=[ring])
    step = max(d, 12.0) / 11
    cut = [shaft.intersection(LineString([(-r - 1, k + r + 1), (r + 1, k - r - 1)])) for k in np.arange(-2 * r, 2 * r, step)]
    sec.other = [(q.coords[0], q.coords[-1]) for g in cut for q in getattr(g, "geoms", [g]) if q.geom_type == "LineString" and q.length > 0.3]
    sec.axes = [(-ro, 0, ro, 0), (0, -ro, 0, ro)]
    sec.sizes = [("v", -r, r - t1, fig(d - t1), {"side": "left"}), ("v", -r, r + t2, fig(d + t2), {"side": "right"}), ("h", -r, r, "\u00d8" + fig(d), {"side": "bottom"}), ("h", -b / 2, b / 2, fig(b), {"side": "top"})]
    lim = lambda lo, hi: f"{S.limit(hi)} / {S.limit(lo)}"
    mm = S.long
    rows = [("Key", f"{b:g} x {h:g} x {L:g} mm, square ends"), ("Seat in the shaft", f"{mm(b)} wide, N9: {lim(n0, n1)}"), ("", f"{mm(t1)} deep, +{over:g} mm / 0"), ("", f"{mm(d - t1)} left below the floor"), ("", f"{mm(L)} long, flat ends"),
            ("Seat in the hub", f"{mm(b)} wide, JS9: {lim(j0, j1)}"), ("", f"{mm(t2)} deep, +{over:g} mm / 0"), ("", f"{mm(d + t2)} across bore and seat"), ("", f"right through the {mm(hub)} hub"), ("Shaft and bore", mm(d)), ("Standard", "DIN 6885-1, loose fit")]
    meta = {"part": "Shaft key and its seats", "material": req.get("key_material", "1018_cold_drawn"), "thickness": f"{b:g} x {h:g} mm key steel", "quantity": "1 key", "place": 1, "finish": None,
            "only": ["The key is 1 piece. The seats are cut in the shaft and the hub you already have. The outside of the hub is only drawn to show where it sits.", "Key height, width and length as bought. Saw and file the ends square, and break the edges of the seats 0.2 mm."]}
    return _page([side, sec], meta["part"], meta, rows, out, "key", solid)
