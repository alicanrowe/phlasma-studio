"""Judge for phlasma.cad.solid_modal (simulation only, nothing built). Deterministic, CPU only.

Published targets, all read on 1 Jan 2027 on the pages named (the NAFEMS books themselves were not read):
1. NAFEMS FV32 cantilevered tapered membrane, modes 1 to 6:
   https://ceae-server.colorado.edu/v2016/books/bmk/ch04s04anf22.html (Abaqus Benchmarks Guide 4.4.7, row NAFEMS); same six values at
   https://2021.help.altair.com/2021/hwsolvers/os/topics/solvers/os/cantilevered_tapered_membrane_fv32_r.htm (OS-V: 0440)
2. NAFEMS FV42 thick hollow sphere, uniform radial modes: https://ceae-server.colorado.edu/v2016/books/bmk/ch04s04anf24.html (4.4.9)
3. NAFEMS FV52 simply supported solid square plate. TWO reference sets are in print:
   45.897, 109.44, ... "closed form": https://ansyshelp.ansys.com/public/views/secured/corp/v261/en/ans_vm/Hlp_V_VMC5.html (VMC5) and
   https://help.altair.com/hwsolvers/os/topics/solvers/os/simply_supported_soid_square_plate_fv52_r.htm (OS-V: 0455)
   44.092, 106.66, ...: https://ceae-server.colorado.edu/v2016/books/bmk/ch04s04anf25.html (Abaqus Benchmarks Guide 4.4.10, row NAFEMS)
4. Completely free square block a/c = 2 and the same block simply supported, nu 0.3: Y. Narita, 3D Ritz solution, Materials Science
   Research International 2-2 (1996) 105, Table 2, https://eprints.lib.hokudai.ac.jp/dspace/bitstream/2115/92327/3/MSRI2-2_105-110.pdf
5. FV52 set A is also printed by Autodesk, where the 17 Dec 2026 tests read it:
   https://help.autodesk.com/cloudhelp/ENU/Fusion-Simulate/files/GUID-1ECFF5CF-9936-4E2F-BFEA-FED0D51E8140.htm
Closed form, derived here: Euler-Bernoulli bars; Timoshenko cantilever (Cowper shear coefficient as in test_solid_fea.py) with and without a tip mass."""
import json
import math
import os

import numpy as np
import pytest
from scipy.linalg import expm
from scipy.optimize import brentq

bd = pytest.importorskip("build123d")  # before netgen: see the import note in solid_fea.mesh_geometry
pytest.importorskip("netgen")
pytest.importorskip("skfem")

from phlasma.cad import solid_modal as SM  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

MIN3 = (bd.Align.MIN,) * 3
STEEL = {"E": 200e3, "nu": 0.3, "rho": 8000.0}  # the material of every NAFEMS case here
SPEC_STEEL = {"E_mpa": 200e3, "nu": 0.3, "rho_kg_m3": 8000.0}


def err(f, ref):
    return np.asarray(f) / np.asarray(ref) - 1


def quiet(*a, **k):
    pass


# ---------------------------------------------------------------- NAFEMS
FV32 = [44.623, 130.03, 162.70, 246.05, 379.90, 391.44]


def fv32(h):
    # 10 m long, 5 m tapering to 1 m, 0.05 m thick, in-plane only. Modelled as half the thickness on a symmetry plane (w = 0 on z = 0)
    w = bd.extrude(bd.make_face(bd.Polyline((0, -2500), (1e4, -500), (1e4, 500), (0, 2500), close=True)), 25)
    M, s = SM.run_modal(w, h, fixes=[{"select": {"plane": "x", "at": 0.0}}, {"select": {"plane": "z", "at": 0.0}, "dofs": "z"}], **STEEL)
    return M.f_hz, s


def test_nafems_fv32_six_modes_and_convergence():
    (c, _), (f, s) = fv32(1000.0), fv32(500.0)
    ec, ef = np.abs(err(c, FV32)), np.abs(err(f, FV32))
    assert ef.max() < 0.002, ef
    assert np.all(ef < ec) and np.all(f < c), (ec, ef)  # from above
    assert s["rigid_body_modes"] == 0 and s["solver"]["complete"] == "proved"


