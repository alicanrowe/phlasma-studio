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
from phlasma.core.jobs import BadJob  # noqa: E402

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
block = {"geometry": {"box": [[-5, -5, -10], [15, 15, 0]]}, "maxh_mm": 10, "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 250, "ductile": True, "fixes": [{"select": {"plane": "z", "at": -10}}]}
side = [{"select": {"plane": a, "at": 0}, "dofs": a} for a in "xy"]
ok = [modal_check({**part, "rho_kg_m3": 7850, "fixes": [{"select": foot}], "min_hz": 100}, ".")["pass"],
      buckling_check({**part, "yield_mpa": 250, "fixes": [{"select": foot}], "loads": [{"select": top, "force": [0, 0, -1000]}], "min_load_factor": 3}, ".")["pass"],
      contact_check({"min_factor_of_safety": 2, "bodies": {"bar": {**part, "yield_mpa": 250, "ductile": True, "fixes": side, "loads": [{"select": top, "pressure": 10}]}, "block": block},
                     "contacts": [{"a": "bar", "select_a": foot, "b": "block", "select_b": foot, "edge_indentation": "accept"}]}, ".")["pass"]]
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


# ---------------------------------------------------------------- the check (static_check and the verb), 1 Jan 2027
LOW = (bd.Align.MIN,) * 3
STEEL = {"E_mpa": 2e5, "nu": 0.3, "yield_mpa": 250}


def at(axis, v):
    return {"plane": axis, "at": v}


def judge(tmp_path, shape, name="p.step", **kw):
    path = str(tmp_path / name)
    (bd.export_stl if name.endswith("stl") else bd.export_step)(shape, path)
    r = SF.static_check({"geometry": path, "maxh_mm": 6, **STEEL, "fixes": [{"select": at("x", 0)}], **kw}, "")
    return r, dict(zip(r["result"]["row_names"], r["rows"]))


def bar(L=60, b=10, h=10):
    return bd.Box(L, b, h, align=LOW)


def test_check_band_default_and_rows(tmp_path):
    """60 x 10 x 10 cantilever, 100 N: 6 P L / h^3 = 36 MPa. The judged factor lies under the true 6.94 by no more than the 40 % band and 5 %, and where it matters by no more than the 10 % of a settled peak and 8 %"""
    load = [{"select": at("x", 60), "force": [0, 0, -100]}]
    r, rows = judge(tmp_path, bar(), loads=load)
    f = rows["factor_of_safety"]
    assert r["pass"] and 250 / 36 / 1.4 / 1.05 < f["value"] < 250 / 36 and f["limit"] == 1.5 and "this tool's default" in f["text"]
    r, rows = judge(tmp_path, bar(), loads=load, min_factor_of_safety=5.8)  # true margin 1.2
    assert r["pass"] and r["result"]["judged"]["settled"] and rows["factor_of_safety"]["value"] > 250 / 36 / 1.1 / 1.08
    r, rows = judge(tmp_path, bar(), loads=load, min_factor_of_safety=6.6)  # 1.05: inside the band
    assert not r["pass"] and "INSIDE the known error" in rows["factor_of_safety"]["text"]
    for bad in ({"stress_error_band": 0.1}, {"min_factor_of_safety": 0.5}, {"max_mesh_change": 0.5}, {"material_kind": "glass"}, {"refine": 6}, {"fixes": [{"select": at("x", 0), "dof": "x"}]}):
        with pytest.raises(BadJob):
            judge(tmp_path, bar(), **{"loads": load, **bad})


def test_check_short_root_is_not_smeared(tmp_path):
    """elements as big as the part read the root of a 12 mm lug 52 % low: the first mesh is made finer until the support's rim is a small part of it"""
    r, rows = judge(tmp_path, bar(12), loads=[{"select": at("x", 12), "force": [0, 0, -1000]}], maxh_mm=60, material_kind="ductile")
    assert 250 / 72 / 1.4 / 1.25 < rows["factor_of_safety"]["value"] < 250 / 72


def test_check_hole_reads_enough(tmp_path):
    """plate with a hole of VM-WB-MECH-086 in MPa: 3018 per 1000 applied. With yield at 0.96 of the true peak a factor of 1 must not pass, at the size where the old
    reading was 14 % low"""
    q = (bd.Box(18, 6, 1, align=LOW) - bd.Cylinder(0.5, 1, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))).scale(10)
    r, rows = judge(tmp_path, q, maxh_mm=8, yield_mpa=290, min_factor_of_safety=1, fixes=[{"select": at(a, 0), "dofs": a} for a in "xyz"], symmetry=True, loads=[{"select": at("x", 180), "pressure": -100}])
    assert not rows["factor_of_safety"]["pass"] and r["result"]["runs"][-1]["judged_stress_mpa"] > 0.94 * 301.8


