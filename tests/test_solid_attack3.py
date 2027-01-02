"""Third adversarial review, 2 Jan 2027: solid_fea.static_check and the new parts of solid_bolted_fe, solid_plastic and solid_buckling. Every test states the RIGHT answer; the ones marked
strict xfail still fail: remove the mark with the fix. Simulation only, nothing built."""
import math

import pytest

bd = pytest.importorskip("build123d")  # before netgen: see the import note in solid_fea.mesh_geometry
pytest.importorskip("skfem")
pytest.importorskip("netgen.occ")

from phlasma.cad import solid_bolted_fe as SB  # noqa: E402
from phlasma.cad import solid_buckling as BU  # noqa: E402
from phlasma.cad import solid_fea as SF  # noqa: E402

MIN3 = (bd.Align.MIN,) * 3
STEEL = {"E_mpa": 205e3, "nu": 0.3, "yield_mpa": 250, "material_kind": "ductile"}


def at(axis, v):
    return {"plane": axis, "at": float(v)}


def box(*v):
    return bd.Pos(*v[:3]) * bd.Box(v[3] - v[0], v[4] - v[1], v[5] - v[2], align=MIN3)


def static(tmp_path, shape, **kw):
    bd.export_step(shape, str(tmp_path / "p.step"))
    return SF.static_check({"geometry": "p.step", **STEEL, **kw}, str(tmp_path))


@pytest.mark.xfail(strict=True, reason="finding 1: the yield row of a tapped part whose metal is all within 0.75 d of the bolt axis shows the stress of mesh node 0")
def test_1_tapped_standoff_is_judged(tmp_path):
    """M12 in a steel standoff of 17.8 mm outside diameter, tapped over its whole 48 mm and held at its foot; 1700 N sideways 68 mm above the foot. Bending stress at the foot, with the bolt
    counted as solid metal of the standoff (too kind): 32 M / (pi D^3) = 209 MPa, against a yield of 150"""
    R, Le, T, H = 8.9, 48, 20, 1700.0
    assert 32 * H * (Le + T) / (math.pi * (2 * R) ** 3) > 1.35 * 150
    bd.export_step(bd.Pos(0, 0, -Le) * bd.extrude(bd.Circle(R) - bd.Circle(5.1), Le), str(tmp_path / "stand.step"))
    bd.export_step(box(-15, -15, 0, 15, 15, T) - bd.Cylinder(6.5, 100), str(tmp_path / "arm.step"))
    part = {"E_mpa": 205e3, "nu": 0.3}
    r = SB.bolted_fe_check({
        "bodies": {"arm": {"geometry": "arm.step", "maxh_mm": 8, **part, "yield_mpa": 640, "loads": [{"select": at("z", T), "force": [0, H, 0]}]},
                   "stand": {"geometry": "stand.step", "maxh_mm": 5, **part, "yield_mpa": 150, "fixes": [{"select": at("z", -Le)}]}},
        "contacts": [{"name": "joint", "a": "arm", "select_a": at("z", 0), "b": "stand", "select_b": at("z", 0), "friction": 0.2}],
        "bolts": [{"name": "b", "size": "M12", "class": "8.8", "head": {"body": "arm", "at": [0, 0, T]}, "thread": {"body": "stand", "at": [0, 0, 0], "length_mm": Le}, "preload_n": 18000}]}, str(tmp_path))
    assert not r["pass"]


@pytest.mark.xfail(strict=True, reason="finding 2: the buckling row is one coarse mesh x 0.9, here 3 x too stiff")
def test_2_thin_panel_has_buckled(tmp_path):
    """400 x 100 x 1 panel, all four edges held out of plane, pressed along its length at 96 MPa. Simply supported plate: 4 pi^2 E / (12 (1 - nu^2)) (t / b)^2 = 74 MPa, a factor of 0.77"""
    L, b, t = 400, 100, 1.0
    cr = 4 * math.pi ** 2 * 205e3 / (12 * 0.91) * (t / b) ** 2
    r = static(tmp_path, box(0, 0, 0, L, b, t), maxh_mm=30, loads=[{"select": at("x", L), "force": [-1.3 * cr * b * t, 0, 0]}],
               fixes=[{"select": at("x", 0), "dofs": "xz"}, *({"select": s, "dofs": "z"} for s in (at("x", L), at("y", 0), at("y", b))), {"select": {"near": [0, 0, 0], "radius": 0.01}, "dofs": "y", "on": "points"}])
    assert not r["pass"]


@pytest.mark.xfail(strict=True, reason="finding 3: two flat faces that meet at less than 75 degrees of turn are not a sharp corner, and no row says so")
def test_3_sharp_bend_of_74_degrees(tmp_path):
    """bar 10 x 20 bent by 74 degrees with a sharp inside corner, 560 N across its free end. With a real radius of 0.2 mm there (the one the tool assumes) a separate mesh of 3574 elements, plane strain,
    gives 445 MPa, with 1 mm 224 MPa, against a yield of 250. At 78 degrees the tool itself refuses it with a factor under 0.5"""
    def bend(turn):
        a, T = math.radians(turn), 10.0
        c, d = (40.0, T), (math.cos(a), math.sin(a))
        o = (c[0] + T * d[1], c[1] - T * d[0])
        end = lambda p: (p[0] + 50 * d[0], p[1] + 50 * d[1])  # noqa: E731
        face = bd.Plane.XZ * bd.Polygon((0, 0), (o[0] - o[1] * d[0] / d[1], 0), end(o), end(c), c, (0, T), align=None)
        return static(tmp_path, bd.extrude(face, -20), maxh_mm=12, fixes=[{"select": at("x", 0)}],
                      loads=[{"select": {"plane": {"point": [*end(c)[:1], 0, end(c)[1]], "normal": [d[0], 0, d[1]]}}, "force": [-560 * d[1], 0, 560 * d[0]]}])
    assert not bend(78)["pass"]
    assert not bend(74)["pass"]


