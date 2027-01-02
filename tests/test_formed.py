"""beads, louvres, gussets and closed hems: volumes against integrals done here, the shape against points worked out by hand. More cases in tests/breakit/cases_kern4.py."""
import math

import pytest

bd = pytest.importorskip("build123d")
from phlasma.cad import features as F
from phlasma.cad import fold
from phlasma.cad import part_check as PC
from phlasma.cad.verbs import VERBS
from phlasma.core.jobs import run_verb
from tests.breakit.cases_kern4 import BEAD, BEND, GUSSET, HEM, HEMMED, LOUVRE, SHEET, folded, gusset_v, pressed


def run(tmp_path, **k):
    return run_verb("cad", "fold", VERBS["fold"], {**SHEET, "bends": [BEND], **k}, str(tmp_path), echo=False)


@pytest.mark.parametrize("way", ["up", "down"])
@pytest.mark.parametrize("turn", [0, 30, 90])
def test_bead_stands_where_it_was_drawn(tmp_path, way, turn):
    a = math.radians(turn)
    p, u = (40.0, 30.0), (math.cos(a), math.sin(a))
    line = [[p[0] - 10 * u[0], p[1] - 10 * u[1]], [p[0] + 10 * u[0], p[1] + 10 * u[1]]]
    r = run(tmp_path, formed=[{**BEAD, "line": line, "dir": way}])
    assert r["status"] == "ok", r.get("failed_checks") or r.get("error")
    s = PC.read_step(r["outputs"]["step"])
    assert sum(fold.volume(q) for q in s.solids()) == pytest.approx(folded() + pressed(3, 1, 2.5, L=20), rel=1e-6)
    at = PC.Inside(s)
    z = (lambda q: q) if way == "up" else (lambda q: 1.5 - q)
    for along in (-9.5, 0, 9.5):          # on the crest the sheet stands from 2.5 to 4.0, and nothing is left below
        x, y = p[0] + along * u[0], p[1] + along * u[1]
        assert [at((x, y, z(q))) for q in (-.05, .75, 2.45, 2.55, 3.95, 4.05)] == [False, False, False, True, True, False]
    far = 10 + pressed_foot() + .1          # past the round end the sheet is flat again
    assert at((p[0] + far * u[0], p[1] + far * u[1], .75)) and not at((p[0] + far * u[0], p[1] + far * u[1], z(1.6)))


def pressed_foot(r=3, die=1, d=2.5, t=1.5):
    S = r + die + t
    return math.sqrt(S * S - (S - d) ** 2)


def test_louvre_opens_on_its_line_and_only_on_its_side(tmp_path):
    r = run(tmp_path, formed=[LOUVRE])
    assert r["status"] == "ok"
    at = PC.Inside(PC.read_step(r["outputs"]["step"]))
    assert not at((35, 30.05, 3.9)) and at((35, 30.05, 4.1)) and at((35, 30.05, 5.4)) and not at((35, 30.05, 2))          # raised edge, and the gap under it
    assert at((35, 29.95, .75)) and not at((35, 29.95, 1.6))          # the other side of the cut is flat sheet


def test_gusset_ridge_and_hollow(tmp_path):
    r = run(tmp_path, formed=[GUSSET])
    assert r["status"] == "ok"
    at = PC.Inside(PC.read_step(r["outputs"]["step"]))
    w = (2 + .4 * 1.5) * math.pi / 2
    x0, h = 80 - w / 2, math.sqrt(.5)          # the bend starts here; the inside faces would meet at (x0 + 2, 1.5)
    on = lambda d, y: at((x0 + 2 - d * h, y, 1.5 + d * h))          # d from that corner along the bisector
    assert on(7.95, 30) and on(6.55, 30) and not on(8.05, 30) and not on(6.45, 30) and not on(2, 30)          # ridge 1.5 thick at 8, hollow behind it
    assert on(5, 30 + 3.05) and not on(5, 30 + 2.95) and on(5, 30 + 4.45) and not on(5, 30 + 4.55)          # side walls from 3 to 4.5 off the middle
    assert r["metrics"]["volume_mm3"] == pytest.approx(folded() + gusset_v(8, 9), rel=1e-5)


