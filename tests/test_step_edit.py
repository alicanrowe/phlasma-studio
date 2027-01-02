"""step_edit: each operation against its closed-form volume, refusals, and the check that nothing else moved."""
import math

import pytest

bd = pytest.importorskip("build123d")
from phlasma.cad import part_check as PC
from phlasma.cad import step_edit as SE
from phlasma.cad.verbs import VERBS
from phlasma.core.jobs import run_verb
from tests.test_part_check import cyl

PI = math.pi


def block():
    """60 x 40 x 10 corner at the origin: dia 6 through at (10,20) and (30,20), dia 8 x 4 deep from the top at (50,20)"""
    return bd.Pos(30, 20, 5) * bd.Box(60, 40, 10) - cyl(3, -1, 11, 10, 20) - cyl(3, -1, 11, 30, 20) - cyl(4, 6, 11, 50, 20)


def run(tmp_path, *ops, **job):
    bd.export_step(job.pop("shape", None) or block(), str(tmp_path / "in.step"))
    return run_verb("cad", "step_edit", VERBS["step_edit"], {"step": str(tmp_path / "in.step"), "ops": list(ops), **job}, str(tmp_path / "run"), echo=False)


H1 = {"d_mm": 6, "at": [10, 20, 0]}


@pytest.mark.parametrize("op, dv", [
    ({"op": "resize_hole", "select": H1, "d_mm": 9}, -PI * (4.5 ** 2 - 9) * 10),
    ({"op": "resize_hole", "select": H1, "d_mm": 5}, PI * (9 - 2.5 ** 2) * 10),
    ({"op": "move_hole", "select": H1, "by": [0, 5, 0]}, 0.0),
    ({"op": "remove_hole", "select": H1}, PI * 9 * 10),
    ({"op": "remove_hole", "select": {"d_mm": 8}}, PI * 16 * 4),
    ({"op": "add_hole", "at": [20, 30, 10], "axis": "-z", "d_mm": 5, "depth_mm": 6}, -PI * 2.5 ** 2 * 6),
    ({"op": "add_hole", "at": [20, 30, 10], "axis": "-z", "d_mm": 5, "through": True}, -PI * 2.5 ** 2 * 10),
    ({"op": "move_face", "select": {"normal": "+x", "offset_mm": 60}, "by_mm": 2}, 40 * 10 * 2),
    ({"op": "chamfer", "select": {"d_mm": 8, "at": [50, 20, 10]}, "r_mm": 1}, -(PI * (16 + 20 + 25) / 3 - PI * 16)),
])
def test_each_operation_changes_the_volume_it_should(tmp_path, op, dv):
    r = run(tmp_path, op, expect={"volume_delta_mm3": dv}) if dv else run(tmp_path, op)
    assert r["status"] == "ok", (r.get("error"), r.get("failed_checks"), {k: r["checks"][k] for k in r.get("failed_checks") or []})
    assert r["metrics"]["volume_delta_mm3"] == pytest.approx(dv, abs=max(0.02, 1e-3 * abs(dv)))


def test_several_operations_in_one_job(tmp_path):
    r = run(tmp_path, {"op": "remove_hole", "select": H1}, {"op": "resize_hole", "select": {"d_mm": 6}, "d_mm": 8}, expect={"volume_delta_mm3": PI * 9 * 10 - PI * 7 * 10})
    assert r["status"] == "ok", (r.get("error"), r.get("failed_checks"))


@pytest.mark.parametrize("op", [
    {"op": "remove_hole", "select": {"d_mm": 6}},                                   # two match
    {"op": "remove_hole", "select": {"d_mm": 7}},                                   # none match
    {"op": "remove_hole", "select": {"d_mm": 8, "face": 12}},                       # a face number is not geometry
    {"op": "resize_hole", "select": H1, "d_mm": 9, "depth": 3},                     # unknown key
    {"op": "twist", "select": H1},
    {"op": "add_hole", "at": [20, 30, 25], "axis": "-z", "d_mm": 5, "depth_mm": 6},  # mouth in mid-air
])
def test_refuses_what_is_ambiguous_or_unknown(tmp_path, op):
    assert run(tmp_path, op)["status"] == "bad_job"


def test_a_wrong_expected_volume_fails(tmp_path):
    assert "volume_delta" in run(tmp_path, {"op": "remove_hole", "select": H1}, expect={"volume_delta_mm3": PI * 9 * 8})["failed_checks"]


def test_a_change_outside_the_edit_is_seen():
    a, box = block(), [(PC.np.array([6, 16, -1]), PC.np.array([14, 24, 11]))]
    assert SE.unchanged(a, a - cyl(3.5, -1, 11, 10, 20), box)["pass"]
    for other in (a - cyl(1, -1, 11, 30, 32), a - cyl(3.05, -1, 11, 30, 20), a + cyl(3, 0, 10, 30, 20), bd.Pos(0, 0.05, 0) * a):
        assert not SE.unchanged(a, other, box)["pass"]


@pytest.mark.parametrize("fault", ["Fuse", "Common", "Cut"])
def test_a_boolean_the_others_do_not_confirm_is_not_used(fault):
    """OpenCascade returned the tool alone, an empty overlap and the complement on a real casting; here each is planted in turn, first at every tolerance, then only at the finest two"""
    a, t = block(), bd.Pos(30, 5, 10) * bd.Box(4, 4, 4)

    def bad_below(limit):
        def bop(name, x, y, tol):
            wrong = name == fault and tol < limit
            return bd.Compound(y.wrapped) if wrong and name == "Fuse" else SE._bop({"Common": "Cut", "Cut": "Common"}.get(name, name) if wrong else name, x, y, tol)
        return bop
    a += bd.Pos(30, 5, 10.5) * bd.Box(4, 4, 1)                                         # so the overlap (48) and the rest (16) differ
    if fault != "Fuse":                                                                # the fuse at tolerance 0 is build123d's own, and right here
        with pytest.raises(SE.BadJob, match="does not add up"):
            SE._boolean("add", a, t, a.volume, "op 1", bad_below(1))
    out, want = SE._boolean("add", a, t, a.volume, "op 1", bad_below(1e-5))
    assert want == pytest.approx(16, abs=1e-6) and out.volume - a.volume == pytest.approx(16, abs=1e-6)


def test_add_and_cut_of_a_tree(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "c").mkdir()
    box = {"prim": "box", "size": [4, 4, 4], "at": [30, 5, 10]}                        # half in, half out of the top face
    for k, dv in (("add", 32.0), ("cut", -32.0)):
        r = run(tmp_path / k[0], {"op": k, "tree": box}, expect={"volume_delta_mm3": dv})
        assert r["status"] == "ok", (r.get("error"), r.get("failed_checks"))
    (tmp_path / "x").mkdir()
    assert run(tmp_path / "x", {"op": "cut", "tree": {**box, "at": [30, 5, 30]}})["status"] == "bad_job"
