"""Judge for phlasma.cad.solid_buckling (simulation only, nothing built). Deterministic (fixed start vectors), CPU only.

Published targets, each read on its page on 1 Jan 2027 (details and tables in docs/benchmarks/solid_buckling.md):
  rod       Ansys LS-DYNA Verification Manual VM-LSDYNA-SOLVE-039: load multiplier 60.56 (its own solids: 60.39)
  stepped   Ansys LS-DYNA Verification Manual VM-LSDYNA-SOLVE-040 (Roark 7th ed. table 15.1 case 2a): 22.50 (its own solids: 22.56)
            https://ansyshelp.ansys.com/public/Views/Secured/corp/v261/en/lsdyna_vm/vm-lsdyna-solve-039.html and -040.html
  plate     Code_Aster V3.03.110 SSLS110, section 3.3: 379.6, 1054.44 N/mm. https://ericca.uqtr.ca/fr13.6/man_v/v3/v3.03.110.pdf
  ring      Abaqus Benchmarks Guide 1.2.2: 7.5 lb/in2. https://ceae-server.colorado.edu/v2016/books/bmk/ch01s02ach15.html
  lateral   NAFEMS 3DNLG-4 as tabulated in Ansys VMR029-T4: BEAM189 0.01893 at ratio 1.0003, so target 0.018924; its SOLID185 gives 0.02002.
            https://ansyshelp.ansys.com/public/Views/Secured/corp/v252/en/ans_vm/vmr029t4.html
Closed form: fixed-pinned column, tan(kL) = kL (Euler) and tan(kL) = (1 - P/S) kL (Engesser shear), derived in the doc."""
import json
import math
import os

import numpy as np
import pytest

bd = pytest.importorskip("build123d")  # before netgen: see the import note in solid_fea.mesh_geometry
pytest.importorskip("netgen")
pytest.importorskip("skfem")

from phlasma.cad import solid_buckling as SB  # noqa: E402
from phlasma.cad import solid_common as SC  # noqa: E402
from phlasma.cad import solid_fea as SF  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

MINX = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)


def at(ax, v, dofs="xyz"):
    return {"select": {"plane": ax, "at": v}, "dofs": dofs}


def push(x, fx, **k):
    return {"select": {"plane": "x", "at": x}, "force": [fx, 0.0, 0.0], **k}


def block(xs, ys, zs, warp=None):
    """structured tet mesh on a tensor grid"""
    from skfem import MeshTet
    m = MeshTet.init_tensor(*(np.asarray(a, float) for a in (xs, ys, zs)))
    return {"points": (m.p if warp is None else warp(m.p)).T, "tets": m.t.T}


def err(r, ref, k=0):
    return r["factors"][k] / ref - 1


# ---------------------------------------------------------------- published benchmarks
def test_uniform_rod_lsdyna_039():
    rod = bd.Plane.YZ * bd.Cylinder(50, 2000, align=MINX)
    e = []
    for h in (80, 60):
        M, r = SB.run(rod, h, curvature=120 / h, fixes=[at("x", 0)], loads=[push(2000, -1e4)], E=2e5, nu=0.3, reverse=False)
        assert M.loads[0]["resultant_n"][0] == pytest.approx(-1e4, rel=1e-9)  # curved end face: the full load goes in
        e.append(err(r, 60.56))
        assert r["factors"][1] == pytest.approx(r["factors"][0], rel=2e-3)   # round section: the first mode is a pair
    assert abs(e[1]) < 0.005 and abs(e[1] - e[0]) < 0.001, e                  # settled: both meshes now keep the rod's volume
    assert abs(r["factors"][2] / (9 * 60.56) - 1) < 0.02                      # third root: Euler 9 x, less about 1 % shear


def stepped_beam(r1, E=2e5, n=40):
    """exact Euler factor of the stepped column: Hermite beam elements, 1000 N compression below the step, 1000 N tension above"""
    from scipy.linalg import eigh
    K, G = np.zeros((2, 4 * n + 2, 4 * n + 2))
    for e in range(2 * n):
        h, r, N = (200 / n, r1, -1000.0) if e < n else (100 / n, 5.0, 1000.0)
        d = slice(2 * e, 2 * e + 4)
        K[d, d] += E * math.pi * r ** 4 / 4 / h ** 3 * np.array([[12, 6 * h, -12, 6 * h], [6 * h, 4 * h * h, -6 * h, 2 * h * h], [-12, -6 * h, 12, -6 * h], [6 * h, 2 * h * h, -6 * h, 4 * h * h]])
        G[d, d] += N / (30 * h) * np.array([[36, 3 * h, -36, 3 * h], [3 * h, 4 * h * h, -3 * h, -h * h], [-36, -3 * h, 36, -3 * h], [3 * h, -h * h, -3 * h, 4 * h * h]])
    return 1 / eigh(-G[2:, 2:], K[2:, 2:], eigvals_only=True)[-1]


def test_stepped_rod_lsdyna_040():
    """The published 22.50 is Roark's tabulated K for I2 / I1 = 2, which is D 11.892 mm. The manual prints D 11.982 (ratio 2.06), for which the exact
    beam factor is 23.09. Until 1 Jan 2027 this test used 11.982 and met 22.50 only because the mesh had lost 1 % of the volume (see the doc)."""
    def solve(radius, h):
        rod = bd.Plane.YZ * bd.Cylinder(radius, 200, align=MINX) + bd.Plane.YZ.offset(200) * bd.Cylinder(5, 100, align=MINX)
        return SB.run(rod, h, curvature=10 / h, fixes=[at("x", 0)], loads=[push(300, 1000.0), push(200, -2000.0)], E=2e5, nu=0.3, modes=1)[1]
    r1 = 5 * 2 ** 0.25
    assert stepped_beam(r1) == pytest.approx(22.50, rel=1e-3)  # the published number, from the beam equation
    r = solve(r1, 8)
    assert abs(err(r, 22.50)) < 0.005, err(r, 22.50)
    assert r["reverse_factor"] < 0  # mixed tension and compression: the reversed load buckles too
    assert abs(err(solve(5.991, 8), stepped_beam(5.991))) < 0.01  # as printed in the manual; +2.0 % against 22.50