FV42 = [369.91, 838.03]


def fv42(h, n=20):
    g = (bd.Sphere(6000) - bd.Sphere(1800)) & bd.Box(7e3, 7e3, 7e3, align=MIN3)
    M, _ = SM.run_modal(g, h, fixes=[{"select": {"plane": a, "at": 0.0}, "dofs": a} for a in "xyz"], modes=n, **STEEL)
    e = (M.X / np.linalg.norm(M.X, axis=0))[:, ::3]
    U = M.phi.reshape(-1, 3, M.phi.shape[1])
    ur = np.einsum("dn,ndm->nm", e, U)
    radial = np.sum(ur ** 2, axis=0) / np.sum(U ** 2, axis=(0, 1)) > 0.98  # the octant also has non-radial modes: pick the radial ones by shape
    return M.f_hz[radial]


def sphere_closed_form(a, b):
    """radial modes of a free hollow sphere: u = j1, y1 of k r, zero radial stress at r = a and b."""
    E, nu, rho = 2e11, 0.3, 8000.0
    lam, mu = E * nu / (1 + nu) / (1 - 2 * nu), E / 2 / (1 + nu)
    c = math.sqrt((lam + 2 * mu) / rho)

    def srr(f, r):
        k = 2 * math.pi * f / c
        x = k * r
        j, y = math.sin(x) / x ** 2 - math.cos(x) / x, -math.cos(x) / x ** 2 - math.sin(x) / x
        return [(lam + 2 * mu) * k * (d - 2 * v / x) + 2 * lam * v / r for d, v in ((math.sin(x) / x, j), (-math.cos(x) / x, y))]

    def det(f):
        p, q = srr(f, a), srr(f, b)
        return p[0] * q[1] - p[1] * q[0]
    fs = np.arange(50.0, 3000.0, 5.0)
    return [brentq(det, u, v) for u, v in zip(fs[:-1], fs[1:]) if det(u) * det(v) < 0]


def test_nafems_fv42_radial_modes():
    # the pages give only the 4.2 m thickness; radii 1.8 m and 6 m are confirmed by the closed form, which returns the published targets
    cf = sphere_closed_form(1.8, 6.0)
    assert np.abs(err(cf[:3] + cf[4:5], FV42 + [1451.2, 2795.8])).max() < 1e-4  # (mode 4: 2116.96 here against 2111.7 in print)
    c, f = fv42(1400.0, 40), fv42(700.0, 40)
    assert np.abs(err(f[:2], FV42)).max() < 0.01, f
    assert np.all(np.abs(err(f[:2], FV42)) < np.abs(err(c[:2], FV42)))


FV52_ANSYS = [45.897, 109.44, 109.44, 167.89, 193.59, 206.19, 206.19]
FV52_ABAQUS = [44.092, 106.66, 106.66, 156.23, 193.58, 200.13, 200.13]


def fv52_fix(x, y, z):
    edge = (np.abs(x) < 1e-6) | (np.abs(x - 1e4) < 1e-6) | (np.abs(y) < 1e-6) | (np.abs(y - 1e4) < 1e-6)
    return edge & (np.abs(z) < 1e-6)


def fv52(h, solver="auto"):
    return SM.run_modal(bd.Box(1e4, 1e4, 1e3, align=MIN3), h, fixes=[{"select": fv52_fix, "dofs": "z", "on": "points"}], modes=7, solver=solver, **STEEL)


@pytest.fixture(scope="module")
def plates():
    return {h: fv52(h) for h in (2000.0, 1000.0)}