def test_closed_hem_is_two_layers_and_a_half_round(tmp_path):
    r = run(tmp_path, bends=[HEM])
    assert r["status"] == "ok" and r["checks"]["hems_lie_flat"]["hems"][0]["metal_mm"] == pytest.approx(3.0)
    assert r["metrics"]["volume_mm3"] == pytest.approx(HEMMED, rel=1e-6)
    w = math.pi * .4 * 1.5
    assert r["metrics"]["bbox_mm"] == pytest.approx([110 - w / 2 + 1.5, 60, 3.0], abs=1e-3)


@pytest.mark.parametrize("why, k", [
    ("no r of its own", {"bends": [{**HEM, "r": 1}]}),
    ("there is no bend", {"formed": [{**GUSSET, "bend": "zz"}]}),
    ("exactly its own fields", {"formed": [{k: v for k, v in BEAD.items() if k != "die_r"}]}),
    ("lean back", {"formed": [{**BEAD, "depth": 5.6}]}),
    ("one flat piece", {"formed": [{**BEAD, "line": [[20, 57], [50, 57]]}]}),
    ("one flat piece", {"formed": [BEAD], "holes": [{"d": 4, "at": [30, 31]}]}),
    ("clear the bend's own radius", {"formed": [{**GUSSET, "depth": .8}]}),
    ("by hand", {"formed": [{**GUSSET, "depth": 40}]}),
    ("the id is taken", {"formed": [BEAD, BEAD]})])
def test_refused_with_the_reason(tmp_path, why, k):
    r = run(tmp_path, **k)
    assert r["status"] == "bad_job" and why in r["error"], r.get("error") or r["status"]


def test_fold_in_a_history_takes_parameters_and_goes_on():
    job = {"params": {"t": 1.5, "leg": 120}, "features": [
        {"id": "sheet", "type": "fold", "t": "$t", "k": .4, "fixed": [5, 5], "outline": [[0, 0], ["leg", 0], ["leg", 60], [0, 60]], "bends": [BEND], "formed": [BEAD, GUSSET]},
        {"id": "h", "type": "hole_at", "at": [10, 10, "$t"], "axis": "-z", "d": 5, "through": True},
        {"id": "r", "type": "pattern_rect", "of": "h", "du": [0, 40, 0], "dv": [0, 0, 0], "nu": 2, "nv": 1},
        {"id": "f", "type": "fillet", "r": 4, "edges": "vertical", "optional": True}]}
    r = F.build(job)
    assert r["ok"], r["error"]
    v = [h["volume_mm3"] for h in r["history"] if h["id"] == "r"][0]
    assert v == pytest.approx(folded() + pressed(3, 1, 2.5, L=35) + gusset_v(8, 9) - 2 * math.pi * 6.25 * 1.5, rel=1e-5)
    assert F.build(job, {"leg": 140})["solid"].volume - r["solid"].volume == pytest.approx(20 * 60 * 1.5, rel=1e-3)


def test_a_hole_in_a_bend_is_caught_in_feature_tree_too(tmp_path):
    from phlasma.cad.verbs import feature_tree
    job = lambda x, **k: {"params": {}, "features": [{"id": "s", "type": "fold", "t": 2, "k": .4, "fixed": [5, 5], "outline": [[0, 0], [100, 0], [100, 40], [0, 40]], "holes": [{"d": 6, "at": [x, 20]}],
                                                      "bends": [{"line": [[50, 0], [50, 40]], "angle": 90, "r": 2, "dir": "up"}], **k}]}
    run = lambda *a, **k: feature_tree(job(*a, **k), str(tmp_path), lambda *a, **k: None)
    r = run(50)
    assert not r["checks"]["history"]["pass"] and "allow_near_bend" in r["checks"]["history"]["error"]
    r = run(50, allow_near_bend=["hole 1"])
    assert r["checks"]["history"]["pass"] and "allowed by the job" in str(r["not_checked"])
    r = run(20)
    assert r["checks"]["history"]["pass"] and not r["not_checked"]
