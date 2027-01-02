"""What a shop, a laser cutter and a leather worker are handed: solids with names, closed outlines in mm, patterns that print black on white, a report in the window's own words."""
import json
import re

import numpy as np
import pytest

pytest.importorskip("shapely")


# ---------------------------------------------------------------- patterns
def _pattern(verb, job):
    import importlib.util
    import os

    from phlasma.garment import block_pattern as BP
    spec = importlib.util.spec_from_file_location("garment_block_cases", os.path.join(os.path.dirname(__file__), "test_garment_block.py"))
    cases = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cases)
    _, _, pieces, seams, _ = cases._pieces(verb, job)
    edges, key = BP.marks(pieces, seams)
    placed, used = BP.layout(pieces, 10, 1500)
    return BP, pieces, seams, edges, key, [(*BP.lines(p, 10, "leather", (), edges[p.name]), np.array([dx, dy])) for p, dx, dy in placed], used


@pytest.mark.parametrize("verb,job", [("vest", {"chest_mm": 1000}), ("skirt", {"waist_mm": 760})])
def test_edges_sewn_together_carry_one_letter_and_one_length(verb, job):
    _, pieces, seams, edges, key, _, _ = _pattern(verb, job)
    texts = [t for p in pieces for *_, t in edges[p.name]]
    assert len(key) == sum(s["kind"] == "plain" for s in seams) and len({k[0] for k in key}) == len(key)
    for tag, a, b, mm in key:
        both = [t for t in texts if t.startswith(tag + " ")]
        assert len(both) == 2 and {a, b} == {p.name for p in pieces for *_, t in edges[p.name] if t.startswith(tag + " ")}
        assert all(float(t.split()[1]) == pytest.approx(mm / 10, abs=0.11) for t in both)          # both edges are as long as each other


@pytest.mark.parametrize("verb,job", [("vest", {"chest_mm": 1000}), ("skirt", {"waist_mm": 760})])
def test_printed_sheets_show_all_of_every_piece_and_none_is_almost_empty(verb, job):
    from shapely.affinity import rotate, translate
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union
    from phlasma.garment import block_print as PR
    *_, drawn, _ = _pattern(verb, job)
    shapes, tile = [Polygon(L[0][1]) for L, _, _ in drawn], PR.PAPER["cm"]["tile"]
    place, tiles = PR.nest(shapes, tile)
    laid = [translate(rotate(g, a, origin=(0, 0)), x, y) for g, (a, x, y) in zip(shapes, place)]
    assert len(tiles) <= {"vest": 17, "skirt": 23}[verb]          # 21 and 31 before the pieces could be turned
    windows = [box(x, y, x + tile[0], y + tile[1]) for _, _, x, y in tiles]
    assert unary_union(laid).difference(unary_union(windows)).area < 1e-6 and all(a.distance(b) > 1 for i, a in enumerate(laid) for b in laid[:i])
    assert min(unary_union(laid).intersection(w).area for w in windows) > 0.02 * windows[0].area
    for r, c, x, y in tiles:          # neighbours overlap by exactly LAP, so their crosses meet
        for r2, c2, x2, y2 in tiles:
            if (r2, c2) == (r, c + 1):
                assert x2 - x == pytest.approx(tile[0] - PR.LAP) and y2 == pytest.approx(y)


def test_the_window_marks_the_centre_back_and_keeps_a_bands_words_off_its_lines():
    BP, pieces, _, edges, *_ = _pattern("skirt", {"waist_mm": 770})
    at = {p.name: BP.sewn(p, edges[p.name]) for p in pieces}
    assert all(any(m["text"].startswith("Centre back") for m in at[n]) for n in ("back left", "back right"))
    band = next(p for p in pieces if p.name == "waistband")
    low, high = band.outline()[:, 1].min(), band.outline()[:, 1].max()
    x = [g[0] for g in band.grain]
    assert len(at["waistband"]) == 3 and all(m["at"][1] == pytest.approx((low + high) / 2, abs=0.1) and m["turn"] == 0 for m in at["waistband"])
    assert all(m["at"][0] + 50 < min(x) or m["at"][0] - 50 > max(x) for m in at["waistband"])
    both = [m["text"] for v in at.values() for m in v if m["text"][1] == " "]
    assert sorted(both)[::2] == sorted(both)[1::2]          # the two edges of a seam say the same figure


