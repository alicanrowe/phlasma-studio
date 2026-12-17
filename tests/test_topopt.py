"""Deterministic judge for phlasma.cad.topopt (density topology optimisation). Simulation only, nothing built.
Run: PYTHONPATH=. python -m pytest tests/test_topopt.py -q   (about 40-60 s on one core)

1. top88 MBB 60x20 (volfrac 0.5, penal 3, rmin 1.5): Andreassen et al. 2011 (doi:10.1007/s00158-010-0594-7,
   https://www.topopt.mek.dtu.dk/-/media/subsites/topopt/apps/dokumenter-og-filer-til-apps/topopt88.pdf) print NO compliance number for this case
   (checked: text and Fig. 3 carry none). So the reference here is the published top88 ALGORITHM executed by an independent minimal
   implementation below (top88 node numbering, the paper's analytic element matrix, own filter loop, scipy spsolve), and the module must
   reproduce what it gives. Tolerances are MY CHOICE: density filter (ft=2) 1e-6 relative; sensitivity filter (ft=1) 1e-3 relative, because the
   ft=1 heuristic with top88's 1e-3 bisection stop amplifies round-off (two orderings of the same direct solve end 93 vs 94 iterations apart).
   Cross-check, not a source: a third-party port (github.com/armpro24-blip/cad-cae-copilot PR 544) reports 203.1925 (ft=1) and 218.8032 (ft=2).
2. Adjoint vs central finite differences < 1e-5 relative (2D and 3D, filter + projection with volume-preserving eta*, passive void, two load cases).
3. MMA + Heaviside continuation on the MBB: volume <= volfrac + 1e-4 and grayness Mnd < 0.02 (MY CHOICE threshold).
4. 3D cantilever with the multigrid-CG solver: compliance falls within each beta stage once it settles, and the surface STL is closed.
5. Speed rows (printed, loose floors only): iterations/second for 2D 300x100 and 3D 48x24x24.
6. The published top99neo / top3D125 loop (optimize_neo): eta* volume, listing-version behaviour, continuation rule. Full-size Table 5 / Fig. 8
   reproductions run in tools/bench_topopt.py (neo2d, neo3d) and are recorded in docs/benchmarks/topopt.md.
"""
import json
import os
import time

import numpy as np
import pytest
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from phlasma.cad import topopt as T


# ------------------------------------------------------------------ independent top88 reference (written for this test, not shared with the module)

