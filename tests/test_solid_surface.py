"""The smooth surface behind the facets of an STL (solid_surface.py), and the verdicts of solid_fea on it. Simulation only, nothing built.
Truth: the shape that was exported, a mesh refined at the peak of its STEP file, or a hand formula; named in each test."""
import math

import numpy as np
import pytest

bd = pytest.importorskip("build123d")
pytest.importorskip("netgen")
trimesh = pytest.importorskip("trimesh")
from phlasma.cad import solid_common as SC  # noqa: E402
from phlasma.cad import solid_fea as SF  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

LOW = (bd.Align.MIN,) * 3
EXPORT = {"coarse": (0.1, 0.5), "medium": (0.03, 0.25), "fine": (0.005, 0.1)}  # mm, rad: chord height and turn per facet


def stl(shape, path, how="medium"):
    t, a = EXPORT[how]
    bd.export_stl(shape, str(path), tolerance=t, angular_tolerance=a)
    return str(path)


def plate():
    return bd.Box(100, 20, 5, align=LOW) - bd.Pos(50, 10, 0) * bd.Cylinder(4, 20)


def angle():
    s = (bd.Box(50, 20, 6, align=LOW) + bd.Box(6, 20, 50, align=LOW)).solid()
    return s.fillet(3, [e for e in s.edges() if abs(e.center().X - 6) < 1e-3 and abs(e.center().Z - 6) < 1e-3])


def shaft():
    c = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)
    s = (bd.Cylinder(10, 40, align=c) + bd.Pos(0, 0, 40) * bd.Cylinder(7, 40, align=c)).solid()
    return s.fillet(2.5, [e for e in s.edges() if abs(e.center().Z - 40) < 1e-3 and e.geom_type == bd.GeomType.CIRCLE and e.radius < 8])


def prism(n, r=5.0, h=20.0):
    return bd.extrude(bd.RegularPolygon(r, n), h)


def rounds(S):
    from phlasma.cad.solid_surface import _radius
    return sorted(round(_radius(k), 3) for k in S.kinds if k[0] in ("round", "sphere"))


@pytest.mark.parametrize("how", list(EXPORT))
@pytest.mark.parametrize("make, radii", [(plate, [4]), (angle, [3]), (shaft, [2.5, 7, 10]), (lambda: bd.Sphere(8), [8]), (lambda: bd.Cone(8, 4, 12), None)])
def test_the_round_faces_are_found_at_any_export_tolerance(tmp_path, make, radii, how):
    """truth: the radii and the volume of the shape that was exported"""
    shape = make()
    S, why = SC.stl_surface(stl(shape, tmp_path / "a.stl", how))
    assert S is not None, why
    if radii:
        assert rounds(S) == radii
    else:
        assert sum(k[0] == "round" for k in S.kinds) == 1
    assert S.volume == pytest.approx(shape.volume, rel=2e-4)
    m = SC.mesh_curved(str(tmp_path / "a.stl"), 6, 0.3, 2.0)
    assert "surface" in m and SC.volume_error(m) < 4e-3


@pytest.mark.parametrize("n", [3, 4, 6, 8, 12])
def test_real_flats_stay_flat(tmp_path, n):
    """a hexagon is not a circle: up to 12 sides nothing is rounded"""
    S, why = SC.stl_surface(stl(prism(n), tmp_path / "a.stl"))
    assert S is not None, why
    assert all(k[0] == "plane" for k in S.kinds) and len(S.kinds) == n + 2 and S.off_mm < 1e-5
    assert S.volume == pytest.approx(prism(n).volume, rel=1e-5)


def test_low_poly_solid_stays_flat(tmp_path):
    m = trimesh.creation.icosphere(subdivisions=1, radius=10)
    m.vertices *= [1, 1.3, 0.8]
    m.export(tmp_path / "a.stl")
    S, _ = SC.stl_surface(str(tmp_path / "a.stl"))
    assert S.off_mm < 1e-4 and S.volume == pytest.approx(m.volume, rel=1e-4)


def test_many_flats_are_round_unless_the_job_says_otherwise(tmp_path):
    """24 flats and a coarse export of a circle are the same file: read as round, by the height of the arc, 5 (1 - cos 7.5 deg) = 0.043 mm, and the job can say that they are real"""
    f = stl(prism(24), tmp_path / "a.stl")
    S, _ = SC.stl_surface(f)
    assert rounds(S) == [5] and S.off_mm == pytest.approx(5 * (1 - math.cos(math.pi / 24)), rel=0.02)
    S, _ = SC.stl_surface(f, True)
    assert rounds(S) == [] and S.volume == pytest.approx(prism(24).volume, rel=1e-5)


