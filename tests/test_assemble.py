"""phlasma cad assemble: a clean take-apart passes the collision proof, a planted bad pull is caught."""
import json, os
import trimesh
from phlasma.core.jobs import run_verb
from phlasma.cad import VERBS


def _mold(d):
    box = lambda x0, x1, y0, y1, z0, z1: trimesh.creation.box(bounds=[[x0, y0, z0], [x1, y1, z1]])
    os.makedirs(d, exist_ok=True)
    box(-60, 60, -60, 60, -10, 0).export(os.path.join(d, "BASE_plate_pull_down.stl"))
    box(20, 30, -10, 10, 0, 40).export(os.path.join(d, "A1_left_pull_0_deg.stl"))
    box(-30, -20, -10, 10, 0, 40).export(os.path.join(d, "A2_right_pull_180_deg.stl"))


def _job(d, **extra):
    j = {"mold": d, "name": "t", "video": {"clips": [], "views": []}, "tol": 1.0,
         "parts": {"^BASE": {"role": "base"}, "^A": {"role": "shell"}},
         "demold": [{"label": "sides", "parts": "^A\\d", "move": "pull", "dist": 150},
                    {"label": "base", "parts": "^BASE", "move": "pull", "dist": 100}],
         "build": [{"label": "base", "parts": "^BASE", "move": "drop", "dist": 100},
                   {"label": "sides", "parts": "^A\\d", "move": "pull", "dist": 150}]}
    j.update(extra)
    return j


def test_clean_takeapart_passes(tmp_path):
    d = str(tmp_path / "m"); _mold(d)
    run = run_verb("cad", "assemble", VERBS["assemble"], _job(d), str(tmp_path / "o"), echo=False)
    assert run["status"] == "ok", run.get("checks")
    assert run["checks"]["collisions"]["pass"]
    assert run["metrics"]["motion"]["parts"]["A1"].startswith("named")
    poses = json.load(open(run["outputs"]["poses"]))
    assert set(poses) >= {"build", "demold"} and poses["demold"]["parts"]["A1"]["offs"]


def test_planted_bad_pull_is_caught(tmp_path):
    d = str(tmp_path / "m"); _mold(d)
    job = _job(d, parts={"^BASE": {"role": "base"}, "^A1": {"role": "shell", "pull": 180}, "^A2": {"role": "shell", "pull": 0}})
    run = run_verb("cad", "assemble", VERBS["assemble"], job, str(tmp_path / "o"), echo=False)
    assert run["status"] == "check_failed" and not run["checks"]["collisions"]["pass"]


def test_every_corner_is_among_the_points_that_are_checked():
    """points spread by area miss a corner, and a corner is what hits first: one K core piece went 2 mm through the concrete unseen"""
    import numpy as np
    import trimesh
    from phlasma.cad.assemble import anim
    b = trimesh.creation.box(bounds=[[0.4, 0.4, 0.4], [300.6, 200.6, 100.6]]).subdivide().subdivide()
    q = anim.Part("BOX", b, "core", "core", None).pts
    assert max(np.linalg.norm(q - c, axis=1).min() for c in trimesh.bounds.corners(b.bounds)) < 1e-6