def test_nafems_fv52_ten_modes(plates):
    for h, (M, s) in plates.items():
        assert s["rigid_body_modes"] == 3  # two in-plane slides and the in-plane spin
        assert max(s["rigid_body_hz"]) < 1e-4 * M.f_hz[3]
    # a line support on a 3D solid has no mesh limit (logarithmic singularity): the plate modes creep down through both published sets.
    # Coarse mesh near the "closed form" set (Ansys' own Tet10 result is -3.0 % on mode 4), finer mesh at the Abaqus set.
    assert np.abs(err(plates[2000.0][0].f_hz[3:], FV52_ANSYS)).max() < 0.02
    e = np.abs(err(plates[1000.0][0].f_hz[3:], FV52_ABAQUS))
    assert np.delete(e, 3).max() < 0.01 and e[3] < 0.035, e  # mode 7 is the worst one in Abaqus too: C3D10 +4.7 %, C3D20 +8.2 %
    assert abs(plates[1000.0][0].f_hz[7] / 193.59 - 1) < 2e-4  # the in-plane breathing mode does not feel the line support


def test_lobpcg_matches_direct_with_rigid_modes(plates):
    M, s = fv52(1000.0, solver="lobpcg")
    assert "LOBPCG" in s["solver"]["kind"] and s["solver"]["complete"] == "probed", s["solver"]
    assert np.abs(err(M.f_hz[3:], plates[1000.0][0].f_hz[3:])).max() < 1e-6


# ---------------------------------------------------------------- published 3D Ritz solution
def omega(f_hz, a=100.0, c=50.0):  # Narita eq. (8): W = w a^2 sqrt(rho c / D0), D0 = E c^3 / (12 (1 - nu^2))
    return 2 * math.pi * np.asarray(f_hz) * a * a * math.sqrt(8e-9 * c / (200e3 * c ** 3 / 12 / (1 - 0.09)))


FREE = [8.780, 12.52, 14.96, 16.07, 17.03]  # Table 2(a), "Present"


def test_free_free_block_vs_narita():
    e = {}
    for h in (25.0, 15.0):
        M, s = SM.run_modal(bd.Box(100, 100, 50), h, **STEEL)
        assert s["rigid_body_modes"] == 6 and s["solver"]["complete"] == "proved"
        e[h] = np.abs(err(omega(M.f_hz[6:11]), FREE))
    assert e[15.0].max() < 0.005 and e[15.0].max() < e[25.0].max(), e
    # a free part's effective mass sits entirely in its rigid-body modes
    _, me, tot = M.participation()
    assert me[:6].sum(axis=0) == pytest.approx(tot, rel=1e-9) and me[6:].max() < 1e-9 * tot[0]
    assert tot[0] == pytest.approx(100 * 100 * 50 * 8e-6, rel=1e-9)


def test_simply_supported_block_vs_narita():
    fx = [{"select": {"plane": a, "at": v}, "dofs": d} for a, d in (("x", "yz"), ("y", "xz")) for v in (0.0, 100.0)]
    M, s = SM.run_modal(bd.Box(100, 100, 50, align=MIN3), 15.0, fixes=fx, **STEEL)
    W = omega(M.f_hz)
    assert s["rigid_body_modes"] == 0
    assert abs(W[0] / 12.426 - 1) < 0.002 and abs(W[3] / 18.210 - 1) < 0.002, W  # Table 2(b), a/c = 2; modes 2, 3 are in-plane shear, not listed


# ---------------------------------------------------------------- closed form: Timoshenko cantilever, tip mass
L, B, H = 200.0, 20.0, 10.0


