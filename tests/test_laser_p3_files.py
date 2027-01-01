"""laser_p3 against foreign files and a foreign renderer: DXF and SVG import, file-level tampering, Chromium's picture of the SVG, ezdxf's view of the DXF, the nest, slats and tabs (simulation only, nothing cut).
All shapes are invented; no project drawing is copied here."""
import copy
import json
import math
import os
import shutil
import subprocess

import ezdxf
import numpy as np
import pytest
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from phlasma.cad import laser_import as I
from phlasma.cad import laser_nest as N
from phlasma.cad import laser_p3 as M
from phlasma.core.jobs import BadJob

quiet = lambda *a: None                                                                    # noqa: E731
SHEET = {"w_mm": 200, "h_mm": 120, "grain": None, "margin_mm": 5}
JOB = {"material": "walnut", "thickness_mm": 3.0, "kerf_mm": 0.2, "gap_mm": 4.0, "sheet": {**SHEET, "grain": "x"},
       "parts": [{"name": "a", "outline": {"rrect": [0, 0, 80, 50, 6]}, "holes": [{"circle": [20, 25, 6]}, {"slot": [45, 25, 60, 25, 5]}], "score": [[[10, 6], [70, 6]]], "engrave": [[[30, 30], [38, 30], [34, 40]]], "grain": "along"},
                 {"name": "b", "outline": [[0, 0], [40, 0], [40, 30], [25, 30], [25, 18], [20, 18], [20, 30], [0, 30]], "grain": "along"}]}
L_SHAPE = [(0, 0), (40, 0), (40, 10), (15, 10), (15, 30), (0, 30)]                         # no symmetry: a mirrored import shows


def dxf(tmp_path, draw, units=4, name="in.dxf"):
    d = ezdxf.new("R2010", units=units)
    draw(d, d.modelspace())
    d.saveas(tmp_path / name)
    return str(tmp_path / name)


