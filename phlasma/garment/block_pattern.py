"""The pattern ready to cut: DXF and SVG at full size. The sheets to print are in block_print.py; all of them carry the same lines.
Millimetres; layers CUT, STITCH, FOLD, GRAIN, NOTCH, TEXT. Two edges sewn to each other carry the same letter. Also the sewing order and the shopping list."""
import html
import re

import numpy as np

from . import draft


def notch(p, edge, f, size=5.0):
    """a tick across the allowance at fraction f of an edge"""
    P = p.line(edge)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    s = np.clip(np.array([f * d[-1] - 1, f * d[-1], f * d[-1] + 1]), 0, d[-1])
    q = np.c_[np.interp(s, d, P[:, 0]), np.interp(s, d, P[:, 1])]
    t = (q[2] - q[0]) / max(np.linalg.norm(q[2] - q[0]), 1e-9)
    return q[1], q[1] + np.array([t[1], -t[0]]) * size  # outline is anticlockwise: right of travel is outside


def layout(pieces, sa, width):
    """a plain shelf layout on the hide or cloth width, for the drawing and the cut file (not a nest); a piece cut twice is there twice
    -> ([(piece, dx, dy)], used length)"""
    gap, x, y, shelf, out = 15.0, 0.0, 0.0, 0.0, []
    for p in sorted((p for p in pieces for _ in range(p.cut)), key=lambda p: -np.ptp(p.cut_line(sa)[:, 1])):
        C = p.cut_line(sa)
        w, h = np.ptp(C, axis=0)
        if x > 0 and x + w > width:
            x, y, shelf = 0.0, y + shelf + gap, 0.0
        out.append((p, x - C[:, 0].min(), -y - C[:, 1].max()))
        x, shelf = x + w + gap, max(shelf, h)
    return out, y + shelf


def sewn(p, edges, folds=()):
    """the same letters and lengths for the window's pattern view: [{text, at, turn}], the edges that are sewn to another piece and the centre back. A band is too low for its words to sit
    along its edge: they go in the middle of it"""
    low, high = p.outline()[:, 1].min(), p.outline()[:, 1].max()
    band, mid = high - low <= 90, (low + high) / 2
    out = []
    for e, a, b, t in edges:
        t = re.sub(r"^Centre back.*, ", "Centre back ", t)
        if t[1:2] == " " or t.startswith(("Zip", "Centre back")):
            if t.startswith("Centre back"):          # below the notch where the zip ends, not across it
                cuts = sorted({a, b, *(f for n, f in p.notches if n == e and a < f < b)})
                a, b = max(zip(cuts, cuts[1:]), key=lambda q: q[1] - q[0])
            c, r = along(p, e, a, b, 11.0, SMALL)
            out.append({"text": t, "at": np.round([c[0], mid] if band else c, 1).tolist(), "turn": 0.0 if band else round(float(r), 1)})
    return out


PLAIN = {"hem_f": "Hem", "hem_s": "Hem", "armhole_l": "Armhole", "armhole_r": "Armhole", "top": "Top edge", "neck": "Neckline"}          # an edge that is sewn to nothing


def _inches(mm, part):
    """the nearest 1/part of an inch, as a tape reads it: "7 5/8 in\""""
    from math import gcd
    n = max(1, round(mm / 25.4 * part))
    k, r = divmod(n, part)
    g = gcd(r, part)
    return f"{k} {r // g}/{part // g} in" if r and k else f"{r // g}/{part // g} in" if r else f"{k} in"


def cm(mm, unit="cm"):
    """a length on the pattern: centimetres, or inches to the nearest eighth when the sizes were given in inches"""
    return _inches(mm, 8) if unit == "in" else f"{mm / 10:.1f} cm"


def small(mm, unit="cm"):
    """a seam allowance or the like: millimetres, or inches to the nearest sixteenth"""
    return _inches(mm, 16) if unit == "in" else f"{mm:g} mm"


class Words(tuple):
    """(text, place, height, angle) written along an edge. `spots` = every (place, angle) along that edge it could stand at as well, nearest to the middle first: paper is printed in
    sheets, and no word is cut in two by a join"""
    spots = ()


