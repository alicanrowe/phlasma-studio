"""laser_p3: xTool P3 cut files. Every judge check has at least one broken file here that it must catch (simulation only, nothing cut)."""
import copy
import json
import math
import os

import numpy as np
import pytest

from phlasma.cad import laser_p3 as M
from phlasma.core.jobs import BadJob

EX = os.path.join(os.path.dirname(__file__), "..", "examples", "cad", "laser_p3")
quiet = lambda *a: None                                                                    # noqa: E731
JOB = {"material": "walnut", "thickness_mm": 3.0, "kerf_mm": 0.2, "gap_mm": 4.0, "sheet": {"w_mm": 200, "h_mm": 120, "grain": "x", "margin_mm": 5},
       "parts": [{"name": "a", "outline": {"rrect": [0, 0, 80, 50, 6]}, "holes": [{"circle": [20, 25, 6]}, {"slot": [45, 25, 60, 25, 5]}], "score": [[[10, 6], [70, 6]]], "engrave": [[[30, 30], [38, 30], [34, 40]]], "grain": "along"},
                 {"name": "b", "outline": [[0, 0], [40, 0], [40, 30], [25, 30], [25, 18], [15, 18], [15, 30], [0, 30]], "grain": "along"}]}


def plan(job, kerf=0.2, lead=0.0):
    """one sheet planned from a job, without writing: (items, want, W, H)"""
    lim = {**M.LIMITS, "min_web_mm": 0.5 * job["thickness_mm"], **job.get("limits", {})}
    flat = [{**M._part(s, "."), "name": s["name"], "grain": "along", "tabs": s.get("tabs")} for s in job["parts"]]
    for f in flat:
        f["path"] = M.kerf_path(f["poly"], kerf)
    W, H, x, parts = job["sheet"]["w_mm"], job["sheet"]["h_mm"], 8.0, []
    for f in flat:
        b = f["path"].bounds
        parts.append(M._place(f, [(0, x - b[0], 8.0 - b[1])]))
        x += b[2] - b[0] + job["gap_mm"]
    return M._plan(parts, kerf, lead, W, H, lim["min_skeleton_mm"])[0], M.expected(parts, W, H, job.get("kerf_mm", 0.2), lead, lim), W, H


def judge(tmp_path, items, want, W, H):
    s = M.replay(M.read_svg(M.write_svg(items, W, H, str(tmp_path / "x.svg"))), want)
    d = M.replay(M.read_dxf(M.write_dxf(items, W, H, str(tmp_path / "x.dxf"))), want)
    return s, d


def fails(r):
    return {c for c, v in r.items() if not v["pass"]}


@pytest.fixture(scope="module")
def good():
    return plan(JOB)


def moved(it, dx, dy):
    return {**it, "verts": [(x + dx, y + dy, b) for x, y, b in it["verts"]]}


# ---------------------------------------------------------------- whole verb
@pytest.mark.parametrize("name", ["box", "strap", "coupon", "coupon_leather"])
def test_examples_pass(tmp_path, name):
    r = M.laser_p3(json.load(open(os.path.join(EX, name + ".job.json"))), str(tmp_path), quiet)
    assert not [c for c, v in r["checks"].items() if not v["pass"]]
    assert set(r) == {"outputs", "checks", "metrics"} and all(os.path.exists(p) for p in r["outputs"].values())
    assert r["metrics"]["kerf_assumed"] and r["metrics"]["worst_outside_dimension_error_mm"] < 0.005
    cs = open(r["outputs"]["cut_sheet"]).read()
    assert "ASSUMED" in cs and "test first" in cs and "Kerf Offset at 0" in cs and r["metrics"]["time"]["total_seconds"] is None


def test_preview_is_black_without_text(tmp_path):
    from PIL import Image
    r = M.laser_p3(JOB, str(tmp_path), quiet)
    im = np.asarray(Image.open(r["outputs"]["png_1"]).convert("RGB"))
    assert tuple(im[0, 0]) == (0, 0, 0) and np.median(im) == 0
    assert "<text" not in open(r["outputs"]["svg_1"]).read()