def _top88_reference(nelx, nely, volfrac, penal, rmin, ft):
    E0, Emin, nu = 1.0, 1e-9, 0.3
    # element matrix of the 88-line paper (eq. 7 there: KE = 1/(1-nu^2)/24 ([A11 A12; A12' A11] + nu [B11 B12; B12' B11]))
    A11 = np.array([[12, 3, -6, -3], [3, 12, 3, 0], [-6, 3, 12, -3], [-3, 0, -3, 12]], float)
    A12 = np.array([[-6, -3, 0, 3], [-3, -6, -3, -6], [0, -3, -6, 3], [3, -6, 3, -6]], float)
    B11 = np.array([[-4, 3, -2, 9], [3, -4, -9, 4], [-2, -9, -4, -3], [9, 4, -3, -4]], float)
    B12 = np.array([[2, -3, 4, -9], [-3, 2, 9, -2], [4, 9, 2, 3], [-9, -2, 3, 2]], float)
    KE = 1 / (1 - nu ** 2) / 24 * (np.block([[A11, A12], [A12.T, A11]]) + nu * np.block([[B11, B12], [B12.T, B11]]))
    ndof = 2 * (nelx + 1) * (nely + 1)
    edof = np.zeros((nelx * nely, 8), int)
    for ex in range(nelx):
        for ey in range(nely):
            e = ex * nely + ey  # column-wise element numbering, as in top88
            n1 = (nely + 1) * ex + ey  # 0-based upper-left node of the element
            n2 = (nely + 1) * (ex + 1) + ey
            edof[e] = [2 * n1 + 2, 2 * n1 + 3, 2 * n2 + 2, 2 * n2 + 3, 2 * n2, 2 * n2 + 1, 2 * n1, 2 * n1 + 1]
    iK = np.kron(edof, np.ones((8, 1), int)).ravel()
    jK = np.kron(edof, np.ones((1, 8), int)).ravel()
    F = np.zeros(ndof)
    F[1] = -1.0
    fixed = np.union1d(np.arange(0, 2 * (nely + 1), 2), [ndof - 1])
    free = np.setdiff1d(np.arange(ndof), fixed)
    rows, cols, vals = [], [], []
    R = int(np.ceil(rmin)) - 1
    for i1 in range(nelx):
        for j1 in range(nely):
            for i2 in range(max(i1 - R, 0), min(i1 + R + 1, nelx)):
                for j2 in range(max(j1 - R, 0), min(j1 + R + 1, nely)):
                    w = max(0.0, rmin - np.hypot(i1 - i2, j1 - j2))
                    if w > 0:
                        rows.append(i1 * nely + j1)
                        cols.append(i2 * nely + j2)
                        vals.append(w)
    H = sp.csr_matrix((vals, (rows, cols)), shape=(nelx * nely,) * 2)
    Hs = np.asarray(H.sum(1)).ravel()
    x = np.full(nelx * nely, volfrac)
    xPhys = x.copy()
    change, loop, c = 1.0, 0, None
    while change > 0.01:
        loop += 1
        sK = (KE.ravel()[None, :] * (Emin + xPhys[:, None] ** penal * (E0 - Emin))).ravel()
        K = sp.csc_matrix((sK, (iK, jK)), shape=(ndof, ndof))
        U = np.zeros(ndof)
        U[free] = spla.spsolve(K[free][:, free], F[free])
        ue = U[edof]
        ce = np.einsum("ij,jk,ik->i", ue, KE, ue)
        c = float(((Emin + xPhys ** penal * (E0 - Emin)) * ce).sum())
        dc = -penal * (E0 - Emin) * xPhys ** (penal - 1) * ce
        dv = np.ones_like(x)
        if ft == 1:
            dc = H @ (x * dc) / Hs / np.maximum(1e-3, x)
        else:
            dc = H @ (dc / Hs)
            dv = H @ (dv / Hs)
        l1, l2, move = 0.0, 1e9, 0.2
        while (l2 - l1) / (l1 + l2) > 1e-3:
            lmid = 0.5 * (l2 + l1)
            xnew = np.maximum(0, np.maximum(x - move, np.minimum(1, np.minimum(x + move, x * np.sqrt(-dc / dv / lmid)))))
            xPhys = xnew if ft == 1 else (H @ xnew) / Hs
            if xPhys.sum() > volfrac * nelx * nely:
                l1 = lmid
            else:
                l2 = lmid
        change = float(np.abs(xnew - x).max())
        x = xnew
    return c, loop


def _mbb(**kw):
    return T.TopOpt(T.problem_from_job({"shape": [60, 20], "preset": "mbb", "volfrac": 0.5, "rmin": 1.5, "filter_bc": "dirichlet", **kw}))


@pytest.mark.parametrize("ft,name,tol", [(2, "density", 1e-6), (1, "sensitivity", 1e-3)])
def test_top88_mbb_reproduced(ft, name, tol):
    c_ref, it_ref = _top88_reference(60, 20, 0.5, 3.0, 1.5, ft)
    r = T.optimize(_mbb(filter=name), update="oc", tol=0.01, max_iter=1000, top88_oc=True)
    c = r["history"][-1]["c"]
    err = abs(c - c_ref) / c_ref
    print(f"\ntop88 ft={ft}: reference {c_ref:.4f} ({it_ref} it), module {c:.4f} ({r['iterations']} it), rel err {err:.2e}")
    assert err < tol
    # loose sanity window around the values a third-party port reports (203.1925 / 218.8032); not a published source
    assert abs(c - (203.1925 if ft == 1 else 218.8032)) / c < 2e-3


@pytest.mark.parametrize("shape", [[12, 6], [6, 4, 3]])
@pytest.mark.parametrize("beta,eta", [(None, None), (8.0, 0.45), (8.0, "vp")])
def test_adjoint_matches_finite_differences(shape, beta, eta):
    dim = len(shape)
    job = {"shape": shape, "preset": "mbb" if dim == 2 else "cantilever3d", "volfrac": 0.4, "rmin": 1.8,
           "passive": [{"box": [[0, 0] + [0] * (dim - 2), [2, 2] + [9] * (dim - 2)], "kind": "void"}]}
    prob = T.problem_from_job(job)
    prob["loads"] = prob["loads"] + [np.roll(prob["loads"][0], 7) * 0.5]
    prob["weights"] = [1.0, 0.7]
    tp = T.TopOpt(prob)
    x = np.random.default_rng(0).uniform(0.2, 0.9, tp.grid.nel)
    c, dc, v, dv, _ = tp.evaluate(x, beta, eta)
    h = 1e-6
    idx = np.nonzero(tp.active)[0][::3]
    fd_c, fd_v = [], []
    for i in idx:
        xp, xm = x.copy(), x.copy()
        xp[i] += h
        xm[i] -= h
        cp, _, vp, _, _ = tp.evaluate(xp, beta, eta)
        cm, _, vm, _, _ = tp.evaluate(xm, beta, eta)
        fd_c.append((cp - cm) / (2 * h))
        fd_v.append((vp - vm) / (2 * h))
    ec = np.max(np.abs(np.array(fd_c) - dc[idx])) / np.max(np.abs(dc[idx]))
    ev = np.max(np.abs(np.array(fd_v) - dv[idx])) / np.max(np.abs(dv[idx]))
    print(f"\ngrad {shape} beta={beta} eta={eta}: compliance {ec:.1e}, volume {ev:.1e}")
    assert ec < 1e-5 and ev < 1e-5
    assert np.all(dc[~tp.active] == 0)