class Name(str):
    """words set in the type for names (Space Grotesk); everything else is DM Sans, as in the window and on the drawings"""


def wide(text, h):
    """mm: how long a line is with figures about h tall (type size 1.35 h)"""
    from ..cad.sheet import width
    return width(text, 1.35 * h, isinstance(text, Name))


def marks(pieces, seams, unit="cm"):
    """what to write along each edge, so that the pieces can be measured and matched: a letter that its partner carries too, and the length of the stitch line
    -> ({piece name: [(edge, from, to, text)]}, [(letter, piece, piece, mm)])"""
    out, key, used = {p.name: [] for p in pieces}, [], {p.name: set() for p in pieces}
    for s in seams:
        a, b = pieces[s["a"]], pieces[s["b"]]
        (a0, a1), (b0, b1) = sorted((s["a0"], s["a1"])), sorted((s["b0"], s["b1"]))
        ea, eb = a.edges[s["la"]], b.edges[s["lb"]]
        used[a.name].add(ea), used[b.name].add(eb)
        if s["kind"] == "dart":
            out[a.name].append((ea, a0, a1, "Dart"))
            continue
        mm = draft.length(a.line(ea)) * (a1 - a0)
        tag = "Zip" if s["kind"] == "zip" else chr(65 + len(key))
        if tag != "Zip":
            key.append((tag, a.name, b.name, mm))
        elif a is b:          # the two ends of a band: too short to write on
            continue
        if ea == "back":          # a skirt's zip ends at the notch; the seam goes on
            tag = "Centre back, zip above the notch,"
        out[a.name].append((ea, a0, a1, f"{tag} {cm(mm, unit)}"))
        other = draft.length(b.line(eb)) * (b1 - b0)
        out[b.name].append((eb, b0, b1, f"{tag} {cm(mm if abs(other - mm) < 0.5 else other, unit)}"))          # one seam, one figure: 197.49 and 197.51 are not 19.7 and 19.8
    for p in pieces:
        for e in p.edges:
            if e not in used[p.name] and draft.length(p.line(e)) > 60:
                out[p.name].append((e, 0.0, 1.0, f"{PLAIN.get(e, e.replace('_', ' ').capitalize())} {cm(draft.length(p.line(e)), unit)}"))
    return out, key


def along(p, e, a, b, off, h):
    """where words sit that run along the middle of a stretch of an edge, inside it -> (their centre, angle that never reads upside down)"""
    P = p.line(e)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    m, r = (a + b) / 2 * d[-1], min(20.0, (b - a) * d[-1] / 2)
    q = np.array([[np.interp(x, d, P[:, k]) for k in (0, 1)] for x in (m - r, m, m + r)])
    t = (q[2] - q[0]) / max(np.linalg.norm(q[2] - q[0]), 1e-9)
    n = np.array([-t[1], t[0]])          # anticlockwise: left of travel is inside
    ang = (np.degrees(np.arctan2(t[1], t[0])) + 89.9) % 180 - 89.9
    bow = max(0.0, max(float(np.dot(c - q[1], n)) for c in (q[0], q[2])))          # an edge that curves in over the words pushes them off
    return q[1] + n * (off + bow + h / 2), ang


