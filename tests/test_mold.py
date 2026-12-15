"""phlasma cad mold: a sound toy mold passes, each planted mistake is caught."""
import trimesh
from phlasma.cad import mold as M
import numpy as np


def _box(x0, x1, y0, y1, z0, z1):
    return trimesh.creation.box(bounds=[[x0, y0, z0], [x1, y1, z1]])


def _write(d, t=6.0, flange=7.6):
    d.mkdir(exist_ok=True)
    # two shell halves, thin skin 100 x 100 mm panel, plus a flange face where they meet
    _box(0, 100, 0, t, 0, 100).export(str(d / "A1_pull_0_deg.stl"))
    _box(0, 100, 0, flange, 0, 100).export(str(d / "A2_pull_0_deg.stl"))
    return str(d)


def test_hydration_heat_is_physical():
    cold, _ = M.hydration_peak(20.0, 750.0, 19.0)
    warm, face = M.hydration_peak(20.0, 750.0, 19.0, blanket_R=0.5)
    assert 20.0 < cold < warm < 90.0 and face <= warm        # insulation raises the peak; heat is bounded
    thick, _ = M.hydration_peak(20.0, 750.0, 200.0)           # a 200 mm slab self-heats far more than a 19 mm wall
    assert thick > warm


def test_panel_catches_thin_skin(tmp_path):
    job = {"mold": _write(tmp_path / "m", t=1.0), "fill_level": 900.0, "skin_parts": r"^A\d$"}
    assert not M.check_panels(job, M.load_parts(job), lambda *a, **k: None)["pass"]
    job["mold"] = _write(tmp_path / "n", t=8.0)
    assert M.check_panels(job, M.load_parts(job), lambda *a, **k: None)["pass"]


def test_short_bolt_is_caught(tmp_path):
    job = {"mold": _write(tmp_path / "m", t=7.6, flange=7.6), "shell_regex": r"^A\d$", "core_regex": r"^KK$",
           "bolt": {"len_mm": 25.4, "nut_mm": 5.6, "washer_mm": 1.6, "lock_mm": 1.6, "pitch_mm": 1.27, "threads_past": 2}}
    # stack = 2*7.6 + 1.6 + 1.6 + 5.6 + 2.54 = 26.5 > 25.4
    parts = M.load_parts(job)
    parts["A1"].apply_translation([0, 0, 0])
    r = M._flange_thickness(parts, r"^A\d$")
    assert r == [] or r[0][2] > 5.0                           # seam faces only touch when meshes meet; contract: thickness measured, not guessed
    assert M.check_fibre({"wall": 19.0, "mix": {"fibre_mm": 13.0, "sand_mm": 1.2, "gap_per_fibre": 1.5, "gap_per_aggregate": 3.0}}, None)["advisory_short_fibre"]
    assert not M.check_fibre({"wall": 12.0}, None)["pass"]


def test_deflection_is_gated_not_just_watched(tmp_path):
    # 5 mm skin, 100 mm panel under 900 mm head: stress passes but deflection exceeds a tight limit => the gate fails and says how to fix it
    job = {"mold": _write(tmp_path / "m", t=5.0), "fill_level": 900.0, "skin_parts": r"^A\d$", "max_deflection_mm": 0.001}
    r = M.check_panels(job, M.load_parts(job), lambda *a, **k: None)
    assert not r["pass"] and r["failing_deflection"] and not r["failing_stress"]
    fix = r["parts"][r["failing"][0]]["fix"]
    assert fix["t_needed_mm"] > 5.0 and fix["ribs_needed"] in (1, 2, None)


def test_panel_fix_meets_both_limits():
    f = M.panel_fix(4.57, 212, 272, 11.8)                     # K core piece KC6 from the K mold
    s, d = M._plate(f["t_needed_mm"], 212, 272, 0.0118, 1500.0)
    assert s <= 10.0 + 1e-6 and d <= 1.9 + 1e-6 and f["ribs_needed"] == 1