def plate(n):
    sym = [at("x", 0, "x"), at("y", 0, "y")]
    mid = [{"select": {"box": [[250, 0, 2.5], [250, 250, 2.5]]}, "dofs": "z", "on": "points"},
           {"select": {"box": [[0, 250, 2.5], [250, 250, 2.5]]}, "dofs": "z", "on": "points"}]
    g = np.linspace(0, 250, n + 1)
    # in the buckling step the edges also keep their tangent (Kirchhoff "hard" simple support); held statically that would block Poisson growth
    return SB.run(mesh=block(g, g, [0, 5]), fixes=sym + mid, loads=[push(250, -250.0)], E=2.1e5, nu=0.3, modes=2, reverse=False,
                  buckling_fixes=sym + [at("x", 250, "yz"), at("y", 250, "xz")])[1]


def test_square_plate_code_aster_ssls110_two_modes():
    a, b = plate(8), plate(18)
    for k, ref in enumerate((379.600, 1054.44)):
        assert abs(err(b, ref, k)) < 0.01, (k, err(b, ref, k))
        assert abs(err(b, ref, k)) < abs(err(a, ref, k))
    # k = 4.00 in q = k pi^2 D / L^2
    D = 2.1e5 * 125 / (12 * 0.91)
    assert b["factors"][0] * 500 ** 2 / (math.pi ** 2 * D) == pytest.approx(4.0, rel=0.01)


def ring(n, follower=True):
    g = block(np.linspace(0, np.pi / 2, n + 1), [99.5, 100.5], [0, 1], lambda p: np.array([p[1] * np.cos(p[0]), p[1] * np.sin(p[0]), p[2]]))
    return SB.run(mesh=g, fixes=[at("y", 0, "y"), at("x", 0, "x"), at("z", 0, "z")], E=30e6, nu=0.0, modes=2,
                  loads=[{"select": lambda x, y, z: np.hypot(x, y) > 100.4, "pressure": 1.0, "follower": follower}])[1]


def test_ring_external_pressure_abaqus_1_2_2():
    a, b = ring(12), ring(48)
    assert abs(err(b, 7.5)) < 0.005 and abs(err(b, 7.5)) < abs(err(a, 7.5))
    assert b["factors"][1] / b["factors"][0] == pytest.approx(5.0, rel=0.01)  # n = 4 against n = 2: (n^2 - 1) = 15 / 3
    assert b["pressure_stiffness_asymmetry"] < 0.05
    dead = ring(24, follower=False)["factors"][0]  # pressure that does not turn with the wall: unsafe by a third
    assert 1.28 < dead / 7.5 < 1.36


def test_lateral_buckling_narrow_cantilever_nafems_3dnlg4():
    e = []
    for half, n in (([0, 1.25, 2.5], 40), ([0, 0.8, 1.6, 2.2, 2.4, 2.5], 45)):
        z = [-v for v in half[:0:-1]] + half
        _, r = SB.run(mesh=block(np.r_[0, 0.3, 0.8, np.linspace(1.6, 100, n)], [-0.1, 0.1], z), fixes=[at("x", 0)],
                      loads=[{"select": {"plane": "x", "at": 100}, "force": [0, 0, -1]}], E=1e4, nu=0.0, modes=1)
        e.append(err(r, 0.01893 / 1.0003))
        assert r["reverse_factor"] == pytest.approx(-r["factors"][0], rel=0.01)  # symmetric section: up or down is the same
    assert abs(e[1]) < 0.02 and abs(e[1]) < abs(e[0]), e


def test_fixed_pinned_column_closed_form_two_modes():
    L, b, h, E, nu = 200.0, 20.0, 10.0, 2e5, 0.3
    EI, S = E * b * h ** 3 / 12, 10 * (1 + nu) / (12 + 11 * nu) * E / (2 * (1 + nu)) * b * h
    mid = {"select": {"box": [[L, 0, h / 2], [L, b, h / 2]]}, "on": "points", "dofs": "yz"}
    runs = [SB.run(mesh=block(np.linspace(0, L, n + 1), np.linspace(0, b, m + 1), np.linspace(0, h, k + 1)), fixes=[at("x", 0), mid],
                   loads=[push(L, -1.0)], E=E, nu=nu, modes=2)[1] for n, m, k in ((10, 2, 1), (40, 4, 2))]
    from scipy.optimize import brentq
    for i, kl in enumerate((4.493409, 7.725252)):  # roots of tan x = x
        load = lambda x: (x / L) ** 2 * EI / (1 + (x / L) ** 2 * EI / S)  # noqa: E731
        x = brentq(lambda x: math.sin(x) - (1 - load(x) / S) * x * math.cos(x), kl - 0.45, kl + 0.1)
        assert abs(err(runs[1], load(x), i)) < 0.01                     # Engesser
        assert runs[1]["factors"][i] < (kl / L) ** 2 * EI              # shear puts it below Euler
        assert abs(err(runs[1], load(x), i)) < abs(err(runs[0], load(x), i))


# ---------------------------------------------------------------- solver and physics
def strut(loads, **k):
    return SB.run(mesh=block(np.linspace(0, 100, 21), [0, 5, 10], [0, 5]), fixes=[at("x", 0)], loads=loads, E=7e4, nu=0.33, **k)


def test_iterative_route_matches_direct():
    g = block(np.linspace(0, 300, 7), np.linspace(0, 200, 5), np.linspace(0, 200, 5))
    r = [SB.run(mesh=g, fixes=[at("x", 0)], loads=[push(300, -1e6)], E=2e5, nu=0.3, modes=2, solver=s, reverse=False)[1] for s in ("direct", "amg")]
    assert "pyamg" in r[1]["solver"]["kind"] and "direct" in r[0]["solver"]["kind"]
    assert np.allclose(r[0]["factors"], r[1]["factors"], rtol=1e-6)


def test_too_big_and_stalled_fails_loudly(monkeypatch):
    monkeypatch.setattr(SB, "DIRECT_MAX_DOFS", 10)
    monkeypatch.setattr(SB, "CG_MAXITER", 2)
    g = block(np.linspace(0, 100, 31), [0, 5, 10], [0, 5])  # above pyamg's 2000-dof direct coarse level
    with pytest.raises(SB.BucklingError, match="stalled"):
        SB.run(mesh=g, fixes=[at("x", 0)], loads=[push(100, -1.0)], E=7e4, nu=0.33)