def lines(p, sa, sheet, folds=(), edges=(), unit="cm"):
    """everything drawn for one piece: [(layer, polyline, closed)], [(text, place, height, None or the angle of words centred there)]. edges = this piece's own from marks(). folds = [(edge, mm inside it, how far down from its top, or None for all of it)]"""
    L = [("CUT", p.cut_line(sa), True), ("STITCH", p.outline(), True)]
    for e, d, upto in folds:
        if e in p.edges:
            Q = draft.resample(p.line(e), 2.0)
            if upto is not None:
                Q = Q[np.linalg.norm(Q - Q[np.argmax(Q[:, 1])], axis=1) <= upto]
            t = np.gradient(Q, axis=0)
            t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
            L.append(("FOLD", Q + np.c_[-t[:, 1], t[:, 0]] * d, False))
    g = np.array(p.grain, float)
    u = (g[1] - g[0]) / np.linalg.norm(g[1] - g[0])
    s = np.array([-u[1], u[0]])
    L.append(("GRAIN", g, False))
    for e, k in ((g[0], 1), (g[1], -1)):
        L.append(("GRAIN", np.array([e + k * 9 * u + 4 * s, e, e + k * 9 * u - 4 * s]), False))
    for e, f in p.notches:
        L.append(("NOTCH", np.array(notch(p, e, f, max(sa, 4.0))), False))
    if "dart_f" in p.edges:  # the tip of the dart, to be pricked through
        c = p.line("dart_f")[-1] if p.line("dart_f")[-1][1] > p.line("dart_f")[0][1] else p.line("dart_f")[0]
        L += [("NOTCH", c + np.array([[-4.0, 0], [4, 0]]), False), ("NOTCH", c + np.array([[0, -4.0], [0, 4]]), False)]
    w, tall = np.ptp(p.cut_line(sa), axis=0), np.ptp(p.outline()[:, 1]) > 90
    name, size = p.name[:1].upper() + p.name[1:], f"{_bare(w[0], unit)} x {cm(w[1], unit)} as cut"
    name = Name(name)
    words = [name, f"Cut {p.cut} in {sheet}, grain along the arrow", f"Seam allowance {small(sa, unit)}, included" if sa else "No seam allowance", size] if tall else [name, f"Cut {p.cut} in {sheet}, {size}"]
    at, step = label_at(p), 11.0 if tall else 8.0
    W = [(t, at - [0, step * i], HEAD if not i else SMALL, None) for i, t in enumerate(words)]
    for e, a, b, t in edges:
        off, run = 3.0 + max([d for f, d, _ in folds if f == e], default=0.0), draft.length(p.line(e)) * (b - a)
        reach = max(0.0, (run - wide(t, SMALL)) / 2 / run - 0.01) * (b - a)          # how far it can move from the middle and still be on its own stretch
        spots = [along(p, e, a + k, b + k, off, SMALL) for k in (reach * q for q in (0, .15, -.15, .3, -.3, .45, -.45, .6, -.6, .8, -.8, 1, -1))]
        w = Words((t, spots[0][0], SMALL, spots[0][1]))
        w.spots = spots
        W.append(w)
    return L, W


def _bare(mm, unit):
    return cm(mm, unit).rsplit(" ", 1)[0]


HEAD, SMALL = 8.0, 5.0          # mm: a piece's name, and everything else that is written on it


def label_at(p):
    """where a piece's words start: one distance below the top of every tall piece, right of the grain arrow where there is room, else left of it"""
    from shapely.geometry import Polygon, box
    O, g = Polygon(p.outline()), np.array(p.grain, float)
    lo, hi = p.outline().min(0), p.outline().max(0)
    if hi[1] - lo[1] <= 90:
        return np.array([lo[0] + 0.06 * (hi[0] - lo[0]), (lo[1] + hi[1]) / 2 + 3])
    y = hi[1] - min(300.0, 0.5 * (hi[1] - lo[1]))
    for dy in (0, 40, -40, 80, -80, 120, -120):
        for x in (g[0, 0] + 10, g[0, 0] - 130):
            if O.contains(box(x - 2, y + dy - 38, x + 122, y + dy + 12)):
                return np.array([x, y + dy])
    return np.array([g[0, 0] + 10, y])


def write_dxf(path, drawn, title):
    import ezdxf
    from ezdxf.enums import TextEntityAlignment
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    for n, c in (("CUT", 7), ("STITCH", 5), ("FOLD", 4), ("GRAIN", 3), ("NOTCH", 1), ("TEXT", 8)):
        doc.layers.add(n, color=c)
    ms = doc.modelspace()
    for L, W, o in drawn:
        for layer, P, close in L:
            ms.add_lwpolyline((P + o).tolist(), close=close, dxfattribs={"layer": layer})
        for w, at, h, turn in W:
            ms.add_text(w, height=h, rotation=turn or 0, dxfattribs={"layer": "TEXT"}).set_placement((at + o).tolist(), align=TextEntityAlignment.LEFT if turn is None else TextEntityAlignment.MIDDLE_CENTER)
    ms.add_text(title, height=10, dxfattribs={"layer": "TEXT"}).set_placement((0, 25))
    doc.saveas(path)


