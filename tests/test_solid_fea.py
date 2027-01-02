"""Judge for phlasma.cad.solid_fea (simulation only, nothing built). Deterministic, CPU only.

1. Cantilever tip deflection vs Timoshenko beam theory (< 2 % with P2 tets).
2. NAFEMS LE10 thick plate under pressure: sigma_yy at D = -5.38 MPa. Target, geometry, boundary conditions and material as read on
   17 Dec 2026 at https://www.seamplex.com/fino/cases/012-nafems-le10 (page (c) Seamplex 2016-2019; benchmark from NAFEMS 1990);
   the 5.38 MPa magnitude, the 1 MPa load and E 210 GPa / nu 0.3 also read at
   https://help.altair.com/hwsolvers/os/topics/solvers/os/nafems_test_problem_le10_r.htm (OptiStruct verification OS-V: 0060).
3. Equilibrium: reactions balance the applied load to 1e-6 relative.
4. Mesh convergence: the error drops from the coarse to the fine mesh."""
import json
import math
import os
import subprocess
import sys

import numpy as np
import pytest

bd = pytest.importorskip("build123d")  # before netgen: see the import note in solid_fea.mesh_geometry
pytest.importorskip("netgen")
pytest.importorskip("skfem")

from phlasma.cad import solid_fea as SF  # noqa: E402

# cantilever, MY CHOICE of size: 200 x 10 x 10 mm steel-like bar, 100 N tip shear
L, B, H, E, NU, P = 200.0, 10.0, 10.0, 200e3, 0.3, 100.0


def timoshenko_tip():
    # Timoshenko beam: d = P L^3 / (3 E I) + P L / (k G A), Cowper (1966) rectangle shear coefficient k = 10 (1 + nu) / (12 + 11 nu)
    I = B * H ** 3 / 12
    G = E / (2 * (1 + NU))
    k = 10 * (1 + NU) / (12 + 11 * NU)
    return P * L ** 3 / (3 * E * I) + P * L / (k * G * B * H)


def cantilever(maxh, solver="auto"):
    bar = bd.Box(L, B, H, align=(bd.Align.MIN, bd.Align.MIN, bd.Align.MIN))
    M, s = SF.run(bar, maxh, fixes=[{"select": {"plane": "x", "at": 0.0}}],
                  loads=[{"select": {"plane": "x", "at": L}, "force": [0.0, 0.0, -P]}], E=E, nu=NU, solver=solver)
    tip = -M.displacement_at([[L, B / 2, H / 2]])[0, 2]
    return M, s, tip


@pytest.fixture(scope="module")
def cant():
    return {h: cantilever(h) for h in (10.0, 5.0)}


def test_cantilever_tip_vs_timoshenko(cant):
    ref = timoshenko_tip()
    _, s, tip = cant[5.0]
    err = abs(tip / ref - 1)
    assert err < 0.02, (tip, ref, err)
    assert s["label"] == "simulation only, nothing built"


def test_cantilever_convergence_and_equilibrium(cant):
    ref = timoshenko_tip()
    e = [abs(cant[h][2] / ref - 1) for h in (10.0, 5.0)]
    assert e[1] < e[0], e
    for h in (10.0, 5.0):
        s = cant[h][1]
        assert s["equilibrium_rel_error"] < 1e-6
        assert np.allclose(s["reaction_force_n"], [0.0, 0.0, P], rtol=1e-6, atol=1e-6 * P)
    # root bending stress P L c / I = 120 MPa: the nodal-averaged peak sits near it (clamp corners add a local rise)
    assert 100.0 < cant[5.0][1]["max_von_mises_mpa"] < 160.0


def test_amg_solver_matches_direct(le10_runs, tmp_path):
    # bulky part: smoothed aggregation converges; same answer as the direct solve
    path = le10_step(str(tmp_path / "le10.step"))
    M, s, syy = le10(path, 300.0, solver="amg")
    assert s["solver"]["kind"] == "pyamg SA + CG", s["solver"]
    assert abs(syy / le10_runs[300.0][2] - 1) < 1e-6
    assert s["equilibrium_rel_error"] < 1e-6