@pytest.mark.xfail(strict=True, reason="finding 4: several solids are welded together unless the job says bonded: false; the other solid checks refuse until the job answers")
def test_4_loose_strips_are_not_one_bar(tmp_path):
    """two 5 mm strips lying on each other, 2 solids in the file, nothing said about a joint. Loose they share the load: 6 (P / 2) L / (b t^2) = 227 MPa, a factor of 1.10; as one bar it is half of that"""
    P = 378.0
    assert 250 / (6 * P / 2 * 100 / (20 * 5 ** 2)) == pytest.approx(1.10, abs=0.01)
    from phlasma.core.jobs import BadJob
    try:
        r = static(tmp_path, bd.Compound([box(0, 0, 0, 100, 20, 5), box(0, 0, 5, 100, 20, 10)]), maxh_mm=10, fixes=[{"select": at("x", 0)}], loads=[{"select": at("x", 100), "force": [0, 0, -P]}])
    except BadJob:
        return
    assert not r["pass"]


@pytest.mark.xfail(strict=True, reason="finding 5: peak stress is that of the straight shape; the buckling row does not add bending that grows with the axial load")
@pytest.mark.parametrize("tool", ["static", "buckling"])
def test_5_strut_with_side_load_yields_below_the_factor(tmp_path, tool):
    """cantilever 20 x 10 x 300, axial P = Pcr / 2.5 and side load H at the tip. First yield of the elastic beam-column, P / A + H tan(kL) / (k W) with k = sqrt(n P / E I), comes at n = 1.28, not 1.5"""
    L, b, h, E, sy = 300.0, 20.0, 10.0, 205e3, 250.0
    EI, W = E * b * h ** 3 / 12, b * h * h / 6
    P = math.pi ** 2 * EI / (4 * L ** 2) / 2.5
    H = (sy / 2.2 - P / (b * h)) * W / L
    k = math.sqrt(1.3 * P / EI)
    assert 1.3 * (P / (b * h) + H * math.tan(k * L) / k / W) > sy
    job = {"maxh_mm": 12, "fixes": [{"select": at("z", 0)}], "loads": [{"select": at("z", L), "force": [0, H, -P]}]}
    if tool == "static":
        r = static(tmp_path, box(0, 0, 0, b, h, L), **job)
    else:
        bd.export_step(box(0, 0, 0, b, h, L), str(tmp_path / "p.step"))
        r = BU.buckling_check({"geometry": "p.step", "E_mpa": E, "nu": 0.3, "yield_mpa": sy, "min_load_factor": 1.5, **job}, str(tmp_path))
    assert not r["pass"]


@pytest.mark.xfail(strict=True, reason="finding 6: the 40 % band on top of the default 1.5 asks for a true margin of 2.1 (STL 2.25) before any mesh change, so no part with a true margin of 2 can pass")
def test_6_plate_with_a_hole_and_a_margin_of_two(tmp_path):
    """steel plate 120 x 40 x 6, hole d 10 in the middle, pulled by 10.2 kN. Net section 56.7 MPa x Kt 2.42 (3 - 3.14 q + 3.667 q^2 - 1.527 q^3, q = d / width, Peterson) = 137 MPa against 275"""
    q, F = 10 / 40, 10200.0
    assert 275 / (F / (30 * 6) * (3 - 3.14 * q + 3.667 * q ** 2 - 1.527 * q ** 3)) > 2.0
    r = static(tmp_path, box(0, 0, 0, 120, 40, 6) - bd.Pos(60, 20, 3) * bd.Cylinder(5, 20), yield_mpa=275, maxh_mm=8, fixes=[{"select": at("x", 0)}], loads=[{"select": at("x", 120), "force": [F, 0, 0]}])
    assert r["pass"]


@pytest.mark.xfail(strict=True, reason="finding 7: an unfilleted ductile bracket is held to yield at an assumed 0.2 mm radius, so it needs a nominal margin of about 8")
def test_7_square_steel_angle_with_a_nominal_margin_of_five(tmp_path):
    """6 mm steel angle, 40 wide, square inside corner, said to be ductile, static load. Root bending 6 F 44 / (40 x 6^2) is a fifth of yield, and the plastic moment is reached at 7.5 x the load"""
    F = 275 / 5 * 40 * 6 ** 2 / 6 / 44
    r = static(tmp_path, box(0, 0, 0, 50, 40, 6) + box(0, 0, 0, 6, 40, 60), yield_mpa=275, maxh_mm=6, fixes=[{"select": at("x", 0)}], loads=[{"select": at("x", 50), "force": [0, 0, -F]}])
    assert r["pass"]
