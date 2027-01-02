"""each buildability rule must catch one planted mistake and stay quiet on a good part."""
import ezdxf

from phlasma.cad.buildable import check, load_rules


def dxf(path, w, h, holes):
    d = ezdxf.new()
    d.units = ezdxf.units.MM          # ezdxf's own default is metres, which buildable now rejects
    m = d.modelspace()
    m.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True)
    for x, y, r in holes:
        m.add_circle((x, y), r)
    d.saveas(path)


def run(tmp_path, holes, w=100, step=None, **kw):
    dxf(tmp_path / "p.dxf", w, 80, holes)
    item = {"file": "p.dxf", "material": "6061", "stock_in": 0.25, **kw}
    if step:
        item["step"] = step
    return check({"flat": [item]}, base=str(tmp_path))["flat"]["p.dxf"]


def test_good_part_passes(tmp_path):
    assert run(tmp_path, [(30, 40, 10), (70, 40, 10)])["pass"]


def test_wall_beside_edge(tmp_path):
    r = run(tmp_path, [(10.75, 40, 10)])
    assert not r["pass"] and r["web_mm"] < 1.0


def test_wall_between_holes(tmp_path):
    assert not run(tmp_path, [(30, 40, 10), (50.8, 40, 10)])["pass"]


def test_hole_below_vendor_minimum(tmp_path):
    r = run(tmp_path, [(30, 40, 10), (70, 40, 1.7)])      # 3.4 mm hole in 6.35 mm stock
    assert not r["pass"] and any("narrower" in p for p in r["problems"])


def test_hole_at_minimum_passes(tmp_path):
    assert run(tmp_path, [(30, 40, 3.2)])["pass"]


def test_unstocked_thickness(tmp_path):
    assert not run(tmp_path, [], stock_in=0.2)["pass"]


def test_small_part_warns(tmp_path):
    r = run(tmp_path, [], w=40)
    dxf(tmp_path / "s.dxf", 36, 24, [])
    r = check({"flat": [{"file": "s.dxf", "material": "6061", "stock_in": 0.08}]}, base=str(tmp_path))["flat"]["s.dxf"]
    assert any("inches" in w for w in r["warnings"])


def test_counterbore_and_wrong_thickness(tmp_path):
    from build123d import Box, Cylinder, Pos, export_step
    good = Box(100, 80, 6.35)
    export_step(good, str(tmp_path / "g.step"))
    export_step(good - Pos(0, 0, 2) * Cylinder(10, 3), str(tmp_path / "cb.step"))
    export_step(Box(100, 80, 5.7), str(tmp_path / "thin.step"))
    assert run(tmp_path, [], step="g.step")["pass"]
    assert any("machine it" in p for p in run(tmp_path, [], step="cb.step")["problems"])
    assert any("stack-up" in p for p in run(tmp_path, [], step="thin.step")["problems"])


def test_machined_vendor_warning(tmp_path):
    from build123d import Box, export_step
    export_step(Box(10, 10, 10), str(tmp_path / "b.step"))
    r = check({"machined": [{"file": "b.step", "material": "303"}]}, base=str(tmp_path))["machined"]["b.step"]
    assert r["pass"] and r["warnings"]


def test_empty_job_is_not_ready():
    assert not check({})["ready"]
    assert load_rules()["sheet"]["web_frac_of_thickness"] == 0.5
