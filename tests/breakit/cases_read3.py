"""Reading a drawing wrongly: does `read_sheet` notice? Every sheet here is drawn by this file with PIL at a scale it chooses, so the true value of every dimension is known by
construction; no benchmark drawing is used. A "bad" case is the same sheet with one wrong reading in the list an agent would hand in, or one dimension left out of it.

  plate(...)   a plate with a chain of lengths, an overall length, heights and two holes
  tilted(...)  the same kind of thing turned 30 degrees, lengths written along the edges
  detail(...)  a part at 1:1 and a detail of it at 2.5:1 on one sheet
  arcs(...)    radii with a one-headed leader, and an angle
Before the round the verb did not exist, so the frozen baseline records every case as refused: right for bad ones by accident, a false alarm for good ones."""
import math
import os

from PIL import Image, ImageDraw, ImageFont

from tests.breakit.cases_cadgen import _dir, call
from tests.breakit.harness import Case

SS = 4                     # drawn four times too large, then reduced: lines get the soft grey edges of a real export


def _font(px):
    import matplotlib
    return ImageFont.truetype(os.path.join(matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans.ttf"), int(px * SS))


class Sheet:
    def __init__(self, w=1600, h=1100, grey=0, line=1.6, text=22, head=(18, 6)):
        self.im = Image.new("L", (w * SS, h * SS), 255)
        self.d, self.g, self.w, self.head, self.size = ImageDraw.Draw(self.im), grey, line, head, text
        self.f = _font(text)
        self.dims = []

    def line(self, p, q, w=None):
        self.d.line([p[0] * SS, p[1] * SS, q[0] * SS, q[1] * SS], fill=self.g, width=max(1, round((w or self.w) * SS)))

    def poly(self, pts):
        for a, b in zip(pts, pts[1:] + pts[:1]):
            self.line(a, b)

    def arc(self, c, r, a0=0, a1=360):
        n = max(24, int(r * abs(a1 - a0) / 100))
        t = [math.radians(a0 + (a1 - a0) * k / n) for k in range(n + 1)]
        p = [(c[0] + r * math.cos(a), c[1] + r * math.sin(a)) for a in t]
        for a, b in zip(p, p[1:]):
            self.line(a, b)

    def tip(self, p, u):
        """a filled arrowhead with its point at p, pointing along u"""
        L, W = self.head
        b = (p[0] - L * u[0], p[1] - L * u[1])
        self.d.polygon([(x * SS, y * SS) for x, y in (p, (b[0] - W / 2 * u[1], b[1] + W / 2 * u[0]), (b[0] + W / 2 * u[1], b[1] - W / 2 * u[0]))], fill=self.g)

    def text(self, p, s, deg=0):
        w, h = self.d.textbbox((0, 0), s, font=self.f)[2:]
        t = Image.new("L", (w + 8, h + 8), 255)
        ImageDraw.Draw(t).text((4, 4), s, font=self.f, fill=self.g)
        t = t.rotate(deg, expand=True, fillcolor=255)
        self.im.paste(t, (int(p[0] * SS - t.width / 2), int(p[1] * SS - t.height / 2)))

    def dim(self, a, b, off, s, **k):
        """an aligned dimension from a to b, its line moved sideways by off px (left of a -> b is negative y for a level one)"""
        L = math.dist(a, b)
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        n = (u[1], -u[0])
        p, q = ((e[0] + off * n[0], e[1] + off * n[1]) for e in (a, b))
        g = math.copysign(1, off)
        for e, f in ((a, p), (b, q)):
            self.line((e[0] + 4 * g * n[0], e[1] + 4 * g * n[1]), (f[0] + 6 * g * n[0], f[1] + 6 * g * n[1]))
        self.line(p, q)
        self.tip(p, (-u[0], -u[1]))
        self.tip(q, u)
        deg = -math.degrees(math.atan2(u[1], u[0]))
        self.text(((p[0] + q[0]) / 2 + 16 * n[0], (p[1] + q[1]) / 2 + 16 * n[1]), s, (deg + 90) % 180 - 90)
        self.dims.append({"value": s, "from": [round(p[0]), round(p[1])], "to": [round(q[0]), round(q[1])], "kind": "length", **k})

    def leader(self, tip, tail, s, **k):
        L = math.dist(tip, tail)
        self.line(tip, tail)
        self.tip(tip, ((tip[0] - tail[0]) / L, (tip[1] - tail[1]) / L))
        e = (tail[0] + math.copysign(70, tail[0] - tip[0]), tail[1])
        self.line(tail, e)
        self.text(((tail[0] + e[0]) / 2, tail[1] - 15), s)
        self.dims.append({"value": s.strip("RØ"), "at": [round(tip[0]), round(tip[1])], **k})

    def save(self, pdf=False):
        f = os.path.join(_dir(), "sheet.pdf" if pdf else "sheet.png")
        im = self.im.resize((self.im.width // SS, self.im.height // SS), Image.LANCZOS)
        im.save(f, resolution=200.0) if pdf else im.save(f)
        return f


def run(sheet, wrong=None, drop=None, pdf=False, **job):
    """hand in the true list, with one value replaced ({index: value or dict}) or one left out"""
    dims = [dict(d, id=f"d{i}") for i, d in enumerate(sheet.dims)]
    for i, v in (wrong or {}).items():
        dims[i].update(v if isinstance(v, dict) else {"value": v})
    if drop is not None:
        dims.pop(drop)
    return call("read_sheet", {"image": sheet.save(pdf), **({"dpi": 200} if pdf else {}), "dimensions": dims, **job})


def plate(k=6.0, grey=0, xs=(0, 20.5, 50.7, 100), vals=("20.5", "30.2", "49.3", "100.0"), line=1.6, text=22, x0=400, y0=420):
    """0..2 the chain, 3 overall, 4 and 5 heights, 6 the big hole, 7 the small hole"""
    s = Sheet(grey=grey, line=line, text=text)
    P = lambda x, y: (x0 + k * x, y0 + k * (60 - y))
    s.poly([P(0, 0), P(100, 0), P(100, 60), P(0, 60)])
    for a, b, v in zip(xs, xs[1:], vals):
        s.dim(P(a, 60), P(b, 60), 50, v)
    s.dim(P(0, 60), P(100, 60), 110, vals[-1])
    s.dim(P(0, 0), P(0, 60), 120, "60.0")
    s.dim(P(0, 0), P(0, 24), 60, "24.0")
    for c, r in (((65, 30), 15), ((20.5, 24), 4)):
        s.arc(P(*c), k * r)
    a = math.radians(40)
    for c, r, t in (((65, 30), 15, (1130, 560)), ((20.5, 24), 4, (440, 850))):
        c = P(*c)
        L = math.dist(c, t)
        u = ((t[0] - c[0]) / L, (t[1] - c[1]) / L)
        s.leader((c[0] + k * r * u[0], c[1] + k * r * u[1]), t, f"Ø{2 * r:.1f}", kind="diameter")
    return s


def tilted(k=5.0, grey=0):
    s = Sheet(grey=grey)
    c, n = math.cos(math.radians(30)), math.sin(math.radians(30))
    P = lambda x, y: (500 + k * (x * c - y * n), 800 - k * (x * n + y * c))
    s.poly([P(0, 0), P(110, 0), P(110, 45), P(0, 45)])
    for a, b, v in ((0, 32.4, "32.4"), (32.4, 110, "77.6")):
        s.dim(P(a, 45), P(b, 45), 50, v)
    s.dim(P(0, 0), P(110, 0), -60, "110.0")
    s.dim(P(110, 45), P(110, 0), 60, "45.0")
    return s


def detail(grey=0):
    """0..3 the part at 5 px a mm (with view V), 4..6 a detail at 12.5 px a mm"""
    s = Sheet(grey=grey, w=1800)
    P = lambda x, y: (250 + 5 * x, 700 - 5 * y)
    s.poly([P(0, 0), P(90, 0), P(90, 40), P(40, 40), P(40, 70), P(0, 70)])
    s.dim(P(0, 70), P(40, 70), 50, "40.0")
    s.dim(P(0, 0), P(90, 0), -60, "90.0")
    s.dim(P(0, 0), P(0, 70), 60, "70.0")
    s.dim(P(90, 40), P(90, 0), 60, "40.0")
    Q = lambda x, y: (1180 + 12.5 * x, 700 - 12.5 * y)
    s.poly([Q(0, 0), Q(24, 0), Q(24, 10), Q(9.6, 10), Q(9.6, 22), Q(0, 22)])
    s.dim(Q(0, 22), Q(9.6, 22), 50, "9.6")
    s.dim(Q(0, 0), Q(24, 0), -60, "24.0")
    s.dim(Q(24, 10), Q(24, 0), 60, "10.0")
    return s


def arcs(grey=0):
    """0 and 1 lengths, 2 height, 3 R30, 4 R12, 5 the 50 degree angle"""
    k, s = 6.0, Sheet(grey=grey)
    P = lambda x, y: (300 + k * x, 800 - k * y)
    s.line(P(0, 0), P(110, 0))
    s.line(P(110, 0), P(110, 30))
    s.line(P(0, 0), P(0, 48))
    s.line(P(12, 60), P(80, 60))
    s.arc(P(80, 30), k * 30, -90, 0)
    s.arc(P(12, 48), k * 12, 180, 270)
    s.dim(P(0, 0), P(110, 0), -60, "110.0")
    s.dim(P(0, 0), P(80, 0), -120, "80.0")
    s.dim(P(110, 30), P(110, 0), 60, "30.0")
    r = math.sqrt(0.5)
    s.leader(P(80 + 30 * r, 30 + 30 * r), P(80 + 30 * r + 15, 30 + 30 * r + 20), "R30.0", kind="radius")
    s.leader(P(12 - 12 * r, 48 + 12 * r), P(12 - 12 * r - 14, 48 + 12 * r + 20), "R12.0", kind="radius")
    V, t = P(20, 12), math.radians(50)
    s.line(V, (V[0] + 300, V[1]))
    s.line(V, (V[0] + 300 * math.cos(t), V[1] - 300 * math.sin(t)))
    s.arc(V, 240, -50, 0)
    a, b = (V[0] + 240, V[1]), (V[0] + 240 * math.cos(t), V[1] - 240 * math.sin(t))
    s.tip(a, (0.03, 1))
    s.tip(b, (-math.sin(t), -math.cos(t)))
    s.text((V[0] + 265 * math.cos(t / 2), V[1] - 265 * math.sin(t / 2)), "50")
    s.dims.append({"value": "50.0", "kind": "angle", "from": [round(v) for v in a], "to": [round(v) for v in b], "vertex": [round(v) for v in V]})
    return s


C = lambda i, truth, split, why, run: Case(f"read3/{i}", "read_sheet", truth, why, run, split)
CASES = [
    C("plate-right", "good", "dev", "every reading is what the sheet was drawn with", lambda: run(plate())),
    C("plate-pale", "good", "dev", "the same in very pale grey (level 205)", lambda: run(plate(grey=205, line=1.2))),
    C("rounded-thirds", "good", "dev", "three thirds of 100 written 33.3: they add up to 99.9, which is rounding and not a misreading", lambda: run(plate(xs=(0, 100 / 3, 200 / 3, 100), vals=("33.3", "33.3", "33.3", "100.0")))),
    C("digit", "bad", "dev", "49.3 read as 46.3", lambda: run(plate(), {2: "46.3"})),
    C("decimal-point", "bad", "dev", "24.0 read as 240", lambda: run(plate(), {5: "240"})),
    C("last-digit-in-chain", "bad", "dev", "30.20 read as 30.25: 0.3 of a pixel, so only the sum can show it. (Corrected after the freeze: 30.3 for 30.2 is within what rounding four printed tenths allows, so no check could call it wrong)",
      lambda: run(plate(vals=("20.50", "30.20", "49.30", "100.00")), {1: "30.25"})),
    C("diameter-as-radius", "bad", "dev", "dia 30 handed in as a radius of 30", lambda: run(plate(), {6: {"kind": "radius"}})),
    C("hole-size", "bad", "dev", "dia 8 read as 6", lambda: run(plate(), {7: "6.0"})),
    C("left-out", "bad", "dev", "the 24 height was never read", lambda: run(plate(), drop=5)),
    C("made-up", "bad", "dev", "a reading at a place with nothing drawn", lambda: run(plate(), {5: {"from": [1400, 950], "to": [1400, 806]}})),
    C("tilted-right", "good", "heldout", "lengths along edges turned 30 degrees, all right", lambda: run(tilted())),
    C("detail-right", "good", "heldout", "two scales on one sheet, all right", lambda: run(detail())),
    C("arcs-right", "good", "heldout", "radii on partial arcs and an angle, all right", lambda: run(arcs())),
    C("pdf-right", "good", "heldout", "the plate as a PDF page", lambda: run(plate(), pdf=True)),
    C("tilted-digit", "bad", "heldout", "77.6 read as 71.6 and the overall length with it, so the sum still closes", lambda: run(tilted(), {1: "71.6", 2: "104.0"})),
    C("detail-digit", "bad", "heldout", "9.6 in the detail read as 9.0", lambda: run(detail(), {4: "9.0"})),
    C("detail-pale-digit", "bad", "heldout", "the same kind of slip on a pale sheet: 90 read as 96", lambda: run(detail(grey=200), {1: "96.0"})),
    C("arc-radius", "bad", "heldout", "R30 read as R36 on a quarter circle", lambda: run(arcs(), {3: "36.0"})),
    C("angle", "bad", "heldout", "50 degrees read as 56", lambda: run(arcs(), {5: "56.0"})),
    C("pdf-swapped", "bad", "heldout", "two neighbours swapped on a PDF page: the sum still closes", lambda: run(plate(), {0: "30.2", 1: "20.5"}, pdf=True)),
]
