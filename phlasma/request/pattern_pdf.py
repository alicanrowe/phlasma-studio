"""The outline of a wooden part at full size on home paper, US letter and A4, to tape together and stick on the board: the sheets and the joins are the garment pattern's (garment/block_print.py)."""
import math
import os

import numpy as np

NAMES = {"in": "pattern-letter.pdf", "cm": "pattern-a4.pdf"}


def drawn(solid, b, head):
    """[(lines, words, place)] as block_print takes them: the outline, a cross on every hole through the face, a dashed line where one runs in from an edge, and the way the grain runs"""
    from build123d import Vector
    from ..cad import blank
    face, pl = blank.outline(solid, b["axis"])
    face = max(face.faces(), key=lambda f: f.area)

    def points(w):
        out = []
        for e in w.order_edges() if hasattr(w, "order_edges") else w.edges():
            n = 1 if str(e.geom_type).endswith("LINE") else max(8, math.ceil(e.length / 1.5))
            P = [pl.to_local_coords(e.position_at(i / n)) for i in range(n + 1)]
            P = [(q.X, q.Y) for q in P]
            if out and math.dist(out[-1], P[0]) > math.dist(out[-1], P[-1]):
                P = P[::-1]
            elif not out:
                first = P
            if len(out) == len(first) and out == first and math.dist(out[-1], P[0]) > 0.01:          # the very first edge was taken the wrong way round
                out = out[::-1]
                if math.dist(out[-1], P[0]) > math.dist(out[-1], P[-1]):
                    P = P[::-1]
            out += P if not out else P[1:]
        return np.array(out)
    lines = [("CUT", points(face.outer_wire()), True)] + [("CUT", points(w), True) for w in face.inner_wires()]
    local = lambda v: (lambda q: np.array([q.X, q.Y]))(pl.to_local_coords(Vector(*map(float, v))))
    for h in b["holes"]:
        c, ax = np.array(h["at"], float), np.array(h["axis"], float)
        if blank.along(h, b["axis"]):
            q, r = local(c), h["d"] / 2 + 3
            lines += [("GRAIN", np.array([q - [r, 0], q + [r, 0]]), False), ("GRAIN", np.array([q - [0, r], q + [0, r]]), False)]
        else:
            lines.append(("FOLD", np.array([local(c - ax * (h["len"] / 2 + 3)), local(c + ax * (h["len"] / 2 + 3))]), False))
    return lines, head


def write(solid, b, spec, got, steps, out):
    """both files -> {name: path}"""
    from shapely.geometry import LineString, Polygon
    from ..cad.sheet import _plain
    from ..garment import block_print as PR
    from .grain import AXES
    from . import timber, workshop as WS
    from ..app import units
    inch = spec.get("grid") == "in"
    say = lambda t: units.work(t, "in" if inch else "mm")
    lines, _ = drawn(solid, b, None)
    body = Polygon(lines[0][1]).buffer(0)
    at = body.representative_point()
    words = [(WS.title(spec), (at.x, at.y), 5.0, None), ("Saw outside the solid line.", (at.x, at.y), 3.0, None)]
    if any(k == "FOLD" for k, *_ in lines):
        words.append(("Dashed: the middle of each screw hole.", (at.x, at.y), 3.0, None))
    g = spec.get("grain")
    if timber.solid(spec) and g and g != b["axis"]:
        from ..cad import blank
        from build123d import Vector
        pl = blank.outline(solid, b["axis"])[1]
        o, e = (pl.to_local_coords(Vector(*v)) for v in ((0, 0, 0), AXES[g]))
        d = np.array([e.X - o.X, e.Y - o.Y])
        lo, hi = np.array(body.bounds[:2]), np.array(body.bounds[2:])
        L = 50.0
        inner, holes = body.buffer(-6), [LineString(P) for k, P, _ in lines if k == "FOLD"]
        spots = [np.array([x, y]) for x in np.linspace(*[v[0] for v in (lo, hi)], 25) for y in np.linspace(*[v[1] for v in (lo, hi)], 25)]
        fits = lambda c, L: inner.contains(LineString([c - d * L / 2, c + d * L / 2])) and not any(h.distance(LineString([c - d * L / 2, c + d * L / 2])) < 5 for h in holes)
        got_ = next(((c, L) for L in (60.0, 40.0, 25.0) for c in sorted(spots, key=lambda c: math.dist(c, (at.x, at.y))) if fits(c, L)), None)
        if got_:
            c, L = got_
            n = np.array([-d[1], d[0]])
            p, q = c - d * L / 2, c + d * L / 2
            lines += [("GRAIN", np.array([p, q]), False), ("GRAIN", np.array([q - d * 4 + n * 2, q, q - d * 4 - n * 2]), False), ("GRAIN", np.array([p + d * 4 + n * 2, p, p + d * 4 - n * 2]), False)]
            words.append(("The arrow is the grain.", (at.x, at.y), 3.0, None))
    title = f"{WS.title(spec)}, {say(got['sheet'])}, full size"
    files = {}
    for paper, name in NAMES.items():
        p = os.path.join(out, name)
        PR.write_pdf(p, [(lines, words, np.zeros(2))], title, [say(t) for t in steps], unit="in" if inch else "cm", paper=paper)
        files[name] = p
    return files