def test_third_party_reader_agrees(tmp_path):
    """svgelements (MIT) and ezdxf see the same millimetres as the built-in readers"""
    se = pytest.importorskip("svgelements")
    import ezdxf
    from ezdxf import bbox
    r = M.laser_p3({**JOB, "lead_in_mm": 2.0}, str(tmp_path), quiet)
    mine = np.vstack([p["xy"] for p in M.read_svg(r["outputs"]["svg_1"])["paths"]])
    shp = [e for e in se.SVG.parse(r["outputs"]["svg_1"], ppi=96).elements() if isinstance(e, se.Shape)]
    b = np.array([e.bbox() for e in shp]) * 25.4 / 96
    assert abs(np.ptp(mine[:, 0]) - (b[:, 2].max() - b[:, 0].min())) < 0.01 and abs(np.ptp(mine[:, 1]) - (b[:, 3].max() - b[:, 1].min())) < 0.01
    e = bbox.extents(ezdxf.readfile(r["outputs"]["dxf_1"]).modelspace(), fast=False)
    assert abs(np.ptp(mine[:, 0]) - e.size.x) < 0.01 and abs(np.ptp(mine[:, 1]) - e.size.y) < 0.01


def test_finger_joints_mate():
    """along each corner the two freed-shape profiles fill the edge once: no overlap, and a gap of half the clearance at every finger side"""
    from shapely.geometry import LineString
    c, t = 0.1, 6.35
    P = {p["name"]: M._part(p, ".")["poly"] for p in M.finger_box(180, 110, 70, t, 12, c)}

    def on(name, a, b):
        g = P[name].intersection(LineString([a, b]))
        k = 1 if a[0] == b[0] else 0
        return sorted((s.bounds[k], s.bounds[k + 2]) for s in getattr(g, "geoms", [g]) if s.length > 1e-9)
    for span, one, two in ((70, on("front", (t / 2, 0), (t / 2, 70)), on("left", (t / 2, 0), (t / 2, 70))), (180, on("front", (0, t / 2), (180, t / 2)), on("bottom", (0, t / 2), (180, t / 2))),
                           (110, on("left", (0, t / 2), (110, t / 2)), on("bottom", (t / 2, 0), (t / 2, 110)))):
        m = sorted(one + two)
        gaps = [q[0] - p[1] for p, q in zip(m, m[1:])]
        assert len(m) >= 5 and gaps == pytest.approx([c / 2] * len(gaps), abs=1e-6)
        assert (m[0][0], span - m[-1][1]) == pytest.approx((t, t) if span == 110 else (0, 0), abs=1e-6)          # the corner cubes on the 110 mm edge belong to front and back


def test_coupon_recovers_kerf(tmp_path):
    """cut the gauge with a wrong assumed kerf: sweeping the real one and measuring gives the real one back"""
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    job = {**JOB, "parts": M.coupon(6.35), "kerf_mm": 0.2}
    items, want, W, H = plan({**job, "parts": [job["parts"][0]]})
    rd = M.read_svg(M.write_svg(items, W, H, str(tmp_path / "c.svg")))
    real = 0.31
    free = want["parts"][0]["poly"].buffer(5).difference(unary_union([LineString(p["xy"]).buffer(real / 2, quad_segs=32) for p in rd["paths"] if p["layer"].startswith("CUT")]))
    g = max((p for p in free.geoms if p.contains(want["parts"][0]["poly"].representative_point())), key=lambda p: p.area)
    sq, hole = g.bounds[2] - g.bounds[0], g.interiors[0].bounds[2] - g.interiors[0].bounds[0]
    assert abs(M.kerf_from_coupon(0.2, sq) - real) < 2e-3 and abs(M.kerf_from_coupon(0.2, hole_mm=hole) - real) < 2e-3


