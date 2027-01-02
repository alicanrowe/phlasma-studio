"""Every sheet the generators can ask for, read back from the SVG file itself: no text on a line, no text on text, no leader across another, every size that
makes the part on it, black on white. The parts are built here at the sizes the generators use, so no solver runs."""
import math
import re

import pytest

pytest.importorskip("build123d")
pytest.importorskip("ezdxf")
from build123d import Align, Box, Cylinder, Polyline, Pos, Rot, extrude, fillet, make_face  # noqa: E402

from phlasma.cad import drawing as DR  # noqa: E402

FLAT = (Align.CENTER, Align.CENTER, Align.MIN)


def clamp(r=6.0):
    s = extrude(make_face(Polyline((0, 0), (107, 0), (107, 23.5), (23.5, 23.5), (23.5, 103.5), (107, 103.5), (107, 127), (0, 127), close=True)), 12.5)
    if r:
        s = fillet([e for e in s.edges().filter_by(lambda e: abs(e.length - 12.5) < 1e-6) if abs(e.center().X - 23.5) < 1e-6], r)
    return s - Pos(83.5, 115, 6.25) * Rot(90, 0, 0) * Cylinder(4.9175 / 2, 40)


def tube():
    return Cylinder(32, 150) - Cylinder(30, 150)


def cap():
    s = Cylinder(50, 12, align=FLAT)
    for k in range(6):
        a = math.radians(60 * k)
        s -= Pos(42 * math.cos(a), 42 * math.sin(a), 0) * Cylinder(3.3, 12, align=FLAT)
    return s


def gear(n=40, m=1.0):
    pts = []
    for k in range(n):
        for f, r in ((0.0, n / 2 - 1.25), (0.2, n / 2 - 1.25), (0.3, n / 2), (0.4, n / 2 + 1), (0.6, n / 2 + 1), (0.7, n / 2), (0.8, n / 2 - 1.25)):
            a = 2 * math.pi * (k + f) / n
            pts.append((m * r * math.cos(a), m * r * math.sin(a)))
    return extrude(make_face(Polyline(*pts, close=True)), 15) - Cylinder(5, 15, align=FLAT)


def shaft():
    return Rot(0, 90, 0) * (Cylinder(8.5, 150, align=FLAT) + Pos(0, 0, 40) * Cylinder(12, 60, align=FLAT))


def housing():
    s = Box(160, 51, 51) - Rot(0, 90, 0) * Cylinder(9.5, 160)
    for x in (-60, 60):
        s -= Pos(x, 0, 0) * Rot(0, 90, 0) * Cylinder(17.5, 10)
    return s


def plate():
    s = Box(380, 310, 15)
    for x in (-150, 150):
        for y in (-120, 0, 120):
            s -= Pos(x, y, 0) * Cylinder(4.5, 15)
    return s - Pos(0, 0, 7.5 - 3) * Cylinder(20, 6)


A, B = {"A": "-z", "B": "-x"}, {"modifier": "MMC", "position": 0.3, "datums": ["A", "B"]}
CASES = {
    "clamp frame": (clamp, {"gdt": {"datums": A, "holes": [{"d_min": 4.9, "d_max": 4.93, "tapped": "M6", "size_tol": [0, 0.2], **B}], "faces": [{"face": "-z", "flatness": 0.1}, {"face": "+z", "parallelism": 0.2, "datum": "A"}]},
                            "driving": [{"label": "opening", "value": 80, "from": [107, 23.5, 12.5], "to": [107, 103.5, 12.5], "side": "right"}, {"label": "throat", "value": 60, "from": [23.5, 103.5, 12.5], "to": [83.5, 127, 12.5], "side": "top"}],
                            "meta": {"part": "Clamp frame", "material": "6061-T6 aluminium plate", "thickness": 12.5}}, ["80", "60", "23.5", "127", "107", "12.5", "6.25", "2\u00d7 R6", "M6 \u00d7 1 tapped, through"]),
    "tube": (tube, {}, ["\u00d864", "\u00d860", "150"]),
    "cap": (cap, {}, ["\u00d8100", "12", "6\u00d7 \u00d86.6 through, equally spaced on \u00d884"]),
    "gear": (gear, {"data": [("Teeth", 40), ("Module", "1 mm"), ("Pressure angle", "20\u00b0"), ("Pitch diameter", "40 mm")]}, ["\u00d842", "15", "\u00d810 through"]),
    "shaft": (shaft, {}, ["\u00d817", "\u00d824", "150", "60", "40"]),
    "housing": (housing, {}, ["\u00d819", "\u00d835", "160", "51", "110"]),
    "stage plate": (plate, {}, ["380", "310", "15", "6\u00d7 \u00d89 through", "\u00d840, 6 deep", "35", "300"]),
    "nut": (lambda: Box(25, 25, 15) - Cylinder(5, 15), {}, ["25", "15", "\u00d810 through"]),
    "key": (lambda: Box(40, 8, 7), {}, ["40", "8", "7"]),
}