def test_mma_projection_volume_and_grayness(tmp_path):
    job = {"shape": [60, 20], "preset": "mbb", "volfrac": 0.5, "rmin": 1.5, "update": "mma", "max_iter": 400}
    r = T.topopt(job, str(tmp_path), lambda *a, **k: None)
    s = json.load(open(r["outputs"]["summary"]))
    print(f"\nMMA+projection MBB 60x20: c {s['compliance_final']:.3f}, vol {s['volume']:.6f}, Mnd {s['grayness_Mnd']:.5f}, {s['iterations']} it")
    assert s["volume"] <= 0.5 + 1e-4
    assert s["grayness_Mnd"] < 0.02
    assert s["label"] == "simulation only, nothing built"
    assert s["compliance_final"] < 0.25 * s["compliance_first"]
    # outline: DXF written, polygon area agrees with the thresholded element area within 3 % (MY CHOICE)
    assert os.path.getsize(r["outputs"]["outline_dxf"]) > 0
    g = s["geometry"]
    assert abs(g["outline_area_mm2"] - g["thresholded_area_mm2"]) / g["thresholded_area_mm2"] < 0.03
    # same problem with OC, both land within 5 % of each other (MY CHOICE: different local optima are allowed, not wildly different ones)
    r2 = T.topopt({**job, "update": "oc"}, str(tmp_path / "oc"), lambda *a, **k: None)
    assert abs(r2["metrics"]["compliance"] - s["compliance_final"]) / s["compliance_final"] < 0.05


def test_passive_and_two_load_cases():
    job = {"shape": [40, 20], "volfrac": 0.4, "rmin": 1.5, "supports": [{"at": {"x": 0}, "dofs": ["x", "y"]}],
           "load_cases": [[{"at": {"x": 40, "y": 0}, "force": [0, -1]}], [{"at": {"x": 40, "y": 20}, "force": [0, 1]}]],
           "passive": [{"box": [[15, 5], [25, 15]], "kind": "void"}, {"box": [[0, 0], [2, 20]], "kind": "solid"}]}
    tp = T.TopOpt(T.problem_from_job(job))
    r = T.optimize(tp, update="mma", max_iter=60, projection=None)
    assert np.all(r["xp"][tp.void] == 0) and np.all(r["xp"][tp.solid] == 1)
    assert r["xp"].mean() <= 0.4 + 1e-3
    assert r["history"][-1]["c"] < r["history"][0]["c"]


def test_3d_cantilever_mgcg_continuation(tmp_path):
    job = {"shape": [24, 12, 12], "preset": "cantilever3d", "volfrac": 0.15, "rmin": 1.5, "solver": "mgcg", "update": "mma", "max_iter": 60,
           "projection": {"beta0": 1, "beta_max": 8, "every": 15, "eta": "vp"}, "tol": 0.005}
    r = T.topopt(job, str(tmp_path), lambda *a, **k: None)
    s = json.load(open(r["outputs"]["summary"]))
    h = s["history"]
    stages = {}
    for row in h:
        stages.setdefault(row["beta"], []).append(row["c"])
    for beta, cs in stages.items():
        if len(cs) >= 6:  # skip the first 3 iterations after a beta jump (the projection itself moves c), then c must fall
            assert cs[-1] <= cs[3] * (1 + 1e-6), (beta, cs)
    assert h[-1]["c"] < 0.5 * h[0]["c"]
    assert s["volume"] <= 0.15 + 1e-3
    assert s["solver"] == "mgcg"
    assert s["geometry"]["watertight"]
    print(f"\n3D 24x12x12: c {h[0]['c']:.1f} -> {h[-1]['c']:.2f}, stages {[(b, len(c)) for b, c in stages.items()]}, Mnd {s['grayness_Mnd']:.4f}")


