"""sketch constraint solver: closed-form answers, dof counts, planted conflicts and redundancy."""
import json
import math
import pytest
from phlasma.cad.constraints import Sketch, from_job, SketchError


def _tri():
    s = Sketch()
    s.point("a", 0, 0), s.point("b", 3.4, 0.3), s.point("c", 0.2, 3.7)
    s.line("ab", "a", "b"), s.line("bc", "b", "c"), s.line("ca", "c", "a")
    s.fix("a", 0, 0), s.horizontal("ab"), s.length("ab", 3), s.length("ca", 4), s.perpendicular("ab", "ca")
    return s


def test_345_triangle_fully_constrained():
    s = _tri()
    rep = s.solve()
    assert rep["status"] == "fully_constrained" and rep["dof"] == 0
    assert math.isclose(math.dist(s.get("b"), s.get("c")), 5.0, abs_tol=1e-7)


def test_missing_constraint_reports_free_vars():
    s = _tri()
    s.cons.pop()  # drop perpendicular
    rep = s.solve()
    assert rep["status"] == "under_constrained" and rep["dof"] == 1
    assert {"c.x", "c.y"} & set(rep["free"])


def test_square_from_constraints_has_equal_sides_and_right_angles():
    s = Sketch()
    for n, xy in zip("abcd", [(0, 0), (9, 1), (10, 9), (-1, 8)]):
        s.point(n, *xy)
    for n, (p, q) in {"ab": "ab", "bc": "bc", "cd": "cd", "da": "da"}.items():
        s.line(n, p, q)
    s.fix("a", 0, 0), s.horizontal("ab"), s.length("ab", 10)
    s.perpendicular("ab", "bc"), s.perpendicular("bc", "cd"), s.perpendicular("cd", "da")
    s.equal_length("ab", "bc"), s.equal_length("bc", "cd")
    rep = s.solve()
    assert rep["dof"] == 0 and not rep["redundant"] or rep["status"] == "over_constrained"
    for n, xy in zip("abcd", [(0, 0), (10, 0), (10, 10), (0, 10)]):
        assert s.get(n) == pytest.approx(xy, abs=1e-6)
    assert s.loop(["ab", "bc", "cd", "da"])[2] == pytest.approx((10, 10), abs=1e-6)


def test_conflict_names_the_offending_constraint():
    s = _tri()
    s.length("bc", 9, name="bad")
    rep = s.solve(apply=False)
    assert rep["status"] == "no_solution" and rep["culprit"] == "bad"


def test_redundant_constraint_is_found():
    s = _tri()
    s.parallel("ab", "ab", name="dup")  # always true, adds no rank
    s.horizontal("ab", name="again")
    rep = s.solve()
    assert rep["status"] == "over_constrained" and "again" in rep["redundant"]


def test_tangent_circles_and_line():
    s = Sketch()
    s.point("c1", 0, 0), s.point("c2", 7, 1), s.circle("A", "c1", 2), s.circle("B", "c2", 3)
    s.fix("c1", 0, 0), s.radius("A", 2), s.radius("B", 3), s.horizontal("c1", "c2"), s.tangent_circles("A", "B")
    rep = s.solve()
    assert rep["dof"] == 0 and s.get("c2") == pytest.approx((5, 0), abs=1e-7)


def test_four_bar_crank_rocker_closed_form():
    # ground 4, crank 1.5, coupler 4.5, rocker 3.5; crank at 60 deg => coupler point from circle intersection
    s = Sketch()
    s.point("o", 0, 0), s.point("p", 4, 0), s.point("a", 0.7, 1.3), s.point("b", 3, 3)
    s.line("crank", "o", "a"), s.line("cpl", "a", "b"), s.line("rock", "p", "b"), s.line("gnd", "o", "p")
    s.fix("o", 0, 0), s.fix("p", 4, 0), s.length("crank", 1.5), s.length("cpl", 4.5), s.length("rock", 3.5)
    s.angle("gnd", "crank", 60)
    rep = s.solve()
    assert rep["dof"] == 0
    a = (1.5 * math.cos(math.radians(60)), 1.5 * math.sin(math.radians(60)))
    d = math.dist(a, (4, 0))
    # B on circle(a, 4.5) and circle(p, 3.5): upper intersection
    x = (4.5**2 - 3.5**2 + d**2) / (2 * d)
    h = math.sqrt(4.5**2 - x**2)
    ux, uy = ((4 - a[0]) / d, (0 - a[1]) / d)
    cand = [(a[0] + x * ux - sy * h * uy, a[1] + x * uy + sy * h * ux) for sy in (1, -1)]
    got = s.get("b")
    assert min(math.dist(got, c) for c in cand) < 1e-6