def test_free_form_is_rounded_through_its_corners(tmp_path):
    """an elliptic bar, 20 x 10: truth pi a b L"""
    shape = bd.extrude(bd.Ellipse(10, 5), 40)
    f = stl(shape, tmp_path / "a.stl", "fine")
    flat = trimesh.load(f).volume / shape.volume - 1
    S, why = SC.stl_surface(f)
    assert S is not None, why
    assert abs(S.volume / shape.volume - 1) < 0.15 * abs(flat)


@pytest.mark.parametrize("make, fix, at, force, true, how", [(plate, 0, 100, [6000, 0, 0], 225.7, "coarse"), (plate, 0, 100, [6000, 0, 0], 225.7, "fine"), (angle, 0, 50, [0, 0, -100], 46.8, "medium")])
def test_stl_is_judged_as_well_as_the_step_file(tmp_path, make, fix, at, force, true, how):
    """truth: peak on the STEP file, mesh refined at the peak until it stands still (docs/benchmarks/solid_fea.md)"""
    job = {"geometry": stl(make(), tmp_path / "a.stl", how), "maxh_mm": 15, "E_mpa": 2e5, "nu": 0.3, "material_kind": "ductile",
           "fixes": [{"select": {"plane": "x", "at": fix, "tol": 1e-3}}], "loads": [{"select": {"plane": "x", "at": at, "tol": 1e-3}, "force": force}]}
    good = SF.static_check({**job, "yield_mpa": 2.0 * true}, "")
    assert good["pass"], [r["text"] for r in good["rows"] if not r["pass"]]
    assert "1 round face of the STL was read back" in good["rows"][0]["text"]
    b = good["result"]["runs"][-1]
    assert 0.97 * true < b["judged"] and b["judged_stress_mpa"] == pytest.approx(true, rel=0.05)
    assert not SF.static_check({**job, "yield_mpa": 0.95 * true, "min_factor_of_safety": 1.0}, "")["pass"]


def test_an_open_stl_is_not_guessed_at(tmp_path):
    m = trimesh.creation.box((10, 10, 10))
    m.update_faces(np.arange(len(m.faces)) > 0)
    m.export(tmp_path / "a.stl")
    S, why = SC.stl_surface(str(tmp_path / "a.stl"))
    assert S is None and "closed" in why


# ---------------------------------------------------------------- from the blind set, on other parts
BAR = {"maxh_mm": 8, "fixes": [{"select": {"plane": "x", "at": 0}}], "loads": [{"select": {"plane": "x", "at": 100}, "force": [0, 0, -100]}]}


@pytest.fixture(scope="module")
def bar(tmp_path_factory):
    f = str(tmp_path_factory.mktemp("bar") / "bar.step")
    bd.export_step(bd.Box(100, 20, 10, align=LOW), f)
    return f


def test_a_yield_that_the_named_material_does_not_have(bar):
    from phlasma.cad.materials import MATERIALS
    name = "6061_T6"
    sy = MATERIALS[name]["sy"]
    job = {**BAR, "geometry": bar, "material": name}
    with pytest.raises(BadJob, match="values_from"):
        SF.static_check({**job, "yield_mpa": 1.8 * sy}, "")
    src = lambda r: " ".join(r["result"]["material_source"])  # noqa: E731
    r = src(SF.static_check({**job, "yield_mpa": 1.8 * sy, "values_from": "mill certificate 12"}, ""))
    assert "mill certificate 12" in r and "yield from materials.py" not in r and "E from materials.py" in r
    assert "typed in the job, source not given" in src(SF.static_check({**job, "yield_mpa": 0.9 * sy}, ""))
    with pytest.raises(BadJob, match=name):
        SF.static_check({**job, "material": "unobtainium"}, "")


@pytest.mark.parametrize("tool", ["solid_buckling", "solid_plastic"])
def test_the_other_tools_refuse_it_too(bar, tool):
    import importlib
    T = importlib.import_module("phlasma.cad." + tool)
    with pytest.raises(BadJob, match="values_from"):
        getattr(T, {"solid_buckling": "buckling_check", "solid_plastic": "plastic_check"}[tool])({**BAR, "geometry": bar, "material": "6061_T6", "yield_mpa": 503}, "")


def test_plate_held_at_its_edges_is_not_inside_its_support(tmp_path):
    f = str(tmp_path / "p.step")
    bd.export_step(bd.Box(120, 80, 6, align=LOW), f)
    M = SC.CurvedModel(**SC.mesh_curved(f, 8))
    for a, v in (("x", 0), ("x", 120), ("y", 0), ("y", 80)):
        M.fix({"plane": a, "at": v})
    assert M.wrapped() < 0.05
    bd.export_step(bd.Box(100, 10, 10, align=LOW), f)  # a bar held round 60 % of its length is
    M = SC.CurvedModel(**SC.mesh_curved(f, 4))
    for a, v in (("y", 0), ("y", 10), ("z", 0), ("z", 10)):
        lo, hi = [-1, -1, -1], [60, 11, 11]
        lo["xyz".index(a)], hi["xyz".index(a)] = v - 1e-3, v + 1e-3
        M.fix({"box": [lo, hi]})
    assert M.wrapped() > 0.3


