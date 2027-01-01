"""The modal, buckling and contact stages of `phlasma verify` (simulation only, nothing built).

Everything here goes through the real verify(): evidence record, seal, acceptance. The check modules are stubs, so these tests prove the wiring, not the solvers; the solvers have their
own benchmarks in tests/test_solid_<stage>.py."""
import json
import math
import os
import sys
import types

import pytest

pytest.importorskip("skfem")
pytest.importorskip("pyamg")

from phlasma.cad import verify as V  # noqa: E402
from phlasma.core.jobs import BadJob, run_verb  # noqa: E402

STAGES = ["modal", "buckling", "contact"]
ROW = {"text": "first frequency 120 Hz is at least 100 Hz", "plain": "Is it stiff enough?", "pass": True, "value": 120.0, "limit": 100.0, "op": ">=", "unit": "Hz", "method": "stub", "assumes": "stub data"}


@pytest.fixture
def stub(monkeypatch):
    """stub(stage, result or callable): installs a fake phlasma.cad.solid_<stage>; returns the list of (spec, base) it was called with"""
    def install(stage, res):
        calls = []

        def check(spec, base):
            calls.append((spec, base))
            return res(spec, base) if callable(res) else res
        mod = types.ModuleType("phlasma.cad.solid_" + stage)
        setattr(mod, stage + "_check", check)
        monkeypatch.setitem(sys.modules, mod.__name__, mod)
        return calls
    return install


def go(tmp_path, stages, out="o", **extra):
    man = {"name": "t", "revision": "r1", "no_cache": True, **extra, "stages": stages, "_dir": str(tmp_path)}
    r = V.verify(man, str(tmp_path / out), lambda *a, **k: None)
    with open(r["outputs"]["sealed_record"]) as f:
        return r, json.load(f)


def one(**kw):
    return {"name": "p", "pass": True, "rows": [{**ROW, **kw}], "result": {}}


def assert_rejected(r, rec):
    assert rec["status"] == "failed" and r["metrics"]["record_status"] == "failed"
    assert rec["counts"]["failed"] >= 1 and r["checks"]["no_requirement_failed"]["pass"] is False
    assert r["checks"]["sealed_and_accepted"]["pass"] is True          # the refusal itself is a valid, sealed record


@pytest.mark.parametrize("stage", STAGES)
def test_pass_becomes_a_verified_row_with_its_numbers(tmp_path, stub, stage):
    calls = stub(stage, one())
    r, rec = go(tmp_path, {stage: [{"name": "p", "maxh_mm": 5}]})
    assert rec["status"] == "verified" and r["checks"]["sealed_and_accepted"]["pass"] and r["checks"]["no_requirement_failed"]["pass"]
    q, = rec["requirements"]
    assert q["text"] == ROW["text"] and q["plain"] == ROW["plain"] and q["method"] == "stub" and q["status"] == "verified_imported"
    assert {k: q["result"][k] for k in ("value", "limit", "op", "unit", "assumes", "this_run")} == {"value": 120.0, "limit": 100.0, "op": ">=", "unit": "Hz", "assumes": "stub data", "this_run": True}
    assert stage + ".json" in rec["traceability"]["input_sha256"] and not rec["traceability"]["inputs_missing"]
    assert json.load(open(tmp_path / "o" / "work" / (stage + ".json")))[0]["rows"][0]["value"] == 120.0
    assert stage in r["metrics"]["stage_seconds"] and r["metrics"]["summary"][stage] == {"p": True}
    assert calls == [({"name": "p", "maxh_mm": 5}, str(tmp_path))]


@pytest.mark.parametrize("res", [
    {**one(**{"pass": False}, value=80.0), "pass": False},          # an honest reject
    one(value=80.0),                                                # claims a pass that its own number refutes
    one(**{"pass": False}),                                         # a good number, but the row says it failed
    {**one(), "pass": False},                                       # every row good, but the check as a whole says it failed
    {"name": "p", "pass": True, "rows": []}, {"name": "p", "pass": True}, None,
    one(value=math.nan), one(value=math.inf), one(limit=math.nan), one(limit=-math.inf), one(value=None), one(value="n/a"), one(op=">"), one(op="<=", value=-math.inf),
], ids=["reject", "pass-but-number-fails", "row-fail-but-number-passes", "check-fail-but-rows-pass", "no-rows", "rows-missing", "none", "nan", "inf", "nan-limit", "inf-limit", "none-value", "text-value", "bad-op", "minus-inf"])
def test_anything_short_of_a_finite_pass_is_a_failed_record(tmp_path, stub, res):
    for s in STAGES:          # one record for all three: every stage must own a failed row
        stub(s, res)
    r, rec = go(tmp_path, {s: [{"name": "p"}] for s in STAGES})
    assert_rejected(r, rec)
    assert {q["result"]["from"].split(" ")[0] for q in rec["requirements"] if q["status"] == "failed"} == {f"work/{s}.json" for s in STAGES}
    assert r["metrics"]["summary"] == {s: {"p": False} for s in STAGES}