def read(path):
    """texts as (string, box) and strokes as (class, points) from the file"""
    s = open(path, encoding="utf-8").read()
    texts, lines = [], []
    for m in re.finditer(r'<text x="([\d.-]+)" y="([\d.-]+)" font-size="([\d.]+)"([^>]*) textLength="([\d.]+)"[^>]*>([^<]*)<', s):
        x, y, h, w = float(m[1]), float(m[2]), float(m[3]), float(m[5])
        a = w / 2 if 'anchor="middle"' in m[4] else w if 'anchor="end"' in m[4] else 0.0
        texts.append((m[6], (x - 0.72 * h, y + a - w, x, y + a) if "rotate" in m[4] else (x - a, y - 0.72 * h, x - a + w, y)))
    for m in re.finditer(r'<polyline class="(\w+)" points="([^"]+)"', s):
        lines.append((m[1], [tuple(map(float, p.split(","))) for p in m[2].split()]))
    for m in re.finditer(r'<circle class="(\w+)" cx="([\d.-]+)" cy="([\d.-]+)" r="([\d.]+)"', s):
        x, y, r = map(float, m.groups()[1:])
        lines.append((m[1], [(x + r * math.cos(k / 20 * math.pi), y + r * math.sin(k / 20 * math.pi)) for k in range(41)]))
    return s, texts, lines


def touches(a, b, q):
    """does the stroke a-b enter the box q?"""
    n = max(2, int(math.dist(a, b) / 0.1))
    return any(q[0] < a[0] + (b[0] - a[0]) * i / n < q[2] and q[1] < a[1] + (b[1] - a[1]) * i / n < q[3] for i in range(n + 1))


def cross(a, b, c, d):
    s = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return s(a, b, c) * s(a, b, d) < -1e-6 and s(c, d, a) * s(c, d, b) < -1e-6


@pytest.mark.parametrize("name", CASES)
def test_sheet_is_clean_and_complete(name, tmp_path):
    make, kw, want = CASES[name]
    r = DR.sheet(make(), name, str(tmp_path / "s.svg"), str(tmp_path / "s.dxf"), **kw)
    svg, texts, lines = read(tmp_path / "s.svg")
    shown = [t for t, _ in texts]
    assert r["clear"], "something had no free place"
    for w in want:
        assert w in shown, (w, shown)
    assert len(texts) == svg.count("<text "), "a text this test cannot read"
    for i, (t, q) in enumerate(texts):
        assert 10 <= q[0] and q[2] <= 410 and 10 <= q[1] and q[3] <= 287, ("off the sheet", t, q)
        for u, p in texts[i + 1:]:
            assert not (q[0] < p[2] and p[0] < q[2] and q[1] < p[3] and p[1] < q[3]), ("text on text", t, u)
        for c, pts in lines:
            assert not any(touches(a, b, q) for a, b in zip(pts, pts[1:])), ("line through text", t, c)
    leaders = [p for c, p in lines if c == "d" and len(p) == 3]
    for i, p in enumerate(leaders):
        for o in leaders[i + 1:]:
            assert not any(cross(a, b, c, d) for a, b in zip(p, p[1:]) for c, d in zip(o, o[1:])), "leaders cross"
    assert 'fill="#fff"' in svg and not re.search(r"monospace|\+-\d[^<]*</text>|[a-z]_[a-z][^<]*</text>", svg)
    import ezdxf
    doc = ezdxf.readfile(tmp_path / "s.dxf")
    xs = [p[0] for e in doc.modelspace().query('LWPOLYLINE[layer=="VISIBLE"]') for p in e.get_points("xy")]
    assert xs and not doc.audit().errors
    assert (tmp_path / "s.pdf").read_bytes().startswith(b"%PDF-1.4")


