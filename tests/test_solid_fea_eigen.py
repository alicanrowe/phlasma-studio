"""Judge for phlasma.cad.solid_fea_eigen: modal (natural frequencies) and linear buckling of 3D solids. Simulation only, nothing built.
Deterministic, CPU only.

1. Cantilever bending frequencies vs Euler-Bernoulli (beta_n L from cos(bL) cosh(bL) = -1, solved here) within 2 % for modes 1-2;
   first-mode effective mass vs the Euler-Bernoulli mode shape (integrated here); mesh convergence row.
2. Free-free bar: exactly six ~0 Hz rigid-body modes, then the first bending pair vs Euler-Bernoulli (cos(bL) cosh(bL) = 1).
3. Euler buckling of a fixed-free column, P_cr = pi^2 E I / (2 L)^2, within 3 %, with a mesh convergence row.
4. NAFEMS FV52 simply supported thick plate (10 x 10 x 1 m, E 200 GPa, nu 0.3, rho 8000 kg/m^3, uz = 0 on the four bottom edges).
   Targets 45.897, 109.44, 109.44, 167.89, 193.59, 206.19, 206.19 Hz for modes 4-10 as read 17 Dec 2026 at
   https://help.autodesk.com/cloudhelp/ENU/Fusion-Simulate/files/GUID-1ECFF5CF-9936-4E2F-BFEA-FED0D51E8140.htm (Autodesk Fusion
   verification, citing NAFEMS FV52 / "Background to Benchmarks", Davies, Fenner, Lewis, 1992) and
   https://2022.help.altair.com/2022.1/hwsolvers/os/topics/solvers/os/simply_supported_soid_square_plate_fv52_r.htm (OptiStruct
   OS-V: 0455, citing NAFEMS R0015, same values except its mode 7). The Abaqus benchmark page
   https://docs.software.vt.edu/abaqusv2025/English/SIMACAEBMKRefMap/simabmk-c-fv52.htm lists a different "NAFEMS" set
   (44.092, 106.66, 106.66, 156.23, 193.58, 200.13, 200.13). The line support is a 3D singularity, so frequencies keep falling
   slowly with refinement; the support-independent mode 8 is held to 0.5 %, the rest to 4 % at the benchmark's coarse mesh size."""
import json
import math
import os

import numpy as np
import pytest

bd = pytest.importorskip("build123d")  # before netgen: see the import note in solid_fea.mesh_geometry
pytest.importorskip("netgen")
pytest.importorskip("skfem")
from scipy.optimize import brentq

from phlasma.cad import solid_fea as SF
from phlasma.cad import solid_fea_eigen as SE

# bar, MY CHOICE: 200 x 10 x 10 mm steel-like, L/h = 20
L, B, H, E, NU, RHO_KG = 200.0, 10.0, 10.0, 200e3, 0.3, 7850.0
RHO = RHO_KG * 1e-12  # t/mm^3
I2 = B * H ** 3 / 12
A = B * H
ROOT = {"plane": "x", "at": 0.0}
TIP = {"plane": "x", "at": L}


def beta_roots(free_free, n):
    g = (lambda x: math.cos(x) * math.cosh(x) - 1) if free_free else (lambda x: math.cos(x) * math.cosh(x) + 1)
    xs = np.linspace(0.5, 4 * n + 4, 4000)
    out = [brentq(g, a, b) for a, b in zip(xs[:-1], xs[1:]) if g(a) * g(b) < 0]
    return out[:n]


def eb_hz(bl):
    return bl ** 2 / (2 * math.pi * L ** 2) * math.sqrt(E * I2 / (RHO * A))


def eb_cantilever_mode1_mass_fraction():
    b = beta_roots(False, 1)[0]
    s = (math.cosh(b) + math.cos(b)) / (math.sinh(b) + math.sin(b))
    x = np.linspace(0, b, 20001)
    w = np.cosh(x) - np.cos(x) - s * (np.sinh(x) - np.sin(x))
    return np.trapezoid(w, x) ** 2 / (np.trapezoid(w * w, x) * b)


def bar_mesh(h):
    return SF.mesh_geometry(bd.Box(L, B, H, align=(bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)), h)


@pytest.fixture(scope="module")
def meshes():
    return {h: bar_mesh(h) for h in (10.0, 5.0)}


@pytest.fixture(scope="module")
def cant(meshes):
    out = {}
    for h, m in meshes.items():
        M = SE.build_model(mesh=m, fixes=[{"select": ROOT}])
        f, phi = SE.modal(M, E, NU, RHO, n_modes=4)
        out[h] = (M, f, phi)
    return out


def test_cantilever_frequencies_vs_euler_bernoulli(cant):
    ref = [eb_hz(b) for b in beta_roots(False, 2)]
    M, f, phi = cant[5.0]
    # square section: each bending mode is a degenerate y / z pair
    for n in range(2):
        for j in (2 * n, 2 * n + 1):
            assert abs(f[j] / ref[n] - 1) < 0.02, (n, f[j], ref[n])
    pf = SE.mode_participation(M, phi)
    assert abs(max(pf[0][1], pf[0][2]) / eb_cantilever_mode1_mass_fraction() - 1) < 0.02, pf[0]


def test_cantilever_convergence(cant):
    ref = eb_hz(beta_roots(False, 1)[0])
    e = [abs(cant[h][1][0] / ref - 1) for h in (10.0, 5.0)]
    assert e[1] < e[0] < 0.02, e