def test_grain_multi_sheet_time_and_refusals(tmp_path):
    job = {**JOB, "parts": [{"name": "p", "qty": 5, "outline": [[0, 0], [100, 0], [100, 50], [0, 50]], "grain": "across"}], "sheet": {"w_mm": 200, "h_mm": 120, "grain": "x", "margin_mm": 5},
           "settings": {"cut": {"speed_mm_s": 10, "passes": 2}}}
    r = M.laser_p3(job, str(tmp_path), quiet)
    assert all(v["pass"] for v in r["checks"].values()) and r["metrics"]["sheets"] == 2
    rep = json.load(open(r["outputs"]["report"]))
    assert {p["angle_deg"] for s in rep["placed"] for p in s} <= {90, 270}
    L = 5 * (2 * 100.2 + 2 * 50.2)
    tm = r["metrics"]["time"]
    assert abs(tm["cut_length_mm"] - L) < 0.1 and abs(tm["seconds"]["cut"] - 2 * L / 10) < 0.1 and abs(tm["total_seconds"] - 2 * L / 10 - tm["travel_mm"] / 400) < 0.2
    for bad in ({"material": "clear PVC"}, {"thickness_mm": None}, {"sheet": {"w_mm": 1000, "h_mm": 400}}, {"kerf_mm": 0}):
        with pytest.raises(BadJob):
            M.laser_p3({**JOB, **bad}, str(tmp_path), quiet)
    r = M.laser_p3({**job, "sheet": {"w_mm": 90, "h_mm": 120, "grain": "x"}}, str(tmp_path), quiet)          # across: 50 x 100 fits; now along doesn't
    assert r["checks"]["all_parts_placed"]["pass"]
    job["parts"][0]["grain"] = "along"
    assert not M.laser_p3({**job, "sheet": {"w_mm": 90, "h_mm": 120, "grain": "x"}}, str(tmp_path), quiet)["checks"]["all_parts_placed"]["pass"]


def test_wrong_grain_is_caught(tmp_path, monkeypatch):
    real = M.nest
    monkeypatch.setattr(M, "nest", lambda ps, sheet, k, g, **kw: real([{**p, "grain": "across"} for p in ps], sheet, k, g, **kw))
    r = M.laser_p3(JOB, str(tmp_path), quiet)
    assert r["checks"]["grain_respected"]["parts"] == ["a", "b"] and not r["checks"]["grain_respected"]["pass"]


def test_acrylic_setting_has_its_source(tmp_path):
    r = M.laser_p3({**JOB, "material": "cast acrylic", "parts": [JOB["parts"][1]]}, str(tmp_path), quiet)
    assert "22 mm/s" in open(r["outputs"]["cut_sheet"]).read() and "atomm.com" in open(r["outputs"]["cut_sheet"]).read() and r["metrics"]["time"]["total_seconds"] > 0


def test_source_dxf_keeps_arcs(tmp_path):
    """loose LINE + ARC outline in inches, a CIRCLE hole: arcs survive to both files and the size is right"""
    import ezdxf
    d = ezdxf.new("R2010", units=1)
    m = d.modelspace()
    m.add_line((0, 0), (2, 0)), m.add_arc((2, 0.5), 0.5, 270, 90), m.add_line((2, 1), (0, 1)), m.add_arc((0, 0.5), 0.5, 90, 270), m.add_circle((1, 0.5), 0.2)
    d.saveas(tmp_path / "in.dxf")
    r = M.laser_p3({**JOB, "parts": [{"name": "p", "dxf": str(tmp_path / "in.dxf"), "grain": "free"}]}, str(tmp_path), quiet)
    assert all(v["pass"] for v in r["checks"].values())
    f = r["checks"]["true_scale"]["files"]["sheet_1.svg"]["file_mm"]
    assert sorted(f) == pytest.approx([25.6, 76.4], abs=2e-3)
    s = open(r["outputs"]["svg_1"]).read()
    assert s.count("<circle") == 1 and s.count("A12.8") == 2 and os.path.getsize(r["outputs"]["svg_1"]) < 1500


# ---------------------------------------------------------------- mutations: the judge must be able to fail
def test_baseline_is_clean(tmp_path, good):
    s, d = judge(tmp_path, *good)
    assert fails(s) == fails(d) == set()
    s, d = judge(tmp_path, *plan(JOB, lead=2.0))
    assert fails(s) == fails(d) == set()


def cut(it):
    return it["op"].startswith("CUT")


def first(items, op):
    return next(i for i, it in enumerate(items) if it["op"] == op)


def mut_double(I):
    return I + [I[-1]]


def mut_half_double(I):                                                    # a second pass over part of one edge only, drawn the other way
    v = I[-1]["verts"]
    i = max(range(len(v) - 1), key=lambda i: math.dist(v[i][:2], v[i + 1][:2]))
    return I + [{"op": "CUT_D0", "verts": [(*v[i + 1][:2], 0.0), ((v[i][0] + v[i + 1][0]) / 2, (v[i][1] + v[i + 1][1]) / 2, 0.0)], "closed": False}]


def mut_open(I):
    return I[:-1] + [{**I[-1], "closed": False}]


def mut_overlap(I):
    return I[:-1] + [moved(I[-1], -10 if I[-1]["verts"][0][0] > 60 else 10, 0)]