def test_constant_plus_scaled_load():
    _, one = strut([push(100, -1.0)])
    pcr = one["factors"][0]
    _, r = strut([push(100, -0.4 * pcr, constant=True), push(100, -1.0)])
    assert r["factors"][0] == pytest.approx(0.6 * pcr, rel=1e-3)
    _, r = strut([push(100, 0.5 * pcr, constant=True), push(100, -1.0)])  # constant tension helps
    assert r["factors"][0] == pytest.approx(1.5 * pcr, rel=1e-3)
    _, r = strut([push(100, -1.1 * pcr, constant=True), push(100, -1.0)])
    assert r["buckled_under_constant_load"] and r["constant_load_factor"] == pytest.approx(1 / 1.1, rel=1e-3)


def test_tension_has_no_buckling_factor_and_reverses():
    _, c = strut([push(100, -1.0)])
    _, t = strut([push(100, 1.0)])
    assert c["reverse_factor"] is None and t["factors"] == [] and t["reverse_factor"] == pytest.approx(-c["factors"][0], rel=1e-6)


def test_no_buckling_bound_is_proved(monkeypatch):
    """the reported lower bound, checked independently: every eigenvalue of K + lambda Ks from a dense solve is positive at the bound (and the same
    matrix built for compression is not), so the pivot-sign proof is not circular"""
    g = block(np.linspace(0, 60, 5), [0, 5], [0, 5])
    for fx, stable in ((1.0, True), (-1.0, False)):
        M, r = SB.run(mesh=g, fixes=[at("x", 0)], loads=[push(60, fx)], E=7e4, nu=0.33, bound=20000.0, prove_reverse=True)
        f = M.free
        Ks = M.geometric_stiffness(M.sig[False])[f][:, f].toarray()
        K = M.K[f][:, f].toarray()
        assert (np.linalg.eigvalsh(K + 20000.0 * Ks).min() > 0) == stable
        assert r["no_buckling_below"] == (20000.0 if stable else None)
        assert (r["reverse_no_buckling_below"] is None) == stable
    # an eigensolver that skips the lowest mode is caught by the same count
    real = SB.BucklingModel._eigs

    def skip(self, *a):
        pos, neg = real(self, *a)
        return pos[2:], neg
    monkeypatch.setattr(SB.BucklingModel, "_eigs", skip)
    with pytest.raises(SB.BucklingError, match="did not return"):
        SB.run(mesh=g, fixes=[at("x", 0)], loads=[push(60, -1.0)], E=7e4, nu=0.33)


def test_gravity_weight():
    M, _ = strut([{"gravity": [0, 0, -9.81]}], density=2700.0)
    assert M.loads[0]["resultant_n"] == pytest.approx([0, 0, -2700 * 100 * 10 * 5 * 1e-9 * 9.81], abs=1e-9)


def test_column_curve_and_knockdown_formulas():
    assert SB.column_curve(1.0, 1.0) == pytest.approx(0.658)
    assert SB.column_curve(1.0, 0.1) == pytest.approx(0.0877)
    assert SB.column_curve(2.0, math.inf) == 2.0
    assert SB.cylinder_knockdown(200, 1) == pytest.approx(1 - 0.901 * (1 - math.exp(-math.sqrt(200) / 16)))
    with pytest.raises(ValueError):
        SB.cylinder_knockdown(2000, 1)


# ---------------------------------------------------------------- the check
@pytest.fixture(scope="module")
def parts(tmp_path_factory):
    d = str(tmp_path_factory.mktemp("parts"))
    bd.export_step(bd.Box(200, 20, 4, align=(bd.Align.MIN,) * 3), os.path.join(d, "slim.step"))
    bd.export_step(bd.Box(40, 20, 20, align=(bd.Align.MIN,) * 3), os.path.join(d, "stub.step"))
    return d


def spec(**k):
    return {"name": "strut", "geometry": "slim.step", "maxh_mm": 14, "refine": 9, "E_mpa": 70e3, "nu": 0.33, "yield_mpa": 270, "min_load_factor": 2,
            "fixes": [at("x", 0)], "loads": [push(200, -100.0)], **k}


PCR = math.pi ** 2 * 70e3 * (20 * 4 ** 3 / 12) / (4 * 200 ** 2)  # free-end column: 460.6 N


def test_check_passes_and_rejects(parts):
    ok = SB.buckling_check(spec(), parts)
    assert ok["pass"], ok["rows"]
    j = ok["result"]["judged"]
    raw, coarse = (q["factors"][0] for q in ok["result"]["runs"][::-1])
    assert raw == pytest.approx(PCR / 100, rel=0.02) and j["elastic_finer_mesh"] == raw
    assert ok["rows"][0]["value"] == pytest.approx(raw - abs(coarse - raw)) and f"{raw:.3g} on the finer mesh" in ok["rows"][0]["text"]
    assert ok["rows"][1]["value"] == pytest.approx(0.877 * ok["rows"][0]["value"], rel=1e-6)  # slender: AISC elastic branch
    for r in ok["rows"]:
        assert set(r) == {"text", "plain", "pass", "value", "limit", "op", "unit", "method", "assumes"} and r["op"] in (">=", "<=")
    assert "imperfections" in ok["rows"][0]["assumes"] and "NO imperfection knock-down" in ok["rows"][0]["assumes"]
    json.dumps(ok)
    bad = SB.buckling_check(spec(loads=[push(200, -300.0)]), parts)  # 300 N on a 461 N strut: factor 1.5
    assert not bad["pass"] and [r["pass"] for r in bad["rows"]] == [False, False, True, True, True]
    kd = SB.buckling_check(spec(knockdown=0.4), parts)
    assert not kd["rows"][0]["pass"] and kd["rows"][0]["value"] == pytest.approx(0.4 * ok["rows"][0]["value"])


def test_check_judges_on_yield_when_elastic_buckling_is_above_yield(parts):
    r = SB.buckling_check(spec(geometry="stub.step", maxh_mm=10, refine=7, loads=[push(40, -60e3)]), parts)  # 150 MPa on a 270 MPa stub
    assert r["rows"][0]["pass"] and r["rows"][0]["value"] > 5
    assert not r["rows"][1]["pass"] and r["rows"][1]["value"] < 270 / 150 * 1.02
    assert "ABOVE yield" in r["rows"][1]["text"] and r["result"]["judged"]["elastic_buckling_valid"] is False