def test_check_pressure_on_part_of_a_face(tmp_path):
    """1.8 MPa on the last 30 mm of a 10 mm wide top is 540 N, whatever triangles straddle x = 70"""
    for h in (20, 7):
        r, _ = judge(tmp_path, bar(100), maxh_mm=h, loads=[{"select": {"box": [[70, 0, 10], [100, 10, 10]]}, "pressure": 1.8}])
        assert [x["applied_force_n"][2] for x in r["result"]["runs"]] == pytest.approx([-540] * len(r["result"]["runs"]), rel=0.02)


def test_check_brittle_and_triaxial(tmp_path):
    """a pull on every side: von Mises says nothing, the largest tension does; compression of the same size is no danger to a ductile part"""
    cube, fixes = bar(20, 20, 20), [{"select": at(a, 0), "dofs": a} for a in "xyz"]
    for p, kind, want in ((-200, None, 250 / 200), (-200, "ductile", 2 * 250 / 200)):
        r, rows = judge(tmp_path, cube, fixes=fixes, symmetry=True, loads=[{"select": at(a, 20), "pressure": p} for a in "xyz"], **({"material_kind": kind} if kind else {}))
        assert rows["factor_of_safety"]["value"] == pytest.approx(want / 1.1, rel=1e-4)
    r, rows = judge(tmp_path, bar(), material_kind="brittle", loads=[{"select": at("x", 60), "force": [5000, 0, 0]}])
    assert r["pass"]


def test_check_sharp_corner_needs_a_radius_or_low_stress(tmp_path):
    """square shoulder 20 -> 10 mm wide. Gently pulled it passes, at 100 MPa nominal it does not, and the same bar with its fillet drawn is judged by its real peak"""
    s = bar(30, 20, 5) + bd.Pos(30, 5, 0) * bar(30, 10, 5)
    pull = lambda f: [{"select": at("x", 60), "force": [f, 0, 0]}]  # noqa: E731
    r, rows = judge(tmp_path, s, loads=pull(400))
    assert r["pass"] and "assumed" in rows["sharp_corners"]["text"]
    r, rows = judge(tmp_path, s, loads=pull(5000))
    assert not rows["sharp_corners"]["pass"] and not r["pass"]
    f = bd.fillet([e for e in s.edges().filter_by(bd.Axis.Z) if abs(e.center().X - 30) < 0.1 and 1 < e.center().Y < 19], 4)
    r, rows = judge(tmp_path, f, loads=pull(3000))
    assert r["pass"] and "sharp_corners" not in rows


def test_check_supports_that_hide_the_part(tmp_path):
    load = [{"select": at("x", 100), "force": [0, 0, -100]}]
    fix = {"select": {"box": [[0, 0, 0], [60, 10, 10]]}}
    r, rows = judge(tmp_path, bar(100), fixes=[fix], loads=load)
    assert not r["pass"] and not rows["support_reach"]["pass"]
    r, rows = judge(tmp_path, bar(100), fixes=[{**fix, "on": "points"}], loads=load, deep_support=True)
    assert r["pass"] and "deep_support: true" in rows["factor_of_safety"]["text"]
    r, rows = judge(tmp_path, bar(20, 20, 10), fixes=[{"select": at("z", 0)}], loads=[{"select": at("z", 10), "pressure": 20}])  # standing on its whole foot is no such case
    assert r["pass"]


def test_check_buckling_of_a_half_model(tmp_path):
    """half of a 200 x 10 x 5 strut cut along its length at y = 0, free end, 1/2 x 400 N: full strut E I pi^2 / 4 L^2 = 1285 N about the thin axis and 5140 N about the other, the one the cut
    hides. Sound at a factor of 1.5 either way; at 1/2 x 5000 N it is not"""
    for f, ok in ((200, True), (2500, False)):
        r, rows = judge(tmp_path, bar(200, 5, 5), fixes=[{"select": at("x", 0)}, {"select": at("y", 0), "dofs": "y"}], loads=[{"select": at("x", 200), "force": [-f, 0, 0]}])
        assert rows["buckling"]["pass"] == ok


def test_check_stl_and_several_solids(tmp_path):
    load = [{"select": {**at("x", 60), "tol": 1e-3}, "force": [0, 0, -100]}]
    r, _ = judge(tmp_path, bar(), "p.stl", loads=load)
    assert r["pass"] and r["result"]["judged"]["stress_error_band"] == pytest.approx(0.1)  # a box loses nothing in an STL (0.2 until its surface was read back, 2 Jan 2027)
    two = bd.Compound([bar(30), bd.Pos(30, 0, 0) * bar(30)])
    r, rows = judge(tmp_path, two, loads=load, bonded=True)
    assert r["pass"] and "2 solids of the file are taken as one piece" in rows["factor_of_safety"]["text"]
    for said in ({}, {"bonded": False}):
        with pytest.raises(BadJob, match="bonded"):
            judge(tmp_path, two, loads=load, **said)
    with pytest.raises(BadJob, match="bonded"):  # two closed shells that share facets
        judge(tmp_path, two, "two.stl", loads=load)


