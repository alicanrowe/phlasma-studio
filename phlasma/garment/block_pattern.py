"""The pattern ready to cut: DXF and SVG at full size, and a PDF at full size on A4 sheets to print and tape together. All three carry the same lines.
Millimetres; layers CUT, STITCH, FOLD, GRAIN, NOTCH, TEXT. Also the sewing order and the shopping list."""
import zlib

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


def lines(p, sa, sheet, folds=()):
    """everything drawn for one piece: [(layer, polyline, closed)], [(text, place, height)]. folds = [(edge, mm inside it, how far down from its top, or None for all of it)]"""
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
    O = p.outline()
    tall = np.ptp(O[:, 1]) > 90
    words = [p.name[:1].upper() + p.name[1:], f"Cut {p.cut} in {sheet}" + (", grain along the arrow" if tall else "")] + ([f"Seam allowance {sa:g} mm, included" if sa else "No seam allowance"] if tall else [])
    at = label_at(p) if tall else np.array([O[:, 0].mean(), O[:, 1].max() - 12])
    h = (9.0, 5.5) if tall else (7.0, 5.0)
    return L, [(w, at - [0, 12.0 * i if tall else 8.0 * i], h[min(i, 1)]) for i, w in enumerate(words)]


def label_at(p):
    """where a piece's words start: right of the grain arrow where there is room, else left of the piece's middle"""
    from shapely.geometry import Polygon, box
    O, g = Polygon(p.outline()), np.array(p.grain, float)
    y = float(g[:, 1].mean())
    for dy in (0, 40, -40, 80, -80, 120, -120):
        for x in (g[0, 0] + 10, g[0, 0] - 130):
            if O.contains(box(x - 2, y + dy - 30, x + 122, y + dy + 12)):
                return np.array([x, y + dy])
    return np.array([g[0, 0] + 10, y])


def write_dxf(path, drawn, title):
    import ezdxf
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    for n, c in (("CUT", 7), ("STITCH", 5), ("FOLD", 4), ("GRAIN", 3), ("NOTCH", 1), ("TEXT", 8)):
        doc.layers.add(n, color=c)
    ms = doc.modelspace()
    for L, W, o in drawn:
        for layer, P, close in L:
            ms.add_lwpolyline((P + o).tolist(), close=close, dxfattribs={"layer": layer})
        for w, at, h in W:
            ms.add_text(w, height=h, dxfattribs={"layer": "TEXT"}).set_placement((at + o).tolist())
    ms.add_text(title, height=10, dxfattribs={"layer": "TEXT"}).set_placement((0, 25))
    doc.saveas(path)


SVG = {"CUT": 'stroke-width="1.2"', "STITCH": 'stroke-width="0.8" stroke-dasharray="6 3" stroke="#9a9a9a"', "FOLD": 'stroke-width="0.6" stroke-dasharray="1.5 2.5" stroke="#9a9a9a"', "GRAIN": 'stroke-width="0.8" stroke="#9a9a9a"', "NOTCH": 'stroke-width="1.2"'}


def write_svg(path, drawn, title, width, used):
    def d(P, close):
        return "M" + " L".join(f"{x:.2f},{-y:.2f}" for x, y in P) + (" Z" if close else "")
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width + 40:.0f}mm" height="{used + 80:.0f}mm" viewBox="-20 -50 {width + 40:.0f} {used + 80:.0f}" fill="none" stroke="#fff" font-family="DM Sans, Arial, sans-serif">',
         f'<title>{title}</title><rect x="-20" y="-50" width="{width + 40:.0f}" height="{used + 80:.0f}" fill="#000" stroke="none"/>',
         f'<text x="0" y="-22" font-size="16" fill="#fff" stroke="none">{title}</text>']
    for L, W, o in drawn:
        s += [f'<path d="{d(P + o, close)}" {SVG[layer]}/>' for layer, P, close in L]
        s += [f'<text x="{at[0] + o[0]:.1f}" y="{-at[1] - o[1]:.1f}" font-size="{1.35 * h:.1f}" fill="#fff" stroke="none">{w}</text>' for w, at, h in W]
    with open(path, "w") as fh:
        fh.write("\n".join(s) + "\n</svg>\n")


# ---- the printable file: black on white paper, drawn at full size, cut into A4 sheets
PT = 72 / 25.4
PAGE, TILE, LAP = (210.0, 297.0), (180.0, 260.0), 10.0  # mm: sheet, drawn window, overlap


def _esc(t):
    return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("latin-1", "replace").decode("latin-1")