SVG = {"CUT": 'stroke-width="1"', "STITCH": 'stroke-width="0.6" stroke-dasharray="6 3" stroke="#555"', "FOLD": 'stroke-width="0.5" stroke-dasharray="1.5 2.5" stroke="#555"', "GRAIN": 'stroke-width="0.6"', "NOTCH": 'stroke-width="1"'}


NAMED = 'font-family="Space Grotesk, DM Sans, sans-serif" font-weight="600"'


def type_():
    from ..cad.sheet import font_css
    return font_css()


def write_svg(path, drawn, title, width, used):
    """black on nothing, so that it prints on white paper and a cutter finds no background to cut; a browser paints the page white. One group for each layer"""
    def d(P, close):
        return "M" + " L".join(f"{x:.2f},{-y:.2f}" for x, y in P) + (" Z" if close else "")
    w, h = np.vstack([P + o for L, _, o in drawn for k, P, _ in L if k == "CUT"]).max(0)[0] + 40, used + 80
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}mm" height="{h:.0f}mm" viewBox="-20 -50 {w:.0f} {h:.0f}" fill="none" stroke="#000" font-family="DM Sans, Arial, sans-serif" style="background:#fff">', f"<style>{type_()}</style>", f"<title>{html.escape(title)}</title>"]
    for layer, look in SVG.items():
        s += [f'<g id="{layer}" {look}>', *(f'<path d="{d(P + o, close)}"/>' for L, _, o in drawn for k, P, close in L if k == layer), "</g>"]
    s += ['<g id="TEXT" fill="#000" stroke="none">', f'<text x="0" y="-22" font-size="12" {NAMED}>{html.escape(title)}</text>']
    for _, W, o in drawn:
        for t, at, size, turn in W:
            x, y = at[0] + o[0], -at[1] - o[1]
            s.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{1.35 * size:.2f}"' + (" " + NAMED if isinstance(t, Name) else "") + ("" if turn is None else f' text-anchor="middle" dy="0.35em" transform="rotate({-turn:.1f} {x:.1f} {y:.1f})"') + f">{html.escape(t)}</text>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(s) + "\n</g>\n</svg>\n")


# ---- words for the person who makes it
def order(verb, pieces, sa, leather, zip_mm, setback, unit="cm"):
    """-> [sentence]: what is left to do, in the order it is done"""
    dart, mm = any("dart_f" in p.edges for p in pieces), lambda v: small(v, unit)
    zip_long = cm(zip_mm, unit) if unit == "in" else f"{zip_mm:.0f} mm"
    hold = "Hold the edges with clips, not pins: a pin leaves a hole in leather." if leather else "Pin the edges together at the notches."
    press = "glue the allowances open and tap them flat" if leather else "press the allowances open"
    edge = f"turn {mm(sa)} to the inside and topstitch it {mm(6)} from the fold" if sa else "leave it raw, or bind it: this pattern has no allowance to turn"
    cut = f"Cut the pieces ({', '.join(f'{p.name} x{p.cut}' for p in pieces)}) with the grain arrow along the {'backbone of the hide' if leather else 'length of the cloth'}, and mark every notch{' and both dart tips' if dart else ''}."
    sew = ["Cut and sew a trial in cheap cloth first. Nothing here has been sewn yet, only simulated.", cut, hold]
    if verb == "vest":
        sew += ([f"Close the two front darts from the hem up to the tip, then {'glue' if leather else 'press'} each fold toward the side."] if dart else [])
        sew += [f"Sew the shoulder seams, then {press}.", f"Sew the side seams, matching the waist notches, then {press}.", f"Topstitch both sides of each seam, {mm(3)} from it.",
                f"Neckline and armholes: {edge}." + (" Snip the curves first." if sa else ""), f"Hem: {edge}.",
                f"Fold each front edge back {mm(setback)} past the stitch line so the teeth show, lay the zip ({zip_long}, separating) under it and stitch {mm(7)} from the middle."]
    else:
        sew += [f"Sew the two side seams, matching the notches, then {press}.", f"Sew the centre back from the hem up to the zip notch, {zip_long} below the top of the waistband.",
                "Join the skirt to the outer waistband, matching the quarter notches.", f"Fold both back edges {mm(setback)} past the stitch line, lay the zip under them and stitch {mm(7)} from the middle.",
                "Sew the second waistband to the first along the top, turn it inside and stitch it down.", f"Hem: {edge}. Let the skirt hang for a day first if it is cloth."]
    return sew


