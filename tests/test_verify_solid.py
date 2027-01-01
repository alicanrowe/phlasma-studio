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


@pytest.fixture(autouse=True, scope="module")
def one_benchmark_run():
    """every record re-runs the plate and beam benchmarks (about a second); nothing here changes them, so one run serves the whole file"""
    from phlasma.cad import benchmarks
    real, res = benchmarks.run, benchmarks.run()
    benchmarks.run = lambda: res
    yield
    benchmarks.run = real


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
        monkeypatch.setattr(V, "_solid_isolated", lambda stage, spec, base, limit: V._solid_check(stage, spec, base))          # a stub lives in this process only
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
    assert q["text"] == "p: " + ROW["text"] and q["plain"] == ROW["plain"] and q["method"] == "stub" and q["status"] == "verified_imported"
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
    one(value=math.nan), one(value=math.inf), one(limit=math.nan), one(limit=-math.inf), one(value=None), one(value="n/a"), one(op=">"), one(**{"pass": "false"}), one(op="<=", value=-math.inf),
], ids=["reject", "pass-but-number-fails", "row-fail-but-number-passes", "check-fail-but-rows-pass", "no-rows", "rows-missing", "none", "nan", "inf", "nan-limit", "inf-limit", "none-value", "text-value", "bad-op", "text-false", "minus-inf"])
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
    monkeypatch.setattr(V, "_solid_isolated", lambda stage, spec, base, limit: V._solid_check(stage, spec, base))
    with pytest.raises(BadJob, match="pip install"):
        go(tmp_path, {stage: [{"name": "p"}]})
    for empty in ([], {}, None, ["x"]):
        with pytest.raises(BadJob, match="would check nothing|must be an object"):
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


def test_unknown_stage_or_manifest_key_and_an_empty_manifest_never_verify(tmp_path, stub):
    """review, 1 Jan 2027: "bukling" was dropped and the record said verified; so did a manifest without a single requirement"""
    stub("modal", one())
    with pytest.raises(BadJob, match="bukling.*buckling"):
        go(tmp_path, {"modal": [{"name": "p"}], "bukling": [{"name": "p"}]})
    with pytest.raises(BadJob, match="requirments"):
        go(tmp_path, {"modal": [{"name": "p"}]}, requirments=[])
    for stages in ({}, {"fatigue": []}):
        with pytest.raises(BadJob, match="nothing"):
            go(tmp_path, stages)
    assert go(tmp_path, {"modal": [{"name": "p"}], "_why": "a note"}, _doc="a note")[1]["status"] == "verified"


def test_every_manifest_in_the_repo_uses_known_keys_and_stages():
    import glob
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    found = glob.glob(os.path.join(root, "examples", "**", "*.verify.json"), recursive=True)
    assert len(found) >= 5
    for p in found:
        with open(p) as f:
            m = json.load(f)
        V._validate(m)


def test_two_specs_with_one_name_both_show(tmp_path, stub):
    stub("buckling", lambda spec, base: one(value=spec["v"]))
    r, rec = go(tmp_path, {"buckling": [{"name": "arm", "v": 1}, {"name": "arm", "v": 120}, {"name": "arm", "v": 130}]})
    assert_rejected(r, rec)
    assert r["metrics"]["summary"]["buckling"] == {"arm": False, "arm #2": True, "arm #3": True}
    assert [q["text"].split(":")[0] for q in rec["requirements"]] == ["arm", "arm #2", "arm #3"]


def test_cache_misses_when_a_library_version_changes(tmp_path, stub, monkeypatch):
    calls = stub("modal", one())
    kw = dict(no_cache=False, cache_dir=str(tmp_path / "cache"))
    assert all(V._versions()[p] for p in ("scikit-fem", "scipy", "numpy"))
    go(tmp_path, {"modal": [{"name": "p"}]}, **kw)
    go(tmp_path, {"modal": [{"name": "p"}]}, **kw)
    assert len(calls) == 1
    monkeypatch.setattr(V, "_versions", lambda: {"netgen-mesher": "other"})
    go(tmp_path, {"modal": [{"name": "p"}]}, **kw)
    assert len(calls) == 2


def test_a_process_that_dies_is_a_failed_row(tmp_path, monkeypatch):
    """Netgen can kill the interpreter; here the separate process kills itself the same way"""
    monkeypatch.setattr(V, "CHILD", [sys.executable, "-c", "import os; os.abort()"])
    r, rec = go(tmp_path, {"modal": [{"name": "p"}], "contact": [{"name": "q"}]})
    assert_rejected(r, rec)
    assert len(rec["requirements"]) == 2 and all("process died" in q["text"] for q in rec["requirements"])


def test_a_solver_that_hangs_is_stopped_and_fails(tmp_path, monkeypatch):
    import time
    pid = tmp_path / "pid"
    monkeypatch.setattr(V, "CHILD", [sys.executable, "-c", f"import os, time; open({str(pid)!r}, 'w').write(str(os.getpid())); time.sleep(600)"])
    t0 = time.time()
    for spec, top in (({"time_limit_s": 1.5}, {"solid_time_limit_s": 500}), ({}, {"solid_time_limit_s": 1.5})):          # the spec's own limit wins over the manifest's
        r, rec = go(tmp_path, {"modal": [{"name": "p", **spec}]}, **top)
        assert_rejected(r, rec)
        assert "within the time limit of 1.5 s" in rec["requirements"][0]["text"]
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid.read_text()), 0)
    assert time.time() - t0 < 30