@pytest.mark.parametrize("unit", ["cm", "in"])
@pytest.mark.parametrize("verb,job", [("vest", {"chest_mm": 1000}), ("skirt", {"waist_mm": 760})])
def test_no_word_is_cut_by_a_join_or_lies_on_another(verb, job, unit):
    from shapely.geometry import LineString, Polygon, box

    from phlasma.garment import block_print as PR
    BP, *_, drawn, _ = _pattern(verb, job)
    tile = PR.PAPER[unit]["tile"]
    place, tiles = PR.nest([Polygon(L[0][1]) for L, _, _ in drawn], tile)
    windows = [box(x, y, x + tile[0], y + tile[1]) for _, _, x, y in tiles]
    for (L, W, _), (a, x, y) in zip(drawn, place):
        one = PR._lay(L, W, a, (x, y))
        got = PR.words(*one, windows)
        assert sorted(q[0] for q in got) == sorted(q[0] for q in W)
        at = [PR._box(p, BP.wide(t, h), h, r).buffer(-1.4) for t, p, h, r in got]
        grain = [LineString(P) for k, P, _ in one[0] if k == "GRAIN"]
        assert all(any(w.contains(b) for w in windows) for b in at) and not any(b.intersects(c) for i, b in enumerate(at) for c in [*at[:i], *grain])


@pytest.mark.parametrize("verb,job", [("vest", {"chest_mm": 1000}), ("skirt", {"waist_mm": 760}), ("skirt", {"waist_mm": 980, "length_mm": 780, "flare_mm": 400})])
def test_the_copy_shop_sheets_hold_whole_pieces_apart(verb, job):
    from shapely.affinity import rotate, translate
    from shapely.geometry import Polygon, box

    from phlasma.garment import block_print as PR
    *_, drawn, _ = _pattern(verb, job)
    shapes = [Polygon(L[0][1]) for L, _, _ in drawn]
    place, sheets = PR.pack(shapes, PR.PAPER["cm"]["roll"])
    on = [(n, translate(rotate(g, a, origin=(0, 0)), x, y)) for g, (n, a, x, y) in zip(shapes, place)]
    assert all(box(0, 0, *sheets[n]).buffer(-14).contains(g) for n, g in on) and all(g.distance(h) > 7 for i, (n, g) in enumerate(on) for m, h in on[:i] if m == n)
    assert all(w <= PR.WIDEST for w, _ in sheets) and PR.pack([box(0, 0, 1500, 1500)], (841.0, 1189.0)) is None


def test_type_is_as_wide_as_the_font_says():
    """measured in the two font files that go into the PDF"""
    import os
    ttf = pytest.importorskip("fontTools.ttLib")

    from phlasma.cad import sheet as S
    from phlasma.garment import block_pattern as BP
    for key, kind in (("R", str), ("B", BP.Name)):
        f = ttf.TTFont(os.path.join(S.FONTS, S.TTF[key]))
        cmap, adv, em = f.getBestCmap(), f["hmtx"], f["head"].unitsPerEm
        for t in ("Front left", "Cut 2 in leather, grain along the arrow", "100 \u00d7 100 mm"):
            assert BP.wide(kind(t), 5.0) == pytest.approx(sum(adv[cmap[ord(c)]][0] for c in t) / em * 1.35 * 5.0, rel=0.005)


@pytest.mark.parametrize("unit", ["cm", "in"])
@pytest.mark.parametrize("verb,job", [("vest", {"chest_mm": 1000}), ("skirt", {"waist_mm": 760})])
def test_the_pattern_is_in_our_type_and_no_sheets_name_lies_on_a_line(tmp_path, verb, job, unit):
    from shapely.geometry import LineString, Polygon, box

    from phlasma.garment import block_print as PR
    BP, *_, drawn, _ = _pattern(verb, job)
    PR.write_pdf(tmp_path / "a.pdf", drawn, "Title", ["One"], unit=unit)
    PR.write_large(tmp_path / "b.pdf", drawn, "Title", unit)
    for f in ("a.pdf", "b.pdf"):
        raw = (tmp_path / f).read_bytes()
        assert b"DMSans" in raw and b"SpaceGrotesk" in raw and raw.count(b"/FontFile2") == 2 and b"Helvetica" not in raw
    tile = PR.PAPER[unit]["tile"]
    place, tiles = PR.nest([Polygon(L[0][1]) for L, _, _ in drawn], tile)
    cuts = [PR.turn(L[0][1], a) + [x, y] for (L, _, _), (a, x, y) in zip(drawn, place)]
    k = 0.055
    got = PR._labels(tiles, tile, cuts, k, np.zeros(2))
    assert [g[0] for g in got] == [f"{chr(65 + r)}{c + 1}" for r, c, *_ in tiles]
    lines = [LineString(np.vstack([P, P[:1]]) * k) for P in cuts]
    for w, at, h in got:
        half = BP.wide(w, h) / 2
        assert not any(box(at[0] - half, at[1] - h / 2, at[0] + half, at[1] + h / 2).intersects(q) for q in lines), w