def bracket(rib=7.0, gussets=False):
    """an L bracket as the request search builds it: two legs, an inside fillet, and a rib in the middle or a gusset along each side"""
    w = 30.0
    s = Pos(0, 0, 0) * Box(5, 2 * w, 60, align=(Align.MIN, Align.CENTER, Align.MIN)) + Pos(0, 0, 54) * Box(90, 2 * w, 6, align=(Align.MIN, Align.CENTER, Align.MIN))
    s = fillet([e for e in s.edges() if abs(e.center().X - 5) < 1e-6 and abs(e.center().Z - 54) < 1e-6], 4)
    for y in (-w, w - rib) if gussets else (-rib / 2,):
        s += Pos(0, y + rib, 0) * extrude(Rot(90, 0, 0) * make_face(Polyline((2.5, 57), (2.5, 18), (62, 57), close=True)), rib)
    for y in (-20, 20) if not gussets else (0,):
        s -= Pos(0, y, 20) * Rot(0, 90, 0) * Cylinder(3.3, 20)
    return s


def csk_plate():
    from build123d import Cone
    s = Box(80, 40, 8)
    return s - Pos(-25, 0, 0) * Cylinder(2.75, 8) - Pos(-25, 0, 4 - 2.85 / 2) * Cone(2.75, 5.6, 2.85) - Pos(25, 0, 0) * Cylinder(2.1, 8)


def tray():
    return Box(100, 60, 40) - Pos(0, 0, 3) * Box(94, 54, 40)


WHOLE = {"rib": bracket, "gussets": lambda: bracket(3.0, True), "countersink": csk_plate, "tray": tray, "clamp": clamp, "housing": housing, "stage plate": plate, "shaft": shaft, "cap": cap}


@pytest.mark.parametrize("name", WHOLE)
def test_the_part_can_be_made_from_the_sheet_and_no_size_can_be_taken_away(name, tmp_path):
    """read back from the file: every face follows from what is printed; with any one size, radius, hole note or place gone, something no longer does, unless that size was said to be for reference"""
    from phlasma.cad import sheet_check as SC
    s, path = WHOLE[name](), tmp_path / "s.svg"
    DR.sheet(s, name, str(path))
    got = SC.check(s, str(path))
    assert got["faces"] == len(s.faces()) == got["fixed"] and not got["missing"] and not got["wrong"], got
    svg = path.read_text(encoding="utf-8")
    fs, sizes = SC.faces(s), re.findall(r"<text [^>]*data-(?:size|holes|arcs|bevels)=[^>]*>[^<]*</text>", svg)
    assert len(sizes) >= 3
    for t in sizes:
        words = re.search(r">([^<]*)<", t)[1]
        assert SC.missing(s, SC.read(svg.replace(t, "", 1)), fs) or words.startswith("("), f"{words} was taken off the sheet and nothing missed it"


def test_a_misprinted_size_is_found(tmp_path):
    from phlasma.cad import sheet_check as SC
    s, path = bracket(), tmp_path / "s.svg"
    DR.sheet(s, "L bracket", str(path))
    svg = path.read_text(encoding="utf-8")
    assert ">57.42</text>" in svg and ">40.36</text>" in svg          # where the rib ends on each leg
    path.write_text(svg.replace(">57.42</text>", ">58.42</text>"), encoding="utf-8")
    got = SC.check(s, str(path))
    assert got["wrong"] == ["58.42"] and len(got["missing"]) == 1 and "sloped" in got["missing"][0]