def mut_off_bed(I):
    return [moved(i, 0, -8.05) for i in I]


def mut_outer_first(I):
    return [i for i in I if i["op"] == "CUT_D0"] + [i for i in I if i["op"] != "CUT_D0"]


def mut_inner_last_same_layer(I):
    """hole relabelled as an outline and cut last: the layer ranks look fine, only the loose-piece replay sees it"""
    k = first(I, "CUT_D1")
    return I[:k] + I[k + 1:] + [{**I[k], "op": "CUT_D0"}]


def mut_hole_in_outline_layer(I):
    """hole first but in the outline layer: right in the file, yet Studio may reorder inside a layer"""
    return [{**i, "op": "CUT_D0"} if i["op"] == "CUT_D1" else i for i in I]


def mut_score_last(I):
    k = first(I, "SCORE")
    return I[:k] + I[k + 1:] + [I[k]]


def mut_lost_hole(I):
    k = first(I, "CUT_D1")
    return I[:k] + I[k + 1:]


def mut_open_hole(I):
    k = next(i for i, it in enumerate(I) if it["op"] == "CUT_D1" and len(it["verts"]) > 2)
    return I[:k] + [{**I[k], "closed": False}] + I[k + 1:]


def mut_missing_part(I):
    return I[:-1]


def mut_through(I):
    x, y = I[first(I, "SCORE")]["verts"][0][:2]
    return I[:-2] + [{"op": "CUT_D0", "verts": [(x, y, 0.0), (x + 12, y, 0.0)], "closed": False}] + I[-2:]


def mut_chords(I):
    return [{**i, "verts": [(*p, 0.0) for p in M.flatten(i["verts"], i["closed"], 0.002)][:-1 if i["closed"] else None]} for i in I]


def mut_score_moved(I):
    return [moved(i, 0, 0.3) if i["op"] == "SCORE" else i for i in I]


def mut_score_as_engrave(I):
    return [{**i, "op": "ENGRAVE"} if i["op"] == "SCORE" else i for i in I]


def mut_stray(I):
    return I + [{"op": "CUT_D0", "verts": [(150, 90, 0.0), (160, 90, 0.0), (160, 100, 0.0), (150, 100, 0.0)], "closed": True}]


def mut_hole_shrunk(I):                                                    # one 12 mm hole 0.06 mm too small
    k = next(i for i, it in enumerate(I) if it["op"] == "CUT_D1" and len(it["verts"]) == 2)
    a, b = I[k]["verts"]
    cx = (a[0] + b[0]) / 2
    return I[:k] + [{**I[k], "verts": [(cx + (p[0] - cx) * 0.995, p[1], p[2]) for p in (a, b)]}] + I[k + 1:]


@pytest.mark.parametrize("mut,check", [(mut_double, "no_double_cuts"), (mut_half_double, "no_double_cuts"), (mut_open, "no_uncut_connections"), (mut_open_hole, "no_uncut_connections"), (mut_overlap, "no_overlap"), (mut_overlap, "parts_intact"),
                                       (mut_off_bed, "on_the_bed"), (mut_outer_first, "order"), (mut_inner_last_same_layer, "order"), (mut_hole_in_outline_layer, "order"), (mut_score_last, "order"), (mut_lost_hole, "no_lost_features"), (mut_missing_part, "no_uncut_connections"),
                                       (mut_through, "parts_intact"), (mut_chords, "arcs_kept"), (mut_score_moved, "marks_in_place"), (mut_score_as_engrave, "marks_in_place"), (mut_stray, "no_stray_pieces"), (mut_hole_shrunk, "size")],
                         ids=lambda v: v if isinstance(v, str) else v.__name__)
def test_mutation_is_caught(tmp_path, good, mut, check):
    items, want, W, H = good
    s, d = judge(tmp_path, mut(copy.deepcopy(items)), want, W, H)
    assert check in fails(s) and check in fails(d)
    if mut in (mut_double, mut_chords, mut_score_moved, mut_inner_last_same_layer, mut_hole_shrunk):          # and nothing else cries wolf
        assert fails(s) == fails(d) == {check}


