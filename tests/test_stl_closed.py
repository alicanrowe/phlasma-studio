"""The STL beside a STEP has to be a closed mesh (build123d's export_stl left a gear open), and malformed jobs are refused by name, not by a crash."""
import pytest

pytest.importorskip("build123d")
import trimesh  # noqa: E402

from phlasma.cad import features as F  # noqa: E402
from phlasma.cad.verbs import feature_tree  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

GEAR = {"name": "g", "params": {}, "features": [{"id": "g", "type": "gear", "at": [0, 0, 0], "axis": "+z", "module": 2, "teeth": 24, "face": 12},
                                               {"id": "b", "type": "hole_at", "at": [0, 0, 12], "axis": "-z", "d": 10, "through": True}]}


def test_feature_tree_writes_a_closed_gear(tmp_path):
    r = feature_tree(GEAR, str(tmp_path), print)
    m = trimesh.load_mesh(r["outputs"]["stl"])
    assert r["checks"]["mesh"]["pass"] and m.is_watertight
    assert m.volume == pytest.approx(F.build(GEAR)["solid"].volume, rel=0.01)


def test_an_open_mesh_fails_the_run(tmp_path, monkeypatch):
    from phlasma.cad import _occ
    monkeypatch.setattr(_occ, "write_stl", lambda s, p: trimesh.Trimesh([[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]]))
    assert not feature_tree(GEAR, str(tmp_path), print)["checks"]["mesh"]["pass"]


@pytest.mark.parametrize("sel", [{"at": [1, 2]}, {"at": "x"}, {"axis": [0, 1]}, {"at": [1, 2, None]}])
def test_step_edit_select_needs_three_numbers(sel):
    from phlasma.cad.step_edit import _sel
    with pytest.raises(BadJob, match="three numbers"):
        _sel({"select": sel}, "hole", "op 1")


def test_cut_nest_tab_without_a_centre_is_named():
    from phlasma.cad.lasercut import part_polygon
    with pytest.raises(BadJob, match="needs center"):
        part_polygon({"outline": [[0, 0], [50, 0], [50, 50], [0, 50]], "features": [{"op": "tab", "width_mm": 5, "length_mm": 3}]})