def test_job_json_roundtrip_and_bad_type():
    s = from_job({"points": {"a": [0, 0], "b": [4, 1]}, "lines": {"l": ["a", "b"]},
                  "constraints": [{"type": "fix", "p": "a"}, {"type": "horizontal", "a": "l"}, {"type": "length", "line": "l", "d": 4}]})
    assert s.solve()["dof"] == 0 and s.get("b") == pytest.approx((4, 0), abs=1e-7)
    with pytest.raises(SketchError):
        from_job({"constraints": [{"type": "nonsense"}]})


def test_sketch_to_cut_profile_and_web_check(tmp_path):
    import json, os
    pytest.importorskip("shapely"); pytest.importorskip("ezdxf")
    from phlasma.core.jobs import run_verb
    from phlasma.cad.verbs import sketch as verb
    job = json.load(open(os.path.join(os.path.dirname(__file__), "..", "examples", "cad", "bracket.sketch.json")))
    run = run_verb("cad", "sketch", verb, job, str(tmp_path / "o"), echo=False)
    assert run["status"] == "ok", run
    assert os.path.exists(run["outputs"]["profile_dxf"]) and run["metrics"]["holes"] == 2
    assert run["metrics"]["area_mm2"] == pytest.approx(80 * 40 - 2 * math.pi * 9, rel=2e-3)
    # a 6 mm hole in 8 mm sheet (hole narrower than the sheet) is refused
    job["profile"]["thickness_mm"] = 8.0
    run = run_verb("cad", "sketch", verb, job, str(tmp_path / "p"), echo=False)
    assert run["status"] == "check_failed" and "cuttable" in run["failed_checks"]


def test_part_from_sketch_volume_closed_form_and_underconstrained_fails(tmp_path):
    import json, os
    pytest.importorskip("build123d")
    from phlasma.core.jobs import run_verb
    from phlasma.cad.verbs import part_from_sketch as verb
    job = json.load(open(os.path.join(os.path.dirname(__file__), "..", "examples", "cad", "bracket.part.json")))
    run = run_verb("cad", "part_from_sketch", verb, job, str(tmp_path / "o"), echo=False)
    assert run["status"] == "ok", run.get("error")
    assert run["metrics"]["volume_mm3"] == pytest.approx((80 * 40 - 2 * math.pi * 9) * 3, rel=1e-3)
    assert run["metrics"]["bbox_mm"] == pytest.approx([80, 40, 3], abs=1e-3) and os.path.exists(run["outputs"]["step"])
    job["constraints"] = [c for c in job["constraints"] if c["type"] != "length" or c.get("line") != "bc"]
    run = run_verb("cad", "part_from_sketch", verb, job, str(tmp_path / "p"), echo=False)
    assert run["status"] == "check_failed" and "sketch" in run["failed_checks"]


def test_named_parameters_and_design_table(tmp_path):
    import json, os
    pytest.importorskip("shapely")
    from phlasma.core.jobs import run_verb
    from phlasma.cad.verbs import sketch_table as verb
    job = json.load(open(os.path.join(os.path.dirname(__file__), "..", "examples", "cad", "bracket.table.json")))
    s = from_job(job, {"W": 100})
    assert s.solve()["dof"] == 0 and s.get("b")[0] == pytest.approx(100, abs=1e-6)
    with pytest.raises(SketchError):
        from_job({**job, "params": {}}, None)            # "$W" with no value must fail, not become 0
    run = run_verb("cad", "sketch_table", verb, job, str(tmp_path / "o"), echo=False)
    assert run["status"] == "check_failed" and run["checks"]["table"]["bad_rows"] == [2, 3]   # holes at x=68 fall outside a 40 or 20 mm plate
    rows = json.load(open(run["outputs"]["table"]))
    assert rows[1]["area_mm2"] == pytest.approx(100 * 50 - 2 * math.pi * 9, rel=2e-3)