def test_driving_sizes_are_drawn_once_and_replace_what_they_imply(tmp_path):
    make, kw, _ = CASES["clamp frame"]
    r = DR.sheet(make(), "c", str(tmp_path / "s.svg"), **kw)
    assert r["driving"] == ["opening", "throat"] and r["sizes"].count("80") == 1 and "83.5" not in r["sizes"]


def test_scale_on_the_sheet_is_the_scale_drawn(tmp_path):
    DR.sheet(Box(100, 40, 20), "b", str(tmp_path / "s.svg"), str(tmp_path / "s.dxf"))
    svg, texts, lines = read(tmp_path / "s.svg")
    a, b = next(t for t, _ in texts if re.fullmatch(r"\d+:\d+", t)).split(":")
    xs = [x for c, p in lines if c == "v" for x, _ in p]
    first = [max(x for x, _ in p) - min(x for x, _ in p) for c, p in lines if c == "v"]
    assert xs and any(abs(w - 100 * int(a) / int(b)) < 0.02 for w in first)
    import ezdxf          # the DXF is full size
    e = ezdxf.readfile(tmp_path / "s.dxf").modelspace().query('LWPOLYLINE[layer=="VISIBLE"]')
    assert any(abs(max(p[0] for p in q.get_points("xy")) - min(p[0] for p in q.get_points("xy")) - 100) < 1e-6 for q in e)


def rail_plate():
    """a stage plate: two rows of tap drill holes and four counterbored ones"""
    s = Box(380, 310, 15)
    for x in (-152, 152):
        for k in range(15):
            s -= Pos(x, -140 + 20 * k, 0) * Cylinder(1.25, 15)
    for x in (-50, 50):
        for y in (-40, 40):
            s -= Pos(x, y, 0) * Cylinder(1.7, 15) + Pos(x, y, 7.5 - 1.7) * Cylinder(3.25, 3.4)
    return s


def words(path):
    return re.sub(r"<[^>]+>", "\n", path.read_text(encoding="utf-8"))


def test_plate_full_of_holes_says_threads_steps_and_rows_once(tmp_path):
    svg = tmp_path / "p.svg"
    r = DR.sheet(rail_plate(), "Base plate", str(svg), tapped={2.5: "M3"}, meta={"material": "6061_T6", "thickness": "15"})
    text = words(svg)
    assert r["clear"]
    for want in ("30\u00d7 M3 \u00d7 0.5 tapped, through", "4\u00d7 \u00d83.4 through", "counterbore \u00d86.5, 3.4 deep", "14 \u00d7 20 = 280", "6061-T6 aluminium"):
        assert text.count(want) == 1, want
    assert "6061_T6" not in text and "\nTop\n" in text and "\nFront\n" not in text          # a plate that lies flat is seen from above


def test_thread_is_never_guessed_from_a_diameter(tmp_path):
    svg = tmp_path / "p.svg"
    DR.sheet(rail_plate(), "Base plate", str(svg))
    assert "tapped" not in words(svg) and "30\u00d7 \u00d82.5 through" in words(svg)


def test_thread_comes_from_the_words_of_the_part(tmp_path, monkeypatch):
    from phlasma.cad import deliver as DL
    assert DL.drills(3.0) == (2.5, 2.459) and DL.drills(6.0) == (5.0, 4.918)
    seen = {}
    monkeypatch.setattr(DR, "sheet", lambda *a, **k: seen.update(k) or {"clear": True, "scale": "1:2"})
    DL.part(str(tmp_path), "base", Box(20, 20, 5), "Base plate", [], "16 holes 3.4 mm. Tap 30 holes M3 for the Y rails.", None, None, lambda *a, **k: None)
    assert seen["tapped"] == {2.5: "M3", 2.459: "M3"}


def test_a_plate_full_of_holes_has_a_letter_on_every_row_and_a_table(tmp_path):
    svg = tmp_path / "p.svg"
    r = DR.sheet(rail_plate(), "Base plate", str(svg), tapped={2.5: "M3"})
    _, texts, lines = read(svg)
    shown = [t for t, _ in texts]
    assert r["clear"] and sum(shown.count(f"15\u00d7 {c}") for c in "AB") == 2 and sum(shown.count(c) for c in "AB") == 4 + 2          # an even row once, the four other holes each, and the two heads in the table
    assert "15, then 14 \u00d7 20 = 280" in shown and "38, 342" in shown and "115, 195" in shown and "140, 240" in shown          # from the corner marked 0
    for t, q in texts:
        assert not any(touches(a, b, q) for _, p in lines for a, b in zip(p, p[1:])), t