def timoshenko(h, b, n, m=0.0, e=0.0, J=0.0):
    """first n bending frequencies (Hz); rigid tip body: mass m (tonne), centre of mass e beyond the tip, rotary inertia J about it."""
    E, nu, rho = STEEL["E"], STEEL["nu"], 8e-9
    A, I, G, k = b * h, b * h ** 3 / 12, E / 2 / (1 + nu), 10 * (1 + nu) / (12 + 11 * nu)
    D = np.diag([1, 1 / L, E * I / L ** 2, E * I / L ** 3])

    def det(f):
        w2 = (2 * math.pi * f) ** 2
        S = np.array([[0, 1, 0, 1 / (k * G * A)], [0, 0, 1 / (E * I), 0], [0, -rho * I * w2, 0, -1], [-rho * A * w2, 0, 0, 0]])
        T = expm(np.linalg.inv(D) @ S @ D * L)[:, 2:]
        w, psi, mo, q = (D @ T)
        wc = w + e * psi
        r = np.array([mo - w2 * (J * psi + e * m * wc), q - w2 * m * wc])
        return np.linalg.det(r / np.array([[E * I / L ** 2], [E * I / L ** 3]]))
    fs = np.arange(5.0, 4000.0, 5.0)
    v = [det(f) for f in fs]
    return [brentq(det, fs[i], fs[i + 1]) for i in range(len(fs) - 1) if v[i] * v[i + 1] < 0][:n]


BAR = {"fixes": [{"select": {"plane": "x", "at": 0.0}}], **STEEL}
TIP = {"plane": "x", "at": L}


def bar():
    return bd.Box(L, B, H, align=MIN3)


def test_cantilever_vs_timoshenko_and_effective_mass():
    z, y = timoshenko(H, B, 3), timoshenko(B, H, 2)
    ref = [z[0], y[0], z[1], y[1], z[2]]
    e = {}
    for h in (10.0, 5.0):
        M, s = SM.run_modal(bar(), h, modes=8, **BAR)
        e[h] = np.abs(err(M.f_hz[[0, 1, 2, 3, 5]], ref))  # mode 5 is torsion, not in beam bending theory
    assert e[5.0].max() < 0.01 and np.all(e[5.0] < e[10.0]), e
    assert abs(M.f_hz[6] / (math.sqrt(200e3 / 8e-9) / 4 / L) - 1) < 0.005  # axial: c / 4L
    fr = [m["effective_mass_fraction"] for m in s["modes"]]
    assert fr[0][2] == pytest.approx(0.613, abs=0.005) and fr[0][0] < 1e-3  # Euler cantilever, mode 1: 61.3 % (4 sigma1^2 / (beta1 L)^2)
    assert fr[6][0] == pytest.approx(8 / math.pi ** 2, abs=0.005)  # axial mode of a rod
    assert all(0.5 < x < 1.0 + 1e-9 for x in s["effective_mass_fraction_sum"])


def test_tip_mass_on_face_and_offset_body():
    m = 0.5  # kg, against a 0.32 kg bar
    M, s = SM.run_modal(bar(), 5.0, masses=[{"select": TIP, "mass_kg": m}], **BAR)
    assert s["total_mass_kg"] == pytest.approx(0.32 + m, rel=1e-9)
    ref = [timoshenko(H, B, 1, m * 1e-3, 0.0, m * 1e-3 * H ** 2 / 12)[0], timoshenko(B, H, 1, m * 1e-3, 0.0, m * 1e-3 * B ** 2 / 12)[0]]
    assert np.abs(err(M.f_hz[:2], ref)).max() < 0.01, (M.f_hz[:2], ref)
    off = [{"select": TIP, "mass_kg": m, "at": [L + 30, B / 2, H / 2], "inertia_kg_mm2": [100.0, 200.0, 200.0]}]
    M2, s2 = SM.run_modal(bar(), 5.0, masses=off, **BAR)
    ref2 = [timoshenko(a, b, 1, m * 1e-3, 30.0, 200e-3)[0] for a, b in ((H, B), (B, H))]
    assert np.abs(err(M2.f_hz[:2], ref2)).max() < 0.01, (M2.f_hz[:2], ref2)
    assert s2["solver"]["complete"] == "proved"  # the inertia count includes the rigid body
    M3, s3 = SM.run_modal(bar(), 5.0, masses=off, solver="lobpcg", **BAR)
    assert "LOBPCG" in s3["solver"]["kind"] and np.abs(err(M3.f_hz, M2.f_hz)).max() < 1e-6