def _slot():
    return {"points": {"c1": [0, 0], "c2": [58, 1], "a": [0, -10], "b": [60, -9], "c": [60, 11], "d": [0, 10]},
            "lines": {"bot": ["a", "b"], "top": ["c", "d"]}, "arcs": {"right": ["c2", "b", "c"], "left": ["c1", "d", "a"]},
            "constraints": [{"type": "fix", "p": "c1", "x": 0, "y": 0}, {"type": "horizontal", "a": "c1", "b": "c2"}, {"type": "distance", "p": "c1", "q": "c2", "d": 60},
                            {"type": "radius", "circle": "left", "r": 10}, {"type": "radius", "circle": "right", "r": 10},
                            {"type": "tangent_line_arc", "line": "bot", "arc": "left", "at": "end"}, {"type": "tangent_line_arc", "line": "bot", "arc": "right", "at": "start"},
                            {"type": "tangent_line_arc", "line": "top", "arc": "right", "at": "end"}, {"type": "tangent_line_arc", "line": "top", "arc": "left", "at": "start"}]}


def test_stadium_slot_from_arcs_and_tangents():
    import math
    from shapely.geometry import Polygon
    s = from_job(_slot())
    rep = s.solve()
    assert rep["status"] == "fully_constrained" and rep["dof"] == 0
    # both straights are tangent to both arcs, so the straights sit at y = -10 and +10 exactly
    assert s.get("a")[1] == pytest.approx(-10, abs=1e-6) and s.get("b")[1] == pytest.approx(-10, abs=1e-6)
    pts = s.loop(["bot", "right", "top", "left"], n_arc=720)
    assert Polygon(pts).area == pytest.approx(60 * 20 + math.pi * 100, rel=1e-4)      # closed form: rectangle plus a full circle


def test_arc_with_a_missing_tangent_is_under_constrained_and_named():
    j = _slot()
    j["constraints"] = j["constraints"][:-1]
    rep = from_job(j).solve()
    assert rep["status"] == "under_constrained" and rep["dof"] >= 1


def test_arc_angle_and_equal_radius():
    j = {"points": {"c": [0, 0], "s": [10, 0], "e": [0, 9]}, "arcs": {"q": ["c", "s", "e"]},
         "constraints": [{"type": "fix", "p": "c", "x": 0, "y": 0}, {"type": "fix", "p": "s", "x": 10, "y": 0}, {"type": "arc_angle", "arc": "q", "deg": 90}]}
    s = from_job(j)
    assert s.solve()["status"] == "fully_constrained"
    assert s.get("e")[0] == pytest.approx(0, abs=1e-6) and s.get("e")[1] == pytest.approx(10, abs=1e-6)     # ends on the circle, 90 deg round


def _spline_plate():
    import json, os
    return json.load(open(os.path.join(os.path.dirname(__file__), "..", "examples", "cad", "spline_plate.sketch.json")))


def test_spline_plate_solves_and_tangent_constraint_holds():
    j = _spline_plate()
    s = from_job(j)
    assert s.solve()["status"] == "fully_constrained"
    c = s.spline_curve("top")
    assert tuple(c(0.0)) == pytest.approx(s.get("d"), abs=1e-9) and tuple(c(1.0)) == pytest.approx(s.get("c"), abs=1e-9)
    # a line tangent to the spline's start: leave d along the curve's own direction
    j2 = dict(j)
    j2["points"] = {**j["points"], "e": [-10, 41]}
    j2["lines"] = {**j["lines"], "lead": ["e", "d"]}
    j2["constraints"] = j["constraints"] + [{"type": "length", "line": "lead", "d": 10}, {"type": "tangent_line_spline", "line": "lead", "spline": "top", "at": "start"}]
    s2 = from_job(j2)
    rep = s2.solve()
    assert rep["status"] in ("fully_constrained", "under_constrained")
    d0 = s2.spline_curve("top").derivative()(0.0)
    e, d = s2.get("e"), s2.get("d")
    cross = ((d[0] - e[0]) * d0[1] - (d[1] - e[1]) * d0[0]) / (math.hypot(d[0] - e[0], d[1] - e[1]) * math.hypot(*d0))
    assert abs(cross) < 1e-6


