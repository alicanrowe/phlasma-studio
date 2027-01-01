"""Edges named by what made them (edges_ext), the move_face guard, and volumes integrated to a known error (volume.py), each against a closed form."""
import math

import pytest

bd = pytest.importorskip("build123d")
from phlasma.cad import brep, step_edit as SE
from phlasma.cad.volume import volume, volume_change
from phlasma.core.jobs import BadJob
from tests.breakit.cases_cadgen2 import CORNER, OFF, PI, block, boss, drafted, lobed, wavy

DISC = {"prim": "cylinder", "r": 30, "h": 20}
PIN = {"prim": "cylinder", "r": 10, "h": 40}


def test_brep_fillets_where_two_nodes_meet():
    t = {"op": "fillet", "r": 2, "edges": {"meet": [DISC, PIN]}, "item": {"op": "union", "items": [DISC, PIN]}}
    assert volume(brep.build(t))[0] == pytest.approx(PI * (900 * 20 + 100 * 20) + 2 * PI * (10 + 2 * OFF) * CORNER * 4, rel=1e-6)


@pytest.mark.parametrize("sel", [{"meet": [DISC, {**PIN, "at": [100, 0, 0]}]}, {"meet": [DISC]}, {"meets": [DISC, PIN]}])
def test_brep_refuses_an_edge_that_is_not_there(sel):
    with pytest.raises(brep.TreeError):
        brep.build({"op": "fillet", "r": 2, "edges": sel, "item": {"op": "union", "items": [DISC, PIN]}})


@pytest.mark.parametrize("t, hole", [(.5, 0), (2, 0), (2, 6)])
def test_volume_of_spline_faces(t, hole):
    want = (400 - PI * hole ** 2 / 4) * t
    v, err = volume(wavy(t, hole), 1e-6)
    assert abs(v - want) <= max(err, 1e-6 * want)
    assert abs(wavy(t).volume - 400 * t) > 1e-3 * 400 * t, "the kernel's quick integral is right now: this module may no longer be needed"


def test_volume_change_sees_only_what_changed():
    a = bd.Pos(0, 0, 0) * wavy(2)
    assert volume_change(a, a) == (0, 0)
    d, err = volume_change(a, wavy(2, 6))
    assert d == pytest.approx(-PI * 9 * 2, rel=1e-5) and err < 1e-3
    p, L = lobed()
    top = p.faces().sort_by(bd.Axis.Z)[-1]
    assert volume_change(p, bd.fillet(top.outer_wire().edges(), 2))[0] == pytest.approx(-CORNER * 4 * (L - 2 * PI * OFF * 2), rel=1e-5)


@pytest.mark.parametrize("shape, steps", [(boss(), 0), (boss(rim=2), 4), (boss(chamfer=2), 4), (drafted(), 4)])
def test_move_face_names_the_walls_it_would_leave_behind(shape, steps):
    op = {"op": "move_face", "select": {"normal": "+z", "offset_mm": 30}, "by_mm": 1}
    row = SE.apply(shape, op, "t")[2](None)
    assert row["steps"] == steps and row["pass"] == (steps == 0)
    assert SE.apply(shape, {**op, "allow_step": True}, "t")[2](None)["pass"]


def test_an_outline_that_is_not_a_corner_is_refused():
    with pytest.raises(BadJob, match="outline"):
        SE.apply(block(), {"op": "fillet", "select": {"face": {"normal": "+z", "offset_mm": 20}, "loop": "inner"}, "r_mm": 1}, "t")