def test_paper_follows_the_part_and_the_type_is_in_the_file(tmp_path):
    svg = tmp_path / "s.svg"
    assert DR.sheet(Cylinder(4, 139.5), "Screw", str(svg))["paper"] == "A4" and DR.sheet(rail_plate(), "Base", str(tmp_path / "b.svg"))["paper"] == "A3"
    pdf = (tmp_path / "s.pdf").read_bytes()
    assert pdf.count(b"/FontFile2") == 2 and b"DMSans" in pdf and svg.read_text().count("@font-face") == 2


def test_a_positioned_hole_has_its_exact_sizes_in_boxes(tmp_path):
    make, kw, _ = CASES["clamp frame"]
    exact = [{"label": "from B", "value": 83.5, "from": [0, 127, 6.25], "to": [83.5, 127, 6.25], "side": "top", "basic": True}, {"label": "from A", "value": 6.25, "from": [83.5, 127, 0], "to": [83.5, 127, 6.25], "side": "left", "basic": True}]
    r = DR.sheet(make(), "c", str(tmp_path / "s.svg"), **{**kw, "driving": exact})
    _, texts, lines = read(tmp_path / "s.svg")
    assert r["clear"]
    for want in ("83.5", "6.25"):
        q = next(q for t, q in texts if t == want)
        assert any(c == "f" and len(p) == 5 and min(x for x, _ in p) < q[0] and max(x for x, _ in p) > q[2] and min(y for _, y in p) < q[1] and max(y for _, y in p) > q[3] and max(x for x, _ in p) - min(x for x, _ in p) < 12 for c, p in lines), want


def test_a_wall_bracket_is_drawn_as_it_hangs_and_says_its_thickness_once(tmp_path):
    from phlasma.cad import sheet_check as SC
    from phlasma.request import workshop as WS
    wide = Pos(2.5, 0, -17.5) * Box(5, 80, 35) + Pos(60, 0, -2.5) * Box(120, 80, 5) - [Pos(0, y, -20) * Rot(0, 90, 0) * Cylinder(3, 20) for y in (-28, 0, 28)]
    spec = {"interfaces": [{"id": "mount", "role": "fixed", "kind": "bolt_pattern", "normal": "-x"}]}
    assert WS.view(wide, spec, {"flat": None, "round": False}) == "y" and WS.view(wide, spec, {"flat": {"normal": "x"}, "round": False}) is None
    path = str(tmp_path / "b.svg")
    rep = DR.sheet(wide, "Bracket", path, meta={"finish": "cut"}, main="y")
    assert rep["clear"] and "2\u00d7 5" in rep["sizes"] and "5" not in rep["sizes"] and {"120", "35", "80"} <= set(rep["sizes"])
    read = SC.check(wide, path)
    assert not read["missing"] and not read["wrong"]
    svg = open(path, encoding="utf-8").read().replace('data-also="', 'data-gone="')
    open(path, "w", encoding="utf-8").write(svg)
    assert SC.check(wide, path)["missing"]          # the other leg really hangs on that second place


def test_title_block_has_a_number_a_revision_and_a_surface(tmp_path, monkeypatch):
    monkeypatch.delenv("PHLASMA_DRAWING", raising=False)          # a run made earlier in this process leaves its own
    s, path = Box(40, 30, 10), str(tmp_path / "p.svg")
    a = DR.sheet(s, "Block", path, meta={"finish": "cut"})
    text = open(path, encoding="utf-8").read()
    assert all(w in text for w in ("Drawing number", "Revision", "Surfaces", "Ra 3.2", a["number"]))
    assert DR.sheet(Box(40, 30, 11), "Block", path)["number"] != a["number"] == DR.sheet(s, "Block", path)["number"]
    assert "Ra 3.2" not in open(path, encoding="utf-8").read()          # nothing asked for, nothing claimed
    monkeypatch.setenv("PHLASMA_DRAWING", "PH-7D4E32 3")
    b = DR.sheet(s, "Block", path, meta={"place": 2})
    assert (b["number"], b["revision"]) == ("PH-7D4E32-02", "3")