def test_curved_points_on_the_surface():
    """stress and displacement can be asked for right on a curved face"""
    M, _ = SF.run(bd.Cylinder(10, 20), 8, fixes=[{"select": at("z", -10)}], loads=[{"select": at("z", 10), "pressure": -50}], E=2e5, nu=0.3, curved=True)
    p = [[10 * math.cos(a), 10 * math.sin(a), 5] for a in np.linspace(0, 6, 9)]
    assert np.allclose(M.stress_at(p)[:, 2, 2], 50, atol=1.5) and np.allclose(M.displacement_at(p)[:, 2], 50 / 2e5 * 15, rtol=0.05)


def test_brittle_tension_and_compression_have_their_own_strength(tmp_path):
    """a 10 x 10 iron bar pressed to 500 MPa by 50 kN (breaks at 250 in tension), and one pulled to 200: crushing is no tension. Torsion-like states follow modified Mohr"""
    iron = {"E_mpa": 110e3, "nu": 0.26, "yield_mpa": 250, "material_kind": "brittle"}
    push = [{"select": at("x", 30), "force": [-50e3, 0, 0]}]
    free = [{"select": at(a, 0), "dofs": a} for a in "xyz"]
    short = bar(30)
    for k, factor in (({}, 1.5), ({"compressive_mpa": 1000}, 2.0), ({"compressive_mpa": 600}, 1.2)):
        r, rows = judge(tmp_path, short, fixes=free, loads=push, symmetry=True, min_factor_of_safety=1, **iron, **k)
        assert r["result"]["judged"]["before_band"] == pytest.approx(factor, rel=0.02)
        assert ("ASSUMED" in rows["factor_of_safety"]["text"]) == (not k)
    r, rows = judge(tmp_path, short, fixes=free, loads=[{"select": at("x", 30), "force": [20e3, 0, 0]}], symmetry=True, **iron)
    assert r["result"]["judged"]["before_band"] == pytest.approx(1.25, rel=0.02) and not r["pass"]
    r, rows = judge(tmp_path, short, fixes=free, loads=push, symmetry=True, min_factor_of_safety=1, **{**iron, "E_mpa": 3e3, "yield_mpa": 60})  # a brittle plastic: its compressive strength must be stated
    assert not r["pass"] and not rows["compressive_strength"]["pass"]
    S = np.zeros((3, 3, 3))
    S[0, 0], S[1, 1] = [100, 100, 50], [-50, -100, -250]
    got = SF._judged_stress(None, S, "brittle", 1 / 4)[0]
    assert got == pytest.approx([100, 100, 50 + 200 / 4])
    with pytest.raises(BadJob, match="crushing strength"):
        judge(tmp_path, short, fixes=free, loads=push, **{**iron, "compressive_mpa": 100})


@pytest.mark.parametrize("x, y, t, sides, theory", [
    (100, 100, 5, "xy", 0.308 * 400 * 0.889),  # Timoshenko, clamped square plate: 0.308 p b^2 / t^2 (Roark) at the middle of an edge, von Mises with nothing moving along the edge at nu 0.3: 0.889 of it
    (100, 10, 10, "x", 50.0),                  # beam built in at both ends: p L^2 / 12 per width, 6 M / t^2
    (60, 10, 10, "x", 18.0)])                  # the same, short: 2 and 4 thicknesses from one end carry the same moment
def test_check_root_moment_of_a_part_held_at_several_edges(tmp_path, x, y, t, sides, theory):
    """blind case b12_plate_clamped, a false pass: the moment falls steeply beside the clamp and was read 26 to 47 % low. Pressure 1 MPa"""
    sel = [at(a, s * {"x": x, "y": y}[a] / 2) for a in sides for s in (-1, 1)]
    f = 1.7 * theory / 250  # the load that leaves 1.7 of it: too close to 1.5 to be judged with the wide band
    r, rows = judge(tmp_path, bd.Box(x, y, t), maxh_mm=t if x == y else t / 2, fixes=[{"select": i} for i in sel], loads=[{"select": at("z", t / 2), "pressure": 1 / f}], min_factor_of_safety=1.5)
    got = rows["factor_of_safety"]["value"]
    assert 1.7 / 1.1 / 1.15 < got < 1.7 / 0.97