def test_check_tension_and_reversed_load(parts):
    pull = [push(200, 300.0)]
    r = SB.buckling_check(spec(loads=pull), parts)
    row = r["rows"][0]
    assert r["pass"] and row["value"] == pytest.approx(10 * 2) and "LOWER BOUND" in row["text"] and r["result"]["judged"]["elastic_is_lower_bound"]
    assert all(math.isfinite(q["value"]) and math.isfinite(q["limit"]) for q in r["rows"])  # verify turns None or inf into a failed row
    r = SB.buckling_check(spec(loads=pull, reversible=True), parts)
    assert not r["pass"] and any("eversed" in q["text"] and not q["pass"] for q in r["rows"])


def test_tension_with_an_unconverged_solver_still_fails(parts, monkeypatch):
    def give_up(*a, **k):
        raise SB.ArpackError(-9999)
    monkeypatch.setattr(SB, "eigsh", give_up)
    r = SB.buckling_check(spec(loads=[push(200, 300.0)]), parts)
    assert not r["pass"] and r["rows"][0]["value"] is None and "NOT FOUND" in r["rows"][0]["text"]


def test_thin_curved_shell_needs_a_knockdown(parts):
    bd.export_step(bd.Plane.YZ * (bd.Cylinder(20, 30, align=MINX) - bd.Cylinder(18.5, 30, align=MINX)), os.path.join(parts, "tube.step"))
    s = spec(geometry="tube.step", maxh_mm=7, refine=5, loads=[push(30, -10e3)], max_mesh_change=0.3)
    r = SB.buckling_check(s, parts)
    bad = [q for q in r["rows"] if not q["pass"]]
    assert not r["pass"] and len(bad) == 1 and "knockdown" in bad[0]["text"] and 10 < bad[0]["value"] < 20  # R/t is 12.8
    q = SB.buckling_check({**s, "knockdown": 1.0}, parts)  # given, even as 1.0: accepted
    assert q["pass"] and not any("knock-down:" in z["text"] for z in q["rows"])


def test_shell_detector_flat_and_solid_parts_do_not_trip():
    flat = bd.Box(200, 100, 2)
    flat = bd.fillet(flat.edges().filter_by(bd.Axis.Z), 20) - bd.Cylinder(30, 10) - bd.Pos(60, 30, 0) * bd.Cylinder(3, 10)
    both = {"plate with round corners and holes": (flat, 15, False), "rod": (bd.Cylinder(10, 100), 10, False),
            "washer": (bd.Cylinder(20, 1) - bd.Cylinder(10, 1), 5, False), "thick tube": (bd.Cylinder(50, 100) - bd.Cylinder(40, 100), 20, False),
            "tube": (bd.Cylinder(50, 100) - bd.Cylinder(48, 100), 20, True), "sphere": (bd.Sphere(50) - bd.Sphere(48), 20, True),
            "panel": ((bd.Cylinder(200, 100) - bd.Cylinder(198, 100)) & bd.Pos(200, 0, 0) * bd.Box(60, 80, 100), 15, True)}
    for name, (part, h, shell) in both.items():
        m = SB.SC.mesh_curved(part, h)
        assert (SB.BucklingModel(**m).thin_curved() is not None) == shell, name
        if name in ("rod", "tube"):  # no CAD curvature (STL): the angles between neighbouring facets decide
            assert (SB.BucklingModel(**{**m, "mid": None}).thin_curved() is not None) == shell, name


def test_check_fails_when_mesh_unsettled_or_solver_fails(parts, monkeypatch):
    r = SB.buckling_check(spec(max_mesh_change=1e-5), parts)
    assert not r["pass"] and [q["pass"] for q in r["rows"]] == [True, True, True, False, True]
    r = SB.buckling_check(spec(loads=[push(200, -600.0, constant=True), push(200, -1.0)]), parts)
    assert not r["pass"] and "constant load alone" in r["rows"][0]["text"]
    monkeypatch.setattr(SB, "MAX_RESIDUAL", 1e-30)
    r = SB.buckling_check(spec(), parts)
    assert not r["pass"] and r["rows"][0]["value"] is None and "NOT FOUND" in r["rows"][0]["text"]


# ---------------------------------------------------------------- false passes found by the independent reviewer, 1 Jan 2027
def rows_of(r):
    return dict(zip(r["result"]["row_names"], r["rows"]))