@pytest.mark.parametrize("used", [0.0, 0.1, 0.3])
def test_wrong_kerf_is_a_size_error(tmp_path, used):
    """files made with another kerf than the beam's: each edge off by half the difference"""
    items, _, W, H = plan(JOB, kerf=used or 1e-6)
    _, want, _, _ = plan(JOB)
    off = [p["poly"].bounds[0] for p in want["parts"]]
    want["parts"] = [{**p, "poly": _shift(p["poly"], (used - 0.2) / 2 * (1 + 2 * i), (used - 0.2) / 2)} for i, p in enumerate(want["parts"])]
    want["score"], want["engrave"] = [], []
    s, d = judge(tmp_path, [i for i in items if cut(i)], want, W, H)
    assert off and "size" in fails(s) and "size" in fails(d)
    assert s["size"]["parts"][0]["edge_error_mm"] == pytest.approx(abs(used - 0.2) / 2, abs=0.006)


def _shift(p, dx, dy):
    from shapely.affinity import translate
    return translate(p, dx, dy)


def test_missing_part_cut_away(tmp_path, good):
    """a part burnt up by someone else's cuts (hatched at less than the kerf) is reported as not freed"""
    items, want, W, H = good
    x0, y0, x1, y1 = want["parts"][1]["poly"].bounds
    hatch = [{"op": "CUT_D0", "verts": [(x0, y, 0.0), (x1, y, 0.0)], "closed": False} for y in np.arange(y0, y1, 0.15)]
    s, d = judge(tmp_path, items + hatch, want, W, H)
    assert "parts_freed" in fails(s) and "parts_freed" in fails(d)
    assert fails(judge(tmp_path, [i for i in items if not cut(i)], want, W, H)[0]) >= {"parts_freed"}


@pytest.mark.parametrize("a,b,name", [('mm" height', '" height', "96 dpi pixels"), (None, 72 / 96, "72/96"), (None, 96 / 72, "96/72"), (None, 25.4 / 72, "72 dpi points"), (None, 1 / 25.4, "inches")])
def test_svg_scale_mistakes(tmp_path, good, a, b, name):
    items, want, W, H = good
    f = M.write_svg(items, W, H, str(tmp_path / "x.svg"))
    s = open(f).read()
    if a:
        s = s.replace('mm" height', '" height').replace('mm" viewBox', '" viewBox')
    else:
        s = s.replace(f'width="{W}mm" height="{H}mm"', f'width="{W * b}mm" height="{H * b}mm"')
    open(f, "w").write(s)
    r = M.replay(M.read_svg(f), want)
    assert not r["true_scale"]["pass"] and name in r["true_scale"]["looks_like"]


def test_svg_squashed_and_unit_only_mistakes(tmp_path, good):
    """a squashed viewBox fails; so does a pixel file whose numbers happen to come out right (an importer at another DPI would rescale it)"""
    items, want, W, H = good
    f = M.write_svg(items, W, H, str(tmp_path / "x.svg"))
    s = open(f).read()
    open(f, "w").write(s.replace(f'viewBox="0 0 {W} {H}"', f'viewBox="0 0 {W} {H * 1.01}"'))
    assert not M.replay(M.read_svg(f), want)["true_scale"]["pass"]
    open(f, "w").write(s.replace(f'width="{W}mm" height="{H}mm"', f'width="{W * 96 / 25.4}" height="{H * 96 / 25.4}"'))
    r = M.replay(M.read_svg(f), want)
    assert not r["true_scale"]["pass"] and "size" not in fails(r)


@pytest.mark.parametrize("code,name", [(1, "25.4"), (0, None)])
def test_dxf_unit_mistakes(tmp_path, good, code, name):
    items, want, W, H = good
    f = M.write_dxf(items, W, H, str(tmp_path / "x.dxf"))
    L = open(f).read().splitlines()
    i = L.index("$INSUNITS")
    L[i + 2] = str(code)
    open(f, "w").write("\n".join(L))
    r = M.replay(M.read_dxf(f), want)["true_scale"]
    assert not r["pass"] and (name is None or name in r["looks_like"])


def test_unknown_layer_and_text(tmp_path, good):
    items, want, W, H = good
    f = M.write_svg(items, W, H, str(tmp_path / "x.svg"))
    s = open(f).read()
    open(f, "w").write(s.replace("#0000FF", "#123456"))
    assert {"layers_known", "no_lost_features"} <= fails(M.replay(M.read_svg(f), want))
    open(f, "w").write(s.replace("</svg>", '<text x="5" y="5">A</text></svg>'))
    assert fails(M.replay(M.read_svg(f), want)) == {"layers_known"}
    import ezdxf
    g = M.write_dxf(items, W, H, str(tmp_path / "x.dxf"))
    d = ezdxf.readfile(g)
    d.modelspace().add_line((1, 1), (2, 2), dxfattribs={"layer": "0"})
    d.saveas(g)
    assert "layers_known" in fails(M.replay(M.read_dxf(g), want))
    open(f, "w").write(s.replace('<g id="CUT_D0">', '<g id="CUT_D0" transform="scale(2)">'))
    with pytest.raises(ValueError):
        M.read_svg(f)