LE10_TARGET = -5.38  # MPa, sigma_yy at D (2000, 0, 600) mm; source in the module docstring


def le10_step(path):
    outer = bd.extrude(bd.Ellipse(3250, 2750), 600)
    inner = bd.extrude(bd.Ellipse(2000, 1000), 600)
    quarter = (outer - inner) & bd.Box(4000, 4000, 600, align=(bd.Align.MIN, bd.Align.MIN, bd.Align.MIN))
    lo, hi = quarter.split(bd.Plane.XY.offset(300), keep=bd.Keep.BOTH)  # split at the mid-plane so its edge on the outer face exists
    bd.export_step(bd.Compound([lo, hi]), path)
    return path


def _on_outer(x, y, z):
    return np.abs((x / 3250.0) ** 2 + (y / 2750.0) ** 2 - 1) < 1e-3


def le10(path, maxh, solver="auto"):
    fixes = [{"select": {"plane": "y", "at": 0.0}, "dofs": "y"},            # face DCD'C'
             {"select": {"plane": "x", "at": 0.0}, "dofs": "x"},            # face ABA'B'
             {"select": _on_outer, "dofs": "xy"},                           # face BCB'C'
             {"select": lambda x, y, z: _on_outer(x, y, z) & (np.abs(z - 300.0) < 1e-6), "dofs": "z", "on": "points"}]  # mid-plane edge
    M, s = SF.run(path, maxh, fixes=fixes, loads=[{"select": {"plane": "z", "at": 600.0}, "pressure": 1.0}], E=210e3, nu=0.3, solver=solver)
    return M, s, float(M.stress_at([[2000.0, 0.0, 600.0]])[0, 1, 1])


@pytest.fixture(scope="module")
def le10_runs(tmp_path_factory):
    path = le10_step(str(tmp_path_factory.mktemp("le10") / "le10.step"))
    return {h: le10(path, h) for h in (300.0, 150.0)}


def test_nafems_le10(le10_runs):
    _, s, syy = le10_runs[150.0]
    err = abs(syy / LE10_TARGET - 1)
    assert err < 0.02, (syy, err)


def test_nafems_le10_convergence_and_equilibrium(le10_runs):
    errs = [abs(le10_runs[h][2] / LE10_TARGET - 1) for h in (300.0, 150.0)]
    assert errs[1] < errs[0], errs
    for h in (300.0, 150.0):
        s = le10_runs[h][1]
        assert s["equilibrium_rel_error"] < 1e-6
        # 1 MPa on the top face of the quarter elliptic annulus: area pi/4 (3250 * 2750 - 2000 * 1000) mm^2, faceted by the mesh
        area = np.pi / 4 * (3250 * 2750 - 2000 * 1000)
        assert abs(-s["applied_force_n"][2] / area - 1) < 0.01


def test_cad_face_selector_and_stl(tmp_path):
    bar = bd.Box(L, B, H, align=(bd.Align.MIN, bd.Align.MIN, bd.Align.MIN))
    step = str(tmp_path / "bar.step")
    bd.export_step(bar, step)
    mesh = SF.mesh_geometry(step, 10.0)
    M = SF.Model(mesh["points"], mesh["tets"], mesh["faces"], mesh["face_ids"])
    for fid in np.unique(mesh["face_ids"]):
        fac = M.facets({"cad_face": int(fid)})
        assert len(fac) > 0 and abs(M.area(fac) - {2000.0, 100.0}.intersection({round(M.area(fac))}).pop()) < 1e-6
    stl = str(tmp_path / "bar.stl")
    bd.export_stl(bar, stl)
    _, s = SF.run(stl, 10.0, fixes=[{"select": {"plane": "x", "at": 0.0, "tol": 1e-3}}],
                  loads=[{"select": {"plane": "x", "at": L, "tol": 1e-3}, "force": [0.0, 0.0, -P]}], material="6061_T6")
    assert s["equilibrium_rel_error"] < 1e-6
    assert s["factor_of_safety_yield"] == pytest.approx(276.0 / s["max_von_mises_mpa"])