def test_cut_file_has_true_arcs_circles_and_splines(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    import collections
    from phlasma.cad.verbs import sketch
    import os
    for name, want in (("slot.sketch.json", {"LWPOLYLINE": 1}), ("spline_plate.sketch.json", {"SPLINE": 1, "CIRCLE": 1, "LINE": 3})):
        job = json.load(open(os.path.join(os.path.dirname(__file__), "..", "examples", "cad", name)))
        out = tmp_path / name
        out.mkdir()
        res = sketch(job, str(out), lambda *a, **k: None)
        assert res["checks"]["cuttable"]["pass"]
        got = collections.Counter(e.dxftype() for e in ezdxf.readfile(res["outputs"]["profile_dxf"]).modelspace())
        assert dict(got) == want
        for e in ezdxf.readfile(res["outputs"]["profile_dxf"]).modelspace().query("LWPOLYLINE"):          # one closed loop, its two ends true half circles
            assert e.closed and sorted(round(abs(b), 6) for *_, b in e.get_points("xyb")) == [0, 0, 1, 1]


def test_g2_spline_arc_and_curvature():
    """a not-a-knot spline joined to an arc with G2 continuity: same tangent and curvature 1/R at the join (benchmark: a spline through
    points on a circle reproduces its curvature to a few percent)"""
    import math
    from phlasma.cad.constraints import Sketch
    R = 30.0
    s = Sketch()
    s.point("c", 0, 0)
    s.point("a0", R, 0)
    s.point("a1", R * math.cos(0.8), R * math.sin(0.8))
    s.arc("arc", "c", "a0", "a1")
    # spline leaves the arc end going on, roughly along the circle then drifting
    for i, (x, y) in enumerate([(a1x, a1y) for a1x, a1y in [(R * math.cos(0.8), R * math.sin(0.8)), (R * math.cos(1.1) + 1, R * math.sin(1.1) + 2),
                                                          (R * math.cos(1.5) - 2, R * math.sin(1.5) + 6), (R * math.cos(1.9) - 6, R * math.sin(1.9) + 10)]]):
        s.point(f"s{i}", x, y)
    s.spline("sp", ["s0", "s1", "s2", "s3"], bc="not-a-knot")
    s.fix("c", 0, 0)
    s.fix("a0", R, 0)
    s.coincident("s0", "a1")
    s.g2_spline_arc("sp", "arc", at="start", arc_at="end")
    r = s.solve()
    assert r["residual"] < 1e-6, r
    p, T, K = s._spline_end(s.x, "sp", "start")
    kmag = math.hypot(*K)
    assert abs(kmag - 1.0 / R) < 1e-4
    cx, cy = s.get("c")
    toward = (cx - p[0], cy - p[1])
    n = math.hypot(*toward)
    assert abs(K[0] - toward[0] / n * kmag) < 1e-4 and abs(K[1] - toward[1] / n * kmag) < 1e-4
    assert abs(T[0] * (-(p[1] - cy)) + T[1] * (p[0] - cx)) / n > 0.9999       # tangent is perpendicular to the radius


def test_spline_curvature_value_and_natural_is_zero():
    from phlasma.cad.constraints import Sketch
    s = Sketch()
    for i, (x, y) in enumerate([(0, 0), (10, 4), (20, 5), (30, 1)]):
        s.point(f"p{i}", x, y)
    s.spline("n", ["p0", "p1", "p2", "p3"])
    _, _, K = s._spline_end(s.x, "n", "start")
    assert abs(K[0]) + abs(K[1]) < 1e-9                    # natural end: zero curvature, so no G2 with an arc is possible
    s2 = Sketch()
    for i, (x, y) in enumerate([(0, 0), (10, 4), (20, 5), (30, 1)]):
        s2.point(f"p{i}", x, y)
    s2.spline("n", ["p0", "p1", "p2", "p3"], bc="not-a-knot")
    s2.spline_curvature("n", "end", -0.02)
    s2.solve()
    _, T, K = s2._spline_end(s2.x, "n", "end")
    kap = K[0] * (-T[1]) + K[1] * T[0]
    assert abs(kap + 0.02) < 1e-5