def test_speed_rows():
    """Iterations per second (single process, density filter, no projection, MMA). Floors are loose: this is a report row, not a race."""
    rows = {}
    for shape, preset, vf, rmin, n in (([300, 100], "mbb", 0.5, 4.0, 4), ([48, 24, 24], "cantilever3d", 0.12, 3 ** 0.5, 3)):
        tp = T.TopOpt(T.problem_from_job({"shape": shape, "preset": preset, "volfrac": vf, "rmin": rmin}))
        t = time.perf_counter()
        T.optimize(tp, update="mma", tol=0, max_iter=n, projection=None)
        rows["x".join(map(str, shape))] = n / (time.perf_counter() - t)
    print("\nspeed it/s:", {k: round(v, 2) for k, v in rows.items()})
    assert rows["300x100"] > 0.5 and rows["48x24x24"] > 0.05


# ------------------------------------------------------------------ published top99neo / top3D125 loop (T.optimize_neo)
# Source of the algorithm: Ferrari & Sigmund 2020 (doi:10.1007/s00158-020-02629-w), listings in the arXiv source
# (arxiv.org/e-print/2005.05436, v1 13 May 2020 and v2 29 Jul 2020) and the .m files on
# https://www.topopt.mek.dtu.dk/Apps-and-software/New-99-line-topology-optimization-code-written-in-MATLAB (read 17 Dec 2026).
# Full-size reproductions (Fig. 8b/8c, Table 5 T1/T2) are in tools/bench_topopt.py (neo3d, neo2d) and docs/benchmarks/topopt.md.

def _cant(shape=(12, 6, 6), bc="neumann"):
    return T.TopOpt(T.problem_from_job({"shape": list(shape), "preset": "cantilever3d", "volfrac": 0.12, "rmin": 3 ** 0.5, "filter_bc": bc,
                                        "penal": 3}))


def test_neo_volume_preserving_eta_and_design_volume():
    """ft=3: eta* by Newton to |mean(xPhys) - volfrac| <= 1e-6 every iteration; OC bisection on mean(x) (design variables) to 1e-4."""
    tp = _cant()
    r = T.optimize_neo(tp, ft=3, beta=2.0, maxit=25)
    assert all(abs(h["vol"] - 0.12) <= 1.5e-6 for h in r["history"])
    assert abs(r["x"].mean() - 0.12) < 1e-3
    assert r["history"][-1]["c"] < 0.2 * r["history"][0]["c"]


def test_neo_arxiv_3d_listing_ignores_projection_derivative():
    """The arXiv 3D listing filters sensitivities as H(dc)/dHs and H(dV)/dHs; dHs cancels in the OC ratio dc/dV0, so where dprj is
    evaluated (v2: filtered field, v1: projected field) cannot change the run. The DTU file (H(dc/dHs)) does depend on it. Measured here,
    and at full size (48x24x24 Neumann: 4077.31 for both arXiv versions, 4066.72 for the DTU file)."""
    runs = {lst: [h["c"] for h in T.optimize_neo(_cant(), ft=3, beta=2.0, maxit=15, listing=lst)["history"]] for lst in ("arxiv", "arxiv_v1", "dtu")}
    assert np.allclose(runs["arxiv"], runs["arxiv_v1"], rtol=1e-12)
    assert abs(runs["dtu"][-1] - runs["arxiv"][-1]) / runs["arxiv"][-1] > 1e-6


def test_neo_continuation_rule():
    """par += delta when loop >= istart and par < maxPar and loop % isteps == 0, applied after the update of that loop (arXiv listing
    schedules penalCnt {1,3,25,0.25}, betaCnt {1,2,25,2}): penal 1 -> 1.25 seen from loop 26; beta 1 -> 3 from loop 26, then frozen (3 >= 2)."""
    tp = _cant((8, 4, 4))
    tp.penal = 1.0
    r = T.optimize_neo(tp, ft=3, beta=1.0, maxit=52, penal_cnt=(1, 3, 25, 0.25), beta_cnt=(1, 2, 25, 2.0))
    h = r["history"]
    assert h[24]["penal"] == 1.0 and h[25]["penal"] == 1.25 and h[50]["penal"] == 1.5
    assert h[24]["beta"] == 1.0 and h[25]["beta"] == 3.0 and h[51]["beta"] == 3.0