def test_verb_writes_results(tmp_path):
    bar = bd.Box(L, B, H, align=(bd.Align.MIN, bd.Align.MIN, bd.Align.MIN))
    bd.export_step(bar, str(tmp_path / "bar.step"))
    job = {"geometry": "bar.step", "_dir": str(tmp_path), "maxh_mm": 10.0, "material": "1018_cold_drawn", "min_factor_of_safety": 1.5,
           "fixes": [{"select": {"plane": "x", "at": 0.0}}], "loads": [{"select": {"box": [[L, 0, 0], [L, B, H]]}, "force": [0, 0, -P]}]}
    res = SF.solid_fea(job, str(tmp_path / "out"), lambda *a, **k: None)
    assert res["checks"]["equilibrium"]["pass"] and res["checks"]["factor_of_safety"]["pass"]
    s = json.load(open(res["outputs"]["summary"]))
    assert s["label"] == "simulation only, nothing built" and os.path.exists(res["outputs"]["results_npz"])


def test_amg_falls_back_or_matches_on_slender_beam(cant, monkeypatch):
    monkeypatch.setattr(SF, "AMG_MAXITER", 20)  # keep the test short: 20 iterations cannot reach 1e-8 here, so the fallback runs
    _, s, tip = cantilever(5.0, solver="amg")
    assert "stalled" in s["solver"]["kind"], s["solver"]
    assert abs(tip / cant[5.0][2] - 1) < 1e-9


# ---------------------------------------------------------------- Netgen stays in a process of its own
RING = {"cylinder": {"base": [1, 2, 3], "axis": [0, 1, 1], "radius": 6, "height": 2, "hole_radius": 3}}


def same(a, b):
    return np.array_equal(a["points"], b["points"]) and np.array_equal(a["tets"], b["tets"]) and np.array_equal(a["faces"], b["faces"]) and np.array_equal(a["face_ids"], b["face_ids"])


@pytest.fixture
def broken_mesher(monkeypatch):
    """a mesher process whose job is replaced by `code`"""
    def put(code):
        SF._stop_mesher()
        monkeypatch.setattr(SF, "_CHILD", SF._CHILD.replace("m._serve()", f"import os, time\nm._job = lambda job: {code}\nm._serve()"))
    yield put
    monkeypatch.undo()
    SF._stop_mesher()


def test_no_netgen_in_the_process_of_a_check(tmp_path):
    """macOS cannot import Netgen once build123d is loaded, and Linux can crash: modal, buckling and contact on a STEP file, and a JSON primitive, must never load it"""
    code = """import build123d as bd, sys
from phlasma.cad.solid_modal import modal_check
from phlasma.cad.solid_buckling import buckling_check
from phlasma.cad.solid_contact import contact_check
bd.export_step(bd.Box(10, 10, 40, align=(bd.Align.MIN,) * 3), "bar.step")
part = {"geometry": "bar.step", "maxh_mm": 8, "E_mpa": 2e5, "nu": 0.3}
foot, top = {"plane": "z", "at": 0}, {"plane": "z", "at": 40}
block = {"geometry": {"box": [[-5, -5, -10], [15, 15, 0]]}, "maxh_mm": 10, "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 250, "fixes": [{"select": {"plane": "z", "at": -10}}]}
side = [{"select": {"plane": a, "at": 0}, "dofs": a} for a in "xy"]
ok = [modal_check({**part, "rho_kg_m3": 7850, "fixes": [{"select": foot}], "min_hz": 100}, ".")["pass"],
      buckling_check({**part, "yield_mpa": 250, "fixes": [{"select": foot}], "loads": [{"select": top, "force": [0, 0, -1000]}], "min_load_factor": 3}, ".")["pass"],
      contact_check({"min_factor_of_safety": 2, "bodies": {"bar": {**part, "yield_mpa": 250, "fixes": side, "loads": [{"select": top, "pressure": 10}]}, "block": block},
                     "contacts": [{"a": "bar", "select_a": foot, "b": "block", "select_b": foot}]}, ".")["pass"]]
print(ok, [m for m in sys.modules if m.split(".")[0] in ("netgen", "pyngcore")])
"""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in (os.path.dirname(os.path.dirname(os.path.dirname(SF.__file__))), os.environ.get("PYTHONPATH")) if p)}
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1] == "[True, True, True] []"


