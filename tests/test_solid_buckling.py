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
    for h in (80, 50):
        M, r = SB.run(rod, h, curvature=120 / h, fixes=[at("x", 0)], loads=[push(2000, -1e4)], E=2e5, nu=0.3)
        assert M.loads[0]["resultant_n"][0] == pytest.approx(-1e4, rel=1e-9)  # curved end face: the full load goes in
        e.append(err(r, 60.56))
        assert r["factors"][1] == pytest.approx(r["factors"][0], rel=2e-3)   # round section: the first mode is a pair
    assert abs(e[1]) < 0.005 and abs(e[1]) < abs(e[0]), e
    assert abs(r["factors"][2] / (9 * 60.56) - 1) < 0.02                      # third root: Euler 9 x, less about 1 % shear


def test_stepped_rod_lsdyna_040():
    rod = bd.Plane.YZ * bd.Cylinder(5.991, 200, align=MINX) + bd.Plane.YZ.offset(200) * bd.Cylinder(5, 100, align=MINX)
    e = []
    for h in (10, 6):
        _, r = SB.run(rod, h, curvature=10 / h, fixes=[at("x", 0)], loads=[push(300, 1000.0), push(200, -2000.0)], E=2e5, nu=0.3)
        e.append(err(r, 22.50))
        assert r["reverse_factor"] < 0  # mixed tension and compression: the reversed load buckles too
    assert abs(e[1]) < 0.005 and abs(e[1]) < abs(e[0]), e


def plate(n):
    sym = [at("x", 0, "x"), at("y", 0, "y")]
    mid = [{"select": {"box": [[250, 0, 2.5], [250, 250, 2.5]]}, "dofs": "z", "on": "points"},
           {"select": {"box": [[0, 250, 2.5], [250, 250, 2.5]]}, "dofs": "z", "on": "points"}]
    g = np.linspace(0, 250, n + 1)
    # in the buckling step the edges also keep their tangent (Kirchhoff "hard" simple support); held statically that would block Poisson growth
    return SB.run(mesh=block(g, g, [0, 5]), fixes=sym + mid, loads=[push(250, -250.0)], E=2.1e5, nu=0.3, modes=2,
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
    for half, n in (([0, 1.25, 2.5], 40), ([0, 0.8, 1.6, 2.2, 2.4, 2.5], 80)):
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
    r = [SB.run(mesh=g, fixes=[at("x", 0)], loads=[push(300, -1e6)], E=2e5, nu=0.3, modes=2, solver=s)[1] for s in ("direct", "amg")]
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
    assert t["factors"] == [] and t["reverse_factor"] == pytest.approx(-c["factors"][0], rel=1e-6)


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
    return {"name": "strut", "geometry": "slim.step", "maxh_mm": 10, "refine": 5, "E_mpa": 70e3, "nu": 0.33, "yield_mpa": 270, "min_load_factor": 2,
            "fixes": [at("x", 0)], "loads": [push(200, -100.0)], **k}


PCR = math.pi ** 2 * 70e3 * (20 * 4 ** 3 / 12) / (4 * 200 ** 2)  # free-end column: 460.6 N


def test_check_passes_and_rejects(parts):
    ok = SB.buckling_check(spec(), parts)
    assert ok["pass"], ok["rows"]
    assert ok["rows"][0]["value"] == pytest.approx(PCR / 100, rel=0.02)
    assert ok["rows"][1]["value"] == pytest.approx(0.877 * ok["rows"][0]["value"], rel=1e-6)  # slender: AISC elastic branch
    for r in ok["rows"]:
        assert set(r) == {"text", "plain", "pass", "value", "limit", "op", "unit", "method", "assumes"} and r["op"] in (">=", "<=")
    assert "imperfections" in ok["rows"][0]["assumes"] and "NO imperfection knock-down" in ok["rows"][0]["assumes"]
    json.dumps(ok)
    bad = SB.buckling_check(spec(loads=[push(200, -300.0)]), parts)  # 300 N on a 461 N strut: factor 1.5
    assert not bad["pass"] and [r["pass"] for r in bad["rows"]] == [False, False, True, True]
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
    assert r["pass"] and r["rows"][0]["value"] is None and "no elastic buckling" in r["rows"][0]["text"]
    r = SB.buckling_check(spec(loads=pull, reversible=True), parts)
    assert not r["pass"] and any("eversed" in q["text"] and not q["pass"] for q in r["rows"])


def test_check_fails_when_mesh_unsettled_or_solver_fails(parts, monkeypatch):
    r = SB.buckling_check(spec(max_mesh_change=1e-5), parts)
    assert not r["pass"] and [q["pass"] for q in r["rows"]] == [True, True, False, True]
    r = SB.buckling_check(spec(loads=[push(200, -600.0, constant=True), push(200, -1.0)]), parts)
    assert not r["pass"] and "constant load alone" in r["rows"][0]["text"]
    monkeypatch.setattr(SB, "MAX_RESIDUAL", 1e-30)
    r = SB.buckling_check(spec(), parts)
    assert not r["pass"] and r["rows"][0]["value"] is None and "NOT FOUND" in r["rows"][0]["text"]


@pytest.mark.parametrize("change", [
    {"geometry": "missing.step"}, {"geometry": None}, {"maxh_mm": -1}, {"maxh_mm": "x"}, {"refine": 10}, {"yield_mpa": None}, {"nu": 0.5},
    {"min_load_factor": float("nan")}, {"knockdown": 1.5}, {"loads": []}, {"fixes": [at("x", 999)]}, {"fixes": [at("x", 0, "x")]},
    {"loads": [{"select": {"plane": "x", "at": 200}}]}, {"loads": [push(200, -1.0, constant=True)]}, {"loads": [{"gravity": [0, 0, -9.81]}]},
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
