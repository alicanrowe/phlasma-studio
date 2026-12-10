"""Optimizer tests. They need no solver: the evaluator in the search test is a SYNTHETIC stand-in for a glove solve
(a made-up flap/stiffness response), used only to check the search machinery. Run: PYTHONPATH=. python3 -m pytest tests/test_optimize.py -q"""
import json, os

import pytest

from phlasma.optimize import spec as S

optuna = pytest.importorskip("optuna")
from phlasma.optimize.search import run_study


def synthetic(params, d):  # NOT a solve: donning needs flap >= 47; a loose flap bumps; relax iterations flatten the bump
    flap, relax = params["flap"], params["relax_iters"]
    return {"hump_mm": 1.0 + 0.1 * (flap - 40) - 0.003 * relax + 0.8 * (params["bend_rel"] < 0.5),
            "donning_margin_mm": (flap - 47) * 1.0 + 0.9,
            "seam_gap_p95_mm": 0.3, "stretch_p95_pct": 2.3, "penetration_pct": 0.0, "clip_overlap_mm": 0.0, "orphan_holes": 0,
            "knuckle_ease_mm": 12.7, "knuckle_ease_max_mm": 12.7, "wrist_ease_mm": 23.6, "wrist_ease_max_mm": 23.6}


def test_loosening_needs_a_reason():
    with pytest.raises(S.SpecError):
        S.resolve({"family": "boot", "overrides": [{"gate": "stretch_p95_pct", "limit": 5.0}]})
    r = S.resolve({"family": "boot", "overrides": [{"gate": "stretch_p95_pct", "limit": 5.0, "reason": "soft calf"}]})
    assert r["gates"]["stretch_p95_pct"]["limit"] == 5.0 and r["overrides"][0]["loosened"]


def test_tightening_is_free_and_gates_cannot_drop():
    r = S.resolve({"family": "boot", "overrides": [{"gate": "heel_height_mm", "limit": 45.0}]})
    assert r["gates"]["heel_height_mm"]["limit"] == 45.0 and not r["overrides"][0]["loosened"]
    with pytest.raises(S.SpecError):
        S.resolve({"family": "boot", "drop": ["stretch_p95_pct"]})


def test_unmeasured_gate_fails():
    g = S.resolve({"family": "glove"})["gates"]
    ev = S.evaluate(g, {"hump_mm": 1.0})
    assert not ev["pass"] and any(r["note"] == "not measured" for r in ev["rows"] if r["gate"] == "orphan_holes")


def test_glove_adapter_reads_v7_numbers():
    b = "/mnt/project-files/tower-results/glove_v7/"
    if not os.path.isdir(b):
        pytest.skip("v7 results not mounted")
    from phlasma.optimize import glove
    g = glove.merge(glove.pose_gates(b + "closed"), glove.pose_gates(b + "open"))
    assert g["hump_mm"] == 2.18 and g["donning_margin_mm"] == 0.9
    assert not S.evaluate(S.resolve({"family": "glove"})["gates"], g)["pass"]      # v7 open pose fails hump: 2.18 > 2.0


def test_search_finds_passing_design_and_never_moves_limits(tmp_path):
    sd = {"name": "t", "spec": {"family": "glove"}, "trials": 40, "seed": 1, "sampler": "tpe",
          "params": {"flap": {"low": 40, "high": 56, "step": 1}, "relax_iters": {"low": 120, "high": 400, "step": 40},
                     "bend_rel": {"low": 0.3, "high": 1.5, "log": True}},
          "cost": {"flap": 0.002}, "evaluator": {"python": "tests.test_optimize:synthetic"}}
    rep = run_study(sd, str(tmp_path), log=lambda m: None)
    assert rep["status"] == "found_passing_design"
    assert rep["best"]["params"]["flap"] >= 47 and rep["best"]["gates"]["pass"]
    assert rep["spec"]["gates"]["hump_mm"]["limit"] == 2.0


def test_crashed_trials_are_failures(tmp_path):
    sd = {"name": "c", "spec": {"family": "glove"}, "trials": 3, "params": {"flap": {"low": 40, "high": 56, "step": 1}},
          "evaluator": {"python": "tests.test_optimize:boom"}}
    assert run_study(sd, str(tmp_path), log=lambda m: None)["status"] == "no_passing_design"


def boom(params, d):
    raise RuntimeError("solver died")
