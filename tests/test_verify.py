import json
import os
import math
import pytest

from phlasma.cad import gdt as G


def test_bonus_and_virtual_condition_closed_forms():
    # hole 10.0 (MMC) to 10.2 (LMC), position zone 0.2 at MMC: bonus up to the whole size tolerance 0.2, so the zone grows to 0.4 at LMC
    assert G.bonus_tolerance("RFS", 10.0, 10.2) == 0.0
    assert G.bonus_tolerance("MMC", 10.0, 10.2) == pytest.approx(0.2)
    assert G.bonus_tolerance("MMC", 10.0, 10.2, actual=10.1) == pytest.approx(0.1)
    assert G.virtual_condition("hole", 10.0, 0.2) == pytest.approx(9.8)
    assert G.virtual_condition("pin", 10.0, 0.2) == pytest.approx(10.2)
    with pytest.raises(ValueError):
        G.bonus_tolerance("xx", 1, 2)


def test_chain_stack_worst_case_and_rss():
    spec = {"name": "t", "limit": 0.5, "links": [
        {"name": "a", "type": "size", "nominal": 20.0, "tol": 0.1, "datum": "A"},
        {"name": "b", "type": "position", "nominal": -5.0, "zone": 0.2, "modifier": "MMC", "mmc": 10.0, "lmc": 10.2, "datum": "B"},
        {"name": "c", "type": "form", "zone": 0.1, "datum": "A"}]}
    r = G.chain_stack(spec)
    assert r["worst_case"] == pytest.approx(0.1 + 0.2 + 0.05)         # position (0.2 + 0.2 bonus) / 2 = 0.2
    assert r["rss"] == pytest.approx(math.sqrt(0.1 ** 2 + 0.2 ** 2 + 0.05 ** 2))
    assert r["pass"] is True
    spec["limit"] = 0.3
    assert G.chain_stack(spec)["pass"] is False


def test_verify_manifest_runs_recorded_rows_and_seals(tmp_path):
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    from phlasma.core.jobs import run_verb
    from phlasma.cad import verify as V
    man = {"name": "t", "revision": "r1", "stages": {"tolerance": [{"name": "stack", "limit": 0.5, "links": [
        {"name": "a", "type": "size", "nominal": 10.0, "tol": 0.1}]}]},
        "recorded": [{"text": "x within 2", "value": 1.0, "limit": 2.0, "op": "<=", "unit": "mm", "from": "elsewhere"},
                     {"text": "y within 2", "value": 3.0, "limit": 2.0, "op": "<=", "unit": "mm", "from": "elsewhere"}]}
    r = V.verify({**man, "_dir": str(tmp_path)}, str(tmp_path / "o"), lambda *a, **k: None)
    assert r["metrics"]["counts"]["failed"] == 1            # the recorded 3.0 > 2.0 shows as failed, not hidden
    assert r["checks"]["no_requirement_failed"]["pass"] is False
    assert r["checks"]["sealed_and_accepted"]["pass"] is True
    assert os.path.exists(r["outputs"]["sealed_record"])


def test_verify_needs_model_for_mechanism_stages(tmp_path):
    from phlasma.cad import verify as V
    from phlasma.core.jobs import BadJob
    with pytest.raises(BadJob):
        V.verify({"stages": {"clash": {}}, "_dir": str(tmp_path)}, str(tmp_path / "o"), lambda *a, **k: None)
