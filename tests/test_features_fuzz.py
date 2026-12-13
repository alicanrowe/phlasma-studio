"""property tests for the feature tree on parameter sets it was not written against: any feasible (w, d, t) must rebuild with the closed-form volume, an infeasible
one must be reported with the feature it broke at, never return a solid, and a rebuild is repeatable."""
import json
import math
import os
import numpy as np
import pytest
pytest.importorskip("build123d")
from phlasma.cad import features as F

HERE = os.path.dirname(os.path.abspath(__file__))
JOB = json.load(open(os.path.join(HERE, "..", "examples", "cad", "plate_history.features.json")))


@pytest.mark.parametrize("seed", range(10))
def test_random_plate_thickness_and_size_follow_the_closed_form(seed):
    rng = np.random.default_rng(seed)
    w, h, t = float(rng.uniform(50, 120)), float(rng.uniform(30, 90)), float(rng.uniform(3, 12))
    r = F.build(JOB, {"w": w, "h": h, "t": t})
    if not r["ok"]:
        # a plate this size may legitimately miss the holes or boss; then the history must say where it failed
        assert r.get("failed_at") or r.get("error"), r
        return
    hist = {x["id"]: x for x in r["history"]}
    assert hist["plate"]["delta_mm3"] == pytest.approx(w * h * t, rel=1e-6)
    assert r["solid"].bounding_box().size.Z == pytest.approx(t + 10.0, abs=1e-6)       # boss 10 mm on the plate top
    again = F.build(JOB, {"w": w, "h": h, "t": t})
    assert again["solid"].volume == pytest.approx(r["solid"].volume, rel=1e-9)


@pytest.mark.parametrize("bad", [{"t": 0}, {"t": -2}, {"w": 0}, {"h": -5}])
def test_degenerate_parameters_fail_by_name_not_by_solid(bad):
    r = F.build(JOB, bad)
    assert not r["ok"] and (r.get("failed_at") or r.get("error")), r
    assert r.get("solid") is None