def test_a_solver_that_raises_fails_its_row_and_the_others_still_run(tmp_path, stub):
    def boom(spec, base):
        if spec["name"] == "bad":
            raise RuntimeError("eigensolver did not converge")
        return one()
    for s in STAGES:
        stub(s, boom)
    r, rec = go(tmp_path, {s: [{"name": "bad"}, {"name": "good"}] for s in STAGES})
    assert_rejected(r, rec)
    assert [q["status"] for q in rec["requirements"]] == ["failed", "verified_imported"] * 3 and "did not converge" in rec["requirements"][0]["text"]


@pytest.mark.parametrize("exc", [BadJob("no such selector"), ImportError("no netgen")])
def test_bad_input_or_missing_package_leaves_no_verdict_not_even_an_old_one(tmp_path, stub, exc):
    stub("modal", one())
    go(tmp_path, {"modal": [{"name": "p"}]})
    sealed = tmp_path / "o" / "seal" / "sealed_record.json"
    assert json.load(open(sealed))["status"] == "verified"

    def boom(spec, base):
        raise exc
    stub("modal", boom)
    run = run_verb("cad", "verify", V.verify, {"name": "t", "no_cache": True, "stages": {"modal": [{"name": "p"}]}, "_dir": str(tmp_path)}, str(tmp_path / "o"), echo=False)
    assert run["status"] == "bad_job" and not sealed.exists() and not (tmp_path / "o" / "report" / "report.html").exists()
    assert ("pip install" in run["error"]) == isinstance(exc, ImportError)


@pytest.mark.parametrize("stage", STAGES)
def test_missing_module_and_empty_stage_are_bad_jobs(tmp_path, monkeypatch, stage):
    monkeypatch.setitem(sys.modules, "phlasma.cad.solid_" + stage, None)          # import raises, as it does when the dependency is absent
    with pytest.raises(BadJob, match="pip install"):
        go(tmp_path, {stage: [{"name": "p"}]})
    for empty in ([], {}, None, ["x"]):
        with pytest.raises(BadJob, match="non-empty list"):
            go(tmp_path, {stage: empty})


def test_cache_replays_and_misses_when_geometry_outside_the_manifest_folder_changes(tmp_path, stub):
    """the part is rewritten with the same size and time, so only its content gives it away"""
    d = tmp_path / "manifest"
    d.mkdir()
    part = tmp_path / "parts" / "a.step"
    part.parent.mkdir()
    part.write_text("solid-1")
    st = os.stat(part)
    calls = {s: stub(s, one()) for s in STAGES}
    stages = {s: [{"name": "p", "bodies": [{"geometry": "../parts/a.step"}]}] for s in STAGES}         # nested, as a two-body contact spec has it
    kw = dict(no_cache=False, cache_dir=str(tmp_path / "cache"))
    n = lambda: [len(calls[s]) for s in STAGES]
    go(d, stages, "o1", **kw)
    r, rec = go(d, stages, "o2", **kw)
    assert n() == [1, 1, 1] and json.load(open(d / "o2" / "verify_timing.json"))["from_cache"] == STAGES
    assert rec["status"] == "verified" and not rec["traceability"]["inputs_missing"] and "replayed from the cache" in rec["requirements"][0]["method"]
    part.write_text("solid-2")
    os.utime(part, ns=(st.st_atime_ns, st.st_mtime_ns))
    go(d, stages, "o3", **kw)
    assert n() == [2, 2, 2]


def test_cache_entry_from_a_reused_output_folder_is_complete(tmp_path, stub):
    """the second run overwrites work/modal.json of the first; its cache entry must still hold the file, or a replay elsewhere would name an input that is not there"""
    stub("modal", one())
    kw = dict(no_cache=False, cache_dir=str(tmp_path / "cache"))
    go(tmp_path, {"modal": [{"name": "p", "maxh_mm": 5}]}, **kw)
    go(tmp_path, {"modal": [{"name": "p", "maxh_mm": 4}]}, **kw)
    _, rec = go(tmp_path, {"modal": [{"name": "p", "maxh_mm": 4}]}, "elsewhere", **kw)
    assert json.load(open(tmp_path / "elsewhere" / "verify_timing.json"))["from_cache"] == ["modal"] and not rec["traceability"]["inputs_missing"]


def test_a_crash_is_not_cached_but_a_reject_is_replayed_as_a_reject(tmp_path, stub):
    kw = dict(no_cache=False, cache_dir=str(tmp_path / "cache"))

    def boom(spec, base):
        raise MemoryError()
    stub("buckling", boom)
    assert_rejected(*go(tmp_path, {"buckling": [{"name": "p"}]}, "o1", **kw))
    calls = stub("buckling", one(value=math.inf))
    assert_rejected(*go(tmp_path, {"buckling": [{"name": "p"}]}, "o2", **kw))
    assert_rejected(*go(tmp_path, {"buckling": [{"name": "p"}]}, "o3", **kw))
    assert len(calls) == 1


def test_lazy_verbs_reach_the_modules(monkeypatch):
    pytest.importorskip("build123d")
    from phlasma.cad.verbs import VERBS
    for s in STAGES:
        mod = types.ModuleType("phlasma.cad.solid_" + s)
        setattr(mod, "solid_" + s, lambda job, out, log, **o: {"checks": {"stub": {"pass": True}}})
        monkeypatch.setitem(sys.modules, mod.__name__, mod)
        assert VERBS["solid_" + s]({}, "o", None)["checks"]["stub"]["pass"]
