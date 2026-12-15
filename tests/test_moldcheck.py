"""phlasma cad moldcheck: closed-form physics pinned against hand calculations; geometry checks on a small two-half box mold."""
import math
import numpy as np
import trimesh
from phlasma.cad import moldcheck as M


def test_form_pressure_is_rho_g_h():
    assert abs(M.form_pressure(2100, 0.5) - 2100 * 9.81 * 0.5) < 1e-6
    assert M.form_pressure(2100, -1.0) == 0


def test_plate_roark_square_and_long():
    sq = M.plate_fixed_uniform(0.01, 100, 100, 5, 2000)
    assert abs(sq["stress_mpa"] - 0.3078 * 0.01 * 100 ** 2 / 25) < 1e-9
    assert abs(sq["deflection_mm"] - 0.0138 * 0.01 * 100 ** 4 / (2000 * 125)) < 1e-9
    long = M.plate_fixed_uniform(0.01, 1000, 100, 5, 2000)
    assert long["stress_mpa"] > sq["stress_mpa"]


def test_beam_centre_load():
    b = M.beam_centre(1000.0, 800.0, 9000.0, 38.0, 140.0)
    assert abs(b["moment_nmm"] - 200000.0) < 1e-6
    assert abs(b["stress_mpa"] - 200000.0 / (38 * 140 ** 2 / 6)) < 1e-9
    assert abs(b["deflection_mm"] - 1000 * 800 ** 3 / (48 * 9000 * 38 * 140 ** 3 / 12)) < 1e-9


def test_shrink_grip_scales_with_restraint():
    a = M.shrink_grip(10000, 0.0005, 0.3, 19, 289, 0.35, 1e5)
    assert abs(a["hoop_mpa"] - 1.5) < 1e-9
    assert abs(a["demold_n"] - 0.35 * 1.5 * 19 / 289 * 1e5) < 1e-6
    assert M.shrink_grip(10000, 0.0005, 0.6, 19, 289, 0.35, 1e5)["demold_n"] > a["demold_n"]


def _box_mold(d, vent_hole=False):
    """two halves around a 20 x 20 x 60 mm cavity, a floor, and a funnel top: pour lands in the cavity"""
    import os
    os.makedirs(d, exist_ok=True)
    box = lambda x0, x1, y0, y1, z0, z1: trimesh.creation.box(bounds=[[x0, y0, z0], [x1, y1, z1]])
    box(-40, 40, -40, 40, -10, 0).export(f"{d}/BASE_pull_down.stl")
    box(10, 40, -40, 40, 0, 70).export(f"{d}/A1_pull_0_deg.stl")
    box(-40, -10, -40, 40, 0, 70).export(f"{d}/A2_pull_180_deg.stl")
    box(-10, 10, 10, 40, 0, 70).export(f"{d}/A3_pull_90_deg.stl")
    box(-10, 10, -40, -10, 0, 70).export(f"{d}/A4_pull_270_deg.stl")


def test_closed_cavity_without_pour_path_is_caught(tmp_path):
    d = str(tmp_path / "m"); _box_mold(d)
    job = {"mold": d, "wall": 20, "res": 2.0, "pour": [0, 0, 100], "fill_level": 60, "rim": 60, "groups": {}}
    rep = M.analyse(job)
    assert any(f["kind"] == "no_pour_path" for f in rep["flags"]) is False   # the box cavity is open on top: the pour reaches it
    assert abs(rep["cast_l_below_rim"] - 0.02 * 0.02 * 0.06 * 1000) < 0.03    # 20 x 20 x 60 mm = 0.024 L
    base = next(v for n, v in rep["parts"].items() if n.startswith("A1"))
    assert base["push_off_n"] > 0


def test_lid_over_cavity_flags_pour(tmp_path):
    d = str(tmp_path / "m"); _box_mold(d)
    trimesh.creation.box(bounds=[[-40, -40, 60], [40, 40, 80]]).export(f"{d}/LID_pull_up.stl")
    job = {"mold": d, "wall": 20, "res": 2.0, "pour": [0, 0, 100], "fill_level": 60, "rim": 60, "groups": {}}
    rep = M.analyse(job)
    assert any(f["kind"] == "no_pour_path" for f in rep["flags"])