def test_free_free_six_rigid_modes(meshes):
    M = SE.build_model(mesh=meshes[10.0])
    f, _ = SE.modal(M, E, NU, RHO, n_modes=2)
    assert len(f) == 8
    first = eb_hz(beta_roots(True, 1)[0])
    assert np.all(np.abs(f[:6]) < 1e-4 * first), f
    assert abs(f[6] / first - 1) < 0.02 and abs(f[7] / first - 1) < 0.02, (f[6:], first)


def euler_fixed_free():
    return math.pi ** 2 * E * I2 / (2 * L) ** 2


@pytest.fixture(scope="module")
def buck(meshes):
    out = {}
    for h, m in meshes.items():
        M = SE.build_model(mesh=m, fixes=[{"select": ROOT}])
        M.load(TIP, force=[-1.0, 0.0, 0.0])  # 1 N compression: the load factor is the buckling load in N
        out[h] = SE.buckling(M, E, NU, n_modes=4)[0]
    return out


def test_euler_buckling_fixed_free(buck):
    ref = euler_fixed_free()
    lam = buck[5.0]
    assert abs(lam[0] / ref - 1) < 0.03 and abs(lam[1] / ref - 1) < 0.03, (lam, ref)
    # second Euler mode of a fixed-free column: (3 pi / 2)^2 E I / L^2 = 9 x the first
    assert abs(lam[2] / (9 * ref) - 1) < 0.05, lam


def test_buckling_convergence(buck):
    ref = euler_fixed_free()
    e = [abs(buck[h][0] / ref - 1) for h in (10.0, 5.0)]
    assert e[1] < e[0] < 0.03, e


def test_tension_has_no_positive_buckling(meshes):
    M = SE.build_model(mesh=meshes[10.0], fixes=[{"select": ROOT}])
    M.load(TIP, force=[1.0, 0.0, 0.0])
    lam, _ = SE.buckling(M, E, NU, n_modes=2)
    # a bar in tension buckles only with the load reversed: negative factors, the same magnitude as the compressive case
    assert np.all(lam < 0), lam
    assert abs(-lam[0] / euler_fixed_free() - 1) < 0.03, lam


FV52 = [45.897, 109.44, 109.44, 167.89, 193.59, 206.19, 206.19]  # Hz, modes 4-10; sources in the module docstring


def fv52(h, solver="auto"):
    plate = bd.Box(10000.0, 10000.0, 1000.0)  # mm, centred: bottom face at z = -500

    def edges(x, y, z):
        return (np.abs(z + 500.0) < 1e-3) & ((np.abs(np.abs(x) - 5000.0) < 1e-3) | (np.abs(np.abs(y) - 5000.0) < 1e-3))
    M = SE.build_model(plate, h, fixes=[{"select": edges, "dofs": "z", "on": "points"}])
    f, _ = SE.modal(M, 200e3, 0.3, 8000e-12, n_modes=10, solver=solver)
    return M, f


@pytest.fixture(scope="module")
def fv52_runs():
    return {h: fv52(h) for h in (2000.0, 1250.0)}


def test_nafems_fv52(fv52_runs):
    _, f = fv52_runs[1250.0]
    assert np.all(np.abs(f[:3]) < 1e-3 * f[3]), f[:3]   # in-plane rigid motion: x, y, rotation about z
    err = f[3:] / np.array(FV52) - 1
    assert abs(err[4]) < 0.005, err                    # mode 8
    assert np.all(np.abs(err) < 0.04), err


def test_fv52_amg_inner_solves_match_direct(fv52_runs):
    M, f = fv52(2000.0, solver="amg")
    assert "pyamg" in M.eigen_solver["kind"] and "stalled" not in M.eigen_solver["kind"], M.eigen_solver
    assert np.allclose(f[3:], fv52_runs[2000.0][1][3:], rtol=1e-7)


def test_verbs_write_results(tmp_path):
    bd.export_step(bd.Box(L, B, H, align=(bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)), str(tmp_path / "bar.step"))
    log = lambda *a, **k: None
    job = {"geometry": "bar.step", "_dir": str(tmp_path), "maxh_mm": 10.0, "material": "1018_cold_drawn", "fixes": [{"select": ROOT}],
           "n_modes": 2, "min_first_hz": 100.0}
    res = SE.solid_modal(job, str(tmp_path / "modal"), log)
    s = json.load(open(res["outputs"]["summary"]))
    assert s["label"] == "simulation only, nothing built" and s["rigid_body_modes"] == 0 and res["checks"]["first_frequency"]["pass"]
    assert os.path.exists(res["outputs"]["modes_npz"])
    job = {"geometry": "bar.step", "_dir": str(tmp_path), "maxh_mm": 10.0, "material": "1018_cold_drawn", "fixes": [{"select": ROOT}],
           "loads": [{"select": TIP, "force": [-1000.0, 0.0, 0.0]}], "n_modes": 2, "min_load_factor": 2.0}
    res = SE.solid_buckling(job, str(tmp_path / "buck"), log)
    s = json.load(open(res["outputs"]["summary"]))
    # 207 GPa (materials.py 1018) fixed-free column under 1 kN: factor about pi^2 E I / (4 L^2) / 1000 = 10.6
    assert abs(s["first_load_factor"] / (math.pi ** 2 * 207e3 * I2 / (2 * L) ** 2 / 1000.0) - 1) < 0.03
    assert res["checks"]["load_factor"]["pass"]
