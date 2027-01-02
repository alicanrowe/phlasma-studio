"""A job's start shapes kept in their own npz: the same job comes back, and a file for another job is refused."""
import json

import numpy as np
import pytest

from phlasma.garment import pattern


def _job():
    s = {"uv": [[0.1, 0.0], [100.0, 0.0], [0.0, 100.0]], "xyz": [[0.0, 1 / 3, 0.0], [100.0, 0.0, 0.0], [0.0, 0.0, 100.0]], "tris": [[0, 1, 2]]}
    return {"name": "t", "seams": [], "patterns": [{"name": "front/R", "points": [], "start": s}, {"name": "belt", "points": []}]}


def test_round_trip_is_exact(tmp_path):
    job = _job()
    small = pattern.split_starts(job, str(tmp_path / "s.npz"))
    assert small["start_file"] == "s.npz" and "start" not in json.dumps(small["patterns"])
    assert pattern.with_starts(json.loads(json.dumps(small)), str(tmp_path)) == job
    assert job == _job()                                     # the caller's job is left as it was


def test_plain_job_passes_through():
    job = _job()
    assert pattern.with_starts(job) is job


def test_shape_for_an_unknown_piece_is_refused(tmp_path):
    small = pattern.split_starts(_job(), str(tmp_path / "s.npz"))
    small["patterns"] = small["patterns"][1:]
    with pytest.raises(ValueError, match="front/R"):
        pattern.with_starts(small, str(tmp_path))


def test_pickled_data_is_refused(tmp_path):
    np.savez(tmp_path / "s.npz", **{"belt/uv": np.array([{}], dtype=object), "belt/xyz": np.zeros((1, 3)), "belt/tris": np.zeros((1, 3))})
    with pytest.raises(ValueError):
        pattern.with_starts({**_job(), "start_file": "s.npz"}, str(tmp_path))


def test_other_arrays_may_share_the_file(tmp_path):
    small = pattern.split_starts(_job(), str(tmp_path / "s.npz"))
    with np.load(tmp_path / "s.npz") as z:
        np.savez(tmp_path / "s.npz", X=np.zeros((4, 3)), **z)
    assert pattern.with_starts(small, str(tmp_path)) == _job()