def svg(tmp_path, body, head='width="100mm" height="60mm" viewBox="0 0 100 60"', name="in.svg"):
    (tmp_path / name).write_text(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" {head}>{body}</svg>')
    return str(tmp_path / name)


def shape(p):
    return Polygon(M.flatten(p["outline"], True), [M.flatten(h, True) for h in p["holes"]])


def same(a, b, tol=0.005):
    a, b = (affinity.translate(g, -g.bounds[0], -g.bounds[1]) for g in (a, b))
    return a.symmetric_difference(b).buffer(-tol).is_empty and abs(a.area - b.area) < tol * b.length


def run(tmp_path, **job):
    r = M.laser_p3({**JOB, "sheet": {"w_mm": 300, "h_mm": 200, "margin_mm": 5}, **job}, str(tmp_path / "out"), quiet)
    return r, {c for c, v in r["checks"].items() if not v["pass"]}


# ---------------------------------------------------------------- DXF import
def test_dxf_every_curve_kind(tmp_path):
    def draw(d, m):
        m.add_lwpolyline([(0, 0, 0), (60, 0, 1), (60, 40, 0), (0, 40, 0)], format="xyb", close=True)
        m.add_ellipse((15, 20), major_axis=(8, 0), ratio=0.5)
        m.add_spline_control_frame([(30, 10), (40, 10), (40, 30), (30, 30), (28, 20), (30, 10)])
        m.add_polyline2d([(50, 15), (55, 15), (55, 20), (50, 20)], close=True)
        m.add_circle((68, 20), 4)
    (p,), n = I.read_file(dxf(tmp_path, draw))
    g = shape(p)
    assert len(p["holes"]) == 4 and abs(Polygon(g.exterior).area - (2400 + math.pi * 200)) < 0.05 and sum(abs(Polygon(h).area - math.pi * 32) < 0.1 for h in g.interiors) == 1
    assert sum(abs(v[2]) > 0 for v in p["outline"]) == 1 and not n["duplicates_dropped"]
    r, bad = run(tmp_path, parts=[{"name": "p", "file": str(tmp_path / "in.dxf")}])
    assert not bad


def test_dxf_loose_lines_any_order_and_direction(tmp_path):
    e = list(zip(L_SHAPE, L_SHAPE[1:] + L_SHAPE[:1]))
    e = [e[3], e[0][::-1], e[5], e[2][::-1], e[1], e[4][::-1]]
    (p,), _ = I.read_file(dxf(tmp_path, lambda d, m: [m.add_line(*s) for s in e]))
    assert same(shape(p), Polygon(L_SHAPE)) and len(p["outline"]) == 6


@pytest.mark.parametrize("units,k", [(1, 25.4), (5, 10.0), (4, 1.0), (9, 0.0254)])
def test_dxf_units(tmp_path, units, k):
    (p,), _ = I.read_file(dxf(tmp_path, lambda d, m: m.add_lwpolyline(L_SHAPE, close=True), units))
    assert shape(p).bounds == pytest.approx((0, 0, 40 * k, 30 * k))


def test_dxf_unit_refusals(tmp_path):
    f = dxf(tmp_path, lambda d, m: m.add_circle((0, 0), 1), 0)
    with pytest.raises(BadJob, match="states no unit"):
        I.read_file(f)
    assert shape(I.read_file(f, units="in")[0][0]).bounds[2] == pytest.approx(25.4)
    with pytest.raises(BadJob, match="says mm but the job says in"):
        I.read_file(dxf(tmp_path, lambda d, m: m.add_circle((0, 0), 1)), units="in")
    with pytest.raises(BadJob, match="unit code 10"):
        I.read_file(dxf(tmp_path, lambda d, m: m.add_circle((0, 0), 1), 10))


def test_dxf_blocks_turned_scaled_and_mirrored(tmp_path):
    def draw(d, m):
        b = d.blocks.new("SIDE")
        b.add_lwpolyline([*[(*p, 0) for p in L_SHAPE[:-1]], (0, 30, 0.2)], format="xyb", close=True)
        b.add_circle((7, 7), 2)
        m.add_blockref("SIDE", (100, 0), dxfattribs={"rotation": 90})
        m.add_blockref("SIDE", (200, 0), dxfattribs={"xscale": -1})
        m.add_blockref("SIDE", (0, 100), dxfattribs={"xscale": 2, "yscale": 1})
    ps, _ = I.read_file(dxf(tmp_path, draw))
    b = [(0, 0, 0.0), (40, 0, 0.0), (40, 10, 0.0), (15, 10, 0.0), (15, 30, 0.0), (0, 30, 0.2)]
    g = Polygon(M.flatten(b, True), [M.flatten(M.contour({"circle": [7, 7, 2]})[0], True)])
    want = [affinity.scale(g, 2, 1), affinity.scale(g, -1, 1), affinity.rotate(g, 90)]
    got = [shape(p) for p in ps]
    assert len(got) == 3 and all(p["label"] == "SIDE" for p in ps) and all(sum(same(a, b) for b in got) == 1 for a in want)
    assert not any(same(g, b) for b in got)                                                 # the plain one isn't there
    job = [n for n, _ in M._parts({"name": "x", "file": str(tmp_path / "in.dxf")}, ".")[0]]
    assert len(set(job)) == 3 and job[0] == "x_SIDE"


def test_dxf_mirrored_extrusion(tmp_path):
    """CAD writes a mirrored arc as the plain one with extrusion 0,0,-1; reading the numbers alone puts it on the wrong side"""
    def draw(d, m):
        m.add_lwpolyline([(-10, 0, 0), (-50, 0, 0), (-50, 20, 0), (-10, 30, 0)], format="xyb", close=True)
        m.add_circle((20, 10), 3, dxfattribs={"extrusion": (0, 0, -1)})
        m.add_lwpolyline([(30, 5, 1), (30, 12, 0), (40, 12, 0), (40, 5, 0)], format="xyb", close=True, dxfattribs={"extrusion": (0, 0, -1)})
    (p,), _ = I.read_file(dxf(tmp_path, draw))
    g = shape(p)
    assert len(g.interiors) == 2 and not g.contains(Point(-20, 10)) and g.contains(Point(-32, 8.5)) and not g.contains(Point(-35, 8.5))
    with pytest.raises(BadJob, match="tilted"):
        I.read_file(dxf(tmp_path, lambda d, m: m.add_circle((20, 10), 3, dxfattribs={"extrusion": (0, 0.6, 0.8)})))


@pytest.mark.parametrize("gap,ok", [(0.005, True), (0.05, False), (0.3, False), (3.0, False)])
def test_gaps(tmp_path, gap, ok):
    def draw(d, m):
        m.add_line((0, 0), (40, 0)), m.add_line((40, 0), (40, 30)), m.add_line((40, 30), (0, 30)), m.add_line((0, 30), (0, gap))
    f = dxf(tmp_path, draw)
    if ok:
        assert shape(I.read_file(f)[0][0]).area == pytest.approx(1200, abs=0.2)
        return
    with pytest.raises(BadJob, match=rf"open outline at \(.*{gap:.3f} mm away"):
        I.read_file(f)
    if gap <= I.MAX_GAP:
        (p,), n = I.read_file(f, join_gap_mm=0.5)
        assert n["gaps_joined"] == 1 and shape(p).area == pytest.approx(1200, abs=0.2)
    else:
        with pytest.raises(BadJob, match="open outline"):
            I.read_file(f, join_gap_mm=0.5)


def test_duplicates_are_dropped_and_counted(tmp_path):
    def draw(d, m):
        for a, b in zip(L_SHAPE, L_SHAPE[1:] + L_SHAPE[:1]):
            m.add_line(a, b)
        m.add_line(L_SHAPE[1], L_SHAPE[0]), m.add_line((3, 3), (3, 3))
        m.add_circle((7, 7), 2), m.add_arc((7, 7), 2, 90, 450 - 1e-9), m.add_circle((7.001, 7), 2)
        m.add_lwpolyline(L_SHAPE[2:] + L_SHAPE[:2], close=True)
    (p,), n = I.read_file(dxf(tmp_path, draw))
    assert len(p["holes"]) == 1 and n["duplicates_dropped"] == 4 and n["zero_length_dropped"] == 1
    _, bad = run(tmp_path, parts=[{"name": "p", "file": str(tmp_path / "in.dxf")}])
    assert not bad


def _square(m, **k):
    m.add_lwpolyline([(0, 0), (40, 0), (40, 30), (0, 30)], close=True, **k)


@pytest.mark.parametrize("draw,msg", [
    (lambda d, m: (_square(m), m.add_line((40, 0), (40, 15))), "open outline at"),                                                       # half an edge drawn twice
    (lambda d, m: [m.add_line(*s) for s in [((0, 0), (40, 0)), ((40, 0), (40, 30)), ((40, 30), (0, 0)), ((40, 0), (60, 5)), ((60, 5), (40, 30))]], "line ends meet"),
    (lambda d, m: m.add_lwpolyline([(0, 0), (40, 30), (40, 0), (0, 30)], close=True), "crosses or touches itself"),
    (lambda d, m: (_square(m), m.add_circle((40, 15), 5)), "two outlines cross"),
    (lambda d, m: m.add_line((0, 0, 0), (10, 0, 5)), "runs in z"),
    (lambda d, m: (_square(m), m.add_text("A")), "TEXT on layer 0 isn't line work"),
    (lambda d, m: (_square(m), m.add_line((5, 5), (20, 5), dxfattribs={"layer": "bend"})), r"say what these layers are: 0 \(1\), bend \(1\)"),
    (lambda d, m: (d.layers.add("cut"), d.layers.add("cut_old").off(), _square(m, dxfattribs={"layer": "cut"}), m.add_circle((9, 9), 2, dxfattribs={"layer": "cut_old"})), r"cut_old \(hidden\)"),
    (lambda d, m: (_square(m, dxfattribs={"color": 1}), m.add_circle((9, 9), 2, dxfattribs={"color": 5})), r"0:1 \(1\), 0:5 \(1\)"),
    (lambda d, m: (d.layouts.get("Layout1").add_circle((0, 0), 5)), "paper space"),
    (lambda d, m: m.add_3dface([(0, 0), (1, 0), (1, 1)]), "3DFACE on layer 0"),
    (lambda d, m: None, "no closed outline"),
    (lambda d, m: m.add_blockref("GONE", (0, 0)), "missing or an external reference")])
def test_dxf_refusals_say_why(tmp_path, draw, msg):
    with pytest.raises(BadJob, match=msg):
        I.read_file(dxf(tmp_path, draw))


def test_layers_become_operations(tmp_path):
    def draw(d, m):
        _square(m, dxfattribs={"layer": "CUT"})
        m.add_line((5, 5), (20, 5), dxfattribs={"layer": "bend"}), m.add_circle((30, 15), 3, dxfattribs={"layer": "logo"}), m.add_text("A", dxfattribs={"layer": "notes"})
    f = dxf(tmp_path, draw)
    r, bad = run(tmp_path, parts=[{"name": "p", "file": f, "layers": {"BEND": "score", "logo": "engrave", "notes": "ignore"}}])
    assert not bad and [p["layer"] for p in M.read_svg(r["outputs"]["svg_1"])["paths"]] == ["ENGRAVE", "SCORE", "CUT_D0"] and r["metrics"]["imports"][0]["ignored_layers"] == ["notes"]
    with pytest.raises(BadJob, match="isn't inside any one part"):
        I.read_file(dxf(tmp_path, lambda d, m: (_square(m, dxfattribs={"layer": "CUT"}), m.add_line((35, 5), (50, 5), dxfattribs={"layer": "bend"}))), layers={"bend": "score"})


def test_many_parts_and_a_part_in_a_hole(tmp_path):
    def draw(d, m):
        m.add_circle((50, 50), 40), m.add_circle((50, 50), 30), m.add_circle((50, 50), 10), m.add_circle((50, 50), 5), m.add_lwpolyline([(100, 0), (140, 0), (140, 20), (100, 20)], close=True)
    ps, _ = I.read_file(dxf(tmp_path, draw))
    assert sorted(len(p["holes"]) for p in ps) == [0, 1, 1]
    r, bad = run(tmp_path, parts=[{"name": "p", "file": str(tmp_path / "in.dxf"), "qty": 2}])
    assert not bad and r["metrics"]["parts"] == 6 and r["metrics"]["sheets"] == 1


def test_kerf_already_in_the_file_is_taken_off(tmp_path):
    f = dxf(tmp_path, lambda d, m: (m.add_lwpolyline([(-.1, -.1), (40.1, -.1), (40.1, 30.1), (-.1, 30.1)], close=True), m.add_circle((20, 15), 4.9)))
    p = M._parts({"name": "p", "file": f, "kerf_in_file_mm": 0.2}, ".")[0][0][1]
    assert p["poly"].bounds == pytest.approx((0, 0, 40, 30), abs=1e-6) and [r for _, _, r in p["arcs"]] == pytest.approx([5.0])
    r, bad = run(tmp_path, parts=[{"name": "p", "file": f, "kerf_in_file_mm": 0.2}])
    assert not bad and 'r="4.9"' in open(r["outputs"]["svg_1"]).read()


def test_bigger_than_the_bed_is_refused_by_name_and_size(tmp_path):
    job = {**JOB, "parts": [{"name": "ok", "outline": [[0, 0], [50, 0], [50, 50], [0, 50]]}, {"name": "base", "outline": [[0, 0], [520, 0], [520, 848], [0, 848]]}, {"name": "rail", "outline": [[0, 0], [30, 0], [30, 500], [0, 500]], "grain": "along"}]}
    with pytest.raises(BadJob, match=r"915 x 458 mm.*base is 520\.0 x 848\.0 mm; rail is 30\.0 x 500\.0 mm \(grain along"):
        M.laser_p3(job, str(tmp_path), quiet)
    with pytest.raises(BadJob, match=r"edge is 915\.0 x 20\.0 mm"):                       # the beam needs 915.2
        M.laser_p3({**JOB, "parts": [{"name": "edge", "outline": [[0, 0], [915, 0], [915, 20], [0, 20]]}]}, str(tmp_path), quiet)


def test_do_not_cut_note_is_respected(tmp_path):
    f = dxf(tmp_path, lambda d, m: _square(m))
    (tmp_path / "DO_NOT_CUT.md").write_text("waiting for a fitting")
    with pytest.raises(BadJob, match="DO_NOT_CUT.md"):
        run(tmp_path, parts=[{"name": "p", "file": f}])
    r, bad = run(tmp_path, parts=[{"name": "p", "file": f}], test_only=True)
    assert bad == {"released_for_cutting"} and "do not cut: released_for_cutting" in open(r["outputs"]["cut_sheet"]).read()


# ---------------------------------------------------------------- SVG import
def test_svg_every_path_command_against_svgelements(tmp_path):
    se = pytest.importorskip("svgelements")
    body = ('<g transform="translate(5,3) rotate(20 10 10)"><path fill="none" stroke="#f00" d="M0,0h30v5c5,0 5,5 0,5s-5,5 0,5q5,2 0,6t0,4a6 4 30 0 1-8,2A9,9 0 01 10 27l-4-4zm5,5 h5v5h-5z"/>'
            '<rect x="20" y="8" width="6" height="5" rx="1.5" fill="none" stroke="red"/></g>')
    f = svg(tmp_path, body)
    ps, _ = I.read_file(f)
    mine = unary_union([shape(p) for p in ps])
    k, polys = 25.4 / 96, []
    for e in se.SVG.parse(f, ppi=96).elements():
        if isinstance(e, se.Shape):
            for s in se.Path(e.d(transformed=True)).as_subpaths():
                pts = [s_.point(t) for s_ in se.Path(s) if not isinstance(s_, se.Move) for t in np.linspace(0, 1, 400)]
                polys.append(Polygon([(p.x * k, 60 - p.y * k) for p in pts]).buffer(0))
    polys.sort(key=lambda p: -p.area)
    theirs = polys[0]
    for p in polys[1:]:
        theirs = theirs.difference(p) if theirs.contains(p.representative_point()) else theirs.union(p)
    assert len(ps) == 1 and mine.symmetric_difference(theirs).buffer(-0.004).is_empty and abs(mine.area - theirs.area) < 0.5


def test_svg_skewed_ellipse_against_the_formula(tmp_path):
    (p,), _ = I.read_file(svg(tmp_path, '<ellipse cx="70" cy="40" rx="10" ry="6" stroke="rgb(255,0,0)" fill="none" transform="matrix(1 .3 -.2 1.1 0 -5)"/>'))
    w = np.linspace(0, 2 * np.pi, 20000)
    x, y = 70 + 10 * np.cos(w), 40 + 6 * np.sin(w)
    want = Polygon(np.column_stack([x - .2 * y, 60 - (.3 * x + 1.1 * y - 5)]))
    assert shape(p).symmetric_difference(want).buffer(-0.002).is_empty


def test_svg_is_not_mirrored_and_keeps_arcs(tmp_path):
    (p,), _ = I.read_file(svg(tmp_path, '<path fill="none" stroke="#000" d="M10,50 H50 V40 H25 V20 A5,5 0 0 0 20,15 H10 Z"/>'))
    g = shape(p)
    assert g.contains(Point(45, 15)) and not g.contains(Point(45, 40)) and g.contains(Point(12, 40)) and sum(abs(v[2]) > 0 for v in p["outline"]) == 1
    assert g.area == pytest.approx(40 * 10 + 15 * 25 - 25 * (1 - math.pi / 4), abs=0.01)


@pytest.mark.parametrize("head,units,k", [('width="100mm" height="60mm" viewBox="0 0 100 60"', None, 1), ('width="4in" height="2in" viewBox="0 0 288 144"', None, 25.4 / 72), ('width="10cm" height="6cm" viewBox="0 0 1000 600"', None, 0.1),
                                          ('width="288pt" height="144pt" viewBox="0 0 288 144"', None, 25.4 / 72), ('width="100mm" height="60mm"', None, 25.4 / 96), ('viewBox="0 0 100 60"', "px72", 25.4 / 72), ('width="100" height="60"', "in", 25.4)])
def test_svg_sizes(tmp_path, head, units, k):
    (p,), _ = I.read_file(svg(tmp_path, '<rect x="5" y="5" width="20" height="10" stroke="#000"/>', head), units=units)
    b = shape(p).bounds
    assert (b[2] - b[0], b[3] - b[1]) == pytest.approx((20 * k, 10 * k))


R = '<rect x="5" y="5" width="20" height="10" fill="none" stroke="#f00"/>'


@pytest.mark.parametrize("body,head,msg", [
    (R, 'width="100" height="60" viewBox="0 0 100 60"', "gives no real size"), (R, 'width="100%" height="100%" viewBox="0 0 100 60"', "gives no real size"), (R, 'width="100mm" height="61mm" viewBox="0 0 100 60"', "true size is unclear"),
    (R + '<circle cx="15" cy="10" r="2" stroke="blue" fill="none"/>', None, r"#0000ff \(1\), #ff0000 \(1\)"), (R + '<text x="5" y="5" stroke="#f00">A</text>', None, "text on layer #ff0000"), (R + '<image href="a.png" width="5" height="5"/>', None, r"say what these colours are: #ff0000 \(1\), image \(1\)"),
    (f'<clipPath id="c"><rect width="9" height="9"/></clipPath><g clip-path="url(#c)">{R}</g>', None, "clipped"), ('<path stroke="#f00" d="M0,0 L10,0 L10,10"/>', None, "open outline"), ('<path stroke="#f00" d="M0,0 L10,0 L10 Z"/>', None, "too few numbers"),
    (f'<style>g > rect{{stroke:#00f}}</style><g>{R}</g>', None, "CSS rule"), (R + '<g style="display:none"><circle cx="15" cy="10" r="2" stroke="#f00"/></g>', None, "hidden"), (f'<g transform="wobble(3)">{R}</g>', None, "transform"),
    ("<!DOCTYPE x>", None, "no closed outline|can't be read")])
def test_svg_refusals_say_why(tmp_path, body, head, msg):
    with pytest.raises(BadJob, match=msg):
        I.read_file(svg(tmp_path, body, *([head] if head else [])))


def test_svg_css_use_and_colour_names(tmp_path):
    body = '<style>.c{stroke:#F00;fill:none} .m{stroke:blue}</style><defs><circle id="h" class="c" r="2"/></defs>' + R + '<use xlink:href="#h" x="15" y="10"/><path class="m" d="M7,7H12"/>'
    ps, _ = I.read_file(svg(tmp_path, body), layers={"red": "cut", "#00f": "score"})
    assert len(ps) == 1 and len(ps[0]["holes"]) == 1 and len(ps[0]["score"]) == 1


# ---------------------------------------------------------------- foreign eyes on the written files
@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """two nested sheets' worth of features, with the designed parts as the judge gets them"""
    d, cap, real = tmp_path_factory.mktemp("made"), {}, M.expected
    mp = pytest.MonkeyPatch()
    mp.setattr(M, "expected", lambda *a: cap.setdefault("w", real(*a)))
    r = M.laser_p3(JOB, str(d), quiet)
    mp.undo()
    assert all(v["pass"] for v in r["checks"].values())
    return r["outputs"], cap["w"]


def designed_lines(want):
    k = want["kerf"] / 2
    rings = [Polygon(g) for p in want["parts"] for g in [p["poly"].exterior]] , [Polygon(h) for p in want["parts"] for h in p["poly"].interiors]
    return [g.buffer(k, join_style=2, mitre_limit=10).exterior for g in rings[0]] + [g.buffer(-k, join_style=2, mitre_limit=10).exterior for g in rings[1]] + list(want["score"]) + list(want["engrave"])


def chrome():
    return next((p for p in map(shutil.which, ("google-chrome", "chromium", "chromium-browser", "chrome")) if p), None)


def picture(path, out, W, H, zoom=4):
    """Chromium's own rendering at 96 * zoom pixels per inch: (ink as a bool array, mm per pixel)"""
    from PIL import Image
    page = os.path.join(out, "page.html")
    open(page, "w").write(f'<body style="margin:0;background:#fff"><img style="display:block" src="{os.path.basename(path)}">')
    png = os.path.join(out, "page.png")
    subprocess.run([chrome(), "--headless", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", f"--force-device-scale-factor={zoom}", f"--window-size={math.ceil(W * 96 / 25.4) + 2},{math.ceil(H * 96 / 25.4) + 2}", f"--screenshot={png}", "file://" + page],
                   check=True, capture_output=True, timeout=100)
    Image.MAX_IMAGE_PIXELS = None
    return np.asarray(Image.open(png).convert("RGB")).min(axis=2) < 200, 25.4 / 96 / zoom


def off_by(ink, px, lines, H):
    """largest distance in mm from a designed line to ink, and from ink to a designed line; engraved areas are filled, so ink inside them is left out by the caller"""
    from scipy.ndimage import distance_transform_edt
    draw = np.ones(ink.shape, bool)
    for l in lines:
        q = np.array([l.interpolate(s).coords[0] for s in np.arange(0, l.length, px / 2)])
        draw[np.clip(((H - q[:, 1]) / px).astype(int), 0, ink.shape[0] - 1), np.clip((q[:, 0] / px).astype(int), 0, ink.shape[1] - 1)] = False
    return float(distance_transform_edt(~ink)[~draw].max() * px), float(distance_transform_edt(draw)[ink].max() * px)


@pytest.mark.skipif(not chrome(), reason="no Chromium here")
def test_chromium_draws_the_designed_parts(tmp_path, made):
    outs, want = made
    W, H = want["sheet"]
    f = shutil.copy(outs["svg_1"], tmp_path / "s.svg")
    s = open(f).read().replace('fill="#00FF00"', 'fill="none"')                              # outline of the engraved area only
    open(f, "w").write(s)
    ink, px = picture(str(f), str(tmp_path), W, H)
    a, b = off_by(ink, px, designed_lines(want), H)
    assert a < 0.15 and b < 0.2                                                              # one pixel is 0.066 mm, the stroke 0.1 mm
    for bad, n in ((s.replace(f'width="{W:g}mm" height="{H:g}mm"', f'width="{W * .75}mm" height="{H * .75}mm"'), 5), (s.replace('r="5.9"', 'r="4.9"'), 0.5), (s.replace(f'viewBox="0 0 {W:g} {H:g}"', f'viewBox="0.5 0 {W:g} {H:g}"'), 0.3)):
        assert bad != s
        open(f, "w").write(bad)
        ink, px = picture(str(f), str(tmp_path), W, H)
        assert max(off_by(ink, px, designed_lines(want), H)) > n


def test_ezdxf_audit_and_geometry(made):
    from ezdxf import path as epath
    outs, want = made
    doc = ezdxf.readfile(outs["dxf_1"])
    au = doc.audit()
    assert not au.errors and not au.fixes and doc.header["$INSUNITS"] == 4
    got = unary_union([LineString([(p.x, p.y) for p in epath.make_path(e).flattening(0.001)]) for e in doc.modelspace()])
    lines = unary_union(designed_lines(want))
    assert got.difference(lines.buffer(0.01)).length < 1e-6 and lines.difference(got.buffer(0.01)).length < 1e-6
    assert affinity.translate(got, 0.03, 0).difference(lines.buffer(0.01)).length > 10        # and the comparison can fail


# ---------------------------------------------------------------- tampering only the file format can show
def tamper(made, tmp_path, fn):
    outs, want = made
    d = ezdxf.readfile(outs["dxf_1"])
    fn(d, list(d.modelspace()))
    d.saveas(tmp_path / "t.dxf")
    try:
        return {c for c, v in M.replay(M.read_dxf(str(tmp_path / "t.dxf")), want).items() if not v["pass"]}
    except ValueError as x:
        return {str(x)}


@pytest.mark.parametrize("fn,why", [
    (lambda d, e: None, None),
    (lambda d, e: (setattr(e[-1].dxf, "color", 5), e[-1].dxf.discard("true_color")), "layers_known"),                         # colour says another operation than the layer
    (lambda d, e: setattr(e[-1].dxf, "true_color", 0x0000FF), "layers_known"),
    (lambda d, e: (e[-1].dxf.discard("color"), e[-1].dxf.discard("true_color"), setattr(d.layers.get("CUT_D0").dxf, "true_color", 255), setattr(d.layers.get("CUT_D0").dxf, "color", 5)), "layers_known"),
    (lambda d, e: d.layers.get("CUT_D1").off(), "hidden"), (lambda d, e: d.layers.get("CUT_D1").freeze(), "hidden"), (lambda d, e: setattr(e[-1].dxf, "invisible", 1), "hidden"), (lambda d, e: setattr(e[-1].dxf, "extrusion", (0, 0, -1)), "mirrored"),
    (lambda d, e: setattr(e[-1].dxf, "layer", "CUT_D3"), "layers_known"),
    (lambda d, e: d.modelspace().add_entity(next(x for x in e if x.dxf.layer == "SCORE").copy()), "no_double_cuts")])
def test_dxf_tampering(made, tmp_path, fn, why):
    bad = tamper(made, tmp_path, fn)
    assert bad == set() if why is None else any(why in b for b in bad)


@pytest.mark.parametrize("attr", ['style="display:none"', 'visibility="hidden"', 'opacity="0"', 'class="x"', 'transform="scale(1)"', 'clip-path="url(#a)"'])
def test_svg_attribute_tampering(made, tmp_path, attr):
    s = open(made[0]["svg_1"]).read()
    (tmp_path / "t.svg").write_text(s.replace("<circle ", f"<circle {attr} "))
    with pytest.raises(ValueError, match="not expected"):
        M.read_svg(str(tmp_path / "t.svg"))


def mirrored(i, cx):
    return {**i, "verts": [(2 * cx - x, y, -b) for x, y, b in i["verts"]]}


def opened(i, g):
    return {**i, "closed": False, "verts": M._sub(i["verts"], True, 0.0, M._length(i["verts"], True) - g)}


def test_fuzz_every_path(tmp_path):
    """each harmful edit of each path, in both formats; what may pass is listed: a mirrored path that is its own mirror image, and moves that keep layer and order rules"""
    cap, real, plan = {}, M.expected, M._plan
    mp = pytest.MonkeyPatch()
    mp.setattr(M, "expected", lambda *a: cap.setdefault("w", real(*a)))
    mp.setattr(M, "_plan", lambda *a: cap.setdefault("p", plan(*a)))
    M.laser_p3(JOB, str(tmp_path), quiet)
    mp.undo()
    items, want, (W, H) = cap["p"][0], cap["w"], cap["w"]["sheet"]
    mv = lambda i, f: {**i, "verts": [(*f(x, y), b) for x, y, b in i["verts"]]}              # noqa: E731
    bad = {"all at 72/96": [mv(i, lambda x, y: (.75 * x, .75 * y)) for i in items], "all 1.001": [mv(i, lambda x, y: (1.001 * x, 1.001 * y)) for i in items], "sheet mirrored": [mirrored(i, W / 2) for i in items], "all moved 0.1": [mv(i, lambda x, y: (x + .1, y)) for i in items],
           "reversed": items[::-1], "part b mirrored": None}
    bx = [v[0] for i in items if i["part"] == "b" for v in i["verts"]]
    bad["part b mirrored"] = [mirrored(i, (min(bx) + max(bx)) / 2) if i["part"] == "b" else i for i in items]
    for k, it in enumerate(items):
        put = lambda *new, k=k: items[:k] + list(new) + items[k + 1:]                       # noqa: E731
        xs, ys = [v[0] for v in it["verts"]], [v[1] for v in it["verts"]]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        bad.update({f"{k} moved 0.05": put(mv(it, lambda x, y: (x + .035, y + .036))), f"{k} dropped": put(), f"{k} twice": put(it, it), f"{k} 1 % larger": put(mv(it, lambda x, y: (cx + 1.01 * (x - cx), cy + 1.01 * (y - cy))))})
        if it["closed"]:
            bad[f"{k} open by 0.3"] = put(opened(it, 0.3))
        for op in M.RANK:
            if op != it["op"]:
                bad[f"{k} as {op}"] = put({**it, "op": op})
        if it["op"] != "CUT_D0":
            bad[f"{k} last"] = items[:k] + items[k + 1:] + [it]
    passed = []
    for name, I2 in bad.items():
        for e, w, rd in (("svg", M.write_svg, M.read_svg), ("dxf", M.write_dxf, M.read_dxf)):
            r = M.replay(rd(w(I2, W, H, str(tmp_path / f"m.{e}"))), want)
            passed += [(name, e)] if all(v["pass"] for v in r.values()) else []
    assert len(bad) > 70 and passed == []


def test_sharp_tip_is_not_a_scale_error(tmp_path):
    """the mitred path overshoots a 20 degree tip by more than half a kerf; that is right, and a 0.1 % scale error still fails"""
    r, bad = run(tmp_path, parts=[{"name": "p", "outline": [[0, 0], [100, 15], [0, 30]]}])
    assert "true_scale" not in bad and r["checks"]["true_scale"]["files"]["sheet_1.svg"]["file_mm"][0] > 100.3


def test_path_too_close_to_the_sheet_edge(tmp_path):
    job = {"parts": [{"name": "p", "outline": [[0, 0], [80, 0], [80, 40], [0, 40]]}]}
    assert run(tmp_path, **job, sheet={"w_mm": 300, "h_mm": 200, "margin_mm": 0.5})[1] == {"no_thin_webs"}
    assert run(tmp_path, **job, sheet={"w_mm": 300, "h_mm": 200, "margin_mm": 1.5})[1] == set()


# ---------------------------------------------------------------- nest
def _pieces(rng, n):
    """L, U and plain boxes"""
    out = []
    for i in range(n):
        w, h = (float(v) for v in rng.uniform(20, 70, 2))
        p = [box(0, 0, w, h), box(0, 0, w, h).difference(box(.35 * w, .4 * h, w + 1, h + 1)), box(0, 0, w, h).difference(box(.3 * w, .3 * h, .7 * w, h + 1))][i % 3]
        out.append({"name": f"p{i}", "poly": p, "grain": ("along", "free")[i % 2]})
    return out


def test_nest_is_exact_deterministic_and_not_worse_than_greedy():
    from phlasma.cad.lasercut import nest as greedy
    ps, sh = _pieces(np.random.default_rng(3), 24), {"w_mm": 300, "h_mm": 200, "margin_mm": 5, "grain": "x"}
    a, b = N.nest(ps, sh, 0.2, 3.0), N.nest(ps, sh, 0.2, 3.0)
    assert [(q["name"], q["angle_deg"], q["geom"].wkb) for q in a[0]] == [(q["name"], q["angle_deg"], q["geom"].wkb) for q in b[0]] and a[1] == b[1]
    g = [q["geom"] for q in a[0]]
    assert min(p.distance(q) for i, p in enumerate(g) for q in g[i + 1:]) > 3.0 - 1e-6 and box(5, 5, 295, 195).buffer(1e-6).contains(unary_union(g))
    assert all(q["angle_deg"] in (0, 180) for q in a[0] if int(q["name"][1:]) % 2 == 0) and sorted([q["name"] for q in a[0]] + a[1]) == sorted(p["name"] for p in ps)
    old = greedy(ps, sh, 0.2, 3.0)[0]
    assert sum(p.area for p in g) > 1.05 * sum(q["geom"].area for q in old)


def test_nest_interlocks_and_uses_holes():
    u = box(0, 0, 90, 80).difference(box(20, 20, 70, 81))
    sh = {"w_mm": 100, "h_mm": 90, "margin_mm": 5}
    a = N.nest([{"name": "u", "poly": u, "grain": "free"}, {"name": "s", "poly": box(0, 0, 40, 50), "grain": "free"}], sh, 0.2, 3.0)
    assert not a[1]
    ring = [{"name": "r", "poly": box(0, 0, 90, 80).difference(box(10, 10, 80, 70)), "grain": "free"}] + [{"name": f"s{i}", "poly": box(0, 0, 28, 50), "grain": "free"} for i in range(2)]
    assert not N.nest(ring, sh, 0.2, 3.0)[1] and N.nest(ring, sh, 0.2, 3.0, holes=False)[1] == ["s0", "s1"]


# ---------------------------------------------------------------- slats and tabs
def test_small_parts_get_tabs_when_the_slat_pitch_is_known(tmp_path):
    parts = [{"name": "disc", "outline": {"circle": [0, 0, 15]}}, {"name": "big", "outline": [[0, 0], [120, 0], [120, 90], [0, 90]]}, {"name": "chip", "outline": [[0, 0], [20, 0], [20, 12], [0, 12]]}]
    r, bad = run(tmp_path, parts=parts, slats={"pitch_mm": 40})
    assert not bad and r["metrics"]["parts_with_tabs"] == 2 and r["metrics"]["smallest_part_side_mm"] == 12
    assert sum(not p["closed"] for p in M.read_svg(r["outputs"]["svg_1"])["paths"]) == 4
    r, bad = run(tmp_path, parts=[{**p, "tabs": None} for p in parts], slats={"pitch_mm": 40})
    assert bad == {"small_parts_held"} and r["checks"]["small_parts_held"]["parts"] == ["disc", "chip"]
    r, bad = run(tmp_path, parts=parts)
    assert not bad and r["metrics"]["slat_pitch_mm"] is None and "Slat spacing not checked" in open(r["outputs"]["cut_sheet"]).read() and "12.0 mm" in open(r["outputs"]["cut_sheet"]).read()
    with pytest.raises(BadJob, match="pitch_mm"):
        run(tmp_path, parts=parts, slats={"tabs": {"count": 1}})


def test_numbers_that_are_not_numbers(tmp_path):
    for v in (math.nan, math.inf):
        with pytest.raises(BadJob, match="isn't a number"):
            run(tmp_path, parts=[{"name": "p", "outline": [[0, 0], [v, 0], [10, 10]]}])
    with pytest.raises(BadJob, match="qty"):
        run(tmp_path, parts=[{"name": "p", "qty": 0, "outline": [[0, 0], [10, 0], [10, 10]]}])