def test_a_bore_with_a_fit_carries_its_class_and_limits(tmp_path):
    from phlasma.cad import fits
    from phlasma.request import workshop as WS
    assert [round(v, 3) for v in fits.limits(30, "P7")] == [29.965, 29.986] and [round(v, 3) for v in fits.limits(12, "P7")] == [11.971, 11.989]          # published ISO 286-2 tables: -14/-35 and -11/-29 um
    assert fits.bore("plain", 30) is None and fits.bore("clearance", 300) is None
    s = Box(60, 60, 10) - Cylinder(15, 10)
    for fit, says in (("clearance", "\u00d830 H11 +0.13/0 through"), ("H7", "\u00d830 H7 +0.021/0 through"), ("press", "\u00d830 P7 -0.014/-0.035 through")):
        spec = {"interfaces": [{"kind": "bore", "fit": fit, "d_mm": 30.0}]}
        tapped, tol = WS.callouts(spec, s, {"threads": [], "stacks": [{"d": 30.0, "steps": [(30.0, 10, True)]}]})
        assert says in DR.sheet(s, "Plate", str(tmp_path / "p.svg"), gdt={"holes": tol})["sizes"]


def test_a_half_goes_up_wherever_a_size_is_printed():
    from phlasma.app import make_view as MV
    from phlasma.cad import sheet as S
    from phlasma.request import workshop as WS
    assert S.size(22.225) == WS._mm(22.225) == "22.23" and MV._mm(22.225) == "22.23 mm" and S.size(9.524999999999999) == "9.53"
    assert S._plain(130, 0) == "130" and S.size(-0.001) == "0"


def test_a_sheet_in_inches_has_its_millimetres_in_brackets_and_still_reads_back(tmp_path):
    from phlasma.cad import sheet_check as SC
    part, path = Box(101.6, 76.2, 6.35) - Pos(20, 10, 0) * Cylinder(4.7625, 10), str(tmp_path / "i.svg")
    assert DR.sheet(part, "Plate", path, inch=True)["clear"]
    shown = [t for t, _ in read(path)[1]]
    assert "4 [101.6]" in shown and "3 [76.2]" in shown and "0.25 [6.35]" in shown and "\u00d80.375 [9.53] through" in shown
    got = SC.check(part, path)
    assert not got["missing"] and not got["wrong"]
    text = open(path, encoding="utf-8").read()
    open(path, "w", encoding="utf-8").write(text.replace("4 [101.6]", "5 [101.6]"))
    got = SC.check(part, path)
    assert got["missing"] or got["wrong"]          # the two units of one size have to agree
    DR.sheet(part, "Plate", path)
    assert "101.6" in [t for t, _ in read(path)[1]]          # and the next sheet is in millimetres again


def test_short_sizes_in_one_row_stand_apart_and_each_view_has_its_name_under_it(tmp_path):
    part = Box(200, 120, 8)
    for x in (-85, 85):
        for y in (-45, 45):
            part -= Pos(x, y, 0) * Cylinder(3, 20)
    assert DR.sheet(part, "Plate", str(tmp_path / "s.svg"))["clear"]
    at = {t: q for t, q in read(tmp_path / "s.svg")[1]}
    assert abs(at["170"][0] - at["15"][2]) > 10 and at["Top"][1] > max(at["200"][3], at["170"][3])


