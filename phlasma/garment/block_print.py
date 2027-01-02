"""The pattern on paper, black on white and at full size: pattern.pdf on home sheets to tape together (A4, or letter when the sizes were given in inches), the same on the other of the two (pattern-letter.pdf or pattern-a4.pdf) and pattern-large.pdf for a
copy shop's wide printer (A0, or 36 x 48 in). On paper a piece may be turned any way: the grain is on the arrow, not on the sheet. No words run across a join.

Lengths in mm. ISO 216: A4 is 210 x 297, A0 841 x 1189. ANSI/ASME Y14.1: letter is 8.5 x 11 in; 36 x 48 in is architectural size E."""
import re
import zlib

import numpy as np

from . import block_pattern as BP

PT, LAP, CELL = 72 / 25.4, 10.0, 10.0          # points in a mm; how far two sheets overlap; the squares a layout is worked out in
PAPER = {"cm": {"name": "A4", "page": (210.0, 297.0), "tile": (200.0, 270.0), "large": "A0", "roll": (841.0, 1189.0)},
         "in": {"name": "letter", "page": (215.9, 279.4), "tile": (200.0, 260.0), "large": "36 \u00d7 48 in", "roll": (914.4, 1219.2)}}          # tile = what is drawn of a sheet: 5 mm or more is left white at every edge, for the printer's grip (ours)
FOOT = 14.0          # mm of white under the drawing, for the sheet's own line
TRIES = 40          # layouts tried. Always the same ones, so a pattern comes out the same each time
WIDEST = 1066.8          # the wide roll for these printers, 42 in
TURNS = (0, 90, 180, 270)


def turn(P, a):
    c, s = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[a]
    return np.asarray(P, float) @ np.array([[c, s], [-s, c]])