def test_pull_along_an_inside_corner_is_not_raised(tmp_path):
    """square tube in plain tension: 100 MPa along its inside corners, which do not open; across one the stress is next to nothing"""
    f = str(tmp_path / "t.step")
    bd.export_step(bd.Box(150, 40, 40, align=LOW) - bd.Pos(0, 4, 4) * bd.Box(150, 32, 32, align=LOW), f)
    A = 40 * 40 - 32 * 32
    M = SC.CurvedModel(**SC.mesh_curved(f, 6))
    M.fix({"plane": "x", "at": 0})
    M.load({"plane": "x", "at": 150}, force=[100.0 * A, 0, 0])
    M.D = np.array(sorted(M.fixed))
    M.solve(2e5, 0.3)
    S, x, _, _ = M.sharp_corner_stress(M.u)
    grows, rest = M.corner_opening(S, M.von_mises)
    k = (x[0] > 40) & (x[0] < 110)
    assert grows[k].max() < 5 and rest[k] == pytest.approx(100, rel=0.05)


def test_messages(bar):
    job = {**BAR, "geometry": bar, "yield_mpa": 250, "E_mpa": 2e5, "nu": 0.3}
    with pytest.raises(BadJob, match="x 0 to 100, y 0 to 20, z 0 to 10 mm"):
        SF.static_check({**job, "loads": [{"select": {"plane": "z", "at": 12}, "force": [0, 0, -100]}]}, "")
    assert "{SC." not in str(SF.static_check(job, "")["rows"])


def test_a_failed_row_is_printed(bar, tmp_path, capsys):
    from phlasma.core.jobs import run_verb
    run_verb("cad", "solid_fea", SF.solid_fea, {**BAR, "geometry": bar, "yield_mpa": 10, "E_mpa": 2e5, "nu": 0.3}, str(tmp_path / "o"))
    assert "factor of safety must be at least" in capsys.readouterr().err


@pytest.mark.parametrize("tool", ["solid_fea", "solid_buckling", "solid_plastic"])
def test_a_missing_face_is_found_before_meshing(tmp_path, tool):
    """a box without its end face took the mesher 10 minutes, and the answer was to use bigger elements"""
    import time
    from phlasma.cad import solid_buckling as SB
    from phlasma.cad import solid_plastic as SP
    m = trimesh.creation.box((100, 20, 10))
    m.update_faces(m.face_normals[:, 0] < 0.9)
    m.export(tmp_path / "open.stl")
    job = {"geometry": str(tmp_path / "open.stl"), "maxh_mm": 5, "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 235, "fixes": [{"select": {"plane": "x", "at": -50}}], "loads": [{"select": {"plane": "z", "at": 5}, "force": [0, 0, -50]}]}
    t = time.time()
    with pytest.raises(BadJob, match=r"not closed.*from \(50, -10, -5\) to \(50, 10, 5\)"):
        {"solid_fea": SF.static_check, "solid_buckling": SB.buckling_check, "solid_plastic": SP.plastic_check}[tool]({**job, **({"min_collapse_factor": 1.2} if tool == "solid_plastic" else {})}, "")
    assert time.time() - t < 5


def test_shear_along_an_inside_corner_grows_by_its_own_power(tmp_path):
    """angle bar 15 x 15 x 3 twisted by a couple: truth = the same bar with an r 0.4 fillet on a mesh that has settled, von Mises 105.9 MPa half way. Shear along a 90 degree corner grows as distance^-1/3,
    not ^-0.46 (longitudinal shear of a wedge, pi / (pi + turn) - 1)"""
    s = bd.Box(15, 3, 24, align=LOW) + bd.Box(3, 15, 24, align=LOW)
    bd.export_step(s, str(tmp_path / "a.step"))
    M = SC.CurvedModel(**SC.mesh_curved(str(tmp_path / "a.step"), 1.5, 0.3, 2))
    M.part_facets = True
    M.fix({"plane": "z", "at": 0})
    M.load({"box": [[-1, 10, 23.99], [4, 16, 24.01]]}, force=[100, 0, 0])
    M.load({"box": [[10, -1, 23.99], [16, 4, 24.01]]}, force=[0, -100, 0])
    M.D = np.array(sorted(M.fixed))
    M.solve(2e5, 0.3)
    S, x, size, turn = M.sharp_corner_stress(M.u)
    k = np.abs(x[2] - 12) < 3
    bare, raised = (M.corner_opening(S, M.von_mises, size, turn, q, 0.4)[2][k].max() for q in (1.0, SC.corner_raise(size, M.corner_read()(x))))
    assert 0.59 < bare / 105.9 < 1.14 and 1.0 < raised / 105.9 < 2.05  # the range measured for corners that are pulled open
