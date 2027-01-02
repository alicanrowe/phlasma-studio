"""Third adversarial review, 2 Jan 2027: solid_fea.static_check and the new parts of solid_bolted_fe, solid_plastic and solid_buckling. Every test states the RIGHT answer; the ones marked
strict xfail still fail: remove the mark with the fix. Findings 2 to 7 were fixed on 2 Jan 2027. Simulation only, nothing built."""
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


def test_2_thin_panel_has_buckled(tmp_path):
    """400 x 100 x 1 panel, all four edges held out of plane, pressed along its length at 96 MPa. Simply supported plate: 4 pi^2 E / (12 (1 - nu^2)) (t / b)^2 = 74 MPa, a factor of 0.77"""
    L, b, t = 400, 100, 1.0
    cr = 4 * math.pi ** 2 * 205e3 / (12 * 0.91) * (t / b) ** 2
    r = static(tmp_path, box(0, 0, 0, L, b, t), maxh_mm=30, loads=[{"select": at("x", L), "force": [-1.3 * cr * b * t, 0, 0]}],
               fixes=[{"select": at("x", 0), "dofs": "xz"}, *({"select": s, "dofs": "z"} for s in (at("x", L), at("y", 0), at("y", b))), {"select": {"near": [0, 0, 0], "radius": 0.01}, "dofs": "y", "on": "points"}])
    assert not r["pass"]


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


def test_6_plate_with_a_hole_and_a_margin_of_two(tmp_path):
    """steel plate 120 x 40 x 6, hole d 10 in the middle, pulled by 10.2 kN. Net section 56.7 MPa x Kt 2.42 (3 - 3.14 q + 3.667 q^2 - 1.527 q^3, q = d / width, Peterson) = 137 MPa against 275"""
    q, F = 10 / 40, 10200.0
    assert 275 / (F / (30 * 6) * (3 - 3.14 * q + 3.667 * q ** 2 - 1.527 * q ** 3)) > 2.0
    r = static(tmp_path, box(0, 0, 0, 120, 40, 6) - bd.Pos(60, 20, 3) * bd.Cylinder(5, 20), yield_mpa=275, maxh_mm=8, fixes=[{"select": at("x", 0)}], loads=[{"select": at("x", 120), "force": [F, 0, 0]}])
    assert r["pass"]


def test_7_square_steel_angle_with_a_nominal_margin_of_five(tmp_path):
    """6 mm steel angle, 40 wide, square inside corner, said to be ductile, static load. Root bending 6 F 44 / (40 x 6^2) is a fifth of yield, and the plastic moment is reached at 7.5 x the load.
    Refused until the job accepts a small yielded spot; then the section beside the corner is judged, so the same angle at 0.95 of yield in the root stays refused, and a brittle one is no such case"""
    from phlasma.core.jobs import BadJob
    F = 275 / 5 * 40 * 6 ** 2 / 6 / 44

    def angle(k=1.0, **kw):
        r = static(tmp_path, box(0, 0, 0, 50, 40, 6) + box(0, 0, 0, 6, 40, 60), yield_mpa=275, maxh_mm=6, fixes=[{"select": at("x", 0)}], loads=[{"select": at("x", 50), "force": [0, 0, -k * F]}], **kw)
        return r, dict(zip(r["result"]["row_names"], r["rows"]))
    r, rows = angle()
    assert not r["pass"] and "corner_radius_mm" in rows["sharp_corners"]["text"] and "corner_yielding" in rows["sharp_corners"]["text"]
    r, rows = angle(corner_yielding="accept")
    assert r["pass"] and 5 / 1.4 / 1.15 < rows["factor_of_safety"]["value"] < 5 and "not for loads that repeat" in rows["sharp_corners"]["text"]
    r, rows = angle(5 / 0.95, corner_yielding="accept", min_factor_of_safety=1)
    assert not rows["factor_of_safety"]["pass"] and not r["pass"]
    for bad in ({"corner_yielding": "accept", "material_kind": "brittle"}, {"corner_yielding": True}):
        with pytest.raises(BadJob, match="corner_yielding"):
            angle(**bad)


def test_8_flange_held_at_its_bolt_holes(tmp_path):
    """pipe 40 x 32 with a 10 mm flange and an r 4 fillet, held all through its four bolt holes, 5000 N across its end. Away from the holes' rims (over 1 mm) a mesh of 22000 elements has its peak
    on the fillet, 113 MPa per 4581 N. Right at the rims elastic stress is endless; it used to grow with every mesh (125, 154, 195 MPa)"""
    f = bd.extrude(bd.Circle(40), 10) + bd.Pos(0, 0, 10) * bd.extrude(bd.Circle(20), 50)
    f = f.solid().fillet(4, [e for e in f.edges() if e.geom_type == bd.GeomType.CIRCLE and abs(e.center().Z - 10) < 1e-3 and e.radius < 21]) - bd.extrude(bd.Circle(16), 60)
    spots = [(29 * math.cos(q), 29 * math.sin(q)) for q in (math.pi / 4, 3 * math.pi / 4, 5 * math.pi / 4, 7 * math.pi / 4)]
    for x, y in spots:
        f = f - bd.Pos(x, y, 0) * bd.extrude(bd.Circle(4), 10)
    job = {"maxh_mm": 10, "fixes": [{"select": {"box": [[x - 4.1, y - 4.1, -1], [x + 4.1, y + 4.1, 11]]}} for x, y in spots], "loads": [{"select": at("z", 60), "force": [5000, 0, 0]}]}
    r = static(tmp_path, f, yield_mpa=275, **job)
    assert r["pass"] and 0.95 < r["result"]["runs"][-1]["judged_stress_mpa"] / (113 * 5000 / 4581) < 1.25


@pytest.mark.parametrize("turn", [15, 45, 90, 120, 180])
def test_corner_power_solves_the_wedge(turn):
    from phlasma.cad import solid_common as SC
    a, q = math.radians(180 + turn), 1 - float(SC.corner_power(turn))
    assert abs(math.sin(q * a) + q * math.sin(a)) < 1e-9 and (turn != 90 or abs(q - 0.5445) < 1e-4)


def test_growth_of_bending_bound_and_solution(tmp_path):
    """far from buckling the growth of bending is bounded by 1 + 1.5 P / Pcr: above tan(x) / x (side load on a cantilever) and 1 / cos(x) (moment all along). Nearer, the solved state meets the exact
    beam-column"""
    from phlasma.cad import solid_common as SC
    for k in range(1, 201):
        q = BU.FAR_FROM_BUCKLING * k / 200
        x = math.pi / 2 * math.sqrt(q)
        assert 1 + 1.5 * q >= max(math.tan(x) / x, 1 / math.cos(x))
    L, b, h, E = 300.0, 20.0, 10.0, 205e3
    EI, W = E * b * h ** 3 / 12, b * h * h / 6
    bd.export_step(box(0, 0, 0, b, h, L), str(tmp_path / "p.step"))
    Pcr, H = math.pi ** 2 * EI / (4 * L ** 2), 100.0
    for share in (0.3, 0.7):
        P = share * Pcr
        M = BU.BucklingModel(**SC.mesh_curved(str(tmp_path / "p.step"), 8))
        M.fix(at("z", 0))
        M.load(at("z", L), force=[0, H, -P])
        M.solve(E, 0.3)
        k = math.sqrt(P / EI)
        v = M.second_order(1.0)
        assert SC.read_peak(M, [v], M.von_mises)["peak"] == pytest.approx(P / (b * h) + H * math.tan(k * L) / k / W, rel=0.05)
        assert M.second_order(1.1 / share) is None  # past buckling