@pytest.mark.parametrize("kind", ["step", "two solids", "stl", "box", "cylinder", "ring", "sphere", "fuse"])
def test_same_mesh_as_in_this_process(tmp_path, kind):
    """bit for bit, with local sizes, whatever the mesher process did before"""
    cyl = {"base": [0, 0, 0], "axis": [0, 0, 1], "radius": 4, "height": 10}
    part = bd.Box(30, 20, 6) - bd.Cylinder(4, 20)
    src = {"box": {"box": [[0, 0, 0], [10, 20, 5]]}, "cylinder": {"cylinder": cyl}, "ring": RING, "sphere": {"sphere": {"center": [0, 0, 1], "radius": 4}},
           "fuse": {"fuse": [{"cylinder": cyl}, {"cylinder": {**cyl, "base": [0, 0, 9], "radius": 7, "height": 4}}]}}.get(kind)
    if src is None:
        src = str(tmp_path / ("p.stl" if kind == "stl" else "p.step"))
        if kind == "stl":
            bd.export_stl(part, src)
        else:
            bd.export_step(part if kind == "step" else bd.Compound([bd.Box(5, 5, 5), bd.Pos(5, 0, 0) * bd.Box(5, 5, 5)]), src)
    args = (3.0, 0.3, 1.5, [(4, 0, 0, 1.0)], True)
    here, apart = SF._mesh_here(src, *args), SF.mesh_apart(src, *args)
    assert same(here, apart)
    if kind == "stl":
        assert "mid" not in apart
        return
    assert apart["solids"] == (2 if kind == "two solids" else 1) and apart["cad_volume"] == here["cad_volume"]
    mid = {tuple(e): q for e, q in zip(here["mid_edges"].tolist(), here["mid_points"])}
    assert [*apart["mid"]] == [*mid] and all(np.array_equal(q, mid[e]) for e, q in apart["mid"].items())
    assert bool(apart["mid"]) == (kind not in ("two solids", "box"))


def test_primitives_for_bolts():
    """a ring (washer) and a fused bolt along any axis, as solid_bolted_fe builds them from netgen.occ cylinders; numpy numbers are taken as well"""
    from netgen.occ import Axes, Cylinder, Pnt, Vec
    assert SF.mesh_apart(RING, 3, mid=True)["cad_volume"] == pytest.approx(math.pi * (36 - 9) * 2, rel=1e-9)
    a, parts = np.array([0.6, 0, 0.8]), [(-3.0, 4.2, 30.0), (20.0, 5.0, 12.0), (30.0, 9.0, 6.0), (-8.0, 9.0, 8.0)]
    sh = None
    for z, r, h in parts:
        c = Cylinder(Axes(Pnt(*map(float, z * a)), Vec(*map(float, a))), r, h)
        sh = c if sh is None else sh + c
    spec = {"fuse": [{"cylinder": {"base": z * a, "axis": a, "radius": np.float64(r), "height": h}} for z, r, h in parts]}
    assert same(SF.mesh_apart(spec, 4, curvature=2, mid=True), SF.mesh_apart(sh, 4, curvature=2, mid=True))


@pytest.mark.parametrize("src, text", [
    ({"cylinder": {"base": [0, 0, 0], "radius": 5, "height": 2, "hole": 3}}, "may have"), ({"cylinder": {"base": [0, 0, 0], "radius": 5}}, "height"),
    ({"cylinder": {"base": [0, 0, 0], "radius": 5, "height": 2, "hole_radius": 5}}, "smaller than radius"), ({"cone": 1}, "exactly one of"),
    ({"fuse": [{"box": [[0, 0, 0], [1, 1, 1]]}, {"box": [[5, 5, 5], [6, 6, 6]]}]}, "do not touch"), ("no_such_part.step", "no such geometry file.*no_such_part"), (3.0, "geometry must be")])