def write_pdf(path, drawn, title, todo):
    """-> number of sheets, the cover included"""
    from shapely.geometry import LineString, Polygon, box
    allP = np.vstack([P + o for L, _, o in drawn for k, P, _ in L if k == "CUT"])
    lo, hi = allP.min(0), allP.max(0)
    sx, sy = TILE[0] - LAP, TILE[1] - LAP
    nx, ny = (max(1, int(np.ceil((hi[i] - lo[i] - LAP) / s))) for i, s in ((0, sx), (1, sy)))
    shapes = [Polygon(L[0][1] + o) for L, _, o in drawn]
    tiles = []
    for r in range(ny):
        for c in range(nx):
            x, y = lo[0] + c * sx, hi[1] - r * sy - TILE[1]
            if any(g.intersects(box(x + (LAP if c else 0), y, x + TILE[0], y + TILE[1] - (LAP if r else 0))) for g in shapes):  # what lies only in the overlap is on the sheet before
                tiles.append((r, c, x, y))
    style = {"CUT": "0.35 w [] 0 d 0 G", "STITCH": "0.25 w [4 2] 0 d 0.35 G", "FOLD": "0.2 w [1 1.6] 0 d 0.35 G", "GRAIN": "0.3 w [] 0 d 0 G", "NOTCH": "0.35 w [] 0 d 0 G"}

    def poly(P, close=False):
        return " ".join(f"{x:.2f} {y:.2f} {'l' if i else 'm'}" for i, (x, y) in enumerate(P)) + (" s" if close else " S")

    def text(x, y, h, w):
        return f"BT /F1 {h * 1.35:.2f} Tf {x:.2f} {y:.2f} Td ({_esc(w)}) Tj ET"
    mx, my = (PAGE[0] - TILE[0]) / 2, (PAGE[1] - TILE[1]) / 2
    pages = []
    # cover: how to check the scale, which sheet goes where, the sewing order
    s = [text(mx, 276, 4.6, title), text(mx, 269, 3.0, "Print every sheet at 100 %, never fit to page."), text(mx, 264, 3.0, "Measure this square first: it must be exactly 100 mm on each side."), style["CUT"], poly([[mx, 158], [mx + 100, 158], [mx + 100, 258], [mx, 258]], True), text(mx + 34, 206, 4, "100 x 100 mm")]
    k = min(70.0 / (nx * sx + LAP), 95.0 / (ny * sy + LAP))
    ox, oy = mx + 108, 258.0
    s += ["0.15 w [] 0 d 0.5 G"] + [poly(np.array([[x, y], [x + TILE[0], y], [x + TILE[0], y + TILE[1]], [x, y + TILE[1]]]) * k + [ox - lo[0] * k, oy - hi[1] * k], True) for _, _, x, y in tiles]
    s += [style["CUT"]] + [poly((L[0][1] + o) * k + [ox - lo[0] * k, oy - hi[1] * k], True) for L, _, o in drawn]
    s += [text(ox + (x - lo[0] + 20) * k, oy + (y - hi[1] + 20) * k, 2.2, f"{chr(65 + r)}{c + 1}") for r, c, x, y in tiles]
    y = 148.0
    s.append(text(mx, y, 4.2, "Order of work"))
    for i, t in enumerate(todo):
        row, rows = "", []
        for w in f"{i + 1}. {t}".split():
            if len(row) + len(w) > 112:
                rows.append(row), (row := "   ")
            row += (" " if row.strip() else "") + w
        for w in rows + [row]:
            y -= 5.2
            s.append(text(mx, y, 2.7, w))
        y -= 1.2
    pages.append(s)
    for r, c, x, y in tiles:
        o = np.array([mx - x, my - y])
        win = box(x - 1, y - 1, x + TILE[0] + 1, y + TILE[1] + 1)
        s = [f"q {mx:.2f} {my:.2f} {TILE[0]:.2f} {TILE[1]:.2f} re W n"]
        for L, W, d in drawn:
            for layer, P, close in L:
                Q = P + d
                Q = np.vstack([Q, Q[:1]]) if close else Q
                if LineString(Q).intersects(win):
                    s += [style[layer], poly(Q + o)]
            s += [text(*(at + d + o), h, w) for w, at, h in W if win.intersects(box(*(at + d - [0, 5]), *(at + d + [150, 12])))]
        s += ["Q", "0.12 w [] 0 d 0.6 G", poly([[mx, my], [mx + TILE[0], my], [mx + TILE[0], my + TILE[1]], [mx, my + TILE[1]]], True)]
        for a in (mx + LAP / 2, mx + TILE[0] - LAP / 2):  # crosses in the middle of the overlap: lay one sheet's on the next one's
            for b in (my + LAP / 2, my + TILE[1] - LAP / 2):
                s += [poly([[a - 3, b], [a + 3, b]]), poly([[a, b - 3], [a, b + 3]])]
        s.append(text(mx, my - 6, 3.2, f"Sheet {chr(65 + r)}{c + 1}. Lay its crosses on the next sheet's crosses."))
        pages.append(s)
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", None, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    kids = []
    for s in pages:
        z = zlib.compress((f"{PT:.6f} 0 0 {PT:.6f} 0 0 cm\n" + "\n".join(s)).encode("latin-1"))
        objs.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(z) + z + b"\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE[0] * PT:.2f} {PAGE[1] * PT:.2f}] /Resources << /Font << /F1 3 0 R >> >> /Contents {len(objs)} 0 R >>".encode())
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    out, at = bytearray(b"%PDF-1.4\n"), []
    for i, b in enumerate(objs):
        at.append(len(out))
        out += b"%d 0 obj\n" % (i + 1) + b + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % a for a in at) + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
    with open(path, "wb") as fh:
        fh.write(out)
    return len(pages)