# ---------------------------------------------------------------- cases and bars of the 17 Dec 2026 solid_fea_eigen tests, unchanged
LB, HB, RHOB = 200.0, 10.0, 7850.0  # bar 200 x 10 x 10 mm, E 200 GPa, nu 0.3
BAR_MAT = {"E": 200e3, "nu": 0.3, "rho": RHOB}


def beta_roots(free_free, n):
    def g(x):
        return math.cos(x) * math.cosh(x) + (-1 if free_free else 1)
    xs = np.linspace(0.5, 4 * n + 4, 4000)
    return [brentq(g, a, b) for a, b in zip(xs[:-1], xs[1:]) if g(a) * g(b) < 0][:n]


def eb_hz(bl):
    return bl ** 2 / (2 * math.pi * LB ** 2) * math.sqrt(200e3 * HB ** 2 / 12 / (RHOB * 1e-12))


def eb_mode1_mass_fraction():
    b = beta_roots(False, 1)[0]
    s = (math.cosh(b) + math.cos(b)) / (math.sinh(b) + math.sin(b))
    x = np.linspace(0, b, 20001)
    w = np.cosh(x) - np.cos(x) - s * (np.sinh(x) - np.sin(x))
    return np.trapezoid(w, x) ** 2 / (np.trapezoid(w * w, x) * b)


def square_bar():
    return bd.Box(LB, HB, HB, align=MIN3)


def test_cantilever_vs_euler_bernoulli():
    ref = [eb_hz(b) for b in beta_roots(False, 2)]
    runs = {h: SM.run_modal(square_bar(), h, fixes=BAR["fixes"], modes=4, **BAR_MAT) for h in (10.0, 5.0)}
    M, s = runs[5.0]
    for n in range(2):  # square section: each bending mode is a y / z pair
        for j in (2 * n, 2 * n + 1):
            assert abs(M.f_hz[j] / ref[n] - 1) < 0.02, (n, M.f_hz[j], ref[n])
    fr = s["modes"][0]["effective_mass_fraction"]
    assert abs(max(fr[1], fr[2]) / eb_mode1_mass_fraction() - 1) < 0.02, fr
    e = [abs(runs[h][0].f_hz[0] / ref[0] - 1) for h in (10.0, 5.0)]
    assert e[1] < e[0] < 0.02, e


def test_free_bar_vs_euler_bernoulli():
    M, s = SM.run_modal(square_bar(), 10.0, modes=2, **BAR_MAT)
    f, first = M.f_hz, eb_hz(beta_roots(True, 1)[0])
    assert len(f) == 8 and s["rigid_body_modes"] == 6
    assert np.all(np.abs(f[:6]) < 1e-4 * first), f
    assert abs(f[6] / first - 1) < 0.02 and abs(f[7] / first - 1) < 0.02, (f[6:], first)


def test_nafems_fv52_at_1250_mm():
    f = fv52(1250.0)[0].f_hz
    assert np.all(np.abs(f[:3]) < 1e-3 * f[3]), f[:3]
    e = err(f[3:], FV52_ANSYS)
    assert abs(e[4]) < 0.005 and np.all(np.abs(e) < 0.04), e


def test_fv52_amg_matches_direct_on_the_coarse_plate(plates):
    M, s = fv52(2000.0, solver="lobpcg")  # where the old module's LOBPCG trial went wrong
    assert "pyamg" in s["solver"]["kind"] and "fell_back_because" not in s["solver"], s["solver"]
    assert np.allclose(M.f_hz[3:], plates[2000.0][0].f_hz[3:], rtol=1e-7)