def test_time_limit_is_checked_and_kept_from_the_solver(tmp_path, stub):
    calls = stub("modal", one())
    go(tmp_path, {"modal": [{"name": "p", "time_limit_s": 60}]})
    assert calls[0][0] == {"name": "p"}
    for bad in (0, -1, "60", True, math.nan, math.inf):
        with pytest.raises(BadJob, match="time_limit_s"):
            go(tmp_path, {"modal": [{"name": "p", "time_limit_s": bad}]})


def test_warnings_and_assumptions_reach_the_readable_reports(tmp_path, stub):
    """review, 1 Jan 2027: what a half model leaves out was only in the stage's JSON"""
    stub("modal", {**one(assumes="half of a symmetric part"), "result": {"warnings": ["modes that bend across the cut are not found"]}})
    _, rec = go(tmp_path, {"modal": [{"name": "p"}]})
    assert "WARNING: modes that bend across the cut" in rec["requirements"][0]["text"]
    for f in ("report/report.md", "report/report.html", "explain.md"):
        t = (tmp_path / "o" / f).read_text()
        assert "half of a symmetric part" in t and "modes that bend across the cut" in t, f


def test_cache_reruns_on_a_changed_limit_part_or_source(tmp_path, stub, monkeypatch):
    src = tmp_path / "phlasma" / "cad"          # the cache hashes the whole package
    src.mkdir(parents=True)
    (src / "solid_modal.py").write_text("A = 1")
    monkeypatch.setattr(V, "__file__", str(src / "verify.py"))          # the cache hashes the sources beside verify.py
    man = tmp_path / "man"
    man.mkdir()
    (man / "a.step").write_text("solid-1")
    calls = {s: stub(s, one()) for s in STAGES}
    spec = {"name": "p", "geometry": "a.step", "limit": 1}
    kw = dict(no_cache=False, cache_dir=str(tmp_path / "cache"))

    def ran():
        before = [len(calls[s]) for s in STAGES]
        go(man, {s: [dict(spec)] for s in STAGES}, **kw)
        return [len(calls[s]) - n for s, n in zip(STAGES, before)]
    assert ran() == [1, 1, 1] and ran() == [0, 0, 0]
    spec["limit"] = 2
    assert ran() == [1, 1, 1] and ran() == [0, 0, 0]
    (man / "a.step").write_text("solid-2")
    assert ran() == [1, 1, 1] and ran() == [0, 0, 0]
    (src / "solid_modal.py").write_text("A = 2")
    assert ran() == [1, 1, 1] and ran() == [0, 0, 0]


@pytest.mark.parametrize("checks, status", [({"solver": {"pass": True}, "requirement_given": {"pass": True}}, "verified"), ({"solver": {"pass": True}, "requirement_given": {"pass": False}}, "failed"), ({}, None)])
def test_run_stage_keeps_a_solid_verbs_failing_check(tmp_path, monkeypatch, checks, status):
    pytest.importorskip("build123d")
    for s in STAGES:
        mod = types.ModuleType("phlasma.cad.solid_" + s)
        setattr(mod, "solid_" + s, lambda job, out, log, **o: {"checks": checks})
        monkeypatch.setitem(sys.modules, mod.__name__, mod)
    (tmp_path / "j.json").write_text("{}")
    runs = {"run": [{"name": s, "module": "cad", "verb": "solid_" + s, "job": "j.json"} for s in STAGES]}
    if status is None:
        with pytest.raises(BadJob, match="returned no checks"):
            go(tmp_path, runs)
        return
    _, rec = go(tmp_path, runs)
    assert rec["status"] == status and rec["counts"]["failed"] == (0 if status == "verified" else 3)