def test_a_bracket_and_a_plate_say_where_their_holes_are_measured_from(tmp_path):
    from phlasma.request import workshop as WS
    plate = Box(100, 80, 10)
    for x in (-32, 32):
        for y in (-22, 22):
            plate -= Pos(x, y, 0) * Cylinder(4.5, 20)
    stacks = [{"axis": [0, 0, 1], "d": 9.0, "at": [x, y, 0]} for x in (-32, 32) for y in (-22, 22)]
    q = {"stacks": stacks, "process": "cnc", "flat": {"normal": "z"}, "round": False, "threads": []}
    mount = {"kind": "bolt_pattern", "role": "fixed", "normal": "-z", "screw": None, "d_mm": 9.0}
    got = WS.datums(plate, {"material": "A36"}, {"interfaces": {"mount": mount}}, q, [])
    assert got["datums"] == {"A": "-z", "B": "-x", "C": "-y"} and [h["position"] for h in got["holes"]] == [WS.PLACE]
    screwed = WS.datums(plate, {"material": "A36"}, {"interfaces": {"mount": {**mount, "screw": "M8"}}}, q, [])
    assert screwed["holes"][0]["position"] == 0.5          # half the play of an M8 screw in a 9 mm hole
    assert WS.datums(plate, {"material": "PLA"}, {"interfaces": {"mount": mount}}, {**q, "process": "fdm"}, []) is None
    assert DR.sheet(plate, "Plate", str(tmp_path / "p.svg"), gdt=got)["clear"]
    shown = [t for t, _ in read(tmp_path / "p.svg")[1]]
    assert {"A", "B", "C", "\u00d80.4"} <= set(shown)


def test_springs_keys_and_shafts_get_sheets_that_can_be_ordered_from(tmp_path):
    import json

    from phlasma.cad.verbs import VERBS
    log = lambda *a, **k: None
    runs = {"spring": {"force_n": 40, "deflection_mm": 15, "max_od_mm": 20}, "shaft_key": {"shaft_diameter_mm": 25, "torque_nm": 60, "hub_length_mm": 40}}
    shown = {}
    for verb, job in runs.items():
        out = tmp_path / verb
        out.mkdir()
        VERBS[verb](job, str(out), log)
        shown[verb] = " ".join(t for t, _ in read(out / ("spring.svg" if verb == "spring" else "key.svg"))[1])
        assert json.loads((out / "buy.json").read_text(encoding="utf-8"))
    for want in ("Wire", "Outside diameter", "Coils that move", "Coils in all", "closed and ground", "Free length", "N/mm", "Shut length", "Music wire"):
        assert want in shown["spring"], want
    for want in ("DIN 6885-1", "N9", "JS9", "key steel", "4 mm deep", "3.3 mm deep"):
        assert want in shown["shaft_key"], want


def test_bearing_seats_say_where_they_are_and_how_true():
    from phlasma.cad import shaft_bearing as SB
    got = SB.seat_rules({"bearing_data": {"d": 17, "D": 35}}, 120)
    assert got["shaft"] == (-0.003, 0.005) and got["shaft_form"] == 0.005 and got["housing"] == (0.0, 0.016) and got["line"] == 0.03


def test_a_recess_with_a_rounded_floor_is_as_deep_as_its_floor_and_every_sign_prints(tmp_path):
    """a gear's web: two pockets with a web between them once read as one hole right through, and its note printed "?" for a diameter"""
    from phlasma.cad import sheet as S, sheet_check as SC
    s = Cylinder(65, 20)
    for z in (-1, 1):
        cut = Pos(0, 0, z * 7.25) * Cylinder(56, 5.5) - Pos(0, 0, z * 7.25) * Cylinder(20, 5.5)
        s = s - cut
    rim = [e for e in s.edges() if abs(abs(e.center().Z) - 4.5) < 0.01 and abs(e.length - 2 * math.pi * 56) < 0.1]
    s = (fillet(rim, 2) - Cylinder(8, 40)).solids()[0]
    DR.sheet(s, "Gear blank", str(tmp_path / "a.svg"), meta={"note": "Pitch circle \u2300120, root \u2300112."})
    text = (tmp_path / "a.svg").read_text(encoding="utf-8")
    said = " ".join(re.findall(r"<text [^>]*>([^<]*)</text>", text))
    assert "112, 5.5 deep, both faces" in said and "112, 20 deep" not in said and "112 through" not in said
    assert not SC.blanks(text) and "\u2300" not in said and "\u00d8120" in said
    assert S.unprintable("10 \u2316") and not S.unprintable("\u00d810 \u00b0 \u00b5")