def test_old_job_file_still_works(tmp_path):
    bd.export_step(square_bar(), str(tmp_path / "bar.step"))
    job = {"geometry": "bar.step", "_dir": str(tmp_path), "maxh_mm": 10.0, "material": "1018_cold_drawn", "fixes": BAR["fixes"],
           "n_modes": 2, "min_first_hz": 100.0}
    res = SM.solid_modal(job, str(tmp_path / "modal"), quiet)
    s = json.load(open(res["outputs"]["summary"]))
    assert s["label"] == "simulation only, nothing built" and s["result"]["rigid_body_modes"] == 0 and res["checks"]["first_frequency"]["pass"]
    assert os.path.exists(res["outputs"]["modes_npz"]) and len(res["metrics"]["frequencies_hz"]) == 2 and "ignored_spec_keys" not in s["result"]
    assert not SM.solid_modal({**job, "min_first_hz": 1e4}, str(tmp_path / "m2"), quiet)["checks"]["first_frequency"]["pass"]
    with pytest.raises(BadJob):
        SM.modal_check({**job, "min_hz": 50.0}, str(tmp_path))


# ---------------------------------------------------------------- rigid-body count
def test_rigid_modes_are_counted_not_assumed():
    def count(fixes, shape=None):
        return SM.run_modal(shape or bar(), 10.0, fixes=fixes, modes=2, **STEEL)[1]["rigid_body_modes"]
    assert count([{"select": {"box": [[0, 0, 0], [0, B, 0]]}, "on": "points"}]) == 1  # held along one edge: a hinge
    assert count([{"select": {"near": [0, 0, 0], "radius": 0.01}, "on": "points"}]) == 3  # one corner pinned
    assert count([{"select": {"plane": "z", "at": 0.0}, "dofs": "z"}]) == 3
    two = bd.Compound([bd.Box(60, 20, 20), bd.Pos(0, 50, 0) * bd.Box(60, 20, 20)])
    assert count([], two) == 12


# ---------------------------------------------------------------- the check
@pytest.fixture(scope="module")
def plate_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("modal")
    bd.export_step(bar(), str(d / "arm.step"))
    return str(d)


def spec(**kw):
    # an arm with a small motor at its tip; 200 steps/rev at 60 rpm is a 200 Hz step rate
    return {"name": "motor arm", "geometry": "arm.step", "maxh_mm": 10.0, "fixes": BAR["fixes"],
            "masses": [{"select": TIP, "mass_kg": 0.1, "at": [L, B / 2, H / 2]}], "modes": 3, **SPEC_STEEL, **kw}


def test_check_passes_a_stiff_part_and_rejects_resonance(plate_dir):
    ok = SM.modal_check(spec(min_hz=100.0, avoid=[{"hz": 200.0, "margin": 0.2, "why": "motor step rate"}]), plate_dir)
    assert ok["pass"], [r["text"] for r in ok["rows"] if not r["pass"]]
    json.dumps(ok)
    f = ok["result"]["elastic_hz"][0]
    assert f == pytest.approx(timoshenko(H, B, 1, 1e-4)[0], rel=0.01)
    for r in ok["rows"]:
        assert set(r) == {"text", "plain", "pass", "value", "limit", "op", "unit", "method", "assumes"} and r["op"] in (">=", "<=")
    bad = SM.modal_check(spec(avoid=[{"hz": [f * 1.05, f * 1.5], "margin": 0.2, "why": "spindle range"}]), plate_dir)
    assert not bad["pass"] and [r["pass"] for r in bad["rows"]].count(False) == 1 and "spindle range" in [r for r in bad["rows"] if not r["pass"]][0]["text"]
    soft = SM.modal_check(spec(min_hz=f * 1.01), plate_dir)
    assert not soft["pass"] and [r for r in soft["rows"] if not r["pass"]][0]["value"] == pytest.approx(f)


def test_check_searches_up_to_a_high_band(plate_dir):
    r = SM.modal_check(spec(modes=1, avoid=[{"hz": 3000.0, "margin": 0.01}]), plate_dir)
    assert r["result"]["elastic_hz"][-1] > 3030.0 and len(r["result"]["elastic_hz"]) > 1