def test_bad_geometry_is_a_value_error(src, text):
    with pytest.raises(ValueError, match=text):
        SF.mesh_apart(src, 2)


def test_mesher_crash_names_the_part_and_the_signal(tmp_path, broken_mesher):
    from phlasma.cad.solid_modal import modal_check
    from phlasma.core.jobs import BadJob
    path = str(tmp_path / "part.step")
    bd.export_step(bd.Box(10, 10, 10), path)
    broken_mesher("os.abort()")
    sig = "signal SIGABRT" if os.name == "posix" else "exit code"
    for call in (lambda: SF.mesh_geometry(path, 5), lambda: SF.count_solids(path)):
        with pytest.raises(ValueError, match=rf"crashed on .*part\.step \({sig}.*maxh_mm"):
            call()
    with pytest.raises(ValueError, match="crashed on the build123d Box"):
        SF.mesh_geometry(bd.Box(10, 10, 10), 5)
    with pytest.raises(BadJob, match="crashed on .*part.step"):  # the check stops too: never a pass
        modal_check({"geometry": path, "maxh_mm": 5, "E_mpa": 2e5, "nu": 0.3, "rho_kg_m3": 7850, "fixes": [{"select": {"plane": "z", "at": -5}}], "min_hz": 1}, ".")
    broken_mesher("os._exit(3)")
    with pytest.raises(ValueError, match="exit code 3"):
        SF.mesh_geometry(path, 5)


def test_mesher_hang_is_stopped_and_the_next_mesh_works(tmp_path, broken_mesher, monkeypatch):
    broken_mesher("time.sleep(60)")
    monkeypatch.setattr(SF, "MESH_TIME_LIMIT_S", 1.0)
    with pytest.raises(ValueError, match="no mesh of .*box.* after 1 s.*larger maxh_mm"):
        SF.mesh_geometry({"box": [[0, 0, 0], [10, 10, 10]]}, 5)
    assert SF._mesher is None
    monkeypatch.undo()
    assert len(SF.mesh_geometry({"box": [[0, 0, 0], [10, 10, 10]]}, 5)["tets"])


def test_one_mesher_process_serves_many_meshes():
    SF.mesh_geometry({"box": [[0, 0, 0], [10, 10, 10]]}, 5)
    pid = SF._mesher[0].pid
    with pytest.raises(ValueError):
        SF.mesh_geometry({"cone": 1}, 5)  # an error is an answer, not a crash
    SF.mesh_geometry(RING, 3)
    assert SF._mesher[0].pid == pid
    SF._mesher[0].kill()  # lost between two meshes: a new one is started
    SF._mesher[0].wait()
    assert len(SF.mesh_geometry(RING, 3)["tets"]) and SF._mesher[0].pid != pid


def test_a_chance_crash_of_the_mesher_is_tried_once_more(monkeypatch):
    """Netgen crashes now and then on sound geometry; a second crash, or a kill, is final"""
    starts, start = [], SF._start_mesher

    def crashes(times, sig):
        starts.clear()
        SF._stop_mesher()

        def begin():
            m = start()
            starts.append(m[0].pid)
            if len(starts) <= times:
                os.kill(m[0].pid, sig)
                m[0].wait()
            return m
        monkeypatch.setattr(SF, "_start_mesher", begin)
    import signal
    box = {"box": [[0, 0, 0], [10, 10, 10]]}
    want = SF.mesh_geometry(box, 5)
    crashes(1, signal.SIGTERM)
    with pytest.warns(RuntimeWarning, match="once more"):
        got = SF.mesh_geometry(box, 5)
    assert len(set(starts)) == 2 and all(np.array_equal(got[k], want[k]) for k in want)
    crashes(2, signal.SIGTERM)
    with pytest.warns(RuntimeWarning, match="once more"), pytest.raises(ValueError, match="crashed on"):
        SF.mesh_geometry(box, 5)
    assert len(starts) == 2
    if hasattr(signal, "SIGKILL"):
        crashes(1, signal.SIGKILL)
        with pytest.raises(ValueError, match="memory"):
            SF.mesh_geometry(box, 5)
        assert len(starts) == 1
