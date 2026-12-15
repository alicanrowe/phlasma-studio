import json, math, os
import pytest
pytest.importorskip("build123d")
from phlasma.cad import features as F

HERE = os.path.dirname(os.path.abspath(__file__))
JOB = json.load(open(os.path.join(HERE, "..", "examples", "cad", "plate_history.features.json")))


def test_history_builds_and_matches_closed_form():
    r = F.build(JOB)
    assert r["ok"], r["error"]
    h = {x["id"]: x for x in r["history"]}
    assert h["plate"]["delta_mm3"] == pytest.approx(80 * 40 * 6, rel=1e-6) and h["plate"]["check_closed_form"]
    assert h["boss"]["delta_mm3"] == pytest.approx(math.pi * 8 ** 2 * 10, rel=1e-4)       # boss: pi r^2 x 10
    assert h["bore"]["delta_mm3"] == pytest.approx(-math.pi * 3 ** 2 * 16, rel=1e-4)      # bore through plate + boss (16 mm)
    assert h["mounts"]["copies"] == 4 and h["mounts"]["delta_mm3"] == pytest.approx(-3 * math.pi * 2.5 ** 2 * 6, rel=1e-4)


def test_parameter_change_regenerates_everything_downstream():
    a = F.build(JOB, {"t": 4})
    b = F.build(JOB, {"t": 8})
    assert a["ok"] and b["ok"]
    assert b["solid"].bounding_box().size.Z == pytest.approx(18.0, abs=1e-6)      # plate 8 + boss 10: the boss sketch rides the plate top
    assert a["solid"].bounding_box().size.Z == pytest.approx(14.0, abs=1e-6)


def test_infeasible_rows_are_found_and_named():
    rows = F.rebuild(JOB, [{"t": 4}, {"t": -1}, {"w": 30}])
    assert rows[0]["ok"]
    assert not rows[1]["ok"] and rows[1]["failed_at"] == "plate"
    assert not rows[2]["ok"] and "separate bodies" in rows[2]["error"]      # the holes and boss now sit off the plate


def test_references_are_by_name_and_a_missing_one_stops_the_history():
    bad = json.loads(json.dumps(JOB))
    bad["features"][4]["sketch"] = "nope"          # the boss extrude
    r = F.build(bad)
    assert not r["ok"] and "no sketch named 'nope'" in r["error"]
    bad = json.loads(json.dumps(JOB))
    bad["features"][-1]["of"] = "ghost"
    assert "no earlier extrude or hole named 'ghost'" in F.build(bad)["error"]


def test_under_constrained_sketch_is_refused():
    bad = json.loads(json.dumps(JOB))
    bad["features"][0]["constraints"] = bad["features"][0]["constraints"][:-1]       # drop the height
    r = F.build(bad)
    assert not r["ok"] and "under_constrained" in r["error"]


def test_a_cut_that_misses_the_body_is_an_error():
    bad = json.loads(json.dumps(JOB))
    bad["features"][5]["offset"] = 500.0       # the bore sketch floats far above the part, through=1e4 still reaches... so move off-axis instead
    bad["features"][5]["points"]["c"] = [500, 500]
    bad["features"][5]["constraints"][1] = {"type": "fix", "p": "c", "x": 500, "y": 500}
    assert "removed no material" in F.build(bad)["error"]


def test_verb_runs_and_writes_files(tmp_path):
    from phlasma.cad.verbs import feature_tree
    out = feature_tree(JOB, str(tmp_path), lambda *a, **k: None)
    assert all(c["pass"] for c in out["checks"].values())
    assert os.path.exists(out["outputs"]["step"]) and os.path.exists(out["outputs"]["history"])