def _mask(g, cell=CELL):
    """the squares a shape touches, top row first"""
    import shapely
    x0, y0, x1, y1 = g.bounds
    X, Y = np.meshgrid(x0 + cell * np.arange(int((x1 - x0) // cell) + 1), y1 - cell * np.arange(int((y1 - y0) // cell) + 1))
    return shapely.intersects(g, shapely.box(X, Y - cell, X + cell, Y))


def _turned(shapes):
    import shapely.affinity
    return [{a: shapely.affinity.rotate(g, a, origin=(0, 0)) for a in TURNS} for g in shapes]


def _under(full, m):
    """squares of `full` under the mask, for every place it could have"""
    from scipy.signal import fftconvolve
    return fftconvolve(full.astype(np.float32), m[::-1, ::-1].astype(np.float32), "valid")


def _clear(full, m):
    """for every place the mask could have: is nothing under it?"""
    return _under(full, m) < 0.5


def _orders(shapes, n):
    """largest first, then the same shaken"""
    rng, size = np.random.default_rng(7), np.array([g.area for g in shapes])
    for k in range(n):
        yield sorted(range(len(shapes)), key=lambda i: -size[i]) if not k else np.argsort(-size * np.exp(rng.normal(0, 0.5, len(size)))).tolist(), rng.uniform(0.0, 1.0, 3)


def _hits(m, nx, ny):
    """squares of the mask on each sheet, for every way it can lie across the joins: (ny, rows, nx, columns). The first row and column of a sheet are on the sheet before too, so they don't count"""
    h, w = m.shape
    S = np.pad(np.cumsum(np.cumsum(m, 0), 1), ((1, 0), (1, 0)))
    ky, kx = -(-(ny - 1 + h) // ny), -(-(nx - 1 + w) // nx)

    def edges(n, k, size):
        a = np.arange(k)[None] * n - np.arange(n)[:, None]
        return np.clip(a + 1, 0, size), np.clip(a + n, 0, size)
    (y0, y1), (x0, x1) = edges(ny, ky, h), edges(nx, kx, w)
    return S[y1[:, :, None, None], x1[None, None]] - S[y0[:, :, None, None], x1[None, None]] - S[y1[:, :, None, None], x0[None, None]] + S[y0[:, :, None, None], x0[None, None]]


def nest(shapes, tile, tries=TRIES):
    """how to lay the pieces out on home sheets: each goes, turned if that helps, where it adds the fewest sheets; of many orders the one that takes the fewest is kept
    shapes = polygons, mm -> ([(angle, dx, dy)], [(row, column, x, y)]) with x, y the lower left corner of each sheet's window. A point p lands at turn(p, angle) + (dx, dy)"""
    import shapely
    import shapely.affinity
    C, nx, ny = CELL, int(round((tile[0] - LAP) / CELL)), int(round((tile[1] - LAP) / CELL))
    spun = _turned([g.buffer(2.0) for g in shapes])          # 2 mm of air round each
    masks = [{a: _mask(g) for a, g in s.items()} for s in spun]
    hits = [{a: _hits(m, nx, ny) for a, m in s.items()} for s in masks]
    R = max(-(-max(m.shape) // n) for s in masks for m in s.values() for n in (nx, ny)) + 1
    Q = max(R, int(np.ceil(2.2 * sum(s[0].sum() for s in masks) / (nx * ny) / R)) + 1)
    found = []
    for order, bias in _orders(shapes, tries):
        full, used, place = np.zeros((R * ny, Q * nx), bool), np.zeros((R, Q), bool), [None] * len(shapes)
        for k in order:
            best = None
            near = np.pad(full, 1)
            near = (near[1:-1, 1:-1] | near[:-2, 1:-1] | near[2:, 1:-1] | near[1:-1, :-2] | near[1:-1, 2:]) & ~full
            for a in TURNS:
                m, H = masks[k][a], hits[k][a]
                ok = _clear(full, m)
                ky, kx = H.shape[1], H.shape[3]
                free = np.pad(~used, ((0, ky), (0, kx)), constant_values=True)
                F = np.lib.stride_tricks.sliding_window_view(free, (ky, kx))[:R, :Q].reshape(R * Q, ky * kx)
                new = ((H > 0).transpose(0, 2, 1, 3).reshape(ny * nx, ky * kx).astype(np.float32) @ F.T.astype(np.float32)).reshape(ny, nx, R, Q).transpose(2, 0, 3, 1).reshape(R * ny, Q * nx)[:ok.shape[0], :ok.shape[1]]
                y, x = np.ogrid[:ok.shape[0], :ok.shape[1]]
                touch = _under(near, m) / m.sum() ** 0.5
                score = np.where(ok, new - 0.10 * bias[0] * touch + 0.004 * bias[1] * (x + m.shape[1]) + 0.004 * bias[2] * (y + m.shape[0]), np.inf)
                i = int(np.argmin(score))
                if best is None or score.flat[i] < best[0]:
                    best = (score.flat[i], a, *divmod(i, ok.shape[1]))
            if not np.isfinite(best[0]):
                break
            _, a, y, x = best
            m, H = masks[k][a], hits[k][a][y % ny, :, x % nx]
            full[y:y + m.shape[0], x:x + m.shape[1]] |= m
            r, c = y // ny, x // nx
            for i, j in np.argwhere(H > 0):
                used[r + i, c + j] = True
            b = spun[k][a].bounds
            place[k] = (a, x * C - b[0], -y * C - b[3])
        else:
            found.append((int(used.sum()), len(found), place))
    best = None
    for _, _, place in sorted(found)[:4]:          # the squares say nearly how many; these are counted exactly
        laid = shapely.union_all([shapely.affinity.translate(shapely.affinity.rotate(g, a, origin=(0, 0)), x, y) for g, (a, x, y) in zip(shapes, place)])
        see = {(r, c): shapely.box(c * nx * C, -r * ny * C - tile[1], c * nx * C + tile[0], -r * ny * C) for r in range(-1, R + 1) for c in range(-1, Q + 1)}
        see = {k: b for k, b in see.items() if laid.intersects(b)}
        for k in sorted(see, key=lambda k: laid.intersection(see[k]).area):          # a sheet goes only when the others show all that is on it
            if laid.intersection(see[k]).difference(shapely.union_all([b for q, b in see.items() if q != k])).is_empty:
                del see[k]
        if best is None or len(see) < len(best[1]):
            best = place, see
    place, see = best
    r0, c0 = (min(k[i] for k in see) for i in (0, 1))
    return place, [(r - r0, c - c0, *see[r, c].bounds[:2]) for r, c in sorted(see)]


def pack(shapes, page, tries=TRIES):
    """the pieces on as few large sheets as they need: -> ([(sheet, angle, dx, dy)], [(width, height)]), each sheet's origin its lower left corner. A piece longer than the sheet gets a longer one: these
    printers run on a roll. None when a piece is too wide for any of them"""
    edge, C = 15.0, CELL
    spun = _turned([g.buffer(4.0) for g in shapes])
    masks = [{a: _mask(g) for a, g in s.items()} for s in spun]
    wide = max(min(m.shape) for s in masks for m in s.values()) * C + 2 * edge
    if wide > page[0]:
        if wide > WIDEST:
            return None
        page = WIDEST, page[1]
    W = int((page[0] - 2 * edge) // C)
    best = None
    for order, _ in _orders(shapes, tries):
        sheets, place = [], [None] * len(shapes)
        for k in order:
            for s in [*range(len(sheets)), None]:
                if s is None:
                    need = min(m.shape[0] for m in masks[k].values() if m.shape[1] <= W)
                    sheets.append(np.zeros((max(int((page[1] - 2 * edge) // C), need), W), bool))
                    s = len(sheets) - 1
                full, got = sheets[s], None
                for a in TURNS:
                    m = masks[k][a]
                    if m.shape[0] > full.shape[0] or m.shape[1] > W:
                        continue
                    at = np.argwhere(_clear(full, m))
                    if len(at):
                        y, x = at[np.argmin((at[:, 0] + m.shape[0]) * 1000 + at[:, 1])]
                        if got is None or (y + m.shape[0], x) < got[0]:
                            got = (y + m.shape[0], x), a, y, x
                if got:
                    _, a, y, x = got
                    m = masks[k][a]
                    full[y:y + m.shape[0], x:x + m.shape[1]] |= m
                    b = spun[k][a].bounds
                    place[k] = s, a, edge + x * C - b[0], -edge - y * C - b[3]
                    break
        low = sum(np.nonzero(f.any(1))[0].max() for f in sheets[-1:])
        if best is None or (len(sheets), low) < best[0]:
            best = (len(sheets), low), place, [max(page[1], f.shape[0] * C + 2 * edge) for f in sheets]
    _, place, tall = best
    return [(s, a, x, y + tall[s]) for s, a, x, y in place], [(page[0], h) for h in tall]


# ---- drawing
def _esc(t):
    return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("cp1252", "replace").decode("latin-1")


STYLE = {"CUT": "0.35 w [] 0 d 0 G", "STITCH": "0.25 w [4 2] 0 d 0.35 G", "FOLD": "0.2 w [1 1.6] 0 d 0.35 G", "GRAIN": "0.3 w [] 0 d 0 G", "NOTCH": "0.35 w [] 0 d 0 G"}


def _poly(P, close=False):
    return " ".join(f"{x:.2f} {y:.2f} {'l' if i else 'm'}" for i, (x, y) in enumerate(P)) + (" s" if close else " S")


def _text(x, y, h, w, turn=None):
    """words starting at a place, or centred on it at an angle"""
    font = "B" if isinstance(w, BP.Name) else "R"
    if turn is None:
        return f"BT /{font} {h * 1.35:.2f} Tf {x:.2f} {y:.2f} Td ({_esc(w)}) Tj ET"
    c, n, half = np.cos(np.radians(turn)), np.sin(np.radians(turn)), BP.wide(w, h) / 2
    return f"BT /{font} {h * 1.35:.2f} Tf {c:.4f} {n:.4f} {-n:.4f} {c:.4f} {x - half * c + h / 2 * n:.2f} {y - half * n - h / 2 * c:.2f} Tm ({_esc(w)}) Tj ET"


def _box(at, w, h, turn):
    """the ground that words centred at a place cover"""
    import shapely.affinity
    from shapely.geometry import box
    return shapely.affinity.rotate(box(at[0] - w / 2 - 1.5, at[1] - h / 2 - 1.5, at[0] + w / 2 + 1.5, at[1] + h / 2 + 1.5), turn, origin=(at[0], at[1]))


def _lay(L, W, a, d):
    """a piece's lines and words where it lies on the paper -> lines, its heading [(text, height)], where that was, edge words [(text, height, [(place, angle)])]"""
    d = np.asarray(d, float)
    side = lambda t: (t + a + 89.9) % 180 - 89.9  # noqa: E731
    lines = [(k, turn(P, a) + d, c) for k, P, c in L]
    head = [(w, h) for w, at, h, t in W if t is None]
    was = next((turn([at], a)[0] + d for w, at, h, t in W if t is None), None)
    edge = [(q[0], q[2], [(turn([at], a)[0] + d, side(t)) for at, t in (getattr(q, "spots", ()) or [(q[1], q[3])])]) for q in W if q[3] is not None]
    return lines, head, was, edge


def words(lines, head, was, edge, windows):
    """where everything written on one piece goes: whole inside one of the windows, on the piece, clear of its arrow, its notches and the other words -> [(text, place, height, angle)], centred"""
    from shapely import STRtree
    from shapely.geometry import LineString, Polygon
    from shapely.prepared import prep
    body = Polygon(next((P for k, P, _ in lines if k == "STITCH"), next(P for k, P, _ in lines if k == "CUT")))          # a wooden part has no stitch line
    cut = prep(Polygon(next(P for k, P, _ in lines if k == "CUT")).buffer(0.5))
    marks = [LineString(P) for k, P, c in lines if k in ("GRAIN", "NOTCH", "FOLD")]
    panes = [w.buffer(-1.0) for w in windows]
    out, taken = [], list(marks)

    def free(b):
        return any(p.contains(b) for p in panes) and not any(t.intersects(b) for t in taken)
    for w, h, spots in edge:
        size = BP.wide(w, h), h
        got = next(((at, t) for at, t in spots for b in [_box(at, *size, t)] if cut.contains(b) and free(b)), None) or next(((at, t) for at, t in spots if any(p.contains(_box(at, *size, t)) for p in panes)), None) or spots[0]
        taken.append(_box(got[0], *size, got[1]))
        out.append((w, got[0], h, got[1]))
    if not head:
        return out
    inner = prep(body.buffer(-3.0))
    x0, y0, x1, y1 = body.bounds
    grid = np.stack(np.meshgrid(np.arange(x0, x1, 7.0), np.arange(y0, y1, 7.0)), -1).reshape(-1, 2)
    tree = STRtree(taken)
    for k in (1.0, 0.8, 0.62, 0.5):          # a narrow band may need smaller type
        rows = [(w, h * k) for w, h in head]
        wide = max(BP.wide(w, h) for w, h in rows)
        pitch = [(2.3 if i == 1 else 1.9) * h if i else 0.0 for i, (_, h) in enumerate(rows)]
        tall = sum(pitch) + rows[0][1]
        goal = was + [wide / 2, -tall / 2]
        for t in (0.0, 90.0):
            for at in grid[np.argsort(np.linalg.norm(grid - goal, axis=1), kind="stable")]:
                b = _box(at, wide, tall, t)
                if any(p.contains(b) for p in panes) and inner.contains(b) and not len(tree.query(b, "intersects")):
                    c, s = np.cos(np.radians(t)), np.sin(np.radians(t))
                    y = tall / 2
                    for i, (w, h) in enumerate(rows):
                        y -= pitch[i]
                        u, v = -wide / 2 + BP.wide(w, h) / 2, y - rows[0][1] / 2
                        out.append((w, at + [u * c - v * s, u * s + v * c], h, t))
                    return out
    return out + [(w, was + [BP.wide(w, h) / 2, -i * 11.0], h, 0.0) for i, (w, h) in enumerate(head)]


def _save(path, pages):
    """pages = [(width, height, [drawing operators in mm])]"""
    from ..cad.sheet import pdf_type
    objs, kids = [b"<< /Type /Catalog /Pages 2 0 R >>", None], []
    type_ = 3 + 2 * len(pages)          # the two fonts come after the pages
    for w, h, s in pages:
        z = zlib.compress((f"{PT:.6f} 0 0 {PT:.6f} 0 0 cm\n" + "\n".join(s)).encode("latin-1"))
        objs.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(z) + z + b"\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w * PT:.2f} {h * PT:.2f}] /Resources << /Font << /R {type_} 0 R /B {type_ + 1} 0 R >> >> /Contents {len(objs)} 0 R >>".encode())
        kids.append(f"{len(objs)} 0 R")
    objs += pdf_type(type_)
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    out, at = bytearray(b"%PDF-1.4\n"), []
    for i, b in enumerate(objs):
        at.append(len(out))
        out += b"%d 0 obj\n" % (i + 1) + b + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % a for a in at) + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
    with open(path, "wb") as fh:
        fh.write(out)


def _square(x, y, unit):
    """a square to measure, its top left corner at a place"""
    a, say = (101.6, "4 \u00d7 4 in") if unit == "in" else (100.0, "100 \u00d7 100 mm")
    return [STYLE["CUT"], _poly([[x, y - a], [x + a, y - a], [x + a, y], [x, y]], True), _text(x + a / 2, y - a / 2, 4, say, 0.0)], a


def _labels(tiles, tile, cuts, k, to):
    """the sheets' names on the cover's small map, each in the clearest place of its own sheet: off every cutting line and every sheet's edge -> [(name, middle, height)]"""
    from shapely import STRtree, points
    from shapely.geometry import LineString, box
    edges = [box(x, y, x + tile[0], y + tile[1]).exterior for _, _, x, y in tiles]
    tree = STRtree([*edges, *(LineString(np.vstack([P, P[:1]])) for P in cuts)])
    out = []
    for r, c, x, y in tiles:
        name = f"{chr(65 + r)}{c + 1}"
        g = np.stack(np.meshgrid(np.linspace(x, x + tile[0], 41)[1:-1], np.linspace(y, y + tile[1], 55)[1:-1]), -1).reshape(-1, 2)
        gap = tree.query_nearest(points(g), return_distance=True, all_matches=False)[1] * k          # mm on the cover
        for h in (2.2, 1.8, 1.5, 1.2):          # a sheet full of lines gets smaller type
            ok = gap > np.hypot(BP.wide(name, h), h) / 2 + 0.4
            if ok.any():
                break
        mid = np.array([x + tile[0] / 2, y + tile[1] / 2])
        at = g[np.argmin(np.where(ok, np.linalg.norm(g - mid, axis=1), np.inf))] if ok.any() else g[np.argmax(gap)]
        out.append((name, at * k + to, h))
    return out


def _wrapped(title, h, room):
    """a title as lines of its bold face, none wider than the room, a number kept with its unit"""
    row, rows = "", []
    for w in re.sub(r"(?<=\d) (?=(?:mm|cm|in)\b)", "\u00a0", title).split(" "):
        if row and BP.wide(BP.Name(f"{row} {w}".replace("\u00a0", " ")), h) > room:
            rows.append(row), (row := "")
        row = f"{row} {w}".strip()
    return [BP.Name(t.replace("\u00a0", " ")) for t in [*rows, row]]


def write_pdf(path, drawn, title, todo, key=(), unit="cm", paper=None):
    """-> number of sheets, the cover included. key = the seams from marks(), listed on the cover; paper = the unit whose home paper it goes on, when that is not the unit it is written in"""
    from shapely.geometry import LineString, Polygon, box
    paper = PAPER[paper or unit]
    (pw, ph), tile = paper["page"], paper["tile"]
    place, tiles = nest([Polygon(L[0][1]) for L, _, _ in drawn], tile)
    windows = [box(x, y, x + tile[0], y + tile[1]) for _, _, x, y in tiles]
    laid = [_lay(L, W, a, (x, y)) for (L, W, _), (a, x, y) in zip(drawn, place)]
    lo, hi = (np.array([f(t[2] + a * tile[0] for t in tiles), f(t[3] + a * tile[1] for t in tiles)]) for f, a in ((min, 0), (max, 1)))
    pages, mx, top = [], 15.0, ph - 21.0
    # cover: how to check the scale, which sheet goes where, the sewing order
    named = _wrapped(title, 4.6, pw - 2 * mx)
    s = [_text(mx, top - 6.2 * i, 4.6, t) for i, t in enumerate(named)]
    top -= 6.2 * (len(named) - 1)
    square, side = _square(mx, top - 18, unit)
    s += [_text(mx, top - 7, 3.0, "Print every sheet at 100 %, never fit to page."), _text(mx, top - 12, 3.0, f"Measure this square first: it must be exactly {'4 in' if unit == 'in' else '100 mm'} on each side."), *square]
    ox, oy = mx + side + 8, top - 18
    k = min((pw - mx - ox) / (hi[0] - lo[0]), 95.0 / (hi[1] - lo[1]))
    to = np.array([ox - lo[0] * k, oy - hi[1] * k])
    s += ["0.15 w [] 0 d 0.5 G"] + [_poly(np.array([[x, y], [x + tile[0], y], [x + tile[0], y + tile[1]], [x, y + tile[1]]]) * k + to, True) for _, _, x, y in tiles]
    s += [STYLE["CUT"]] + [_poly(L[0][1] * k + to, True) for L, *_ in laid]
    s += [_text(*at, h, w, 0.0) for w, at, h in _labels(tiles, tile, [L[0][1] for L, *_ in laid], k, to)]
    y = top - 128.0
    s.append(_text(mx, y, 4.2, BP.Name("Order of work")))
    for i, t in enumerate(todo):
        row, rows = "", []
        for w in f"{i + 1}. {t}".split():
            if BP.wide(row + " " + w, 2.7) > pw - 2 * mx:
                rows.append(row), (row := "   ")
            row += (" " if row.strip() else "") + w
        for w in rows + [row]:
            y -= 5.2
            s.append(_text(mx, y, 2.7, w))
        y -= 1.2
    if key:
        y -= 8
        s.append(_text(mx, y, 4.2, BP.Name("Edges with the same letter are sewn together")))
        for i, (tag, a, b, mm) in enumerate(key):
            s.append(_text(mx + 92 * (i % 2), y - 6 - 5.2 * (i // 2), 2.7, f"{tag}   {a} to {b}, {BP.cm(mm, unit)}"))
    pages.append((pw, ph, s))
    mx, my = (pw - tile[0]) / 2, min(FOOT, ph - tile[1] - 5.0)
    said = [[(q, _box(q[1], BP.wide(q[0], q[2]), q[2], q[3])) for q in words(*one, windows)] for one in laid]
    for (r, c, x, y), pane in zip(tiles, windows):
        o = np.array([mx - x, my - y])
        win = pane.buffer(1.0)
        s = [f"q {mx:.2f} {my:.2f} {tile[0]:.2f} {tile[1]:.2f} re W n"]
        for (L, *_), W in zip(laid, said):
            for layer, P, close in L:
                Q = np.vstack([P, P[:1]]) if close else P
                if LineString(Q).intersects(win):
                    s += [STYLE[layer], _poly(Q + o)]
            whole = [q for q, b in W if pane.contains(b)]
            s += [_text(*(at + o), h, w, t) for w, at, h, t in whole + [q for q, b in W if pane.intersects(b) and not any(p.contains(b) for p in windows)]]
        s += ["Q", "0.12 w [] 0 d 0.6 G", _poly([[mx, my], [mx + tile[0], my], [mx + tile[0], my + tile[1]], [mx, my + tile[1]]], True)]
        for a in (mx + LAP / 2, mx + tile[0] - LAP / 2):  # crosses in the middle of the overlap: lay one sheet's on the next one's
            for b in (my + LAP / 2, my + tile[1] - LAP / 2):
                s += [_poly([[a - 3, b], [a + 3, b]]), _poly([[a, b - 3], [a, b + 3]])]
        s.append(_text(mx + 3, my - 6, 3.2, f"Sheet {chr(65 + r)}{c + 1}. Lay its crosses on the next sheet's crosses."))
        pages.append((pw, ph, s))
    _save(path, pages)
    return len(pages)


def write_large(path, drawn, title, unit="cm"):
    """the pattern whole, for a copy shop's printer -> {"paper", "sheets"}, or None when a piece is too wide for one"""
    from shapely.geometry import Polygon, box
    paper = PAPER[unit]
    got = pack([*(Polygon(L[0][1]) for L, _, _ in drawn), box(0, 0, 124, 124)], paper["roll"])          # the last one is the title and the square to measure
    if not got:
        return None
    place, sheets = got
    pages = [(w, h, []) for w, h in sheets]
    for (L, W, _), (n, a, x, y) in zip(drawn, place):
        w, h, s = pages[n]
        lines, *rest = _lay(L, W, a, (x, y))
        for layer, P, close in lines:
            s += [STYLE[layer], _poly(P, close)]
        s += [_text(*at, size, t, r) for t, at, size, r in words(lines, *rest, [box(0, 0, w, h)])]
    n, a, x, y = place[-1]
    x0, y0 = turn([[0, 0], [124, 124]], a).min(0) + [x, y]
    square, side = _square(x0 + 2, y0 + 104, unit)
    rows = _wrapped(title, 4, 106)
    pages[n][2].extend([*square, *(_text(x0 + 2, y0 + 108 + 7 * (len(rows) - 1 - i), 4, t) for i, t in enumerate(rows))])
    _save(path, pages)
    usual = all(w <= paper["roll"][0] and h <= paper["roll"][1] for w, h in sheets)
    return {"paper": paper["large"] if usual else f"a roll {BP.cm(sheets[0][0], unit)} wide", "sheets": len(pages)}
