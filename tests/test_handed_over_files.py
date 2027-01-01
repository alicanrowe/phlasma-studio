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
    from shapely.affinity import translate
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union
    BP, *_, drawn, _ = _pattern(verb, job)
    shapes = [Polygon(L[0][1] + o) for L, _, o in drawn]
    place, tiles = BP.sheets(shapes)
    laid = [translate(g, *q) for g, q in zip(shapes, place)]
    windows = [box(x, y, x + BP.TILE[0], y + BP.TILE[1]) for _, _, x, y in tiles]
    assert unary_union(laid).difference(unary_union(windows)).area < 1e-6 and all(a.distance(b) > 1 for i, a in enumerate(laid) for b in laid[:i])
    assert min(unary_union(laid).intersection(w).area for w in windows) > 0.02 * windows[0].area
    for r, c, x, y in tiles:          # neighbours overlap by exactly LAP, so their crosses meet
        for r2, c2, x2, y2 in tiles:
            if (r2, c2) == (r, c + 1):
                assert x2 - x == pytest.approx(BP.TILE[0] - BP.LAP) and y2 == pytest.approx(y)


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
    assert [(f["group"], f["label"]) for f in got] == [("cut", "DXF cutting file"), ("send", "STEP solid"), ("send", "PDF drawing"), ("send", "STEP whole assembly"), ("buy", "CSV shopping list"), ("proof", "HTML check report"), ("more", "SVG drawing"), ("more", "DXF drawing")]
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
    P = np.array(GP.tooth_outline(m, N))
    a, half = np.degrees(np.arctan2(P[:, 1], P[:, 0])), 180.0 / N
    R = np.hypot(*P.T)
    tooth = float(a[(R > R.max() - 1e-6) & (np.abs(a) <= half + 1e-6)].mean()) if ((R > R.max() - 1e-6) & (np.abs(a) <= half + 1e-6)).any() else half          # the middle of a tooth
    mid = np.radians(tooth + (k - 1) * half)          # the middle of k teeth in a row
    u = (np.degrees(np.arctan2(P @ [-np.sin(mid), np.cos(mid)], P @ [np.cos(mid), np.sin(mid)])))
    across = (P @ [-np.sin(mid), np.cos(mid)])[(np.abs(u) <= k * half) & (R > m * (N / 2 - 1))]
    assert np.ptp(across) == pytest.approx(W, abs=0.01)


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
    assert DL.hole_marks(path, s) == 2
    m = ezdxf.readfile(path).modelspace()
    c = m.query('CIRCLE[layer=="DRILL"]')
    assert len(c) == 1 and c[0].dxf.radius == pytest.approx(2.5) and tuple(c[0].dxf.center)[:2] == pytest.approx((20, 10)) and len(m.query('LINE[layer=="CENTRE"]')) == 3
    assert len(m.query('*[layer=="CUT_OUTER"]')) == 1