def test_a_pattern_in_inches_says_inches(tmp_path):
    BP, pieces, seams, *_ = _pattern("vest", {"chest_mm": 1066.8})
    edges, key = BP.marks(pieces, seams, "in")
    assert all(t.endswith(" in") or t == "Dart" for p in pieces for *_, t in edges[p.name]) and BP.cm(946.15, "in") == "37 1/4 in" and BP.small(9.525, "in") == "3/8 in" and BP.cm(304.8, "in") == "12 in"
    say = " ".join([*BP.order("vest", pieces, 9.525, True, 400, 3.5, "in"), *(f"{r['spec']} {r['note']}" for r in BP.shopping("vest", pieces, 9.525, 1524, 700, True, "", "black", 0.5, 400, 9000, 0.8, "in"))])
    assert " cm" not in say and "3/8 in" in say and not re.search(r"\d+ mm(?! (?:thick|teeth))", say)


def test_pattern_svg_is_black_with_no_background_and_the_dxf_is_closed_in_mm(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    BP, pieces, *_, drawn, used = _pattern("vest", {"chest_mm": 1000})
    BP.write_svg(tmp_path / "p.svg", drawn, "Vest & co", 1500, used)
    s = (tmp_path / "p.svg").read_text()
    assert "<rect" not in s and "#fff" not in s.replace("background:#fff", "") and 'stroke="#000"' in s and "Vest &amp; co" in s and re.findall(r'<g id="(\w+)"', s) == ["CUT", "STITCH", "FOLD", "GRAIN", "NOTCH", "TEXT"]
    BP.write_dxf(tmp_path / "p.dxf", drawn, "Vest")
    d = ezdxf.readfile(tmp_path / "p.dxf")
    cut = [e for e in d.modelspace() if e.dxf.layer == "CUT"]
    assert d.units == ezdxf.units.MM and not d.audit().errors and len(cut) == sum(p.cut for p in pieces) and all(e.closed for e in cut)


# ---------------------------------------------------------------- solids
def test_step_files_carry_names_and_an_assembly_puts_parts_in_place(tmp_path):
    bd = pytest.importorskip("build123d")
    from phlasma.cad import deliver as DL
    DL.step(bd.Box(10, 20, 30), str(tmp_path / "a.step"), "Base plate")
    text = (tmp_path / "a.step").read_text()
    assert re.findall(r"PRODUCT\('([^']*)'", text) == ["Base plate"] and "=>" not in text and "COMPOUND" not in text
    back = bd.import_step(str(tmp_path / "a.step"))
    assert len(back.solids()) == 1 and back.is_valid and back.volume == pytest.approx(6000)
    at = [1, 0, 0, 50, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    DL.assembly(str(tmp_path / "all.step"), "Two boxes", [("Left", bd.Box(10, 10, 10), np.eye(4).ravel().tolist()), ("Right", bd.Box(10, 10, 10), at)])
    names = re.findall(r"PRODUCT\('([^']*)'", (tmp_path / "all.step").read_text())
    assert {"Two boxes", "Left", "Right"} <= set(names) and not any("=>" in n for n in names)
    box = bd.import_step(str(tmp_path / "all.step")).bounding_box()
    assert box.max.X == pytest.approx(55) and box.min.X == pytest.approx(-5)


# ---------------------------------------------------------------- the window's list, and the report
def _file(path, **kw):
    return {"name": path.split("/")[-1], "label": "x", "path": "out/" + path, "size": 1, "group": "make", **kw}


def test_files_are_grouped_by_what_they_are_for():
    from phlasma.app import handover as H
    v = {"verb": "clamp", "title": "C-clamp", "status": "verified", "parts": [{"id": "frame", "name": "Frame"}],
         "files": [_file(p) for p in ("frame.svg", "frame.pdf", "verify/report/report.html", "buy.csv", "assembly.step", "frame.step", "cut/profile.dxf", "frame.dxf")]}
    got = H.files(v)
    assert [(f["group"], f["label"]) for f in got] == [("cut", "DXF cutting file"), ("send", "STEP solid"), ("send", "PDF drawing"), ("send", "STEP made parts in place"), ("buy", "CSV shopping list"), ("proof", "HTML check report"), ("more", "SVG drawing"), ("more", "DXF drawing")]
    assert len({f["save_as"] for f in got}) == len(got) and set(H.FOLDER) == set(H.GROUPS)
    assert {f["group"] for f in H.files({**v, "status": "failed"})} == {"proof", "more"}          # nothing to cut, send or buy


def test_shopping_list_weighs_metal_only_where_there_is_some(tmp_path):
    from phlasma.app import handover as H
    (tmp_path / "buy.json").write_text(json.dumps([{"name": "Plate", "qty": 1, "spec": "13 mm", "kg": 0.637}, {"name": "Pin", "qty": 2}]))
    H.shopping(str(tmp_path))
    rows = (tmp_path / "buy.csv").read_text(encoding="utf-8-sig").splitlines()
    assert rows[0] == 'What,How many,Size and type,"Weight, kg",Note' and rows[1].startswith("Plate,1,13 mm,0.637") and rows[2].startswith("Pin,2,,,")


def test_report_says_what_the_window_says_tightest_first():
    from phlasma.assure import report as R
    def c(i, name, v, lim, short, status="pass"):
        return {"id": i, "name": name, "question": "Does it hold?", "status": status, "value": v, "limit": lim, "op": ">=", "unit": "x", "yes_no": False, "value_text": f"{v}\u00d7", "limit_text": f"at least {lim}\u00d7", "short": short, "source": "A book"}
    rows = [c("a", "Loose", 4.71, 2, "2.4\u00d7 what's needed"), c("b", "Tight", 2.1, 2, "1.05\u00d7 what's needed"), c("c", "Broken", 1, 2, "0.5\u00d7 what's needed", "fail")]
    rec = {"design": {"name": "x"}, "requirements": [{"id": q["id"], "text": q["name"], "status": "failed" if q["status"] == "fail" else "verified_simulated", "method": "", "result": {}} for q in rows]}
    page = R.to_html(rec, rows=rows, about=("A part", "as asked"), lines="<svg></svg>")
    order = [page.index(f"<h3>{n}</h3>") for n in ("Broken", "Tight", "Loose")]
    assert order == sorted(order) and page.index("<svg>") < order[0]
    assert "<span class=\"v\">2.4\u00d7 what's needed</span>" in page.replace("&#x27;", "'") and "Yes: 4.71\u00d7, at least 2\u00d7 needed" in page
    assert "Evidence record" not in page and "no sealed record" in page          # nothing was sealed, and it says so


@pytest.mark.parametrize("m,N", [(1.5, 20), (2.0, 18), (1.0, 60)])
def test_gear_span_is_the_one_measured_on_the_drawn_teeth(m, N):
    from phlasma.cad import gear_profile as GP, spur_gear as SG
    k, W = SG.span(m, N)
    P = np.array(GP.cut_outline(m, N))
    a, half = np.degrees(np.arctan2(P[:, 1], P[:, 0])), 180.0 / N
    R = np.hypot(*P.T)
    tooth = float(a[(R > R.max() - 1e-6) & (np.abs(a) <= half + 1e-6)].mean()) if ((R > R.max() - 1e-6) & (np.abs(a) <= half + 1e-6)).any() else half          # the middle of a tooth
    mid = np.radians(tooth + (k - 1) * half)          # the middle of k teeth in a row
    u = (np.degrees(np.arctan2(P @ [-np.sin(mid), np.cos(mid)], P @ [np.cos(mid), np.sin(mid)])))
    across = (P @ [-np.sin(mid), np.cos(mid)])[(np.abs(u) <= k * half) & (R > m * (N / 2 - 1))]
    assert np.ptp(across) == pytest.approx(W, abs=0.01)


@pytest.mark.parametrize("m,a,b", [(1.0, 17, 51), (2.0, 20, 40), (5.0, 18, 90)])
def test_a_pair_of_gears_has_the_play_its_sheet_states(m, a, b):
    """0.04 modules on average, 0.03 to 0.05: Jones and Ryffel, Gear Design Simplified, 3rd ed., p. 20, as quoted in https://en.wikipedia.org/wiki/Backlash_(engineering)"""
    from phlasma.cad import gear_profile as GP, spur_gear as SG
    from phlasma.cad.sheet import width
    assert (GP.BACKLASH_LEAST, GP.BACKLASH, GP.BACKLASH_MOST) == (0.03, 0.04, 0.05)
    got = SG.mesh_check(m, a, b)
    assert got["backlash_mm"] == pytest.approx(0.04 * m, abs=0.004 * m) and got["max_overlap_fraction"] == 0          # the chords of the drawn flanks add a little
    assert got["thickness_ratio"] == pytest.approx(1, abs=0.003)
    said = dict(SG.tooth_table(m, a, b))
    assert said["Backlash of the pair"] == f"{0.04 * m:.3g} mm" and said["Backlash allowed"] == f"{0.03 * m:.3g} to {0.05 * m:.3g} mm"
    assert all(width(str(v), 3.0) < 29 for v in said.values())          # the table's second column on the sheet


def test_a_gears_cutting_file_has_true_arcs_for_the_bore(tmp_path):
    """a polygon for a bore has flats the shop must ream out; the bulge arcs must lie on the circle itself and close on the key seat"""
    ezdxf = pytest.importorskip("ezdxf")
    import math
    from ezdxf.math import bulge_to_arc
    from phlasma.cad import buildable as B, deliver as DL, spur_gear as SG
    for d, k in ((10.0, {"b": 3, "t2": 1.4}), (40.0, {"b": 12, "t2": 3.3})):
        w = {"shaft_mm": d, "key": k}
        path = DL.cut_file(str(tmp_path / f"{d:g}" / "profile.dxf"), [([(-60, -60), (60, -60), (60, 60), (-60, 60)], "CUT_OUTER"), (SG.bore_cut(w), "CUT_INNER")])
        e = ezdxf.readfile(path).modelspace().query('LWPOLYLINE[layer=="CUT_INNER"]')[0]
        v = list(e.get_points("xyb"))
        arcs = [bulge_to_arc(v[i][:2], v[(i + 1) % len(v)][:2], v[i][2]) for i in range(len(v)) if v[i][2]]
        assert len(v) <= 8 and len(arcs) == 4
        for c, a0, a1, r in arcs:
            assert r == pytest.approx(d / 2, abs=1e-6) and tuple(c) == pytest.approx((0, 0), abs=1e-6)
        seat = k["b"]
        below = d / 2 - math.sqrt(d * d / 4 - seat * seat / 4)
        half = math.asin(seat / d)
        want = math.pi * d * d / 4 + seat * (k["t2"] + below) - (d * d / 4) * (half - math.sin(half) * math.cos(half))
        assert B.dxf_outline(path).interiors and 14400 - B.dxf_outline(path).area == pytest.approx(want, rel=2e-3)


def test_folders_in_the_export_are_numbered_without_a_gap():
    from phlasma.app import handover as H
    assert list(H.folders(g for g in ["more", "buy", "send", "proof", "send"]).values()) == ["1 Send to a shop", "2 Buy", "3 Keep with it", "More formats"]


def test_plate_stock_has_room_to_cut_and_its_cutting_file_shows_the_holes(tmp_path):
    bd, ezdxf = pytest.importorskip("build123d"), pytest.importorskip("ezdxf")
    from phlasma.cad import deliver as DL
    s = bd.Box(100, 60, 10) - bd.Pos(20, 10, 0) * bd.Cylinder(2.5, 10) - bd.Pos(20, 10, 4) * bd.Cylinder(5, 2) - bd.Pos(-30, 0, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(2, 60)
    got = DL.stock(s, "6061_T6", 10)
    assert got["say"] == "10 mm thick, 120 x 80 mm" and "our choice" in got["spare"]
    path = DL.cut_file(str(tmp_path / "cut" / "p.dxf"), [([(-50, -30), (50, -30), (50, 30), (-50, 30)], "CUT_OUTER")])
    guide = str(tmp_path / "p.holes.dxf")
    assert DL.hole_marks(path, s, guide) == 2
    assert {e.dxf.layer for e in ezdxf.readfile(path).modelspace()} == {"CUT_OUTER"}          # nothing in the cutting file that isn't cut
    m = ezdxf.readfile(guide).modelspace()
    c = m.query('CIRCLE[layer=="DRILL"]')
    assert len(c) == 1 and c[0].dxf.radius == pytest.approx(2.5) and tuple(c[0].dxf.center)[:2] == pytest.approx((20, 10)) and len(m.query('LINE[layer=="CENTRE"]')) == 3
    assert len(m.query('*[layer=="CUT_OUTER"]')) == 1


def test_the_reports_picture_stands_up_with_its_bought_parts_and_hides_what_is_behind():
    """the clamp lay on its side without its knobs: everything the window shows solid is drawn, seen from the window's own side"""
    bd = pytest.importorskip("build123d")
    import numpy as np
    from phlasma.app import handover as H
    d, up = H.eye("clamp", (100, 150, 16))
    assert up == (0, 1, 0) and d[0] < 0 < d[1] and d[2] > 0.5
    box = bd.Box(20, 20, 20)
    v, f = box.tessellate(0.1, 0.1)
    mesh = (np.array([[p.X, p.Y, p.Z] for p in v]), np.array(f), None)
    at = lambda x, y, z: [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1]
    strokes = lambda *parts: H.lines([{"id": str(i), "solid": s, "pose": p, **kw} for i, (s, p, kw) in enumerate(parts)], "clamp").count("M")
    one = strokes((box, at(0, 0, 0), {}))
    assert one == 9          # a cube from a corner: nine edges, three behind
    assert strokes((box, at(0, 0, 0), {}), (mesh, at(0, 60, 0), {"shown": "context"})) == 18
    assert strokes((box, at(0, 0, 0), {}), (mesh, at(0, 60, 0), {"context": True})) == 9
    big = bd.Box(80, 80, 4)
    assert strokes((big, at(0, 0, 40), {}), (box, at(0, 0, 0), {})) == 9          # the cube stands behind the plate


def test_brackets_round_a_fraction_are_as_tall_as_it():
    from phlasma.assure import typeset as T
    h, s, *_ = T.formula("F * (T + a / 2)")
    assert '<span class="brk"><b>(</b>' in h and s == "F (T + a / 2)"
    assert "brk" not in T.formula("F * (T + a)")[0]


def test_the_folder_is_named_after_the_part():
    from phlasma.app import handover as H
    mm = {"summary": "width 80 mm, depth 120 mm, hole diameter 6 mm", "version": 1}
    assert H.zip_name({"title": "Angle bracket", "verb": "make"}, mm) == "Angle bracket, 120 x 80 mm.zip"
    assert H.zip_name({"title": "Screw jack", "verb": "screw_jack"}, {"summary": "speed 5 mm/s, stroke 150 mm, load 5 N", "version": 3}) == "Screw jack, speed 5 mm-s, stroke 150 mm, version 3.zip"
    assert H.zip_name({"verb": "spur_gear"}, {}) == "Spur gear.zip"


def test_a_cutting_file_can_be_looked_at(tmp_path):
    pytest.importorskip("ezdxf")
    from phlasma.app import handover as H
    from phlasma.cad import deliver as DL
    path = DL.cut_file(str(tmp_path / "cut" / "p.dxf"), [([(0, 0), (100, 0), (100, 50), (0, 50)], "CUT_OUTER")])
    svg = H.seen(path)
    assert svg.startswith("<svg") and 'viewBox="0 0 112.000 62.000"' in svg
    (tmp_path / "bad.dxf").write_text("nothing")
    assert H.seen(str(tmp_path / "bad.dxf")) is None and H.seen(str(tmp_path / "x.step")) is None


def test_a_cutting_file_says_which_holes_it_leaves_out():
    from phlasma.app import handover
    say = lambda *todo, verb="make": handover._lacks({"verb": verb, "todo": list(todo)}, "Plate")
    assert say("If you saw the outline by hand, drill 4 holes 5 mm across, right through.") == ""
    assert say("Drill 1 hole 12 mm across, 5 mm deep.").startswith("One hole isn") and say("Drill 2 holes 5 mm, 6 mm deep, and tap them M6.").startswith("2 holes aren")
    assert say(verb="clamp").startswith("The holes aren")


def test_teeth_are_not_sent_to_a_laser_and_files_of_one_kind_have_names():
    from phlasma.app import handover as H
    got = {f["name"]: f for f in H.files({"verb": "spur_gear", "title": "Gears", "status": "verified", "parts": [{"id": "gear", "name": "Gear"}], "files": [_file("cut/gear/teeth.dxf"), _file("gear.step"), _file("sealed_record.json")]})}
    assert got["teeth.dxf"]["group"] == "send" and "hobbed or wire cut" in got["teeth.dxf"]["about"] and "laser" not in got["teeth.dxf"]["about"]
    assert got["sealed_record.json"]["part"] == "Check data"


def test_leather_is_counted_in_hides():
    from phlasma.garment import block_pattern as BP
    assert BP.hides(1500, 1230)[0] == "1 whole cowhide" and "150.0 x 180.0 cm" in BP.hides(1500, 1230)[1] and BP.hides(1500, 2000)[0] == "2 whole cowhides"