@pytest.mark.parametrize("part,limit", [({"outline": [[0, 0], [60, 0], [60, 40], [0, 40]], "holes": [{"circle": [30, 7, 6]}]}, 1.5),                                                       # hole 1 mm from the edge
                                        ({"outline": [[0, 0], [29, 0], [29, 19.5], [31, 19.5], [31, 0], [60, 0], [60, 40], [31, 40], [31, 20.5], [29, 20.5], [29, 40], [0, 40]]}, 1.5),      # 1 mm neck between two notches
                                        ({"outline": [[0, 0], [60, 0], [60, 40], [31, 40], [31, 60], [30, 60], [30, 40], [0, 40]]}, 1.5),                                                    # 1 mm tongue
                                        ({"outline": [[0, 0], [60, 0], [60, 40], [0, 40]], "holes": [{"circle": [20, 20, 6]}, {"circle": [33, 20, 6]}]}, 1.5)])                              # 1 mm between holes
def test_thin_webs(tmp_path, part, limit):
    job = {**JOB, "parts": [{"name": "p", **part}]}
    for r in judge(tmp_path, *plan(job)):
        assert fails(r) == {"no_thin_webs"}
    assert all(not fails(r) for r in judge(tmp_path, *plan({**job, "limits": {"min_web_mm": 0.8}})))


def test_thin_skeleton(tmp_path):
    for r in judge(tmp_path, *plan({**JOB, "gap_mm": 1.0})):                # 1 mm between paths leaves 0.8 mm of sheet
        assert fails(r) == {"no_thin_webs"} and r["no_thin_webs"]["between_cuts"] == ["skeleton"] and r["no_thin_webs"]["min_web_in_skeleton_mm"] == pytest.approx(0.8, abs=2e-3)


@pytest.mark.parametrize("w,ok", [(0.15, False), (0.5, True)])
def test_notch_narrower_than_the_kerf(tmp_path, w, ok):
    job = {**JOB, "parts": [{"name": "p", "outline": [[0, 0], [60, 0], [60, 40], [30 + w, 40], [30 + w, 25], [30, 25], [30, 40], [0, 40]]}]}
    if not ok:                                                              # refused before any file is written (lasercut.kerf_path names the place)
        with pytest.raises(BadJob, match="wider than the hole or slot"):
            plan(job)
        return
    for r in judge(tmp_path, *plan(job)):
        assert r["no_lost_features"]["pass"] and not fails(r)


def test_hole_narrower_than_the_kerf(tmp_path):
    job = {**JOB, "parts": [{"name": "p", "outline": [[0, 0], [60, 0], [60, 40], [0, 40]], "holes": [[[10, 10], [20, 10], [20, 10.15], [10, 10.15]]]}]}
    with pytest.raises(BadJob, match="wider than the hole or slot"):
        plan(job)


def test_tabs(tmp_path):
    job = {**JOB, "parts": [JOB["parts"][0], {**JOB["parts"][1], "tabs": {"count": 3, "width_mm": 0.6}}]}
    items, want, W, H = plan(job)
    s, d = judge(tmp_path, items, want, W, H)
    assert fails(s) == fails(d) == set()
    runs = [i for i, it in enumerate(items) if not it["closed"] and cut(it)]
    assert len(runs) == 3
    one = copy.deepcopy(items)                                              # a bridge cut through: two left where three are wanted
    v = one[runs[0]]["verts"]
    u = math.atan2(v[-1][1] - v[-2][1], v[-1][0] - v[-2][0])
    v[-1] = (v[-1][0] + 0.8 * math.cos(u), v[-1][1] + 0.8 * math.sin(u), 0.0)
    thin = copy.deepcopy(items)                                             # a bridge of 0.3 mm instead of 0.6
    v = thin[runs[0]]["verts"]
    v[-1] = (v[-1][0] + 0.3 * math.cos(u), v[-1][1] + 0.3 * math.sin(u), 0.0)
    full = plan({**job, "parts": JOB["parts"]})[0]                          # no bridges at all
    for bad in (one, thin, full):
        assert all("tabs_hold" in fails(r) for r in judge(tmp_path, bad, want, W, H))