@pytest.fixture(scope="module")
def bar(parts):
    """10 x 10 x 150 mm cantilever, E 200 GPa: Euler 18 277 N"""
    bd.export_step(bd.Box(150, 10, 10, align=(bd.Align.MIN,) * 3), os.path.join(parts, "bar.step"))
    return {"geometry": "bar.step", "maxh_mm": 16, "refine": 10, "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 5000, "min_load_factor": 3, "fixes": [at("x", 0)]}


def test_review_small_overloaded_member_fails(parts):
    """A5: an 8 mm pin at 600 MPa (yield 250) on a big block, 0.1 % of the volume, used to pass with 5.16; load / area gives 0.42"""
    low = (bd.Align.CENTER, bd.Align.CENTER)
    bd.export_step(bd.Box(50, 50, 30, align=(*low, bd.Align.MAX)) + bd.Cylinder(4, 12, align=(*low, bd.Align.MIN)), os.path.join(parts, "pin.step"))
    load = {"select": {"plane": "z", "at": 12}, "force": [0, 0, -600 * 16 * math.pi]}
    s = {"geometry": "pin.step", "maxh_mm": 14, "refine": 11, "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 250, "min_load_factor": 2, "max_mesh_change": 0.3,
         "fixes": [at("z", -30)], "loads": [load]}
    r = rows_of(SB.buckling_check(s, parts))
    assert not r["peak_yield"]["pass"] and r["peak_yield"]["value"] < 0.43
    assert not r["load_factor_with_yield"]["pass"] and r["load_factor_with_yield"]["value"] < 0.43
    M, q = SB.run(os.path.join(parts, "pin.step"), 11, fixes=s["fixes"], loads=[{**load, "force": [0, 0, 600 * 16 * math.pi]}], E=2e5, nu=0.3, reverse=False)
    assert 600 * 0.95 < q["peak_von_mises_mpa"] < 600 * 1.6  # in tension there is no buckling mode to point at the pin: the peak still does


def test_review_pressure_on_a_free_end_is_judged_as_dead_load(parts, bar):
    """A6: the follower model alone said 14.0; a real press pushes along a fixed line: 3.66"""
    r = SB.buckling_check({**bar, "min_load_factor": 5, "loads": [{"select": {"plane": "x", "at": 150}, "pressure": 50}]}, parts)
    fine = r["result"]["runs"][-1]
    assert not r["pass"] and r["rows"][0]["value"] == pytest.approx(3.655, rel=0.02)
    assert fine["pressure_model_judged"] == "dead" and "flutter" in r["rows"][0]["assumes"]


def test_review_soft_stub_is_not_told_it_cannot_buckle(parts):
    """A7: E 5 MPa, yield 15 MPa: buckles at 1.26 x load (stress 0.1 E), which the old 0.1 E search limit hid"""
    bd.export_step(bd.Box(10, 10, 11, align=(bd.Align.MIN,) * 3), os.path.join(parts, "rubber.step"))
    s = {"geometry": "rubber.step", "maxh_mm": 6, "refine": 4, "E_mpa": 5.0, "nu": 0.49, "yield_mpa": 15.0, "fixes": [at("z", 0)],
         "loads": [{"select": {"plane": "z", "at": 11}, "force": [0, 0, -0.1057 * 5 * 100 / 1.2]}], "max_mesh_change": 0.2}
    r = SB.buckling_check(s, parts)
    assert not r["pass"] and 1.0 < r["result"]["judged"]["elastic"] < 1.35 and not rows_of(r)["small_strain"]["pass"]


def test_review_constant_load_close_to_buckling_fails(parts, bar):
    """A8: 98 % of the buckling load is always there and the scaled load pulls: only the constant-load row can see it"""
    r = SB.buckling_check({**bar, "loads": [push(150, -0.98 * 18277, constant=True), push(150, 2000.0)]}, parts)
    c = rows_of(r)["constant_load_factor"]
    assert not r["pass"] and rows_of(r)["load_factor"]["pass"] and not c["pass"] and c["value"] == pytest.approx(1.02, abs=0.02)
    r = SB.buckling_check({**bar, "loads": [push(150, -0.2 * 18277, constant=True), push(150, 2000.0)]}, parts)
    assert r["pass"] and rows_of(r)["constant_load_factor"]["value"] == pytest.approx(5.0, rel=0.02)


def test_review_half_model_needs_symmetry_and_finds_the_weak_mode(parts):
    """A14: a 20 x 10 x 300 strut cut in half (5 mm): the cut face hides the weak mode, factor 5.99 instead of 1.51"""
    bd.export_step(bd.Box(300, 20, 5, align=(bd.Align.MIN,) * 3), os.path.join(parts, "half.step"))
    s = {"geometry": "half.step", "maxh_mm": 30, "refine": 20, "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 1000, "fixes": [at("x", 0), at("z", 0, "z")],
         "loads": [push(300, -9138.5 / 3)]}
    r = SB.buckling_check(s, parts)
    assert not r["pass"] and [n for n, q in rows_of(r).items() if not q["pass"]] == ["symmetry_given"]
    r = SB.buckling_check({**s, "symmetry": True}, parts)
    assert not r["pass"] and r["rows"][0]["value"] == pytest.approx(1.5, rel=0.02) and r["result"]["judged"]["supports"] == "antisymmetric about z = 0"
    r = SB.buckling_check({**s, "symmetry": False}, parts)  # a real two-sided guide: passes, and the record says who claimed it
    assert r["pass"] and "the spec states that face z = 0 is a real two-sided guide, not a symmetry plane" in r["rows"][0]["text"].replace("The spec", "the spec")
    # review 2: buckling supports that hold the same face answer nothing, and let the question through
    r = SB.buckling_check({**s, "buckling_fixes": s["fixes"]}, parts)
    assert not r["pass"] and not rows_of(r)["symmetry_given"]["pass"]
    r = SB.buckling_check({**s, "buckling_fixes": [at("x", 0), at("z", 0, "xy")]}, parts)  # the normal let go: the weak mode is there
    assert "symmetry_given" not in rows_of(r) and r["rows"][0]["value"] == pytest.approx(1.5, rel=0.02)


def test_review_turned_half_model(parts):
    """review 2: the same half strut turned 1 degree about x slipped past a detector that only knew faces square to the axes"""
    a = math.radians(1)
    bd.export_step(bd.Rotation(1, 0, 0) * bd.Box(300, 20, 5, align=(bd.Align.MIN,) * 3), os.path.join(parts, "turned.step"))
    face = {"select": {"plane": {"point": [0, 0, 0], "normal": [0, -math.sin(a), math.cos(a)]}}, "dofs": "z"}
    s = {"geometry": "turned.step", "maxh_mm": 30, "refine": 20, "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 1000, "fixes": [at("x", 0), face], "loads": [push(300, -9138.5 / 3)]}
    r = SB.buckling_check(s, parts)
    assert [n for n, q in rows_of(r).items() if not q["pass"]] == ["symmetry_given"] and "with normal (" in rows_of(r)["symmetry_given"]["text"]
    for extra in ({"symmetry": True}, {"symmetry": True, "buckling_fixes": [at("x", 0), {**face, "dofs": "xy"}]}):  # came out 15 % too strong
        with pytest.raises(BadJob, match="not square to x, y or z"):
            SB.buckling_check({**s, **extra}, parts)


def test_review_two_loose_blocks_are_not_welded(parts):
    """A12"""
    two = [bd.Pos(x, 0, 0) * bd.Box(50, 10, 10, align=(bd.Align.MIN,) * 3) for x in (0, 50)]
    bd.export_step(bd.Compound(children=two), os.path.join(parts, "stack.step"))
    s = spec(geometry="stack.step", loads=[push(100, -100.0)])
    with pytest.raises(BadJob, match="bonded"):
        SB.buckling_check(s, parts)
    assert SB.buckling_check({**s, "bonded": True}, parts)["pass"]


@pytest.mark.parametrize("change", [
    {"geometry": "missing.step"}, {"geometry": None}, {"maxh_mm": -1}, {"maxh_mm": "x"}, {"refine": 13}, {"yield_mpa": None}, {"nu": 0.5},
    {"min_load_factor": float("nan")}, {"knockdown": 1.5}, {"loads": []}, {"fixes": [at("x", 999)]}, {"fixes": [at("x", 0, "x")]},
    {"loads": [{"select": {"plane": "x", "at": 200}}]}, {"loads": [push(200, -1.0, constant=True)]}, {"loads": [{"gravity": [0, 0, -9.81]}]},
    {"loads": [push(200, -1.0, constant="false")]}, {"loads": [{**push(200, -1.0), "follower": "no"}]}, {"reversible": "false"}, {"symmetry": True},
    {"loads": [push(200, float("nan"))]}, {"loads": [push(0, -1.0)]}, {"loads": [push(200, -1.0, forse=2)]}, {"fixes": [{**at("x", 0), "on": "point"}]},
    {"fixes": [{"select": {"plane": "x", "at": 0, "tolerance": 1}}]}, {"density_kg_m3": 2.7}, {"fixes": [at("x", 0, "xq")]},
    {"material": "unobtainium"}, {"typo": 1}, {"reversible": True, "loads": [push(200, -1.0), push(200, 1.0, constant=True)]}])
def test_bad_input(parts, change):
    with pytest.raises(BadJob):
        SB.buckling_check(spec(**change), parts)


def test_verb_writes_results(parts, tmp_path):
    job = {k: v for k, v in spec().items() if k != "min_load_factor"}
    res = SB.solid_buckling({**job, "_dir": parts}, str(tmp_path), lambda *a, **k: None)
    assert res["checks"]["load_factor"]["pass"] and res["checks"]["load_factor"]["limit"] == SB.DEFAULT_MIN_LOAD_FACTOR
    s = json.load(open(res["outputs"]["summary"]))
    assert s["result"]["label"] == "simulation only, nothing built" and "default, not a standard" in s["rows"][0]["assumes"]
    z = np.load(res["outputs"]["modes_npz"])
    assert z["modes"].shape[1:] == z["points"].shape and np.abs(z["modes"][0]).max() == pytest.approx(1.0, rel=0.05)


# ---------------------------------------------------------------- cases and bars of the 17 Dec 2026 solver this module replaced (solid_fea_eigen)
# bar 200 x 10 x 10 mm, E 200 GPa, nu 0.3
OLD_REF = math.pi ** 2 * 200e3 * (10.0 * 10.0 ** 3 / 12) / (2 * 200.0) ** 2


@pytest.fixture(scope="module")
def old_meshes():
    return {h: SF.mesh_geometry(bd.Box(200, 10, 10, align=(bd.Align.MIN,) * 3), h) for h in (10.0, 5.0)}


@pytest.fixture(scope="module")
def old_buck(old_meshes):
    return {h: SB.run(mesh=m, fixes=[{"select": {"plane": "x", "at": 0.0}}], loads=[push(200.0, -1.0)], E=200e3, nu=0.3, modes=3, reverse=False)[1]["factors"]
            for h, m in old_meshes.items()}


def test_old_euler_buckling_fixed_free(old_buck):
    lam = old_buck[5.0]
    assert abs(lam[0] / OLD_REF - 1) < 0.03 and abs(lam[1] / OLD_REF - 1) < 0.03, lam
    assert abs(lam[2] / (9 * OLD_REF) - 1) < 0.05, lam


def test_old_buckling_convergence(old_buck):
    e = [abs(old_buck[h][0] / OLD_REF - 1) for h in (10.0, 5.0)]
    assert e[1] < e[0] < 0.03, e


def test_old_tension_has_no_positive_buckling(old_meshes):
    _, r = SB.run(mesh=old_meshes[10.0], fixes=[{"select": {"plane": "x", "at": 0.0}}], loads=[push(200.0, 1.0)], E=200e3, nu=0.3, modes=2)
    assert r["factors"] == [] and abs(-r["reverse_factor"] / OLD_REF - 1) < 0.03


def test_old_job_keys_and_outputs(tmp_path):
    bd.export_step(bd.Box(200, 10, 10, align=(bd.Align.MIN,) * 3), str(tmp_path / "bar.step"))
    job = {"geometry": "bar.step", "_dir": str(tmp_path), "maxh_mm": 10.0, "material": "1018_cold_drawn", "fixes": [{"select": {"plane": "x", "at": 0.0}}],
           "loads": [{"select": {"plane": "x", "at": 200.0}, "force": [-1000.0, 0.0, 0.0]}], "n_modes": 2, "min_load_factor": 2.0}
    res = SB.solid_buckling(job, str(tmp_path / "buck"), lambda *a, **k: None)
    s = json.load(open(res["outputs"]["summary"]))
    assert abs(s["first_load_factor"] / (math.pi ** 2 * 207e3 * (10.0 ** 4 / 12) / 400.0 ** 2 / 1000.0) - 1) < 0.03
    assert res["checks"]["load_factor"]["pass"] and res["checks"]["load_factor"]["min"] == 2.0
    assert len(s["load_factors"]) == 2 and res["metrics"]["first_load_factor"] == s["first_load_factor"]
    z = np.load(res["outputs"]["modes_npz"])
    assert z["modes"].shape == (2, len(z["points"]), 3) and np.allclose(z["load_factors"], s["load_factors"])
    assert "modes_vtu" not in res["outputs"] or os.path.exists(res["outputs"]["modes_vtu"])
    # an old job with no yield stress still runs and writes its modes, but cannot pass the yield check
    job = {**{k: v for k, v in job.items() if k != "material"}, "E_mpa": 207e3, "nu": 0.29, "maxh_mm": 25.0, "refine": 15.0}
    res = SB.solid_buckling(job, str(tmp_path / "buck2"), lambda *a, **k: None)
    assert res["checks"]["load_factor"]["pass"] and not res["checks"]["load_factor_with_yield"]["pass"] and os.path.exists(res["outputs"]["modes_npz"])


# ---------------------------------------------------------------- review 2, 1 Jan 2027
def test_review_folding_elements_keep_their_volume(tmp_path, monkeypatch):
    """10 x 600 mm rod: whole elements went back on their chords, 8 % of the volume went with them and the factor came out 0.85 of Euler's"""
    from skfem import MeshTet
    path = str(tmp_path / "rod.step")
    bd.export_step(bd.Cylinder(5, 600, align=MINX), path)
    raw = SC._mesh_once(path, 8, 0.3, 1.5, ())
    assert raw["cad_volume"] == pytest.approx(math.pi * 25 * 600, rel=1e-9)
    m = MeshTet(raw["points"].T, raw["tets"].T)
    c, touched = SC.curve_mesh(m, raw["mid"])
    assert touched > 1000 and abs(SC.mesh_volume(c) / raw["cad_volume"] - 1) < 0.01  # was 0.078
    assert abs(SC.volume_error(raw)) > SC.MAX_VOLUME_ERROR  # so mesh_curved does not hand this mesh out
    monkeypatch.setattr(SC, "MAX_VOLUME_ERROR", 1e-9)
    with pytest.raises(SC.SolidError, match="does not fill the part"):
        SC.mesh_curved(bd.Cylinder(5, 5), 12, curvature=0.5)


def test_review_thin_web_is_not_filled_in(tmp_path):
    """a straightened edge on a hole's wall fills the hole: the unsafe side"""
    s = bd.Box(120, 20, 3, align=(bd.Align.MIN,) * 3)
    for x in (50.2, 69.8):
        s -= bd.Pos(x, 10, 0) * bd.Cylinder(9.6, 10)
    for h in (20, 8):
        g = SC.mesh_curved(s, h)
        assert SC.volume_error(g) < 0.005 and g["maxh_used"] < h  # was 0.013 at both sizes; now meshed again, finer


def test_review_job_file_through_the_cli(parts, tmp_path, capsys):
    """review 2: load_job adds _path and _job_dir, and the verb refused every job file because of them"""
    from phlasma.core.cli import main

    def cli(job, name):
        path = os.path.join(parts, name + ".json")
        with open(path, "w") as f:
            json.dump(job, f)
        code = main(["cad", "solid_buckling", path, "--out", str(tmp_path / name), "--json"])
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    code, run = cli(spec(), "good")
    assert code == 0 and run["status"] == "ok", run
    half = spec(fixes=[at("x", 0), at("y", 0, "y")])  # no word on symmetry, and no yield stress: solved, but never passed
    del half["yield_mpa"]
    code, run = cli(half, "half")
    assert code != 0 and run["status"] == "check_failed" and not run["checks"]["symmetry_given"]["pass"] and not run["checks"]["load_factor_with_yield"]["pass"]
    code, run = cli(spec(min_load_facter=9), "typo")
    assert run["status"] == "bad_job" and "min_load_facter" in json.dumps(run)


def test_review_loose_limits_and_wrong_units(parts):
    for bad in ({"E_mpa": 70e9}, {"yield_mpa": 270e6}, {"min_load_factor": 0.1}, {"min_peak_yield_factor": 0.5}, {"max_mesh_change": 0.5}):
        with pytest.raises(BadJob):
            SB.buckling_check(spec(**bad), parts)
    r = rows_of(SB.buckling_check(spec(max_mesh_change=0.2, min_peak_yield_factor=1), parts))
    assert "loosened by the spec: 20 instead of 5" in r["mesh_convergence"]["text"] and "sets this limit below" in r["peak_yield"]["text"]


def test_review_free_end_pressure_sealed_as_failed(tmp_path):
    """round rod, pressure on its free end at half the dead-load Euler value: follower pressure alone would find nothing. Through the real verify()."""
    from phlasma.cad import verify as V
    bd.export_step(bd.Cylinder(5, 200, align=MINX), str(tmp_path / "rod.step"))
    p = math.pi ** 2 * 2e5 * (math.pi * 625 / 4) / (4 * 200 ** 2) / 2 / (math.pi * 25)
    s = {"name": "rod", "geometry": "rod.step", "maxh_mm": 12, "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 5000, "min_load_factor": 3, "fixes": [at("z", 0)],
         "loads": [{"select": {"plane": "z", "at": 200}, "pressure": p}]}
    r = V.verify({"name": "t", "_dir": str(tmp_path), "no_cache": True, "stages": {"buckling": [s]}}, str(tmp_path / "out"), lambda *a, **k: None)
    rec = json.load(open(r["outputs"]["sealed_record"]))
    assert (rec.get("record") or rec)["status"] == "failed" and not r["checks"]["no_requirement_failed"]["pass"]


def test_cholesky_against_dense():
    """the multifrontal factor: solves like a dense solver, and tells a definite matrix from an indefinite one"""
    import scipy.sparse as sp
    m = SB.BucklingModel(**block(np.linspace(0, 6, 7), [0, 1, 2, 3], [0, 1, 2]))
    from skfem.models.elasticity import linear_elasticity
    K = linear_elasticity(1.0, 1.0).assemble(m.basis).tocsr()
    free = np.nonzero(m.basis.doflocs[0] > 0)[0]
    lin = SB._SPDSolver(K, free, m.basis.doflocs, "direct")
    A, b = lin.Kff.toarray(), np.random.default_rng(0).standard_normal(len(free))
    assert np.allclose(lin.solve(b), np.linalg.solve(A, b), rtol=1e-8)
    low = np.linalg.eigvalsh(A)[0]
    eye = sp.identity(len(free), format="csr")
    assert lin.definite(lin.Kff - 0.99 * low * eye) and not lin.definite(lin.Kff - 1.01 * low * eye)


# ---------------------------------------------------------------- peak stress at coarse fillets, its error band, and slivers (real parts, 1 Jan 2027)
def static(part_or_mesh, h, fixes, loads, curvature=1.0):
    """the static step alone, with the peak stress at load factor 1"""
    from skfem.models.elasticity import lame_parameters, linear_elasticity
    M = SB.BucklingModel(**(part_or_mesh if isinstance(part_or_mesh, dict) else SC.mesh_curved(part_or_mesh, h, curvature=curvature)))
    for fx in fixes:
        M.fix(**fx)
    for ld in loads:
        M.load(**ld)
    M.lam, M.mu = lame_parameters(2e5, 0.3)
    M.D = np.array(sorted(M.fixed))
    free, u = M._free(M.D), np.zeros(M.basis.N)
    u[free] = SB._SPDSolver(linear_elasticity(M.lam, M.mu).assemble(M.basis).tocsr(), free, M.basis.doflocs).solve(M.sets[False][free])
    M.u_sets, M.w = {False: u, True: 0 * u}, M.basis.dx
    M.sig = {k: M._stress_q(v) for k, v in M.u_sets.items()}
    return M, M.peak_stress(0.0, 1.0)


def stepped_bar(r=2.5):
    """flat bar 30 wide, then 20, 4 thick, 100 long, with fillets r; 3200 N pulls 40 MPa in the narrow part"""
    low = (bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN)
    s = bd.Box(50, 30, 4, align=low) + bd.Pos(49, 0, 0) * bd.Box(51, 20, 4, align=low)
    e = [q for q in s.edges().filter_by(bd.Axis.Z) if abs(q.center().X - 50) < 1e-6 and abs(abs(q.center().Y) - 10) < 1e-6]
    return bd.fillet(e, r) if r else s


STEP_PEAK = 85.9  # von Mises at the r 2.5 fillet on meshes down to 0.07 r (84.95 averaged, 87.2 in one element); a handbook Kt of 2.076 gives 83.0


def test_coarse_fillet_is_not_taken_for_a_corner():
    """the fillet was skipped as a sharp corner on coarse meshes and read 23-26 % low; its elements counted with their mean stress"""
    for h, c in ((7 / 1.5, 1.5), (12 / 1.5, 1.5), (60, 1.0)):
        M, peak = static(stepped_bar(), h, [at("x", 0)], [push(100, 3200)], c)
        assert len(M._corner_edges()[0]) == 0 and -0.14 < peak / STEP_PEAK - 1 < 0.05, (h, peak)
    M, peak = static(stepped_bar(0), 7, [at("x", 0)], [push(100, 3200)])  # no fillet: two real corner lines, still left out
    x = M.mesh.p[:, np.unique(M._corner_edges()[0])]
    assert np.allclose(x[0], 50) and np.allclose(np.abs(x[1]), 10) and 40 < peak < 80


def test_stl_fillet_counts_and_stl_corner_does_not(tmp_path):
    for r in (2.5, 0):
        path = str(tmp_path / f"r{r}.stl")
        bd.export_stl(stepped_bar(r), path, tolerance=0.1, angular_tolerance=0.8)  # the fillet is two or three flats
        m = SC.mesh_curved(path, 6)
        assert "surface" in m and (len(static(m, 6, [at("x", 0)], [push(100, 3200)])[0]._corner_edges()[0]) > 0) == (r == 0)  # the surface behind the facets tells them apart
        m = SF.mesh_apart(path, 6)  # and the flat facets as they are, used where no surface is found:
        M, peak = static({**m, "stl_corners": SB.stl_facts(path)["corners"]}, 6, [at("x", 0)], [push(100, 3200)])
        assert (len(M._corner_edges()[0]) > 0) == (r == 0)
        if r:
            assert peak * (1 + SB.STRESS_BAND_FACETS) > STEP_PEAK


def test_peaks_against_published_factors_with_the_band():
    """hole d 8 in a 20 mm bar, Kt 2.233 on the net section (solid_contact.md [8]); shoulder 30 / 20 r 2 in bending, stress_concentration.py"""
    from phlasma.cad.stress_concentration import kt_shoulder_bending
    hole = bd.Box(100, 20, 4, align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN)) - bd.Pos(50, 0, 0) * bd.Cylinder(4, 20)
    want = 2.233 * 4000 / (12 * 4)
    for h in (100, 5):
        peak = static(hole, h, [at("x", 0)], [push(100, 4000)])[1]
        assert want < peak * (1 + SB.STRESS_BAND) < 1.5 * want
    s = bd.Cylinder(15, 40, align=MINX) + bd.Pos(0, 0, 39) * bd.Cylinder(10, 61, align=MINX)
    s = bd.fillet([q for q in s.edges().filter_by(bd.GeomType.CIRCLE) if abs(q.center().Z - 40) < 1e-6 and abs(q.radius - 10) < 1e-6], 2)
    want = kt_shoulder_bending(30, 20, 2) * 32 * 1000 * 58 / (math.pi * 20 ** 3)  # the largest principal stress; von Mises there is 8 % lower
    peak = static(s, 100, [at("z", 0)], [{"select": {"plane": "z", "at": 100}, "force": [1000, 0, 0]}])[1]
    assert want < peak * (1 + SB.STRESS_BAND) < 1.5 * want


def test_part_over_yield_at_a_fillet_fails_and_a_sound_one_passes(tmp_path):
    bd.export_step(stepped_bar(), str(tmp_path / "bar.step"))
    s = {"geometry": "bar.step", "maxh_mm": 7, "E_mpa": 2e5, "nu": 0.3, "min_load_factor": 1, "fixes": [at("x", 0)], "loads": [push(100, 3200)]}
    for over, ok in ((1.3, False), (1.06, False), (1 / 1.7, True)):  # 1.06 passed until 1 Jan 2027
        r = SB.buckling_check({**s, "yield_mpa": STEP_PEAK / over}, str(tmp_path))
        q = rows_of(r)["peak_yield"]
        assert q["pass"] == ok and r["pass"] == ok and "the error band" in q["text"] and q["value"] < 1 / over
    inside = rows_of(SB.buckling_check({**s, "yield_mpa": STEP_PEAK * 1.06}, str(tmp_path)))["peak_yield"]  # a settled peak still keeps 10 %
    assert not inside["pass"] and "INSIDE the known error" in inside["text"]
    wide = SB.buckling_check({**s, "yield_mpa": STEP_PEAK * 1.7, "stress_error_band": 1.0}, str(tmp_path))
    assert not rows_of(wide)["peak_yield"]["pass"]
    with pytest.raises(BadJob, match="only raise"):
        SB.buckling_check({**s, "yield_mpa": 250, "stress_error_band": 0.1}, str(tmp_path))


def test_sliver_in_an_stl_is_named_not_judged(tmp_path):
    """a strip 0.1 x 0.02 mm left over a 1 mm nick, like the slivers of real exports: it wrinkles at 1.25 x load, the block itself at 25"""
    low = (bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN)
    block = bd.Box(40, 20, 10, align=low)
    nick = block - bd.Pos(20, 0, 9) * bd.Box(1, 1, 2, align=low) + bd.Pos(19.9, 0, 9.98) * bd.Box(1.2, 0.1, 0.02, align=low)
    s = {"maxh_mm": 8, "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 5000, "min_load_factor": 3, "fixes": [at("x", 0)], "loads": [push(40, -2e4)]}
    got = {}
    for name, part in (("clean", block), ("nick", nick)):
        bd.export_stl(part, str(tmp_path / f"{name}.stl"))
        got[name] = SB.buckling_check({**s, "geometry": f"{name}.stl"}, str(tmp_path))
    assert got["clean"]["pass"], got["clean"]["rows"]
    r = got["nick"]
    assert not r["pass"] and len(r["rows"]) == 1 and r["rows"][0]["value"] is None
    assert "cannot be judged" in r["rows"][0]["text"] and "its thinnest facet is 0.02 mm" in r["rows"][0]["text"] and "near (20" in r["rows"][0]["text"]


def test_facet_without_area_is_refused():
    m = block([0, 1, 2], [0, 1], [0, 1])
    assert SB._no_area(m) == 0
    m["points"][m["tets"][0, 0]] = m["points"][m["tets"][0, 1:]].mean(axis=0)
    assert SB._no_area(m) >= 1