def _bent(tmp_path, inch=False):
    """a 12 mm bend with two holes, as the request path hands it to the sheet"""
    from phlasma.cad import sheet_check as SC
    from phlasma.request.workshop import blank
    L = make_face(Polyline((0, 0), (12, 0), (12, 188), (220, 188), (220, 200), (0, 200), close=True))
    s = extrude(L, 97)
    at = lambda x, y: [e for e in s.edges().filter_by(lambda e: abs(e.length - 97) < 1e-6) if abs(e.center().X - x) < 1e-6 and abs(e.center().Y - y) < 1e-6]
    s = fillet(at(12, 188), 18)
    s = fillet(at(0, 200), 30)
    for y in (46, 110):
        s -= Pos(6, y, 48.5) * Rot(0, 90, 0) * Cylinder(4.5, 12)
    s = Rot(90, 0, 0) * s          # as it hangs on the wall
    out = str(tmp_path / "bent.svg")
    rep = DR.sheet(s, "bent", out, meta={"material": "A36", "finish": "profile", "flat": blank(s, 12.0), "note": "Weighs 3600 g."}, inch=inch)
    with open(out, encoding="utf-8") as f:
        svg = f.read()
    return rep, [t for t in re.findall(r"<text [^>]*>([^<]*)</text>", svg)], SC.check(s, out)


def test_a_bend_has_one_radius_one_thickness_and_a_flat_pattern_that_can_be_marked_out(tmp_path):
    rep, said, read = _bent(tmp_path)
    assert rep["clear"] and not read["missing"] and not read["wrong"]          # the outer wall follows from the inside radius and the thickness
    assert "R18" in said and "R30" not in said and "12" in said and not any(t.startswith("2\u00d7 12") for t in said)
    assert "Flat pattern, 1:5" in said and {"46", "110"} <= set(said)          # holes from the end of the flat shape


def test_a_sheet_keeps_to_one_tolerance_system(tmp_path):
    words = " ".join(_bent(tmp_path)[1])
    assert "ISO 2768-m" in words and "ASME" not in words
    rep, said, read = _bent(tmp_path, True)
    words = " ".join(said)
    assert "ISO 2768" not in words and "\u00b10.01 in up to 4 in" in words and "7.94 lb [3600 g]" in words and not read["missing"] and not read["wrong"]
    assert "Flat pattern, 1:4" in said


def test_short_sizes_stand_upright_clear_of_the_frames_and_of_longer_sizes(tmp_path):
    out = str(tmp_path / "a.svg")
    DR.sheet(Rot(90, 0, 0) * extrude(make_face(Polyline((0, 0), (60, 0), (60, 4), (20, 4), (20, 40), (0, 40), close=True)), 20), "a", out)
    with open(out, encoding="utf-8") as f:
        svg = f.read()
    assert "rotate" not in re.search(r"<text ([^>]*z [^>]*)>4</text>", svg)[1]
    out = str(tmp_path / "b.svg")
    DR.sheet(Rot(0, 90, 0) * (Cylinder(12.7, 50.8) - Cylinder(4.7625, 50.8)), "b", out, inch=True)
    with open(out, encoding="utf-8") as f:
        svg = f.read()
    x = {t: float(re.search(rf'<text x="([\d.]+)"[^>]*>{re.escape(t)}</text>', svg)[1]) for t in ("\u00d80.375 [9.53]", "\u00d81 [25.4]")}
    assert x["\u00d80.375 [9.53]"] < x["\u00d81 [25.4]"] - 50          # on the other end, where no longer size's line runs through it


def test_the_picture_of_a_gear_is_lines_and_not_a_black_rim():
    from phlasma.cad import sheet as S
    g = gear(60)
    g = fillet(g.edges().filter_by(lambda e: e.geom_type.name == "CIRCLE"), 1.0)          # no longer one outline straight through
    V = S._frame((0.5, -0.6, 0.62), (0, 0, 1))
    strokes = S._project(g, V, hidden=False)[0]
    up = [p for p in strokes if len(p) == 2 and math.dist(*p) > 5]
    assert 60 < len(up) < 60 * 4 + 20          # a tooth has four corners down its length