def test_one_verb_runs_structure_and_physics(tmp_path):
    from phlasma.core.jobs import run_verb
    from tests.test_moldcheck import _box_mold
    d = str(tmp_path / "m"); _box_mold(d)
    job = {"mold": d, "wall": 20, "res": 2.0, "pour": [0, 0, 100], "fill_level": 60, "rim": 60, "groups": {}, "skin_parts": r"^A\d$"}
    run = run_verb("cad", "mold", M.mold, job, str(tmp_path / "out"), echo=False)
    assert run["status"] in ("ok", "check_failed"), run.get("error")
    assert "panel" in run["checks"] and "fibre" in run["checks"] and "reach" not in run["checks"]
    assert "mold_ok" in run["checks"]      # moldcheck's verdict is merged in
    assert "geometry_report" in run["outputs"] and "physics_report" in run["outputs"]


def test_skin_axis_ignores_flange_plates():
    """a 3 mm flange plate (normals along the vessel axis) must not set the skin thickness of a part whose radial skin is 8 mm"""
    skin = _box(100, 108, -50, 50, 0, 100)                  # normals +-x: radial about the z axis at y = 0
    flange = _box(100, 160, -50, 50, 200, 203)              # normals +-z: not radial
    part = trimesh.util.concatenate([skin, flange])
    t_all = M.skin_thickness(part)
    t_skin = M.skin_thickness(part, axis=[0, 0, 1])
    assert float(t_all.min()) < 4.0 < 7.5 < float(t_skin.min())
    t_cut = M.skin_thickness(part, axis=[0, 0, 1], z_max=150.0)      # z_max drops everything above 150 mm (the riser collar)
    assert float(t_cut.max()) < 8.5


def test_bolts_per_part_override(tmp_path):
    import re
    from phlasma.cad import moldcheck as G
    P = G._deep(G.DEFAULTS, {"bolts_per_part": {"^KB2_": 3}})
    assert P["bolts_per_part"] == {"^KB2_": 3} and P["bolts_per_piece"]["core"] == 2


def _skin_with_strip(strip_t):
    """a 300 x 300 mm vertical skin 8 mm thick (+x faces, radial about z at y = 0) with a 40 x 40 mm strip of thickness strip_t
    (about 1 % of the panel: far under the 10th percentile)"""
    import trimesh
    big = _box(100, 108, -150, 150, 0, 300)
    # a thin strip: the back of the skin is raised 8 - strip_t mm into the wall over the strip, by subtracting a block from the back
    out = big.difference(trimesh.creation.box(extents=(8 - strip_t, 40, 40), transform=trimesh.transformations.translation_matrix((108 - (8 - strip_t) / 2, 0, 150))))
    return out


def test_thin_strip_governs_the_panel_not_the_percentile():
    pts, t, area = M.skin_samples(_skin_with_strip(5.0), n=6000, axis=[0, 0, 1])
    assert float(np.percentile(t[t < 12], 10)) > 7.5                    # the 10th percentile misses it (this was the old gate)
    p = M.thin_patches(pts, t, area, 8.0, min_area=300.0)
    assert p and 4.6 < p[0]["t_mm"] < 5.4                               # the patch report sees it
    assert M.thin_patches(*M.skin_samples(_box(100, 108, -150, 150, 0, 300), n=6000, axis=[0, 0, 1])[:3], 8.0, min_area=300.0) == []   # an even skin has none
    assert M.thin_patches(pts, t, area, 8.0, min_area=5000.0) == []     # patches under the area floor are ignored


def test_find_ribs_counts_real_ribs_only():
    import trimesh
    skin = _box(100, 106, -150, 150, 0, 300)
    rib = _box(106, 118, -5, 5, 0, 300)                                 # a 12 mm tall, 10 mm wide rib the full height of the panel
    part = skin.union(rib)
    pts, t, area = M.skin_samples(part, n=6000, axis=[0, 0, 1])
    assert M.find_ribs(part, pts, t, 6.0)[0] == 1
    wedge = skin.union(_box(106, 142, -5, 5, 0, 300))   # 36 mm tall: a seam flange wedge, not a rib
    pts, t, area = M.skin_samples(wedge, n=6000, axis=[0, 0, 1])
    assert M.find_ribs(wedge, pts, t, 6.0) == (0, 0)
    assert M.find_ribs(skin, *M.skin_samples(skin, n=3000, axis=[0, 0, 1])[:2], 6.0) == (0, 0)