def test_part_in_hole_scrap_is_cut_first(tmp_path):
    job = {**JOB, "lead_in_mm": 1.5, "parts": [{"name": "ring", "outline": {"circle": [50, 50, 48]}, "holes": [{"circle": [50, 50, 38]}], "grain": "along"}, {"name": "disc", "outline": {"circle": [0, 0, 20]}, "holes": [{"circle": [0, 0, 5]}], "grain": "along"}]}
    r = M.laser_p3(job, str(tmp_path), quiet)
    assert r["metrics"]["parts_in_hole_scrap"] == 1 and all(v["pass"] for v in r["checks"].values())
    assert [p["layer"] for p in M.read_svg(r["outputs"]["svg_1"])["paths"]] == ["CUT_D3", "CUT_D2", "CUT_D1", "CUT_D0"]
    assert r["metrics"]["leads_without_room"] == 0
    # all holes before all outlines is the usual shortcut, and here it is wrong: the slug with the disc drops first
    rd = M.read_svg(r["outputs"]["svg_1"])
    rd["paths"] = [rd["paths"][i] for i in (0, 2, 1, 3)]
    for p, l in zip(rd["paths"], ("CUT_D1", "CUT_D1", "CUT_D0", "CUT_D0")):
        p["layer"] = l
    want = {"parts": [], "score": [], "engrave": [], "sheet": (200, 120), "kerf": 0.2, "lead": 1.5, "edge_tol": 0.02, "min_web": 1.5, "min_skeleton": 1.0, "curves": 0}
    from shapely.geometry import Point
    want["parts"] = [{"name": "ring", "poly": Point(53.1, 53.1).buffer(48, 128)}]
    assert not M.replay(rd, want)["order"]["pass"]


def test_lead_in_starts_in_scrap(tmp_path):
    from shapely.geometry import Point
    items, want, W, H = plan(JOB, lead=2.0)
    got = [i for i in items if cut(i) and not i["closed"]]
    assert len(got) == 4
    for i in got:
        q = Point(i["verts"][0][:2])
        assert math.dist(i["verts"][0][:2], i["verts"][1][:2]) >= 0.5 and all(not p["poly"].buffer(0.1).contains(q) for p in want["parts"])
    wrong = copy.deepcopy(items)                                            # mirrored to the finished side
    k = next(n for n, i in enumerate(wrong) if cut(i) and i["op"] == "CUT_D0")
    (x, y, _), (a, b, _) = wrong[k]["verts"][:2]
    wrong[k]["verts"][0] = (2 * a - x, 2 * b - y, 0.0)
    assert all("parts_intact" in fails(r) for r in judge(tmp_path, wrong, want, W, H))


def test_travel_order_helps():
    rng = np.random.default_rng(1)
    P = [{"op": "CUT_D0", "verts": [(x, y, 0.0), (x + 3, y, 0.0), (x, y + 3, 0.0)], "closed": True} for x, y in rng.uniform(5, 400, (40, 2))]
    assert M._travel(M._order(P)) < 0.45 * M._travel(P)


def test_a_rounding_hairline_beside_a_notch_is_not_a_thin_web(tmp_path):
    from phlasma.cad.laser_p3 import laser_p3
    job = {"material": "leather", "thickness_mm": 1.3, "test_only": True, "sheet": {"w_mm": 300, "h_mm": 200, "grain": None, "margin_mm": 2}}
    notch = [[45, 0], [31.85, .94], [31.8477, .9402], [30.7, 5], [28.9, 1.2], [20, 2], [5, 50], [60, 50]]             # two corners 0.002 mm apart at the mouth of a V notch
    ok = lambda outline, holes=(): laser_p3({**job, "parts": [{"name": "p", "outline": outline, "holes": list(holes)}]}, str(tmp_path), log=lambda *a: None)["checks"]["no_thin_webs"]["pass"]  # noqa: E731
    assert ok(notch)
    for w in (.15, .5):                                                         # a real web between two slots still fails
        assert not ok([[0, 0], [60, 0], [60, 40], [0, 40]], [[[10, 10], [28, 10], [28, 30], [10, 30]], [[28 + w, 10], [50, 10], [50, 30], [28 + w, 30]]])