def test_check_rejects_a_loose_part_and_an_unsettled_mesh(plate_dir):
    loose = SM.modal_check(spec(min_hz=10.0, fixes=[{"select": {"plane": "z", "at": 0.0}, "dofs": "z"}]), plate_dir)
    row = [r for r in loose["rows"] if not r["pass"]]
    assert not loose["pass"] and len(row) == 1 and row[0]["value"] == 3
    assert SM.modal_check(spec(min_hz=10.0, fixes=[]), plate_dir)["pass"]  # free-free on purpose
    rough = SM.modal_check(spec(min_hz=10.0, convergence_max=1e-5), plate_dir)
    assert not rough["pass"] and "settle" in [r for r in rough["rows"] if not r["pass"]][0]["text"]
    same = SM.modal_check(spec(min_hz=10.0, maxh_mm=9.5, refine=9.4), plate_dir)  # the same mesh twice must not count as converged
    assert not same["pass"] and "barely finer" in same["rows"][-1]["text"]


def test_solver_failures_fail_the_part(plate_dir, monkeypatch):
    real = SM.ModalModel._lanczos

    def drops_a_mode(self, k, s):
        lam, V = real(self, k + 1, s)
        keep = [i for i in range(k + 1) if i != 1]
        return lam[keep], V[:, keep]
    monkeypatch.setattr(SM.ModalModel, "_lanczos", drops_a_mode)
    r = SM.modal_check(spec(min_hz=10.0), plate_dir)
    assert not r["pass"] and "Sturm" in r["rows"][0]["text"]
    monkeypatch.setattr(SM.ModalModel, "_lanczos", lambda self, k, s: (np.full(k, np.nan), np.zeros((self._n, k))))
    r = SM.modal_check(spec(min_hz=10.0), plate_dir)
    assert not r["pass"] and "NaN" in r["rows"][0]["text"]
    monkeypatch.setattr(SM.ModalModel, "_lanczos", lambda self, k, s: 1 / 0)
    assert not SM.modal_check(spec(min_hz=10.0), plate_dir)["pass"]


@pytest.mark.parametrize("change", [
    {"min_hz": None}, {"min_hz": -5}, {"min_hz": float("nan")}, {"geometry": "missing.step"}, {"maxh_mm": 0}, {"refine": 20.0}, {"modes": 0},
    {"avoid": [{"why": "no hz"}]}, {"avoid": [{"hz": [300, 200]}]}, {"avoid": {"hz": 5}}, {"rho_kg_m3": None}, {"nu": 0.5}, {"solver": "magic"},
    {"fixes": [{"select": {"plane": "x", "at": 999.0}}]}, {"masses": [{"select": TIP, "mass_kg": -1}]},
    {"masses": [{"select": TIP, "mass_kg": 1, "inertia_kg_mm2": [1, 1, 1]}]}, {"masses": [{"mass_kg": 1}]}, {"material": "unobtainium", "E_mpa": None}])
def test_bad_input(plate_dir, change):
    with pytest.raises(BadJob):
        SM.modal_check(spec(**{"min_hz": 10.0, **change}), plate_dir)


def test_unreadable_geometry_is_bad_input(tmp_path):
    (tmp_path / "junk.step").write_text("not a step file")
    with pytest.raises(BadJob):
        SM.modal_check(spec(geometry="junk.step", min_hz=10.0), str(tmp_path))


def test_verb_writes_results(plate_dir, tmp_path):
    job = {k: v for k, v in spec(_dir=plate_dir, min_hz=1e5).items() if k not in SPEC_STEEL}
    r = SM.solid_modal({**job, "material": "6061_T6"}, str(tmp_path / "out"), quiet)
    assert [c["pass"] for c in r["checks"].values()].count(False) == 1  # min_hz 100 kHz
    d = json.load(open(r["outputs"]["summary"]))
    assert d["pass"] is False and d["label"] == "simulation only, nothing built" and os.path.basename(r["outputs"]["summary"]) == "solid_modal.json"
    z = np.load(r["outputs"]["modes_npz"])
    assert z["shapes"].shape == (3, len(z["points"]), 3) and np.linalg.norm(z["shapes"], axis=2).max() == pytest.approx(1.0)
    assert r["metrics"]["first_elastic_hz"] == pytest.approx(d["result"]["elastic_hz"][0])