# ---- words for the person who makes it
def order(verb, pieces, sa, leather, zip_mm, setback):
    """-> [sentence]: what is left to do, in the order it is done"""
    dart = any("dart_f" in p.edges for p in pieces)
    hold = "Hold the edges with clips, not pins: a pin leaves a hole in leather." if leather else "Pin the edges together at the notches."
    press = "glue the allowances open and tap them flat" if leather else "press the allowances open"
    edge = f"turn {sa:g} mm to the inside and topstitch it 6 mm from the fold" if sa else "leave it raw, or bind it: this pattern has no allowance to turn"
    cut = f"Cut the pieces ({', '.join(f'{p.name} x{p.cut}' for p in pieces)}) with the grain arrow along the {'backbone of the hide' if leather else 'length of the cloth'}, and mark every notch{' and both dart tips' if dart else ''}."
    sew = ["Cut and sew a trial in cheap cloth first. Nothing here has been sewn yet, only simulated.", cut, hold]
    if verb == "vest":
        sew += ([f"Close the two front darts from the hem up to the tip, then {'glue' if leather else 'press'} each fold toward the side."] if dart else [])
        sew += [f"Sew the shoulder seams, then {press}.", f"Sew the side seams, matching the waist notches, then {press}.", "Topstitch both sides of each seam, 3 mm from it.",
                f"Neckline and armholes: {edge}." + (" Snip the curves first." if sa else ""), f"Hem: {edge}.",
                f"Fold each front edge back {setback:g} mm past the stitch line so the teeth show, lay the zip ({zip_mm:.0f} mm, separating) under it and stitch 7 mm from the middle."]
    else:
        sew += [f"Sew the two side seams, matching the notches, then {press}.", f"Sew the centre back from the hem up to the zip notch, {zip_mm:.0f} mm below the top of the waistband.",
                "Join the skirt to the outer waistband, matching the quarter notches.", f"Fold both back edges {setback:g} mm past the stitch line, lay the zip under them and stitch 7 mm from the middle.",
                "Sew the second waistband to the first along the top, turn it inside and stitch it down.", f"Hem: {edge}. Let the skirt hang for a day first if it is cloth."]
    return sew


def shopping(verb, pieces, sa, width, used, leather, label, colour, area, zip_mm, seams_mm, t_mm):
    """-> [{name, qty, spec, note}]"""
    up = (lambda v, s: float(np.ceil(v / s - 1e-9) * s))
    m2 = up(area * 1.3, 0.1)
    sheet = {"name": f"{colour.capitalize()} garment leather", "qty": 1, "spec": f"{t_mm:g} mm thick, {m2:.1f} m² ({m2 * 10.7639:.0f} sq ft)", "note": f"The pieces are {area:.2f} m²; the other 30 % is for holes and edges (ours). Check that each piece fits the hide before buying."} if leather else \
            {"name": f"{colour.capitalize()} cotton twill", "qty": 1, "spec": f"8 oz, {up(used + 50, 100) / 1000:.1f} m off a roll {width:g} mm wide", "note": "Length of the layout in the cut file. Wash it first: the pattern has nothing added for shrinkage."}
    thread = up(seams_mm * 3 / 1000, 10)
    return [sheet, {"name": "Separating metal zip" if verb == "vest" else "Closed-end metal zip", "qty": 1, "spec": f"5 mm teeth, {zip_mm:.0f} mm long", "note": "Buy the next length up and shorten it at the top."},
            {"name": "Polyester thread", "qty": 1, "spec": f"{'heavy, Tex 70' if leather else 'all-purpose, Tex 30'}, at least {thread:.0f} m", "note": "Three times the length of every stitch line (ours)."},
            {"name": "Leather needle" if leather else "Universal needle", "qty": 1, "spec": "size 90/14" + (", wedge point" if leather else ""), "note": ""},
            {"name": "Lining", "qty": 1, "spec": f"light woven lining, about {up(area * 1.3, 0.1):.1f} m²", "note": f"Only if you want it lined: the {verb} here is drawn and simulated without one."}]