@pytest.mark.parametrize("stage", STAGES)
def test_run_stage_with_the_real_verbs(tmp_path, stage):
    """a job file from disk works, and one that asks for nothing is a failed record"""
    bd = pytest.importorskip("build123d")
    pytest.importorskip("netgen")
    at = lambda v: {"plane": "z", "at": v}  # noqa: E731
    steel = {"E_mpa": 2e5, "nu": 0.3}
    bd.export_step(bd.Pos(0, 0, 50) * bd.Box(20, 20, 100), str(tmp_path / "bar.step"))
    bar = {"name": "bar", "geometry": "bar.step", "maxh_mm": 12, **steel, "fixes": [{"select": at(0)}]}
    job, bar_key = {
        "modal": ({**bar, "rho_kg_m3": 7850, "modes": 2, "min_hz": 200}, "min_hz"),
        "buckling": ({**bar, "yield_mpa": 250, "loads": [{"select": at(100), "force": [0, 0, -1000]}]}, None),
        "contact": ({"name": "bar on a floor", "bodies": {"bar": {**{k: v for k, v in bar.items() if k not in ("name", "fixes")}, "yield_mpa": 250, "loads": [{"select": at(100), "force": [0, 0, -1000]}]}},
                     "contacts": [{"name": "foot", "a": "bar", "select_a": at(0), "rigid": {"plane": {"point": [0, 0, 0], "normal": [0, 0, 1]}}, "must_stay_closed": 0.9}]}, "must_stay_closed"),
    }[stage]

    def run(j):
        (tmp_path / "j.json").write_text(json.dumps(j))
        try:
            return go(tmp_path, {"run": [{"name": stage, "module": "cad", "verb": "solid_" + stage, "job": "j.json"}]})[1]
        except BadJob as e:
            if "_job_dir" in str(e):
                pytest.skip("this solid_" + stage + " does not take job files from disk yet")
            raise
    rec = run(job)
    assert rec["status"] == "verified", [q["text"] for q in rec["requirements"]]
    if bar_key is None:          # buckling always has a limit, its default
        return
    for d in (job, *job.get("contacts", [])):
        d.pop(bar_key, None)
    rec = run(job)
    if not any("requirement_given" in q["text"] for q in rec["requirements"]):
        pytest.skip("this solid_" + stage + " has no requirement_given check yet")
    assert rec["status"] == "failed" and any(q["status"] == "failed" and "requirement_given" in q["text"] for q in rec["requirements"])


def test_the_separate_process_passes_bad_input_back_as_bad_input(tmp_path):
    pytest.importorskip("phlasma.cad.solid_modal")
    with pytest.raises(BadJob, match="geometry"):
        go(tmp_path, {"modal": [{"name": "p"}]})


def test_lazy_verbs_reach_the_modules(monkeypatch):
    pytest.importorskip("build123d")
    from phlasma.cad.verbs import VERBS
    for s in STAGES:
        mod = types.ModuleType("phlasma.cad.solid_" + s)
        setattr(mod, "solid_" + s, lambda job, out, log, **o: {"checks": {"stub": {"pass": True}}})
        monkeypatch.setitem(sys.modules, mod.__name__, mod)
        assert VERBS["solid_" + s]({}, "o", None)["checks"]["stub"]["pass"]


# ------------------------------------------------------------------ the real modules on real parts (skipped until all three are in the package)
EX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples", "cad", "solid_checks")


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    """the example's stages on coarser meshes, and the same stages spoiled: {"good": stages, "bad": stages}"""
    bd = pytest.importorskip("build123d")
    pytest.importorskip("netgen")
    for s in STAGES:
        pytest.importorskip("phlasma.cad.solid_" + s)
    with open(os.path.join(EX, "solid_checks.verify.json")) as f:
        good = json.load(f)["stages"]
    # the tower top plate takes a minute to solve, so a plate of its outline (148 x 110 x 8 mm, no holes, short edges held) stands in for it here
    d = tmp_path_factory.mktemp("plates")
    for t in (8.0, 1.5):
        bd.export_step(bd.Box(148, 110, t), str(d / f"plate_{t:g}.step"))
    good["modal"] = [{"name": "plate", "geometry": str(d / "plate_8.step"), "maxh_mm": 20, "refine": 12, "material": "6061_T6", "modes": 1, "min_hz": good["modal"][0]["min_hz"],
                      "fixes": [{"select": {"plane": "x", "at": x}} for x in (-74, 74)]}]
    good["contact"][0]["bodies"]["jaw"]["maxh_mm"] = 3
    bad = json.loads(json.dumps(good))
    bad["modal"][0]["geometry"] = str(d / "plate_1.5.step")                       # thinned from 8 to 1.5 mm
    bad["buckling"][0]["loads"][0]["force"] = [0, -100e3, 0]                      # 10 tonnes on the 20 mm axle
    bad["contact"][0]["bodies"]["jaw"]["loads"].pop()                             # one of the jaw's two screws left loose
    return {"good": good, "bad": bad}


def real_run(tmp_path, stages):
    r = V.verify({"name": "solid_checks", "no_cache": True, "stages": stages, "_dir": EX}, str(tmp_path / "o"), lambda *a, **k: None)
    with open(r["outputs"]["sealed_record"]) as f:
        return r, json.load(f)


def test_real_parts_pass_every_stage(tmp_path, real):
    r, rec = real_run(tmp_path, real["good"])
    assert rec["status"] == "verified", [q["text"] for q in rec["requirements"] if q["status"] == "failed"]


def test_spoiled_parts_are_rejected_by_every_stage_for_the_right_reason(tmp_path, real):
    r, rec = real_run(tmp_path, real["bad"])
    assert_rejected(r, rec)
    failed = {s: [q["text"] for q in rec["requirements"] if q["status"] == "failed" and q["result"]["from"].startswith(f"work/{s}.json")] for s in STAGES}
    for s, words in (("modal", "lowest natural frequency"), ("buckling", "buckling load factor"), ("contact", "stays in contact")):
        assert any(words in t for t in failed[s]), (s, failed[s])