HIDE = (1500.0, 1800.0)          # the usable rectangle of a whole cowhide, mm: Garrett Leather, as in block.HIDE_LENGTH


def hides(width, used, unit="cm"):
    """how many hides the layout in the cut file takes, in words: each typical whole cowhide gives HIDE. A count by the length used, so a layout longer than one hide has to be split by hand -> (how many, why)"""
    n = max(1, int(np.ceil(used / HIDE[1] - 1e-9)))
    per = f"{_bare(HIDE[0], unit)} x {cm(HIDE[1], unit)}"
    return ("1 whole cowhide" if n == 1 else f"{n} whole cowhides"), f"Laid out as in the cut file, the pieces take {_bare(width, unit)} x {cm(used, unit)}, and a typical whole cowhide gives {per}" + ("." if n == 1 else ", so share the pieces out between the hides.")


def shopping(verb, pieces, sa, width, used, leather, label, colour, area, zip_mm, seams_mm, t_mm, unit="cm"):
    """-> [{name, qty, spec, note}]"""
    up = (lambda v, s: float(np.ceil(v / s - 1e-9) * s))
    m2, inch = up(area * 1.3, 0.1), unit == "in"
    laid = up(width * used / 1e6, 0.1)          # what the layout in the cut file covers, its gaps included: that much leather has to be there, however small the pieces are
    size = lambda a: f"{a * 10.7639:.0f} sq ft" if inch else f"{a:.1f} m²"  # noqa: E731
    roll = _inches(up((used + 50) / 914.4, 0.125) * 25.4, 8).removesuffix(" in")          # yards, to the next eighth
    sheet = {"name": f"{colour.capitalize()} garment leather", "qty": 1, "spec": f"{t_mm:g} mm thick, {hides(width, used, unit)[0]}, at least " + (f"{size(laid)}" if inch else f"{laid:.1f} m² ({laid * 10.7639:.0f} sq ft)"), "note": f"The pieces are {f'{area * 10.7639:.1f} sq ft' if inch else f'{area:.2f} m²'}; the rest is between and round them. {hides(width, used, unit)[1]} Check that each piece fits the hide before buying."} if leather else \
            {"name": f"{colour.capitalize()} cotton twill", "qty": 1, "spec": f"8 oz, {roll} yd off a roll {_inches(width, 8)} wide" if inch else f"8 oz, {up(used + 50, 100) / 1000:.1f} m off a roll {width:g} mm wide", "note": "Length of the layout in the cut file. Wash it first: the pattern has nothing added for shrinkage."}
    thread = up(seams_mm * 3 / 1000, 10)
    return [sheet, {"name": "Separating metal zip" if verb == "vest" else "Closed-end metal zip", "qty": 1, "spec": f"5 mm teeth, {cm(zip_mm, unit) if inch else f'{zip_mm:.0f} mm'} long", "note": "Buy the next length up and shorten it at the top."},
            {"name": "Polyester thread", "qty": 1, "spec": f"{'heavy, Tex 70' if leather else 'all-purpose, Tex 30'}, at least " + (f"{up(thread / 0.9144, 10):.0f} yd" if inch else f"{thread:.0f} m"), "note": "Three times the length of every stitch line (ours)."},
            {"name": "Leather needle" if leather else "Universal needle", "qty": 1, "spec": "size 90/14" + (", wedge point" if leather else ""), "note": ""},
            {"name": "Lining", "qty": 1, "spec": f"light woven lining, about {size(m2)}", "note": f"Only if you want it lined: the {verb} here is drawn and simulated without one."}]
